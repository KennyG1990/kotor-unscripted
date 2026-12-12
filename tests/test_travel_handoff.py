"""STAB-1. Exercise the ship and the actual coordinator without starting game processes."""
from concurrent.futures import Future, ThreadPoolExecutor
import threading
import time
from unittest.mock import Mock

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
    seed.assert_called_once_with('Aria')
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
        monkeypatch.setattr(ship, 'import_player_vault', lambda _: replace())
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
