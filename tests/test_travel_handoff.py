"""STAB-1. Exercise the ship and the actual coordinator without starting game processes."""
from concurrent.futures import Future, ThreadPoolExecutor
import threading
import time
from unittest.mock import ANY, Mock

import pytest

from kotor_player2.sandbox_cluster import SandboxClusterCoordinator
from kotor_player2.sandbox_server import SandboxServerConfig
from test_sandbox_server import FakeDedicatedHost, _make_fake_mod_root


@pytest.fixture
def route(tmp_path):
    root = _make_fake_mod_root(tmp_path / 'mod')
    modules = root / 'test-install' / 'modules'
    modules.mkdir(parents=True, exist_ok=True)
    for zone in ('danm13', 'ebo_m12aa', 'korr_m33aa'):
        (modules / (zone + '.rim')).write_bytes(b'RIM ')

    def spawn(cfg, folder):
        host = FakeDedicatedHost(module=cfg.zone_id)
        host.clients = []
        return dict(host=host, proc=None, log_handle=None, runtime_dir=folder, control_port=0)

    cfg = SandboxServerConfig(zone_id='danm13', bot_count=0, authoritative_vault=True).clean()
    cluster = SandboxClusterCoordinator(root, tmp_path / 'cluster', cfg, shard_spawner=spawn)
    try:
        src = cluster.ensure_shard('danm13')['daemon']
        ship = cluster.ensure_shard('ebo_m12aa')['daemon']
        guest = dict(id=7, name='Aria', guest=dict(id=200, name='Aria', level=3))
        src.host.clients = [guest]
        yield cluster, src, ship, guest
    finally:
        cluster._udp_mux = None
        cluster.shutdown()


@pytest.mark.parametrize('fault', ['refused', 'exception', 'wrong_name', 'wrong_token', 'empty',
                                   'stale', 'missing_token', 'disconnected', 'save', 'phase', 'redirect'])
def test_board_only_after_acceptance(route, monkeypatch, fault):
    cluster, src, ship, guest = route
    original = ship._sandbox_op
    src._ensure_player('Aria')['vault_b64'] = 'OLD'
    src._ensure_player('Aria')['owner_token'] = '1234'
    src._ensure_player('Aria')['active_faction_quest'] = {'is_hidden': True}
    src._save_players(names=['Aria'], write_vaults=True)
    mux = Mock(packets_dropped=0, packets_forwarded=0, transfer_matches=0, transfer_mismatches=0)
    mux.is_ip_transfer_inflight.return_value = False
    mux.resolve_client_addr.return_value = ('127.0.0.1', 50123)
    mux.reserve_transfer.return_value = 'reserved'
    cluster._udp_mux = mux

    def destination(op, *args):
        if op == 'phase' and fault == 'phase':
            return dict(ok=True, player='Other', phase_id=args[-1])
        if op == 'vault_import':
            if fault == 'exception':
                raise RuntimeError('simulated refusal')
            if fault == 'refused':
                return {'ok': False}
            if fault == 'empty':
                return {'ok': True}
            if fault == 'wrong_name':
                return dict(ok=True, name='Other', token=args[1])
            if fault == 'wrong_token':
                return dict(ok=True, name=args[0], token='999')
        return original(op, *args)

    with monkeypatch.context() as scoped:
        scoped.setattr(ship, '_sandbox_op', destination)
        if fault == 'redirect':
            command = src._sandbox_op
            def refuse_redirect(op, *args):
                if op == 'redirect':
                    return {'ok': False}
                return command(op, *args)
            scoped.setattr(src, '_sandbox_op', refuse_redirect)
        if fault == 'disconnected':
            src.host.clients.clear()
        if fault in ('stale', 'missing_token'):
            original_src = src._sandbox_op
            def export(op, *args):
                if op == 'vault_export':
                    return dict(ok=True, players=[dict(name='Aria' if fault == 'missing_token' else 'Other',
                                                       token='0' if fault == 'missing_token' else '777', b64='AAAA')])
                return original_src(op, *args)
            scoped.setattr(src, '_sandbox_op', export)
        if fault == 'save':
            save = src._save_players
            def failed_save(*args, **kwargs):
                if kwargs.get('write_vaults'):
                    raise OSError('simulated storage fault')
                return save(*args, **kwargs)
            scoped.setattr(src, '_save_players', failed_save)
        assert not src._board_ship('Aria', guest, clients=[guest])
    assert not src.host.redirects
    assert src.players['Aria']['active_faction_quest'] == {'is_hidden': True}
    assert 'aria' not in cluster._expected_shard_for_player
    assert 'aria' not in cluster._expected_shard_expiry
    assert mux.cancel_transfer.call_count == mux.reserve_transfer.call_count
    cluster._udp_mux = None
    src.host.clients = [guest]
    assert src._board_ship('Aria', guest, clients=[guest])
    assert len(src.host.redirects) == 1
    assert ship.host.vault_store['Aria'] == src.host.vault_store['Aria']


def test_ramp_rejection_after_course_selection_and_retry(route, monkeypatch):
    cluster, src, ship, guest = route
    assert src._board_ship('Aria', guest, clients=[guest])
    ship.host.clients = [guest]
    dest = cluster.ensure_shard('korr_m33aa')['daemon']
    assert ship._chart_ebon_hawk_course('Aria', 'korr_m33aa', clients=[guest])
    assert not ship.host.redirects
    with monkeypatch.context() as scoped:
        ship._ensure_player('Aria')['visiting_ship_owner'] = 'Captain'
        ship._save_players(names=['Aria'])
        scoped.setattr(ship, '_can_visit_ship', lambda *_: (True, ''))
        scoped.setattr(dest, '_sandbox_op', Mock(return_value={'ok': False}))
        assert not ship._disembark_ebon_hawk_crew('Aria', guest, 'korr_m33aa', [guest])
        assert ship.host.clients == [guest]
        assert not ship.host.redirects
        assert ship._ensure_player('Aria', refresh_from_disk=True)['visiting_ship_owner'] == 'Captain'
    assert ship._disembark_ebon_hawk_crew('Aria', guest, 'korr_m33aa', [guest])
    assert len(ship.host.redirects) == 1
    assert dest.host.vault_store['Aria'] == ship.host.vault_store['Aria']


def test_deferred_refusal_does_not_redirect_reused_client_id(route):
    cluster, src, ship, guest = route
    cluster._pending_transfers.append(dict(kind='ready', source_daemon=src, guest_entry=guest,
                                           gname='Aria', dest_key='ebo_m12aa'))
    src.host.clients = [dict(id=7, name='Other', guest=dict(id=402, name='Other'))]
    cluster._poll_pending_transfers()
    assert not src.host.redirects
    assert not cluster._pending_transfers
    assert not cluster._expected_shard_for_player
    assert cluster.recent_errors[-2]['source'] == 'character_handoff'


def test_client_owned_travel_still_uses_optional_import(route, monkeypatch):
    cluster, src, ship, guest = route
    cluster.config.authoritative_vault = False
    seed = Mock(return_value=False)
    monkeypatch.setattr(ship, 'import_player_vault', seed)
    assert src._board_ship('Aria', guest, clients=[guest])
    seed.assert_called_once_with('Aria', expected=('Aria', '1007'), check_transfer=ANY)
    assert len(src.host.redirects) == 1


def test_ready_shard_cannot_replace_fresh_character_on_profile_save(route):
    cluster, src, ship, guest = route
    ship._ensure_player('Aria').update(owner_token='1', vault_b64='OLD')
    assert src._board_ship('Aria', guest, clients=[guest])
    snap = src.host.vault_store['Aria']
    ship._ensure_player('Aria', refresh_from_disk=True, mark_dirty=True)
    ship._save_players(names=['Aria'])
    assert ship.cluster_store.load_player_vault('Aria') == (snap['token'], snap['b64'])


def test_reconnect_does_not_inherit_delayed_transfer(route):
    cluster, src, ship, guest = route
    cluster._pending_transfers.append(dict(kind='ready', source_daemon=src, guest_entry=guest,
                                           gname='Aria', dest_key='ebo_m12aa'))
    src.host.clients = [dict(guest, id=18)]
    cluster.shards['danm13']['last_clients'] = src.host.clients
    cluster._poll_pending_transfers()
    assert not src.host.redirects
    assert not cluster._expected_shard_for_player


def test_cleanup_error_after_redirect_keeps_routing(route, monkeypatch):
    cluster, src, ship, guest = route
    with monkeypatch.context() as scoped:
        scoped.setattr(src, '_evict_player', Mock(side_effect=RuntimeError('failed cleanup')))
        assert src._board_ship('Aria', guest, clients=[guest])
    assert len(src.host.redirects) == 1
    assert cluster._expected_shard_for_player['aria'] == 'ebo_m12aa'
    assert 'redirect cleanup' in src.last_give_error


def ready_boot(route):
    cluster, source, _, guest = route
    rec = cluster.shards.pop('ebo_m12aa')
    future = Future()
    future.set_result(rec)
    cluster._booting_shards['ebo_m12aa'] = dict(
        future=future, waiters=[(source, dict(guest), 'Aria')], port=rec['port'])
    return rec


def test_sync_ensure_keeps_existing_async_waiters(route):
    cluster, source, _, _ = route
    rec = ready_boot(route)
    assert cluster.ensure_shard('ebo_m12aa') is rec
    cluster._poll_pending_transfers()
    cluster._poll_pending_transfers()
    assert len(source.host.redirects) == 1
    assert cluster.shards['ebo_m12aa'] is rec


def test_shutdown_never_redirects_or_starts_a_new_boot(route):
    cluster, source, _, guest = route
    cluster._closing = True
    assert not cluster.request_player_transfer(source, guest, 'ebo_m12aa')
    assert not source.host.redirects
    assert not cluster._booting_shards


def test_restart_declines_before_notices_with_inflight_boot(route):
    cluster, source, _, _ = route
    ready_boot(route)
    result = cluster.perform_rolling_update_restart(apply_update=False)
    assert not result['ok']
    assert not any('prepare_restart' in cmd or 'stage_restart' in cmd for cmd in source.host.commands)
    cluster._poll_pending_transfers()
    assert len(source.host.redirects) == 1


@pytest.mark.parametrize('strict', [True, False])
def test_delayed_transfer_cannot_follow_reused_guest_or_mutated_input(route, strict):
    cluster, source, _, guest = route
    cluster.config.authoritative_vault = strict
    mux = Mock()
    mux.resolve_client_addr.return_value = ('127.0.0.1', 40001)
    mux.is_ip_transfer_inflight.return_value = True
    cluster._udp_mux = mux
    assert cluster.request_player_transfer(source, guest, 'ebo_m12aa')
    guest['guest']['id'] = 222
    mux.is_ip_transfer_inflight.return_value = False
    cluster._poll_pending_transfers()
    assert not source.host.redirects
    mux.reserve_transfer.assert_not_called()


def test_one_waiter_failure_does_not_drop_later_players(route, monkeypatch):
    cluster, source, _, guest = route
    second = dict(id=8, name='Lyra', guest=dict(id=201, name='Lyra'))
    source.host.clients.append(second)
    for entry in (guest, second):
        cluster._pending_transfers.append(dict(kind='ready', source_daemon=source,
            guest_entry=entry, gname=entry['name'], dest_key='ebo_m12aa'))
    dispatch = cluster._complete_player_transfer

    def callback(src, entry, *args, **kwargs):
        if entry['id'] == 7:
            raise OSError('first route unavailable')
        return dispatch(src, entry, *args, **kwargs)

    monkeypatch.setattr(cluster, '_complete_player_transfer', callback)
    cluster._poll_pending_transfers()
    assert len(source.host.redirects) == 1
    assert 'lyra' in cluster._expected_shard_for_player
    assert not cluster._pending_transfers


def test_concurrent_ensure_has_one_boot_owner(route, monkeypatch):
    cluster, _, _, _ = route
    entered = threading.Event()
    release = threading.Event()
    owners = []
    original = cluster._spawn_and_init_shard

    def start(plan):
        owners.append(plan['port'])
        entered.set()
        assert release.wait(5)
        return original(plan)

    monkeypatch.setattr(cluster, '_spawn_and_init_shard', start)
    with ThreadPoolExecutor(max_workers=2) as pool:
        one = pool.submit(cluster.ensure_shard, 'korr_m33aa')
        assert entered.wait(3)
        two = pool.submit(cluster.ensure_shard, 'korr_m33aa')
        try:
            assert 'korr_m33aa' in cluster._booting_shards
        finally:
            release.set()
        assert one.result(5) is two.result(5)
    assert len(owners) == 1


def test_failed_registration_retires_once_and_allows_retry(route, monkeypatch):
    cluster, source, _, guest = route
    rec = ready_boot(route)
    ticket = cluster._booting_shards['ebo_m12aa']
    with monkeypatch.context() as scoped:
        close = Mock(wraps=cluster._close_shard)
        scoped.setattr(cluster, '_close_shard', close)
        scoped.setattr(cluster, '_register_ready_shard', Mock(side_effect=OSError('bind failed')))
        cluster._poll_pending_transfers()
        with pytest.raises(RuntimeError):
            cluster._finish_boot('ebo_m12aa', ticket)
        close.assert_called_once_with(rec)
        assert not cluster._booting_shards and not source.host.redirects
        assert any('aborted' in msg for msg in source.events)
    assert cluster.request_player_transfer(source, guest, 'ebo_m12aa')
    assert len(source.host.redirects) == 1


def test_rolling_restart_cannot_overtake_an_inflight_arrival(route):
    cluster, source, _, guest = route
    assert cluster.request_player_transfer(source, guest, 'ebo_m12aa')
    assert not cluster.request_player_transfer(source, guest, 'ebo_m12aa')
    cluster.async_shard_boot = True
    assert not cluster.request_player_transfer(source, guest, 'korr_m33aa')
    assert not cluster._booting_shards
    assert len(source.host.redirects) == 1
    assert not cluster.perform_rolling_update_restart(apply_update=False)['ok']
    assert not any('prepare_restart' in cmd or 'stage_restart' in cmd for cmd in source.host.commands)
    assert cluster._expected_shard_for_player['aria'] == 'ebo_m12aa'


@pytest.mark.parametrize('strict', [True, False])
def test_replacement_during_destination_import_never_redirects(route, monkeypatch, strict):
    cluster, source, ship, guest = route
    cluster.config.authoritative_vault = strict
    original = ship._sandbox_op

    def replace():
        guest['guest']['id'] += 1

    def command(op, *args):
        if op == 'vault_import':
            replace()
        return original(op, *args)

    monkeypatch.setattr(ship, '_sandbox_op', command)
    if not strict:
        monkeypatch.setattr(ship, 'import_player_vault', lambda _, **kwargs: replace())
    assert not cluster.request_player_transfer(source, guest, 'ebo_m12aa')
    assert not source.host.redirects
    assert 'aria' not in cluster._expected_shard_for_player


def test_numeric_name_cannot_shadow_another_traveller(route):
    cluster, source, ship, guest = route
    source.host.clients.append(dict(id=8, name='7', guest=dict(id=201, name='7')))
    assert not cluster.request_player_transfer(source, guest, 'ebo_m12aa')
    assert not source.host.redirects
    assert not ship.host.vault_store


def test_hibernation_waits_for_arrival_or_expiry(route):
    cluster, source, _, guest = route
    target = cluster.shards['ebo_m12aa']
    cluster.config.idle_shard_ttl_sec = 30
    now = time.monotonic()
    target.update(last_occupied_at=now - 70, booted_at=now - 80)
    assert cluster.request_player_transfer(source, guest, 'ebo_m12aa')
    cluster.step_all(now=now + 31)
    assert cluster.shards.get('ebo_m12aa') is target
    cluster.step_all(now=now + 121)
    assert 'ebo_m12aa' not in cluster.shards


def test_status_failure_after_redirect_preserves_success(route, monkeypatch):
    cluster, source, _, guest = route
    monkeypatch.setattr(cluster, 'write_cluster_status', Mock(side_effect=OSError('disk busy')))
    assert cluster.request_player_transfer(source, guest, 'ebo_m12aa')
    assert len(source.host.redirects) == 1
    assert cluster.recent_errors[-1]['source'] == 'transfer_status'


def test_stale_ship_guest_cannot_schedule_onward_departure(route):
    cluster, source, ship, guest = route
    cluster.async_shard_boot = True
    assert cluster.request_player_transfer(source, guest, 'ebo_m12aa')
    assert not cluster.request_player_transfer(ship, guest, 'korr_m33aa')
    assert not cluster._booting_shards


def test_synchronous_seed_offsets_stay_stable(route, monkeypatch):
    from kotor_player2 import sandbox_server
    cluster, _, _, _ = route
    cluster.shards.clear()
    create = Mock(wraps=sandbox_server.SandboxServerDaemon)
    monkeypatch.setattr(sandbox_server, 'SandboxServerDaemon', create)
    cluster.ensure_shard('danm13')
    cluster.ensure_shard('ebo_m12aa')
    assert [call.kwargs['seed'] for call in create.call_args_list] == [cluster.seed, cluster.seed + 1]


@pytest.mark.parametrize('change', ['different', 'missing'])
def test_no_transfer_of_changed_connection_with_same_actor_and_slot(route, change):
    cluster, source, ship, guest = route
    replacement = dict(guest, name='Replacement')
    if change == 'missing':
        del replacement['name']
    source.host.clients = [replacement]
    cluster._pending_transfers.append(dict(kind='ready', source_daemon=source, guest_entry=guest,
                                           gname='Aria', dest_key='ebo_m12aa'))
    cluster._poll_pending_transfers()
    assert not source.host.redirects and not ship.host.vault_store
    assert not cluster._expected_shard_for_player and not source.host.direct_messages
    source.host.clients = [guest]
    assert cluster.request_player_transfer(source, guest, 'ebo_m12aa')


def test_native_vault_key_and_ship_phase_follow_connection(route):
    cluster, source, ship, guest = route
    guest['name'] = 'Connection'
    source.host.vault_store.update({
        'Aria': dict(name='Aria', token='200', b64='U1RBTEU='),
        'Connection': dict(name='Connection', token='700', b64='TElWRQ=='),
    })
    assert source._board_ship('Aria', guest, clients=[guest])
    assert list(ship.host.vault_store) == ['Connection']
    assert ship.host.vault_store['Connection']['token'] == '700'
    assert list(ship.host.expected_phases) == ['Connection']
    assert cluster.cluster_store.load_player_vault('Aria') == ('700', 'TElWRQ==')
    assert 'aria' in cluster._expected_shard_for_player


@pytest.mark.parametrize('stage', ['export', 'save', 'refusal'])
def test_current_traveller_required_at_each_handoff_boundary(route, monkeypatch, stage):
    cluster, source, ship, guest = route
    command = source._sandbox_op
    save = source._save_players

    def operation(op, *args):
        reply = command(op, *args)
        if op == 'vault_export' and stage in ('export', 'refusal'):
            guest['name'] = 'Replacement'
            if stage == 'refusal':
                return dict(ok=False)
        return reply

    def storing(*args, **kw):
        save(*args, **kw)
        if kw.get('write_vaults') and stage == 'save':
            guest['name'] = 'Replacement'

    monkeypatch.setattr(source, '_sandbox_op', operation)
    monkeypatch.setattr(source, '_save_players', storing)
    assert not cluster.request_player_transfer(source, guest, 'ebo_m12aa')
    assert not ship.host.vault_store and not source.host.redirects
    assert not source.host.direct_messages


@pytest.mark.parametrize('strict', [True, False])
def test_last_departure_save_cannot_redirect_replacement(route, monkeypatch, strict):
    cluster, source, _, guest = route
    cluster.config.authoritative_vault = strict
    quest = dict(is_hidden=True)
    source._ensure_player('Aria')['active_faction_quest'] = quest
    save = source._save_players

    def storing(*args, **kw):
        save(*args, **kw)
        if source.players['Aria']['active_faction_quest'] is None:
            guest['name'] = 'Replacement'

    monkeypatch.setattr(source, '_save_players', storing)
    assert not cluster.request_player_transfer(source, guest, 'ebo_m12aa')
    assert not source.host.redirects and not cluster._expected_shard_for_player
    assert cluster.cluster_store.load_player('Aria')['active_faction_quest'] == quest


def test_stale_captain_action_cannot_move_current_crew(route, monkeypatch):
    _, _, ship, guest = route
    ship.host.clients = [dict(guest, name='Replacement'), dict(id=8, name='Crew', guest=dict(id=201, name='Crew'))]
    monkeypatch.setattr(ship, '_ship_instance_for', lambda *a, **k: dict(mode='party', is_captain=True))
    monkeypatch.setattr(ship, '_party_of', lambda name: dict(members=['Aria', 'Crew']))
    monkeypatch.setattr(ship, '_say_to_ship', Mock())
    monkeypatch.setattr(ship, '_travel_to_zone', Mock(return_value=True))
    assert not ship._disembark_ebon_hawk_crew('Aria', guest, 'korr_m33aa', ship.host.clients)
    ship._travel_to_zone.assert_not_called()
    ship._say_to_ship.assert_not_called()


@pytest.mark.parametrize('role', ['ebon_board', 'ebon_ramp'])
def test_ship_click_resolves_character_by_live_actor_not_connection_text(route, role):
    cluster, source, ship, guest = route
    guest['name'] = 'Connection'
    bystander = dict(id=8, name='Separate', guest=dict(id=300, name='Connection', level=4))
    daemon = source if role == 'ebon_board' else ship
    if role == 'ebon_ramp':
        source.host.clients = []
    daemon.host.clients = [bystander, guest]
    daemon.host.vault_store['Connection'] = dict(name='Connection', token='700', b64='TElWRQ==')
    daemon._ensure_player('Aria', mark_dirty=True)['ship_planet'] = 'danm13'
    daemon._save_players()
    event = dict(clientId=7, player='Connection', actorId=200, targetId=800, role=role)
    daemon._poll_interactions(daemon.host.clients, {}, 1, polled_events=[dict(event, actorId=300)])
    assert not daemon._pending_menus
    daemon._poll_interactions(daemon.host.clients, {}, 2, polled_events=[event])
    assert 7 in daemon._pending_menus
    menu = daemon._pending_menus[7]
    assert menu.player_name == 'Aria'
    daemon._process_chat_and_clicks(dict(clients=daemon.host.clients),
                                   chat_events=[dict(sender=7, text='!_menu 0', time=3)])
    assert len(daemon.host.redirects) == 1 and daemon.host.redirects[0][0] == '7'
    assert bystander in daemon.host.clients
    assert 'aria' in cluster._expected_shard_for_player


@pytest.mark.parametrize('role', ['ebon_board', 'ebon_ramp'])
def test_old_ship_action_never_touches_profile_of_replacement(route, monkeypatch, role):
    _, source, ship, guest = route
    daemon = source if role == 'ebon_board' else ship
    daemon.host.clients = [guest]
    event = dict(clientId=7, player='Aria', actorId=200, targetId=800, role=role)
    daemon._poll_interactions([guest], {}, 1, polled_events=[event])
    action = daemon._pending_menus[7][0]
    guest['name'] = 'Replacement'
    monkeypatch.setattr(daemon, '_ship_instance_for', Mock(side_effect=AssertionError('stale ship lookup')))
    monkeypatch.setattr(daemon, '_ensure_player', Mock(side_effect=AssertionError('stale profile access')))
    assert not action()
    assert not daemon.host.redirects


@pytest.mark.parametrize('source', ['galaxy_map', 'ebon_ramp', 'ebon_board'])
def test_other_ship_actions_recheck_the_original_session(route, source):
    _, origin, ship, guest = route
    daemon = origin if source == 'ebon_board' else ship
    daemon.host.clients = [guest]
    daemon._ensure_player('Aria', mark_dirty=True)['ship_planet'] = 'korr_m33aa'
    daemon._save_players()
    click = dict(clientId=7, player='Aria', actorId=200, targetId=800, role=source)
    daemon._poll_interactions([guest], {}, 1, polled_events=[click])
    menu = daemon._pending_menus[7]
    action = menu[2 if source == 'galaxy_map' else 1]
    guest['name'] = 'NewConnection'
    assert not action()
    assert daemon._pending_menus[7] is menu
    assert daemon.cluster_store.load_player('Aria')['ship_planet'] == 'korr_m33aa'
    if source == 'galaxy_map':
        guest['name'] = 'Aria'
        assert action()
        assert daemon.cluster_store.load_player('Aria')['ship_planet'] == 'danm13'
