"""Read and compare territory control and its metadata as one snapshot."""
import hashlib
import json
import math


class Unavailable(ValueError):
    """Saved territory control cannot safely be replaced."""


_META_KEYS = frozenset((
    'version',
    'galaxy_mode',
    'save_seq',
    'cooldowns',
    'rally_cooldowns',
    'history',
))
_TEXT_FIELDS = (
    'owner',
    'challenger',
    'label',
    'planet',
    'kind',
    'game_id',
    'rally_faction',
    'rally_issued_by',
)
_NUM_FIELDS = (
    'progress',
    'upkeep_strain',
    'locked_until',
    'captured_at',
    'last_activity_at',
    'last_upkeep_at',
    'rally_until',
)


def _unique(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise Unavailable('Duplicate territory field.')
    return fields


def _reject_constant(token):
    raise Unavailable(f'Invalid territory constant: {token}.')


def _decode(raw):
    try:
        return json.loads(raw, object_pairs_hook=_unique, parse_constant=_reject_constant)
    except (TypeError, ValueError, RecursionError):
        raise Unavailable('Unreadable territory record.') from None


def _text(value):
    return isinstance(value, str) and bool(value) and value == value.strip()


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def _validate_territory(zid, row):
    if not _text(zid) or not isinstance(row, dict):
        raise Unavailable('Invalid territory record.')
    if 'zone_id' in row and (not isinstance(row['zone_id'], str) or row['zone_id'] != zid):
        raise Unavailable('Mismatched territory identifier.')
    for field in _TEXT_FIELDS:
        if field in row and not isinstance(row[field], str):
            raise Unavailable('Invalid territory text field.')
    for field in _NUM_FIELDS:
        if field in row and not _finite(row[field]):
            raise Unavailable('Invalid territory metric.')
    if 'capture_count' in row:
        count = row['capture_count']
        if type(count) is not int or count < 0:
            raise Unavailable('Invalid territory capture count.')
    if 'challenger_pressure' in row:
        pressure = row['challenger_pressure']
        if not isinstance(pressure, dict):
            raise Unavailable('Invalid territory pressure map.')
        for faction, value in pressure.items():
            if not _text(faction) or not _finite(value):
                raise Unavailable('Invalid territory pressure entry.')


def _validate_cooldowns(raw):
    if not isinstance(raw, dict):
        raise Unavailable('Invalid territory cooldowns.')
    for key, expiry in raw.items():
        if not _text(key) or not _finite(expiry):
            raise Unavailable('Invalid territory cooldown entry.')


def revision(state):
    """Validate a complete territory snapshot and return its canonical SHA-256 digest."""
    if not isinstance(state, dict):
        raise Unavailable('Invalid territory snapshot.')
    territories = state.get('territories')
    if not isinstance(territories, dict):
        raise Unavailable('Missing territory registry.')
    for zid, row in territories.items():
        _validate_territory(zid, row)
    save_seq = state.get('save_seq')
    if type(save_seq) is not int or save_seq < 0:
        raise Unavailable('Invalid territory save sequence.')
    if 'version' in state:
        ver = state['version']
        if type(ver) is not int or ver < 1:
            raise Unavailable('Invalid territory version.')
    if 'galaxy_mode' in state and state['galaxy_mode'] not in ('k1', 'k2', 'combined'):
        raise Unavailable('Invalid territory galaxy mode.')
    if 'cooldowns' in state:
        _validate_cooldowns(state['cooldowns'])
    if 'rally_cooldowns' in state:
        _validate_cooldowns(state['rally_cooldowns'])
    if 'history' in state:
        history = state['history']
        if not isinstance(history, list) or not all(isinstance(item, dict) for item in history):
            raise Unavailable('Invalid territory capture history.')
    for key in state:
        if key != 'territories' and key not in _META_KEYS:
            raise Unavailable('Unexpected territory metadata.')
    try:
        payload = json.dumps(state, sort_keys=True, allow_nan=False, ensure_ascii=True)
    except (TypeError, ValueError, RecursionError):
        raise Unavailable('Unserializable territory snapshot.') from None
    return hashlib.sha256(payload.encode('ascii')).digest()


def read(conn):
    """Read both conquest tables in one SQLite snapshot; return `(None, None)` when empty."""
    rows = conn.execute("""
        SELECT 0 AS kind, zone_id, state_json FROM conquest_territories
        UNION ALL
        SELECT 1, key, value_json FROM conquest_meta
        ORDER BY kind, zone_id
    """)
    state = {'territories': {}}
    found = False
    has_seq = False
    for kind, key, raw in rows:
        found = True
        if kind == 0:
            state['territories'][key] = _decode(raw)
        else:
            if key not in _META_KEYS:
                raise Unavailable('Conflicting territory metadata.')
            if key == 'save_seq':
                has_seq = True
            state[key] = _decode(raw)
    if not found:
        return None, None
    if not has_seq:
        raise Unavailable('Missing territory save sequence.')
    return state, revision(state)


def check_write(conn, state, expected):
    """Ensure the serialized world has not changed since `expected` was read."""
    old, actual = read(conn)
    if actual != expected and not (expected is None and old is None):
        raise Unavailable('Territories changed. Reload before saving.')
    digest = revision(state)
    if old is not None and state['save_seq'] <= old['save_seq']:
        raise Unavailable('Stale territory save sequence.')
    return digest
