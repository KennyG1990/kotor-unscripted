"""Ship interactions must keep local quest progress without overwriting another save."""
import json
import subprocess
import sys

import pytest

import test_travel_handoff
from kotor_player2 import mmo_comlink, mmo_ship_fleet as fleet, network_access
from kotor_player2.mmo_server import admission

route = test_travel_handoff.route


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(network_access, 'detect_lan_ipv4', lambda: '127.0.0.1')


def quest(d, name='Aria', *, dirty=True, **fields):
    p = d._ensure_player(name, mark_dirty=True)
    p.update(ship_planet='danm13', active_faction_quest={'progress': 1}, **fields)
    d._save_players(names=[name])
    if dirty:
        p['active_faction_quest']['progress'] = 7
    return p


def progress(p):
    return p['active_faction_quest']['progress']


def click(d, row, role):
    event = dict(clientId=row['id'], player=row['name'], actorId=row['guest']['id'],
                 targetId=800, role=role)
    d._poll_interactions([row], {}, 1, polled_events=[event])
    return bool(d._pending_menus)


def other_save(d, name='Aria'):
    store = d.cluster_store
    row = store.load_player(name)
    row['active_faction_quest']['progress'] = 12
    store.save_players({name: row})


@pytest.mark.parametrize('role', ['ebon_board', 'ebon_ramp', 'galaxy_map', 'shuttle_term',
                                  'hangar', 'fleet', 'staging', 'crew', 'upgrades'])
def test_menu_and_payroll_keep_local_quest(route, role):
    _, src, ship, row = route
    d = ship if role in ('ebon_ramp', 'galaxy_map') else src
    if d is ship:
        src.host.clients.clear()
        ship.host.clients = [row]
    p = quest(d)
    for _ in range(2):
        d._pending_menus.clear()
        if role in ('hangar', 'fleet', 'staging', 'crew', 'upgrades'):
            assert getattr(mmo_comlink, f'open_ship_{role}_menu')(d, 7, 'Aria', row)
        else:
            assert click(d, row, role)
        assert d.players['Aria'] is p and progress(p) == 7
        assert progress(d.cluster_store.load_player('Aria')) == 1
    fleet.process_crew_payroll(d, 'Aria', guest=row['guest'])
    assert progress(p) == 7
    d._save_players()
    assert progress(d.cluster_store.load_player('Aria')) == 7


def test_due_payroll_keeps_progress(route):
    _, d, _, row = route
    p = quest(d, ship_fuel_escrow=5000,
              ship_crew={'quartermaster': dict(rank=1, last_payroll_at=100, paused=False)})
    assert fleet.process_crew_payroll(d, 'Aria', guest=row['guest'], now_ts=200, payroll_interval_sec=100)
    saved = d.cluster_store.load_player('Aria')
    assert saved['ship_fuel_escrow'] < 5000 and progress(saved) == progress(p) == 7


@pytest.mark.parametrize('shuttle', [False, True])
def test_transfer_reopened_from_another_process(route, shuttle):
    c, d, _, row = route
    quest(d)
    other = quest(d, 'Bryn')
    if shuttle:
        assert fleet.shuttle_to_ship(d, row, 'Aria', clients=[row])[0]
    else:
        assert d._board_ship('Aria', row, clients=[row])
    assert d.host.redirects
    assert progress(other) == 7 and progress(c.cluster_store.load_player('Bryn')) == 1
    with c.cluster_store.lock, c.cluster_store._use_conn_unlocked() as db:
        path = db.execute('PRAGMA database_list').fetchone()[2]
    read = """import sqlite3, sys
with sqlite3.connect(sys.argv[1]) as db:
    print(db.execute("SELECT profile_json FROM players WHERE name='Aria'").fetchone()[0])
"""
    assert progress(json.loads(subprocess.check_output([sys.executable, '-c', read, path], timeout=10))) == 7


def test_newer_disk_with_clean_but_flagged_cache(route):
    _, d, _, row = route
    p = quest(d, dirty=False)
    assert 'Aria' in d._dirty_players
    other_save(d)
    assert click(d, row, 'ebon_board')
    assert progress(p) == 12
    assert d._board_ship('Aria', row, clients=[row])
    assert progress(d.cluster_store.load_player('Aria')) == 12


@pytest.mark.parametrize('cause', ['changed', 'removed', 'held', 'weekly', 'owner'])
@pytest.mark.parametrize('action', ['board', 'menu', 'payroll', 'shuttle'])
def test_conflict_never_replaces_either_version(route, cause, action):
    _, d, _, row = route
    p = quest(d)
    store = d.cluster_store
    version = d._profile_versions['Aria']
    if cause == 'changed':
        other_save(d)
    elif cause == 'removed':
        with store.transaction() as db:
            db.execute("DELETE FROM players WHERE name='Aria'")
    elif cause == 'held':
        d._held_profiles.add('aria')
    elif cause == 'weekly':
        d._weekly_refresh_required.add('Aria')
    else:
        p.update(vault_connection='Aria', owner_token='701', vault_b64='T0xE')
        store.save_player_vault('Aria', '702', 'TkVX')
    disk = store.load_player('Aria', include_vault=True)
    if action == 'board':
        assert not d._board_ship('Aria', row, clients=[row])
    elif action == 'shuttle':
        assert not fleet.shuttle_to_ship(d, row, 'Aria', clients=[row])[0]
    elif action == 'menu':
        assert not click(d, row, 'ebon_board')
    else:
        assert not fleet.process_crew_payroll(d, 'Aria', guest=row['guest'])
    assert not d.host.redirects and not d._pending_menus
    assert progress(p) == 7 and d._profile_versions['Aria'] == version
    assert admission.held(d, 'Aria') or 'Aria' in d._weekly_refresh_required
    assert store.load_player('Aria', include_vault=True) == disk
    d.host.clients.clear()
    admission.select(d, [])
    if 'Aria' not in d._weekly_refresh_required:
        d._save_players()
    if cause == 'held':
        assert not admission.held(d, 'Aria')
        disk['active_faction_quest']['progress'] = 7
    assert progress(p) == 7 and store.load_player('Aria', include_vault=True) == disk


@pytest.mark.parametrize('conflict', [False, True])
def test_chart_checks_whole_crew_before_mutation(route, conflict):
    _, src, d, row = route
    src.host.clients.clear()
    d.host.clients = [row]
    d.parties[1] = dict(id=1, leader='Aria', members=['Aria', 'Bryn'])
    cap, crew = [quest(d, name, party_id=1, party_leader='Aria') for name in ('Aria', 'Bryn')]
    bystander = quest(d, 'Other')
    if conflict:
        other_save(d, 'Bryn')
    assert d._chart_ebon_hawk_course('Aria', 'korr_m33aa', [row]) is not conflict
    assert cap['ship_planet'] == crew['ship_planet'] == ('danm13' if conflict else 'korr_m33aa')
    assert progress(cap) == progress(crew) == progress(bystander) == 7
    assert progress(d.cluster_store.load_player('Other')) == 1
    assert progress(d.cluster_store.load_player('Bryn')) == (12 if conflict else 7)


def test_passenger_does_not_reset_captain(route):
    _, src, d, row = route
    src.host.clients.clear()
    d.host.clients = [row]
    d.parties[1] = dict(id=1, leader='Capt', members=['Aria', 'Capt'])
    quest(d, party_id=1, party_leader='Capt')
    captain = quest(d, 'Capt', party_id=1, party_leader='Capt')
    assert click(d, row, 'ebon_ramp')
    assert progress(captain) == 7 and progress(d.cluster_store.load_player('Capt')) == 1



def test_deferred_dispatch_cannot_overwrite_quest(route):
    c, d, _, row = route
    p = quest(d)
    c._pending_transfers.append(dict(kind='ready', source_daemon=d, guest_entry=row,
                                     gname='Aria', dest_key='ebo_m12aa'))
    other_save(d)
    c._poll_pending_transfers()
    assert not d.host.redirects and progress(p) == 7
    assert progress(d.cluster_store.load_player('Aria')) == 12


@pytest.mark.parametrize('strict', [True, False])
@pytest.mark.parametrize('when', ['export', 'phase'])
def test_another_save_while_host_replies(route, monkeypatch, strict, when):
    c, d, ship, row = route
    c.config.authoritative_vault = strict
    p = quest(d)
    area = d if when == 'export' else ship
    original = area._sandbox_op
    seen = []
    def reply(op, *args, **kwargs):
        result = original(op, *args, **kwargs)
        if op == ('vault_export' if when == 'export' else 'phase'):
            seen.append(op)
            other_save(d)
        return result
    monkeypatch.setattr(area, '_sandbox_op', reply)
    assert not c.request_player_transfer(d, row, 'ebo_m12aa')
    assert seen and not d.host.redirects
    d._save_players()
    assert progress(p) == 7 and progress(d.cluster_store.load_player('Aria')) == 12


def test_raid_eligibility_preserves_quest_and_bystander(route):
    _, d, _, row = route
    p = quest(d, reputation={'jedi_order': 260}, hidden_completed=['jedi_order'])
    quest(d, 'Other')
    d.config.enforce_raid_attunement = True
    assert not d._raid_attunement_block('raid_star_forge', 'Aria', row, ['Aria'])
    saved = d.cluster_store.load_player('Aria')
    assert 'star_forge' in saved['raid_attunements']
    assert progress(p) == progress(saved) == 7
    assert progress(d.cluster_store.load_player('Other')) == 1


def test_blocked_menu_does_not_drop_the_next_players_click(route):
    _, d, _, row = route
    quest(d)
    other_save(d)
    other = dict(id=8, name='Bryn', guest=dict(id=201, name='Bryn', level=3))
    d.host.clients.append(other)
    events = [dict(clientId=r['id'], player=r['name'], actorId=r['guest']['id'],
                   targetId=800, role='ebon_board') for r in (row, other)]
    d._poll_interactions([row, other], {}, 1, polled_events=events)
    assert 8 in d._pending_menus and 7 not in d._pending_menus


@pytest.mark.parametrize('strict', [True, False])
@pytest.mark.parametrize('token', ['701', '702'])
def test_legacy_vault_change_during_export_survives_departure(route, monkeypatch, strict, token):
    c, d, _, row = route
    c.config.authoritative_vault = strict
    p = quest(d)
    p.update(owner_token='701', vault_b64='T0xE')
    d._save_players(names=['Aria'], write_vaults=True)
    p['active_faction_quest']['progress'] = 8
    original = d._sandbox_op

    def reply(op, *args, **kwargs):
        result = original(op, *args, **kwargs)
        if op == 'vault_export':
            c.cluster_store.save_player_vault('Aria', token, 'TkVX')
        return result

    monkeypatch.setattr(d, '_sandbox_op', reply)
    assert not c.request_player_transfer(d, row, 'ebo_m12aa')
    assert not d.host.redirects
    d.host.clients.clear()
    admission.select(d, [])
    d._save_players()
    assert c.cluster_store.load_player_vault('Aria') == (token, 'TkVX')
    assert progress(p) == 8 and progress(c.cluster_store.load_player('Aria')) == 7
    assert admission.held(d, 'Aria')


@pytest.mark.parametrize('visitor_mode', [True, False])
def test_paused_captain_does_not_interrupt_other_guests(route, visitor_mode):
    _, src, d, row = route
    src.host.clients.clear()
    visitor = dict(id=8, name='Bryn', guest=dict(id=201, name='Bryn', level=3))
    d.host.clients = [row, visitor]
    if visitor_mode:
        quest(d, visiting_ship_owner='Capt')
        captain = quest(d, 'Capt', ship_guest_invites=['Aria'])
    else:
        d.parties[1] = dict(id=1, leader='Capt', members=['Aria', 'Capt'])
        quest(d, party_id=1, party_leader='Capt')
        captain = quest(d, 'Capt', party_id=1, party_leader='Capt')
    other_save(d, 'Capt')
    assert not click(d, row, 'ebon_ramp')
    assert admission.held(d, 'Capt')
    d._sync_guest_party_and_pvp(d.host.clients, 100., force=True)
    d._publish_mmo_hud(d.host.clients, {}, 100.)
    assert 'Bryn' in d._synced_phase
    if visitor_mode:
        assert d.players['Aria']['visiting_ship_owner'] == 'Capt'
    assert progress(captain) == 7 and progress(d.cluster_store.load_player('Capt')) == 12
    assert not d.host.redirects


def test_shared_store_does_not_reenter_plain_lock(route, monkeypatch):
    import threading
    from kotor_player2.mmo_server import travel_profiles

    class TimedLock:
        def __init__(self):
            self.lock = threading.Lock()

        def acquire(self):
            assert self.lock.acquire(timeout=0.3), 'nested acquisition of shared player lock'
            return True

        def release(self):
            self.lock.release()

        __enter__ = acquire

        def __exit__(self, *_):
            self.release()

    c, d, _, row = route
    lock = TimedLock()
    monkeypatch.setattr(c.cluster_store, 'lock', lock)
    monkeypatch.setattr(d, 'shared_players_lock', lock)
    p = travel_profiles.read(d, 'Aria')
    p['active_faction_quest'] = {'progress': 7}
    travel_profiles.save(d, ['Aria'])
    assert d._board_ship('Aria', row, clients=[row])
    assert progress(c.cluster_store.load_player('Aria')) == 7


@pytest.mark.parametrize('strict', [True, False])
def test_vault_created_during_export_survives(route, monkeypatch, strict):
    c, d, _, row = route
    c.config.authoritative_vault = strict
    p = quest(d)
    original = d._sandbox_op

    def reply(op, *args, **kwargs):
        result = original(op, *args, **kwargs)
        if op == 'vault_export':
            c.cluster_store.save_player_vault('Aria', str(result['players'][0]['token']), 'TkVX')
        return result

    monkeypatch.setattr(d, '_sandbox_op', reply)
    assert not c.request_player_transfer(d, row, 'ebo_m12aa')
    assert not d.host.redirects
    d.host.clients.clear()
    admission.select(d, [])
    d._save_players()
    assert c.cluster_store.load_player_vault('Aria')[1] == 'TkVX'
    assert progress(p) == 7 and progress(c.cluster_store.load_player('Aria')) == 1


def test_passive_visitor_cannot_suspend_later_guests(route):
    _, src, d, row = route
    src.host.clients.clear()
    captain = dict(id=8, name='Capt', guest=dict(id=201, name='Capt', level=3))
    guest = dict(id=9, name='Bryn', guest=dict(id=202, name='Bryn', level=3))
    d.host.clients = [row, captain, guest]
    quest(d, visiting_ship_owner='Capt')
    cap = quest(d, 'Capt', ship_guest_invites=['Aria'])
    other_save(d, 'Capt')
    d._sync_guest_party_and_pvp(d.host.clients, 100., force=True)
    d._publish_mmo_hud(d.host.clients, {}, 100.)
    assert 'Bryn' in d._synced_phase and progress(cap) == 7
    assert not click(d, row, 'ebon_ramp')
    assert admission.held(d, 'Capt')
    assert progress(d.cluster_store.load_player('Capt')) == 12
