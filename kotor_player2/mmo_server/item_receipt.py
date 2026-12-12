"""Single-item loot acknowledgements from the dedicated host."""
import re

from . import transit


def recipient(host, target, expected, *, session=None):
    # The engine matches a name before it tries a numeric client ID.
    clients = host.state('netstatus')['clients']
    matches = []
    for client in clients:
        character = (client.get('guest') or {}).get('name') or client.get('name')
        connection = client.get('name', character)
        same_id = str(client.get('id')) == target
        if same_id or (connection and connection.casefold() == target.casefold()):
            matches.append((same_id, connection, character, client))
    if len(matches) != 1:
        return None
    same_id, connection, character, client = matches[0]
    if session is not None:
        if not transit.same_session(session, client) or session.get('name') != client.get('name'):
            return None
    if target.isdecimal() and not same_id:
        return None
    if expected is not None and character != expected:
        return None
    # Native grant echoes the connection name, which may differ from the character.
    return connection, client.get('guest') or {}


def _recipient(host, target, expected):
    match = recipient(host, target, expected)
    return match[0] if match else None


def deliver(daemon, target, template, expected=None):
    """Send once. Return a fixed diagnostic or None for confirmed delivery."""
    target = str(target)
    if not target or any(c.isspace() for c in target) or '\x00' in target:
        return 'Invalid loot target'
    if not isinstance(template, str) or not re.fullmatch(r'[a-zA-Z0-9_]{1,16}', template):
        return 'Invalid loot template'
    try:
        name = _recipient(daemon.host, target, expected)
    except Exception:
        return 'Could not check loot recipient'
    if not name:
        return 'Loot recipient missing or ambiguous'
    try:
        result = daemon._sandbox_op('grant', target, 0, 0, template, require_receipt=True)
    except Exception:
        return 'Item delivery unconfirmed'
    if not isinstance(result, dict) or result.get('ok') is not True or result.get('guest') != name:
        return 'Item recipient unconfirmed'
    if result.get('items') != [template.lower()] or result.get('skipped') != []:
        return 'Requested item missing from receipt'
    return None


def notify(daemon, entry, expected, message):
    """Best effort, direct only. General chat can fall back to a broadcast."""
    cid = entry.get('id') if isinstance(entry, dict) else None
    if cid is None or not expected:
        return False
    try:
        target = str(int(cid))
        match = recipient(daemon.host, target, expected, session=entry)
        if not match or not match[0]:
            return False
        name = match[0]
        text = ' '.join(message.split())[:180]
        reply = daemon._sandbox_op('say_to', target, text, require_receipt=True)
        return reply.get('ok') is True and reply.get('guest') == name
    except Exception:
        # The grant outcome is already recorded. Never replay a grant or a notice.
        return False
