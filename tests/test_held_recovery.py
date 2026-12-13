"""Disposable shutdown and fresh-process evidence for paused player profiles."""
import json
import subprocess
import sys
import threading
import time
from unittest.mock import Mock

import pytest

import test_server_checkpoint
import test_server_guard
import test_travel_handoff
from test_vault_names import joined

route = test_travel_handoff.route
standalone = test_server_checkpoint.standalone
lab = test_server_guard.lab


def conflict(route):
    cluster, src, ship, guest = route
    cluster.step_all()
    src._ensure_player('Aria', mark_dirty=True)['bank_credits'] = 891
    ship.host.clients = [joined(8, 'Aria', 17, 'Other')]
    cluster.step_all()
    assert src._held_profiles == {'aria'}
    disk = cluster.cluster_store.load_player('Aria')
    disk['bank_credits'] = 444
    cluster.cluster_store.save_players({'Aria': disk})
    return cluster


def files(directory):
    return list(directory.glob('held-progress-*/*.json'))


def test_shutdown_keeps_both_versions_without_replay(route):
    cluster = conflict(route)
    location = cluster.state_dir
    result = cluster.shutdown()
    assert result == cluster.shutdown()
    assert not cluster.shards
    assert len(files(location)) == 1
    saved = json.loads(files(location)[0].read_bytes())
    assert saved['profile']['bank_credits'] == 891
    assert saved['profile']['last_level'] == 3
    assert len(saved['base_revision']) == 64
    assert saved['area'] == 'danm13'
    assert saved['world'] == (location/'cluster.db.world').read_text()
    assert not {'owner_token', 'vault_connection', 'vault_b64'} & saved['profile'].keys()
    assert (result.saved, result.failed) == (1, 0)
    code = """
import sys
from kotor_player2.cluster_store import ClusterStore
from kotor_player2.mmo_server import held_recovery
with ClusterStore(sys.argv[1]) as store:
    assert store.load_player('Aria')['bank_credits'] == 444
    assert store.load_vault_record('Aria')[0] == 'Aria'
    print(held_recovery.warning(store.state_dir))
"""
    check = subprocess.run([sys.executable, '-c', code, str(location)], capture_output=True,
                           check=True, text=True, timeout=15)
    assert 'held-progress' in check.stdout
    assert '891' not in check.stdout and 'Aria' not in check.stdout


def test_untouched_offline_or_unregistered_names_create_no_recovery(route):
    cluster, src, ship, guest = route
    src._ensure_player('Offline')
    src._dirty_players.clear()
    src._held_profiles.update({'offline', 'unknown'})
    result = cluster.shutdown()
    assert not files(cluster.state_dir)
    assert (result.saved, result.failed) == (0, 0)


def test_standalone_stop_retains_active_level_without_dirty_flag(standalone):
    d = standalone
    d.initialize_world()
    hero = joined(1, 'Hero', 7)
    d.host.clients = [hero]
    d.step()
    d._save_players()
    hero['guest']['level'] = 8
    d.step()
    d.host.clients.append(joined(2, 'Hero', 13, 'Second'))
    d.step()
    assert 'Hero' not in d._dirty_players
    assert d.shutdown().saved == 1
    assert d.shutdown().saved == 1
    record, = files(d.server_dir)
    assert json.loads(record.read_bytes())['profile']['last_level'] == 8


def test_preserve_divergent_versions_from_two_areas(route):
    cluster = conflict(route)
    _, _, ship, _ = route
    ship.players['Aria'] = dict(name='Aria', bank_credits=722)
    ship._dirty_players.add('Aria')
    result = cluster.shutdown()
    assert (result.saved, result.failed) == (2, 0)
    records = [json.loads(f.read_bytes()) for f in files(cluster.state_dir)]
    assert {r['area']: r['profile']['bank_credits'] for r in records} == {'danm13': 891, 'ebo_m12aa': 722}


def test_bad_profile_does_not_prevent_other_preservation_or_teardown(route):
    cluster = conflict(route)
    src = route[1]
    src.players['Broken'] = dict(name='Broken', bad=float('nan'))
    src._dirty_players.add('Broken')
    src._held_profiles.add('broken')
    result = cluster.shutdown()
    assert not cluster.shards
    assert (result.saved, result.failed) == (1, 1)
    assert len(files(cluster.state_dir)) == 1


def test_storage_refusal_does_not_skip_teardown(route):
    cluster = conflict(route)
    marker = cluster.state_dir / 'cluster.db.world'
    reserved = cluster.state_dir / ('held-progress-' + marker.read_text())
    reserved.write_bytes(b'unchanged')
    result = cluster.shutdown()
    assert not cluster.shards
    assert reserved.read_bytes() == b'unchanged'
    assert (result.saved, result.failed) == (0, 1)


def test_launch_stop_reports_preservation_failure(lab):
    state, _, _ = lab
    proc = Mock()
    proc.poll.return_value = 4
    state.sandbox_server_proc = proc
    state.sandbox_server_snapshot = Mock(return_value={})
    result = state.stop_sandbox_server()
    assert not result['ok'] and 'progress' in result['message']
    assert state.sandbox_server_proc is None


@pytest.mark.parametrize('code', [3, 4])
def test_late_stop_warning_survives_cleanup(lab, monkeypatch, code):
    from kotor_player2 import launcher_app

    state, _, _ = lab
    state.sandbox_server_proc = state._stop_pending = proc = Mock()
    proc.poll.side_effect = [None, code]
    monkeypatch.setattr(launcher_app, 'time', Mock())
    state._await_server_exit(proc)
    assert state.sandbox_server_proc is state._stop_pending is None
    assert 'progress' in state._server_storage_warning(None)
    assert ('separately' in state._server_storage_warning(None)) == (code == 3)


@pytest.mark.parametrize('mode', ['stop', 'crash', 'crash_and_failure'])
def test_operator_stop_and_interruption(route, monkeypatch, capsys, mode):
    from tools import sandbox_server as cli

    cluster = conflict(route)
    folder = cluster.state_dir
    monkeypatch.setattr(cli, 'SandboxClusterCoordinator', Mock(return_value=cluster))
    monkeypatch.setattr(cli, 'ROOT', route[1].root)
    monkeypatch.setattr(cli.signal, 'signal', Mock())
    monkeypatch.setattr(cluster, 'start_rcon_server', Mock(return_value={'port': 0}))
    monkeypatch.setattr(cluster, 'boot_gateway', Mock(return_value={'boot': {}}))
    monkeypatch.setattr(cluster.directory_publisher, 'maybe_publish', Mock())
    monkeypatch.setattr(cluster, 'all_procs_alive', Mock(return_value=True))
    monkeypatch.setattr(cli.diag_mod, 'collect_diagnostic_bundle', Mock(return_value={}))
    monkeypatch.setattr(cli.diag_mod, 'save_crash_bundle', Mock(return_value=(None, 'report')))
    def stop():
        if mode == 'crash_and_failure':
            route[1].players['Aria']['bank_credits'] = float('nan')
        if mode.startswith('crash'):
            raise RuntimeError('interrupted')
        (folder / 'stop-server').touch()
    monkeypatch.setattr(cluster, 'step_all', stop)
    monkeypatch.setattr(cluster, 'wait_next_tick', Mock())
    code = cli.main(['--loopback-only', '--state-dir', str(folder)])
    assert code == {'stop': 3, 'crash': 1, 'crash_and_failure': 5}[mode]
    if mode.startswith('crash'):
        cli.diag_mod.save_crash_bundle.assert_called_once()
    assert not cluster.shards and len(files(folder)) == int(mode != 'crash_and_failure')
    error = capsys.readouterr().err
    assert 'held-progress' in error
    assert 'Aria' not in error and '891' not in error


def test_interrupted_publication_does_not_expose_partial_copy(route, monkeypatch):
    from kotor_player2.mmo_server import held_recovery

    cluster = conflict(route)
    def interrupt(staged, published):
        assert json.loads(staged.read_bytes())['profile']['bank_credits'] == 891
        raise OSError('interrupted')
    monkeypatch.setattr(held_recovery.os, 'link', interrupt)
    assert cluster.shutdown().failed == 1
    assert not files(cluster.state_dir)
    assert not list(cluster.state_dir.glob('held-progress-*/*.pending'))
    assert not cluster.shards


def test_stop_under_unsettled_tick_is_bounded():
    from kotor_player2.mmo_server.held_recovery import Shutdown

    guard = Shutdown()
    cleanup = Mock()
    with guard.tick():
        start = time.monotonic()
        result = guard.finish(lambda: [], cleanup, timeout=0.05)
        assert time.monotonic() - start < 1
        assert result.failed
    cleanup.assert_called_once()
    with pytest.raises(RuntimeError, match='shutting down'):
        with guard.tick():
            pytest.fail('start after shutdown')


def test_slow_writer_does_not_hold_up_teardown(route, monkeypatch):
    from kotor_player2.mmo_server import held_recovery

    cluster = conflict(route)
    started, release, done = threading.Event(), threading.Event(), threading.Event()
    def blocked(*args):
        started.set()
        release.wait(8)
        done.set()
    monkeypatch.setattr(held_recovery, '_publish', blocked)
    try:
        start = time.monotonic()
        assert cluster.shutdown().failed == 1
        assert started.is_set() and not cluster.shards
        assert time.monotonic() - start < 5
    finally:
        release.set()
        assert done.wait(2)


def test_same_world_warning_never_uses_another_world_or_loads_progress(route):
    from kotor_player2.mmo_server import held_recovery

    cluster = conflict(route)
    location = cluster.state_dir
    assert cluster.shutdown().saved == 1
    record, = files(location)
    marker = location / 'cluster.db.world'
    original = marker.read_bytes()
    try:
        marker.write_bytes(b'a' * 32)
        assert not held_recovery.warning(location)
    finally:
        marker.write_bytes(original)
    assert 'held-progress' in held_recovery.warning(location)
    assert record.is_file()


@pytest.mark.parametrize('code', [4, 5])
def test_immediate_restart_cannot_silence_prior_failure(lab, monkeypatch, code):
    state, _, _ = lab
    state.sandbox_server_proc = state._stop_pending = proc = Mock()
    proc.poll.side_effect = [code]

    def unavailable(*args):
        raise RuntimeError('preflight failed')
    monkeypatch.setattr(state, '_start_guarded_server', unavailable)
    with pytest.raises(RuntimeError, match='preflight failed'):
        state.start_sandbox_server({})
    assert state._stop_pending is None
    assert 'progress' in state._server_storage_warning(None)


def test_recovery_excludes_legacy_metadata_at_any_depth(route):
    cluster = conflict(route)
    route[1].players['Aria'].update(accountId='OMIT', connection_name='OMIT',
                                    ship_crew={'owner_token': 'OMIT', 'pilot': {'connection': 'OMIT', 'rank': 1}},
                                    active_quest={'items': [dict(owner_token='OMIT', vault_b64='OMIT',
                                                                address='OMIT', earned=7)]})
    assert cluster.shutdown().saved == 1
    record, = files(cluster.state_dir)
    assert b'OMIT' not in record.read_bytes()
    assert json.loads(record.read_bytes())['profile']['active_quest']['items'] == [dict(earned=7)]


def test_discovery_failure_reports_only_a_generic_warning(route, monkeypatch):
    from kotor_player2.mmo_server import held_recovery

    cluster, *_ = route
    with monkeypatch.context() as patch:
        patch.setattr(held_recovery.os, 'scandir', Mock(side_effect=PermissionError('private location')))
        warning = held_recovery.warning(cluster.state_dir)
    assert 'Unable' in warning and 'private' not in warning


def test_slow_encoding_cannot_stall_recovery(standalone, monkeypatch):
    from kotor_player2.mmo_server import held_recovery

    d = standalone
    d._held_profiles.add('hero')
    d._active_guest_names.add('Hero')
    d.players['Hero'] = dict(name='Hero')
    release = threading.Event()
    original = held_recovery._payload

    def slow(*args):
        release.wait(2)
        return original(*args)

    monkeypatch.setattr(held_recovery, '_payload', slow)
    guard = held_recovery.Shutdown()
    try:
        start = time.monotonic()
        assert guard.finish(lambda: [('zone', d)], Mock(), timeout=0.05).failed == 1
        assert time.monotonic() - start < 1
    finally:
        release.set()


def test_launcher_reopens_same_world_with_warning_and_no_profile_details(route, lab, monkeypatch):
    from kotor_player2 import launcher_app

    cluster = conflict(route)
    assert cluster.shutdown().saved == 1
    state = launcher_app.LauncherState(lab[0].root, sandbox_server_dir=cluster.state_dir)
    monkeypatch.setattr(state.network_manager, 'status_snapshot', Mock(return_value={'lan_ip': ''}))
    monkeypatch.setattr(state.updater, 'current_head', Mock(return_value=''))
    monkeypatch.setattr(launcher_app.diag_mod, 'load_diag_token_settings', Mock(return_value={'configured': False}))
    warning = state.sandbox_server_snapshot()['storage_warning']
    assert 'held-progress' in warning and 'Aria' not in warning and '891' not in warning
    assert len(files(cluster.state_dir)) == 1


def test_shutdown_after_lost_world_preserves_copy_without_recreating_database(route):
    cluster = conflict(route)
    location = cluster.state_dir
    original = (location / 'cluster.db.world').read_text()
    db = location / 'cluster.db'
    db.rename(location / 'displaced.db')
    assert cluster.shutdown().saved == 1
    assert not db.exists()
    record, = files(location)
    assert json.loads(record.read_bytes())['world'] == original


def test_publish_never_replaces_a_prior_copy(route, monkeypatch):
    from kotor_player2.mmo_server import held_recovery

    cluster = conflict(route)
    folder = cluster.state_dir / ('held-progress-' + cluster.cluster_store._world_id)
    folder.mkdir()
    prior = folder / 'existing.json'
    prior.write_bytes(b'original')
    monkeypatch.setattr(held_recovery.uuid, 'uuid4', Mock(return_value=Mock(hex='existing')))
    assert cluster.shutdown().failed == 1
    assert prior.read_bytes() == b'original'
    assert files(cluster.state_dir) == [prior]


def test_recovery_keeps_exact_gameplay_including_hidden_destiny(route):
    cluster = conflict(route)
    row = route[1].players['Aria']
    row['destiny']['secret'] = True
    row['ship_crew'] = {'Vaultkeeper': {'rank': 3}, 'Secret': {'rank': 1}}
    expected = {k: v for k, v in row.items() if k not in {'owner_token', 'vault_b64', 'vault_connection'}}
    assert cluster.shutdown().saved == 1
    record, = files(cluster.state_dir)
    assert json.loads(record.read_bytes())['profile'] == json.loads(json.dumps(expected))
