"""Resolve a group message by character, then address each live connection by name."""
import sqlite3
from typing import NamedTuple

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


class Group(NamedTuple):
    number: int
    exact: bool


def _positive(value):
    return type(value) is int and 0 < value <= 0x7fffffff


def _group(daemon, name, channel, exact):
    try:
        if channel == 'party':
            pid = party_relay.party_id(daemon, name)
            # In a raid the engine uses the Ops number for Team messages.
            if exact:
                return daemon.ops_mgr.effective_cpp_party_id(daemon, name, pid)
            return pid
        info = daemon.ops_mgr.ops_of(name)
        gid = info.get('id') if info else None
        return gid if type(gid) is int and gid > 0 else 0
    except (AttributeError, KeyError, OSError, sqlite3.Error, ValueError, TypeError, RuntimeError):
        return 0


def _current(area, row, exact):
    try:
        live = admission.checked_roster(area['host'].state('netstatus'))
        if exact:
            gen = live.get('generation')
            if not _positive(gen) or not _positive(row.get('generation')) or row['generation'] != gen:
                return False
            if not any(c['id'] == row['id'] and _positive(c.get('generation')) and c['generation'] == gen
                       for c in live['clients']):
                return False
        return _unique(row, live['clients'])
    except (AttributeError, OSError, RuntimeError, ValueError, TypeError):
        return False


def capability(packet):
    # Old hosts omit this flag. An invalid value cannot establish either path.
    value = packet.get('partyChatIds', False)
    return value if type(value) is bool else None


def _exact(area):
    return getattr(area['daemon'], '_party_chat_ids', False)


def source_group(area, message, channel):
    row = _sender(_roster(area), message)
    member = _member(area, row)
    exact = _exact(area)
    if exact is None or not member or not _current(area, row, exact):
        return None
    pid = _group(area['daemon'], member[0], channel, exact)
    if not _positive(pid):
        return None
    fields = ('senderGuest', 'senderGeneration', 'senderParty')
    if exact:
        if (channel != 'party' or 'sender' not in message
                or not all(_positive(message.get(key)) for key in fields)
                or message['senderGuest'] != row['guest']['id']
                or message['senderGeneration'] != row['generation']
                or message['senderParty'] != pid):
            return None
    elif any(key in message for key in fields):
        return None
    return Group(pid, exact)


def deliver(area, channel, group, colour, label, text):
    if group.exact != _exact(area):
        return
    for row in _roster(area):
        member = _member(area, row)
        if not member:
            continue
        name, target = member
        pid = _group(area['daemon'], name, channel, group.exact)
        if not _positive(pid) or pid != group.number or not _current(area, row, group.exact):
            continue
        if group.exact:
            command = (f"coopsandbox chat_party_to {row['id']} {row['guest']['id']} "
                       f"{row['generation']} {pid} {colour} {label} {text}")
        else:
            # Legacy hosts join whitespace tokens and resolve names before IDs.
            if target.isdecimal() or not target.isprintable() or target != ' '.join(target.split()):
                continue
            command = f'coopsandbox chat_inject party {colour} {label} {text} {target}'
        try:
            area['host'].cmd(command)
        except (OSError, RuntimeError, ValueError):
            # Never turn a lost reply or a refusal into a second delivery.
            continue
