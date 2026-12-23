"""KotOR-native creature trait packages (`FOE-1`, SW5e-derived) for World Director spawns."""
from __future__ import annotations

import base64
import json


def _dmg_immun(subtype: str, value: int = 50) -> dict:
    return {'kind': 'damage_immunity_pct', 'subtype': subtype, 'value': int(value)}


def _cond_immun(subtype: str) -> dict:
    return {'kind': 'immunity', 'subtype': subtype}


# Ordered most-specific token first (e.g. 'g_rakghoul02' / 'hulking' before 'rakghoul').
CREATURE_TRAITS: dict[str, dict] = {
    'teren': {
        'con_mod': 4,
        'hide': (
            _dmg_immun('bludgeoning', 50),
            _dmg_immun('piercing', 50),
            _dmg_immun('slashing', 50),
            _dmg_immun('energy', 50),
            _dmg_immun('ion', 50),
            {'kind': 'save_edge', 'subtype': 'vs_force_power', 'value': 'adv'},
        ),
        'claws': (
            {'kind': 'on_hit', 'subtype': 'poison', 'value': 15, 'param': 3},
        ),
    },
    'g_rakghoul02': {
        'con_mod': 3,
        'claws': (
            {'kind': 'on_hit', 'subtype': 'ability_drain', 'value': 13, 'param': 'con'},
        ),
    },
    'hulking': {
        'con_mod': 3,
        'claws': (
            {'kind': 'on_hit', 'subtype': 'ability_drain', 'value': 13, 'param': 'con'},
        ),
    },
    'rakghoul': {
        'con_mod': 2,
        'claws': (
            {'kind': 'on_hit', 'subtype': 'ability_drain', 'value': 12, 'param': 'con'},
        ),
    },
    'tukata': {
        'con_mod': 3,
        'claws': (
            {'kind': 'on_hit', 'subtype': 'poison', 'value': 13, 'param': 3},
        ),
    },
    'kath': {
        'con_mod': 2,
        'pack_tactics': True,
    },
    'gizka': {
        'con_mod': 0,
        'hide': (
            _cond_immun('mind_affecting'),
            _cond_immun('fear'),
            _cond_immun('paralysis'),
            _cond_immun('stun'),
        ),
        'no_heal': True,
        'half_damage_when_bloodied': True,
    },
    'mynock': {
        'con_mod': 1,
        # Keep all percentage immunities on hide (single cArmour slot) and boolean
        # condition immunities split across hide + claws so multi-claw templates never
        # sum DamageImmunityIncrease across both cWeaponL and cWeaponR.
        'hide': (
            _dmg_immun('bludgeoning', 50),
            _dmg_immun('piercing', 50),
            _dmg_immun('slashing', 50),
            _dmg_immun('energy', 50),
            _cond_immun('mind_affecting'),
            _cond_immun('fear'),
        ),
        'claws': (
            _cond_immun('paralysis'),
            _cond_immun('stun'),
        ),
        'pack_tactics': True,
        'no_heal': True,
        'half_damage_when_bloodied': True,
    },
}


def compute_trait_dc(floor_dc: int, target_level: int | None = None, con_mod: int = 2) -> int:
    """Scale on-hit DC by target_level/Con mod with SW5e floor and NPC max cap 40."""
    floor_v = max(10, min(40, int(floor_dc)))
    if target_level is None or int(target_level) <= 0:
        return floor_v
    lvl = max(1, min(50, int(target_level)))
    scaled = 10 + (lvl // 2) + int(con_mod)
    return max(floor_v, min(40, scaled))


def match_creature_traits(template: str) -> tuple[str, dict] | None:
    """Return the first matching (token, spec) pair for template, or None."""
    low = str(template or '').strip().lower()
    if not low:
        return None
    for token, spec in CREATURE_TRAITS.items():
        if token in low:
            return token, spec
    return None


def _scale_props(props: tuple[dict, ...] | list[dict], *, target_level: int | None, con_mod: int) -> list[dict]:
    out: list[dict] = []
    for raw in props:
        prop = dict(raw)
        if prop.get('kind') == 'on_hit' and 'value' in prop:
            prop['value'] = compute_trait_dc(prop['value'], target_level=target_level, con_mod=con_mod)
        out.append(prop)
    return out


def build_creature_trait_payload(template: str, *, target_level: int | None = None) -> dict | None:
    """Build an npc_trait JSON payload for template with level-scaled DCs, or None."""
    hit = match_creature_traits(template)
    if hit is None:
        return None
    _, spec = hit
    con_mod = int(spec.get('con_mod', 2))
    payload: dict = {}
    if spec.get('hide'):
        payload['hide'] = _scale_props(spec['hide'], target_level=target_level, con_mod=con_mod)
    if spec.get('claws'):
        payload['claws'] = _scale_props(spec['claws'], target_level=target_level, con_mod=con_mod)
    for flag in ('pack_tactics', 'no_heal', 'half_damage_when_bloodied'):
        if flag in spec:
            payload[flag] = bool(spec[flag])
    return payload


def encode_trait_payload(payload: dict) -> str:
    """Encode an npc_trait payload dict as URL-safe/standard base64 UTF-8 JSON."""
    raw = json.dumps(payload, separators=(',', ':')).encode('utf-8')
    return base64.b64encode(raw).decode('ascii')
