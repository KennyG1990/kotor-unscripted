"""Live identities at the Ebon Hawk transfer boundaries, with disposable hosts."""
import base64
import json
from unittest.mock import Mock

import pytest

import test_travel_handoff
from kotor_player2 import network_access

route = test_travel_handoff.route
SHIP = 'ebo_m12aa'


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(network_access, 'detect_lan_ipv4', lambda: '127.0.0.1')


def other(key='Second', name='Bryn'):
    return dict(id=8, name=key, guest=dict(id=208, name=name, level=4))


@pytest.mark.parametrize('strict', [False, True])
@pytest.mark.parametrize('conflict', ['character', 'connection', 'waiting', 'malformed', 'held', 'held_key'])
def test_occupied_destination_preserves_both_players_and_allows_retry(route, strict, conflict):
    c, src, ship, row = route
    c.config.authoritative_vault = strict
    row['name'] = 'Link'
    src.host.vault_store['Link'] = dict(name='Link', token='700', b64='TElWRQ==')
    old = dict(name='Link', token='111', b64='T0xE')
    ship.host.vault_store['Link'] = old.copy()
    if conflict == 'held':
        ship._held_profiles.add('aria')
    elif conflict == 'held_key':
        ship._ensure_player('Bryn')['vault_connection'] = 'Link'
        ship._held_profiles.add('bryn')
    else:
        ship.host.clients = [dict(
            character=other(name=' ARIA '), connection=other(key=' link '),
            waiting=dict(id=8, name='Link'), malformed=dict(id=8, name=5)
        )[conflict]]
    assert not c.request_player_transfer(src, row, SHIP)
    assert not src.host.redirects and row in src.host.clients
    assert ship.host.vault_store['Link'] == old
    assert not ship.host.expected_phases and not c._transit.arrivals
    assert not c._transit.active
    ship._held_profiles.clear()
    # Character and connection are separate namespaces. A crossed pair is valid.
    ship.host.clients = [other(key='Aria', name='Link')]
    assert c.request_player_transfer(src, row, SHIP)
    assert src.host.redirects and ship.host.clients[0]['name'] == 'Aria'
    assert ship.host.vault_store['Link']['token'] == '700'


@pytest.mark.parametrize('key,name', [('Else', ' Aria '), (' ARIA ', 'Else')])
def test_padded_source_alias_during_export(route, monkeypatch, key, name):
    c, src, ship, row = route
    original = src._sandbox_op

    def export(op, *args):
        result = original(op, *args)
        if op == 'vault_export':
            src.host.clients.append(other(key, name))
        return result

    monkeypatch.setattr(src, '_sandbox_op', export)
    assert not c.request_player_transfer(src, row, SHIP)
    assert not ship.host.vault_store and not src.host.redirects
    assert not c.cluster_store.load_player_vault('Aria')[1]


@pytest.mark.parametrize('when', ['export', 'import', 'refresh', 'final'])
@pytest.mark.parametrize('strict', [False, True])
def test_late_occupant_cancels_transfer_and_keeps_quest(route, monkeypatch, when, strict):
    c, src, ship, row = route
    c.config.authoritative_vault = strict
    mux = c._udp_mux = Mock()
    mux.resolve_client_addr.return_value = ('127.0.0.1', 40001)
    mux.is_ip_transfer_inflight.return_value = False
    mux.reserve_transfer.return_value = 'reserved'
    quest = dict(is_hidden=True)
    src._ensure_player('Aria')['active_faction_quest'] = quest
    src._save_players(names=['Aria'])
    ship._ensure_player('Aria')['vault_b64'] = 'prior'
    export, accept = src._sandbox_op, ship._sandbox_op
    save, refresh = src._save_players, src._ship_instance_for

    def occupy():
        ship.host.clients = [other(key='Aria')]

    def operation(op, *args):
        result = export(op, *args)
        if when == 'export' and op == 'vault_export':
            occupy()
        return result

    def destination(op, *args):
        result = accept(op, *args)
        if when == 'import' and op == 'vault_import':
            occupy()
        return result

    def owner(*args, **kwargs):
        result = refresh(*args, **kwargs)
        if when == 'refresh':
            occupy()
        return result

    def store(*args, **kwargs):
        save(*args, **kwargs)
        if when == 'final' and src.players['Aria']['active_faction_quest'] is None:
            occupy()

    with monkeypatch.context() as patch:
        patch.setattr(src, '_sandbox_op', operation)
        patch.setattr(ship, '_sandbox_op', destination)
        patch.setattr(src, '_ship_instance_for', owner)
        patch.setattr(src, '_save_players', store)
        assert not c.request_player_transfer(src, row, SHIP)
    assert ship.host.clients
    mux.cancel_transfer.assert_called_once()
    assert not src.host.redirects and not c._transit.arrivals and not c._transit.active
    assert c.cluster_store.load_player('Aria')['active_faction_quest'] == quest
    if when != 'final':
        assert not ship.host.expected_phases
    if when in ('export', 'import'):
        assert ship.players['Aria']['vault_b64'] == 'prior'
    if when == 'export':
        assert not ship.host.vault_store and not c.cluster_store.load_player_vault('Aria')[1]
    ship.host.clients.clear()
    assert c.request_player_transfer(src, row, SHIP)


def test_failed_optional_sync_never_seeds_an_old_connection(route, monkeypatch):
    c, src, ship, row = route
    c.config.authoritative_vault = False
    ship.host.clients = [other(key='Former')]
    c.cluster_store.save_players({'Aria': dict(vault_connection='Former', owner_token='111',
                                               vault_b64='T0xE')}, write_vaults=True)
    monkeypatch.setattr(src, 'sync_vault_snapshots', lambda **kwargs: 0)
    assert c.request_player_transfer(src, row, SHIP)
    assert src.host.redirects
    assert not ship.host.vault_store


@pytest.mark.parametrize('key,token', [('Former', '1007'), ('Aria', '111')])
def test_optional_seed_must_match_fresh_binding(route, monkeypatch, key, token):
    c, src, ship, row = route
    c.config.authoritative_vault = False
    ship.host.clients = [other(key='Former')]
    store = c.cluster_store
    for field in ('load_vault_record_unlocked', 'load_vault_record'):
        monkeypatch.setattr(store, field, lambda name: (key, token, 'T0xE'))
    assert c.request_player_transfer(src, row, SHIP)
    assert src.host.redirects and not ship.host.vault_store


def test_prior_held_session_keeps_key_without_cached_vault(route):
    c, src, ship, row = route
    ship._held_profiles.add('bryn')
    ship._guest_sessions['Bryn'] = other(key=' Aria ')
    assert not c.request_player_transfer(src, row, SHIP)
    assert not src.host.redirects and not ship.host.vault_store


def test_malformed_source_cannot_establish_unique_traveller(route):
    c, src, ship, row = route
    src.host.clients.append(dict(id=8, name=False))
    assert not c.request_player_transfer(src, row, SHIP)
    assert not src.host.redirects and not ship.host.vault_store


def test_source_change_during_import_preserves_cached_vault(route, monkeypatch):
    c, src, ship, row = route
    ship._ensure_player('Aria')['vault_b64'] = 'prior'
    accept = ship._sandbox_op

    def replace(op, *args):
        result = accept(op, *args)
        if op == 'vault_import':
            row['guest']['id'] += 1
        return result

    monkeypatch.setattr(ship, '_sandbox_op', replace)
    assert not c.request_player_transfer(src, row, SHIP)
    assert ship.players['Aria']['vault_b64'] == 'prior'
    assert not src.host.redirects


def test_optional_read_collision_preserves_unsaved_destination_fields(route, monkeypatch):
    c, src, ship, row = route
    c.config.authoritative_vault = False
    store = c.cluster_store
    ship._ensure_player('Aria')['unsaved'] = True

    def load(name):
        ship.host.clients = [other(name='Aria')]
        return 'Aria', '1007', 'RkFLRV9WQVVMVA=='

    for method in ('load_vault_record_unlocked', 'load_vault_record'):
        monkeypatch.setattr(store, method, load)
    assert not c.request_player_transfer(src, row, SHIP)
    assert not ship.host.vault_store and not src.host.redirects
    assert ship.players['Aria']['unsaved']


def test_optional_travel_cannot_delay_another_players_checkpoint(route):
    c, src, ship, row = route
    c.config.authoritative_vault = False
    src.host.clients.append(other())
    src._last_vault_sync = 2.0
    assert c.request_player_transfer(src, row, SHIP)
    assert 'Aria' in ship.host.vault_store
    assert src._last_vault_sync == 2.0


def test_one_bad_source_read_after_optional_export_stops_travel(route, monkeypatch):
    c, src, ship, row = route
    c.config.authoritative_vault = False
    export, read = src._sandbox_op, src.host.state
    exported = False

    def operation(op, *args):
        nonlocal exported
        result = export(op, *args)
        if op == 'vault_export':
            exported = True
        return result

    def roster(command):
        nonlocal exported
        if exported and command == 'netstatus':
            exported = False
            return dict(clients=None)
        return read(command)

    monkeypatch.setattr(src, '_sandbox_op', operation)
    monkeypatch.setattr(src.host, 'state', roster)
    assert not c.request_player_transfer(src, row, SHIP)
    assert not ship.host.vault_store and not src.host.redirects


@pytest.mark.parametrize('strict', [True, False])
@pytest.mark.parametrize('fault', ['refused', 'empty', 'missing_marker', 'bad_key', 'bad_character',
                                   'bad_token', 'no_ack', 'transport'])
def test_guarded_arrival_requires_exact_receipt_without_replay(route, monkeypatch, strict, fault):
    c, src, ship, row = route
    c.config.authoritative_vault = strict
    row['name'] = 'Link'
    src.host.vault_store['Link'] = dict(name='Link', token='700', b64='TElWRQ==')
    ship._vault_arrival = True
    ship.host.clients = [other(), dict(id=9, name='Loading')]
    ship._ensure_player('Aria')['vault_b64'] = 'prior'
    original = ship._sandbox_op
    attempts = []

    def reply(op, *args, **kwargs):
        if op not in ('vault_import', 'vault_arrive'):
            return original(op, *args, **kwargs)
        attempts.append(op)
        assert op == 'vault_arrive' and kwargs == dict(require_receipt=True)
        assert args[:3] == ('Link', '700', 'TElWRQ==')
        assert json.loads(base64.b64decode(args[3])) == [
            'Aria', [[8, 'Second', 'Bryn'], [9, 'Loading', None]]]
        ack = dict(ok=True, arrived=True, name='Link', character='Aria', token='700')
        if len(attempts) > 1:
            return ack
        if fault == 'transport':
            raise RuntimeError('disconnected')
        if fault == 'empty':
            return {}
        return dict(ack, **dict(refused=dict(ok=False), missing_marker=dict(arrived=1),
                                bad_key=dict(name='Aria'), bad_character=dict(character='Link'),
                                bad_token=dict(token=700), no_ack=dict(ok=1))[fault])

    monkeypatch.setattr(ship, '_sandbox_op', reply)
    assert not c.request_player_transfer(src, row, SHIP)
    assert attempts == ['vault_arrive'] and not src.host.redirects
    assert not c._transit.arrivals and not ship.host.expected_phases
    assert ship.players['Aria']['vault_b64'] == 'prior'
    assert c.request_player_transfer(src, row, SHIP)
    assert attempts == ['vault_arrive', 'vault_arrive']
    assert src.host.redirects and ship.players['Aria']['vault_b64'] == 'TElWRQ=='


@pytest.mark.parametrize('strict', [True, False])
def test_capability_advertised_before_first_tick_and_not_downgraded(route, monkeypatch, strict):
    c, src, ship, row = route
    ship.config.authoritative_vault = strict
    original = ship._sandbox_op
    capability = True

    def command(op, *args, **kwargs):
        if op == 'vault_mode':
            return dict(ok=True, strict=strict, vaultArrival=capability)
        return original(op, *args, **kwargs)

    monkeypatch.setattr(ship, '_sandbox_op', command)
    ship.initialize_world()
    assert ship._vault_arrival is True
    capability = 'yes'
    ship.initialize_world()
    assert ship._vault_arrival is True


def test_guarded_optional_seed_sends_only_the_exact_export(route, monkeypatch):
    c, src, ship, row = route
    c.config.authoritative_vault = False
    ship._vault_arrival = True
    store = c.cluster_store
    attempts = []
    original = ship._sandbox_op

    def command(op, *args, **kwargs):
        if op in ('vault_import', 'vault_arrive'):
            attempts.append((op, args[2]))
            return dict(ok=True, arrived=True, name='Aria', character='Aria', token='1007')
        return original(op, *args, **kwargs)

    monkeypatch.setattr(ship, '_sandbox_op', command)
    for field in ('load_vault_record_unlocked', 'load_vault_record'):
        monkeypatch.setattr(store, field, lambda name: ('Aria', '1007', 'T0xE'))
    assert c.request_player_transfer(src, row, SHIP)
    assert attempts == [('vault_arrive', 'RkFLRV9WQVVMVA==')]
    assert src.host.redirects
