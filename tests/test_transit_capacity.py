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
