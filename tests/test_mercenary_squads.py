from __future__ import annotations

import base64
import json
from pathlib import Path
import tempfile
import unittest

from kotor_player2 import (
    factions as factions_mod,
    mmo_comlink as comlink_mod,
    mmo_mercenaries as merc_mod,
    sandbox_server as srv_mod,
    settings_page,
)


ROOT = Path(__file__).resolve().parents[1]


class _MercFakeHost:
    def __init__(self):
        self.commands: list[str] = []
        self.say_to_log: list[tuple[str, str]] = []
        self.chat_inbox: list[str] = []
        self.clients: list[dict] = []
        self.wallets: dict[int, int] = {}
        self.hp_by_id: dict[int, int] = {}
        self.nearby: list[dict] = []
        self.next_spawn_id = 9001

    def add_player(self, name: str, cid: int, *, gid: int, credits: int = 2000, hp: int = 80, maxhp: int = 120, pos=(10.0, 10.0, 0.0)):
        self.wallets[cid] = int(credits)
        self.hp_by_id[gid] = int(hp)
        self.clients.append({
            'id': cid,
            'name': name,
            'guest': {
                'id': gid,
                'name': name,
                'level': 6,
                'xp': 15000,
                'hp': hp,
                'maxHp': maxhp,
                'credits': credits,
                'position': list(pos),
            },
        })

    def cmd(self, text: str) -> dict:
        s = str(text)
        self.commands.append(s)
        if s.startswith('coopchat'):
            lines = list(self.chat_inbox)
            self.chat_inbox.clear()
            return {'output': lines}
        if s.startswith('coopsandbox spawn '):
            mid = self.next_spawn_id
            self.next_spawn_id += 1
            parts = s.split()
            x, y, z = float(parts[3]), float(parts[4]), float(parts[5])
            hpv = int(parts[7]) if len(parts) > 7 else 150
            self.hp_by_id[mid] = hpv
            self.nearby.append({'id': mid, 'type': 'creature', 'dead': False, 'hp': hpv, 'maxhp': hpv, 'pos': [x, y, z], 'hostile': False, 'faction': 2})
            return {'ok': True, 'output': [json.dumps({'ok': True, 'id': mid, 'x': x, 'y': y, 'z': z})]}
        if s.startswith('coopsandbox inventory '):
            tok = int(s.split()[2])
            return {'ok': True, 'output': [json.dumps({'ok': True, 'credits': self.wallets.get(tok, 0), 'items': []})]}
        if s.startswith('coopsandbox grant '):
            parts = s.split()
            tok = int(parts[2])
            cr_d = int(parts[4])
            self.wallets[tok] = max(0, self.wallets.get(tok, 0) + cr_d)
            for c in self.clients:
                if c['id'] == tok:
                    c['guest']['credits'] = self.wallets[tok]
            return {'ok': True, 'output': [json.dumps({'ok': True, 'credits': self.wallets[tok]})]}
        if s.startswith('coopsandbox sethp '):
            parts = s.split()
            oid, hpv = int(parts[2]), int(parts[3])
            self.hp_by_id[oid] = hpv
            for c in self.clients:
                if c['guest']['id'] == oid:
                    c['guest']['hp'] = hpv
            return {'ok': True, 'output': [json.dumps({'ok': True, 'id': oid, 'hp': hpv})]}
        if s.startswith('coopsandbox remove_object '):
            oid = int(s.split()[2])
            self.nearby = [o for o in self.nearby if int(o.get('id') or 0) != oid]
            return {'ok': True, 'output': [json.dumps({'ok': True})]}
        if s.startswith('coopsandbox chat_poll'):
            lines = list(self.chat_inbox)
            self.chat_inbox.clear()
            return {'ok': True, 'output': [json.dumps({'ok': True, 'messages': lines})]}
        if s.startswith('coopsandbox say_to '):
            rest = s[len('coopsandbox say_to '):]
            tref, _, body = rest.partition(' ')
            self.say_to_log.append((tref, body))
            return {'ok': True, 'output': [json.dumps({'ok': True})]}
        if s.startswith('coopsandbox '):
            return {'ok': True, 'output': [json.dumps({'ok': True})]}
        return {'ok': True}

    def state(self, what: str) -> dict:
        if what == 'netstatus':
            return {'clients': list(self.clients)}
        if str(what).startswith('dumpstate'):
            return {'leader': 1, 'player': 1, 'paused': False, 'conversation': None, 'movie': None, 'nearby': list(self.nearby)}
        return {}


class MercenarySquadTests(unittest.TestCase):
    def _make_daemon(self, tmpdir: Path, *, seed: int = 19):
        host = _MercFakeHost()
        host.add_player('Carth', 1, gid=501, credits=5000, hp=40, maxhp=120, pos=(10.0, 10.0, 0.0))
        host.add_player('Bastila', 2, gid=502, credits=2500, hp=100, maxhp=120, pos=(12.0, 10.0, 0.0))
        cfg = srv_mod.SandboxServerConfig(
            zone_id='tar_m03aa',
            server_name='MercTest',
            galaxy_mode='k1',
        )
        daemon = srv_mod.SandboxServerDaemon(ROOT, host, tmpdir, cfg, seed=seed)
        say_log: list[str] = []
        daemon._say = lambda msg: say_log.append(msg)
        return host, daemon, say_log

    def test_four_slot_human_priority_auto_eviction_and_clean_dismiss(self) -> None:
        self.assertEqual(merc_mod.max_mercs_for_group(1), 3)
        self.assertEqual(merc_mod.max_mercs_for_group(2), 2)
        self.assertEqual(merc_mod.max_mercs_for_group(3), 1)
        self.assertEqual(merc_mod.max_mercs_for_group(4), 0)
        self.assertEqual(merc_mod.max_mercs_for_group(6), 0)

        with tempfile.TemporaryDirectory() as td:
            host, daemon, say_log = self._make_daemon(Path(td))
            g_carth = host.clients[0]
            g_bast = host.clients[1]

            # Solo hires 3 mercs cleanly (1 + 3 = 4 slots)
            self.assertTrue(daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'tank', now=100.0)[0])
            self.assertTrue(daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'healer', now=101.0)[0])
            self.assertTrue(daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'ranged', now=102.0)[0])
            self.assertEqual(len(daemon.merc_mgr.mercs_for_owner('Carth')), 3)

            # Negative: 4th merc exceeds 4-slot cap and is rejected cleanly without charging credits
            cr_before = host.wallets[1]
            ok4, msg4, _ = daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'melee', now=103.0)
            self.assertFalse(ok4)
            self.assertIn('4-slot cap', msg4)
            self.assertEqual(host.wallets[1], cr_before)

            # Second human joins party -> newest merc ('ranged') automatically evicted to keep 2 + 2 = 4!
            daemon._handle_party_command('Carth', g_carth, 'invite Bastila', host.clients)
            daemon._handle_party_command('Bastila', g_bast, 'accept', host.clients)
            remaining = [m['key'] for m in daemon.merc_mgr.mercs_for_owner('Carth')]
            self.assertEqual(remaining, ['tank', 'healer'])
            self.assertTrue(any('stepped down' in s for s in say_log))

            # Evict player disconnects -> all remaining mercs despawn cleanly
            daemon._evict_player('Carth', transferring=False)
            self.assertEqual(len(daemon.merc_mgr.mercs_for_owner('Carth')), 0)
            remove_cmds = [c for c in host.commands if c.startswith('coopsandbox remove_object ')]
            self.assertGreaterEqual(len(remove_cmds), 3)

    def test_faction_gating_rival_rejection_and_insufficient_credits(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            host, daemon, _ = self._make_daemon(Path(td))
            g_carth = host.clients[0]

            # Unranked player cannot hire Sith Acolyte (requires 100 rep)
            ok, msg, _ = daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'sith_acolyte', now=10.0)
            self.assertFalse(ok)
            self.assertIn('100+', msg)

            # Joining Jedi Order blocks Sith Acolyte via FACTION-1 rival lock even with rep
            prec = daemon._ensure_player('Carth')
            prec['affiliations'] = ['jedi_order']
            prec['reputation'] = {'sith_academy': 150, 'jedi_order': 150}
            ok_rival, msg_rival, _ = daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'sith_acolyte', now=11.0)
            self.assertFalse(ok_rival)
            self.assertIn('rival', msg_rival.lower())

            # Allied Jedi Sentinel succeeds cleanly
            ok_jedi, _, rec_jedi = daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'jedi_sentinel', now=12.0)
            self.assertTrue(ok_jedi)
            self.assertIsNotNone(rec_jedi)

            # Broke player cannot hire cantina merc
            host.wallets[2] = 50
            host.clients[1]['guest']['credits'] = 50
            ok_broke, msg_broke, _ = daemon.merc_mgr.hire_merc(daemon, host.clients[1], 'Bastila', 'tank', now=13.0)
            self.assertFalse(ok_broke)
            self.assertIn('300 cr', msg_broke)

    def test_zero_joule_healer_pulse_combat_assist_upkeep_and_comlink_spec(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            host, daemon, _ = self._make_daemon(Path(td))
            daemon.merc_mgr.upkeep_interval_sec = 30.0
            g_carth = host.clients[0]

            ok_h, _, rec_h = daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'healer', now=100.0)
            self.assertTrue(ok_h)
            mid = rec_h['id']

            # Add nearby hostile enemy -> merc engages + healer pulse restores Carth HP from 40 -> 64
            host.nearby.append({'id': 8801, 'type': 'creature', 'dead': False, 'hp': 100, 'maxhp': 100, 'pos': [15.0, 10.0, 0.0], 'hostile': True, 'faction': 1})
            by_id = {o['id']: o for o in host.nearby}
            by_id[501] = {'id': 501, 'type': 'creature', 'dead': False, 'hp': 40, 'maxhp': 120, 'pos': [10.0, 10.0, 0.0]}
            daemon.merc_mgr.step(daemon, host.clients, by_id, now=105.0)

            self.assertGreater(host.hp_by_id[501], 40)
            self.assertTrue(any(f'attack 8801 @{mid}' in c for c in host.commands))
            self.assertTrue(any('sethp 501 ' in c for c in host.commands))

            # Comlink Mercenary Squad menu validates ModMenuModel hard limits
            self.assertTrue(comlink_mod.open_mercenary_menu(daemon, 1, 'Carth', g_carth, page=0))
            menu_cmd = next(c for c in reversed(host.commands) if c.startswith('coopsandbox send_menu '))
            spec_raw = json.loads(base64.b64decode(menu_cmd.split()[-1]).decode('utf-8'))
            settings_page._validate_spec(spec_raw)

            # Upkeep drains wallet -> expired upkeep dismisses merc cleanly
            host.wallets[1] = 10
            daemon.merc_mgr.step(daemon, host.clients, by_id, now=135.0)
            self.assertEqual(len(daemon.merc_mgr.mercs_for_owner('Carth')), 0)


class DroidProtocolTests(unittest.TestCase):
    def _make_daemon(self, tmpdir: Path, *, galaxy_mode: str = 'combined', zone_id: str = 'danm13'):
        host = _MercFakeHost()
        host.add_player('Carth', 1, gid=501, credits=5000, hp=40, maxhp=120, pos=(10.0, 10.0, 0.0))
        host.add_player('Bastila', 2, gid=502, credits=2500, hp=100, maxhp=120, pos=(12.0, 10.0, 0.0))
        cfg = srv_mod.SandboxServerConfig(
            zone_id=zone_id,
            server_name='DroidProtoTest',
            galaxy_mode=galaxy_mode,
        )
        daemon = srv_mod.SandboxServerDaemon(ROOT, host, tmpdir, cfg, seed=23)
        say_log: list[str] = []
        daemon._say = lambda msg: say_log.append(msg)
        return host, daemon, say_log

    @staticmethod
    def _last_menu(host: _MercFakeHost) -> dict:
        menu_cmd = next(c for c in reversed(host.commands) if c.startswith('coopsandbox send_menu '))
        return json.loads(base64.b64decode(menu_cmd.split()[-1]).decode('utf-8'))

    def test_eligibility_czerka_hire_upkeep_tune_npc_and_vault_isolation(self) -> None:
        ranged_spec = merc_mod.MERC_BY_KEY['ranged']
        czerka_spec = merc_mod.MERC_BY_KEY['czerka_heavy']
        tank_spec = merc_mod.MERC_BY_KEY['tank']
        self.assertEqual(merc_mod.droid_protocol_slots(ranged_spec), 2)
        self.assertEqual(merc_mod.droid_protocol_slots(czerka_spec), 2)
        self.assertEqual(merc_mod.droid_protocol_slots(None, preset_key='slicer'), 2)
        self.assertEqual(merc_mod.droid_protocol_slots(tank_spec), 0)

        with tempfile.TemporaryDirectory() as td:
            host, daemon, _ = self._make_daemon(Path(td), galaxy_mode='combined', zone_id='danm13')
            g_carth = host.clients[0]
            prec = daemon._ensure_player('Carth')
            prec['reputation'] = {'czerka_corp': 120}

            # Hire Czerka Heavy Enforcer (450 cr, 90/hr) + Dura Plating Mk II (200 cr, 20/hr) + Reflex Protocol (250 cr, 25/hr)
            cr_before = host.wallets[1]
            ok, msg, rec = daemon.merc_mgr.hire_merc(
                daemon, g_carth, 'Carth', 'czerka_heavy',
                protocols=('dura_plating_2', 'reflex_protocol'),
                now=100.0,
            )
            self.assertTrue(ok, msg)
            self.assertEqual(cr_before - host.wallets[1], 900)
            self.assertEqual(rec['upkeep'], 135)
            self.assertEqual(rec['ac_bonus'], 2)
            self.assertEqual(rec['protocol_names'], ['Dura Plating Mk II', 'Reflex Protocol'])

            tune_cmd = next(c for c in reversed(host.commands) if c.startswith('coopsandbox tune_npc '))
            parts = tune_cmd.split()
            # coopsandbox tune_npc <mid> <hp> <fp> <prof> <spells> <feats> <lvl> <dmg_mult> <ab_bonus> <ac_bonus>
            # #277: plating is defence, so ab_bonus stays '-' and ac_bonus is the 10th argument.
            self.assertEqual(len(parts), 12)
            self.assertEqual(parts[10], '-')
            self.assertEqual(parts[11], '2')
            feats = set(parts[7].split(','))
            self.assertIn('125', feats)
            self.assertEqual(feats, {'29', '30', '125'})

            roster = daemon.merc_mgr.format_roster(daemon, 'Carth')
            self.assertIn('Dura Plating Mk II', roster)
            self.assertIn('Reflex Protocol', roster)
            # Contract-scoped only: never saved to player vault or character record
            self.assertNotIn('protocols', prec)
            self.assertEqual(prec.get('bank_items') or [], [])

            cnt, _ = daemon.merc_mgr.dismiss_for_owner(daemon, 'Carth', 'all')
            self.assertEqual(cnt, 1)
            self.assertEqual(daemon.merc_mgr.mercs_for_owner('Carth'), [])

    def test_negative_gates_plating_cap_third_slot_k1_reflex_and_no_charge(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            host, daemon, _ = self._make_daemon(Path(td), galaxy_mode='k1', zone_id='tar_m03aa')
            g_carth = host.clients[0]
            k1_names = {p.key for p in merc_mod.available_droid_protocols(daemon)}
            self.assertNotIn('reflex_protocol', k1_names)
            self.assertIn('medic_interface', k1_names)

            cr_before = host.wallets[1]
            # Two platings refused
            ok1, m1, _ = daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'ranged', protocols=('dura1', 'dura2'))
            self.assertFalse(ok1)
            self.assertIn('one Dura Plating', m1)

            # Three protocols refused
            ok2, m2, _ = daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'ranged', protocols=('dura1', 'medic', 'dura2'))
            self.assertFalse(ok2)

            # Non-droid merc refuses protocols
            ok3, m3, _ = daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'tank', protocols=('dura1',))
            self.assertFalse(ok3)
            self.assertIn('Only droid', m3)

            # Reflex Protocol refused on KotOR I install
            ok4, m4, _ = daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'ranged', protocols=('reflex_protocol',))
            self.assertFalse(ok4)
            self.assertIn('KotOR II', m4)

            # Unknown protocol refused
            ok5, m5, _ = daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'ranged', protocols=('death_star_laser',))
            self.assertFalse(ok5)
            self.assertIn('Unknown', m5)

            # Insufficient credits refused without charging (300 + 350 + 200 = 850 > 400)
            host.wallets[1] = 400
            host.clients[0]['guest']['credits'] = 400
            ok6, m6, _ = daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'ranged', protocols=('dura_plating_3', 'medic_interface'))
            self.assertFalse(ok6)
            self.assertIn('850 cr', m6)
            self.assertEqual(host.wallets[1], 400)
            self.assertEqual(daemon.merc_mgr.mercs_for_owner('Carth'), [])
            self.assertGreater(cr_before, 400)

    def test_medic_interface_16s_vs_healer_8s_and_lieutenant_4slot_cap(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            host, daemon, _ = self._make_daemon(Path(td), galaxy_mode='combined', zone_id='danm13')
            g_carth = host.clients[0]

            ok_r, _, rec_r = daemon.merc_mgr.hire_merc(
                daemon, g_carth, 'Carth', 'ranged', protocols=('medic_interface',), now=100.0,
            )
            self.assertTrue(ok_r)
            # No ac_bonus -> exact unchanged 8-arg tune_npc format (ends with '-')
            tune_r = next(c for c in reversed(host.commands) if c.startswith('coopsandbox tune_npc '))
            self.assertEqual(tune_r.split()[-1], '-')

            by_id = {o['id']: o for o in host.nearby}
            by_id[501] = {'id': 501, 'type': 'creature', 'dead': False, 'hp': 40, 'maxhp': 120, 'pos': [10.0, 10.0, 0.0]}

            # First pulse fires at t=105 -> heals 40 -> 64 HP, next_heal_at = 121
            daemon.merc_mgr.step(daemon, host.clients, by_id, now=105.0)
            self.assertEqual(host.hp_by_id[501], 64)

            # At t=115 (10s later), non-healer Medic Interface droid MUST NOT fire yet (< 16s cooldown)
            host.hp_by_id[501] = 40
            by_id[501]['hp'] = 40
            daemon.merc_mgr.step(daemon, host.clients, by_id, now=115.0)
            self.assertEqual(host.hp_by_id[501], 40)

            # At t=122 (17s later >= 16s), Medic Interface fires again!
            daemon.merc_mgr.step(daemon, host.clients, by_id, now=122.0)
            self.assertEqual(host.hp_by_id[501], 64)

            # Healer-role merc alongside maintains its own 8s cooldown
            ok_h, _, _ = daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'healer', now=122.0)
            self.assertTrue(ok_h)
            by_id.update({o['id']: o for o in host.nearby})
            host.hp_by_id[501] = 40
            by_id[501]['hp'] = 40
            daemon.merc_mgr.step(daemon, host.clients, by_id, now=125.0)
            self.assertEqual(host.hp_by_id[501], 64)
            host.hp_by_id[501] = 40
            by_id[501]['hp'] = 40
            daemon.merc_mgr.step(daemon, host.clients, by_id, now=134.0)  # +9s >= 8s healer cooldown
            self.assertEqual(host.hp_by_id[501], 64)

            # T3-V9 ('slicer') fits protocols & shares 4-slot cap; non-droid LT ('vanguard') refuses
            daemon.merc_mgr.dismiss_for_owner(daemon, 'Carth', 'all')
            ok_v, msg_v, _ = daemon.merc_mgr.summon_lieutenant(daemon, g_carth, 'Carth', 'vanguard', protocols=('dura1',))
            self.assertFalse(ok_v)
            self.assertIn('Only droid', msg_v)

            ok_lt, msg_lt, rec_lt = daemon.merc_mgr.summon_lieutenant(
                daemon, g_carth, 'Carth', 'slicer', protocols=('dura_plating_1', 'medic_interface'), now=140.0,
            )
            self.assertTrue(ok_lt, msg_lt)
            self.assertEqual(rec_lt['upkeep'], 30)
            self.assertEqual(rec_lt['ac_bonus'], 1)
            self.assertTrue(rec_lt['has_medic_interface'])
            # Fill remaining 2 slots up to 4-slot cap (1 human + 1 LT + 2 mercs = 4)
            self.assertTrue(daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'tank', now=141.0)[0])
            self.assertTrue(daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'melee', now=142.0)[0])
            ok_cap, _, _ = daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'ranged', now=143.0)
            self.assertFalse(ok_cap)

    def test_comlink_fit_protocols_menu_flow_k1_and_combined(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            # Combined mode: droid row opens Fit Protocols with Reflex Protocol & Medic Interface on page 2
            host, daemon, _ = self._make_daemon(Path(td) / 'comb', galaxy_mode='combined', zone_id='danm13')
            g_carth = host.clients[0]

            # Pool page 1 contains 'ranged' (Outer Rim Sharpshooter) & 'melee'
            self.assertTrue(comlink_mod.open_mercenary_menu(daemon, 1, 'Carth', g_carth, page=1))
            m_spec = self._last_menu(host)
            settings_page._validate_spec(m_spec)
            self.assertIn('Fit & Hire', m_spec['rows'][0])

            # Selecting row 0 ('ranged') opens Fit Protocols page 1/2
            host.chat_inbox.append('Carth: !_menu 0')
            daemon._process_chat_and_clicks({'clients': host.clients})
            p0 = self._last_menu(host)
            settings_page._validate_spec(p0)
            self.assertEqual(p0['title'], 'FIT DROID PROTOCOLS (1/2)')

            # Select Dura Plating Mk II (row 1 = 0-indexed 1), swap cleanly to Mk III (0-indexed 2), go to page 2 (0-indexed 3)
            host.chat_inbox.append('Carth: !_menu 1')
            daemon._process_chat_and_clicks({'clients': host.clients})
            host.chat_inbox.append('Carth: !_menu 2')
            daemon._process_chat_and_clicks({'clients': host.clients})
            host.chat_inbox.append('Carth: !_menu 3')
            daemon._process_chat_and_clicks({'clients': host.clients})
            p1 = self._last_menu(host)
            settings_page._validate_spec(p1)
            self.assertEqual(p1['title'], 'FIT DROID PROTOCOLS (2/2)')
            self.assertTrue(any('Reflex Protocol' in r for r in p1['rows']))
            self.assertIn('Slots (1/2): Dura Plating Mk III', p1['text'])

            # Select Reflex Protocol (row 0 on page 2) -> click Hire (index 3 on 5-row page 2)
            host.chat_inbox.append('Carth: !_menu 0')
            daemon._process_chat_and_clicks({'clients': host.clients})
            p1_after = self._last_menu(host)
            settings_page._validate_spec(p1_after)
            self.assertIn('2/2', p1_after['rows'][3])
            host.chat_inbox.append('Carth: !_menu 3')
            daemon._process_chat_and_clicks({'clients': host.clients})
            hired = daemon.merc_mgr.mercs_for_owner('Carth')
            self.assertEqual(len(hired), 1)
            self.assertEqual(hired[0]['protocols'], ['dura_plating_3', 'reflex_protocol'])
            self.assertEqual(hired[0]['ac_bonus'], 3)

            # Page 0 row 0 ('tank') skips Fit Protocols and hires directly; K1 page 2 hides Reflex Protocol
            k1_host, k1_daemon, _ = self._make_daemon(Path(td) / 'k1', galaxy_mode='k1', zone_id='tar_m03aa')
            k1_g = k1_host.clients[0]
            self.assertTrue(comlink_mod.open_droid_protocol_menu(k1_daemon, 1, 'Carth', k1_g, 'ranged', page=1))
            k1_p1 = self._last_menu(k1_host)
            settings_page._validate_spec(k1_p1)
            self.assertFalse(any('Reflex Protocol' in r for r in k1_p1['rows']))
            self.assertTrue(any('Medic Interface' in r for r in k1_p1['rows']))

            self.assertTrue(comlink_mod.open_mercenary_menu(k1_daemon, 1, 'Carth', k1_g, page=0))
            k1_m0 = self._last_menu(k1_host)
            settings_page._validate_spec(k1_m0)
            k1_host.chat_inbox.append('Carth: !_menu 0')
            k1_daemon._process_chat_and_clicks({'clients': k1_host.clients})
            self.assertEqual(len(k1_daemon.merc_mgr.mercs_for_owner('Carth')), 1)
            self.assertEqual(k1_daemon.merc_mgr.mercs_for_owner('Carth')[0]['key'], 'tank')

    def test_slicer_droid_tpl_bio_sanitization_and_upkeep_retry_backoff(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            host, daemon, _ = self._make_daemon(Path(td), galaxy_mode='combined', zone_id='danm13')
            daemon.merc_mgr.upkeep_interval_sec = 3600.0
            g_carth = host.clients[0]

            # 1. Slicer preset (T3-V9) summons binary-verified droid template g_assaultdroid01 (NOT g_darkjedi01)
            ok_lt, msg_lt, rec_lt = daemon.merc_mgr.summon_lieutenant(
                daemon, g_carth, 'Carth', 'slicer', protocols=('medic_interface',), now=100.0,
            )
            self.assertTrue(ok_lt, msg_lt)
            self.assertEqual(rec_lt['tpl'], 'g_assaultdroid01')
            self.assertTrue(merc_mod.is_droid_merc(tpl=rec_lt['tpl']))

            # 2. customize_lieutenant strips NUL and ANSI control sequences cleanly
            ok_c, _ = daemon.merc_mgr.customize_lieutenant(
                daemon, 'Carth', personality='\x1b[31mSharp\x00 recon droid\nready.\x07',
            )
            self.assertTrue(ok_c)
            cleaned_bio = daemon.merc_mgr.lieutenant_for_owner('Carth')['personality']
            self.assertNotIn('\x1b', cleaned_bio)
            self.assertNotIn('\x00', cleaned_bio)
            self.assertNotIn('\x07', cleaned_bio)

            # 3. RuntimeError during upkeep grant schedules 60s retry instead of skipping 1 full hour
            orig_op = daemon._sandbox_op
            def _fail_grant(op_name, *args):
                if op_name == 'grant':
                    raise RuntimeError('transient grant failure')
                return orig_op(op_name, *args)
            daemon._sandbox_op = _fail_grant
            by_id = {o['id']: o for o in host.nearby}
            by_id[501] = {'id': 501, 'type': 'creature', 'dead': False, 'hp': 120, 'maxhp': 120, 'pos': [10.0, 10.0, 0.0]}
            daemon.merc_mgr.step(daemon, host.clients, by_id, now=3750.0)
            daemon._sandbox_op = orig_op
            lt_after = daemon.merc_mgr.lieutenant_for_owner('Carth')
            self.assertLessEqual(lt_after['next_upkeep_at'], 3810.0)

    def test_comlink_t3_lieutenant_fit_protocols_and_admission_guard(self) -> None:
        from unittest import mock

        with tempfile.TemporaryDirectory() as td:
            host, daemon, _ = self._make_daemon(Path(td), galaxy_mode='combined', zone_id='danm13')
            g_carth = host.clients[0]

            # Admission block guard prevents opening protocol menu
            with mock.patch('kotor_player2.mmo_comlink.admission.service_blocked', return_value=True):
                self.assertFalse(comlink_mod.open_droid_protocol_menu(daemon, 1, 'Carth', g_carth, 'ranged'))
                self.assertFalse(
                    comlink_mod.open_droid_protocol_menu(daemon, 1, 'Carth', g_carth, '', lieutenant_preset='slicer')
                )

            # Switch preset to T3-V9 ('slicer') -> row 0 reads Fit & Summon T3-V9 (Slicer)
            daemon.merc_mgr.get_or_init_lieutenant_profile(daemon, 'Carth', preset_key='slicer')
            self.assertTrue(comlink_mod.open_lieutenant_menu(daemon, 1, 'Carth', g_carth))
            lt_menu = self._last_menu(host)
            settings_page._validate_spec(lt_menu)
            self.assertIn('Fit & Summon T3-V9 (Slicer)', lt_menu['rows'][0])

            # Pick row 0 -> opens Fit Droid Protocols (1/2) with 0 cr base cost
            host.chat_inbox.append('Carth: !_menu 0')
            daemon._process_chat_and_clicks({'clients': host.clients})
            p0 = self._last_menu(host)
            settings_page._validate_spec(p0)
            self.assertEqual(p0['title'], 'FIT DROID PROTOCOLS (1/2)')
            self.assertIn('Total Summon: 0 cr', p0['text'])

            # Pick Dura Plating Mk II (row 1), go to page 2 (row 3), pick Medic Interface (row 1 in Combined)
            host.chat_inbox.append('Carth: !_menu 1')
            daemon._process_chat_and_clicks({'clients': host.clients})
            host.chat_inbox.append('Carth: !_menu 3')
            daemon._process_chat_and_clicks({'clients': host.clients})
            p1 = self._last_menu(host)
            settings_page._validate_spec(p1)
            self.assertEqual(p1['title'], 'FIT DROID PROTOCOLS (2/2)')
            medic_idx = next(i for i, r in enumerate(p1['rows']) if 'Medic Interface' in r)
            host.chat_inbox.append(f'Carth: !_menu {medic_idx}')
            daemon._process_chat_and_clicks({'clients': host.clients})
            p1_sel = self._last_menu(host)
            settings_page._validate_spec(p1_sel)
            self.assertIn('Slots (2/2)', p1_sel['text'])
            self.assertIn('Total Summon: 400 cr | Upkeep: 40 cr/hr', p1_sel['text'])

            # Summon T3-V9 via Summon row (400cr, 2/2) -> tune_npc includes ac_bonus=2 + active menu shows Protocols
            summon_idx = next(i for i, r in enumerate(p1_sel['rows']) if 'Summon T3-V9 (400cr, 2/2)' in r)
            host.chat_inbox.append(f'Carth: !_menu {summon_idx}')
            daemon._process_chat_and_clicks({'clients': host.clients})

            lt = daemon.merc_mgr.lieutenant_for_owner('Carth')
            self.assertIsNotNone(lt)
            self.assertEqual(lt['ac_bonus'], 2)
            self.assertTrue(lt['has_medic_interface'])
            self.assertEqual(lt['protocols'], ['dura_plating_2', 'medic_interface'])
            tune_cmd = next(c for c in reversed(host.commands) if c.startswith('coopsandbox tune_npc '))
            parts = tune_cmd.split()
            self.assertEqual(len(parts), 12)
            self.assertEqual(parts[10], '-')
            self.assertEqual(parts[11], '2')

            self.assertTrue(comlink_mod.open_lieutenant_menu(daemon, 1, 'Carth', g_carth))
            lt_active = self._last_menu(host)
            settings_page._validate_spec(lt_active)
            self.assertTrue(all(len(ln) <= 44 for ln in lt_active['text'].splitlines()))
            self.assertIn('Protocols: Dura Plating Mk II, Medic Interface', lt_active['text'].replace('\n', ' '))

            # Non-droid preset ('vanguard') skips Fit Protocols and summons directly
            host2, daemon2, _ = self._make_daemon(Path(td) / 'van', galaxy_mode='combined', zone_id='danm13')
            g2 = host2.clients[0]
            daemon2.merc_mgr.get_or_init_lieutenant_profile(daemon2, 'Carth', preset_key='vanguard')
            self.assertTrue(comlink_mod.open_lieutenant_menu(daemon2, 1, 'Carth', g2))
            v_menu = self._last_menu(host2)
            self.assertNotIn('Fit & Summon', v_menu['rows'][0])
            host2.chat_inbox.append('Carth: !_menu 0')
            daemon2._process_chat_and_clicks({'clients': host2.clients})
            v_lt = daemon2.merc_mgr.lieutenant_for_owner('Carth')
            self.assertIsNotNone(v_lt)
            self.assertEqual(v_lt['persona_key'], 'vanguard')


if __name__ == '__main__':
    unittest.main()
