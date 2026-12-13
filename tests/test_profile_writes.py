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


@pytest.mark.parametrize('marked', [True, False])
def test_open_destiny_keeps_pending_xp_and_nested_quest(route, monkeypatch, marked):
    import json
    import subprocess
    import sys

    c, d, _, guest = route
    p = profiles.quest(d, xp_granted=11)
    nested = p['active_faction_quest']
    p['xp_granted'] = 85
    if not marked:
        d._dirty_players.discard('Aria')
        d._active_guest_names.add('Aria')
    monkeypatch.setattr(d, 'send_remote_menu', lambda *a, **kw: True)
    assert d._open_destiny_menu(7, 'Aria', guest)
    assert d.players['Aria'] is p and p['xp_granted'] == 85
    assert p['active_faction_quest'] is nested and profiles.progress(p) == 7
    assert d.cluster_store.load_player('Aria')['xp_granted'] == 11
    d._save_players()
    read = """import json, sys
from kotor_player2.cluster_store import ClusterStore
with ClusterStore(sys.argv[1]) as store:
    p = store.load_player('Aria')
    print(json.dumps([p['xp_granted'], p['active_faction_quest']['progress']]))
"""
    assert json.loads(subprocess.check_output([sys.executable, '-c', read, str(c.state_dir)], timeout=30)) == [85, 7]


@pytest.mark.parametrize('change', ['conflict', 'deleted', 'corrupt', 'renamed', 'weekly', 'io'])
def test_menu_cannot_adopt_an_incompatible_revision(route, monkeypatch, change):
    from unittest.mock import Mock

    c, d, _, guest = route
    p = profiles.quest(d)
    before = d._profile_versions.copy()
    profiles.quest(d, 'Bryn')
    if change == 'conflict':
        profiles.other_save(d)
    elif change == 'deleted':
        with c.cluster_store.transaction() as db:
            db.execute("DELETE FROM players WHERE name='Aria'")
    elif change == 'corrupt':
        with c.cluster_store.transaction() as db:
            db.execute("UPDATE players SET profile_json='{' WHERE name='Aria'")
    elif change == 'renamed':
        c.cluster_store.save_players({'Aria': dict(p, name='Other')})
    elif change == 'weekly':
        d._weekly_refresh_required.add('Aria')
    else:
        monkeypatch.setattr(d.cluster_store, 'load_player_unlocked', Mock(side_effect=OSError('private')))
    menu, report = Mock(), Mock()
    monkeypatch.setattr(d, 'send_remote_menu', menu)
    monkeypatch.setattr(d, '_say_private', report)
    d._pending_menus[7] = [lambda: d._open_destiny_menu(7, 'Aria', guest)]
    d._process_chat_and_clicks(dict(clients=[guest]), chat_events=[dict(sender=7, text='!_menu 0', time=1)])
    menu.assert_not_called()
    report.assert_called_once()
    assert 'private' not in report.call_args.args[2] and 7 not in d._pending_menus
    assert d._profile_versions['Aria'] == before['Aria']
    assert d.players['Aria'] is p and profiles.progress(p) == 7
    if change == 'weekly':
        assert 'Aria' in d._weekly_refresh_required
    else:
        assert admission.held(d, 'Aria')
    d._save_players(names=['Bryn'])
    with ClusterStore(c.state_dir) as reopened:
        assert profiles.progress(reopened.load_player('Bryn')) == 7


@pytest.mark.parametrize('edited', [True, False])
@pytest.mark.parametrize('named', [True, False])
def test_legacy_defaults_are_not_a_player_edit(route, edited, named):
    c, d, _, _ = route
    c.cluster_store.save_players({'Aria': dict(name='Aria', district='old') if named else dict(district='old')})
    p = d._ensure_player('Aria')
    if edited:
        p['npc_opinions']['test'] = 3
    assert d._ensure_player('Aria') is p
    c.cluster_store.save_players({'Aria': dict(name='Aria', district='new')})
    if edited:
        with pytest.raises(RuntimeError):
            d._ensure_player('Aria', refresh_from_disk=True)
        assert p['npc_opinions'] == {'test': 3} and p['district'] == 'old'
    else:
        assert d._ensure_player('Aria', refresh_from_disk=True) is p
        assert p['district'] == 'new' and not admission.held(d, 'Aria')


@pytest.mark.parametrize('group', ['ship', 'guild'])
def test_target_conflict_precedes_removal(route, group):
    _, d, _, guest = route
    captain = profiles.quest(d, dirty=False, ship_guest_invites=['Bryn'])
    member = profiles.quest(d, 'Bryn', visiting_ship_owner='Aria')
    profiles.other_save(d, 'Bryn')
    if group == 'ship':
        assert not d._kick_from_ship('Aria', guest, 'Bryn', [guest])[0]
        assert captain['ship_guest_invites'] == ['Bryn']
        assert member['visiting_ship_owner'] == 'Aria'
    else:
        assert d.guild_mgr.create('Aria', 'TEAM', 'Test Guild')[0]
        assert d.guild_mgr.invite('Aria', 'Bryn')[0]
        assert d.guild_mgr.accept('Bryn')[0]
        d._handle_guild_command('Aria', guest, 'kick Bryn', [guest])
        assert d.guild_mgr.guild_of('Bryn')['tag'] == 'TEAM'
    assert profiles.progress(member) == 7 and admission.held(d, 'Bryn')


@pytest.mark.parametrize('fault', ['progress', 'binding', 'active'])
def test_seeded_destination_must_be_empty_and_match_the_incoming_vault(route, fault):
    _, src, ship, guest = route
    target = ship._ensure_player('Aria')
    assert src._board_ship('Aria', guest, clients=[guest])
    if fault == 'progress':
        target['xp_granted'] = 85
    elif fault == 'binding':
        target['vault_b64'] = 'OLD'
    else:
        ship._active_guest_names.add('Aria')
    before = target.copy()
    with pytest.raises(RuntimeError):
        ship._ensure_player('Aria', refresh_from_disk=True)
    assert target == before and 'Aria' not in ship._profile_versions
    assert admission.held(ship, 'Aria')


@pytest.mark.parametrize('territory', [True, False])
def test_background_harvester_waits_for_profile_reconciliation(tmp_path, monkeypatch, territory):
    from test_mmo_crafting import HarvesterTests
    from kotor_player2 import conquest

    host, daemon = HarvesterTests()._make_daemon(tmp_path)
    try:
        manager = daemon.craft_mgr
        guest = host.clients[0]
        assert manager.buy_harvester_deed(daemon, guest, 'Vex', 1)[0]
        now = 1700000000.0
        assert manager.deploy_harvester(daemon, guest, 'Vex', 'ore', now_ts=now)[0]
        with manager.lock:
            manager._load_unlocked()
            rig = manager.data['harvesters'][0]
            rig.update(fuel_cycles_left=0, dry_since=now)
            manager._save_unlocked()
        p = profiles.quest(daemon, 'Vex')
        profiles.other_save(daemon, 'Vex')
        monkeypatch.setattr(conquest, 'is_contestable_zone', lambda *a: (territory, ''))
        monkeypatch.setattr(daemon.conquest_mgr, 'get_territory', lambda *a: dict(owner='test'))
        assert not manager.step_harvesters(daemon, now_ts=now+999, reap_grace_sec=1)
        assert len(manager.list_harvesters('Vex')) == 1
        assert admission.held(daemon, 'Vex') and profiles.progress(p) == 7
    finally:
        daemon.shutdown()


def test_guild_kick_matches_the_guild_managers_name_rules(route):
    _, d, _, guest = route
    assert d.guild_mgr.create('Aria', 'TEAM', 'Test Guild')[0]
    for member in ['Straße', 'Strasse']:
        profiles.quest(d, member, dirty=False, guild_tag='TEAM')
        assert d.guild_mgr.invite('Aria', member)[0]
        assert d.guild_mgr.accept(member)[0]
    d._handle_guild_command('Aria', guest, 'kick Strasse', [guest])
    assert d.guild_mgr.guild_of('Strasse') is None
    assert d.guild_mgr.guild_of('Straße')['tag'] == 'TEAM'
    assert d.players['Strasse']['guild_tag'] == ''
    assert d.players['Straße']['guild_tag'] == 'TEAM'


@pytest.mark.parametrize('change', ['token', 'connection', 'payload', 'vault-only'])
def test_refresh_never_combines_new_profile_with_old_vault(route, change):
    _, d, _, _ = route
    p = profiles.quest(d, dirty=False)
    p.update(owner_token='111', vault_b64='OLD')
    d._save_players(names=['Aria'], write_vaults=True)
    known = d._profile_versions.copy()
    other = dict(p, district='new', vault_connection='Aria')
    if change == 'token':
        other['owner_token'] = '222'
    elif change == 'connection':
        other['vault_connection'] = 'Other'
    else:
        other['vault_b64'] = 'NEW'
    if change == 'vault-only':
        d.cluster_store.save_player_vault('Aria', '111', 'NEW')
    else:
        d.cluster_store.save_players({'Aria': other}, write_vaults=True)
    before = d.cluster_store.load_player('Aria', include_vault=True)
    with pytest.raises(RuntimeError):
        d._ensure_player('Aria', refresh_from_disk=True)
    assert d._profile_versions == known and p['vault_b64'] == 'OLD'
    assert admission.held(d, 'Aria')
    d._save_players()
    assert d.cluster_store.load_player('Aria', include_vault=True) == before


def test_held_owner_and_failed_private_notice_do_not_break_other_clicks(route, monkeypatch):
    from unittest.mock import Mock

    _, _, ship, aria = route
    other = dict(id=8, name='Bryn', guest=dict(id=201, name='Bryn', level=3))
    quest = dict(qid='q', progress=0)
    profiles.quest(ship, active_dynamic_quests=[quest])
    profiles.other_save(ship)
    monkeypatch.setattr(ship, '_sandbox_op', Mock(side_effect=RuntimeError('no host')))
    ship._pending_menus[7] = [lambda: ship._open_destiny_menu(7, 'Aria', aria)]
    later = Mock()
    ship._pending_menus[8] = [later]
    clients = [aria, other]
    ship._process_chat_and_clicks(dict(clients=clients), chat_events=[
        dict(sender=cid, text='!_menu 0', time=cid) for cid in (7, 8)])
    later.assert_called_once()
    assert admission.held(ship, 'Aria')
    ship.parties[1] = dict(id=1, leader='Aria', members=['Aria', 'Bryn'])
    ship.dq_spawns['q'] = dict(owner='Aria')
    ship._poll_interactions(clients, {}, 1, polled_events=[
        dict(clientId=8, player='Bryn', actorId=201, targetId=22, role='dq_corpse_q')])
    assert quest == dict(qid='q', progress=0)


@pytest.mark.parametrize('mode', ['fresh', 'cached', 'seed'])
def test_repeated_reads_of_an_off_area_character_keep_native_binding(route, mode):
    _, src, ship, _ = route
    p = src._ensure_player('Bryn')
    p.update(vault_b64='T0xE', owner_token='120')
    if mode != 'seed':
        p['vault_connection'] = 'Captain'
    src._save_players(names=['Bryn'], write_vaults=True)
    if mode == 'seed':
        assert src.import_player_vault('Bryn')
        ship = src
    row = ship._ensure_player('Bryn', refresh_from_disk=mode != 'cached')
    assert ship._ensure_player('Bryn', refresh_from_disk=True) is row
    assert row['vault_connection'] == ('Bryn' if mode == 'seed' else 'Captain')
    assert row['vault_b64'] == 'T0xE' and not admission.held(ship, 'Bryn')
