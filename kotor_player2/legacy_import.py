"""First import checks. Existing worlds read SQLite directly."""
import json
import stat


class ImportRefused(ValueError):
    """A fixed operator message. Never include source data."""


def _unique(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ImportRefused('Duplicate legacy data. Check the source before retrying.')
        result[name] = value
    return result


DAMAGED = object()


def read_document(path):
    """Only a genuinely absent path means a new domain."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    except OSError:
        raise ImportRefused(f'Legacy {path.name} unavailable. Check storage and retry.') from None
    if not stat.S_ISREG(info.st_mode):
        raise ImportRefused(f'Expected a regular legacy file for {path.name}.')
    try:
        raw = path.read_bytes()
    except OSError:
        raise ImportRefused(f'Legacy {path.name} unavailable. Check storage and retry.') from None
    try:
        data = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=_unique)
    except (UnicodeError, json.JSONDecodeError):
        return DAMAGED
    return data if isinstance(data, dict) else DAMAGED


def _positive(value):
    return type(value) is int and value > 0


def _mapping(value):
    return isinstance(value, dict)


def _sequence(value):
    return isinstance(value, list)


CRAFTING = {
    'version': _positive, 'server_seed': lambda v: type(v) is int,
    'next_sub_id': _positive, 'next_craft_id': _positive, 'next_order_id': _positive,
    'next_harvester_id': _positive, 'crafted_ledger': _mapping, 'work_orders': _sequence,
    'pending_deliveries': _mapping, 'pending_payouts': _mapping,
    'harvesters': _sequence, 'harvester_vault': _mapping,
}
VENDORS = {
    'version': _positive, 'next_listing_id': _positive, 'next_vendor_id': _positive,
    'shelves': _mapping, 'player_vendors': _mapping, 'npc_quota': _mapping, 'payout_history': _sequence,
}


def _check_sequence(data, counter, prefix, identifiers):
    next_id = data.get(counter, 1)
    for identifier in identifiers:
        if not isinstance(identifier, str) or not identifier:
            raise ImportRefused('Missing legacy record identifier.')
        suffix = identifier.removeprefix(prefix)
        if suffix != identifier and suffix.isascii() and suffix.isdecimal() and int(suffix) >= next_id:
            raise ImportRefused(f'Legacy {counter} could reuse a saved record. Check the source before retrying.')


def _ids(rows, field):
    if not isinstance(rows, list):
        raise ImportRefused('Incomplete legacy record list.')
    for row in rows:
        if not isinstance(row, dict):
            raise ImportRefused('Incomplete legacy record.')
        yield row.get(field)


def _check_allocations(data, row_key):
    if row_key == 'listings':
        _check_sequence(data, 'next_listing_id', 'L', data.get('listings', {}))
        _check_sequence(data, 'next_vendor_id', 'v', data.get('player_vendors', {}))
    else:
        _check_sequence(data, 'next_craft_id', 'cr', data.get('crafted_ledger', {}))
        _check_sequence(data, 'next_order_id', 'wo', _ids(data.get('work_orders', []), 'order_id'))
        _check_sequence(data, 'next_harvester_id', 'hv', _ids(data.get('harvesters', []), 'harvester_id'))
        for player in data.get('players', {}).values():
            _check_sequence(data, 'next_sub_id', 'sc', _ids(player.get('subcomponents', []), 'sub_id'))


def read_ledger(directory, filename, row_key, schema, *, occupied):
    data = read_document(directory / filename)
    if data is None:
        return None
    if occupied:
        raise ImportRefused(f'Legacy {filename} alongside existing records. Preserve both for review.')
    if data is DAMAGED or not isinstance(data.get(row_key, {}), dict):
        raise ImportRefused(f'Unreadable legacy {filename}. Restore the complete file and retry.')
    for key, value in data.items():
        if key != row_key and (key not in schema or not schema[key](value)):
            raise ImportRefused(f'Unsupported legacy metadata in {filename}. Check before importing.')
    seen = set()
    for name, record in data.get(row_key, {}).items():
        # The crafting writer lowercases keys. Listing IDs remain case sensitive.
        stored = name.lower() if row_key == 'players' else name
        if not name or name.strip() != name or stored in seen or not isinstance(record, dict):
            raise ImportRefused(f'Incomplete or ambiguous legacy rows in {filename}.')
        seen.add(stored)
    _check_allocations(data, row_key)
    return data
