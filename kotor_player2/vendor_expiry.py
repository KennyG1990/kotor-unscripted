"""Return a stall within the same SQLite commit that takes it off the market."""
from contextlib import nullcontext
from copy import copy, deepcopy
import math
from uuid import uuid4

from .cluster_store import profile_payload, profile_version, transaction_held
from .crafting.rules_attunement import strip_forged_metadata_attuned
from .mmo_server import admission, bank_state, vaults

STALL_GRACE_SEC = 48 * 3600
TERMINAL = ('sold_player', 'sold_npc', 'reclaimed', 'reclaimed_to_vault', 'cancelled')


def route_returns(shards, polls, incomplete):
    """Snapshot ownership at the poll barrier, before workers change their caches."""
    owners = {}
    for key, shard in shards:
        area = shard['daemon']
        names = set(area._active_guest_names) | area._dirty_players | area._held_profiles
        names.update(area._weekly_refresh_required)
        if not incomplete:
            names.update(admission.character(c) for c in polls[key].net['clients'])
        for name in names:
            owners.setdefault(admission.folded(name), set()).add(key)
    for key, shard in shards:
        area = shard['daemon']
        area.vendor_owners = (key, None if incomplete else owners)


def expired(stall, now):
    if not isinstance(stall, dict) or stall.get('deployment_type') != 'bazaar_stall':
        return False
    end = stall.get('lease_expires_at')
    return (type(end) in (int, float) and 0 < end < math.inf
            and now >= end + STALL_GRACE_SEC)


def _valid_bank(player):
    return 'bank_pending' not in player and bank_state.readable(player)


def _profile(area, db, owner, idle, evict):
    """Never refresh over unsaved progress or write an old native inventory."""
    current = area.players.get(owner)
    known = area._profile_versions.get(owner)
    row = db.execute('SELECT profile_json FROM players WHERE name=?', (owner,)).fetchone()
    if row and not isinstance(row[0], str):
        return
    disk = area.cluster_store.load_player_unlocked(owner) if row else None
    if row and (not disk or disk.get('name') != owner or not _valid_bank(disk)):
        return
    if not row and known is not None:
        return
    vault = db.execute('SELECT connection_name, owner_token, vault_b64 FROM player_vaults WHERE name=?',
                       (owner,)).fetchone()
    stale = (profile_version(row[0]) if row else None) != known
    if vault:
        key, token, payload = vault
        if not vaults.valid(key or owner, token, payload):
            return
        for source in (current, disk):
            if source and source.get('owner_token') and vaults.token_id(source['owner_token']) != vaults.token_id(token):
                return
        if current and (current.get('vault_b64') or current.get('vault_connection')):
            if (current.get('vault_connection') or owner) != (key or owner) or not current.get('owner_token'):
                return
            stale |= current.get('vault_b64') != payload
    elif current and (current.get('vault_connection') or current.get('vault_b64')):
        return
    if stale and current is not None:
        if (not idle or not known or not row or owner in area._dirty_players
                or owner in area._active_guest_names or owner in area._guest_sessions
                or profile_version(profile_payload(current)) != known):
            return
        # The saved inventory can advance separately from the profile. Drop
        # a clean old cache only after committing against the current owner.
        current = None
        evict.add(owner)
    player = deepcopy(current) if current is not None else disk or area._new_player_record(owner)
    if player.get('name') != owner or not _valid_bank(player):
        return
    player.pop('vault_b64', None)
    player.pop('vault_connection', None)
    return player


def _stock(state, vid, stall, owner):
    claims = stall.get('claim_items', [])
    amount = stall.get('accrued_credits', 0)
    if (stall.get('vendor_id', vid) != vid or stall.get('owner_lower', owner.lower()) != owner.lower()
            or 'pending_payout' in stall or 'pending_claim' in stall or type(amount) is not int or amount < 0
            or not isinstance(claims, list) or not all(bank_state.single_return(c) for c in claims)):
        return
    stock = []
    for lid, row in state['listings'].items():
        if row.get('vendor_id') != vid or row.get('status') in TERMINAL:
            continue
        if (row.get('status') != 'listed' or row.get('listing_id') != lid
                or row.get('store_kind', 'player_vendor') != 'player_vendor'
                or row.get('owner') != owner or row.get('owner_lower') != owner.lower()
                or not bank_state.single_return(row) or any(c.get('listing_id') == lid for c in claims)):
            return
        stock.append(row)
    return stock


def _pack(stall, stock, player, now):
    from .mmo_economy import max_bank_slots_for

    # Fleet capacity lookup normalizes ship fields in place.
    capacity = max_bank_slots_for(deepcopy(player))
    items = player.setdefault('bank_items', [])
    claims = 0
    for row in stock:
        ref = row['resref'].strip().lower()
        raw_meta = row.get('metadata')
        meta = strip_forged_metadata_attuned(raw_meta) if raw_meta else {}
        if raw_meta:
            row['metadata'] = deepcopy(meta)
        existing = next((b for b in items if not meta and not b.get('metadata')
                         and b['resref'].lower() == ref), None)
        row.update(status='reclaimed_to_vault', reclaimed_at=now)
        if existing is not None:
            existing['count'] = existing.get('count', 1) + 1
        elif len(items) < capacity:
            item = dict(resref=ref, name=row.get('name') or ref, count=1)
            if meta:
                item['metadata'] = deepcopy(meta)
            items.append(item)
        else:
            row['status'] = 'reclaimed'
            stall.setdefault('claim_items', []).append(dict(
                listing_id=row['listing_id'], resref=ref, name=row.get('name') or ref, metadata=deepcopy(meta)))
            claims += 1
    credits = stall.get('accrued_credits', 0)
    player['bank_credits'] = player.get('bank_credits', 0) + credits
    result = dict(vendor_name=stall.get('name'), owner=stall['owner'], zone_id=stall.get('zone_id', ''),
                  pad_index=stall.get('pad_index'), items_returned=len(stock), claims=claims, credits_returned=credits)
    stall.update(return_revision=uuid4().hex, deployment_type='packed', zone_id='', pad_index=None,
                 phase_id=0, hook_index=0,
                 lease_expires_at=0.0, accrued_credits=0)
    return result


def _returns(state, area, db, now, records, evict):
    key, owners = getattr(area, 'vendor_owners', (None, {}))
    if owners is None:
        return
    due = [(vid, stall) for vid, stall in state['player_vendors'].items() if expired(stall, now)]
    if not due:
        return
    names = set(area.players)
    names.update(row[0] for row in db.execute('SELECT name FROM players UNION SELECT name FROM player_vaults'))
    names.update(s['owner'] for _, s in due if isinstance(s.get('owner'), str))
    for vid, stall in due:
        owner = stall.get('owner')
        peers = owners.get(admission.folded(owner))
        if (not isinstance(owner, str) or not owner or owner.strip() != owner or admission.held(area, owner)
                or owner in area._weekly_refresh_required or (peers and peers != {key})
                or any(n != owner and admission.folded(n) == admission.folded(owner) for n in names)):
            continue
        rows = _stock(state, vid, stall, owner)
        if rows is None:
            continue
        player = records.get(owner) or _profile(area, db, owner, not peers, evict)
        if player is None:
            continue
        if rows or stall.get('accrued_credits'):
            records[owner] = player
        yield dict(vendor_id=vid, **_pack(stall, rows, player, now))


def reap(manager, area, now):
    store = manager.cluster_store
    if (store is not area.cluster_store or transaction_held(store.lock) or transaction_held(manager.lock)
            or transaction_held(area.shared_players_lock)):
        raise RuntimeError('Vendor expiry requires its own shared transaction')
    records, versions, evict = {}, {}, set()
    with manager.lock, (store.lock if store.lock is not manager.lock else nullcontext()):
        with store.transaction_unlocked() as db:
            loaded, rev = store.load_vendors_unlocked(strict=True, with_revision=True)
            state = manager._empty_state()
            state.update(loaded or {})
            # Do not invoke delivery recovery or publish a speculative manager cache.
            pending = copy(manager)
            pending.data = state
            results = list(_returns(state, area, db, now, records, evict))
            pruned = pending.prune_terminal_listings_unlocked(now)
            if records:
                store.save_players_unlocked(records, versions=versions)
            if results or pruned:
                rev = store.save_vendors_unlocked(state)
        manager.data = state
        manager._revision = rev
        manager._paused = False
        for name, player in records.items():
            if name in evict:
                area.players.pop(name, None)
                area._profile_versions.pop(name, None)
            elif name in area.players:
                area.players[name].update(bank_items=player['bank_items'], bank_credits=player['bank_credits'])
                area._profile_versions[name] = versions[name]
    return results
