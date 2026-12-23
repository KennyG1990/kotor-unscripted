import base64
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from kotor_player2 import mmo_comlink as comlink_mod
from kotor_player2 import mmo_crafting as craft_mod
from kotor_player2 import mmo_director as director_mod
from kotor_player2 import mmo_economy as econ_mod
from kotor_player2 import mmo_ship_fleet as fleet_mod
from kotor_player2 import sandbox as sandbox_mod
from kotor_player2 import sandbox_server as srv_mod
from kotor_player2 import settings_page


ROOT = Path(__file__).resolve().parents[1]


class _FleetFakeHost:
    def __init__(self):
        self.commands = []
        self.menus = []
        self.clients = []
        self.chat_inbox = []
        self.say_log = []
        self.wallets = {}
        self.bags = {}
        self.removed_ids = []
        self.fail_next_grant_credits = False
        self._next_oid = 8000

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
        if s.startswith('coopchat'):
            lines = list(self.chat_inbox)
            self.chat_inbox.clear()
            return {'output': lines}
        if s.startswith('coopsandbox '):
            return {'ok': True, 'output': [json.dumps(self.json(s))]}
        return {'ok': True}

    def state(self, what):
        if what == 'netstatus':
            return {'clients': list(self.clients)}
        if what == 'dump':
            return {'nearby': []}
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
        if op == 'send_menu':
            spec = json.loads(base64.b64decode(parts[3]).decode('utf-8'))
            self.menus.append((parts[2], spec))
            return {'ok': True}
        if op in ('spawn', 'spawn_placeable'):
            self._next_oid += 1
            oid = self._next_oid
            return {'ok': True, 'id': oid, 'objectId': oid, 'x': 5.0, 'y': 5.0, 'z': 0.0}
        if op == 'remove_object' and len(parts) >= 3:
            self.removed_ids.append(int(parts[2]))
            return {'ok': True}
        if op == 'vault_export':
            pn = parts[2]
            data = json.dumps([self.wallets[pn], self.bags[pn]]).encode()
            return dict(ok=True, players=[dict(name=pn, token='123', b64=base64.b64encode(data).decode())])
        if op == 'inventory':
            c = self._find_client(parts[2])
            if not c:
                raise RuntimeError('no such player')
            pn = c['name']
            return dict(ok=True, guest=pn, credits=self.wallets[pn], items=list(self.bags[pn]),
                        **(dict(bankItems=True, clientId=c['id']) if parts[3:] == ['bank'] else {}))
        if op == 'take_item':
            c = self._find_client(parts[2])
            if not c:
                raise RuntimeError('no such player')
            pn = c['name']
            rr = parts[3].strip().lower()
            qty = int(parts[4]) if len(parts) > 4 else 1
            rem = qty
            out = []
            for it in self.bags[pn]:
                if rem > 0 and not it.get('equipped') and str(it.get('resref') or '').lower() == rr:
                    st = int(it.get('stack') or 1)
                    take = min(st, rem)
                    rem -= take
                    if take < st:
                        cp = dict(it)
                        cp['stack'] = st - take
                        out.append(cp)
                else:
                    out.append(it)
            removed = qty - rem
            self.bags[pn] = out
            return dict(ok=True, guest=pn, resref=rr, removed=removed)
        if op == 'grant':
            c = self._find_client(parts[2])
            if not c:
                raise RuntimeError('no such player')
            pn = c['name']
            cr_delta = int(parts[4])
            csv_items = parts[5] if len(parts) > 5 else '-'
            if cr_delta != 0 and self.fail_next_grant_credits:
                self.fail_next_grant_credits = False
                raise RuntimeError('simulated credit grant failure')
            if cr_delta != 0:
                self.wallets[pn] = max(0, self.wallets[pn] + cr_delta)
                c['guest']['credits'] = self.wallets[pn]
            if csv_items not in ('', '-'):
                for rr in [x.strip().lower() for x in csv_items.split(',') if x.strip()]:
                    self.bags[pn].append({'resref': rr, 'name': rr, 'stack': 1, 'equipped': False, 'slot': 255})
            return {'ok': True, 'guest': pn, 'credits': self.wallets[pn]}
        return {'ok': True}


class ShipFleetAndCrewTests(unittest.TestCase):
    def _make_daemon(
        self,
        tmpdir: Path,
        zone_id: str = 'tar_m02aa',
        galaxy_mode: str = 'combined',
        *,
        credits: int = 30000,
        vendor_mult: float = 1.0,
        transfer_callback=None,
    ):
        host = _FleetFakeHost()
        host.register_player('Capt', 1, credits=credits, level=12)
        cfg = srv_mod.SandboxServerConfig(
            zone_id=zone_id,
            server_name='FleetTest',
            galaxy_mode=galaxy_mode,
            vendor_price_multiplier=vendor_mult,
        )
        daemon = srv_mod.SandboxServerDaemon(
            ROOT,
            host,
            tmpdir,
            cfg,
            seed=42,
            transfer_callback=transfer_callback,
        )
        daemon._say = lambda txt: host.say_log.append(txt)
        daemon._say_to_player = lambda pname, guest_entry, txt: host.say_log.append(f'@{pname}: {txt}')
        return host, daemon

    def test_capital_hulls_and_bug_206_rancor_boss_names(self):
        self.assertEqual(len(sandbox_mod.SANDBOX_ZONES), 43)
        self.assertEqual(len(sandbox_mod.SHIP_HULLS), 7)
        for key, mod in (
            ('ship_leviathan_cmd', 'lev_m40ab'),
            ('ship_harbinger', '151har'),
            ('ship_peragus_station', '101per'),
        ):
            spec = sandbox_mod.SHIP_HULL_BY_KEY.get(key)
            self.assertIsNotNone(spec, key)
            self.assertEqual(spec.module_name, mod)
            self.assertIn(key, sandbox_mod.ZONE_BY_ID)
            self.assertTrue(sandbox_mod.is_ship_zone(key))

        # Bug #206 verified fixed in BOSS_BY_ZONE
        self.assertEqual(director_mod.BOSS_BY_ZONE['tar_m05aa'][0], 'Sewer Alpha Rancor')
        self.assertEqual(director_mod.BOSS_BY_ZONE['kas_m24aa'][0], 'Shadowlands Rancor')
        self.assertEqual(director_mod.BOSS_BY_ZONE['tar_m05aa'][1], 'g_rancor01')
        self.assertEqual(director_mod.BOSS_BY_ZONE['kas_m24aa'][1], 'g_rancor01')

    def test_orbital_staging_captain_discount_cooldown_and_ebon_shuttle(self):
        with tempfile.TemporaryDirectory() as td:
            transfers = []

            def _xfer(_daemon, guest_entry, dest_zid):
                transfers.append((guest_entry['name'], dest_zid))
                return True

            host, daemon = self._make_daemon(Path(td), zone_id='tar_m02aa', transfer_callback=_xfer)
            g_capt = host.clients[0]

            # Negative: cannot stage Ebon Hawk, unowned flagship, or invalid planet
            self.assertFalse(fleet_mod.stage_ship(daemon, g_capt, 'Capt', 'ebon', 'danm13')[0])
            self.assertFalse(fleet_mod.stage_ship(daemon, g_capt, 'Capt', 'leviathan_cmd', 'danm13')[0])
            self.assertTrue(daemon._unlock_ship_hull('Capt', g_capt, 'leviathan_cmd')[0])
            self.assertFalse(fleet_mod.stage_ship(daemon, g_capt, 'Capt', 'leviathan_cmd', 'danm14aa')[0])
            start_cr = host.wallets['Capt']

            # Positive jump: base cost 500 cr -> Leviathan staged over korr_m33aa
            ok, msg = fleet_mod.stage_ship(daemon, g_capt, 'Capt', 'leviathan_cmd', 'korr_m33aa', now_ts=1000.0)
            self.assertTrue(ok, msg)
            self.assertEqual(host.wallets['Capt'], start_cr - 500)
            self.assertEqual(fleet_mod.staged_orbit_for(daemon._ensure_player('Capt'), 'ship_leviathan_cmd'), 'korr_m33aa')

            # Negative: hyperdrive cooldown refuses immediate second jump without debiting
            cr_after_jump = host.wallets['Capt']
            ok_cd, msg_cd = fleet_mod.stage_ship(daemon, g_capt, 'Capt', 'leviathan_cmd', 'danm13', now_ts=1010.0)
            self.assertFalse(ok_cd)
            self.assertIn('cooling down', msg_cd.lower())
            self.assertEqual(host.wallets['Capt'], cr_after_jump)

            # Negative: from Spaceport tar_m02aa, boarding Leviathan (staged at korr_m33aa) is refused without Captain
            transfers.clear()
            self.assertFalse(daemon._board_ship('Capt', g_capt, 'leviathan_cmd', clients=host.clients))
            self.assertEqual(transfers, [])

            # Positive: Ebon Hawk can always board & shuttle directly onto staged Leviathan!
            self.assertTrue(daemon._board_ship('Capt', g_capt, 'ebon', clients=host.clients))
            self.assertEqual(transfers[-1], ('Capt', 'ebo_m12aa'))
            daemon.zone = sandbox_mod.ZONE_BY_ID['ebo_m12aa']
            ok_sh, msg_sh = fleet_mod.shuttle_to_ship(daemon, g_capt, 'Capt', 'leviathan_cmd', clients=host.clients)
            self.assertTrue(ok_sh, msg_sh)
            self.assertEqual(transfers[-1], ('Capt', 'ship_leviathan_cmd'))
            self.assertEqual(daemon._ensure_player('Capt')['ship_planet'], 'korr_m33aa')

            # Shuttle back to Ebon Hawk from inside staged Leviathan
            daemon.zone = sandbox_mod.ZONE_BY_ID['ship_leviathan_cmd']
            ok_ret, _ = fleet_mod.shuttle_to_ship(daemon, g_capt, 'Capt', '', clients=host.clients)
            self.assertTrue(ok_ret)
            self.assertEqual(transfers[-1], ('Capt', 'ebo_m12aa'))

            # Hiring Captain R1..R2 grants -35% orbital jump cost (500 -> 325 cr) AND remote spaceport shuttle
            self.assertTrue(fleet_mod.hire_or_promote_crew(daemon, g_capt, 'Capt', 'captain', now_ts=1200.0)[0])
            self.assertTrue(fleet_mod.hire_or_promote_crew(daemon, g_capt, 'Capt', 'captain', now_ts=1200.0)[0])
            c_jump, c_note = fleet_mod.effective_jump_cost(daemon, 'Capt', 'ship_leviathan_cmd')
            self.assertEqual(c_jump, 325)
            self.assertIn('35%', c_note)
            daemon.zone = sandbox_mod.ZONE_BY_ID['tar_m02aa']
            self.assertTrue(daemon._board_ship('Capt', g_capt, 'leviathan_cmd', clients=host.clients))
            self.assertEqual(transfers[-1], ('Capt', 'ship_leviathan_cmd'))

            # Unjumpable after elapsed cooldown with credit debit rollback failure check
            host.fail_next_grant_credits = True
            cr_pre_fail = host.wallets['Capt']
            self.assertFalse(fleet_mod.stage_ship(daemon, g_capt, 'Capt', 'leviathan_cmd', 'danm13', now_ts=1300.0)[0])
            self.assertEqual(host.wallets['Capt'], cr_pre_fail)
            self.assertTrue(fleet_mod.stage_ship(daemon, g_capt, 'Capt', 'leviathan_cmd', 'danm13', now_ts=1300.0)[0])
            self.assertEqual(host.wallets['Capt'], cr_pre_fail - 325)

    def test_crew_payroll_pause_orbital_engineer_armorer_forge_vault_and_missions(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td), zone_id='tar_m02aa', credits=40000)
            g_capt = host.clients[0]

            # Unlock Leviathan Command Deck and stage over danm13 (Dantooine)
            self.assertTrue(daemon._unlock_ship_hull('Capt', g_capt, 'leviathan_cmd')[0])
            self.assertTrue(daemon._select_ship_hull('Capt', g_capt, 'leviathan_cmd')[0])
            self.assertTrue(fleet_mod.stage_ship(daemon, g_capt, 'Capt', 'leviathan_cmd', 'danm13', now_ts=100.0)[0])

            # Hire Armorer R1 & Fund Escrow -> build Crafting Forge T1 & Cargo Vault T1
            self.assertTrue(fleet_mod.hire_or_promote_crew(daemon, g_capt, 'Capt', 'armorer', now_ts=200.0)[0])
            self.assertTrue(fleet_mod.upgrade_deck_bay(daemon, g_capt, 'Capt', 'leviathan_cmd', 'crafting_forge')[0])
            self.assertTrue(fleet_mod.upgrade_deck_bay(daemon, g_capt, 'Capt', 'leviathan_cmd', 'cargo_vault')[0])

            # Outside ship: crafting bonus is 0; inside ship: Armorer R1 (+15) + Forge T1 (+8) = +23
            daemon.zone = sandbox_mod.ZONE_BY_ID['tar_m02aa']
            self.assertEqual(fleet_mod.shipboard_crafting_quality_bonus(daemon, 'Capt'), 0)
            daemon.zone = sandbox_mod.ZONE_BY_ID['ship_leviathan_cmd']
            self.assertEqual(fleet_mod.shipboard_crafting_quality_bonus(daemon, 'Capt'), 23)

            # Verify craft_subcomponent receives exact +23 quality boost aboard ship
            daemon.craft_mgr.add_material_lot('Capt', 'ore', 'Dantooine', {'oq': 500, 'cr': 500, 'sr': 500, 'ma': 500}, qty=10)
            daemon.craft_mgr.add_material_lot('Capt', 'crystal', 'Dantooine', {'oq': 500, 'cr': 500, 'sr': 500, 'ma': 500}, qty=10)
            ok_c1, msg_c1, sub_ground = daemon.craft_mgr.craft_subcomponent(daemon, g_capt, 'Capt', 'emitter_matrix')
            daemon.zone = sandbox_mod.ZONE_BY_ID['tar_m02aa']
            ok_c2, msg_c2, sub_city = daemon.craft_mgr.craft_subcomponent(daemon, g_capt, 'Capt', 'emitter_matrix')
            self.assertTrue(ok_c1 and ok_c2, f'{msg_c1} | {msg_c2}')
            self.assertEqual(sub_ground['quality'], sub_city['quality'] + 23)

            # Verify Payroll pauses unpaid crew cleanly and zeroes Armorer bonus until Escrow re-funded
            notes_pause = fleet_mod.process_crew_payroll(daemon, 'Capt', now_ts=200.0 + fleet_mod.PAYROLL_INTERVAL_SEC + 5.0)
            self.assertTrue(any('PAUSED' in n for n in notes_pause))
            daemon.zone = sandbox_mod.ZONE_BY_ID['ship_leviathan_cmd']
            self.assertEqual(fleet_mod.shipboard_crafting_quality_bonus(daemon, 'Capt'), 8)  # Forge T1 only, paused Armorer = 0

            # Deposit 600 cr into Escrow -> resumes Armorer (deducting 100 cr cycle upkeep -> 500 cr left)
            ok_esc, msg_esc = fleet_mod.deposit_fuel_escrow(daemon, g_capt, 'Capt', 600)
            self.assertTrue(ok_esc, msg_esc)
            self.assertEqual(daemon._ensure_player('Capt')['ship_fuel_escrow'], 500)
            self.assertEqual(fleet_mod.shipboard_crafting_quality_bonus(daemon, 'Capt'), 23)

            # Galactic Vault slot bonus from Cargo Vault T1 (40 -> 50) enforced in econ.bank_deposit
            capt_p = daemon._ensure_player('Capt', mark_dirty=True)
            capt_p['bank_items'] = [{'resref': f'g_dummy_{i:02d}', 'name': f'Dummy {i}', 'count': 1} for i in range(49)]
            daemon._save_players(names=['Capt'])
            host.bags['Capt'].append({'resref': 'g_i_medeqpmnt01', 'name': 'Medpac', 'stack': 1, 'equipped': False, 'slot': 255})
            host.bags['Capt'].append({'resref': 'g_i_medeqpmnt02', 'name': 'Medpac II', 'stack': 1, 'equipped': False, 'slot': 255})
            self.assertEqual(econ_mod.max_bank_slots_for(daemon._ensure_player('Capt')), 50)
            self.assertTrue(econ_mod.bank_deposit(daemon, g_capt, 'Capt', 'g_i_medeqpmnt01', 1)[0])
            ok_full, msg_full = econ_mod.bank_deposit(daemon, g_capt, 'Capt', 'g_i_medeqpmnt02', 1)
            self.assertFalse(ok_full)
            self.assertIn('50 stacks max', msg_full)

            # Chief Engineer auto-refuels orbited Dantooine CRAFT-7 Harvester when cycles drain
            self.assertTrue(fleet_mod.hire_or_promote_crew(daemon, g_capt, 'Capt', 'engineer', now_ts=1000.0)[0])
            daemon.zone = sandbox_mod.ZONE_BY_ID['danm14aa']
            with daemon.craft_mgr.lock:
                daemon.craft_mgr._load_unlocked()
                daemon.craft_mgr._ensure_crafter_unlocked('Capt')['harvester_deeds'] = 1
                daemon.craft_mgr._save_unlocked()
            ok_dep, msg_dep, rig = daemon.craft_mgr.deploy_harvester(
                daemon, g_capt, 'Capt', 'ore', now_ts=1000.0, pos=(5.0, 5.0, 0.0)
            )
            self.assertTrue(ok_dep, msg_dep)
            with daemon.craft_mgr.lock:
                daemon.craft_mgr._load_unlocked()
                daemon.craft_mgr.data['harvesters'][0]['fuel_cycles_left'] = 0
                daemon.craft_mgr._save_unlocked()
            esc_before = daemon._ensure_player('Capt')['ship_fuel_escrow']
            h_msgs = daemon.craft_mgr.step_harvesters(daemon, now_ts=1020.0)
            self.assertTrue(any('[ORBITAL ENGINEER]' in m for m in h_msgs), h_msgs)
            self.assertLess(daemon._ensure_player('Capt')['ship_fuel_escrow'], esc_before)
            with daemon.craft_mgr.lock:
                daemon.craft_mgr._load_unlocked()
                self.assertEqual(daemon.craft_mgr.data['harvesters'][0]['fuel_cycles_left'], fleet_mod.ENGINEER_REFUEL_CYCLES)

            # Quartermaster timed salvage mission -> premature claim refused -> claim delivers Dantooine mats
            self.assertTrue(fleet_mod.hire_or_promote_crew(daemon, g_capt, 'Capt', 'quartermaster', now_ts=2000.0)[0])
            self.assertTrue(fleet_mod.upgrade_deck_bay(daemon, g_capt, 'Capt', 'leviathan_cmd', 'engineering_bay')[0])
            ok_ms, msg_ms = fleet_mod.start_salvage_mission(daemon, g_capt, 'Capt', 'crystal', now_ts=2000.0)
            self.assertTrue(ok_ms, msg_ms)
            self.assertIn('in flight', fleet_mod.claim_salvage_missions(daemon, 'Capt', now_ts=2010.0)[1])
            ok_cl, msg_cl = fleet_mod.claim_salvage_missions(daemon, 'Capt', now_ts=2200.0)
            self.assertTrue(ok_cl, msg_cl)
            self.assertIn('Dantooine', msg_cl)

    def test_economy_anti_arbitrage_and_comlink_fleet_menus(self):
        with tempfile.TemporaryDirectory() as td:
            # Verify Medbay/Medic Kolto Crate cost ALWAYS exceeds total vendor sell value across 0.25x..5.0x
            for mult in (0.25, 1.0, 5.0):
                sub_dir = Path(td) / f'm_{mult}'
                host, daemon = self._make_daemon(sub_dir, zone_id='ship_leviathan_cmd', vendor_mult=mult)
                g_capt = host.clients[0]
                for _ in range(3):
                    fleet_mod.hire_or_promote_crew(daemon, g_capt, 'Capt', 'medic')
                    fleet_mod.upgrade_deck_bay(daemon, g_capt, 'Capt', 'ship_leviathan_cmd', 'medbay')
                cost, _ = fleet_mod.medpac_requisition_cost(daemon, 'Capt', 200)
                sell_sum = (
                    econ_mod.sell_value_for('g_i_medeqpmnt04', price_multiplier=mult)
                    + econ_mod.sell_value_for('g_w_sbrcrstl01', price_multiplier=mult)
                )
                self.assertGreater(cost, sell_sum, f'mult={mult} cost={cost} sell={sell_sum}')

            # Verify every SHIP-2 Comlink screen passes ModMenuModel limits & chat verb dispatch
            host, daemon = self._make_daemon(Path(td) / 'ui', zone_id='ship_leviathan_cmd')
            g_capt = host.clients[0]
            for fn in (
                lambda: comlink_mod.open_ship_hangar_menu(daemon, 1, 'Capt', g_capt, page=0),
                lambda: comlink_mod.open_ship_hangar_menu(daemon, 1, 'Capt', g_capt, page=1),
                lambda: comlink_mod.open_ship_hangar_menu(daemon, 1, 'Capt', g_capt, page=2),
                lambda: comlink_mod.open_ship_fleet_menu(daemon, 1, 'Capt', g_capt),
                lambda: comlink_mod.open_ship_staging_menu(daemon, 1, 'Capt', g_capt, page=0),
                lambda: comlink_mod.open_ship_crew_menu(daemon, 1, 'Capt', g_capt, page=0),
                lambda: comlink_mod.open_ship_crew_menu(daemon, 1, 'Capt', g_capt, page=2),
                lambda: comlink_mod.open_ship_upgrades_menu(daemon, 1, 'Capt', g_capt, page=0),
                lambda: comlink_mod.open_ship_upgrades_menu(daemon, 1, 'Capt', g_capt, page=1),
            ):
                self.assertTrue(fn())
                settings_page._validate_spec(host.menus[-1][1])

            # The Comlink's hangar, staging, crew and upgrade rows run these
            daemon._unlock_ship_hull('Capt', g_capt, 'leviathan_cmd')
            daemon._select_ship_hull('Capt', g_capt, 'leviathan_cmd')
            fleet_mod.stage_ship(daemon, g_capt, 'Capt', 'leviathan_cmd', 'korr_m33aa')
            fleet_mod.hire_or_promote_crew(daemon, g_capt, 'Capt', 'captain')
            fleet_mod.deposit_fuel_escrow(daemon, g_capt, 'Capt', '400')
            fleet_mod.upgrade_deck_bay(daemon, g_capt, 'Capt', '', 'trophy_hall')
            self.assertIn('ship_leviathan_cmd', daemon._player_unlocked_ships('Capt'))
            self.assertEqual(fleet_mod.staged_orbit_for(daemon._ensure_player('Capt'), 'ship_leviathan_cmd'), 'korr_m33aa')
            self.assertEqual(fleet_mod.crew_rank(daemon._ensure_player('Capt'), 'captain'), 1)
            self.assertEqual(daemon._ensure_player('Capt')['ship_fuel_escrow'], 400)
            self.assertEqual(fleet_mod.bay_tier(daemon._ensure_player('Capt'), 'ship_leviathan_cmd', 'trophy_hall'), 1)
            self.assertIn('[FLEET OPS]', fleet_mod.format_fleet_summary(daemon, 'Capt'))

    def test_escrow_input_rejection_and_corrupt_nan_fleet_resilience(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td), zone_id='tar_m02aa', credits=10000)
            g_capt = host.clients[0]

            # deposit_fuel_escrow rejects bool, NaN, Inf, fractional, zero, and negative values without charging credits
            cr_before = host.wallets['Capt']
            for bad in (True, False, float('nan'), float('inf'), -50, 0, '500.5', 'NaN', 'inf', ''):
                ok_e, _ = fleet_mod.deposit_fuel_escrow(daemon, g_capt, 'Capt', bad)
                self.assertFalse(ok_e, f'accepted invalid escrow {bad!r}')
            self.assertEqual(host.wallets['Capt'], cr_before)

            # Inject corrupt NaN/Inf/bool values in persisted legacy SQLite row -> auto-heals & never crashes fleet ops
            prec = daemon._ensure_player('Capt', mark_dirty=True)
            daemon._unlock_ship_hull('Capt', g_capt, 'leviathan_cmd')
            daemon._save_players(names=['Capt'])
            corrupt_prec = dict(prec)
            corrupt_prec['ship_fuel_escrow'] = float('nan')
            corrupt_prec['ship_last_jump_at'] = {'ship_leviathan_cmd': float('nan')}
            corrupt_prec['ship_crew'] = {'quartermaster': {'rank': float('nan'), 'hired_at': float('inf'), 'last_payroll_at': float('nan'), 'paused': False}}
            corrupt_prec['ship_upgrades'] = {'ship_leviathan_cmd': {'cargo_vault': True, 'engineering_bay': float('inf')}}
            corrupt_prec['ship_missions'] = [{'mission_id': 'bad', 'family': 'ore', 'planet': 'Dantooine', 'qty': float('nan'), 'ready_at': float('nan')}]
            with self.assertRaises(ValueError):
                daemon.cluster_store.save_players({'Capt': corrupt_prec})
            sconn = sqlite3.connect(daemon.cluster_store.db_path)
            try:
                sconn.execute(
                    "UPDATE players SET profile_json = ? WHERE name = 'Capt'",
                    (json.dumps({k: v for k, v in corrupt_prec.items() if k != 'vault_b64'}, allow_nan=True),),
                )
                sconn.commit()
            finally:
                sconn.close()

            clean_p = fleet_mod.ensure_fleet_fields(daemon._ensure_player('Capt', refresh_from_disk=True))
            self.assertEqual(clean_p['ship_fuel_escrow'], 0)
            self.assertEqual(fleet_mod.crew_rank(clean_p, 'quartermaster'), 0)
            self.assertEqual(fleet_mod.ship_vault_slot_bonus(clean_p), 0)
            self.assertIsInstance(fleet_mod.format_fleet_summary(daemon, 'Capt'), str)
            self.assertEqual(fleet_mod.process_crew_payroll(daemon, 'Capt', now_ts=1000.0), [])
            self.assertTrue(fleet_mod.stage_ship(daemon, g_capt, 'Capt', 'leviathan_cmd', 'danm13', now_ts=1000.0)[0])
            ok_cl, _ = fleet_mod.claim_salvage_missions(daemon, 'Capt', now_ts=1000.0)
            self.assertTrue(ok_cl)


if __name__ == '__main__':
    unittest.main()
