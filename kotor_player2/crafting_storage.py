"""Consistent snapshots for full crafting saves. Targeted deliveries use a single row."""
import hashlib
import json

from .legacy_import import CRAFTING


class CraftingConflict(ValueError):
    """Do not write or retry a reward from an incomplete or old snapshot."""


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise CraftingConflict('Duplicate crafting field. Check saved data.')
    return result


def _decode(payload):
    try:
        return json.loads(payload, object_pairs_hook=_unique)
    except (ValueError, TypeError, RecursionError):
        raise CraftingConflict('Unreadable crafting data. Check saved records.') from None


def validate(state):
    players = state.get('players') if isinstance(state, dict) else None
    if not isinstance(players, dict):
        raise CraftingConflict('Missing crafting lockers.')
    for name, record in players.items():
        if (not isinstance(name, str) or not name or name != name.strip().lower()
                or not isinstance(record, dict)):
            raise CraftingConflict('Invalid crafting locker.')
    for key, value in state.items():
        if key != 'players' and (key not in CRAFTING or not CRAFTING[key](value)):
            raise CraftingConflict('Invalid crafting metadata.')


def revision(state):
    # Canonical ordering ignores insertion order, but preserves numeric types.
    try:
        payload = json.dumps(state, sort_keys=True, allow_nan=False, ensure_ascii=True)
    except (TypeError, ValueError, RecursionError):
        raise CraftingConflict('Unreadable crafting data. Check saved records.') from None
    return hashlib.sha256(payload.encode('ascii')).digest()


def read(conn):
    # A single SELECT sees both tables at the same SQLite revision. No writer
    # lock or schema change is needed for an idle manager to refresh.
    rows = conn.execute("""
        SELECT 0 AS kind, player_lower AS name, state_json FROM crafting_players
        UNION ALL
        SELECT 1, key, value_json FROM crafting_meta
    """)
    state = {'players': {}}
    found = False
    for kind, key, payload in rows:
        if kind and key == 'players':
            raise CraftingConflict('Conflicting crafting metadata.')
        found = True
        target = state if kind else state['players']
        target[key] = _decode(payload)
    validate(state)
    snapshot = state if found else None
    return snapshot, revision(snapshot)


def check_write(conn, state, expected):
    validate(state)
    prior, actual = read(conn)
    if expected != actual and not (expected is None and prior is None):
        raise CraftingConflict('Crafting records changed. Reload before saving.')
    if prior and (not prior.keys() <= state.keys() or not prior['players'].keys() <= state['players'].keys()):
        raise CraftingConflict('Incomplete crafting locker replacement.')
    return revision(state)
