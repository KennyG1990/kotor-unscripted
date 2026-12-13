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


def _roster(area):
    try:
        return admission.checked_roster({'clients': area.get('last_clients')})['clients']
    except ValueError:
        return []


def _unique(row, clients):
    # We never address by numeric ID. An unrelated connection named after
    # this ID cannot shadow an exact name as it could in a travel command.
    character, connection = transit.identity(row)
    return (sum(c['id'] == row['id'] for c in clients) == 1
            and sum(admission.folded(c.get('name')) == admission.folded(connection) for c in clients) == 1
            and sum(admission.folded(admission.character(c)) == admission.folded(character) for c in clients) == 1
            and any(transit.same_session(row, c) for c in clients))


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
            or not _unique(row, area['last_clients'])):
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
        return _unique(row, live['clients'])
    except (AttributeError, OSError, RuntimeError, ValueError, TypeError):
        return False


def source_group(area, message, channel):
    row = _sender(_roster(area), message)
    member = _member(area, row)
    if not member or not _current(area, row):
        return 0
    return _group(area['daemon'], member[0], channel)


def deliver(area, channel, group, colour, label, text):
    for row in _roster(area):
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
