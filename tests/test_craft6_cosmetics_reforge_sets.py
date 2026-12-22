"""Tests for `CRAFT-6` Phase 1: Cosmetic Model Selection, Socket Reforging / Purifier & 2pc/4pc Set Synergies."""
from __future__ import annotations

import base64
import json
from pathlib import Path
import struct
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kotor_player2 import (  # noqa: E402
    games,
    mmo_crafting as craft_mod,
    sandbox_server as srv_mod,
    settings_page,
)


class _Craft6FakeHost:
    def __init__(self):
        self.commands: list[str] = []
        self.menus: list[tuple[str, dict]] = []
        self.clients: list[dict] = []
        self.wallets: dict[str, int] = {}
        self.bags: dict[str, list[dict]] = {}
        self.fail_next_forge = False
        self.next_id = 800
        self._lock = threading.RLock()

    def register_player(self, name: str, cid: int, *, credits: int = 8000, level: int = 12):
        self.wallets[name] = credits
        self.bags[name] = [
            {'resref': 'g_a_clothes01', 'name': 'Clothing', 'stack': 1, 'equipped': True, 'slot': 1},
        ]
        self.clients.append({
            'id': cid,
            'name': name,
            'guest': {
                'id': 200 + cid,
                'name': name,
                'level': level,
                'credits': credits,
                'position': [10.0, 10.0, 0.0],
                'classes': [{'class': 0, 'level': level}],
            },
        })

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
            if op == 'send_menu':
                spec = json.loads(base64.b64decode(parts[3]).decode('utf-8'))
                self.menus.append((parts[2], spec))
                return {'ok': True, 'output': [json.dumps({'ok': True})]}
            if op == 'inventory':
                c = self._find_client(parts[2])
                if not c:
                    raise RuntimeError('no such player')
                pn = c['name']
                return {'ok': True, 'output': [json.dumps({'ok': True, 'guest': pn, 'credits': self.wallets[pn], 'items': list(self.bags[pn])})]}
            if op == 'grant':
                c = self._find_client(parts[2])
                if not c:
                    raise RuntimeError('no such player')
                pn = c['name']
                cr_delta = int(parts[4])
                if self.wallets[pn] + cr_delta < 0:
                    raise RuntimeError('insufficient credits')
                self.wallets[pn] += cr_delta
                c['guest']['credits'] = self.wallets[pn]
                return {'ok': True, 'output': [json.dumps({'ok': True, 'guest': pn, 'credits': self.wallets[pn], 'items': [], 'skipped': []})]}
            if op == 'take_item':
                c = self._find_client(parts[2])
                if not c:
                    raise RuntimeError('no such player')
                pn = c['name']
                rr = parts[3].strip().lower()
                qty = int(parts[4]) if len(parts) > 4 else 1
                target_cid = parts[5].strip() if len(parts) > 5 else ''
                removed = 0
                new_bag = []
                for it in self.bags[pn]:
                    matches = (
                        removed < qty
                        and not it.get('equipped')
                        and it['resref'] == rr
                        and (str(it.get('craftId') or '').lower() == target_cid.lower() if target_cid else not str(it.get('craftId') or ''))
                    )
                    if matches:
                        removed += 1
                    else:
                        new_bag.append(it)
                if removed < qty:
                    raise RuntimeError(f'insufficient {rr}')
                self.bags[pn] = new_bag
                return {'ok': True, 'output': [json.dumps({'ok': True, 'removed': removed})]}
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
                rec = {
                    'id': self.next_id,
                    'resref': spec['resref'].lower(),
                    'name': spec['name'],
                    'stack': 1,
                    'equipped': equip_now,
                    'slot': 4 if equip_now else 255,
                    'craftId': spec['craft_id'],
                    'makerMark': spec.get('maker_mark', ''),
                    'craftFlags': int(spec.get('flags', 0)),
                    'durability': dur,
                    'model_var': int(spec.get('model_var', -1)),
                    'attenuated': dur < 20,
                    'props': list(spec.get('props') or []),
                }
                self.bags[pn].append(rec)
                return {
                    'ok': True,
                    'output': [json.dumps({
                        'ok': True,
                        'guest': pn,
                        'id': self.next_id,
                        'resref': rec['resref'],
                        'craftId': rec['craftId'],
                        'name': rec['name'],
                        'durability': dur,
                        'attenuated': dur < 20,
                    })],
                }
            return {'ok': True, 'output': [json.dumps({'ok': True})]}

    def state(self, what):
        with self._lock:
            if what == 'netstatus':
                return {'connected': True, 'clients': list(self.clients), 'legends': []}
            if what == 'players':
                return {'players': []}
            if what == 'party':
                return {'members': []}
            return {}


def _read_chitin_utis(game_dir: Path) -> set[str]:
    data = (game_dir / 'chitin.key').read_bytes()
    _bc, key_cnt, _bo, key_off = struct.unpack_from('<IIII', data, 8)
    utis: set[str] = set()
    for i in range(key_cnt):
        off = key_off + i * 22
        rr = data[off:off + 16].split(b'\x00', 1)[0].decode('ascii', 'ignore').lower()
        rtype = struct.unpack_from('<H', data, off + 16)[0]
        if rtype == 2025:
            utis.add(rr)
    return utis


def _complete_synthesis(daemon, guest, pname: str, cmgr: craft_mod.CraftingManager, *, corrupt: bool = False) -> dict:
    for _ in range(9):
        sess = cmgr.sessions.get(pname.lower())
        if not isinstance(sess, dict):
            break
        stab = int(sess.get('stability', 60))
        prog = int(sess.get('progress', 0))
        if corrupt:
            if stab > 12 and prog < 70:
                act = 'overcharge'
            elif stab > -2 and prog >= 55:
                act = 'overcharge' if stab >= 15 else 'tune'
            elif stab < -15 and prog < 75 and int(sess.get('stabilize_left', 0)) > 0:
                act = 'stabilize'
            elif stab >= 0:
                act = 'tune'
            else:
                act = 'weld'
        else:
            act = 'finalize' if prog >= 100 else ('weld' if prog >= 65 or stab < 25 else 'tune')
            if stab < 15 and int(sess.get('stabilize_left', 0)) > 0:
                act = 'stabilize'
        _ok, msg, pl = cmgr.advance_synthesis_session(daemon, guest, pname, act)
        if isinstance(pl, dict) and pl.get('craft_id'):
            return pl
    raise AssertionError(f'Synthesis failed to finish cleanly for {pname}')


class Craft6CosmeticsReforgeAndSetsTests(unittest.TestCase):
    def _make_daemon(self, tmp: Path, *, zone_id: str = 'danm13', gear_attunement_enabled: bool = False):
        host = _Craft6FakeHost()
        host.register_player('Vex', 1, credits=10000, level=12)
        host.register_player('Lyra', 2, credits=8000, level=12)
        cfg = srv_mod.SandboxServerConfig(
            zone_id=zone_id,
            galaxy_mode='combined',
            bot_count=0,
            gear_attunement_enabled=gear_attunement_enabled,
        ).clean()
        daemon = srv_mod.SandboxServerDaemon(ROOT, host, tmp, cfg, seed=77)
        daemon.messages = []
        daemon._say = lambda txt: daemon.messages.append(str(txt))
        daemon.craft_mgr = craft_mod.CraftingManager(tmp, server_seed=77, lock=daemon.shared_players_lock)
        return host, daemon

    def test_cosmetic_variants_chitin_key_and_zero_stat_variance(self):
        # 1. Verify every K1 & K2 resref in COSMETIC_VARIANTS exists in retail chitin.key (if installed locally)
        for gid in ('k1', 'k2'):
            dirs = [d for d in games.candidates_for(gid) if games.check_game_source(gid, d) is None]
            if not dirs:
                continue
            utis = _read_chitin_utis(Path(dirs[0]))
            rkey = 'k2_resref' if gid == 'k2' else 'k1_resref'
            for fkey, variants in craft_mod.COSMETIC_VARIANTS.items():
                for ckey, meta in variants.items():
                    self.assertIn(meta[rkey], utis, f'{gid}:{fkey}:{ckey} resref {meta[rkey]} missing in chitin.key')

        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td), zone_id='danm13')
            vex = host.clients[0]
            cmgr: craft_mod.CraftingManager = daemon.craft_mgr
            stats = {'conductivity': 800, 'density': 750, 'resonance': 780, 'stability': 700}
            for fam in ('ore', 'crystal', 'techparts', 'biopolymer'):
                cmgr.add_material_lot('Vex', fam, 'Korriban', stats, 24)

            # Negative checks: unknown cosmetic_id and unverified (resref, model_var) pairs
            ok_bad, msg_bad, _ = craft_mod.resolve_cosmetic_variant('lightsaber', 'rainbow_blaster')
            self.assertFalse(ok_bad)
            self.assertIn('Unknown cosmetic', msg_bad)
            ok_sess_bad, _, _ = cmgr.start_synthesis_session('Vex', 'lightsaber', cosmetic_id='rainbow_blaster', seed=1)
            self.assertFalse(ok_sess_bad)

            for args in (
                ('lightsaber', 'g_w_lghtsbr01', 99),
                ('armor', 'g_a_class6009', -1),
                ('blaster', 'g_w_lghtsbr05', 5),
            ):
                self.assertFalse(craft_mod.validate_cosmetic_pair(*args)[0])
            self.assertTrue(
                craft_mod.validate_cosmetic_pair('armor', 'g_a_class6001', -1, texture_var=3)[0]
            )
            self.assertFalse(
                craft_mod.validate_cosmetic_pair('armor', 'g_a_class6001', -1, texture_var=99)[0]
            )
            self.assertFalse(
                craft_mod.validate_cosmetic_pair('armor', 'g_a_class6001', -1, texture_var='bad')[0]
            )

            # Armor cosmetic variant propagates texture_var & set_planet into forge_spec and preserves them on reforge
            cmgr.grant_salvage_core('Vex', 'salvage_core_t1', 1)
            cmgr.grant_essence('Vex', 'beskar_weave', 1)
            for k in ('underlay_weave', 'overlay_plating', 'utility_harness'):
                self.assertTrue(cmgr.craft_subcomponent(daemon, vex, 'Vex', k)[0])
            ok_arm, err_arm, _ = cmgr.start_synthesis_session('Vex', 'armor', cosmetic_id='sith_obsidian', seed=17)
            self.assertTrue(ok_arm, err_arm)
            arm_led = _complete_synthesis(daemon, vex, 'Vex', cmgr, corrupt=False)
            self.assertEqual(arm_led['forge_spec'].get('texture_var'), 3)
            self.assertEqual(arm_led['forge_spec'].get('set_planet'), 'Korriban')
            ok_arf, err_arf, arf_led = cmgr.reforge_crafted_item(
                daemon, vex, 'Vex', arm_led['craft_id'], mode='essence', new_essence_id='beskar_weave',
            )
            self.assertTrue(ok_arf, err_arf)
            self.assertEqual(arf_led['forge_spec'].get('texture_var'), 3)
            self.assertEqual(arf_led['forge_spec'].get('set_planet'), 'Korriban')

            # Forge Guardian Blue Blade vs Master Violet Blade with identical seed/inputs -> IDENTICAL stats!
            forged = {}
            for color in ('blue', 'violet'):
                for k in ('emitter_matrix', 'focusing_chamber', 'power_core'):
                    self.assertTrue(cmgr.craft_subcomponent(daemon, vex, 'Vex', k)[0])
                ok_s, _, _ = cmgr.start_synthesis_session('Vex', 'lightsaber', cosmetic_id=color, seed=42)
                self.assertTrue(ok_s)
                led = _complete_synthesis(daemon, vex, 'Vex', cmgr, corrupt=False)
                forged[color] = led

            self.assertEqual(forged['blue']['resref'], 'g_w_lghtsbr01')
            self.assertEqual(forged['blue']['forge_spec']['model_var'], 1)
            self.assertEqual(forged['violet']['resref'], 'g_w_lghtsbr05')
            self.assertEqual(forged['violet']['forge_spec']['model_var'], 5)
            self.assertEqual(forged['blue']['props'], forged['violet']['props'])
            self.assertEqual(forged['violet']['set_planet'], 'Korriban')

    def test_reforge_essence_craft8_grade_purify_gear2_ion_gear3_unkey_and_rollback(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td), zone_id='danm13', gear_attunement_enabled=True)
            vex = host.clients[0]
            cmgr: craft_mod.CraftingManager = daemon.craft_mgr
            hi_stats = {'conductivity': 860, 'density': 820, 'resonance': 850, 'stability': 760}
            for fam in ('ore', 'crystal', 'techparts', 'biopolymer'):
                cmgr.add_material_lot('Vex', fam, 'Korriban', hi_stats, 40)
            cmgr.learn_specialization(daemon, vex, 'Vex', 'artifice')
            cmgr.learn_specialization(daemon, vex, 'Vex', 'armormech')
            cmgr.grant_salvage_core('Vex', 'salvage_core_t1', 5)
            cmgr.grant_essence('Vex', 'bright_crystal', 2)
            cmgr.grant_essence('Vex', 'biting_crystal', 2)
            cmgr.grant_essence('Vex', 'keen_edge', 2)
            cmgr.grant_essence('Vex', 'ion_capacitor', 2)
            cmgr.grant_essence('Vex', 'shocking_essence', 2)

            # 1. CRAFT-8 graded saber essence swap preserves crystal_grade + crystal_dc + Maker's Mark, clears GEAR-3 keying
            for k in ('emitter_matrix', 'focusing_chamber', 'power_core'):
                cmgr.craft_subcomponent(daemon, vex, 'Vex', k)
            self.assertTrue(cmgr.start_synthesis_session('Vex', 'lightsaber', essence_id='bright_crystal', seed=5)[0])
            saber = _complete_synthesis(daemon, vex, 'Vex', cmgr, corrupt=False)
            scid = saber['craft_id']
            old_grade = saber['crystal_grade']
            old_dc = saber['crystal_dc']
            self.assertTrue(old_grade)
            # Key the saber via short rest first
            self.assertTrue(cmgr.queue_gear_attune(daemon, vex, 'Vex', scid)[0])
            keyed_ids, _ = cmgr.complete_short_rest_attunement(daemon, vex, 'Vex', now=100.0)
            self.assertEqual(keyed_ids, [scid])

            ok_rf, msg_rf, rf_led = cmgr.reforge_crafted_item(
                daemon, vex, 'Vex', scid, mode='essence', new_essence_id='biting_crystal',
            )
            self.assertTrue(ok_rf, msg_rf)
            self.assertEqual(rf_led['crystal_grade'], old_grade)
            self.assertEqual(rf_led['crystal_dc'], old_dc)
            self.assertEqual(rf_led['maker_mark'], saber['maker_mark'])
            self.assertEqual(rf_led['essence_id'], 'biting_crystal')
            self.assertIn('Biting', rf_led['name'])
            self.assertTrue(rf_led['name'].startswith(old_grade))
            self.assertFalse(rf_led['attuned'])
            self.assertEqual(rf_led['flags'] & craft_mod.CRAFT_FLAG_ATTUNED, 0)
            self.assertTrue(rf_led['flags'] & craft_mod.CRAFT_FLAG_REQUIRES_ATTUNEMENT)
            on_hits = [p for p in rf_led['props'] if p.get('kind') == 'on_hit']
            self.assertEqual(on_hits[0]['subtype'], 'attack_disadvantage')
            self.assertEqual(on_hits[0]['value'], old_dc)

            # 2. Corrupted Over-Tuning Purifier removes BOTH drawbacks AND Tier-S Corrupted stats!
            for k in ('emitter_matrix', 'focusing_chamber', 'power_core'):
                cmgr.craft_subcomponent(daemon, vex, 'Vex', k)
            self.assertTrue(cmgr.start_synthesis_session('Vex', 'lightsaber', essence_id='keen_edge', seed=6)[0])
            corr_saber = _complete_synthesis(daemon, vex, 'Vex', cmgr, corrupt=True)
            ccid = corr_saber['craft_id']
            self.assertEqual(corr_saber['tier'], 'Corrupted')
            self.assertTrue(any(p.get('kind') == 'massive_criticals' for p in corr_saber['props']))
            self.assertTrue(any(p.get('kind') == 'decreased_ac' for p in corr_saber['props']))

            ok_pu, msg_pu, pu_led = cmgr.reforge_crafted_item(daemon, vex, 'Vex', ccid, mode='purify')
            self.assertTrue(ok_pu, msg_pu)
            self.assertEqual(pu_led['flags'] & craft_mod.CRAFT_FLAG_CORRUPTED, 0)
            self.assertNotEqual(pu_led['tier'], 'Corrupted')
            self.assertFalse(any(p.get('kind') == 'massive_criticals' for p in pu_led['props']))
            self.assertFalse(any(p.get('kind') == 'decreased_ac' for p in pu_led['props']))
            self.assertFalse(any(p.get('kind') == 'damage_vulnerability' and p.get('subtype') != 'ion' for p in pu_led['props']))

            # Corrupted armor purify also strips +3 Corrupted ability_bonus + decreased_save + energy vulnerability
            for k in ('underlay_weave', 'overlay_plating', 'utility_harness'):
                cmgr.craft_subcomponent(daemon, vex, 'Vex', k)
            self.assertTrue(cmgr.start_synthesis_session('Vex', 'armor', seed=9)[0])
            corr_arm = _complete_synthesis(daemon, vex, 'Vex', cmgr, corrupt=True)
            acid = corr_arm['craft_id']
            self.assertTrue(any(p.get('kind') == 'ability_bonus' and p.get('subtype') == 'str' for p in corr_arm['props']))
            # Attach GEAR-2 ion side effects onto the ledger + live item before purify/reforge, and key it
            ion_edges = [
                {'kind': 'save_edge', 'subtype': 'vs_ion', 'value': 'dis'},
                {'kind': 'damage_vulnerability', 'subtype': 'ion', 'value': 50},
            ]
            # Remove one prop if already 6 so ion side effects fit inside 6-prop engine ceiling
            with cmgr.lock:
                cmgr._load_unlocked()
                cmgr.data['crafted_ledger'][acid]['props'] = cmgr.data['crafted_ledger'][acid]['props'][:4] + ion_edges
                cmgr.data['crafted_ledger'][acid]['forge_spec']['props'] = list(cmgr.data['crafted_ledger'][acid]['props'])
                cmgr.data['crafted_ledger'][acid]['requires_attunement'] = True
                cmgr.data['crafted_ledger'][acid]['attuned'] = True
                cmgr.data['crafted_ledger'][acid]['flags'] |= (
                    craft_mod.CRAFT_FLAG_REQUIRES_ATTUNEMENT | craft_mod.CRAFT_FLAG_ATTUNED
                )
                cmgr._save_unlocked()

            ok_pa, msg_pa, pa_led = cmgr.reforge_crafted_item(daemon, vex, 'Vex', acid, mode='purify')
            self.assertTrue(ok_pa, msg_pa)
            self.assertFalse(pa_led['attuned'])
            self.assertEqual(pa_led['flags'] & craft_mod.CRAFT_FLAG_ATTUNED, 0)
            self.assertFalse(any(p.get('kind') == 'decreased_save' for p in pa_led['props']))
            self.assertFalse(any(p.get('kind') == 'ability_bonus' and p.get('subtype') == 'str' for p in pa_led['props']))
            self.assertTrue(any(p.get('kind') == 'save_edge' and p.get('subtype') == 'vs_ion' for p in pa_led['props']))
            self.assertTrue(any(p.get('kind') == 'damage_vulnerability' and p.get('subtype') == 'ion' for p in pa_led['props']))

            # Mode='essence' on the same GEAR-2-side-effected armor ALSO preserves ion side effects untouched
            cmgr.grant_essence('Vex', 'beskar_weave', 1)
            with cmgr.lock:
                cmgr._load_unlocked()
                # Ensure <= 4 core props so bespoke essence fits alongside 2 GEAR-2 ion edges
                cur_p = cmgr.data['crafted_ledger'][acid]['props']
                core_only = [p for p in cur_p if not craft_mod._is_gear2_ion_side_effect(p)][:2]
                cmgr.data['crafted_ledger'][acid]['props'] = core_only + ion_edges
                cmgr.data['crafted_ledger'][acid]['forge_spec']['props'] = list(core_only + ion_edges)
                cmgr._save_unlocked()
            ok_ea, msg_ea, ea_led = cmgr.reforge_crafted_item(
                daemon, vex, 'Vex', acid, mode='essence', new_essence_id='beskar_weave',
            )
            self.assertTrue(ok_ea, msg_ea)
            self.assertTrue(any(p.get('kind') == 'damage_reduction' for p in ea_led['props']))
            self.assertTrue(any(p.get('kind') == 'save_edge' and p.get('subtype') == 'vs_ion' for p in ea_led['props']))
            self.assertTrue(any(p.get('kind') == 'damage_vulnerability' and p.get('subtype') == 'ion' for p in ea_led['props']))

            # 3. Purifying a non-Corrupted item fails cleanly without spending cores or credits
            cores_pre = cmgr.salvage_balance('Vex').get('salvage_core_t1', 0)
            wallet_pre = host.wallets['Vex']
            ok_noncorr, _, _ = cmgr.reforge_crafted_item(daemon, vex, 'Vex', pa_led['craft_id'], mode='purify')
            self.assertFalse(ok_noncorr)
            self.assertEqual(cmgr.salvage_balance('Vex').get('salvage_core_t1', 0), cores_pre)
            self.assertEqual(host.wallets['Vex'], wallet_pre)

            # 4. Equipping item blocks reforge cleanly
            for it in host.bags['Vex']:
                if it.get('craftId') == scid:
                    it['equipped'] = True
            self.assertFalse(cmgr.reforge_crafted_item(daemon, vex, 'Vex', scid, mode='essence', new_essence_id='keen_edge')[0])
            for it in host.bags['Vex']:
                if it.get('craftId') == scid:
                    it['equipped'] = False

            # 5. Simulated forge_item failure rolls back credits, Salvage Core, Essence, and original item
            host.fail_next_forge = True
            ess_pre = cmgr.data['players']['vex']['essences'].get('keen_edge', 0)
            ok_fail, msg_fail, _ = cmgr.reforge_crafted_item(
                daemon, vex, 'Vex', scid, mode='essence', new_essence_id='keen_edge',
            )
            self.assertFalse(ok_fail)
            self.assertIn('restored', msg_fail)
            self.assertEqual(host.wallets['Vex'], wallet_pre)
            self.assertEqual(cmgr.salvage_balance('Vex').get('salvage_core_t1', 0), cores_pre)
            self.assertEqual(cmgr.data['players']['vex']['essences'].get('keen_edge', 0), ess_pre)
            self.assertTrue(any(it.get('craftId') == scid for it in host.bags['Vex']))

            # 6. 5-prop cap refusal when composite shocking_essence (+2 props) exceeds max 5 core props
            with cmgr.lock:
                cmgr._load_unlocked()
                cmgr.data['crafted_ledger']['cr99001'] = {
                    'craft_id': 'cr99001',
                    'owner': 'Vex',
                    'maker': 'Vex',
                    'frame_key': 'lightsaber',
                    'resref': 'g_w_lghtsbr01',
                    'name': 'Packed Saber',
                    'maker_mark': 'Forged by Vex - Q880',
                    'quality': 880,
                    'tier': 'Masterwork',
                    'flags': craft_mod.CRAFT_FLAG_MASTERWORK,
                    'essence_id': '',
                    'props': [
                        {'kind': 'attack_bonus', 'value': 3},
                        {'kind': 'damage_bonus', 'subtype': 'energy', 'value': '1d6'},
                        {'kind': 'blaster_deflect', 'value': 2},
                        {'kind': 'save_bonus', 'subtype': 'all', 'value': 1},
                    ],
                    'forge_spec': {
                        'resref': 'g_w_lghtsbr01',
                        'craft_id': 'cr99001',
                        'name': 'Packed Saber',
                        'maker_mark': 'Forged by Vex - Q880',
                        'durability': 100,
                        'flags': craft_mod.CRAFT_FLAG_MASTERWORK,
                        'model_var': 3,
                        'equip': False,
                        'props': [],
                    },
                }
                cmgr._save_unlocked()
            host.bags['Vex'].append({
                'resref': 'g_w_lghtsbr01', 'name': 'Packed Saber', 'stack': 1, 'equipped': False, 'slot': 255, 'craftId': 'cr99001',
            })
            ok_cap, msg_cap, _ = cmgr.reforge_crafted_item(
                daemon, vex, 'Vex', 'cr99001', mode='essence', new_essence_id='shocking_essence',
            )
            self.assertFalse(ok_cap)
            self.assertIn('max', msg_cap)

    def test_planetary_set_bonuses_durability_wear_and_gear3_attunement(self):
        ledger = {
            f'cr000{i}': {
                'craft_id': f'cr000{i}',
                'set_planet': 'Korriban',
                'durability': 100,
                'requires_attunement': i <= 2,
                'attuned': i == 1,
                'flags': craft_mod.CRAFT_FLAG_MASTERWORK | (
                    craft_mod.CRAFT_FLAG_REQUIRES_ATTUNEMENT if i <= 2 else 0
                ) | (
                    craft_mod.CRAFT_FLAG_ATTUNED if i == 1 else 0
                ),
            }
            for i in range(1, 5)
        }
        equipped = [
            {'craftId': f'cr000{i}', 'equipped': True, 'durability': 100}
            for i in range(1, 5)
        ]

        # 1. With gear_attunement_enabled=False, all 4 pieces count -> 2pc (+1 All Saves) & 4pc (+2 Defense)
        res_off = craft_mod.evaluate_crafted_set_bonuses(equipped, ledger, gear_attunement_enabled=False)
        self.assertEqual(res_off['piece_counts']['Korriban'], 4)
        self.assertEqual(res_off['active_sets'][0]['tiers'], [2, 4])
        self.assertEqual(len(res_off['active_bonuses']), 2)

        # 2. With gear_attunement_enabled=True, unkeyed cr0002 is excluded (counts as 3 -> 2pc only, no 4pc)
        res_on = craft_mod.evaluate_crafted_set_bonuses(equipped, ledger, gear_attunement_enabled=True)
        self.assertEqual(res_on['piece_counts']['Korriban'], 3)
        self.assertEqual(res_on['excluded_unkeyed'], ['cr0002'])
        self.assertEqual(res_on['active_sets'][0]['tiers'], [2])

        # Keying cr0002 restores 4pc
        ledger['cr0002']['attuned'] = True
        ledger['cr0002']['flags'] |= craft_mod.CRAFT_FLAG_ATTUNED
        res_keyed = craft_mod.evaluate_crafted_set_bonuses(equipped, ledger, gear_attunement_enabled=True)
        self.assertEqual(res_keyed['piece_counts']['Korriban'], 4)
        self.assertEqual(res_keyed['active_sets'][0]['tiers'], [2, 4])

        # 3. Durability < 20 excludes piece cleanly -> drops 4pc down to 2pc
        equipped[2]['durability'] = 19
        res_worn = craft_mod.evaluate_crafted_set_bonuses(equipped, ledger, gear_attunement_enabled=True)
        self.assertEqual(res_worn['piece_counts']['Korriban'], 3)
        self.assertEqual(res_worn['excluded_worn'], ['cr0003'])
        self.assertEqual(res_worn['active_sets'][0]['tiers'], [2])

        # Duplicate equipped craftIds never double-count, and 2x2pc across two planets stays capped at +1 All Saves
        multi_ledger = {
            'ca1': {'craft_id': 'ca1', 'set_planet': 'Korriban', 'durability': 100},
            'ca2': {'craft_id': 'ca2', 'set_planet': 'Korriban', 'durability': 100},
            'cb1': {'craft_id': 'cb1', 'set_planet': 'Manaan', 'durability': 100},
            'cb2': {'craft_id': 'cb2', 'set_planet': 'Manaan', 'durability': 100},
        }
        multi_eq = [
            {'craftId': 'ca1', 'equipped': True},
            {'craftId': 'ca1', 'equipped': True},
            {'craftId': 'ca2', 'equipped': True},
            {'craftId': 'cb1', 'equipped': True},
            {'craftId': 'cb2', 'equipped': True},
        ]
        res_multi = craft_mod.evaluate_crafted_set_bonuses(multi_eq, multi_ledger, gear_attunement_enabled=False)
        self.assertEqual(res_multi['piece_counts']['Korriban'], 2)
        saves = [b for b in res_multi['active_bonuses'] if b.get('kind') == 'save_bonus']
        self.assertEqual(len(saves), 1)
        self.assertEqual(saves[0]['value'], 1)

        # camelCase setPlanet from live engine inventory JSON works alongside ledger lookup
        live_cam = [
            {'craftId': 'cam1', 'equipped': True, 'setPlanet': 'Manaan', 'durability': 100},
            {'craftId': 'cam2', 'equipped': True, 'setPlanet': 'Manaan', 'durability': 100},
            {'craftId': 'cam3', 'equipped': True, 'setPlanet': 'Manaan', 'durability': 100},
            {'craftId': 'cam4', 'equipped': True, 'setPlanet': 'Manaan', 'durability': 100},
        ]
        cam_led = {f'cam{i}': {'craft_id': f'cam{i}', 'durability': 100} for i in range(1, 5)}
        res_cam = craft_mod.evaluate_crafted_set_bonuses(live_cam, cam_led, gear_attunement_enabled=False)
        self.assertEqual(res_cam['piece_counts']['Manaan'], 4)
        self.assertTrue(any(b.get('kind') == 'regen_hp' and b.get('value') == 1 for b in res_cam['active_bonuses']))

    def test_workbench_cosmetic_reforge_menus_and_chat_commands(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td), zone_id='danm13')
            vex = host.clients[0]
            cmgr: craft_mod.CraftingManager = daemon.craft_mgr

            for menu_call in (
                lambda: craft_mod.open_forge_submenu(daemon, 1, 'Vex', vex),
                lambda: craft_mod.open_frame_picker_menu(daemon, 1, 'Vex', vex, page=0),
                lambda: craft_mod.open_cosmetic_select_menu(daemon, 1, 'Vex', vex, 'lightsaber', page=0),
                lambda: craft_mod.open_cosmetic_select_menu(daemon, 1, 'Vex', vex, 'lightsaber', page=1),
                lambda: craft_mod.open_cosmetic_select_menu(daemon, 1, 'Vex', vex, 'armor', page=0),
                lambda: craft_mod.open_reforge_menu(daemon, 1, 'Vex', vex, page=0),
            ):
                host.menus.clear()
                self.assertTrue(menu_call())
                spec = host.menus[-1][1]
                settings_page._validate_spec(spec)
                self.assertNotIn('\u2014', spec['text'])

            # Chat command routing
            daemon._said = []
            daemon._say = lambda msg: daemon._said.append(msg)
            craft_mod.handle_craft_command(daemon, 'Vex', vex, 'cosmetics lightsaber', host.clients)
            self.assertTrue(any('Master Violet Blade' in m for m in daemon._said))
            craft_mod.handle_craft_command(daemon, 'Vex', vex, 'sets', host.clients)
            self.assertTrue(any('[CRAFT SETS]' in m for m in daemon._said))

            stats = {'conductivity': 820, 'density': 760, 'resonance': 800, 'stability': 740}
            for fam in ('ore', 'crystal', 'techparts', 'biopolymer'):
                cmgr.add_material_lot('Vex', fam, 'Manaan', stats, 12)
            for k in ('emitter_matrix', 'focusing_chamber', 'power_core'):
                cmgr.craft_subcomponent(daemon, vex, 'Vex', k)
            craft_mod.handle_craft_command(daemon, 'Vex', vex, 'start lightsaber violet', host.clients)
            self.assertEqual(cmgr.sessions['vex']['cosmetic_id'], 'violet')
            forged = _complete_synthesis(daemon, vex, 'Vex', cmgr, corrupt=False)
            self.assertEqual(forged['resref'], 'g_w_lghtsbr05')

            cmgr.grant_salvage_core('Vex', 'salvage_core_t1', 1)
            cmgr.grant_essence('Vex', 'ion_capacitor', 1)
            craft_mod.handle_craft_command(
                daemon, 'Vex', vex, f"reforge {forged['craft_id']} ion_capacitor", host.clients,
            )
            self.assertTrue(any('[REFORGED]' in m for m in daemon._said))


if __name__ == '__main__':
    unittest.main()
