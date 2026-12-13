"""Settle bank credits once. Keep an interrupted operation visible across restarts."""
from copy import deepcopy
import hashlib
import sqlite3
from uuid import uuid4

from .. import vendor_credits
from ..vendor_purchase import MAX_GUEST_CREDITS
from ..cluster_store import profile_payload, profile_version
from . import admission, item_receipt, travel_profiles, vaults


def _digest(payload):
    return hashlib.sha256(payload.encode('ascii')).hexdigest()


def read(daemon, name):
    """A sibling bank may have committed a new wallet for this exact owner."""
    store = getattr(daemon, 'cluster_store', None)
    cached = daemon.players.get(name)
    try:
        if (store is not None and cached and cached.get('vault_connection')
                and not admission.held(daemon, name) and name not in daemon._weekly_refresh_required):
            _refresh_settlement(daemon, name, cached, store)
        return travel_profiles.read(daemon, name)
    except (OSError, sqlite3.Error, ValueError, TypeError, OverflowError, RecursionError):
        travel_profiles._pause(daemon, name)


def _refresh_settlement(daemon, name, cached, store):
    known = daemon._profile_versions.get(name)
    if not known or profile_version(profile_payload(cached)) != known:
        return
    observed = {}
    with store.transaction():
        disk = store.load_player_unlocked(name, include_vault=True, versions=observed)
    if (not disk or observed.get(name) == known or not disk.get('vault_b64')
            or disk.get('vault_connection') != cached['vault_connection']
            or disk.get('owner_token') != cached.get('owner_token')
            or disk.get('bank_snapshot') != _digest(disk['vault_b64'])):
        return
    # A second host can still be running an older character with the same owner.
    # Never adopt another server's bank settlement over that live copy.
    if cached.get('vault_b64') != disk['vault_b64']:
        try:
            row = next(r for r in daemon.host.state('netstatus')['clients']
                       if (r.get('guest') or {}).get('name') == name)
            live = _capture(daemon, row, name, disk['vault_connection'], disk['owner_token'])
        except Exception:
            travel_profiles._pause(daemon, name)
        if live[name][2] != disk['vault_b64']:
            travel_profiles._pause(daemon, name)
    if daemon._profile_versions.get(name) != known or profile_version(profile_payload(cached)) != known:
        travel_profiles._pause(daemon, name)
    cached.clear()
    cached.update(disk)
    daemon._profile_versions.update(observed)


def _review(daemon):
    message = 'Bank transfer needs review. Do not repeat it.'
    daemon.events.append('[BANK] ' + message)
    daemon.events = daemon.events[-20:]
    return False, message


def _connection(daemon, row, name):
    target = str(row['id'])
    match = item_receipt.recipient(daemon.host, target, name, session=row)
    if not match or not match[0] or not target.isascii() or not target.isdecimal():
        raise ValueError('Unconfirmed bank participant')
    return match[0]


def _wallet(daemon, row, name, connection):
    view = daemon._sandbox_op('inventory', str(row['id']), 'vendor')
    if (_connection(daemon, row, name) != connection or view.get('ok') is not True
            or view.get('guest') != connection or type(view.get('credits')) is not int
            or not 0 <= view['credits'] <= MAX_GUEST_CREDITS):
        raise ValueError('Wallet unavailable')
    # Hosts predating the receipt protocol ignore the extra inventory flag.
    if not any(k in view for k in ('vendorCredits', 'vendorItem', 'clientId')):
        return view['credits'], None
    if (view.get('guest') != connection or view.get('clientId') != row['id']
            or not isinstance(view.get('vendorCredits'), dict)):
        raise ValueError('Incomplete payment support')
    previous = view['vendorCredits']
    key = previous.get('id')
    if previous and (not isinstance(key, str) or len(key) != 32 or any(c not in '0123456789abcdef' for c in key)):
        raise ValueError('Invalid prior receipt')
    return view['credits'], previous


def _capture(daemon, row, name, connection, owner):
    session = vaults.Session(connection, row['id'], row['guest'].get('id'), row.get('address'))
    snapshot = vaults.capture(daemon, {name: session}, filtered=True)
    if (_connection(daemon, row, name) != connection
            or (owner and vaults.token_id(snapshot[name][1]) != vaults.token_id(owner))):
        raise ValueError('Bank participant changed')
    return snapshot


def _send(daemon, row, name, connection, ticket, previous):
    if _connection(daemon, row, name) != connection:
        raise ValueError('Bank session changed')
    target = str(row['id'])
    initial, delta = ticket['wallet'], ticket['delta']
    if previous is not None:
        applied = vendor_credits.apply(daemon, target, connection, previous, ticket['id'], initial, delta)
        after, receipt = _wallet(daemon, row, name, connection)
        if (receipt is None or vendor_credits.confirm(receipt, previous.get('id', '-'), ticket['id'],
                                                       initial, delta) != applied
                or (applied and after != initial + delta)):
            raise ValueError('Bank receipt changed')
        return applied

    # Legacy wallets cannot attribute an observed change after a lost reply.
    # Keep the reservation unless both the receipt and the wallet agree.
    result = daemon._sandbox_op('grant', target, 0, delta, '-')
    after, receipt = _wallet(daemon, row, name, connection)
    if (receipt is not None or result.get('ok') is not True
            or result.get('guest') != connection or type(result.get('credits')) is not int
            or result['credits'] != after or after != initial + delta):
        raise ValueError('Legacy payment unconfirmed')
    return True


def transfer(daemon, row, name, player, delta):
    """Positive delta withdraws to the wallet. Negative delta deposits into the bank."""
    if 'bank_pending' in player:
        return _review(daemon)
    balance = player.get('bank_credits', 0)
    if type(balance) is not int or balance < 0 or not delta:
        return False, f'{name}: invalid bank balance or amount.'
    if delta > balance:
        return False, f'{name}: Vault holds only {balance} cr.'
    row = deepcopy(row)
    try:
        connection = _connection(daemon, row, name)
        initial, previous = _wallet(daemon, row, name, connection)
        if initial + delta < 0:
            return False, f'{name}: wallet has only {initial} cr.'
        if initial + delta > MAX_GUEST_CREDITS:
            return False, f'{name}: withdrawal exceeds wallet limit.'
        capture = daemon.config.authoritative_vault
        if capture:
            snapshot = _capture(daemon, row, name, connection, player.get('owner_token'))
            _, owner, before_payload = snapshot[name]
    except Exception:
        return False, f'{name}: bank participant or wallet unavailable.'

    ticket = dict(id=uuid4().hex, delta=delta, wallet=initial, bank=balance, proposed=balance - delta)
    if previous is not None:
        ticket['previous'] = previous.get('id', '-')
    player['bank_pending'] = ticket
    player['bank_credits'] = balance - max(delta, 0)
    daemon._dirty_players.add(name)
    try:
        if capture:
            vaults.persist(daemon, snapshot, check_revision=True)
        else:
            daemon._save_players(names=[name])
    except Exception:
        player.pop('bank_pending', None)
        player['bank_credits'] = balance
        return _review(daemon)

    try:
        applied = _send(daemon, row, name, connection, ticket, previous)
        if capture:
            snapshot = _capture(daemon, row, name, connection, owner)
            if applied and snapshot[name][2] == before_payload:
                raise ValueError('Wallet snapshot did not advance')
        if player.get('bank_pending') != ticket:
            raise ValueError('Bank reservation changed')
        player['bank_credits'] = balance - delta if applied else balance
        del player['bank_pending']
        if capture:
            player['bank_snapshot'] = _digest(snapshot[name][2])
            vaults.persist(daemon, snapshot, check_revision=True)
        else:
            daemon._save_players(names=[name])
    except Exception:
        # Retain the committed reservation even if a later autosave runs.
        player['bank_pending'] = ticket
        if capture:
            player['bank_snapshot'] = _digest(before_payload)
        player['bank_credits'] = balance - max(delta, 0)
        daemon._held_profiles.add(admission.folded(name))
        daemon._dirty_players.add(name)
        return _review(daemon)
    if not applied:
        return False, f'{name}: bank transfer refused. Balance unchanged.'
    verb = 'withdrew' if delta > 0 else 'deposited'
    return True, f"[BANK] {name} {verb} {abs(delta)} cr (Vault balance: {player['bank_credits']} cr)."
