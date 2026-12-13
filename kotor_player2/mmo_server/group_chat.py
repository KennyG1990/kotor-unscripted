"""Resolve a group message by character, then address each live connection by name."""
import sqlite3

from . import admission, party_relay, transit


def _sender(clients, message):
    if 'sender' in message:
        cid = message['sender']
        if type(cid) is not int or cid <= 0:
            return None
        matches = [row for row in clients if row.get('id') == cid]
    else:
        # Older events did not include an ID. Never guess from a decorated
        # display name, default label, or a potentially truncated wire name.
        label = message.get('name')
        # A 32-byte wire name may have lost a four-byte character.
        if (not isinstance(label, str) or label.startswith('[') or label == 'Player'
                or ':' in label or len(label.encode('utf-8')) >= 29):
            return None
        matches = [row for row in clients if row.get('name') == label]
    return matches[0] if len(matches) == 1 else None


def _member(area, row):
    if not row:
        return None
    name, connection = transit.identity(row)
    cid = row.get('id')
    guest = (row.get('guest') or {}).get('id')
    daemon = area['daemon']
    if (type(cid) is not int or cid <= 0 or type(guest) is not int or guest <= 0
            or not row.get('name') or not name or admission.held(daemon, name)
            or cid in getattr(daemon, '_held_senders', ())
            or name in getattr(daemon, '_weekly_refresh_required', ())
            or not transit.matches_roster(row, area['last_clients'])):
        return None
    return name, connection


def _group(daemon, name, channel):
    if channel == 'party':
        return party_relay.party_id(daemon, name)
    try:
        info = daemon.ops_mgr.ops_of(name)
        gid = info.get('id') if info else None
        return gid if type(gid) is int and gid > 0 else 0
    except (AttributeError, KeyError, OSError, sqlite3.Error, ValueError, TypeError, RuntimeError):
        return 0


def _current(area, row):
    try:
        live = admission.checked_roster(area['host'].state('netstatus'))
        return transit.matches_roster(row, live['clients'])
    except (AttributeError, OSError, RuntimeError, ValueError, TypeError):
        return False


def source_group(area, message, channel):
    row = _sender(area.get('last_clients') or (), message)
    member = _member(area, row)
    if not member or not _current(area, row):
        return 0
    return _group(area['daemon'], member[0], channel)


def deliver(area, channel, group, colour, label, text):
    for row in area.get('last_clients') or ():
        member = _member(area, row)
        if not member:
            continue
        name, target = member
        # The host joins whitespace-separated tokens and accepts numeric
        # client IDs as a fallback. Require a lossless, unambiguous name.
        if (target.isdecimal() or not target.isprintable() or target != ' '.join(target.split())
                or _group(area['daemon'], name, channel) != group or not _current(area, row)):
            continue
        try:
            area['host'].cmd(f'coopsandbox chat_inject party {colour} {label} {text} {target}')
        except (OSError, RuntimeError, ValueError):
            continue
