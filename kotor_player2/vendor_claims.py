"""Deliver stall overflow and unsold listings once across the host and saved market."""
from contextlib import nullcontext
from copy import deepcopy
from dataclasses import dataclass
from uuid import uuid4

from .cluster_store import profile_version, transaction_held
from .mmo_server import admission, bank_credits, bank_items, bank_locker, bank_state, vaults


def ready(holder, name):
    items = holder.get('claim_items', [])
    if (not name.strip() or name.strip() != name or 'pending_claim' in holder or not isinstance(items, list)
            or (items and holder.get('owner') != name)
            or not all(bank_state.single_return(item) for item in items)):
        return False
    ids = [item['listing_id'] for item in items if 'listing_id' in item]
    return all(isinstance(i, str) and i.strip() for i in ids) and len(set(ids)) == len(ids)


def retained_listings(state):
    """A queued or interrupted return still needs its original listing for comparison."""
    linked = set()
    for stall in state.get('player_vendors', {}).values():
        if not isinstance(stall, dict):
            continue
        queue = stall.get('claim_items', [])
        pending = stall.get('pending_claim', {})
        if not isinstance(queue, list) or not isinstance(pending, dict):
            return set(state['listings'])
        for item in [*queue, pending.get('item', {})]:
            if not isinstance(item, dict):
                return set(state['listings'])
            if isinstance(item.get('listing_id'), str):
                linked.add(item['listing_id'])
    return linked


def check_revisions(store, state):
    """A writer that opened before collection must not put old claims back."""
    saved = store.load_vendors_unlocked(strict=True) or {}
    for vid, stall in saved.get('player_vendors', {}).items():
        if isinstance(stall, dict) and 'return_revision' in stall:
            proposed = state['player_vendors'].get(vid)
            if not isinstance(proposed, dict) or proposed.get('return_revision') != stall['return_revision']:
                raise ValueError('Stale vendor returns')


def _linked(state, vid, name, item):
    lid = item.get('listing_id')
    if not lid:
        return
    listing = state['listings'].get(lid)
    # Terminal rows age out. A surviving row must describe this exact return.
    if listing is not None and (
            listing.get('status') != 'reclaimed' or listing.get('listing_id') != lid
            or listing.get('vendor_id') != vid or listing.get('owner') != name
            or listing.get('owner_lower') != name.lower()
            or listing.get('store_kind') != 'player_vendor'
            or listing.get('resref') != item['resref']
            or listing.get('metadata', {}) != item.get('metadata', {})):
        raise ValueError('Conflicting return listing')
    for other, stall in state['player_vendors'].items():
        if other == vid or not isinstance(stall, dict):
            continue
        claims = stall.get('claim_items', [])
        pending = stall.get('pending_claim', {}).get('item', {})
        if pending.get('listing_id') == lid or any(c.get('listing_id') == lid for c in claims):
            raise ValueError('Conflicting stall claim')


def _guard(manager):
    lock = manager.cluster_store.lock
    return nullcontext() if manager.lock is lock else lock


@dataclass
class _Overflow:
    requires_vault = False
    vid: str
    queue: list

    def stage(self, store, name, ticket, applied):
        state = store.load_vendors_unlocked(strict=True)
        holder = state['player_vendors'][self.vid]
        finishing = ticket is not None and applied is not None
        expected = self.queue[1:] if finishing else self.queue
        if (holder.get('owner') != name or holder.get('owner_lower') != name.lower()
                or holder.get('vendor_id', self.vid) != self.vid or 'pending_payout' in holder
                or holder.get('claim_items') != expected):
            raise ValueError('Changed return queue')
        _linked(state, self.vid, name, self.queue[0])
        holder['return_revision'] = uuid4().hex
        if finishing:
            if holder.get('pending_claim') != ticket:
                raise ValueError('Changed claim')
            del holder['pending_claim']
            if not applied:
                holder['claim_items'].insert(0, ticket['item'])
        else:
            if not ready(holder, name):
                raise ValueError('Already reserved')
            holder['claim_items'].pop(0)
            if ticket is not None:
                holder['pending_claim'] = ticket
        return state


def _locker(manager, daemon, row, name, source, item):
    craft = daemon.craft_mgr
    store = manager.cluster_store
    if craft.cluster_store is not store:
        raise ValueError('Separate crafting locker')
    key = name.lower()
    bank_credits._connection(daemon, row, name)
    guard = nullcontext() if craft.lock is manager.lock or craft.lock is store.lock else craft.lock
    with guard, _guard(manager):
        cache = craft.data['players']
        if type(cache) is not dict:
            raise ValueError('Unavailable crafting cache')
        with store.transaction_unlocked() as db:
            _profile(daemon, db, name, store.load_vault_record_unlocked(name))
            state = source.stage(store, name, None, True)
            record = store.read_locker_unlocked(key)
            if record is None:
                record = craft._empty_crafter(name)
            if record.get('name', name) != name:
                raise ValueError('Changed locker owner')
            error = bank_locker._credit(craft, record, item['metadata'])
            if error:
                return False
            store.write_locker_unlocked(key, record)
            rev = store.save_vendors_unlocked(state)
        cache[key] = record
        manager.data = state
        manager._revision = rev
        manager._paused = False
    return True


def _profile(daemon, db, name, before):
    store = daemon.cluster_store
    row = db.execute('SELECT profile_json FROM players WHERE name=?', (name,)).fetchone()
    current = daemon.players.get(name)
    if (admission.held(daemon, name) or admission.service_blocked(daemon, name)
            or name in daemon._weekly_refresh_required
            or (current is not None and (profile_version(row[0]) if row else None)
                != daemon._profile_versions.get(name))):
        raise ValueError('Unresolved character')
    disk = store.load_player_unlocked(name) if row else None
    if row and (not disk or disk.get('name') != name or 'bank_pending' in disk):
        raise ValueError('Unavailable character')
    player = current if current is not None else disk or daemon._new_player_record(name)
    if player.get('name') != name or 'bank_pending' in player:
        raise ValueError('Unavailable character')
    key, token, payload = before
    if player.get('owner_token') and vaults.token_id(player['owner_token']) != vaults.token_id(token):
        raise ValueError('Owner changed')
    if (player.get('vault_b64') or player.get('vault_connection')) and (
            (player.get('vault_connection') or name) != key or player.get('vault_b64') != payload):
        raise ValueError('Inventory changed')
    return player


def _commit(manager, daemon, source, name, before, snapshot, ticket, applied=None):
    """Compare the same source, owner and vault under the write lock on both sides of the grant."""
    store = manager.cluster_store
    versions = {}
    with _guard(manager):
        with store.transaction_unlocked() as db:
            if store.load_vault_record_unlocked(name) != before:
                raise ValueError('Inventory changed')
            player = _profile(daemon, db, name, before)
            state = source.stage(store, name, ticket, applied)
            if snapshot:
                key, token, payload = snapshot
                if before[0] and (key != before[0] or vaults.token_id(token) != vaults.token_id(before[1])):
                    raise ValueError('Changed owner')
                changes = dict(vault_connection=key, owner_token=token, vault_b64=payload)
                store.save_players_unlocked({name: dict(player, **changes)}, write_vaults=True, versions=versions)
            rev = store.save_vendors_unlocked(state)
        if snapshot and name in daemon.players:
            player.update(changes)
            daemon._profile_versions.update(versions)
        if snapshot:
            on_persisted = getattr(daemon, '_on_vault_persisted', None)
            if callable(on_persisted):
                try:
                    on_persisted([name])
                except Exception:
                    pass
        manager.data = state
        manager._revision = rev
        manager._paused = False


def _physical(manager, daemon, row, name, source, item):
    store = manager.cluster_store
    with _guard(manager):
        before = store.load_vault_record_unlocked(name)
    bag = bank_items._prepare(daemon, row, name, dict(item, count=1))
    if any(c.isspace() for c in bag.connection):
        raise ValueError('Unsupported connection name')
    count = bag.count()
    if bag.craft and count:
        raise ValueError('Item already present')
    capture = daemon.config.authoritative_vault
    if not capture and (before[0] or source.requires_vault):
        raise ValueError('Cannot update saved inventory')
    initial = bank_credits._capture(daemon, row, name, bag.connection, before[1])[name] if capture else None
    ticket = dict(id=uuid4().hex, item=item, bag=count)
    _commit(manager, daemon, source, name, before, initial, ticket)
    applied = bag.move(count, 1)
    after = None
    if capture:
        after = bank_credits._capture(daemon, row, name, bag.connection, initial[1])[name]
        if applied and after[2] == initial[2]:
            raise ValueError('Inventory snapshot did not advance')
    if bank_credits._connection(daemon, row, name) != bag.connection:
        raise ValueError('Recipient changed')
    _commit(manager, daemon, source, name, initial or before, after, ticket, applied)
    return applied


def locker_item(item):
    return item.get('metadata', {}).get('craft_kind') in ('essence', 'schematic', 'subcomponent')


def deliver_one(manager, daemon, row, name, source, item):
    """Reserve before touching a host. Locker changes share a single SQLite commit."""
    if manager.cluster_store is not daemon.cluster_store or transaction_held(daemon.craft_mgr.lock):
        raise ValueError('Incompatible storage')
    deliver = _locker if locker_item(item) else _physical
    return deliver(manager, daemon, deepcopy(row), name, source, item)


def collect(manager, daemon, row, name, vid, items):
    """Caller owns the market lock. Stop on the first refusal or uncertain outcome."""
    if admission.service_blocked(daemon, name):
        return 0, 'Hyperspace transit in progress - services unavailable until arrival.'
    delivered = 0
    try:
        queue = deepcopy(items)
        source = _Overflow(vid, queue)
        row = deepcopy(row)
        while queue:
            if not deliver_one(manager, daemon, row, name, source, queue[0]):
                return delivered, 'Make room before collecting the remaining items.'
            delivered += 1
            queue.pop(0)
    except Exception:
        return delivered, 'Returned items need review. Do not repeat collection.'
    return delivered, ''
