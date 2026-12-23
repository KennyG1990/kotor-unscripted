import base64
import json
import math
from pathlib import Path
import tempfile
import unittest

from kotor_player2 import mmo_comlink as comlink_mod
from kotor_player2 import sandbox as sandbox_mod
from kotor_player2 import sandbox_server as srv_mod
from kotor_player2 import settings_page


ROOT = Path(__file__).resolve().parents[1]


class _ShipFakeHost:
    def __init__(self):
        self.commands = []
        self.menus = []
        self.clients = []
        self.chat_inbox = []
        self.interact_inbox = []
        self.say_log = []
        self.wallets = {}
        self.bags = {}
        self.phase_sets = []
        self.spawns = []
        self.removed_ids = []
        self.warps = []
        self.fail_next_grant_credits = False
        self.clamp_first_spawn_to = None
        self._next_oid = 9000

    def register_player(self, name: str, cid: int, *, credits: int = 5000, level: int = 10):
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
                'hp': 80,
                'maxHp': 80,
                'credits': credits,
                'position': [1.0, 2.0, 0.0],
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

    def cmd(self, text):
        self.commands.append(text)
        s = str(text)
        if s.startswith('warp '):
            self.warps.append(s.split(None, 1)[1].strip().lower())
            return {'ok': True}
        if s.startswith('coopchat'):
            lines = list(self.chat_inbox)
            self.chat_inbox.clear()
            return {'output': lines}
        if s.startswith('coopsandbox '):
            payload = self.json(s)
            return {'ok': True, 'output': [json.dumps(payload)]}
        return {'ok': True}

    def state(self, what):
        if what == 'netstatus':
            return {'clients': list(self.clients)}
        if what == 'dump':
            return {'nearby': []}
        if what == 'dumpstate':
            return {'screen': 'in_game', 'module': 'end_m01aa', 'paused': False}
        return {}

    def json(self, what):
        parts = str(what).split()
        if parts[:1] != ['coopsandbox'] or len(parts) < 2:
            return {}
        op = parts[1]
        if op == 'chat_poll':
            msgs = list(self.chat_inbox)
            self.chat_inbox.clear()
            return {'ok': True, 'messages': msgs}
        if op == 'interact_poll':
            evs = list(self.interact_inbox)
            self.interact_inbox.clear()
            return {'ok': True, 'events': evs}
        if op == 'send_menu':
            spec = json.loads(base64.b64decode(parts[3]).decode('utf-8'))
            self.menus.append((parts[2], spec))
            return {'ok': True}
        if op == 'phase' and len(parts) >= 5 and parts[2] == 'set':
            self.phase_sets.append((parts[3], int(parts[4])))
            return {'ok': True, 'target': parts[3], 'phase': int(parts[4])}
        if op == 'remove_object' and len(parts) >= 3:
            self.removed_ids.append(int(parts[2]))
            return {'ok': True, 'removed': int(parts[2])}
        if op in ('spawn', 'spawn_placeable'):
            self._next_oid += 1
            oid = self._next_oid
            self.spawns.append({'id': oid, 'raw': what})
            if op == 'spawn_placeable' and self.clamp_first_spawn_to is not None:
                cx, cy, cz = self.clamp_first_spawn_to
                self.clamp_first_spawn_to = None
                return {'ok': True, 'id': oid, 'objectId': oid, 'x': float(cx), 'y': float(cy), 'z': float(cz), 'wall_hugged': True}
            if op == 'spawn_placeable' and len(parts) >= 8:
                try:
                    return {
                        'ok': True,
                        'id': oid,
                        'objectId': oid,
                        'x': float(parts[5]),
                        'y': float(parts[6]),
                        'z': float(parts[7]),
                        'wall_hugged': True,
                    }
                except ValueError:
                    pass
            return {'ok': True, 'id': oid, 'objectId': oid}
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
            cr_delta = int(parts[4])
            if cr_delta != 0 and self.fail_next_grant_credits:
                self.fail_next_grant_credits = False
                raise RuntimeError('simulated credit debit failure')
            if cr_delta != 0:
                self.wallets[pn] = max(0, self.wallets[pn] + cr_delta)
                c['guest']['credits'] = self.wallets[pn]
            return {'ok': True, 'guest': pn, 'credits': self.wallets[pn], 'items': [], 'skipped': []}
        return {'ok': True}


class ShipHullsTests(unittest.TestCase):
    def _make_daemon(
        self,
        tmpdir: Path,
        zone_id: str = 'tar_m02aa',
        galaxy_mode: str = 'combined',
        *,
        transfer_callback=None,
    ):
        host = _ShipFakeHost()
        host.register_player('Capt', 1, credits=1000, level=10)
        host.register_player('Buddy', 2, credits=5000, level=10)
        host.register_player('Stranger', 3, credits=5000, level=10)
        cfg = srv_mod.SandboxServerConfig(
            zone_id=zone_id,
            server_name='ShipTest',
            galaxy_mode=galaxy_mode,
        )
        daemon = srv_mod.SandboxServerDaemon(
            ROOT,
            host,
            tmpdir,
            cfg,
            seed=11,
            transfer_callback=transfer_callback,
        )
        daemon._say = lambda txt: host.say_log.append(txt)
        daemon._say_to_player = lambda pname, guest_entry, txt: host.say_log.append(f'@{pname}: {txt}')
        return host, daemon

    def test_ship_hull_catalog_and_route_rules(self):
        self.assertEqual(len(sandbox_mod.SANDBOX_ZONES), 53)
        self.assertEqual(len(sandbox_mod.SHIP_HULLS), 7)
        for sz in ('ebo_m12aa', 'ship_corvette', 'ship_sith_cruiser', 'ship_exile_yacht', 'ship_leviathan_cmd', 'ship_harbinger', 'ship_peragus_station'):
            self.assertTrue(sandbox_mod.is_ship_zone(sz), sz)
        self.assertFalse(sandbox_mod.is_ship_zone('tar_m02aa'))

        self.assertEqual(sandbox_mod.resolve_ship_hull('corvette').zone_id, 'ship_corvette')
        self.assertEqual(sandbox_mod.resolve_ship_hull('end_m01aa').key, 'ship_corvette')
        self.assertEqual(sandbox_mod.resolve_ship_hull('cruiser').module_name, 'lev_m40aa')
        self.assertEqual(sandbox_mod.resolve_ship_hull('yacht').module_name, '003ebo')
        self.assertEqual(sandbox_mod.resolve_ship_hull('leviathan_cmd').module_name, 'lev_m40ab')
        self.assertEqual(sandbox_mod.resolve_ship_hull('harbinger').module_name, '151har')
        self.assertEqual(sandbox_mod.resolve_ship_hull('peragus').module_name, '101per')

        k1_hulls = sandbox_mod.available_ship_hulls('k1', ROOT)
        self.assertEqual(
            [h.key for h in k1_hulls],
            ['ship_ebon_hawk', 'ship_corvette', 'ship_sith_cruiser', 'ship_leviathan_cmd'],
        )

        if sandbox_mod.zone_installed(ROOT, 'ship_exile_yacht'):
            comb_hulls = sandbox_mod.available_ship_hulls('combined', ROOT)
            self.assertEqual(
                [h.key for h in comb_hulls],
                [
                    'ship_ebon_hawk', 'ship_corvette', 'ship_sith_cruiser',
                    'ship_exile_yacht', 'ship_leviathan_cmd', 'ship_harbinger', 'ship_peragus_station',
                ],
            )

        for sz in ('ebo_m12aa', 'ship_corvette', 'ship_sith_cruiser', 'ship_exile_yacht', 'ship_leviathan_cmd', 'ship_harbinger', 'ship_peragus_station'):
            self.assertEqual(sandbox_mod.validate_travel_route('tar_m02aa', sz), (True, 'board_ebon_hawk'))
            self.assertEqual(sandbox_mod.validate_travel_route(sz, 'danm13'), (True, 'disembark_ebon_hawk'))
            self.assertEqual(sandbox_mod.validate_travel_route(sz, 'fp_enclave'), (True, 'disembark_ebon_hawk'))
            self.assertEqual(sandbox_mod.validate_travel_route(sz, 'tar_m03aa')[0], False)

    def test_unlock_discounts_negative_refusals_and_selection(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td), zone_id='tar_m02aa')
            g_capt = host.clients[0]

            # Default active hull is Ebon Hawk; unowned selection is refused
            self.assertEqual(daemon._active_ship_hull_for('Capt').key, 'ship_ebon_hawk')
            ok, msg = daemon._select_ship_hull('Capt', g_capt, 'corvette')
            self.assertFalse(ok)
            self.assertIn('LOCKED', msg.upper())

            # Negative: insufficient credits for full 2500 cr Corvette price
            ok, msg = daemon._unlock_ship_hull('Capt', g_capt, 'corvette')
            self.assertFalse(ok)
            self.assertIn('2500 cr', msg)
            self.assertEqual(host.wallets['Capt'], 1000)

            # Grant Republic Fleet reputation >= 100 -> discounted to 500 cr
            capt_prec = daemon._ensure_player('Capt', mark_dirty=True)
            capt_prec['reputation'] = {'republic_fleet': 100}
            daemon._save_players(names=['Capt'])
            # The Comlink hangar shows the discounted price, then its rows unlock and select the hull
            self.assertTrue(comlink_mod.open_ship_hangar_menu(daemon, 1, 'Capt', g_capt))
            hangar_rows = list(host.menus[-1][1]['rows'])
            daemon._unlock_ship_hull('Capt', g_capt, 'corvette')
            daemon._select_ship_hull('Capt', g_capt, 'corvette')
            self.assertEqual(host.wallets['Capt'], 500)
            self.assertIn('ship_corvette', daemon._player_unlocked_ships('Capt'))
            self.assertEqual(daemon._active_ship_hull_for('Capt').key, 'ship_corvette')
            self.assertEqual(daemon._ship_instance_for('Capt')['ship_zone_id'], 'ship_corvette')
            corvette_row = next(r for r in hangar_rows if 'Unlock' in r and 'Corvette' in r)
            self.assertIn('(500cr)', corvette_row)
            self.assertNotIn('(2500', corvette_row)  # tuple formatting bug regression guard

            # Negative: failed credit debit never unlocks hull
            g_buddy = host.clients[1]
            host.fail_next_grant_credits = True
            ok, msg = daemon._unlock_ship_hull('Buddy', g_buddy, 'cruiser')
            self.assertFalse(ok)
            self.assertEqual(host.wallets['Buddy'], 5000)
            self.assertNotIn('ship_sith_cruiser', daemon._player_unlocked_ships('Buddy'))

            # Master Crafter discount reduces Exile Yacht price cleanly (4000 -> 1000)
            exile = sandbox_mod.SHIP_HULL_BY_KEY['ship_exile_yacht']
            full_cost, _ = daemon._effective_hull_unlock_cost('Buddy', exile)
            with daemon.craft_mgr.lock:
                daemon.craft_mgr._load_unlocked()
                buddy_crafter = daemon.craft_mgr._ensure_crafter_unlocked('Buddy')
                buddy_crafter['specializations'] = ['weaponsmith']
                daemon.craft_mgr._save_unlocked()
            disc_cost, disc_note = daemon._effective_hull_unlock_cost('Buddy', exile)
            self.assertEqual(full_cost, 4000)
            self.assertEqual(disc_cost, 1000)
            self.assertIn('Master Crafter', disc_note)

    def test_ship_sharing_stranger_refusal_and_revocation_ejection(self):
        with tempfile.TemporaryDirectory() as td:
            transfers = []

            def _xfer(_daemon, guest_entry, dest_zid):
                transfers.append((guest_entry['name'], dest_zid))
                return True

            host, daemon = self._make_daemon(Path(td), zone_id='tar_m02aa', transfer_callback=_xfer)
            g_capt, g_buddy, g_stranger = host.clients

            # Capt unlocks and boards Corvette from Spaceport
            self.assertTrue(daemon._unlock_ship_hull('Buddy', g_buddy, 'cruiser')[0])
            self.assertTrue(daemon._select_ship_hull('Buddy', g_buddy, 'cruiser')[0])
            capt_prec = daemon._ensure_player('Capt', mark_dirty=True)
            capt_prec['reputation'] = {'republic_fleet': 120}
            daemon._save_players(names=['Capt'])
            self.assertTrue(daemon._unlock_ship_hull('Capt', g_capt, 'corvette')[0])
            self.assertTrue(daemon._select_ship_hull('Capt', g_capt, 'corvette')[0])

            transfers.clear()
            self.assertTrue(daemon._board_ship('Capt', g_capt, '', clients=host.clients))
            self.assertEqual(transfers[-1], ('Capt', 'ship_corvette'))

            # Negative: unaffiliated Stranger cannot board Capt's ship
            transfers.clear()
            ok = daemon._board_ship('Stranger', g_stranger, 'Capt', clients=host.clients)
            self.assertFalse(ok)
            self.assertEqual(transfers, [])

            # Capt invites Stranger (and ensure kicking Stranger preserves Stranger's own invite list)
            stranger_prec = daemon._ensure_player('Stranger', mark_dirty=True)
            stranger_prec['ship_guest_invites'] = ['Buddy']
            daemon._save_players(names=['Stranger'])

            ok, msg = daemon._invite_to_ship('Capt', g_capt, 'Stranger', host.clients)
            self.assertTrue(ok, msg)
            ok = daemon._board_ship('Stranger', g_stranger, 'Capt', clients=host.clients)
            self.assertTrue(ok)
            self.assertEqual(transfers[-1], ('Stranger', 'ship_corvette'))
            self.assertEqual(daemon._ship_instance_for('Stranger')['owner'], 'Capt')
            self.assertEqual(daemon._ship_instance_for('Stranger')['mode'], 'visitor')
            self.assertEqual(daemon._ship_instance_for('Stranger')['phase_id'], daemon._ship_instance_for('Capt')['phase_id'])

            # Inside Capt's ship shard: kicking Stranger revokes invite AND ejects Stranger off the ship
            daemon.zone = sandbox_mod.ZONE_BY_ID['ship_corvette']
            transfers.clear()
            ok, msg = daemon._kick_from_ship('Capt', g_capt, 'Stranger', host.clients)
            self.assertTrue(ok, msg)
            self.assertEqual(transfers[-1][0], 'Stranger')
            self.assertFalse(sandbox_mod.is_ship_zone(transfers[-1][1]))
            self.assertEqual(daemon._ensure_player('Stranger')['visiting_ship_owner'], '')
            self.assertEqual(daemon._ensure_player('Stranger')['ship_guest_invites'], ['Buddy'])

            # Guildmates can visit Capt's ship, and !guild leave ejects them cleanly
            daemon.zone = sandbox_mod.ZONE_BY_ID['tar_m02aa']
            ok_gc, _ = daemon.guild_mgr.create('Capt', 'VGD', 'Vanguard')
            self.assertTrue(ok_gc)
            self.assertTrue(daemon.guild_mgr.invite('Capt', 'Buddy')[0])
            self.assertTrue(daemon.guild_mgr.accept('Buddy')[0])
            transfers.clear()
            self.assertTrue(daemon._board_ship('Buddy', g_buddy, 'Capt', clients=host.clients))
            self.assertEqual(transfers[-1], ('Buddy', 'ship_corvette'))

            daemon.zone = sandbox_mod.ZONE_BY_ID['ship_corvette']
            transfers.clear()
            daemon._handle_guild_command('Buddy', g_buddy, 'leave', host.clients)
            self.assertTrue(any(n == 'Buddy' and not sandbox_mod.is_ship_zone(z) for n, z in transfers))

            # Party leader sharing & !party kick ejection + non-captain flight refusal
            daemon.zone = sandbox_mod.ZONE_BY_ID['ship_corvette']
            party = daemon._handle_party_command('Capt', g_capt, 'invite Buddy', host.clients)
            self.assertIsNotNone(party)
            daemon._handle_party_command('Buddy', g_buddy, 'accept', host.clients)
            self.assertEqual(daemon._ship_instance_for('Buddy')['phase_id'], daemon._ship_instance_for('Capt')['phase_id'])
            self.assertEqual(daemon._ship_instance_for('Buddy')['hull_key'], 'ship_corvette')

            host.say_log.clear()
            self.assertFalse(daemon._chart_ebon_hawk_course('Buddy', 'danm13', host.clients))
            self.assertFalse(daemon._chart_ebon_hawk_course('Buddy', 'fp_enclave', host.clients))
            self.assertTrue(any('Only Party Leader Capt' in s for s in host.say_log))

            transfers.clear()
            daemon._handle_party_command('Capt', g_capt, 'kick Buddy', host.clients)
            self.assertTrue(any(n == 'Buddy' and not sandbox_mod.is_ship_zone(z) for n, z in transfers))

    def test_ship_interiors_stations_npc_cleanup_and_all_four_hangar_menus(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td), zone_id='ship_corvette')
            g_capt = host.clients[0]

            expected_roles = {'galaxy_map', 'ebon_ramp', 'kolto_tank', 'ship_vault', 'craft_bench', 'holodeck_term'}
            for z in ('ebo_m12aa', 'ship_corvette', 'ship_sith_cruiser', 'ship_exile_yacht'):
                daemon.zone = sandbox_mod.ZONE_BY_ID[z]
                daemon.terminals.clear()
                daemon.quest_broker = None
                daemon._spawn_hub_terminals((52.8, 75.7, 1.8), [], True)
                self.assertEqual(set(daemon.terminals.keys()), expected_roles, z)
                self.assertIsNone(daemon.quest_broker, z)

            # _clear_story_blockers strips vanilla Endar Spire NPCs/troopers on ship_corvette while sparing guests/legends/holo
            daemon.zone = sandbox_mod.ZONE_BY_ID['ship_corvette']
            daemon.leader_id = 1
            daemon.player_id = 1
            daemon.hub_legends = {'srv_jedi': {'id': 601, 'tag': 'p2legend_srv_jedi'}}
            dump = {
                'nearby': [
                    {'id': 1, 'tag': 'player', 'type': 'creature', 'dead': False},
                    {'id': 101, 'tag': 'guest_capt', 'type': 'creature', 'dead': False, 'isGuest': True},
                    {'id': 501, 'tag': 'end_trask', 'type': 'creature', 'dead': False, 'hostile': False},
                    {'id': 502, 'tag': 'g_sith_01', 'type': 'creature', 'dead': False, 'hostile': True},
                    {'id': 601, 'tag': 'p2legend_srv_jedi', 'type': 'creature', 'dead': False},
                    {'id': 602, 'tag': 'holo_ward', 'type': 'creature', 'dead': False},
                ],
            }
            removed = daemon._clear_story_blockers(dump)
            self.assertEqual(removed, {501, 502})
            self.assertEqual(set(host.removed_ids), {501, 502})

            # Regression check: wall-clamped spawn overlapping player base_pt is removed & replaced with >=1.8m clear offset
            daemon.zone = sandbox_mod.ZONE_BY_ID['ship_corvette']
            daemon.terminals.clear()
            base_pt = (10.0, 20.0, 1.0)
            host.removed_ids.clear()
            host.clamp_first_spawn_to = base_pt
            first_expected_oid = host._next_oid + 1
            rec_clr = daemon._spawn_placeable_terminal(
                daemon.PLC_FOOTLOCKER, 'mmo_kolto_tank', 'kolto_tank',
                (base_pt[0] - 2.5, base_pt[1] - 2.5, base_pt[2]),
                'Ship Kolto Locker',
                avoid_pts=[base_pt],
            )
            self.assertIsNotNone(rec_clr)
            self.assertIn(first_expected_oid, host.removed_ids)
            self.assertNotEqual(rec_clr['id'], first_expected_oid)
            self.assertGreaterEqual(math.hypot(rec_clr['pos'][0] - base_pt[0], rec_clr['pos'][1] - base_pt[1]), 1.8)

            # Combined-mode Hangar menu paginates cleanly across all installed hulls (rows <= 5) + ModMenu validation
            self.assertTrue(comlink_mod.open_ship_hangar_menu(daemon, 1, 'Capt', g_capt, page=0))
            hangar_spec = host.menus[-1][1]
            settings_page._validate_spec(hangar_spec)
            self.assertIn('STARSHIP HANGAR', hangar_spec['title'])
            self.assertEqual(len(hangar_spec['rows']), 5)
            if sandbox_mod.zone_installed(ROOT, 'ship_exile_yacht'):
                self.assertTrue(comlink_mod.open_ship_hangar_menu(daemon, 1, 'Capt', g_capt, page=1))
                hangar_p1 = host.menus[-1][1]
                settings_page._validate_spec(hangar_p1)
                self.assertTrue(any('Exile Yacht' in r for r in hangar_p1['rows']))
                self.assertTrue(any('Harbinger' in r for r in hangar_p1['rows']))
                self.assertTrue(comlink_mod.open_ship_hangar_menu(daemon, 1, 'Capt', g_capt, page=2))
                hangar_p2 = host.menus[-1][1]
                settings_page._validate_spec(hangar_p2)
                self.assertTrue(any('Orbital Station' in r for r in hangar_p2['rows']))

            self.assertTrue(comlink_mod.open_world_combat_menu(daemon, 1, 'Capt', g_capt))
            settings_page._validate_spec(host.menus[-1][1])
            self.assertTrue(any('Starship Hangar' in r for r in host.menus[-1][1]['rows']))

            ramp = {'clientId': 1, 'player': 'Capt', 'role': 'ebon_ramp', 'targetId': 9002}
            before = len(host.menus)
            host.interact_inbox = [ramp]
            daemon._poll_interactions(host.clients, {c['id']: c for c in host.clients}, 99.0)
            self.assertEqual(len(host.menus), before)
            host.interact_inbox = [
                {'clientId': 1, 'player': 'Capt', 'role': 'ship_vault', 'targetId': 9001},
                dict(ramp, actorId=g_capt['guest']['id']),
            ]
            daemon._poll_interactions(host.clients, {c['id']: c for c in host.clients}, 100.0)
            self.assertEqual(len(host.menus), before + 2)
            vault_spec = host.menus[-2][1]
            ramp_spec = host.menus[-1][1]
            settings_page._validate_spec(vault_spec)
            settings_page._validate_spec(ramp_spec)
            self.assertIn('GALACTIC VAULT', vault_spec['title'].upper())
            self.assertTrue(any('Starship Hangar' in r for r in ramp_spec['rows']))


if __name__ == '__main__':
    unittest.main()
