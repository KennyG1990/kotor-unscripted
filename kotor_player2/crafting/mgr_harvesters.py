"""CRAFT-7: deployable planetary extraction harvesters."""
from __future__ import annotations

import json
import math
import time
from .. import conquest as conquest_mod
from .. import factions as factions_mod
from .. import mmo_economy as econ
from ..mmo_server import travel_profiles, vaults

from . import orbital_refuel
from .catalog import (
    AXES,
    FRONTIER_HARVEST_ZONES,
    HARVESTER_BASE_YIELD,
    HARVESTER_CYCLE_SEC,
    HARVESTER_DRY_REAP_SEC,
    HARVESTER_FUEL_CYCLES,
    HARVESTER_HOPPER_CAP,
    HARVESTER_MIN_SEPARATION_M,
    MATERIAL_FAMILIES,
    MAX_HARVESTERS_PER_ACCOUNT,
    MAX_HARVESTERS_PER_SHARD,
    MAX_MATERIAL_LOTS,
)
from .rules_quality import (
    _quantized_bucket,
    current_epoch_index,
    harvester_deed_cost_for,
    harvester_fuel_cost_for,
    roll_planet_survey,
)


def sync_zone_harvesters(*args, **kwargs):
    """Lives in world.py, which imports this package's manager, so it is looked up when called."""
    from .world import sync_zone_harvesters as real
    return real(*args, **kwargs)


class HarvestersMixin:
    """CRAFT-7: deployable planetary extraction harvesters."""

    # -----------------------------------------------------------------------
    # CRAFT-7: Deployable Planetary Extraction Harvesters
    # -----------------------------------------------------------------------

    @staticmethod
    def _merge_lot_list_unlocked(
        lots: list[dict],
        family: str,
        planet: str,
        stats: dict[str, int],
        qty: int,
        *,
        max_lots: int | None = None,
    ) -> tuple[bool, str]:
        fam = str(family or '').strip().lower()
        if fam not in MATERIAL_FAMILIES:
            return False, f"Unknown material family '{family}'."
        amount = max(1, int(qty))
        bucket = _quantized_bucket(stats)
        clean_stats = {a: max(1, min(1000, int(stats.get(a, 500)))) for a in AXES}
        for lot in lots:
            if lot.get('family') == fam and lot.get('planet') == planet and lot.get('bucket') == bucket:
                old_q = max(1, int(lot.get('qty') or 1))
                new_q = old_q + amount
                old_s = lot.get('stats') or clean_stats
                lot['stats'] = {
                    a: max(1, min(1000, int(round((int(old_s.get(a, 500)) * old_q + clean_stats[a] * amount) / new_q))))
                    for a in AXES
                }
                lot['qty'] = new_q
                return True, f"{MATERIAL_FAMILIES[fam]['short']} ({planet} {bucket}) x{new_q}"
        if max_lots is not None and len(lots) >= int(max_lots):
            return False, f'material bag full (max {int(max_lots)} distinct lots).'
        lot_id = f'{fam[:2]}_{planet[:3].lower()}_{bucket}'
        lots.append({
            'lot_id': lot_id,
            'family': fam,
            'planet': planet,
            'bucket': bucket,
            'stats': clean_stats,
            'qty': amount,
        })
        return True, f"{MATERIAL_FAMILIES[fam]['short']} ({planet} Q{sum(clean_stats.values()) // 4}) x{amount}"

    def list_harvesters(self, owner: str | None = None, zone_id: str | None = None) -> list[dict]:
        olow = str(owner or '').strip().lower()
        zlow = str(zone_id or '').strip().lower()
        with self.lock:
            self._load_unlocked()
            out = []
            for h in self.data.get('harvesters') or ():
                if not isinstance(h, dict):
                    continue
                if olow and str(h.get('owner') or '').lower() != olow:
                    continue
                if zlow and str(h.get('zone_id') or '').lower() != zlow:
                    continue
                out.append(dict(h))
            return out

    def buy_harvester_deed(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        qty: int = 1,
    ) -> tuple[bool, str]:
        if (blk := self._transit_blocked(daemon, pname, 'harvester')) is not None:
            return blk
        amount = max(1, min(4, int(qty or 1)))
        v_mult = econ._daemon_price_multiplier(daemon)
        cost = harvester_deed_cost_for(v_mult) * amount
        tref = econ._target_ref(guest_entry, pname)

        if guest_entry is not None and daemon is not None:
            try:
                credits, _ = econ.inspect_inventory(daemon, guest_entry, pname)
            except RuntimeError as err:
                return False, f'{pname}: cannot verify wallet ({err}).'
            if credits < cost:
                return False, f'[HARVESTER] {pname}: need {cost} cr for {amount}x Harvester Deed (have {credits} cr).'
            try:
                daemon._sandbox_op('grant', tref, 0, -cost, '-')
            except RuntimeError as err:
                return False, f'[HARVESTER] {pname}: credit payment failed ({err}).'

        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            rec['harvester_deeds'] = int(rec.get('harvester_deeds') or 0) + amount
            try:
                self._save_unlocked()
            except Exception as err:
                if guest_entry is not None and daemon is not None:
                    try:
                        daemon._sandbox_op('grant', tref, 0, cost, '-')
                    except RuntimeError:
                        pass
                return False, f'[HARVESTER] {pname}: failed saving Harvester Deed ({err}).'
            held = int(rec['harvester_deeds'])
        return True, f"[HARVESTER] {pname} purchased Harvester Deed x{amount} (-{cost} cr; holding {held})."

    @staticmethod
    def _is_frontier_harvester_zone(daemon) -> tuple[bool, str]:
        zone = getattr(daemon, 'zone', None)
        if zone is None:
            return False, 'No active zone.'
        zid = str(getattr(zone, 'zone_id', '') or '').strip().lower()
        kind = str(getattr(zone, 'kind', '') or '').strip().lower()
        if zid == 'ebon_hawk' or bool(getattr(zone, 'is_safe_zone', False)):
            return False, f"{getattr(zone, 'label', zid)} is a safe sanctuary/ship zone — harvesters deploy only in frontier wilds."
        if kind in ('hub', 'hq', 'sanctuary', 'cantina', 'flashpoint', 'raid'):
            return False, f"{getattr(zone, 'label', zid)} ({kind}) does not permit orbital harvester drops."
        return True, ''

    def deploy_harvester(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        family: str = '',
        *,
        now_ts: float | None = None,
        pos: tuple[float, float, float] | None = None,
    ) -> tuple[bool, str, dict | None]:
        if (blk := self._transit_blocked(daemon, pname, 'harvester')) is not None:
            return False, blk[1], None
        ok_z, reason_z = self._is_frontier_harvester_zone(daemon)
        if not ok_z:
            return False, f"[HARVESTER] {pname}: {reason_z}", None

        ts = float(time.time() if now_ts is None else now_ts)
        zone = daemon.zone
        zid = str(zone.zone_id).strip().lower()
        planet = str(getattr(zone, 'planet', 'Dantooine') or 'Dantooine')
        valid_fams = FRONTIER_HARVEST_ZONES.get(zid) or ('ore', 'crystal')
        req_fam = str(family or '').strip().lower()
        if not req_fam:
            req_fam = valid_fams[0]
        if req_fam not in valid_fams:
            return (
                False,
                f"[HARVESTER] {pname}: '{req_fam}' veins are absent in {zone.label}. Valid here: {', '.join(valid_fams)}.",
                None,
            )

        gpos = pos or ((guest_entry or {}).get('guest') or {}).get('position') or (getattr(daemon, 'districts', None) or {}).get('hub_plaza') or (0.0, 0.0, 0.0)
        bx, by = float(gpos[0]), float(gpos[1])
        bz = float(gpos[2]) if len(gpos) >= 3 else 0.0

        avoid_pts: list[tuple[float, float]] = []
        for dpt in (getattr(daemon, 'districts', None) or {}).values():
            if isinstance(dpt, (list, tuple)) and len(dpt) >= 2:
                avoid_pts.append((float(dpt[0]), float(dpt[1])))
        for trec in (getattr(daemon, 'terminals', None) or {}).values():
            tpos = trec.get('pos') if isinstance(trec, dict) else None
            if isinstance(tpos, (list, tuple)) and len(tpos) >= 2:
                avoid_pts.append((float(tpos[0]), float(tpos[1])))

        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            if int(rec.get('harvester_deeds') or 0) < 1:
                return False, f"[HARVESTER] {pname}: no Harvester Deeds held.", None

            harvs = self.data['harvesters']
            owned = [h for h in harvs if str(h.get('owner') or '').lower() == pname.lower()]
            if len(owned) >= MAX_HARVESTERS_PER_ACCOUNT:
                return False, f"[HARVESTER] {pname}: account cap reached ({len(owned)}/{MAX_HARVESTERS_PER_ACCOUNT} active harvesters).", None
            in_shard = [h for h in harvs if str(h.get('zone_id') or '').lower() == zid]
            if len(in_shard) >= MAX_HARVESTERS_PER_SHARD:
                return False, f"[HARVESTER] {zone.label}: shard cap reached ({len(in_shard)}/{MAX_HARVESTERS_PER_SHARD} harvesters).", None

            for h in in_shard:
                hpos = h.get('pos')
                if isinstance(hpos, (list, tuple)) and len(hpos) >= 2:
                    avoid_pts.append((float(hpos[0]), float(hpos[1])))

            chosen_pos = None
            candidates = (
                ((0.0, 0.0),)
                if pos is not None
                else ((1.8, 1.4), (-2.2, 1.8), (2.6, -2.0), (-2.6, -2.2), (3.8, 0.2), (0.2, 3.8), (-3.8, 0.2))
            )
            for dx, dy in candidates:
                cand = (bx + dx, by + dy, bz)
                if hasattr(daemon, '_safe_point') and pos is None:
                    cand = daemon._safe_point(cand, clearance=1.2)
                if all(math.hypot(float(cand[0]) - ax, float(cand[1]) - ay) >= HARVESTER_MIN_SEPARATION_M for ax, ay in avoid_pts):
                    chosen_pos = [round(float(cand[0]), 2), round(float(cand[1]), 2), round(float(cand[2]), 2)]
                    break
            if chosen_pos is None:
                return False, f"[HARVESTER] {pname}: placement blocked (too close to doorway/terminal or another harvester).", None

            rec['harvester_deeds'] = int(rec['harvester_deeds']) - 1
            hid = self._alloc_harvester_id_unlocked()
            hrec = {
                'harvester_id': hid,
                'owner': pname,
                'zone_id': zid,
                'planet': planet,
                'family': req_fam,
                'pos': chosen_pos,
                'fuel_cycles_left': 1,
                'deployed_at': ts,
                'last_cycle_at': ts,
                'dry_since': 0.0,
                'hopper': [],
                'obj_id': 0,
            }
            harvs.append(hrec)
            self._save_unlocked()

        sync_zone_harvesters(daemon)
        return (
            True,
            f"[HARVESTER] {pname} deployed {MATERIAL_FAMILIES[req_fam]['short']} Extractor [{hid}] on {planet} "
            f"(1 starter cycle loaded; fuel it at the extractor for +{HARVESTER_FUEL_CYCLES} cycles).",
            dict(hrec),
        )

    def fuel_harvester(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        harvester_id: str = '',
        *,
        use_techparts: bool = False,
        now_ts: float | None = None,
    ) -> tuple[bool, str]:
        if (blk := self._transit_blocked(daemon, pname, 'harvester')) is not None:
            return blk
        ts = float(time.time() if now_ts is None else now_ts)
        v_mult = econ._daemon_price_multiplier(daemon)
        cost = harvester_fuel_cost_for(v_mult, use_techparts=bool(use_techparts))
        tref = econ._target_ref(guest_entry, pname)

        with self.lock:
            self._load_unlocked()
            hq = str(harvester_id or '').strip().lower()
            target = next(
                (h for h in self.data['harvesters'] if (not hq or str(h.get('harvester_id') or '').lower() == hq) and str(h.get('owner') or '').lower() == pname.lower()),
                None,
            )
            if target is None:
                other = next((h for h in self.data['harvesters'] if hq and str(h.get('harvester_id') or '').lower() == hq), None)
                if other is not None:
                    return False, f"[HARVESTER] {pname}: rig {other['harvester_id']} belongs to {other['owner']}."
                return False, f"[HARVESTER] {pname}: no matching active harvester found."

            rec = self._ensure_crafter_unlocked(pname)
            prev_materials = json.loads(json.dumps(rec['materials']))
            if use_techparts:
                slot = next((lot for lot in rec['materials'] if lot.get('family') == 'techparts' and int(lot.get('qty') or 0) > 0), None)
                if slot is None:
                    return False, f"[HARVESTER] {pname}: need 1x Precision Tech Parts in crafting bag for Tech discount refuel."
                slot['qty'] = int(slot['qty']) - 1
                rec['materials'] = [lot for lot in rec['materials'] if int(lot.get('qty') or 0) > 0]

            if guest_entry is not None and daemon is not None:
                try:
                    credits, _ = econ.inspect_inventory(daemon, guest_entry, pname)
                except RuntimeError as err:
                    rec['materials'] = prev_materials
                    return False, f'{pname}: cannot verify wallet ({err}).'
                if credits < cost:
                    rec['materials'] = prev_materials
                    return False, f"[HARVESTER] {pname}: need {cost} cr to refuel {target['harvester_id']} (have {credits} cr)."
                try:
                    daemon._sandbox_op('grant', tref, 0, -cost, '-')
                except RuntimeError as err:
                    rec['materials'] = prev_materials
                    return False, f"[HARVESTER] {pname}: fuel payment failed ({err})."

            target['fuel_cycles_left'] = int(target.get('fuel_cycles_left') or 0) + HARVESTER_FUEL_CYCLES
            if not target.get('last_cycle_at') or float(target.get('dry_since') or 0.0) > 0.0:
                target['last_cycle_at'] = ts
            target['dry_since'] = 0.0
            try:
                self._save_unlocked()
            except Exception as err:
                rec['materials'] = prev_materials
                if guest_entry is not None and daemon is not None:
                    try:
                        daemon._sandbox_op('grant', tref, 0, cost, '-')
                    except RuntimeError:
                        pass
                return False, f"[HARVESTER] {pname}: failed saving fuel state ({err})."
            cycles_now = int(target['fuel_cycles_left'])
            hid = target['harvester_id']
        return True, f"[HARVESTER] {pname} refueled {hid} (+{HARVESTER_FUEL_CYCLES} cycles -> {cycles_now} total, -{cost} cr)."

    @staticmethod
    def _despawn_harvester_object(daemon, hrec: dict) -> None:
        hid = str(hrec.get('harvester_id') or '')
        zh = getattr(daemon, 'zone_harvesters', None)
        live = zh.pop(hid, None) if isinstance(zh, dict) else None
        terms = getattr(daemon, 'terminals', None)
        if isinstance(terms, dict):
            terms.pop(f'craft_harv_{hid}', None)
        # Engine IDs belong to this area process. A saved ID may predate
        # the latest spawn or refer to a different object after a restart.
        oid = int(live.get('id') or 0) if isinstance(live, dict) else 0
        if oid > 0 and daemon is not None and hasattr(daemon, '_sandbox_op'):
            try:
                daemon._sandbox_op('remove_object', oid)
            except RuntimeError:
                pass

    def step_harvesters(
        self,
        daemon,
        *,
        now_ts: float | None = None,
        reap_grace_sec: float = HARVESTER_DRY_REAP_SEC,
    ) -> list[str]:
        if orbital_refuel.nested(self, daemon):
            return []
        batch = orbital_refuel.RefuelBatch(self, daemon)
        ts = float(time.time() if now_ts is None else now_ts)
        zid = str(getattr(getattr(daemon, 'zone', None), 'zone_id', '') or '').strip().lower()
        cmgr = getattr(daemon, 'conquest_mgr', None)
        gmode = getattr(getattr(daemon, 'config', None), 'galaxy_mode', 'k1') or 'k1'
        zone_owner = ''
        if cmgr is not None and zid and conquest_mod.is_contestable_zone(zid, gmode)[0]:
            snap = cmgr.get_territory(zid) or {}
            zone_owner = str(snap.get('owner') or '').strip().lower()

        messages: list[str] = []
        reaped: list[dict] = []
        changed = False

        from .. import mmo_ship_fleet as fleet_mod
        # Match payroll and fleet purchases: fleet lock before shared storage.
        with fleet_mod._fleet_lock(daemon), self.lock:
            if not batch.begin():
                return []
            kept = []
            for h in self.data['harvesters']:
                if zid and str(h.get('zone_id') or '').lower() != zid:
                    kept.append(h)
                    continue
                owner = str(h.get('owner') or '')
                planet = str(h.get('planet') or 'Dantooine')
                fam = str(h.get('family') or 'ore')
                hopper = h.setdefault('hopper', [])
                cycles_left = int(h.get('fuel_cycles_left') or 0)
                last_at = float(h.get('last_cycle_at') or ts)

                yield_qty = HARVESTER_BASE_YIELD
                if zone_owner and hasattr(daemon, '_ensure_player'):
                    try:
                        prec_o = batch.profile(owner)
                    except (travel_profiles.Paused, vaults.OwnerConflict):
                        kept.append(h)
                        continue
                    pfid = conquest_mod.player_primary_faction(prec_o)
                    if pfid == zone_owner and factions_mod.censure_record(prec_o, pfid).get('status') not in ('probation', 'excommunicated'):
                        yield_qty = 2

                while cycles_left > 0 and (ts - last_at) >= HARVESTER_CYCLE_SEC:
                    in_hopper = sum(int(lot.get('qty') or 0) for lot in hopper)
                    if in_hopper >= HARVESTER_HOPPER_CAP:
                        break
                    gain = min(yield_qty, HARVESTER_HOPPER_CAP - in_hopper)
                    cycle_ts = last_at + HARVESTER_CYCLE_SEC
                    epoch = current_epoch_index(now_ts=cycle_ts)
                    stats = roll_planet_survey(self.server_seed, planet, epoch)
                    self._merge_lot_list_unlocked(hopper, fam, planet, stats, gain)
                    cycles_left -= 1
                    last_at = cycle_ts
                    h['fuel_cycles_left'] = cycles_left
                    h['last_cycle_at'] = last_at
                    changed = True

                if cycles_left <= 0 and daemon is not None and hasattr(daemon, '_ensure_player'):
                    try:
                        fuel_spent = batch.quote(owner, planet)
                    except (travel_profiles.Paused, vaults.OwnerConflict):
                        kept.append(h)
                        continue
                    if fuel_spent:
                        cycles_left = int(fleet_mod.ENGINEER_REFUEL_CYCLES)
                        h['fuel_cycles_left'] = cycles_left
                        h['dry_since'] = 0.0
                        h['last_cycle_at'] = ts
                        changed = True
                        messages.append(
                            f"[ORBITAL ENGINEER] {owner}'s shipboard Engineer refueled {h['harvester_id']} (+{cycles_left} cycles, -{fuel_spent} cr escrow)."
                        )

                if cycles_left <= 0:
                    dry_at = float(h.get('dry_since') or 0.0)
                    if dry_at <= 0.0:
                        h['dry_since'] = ts
                        changed = True
                        messages.append(
                            f"[HARVESTER] {owner}'s rig {h['harvester_id']} ran dry and halted — refuel or collect before auto-reap."
                        )
                        kept.append(h)
                    elif (ts - dry_at) >= float(reap_grace_sec):
                        crafter = self._ensure_crafter_unlocked(owner)
                        crafter['harvester_deeds'] = int(crafter.get('harvester_deeds') or 0) + 1
                        vault = self.data['harvester_vault'].setdefault(owner.lower(), [])
                        moved_u = 0
                        for lot in hopper:
                            self._merge_lot_list_unlocked(vault, lot['family'], lot['planet'], lot['stats'], int(lot.get('qty') or 1))
                            moved_u += int(lot.get('qty') or 1)
                        reaped.append(h)
                        changed = True
                        messages.append(
                            f"[HARVESTER REAPED] {owner}'s {h['harvester_id']} returned deed + {moved_u} stored units safely to Vault."
                        )
                    else:
                        kept.append(h)
                else:
                    kept.append(h)

            if changed:
                self.data['harvesters'] = kept
                if not batch.commit():
                    return []

        for rh in reaped:
            self._despawn_harvester_object(daemon, rh)
        return messages

    def collect_harvester(self, daemon, pname: str, harvester_id: str = '') -> tuple[bool, str]:
        if (blk := self._transit_blocked(daemon, pname, 'harvester')) is not None:
            return blk
        hq = str(harvester_id or '').strip().lower()
        pkey = str(pname or '').strip().lower()
        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            if hq:
                targets = [h for h in self.data['harvesters'] if str(h.get('harvester_id') or '').lower() == hq]
                if not targets:
                    return False, f"[HARVESTER] {pname}: harvester '{harvester_id}' not found."
                if str(targets[0].get('owner') or '').lower() != pkey:
                    return False, f"[HARVESTER] {pname}: rig {targets[0]['harvester_id']} belongs to {targets[0]['owner']}."
            else:
                targets = [h for h in self.data['harvesters'] if str(h.get('owner') or '').lower() == pkey]

            moved_total = 0
            blocked_lots = 0
            for h in targets:
                rem = []
                for lot in h.get('hopper') or ():
                    ok_m, _ = self._merge_lot_list_unlocked(
                        rec['materials'], lot['family'], lot['planet'], lot['stats'], int(lot.get('qty') or 1), max_lots=MAX_MATERIAL_LOTS,
                    )
                    if ok_m:
                        moved_total += int(lot.get('qty') or 1)
                    else:
                        rem.append(lot)
                        blocked_lots += 1
                h['hopper'] = rem

            if not hq and pkey in self.data['harvester_vault']:
                rem_v = []
                for lot in self.data['harvester_vault'].get(pkey) or ():
                    ok_v, _ = self._merge_lot_list_unlocked(
                        rec['materials'], lot['family'], lot['planet'], lot['stats'], int(lot.get('qty') or 1), max_lots=MAX_MATERIAL_LOTS,
                    )
                    if ok_v:
                        moved_total += int(lot.get('qty') or 1)
                    else:
                        rem_v.append(lot)
                        blocked_lots += 1
                if rem_v:
                    self.data['harvester_vault'][pkey] = rem_v
                else:
                    self.data['harvester_vault'].pop(pkey, None)

            if moved_total == 0 and blocked_lots == 0:
                return False, f"[HARVESTER] {pname}: no extracted lots ready to collect yet."
            self._save_unlocked()

        if blocked_lots > 0 and moved_total == 0:
            return False, f"[HARVESTER] {pname}: crafting bag full ({MAX_MATERIAL_LOTS} lots max) — stored resources preserved safely."
        extra = f' ({blocked_lots} overflow lots kept safe in hopper)' if blocked_lots else ''
        return True, f"[HARVESTER] {pname} collected {moved_total} extracted units into crafting bag{extra}!"

    def pack_harvester(self, daemon, pname: str, harvester_id: str = '') -> tuple[bool, str]:
        if (blk := self._transit_blocked(daemon, pname, 'harvester')) is not None:
            return blk
        hq = str(harvester_id or '').strip().lower()
        pkey = str(pname or '').strip().lower()
        removed = None
        preserved_overflow = 0
        collected = 0
        with self.lock:
            self._load_unlocked()
            for idx, h in enumerate(self.data['harvesters']):
                if (not hq or str(h.get('harvester_id') or '').lower() == hq) and str(h.get('owner') or '').lower() == pkey:
                    removed = self.data['harvesters'].pop(idx)
                    break
            if removed is None:
                other = next((h for h in self.data['harvesters'] if hq and str(h.get('harvester_id') or '').lower() == hq), None)
                if other is not None:
                    return False, f"[HARVESTER] {pname}: rig {other['harvester_id']} belongs to {other['owner']}."
                return False, f"[HARVESTER] {pname}: no matching active harvester to pack."

            rec = self._ensure_crafter_unlocked(pname)
            rec['harvester_deeds'] = int(rec.get('harvester_deeds') or 0) + 1
            vault = self.data['harvester_vault'].setdefault(pkey, [])
            for lot in removed.get('hopper') or ():
                q = int(lot.get('qty') or 1)
                ok_m, _ = self._merge_lot_list_unlocked(
                    rec['materials'], lot['family'], lot['planet'], lot['stats'], q, max_lots=MAX_MATERIAL_LOTS,
                )
                if ok_m:
                    collected += q
                else:
                    self._merge_lot_list_unlocked(vault, lot['family'], lot['planet'], lot['stats'], q)
                    preserved_overflow += q
            self._save_unlocked()

        self._despawn_harvester_object(daemon, removed)
        note = ''
        if collected:
            note += f' +{collected} units bagged'
        if preserved_overflow:
            note += f' +{preserved_overflow} units vaulted'
        return True, f"[HARVESTER PACKED] {pname} reclaimed {removed['harvester_id']} deed ({note.strip() or 'hopper empty'})."
