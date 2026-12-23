from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / 'tools')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from kotor_player2 import (  # noqa: E402
    mmo_crafting as craft_mod,
    mmo_economy as econ_mod,
    mmo_vendors as vendors_mod,
    sandbox_server as srv_mod,
    settings_page,
)

import crafting_balance_audit as audit_mod  # noqa: E402


class _CraftFakeHost:
    def __init__(self):
        self.commands: list[str] = []
        self.menus: list[tuple[str, dict]] = []
        self.clients: list[dict] = []
        self.wallets: dict[str, int] = {}
        self.bags: dict[str, list[dict]] = {}
        self.legends: list[dict] = []
        self.removed_ids: list[int] = []
        self.registered_interacts: dict[int, str] = {}
        self.vendor_receipts = {}
        self.fail_next_forge = False
        self.fail_next_durability = False
        self.next_id = 500
        self._lock = threading.RLock()

    def register_player(self, name: str, cid: int, *, credits: int = 5000, level: int = 12, items=None):
        self.wallets[name] = credits
        self.bags[name] = list(
            items
            or [
                {'resref': 'g_a_clothes01', 'name': 'Clothing', 'stack': 1, 'equipped': True, 'slot': 1},
                {'resref': 'g_w_vbroswrd01', 'name': 'Vibroblade', 'stack': 1, 'equipped': True, 'slot': 4},
            ]
        )
        self.clients.append(
            {
                'id': cid,
                'name': name,
                'guest': {
                    'id': 100 + cid,
                    'name': name,
                    'level': level,
                    'credits': credits,
                    'position': [10.0, 10.0, 0.0],
                    'classes': [{'class': 0, 'level': level}],
                },
            }
        )

    def _find_client(self, ref):
        sref = str(ref)
        for c in self.clients:
            if str(c.get('id')) == sref or str(c.get('name') or '').lower() == sref.lower():
                return c
        return None

    def cmd(self, text):
        s = str(text)
        with self._lock:
            self.commands.append(s)
            if not s.startswith('coopsandbox '):
                return {'ok': True, 'output': []}
            parts = s.split()
            op = parts[1] if len(parts) > 1 else ''
            if op in ('spawn', 'spawn_placeable'):
                if op == 'spawn_placeable':
                    tpl = str(parts[3]).lower()
                    px, py, pz = float(parts[5]), float(parts[6]), float(parts[7])
                else:
                    tpl = str(parts[2]).lower()
                    px, py, pz = float(parts[3]), float(parts[4]), float(parts[5])
                self.next_id += 1
                entry = {
                    'id': self.next_id,
                    'tag': tpl,
                    'tpl': tpl,
                    'name': tpl,
                    'type': 'placeable',
                    'x': px,
                    'y': py,
                    'z': pz,
                    'pos': [px, py, pz],
                }
                self.legends.append(entry)
                return {'ok': True, 'output': [json.dumps({'ok': True, 'id': self.next_id, 'tpl': tpl, 'x': px, 'y': py, 'z': pz, 'wall_hugged': False})]}
            if op == 'remove_object':
                oid = int(parts[2])
                self.removed_ids.append(oid)
                self.legends = [row for row in self.legends if int(row.get('id') or 0) != oid]
                return {'ok': True, 'output': [json.dumps({'ok': True, 'removed': oid})]}
            if op == 'interact_register':
                oid, role = int(parts[2]), parts[3]
                self.registered_interacts[oid] = role
                return {'ok': True, 'output': [json.dumps({'ok': True, 'id': oid, 'role': role})]}
            if op == 'send_menu':
                spec = json.loads(base64.b64decode(parts[3]).decode('utf-8'))
                self.menus.append((parts[2], spec))
                return {'ok': True, 'output': [json.dumps({'ok': True})]}
            if op == 'vault_export':
                pn = parts[2]
                data = json.dumps([self.wallets[pn], self.bags[pn]]).encode()
                record = dict(name=pn, token='123', b64=base64.b64encode(data).decode())
                return dict(ok=True, output=[json.dumps(dict(ok=True, players=[record]))])
            if op in ('vendor_credits', 'vendor_item') or (op == 'inventory' and parts[3:] == ['vendor']):
                from vendor_host import vendor_command
                return vendor_command(self, parts)
            if op == 'inventory':
                c = self._find_client(parts[2])
                if not c:
                    raise RuntimeError('no such player')
                pn = c['name']
                result = dict(ok=True, guest=pn, credits=self.wallets[pn], items=list(self.bags[pn]),
                              **(dict(bankItems=True, clientId=c['id']) if parts[3:] == ['bank'] else {}))
                return dict(ok=True, output=[json.dumps(result)])
            if op == 'grant':
                c = self._find_client(parts[2])
                if not c:
                    raise RuntimeError('no such player')
                pn = c['name']
                cr_delta = int(parts[4])
                csv_items = parts[5] if len(parts) > 5 else '-'
                if cr_delta != 0:
                    if self.wallets[pn] + cr_delta < 0:
                        raise RuntimeError('insufficient credits')
                    self.wallets[pn] += cr_delta
                    c['guest']['credits'] = self.wallets[pn]
                added = []
                if csv_items not in ('', '-'):
                    for rr in [x.strip().lower() for x in csv_items.split(',') if x.strip()]:
                        self.bags[pn].append({'resref': rr, 'name': rr, 'stack': 1, 'equipped': False, 'slot': 255})
                        added.append(rr)
                return {'ok': True, 'output': [json.dumps({'ok': True, 'guest': pn, 'credits': self.wallets[pn], 'items': added, 'skipped': []})]}
            if op == 'take_item':
                c = self._find_client(parts[2])
                if not c:
                    raise RuntimeError('no such player')
                pn = c['name']
                rr = parts[3].strip().lower()
                qty = int(parts[4]) if len(parts) > 4 else 1
                target_cid = parts[5].strip() if len(parts) > 5 else ''

                def _matches(it: dict) -> bool:
                    if it['resref'] != rr:
                        return False
                    if target_cid:
                        return str(it.get('craftId') or '').lower() == target_cid.lower()
                    return not str(it.get('craftId') or '')

                have = sum(int(it.get('stack') or 1) for it in self.bags[pn] if not it.get('equipped') and _matches(it))
                if have < qty:
                    raise RuntimeError(f'insufficient {rr}')
                rem = qty
                new_bag = []
                for it in self.bags[pn]:
                    if rem > 0 and not it.get('equipped') and _matches(it):
                        st = int(it.get('stack') or 1)
                        take = min(st, rem)
                        rem -= take
                        if take < st:
                            cp = dict(it)
                            cp['stack'] = st - take
                            new_bag.append(cp)
                    else:
                        new_bag.append(it)
                self.bags[pn] = new_bag
                return {'ok': True, 'output': [json.dumps(dict(ok=True, guest=pn, resref=rr, craftId=target_cid, removed=qty))]}
            if op == 'forge_item':
                c = self._find_client(parts[2])
                if not c:
                    raise RuntimeError('no such player')
                if self.fail_next_forge:
                    self.fail_next_forge = False
                    raise RuntimeError('simulated forge_item rejection')
                pn = c['name']
                spec = json.loads(base64.b64decode(parts[3]).decode('utf-8'))
                self.next_id += 1
                dur = int(spec.get('durability', 100))
                equip_now = bool(spec.get('equip', False))
                flags = int(spec.get('flags', 0))
                if dur < 20:
                    flags |= 4
                item_rec = {
                    'id': self.next_id,
                    'resref': spec['resref'].lower(),
                    'name': spec['name'],
                    'stack': 1,
                    'equipped': equip_now,
                    'slot': 4 if equip_now else 255,
                    'craftId': spec['craft_id'],
                    'makerMark': spec.get('maker_mark', ''),
                    'craftFlags': flags,
                    'durability': dur,
                    'attenuated': dur < 20,
                    'props': list(spec.get('props') or []),
                }
                self.bags[pn].append(item_rec)
                return {
                    'ok': True,
                    'output': [json.dumps({
                        'ok': True,
                        'guest': pn,
                        'id': self.next_id,
                        'resref': item_rec['resref'],
                        'craftId': item_rec['craftId'],
                        'name': item_rec['name'],
                        'durability': dur,
                        'attenuated': dur < 20,
                    })],
                }
            if op == 'item_durability':
                c = self._find_client(parts[2])
                if not c:
                    raise RuntimeError('no such player')
                if self.fail_next_durability:
                    self.fail_next_durability = False
                    raise RuntimeError('simulated durability failure')
                pn = c['name']
                target_spec, mode, val = parts[3], parts[4].lower(), int(parts[5])
                all_eq = target_spec.lower() == 'all_equipped'
                updated = []
                for it in self.bags[pn]:
                    cid = str(it.get('craftId') or '')
                    if not cid:
                        continue
                    if all_eq and not it.get('equipped'):
                        continue
                    if not all_eq and cid.lower() != target_spec.lower():
                        continue
                    cur = int(it.get('durability', 100))
                    nxt = max(0, min(100, val if mode == 'set' else cur + val))
                    it['durability'] = nxt
                    it['attenuated'] = nxt < 20
                    updated.append({
                        'craftId': cid,
                        'name': it.get('name') or cid,
                        'durability': nxt,
                        'attenuated': nxt < 20,
                    })
                return {'ok': True, 'output': [json.dumps({'ok': True, 'guest': pn, 'updated': updated})]}
            return {'ok': True, 'output': [json.dumps({'ok': True})]}

    def state(self, what):
        with self._lock:
            if what == 'netstatus':
                return {'clients': list(self.clients), 'legends': list(self.legends)}
            return {}


class MmoCraftingTests(unittest.TestCase):
    def _make_daemon(self, td: Path, *, zone_id: str = 'danm14aa', vendor_mult: float = 1.0):
        host = _CraftFakeHost()
        host.register_player('Vex', 1, credits=6000, level=14)
        host.register_player('Lyra', 2, credits=6000, level=14)
        cfg = srv_mod.SandboxServerConfig(
            zone_id=zone_id,
            galaxy_mode='combined',
            bot_count=0,
            vendor_price_multiplier=vendor_mult,
        ).clean()
        daemon = srv_mod.SandboxServerDaemon(ROOT, host, td, cfg, seed=77)
        daemon.messages = []
        daemon._say = lambda txt: daemon.messages.append(str(txt))
        # Keep the manager created by the daemon. Purchases and crafting share a transaction.
        assert daemon.craft_mgr.cluster_store is daemon.vendor_mgr.cluster_store
        return host, daemon

    def test_craft1_planetary_survey_harvest_cooldown_and_bag_cap(self):
        with tempfile.TemporaryDirectory() as td:
            _, daemon = self._make_daemon(Path(td), zone_id='danm14aa')
            cmgr: craft_mod.CraftingManager = daemon.craft_mgr
            vex = daemon.host.clients[0]

            # Deterministic survey axes & epoch rotation contrast
            kor_e1 = craft_mod.roll_planet_survey(77, 'Korriban', 100)
            ond_e1 = craft_mod.roll_planet_survey(77, 'Onderon', 100)
            self.assertEqual(kor_e1, craft_mod.roll_planet_survey(77, 'Korriban', 100))
            self.assertGreater(kor_e1['conductivity'], ond_e1['conductivity'])
            self.assertGreater(ond_e1['density'], kor_e1['density'])

            # Frontier zone spawns clickable veins (and handles 3D avoid_pts tuples) without hub workbench;
            # Safe City Hub spawns Master Workbench without wild resource veins
            craft_mod.sync_zone_crafting_objects(daemon, base_pt=(10.0, 10.0, 0.0), walkable_pts=[(22.0, 22.0, 0.0), (26.0, 26.0, 0.0)], avoid_pts=[(10.0, 10.0, 0.0)])
            self.assertIsNone(daemon.zone_workbench)
            self.assertGreaterEqual(len(daemon.zone_craft_nodes), 2)

            with tempfile.TemporaryDirectory() as td_hub:
                _, hub_daemon = self._make_daemon(Path(td_hub), zone_id='manm26aa')
                craft_mod.sync_zone_crafting_objects(hub_daemon, base_pt=(10.0, 10.0, 0.0), walkable_pts=[(22.0, 22.0, 0.0)], avoid_pts=[(10.0, 10.0, 0.0)])
                self.assertIsNotNone(hub_daemon.zone_workbench)
                self.assertEqual(hub_daemon.zone_craft_nodes, {})

            role = next(iter(daemon.zone_craft_nodes))
            self.assertTrue(craft_mod.handle_node_harvest(daemon, 1, 'Vex', vex, role, now_ts=1000.0))
            # Cooldown prevents rapid farming within 90s
            self.assertFalse(craft_mod.handle_node_harvest(daemon, 1, 'Vex', vex, role, now_ts=1010.0))
            self.assertTrue(any('respawns in' in m.lower() for m in daemon.messages))
            # Succeeds after cooldown expiry
            self.assertTrue(craft_mod.handle_node_harvest(daemon, 1, 'Vex', vex, role, now_ts=1095.0))

            # Lot cap guard (MAX_MATERIAL_LOTS = 30)
            planets = list(craft_mod.PLANET_SURVEY_PROFILES.keys())
            added = 0
            for idx in range(40):
                ok, _, _ = cmgr.add_material_lot(
                    'Mule',
                    'biopolymer' if idx % 2 else 'techparts',
                    planets[idx % len(planets)],
                    {'conductivity': 120 + (idx * 200) % 850, 'density': 500, 'resonance': 500, 'stability': 500},
                    1,
                )
                if ok:
                    added += 1
            rec = cmgr.data['players']['mule']
            self.assertLessEqual(len(rec['materials']), craft_mod.MAX_MATERIAL_LOTS)
            self.assertGreater(added, 0)

    def test_craft2_synthesis_minigame_modmenu_bounds_corrupted_and_catalyst_safety(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td), zone_id='tar_m02aa')
            cmgr: craft_mod.CraftingManager = daemon.craft_mgr
            vex = host.clients[0]

            # Seed high-grade Korriban crystal & Onderon ore + Salvage Core + Star Forge Alloy
            hi_stats = {'conductivity': 940, 'density': 860, 'resonance': 910, 'stability': 820}
            for fam in ('ore', 'crystal', 'techparts'):
                cmgr.add_material_lot('Vex', fam, 'Korriban', hi_stats, 20)
            self.assertTrue(cmgr.grant_salvage_core('Vex', 'salvage_core_t2', 6)[0])
            self.assertTrue(cmgr.grant_catalyst('Vex', 'star_forge_alloy', 1)[0])
            self.assertTrue(cmgr.grant_essence('Vex', 'ion_capacitor', 2)[0])

            for kind in ('emitter_matrix', 'focusing_chamber', 'power_core'):
                ok, msg, sub = cmgr.craft_subcomponent(daemon, vex, 'Vex', kind, salvage_tier='salvage_core_t2')
                self.assertTrue(ok, msg)
                self.assertIsNotNone(sub)

            # 0. Non-specialist catalyst gate must block BoP Catalyst forging before specialization
            ok_ns, msg_ns, _ = cmgr.start_synthesis_session('Vex', 'lightsaber', catalyst_id='star_forge_alloy', seed=12)
            self.assertFalse(ok_ns)
            self.assertIn('specialization', msg_ns.lower())
            self.assertTrue(cmgr.learn_specialization(daemon, vex, 'Vex', 'artifice')[0])

            # 1. Negative: blow-out path (repeated overcharge) MUST preserve BoP Raid Catalyst!
            ok, msg, _ = cmgr.start_synthesis_session('Vex', 'lightsaber', catalyst_id='star_forge_alloy', seed=12)
            self.assertTrue(ok, msg)
            self.assertTrue(craft_mod.open_synthesis_screen(daemon, 1, 'Vex', vex))
            self.assertGreater(len(host.menus), 0)
            settings_page._validate_spec(host.menus[-1][1])

            blew_out = False
            for _ in range(8):
                ok_s, step_msg, sess = cmgr.advance_synthesis_session(daemon, vex, 'Vex', 'overcharge')
                if not ok_s and sess and sess.get('outcome') in ('blowout', 'timeout'):
                    blew_out = True
                    self.assertIn('recovered intact', step_msg.lower())
                    break
            self.assertTrue(blew_out, 'Expected repeated overcharges to cause a controlled blow-out')
            self.assertEqual(cmgr.data['players']['vex']['catalysts']['star_forge_alloy'], 1)
            self.assertEqual(len(cmgr.data['players']['vex']['subcomponents']), 0)

            # 2. Positive Masterwork + Catalyst + Essence + BonusFeat forge with ModMenu UI checks
            for kind in ('emitter_matrix', 'focusing_chamber', 'power_core'):
                ok, msg, _ = cmgr.craft_subcomponent(daemon, vex, 'Vex', kind, salvage_tier='salvage_core_t2')
                self.assertTrue(ok, msg)
            ok, msg, _ = cmgr.start_synthesis_session(
                'Vex',
                'lightsaber',
                catalyst_id='star_forge_alloy',
                essence_id='ion_capacitor',
                feat_key='toughness',
                custom_name='Solari Star-Forge Blade',
                seed=7,
            )
            self.assertTrue(ok, msg)
            forrest = None
            for act in ('weld', 'tune', 'weld', 'finish', 'finish', 'finalize'):
                if 'vex' not in cmgr.sessions:
                    break
                craft_mod.open_synthesis_screen(daemon, 1, 'Vex', vex)
                settings_page._validate_spec(host.menus[-1][1])
                ok_s, step_msg, payload = cmgr.advance_synthesis_session(daemon, vex, 'Vex', act)
                if payload and isinstance(payload, dict) and payload.get('craft_id'):
                    forrest = payload
                    break
            self.assertIsNotNone(forrest, 'Expected completed synthesis to forge an item')
            self.assertEqual(forrest['name'], 'Solari Star-Forge Blade')
            self.assertTrue(forrest['maker_mark'].startswith('Forged by Vex - Q'))
            self.assertEqual(cmgr.data['players']['vex']['catalysts']['star_forge_alloy'], 0)
            self.assertEqual(cmgr.data['players']['vex']['essences']['ion_capacitor'], 1)
            self.assertTrue(any(p.get('kind') == 'bonus_feat' and p.get('subtype') == 'toughness' for p in forrest['props']))

            # 3. Corrupted Over-Tune properties enforce real >= 20% EHP vulnerability + AC penalty
            corr_props, cflags, ctier = craft_mod.derive_forged_properties(
                frame_key='lightsaber',
                quality=930,
                stability=-15,
                subcomponents=[{'stats': hi_stats}] * 3,
                catalyst_id='star_forge_alloy',
            )
            self.assertEqual(ctier, 'Corrupted')
            self.assertEqual(cflags & 1, 1)
            self.assertTrue(any(p.get('kind') == 'damage_vulnerability' and p.get('value') == 50 for p in corr_props))
            self.assertTrue(any(p.get('kind') == 'decreased_ac' and p.get('value') == 3 for p in corr_props))

    def test_craft3_makers_mark_wear_floor_and_atomic_repair(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td), zone_id='tar_m02aa')
            cmgr: craft_mod.CraftingManager = daemon.craft_mgr
            vex = host.clients[0]

            # Grant & equip a forged lightsaber directly in fake engine
            spec = {
                'resref': 'g_w_lghtsbr01',
                'craft_id': 'cr00099',
                'name': 'Vex Masterblade',
                'maker_mark': 'Forged by Vex - Q920',
                'durability': 100,
                'flags': 2,
                'equip': True,
                'props': [{'kind': 'attack_bonus', 'value': 4}],
            }
            b64 = base64.b64encode(json.dumps(spec).encode('utf-8')).decode('ascii')
            daemon._sandbox_op('forge_item', '1', b64)
            cmgr.data['crafted_ledger']['cr00099'] = {
                'craft_id': 'cr00099', 'owner': 'Vex', 'resref': 'g_w_lghtsbr01', 'durability': 100, 'forge_spec': spec,
            }
            cmgr._save_unlocked()

            # Repeated death wear floors at 0, attenuates <20, and never deletes item
            private = []
            real_private = daemon._say_private
            daemon._say_private = lambda who, g, text: (private.append((who, text)), real_private(who, g, text))[1]
            for _ in range(12):
                craft_mod.apply_death_wear(daemon, 'Vex', 1, delta=-10)
            forged_item = next(it for it in host.bags['Vex'] if it.get('craftId') == 'cr00099')
            self.assertEqual(forged_item['durability'], 0)
            self.assertTrue(forged_item['attenuated'])
            # The owner is told in plain words; the bracketed line is for admins only (GEARCHECK-1, GUIDE-4).
            worn = [t for who, t in private if who == 'Vex' and t.startswith('Worn out:')]
            self.assertTrue(worn, private)
            self.assertIn('wards included', worn[-1])
            self.assertFalse([m for m in daemon.messages if '[WEAR WARNING]' in m])

            # Negative: zero-credit refusal
            host.wallets['Vex'] = 0
            ok, msg = cmgr.repair_crafted_item(daemon, vex, 'Vex', 'cr00099')
            self.assertFalse(ok)
            self.assertEqual(forged_item['durability'], 0)

            # Atomic kit purchase + rollback on simulated durability error + real repair
            host.wallets['Vex'] = 1000
            ok, msg = cmgr.buy_repair_kit(daemon, vex, 'Vex', 1)
            self.assertTrue(ok, msg)
            self.assertEqual(cmgr.data['players']['vex']['repair_kits'], 1)
            host.fail_next_durability = True
            ok, msg = cmgr.repair_crafted_item(daemon, vex, 'Vex', 'cr00099')
            self.assertFalse(ok)
            self.assertIn('refunded', msg.lower())
            self.assertEqual(cmgr.data['players']['vex']['repair_kits'], 1)  # Kit restored!

            ok, msg = cmgr.repair_crafted_item(daemon, vex, 'Vex', 'cr00099')
            self.assertTrue(ok, msg)
            self.assertEqual(forged_item['durability'], 100)
            self.assertFalse(forged_item['attenuated'])
            self.assertEqual(cmgr.data['players']['vex']['repair_kits'], 0)

    def test_craft4_market_trades_forged_and_parts_plus_re_pity_and_anti_arbitrage(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td), zone_id='tar_m02aa')
            cmgr: craft_mod.CraftingManager = daemon.craft_mgr
            vex, lyra = host.clients[0], host.clients[1]
            t0 = 1_700_000_000.0

            # Seed Vex with forged weapon, sub-component, and essence
            stats = {'conductivity': 880, 'density': 790, 'resonance': 820, 'stability': 760}
            for fam in ('ore', 'crystal', 'techparts'):
                cmgr.add_material_lot('Vex', fam, 'Korriban', stats, 10)
            ok, _, sub = cmgr.craft_subcomponent(daemon, vex, 'Vex', 'emitter_matrix')
            self.assertTrue(ok)
            cmgr.grant_essence('Vex', 'keen_edge', 1)

            spec = {
                'resref': 'g_w_lghtsbr01',
                'craft_id': 'cr00123',
                'name': 'Vex Market Blade',
                'maker_mark': 'Forged by Vex - Q890',
                'durability': 100,
                'flags': 2,
                'equip': False,
                'props': [{'kind': 'attack_bonus', 'value': 3}],
            }
            daemon._sandbox_op('forge_item', '1', base64.b64encode(json.dumps(spec).encode('utf-8')).decode('ascii'))
            cmgr.data['crafted_ledger']['cr00123'] = {
                'craft_id': 'cr00123', 'owner': 'Vex', 'resref': 'g_w_lghtsbr01',
                'durability': 100, 'forge_spec': spec, 'material_value': 320,
            }
            cmgr._save_unlocked()

            # Consign & sell subcomponent, essence, and forged weapon on MARKET-1 shelf!
            self.assertTrue(daemon.vendor_mgr.rent_shelf(daemon, vex, 'Vex', now_ts=t0)[0])
            self.assertTrue(daemon.vendor_mgr.consign_item(daemon, vex, 'Vex', sub['sub_id'], 120, now_ts=t0 + 1)[0])
            self.assertTrue(daemon.vendor_mgr.consign_item(daemon, vex, 'Vex', 'keen_edge', 150, now_ts=t0 + 2)[0])
            self.assertTrue(daemon.vendor_mgr.consign_item(daemon, vex, 'Vex', 'cr00123', 450, now_ts=t0 + 3)[0])
            stock = daemon.vendor_mgr.browse_vendor_stock('hub_tar_m02aa')
            self.assertEqual(len(stock), 3)

            # Negative rollback: forge_item failure during forged purchase refunds Lyra cleanly
            forged_lid = next(r['listing_id'] for r in stock if r['resref'] == 'g_w_lghtsbr01')
            lyra_pre = host.wallets['Lyra']
            host.fail_next_forge = True
            ok_fail, msg_fail = daemon.vendor_mgr.buy_from_vendor(daemon, lyra, 'Lyra', forged_lid, now_ts=t0 + 4)
            self.assertFalse(ok_fail)
            self.assertIn('refunded', msg_fail.lower())
            self.assertEqual(host.wallets['Lyra'], lyra_pre)

            # Real purchases deliver subcomponent, essence, and intact forged craft_id + Maker's Mark to Lyra!
            for row in stock:
                ok_b, msg_b = daemon.vendor_mgr.buy_from_vendor(daemon, lyra, 'Lyra', row['listing_id'], now_ts=t0 + 10)
                self.assertTrue(ok_b, msg_b)
            self.assertTrue(any(s.get('sub_id') == sub['sub_id'] for s in cmgr.data['players']['lyra']['subcomponents']))
            self.assertEqual(cmgr.data['players']['lyra']['essences'].get('keen_edge'), 1)
            lyra_forged = next((it for it in host.bags['Lyra'] if it.get('craftId') == 'cr00123'), None)
            self.assertIsNotNone(lyra_forged)
            self.assertEqual(lyra_forged['makerMark'], 'Forged by Vex - Q890')

            # Reverse Engineering pity & non-crafted protection
            # Equip crafted item vs unequipped vanilla g_w_lghtsbr01 -> !re g_w_lghtsbr01 only eats vanilla, never crafted!
            lyra_forged['equipped'] = False
            for i in range(craft_mod.RE_PITY_THRESHOLD):
                host.bags['Lyra'].append({'resref': 'g_w_lghtsbr01', 'name': 'Standard Saber', 'stack': 1, 'equipped': False, 'slot': 255})
                ok_re, msg_re = cmgr.reverse_engineer_item(daemon, lyra, 'Lyra', 'g_w_lghtsbr01')
                self.assertTrue(ok_re, msg_re)
            # Forged cr00123 MUST still be untouched in Lyra's bag!
            self.assertTrue(any(it.get('craftId') == 'cr00123' for it in host.bags['Lyra']))
            # Within RE_PITY_THRESHOLD attempts, variant schematic unlocked!
            self.assertIn('sun_crusher_saber', cmgr.data['players']['lyra']['schematics'])

            # Anti-arbitrage across multipliers 0.25..5.0
            for mult in (0.25, 0.5, 1.0, 2.0, 5.0):
                for resref in ('g_w_lghtsbr01', 'g_a_class6001', 'g_w_blstrrfl001', 'g_w_vbroswrd01'):
                    scrap = craft_mod.re_scrap_credit_cap(resref, price_multiplier=mult)
                    buy_p = econ_mod.live_buy_price(resref, price_multiplier=mult)
                    self.assertLess(scrap, buy_p)
                self.assertLess(vendors_mod.max_npc_bid('g_w_lghtsbr01', price_multiplier=mult, crafted_material_value=320), 320)

    def test_thread_safety_and_balance_audit_envelopes(self):
        with tempfile.TemporaryDirectory() as td:
            _, daemon = self._make_daemon(Path(td), zone_id='danm14aa')
            cmgr: craft_mod.CraftingManager = daemon.craft_mgr
            stats = {'conductivity': 720, 'density': 710, 'resonance': 730, 'stability': 700}

            def _worker(idx: int):
                pname = f'Crafter{idx % 3}'
                for fam in ('ore', 'crystal', 'techparts'):
                    cmgr.add_material_lot(pname, fam, 'Dantooine', stats, 2)
                cmgr.craft_subcomponent(None, None, pname, 'emitter_matrix')

            with ThreadPoolExecutor(max_workers=6) as pool:
                list(pool.map(_worker, range(12)))

            reloaded = craft_mod.CraftingManager(Path(td), server_seed=77)
            sub_ids = [
                s['sub_id']
                for rec in reloaded.data['players'].values()
                for s in rec['subcomponents']
            ]
            self.assertEqual(len(sub_ids), 12)
            self.assertEqual(len(set(sub_ids)), 12)

        audit = audit_mod.run_balance_audit()
        self.assertEqual(audit['findings'], [])
        self.assertEqual(audit['econ_issues'], [])
        self.assertTrue(audit['all_envelopes_passed'])

    def test_craft5_specializations_bop_work_orders_and_biochem_sinks(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td), zone_id='tar_m02aa')
            host.register_player('Sera', 3, credits=6000, level=14)
            cmgr: craft_mod.CraftingManager = daemon.craft_mgr
            vex, lyra, sera = host.clients[0], host.clients[1], host.clients[2]

            # 1. Specializations: choose-2-of-4 cap, paid respec, and -15% cost / +60 Q bonuses
            hi_stats = {'conductivity': 820, 'density': 760, 'resonance': 840, 'stability': 800}
            low_stats = {'conductivity': 420, 'density': 420, 'resonance': 420, 'stability': 420}
            for who in ('Vex', 'Lyra', 'Sera'):
                for fam in ('ore', 'crystal', 'techparts', 'biopolymer'):
                    cmgr.add_material_lot(who, fam, 'Korriban', hi_stats, 16)
                    cmgr.add_material_lot(who, fam, 'Taris', low_stats, 6)

            self.assertTrue(cmgr.learn_specialization(daemon, vex, 'Vex', 'artifice')[0])
            self.assertTrue(cmgr.learn_specialization(daemon, vex, 'Vex', 'biochem')[0])
            ok3, msg3 = cmgr.learn_specialization(daemon, vex, 'Vex', 'armstech')
            self.assertFalse(ok3)
            self.assertIn('2/2', msg3)

            # Non-specialist vs Specialist sub-component comparison
            lyra_pre = host.wallets['Lyra']
            _, _, sub_ns = cmgr.craft_subcomponent(daemon, lyra, 'Lyra', 'emitter_matrix')
            lyra_spent = lyra_pre - host.wallets['Lyra']
            vex_pre = host.wallets['Vex']
            _, _, sub_sp = cmgr.craft_subcomponent(daemon, vex, 'Vex', 'emitter_matrix')
            vex_spent = vex_pre - host.wallets['Vex']
            self.assertEqual(lyra_spent, 60)
            self.assertEqual(vex_spent, 51)  # -15% fee
            self.assertEqual(sub_sp['quality'], min(1000, sub_ns['quality'] + 60))

            # Paid respec negative & positive
            host.wallets['Vex'] = 100
            self.assertFalse(cmgr.drop_specialization(daemon, vex, 'Vex', 'biochem')[0])
            host.wallets['Vex'] = 6000
            self.assertTrue(cmgr.drop_specialization(daemon, vex, 'Vex', 'biochem')[0])
            self.assertEqual(host.wallets['Vex'], 5500)
            self.assertTrue(cmgr.learn_specialization(daemon, vex, 'Vex', 'biochem')[0])

            # 2. BoP Work-Order Escrow: negative gates, blow-out preservation, TTL reap, online/offline delivery, BoP market lock
            self.assertTrue(cmgr.grant_catalyst('Lyra', 'star_forge_alloy', 2)[0])
            self.assertTrue(cmgr.grant_essence('Lyra', 'keen_edge', 1)[0])
            # Mismatched catalyst vs frame & bad fee rejected
            self.assertFalse(cmgr.post_work_order(daemon, lyra, 'Lyra', 'blaster', 'star_forge_alloy', 400)[0])
            self.assertFalse(cmgr.post_work_order(daemon, lyra, 'Lyra', 'lightsaber', 'star_forge_alloy', 10)[0])

            lyra_pre_wo = host.wallets['Lyra']
            ok_p, msg_p, order = cmgr.post_work_order(
                daemon, lyra, 'Lyra', 'lightsaber', 'star_forge_alloy', 450,
                essence_id='keen_edge', feat_key='toughness', custom_name='Lyra Dawnblade', now_ts=1000.0,
            )
            self.assertTrue(ok_p, msg_p)
            self.assertEqual(host.wallets['Lyra'], lyra_pre_wo - 450)
            self.assertEqual(cmgr.data['players']['lyra']['catalysts']['star_forge_alloy'], 1)

            # Negative: customer self-claim & wrong-spec claim refused
            self.assertFalse(cmgr.claim_work_order('Lyra', order['order_id'], now_ts=1001.0)[0])
            self.assertTrue(cmgr.learn_specialization(daemon, sera, 'Sera', 'armormech')[0])
            for k in ('emitter_matrix', 'focusing_chamber', 'power_core'):
                cmgr.craft_subcomponent(daemon, sera, 'Sera', k)
                cmgr.craft_subcomponent(daemon, vex, 'Vex', k)
            self.assertFalse(cmgr.claim_work_order('Sera', order['order_id'], now_ts=1002.0)[0])

            # Claim & expire TTL -> automatically reopens to 'open'
            self.assertTrue(cmgr.claim_work_order('Vex', order['order_id'], seed=12, now_ts=1005.0)[0])
            reopened = cmgr.list_work_orders(now_ts=1005.0 + 905.0)
            self.assertTrue(any(o['order_id'] == order['order_id'] and o['status'] == 'open' for o in reopened))

            # Claim & blow-out -> crafter loses 3 parts, order returns 'open' with catalyst/fee intact
            self.assertTrue(cmgr.claim_work_order('Vex', order['order_id'], seed=12, now_ts=2000.0)[0])
            for _ in range(8):
                ok_s, _, sess = cmgr.advance_synthesis_session(daemon, vex, 'Vex', 'overcharge')
                if not ok_s and sess and sess.get('outcome') in ('blowout', 'timeout'):
                    break
            open_after_blow = cmgr.list_work_orders(now_ts=2010.0)
            self.assertTrue(any(o['order_id'] == order['order_id'] for o in open_after_blow))

            # Re-craft 3 parts, claim & complete -> bound item delivered to Lyra & fee queued for Vex
            for k in ('emitter_matrix', 'focusing_chamber', 'power_core'):
                self.assertTrue(cmgr.craft_subcomponent(daemon, vex, 'Vex', k)[0])
            self.assertTrue(cmgr.claim_work_order('Vex', order['order_id'], seed=7, now_ts=2020.0)[0])
            delivered_entry = None
            for act in ('weld', 'tune', 'weld', 'finish', 'finish', 'finalize'):
                if 'vex' not in cmgr.sessions:
                    break
                ok_s, msg_s, payload = cmgr.advance_synthesis_session(daemon, vex, 'Vex', act)
                if payload and isinstance(payload, dict) and payload.get('craft_id'):
                    delivered_entry = payload
                    break
            self.assertIsNotNone(delivered_entry)
            self.assertEqual(delivered_entry['bound_to'], 'Lyra')
            self.assertIn('for Lyra', delivered_entry['maker_mark'])
            cid_bound = delivered_entry['craft_id']
            self.assertTrue(any(it.get('craftId') == cid_bound for it in host.bags['Lyra']))

            # Commissioned BoP gear cannot be listed on MARKET-1!
            self.assertTrue(daemon.vendor_mgr.rent_shelf(daemon, lyra, 'Lyra', now_ts=2100.0)[0])
            ok_cons, msg_cons = daemon.vendor_mgr.consign_item(daemon, lyra, 'Lyra', cid_bound, 500, now_ts=2101.0)
            self.assertFalse(ok_cons)
            self.assertIn('bound to lyra', msg_cons.lower())

            # Vex collects escrowed fee payout
            vex_before_collect = host.wallets['Vex']
            ok_c, msg_c = cmgr.collect_work_order_rewards(daemon, vex, 'Vex')
            self.assertTrue(ok_c, msg_c)
            self.assertEqual(host.wallets['Vex'], vex_before_collect + 450)

            # Cancellation + offline delivery collection test
            ok_p2, _, ord2 = cmgr.post_work_order(daemon, lyra, 'Lyra', 'armor', 'star_forge_alloy', 300, now_ts=2200.0)
            self.assertTrue(ok_p2)
            self.assertTrue(cmgr.cancel_work_order(daemon, lyra, 'Lyra', ord2['order_id'])[0])
            self.assertEqual(cmgr.data['players']['lyra']['catalysts']['star_forge_alloy'], 1)

            # 3. Bio-Chem & Ordnance Consumables: Tier 1 open, Tier 2 locked to Biochem, grant failure rolls back credits
            ok_t1, _, _ = cmgr.craft_consumable(daemon, lyra, 'Lyra', 'medpac')
            self.assertTrue(ok_t1)
            ok_t2_fail, msg_t2, _ = cmgr.craft_consumable(daemon, lyra, 'Lyra', 'life_support_pack')
            self.assertFalse(ok_t2_fail)
            self.assertIn('biochem', msg_t2.lower())

            vex_pre_chem = host.wallets['Vex']
            ok_t2, _, cres = cmgr.craft_consumable(daemon, vex, 'Vex', 'life_support_pack')
            self.assertTrue(ok_t2)
            self.assertEqual(cres['qty'], 3)  # Biochem specialist gets +1 yield
            self.assertEqual(host.wallets['Vex'], vex_pre_chem - 120)

            # Workbench & all ModMenuScreen submenus fit reone C++ limits
            for fn in (
                craft_mod.open_workbench_menu,
                craft_mod.open_forge_submenu,
                craft_mod.open_specializations_menu,
                craft_mod.open_work_orders_menu,
                craft_mod.open_biochem_menu,
            ):
                host.menus.clear()
                self.assertTrue(fn(daemon, 1, 'Vex', vex))
                settings_page._validate_spec(host.menus[-1][1])

    def test_sec3_forged_bank_trade_self_catalyst_bop_session_unlock_and_clawback_guards(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td), zone_id='tar_m02aa')
            vex, lyra = host.clients[0], host.clients[1]
            cmgr: craft_mod.CraftingManager = daemon.craft_mgr
            hi_stats = {'conductivity': 780, 'density': 760, 'resonance': 770, 'stability': 750}
            for fam in ('ore', 'crystal', 'techparts', 'biopolymer'):
                cmgr.add_material_lot('Vex', fam, 'Korriban', hi_stats, 16)
                cmgr.add_material_lot('Lyra', fam, 'Korriban', hi_stats, 12)
            self.assertTrue(cmgr.learn_specialization(daemon, vex, 'Vex', 'artifice')[0])
            self.assertTrue(cmgr.grant_catalyst('Vex', 'star_forge_alloy', 1)[0])

            # 1. Self-crafted raid-catalyst forge sets bound_to=Vex -> blocks Bazaar, Bank & Trade
            for k in ('emitter_matrix', 'focusing_chamber', 'power_core'):
                self.assertTrue(cmgr.craft_subcomponent(daemon, vex, 'Vex', k)[0])
            self.assertTrue(cmgr.start_synthesis_session('Vex', 'lightsaber', catalyst_id='star_forge_alloy', custom_name='Vex Bound Blade', seed=7)[0])
            bop_forge = None
            for act in ('weld', 'tune', 'weld', 'finish', 'finish', 'finalize'):
                if 'vex' not in cmgr.sessions:
                    break
                _, _, pl = cmgr.advance_synthesis_session(daemon, vex, 'Vex', act)
                if isinstance(pl, dict) and pl.get('craft_id'):
                    bop_forge = pl
                    break
            self.assertIsNotNone(bop_forge)
            self.assertEqual(bop_forge['bound_to'], 'Vex')
            self.assertFalse(econ_mod.bank_deposit(daemon, vex, 'Vex', bop_forge['craft_id'], 1)[0])
            self.assertTrue(daemon.trade_mgr.open_trade('Vex', 'Lyra')[0])
            self.assertFalse(daemon.trade_mgr.add_item(daemon, vex, 'Vex', bop_forge['craft_id'], 1)[0])
            daemon.trade_mgr.clear_player('Vex')

            # 2. Non-BoP forged item preserves full craftId + stats across Vault/Bank AND 2P Trade (+ rollback!)
            for k in ('emitter_matrix', 'focusing_chamber', 'power_core'):
                self.assertTrue(cmgr.craft_subcomponent(daemon, vex, 'Vex', k)[0])
            self.assertTrue(cmgr.start_synthesis_session('Vex', 'lightsaber', custom_name='Tradeable Master Saber', seed=8)[0])
            tradable_forge = None
            for act in ('weld', 'tune', 'weld', 'finish', 'finish', 'finalize'):
                if 'vex' not in cmgr.sessions:
                    break
                _, _, pl = cmgr.advance_synthesis_session(daemon, vex, 'Vex', act)
                if isinstance(pl, dict) and pl.get('craft_id'):
                    tradable_forge = pl
                    break
            self.assertIsNotNone(tradable_forge)
            self.assertEqual(tradable_forge['bound_to'], '')
            tr_cid = tradable_forge['craft_id']

            ok_dep, msg_dep = econ_mod.bank_deposit(daemon, vex, 'Vex', tr_cid, 1)
            self.assertTrue(ok_dep, msg_dep)
            self.assertFalse(any(it.get('craftId') == tr_cid for it in host.bags['Vex']))
            ok_wd, msg_wd = econ_mod.bank_withdraw(daemon, vex, 'Vex', tr_cid, 1)
            self.assertTrue(ok_wd, msg_wd)
            restored_bag_item = next((it for it in host.bags['Vex'] if it.get('craftId') == tr_cid), None)
            self.assertIsNotNone(restored_bag_item)
            self.assertEqual(restored_bag_item['name'], 'Tradeable Master Saber')

            # Expired Bazaar forged listing stored in Vault withdraws cleanly via bank_withdraw -> forge_item!
            ok_tk, rr_t, lbl_t, meta_t = vendors_mod._take_marketable_asset(daemon, vex, 'Vex', '1', tr_cid)
            self.assertTrue(ok_tk, lbl_t)
            self.assertTrue(daemon.vendor_mgr._store_item_in_player_vault_unlocked(daemon, 'Vex', rr_t, lbl_t, meta_t))
            ok_vwd, msg_vwd = econ_mod.bank_withdraw(daemon, vex, 'Vex', tr_cid, 1)
            self.assertTrue(ok_vwd, msg_vwd)
            self.assertIsNotNone(next((it for it in host.bags['Vex'] if it.get('craftId') == tr_cid), None))

            # TradeManager forged swap rollback on forge_item failure -> item returns to Vex + ledger owner preserved!
            online = {'vex': vex, 'lyra': lyra}
            self.assertTrue(daemon.trade_mgr.open_trade('Vex', 'Lyra')[0])
            self.assertTrue(daemon.trade_mgr.add_item(daemon, vex, 'Vex', tr_cid, 1)[0])
            self.assertTrue(daemon.trade_mgr.set_credits(daemon, lyra, 'Lyra', 100)[0])
            host.fail_next_forge = True
            self.assertTrue(daemon.trade_mgr.confirm(daemon, 'Vex', online)[0])
            ok_rb, _ = daemon.trade_mgr.confirm(daemon, 'Lyra', online)
            self.assertFalse(ok_rb)
            self.assertIsNotNone(next((it for it in host.bags['Vex'] if it.get('craftId') == tr_cid), None))
            self.assertEqual(cmgr.data['crafted_ledger'][tr_cid]['owner'], 'Vex')
            # Retry trade succeeds -> Lyra owns tr_cid cleanly!
            self.assertTrue(daemon.trade_mgr.confirm(daemon, 'Vex', online)[0])
            self.assertTrue(daemon.trade_mgr.confirm(daemon, 'Lyra', online)[0])
            self.assertIsNotNone(next((it for it in host.bags['Lyra'] if it.get('craftId') == tr_cid), None))
            self.assertEqual(cmgr.data['crafted_ledger'][tr_cid]['owner'], 'Lyra')

            # 3. Session wedge prevention: zero credits at finalize OR !craft abort / Work Order dismiss never wedges session
            for k in ('emitter_matrix', 'focusing_chamber', 'power_core'):
                self.assertTrue(cmgr.craft_subcomponent(daemon, vex, 'Vex', k)[0])
            saved_w = host.wallets['Vex']
            host.wallets['Vex'] = 0
            self.assertTrue(cmgr.start_synthesis_session('Vex', 'lightsaber', seed=9)[0])
            saw_fail_credits = False
            for act in ('weld', 'tune', 'weld', 'finish', 'finish', 'finalize'):
                if 'vex' not in cmgr.sessions:
                    break
                ok_step, msg_step, _ = cmgr.advance_synthesis_session(daemon, vex, 'Vex', act)
                if not ok_step:
                    saw_fail_credits = True
                    self.assertIn('need', msg_step.lower())
                    break
            self.assertTrue(saw_fail_credits)
            self.assertNotIn('vex', cmgr.sessions)
            host.wallets['Vex'] = saved_w

            # !craft abort / Work Order dismiss unlocks session & reopens claimed Work Order cleanly
            self.assertTrue(cmgr.grant_catalyst('Lyra', 'star_forge_alloy', 1)[0])
            ok_wo, _, ord_ab = cmgr.post_work_order(daemon, lyra, 'Lyra', 'lightsaber', 'star_forge_alloy', 350, now_ts=5000.0)
            self.assertTrue(ok_wo)
            self.assertTrue(cmgr.claim_work_order('Vex', ord_ab['order_id'], now_ts=5001.0)[0])
            self.assertTrue(craft_mod.open_synthesis_screen(daemon, 1, 'Vex', vex))
            craft_mod.handle_craft_command(daemon, 'Vex', vex, 'abort', host.clients)
            self.assertNotIn('vex', cmgr.sessions)
            self.assertTrue(any(o['order_id'] == ord_ab['order_id'] and o['status'] == 'open' for o in cmgr.list_work_orders(now_ts=5002.0)))

            # 4. collect_work_order_rewards persists BEFORE granting (save failure blocks grant & restores remainder on grant error)
            self.assertTrue(cmgr.claim_work_order('Vex', ord_ab['order_id'], seed=7, now_ts=5005.0)[0])
            for act in ('weld', 'tune', 'weld', 'finish', 'finish', 'finalize'):
                if 'vex' not in cmgr.sessions:
                    break
                cmgr.advance_synthesis_session(daemon, vex, 'Vex', act)
            self.assertEqual(cmgr.data['pending_payouts'].get('vex'), 350)
            orig_save = cmgr._save_unlocked
            grant_calls_during_save_fail = []
            orig_sandbox = daemon._sandbox_op
            def _fail_save():
                raise RuntimeError('simulated sqlite crash before grant')
            def _spy_sandbox(op, *args):
                if op == 'grant' and int(args[2]) > 0:
                    grant_calls_during_save_fail.append(args)
                return orig_sandbox(op, *args)
            cmgr._save_unlocked = _fail_save
            daemon._sandbox_op = _spy_sandbox
            ok_sf, _ = cmgr.collect_work_order_rewards(daemon, vex, 'Vex')
            cmgr._save_unlocked = orig_save
            daemon._sandbox_op = orig_sandbox
            self.assertFalse(ok_sf)
            self.assertEqual(grant_calls_during_save_fail, [])
            self.assertEqual(cmgr.data['pending_payouts'].get('vex'), 350)
            def _fail_payout(op, *args):
                if op == 'grant' and int(args[2]) > 0:
                    raise RuntimeError('simulated payout crash')
                return orig_sandbox(op, *args)
            daemon._sandbox_op = _fail_payout
            ok_col_f, _ = cmgr.collect_work_order_rewards(daemon, vex, 'Vex')
            daemon._sandbox_op = orig_sandbox
            self.assertFalse(ok_col_f)
            self.assertEqual(cmgr.data['pending_payouts'].get('vex'), 350)
            self.assertTrue(cmgr.collect_work_order_rewards(daemon, vex, 'Vex')[0])
            self.assertNotIn('vex', cmgr.data['pending_payouts'])

            # 5. craft_consumable partial-grant claws back partial granted units before refunding credits & materials
            cr_before_pg = host.wallets['Lyra']
            mats_before_pg = sum(int(l.get('qty') or 0) for l in cmgr.data['players']['lyra']['materials'])
            bags_med_before = sum(1 for it in host.bags['Lyra'] if it.get('resref') == 'g_i_medeqpmnt01')
            def _partial_grant(op, *args):
                if op == 'grant' and len(args) >= 4 and ',' in str(args[3]):
                    first_rr = str(args[3]).split(',')[0]
                    orig_sandbox('grant', args[0], 0, 0, first_rr)
                    return {'ok': True, 'items': [first_rr], 'skipped': ['short']}
                return orig_sandbox(op, *args)
            daemon._sandbox_op = _partial_grant
            ok_pg, msg_pg, _ = cmgr.craft_consumable(daemon, lyra, 'Lyra', 'medpac')
            daemon._sandbox_op = orig_sandbox
            self.assertFalse(ok_pg)
            self.assertIn('preserved', msg_pg.lower())
            self.assertEqual(host.wallets['Lyra'], cr_before_pg)
            self.assertEqual(sum(int(l.get('qty') or 0) for l in cmgr.data['players']['lyra']['materials']), mats_before_pg)
            self.assertEqual(sum(1 for it in host.bags['Lyra'] if it.get('resref') == 'g_i_medeqpmnt01'), bags_med_before)

    def test_arch1_prune_terminal_work_orders_preserves_open_and_claimed(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td))
            cmgr = daemon.craft_mgr
            t0 = 1_700_600_000.0
            with cmgr.lock:
                cmgr._load_unlocked()
                orders = [
                    {
                        'order_id': 'WO_OPEN',
                        'customer': 'Lyra',
                        'frame_key': 'lightsaber',
                        'status': 'open',
                        'created_at': t0 - 40 * 86400.0,
                    },
                    {
                        'order_id': 'WO_CLAIMED',
                        'customer': 'Lyra',
                        'crafter': 'Vex',
                        'frame_key': 'lightsaber',
                        'status': 'claimed',
                        'expires_at': t0 + 500.0,
                        'created_at': t0 - 30 * 86400.0,
                    },
                ]
                for idx in range(15):
                    orders.append({
                        'order_id': f'WO_AGED_{idx}',
                        'customer': 'Lyra',
                        'frame_key': 'lightsaber',
                        'status': 'completed',
                        'created_at': t0 - 25 * 86400.0,
                        'completed_at': t0 - 20 * 86400.0,
                    })
                for idx in range(260):
                    orders.append({
                        'order_id': f'WO_REC_{idx}',
                        'customer': 'Lyra',
                        'frame_key': 'lightsaber',
                        'status': 'cancelled',
                        'created_at': t0 - 1000.0 + idx,
                        'cancelled_at': t0 - 500.0 + idx,
                    })
                cmgr.data['work_orders'] = orders
                cmgr._save_unlocked()

            listed = cmgr.list_work_orders(include_claimed=True, now_ts=t0)
            self.assertEqual({o['order_id'] for o in listed}, {'WO_OPEN', 'WO_CLAIMED'})
            with cmgr.lock:
                cmgr._load_unlocked()
                all_wo = cmgr.data['work_orders']
            all_ids = {o['order_id'] for o in all_wo}
            self.assertIn('WO_OPEN', all_ids)
            self.assertIn('WO_CLAIMED', all_ids)
            self.assertFalse(any(oid.startswith('WO_AGED_') for oid in all_ids))
            term_left = [o for o in all_wo if o.get('status') not in ('open', 'claimed')]
            self.assertEqual(len(term_left), craft_mod.MAX_TERMINAL_WORK_ORDERS)
            self.assertIn('WO_REC_259', all_ids)
            self.assertNotIn('WO_REC_0', all_ids)


class HarvesterTests(unittest.TestCase):
    def _make_daemon(self, td: Path, *, zone_id: str = 'danm14aa', vendor_mult: float = 1.0):
        host = _CraftFakeHost()
        host.register_player('Vex', 1, credits=10000, level=14)
        host.register_player('Lyra', 2, credits=10000, level=14)
        cfg = srv_mod.SandboxServerConfig(
            zone_id=zone_id,
            galaxy_mode='combined',
            bot_count=0,
            vendor_price_multiplier=vendor_mult,
        ).clean()
        daemon = srv_mod.SandboxServerDaemon(ROOT, host, td, cfg, seed=77)
        daemon.messages = []
        daemon._say = lambda txt: daemon.messages.append(str(txt))
        daemon.craft_mgr = craft_mod.CraftingManager(td, server_seed=77, lock=daemon.shared_players_lock)
        return host, daemon

    def test_deploy_extract_fuel_collect_and_negative_gates(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            # 1) Safe hub zone strictly refuses harvester deployment without losing deed
            hub_host, hub_daemon = self._make_daemon(Path(td) / 'hub', zone_id='tar_m02aa')
            try:
                vex_hub = hub_host.clients[0]
                self.assertTrue(hub_daemon.craft_mgr.buy_harvester_deed(hub_daemon, vex_hub, 'Vex', 1)[0])
                ok_safe, msg_safe, _ = hub_daemon.craft_mgr.deploy_harvester(hub_daemon, vex_hub, 'Vex', 'ore')
                self.assertFalse(ok_safe)
                self.assertIn('safe', msg_safe.lower())
                self.assertEqual(hub_daemon.craft_mgr._ensure_crafter_unlocked('Vex')['harvester_deeds'], 1)
            finally:
                hub_daemon.shutdown()

            # 2) Frontier deployment, extraction cycles, tech-discount fuel, collection & negative gates
            host, daemon = self._make_daemon(Path(td) / 'frontier', zone_id='danm14aa')
            try:
                vex, lyra = host.clients[0], host.clients[1]
                cmgr = daemon.craft_mgr

                # Deploying without a deed fails cleanly
                ok_nodeed, msg_nd, _ = cmgr.deploy_harvester(daemon, vex, 'Vex', 'crystal')
                self.assertFalse(ok_nodeed)
                self.assertIn('no harvester deeds', msg_nd.lower())

                self.assertTrue(cmgr.buy_harvester_deed(daemon, vex, 'Vex', 3)[0])
                t0 = 1_700_000_000.0
                ok_d1, _, h1 = cmgr.deploy_harvester(daemon, vex, 'Vex', 'crystal', now_ts=t0)
                self.assertTrue(ok_d1)
                self.assertIsNotNone(h1)
                self.assertIn(h1['harvester_id'], daemon.zone_harvesters)
                self.assertTrue(any(f"craft_harv_{h1['harvester_id']}" in role for role in host.registered_interacts.values()) or any(f"craft_harv_{h1['harvester_id']}" in cmd for cmd in host.commands))

                # Invalid planet material rejected cleanly
                ok_bad_fam, msg_bf, _ = cmgr.deploy_harvester(daemon, vex, 'Vex', 'techparts', now_ts=t0 + 1.0)
                self.assertFalse(ok_bad_fam)
                self.assertIn('absent', msg_bf.lower())

                # Deploy 2nd harvester -> hitting account cap = 2 rejects 3rd cleanly
                ok_d2, _, _ = cmgr.deploy_harvester(daemon, vex, 'Vex', 'ore', now_ts=t0 + 2.0)
                self.assertTrue(ok_d2)
                # Fresh CraftingManager instance reads back persisted harvesters from SQLite WAL
                cmgr_reloaded = craft_mod.CraftingManager(Path(td) / 'frontier', server_seed=77)
                self.assertEqual(len(cmgr_reloaded.list_harvesters(owner='Vex')), 2)
                ok_d3, msg_d3, _ = cmgr.deploy_harvester(daemon, vex, 'Vex', 'biopolymer', now_ts=t0 + 3.0)
                self.assertFalse(ok_d3)
                self.assertIn('account cap', msg_d3.lower())

                # Non-owner Lyra cannot fuel, collect, or pack Vex's harvester
                self.assertFalse(cmgr.fuel_harvester(daemon, lyra, 'Lyra', h1['harvester_id'])[0])
                self.assertFalse(cmgr.collect_harvester(daemon, 'Lyra', h1['harvester_id'])[0])
                self.assertFalse(cmgr.pack_harvester(daemon, 'Lyra', h1['harvester_id'])[0])

                # ModMenuScreen menus validate strictly for both owner and bystander
                self.assertTrue(craft_mod.open_harvester_menu(daemon, 1, 'Vex', vex, h1['harvester_id']))
                self.assertTrue(craft_mod.open_harvester_menu(daemon, 2, 'Lyra', lyra, h1['harvester_id']))
                for _, mspec in host.menus[-2:]:
                    settings_page._validate_spec(mspec)

                # Tech-parts discount refuel consumes 1x techparts lot and adds 4 cycles (1 -> 5 total)
                stats_tech = {'conductivity': 700, 'density': 700, 'resonance': 700, 'stability': 700}
                self.assertTrue(cmgr.add_material_lot('Vex', 'techparts', 'Dantooine', stats_tech, qty=1)[0])
                cr_before_f = host.wallets['Vex']
                ok_f, _ = cmgr.fuel_harvester(daemon, vex, 'Vex', h1['harvester_id'], use_techparts=True, now_ts=t0 + 5.0)
                self.assertTrue(ok_f)
                self.assertEqual(cr_before_f - host.wallets['Vex'], craft_mod.harvester_fuel_cost_for(1.0, use_techparts=True))

                # Step 5 extraction cycles -> extracts epoch-stamped lots into hopper & stops on empty
                msgs = cmgr.step_harvesters(daemon, now_ts=t0 + 5 * craft_mod.HARVESTER_CYCLE_SEC + 5.0, reap_grace_sec=300.0)
                self.assertTrue(any('ran dry' in m.lower() for m in msgs))
                ok_col, msg_col = cmgr.collect_harvester(daemon, 'Vex', h1['harvester_id'])
                self.assertTrue(ok_col, msg_col)
                bag = cmgr._ensure_crafter_unlocked('Vex')['materials']
                self.assertTrue(any(l['family'] == 'crystal' and l['planet'] == 'Dantooine' for l in bag))

                # Pack harvester reclaims deed & removes spawned placeable
                deeds_before_pack = cmgr._ensure_crafter_unlocked('Vex')['harvester_deeds']
                ok_pk, _ = cmgr.pack_harvester(daemon, 'Vex', h1['harvester_id'])
                self.assertTrue(ok_pk)
                self.assertEqual(cmgr._ensure_crafter_unlocked('Vex')['harvester_deeds'], deeds_before_pack + 1)
                self.assertNotIn(h1['harvester_id'], daemon.zone_harvesters)
                self.assertTrue(any(f"remove_object " in c for c in host.commands))
            finally:
                daemon.shutdown()

    def test_dry_auto_reap_vault_overflow_shard_cap_and_concurrency(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td), zone_id='danm14aa')
            try:
                vex = host.clients[0]
                cmgr = daemon.craft_mgr
                t0 = 1_700_100_000.0

                # Concurrent buy + deploy respects MAX_HARVESTERS_PER_ACCOUNT = 2 cleanly
                self.assertTrue(cmgr.buy_harvester_deed(daemon, vex, 'Vex', 4)[0])
                with ThreadPoolExecutor(max_workers=4) as pool:
                    res = list(pool.map(lambda idx: cmgr.deploy_harvester(daemon, vex, 'Vex', 'crystal', now_ts=t0 + idx), range(4)))
                self.assertEqual(sum(1 for ok, _, _ in res if ok), craft_mod.MAX_HARVESTERS_PER_ACCOUNT)

                # Fill crafting bag to MAX_MATERIAL_LOTS = 30 with unrelated ore lots -> collect preserves hopper lots cleanly!
                for idx in range(craft_mod.MAX_MATERIAL_LOTS):
                    stats_u = {'conductivity': 10 + idx * 30, 'density': 500, 'resonance': 500, 'stability': 500}
                    cmgr.add_material_lot('Vex', 'ore', f'Planet{idx}', stats_u, qty=1)
                cmgr.step_harvesters(daemon, now_ts=t0 + craft_mod.HARVESTER_CYCLE_SEC + 10.0, reap_grace_sec=300.0)
                ok_full, msg_full = cmgr.collect_harvester(daemon, 'Vex')
                self.assertFalse(ok_full)
                self.assertIn('preserved', msg_full.lower())

                # Dry-fuel auto-reap returns deeds + moves ALL hopper lots to harvester_vault without loss
                reap_msgs = cmgr.step_harvesters(daemon, now_ts=t0 + craft_mod.HARVESTER_CYCLE_SEC + 400.0, reap_grace_sec=300.0)
                self.assertTrue(any('reaped' in m.lower() for m in reap_msgs))
                self.assertEqual(len(cmgr.list_harvesters(owner='Vex')), 0)
                self.assertGreaterEqual(len(cmgr.data['harvester_vault'].get('vex') or ()), 1)
                self.assertEqual(cmgr._ensure_crafter_unlocked('Vex')['harvester_deeds'], 4)

                # Free 1 bag slot -> collect recovers vaulted lots cleanly
                with cmgr.lock:
                    cmgr._load_unlocked()
                    cmgr._ensure_crafter_unlocked('Vex')['materials'].pop(0)
                    cmgr._save_unlocked()
                ok_recov, _ = cmgr.collect_harvester(daemon, 'Vex')
                self.assertTrue(ok_recov)
                self.assertEqual(len(cmgr.data['harvester_vault'].get('vex') or ()), 0)

                # Shard cap = 12 enforced across multiple accounts cleanly
                for a_idx in range(7):
                    aname = f'Miner{a_idx}'
                    host.register_player(aname, 20 + a_idx, credits=5000, level=10)
                    g_a = next(c for c in host.clients if c['name'] == aname)
                    self.assertTrue(cmgr.buy_harvester_deed(daemon, g_a, aname, 2)[0])
                    for j in range(2):
                        ok_s, msg_s, _ = cmgr.deploy_harvester(
                            daemon, g_a, aname, 'crystal',
                            now_ts=t0 + 1000.0 + a_idx * 5 + j,
                            pos=(30.0 + a_idx * 10.0, 30.0 + j * 10.0, 0.0),
                        )
                        if len(cmgr.list_harvesters(zone_id='danm14aa')) >= craft_mod.MAX_HARVESTERS_PER_SHARD and not ok_s:
                            self.assertIn('shard cap', msg_s.lower())
                self.assertEqual(len(cmgr.list_harvesters(zone_id='danm14aa')), craft_mod.MAX_HARVESTERS_PER_SHARD)

                # Anti-arbitrage sweep 0.25x..5.0x passes with zero economic issues
                audit = audit_mod.run_balance_audit()
                self.assertEqual(audit['econ_issues'], [])
                self.assertTrue(audit['all_envelopes_passed'], audit['findings'])
            finally:
                daemon.shutdown()


if __name__ == '__main__':
    unittest.main()
