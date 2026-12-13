"""STAB-6. Verify operator-facing save outcomes without a network or actual game."""
from unittest.mock import Mock

import pytest

from kotor_player2.sandbox_cluster import SandboxClusterCoordinator
from kotor_player2.sandbox_server import SandboxServerConfig
from test_sandbox_server import FakeDedicatedHost, _make_fake_mod_root


@pytest.fixture
def cluster(tmp_path):
    root = _make_fake_mod_root(tmp_path / 'root')

    def spawn(config, folder):
        host = FakeDedicatedHost(module=config.zone_id)
        host.save_slot = config.save_slot
        host.clients = [dict(id=5, guest=dict(name='PrivateGuest', level=5, id=22))]
        return dict(host=host, proc=None, log_handle=None, runtime_dir=folder, control_port=0)

    cfg = SandboxServerConfig(zone_id='tar_m02aa', bot_count=0, single_port_mux=False).clean()
    coordinator = SandboxClusterCoordinator(root, tmp_path / 'state', cfg, shard_spawner=spawn, loopback_only=True)
    try:
        coordinator.boot_gateway()
        yield coordinator
    finally:
        coordinator.shutdown()


@pytest.mark.parametrize('fault', ['database', 'native', 'empty', 'duplicate', 'token', 'missing', 'stale'])
def test_failed_checkpoint_and_retry(cluster, fault, monkeypatch):
    shard = cluster.shards['tar_m02aa']
    daemon = shard['daemon']
    original = daemon._sandbox_op

    def broken_export(op, *args):
        response = original(op, *args)
        if op == 'vault_export':
            rows = response['players']
            if fault == 'duplicate':
                rows.append(dict(rows[0]))
            elif fault == 'token':
                rows[0]['token'] = '0'
            elif fault == 'missing':
                rows.clear()
            elif fault == 'stale':
                rows[0]['name'] = 'Other'
        return response

    with monkeypatch.context() as scope:
        scope.setattr(daemon, '_sandbox_op', broken_export)
        if fault == 'database':
            scope.setattr(daemon, '_save_players', Mock(side_effect=OSError('PrivateGuest raw-error')))
        if fault in ('native', 'empty'):
            command = shard['host'].cmd

            def refused(line):
                if line == 'dedicated save':
                    return dict(ok=True, output=[] if fault == 'empty' else ['{"ok":false}'])
                return command(line)
            scope.setattr(shard['host'], 'cmd', refused)
        result = cluster.execute_rcon('save')
        assert not result['ok'] and not cluster.rcon_history[-1]['ok']
        assert 'tar_m02aa' in result['data']['failed']
        assert len(cluster.recent_errors) == 1
        assert 'PrivateGuest' not in str((result, cluster.recent_errors))
        assert 'raw-error' not in str((result, cluster.recent_errors))

    retry = cluster.execute_rcon('save')
    assert retry['ok'] and retry['data']['accepted'] == ['tar_m02aa']
    assert 'confirmed' in retry['output_text'].lower()
    assert cluster.cluster_store.load_player_vault('PrivateGuest')[1]


def test_restart_refusal_preserves_every_live_host(cluster, monkeypatch):
    shard = cluster.shards['tar_m02aa']
    monkeypatch.setattr(shard['daemon'], '_save_players', Mock(side_effect=OSError('private')))
    update = Mock(return_value=dict(ok=True))
    monkeypatch.setattr(cluster.updater, 'apply_update', update)
    for verb in ('restart', 'update_restart'):
        reply = cluster.execute_rcon(verb)
        assert not reply['ok']
        assert not cluster.rcon_history[-1]['ok']
        assert 'private' not in str(reply)
    update.assert_not_called()
    assert cluster.update_restarts == 0 and cluster.shards['tar_m02aa'] is shard
    assert not any('prepare_restart' in c or 'stage_restart' in c or 'dedicated shutdown' in c for c in shard['host'].commands)


def test_log_unavailable_and_partial_save(cluster, monkeypatch):
    # The second shard refuses. Continue reporting the successful request on the first.
    first = cluster.shards['tar_m02aa']
    broken = Mock()
    broken._save_players.side_effect = OSError('private')
    broken.host.state.return_value = dict(clients=[])
    broken._dirty_players = broken._active_guest_names = set()
    (cluster.state_dir / 'errors.jsonl').mkdir()
    with monkeypatch.context() as scope:
        scope.setitem(cluster.shards, 'test_second', dict(daemon=broken, host=broken.host))
        for _ in range(2):
            reply = cluster.execute_rcon('save')
            assert not reply['ok']
            assert reply['data']['accepted'] == ['tar_m02aa']
            assert list(reply['data']['failed']) == ['test_second']
        assert len(cluster.recent_errors) == 2
    assert first['host'].commands.count('dedicated save') == 2


def test_duplicate_guest_across_shards_cannot_replace_the_save(cluster, monkeypatch):
    shard = cluster.shards['tar_m02aa']
    with monkeypatch.context() as scope:
        scope.setitem(cluster.shards, 'also_here', shard)
        reply = cluster.execute_rcon('save')
        assert not reply['ok']
        assert set(reply['data']['failed']) == {'tar_m02aa', 'also_here'}
        assert 'dedicated save' not in shard['host'].commands


def test_failed_second_shard_never_sends_first_restart_notice(cluster, monkeypatch):
    first = cluster.shards['tar_m02aa']
    broken = Mock()
    broken.host.state.return_value = dict(clients=[])
    broken._dirty_players = broken._active_guest_names = set()
    broken._save_players.side_effect = OSError('offline')
    with monkeypatch.context() as scope:
        scope.setitem(cluster.shards, 'second', dict(daemon=broken, host=broken.host))
        reply = cluster.execute_rcon('restart')
        assert not reply['ok']
        assert reply['data']['accepted'] == ['tar_m02aa']
        assert cluster.shards['tar_m02aa'] is first
        assert not any('prepare_restart' in cmd or 'stage_restart' in cmd or 'dedicated shutdown' in cmd for cmd in first['host'].commands)


def test_noop_write_cannot_report_a_successful_checkpoint(cluster, monkeypatch):
    shard = cluster.shards['tar_m02aa']
    with monkeypatch.context() as scope:
        scope.setattr(shard['daemon'], '_save_players', Mock())
        result = cluster.execute_rcon('save')
        assert result['data']['failed'] == {'tar_m02aa': 'character storage'}
    assert cluster.execute_rcon('save')['ok']


@pytest.mark.parametrize('unreadable', [False, True])
def test_idle_shard_with_dirty_copy_cannot_overwrite_live_vault(cluster, monkeypatch, unreadable):
    from copy import copy

    owner = cluster.shards['tar_m02aa']
    idle = copy(owner['daemon'])
    idle.host = FakeDedicatedHost()
    idle.host.clients = []
    idle.players = {'PrivateGuest': dict(name='PrivateGuest', vault_b64='OLD', owner_token='1')}
    idle._dirty_players = {'PrivateGuest'}
    idle._active_guest_names = set()
    with monkeypatch.context() as scope:
        scope.setitem(cluster.shards, 'idle', dict(daemon=idle, host=idle.host, save_slot=1000))
        if unreadable:
            cluster.cluster_store.save_player_vault('PrivateGuest', '5', 'CURRENT')
            scope.setattr(owner['host'], 'state', Mock(side_effect=TimeoutError('PrivateGuest')))
        result = cluster.execute_rcon('save')
    if unreadable:
        assert cluster.cluster_store.load_player_vault('PrivateGuest') == ('5', 'CURRENT')
        assert set(result['data']['failed']) == {'tar_m02aa', 'idle'}
        assert 'PrivateGuest' not in str((result, cluster.recent_errors))
    else:
        assert cluster.cluster_store.load_player_vault('PrivateGuest')[1] == 'RkFLRV9WQVVMVA=='
        assert result['data']['failed'] == {'idle': 'conflicting profile'}
    assert 'PrivateGuest' in idle._dirty_players


@pytest.mark.parametrize('fault', ['failed', 'wrong_id', 'wrong_slot', 'no_id', 'timeout', 'lost', 'late', 'old_engine', 'unexpected_slot'])
def test_only_matching_terminal_save_may_proceed(cluster, monkeypatch, fault):
    from kotor_player2.mmo_server import checkpoint

    shard = cluster.shards['tar_m02aa']
    host = shard['host']
    original, command = host.state, host.cmd
    with monkeypatch.context() as scope:
        clock = Mock()
        clock.monotonic.return_value = 100
        clock.sleep.return_value = None
        scope.setattr(checkpoint, 'time', clock)
        if fault == 'unexpected_slot':
            scope.setattr(host, 'save_slot', 42)
        if fault == 'old_engine':
            scope.setattr(host, 'cmd', lambda line: dict(ok=True, output=['{"ok":true,"saving":true,"slot":1}'])
                          if line == 'dedicated save' else command(line))

        def status(line):
            if line != 'dedicated status':
                return original(line)
            if fault == 'lost':
                raise TimeoutError('PrivateGuest')
            state = original(line)
            if fault in ('timeout', 'late'):
                clock.monotonic.return_value = 121
            if fault == 'wrong_id':
                state['manualSave']['id'] += 1
            if fault == 'wrong_slot':
                state['saveSlot'] += 1
            if fault == 'no_id':
                del state['manualSave']['id']
            if fault in ('failed', 'timeout'):
                state['manualSave']['result'] = 'failed' if fault == 'failed' else 'pending'
            return state

        scope.setattr(host, 'state', status)
        reply = cluster.execute_rcon('save')
        assert not reply['ok'] and not reply['data']['accepted']
        assert reply['data']['failed'] == {'tar_m02aa': 'world save completion'}
        assert 'PrivateGuest' not in str((reply, cluster.recent_errors))
    assert cluster.shards['tar_m02aa'] is shard
    assert cluster.execute_rcon('save')['ok']


def test_restart_waits_for_a_confirmed_save_before_disconnect(cluster, monkeypatch):
    host = cluster.shards['tar_m02aa']['host']
    original = host.state

    def reject(line):
        state = original(line)
        if line == 'dedicated status':
            state['manualSave']['result'] = 'failed'
        return state

    monkeypatch.setattr(host, 'state', reject)
    for verb in ('restart', 'update_restart'):
        assert not cluster.execute_rcon(verb)['ok']
    assert not any('prepare_restart' in c or 'stage_restart' in c or 'dedicated shutdown' in c for c in host.commands)
    assert cluster.shards['tar_m02aa']['host'] is host


def test_pending_then_durable_save_is_confirmed(cluster, monkeypatch):
    host = cluster.shards['tar_m02aa']['host']
    original = host.state
    results = ['pending', 'durable']

    def delayed(line):
        state = original(line)
        if line == 'dedicated status':
            state['manualSave']['result'] = results.pop(0)
        return state

    monkeypatch.setattr(host, 'state', delayed)
    reply = cluster.execute_rcon('save')
    assert reply['ok'] and not results
    assert 'confirmed' in reply['output_text'].lower()


def test_expired_queued_restart_is_never_dispatched(cluster, monkeypatch):
    import threading
    command = Mock(return_value=dict(ok=True))
    monkeypatch.setattr(cluster, 'execute_rcon', command)
    job = dict(event=threading.Event(), result=None, deadline=0.0)
    cluster._rcon_queue.put_nowait(('restart', job))
    cluster._drain_rcon_queue()
    command.assert_not_called()
    assert job['event'].is_set() and not job['result']['ok']


@pytest.mark.parametrize('when', ['save', 'update'])
def test_expired_restart_after_preflight_preserves_host(cluster, monkeypatch, when):
    import time
    from kotor_player2 import sandbox_cluster

    clock = Mock(wraps=time)
    clock.monotonic.return_value = 100
    monkeypatch.setattr(sandbox_cluster, 'time', clock)
    host = cluster.shards['tar_m02aa']['host']

    def save(*args, **kwargs):
        if when == 'save':
            clock.monotonic.return_value = 121
        return dict(accepted=['tar_m02aa'], failed={})

    def update():
        clock.monotonic.return_value = 121
        return dict(ok=True)

    updater = Mock(side_effect=update)
    monkeypatch.setattr(sandbox_cluster.checkpoint, 'request_saves', save)
    monkeypatch.setattr(cluster.updater, 'apply_update', updater)
    reply = cluster.execute_rcon('update_restart', deadline=120)
    assert not reply['ok'] and 'expired' in reply['error'].lower()
    assert updater.call_count == int(when == 'update')
    assert not any('prepare_restart' in c or 'stage_restart' in c or 'dedicated shutdown' in c for c in host.commands)
    assert cluster.shards['tar_m02aa']['host'] is host


def test_world_save_deadline_is_shared_between_areas(cluster, monkeypatch):
    from kotor_player2.mmo_server import checkpoint
    from copy import copy

    first = cluster.shards['tar_m02aa']
    second = copy(first['daemon'])
    second.host = FakeDedicatedHost()
    second.host.clients = []
    second._dirty_players = second._active_guest_names = set()
    second.players = {}
    clock = Mock()
    clock.monotonic.return_value = 100
    monkeypatch.setattr(checkpoint, 'time', clock)
    with monkeypatch.context() as scope:
        scope.setitem(cluster.shards, 'other', dict(daemon=second, host=second.host, save_slot=1000))
        for host in (first['host'], second.host):
            def advance(line, state=host.state):
                if line == 'dedicated status':
                    clock.monotonic.return_value += 14
                return state(line)
            scope.setattr(host, 'state', advance)
        result = checkpoint.request_saves(cluster, 'test')
        assert result['accepted'] == ['tar_m02aa']
        assert result['failed'] == {'other': 'world save completion'}


@pytest.mark.parametrize('fault', ['deadline', 'flush', 'lost', 'empty', 'wrong', 'cancel'])
def test_restart_refusal_disarms_every_contacted_area(cluster, monkeypatch, fault):
    from copy import copy
    from kotor_player2 import sandbox_cluster

    first = cluster.shards['tar_m02aa']
    other = copy(first['daemon'])
    other.host = FakeDedicatedHost()
    import time
    clock = Mock(wraps=time)
    clock.monotonic.return_value = 100
    stage = other._sandbox_op

    def interrupt(op, *args):
        result = stage(op, *args)
        if op == 'stage_restart':
            if fault in ('deadline', 'cancel'):
                clock.monotonic.return_value = 121
            elif fault == 'lost':
                raise TimeoutError('private')
            elif fault == 'empty':
                return {'ok': True}
            elif fault == 'wrong':
                result['attempt'] = 'wrong'
        if op == 'cancel_restart' and fault == 'cancel':
            return {'ok': True}
        return result

    def expire(seconds):
        assert seconds == 0.75
        clock.monotonic.return_value = 121

    clock.sleep.side_effect = expire
    with monkeypatch.context() as scope:
        scope.setattr(sandbox_cluster, 'time', clock)
        scope.setattr(sandbox_cluster.checkpoint, 'request_saves',
                      lambda *args, **kw: dict(accepted=['tar_m02aa', 'second'], failed={}))
        scope.setitem(cluster.shards, 'second', dict(daemon=other, host=other.host))
        scope.setattr(other, '_sandbox_op', interrupt)
        reply = cluster.execute_rcon('restart', deadline=120)
        assert not reply['ok'] and 'private' not in str(reply)
        assert reply['data']['unconfirmed_cancellations'] == (['second'] if fault == 'cancel' else [])
        assert ('unconfirmed' in reply['error']) == (fault == 'cancel')
        assert len(cluster.recent_errors) == 1
        assert clock.sleep.call_count == int(fault == 'flush')
        assert cluster.shards['tar_m02aa'] is first and cluster.shards['second']['host'] is other.host
        for host in (first['host'], other.host):
            lines = [c.split() for c in host.commands if '_restart' in c]
            assert [c[1] for c in lines] == ['stage_restart', 'cancel_restart']
            assert lines[0][2] == lines[1][2]
            assert host.prepared is None and 'dedicated shutdown' not in host.commands
            assert not any('holding your connection' in c for c in host.commands)


def test_retry_after_cancel_uses_new_attempt(cluster, monkeypatch):
    from kotor_player2.mmo_server import restart

    clock = Mock()
    clock.monotonic.side_effect = [1, 2, 20, 21, 22, 23]
    assert restart.prepare(cluster.shards, 'same reason', 10, clock)['unconfirmed'] == []
    assert restart.prepare(cluster.shards, 'same reason', 30, clock) is None
    host = cluster.shards['tar_m02aa']['host']
    attempts = [s.split()[2] for s in host.commands if 'stage_restart' in s]
    assert len(set(attempts)) == 2 and host.prepared == attempts[1]


@pytest.mark.parametrize('bad_reply', [
    None, {}, {'ok': True, 'output': []}, {'ok': True, 'output': ['invalid']},
    {'ok': True, 'output': ['{"ok":true,"shuttingDown":"false"}']},
    {'ok': True, 'output': ['{"ok":false,"shuttingDown":true}']},
    {'ok': False, 'output': ['{"ok":true,"shuttingDown":true}']},
])
def test_bad_shutdown_receipt_leaves_gateway_in_place(cluster, monkeypatch, bad_reply):
    from kotor_player2 import sandbox_cluster
    host = cluster.shards[cluster.gateway_zone]['host']
    send = host.cmd

    def refuse(command):
        if command == 'dedicated shutdown':
            if bad_reply is None:
                raise RuntimeError('private error')
            return bad_reply
        return send(command)

    monkeypatch.setattr(sandbox_cluster.checkpoint, 'request_saves',
                        lambda *args, **kw: dict(accepted=['tar_m02aa'], failed={}))
    with monkeypatch.context() as scope:
        scope.setattr(host, 'cmd', refuse)
        result = cluster.execute_rcon('restart')
    assert result['ok'] is False and result['data']['stopped_areas'] == []
    assert result['data']['blocked_area'] == cluster.gateway_zone
    assert len(cluster.recent_errors) == 1 and 'private' not in str((result, cluster.recent_errors))
    assert host.prepared is None and cluster.shards[cluster.gateway_zone]['host'] is host
    assert cluster.update_restarts == 0
    assert cluster.execute_rcon('restart')['ok']
    assert cluster.shards[cluster.gateway_zone]['host'] is not host and cluster.update_restarts == 1


@pytest.mark.parametrize('fault', ['refused', 'lost', 'pending', 'exit_error', 'expired'])
def test_shutdown_keeps_gateway_until_secondary_exit(cluster, monkeypatch, fault):
    from copy import copy
    from kotor_player2 import sandbox_cluster

    gateway = cluster.shards[cluster.gateway_zone]
    clock = Mock()
    clock.time.return_value = clock.monotonic.return_value = 100
    monkeypatch.setattr(sandbox_cluster, 'time', clock)
    monkeypatch.setattr(sandbox_cluster.checkpoint, 'request_saves',
                        lambda *args, **kw: dict(accepted=list(cluster.shards), failed={}))
    hosts = []
    for zone in ('first', 'second'):
        daemon = copy(gateway['daemon'])
        host = daemon.host = FakeDedicatedHost()
        host.request_id = 1  # The checkpoint is stubbed in this test.
        hosts.append(host)
        cluster.shards[zone] = dict(daemon=daemon, host=host, proc=None)
    proc = Mock()
    cluster.shards['second']['proc'] = proc
    proc.poll.return_value = None

    if fault in ('refused', 'lost'):
        if fault == 'lost':
            monkeypatch.setattr(hosts[1], 'state', Mock(return_value={'state': 'shutting_down'}))
        send = hosts[1].cmd

        def refuse(line):
            if line == 'dedicated shutdown':
                raise RuntimeError('refusal')
            return send(line)

        monkeypatch.setattr(hosts[1], 'cmd', refuse)
    elif fault == 'pending':
        proc.wait.side_effect = TimeoutError()
    else:
        def finish(timeout):
            if fault == 'expired':
                clock.monotonic.return_value = 130
            proc.poll.return_value = 1 if fault == 'exit_error' else 0
            return proc.poll.return_value
        proc.wait.side_effect = finish

    result = cluster.execute_rcon('restart', deadline=120)
    assert result['ok'] is False and cluster.update_restarts == 0
    assert cluster.shards[cluster.gateway_zone] is gateway
    assert gateway['host'].prepared is None and 'dedicated shutdown' not in gateway['host'].commands
    live = fault in ('pending', 'refused', 'lost')
    assert result['data']['stopped_areas'] == (['first'] if live else ['first', 'second'])
    assert len(cluster.recent_errors) == 1 and 'first' not in cluster.shards
    if fault == 'refused':
        assert not cluster.shards['second'].get('restart_uncertain')
        assert hosts[1].prepared is None
        proc.poll.return_value = 0
    elif live:
        assert cluster.shards['second']['proc'] is proc
        assert cluster.shards['second']['restart_uncertain']
        assert cluster.all_procs_alive()
        proc.poll.return_value = 0
        assert cluster.all_procs_alive() and 'second' not in cluster.shards
    proc.terminate.assert_not_called()
    proc.kill.assert_not_called()


@pytest.mark.parametrize('fault', ['late', 'exit_error', 'missing_handle'])
def test_gateway_needs_timely_confirmed_exit(cluster, monkeypatch, fault):
    from kotor_player2 import sandbox_cluster

    clock = Mock()
    clock.time.return_value = clock.monotonic.return_value = 100
    monkeypatch.setattr(sandbox_cluster, 'time', clock)
    monkeypatch.setattr(sandbox_cluster.checkpoint, 'request_saves',
                        lambda *args, **kw: dict(accepted=list(cluster.shards), failed={}))
    gateway = cluster.shards[cluster.gateway_zone]
    if fault == 'missing_handle':
        monkeypatch.setattr(cluster, 'shard_spawner', None)
    else:
        def finish(timeout):
            if fault == 'late':
                clock.monotonic.return_value = 130
                return 0
            return 1

        gateway['proc'] = Mock()
        gateway['proc'].wait.side_effect = finish

    result = cluster.execute_rcon('restart', deadline=120)
    assert not result['ok'] and not cluster.update_restarts
    assert len(cluster.recent_errors) == 1
    if fault == 'missing_handle':
        assert cluster.shards[cluster.gateway_zone] is gateway
        assert 'dedicated shutdown' not in gateway['host'].commands
    else:
        assert result['data']['stopped_areas'] == [cluster.gateway_zone]
        assert not cluster.all_procs_alive()
        gateway['proc'].terminate.assert_not_called()
        gateway['proc'].kill.assert_not_called()


def test_unresolved_shutdown_blocks_travel_and_retry(cluster):
    source = cluster.shards[cluster.gateway_zone]['daemon']
    guest = source.host.clients[0]
    ship = cluster.ensure_shard('ebo_m12aa')
    ship['restart_uncertain'] = True
    assert not cluster._live_source(ship['daemon'])
    assert not cluster.request_player_transfer(source, guest, 'ebo_m12aa')
    assert not cluster._complete_player_transfer(source, guest, 'ebo_m12aa')
    with pytest.raises(RuntimeError, match='shutdown unresolved'):
        cluster.ensure_shard('ebo_m12aa')
    with pytest.raises(ValueError, match='Restart deferred'):
        cluster.execute_rcon('restart')
    assert 'dedicated shutdown' not in source.host.commands
    assert 'dedicated shutdown' not in ship['host'].commands


def test_lost_shutdown_and_status_do_not_cancel_until_confirmed_running(cluster, monkeypatch):
    from kotor_player2 import sandbox_cluster
    monkeypatch.setattr(sandbox_cluster.checkpoint, 'request_saves',
                        lambda *args, **kw: dict(accepted=list(cluster.shards), failed={}))
    gateway = cluster.shards[cluster.gateway_zone]
    host = gateway['host']
    gateway['proc'] = Mock()
    gateway['proc'].poll.return_value = None
    send = host.cmd

    def lost(line):
        if line == 'dedicated shutdown':
            raise TimeoutError()
        return send(line)

    with monkeypatch.context() as scope:
        scope.setattr(host, 'cmd', lost)
        scope.setattr(host, 'state', Mock(side_effect=TimeoutError()))
        result = cluster.execute_rcon('restart')
        assert not result['ok'] and result['data']['unconfirmed_cancellations'] == [cluster.gateway_zone]
        assert host.prepared and gateway.get('unknown_attempt')
        with pytest.raises(ValueError, match='Restart deferred'):
            cluster.execute_rcon('restart')
        assert host.prepared and not any('cancel_restart' in line for line in host.commands)
    host.request_id = 1
    gateway['proc'].wait.return_value = 0
    assert cluster.execute_rcon('restart')['ok']
    assert any('cancel_restart' in line for line in host.commands)
    assert not gateway.get('restart_uncertain')
    assert cluster.update_restarts == 1


def test_automatic_update_expiry_after_shutdown_does_not_report_success(cluster, monkeypatch):
    from kotor_player2 import sandbox_cluster
    clock = Mock()
    clock.time.return_value = clock.monotonic.return_value = 100
    monkeypatch.setattr(sandbox_cluster, 'time', clock)
    monkeypatch.setattr(sandbox_cluster.checkpoint, 'request_saves',
                        lambda *args, **kw: dict(accepted=list(cluster.shards), failed={}))

    def slow_update():
        clock.monotonic.return_value = 130
        return dict(ok=True, updated=False)

    monkeypatch.setattr(cluster.config, 'auto_update_enabled', True)
    monkeypatch.setattr(cluster.updater, 'apply_update', slow_update)
    result = cluster.perform_rolling_update_restart(deadline=120)
    assert not result['ok'] and 'Gateway stopped' in result['error']
    assert result['checkpoint']['stopped_areas'] == [cluster.gateway_zone]
    assert not cluster.all_procs_alive() and not cluster.update_restarts
    assert len(cluster.recent_errors) == 1


@pytest.mark.parametrize('phase', ['prepare', 'dispatch'])
def test_retry_recovers_cancellation_lost_before_delivery(cluster, monkeypatch, phase):
    from copy import copy
    from kotor_player2 import sandbox_cluster

    gateway = cluster.shards[cluster.gateway_zone]
    other = copy(gateway['daemon'])
    other.host = FakeDedicatedHost()
    cluster.shards['other'] = dict(daemon=other, host=other.host, proc=None)
    monkeypatch.setattr(sandbox_cluster.checkpoint, 'request_saves',
                        lambda *args, **kw: dict(accepted=list(cluster.shards), failed={}))
    clock = Mock()
    clock.time.return_value = clock.monotonic.return_value = 100
    monkeypatch.setattr(sandbox_cluster, 'time', clock)

    def drop(command):
        if 'cancel_restart' in command:
            raise TimeoutError()
        return send_gateway(command)

    def refuse(command):
        if command == 'dedicated shutdown' or (phase == 'prepare' and 'stage_restart' in command):
            raise TimeoutError()
        return send_other(command)

    send_gateway, send_other = gateway['host'].cmd, other.host.cmd
    with monkeypatch.context() as scope:
        scope.setattr(gateway['host'], 'cmd', drop)
        scope.setattr(other.host, 'cmd', refuse)
        result = cluster.execute_rcon('restart', deadline=120)
        assert not result['ok'] and result['data']['unconfirmed_cancellations'] == [cluster.gateway_zone]
        pending = gateway['host'].prepared
        assert pending and not cluster.update_restarts
    assert cluster.execute_rcon('restart', deadline=120)['ok']
    commands = [c.split() for c in gateway['host'].commands if '_restart' in c]
    assert [c[1] for c in commands] == ['stage_restart', 'cancel_restart', 'stage_restart']
    assert commands[1][2] == pending and commands[2][2] != pending
    assert cluster.update_restarts == 1


def test_one_unavailable_area_does_not_prevent_other_cancellations(cluster):
    from kotor_player2.mmo_server import restart

    gateway = cluster.shards[cluster.gateway_zone]
    attempt = 'a' * 32
    gateway['host'].prepared = attempt
    gateway['pending_cancel'] = attempt
    areas = {'unreachable': dict(restart_uncertain=True), cluster.gateway_zone: gateway}
    assert restart.unresolved(areas)
    assert gateway['host'].prepared is None
    assert 'pending_cancel' not in gateway


def test_health_reads_unsettled_weekly_slots_after_reopen(tmp_path):
    import json
    from kotor_player2.cluster_store import ClusterStore

    root = _make_fake_mod_root(tmp_path / 'mod')
    state = tmp_path / 'state'
    with ClusterStore(state) as store, store.transaction() as db:
        db.executemany('INSERT INTO weekly_claims VALUES (?, ?, ?, ?)', [
            ('PrivateCharacter', '2026-W48', 'cull', 0),
            ('PrivateCharacter', '2026-W49', 'elite', 0),
            ('PrivateCharacter', '2026-W49', 'contract', 1),
        ])
    config = SandboxServerConfig(bot_count=0, single_port_mux=False).clean()
    server = SandboxClusterCoordinator(root, state, config, loopback_only=True)
    try:
        for _ in range(2):
            health = server.execute_rcon('health')
            assert health['data']['status'] == 'warn'
            assert '2 weekly reward slots pending' in health['output_text']
            assert 'PrivateCharacter' not in str(health)
            assert not server.recent_errors
            written = json.loads((state / 'server-status.json').read_text(encoding='utf-8'))
            assert written['health']['issues'] == health['data']['issues']
        with server.cluster_store.transaction() as db:
            assert db.execute('SELECT SUM(confirmed) FROM weekly_claims').fetchone() == (1,)
            db.execute('UPDATE weekly_claims SET confirmed=1')
        assert server.execute_rcon('health')['data']['status'] == 'healthy'
    finally:
        server.shutdown()


def test_weekly_health_never_treats_missing_or_uncommitted_history_as_clear(cluster):
    store = cluster.cluster_store
    with store.transaction() as db:
        db.execute('INSERT INTO weekly_claims VALUES (?, ?, ?, 0)', ('Private', '2026-W49', 'contract'))
    with pytest.raises(RuntimeError, match='rollback'):
        with store.transaction() as db:
            db.execute('UPDATE weekly_claims SET confirmed=1')
            assert 'Weekly reward history unavailable' in cluster.execute_rcon('health')['output_text']
            raise RuntimeError('rollback')

    shard = cluster.shards[cluster.gateway_zone]
    shard['tick_stalled'] = True
    snap = cluster.write_cluster_status()
    assert snap['health']['status'] == 'fault'
    assert '1 weekly reward slot pending' in str(snap['health']['issues'])
    shard['tick_stalled'] = False
    with store.transaction() as db:
        db.execute('ALTER TABLE weekly_claims RENAME TO hidden_history')
    result = cluster.execute_rcon('health')
    assert result['data']['status'] == 'warn'
    assert 'Weekly reward history unavailable' in result['output_text']
    assert 'no such table' not in str(result)
    with store.transaction() as db:
        db.execute('ALTER TABLE hidden_history RENAME TO weekly_claims')
    assert '1 weekly reward slot pending' in cluster.execute_rcon('health')['output_text']


def test_weekly_pending_index_omits_settled_history(cluster):
    with cluster.cluster_store.transaction() as db:
        db.executemany("INSERT INTO weekly_claims VALUES (?, '2026-W49', 'elite', 1)",
                       [(str(i),) for i in range(1000)])
        db.execute('ANALYZE weekly_claims')
        plan = db.execute('EXPLAIN QUERY PLAN SELECT COUNT(*) FROM weekly_claims WHERE confirmed=0')
        assert 'weekly_pending' in str(plan.fetchall())


def test_health_poll_cannot_recreate_displaced_database(cluster, tmp_path):
    store = cluster.cluster_store
    store.set_keep_open(False)
    with store.transaction() as db:
        db.execute('INSERT INTO weekly_claims VALUES (?, ?, ?, 0)', ('Private', '2026-W49', 'contract'))
    shard = cluster.shards[cluster.gateway_zone]
    shard['last_clients'] = [dict(id=1, guest=dict(name='Uncached', level=2))]
    moved = tmp_path / 'original.db'
    store.db_path.rename(moved)
    try:
        for _ in range(2):
            result = cluster.execute_rcon('health')
            assert not store.db_path.exists()
            assert result['data']['status'] == 'warn'
            assert 'Weekly reward history unavailable' in result['output_text']
            assert 'Uncached' not in shard['daemon'].players
    finally:
        if store.db_path.exists():
            store.db_path.rename(tmp_path / 'unexpected.db')
        moved.rename(store.db_path)
    assert '1 weekly reward slot pending' in cluster.execute_rcon('health')['output_text']


def test_status_never_registers_a_player_even_after_save_and_reopen(cluster):
    from kotor_player2.cluster_store import ClusterStore

    shard = cluster.shards[cluster.gateway_zone]
    daemon = shard['daemon']
    shard['last_clients'] = [
        dict(id=91, guest=dict(id=42, name='PreviewOnly', level=4, xp=10000)),
        dict(id=92, name='NoGuestYet'),
        dict(id=93),
    ]
    before = set(daemon.players), daemon._dirty_players.copy(), daemon._profile_versions.copy()
    for verb in ('status', 'health', 'status'):
        result = cluster.execute_rcon(verb)
        assert result['ok']
        if verb == 'status':
            assert [(r['name'], r['level']) for r in result['data']['players']] == [
                ('PreviewOnly', 5), ('NoGuestYet', 1), (None, 1)]
    assert (set(daemon.players), daemon._dirty_players, daemon._profile_versions) == before
    daemon._save_players()
    with ClusterStore(cluster.state_dir) as fresh:
        for name in ('PreviewOnly', 'NoGuestYet', 'Traveller'):
            assert fresh.load_player(name) is None


def test_status_displays_stored_player_without_hydrating_gameplay(cluster):
    shard = cluster.shards[cluster.gateway_zone]
    daemon = shard['daemon']
    store = cluster.cluster_store
    store.save_players({'Visitor': dict(name='Visitor', xp_granted=15000, last_level=2,
                                        affiliations=['Guild'], reputation={'Guild': 12})})
    shard['last_clients'] = [dict(id=41, name='Connection', pingMs=0, commandsRejected=2, violations=1,
                                  guest=dict(name='Visitor', hp=5, credits=17))]
    snap = cluster.execute_rcon('status')['data']
    assert snap['online_players'] == [dict(id=41, name='Visitor', zone=cluster.gateway_zone,
                                           port=shard['port'], address='', ping_ms=0, level=6, xp=0,
                                           credits=17, affiliations=['Guild'], reputation={'Guild': 12})]
    assert snap['active_shards'][0]['clients_detail'] == [
        dict(id=41, name='Visitor', address='', ping_ms=0, acks=0, resends=0, accepted=0, rejected=2,
             violations=1, phase=0, level=6, hp=5)]
    assert snap['health']['status'] == 'warn'
    assert 'Visitor' not in daemon.players and 'Visitor' not in daemon._profile_versions
    assert store.load_player('Visitor')['last_level'] == 2


def test_status_leaves_active_profile_unchanged_but_gameplay_advances_it(cluster):
    from copy import deepcopy

    shard = cluster.shards[cluster.gateway_zone]
    daemon = shard['daemon']
    guest = dict(name='Active', level=2, classes=[{'level': 3}, {'level': 4}])
    shard['last_clients'] = [dict(id=18, guest=guest)]
    record = daemon._ensure_player('Active')
    record.update(last_level=3, affiliations=['New'], reputation={'New': 1})
    before = deepcopy(record)
    player = cluster.write_cluster_status()['online_players'][0]
    assert player['level'] == 7
    player['affiliations'].clear()
    player['reputation'].clear()
    assert record == before
    assert daemon._effective_level(shard['last_clients'][0]) == 7
    assert record['last_level'] == 7


def test_status_recovers_from_lost_player_table_without_creating_profile(cluster):
    shard = cluster.shards[cluster.gateway_zone]
    shard['last_clients'] = [dict(id=1, guest=dict(name='Newcomer', level=3))]
    with cluster.cluster_store.transaction() as db:
        db.execute('ALTER TABLE players RENAME TO missing_players')
    try:
        snap = cluster.write_cluster_status()
        assert snap['health']['status'] == 'warn'
        assert 'Player profile unavailable' in str(snap['health']['issues'])
        assert snap['online_players'][0]['level'] == 3
    finally:
        with cluster.cluster_store.transaction() as db:
            db.execute('ALTER TABLE missing_players RENAME TO players')
    assert cluster.write_cluster_status()['health']['status'] == 'healthy'
    assert 'Newcomer' not in shard['daemon'].players


@pytest.mark.parametrize('mode,expected', [('k1', 20), ('combined', 50), ('k2', 50)])
def test_roster_xp_caps_and_degraded_storage(mode, expected):
    from kotor_player2.mmo_server.roster import shard_rows

    clients = [dict(id=7, name='Known', guest=dict(xp=2000000))]
    profiles = {'Known': {'last_level': 4}}
    store = Mock()
    for source, level in ((store, expected), (None, 4)):
        details, players, warnings = shard_rows('test', 27016, clients, profiles, source, mode)
        assert not warnings
        assert details[0]['level'] == players[0]['level'] == level
    store.load_player.assert_not_called()
    assert profiles == {'Known': {'last_level': 4}}


@pytest.fixture
def standalone(tmp_path):
    from kotor_player2.sandbox_server import SandboxAiRouter, SandboxServerDaemon

    root = _make_fake_mod_root(tmp_path / 'single')
    cfg = SandboxServerConfig(zone_id='tar_m02aa', bot_count=0,
                              max_llm_calls_per_hour=0, council_enabled=False).clean()
    daemon = SandboxServerDaemon(root, FakeDedicatedHost(), root / 'srv', cfg, seed=3,
                                 ai_router=SandboxAiRouter(root, cfg, explicit_key=''))
    try:
        yield daemon
    finally:
        daemon.shutdown()


def test_standalone_status_does_not_register_or_refresh_players(standalone):
    from copy import deepcopy

    d = standalone
    d.cluster_store.save_players({'Ready': dict(name='Ready', last_level=2, alignment=41, pvp_kills=3,
                                                pvp_deaths=1, bounty_credits=20, affiliations=['Test'],
                                                reputation={'Test': 6})})
    d.parties[4] = dict(id=4, leader='Ready', members=['Ready'])
    clients = [dict(id=90, name='Waiting'), dict(id=91, name='Connection',
               guest=dict(id=50, name='Ready', level=7, xp=200, credits=6))]
    before = deepcopy(d.players), d._dirty_players.copy(), d._profile_versions.copy()
    for _ in range(2):
        rows = d.write_status(net=dict(clients=clients))['players']
        assert rows[0]['name'] == 'Waiting' and rows[0]['alignment'] == 50
        assert rows[1] == dict(id=91, name='Ready', level=7, xp=200, credits=6, party_id=4,
                               alignment=41, pvp_kills=3, pvp_deaths=1, bounty_credits=20,
                               affiliations=['Test'], reputation={'Test': 6})
    assert (d.players, d._dirty_players, d._profile_versions) == before
    d._save_players()
    assert d.cluster_store.load_player('Waiting') is None
    assert d.cluster_store.load_player('Ready')['last_level'] == 2


def test_guest_level_saved_without_status_poll(standalone):
    from kotor_player2.cluster_store import ClusterStore

    d = standalone
    clients = [dict(id=91, name='Waiting'), dict(id=92, guest=dict(id=32, name='Hero', level=7))]
    d._provision_new_guests(clients)
    assert d.players['Hero']['last_level'] == 7
    clients[1]['guest']['level'] = 9
    d._provision_new_guests(clients)
    assert d.players['Hero']['last_level'] == 9
    d._save_players()
    with ClusterStore(d.server_dir) as fresh:
        assert fresh.load_player('Waiting') is None
        assert fresh.load_player('Hero')['last_level'] == 9
    d._recently_evicted['Hero'] = float('inf')
    clients[1]['guest']['level'] = 12
    d._provision_new_guests(clients)
    assert d.players['Hero']['last_level'] == 9


def test_normal_tick_keeps_waiting_connection_out_of_payroll_and_hud(standalone, monkeypatch):
    from kotor_player2 import mmo_ship_fleet as fleet
    from kotor_player2.cluster_store import ClusterStore

    d = standalone
    waiting = dict(id=91, name='Waiting')
    active = dict(id=92, name='Link', guest=dict(id=32, name='Hero', level=7))
    d.host.clients = [waiting, active]
    d.initialize_world()
    hud = Mock(wraps=d._publish_mmo_hud)
    payroll = Mock(wraps=fleet.process_crew_payroll)
    monkeypatch.setattr(d, '_publish_mmo_hud', hud)
    monkeypatch.setattr(fleet, 'process_crew_payroll', payroll)

    def tick():
        d._last_fleet_payroll_tick = 0
        hud.reset_mock()
        payroll.reset_mock()
        d.step()
        d._save_players()

    tick()
    with ClusterStore(d.server_dir) as fresh:
        assert fresh.load_player('Waiting') is None
        assert fresh.load_player('Hero')['last_level'] == 7
    assert [c['id'] for c in hud.call_args.args[0]] == [92]
    payroll.assert_called_once_with(d, 'Hero', guest=active['guest'])
    assert len(d.host.state('netstatus')['clients']) == 2
    waiting['guest'] = dict(id=33, name='Arrived', level=4)
    tick()
    assert [c['id'] for c in hud.call_args.args[0]] == [91, 92]
    assert [c.args[1] for c in payroll.call_args_list] == ['Arrived', 'Hero']
    assert d.cluster_store.load_player('Arrived')['last_level'] == 4
    assert 'Waiting' not in d.players


def test_active_guest_rows_exclude_stale_connections(standalone):
    d = standalone
    active = dict(id=8, guest=dict(name='Here', id=100))
    d._active_guest_names.update(['Here', 'Away'])
    d._active_client_cids.update(Here=8, Away=9)
    d._recently_evicted['Away'] = float('inf')
    rows = [dict(id=7, guest=dict(name='Here', id=99)), active,
            dict(id=9, guest=dict(name='Away', id=101)), dict(id=8, name='Here'),
            dict(id='bad', guest=dict(name='Here', id=100))]
    assert d._active_guest_rows(rows[1:]) == [active]
    assert d._active_guest_rows(rows) == []


def test_payroll_refresh_uses_live_level_and_fresh_escrow(standalone):
    from kotor_player2 import mmo_ship_fleet as fleet

    d = standalone
    guest = dict(id=32, name='Hero', level=7)
    d.host.clients = [dict(id=92, guest=guest)]
    d.initialize_world()
    d.step()
    d._save_players()
    record = d.cluster_store.load_player('Hero')
    assert record['last_level'] == 7
    import time
    record.update(ship_fuel_escrow=600, ship_crew=dict(captain=dict(
        rank=1, last_payroll_at=time.time() - fleet.PAYROLL_INTERVAL_SEC - 10)))
    d.cluster_store.save_players({'Hero': record})
    guest['level'] = 9
    d._last_fleet_payroll_tick = 0
    d.step()
    updated = d.cluster_store.load_player('Hero')
    assert updated['ship_fuel_escrow'] == 600 - fleet.CREW_UPKEEP_COSTS[1]
    assert updated['last_level'] == 9


@pytest.mark.parametrize('reverse', [True, False])
def test_same_name_connections_never_choose_payroll_by_order(standalone, monkeypatch, reverse):
    from kotor_player2 import mmo_ship_fleet as fleet

    d = standalone
    d.initialize_world()
    rows = [dict(id=i, name=f'Link{i}', guest=dict(id=20+i, name='Hero', level=3)) for i in (1, 2)]
    d.host.clients = rows[::-1] if reverse else rows
    payroll = Mock(return_value=[])
    hud = Mock()
    monkeypatch.setattr(fleet, 'process_crew_payroll', payroll)
    monkeypatch.setattr(d, '_publish_mmo_hud', hud)
    d.step()
    assert hud.call_args.args[0] == []
    payroll.assert_not_called()
    d.host.clients = [rows[0]]
    d._last_fleet_payroll_tick = 0
    d.step()
    assert [c['id'] for c in hud.call_args.args[0]] == [1]
    assert payroll.call_count == 1


@pytest.mark.parametrize('kind', ['cluster', 'standalone'])
def test_status_readers_see_previous_snapshot_until_replacement(kind, request, monkeypatch):
    import json
    from kotor_player2.mmo_server import status_file

    owner = request.getfixturevalue(kind)
    folder = owner.state_dir if kind == 'cluster' else owner.server_dir
    publish = owner.write_cluster_status if kind == 'cluster' else owner.write_status
    target = folder / 'server-status.json'
    target.write_bytes(b'{"old":true}')
    observed = []

    def interrupt(staged, dest):
        assert staged.parent == folder and dest == target
        observed.append((json.loads(dest.read_bytes()), json.loads(staged.read_bytes())))
        raise OSError('status publication interrupted')

    with monkeypatch.context() as patch:
        patch.setattr(status_file, '_publish', interrupt)
        with pytest.raises(OSError, match='interrupted'):
            publish()
    assert len(observed) == 1
    previous, pending = observed[0]
    assert previous == {'old': True} and pending['zone'] == 'tar_m02aa'
    assert target.read_bytes() == b'{"old":true}'
    assert not list(folder.glob('.server-status-*.tmp'))
    report = publish()
    assert json.loads(target.read_bytes()) == json.loads(json.dumps(report))


@pytest.mark.parametrize('winerror,failures,attempts', [(32, 1, 2), (5, 2, 3), (32, 9, 3), (99, 1, 1)])
def test_status_reader_contention_is_bounded(tmp_path, monkeypatch, winerror, failures, attempts):
    from kotor_player2.mmo_server import status_file

    target = tmp_path / 'server-status.json'
    target.write_bytes(b'{}')
    other = tmp_path / '.server-status-other.tmp'
    other.write_bytes(b'writing')
    replace = status_file.os.replace
    calls = []

    def busy(staged, dest):
        calls.append(staged)
        assert dest.read_bytes() == b'{}'
        if len(calls) <= failures:
            error = PermissionError('busy')
            error.winerror = winerror
            raise error
        replace(staged, dest)

    with monkeypatch.context() as patch:
        patch.setattr(status_file.os, 'replace', busy)
        if failures >= attempts:
            with pytest.raises(PermissionError, match='busy'):
                status_file.write_snapshot(tmp_path, {'next': True})
            assert target.read_bytes() == b'{}'
        else:
            status_file.write_snapshot(tmp_path, {'next': True})
            assert target.read_text(encoding='utf-8') == '{\n  "next": true\n}'
    assert len(calls) == attempts and len(set(calls)) == 1
    assert other.read_bytes() == b'writing' and not calls[0].exists()


def test_status_never_initializes_missing_world_or_replaces_good_data_on_bad_json(tmp_path):
    from kotor_player2.mmo_server.status_file import write_snapshot

    missing = tmp_path / 'lost'
    with pytest.raises(FileNotFoundError):
        write_snapshot(missing, {})
    assert not missing.exists()
    target = tmp_path / 'server-status.json'
    target.write_bytes(b'{}')
    with pytest.raises(TypeError):
        write_snapshot(tmp_path, {'broken': object()})
    assert target.read_bytes() == b'{}' and not list(tmp_path.glob('*.tmp'))


def test_partial_status_write_cannot_truncate_visible_file(tmp_path, monkeypatch):
    from kotor_player2.mmo_server import status_file

    target = tmp_path / 'server-status.json'
    target.write_bytes(b'{}')
    create = status_file.tempfile.NamedTemporaryFile

    def partial(**options):
        stream = create(**options)
        write = stream.write

        def interrupt(text):
            write(text[:4])
            stream.flush()
            assert target.read_bytes() == b'{}'
            raise OSError('partial status write')

        stream.write = interrupt
        return stream

    monkeypatch.setattr(status_file.tempfile, 'NamedTemporaryFile', partial)
    with pytest.raises(OSError, match='partial status write'):
        status_file.write_snapshot(tmp_path, dict(players=['Guest']))
    assert list(tmp_path.iterdir()) == [target] and target.read_bytes() == b'{}'


def test_status_read_recovers_from_brief_lock_and_handles_invalid_json(tmp_path, monkeypatch):
    from kotor_player2.mmo_server import status_file

    assert status_file.read_snapshot(tmp_path) == {}
    target = tmp_path / 'server-status.json'
    target.write_bytes(b'{')
    assert status_file.read_snapshot(tmp_path) == {}
    error = PermissionError('reader busy')
    error.winerror = 32
    read = Mock(side_effect=[error, b'{"ok": true}', error, error, error])
    monkeypatch.setattr(type(target), 'read_bytes', read)
    assert status_file.read_snapshot(tmp_path) == {'ok': True}
    assert status_file.read_snapshot(tmp_path) == {}
    assert read.call_count == 5


def test_windows_status_reader_does_not_block_another_world(tmp_path):
    import os
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from kotor_player2.mmo_server import status_file

    if os.name != 'nt':
        pytest.skip('Windows status mutex')
    target = tmp_path / 'server-status.json'
    target.write_bytes(b'{}')
    other = tmp_path / 'other'
    other.mkdir()
    ready = threading.Event()
    done = threading.Event()

    def hold():
        with status_file._access(target):
            ready.set()
            assert done.wait(5)

    with ThreadPoolExecutor(max_workers=1) as pool:
        held = pool.submit(hold)
        try:
            assert ready.wait(2)
            status_file.write_snapshot(other, {'other': True})
            assert status_file.read_snapshot(other) == {'other': True}
            with pytest.raises(TimeoutError, match='busy'):
                status_file.write_snapshot(tmp_path, {'changed': True})
            assert target.read_bytes() == b'{}'
        finally:
            done.set()
        held.result(timeout=2)
    status_file.write_snapshot(tmp_path, {'recovered': True})
    assert status_file.read_snapshot(tmp_path) == {'recovered': True}


@pytest.mark.parametrize('kind', ['cluster', 'standalone'])
def test_periodic_status_timeout_survives_and_retries(kind, request, monkeypatch):
    from kotor_player2.mmo_server import status_file

    owner = request.getfixturevalue(kind)
    grouped = kind == 'cluster'
    folder = owner.state_dir if grouped else owner.server_dir
    tick = owner.step_all if grouped else owner.step
    last = '_last_status_write' if grouped else 'last_status_write'
    target = folder / 'server-status.json'
    target.write_bytes(b'{"old":true}')

    def busy(staged, dest):
        raise TimeoutError('status busy')

    with monkeypatch.context() as patch:
        patch.setattr(status_file, '_publish', busy)
        setattr(owner, last, -100)
        tick()
    assert target.read_bytes() == b'{"old":true}'
    if grouped:
        assert any(row['source'] == 'status.publish' for row in owner.recent_errors)
    else:
        assert any('Status refresh delayed' in row for row in owner.events)
    setattr(owner, last, -100)
    tick()
    assert status_file.read_snapshot(folder)['zone'] == 'tar_m02aa'


@pytest.mark.parametrize('payload', [b'null', b'[]', b'["row"]', b'3'])
def test_status_reader_rejects_non_object_json(tmp_path, payload):
    from kotor_player2.mmo_server import status_file

    (tmp_path / 'server-status.json').write_bytes(payload)
    assert status_file.read_snapshot(tmp_path) == {}


def test_periodic_status_does_not_hide_other_timeouts(cluster, monkeypatch):
    monkeypatch.setattr(cluster, 'write_cluster_status', Mock(side_effect=TimeoutError('unrelated timeout')))
    cluster._last_status_write = -100
    with pytest.raises(TimeoutError, match='unrelated timeout'):
        cluster.step_all()


def test_completed_restart_is_not_repeated_for_a_busy_status_file(cluster, monkeypatch):
    from kotor_player2.mmo_server import status_file

    publish = status_file._publish

    def busy_cluster_only(staged, target):
        if target.parent == cluster.state_dir:
            raise PermissionError('rotation denied')
        publish(staged, target)

    with monkeypatch.context() as patch:
        patch.setattr(status_file, '_publish', busy_cluster_only)
        result = cluster.perform_rolling_update_restart(apply_update=False)
        assert result['ok'] and cluster.update_restarts == 1
        assert cluster.recent_errors[-1]['source'] == 'status.publish'
        with pytest.raises(PermissionError):
            cluster.write_cluster_status()
    cluster.write_cluster_status()
    assert status_file.read_snapshot(cluster.state_dir)['zone'] == cluster.gateway_zone
    assert cluster.update_restarts == 1


@pytest.mark.parametrize('zone', ['ebo_m12aa', 'raid_star_forge'])
def test_area_boot_preserves_complete_galaxy_status(cluster, zone):
    from kotor_player2.mmo_server.status_file import read_snapshot

    snapshot = cluster.write_cluster_status()
    before = (cluster.state_dir / 'server-status.json').read_bytes()
    assert snapshot['mode'] == 'multishard_cluster'
    cluster.ensure_shard(zone)
    assert (cluster.state_dir / 'server-status.json').read_bytes() == before
    cluster.write_cluster_status()
    current = read_snapshot(cluster.state_dir)
    assert {row['zone'] for row in current['active_shards']} == {zone, cluster.gateway_zone}


def test_standalone_world_initialization_publishes_its_status(standalone):
    from kotor_player2.mmo_server.status_file import read_snapshot

    standalone.initialize_world()
    assert read_snapshot(standalone.server_dir)['zone'] == standalone.zone.zone_id


def test_status_cleanup_failure_keeps_original_error(tmp_path, monkeypatch):
    from kotor_player2.mmo_server import status_file

    target = tmp_path / 'server-status.json'
    target.write_bytes(b'{}')

    def busy(staged, dest):
        raise PermissionError('replace denied')

    def locked(*args, **kwargs):
        raise PermissionError('cleanup denied')

    with monkeypatch.context() as patch:
        patch.setattr(status_file, '_publish', busy)
        patch.setattr(type(target), 'unlink', locked)
        with pytest.raises(status_file.SnapshotDenied, match='replace denied') as caught:
            status_file.write_snapshot(tmp_path, {'new': True})
    assert 'cleanup' in caught.value.__notes__[0]
    assert target.read_bytes() == b'{}'
    assert len(list(tmp_path.glob('.server-status-*.tmp'))) == 1
