"""CRAFT-6: socket reforging, the corruption purifier and set synergies."""
from __future__ import annotations

import base64
import json
from .. import mmo_economy as econ

from .catalog import (
    AUGMENT_ESSENCES,
    AXES,
    CHASSIS_FRAMES,
    CRAFT_FLAG_ATTUNED,
    CRAFT_FLAG_CORRUPTED,
    CRAFT_FLAG_REQUIRES_ATTUNEMENT,
    RAID_CATALYSTS,
    SALVAGE_CORES,
)
from .rules_attunement import (
    gear_attune_cost,
    gear_attune_enabled,
    item_requires_gear_attune,
)
from .rules_cosmetics import (
    _canonical_set_planet,
    _infer_frame_key_from_ledger,
    evaluate_crafted_set_bonuses,
    reforge_cost_for,
    validate_cosmetic_pair,
)
from .rules_crystals import (
    with_essence_props,
    _format_graded_saber_with_grade,
    check_essence_fit_cap,
    essence_properties,
    format_graded_saber_name,
)
from .rules_forging import derive_forged_properties
from .rules_implants import _is_gear2_ion_side_effect
from .rules_quality import derive_quality_tier


class ReforgeMixin:
    """CRAFT-6: socket reforging, the corruption purifier and set synergies."""

    # -----------------------------------------------------------------------
    # CRAFT-6: Socket Reforging, Corruption Purifier & Set Synergies
    # -----------------------------------------------------------------------

    def evaluate_player_set_bonuses(self, daemon, guest_entry: dict | None, pname: str) -> dict:
        """Evaluate active 2pc/4pc planetary crafted set synergies for `pname`."""
        inv_items: list[dict] = []
        if daemon is not None and guest_entry is not None:
            try:
                _, inv_items = econ.inspect_inventory(daemon, guest_entry, pname)
            except Exception:
                inv_items = []
        attune_on = gear_attune_enabled(daemon)
        with self.lock:
            self._load_unlocked()
            ledger_snap = {k: dict(v) for k, v in (self.data.get('crafted_ledger') or {}).items() if isinstance(v, dict)}
        return evaluate_crafted_set_bonuses(inv_items, ledger_snap, gear_attunement_enabled=attune_on)

    def _find_ledger_entry_unlocked(self, craft_id: str) -> tuple[str, dict | None]:
        cid = str(craft_id or '').strip()
        ledger = self.data.get('crafted_ledger') or {}
        if cid in ledger and isinstance(ledger[cid], dict):
            return cid, ledger[cid]
        clow = cid.lower()
        for k, v in ledger.items():
            if str(k).lower() == clow and isinstance(v, dict):
                return str(k), v
        return cid, None

    @staticmethod
    def _strip_old_essence_props(
        props: list[dict],
        frame_key: str,
        old_essence_id: str | None,
        *,
        grade_dc: int = 0,
        new_essence_id: str | None = None,
        subcomponents: list[dict] | None = None,
    ) -> list[dict]:
        """Remove previous essence's added props while keeping primary base stats & GEAR-2 ion side effects."""
        old_ess = AUGMENT_ESSENCES.get(str(old_essence_id or '').strip().lower())
        new_ess = AUGMENT_ESSENCES.get(str(new_essence_id or '').strip().lower())
        out = [dict(p) for p in (props or ())]
        if old_ess:
            old_sigs = {
                (str(ep.get('kind') or ''), str(ep.get('subtype') or ''))
                for ep in essence_properties(str(old_essence_id), grade_dc=grade_dc)
            }
            protected_head = 2 if frame_key in ('lightsaber', 'shortsaber', 'vibroblade', 'blaster', 'pistol') else 1
            remaining_sigs = set(old_sigs)
            kept: list[dict] = []
            # Scan tail right-to-left so slotted essence traits peel off without disturbing primary stats
            for idx in range(len(out) - 1, -1, -1):
                p = out[idx]
                sig = (str(p.get('kind') or ''), str(p.get('subtype') or ''))
                if (
                    idx >= protected_head
                    and sig in remaining_sigs
                    and not _is_gear2_ion_side_effect(p)
                    and str(p.get('kind') or '') != 'bonus_feat'
                ):
                    remaining_sigs.remove(sig)
                    continue
                kept.append(p)
            kept.reverse()
            out = kept

        if frame_key in ('lightsaber', 'shortsaber'):
            base_elem = 'energy'
            if subcomponents:
                avg_axes = {}
                for axis in AXES:
                    vals = [int((sc.get('stats') or {}).get(axis, 500)) for sc in subcomponents]
                    avg_axes[axis] = int(round(sum(vals) / len(vals))) if vals else 500
                if avg_axes.get('conductivity', 500) >= 780 and avg_axes.get('resonance', 500) >= 740:
                    base_elem = 'fire'
                elif avg_axes.get('conductivity', 500) >= 760:
                    base_elem = 'ion'
            target_elem = str(new_ess['element']) if (new_ess and new_ess.get('element')) else (
                base_elem if (old_ess and old_ess.get('element')) else ''
            )
            if target_elem:
                for p in out:
                    if str(p.get('kind') or '') == 'damage_bonus':
                        p['subtype'] = target_elem
                        break
        return out

    @staticmethod
    def _cleanse_corrupted_props_fallback(
        props: list[dict],
        *,
        frame_key: str,
        quality: int,
        catalyst_id: str | None,
    ) -> list[dict]:
        """Strip Corrupted drawbacks AND Tier-S Corrupted stats when purifying an entry without subcomponents."""
        cat = RAID_CATALYSTS.get(str(catalyst_id or '').strip())
        if quality >= 910 or (cat and quality >= 830):
            atk_cap = 4
        elif quality >= 720:
            atk_cap = 3
        elif quality >= 550:
            atk_cap = 2
        else:
            atk_cap = 1
        cleaned: list[dict] = []
        for raw_p in (props or ()):
            p = dict(raw_p)
            if _is_gear2_ion_side_effect(p):
                cleaned.append(p)
                continue
            kind = str(p.get('kind') or '').strip().lower()
            sub = str(p.get('subtype') or '').strip().lower()
            if kind in ('decreased_ac', 'decreased_save', 'damage_vulnerability', 'massive_criticals'):
                continue
            if kind == 'ability_bonus' and frame_key in ('armor', 'robe') and sub in ('str', 'wis') and int(p.get('value') or 0) == 3:
                continue
            if kind == 'attack_bonus' and frame_key not in ('armor', 'robe'):
                p['value'] = min(atk_cap, int(p.get('value') or 1))
            if kind == 'damage_bonus' and str(p.get('value') or '') == '2d4':
                p['value'] = '1d8'
            cleaned.append(p)
        return cleaned

    def reforge_crafted_item(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        craft_id: str,
        *,
        mode: str = 'essence',
        new_essence_id: str | None = None,
        salvage_tier: str | None = None,
    ) -> tuple[bool, str, dict | None]:
        """Atomically swap 1 slotted Essence OR purify Corruption using Salvage Core + credits (`CRAFT-6`)."""
        if (blk := self._transit_blocked(daemon, pname, 'reforge')) is not None:
            return False, blk[1], None
        m = str(mode or 'essence').strip().lower()
        if m not in ('essence', 'purify'):
            return False, f"{pname}: unknown reforge mode '{mode}' (expected 'essence' or 'purify').", None
        cid_want = str(craft_id or '').strip()
        if not cid_want:
            return False, f"{pname}: specify the exact craft_id (e.g. 'cr00001') to reforge.", None

        v_mult = econ._daemon_price_multiplier(daemon)
        fee = reforge_cost_for(v_mult, mode=m)
        gid = getattr(getattr(daemon, 'zone', None), 'game_id', 'k1') or 'k1'
        tref = econ._target_ref(guest_entry, pname) if guest_entry is not None else pname

        live_item = None
        if daemon is not None and guest_entry is not None:
            try:
                credits, inv_items = econ.inspect_inventory(daemon, guest_entry, pname)
            except RuntimeError as err:
                return False, f'{pname}: cannot inspect inventory ({err}).', None
            live_item = next(
                (it for it in (inv_items or ()) if str(it.get('craftId') or '').lower() == cid_want.lower()),
                None,
            )
            if live_item is None:
                return False, f"{pname}: crafted item '{cid_want}' is not in your inventory.", None
            if live_item.get('equipped'):
                return False, f"{pname}: unequip '{econ.display_name_for(live_item)}' before reforging.", None
            if credits < fee:
                return False, f"{pname}: reforge requires {fee} cr + 1 Salvage Core (have {credits} cr).", None

        with self.lock:
            self._load_unlocked()
            real_cid, led = self._find_ledger_entry_unlocked(cid_want)
            if led is None:
                return False, f"{pname}: crafted item '{cid_want}' not found in ledger.", None
            if str(led.get('owner') or '').strip().lower() != str(pname or '').strip().lower():
                return False, f"{pname}: '{real_cid}' belongs to another player.", None

            fkey = _infer_frame_key_from_ledger(led)
            if fkey not in CHASSIS_FRAMES:
                return False, f"{pname}: cannot resolve chassis family for '{real_cid}'.", None

            rec = self._ensure_crafter_unlocked(pname)
            if salvage_tier:
                chosen_core = str(salvage_tier).strip().lower()
                if chosen_core not in SALVAGE_CORES:
                    return False, f"{pname}: unknown salvage core '{salvage_tier}'.", None
                if int(rec['salvage_cores'].get(chosen_core) or 0) < 1:
                    return False, f"{pname}: need 1x {SALVAGE_CORES[chosen_core]['name']} (have 0).", None
            else:
                chosen_core = next(
                    (ck for ck in ('salvage_core_t1', 'salvage_core_t2', 'salvage_core_t3') if int(rec['salvage_cores'].get(ck) or 0) > 0),
                    '',
                )
                if not chosen_core:
                    return False, f"{pname}: reforging requires 1x Salvage Core (have 0).", None

            attune_on = gear_attune_enabled(daemon)
            old_flags = int(led.get('flags') or 0)
            old_tier = str(led.get('tier') or 'Standard')
            quality = int(led.get('quality') or 500)
            old_ess = str(led.get('essence_id') or '').strip().lower() or None
            old_grade = str(led.get('crystal_grade') or '').strip()
            old_dc = int(led.get('crystal_dc') or 0)
            cat = str(led.get('catalyst_id') or '').strip() or None
            fk = str(led.get('feat_key') or '').strip() or None
            old_name = str(led.get('name') or CHASSIS_FRAMES[fkey]['name'])
            old_props = [dict(p) for p in (led.get('props') or ())]
            ion_side_effects = [dict(p) for p in old_props if _is_gear2_ion_side_effect(p)]
            dur = (
                int(live_item['durability'])
                if (live_item is not None and live_item.get('durability') is not None)
                else int(led['durability'] if led.get('durability') is not None else 100)
            )
            old_spec = dict(led.get('forge_spec') or {
                'resref': str(led.get('resref') or (CHASSIS_FRAMES[fkey]['k2_resref'] if gid == 'k2' else CHASSIS_FRAMES[fkey]['k1_resref'])),
                'craft_id': real_cid,
                'name': old_name,
                'maker_mark': str(led.get('maker_mark') or ''),
                'durability': dur,
                'flags': old_flags,
                'model_var': int(CHASSIS_FRAMES[fkey].get('model_var', -1)),
                'equip': False,
                'props': [dict(p) for p in old_props],
            })
            new_resref = str(old_spec.get('resref') or led.get('resref') or '').strip().lower()
            new_model_var = int(old_spec.get('model_var') if old_spec.get('model_var') is not None else CHASSIS_FRAMES[fkey].get('model_var', -1))
            raw_tv = old_spec.get('texture_var') if old_spec.get('texture_var') is not None else led.get('texture_var')
            new_tex_var = int(raw_tv) if raw_tv is not None else -1
            set_planet = _canonical_set_planet(str(old_spec.get('set_planet') or led.get('set_planet') or ''))
            ok_pair, err_pair = validate_cosmetic_pair(
                fkey,
                new_resref,
                new_model_var,
                texture_var=(new_tex_var if new_tex_var >= 1 else None),
                game_id=gid,
            )
            if not ok_pair:
                return False, f'{pname}: {err_pair}', None

            new_name = old_name
            new_tier = old_tier
            new_ess = old_ess
            new_stability = int(led.get('stability') if led.get('stability') is not None else 15)

            if m == 'purify':
                if not ((old_flags & CRAFT_FLAG_CORRUPTED) or old_tier == 'Corrupted'):
                    return False, f"{pname}: '{old_name}' ({real_cid}) is not Corrupted.", None
                new_stability = max(15, new_stability)
                subs = led.get('subcomponents')
                if isinstance(subs, list) and subs:
                    clean_props, clean_flags, new_tier = derive_forged_properties(
                        frame_key=fkey,
                        quality=quality,
                        stability=15,
                        subcomponents=subs,
                        catalyst_id=cat,
                        essence_id=old_ess,
                        feat_key=fk,
                        gear_attunement_enabled=attune_on,
                        crystal_grade=old_grade,
                        implant_modules=int(led.get('implant_modules') or 0),
                        implant_level=int(led.get('implant_level') or 1),
                        augment_modules=led.get('augment_modules') or None,
                        gadget_id=led.get('gadget_id') or None,
                    )
                    new_flags = (old_flags | clean_flags) & ~CRAFT_FLAG_CORRUPTED
                else:
                    clean_props = self._cleanse_corrupted_props_fallback(
                        old_props, frame_key=fkey, quality=quality, catalyst_id=cat,
                    )
                    new_tier = derive_quality_tier(quality, 15)
                    new_flags = old_flags & ~CRAFT_FLAG_CORRUPTED
                # Always preserve GEAR-2 ion side effects on purify!
                missing_ions = [
                    dict(ion_p) for ion_p in ion_side_effects
                    if not any(
                        str(cp.get('kind') or '') == str(ion_p.get('kind') or '')
                        and str(cp.get('subtype') or '') == str(ion_p.get('subtype') or '')
                        for cp in clean_props
                    )
                ]
                room = max(0, 6 - len(missing_ions))
                new_props = list(clean_props[:room]) + missing_ions
                if old_name.startswith('Corrupted '):
                    new_name = f"{new_tier} {old_name[len('Corrupted '):]}"[:56]
            else:
                ekey = str(new_essence_id or '').strip().lower()
                if not ekey or ekey not in AUGMENT_ESSENCES:
                    return False, f"{pname}: unknown Augment Essence '{new_essence_id}'.", None
                ess_spec = AUGMENT_ESSENCES[ekey]
                if fkey not in ess_spec['families']:
                    return False, f"{pname}: {ess_spec['name']} cannot be slotted into '{fkey}'.", None
                if old_ess and ekey == old_ess:
                    return False, f"{pname}: '{old_name}' already holds {ess_spec['name']}.", None
                if int(rec['essences'].get(ekey) or 0) < 1:
                    return False, f"{pname}: missing {ess_spec['name']} in crafting pouch.", None

                stripped = self._strip_old_essence_props(
                    old_props,
                    fkey,
                    old_ess,
                    grade_dc=old_dc,
                    new_essence_id=ekey,
                    subcomponents=led.get('subcomponents'),
                )
                feat_tail = [p for p in stripped if str(p.get('kind') or '') == 'bonus_feat']
                ion_tail = [p for p in stripped if _is_gear2_ion_side_effect(p)]
                core_props = [
                    p for p in stripped
                    if str(p.get('kind') or '') != 'bonus_feat' and not _is_gear2_ion_side_effect(p)
                ]
                ok_fit, fit_err, to_add = check_essence_fit_cap(
                    core_props,
                    ekey,
                    frame_key=fkey,
                    grade_dc=old_dc,
                    max_props=5,
                )
                if not ok_fit:
                    return False, f'{pname}: {fit_err} - inputs & credits preserved.', None
                combined = with_essence_props(core_props, to_add) + feat_tail + ion_tail
                if len(combined) > 6:
                    return False, f'{pname}: {ess_spec["name"]} exceeds 6-property engine cap - inputs & credits preserved.', None
                new_props = combined
                new_ess = ekey
                new_flags = old_flags
                if fkey in ('lightsaber', 'shortsaber') and old_grade:
                    expected_auto = _format_graded_saber_with_grade(fkey, old_grade, old_ess)
                    if old_name == expected_auto or old_name == format_graded_saber_name(
                        fkey, old_tier, quality, catalyst_id=cat, essence_id=old_ess
                    ):
                        new_name = _format_graded_saber_with_grade(fkey, old_grade, ekey)

            # GEAR-3: Any reforge or purify clears active keying (`CRAFT_FLAG_ATTUNED`)
            new_flags &= ~CRAFT_FLAG_ATTUNED
            req_att = bool(
                (new_flags & CRAFT_FLAG_REQUIRES_ATTUNEMENT)
                or led.get('requires_attunement')
                or item_requires_gear_attune(
                    gear_attunement_enabled=attune_on,
                    tier=new_tier,
                    quality=quality,
                    props=new_props,
                    frame_key=fkey,
                    catalyst_id=cat,
                    crystal_grade=old_grade,
                    implant_modules=int(led.get('implant_modules') or 0),
                    is_raid_unique=bool(led.get('is_raid_unique')),
                )
            )
            if req_att:
                new_flags |= CRAFT_FLAG_REQUIRES_ATTUNEMENT

            new_spec = {
                'resref': new_resref,
                'craft_id': real_cid,
                'name': new_name,
                'maker_mark': str(led.get('maker_mark') or old_spec.get('maker_mark') or ''),
                'durability': dur,
                'flags': new_flags,
                'model_var': new_model_var,
                'equip': False,
                'props': new_props,
            }
            if new_tex_var >= 1:
                new_spec['texture_var'] = new_tex_var
            if set_planet:
                new_spec['set_planet'] = set_planet

            if daemon is not None and guest_entry is not None:
                try:
                    daemon._sandbox_op('grant', tref, 0, -fee, '-')
                except RuntimeError as err:
                    return False, f'{pname}: reforge fee deduction failed ({err}).', None
                try:
                    tres = daemon._sandbox_op('take_item', tref, new_resref, 1, real_cid)
                    if int((tres or {}).get('removed') or 0) != 1:
                        raise RuntimeError('live item removal returned 0')
                except RuntimeError as err:
                    try:
                        daemon._sandbox_op('grant', tref, 0, fee, '-')
                    except RuntimeError:
                        pass
                    return False, f'{pname}: failed withdrawing {real_cid} for reforge ({err}) - refunded.', None
                b64_new = base64.b64encode(json.dumps(new_spec, separators=(',', ':')).encode('utf-8')).decode('ascii')
                try:
                    fres = daemon._sandbox_op('forge_item', tref, b64_new)
                    if not isinstance(fres, dict) or not fres.get('ok'):
                        raise RuntimeError('forge_item rejected reforged spec')
                except RuntimeError as err:
                    b64_old = base64.b64encode(json.dumps(old_spec, separators=(',', ':')).encode('utf-8')).decode('ascii')
                    try:
                        daemon._sandbox_op('forge_item', tref, b64_old)
                    except RuntimeError:
                        pass
                    try:
                        daemon._sandbox_op('grant', tref, 0, fee, '-')
                    except RuntimeError:
                        pass
                    return False, f'{pname}: reforge aborted ({err}) - original item & credits restored.', None

            # Consume Salvage Core (+ new Essence) and persist updated ledger atomically
            rem_cores = int(rec['salvage_cores'].get(chosen_core) or 0) - 1
            if rem_cores <= 0:
                rec['salvage_cores'].pop(chosen_core, None)
            else:
                rec['salvage_cores'][chosen_core] = rem_cores
            if m == 'essence' and new_ess:
                rem_ess = int(rec['essences'].get(new_ess) or 0) - 1
                if rem_ess <= 0:
                    rec['essences'].pop(new_ess, None)
                else:
                    rec['essences'][new_ess] = rem_ess

            led['frame_key'] = fkey
            led['name'] = new_name
            led['tier'] = new_tier
            led['stability'] = new_stability
            led['flags'] = new_flags
            led['essence_id'] = new_ess or ''
            led['crystal_grade'] = old_grade
            led['crystal_dc'] = old_dc
            led['requires_attunement'] = req_att
            led['attune_cost'] = gear_attune_cost(
                tier=new_tier,
                quality=quality,
                catalyst_id=cat,
                is_raid_unique=bool(led.get('is_raid_unique')),
            )
            led['attuned'] = False
            led['attuned_by'] = ''
            led['attuned_at'] = 0.0
            led['pending_attune_by'] = ''
            led['durability'] = dur
            led['props'] = new_props
            led['texture_var'] = new_tex_var
            led['set_planet'] = set_planet
            led['forge_spec'] = new_spec
            self._save_unlocked()

        if m == 'purify':
            return True, f"[PURIFIED] {pname} cleansed {new_name} ({real_cid}) -> {new_tier} ({SALVAGE_CORES[chosen_core]['name']} + {fee} cr).", dict(led)
        return True, f"[REFORGED] {pname} recalibrated {new_name} ({real_cid}) with {AUGMENT_ESSENCES[new_ess]['name']} ({fee} cr).", dict(led)
