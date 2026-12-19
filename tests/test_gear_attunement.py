"""Unit & integration tests for GEAR-3 Phases 1-2 (Keyed Gear Slots / gear_attune)."""
from __future__ import annotations

import base64
import contextlib
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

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
        self.vendor_credits: dict[str, dict] = {}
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
                'shortRests': 0,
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
            cl = self._find_client(pn)
            tok = str(100 + int(cl['id'])) if cl else '123'
            data = json.dumps([self.wallets[pn], self.bags[pn]]).encode()
            return dict(ok=True, players=[dict(name=pn, token=tok, b64=base64.b64encode(data).decode())])
        if op == 'inventory':
            cl = self._find_client(parts[2])
            if not cl:
                raise RuntimeError('no such player')
            pn = cl['name']
            res = dict(ok=True, guest=pn, credits=self.wallets[pn], items=list(self.bags[pn]))
            if parts[3:] == ['bank']:
                res['bankItems'] = True
                res['clientId'] = cl['id']
            elif parts[3:] == ['vendor']:
                res['vendorItem'] = True
                res['clientId'] = cl['id']
                res['vendorCredits'] = dict(self.vendor_credits.get(pn) or {})
            return res
        if op == 'vendor_credits':
            cl = self._find_client(parts[2])
            if not cl or cl['name'] != parts[3] or str(cl['id']) != parts[2]:
                raise RuntimeError('vendor_credits: guest unavailable')
            pn = cl['name']
            prev_id, key = parts[4], parts[5]
            initial, delta = int(parts[6]), int(parts[7])
            cur = self.wallets[pn]
            applied = (cur == initial) and (cur + delta >= 0)
            if applied:
                self.wallets[pn] = cur + delta
                cl['guest']['credits'] = self.wallets[pn]
            vc = dict(id=key, previous=prev_id, applied=applied, expected=initial, delta=delta)
            self.vendor_credits[pn] = vc
            return {'ok': True, 'guest': pn, 'clientId': cl['id'], 'vendorCredits': dict(vc)}
        if op == 'vendor_item':
            cl = self._find_client(parts[2])
            if not cl or cl['name'] != parts[3] or str(cl['id']) != parts[2]:
                raise RuntimeError('vendor_item: guest unavailable')
            pn = cl['name']
            vc = self.vendor_credits.get(pn)
            if not vc or vc.get('id') != parts[4] or not vc.get('applied') or 'item' in vc:
                raise RuntimeError('vendor_item: no unused debit')
            kind, payload = parts[5], parts[6]
            if kind == 'forge_item':
                fres = self._op(f'coopsandbox forge_item {pn} {payload} vendor')
                vc['item'] = {'kind': 'forge_item', 'applied': True, 'resref': fres['resref'], 'craftId': fres['craftId']}
            else:
                self._op(f'coopsandbox grant {pn} 0 0 {payload}')
                vc['item'] = {'kind': 'grant', 'applied': True, 'resref': payload}
            return {'ok': True, 'guest': pn, 'clientId': cl['id'], 'vendorCredits': dict(vc)}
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
            is_bank = len(parts) >= 6 and parts[4] == 'bank'
            is_vendor = len(parts) >= 5 and parts[4] == 'vendor'
            cl = self._find_client(parts[5] if is_bank else parts[2])
            if not cl:
                raise RuntimeError('no such player')
            pn = cl['name']
            spec = json.loads(base64.b64decode(parts[3]).decode('utf-8'))
            flags = int(spec.get('flags', 0))
            if spec.get('requires_attunement') is True:
                flags |= craft_mod.CRAFT_FLAG_REQUIRES_ATTUNEMENT
            flags &= 0x3F
            if not (flags & craft_mod.CRAFT_FLAG_REQUIRES_ATTUNEMENT) or is_bank or is_vendor:
                flags &= ~craft_mod.CRAFT_FLAG_ATTUNED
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
                'craftFlags': flags,
                'durability': int(spec.get('durability', 100)),
                'props': list(spec.get('props') or ()),
            }
            self.bags[pn].append(item)
            return {
                'ok': True,
                'guest': pn,
                'id': self.next_id,
                'resref': item['resref'],
                'craftId': spec['craft_id'],
                'durability': item['durability'],
                'flags': flags,
                'requiresAttunement': bool(flags & craft_mod.CRAFT_FLAG_REQUIRES_ATTUNEMENT),
                'attuned': bool(flags & craft_mod.CRAFT_FLAG_ATTUNED),
            }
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
            cl = self._find_client(parts[2])
            if not cl:
                raise RuntimeError('no such player')
            pn = cl['name']
            cid = parts[3].strip()
            mode = parts[4].strip().lower()
            if mode not in ('on', 'off') or not cid or cid == '-':
                raise RuntimeError('invalid item_attune arguments')
            if getattr(self, 'simulate_legacy_no_item_attune', False):
                raise RuntimeError('unknown sandbox op item_attune')
            matched = next((it for it in self.bags[pn] if str(it.get('craftId') or '').lower() == cid.lower()), None)
            if matched is None:
                raise RuntimeError(f"forged item '{cid}' not found on {pn}")
            flags = int(matched.get('craftFlags') or 0)
            if mode == 'on' and not (flags & craft_mod.CRAFT_FLAG_REQUIRES_ATTUNEMENT):
                raise RuntimeError(f"item '{cid}' does not require attunement")
            if mode == 'on':
                flags |= craft_mod.CRAFT_FLAG_ATTUNED
            else:
                flags &= ~craft_mod.CRAFT_FLAG_ATTUNED
            matched['craftFlags'] = flags
            return {
                'ok': True,
                'guest': pn,
                'craftId': cid,
                'craftFlags': flags,
                'requiresAttunement': bool(flags & craft_mod.CRAFT_FLAG_REQUIRES_ATTUNEMENT),
                'attuned': bool(flags & craft_mod.CRAFT_FLAG_ATTUNED),
            }
        return {'ok': True}

    def state(self, what):
        if what == 'netstatus':
            return {'clients': list(self.clients)}
        return {}


@contextlib.contextmanager
def _daemon_env(
    td: Path,
    *,
    enabled: bool = True,
    vex_level: int = 6,
    zone_id: str = 'danm14aa',
    shared_players_lock=None,
):
    host = _KeyedGearHost()
    host.register_player('Vex', 1, credits=10000, level=vex_level)
    host.register_player('Lyra', 2, credits=10000, level=12)
    cfg = srv_mod.SandboxServerConfig(
        zone_id=zone_id,
        server_name='KeyedTest',
        galaxy_mode='combined',
        bot_count=0,
        gear_attunement_enabled=enabled,
    ).clean()
    daemon = srv_mod.SandboxServerDaemon(
        ROOT, host, td, cfg, seed=17, shared_players_lock=shared_players_lock
    )
    daemon._say = lambda msg: None
    try:
        yield host, daemon
    finally:
        daemon.cluster_store.close()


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

        with tempfile.TemporaryDirectory() as td, _daemon_env(Path(td), enabled=False, vex_level=6) as (host, daemon):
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
        with tempfile.TemporaryDirectory() as td, _daemon_env(Path(td), enabled=True, vex_level=6) as (host, daemon):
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
        with tempfile.TemporaryDirectory() as td, _daemon_env(Path(td), enabled=True, vex_level=17) as (host, daemon):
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

    def test_daemon_tick_short_rest_signal_triggers_attunement_and_rolls_back_on_host_error(self) -> None:
        with tempfile.TemporaryDirectory() as td, _daemon_env(Path(td), enabled=True, vex_level=6) as (host, daemon):
            g_vex = host.clients[0]
            mgr = daemon.craft_mgr
            said: list[str] = []
            daemon._say_to_player = lambda pname, guest_entry, msg: said.append(f'{pname}:{msg}')

            mw = _forge_gear(daemon, host, 'Vex', frame_key='armor', quality=870)
            sup = _forge_gear(daemon, host, 'Vex', frame_key='lightsaber', quality=760)
            self.assertTrue(mgr.queue_gear_attune(daemon, g_vex, 'Vex', mw['craft_id'])[0])

            # 1. Baseline poll (shortRests=0) must NOT fire early; 0 -> 1 triggers keying & live item_attune!
            daemon._step_short_rest_attunement([g_vex])
            self.assertFalse(mgr.data['crafted_ledger'][mw['craft_id']]['attuned'])
            live_mw = next(it for it in host.bags['Vex'] if it['craftId'] == mw['craft_id'])
            self.assertEqual(live_mw['craftFlags'] & craft_mod.CRAFT_FLAG_ATTUNED, 0)

            g_vex['guest']['shortRests'] = 1
            daemon._step_short_rest_attunement([g_vex])
            mgr_led = mgr.data['crafted_ledger'][mw['craft_id']]
            self.assertTrue(mgr_led['attuned'])
            self.assertNotEqual(live_mw['craftFlags'] & craft_mod.CRAFT_FLAG_ATTUNED, 0)
            self.assertTrue(any('after short rest (2/3 keyed)' in line for line in said))

            # 2. Creature ID change (zone/reconnect) re-baselines without firing even if new creature reports higher shortRests.
            self.assertTrue(mgr.queue_gear_attune(daemon, g_vex, 'Vex', sup['craft_id'])[0])
            g_vex['guest']['id'] = 999
            g_vex['guest']['shortRests'] = 5
            said.clear()
            daemon._step_short_rest_attunement([g_vex])
            self.assertFalse(mgr.data['crafted_ledger'][sup['craft_id']]['attuned'])
            self.assertEqual(said, [])

            # 3. Genuine C++ item_attune rejection (e.g. non-requiring flag mismatch on host) rolls back ledger atomicity,
            # while legacy 'unknown sandbox op' hosts continue to preserve Phase 1 fallback compatibility.
            live_sup = next(it for it in host.bags['Vex'] if it['craftId'] == sup['craft_id'])
            live_sup['craftFlags'] &= ~craft_mod.CRAFT_FLAG_REQUIRES_ATTUNEMENT
            g_vex['guest']['shortRests'] = 6
            daemon._step_short_rest_attunement([g_vex])
            self.assertFalse(mgr.data['crafted_ledger'][sup['craft_id']]['attuned'])
            self.assertEqual(mgr.data['crafted_ledger'][sup['craft_id']]['flags'] & craft_mod.CRAFT_FLAG_ATTUNED, 0)

            # Re-queue against a simulated pre-Phase-2 legacy host -> stays attuned in Phase 1 fallback mode.
            host.simulate_legacy_no_item_attune = True
            self.assertTrue(mgr.queue_gear_attune(daemon, g_vex, 'Vex', sup['craft_id'])[0])
            g_vex['guest']['shortRests'] = 7
            daemon._step_short_rest_attunement([g_vex])
            self.assertTrue(mgr.data['crafted_ledger'][sup['craft_id']]['attuned'])

    def test_vendor_consignment_bazaar_reclaim_expiry_and_purchase_clear_attunement_and_transfer_owner(self) -> None:
        with tempfile.TemporaryDirectory() as td, _daemon_env(
            Path(td), enabled=True, vex_level=12, zone_id='tar_m02aa'
        ) as (host, daemon):
            g_vex, g_lyra = host.clients[0], host.clients[1]
            cmgr = daemon.craft_mgr
            vmgr = daemon.vendor_mgr

            def key_for(pname: str, g_entry: dict, frame_key: str, quality: int, ts: float) -> dict:
                item = _forge_gear(daemon, host, pname, frame_key=frame_key, quality=quality)
                self.assertTrue(cmgr.queue_gear_attune(daemon, g_entry, pname, item['craft_id'])[0])
                cmgr.complete_short_rest_attunement(daemon, g_entry, pname, now=ts)
                self.assertTrue(cmgr.data['crafted_ledger'][item['craft_id']]['attuned'])
                return item

            # 1. Consign keyed item -> ledger clears attunement; reclaim returns it unattuned.
            cw_rec = key_for('Vex', g_vex, 'armor', 870, 100.0)
            self.assertTrue(vmgr.rent_shelf(daemon, g_vex, 'Vex', vendor_id='hub_tar_m02aa', now_ts=100.0)[0])
            ok_c, msg_c = vmgr.consign_item(daemon, g_vex, 'Vex', cw_rec['craft_id'], 900, vendor_id='hub_tar_m02aa', now_ts=110.0)
            self.assertTrue(ok_c, msg_c)
            lid_rec = next(iter(vmgr.data['listings']))
            self.assertFalse(cmgr.data['crafted_ledger'][cw_rec['craft_id']]['attuned'])
            self.assertEqual(
                vmgr.data['listings'][lid_rec]['metadata']['forge_spec']['flags'] & craft_mod.CRAFT_FLAG_ATTUNED,
                0,
            )
            ok_r, msg_r = vmgr.reclaim_unsold(daemon, g_vex, 'Vex', lid_rec, vendor_id='hub_tar_m02aa', now_ts=120.0)
            self.assertTrue(ok_r, msg_r)
            reclaimed_it = next(it for it in host.bags['Vex'] if it['craftId'] == cw_rec['craft_id'])
            self.assertEqual(reclaimed_it['craftFlags'] & craft_mod.CRAFT_FLAG_ATTUNED, 0)

            # 2. Bazaar stall stock + tainted listing flags + expiry reap clears CRAFT_FLAG_ATTUNED in vault & claim_items.
            cw_exp = key_for('Vex', g_vex, 'robe', 870, 200.0)
            ok_d, msg_d = vmgr.buy_vendor_deed(daemon, g_vex, 'Vex', shop_name='Vex Forge', now_ts=200.0)
            self.assertTrue(ok_d, msg_d)
            vid = next(iter(vmgr.data['player_vendors']))
            ok_dep, msg_dep = vmgr.deploy_vendor(daemon, g_vex, 'Vex', vid, 'bazaar_stall', pad_index=1, zone_id='tar_m02aa', now_ts=210.0)
            self.assertTrue(ok_dep, msg_dep)
            ok_st, msg_st = vmgr.stock_vendor_item(daemon, g_vex, 'Vex', vid, cw_exp['craft_id'], 900, now_ts=220.0)
            self.assertTrue(ok_st, msg_st)
            lid_exp = next(
                lid for lid, r in vmgr.data['listings'].items()
                if r.get('status') == 'listed' and (r.get('metadata') or {}).get('craft_id') == cw_exp['craft_id']
            )
            with vmgr.lock:
                vmgr.data['listings'][lid_exp]['metadata']['forge_spec']['flags'] |= craft_mod.CRAFT_FLAG_ATTUNED
                vmgr.data['player_vendors'][vid]['lease_expires_at'] = 300.0
                vmgr._save_unlocked()
            vmgr.reap_expired_stalls(daemon, now_ts=300.0 + 48 * 3600 + 5.0)
            vault_item = next(
                b for b in daemon._ensure_player('Vex')['bank_items']
                if (b.get('metadata') or {}).get('craft_id') == cw_exp['craft_id']
            )
            self.assertEqual(vault_item['metadata']['forge_spec']['flags'] & craft_mod.CRAFT_FLAG_ATTUNED, 0)

            # Re-deploy Bazaar stall while Vex's persistent bank is full -> overflow goes to claim_items
            # AND keeps row['metadata'] synchronized so VendorManager.collect_earnings succeeds end-to-end!
            cw_claim = key_for('Vex', g_vex, 'armor', 870, 310.0)
            ok_dep2, msg_dep2 = vmgr.deploy_vendor(daemon, g_vex, 'Vex', vid, 'bazaar_stall', pad_index=1, zone_id='tar_m02aa', now_ts=315.0)
            self.assertTrue(ok_dep2, msg_dep2)
            ok_st2, msg_st2 = vmgr.stock_vendor_item(daemon, g_vex, 'Vex', vid, cw_claim['craft_id'], 900, now_ts=320.0)
            self.assertTrue(ok_st2, msg_st2)
            lid_claim = next(
                lid for lid, r in vmgr.data['listings'].items()
                if r.get('status') == 'listed' and (r.get('metadata') or {}).get('craft_id') == cw_claim['craft_id']
            )
            prec_vex = daemon._ensure_player('Vex', mark_dirty=True)
            fill_needed = econ_mod.max_bank_slots_for(prec_vex) - len(prec_vex.get('bank_items') or ())
            for idx_fill in range(max(0, fill_needed)):
                prec_vex['bank_items'].append({'resref': f'g_dummy_{idx_fill}', 'name': f'Dummy {idx_fill}', 'count': 1})
            daemon._dirty_players.add('Vex')
            daemon._save_players(names=['Vex'])
            with vmgr.lock:
                vmgr.data['listings'][lid_claim]['metadata']['forge_spec']['flags'] |= craft_mod.CRAFT_FLAG_ATTUNED
                vmgr.data['player_vendors'][vid]['lease_expires_at'] = 350.0
                vmgr._save_unlocked()
            vmgr.reap_expired_stalls(daemon, now_ts=350.0 + 48 * 3600 + 5.0)
            reaped_listing = vmgr.data['listings'][lid_claim]
            claimed_entry = vmgr.data['player_vendors'][vid]['claim_items'][0]
            self.assertEqual(reaped_listing['status'], 'reclaimed')
            self.assertEqual(
                claimed_entry['metadata']['forge_spec']['flags'] & craft_mod.CRAFT_FLAG_ATTUNED,
                0,
            )
            self.assertEqual(reaped_listing['metadata'], claimed_entry['metadata'])

            ok_col, msg_col = vmgr.collect_earnings(daemon, g_vex, 'Vex', vid, now_ts=350.0 + 48 * 3600 + 10.0)
            self.assertTrue(ok_col, msg_col)
            self.assertEqual(vmgr.data['player_vendors'][vid]['claim_items'], [])
            collected_it = next(it for it in host.bags['Vex'] if it.get('craftId') == cw_claim['craft_id'])
            self.assertEqual(collected_it['craftFlags'] & craft_mod.CRAFT_FLAG_ATTUNED, 0)

            # 3. Player-to-player purchase delivers unattuned, transfers ledger owner, and lets buyer re-key.
            cw_buy = key_for('Vex', g_vex, 'lightsaber', 760, 400.0)
            self.assertTrue(vmgr.consign_item(daemon, g_vex, 'Vex', cw_buy['craft_id'], 400, vendor_id='hub_tar_m02aa', now_ts=410.0)[0])
            lid_buy = next(
                lid for lid, r in vmgr.data['listings'].items()
                if r.get('status') == 'listed' and (r.get('metadata') or {}).get('craft_id') == cw_buy['craft_id']
            )
            ok_buy, msg_buy = vmgr.buy_from_vendor(daemon, g_lyra, 'Lyra', lid_buy, expected_vendor_id='hub_tar_m02aa', now_ts=420.0)
            self.assertTrue(ok_buy, msg_buy)
            lyra_bought = next(it for it in host.bags['Lyra'] if it.get('craftId') == cw_buy['craft_id'])
            self.assertEqual(lyra_bought['craftFlags'] & craft_mod.CRAFT_FLAG_ATTUNED, 0)
            self.assertEqual(lyra_bought['craftFlags'] & craft_mod.CRAFT_FLAG_REQUIRES_ATTUNEMENT, craft_mod.CRAFT_FLAG_REQUIRES_ATTUNEMENT)
            led_bought = cmgr.data['crafted_ledger'][cw_buy['craft_id']]
            self.assertEqual(led_bought['owner'], 'Lyra')
            self.assertFalse(led_bought['attuned'])
            self.assertTrue(cmgr.queue_gear_attune(daemon, g_lyra, 'Lyra', cw_buy['craft_id'])[0])
            cmgr.complete_short_rest_attunement(daemon, g_lyra, 'Lyra', now=430.0)
            self.assertTrue(cmgr.data['crafted_ledger'][cw_buy['craft_id']]['attuned'])

            # Crash-recovery settlement (`_load_unlocked(recover=True)`) on `'delivered'` forged listing
            # also transfers `crafted_ledger` ownership cleanly to the buyer via `vmgr._daemon`.
            cw_recov = key_for('Vex', g_vex, 'lightsaber', 760, 450.0)
            self.assertTrue(vmgr.consign_item(daemon, g_vex, 'Vex', cw_recov['craft_id'], 350, vendor_id='hub_tar_m02aa', now_ts=460.0)[0])
            lid_recov = next(
                lid for lid, r in vmgr.data['listings'].items()
                if r.get('status') == 'listed' and (r.get('metadata') or {}).get('craft_id') == cw_recov['craft_id']
            )
            with vmgr.lock:
                vmgr.data['listings'][lid_recov]['status'] = 'delivered'
                vmgr.data['listings'][lid_recov]['purchase'] = {
                    'id': 'recov1', 'buyer': 'Lyra', 'price': 350, 'fee': 17, 'at': 470.0, 'slots': 6,
                }
                vmgr._save_unlocked()
                vmgr._load_unlocked(recover=True)
            self.assertEqual(vmgr.data['listings'][lid_recov]['status'], 'sold_player')
            self.assertEqual(cmgr.data['crafted_ledger'][cw_recov['craft_id']]['owner'], 'Lyra')
            self.assertFalse(cmgr.data['crafted_ledger'][cw_recov['craft_id']]['attuned'])

            # 4. NPC buyer clears owner='' and attunement in crafted_ledger.
            cw_npc = key_for('Vex', g_vex, 'lightsaber', 760, 1000.0)
            self.assertTrue(vmgr.consign_item(daemon, g_vex, 'Vex', cw_npc['craft_id'], 100, vendor_id='hub_tar_m02aa', now_ts=1000.0)[0])
            npc_buys = vmgr.tick_npc_buyers(daemon, now_ts=5000.0)
            self.assertTrue(any((b.get('listing_id') and cmgr.data['crafted_ledger'][cw_npc['craft_id']]['owner'] == '') for b in npc_buys))
            self.assertFalse(cmgr.data['crafted_ledger'][cw_npc['craft_id']]['attuned'])

            # Post-commit CraftingConflict on ledger transfer logs cleanly without crashing player or NPC sales.
            from kotor_player2.crafting_storage import CraftingConflict
            cw_p_err = _forge_gear(daemon, host, 'Vex', frame_key='lightsaber', quality=760)
            cw_n_err = _forge_gear(daemon, host, 'Vex', frame_key='lightsaber', quality=760)
            self.assertTrue(vmgr.consign_item(daemon, g_vex, 'Vex', cw_p_err['craft_id'], 300, vendor_id='hub_tar_m02aa', now_ts=5010.0)[0])
            self.assertTrue(vmgr.consign_item(daemon, g_vex, 'Vex', cw_n_err['craft_id'], 100, vendor_id='hub_tar_m02aa', now_ts=5010.0)[0])
            lid_p_err = next(
                lid for lid, r in vmgr.data['listings'].items()
                if r.get('status') == 'listed' and (r.get('metadata') or {}).get('craft_id') == cw_p_err['craft_id']
            )
            admin_logs: list[str] = []
            daemon._log_admin = admin_logs.append
            orig_xfer = cmgr.transfer_forged_ownership
            cmgr.transfer_forged_ownership = lambda *_a, **_kw: (_ for _ in ()).throw(CraftingConflict('simulated conflict'))
            try:
                ok_perr, msg_perr = vmgr.buy_from_vendor(daemon, g_lyra, 'Lyra', lid_p_err, expected_vendor_id='hub_tar_m02aa', now_ts=5020.0)
                self.assertTrue(ok_perr, msg_perr)
                npc_err_buys = vmgr.tick_npc_buyers(daemon, now_ts=9500.0)
                self.assertEqual(len(npc_err_buys), 1)
            finally:
                cmgr.transfer_forged_ownership = orig_xfer
            self.assertTrue(any('forged owner transfer' in m for m in admin_logs))
            self.assertTrue(any('npc sale forged owner clear' in m for m in admin_logs))

            # 5. TradeManager.confirm refreshes live item metadata (item keyed AFTER add_item arrives unattuned to buyer).
            cw_tr = _forge_gear(daemon, host, 'Vex', frame_key='armor', quality=870)
            tmgr = econ_mod.TradeManager()
            online = {'vex': g_vex, 'lyra': g_lyra}
            self.assertTrue(tmgr.open_trade('Vex', 'Lyra')[0])
            self.assertTrue(tmgr.add_item(daemon, g_vex, 'Vex', cw_tr['craft_id'], 1)[0])
            self.assertTrue(cmgr.queue_gear_attune(daemon, g_vex, 'Vex', cw_tr['craft_id'])[0])
            cmgr.complete_short_rest_attunement(daemon, g_vex, 'Vex', now=5100.0)
            live_tr = next(it for it in host.bags['Vex'] if it['craftId'] == cw_tr['craft_id'])
            live_tr['durability'] = 65
            self.assertTrue(tmgr.confirm(daemon, 'Vex', online)[0])
            ok_tr2, msg_tr2 = tmgr.confirm(daemon, 'Lyra', online)
            self.assertTrue(ok_tr2, msg_tr2)
            lyra_tr = next(it for it in host.bags['Lyra'] if it.get('craftId') == cw_tr['craft_id'])
            self.assertEqual(lyra_tr['craftFlags'] & craft_mod.CRAFT_FLAG_ATTUNED, 0)
            self.assertEqual(lyra_tr['durability'], 65)
            self.assertEqual(cmgr.data['crafted_ledger'][cw_tr['craft_id']]['owner'], 'Lyra')
            self.assertFalse(cmgr.data['crafted_ledger'][cw_tr['craft_id']]['attuned'])

    def test_cold_boot_recovery_transfers_forged_ownership_and_preserves_admin_log(self) -> None:
        from kotor_player2.crafting_storage import CraftingConflict

        with tempfile.TemporaryDirectory() as td:
            with _daemon_env(Path(td), enabled=True, vex_level=12, zone_id='tar_m02aa') as (host1, daemon1):
                g_vex1 = host1.clients[0]
                cmgr1 = daemon1.craft_mgr
                vmgr1 = daemon1.vendor_mgr
                cw_boot = _forge_gear(daemon1, host1, 'Vex', frame_key='lightsaber', quality=760)
                self.assertTrue(cmgr1.queue_gear_attune(daemon1, g_vex1, 'Vex', cw_boot['craft_id'])[0])
                cmgr1.complete_short_rest_attunement(daemon1, g_vex1, 'Vex', now=100.0)
                self.assertTrue(vmgr1.rent_shelf(daemon1, g_vex1, 'Vex', vendor_id='hub_tar_m02aa', now_ts=100.0)[0])
                self.assertTrue(vmgr1.consign_item(daemon1, g_vex1, 'Vex', cw_boot['craft_id'], 350, vendor_id='hub_tar_m02aa', now_ts=110.0)[0])
                lid_boot = next(
                    lid for lid, r in vmgr1.data['listings'].items()
                    if r.get('status') == 'listed' and (r.get('metadata') or {}).get('craft_id') == cw_boot['craft_id']
                )
                with vmgr1.lock:
                    vmgr1.data['listings'][lid_boot]['status'] = 'delivered'
                    vmgr1.data['listings'][lid_boot]['purchase'] = {
                        'id': 'bootrec1', 'buyer': 'Lyra', 'price': 350, 'fee': 17, 'at': 120.0, 'slots': 6,
                    }
                    vmgr1._save_unlocked()

            # Fresh cold boot on crashed cluster.db must transfer ledger ownership cleanly during __init__!
            with _daemon_env(Path(td), enabled=True, vex_level=12, zone_id='tar_m02aa') as (host2, daemon2):
                self.assertEqual(daemon2.vendor_mgr.data['listings'][lid_boot]['status'], 'sold_player')
                self.assertEqual(daemon2.craft_mgr.data['crafted_ledger'][cw_boot['craft_id']]['owner'], 'Lyra')
                self.assertFalse(daemon2.craft_mgr.data['crafted_ledger'][cw_boot['craft_id']]['attuned'])

                # Seed another crashed `'delivered'` listing and simulate CraftingConflict on the next cold boot:
                # boot-time admin log must survive SandboxServerDaemon.__init__ without being reset afterward.
                g_vex2 = host2.clients[0]
                cw_err = _forge_gear(daemon2, host2, 'Vex', frame_key='armor', quality=870)
                self.assertTrue(daemon2.vendor_mgr.consign_item(daemon2, g_vex2, 'Vex', cw_err['craft_id'], 400, vendor_id='hub_tar_m02aa', now_ts=200.0)[0])
                lid_err = next(
                    lid for lid, r in daemon2.vendor_mgr.data['listings'].items()
                    if r.get('status') == 'listed' and (r.get('metadata') or {}).get('craft_id') == cw_err['craft_id']
                )
                with daemon2.vendor_mgr.lock:
                    daemon2.vendor_mgr.data['listings'][lid_err]['status'] = 'delivered'
                    daemon2.vendor_mgr.data['listings'][lid_err]['purchase'] = {
                        'id': 'booterr1', 'buyer': 'Lyra', 'price': 400, 'fee': 20, 'at': 210.0, 'slots': 6,
                    }
                    daemon2.vendor_mgr._save_unlocked()

            with patch.object(
                craft_mod.CraftingManager,
                'transfer_forged_ownership',
                side_effect=CraftingConflict('simulated cold-boot conflict'),
            ):
                with _daemon_env(Path(td), enabled=True, vex_level=12, zone_id='tar_m02aa') as (_, daemon3):
                    self.assertTrue(
                        any('forged owner transfer' in msg and 'CraftingConflict' in msg for msg in daemon3.events),
                        daemon3.events,
                    )

    def test_plain_non_reentrant_shared_lock_consign_buy_bank_and_cold_boot_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            plain_lock1 = threading.Lock()
            with _daemon_env(
                Path(td), enabled=True, vex_level=12, zone_id='tar_m02aa', shared_players_lock=plain_lock1
            ) as (host1, daemon1):
                g_vex1, g_lyra1 = host1.clients[0], host1.clients[1]
                cmgr1, vmgr1 = daemon1.craft_mgr, daemon1.vendor_mgr
                daemon1._ensure_player('Vex', mark_dirty=True)
                daemon1._ensure_player('Lyra', mark_dirty=True)
                daemon1._save_players(names=['Vex', 'Lyra'])

                # Consign + buy under plain threading.Lock() must not self-deadlock.
                cw1 = _forge_gear(daemon1, host1, 'Vex', frame_key='lightsaber', quality=760)
                self.assertTrue(cmgr1.queue_gear_attune(daemon1, g_vex1, 'Vex', cw1['craft_id'])[0])
                cmgr1.complete_short_rest_attunement(daemon1, g_vex1, 'Vex', now=100.0)
                self.assertTrue(vmgr1.rent_shelf(daemon1, g_vex1, 'Vex', vendor_id='hub_tar_m02aa', now_ts=100.0)[0])
                ok_c, msg_c = vmgr1.consign_item(daemon1, g_vex1, 'Vex', cw1['craft_id'], 400, vendor_id='hub_tar_m02aa', now_ts=110.0)
                self.assertTrue(ok_c, msg_c)
                lid1 = next(
                    lid for lid, r in vmgr1.data['listings'].items()
                    if r.get('status') == 'listed' and (r.get('metadata') or {}).get('craft_id') == cw1['craft_id']
                )
                ok_b, msg_b = vmgr1.buy_from_vendor(daemon1, g_lyra1, 'Lyra', lid1, expected_vendor_id='hub_tar_m02aa', now_ts=120.0)
                self.assertTrue(ok_b, msg_b)
                self.assertEqual(cmgr1.data['crafted_ledger'][cw1['craft_id']]['owner'], 'Lyra')
                self.assertFalse(cmgr1.data['crafted_ledger'][cw1['craft_id']]['attuned'])

                # Re-key -> bank deposit -> bank withdraw under plain threading.Lock().
                self.assertTrue(cmgr1.queue_gear_attune(daemon1, g_lyra1, 'Lyra', cw1['craft_id'])[0])
                cmgr1.complete_short_rest_attunement(daemon1, g_lyra1, 'Lyra', now=130.0)
                ok_dep, msg_dep = econ_mod.bank_deposit(daemon1, g_lyra1, 'Lyra', cw1['craft_id'], 1)
                self.assertTrue(ok_dep, msg_dep)
                self.assertFalse(cmgr1.data['crafted_ledger'][cw1['craft_id']]['attuned'])
                ok_wdr, msg_wdr = econ_mod.bank_withdraw(daemon1, g_lyra1, 'Lyra', '#1', 1)
                self.assertTrue(ok_wdr, msg_wdr)
                lyra_wdr = next(it for it in host1.bags['Lyra'] if it.get('craftId') == cw1['craft_id'])
                self.assertEqual(lyra_wdr['craftFlags'] & craft_mod.CRAFT_FLAG_ATTUNED, 0)

                # Stock on Bazaar stall under plain threading.Lock().
                cw_baz = _forge_gear(daemon1, host1, 'Vex', frame_key='armor', quality=870)
                self.assertTrue(cmgr1.queue_gear_attune(daemon1, g_vex1, 'Vex', cw_baz['craft_id'])[0])
                cmgr1.complete_short_rest_attunement(daemon1, g_vex1, 'Vex', now=140.0)
                self.assertTrue(vmgr1.buy_vendor_deed(daemon1, g_vex1, 'Vex', shop_name='Plain Lock Stall', now_ts=140.0)[0])
                vid = next(iter(vmgr1.data['player_vendors']))
                self.assertTrue(vmgr1.deploy_vendor(daemon1, g_vex1, 'Vex', vid, 'bazaar_stall', pad_index=1, zone_id='tar_m02aa', now_ts=145.0)[0])
                self.assertTrue(vmgr1.stock_vendor_item(daemon1, g_vex1, 'Vex', vid, cw_baz['craft_id'], 600, now_ts=150.0)[0])
                self.assertFalse(cmgr1.data['crafted_ledger'][cw_baz['craft_id']]['attuned'])

                # Crash after `'delivered'` commit, then cold-boot with plain threading.Lock()!
                cw_boot = _forge_gear(daemon1, host1, 'Vex', frame_key='lightsaber', quality=760)
                self.assertTrue(cmgr1.queue_gear_attune(daemon1, g_vex1, 'Vex', cw_boot['craft_id'])[0])
                cmgr1.complete_short_rest_attunement(daemon1, g_vex1, 'Vex', now=160.0)
                self.assertTrue(vmgr1.consign_item(daemon1, g_vex1, 'Vex', cw_boot['craft_id'], 350, vendor_id='hub_tar_m02aa', now_ts=170.0)[0])
                lid_boot = next(
                    lid for lid, r in vmgr1.data['listings'].items()
                    if r.get('status') == 'listed' and (r.get('metadata') or {}).get('craft_id') == cw_boot['craft_id']
                )
                with vmgr1.lock:
                    vmgr1.data['listings'][lid_boot]['status'] = 'delivered'
                    vmgr1.data['listings'][lid_boot]['purchase'] = {
                        'id': 'plainboot1', 'buyer': 'Lyra', 'price': 350, 'fee': 17, 'at': 180.0, 'slots': 6,
                    }
                    vmgr1._save_unlocked()

            plain_lock2 = threading.Lock()
            with _daemon_env(
                Path(td), enabled=True, vex_level=12, zone_id='tar_m02aa', shared_players_lock=plain_lock2
            ) as (_, daemon2):
                self.assertEqual(daemon2.vendor_mgr.data['listings'][lid_boot]['status'], 'sold_player')
                self.assertEqual(daemon2.craft_mgr.data['crafted_ledger'][cw_boot['craft_id']]['owner'], 'Lyra')
                self.assertFalse(daemon2.craft_mgr.data['crafted_ledger'][cw_boot['craft_id']]['attuned'])

    def test_plain_lock_crafting_locker_market_and_trade_rollback_preserves_keyed_bit(self) -> None:
        from kotor_player2 import vendor_purchase

        with tempfile.TemporaryDirectory() as td:
            plain_lock = threading.Lock()
            with _daemon_env(
                Path(td), enabled=True, vex_level=12, zone_id='tar_m02aa', shared_players_lock=plain_lock
            ) as (host, daemon):
                g_vex, g_lyra = host.clients[0], host.clients[1]
                cmgr, vmgr = daemon.craft_mgr, daemon.vendor_mgr
                daemon._ensure_player('Vex', mark_dirty=True)
                daemon._ensure_player('Lyra', mark_dirty=True)
                daemon._save_players(names=['Vex', 'Lyra'])

                # Seed essence, schematic scroll, and subcomponent under plain threading.Lock().
                self.assertTrue(cmgr.grant_essence('Vex', 'keen_edge', 3)[0])
                self.assertTrue(cmgr.grant_schematic_scroll('Vex', 'blueprint_sun_crusher_saber', 1)[0])
                with cmgr.lock:
                    cmgr._load_unlocked()
                    rec = cmgr._ensure_crafter_unlocked('Vex')
                    rec['subcomponents'].append({
                        'sub_id': 'sc_plain_1',
                        'kind': 'emitter_matrix',
                        'name': 'Lightsaber Emitter Matrix',
                        'family': 'lightsaber',
                        'slot_idx': 0,
                        'quality': 760,
                        'stats': {'conductivity': 780, 'density': 740, 'resonance': 750, 'stability': 760},
                    })
                    cmgr._save_unlocked()

                self.assertTrue(vmgr.rent_shelf(daemon, g_vex, 'Vex', vendor_id='hub_tar_m02aa', now_ts=100.0)[0])

                # 1. Plain-Lock consign + buy_from_vendor on non-BoP essence.
                ok_ce, msg_ce = vmgr.consign_item(daemon, g_vex, 'Vex', 'keen_edge', 150, vendor_id='hub_tar_m02aa', now_ts=110.0)
                self.assertTrue(ok_ce, msg_ce)
                lid_ce = next(
                    lid for lid, r in vmgr.data['listings'].items()
                    if r.get('status') == 'listed' and (r.get('metadata') or {}).get('essence_id') == 'keen_edge'
                )
                ok_be, msg_be = vmgr.buy_from_vendor(daemon, g_lyra, 'Lyra', lid_ce, expected_vendor_id='hub_tar_m02aa', now_ts=120.0)
                self.assertTrue(ok_be, msg_be)
                self.assertEqual(cmgr.data['players']['lyra']['essences'].get('keen_edge'), 1)

                # 2. Plain-Lock consign + reclaim_unsold on schematic scroll and subcomponent.
                ok_cs, msg_cs = vmgr.consign_item(
                    daemon, g_vex, 'Vex', 'blueprint_sun_crusher_saber', 220, vendor_id='hub_tar_m02aa', now_ts=130.0
                )
                self.assertTrue(ok_cs, msg_cs)
                lid_cs = next(
                    lid for lid, r in vmgr.data['listings'].items()
                    if r.get('status') == 'listed' and (r.get('metadata') or {}).get('blueprint_id') == 'blueprint_sun_crusher_saber'
                )
                ok_rs, msg_rs = vmgr.reclaim_unsold(daemon, g_vex, 'Vex', lid_cs, vendor_id='hub_tar_m02aa', now_ts=140.0)
                self.assertTrue(ok_rs, msg_rs)
                self.assertEqual(cmgr.data['players']['vex']['schematic_scrolls'].get('blueprint_sun_crusher_saber'), 1)

                ok_csub, msg_csub = vmgr.consign_item(
                    daemon, g_vex, 'Vex', 'sc_plain_1', 180, vendor_id='hub_tar_m02aa', now_ts=150.0
                )
                self.assertTrue(ok_csub, msg_csub)
                lid_csub = next(
                    lid for lid, r in vmgr.data['listings'].items()
                    if r.get('status') == 'listed' and ((r.get('metadata') or {}).get('subcomponent') or {}).get('sub_id') == 'sc_plain_1'
                )
                ok_rsub, msg_rsub = vmgr.reclaim_unsold(daemon, g_vex, 'Vex', lid_csub, vendor_id='hub_tar_m02aa', now_ts=160.0)
                self.assertTrue(ok_rsub, msg_rsub)
                self.assertTrue(any(s.get('sub_id') == 'sc_plain_1' for s in cmgr.data['players']['vex']['subcomponents']))

                # 3. Plain-Lock save_listing failure rollback in both consign_item and stock_vendor_item.
                self.assertTrue(vmgr.buy_vendor_deed(daemon, g_vex, 'Vex', shop_name='Essence Stall', now_ts=170.0)[0])
                vid = next(iter(vmgr.data['player_vendors']))
                self.assertTrue(vmgr.deploy_vendor(daemon, g_vex, 'Vex', vid, 'bazaar_stall', pad_index=1, zone_id='tar_m02aa', now_ts=175.0)[0])
                before_ess = int(cmgr.data['players']['vex']['essences'].get('keen_edge') or 0)
                with patch.object(vendor_purchase, 'save_listing', side_effect=RuntimeError('simulated save abort')):
                    ok_fail_c, msg_fail_c = vmgr.consign_item(
                        daemon, g_vex, 'Vex', 'keen_edge', 150, vendor_id='hub_tar_m02aa', now_ts=180.0
                    )
                    ok_fail_s, msg_fail_s = vmgr.stock_vendor_item(
                        daemon, g_vex, 'Vex', vid, 'keen_edge', 160, now_ts=185.0
                    )
                self.assertFalse(ok_fail_c)
                self.assertFalse(ok_fail_s)
                self.assertIn('item returned', msg_fail_c)
                self.assertIn('returned item', msg_fail_s)
                self.assertEqual(int(cmgr.data['players']['vex']['essences'].get('keen_edge') or 0), before_ess)

                # 4. TradeManager.confirm mid-trade failure rollback must keep sender's live CRAFT_FLAG_ATTUNED matching ledger.
                cw_rb = _forge_gear(daemon, host, 'Vex', frame_key='armor', quality=870)
                self.assertTrue(cmgr.queue_gear_attune(daemon, g_vex, 'Vex', cw_rb['craft_id'])[0])
                cmgr.complete_short_rest_attunement(daemon, g_vex, 'Vex', now=200.0)
                tmgr = econ_mod.TradeManager()
                online = {'vex': g_vex, 'lyra': g_lyra}
                self.assertTrue(tmgr.open_trade('Vex', 'Lyra')[0])
                self.assertTrue(tmgr.add_item(daemon, g_vex, 'Vex', cw_rb['craft_id'], 1)[0])
                self.assertTrue(tmgr.confirm(daemon, 'Vex', online)[0])

                orig_op = daemon._sandbox_op
                lyra_tref = str(int(g_lyra['id']))

                def _fail_lyra_forge(op, *args):
                    if op == 'forge_item' and args and str(args[0]) == lyra_tref:
                        raise RuntimeError('simulated buyer delivery failure')
                    return orig_op(op, *args)

                daemon._sandbox_op = _fail_lyra_forge
                try:
                    ok_tr_fail, msg_tr_fail = tmgr.confirm(daemon, 'Lyra', online)
                finally:
                    daemon._sandbox_op = orig_op

                self.assertFalse(ok_tr_fail, msg_tr_fail)
                vex_restored = next(it for it in host.bags['Vex'] if it.get('craftId') == cw_rb['craft_id'])
                self.assertNotEqual(vex_restored['craftFlags'] & craft_mod.CRAFT_FLAG_ATTUNED, 0)
                self.assertTrue(cmgr.data['crafted_ledger'][cw_rb['craft_id']]['attuned'])
                self.assertEqual(cmgr.data['crafted_ledger'][cw_rb['craft_id']]['owner'], 'Vex')


if __name__ == '__main__':
    unittest.main()
