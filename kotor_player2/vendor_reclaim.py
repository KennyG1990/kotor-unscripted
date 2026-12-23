"""Return a selected market listing through the same transfer path as stall overflow."""
from copy import deepcopy
from dataclasses import dataclass

from . import vendor_claims
from .mmo_server import bank_state


def return_item(listing):
    meta = listing.get('metadata', {})
    # A valuation by itself describes the listing, not a custom inventory item.
    if isinstance(meta, dict) and set(meta) == {'material_value'}:
        meta = {}
    item = dict(listing_id=listing['listing_id'], resref=listing['resref'], metadata=meta)
    if not bank_state.single_return(dict(item, count=listing.get('count', 1))):
        raise ValueError('Invalid listed item')
    return item


@dataclass
class _Listing:
    requires_vault = True
    original: dict
    timestamp: float

    def stage(self, store, name, ticket, applied):
        """Compare and change only this listing inside the caller's transaction."""
        state = store.load_vendors_unlocked(strict=True)
        row = self.original
        lid, vid = row['listing_id'], row['vendor_id']
        if row['store_kind'] == 'player_vendor':
            holder = state['player_vendors'][vid]
            if (holder.get('owner') != name or holder.get('owner_lower') != name.lower()
                    or holder.get('vendor_id', vid) != vid):
                raise ValueError('Changed stall owner')
        elif row['store_kind'] != 'consignment':
            raise ValueError('Unknown market')
        # A locker return is atomic and has no intermediate ticket.
        pending = dict(row, status='reclaim_pending', pending_reclaim=ticket)
        expected = pending if ticket is not None and applied is not None else row
        if state['listings'][lid] != expected or lid in vendor_claims.retained_listings(state):
            raise ValueError('Changed or queued listing')
        if applied is None:
            state['listings'][lid] = pending
        elif applied:
            state['listings'][lid] = dict(row, status='reclaimed', reclaimed_at=self.timestamp)
        else:
            state['listings'][lid] = row
        return state


def reclaim(manager, daemon, guest, name, lid, listing, timestamp):
    """Caller holds the market lock. Only a confirmed refusal restores the offer."""
    try:
        row = deepcopy(listing)
        if (not name.strip() or name.strip() != name or row['owner'] != name
                or row['owner_lower'] != name.lower() or row['listing_id'] != lid
                or not row['vendor_id'].strip() or 'pending_reclaim' in row):
            raise ValueError('Inconsistent return')
        source = _Listing(row, timestamp)
        item = return_item(row)
        if not daemon.config.authoritative_vault and not vendor_claims.locker_item(item):
            return False, 'A saved inventory is required. Item remains on the vendor.'
        if not vendor_claims.deliver_one(manager, daemon, guest, name, source, item):
            return False, 'Make room before reclaiming this item.'
    except Exception:
        return False, 'Item return needs review. Do not repeat the reclaim.'
    return True, f"[VENDOR] {name} reclaimed {row.get('name') or row['resref']} ({lid})."
