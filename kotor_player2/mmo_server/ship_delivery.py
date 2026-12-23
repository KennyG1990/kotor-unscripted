"""Confirm an Ebon Hawk or other ship assignment on the intended guest."""
from . import admission, guest_delivery


def discover(daemon, packet):
    if getattr(daemon, '_phase_client_ids', None) is not True:
        value = packet.get('phaseClientIds', False)
        daemon._phase_client_ids = value if type(value) is bool else None


def forget(daemon, name):
    daemon._synced_phase.pop(name, None)
    daemon._phase_bindings.pop(name, None)


def invalidate_connection(daemon, connection):
    # Phase expect may also change a live guest. A missing reply is uncertain.
    for name, key in list(daemon._phase_bindings.items()):
        if key[0].casefold() == connection.casefold():
            forget(daemon, name)


def publish(daemon, name, row, phase, *, force=False):
    if (not row or admission.held(daemon, name) or admission.character(row) != name
            or type(phase) is not int or not 0 <= phase <= 0xffffffff):
        forget(daemon, name)
        return
    cid, guest = row.get('id'), (row.get('guest') or {}).get('id')
    visit, connection = row.get('generation'), row.get('name')
    exact = daemon._phase_client_ids
    if (not guest_delivery.positive(cid) or not guest_delivery.positive(guest)
            or not isinstance(connection, str) or not connection):
        forget(daemon, name)
        return
    key = connection, cid, guest, visit, row.get('address'), exact
    if (not force and daemon._synced_phase.get(name) == phase
            and daemon._phase_bindings.get(name) == key):
        return
    forget(daemon, name)
    try:
        if exact is True and guest_delivery.positive(visit):
            args = ('set_id', cid, guest, visit, phase)
            expected = dict(clientId=cid, guestId=guest, generation=visit)
        elif exact is False and guest_delivery.current(daemon, row):
            args = ('set', cid, phase)
            expected = {}
        else:
            return
        receipt = daemon._sandbox_op('phase', *args, require_receipt=True)
        expected['phase_id'] = phase
        if (receipt.get('ok') is True and receipt.get('player') == connection
                and all(type(receipt.get(k)) is int and receipt[k] == v for k, v in expected.items())):
            daemon._phase_bindings[name] = key
            daemon._synced_phase[name] = phase
    except (KeyError, TypeError, ValueError, RuntimeError, OSError, AttributeError):
        pass
