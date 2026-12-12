"""Discardable data only. Exercise the real launcher copy worker and its failure paths."""
from pathlib import Path
from threading import Event
import time
from unittest.mock import Mock

import pytest

from kotor_player2 import install, launcher_app
from test_launcher_server import _make_fake_kotor, _make_fake_mod_root


@pytest.fixture
def lab(tmp_path):
    root = _make_fake_mod_root(tmp_path / 'mod')
    src = _make_fake_kotor(tmp_path / 'retail')
    dest = _make_fake_kotor(root / 'test-install')
    (src / 'dialog.tlk').write_bytes(b'new')
    slot(dest).write_bytes(b'active')
    state = launcher_app.LauncherState(root)
    state.refresh_preflight = Mock()
    return state, src, dest


def slot(folder):
    file = folder / 'saves' / '00001 - traveller' / 'savegame.sav'
    file.parent.mkdir(parents=True, exist_ok=True)
    return file


def finish(state):
    deadline = time.monotonic() + 10
    while state.copy_job['state'] == 'running' and time.monotonic() < deadline:
        time.sleep(.01)
    assert state.copy_job['state'] in ('done', 'error')
    return state.copy_job['state']


def repair(state, src, **kw):
    try:
        assert state.start_copy(str(src), repair=True, **kw)['started']
    except ValueError:
        return 'error'
    return finish(state)


def test_interrupted_repair_and_retry_preserve_both_generations(lab, monkeypatch):
    state, src, dest = lab
    original = slot(dest)
    legacy = slot(state.root / 'local' / 'legacy')
    backup = state.root / 'local' / 'saves-repair-backup'
    legacy.parents[1].rename(backup)
    prior = backup / legacy.parent.name / legacy.name
    prior.write_bytes(b'older')
    before = (dest / 'dialog.tlk').read_bytes()
    with monkeypatch.context() as ctx:
        ctx.setattr(install, 'copy_game', Mock(side_effect=OSError('copy interrupted')))
        assert repair(state, src) == 'error'
    assert prior.read_bytes() == b'older'
    assert original.read_bytes() == b'active'
    assert (dest / 'dialog.tlk').read_bytes() == before
    assert repair(state, src) == 'done'
    assert prior.read_bytes() == b'older'
    assert original.read_bytes() == b'active'
    assert (dest / 'dialog.tlk').read_bytes() == b'new'
    assert any(p.read_bytes() == b'active' for p in (state.root / 'local/install-repair').rglob('savegame.sav'))


def test_legacy_without_active_saves_needs_recovery(lab):
    state, src, dest = lab
    legacy = state.root / 'local/saves-repair-backup'
    legacy.parent.mkdir(exist_ok=True)
    (dest / 'saves').rename(legacy)
    assert repair(state, src) == 'error'
    assert next(legacy.rglob('savegame.sav')).read_bytes() == b'active'


def test_alternate_install_remains_the_active_one(lab):
    state, src, dest = lab
    alt = state.root / 'games/k1'
    alt.parent.mkdir(exist_ok=True)
    dest.rename(alt)
    assert repair(state, src) == 'done'
    assert not dest.exists()
    assert (alt / 'dialog.tlk').read_bytes() == b'new'
    assert slot(alt).read_bytes() == b'active'


def test_never_copy_from_the_destination(lab):
    state, _, dest = lab
    saved = slot(dest)
    assert repair(state, dest) == 'error'
    assert saved.read_bytes() == b'active'


@pytest.mark.parametrize('proc', ['game_proc', 'coop_host_proc', 'coop_join_proc', 'sandbox_server_proc'])
def test_active_process_blocks_repair(lab, proc):
    state, src, dest = lab
    setattr(state, proc, Mock(poll=lambda: None))
    assert repair(state, src) == 'error'
    assert (dest / 'dialog.tlk').read_bytes() != b'new'


def test_waiting_worker_blocks_launch_and_keeps_status_responsive(lab, monkeypatch):
    state, src, _ = lab
    entered, resume = Event(), Event()

    def blocked(*args, **kwargs):
        entered.set()
        assert resume.wait(5)
        raise OSError('interrupted')

    monkeypatch.setattr(install, 'copy_game', blocked)
    assert state.start_copy(str(src), repair=True)['started']
    try:
        assert entered.wait(3)
        assert state.has_active_children()
        for method, args in [(state.launch_game, ()), (state.launch_sandbox, ()),
                             (state.start_coop_join, ({},)), (state.start_coop_host, ({},)),
                             (state.connect_sandbox_client, ({},)), (state.start_sandbox_server, ({},))]:
            with pytest.raises(ValueError, match='copy|repair'):
                method(*args)
    finally:
        resume.set()
        assert finish(state) == 'error'


@pytest.mark.parametrize('block_restore', [False, True])
def test_blocked_publish_restores_or_preserves_pending(lab, monkeypatch, block_restore):
    from kotor_player2 import install_repair
    state, src, dest = lab
    original = install_repair._rename
    saved = slot(dest)

    def fail(source, target):
        if target == dest and (source.name == 'replacement' or block_restore):
            raise PermissionError('sharing violation')
        original(source, target)

    with monkeypatch.context() as ctx:
        ctx.setattr(install_repair, '_rename', fail)
        assert repair(state, src) == 'error'
    if block_restore:
        pending = state.root / 'local/install-repair/k1-pending/previous'
        assert (pending / saved.relative_to(dest)).read_bytes() == b'active'
        assert 'Restore blocked' in state.copy_job['error']
        assert not dest.exists()
        with pytest.raises(install.SetupError, match='Unfinished repair'):
            state.start_copy(str(src))
        assert 'Restore blocked' in state.copy_job['error']
        assert not dest.exists()
    else:
        assert saved.read_bytes() == b'active'
        assert repair(state, src) == 'done'
        assert saved.read_bytes() == b'active'


@pytest.mark.parametrize('stage', ['copying', 'switching', 'corrupt'])
def test_changed_or_corrupt_saves_never_replace_active_game(lab, monkeypatch, stage):
    from kotor_player2 import install_repair
    state, src, dest = lab
    saved = slot(dest)
    original = install_repair._rename

    def intercept(source, target):
        original(source, target)
        if target.name == 'previous' and stage == 'switching':
            (target / saved.relative_to(dest)).write_bytes(b'changed')

    def copy(*args, **kw):
        result = real_copy(*args, **kw)
        if stage == 'copying':
            saved.write_bytes(b'changed')
        return result

    def duplicate(*args, **kw):
        result = real_duplicate(*args, **kw)
        if stage == 'corrupt' and args[0] == dest / 'saves':
            (result / saved.relative_to(dest / 'saves')).write_bytes(b'corrupt')
        return result

    real_copy, real_duplicate = install.copy_game, install_repair.shutil.copytree
    monkeypatch.setattr(install, 'copy_game', copy)
    monkeypatch.setattr(install_repair, '_rename', intercept)
    monkeypatch.setattr(install_repair.shutil, 'copytree', duplicate)
    assert repair(state, src) == 'error'
    assert saved.read_bytes() == (b'active' if stage == 'corrupt' else b'changed')
    assert (dest / 'dialog.tlk').read_bytes() != b'new'


def test_reject_unusable_staged_install(lab, monkeypatch):
    state, src, dest = lab
    monkeypatch.setattr(install, 'copy_game', lambda src, target, **kw: target.mkdir())
    assert repair(state, src) == 'error'
    assert (dest / 'dialog.tlk').read_bytes() != b'new'


@pytest.mark.parametrize('location', ['saves', 'games', 'data', 'chitin.key', 'local'])
def test_redirected_storage_is_refused(lab, monkeypatch, location):
    import stat
    from types import SimpleNamespace
    state, src, dest = lab
    if location == 'games':
        (src / 'swkotor.exe').rename(src / 'swkotor2.exe')
    target = {'games': state.root / 'games', 'saves': dest / 'saves', 'local': state.root / 'local',
              'data': src / 'data', 'chitin.key': src / 'chitin.key'}[location]
    real_stat = Path.lstat

    def redirected(path):
        if path == target:
            return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        return real_stat(path)

    monkeypatch.setattr(Path, 'lstat', redirected)
    assert repair(state, src, game_id='k2' if location == 'games' else 'k1') == 'error'
    assert slot(dest).read_bytes() == b'active'


def test_two_profiles_and_no_retail_saves(lab):
    state, src, dest = lab
    (src / 'swkotor.exe').rename(src / 'swkotor2.exe')
    slot(src).write_bytes(b'retail')
    assert repair(state, src, game_id='k2') == 'done'
    k2 = state.root / 'games/k2'
    assert not list((k2 / 'saves').iterdir())
    slot(k2).write_bytes(b'sequel')
    assert repair(state, src, game_id='k2') == 'done'
    assert slot(k2).read_bytes() == b'sequel'
    assert slot(src).read_bytes() == b'retail'
    assert slot(dest).read_bytes() == b'active'


def test_post_install_check_failure_reports_committed_copy(lab):
    state, src, dest = lab
    state.refresh_preflight.side_effect = RuntimeError('test')
    assert repair(state, src) == 'error'
    assert 'Game data installed' in state.copy_job['error']
    assert (dest / 'dialog.tlk').read_bytes() == b'new'
    assert slot(dest).read_bytes() == b'active'


def test_pending_primary_blocks_alternate_shortcut_and_launch(lab):
    state, src, dest = lab
    alt = _make_fake_kotor(state.root / 'games/k1')
    slot(alt).write_bytes(b'stale')
    previous = state.root / 'local/install-repair/k1-pending/previous'
    previous.parent.mkdir(parents=True)
    dest.rename(previous)
    with pytest.raises(ValueError, match='Unfinished repair'):
        state.start_copy(str(src))
    with pytest.raises(ValueError, match='Unfinished repair'):
        state.launch_game()
    state.refresh_preflight.assert_not_called()
    assert slot(previous).read_bytes() == b'active'


def test_closing_process_blocks_copy_until_exit(lab):
    state, src, dest = lab
    proc = Mock(poll=Mock(return_value=None))
    state.coop_join_proc = proc
    state._terminate_proc = Mock()
    state.coop_status_snapshot = Mock(return_value={})
    state.stop_coop_session('join')
    assert repair(state, src) == 'error'
    proc.poll.return_value = 0
    assert repair(state, src) == 'done'


def test_repeated_server_start_does_not_hold_state_lock_during_snapshot(lab):
    state, _, _ = lab
    state.sandbox_server_proc = Mock(poll=lambda: None)

    def snapshot():
        assert state._lock.acquire(blocking=False)
        state._lock.release()
        return {}

    state.sandbox_server_snapshot = snapshot
    assert state.start_sandbox_server({})['already_running']
