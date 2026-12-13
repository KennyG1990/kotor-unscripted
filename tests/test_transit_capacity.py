"""Seats promised by the coordinator must survive the gaps between server ticks."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import threading
from unittest.mock import Mock

import pytest

import test_travel_handoff

route = test_travel_handoff.route
SHIP = 'ebo_m12aa'


def guest(name, cid=8):
    return dict(id=cid, name=name, welcomed=True, guest=dict(id=200+cid, name=name))


def pick(cluster, source, name='Other', kind='ship'):
    return cluster._select_destination_shard_key(source, name, SHIP, SimpleNamespace(kind=kind, label='Ship'))[0]


@pytest.mark.parametrize('phase', ['arrival', 'pending', 'draining', 'boot'])
def test_last_seat_already_promised(route, phase):
    c, src, ship, first = route
    c.config.max_players = 1
    c.config.shard_port_span = 2
    if phase == 'arrival':
        assert c.request_player_transfer(src, first, SHIP)
    elif phase == 'boot':
        test_travel_handoff.ready_boot(route)
        assert c.request_player_transfer(src, first, SHIP)  # Same queue entry.
    else:
        queue = getattr(c._transit, phase)
        queue.append(dict(kind='ready', source_daemon=src, guest_entry=first, dest_key=SHIP, gname='Aria'))
    assert pick(c, src) is None
    c.config.shard_port_span = 3
    assert pick(c, src) == SHIP+'#2'


def test_raid_cannot_prefer_full_instance(route, monkeypatch):
    c, src, ship, first = route
    c.config.max_players = 2
    c.shards[SHIP]['last_clients'] = [guest('Friend')]
    monkeypatch.setattr(src, '_party_of', lambda name: dict(members=['Friend', 'Other']) if name == 'Other' else None)
    c.shards[SHIP+'#2'] = dict(daemon=object(), last_clients=[])
    try:
        assert pick(c, src, kind='raid') == SHIP
        c._transit.arrivals['aria'] = SHIP
        assert pick(c, src, kind='raid') == SHIP+'#2'
    finally:
        c.shards.pop(SHIP+'#2')


@pytest.mark.parametrize('stage', ['before', 'export', 'import', 'lost'])
def test_destination_must_still_have_room(route, stage, monkeypatch):
    c, src, ship, first = route
    c.config.max_players = 1
    original = src._sandbox_op
    importing = ship._sandbox_op
    calls = []

    def export(op, *args):
        result = original(op, *args)
        if op == 'vault_export' and stage == 'export':
            ship.host.clients = [guest('Visitor')]
        return result

    def accept(op, *args):
        calls.append(op)
        if op == 'vault_import' and stage == 'import':
            ship.host.clients = [guest('Visitor')]
        return importing(op, *args)

    if stage == 'before':
        ship.host.clients = [guest('Visitor')]
    with monkeypatch.context() as patch:
        patch.setattr(src, '_sandbox_op', export)
        patch.setattr(ship, '_sandbox_op', accept)
        if stage == 'lost':
            patch.setattr(ship.host, 'state', Mock(return_value={}))
        assert not c.request_player_transfer(src, first, SHIP)
    assert ('vault_import' in calls) == (stage == 'import')
    assert not src.host.redirects and not c._transit.arrivals
    ship.host.clients.clear()
    assert c.request_player_transfer(src, first, SHIP)


@pytest.mark.parametrize('cold', [False, True])
def test_two_concurrent_requests_cannot_claim_one_seat(route, cold, monkeypatch):
    c, src, ship, first = route
    second = guest('Lyra')
    src.host.clients.append(second)
    c.config.max_players = 1
    c.config.shard_port_span = 2
    c.async_shard_boot = False
    entered, release = threading.Event(), threading.Event()
    original = src._sandbox_op
    rec = c.shards[SHIP]

    def wait():
        entered.set()
        assert release.wait(8)

    def export(op, *args):
        if op == 'vault_export' and args[0] == 'Aria':
            wait()
        return original(op, *args)

    def spawn(plan):
        wait()
        return rec

    if cold:
        c.shards.pop(SHIP)
        monkeypatch.setattr(c, '_spawn_and_init_shard', spawn)
    else:
        monkeypatch.setattr(src, '_sandbox_op', export)
    with ThreadPoolExecutor(2) as pool:
        one = pool.submit(c.request_player_transfer, src, first, SHIP)
        try:
            assert entered.wait(4)
            two = pool.submit(c.request_player_transfer, src, second, SHIP)
            assert not two.result(timeout=3)
        finally:
            release.set()
        assert one.result(timeout=5)
    assert len(src.host.redirects) == 1
    assert list(c._transit.arrivals) == ['aria']


def test_mux_wait_retries_hold_one_seat_and_cancel_releases_it(route):
    c, src, _, first = route
    c.config.max_players = 1
    c.config.shard_port_span = 2
    mux = c._udp_mux = Mock()
    mux.resolve_client_addr.return_value = ('127.0.0.1', 40001)
    mux.is_ip_transfer_inflight.return_value = True
    for _ in range(2):
        assert c.request_player_transfer(src, first, SHIP)
        c._poll_pending_transfers()
        assert pick(c, src) is None
        assert len(c._pending_transfers) == 1
    src.host.clients.clear()
    mux.is_ip_transfer_inflight.return_value = False
    c._poll_pending_transfers()
    assert pick(c, src) == SHIP
    assert not src.host.redirects


def test_arrival_requires_native_name_and_counts_exactly_once(route):
    c, src, _, first = route
    first['name'] = 'Connection'
    src.host.vault_store['Connection'] = dict(name='Connection', token='700', b64='TElWRQ==')
    assert c.request_player_transfer(src, first, SHIP)
    c.config.max_players = 2
    c.config.shard_port_span = 2
    q = c._transit
    wrong = guest('Aria')
    c.shards[SHIP]['last_clients'] = [wrong]
    q.observe_arrivals(SHIP, [wrong], q.expires.copy())
    assert 'aria' in q.arrivals and pick(c, src) is None
    right = dict(wrong, name='Connection')
    c.shards[SHIP]['last_clients'] = [right]
    assert pick(c, src) == SHIP
    q.observe_arrivals(SHIP, [right], q.expires.copy())
    assert not q.arrivals and pick(c, src) == SHIP


def test_first_visible_arrival_does_not_block_second_waiter(route, monkeypatch):
    c, src, ship, first = route
    c.config.max_players = 2
    second = guest('Lyra')
    src.host.clients.append(second)
    for entry in [first, second]:
        c._pending_transfers.append(dict(kind='ready', source_daemon=src, guest_entry=entry,
                                         dest_key=SHIP, gname=entry['name']))
    dispatch = c._complete_player_transfer

    def show_arrival(source, entry, *args, **kwargs):
        result = dispatch(source, entry, *args, **kwargs)
        if result:
            ship.host.clients.append(dict(entry, welcomed=True))
        return result

    monkeypatch.setattr(c, '_complete_player_transfer', show_arrival)
    c._poll_pending_transfers()
    assert len(src.host.redirects) == 2
    assert not c._transit.draining


def test_optional_vault_cannot_ignore_momentary_capacity_refusal(route, monkeypatch):
    c, src, ship, first = route
    c.config.max_players = 1
    c.config.authoritative_vault = False
    original = ship.host.state
    reads = 0

    def changing(command):
        nonlocal reads
        if command == 'netstatus':
            reads += 1
            if reads == 2:
                return dict(clients=[guest('Visitor')])
        return original(command)

    monkeypatch.setattr(ship.host, 'state', changing)
    assert not c.request_player_transfer(src, first, SHIP)
    assert not src.host.redirects
    assert c.request_player_transfer(src, first, SHIP)


def test_same_character_different_waiter_cannot_take_second_seat(route):
    c, src, _, first = route
    c.config.max_players = 2
    replaced = dict(first, name='PriorConnection')
    c._pending_transfers.append(dict(kind='ready', source_daemon=src, guest_entry=replaced,
                                     dest_key=SHIP, gname='Aria'))
    assert not c.request_player_transfer(src, first, SHIP)
    assert not src.host.redirects
    c._poll_pending_transfers()
    assert c.request_player_transfer(src, first, SHIP)


@pytest.mark.parametrize('dispatch', [False, True])
def test_onward_transfer_cannot_steal_an_arrival(route, dispatch):
    c, src, ship, first = route
    first['name'] = 'Connection'
    src.host.vault_store['Connection'] = dict(name='Connection', token='700', b64='TElWRQ==')
    assert c.request_player_transfer(src, first, SHIP)
    c.config.authoritative_vault = False
    wrong = guest('Aria')
    ship.host.clients = [wrong]
    transfer = c._complete_player_transfer if dispatch else c.request_player_transfer
    assert not transfer(ship, wrong, 'danm13')
    assert c._transit.arrivals == {'aria': SHIP}
    right = dict(wrong, name='Connection')
    ship.host.clients = [right]
    assert transfer(ship, right, 'danm13')
    assert c._transit.arrivals == {'aria': 'danm13'}


def test_capacity_lost_during_final_profile_save_cancels_route(route, monkeypatch):
    c, src, ship, first = route
    c.config.max_players = 1
    mux = c._udp_mux = Mock()
    mux.resolve_client_addr.return_value = ('127.0.0.1', 40001)
    mux.is_ip_transfer_inflight.return_value = False
    mux.reserve_transfer.return_value = 'reserved'
    save = src._save_players
    filled = False

    def filling(*args, **kwargs):
        nonlocal filled
        save(*args, **kwargs)
        if not kwargs.get('write_vaults') and ship.host.vault_store:
            ship.host.clients = [guest('LateArrival')]
            filled = True

    with monkeypatch.context() as patch:
        patch.setattr(src, '_save_players', filling)
        assert not c.request_player_transfer(src, first, SHIP)
    assert filled
    mux.cancel_transfer.assert_called_once()
    assert not src.host.redirects and not c._transit.arrivals and not c._transit.active
    assert first in src.host.clients


def second_origin(cluster, key='Link', name='Bryn'):
    second = cluster.ensure_shard('korr_m33aa')['daemon']
    row = dict(id=7, name=key, guest=dict(id=200, name=name, level=3))
    second.host.clients = [row]
    second.host.vault_store[key] = dict(name=key, token='701', b64='TmV4dA==')
    return second, row


def split_origin(src, row):
    row['name'] = 'Link'
    src.host.vault_store['Link'] = dict(name='Link', token='700', b64='TElWRQ==')


@pytest.mark.parametrize('strict', [False, True])
@pytest.mark.parametrize('key,name', [('Link', 'Bryn'), ('Else', ' Aria '), ('lINK', 'Bryn')])
def test_redirect_reserves_both_identities_until_exact_arrival(route, strict, key, name):
    c, src, ship, first = route
    c.config.authoritative_vault = strict
    split_origin(src, first)
    second, row = second_origin(c, key, name)
    assert c.request_player_transfer(src, first, SHIP)
    saved = ship.host.vault_store['Link'].copy()
    assert not c.request_player_transfer(second, row, SHIP)
    assert not c._complete_player_transfer(second, row, SHIP)
    assert not second.host.redirects and ship.host.vault_store == {'Link': saved}
    q = c._transit
    assert q.arrivals == {'aria': SHIP}
    seen = dict(first, welcomed=True)
    wrong = dict(seen, guest=dict(id=200, name='ARIA'))
    q.observe_arrivals(SHIP, [wrong], q.expires.copy())
    assert 'aria' in q.arrivals
    ship.host.clients = [wrong]
    assert not c.request_player_transfer(ship, wrong, 'danm13')
    q.observe_arrivals(SHIP, [seen], q.expires.copy())
    assert not q.arrivals and not q.arrival_keys


@pytest.mark.parametrize('stage', ['boot', 'pending', 'draining', 'nat_wait'])
def test_conflicting_source_cannot_borrow_a_queued_connection(route, stage):
    c, src, ship, first = route
    c.config.authoritative_vault = False
    split_origin(src, first)
    second, row = second_origin(c)
    if stage == 'boot':
        test_travel_handoff.ready_boot(route)
    else:
        items = c._transit.draining if stage == 'draining' else c._transit.pending
        items.append(dict(kind=stage, source_daemon=src, guest_entry=first, gname='Aria', dest_key=SHIP))
    assert c.request_player_transfer(src, first, SHIP)
    assert not c.request_player_transfer(second, row, SHIP)
    assert not c._complete_player_transfer(second, row, SHIP)
    assert not second.host.redirects
    if stage == 'draining':
        c._transit.draining.clear()
    else:
        c._poll_pending_transfers()
        assert src.host.redirects


def test_pending_collision_protects_unsaved_quest_and_visitor_before_boarding(route):
    c, src, ship, first = route
    c.config.authoritative_vault = False
    split_origin(src, first)
    other, row = second_origin(c)
    assert c.request_player_transfer(other, row, SHIP)
    profile = src._ensure_player('Aria', mark_dirty=True)
    profile['visiting_ship_owner'] = 'Pilot'
    src._save_players(names=['Aria'])
    profile['active_faction_quest'] = dict(is_hidden=True, progress=7)
    src._dirty_players.add('Aria')
    bystander = src._ensure_player('Guest', mark_dirty=True)
    bystander['active_faction_quest'] = dict(progress=3)
    assert not src._board_ship('Aria', first, clients=[first])
    assert not src._travel_to_zone('Aria', SHIP, guest_entry=first)
    assert profile['visiting_ship_owner'] == 'Pilot'
    assert profile['active_faction_quest']['progress'] == 7
    assert {'Aria', 'Guest'} <= src._dirty_players
    assert bystander['active_faction_quest']['progress'] == 3
    assert not src.host.redirects


def test_simultaneous_origins_hold_native_key_and_release_after_failure(route, monkeypatch):
    c, src, ship, first = route
    c.config.authoritative_vault = False
    split_origin(src, first)
    second, row = second_origin(c)
    entered, release = threading.Event(), threading.Event()
    original = src._sandbox_op

    def export(op, *args):
        if op == 'vault_export':
            entered.set()
            assert release.wait(10)
            src.host.clients.clear()
        return original(op, *args)

    monkeypatch.setattr(src, '_sandbox_op', export)
    with ThreadPoolExecutor(2) as pool:
        one = pool.submit(c.request_player_transfer, src, first, SHIP)
        try:
            assert entered.wait(5)
            two = pool.submit(c.request_player_transfer, second, row, SHIP)
            assert not two.result(timeout=4)
        finally:
            release.set()
        assert not one.result(timeout=5)
    assert not c._transit.active and not c._transit.arrivals
    assert c.request_player_transfer(second, row, SHIP)


def test_reservation_namespaces_stay_independent_and_release_on_expiry(route):
    c, src, ship, first = route
    c.config.authoritative_vault = False
    split_origin(src, first)
    second, row = second_origin(c, 'Aria', 'Link')
    assert c.request_player_transfer(src, first, SHIP)
    assert c.request_player_transfer(second, row, SHIP)
    q = c._transit
    assert len(q.arrivals) == 2
    q.expire(max(q.expires.values()))
    assert not q.arrivals and not q.arrival_keys
    src.host.clients = [first]
    assert c.request_player_transfer(src, first, SHIP)


@pytest.mark.parametrize('role', ['ebon_board', 'ebon_ramp', 'galaxy_map', 'shuttle_term', 'fleet'])
def test_raw_travel_entry_rejects_reserved_key_before_profile_refresh(route, role):
    from kotor_player2 import mmo_ship_fleet

    c, src, ship, first = route
    split_origin(src, first)
    second, row = second_origin(c)
    assert c.request_player_transfer(second, row, SHIP)
    daemon = ship if role in ('ebon_ramp', 'galaxy_map', 'fleet') else src
    if daemon is ship:
        src.host.clients = []
        ship.host.clients = [first]
    profile = daemon._ensure_player('Aria', mark_dirty=True)
    profile['ship_planet'] = 'danm13'
    daemon._save_players(names=['Aria'])
    profile['active_faction_quest'] = dict(progress=7)
    if role == 'fleet':
        ok, _ = mmo_ship_fleet.shuttle_to_ship(daemon, first, 'Aria', 'ebon')
        assert not ok
    else:
        event = dict(clientId=7, player='Link', actorId=200, targetId=800, role=role)
        daemon._poll_interactions([first], {}, 1, polled_events=[event])
    assert profile['active_faction_quest'] == dict(progress=7)
    assert not daemon._pending_menus and not daemon.host.redirects


@pytest.mark.parametrize('menu', [True, False])
@pytest.mark.parametrize('cached,saved', [('Aria', 'Aria'), ('Nia', 'Aria'), ('ARIA', '')])
def test_crew_conflict_does_not_refresh_captain(route, menu, cached, saved):
    c, src, ship, first = route
    other, row = second_origin(c)
    assert c.request_player_transfer(other, row, SHIP)
    src.host.clients.clear()
    ship.host.clients = [first, dict(guest('Nia'), name='Link')]
    ship.parties[1] = dict(id=1, leader=cached, members=['Aria', 'Nia'])
    captain = ship._ensure_player('Aria', mark_dirty=True)
    captain.update(ship_planet='danm13', party_id=1, party_leader=saved)
    ship._save_players(names=['Aria'])
    captain['active_faction_quest'] = dict(progress=4)
    if menu:
        event = dict(clientId=7, player='Aria', actorId=200, targetId=800, role='ebon_ramp')
        ship._poll_interactions(ship.host.clients, {}, 1, polled_events=[event])
    else:
        assert not ship._disembark_ebon_hawk_crew('Aria', first, 'danm13', ship.host.clients)
    assert captain['active_faction_quest'] == dict(progress=4)
    assert not ship.host.redirects and not ship._pending_menus


def test_repeat_click_and_other_destination_do_not_resave_before_dispatch(route, monkeypatch):
    c, src, ship, first = route
    c._pending_transfers.append(dict(kind='ready', source_daemon=src, guest_entry=first,
                                     gname='Aria', dest_key=SHIP))
    save = Mock(wraps=src._save_players)
    monkeypatch.setattr(src, '_save_players', save)
    assert c.request_player_transfer(src, first, SHIP)
    assert not c.request_player_transfer(src, first, 'korr_m33aa')
    assert not src._travel_to_zone('Aria', 'korr_m33aa', guest_entry=first, bypass_cross_planet_check=True)
    assert not src._board_ship('Aria', first, clients=[first])
    save.assert_not_called()
    assert len(c._pending_transfers) == 1
    c._poll_pending_transfers()
    assert len(src.host.redirects) == 1


def test_passenger_can_leave_solo_while_other_crew_member_has_a_reservation(route):
    c, src, ship, first = route
    other, row = second_origin(c)
    assert c.request_player_transfer(other, row, SHIP)
    src.host.clients.clear()
    ship.host.clients = [first, dict(guest('Nia'), name='Link')]
    ship.parties[1] = dict(id=1, leader='Aria', members=['Aria', 'Nia', 'Capt'])
    for member in ('Aria', 'Capt'):
        ship._ensure_player(member, mark_dirty=True).update(
            ship_planet='danm13', party_id=1, party_leader='Capt')
    ship._save_players(names=['Aria', 'Capt'])
    assert ship._disembark_ebon_hawk_crew('Aria', first, 'danm13', ship.host.clients)
    assert len(ship.host.redirects) == 1 and ship.host.redirects[0][0] == '7'
    assert ship.host.clients[0]['guest']['name'] == 'Nia'
