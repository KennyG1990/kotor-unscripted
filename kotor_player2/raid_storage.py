"""One snapshot for raid membership, invitations and the next group number."""
import hashlib
import json


class Unavailable(ValueError):
    """The stored or proposed raid roster cannot be confirmed."""


def _unique(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise Unavailable('Duplicate raid field.')
    return fields


def _text(value):
    return isinstance(value, str) and value and value == value.strip()


def _number(value):
    return type(value) is int and 0 < value < 2**63


def revision(groups, invites, counter, *, roster=True):
    if not isinstance(groups, dict) or not isinstance(invites, dict) or not _number(counter):
        raise Unavailable('Invalid raid registry.')
    assigned = set()
    for oid, group in groups.items():
        if (not _number(oid) or oid >= counter or not isinstance(group, dict)
                or not _number(group.get('id')) or group['id'] != oid):
            raise Unavailable('Invalid raid identifier.')
        # Legacy imports may contain just an ID. Keep these available for
        # inspection, but never issue a new party from an incomplete roster.
        if not roster and group.keys() == {'id'}:
            continue
        squads, leader = group.get('squads'), group.get('leader')
        if not _text(leader) or not isinstance(squads, list) or not 1 <= len(squads) <= 3:
            raise Unavailable('Incomplete raid group.')
        members = set()
        for squad in squads:
            if not isinstance(squad, list) or not 1 <= len(squad) <= 4:
                raise Unavailable('Invalid raid squad.')
            for name in squad:
                if not _text(name) or name.lower() in assigned:
                    raise Unavailable('Ambiguous raid member.')
                members.add(name.lower())
                assigned.add(name.lower())
        if leader.lower() not in members:
            raise Unavailable('Missing raid leader.')
    for name, oid in invites.items():
        if not _text(name) or name != name.lower() or not _number(oid) or oid not in groups:
            raise Unavailable('Invalid raid invitation.')
    try:
        payload = json.dumps([groups, invites, counter], sort_keys=True, allow_nan=False)
    except (ValueError, TypeError, RecursionError):
        raise Unavailable('Invalid raid data.') from None
    return hashlib.sha256(payload.encode('ascii')).digest()


def read(conn, *, roster=True):
    groups, invites, counter = {}, {}, None
    rows = conn.execute("""
        SELECT 0, ops_id, state_json FROM ops_groups
        UNION ALL SELECT 1, player_lower, ops_id FROM ops_invites
        UNION ALL SELECT 2, key, value_json FROM ops_meta WHERE key='next_ops_id'
    """)
    for kind, key, raw in rows:
        try:
            if kind == 0:
                groups[key] = json.loads(raw, object_pairs_hook=_unique)
            elif kind == 1:
                invites[key] = raw
            else:
                counter = json.loads(raw)
                if not _number(counter):
                    raise Unavailable('Invalid counter.')
        except (ValueError, TypeError, RecursionError):
            raise Unavailable('Unreadable raid registry.') from None
    if counter is None and not groups and not invites:
        counter = 1
    return groups, invites, counter, revision(groups, invites, counter, roster=roster)


def check_write(conn, groups, invites, counter, expected):
    old, pending, previous, actual = read(conn)
    bootstrap = expected is None and not old and not pending and previous == 1
    if not bootstrap and actual != expected:
        raise Unavailable('Raids changed. Reload before saving.')
    digest = revision(groups, invites, counter)
    if counter < previous or any(oid < previous and oid not in old for oid in groups):
        raise Unavailable('Raid number reused.')
    return digest
