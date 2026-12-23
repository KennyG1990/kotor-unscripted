"""One complete diagnostic snapshot. Gameplay saves use separate stores."""
from contextlib import contextmanager
import errno
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time


@contextmanager
def _access(target):
    """Keep cooperating Windows readers out of the short rename interval."""
    if os.name != 'nt':
        yield
        return

    import ctypes
    import _winapi
    from ctypes import wintypes

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    create = kernel.CreateMutexW
    create.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    create.restype = wintypes.HANDLE
    release = kernel.ReleaseMutex
    release.argtypes = (wintypes.HANDLE,)
    release.restype = wintypes.BOOL
    key = os.path.normcase(os.path.abspath(target))
    name = 'Local\\KotORStatus-' + hashlib.sha256(os.fsencode(key)).hexdigest()
    handle = create(None, False, name)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        result = _winapi.WaitForSingleObject(handle, 50)
        # An exited writer can leave an unused temporary file, but the
        # visible snapshot is still the previous or the next complete file.
        if result not in (0, 0x80):  # WAIT_OBJECT_0, WAIT_ABANDONED
            raise TimeoutError('Server status is busy')
        try:
            yield
        finally:
            if not release(handle):
                raise ctypes.WinError(ctypes.get_last_error())
    finally:
        _winapi.CloseHandle(handle)


def _during_rotation(operation):
    # Windows may deny either a read or a replace while another handle closes.
    # Python file.open can expose only EACCES, without a Windows error code.
    for attempt in range(3):
        try:
            return operation()
        except PermissionError as exc:
            winerror = getattr(exc, 'winerror', None)
            sharing = winerror in (5, 32) or (winerror is None and os.name == 'nt' and exc.errno == errno.EACCES)
            if not sharing or attempt == 2:
                raise
            time.sleep(0.005)


def read_snapshot(directory):
    target = Path(directory) / 'server-status.json'
    try:
        with _access(target):
            text = _during_rotation(target.read_bytes)
        snapshot = json.loads(text)
        return snapshot if isinstance(snapshot, dict) else {}
    except (OSError, ValueError):
        return {}


def _publish(staged, target):
    with _access(target):
        _during_rotation(lambda: os.replace(staged, target))


class SnapshotBusy(TimeoutError):
    pass


class SnapshotDenied(PermissionError):
    pass


PUBLICATION_ERRORS = (SnapshotBusy, SnapshotDenied)


def write_snapshot(directory, summary):
    target = Path(directory) / 'server-status.json'
    text = json.dumps(summary, indent=2)
    staged = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=target.parent,
                                         prefix='.server-status-', suffix='.tmp', delete=False) as stream:
            staged = Path(stream.name)
            stream.write(text)
        try:
            _publish(staged, target)
        except TimeoutError as exc:
            raise SnapshotBusy(*exc.args) from exc
        except PermissionError as exc:
            raise SnapshotDenied(*exc.args) from exc
    except BaseException as exc:
        if staged is not None:
            try:
                staged.unlink(missing_ok=True)
            except OSError as cleanup:
                exc.add_note(f'Status cleanup deferred ({type(cleanup).__name__})')
        raise
