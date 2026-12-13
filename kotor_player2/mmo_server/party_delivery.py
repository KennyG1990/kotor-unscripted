"""Synchronize a committed strike party or Ops team with one native guest."""
from dataclasses import dataclass
import sqlite3

from . import admission, transit


def discover(daemon, packet):
    # Once a host supports exact addressing a missing poll cannot downgrade it.
    if getattr(daemon, '_party_member_ids', None) is not True:
        value = packet.get('partyMemberIds', False)
        daemon._party_member_ids = value if type(value) is bool else None


def forget(daemon, name):
    daemon._synced_party.pop(name, None)
    daemon._party_bindings.pop(name, None)
    daemon._party_pending.pop(name, None)


def _positive(n):
    return type(n) is int and 0 < n <= 0x7fffffff


def _exact(daemon, cid, guest, generation, pid, peace):
    if not _positive(generation):
        return False
    result = daemon._sandbox_op('party_member', cid, guest, generation, pid, int(peace),
                                require_receipt=True)
    expected = dict(clientId=cid, guestId=guest, generation=generation, party_id=pid)
    return result.get('ok') is True and all(type(result.get(k)) is int and result[k] == v
                                             for k, v in expected.items())


@dataclass
class Attempt:
    session: tuple
    joining: bool
    peace_sent: bool = False
    clear_sent: bool = False
    warned: bool = False
    team: int | None = None


def _current(daemon, row):
    # Never send a name. The old console checks every name before checking an ID.
    net = admission.checked_roster(daemon.host.state('netstatus'))
    cid = row['id']
    matches = [c for c in net['clients'] if c['id'] == cid]
    visit = row.get('generation')
    return (len(matches) == 1 and transit.same_session(row, matches[0])
            and visit == matches[0].get('generation') == net.get('generation')
            and not any(c['id'] != cid and c.get('name') == str(cid) for c in net['clients']))


def _legacy(daemon, row, pid, attempt):
    cid = row['id']
    connection = row['name']
    if not connection or not _current(daemon, row):
        return False
    # Mark each side effect just before dispatch. An uncertain delivery can
    # retry membership without ending hostility that started after the reply.
    clear = not pid and not attempt.clear_sent
    if clear:
        attempt.clear_sent = True
    args = ('clear', cid) if clear else ('set', pid, cid)
    result = daemon._sandbox_op('party', *args, require_receipt=True)
    if (result.get('ok') is not True or type(result.get('party_id')) is not int
            or result['party_id'] != pid):
        return False
    if clear:
        return result.get('player') == connection
    if result.get('members') != [connection]:
        return False
    if attempt.joining and not attempt.peace_sent:
        if not _current(daemon, row):
            return False
        attempt.peace_sent = True
        receipt = daemon._sandbox_op('pvp', 'peace', cid, require_receipt=True)
        return receipt.get('ok') is True and receipt.get('cleared') == connection
    return True


def publish(daemon, name, row, *, force=False, joining=False):
    """Cache only an exact receipt. A new guest or desired team supersedes retries."""
    if not row or admission.held(daemon, name) or admission.character(row) != name:
        forget(daemon, name)
        return
    cid, guest = row.get('id'), (row.get('guest') or {}).get('id')
    if not _positive(cid) or not _positive(guest):
        forget(daemon, name)
        return
    party = daemon._party_of(name)
    base = party['id'] if party else 0
    exact = daemon._party_member_ids
    visit = row.get('generation')
    session = (cid, guest, visit, row.get('name'), row.get('address'), base)
    attempt = daemon._party_pending.get(name)
    if joining or attempt is None or attempt.session != session:
        attempt = Attempt(session, joining)
    # Preserve a confirmed solo transition even if resolving Ops now fails.
    if daemon._party_bindings.get(name) == (session, 0, exact):
        attempt.clear_sent = True
    confirmed = False
    try:
        pid = daemon.ops_mgr.effective_cpp_party_id(daemon, name, base)
        key = (session, pid, exact)
        matched = daemon._synced_party.get(name) == pid and daemon._party_bindings.get(name) == key
        if matched and not force and not joining:
            return
        if attempt.team is not None and pid != attempt.team:
            attempt.joining = False
        attempt.team = pid
        if exact is True:
            confirmed = _exact(daemon, cid, guest, visit, pid, attempt.joining)
        elif exact is False:
            confirmed = _legacy(daemon, row, pid, attempt)
    except (KeyError, TypeError, AttributeError, RuntimeError, ValueError, OSError, sqlite3.Error):
        pass
    forget(daemon, name)
    if confirmed:
        daemon._party_bindings[name] = key
        daemon._synced_party[name] = pid
    else:
        daemon._party_pending[name] = attempt
        if not attempt.warned:
            attempt.warned = True
            daemon.events.append('[PARTY] Native team update unconfirmed. Retrying on the next game update.')
            daemon.events = daemon.events[-20:]
