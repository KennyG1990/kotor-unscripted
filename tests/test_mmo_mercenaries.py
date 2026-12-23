from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from kotor_player2 import mmo_mercenaries as merc_mod, sandbox_server as srv_mod

ROOT = Path(__file__).resolve().parents[1]


class _BondFakeHost:
    def __init__(self) -> None:
        self.commands: list[str] = []
        self.clients: list[dict] = []
        self.nearby: list[dict] = []
        self.wallets: dict[int, int] = {}
        self.hp_by_id: dict[int, int] = {}
        self.next_id = 9500
        self.fail_next_bond = False

    def add_player(
        self,
        name: str,
        cid: int,
        *,
        gid: int,
        credits: int = 5000,
        hp: int = 100,
        maxhp: int = 100,
        pos: tuple[float, float, float] = (10.0, 10.0, 0.0),
        extra_guest: dict | None = None,
    ) -> dict:
        self.wallets[cid] = credits
        self.hp_by_id[gid] = hp
        guest = {
            'id': gid,
            'position': list(pos),
            'hp': hp,
            'maxHp': maxhp,
            'credits': credits,
        }
        if extra_guest:
            guest.update(extra_guest)
        entry = {
            'clientId': cid,
            'name': name,
            'guest': guest,
            'sheet': {'class_id': guest.get('class_id', 0)},
        }
        self.clients.append(entry)
        self.nearby.append({
            'id': gid,
            'type': 'creature',
            'dead': False,
            'hp': hp,
            'maxhp': maxhp,
            'pos': list(pos),
        })
        return entry

    def cmd(self, text: str) -> dict:
        self.commands.append(text)
        parts = text.split()
        if len(parts) < 2 or parts[0] != 'coopsandbox':
            return {'ok': True, 'output': []}
        op = parts[1]
        if op == 'init_host':
            return {'ok': True, 'output': [json.dumps({'ok': True, 'id': 1, 'x': 10.0, 'y': 10.0, 'z': 0.0})]}
        if op == 'inventory':
            target = parts[2]
            cid = 0
            for c in self.clients:
                if str(c.get('name') or '').lower() == target.lower() or str(c.get('clientId')) == target:
                    cid = int(c.get('clientId') or 0)
                    break
            return {'ok': True, 'output': [json.dumps({'credits': self.wallets.get(cid, 0), 'items': []})]}
        if op == 'spawn':
            self.next_id += 1
            oid = self.next_id
            x, y, z = float(parts[3]), float(parts[4]), float(parts[5])
            hp = int(parts[6])
            self.hp_by_id[oid] = hp
            self.nearby.append({
                'id': oid,
                'type': 'creature',
                'dead': False,
                'hp': hp,
                'maxhp': hp,
                'pos': [x, y, z],
            })
            return {'ok': True, 'output': [json.dumps({'ok': True, 'id': oid, 'x': x, 'y': y, 'z': z})]}
        if op == 'tune_npc':
            return {'ok': True, 'output': [json.dumps({'ok': True})]}
        if op == 'bond':
            if self.fail_next_bond:
                self.fail_next_bond = False
                raise RuntimeError('coopbond: transient failure')
            a_id, b_id, tier = int(parts[2]), int(parts[3]), int(parts[4])
            return {'ok': True, 'output': [json.dumps({'ok': True, 'a': a_id, 'b': b_id, 'tier': tier})]}
        if op == 'grant':
            target = parts[2]
            delta = int(parts[4]) if len(parts) > 4 else int(parts[3])
            cid = 0
            for c in self.clients:
                if str(c.get('name') or '').lower() == target.lower() or str(c.get('clientId')) == target:
                    cid = int(c.get('clientId') or 0)
                    break
            self.wallets[cid] = max(0, self.wallets.get(cid, 0) + delta)
            for c in self.clients:
                if int(c.get('clientId') or 0) == cid:
                    c['guest']['credits'] = self.wallets[cid]
            return {'ok': True, 'output': [json.dumps({'ok': True, 'credits': self.wallets.get(cid, 0)})]}
        if op == 'remove_object':
            oid = int(parts[2])
            self.nearby = [o for o in self.nearby if int(o.get('id') or 0) != oid]
            return {'ok': True, 'output': [json.dumps({'ok': True, 'id': oid})]}
        if op in ('move', 'attack'):
            return {'ok': True, 'output': [json.dumps({'ok': True})]}
        if op == 'sethp':
            oid, hp = int(parts[2]), int(parts[3])
            self.hp_by_id[oid] = hp
            return {'ok': True, 'output': [json.dumps({'ok': True, 'hp': hp})]}
        return {'ok': True, 'output': [json.dumps({'ok': True})]}


class HiredCompanionForceBondTests(unittest.TestCase):
    def _make_daemon(self, tmpdir: Path) -> tuple[_BondFakeHost, srv_mod.SandboxServerDaemon, list[str]]:
        host = _BondFakeHost()
        cfg = srv_mod.SandboxServerConfig(
            zone_id='tar_m02af',
            server_name='BondTest',
            galaxy_mode='combined',
        )
        daemon = srv_mod.SandboxServerDaemon(ROOT, host, tmpdir, cfg, seed=17)
        say_log: list[str] = []
        daemon._say_to_player = lambda owner, entry, msg: say_log.append(f'{owner}:{msg}')
        return host, daemon, say_log

    def test_is_force_merc_and_owner_is_force_user_detection(self) -> None:
        self.assertTrue(merc_mod.is_force_merc(merc_mod.MERC_BY_KEY['healer']))
        self.assertTrue(merc_mod.is_force_merc(merc_mod.MERC_BY_KEY['jedi_sentinel']))
        self.assertTrue(merc_mod.is_force_merc(merc_mod.MERC_BY_KEY['sith_acolyte']))
        self.assertTrue(
            merc_mod.is_force_merc(
                merc_mod.MERC_BY_KEY[merc_mod.SIGNATURE_LIEUTENANT_PRESETS['sentinel']['archetype']],
            ),
        )
        self.assertFalse(merc_mod.is_force_merc(merc_mod.MERC_BY_KEY['tank']))
        self.assertFalse(merc_mod.is_force_merc(merc_mod.MERC_BY_KEY['ranged']))
        self.assertFalse(merc_mod.is_force_merc(merc_mod.MERC_BY_KEY['czerka_heavy']))

        with tempfile.TemporaryDirectory() as td:
            _, daemon, _ = self._make_daemon(Path(td))
            try:
                # Plain Soldier is NOT Force-user
                self.assertFalse(merc_mod.owner_is_force_user(daemon, 'Carth', {'guest': {'class_id': 0}, 'sheet': {}}))
                # Class lists of dicts (nested tuple of lists of dicts)
                self.assertTrue(
                    merc_mod.owner_is_force_user(
                        daemon,
                        'Bastila',
                        {'guest': {'classes': [{'class': 3, 'level': 5}]}, 'sheet': {}},
                    ),
                )
                # Class lists of ints
                self.assertTrue(
                    merc_mod.owner_is_force_user(
                        daemon,
                        'Juhani',
                        {'guest': {'classes': [4]}, 'sheet': {}},
                    ),
                )
                # forceUser / maxFp / awakened player record
                self.assertTrue(merc_mod.owner_is_force_user(daemon, 'ForceFlag', {'guest': {'forceUser': True}}))
                self.assertTrue(merc_mod.owner_is_force_user(daemon, 'FpUser', {'guest': {'maxFp': 30}}))
                prec = daemon._ensure_player('AwakeUser')
                prec['awakened'] = True
                self.assertTrue(merc_mod.owner_is_force_user(daemon, 'AwakeUser', {'guest': {'class_id': 0}}))
                prec_jedi = daemon._ensure_player('JediRec')
                prec_jedi['jedi_class'] = 'Jedi Guardian'
                self.assertTrue(merc_mod.owner_is_force_user(daemon, 'JediRec', {'guest': {}}))
            finally:
                daemon.shutdown()

    def test_auto_bond_strict_cap_non_force_exclusion_and_lieutenant_bond(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            host, daemon, _ = self._make_daemon(Path(td))
            try:
                g_non = host.add_player('Carth', 1, gid=501, credits=10000, extra_guest={'class_id': 0})
                g_force = host.add_player(
                    'Aria',
                    2,
                    gid=502,
                    credits=10000,
                    extra_guest={'classes': [{'class': 3, 'level': 5}], 'forceUser': True},
                )
                g_lt = host.add_player(
                    'Jolee',
                    3,
                    gid=503,
                    credits=10000,
                    extra_guest={'forceUser': True},
                )

                # Non-Force owner hiring Force merc receives NO bond
                ok1, msg1, rec1 = daemon.merc_mgr.hire_merc(daemon, g_non, 'Carth', 'healer', now=10.0)
                self.assertTrue(ok1)
                self.assertEqual(int(rec1.get('force_bond_tier') or 0), 0)
                self.assertFalse(any(c.startswith('coopsandbox bond ') for c in host.commands))

                # Force owner hiring non-Force merc receives NO bond
                ok2, msg2, rec2 = daemon.merc_mgr.hire_merc(daemon, g_force, 'Aria', 'tank', now=11.0)
                self.assertTrue(ok2)
                self.assertEqual(int(rec2.get('force_bond_tier') or 0), 0)
                self.assertNotIn('[Force-Bond', msg2)

                # Force owner hiring Force merc auto-bonds Tier 1
                prec_a = daemon._ensure_player('Aria')
                prec_a['affiliations'] = ['jedi_order']
                prec_a['reputation'] = {'jedi_order': 150}
                ok3, msg3, rec3 = daemon.merc_mgr.hire_merc(daemon, g_force, 'Aria', 'healer', now=12.0)
                self.assertTrue(ok3)
                self.assertIn('[Force-Bond Tier 1]', msg3)
                self.assertEqual(rec3['force_bond_tier'], 1)
                self.assertEqual(rec3['force_bond_key'], 'merc:healer')
                self.assertIn(f"coopsandbox bond 502 {rec3['id']} 1", host.commands)
                self.assertIn('[Bond T1]', daemon.merc_mgr.format_roster(daemon, 'Aria'))

                # Strict 1-bonded-merc cap per owner: hiring 2nd Force merc skips bond
                ok4, msg4, rec4 = daemon.merc_mgr.hire_merc(daemon, g_force, 'Aria', 'jedi_sentinel', now=13.0)
                self.assertTrue(ok4)
                self.assertNotIn('[Force-Bond', msg4)
                self.assertEqual(int(rec4.get('force_bond_tier') or 0), 0)

                # Dismissing bonded merc clears engine bond via tier 0
                cnt_dis, _ = daemon.merc_mgr.dismiss_for_owner(daemon, 'Aria', target='healer')
                self.assertEqual(cnt_dis, 1)
                self.assertIn(f"coopsandbox bond 502 {rec3['id']} 0", host.commands)

                # Force owner summoning sentinel Lieutenant with no active bonded merc auto-bonds Tier 1
                ok_lt, msg_lt, rec_lt = daemon.merc_mgr.summon_lieutenant(daemon, g_lt, 'Jolee', 'sentinel', now=15.0)
                self.assertTrue(ok_lt)
                self.assertIn('[Force-Bond Tier 1]', msg_lt)
                self.assertEqual(rec_lt['force_bond_key'], 'lt:sentinel')
                self.assertIn(f"coopsandbox bond 503 {rec_lt['id']} 1", host.commands)
            finally:
                daemon.shutdown()

    def test_distance_gating_tier10_progression_retry_reconnect_and_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            host, daemon, say_log = self._make_daemon(Path(td))
            try:
                daemon.bond_minutes_per_week = 1.0
                g_aria = host.add_player(
                    'Aria',
                    1,
                    gid=501,
                    credits=1000000,
                    pos=(10.0, 10.0, 0.0),
                    extra_guest={'maxFp': 50},
                )
                # Initial bond call raises -> bond recorded at tier 1 with owner_gid=0 so step() retries
                host.fail_next_bond = True
                ok, _, rec = daemon.merc_mgr.hire_merc(daemon, g_aria, 'Aria', 'healer', now=10.0)
                self.assertTrue(ok)
                mid = int(rec['id'])
                self.assertEqual(rec['force_bond_tier'], 1)
                self.assertEqual(rec['force_bond_owner_gid'], 0)

                # First step (>=1.5s after init) retries initial bond even before advancing tier
                rec['pos'] = [11.0, 10.0, 0.0]
                by_id = {o['id']: o for o in host.nearby}
                daemon.merc_mgr.step(daemon, host.clients, by_id, now=12.0)
                self.assertEqual(rec['force_bond_owner_gid'], 501)
                self.assertIn(f'coopsandbox bond 501 {mid} 1', host.commands)

                # Outside Tier 1 distance (3m): step pauses advancement
                g_aria['guest']['position'] = [20.0, 10.0, 0.0]
                rec['pos'] = [10.0, 10.0, 0.0]
                daemon.merc_mgr.step(daemon, host.clients, by_id, now=612.0)
                self.assertEqual(rec['force_bond_tier'], 1)

                # Back within range: step steadily through Tiers 2..10 (2..10 mins -> 54 min = 3240 sec)
                g_aria['guest']['position'] = [10.0, 10.0, 0.0]
                rec['pos'] = [11.0, 10.0, 0.0]
                t = 612.0
                for next_tier in range(2, 11):
                    t += next_tier * 60.0
                    daemon.merc_mgr.step(daemon, host.clients, by_id, now=t)
                    self.assertEqual(rec['force_bond_tier'], next_tier)
                    self.assertIn(f'coopsandbox bond 501 {mid} {next_tier}', host.commands)

                # Verify combat boon announcements fired for Tiers 5, 7, 8, 10
                joined_say = '\n'.join(say_log)
                for expected_boon in ('Tier 5 (coordinated reroll)', 'Tier 7 (shared self force power)', 'Tier 8 (bond cheat death)', 'Tier 10 (bond damage heal share)'):
                    self.assertIn(expected_boon, joined_say)

                # Already at Tier 10: step does not spuriously mark owner dirty
                daemon._dirty_players.clear()
                daemon.merc_mgr.step(daemon, host.clients, by_id, now=t + 300.0)
                self.assertNotIn('Aria', daemon._dirty_players)

                # Reconnect swaps owner gid 501 -> 901; transient failure leaves old gid & retries on next step
                g_aria['guest']['id'] = 901
                host.fail_next_bond = True
                daemon.merc_mgr.step(daemon, host.clients, by_id, now=t + 360.0)
                self.assertEqual(rec['force_bond_owner_gid'], 501)

                daemon.merc_mgr.step(daemon, host.clients, by_id, now=t + 362.0)
                self.assertEqual(rec['force_bond_owner_gid'], 901)
                self.assertIn(f'coopsandbox bond 901 {mid} 10', host.commands)

                # Dismiss clears bond in engine (tier 0) while player persistence keeps Tier 10; re-hiring restores Tier 10!
                cnt_dis, _ = daemon.merc_mgr.dismiss_for_owner(daemon, 'Aria', target='healer')
                self.assertEqual(cnt_dis, 1)
                self.assertIn(f'coopsandbox bond 901 {mid} 0', host.commands)

                ok_rehire, msg_rehire, rec2 = daemon.merc_mgr.hire_merc(daemon, g_aria, 'Aria', 'healer', now=t + 400.0)
                self.assertTrue(ok_rehire)
                self.assertIn('[Force-Bond Tier 10]', msg_rehire)
                self.assertEqual(rec2['force_bond_tier'], 10)
                self.assertIn(f"coopsandbox bond 901 {rec2['id']} 10", host.commands)
            finally:
                daemon.shutdown()


if __name__ == '__main__':
    unittest.main()
