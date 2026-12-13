"""Hold the installation until the last launcher-managed dedicated shard exits.

The dedicated engine disables console commands. Its otherwise unused stdin carries
a duplicate of the guard file through both spawns. Close only our copy, never
explicitly unlock it while descendants may still own the same open file.
"""
from contextlib import contextmanager
import os
import stat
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
    try:
        folder = install_repair._directory(root, root / 'local')
        folder.mkdir(exist_ok=True)
        path = folder / 'dedicated-server.lock'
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


class ServerRun:
    """Scope stop and cleanup to one launch, even across launcher instances."""

    def __init__(self, directory, port):
        self.name = 'stop-' + uuid4().hex
        self.signal = directory / self.name
        self.owner = directory / 'launcher-session'
        self.port = port
        self.lease = None
        marker = directory / (self.name + '.tmp')
        with marker.open('x', encoding='ascii') as output:
            output.write(self.name)
        marker.replace(self.owner)

    def request_stop(self, manager):
        self.signal.touch(exist_ok=True)
        if self.lease is None:
            self.lease = getattr(manager, 'lease_expires_at', 0)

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
                and self.lease == manager.lease_expires_at):
            try:
                manager.disable_access(self.port)
            except Exception:
                pass  # Retain the manager's own exit cleanup for the original lease.
