"""Transponder keys and subcomponents."""
from __future__ import annotations

from .. import mmo_economy as econ

from .catalog import (
    AXES,
    MATERIAL_FAMILIES,
    MAX_SUBCOMPONENT_STOCK,
    SALVAGE_CORES,
    SUBCOMPONENT_RECIPES,
)
from .rules_quality import weighted_quality


class PartsMixin:
    """Transponder keys and subcomponents."""

    def craft_transponder_key(self, pname: str, raid_query: str) -> tuple[bool, str]:
        if (blk := self._transit_blocked(None, pname, 'crafting')) is not None:
            return blk
        from .. import mmo_raids as raids_mod
        rkey = raids_mod.resolve_raid_key(raid_query)
        if rkey is None:
            opts = ', '.join(raids_mod.RAID_ATTUNEMENT_SPECS)
            return False, f"{pname}: unknown raid '{raid_query}'. Options: {opts}."
        spec = raids_mod.RAID_ATTUNEMENT_SPECS[rkey]
        core_tier = spec['core_tier']
        needed_fams = ('ore', 'crystal', 'techparts')

        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            have_cores = int(rec['salvage_cores'].get(core_tier) or 0)
            if have_cores < 1:
                cname = SALVAGE_CORES[core_tier]['name']
                return False, f"{pname}: {spec['key_name']} requires 1x {cname} (have 0)."
            picked = []
            for fam in needed_fams:
                lot = next((l for l in rec['materials'] if l.get('family') == fam and int(l.get('qty') or 0) > 0), None)
                if lot is None:
                    return False, f"{pname}: need 1x {MATERIAL_FAMILIES[fam]['short']} to craft {spec['key_name']}."
                picked.append(lot)
            for lot in picked:
                lot['qty'] = int(lot['qty']) - 1
            rec['materials'] = [l for l in rec['materials'] if int(l.get('qty') or 0) > 0]
            if have_cores == 1:
                rec['salvage_cores'].pop(core_tier, None)
            else:
                rec['salvage_cores'][core_tier] = have_cores - 1
            rec['transponder_keys'][rkey] = int(rec['transponder_keys'].get(rkey) or 0) + 1
            self._save_unlocked()
        return True, f"[TRANSPONDER KEY CRAFTED] {pname} forged {spec['key_name']}! Bind it from the Comlink's raid attunement screen."

    def craft_subcomponent(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        kind: str,
        *,
        salvage_tier: str | None = None,
    ) -> tuple[bool, str, dict | None]:
        """Assemble a tradeable 3-part modular sub-component from 4-axis planetary materials (+ optional Salvage Core boost)."""
        if (blk := self._transit_blocked(daemon, pname, 'crafting')) is not None:
            return False, blk[1], None
        skey = str(kind or '').strip().lower()
        spec = SUBCOMPONENT_RECIPES.get(skey)
        if spec is None:
            return False, f"{pname}: unknown sub-component '{kind}'.", None
        fee = int(spec['craft_cost'])
        tref = econ._target_ref(guest_entry, pname)

        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            is_spec = self.has_specialization_for_part(rec.get('specializations') or (), skey)
            if is_spec:
                fee = max(1, int(round(fee * 0.85)))
            if len(rec['subcomponents']) >= MAX_SUBCOMPONENT_STOCK:
                return False, f'{pname}: sub-component locker full (max {MAX_SUBCOMPONENT_STOCK}).', None

            # Verify material availability (pick highest-quality matching lots greedily)
            chosen_deducts: list[tuple[dict, int, dict]] = []
            weighted_axes = {a: 0.0 for a in AXES}
            planet_units: dict[str, int] = {}
            total_units = 0
            for fam, need in spec['inputs'].items():
                matching = sorted(
                    (l for l in rec['materials'] if l.get('family') == fam and int(l.get('qty') or 0) > 0),
                    key=lambda l: weighted_quality(l.get('stats') or {}, spec['weights']),
                    reverse=True,
                )
                have = sum(int(l.get('qty') or 0) for l in matching)
                if have < need:
                    return False, f"{pname}: need {need}x {MATERIAL_FAMILIES[fam]['short']} (have {have}).", None
                rem = need
                for lot in matching:
                    if rem <= 0:
                        break
                    take = min(int(lot['qty']), rem)
                    chosen_deducts.append((lot, take, lot['stats']))
                    for a in AXES:
                        weighted_axes[a] += float((lot.get('stats') or {}).get(a, 500)) * take
                    raw_pl = str(lot.get('planet') or '').strip()
                    if raw_pl:
                        planet_units[raw_pl] = planet_units.get(raw_pl, 0) + take
                    total_units += take
                    rem -= take

            core_spec = SALVAGE_CORES.get((salvage_tier or '').strip().lower())
            if salvage_tier and core_spec is None:
                return False, f"{pname}: unknown salvage core '{salvage_tier}'.", None
            if core_spec:
                have_c = int(rec['salvage_cores'].get(salvage_tier.lower()) or 0)
                if have_c < 1:
                    return False, f"{pname}: no {core_spec['name']} in stock.", None

            if guest_entry is not None and daemon is not None:
                try:
                    credits, _ = econ.inspect_inventory(daemon, guest_entry, pname)
                except RuntimeError as err:
                    return False, f'{pname}: cannot check credits ({err}).', None
                if credits < fee:
                    return False, f'{pname}: need {fee} cr to assemble {spec["name"]} (have {credits} cr).', None
                try:
                    daemon._sandbox_op('grant', tref, 0, -fee, '-')
                except RuntimeError as err:
                    return False, f'{pname}: credit deduction failed ({err}).', None

            # Consume materials & core, compute sub-component stats
            for lot, take, _ in chosen_deducts:
                lot['qty'] = int(lot['qty']) - take
            rec['materials'] = [l for l in rec['materials'] if int(l.get('qty') or 0) > 0]
            if core_spec:
                rec['salvage_cores'][salvage_tier.lower()] = int(rec['salvage_cores'].get(salvage_tier.lower()) or 0) - 1

            avg_axes = {
                a: max(1, min(1000, int(round(weighted_axes[a] / max(1, total_units)))))
                for a in AXES
            }
            if core_spec:
                min_floor = int(core_spec['min_q'])
                for a in AXES:
                    if avg_axes[a] < min_floor:
                        avg_axes[a] = int(round((avg_axes[a] + min_floor) / 2.0))

            q_score = weighted_quality(avg_axes, spec['weights'])
            if is_spec:
                q_score = min(1000, q_score + 60)
            if daemon is not None:
                from .. import mmo_ship_fleet as fleet_mod
                q_score = min(1000, q_score + fleet_mod.shipboard_crafting_quality_bonus(daemon, pname))
            primary_planet = min(planet_units.items(), key=lambda kv: (-kv[1], kv[0]))[0] if planet_units else ''
            sub_id = self._alloc_sub_id_unlocked()
            sub_obj = {
                'sub_id': sub_id,
                'kind': skey,
                'name': spec['name'],
                'family': spec['family'],
                'planet': primary_planet,
                'quality': q_score,
                'stats': avg_axes,
                'specialist': bool(is_spec),
            }
            rec['subcomponents'].append(sub_obj)
            try:
                self._save_unlocked()
            except Exception as err:
                # Rollback credits if disk save fails
                if guest_entry is not None and daemon is not None:
                    try:
                        daemon._sandbox_op('grant', tref, 0, fee, '-')
                    except RuntimeError:
                        pass
                return False, f'{pname}: failed saving sub-component ({err}).', None

        return True, f"[CRAFT] {pname} assembled {spec['name']} ({sub_id}, Q{q_score}) for {fee} cr.", dict(sub_obj)

    def transfer_subcomponent(self, from_player: str, to_player: str, sub_id: str) -> tuple[bool, str]:
        for target_p in (from_player, to_player):
            if (blk := self._transit_blocked(None, target_p, 'crafting')) is not None:
                return blk
        with self.lock:
            self._load_unlocked()
            src = self._ensure_crafter_unlocked(from_player)
            dst = self._ensure_crafter_unlocked(to_player)
            if len(dst['subcomponents']) >= MAX_SUBCOMPONENT_STOCK:
                return False, f"{to_player}'s sub-component locker is full."
            idx = next((i for i, s in enumerate(src['subcomponents']) if s.get('sub_id') == sub_id), None)
            if idx is None:
                return False, f"{from_player}: sub-component '{sub_id}' not found."
            item = src['subcomponents'].pop(idx)
            dst['subcomponents'].append(item)
            self._save_unlocked()
            return True, f"{item['name']} ({sub_id}) transferred to {to_player}."
