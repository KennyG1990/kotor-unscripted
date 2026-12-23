"""Read and compare the guild registry, including invite order, as a unit."""
import hashlib
import json


class Unavailable(ValueError):
    """The saved guild registry cannot safely be replaced."""


def _unique(pairs):
    row = dict(pairs)
    if len(row) != len(pairs):
        raise Unavailable('Duplicate guild field.')
    return row


def _text(value):
    return isinstance(value, str) and value and value == value.strip()


def revision(guilds, invites):
    if not isinstance(guilds, dict) or not isinstance(invites, dict):
        raise Unavailable('Invalid guild registry.')
    assigned = set()
    for tag, row in guilds.items():
        if (not _text(tag) or tag.upper() != tag or not isinstance(row, dict)
                or row.get('tag') != tag or not _text(row.get('leader'))
                or not _text(row.get('name', tag))):
            raise Unavailable('Invalid guild record.')
        members = row.get('members')
        if not isinstance(members, list) or not members or not all(_text(m) for m in members):
            raise Unavailable('Invalid guild membership.')
        for member in members:
            key = member.lower()
            if key in assigned:
                raise Unavailable('Ambiguous guild membership.')
            assigned.add(key)
    for name, tag in invites.items():
        if not _text(name) or name != name.lower() or not _text(tag) or tag not in guilds:
            raise Unavailable('Invalid guild invitation.')
    try:
        # The oldest invitation expires first at the configured limit.
        payload = json.dumps([guilds, list(invites.items())], sort_keys=True, allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        raise Unavailable('Unreadable guild data.') from None
    return hashlib.sha256(payload.encode('ascii')).digest()


def read(conn):
    guilds, invites = {}, {}
    rows = conn.execute("""
        SELECT 0 AS kind, tag, state_json, rowid AS seq FROM guilds
        UNION ALL
        SELECT 1, player_lower, guild_tag, rowid FROM guild_invites
        ORDER BY kind, seq
    """)
    for kind, key, value, _ in rows:
        if kind:
            invites[key] = value
        else:
            try:
                guilds[key] = json.loads(value, object_pairs_hook=_unique)
            except (TypeError, ValueError, RecursionError):
                raise Unavailable('Unreadable guild record.') from None
    return guilds, invites, revision(guilds, invites)


def check_write(conn, guilds, invites, expected):
    old, pending, actual = read(conn)
    if actual != expected and not (expected is None and not old and not pending):
        raise Unavailable('Guilds changed. Reload before saving.')
    return revision(guilds, invites)
