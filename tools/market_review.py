"""Read stored market intentions only. Never instantiate the live vendor manager."""
from collections import Counter
import re

from kotor_player2 import vendor_reclaim
from kotor_player2.mmo_server import admission, bank_state


def _name(value):
    return isinstance(value, str) and bool(value) and value.isprintable() and value.strip() == value


def _ticket(row):
    return (isinstance(row, dict) and isinstance(row.get('id'), str)
            and re.fullmatch('[0-9a-f]{32}', row['id']))


def _positive(value):
    return type(value) is int and value > 0


def summarize(db, decode, *, names=False):
    """Report only categories and local aliases. No IDs, item details or raw errors."""
    rows, aliases, mapping = [], {}, {}
    references = Counter()
    pending = []
    listings = {}

    def add(kind, name=None):
        label = 'Unknown'
        if _name(name):
            key = admission.folded(name)
            if mapping.setdefault(key, name) != name:
                raise ValueError('Ambiguous market owner')
            label = name if names else f'Character {aliases.setdefault(name, len(aliases) + 1)}'
        rows.append(dict(character=label, kind=kind))

    def read(raw):
        if isinstance(raw, str):
            try:
                value = decode(raw)
                return value if isinstance(value, dict) else None
            except (ValueError, OverflowError, RecursionError):
                pass
        return None

    for lid, raw in db.execute('SELECT listing_id, state_json FROM vendor_listings ORDER BY listing_id'):
        row = read(raw)
        listings[lid] = row
        if (not _name(lid) or not row or row.get('listing_id') != lid or not _name(row.get('owner'))
                or not _name(row.get('vendor_id')) or row.get('owner_lower') != row['owner'].lower()):
            add('unreadable listing')
            continue
        status = row.get('status')
        if status == 'reclaim_pending' or 'pending_reclaim' in row:
            ticket = row.get('pending_reclaim')
            try:
                valid = (status == 'reclaim_pending' and _ticket(ticket)
                         and type(ticket.get('bag')) is int and ticket['bag'] >= 0
                         and ticket.get('item') == vendor_reclaim.return_item(row))
            except (KeyError, ValueError):
                valid = False
            add('unconfirmed reclaim' if valid else 'unreadable reclaim', row['owner'])
        elif status in ('purchase_pending', 'delivered'):
            receipt = row.get('purchase')
            if (not _ticket(receipt) or not _name(receipt.get('buyer')) or not _positive(receipt.get('price'))
                    or type(receipt.get('fee')) is not int or not 0 <= receipt['fee'] <= receipt['price']
                    or (status == 'purchase_pending' and 'outcome' in receipt)
                    or (status == 'delivered' and receipt.get('outcome') != 'delivered')):
                add('unreadable purchase', row['owner'])
            elif status == 'purchase_pending':
                add('unconfirmed purchase', receipt['buyer'])
            else:
                add('seller credit pending', row['owner'])
        elif status not in ('listed', 'sold_player', 'sold_npc', 'cancelled', 'reclaimed', 'reclaimed_to_vault'):
            add('unrecognized listing state', row['owner'])

    def count_links(row):
        if not isinstance(row, dict):
            return
        queue = row.get('claim_items')
        ticket = row.get('pending_claim')
        items = list(queue) if isinstance(queue, list) else []
        if isinstance(ticket, dict):
            items.append(ticket.get('item'))
        for item in items:
            if isinstance(item, dict) and _name(item.get('listing_id')):
                references[item['listing_id']] += 1

    def holder(row, key, stall):
        if not isinstance(row, dict) or not _name(row.get('owner')):
            add('unreadable holder')
            return
        owner = row['owner']
        if ((stall and (row.get('vendor_id', key) != key or row.get('owner_lower') != owner.lower()))
                or (not stall and key != owner.lower())):
            add('inconsistent holder', owner)
        if 'pending_payout' in row:
            ticket = row['pending_payout']
            valid = _ticket(ticket) and _positive(ticket.get('amount'))
            add('unconfirmed payout' if valid else 'unreadable payout', owner)
        if not stall:
            return
        if 'pending_claim' in row:
            ticket = row['pending_claim']
            if (_ticket(ticket) and type(ticket.get('bag')) is int and ticket['bag'] >= 0
                    and bank_state.single_return(ticket.get('item'))):
                pending.append((key, owner, ticket['item'], 'unconfirmed return'))
            else:
                add('unreadable return reservation', owner)
        queue = row.get('claim_items', [])
        if not isinstance(queue, list):
            add('unreadable return queue', owner)
            return
        for item in queue:
            if not bank_state.single_return(item):
                add('unreadable queued item', owner)
                continue
            pending.append((key, owner, item, 'queued return'))

    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='vendor_fees'").fetchone():
        for owner, operation, kind, ref, amount, wallet in db.execute(
                'SELECT name, operation, kind, reference, amount, wallet FROM vendor_fees ORDER BY name'):
            valid = (_name(owner) and _ticket(dict(id=operation)) and _name(ref)
                     and kind in ('deed', 'shelf', 'stall', 'renew')
                     and _positive(amount) and _positive(wallet) and amount <= wallet)
            add('unconfirmed market fee' if valid else 'unreadable market fee', owner)

    meta = dict(db.execute("SELECT key, value_json FROM vendor_meta"))
    for key, raw in meta.items():
        if key in ('shelves', 'player_vendors'):
            continue
        try:
            value = decode(raw) if isinstance(raw, str) else None
            if (not isinstance(raw, str) or key == 'listings'
                    or (key == 'npc_quota' and not isinstance(value, dict))
                    or (key == 'payout_history' and not isinstance(value, list))
                    or (key in ('version', 'next_listing_id', 'next_vendor_id') and not _positive(value))):
                add('unreadable market metadata')
        except (ValueError, OverflowError, RecursionError):
            add('unreadable market metadata')
    for key in ('shelves', 'player_vendors'):
        if key not in meta and not meta and not listings:
            continue
        group = read(meta.get(key))
        if group is None:
            add('missing or unreadable ' + key)
            continue
        for vid, data in group.items():
            if key == 'player_vendors':
                count_links(data)
                holder(data, vid, True)
            elif isinstance(data, dict):
                for who, shelf in data.items():
                    holder(shelf, who, False)
            else:
                add('unreadable shelves')

    for vid, owner, item, kind in pending:
        lid = item.get('listing_id')
        if _name(lid) and references[lid] > 1:
            link = 'conflict'
        elif not _name(lid) or lid not in listings:
            link = 'unverified'
        else:
            row = listings[lid]
            matches = (row and row.get('status') == 'reclaimed'
                       and row.get('listing_id') == lid and row.get('vendor_id') == vid
                       and row.get('owner') == owner and row.get('owner_lower') == owner.lower()
                       and row.get('store_kind') == 'player_vendor' and row.get('resref') == item['resref']
                       and row.get('metadata', {}) == item.get('metadata', {}))
            link = 'matched' if matches else 'conflict'
        add(kind, owner)
        rows[-1]['listing'] = link
    return dict(entries=rows, note='Read only. Queued items are separate from uncertain deliveries. '
                'Current records cannot prove delivery, payment or complete history. '
                'Do not repeat any unconfirmed operation.')
