"""Unit & integration tests for GEAR-3 Phase 1 (Keyed Gear Slots / gear_attune)."""
from __future__ import annotations

import base64
import json
from pathlib import Path
import tempfile
import unittest

from kotor_player2 import (
    mmo_crafting as craft_mod,
    mmo_economy as econ_mod,
    sandbox_server as srv_mod,
    settings_page,
)

ROOT = Path(__file__).resolve().parents[1]


class _KeyedGearHost:
    def __init__(self):
        self.commands: list[str] = []
        self.menus: list[tuple[int, dict]] = []
        self.chat_inbox: list[str] = []
        self.clients: list[dict] = []
        self.wallets: dict[str, int] = {}
        self.bags: dict[str, list[dict]] = {}
        self.levels: dict[str, int] = {}
        self.next_id = 100

    def register_player(self, name: str, cid: int, *, credits: int = 5000, level: int = 6):
        self.wallets[name] = int(credits)
        self.levels[name] = int(level)
        self.bags[name] = []
        self.clients.append({
            'id': int(cid),
            'name': name,
            'guest': {
                'id': 500 + int(cid),
                'name': name,
                'level': int(level),
                'xp': int(level) * max(0, int(level) - 1) * 500,
                'hp': 120,
                'maxHp': 120,
                'credits': int(credits),
                'classes': [{'class': 0, 'level': int(level)}],
            },
        })

    def _find_client(self, ref):
        s = str(ref).strip().lower()
        for cl in self.clients:
            if str(cl.get('id')) == s or cl['name'].lower() == s:
                return cl
        return None

    def cmd(self, text):
        s = str(text)
        self.commands.append(s)
        if s.startswith('coopchat'):
            lines = list(self.chat_inbox)
            self.chat_inbox.clear()
            return {'output': lines}
        if s.startswith('coopsandbox '):
            return {'ok': True, 'output': [json.dumps(self._op(s))]}
        return {'ok': True}

    def _op(self, text: str) -> dict:
        parts = text.split()
        op = parts[1]
        if op == 'chat_poll':
            lines = list(self.chat_inbox)
            self.chat_inbox.clear()
            return {'ok': True, 'messages': lines}
        if op == 'send_menu':
            spec = json.loads(base64.b64decode(parts[3]).decode('utf-8'))
            self.menus.append((int(parts[2]), spec))
            return {'ok': True}
        if op == 'vault_export':
            pn = parts[2]
            data = json.dumps([self.wallets[pn], self.bags[pn]]).encode()
            return dict(ok=True, players=[dict(name=pn, token='123', b64=base64.b64encode(data).decode())])
        if op == 'inventory':
            cl = self._find_client(parts[2])
            if not cl:
                raise RuntimeError('no such player')
            pn = cl['name']
            return dict(ok=True, guest=pn, credits=self.wallets[pn], items=list(self.bags[pn]),
                        **(dict(bankItems=True, clientId=cl['id']) if parts[3:] == ['bank'] else {}))
        if op == 'grant':
            cl = self._find_client(parts[2])
            if not cl:
                raise RuntimeError('no such player')
            pn = cl['name']
            cr_d = int(parts[4])
            self.wallets[pn] = max(0, self.wallets[pn] + cr_d)
            cl['guest']['credits'] = self.wallets[pn]
            return {'ok': True, 'credits': self.wallets[pn], 'items': [], 'skipped': []}
        if op == 'forge_item':
            cl = self._find_client(parts[2])
            if not cl:
                raise RuntimeError('no such player')
            pn = cl['name']
            spec = json.loads(base64.b64decode(parts[3]).decode('utf-8'))
            self.next_id += 1
            item = {
                'id': self.next_id,
                'resref': spec['resref'].lower(),
                'name': spec['name'],
                'stack': 1,
                'equipped': bool(spec.get('equip', False)),
                'slot': 4 if spec.get('equip') else 255,
                'craftId': spec['craft_id'],
                'makerMark': spec.get('maker_mark', ''),
                'craftFlags': int(spec.get('flags', 0)),
                'durability': int(spec.get('durability', 100)),
                'props': list(spec.get('props') or ()),
            }
            self.bags[pn].append(item)
            return {'ok': True, 'id': self.next_id, 'craftId': spec['craft_id'], 'flags': item['craftFlags']}
        if op == 'take_item':
            cl = self._find_client(parts[2])
            if not cl:
                raise RuntimeError('no such player')
            pn = cl['name']
            rr = parts[3].strip().lower()
            qty = int(parts[4]) if len(parts) > 4 else 1
            cid = parts[5].strip() if len(parts) > 5 else ''
            removed = 0
            new_bag = []
            for it in self.bags[pn]:
                if removed < qty and not it.get('equipped') and it.get('resref') == rr and (not cid or it.get('craftId') == cid):
                    removed += 1
                else:
                    new_bag.append(it)
            self.bags[pn] = new_bag
            return dict(ok=True, guest=pn, resref=rr, removed=removed, craftId=cid)
        if op == 'respec':
            cl = self._find_client(parts[2])
            if not cl:
                raise RuntimeError('no such player')
            pn = cl['name']
            self.levels[pn] = 1
            cl['guest']['level'] = 1
            return {'ok': True, 'base_class': 'Soldier'}
        if op == 'item_attune':
            raise RuntimeError('unknown sandbox op item_attune')  # Simulate Phase 2 C++ not landed yet
        return {'ok': True}

    def state(self, what):
        if what == 'netstatus':
            return {'clients': list(self.clients)}
        return {}


def _make_daemon(td: Path, *, enabled: bool = True, vex_level: int = 6):
    host = _KeyedGearHost()
    host.register_player('Vex', 1, credits=10000, level=vex_level)
    host.register_player('Lyra', 2, credits=10000, level=12)
    cfg = srv_mod.SandboxServerConfig(
        zone_id='danm14aa',
        server_name='KeyedTest',
        galaxy_mode='combined',
        bot_count=0,
        gear_attunement_enabled=enabled,
    ).clean()
    daemon = srv_mod.SandboxServerDaemon(ROOT, host, td, cfg, seed=17)
    daemon._say = lambda msg: None
    return host, daemon


def _forge_gear(daemon, host, pname: str, *, frame_key: str, quality: int, stability: int = 40, catalyst_id: str | None = None, feat_key: str | None = None) -> dict:
    mgr = daemon.craft_mgr
    cl = host._find_client(pname)
    subs = [{'stats': {'conductivity': quality, 'density': quality, 'resonance': quality, 'stability': 700}} for _ in range(3)]
    props, flags, tier = craft_mod.derive_forged_properties(
        frame_key=frame_key,
        quality=quality,
        stability=stability,
        subcomponents=subs,
        catalyst_id=catalyst_id,
        feat_key=feat_key,
        gear_attunement_enabled=craft_mod.gear_attune_enabled(daemon),
    )
    with mgr.lock:
        mgr._load_unlocked()
        cid = mgr._alloc_craft_id_unlocked()
        spec = {
            'resref': craft_mod.CHASSIS_FRAMES[frame_key]['k1_resref'],
            'craft_id': cid,
            'name': f'{tier} {frame_key.title()} {cid}',
            'maker_mark': f'Forged by {pname} - Q{quality}',
            'durability': 100,
            'flags': flags,
            'model_var': -1,
            'equip': False,
            'props': props,
        }
        led = {
            'craft_id': cid,
            'owner': pname,
            'maker': pname,
            'bound_to': '',
            'work_order_id': '',
            'resref': spec['resref'],
            'name': spec['name'],
            'maker_mark': spec['maker_mark'],
            'quality': quality,
            'tier': tier,
            'flags': flags,
            'catalyst_id': catalyst_id or '',
            'requires_attunement': bool(flags & craft_mod.CRAFT_FLAG_REQUIRES_ATTUNEMENT),
            'attune_cost': craft_mod.gear_attune_cost(tier=tier, quality=quality, catalyst_id=catalyst_id),
            'attuned': False,
            'attuned_by': '',
            'attuned_at': 0.0,
            'pending_attune_by': '',
            'durability': 100,
            'props': props,
            'forge_spec': spec,
            'material_value': 300,
        }
        mgr.data['crafted_ledger'][cid] = led
        mgr._save_unlocked()
    host._op('coopsandbox forge_item ' + str(cl['id']) + ' ' + base64.b64encode(json.dumps(spec).encode('utf-8')).decode('ascii'))
    return led


class GearAttunementTests(unittest.TestCase):
    def test_off_by_default_parity_slot_table_and_cost_rules(self) -> None:
        self.assertFalse(srv_mod.SandboxServerConfig().clean().gear_attunement_enabled)
        self.assertEqual([craft_mod.gear_attune_slots(lv) for lv in (1, 4, 5, 8, 9, 12, 13, 16, 17, 50)], [2, 2, 3, 3, 4, 4, 5, 5, 6, 6])
        self.assertEqual(craft_mod.gear_attune_cost(tier='Fine', quality=600), 1)
        self.assertEqual(craft_mod.gear_attune_cost(tier='Superior', quality=760), 1)
        self.assertEqual(craft_mod.gear_attune_cost(tier='Masterwork', quality=860), 2)
        self.assertEqual(craft_mod.gear_attune_cost(tier='Superior', quality=800, catalyst_id='star_forge_alloy'), 2)
        self.assertEqual(craft_mod.gear_attune_cost(is_raid_unique=True), 2)

        with tempfile.TemporaryDirectory() as td:
            host, daemon = _make_daemon(Path(td), enabled=False, vex_level=6)
            g_vex = host.clients[0]
            led = _forge_gear(daemon, host, 'Vex', frame_key='lightsaber', quality=880)
            self.assertFalse(led['requires_attunement'])
            self.assertEqual(led['flags'] & craft_mod.CRAFT_FLAG_REQUIRES_ATTUNEMENT, 0)
            self.assertFalse(craft_mod.is_item_effectively_attenuated(led, gear_attunement_enabled=False))

            # Retail items never require keying even if rule is checked directly
            self.assertFalse(craft_mod.item_requires_gear_attune(gear_attunement_enabled=True, tier='Masterwork', quality=950, is_forged=False))

            # Disabled workbench keeps classic Row 5 (Buy Master Repair Kit)
            self.assertTrue(craft_mod.open_workbench_menu(daemon, 1, 'Vex', g_vex))
            wb_spec = host.menus[-1][1]
            settings_page._validate_spec(wb_spec)
            self.assertIn('Master Repair Kit', wb_spec['rows'][4])

    def test_lv6_three_slot_cap_short_rest_keying_durability_and_negative_checks(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            host, daemon = _make_daemon(Path(td), enabled=True, vex_level=6)
            g_vex, g_lyra = host.clients[0], host.clients[1]
            mgr = daemon.craft_mgr

            # Lv6 character (3 slots): 1 Masterwork armor (2 slots) + 1 Superior saber (1 slot) + 1 extra Superior saber (1 slot)
            mw_armor = _forge_gear(daemon, host, 'Vex', frame_key='armor', quality=870)
            sup_saber1 = _forge_gear(daemon, host, 'Vex', frame_key='lightsaber', quality=760)
            sup_saber2 = _forge_gear(daemon, host, 'Vex', frame_key='shortsaber', quality=760)
            std_blaster = _forge_gear(daemon, host, 'Vex', frame_key='blaster', quality=580)
            lyra_mw = _forge_gear(daemon, host, 'Lyra', frame_key='armor', quality=870)

            self.assertTrue(mw_armor['requires_attunement'])
            self.assertTrue(sup_saber1['requires_attunement'])
            self.assertFalse(std_blaster['requires_attunement'])
            # Unkeyed Masterwork item is effectively attenuated even at 100 durability
            self.assertTrue(craft_mod.is_item_effectively_attenuated(mw_armor, gear_attunement_enabled=True))

            # Negative gates: guest origin, unknown id, other player's item, non-requiring item
            self.assertFalse(mgr.queue_gear_attune(daemon, g_vex, 'Vex', mw_armor['craft_id'], guest_origin=True)[0])
            self.assertFalse(mgr.queue_gear_attune(daemon, g_vex, 'Vex', 'NOPE999')[0])
            self.assertFalse(mgr.queue_gear_attune(daemon, g_vex, 'Vex', lyra_mw['craft_id'])[0])
            self.assertFalse(mgr.queue_gear_attune(daemon, g_vex, 'Vex', std_blaster['craft_id'])[0])

            # Queue Masterwork (2) + Superior saber (1) -> 3rd item rejected with exact message
            ok1, _ = mgr.queue_gear_attune(daemon, g_vex, 'Vex', mw_armor['craft_id'])
            ok2, _ = mgr.queue_gear_attune(daemon, g_vex, 'Vex', sup_saber1['craft_id'])
            ok3, msg3 = mgr.queue_gear_attune(daemon, g_vex, 'Vex', sup_saber2['craft_id'])
            self.assertTrue(ok1)
            self.assertTrue(ok2)
            self.assertFalse(ok3)
            self.assertIn('no keyed slots left (3/3 keyed', msg3)

            # Complete short rest -> both become keyed; durability < 20 STILL attenuates a keyed item
            keyed_ids, rest_msg = mgr.complete_short_rest_attunement(daemon, g_vex, 'Vex', now=500.0)
            self.assertEqual(set(keyed_ids), {mw_armor['craft_id'], sup_saber1['craft_id']})
            self.assertIn('3/3 keyed', rest_msg)
            led_mw = mgr.data['crafted_ledger'][mw_armor['craft_id']]
            self.assertTrue(led_mw['attuned'])
            self.assertFalse(craft_mod.is_item_effectively_attenuated(led_mw, gear_attunement_enabled=True))
            worn_mw = dict(led_mw, durability=15)
            self.assertTrue(craft_mod.is_item_effectively_attenuated(worn_mw, gear_attunement_enabled=True))

            # Companion slot check helper shares same proficiency cap rule
            comp_chk = craft_mod.gear_attune_companion_check(
                6,
                [
                    dict(mw_armor, attuned=True, attuned_at=100.0),
                    dict(sup_saber1, attuned=True, attuned_at=200.0),
                    dict(sup_saber2, attuned=True, attuned_at=300.0),
                ],
                gear_attunement_enabled=True,
            )
            self.assertFalse(comp_chk['within_cap'])
            self.assertEqual(comp_chk['overflow_ids'], [sup_saber2['craft_id']])

    def test_trade_and_bank_unkey_respec_trim_and_workbench_keyed_menu(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            host, daemon = _make_daemon(Path(td), enabled=True, vex_level=17)
            g_vex, g_lyra = host.clients[0], host.clients[1]
            mgr = daemon.craft_mgr

            # Key 3 items at Lv17 (cap 6): MW1 (2 @ t=100), MW2 (2 @ t=200), Sup1 (1 @ t=300) -> 5/6 keyed
            mw1 = _forge_gear(daemon, host, 'Vex', frame_key='armor', quality=880)
            mw2 = _forge_gear(daemon, host, 'Vex', frame_key='robe', quality=880)
            sup1 = _forge_gear(daemon, host, 'Vex', frame_key='lightsaber', quality=760)
            for it, ts in ((mw1, 100.0), (mw2, 200.0), (sup1, 300.0)):
                self.assertTrue(mgr.queue_gear_attune(daemon, g_vex, 'Vex', it['craft_id'])[0])
                mgr.complete_short_rest_attunement(daemon, g_vex, 'Vex', now=ts)

            # Respec Lv17 -> Lv1 (cap 2) unkeys newest items first (sup1 @ 300, mw2 @ 200), keeping mw1 (2/2)!
            ok_rs, rs_msg = econ_mod.respec_player(daemon, g_vex, 'Vex', confirm=True)
            self.assertTrue(ok_rs, rs_msg)
            self.assertIn('unkeyed', rs_msg)
            self.assertTrue(mgr.data['crafted_ledger'][mw1['craft_id']]['attuned'])
            self.assertFalse(mgr.data['crafted_ledger'][mw2['craft_id']]['attuned'])
            self.assertFalse(mgr.data['crafted_ledger'][sup1['craft_id']]['attuned'])
            self.assertIn(mw1['craft_id'], [it['craftId'] for it in host.bags['Vex']])
            self.assertIn(sup1['craft_id'], [it['craftId'] for it in host.bags['Vex']])

            # Trading keyed mw1 to Lyra strips CRAFT_FLAG_ATTUNED on delivery and ledger
            tmgr = econ_mod.TradeManager()
            online = {'vex': g_vex, 'lyra': g_lyra}
            self.assertTrue(tmgr.open_trade('Vex', 'Lyra')[0])
            self.assertTrue(tmgr.add_item(daemon, g_vex, 'Vex', mw1['craft_id'], 1)[0])
            self.assertTrue(tmgr.confirm(daemon, 'Vex', online)[0])
            ok_tr, msg_tr = tmgr.confirm(daemon, 'Lyra', online)
            self.assertTrue(ok_tr, msg_tr)

            lyra_item = next(it for it in host.bags['Lyra'] if it.get('craftId') == mw1['craft_id'])
            self.assertEqual(lyra_item['craftFlags'] & craft_mod.CRAFT_FLAG_ATTUNED, 0)
            self.assertEqual(lyra_item['craftFlags'] & craft_mod.CRAFT_FLAG_REQUIRES_ATTUNEMENT, craft_mod.CRAFT_FLAG_REQUIRES_ATTUNEMENT)
            self.assertFalse(mgr.data['crafted_ledger'][mw1['craft_id']]['attuned'])
            self.assertEqual(mgr.data['crafted_ledger'][mw1['craft_id']]['owner'], 'Lyra')

            # Lyra keys mw1, then deposits it into Galactic Bank -> clears keying cleanly
            self.assertTrue(mgr.queue_gear_attune(daemon, g_lyra, 'Lyra', mw1['craft_id'])[0])
            mgr.complete_short_rest_attunement(daemon, g_lyra, 'Lyra', now=600.0)
            self.assertTrue(mgr.data['crafted_ledger'][mw1['craft_id']]['attuned'])
            ok_dep, msg_dep = econ_mod.bank_deposit(daemon, g_lyra, 'Lyra', mw1['craft_id'], 1)
            self.assertTrue(ok_dep, msg_dep)
            self.assertFalse(mgr.data['crafted_ledger'][mw1['craft_id']]['attuned'])
            vaulted = daemon._ensure_player('Lyra')['bank_items'][-1]
            self.assertEqual(vaulted['metadata']['forge_spec']['flags'] & craft_mod.CRAFT_FLAG_ATTUNED, 0)

            # Workbench -> Keyed Gear ModMenu validates & uses "Keyed" wording (zero "Attun" RAID-1 collision)
            self.assertTrue(craft_mod.open_workbench_menu(daemon, 1, 'Vex', g_vex))
            wb_spec = host.menus[-1][1]
            settings_page._validate_spec(wb_spec)
            self.assertIn('Keyed Gear', wb_spec['rows'][4])

            self.assertTrue(craft_mod.open_gear_attune_menu(daemon, 1, 'Vex', g_vex, page=0))
            kg_spec = host.menus[-1][1]
            settings_page._validate_spec(kg_spec)
            self.assertIn('KEYED GEAR', kg_spec['title'])
            self.assertNotIn('attun', (kg_spec['title'] + kg_spec['text'] + ''.join(kg_spec['rows'])).lower())


if __name__ == '__main__':
    unittest.main()
