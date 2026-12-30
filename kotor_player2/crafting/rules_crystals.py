"""Lightsaber crystal grades, essences and graded saber names."""
from __future__ import annotations

from .catalog import (
    AUGMENT_ESSENCES,
    CHASSIS_FRAMES,
)


def derive_crystal_grade(quality: int, tier: str, catalyst_id: str | None = None) -> tuple[str, int]:
    """Map CRAFT-2 quality tier + RAID-2 catalyst onto SW5e crystal grade & DC (`Novice 13`..`Ancient 18`)."""
    t = str(tier or '').strip()
    if t in ('Degraded', 'Corrupted'):
        return '', 0
    q = int(quality or 0)
    has_cat = bool(str(catalyst_id or '').strip())
    if has_cat and (q >= 910 or q >= 830):
        return 'Ancient', 18
    if q >= 910:
        return 'Master', 17
    if t == 'Masterwork' or q >= 850:
        return 'Adept', 16
    if t == 'Superior' or q >= 720:
        return 'Journeyman', 15
    if t == 'Fine' or q >= 550:
        return 'Apprentice', 14
    return 'Novice', 13


def _format_graded_saber_with_grade(frame_key: str, grade_name: str, essence_id: str | None) -> str:
    ess = AUGMENT_ESSENCES.get(str(essence_id or '').strip().lower()) or {}
    c_lbl = str(ess.get('crystal_label') or '').strip()
    base_saber = 'Lightsaber' if frame_key == 'lightsaber' else 'Guard Saber'
    if c_lbl:
        return f"{grade_name} {c_lbl} {base_saber}"[:56]
    return f"{grade_name} {base_saber}"[:56]


def essence_properties(essence_id: str | None, *, grade_dc: int = 0) -> list[dict]:
    """Return copied property dicts for an `AUGMENT_ESSENCES` entry, scaling `grade_dc` `on_hit` DCs."""
    ess = AUGMENT_ESSENCES.get(str(essence_id or '').strip().lower())
    if not ess:
        return []
    raw_list = ess.get('props') if isinstance(ess.get('props'), (list, tuple)) else (
        [ess['prop']] if isinstance(ess.get('prop'), dict) else []
    )
    out: list[dict] = []
    dc_override = min(18, max(10, int(grade_dc))) if (ess.get('grade_dc') and int(grade_dc or 0) > 0) else 0
    for item in raw_list:
        cp = dict(item)
        if dc_override and cp.get('kind') == 'on_hit':
            cp['value'] = dc_override
        out.append(cp)
    return out


# GEARCHECK-1 (decided 2026-12-11): a character benefits from at most two kinds of immunity from crafted
# items (the engine applies this in Creature::hasEffectImmunity), so no crafted item carries more than two.
MAX_CRAFTED_IMMUNITIES = 2
MAX_IMMUNITIES_PER_CRAFTED_ITEM = MAX_CRAFTED_IMMUNITIES


def check_essence_fit_cap(
    base_props: list[dict],
    essence_id: str | None,
    *,
    frame_key: str = '',
    grade_dc: int = 0,
    max_props: int = 5,
) -> tuple[bool, str, list[dict]]:
    """Verify an essence's properties deduplicate cleanly and do not exceed `max_props` (default 5)."""
    ekey = str(essence_id or '').strip().lower()
    if not ekey:
        return True, '', []
    ess = AUGMENT_ESSENCES.get(ekey)
    if not ess:
        return False, f"Unknown Augment Essence '{essence_id}'.", []
    if frame_key and frame_key not in ess.get('families', ()):
        return False, f"{ess['name']} cannot be slotted into '{frame_key}'.", []

    candidates = essence_properties(ekey, grade_dc=grade_dc)
    non_stack = ('keen', 'blaster_deflect', 'force_resistance', 'damage_reduction')
    to_add: list[dict] = []
    for p in candidates:
        pk = p.get('kind')
        psub = p.get('subtype')
        if _replaces_weaker(base_props, p):
            to_add.append(p)
            continue
        if pk in non_stack and any(bp.get('kind') == pk for bp in (base_props or ())):
            continue
        if any(bp.get('kind') == pk and bp.get('subtype') == psub for bp in (base_props or ())):
            continue
        to_add.append(p)

    # GEARCHECK-1 (2026-12-11): two crafted immunities count at most, so one item carries two at most.
    immunities = sum(1 for p in list(base_props or ()) + to_add if p.get('kind') == 'immunity')
    if immunities > MAX_IMMUNITIES_PER_CRAFTED_ITEM:
        return (
            False,
            f"{ess['name']} would give this item {immunities} immunities; a crafted item holds "
            f"{MAX_IMMUNITIES_PER_CRAFTED_ITEM} at most",
            [],
        )

    cur_len = len(base_props or ())
    new_slots = sum(1 for p in to_add if not _replaces_weaker(base_props, p))
    if (cur_len + new_slots) > int(max_props):
        return (
            False,
            f"{ess['name']} needs {new_slots} property slot(s) ({cur_len} + {new_slots} > {max_props} max)",
            [],
        )
    return True, '', to_add


def _replaces_weaker(base_props, prop: dict) -> bool:
    """Force resistance does not stack (the engine counts the best one), so an essence's stronger value replaces the
    item's own: a Void-Warded Weave's 22 over a masterwork robe's 18 (GEARCHECK-1 Void check)."""
    if prop.get('kind') != 'force_resistance':
        return False
    own = [int(bp.get('value') or 0) for bp in (base_props or ()) if bp.get('kind') == 'force_resistance']
    return bool(own) and int(prop.get('value') or 0) > max(own)


def with_essence_props(base_props, to_add) -> list[dict]:
    """The item's properties with an essence's added: a stronger Force resistance takes the place of the weaker."""
    out = list(base_props or ())
    for p in to_add or ():
        if _replaces_weaker(out, p):
            at = next(i for i, bp in enumerate(out) if bp.get('kind') == 'force_resistance')
            out = [bp for i, bp in enumerate(out) if i == at or bp.get('kind') != 'force_resistance']
            out[at] = p
        else:
            out.append(p)
    return out


def format_graded_saber_name(
    frame_key: str,
    tier: str,
    quality: int,
    *,
    catalyst_id: str | None = None,
    essence_id: str | None = None,
) -> str:
    """Format SW5e crystal-graded lightsaber/shortsaber names (e.g. `Adept Bright Lightsaber`)."""
    frame = CHASSIS_FRAMES[frame_key]
    if frame_key in ('lightsaber', 'shortsaber'):
        grade_name, _ = derive_crystal_grade(quality, tier, catalyst_id=catalyst_id)
        if grade_name:
            ess = AUGMENT_ESSENCES.get(str(essence_id or '').strip().lower()) or {}
            c_lbl = str(ess.get('crystal_label') or '').strip()
            base_saber = 'Lightsaber' if frame_key == 'lightsaber' else 'Guard Saber'
            if c_lbl:
                return f"{grade_name} {c_lbl} {base_saber}"[:56]
            return f"{grade_name} {base_saber}"[:56]
    return f"{tier} {frame['name']}"[:56]
