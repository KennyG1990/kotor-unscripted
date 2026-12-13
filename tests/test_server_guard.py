"""No game, live users, network configuration, or model calls."""
from pathlib import Path
import subprocess
import time
from unittest.mock import Mock

import pytest

from kotor_player2 import launcher_app, server_guard
import test_install_repair as fixtures
from test_install_repair import repair, slot

lab = fixtures.lab


def test_timeout_keeps_control_and_never_targets_status_pids(lab, monkeypatch):
    state, src, dest = lab
    server = state.sandbox_server_dir
    (server / 'server-status.json').write_text('{"active_shards":[{"pid":23456}]}')
    (server / 'rcon.json').write_text('{}')
    proc = Mock()
    proc.poll.return_value = None
    proc.wait.side_effect = subprocess.TimeoutExpired('fixture', 15)
    state.sandbox_server_proc = proc
    state._server_run = server_guard.ServerRun(server, 27444)
    state.sandbox_server_snapshot = Mock(return_value={})
    run = Mock()
    monkeypatch.setattr(subprocess, 'run', run)
    assert not state.stop_sandbox_server()['ok']
    proc.kill.assert_not_called()
    proc.terminate.assert_not_called()
    run.assert_not_called()
    assert (server / 'rcon.json').exists()
    assert state._server_run.signal.exists()
    assert state.sandbox_server_proc is proc
    assert repair(state, src) == 'error'
    assert slot(dest).read_bytes() == b'active'
    proc.poll.return_value = 0
    assert state.stop_sandbox_server()['ok']
    assert not (server / 'rcon.json').exists()
    assert repair(state, src) == 'done'


def test_unreadable_guard_refuses_copy_and_launch(lab, monkeypatch):
    state, src, dest = lab
    monkeypatch.setattr(server_guard, '_open', Mock(side_effect=PermissionError()))
    with pytest.raises(server_guard.Unavailable):
        state.start_sandbox_server({})
    assert repair(state, src) == 'error'
    assert slot(dest).read_bytes() == b'active'
    state.refresh_preflight.assert_not_called()


def test_copy_excludes_server_even_in_second_launcher(lab, monkeypatch):
    state, src, _ = lab
    other = launcher_app.LauncherState(state.root)
    original = launcher_app.install_repair.copy_verified

    def inspect(*args):
        with pytest.raises(server_guard.Unavailable):
            other.start_sandbox_server({})
        return original(*args)

    monkeypatch.setattr(launcher_app.install_repair, 'copy_verified', inspect)
    assert repair(state, src) == 'done'
    with server_guard.reserve(state.root):
        pass


# Run the actual CLI and the default shard spawner. Replace only the game, game
# protocol and services with a bounded child and offline stubs in a scratch root.
_COORDINATOR = """
import os, sys
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0, SOURCE)
from tools import sandbox_server as cli
from kotor_player2 import sandbox_cluster as sc
root = cli.ROOT = Path.cwd()
sc.eng_mod.engine_binary_name = lambda *a: 'engine.exe'
sc.eng_mod.available_port = lambda *a: 0
sc.eng_mod.Channel = Mock()
sc.wait_for_dedicated_world = Mock()
sc.build_shard_launch_plan = lambda cmd, rt, env: ([sys.executable, '-c', CHILD, str(root)], env)
cls = cli.SandboxClusterCoordinator
cls.start_rcon_server = lambda self: {'port': 0}
def boot(self):
    shard = self.state_dir / 'scratch'
    shard.mkdir()
    self._default_spawn_shard(self.config, shard)
    os._exit(73)
cls.boot_gateway = boot
sys.exit(cli.main())
"""

_CHILD = """
import sys, time
from pathlib import Path
root = Path(sys.argv[1])
(root / 'alive').touch()
for i in range(600):
    if (root / 'release').exists():
        break
    time.sleep(.025)
(root / 'finished').touch()
"""


def eventually(condition):
    until = time.monotonic() + 6
    while not condition():
        assert time.monotonic() < until
        time.sleep(.02)


def test_coordinator_loss_during_boot_and_launcher_reopen(lab):
    state, src, dest = lab
    root = state.root
    (root / 'tools').mkdir()
    (root / 'tools/sandbox_server.py').write_text(
        f'SOURCE = {str(Path(__file__).resolve().parents[1])!r}\nCHILD = {_CHILD!r}\n' + _COORDINATOR,
        encoding='utf8')
    state._require_core_install = Mock()
    state._sandbox_loopback_only = True
    state.sandbox_server_snapshot = Mock(return_value={})
    (state.sandbox_server_dir / 'stop-server').touch()
    try:
        assert state.start_sandbox_server({})['ok']
        assert not (state.sandbox_server_dir / 'stop-server').exists()
        result = state.sandbox_server_proc.wait(timeout=10)
        assert result == 73, (state.sandbox_server_dir / 'launcher-server.log').read_text(errors='replace')
        eventually((root / 'alive').exists)
        assert not (state.sandbox_server_dir / 'server-status.json').exists()
        assert not state.stop_sandbox_server()['ok']
        reopened = launcher_app.LauncherState(root)
        assert not reopened.stop_sandbox_server()['ok']
        assert not (state.sandbox_server_dir / 'stop-server').exists()
        for app in (state, reopened):
            with pytest.raises(server_guard.Unavailable):
                app.start_copy(str(src), repair=True)
            with pytest.raises(server_guard.Unavailable):
                app.start_sandbox_server({})
        assert slot(dest).read_bytes() == b'active'
        assert (dest / 'dialog.tlk').read_bytes() != b'new'
        assert not (root / 'finished').exists()
    finally:
        (root / 'release').touch()
    eventually((root / 'finished').exists)
    eventually(lambda: state.stop_sandbox_server()['ok'])
    reopened.refresh_preflight = Mock()
    assert repair(reopened, src) == 'done'
    assert slot(dest).read_bytes() == b'active'
    assert (dest / 'dialog.tlk').read_bytes() == b'new'


@pytest.mark.parametrize('signal', ['stop-server', 'stop-' + '1' * 32])
def test_stop_during_boot_survives_until_first_tick(tmp_path, monkeypatch, signal):
    from tools import sandbox_server as cli
    server = Mock()
    server.start_rcon_server.return_value = {'port': 0}

    def boot():
        (tmp_path / signal).touch()
        return {'boot': {}}

    server.boot_gateway.side_effect = boot
    server.all_procs_alive.side_effect = [True, False]
    factory = Mock(return_value=server)
    monkeypatch.setattr(cli, 'ROOT', tmp_path)
    monkeypatch.setattr(cli, 'SandboxClusterCoordinator', factory)
    monkeypatch.setattr(cli.signal, 'signal', Mock())
    assert cli.main(['--launcher-guard', 'stop-' + '1' * 32, '--loopback-only', '--state-dir', str(tmp_path)]) == 0
    assert factory.call_args.kwargs['launcher_guard'] == 0
    server.step_all.assert_not_called()
    server.shutdown.assert_called_once()


def test_no_owner_does_not_signal_or_clear_another_server(lab):
    state, _, _ = lab
    directory = state.sandbox_server_dir
    (directory / 'rcon.json').write_text('{}')
    state.stop_sandbox_server()
    assert (directory / 'rcon.json').is_file()
    assert not (directory / 'stop-server').exists()


@pytest.mark.parametrize('renewed', [False, True])
def test_timeout_finishes_without_retry_and_respects_new_lease(lab, renewed):
    state, _, _ = lab
    state.network_manager = manager = Mock(upnp_active=True, active_port=27444, lease_expires_at=time.monotonic() + 100)
    state.sandbox_server_proc = proc = Mock()
    proc.poll.return_value = None
    proc.wait.side_effect = subprocess.TimeoutExpired('fixture', 15)
    state._server_run = run = server_guard.ServerRun(state.sandbox_server_dir, 27444)
    assert not state.stop_sandbox_server()['ok']
    manager.cleanup.assert_not_called()
    with server_guard.reserve(state.root):
        if renewed:
            manager.lease_expires_at += 100
        proc.poll.return_value = 0
        assert state.sandbox_server_proc is proc
    eventually(lambda: not run.signal.exists() and state.sandbox_server_proc is None)
    with state._game_launch_lock:
        if renewed:
            manager.cleanup.assert_not_called()
        else:
            manager.cleanup.assert_called_once_with()


def test_delayed_stop_never_signals_or_cleans_replacement(lab):
    state, _, _ = lab
    directory = state.sandbox_server_dir
    state.sandbox_server_snapshot = Mock(return_value={})
    state.sandbox_server_proc = proc = Mock()
    state._server_run = old = server_guard.ServerRun(directory, 27444)
    replacement = []

    def replaced_between_poll_and_signal():
        replacement.append(server_guard.ServerRun(directory, 27444))
        (directory / 'rcon.json').write_text('replacement')
        return None

    proc.poll.side_effect = replaced_between_poll_and_signal

    def check(timeout):
        assert old.signal.exists()
        assert not replacement[0].signal.exists()
        assert not (directory / 'stop-server').exists()
        return 0

    proc.wait.side_effect = check
    assert state.stop_sandbox_server()['ok']
    assert (directory / 'rcon.json').read_text() == 'replacement'
    assert replacement[0].owner.read_text() == replacement[0].name


def fake_manager(root):
    manager = launcher_app.network_access.NetworkAccessManager(register_atexit=False)
    manager.launcher_lease = server_guard.AccessLease(root)
    manager.disable_access = Mock()
    return manager


def opened(manager, port=27444):
    with manager.launcher_lease.opening(port):
        manager.upnp_active = True
        manager.active_port = port
        manager.lease_expires_at = time.monotonic() + 600


@pytest.mark.parametrize('event', ['renewed', 'replacement', 'expired', 'missing', 'busy', 'other_port', 'original'])
def test_exit_callback_cannot_close_a_replacement(tmp_path, event):
    original = fake_manager(tmp_path)
    new = fake_manager(tmp_path)
    opened(original)
    port = original.active_port
    if event == 'renewed':
        opened(new)
    elif event == 'replacement':
        new.launcher_lease.starting(port)
    elif event == 'expired':
        original.lease_expires_at = time.monotonic() - 1
    elif event == 'missing':
        original.launcher_lease._marker(port).unlink()
    elif event == 'busy':
        with new.launcher_lease._lock(port):
            original.cleanup()
            original.disable_access.assert_not_called()
        return
    elif event == 'other_port':
        opened(new, port+1)
    else:
        original.launcher_lease.starting(port)
    original.cleanup()
    if event in ('original', 'other_port'):
        original.disable_access.assert_called_once_with(port)
        original.cleanup()
        original.disable_access.assert_called_once_with(port)
    else:
        original.disable_access.assert_not_called()
    new.disable_access.assert_not_called()


def test_exit_after_more_than_300_polls_releases_only_original(lab, monkeypatch):
    state, _, _ = lab
    state.network_manager = manager = fake_manager(state.root)
    opened(manager)
    state.sandbox_server_proc = state._stop_pending = proc = Mock()
    state._server_run = run = server_guard.ServerRun(state.sandbox_server_dir, manager.active_port)
    run.request_stop(manager)
    proc.poll.side_effect = [None] * 300 + [0]
    clock = Mock()
    clock.sleep.side_effect = [None] * 301
    monkeypatch.setattr(launcher_app, 'time', clock)
    state._await_server_exit(proc)
    assert state.sandbox_server_proc is state._stop_pending is None
    assert not run.signal.exists()
    manager.disable_access.assert_called_once_with(27444)


def test_same_expiry_renewal_is_not_the_original_claim(tmp_path, monkeypatch):
    manager = fake_manager(tmp_path)
    monkeypatch.setattr(server_guard, 'time', Mock(monotonic=lambda: 42))
    opened(manager)
    manager.lease_expires_at = 999
    run = server_guard.ServerRun(tmp_path, manager.active_port)
    run.request_stop(manager)
    original = manager.launcher_lease.claim
    opened(manager)
    manager.lease_expires_at = 999
    assert manager.launcher_lease.claim != original
    run.finish(manager)
    manager.disable_access.assert_not_called()
    manager.cleanup()
    manager.disable_access.assert_called_once_with(manager.active_port)


@pytest.mark.parametrize('outcome', ['stop', 'explicit', 'renew', 'failed'])
def test_launcher_access_ownership_across_restart(lab, outcome):
    state, _, _ = lab

    def configure(launcher):
        launcher._save_sandbox_cfg = Mock()
        launcher.sandbox_server_snapshot = Mock(return_value={})
        manager = launcher.network_manager
        manager.mapper = Mock()
        manager.mapper.open_udp_port.return_value = dict(message='opened', lease_seconds=600)
        manager.mapper.close_udp_port.return_value = dict(message='closed')
        manager._lan_ip_fn = lambda: '127.0.0.1'
        manager._firewall_runner = lambda *_: False
        return manager

    original = configure(state)
    result = state.configure_network_access({'action': 'open'})
    assert result['ok'] and result['upnp_active']
    run = server_guard.ServerRun(state.sandbox_server_dir, result['port'])
    run.request_stop(original)
    if outcome in ('renew', 'failed'):
        replacement = launcher_app.LauncherState(state.root)
        new = configure(replacement)
        if outcome == 'failed':
            new.mapper.open_udp_port.side_effect = TimeoutError()
        assert replacement.configure_network_access({'action': 'open'})['ok'] == (outcome == 'renew')
        run.finish(original)
        original.cleanup()
        original.mapper.close_udp_port.assert_not_called()
        new.mapper.close_udp_port.assert_not_called()
        new.cleanup()
        if outcome == 'renew':
            new.mapper.close_udp_port.assert_called_once_with(result['port'])
        else:
            new.mapper.close_udp_port.assert_not_called()
    else:
        if outcome == 'explicit':
            assert state.configure_network_access({'action': 'close'})['ok']
        run.finish(original)
        original.mapper.close_udp_port.assert_called_once_with(result['port'])
        original.cleanup()
        original.mapper.close_udp_port.assert_called_once_with(result['port'])
