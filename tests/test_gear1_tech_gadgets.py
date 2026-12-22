"""Tests for `GEAR-1` Phase 1: Tech Gadget Framework for Non-Force Classes (pure Python)."""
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


class _Gear1FakeHost:
    def __init__(self):
        self.commands: list[str] = []
        self.menus: list[tuple[str, dict]] = []
        self.clients: list[dict] = []
        self.wallets: dict[str, int] = {}
        self.bags: dict[str, list[dict]] = {}
        self.next_id = 1000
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
                'id': 400 + cid,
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
                pn = c['name']
                return {'ok': True, 'output': [json.dumps({'ok': True, 'guest': pn, 'credits': self.wallets[pn], 'items': list(self.bags[pn])})]}
            if op == 'grant':
                c = self._find_client(parts[2])
                pn = c['name']
                cr_delta = int(parts[4])
                if self.wallets[pn] + cr_delta < 0:
                    raise RuntimeError('insufficient credits')
                self.wallets[pn] += cr_delta
                c['guest']['credits'] = self.wallets[pn]
                return {'ok': True, 'output': [json.dumps({'ok': True, 'guest': pn, 'credits': self.wallets[pn], 'items': [], 'skipped': []})]}
            if op == 'take_item':
                c = self._find_client(parts[2])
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
                pn = c['name']
                spec = json.loads(base64.b64decode(parts[3]).decode('utf-8'))
                self.next_id += 1
                rec = {
                    'id': self.next_id,
                    'resref': spec['resref'].lower(),
                    'name': spec['name'],
                    'stack': 1,
                    'equipped': False,
                    'slot': 255,
                    'craftId': spec['craft_id'],
                    'makerMark': spec.get('maker_mark', ''),
                    'craftFlags': int(spec.get('flags', 0)),
                    'durability': int(spec.get('durability', 100)),
                    'attenuated': int(spec.get('durability', 100)) < 20,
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
                        'durability': rec['durability'],
                        'attenuated': rec['attenuated'],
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


def _read_uti_info(game_dir: Path, want: set[str]) -> dict[str, tuple]:
    data = (game_dir / 'chitin.key').read_bytes()
    bif_count, key_count, bif_off, key_off = struct.unpack_from('<IIII', data, 8)
    bifs = [
        data[fn_off:fn_off + fn_sz].split(b'\x00', 1)[0].decode('ascii', 'ignore').replace('\\', '/')
        for _fl, fn_off, fn_sz, _drv in (struct.unpack_from('<IIHH', data, bif_off + i * 12) for i in range(bif_count))
    ]
    out: dict[str, tuple] = {}
    for i in range(key_count):
        off = key_off + i * 22
        rr = data[off:off + 16].split(b'\x00', 1)[0].decode('ascii', 'ignore').lower()
        rt, rid = struct.unpack_from('<HI', data, off + 16)
        if rt == 2025 and rr in want:
            bidx, ridx = rid >> 20, rid & 0xFFFFF
            with (game_dir / bifs[bidx]).open('rb') as bf:
                _vc, _fc, vr_off = struct.unpack_from('<III', bf.read(20), 8)
                bf.seek(vr_off + ridx * 16)
                _r, roff, rsz, _t = struct.unpack('<IIII', bf.read(16))
                bf.seek(roff)
                raw = bf.read(rsz)
            s_off, _sc, f_off, _fc, l_off, _lc, _fo, _fc2, fi_off, _fic, li_off, _lic = struct.unpack_from('<12I', raw, 8)

            def _rs(si):
                _st, sd, sfn = struct.unpack_from('<III', raw, s_off + si * 12)
                if sfn == 0:
                    return {}
                fidx = [sd] if sfn == 1 else list(struct.unpack_from(f'<{sfn}I', raw, fi_off + sd))
                d = {}
                for fi in fidx:
                    ft, li, val = struct.unpack_from('<III', raw, f_off + fi * 12)
                    lbl = raw[l_off + li * 16:l_off + li * 16 + 16].split(b'\x00', 1)[0].decode('ascii', 'ignore')
                    if ft in (0, 1, 2, 3, 4, 5):
                        d[lbl] = val
                    elif ft == 15:
                        lcnt = struct.unpack_from('<I', raw, li_off + val)[0]
                        sidxs = list(struct.unpack_from(f'<{lcnt}I', raw, li_off + val + 4))
                        d[lbl] = [_rs(s) for s in sidxs]
                return d

            top = _rs(0)
            props = [(p.get('PropertyName'), p.get('Subtype')) for p in top.get('PropertiesList', [])]
            out[rr] = (top.get('BaseItem'), props)
    return out


def _complete_gadget_forge(daemon, guest, pname: str, cmgr: craft_mod.CraftingManager, *, corrupt: bool = False) -> dict:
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
        _ok, _msg, pl = cmgr.advance_synthesis_session(daemon, guest, pname, act)
        if isinstance(pl, dict) and pl.get('craft_id'):
            return pl
    raise AssertionError(f'Gadget synthesis failed to finish for {pname}')


class Gear1TechGadgetsTests(unittest.TestCase):
    def _make_daemon(self, tmp: Path, *, zone_id: str = 'danm13', game_mode: str = 'combined'):
        host = _Gear1FakeHost()
        host.register_player('Vex', 1, credits=10000, level=12)
        cfg = srv_mod.SandboxServerConfig(
            zone_id=zone_id,
            galaxy_mode=game_mode,
            bot_count=0,
        ).clean()
        daemon = srv_mod.SandboxServerDaemon(ROOT, host, tmp, cfg, seed=77)
        daemon.messages = []
        daemon._say = lambda txt: daemon.messages.append(str(txt))
        daemon.craft_mgr = craft_mod.CraftingManager(tmp, server_seed=77, lock=daemon.shared_players_lock)
        return host, daemon

    def test_forearm_base_utis_chitin_key_and_tech_pool_scaling(self):
        # 1. Verify g_i_frarmbnds10 (K1) & a_band_c01 (K2) exist in retail chitin.key as BaseItem=46 with NO ActivateItem (10)
        for gid, want_rr in (('k1', 'g_i_frarmbnds10'), ('k2', 'a_band_c01')):
            dirs = [d for d in games.candidates_for(gid) if games.check_game_source(gid, d) is None]
            if not dirs:
                continue
            info = _read_uti_info(Path(dirs[0]), {want_rr})
            self.assertIn(want_rr, info)
            base_item, props = info[want_rr]
            self.assertEqual(base_item, 46)
            self.assertFalse(any(p[0] == 10 for p in props))

        # 2. Tech point pools, save DCs, Overcharge tiers, and slot mappings (Spec acceptance criteria)
        self.assertEqual(craft_mod.gadget_tech_point_pool(10, 2, is_tech_specialist=False), 12)
        self.assertEqual(craft_mod.gadget_tech_point_pool(10, 2, is_tech_specialist=True), 22)
        self.assertEqual(craft_mod.gadget_save_dc(10, 2), 17)
        self.assertEqual(craft_mod.gadget_point_cost(1), 2)  # Tier-1 Overload costs 2 points

        # Overcharge ladder 1..6 + cap at 9
        self.assertEqual(craft_mod.gadget_power_level(1, 450, 'Standard'), 1)
        self.assertEqual(craft_mod.gadget_power_level(2, 600, 'Fine'), 3)
        self.assertEqual(craft_mod.gadget_power_level(2, 880, 'Masterwork'), 5)
        self.assertEqual(craft_mod.gadget_power_level(2, 900, 'Masterwork', catalyst_id='malachor_conduit'), 7)
        self.assertEqual(craft_mod.gadget_power_level(6, 950, 'Masterwork', catalyst_id='malachor_conduit'), 9)

        # Phase 1 catalog labels & action slots
        p1 = {g['gadget_id']: g for g in craft_mod.list_phase1_gadgets()}
        self.assertEqual(set(p1), {'jump_jet', 'wire_tow', 'overload', 'kolto_dispenser', 'target_lock'})
        for g in p1.values():
            self.assertTrue(g['label'].startswith('GADGET_'))
        self.assertEqual(p1['kolto_dispenser']['action_slot'], 1)
        self.assertEqual(p1['jump_jet']['action_slot'], 2)
        self.assertEqual(p1['overload']['tech_primer'], 'stagger')
        self.assertEqual(p1['wire_tow']['tech_primer'], 'stagger')

        ov_scale = craft_mod.gadget_scale_summary('overload', power_level=3, int_mod=2)
        self.assertEqual((ov_scale['damage_dice'], ov_scale['radius_m'], ov_scale['push_m']), ('4d6', 4.5, 3.0))
        kd_scale = craft_mod.gadget_scale_summary('kolto_dispenser', power_level=4, int_mod=2)
        self.assertEqual((kd_scale['zone_radius_m'], kd_scale['heal_dice'], kd_scale['max_heals']), (1.5, '3d6', 3))

    def test_negative_gadget_property_guards_forging_and_purify(self):
        # Negative checks on activate_gadget row & duplicate properties
        self.assertFalse(craft_mod.validate_activate_gadget_prop({'kind': 'activate_gadget', 'value': 305})[0])  # Force Pull
        self.assertFalse(craft_mod.validate_activate_gadget_prop({'kind': 'activate_gadget', 'value': 16})[0])   # Vanilla Fear
        self.assertFalse(craft_mod.validate_activate_gadget_prop({'kind': 'activate_gadget', 'value': 353})[0])  # Phase 2 Carbonite
        self.assertFalse(
            craft_mod.validate_gadget_props([
                {'kind': 'activate_gadget', 'value': 350},
                {'kind': 'activate_gadget', 'value': 348},
            ])[0]
        )

        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td), zone_id='danm13')
            vex = host.clients[0]
            cmgr: craft_mod.CraftingManager = daemon.craft_mgr
            hi_stats = {'conductivity': 850, 'density': 820, 'resonance': 840, 'stability': 760}
            for fam in ('ore', 'crystal', 'techparts', 'biopolymer'):
                cmgr.add_material_lot('Vex', fam, 'Korriban', hi_stats, 30)
            cmgr.learn_specialization(daemon, vex, 'Vex', 'armstech')
            cmgr.grant_salvage_core('Vex', 'salvage_core_t1', 2)

            # Negative: Phase 2 or unknown gadget refused upfront
            self.assertFalse(cmgr.start_synthesis_session('Vex', 'gadget', gadget_id='carbonite')[0])
            self.assertFalse(cmgr.start_synthesis_session('Vex', 'gadget', gadget_id='orbital_death_ray')[0])

            # Forge an Overload Wrist Gadget cleanly
            for k in ('rifled_barrel', 'targeting_scope', 'gas_power_pack'):
                self.assertTrue(cmgr.craft_subcomponent(daemon, vex, 'Vex', k)[0])
            ok_s, msg_s, _ = cmgr.start_synthesis_session('Vex', 'gadget', gadget_id='overload', seed=5)
            self.assertTrue(ok_s, msg_s)
            gadget = _complete_gadget_forge(daemon, vex, 'Vex', cmgr, corrupt=False)
            self.assertEqual(gadget['resref'], 'g_i_frarmbnds10')
            self.assertEqual(gadget['gadget_id'], 'overload')
            self.assertEqual(gadget['gadget_row'], 350)
            self.assertEqual(gadget['gadget_primer'], 'stagger')
            self.assertGreaterEqual(gadget['gadget_power_level'], 1)
            self.assertEqual(gadget['props'][0]['kind'], 'activate_gadget')
            self.assertEqual(gadget['props'][0]['value'], 350)
            self.assertTrue(craft_mod.validate_gadget_props(gadget['props'])[0])

            # Forge a Corrupted Kolto Dispenser Gadget and purify it via CRAFT-6 -> activate_gadget stays intact!
            for k in ('rifled_barrel', 'targeting_scope', 'gas_power_pack'):
                self.assertTrue(cmgr.craft_subcomponent(daemon, vex, 'Vex', k)[0])
            self.assertTrue(cmgr.start_synthesis_session('Vex', 'gadget', gadget_id='kolto_dispenser', seed=6)[0])
            corr_g = _complete_gadget_forge(daemon, vex, 'Vex', cmgr, corrupt=True)
            self.assertEqual(corr_g['tier'], 'Corrupted')
            self.assertEqual(corr_g['props'][0]['value'], 351)

            ok_pu, msg_pu, pu_g = cmgr.reforge_crafted_item(daemon, vex, 'Vex', corr_g['craft_id'], mode='purify')
            self.assertTrue(ok_pu, msg_pu)
            self.assertNotEqual(pu_g['tier'], 'Corrupted')
            self.assertEqual(pu_g['props'][0]['kind'], 'activate_gadget')
            self.assertEqual(pu_g['props'][0]['value'], 351)
            self.assertFalse(any(p.get('kind') == 'decreased_save' for p in pu_g['props']))

            # ModMenuScreen validation for open_gadget_select_menu & frame picker page 3
            for fn in (
                lambda: craft_mod.open_gadget_select_menu(daemon, 1, 'Vex', vex, page=0),
                lambda: craft_mod.open_gadget_select_menu(daemon, 1, 'Vex', vex, page=1),
                lambda: craft_mod.open_frame_picker_menu(daemon, 1, 'Vex', vex, page=2),
            ):
                host.menus.clear()
                self.assertTrue(fn())
                settings_page._validate_spec(host.menus[-1][1])

    def test_tech_primer_spells_and_coop_combo_priming(self):
        from kotor_player2.world_director.catalog import (
            LIGHTNING_DETONATOR_SPELLS,
            SABER_DETONATOR_SPELLS,
            TECH_PRIMER_SPELLS,
        )
        self.assertEqual(TECH_PRIMER_SPELLS.get(349), ('Wire Tow', 'stagger'))
        self.assertEqual(TECH_PRIMER_SPELLS.get(350), ('Overload', 'stagger'))
        self.assertEqual(TECH_PRIMER_SPELLS.get(353), ('Carbonite Projector', 'freeze'))

        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td), zone_id='danm14aa', game_mode='combined')
            host.register_player('Kael', 2, credits=5000, level=12)
            daemon.players['Vex'] = {'alignment': 50}
            daemon.players['Kael'] = {'alignment': 50}
            daemon.events = []
            boss_id = 999
            daemon.boss = dict(id=boss_id, name='Bandon', hp=2000, maxhp=2000, ward_active=False)

            det_spell = next(iter(sorted(SABER_DETONATOR_SPELLS | LIGHTNING_DETONATOR_SPELLS)))
            t0 = 100.0
            # Overload (350) primes hostile target with tech primer; self-detonation refused
            self.assertFalse(daemon.record_force_cast('Vex', 350, boss_id, now=t0, clients=host.clients))
            self.assertIn(boss_id, daemon._force_primers)
            self.assertEqual(daemon._force_primers[boss_id]['kind'], 'tech')
            self.assertEqual(daemon._force_primers[boss_id]['spell_id'], 350)
            self.assertFalse(daemon.record_force_cast('Vex', det_spell, boss_id, now=t0 + 0.5, clients=host.clients))
            self.assertIn(boss_id, daemon._force_primers)

            # Aligned ally Force cast detonates the Overload tech primer
            self.assertTrue(daemon.record_force_cast('Kael', det_spell, boss_id, now=t0 + 1.0, clients=host.clients))
            self.assertNotIn(boss_id, daemon._force_primers)
            self.assertGreater(daemon.force_combos_triggered, 0)

            # Wire Tow (349) also primes and detonates via aligned Force ally
            self.assertFalse(daemon.record_force_cast('Vex', 349, boss_id, now=t0 + 3.0, clients=host.clients))
            self.assertEqual(daemon._force_primers[boss_id]['spell_id'], 349)
            self.assertTrue(daemon.record_force_cast('Kael', det_spell, boss_id, now=t0 + 3.5, clients=host.clients))


if __name__ == '__main__':
    unittest.main()
