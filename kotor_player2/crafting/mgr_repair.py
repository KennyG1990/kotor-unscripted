"""Repair kits, repairing crafted items and reverse engineering."""
from __future__ import annotations

import time
from .. import mmo_economy as econ

from .catalog import (
    AUGMENT_ESSENCES,
    RE_PITY_THRESHOLD,
    VARIANT_SCHEMATICS,
)
from .rules_quality import (
    _det_rng,
    current_epoch_index,
    re_scrap_credit_cap,
    repair_cost_for,
    roll_planet_survey,
)


class RepairMixin:
    """Repair kits, repairing crafted items and reverse engineering."""

    def buy_repair_kit(self, daemon, guest_entry: dict | None, pname: str, qty: int = 1) -> tuple[bool, str]:
        if (blk := self._transit_blocked(daemon, pname, 'repair')) is not None:
            return blk
        amount = max(1, min(10, int(qty)))
        unit = repair_cost_for(econ._daemon_price_multiplier(daemon), use_materials=False)
        cost = unit * amount
        tref = econ._target_ref(guest_entry, pname)

        if guest_entry is not None and daemon is not None:
            try:
                credits, _ = econ.inspect_inventory(daemon, guest_entry, pname)
            except RuntimeError as err:
                return False, f'{pname}: cannot read wallet ({err}).'
            if credits < cost:
                return False, f'{pname}: need {cost} cr for {amount}x Master Repair Kit (have {credits} cr).'
            try:
                daemon._sandbox_op('grant', tref, 0, -cost, '-')
            except RuntimeError as err:
                return False, f'{pname}: payment failed ({err}).'

        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            rec['repair_kits'] = int(rec.get('repair_kits') or 0) + amount
            try:
                self._save_unlocked()
            except Exception as err:
                if guest_entry is not None and daemon is not None:
                    try:
                        daemon._sandbox_op('grant', tref, 0, cost, '-')
                    except RuntimeError:
                        pass
                return False, f'{pname}: failed saving repair kit ({err}).'
        return True, f'[REPAIR KIT] {pname} bought Master Repair Kit x{amount} (-{cost} cr).'

    def repair_crafted_item(self, daemon, guest_entry: dict, pname: str, craft_id: str | None = None) -> tuple[bool, str]:
        if (blk := self._transit_blocked(daemon, pname, 'repair')) is not None:
            return blk
        tref = econ._target_ref(guest_entry, pname)
        cid_want = str(craft_id or '').strip()

        try:
            credits, items = econ.inspect_inventory(daemon, guest_entry, pname)
        except RuntimeError as err:
            return False, f'{pname}: cannot inspect gear ({err}).'

        crafted = [it for it in items if isinstance(it, dict) and str(it.get('craftId') or '').strip()]
        if not crafted:
            return False, f'{pname}: you have no crafted items to repair.'
        target = None
        if cid_want:
            target = next((it for it in crafted if str(it.get('craftId')).lower() == cid_want.lower()), None)
        else:
            def _dur_val(it: dict) -> int:
                raw = it.get('durability')
                return int(raw) if raw is not None else 100

            worn = [it for it in crafted if _dur_val(it) < 100]
            target = min(worn or crafted, key=_dur_val)
        if target is None:
            return False, f"{pname}: crafted item '{cid_want}' not found."

        tcid = str(target.get('craftId'))
        cur_dur = int(target['durability']) if target.get('durability') is not None else 100
        if cur_dur >= 100:
            return False, f"{target.get('name')} ({tcid}) is already at 100/100 durability."

        v_mult = econ._daemon_price_multiplier(daemon)
        fee = repair_cost_for(v_mult, use_materials=False)
        used_kit = False
        used_credits = 0

        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            if int(rec.get('repair_kits') or 0) > 0:
                rec['repair_kits'] = int(rec['repair_kits']) - 1
                used_kit = True
            else:
                if credits < fee:
                    return False, f'{pname}: repair requires 1x Master Repair Kit or {fee} cr (have {credits} cr).'
                try:
                    daemon._sandbox_op('grant', tref, 0, -fee, '-')
                    used_credits = fee
                except RuntimeError as err:
                    return False, f'{pname}: repair payment failed ({err}).'

            try:
                dres = daemon._sandbox_op('item_durability', tref, tcid, 'set', 100)
                updated = list((dres or {}).get('updated') or ())
                if not updated:
                    raise RuntimeError('no matching live crafted item updated')
            except RuntimeError as err:
                # Full rollback on engine failure
                if used_kit:
                    rec['repair_kits'] = int(rec.get('repair_kits') or 0) + 1
                if used_credits > 0:
                    try:
                        daemon._sandbox_op('grant', tref, 0, used_credits, '-')
                    except RuntimeError:
                        pass
                self._save_unlocked()
                return False, f'{pname}: repair failed ({err}) — refunded.'

            ledger = self.data['crafted_ledger'].get(tcid)
            if isinstance(ledger, dict):
                ledger['durability'] = 100
            self._save_unlocked()

        how = 'Master Repair Kit' if used_kit else f'{used_credits} cr'
        return True, f"[REPAIRED] {target.get('name')} ({tcid}) restored {cur_dur} -> 100/100 ({how})."

    def reverse_engineer_item(
        self,
        daemon,
        guest_entry: dict,
        pname: str,
        query: str,
        *,
        skill_bonus: int = 4,
    ) -> tuple[bool, str]:
        """Dismantle an unequipped item cleanly for bounded scrap, Augment Essence chance, and schematic pity."""
        if (blk := self._transit_blocked(daemon, pname, 'reverse engineering')) is not None:
            return blk
        tref = econ._target_ref(guest_entry, pname)
        q = str(query or '').strip()
        if not q:
            return False, f"{pname}: specify item name, resref, or craft_id."

        try:
            _, items = econ.inspect_inventory(daemon, guest_entry, pname)
        except RuntimeError as err:
            return False, f'{pname}: cannot read inventory ({err}).'

        unequipped = [it for it in items if not it.get('equipped')]
        match = next(
            (it for it in unequipped if str(it.get('craftId') or '').lower() == q.lower()),
            None,
        )
        if match is None:
            plain = [it for it in items if not str(it.get('craftId') or '').strip()]
            match, reason = econ.find_backpack_match(plain, q)
            if match is None:
                crafted_by_name = [
                    it for it in unequipped
                    if str(it.get('craftId') or '').strip()
                    and str(it.get('name') or '').strip().lower() == q.lower()
                ]
                if len(crafted_by_name) == 1:
                    match = crafted_by_name[0]
                elif any(
                    str(it.get('craftId') or '').strip()
                    and str(it.get('resref') or '').strip().lower() == q.lower()
                    for it in unequipped
                ):
                    return False, f"{pname}: specify the exact craft_id to dismantle forged gear."
                else:
                    return False, f'{pname}: {reason}.'

        resref = str(match.get('resref') or '').strip().lower()
        craft_id = str(match.get('craftId') or '').strip()
        if match.get('equipped'):
            return False, f"{pname}: unequip '{econ.display_name_for(match)}' before reverse engineering."
        if econ.is_raid_restricted(resref):
            return False, f"{pname}: '{econ.display_name_for(match)}' cannot be dismantled."

        try:
            args = [tref, resref, 1] + ([craft_id] if craft_id else [])
            tres = daemon._sandbox_op('take_item', *args)
            if int((tres or {}).get('removed') or 0) != 1:
                return False, f"{pname}: could not dismantle '{econ.display_name_for(match)}'."
        except RuntimeError as err:
            return False, f'{pname}: dismantle failed ({err}).'

        gid = getattr(getattr(daemon, 'zone', None), 'game_id', 'k1') or 'k1'
        v_mult = econ._daemon_price_multiplier(daemon)
        scrap_cr = re_scrap_credit_cap(resref, game_id=gid, price_multiplier=v_mult)

        fam = 'armor' if ('robe' in resref or '_a_' in resref or resref.startswith('a_')) else (
            'blaster' if ('blstr' in resref or 'blaste' in resref or 'dsrpt' in resref) else 'lightsaber'
        )
        rng = _det_rng('craft_re', resref, craft_id or len(items), time.time())
        essence_chance = min(0.85, 0.35 + max(0, int(skill_bonus)) * 0.04 + (0.20 if craft_id else 0.0))
        extracted_ess = None
        if rng.random() < essence_chance:
            eligible_ess = [
                k for k, v in AUGMENT_ESSENCES.items()
                if fam in v['families'] and not v.get('requires_engine_riders') and not v.get('ward')
            ]
            if eligible_ess:
                extracted_ess = rng.choice(eligible_ess)

        discovered_schem = None
        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            pity = int(rec['re_pity'].get(fam) or 0) + 1
            unowned = [
                k for k, v in VARIANT_SCHEMATICS.items()
                if v['family'] == fam and not v.get('pool') and k not in rec['schematics']
            ]
            if unowned and (pity >= RE_PITY_THRESHOLD or rng.random() < 0.25):
                discovered_schem = unowned[0]
                rec['schematics'].append(discovered_schem)
                rec['re_pity'][fam] = 0
            else:
                rec['re_pity'][fam] = pity

            if extracted_ess:
                rec['essences'][extracted_ess] = int(rec['essences'].get(extracted_ess) or 0) + 1
            if craft_id:
                self.data['crafted_ledger'].pop(craft_id, None)
            self._save_unlocked()

        if scrap_cr > 0:
            try:
                daemon._sandbox_op('grant', tref, 0, scrap_cr, '-')
            except RuntimeError:
                pass
        zone_planet = getattr(getattr(daemon, 'zone', None), 'planet', 'Dantooine') or 'Dantooine'
        survey = roll_planet_survey(self.server_seed, zone_planet, current_epoch_index())
        self.add_material_lot(pname, 'techparts', zone_planet, survey, 1)

        parts = [f"+{scrap_cr} cr scrap", '+1 Tech Parts']
        if extracted_ess:
            parts.append(f"+1 {AUGMENT_ESSENCES[extracted_ess]['name']}")
        if discovered_schem:
            parts.append(f"DISCOVERED SCHEMATIC: {VARIANT_SCHEMATICS[discovered_schem]['name']}!")
        return True, f"[REVERSE ENGINEER] {pname} dismantled {econ.display_name_for(match)}: {', '.join(parts)}"
