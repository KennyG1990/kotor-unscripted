"""Decode shared world records before the first SQLite transaction commits."""
from decimal import Decimal, InvalidOperation

from .legacy_import import DAMAGED, ImportRefused, read_document


def _require(ok, domain):
    if not ok:
        raise ImportRefused(f'Incomplete or ambiguous legacy {domain}. Check the source before retrying.')


def _keys(data, domain, normalize):
    _require(isinstance(data, dict), domain)
    seen = set()
    for name in data:
        key = normalize(name)
        _require(name and name == name.strip() and key not in seen, domain)
        seen.add(key)


def _rows(data, domain, *, normalize):
    _keys(data, domain, normalize)
    _require(all(isinstance(row, dict) for row in data.values()), domain)


def conquest(directory):
    data = read_document(directory / 'conquest.json')
    if not isinstance(data, dict) or not isinstance(data.get('territories'), dict):
        backup = read_document(directory / 'conquest.json.bak')
        if data is None and backup is None:
            return None
        data = backup
    _require(isinstance(data, dict), 'conquest')
    _rows(data.get('territories'), 'territories', normalize=str.lower)
    fields = {'version', 'galaxy_mode', 'save_seq', 'territories', 'cooldowns', 'rally_cooldowns', 'history'}
    _require(data.keys() <= fields, 'conquest metadata')
    seq = data.get('save_seq', 0)
    _require(type(seq) is int and seq >= 0, 'conquest save sequence')
    for key in ('cooldowns', 'rally_cooldowns'):
        _keys(data.get(key, {}), 'conquest cooldowns', str.lower)
    history = data.get('history', [])
    _require(isinstance(history, list) and all(isinstance(row, dict) for row in history), 'conquest history')
    return data


def guilds(directory):
    records = read_document(directory / 'guilds.json')
    pending = read_document(directory / 'guild_invites.json')
    if records is None and pending is None:
        return None
    if records is None:
        records = {}
    _rows(records, 'guilds', normalize=str.upper)
    canonical = {}
    for tag, row in records.items():
        key = tag.upper()
        stored = row.get('tag', key)
        _require(isinstance(stored, str) and stored.upper() == key, 'guild tag')
        canonical[key] = dict(row, tag=key)
    _require(pending is not DAMAGED, 'guild invites')
    invites = {}
    for name, tag in (pending or {}).items():
        key = name.lower()
        _require(key and name == name.strip() and key not in invites
                 and isinstance(tag, str) and tag.upper() in canonical, 'guild invites')
        invites[key] = tag.upper()
    return canonical, invites


def _ops_id(value):
    # Text IDs can exceed the exact integer range of a double. Preserve
    # integral decimal notation while staying within SQLite INTEGER bounds.
    if type(value) not in (int, float, str):
        return None
    try:
        number = Decimal(value)
    except InvalidOperation:
        return None
    if number.is_finite() and 0 < number < 2**63 and number == number.to_integral_value():
        return int(number)
    return None


def operations(directory):
    data = read_document(directory / 'ops_groups.json')
    if data is None:
        return None
    _require(isinstance(data, dict) and data.keys() <= {'groups', 'invites', 'next_ops_id'}, 'operations')
    raw = data.get('groups', {})
    _require(isinstance(raw, dict), 'operation groups')
    groups = {}
    for key, row in raw.items():
        group = _ops_id(key)
        _require(group is not None and group < 2**63 - 1 and group not in groups
                 and isinstance(row, dict) and _ops_id(row.get('id', group)) == group, 'operation group')
        groups[group] = dict(row, id=group)
    # Existing saves tolerate invalid individual invitation values and a
    # missing or stale counter. Keep valid invitations and advance past all IDs.
    pending = data.get('invites', {})
    _require(isinstance(pending, dict), 'operation invites')
    invites = {}
    seen = set()
    for name, value in pending.items():
        key = name.strip().lower()
        group = _ops_id(value)
        if key and group is not None:
            _require(key not in seen, 'operation invites')
            seen.add(key)
            # A stale invite must never refer to the next newly created group.
            if group in groups:
                invites[key] = group
    next_id = max(max(groups, default=0) + 1, _ops_id(data.get('next_ops_id')) or 1)
    return groups, invites, next_id
