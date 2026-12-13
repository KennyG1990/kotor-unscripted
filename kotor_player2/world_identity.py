"""Persistent identity for a galaxy's SQLite file and its state directory."""
from contextlib import closing
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import time
import uuid


def _valid(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{32}', value) is not None


def _mismatch():
    return sqlite3.OperationalError('World identity unavailable or mismatched. Restore the matching world before startup.')


def read_marker(path: Path):
    try:
        if path.is_symlink():
            raise _mismatch()
        with path.open('rb') as src:
            value = src.read(33).decode('ascii')
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError):
        raise _mismatch() from None
    if not _valid(value):
        raise _mismatch()
    return value


def preflight(db: Path):
    """An existing marker forbids SQLite create mode, even for a first connection."""
    expected = read_marker(db.with_suffix('.db.world'))
    if expected is not None:
        try:
            if not db.is_file() or not db.stat().st_size:
                raise _mismatch()
        except OSError:
            raise _mismatch() from None
        verify_disk(db, expected, base_only=True)
        verify_disk(db, expected, base_only=False)
    return expected


def checkpoint_initial(conn, db, identity):
    """A passive checkpoint can return successfully with the identity still in WAL."""
    deadline = time.monotonic() + 5.0
    while True:
        result = conn.execute('PRAGMA wal_checkpoint(PASSIVE)').fetchone()
        if result is None:
            raise sqlite3.OperationalError('World identity checkpoint unavailable')
        busy, frames, copied = result
        if not busy and frames == copied and frames >= 0:
            return
        # A peer can finish publishing while this opener is waiting. Readers
        # may then pin later profile writes that startup need not checkpoint.
        published = preflight(db)
        if published is not None:
            if published != identity:
                raise _mismatch()
            return
        if (not busy and not 0 <= copied < frames) or time.monotonic() >= deadline:
            raise sqlite3.OperationalError('World identity checkpoint incomplete')
        time.sleep(0.025)


def verify_disk(db, expected, *, base_only):
    # Inspect the base separately. A journal can contain the identity page too.
    # Closing a writable connection to a mismatched WAL can checkpoint it.
    flags = '?mode=ro&immutable=1' if base_only else '?mode=ro'
    try:
        with closing(sqlite3.connect(db.absolute().as_uri() + flags, uri=True)) as conn:
            verify(conn, expected)
    except sqlite3.DatabaseError:
        raise _mismatch() from None


def verify(conn, expected):
    """Check the actual connection before changing journal mode or creating tables."""
    try:
        row = conn.execute("SELECT value FROM schema_meta WHERE key='world_id'").fetchone()
    except sqlite3.DatabaseError:
        raise _mismatch() from None
    if not row or row[0] != expected:
        raise _mismatch()


def establish(conn, expected):
    """Choose one identity under the same BEGIN IMMEDIATE as schema initialization."""
    row = conn.execute("SELECT value FROM schema_meta WHERE key='world_id'").fetchone()
    if row is None and expected is None:
        value = uuid.uuid4().hex
        conn.execute("INSERT INTO schema_meta (key, value) VALUES ('world_id', ?)", (value,))
        return value
    if not row or not _valid(row[0]) or (expected is not None and row[0] != expected):
        raise _mismatch()
    return row[0]


def publish(db: Path, value):
    """Publish only a committed identity. Never replace an existing marker."""
    path = db.with_suffix('.db.world')
    current = read_marker(path)
    if current is not None:
        if current != value:
            raise _mismatch()
        return
    staged = None
    try:
        with tempfile.NamedTemporaryFile(dir=db.parent, prefix='.world-', delete=False) as dst:
            staged = Path(dst.name)
            dst.write(value.encode('ascii'))
            dst.flush()
            os.fsync(dst.fileno())
        try:
            os.link(staged, path)
        except FileExistsError:
            pass  # Another initializer won. It must have read the same committed ID.
    except OSError:
        raise _mismatch() from None
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)
    if read_marker(path) != value:
        raise _mismatch()
