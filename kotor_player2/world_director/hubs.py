"""Hub set-up: clearing story blockers, placing terminals, safe arrival spots."""
from __future__ import annotations

import math
from .. import sandbox as sandbox_mod


class HubSetupMixin:
    """Hub set-up: clearing story blockers, placing terminals, safe arrival spots."""

    def _protected_daemon_actor_ids(self) -> set[int]:
        """Collect all daemon-managed NPC IDs so cutscene cleanup never deletes active spawns."""
        protected_ids = {int(x) for x in (getattr(self, 'leader_id', 0), getattr(self, 'player_id', 0)) if int(x or 0) > 0}
        for rec in (getattr(self, 'hub_legends', None) or {}).values():
            if isinstance(rec, dict) and int(rec.get('id') or 0) > 0:
                protected_ids.add(int(rec['id']))
        qb = getattr(self, 'quest_broker', None)
        if isinstance(qb, dict) and int(qb.get('id') or 0) > 0:
            protected_ids.add(int(qb['id']))
        hmgr = getattr(self, 'holodeck_mgr', None)
        if hmgr is not None and hasattr(hmgr, 'active_mob_ids'):
            protected_ids.update(int(mid) for mid in hmgr.active_mob_ids() if int(mid or 0) > 0)
        mmgr = getattr(self, 'merc_mgr', None)
        if mmgr is not None and isinstance(getattr(mmgr, 'active_mercs', None), dict):
            protected_ids.update(int(mid) for mid in mmgr.active_mercs.keys() if int(mid or 0) > 0)
        for bot in (getattr(self, 'roaming_bots', None) or {}).values():
            if isinstance(bot, dict) and int(bot.get('id') or 0) > 0:
                protected_ids.add(int(bot['id']))
        for rec in (getattr(self, 'trials', None) or {}).values():
            if isinstance(rec, dict) and int(rec.get('champion_id') or 0) > 0:
                protected_ids.add(int(rec['champion_id']))
        for rec in (getattr(self, 'hidden_spawns', None) or {}).values():
            if isinstance(rec, dict) and int(rec.get('champion_id') or 0) > 0:
                protected_ids.add(int(rec['champion_id']))
        for sp in (getattr(self, 'dq_spawns', None) or {}).values():
            if not isinstance(sp, dict):
                continue
            for sk in ('champion_id', 'thief_id', 'vip_id', 'hostage_id', 'patron_id'):
                if int(sp.get(sk) or 0) > 0:
                    protected_ids.add(int(sp[sk]))
            for arr_sk in ('suspect_ids', 'disputant_ids'):
                for sid_v in (sp.get(arr_sk) or ()):
                    if int(sid_v or 0) > 0:
                        protected_ids.add(int(sid_v))
        vendor = getattr(self, 'zone_consignment_vendor', None)
        if isinstance(vendor, dict) and int(vendor.get('id') or 0) > 0:
            protected_ids.add(int(vendor['id']))
        for pv in (getattr(self, 'zone_player_vendors', None) or {}).values():
            if isinstance(pv, dict) and int(pv.get('id') or 0) > 0:
                protected_ids.add(int(pv['id']))
        gar = getattr(self, 'zone_garrison', None) or {}
        if isinstance(gar, dict):
            protected_ids.update(int(pid) for pid in (gar.get('patrol_ids') or ()) if int(pid or 0) > 0)
            gqm = gar.get('quartermaster')
            if isinstance(gqm, dict) and int(gqm.get('id') or 0) > 0:
                protected_ids.add(int(gqm['id']))
        ev_active = getattr(getattr(self, 'event_mgr', None), 'active_event', None)
        if isinstance(ev_active, dict):
            protected_ids.update(int(mid) for mid in (ev_active.get('mob_ids') or ()) if int(mid or 0) > 0)
        if hasattr(self, '_ship3_managed_ids'):
            protected_ids.update(self._ship3_managed_ids())
        return protected_ids

    def _clear_story_blockers(self, dump: dict):
        """Ensure real-time dedicated host is never held by pause, movie, vanilla dialog, or hub cutscene thugs."""
        if dump.get('paused'):
            try:
                self.host.cmd('key Space')
            except RuntimeError:
                pass
        if dump.get('movie'):
            try:
                self.host.cmd('skipmovie')
            except RuntimeError:
                pass
        conv = dump.get('conversation')
        if isinstance(conv, dict):
            try:
                self.host.cmd('coopsandbox abort_dialog')
            except RuntimeError:
                pass
            if not self._autoskip_active:
                self._autoskip_active = True
                for cmd_line in (
                    'autoskipenable 1',
                    'autoskipentries ' + ' '.join(['1'] * 256),
                    'autoskipreplies ' + ' '.join(['1'] * 64),
                ):
                    try:
                        self.host.cmd(cmd_line)
                    except RuntimeError:
                        pass
            if conv.get('entryEnded') and conv.get('replies'):
                try:
                    self.host.cmd('pickreply 0')
                except RuntimeError:
                    pass
        elif self._autoskip_active:
            self._autoskip_active = False
            try:
                self.host.cmd('autoskipenable 0')
            except RuntimeError:
                pass
        strip_non_ebon_ship_npcs = (
            sandbox_mod.is_ship_zone(self.zone.zone_id)
            and self.zone.zone_id != sandbox_mod.EBON_HAWK_ZONE_ID
        )
        if self.zone.is_safe_zone or strip_non_ebon_ship_npcs:
            protected_ids = self._protected_daemon_actor_ids()
            for obj in dump.get('nearby') or ():
                if not isinstance(obj, dict) or obj.get('type') != 'creature' or obj.get('dead'):
                    continue
                oid = int(obj.get('id') or 0)
                if oid <= 0 or oid in protected_ids or obj.get('isGuest'):
                    continue
                tag_low = str(obj.get('tag') or '').strip().lower()
                if tag_low.startswith(('mmo_', 'p2legend_', 'merc_', 'holo_')):
                    continue
                is_manaan_bay_sith = (
                    self.zone.zone_id == 'manm26ad'
                    and tag_low in self._MANAAN_BAY_SITH_TAGS
                    and (obj.get('hostile') or obj.get('faction') == 1)
                )
                should_strip = strip_non_ebon_ship_npcs or is_manaan_bay_sith or (
                    self.zone.is_safe_zone and tag_low in self._SAFE_ZONE_STORY_AMBUSHER_TAGS
                )
                if should_strip and oid not in self._removed_story_ids:
                    self._removed_story_ids.add(oid)
                    try:
                        self._sandbox_op('remove_object', oid)
                    except RuntimeError:
                        pass
        return set(self._removed_story_ids)

    def _spawn_placeable_terminal(self, appearance: int, tag: str, role: str, pos, name: str, facing: float = 0.0,
                                  *, avoid_pts=(), door_pts=()):
        px, py, pz = float(pos[0]), float(pos[1]), float(pos[2])
        seed_pos = self._safe_point((px, py, pz), clearance=0.95) if role == 'rift_holo' else (px, py, pz)
        avoid = [tuple(float(v) for v in p[:2]) for p in (avoid_pts or ()) if p]
        door_xy = [tuple(float(v) for v in p[:2]) for p in (door_pts or ()) if p and len(p) >= 2]
        for rec in self.terminals.values():
            rpos = rec.get('pos')
            if rpos and len(rpos) >= 2:
                avoid.append((float(rpos[0]), float(rpos[1])))

        offsets = ((0.0, 0.0),) if role == 'rift_holo' else (
            (0.0, 0.0), (2.8, 0.0), (-2.8, 0.0), (0.0, 2.8), (0.0, -2.8),
            (4.8, 0.0), (-4.8, 0.0), (0.0, 4.8), (0.0, -4.8),
            (2.6, 2.0), (-2.6, 2.0), (2.6, -2.0), (-2.6, -2.0),
        )
        base_xy = avoid[0] if avoid else None
        best_oid = 0
        best_res = None
        best_pt = seed_pos
        best_score = None
        try:
            for idx_o, (dx, dy) in enumerate(offsets):
                cand_pt = seed_pos if idx_o == 0 else (px + dx, py + dy, pz)
                near_avoid = any(math.hypot(cand_pt[0] - ax, cand_pt[1] - ay) < 2.2 for ax, ay in avoid)
                near_door = any(math.hypot(cand_pt[0] - dx2, cand_pt[1] - dy2) < 2.8 for dx2, dy2 in door_xy)
                if role != 'rift_holo' and (near_avoid or near_door):
                    # Skip tight/doorway candidate coordinates unless we have no clear fallback yet.
                    if idx_o < len(offsets) - 1 or best_oid > 0:
                        continue
                cand_res = self._sandbox_op(
                    'spawn_placeable',
                    int(appearance),
                    tag,
                    role,
                    f'{float(cand_pt[0]):.2f}',
                    f'{float(cand_pt[1]):.2f}',
                    f'{float(cand_pt[2]):.2f}',
                    f'{float(facing):.2f}',
                    name,
                )
                cand_id = int((cand_res or {}).get('id') or 0)
                if cand_id <= 0:
                    continue
                rx, ry = cand_res.get('x'), cand_res.get('y')
                ax_pt = (float(rx), float(ry)) if (rx is not None and ry is not None) else (cand_pt[0], cand_pt[1])
                d_base = math.hypot(ax_pt[0] - base_xy[0], ax_pt[1] - base_xy[1]) if base_xy is not None else 99.0
                d_min = min((math.hypot(ax_pt[0] - ax, ax_pt[1] - ay) for ax, ay in avoid), default=99.0)
                d_door = min((math.hypot(ax_pt[0] - dx2, ax_pt[1] - dy2) for dx2, dy2 in door_xy), default=99.0)
                door_ok = d_door >= 2.8
                wall_ok = ('wall_hugged' not in cand_res or bool(cand_res.get('wall_hugged')))
                score = (
                    1 if door_ok else 0,
                    1 if d_base >= 1.8 else 0,
                    1 if d_min >= 2.0 else 0,
                    1 if wall_ok else 0,
                    round(min(d_door, 6.0), 2),
                    round(min(d_base, 6.0), 2),
                    round(min(d_min, 6.0), 2),
                )
                if best_score is None or score > best_score:
                    if best_oid > 0:
                        try:
                            self._sandbox_op('remove_object', best_oid)
                        except RuntimeError:
                            pass
                    best_oid = cand_id
                    best_res = cand_res
                    best_pt = cand_pt
                    best_score = score
                else:
                    try:
                        self._sandbox_op('remove_object', cand_id)
                    except RuntimeError:
                        pass
                if door_ok and wall_ok and d_min >= 2.0 and d_base >= 1.8:
                    break
            if best_oid > 0 and isinstance(best_res, dict):
                rx = best_res.get('x')
                ry = best_res.get('y')
                rz = best_res.get('z')
                actual_pos = (
                    (float(rx), float(ry), float(rz))
                    if (rx is not None and ry is not None and rz is not None)
                    else best_pt
                )
                rec = dict(
                    id=best_oid,
                    tag=tag,
                    role=role,
                    name=name,
                    pos=actual_pos,
                    appearance=int(appearance),
                    wall_hugged=bool((best_res or {}).get('wall_hugged', False)),
                )
                self.terminals[role] = rec
                return rec
        except RuntimeError:
            pass
        return None

    @staticmethod
    def _pick_clear_hub_spot(base_pt, walkable_pts, occupied, *, min_base=2.5, max_base=11.0, min_sep=2.2):
        bx, by, bz = float(base_pt[0]), float(base_pt[1]), float(base_pt[2])
        for pt in (walkable_pts or ()):
            d_base = math.hypot(pt[0] - bx, pt[1] - by)
            if not (min_base <= d_base <= max_base):
                continue
            if any(math.hypot(pt[0] - ox, pt[1] - oy) < min_sep for ox, oy, *_ in occupied):
                continue
            spot = (float(pt[0]), float(pt[1]), float(pt[2] if len(pt) >= 3 else bz))
            occupied.append(spot)
            return spot
        for ring in (3.0, 4.4, 5.8):
            for step in range(8):
                ang = (2.0 * math.pi * step) / 8.0 + 0.35
                cx, cy = bx + ring * math.cos(ang), by + ring * math.sin(ang)
                if any(math.hypot(cx - ox, cy - oy) < min_sep for ox, oy, *_ in occupied):
                    continue
                spot = (cx, cy, bz)
                occupied.append(spot)
                return spot
        ang = 0.65 * max(1, len(occupied))
        spot = (bx + 3.2 * math.cos(ang), by + 3.2 * math.sin(ang), bz)
        occupied.append(spot)
        return spot

    def _clear_arrival_hostiles(self, base_pt, nearby, walkable_pts, *, min_clearance=18.0):
        bx, by, bz = float(base_pt[0]), float(base_pt[1]), float(base_pt[2])
        relocated = []
        far_spots = [
            pt for pt in (walkable_pts or ())
            if math.hypot(pt[0] - bx, pt[1] - by) >= 28.0
        ]
        beast_tokens = ('cannok', 'boma', 'zakkeg', 'kinrath', 'rakghoul', 'tukata', 'kath')
        for idx, obj in enumerate(nearby or ()):
            if not isinstance(obj, dict) or obj.get('dead') or obj.get('type') != 'creature':
                continue
            oid = int(obj.get('id') or 0)
            if oid <= 0 or oid in (self.leader_id, self.player_id):
                continue
            label = f"{obj.get('tag') or ''} {obj.get('name') or ''}".lower()
            is_hazard = (
                bool(obj.get('hostile'))
                or obj.get('faction') in (1, 3, 6, 10)
                or any(tok in label for tok in beast_tokens)
            )
            if not is_hazard:
                continue
            pos = obj.get('pos')
            if not isinstance(pos, (list, tuple)) or len(pos) < 2:
                continue
            dist = math.hypot(float(pos[0]) - bx, float(pos[1]) - by)
            if dist >= min_clearance:
                continue
            dst = far_spots[idx % len(far_spots)] if far_spots else (bx + 30.0, by + 18.0, bz)
            try:
                res = self._sandbox_op('move', str(oid), f'{float(dst[0]):.2f}', f'{float(dst[1]):.2f}', f'{float(dst[2]):.2f}')
                rx = (res or {}).get('x') if isinstance(res, dict) else None
                ry = (res or {}).get('y') if isinstance(res, dict) else None
                if rx is not None and ry is not None and math.hypot(float(rx) - bx, float(ry) - by) < min_clearance:
                    self._sandbox_op('remove_object', oid)
                relocated.append(oid)
            except RuntimeError:
                try:
                    self._sandbox_op('remove_object', oid)
                    relocated.append(oid)
                except RuntimeError:
                    pass
        return relocated

    def _spawn_hub_terminals(self, base_pt, nearby, safe_zone_active: bool, walkable_pts=()):
        bx, by, bz = float(base_pt[0]), float(base_pt[1]), float(base_pt[2])
        occupied_terms = []
        avoid = [base_pt]
        door_pts = [
            tuple(float(v) for v in obj['pos'][:2])
            for obj in (nearby or ())
            if isinstance(obj, dict)
            and ('door' in str(obj.get('type') or '').lower() or 'trigger' in str(obj.get('type') or '').lower())
            and isinstance(obj.get('pos'), (list, tuple))
            and len(obj['pos']) >= 2
        ]
        if sandbox_mod.is_ship_zone(self.zone.zone_id):
            non_ebon_ship = self.zone.zone_id != sandbox_mod.EBON_HAWK_ZONE_ID

            def _ship_seed(fallback_pt):
                if non_ebon_ship and walkable_pts:
                    scratch = list(avoid) + list(occupied_terms)
                    return self._pick_clear_hub_spot(
                        base_pt, walkable_pts, scratch, min_base=2.8, max_base=11.0, min_sep=2.4,
                    )
                return fallback_pt

            try:
                self._sandbox_op('phase', 'isolate', 1)
            except RuntimeError:
                pass
            try:
                self._sandbox_op('open_doors')
            except RuntimeError:
                pass
            for obj in (nearby or ()):
                if (
                    isinstance(obj, dict)
                    and obj.get('type') == 'placeable'
                    and str(obj.get('tag') or '').strip().lower() == 'galaxymap'
                    and int(obj.get('id') or 0) > 0
                ):
                    gmid = int(obj['id'])
                    gmpos = tuple(float(v) for v in (obj.get('pos') or base_pt)[:3])
                    try:
                        self._sandbox_op('interact_register', gmid, 'galaxy_map')
                        self.terminals['galaxy_map'] = dict(
                            id=gmid,
                            tag=str(obj.get('tag') or 'GalaxyMap'),
                            role='galaxy_map',
                            name='Starship Galaxy Map',
                            pos=gmpos,
                        )
                        occupied_terms.append(gmpos)
                        break
                    except RuntimeError:
                        pass
            if 'galaxy_map' not in self.terminals:
                rec = self._spawn_placeable_terminal(
                    self.PLC_COMP_PANEL, 'mmo_galaxy_map', 'galaxy_map',
                    _ship_seed((bx - 1.8, by - 1.2, bz)),
                    'Starship Galaxy Map',
                    avoid_pts=avoid,
                )
                if rec:
                    occupied_terms.append(rec['pos'])
            ramp_pos = (
                (62.5, 51.5, 1.8)
                if (not non_ebon_ship and math.hypot(bx - 52.8, by - 75.7) < 25.0)
                else _ship_seed((bx + 2.8, by - 2.0, bz))
            )
            rec = self._spawn_placeable_terminal(
                self.PLC_INFO_TERMINAL, 'mmo_ebon_ramp', 'ebon_ramp',
                ramp_pos,
                'Boarding Ramp Control',
                avoid_pts=avoid + occupied_terms,
            )
            if rec:
                occupied_terms.append(rec['pos'])
            kolto_pos = (
                (46.8, 53.5, 1.8)
                if (not non_ebon_ship and math.hypot(bx - 52.8, by - 75.7) < 25.0)
                else _ship_seed((bx - 2.5, by - 2.5, bz))
            )
            rec = self._spawn_placeable_terminal(
                self.PLC_LARGE_LOCKER, 'mmo_kolto_tank', 'kolto_tank',
                kolto_pos,
                'Ship Kolto Locker',
                avoid_pts=avoid + occupied_terms,
            )
            if rec:
                occupied_terms.append(rec['pos'])
            holo_pos = (
                (47.2, 48.2, 1.8)
                if (not non_ebon_ship and math.hypot(bx - 52.8, by - 75.7) < 25.0)
                else _ship_seed((bx + 2.0, by + 2.6, bz))
            )
            rec_holo = self._spawn_placeable_terminal(
                self.PLC_INFO_TERMINAL, 'mmo_holodeck', 'holodeck_term',
                holo_pos,
                'Combat Holodeck Terminal',
                avoid_pts=avoid + occupied_terms,
            )
            if rec_holo:
                occupied_terms.append(rec_holo['pos'])
            vault_pos = (
                (57.2, 53.5, 1.8)
                if (not non_ebon_ship and math.hypot(bx - 52.8, by - 75.7) < 25.0)
                else _ship_seed((bx - 3.6, by + 1.8, bz))
            )
            rec_vault = self._spawn_placeable_terminal(
                self.PLC_LARGE_LOCKER, 'mmo_ship_vault', 'ship_vault',
                vault_pos,
                'Ship Galactic Vault',
                avoid_pts=avoid + occupied_terms,
            )
            if rec_vault:
                occupied_terms.append(rec_vault['pos'])
            bench_pos = (
                (57.8, 49.0, 1.8)
                if (not non_ebon_ship and math.hypot(bx - 52.8, by - 75.7) < 25.0)
                else _ship_seed((bx + 3.8, by + 1.2, bz))
            )
            rec_bench = self._spawn_placeable_terminal(
                self.PLC_COMP_PANEL, 'mmo_ship_workbench', 'craft_bench',
                bench_pos,
                'Starship Master Workbench',
                avoid_pts=avoid + occupied_terms,
            )
            if rec_bench:
                occupied_terms.append(rec_bench['pos'])
        elif self.zone.is_hub and self.zone.is_safe_zone:
            safe_walkable = [
                pt for pt in (walkable_pts or ())
                if all(math.hypot(float(pt[0]) - dx, float(pt[1]) - dy) >= 2.8 for dx, dy in door_pts)
            ] if walkable_pts else ()

            def _hub_seed(fallback_pt):
                if safe_walkable:
                    scratch = list(avoid) + list(occupied_terms)
                    return self._pick_clear_hub_spot(
                        base_pt, safe_walkable, scratch, min_base=2.5, max_base=11.0, min_sep=2.4,
                    )
                return fallback_pt

            is_spaceport = self.zone.zone_id in sandbox_mod.PLANET_SPACEPORT.values()
            t_role = 'ebon_board' if is_spaceport else 'local_transit'
            t_tag = 'mmo_ebon_board' if is_spaceport else 'mmo_local_transit'
            t_name = 'Ebon Hawk Docking Terminal' if is_spaceport else 'Local City Transit'
            rec1 = self._spawn_placeable_terminal(
                self.PLC_INFO_TERMINAL, t_tag, t_role,
                _hub_seed((bx + 2.8, by + 2.4, bz)), t_name, avoid_pts=avoid + occupied_terms, door_pts=door_pts,
            )
            if rec1:
                occupied_terms.append(rec1['pos'])
            if is_spaceport and sandbox_mod.same_planet_zones(self.zone.zone_id):
                # Everyone says "take local transit", so a spaceport has a transit kiosk to see, not only the ship's
                # docking terminal.
                rec_lt = self._spawn_placeable_terminal(
                    self.PLC_INFO_TERMINAL, 'mmo_local_transit', 'local_transit',
                    _hub_seed((bx + 5.2, by + 0.6, bz)), 'Local City Transit',
                    avoid_pts=avoid + occupied_terms, door_pts=door_pts,
                )
                if rec_lt:
                    occupied_terms.append(rec_lt['pos'])
            rec2 = self._spawn_placeable_terminal(
                self.PLC_INFO_TERMINAL, 'mmo_kolto_tank', 'kolto_tank',
                _hub_seed((bx - 3.2, by + 2.2, bz)), 'Sanctuary Med-Station',
                avoid_pts=avoid + occupied_terms, door_pts=door_pts,
            )
            if rec2:
                occupied_terms.append(rec2['pos'])
            rec3 = self._spawn_placeable_terminal(
                self.PLC_COMP_PANEL, 'mmo_ops_board', 'ops_board',
                _hub_seed((bx + 0.4, by - 3.2, bz)), 'Galactic Operations Console',
                avoid_pts=avoid + occupied_terms, door_pts=door_pts,
            )
            if rec3:
                occupied_terms.append(rec3['pos'])
            rec4 = self._spawn_placeable_terminal(
                self.PLC_INFO_TERMINAL, 'mmo_holodeck', 'holodeck_term',
                _hub_seed((bx - 2.8, by - 2.8, bz)), 'Combat Holodeck Terminal',
                avoid_pts=avoid + occupied_terms, door_pts=door_pts,
            )
            if rec4:
                occupied_terms.append(rec4['pos'])
        else:
            if self.zone.zone_id == 'unk_m41aa' or self.zone.kind in ('flashpoint', 'raid'):
                rec = self._spawn_placeable_terminal(
                    self.PLC_INFO_TERMINAL, 'mmo_ebon_board', 'ebon_board',
                    (bx + 3.0, by + 2.4, bz), 'Ebon Hawk Docking Terminal',
                    avoid_pts=avoid + occupied_terms, door_pts=door_pts,
                )
            else:
                rec = self._spawn_placeable_terminal(
                    self.PLC_INFO_TERMINAL, 'mmo_local_transit', 'local_transit',
                    (bx + 3.0, by + 2.4, bz), 'Surface Speeder Transit',
                    avoid_pts=avoid + occupied_terms, door_pts=door_pts,
                )
            if rec:
                occupied_terms.append(rec['pos'])
        return occupied_terms

    def _cleanup_liv_m99aa_npcs(self, nearby):
        if self.zone.zone_id != 'liv_m99aa':
            return
        guest_names = {
            str(n or '').strip().lower()
            for n in getattr(self, '_active_guest_names', ())
        }
        protected_ids = {self.leader_id, self.player_id}
        protected_ids.update(
            int(r['id']) for r in self.hub_legends.values() if isinstance(r, dict) and r.get('id')
        )
        protected_ids.update(
            int(b['id']) for b in self.roaming_bots.values() if isinstance(b, dict) and b.get('id')
        )
        if self.zone_consignment_vendor and self.zone_consignment_vendor.get('id'):
            protected_ids.add(int(self.zone_consignment_vendor['id']))
        protected_ids.update(
            int(pv['id']) for pv in (self.zone_player_vendors or {}).values()
            if isinstance(pv, dict) and pv.get('id')
        )
        for obj in nearby or ():
            if not isinstance(obj, dict) or obj.get('type') != 'creature':
                continue
            oid = int(obj.get('id') or 0)
            if oid <= 0 or oid in protected_ids:
                continue
            otag = str(obj.get('tag') or '').lower()
            otpl = str(obj.get('resref') or obj.get('tpl') or '').lower()
            oname = str(obj.get('name') or '').lower()
            if oname in guest_names:
                continue
            if otag.startswith('yav47') or otpl.startswith('yav47') or 'suvam' in oname:
                try:
                    self._sandbox_op('remove_object', oid)
                except RuntimeError:
                    pass
