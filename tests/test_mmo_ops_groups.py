"""Tests for GROUP-1: 8-12p Multi-Squad !ops Raid Groups, 4/4 !party preservation, and 16p cluster horizontal overflow."""
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from kotor_player2 import mmo_raids as raids_mod  # noqa: E402
from kotor_player2 import sandbox as sandbox_mod  # noqa: E402
from kotor_player2 import sandbox_cluster as cluster_mod  # noqa: E402
from kotor_player2 import sandbox_server as sbx_srv  # noqa: E402
from test_launcher_server import _make_fake_mod_root  # noqa: E402
from test_sandbox_server import FakeDedicatedHost  # noqa: E402


class OpsGroupsAndScalingTest(unittest.TestCase):
    def _clients(self, count: int):
        return [
            {
                'id': 10 + i,
                'name': f'Hero{i}',
                'guest': {
                    'id': 200 + i,
                    'name': f'Hero{i}',
                    'level': 50,
                    'hp': 300,
                    'credits': 1000,
                    'position': [10.0 + i * 0.5, 10.0, 0.0],
                },
            }
            for i in range(1, count + 1)
        ]

    def test_ops_groups_rejected_in_hub_and_fp_and_support_12p_in_raid(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            for non_raid in ('manm26aa', 'danm14aa', 'fp_enclave'):
                cfg = sbx_srv.SandboxServerConfig(zone_id=non_raid, bot_count=0).clean()
                h = FakeDedicatedHost(module=sandbox_mod.ZONE_BY_ID[non_raid].engine_module)
                d = sbx_srv.SandboxServerDaemon(root, h, Path(tmp) / f's_{non_raid}', cfg, seed=1)
                d.initialize_world()
                ok, msg = d.ops_mgr.create(d, 'Hero1')
                self.assertFalse(ok)
                self.assertIn('only be formed inside open raid arenas', msg)

            # In open raid arena: 3 linked 4-player squads -> 12 members sync shared C++ party ID
            clients = self._clients(13)
            host = FakeDedicatedHost(module=sandbox_mod.ZONE_BY_ID['raid_star_forge'].engine_module)
            host.clients = clients
            cfg_r = sbx_srv.SandboxServerConfig(zone_id='raid_star_forge', bot_count=0, galaxy_mode='combined').clean()
            daemon = sbx_srv.SandboxServerDaemon(root, host, Path(tmp) / 'srv_raid', cfg_r, seed=2)
            daemon.initialize_world()

            # Build 3 separate 4-man !party squads (1-4, 5-8, 9-12)
            for base in (1, 5, 9):
                leader = f'Hero{base}'
                daemon._handle_party_command(leader, clients[base - 1], 'create', clients)
                for off in range(1, 4):
                    m = f'Hero{base + off}'
                    daemon._handle_party_command(leader, clients[base - 1], f'invite {m}', clients)
                    daemon._handle_party_command(m, clients[base + off - 1], 'accept', clients)
                self.assertEqual(len(daemon._party_of(leader)['members']), 4)

            # Regular !party rejects 5th member cleanly
            daemon._handle_party_command('Hero1', clients[0], 'invite Hero13', clients)
            self.assertNotIn('Hero13', daemon.party_invites)

            # Link all 3 squads into one 12-player Ops Raid Group
            self.assertIsNotNone(daemon._handle_ops_command('Hero1', clients[0], 'create', clients))
            for sq_lead in (5, 9):
                lname = f'Hero{sq_lead}'
                daemon._handle_ops_command('Hero1', clients[0], f'invite {lname}', clients)
                daemon._handle_ops_command(lname, clients[sq_lead - 1], 'accept', clients)

            ops = daemon.ops_mgr.ops_of('Hero1')
            self.assertEqual(len(daemon.ops_mgr.members_of(ops)), 12)
            self.assertEqual(len(ops['squads']), 3)
            self.assertTrue(daemon.ops_mgr.blocks_ai_mercenaries('Hero1'))
            self.assertTrue(daemon._same_alignment_friendly('Hero1', 'Hero12'))

            # 13th member deterministically rejected!
            host.chat_lines.clear()
            daemon._handle_ops_command('Hero1', clients[0], 'invite Hero13', clients)
            self.assertTrue(any('exceed 12 players' in e for e in daemon.events))

            # C++ customParty synced to unified Ops ID (10000 + ops['id'])
            expected_cpp_pid = raids_mod.OPS_CPP_PARTY_OFFSET + ops['id']
            self.assertEqual(daemon._synced_party['Hero1'], expected_cpp_pid)
            self.assertEqual(daemon._synced_party['Hero12'], expected_cpp_pid)

            # Leader disconnect / eviction promotes next leader & frees slot cleanly
            daemon._evict_player('Hero1')
            ops_after = daemon.ops_mgr.ops_of('Hero2')
            self.assertEqual(len(daemon.ops_mgr.members_of(ops_after)), 11)
            self.assertEqual(ops_after['leader'], 'Hero2')

    def test_cluster_enforces_16p_cap_and_spawns_horizontal_overflow_shard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            mod_dir = root / 'test-install' / 'modules'
            mod_dir.mkdir(parents=True, exist_ok=True)
            for modname in ('danm13', 'danm14aa', 'manm26aa'):
                (mod_dir / f'{modname}.rim').write_bytes(b'RIM ')

            spawned_hosts = {}

            def spawner(shard_cfg, shard_dir):
                h = FakeDedicatedHost(module=sandbox_mod.ZONE_BY_ID[shard_cfg.zone_id].engine_module)
                spawned_hosts[shard_dir.name] = h
                return {'host': h, 'proc': None, 'log_handle': None}

            cfg = sbx_srv.SandboxServerConfig(zone_id='manm26aa', port=27100, max_players=16, shard_port_span=4, bot_count=0, enforce_raid_attunement=False).clean()
            coord = cluster_mod.SandboxClusterCoordinator(root, Path(tmp) / 'srv', cfg, shard_spawner=spawner)
            gw = coord.ensure_shard('manm26aa')
            sh1 = coord.ensure_shard('danm14aa')
            sh1['last_clients'] = [{'id': i, 'name': f'P{i}', 'guest': {'id': 100 + i, 'name': f'P{i}'}} for i in range(16)]

            # 17th player on danm14aa spills cleanly onto horizontal overflow `danm14aa#2`
            src_guest = {'id': 99, 'name': 'Traveller17', 'guest': {'id': 299, 'name': 'Traveller17'}, 'address': '127.0.0.1:40099'}
            gw['daemon'].host.clients = [src_guest]
            ok = coord.request_player_transfer(gw['daemon'], src_guest, 'danm14aa')
            self.assertTrue(ok)
            self.assertIn('danm14aa#2', coord.shards)
            self.assertEqual(coord.shards['danm14aa#2']['zone_id'], 'danm14aa')
            self.assertNotEqual(coord.shards['danm14aa#2']['port'], sh1['port'])

            # Exhausting shard_port_span rejects extra overflow cleanly with [SHARD FULL]
            coord.shards['danm14aa#2']['last_clients'] = [{'id': i, 'name': f'Q{i}', 'guest': {'id': 200 + i, 'name': f'Q{i}'}} for i in range(16)]
            coord.ensure_shard('tar_m02aa')  # consumes 4th slot of shard_port_span=4
            self.assertFalse(coord.request_player_transfer(gw['daemon'], src_guest, 'danm14aa'))
            self.assertNotIn(src_guest, gw['daemon'].host.clients)
            next_guest = dict(id=100, name='Traveller18', guest=dict(id=300, name='Traveller18'))
            gw['daemon'].host.clients.append(next_guest)
            ok_full = coord.request_player_transfer(gw['daemon'], next_guest, 'danm14aa')
            self.assertFalse(ok_full)
            self.assertTrue(any('[SHARD FULL]' in m for m in gw['daemon'].events))


if __name__ == '__main__':
    unittest.main()
