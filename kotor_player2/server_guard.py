"""Hold the installation until the last launcher-managed dedicated shard exits.

The dedicated engine disables console commands. Its otherwise unused stdin carries
a duplicate of the guard file through both spawns. Close only our copy, never
explicitly unlock it while descendants may still own the same open file.
"""
from contextlib import contextmanager
import os
import stat
import time
from uuid import uuid4

from . import install_repair


class Unavailable(ValueError):
    pass


def _open(path):
    if os.name == 'nt':
        import _winapi
        import msvcrt

        # OPEN_ALWAYS, FILE_FLAG_OPEN_REPARSE_POINT, no sharing (including delete).
        handle = _winapi.CreateFile(str(path), _winapi.GENERIC_READ, 0, 0, 4, 0x00200000, 0)
        try:
            fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY | os.O_NOINHERIT)
        except BaseException:
            _winapi.CloseHandle(handle)
            raise
    else:
        import fcntl

        fd = os.open(path, os.O_RDONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BaseException:
            os.close(fd)
            raise
    return os.fdopen(fd, 'rb', buffering=0)


@contextmanager
def reserve(root):
    with _reserve_file(root, 'dedicated-server.lock') as stream:
        yield stream


@contextmanager
def _reserve_file(root, filename):
    try:
        folder = install_repair._directory(root, root / 'local')
        folder.mkdir(exist_ok=True)
        path = folder / filename
        if install_repair._kind(path) not in (None, 'file'):
            raise Unavailable('Check the dedicated server lock file before continuing.')
        stream = _open(path)
    except (OSError, ValueError) as error:
        raise Unavailable('Cannot confirm the dedicated server and all its areas have closed. '
                          'Wait for shutdown or repair to finish and check local storage access.') from error
    with stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise Unavailable('Invalid dedicated server lock file.')
        yield stream


class AccessLease:
    """Serialize automatic cleanup with a replacement launcher on this installation.

    A new server or explicit renewal supersedes a previous launcher's claim.
    Uncertain ownership leaves the existing finite lease to expire.
    """

    def __init__(self, root):
        self.root = root
        self.claim = None

    def _marker(self, port):
        return self.root / 'local' / f'launcher-access-{int(port)}'

    def _owns(self, marker):
        return (self.claim is not None and install_repair._kind(marker) == 'file'
                and marker.stat().st_size == len(self.claim)
                and marker.read_text(encoding='ascii') == self.claim)

    def _lock(self, port):
        return _reserve_file(self.root, f'launcher-access-{int(port)}.lock')

    def starting(self, port):
        with self._lock(port):
            marker = self._marker(port)
            if install_repair._kind(marker) == 'file' and not self._owns(marker):
                marker.unlink()

    @contextmanager
    def opening(self, port):
        with self._lock(port):
            # Invalidate the prior owner before the call. If the call times out
            # we cannot know whether the router installed a different mapping.
            marker = self._marker(port)
            name = uuid4().hex
            tmp = marker.with_suffix('.' + name)
            with tmp.open('x', encoding='ascii') as stream:
                stream.write(name)
            tmp.replace(marker)
            self.claim = None
            yield
            self.claim = name

    def cleanup(self, manager):
        port = manager.active_port
        if not manager.upnp_active or not port or self.claim is None:
            return
        try:
            with self._lock(port):
                marker = self._marker(port)
                if self._owns(marker) and manager.lease_expires_at > time.monotonic():
                    manager.disable_access(port)
                    marker.unlink(missing_ok=True)
        except (OSError, ValueError):
            return


class ServerRun:
    """Scope stop and cleanup to one launch, even across launcher instances."""

    def __init__(self, directory, port):
        self.name = 'stop-' + uuid4().hex
        self.signal = directory / self.name
        self.owner = directory / 'launcher-session'
        self.port = port
        self.lease = None
        self.lease_claim = None
        marker = directory / (self.name + '.tmp')
        with marker.open('x', encoding='ascii') as output:
            output.write(self.name)
        marker.replace(self.owner)

    @staticmethod
    def _claim(manager):
        return getattr(getattr(manager, 'launcher_lease', None), 'claim', None)

    def request_stop(self, manager):
        self.signal.touch(exist_ok=True)
        if self.lease is None:
            self.lease = getattr(manager, 'lease_expires_at', 0)
            self.lease_claim = self._claim(manager)

    def finish(self, manager):
        # Caller holds the installation guard. A replacement could already have
        # started and stopped while our old wait was still returning.
        try:
            self.signal.unlink(missing_ok=True)
            if (install_repair._kind(self.owner) != 'file' or self.owner.stat().st_size != len(self.name)
                    or self.owner.read_text(encoding='ascii') != self.name):
                return
            self.owner.unlink()
            (self.owner.parent / 'rcon.json').unlink(missing_ok=True)
        except (OSError, ValueError):
            return
        if (self.lease is not None and getattr(manager, 'upnp_active', False) and manager.active_port == self.port
                and self.lease_claim == self._claim(manager)
                and self.lease == manager.lease_expires_at and self.lease > time.monotonic()):
            try:
                manager.cleanup()
            except Exception:
                pass  # Retain the manager's own exit cleanup for the original lease.
