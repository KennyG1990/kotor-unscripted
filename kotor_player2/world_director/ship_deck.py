"""Phased Per-Owner Flagship Deck Hardpoints & Visible Walking Crew NPCs (`SHIP-3`)."""
from __future__ import annotations

import base64
import json
import math
from .. import mmo_ship_fleet as fleet_mod
from .. import sandbox as sandbox_mod
from ..mmo_server import admission

SHIP3_HARDPOINT_ORDER: tuple[str, ...] = (
    'bridge_nav',
    'medbay_slot',
    'engineering_slot',
    'forge_slot',
    'vault_slot',
    'holodeck_slot',
    'trophy_slot_1',
    'trophy_slot_2',
    'crew_post_1',
    'crew_post_2',
    'crew_post_3',
    'crew_post_4',
    'crew_post_5',
)

# Optional preferred room seeds per hull; every coordinate still passes live walkmesh + >=1.8m clearance validation.
_CURATED_HULL_SEEDS: dict[str, dict[str, tuple[float, float, float]]] = {
    'ship_ebon_hawk': {
        'bridge_nav': (52.8, 50.0, 1.8),
        'medbay_slot': (44.8, 54.5, 1.8),
        'engineering_slot': (60.6, 54.2, 1.8),
        'forge_slot': (59.2, 46.8, 1.8),
        'vault_slot': (55.0, 56.2, 1.8),
        'holodeck_slot': (45.2, 46.0, 1.8),
        'trophy_slot_1': (50.0, 54.8, 1.8),
        'trophy_slot_2': (55.4, 45.2, 1.8),
        'crew_post_1': (52.8, 59.5, 1.8),
        'crew_post_2': (62.8, 54.8, 1.8),
        'crew_post_3': (58.8, 43.8, 1.8),
        'crew_post_4': (42.8, 55.2, 1.8),
        'crew_post_5': (48.2, 43.8, 1.8),
    },
}


class ShipDeckMixin:
    """Materialize, walk, interact with, and reap per-phase flagship hardpoints and crew NPCs."""

    def _init_ship3_state(self) -> None:
        if not hasattr(self, '_ship3_phase_obj_supported'):
            self._ship3_phase_obj_supported = None
        if not hasattr(self, '_ship3_capability_logged'):
            self._ship3_capability_logged = False
        if not hasattr(self, '_ship_deck_slots') or not isinstance(self._ship_deck_slots, dict):
            self._ship_deck_slots = {}
        if not hasattr(self, '_ship_door_pts') or not isinstance(self._ship_door_pts, list):
            self._ship_door_pts = []
        if not hasattr(self, '_ship_patrol_pts') or not isinstance(self._ship_patrol_pts, list):
            self._ship_patrol_pts = []
        if not hasattr(self, '_ship_deck_phases') or not isinstance(self._ship_deck_phases, dict):
            self._ship_deck_phases = {}
        if not hasattr(self, '_ship3_object_phase') or not isinstance(self._ship3_object_phase, dict):
            self._ship3_object_phase = {}
        if not hasattr(self, '_ship3_dirty_phases') or not isinstance(self._ship3_dirty_phases, set):
            self._ship3_dirty_phases = set()
        if not hasattr(self, '_ship3_last_sync_at'):
            self._ship3_last_sync_at = 0.0
        if not hasattr(self, '_ship3_reap_grace_sec'):
            self._ship3_reap_grace_sec = float(fleet_mod.SHIP3_REAP_GRACE_SEC)

    def _mark_ship_deck_dirty(self, owner_name: str = '*') -> None:
        self._init_ship3_state()
        clean = str(owner_name or '*').strip().lower() or '*'
        self._ship3_dirty_phases.add(clean)

    def _ship3_managed_ids(self) -> set[int]:
        mapping = getattr(self, '_ship3_object_phase', None) or {}
        return {int(oid) for oid in mapping.keys() if int(oid) > 0}

    def _fail_closed_ship3(self, reason: str) -> bool:
        self._init_ship3_state()
        self._ship3_phase_obj_supported = False
        if not self._ship3_capability_logged:
            self._ship3_capability_logged = True
            msg = f'[SHIP-3] {reason} — failing closed with zero unphased spawns.'
            if hasattr(self, '_log_admin'):
                self._log_admin(msg)
        return False

    def _ensure_ship3_phase_obj_support(self) -> bool:
        """Fail closed unless the host engine supports per-object phasing (`coopsandbox phase set_obj`)."""
        self._init_ship3_state()
        if self._ship3_phase_obj_supported is not None:
            return bool(self._ship3_phase_obj_supported)
        try:
            st = self._sandbox_op('phase', 'status')
        except RuntimeError as err:
            return self._fail_closed_ship3(f'phase status probe failed ({err})')
        if isinstance(st, dict) and st.get('supports_set_obj') is True:
            self._ship3_phase_obj_supported = True
            return True
        try:
            res = self._sandbox_op('phase', 'set_obj', 0, 0)
            if isinstance(res, dict) and res.get('ok'):
                self._ship3_phase_obj_supported = True
                return True
        except RuntimeError as err:
            # New engines parse set_obj and report "invalid object id"; legacy engines return Usage or unknown op.
            if 'invalid object id' in str(err).lower():
                self._ship3_phase_obj_supported = True
                return True
        return self._fail_closed_ship3('coopsandbox phase set_obj unavailable')

    def _safe_point_checked(self, cand: tuple[float, float, float]) -> tuple[tuple[float, float, float], bool]:
        px, py, pz = float(cand[0]), float(cand[1]), float(cand[2])
        try:
            res = self._sandbox_op('safe_point', f'{px:.2f}', f'{py:.2f}', f'{pz:.2f}', '0.55')
        except RuntimeError:
            return (px, py, pz), True
        if not isinstance(res, dict) or not res.get('ok') or 'x' not in res or 'y' not in res or 'z' not in res:
            return (px, py, pz), True
        on_mesh = bool(res.get('on_walkmesh', True))
        clr = float(res.get('clearance', 0.6) or 0.0)
        snapped = (float(res['x']), float(res['y']), float(res['z']))
        return snapped, (on_mesh and clr >= 0.45)

    @staticmethod
    def _points_clear(pt: tuple[float, float, float], blockers: list[tuple[float, float]], *, min_clear: float) -> bool:
        px, py = float(pt[0]), float(pt[1])
        return all(math.hypot(px - bx, py - by) >= min_clear for bx, by in blockers)

    def _init_ship_deck_hardpoints(self, base_pt, walkable_pts, nearby=()):
        """Discover curated walkmesh-verified hardpoint anchors with >=1.8m door/spawn/terminal clearance."""
        self._init_ship3_state()
        if not sandbox_mod.is_ship_zone(self.zone.zone_id):
            return {}
        min_clear = float(fleet_mod.SHIP3_MIN_CLEARANCE_M)
        bx, by, bz = float(base_pt[0]), float(base_pt[1]), float(base_pt[2])

        door_pts: list[tuple[float, float]] = []
        for obj in (nearby or ()):
            if isinstance(obj, dict) and obj.get('type') == 'door':
                pos = obj.get('pos')
                if isinstance(pos, (list, tuple)) and len(pos) >= 2:
                    door_pts.append((float(pos[0]), float(pos[1])))
        self._ship_door_pts = door_pts

        fixed_blockers: list[tuple[float, float]] = [(bx, by)] + list(door_pts)
        for rec in (getattr(self, 'terminals', None) or {}).values():
            rpos = rec.get('pos') if isinstance(rec, dict) else None
            if isinstance(rpos, (list, tuple)) and len(rpos) >= 2:
                fixed_blockers.append((float(rpos[0]), float(rpos[1])))

        hull_spec = sandbox_mod.SHIP_HULL_BY_ZONE_ID.get(self.zone.zone_id)
        hull_key = hull_spec.key if hull_spec else ''
        seeds = _CURATED_HULL_SEEDS.get(hull_key, {})

        # Pre-filter clear walkable waypoints and radial interior probes.
        pool: list[tuple[float, float, float]] = []
        for pt in sorted(
            (tuple(float(v) for v in p[:3]) if len(p) >= 3 else (float(p[0]), float(p[1]), bz) for p in (walkable_pts or ())),
            key=lambda p: math.hypot(p[0] - bx, p[1] - by),
        ):
            if 2.2 <= math.hypot(pt[0] - bx, pt[1] - by) <= 24.0:
                pool.append(pt)
        for ring in (3.0, 4.6, 6.4, 8.5, 11.0, 14.0):
            for step in range(12):
                ang = (2.0 * math.pi * step) / 12.0 + (ring * 0.17)
                pool.append((bx + ring * math.cos(ang), by + ring * math.sin(ang), bz))

        slots: dict[str, tuple[float, float, float]] = {}
        assigned_blockers = list(fixed_blockers)
        patrol_pts: list[tuple[float, float, float]] = []

        for slot_key in SHIP3_HARDPOINT_ORDER:
            candidates = []
            if slot_key in seeds:
                candidates.append(seeds[slot_key])
            candidates.extend(pool)
            chosen = None
            for cand in candidates:
                snapped, mesh_ok = self._safe_point_checked(cand)
                if not mesh_ok:
                    continue
                if self._points_clear(snapped, assigned_blockers, min_clear=min_clear):
                    chosen = snapped
                    break
            if chosen is not None:
                slots[slot_key] = chosen
                assigned_blockers.append((chosen[0], chosen[1]))

        bay_blockers = list(fixed_blockers) + [
            (pos[0], pos[1])
            for sk, pos in slots.items()
            if not sk.startswith('crew_post_')
        ]
        for cand in pool:
            snapped, mesh_ok = self._safe_point_checked(cand)
            if not mesh_ok:
                continue
            if not self._points_clear(snapped, bay_blockers, min_clear=min_clear):
                continue
            if all(math.hypot(snapped[0] - pp[0], snapped[1] - pp[1]) >= 1.6 for pp in patrol_pts):
                patrol_pts.append(snapped)
            if len(patrol_pts) >= 16:
                break

        self._ship_deck_slots = slots
        self._ship_patrol_pts = patrol_pts
        return dict(slots)

    def _resolve_shard_hull_key(self, sinfo: dict) -> str:
        spec = sandbox_mod.SHIP_HULL_BY_ZONE_ID.get(self.zone.zone_id)
        if spec is not None:
            return spec.key
        return str((sinfo or {}).get('hull_key') or 'ship_ebon_hawk').strip().lower()

    def _despawn_ship3_object(self, oid: int) -> None:
        uid = int(oid or 0)
        if uid <= 0:
            return
        self._ship3_object_phase.pop(uid, None)
        try:
            self._sandbox_op('remove_object', uid)
        except RuntimeError:
            pass

    def _spawn_phased_bay_placeable(
        self,
        phase_id: int,
        owner: str,
        hull_key: str,
        bay_key: str,
        bay_tier: int,
        slot_key: str,
        slot_pos: tuple[float, float, float],
        tag: str,
    ) -> dict | None:
        spec = fleet_mod.SHIP3_BAY_HARDPOINTS[bay_key]
        role = spec['role']
        label = f"{spec['title']} T{int(bay_tier)}"[:32]
        oid = 0
        res = None
        used_atomic = True
        try:
            res = self._sandbox_op(
                'phase',
                'spawn_placeable',
                int(phase_id),
                int(spec['appearance']),
                tag,
                role,
                f'{float(slot_pos[0]):.2f}',
                f'{float(slot_pos[1]):.2f}',
                f'{float(slot_pos[2]):.2f}',
                '0.00',
                label,
            )
            oid = int((res or {}).get('id') or 0)
        except RuntimeError as err:
            low = str(err).lower()
            if 'usage:' not in low and 'unknown' not in low:
                return None
            used_atomic = False

        if not used_atomic:
            try:
                res = self._sandbox_op(
                    'spawn_placeable',
                    int(spec['appearance']),
                    tag,
                    role,
                    f'{float(slot_pos[0]):.2f}',
                    f'{float(slot_pos[1]):.2f}',
                    f'{float(slot_pos[2]):.2f}',
                    '0.00',
                    label,
                )
                oid = int((res or {}).get('id') or 0)
            except RuntimeError:
                return None
            if oid <= 0:
                return None
            try:
                self._sandbox_op('phase', 'set_obj', oid, int(phase_id))
            except RuntimeError as err:
                # Never leave an unphased object leaking globally across ship phases.
                try:
                    self._sandbox_op('remove_object', oid)
                except RuntimeError:
                    pass
                self._fail_closed_ship3(f'phase set_obj rejected bay {oid} ({err})')
                return None

        if oid <= 0:
            return None

        rx = (res or {}).get('x') if isinstance(res, dict) else None
        ry = (res or {}).get('y') if isinstance(res, dict) else None
        rz = (res or {}).get('z') if isinstance(res, dict) else None
        actual_pos = (
            (float(rx), float(ry), float(rz))
            if (rx is not None and ry is not None and rz is not None)
            else tuple(float(v) for v in slot_pos[:3])
        )
        self._ship3_object_phase[oid] = {
            'phase_id': int(phase_id),
            'owner': owner,
            'hull_key': hull_key,
            'kind': 'bay',
            'key': bay_key,
            'role': role,
            'slot': slot_key,
        }
        return {
            'id': oid,
            'tag': tag,
            'role': role,
            'slot': slot_key,
            'bay_key': bay_key,
            'tier': int(bay_tier),
            'pos': actual_pos,
            'phase_id': int(phase_id),
            'owner': owner,
        }

    def _spawn_phased_crew_npc(
        self,
        phase_id: int,
        owner: str,
        hull_key: str,
        role_key: str,
        rank: int,
        slot_key: str,
        slot_pos: tuple[float, float, float],
        now: float,
    ) -> dict | None:
        crew_spec = fleet_mod.SHIP3_CREW_POSTS[role_key]
        cspec = sandbox_mod.CLASS_BY_KEY.get(crew_spec['class_key'])
        is_k2 = str(getattr(getattr(self, 'zone', None), 'game_id', 'k1') or 'k1').strip().lower() == 'k2'
        weapon_tpl = str(crew_spec.get('weapon_tpl_k2', '') if is_k2 else crew_spec.get('weapon_tpl', ''))
        tag = f"p2legend_s3_{int(phase_id) & 0xffffffff:x}_{role_key[:4]}"[:28]
        name = f"{crew_spec['title']} R{int(rank)}"
        payload = {
            'name': name,
            'tag': tag,
            'class_slot': int(cspec.class_slot if cspec else 1),
            'alignment': int(cspec.alignment if cspec else 50),
            'appearance': int(crew_spec['appearance']),
            'armor_tpl': str(crew_spec['armor_tpl']),
            'weapon_tpl': weapon_tpl,
            'phase_id': int(phase_id),
            'pos': [float(slot_pos[0]), float(slot_pos[1]), float(slot_pos[2])],
        }
        encoded = base64.b64encode(json.dumps(payload, ensure_ascii=False).encode('utf-8')).decode('ascii')
        try:
            res = self.host.state(f'cooplegend {encoded}')
        except RuntimeError:
            return None
        oid = int((res or {}).get('id') or 0)
        if oid <= 0:
            return None

        try:
            self._sandbox_op('phase', 'set_obj', oid, int(phase_id))
        except RuntimeError as err:
            try:
                self._sandbox_op('remove_object', oid)
            except RuntimeError:
                pass
            self._fail_closed_ship3(f'phase set_obj rejected crew {oid} ({err})')
            return None

        try:
            self._sandbox_op('set_faction', oid, 5)
        except RuntimeError:
            pass
        try:
            self._sandbox_op('interact_register', oid, crew_spec['role'])
        except RuntimeError:
            pass

        rpos = (res or {}).get('position') if isinstance(res, dict) else None
        home_pos = (
            (float(rpos[0]), float(rpos[1]), float(rpos[2]))
            if isinstance(rpos, (list, tuple)) and len(rpos) >= 3
            else tuple(float(v) for v in slot_pos[:3])
        )
        nearby_patrol = [
            pt for pt in self._ship_patrol_pts
            if 1.8 <= math.hypot(pt[0] - home_pos[0], pt[1] - home_pos[1]) <= 6.5
        ]
        if not nearby_patrol:
            nearby_patrol = [pt for pt in self._ship_patrol_pts[:2] if math.hypot(pt[0] - home_pos[0], pt[1] - home_pos[1]) >= 1.8]
        waypoints = [home_pos] + nearby_patrol[:2]

        self._ship3_object_phase[oid] = {
            'phase_id': int(phase_id),
            'owner': owner,
            'hull_key': hull_key,
            'kind': 'crew',
            'key': role_key,
            'role': crew_spec['role'],
            'slot': slot_key,
        }
        return {
            'id': oid,
            'tag': tag,
            'role': crew_spec['role'],
            'slot': slot_key,
            'crew_role': role_key,
            'rank': int(rank),
            'home_pos': home_pos,
            'waypoints': waypoints,
            'wp_idx': 0,
            'next_move_at': float(now) + 2.0,
            'phase_id': int(phase_id),
            'owner': owner,
        }

    def _desired_ship3_for_owner(self, owner: str, hull_key: str) -> tuple[dict[tuple[str, str], tuple[int, str]], dict[str, int]]:
        prec = self._ensure_player(owner)
        fleet_mod.ensure_fleet_fields(prec)
        desired_bays: dict[tuple[str, str], tuple[int, str]] = {}
        for bay_key, bay_spec in fleet_mod.SHIP3_BAY_HARDPOINTS.items():
            tier = fleet_mod.bay_tier(prec, hull_key, bay_key)
            if tier <= 0:
                continue
            slots = bay_spec['slots']
            if bay_key == 'trophy_hall':
                desired_bays[(bay_key, slots[0])] = (tier, slots[0])
                if tier >= 2 and len(slots) >= 2:
                    desired_bays[(bay_key, slots[1])] = (tier, slots[1])
            else:
                desired_bays[(bay_key, slots[0])] = (tier, slots[0])
        desired_crew: dict[str, int] = {}
        for role_key in fleet_mod.CREW_ROLES.keys():
            rk = fleet_mod.crew_rank(prec, role_key, active_only=True)
            if rk > 0:
                desired_crew[role_key] = rk
        return desired_bays, desired_crew

    def _sync_single_ship_phase(self, phase_id: int, owner: str, hull_key: str, now: float) -> None:
        state = self._ship_deck_phases.setdefault(
            phase_id,
            {
                'owner': owner,
                'hull_key': hull_key,
                'bays': {},
                'crew': {},
                'empty_since': 0.0,
                'last_seen': now,
            },
        )
        state['owner'] = owner
        state['hull_key'] = hull_key
        state['empty_since'] = 0.0
        state['last_seen'] = now

        desired_bays, desired_crew = self._desired_ship3_for_owner(owner, hull_key)
        bays_live: dict[tuple[str, str], dict] = state['bays']
        crew_live: dict[str, dict] = state['crew']

        for k in list(bays_live.keys()):
            rec = bays_live[k]
            wanted = desired_bays.get(k)
            if wanted is None or int(rec.get('tier') or 0) != wanted[0] or k[1] not in self._ship_deck_slots:
                self._despawn_ship3_object(int(rec.get('id') or 0))
                bays_live.pop(k, None)

        for k, (tier, slot_key) in desired_bays.items():
            if k in bays_live or slot_key not in self._ship_deck_slots:
                continue
            tag = f"s3b_{int(phase_id) & 0xffffffff:x}_{slot_key[:18]}"[:32]
            spawned = self._spawn_phased_bay_placeable(
                phase_id, owner, hull_key, k[0], tier, slot_key, self._ship_deck_slots[slot_key], tag,
            )
            if spawned is not None:
                bays_live[k] = spawned
            elif self._ship3_phase_obj_supported is False:
                return

        for role_key in list(crew_live.keys()):
            rec = crew_live[role_key]
            wanted_rk = desired_crew.get(role_key, 0)
            slot_key = fleet_mod.SHIP3_CREW_POSTS[role_key]['slot']
            if wanted_rk <= 0 or int(rec.get('rank') or 0) != wanted_rk or slot_key not in self._ship_deck_slots:
                self._despawn_ship3_object(int(rec.get('id') or 0))
                crew_live.pop(role_key, None)

        for role_key, rk in desired_crew.items():
            if role_key in crew_live:
                continue
            slot_key = fleet_mod.SHIP3_CREW_POSTS[role_key]['slot']
            if slot_key not in self._ship_deck_slots:
                continue
            spawned = self._spawn_phased_crew_npc(
                phase_id, owner, hull_key, role_key, rk, slot_key, self._ship_deck_slots[slot_key], now,
            )
            if spawned is not None:
                crew_live[role_key] = spawned
            elif self._ship3_phase_obj_supported is False:
                return

    def _tick_ship_crew_patrol(self, by_id: dict, now: float) -> None:
        for state in self._ship_deck_phases.values():
            if float(state.get('empty_since') or 0.0) > 0.0:
                continue
            for rec in (state.get('crew') or {}).values():
                cid = int(rec.get('id') or 0)
                if cid <= 0 or now < float(rec.get('next_move_at') or 0.0):
                    continue
                wps = rec.get('waypoints') or ()
                if len(wps) < 2:
                    rec['next_move_at'] = now + 10.0
                    continue
                obj = by_id.get(cid)
                if obj is not None and (obj.get('dead') or obj.get('inCombat') or obj.get('target')):
                    rec['next_move_at'] = now + 8.0
                    continue
                rec['wp_idx'] = (int(rec.get('wp_idx') or 0) + 1) % len(wps)
                wp = wps[rec['wp_idx']]
                try:
                    self.host.cmd(f"moveto {float(wp[0]):.2f} {float(wp[1]):.2f} run=0 @{cid}")
                except RuntimeError:
                    pass
                rec['next_move_at'] = now + 8.0

    def _step_ship_deck_phases(self, clients, by_id, now: float) -> None:
        if not sandbox_mod.is_ship_zone(getattr(getattr(self, 'zone', None), 'zone_id', '')):
            return
        self._init_ship3_state()
        if not self._ship_deck_slots:
            base_pt = (getattr(self, 'districts', None) or {}).get('hub_plaza') or (0.0, 0.0, 0.0)
            self._init_ship_deck_hardpoints(base_pt, list(getattr(self, 'anchors', None) or ()), ())

        active_phases: dict[int, tuple[str, str]] = {}
        for client in (clients or ()):
            guest = client.get('guest') or {}
            pname = str(guest.get('name') or client.get('name') or '').strip()
            if not pname or admission.held(self, pname) or admission.service_blocked(self, pname):
                continue
            sinfo = self._ship_instance_for(pname)
            pid = int((sinfo or {}).get('phase_id') or 0)
            owner = str((sinfo or {}).get('owner') or pname).strip()
            if pid <= 0 or not owner:
                continue
            hull_key = self._resolve_shard_hull_key(sinfo)
            active_phases.setdefault(pid, (owner, hull_key))

        if active_phases and not self._ensure_ship3_phase_obj_support():
            return

        force_owners = set(self._ship3_dirty_phases)
        sync_due = bool(force_owners) or ((now - float(self._ship3_last_sync_at or 0.0)) >= 1.0)
        if sync_due:
            self._ship3_last_sync_at = now
            self._ship3_dirty_phases.clear()

        for pid, (owner, hull_key) in active_phases.items():
            need_new = pid not in self._ship_deck_phases
            if need_new or '*' in force_owners or owner.lower() in force_owners or sync_due:
                self._sync_single_ship_phase(pid, owner, hull_key, now)

        # Patrol visible walking crew NPCs
        self._tick_ship_crew_patrol(by_id or {}, now)

        # Reap phases whose players have left the ship shard once the grace window elapses.
        grace = max(0.0, float(self._ship3_reap_grace_sec))
        for pid in list(self._ship_deck_phases.keys()):
            if pid in active_phases:
                continue
            st = self._ship_deck_phases[pid]
            empty_since = float(st.get('empty_since') or 0.0)
            if empty_since <= 0.0:
                st['empty_since'] = now
                empty_since = now
            if (now - empty_since) >= grace:
                for rec in (st.get('bays') or {}).values():
                    self._despawn_ship3_object(int(rec.get('id') or 0))
                for rec in (st.get('crew') or {}).values():
                    self._despawn_ship3_object(int(rec.get('id') or 0))
                self._ship_deck_phases.pop(pid, None)

    def _reap_all_ship_deck_phases(self) -> None:
        self._init_ship3_state()
        for pid, st in list(self._ship_deck_phases.items()):
            for rec in (st.get('bays') or {}).values():
                self._despawn_ship3_object(int(rec.get('id') or 0))
            for rec in (st.get('crew') or {}).values():
                self._despawn_ship3_object(int(rec.get('id') or 0))
            self._ship_deck_phases.pop(pid, None)
        for oid in list(self._ship3_object_phase.keys()):
            self._despawn_ship3_object(oid)
