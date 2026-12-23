"""Cosmetic variants, reforge costs and crafted set bonuses."""
from __future__ import annotations

from .catalog import (
    CHASSIS_FRAMES,
    COSMETIC_VARIANTS,
    CRAFT_FLAG_ATTUNED,
    CRAFT_FLAG_REQUIRES_ATTUNEMENT,
    PLANETARY_SET_BONUSES,
    PURIFY_BASE_COST,
    REFORGE_BASE_COST,
)
from .rules_attunement import is_item_effectively_attenuated


def list_cosmetic_variants(frame_key: str) -> list[dict]:
    """Return curated `CRAFT-6` cosmetic variants available for `frame_key`."""
    fkey = str(frame_key or '').strip().lower()
    variants = COSMETIC_VARIANTS.get(fkey) or {}
    return [{'cosmetic_id': cid, **dict(meta)} for cid, meta in variants.items()]


def resolve_cosmetic_variant(
    frame_key: str,
    cosmetic_id: str | None = None,
    *,
    game_id: str = 'k1',
) -> tuple[bool, str, dict | None]:
    """Resolve verified cosmetic resref + model_var (zero stat variance; empty `cosmetic_id` uses default)."""
    fkey = str(frame_key or '').strip().lower()
    frame = CHASSIS_FRAMES.get(fkey)
    if frame is None:
        return False, f"Unknown chassis frame '{frame_key}'.", None
    gid = 'k2' if str(game_id or 'k1').strip().lower() == 'k2' else 'k1'
    rkey = 'k2_resref' if gid == 'k2' else 'k1_resref'
    ckey = str(cosmetic_id or '').strip().lower()
    if not ckey:
        return True, '', {
            'cosmetic_id': '',
            'label': 'Default Style',
            'resref': str(frame[rkey]).lower(),
            'model_var': int(frame.get('model_var', -1)),
            'texture_var': int(frame.get('texture_var', -1)),
        }
    entry = (COSMETIC_VARIANTS.get(fkey) or {}).get(ckey)
    if entry is None:
        return False, f"Unknown cosmetic variant '{cosmetic_id}' for '{fkey}'.", None
    return True, '', {
        'cosmetic_id': ckey,
        'label': str(entry['label']),
        'resref': str(entry[rkey]).lower(),
        'model_var': int(entry.get('model_var', -1)),
        'texture_var': int(entry.get('texture_var', -1)),
    }


def validate_cosmetic_pair(
    frame_key: str,
    resref: str,
    model_var: int,
    *,
    texture_var: int | None = None,
    game_id: str = 'k1',
) -> tuple[bool, str]:
    """Verify `(resref, model_var[, texture_var])` matches a curated retail tuple for `frame_key` (`CRAFT-6` negative gate)."""
    fkey = str(frame_key or '').strip().lower()
    frame = CHASSIS_FRAMES.get(fkey)
    if frame is None:
        return False, f"Unknown chassis frame '{frame_key}'."
    gid = 'k2' if str(game_id or 'k1').strip().lower() == 'k2' else 'k1'
    rkey = 'k2_resref' if gid == 'k2' else 'k1_resref'
    rr = str(resref or '').strip().lower()
    try:
        mv = int(model_var)
    except (TypeError, ValueError):
        return False, f"Invalid model_var '{model_var}'."
    allowed_triples: set[tuple[str, int, int]] = {
        (str(frame[rkey]).lower(), int(frame.get('model_var', -1)), int(frame.get('texture_var', -1))),
    }
    for entry in (COSMETIC_VARIANTS.get(fkey) or {}).values():
        allowed_triples.add(
            (str(entry[rkey]).lower(), int(entry.get('model_var', -1)), int(entry.get('texture_var', -1))),
        )
    if texture_var is None:
        if any((r, m) == (rr, mv) for r, m, _ in allowed_triples):
            return True, ''
        return False, f"Unverified cosmetic pair ({rr}, model_var={mv}) for '{fkey}' ({gid})."
    try:
        tv = int(texture_var)
    except (TypeError, ValueError):
        return False, f"Invalid texture_var '{texture_var}'."
    if (rr, mv, tv) in allowed_triples:
        return True, ''
    return False, f"Unverified cosmetic pair ({rr}, model_var={mv}, texture_var={tv}) for '{fkey}' ({gid})."


def reforge_cost_for(price_multiplier: float = 1.0, *, mode: str = 'essence') -> int:
    """Return defensive credit cost for Socket Reforging or Corruption Purifier."""
    m = str(mode or 'essence').strip().lower()
    base = PURIFY_BASE_COST if m == 'purify' else REFORGE_BASE_COST
    mult = max(1.0, float(price_multiplier or 1.0))
    return max(base, int(round(base * mult)))


def _canonical_set_planet(planet: str) -> str:
    low = str(planet or '').strip().lower()
    if not low:
        return ''
    for pname in PLANETARY_SET_BONUSES:
        if pname.lower() == low:
            return pname
    return ''


def _infer_frame_key_from_ledger(led: dict) -> str:
    if not isinstance(led, dict):
        return ''
    explicit = str(led.get('frame_key') or '').strip().lower()
    if explicit in CHASSIS_FRAMES:
        return explicit
    spec = led.get('forge_spec') if isinstance(led.get('forge_spec'), dict) else {}
    rr = str(spec.get('resref') or led.get('resref') or '').strip().lower()
    name_low = str(led.get('name') or '').strip().lower()
    if 'guard saber' in name_low or 'shortsaber' in name_low:
        return 'shortsaber'
    for fkey, frame in CHASSIS_FRAMES.items():
        if rr in (str(frame.get('k1_resref') or '').lower(), str(frame.get('k2_resref') or '').lower()):
            return fkey
    for fkey, variants in COSMETIC_VARIANTS.items():
        for entry in variants.values():
            if rr in (str(entry.get('k1_resref') or '').lower(), str(entry.get('k2_resref') or '').lower()):
                return fkey
    return ''


def evaluate_crafted_set_bonuses(
    equipped_items: list[dict],
    crafted_ledger: dict[str, dict],
    *,
    gear_attunement_enabled: bool = False,
) -> dict:
    """Compute active capped 2-piece / 4-piece planetary crafted set synergies from worn gear (`CRAFT-6`)."""
    counts: dict[str, int] = {}
    excluded_worn: list[str] = []
    excluded_unkeyed: list[str] = []
    seen_cids: set[str] = set()

    for it in (equipped_items or ()):
        if not isinstance(it, dict) or not it.get('equipped'):
            continue
        cid = str(it.get('craftId') or it.get('craft_id') or '').strip()
        if not cid or cid in seen_cids:
            continue
        led = (crafted_ledger or {}).get(cid)
        if not isinstance(led, dict):
            continue
        seen_cids.add(cid)

        planet = _canonical_set_planet(
            str(it.get('set_planet') or it.get('setPlanet') or led.get('set_planet') or '')
        )
        if not planet:
            continue

        dur = int(it['durability']) if it.get('durability') is not None else int(
            led['durability'] if led.get('durability') is not None else 100
        )
        live_flags = int(it.get('craftFlags') or it.get('flags') or 0)
        led_flags = int(led.get('flags') or 0)
        req_att = bool(
            led.get('requires_attunement')
            or (led_flags & CRAFT_FLAG_REQUIRES_ATTUNEMENT)
            or (live_flags & CRAFT_FLAG_REQUIRES_ATTUNEMENT)
        )
        is_att = bool(
            led.get('attuned')
            or (led_flags & CRAFT_FLAG_ATTUNED)
            or (live_flags & CRAFT_FLAG_ATTUNED)
        )
        if dur < 20:
            excluded_worn.append(cid)
            continue
        if is_item_effectively_attenuated(
            {'durability': dur, 'requires_attunement': req_att, 'attuned': is_att},
            gear_attunement_enabled=bool(gear_attunement_enabled),
        ):
            excluded_unkeyed.append(cid)
            continue
        counts[planet] = counts.get(planet, 0) + 1

    active_sets: list[dict] = []
    best_by_key: dict[tuple[str, str], dict] = {}
    for planet in sorted(counts):
        cnt = counts[planet]
        sdef = PLANETARY_SET_BONUSES.get(planet)
        if not sdef or cnt < 2:
            continue
        tiers = [2]
        bonuses = [dict(sdef['2pc'])]
        if cnt >= 4:
            tiers.append(4)
            bonuses.append(dict(sdef['4pc']))
        for b in bonuses:
            bkey = (str(b.get('kind') or ''), str(b.get('subtype') or ''))
            prev = best_by_key.get(bkey)
            if prev is None or int(b.get('value') or 0) > int(prev.get('value') or 0):
                best_by_key[bkey] = dict(b)
        active_sets.append({
            'planet': planet,
            'set_name': sdef['set_name'],
            'count': cnt,
            'tiers': tiers,
            'bonuses': bonuses,
        })

    return {
        'piece_counts': dict(sorted(counts.items())),
        'active_sets': active_sets,
        'active_bonuses': list(best_by_key.values()),
        'excluded_worn': excluded_worn,
        'excluded_unkeyed': excluded_unkeyed,
    }
