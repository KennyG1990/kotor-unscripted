"""The bank and crafting locker must commit together, including after reopen."""
from copy import deepcopy
import threading

import pytest

from kotor_player2 import mmo_economy as bank, network_access, sandbox_server
from test_mmo_economy_and_comlink import _EconomyFakeHost


CASES = [
    (dict(craft_kind='subcomponent', subcomponent=dict(sub_id='sc1', name='Part', quality=62)),
     'subcomponents', [dict(sub_id='sc1', name='Part', quality=62)]),
    (dict(craft_kind='essence', essence_id='keen_edge'), 'essences', {'keen_edge': 1}),
    (dict(craft_kind='schematic', blueprint_id='blueprint_arc_caster_robe'),
     'schematic_scrolls', {'blueprint_arc_caster_robe': 1}),
]


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(network_access, 'detect_lan_ipv4', lambda: '127.0.0.1')
    host = _EconomyFakeHost()
    host.register_player('Aria', 7, credits=1000)
    opened = []

    def create(meta=None, lock=None):
        cfg = sandbox_server.SandboxServerConfig(zone_id='tar_m02aa', bot_count=0).clean()
        d = sandbox_server.SandboxServerDaemon(tmp_path, host, tmp_path/'state', cfg,
                                                shared_players_lock=lock)
        opened.append(d)
        if meta:
            rec = d._ensure_player('Aria')
            rec['bank_items'] = [dict(resref='g_i_parts01', name='Goods', count=1, metadata=deepcopy(meta))]
            d._save_players(names=['Aria'])
        return d

    yield create
    for d in opened:
        d.cluster_store.close()


def withdraw(d):
    return bank.bank_withdraw(d, d.host.clients[0], 'Aria', '#1')


def locker(d, field):
    return d.craft_mgr.data['players'].get('aria', {}).get(field)


@pytest.mark.parametrize('meta,field,expected', CASES)
@pytest.mark.parametrize('shared', [False, True])
def test_reopen(world, meta, field, expected, shared):
    d = world(meta, threading.RLock() if shared else None)
    before = deepcopy(d.host.bags['Aria'])
    assert withdraw(d)[0]
    assert not withdraw(d)[0] and locker(d, field) == expected
    assert d.host.bags['Aria'] == before
    d.cluster_store.close()
    other = world()
    assert not other.cluster_store.load_player('Aria')['bank_items']
    assert locker(other, field) == expected
    assert not withdraw(other)[0]


@pytest.mark.parametrize('table', ['crafting_players', 'players'])
@pytest.mark.parametrize('meta,field,expected', CASES)
def test_rollback_at_each_write(world, table, meta, field, expected):
    d = world(meta)
    before = deepcopy(d.players['Aria']['bank_items'])
    with d.cluster_store.transaction() as conn:
        for op in ('INSERT', 'UPDATE'):
            conn.execute(f"CREATE TRIGGER refuse_{op} BEFORE {op} ON {table} "
                         "BEGIN SELECT RAISE(ABORT, 'private fault'); END")
    ok, message = withdraw(d)
    assert not ok and 'private' not in message and 'review' in message.lower()
    assert d.players['Aria']['bank_items'] == before and not locker(d, field)
    d.cluster_store.close()
    other = world()
    assert other.cluster_store.load_player('Aria')['bank_items'] == before
    assert not locker(other, field)
    with other.cluster_store.transaction() as conn:
        for op in ('INSERT', 'UPDATE'):
            conn.execute(f'DROP TRIGGER refuse_{op}')
    assert withdraw(other)[0] and locker(other, field) == expected


@pytest.mark.parametrize('reason', ['full', 'duplicate', 'pending', 'unreadable', 'changed'])
def test_refuse_unavailable_locker(world, reason):
    d = world(CASES[0][0])
    before = deepcopy(d.players['Aria']['bank_items'])
    if reason in ('full', 'duplicate'):
        with d.craft_mgr.lock:
            rec = d.craft_mgr._ensure_crafter_unlocked('Aria')
            rec['subcomponents'] = [dict(sub_id='sc1')] if reason == 'duplicate' else [
                dict(sub_id=f'x{i}') for i in range(36)]
            d.craft_mgr._save_unlocked()
    if reason == 'pending':
        d.players['Aria']['bank_pending'] = {'delta': 1}
        d._save_players(names=['Aria'])
    if reason == 'unreadable':
        with d.cluster_store.transaction() as conn:
            conn.execute("INSERT INTO crafting_players VALUES ('aria', 'bad', 1)")
    if reason == 'changed':
        other = world()
        other._ensure_player('Aria')['bank_credits'] = 45
        other._save_players(names=['Aria'])
        d.players['Aria']['bank_credits'] = 26
    assert not withdraw(d)[0]
    stored = d.cluster_store.load_player('Aria')
    assert stored['bank_items'] == before
    if reason == 'unreadable':
        with d.cluster_store.transaction() as conn:
            assert conn.execute("SELECT state_json FROM crafting_players WHERE player_lower='aria'").fetchone()[0] == 'bad'
    if reason == 'changed':
        assert stored['bank_credits'] == 45 and not locker(d, 'subcomponents')


def test_only_target_row_changes(world):
    d = world(CASES[1][0])
    with d.cluster_store.transaction() as conn:
        conn.execute("INSERT INTO crafting_players VALUES ('other', 'bad', 1)")
    assert withdraw(d)[0]
    with d.cluster_store.transaction() as conn:
        row = conn.execute("SELECT state_json FROM crafting_players WHERE player_lower='other'").fetchone()
        assert row and row[0] == 'bad'


def test_plain_lock_worker_finishes(tmp_path):
    import subprocess
    import sys
    code = """
import sys, threading
from pathlib import Path
sys.path.insert(0, 'tests')
from test_bank_locker import _EconomyFakeHost, CASES, withdraw, network_access, sandbox_server
network_access.detect_lan_ipv4 = lambda: '127.0.0.1'
root = Path(sys.argv[1])
host = _EconomyFakeHost()
host.register_player('Aria', 7)
d = sandbox_server.SandboxServerDaemon(root, host, root/'state',
    sandbox_server.SandboxServerConfig(zone_id='tar_m02aa').clean(), shared_players_lock=threading.Lock())
try:
    rec = d._ensure_player('Aria')
    rec['bank_items'] = [dict(resref='g_i_parts01', count=1, metadata=CASES[1][0])]
    d._save_players(names=['Aria'])
    assert withdraw(d)[0] and not withdraw(d)[0]
finally:
    d.cluster_store.close()
"""
    subprocess.run([sys.executable, '-c', code, str(tmp_path)], timeout=30, check=True)


def test_refreshed_selection_cannot_be_given_twice(world, monkeypatch):
    d = world(CASES[1][0])
    sibling = world()
    lookup = d.host.state
    changed = []

    def race(what):
        if not changed:
            changed.append(True)
            assert withdraw(sibling)[0]
            assert '0/40' in bank.bank_summary(d, d.host.clients[0], 'Aria')
        return lookup(what)

    monkeypatch.setattr(d.host, 'state', race)
    assert not withdraw(d)[0] and changed
    assert not d.players['Aria']['bank_items']
    d._save_players(names=['Aria'])
    other = world()
    assert not other.cluster_store.load_player('Aria')['bank_items']
    assert locker(other, 'essences') == {'keen_edge': 1}


@pytest.mark.parametrize('count', [0, -1, True, 'bad', None])
def test_malformed_quantity_cannot_be_redeemed(world, count):
    d = world(CASES[1][0])
    d.players['Aria']['bank_items'][0]['count'] = count
    d._save_players(names=['Aria'])
    assert not withdraw(d)[0]
    assert d.cluster_store.load_player('Aria')['bank_items'][0]['count'] == count
    assert not locker(d, 'essences')


def test_unavailable_cache_does_not_restore_a_committed_item(world):
    d = world(CASES[1][0], threading.Lock())
    d.craft_mgr.data.pop('players')
    assert not withdraw(d)[0]
    d._save_players(names=['Aria'])
    other = world()
    assert other.cluster_store.load_player('Aria')['bank_items']
    assert not locker(other, 'essences')


@pytest.mark.parametrize('replace', [True, False])
def test_changed_slot_during_dispatch_is_not_a_new_request(world, monkeypatch, replace):
    d = world(CASES[1][0])
    other = world()
    dispatch = bank.bank_locker.withdraw
    replacement = [dict(resref='g_i_parts01', count=1, metadata=CASES[2][0])] if replace else []

    def race(*args, **kwargs):
        other._ensure_player('Aria')['bank_items'] = replacement
        other._save_players(names=['Aria'])
        bank.bank_summary(d, d.host.clients[0], 'Aria')
        return dispatch(*args, **kwargs)

    monkeypatch.setattr(bank.bank_locker, 'withdraw', race)
    assert not withdraw(d)[0]
    assert d.cluster_store.load_player('Aria')['bank_items'] == replacement
    assert not locker(d, 'schematic_scrolls') and not locker(d, 'essences')


def test_cancel_after_both_writes_keeps_the_original_bank_on_autosave(world, monkeypatch):
    d = world(CASES[1][0])
    save = d.cluster_store.write_locker_unlocked

    def cancel(*args):
        save(*args)
        raise KeyboardInterrupt()

    with monkeypatch.context() as patch:
        patch.setattr(d.cluster_store, 'write_locker_unlocked', cancel)
        with pytest.raises(KeyboardInterrupt):
            withdraw(d)
    assert not locker(d, 'essences')
    d._save_players(names=['Aria'])
    other = world()
    assert other.cluster_store.load_player('Aria')['bank_items']
    assert not locker(other, 'essences')
