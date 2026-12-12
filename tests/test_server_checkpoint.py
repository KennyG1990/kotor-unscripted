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
