"""Material lots, salvage cores, catalysts, essences and schematic scrolls."""
from __future__ import annotations

from contextlib import nullcontext
import math
from .. import mmo_economy as econ

from .catalog import (
    AUGMENT_ESSENCES,
    AXES,
    MATERIAL_FAMILIES,
    MAX_ESSENCE_STOCK,
    MAX_MATERIAL_LOTS,
    RAID_CATALYSTS,
    SALVAGE_CORES,
    VARIANT_SCHEMATICS,
)
from .rules_quality import _quantized_bucket


class MaterialsMixin:
    """Material lots, salvage cores, catalysts, essences and schematic scrolls."""

    def add_material_lot(
        self,
        pname: str,
        family: str,
        planet: str,
        stats: dict[str, int],
        qty: int = 1,
    ) -> tuple[bool, str, dict | None]:
        if (blk := self._transit_blocked(None, pname, 'crafting')) is not None:
            return False, blk[1], None
        fam = str(family or '').strip().lower()
        if fam not in MATERIAL_FAMILIES:
            return False, f"Unknown material family '{family}'.", None
        if isinstance(qty, bool) or qty is None:
            return False, f"Material quantity must be a positive integer (got {qty!r}).", None
        parsed_qty: int | None = None
        if isinstance(qty, int):
            parsed_qty = qty
        elif isinstance(qty, float):
            if math.isfinite(qty) and qty.is_integer():
                parsed_qty = int(qty)
        elif isinstance(qty, str):
            try:
                parsed_qty = int(qty.strip())
            except ValueError:
                parsed_qty = None
        if parsed_qty is None or parsed_qty <= 0:
            return False, f"Material quantity must be a positive integer (got {qty!r}).", None
        amount = min(99, parsed_qty)

        raw_stats = stats if isinstance(stats, dict) else {}
        clean_stats: dict[str, int] = {}
        for a in AXES:
            sv = raw_stats.get(a, 500)
            if isinstance(sv, bool) or sv is None or (isinstance(sv, float) and not math.isfinite(sv)):
                clean_stats[a] = 500
            else:
                try:
                    clean_stats[a] = max(1, min(1000, int(sv)))
                except (TypeError, ValueError, OverflowError):
                    clean_stats[a] = 500
        bucket = _quantized_bucket(clean_stats)

        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            mats = rec['materials']
            for lot in mats:
                if (lot.get('family') == fam and lot.get('planet') == planet and lot.get('bucket') == bucket):
                    # Weighted running average keeps quality truthful while bounding bag growth
                    old_q = max(1, int(lot.get('qty') or 1))
                    new_q = old_q + amount
                    old_s = lot.get('stats') or clean_stats
                    lot['stats'] = {
                        a: max(1, min(1000, int(round((int(old_s.get(a, 500)) * old_q + clean_stats[a] * amount) / new_q))))
                        for a in AXES
                    }
                    lot['qty'] = new_q
                    self._save_unlocked()
                    return True, f"{MATERIAL_FAMILIES[fam]['short']} ({planet} {bucket}) x{new_q}", dict(lot)
            if len(mats) >= MAX_MATERIAL_LOTS:
                return False, f'{pname}: crafting material bag full (max {MAX_MATERIAL_LOTS} distinct lots).', None
            lot_id = f'{fam[:2]}_{planet[:3].lower()}_{bucket}'
            entry = {
                'lot_id': lot_id,
                'family': fam,
                'planet': planet,
                'bucket': bucket,
                'stats': clean_stats,
                'qty': amount,
            }
            mats.append(entry)
            self._save_unlocked()
            return True, f"{MATERIAL_FAMILIES[fam]['short']} ({planet} Q{sum(clean_stats.values()) // 4}) x{amount}", dict(entry)

    def grant_salvage_core(self, pname: str, core_tier: str = 'salvage_core_t1', qty: int = 1) -> tuple[bool, str]:
        if (blk := self._transit_blocked(None, pname, 'crafting')) is not None:
            return blk
        cid = str(core_tier or 'salvage_core_t1').strip().lower()
        if cid not in SALVAGE_CORES:
            return False, f"Unknown salvage core '{core_tier}'."
        amount = max(1, min(20, int(qty)))
        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            rec['salvage_cores'][cid] = int(rec['salvage_cores'].get(cid) or 0) + amount
            self._save_unlocked()
        return True, f"[SALVAGE] {pname} earned {SALVAGE_CORES[cid]['name']} x{amount}."

    def salvage_balance(self, pname: str) -> dict[str, int]:
        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            return {k: int(v or 0) for k, v in (rec.get('salvage_cores') or {}).items()}

    def grant_catalyst(self, pname: str, catalyst_id: str, qty: int = 1) -> tuple[bool, str]:
        if (blk := self._transit_blocked(None, pname, 'crafting')) is not None:
            return blk
        cat = str(catalyst_id or '').strip().lower()
        if cat not in RAID_CATALYSTS:
            return False, f"Unknown catalyst '{catalyst_id}'."
        amount = max(1, min(10, int(qty)))
        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            rec['catalysts'][cat] = int(rec['catalysts'].get(cat) or 0) + amount
            self._save_unlocked()
        return True, f"[CATALYST BoP] {pname} obtained {RAID_CATALYSTS[cat]['name']} x{amount}."

    def grant_essence(self, pname: str, essence_id: str, qty: int = 1, *, lock_held: bool = False) -> tuple[bool, str]:
        if (blk := self._transit_blocked(None, pname, 'crafting')) is not None:
            return blk
        ess = str(essence_id or '').strip().lower()
        if ess not in AUGMENT_ESSENCES:
            return False, f"Unknown essence '{essence_id}'."
        amount = max(1, min(10, int(qty)))
        with (nullcontext() if lock_held else self.lock):
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            total = sum(int(v or 0) for v in rec['essences'].values())
            if total >= MAX_ESSENCE_STOCK and ess not in rec['essences']:
                return False, f'{pname}: essence pouch full.'
            rec['essences'][ess] = int(rec['essences'].get(ess) or 0) + amount
            self._save_unlocked()
        return True, f"[ESSENCE] {pname} extracted {AUGMENT_ESSENCES[ess]['name']} x{amount}."

    @staticmethod
    def _normalize_schematic_scroll_id(query: str) -> tuple[str, str]:
        q = str(query or '').strip().lower()
        slug = q[len('blueprint_'):] if q.startswith('blueprint_') else q
        if slug in VARIANT_SCHEMATICS:
            return f'blueprint_{slug}', slug
        return '', ''

    def grant_schematic_scroll(self, pname: str, blueprint_id: str, qty: int = 1, *, lock_held: bool = False) -> tuple[bool, str]:
        if (blk := self._transit_blocked(None, pname, 'crafting')) is not None:
            return blk
        bp_id, slug = self._normalize_schematic_scroll_id(blueprint_id)
        if not bp_id:
            return False, f"Unknown schematic scroll '{blueprint_id}'."
        amount = max(1, min(20, int(qty)))
        with (nullcontext() if lock_held else self.lock):
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            rec['schematic_scrolls'][bp_id] = int(rec['schematic_scrolls'].get(bp_id) or 0) + amount
            self._save_unlocked()
        return True, f"[SCHEMATIC] {pname} obtained {VARIANT_SCHEMATICS[slug]['name']} ({bp_id}) x{amount}."

    def take_schematic_scroll(self, pname: str, blueprint_id: str, qty: int = 1) -> bool:
        if self._transit_blocked(None, pname, 'crafting') is not None:
            return False
        bp_id, _ = self._normalize_schematic_scroll_id(blueprint_id)
        amount = max(1, int(qty))
        if not bp_id:
            return False
        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            have = int(rec['schematic_scrolls'].get(bp_id) or 0)
            if have < amount:
                return False
            if have == amount:
                rec['schematic_scrolls'].pop(bp_id, None)
            else:
                rec['schematic_scrolls'][bp_id] = have - amount
            self._save_unlocked()
        return True

    def learn_schematic_scroll(self, pname: str, query: str) -> tuple[bool, str]:
        if (blk := self._transit_blocked(None, pname, 'crafting')) is not None:
            return blk
        bp_id, slug = self._normalize_schematic_scroll_id(query)
        if not bp_id:
            return False, f"{pname}: unknown schematic '{query}'."
        vspec = VARIANT_SCHEMATICS[slug]
        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            have = int(rec['schematic_scrolls'].get(bp_id) or 0)
            if have < 1:
                return False, f"{pname}: you do not hold '{bp_id}'."
            if slug in rec['schematics']:
                return (
                    False,
                    f"{pname}: already learned {vspec['name']} — consign the spare '{bp_id}' at a vendor.",
                )
            if have == 1:
                rec['schematic_scrolls'].pop(bp_id, None)
            else:
                rec['schematic_scrolls'][bp_id] = have - 1
            rec['schematics'].append(slug)
            self._save_unlocked()
        return True, f"[SCHEMATIC LEARNED] {pname} permanently learned {vspec['name']} (+{vspec['bonus_q']} Q variant)!"

    def salvage_schematic_scroll(self, daemon, guest_entry: dict | None, pname: str, query: str) -> tuple[bool, str]:
        if (blk := self._transit_blocked(daemon, pname, 'crafting')) is not None:
            return blk
        bp_id, slug = self._normalize_schematic_scroll_id(query)
        if not bp_id:
            return False, f"{pname}: unknown schematic '{query}'."
        v_mult = econ._daemon_price_multiplier(daemon)
        cr_gain = max(20, int(round(120 * min(1.0, v_mult))))
        if not self.take_schematic_scroll(pname, bp_id, 1):
            return False, f"{pname}: you do not hold '{bp_id}'."
        tref = econ._target_ref(guest_entry, pname)
        try:
            daemon._sandbox_op('grant', tref, 0, cr_gain, '-')
        except RuntimeError as err:
            self.grant_schematic_scroll(pname, bp_id, 1)
            return False, f"{pname}: salvage payout failed ({err}) — schematic restored."
        return True, f"[SCHEMATIC SALVAGED] {pname} converted {VARIANT_SCHEMATICS[slug]['name']} into +{cr_gain} cr."
