"""Private copies of paused progress. Never load these into a live character."""
from contextlib import contextmanager
from dataclasses import dataclass
import json
import os
from pathlib import Path
import stat
import tempfile
import threading
import time
import uuid

from .. import world_identity
from . import admission


SAVED = 3
FAILED = 4
CRASH_AND_FAILURE = 5
REVIEW = ('Paused character progress was saved separately. Review the local held-progress '
          'folder alongside the current world before reconciling. No automatic merge.')
FAILURE = ('Could not confirm preservation of all paused character progress. '
           'Check local storage and any held-progress files before restarting.')


def exit_warning(code):
    return FAILURE if code in (FAILED, CRASH_AND_FAILURE) else REVIEW if code == SAVED else ''


@dataclass(frozen=True)
class Result:
    saved: int = 0
    failed: int = 0

    @property
    def code(self):
        return FAILED if self.failed else SAVED if self.saved else 0

    @property
    def message(self):
        return FAILURE if self.failed else REVIEW if self.saved else ''


def _folder(root, world):
    folder = root / ('held-progress-' + world)
    try:
        info = folder.lstat()
    except FileNotFoundError:
        return folder
    if not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise OSError('Recovery directory unavailable')
    return folder


def warning(root):
    """Do not inspect player contents or attribute another world's files to this one."""
    root = Path(root)
    try:
        world = world_identity.read_marker(root / 'cluster.db.world')
        if world:
            with os.scandir(_folder(root, world)) as entries:
                if any(entry.name.endswith('.json') for entry in entries):
                    return REVIEW
    except FileNotFoundError:
        return ''
    except Exception:
        return 'Unable to check local recovery storage.'
    return ''


def _publish(root, world, payload):
    # Stage next to the destination. A hard link publishes a complete file
    # without ever replacing an older version, even on a name collision.
    folder = _folder(root, world)
    folder.mkdir(mode=0o700, exist_ok=True)
    _folder(root, world)
    staged = None
    try:
        with tempfile.NamedTemporaryFile(dir=folder, suffix='.pending', delete=False) as dst:
            staged = Path(dst.name)
            dst.write(payload)
            dst.flush()
            os.fsync(dst.fileno())
        os.link(staged, folder / (uuid.uuid4().hex + '.json'))
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)


def _progress(value, path=()):
    # Legacy JSON can carry extra transport metadata in nested quest records.
    if isinstance(value, (list, tuple)):
        return [_progress(item, path + (None,)) for item in value]
    if not isinstance(value, dict):
        return value
    result = {}
    for key, item in value.items():
        label = ''.join(c for c in str(key).casefold() if c.isalnum())
        # Map keys are gameplay identifiers. Filter fields on the records
        # inside each map, not the identifiers of its members.
        member = (path in (('ship_crew',), ('ship_missions',)) and isinstance(item, dict)
                  or path in (('reputation',), ('faction_ranks',), ('npc_opinions',), ('ship_upgrades',))
                  and isinstance(item, (float, int)))
        story_flag = path == ('destiny',) and key == 'secret' and type(item) is bool
        if not member and not story_flag and (
                label.startswith(('account', 'connection', 'vault', 'rejoin', 'session', 'credential'))
                or label.endswith(('token', 'password', 'address', 'apikey', 'secret'))
                or label in ('ip', 'clientid', 'email', 'auth', 'bearer')):
            continue
        result[key] = _progress(item, path + (key,))
    return result


def _payload(area, world, name, revision, row):
    if not isinstance(row, dict) or row.get('name') != name:
        raise ValueError('Missing cached profile')
    record = dict(format=1, world=world, area=area, captured_ns=time.time_ns(),
                  base_revision=revision.hex() if revision is not None else None,
                  profile=_progress(row))
    return json.dumps(record, allow_nan=False, separators=(',', ':')).encode('utf-8')


def _preserve(areas, deadline):
    pending = []
    for area, daemon in areas:
        weekly = getattr(daemon, '_weekly_refresh_required', set())
        if not weekly and not getattr(daemon, '_held_profiles', None):
            continue
        store = daemon.cluster_store
        for name in sorted(daemon._active_guest_names | daemon._dirty_players | weekly):
            if name in weekly or admission.held(daemon, name):
                pending.append((store.state_dir, area, store._world_id, name,
                                daemon._profile_versions.get(name), daemon.players.get(name)))
    if not pending:
        return Result()

    # Bound encoding and disk waits together. Only publish bytes detached
    # while the tick gate is closed, never an encoding completed after timeout.
    saved = []

    def write():
        for root, area, world, name, revision, row in pending:
            if time.monotonic() >= deadline:
                break
            try:
                payload = _payload(area, world, name, revision, row)
                if time.monotonic() >= deadline:
                    break
                _publish(root, world, payload)
                saved.append(True)
            except Exception:
                continue

    writer = threading.Thread(target=write, name='held-progress', daemon=True)
    writer.start()
    writer.join(max(0, deadline - time.monotonic()))
    confirmed = len(saved)
    return Result(confirmed, len(pending) - confirmed)


class Shutdown:
    """Serialize explicit stop with game ticks. Preserve before managers tear down."""
    def __init__(self):
        self._tick = threading.Lock()
        self._stop = threading.Lock()
        self._closing = False
        self._result = None

    @contextmanager
    def tick(self):
        with self._tick:
            if self._closing:
                raise RuntimeError('Server is shutting down')
            yield

    def finish(self, areas, cleanup, timeout=2.0):
        with self._stop:
            if self._result is not None:
                return self._result
            self._closing = True
            deadline = time.monotonic() + timeout
            self._result = Result(failed=1)
            try:
                if self._tick.acquire(timeout=timeout):
                    try:
                        self._result = _preserve(areas(), deadline)
                    finally:
                        self._tick.release()
            except Exception:
                self._result = Result(failed=1)
            finally:
                cleanup()
            return self._result
