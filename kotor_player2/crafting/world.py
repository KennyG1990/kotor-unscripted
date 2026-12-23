"""Keeping workbenches, veins and harvesters in the live zones in step with crafting state."""
from __future__ import annotations

import math
from .. import sandbox as sandbox_mod

from .catalog import (
    FRONTIER_HARVEST_ZONES,
    MATERIAL_FAMILIES,
    PLC_HARVESTER,
    PLC_RESOURCE_VEINS,
    PLC_RESOURCE_VEIN_BY_FAMILY,
    PLC_WORKBENCH,
)
from .manager import CraftingManager


# ---------------------------------------------------------------------------
# Live World Synchronization, ModMenuScreen Synthesis UI & Chat Commands
# ---------------------------------------------------------------------------

def _craft_mgr(daemon) -> CraftingManager:
    mgr = getattr(daemon, 'craft_mgr', None)
    if mgr is None:
        mgr = CraftingManager(daemon.server_dir, lock=getattr(daemon, 'shared_players_lock', None))
        daemon.craft_mgr = mgr
    return mgr


def sync_zone_crafting_objects(
    daemon,
    *,
    base_pt,
    walkable_pts: list,
    avoid_pts: list,
) -> None:
    """Spawn Master Workbench in Hub zones and clickable Resource Veins in non-safe frontier/wilds zones."""
    daemon.zone_craft_nodes = {}
    daemon.zone_workbench = None
    if sandbox_mod.is_ship_zone(daemon.zone.zone_id) or daemon.zone.kind in ('flashpoint', 'raid'):
        return

    bx, by, bz = float(base_pt[0]), float(base_pt[1]), float(base_pt[2])
    clean_avoid = [
        (float(p[0]), float(p[1]))
        for p in (avoid_pts or ())
        if isinstance(p, (list, tuple)) and len(p) >= 2
    ]

    # 1. Master Workbench ONLY in hub zones
    if bool(getattr(daemon.zone, 'is_hub', False)):
        wb = daemon._spawn_placeable_terminal(
            PLC_WORKBENCH, 'mmo_workbench', 'craft_bench',
            (bx - 3.0, by + 2.2, bz), 'Master Crafting Workbench', avoid_pts=clean_avoid,
        )
        if wb:
            daemon.zone_workbench = wb
            wpos = wb.get('pos') or (bx - 3.0, by + 2.2, bz)
            clean_avoid.append((float(wpos[0]), float(wpos[1])))

    # 2. Clickable Resource Veins ONLY in non-safe frontier / wilds zones
    if not bool(getattr(daemon.zone, 'is_safe_zone', False)):
        families = FRONTIER_HARVEST_ZONES.get(daemon.zone.zone_id) or ('ore', 'crystal')
        pool = [
            pt for pt in (walkable_pts or ())
            if math.hypot(float(pt[0]) - bx, float(pt[1]) - by) >= 6.0
            and all(math.hypot(float(pt[0]) - ax, float(pt[1]) - ay) >= 2.2 for ax, ay in clean_avoid)
        ]
        for idx, fam in enumerate(families[:3]):
            if idx < len(pool):
                pt = pool[idx]
            else:
                ang = idx * 2.1 + 0.7
                pt = (bx + math.cos(ang) * 7.0, by + math.sin(ang) * 7.0, bz)
            app = PLC_RESOURCE_VEIN_BY_FAMILY.get(fam, PLC_RESOURCE_VEINS[idx % len(PLC_RESOURCE_VEINS)])
            role = f'craft_node_{idx}'
            label = f'{daemon.zone.planet} {MATERIAL_FAMILIES[fam]["short"]} Vein'
            rec = daemon._spawn_placeable_terminal(
                app, f'mmo_vein_{idx}', role, pt, label, avoid_pts=clean_avoid,
            )
            if rec:
                rec['family'] = fam
                rec['harvested_until'] = 0.0
                daemon.zone_craft_nodes[role] = rec
                rpos = rec.get('pos') or pt
                clean_avoid.append((float(rpos[0]), float(rpos[1])))

    # 3. Persisted CRAFT-7 Frontier Harvesters in this zone
    sync_zone_harvesters(daemon)


def sync_zone_harvesters(daemon) -> list[dict]:
    """Spawn clickable placeable objects for deployed `CRAFT-7` harvesters in `daemon.zone`."""
    mgr = _craft_mgr(daemon)
    zid = str(getattr(getattr(daemon, 'zone', None), 'zone_id', '') or '').strip().lower()
    if not zid or not hasattr(daemon, '_spawn_placeable_terminal'):
        return []
    existing = getattr(daemon, 'zone_harvesters', None)
    if not isinstance(existing, dict):
        existing = {}
        daemon.zone_harvesters = existing
    spawned: list[dict] = []
    with mgr.lock:
        if not mgr._load_background_unlocked():
            return []
        changed = False
        for h in mgr.data.get('harvesters') or ():
            if str(h.get('zone_id') or '').lower() != zid:
                continue
            hid = str(h.get('harvester_id') or '')
            if hid in existing and int(existing[hid].get('id') or 0) > 0:
                # A prior spawn can be live even if its metadata save conflicted.
                if h.get('obj_id') != existing[hid]['id']:
                    h['obj_id'] = existing[hid]['id']
                    changed = True
                continue
            pos = tuple(float(v) for v in (h.get('pos') or (0.0, 0.0, 0.0)))
            role = f'craft_harv_{hid}'
            label = f"{h['owner']}'s {MATERIAL_FAMILIES.get(h['family'], {}).get('short', h['family'])} Extractor ({hid})"
            rec = daemon._spawn_placeable_terminal(PLC_HARVESTER, f'mmo_harv_{hid}', role, pos, label)
            if rec:
                h['obj_id'] = int(rec['id'])
                if isinstance(rec.get('pos'), (list, tuple)) and len(rec['pos']) >= 3:
                    h['pos'] = [round(float(v), 2) for v in rec['pos'][:3]]
                rec['harvester_id'] = hid
                existing[hid] = rec
                spawned.append(rec)
                changed = True
        if changed:
            mgr._save_background_unlocked()
    return spawned


def apply_death_wear(daemon, pname: str, cid, *, delta: int = -10) -> None:
    mgr = _craft_mgr(daemon)
    tref = str(int(cid)) if cid is not None else pname
    try:
        res = daemon._sandbox_op('item_durability', tref, 'all_equipped', 'delta', int(delta))
    except RuntimeError:
        return
    updated = list((res or {}).get('updated') or ())
    if not updated:
        return
    warned = []
    with mgr.lock:
        mgr._load_unlocked()
        for row in updated:
            tcid = str(row.get('craftId') or '')
            dur = int(row.get('durability') or 0)
            if tcid in mgr.data['crafted_ledger']:
                mgr.data['crafted_ledger'][tcid]['durability'] = dur
            if row.get('attenuated'):
                warned.append(f"{row.get('name')} ({dur}/100)")
        mgr._save_unlocked()
    if warned:
        wear_warning(daemon, pname, warned)


def wear_warning(daemon, pname: str, warned: list) -> None:
    """Tell only the owner, in plain words, that worn-out gear has lost its crafted bonuses (wards included: a boss
    check no longer counts them, GEARCHECK-1). Admins keep the bracketed line."""
    one = len(warned) == 1
    line = (f"Worn out: {', '.join(warned)}. {'Its' if one else 'Their'} crafted bonuses, wards included, stop "
            f"until {'it is' if one else 'they are'} repaired.")
    if hasattr(daemon, '_say_private'):
        daemon._say_private(pname, None, line)
    else:
        daemon._say(line)
    if hasattr(daemon, '_log_admin'):
        daemon._log_admin(f"[WEAR WARNING] {pname}: {', '.join(warned)} <20/100 (bonuses attenuated).")
