"""Periodic native snapshots must respect a newer quest or vault in another area."""
import pytest

import test_travel_profiles as profiles
from kotor_player2 import network_access
from kotor_player2.cluster_store import ClusterStore
from kotor_player2.mmo_server import admission

route = profiles.route


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(network_access, 'detect_lan_ipv4', lambda: '127.0.0.1')


def crew(route):
    c, src, d, visitor = route
    src.host.clients.clear()
    captain = dict(id=8, name='Capt', guest=dict(id=201, name='Capt', level=3))
    guest = dict(id=9, name='Bryn', guest=dict(id=202, name='Bryn', level=3))
    d.host.clients = [visitor, captain, guest]
    profiles.quest(d, visiting_ship_owner='Capt')
    cap = profiles.quest(d, 'Capt', ship_guest_invites=['Aria'])
    profiles.quest(d, 'Bryn')
    return c, d, cap


@pytest.mark.parametrize('mode', ['periodic', 'filtered', 'other_held'])
@pytest.mark.parametrize('when', ['before', 'during'])
def test_independent_save_keeps_its_owner_and_uncontested_guests(route, monkeypatch, mode, when):
    c, d, cap = crew(route)
    if mode == 'other_held':
        d._held_profiles.add('unrelated')
    if when == 'before':
        profiles.other_save(d, 'Capt')
    else:
        original = d._sandbox_op
        changed = []

        def reply(op, *args, **kwargs):
            result = original(op, *args, **kwargs)
            if op == 'vault_export' and not changed:
                profiles.other_save(d, 'Capt')
                changed.append(True)
            return result

        monkeypatch.setattr(d, '_sandbox_op', reply)
    d._sync_guest_party_and_pvp(d.host.clients, 100., force=True)
    d._publish_mmo_hud(d.host.clients, {}, 100.)
    before = d._last_vault_sync
    if mode == 'filtered':
        count = d.sync_vault_snapshots(filter_name='Capt')
        assert count == 0 and before == d._last_vault_sync
    else:
        count = d.sync_vault_snapshots(clients=d.host.clients)
        assert count == 2
    assert admission.held(d, 'Capt')
    assert profiles.progress(cap) == 7
    d.host.clients.clear()
    admission.select(d, [])
    assert admission.held(d, 'Capt')
    with ClusterStore(c.state_dir) as disk:
        assert profiles.progress(disk.load_player('Capt')) == 12
        assert not disk.load_player_vault('Capt')[1]
        for name in ('Aria', 'Bryn'):
            assert profiles.progress(disk.load_player(name)) == (1 if mode == 'filtered' else 7)
            assert bool(disk.load_player_vault(name)[1]) is (mode != 'filtered')


def test_steady_sync_uses_one_bulk_export_and_keeps_new_quest(route, monkeypatch):
    _, d, _ = crew(route)
    original = d._sandbox_op
    exports = []

    def reply(op, *args, **kwargs):
        if op == 'vault_export':
            exports.append(args)
        return original(op, *args, **kwargs)

    monkeypatch.setattr(d, '_sandbox_op', reply)
    assert d.sync_vault_snapshots(clients=d.host.clients) == 3
    assert exports == [()]
    assert not d._held_profiles
    assert profiles.progress(d.cluster_store.load_player('Capt')) == 7


def test_snapshot_cannot_replace_new_native_record(route, monkeypatch):
    c, d, cap = crew(route)
    original = d._sandbox_op

    def reply(op, *args, **kwargs):
        result = original(op, *args, **kwargs)
        if op == 'vault_export':
            c.cluster_store.save_player_vault('Capt', '1008', 'TkVX')
        return result

    monkeypatch.setattr(d, '_sandbox_op', reply)
    assert d.sync_vault_snapshots(clients=d.host.clients) == 2
    assert c.cluster_store.load_player_vault('Capt') == ('1008', 'TkVX')
    assert profiles.progress(cap) == 7 and admission.held(d, 'Capt')


def test_weekly_pause_still_saves_other_players(route):
    c, d, _ = crew(route)
    d._weekly_refresh_required.add('Capt')
    assert d.sync_vault_snapshots(clients=d.host.clients) == 2
    assert not c.cluster_store.load_player_vault('Capt')[1]
    assert 'Capt' in d._weekly_refresh_required
    for name in ('Aria', 'Bryn'):
        assert profiles.progress(c.cluster_store.load_player(name)) == 7


def test_rejoin_after_eviction_reads_whole_binding(route, monkeypatch):
    c, d, _, row = route
    c.step_all()
    key, owner, payload = c.cluster_store.load_vault_record('Aria')
    assert key and owner and payload
    d.host.clients.clear()
    c.step_all()
    assert 'Aria' not in d.players
    monkeypatch.setitem(d._recently_evicted, 'Aria', 0.)
    d.host.clients.append(row)
    c.step_all()
    assert not c.recent_errors and not admission.held(d, 'Aria')
    assert d.players['Aria']['vault_b64'] == payload
    assert c.cluster_store.load_vault_record('Aria') == (key, owner, payload)


def test_newcomer_kit_does_not_flush_another_players_profile(route):
    c, d, _, row = route
    c.step_all()
    p = profiles.quest(d)
    profiles.other_save(d)
    d.host.clients.append(dict(id=9, name='Bryn', guest=dict(id=202, name='Bryn', level=3)))
    c.step_all()
    assert not c.recent_errors
    assert profiles.progress(p) == 7
    assert profiles.progress(c.cluster_store.load_player('Aria')) == 12
    assert admission.held(d, 'Aria') and not admission.held(d, 'Bryn')
    assert c.cluster_store.load_player_vault('Bryn')[1]


@pytest.mark.parametrize('mode', ['periodic', 'filtered', 'other_held'])
@pytest.mark.parametrize('when', ['before', 'during'])
def test_refresh_only_clean_revisions_seen_before_export(route, monkeypatch, mode, when):
    c, d, _, row = route
    p = profiles.quest(d, dirty=False)
    if mode == 'other_held':
        d._held_profiles.add('someone')
    if when == 'before':
        profiles.other_save(d)
    else:
        original = d._sandbox_op

        def reply(op, *args, **kwargs):
            result = original(op, *args, **kwargs)
            if op == 'vault_export':
                profiles.other_save(d)
            return result

        monkeypatch.setattr(d, '_sandbox_op', reply)
    count = d.sync_vault_snapshots(filter_name='Aria' if mode == 'filtered' else '', clients=[row])
    assert count == (1 if when == 'before' else 0)
    assert profiles.progress(c.cluster_store.load_player('Aria')) == 12
    assert profiles.progress(p) == (12 if when == 'before' else 1)
    assert admission.held(d, 'Aria') == (when == 'during')
