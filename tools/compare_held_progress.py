"""Compare private, paused character progress with an offline world. No replay."""
import argparse
from contextlib import closing, contextmanager, nullcontext
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import bank_review, market_review
from kotor_player2 import server_guard, world_identity
from kotor_player2.cluster_store import profile_version
from kotor_player2.mmo_server import admission, weekly_progress
from kotor_player2.mmo_server.held_recovery import _progress


class Unavailable(ValueError):
    pass


def _stamp(path, *, directory=False):
    info = path.lstat()
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise Unavailable()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _exists(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def _snapshot(root, world):
    for sidecar in ('cluster.db-wal', 'cluster.db-shm', 'cluster.db-journal', 'launcher-session', 'rcon.json'):
        if _exists(root / sidecar):
            raise Unavailable()
    marker = root / 'cluster.db.world'
    if world_identity.read_marker(marker) != world:
        raise Unavailable()
    files = {marker: _stamp(marker), root / 'cluster.db': _stamp(root / 'cluster.db')}
    folder = root / ('held-progress-' + world)
    if any(p.name.casefold().startswith('held-progress-') and p.name != folder.name for p in root.iterdir()):
        raise Unavailable()
    if _exists(folder):
        files[folder] = _stamp(folder, directory=True)
        for record in folder.iterdir():
            if not re.fullmatch('[0-9a-f]{32}[.]json', record.name):
                raise Unavailable()
            files[record] = _stamp(record)
    return files


def _object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise Unavailable()
    return obj


def _number(value):
    number = float(value)
    if not math.isfinite(number):
        raise Unavailable()
    return number


def _value(raw):
    return json.loads(raw, object_pairs_hook=_object, parse_constant=_number, parse_float=_number)


def _decode(raw):
    data = _value(raw)
    if not isinstance(data, dict):
        raise Unavailable()
    return data


def _record(path, world):
    return _decode_record(path.read_text(encoding='utf-8'), world)


def _decode_record(raw, world):
    row = _decode(raw)
    if (set(row) != {'format', 'world', 'area', 'captured_ns', 'base_revision', 'profile'}
            or type(row['format']) is not int or row['format'] != 1 or row['world'] != world
            or not isinstance(row['area'], str) or not row['area'].strip()
            or type(row['captured_ns']) is not int or row['captured_ns'] <= 0
            or not isinstance(row['profile'], dict)):
        raise Unavailable()
    base = row['base_revision']
    if base is not None and (not isinstance(base, str) or not re.fullmatch('[0-9a-f]{64}', base)):
        raise Unavailable()
    name = row['profile'].get('name')
    if not isinstance(name, str) or not name.isprintable() or not name.strip() or name.strip() != name:
        raise Unavailable()
    if _progress(row['profile']) != row['profile']:
        raise Unavailable()
    return row


def _stats(profile):
    for key in ('last_level', 'bank_credits'):
        if key in profile and type(profile[key]) is not int:
            raise Unavailable()
    return {key: profile.get(key) for key in ('last_level', 'bank_credits')}


def _difference(db, row):
    name = row['profile']['name']
    found = db.execute('SELECT profile_json FROM players WHERE name=?', (name,)).fetchall()
    if len(found) > 1:
        raise Unavailable()
    held = row['profile']
    base = row['base_revision']
    if found:
        raw = found[0][0]
        if not isinstance(raw, str):
            raise Unavailable()
        current = _progress(_decode(raw))
        if current.setdefault('name', name) != name:
            raise Unavailable()
        revision = 'same' if profile_version(raw).hex() == base else 'changed'
    else:
        current = {}
        revision = 'missing' if base is not None else 'never observed'
    if base is None:
        revision = 'never observed'
    changed = []
    for key in current.keys() | held.keys():
        if (key not in current or key not in held
                or json.dumps(current[key], sort_keys=True) != json.dumps(held[key], sort_keys=True)):
            changed.append(key)
    result = dict(base_revision=revision, current=_stats(current), paused=_stats(held),
                  changed_fields=len(changed))
    if 'weekly_status' in row:
        result['current_exists'] = bool(found)
        for label, profile in [('paused', held), ('current', current)]:
            xp = profile.get('xp_granted')
            result[label]['xp_granted'] = xp if type(xp) is int and xp >= 0 else None
    return result


def _check_names(db, records):
    if db.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchall() != [('1',)]:
        raise Unavailable()
    wanted = {}
    for _, row in records:
        name = row['profile']['name']
        if wanted.setdefault(admission.folded(name), name) != name:
            raise Unavailable()
    # SQLite uses exact spelling but gameplay compares folded names.
    db.execute('SELECT profile_json FROM players LIMIT 0')
    for name, in db.execute('SELECT name FROM players'):
        if not isinstance(name, str) or wanted.get(admission.folded(name), name) != name:
            raise Unavailable()


@contextmanager
def _existing_guard(lock):
    # reserve() can create the file. Inspection must only open an existing
    # lock. On Windows the server's exclusive handle prevents even a reader.
    try:
        stream = lock.open('rb')
    except OSError:
        raise server_guard.Unavailable() from None
    with stream:
        try:
            if os.name != 'nt':
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if not os.path.samestat(os.fstat(stream.fileno()), lock.lstat()):
                raise server_guard.Unavailable()
        except OSError:
            raise server_guard.Unavailable() from None
        yield


def compare(root, *, names=False, install=None, bank=False, market=False):
    """The operator must stop all hosts first, including standalone hosts."""
    if bank and market:
        raise Unavailable()
    root = Path(root).absolute()
    _stamp(root, directory=True)
    explicit = install is not None
    if not explicit and root == root.parent.parent / 'local' / 'sandbox-server':
        install = root.parent.parent
    guard = nullcontext()
    if install is not None:
        lock = Path(install) / 'local' / 'dedicated-server.lock'
        if explicit or _exists(lock):
            _stamp(lock)
            guard = _existing_guard(lock)
    with guard:
        world = world_identity.read_marker(root / 'cluster.db.world')
        if not world:
            raise Unavailable()
        before = _snapshot(root, world)
        records = [(p, _record(p, world)) for p in before if p.suffix == '.json']
        uri = (root / 'cluster.db').as_uri() + '?mode=ro&immutable=1'
        result, aliases = [], {}
        with closing(sqlite3.connect(uri, uri=True)) as db:
            world_identity.verify(db, world)
            if not market:
                records.extend((Path('weekly-' + uid), row)
                               for uid, row in weekly_progress.snapshots(db, world, _decode_record))
            _check_names(db, records)
            records.sort(key=lambda pair: (pair[1]['captured_ns'], pair[0].name))
            if market:
                result = market_review.summarize(db, _value, names=names)
            elif bank:
                result = bank_review.summarize(db, records, _decode, names=names)
            else:
                for path, row in records:
                    name = row['profile']['name']
                    alias = aliases.setdefault(name, len(aliases) + 1)
                    entry = dict(character=name if names else f'Character {alias}', record=path.stem,
                                 captured_ns=row['captured_ns'], **_difference(db, row))
                    if 'weekly_status' in row:
                        entry.update(source='weekly', reservation=row['weekly_status'],
                                     note='Earlier snapshot only. Delivery and missing progress are unconfirmed.')
                    result.append(entry)
        if before != _snapshot(root, world):
            raise Unavailable()
        return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('world', type=Path, help='State folder of a fully stopped server')
    parser.add_argument('--install', type=Path, help='Launcher root for a redirected world')
    parser.add_argument('--names', action='store_true', help='Show private character names locally')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--market', action='store_true', help='Review current market holds and queued returns')
    mode.add_argument('--bank', action='store_true', help='Review bank requests in current and paused saves')
    args = parser.parse_args(argv)
    try:
        records = compare(args.world, names=args.names, install=args.install, bank=args.bank, market=args.market)
    except (OSError, sqlite3.Error, ValueError, RecursionError, OverflowError):
        print('Comparison unavailable. Stop all hosts and check the world, journal and recovery files.',
              file=sys.stderr)
        return 1
    data = records if args.bank or args.market else dict(records=records, note='Read only. No record has been applied.')
    print(json.dumps(data, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
