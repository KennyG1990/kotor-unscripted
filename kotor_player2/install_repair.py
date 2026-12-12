"""Stage launcher installs beside a recoverable previous version, without deleting game data."""
from pathlib import Path
import os
import shutil
import stat
from uuid import uuid4

from . import games, install


def _kind(path):
    """Return the file type, refusing redirected paths including Windows junctions."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise install.SetupError(f'Cannot repair through a link or junction: {path}')
    if stat.S_ISREG(info.st_mode):
        return 'file'
    if stat.S_ISDIR(info.st_mode):
        return 'dir'
    raise install.SetupError(f'Unsupported file in installation: {path}')


def _directory(root, path):
    here = root
    for part in path.relative_to(root).parts:
        here /= part
        if _kind(here) == 'file':
            raise install.SetupError(f'Expected a folder: {here}')
    return path


def _walk(path):
    for child in path.iterdir():
        kind = _kind(child)
        if kind is None:
            raise install.SetupError(f'File changed during repair: {child}')
        yield child, kind
        if kind == 'dir':
            yield from _walk(child)


def destination(root, game_id):
    spec = games.profile_for(game_id)
    primary = _directory(root, root / spec['install_subdir'])
    for name in spec.get('alt_subdirs', ()):
        alt = _directory(root, root / name)
        if alt.exists() and (not primary.exists() or games.check_game_source(game_id, primary)):
            if primary.exists() and games.check_game_source(game_id, alt):
                raise install.SetupError('Two incomplete installations found. Check both save folders before repair.')
            return alt
    return primary


def _saves(folder):
    if _kind(folder) is None:
        return None, {}
    matches = [p for p in folder.iterdir() if p.name.casefold() == 'saves']
    if not matches:
        return None, {}
    if len(matches) != 1 or _kind(matches[0]) != 'dir':
        raise install.SetupError('Ambiguous save folder. Check the installation before repair.')
    path = matches[0]
    return path, {p.relative_to(path): install._digest(p) if kind == 'file' else None
                  for p, kind in _walk(path)}


def _check_source(src, dest, storage):
    for folder in (*src.parents, src):
        _kind(folder)
    for other in (dest, storage):
        if src.is_relative_to(other) or other.is_relative_to(src):
            raise install.SetupError('Choose a retail folder separate from the installed game and repair storage.')
    selected = {name.casefold() for name in install.RESOURCE_ROOTS + install.ROOT_FILES}
    for child in src.iterdir():
        if child.name.casefold() in selected and _kind(child) == 'dir':
            for _ in _walk(child):
                pass


def _rename(source, target):
    if _kind(target) is not None:
        raise install.SetupError(f'Repair destination is occupied: {target}')
    source.rename(target)


def _publish(dest, staged, previous, expected):
    if _kind(dest) is None:
        if expected is not None:
            raise install.SetupError('The existing installation disappeared during repair.')
        _rename(staged, dest)
        return
    if expected is None or not os.path.samestat(dest.stat(), expected):
        raise install.SetupError('Installation changed during repair.')
    _rename(dest, previous)
    try:
        if _saves(previous)[1] != _saves(staged)[1]:
            raise install.SetupError('Saved games changed during repair. Close the game and retry.')
        _rename(staged, dest)
    except Exception:
        try:
            _rename(previous, dest)
        except Exception as error:
            raise install.SetupError(f'Restore blocked. Keep the previous installation at {previous}.') from error
        raise


def require_clear(root, game_id):
    storage = _directory(root, root / 'local' / 'install-repair')
    active = storage / (game_id + '-pending')
    if _kind(active) is not None:
        raise install.SetupError(f'Unfinished repair. Check recovery files in {active} before continuing.')
    return active


def copy_verified(root, game_id, src, dest, progress, on_progress):
    """Keep an interrupted switch visible. Never guess which old save set to restore."""
    active = require_clear(root, game_id)
    storage = active.parent
    src = Path(os.path.abspath(src))
    _check_source(src, dest, storage)
    legacy = root / 'local/saves-repair-backup'
    old = dest.stat() if _kind(dest) else None
    saves, before = _saves(dest)
    if _kind(legacy) and not any(before.values()):
        raise install.SetupError(f'An older save backup needs recovery first: {legacy}')

    storage.mkdir(parents=True, exist_ok=True)
    active.mkdir()
    staged, previous = active / 'replacement', active / 'previous'
    archive = storage / (game_id + '-' + uuid4().hex)
    committed = False
    try:
        install.copy_game(src, staged, progress=progress, on_progress=on_progress,
                          validator=lambda p: games.check_game_source(game_id, p))
        problem = games.check_game_source(game_id, staged)
        if problem:
            raise install.SetupError(problem)
        if destination(root, game_id) != dest:
            raise install.SetupError('Installation selection changed during repair.')
        if _saves(dest) != (saves, before):
            raise install.SetupError('Saved games changed during repair. Close the game and retry.')
        if saves is not None:
            shutil.copytree(saves, staged / 'saves', dirs_exist_ok=True, symlinks=True)
        if _saves(staged)[1] != before:
            raise install.SetupError('Save verification failed. The previous game is unchanged.')
        dest.parent.mkdir(parents=True, exist_ok=True)
        _publish(dest, staged, previous, old)
        committed = True
    finally:
        # Leave a failed rollback at its known location, blocking another copy.
        if committed or _kind(previous) is None:
            try:
                if not any(active.iterdir()):
                    active.rmdir()
                else:
                    _rename(active, archive)
                    progress(f'Retained repair files in {archive}.')
            except OSError:
                progress(f'Repair files remain in {active}. Check them before another repair.')
