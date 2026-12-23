"""CRAFT-5: raid catalyst work orders and bio-chem consumables."""
from __future__ import annotations

import base64
import json
import time
from .. import mmo_economy as econ

from .catalog import (
    AUGMENT_ESSENCES,
    CHASSIS_FRAMES,
    CONSUMABLE_RECIPES,
    GADGET_CATALOG,
    IMPLANT_TIER_BASES,
    IMPRINTABLE_FEATS,
    MATERIAL_FAMILIES,
    MAX_OPEN_WORK_ORDERS_PER_PLAYER,
    MAX_TERMINAL_WORK_ORDERS,
    RAID_CATALYSTS,
    SUBCOMPONENT_RECIPES,
    TERMINAL_WORK_ORDER_RETENTION_SEC,
    VARIANT_SCHEMATICS,
    WORK_ORDER_CLAIM_TTL_SEC,
    WORK_ORDER_MAX_FEE,
    WORK_ORDER_MIN_FEE,
)
from .rules_cosmetics import resolve_cosmetic_variant
from .rules_implants import build_implant_properties
from .rules_quality import build_turn_condition


class WorkOrdersMixin:
    """CRAFT-5: raid catalyst work orders and bio-chem consumables."""

    # -----------------------------------------------------------------------
    # CRAFT-5: BoP Raid Catalyst Work Orders & Bio-Chem Consumable Sinks
    # -----------------------------------------------------------------------

    def prune_terminal_records_unlocked(
        self,
        now_ts: float | None = None,
        *,
        retention_sec: float = TERMINAL_WORK_ORDER_RETENTION_SEC,
        max_terminal: int = MAX_TERMINAL_WORK_ORDERS,
    ) -> int:
        """Prune aged/excess terminal work orders while preserving all `'open'` and `'claimed'` orders."""
        now = float(time.time() if now_ts is None else now_ts)
        orders = list(self.data.get('work_orders') or ())
        if not orders:
            return 0
        cutoff = max(0.0, float(retention_sec))
        cap = max(0, int(max_terminal))
        active_indices: set[int] = set()
        terminal_survivors: list[tuple[float, int]] = []
        for idx, order in enumerate(orders):
            if not isinstance(order, dict):
                continue
            if order.get('status') in ('open', 'claimed'):
                active_indices.add(idx)
                continue
            ts_val = float(order.get('completed_at') or order.get('cancelled_at') or order.get('created_at') or 0.0)
            if ts_val > 0.0 and (now - ts_val) >= cutoff:
                continue
            terminal_survivors.append((ts_val, idx))
        if len(terminal_survivors) > cap:
            terminal_survivors.sort(key=lambda row: (row[0], row[1]))
            terminal_survivors = terminal_survivors[-cap:] if cap > 0 else []
        keep_indices = active_indices | {idx for _ts_val, idx in terminal_survivors}
        removed = len(orders) - len(keep_indices)
        if removed > 0:
            self.data['work_orders'] = [orders[i] for i in range(len(orders)) if i in keep_indices]
        return removed

    def _reap_expired_work_orders_unlocked(self, now_ts: float | None = None) -> bool:
        now = float(time.time() if now_ts is None else now_ts)
        changed = False
        for order in self.data.get('work_orders') or ():
            if order.get('status') == 'claimed' and order.get('expires_at') is not None:
                if now >= float(order['expires_at']):
                    old_crafter = str(order.get('crafter') or '').lower()
                    if old_crafter and isinstance(self.sessions.get(old_crafter), dict):
                        if self.sessions[old_crafter].get('work_order_id') == order.get('order_id'):
                            self.sessions.pop(old_crafter, None)
                    order['status'] = 'open'
                    order['crafter'] = None
                    order['claimed_at'] = None
                    order['expires_at'] = None
                    changed = True
        if self.prune_terminal_records_unlocked(now) > 0:
            changed = True
        return changed

    def post_work_order(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        frame_key: str,
        catalyst_id: str,
        fee: int,
        *,
        essence_id: str | None = None,
        feat_key: str | None = None,
        cosmetic_id: str | None = None,
        custom_name: str | None = None,
        now_ts: float | None = None,
        implant_level: int = 1,
        augment_modules: list | None = None,
        wearer_level: int = 12,
        k2_available: bool = True,
        gadget_id: str | None = None,
    ) -> tuple[bool, str, dict | None]:
        if (blk := self._transit_blocked(daemon, pname, 'work order')) is not None:
            return False, blk[1], None
        fkey = str(frame_key or '').strip().lower()
        frame = CHASSIS_FRAMES.get(fkey)
        if frame is None:
            return False, f"{pname}: unknown chassis frame '{frame_key}'.", None
        gkey = ''
        if fkey == 'gadget':
            gkey = str(gadget_id or 'overload').strip().lower()
            gmeta = GADGET_CATALOG.get(gkey)
            if gmeta is None or int(gmeta.get('phase') or 1) != 1:
                return False, f"{pname}: invalid or inactive gadget '{gadget_id}'.", None
        imp_lvl = int(implant_level or 1)
        imp_mods: list = []
        if fkey == 'implant':
            if imp_lvl == 1 and str(cosmetic_id or '').strip().lower() in ('mk2', 'mk3'):
                imp_lvl = 2 if str(cosmetic_id).strip().lower() == 'mk2' else 3
            if imp_lvl not in IMPLANT_TIER_BASES:
                return False, f"{pname}: invalid implant level '{implant_level}' (expected 1, 2, or 3).", None
            imp_mods = list(augment_modules) if augment_modules is not None else [{'id': 'skill_chip', 'skill': 'treat_injury'}]
            ok_imp, err_imp, _ip, _iflags = build_implant_properties(
                imp_mods,
                level=wearer_level,
                implant_level=imp_lvl,
                k2_available=k2_available,
            )
            if not ok_imp:
                return False, f'{pname}: {err_imp}', None
            if not cosmetic_id:
                cosmetic_id = IMPLANT_TIER_BASES[imp_lvl]['cosmetic_id']
        ok_cos, err_cos, cos_meta = resolve_cosmetic_variant(fkey, cosmetic_id)
        if not ok_cos or cos_meta is None:
            return False, f'{pname}: {err_cos}', None
        cat = str(catalyst_id or '').strip().lower()
        cat_spec = RAID_CATALYSTS.get(cat)
        if cat_spec is None:
            return False, f"{pname}: unknown BoP Raid Catalyst '{catalyst_id}'.", None
        if fkey not in (cat_spec.get('families') or ()):
            return False, f"{pname}: {cat_spec['name']} cannot be used on '{fkey}' ({', '.join(cat_spec['families'])}).", None
        try:
            fee_amt = int(fee)
        except (TypeError, ValueError):
            return False, f"{pname}: commission fee must be an integer ({WORK_ORDER_MIN_FEE}..{WORK_ORDER_MAX_FEE}).", None
        if fee_amt < WORK_ORDER_MIN_FEE or fee_amt > WORK_ORDER_MAX_FEE:
            return False, f"{pname}: commission fee must be {WORK_ORDER_MIN_FEE}..{WORK_ORDER_MAX_FEE} cr.", None

        ess = (essence_id or '').strip().lower() or None
        if ess and ess not in AUGMENT_ESSENCES:
            return False, f"{pname}: unknown Augment Essence '{essence_id}'.", None
        fk = (feat_key or '').strip().lower() or None
        if fk and fk not in IMPRINTABLE_FEATS:
            return False, f"{pname}: unknown imprint feat '{feat_key}'.", None

        tref = econ._target_ref(guest_entry, pname)
        ts = float(time.time() if now_ts is None else now_ts)
        with self.lock:
            self._load_unlocked()
            self._reap_expired_work_orders_unlocked(ts)
            rec = self._ensure_crafter_unlocked(pname)
            active_mine = sum(
                1 for o in (self.data.get('work_orders') or ())
                if str(o.get('customer') or '').lower() == pname.lower()
                and o.get('status') in ('open', 'claimed')
            )
            if active_mine >= MAX_OPEN_WORK_ORDERS_PER_PLAYER:
                return False, f"{pname}: max {MAX_OPEN_WORK_ORDERS_PER_PLAYER} active Work Orders reached.", None
            if int(rec['catalysts'].get(cat) or 0) < 1:
                return False, f"{pname}: no BoP {cat_spec['name']} in stock.", None
            if ess and int(rec['essences'].get(ess) or 0) < 1:
                return False, f"{pname}: no {AUGMENT_ESSENCES[ess]['name']} in stock.", None

            if guest_entry is not None and daemon is not None:
                try:
                    credits, _ = econ.inspect_inventory(daemon, guest_entry, pname)
                except RuntimeError as err:
                    return False, f'{pname}: cannot verify credits ({err}).', None
                if credits < fee_amt:
                    return False, f'{pname}: need {fee_amt} cr commission fee (have {credits} cr).', None
                try:
                    daemon._sandbox_op('grant', tref, 0, -fee_amt, '-')
                except RuntimeError as err:
                    return False, f'{pname}: escrow credit debit failed ({err}).', None

            # Lock BoP Catalyst (+ optional essence) into work-order escrow
            rec['catalysts'][cat] = int(rec['catalysts'].get(cat) or 0) - 1
            if ess:
                rec['essences'][ess] = int(rec['essences'].get(ess) or 0) - 1
            oid = self._alloc_order_id_unlocked()
            order = {
                'order_id': oid,
                'customer': pname,
                'frame_key': fkey,
                'frame_name': frame['name'],
                'catalyst_id': cat,
                'essence_id': ess,
                'feat_key': fk,
                'cosmetic_id': cos_meta['cosmetic_id'],
                'implant_level': imp_lvl if fkey == 'implant' else 0,
                'augment_modules': imp_mods if fkey == 'implant' else [],
                'wearer_level': int(wearer_level or 12),
                'k2_available': bool(k2_available),
                'gadget_id': gkey if fkey == 'gadget' else '',
                'custom_name': str(custom_name or '').strip()[:56],
                'fee': fee_amt,
                'status': 'open',
                'crafter': None,
                'created_at': ts,
                'claimed_at': None,
                'expires_at': None,
                'craft_id': None,
            }
            self.data['work_orders'].append(order)
            try:
                self._save_unlocked()
            except Exception as err:
                # Full rollback on save failure
                rec['catalysts'][cat] = int(rec['catalysts'].get(cat) or 0) + 1
                if ess:
                    rec['essences'][ess] = int(rec['essences'].get(ess) or 0) + 1
                self.data['work_orders'] = [o for o in self.data['work_orders'] if o.get('order_id') != oid]
                if guest_entry is not None and daemon is not None:
                    try:
                        daemon._sandbox_op('grant', tref, 0, fee_amt, '-')
                    except RuntimeError:
                        pass
                return False, f'{pname}: failed saving Work Order ({err}).', None

        req_specs = ' / '.join(self._matching_specs_for_frame(fkey) or ['Specialist'])
        return True, (
            f"[WORK ORDER] {pname} posted {oid}: {frame['name']} + {cat_spec['name']} "
            f"({fee_amt} cr fee, requires {req_specs})."
        ), dict(order)

    def cancel_work_order(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        order_id: str,
    ) -> tuple[bool, str]:
        if (blk := self._transit_blocked(daemon, pname, 'work order')) is not None:
            return blk
        oid = str(order_id or '').strip().lower()
        tref = econ._target_ref(guest_entry, pname)
        with self.lock:
            self._load_unlocked()
            self._reap_expired_work_orders_unlocked()
            order = next((o for o in (self.data.get('work_orders') or ()) if str(o.get('order_id') or '').lower() == oid), None)
            if order is None:
                return False, f"{pname}: Work Order '{order_id}' not found."
            if str(order.get('customer') or '').lower() != pname.lower():
                return False, f"{pname}: only {order['customer']} can cancel {order['order_id']}."
            if order.get('status') != 'open':
                return False, f"{pname}: cannot cancel {order['order_id']} (status={order.get('status')})."

            rec = self._ensure_crafter_unlocked(pname)
            cat = order['catalyst_id']
            ess = order.get('essence_id')
            fee_amt = int(order['fee'])
            rec['catalysts'][cat] = int(rec['catalysts'].get(cat) or 0) + 1
            if ess:
                rec['essences'][ess] = int(rec['essences'].get(ess) or 0) + 1
            order['status'] = 'cancelled'
            order['cancelled_at'] = time.time()

            refunded_live = False
            if guest_entry is not None and daemon is not None:
                try:
                    daemon._sandbox_op('grant', tref, 0, fee_amt, '-')
                    refunded_live = True
                except RuntimeError:
                    refunded_live = False
            if not refunded_live:
                self.data['pending_payouts'][pname.lower()] = int(self.data['pending_payouts'].get(pname.lower()) or 0) + fee_amt
            self._save_unlocked()

        note = f'{fee_amt} cr refunded' if refunded_live or daemon is None else f'{fee_amt} cr queued in payouts'
        return True, f"[WORK ORDER] Cancelled {order['order_id']} — BoP {RAID_CATALYSTS[cat]['name']} & {note}."

    def list_work_orders(
        self,
        frame_key: str | None = None,
        *,
        include_claimed: bool = False,
        now_ts: float | None = None,
    ) -> list[dict]:
        fk = (frame_key or '').strip().lower() or None
        allowed_statuses = ('open', 'claimed') if include_claimed else ('open',)
        with self.lock:
            self._load_unlocked()
            if self._reap_expired_work_orders_unlocked(now_ts):
                self._save_unlocked()
            out = [
                dict(o) for o in (self.data.get('work_orders') or ())
                if o.get('status') in allowed_statuses and (fk is None or o.get('frame_key') == fk)
            ]
        return out

    def claim_work_order(
        self,
        pname: str,
        order_id: str,
        *,
        subcomponent_ids: tuple[str, str, str] | None = None,
        skills: dict[str, int] | None = None,
        seed: int | None = None,
        now_ts: float | None = None,
    ) -> tuple[bool, str, dict | None]:
        if (blk := self._transit_blocked(None, pname, 'work order')) is not None:
            return False, blk[1], None
        oid = str(order_id or '').strip().lower()
        ts = float(time.time() if now_ts is None else now_ts)
        with self.lock:
            self._load_unlocked()
            self._reap_expired_work_orders_unlocked(ts)
            if pname.lower() in self.sessions:
                return False, f'{pname}: finish or abort active synthesis before claiming another Work Order.', None
            order = next((o for o in (self.data.get('work_orders') or ()) if str(o.get('order_id') or '').lower() == oid), None)
            if order is None:
                return False, f"{pname}: Work Order '{order_id}' not found.", None
            if order.get('status') != 'open':
                return False, f"{pname}: Work Order {order['order_id']} is not open (status={order.get('status')}).", None
            if str(order.get('customer') or '').lower() == pname.lower():
                return False, f"{pname}: cannot claim your own BoP Work Order {order['order_id']}.", None

            fkey = order['frame_key']
            frame = CHASSIS_FRAMES[fkey]
            rec = self._ensure_crafter_unlocked(pname)
            if not self.has_specialization_for_frame(rec.get('specializations') or (), fkey):
                req_specs = ' or '.join(self._matching_specs_for_frame(fkey) or ['matching profession'])
                return False, f"{pname}: claiming {order['order_id']} ({frame['name']}) requires {req_specs} specialization.", None

            needed_kinds = frame['parts']
            picked: list[dict] = []
            if subcomponent_ids:
                if len(subcomponent_ids) != 3:
                    return False, f'{pname}: select exactly 3 sub-components.', None
                seen_ids = set()
                for idx, sid in enumerate(subcomponent_ids):
                    if sid in seen_ids:
                        return False, f'{pname}: duplicate sub-component {sid}.', None
                    seen_ids.add(sid)
                    sc = next((s for s in rec['subcomponents'] if s.get('sub_id') == sid), None)
                    if sc is None or sc.get('kind') != needed_kinds[idx]:
                        return False, f"{pname}: slot {idx + 1} requires '{needed_kinds[idx]}' sub-component.", None
                    picked.append(dict(sc))
            else:
                for kind in needed_kinds:
                    matches = sorted(
                        (s for s in rec['subcomponents'] if s.get('kind') == kind),
                        key=lambda s: int(s.get('quality') or 0),
                        reverse=True,
                    )
                    if not matches:
                        return False, f"{pname}: missing sub-component '{SUBCOMPONENT_RECIPES[kind]['name']}'.", None
                    picked.append(dict(matches[0]))

            cat = order['catalyst_id']
            avg_q = int(round(sum(int(sc.get('quality') or 400) for sc in picked) / 3.0))
            avg_stab = int(round(sum(int((sc.get('stats') or {}).get('stability', 500)) for sc in picked) / 3.0))
            variant_bonus = 0
            for vslug in rec.get('schematics') or ():
                vspec = VARIANT_SCHEMATICS.get(vslug)
                if vspec and vspec['family'] == fkey:
                    variant_bonus = max(variant_bonus, int(vspec['bonus_q']))
            avg_q = min(1000, avg_q + int(RAID_CATALYSTS[cat]['quality_bonus']) + variant_bonus)
            start_stab = min(78, max(36, min(68, 34 + avg_stab // 30)) + 10)
            start_q = min(940, max(250, min(920, int(avg_q * 0.72))) + 80)
            s_seed = int(seed if seed is not None else int(ts * 1000) % 1_000_000)

            order['status'] = 'claimed'
            order['crafter'] = pname
            order['claimed_at'] = ts
            order['expires_at'] = ts + WORK_ORDER_CLAIM_TTL_SEC
            self._save_unlocked()

            sess = {
                'player': pname,
                'work_order_id': order['order_id'],
                'order_customer': order['customer'],
                'order_fee': int(order['fee']),
                'frame_key': fkey,
                'frame_name': frame['name'],
                'sub_ids': [sc['sub_id'] for sc in picked],
                'subcomponents': picked,
                'catalyst_id': cat,
                'essence_id': order.get('essence_id'),
                'feat_key': order.get('feat_key'),
                'cosmetic_id': order.get('cosmetic_id') or '',
                'implant_level': int(order.get('implant_level') or (1 if fkey == 'implant' else 0)),
                'augment_modules': list(order.get('augment_modules') or ()) if fkey == 'implant' else [],
                'wearer_level': int(order.get('wearer_level') or 12),
                'k2_available': bool(order.get('k2_available', True)),
                'gadget_id': str(order.get('gadget_id') or ''),
                'custom_name': str(order.get('custom_name') or '').strip()[:56],
                'skills': dict(skills or {'repair': 5, 'computer_use': 5, 'treat_injury': 4, 'demolitions': 4, 'awareness': 4}),
                'seed': s_seed,
                'turn': 1,
                'max_turns': 8,
                'progress': 0,
                'quality': start_q,
                'stability': start_stab,
                'stabilize_left': 2,
                'condition': build_turn_condition(s_seed, 1),
                'finished': False,
                'outcome': '',
                'corrupt_bonus_applied': False,
                'specialist': True,
                'started_at': round(ts, 2),
                'updated_at': round(ts, 2),
                'last_log': (
                    f"Claimed {order['order_id']} for {order['customer']} ({RAID_CATALYSTS[cat]['name']}, "
                    f"Start Q{start_q}, Stab {start_stab})."
                ),
            }
            self.sessions[pname.lower()] = sess
            return True, sess['last_log'], sess

    def collect_work_order_rewards(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
    ) -> tuple[bool, str]:
        if (blk := self._transit_blocked(daemon, pname, 'work order')) is not None:
            return blk
        pkey = pname.lower()
        tref = econ._target_ref(guest_entry, pname)
        delivered_names: list[str] = []
        paid_credits = 0
        errors: list[str] = []

        with self.lock:
            self._load_unlocked()
            pending_items = list(self.data.get('pending_deliveries', {}).get(pkey) or [])
            payout = int(self.data.get('pending_payouts', {}).get(pkey) or 0)
            if not pending_items and payout <= 0:
                return False, f"{pname}: no pending Work Order items or payouts to collect."

            # Debit & persist BEFORE granting so concurrent calls or mid-grant crashes cannot double-payout.
            if pending_items:
                self.data['pending_deliveries'].pop(pkey, None)
            if payout > 0:
                self.data['pending_payouts'].pop(pkey, None)
            try:
                self._save_unlocked()
            except Exception as err:
                if pending_items:
                    self.data['pending_deliveries'][pkey] = pending_items
                if payout > 0:
                    self.data['pending_payouts'][pkey] = payout
                return False, f"{pname}: failed committing work-order state ({err})."

            remaining_items: list[dict] = []
            for idx, spec in enumerate(pending_items):
                if daemon is not None:
                    b64 = base64.b64encode(json.dumps(spec, separators=(',', ':')).encode('utf-8')).decode('ascii')
                    try:
                        fres = daemon._sandbox_op('forge_item', tref, b64)
                        if isinstance(fres, dict) and fres.get('ok'):
                            delivered_names.append(str(spec.get('name') or spec.get('craft_id') or 'Commission Gear'))
                            continue
                    except RuntimeError as err:
                        errors.append(str(err))
                remaining_items = pending_items[idx:]
                break

            failed_payout = 0
            if payout > 0:
                if guest_entry is not None and daemon is not None:
                    try:
                        daemon._sandbox_op('grant', tref, 0, payout, '-')
                        paid_credits = payout
                    except RuntimeError as err:
                        errors.append(str(err))
                        failed_payout = payout
                else:
                    paid_credits = payout

            if remaining_items or failed_payout > 0:
                if remaining_items:
                    cur_rem = list(self.data.get('pending_deliveries', {}).get(pkey) or [])
                    self.data['pending_deliveries'][pkey] = remaining_items + cur_rem
                if failed_payout > 0:
                    cur_pay = int(self.data.get('pending_payouts', {}).get(pkey) or 0)
                    self.data['pending_payouts'][pkey] = cur_pay + failed_payout
                self._save_unlocked()

        if not delivered_names and paid_credits <= 0:
            if errors:
                return False, f"{pname}: collection failed ({errors[0]})."
            return False, f"{pname}: no pending Work Order items or payouts to collect."
        parts = []
        if delivered_names:
            parts.append(f"received {len(delivered_names)} commissioned item(s): {', '.join(delivered_names)}")
        if paid_credits > 0:
            parts.append(f"collected {paid_credits} cr commission fee")
        return True, f"[WORK ORDER] {pname}: " + ' & '.join(parts) + '.'

    def craft_consumable(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        recipe_key: str,
    ) -> tuple[bool, str, dict | None]:
        if (blk := self._transit_blocked(daemon, pname, 'crafting')) is not None:
            return False, blk[1], None
        rkey = str(recipe_key or '').strip().lower()
        spec = CONSUMABLE_RECIPES.get(rkey)
        if spec is None:
            return False, f"{pname}: unknown consumable recipe '{recipe_key}'.", None

        fee = int(spec['craft_cost'])
        gid = getattr(getattr(daemon, 'zone', None), 'game_id', 'k1') or 'k1'
        resref = spec['k2_resref'] if gid == 'k2' else spec['k1_resref']
        tref = econ._target_ref(guest_entry, pname)

        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            specs = list(rec.get('specializations') or ())
            if spec.get('biochem_only') and 'biochem' not in specs:
                return False, f"{pname}: '{spec['name']}' (Tier 2) requires Biochem specialization (learn it at a workbench).", None

            chosen_deducts: list[tuple[dict, int]] = []
            stab_sum = 0.0
            total_units = 0
            for fam, need in spec['inputs'].items():
                matching = sorted(
                    (l for l in rec['materials'] if l.get('family') == fam and int(l.get('qty') or 0) > 0),
                    key=lambda l: int((l.get('stats') or {}).get('stability', 500)),
                    reverse=True,
                )
                have = sum(int(l.get('qty') or 0) for l in matching)
                if have < need:
                    return False, f"{pname}: need {need}x {MATERIAL_FAMILIES[fam]['short']} for {spec['name']} (have {have}).", None
                rem = need
                for lot in matching:
                    if rem <= 0:
                        break
                    take = min(int(lot['qty']), rem)
                    chosen_deducts.append((lot, take))
                    stab_sum += float((lot.get('stats') or {}).get('stability', 500)) * take
                    total_units += take
                    rem -= take

            avg_stab = stab_sum / max(1, total_units)
            bonus_qty = 1 if ('biochem' in specs or avg_stab >= 780) else 0
            out_qty = min(int(spec['base_qty']) + 1, int(spec['base_qty']) + bonus_qty)

            prev_materials = [dict(l) for l in rec['materials']]
            if guest_entry is not None and daemon is not None:
                try:
                    credits, _ = econ.inspect_inventory(daemon, guest_entry, pname)
                except RuntimeError as err:
                    return False, f'{pname}: cannot verify wallet ({err}).', None
                if credits < fee:
                    return False, f"{pname}: need {fee} cr to synthesize {spec['name']} (have {credits} cr).", None
                try:
                    daemon._sandbox_op('grant', tref, 0, -fee, '-')
                except RuntimeError as err:
                    return False, f'{pname}: credit deduction failed ({err}).', None

            for lot, take in chosen_deducts:
                lot['qty'] = int(lot['qty']) - take
            rec['materials'] = [l for l in rec['materials'] if int(l.get('qty') or 0) > 0]
            try:
                self._save_unlocked()
            except Exception as err:
                rec['materials'] = prev_materials
                if guest_entry is not None and daemon is not None:
                    try:
                        daemon._sandbox_op('grant', tref, 0, fee, '-')
                    except RuntimeError:
                        pass
                return False, f'{pname}: failed saving consumable state ({err}).', None

            if guest_entry is not None and daemon is not None:
                granted: list = []
                grant_err: str | None = None
                try:
                    gres = daemon._sandbox_op('grant', tref, 0, 0, ','.join([resref] * out_qty))
                    granted = list((gres or {}).get('items') or ())
                    if len(granted) < out_qty:
                        grant_err = f'granted {len(granted)}/{out_qty} units'
                except RuntimeError as err:
                    grant_err = str(err)
                if grant_err is not None:
                    if granted:
                        try:
                            daemon._sandbox_op('take_item', tref, resref, len(granted))
                        except RuntimeError:
                            pass
                    rec['materials'] = prev_materials
                    try:
                        self._save_unlocked()
                    except Exception:
                        pass
                    try:
                        daemon._sandbox_op('grant', tref, 0, fee, '-')
                    except RuntimeError:
                        pass
                    return False, f'{pname}: consumable grant failed ({grant_err}) — credits & materials preserved.', None

        return True, f"[BIOCHEM] {pname} synthesized {out_qty}x {spec['name']} ({resref}) for {fee} cr!", {
            'recipe': rkey,
            'resref': resref,
            'qty': out_qty,
            'craft_cost': fee,
        }
