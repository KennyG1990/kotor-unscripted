"""initialize_world: building a zone's world when the server starts."""
from __future__ import annotations

import math
import time
from .. import conquest as conquest_mod
from .. import dynamic_quests as dq_mod
from .. import factions as factions_mod
from .. import flashpoint as flashpoint_mod
from .. import mmo_crafting as craft_mod
from .. import mmo_vendors as vendors_mod
from .. import sandbox as sandbox_mod
from .. import society_sim as sim_mod
from .. import vendor_recovery
from ..mmo_server import vaults

from .catalog import (
    ARENA_CHALLENGER_BY_ZONE,
    BOSS_BY_ZONE,
    CAMP_BLUEPRINTS_BY_ZONE,
    CHEST_LOOT_TABLE,
    DEFAULT_BOSS,
    DEFAULT_CAMPS,
    HUB_NPCS,
    K2_CHEST_LOOT_TABLE,
    ZONE_HUB_SPAWN_OVERRIDES,
)
from .loot import strip_and_seed_containers
from .paths import _segment_clear_of_triggers


class WorldInitMixin:
    """initialize_world: building a zone's world when the server starts."""

    def initialize_world(self):
        """Discover anchors, configure authoritative vault, spawn 3D terminals / Flashpoint / World Boss."""
        try:
            self.host.cmd('coopchatsize 2.2')
            self.host.cmd('coopchattime 14 0.08')
        except RuntimeError:
            pass
        self.market_strict = False
        try:
            mode = self._sandbox_op('vault_mode', 1 if self.config.authoritative_vault else 0)
            if isinstance(mode, dict) and mode.get('ok') is True and mode.get('vaultArrival') is True:
                self._vault_arrival = True
            self.market_strict = bool(self.config.authoritative_vault and isinstance(mode, dict)
                                      and mode.get('ok') is True and mode.get('strict') is True)
        except RuntimeError:
            pass
        try:
            self._sandbox_op('pvp', 'rival', 'clear')
            seen_rival_pairs = set()
            for fspec in factions_mod.FACTIONS:
                a_fid = fspec.faction_id
                a_ord = 'jedi' if a_fid == 'jedi_order' else ('sith' if a_fid == 'sith_academy' else a_fid)
                for b_fid in factions_mod.effective_rivals(a_fid):
                    pair = tuple(sorted((a_fid, b_fid)))
                    if pair in seen_rival_pairs:
                        continue
                    seen_rival_pairs.add(pair)
                    b_ord = 'jedi' if b_fid == 'jedi_order' else ('sith' if b_fid == 'sith_academy' else b_fid)
                    self._sandbox_op('pvp', 'rival', a_ord, b_ord, 1)
        except RuntimeError:
            pass
        if self.market_strict and getattr(self, 'market_gateway', False):
            vendor_recovery.import_gateway_vaults(self)
        else:
            vaults.seed(self, vaults.import_plan(self))

        dump = self.host.state('dumpstate 1000')
        self.leader_id = int(dump['leader'])
        self.player_id = int(dump.get('player') or self.leader_id)
        removed_ids = self._clear_story_blockers(dump)
        lpos = dump.get('leaderPos') or [0.0, 0.0, 0.0]
        self._vanilla_entry_pos = (
            (float(lpos[0]), float(lpos[1]), float(lpos[2]))
            if isinstance(lpos, (list, tuple)) and len(lpos) >= 3
            else None
        )
        nearby = [
            obj for obj in (dump.get('nearby') or [])
            if not (isinstance(obj, dict) and int(obj.get('id') or 0) in removed_ids)
        ]
        # Map lowercase waypoint tags (preferred) and door tags to coordinates so
        # doorway module_transition arrivals place guests at LinkedTo entry waypoints.
        entry_waypoints: dict[str, tuple[float, float, float]] = {}
        default_z = float(lpos[2] if isinstance(lpos, (list, tuple)) and len(lpos) >= 3 else 0.0)
        for otype in ('door', 'waypoint'):
            for obj in nearby:
                if not isinstance(obj, dict) or str(obj.get('type') or '').strip().lower() != otype:
                    continue
                tag = str(obj.get('tag') or '').strip().lower()
                pos = obj.get('pos')
                if not tag or not isinstance(pos, (list, tuple)) or len(pos) < 2:
                    continue
                try:
                    wx = float(pos[0])
                    wy = float(pos[1])
                    wz = float(pos[2]) if len(pos) >= 3 else default_z
                except (TypeError, ValueError):
                    continue
                if all(math.isfinite(v) for v in (wx, wy, wz)):
                    entry_waypoints[tag] = (wx, wy, wz)
        self._entry_waypoints = entry_waypoints
        self._zone_has_default_hostiles = any(
            isinstance(obj, dict)
            and obj.get('type') == 'creature'
            and not obj.get('dead')
            and (obj.get('hostile') or obj.get('faction') == 1)
            and int(obj.get('id') or 0) not in (self.leader_id, self.player_id)
            for obj in nearby
        )
        walkable_pts = []
        for obj in nearby:
            if not isinstance(obj, dict) or obj.get('dead'):
                continue
            if obj.get('type') not in ('creature', 'waypoint'):
                continue
            if int(obj.get('id') or 0) in (self.leader_id, self.player_id):
                continue
            pos = obj.get('pos')
            if isinstance(pos, (list, tuple)) and len(pos) >= 2 and math.hypot(float(pos[0]), float(pos[1])) > 5.0:
                z_val = float(pos[2]) if len(pos) >= 3 else float(lpos[2] if len(lpos) >= 3 else 0.0)
                walkable_pts.append((float(pos[0]), float(pos[1]), z_val))
        override_pt = ZONE_HUB_SPAWN_OVERRIDES.get(self.zone.zone_id)
        if override_pt is not None:
            hub_pt = self._safe_point(override_pt, clearance=0.75)
            lpos = [hub_pt[0], hub_pt[1], hub_pt[2]]
            try:
                self.host.cmd('selectleader')
                self.host.cmd(f'setposition {float(hub_pt[0]):.2f} {float(hub_pt[1]):.2f} {float(hub_pt[2]):.2f}')
            except RuntimeError:
                pass
        elif math.hypot(float(lpos[0]), float(lpos[1])) < 2.0 and walkable_pts:
            far_pts = [pt for pt in walkable_pts if math.hypot(pt[0], pt[1]) > 25.0]
            if far_pts:
                xs = sorted(pt[0] for pt in far_pts)
                ys = sorted(pt[1] for pt in far_pts)
                mx, my = xs[len(xs) // 2], ys[len(ys) // 2]
                hub_pt = min(far_pts, key=lambda pt: math.hypot(pt[0] - mx, pt[1] - my))
                lpos = [hub_pt[0], hub_pt[1], hub_pt[2]]
                try:
                    self.host.cmd('selectleader')
                    self.host.cmd(f'setposition {float(hub_pt[0]):.2f} {float(hub_pt[1]):.2f} {float(hub_pt[2]):.2f}')
                except RuntimeError:
                    pass

        self.anchors = sandbox_mod.discover_anchors(nearby, lpos)
        base_pt = (float(lpos[0]), float(lpos[1]), float(lpos[2]))
        frontier_pt = next(
            (pt for pt in walkable_pts if 3.5 <= math.hypot(pt[0] - base_pt[0], pt[1] - base_pt[1]) <= 9.5),
            None,
        ) or (base_pt[0] + 4.2, base_pt[1] - 2.6, base_pt[2])
        outpost_pt = next(
            (
                pt for pt in reversed(walkable_pts)
                if 3.5 <= math.hypot(pt[0] - base_pt[0], pt[1] - base_pt[1]) <= 9.5
                and math.hypot(pt[0] - frontier_pt[0], pt[1] - frontier_pt[1]) >= 2.5
            ),
            None,
        ) or (base_pt[0] - 4.2, base_pt[1] + 2.6, base_pt[2])
        self.districts = dict(
            hub_plaza=base_pt,
            frontier_camp=frontier_pt,
            outpost_ridge=outpost_pt,
        )

        # Protect dummy host avatar (immortal + Neutral) & neutralize vanilla module guards atomically
        try:
            self._sandbox_op('init_host', 1)
        except RuntimeError:
            pass

        relocated_hostiles = set(self._clear_arrival_hostiles(base_pt, nearby, walkable_pts, min_clearance=18.0))
        if relocated_hostiles:
            nearby = [
                obj for obj in nearby
                if not (isinstance(obj, dict) and int(obj.get('id') or 0) in relocated_hostiles)
            ]

        if self.zone.zone_id == 'liv_m99aa' or (
            not self.zone.is_safe_zone
            and not sandbox_mod.is_ship_zone(self.zone.zone_id)
            and self.zone.kind not in ('flashpoint', 'raid')
        ):
            try:
                self._sandbox_op('open_doors')
            except RuntimeError:
                pass
        if self.zone.zone_id == 'liv_m99aa':
            self._cleanup_liv_m99aa_npcs(nearby)

        stripped, seeded = strip_and_seed_containers(
            self.host, self.leader_id, dump.get('nearby'),
            container_timers=self.container_timers, rng=self.rng,
            chest_respawn_sec=self.config.chest_respawn_sec, now=time.monotonic(),
            boot_origin=lpos,
            loot_table=(K2_CHEST_LOOT_TABLE if (self.zone.game_id == 'k2' or self.config.galaxy_mode == 'k2') else CHEST_LOOT_TABLE),
        )
        self.containers_stripped += stripped
        self.containers_seeded += seeded

        if self.zone.kind in ('flashpoint', 'raid'):
            try:
                self._sandbox_op('open_doors')
            except RuntimeError:
                pass
            self.flashpoint = flashpoint_mod.create_encounter_manager(self)
            self.flashpoint.start()
            self.broadcast_world_clock(self.world_hour, enabled=True)
            if self.transfer_callback is None:
                self.write_status()
            return dict(
                zone=self.zone.zone_id,
                flashpoint=(self.zone.kind == 'flashpoint'),
                raid=(self.zone.kind == 'raid'),
                stage=self.flashpoint.stage,
                containers_stripped=self.containers_stripped,
                containers_seeded=self.containers_seeded,
            )

        has_nearby_stocked = any(
            rec.get('has_loot') and rec.get('pos')
            and math.dist(base_pt[:2], rec['pos'][:2]) <= 18.0
            for rec in self.container_timers.values()
        )
        if not has_nearby_stocked:
            for key, off in (('hub_supply_alpha', (2.4, -1.8)), ('hub_supply_beta', (-2.4, -1.8))):
                self.container_timers.setdefault(key, dict(
                    tag='hub_supply_cache',
                    has_loot=True,
                    next_refill_at=0.0,
                    pos=[base_pt[0] + off[0], base_pt[1] + off[1], base_pt[2]],
                ))

        safe_zone_active = self._zone_is_safe()
        occupied_hub = [base_pt]
        occupied_hub.extend(self._spawn_hub_terminals(base_pt, nearby, safe_zone_active, walkable_pts=walkable_pts))
        if sandbox_mod.is_ship_zone(self.zone.zone_id) and hasattr(self, '_init_ship_deck_hardpoints'):
            self._init_ship_deck_hardpoints(base_pt, walkable_pts, nearby)

        hq_spec, hq_npcs = factions_mod.hq_npcs_for_zone(self.zone.zone_id, galaxy_mode=self.config.galaxy_mode)
        if hq_npcs:
            for npc in hq_npcs:
                info = sandbox_mod.spawn_and_equip_bot(
                    self.host,
                    dict(name=npc.name, tag=npc.tag, class_key=npc.class_key, faction=hq_spec.faction_id),
                )
                spot = self._pick_clear_hub_spot(base_pt, walkable_pts, occupied_hub, min_base=2.6, max_base=11.0, min_sep=2.2)
                nid = int(info['id'])
                try:
                    self._sandbox_op('move', str(nid), f'{float(spot[0]):.2f}', f'{float(spot[1]):.2f}', f'{float(spot[2]):.2f}')
                except RuntimeError:
                    pass
                try:
                    self._sandbox_op('set_faction', nid, 5)
                except RuntimeError:
                    pass
                try:
                    self._sandbox_op('interact_register', nid, f'hqnpc_{npc.tag[:24]}')
                except RuntimeError:
                    pass
                self.hub_legends[npc.tag] = dict(
                    id=info['id'], tag=npc.tag, name=npc.name, role=npc.role,
                    class_key=npc.class_key, faction_id=hq_spec.faction_id, title=npc.title, greeting=npc.greeting,
                    talkRequests=0, pos=list(spot),
                )
        elif (
            self.zone.is_hub
            and self.zone.is_safe_zone
            and not sandbox_mod.is_ship_zone(self.zone.zone_id)
            and self.zone.kind not in ('flashpoint', 'raid')
        ):
            for npc in HUB_NPCS:
                info = sandbox_mod.spawn_and_equip_bot(
                    self.host,
                    dict(name=npc['name'], tag=npc['tag'], class_key='guardian' if npc['role'] != 'bounty' else 'soldier',
                         faction=npc['role']),
                )
                spot = self._pick_clear_hub_spot(base_pt, walkable_pts, occupied_hub, min_base=2.6, max_base=11.0, min_sep=2.2)
                nid = int(info['id'])
                try:
                    self._sandbox_op('move', str(nid), f'{float(spot[0]):.2f}', f'{float(spot[1]):.2f}', f'{float(spot[2]):.2f}')
                except RuntimeError:
                    pass
                try:
                    self._sandbox_op('set_faction', nid, 5)  # Faction::Neutral: clickable hub NPCs do not steal player camps
                except RuntimeError:
                    pass
                try:
                    self._sandbox_op('interact_register', nid, f"hqnpc_{npc['tag'][:24]}")
                except RuntimeError:
                    pass
                self.hub_legends[npc['tag']] = dict(
                    id=info['id'], tag=npc['tag'], name=npc['name'], role=npc['role'], talkRequests=0, pos=list(spot)
                )

        greeter = self._spawn_hub_greeter(base_pt, walkable_pts, occupied_hub)
        if greeter is not None:
            occupied_hub.append(tuple(greeter['pos']))

        if not sandbox_mod.is_ship_zone(self.zone.zone_id) and self.zone.kind not in ('flashpoint', 'raid'):
            if self.zone.is_hub or self.zone.is_safe_zone:
                flavor = dq_mod.PLANET_FLAVOR.get(self.zone.planet, dq_mod.PLANET_FLAVOR['Taris'])
                hunt_z = sandbox_mod.PLANET_HUNTING_ZONE.get(self.zone.planet)
                self.board_offers = dq_mod.generate_board_offers(
                    self.ai_router,
                    self.zone,
                    self.rng,
                    planet_hunting_zone=hunt_z,
                )
                bspot = self._pick_clear_hub_spot(base_pt, walkable_pts, occupied_hub, min_base=2.6, max_base=11.0, min_sep=2.2)
                try:
                    binfo = sandbox_mod.spawn_and_equip_bot(
                        self.host,
                        dict(
                            name=flavor['broker_name'],
                            tag='mmo_quest_broker',
                            class_key='consular',
                            faction='arbiter',
                        ),
                    )
                    bid = int(binfo['id'])
                    try:
                        self._sandbox_op('set_faction', bid, 5)
                    except RuntimeError:
                        pass
                    try:
                        self._sandbox_op('move', str(bid), f'{float(bspot[0]):.2f}', f'{float(bspot[1]):.2f}', f'{float(bspot[2]):.2f}')
                    except RuntimeError:
                        pass
                    try:
                        self._sandbox_op('interact_register', bid, 'quest_broker')
                    except RuntimeError:
                        pass
                    self.quest_broker = dict(
                        id=bid,
                        tag='mmo_quest_broker',
                        name=flavor['broker_name'],
                        title=flavor['broker_title'],
                        role='quest_broker',
                        talkRequests=0,
                        pos=list(bspot),
                    )
                    # Everyone says "the job board", so there is one to see, beside the person who keeps it.
                    jb = self._spawn_placeable_terminal(
                        self.PLC_INFO_TERMINAL, 'mmo_job_board', 'job_board',
                        (float(bspot[0]) + 1.6, float(bspot[1]) + 0.8, float(bspot[2])), 'Job Board',
                        avoid_pts=occupied_hub,
                    )
                    occupied_hub.append(tuple(bspot))
                    if jb:
                        occupied_hub.append(tuple(jb['pos']))
                except RuntimeError:
                    self.quest_broker = None
            else:
                self.board_offers = []
                self.quest_broker = None
            self._vendor_walkable_pts = list(walkable_pts)
            self._vendor_occupied_hub = list(occupied_hub)
            vendors_mod.sync_zone_vendors(
                self,
                base_pt=base_pt,
                walkable_pts=self._vendor_walkable_pts,
                occupied_hub=self._vendor_occupied_hub,
                nearby=nearby,
            )
            craft_mod.sync_zone_crafting_objects(
                self,
                base_pt=base_pt,
                walkable_pts=self._vendor_walkable_pts,
                avoid_pts=self._vendor_occupied_hub,
            )
            conquest_mod.sync_zone_conquest_beacon(
                self,
                base_pt=base_pt,
                walkable_pts=self._vendor_walkable_pts,
                avoid_pts=self._vendor_occupied_hub,
            )
            conquest_mod.sync_zone_conquest_garrison(self)

        roster = sandbox_mod.generate_galaxy_roster(
            self.config.bot_count, self.zone.zone_id, local_count=self.config.bot_count, seed=19,
            root=self.root, galaxy_mode=self.config.galaxy_mode,
        )
        for idx, entry in enumerate(roster):
            binfo = sandbox_mod.spawn_and_equip_bot(self.host, entry)
            spot = self._pick_clear_hub_spot(base_pt, walkable_pts, occupied_hub, min_base=3.0, max_base=14.0, min_sep=2.2)
            bid = int(binfo['id'])
            try:
                self._sandbox_op('move', str(bid), f'{float(spot[0]):.2f}', f'{float(spot[1]):.2f}', f'{float(spot[2]):.2f}')
            except RuntimeError:
                pass
            try:
                self._sandbox_op('set_faction', bid, 5)
            except RuntimeError:
                pass
            self.roaming_bots[binfo['tag']] = dict(
                id=binfo['id'], tag=binfo['tag'], name=entry['name'], role='traveller',
                class_key=entry['class_key'], talkRequests=0, pos=list(spot),
                next_move_at=time.monotonic() + idx * 1.5,
            )

        # Pick outer area coordinates outside KotOR aggro radius (`28m..56m` from hub, inside kCoopMaxCommandRange=60m,
        # and clear of module triggers so moving from hub plaza never trips vanilla Screen::Conversation triggers)
        trigger_pts = [
            (float(o['pos'][0]), float(o['pos'][1]))
            for o in nearby
            if isinstance(o, dict) and o.get('type') == 'trigger'
            and isinstance(o.get('pos'), (list, tuple)) and len(o['pos']) >= 2
        ]
        min_x = 122.0 if self.zone.zone_id == 'danm14aa' else -1e9
        outer_candidates = sorted(
            (
                pt for pt in walkable_pts
                if 28.0 <= math.hypot(pt[0] - base_pt[0], pt[1] - base_pt[1]) <= 56.0
                and all(math.hypot(pt[0] - dp[0], pt[1] - dp[1]) >= 22.0 for dp in self.districts.values())
                and _segment_clear_of_triggers(base_pt, pt, trigger_pts, min_dist=13.5)
                and pt[0] >= min_x
            ),
            key=lambda pt: math.hypot(pt[0] - base_pt[0], pt[1] - base_pt[1]),
        )
        outer_anchors = []
        for pt in outer_candidates:
            if all(math.hypot(pt[0] - op[0], pt[1] - op[1]) >= 8.0 for op in outer_anchors):
                outer_anchors.append(pt)
        if not outer_anchors and walkable_pts:
            # Winding corridor modules (e.g. tar_m03aa) can fail straight-line trigger chords
            # while holding real walkable points along the hallway; prefer them over off-mesh rays.
            for clear_r, max_d, dist_sep in ((4.0, 56.0, 16.0), (0.0, 65.0, 0.0)):
                corr_candidates = sorted(
                    (
                        pt for pt in walkable_pts
                        if 19.0 <= math.hypot(pt[0] - base_pt[0], pt[1] - base_pt[1]) <= max_d
                        and pt[0] >= min_x
                        and (dist_sep <= 0.0 or all(math.hypot(pt[0] - dp[0], pt[1] - dp[1]) >= dist_sep for dp in self.districts.values()))
                        and (clear_r <= 0.0 or all(math.hypot(pt[0] - tp[0], pt[1] - tp[1]) >= clear_r for tp in trigger_pts))
                    ),
                    key=lambda pt: math.hypot(pt[0] - base_pt[0], pt[1] - base_pt[1]),
                )
                for pt in corr_candidates:
                    if all(math.hypot(pt[0] - op[0], pt[1] - op[1]) >= 6.0 for op in outer_anchors):
                        outer_anchors.append(pt)
                if outer_anchors:
                    break
        if not outer_anchors and trigger_pts:
            outer_anchors = [
                (
                    base_pt[0] + 34.0 * math.cos(math.radians(ang)),
                    base_pt[1] + 34.0 * math.sin(math.radians(ang)),
                    base_pt[2],
                )
                for ang in (0, -35, 35, -70, 70, -110, 110, 180)
                if _segment_clear_of_triggers(
                    base_pt,
                    (base_pt[0] + 34.0 * math.cos(math.radians(ang)), base_pt[1] + 34.0 * math.sin(math.radians(ang))),
                    trigger_pts,
                    min_dist=13.5,
                )
            ]
        if not outer_anchors:
            min_hq_dist = 10.0 if self.zone.kind in ('hq', 'sanctuary', 'cantina') else 24.0
            outer_anchors = sorted(
                (pt for pt in walkable_pts if math.hypot(pt[0] - base_pt[0], pt[1] - base_pt[1]) >= min_hq_dist),
                key=lambda pt: math.hypot(pt[0] - base_pt[0], pt[1] - base_pt[1]),
                reverse=True,
            )[:6]
        if not outer_anchors:
            outer_anchors = [
                pt for pt in self.anchors
                if math.hypot(pt[0] - base_pt[0], pt[1] - base_pt[1]) >= 22.0
            ] or [
                (base_pt[0] + 32.0, base_pt[1] + 8.0, base_pt[2]),
                (base_pt[0] - 28.0, base_pt[1] + 20.0, base_pt[2]),
            ]
        self.outer_anchors = list(outer_anchors)
        suppress_wild_spawns = bool(safe_zone_active or self.zone.kind in ('hq', 'sanctuary', 'cantina', 'ship'))
        blueprints = CAMP_BLUEPRINTS_BY_ZONE.get(self.zone.zone_id, DEFAULT_CAMPS)
        now_boot = time.monotonic()
        if not suppress_wild_spawns:
            for c_idx, bp in enumerate(blueprints):
                anchor = outer_anchors[c_idx % len(outer_anchors)]
                slots = [
                    dict(
                        slot_idx=m_idx,
                        pos=(anchor[0] + m_idx * 1.8, anchor[1] - m_idx * 1.4, anchor[2]),
                        mob_id=None,
                        tpl=None,
                        maxhp=0,
                        xp=bp['xp'],
                        credits=bp['credits'],
                        respawn_at=0.0,
                        defer_count=0,
                    )
                    for m_idx in range(2)
                ]
                self.camps.append(dict(
                    name=bp['name'],
                    xp=bp['xp'],
                    credits=bp['credits'],
                    templates=bp['templates'],
                    anchor=(anchor[0], anchor[1], anchor[2]),
                    mobs={},
                    slots=slots,
                    respawn_at=0.0,
                ))
            self._respawn_due_camps(now_boot)

            if outer_anchors:
                patrol_count = min(2, max(1, len(outer_anchors) // 2))
                for p_idx in range(patrol_count):
                    bp = blueprints[p_idx % len(blueprints)]
                    wps = outer_anchors[p_idx:] + outer_anchors[:p_idx]
                    self.patrols.append(dict(
                        name=f"{bp['name']} Patrol",
                        xp=bp['xp'] + 40,
                        credits=bp['credits'] + 25,
                        templates=bp['templates'],
                        waypoints=wps,
                        wp_idx=0,
                        mob_id=None,
                        tpl=None,
                        maxhp=0,
                        respawn_at=0.0,
                        next_move_at=now_boot + 4.0 + p_idx * 2.0,
                        defer_count=0,
                    ))
                self._respawn_due_patrols(now_boot)

        if suppress_wild_spawns:
            self.boss = None
            self.arena_challenge = None
        else:
            bname, btpl, badd, bxp, bcred = BOSS_BY_ZONE.get(self.zone.zone_id, DEFAULT_BOSS)
            camp0_anchor = self.camps[0]['anchor'] if self.camps else base_pt
            boss_anchor = next(
                (
                    pt for pt in sorted(
                        walkable_pts,
                        key=lambda pt: math.hypot(pt[0] - base_pt[0], pt[1] - base_pt[1]),
                        reverse=True,
                    )
                    if 50.0 <= math.hypot(pt[0] - base_pt[0], pt[1] - base_pt[1]) <= 95.0
                    and math.hypot(pt[0] - camp0_anchor[0], pt[1] - camp0_anchor[1]) >= 22.0
                    and all(math.hypot(pt[0] - dp[0], pt[1] - dp[1]) >= 45.0 for dp in self.districts.values())
                    and all(math.hypot(pt[0] - tp[0], pt[1] - tp[1]) >= 16.0 for tp in trigger_pts)
                    and pt[0] >= min_x
                ),
                None,
            ) or (
                outer_anchors[-1] if len(outer_anchors) > 1
                else (base_pt[0] - 56.0, base_pt[1] + 32.0, base_pt[2])
            )
            boss_anchor = self._safe_point(boss_anchor, clearance=0.95)
            self.boss = dict(
                name=bname, tpl=btpl, add_tpl=badd, xp=bxp, credits=bcred,
                anchor=boss_anchor, id=None, phase=4, total_phases=4,
                maxhp=2400, base_maxhp=2400, scaled_players=1, dead_until=0.0,
                ward_active=False, ward_triggered=False, ward_hp_floor=0, ward_guards=set(),
                ward_vulnerable_until=0.0,
            )
            self._spawn_world_boss()
            ac_spec = ARENA_CHALLENGER_BY_ZONE.get(self.zone.zone_id)
            if ac_spec is None:
                self.arena_challenge = None
            else:
                aname, atpl, aadd, axp, acred = ac_spec
                arena_anchor = next(
                    (
                        pt for pt in outer_anchors
                        if math.hypot(pt[0] - boss_anchor[0], pt[1] - boss_anchor[1]) >= 14.0
                        and math.hypot(pt[0] - camp0_anchor[0], pt[1] - camp0_anchor[1]) >= 10.0
                    ),
                    outer_anchors[-1] if outer_anchors else (base_pt[0] + 24.0, base_pt[1] + 24.0, base_pt[2]),
                )
                arena_anchor = self._safe_point(arena_anchor, clearance=0.95)
                circle = self._spawn_placeable_terminal(
                    self.PLC_COMP_PANEL,
                    'mmo_arena_challenge',
                    'arena_challenge',
                    arena_anchor,
                    'Mandalorian Battle Circle',
                    avoid_pts=[boss_anchor] + occupied_hub,
                )
                circle_pos = tuple(circle['pos']) if isinstance(circle, dict) and circle.get('pos') else arena_anchor
                self.arena_challenge = dict(
                    zone_id=self.zone.zone_id,
                    name=aname,
                    tpl=atpl,
                    add_tpl=aadd,
                    xp=axp,
                    credits=acred,
                    anchor=circle_pos,
                    id=None,
                    add_ids=[],
                    active=False,
                    cooldown_until=0.0,
                    kills=0,
                    terminal_id=(circle or {}).get('id'),
                )
        for _sim_attr in ('society_sim', 'hub_memory_sim'):
            prev_sim = getattr(self, _sim_attr, None)
            if prev_sim is not None:
                try:
                    prev_sim.close()
                except Exception:
                    pass
                setattr(self, _sim_attr, None)
        if getattr(self, '_owns_caravan_sim', False):
            prev_car = getattr(self, 'caravan_sim', None)
            if prev_car is not None:
                try:
                    prev_car.close()
                except Exception:
                    pass
                self.caravan_sim = None
            self._owns_caravan_sim = False
        if (
            not suppress_wild_spawns
            and getattr(self.config, 'society_sim_enabled', False)
            and self.zone.zone_id in sim_mod.PILOT_WILDERNESS_ZONES
        ):
            try:
                self.society_sim = sim_mod.WildernessEcologyAdapter(self)
            except Exception as err:
                if hasattr(self, '_log_admin'):
                    self._log_admin(f'[SOCIETY-SIM] Disabled on {self.zone.zone_id}: {err}')
                self.society_sim = None
        if (
            getattr(self.config, 'society_sim_enabled', False)
            and self.zone.zone_id in sim_mod.HUB_PILOT_ZONES
        ):
            try:
                self.hub_memory_sim = sim_mod.HubMemoryAdapter(self)
            except Exception as err:
                if hasattr(self, '_log_admin'):
                    self._log_admin(f'[SOCIETY-SIM] Hub memory disabled on {self.zone.zone_id}: {err}')
                self.hub_memory_sim = None
        if (
            getattr(self, 'caravan_sim', None) is None
            and getattr(self, 'transfer_callback', None) is None
            and getattr(self.config, 'society_sim_enabled', False)
            and sim_mod.hub_zone_for_zone(self.zone.zone_id)
        ):
            try:
                self.caravan_sim = sim_mod.CaravanLogisticsAdapter(
                    self.root,
                    self.server_dir,
                    config=self.config,
                )
                self._owns_caravan_sim = True
            except Exception as err:
                if hasattr(self, '_log_admin'):
                    self._log_admin(f'[SOCIETY-SIM] Caravans disabled on {self.zone.zone_id}: {err}')
                self.caravan_sim = None
                self._owns_caravan_sim = False
        self.broadcast_world_clock(self.world_hour, enabled=True)
        if self.transfer_callback is None:
            self.write_status()
        return dict(
            zone=self.zone.zone_id,
            containers_stripped=self.containers_stripped,
            containers_seeded=self.containers_seeded,
            camps=len(self.camps),
            terminals=len(self.terminals),
            boss=self.boss['name'] if self.boss else None,
            boss_id=self.boss['id'] if self.boss else None,
        )
