"""Both native companion seats must use the same checked installation."""
from unittest.mock import MagicMock, Mock

import pytest

from kotor_player2 import engine, games, install
from test_launcher_server import _make_fake_kotor


class GuestStarted(Exception):
    pass


@pytest.fixture
def setup(tmp_path, monkeypatch):
    calls = []
    profile = Mock(snapshot=lambda: {'name': 'Guest'})
    chosen = dict(host=tmp_path, join=tmp_path, name='fixture', sha256='', host_args=())
    monkeypatch.setattr(engine, 'engine_set', lambda root: chosen)
    monkeypatch.setattr(engine, 'copy_runtime', Mock())
    monkeypatch.setattr(engine, 'available_port', lambda: 1)
    # Only exercise installation selection. The fake socket never binds on CI.
    monkeypatch.setattr(engine, 'socket', MagicMock())

    def start(exe, folder, runtime, name, *args, **kw):
        calls.append(folder)
        if name != 'HostPlayer':
            raise GuestStarted
        return Mock(pid=1), object()

    monkeypatch.setattr(engine, 'start_engine', start)
    return engine.GameBridge(tmp_path, profile, visible=False), calls


@pytest.mark.parametrize('primary', ['valid', 'absent', 'incomplete'])
def test_both_seats_use_checked_install(setup, primary):
    bridge, calls = setup
    root = bridge.root
    _make_fake_kotor(root / 'games/k1')
    if primary == 'valid':
        _make_fake_kotor(root / 'test-install')
    elif primary == 'incomplete':
        (root / 'test-install').mkdir()
    selected, valid = games.copied_game_dir(root)
    assert valid
    bridge.launch_host(for_companion=True)
    with pytest.raises(GuestStarted):
        bridge._start_guest(root / 'guest')
    assert calls == [selected, selected]


@pytest.mark.parametrize('shared', [False, True])
def test_guest_does_not_switch_if_primary_appears_after_launch(setup, shared):
    bridge, calls = setup
    root = bridge.root
    alt = _make_fake_kotor(root / 'games/k1')
    bridge.launch_host(for_companion=True)
    _make_fake_kotor(root / 'test-install')
    guest = bridge
    if shared:
        guest = engine.GameBridge(root, bridge.profile, visible=False)
        guest.first = bridge
        guest._share_host()
    with pytest.raises(GuestStarted):
        guest._start_guest(root / 'guest')
    assert calls == [alt, alt]


def test_changed_install_requires_restart(setup):
    bridge, calls = setup
    current = _make_fake_kotor(bridge.root / 'test-install')
    bridge.launch_host(for_companion=True)
    current.rename(bridge.root / 'previous')
    _make_fake_kotor(current)
    with pytest.raises(RuntimeError, match='changed'):
        bridge._start_guest(bridge.root / 'guest')
    assert calls == [current]


def test_unfinished_repair_blocks_direct_bridge(setup):
    bridge, calls = setup
    _make_fake_kotor(bridge.root / 'games/k1')
    (bridge.root / 'local/install-repair/k1-pending').mkdir(parents=True)
    with pytest.raises(install.SetupError, match='Unfinished repair'):
        bridge.launch_host(for_companion=True)
    assert not calls


@pytest.mark.parametrize('pending', [True, False])
def test_demo_always_requires_its_primary_install_before_handoff(setup, monkeypatch, pending):
    import json
    bridge, calls = setup
    root = bridge.root
    _make_fake_kotor(root / 'games/k1')
    run = root / 'local/live-demos/fixture'
    run.mkdir(parents=True)
    if pending:
        _make_fake_kotor(root / 'test-install')
        (root / 'local/install-repair/k1-pending').mkdir(parents=True)
    record = dict(host_pid=123, worker_pid=456, run=str(run))
    (root / 'local/live-demo-current.json').write_text(json.dumps(record), encoding='utf-8')
    monkeypatch.setattr(engine, 'process_running', lambda pid: True)
    upstream = Mock(side_effect=AssertionError('demo handoff attempted'))
    monkeypatch.setattr(engine, 'upstream_engine_set', upstream)
    with pytest.raises((install.SetupError, RuntimeError), match='Unfinished repair|missing'):
        bridge.connect()
    assert not (run / 'stop-guest').exists()
    bridge.profile.configure.assert_not_called()
    assert not calls


def test_failed_relaunch_cannot_change_active_binding(setup, monkeypatch):
    bridge, calls = setup
    alt = _make_fake_kotor(bridge.root / 'games/k1')
    bridge.launch_host(for_companion=True)
    _make_fake_kotor(bridge.root / 'test-install')
    with monkeypatch.context() as ctx:
        ctx.setattr(engine, 'start_engine', Mock(side_effect=OSError('port in use')))
        with pytest.raises(OSError, match='port in use'):
            bridge.launch_host(for_companion=True)
    with pytest.raises(GuestStarted):
        bridge._start_guest(bridge.root / 'guest')
    assert calls == [alt, alt]
