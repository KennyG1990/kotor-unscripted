"""Mandalorian Arena Champion relocates out of safe HQ 402dxn into Battle Circle in 401dxn (#273)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / 'tests'):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from kotor_player2 import sandbox as sandbox_mod  # noqa: E402
from kotor_player2 import sandbox_server as sbx_srv  # noqa: E402
from kotor_player2.world_director import catalog  # noqa: E402
from test_raid3_legendary_cadence import _FakeHost  # noqa: E402


class _ArenaHost(_FakeHost):
    def __init__(self, zone_id: str, clients=()):
        super().__init__(clients)
        self.zone_id = zone_id
        self.next_oid = 400
        self.placeables = []
        self.spawned = []
        self.dead_ids = set()

    def state(self, what=''):
        if str(what).startswith('dumpstate'):
            nearby = []
            for sp in self.spawned:
                nearby.append({
                    'id': sp['id'],
                    'type': 'creature',
                    'tag': sp['tpl'],
                    'name': sp['tpl'],
                    'pos': [10.0, 10.0, 0.0],
                    'hp': 0 if sp['id'] in self.dead_ids else 2400,
                    'maxhp': 2400,
                    'dead': sp['id'] in self.dead_ids,
                })
            for c in self._clients:
                g = c.get('guest') or {}
                nearby.append({'id': g.get('id', 101), 'type': 'creature', 'name': g.get('name', 'Aria'), 'pos': [12.0, 10.0, 0.0], 'hp': 200, 'maxhp': 200, 'dead': False})
            return {'leader': 1, 'player': 1, 'leaderPos': [0.0, 0.0, 0.0], 'nearby': nearby}
        if str(what).startswith('cooplegend '):
            self.next_oid += 1
            return {'id': self.next_oid, 'tag': 'mmo_bot'}
        return super().state(what)

    def cmd(self, line):
        s = str(line or '')
        if s.startswith('coopsandbox '):
            parts = s.split()
            if len(parts) >= 2:
                res = self.sandbox_op(parts[1], *parts[2:])
                return {'ok': True, 'output': [json.dumps(res)]}
        return {'ok': True}

    def sandbox_op(self, op, *args):
        if op == 'spawn_placeable':
            self.next_oid += 1
            rec = {'id': self.next_oid, 'tag': str(args[1]), 'role': str(args[2]), 'pos': [float(args[3]), float(args[4]), float(args[5])]}
            self.placeables.append(rec)
            return {'ok': True, 'id': rec['id'], 'x': rec['pos'][0], 'y': rec['pos'][1], 'z': rec['pos'][2], 'wall_hugged': True}
        if op == 'spawn':
            self.next_oid += 1
            oid = self.next_oid
            self.spawned.append({'id': oid, 'tpl': str(args[0])})
            return {'ok': True, 'id': oid, 'name': str(args[0]), 'maxhp': 2400}
        if op == 'tune_npc':
            return {'ok': True, 'maxhp': 2400, 'level': 38}
        return super().sandbox_op(op, *args)


class MandalorianArenaChampionTests(unittest.TestCase):
    def test_arena_champion_moved_out_of_safe_402dxn_hq_into_401dxn_battle_circle(self):
        self.assertNotIn('402dxn', catalog.BOSS_BY_ZONE)
        self.assertIn('401dxn', catalog.ARENA_CHALLENGER_BY_ZONE)
        name, tpl, add_tpl, xp, credits = catalog.ARENA_CHALLENGER_BY_ZONE['401dxn']
        self.assertEqual(name, 'Mandalorian Arena Champion')
        self.assertEqual(tpl, 'g_mandalor03')
        self.assertEqual(add_tpl, 'g_mandalor01')
        self.assertFalse(sandbox_mod.ZONE_BY_ID['401dxn'].is_safe_zone)
        self.assertTrue(sandbox_mod.ZONE_BY_ID['402dxn'].is_safe_zone)

    def test_401dxn_initializes_battle_circle_summons_champion_and_pays_victory(self):
        clients = [{'id': 7, 'name': 'Vorn', 'guest': {'id': 101, 'name': 'Vorn', 'level': 38, 'hp': 450, 'position': [10.0, 10.0, 0.0]}}]
        with tempfile.TemporaryDirectory() as tmp:
            host = _ArenaHost('401dxn', clients=clients)
            cfg = sbx_srv.SandboxServerConfig(zone_id='401dxn', galaxy_mode='combined', bot_count=0, port=27410).clean()
            daemon = sbx_srv.SandboxServerDaemon(ROOT, host, Path(tmp), cfg, seed=1)
            daemon.initialize_world()

            self.assertEqual(daemon.boss['name'], 'Elder Dxun Zakkeg')
            self.assertIn('arena_challenge', daemon.terminals)
            self.assertEqual(daemon.terminals['arena_challenge']['name'], 'Mandalorian Battle Circle')
            self.assertIsNotNone(daemon.arena_challenge)
            self.assertIsNone(daemon.arena_challenge['id'])

            # Click the Battle Circle -> summons Mandalorian Arena Champion + wingman
            spawned_before = len(host.spawned)
            daemon._poll_interactions(clients, {}, 100.0, polled_events=[
                dict(clientId=7, player='Vorn', role='arena_challenge', targetId=daemon.terminals['arena_challenge']['id'])
            ])
            self.assertTrue(daemon.arena_challenge['active'])
            champ_id = daemon.arena_challenge['id']
            self.assertIsNotNone(champ_id)
            new_tpls = [s['tpl'] for s in host.spawned[spawned_before:]]
            self.assertIn('g_mandalor03', new_tpls)
            self.assertIn('g_mandalor01', new_tpls)

            # Re-clicking while alive refuses duplicate spawn
            daemon._latest_clients_cache = clients
            self.assertFalse(daemon._trigger_arena_challenge('Vorn', clients[0]['guest'], 110.0))

            # Defeat champion -> Victory awards XP, credits, trophy, and enters 300s cooldown
            host.dead_ids.add(champ_id)
            dump = host.state('dumpstate 1000')
            by_id = {x['id']: x for x in dump['nearby']}
            daemon._tick_arena_challenge(120.0, by_id, clients, clients)
            self.assertIsNone(daemon.arena_challenge['id'])
            self.assertEqual(daemon.arena_challenge['kills'], 1)
            prec = daemon._ensure_player('Vorn')
            self.assertIn('Mandalorian Arena Champion Trophy', prec.get('raid_trophies') or [])

            # Cooling down refuses immediate re-summon
            self.assertFalse(daemon._trigger_arena_challenge('Vorn', clients[0]['guest'], 150.0))


if __name__ == '__main__':
    unittest.main()
