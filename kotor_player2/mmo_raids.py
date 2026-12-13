"""MMO End-Game Raids, Multi-Path Account Attunement (RAID-1), Non-BiS Rewards (RAID-2), and Ops Groups (GROUP-1)."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import random
import threading
import time

from .mmo_server import item_receipt, travel_profiles
from . import boss_checks as checks_mod, cluster_store as store_mod, factions as factions_mod, mmo_crafting as craft_mod, mmo_economy as econ


RAID_ZONE_TO_KEY: dict[str, str] = {
    'raid_leviathan': 'leviathan',
    'raid_star_forge': 'star_forge',
    'raid_ravager': 'ravager',
    'raid_trayus': 'trayus',
    'raid_revan': 'revan',
}

RAID_KEY_TO_ZONE: dict[str, str] = {v: k for k, v in RAID_ZONE_TO_KEY.items()}

RAID_ATTUNEMENT_SPECS: dict[str, dict] = {
    'leviathan': {
        'key': 'leviathan',
        'zone_id': 'raid_leviathan',
        'title': 'Interdictor Leviathan',
        'key_id': 'transponder_leviathan',
        'key_name': 'Hyperspace Transponder: Leviathan',
        'core_tier': 'salvage_core_t2',
        'prereq_echo': None,
    },
    'star_forge': {
        'key': 'star_forge',
        'zone_id': 'raid_star_forge',
        'title': 'The Star Forge',
        'key_id': 'transponder_star_forge',
        'key_name': 'Hyperspace Transponder: Star Forge',
        'core_tier': 'salvage_core_t2',
        'prereq_echo': None,
    },
    'ravager': {
        'key': 'ravager',
        'zone_id': 'raid_ravager',
        'title': 'The Ravager',
        'key_id': 'transponder_ravager',
        'key_name': 'Hyperspace Transponder: Ravager',
        'core_tier': 'salvage_core_t2',
        'prereq_echo': 'star_forge',
    },
    'trayus': {
        'key': 'trayus',
        'zone_id': 'raid_trayus',
        'title': 'Malachor V - Trayus Core',
        'key_id': 'transponder_trayus',
        'key_name': 'Hyperspace Transponder: Trayus Core',
        'core_tier': 'salvage_core_t2',
        'prereq_echo': 'ravager',
    },
    'revan': {
        'key': 'revan',
        'zone_id': 'raid_revan',
        'title': 'Korriban Secret Tomb (Revan)',
        'key_id': 'transponder_revan',
        'key_name': 'Apex Hyperspace Transponder: Revan',
        'core_tier': 'salvage_core_t3',
        'prereq_echo': 'all_echoes',
    },
}

RAID_KEY_ALIASES: dict[str, str] = {
    'lev': 'leviathan',
    'leviathan': 'leviathan',
    'raid_leviathan': 'leviathan',
    'sf': 'star_forge',
    'starforge': 'star_forge',
    'star_forge': 'star_forge',
    'raid_star_forge': 'star_forge',
    'rav': 'ravager',
    'ravager': 'ravager',
    'raid_ravager': 'ravager',
    'trayus': 'trayus',
    'malachor': 'trayus',
    'raid_trayus': 'trayus',
    'revan': 'revan',
    'apex': 'revan',
    'raid_revan': 'revan',
}

ALL_ECHO_KEYS: tuple[str, ...] = ('star_forge', 'ravager', 'malachor', 'rift')


def raid_key_for_zone(zone_id: str) -> str | None:
    return RAID_ZONE_TO_KEY.get(str(zone_id or '').strip().lower())


def resolve_raid_key(query: str) -> str | None:
    clean = str(query or '').strip().lower().replace('-', '_').replace(' ', '_')
    if not clean:
        return None
    if clean in RAID_ATTUNEMENT_SPECS:
        return clean
    return RAID_KEY_ALIASES.get(clean)


def evaluate_attunement(prec: dict | None, raid_key: str) -> dict:
    """Evaluate account-wide attunement status and next unlock paths for `raid_key`."""
    spec = RAID_ATTUNEMENT_SPECS.get(str(raid_key or '').strip().lower())
    if spec is None:
        return {
            'unlocked': True,
            'source': 'non_raid',
            'faction_ok': True,
            'fp_ok': True,
            'prereq_ok': True,
            'missing_summary': '',
            'paths': [],
        }

    p = prec if isinstance(prec, dict) else {}
    persisted = {str(x).strip().lower() for x in (p.get('raid_attunements') or ()) if x}
    echoes = {str(x).strip().lower() for x in (p.get('revan_echoes') or ()) if x}
    rkey = spec['key']

    if rkey in persisted:
        return {
            'unlocked': True,
            'source': 'persisted',
            'faction_ok': True,
            'fp_ok': True,
            'prereq_ok': True,
            'missing_summary': '',
            'paths': ['Unlocked (Account-Wide)'],
        }

    prereq_echo = spec['prereq_echo']
    if rkey == 'revan':
        all_4 = set(ALL_ECHO_KEYS).issubset(echoes)
        missing_echoes = [k for k in ALL_ECHO_KEYS if k not in echoes]
        return {
            'unlocked': all_4,
            'source': 'revan_echoes' if all_4 else '',
            'faction_ok': False,
            'fp_ok': all_4,
            'prereq_ok': all_4,
            'missing_summary': (
                f"Need Revan Echoes ({', '.join(missing_echoes)}) OR an Apex Transponder Key"
                if not all_4
                else ''
            ),
            'paths': [
                f"Revan Echoes ({4 - len(missing_echoes)}/4)",
                "Craft an Apex Transponder Key",
            ],
        }

    if prereq_echo == 'star_forge':
        prereq_ok = ('star_forge' in echoes) or int(p.get('raid_clears') or 0) >= 1
    elif prereq_echo == 'ravager':
        prereq_ok = ('ravager' in echoes) or ('star_forge' in echoes)
    else:
        prereq_ok = True

    hidden_done = [str(f).strip().lower() for f in (p.get('hidden_completed') or ()) if f]
    faction_ok = False
    for fid in hidden_done:
        if factions_mod.can_access_faction_feature(p, fid, min_rep=250)[0]:
            faction_ok = True
            break

    fp_ok = bool(p.get('fp_enclave_mastery')) or int(p.get('flashpoint_clears') or 0) >= 1
    unlocked = bool(prereq_ok and (faction_ok or fp_ok))

    missing_parts = []
    if not prereq_ok:
        missing_parts.append(f"clear {prereq_echo} echo")
    if not (faction_ok or fp_ok):
        missing_parts.append("fp_enclave mastery OR Faction Rank 2+Hidden")
    missing_summary = ' & '.join(missing_parts) + " (or a Transponder Key)" if missing_parts else ''

    src = ''
    if unlocked:
        src = 'faction_arc' if faction_ok else 'flashpoint_mastery'
    return {
        'unlocked': unlocked,
        'source': src,
        'faction_ok': bool(prereq_ok and faction_ok),
        'fp_ok': bool(prereq_ok and fp_ok),
        'prereq_ok': prereq_ok,
        'missing_summary': missing_summary,
        'paths': [
            'Faction Rank 2 (250+ rep) + Hidden Quest',
            'Flashpoint Enclave Stage 4 Mastery',
            "Craft & bind a Transponder Key",
        ],
    }


def grant_attunement(daemon, pname: str, raid_key: str, *, source: str = 'key') -> bool:
    """Persist account-wide attunement for `raid_key` onto `players.json` atomically."""
    spec = RAID_ATTUNEMENT_SPECS.get(str(raid_key or '').strip().lower())
    if spec is None or not pname:
        return False
    prec = daemon._ensure_player(pname, refresh_from_disk=True, mark_dirty=True)
    return _record_attunement(daemon, pname, spec, prec)


def _record_attunement(daemon, pname, spec, prec):
    att = list(prec.get('raid_attunements') or ())
    rkey = spec['key']
    added = rkey not in att
    if added:
        att.append(rkey)
        prec['raid_attunements'] = sorted(set(att))
        daemon._dirty_players.add(pname)
        travel_profiles.save(daemon, [pname])
    return added


def ensure_attunement_persisted(daemon, pname: str, raid_key: str, *, profile=None) -> dict:
    """Evaluate attunement and persist earned Faction/FP/Echo unlocks into `raid_attunements`."""
    prec = travel_profiles.read(daemon, pname) if profile is None else profile
    ev = evaluate_attunement(prec, raid_key)
    if ev['unlocked'] and ev['source'] != 'persisted':
        _record_attunement(daemon, pname, RAID_ATTUNEMENT_SPECS[raid_key.strip().lower()], prec)
    return ev


def use_transponder_key(daemon, pname: str, query: str) -> tuple[bool, str]:
    """Atomically consume one crafted Hyperspace Transponder Key and unlock its raid tier."""
    rkey = resolve_raid_key(query)
    if rkey is None:
        opts = ', '.join(RAID_ATTUNEMENT_SPECS.keys())
        return False, f"{pname}: unknown raid '{query}'. Options: {opts}."
    spec = RAID_ATTUNEMENT_SPECS[rkey]
    prec = daemon._ensure_player(pname, refresh_from_disk=True)
    if rkey in {str(x).lower() for x in (prec.get('raid_attunements') or ())}:
        return False, f"{pname}: already attuned to {spec['title']} (key saved)."

    cmgr = getattr(daemon, 'craft_mgr', None)
    if cmgr is None:
        return False, f"{pname}: crafting manager unavailable."

    with cmgr.lock:
        cmgr._load_unlocked()
        rec = cmgr._ensure_crafter_unlocked(pname)
        keys = rec['transponder_keys']
        have = int(keys.get(rkey) or 0)
        if have < 1:
            return False, f"{pname}: no {spec['key_name']} held."
        if have == 1:
            keys.pop(rkey, None)
        else:
            keys[rkey] = have - 1
        cmgr._save_unlocked()
        try:
            grant_attunement(daemon, pname, rkey, source='transponder_key')
        except Exception:
            keys[rkey] = have
            cmgr._save_unlocked()
            raise

    return True, f"[RAID ATTUNED] {pname} bound {spec['key_name']} — {spec['title']} permanently unlocked!"


def check_raid_attunement_gate(daemon, dest_zone_id: str, speaker: str, actor_c, names=None) -> tuple[bool, str]:
    """Return `(blocked, msg)` when `enforce_raid_attunement` is enabled and any hero lacks attunement."""
    cfg = getattr(daemon, 'config', None)
    if not getattr(cfg, 'enforce_raid_attunement', False):
        return False, ''
    rkey = raid_key_for_zone(dest_zone_id)
    if rkey is None:
        return False, ''
    spec = RAID_ATTUNEMENT_SPECS[rkey]
    check_names = list(names or ()) or [speaker]
    missing: list[str] = []
    try:
        profiles = {name: travel_profiles.read(daemon, name) for name in check_names if name}
        for pname, prec in profiles.items():
            ev = evaluate_attunement(prec, rkey)
            if not ev['unlocked']:
                missing.append(f"{pname}: {ev['missing_summary']}")
            elif ev['source'] != 'persisted':
                _record_attunement(daemon, pname, spec, prec)
    except travel_profiles.Paused:
        return True, '[RAID ATTUNE] Travel paused. Check character progress.'
    if not missing:
        return False, ''
    msg = f"[RAID ATTUNE] {spec['title']} locked for {'; '.join(missing)}. Check the Comlink's raid attunement screen."
    return True, msg


def format_attunement_status(daemon, pname: str, query: str = '') -> str:
    try:
        return _format_attunement_status(daemon, pname, query)
    except travel_profiles.Paused:
        return '[ATTUNE] Tracker paused. Check character progress.'


def _format_attunement_status(daemon, pname, query):
    prec = travel_profiles.read(daemon, pname)
    rkey = resolve_raid_key(query) if query.strip() else None
    if query.strip() and rkey is None:
        return f"{pname}: unknown raid '{query}'. Options: {', '.join(RAID_ATTUNEMENT_SPECS)}."
    if rkey is not None:
        spec = RAID_ATTUNEMENT_SPECS[rkey]
        ev = ensure_attunement_persisted(daemon, pname, rkey, profile=prec)
        cmgr = getattr(daemon, 'craft_mgr', None)
        keys = 0
        if cmgr is not None:
            with cmgr.lock:
                cmgr._load_unlocked()
                keys = int(cmgr._ensure_crafter_unlocked(pname)['transponder_keys'].get(rkey) or 0)
        state = f"UNLOCKED ({ev['source']})" if ev['unlocked'] else f"LOCKED ({ev['missing_summary']})"
        return f"[ATTUNE {rkey.upper()}] {spec['title']}: {state} | Keys held: {keys}"

    bits = []
    for rk, spec in RAID_ATTUNEMENT_SPECS.items():
        ev = ensure_attunement_persisted(daemon, pname, rk, profile=prec)
        bits.append(f"{rk}:{'OK' if ev['unlocked'] else 'LOCK'}")
    return f"[ATTUNE] {pname}: {' | '.join(bits)}"


# ---------------------------------------------------------------------------
# RAID-2: Non-BiS Raid Drops (BoP Catalysts, Tradeable Schematics, Trophies)
# ---------------------------------------------------------------------------

RAID_SCHEMATIC_IDS: dict[str, str] = {
    f'blueprint_{slug}': slug for slug in craft_mod.VARIANT_SCHEMATICS
}

# Pooled schematics (the krayt hunt's) drop only from their own source.
ALL_RAID_SCHEMATIC_IDS: tuple[str, ...] = tuple(
    bp for bp, slug in RAID_SCHEMATIC_IDS.items() if not craft_mod.VARIANT_SCHEMATICS[slug].get('pool')
)
KRAYT_SCHEMATIC_IDS: tuple[str, ...] = tuple(
    bp for bp, slug in RAID_SCHEMATIC_IDS.items() if craft_mod.VARIANT_SCHEMATICS[slug].get('pool') == 'krayt'
)

RAID_REWARD_TABLES: dict[str, dict] = {
    'fp_enclave': {
        'physical_k1': ('g_w_lghtsbr01', 'g_w_sbrcrstl02'),
        'physical_k2': ('g_w_lghtsbr01', 'u_l_crys_02'),
        'catalysts': (),
        'salvage_core': 'salvage_core_t2',
        'schematics_pool': ('blueprint_sun_crusher_saber', 'blueprint_czerka_ion_carbine'),
        'trophy': 'Archon Vaelor Holocron',
        'title': 'Enclave Breacher',
        'grants_fp_mastery': True,
    },
    'raid_leviathan': {
        'physical_k1': ('g_w_vbroswrd03', 'g_w_dsrptpstl001'),
        'physical_k2': ('w_melee_10', 'w_blaste_10'),
        'catalysts': (('star_forge_alloy', 1),),
        'salvage_core': 'salvage_core_t2',
        'schematics_pool': ('blueprint_mandalorian_beskargam', 'blueprint_czerka_ion_carbine'),
        'trophy': 'Leviathan Bridge Emblem',
        'title': 'Leviathan Raider',
    },
    'raid_star_forge': {
        'physical_k1': ('g_a_kghtrobe01', 'g_w_rptnblstr01'),
        'physical_k2': ('a_robe_05', 'w_blaste_05'),
        'catalysts': (('star_forge_alloy', 1),),
        'salvage_core': 'salvage_core_t3',
        'schematics_pool': ('blueprint_sun_crusher_saber', 'blueprint_mandalorian_beskargam'),
        'trophy': 'Malak Mask Pedestal',
        'title': 'Forgebreaker',
    },
    'raid_star_forge_hm': {
        'physical_k1': ('g_a_kghtrobe01', 'g_w_sbrcrstl16'),
        'physical_k2': ('a_robe_05', 'u_l_crys_10'),
        'catalysts': (('star_forge_alloy', 1), ('nihilus_void_essence', 1)),
        'salvage_core': 'salvage_core_t3',
        'schematics_pool': ('blueprint_sun_crusher_saber', 'blueprint_arc_caster_robe'),
        'trophy': 'Star Forge Crucible Crest',
        'title': 'Crucible Conqueror',
    },
    'raid_ravager': {
        'physical_k1': ('g_a_class7001', 'g_w_sbrcrstl16'),
        'physical_k2': ('a_heavy_06', 'u_l_crys_10'),
        'catalysts': (('nihilus_void_essence', 1),),
        'salvage_core': 'salvage_core_t3',
        'schematics_pool': ('blueprint_arc_caster_robe', 'blueprint_mandalorian_beskargam'),
        'trophy': 'Ravager Holocron',
        'title': 'Void-Slayer',
    },
    'raid_trayus': {
        'physical_k1': ('g_w_lghtsbr04', 'g_w_sbrcrstl02'),
        'physical_k2': ('g_w_lghtsbr04', 'u_l_crys_02'),
        'catalysts': (('malachor_conduit', 1),),
        'salvage_core': 'salvage_core_t3',
        'schematics_pool': ('blueprint_arc_caster_robe', 'blueprint_czerka_ion_carbine'),
        'trophy': 'Trayus Storm Core',
        'title': 'Echo of Malachor',
    },
    'raid_revan': {
        'physical_k1': ('g_a_kghtrobe01', 'g_w_lghtsbr04', 'g_w_sbrcrstl16'),
        'physical_k2': ('a_robe_05', 'g_w_lghtsbr04', 'u_l_crys_10'),
        'catalysts': (('star_forge_alloy', 1), ('nihilus_void_essence', 1), ('malachor_conduit', 1)),
        'salvage_core': 'salvage_core_t3',
        'schematics_pool': ALL_RAID_SCHEMATIC_IDS,
        'trophy': 'Revan Reborn Mask Shrine',
        'title': 'Bane of the Revanchist',
    },
}

WORLD_BOSS_NON_BIS_LOOT_K1: tuple[tuple[str, str], ...] = (
    ('g_w_lghtsbr01', 'Enclave Lightsaber Chassis'),
    ('g_w_sbrcrstl02', 'Damind Saber Crystal'),
    ('g_w_sbrcrstl16', 'Velmorite Saber Crystal'),
    ('g_a_kghtrobe01', 'Jedi Knight Robe Chassis'),
    ('g_a_class8001', 'Battle Armor Plate Chassis'),
    ('g_w_dsrptpstl001', 'Disruptor Pistol Chassis'),
)

WORLD_BOSS_NON_BIS_LOOT_K2: tuple[tuple[str, str], ...] = (
    ('g_w_lghtsbr01', 'Enclave Lightsaber Chassis'),
    ('u_l_crys_02', 'Damind Focusing Crystal'),
    ('u_l_crys_10', 'Upari Saber Crystal'),
    ('a_robe_05', 'Jedi Master Tunic Chassis'),
    ('a_heavy_10', 'Matrix Battle Armor Chassis'),
    ('w_blaste_10', 'Mandalorian Disintegrator Chassis'),
)


def resolve_schematic_id(query: str) -> str | None:
    low = str(query or '').strip().lower()
    if low in RAID_SCHEMATIC_IDS:
        return low
    if not low.startswith('blueprint_') and f'blueprint_{low}' in RAID_SCHEMATIC_IDS:
        return f'blueprint_{low}'
    for bp_id, slug in RAID_SCHEMATIC_IDS.items():
        spec = craft_mod.VARIANT_SCHEMATICS.get(slug) or {}
        if low and (low in bp_id or low in str(spec.get('name') or '').lower()):
            return bp_id
    return None


def _record_trophy_and_title(prec: dict, trophy: str, title: str, *, grants_fp_mastery: bool = False) -> None:
    if trophy:
        trophies = list(prec.get('raid_trophies') or ())
        if trophy not in trophies:
            trophies.append(trophy)
            prec['raid_trophies'] = trophies
    if title:
        titles = list(prec.get('raid_titles') or ())
        if title not in titles:
            titles.append(title)
            prec['raid_titles'] = titles
    if grants_fp_mastery:
        prec['fp_enclave_mastery'] = True
        att = list(prec.get('raid_attunements') or ())
        for base_rkey in ('leviathan', 'star_forge'):
            if base_rkey not in att:
                att.append(base_rkey)
        prec['raid_attunements'] = sorted(set(att))


def _deliver_gear(daemon, guest_entry, gname, templates):
    """One attempt per allowed item. A clear and a delivery are separate facts."""
    cid = (guest_entry or {}).get('id')
    target = str(int(cid)) if cid is not None else gname
    delivered, missing = [], []
    for tpl in dict.fromkeys(template.lower() for template in templates):
        if econ.is_raid_restricted(tpl):
            continue
        if daemon._give_item_to_guest(target, tpl, expected_name=gname) is True:
            delivered.append(tpl)
        else:
            missing.append(tpl)
    return tuple(delivered), tuple(missing)


def award_raid_rewards(daemon, guest_entry: dict, gname: str, encounter_key: str, *, rng=None, practice: bool = False) -> dict:
    """Grant non-BiS chassis, BoP Catalysts, tradeable Schematic scroll, Trophy, and Title."""
    if practice:
        return {}
    tbl = RAID_REWARD_TABLES.get(str(encounter_key or '').strip().lower()) or RAID_REWARD_TABLES['fp_enclave']
    gid = str(getattr(getattr(daemon, 'zone', None), 'game_id', 'k1') or 'k1').lower()
    phys_items = tuple(tbl['physical_k2'] if gid == 'k2' else tbl['physical_k1'])
    delivered, missing = _deliver_gear(daemon, guest_entry, gname, phys_items)

    r_rng = rng or getattr(daemon, 'rng', None) or random.Random(7)
    pool = tuple(tbl.get('schematics_pool') or ALL_RAID_SCHEMATIC_IDS)
    bp_id = r_rng.choice(pool) if pool else None

    cmgr = getattr(daemon, 'craft_mgr', None)
    cats_granted = []
    if cmgr is not None:
        core_tier = str(tbl.get('salvage_core') or 'salvage_core_t2')
        cmgr.grant_salvage_core(gname, core_tier, 1)
        for cat_id, qty in (tbl.get('catalysts') or ()):
            cmgr.grant_catalyst(gname, cat_id, qty)
            cats_granted.append(cat_id)
        if bp_id and hasattr(cmgr, 'grant_schematic_scroll'):
            cmgr.grant_schematic_scroll(gname, bp_id, 1)

    prec = daemon._ensure_player(gname, mark_dirty=True)
    _record_trophy_and_title(
        prec,
        str(tbl.get('trophy') or ''),
        str(tbl.get('title') or ''),
        grants_fp_mastery=bool(tbl.get('grants_fp_mastery')),
    )
    uniques = list(prec.get('uniques_earned') or [])
    for tpl in delivered:
        if tpl not in uniques:
            uniques.append(tpl)
    prec['uniques_earned'] = uniques
    daemon._dirty_players.add(gname)

    if missing:
        item_receipt.notify(daemon, guest_entry, gname,
                            f'Encounter cleared. Gear delivery unconfirmed for {len(missing)} of '
                            f'{len(delivered) + len(missing)} items. Check your inventory.')

    return {
        'items': delivered,
        'unconfirmed_items': missing,
        'catalysts': tuple(cats_granted),
        'schematic': bp_id,
        'trophy': str(tbl.get('trophy') or ''),
        'title': str(tbl.get('title') or ''),
    }


def award_world_boss_rewards(daemon, guest_entry: dict, gname: str, *, rng=None, practice: bool = False) -> dict:
    """Grant World Boss non-BiS chassis/crystal, tradeable Schematic scroll, Trophy, and materials."""
    if practice:
        return {}
    r_rng = rng or getattr(daemon, 'rng', None) or random.Random(11)
    gid = str(getattr(getattr(daemon, 'zone', None), 'game_id', 'k1') or 'k1').lower()
    table = WORLD_BOSS_NON_BIS_LOOT_K2 if gid == 'k2' else WORLD_BOSS_NON_BIS_LOOT_K1
    loot_tpl, loot_label = r_rng.choice(table)
    delivered, missing = _deliver_gear(daemon, guest_entry, gname, (loot_tpl,))

    bp_id = r_rng.choice(ALL_RAID_SCHEMATIC_IDS)
    cmgr = getattr(daemon, 'craft_mgr', None)
    planet = getattr(getattr(daemon, 'zone', None), 'planet', 'Dantooine') or 'Dantooine'
    if cmgr is not None:
        cmgr.grant_salvage_core(gname, 'salvage_core_t2', 1)
        sv = craft_mod.roll_planet_survey(cmgr.server_seed, planet, craft_mod.current_epoch_index())
        cmgr.add_material_lot(gname, 'crystal', planet, sv, 2)
        if hasattr(cmgr, 'grant_schematic_scroll'):
            cmgr.grant_schematic_scroll(gname, bp_id, 1)

    # GEARCHECK-1 decision 4: the next tier's wards drop from these bosses.
    ward = None
    zone_id = str(getattr(getattr(daemon, 'zone', None), 'zone_id', '') or '')
    if cmgr is not None and zone_id:
        from . import sandbox as sandbox_mod
        mode = getattr(getattr(daemon, 'config', None), 'galaxy_mode', 'k1')
        wards = checks_mod.wards_dropped_by(sandbox_mod.zone_target_level(zone_id, mode))
        if wards and r_rng.random() < checks_mod.WARD_DROP_CHANCE:
            ward = r_rng.choice(wards)
            if not cmgr.grant_essence(gname, ward, 1)[0]:
                ward = None

    boss_name = str((getattr(daemon, 'boss', None) or {}).get('name') or f'{planet} Apex')
    trophy = 'Krayt Skull' if planet.lower() == 'tatooine' else f'{boss_name} Trophy'
    prec = daemon._ensure_player(gname, mark_dirty=True)
    _record_trophy_and_title(prec, trophy, '')
    daemon._dirty_players.add(gname)

    return {
        'item': loot_tpl if delivered else None,
        'label': loot_label if delivered else None,
        'unconfirmed_items': missing,
        'schematic': bp_id,
        'trophy': trophy,
        'ward': ward,
    }


# ---------------------------------------------------------------------------
# EVENT-2: the recurring Krayt Dragon raid's personal loot
# ---------------------------------------------------------------------------

KRAYT_CATALYST_WEIGHTS: tuple[tuple[str, int], ...] = (
    ('krayt_dragon_pearl', 40),
    ('elder_krayt_scale', 30),
    ('krayt_venom_sac', 30),
)
KRAYT_PEARL_ID = 'krayt_dragon_pearl'
KRAYT_PEARL_PITY = 3  # three kills without a Pearl make the fourth a Pearl
KRAYT_GEAR_MIN_LEVEL = 45
KRAYT_CREDITS = 10000
KRAYT_REPUTATION = (('sand_people', 75), ('hunters_lodge', 75))
KRAYT_TROPHY = 'Krayt Skull'
KRAYT_TITLE = 'Krayt Slayer'


def roll_krayt_catalyst(rng, pearl_misses: int) -> str:
    """One krayt catalyst, weighted 40/30/30, or the Pearl once `KRAYT_PEARL_PITY` kills missed it."""
    if int(pearl_misses) >= KRAYT_PEARL_PITY:
        return KRAYT_PEARL_ID
    pick = rng.random() * sum(weight for _, weight in KRAYT_CATALYST_WEIGHTS)
    for cat_id, weight in KRAYT_CATALYST_WEIGHTS:
        if pick < weight:
            return cat_id
        pick -= weight
    return KRAYT_CATALYST_WEIGHTS[-1][0]


def award_krayt_hunt_rewards(daemon, guest_entry: dict, gname: str, *, level: int, rng=None) -> dict:
    """Pay one hunter for a krayt kill. Gear materials only at level 45+; everyone gets the rest."""
    r_rng = rng or getattr(daemon, 'rng', None) or random.Random(11)
    prec = daemon._ensure_player(gname, mark_dirty=True)
    out = {
        'credits': KRAYT_CREDITS,
        'core': None,
        'catalyst': None,
        'catalyst_name': '',
        'schematic': None,
        'trophy': KRAYT_TROPHY,
        'title': KRAYT_TITLE,
        'gear_eligible': int(level or 0) >= KRAYT_GEAR_MIN_LEVEL,
    }
    if hasattr(daemon, '_grant_xp_and_credits'):
        daemon._grant_xp_and_credits(guest_entry or {}, 0, KRAYT_CREDITS)
    for faction_id, delta in KRAYT_REPUTATION:
        factions_mod.apply_reputation_delta(prec, faction_id, delta)

    cmgr = getattr(daemon, 'craft_mgr', None)
    if out['gear_eligible'] and cmgr is not None:
        misses = int(prec.get('krayt_pearl_misses') or 0)
        cat_id = roll_krayt_catalyst(r_rng, misses)
        prec['krayt_pearl_misses'] = 0 if cat_id == KRAYT_PEARL_ID else misses + 1
        bp_id = r_rng.choice(KRAYT_SCHEMATIC_IDS)
        planet = getattr(getattr(daemon, 'zone', None), 'planet', '') or 'Tatooine'
        cmgr.grant_salvage_core(gname, 'salvage_core_t3', 1)
        survey = craft_mod.roll_planet_survey(cmgr.server_seed, planet, craft_mod.current_epoch_index())
        cmgr.add_material_lot(gname, 'crystal', planet, survey, 2)
        cmgr.grant_catalyst(gname, cat_id, 1)
        cmgr.grant_schematic_scroll(gname, bp_id, 1)
        out.update(
            core='salvage_core_t3',
            catalyst=cat_id,
            catalyst_name=craft_mod.RAID_CATALYSTS[cat_id]['name'],
            schematic=bp_id,
        )

    bounty = getattr(daemon, 'bounty_mgr', None)
    if bounty is not None and gname:
        bounty.record_progress(daemon, gname, 'elite', 1)
    _record_trophy_and_title(prec, KRAYT_TROPHY, KRAYT_TITLE)
    prec['krayt_kills'] = int(prec.get('krayt_kills') or 0) + 1
    daemon._dirty_players.add(gname)
    return out


# ---------------------------------------------------------------------------
# GROUP-1: 8-12 Player Multi-Squad Ops Raid Groups
# ---------------------------------------------------------------------------

MAX_OPS_SQUADS = 3
MAX_OPS_MEMBERS = 12
OPS_CPP_PARTY_OFFSET = 10000


class OpsGroupManager:
    """Manages 2-3 linked !party squads (up to 12 players) inside open raid arenas."""

    def __init__(self, server_dir: Path, lock: threading.RLock | None = None, *, cluster_store=None):
        self.server_dir = Path(server_dir)
        self.lock = lock if lock is not None else threading.RLock()
        self.cluster_store = (
            cluster_store
            if cluster_store is not None
            else store_mod.ClusterStore(self.server_dir, lock=self.lock, keep_open=False)
        )
        self.groups: dict[int, dict] = {}
        self.invites: dict[str, int] = {}
        self._next_ops_id = 1
        self._load()

    def _path(self) -> Path:
        return self.server_dir / 'ops_groups.json'

    def _load_unlocked(self) -> None:
        if self.cluster_store.lock is self.lock:
            groups, invites, next_id = self.cluster_store.load_ops_groups_unlocked()
        else:
            groups, invites, next_id = self.cluster_store.load_ops_groups()
        self.groups = groups
        self.invites = invites
        self._next_ops_id = max(1, int(next_id or 1))

    def _load(self) -> None:
        with self.lock:
            self._load_unlocked()

    def _save_unlocked(self) -> None:
        if self.cluster_store.lock is self.lock:
            self.cluster_store.save_ops_groups_unlocked(self.groups, self.invites, self._next_ops_id)
        else:
            self.cluster_store.save_ops_groups(self.groups, self.invites, self._next_ops_id)

    def _save(self) -> None:
        with self.lock:
            self._save_unlocked()

    @staticmethod
    def is_raid_zone(daemon) -> bool:
        return str(getattr(getattr(daemon, 'zone', None), 'kind', '') or '').strip().lower() == 'raid'

    @staticmethod
    def members_of(ops: dict | None) -> list[str]:
        if not isinstance(ops, dict):
            return []
        out: list[str] = []
        for sq in ops.get('squads') or ():
            for m in sq or ():
                if m not in out:
                    out.append(m)
        return out

    def _ops_of_unlocked(self, pname: str) -> dict | None:
        low = str(pname or '').strip().lower()
        if not low:
            return None
        for ops in self.groups.values():
            for m in self.members_of(ops):
                if m.lower() == low:
                    return ops
        return None

    def ops_of(self, pname: str) -> dict | None:
        with self.lock:
            self._load_unlocked()
            return self._ops_of_unlocked(pname)

    def same_ops(self, p1: str, p2: str) -> bool:
        with self.lock:
            self._load_unlocked()
            o1 = self._ops_of_unlocked(p1)
            o2 = self._ops_of_unlocked(p2)
            return bool(o1 and o2 and o1['id'] == o2['id'])

    def effective_cpp_party_id(self, daemon, pname: str, base_party_id: int) -> int:
        if not self.is_raid_zone(daemon):
            return int(base_party_id or 0)
        ops = self.ops_of(pname)
        if ops is not None:
            return OPS_CPP_PARTY_OFFSET + int(ops['id'])
        return int(base_party_id or 0)

    def blocks_ai_mercenaries(self, pname: str) -> bool:
        ops = self.ops_of(pname)
        return bool(ops is not None and len(self.members_of(ops)) > 4)

    def _prune_deleted_invites(self) -> None:
        self.invites = {k: oid for k, oid in self.invites.items() if oid in self.groups}

    def _create_unlocked(self, daemon, speaker: str) -> tuple[bool, str]:
        existing = self._ops_of_unlocked(speaker)
        if existing is not None:
            mems = self.members_of(existing)
            return False, f"{speaker}: already in Ops #{existing['id']} ({len(mems)}/{MAX_OPS_MEMBERS})."
        party = daemon._party_of(speaker)
        squad1 = list(party.get('members') or ())[:4] if party else [speaker]
        if speaker not in squad1:
            squad1.insert(0, speaker)
        oid = self._next_ops_id
        self._next_ops_id += 1
        ops = {
            'id': oid,
            'leader': speaker,
            'zone_id': str(getattr(daemon.zone, 'zone_id', '') or ''),
            'squads': [squad1[:4]],
        }
        self.groups[oid] = ops
        inv_drop = [k for k in self.invites if k.lower() == speaker.lower()]
        for k in inv_drop:
            self.invites.pop(k, None)
        self._save_unlocked()
        return True, f"[OPS #{oid}] {speaker} formed Ops Raid Group ({len(squad1)}/{MAX_OPS_MEMBERS}, 1/{MAX_OPS_SQUADS} squads)."

    def create(self, daemon, speaker: str) -> tuple[bool, str]:
        if not self.is_raid_zone(daemon):
            return (
                False,
                f"{speaker}: Ops Raid Groups can only be formed inside open raid arenas (parties stay at 4 here).",
            )
        with self.lock:
            self._load_unlocked()
            return self._create_unlocked(daemon, speaker)

    def invite(self, daemon, speaker: str, target_query: str, clients) -> tuple[bool, str]:
        if not self.is_raid_zone(daemon):
            return (
                False,
                f"{speaker}: Ops Raid Groups can only be formed inside open raid arenas (parties stay at 4 here).",
            )
        q = str(target_query or '').strip()
        if not q:
            return False, f"{speaker}: name a player to invite."
        target_c = daemon._find_guest_by_name(clients, q) if hasattr(daemon, '_find_guest_by_name') else None
        if not target_c:
            return False, f"{speaker}: no connected player matching '{q}'."
        tname = ((target_c.get('guest') or {}).get('name') or target_c.get('name') or '').strip()
        if not tname or tname.lower() == speaker.lower():
            return False, f"{speaker}: cannot Ops-invite yourself."

        with self.lock:
            self._load_unlocked()
            if self._ops_of_unlocked(tname) is not None:
                return False, f"{speaker}: {tname} is already in an Ops Raid Group."
            ops = self._ops_of_unlocked(speaker)
            if ops is None:
                ok_c, msg_c = self._create_unlocked(daemon, speaker)
                if not ok_c:
                    return False, msg_c
                ops = self._ops_of_unlocked(speaker)
            if ops['leader'].lower() != speaker.lower():
                return False, f"{speaker}: only Ops Leader {ops['leader']} can invite."

            cur_mems = self.members_of(ops)
            t_party = daemon._party_of(tname)
            if t_party and t_party.get('leader', '').lower() == tname.lower():
                incoming = [m for m in t_party.get('members', ()) if m not in cur_mems]
                need_new_squad = len(incoming) > 1
            else:
                incoming = [tname]
                need_new_squad = all(len(sq) >= 4 for sq in ops['squads'])

            if len(cur_mems) + len(incoming) > MAX_OPS_MEMBERS:
                return False, f"{speaker}: Ops #{ops['id']} would exceed {MAX_OPS_MEMBERS} players ({len(cur_mems)}/{MAX_OPS_MEMBERS})."
            if need_new_squad and len(ops['squads']) >= MAX_OPS_SQUADS:
                return False, f"{speaker}: Ops #{ops['id']} already has all {MAX_OPS_SQUADS} squads full."

            self.invites[tname.lower()] = ops['id']
            self._save_unlocked()
            return True, f"[OPS #{ops['id']}] {speaker} invited {tname} to the Ops Raid Group."

    def accept(self, daemon, speaker: str) -> tuple[bool, str]:
        if not self.is_raid_zone(daemon):
            return False, f"{speaker}: step into an open raid arena before accepting an Ops Raid invite."
        with self.lock:
            self._load_unlocked()
            if self._ops_of_unlocked(speaker) is not None:
                return False, f"{speaker}: leave your current Ops Group first."
            inv_key = next((k for k in self.invites if k.lower() == speaker.lower()), None)
            oid = self.invites.get(inv_key) if inv_key else None
            if oid is None or oid not in self.groups:
                return False, f"{speaker}: no pending Ops Raid invite."
            ops = self.groups[oid]
            cur_mems = self.members_of(ops)
            t_party = daemon._party_of(speaker)
            if t_party and t_party.get('leader', '').lower() == speaker.lower() and len(t_party.get('members') or ()) > 1:
                incoming = [m for m in t_party.get('members', ()) if m not in cur_mems and self._ops_of_unlocked(m) is None]
                if not incoming:
                    incoming = [speaker]
                if len(cur_mems) + len(incoming) > MAX_OPS_MEMBERS or len(ops['squads']) >= MAX_OPS_SQUADS:
                    return False, f"{speaker}: Ops #{oid} no longer has room for a full squad ({len(cur_mems)}/{MAX_OPS_MEMBERS})."
                ops['squads'].append(incoming[:4])
            else:
                if len(cur_mems) >= MAX_OPS_MEMBERS:
                    return False, f"{speaker}: Ops #{oid} is full ({MAX_OPS_MEMBERS}/{MAX_OPS_MEMBERS})."
                slot_sq = next((sq for sq in ops['squads'] if len(sq) < 4), None)
                if slot_sq is not None and len(ops['squads']) >= MAX_OPS_SQUADS:
                    slot_sq.append(speaker)
                elif len(ops['squads']) < MAX_OPS_SQUADS:
                    if slot_sq is not None and len(ops['squads'][0]) < 4 and len(cur_mems) < 4:
                        slot_sq.append(speaker)
                    else:
                        ops['squads'].append([speaker])
                elif slot_sq is not None:
                    slot_sq.append(speaker)
                else:
                    return False, f"{speaker}: Ops #{oid} squads are full."
            if inv_key:
                self.invites.pop(inv_key, None)
            self._save_unlocked()
            all_mems = self.members_of(ops)
            return True, f"[OPS #{oid}] {speaker} joined Ops Raid Group ({len(all_mems)}/{MAX_OPS_MEMBERS}, {len(ops['squads'])} squads)!"

    def _leave_unlocked(self, pname: str) -> tuple[bool, str, dict | None]:
        low = str(pname or '').strip().lower()
        ops = self._ops_of_unlocked(pname)
        if ops is None:
            return False, f"{pname}: you are not in an Ops Raid Group.", None
        oid = ops['id']
        new_squads = []
        for sq in ops.get('squads') or ():
            kept = [m for m in sq if m.lower() != low]
            if kept:
                new_squads.append(kept)
        ops['squads'] = new_squads
        rem = self.members_of(ops)
        if not rem:
            self.groups.pop(oid, None)
            self._prune_deleted_invites()
            self._save_unlocked()
            return True, f"[OPS #{oid}] Ops Raid Group disbanded.", None
        if ops['leader'].lower() == low:
            ops['leader'] = rem[0]
        self._save_unlocked()
        return True, f"[OPS #{oid}] {pname} left Ops Raid Group (Leader: {ops['leader']}, {len(rem)}/{MAX_OPS_MEMBERS}).", ops

    def leave(self, pname: str, *, silent: bool = False) -> tuple[bool, str, dict | None]:
        with self.lock:
            self._load_unlocked()
            return self._leave_unlocked(pname)

    def kick(self, speaker: str, target_query: str) -> tuple[bool, str]:
        with self.lock:
            self._load_unlocked()
            ops = self._ops_of_unlocked(speaker)
            if ops is None:
                return False, f"{speaker}: you are not in an Ops Raid Group."
            if ops['leader'].lower() != speaker.lower():
                return False, f"{speaker}: only Ops Leader {ops['leader']} can kick members."
            target = next((m for m in self.members_of(ops) if m.lower() == target_query.strip().lower()), None)
            if not target or target.lower() == speaker.lower():
                return False, f"{speaker}: cannot kick '{target_query}' from Ops #{ops['id']}."
            self._leave_unlocked(target)
            return True, f"[OPS #{ops['id']}] {speaker} removed {target} from the Ops Raid Group."

    def prune_player(self, pname: str) -> None:
        low = str(pname or '').strip().lower()
        if not low:
            return
        with self.lock:
            self._load_unlocked()
            had_inv = any(k.lower() == low for k in self.invites)
            if had_inv:
                self.invites = {k: v for k, v in self.invites.items() if k.lower() != low}
            if self._ops_of_unlocked(pname) is not None:
                self._leave_unlocked(pname)
            elif had_inv:
                self._save_unlocked()

    def status(self, pname: str) -> str:
        ops = self.ops_of(pname)
        if ops is None:
            return f"{pname}: Solo/Party — Ops groups of 8-12 form inside raid arenas."
        sq_txt = ' | '.join(f"Sq{i + 1}[{','.join(sq)}]" for i, sq in enumerate(ops['squads']))
        mems = self.members_of(ops)
        return f"[OPS #{ops['id']}] Leader: {ops['leader']} ({len(mems)}/{MAX_OPS_MEMBERS}) | {sq_txt}"

    def ops_chat(self, daemon, speaker: str, guest_entry: dict, body: str, clients) -> tuple[bool, str]:
        clean = ' '.join(str(body or '').split())[:150]
        if not clean:
            return False, f"{speaker}: usage '!o <message>'."
        ops = self.ops_of(speaker)
        if ops is None:
            return False, f"{speaker}: join or create an Ops Raid Group first."
        mems_low = {m.lower() for m in self.members_of(ops)}
        line = f"[OPS #{ops['id']}] {speaker}: {clean}"
        for c in clients or ():
            cname = str((c.get('guest') or {}).get('name') or c.get('name') or '').strip()
            if cname.lower() in mems_low and hasattr(daemon, '_say_private'):
                daemon._say_private(cname, c, line)
        if hasattr(daemon, 'events'):
            daemon.events.append(line)
            daemon.events = daemon.events[-20:]
        return True, line


# ---------------------------------------------------------------------------
# ARENA-1: Solo & Squad Combat Practice / Boss Duel Holodeck Terminal
# ---------------------------------------------------------------------------

HOLODECK_PRESETS: tuple[dict, ...] = (
    {
        'id': 'dps_dummy',
        'title': 'DPS Parse Droid',
        'short': 'DPS Parse Droid',
        'desc': 'High-HP combat droid for weapon & Saber Form DPS parsing.',
        'waves': (
            (
                {
                    'role': 'dummy',
                    'name': 'Holodeck Parse Droid',
                    'templates': ('g_assaultdroid01', 'g_wardroid01', 'g_darkjedi005'),
                    'hp': 3000,
                    'fp': 0,
                    'ai_profile': 'droid',
                    'dmg_mult': 0.05,
                    'offset': (4.2, 0.0),
                    'is_boss': False,
                },
            ),
        ),
    },
    {
        'id': 'sith_duelist',
        'title': 'Sith Form Duelist',
        'short': 'Sith Form Duelist',
        'desc': 'Single Sith Blademaster cycling forms for 1v1 sparring.',
        'waves': (
            (
                {
                    'role': 'duelist',
                    'name': 'Holodeck Sith Duelist',
                    'templates': ('g_darkjedi005', 'g_darkjedi01'),
                    'hp': 1200,
                    'fp': 180,
                    'ai_profile': 'sith',
                    'dmg_mult': 0.80,
                    'offset': (4.2, 0.5),
                    'is_boss': False,
                },
            ),
        ),
    },
    {
        'id': 'mando_squad',
        'title': 'Mandalorian Blaster Squad (x3)',
        'short': 'Mando Squad (x3)',
        'desc': '3 ranged sharpshooters to test Shien deflect & AoE.',
        'waves': (
            (
                {
                    'role': 'add',
                    'name': 'Mandalorian Heavy',
                    'templates': ('g_mandalor01', 'g_sithtroop01', 'g_darkjedi005'),
                    'hp': 480,
                    'fp': 0,
                    'ai_profile': 'ranged',
                    'dmg_mult': 0.70,
                    'offset': (4.8, -1.6),
                    'is_boss': False,
                },
                {
                    'role': 'add',
                    'name': 'Mandalorian Marksman',
                    'templates': ('g_mandalor01', 'g_sithtroop01', 'g_darkjedi005'),
                    'hp': 420,
                    'fp': 0,
                    'ai_profile': 'ranged',
                    'dmg_mult': 0.70,
                    'offset': (4.8, 1.6),
                    'is_boss': False,
                },
                {
                    'role': 'add',
                    'name': 'Mandalorian Deadeye',
                    'templates': ('g_sithtroop01', 'g_mandalor01', 'g_darkjedi005'),
                    'hp': 420,
                    'fp': 0,
                    'ai_profile': 'ranged',
                    'dmg_mult': 0.70,
                    'offset': (5.8, 0.0),
                    'is_boss': False,
                },
            ),
        ),
    },
    {
        'id': 'malak_proj',
        'title': 'Darth Malak Projection (Raid)',
        'short': 'Darth Malak (Raid)',
        'desc': 'Raid boss projection with Dark Nova, Cleave, Soak & Force Ward.',
        'waves': (
            (
                {
                    'role': 'boss',
                    'name': 'Darth Malak [Holodeck]',
                    'templates': ('sta_45darthmalak', 'lev40_darthmalak', 'g_darkjedi005'),
                    'hp': 2400,
                    'fp': 400,
                    'ai_profile': 'boss_malak',
                    'dmg_mult': 0.90,
                    'offset': (4.8, 0.0),
                    'is_boss': True,
                    'telegraph_kind': 'malak',
                },
            ),
        ),
    },
    {
        'id': 'revan_proj',
        'title': 'Darth Revan Projection (Apex)',
        'short': 'Darth Revan (Apex)',
        'desc': 'Apex projection + 2 sentinels with Storm, Ring & Soak.',
        'waves': (
            (
                {
                    'role': 'boss',
                    'name': 'Darth Revan [Holodeck]',
                    'templates': ('n_darthrevan', 'n_darthrevan002', 'g_darkjedi005'),
                    'hp': 2800,
                    'fp': 500,
                    'ai_profile': 'boss_revan',
                    'dmg_mult': 0.95,
                    'offset': (5.0, 0.0),
                    'is_boss': True,
                    'telegraph_kind': 'revan',
                },
                {
                    'role': 'add',
                    'name': 'Holodeck Sentinel I',
                    'templates': ('g_assaultdroid01', 'g_sithtroop01', 'g_darkjedi005'),
                    'hp': 450,
                    'fp': 0,
                    'ai_profile': 'ranged',
                    'dmg_mult': 0.65,
                    'offset': (4.2, -2.0),
                    'is_boss': False,
                },
                {
                    'role': 'add',
                    'name': 'Holodeck Sentinel II',
                    'templates': ('g_assaultdroid01', 'g_sithtroop01', 'g_darkjedi005'),
                    'hp': 450,
                    'fp': 0,
                    'ai_profile': 'ranged',
                    'dmg_mult': 0.65,
                    'offset': (4.2, 2.0),
                    'is_boss': False,
                },
            ),
        ),
    },
    {
        'id': 'gauntlet',
        'title': '3-Wave Survival Gauntlet',
        'short': '3-Wave Gauntlet',
        'desc': '3 escalating holographic waves finishing with a Sith Champion.',
        'waves': (
            (
                {
                    'role': 'add',
                    'name': 'Gauntlet Troopers I',
                    'templates': ('g_sithtroop01', 'g_darkjedi005'),
                    'hp': 380,
                    'fp': 0,
                    'ai_profile': 'ranged',
                    'dmg_mult': 0.65,
                    'offset': (4.5, -1.4),
                    'is_boss': False,
                },
                {
                    'role': 'add',
                    'name': 'Gauntlet Troopers II',
                    'templates': ('g_sithtroop01', 'g_darkjedi005'),
                    'hp': 380,
                    'fp': 0,
                    'ai_profile': 'ranged',
                    'dmg_mult': 0.65,
                    'offset': (4.5, 1.4),
                    'is_boss': False,
                },
            ),
            (
                {
                    'role': 'add',
                    'name': 'Gauntlet Acolyte I',
                    'templates': ('g_darkjedi01', 'g_darkjedi005'),
                    'hp': 520,
                    'fp': 120,
                    'ai_profile': 'sith',
                    'dmg_mult': 0.75,
                    'offset': (4.8, -1.6),
                    'is_boss': False,
                },
                {
                    'role': 'add',
                    'name': 'Gauntlet Acolyte II',
                    'templates': ('g_darkjedi01', 'g_darkjedi005'),
                    'hp': 520,
                    'fp': 120,
                    'ai_profile': 'sith',
                    'dmg_mult': 0.75,
                    'offset': (4.8, 1.6),
                    'is_boss': False,
                },
            ),
            (
                {
                    'role': 'boss',
                    'name': 'Holodeck Marauder Champion',
                    'templates': ('g_darkjedi005', 'g_darkjedi01'),
                    'hp': 1400,
                    'fp': 240,
                    'ai_profile': 'boss_malak',
                    'dmg_mult': 0.85,
                    'offset': (5.0, 0.0),
                    'is_boss': True,
                    'telegraph_kind': 'malak',
                },
            ),
        ),
    },
)

HOLODECK_PRESET_BY_ID: dict[str, dict] = {p['id']: p for p in HOLODECK_PRESETS}


class HolodeckPracticeManager:
    """Zero-reward, zero-loss Combat Practice & Boss Duel Holodeck Terminal (`ARENA-1`)."""

    MAX_PRACTICE_MOBS = 8
    BOUT_TIMEOUT_SEC = 300.0
    LEASH_RADIUS_M = 38.0
    SQUAD_JOIN_RADIUS_M = 25.0

    def __init__(self):
        self.session: dict | None = None
        self.last_parse: dict[str, dict] = {}
        self._tid_seq = 1
        self._cadences: dict = {}   # boss mob id -> flashpoint.LegendaryCadence (RAID-3)

    def has_active_session(self) -> bool:
        return self.session is not None

    def is_practice_mob(self, obj_id) -> bool:
        if not self.session or obj_id is None:
            return False
        try:
            return int(obj_id) in self.session['mobs']
        except (TypeError, ValueError):
            return False

    def is_participant(self, pname: str) -> bool:
        if not self.session or not pname:
            return False
        return str(pname).strip().lower() in {k.lower() for k in self.session['participants']}

    def active_mob_ids(self) -> set[int]:
        if not self.session:
            return set()
        return set(self.session['mobs'].keys())

    def active_boss_hud(self, pname: str, by_id: dict | None = None) -> dict | None:
        if not self.session or not self.is_participant(pname):
            return None
        for mid, mrec in self.session['mobs'].items():
            if not mrec.get('is_boss'):
                continue
            obj = (by_id or {}).get(mid) or {}
            hp = max(0, int(obj.get('hp') if obj.get('hp') is not None else mrec.get('hp') or 0))
            max_hp = max(1, int(obj.get('maxhp') or mrec.get('max_hp') or 1))
            return {
                'id': int(mid),
                'name': f"[PRACTICE] {mrec['name']}"[:64],
                'hp': hp,
                'max_hp': max_hp,
                'ward_active': bool(mrec.get('ward_active')),
                'wave': int(self.session['wave_idx']) + 1,
                'total_waves': len(self.session['preset']['waves']),
            }
        return None

    def _next_tid(self) -> str:
        tid = f"holo_{self._tid_seq}"
        self._tid_seq += 1
        return tid

    @staticmethod
    def _terminal_anchor(daemon, fallback_pos) -> tuple[float, float, float]:
        term = (getattr(daemon, 'terminals', None) or {}).get('holodeck_term') or {}
        pos = term.get('pos') or getattr(daemon, 'districts', {}).get('hub_plaza') or fallback_pos or (0.0, 0.0, 0.0)
        return (float(pos[0]), float(pos[1]), float(pos[2]))

    def _safe_host_cmd(self, daemon, cmd: str):
        host = getattr(daemon, 'host', None)
        if host is None:
            return None
        try:
            return host.cmd(cmd)
        except Exception:
            return None

    def _reset_player_stats(self, daemon, gid: int) -> None:
        try:
            daemon._sandbox_op('combat_stats', int(gid), 'reset')
        except Exception:
            pass

    def _read_player_stats(self, daemon, gid: int) -> dict:
        try:
            res = daemon._sandbox_op('combat_stats', int(gid))
            if isinstance(res, dict) and res.get('ok'):
                return res
        except Exception:
            pass
        return {}

    def _bind_duel_pair(self, daemon, a_id: int, b_id: int) -> None:
        if not self.session:
            return
        pair = (min(int(a_id), int(b_id)), max(int(a_id), int(b_id)))
        if pair in self.session['duel_pairs'] or pair[0] <= 0 or pair[1] <= 0 or pair[0] == pair[1]:
            return
        self._safe_host_cmd(daemon, f"coopduel start {pair[0]} {pair[1]}")
        self.session['duel_pairs'].add(pair)

    def _unbind_duel_pair(self, daemon, pair: tuple[int, int]) -> None:
        if self.session and pair in self.session['duel_pairs']:
            self.session['duel_pairs'].discard(pair)
        self._safe_host_cmd(daemon, f"coopduel end {pair[0]} {pair[1]}")

    def _unbind_for_id(self, daemon, obj_id: int) -> None:
        if not self.session:
            return
        target = int(obj_id)
        for pair in [p for p in self.session['duel_pairs'] if p[0] == target or p[1] == target]:
            self._unbind_duel_pair(daemon, pair)

    def _clear_telegraphs(self, daemon) -> None:
        if not self.session:
            return
        for tg in list(self.session['telegraphs']):
            try:
                daemon._sandbox_op('telegraph_clear', tg['id'])
            except Exception:
                pass
        self.session['telegraphs'].clear()

    def _spawn_wave(self, daemon, wave_idx: int) -> bool:
        if not self.session:
            return False
        waves = self.session['preset']['waves']
        if wave_idx < 0 or wave_idx >= len(waves):
            return False
        tx, ty, tz = self.session['terminal_pos']
        spawned_any = False
        for spec in waves[wave_idx]:
            if len(self.session['mobs']) >= self.MAX_PRACTICE_MOBS:
                break
            ox, oy = spec.get('offset') or (4.5, 0.0)
            sx, sy, sz = tx + float(ox), ty + float(oy), tz
            res = None
            for tpl in spec['templates']:
                try:
                    # Faction 5 (Neutral): bystanders and mercs never aggro; coopduel makes participants hostile.
                    res = daemon._sandbox_op('spawn', tpl, f'{sx:.2f}', f'{sy:.2f}', f'{sz:.2f}', 5, int(spec['hp']))
                    if res and int(res.get('id') or 0) > 0:
                        break
                except Exception:
                    res = None
            mid = int((res or {}).get('id') or 0)
            if mid <= 0:
                continue
            spawned_any = True
            try:
                daemon._sandbox_op('set_practice', mid, 1)
            except Exception:
                pass
            # #276: the spawn sets HP; tune_npc sets the rest. A boss gets RAID-3's Legendary Resistance, as in a raid.
            from . import flashpoint as fp_mod   # flashpoint imports this module
            try:
                daemon._sandbox_op(
                    'tune_npc', mid, '-', int(spec.get('fp') or 0) or '-',
                    self.HOLO_AI_PROFILES.get(str(spec.get('ai_profile') or ''), 'default'), '-', '-',
                    min(50, max(10, int(self.session.get('party_level') or 15))),
                    f"{float(spec.get('dmg_mult') or 0.75):.3f}", '-', '-',
                    fp_mod.LEGENDARY_RESIST_PER_ATTEMPT if spec.get('is_boss') else '-',
                )
            except Exception:
                pass
            max_hp = max(1, int((res or {}).get('maxhp') or spec['hp']))
            cur_hp = max(1, int((res or {}).get('hp') or max_hp))
            mpos = (float((res or {}).get('x') or sx), float((res or {}).get('y') or sy), float((res or {}).get('z') or sz))
            self.session['mobs'][mid] = {
                'id': mid,
                'name': str(spec['name']),
                'role': str(spec.get('role') or 'add'),
                'max_hp': max_hp,
                'hp': cur_hp,
                'pos': mpos,
                'is_boss': bool(spec.get('is_boss')),
                'telegraph_kind': str(spec.get('telegraph_kind') or ''),
                'ward_active': False,
                'ward_triggered': False,
                'spawned_at': float(self.session['last_tick']),
                'seen_in_by_id': False,
                'next_telegraph_at': float(self.session['last_tick']) + 1.8,
                'tg_step': 0,
            }
            for pname, prec in self.session['participants'].items():
                if not prec.get('knocked_out') and int(prec.get('gid') or 0) > 0:
                    self._bind_duel_pair(daemon, int(prec['gid']), mid)
        return spawned_any

    def _collect_initial_participants(self, daemon, initiator_name: str, guest_entry: dict, clients, now: float) -> dict[str, dict]:
        term_pos = self._terminal_anchor(daemon, (guest_entry or {}).get('guest', {}).get('position'))
        out: dict[str, dict] = {}
        init_g = (guest_entry or {}).get('guest') or {}
        init_gid = int(init_g.get('id') or 0)
        init_cid = int((guest_entry or {}).get('id') or 0)
        if init_gid > 0:
            self._reset_player_stats(daemon, init_gid)
            out[initiator_name] = {
                'name': initiator_name,
                'gid': init_gid,
                'cid': init_cid,
                'knocked_out': False,
                'joined_at': now,
                'max_hp': max(1, int(init_g.get('maxhp') or init_g.get('hp') or 100)),
            }
        # Auto-enroll living party/ops allies within SQUAD_JOIN_RADIUS_M of the terminal
        party = daemon._party_of(initiator_name) if hasattr(daemon, '_party_of') else None
        ops_mgr = getattr(daemon, 'ops_mgr', None)
        for c in clients or ():
            cg = c.get('guest') or {}
            cname = str(cg.get('name') or c.get('name') or '').strip()
            cgid = int(cg.get('id') or 0)
            if not cname or cgid <= 0 or cname in out or int(cg.get('hp') or 0) <= 0:
                continue
            same_group = bool(party and cname in (party.get('members') or ()))
            if not same_group and ops_mgr is not None and ops_mgr.same_ops(initiator_name, cname):
                same_group = True
            if not same_group:
                continue
            cpos = cg.get('position') or term_pos
            if len(cpos) >= 2 and math.dist(cpos[:2], term_pos[:2]) <= self.SQUAD_JOIN_RADIUS_M:
                self._reset_player_stats(daemon, cgid)
                out[cname] = {
                    'name': cname,
                    'gid': cgid,
                    'cid': int(c.get('id') or 0),
                    'knocked_out': False,
                    'joined_at': now,
                    'max_hp': max(1, int(cg.get('maxhp') or cg.get('hp') or 100)),
                }
        return out

    def start_bout(self, daemon, initiator_name: str, guest_entry: dict, preset_id: str, clients=None, now: float | None = None) -> tuple[bool, str]:
        if now is None:
            now = time.monotonic()
        if self.session is not None:
            active_name = self.session['preset']['title']
            return False, f"[HOLODECK] Busy with active bout ({active_name}). Join or Reset at terminal."
        preset = HOLODECK_PRESET_BY_ID.get(str(preset_id or '').strip().lower())
        if preset is None:
            return False, f"[HOLODECK] Unknown encounter preset '{preset_id}'."
        init_g = (guest_entry or {}).get('guest') or {}
        if int(init_g.get('id') or 0) <= 0 or int(init_g.get('hp') or 0) <= 0:
            return False, f"[HOLODECK] {initiator_name}: must be live in-zone to start practice."

        term_pos = self._terminal_anchor(daemon, init_g.get('position'))
        participants = self._collect_initial_participants(daemon, initiator_name, guest_entry, clients, now)
        if not participants:
            return False, f"[HOLODECK] No live participants found near terminal."

        lvl = 15
        if hasattr(daemon, '_effective_level'):
            try:
                lvl = max(10, int(daemon._effective_level(guest_entry)))
            except Exception:
                pass

        self.session = {
            'practice': True,
            'preset': preset,
            'preset_id': preset['id'],
            'initiator': initiator_name,
            'started_at': float(now),
            'last_tick': float(now),
            'terminal_pos': term_pos,
            'party_level': lvl,
            'participants': participants,
            'mobs': {},
            'duel_pairs': set(),
            'telegraphs': [],
            'telegraphs_dodged': 0,
            'telegraphs_hit': 0,
            'wave_idx': 0,
            'total_mob_damage': 0,
            'total_damage_taken_hp': 0,
            'prev_participant_hp': {p: int((guest_entry.get('guest') or {}).get('hp') or 100) for p in participants},
        }
        if not self._spawn_wave(daemon, 0):
            self.cleanup(daemon)
            return False, f"[HOLODECK] Failed to materialize {preset['title']}."
        msg = (
            f"[HOLODECK] Initiated {preset['title']} (practice=True | 0 XP | 0 cr | 0 drops). "
            "Fight near the terminal, or stop it there to reset."
        )
        if hasattr(daemon, '_say'):
            daemon._say(msg)
        return True, msg

    def join_active(self, daemon, pname: str, guest_entry: dict, now: float | None = None) -> tuple[bool, str]:
        if now is None:
            now = time.monotonic()
        if not self.session:
            return False, f"{pname}: no active Holodeck practice session."
        if self.is_participant(pname):
            return True, f"{pname}: already registered in {self.session['preset']['title']}."
        g = (guest_entry or {}).get('guest') or {}
        gid = int(g.get('id') or 0)
        if gid <= 0 or int(g.get('hp') or 0) <= 0:
            return False, f"{pname}: must be alive in-zone to join practice."
        if len(self.session['participants']) >= 8:
            return False, f"{pname}: Holodeck squad cap (8) reached."
        self._reset_player_stats(daemon, gid)
        self.session['participants'][pname] = {
            'name': pname,
            'gid': gid,
            'cid': int((guest_entry or {}).get('id') or 0),
            'knocked_out': False,
            'joined_at': now,
            'max_hp': max(1, int(g.get('maxhp') or g.get('hp') or 100)),
        }
        for mid in list(self.session['mobs'].keys()):
            self._bind_duel_pair(daemon, gid, mid)
        msg = f"[HOLODECK] {pname} joined {self.session['preset']['title']} (practice=True)."
        if hasattr(daemon, '_say'):
            daemon._say(msg)
        return True, msg

    def on_ward_shattered(self, daemon, mob_id: int, burst: int, now: float) -> bool:
        """Allow Force/Tech Combo or Ordnance Ward break against a practice boss with 0 XP/0 credits."""
        if not self.session or int(mob_id) not in self.session['mobs']:
            return False
        mrec = self.session['mobs'][int(mob_id)]
        if not mrec.get('ward_active'):
            return False
        mrec['ward_active'] = False
        try:
            daemon._sandbox_op('vfx', 4004, int(mob_id))
            if hasattr(daemon, '_apply_npc_damage'):
                daemon._apply_npc_damage(int(mob_id), int(burst))
            else:
                daemon._sandbox_op('damage', int(mob_id), int(burst))
        except Exception:
            pass
        if hasattr(daemon, '_say'):
            daemon._say(f"[HOLODECK] {mrec['name']}'s Force Ward shattered ({burst} practice dmg | 0 XP/cr)!")
        return True

    @staticmethod
    def _point_in_telegraph(px: float, py: float, tg: dict) -> bool:
        dx = float(px) - float(tg['x'])
        dy = float(py) - float(tg['y'])
        dist = math.hypot(dx, dy)
        shape = str(tg['shape']).lower()
        rad = float(tg['radius'])
        if shape == 'ring':
            return float(tg.get('inner_radius') or 0.0) <= dist <= rad
        if shape == 'cone':
            if dist > rad:
                return False
            if dist <= 0.35:
                return True
            facing_rad = math.radians(float(tg['facing_deg']))
            half_arc = math.radians(max(10.0, min(360.0, float(tg['arc_deg'])))) * 0.5
            ang = math.remainder(math.atan2(dy, dx) - facing_rad, 2.0 * math.pi)
            return abs(ang) <= half_arc
        return dist <= rad

    def _emit_telegraph(self, daemon, shape: str, pos, radius: float, facing_deg: float, arc_deg: float, dur_ms: int, color_kind: str, amount: int, now: float, *, inner_radius: float = 0.0, label: str = '', cost: int = 0) -> str:
        if not self.session:
            return ''
        tid = self._next_tid()
        px, py, pz = float(pos[0]), float(pos[1]), float(pos[2])
        rec = {
            'id': tid,
            'shape': shape,
            'x': px,
            'y': py,
            'z': pz,
            'radius': float(radius),
            'inner_radius': float(inner_radius),
            'facing_deg': float(facing_deg),
            'arc_deg': float(arc_deg),
            'color_kind': color_kind,
            'amount': int(amount),
            'label': str(label or shape),
            'resolve_at': float(now) + max(250, int(dur_ms)) / 1000.0,
            'cost': int(cost),
        }
        self.session['telegraphs'].append(rec)
        try:
            daemon._sandbox_op(
                'telegraph',
                tid,
                shape,
                f'{px:.2f}',
                f'{py:.2f}',
                f'{pz:.2f}',
                f'{float(radius):.2f}',
                f'{float(facing_deg):.1f}',
                f'{float(arc_deg):.1f}',
                int(dur_ms),
                color_kind,
                f'{float(inner_radius):.2f}',
            )
        except Exception:
            pass
        return tid

    def _tick_telegraphs(self, daemon, clients_by_gid: dict[int, dict], now: float) -> None:
        if not self.session:
            return
        # Resolve due telegraphs strictly against active practice participants (bystanders stay untouched!)
        pending = []
        for tg in self.session['telegraphs']:
            if float(now) < float(tg['resolve_at']):
                pending.append(tg)
                continue
            try:
                daemon._sandbox_op('telegraph_clear', tg['id'])
            except Exception:
                pass
            if tg['shape'] == 'soak':
                inside = []
                for pname, prec in self.session['participants'].items():
                    if prec.get('knocked_out'):
                        continue
                    c = clients_by_gid.get(int(prec['gid']))
                    g = (c or {}).get('guest') or {}
                    gpos = g.get('position') or (0.0, 0.0, 0.0)
                    if len(gpos) >= 2 and self._point_in_telegraph(gpos[0], gpos[1], tg):
                        inside.append((pname, prec))
                if inside:
                    self.session['telegraphs_dodged'] += 1
                    for _, prec in inside:
                        try:
                            daemon._sandbox_op('sethp', int(prec['gid']), int(prec['max_hp']))
                        except Exception:
                            pass
                else:
                    self.session['telegraphs_hit'] += 1
                    for _, prec in self.session['participants'].items():
                        if not prec.get('knocked_out'):
                            try:
                                daemon._sandbox_op('damage', int(prec['gid']), int(tg['amount']))
                            except Exception:
                                pass
            else:
                for pname, prec in self.session['participants'].items():
                    if prec.get('knocked_out'):
                        continue
                    c = clients_by_gid.get(int(prec['gid']))
                    g = (c or {}).get('guest') or {}
                    gpos = g.get('position') or (0.0, 0.0, 0.0)
                    if len(gpos) >= 2 and self._point_in_telegraph(gpos[0], gpos[1], tg):
                        self.session['telegraphs_hit'] += 1
                        try:
                            daemon._sandbox_op('damage', int(prec['gid']), int(tg['amount']))
                        except Exception:
                            pass
                    else:
                        self.session['telegraphs_dodged'] += 1
        self.session['telegraphs'] = pending

        self._run_boss_cadence(daemon, clients_by_gid, now)

    # Practice damage per holodeck legendary action (RAID-3); the cadence decides when, these say how hard.
    HOLO_ACTION_AMOUNTS = {'holo_nova': 45, 'holo_cleave': 40, 'holo_ring': 50}
    # #276: the presets' AI names, as the engine's tactical profiles (tune_npc rejects any other name).
    HOLO_AI_PROFILES = {'boss_malak': 'force_boss', 'boss_revan': 'force_boss', 'sith': 'force_adept',
                        'ranged': 'skirmisher', 'droid': 'default'}

    def _run_boss_cadence(self, daemon, clients_by_gid: dict[int, dict], now: float) -> None:
        """RAID-3: boss projections act on the shared legendary cadence, as raid bosses do. One 3-point pool per 9 s
        cycle, min(3, active participants) evenly spaced chances, and no cost-2+ action over a live cost-2+ one."""
        from . import flashpoint as fp_mod   # flashpoint imports this module
        mobs = self.session['mobs']
        for mid in [m for m in self._cadences if m not in mobs]:
            self._cadences.pop(mid, None)
        active = [p for p in self.session['participants'].values()
                  if not p.get('knocked_out') and int(p.get('gid') or 0) > 0]
        heavy_live = any(int(tg.get('cost') or 0) >= fp_mod.LEGENDARY_HEAVY_COST_THRESHOLD
                         for tg in self.session['telegraphs'])
        for mid, mrec in mobs.items():
            if not mrec.get('telegraph_kind'):
                continue
            cad = self._cadences.get(mid)
            if cad is None:
                first = max(0.0, float(mrec.get('next_telegraph_at') or now) - float(now))
                cad = self._cadences[mid] = fp_mod.LegendaryCadence(fp_mod.HOLODECK_LEGENDARY_ACTIONS,
                                                                    initial_delay=first)
            act = cad.tick(now, len(active), heavy_live=heavy_live)
            if act is None:
                continue
            step = int(mrec.get('tg_step') or 0)
            mrec['tg_step'] = step + 1
            mpos = mrec['pos']
            amount = self.HOLO_ACTION_AMOUNTS.get(act.key, 40)
            if act.shape == 'cone':
                tgt = (clients_by_gid.get(int(active[step % len(active)]['gid'])) or {}).get('guest') or {}
                tpos = tgt.get('position') or mpos
                facing = math.degrees(math.atan2(float(tpos[1]) - float(mpos[1]), float(tpos[0]) - float(mpos[0])))
            else:
                facing = 0.0
            self._emit_telegraph(daemon, act.shape, mpos, act.radius, facing, act.arc_deg if act.shape == 'cone' else 360.0,
                                 act.dur_ms, 'danger', amount, now, inner_radius=act.inner_radius, label=act.name,
                                 cost=act.cost)
            if act.cost >= fp_mod.LEGENDARY_HEAVY_COST_THRESHOLD:
                heavy_live = True
            if hasattr(daemon, '_say'):
                fp_mod.fp_say(daemon, cad.format_log(mrec['name'], act))   # plain words to players (#268)

    def handle_participant_ko(self, daemon, pname: str, guest_entry: dict, obj: dict | None, now: float) -> bool:
        """Reset knocked-out participant to 100% HP at Holodeck terminal with 0 durability/credit/XP loss."""
        if not self.session or not self.is_participant(pname):
            return False
        prec = next((v for k, v in self.session['participants'].items() if k.lower() == pname.lower()), None)
        if prec is None:
            return False
        gid = int(prec['gid'])
        self._unbind_for_id(daemon, gid)
        prec['knocked_out'] = True
        tx, ty, tz = self.session['terminal_pos']
        cid = (guest_entry or {}).get('id') or prec.get('cid')
        tref = str(int(cid)) if cid else pname
        is_dead = bool((obj and obj.get('dead')) or int((guest_entry or {}).get('hp') or 0) <= 0)
        if is_dead:
            try:
                daemon._sandbox_op('revive', tref, f'{tx:.2f}', f'{ty:.2f}', f'{tz:.2f}', 100)
            except Exception:
                pass
        else:
            try:
                daemon._sandbox_op('move', tref, f'{tx:.2f}', f'{ty:.2f}', f'{tz:.2f}', int(prec['max_hp']))
            except Exception:
                try:
                    daemon._sandbox_op('sethp', gid, int(prec['max_hp']))
                except Exception:
                    pass
        if hasattr(daemon, '_say_to_player'):
            daemon._say_to_player(
                pname,
                guest_entry or {},
                f"[HOLODECK] {pname} fell in practice - restored to 100% HP at terminal (0 durability/credit loss).",
            )
        if all(bool(p.get('knocked_out')) for p in self.session['participants'].values()):
            self.stop_session(daemon, reason='Defeat', now=now)
        return True

    def on_player_leave(self, daemon, pname: str) -> None:
        if not self.session or not pname:
            return
        match_key = next((k for k in self.session['participants'] if k.lower() == pname.lower()), None)
        if match_key is None:
            return
        prec = self.session['participants'].pop(match_key)
        self._unbind_for_id(daemon, int(prec['gid']))
        if not self.session['participants']:
            self.stop_session(daemon, reason='Left Zone')

    def stop_session(self, daemon, *, reason: str = 'Stopped', now: float | None = None) -> dict | None:
        if not self.session:
            return None
        if now is None:
            now = time.monotonic()
        sess = self.session
        elapsed = max(0.5, float(now) - float(sess['started_at']))

        # Build combat parse from C++ per-creature CombatStats + tracked HP deltas
        sum_dealt = 0
        sum_taken = 0
        hits = 0
        crits = 0
        deflects = 0
        parries = 0
        redirects = 0
        for pname, prec in sess['participants'].items():
            cs = self._read_player_stats(daemon, int(prec['gid']))
            sum_dealt += int(cs.get('damage_dealt') or 0)
            sum_taken += int(cs.get('damage_taken') or 0)
            hits += int(cs.get('hits_landed') or 0)
            crits += int(cs.get('crits_landed') or 0)
            deflects += int(cs.get('shots_deflected') or 0)
            parries += int(cs.get('attacks_parried') or 0)
            redirects += int(cs.get('bolts_redirected') or 0)
        total_dmg = max(sum_dealt, int(sess.get('total_mob_damage') or 0))
        total_taken = max(sum_taken, int(sess.get('total_damage_taken_hp') or 0))
        dps = round(float(total_dmg) / elapsed, 1)
        avoided = deflects + parries + int(sess.get('telegraphs_dodged') or 0)
        hits_taken = hits + int(sess.get('telegraphs_hit') or 0)
        mitigation_pct = round(100.0 * avoided / max(1, avoided + max(1, hits_taken)), 1) if (avoided or total_taken) else 0.0

        parse = {
            'practice': True,
            'outcome': reason,
            'preset_id': sess['preset_id'],
            'preset_title': sess['preset']['title'],
            'elapsed_s': round(elapsed, 2),
            'damage_dealt': total_dmg,
            'dps': dps,
            'damage_taken': total_taken,
            'hits': hits,
            'crits': crits,
            'deflects': deflects,
            'parries': parries,
            'redirects': redirects,
            'mitigation_pct': mitigation_pct,
            'telegraphs_dodged': int(sess.get('telegraphs_dodged') or 0),
            'telegraphs_hit': int(sess.get('telegraphs_hit') or 0),
            'xp_awarded': 0,
            'credits_awarded': 0,
            'loot_awarded': 0,
            'durability_lost': 0,
        }
        for pname, prec in list(sess['participants'].items()):
            self.last_parse[pname] = dict(parse)
            if reason == 'Defeat' or prec.get('knocked_out'):
                try:
                    daemon._sandbox_op('sethp', int(prec['gid']), int(prec['max_hp']))
                except Exception:
                    pass

        for pair in list(sess['duel_pairs']):
            self._safe_host_cmd(daemon, f"coopduel end {pair[0]} {pair[1]}")
        sess['duel_pairs'].clear()
        self._clear_telegraphs(daemon)
        for mid in list(sess['mobs'].keys()):
            try:
                daemon._sandbox_op('remove_object', int(mid))
            except Exception:
                self._safe_host_cmd(daemon, f"coopsandbox kill {int(mid)}")
        sess['mobs'].clear()
        self._cadences.clear()
        self.session = None

        summary = (
            f"[HOLODECK PARSE] {parse['preset_title']} ({reason}, {parse['elapsed_s']:.1f}s) | "
            f"DMG {total_dmg} ({dps:.1f} DPS) | Crits {crits} | Deflect {deflects} | Parry {parries} | "
            f"Redirect {redirects} | Mitigation {mitigation_pct:.0f}% | Rewards: 0 XP / 0 cr"
        )
        if hasattr(daemon, '_say'):
            daemon._say(summary)
        return parse

    def cleanup(self, daemon) -> None:
        if self.session is not None:
            self.stop_session(daemon, reason='Cleanup')

    def step(self, daemon, clients, by_id: dict, now: float, *, polled_events=None) -> None:
        if not self.session:
            return
        self.session['last_tick'] = float(now)
        if (float(now) - float(self.session['started_at'])) >= self.BOUT_TIMEOUT_SEC:
            self.stop_session(daemon, reason='Timeout', now=now)
            return

        clients_by_gid: dict[int, dict] = {}
        clients_by_name: dict[str, dict] = {}
        for c in clients or ():
            cg = c.get('guest') or {}
            gid = int(cg.get('id') or 0)
            cname = str(cg.get('name') or c.get('name') or '').strip()
            if gid > 0:
                clients_by_gid[gid] = c
            if cname:
                clients_by_name[cname] = c

        # Leash check: if no live participants remain near terminal, cleanly despawn
        tx, ty, _ = self.session['terminal_pos']
        any_in_leash = False
        for pname, prec in list(self.session['participants'].items()):
            c = clients_by_gid.get(int(prec['gid'])) or clients_by_name.get(pname)
            if c is None:
                continue
            g = c.get('guest') or {}
            gpos = g.get('position') or (tx, ty, 0.0)
            cur_hp = int(g.get('hp') or 0)
            prev_hp = int(self.session['prev_participant_hp'].get(pname) or cur_hp)
            if cur_hp < prev_hp:
                self.session['total_damage_taken_hp'] += (prev_hp - cur_hp)
            self.session['prev_participant_hp'][pname] = cur_hp
            if len(gpos) < 2 or math.dist(gpos[:2], (tx, ty)) <= self.LEASH_RADIUS_M:
                any_in_leash = True
        if not any_in_leash:
            self.stop_session(daemon, reason='Out of Range', now=now)
            return

        # Poll practice mobs for HP loss & defeat (hp <= 1 under coopduel minOneHP, or dead/gone)
        defeated_mobs = []
        for mid, mrec in list(self.session['mobs'].items()):
            obj = (by_id or {}).get(mid)
            if obj is None:
                if mrec.get('seen_in_by_id') or (float(now) - float(mrec.get('spawned_at') or now)) > 1.5:
                    dmg = max(0, int(mrec['hp']))
                    self.session['total_mob_damage'] += dmg
                    defeated_mobs.append(mid)
                continue
            mrec['seen_in_by_id'] = True
            if obj.get('dead'):
                dmg = max(0, int(mrec['hp']))
                self.session['total_mob_damage'] += dmg
                defeated_mobs.append(mid)
                continue
            cur_hp = int(obj.get('hp') if obj.get('hp') is not None else mrec['hp'])
            if cur_hp < mrec['hp']:
                self.session['total_mob_damage'] += (mrec['hp'] - cur_hp)
                mrec['hp'] = cur_hp
            opos = obj.get('pos')
            if isinstance(opos, (list, tuple)) and len(opos) >= 3:
                mrec['pos'] = (float(opos[0]), float(opos[1]), float(opos[2]))
            if mrec.get('is_boss') and not mrec.get('ward_triggered') and cur_hp <= int(mrec['max_hp'] * 0.70) and cur_hp > 1:
                mrec['ward_triggered'] = True
                mrec['ward_active'] = True
                try:
                    daemon._sandbox_op('vfx', 4003, int(mid))
                except Exception:
                    pass
                if hasattr(daemon, '_say'):
                    daemon._say(f"[HOLODECK] {mrec['name']} raised a Practice Force Ward (shatter with 2P Combo / Ordnance)!")
            if cur_hp <= 1:
                defeated_mobs.append(mid)

        for mid in defeated_mobs:
            self._unbind_for_id(daemon, mid)
            self.session['mobs'].pop(mid, None)
            try:
                daemon._sandbox_op('remove_object', int(mid))
            except Exception:
                self._safe_host_cmd(daemon, f"coopsandbox kill {int(mid)}")

        if not self.session['mobs']:
            next_wave = int(self.session['wave_idx']) + 1
            if next_wave < len(self.session['preset']['waves']):
                self.session['wave_idx'] = next_wave
                self._spawn_wave(daemon, next_wave)
            else:
                self.stop_session(daemon, reason='Victory', now=now)
                return

        self._tick_telegraphs(daemon, clients_by_gid, now)
