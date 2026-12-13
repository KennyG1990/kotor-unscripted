"""Ordinary SQLite profile saves must not roll back another area's progress."""
import pytest

import test_travel_profiles as profiles
from kotor_player2 import network_access
from kotor_player2.cluster_store import ClusterStore
from kotor_player2.mmo_server import admission

route = profiles.route


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(network_access, 'detect_lan_ipv4', lambda: '127.0.0.1')


@pytest.mark.parametrize('targeted', [True, False])
def test_ordinary_save_keeps_both_versions_and_isolates_unrelated_hero(route, targeted):
    c, d, _, _ = route
    for name in ('Aria', 'Bryn', 'Other'):
        profiles.quest(d, name)
    for name in ('Aria', 'Bryn'):
        profiles.other_save(d, name)
    if targeted:
        with pytest.raises(RuntimeError):
            d._save_players(names=['Aria', 'Bryn', 'Other'])
    else:
        with pytest.raises(RuntimeError, match='conflict'):
            d._save_players()
    for name in ('Aria', 'Bryn'):
        assert admission.held(d, name) and name in d._dirty_players
        assert profiles.progress(d.players[name]) == 7
    with ClusterStore(c.state_dir) as store:
        assert profiles.progress(store.load_player('Aria')) == 12
        assert profiles.progress(store.load_player('Bryn')) == 12
        assert profiles.progress(store.load_player('Other')) == (1 if targeted else 7)
    d._save_players()
    assert profiles.progress(c.cluster_store.load_player('Other')) == 7


@pytest.mark.parametrize('targeted', [True, False])
def test_clean_cache_cannot_revert_newer_profile(route, targeted):
    c, d, _, _ = route
    p = profiles.quest(d, dirty=False)
    profiles.other_save(d)
    d._save_players(names=['Aria'] if targeted else None)
    assert not d._held_profiles
    assert profiles.progress(p) == 12
    assert profiles.progress(c.cluster_store.load_player('Aria')) == 12


def test_general_save_preserves_a_new_legacy_vault_and_pauses_edits(route):
    c, d, _, _ = route
    p = profiles.quest(d, dirty=False)
    p.update(owner_token='701', vault_b64='T0xE')
    d._save_players(names=['Aria'], write_vaults=True)
    p['active_faction_quest']['progress'] = 7
    c.cluster_store.save_player_vault('Aria', '701', 'TkVX')
    with pytest.raises(RuntimeError, match='conflict'):
        d._save_players()
    assert c.cluster_store.load_player_vault('Aria') == ('701', 'TkVX')
    assert profiles.progress(c.cluster_store.load_player('Aria')) == 1
    assert admission.held(d, 'Aria') and profiles.progress(p) == 7


def test_interrupted_batch_does_not_publish_revisions(route, monkeypatch):
    c, d, _, _ = route
    profiles.quest(d)
    before = d._profile_versions.copy()
    store = c.cluster_store
    save = store.save_players_unlocked

    def error_after_write(*args, **kwargs):
        save(*args, **kwargs)
        raise OSError('interrupted')

    with monkeypatch.context() as patch:
        patch.setattr(store, 'save_players_unlocked', error_after_write)
        with pytest.raises(OSError):
            d._save_players()
    assert d._profile_versions == before and 'Aria' in d._dirty_players
    assert profiles.progress(store.load_player('Aria')) == 1
    d._save_players()
    assert profiles.progress(store.load_player('Aria')) == 7


def test_weekly_refresh_stops_entire_targeted_group(route):
    c, d, _, _ = route
    for name in ('Aria', 'Bryn'):
        profiles.quest(d, name)
    d._weekly_refresh_required.add('Aria')
    with pytest.raises(RuntimeError, match='refresh'):
        d._save_players(names=['Aria', 'Bryn'])
    assert profiles.progress(c.cluster_store.load_player('Bryn')) == 1
    assert profiles.progress(d.players['Bryn']) == 7


def test_savepoint_release_cannot_clear_uncommitted_edits(route):
    c, d, _, _ = route
    profiles.quest(d)
    before = d._profile_versions.copy()
    with c.cluster_store.transaction():
        with pytest.raises(RuntimeError, match='separate transaction'):
            d._save_players()
    assert d._profile_versions == before and 'Aria' in d._dirty_players
    assert profiles.progress(c.cluster_store.load_player('Aria')) == 1
    d._save_players()
    assert profiles.progress(c.cluster_store.load_player('Aria')) == 7


def _wallet_spy(grants, on_grant=None):
    balance = 100

    def command(*args):
        nonlocal balance
        if args[0] == 'vault_export':
            import base64
            payload = base64.b64encode(str(balance).encode()).decode()
            return dict(ok=True, players=[dict(name='Aria', token='123', b64=payload)])
        if args[0] == 'inventory':
            return dict(ok=True, guest='Aria', credits=balance, items=[])
        assert args[0] == 'grant'
        grants.append(args)
        balance += args[3]
        if on_grant:
            on_grant()
        return dict(ok=True, guest='Aria', credits=balance)

    return command


def test_bank_cannot_grant_after_refused_debit(route, monkeypatch):
    from kotor_player2 import mmo_economy
    c, d, _, row = route
    profiles.quest(d, dirty=False, bank_credits=100)
    grants = []
    host = _wallet_spy(grants)

    def competing_write(*args):
        if args[0] == 'vault_export':
            profiles.other_save(d)
        return host(*args)

    monkeypatch.setattr(d, '_sandbox_op', competing_write)
    result = mmo_economy.bank_withdraw(d, row, 'Aria', '30')
    assert 'review' in result[1].lower()
    assert not grants and not result[0]
    assert c.cluster_store.load_player('Aria')['bank_credits'] == 100
    assert d.players['Aria']['bank_credits'] == 100
    assert admission.held(d, 'Aria')


def test_committed_save_visible_to_fresh_process(route):
    import json
    import subprocess
    import sys

    c, d, _, _ = route
    profiles.quest(d)
    d._save_players()
    read = """import sys, json
from kotor_player2.cluster_store import ClusterStore
with ClusterStore(sys.argv[1]) as store:
    print(json.dumps(store.load_player('Aria')['active_faction_quest']))
"""
    data = subprocess.check_output([sys.executable, '-c', read, str(c.state_dir)], timeout=30)
    assert json.loads(data)['progress'] == 7


def test_other_area_transaction_serializes_independent_profile(route):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    c, d, _, _ = route
    profiles.quest(d)
    started = Event()

    def flush():
        started.set()
        d._save_players()

    with ThreadPoolExecutor(max_workers=1) as worker:
        with c.cluster_store.transaction():
            pending = worker.submit(flush)
            assert started.wait(5)
            with pytest.raises(TimeoutError):
                pending.result(timeout=0.2)
        pending.result(timeout=5)
    assert profiles.progress(c.cluster_store.load_player('Aria')) == 7


def test_bank_saves_only_the_speaker_and_preserves_pending_quest(route, monkeypatch):
    from kotor_player2 import mmo_economy
    c, d, _, row = route
    profiles.quest(d, bank_credits=100)
    profiles.quest(d, 'Bryn')
    profiles.other_save(d, 'Bryn')
    grants = []
    monkeypatch.setattr(d, '_sandbox_op', _wallet_spy(grants))
    assert mmo_economy.bank_withdraw(d, row, 'Aria', '30')[0]
    assert grants == [('grant', '7', 0, 30, '-')]
    saved = c.cluster_store.load_player('Aria')
    assert saved['bank_credits'] == 70 and profiles.progress(saved) == 7
    assert profiles.progress(c.cluster_store.load_player('Bryn')) == 12
    assert profiles.progress(d.players['Bryn']) == 7


@pytest.mark.parametrize('failure', ['competing', 'unavailable'])
def test_interrupted_deposit_warns_and_cannot_repeat(route, monkeypatch, failure):
    from kotor_player2 import mmo_economy
    c, d, _, row = route
    profiles.quest(d, dirty=False, bank_credits=100)
    grants = []

    def competing_write():
        if failure == 'competing':
            profiles.other_save(d)
        else:
            def unavailable(*args, **kwargs):
                raise OSError('write failed')
            monkeypatch.setattr(c.cluster_store, 'save_players_unlocked', unavailable)

    monkeypatch.setattr(d, '_sandbox_op', _wallet_spy(grants, competing_write))
    for _ in range(2):
        ok, msg = mmo_economy.bank_deposit(d, row, 'Aria', '30')
        assert not ok and 'review' in msg.lower()
    assert grants == [('grant', '7', 0, -30, '-')]
    assert c.cluster_store.load_player('Aria')['bank_credits'] == 100
    assert d.players['Aria']['bank_pending']['proposed'] == 130
    assert d.players['Aria']['bank_credits'] == 100 and admission.held(d, 'Aria')


@pytest.mark.parametrize('target', ['30', '#1'])
@pytest.mark.parametrize('cause', ['database', 'serialization'])
def test_failed_debit_never_reappears_on_autosave(route, monkeypatch, target, cause):
    import sqlite3
    from kotor_player2 import mmo_economy
    c, d, _, row = route
    items = [dict(resref='medpac', count=1)]
    player = profiles.quest(d, bank_credits=100, bank_items=[items[0].copy()])
    grants = []

    def unavailable(*args, **kwargs):
        raise sqlite3.OperationalError('private write error')

    with monkeypatch.context() as patch:
        if cause == 'serialization':
            player['invalid'] = float('nan')
        else:
            patch.setattr(c.cluster_store, 'save_players_unlocked', unavailable)
        patch.setattr(d, '_sandbox_op', _wallet_spy(grants))
        ok, message = mmo_economy.bank_withdraw(d, row, 'Aria', target)
        assert not ok and not grants and 'private' not in message
    player.pop('invalid', None)
    d._save_players()
    for profile in (d.players['Aria'], c.cluster_store.load_player('Aria')):
        assert profile['bank_credits'] == 100 and profile['bank_items'] == items
        assert profiles.progress(profile) == 7


def test_bank_summary_preserves_progress(route):
    from kotor_player2 import mmo_economy
    _, d, _, row = route
    p = profiles.quest(d, bank_credits=100)
    assert '100 cr' in mmo_economy.bank_summary(d, row, 'Aria')
    assert profiles.progress(p) == 7
    profiles.other_save(d)
    assert 'review' in mmo_economy.bank_summary(d, row, 'Aria').lower()
    assert profiles.progress(p) == 7


def test_plain_lock_bank_serializes_workers_and_rejects_nested_actions(tmp_path):
    # Bound the entire worker. An accidental recursive acquire cannot hang pytest.
    import subprocess
    import sys
    code = """
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys, threading
sys.path.insert(0, 'tests')
from test_mmo_economy_and_comlink import _EconomyFakeHost
from kotor_player2 import mmo_economy as bank, network_access, sandbox_server as server
network_access.detect_lan_ipv4 = lambda: '127.0.0.1'
lock = threading.Lock()
root = Path(sys.argv[1])
host = _EconomyFakeHost()
host.register_player('Aria', 7, credits=1000, items=[dict(resref='medpac', name='Medpac', stack=1)])
row = host.clients[0]
cfg = server.SandboxServerConfig(zone_id='tar_m02aa', bot_count=0).clean()
a, b = [server.SandboxServerDaemon(root, host, root/'state', cfg, shared_players_lock=lock)
        for _ in range(2)]
try:
    assert bank.bank_deposit(a, row, 'Aria', '100')[0]
    assert bank.bank_deposit(a, row, 'Aria', 'medpac')[0]
    assert bank.bank_withdraw(b, row, 'Aria', '#1')[0]
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda d: bank.bank_withdraw(d, row, 'Aria', '100'), (a, b)))
    assert sum(int(ok) for ok, _ in outcomes) == 1
    assert host.wallets['Aria'] == 1000
    assert len(host.bags['Aria']) == 1
    assert a.cluster_store.load_player('Aria')['bank_credits'] == 0
    from kotor_player2.cluster_store import ClusterStore
    try:
        with a.cluster_store.transaction(), ClusterStore(root/'other') as other, other.transaction():
            for d in (a, b):
                assert 'unavailable' in bank.bank_summary(d, row, 'Aria')
                assert not bank.bank_deposit(d, row, 'Aria', '100')[0]
                assert not bank.bank_withdraw(d, row, 'Aria', '100')[0]
                try:
                    d._save_players(names=['Aria'])
                except RuntimeError as exc:
                    assert 'separate transaction' in str(exc)
                else:
                    raise AssertionError('nested save')
            raise OSError('rollback')
    except OSError as exc:
        assert str(exc) == 'rollback'
    assert host.wallets['Aria'] == 1000
    with ClusterStore(root/'other') as other, other.transaction():
        assert 'Vault 0 cr' in bank.bank_summary(b, row, 'Aria')
    assert bank.bank_deposit(b, row, 'Aria', '100')[0]
    assert a.cluster_store.load_player('Aria')['bank_credits'] == 100
finally:
    for daemon in (a, b):
        daemon.cluster_store.close()
"""
    subprocess.run([sys.executable, '-c', code, str(tmp_path)], timeout=20, check=True)
