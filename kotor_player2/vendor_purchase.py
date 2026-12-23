"""MARKET-1/2 settlement under the vendor manager's shared lock.

A listing is reserved before touching the engine. Only a receipt committed
with the buyer's vault may credit a seller. Never replay engine operations
after a crash: an unconfirmed reservation needs reconciliation.
"""
from contextlib import nullcontext
import sqlite3
from uuid import uuid4

from . import vendor_credits, vendor_delivery, vendor_recovery
from .cluster_store import transaction_held
from .crafting_storage import CraftingConflict
from .mmo_server import admission

# Native grant clamps to kMaxGuestCredits in coopfree.cpp.
MAX_GUEST_CREDITS = 10_000_000


def _observe(daemon, buyer, target, listing, *, held_lock=None):
    view = vendor_credits.inventory(daemon, target, buyer)
    if view.get('vendorItem') is not True or not isinstance(view.get('items'), list):
        raise ValueError('No vendor delivery support')
    meta = listing.get('metadata') or {}
    kind = meta.get('craft_kind')
    if kind in ('subcomponent', 'essence', 'schematic'):
        mgr = daemon.craft_mgr
        with (nullcontext() if held_lock is mgr.lock else mgr.lock):
            mgr._load_unlocked()
            player = mgr._ensure_crafter_unlocked(buyer)
            if kind == 'subcomponent':
                key = meta['subcomponent']['sub_id']
                count = sum(x.get('sub_id') == key for x in player['subcomponents'])
            elif kind == 'essence':
                count = player['essences'].get(meta['essence_id'], 0)
            else:
                count = player['schematic_scrolls'].get(meta['blueprint_id'], 0)
    else:
        craft = meta['craft_id'] if kind == 'forged' else ''
        count = sum(int(item.get('stack', 1)) for item in view['items']
                    if item['resref'].lower() == listing['resref'].lower()
                    and (item.get('craftId') or '') == craft)
    return view['credits'], count, view['vendorCredits']


def _export(daemon, buyer):
    if admission.service_blocked(daemon, buyer):
        raise ValueError('Character in gateway transit')
    if not daemon.config.authoritative_vault:
        return None
    response = daemon._sandbox_op('vault_export', buyer)
    rows = response.get('players') or ()
    if response.get('ok') is not True or len(rows) != 1 or rows[0].get('name') != buyer:
        raise ValueError('No unique buyer snapshot')
    token, payload = str(rows[0]['token']), rows[0]['b64']
    if not token.isdecimal() or not 0 < int(token) < 2**64 or not isinstance(payload, str) or not payload.strip():
        raise ValueError('Incomplete buyer snapshot')
    return token, payload


def _notify_vault_persisted(daemon, name):
    on_persisted = getattr(daemon, '_on_vault_persisted', None)
    if callable(on_persisted):
        try:
            on_persisted([name])
        except Exception:
            pass


def _transaction(manager):
    store = manager.cluster_store
    return store.transaction_unlocked() if store.lock is manager.lock else store.transaction()


def save_listing(manager, daemon, seller):
    if admission.service_blocked(daemon, seller):
        raise ValueError('Character in gateway transit')
    # A restart immediately after consignment must not restore the seller's old backpack.
    snapshot = _export(daemon, seller)
    with _transaction(manager):
        if snapshot:
            manager.cluster_store.save_player_vault_unlocked(seller, *snapshot)
        manager._save_unlocked()
    if snapshot and seller in daemon.players:
        daemon.players[seller].update(owner_token=snapshot[0], vault_b64=snapshot[1])
    if snapshot:
        _notify_vault_persisted(daemon, seller)


def _record(manager, daemon, row, status, snapshot):
    buyer = row['purchase']['buyer']
    with _transaction(manager) as conn:
        # Compare under BEGIN IMMEDIATE. Independent managers may have read the same stock.
        current = manager._load_unlocked(recover=False)['listings'].get(row['listing_id'])
        if not current:
            raise ValueError('Missing listing')
        if status == 'purchase_pending':
            if current['status'] != 'listed' or any(current.get(k) != v for k, v in row.items() if k != 'purchase'):
                raise ValueError('Listing changed')
        elif current['status'] != 'purchase_pending' or current['purchase']['id'] != row['purchase']['id']:
            raise ValueError('Reservation changed')
        row['status'] = status
        manager.data['listings'][row['listing_id']] = row
        if snapshot:
            manager.cluster_store.save_player_vault_unlocked(buyer, *snapshot)
            if status == 'purchase_pending':
                vendor_recovery.arm(conn, daemon, manager, buyer, 'purchase', row['listing_id'], row, snapshot)
        manager._save_unlocked()
    if snapshot and buyer in daemon.players:
        daemon.players[buyer].update(owner_token=snapshot[0], vault_b64=snapshot[1])
    if snapshot:
        _notify_vault_persisted(daemon, buyer)


def settle_deliveries(manager, daemon=None):
    """The sale and accrued balance are a single SQLite commit. Never repeat a sold row."""
    if not any(isinstance(r, dict) and r.get('status') == 'delivered'
               for r in manager.data['listings'].values()):
        return
    try:
        with _transaction(manager):
            manager._load_unlocked(recover=False)
            settled_forged = _credit_sellers(manager)
    except Exception:
        manager._load_unlocked(recover=False)
        raise
    if settled_forged and not transaction_held(manager.cluster_store.lock):
        dm = daemon
        if dm is None:
            ref = getattr(manager, '_daemon', None)
            dm = ref() if callable(ref) else ref
        cmgr = getattr(dm, 'craft_mgr', None)
        if cmgr is not None:
            log = getattr(dm, '_log_admin', None)
            for lid_f, craft_id, buyer_f in settled_forged:
                try:
                    cmgr.transfer_forged_ownership(
                        craft_id, buyer_f, lock_held=(manager.lock is cmgr.lock)
                    )
                except (OSError, sqlite3.Error, CraftingConflict) as err:
                    if log:
                        log(f'[VENDOR] {lid_f} forged owner transfer {craft_id}->{buyer_f} failed ({type(err).__name__})')


def _credit_sellers(manager):
    changed = False
    settled_forged: list[tuple[str, str, str]] = []
    for row in manager.data['listings'].values():
        if not isinstance(row, dict) or row.get('status') != 'delivered':
            continue
        receipt = row['purchase']
        vid = row['vendor_id']
        if row['store_kind'] == 'player_vendor':
            holder = manager.data['player_vendors'].get(vid)
            if not holder or holder.get('owner', '').lower() != row['owner_lower']:
                continue
        else:
            shelves = manager.data['shelves'].setdefault(vid, {})
            holder = shelves.setdefault(row['owner_lower'], dict(
                owner=row['owner'], slots=receipt['slots'], rented_at=receipt['at'],
                expires_at=receipt['at'], accrued_credits=0))
        net = receipt['price'] - receipt['fee']
        holder['accrued_credits'] = int(holder.get('accrued_credits') or 0) + net
        row.update(status='sold_player', buyer_label=receipt['buyer'] + ' (Player)',
                   commission_paid=receipt['fee'], net_payout=net, sold_at=receipt['at'])
        meta = row.get('metadata') or {}
        if meta.get('craft_kind') == 'forged':
            fcid = str(meta.get('craft_id') or '').strip()
            if fcid:
                settled_forged.append((str(row.get('listing_id') or ''), fcid, str(receipt['buyer'])))
        changed = True
    if changed:
        manager._save_unlocked()
    return settled_forged


def _relist(manager, daemon, row, before, outcome):
    after = _export(daemon, row['purchase']['buyer'])
    if before and (not after or after[0] != before[0]):
        raise ValueError('Buyer identity changed')
    row['purchase']['outcome'] = outcome
    _record(manager, daemon, row, 'listed', after)


def pay_seller(manager, daemon, holder, speaker, target, accrued, vid, display, ts):
    if admission.service_blocked(daemon, speaker):
        return False, f'{speaker}: hyperspace transit in progress - vendor services unavailable until arrival.'
    try:
        wallet, previous = vendor_credits.wallet(daemon, target, speaker)
        before = _export(daemon, speaker)
    except Exception:
        return False, f'{speaker}: cannot verify wallet. Credits remain on {display}.'

    room = MAX_GUEST_CREDITS - wallet
    if wallet < 0 or room <= 0 or (room < accrued <= MAX_GUEST_CREDITS):
        return False, f'{speaker}: make room in your wallet. {accrued} cr remain on {display}.'
    # Only earnings too large for even an empty wallet need installments.
    amount = min(accrued, room)

    def current_holder():
        state = manager._load_unlocked(recover=False)
        if vid in state['player_vendors']:
            return state['player_vendors'][vid]
        return state['shelves'][vid][speaker.lower()]

    receipt = dict(id=uuid4().hex, amount=amount, wallet=wallet, at=ts)
    try:
        with _transaction(manager) as conn:
            current = current_holder()
            if current != holder or current.get('pending_payout'):
                return False, f'{speaker}: balance changed. Refresh the ledger.'
            current.update(accrued_credits=accrued - amount, pending_payout=receipt)
            if before:
                manager.cluster_store.save_player_vault_unlocked(speaker, *before)
                kind = 'stall' if vid in manager.data['player_vendors'] else 'shelf'
                vendor_recovery.arm(conn, daemon, manager, speaker, kind, vid, receipt, before)
            manager._save_unlocked()
        if before and speaker in daemon.players:
            daemon.players[speaker].update(owner_token=before[0], vault_b64=before[1])
        if before:
            _notify_vault_persisted(daemon, speaker)
        applied = vendor_credits.apply(daemon, target, speaker, previous, receipt['id'], wallet, amount)
        snapshot = _export(daemon, speaker)
        if snapshot and snapshot[0] != before[0]:
            raise ValueError('Seller identity changed')
        with _transaction(manager):
            current = current_holder()
            if current.get('pending_payout') != receipt:
                return False, f'{speaker}: payout needs review on {display}.'
            current.pop('pending_payout')
            if not applied:
                current['accrued_credits'] += amount
            else:
                history = manager.data['payout_history']
                history.append(dict(vendor_id=vid, vendor_name=display, owner=speaker, amount=amount,
                                    collected_at=ts, payout_id=receipt['id']))
                manager.data['payout_history'] = history[-200:]
            if snapshot:
                manager.cluster_store.save_player_vault_unlocked(speaker, *snapshot)
            manager._save_unlocked()
        if snapshot and speaker in daemon.players:
            daemon.players[speaker].update(owner_token=snapshot[0], vault_b64=snapshot[1])
        if snapshot:
            _notify_vault_persisted(daemon, speaker)
    except Exception:
        manager._load_unlocked(recover=False)
        return False, f'{speaker}: payout needs review on {display}.'
    finally:
        vendor_recovery.observe_exit(daemon, manager, receipt['id'])
    if not applied:
        return False, f'{speaker}: payout failed. Credits preserved on {display}.'
    return amount, ''


def _deliver_once(manager, daemon, row, buyer, target, before, count, deliver):
    # Crafting uses the same store. A failed receipt must roll its locker change back too.
    locker = (row.get('metadata') or {}).get('craft_kind') in ('subcomponent', 'essence', 'schematic')
    with _transaction(manager) if locker else nullcontext():
        if locker:
            applied, _ = deliver(daemon, buyer, target, row['resref'], row.get('metadata'))
        else:
            item = vendor_delivery.deliver(daemon, target, row)
            applied = item['applied']
        _, observed, debit = _observe(daemon, buyer, target, row, held_lock=manager.lock)
        vendor_delivery.confirmed_debit(debit, row['purchase'])
        if not locker and debit.get('item') != item:
            raise ValueError('Item receipt changed during settlement')
        if observed != count + int(applied):
            raise ValueError('Delivery and inventory disagree')
        if not applied:
            return False
        after = _export(daemon, buyer)
        if before and (after[0] != before[0] or after[1] == before[1]):
            raise ValueError('Buyer vault did not confirm a change')
        row['purchase']['outcome'] = 'delivered'
        try:
            _record(manager, daemon, row, 'delivered', after)
        except (OSError, sqlite3.OperationalError):
            # Only retry the SQLite write, never the engine action.
            _record(manager, daemon, row, 'delivered', after)
    return True


def purchase(manager, daemon, row, buyer, target, price, fee, pct, ts, slots, deliver):
    if admission.service_blocked(daemon, buyer):
        return False, f'{buyer}: hyperspace transit in progress - vendor services unavailable until arrival.'
    lid = row['listing_id']
    kind = (row.get('metadata') or {}).get('craft_kind')
    if kind in ('subcomponent', 'essence', 'schematic'):
        if getattr(getattr(daemon, 'craft_mgr', None), 'cluster_store', None) is not manager.cluster_store:
            return False, f'{buyer}: crafting storage unavailable. No payment attempted.'
    try:
        wallet, count, previous = _observe(daemon, buyer, target, row, held_lock=manager.lock)
        if wallet < price:
            return False, f"{buyer}: need {price} cr for {row['name']} (you have {wallet} cr)."
        before = _export(daemon, buyer)
    except Exception:
        return False, f'{buyer}: cannot confirm your wallet or character. No payment attempted.'

    receipt = dict(id=uuid4().hex, refund_id=uuid4().hex, buyer=buyer, at=ts, price=price, fee=fee,
                   slots=slots, wallet=wallet, quantity=count, previous=previous.get('id', '-'))
    row['purchase'] = receipt
    try:
        _record(manager, daemon, row, 'purchase_pending', before)
    except Exception:
        manager._load_unlocked(recover=False)
        return False, f'{buyer}: cannot reserve {lid}. No payment attempted.'

    pending = f'{buyer}: purchase {lid} needs review. The listing is on hold.'
    try:
        if not vendor_credits.apply(daemon, target, buyer, previous, receipt['id'], wallet, -price):
            _relist(manager, daemon, row, before, 'declined')
            return False, f'{buyer}: payment failed. No credits deducted.'
        if _observe(daemon, buyer, target, row, held_lock=manager.lock)[1] != count:
            return False, pending

        try:
            delivered = _deliver_once(manager, daemon, row, buyer, target, before, count, deliver)
        except Exception:
            # Only the SQLite locker shares our rollback. An unconfirmed native
            # item might have been consumed already, even with an unchanged count.
            if kind not in ('subcomponent', 'essence', 'schematic'):
                raise
            manager._load_unlocked(recover=False)
            if manager.data['listings'][lid]['status'] != 'purchase_pending':
                raise
            delivered = False
        if not delivered:
            current, observed, debit = _observe(daemon, buyer, target, row, held_lock=manager.lock)
            vendor_delivery.confirmed_debit(debit, receipt)
            if observed != count:
                return False, pending
            if kind not in ('subcomponent', 'essence', 'schematic'):
                expected_kind = 'forge_item' if kind == 'forged' else 'grant'
                if debit.get('item') != dict(kind=expected_kind, applied=False):
                    return False, pending
            if not vendor_credits.apply(daemon, target, buyer, debit, receipt['refund_id'], current, price):
                return False, pending
            _relist(manager, daemon, row, before, 'refunded')
            return False, f'{buyer}: delivery failed — refunded {price} cr.'
        settle_deliveries(manager, daemon=daemon)
    except Exception as err:
        manager._load_unlocked(recover=False)
        log = getattr(daemon, '_log_admin', None)
        if log:
            log(f'[VENDOR] {lid} {receipt["id"]} requires reconciliation ({type(err).__name__})')
        return False, pending
    finally:
        vendor_recovery.observe_exit(daemon, manager, receipt['id'])
    if manager.data['listings'][lid]['status'] != 'sold_player':
        return False, pending
    return True, (f"[VENDOR] {buyer} bought {row['name']} from {row['owner']} for {price} cr "
                  f"({pct}% tax={fee} cr, owner payout queued: {price - fee} cr).")
