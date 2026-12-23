"""Capital Flagship Orbital Staging, Ebon Hawk Shuttle Docking, Crew Roster & Homestead Upgrades (`SHIP-2`)."""
from __future__ import annotations

import math
import threading
import time

from . import sandbox as sandbox_mod
from .mmo_server import admission, travel_profiles

JUMP_BASE_COST = 500
JUMP_COOLDOWN_SEC = 60.0
CAPTAIN_JUMP_DISCOUNT = {1: 0.20, 2: 0.35, 3: 0.50}

PAYROLL_INTERVAL_SEC = 1800.0
MAX_CREW_RANK = 3
CREW_HIRE_COSTS = {1: 800, 2: 1600, 3: 2800}
CREW_UPKEEP_COSTS = {1: 100, 2: 200, 3: 320}
SHIP3_MIN_CLEARANCE_M = 1.8
SHIP3_REAP_GRACE_SEC = 15.0

SHIP3_BAY_HARDPOINTS: dict[str, dict] = {
    'medbay': {
        'slots': ('medbay_slot',),
        'role': 'ship3_bay_medbay',
        'appearance': 53,
        'title': 'Orbital Medbay Station',
    },
    'engineering_bay': {
        'slots': ('engineering_slot',),
        'role': 'ship3_bay_engineering_bay',
        'appearance': 23,
        'title': 'Reactor Console',
    },
    'crafting_forge': {
        'slots': ('forge_slot',),
        'role': 'ship3_bay_crafting_forge',
        'appearance': 23,
        'title': 'Master Crafting Forge',
    },
    'cargo_vault': {
        'slots': ('vault_slot',),
        'role': 'ship3_bay_cargo_vault',
        'appearance': 39,
        'title': 'Expanded Cargo Vault',
    },
    'tactical_holodeck': {
        'slots': ('holodeck_slot',),
        'role': 'ship3_bay_tactical_holodeck',
        'appearance': 53,
        'title': 'Tactical Holodeck Node',
    },
    'trophy_hall': {
        'slots': ('trophy_slot_1', 'trophy_slot_2'),
        'role': 'ship3_bay_trophy_hall',
        'appearance': 133,
        'title': 'Flagship Trophy Display',
    },
}

SHIP3_CREW_POSTS: dict[str, dict] = {
    'captain': {
        'slot': 'crew_post_1',
        'role': 'ship3_crew_captain',
        'class_key': 'guardian',
        'appearance': 37,  # Republic_Officer_Mal_White (K1+K2 modeltype B)
        'armor_tpl': 'g_a_clothes01',
        'weapon_tpl': 'g_w_vbroswrd01',
        'weapon_tpl_k2': 'w_melee_01',
        'title': 'Flagship Captain',
    },
    'engineer': {
        'slot': 'crew_post_2',
        'role': 'ship3_crew_engineer',
        'class_key': 'scoundrel',
        'appearance': 195,  # Czerka_Officer_White (K1+K2 modeltype B)
        'armor_tpl': 'g_a_clothes01',
        'weapon_tpl': '',
        'weapon_tpl_k2': '',
        'title': 'Chief Engineer',
    },
    'armorer': {
        'slot': 'crew_post_3',
        'role': 'ship3_crew_armorer',
        'class_key': 'soldier',
        'appearance': 38,  # Republic_Soldier_Mal_White (K1+K2 modeltype B)
        'armor_tpl': 'g_a_clothes01',
        'weapon_tpl': 'g_w_vbroswrd01',
        'weapon_tpl_k2': 'w_melee_01',
        'title': 'Shipboard Armorer',
    },
    'medic': {
        'slot': 'crew_post_4',
        'role': 'ship3_crew_medic',
        'class_key': 'consular',
        'appearance': 367,  # Republic_Officer_Fem_White (K1+K2 modeltype B)
        'armor_tpl': 'g_a_clothes01',
        'weapon_tpl': '',
        'weapon_tpl_k2': '',
        'title': 'Medical Officer',
    },
    'quartermaster': {
        'slot': 'crew_post_5',
        'role': 'ship3_crew_quartermaster',
        'class_key': 'scout',
        'appearance': 18,  # Czerka_Officer_Asian (K1+K2 modeltype B)
        'armor_tpl': 'g_a_clothes01',
        'weapon_tpl': '',
        'weapon_tpl_k2': '',
        'title': 'Quartermaster',
    },
}


def _notify_ship_deck_changed(daemon, pname: str) -> None:
    if daemon is not None and hasattr(daemon, '_mark_ship_deck_dirty'):
        daemon._mark_ship_deck_dirty(pname)
ENGINEER_FUEL_DISCOUNT = {1: 0.15, 2: 0.25, 3: 0.35}
ENGINEER_REFUEL_CYCLES = 3
ARMORER_QUALITY_BONUS = {0: 0, 1: 15, 2: 25, 3: 35}
MEDIC_DISCOUNT_PCT = {0: 0.0, 1: 0.10, 2: 0.15, 3: 0.20}

CREW_ROLES: dict[str, dict] = {
    'captain': {
        'label': 'Flagship Captain',
        'short': 'Captain',
        'aliases': ('captain', 'cap', 'navigator', 'nav', 'pilot'),
        'perks': 'Cuts orbital jump costs 20/35/50% & unlocks remote planetary boarding shuttles.',
    },
    'engineer': {
        'label': 'Chief Engineer',
        'short': 'Engineer',
        'aliases': ('engineer', 'eng', 'chief', 'mechanic'),
        'perks': 'Auto-refuels CRAFT-7 Harvesters on orbited planet from Fuel Escrow (-15/-25/-35%).',
    },
    'armorer': {
        'label': 'Shipboard Armorer',
        'short': 'Armorer',
        'aliases': ('armorer', 'smith', 'weaponsmith', 'crafter'),
        'perks': 'Adds +15/+25/+35 quality score to subcomponents forged aboard ship.',
    },
    'medic': {
        'label': 'Medical Officer',
        'short': 'Medic',
        'aliases': ('medic', 'doctor', 'doc', 'med'),
        'perks': 'Medbay conditioning & discounted shipboard Kolto Crate requisitions.',
    },
    'quartermaster': {
        'label': 'Quartermaster',
        'short': 'Quartermaster',
        'aliases': ('quartermaster', 'qm', 'salvage', 'supply'),
        'perks': 'Dispatches timed salvage expeditions for 4-axis planetary materials.',
    },
}

MAX_UPGRADE_TIER = 3
UPGRADE_TIER_COSTS = {1: 1200, 2: 2500, 3: 4500}
FORGE_QUALITY_BONUS = {0: 0, 1: 8, 2: 16, 3: 25}
VAULT_SLOT_BONUS = {0: 0, 1: 10, 2: 20, 3: 30}
ENGINEERING_BAY_DISCOUNT = {0: 0.0, 1: 0.15, 2: 0.25, 3: 0.35}
MEDBAY_DISCOUNT_PCT = {0: 0.0, 1: 0.05, 2: 0.10, 3: 0.15}
MAX_SHIPBOARD_QUALITY_BONUS = 60

DECK_BAYS: dict[str, dict] = {
    'medbay': {
        'label': 'Orbital Medbay Bay',
        'short': 'Medbay',
        'aliases': ('medbay', 'med', 'kolto'),
        'perks': 'Upgrades shipboard Kolto Locker conditioning & supply crate discounts.',
    },
    'engineering_bay': {
        'label': 'Engineering & Reactor',
        'short': 'Eng Bay',
        'aliases': ('engineering_bay', 'engineering', 'eng', 'reactor'),
        'perks': 'Cuts Quartermaster expedition fees & turnaround timers by 15/25/35%.',
    },
    'crafting_forge': {
        'label': 'Master Crafting Forge',
        'short': 'Crafting Forge',
        'aliases': ('crafting_forge', 'forge', 'workbench', 'bench'),
        'perks': 'Adds +8/+16/+25 quality score to shipboard crafted subcomponents.',
    },
    'cargo_vault': {
        'label': 'Expanded Cargo Vault',
        'short': 'Cargo Vault',
        'aliases': ('cargo_vault', 'cargo', 'vault', 'bank'),
        'perks': 'Expands cross-epoch Galactic Vault capacity by +10/+20/+30 item stacks.',
    },
    'tactical_holodeck': {
        'label': 'Tactical Holodeck Suite',
        'short': 'Holodeck',
        'aliases': ('tactical_holodeck', 'holodeck', 'holo'),
        'perks': 'Upgrades flagship tactical combat deck tier for crew drills.',
    },
    'trophy_hall': {
        'label': 'Flagship Trophy Gallery',
        'short': 'Trophy Hall',
        'aliases': ('trophy_hall', 'trophy', 'trophies', 'hall'),
        'perks': 'Displays raid boss kills & Conquest honours on your flagship deck.',
    },
}

MISSION_BASE_COST = 350
MISSION_MIN_COST = 200
MISSION_DURATION_SEC = 120.0
MISSION_MIN_DURATION_SEC = 60.0
MISSION_MAX_ACTIVE = 2
MISSION_FAMILIES = ('ore', 'crystal', 'fiber', 'bio')


_MOD_FLEET_LOCK = threading.RLock()


def _fleet_lock(daemon):
    """Return dedicated re-entrant lock for fleet state (never wraps non-reentrant shared_players_lock)."""
    if daemon is None:
        return _MOD_FLEET_LOCK
    with _MOD_FLEET_LOCK:
        lock = getattr(daemon, '_fleet_rlock', None)
        if lock is None:
            lock = threading.RLock()
            try:
                setattr(daemon, '_fleet_rlock', lock)
            except Exception:
                return _MOD_FLEET_LOCK
        return lock


def _safe_int(raw, default: int = 0, *, low: int | None = None, high: int | None = None) -> int:
    if isinstance(raw, bool) or raw is None:
        val = int(default)
    elif isinstance(raw, int):
        val = raw
    elif isinstance(raw, float):
        val = int(raw) if math.isfinite(raw) else int(default)
    elif isinstance(raw, str):
        s = raw.strip()
        if not s:
            val = int(default)
        else:
            try:
                f = float(s)
                val = int(f) if math.isfinite(f) else int(default)
            except (TypeError, ValueError, OverflowError):
                val = int(default)
    else:
        try:
            val = int(raw)
        except (TypeError, ValueError, OverflowError):
            val = int(default)
    if low is not None:
        val = max(low, val)
    if high is not None:
        val = min(high, val)
    return val


def _safe_float(raw, default: float = 0.0) -> float:
    if isinstance(raw, bool) or raw is None:
        return float(default)
    try:
        val = float(raw)
    except (TypeError, ValueError, OverflowError):
        return float(default)
    return val if math.isfinite(val) else float(default)


def ensure_fleet_fields(prec: dict) -> dict:
    """Guarantee all SHIP-2 nested fields exist with normalized, JSON-finite types on a player record."""
    if not isinstance(prec.get('ship_staging'), dict):
        prec['ship_staging'] = {}
    raw_jumps = prec.get('ship_last_jump_at')
    if not isinstance(raw_jumps, dict):
        prec['ship_last_jump_at'] = {}
    else:
        for jk in list(raw_jumps.keys()):
            raw_jumps[jk] = _safe_float(raw_jumps.get(jk), 0.0)
    prec['ship_fuel_escrow'] = _safe_int(prec.get('ship_fuel_escrow'), 0, low=0)
    raw_crew = prec.get('ship_crew')
    if not isinstance(raw_crew, dict):
        prec['ship_crew'] = {}
    else:
        for role, entry in list(raw_crew.items()):
            if not isinstance(entry, dict):
                raw_crew.pop(role, None)
                continue
            entry['rank'] = _safe_int(entry.get('rank'), 0, low=0, high=MAX_CREW_RANK)
            entry['hired_at'] = _safe_float(entry.get('hired_at'), 0.0)
            entry['last_payroll_at'] = _safe_float(entry.get('last_payroll_at'), 0.0)
            entry['paused'] = bool(entry.get('paused'))
    raw_upg = prec.get('ship_upgrades')
    if not isinstance(raw_upg, dict):
        prec['ship_upgrades'] = {}
    else:
        for hk, hmap in list(raw_upg.items()):
            if not isinstance(hmap, dict):
                raw_upg.pop(hk, None)
                continue
            for bk in list(hmap.keys()):
                hmap[bk] = _safe_int(hmap.get(bk), 0, low=0, high=MAX_UPGRADE_TIER)
    raw_miss = prec.get('ship_missions')
    if not isinstance(raw_miss, list):
        prec['ship_missions'] = []
    else:
        clean_miss = []
        for m in raw_miss:
            if not isinstance(m, dict):
                continue
            mc = dict(m)
            mc['qty'] = _safe_int(mc.get('qty'), 2, low=1, high=10)
            mc['cost'] = _safe_int(mc.get('cost'), 0, low=0)
            mc['started_at'] = _safe_float(mc.get('started_at'), 0.0)
            mc['ready_at'] = _safe_float(mc.get('ready_at'), 0.0)
            clean_miss.append(mc)
        prec['ship_missions'] = clean_miss
    return prec


def resolve_crew_role(query: str) -> str | None:
    clean = ' '.join(str(query or '').strip().lower().split())
    if not clean:
        return None
    slug = clean.replace('-', '_').replace(' ', '_')
    if slug in CREW_ROLES:
        return slug
    for key, spec in CREW_ROLES.items():
        if clean in spec['aliases'] or slug in spec['aliases'] or (len(clean) >= 3 and clean in spec['label'].lower()):
            return key
    return None


def resolve_deck_bay(query: str) -> str | None:
    clean = ' '.join(str(query or '').strip().lower().split())
    if not clean:
        return None
    slug = clean.replace('-', '_').replace(' ', '_')
    if slug in DECK_BAYS:
        return slug
    for key, spec in DECK_BAYS.items():
        if clean in spec['aliases'] or slug in spec['aliases'] or (len(clean) >= 3 and clean in spec['label'].lower()):
            return key
    return None


def resolve_spaceport_dest(query: str) -> str | None:
    clean = ' '.join(str(query or '').strip().lower().split())
    if not clean:
        return None
    spaceports = set(sandbox_mod.PLANET_SPACEPORT.values())
    if clean in spaceports:
        return clean
    if clean in sandbox_mod.ZONE_BY_ID:
        return None
    for planet, sp_id in sandbox_mod.PLANET_SPACEPORT.items():
        if clean == planet.lower() or (len(clean) >= 3 and clean in planet.lower()):
            return sp_id
    return None


def crew_rank(prec: dict, role: str, *, active_only: bool = True) -> int:
    ensure_fleet_fields(prec)
    entry = prec['ship_crew'].get(role)
    if not isinstance(entry, dict):
        return 0
    if active_only and bool(entry.get('paused')):
        return 0
    return _safe_int(entry.get('rank'), 0, low=0, high=MAX_CREW_RANK)


def bay_tier(prec: dict, hull_key: str, bay_key: str) -> int:
    ensure_fleet_fields(prec)
    hull_map = prec['ship_upgrades'].get(str(hull_key or '').strip().lower())
    if not isinstance(hull_map, dict):
        return 0
    return _safe_int(hull_map.get(bay_key), 0, low=0, high=MAX_UPGRADE_TIER)


def ship_vault_slot_bonus(prec: dict) -> int:
    ensure_fleet_fields(prec)
    best = 0
    for hull_map in prec['ship_upgrades'].values():
        if isinstance(hull_map, dict):
            t = _safe_int(hull_map.get('cargo_vault'), 0, low=0, high=MAX_UPGRADE_TIER)
            if t > best:
                best = t
    return int(VAULT_SLOT_BONUS.get(best, 0))


def staged_orbit_for(prec: dict, hull_key: str) -> str:
    ensure_fleet_fields(prec)
    key = str(hull_key or '').strip().lower()
    if not key or key == 'ship_ebon_hawk':
        return ''
    sp_id = str(prec['ship_staging'].get(key) or '').strip().lower()
    if sp_id in sandbox_mod.PLANET_SPACEPORT.values():
        return sp_id
    return ''


def owned_non_ebon_hulls(daemon, prec: dict) -> list[sandbox_mod.ShipHullSpec]:
    unlocked = set(daemon._player_unlocked_ships(prec))
    return [
        h for h in daemon._available_ship_hulls()
        if h.key in unlocked and h.key != 'ship_ebon_hawk'
    ]


def _planet_label_for_zone(zone_id: str) -> str:
    spec = sandbox_mod.ZONE_BY_ID.get(str(zone_id or '').strip().lower())
    return spec.planet if spec is not None else str(zone_id or 'Unknown')


def effective_jump_cost(daemon, pname: str, hull_key: str = '', *, prec: dict | None = None) -> tuple[int, str]:
    from . import mmo_economy as econ

    p = prec if isinstance(prec, dict) else daemon._ensure_player(pname, refresh_from_disk=True)
    ensure_fleet_fields(p)
    v_mult = max(0.25, _safe_float(econ._daemon_price_multiplier(daemon), 1.0))
    cap_r = crew_rank(p, 'captain', active_only=True)
    disc = CAPTAIN_JUMP_DISCOUNT.get(cap_r, 0.0)
    raw = int(round(JUMP_BASE_COST * v_mult * (1.0 - disc)))
    cost = max(100, raw)
    note = f"Captain R{cap_r} -{int(disc * 100)}%" if cap_r > 0 else 'standard'
    return cost, note


def can_spaceport_board_hull(
    daemon,
    owner_prec: dict,
    hull: sandbox_mod.ShipHullSpec,
    current_zone_id: str,
) -> tuple[bool, str]:
    cur_z = str(current_zone_id or '').strip().lower()
    if hull.key == 'ship_ebon_hawk' or cur_z == sandbox_mod.EBON_HAWK_ZONE_ID or sandbox_mod.is_ship_zone(cur_z):
        return True, 'shuttle'
    orbit = staged_orbit_for(owner_prec, hull.key)
    if not orbit or cur_z == orbit:
        return True, 'docked'
    if crew_rank(owner_prec, 'captain', active_only=True) >= 1:
        return True, 'captain_shuttle'
    planet_lbl = _planet_label_for_zone(orbit)
    return False, (
        f"[ORBITAL STAGING] {hull.name} is staged over {planet_lbl} ({orbit}). "
        f"Board your Ebon Hawk to shuttle aboard, stage it here from the Comlink's fleet screen, "
        f"or hire a Flagship Captain."
    )


def _debit_credits(daemon, guest_entry: dict | None, pname: str, amount: int, label: str) -> tuple[bool, str]:
    from . import mmo_economy as econ

    amt = int(amount)
    if amt <= 0:
        return True, ''
    if guest_entry is None or daemon is None:
        return False, f"[FLEET] {pname}: must be connected in-game to authorize {amt} cr for {label}."
    tref = econ._target_ref(guest_entry, pname)
    try:
        credits, _ = econ.inspect_inventory(daemon, guest_entry, pname)
    except RuntimeError as err:
        return False, f"[FLEET] {pname}: cannot check wallet ({err})."
    if credits < amt:
        return False, f"[FLEET] {pname}: need {amt} cr for {label} (have {credits} cr)."
    try:
        daemon._sandbox_op('grant', tref, 0, -amt, '-')
    except RuntimeError as err:
        return False, f"[FLEET] {pname}: credit debit failed ({err})."
    return True, ''


def _refund_credits(daemon, guest_entry: dict | None, pname: str, amount: int) -> None:
    from . import mmo_economy as econ

    if int(amount) <= 0 or guest_entry is None or daemon is None:
        return
    try:
        daemon._sandbox_op('grant', econ._target_ref(guest_entry, pname), 0, int(amount), '-')
    except RuntimeError:
        pass


def _transit_blocked(daemon, pname: str, label: str = 'FLEET') -> tuple[bool, str] | None:
    if daemon is not None and admission.service_blocked(daemon, pname):
        return False, f"[{label}] {pname}: hyperspace transit in progress - service unavailable until arrival."
    return None


def stage_ship(
    daemon,
    guest_entry: dict | None,
    pname: str,
    hull_query: str,
    dest_query: str,
    *,
    now_ts: float | None = None,
    cooldown_sec: float = JUMP_COOLDOWN_SEC,
) -> tuple[bool, str]:
    if (blk := _transit_blocked(daemon, pname, 'STAGE')) is not None:
        return blk
    hull = sandbox_mod.resolve_ship_hull(hull_query) if hull_query else daemon._active_ship_hull_for(pname, refresh_owner=True)
    if hull is None:
        return False, f"[STAGE] {pname}: unknown ship hull '{hull_query}'."
    if hull.key == 'ship_ebon_hawk':
        return False, f"[STAGE] {pname}: your Ebon Hawk is your personal shuttle — fly it from the Galaxy Map."
    dest_id = resolve_spaceport_dest(dest_query)
    if not dest_id:
        return False, f"[STAGE] {pname}: '{dest_query}' is not a valid orbital spaceport planet."
    dest_spec = sandbox_mod.ZONE_BY_ID.get(dest_id)
    gmode = str(getattr(getattr(daemon, 'config', None), 'galaxy_mode', 'k1') or 'k1').lower()
    if dest_spec is None or (gmode == 'k1' and dest_spec.game_id == 'k2') or (gmode == 'k2' and dest_spec.game_id == 'k1'):
        return False, f"[STAGE] {pname}: {dest_id} requires matching server galaxy mode."
    if not (sandbox_mod.zone_installed(daemon.game_dir, dest_id) or sandbox_mod.zone_installed(daemon.root, dest_id)):
        return False, f"[STAGE] {pname}: '{dest_spec.label}' is not installed on this server."

    now = _safe_float(time.time() if now_ts is None else now_ts, time.time())
    cd = max(0.0, _safe_float(cooldown_sec, JUMP_COOLDOWN_SEC))
    with _fleet_lock(daemon):
        prec = daemon._ensure_player(pname, refresh_from_disk=True)
        ensure_fleet_fields(prec)
        unlocked = set(daemon._player_unlocked_ships(prec))
        avail = {h.key for h in daemon._available_ship_hulls()}
        if hull.key not in unlocked or hull.key not in avail:
            return False, f"[STAGE] {pname}: unlock {hull.name} before staging it in orbit."
        cur_orbit = staged_orbit_for(prec, hull.key)
        if cur_orbit == dest_id:
            return False, f"[STAGE] {pname}: {hull.short_name} is already staged in orbit above {dest_spec.planet} ({dest_id})."
        last_j = _safe_float(prec['ship_last_jump_at'].get(hull.key), 0.0)
        if cd > 0 and last_j > 0 and (now - last_j) < cd:
            rem = int(max(1, round(cd - (now - last_j))))
            return False, f"[STAGE] {pname}: hyperdrive cooling down for {hull.short_name} ({rem}s remaining)."

        cost, note = effective_jump_cost(daemon, pname, hull.key, prec=prec)
        ok_pay, perr = _debit_credits(daemon, guest_entry, pname, cost, f"orbital jump ({hull.short_name} -> {dest_spec.planet})")
        if not ok_pay:
            return False, perr

        prev_orbit = prec['ship_staging'].get(hull.key)
        prev_jump = prec['ship_last_jump_at'].get(hull.key)
        prev_planet = prec.get('ship_planet')
        prec['ship_staging'][hull.key] = dest_id
        prec['ship_last_jump_at'][hull.key] = now
        if str(prec.get('active_ship_hull') or '') == hull.key:
            prec['ship_planet'] = dest_id
        daemon._dirty_players.add(pname)
        try:
            daemon._save_players(names=[pname])
        except Exception as err:
            if prev_orbit is None:
                prec['ship_staging'].pop(hull.key, None)
            else:
                prec['ship_staging'][hull.key] = prev_orbit
            if prev_jump is None:
                prec['ship_last_jump_at'].pop(hull.key, None)
            else:
                prec['ship_last_jump_at'][hull.key] = prev_jump
            prec['ship_planet'] = prev_planet
            _refund_credits(daemon, guest_entry, pname, cost)
            return False, f"[STAGE] {pname}: failed saving orbital jump ({err})."

    return True, f"[ORBITAL JUMP] {pname} staged {hull.name} over {dest_spec.planet} ({dest_id}) for {cost} cr ({note})."


def shuttle_to_ship(
    daemon,
    guest_entry: dict | None,
    pname: str,
    hull_query: str = '',
    *,
    clients=None,
) -> tuple[bool, str]:
    if (blk := _transit_blocked(daemon, pname, 'SHUTTLE')) is not None:
        return blk
    cur_z = str(getattr(getattr(daemon, 'zone', None), 'zone_id', '') or '').strip().lower()
    if not sandbox_mod.is_ship_zone(cur_z) and cur_z not in sandbox_mod.PLANET_SPACEPORT.values():
        return False, f"[SHUTTLE] {pname}: shuttle docking requires your Ebon Hawk or a planetary Spaceport."

    if not daemon._may_prepare_travel(pname, guest_entry):
        return False, f"[SHUTTLE] {pname}: travel unavailable. Please retry."
    try:
        prec = travel_profiles.read(daemon, pname)
    except travel_profiles.Paused:
        return False, '[SHUTTLE] Travel paused. Check character progress.'
    ensure_fleet_fields(prec)
    q = str(hull_query or '').strip()

    if cur_z != sandbox_mod.EBON_HAWK_ZONE_ID and (not q or q.lower() in ('ebon', 'hawk', 'ebon_hawk', 'ebo_m12aa')):
        ok = daemon._travel_to_zone(pname, sandbox_mod.EBON_HAWK_ZONE_ID, guest_entry=guest_entry)
        return (ok, f"[SHUTTLE] {pname} returned to Ebon Hawk.") if ok else (False, f"[SHUTTLE] {pname}: failed boarding Ebon Hawk.")

    if q:
        hull = sandbox_mod.resolve_ship_hull(q)
        if hull is None:
            return False, f"[SHUTTLE] {pname}: unknown flagship '{hull_query}'."
        ok = daemon._board_ship(pname, guest_entry, hull.key, clients=clients)
        return (ok, f"[SHUTTLE] {pname} docking with {hull.name}.") if ok else (False, f"[SHUTTLE] {pname}: unable to dock with {hull.name}.")

    # No query while on Ebon Hawk: pick active non-Ebon flagship, else first staged/owned capital hull
    active = daemon._active_ship_hull_for(pname)
    target_hull = active if active.key != 'ship_ebon_hawk' else None
    if target_hull is None:
        owned = owned_non_ebon_hulls(daemon, prec)
        staged = [h for h in owned if staged_orbit_for(prec, h.key)]
        target_hull = staged[0] if staged else (owned[0] if owned else None)
    if target_hull is None:
        return False, f"[SHUTTLE] {pname}: unlock a Republic/Sith ship hull in the Comlink hangar before shuttling."
    ok = daemon._board_ship(pname, guest_entry, target_hull.key, clients=clients)
    return (ok, f"[SHUTTLE] {pname} docking with {target_hull.name}.") if ok else (False, f"[SHUTTLE] {pname}: shuttle launch aborted.")


def hire_or_promote_crew(
    daemon,
    guest_entry: dict | None,
    pname: str,
    role_query: str,
    *,
    now_ts: float | None = None,
) -> tuple[bool, str]:
    if (blk := _transit_blocked(daemon, pname, 'CREW')) is not None:
        return blk
    role = resolve_crew_role(role_query)
    if role is None:
        return False, f"[CREW] {pname}: unknown crew role '{role_query}' (captain, engineer, armorer, medic, quartermaster)."
    now = _safe_float(time.time() if now_ts is None else now_ts, time.time())
    with _fleet_lock(daemon):
        prec = daemon._ensure_player(pname, refresh_from_disk=True)
        ensure_fleet_fields(prec)
        cur_entry = prec['ship_crew'].get(role) or {}
        if not isinstance(cur_entry, dict):
            cur_entry = {}
        cur_rank = _safe_int(cur_entry.get('rank'), 0, low=0)
        if cur_rank >= MAX_CREW_RANK:
            return False, f"[CREW] {pname}: {CREW_ROLES[role]['label']} is already Rank {MAX_CREW_RANK} (Max)."
        next_rank = cur_rank + 1
        cost = int(CREW_HIRE_COSTS[next_rank])
        ok_pay, perr = _debit_credits(daemon, guest_entry, pname, cost, f"{CREW_ROLES[role]['label']} R{next_rank}")
        if not ok_pay:
            return False, perr
        prev_snap = dict(cur_entry) if cur_entry else None
        hired_ts = _safe_float(cur_entry.get('hired_at'), 0.0) or now
        prec['ship_crew'][role] = {
            'rank': next_rank,
            'hired_at': hired_ts,
            'last_payroll_at': now,
            'paused': False,
        }
        daemon._dirty_players.add(pname)
        try:
            daemon._save_players(names=[pname])
        except Exception as err:
            if prev_snap is None:
                prec['ship_crew'].pop(role, None)
            else:
                prec['ship_crew'][role] = prev_snap
            _refund_credits(daemon, guest_entry, pname, cost)
            return False, f"[CREW] {pname}: failed saving crew contract ({err})."

    _notify_ship_deck_changed(daemon, pname)
    verb = 'hired' if cur_rank == 0 else 'promoted'
    return True, (
        f"[CREW] {pname} {verb} {CREW_ROLES[role]['label']} (Rank {next_rank}, {cost} cr; "
        f"upkeep {CREW_UPKEEP_COSTS[next_rank]} cr/cycle)."
    )


def fire_crew(daemon, pname: str, role_query: str) -> tuple[bool, str]:
    if (blk := _transit_blocked(daemon, pname, 'CREW')) is not None:
        return blk
    role = resolve_crew_role(role_query)
    if role is None:
        return False, f"[CREW] {pname}: unknown crew role '{role_query}'."
    with _fleet_lock(daemon):
        prec = daemon._ensure_player(pname, refresh_from_disk=True)
        ensure_fleet_fields(prec)
        if role not in prec['ship_crew']:
            return False, f"[CREW] {pname}: no {CREW_ROLES[role]['label']} on active roster."
        prec['ship_crew'].pop(role, None)
        daemon._dirty_players.add(pname)
        daemon._save_players(names=[pname])
    _notify_ship_deck_changed(daemon, pname)
    return True, f"[CREW] {pname} dismissed {CREW_ROLES[role]['label']}."


def deposit_fuel_escrow(daemon, guest_entry: dict | None, pname: str, amount_raw) -> tuple[bool, str]:
    if (blk := _transit_blocked(daemon, pname, 'ESCROW')) is not None:
        return blk
    if isinstance(amount_raw, bool) or amount_raw is None:
        return False, f"[ESCROW] {pname}: specify a valid credit amount."
    try:
        if isinstance(amount_raw, str):
            s = amount_raw.strip()
            if not s:
                raise ValueError('empty')
            amt_f = float(s)
        else:
            amt_f = float(amount_raw)
    except (TypeError, ValueError, OverflowError):
        return False, f"[ESCROW] {pname}: specify a valid credit amount."
    if not math.isfinite(amt_f) or not amt_f.is_integer():
        return False, f"[ESCROW] {pname}: escrow deposit must be 1..1,000,000 cr."
    amt = int(amt_f)
    if amt <= 0 or amt > 1_000_000:
        return False, f"[ESCROW] {pname}: escrow deposit must be 1..1,000,000 cr."

    with _fleet_lock(daemon):
        prec = daemon._ensure_player(pname, refresh_from_disk=True)
        ensure_fleet_fields(prec)
        ok_pay, perr = _debit_credits(daemon, guest_entry, pname, amt, 'Ship Fuel & Payroll Escrow')
        if not ok_pay:
            return False, perr
        prev_escrow = _safe_int(prec.get('ship_fuel_escrow'), 0, low=0)
        prev_crew = {k: dict(v) for k, v in prec['ship_crew'].items() if isinstance(v, dict)}
        prec['ship_fuel_escrow'] = prev_escrow + amt

        # Resume any paused crew members by settling 1 reactivation upkeep cycle cleanly
        resumed = []
        now = float(time.time())
        for role, entry in prec['ship_crew'].items():
            if not isinstance(entry, dict) or not entry.get('paused'):
                continue
            rk = _safe_int(entry.get('rank'), 1, low=1, high=MAX_CREW_RANK)
            upkeep = int(CREW_UPKEEP_COSTS[rk])
            if prec['ship_fuel_escrow'] >= upkeep:
                prec['ship_fuel_escrow'] -= upkeep
                entry['paused'] = False
                entry['last_payroll_at'] = now
                resumed.append(CREW_ROLES.get(role, {}).get('short', role))

        daemon._dirty_players.add(pname)
        try:
            daemon._save_players(names=[pname])
        except Exception as err:
            prec['ship_fuel_escrow'] = prev_escrow
            prec['ship_crew'] = prev_crew
            _refund_credits(daemon, guest_entry, pname, amt)
            return False, f"[ESCROW] {pname}: save failed ({err})."

    if resumed:
        _notify_ship_deck_changed(daemon, pname)
    extra = f" | Resumed crew: {', '.join(resumed)}" if resumed else ''
    return True, f"[ESCROW] {pname} deposited {amt} cr (Escrow balance: {prec['ship_fuel_escrow']} cr){extra}."


def process_crew_payroll(
    daemon,
    pname: str,
    *,
    now_ts: float | None = None,
    payroll_interval_sec: float = PAYROLL_INTERVAL_SEC,
    guest: dict | None = None,
) -> list[str]:
    if admission.service_blocked(daemon, pname):
        return []
    now = _safe_float(time.time() if now_ts is None else now_ts, time.time())
    notes: list[str] = []
    changed = False
    interval = max(1.0, _safe_float(payroll_interval_sec, PAYROLL_INTERVAL_SEC))
    with _fleet_lock(daemon):
        try:
            prec = travel_profiles.read(daemon, pname)
        except travel_profiles.Paused:
            return []
        if guest is not None and not admission.service_blocked(daemon, pname):
            # A fresh escrow read also reloads the level from the last save.
            from .mmo_progression import effective_level
            prec['last_level'] = effective_level(guest, prec, daemon.config.galaxy_mode)
        ensure_fleet_fields(prec)
        for role, entry in prec['ship_crew'].items():
            if not isinstance(entry, dict):
                continue
            rk = _safe_int(entry.get('rank'), 0, low=0, high=MAX_CREW_RANK)
            if rk <= 0 or entry.get('paused'):
                continue
            last_p = _safe_float(entry.get('last_payroll_at'), 0.0)
            if last_p <= 0.0:
                entry['last_payroll_at'] = now
                changed = True
                continue
            if (now - last_p) < interval:
                continue
            cycles = min(24, max(1, int((now - last_p) // interval)))
            due = int(CREW_UPKEEP_COSTS[rk]) * cycles
            if prec['ship_fuel_escrow'] >= due:
                prec['ship_fuel_escrow'] -= due
                entry['last_payroll_at'] = last_p + cycles * interval
                entry['paused'] = False
                changed = True
                notes.append(f"[PAYROLL] {pname}: paid {due} cr escrow for {CREW_ROLES[role]['short']} R{rk}.")
            else:
                entry['paused'] = True
                entry['last_payroll_at'] = now
                changed = True
                notes.append(f"[CREW PAUSED] {pname}: {CREW_ROLES[role]['short']} R{rk} paused (fund the fuel escrow).")
        if changed:
            daemon._dirty_players.add(pname)
            try:
                travel_profiles.save(daemon, [pname])
            except travel_profiles.Paused:
                return []
            if any('[CREW PAUSED]' in n for n in notes):
                _notify_ship_deck_changed(daemon, pname)
    return notes


def orbital_refuel_cost(daemon, prec: dict, planet: str) -> int:
    """Quote the eligible price on a private profile copy. The crafting batch owns the debit."""
    from . import mmo_crafting as craft_mod
    from . import mmo_economy as econ

    if not planet:
        return 0
    ensure_fleet_fields(prec)
    eng_rk = crew_rank(prec, 'engineer', active_only=True)
    if eng_rk <= 0:
        return 0
    # Require an owned capital hull staged above this exact planet
    target_p = str(planet).strip().lower()
    unlocked = set(daemon._player_unlocked_ships(prec))
    has_orbit = any(
        h_key in unlocked
        and sp_id in sandbox_mod.ZONE_BY_ID
        and sandbox_mod.ZONE_BY_ID[sp_id].planet.lower() == target_p
        for h_key, sp_id in prec['ship_staging'].items()
        if h_key != 'ship_ebon_hawk'
    )
    if not has_orbit:
        return 0
    v_mult = max(0.25, _safe_float(econ._daemon_price_multiplier(daemon), 1.0))
    base_full = float(craft_mod.harvester_fuel_cost_for(v_mult, use_techparts=False))
    disc = ENGINEER_FUEL_DISCOUNT.get(eng_rk, 0.0)
    cost = max(120, int(round(base_full * (float(ENGINEER_REFUEL_CYCLES) / float(craft_mod.HARVESTER_FUEL_CYCLES)) * (1.0 - disc))))
    if prec['ship_fuel_escrow'] < cost:
        return 0
    return cost


def shipboard_crafting_quality_bonus(daemon, pname: str) -> int:
    if daemon is None or not sandbox_mod.is_ship_zone(getattr(getattr(daemon, 'zone', None), 'zone_id', '')):
        return 0
    prec = daemon._ensure_player(pname, refresh_from_disk=True)
    ensure_fleet_fields(prec)
    arm_rk = crew_rank(prec, 'armorer', active_only=True)
    active = daemon._active_ship_hull_for(pname, refresh_owner=True)
    forge_t = bay_tier(prec, active.key, 'crafting_forge')
    return min(MAX_SHIPBOARD_QUALITY_BONUS, ARMORER_QUALITY_BONUS.get(arm_rk, 0) + FORGE_QUALITY_BONUS.get(forge_t, 0))


def medpac_requisition_cost(daemon, pname: str, base_cost: int = 200) -> tuple[int, str]:
    """Compute Kolto Supply Crate price safely above total NPC vendor sell value across 0.25x..5.0x."""
    from . import mmo_economy as econ

    zid = getattr(getattr(daemon, 'zone', None), 'zone_id', '') if daemon is not None else ''
    if not daemon or not sandbox_mod.is_ship_zone(zid):
        return int(base_cost), ''
    prec = daemon._ensure_player(pname, refresh_from_disk=True)
    ensure_fleet_fields(prec)
    med_rk = crew_rank(prec, 'medic', active_only=True)
    active = daemon._active_ship_hull_for(pname, refresh_owner=True)
    bay_t = bay_tier(prec, active.key, 'medbay')
    disc = min(0.30, MEDIC_DISCOUNT_PCT.get(med_rk, 0.0) + MEDBAY_DISCOUNT_PCT.get(bay_t, 0.0))
    if disc <= 0.0:
        return int(base_cost), ''
    v_mult = max(0.25, _safe_float(econ._daemon_price_multiplier(daemon), 1.0))
    crys_tpl = 'u_l_crys_01' if getattr(getattr(daemon, 'zone', None), 'game_id', 'k1') == 'k2' else 'g_w_sbrcrstl01'
    med_sell = max(
        econ.sell_value_for('g_i_medeqpmnt02', price_multiplier=v_mult),
        econ.sell_value_for('g_i_medeqpmnt04', price_multiplier=v_mult),
    )
    min_safe = (
        med_sell
        + econ.sell_value_for(crys_tpl, price_multiplier=v_mult)
        + 20
    )
    discounted = max(min_safe, int(round(int(base_cost) * (1.0 - disc))))
    return discounted, f"Medbay R{bay_t}/Medic R{med_rk}"


def upgrade_deck_bay(
    daemon,
    guest_entry: dict | None,
    pname: str,
    hull_query: str,
    bay_query: str,
) -> tuple[bool, str]:
    if (blk := _transit_blocked(daemon, pname, 'DECK UPGRADE')) is not None:
        return blk
    hull = sandbox_mod.resolve_ship_hull(hull_query) if hull_query else daemon._active_ship_hull_for(pname, refresh_owner=True)
    if hull is None:
        return False, f"[DECK UPGRADE] {pname}: unknown ship hull '{hull_query}'."
    bay = resolve_deck_bay(bay_query)
    if bay is None:
        opts = ', '.join(DECK_BAYS.keys())
        return False, f"[DECK UPGRADE] {pname}: unknown bay '{bay_query}' ({opts})."

    with _fleet_lock(daemon):
        prec = daemon._ensure_player(pname, refresh_from_disk=True)
        ensure_fleet_fields(prec)
        unlocked = set(daemon._player_unlocked_ships(prec))
        if hull.key not in unlocked:
            return False, f"[DECK UPGRADE] {pname}: unlock {hull.name} before upgrading its deck bays."
        hull_map = prec['ship_upgrades'].setdefault(hull.key, {})
        cur_t = _safe_int(hull_map.get(bay), 0, low=0)
        if cur_t >= MAX_UPGRADE_TIER:
            return False, f"[DECK UPGRADE] {pname}: {hull.short_name} {DECK_BAYS[bay]['label']} is already Tier {MAX_UPGRADE_TIER}."
        nxt_t = cur_t + 1
        cost = int(UPGRADE_TIER_COSTS[nxt_t])
        ok_pay, perr = _debit_credits(daemon, guest_entry, pname, cost, f"{hull.short_name} {DECK_BAYS[bay]['short']} T{nxt_t}")
        if not ok_pay:
            return False, perr

        hull_map[bay] = nxt_t
        daemon._dirty_players.add(pname)
        try:
            daemon._save_players(names=[pname])
        except Exception as err:
            if cur_t == 0:
                hull_map.pop(bay, None)
            else:
                hull_map[bay] = cur_t
            _refund_credits(daemon, guest_entry, pname, cost)
            return False, f"[DECK UPGRADE] {pname}: failed saving upgrade ({err})."

    _notify_ship_deck_changed(daemon, pname)
    return True, (
        f"[DECK UPGRADED] {pname} built {hull.short_name} -> {DECK_BAYS[bay]['label']} Tier {nxt_t} ({cost} cr)!"
    )


def _active_mission_discounts(prec: dict, unlocked=None) -> tuple[float, float, str, int]:
    ensure_fleet_fields(prec)
    unlocked_set = {str(x).strip().lower() for x in unlocked} if unlocked is not None else None
    active_key = str(prec.get('active_ship_hull') or 'ship_ebon_hawk').lower()
    # Find best engineering bay among staged owned capital hulls (preferring active flagship)
    if unlocked_set is None or active_key in unlocked_set:
        eng_t = bay_tier(prec, active_key, 'engineering_bay')
        stage_hull = active_key if staged_orbit_for(prec, active_key) else ''
    else:
        eng_t = 0
        stage_hull = ''
    for hk in prec['ship_staging']:
        if unlocked_set is not None and str(hk).strip().lower() not in unlocked_set:
            continue
        if staged_orbit_for(prec, hk):
            if not stage_hull:
                stage_hull = hk
            eng_t = max(eng_t, bay_tier(prec, hk, 'engineering_bay'))
    disc = ENGINEERING_BAY_DISCOUNT.get(eng_t, 0.0)
    cost = max(MISSION_MIN_COST, int(round(MISSION_BASE_COST * (1.0 - disc))))
    dur = max(MISSION_MIN_DURATION_SEC, float(round(MISSION_DURATION_SEC * (1.0 - disc))))
    return float(cost), float(dur), stage_hull, eng_t


def start_salvage_mission(
    daemon,
    guest_entry: dict | None,
    pname: str,
    family_query: str = 'ore',
    *,
    now_ts: float | None = None,
) -> tuple[bool, str]:
    if (blk := _transit_blocked(daemon, pname, 'MISSION')) is not None:
        return blk
    fam = str(family_query or 'ore').strip().lower()
    if fam not in MISSION_FAMILIES:
        return False, f"[MISSION] {pname}: material family must be ore, crystal, fiber, or bio."
    now = _safe_float(time.time() if now_ts is None else now_ts, time.time())

    with _fleet_lock(daemon):
        prec = daemon._ensure_player(pname, refresh_from_disk=True)
        ensure_fleet_fields(prec)
        qm_rk = crew_rank(prec, 'quartermaster', active_only=True)
        if qm_rk <= 0:
            return False, f"[MISSION] {pname}: hire & fund an active Quartermaster first."
        unlocked = set(daemon._player_unlocked_ships(prec))
        staged_owned = [hk for hk in prec['ship_staging'] if hk in unlocked and staged_orbit_for(prec, hk)]
        if not staged_owned:
            return False, f"[MISSION] {pname}: stage an owned flagship over a planet first."
        if len(prec['ship_missions']) >= MISSION_MAX_ACTIVE:
            return False, f"[MISSION] {pname}: {len(prec['ship_missions'])}/{MISSION_MAX_ACTIVE} missions queued; claim finished ones first."

        cost_f, dur_f, stage_hull, _eng_t = _active_mission_discounts(prec, unlocked=unlocked)
        cost = int(cost_f)
        if stage_hull not in staged_owned:
            stage_hull = staged_owned[0]
        orbit_z = staged_orbit_for(prec, stage_hull)
        planet = _planet_label_for_zone(orbit_z)

        ok_pay, perr = _debit_credits(daemon, guest_entry, pname, cost, f"Quartermaster {fam} survey ({planet})")
        if not ok_pay:
            return False, perr

        qty = 2 + (1 if qm_rk >= 3 else 0)
        entry = {
            'mission_id': f'qm_{int(now * 1000) % 1000000}',
            'family': fam,
            'planet': planet,
            'hull_key': stage_hull,
            'qty': qty,
            'cost': cost,
            'started_at': now,
            'ready_at': now + dur_f,
        }
        prec['ship_missions'].append(entry)
        daemon._dirty_players.add(pname)
        try:
            daemon._save_players(names=[pname])
        except Exception as err:
            prec['ship_missions'].pop()
            _refund_credits(daemon, guest_entry, pname, cost)
            return False, f"[MISSION] {pname}: failed saving expedition ({err})."

    return True, f"[MISSION] {pname}'s Quartermaster launched {fam} salvage over {planet} (-{cost} cr, ready in {int(dur_f)}s)."


def claim_salvage_missions(daemon, pname: str, *, now_ts: float | None = None) -> tuple[bool, str]:
    if (blk := _transit_blocked(daemon, pname, 'MISSION')) is not None:
        return blk
    from . import mmo_crafting as craft_mod

    now = _safe_float(time.time() if now_ts is None else now_ts, time.time())
    cmgr = getattr(daemon, 'craft_mgr', None)
    if cmgr is None:
        return False, f"[MISSION] {pname}: Crafting subsystem unavailable."

    with _fleet_lock(daemon):
        prec = daemon._ensure_player(pname, refresh_from_disk=True)
        ensure_fleet_fields(prec)
        missions = [m for m in prec['ship_missions'] if isinstance(m, dict)]
        if not missions:
            return False, f"[MISSION] {pname}: no active Quartermaster expeditions."
        ready = [m for m in missions if now >= _safe_float(m.get('ready_at'), 0.0)]
        pending = [m for m in missions if now < _safe_float(m.get('ready_at'), 0.0)]
        if not ready:
            rem = int(max(1, round(min(_safe_float(m.get('ready_at'), now) - now for m in pending))))
            return False, f"[MISSION] {pname}: {len(pending)} expedition(s) in flight (~{rem}s remaining)."

        claimed_msgs = []
        kept_failed = []
        epoch = craft_mod.current_epoch_index(now_ts=now)
        for m in ready:
            planet = str(m.get('planet') or 'Dantooine')
            fam = str(m.get('family') or 'ore').strip().lower()
            if fam not in MISSION_FAMILIES:
                fam = 'ore'
            qty = _safe_int(m.get('qty'), 2, low=1, high=10)
            stats = craft_mod.roll_planet_survey(cmgr.server_seed, planet, epoch)
            ok_add, add_msg, _lot = cmgr.add_material_lot(pname, fam, planet, stats, qty=qty)
            if ok_add:
                claimed_msgs.append(add_msg)
            else:
                kept_failed.append(m)

        prec['ship_missions'] = kept_failed + pending
        daemon._dirty_players.add(pname)
        daemon._save_players(names=[pname])

    if not claimed_msgs:
        return False, f"[MISSION] {pname}: material bag full ({craft_mod.MAX_MATERIAL_LOTS} lots max) — salvage kept safely."
    return True, f"[SALVAGE CLAIMED] {pname}: " + "; ".join(claimed_msgs)


def format_fleet_summary(daemon, pname: str) -> str:
    prec = daemon._ensure_player(pname, refresh_from_disk=True)
    ensure_fleet_fields(prec)
    active = daemon._active_ship_hull_for(pname, refresh_owner=True)
    orbit = staged_orbit_for(prec, active.key)
    orbit_str = f"{_planet_label_for_zone(orbit)} ({orbit})" if orbit else 'Current Docked Port'
    crew_parts = [
        f"{CREW_ROLES[r]['short']} R{_safe_int(e.get('rank'), 0, low=0, high=MAX_CREW_RANK)}{'(PAUSED)' if e.get('paused') else ''}"
        for r, e in prec['ship_crew'].items()
        if r in CREW_ROLES and isinstance(e, dict) and _safe_int(e.get('rank'), 0, low=0, high=MAX_CREW_RANK) > 0
    ]
    bays = prec['ship_upgrades'].get(active.key) or {}
    bay_parts = [
        f"{DECK_BAYS[b]['short']} T{_safe_int(t, 0, low=0, high=MAX_UPGRADE_TIER)}"
        for b, t in (bays.items() if isinstance(bays, dict) else ())
        if b in DECK_BAYS and _safe_int(t, 0, low=0, high=MAX_UPGRADE_TIER) > 0
    ]
    return (
        f"[FLEET OPS] {pname} | Flagship: {active.short_name} @ {orbit_str} | "
        f"Escrow: {prec['ship_fuel_escrow']} cr | "
        f"Crew: {', '.join(crew_parts) or 'None'} | "
        f"Upgrades: {', '.join(bay_parts) or 'None'}"
    )
