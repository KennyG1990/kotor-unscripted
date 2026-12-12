"""Bind an engine save mark to immutable, locally synchronized companion state."""
from dataclasses import dataclass
import json
import re
import secrets
import zlib


@dataclass(frozen=True)
class SavePoint:
    branch: int
    last_entry: int
    state: tuple
    body: tuple | None


def pin(record, timeline, name):
    """Reuse a mark while nothing has changed. No copy of a large blob is needed."""
    store = record.store_id()
    branch, last_entry = record.branch, record.last_entry()
    with timeline.lock, timeline.db as db:
        row = db.execute('SELECT id FROM states WHERE branch=? ORDER BY id DESC LIMIT 1', (branch,)).fetchone()
        if not row:
            raise ValueError('No synchronized profile to save')
        body = db.execute('SELECT id FROM bodies WHERE branch=? AND name=? ORDER BY id DESC LIMIT 1',
                          (branch, name)).fetchone() if name else None
        values = branch, row[0], body[0] if body else 0, last_entry
        prior = db.execute('SELECT mark FROM save_points WHERE branch=? AND state_id=? AND body_id=? AND entry_id=?',
                           values).fetchone()
        if prior:
            return prior[0]
        mark = store + '.s' + secrets.token_hex(6)
        db.execute('INSERT INTO save_points VALUES (?, ?, ?, ?, ?)', (mark, *values))
        return mark


def resolve(record, timeline, mark, played):
    # Read and decompress everything before changing the active branch.
    if not mark.startswith(record.store_id() + '.s'):
        raise ValueError('Wrong companion record')
    with timeline.lock:
        row = timeline.db.execute(
            'SELECT p.branch,p.entry_id,s.data,s.played,p.body_id,b.name,b.data '
            'FROM save_points p JOIN states s ON s.id=p.state_id AND s.branch=p.branch '
            'LEFT JOIN bodies b ON b.id=p.body_id AND b.branch=p.branch WHERE p.mark=?', (mark,)).fetchone()
    if not row or not record.known(row[0]) or row[1] > record.last_entry() or row[3] > played:
        raise ValueError('The save needs a companion snapshot that is unavailable')
    if row[4] and row[6] is None:
        raise ValueError('The saved companion character is unavailable')
    state = json.loads(zlib.decompress(row[2])), row[3]
    body = (row[5], zlib.decompress(row[6])) if row[4] else None
    return SavePoint(row[0], row[1], state, body)


def parts(raw):
    """Two tokens fit in 45 of the engine's 48 bytes. Names never enter the mark."""
    if not raw:
        return []
    tokens = raw.split('_')
    if (len(tokens) > 2 or len({t[:8] for t in tokens}) != len(tokens)
            or not all(re.fullmatch(r'[0-9a-f]{8}\.(?:s[0-9a-f]{12}|[0-9]{1,12})', t) for t in tokens)):
        raise ValueError('Unrecognized companion save mark')
    return tokens


def own(raw, store, shared):
    tokens = parts(raw)
    for token in tokens:
        if token.startswith(store + '.'):
            return token
    if not tokens:
        return ''
    return None if shared else tokens[0]


def identity(controller, place, mark):
    return controller.bridge.host, place['loadSerial'], mark


def synchronize(controller, place, *, departing=False):
    record = controller.record
    snap = controller.profile.snapshot()
    raw = place['tag']
    mark = pin(record, controller.timeline, snap['name'] if snap.get('sheet') else None)
    tokens = parts(raw)
    others = [p for p in tokens if not p.startswith(record.store_id() + '.')]
    departed = getattr(controller, 'retired_store', None)
    if departing or departed:
        # Creation can rotate a placeholder record without a departing name.
        others = [p for p in others if p[:8] != departed]
    elif controller.company is None and len(tokens) == 1 and others:
        # A single foreign mark starts a different solo journey.
        others = []
    # Keep a stable order so the two members do not continuously rewrite the mark.
    full = '_'.join(sorted([mark, *others]))
    if len(full) > 48:
        raise ValueError('No free companion save slot')
    if raw != full:
        if not controller.bridge.mark_checkpoint(full, raw, place['loadSerial']):
            raise ValueError('Game changed before saving the companion. Retrying on the next update.')
        place['tag'] = full
        record.tagged(now=True)
    controller.retired_store = None
    controller.active_savepoint = identity(controller, place, mark)
