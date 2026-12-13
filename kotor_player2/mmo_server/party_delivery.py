"""Synchronize a committed strike party or Ops team with one native guest."""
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


def _legacy(daemon, row, pid, joining, retry):
    # Never send a name. The old console checks every name before checking an ID.
    roster = admission.checked_roster(daemon.host.state('netstatus'))['clients']
    cid = row['id']
    connection = row['name']
    if (not connection or sum(c['id'] == cid for c in roster) != 1
            or not any(transit.same_session(row, c) for c in roster)
            or any(c['id'] != cid and c.get('name') == str(cid) for c in roster)):
        return False
    # Clear also ends hostility. If the reply was lost, repeat only the
    # membership operation, never a peace command affecting later combat.
    clear = not pid and not retry
    args = ('clear', cid) if clear else ('set', pid, cid)
    result = daemon._sandbox_op('party', *args, require_receipt=True)
    if (result.get('ok') is not True or type(result.get('party_id')) is not int
            or result['party_id'] != pid):
        return False
    if clear:
        return result.get('player') == connection
    if result.get('members') != [connection]:
        return False
    if joining and not retry:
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
    pid = party['id'] if party else 0
    if hasattr(daemon, 'ops_mgr'):
        pid = daemon.ops_mgr.effective_cpp_party_id(daemon, name, pid)
    exact = daemon._party_member_ids
    visit = row.get('generation')
    key = (cid, guest, visit, row.get('name'), row.get('address'), pid, exact)
    if (not force and not joining and daemon._synced_party.get(name) == pid
            and daemon._party_bindings.get(name) == key):
        return
    pending, peace = daemon._party_pending.get(name, (None, False))
    retry = key == pending
    peace = joining or (retry and peace)
    forget(daemon, name)
    daemon._party_pending[name] = key, peace
    try:
        if exact is True:
            confirmed = _exact(daemon, cid, guest, visit, pid, peace)
        elif exact is False:
            confirmed = _legacy(daemon, row, pid, peace, retry)
        else:
            confirmed = False
    except (KeyError, TypeError, AttributeError, RuntimeError, ValueError, OSError):
        confirmed = False
    if confirmed:
        daemon._party_pending.pop(name, None)
        daemon._party_bindings[name] = key
        daemon._synced_party[name] = pid
    elif not retry:
        daemon.events.append('[PARTY] Native team update unconfirmed. Retrying on the next game update.')
        daemon.events = daemon.events[-20:]
