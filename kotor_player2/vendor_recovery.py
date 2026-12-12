"""Prove the pre-trade character survived a dedicated engine exit.

A backup or an unconfirmed request alone never authorizes a rollback. No
engine payment or item command is issued by recovery.
"""
import hashlib
import json
import sqlite3

from .cluster_store import _vault_digest
from .mmo_server import vaults


def _digest(name, kind, reference, pending, snapshot):
    data = [name, kind, reference, pending, _vault_digest(*snapshot)]
    return hashlib.sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _eligible(daemon, manager):
    return (getattr(daemon, 'market_strict', False) is True
            and daemon.config.authoritative_vault
            and manager.cluster_store is daemon.cluster_store
            and manager.lock is manager.cluster_store.lock
            and getattr(daemon, 'market_process', None) is not None)


def arm(conn, daemon, manager, name, kind, reference, pending, snapshot):
    """Called inside the reservation transaction, after writing the preimage."""
    if not _eligible(daemon, manager) or daemon.market_process.poll() is not None:
        return
    if kind == 'purchase' and (pending.get('metadata') or {}).get('craft_kind'):
        return  # A character vault cannot prove the state of a separate locker.
    receipt = pending['purchase'] if kind == 'purchase' else pending
    conn.execute(
        'INSERT INTO vendor_rollback(name, operation, kind, reference, digest) VALUES (?,?,?,?,?)',
        (name, receipt['id'], kind, reference, _digest(name, kind, reference, pending, snapshot)))


def observe_exit(daemon, manager, operation):
    """Only an exit observed before returning from this exact operation counts."""
    try:
        if not _eligible(daemon, manager) or daemon.market_process.poll() is None:
            return
        with manager.cluster_store.transaction_unlocked() as conn:
            conn.execute('UPDATE vendor_rollback SET exited=1 WHERE operation=?', (operation,))
    except (OSError, sqlite3.Error):
        daemon.events.append('[VENDOR] Exit evidence unavailable. Pending trades remain held.')


def _empty(daemon, imports=0):
    try:
        state = daemon.host.state('netstatus')
        count = state.get('rejoinTokens')
        # Native vault_import may evict an older token at capacity.
        return (state.get('clients') == [] and type(count) is int
                and 0 <= count <= 256 - imports)
    except (AttributeError, RuntimeError, OSError, ValueError, TypeError):
        return False


def _unique_owner(daemon, conn, name, token):
    # Native stoull accepts alternate spellings, including leading zeros.
    # Check both disk rows and profile fallbacks actually used for import.
    records = dict(conn.execute('SELECT name, owner_token FROM player_vaults'))
    profiles = {key: str(row.get('owner_token') or '').strip() for key, row in daemon.players.items()}
    for source in (records, profiles):
        if source.get(name) != token:
            return False
        for other, value in source.items():
            if other == name:
                continue
            if name.casefold() == other.casefold():
                return False
            if value and value != '0' and (not value.isdecimal() or str(int(value)) != value or value == token):
                return False
    return True


def import_gateway_vaults(daemon):
    """Run at cold gateway startup, before returning players are admitted."""
    manager = daemon.vendor_mgr
    plan = vaults.import_plan(daemon)
    try:
        with manager.cluster_store.transaction() as conn:
            candidates = conn.execute('SELECT name, operation FROM vendor_rollback WHERE exited=1').fetchall()
    except sqlite3.Error:
        candidates = []
    if not candidates or not _eligible(daemon, manager) or not _empty(daemon, len(daemon.players)):
        vaults.seed(daemon, plan)
        return

    accepted = vaults.seed(daemon, plan, require_ack=True)
    for name, operation in candidates:
        if name not in accepted:
            continue
        try:
            # Recheck after all imports. A later name or token collision could
            # have displaced this character even after a successful import.
            with manager.lock:
                _recover_one(daemon, manager, name, operation)
        except (sqlite3.Error, OSError, ValueError, TypeError, KeyError, RuntimeError, AttributeError):
            daemon.events.append('[VENDOR] Could not verify the recovery result. Review the saved ledger.')


def _recover_one(daemon, manager, name, operation):
    store = manager.cluster_store
    with store.transaction_unlocked() as conn:
        proof = conn.execute(
            'SELECT kind, reference, digest FROM vendor_rollback WHERE name=? AND operation=? AND exited=1',
            (name, operation)).fetchone()
        if not proof or not _restored(daemon, conn, name):
            return
        # Work on a private copy until the release and proof deletion both commit.
        state = store.load_vendors_unlocked()
        snapshot = store.load_player_vault_unlocked(name)
        if not _release(state, name, snapshot, operation, *proof):
            return
        kind, reference, _ = proof
        store.save_vendor_recovery_unlocked(state, kind, reference)
        conn.execute('DELETE FROM vendor_rollback WHERE operation=?', (operation,))
    manager._load_unlocked(recover=False)


def _restored(daemon, conn, name):
    if daemon.market_process.poll() is not None:
        return False
    key, token, payload = daemon.cluster_store.load_vault_record_unlocked(name)
    if key != name:
        return False
    if not token.isdecimal() or not 0 < int(token) < 2**64 or not payload:
        return False
    if str(int(token)) != token or not _unique_owner(daemon, conn, name, token):
        return False
    response = daemon._sandbox_op('vault_export', name)
    rows = response.get('players')
    return (response.get('ok') is True and isinstance(rows, list) and len(rows) == 1
            and rows[0].get('name') == name and rows[0].get('token') == token
            and rows[0].get('b64') == payload and _empty(daemon))


def _release(state, name, snapshot, operation, kind, ref, digest):
    if kind == 'purchase':
        row = state['listings'][ref]
        receipt = row['purchase']
        if (row['status'] != 'purchase_pending' or receipt['id'] != operation
                or receipt['buyer'] != name or _digest(name, kind, ref, row, snapshot) != digest):
            return False
        receipt['outcome'] = 'rolled_back'
        row['status'] = 'listed'
        return True
    if kind == 'stall':
        holder = state['player_vendors'][ref]
    elif kind == 'shelf':
        holder = state['shelves'][ref][name.lower()]
    else:
        return False
    receipt = holder['pending_payout']
    if (holder['owner'] != name or receipt['id'] != operation
            or _digest(name, kind, ref, receipt, snapshot) != digest):
        return False
    holder['accrued_credits'] += receipt['amount']
    holder['rolled_back_payout'] = holder.pop('pending_payout')
    return True
