"""Unit & negative-path hardening tests for v0.6.0-rc7:
- Atomic players.json persistence + .bak recovery on primary corruption
- Raid wipe detection, entity/telegraph cleanup, cooldown, and !raid / RCON reset_raid
- ClusterUdpMux per-session rate limiting on shared LAN/NAT IPs + flood protection
- Server invite suffix parsing (`|k1`, `|k2`, `|combined`) and pure-K1 `--k2merge 0` fallback
"""
from __future__ import annotations

import json
import socket
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kotor_player2 import engine as eng_mod  # noqa: E402
from kotor_player2 import flashpoint as fp_mod  # noqa: E402
from kotor_player2 import launcher_app  # noqa: E402
from kotor_player2 import preflight  # noqa: E402
from kotor_player2 import sandbox as sandbox_mod  # noqa: E402
from kotor_player2 import sandbox_cluster as cluster_mod  # noqa: E402
from kotor_player2 import sandbox_server as server_mod  # noqa: E402
from tools import sandbox_client  # noqa: E402


class _MockHost:
    def __init__(self, clients=()):
        self.ops = []
        self.cmds = []
        self._clients = list(clients)
        self._next_id = 8000

    def state(self, name):
        if name == 'netstatus':
            return {'clients': list(self._clients)}
        return {}

    def cmd(self, line):
        self.cmds.append(str(line))
        return {'ok': True}

    def sandbox_op(self, op, *args):
        self.ops.append((op, args))
        if op in ('spawn', 'spawn_placeable'):
            self._next_id += 1
            return {'id': self._next_id, 'maxhp': 1000}
        if op == 'tune_npc':
            return {'maxhp': 42000, 'level': 50}
        return {'ok': True}


class _RaidDaemonStub:
    def __init__(self, zone_id: str, galaxy_mode: str = 'combined'):
        self.config = types.SimpleNamespace(galaxy_mode=galaxy_mode, boss_hp_multiplier=1.0)
        self.zone = sandbox_mod.ZONE_BY_ID[zone_id]
        self.districts = {'hub_plaza': (10.0, 20.0, 0.0)}
        self.host = _MockHost()
        self.boss = None
        self.boss_kills = 0
        self.wards_shattered = 0
        self._active_guest_names = {'HeroA', 'HeroB'}
        self._downed_players = {}
        self.messages = []
        self.players = {}

    def _sandbox_op(self, op, *args):
        return self.host.sandbox_op(op, *args)

    def _safe_point(self, pos, clearance=0.75):
        return (float(pos[0]), float(pos[1]), float(pos[2]))

    def _say(self, text):
        self.messages.append(str(text))

    def _say_to_player(self, speaker, guest, text):
        self.messages.append(str(text))

    def _ensure_player(self, name, mark_dirty=False, refresh_from_disk=False):
        return self.players.setdefault(name, {'last_level': 50, 'revan_echoes': []})

    def _spawn_hostile_creature(self, templates, pos, *, boss_buff=False, tier='mob', player_count=1, target_level=None):
        res = self._sandbox_op('spawn', templates[0], *pos)
        return int(res['id']), templates[0], 5000

    def _tune_npc_combat_ai(self, cid, tpl, **kw):
        return 25000

    def _send_npc_bark(self, *a, **kw):
        pass

    def _apply_npc_damage(self, *a, **kw):
        pass

    def _clamp_boss_ward_hp(self, *a, **kw):
        pass

    def _reward_all_shard_players(self, *a, **kw):
        pass

    def _grant_xp_and_credits(self, *a, **kw):
        pass

    def _give_item_to_guest(self, *a, **kw):
        pass

    def sync_vault_snapshots(self):
        pass

    def _save_players(self):
        pass

    def grant_revan_echo(self, *a, **kw):
        return False


class TestHardeningRC7(unittest.TestCase):
    def test_atomic_players_save_and_corrupt_primary_recovery(self):
        with tempfile.TemporaryDirectory() as td:
            srv_dir = Path(td) / 'srv'
            srv_dir.mkdir()
            stub = types.SimpleNamespace(
                server_dir=srv_dir,
                shared_players_lock=threading.Lock(),
                _dirty_players={'OfflineHero', 'OnlineHero'},
                _active_guest_names={'OnlineHero'},
                players={
                    'OfflineHero': {'credits': 9900, 'xp_granted': 45000, 'revan_echoes': ['star_forge']},
                    'OnlineHero': {'credits': 500, 'xp_granted': 1200},
                },
                events=[],
            )
            stub._players_path = types.MethodType(server_mod.SandboxServerDaemon._players_path, stub)
            stub._players_backup_path = types.MethodType(server_mod.SandboxServerDaemon._players_backup_path, stub)
            stub._read_json_dict = server_mod.SandboxServerDaemon._read_json_dict
            stub._load_players = types.MethodType(server_mod.SandboxServerDaemon._load_players, stub)
            stub._save_players = types.MethodType(server_mod.SandboxServerDaemon._save_players, stub)

            # First save + second save rotate clean previous snapshot into players.json.bak
            stub._save_players()
            stub.players['OnlineHero']['credits'] = 750
            stub._dirty_players.add('OnlineHero')
            stub._save_players()
            self.assertTrue((srv_dir / 'players.json').is_file())
            self.assertTrue((srv_dir / 'players.json.bak').is_file())
            self.assertEqual(list(srv_dir.glob('*.tmp')), [])

            # Simulate crash leaving truncated corrupt JSON in primary players.json while only OnlineHero is active
            (srv_dir / 'players.json').write_text('{"OnlineHero": {"cred', encoding='utf-8')
            recovered = stub._load_players()
            self.assertIn('OfflineHero', recovered)
            self.assertEqual(recovered['OfflineHero']['credits'], 9900)

            # Subsequent save preserves OfflineHero from .bak and archives corrupt file instead of wiping
            stub.players = {'OnlineHero': {'credits': 800, 'xp_granted': 1500}}
            stub._dirty_players = {'OnlineHero'}
            stub._save_players()
            final_disk = json.loads((srv_dir / 'players.json').read_text(encoding='utf-8'))
            self.assertEqual(final_disk['OfflineHero']['credits'], 9900)
            self.assertEqual(final_disk['OnlineHero']['credits'], 800)
            self.assertGreaterEqual(len(list(srv_dir.glob('players.json.corrupt.*'))), 1)
            self.assertEqual(list(srv_dir.glob('*.tmp')), [])

    def test_raid_wipe_recovery_and_manual_reset_across_all_managers(self):
        for zone_id in ('raid_star_forge', 'raid_ravager', 'raid_trayus', 'raid_revan'):
            daemon = _RaidDaemonStub(zone_id)
            mgr = fp_mod.create_encounter_manager(daemon)
            mgr.start()
            self.assertEqual(mgr.stage, 1)

            # Move encounter to Stage 3 (active boss / twins) and spawn a telegraph
            if zone_id == 'raid_revan':
                mgr._start_stage3_twin_revans()
                self.assertTrue(mgr.twin_active)
            else:
                mgr._start_stage3()
                self.assertIsNotNone(daemon.boss)
            mgr.telegraphs.spawn('wipe_tele', 'circle', (10.0, 20.0, 0.0), 4.0, dur_ms=5000, now=100.0)

            alive_clients = [
                {'id': 1, 'name': 'HeroA', 'guest': {'id': 101, 'name': 'HeroA', 'hp': 120}},
                {'id': 2, 'name': 'HeroB', 'guest': {'id': 102, 'name': 'HeroB', 'hp': 95}},
            ]
            if zone_id == 'raid_revan':
                live_by_id = {
                    int(mgr.dark_revan_id): {'id': int(mgr.dark_revan_id), 'hp': 25000, 'maxhp': 25000, 'dead': False, 'position': [10.0, 20.0, 0.0]},
                    int(mgr.light_revan_id): {'id': int(mgr.light_revan_id), 'hp': 25000, 'maxhp': 25000, 'dead': False, 'position': [12.0, 20.0, 0.0]},
                }
            else:
                bid = int(daemon.boss['id'])
                live_by_id = {
                    bid: {'id': bid, 'hp': 25000, 'maxhp': 25000, 'dead': False, 'position': [12.0, 20.0, 0.0]},
                }
            # Engaging while alive marks _raid_engaged without resetting
            mgr.tick(live_by_id, alive_clients, now=100.0)
            self.assertTrue(mgr._raid_engaged)
            self.assertEqual(mgr.wipe_resets, 0)

            # Negative check: 1 player down while ally alive MUST NOT wipe-reset
            one_down = [
                {'id': 1, 'name': 'HeroA', 'guest': {'id': 101, 'name': 'HeroA', 'hp': 0}},
                {'id': 2, 'name': 'HeroB', 'guest': {'id': 102, 'name': 'HeroB', 'hp': 95}},
            ]
            mgr.tick(live_by_id, one_down, now=100.5)
            mgr.tick(live_by_id, one_down, now=102.0)
            self.assertEqual(mgr.stage, 3)
            self.assertEqual(mgr.wipe_resets, 0)

            # Both downed -> after WIPE_RESET_DELAY_SEC (1.0s < 3.0s evac), encounter auto-resets to Stage 1
            both_down = [
                {'id': 1, 'name': 'HeroA', 'guest': {'id': 101, 'name': 'HeroA', 'hp': 0}},
                {'id': 2, 'name': 'HeroB', 'guest': {'id': 102, 'name': 'HeroB', 'hp': 0}},
            ]
            mgr.tick(live_by_id, both_down, now=103.0)
            self.assertEqual(mgr.stage, 3)
            mgr.tick(live_by_id, both_down, now=104.2)
            self.assertEqual(mgr.stage, 1)
            self.assertEqual(mgr.wipe_resets, 1)
            self.assertEqual(mgr.telegraphs.active, {})
            self.assertIsNone(daemon.boss)
            self.assertTrue(any('remove_object' == op for op, _ in daemon.host.ops))

            # Cooldown blocks immediate spam reset while active; cleared raid (stage 4) resets immediately
            cd_res = mgr.reset_encounter(reason='manual', actor='HeroA', now=105.0)
            self.assertFalse(cd_res['ok'])
            mgr.stage = 4
            clear_res = mgr.reset_encounter(reason='manual', actor='HeroA', now=105.0)
            self.assertTrue(clear_res['ok'])
            self.assertEqual(clear_res['stage'], 1)

    def test_udp_mux_per_session_rate_limit_preserves_lan_peers_and_blocks_floods(self):
        shard = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        shard.bind(('127.0.0.1', 0))
        front_port = eng_mod.available_port(socket.SOCK_DGRAM)
        mux = cluster_mod.ClusterUdpMux(
            '127.0.0.1', front_port, int(shard.getsockname()[1]),
            max_pps_per_ip=50, max_pps_per_session=50,
        )
        try:
            a1 = ('192.168.1.50', 41001)
            a2 = ('192.168.1.50', 41002)
            # Register two sessions behind the same NAT/LAN IP
            with mux._lock:
                s1 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s2 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                mux._sessions[a1] = [s1, 27016, 100.0]
                mux._sessions[a2] = [s2, 27016, 100.0]
            try:
                now = 100.0
                # Session 1 uses its full 50 pps allowance and gets capped on packet 51
                self.assertTrue(all(mux._allow_packet(a1, 64, now) for _ in range(50)))
                self.assertFalse(mux._allow_packet(a1, 64, now))
                # Session 2 on the SAME IP still has its full 50 pps budget untouched!
                self.assertTrue(all(mux._allow_packet(a2, 64, now) for _ in range(50)))
                self.assertFalse(mux._allow_packet(a2, 64, now))

                # Unregistered flood port from same IP is strictly capped at max_pps_per_ip
                flood_addr = ('192.168.1.50', 49999)
                self.assertTrue(all(mux._allow_packet(flood_addr, 64, now) for _ in range(50)))
                self.assertFalse(mux._allow_packet(flood_addr, 64, now))
            finally:
                s1.close()
                s2.close()
        finally:
            mux.stop()
            shard.close()

    def test_invite_mode_parsing_launcher_override_and_pure_k1_isolation(self):
        self.assertEqual(sandbox_mod.parse_server_invite('192.168.1.10:27016|combined'), ('192.168.1.10:27016', 'combined'))
        self.assertEqual(sandbox_mod.parse_server_invite('10.0.0.5:27016|K2'), ('10.0.0.5:27016', 'k2'))
        self.assertEqual(sandbox_mod.parse_server_invite('10.0.0.5:27016|bogus'), ('10.0.0.5:27016|bogus', ''))
        self.assertEqual(sandbox_mod.parse_server_invite('127.0.0.1:27016'), ('127.0.0.1:27016', ''))

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for gpath, exe_name, rim_name in (
                (root / 'test-install', 'swkotor.exe', 'modules/end_m01aa.rim'),
                (root / 'games' / 'k2', 'swkotor2.exe', 'modules/001ebo.rim'),
            ):
                for fname in ('chitin.key', 'dialog.tlk', exe_name, 'data/2da.bif', rim_name):
                    (gpath / fname).parent.mkdir(parents=True, exist_ok=True)
                    (gpath / fname).write_bytes(b'k' * 2048)
            k2_real = root / 'games' / 'k2'

            # Pure k1 mode stays pure K1 even when a valid K2 install exists on disk
            args_k1 = sandbox_client.build_client_args(
                Path('engine.exe'), root / 'test-install', 'SoloK1', '127.0.0.1:27016',
                galaxy_mode='k1', k1_dir=root / 'test-install', k2_dir=k2_real,
            )
            self.assertNotIn('--k2game', args_k1)
            self.assertNotIn('--k2merge', args_k1)
            self.assertEqual(args_k1[args_k1.index('--hud') + 1], 'k1')

            # Combined mode with valid K2 install activates the full K2 overlay
            args_comb = sandbox_client.build_client_args(
                Path('engine.exe'), root / 'test-install', 'SoloComb', '127.0.0.1:27016',
                galaxy_mode='combined', k1_dir=root / 'test-install', k2_dir=k2_real,
            )
            self.assertIn('--k2game', args_comb)
            self.assertEqual(args_comb[args_comb.index('--k2merge') + 1], '1')
            self.assertEqual(args_comb[args_comb.index('--hud') + 1], 'k2')

            # Without a valid K2 install, --k2game/--k2merge are omitted and HUD falls back to k1
            k2_missing = root / 'games' / 'missing'
            args_no_k2 = sandbox_client.build_client_args(
                Path('engine.exe'), root / 'test-install', 'OnlyK1', '127.0.0.1:27016',
                galaxy_mode='k1', k1_dir=root / 'test-install', k2_dir=k2_missing,
            )
            self.assertNotIn('--k2game', args_no_k2)
            self.assertNotIn('--k2merge', args_no_k2)
            self.assertEqual(args_no_k2[args_no_k2.index('--hud') + 1], 'k1')

            # Launcher connect_sandbox_client overrides stale client galaxy_mode='k1' from invite '|combined'
            eng_bytes = b'eng-rc7'
            eng_sha = __import__('hashlib').sha256(eng_bytes).hexdigest()
            for d in (root / 'play' / 'fork', root / 'play' / 'fork' / 'host', root / 'play' / 'fork' / 'join'):
                d.mkdir(parents=True, exist_ok=True)
                (d / 'engine.exe').write_bytes(eng_bytes)
                for dll in preflight.CORE_ENGINE_DLLS + preflight.VC_DLLS:
                    (d / dll).write_bytes(b'dll')
            (root / 'play' / 'fork' / 'engine.json').write_text(json.dumps({
                'name': 'test', 'source_commit': 'rc7', 'sha256': eng_sha,
            }), encoding='utf-8')
            (root / 'player2-game.json').write_text(json.dumps({
                'game': 'KotOR: Unscripted', 'game_client_id': '11111111-2222-3333-4444-555555555555',
            }), encoding='utf-8')
            spawned = {}

            class _Proc:
                pid = 9999
                def poll(self):
                    return None

            def _spawner(cmd, meta):
                spawned['cmd'] = cmd
                spawned['meta'] = meta
                return _Proc()

            st = launcher_app.LauncherState(root, client_spawner=_spawner, sandbox_server_dir=root / 'sbx')
            res = st.connect_sandbox_client({
                'address': '192.168.1.99:27016|combined',
                'player_name': 'FriendJoin',
                'galaxy_mode': 'k1',
            })
            self.assertTrue(res['ok'])
            self.assertEqual(res['address'], '192.168.1.99:27016')
            self.assertEqual(spawned['meta']['galaxy_mode'], 'combined')
            self.assertEqual(spawned['cmd'][spawned['cmd'].index('--galaxy-mode') + 1], 'combined')
            self.assertEqual(spawned['cmd'][spawned['cmd'].index('--address') + 1], '192.168.1.99:27016')

    def test_net2_client_impairment_flags_default_off_and_opt_in(self):
        from tools import sandbox_client

        base = sandbox_client.build_client_args(
            Path('engine.exe'), Path('game'), 'CleanHero', '127.0.0.1:27016',
        )
        self.assertNotIn('--coop-fake-lag-ms', base)
        self.assertNotIn('--coop-fake-loss-pct', base)
        self.assertNotIn('--coop-fake-jitter-ms', base)

        harsh = sandbox_client.build_client_args(
            Path('engine.exe'), Path('game'), 'ImpairedHero', '127.0.0.1:27016',
            fake_lag_ms=150, fake_loss_pct=8.0, fake_jitter_ms=40,
        )
        self.assertEqual(harsh[harsh.index('--coop-fake-lag-ms') + 1], '150')
        self.assertEqual(harsh[harsh.index('--coop-fake-loss-pct') + 1], '8.0')
        self.assertEqual(harsh[harsh.index('--coop-fake-jitter-ms') + 1], '40')


if __name__ == '__main__':
    unittest.main()
