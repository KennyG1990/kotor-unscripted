"""Gear attunement (keyed gear) rules."""
from __future__ import annotations

from .catalog import (
    CRAFT_FLAG_ATTUNED,
    CRAFT_FLAG_REQUIRES_ATTUNEMENT,
    GEAR_ATTUNE_MAX_LEVEL_TABLE,
)


def gear_attune_enabled(daemon) -> bool:
    """Return True when the optional `gear_attunement_enabled` server rule is enabled."""
    return bool(getattr(getattr(daemon, 'config', None), 'gear_attunement_enabled', False))


def gear_attune_slots(level: int) -> int:
    """SW5e-aligned Keyed Gear slot count mirroring COMBAT-2 proficiency (+2..+6)."""
    lvl = max(1, int(level or 1))
    for cutoff, slots in GEAR_ATTUNE_MAX_LEVEL_TABLE:
        if lvl <= cutoff:
            return slots
    return 6


def gear_attune_cost(
    *,
    tier: str = 'Standard',
    quality: int = 0,
    catalyst_id: str | None = None,
    is_raid_unique: bool = False,
) -> int:
    """Slot cost: Standard/Fine/Superior = 1; Masterwork/Top/Catalyst/RAID-2 = 2."""
    if is_raid_unique or bool(catalyst_id) or int(quality or 0) >= 910:
        return 2
    t = str(tier or '').strip()
    if t == 'Masterwork' or (t == 'Corrupted' and int(quality or 0) >= 850):
        return 2
    return 1


def item_requires_gear_attune(
    *,
    gear_attunement_enabled: bool = False,
    tier: str = 'Standard',
    quality: int = 0,
    props=(),
    frame_key: str = '',
    catalyst_id: str | None = None,
    crystal_grade: str = '',
    implant_modules: int = 0,
    is_raid_unique: bool = False,
    is_forged: bool = True,
) -> bool:
    """Return True iff `gear_attunement_enabled` is on and the item qualifies for keying."""
    if not gear_attunement_enabled:
        return False
    if not is_forged and not is_raid_unique:
        return False
    if is_raid_unique or bool(catalyst_id):
        return True
    t = str(tier or '').strip()
    q = int(quality or 0)
    if t == 'Masterwork' or q >= 850:
        return True
    if any(isinstance(p, dict) and p.get('kind') == 'bonus_feat' for p in (props or ())):
        return True
    if str(crystal_grade or '').strip().lower() in ('journeyman', 'adept', 'master', 'ancient'):
        return True
    if int(implant_modules or 0) >= 3:
        return True
    if str(frame_key or '').strip().lower() in ('lightsaber', 'shortsaber') and q >= 720 and t not in ('Degraded', 'Corrupted'):
        return True
    return False


def is_item_effectively_attenuated(item_meta: dict, *, gear_attunement_enabled: bool = False) -> bool:
    """True when durability < 20 OR (rule enabled and item requires keying without being keyed)."""
    if not isinstance(item_meta, dict):
        return False
    dur = int(item_meta.get('durability') if item_meta.get('durability') is not None else 100)
    if dur < 20:
        return True
    if not gear_attunement_enabled:
        return False
    flags = int(item_meta.get('flags') or 0)
    req = bool(item_meta.get('requires_attunement') or (flags & CRAFT_FLAG_REQUIRES_ATTUNEMENT))
    if not req:
        return False
    keyed = bool(item_meta.get('attuned') or (flags & CRAFT_FLAG_ATTUNED))
    return not keyed


def gear_attune_companion_check(
    level: int,
    items: list[dict],
    *,
    gear_attunement_enabled: bool = True,
) -> dict:
    """Evaluate Keyed Gear slot budget for Player2 companion equipment (`kotor_player2/` only)."""
    cap = gear_attune_slots(level)
    if not gear_attunement_enabled:
        return {'cap': cap, 'used': 0, 'within_cap': True, 'overflow_ids': []}
    keyed = [
        it for it in (items or ())
        if isinstance(it, dict)
        and (it.get('requires_attunement') or (int(it.get('flags') or 0) & CRAFT_FLAG_REQUIRES_ATTUNEMENT))
        and (it.get('attuned') or (int(it.get('flags') or 0) & CRAFT_FLAG_ATTUNED))
    ]
    used = sum(
        gear_attune_cost(
            tier=str(it.get('tier') or 'Standard'),
            quality=int(it.get('quality') or 0),
            catalyst_id=it.get('catalyst_id'),
            is_raid_unique=bool(it.get('is_raid_unique')),
        )
        for it in keyed
    )
    overflow_ids: list[str] = []
    if used > cap:
        running = used
        for it in sorted(keyed, key=lambda r: float(r.get('attuned_at') or 0.0), reverse=True):
            if running <= cap:
                break
            cost = gear_attune_cost(
                tier=str(it.get('tier') or 'Standard'),
                quality=int(it.get('quality') or 0),
                catalyst_id=it.get('catalyst_id'),
                is_raid_unique=bool(it.get('is_raid_unique')),
            )
            running -= cost
            overflow_ids.append(str(it.get('craft_id') or it.get('resref') or ''))
    return {'cap': cap, 'used': used, 'within_cap': used <= cap, 'overflow_ids': overflow_ids}


def strip_forge_spec_attuned(spec: dict) -> dict:
    """Return a shallow copy of a forge_spec dict with CRAFT_FLAG_ATTUNED cleared."""
    out = dict(spec)
    if 'flags' in out:
        out['flags'] = int(out.get('flags') or 0) & ~CRAFT_FLAG_ATTUNED
    return out


def strip_forged_metadata_attuned(meta: dict | None) -> dict:
    """Return a copy of vault/market metadata with any embedded forge_spec unattuned."""
    out = dict(meta) if isinstance(meta, dict) else {}
    if isinstance(out.get('forge_spec'), dict):
        out['forge_spec'] = strip_forge_spec_attuned(out['forge_spec'])
    return out


def sync_forged_live_flags(spec: dict, live_flags: int | None) -> int:
    """Merge live non-attuned C++ craft bits onto saved ledger flags and clear CRAFT_FLAG_ATTUNED."""
    saved = int(spec.get('flags') or 0)
    if spec.get('requires_attunement') is True:
        saved |= CRAFT_FLAG_REQUIRES_ATTUNEMENT
    if type(live_flags) is int:
        return ((saved & ~7) | (live_flags & 7)) & ~CRAFT_FLAG_ATTUNED
    return saved & ~CRAFT_FLAG_ATTUNED
