"""Unit tests for SHIP-3 Phased Per-Owner Flagship Deck Hardpoints & Visible Walking Crew NPCs."""
from __future__ import annotations

import base64
import json
import math
from pathlib import Path
import tempfile
import unittest

from kotor_player2 import mmo_ship_fleet as fleet_mod
from kotor_player2 import sandbox_server as srv_mod
from kotor_player2 import settings_page
from kotor_player2.world_director.ship_deck import SHIP3_HARDPOINT_ORDER


ROOT = Path(__file__).resolve().parents[1]


class _Ship3FakeHost:
    def __init__(
        self,
        *,
        supports_set_obj: bool = True,
        fail_set_obj_on_spawn: bool = False,
        base_pt=(52.8, 50.0, 1.8),
        door_pts=(),
        walkable_pts=(),
    ):
        self.supports_set_obj = supports_set_obj
        self.fail_set_obj_on_spawn = fail_set_obj_on_spawn
        self.base_pt = tuple(base_pt)
        self.door_pts = [tuple(p) for p in door_pts]
        self.walkable_pts = [tuple(p) for p in walkable_pts]
        self.commands = []
        self.clients = []
        self.say_log = []
        self.menus = []
        self.wallets = {}
        self.bags = {}
        self.entities = {}   # oid -> dict
        self.phases = {}     # oid -> phase_id
        self.removed_ids = []
        self.interactions = []
        self.movetos = []
        self._next_oid = 9000

    def register_player(self, name: str, cid: int, *, credits: int = 30000, level: int = 12):
        self.wallets[name] = credits
        self.bags[name] = [
            {'resref': 'g_a_clothes01', 'name': 'Clothing', 'stack': 1, 'equipped': True, 'slot': 1},
            {'resref': 'g_w_vbroswrd01', 'name': 'Vibroblade', 'stack': 1, 'equipped': True, 'slot': 4},
        ]
        self.clients.append({
            'id': cid,
            'name': name,
            'guest': {
                'id': 100 + cid,
                'name': name,
                'level': level,
                'xp': level * (level - 1) * 500,
                'hp': 100,
                'maxHp': 100,
                'credits': credits,
                'position': list(self.base_pt),
                'classes': [{'class': 0, 'level': level}],
            },
        })

    def _find_client(self, ref):
        sref = str(ref)
        for c in self.clients:
            if (
                str(c.get('id')) == sref
                or str((c.get('guest') or {}).get('id')) == sref
                or c.get('name', '').lower() == sref.lower()
            ):
                return c
        return None

    def _default_nearby(self):
        nearby = []
        for idx, dp in enumerate(self.door_pts, 1):
            nearby.append({'id': 500 + idx, 'type': 'door', 'tag': f'door_{idx}', 'pos': [dp[0], dp[1], dp[2] if len(dp) > 2 else self.base_pt[2]]})
        for idx, wp in enumerate(self.walkable_pts, 1):
            nearby.append({'id': 700 + idx, 'type': 'waypoint', 'tag': f'wp_{idx}', 'pos': [wp[0], wp[1], wp[2] if len(wp) > 2 else self.base_pt[2]]})
        for oid, rec in self.entities.items():
            nearby.append({'id': oid, **rec})
        return nearby

    def cmd(self, text):
        self.commands.append(text)
        s = str(text)
        if s.startswith('moveto '):
            parts = s.split()
            target_id = parts[-1].lstrip('@')
            self.movetos.append((target_id, float(parts[1]), float(parts[2])))
            if target_id.isdigit() and int(target_id) in self.entities:
                ent = self.entities[int(target_id)]
                ent['pos'] = [float(parts[1]), float(parts[2]), ent['pos'][2]]
            return {'ok': True}
        if s.startswith('coopsandbox '):
            return {'ok': True, 'output': [json.dumps(self.json(s))]}
        return {'ok': True}

    def state(self, what):
        s = str(what)
        if s == 'netstatus':
            return {'clients': list(self.clients)}
        if s.startswith('dumpstate'):
            return {'leader': 10, 'player': 10, 'leaderPos': list(self.base_pt), 'nearby': self._default_nearby()}
        if s == 'dump':
            return {'nearby': self._default_nearby()}
        if s.startswith('cooplegend '):
            payload = json.loads(base64.b64decode(s.split(' ', 1)[1]).decode('utf-8'))
            self._next_oid += 1
            oid = self._next_oid
            pid = int(payload.get('phase_id') or 0)
            pos = list(payload.get('pos') or self.base_pt)
            self.entities[oid] = {
                'type': 'creature',
                'tag': payload['tag'],
                'name': payload['name'],
                'pos': pos,
                'dead': False,
                'faction': 2,
            }
            if pid > 0 and self.supports_set_obj:
                self.phases[oid] = pid
            return {'id': oid, 'tag': payload['tag'], 'name': payload['name'], 'position': pos}
        return {}

    def json(self, what):
        parts = str(what).split()
        if parts[:1] != ['coopsandbox'] or len(parts) < 2:
            return {}
        op = parts[1]
        if op == 'phase':
            sub = parts[2].lower() if len(parts) >= 3 else ''
            if sub == 'status':
                res = {'ok': True, 'isolate': True, 'guests': []}
                if self.supports_set_obj:
                    res['supports_set_obj'] = True
                return res
            if sub == 'set_obj':
                if not self.supports_set_obj or self.fail_set_obj_on_spawn:
                    raise RuntimeError('Usage: coopsandbox phase <isolate|expect|set|status|clear_all> ...')
                oid = int(parts[3])
                pid = int(parts[4])
                if oid <= 0 or oid not in self.entities:
                    raise RuntimeError('coopsandbox phase set_obj: invalid object id')
                self.phases[oid] = pid
                return {'ok': True, 'id': oid, 'phase_id': pid}
            if sub == 'spawn_placeable':
                if not self.supports_set_obj or self.fail_set_obj_on_spawn:
                    raise RuntimeError('Usage: coopsandbox phase <isolate|expect|set|status|clear_all> ...')
                pid = int(parts[3])
                tag = parts[5]
                role = parts[6]
                x, y, z = float(parts[7]), float(parts[8]), float(parts[9])
                self._next_oid += 1
                oid = self._next_oid
                self.entities[oid] = {
                    'type': 'placeable',
                    'tag': tag,
                    'role': role,
                    'name': ' '.join(parts[11:]),
                    'pos': [x, y, z],
                }
                self.phases[oid] = pid
                return {'ok': True, 'id': oid, 'phase_id': pid, 'x': x, 'y': y, 'z': z, 'role': role, 'tag': tag}
            if sub == 'isolate':
                return {'ok': True, 'isolate': parts[3] != '0'}
            if sub in ('expect', 'set'):
                return {'ok': True}
            return {'ok': True}
        if op == 'safe_point':
            x, y, z = float(parts[2]), float(parts[3]), float(parts[4])
            # Reject points close to doors in fake mesh check to test door avoidance
            for dp in self.door_pts:
                if math.hypot(x - dp[0], y - dp[1]) < 0.7:
                    return {'ok': True, 'x': dp[0], 'y': dp[1], 'z': z, 'clearance': 0.1, 'on_walkmesh': False}
            return {'ok': True, 'x': x, 'y': y, 'z': z, 'clearance': 1.5, 'on_walkmesh': True}
        if op == 'spawn_placeable':
            self._next_oid += 1
            oid = self._next_oid
            tag, role = parts[3], parts[4]
            x, y, z = float(parts[5]), float(parts[6]), float(parts[7])
            self.entities[oid] = {
                'type': 'placeable',
                'tag': tag,
                'role': role,
                'name': ' '.join(parts[9:]),
                'pos': [x, y, z],
            }
            return {'ok': True, 'id': oid, 'x': x, 'y': y, 'z': z, 'wall_hugged': True}
        if op == 'remove_object':
            oid = int(parts[2])
            self.removed_ids.append(oid)
            self.entities.pop(oid, None)
            self.phases.pop(oid, None)
            return {'ok': True, 'removed': True, 'id': oid}
        if op == 'interact_register':
            oid = int(parts[2])
            role = parts[3]
            if oid in self.entities:
                self.entities[oid]['role'] = role
            return {'ok': True, 'id': oid, 'role': role}
        if op == 'interact_poll':
            evs = list(self.interactions)
            self.interactions.clear()
            return {'ok': True, 'events': evs}
        if op == 'set_faction':
            oid = int(parts[2])
            if oid in self.entities:
                self.entities[oid]['faction'] = int(parts[3])
            return {'ok': True}
        if op == 'rest':
            return {'ok': True, 'rested': True}
        if op == 'send_menu':
            spec = json.loads(base64.b64decode(parts[3]).decode('utf-8'))
            self.menus.append((parts[2], spec))
            return {'ok': True}
        if op == 'inventory':
            c = self._find_client(parts[2])
            if not c:
                raise RuntimeError('no such player')
            pn = c['name']
            return {'ok': True, 'guest': pn, 'credits': self.wallets[pn], 'items': list(self.bags[pn])}
        if op == 'grant':
            c = self._find_client(parts[2])
            if not c:
                raise RuntimeError('no such player')
            pn = c['name']
            self.wallets[pn] += int(parts[4])
            return {'ok': True, 'credits': self.wallets[pn], 'guest': pn}
        if op == 'chat_poll':
            return {'ok': True, 'messages': []}
        return {'ok': True}


class ShipDeckHardpointsAndCrewTests(unittest.TestCase):
    def _make_daemon(self, tmp, host, *, zone_id='ship_leviathan_cmd', galaxy_mode='k1', seed=17):
        root = Path(tmp)
        sdir = root / f'srv_{zone_id}'
        cfg = srv_mod.SandboxServerConfig(
            zone_id=zone_id,
            galaxy_mode=galaxy_mode,
            port=27044,
            server_name='SHIP3-TEST',
            bot_count=0,
        )
        d = srv_mod.SandboxServerDaemon(root, host, sdir, cfg, seed=seed)
        d._say = lambda msg: host.say_log.append(msg)
        return d

    def _run_step(self, daemon, host, now: float):
        net = host.state('netstatus')
        dump = host.state('dumpstate 1000')
        by_id = {o['id']: o for o in dump.get('nearby') or () if o.get('id')}
        daemon._step_ship_deck_phases(net['clients'], by_id, now)
        return net, dump, by_id

    def test_fail_closed_when_engine_lacks_phase_set_obj(self):
        with tempfile.TemporaryDirectory() as tmp:
            host = _Ship3FakeHost(supports_set_obj=False)
            host.register_player('Vane', 1)
            d = self._make_daemon(tmp, host, zone_id='ship_leviathan_cmd')
            d.districts = {'hub_plaza': (52.8, 50.0, 1.8)}
            prec = d._ensure_player('Vane')
            prec['ship_unlocked'] = ['ship_ebon_hawk', 'ship_leviathan_cmd']
            prec['active_ship_hull'] = 'ship_leviathan_cmd'
            prec['ship_upgrades'] = {'ship_leviathan_cmd': {'crafting_forge': 2, 'medbay': 1}}
            prec['ship_crew'] = {'captain': {'rank': 2, 'paused': False}}

            self._run_step(d, host, 10.0)
            self.assertEqual({}, host.entities)
            self.assertFalse(d._ship3_phase_obj_supported)

            # Even if fallback spawn_placeable triggers set_obj failure at runtime, it cleans up immediately.
            host2 = _Ship3FakeHost(supports_set_obj=True, fail_set_obj_on_spawn=True)
            host2.register_player('Vane', 1)
            d2 = self._make_daemon(tmp + '_b', host2, zone_id='ship_leviathan_cmd')
            d2.districts = {'hub_plaza': (52.8, 50.0, 1.8)}
            p2 = d2._ensure_player('Vane')
            p2['ship_unlocked'] = ['ship_ebon_hawk', 'ship_leviathan_cmd']
            p2['active_ship_hull'] = 'ship_leviathan_cmd'
            p2['ship_upgrades'] = {'ship_leviathan_cmd': {'crafting_forge': 1}}
            self._run_step(d2, host2, 10.0)
            self.assertEqual({}, host2.entities)
            self.assertFalse(d2._ship3_phase_obj_supported)
            self.assertGreaterEqual(len(host2.removed_ids), 1)

    def test_hardpoint_slots_respect_180cm_clearance_across_hulls(self):
        door_pts = [(52.8, 51.4, 1.8), (54.0, 50.0, 1.8), (51.5, 48.9, 1.8)]
        walkable = [
            (44.8, 54.5, 1.8), (60.6, 54.2, 1.8), (59.2, 46.8, 1.8), (55.0, 56.2, 1.8),
            (45.2, 46.0, 1.8), (50.0, 54.8, 1.8), (55.4, 45.2, 1.8), (52.8, 59.5, 1.8),
            (62.8, 54.8, 1.8), (58.8, 43.8, 1.8), (42.8, 55.2, 1.8), (48.2, 43.8, 1.8),
            (49.0, 58.0, 1.8), (64.0, 49.0, 1.8),
        ]
        for zone_id, galaxy_mode in (('ebo_m12aa', 'k1'), ('ship_leviathan_cmd', 'k1'), ('ship_harbinger', 'k2')):
            with tempfile.TemporaryDirectory() as tmp:
                host = _Ship3FakeHost(supports_set_obj=True, door_pts=door_pts, walkable_pts=walkable)
                d = self._make_daemon(tmp, host, zone_id=zone_id, galaxy_mode=galaxy_mode)
                base_pt = (52.8, 50.0, 1.8)
                d.terminals = {'galaxy_map': {'id': 401, 'pos': (50.2, 50.2, 1.8)}}
                slots = d._init_ship_deck_hardpoints(base_pt, walkable, host._default_nearby())
                self.assertGreaterEqual(len(slots), len(SHIP3_HARDPOINT_ORDER))
                blockers = [base_pt[:2]] + [(p[0], p[1]) for p in door_pts] + [(50.2, 50.2)]
                coords = list(slots.values())
                for sk, pos in slots.items():
                    for bx, by in blockers:
                        self.assertGreaterEqual(
                            math.hypot(pos[0] - bx, pos[1] - by),
                            fleet_mod.SHIP3_MIN_CLEARANCE_M,
                            f'{zone_id} slot {sk} clipped blocker {(bx, by)}',
                        )
                for i in range(len(coords)):
                    for j in range(i + 1, len(coords)):
                        self.assertGreaterEqual(
                            math.hypot(coords[i][0] - coords[j][0], coords[i][1] - coords[j][1]),
                            fleet_mod.SHIP3_MIN_CLEARANCE_M,
                        )
                bay_coords = [pos for sk, pos in slots.items() if not sk.startswith('crew_post_')]
                for pp in d._ship_patrol_pts:
                    for bpos in bay_coords:
                        self.assertGreaterEqual(
                            math.hypot(pp[0] - bpos[0], pp[1] - bpos[1]),
                            fleet_mod.SHIP3_MIN_CLEARANCE_M,
                            f'{zone_id} patrol point {pp} encroached on bay slot {bpos}',
                        )

    def test_per_phase_spawning_trophy_tiers_crew_patrol_reap_and_blocker_safety(self):
        with tempfile.TemporaryDirectory() as tmp:
            walkable = [
                (44.8, 54.5, 1.8), (60.6, 54.2, 1.8), (59.2, 46.8, 1.8), (55.0, 56.2, 1.8),
                (45.2, 46.0, 1.8), (50.0, 54.8, 1.8), (55.4, 45.2, 1.8), (52.8, 59.5, 1.8),
                (62.8, 54.8, 1.8), (58.8, 43.8, 1.8), (42.8, 55.2, 1.8), (48.2, 43.8, 1.8),
            ]
            host = _Ship3FakeHost(supports_set_obj=True, walkable_pts=walkable)
            host.register_player('Vane', 1)
            host.register_player('Rook', 2)
            d = self._make_daemon(tmp, host, zone_id='ship_leviathan_cmd')
            d.districts = {'hub_plaza': (52.8, 50.0, 1.8)}
            d._ship3_reap_grace_sec = 5.0

            pv = d._ensure_player('Vane')
            pv['ship_unlocked'] = ['ship_ebon_hawk', 'ship_leviathan_cmd']
            pv['active_ship_hull'] = 'ship_leviathan_cmd'
            pv['ship_upgrades'] = {
                'ship_leviathan_cmd': {'crafting_forge': 2, 'medbay': 1, 'trophy_hall': 1},
            }
            pv['ship_crew'] = {
                'captain': {'rank': 2, 'paused': False},
                'quartermaster': {'rank': 1, 'paused': False},
                'engineer': {'rank': 1, 'paused': True},  # Paused must NOT spawn
            }

            pr = d._ensure_player('Rook')
            pr['ship_unlocked'] = ['ship_ebon_hawk', 'ship_leviathan_cmd']
            pr['active_ship_hull'] = 'ship_leviathan_cmd'
            pr['ship_upgrades'] = {'ship_leviathan_cmd': {'cargo_vault': 1}}

            s_vane = d._ship_instance_for('Vane')
            s_rook = d._ship_instance_for('Rook')
            self.assertNotEqual(s_vane['phase_id'], s_rook['phase_id'])

            self._run_step(d, host, 10.0)
            vane_oids = [oid for oid, pid in host.phases.items() if pid == s_vane['phase_id']]
            rook_oids = [oid for oid, pid in host.phases.items() if pid == s_rook['phase_id']]
            # Vane: crafting_forge(1) + medbay(1) + trophy_hall T1(1) + captain(1) + quartermaster(1) = 5 objects
            self.assertEqual(5, len(vane_oids))
            # Rook: cargo_vault(1) = 1 object
            self.assertEqual(1, len(rook_oids))

            # Story blocker sweep on non-Ebon-Hawk ship must NOT strip SHIP-3 crew NPCs!
            _, dump = self._run_step(d, host, 10.2)[1:]
            d._removed_story_ids.clear()
            removed = d._clear_story_blockers(dump)
            for oid in vane_oids + rook_oids:
                self.assertNotIn(oid, removed)
                self.assertIn(oid, host.entities)

            # Upgrade Vane Trophy Hall T1 -> T2 (spawns 2nd trophy pedestal) & dismiss Captain
            d._mark_ship_deck_dirty('Vane')
            pv['ship_upgrades']['ship_leviathan_cmd']['trophy_hall'] = 2
            pv['ship_crew'].pop('captain', None)
            self._run_step(d, host, 10.5)
            vane_bays = [host.entities[oid]['role'] for oid in host.phases if host.phases[oid] == s_vane['phase_id'] and host.entities[oid]['type'] == 'placeable']
            vane_bay_tags = [host.entities[oid]['tag'] for oid in host.phases if host.phases[oid] == s_vane['phase_id'] and host.entities[oid]['type'] == 'placeable']
            vane_crew = [host.entities[oid]['role'] for oid in host.phases if host.phases[oid] == s_vane['phase_id'] and host.entities[oid]['type'] == 'creature']
            self.assertEqual(2, vane_bays.count('ship3_bay_trophy_hall'))
            self.assertEqual(len(vane_bays), len(set(vane_bay_tags)))
            self.assertTrue(all(len(t) <= 32 for t in vane_bay_tags))
            self.assertEqual(['ship3_crew_quartermaster'], vane_crew)

            # Walking patrol advances Quartermaster via moveto
            qm_oid = [oid for oid in host.phases if host.phases[oid] == s_vane['phase_id'] and host.entities[oid].get('role') == 'ship3_crew_quartermaster'][0]
            self._run_step(d, host, 25.0)
            self.assertTrue(any(str(qm_oid) == tid for tid, _x, _y in host.movetos))

            # Rook departs -> grace window -> Rook objects reaped cleanly; Vane remains intact
            host.clients = [c for c in host.clients if c['name'] == 'Vane']
            self._run_step(d, host, 26.0)
            self.assertEqual(1, len([oid for oid, pid in host.phases.items() if pid == s_rook['phase_id']]))
            self._run_step(d, host, 32.0)
            self.assertEqual(0, len([oid for oid, pid in host.phases.items() if pid == s_rook['phase_id']]))
            self.assertEqual(5, len([oid for oid, pid in host.phases.items() if pid == s_vane['phase_id']]))

            # Full daemon shutdown reap removes Vane's remaining phased objects
            d._reap_all_ship_deck_phases()
            self.assertEqual({}, host.entities)

    def test_click_dispatch_opens_valid_menus_and_rejects_cross_phase_targets(self):
        with tempfile.TemporaryDirectory() as tmp:
            walkable = [(44.8 + i * 2.2, 54.5, 1.8) for i in range(14)]
            host = _Ship3FakeHost(supports_set_obj=True, walkable_pts=walkable)
            host.register_player('Vane', 1)
            host.register_player('Rook', 2)
            d = self._make_daemon(tmp, host, zone_id='ship_harbinger', galaxy_mode='k2')
            d.districts = {'hub_plaza': (52.8, 50.0, 1.8)}

            pv = d._ensure_player('Vane')
            pv['ship_unlocked'] = ['ship_ebon_hawk', 'ship_harbinger']
            pv['active_ship_hull'] = 'ship_harbinger'
            pv['boss_kills'] = 3
            pv['raid_clears'] = 2
            pv['conquest_points'] = 4500
            pv['ship_upgrades'] = {
                'ship_harbinger': {bay: 1 for bay in fleet_mod.DECK_BAYS},
            }
            pv['ship_crew'] = {
                role: {'rank': 1, 'paused': False} for role in fleet_mod.CREW_ROLES
            }

            self._run_step(d, host, 10.0)
            s_vane = d._ship_instance_for('Vane')
            vane_objs = [
                (oid, host.entities[oid]['role'])
                for oid, pid in host.phases.items()
                if pid == s_vane['phase_id']
            ]
            # 6 bays + 5 crew = 11 objects
            self.assertEqual(11, len(vane_objs))

            net, dump, by_id = self._run_step(d, host, 10.5)
            # Every bay & crew role clicked by Vane opens a valid ModMenuSpec
            for oid, role in vane_objs:
                before = len(host.menus)
                d._poll_interactions(
                    net['clients'],
                    by_id,
                    11.0,
                    polled_events=[{'clientId': 1, 'player': 'Vane', 'targetId': oid, 'role': role, 'action': 'use'}],
                )
                self.assertEqual(before + 1, len(host.menus), f'Expected menu on click for {role}')
                spec = host.menus[-1][1]
                settings_page._validate_spec(spec)

            # Cross-phase spoofed click from Rook (client 2) targeting Vane's Forge / Quartermaster opens NOTHING
            forge_oid = next(oid for oid, r in vane_objs if r == 'ship3_bay_crafting_forge')
            before_spoof = len(host.menus)
            d._poll_interactions(
                net['clients'],
                by_id,
                11.5,
                polled_events=[{'clientId': 2, 'player': 'Rook', 'targetId': forge_oid, 'role': 'ship3_bay_crafting_forge', 'action': 'use'}],
            )
            self.assertEqual(before_spoof, len(host.menus))

    def test_crew_appearances_and_epoch_weapons_avoid_debug_or_missing_assets(self):
        expected_appearances = {'captain': 37, 'engineer': 195, 'armorer': 38, 'medic': 367, 'quartermaster': 18}
        self.assertEqual(set(expected_appearances), set(fleet_mod.SHIP3_CREW_POSTS))
        for role_key, spec in fleet_mod.SHIP3_CREW_POSTS.items():
            self.assertEqual(expected_appearances[role_key], spec['appearance'])
            self.assertNotIn(spec['appearance'], {1, 2, 4, 5, 6})

        for zone_id, galaxy_mode, armed_weapon in (
            ('ship_leviathan_cmd', 'k1', 'g_w_vbroswrd01'),
            ('ship_harbinger', 'k2', 'w_melee_01'),
        ):
            with tempfile.TemporaryDirectory() as tmp:
                captured = []
                host = _Ship3FakeHost(supports_set_obj=True)
                orig_state = host.state

                def _spy_state(what, _orig=orig_state):
                    if str(what).startswith('cooplegend '):
                        captured.append(json.loads(base64.b64decode(str(what).split(' ', 1)[1]).decode('utf-8')))
                    return _orig(what)

                host.state = _spy_state
                host.register_player('Vane', 1)
                d = self._make_daemon(tmp, host, zone_id=zone_id, galaxy_mode=galaxy_mode)
                d._init_ship3_state()
                d._ship3_phase_obj_supported = True
                for rk in fleet_mod.CREW_ROLES:
                    d._spawn_phased_crew_npc(
                        1000001, 'Vane', zone_id, rk, 1, fleet_mod.SHIP3_CREW_POSTS[rk]['slot'], (52.8, 50.0, 1.8), 10.0,
                    )
                by_tag_prefix = {p['tag'].rsplit('_', 1)[-1]: p for p in captured}
                self.assertEqual(armed_weapon, by_tag_prefix['capt']['weapon_tpl'])
                self.assertEqual(armed_weapon, by_tag_prefix['armo']['weapon_tpl'])
                self.assertEqual('', by_tag_prefix['engi']['weapon_tpl'])
                self.assertEqual('', by_tag_prefix['medi']['weapon_tpl'])
                self.assertEqual('', by_tag_prefix['quar']['weapon_tpl'])


if __name__ == '__main__':
    unittest.main()
