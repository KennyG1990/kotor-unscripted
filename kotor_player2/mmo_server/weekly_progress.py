"""Private pre-claim copies for characters without a first committed profile."""
import json
import re
import uuid

from . import held_recovery


def _stored(db, record_id):
    return db.execute(
        'SELECT player_key, week, slots, record FROM weekly_first_progress WHERE id=?',
        (record_id,),
    ).fetchone()


def preserve(db, daemon, name, week, slots, live):
    store = daemon.cluster_store
    record = held_recovery._payload(daemon.zone.zone_id, store._world_id, name, None, live).decode('utf-8')
    entry = (name.strip().casefold(), week, json.dumps(slots), record)
    record_id = uuid.uuid4().hex
    result = db.execute(
        'INSERT INTO weekly_first_progress(id,player_key,week,slots,record) VALUES(?,?,?,?,?)',
        (record_id, *entry),
    )
    if result.rowcount != 1 or _stored(db, record_id) != entry:
        raise RuntimeError('Weekly progress not preserved')
    return record_id, entry


def verify(db, copy, *, retired):
    record_id, entry = copy
    if _stored(db, record_id) != (None if retired else entry):
        raise RuntimeError('Weekly progress publication incomplete')


def retire(db, copy):
    """Only the transaction publishing this exact character may retire its copy."""
    verify(db, copy, retired=False)
    result = db.execute('DELETE FROM weekly_first_progress WHERE id=?', (copy[0],))
    if result.rowcount != 1:
        raise RuntimeError('Weekly progress publication incomplete')


def snapshots(db, world, decode_record):
    """Read only inside the stopped-world guard. Earlier databases have no copies."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='weekly_first_progress'").fetchone():
        return
    for record_id, key, week, raw_slots, raw in db.execute(
            'SELECT id, player_key, week, slots, record FROM weekly_first_progress'):
        if (not isinstance(record_id, str) or not re.fullmatch('[0-9a-f]{32}', record_id)
                or not isinstance(raw_slots, str) or not isinstance(raw, str)):
            raise ValueError('Invalid weekly copy')
        row = decode_record(raw, world)
        slots = json.loads(raw_slots)
        if (row['base_revision'] is not None or row['profile']['name'].casefold() != key
                or not isinstance(slots, list) or not slots or not all(isinstance(s, str) and s for s in slots)
                or len(set(slots)) != len(slots)):
            raise ValueError('Invalid weekly reservation')
        history = dict(db.execute('SELECT slot, confirmed FROM weekly_claims WHERE player_key=? AND week=?',
                                  (key, week)))
        row['weekly_status'] = 'pending' if all(history.get(s) == 0 for s in slots) else 'unmatched'
        yield record_id, row
