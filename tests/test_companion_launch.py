"""STAB-4. No real process or AI service is needed to check the launch contract."""
from concurrent.futures import ThreadPoolExecutor, wait
from threading import Event
from unittest.mock import Mock

import pytest

from kotor_player2 import engine, launcher_app


@pytest.fixture
def launcher(tmp_path, monkeypatch):
    state = launcher_app.LauncherState(tmp_path)
    state.game_client_name = 'Previous'
    state.game_client_profile_dir = tmp_path / 'previous'
    checks = [dict(id=k, status='pass', label=k, summary='offline fixture')
              for k in ('engine_integrity', 'runtime_deps', 'game_data', 'workspace_ready', 'ai_service')]
    state.refresh_preflight = Mock(return_value=dict(checks=checks))
    spawn = Mock(return_value=Mock(pid=123))
    spawn.return_value.poll.return_value = None
    monkeypatch.setattr(launcher_app.subprocess, 'Popen', spawn)
    return state, spawn, checks


def test_primary_launch_after_sandbox_does_not_reuse_profile(launcher):
    state, spawn, _ = launcher
    assert state.launch_game()['pid'] == 123
    assert state.game_client_name == ''
    assert state.game_client_profile_dir is None
    assert state.launch_game()['already_running']
    spawn.assert_called_once()
    assert spawn.call_args.args[0][-1] == '--play'


def test_failed_preflight_or_spawn_does_not_register_process(launcher):
    state, spawn, checks = launcher
    checks[-1]['status'] = 'fail'
    with pytest.raises(ValueError, match='AI service'):
        state.launch_game()
    spawn.assert_not_called()
    spawn.side_effect = OSError('fixture')
    with pytest.raises(OSError):
        state.launch_game(allow_unverified_ai=True)
    assert state.game_proc is None


@pytest.mark.parametrize('second', ['launch_game', 'launch_sandbox', 'connect_sandbox_client'])
def test_overlapping_requests_share_one_game_process(launcher, second):
    state, spawn, _ = launcher
    spawning, started, release = Event(), Event(), Event()

    def delayed(*args, **kwargs):
        spawning.set()
        assert release.wait(5)
        return spawn.return_value

    def again():
        started.set()
        if second == 'connect_sandbox_client':
            return state.connect_sandbox_client({})
        return getattr(state, second)()

    spawn.side_effect = delayed
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(state.launch_game)
        try:
            assert spawning.wait(5)
            other = pool.submit(again)
            assert started.wait(5)
            # Probe while the first process is still starting and no PID is visible.
            wait([other], timeout=0.2)
            state.touch_ui_heartbeat()
        finally:
            release.set()
        assert first.result()['pid'] == 123
        assert other.result()['already_running']
    spawn.assert_called_once()


def test_failed_launch_releases_the_game_slot(launcher):
    state, spawn, _ = launcher
    spawn.side_effect = OSError('fixture')
    with pytest.raises(OSError):
        state.launch_game()
    spawn.side_effect = None
    assert state.launch_game()['pid'] == 123


def test_existing_guest_without_class_label_uses_profile(tmp_path, monkeypatch):
    from test_launcher_server import _make_fake_kotor
    _make_fake_kotor(tmp_path / 'test-install')
    profile = Mock()
    profile.snapshot.return_value = dict(name='Guest', build=dict(class_name='soldier'))
    bridge = engine.GameBridge(tmp_path, profile, visible=False, host_port=0)
    bridge.engine = dict(join=tmp_path, sha256='unused')
    bridge.host = Mock()
    bridge.host.state.return_value = {'clients': []}
    guest = Mock()
    guest.state.side_effect = lambda cmd=None: (
        dict(classes=[dict(level=3, **{'class': 0})]) if cmd == 'coopsheet'
        else dict(state='joined', guest=dict(name='Guest', sent=True),
                  sheet=dict(valid=True, level=3), loaded=True))
    monkeypatch.setattr(engine, 'copy_runtime', Mock())
    monkeypatch.setattr(engine, 'start_engine', Mock(return_value=(Mock(), guest)))
    monkeypatch.setattr(engine, 'gui_values', lambda *_: {})
    monkeypatch.setattr(engine, 'wait_for', lambda fn, predicate, **kwargs: fn())
    bridge._start_guest(tmp_path)
    fields = profile.record_actual.call_args.args[0]['character_sheet']
    assert fields['LBL_CLASS1']['text'] == 'Soldier'
    assert fields['LBL_LEVEL1']['text'] == '3'
