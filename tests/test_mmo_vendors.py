from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
import json
import math
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest

from kotor_player2 import (
    mmo_economy as econ_mod,
    mmo_vendors as vendors_mod,
    sandbox_server as srv_mod,
    settings_page,
)

ROOT = Path(__file__).resolve().parents[1]


class _VendorFakeHost:
    def __init__(self, *, nearby_creatures=None):
        self.commands: list[str] = []
        self.menus: list[tuple[str, dict]] = []
        self.clients: list[dict] = []
        self.wallets: dict[str, int] = {}
        self.bags: dict[str, list[dict]] = {}
        self.legends: list[dict] = []
        self.registered_interacts: dict[int, str] = {}
        self.removed_ids: list[int] = []
        self.moved_calls: list[tuple[int, float, float, float]] = []
        self.nearby_extra: list[dict] = list(nearby_creatures or [])
        self.chat_inbox: list[str] = []
        self.vendor_receipts = {}
        self.fail_next_grant_credits = False
        self.fail_next_grant_items = False
        self.skip_grant_resrefs: set[str] = set()
        self.next_id = 400
        self._lock = threading.RLock()

    def register_player(self, name: str, cid: int, *, credits: int = 2000, level: int = 8, items=None):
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
            if s.startswith('coopchat'):
                lines = list(self.chat_inbox)
                self.chat_inbox.clear()
                return {'ok': True, 'output': lines}
            if not s.startswith('coopsandbox '):
                return {'ok': True, 'output': []}
            parts = s.split()
            op = parts[1] if len(parts) > 1 else ''
            if op == 'spawn':
                tpl = str(parts[2]).lower()
                px, py, pz = float(parts[3]), float(parts[4]), float(parts[5])
                self.next_id += 1
                entry = {
                    'id': self.next_id,
                    'tag': tpl,
                    'tpl': tpl,
                    'name': tpl,
                    'type': 'creature',
                    'x': px,
                    'y': py,
                    'z': pz,
                    'pos': [px, py, pz],
                    'position': [px, py, pz],
                }
                self.legends.append(entry)
                return {
                    'ok': True,
                    'output': [json.dumps({'ok': True, 'id': self.next_id, 'tpl': tpl, 'hp': 50, 'maxhp': 50, 'x': px, 'y': py, 'z': pz})],
                }
            if op == 'interact_register':
                oid, role = int(parts[2]), parts[3]
                self.registered_interacts[oid] = role
                return {'ok': True, 'output': [json.dumps({'ok': True, 'id': oid, 'role': role})]}
            if op == 'remove_object':
                oid = int(parts[2])
                self.removed_ids.append(oid)
                self.registered_interacts.pop(oid, None)
                self.legends = [x for x in self.legends if int(x.get('id') or 0) != oid]
                return {'ok': True, 'output': [json.dumps({'ok': True, 'removed': True, 'id': oid})]}
            if op == 'move' and len(parts) >= 6:
                try:
                    oid = int(parts[2])
                    self.moved_calls.append((oid, float(parts[3]), float(parts[4]), float(parts[5])))
                except ValueError:
                    pass
                return {'ok': True, 'output': [json.dumps({'ok': True})]}
            if op == 'send_menu':
                spec = json.loads(base64.b64decode(parts[3]).decode('utf-8'))
                self.menus.append((parts[2], spec))
                return {'ok': True, 'output': [json.dumps({'ok': True})]}
            if op == 'chat_poll':
                lines = list(self.chat_inbox)
                self.chat_inbox.clear()
                return {'ok': True, 'output': [json.dumps({'ok': True, 'messages': lines})]}
            if op == 'forge_item':
                c = self._find_client(parts[2])
                if not c:
                    raise RuntimeError('no such player')
                pn = c['name']
                spec = json.loads(base64.b64decode(parts[3]).decode('utf-8'))
                self.bags[pn].append({
                    'resref': str(spec.get('resref') or '').lower(),
                    'name': str(spec.get('name') or spec.get('resref') or ''),
                    'craftId': str(spec.get('craft_id') or ''),
                    'makerMark': str(spec.get('maker_mark') or ''),
                    'stack': 1,
                    'equipped': False,
                    'slot': 255,
                })
                return {'ok': True, 'output': [json.dumps({'ok': True})]}
            if op == 'vault_export':
                pn = parts[2]
                data = json.dumps([self.wallets[pn], self.bags[pn]]).encode()
                record = dict(name=pn, token='123', b64=base64.b64encode(data).decode())
                return dict(ok=True, output=[json.dumps(dict(ok=True, players=[record]))])
            if op == 'inventory':
                c = self._find_client(parts[2])
                if not c:
                    raise RuntimeError('no such player')
                pn = c['name']
                result = dict(ok=True, guest=pn, credits=self.wallets[pn], items=list(self.bags[pn]))
                if parts[3:] == ['vendor']:
                    result['clientId'] = c['id']
                    result['vendorCredits'] = self.vendor_receipts.get(pn, {})
                return {'ok': True, 'output': [json.dumps(result)]}
            if op == 'vendor_credits':
                _, _, target, name, prior, key, expected, delta = parts
                last = self.vendor_receipts.get(name, {})
                if self._find_client(target)['name'] != name or prior != last.get('id', '-'):
                    raise RuntimeError('stale vendor operation')
                expected, delta = int(expected), int(delta)
                applied = (not self.fail_next_grant_credits and self.wallets[name] == expected
                           and 0 <= expected + delta <= 10_000_000)
                self.fail_next_grant_credits = False
                if applied:
                    self.wallets[name] += delta
                receipt = dict(id=key, previous=prior, expected=expected, delta=delta, applied=applied)
                self.vendor_receipts[name] = receipt
                return dict(ok=True, output=[json.dumps(dict(ok=True, guest=name, clientId=int(target), vendorCredits=receipt))])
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
                if csv_items not in ('', '-') and self.fail_next_grant_items:
                    self.fail_next_grant_items = False
                    raise RuntimeError('simulated item grant failure')
                if cr_delta != 0:
                    self.wallets[pn] = max(0, self.wallets[pn] + cr_delta)
                    c['guest']['credits'] = self.wallets[pn]
                added, skipped = [], []
                if csv_items not in ('', '-'):
                    for rr in [x.strip().lower() for x in csv_items.split(',') if x.strip()]:
                        if rr in self.skip_grant_resrefs:
                            skipped.append(rr)
                            continue
                        self.bags[pn].append({'resref': rr, 'name': rr, 'stack': 1, 'equipped': False, 'slot': 255})
                        added.append(rr)
                return {'ok': True, 'output': [json.dumps({'ok': True, 'guest': pn, 'credits': self.wallets[pn], 'items': added, 'skipped': skipped})]}
            if op == 'take_item':
                c = self._find_client(parts[2])
                if not c:
                    raise RuntimeError('no such player')
                pn = c['name']
                rr = parts[3].strip().lower()
                qty = int(parts[4]) if len(parts) > 4 else 1
                cid_req = parts[5].strip() if len(parts) > 5 else ''
                if cid_req:
                    removed = 0
                    new_bag = []
                    for it in self.bags[pn]:
                        if removed < qty and not it.get('equipped') and str(it.get('craftId') or '').strip() == cid_req:
                            removed += 1
                        else:
                            new_bag.append(it)
                    if removed < qty:
                        raise RuntimeError(f'insufficient craftId {cid_req}')
                    self.bags[pn] = new_bag
                    return {'ok': True, 'output': [json.dumps({'ok': True, 'removed': removed})]}
                have = sum(
                    int(it.get('stack') or 1)
                    for it in self.bags[pn]
                    if not it.get('equipped') and not str(it.get('craftId') or '').strip() and it['resref'] == rr
                )
                if have < qty:
                    raise RuntimeError(f'insufficient {rr}')
                rem = qty
                new_bag = []
                for it in self.bags[pn]:
                    if rem > 0 and not it.get('equipped') and not str(it.get('craftId') or '').strip() and it['resref'] == rr:
                        st = int(it.get('stack') or 1)
                        take = min(st, rem)
                        rem -= take
                        if take < st:
                            it = dict(it)
                            it['stack'] = st - take
                            new_bag.append(it)
                    else:
                        new_bag.append(it)
                self.bags[pn] = new_bag
                return {'ok': True, 'output': [json.dumps({'ok': True, 'removed': qty})]}
            return {'ok': True, 'output': [json.dumps({'ok': True})]}

    def state(self, what):
        with self._lock:
            if what == 'netstatus':
                return {'clients': list(self.clients), 'legends': list(self.legends)}
            if str(what).startswith('dumpstate'):
                return {
                    'module': 'manm26aa',
                    'screen': 'in_game',
                    'paused': False,
                    'leader': 1,
                    'leaderPos': [10.0, 10.0, 0.0],
                    'nearby': list(self.legends) + list(self.nearby_extra),
                }
            if str(what).startswith('cooplegend '):
                spec = json.loads(base64.b64decode(str(what).split(' ', 1)[1]).decode('utf-8'))
                existing = next((x for x in self.legends if x.get('tag') == spec['tag']), None)
                if existing:
                    return dict(existing, duplicate=True)
                self.next_id += 1
                entry = {
                    'id': self.next_id,
                    'tag': spec['tag'],
                    'name': spec['name'],
                    'type': 'creature',
                    'pos': [11.0, 11.0, 0.0],
                    'position': [11.0, 11.0, 0.0],
                    'talkRequests': 0,
                }
                self.legends.append(entry)
                return dict(entry)
            return {}


class MmoVendorsTests(unittest.TestCase):
    def _make_daemon(self, td: Path, *, zone_id: str = 'tar_m02aa', vendor_mult: float = 1.0, nearby_creatures=None):
        host = _VendorFakeHost(nearby_creatures=nearby_creatures)
        host.register_player('Revan', 1, credits=5000, level=10)
        host.register_player('Bastila', 2, credits=5000, level=10)
        host.register_player('Carth', 3, credits=5000, level=10)
        cfg = srv_mod.SandboxServerConfig(
            zone_id=zone_id,
            galaxy_mode='combined',
            bot_count=0,
            vendor_price_multiplier=vendor_mult,
        ).clean()
        daemon = srv_mod.SandboxServerDaemon(ROOT, host, td, cfg, seed=11)
        daemon._say = lambda _txt: None
        return host, daemon

    def test_market1_consignment_shelf_ledger_player_buy_and_in_person_payout(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td), zone_id='tar_m02aa')
            revan, bastila = host.clients[0], host.clients[1]
            t0 = 1_700_000_000.0

            # Give Revan an unequipped blaster pistol + metadata-rich crafted vibroblade
            host.bags['Revan'].append({
                'resref': 'g_w_blstrpstl001',
                'name': 'Blaster Pistol',
                'stack': 1,
                'equipped': False,
                'metadata': {'overclock': 2, 'makers_mark': 'Revan'},
            })

            # Cannot consign without renting shelf first
            ok, msg = daemon.vendor_mgr.consign_item(daemon, revan, 'Revan', 'g_w_blstrpstl001', 300, now_ts=t0)
            self.assertFalse(ok)
            self.assertIn('rent shelf', msg.lower())

            # Rent shelf (-100 cr) and consign item (price=400)
            ok, msg = daemon.vendor_mgr.rent_shelf(daemon, revan, 'Revan', now_ts=t0)
            self.assertTrue(ok, msg)
            self.assertEqual(host.wallets['Revan'], 4900)

            ok, msg = daemon.vendor_mgr.consign_item(daemon, revan, 'Revan', 'g_w_blstrpstl001', 400, now_ts=t0 + 10)
            self.assertTrue(ok, msg)
            stock = daemon.vendor_mgr.browse_vendor_stock('hub_tar_m02aa')
            self.assertEqual(len(stock), 1)
            lid = stock[0]['listing_id']
            self.assertIn('+2', stock[0]['name'])
            self.assertIn('[Revan]', stock[0]['name'])
            self.assertFalse(any(it['resref'] == 'g_w_blstrpstl001' and not it['equipped'] for it in host.bags['Revan']))

            # Negative: owner cannot buy own listing
            ok, msg = daemon.vendor_mgr.buy_from_vendor(daemon, revan, 'Revan', lid, now_ts=t0 + 20)
            self.assertFalse(ok)
            self.assertIn('own listing', msg.lower())

            # Bastila buys listing -> 400 cr debited, item delivered, 5% commission (20 cr) -> 380 cr queued
            ok, msg = daemon.vendor_mgr.buy_from_vendor(daemon, bastila, 'Bastila', lid, now_ts=t0 + 30)
            self.assertTrue(ok, msg)
            self.assertEqual(host.wallets['Bastila'], 4600)
            self.assertTrue(any(it['resref'] == 'g_w_blstrpstl001' for it in host.bags['Bastila']))
            self.assertEqual(daemon.vendor_mgr.browse_vendor_stock('hub_tar_m02aa'), [])

            # Revan checks ledger and collects +380 cr in person
            ledger = daemon.vendor_mgr.get_owner_ledger('Revan', vendor_id='hub_tar_m02aa')
            self.assertEqual(ledger['accrued_credits'], 380)
            self.assertEqual(ledger['listings'][0]['status'], 'sold_player')
            self.assertEqual(ledger['listings'][0]['buyer_label'], 'Bastila (Player)')

            # Non-owner cannot collect Revan's earnings
            ok, _ = daemon.vendor_mgr.collect_earnings(daemon, bastila, 'Bastila', vendor_id='hub_tar_m02aa')
            self.assertFalse(ok)

            # Simulated grant failure preserves accrued_credits atomically
            host.fail_next_grant_credits = True
            ok, msg = daemon.vendor_mgr.collect_earnings(daemon, revan, 'Revan', vendor_id='hub_tar_m02aa')
            self.assertFalse(ok)
            self.assertEqual(daemon.vendor_mgr.get_owner_ledger('Revan', vendor_id='hub_tar_m02aa')['accrued_credits'], 380)
            self.assertEqual(host.wallets['Revan'], 4900)

            ok, msg = daemon.vendor_mgr.collect_earnings(daemon, revan, 'Revan', vendor_id='hub_tar_m02aa')
            self.assertTrue(ok, msg)
            self.assertEqual(host.wallets['Revan'], 5280)
            self.assertEqual(daemon.vendor_mgr.get_owner_ledger('Revan', vendor_id='hub_tar_m02aa')['accrued_credits'], 0)

    def test_npc_buyer_anti_arbitrage_property_sweep_and_shared_daily_cap(self):
        # 1. Exhaustive mathematical sweep across ALL K1+K2 catalog items + Kolto crystals & ALL preset multipliers
        for mult in (0.25, 0.5, 0.75, 1.0, 1.25, 2.0, 5.0):
            for gid, catalog in (('k1', econ_mod.K1_CATALOG), ('k2', econ_mod.K2_CATALOG)):
                for item in catalog:
                    live_buy = econ_mod.buy_price_for(item, price_multiplier=mult)
                    bid = vendors_mod.max_npc_bid(item.resref, game_id=gid, price_multiplier=mult)
                    self.assertGreater(bid, 0, (gid, item.resref, mult))
                    self.assertLess(bid, live_buy, (gid, item.resref, mult, bid, live_buy))
                    net = bid - vendors_mod.commission_for(bid, 5)
                    self.assertLess(net, live_buy, (gid, item.resref, mult))
            for crys in econ_mod.KOLTO_STARTER_CRYSTALS:
                crys_bid = vendors_mod.max_npc_bid(crys, price_multiplier=mult)
                med_bid = vendors_mod.max_npc_bid('g_i_medeqpmnt04', price_multiplier=mult)
                self.assertLess(crys_bid + med_bid, 200, (crys, mult, crys_bid, med_bid))

        # 2. Live NPC buyer tick enforces player-first window, price cap & SHARED daily cap across shelves + personal vendors
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td), zone_id='manm26aa')
            daemon.config.vendor_npc_buyer_window_sec = 1800
            daemon.config.vendor_npc_daily_cap_items = 2
            daemon.config.vendor_npc_daily_cap_credits = 5000
            revan = host.clients[0]
            t0 = 1_700_100_000.0

            self.assertTrue(daemon.vendor_mgr.rent_shelf(daemon, revan, 'Revan', now_ts=t0)[0])
            self.assertTrue(daemon.vendor_mgr.buy_vendor_deed(daemon, revan, 'Revan', style='merchant', shop_name='Revan Stash', now_ts=t0)[0])
            self.assertTrue(daemon.vendor_mgr.deploy_vendor(daemon, revan, 'Revan', 'v0001', 'stronghold', hook_index=1, now_ts=t0)[0])

            for rr in ('g_w_vbroswrd01', 'g_w_vbroswrd01', 'g_w_blstrpstl001', 'g_i_medeqpmnt01'):
                host.bags['Revan'].append({'resref': rr, 'name': rr, 'stack': 1, 'equipped': False})

            # L0001: fairly priced on shelf (vibro live buy=150 -> max_npc_bid=120)
            self.assertTrue(daemon.vendor_mgr.consign_item(daemon, revan, 'Revan', 'g_w_vbroswrd01', 110, now_ts=t0)[0])
            # L0002: overpriced on shelf (150 >= max_npc_bid=120 -> NPC refuses!)
            self.assertTrue(daemon.vendor_mgr.consign_item(daemon, revan, 'Revan', 'g_w_vbroswrd01', 150, now_ts=t0)[0])
            # L0003 & L0004: two fairly priced items on Stronghold Vendor NPC
            self.assertTrue(daemon.vendor_mgr.stock_vendor_item(daemon, revan, 'Revan', 'v0001', 'g_w_blstrpstl001', 100, now_ts=t0)[0])
            self.assertTrue(daemon.vendor_mgr.stock_vendor_item(daemon, revan, 'Revan', 'v0001', 'g_i_medeqpmnt01', 25, now_ts=t0)[0])

            # Inside 1800s window -> 0 NPC purchases
            self.assertEqual(daemon.vendor_mgr.tick_npc_buyers(daemon, now_ts=t0 + 600), [])

            # After 1800s window -> buys L0001 (shelf) and L0003 (v0001), skips overpriced L0002, and hits daily cap=2 before L0004!
            buys = daemon.vendor_mgr.tick_npc_buyers(daemon, now_ts=t0 + 1900)
            self.assertEqual([b['listing_id'] for b in buys], ['L0001', 'L0003'])
            self.assertIn('(NPC)', buys[0]['buyer_label'])
            # L0002 and L0004 stay listed
            self.assertEqual(len(daemon.vendor_mgr.browse_vendor_stock('hub_manm26aa')), 1)
            self.assertEqual(len(daemon.vendor_mgr.browse_vendor_stock('v0001')), 1)

    def test_market2_player_vendor_deeds_stalls_reap_and_menus(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td), zone_id='manm26aa')
            revan, bastila, carth = host.clients[0], host.clients[1], host.clients[2]
            t0 = 1_700_200_000.0

            # Buy 2 deeds (cap=2 -> 3rd fails)
            self.assertTrue(daemon.vendor_mgr.buy_vendor_deed(daemon, revan, 'Revan', style='armorer', shop_name='Revan Forge', now_ts=t0)[0])
            self.assertTrue(daemon.vendor_mgr.buy_vendor_deed(daemon, revan, 'Revan', style='droid', shop_name='Revan Vault Droid', now_ts=t0)[0])
            ok, msg = daemon.vendor_mgr.buy_vendor_deed(daemon, revan, 'Revan', style='merchant', shop_name='Too Many', now_ts=t0)
            self.assertFalse(ok)
            self.assertIn('max 2', msg.lower())

            # Deploy v0001 onto Bazaar Pad #1 -> spawns cooplegend & registers pv_v0001
            ok, msg = daemon.vendor_mgr.deploy_vendor(daemon, revan, 'Revan', 'v0001', 'stall', pad_index=1, now_ts=t0)
            self.assertTrue(ok, msg)
            self.assertIn('v0001', daemon.zone_player_vendors)
            npc_id = int(daemon.zone_player_vendors['v0001']['id'])
            self.assertEqual(host.registered_interacts.get(npc_id), 'pv_v0001')

            # Revan cannot rent a 2nd public bazaar stall; deploys v0002 onto Stronghold Shop Hook #3 (0 pads used)
            ok, _ = daemon.vendor_mgr.deploy_vendor(daemon, revan, 'Revan', 'v0002', 'stall', pad_index=2, now_ts=t0)
            self.assertFalse(ok)
            ok, _ = daemon.vendor_mgr.deploy_vendor(daemon, revan, 'Revan', 'v0002', 'stronghold', hook_index=3, now_ts=t0)
            self.assertTrue(ok)

            # Bastila cannot steal occupied Pad #1, can rent Pad #2 cleanly
            self.assertTrue(daemon.vendor_mgr.buy_vendor_deed(daemon, bastila, 'Bastila', style='twilek', shop_name='Bastila Silks', now_ts=t0)[0])
            ok, _ = daemon.vendor_mgr.deploy_vendor(daemon, bastila, 'Bastila', 'v0003', 'stall', pad_index=1, now_ts=t0)
            self.assertFalse(ok)
            self.assertTrue(daemon.vendor_mgr.deploy_vendor(daemon, bastila, 'Bastila', 'v0003', 'stall', pad_index=2, now_ts=t0)[0])

            # Stock 2 items on v0001, Carth buys 1 via player-vendor flow, leaving 1 unsold + accrued net credits
            host.bags['Revan'].append({'resref': 'g_w_lghtsbr01', 'name': 'Lightsaber', 'stack': 1, 'equipped': False})
            host.bags['Revan'].append({'resref': 'g_a_jedirobe01', 'name': 'Jedi Robe', 'stack': 1, 'equipped': False})
            self.assertTrue(daemon.vendor_mgr.stock_vendor_item(daemon, revan, 'Revan', 'v0001', 'g_w_lghtsbr01', 1000, now_ts=t0)[0])
            self.assertTrue(daemon.vendor_mgr.stock_vendor_item(daemon, revan, 'Revan', 'v0001', 'g_a_jedirobe01', 800, now_ts=t0)[0])

            # Non-owner Carth blocked from stocking or collecting; buys Lightsaber cleanly
            self.assertFalse(daemon.vendor_mgr.stock_vendor_item(daemon, carth, 'Carth', 'v0001', 'g_w_vbroswrd01', 100, now_ts=t0)[0])
            ok, msg = daemon.vendor_mgr.buy_from_vendor(daemon, carth, 'Carth', 'L0001', expected_vendor_id='v0001', now_ts=t0 + 10)
            self.assertTrue(ok, msg)

            # Validate EVERY generated ModMenuScreen against ModMenuModel hard bounds!
            for fn in (
                lambda: vendors_mod.open_consignment_vendor_menu(daemon, 1, 'Revan', revan),
                lambda: vendors_mod.open_vendor_browse_menu(daemon, 1, 'Carth', carth, vendor_id='v0001', is_player_vendor=True),
                lambda: vendors_mod.open_vendor_consign_picker_menu(daemon, 1, 'Revan', revan, vendor_id='v0001', is_player_vendor=True),
                lambda: vendors_mod.open_vendor_ledger_menu(daemon, 1, 'Revan', revan, vendor_id='v0001', is_player_vendor=True),
                lambda: vendors_mod.open_player_vendor_menu(daemon, 1, 'Revan', revan, vendor_id='v0001'),
                lambda: vendors_mod.open_player_vendor_menu(daemon, 3, 'Carth', carth, vendor_id='v0001'),
                lambda: vendors_mod.open_bazaar_directory_menu(daemon, 3, 'Carth', carth),
            ):
                self.assertTrue(fn())
                settings_page._validate_spec(host.menus[-1][1])

            # Advance time past lease (7d) + grace (48h) -> reaps v0001 & v0003, removes NPCs, returns robe & +950 cr to Revan's Vault!
            exp_t = t0 + vendors_mod.BAZAAR_STALL_LEASE_SEC + vendors_mod.STALL_GRACE_SEC + 10.0
            reaped = daemon.vendor_mgr.reap_expired_stalls(daemon, now_ts=exp_t)
            self.assertEqual(len(reaped), 2)
            self.assertIn(npc_id, host.removed_ids)
            self.assertNotIn('v0001', daemon.zone_player_vendors)
            prec_revan = daemon._ensure_player('Revan', refresh_from_disk=True)
            self.assertEqual(int(prec_revan.get('bank_credits') or 0), 950)
            self.assertTrue(any(it['resref'] == 'g_a_jedirobe01' for it in prec_revan.get('bank_items') or ()))

            # Pad #1 is now free for Carth to lease!
            self.assertTrue(daemon.vendor_mgr.buy_vendor_deed(daemon, carth, 'Carth', style='smuggler', shop_name='Carth Deals', now_ts=exp_t)[0])
            ok, msg = daemon.vendor_mgr.deploy_vendor(daemon, carth, 'Carth', 'v0004', 'stall', pad_index=1, now_ts=exp_t)
            self.assertTrue(ok, msg)

    def test_12_thread_concurrency_races_and_negative_inputs(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td), zone_id='tar_m02aa')
            revan, bastila = host.clients[0], host.clients[1]
            t0 = 1_700_300_000.0

            # Negative inputs: BoP item, equipped item, NaN / <=0 / huge prices
            host.bags['Revan'].append({'resref': 'g_w_lghtsbr06', 'name': 'Raid Saber', 'stack': 1, 'equipped': False})
            host.bags['Revan'].append({'resref': 'g_i_medeqpmnt01', 'name': 'Medpac', 'stack': 1, 'equipped': False})
            self.assertTrue(daemon.vendor_mgr.rent_shelf(daemon, revan, 'Revan', now_ts=t0)[0])
            self.assertFalse(daemon.vendor_mgr.consign_item(daemon, revan, 'Revan', 'g_w_lghtsbr06', 100, now_ts=t0)[0])
            self.assertFalse(daemon.vendor_mgr.consign_item(daemon, revan, 'Revan', 'g_w_vbroswrd01', 100, now_ts=t0)[0])
            for bad_p in (0, -10, 'NaN', 'inf', 1_000_001, True):
                self.assertFalse(daemon.vendor_mgr.consign_item(daemon, revan, 'Revan', 'g_i_medeqpmnt01', bad_p, now_ts=t0)[0])

            # Consign valid item & race 12 buyers on it -> strictly 1 winner!
            self.assertTrue(daemon.vendor_mgr.consign_item(daemon, revan, 'Revan', 'g_i_medeqpmnt01', 100, now_ts=t0)[0])
            for i in range(4, 16):
                host.register_player(f'Buyer{i}', i, credits=2000, level=5)

            with ThreadPoolExecutor(max_workers=12) as pool:
                buy_results = list(
                    pool.map(
                        lambda c: daemon.vendor_mgr.buy_from_vendor(daemon, c, c['name'], 'L0001', now_ts=t0 + 5),
                        host.clients[1:13],
                    )
                )
            self.assertEqual(sum(1 for ok, _ in buy_results if ok), 1)

            # 12-thread race on collect_earnings -> strictly 1 payout of +95 cr!
            wallet_before = host.wallets['Revan']
            with ThreadPoolExecutor(max_workers=12) as pool:
                pay_results = list(
                    pool.map(
                        lambda _i: daemon.vendor_mgr.collect_earnings(daemon, revan, 'Revan', vendor_id='hub_tar_m02aa'),
                        range(12),
                    )
                )
            self.assertEqual(sum(1 for ok, _ in pay_results if ok), 1)
            self.assertEqual(host.wallets['Revan'], wallet_before + 95)

            # 12-thread race to rent Bazaar Pad #1 -> strictly 1 winner!
            deeds = []
            for idx in range(4, 14):
                c = host.clients[idx]
                ok, _ = daemon.vendor_mgr.buy_vendor_deed(daemon, c, c['name'], style='merchant', shop_name=f'Shop {idx}', now_ts=t0)
                self.assertTrue(ok)
                deeds.append((c, f'v{idx - 3:04d}'))
            with ThreadPoolExecutor(max_workers=10) as pool:
                pad_results = list(
                    pool.map(
                        lambda pair: daemon.vendor_mgr.deploy_vendor(
                            daemon, pair[0], pair[0]['name'], pair[1], 'stall', pad_index=1, now_ts=t0
                        ),
                        deeds,
                    )
                )
            self.assertEqual(sum(1 for ok, _ in pad_results if ok), 1)

    def test_vanilla_merchant_binding_avoids_extra_npc_spawn(self):
        with tempfile.TemporaryDirectory() as td:
            van_kebla = {
                'id': 9123,
                'type': 'creature',
                'name': 'Kebla Yurt',
                'tag': 'tar_kebla',
                'tpl': 'tar02_kebla',
                'hostile': False,
                'dead': False,
                'pos': [14.0, 8.0, 0.0],
            }
            host, daemon = self._make_daemon(Path(td), zone_id='tar_m02aa', nearby_creatures=[van_kebla])
            res = vendors_mod.sync_zone_vendors(daemon, base_pt=(10.0, 10.0, 0.0), nearby=[van_kebla])
            cons = res['consignment']
            self.assertIsNotNone(cons)
            self.assertEqual(cons['id'], 9123)
            self.assertTrue(cons['vanilla_bound'])
            self.assertEqual(host.registered_interacts.get(9123), 'vc_tar_m02aa')
            self.assertEqual(host.legends, [])

    def test_sec3_case_insensitive_collect_earnings_and_locked_display_reads(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td), zone_id='tar_m02aa')
            revan, bastila = host.clients[0], host.clients[1]
            t0 = 1_700_400_000.0
            self.assertTrue(daemon.vendor_mgr.buy_vendor_deed(daemon, revan, 'Revan', style='merchant', shop_name='Revan Gear', now_ts=t0)[0])
            self.assertTrue(daemon.vendor_mgr.deploy_vendor(daemon, revan, 'Revan', 'v0001', 'stall', pad_index=1, now_ts=t0)[0])
            host.bags['Revan'].append({'resref': 'g_i_medeqpmnt01', 'name': 'Medpac', 'stack': 1, 'equipped': False})
            self.assertTrue(daemon.vendor_mgr.stock_vendor_item(daemon, revan, 'Revan', 'v0001', 'g_i_medeqpmnt01', 200, now_ts=t0)[0])
            self.assertTrue(daemon.vendor_mgr.buy_from_vendor(daemon, bastila, 'Bastila', 'L0001', now_ts=t0 + 2)[0])

            # Case-insensitive player_vendor ID ('V0001' -> 'v0001') collects cleanly
            w_before = host.wallets['Revan']
            ok_col, msg_col = daemon.vendor_mgr.collect_earnings(daemon, revan, 'Revan', vendor_id='V0001', now_ts=t0 + 5)
            self.assertTrue(ok_col, msg_col)
            self.assertEqual(host.wallets['Revan'], w_before + 190)

            # Concurrent display menu reads + sync_zone_vendors alongside mutations raise zero lock errors
            errors = []

            def _reader(i: int):
                try:
                    vendors_mod.open_player_vendor_menu(daemon, 1, 'Revan', revan, vendor_id='v0001')
                    vendors_mod.open_consignment_vendor_menu(daemon, 1, 'Revan', revan, vendor_id='hub_tar_m02aa')
                    vendors_mod.open_vendor_browse_menu(daemon, 2, 'Bastila', bastila, vendor_id='v0001', is_player_vendor=True)
                    vendors_mod.sync_zone_vendors(daemon, base_pt=(10.0, 10.0, 0.0), nearby=[])
                except Exception as exc:
                    errors.append(exc)

            with ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(_reader, range(16)))
            self.assertEqual(errors, [])

    def test_arch1_prune_terminal_listings_preserves_active_listed(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td), zone_id='tar_m02aa')
            vm = daemon.vendor_mgr
            t0 = 1_700_500_000.0
            with vm.lock:
                vm._load_unlocked()
                vm.data['listings']['L_ACTIVE'] = {
                    'listing_id': 'L_ACTIVE',
                    'vendor_id': 'hub_tar_m02aa',
                    'owner': 'Revan',
                    'owner_lower': 'revan',
                    'resref': 'g_i_medeqpmnt01',
                    'asking_price': 150,
                    'listed_at': t0 - 30 * 86400.0,  # old active listing must NEVER be pruned
                    'status': 'listed',
                }
                for idx in range(25):
                    vm.data['listings'][f'L_OLD_{idx}'] = {
                        'listing_id': f'L_OLD_{idx}',
                        'vendor_id': 'hub_tar_m02aa',
                        'owner': 'Revan',
                        'owner_lower': 'revan',
                        'resref': 'g_i_medeqpmnt01',
                        'asking_price': 100,
                        'listed_at': t0 - 25 * 86400.0,
                        'sold_at': t0 - 20 * 86400.0,
                        'status': 'sold_player',
                    }
                for idx in range(510):
                    vm.data['listings'][f'L_NEW_{idx}'] = {
                        'listing_id': f'L_NEW_{idx}',
                        'vendor_id': 'hub_tar_m02aa',
                        'owner': 'Revan',
                        'owner_lower': 'revan',
                        'resref': 'g_i_medeqpmnt01',
                        'asking_price': 100,
                        'listed_at': t0 - 1000.0 + idx,
                        'reclaimed_at': t0 - 500.0 + idx,
                        'status': 'reclaimed',
                    }
                vm._save_unlocked()

            vm.reap_expired_stalls(daemon, now_ts=t0)
            with vm.lock:
                vm._load_unlocked()
                listings = vm.data['listings']
            self.assertIn('L_ACTIVE', listings)
            self.assertFalse(any(k.startswith('L_OLD_') for k in listings))
            terminal_left = [k for k, v in listings.items() if v.get('status') != 'listed']
            self.assertEqual(len(terminal_left), vendors_mod.MAX_TERMINAL_LISTINGS)
            self.assertIn('L_NEW_509', listings)
            self.assertNotIn('L_NEW_0', listings)

    def test_forged_picker_packed_vendor_rollback_utf8_and_hardening(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td), zone_id='tar_m02aa')
            vm = daemon.vendor_mgr
            revan, bastila = host.clients[0], host.clients[1]
            t0 = 1_700_600_000.0

            # Control chars stripped from shop_name & greeting; utf-8 em-dash/accented menus obey ModMenuModel limits
            ok_d, _ = vm.buy_vendor_deed(
                daemon, revan, 'Revan', style='merchant',
                shop_name='Élan—Forge\x1b[31m\x00Emporium',
                greeting='Top\x07 wares—welcome!',
                now_ts=t0,
            )
            self.assertTrue(ok_d)
            pv = vm.data['player_vendors']['v0001']
            self.assertNotIn('\x1b', pv['name'])
            self.assertNotIn('\x00', pv['name'])
            self.assertNotIn('\x07', pv['greeting'])

            self.assertTrue(vm.deploy_vendor(daemon, revan, 'Revan', 'v0001', 'stronghold', hook_index=1, now_ts=t0)[0])
            self.assertTrue(vm.rent_shelf(daemon, revan, 'Revan', now_ts=t0)[0])

            # Forged item vs plain item sharing resref g_w_lghtsbr01, plus bound forged item filtered out
            with daemon.craft_mgr.lock:
                daemon.craft_mgr._load_unlocked()
                daemon.craft_mgr.data['crafted_ledger']['cr0007'] = {
                    'craft_id': 'cr0007',
                    'resref': 'g_w_lghtsbr01',
                    'bound_to': '',
                    'material_value': 900,
                    'forge_spec': {'resref': 'g_w_lghtsbr01', 'craft_id': 'cr0007', 'name': 'Élan Saber—Prime', 'props': []},
                }
                daemon.craft_mgr.data['crafted_ledger']['cr_bound'] = {
                    'craft_id': 'cr_bound',
                    'resref': 'g_w_lghtsbr01',
                    'bound_to': 'Revan',
                    'material_value': 900,
                    'forge_spec': {'resref': 'g_w_lghtsbr01', 'craft_id': 'cr_bound', 'name': 'Soulbound Saber', 'props': []},
                }
                daemon.craft_mgr._save_unlocked()

            host.bags['Revan'].append({'resref': 'g_w_lghtsbr01', 'name': 'Plain Saber', 'stack': 1, 'equipped': False})
            host.bags['Revan'].append({
                'resref': 'g_w_lghtsbr01', 'name': 'Élan Saber—Prime', 'craftId': 'cr0007', 'stack': 1, 'equipped': False,
            })
            host.bags['Revan'].append({
                'resref': 'g_w_lghtsbr01', 'name': 'Soulbound Saber', 'craftId': 'cr_bound', 'stack': 1, 'equipped': False,
            })

            self.assertTrue(vendors_mod.open_vendor_consign_picker_menu(daemon, 1, 'Revan', revan, vendor_id='v0001', is_player_vendor=True))
            pick_spec = host.menus[-1][1]
            settings_page._validate_spec(pick_spec)
            self.assertFalse(any('Soulbound' in r for r in pick_spec['rows']))

            # Clicking row 1 (`!_menu 1`) lists forged item `cr0007` and leaves Plain Saber in bag!
            host.chat_inbox.append('Revan: !_menu 1')
            daemon._process_chat_and_clicks({'clients': host.clients})
            stock = vm.browse_vendor_stock('v0001')
            self.assertEqual(len(stock), 1)
            self.assertEqual((stock[0].get('metadata') or {}).get('craft_id'), 'cr0007')
            self.assertEqual((stock[0].get('metadata') or {}).get('craft_kind'), 'forged')
            self.assertTrue(any(it.get('resref') == 'g_w_lghtsbr01' and not it.get('craftId') for it in host.bags['Revan']))

            # Packed player vendor refuses purchases cleanly!
            self.assertTrue(vm.pack_vendor(daemon, 'Revan', 'v0001')[0])
            ok_pk, msg_pk = vm.buy_from_vendor(daemon, bastila, 'Bastila', stock[0]['listing_id'], now_ts=t0 + 5)
            self.assertFalse(ok_pk)
            self.assertIn('packed', msg_pk.lower())

            # Re-deploy with save failure restores in-memory pven cleanly and refunds rent
            cr_pre_fail = host.wallets['Revan']
            orig_save = vm._save_unlocked
            vm._save_unlocked = lambda: (_ for _ in ()).throw(RuntimeError('disk full'))
            ok_dep_fail, _ = vm.deploy_vendor(daemon, revan, 'Revan', 'v0001', 'stall', pad_index=1, now_ts=t0 + 6)
            vm._save_unlocked = orig_save
            self.assertFalse(ok_dep_fail)
            self.assertEqual(vm.data['player_vendors']['v0001']['deployment_type'], 'packed')
            self.assertEqual(host.wallets['Revan'], cr_pre_fail)

            # Deploy cleanly & test configured commission message + _save_unlocked rollback in buy_from_vendor
            daemon.config.vendor_commission_pct = 10
            self.assertTrue(vm.deploy_vendor(daemon, revan, 'Revan', 'v0001', 'stronghold', hook_index=1, now_ts=t0 + 7)[0])
            vm._save_unlocked = lambda: (_ for _ in ()).throw(RuntimeError('disk full'))
            ok_bfail, _ = vm.buy_from_vendor(daemon, bastila, 'Bastila', stock[0]['listing_id'], now_ts=t0 + 8)
            vm._save_unlocked = orig_save
            self.assertFalse(ok_bfail)
            self.assertEqual(vm.data['listings'][stock[0]['listing_id']]['status'], 'listed')
            self.assertEqual(vm.data['player_vendors']['v0001']['accrued_credits'], 0)

            ok_bok, msg_bok = vm.buy_from_vendor(daemon, bastila, 'Bastila', stock[0]['listing_id'], now_ts=t0 + 9)
            self.assertTrue(ok_bok, msg_bok)
            self.assertIn('10% tax=', msg_bok)

            # collect_earnings returns False when accrued == 0 and all claim_items fail delivery
            vm.data['player_vendors']['v0001']['accrued_credits'] = 0
            vm.data['player_vendors']['v0001']['claim_items'] = [{'resref': 'g_i_medeqpmnt01', 'name': 'Medpac', 'metadata': {}}]
            vm._save_unlocked()
            host.fail_next_grant_items = True
            ok_c0, _ = vm.collect_earnings(daemon, revan, 'Revan', vendor_id='v0001', now_ts=t0 + 10)
            self.assertFalse(ok_c0)

            # _store_item_in_player_vault_unlocked honors Cargo Vault expansion (> 20 slots up to +30)
            prec_r = daemon._ensure_player('Revan', mark_dirty=True)
            prec_r['ship_upgrades'] = {'ship_leviathan_cmd': {'cargo_vault': 1}}
            prec_r['bank_items'] = [{'resref': f'g_dummy_{i:02d}', 'name': f'Dummy {i}', 'count': 1} for i in range(42)]
            daemon._save_players(names=['Revan'])
            self.assertTrue(vm._store_item_in_player_vault_unlocked(daemon, 'Revan', 'g_i_medeqpmnt01', 'Medpac'))

            # NaN expires_at & NaN commission_pct fail closed safely, and all vendor menus validate UTF-8
            vm.data['shelves']['hub_tar_m02aa']['revan']['expires_at'] = float('nan')
            with self.assertRaises(ValueError):
                vm._save_unlocked()
            # Simulate legacy/corrupt SQLite shelves JSON containing NaN -> consign_item fails closed!
            sconn = sqlite3.connect(vm.cluster_store.db_path)
            try:
                sconn.execute(
                    "INSERT OR REPLACE INTO vendor_meta (key, value_json) VALUES ('shelves', ?)",
                    (json.dumps(vm.data['shelves'], allow_nan=True),),
                )
                sconn.commit()
            finally:
                sconn.close()
            self.assertFalse(vm.consign_item(daemon, revan, 'Revan', 'g_w_lghtsbr01', 100, now_ts=t0 + 11)[0])
            daemon.config.vendor_commission_pct = float('nan')
            self.assertEqual(vendors_mod._cfg_int(daemon, 'vendor_commission_pct', 5, low=0, high=25), 5)

            for fn in (
                lambda: vendors_mod.open_consignment_vendor_menu(daemon, 1, 'Revan', revan),
                lambda: vendors_mod.open_vendor_browse_menu(daemon, 1, 'Revan', revan, vendor_id='v0001', is_player_vendor=True),
                lambda: vendors_mod.open_vendor_ledger_menu(daemon, 1, 'Revan', revan, vendor_id='v0001', is_player_vendor=True),
                lambda: vendors_mod.open_player_vendor_menu(daemon, 1, 'Revan', revan, vendor_id='v0001'),
                lambda: vendors_mod.open_bazaar_directory_menu(daemon, 1, 'Revan', revan),
            ):
                self.assertTrue(fn())
                settings_page._validate_spec(host.menus[-1][1])


if __name__ == '__main__':
    unittest.main()
