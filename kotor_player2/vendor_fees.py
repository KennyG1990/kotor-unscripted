"""Reserve market fees before debiting a live wallet. Never repeat an uncertain move."""
from copy import deepcopy
from uuid import uuid4

from . import vendor_claims, vendor_purchase, vendor_storage
from .mmo_server import bank_credits, vaults


_REVIEW = 'Market payment needs review. Do not retry it.'


def _check(db, ticket):
    actual = db.execute(
        'SELECT name, operation, kind, reference, amount, wallet FROM vendor_fees WHERE name=?',
        (ticket[0],)).fetchone()
    if not actual or tuple(actual) != ticket:
        raise ValueError('Fee changed')


def _service(state, ticket):
    name, _, kind, reference, _, _ = ticket
    if kind == 'shelf':
        return state['shelves'][reference][name.lower()]
    return state['player_vendors'][reference]


def _checkpoint(manager, daemon, name, ticket, before, snapshot, *, reserve=False, proposal=None):
    """Market changes and the corresponding wallet snapshot must commit together."""
    store = manager.cluster_store
    key, token, payload = snapshot
    versions = {}
    changes = dict(owner_token=token, vault_b64=payload, vault_connection=key)
    with vendor_purchase._transaction(manager) as db:
        if store.load_vault_record_unlocked(name) != before:
            raise ValueError('Saved wallet changed')
        player = vendor_claims._profile(daemon, db, name, before)
        if before[0] and (before[0] != key or vaults.token_id(before[1]) != vaults.token_id(token)):
            raise ValueError('Owner changed')
        if reserve:
            if vendor_storage.read(db)[1] != proposal[1]:
                raise ValueError('Offer changed')
            db.execute('INSERT INTO vendor_fees(name, operation, kind, reference, amount, wallet) '
                       'VALUES(?,?,?,?,?,?)', ticket)
        else:
            _check(db, ticket)
            if proposal is not None:
                manager.data, manager._revision = proposal
                manager._save_unlocked()
            db.execute('DELETE FROM vendor_fees WHERE operation=?', (ticket[1],))
        store.save_players_unlocked({name: dict(player, **changes)}, write_vaults=True, versions=versions)
    if name in daemon.players:
        player.update(changes)
        daemon._profile_versions.update(versions)
    vendor_purchase._notify_vault_persisted(daemon, name)


def _restore(manager):
    try:
        manager._load_unlocked(recover=False)
    except Exception:
        manager._pause()


def charge(manager, daemon, guest, name, kind, reference, amount):
    """Caller holds the market lock and has prepared, but not saved, the proposed service."""
    # A host callback can refresh the manager, even on this same thread.
    # Never publish a different market than the one priced for this click.
    proposal = deepcopy(manager.data), manager._revision
    row = deepcopy(guest)
    store = manager.cluster_store
    try:
        if (not daemon.config.authoritative_vault or store is not daemon.cluster_store
                or not name.strip() or name.strip() != name):
            raise ValueError('No shared saved wallet')
        connection = bank_credits._connection(daemon, row, name)
        wallet, prior = bank_credits._wallet(daemon, row, name, connection)
        if wallet < amount:
            _restore(manager)
            return f'This costs {amount} cr. You have {wallet} cr.'
        if prior is None or any(c.isspace() for c in connection):
            raise ValueError('No confirmed payment support')
        with vendor_claims._guard(manager):
            before = store.load_vault_record_unlocked(name)
        initial = bank_credits._capture(daemon, row, name, connection, before[1])[name]
        ticket = (name, uuid4().hex, kind, reference, amount, wallet)
        service = _service(proposal[0], ticket)
        if service['owner'] != name:
            raise ValueError('Changed market owner')
        service['last_fee_id'] = ticket[1]
        _checkpoint(manager, daemon, name, ticket, before, initial, reserve=True, proposal=proposal)
    except Exception:
        _restore(manager)
        return _REVIEW

    def send(key, balance, delta, previous):
        move = dict(id=key, wallet=balance, delta=delta)
        return bank_credits._send(daemon, row, name, connection, move, previous)

    def capture():
        return bank_credits._capture(daemon, row, name, connection, initial[1])[name]

    try:
        applied = send(ticket[1], wallet, -amount, prior)
        after = capture()
        if not applied:
            _checkpoint(manager, daemon, name, ticket, initial, after)
            _restore(manager)
            return 'Payment declined. No market service was added.'
        if after[2] == initial[2]:
            raise ValueError('Saved wallet did not advance')
        try:
            _checkpoint(manager, daemon, name, ticket, initial, after, proposal=proposal)
            return None
        except Exception:
            # A raised exception alone cannot establish that the commit rolled back.
            # A surviving ticket and unchanged vault prove settlement did not commit.
            with vendor_purchase._transaction(manager) as db:
                current = store.load_vault_record_unlocked(name)
                state, _ = vendor_storage.read(db)
                if current == after and state and not db.execute(
                        'SELECT 1 FROM vendor_fees WHERE name=?', (name,)).fetchone():
                    if _service(state, ticket) != _service(proposal[0], ticket):
                        raise ValueError('Unconfirmed fee outcome')
                    # The exact operation and wallet both survived. No refund or retry.
                    committed = True
                else:
                    _check(db, ticket)
                    committed = False
            if committed:
                _restore(manager)
                player = daemon.players.get(name)
                if player is not None:
                    player.update(vault_connection=after[0], owner_token=after[1], vault_b64=after[2])
                # A lost SQLite acknowledgment may precede the normal gateway refresh.
                # The gateway coalesces duplicate notifications by character.
                vendor_purchase._notify_vault_persisted(daemon, name)
                return None
            if current != initial:
                raise ValueError('Wallet changed')
            balance, debit = bank_credits._wallet(daemon, row, name, connection)
            if balance != wallet - amount or debit.get('id') != ticket[1]:
                raise ValueError('Debit superseded')
            if not send(uuid4().hex, balance, amount, debit):
                raise ValueError('Refund declined')
            refunded = capture()
            if refunded[2] == after[2]:
                raise ValueError('Refund snapshot did not advance')
            _checkpoint(manager, daemon, name, ticket, initial, refunded)
            _restore(manager)
            return f'Market save failed. The vendor refunded {amount} cr.'
    except Exception:
        _restore(manager)
        return _REVIEW
