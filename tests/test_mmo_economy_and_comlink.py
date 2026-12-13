import base64
import json
from pathlib import Path
import struct
import tempfile
import unittest

from kotor_player2 import mmo_comlink as comlink_mod
from kotor_player2 import mmo_economy as econ_mod
from kotor_player2 import sandbox as sandbox_mod
from kotor_player2 import sandbox_server as srv_mod
from kotor_player2 import settings_page


ROOT = Path(__file__).resolve().parents[1]


def _chitin_uti_names(key_path: Path) -> set[str]:
    data = key_path.read_bytes()
    _, key_count, _, key_off = struct.unpack_from('<IIII', data, 8)
    out = set()
    for i in range(key_count):
        off = key_off + i * 22
        rtype = struct.unpack_from('<H', data, off + 16)[0]
        if rtype == 2025:
            out.add(data[off:off + 16].split(b'\x00', 1)[0].decode('latin1').lower())
    return out


class _EconomyFakeHost:
    def __init__(self, *, clients=None):
        self.commands = []
        self.menus = []
        self.clients = list(clients or [])
        self.chat_inbox = []
        self.say_log = []
        self.vendor_receipts = {}
        self.wallets = {}   # pname -> int
        self.bags = {}      # pname -> list[dict(resref, name, stack, equipped, slot)]
        self.levels = {}    # pname -> int
        self.taunt_calls = []
        self.fail_next_grant_items = False
        self.fail_next_grant_credits = False
        self.skip_grant_resrefs = set()
        self.fail_next_respec = False

    def register_player(self, name: str, cid: int, *, credits: int = 1000, level: int = 1, items=None):
        self.wallets[name] = credits
        self.levels[name] = level
        self.bags[name] = list(items or [
            {'resref': 'g_a_clothes01', 'name': 'Clothing', 'stack': 1, 'equipped': True, 'slot': 1},
            {'resref': 'g_w_vbroswrd01', 'name': 'Vibroblade', 'stack': 1, 'equipped': True, 'slot': 4},
        ])
        self.clients.append({
            'id': cid,
            'name': name,
            'guest': {
                'id': 100 + cid,
                'name': name,
                'level': level,
                'xp': level * (level - 1) * 500,
                'hp': 40,
                'maxHp': 40,
                'credits': credits,
                'position': [1.0, 2.0, 0.0],
                'classes': [{'class': 0, 'level': level}],
            },
        })

    def _find_client(self, ref):
        sref = str(ref)
        for c in self.clients:
            if str(c.get('id')) == sref or c.get('name', '').lower() == sref.lower():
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
            parts = s.split()
            if parts[1] == 'vault_export':
                name = parts[2]
                data = json.dumps([self.wallets[name], self.bags[name]]).encode()
                record = dict(name=name, token='123', b64=base64.b64encode(data).decode())
                return dict(ok=True, output=[json.dumps(dict(ok=True, players=[record]))])
            if parts[1] == 'vendor_credits' or (parts[1] == 'inventory' and parts[3:] == ['vendor']):
                from vendor_host import vendor_command
                return vendor_command(self, parts)
            payload = self.json(s)
            return {'ok': True, 'output': [json.dumps(payload)]}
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
        if op == 'party' and parts[2] in ('set', 'clear') or op == 'pvp' and parts[2] == 'peace':
            target = self._find_client(parts[-1])
            if not target:
                payload = dict(ok=False)
            elif op == 'pvp':
                payload = dict(ok=True, cleared=target['name'])
            elif parts[2] == 'set':
                payload = dict(ok=True, party_id=int(parts[3]), members=[target['name']])
            else:
                payload = dict(ok=True, party_id=0, player=target['name'])
            return payload
        if op == 'phase' and parts[2] == 'set':
            target = self._find_client(parts[3])
            return dict(ok=True, player=target['name'], phase_id=int(parts[4])) if target else dict(ok=False)
        if op == 'chat_poll':
            msgs = list(self.chat_inbox)
            self.chat_inbox.clear()
            return {'ok': True, 'messages': msgs}
        if op == 'interact_poll':
            return {'ok': True, 'events': []}
        if op == 'send_menu':
            spec = json.loads(base64.b64decode(parts[3]).decode('utf-8'))
            self.menus.append((parts[2], spec))
            return {'ok': True}
        if op == 'inventory':
            c = self._find_client(parts[2])
            if not c:
                raise RuntimeError('no such player')
            pn = c['name']
            return dict(ok=True, guest=pn, credits=self.wallets[pn], items=list(self.bags[pn]),
                        **(dict(bankItems=True, clientId=c['id']) if parts[3:] == ['bank'] else {}))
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
            return {'ok': True, 'guest': pn, 'credits': self.wallets[pn], 'items': added, 'skipped': skipped}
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
                'durability': spec.get('durability', 100),
                'craftFlags': spec.get('flags', 0),
                'customProps': spec.get('props', []),
                'stack': 1,
                'equipped': False,
                'slot': 255,
            })
            return dict(ok=True, guest=pn, resref=spec['resref'], craftId=spec['craft_id'],
                        durability=spec.get('durability', 100))
        if op == 'take_item':
            c = self._find_client(parts[2])
            if not c:
                raise RuntimeError('no such player')
            pn = c['name']
            rr = parts[3].strip().lower()
            qty = int(parts[4]) if len(parts) > 4 else 1
            cid_req = parts[5].strip() if len(parts) > 5 else ''
            if cid_req and cid_req != '-':
                removed = 0
                new_bag = []
                for it in self.bags[pn]:
                    if removed < qty and not it.get('equipped') and str(it.get('craftId') or '').strip() == cid_req:
                        removed += 1
                    else:
                        new_bag.append(it)
                if removed < qty:
                    raise RuntimeError(f"insufficient craftId '{cid_req}'")
                self.bags[pn] = new_bag
                return {'ok': True, 'guest': pn, 'resref': rr, 'craftId': cid_req, 'removed': removed}
            bag_total = sum(
                int(it.get('stack') or 1)
                for it in self.bags[pn]
                if not it.get('equipped') and not str(it.get('craftId') or '').strip() and it['resref'] == rr
            )
            if bag_total < qty:
                if any(it.get('equipped') and it['resref'] == rr for it in self.bags[pn]):
                    raise RuntimeError(f"cannot remove equipped item '{rr}'")
                raise RuntimeError(f"insufficient unequipped quantity of '{rr}'")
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
            return {'ok': True, 'guest': pn, 'resref': rr, 'removed': qty}
        if op == 'respec':
            c = self._find_client(parts[2])
            if not c:
                raise RuntimeError('no such player')
            if self.fail_next_respec:
                self.fail_next_respec = False
                raise RuntimeError('simulated respec failure')
            pn = c['name']
            c['guest']['level'] = 1
            c['guest']['classes'] = [{'class': 0, 'level': 1}]
            self.levels[pn] = 1
            return {'ok': True, 'guest': pn, 'level': 1, 'base_class': 'Soldier', 'xp': c['guest']['xp'], 'level_up_pending': True}
        if op == 'taunt':
            c = self._find_client(parts[2])
            if not c:
                raise RuntimeError('no such player')
            self.taunt_calls.append((c['name'], int(parts[3])))
            return {'ok': True, 'guest': c['name'], 'npc_cid': int(parts[3]), 'target_cid': c['guest']['id']}
        return {'ok': True}


class CatalogHygieneTests(unittest.TestCase):
    def test_k1_and_k2_catalogs_exclude_raid_uniques_and_match_chitin_keys(self):
        for gid, cat in (('k1', econ_mod.K1_CATALOG), ('k2', econ_mod.K2_CATALOG)):
            self.assertEqual(len(cat), 25, gid)
            for item in cat:
                self.assertIn(item.tier, range(1, 6))
                self.assertGreater(item.price, 0)
                self.assertGreater(item.sell_price, 0)
                self.assertLess(item.sell_price, item.price)
                self.assertFalse(econ_mod.is_raid_restricted(item.resref), item.resref)
                self.assertNotIn(item.resref.lower(), srv_mod.RAID_ONLY_UNIQUES)
                self.assertFalse(any(item.resref.lower().startswith(p) for p in srv_mod.BANNED_STATIC_PREFIXES))

        k1_key = ROOT / 'test-install' / 'chitin.key'
        if k1_key.is_file():
            k1_utis = _chitin_uti_names(k1_key)
            for item in econ_mod.K1_CATALOG:
                self.assertIn(item.resref.lower(), k1_utis, f'K1 missing {item.resref}')

        k2_key = ROOT / 'games' / 'k2' / 'chitin.key'
        if k2_key.is_file():
            k2_utis = _chitin_uti_names(k2_key)
            for item in econ_mod.K2_CATALOG:
                self.assertIn(item.resref.lower(), k2_utis, f'K2 missing {item.resref}')


class EconomyAndComlinkTests(unittest.TestCase):
    def _make_daemon(self, tmpdir: Path, zone_id: str = 'tar_m02aa', galaxy_mode: str = 'combined'):
        host = _EconomyFakeHost()
        host.register_player('Revan', 1, credits=1500, level=6)
        host.register_player('Bastila', 2, credits=900, level=6)
        cfg = srv_mod.SandboxServerConfig(zone_id=zone_id, server_name='EcoTest', galaxy_mode=galaxy_mode)
        daemon = srv_mod.SandboxServerDaemon(ROOT, host, tmpdir, cfg, seed=7)
        daemon._say = lambda txt: host.say_log.append(txt)
        return host, daemon

    def test_shop_buy_sell_and_fail_closed_rollbacks(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td))
            g1 = host.clients[0]

            ok, msg = econ_mod.buy_item(daemon, g1, 'Revan', 'medpac', 2)
            self.assertTrue(ok, msg)
            self.assertEqual(host.wallets['Revan'], 1420)
            self.assertEqual(sum(1 for it in host.bags['Revan'] if it['resref'] == 'g_i_medeqpmnt01'), 2)

            # Negative: level gate refuses Tier 4 lightsaber at level 6
            ok, msg = econ_mod.buy_item(daemon, g1, 'Revan', 'lightsaber', 1)
            self.assertFalse(ok)
            self.assertIn('requires Level 10', msg)
            self.assertEqual(host.wallets['Revan'], 1420)

            # Negative: insufficient credits
            host.wallets['Revan'] = 10
            ok, msg = econ_mod.buy_item(daemon, g1, 'Revan', 'medpac', 1)
            self.assertFalse(ok)
            self.assertIn('need 40 cr', msg)
            self.assertEqual(host.wallets['Revan'], 10)

            # Negative: skipped item grant refunds debited credits atomically
            host.wallets['Revan'] = 500
            host.skip_grant_resrefs.add('g_i_medeqpmnt01')
            ok, msg = econ_mod.buy_item(daemon, g1, 'Revan', 'medpac', 2)
            self.assertFalse(ok)
            self.assertIn('refunded', msg)
            self.assertEqual(host.wallets['Revan'], 500)
            host.skip_grant_resrefs.clear()

            # Negative: selling equipped vibroblade is refused while unequipped medpac sells cleanly
            ok, msg = econ_mod.sell_item(daemon, g1, 'Revan', 'g_w_vbroswrd01', 1)
            self.assertFalse(ok)
            self.assertIn('unequip', msg.lower())

            ok, msg = econ_mod.sell_item(daemon, g1, 'Revan', 'medpac', 1)
            self.assertTrue(ok, msg)
            self.assertEqual(host.wallets['Revan'], 520)
            self.assertEqual(sum(1 for it in host.bags['Revan'] if it['resref'] == 'g_i_medeqpmnt01'), 1)

    def test_persistent_bank_across_k1_to_k2_transfer(self):
        with tempfile.TemporaryDirectory() as td:
            tpath = Path(td)
            host1, daemon1 = self._make_daemon(tpath, 'tar_m02aa')
            g1 = host1.clients[0]

            ok, _ = econ_mod.buy_item(daemon1, g1, 'Revan', 'vibro', 1)
            self.assertTrue(ok)
            ok, msg = econ_mod.bank_deposit(daemon1, g1, 'Revan', '250')
            self.assertTrue(ok, msg)
            ok, msg = econ_mod.bank_deposit(daemon1, g1, 'Revan', 'g_w_vbroswrd01', 1)
            self.assertTrue(ok, msg)
            self.assertEqual(host1.wallets['Revan'], 1100)

            # Simulate zone transfer to K2 (`201tel`) using same server_dir / players.json
            host2 = _EconomyFakeHost()
            host2.register_player('Revan', 9, credits=1100, level=6)
            host2.skip_grant_resrefs.add('g_w_vbroswrd01')  # K1-only resref unavailable in K2
            cfg2 = srv_mod.SandboxServerConfig(zone_id='201tel', server_name='EcoTestK2', galaxy_mode='combined')
            daemon2 = srv_mod.SandboxServerDaemon(ROOT, host2, tpath, cfg2, seed=9)
            g2 = host2.clients[0]

            summary = econ_mod.bank_summary(daemon2, g2, 'Revan')
            self.assertIn('250 cr', summary)
            self.assertIn('Vibroblade', summary)

            # K1-only item withdrawal fails cleanly WITHOUT losing it from Vault
            ok, msg = econ_mod.bank_withdraw(daemon2, g2, 'Revan', '#1', 1)
            self.assertFalse(ok)
            self.assertIn('kept safely', msg)
            self.assertEqual(len(daemon2._ensure_player('Revan')['bank_items']), 1)

            # Credits withdraw cleanly across epochs
            ok, msg = econ_mod.bank_withdraw(daemon2, g2, 'Revan', '100')
            self.assertTrue(ok, msg)
            self.assertEqual(host2.wallets['Revan'], 1200)
            self.assertEqual(daemon2._ensure_player('Revan')['bank_credits'], 150)

    def test_atomic_two_player_trade_and_rollback_and_eviction(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td))
            g1, g2 = host.clients[0], host.clients[1]
            self.assertTrue(econ_mod.buy_item(daemon, g1, 'Revan', 'medpac', 1)[0])
            self.assertTrue(econ_mod.buy_item(daemon, g2, 'Bastila', 'belt1', 1)[0])
            start_r_cr, start_b_cr = host.wallets['Revan'], host.wallets['Bastila']

            online = {'revan': g1, 'bastila': g2}
            self.assertTrue(daemon.trade_mgr.open_trade('Revan', 'Bastila')[0])
            self.assertTrue(daemon.trade_mgr.add_item(daemon, g1, 'Revan', 'medpac', 1)[0])
            self.assertTrue(daemon.trade_mgr.set_credits(daemon, g2, 'Bastila', 200)[0])

            # Confirm reset check: Bastila confirms, then Revan modifies offer -> Bastila confirm resets!
            ok, _ = daemon.trade_mgr.confirm(daemon, 'Bastila', online)
            self.assertTrue(ok)
            self.assertTrue(daemon.trade_mgr.set_credits(daemon, g1, 'Revan', 50)[0])
            sess = daemon.trade_mgr.get_session('Revan')
            self.assertFalse(sess['offers']['bastila']['confirmed'])

            # Mid-flight grant failure rolls back BOTH debits & items cleanly
            self.assertTrue(daemon.trade_mgr.confirm(daemon, 'Revan', online)[0])
            host.fail_next_grant_credits = True
            ok, msg = daemon.trade_mgr.confirm(daemon, 'Bastila', online)
            self.assertFalse(ok)
            self.assertIn('ROLLED BACK', msg)
            self.assertEqual(host.wallets['Revan'], start_r_cr)
            self.assertEqual(host.wallets['Bastila'], start_b_cr)
            self.assertTrue(any(it['resref'] == 'g_i_medeqpmnt01' and not it['equipped'] for it in host.bags['Revan']))

            # Successful atomic swap
            self.assertTrue(daemon.trade_mgr.confirm(daemon, 'Revan', online)[0])
            ok, msg = daemon.trade_mgr.confirm(daemon, 'Bastila', online)
            self.assertTrue(ok, msg)
            self.assertEqual(host.wallets['Revan'], start_r_cr - 50 + 200)
            self.assertEqual(host.wallets['Bastila'], start_b_cr - 200 + 50)
            self.assertTrue(any(it['resref'] == 'g_i_medeqpmnt01' and not it['equipped'] for it in host.bags['Bastila']))
            self.assertFalse(any(it['resref'] == 'g_i_medeqpmnt01' for it in host.bags['Revan']))
            self.assertIsNone(daemon.trade_mgr.get_session('Revan'))

            # Eviction cancels open trade
            self.assertTrue(daemon.trade_mgr.open_trade('Revan', 'Bastila')[0])
            daemon._evict_player('Bastila')
            self.assertIsNone(daemon.trade_mgr.get_session('Revan'))

    def test_respec_and_comlink_pages_and_chat_dispatch(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td))
            g1 = host.clients[0]

            # Respec failure refunds fee cleanly
            host.fail_next_respec = True
            ok, msg = econ_mod.respec_player(daemon, g1, 'Revan', confirm=True)
            self.assertFalse(ok)
            self.assertIn('refunded', msg)
            self.assertEqual(host.wallets['Revan'], 1500)

            # Respec success deducts lv6*250 = 1500 cr -> 0 cr and resets to Lv 1
            ok, msg = econ_mod.respec_player(daemon, g1, 'Revan', confirm=True)
            self.assertTrue(ok, msg)
            self.assertEqual(host.wallets['Revan'], 0)
            self.assertEqual(host.levels['Revan'], 1)

            # Walk every Comlink page & verify ModMenuModel hard limits via settings_page._validate_spec
            host.wallets['Revan'] = 5000
            for fn in (
                lambda: comlink_mod.open_main_comlink(daemon, 1, 'Revan', g1),
                lambda: comlink_mod.open_shop_menu(daemon, 1, 'Revan', g1),
                lambda: comlink_mod.open_shop_tier_menu(daemon, 1, 'Revan', g1, 1),
                lambda: comlink_mod.open_shop_tier_menu(daemon, 1, 'Revan', g1, 3),
                lambda: comlink_mod.open_sell_menu(daemon, 1, 'Revan', g1, page=0),
                lambda: comlink_mod.open_bank_menu(daemon, 1, 'Revan', g1),
                lambda: comlink_mod.open_character_menu(daemon, 1, 'Revan', g1),
                lambda: comlink_mod.open_world_combat_menu(daemon, 1, 'Revan', g1),
                lambda: comlink_mod.open_social_menu(daemon, 1, 'Revan', g1),
            ):
                self.assertTrue(fn())
                settings_page._validate_spec(host.menus[-1][1])

            # Typed commands are plain speech now: nothing is bought
            wallet_before = host.wallets['Revan']
            host.chat_inbox = ['Revan: !buy medpac 2', 'Revan: !bank deposit 100']
            daemon._process_chat_and_clicks({'clients': host.clients})
            self.assertEqual(host.wallets['Revan'], wallet_before)

            # The Comlink's shop, bank and combat rows run these
            daemon.camps = [{'name': 'Rakghouls', 'anchor': [5.0, 2.0, 0.0], 'mobs': {777: {'hp': 50}}}]
            econ_mod.buy_item(daemon, g1, 'Revan', 'medpac', 2)
            econ_mod.bank_deposit(daemon, g1, 'Revan', '100', 1)
            econ_mod.sell_item(daemon, g1, 'Revan', 'medpac', 1)
            comlink_mod.taunt_nearest_hostile(daemon, g1, 'Revan')
            self.assertEqual(host.taunt_calls, [('Revan', 777)])
            self.assertEqual(daemon._ensure_player('Revan')['bank_credits'], 100)
            self.assertEqual(host.wallets['Revan'], 4840)

    def test_bank_menu_forged_craftid_titles_pagination_and_utf8_comlink_limits(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td))
            g1 = host.clients[0]

            # 1. Forged item first in bag alongside plain item sharing base resref: open_bank_menu row 3 MUST vault craftId!
            with daemon.craft_mgr.lock:
                daemon.craft_mgr._load_unlocked()
                daemon.craft_mgr.data['crafted_ledger']['cr0099'] = {
                    'craft_id': 'cr0099',
                    'resref': 'g_w_vbroswrd01',
                    'bound_to': '',
                    'material_value': 450,
                    'forge_spec': {'resref': 'g_w_vbroswrd01', 'craft_id': 'cr0099', 'name': 'Élan—Blade', 'props': []},
                }
                daemon.craft_mgr._save_unlocked()
            host.bags['Revan'].append({
                'resref': 'g_w_vbroswrd01', 'name': 'Élan—Blade', 'craftId': 'cr0099', 'durability': 100, 'craftFlags': 0, 'stack': 1, 'equipped': False,
            })
            host.bags['Revan'].append({
                'resref': 'g_w_vbroswrd01', 'name': 'Plain Vibroblade', 'stack': 1, 'equipped': False,
            })
            self.assertTrue(comlink_mod.open_bank_menu(daemon, 1, 'Revan', g1))
            settings_page._validate_spec(host.menus[-1][1])
            host.chat_inbox = ['Revan: !_menu 2']
            daemon._process_chat_and_clicks({'clients': host.clients})
            bank_items = daemon._ensure_player('Revan').get('bank_items') or []
            self.assertEqual(len(bank_items), 1)
            self.assertEqual((bank_items[0].get('metadata') or {}).get('craft_id'), 'cr0099')
            self.assertTrue(any(it['resref'] == 'g_w_vbroswrd01' and not it.get('craftId') for it in host.bags['Revan']))

            # 2. 5+ unlocked titles: Next Page MUST preserve equipped active_title and validate every page
            prec = daemon._ensure_player('Revan', mark_dirty=True)
            prec['unlocked_titles'] = ['bounty_hunter', 'guild_master', 'apex_tracker', 'galaxy_hero', 'merc_captain']
            prec['active_title'] = 'bounty_hunter'
            daemon._save_players(names=['Revan'])
            self.assertTrue(comlink_mod.open_titles_menu(daemon, 1, 'Revan', g1, page=0))
            p0 = host.menus[-1][1]
            settings_page._validate_spec(p0)
            nxt_idx = next(i for i, r in enumerate(p0['rows']) if 'Next Titles' in r)
            host.chat_inbox = [f'Revan: !_menu {nxt_idx}']
            daemon._process_chat_and_clicks({'clients': host.clients})
            p1 = host.menus[-1][1]
            settings_page._validate_spec(p1)
            self.assertIn('(2/', p1['title'])
            self.assertEqual(daemon._ensure_player('Revan')['active_title'], 'bounty_hunter')

            # 3. Long multi-byte UTF-8 player & guild names stay within ModMenuModel byte bounds
            utf8_name = 'Élan—Vex' * 4
            host.register_player(utf8_name, 9, credits=2000, level=12)
            g9 = host.clients[-1]
            daemon.guild_mgr.guilds['ELAN'] = {
                'tag': 'ELAN',
                'name': 'Order of Élan—Starlight Vanguard Guild',
                'leader': utf8_name,
                'members': [utf8_name],
            }
            for fn in (
                lambda: comlink_mod.open_main_comlink(daemon, 9, utf8_name, g9),
                lambda: comlink_mod.open_social_menu(daemon, 9, utf8_name, g9),
                lambda: comlink_mod.open_character_menu(daemon, 9, utf8_name, g9),
                lambda: comlink_mod.open_world_combat_menu(daemon, 9, utf8_name, g9),
            ):
                self.assertTrue(fn())
                settings_page._validate_spec(host.menus[-1][1])


if __name__ == '__main__':
    unittest.main()
