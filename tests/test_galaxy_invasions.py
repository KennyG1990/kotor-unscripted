from __future__ import annotations

import json
import math
from pathlib import Path
import tempfile
import unittest

from kotor_player2 import (
    mmo_events as events_mod,
    sandbox_cluster as cluster_mod,
    sandbox_server as srv_mod,
)


ROOT = Path(__file__).resolve().parents[1]


class _EventFakeHost:
    def __init__(self):
        self.commands: list[str] = []
        self.say_to_log: list[tuple[str, str]] = []
        self.clients: list[dict] = []
        self.wallets: dict[int, int] = {}
        self.nearby: list[dict] = []
        self.next_id = 7100

    def add_player(self, name: str, cid: int, *, gid: int, pos=(40.0, 20.0, 0.0)):
        self.wallets[cid] = 1000
        self.clients.append({
            'id': cid,
            'name': name,
            'guest': {
                'id': gid,
                'name': name,
                'level': 8,
                'xp': 25000,
                'hp': 120,
                'maxHp': 120,
                'credits': 1000,
                'position': list(pos),
            },
        })

    def cmd(self, text: str) -> dict:
        s = str(text)
        self.commands.append(s)
        if s.startswith('coopsandbox spawn_placeable '):
            oid = self.next_id
            self.next_id += 1
            parts = s.split()
            x, y, z = float(parts[5]), float(parts[6]), float(parts[7])
            self.nearby.append({'id': oid, 'type': 'placeable', 'pos': [x, y, z]})
            return {'ok': True, 'output': [json.dumps({'ok': True, 'id': oid, 'x': x, 'y': y, 'z': z})]}
        if s.startswith('coopsandbox spawn '):
            oid = self.next_id
            self.next_id += 1
            parts = s.split()
            x, y, z = float(parts[3]), float(parts[4]), float(parts[5])
            hpv = int(parts[7]) if len(parts) > 7 else 160
            self.nearby.append({'id': oid, 'type': 'creature', 'dead': False, 'hp': hpv, 'maxhp': hpv, 'pos': [x, y, z], 'hostile': True, 'faction': 1})
            return {'ok': True, 'output': [json.dumps({'ok': True, 'id': oid, 'hp': hpv, 'maxhp': hpv, 'x': x, 'y': y, 'z': z})]}
        if s.startswith('coopsandbox grant '):
            parts = s.split()
            tok = int(parts[2])
            self.wallets[tok] = max(0, self.wallets.get(tok, 0) + int(parts[4]))
            client = next(c for c in self.clients if c['id'] == tok)
            guest = client['guest']
            guest['credits'] = self.wallets[tok]
            guest['xp'] += int(parts[3])
            data = dict(ok=True, guest=client['name'], xp=guest['xp'], credits=guest['credits'], items=[], skipped=[])
            return dict(ok=True, output=[json.dumps(data)])
        if s.startswith('coopsandbox remove_object '):
            oid = int(s.split()[2])
            self.nearby = [o for o in self.nearby if int(o.get('id') or 0) != oid]
            return {'ok': True, 'output': [json.dumps({'ok': True})]}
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


class GalaxyInvasionTests(unittest.TestCase):
    def _make_daemon(self, td: Path, *, zone_id: str = 'tar_m03aa', enemy_hp_mult: float = 2.0):
        host = _EventFakeHost()
        host.add_player('Defender', 1, gid=501, pos=(60.0, 20.0, 0.0))
        host.add_player('SlackAfk', 2, gid=502, pos=(-100.0, -100.0, 0.0))
        cfg = srv_mod.SandboxServerConfig(
            zone_id=zone_id,
            server_name='EventTest',
            galaxy_mode='k1',
            enemy_hp_multiplier=enemy_hp_mult,
            event_interval_sec=120,
        )
        daemon = srv_mod.SandboxServerDaemon(ROOT, host, td, cfg, seed=7)
        daemon.districts = {'hub_plaza': [0.0, 0.0, 0.0], 'outpost_ridge': [60.0, 20.0, 0.0]}
        say_log: list[str] = []
        daemon._say = lambda m: say_log.append(m)
        return host, daemon, say_log

    def test_wave_progression_commander_chest_claim_and_anti_farm_locks(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            host, daemon, say_log = self._make_daemon(Path(td), zone_id='tar_m03aa', enemy_hp_mult=2.0)

            ok, msg = daemon.event_mgr.start_event(daemon, reason='rcon', now=100.0, pack_idx=0)
            self.assertTrue(ok, msg)
            ev = daemon.event_mgr.active_event
            self.assertIsNotNone(ev)
            self.assertGreaterEqual(math.dist(ev['anchor'][:2], [0.0, 0.0]), events_mod.EVENT_HUB_CLEARANCE_M)

            # Negative: single active_event lock refuses overlapping event
            ok_dup, msg_dup = daemon.event_mgr.start_event(daemon, reason='rcon', now=101.0)
            self.assertFalse(ok_dup)
            self.assertIn('already active', msg_dup)

            # Check HP scaling applied (`160 * 2.0 = 320`)
            spawn_cmds = [c for c in host.commands if c.startswith('coopsandbox spawn ')]
            self.assertEqual(len(spawn_cmds), 3)
            self.assertTrue(all(c.endswith(' 320') for c in spawn_cmds))

            # Tick with Defender near Wave 1 -> kill Wave 1 -> Wave 2 spawns
            by_id = {o['id']: o for o in host.nearby}
            daemon.event_mgr.step(daemon, host.clients, by_id, now=102.0)
            self.assertIn('Defender', ev['participants'])
            self.assertNotIn('SlackAfk', ev['participants'])

            for mid in ev['mob_ids']:
                by_id[mid]['dead'] = True
            daemon.event_mgr.step(daemon, host.clients, by_id, now=103.0)
            self.assertEqual(ev['stage'], 'wave2')
            self.assertEqual(len(ev['mob_ids']), 4)

            # Kill Wave 2 -> Commander spawns
            by_id = {o['id']: o for o in host.nearby}
            for mid in ev['mob_ids']:
                by_id[mid]['dead'] = True
            daemon.event_mgr.step(daemon, host.clients, by_id, now=104.0)
            self.assertEqual(ev['stage'], 'commander')
            self.assertEqual(len(ev['mob_ids']), 1)

            # Kill Commander -> Shared PLC_METAL_CASE (138) cache spawns!
            by_id = {o['id']: o for o in host.nearby}
            by_id[ev['mob_ids'][0]]['dead'] = True
            daemon.event_mgr.step(daemon, host.clients, by_id, now=105.0)
            self.assertEqual(ev['stage'], 'chest')
            self.assertGreater(ev['chest_id'], 0)

            eid = ev['event_id']
            # AFK player who stayed 100m away is rejected without participation
            ok_afk, msg_afk = daemon.event_mgr.handle_chest_interact(daemon, host.clients[1], 'SlackAfk', eid, 106.0)
            self.assertFalse(ok_afk)
            self.assertIn('participation', msg_afk.lower())

            # Defender claims chest cleanly (+Salvage Cores, XP, credits) and duplicate claim is rejected
            ok_c1, msg_c1 = daemon.event_mgr.handle_chest_interact(daemon, host.clients[0], 'Defender', eid, 107.0)
            self.assertTrue(ok_c1, msg_c1)
            self.assertIn('+420 XP, +275 cr', msg_c1)
            self.assertEqual(daemon.craft_mgr.salvage_balance('Defender').get('salvage_core_t1', 0), 2)
            ok_c2, msg_c2 = daemon.event_mgr.handle_chest_interact(daemon, host.clients[0], 'Defender', eid, 108.0)
            self.assertFalse(ok_c2)
            self.assertIn('already claimed', msg_c2.lower())

            # Chest expiry cleans up prop with zero orphans
            daemon.event_mgr.step(daemon, host.clients, {}, now=105.0 + events_mod.EVENT_CHEST_TIMEOUT_SEC + 1.0)
            self.assertIsNone(daemon.event_mgr.active_event)

    def test_safe_zone_rejection_and_timeout_zero_orphan_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _, safe_daemon, _ = self._make_daemon(Path(td) / 'safe', zone_id='tar_m02aa')
            ok_safe, msg_safe = safe_daemon.event_mgr.start_event(safe_daemon, reason='rcon', now=10.0)
            self.assertFalse(ok_safe)
            self.assertIn('Safe Zone', msg_safe)

            host, frontier_daemon, _ = self._make_daemon(Path(td) / 'front', zone_id='tar_m03aa')
            self.assertTrue(frontier_daemon.event_mgr.start_event(frontier_daemon, reason='rcon', now=10.0)[0])
            by_id = {o['id']: o for o in host.nearby}
            frontier_daemon.event_mgr.step(
                frontier_daemon,
                host.clients,
                by_id,
                now=10.0 + events_mod.EVENT_COMBAT_TIMEOUT_SEC + 1.0,
            )
            self.assertIsNone(frontier_daemon.event_mgr.active_event)
            self.assertEqual([o for o in host.nearby if o.get('type') == 'creature'], [])

    def test_rcon_event_commands_and_config_knob(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tpath = Path(td)
            host, daemon, _ = self._make_daemon(tpath, zone_id='tar_m03aa')
            coord = cluster_mod.SandboxClusterCoordinator(
                ROOT, tpath, srv_mod.SandboxServerConfig(zone_id='tar_m03aa', event_interval_sec=2700), isolated_runtime=False
            )
            try:
                coord.shards['tar_m03aa'] = dict(daemon=daemon, host=host, proc=None, port=27020, zone='tar_m03aa', is_gateway=True)
                res_set = coord.execute_rcon('set event_interval_sec 1800')
                self.assertTrue(res_set['ok'])
                self.assertEqual(daemon.config.event_interval_sec, 1800)

                res_start = coord.execute_rcon('event start tar_m03aa')
                self.assertTrue(res_start['ok'])
                self.assertIsNotNone(daemon.event_mgr.active_event)

                res_status = coord.execute_rcon('event status tar_m03aa')
                self.assertIn('WAVE1', res_status['output_text'])

                res_stop = coord.execute_rcon('event stop tar_m03aa')
                self.assertTrue(res_stop['ok'])
                self.assertIsNone(daemon.event_mgr.active_event)
            finally:
                coord.shards.clear()
                coord.shutdown()

    def test_case_insensitive_claims_and_nonfinite_config_and_coords(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            host, daemon, _ = self._make_daemon(Path(td), zone_id='tar_m03aa', enemy_hp_mult=2.0)
            daemon.config.enemy_hp_multiplier = float('inf')
            daemon.config.boss_hp_multiplier = float('nan')
            daemon.config.event_interval_sec = float('nan')
            daemon.districts['hub_plaza'] = [float('nan'), 0.0, 0.0]

            ok, msg = daemon.event_mgr.start_event(daemon, reason='rcon', now=50.0, pack_idx=0)
            self.assertTrue(ok, msg)
            ev = daemon.event_mgr.active_event
            self.assertIsNotNone(ev)
            self.assertTrue(all(math.isfinite(float(v)) for v in ev['anchor']))

            # Corrupted NaN timestamp in step() is ignored safely without poisoning scheduler state
            daemon.event_mgr.step(daemon, host.clients, {}, now=float('nan'))
            self.assertEqual(daemon.event_mgr._last_event_at, 50.0)

            # Defender recorded once (preserving exact casing), case-variant cannot duplicate-claim
            by_id = {o['id']: o for o in host.nearby}
            daemon.event_mgr.step(daemon, host.clients, by_id, now=51.0)
            self.assertIn('Defender', ev['participants'])

            host.clients.append({'id': 9, 'name': 'defender', 'guest': {'id': 509, 'name': 'defender', 'position': [60.0, 20.0, 0.0]}})
            daemon.event_mgr.step(daemon, host.clients, by_id, now=51.5)
            self.assertEqual(len([p for p in ev['participants'] if p.lower() == 'defender']), 1)

            for mid in ev['mob_ids']:
                by_id[mid]['dead'] = True
            daemon.event_mgr.step(daemon, host.clients, by_id, now=52.0)
            by_id = {o['id']: o for o in host.nearby}
            for mid in ev['mob_ids']:
                by_id[mid]['dead'] = True
            daemon.event_mgr.step(daemon, host.clients, by_id, now=53.0)
            by_id = {o['id']: o for o in host.nearby}
            by_id[ev['mob_ids'][0]]['dead'] = True
            daemon.event_mgr.step(daemon, host.clients, by_id, now=54.0)
            self.assertEqual(ev['stage'], 'chest')

            eid = ev['event_id']
            ok1, m1 = daemon.event_mgr.handle_chest_interact(daemon, host.clients[0], 'defender', eid, 55.0)
            self.assertTrue(ok1, m1)
            ok2, m2 = daemon.event_mgr.handle_chest_interact(daemon, host.clients[0], 'Defender', eid, 56.0)
            self.assertFalse(ok2)
            self.assertIn('already claimed', m2.lower())

            status_txt = daemon.event_mgr.status_summary(daemon, now=float('nan'))
            self.assertIn('[EVENT]', status_txt)


if __name__ == '__main__':
    unittest.main()
