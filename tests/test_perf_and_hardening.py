"""Unit & concurrency tests for PERF-1 (async shard boot + IPC dedup) and MMO-BUG-11 (dmg_mult)."""
from __future__ import annotations

import base64
from pathlib import Path
import json
import socket
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kotor_player2 import engine as eng_mod  # noqa: E402
from kotor_player2 import mmo_director as dir_mod  # noqa: E402
from kotor_player2 import sandbox as sbx_mod  # noqa: E402
from kotor_player2 import sandbox_cluster as sbx_clu  # noqa: E402
from kotor_player2 import sandbox_server as sbx_srv  # noqa: E402


class _CountingFakeHost:
    """Fake engine console host counting exact TCP IPC calls and supporting poll_events / step_bundle."""

    def __init__(
        self,
        zone_id: str,
        *,
        support_poll_events: bool = True,
        support_step_bundle: bool = False,
        support_hud_batch: bool = False,
    ):
        self.zone_id = zone_id
        self.support_poll_events = support_poll_events
        self.support_step_bundle = support_step_bundle
        self.support_hud_batch = support_hud_batch
        self.clients = []
        self.placeables = []
        self.ops = []
        self.all_cmds = []
        self.next_id = 500
        self.tick = 10
        self.guest_actions = {}
        self.hud_batches = []
        self.step_delay_sec = 0.0

    def _client(self, target):
        # Legacy coopfree.cpp resolves connection names before numeric IDs.
        for row in self.clients:
            if row['name'].lower() == target.lower():
                return row
        return next((row for row in self.clients if str(row['id']) == target), None)

    def _receipt(self, op, args):
        if len(args) < 2:
            return None
        if op == 'party' and args[0].lower() == 'clear':
            client = self._client(args[1])
            if client and (client.get('guest') or {}).get('id'):
                return dict(ok=True, player=client['name'], party_id=0)
            return None
        raw = args[1]
        digits = raw[1:] if raw[:1] in ('+', '-') else raw
        if not digits.isascii() or not digits.isdecimal():
            return None
        digits = digits.lstrip('0') or '0'
        if len(digits) > 10:
            return None
        number = int(digits) * (-1 if raw.startswith('-') else 1)
        if not -(2**31) <= number < 2**31:
            return None
        if op == 'set_alignment':
            client = self._client(args[0])
            if client:
                return dict(ok=True, player=client['name'], good_evil=max(0, min(100, number)))
        if op == 'party' and args[0].lower() == 'set' and len(args) >= 3 and number >= 0:
            members = []
            for target in args[2:]:
                client = self._client(target)
                if client and (client.get('guest') or {}).get('id'):
                    members.append(client['name'])
            return dict(ok=True, party_id=number, members=members)
        return None

    def cmd(self, raw: str):
        self.all_cmds.append(raw)
        if raw.startswith('coopsandbox '):
            parts = raw.split()
            op = parts[1].lower() if len(parts) > 1 else ''
            args = parts[2:]
            self.ops.append((op, args))
            if op in ('set_alignment', 'party'):
                receipt = self._receipt(op, args)
                return dict(ok=True, output=[json.dumps(receipt)] if receipt is not None else [])
            if op == 'step_bundle':
                if self.step_delay_sec > 0.0:
                    time.sleep(self.step_delay_sec)
                if not self.support_step_bundle:
                    raise RuntimeError('unknown op: step_bundle')
                self.tick += 1
                include_actions = not args or len(args) < 2 or int(args[1]) != 0
                payload = {
                    'ok': True,
                    'dump': {
                        'tick': self.tick,
                        'module': self.zone_id,
                        'leader': 100,
                        'player': 100,
                        'paused': False,
                        'nearby': [],
                    },
                    'net': {'clients': list(self.clients), 'legends': []},
                    'chat': [],
                    'chat_events': [],
                    'events': [],
                    'messages': [],
                    'guest_actions': dict(self.guest_actions) if include_actions else {},
                }
                return {'ok': True, 'output': [json.dumps(payload)]}
            if op == 'mmo_hud_batch':
                if not self.support_hud_batch:
                    raise RuntimeError('unknown op: mmo_hud_batch')
                items = json.loads(base64.b64decode(args[0]).decode('utf-8'))
                self.hud_batches.append(items)
                return {
                    'ok': True,
                    'output': [json.dumps({'ok': True, 'sent': len(items), 'skipped': 0, 'updates': len(self.hud_batches)})],
                }
            if op == 'mmo_hud_to':
                return {'ok': True, 'output': ['{"ok":true}']}
            if op == 'poll_events':
                if not self.support_poll_events:
                    raise RuntimeError('unknown op: poll_events')
                return {'ok': True, 'output': ['{"ok":true,"chat":[],"events":[],"messages":[]}']}
            if op in ('spawn', 'spawn_placeable', 'init_host'):
                self.next_id += 1
                return {'ok': True, 'output': [f'{{"ok":true,"id":{self.next_id},"maxhp":120}}']}
            if op in ('safe_point',):
                return {'ok': True, 'output': [f'{{"ok":true,"x":{args[0]},"y":{args[1]},"z":{args[2]}}}']}
            if op == 'vault_export':
                rows = [dict(name=c['name'], token=str(c['id']), b64='AAAA') for c in self.clients
                        if not args or c['name'] == args[0]]
                return dict(ok=True, output=[json.dumps(dict(ok=True, players=rows))])
            if op == 'vault_import':
                return dict(ok=True, output=[json.dumps(dict(ok=True, name=args[0], token=args[1]))])
            if op == 'redirect':
                return {'ok': True, 'output': ['{"ok":true}']}
            if op == 'chat_poll':
                return {'ok': True, 'output': ['{"ok":true,"messages":[]}']}
            if op == 'interact_poll':
                return {'ok': True, 'output': ['{"ok":true,"events":[]}']}
        return {'ok': True, 'output': []}

    def state(self, cmd_str: str):
        self.all_cmds.append(cmd_str)
        if cmd_str.startswith('dumpstate'):
            self.tick += 1
            return {
                'tick': self.tick,
                'module': self.zone_id,
                'leader': 100,
                'player': 100,
                'paused': False,
                'nearby': [],
            }
        if cmd_str.startswith('cooplegend '):
            self.next_id += 1
            return {'ok': True, 'id': self.next_id, 'tag': f'bot_{self.next_id}', 'position': [10.0, 10.0, 0.0]}
        if cmd_str == 'netstatus':
            return {'clients': list(self.clients), 'legends': []}
        return {}


class PerfAndHardeningTests(unittest.TestCase):
    def _make_fake_root(self, root: Path) -> Path:
        root.mkdir(parents=True, exist_ok=True)
        (root / 'test-install' / 'modules').mkdir(parents=True, exist_ok=True)
        (root / 'games' / 'k2' / 'modules').mkdir(parents=True, exist_ok=True)
        (root / 'test-install' / 'chitin.key').write_bytes(b'KEY ')
        (root / 'games' / 'k2' / 'chitin.key').write_bytes(b'KEY ')
        return root

    def test_async_cold_boot_coalescing_and_nonblocking_step_all(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_fake_root(Path(tmp) / 'mod')
            boot_counts = {}
            release_tar03 = threading.Event()
            hosts = {}

            def slow_spawner(shard_cfg, shard_dir):
                zid = shard_cfg.zone_id
                boot_counts[zid] = boot_counts.get(zid, 0) + 1
                if zid == 'tar_m03aa':
                    release_tar03.wait(timeout=4.0)
                h = _CountingFakeHost(zid)
                hosts[zid] = h
                return dict(proc=None, host=h, log_handle=None, runtime_dir=shard_dir, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', port=27310, bot_count=0).clean()
            cluster = sbx_clu.SandboxClusterCoordinator(
                root, root / 'cluster', cfg, shard_spawner=slow_spawner, async_shard_boot=True, keep_store_open=True,
            )
            try:
                cluster.boot_gateway()
                gw_daemon = cluster.shards['tar_m02aa']['daemon']
                hero = {'id': 1, 'name': 'Hero', 'guest': {'id': 201, 'name': 'Hero', 'level': 5}}
                lyra = {'id': 2, 'name': 'Lyra', 'guest': {'id': 202, 'name': 'Lyra', 'level': 5}}
                hosts['tar_m02aa'].clients = [hero, lyra]

                t0 = time.monotonic()
                ok1 = cluster.request_player_transfer(gw_daemon, hero, 'tar_m03aa')
                ok2 = cluster.request_player_transfer(gw_daemon, lyra, 'tar_m03aa')
                submit_dt = time.monotonic() - t0
                self.assertTrue(ok1 and ok2)
                self.assertLess(submit_dt, 0.20)

                # While tar_m03aa is booting slowly in background, gateway step_all stays < 0.25s
                for _ in range(3):
                    t_tick = time.monotonic()
                    cluster.step_all()
                    self.assertLess(time.monotonic() - t_tick, 0.25)
                self.assertIn('tar_m03aa', cluster._booting_shards)

                # Unblock cold boot -> coalesced SINGLE spawn redirects BOTH waiting players
                release_tar03.set()
                deadline = time.monotonic() + 3.0
                while time.monotonic() < deadline and (
                    'tar_m03aa' not in cluster.shards
                    or sum(1 for op, _ in hosts['tar_m02aa'].ops if op == 'redirect') < 2
                ):
                    cluster.step_all()
                    time.sleep(0.02)

                self.assertEqual(boot_counts.get('tar_m03aa'), 1)
                redirects = [args for op, args in hosts['tar_m02aa'].ops if op == 'redirect']
                self.assertEqual(len(redirects), 2)
                self.assertTrue(any('Hyperspace' in ev or 'Charting' in ev for ev in gw_daemon.events))
            finally:
                release_tar03.set()
                cluster.shutdown()

    def test_failed_async_cold_boot_cleans_up_and_notifies_waiters(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_fake_root(Path(tmp) / 'mod')
            hosts = {}

            def fail_spawner(shard_cfg, shard_dir):
                zid = shard_cfg.zone_id
                if zid == 'korr_m33aa':
                    raise RuntimeError('simulated engine crash on korr_m33aa')
                h = _CountingFakeHost(zid)
                hosts[zid] = h
                return dict(proc=None, host=h, log_handle=None, runtime_dir=shard_dir, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', port=27320, bot_count=0).clean()
            cluster = sbx_clu.SandboxClusterCoordinator(
                root, root / 'cluster', cfg, shard_spawner=fail_spawner, async_shard_boot=True
            )
            try:
                cluster.boot_gateway()
                gw_daemon = cluster.shards['tar_m02aa']['daemon']
                hero = {'id': 1, 'name': 'Hero', 'guest': {'id': 201, 'name': 'Hero', 'level': 5}}
                hosts['tar_m02aa'].clients = [hero]

                self.assertTrue(cluster.request_player_transfer(gw_daemon, hero, 'korr_m33aa'))
                deadline = time.monotonic() + 3.0
                while time.monotonic() < deadline and not cluster.recent_errors:
                    cluster.step_all()
                    time.sleep(0.02)

                self.assertNotIn('korr_m33aa', cluster.shards)
                self.assertEqual(cluster._booting_shards, {})
                self.assertTrue(any(err['source'] == 'async_boot' for err in cluster.recent_errors))
                self.assertTrue(any('aborted cleanly' in ev for ev in gw_daemon.events))
            finally:
                cluster.shutdown()

    def test_occupied_shard_ipc_calls_drop_at_least_50_percent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_fake_root(Path(tmp) / 'mod')
            hosts_dedup = {}
            hosts_legacy = {}

            def _make_spawner(store_dict, support_poll):
                def _spawner(shard_cfg, shard_dir):
                    h = _CountingFakeHost(shard_cfg.zone_id, support_poll_events=support_poll)
                    cid, name = (1, 'Hero') if shard_cfg.zone_id == 'tar_m02aa' else (2, 'Rin')
                    h.clients = [dict(id=cid, name=name, guest=dict(id=201, name=name, level=5))]
                    store_dict[shard_cfg.zone_id] = h
                    return dict(proc=None, host=h, log_handle=None, runtime_dir=shard_dir, control_port=0)
                return _spawner

            cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', port=27330, bot_count=0).clean()
            c_dedup = sbx_clu.SandboxClusterCoordinator(
                root, root / 'clu_dedup', cfg, shard_spawner=_make_spawner(hosts_dedup, True)
            )
            c_leg = sbx_clu.SandboxClusterCoordinator(
                root, root / 'clu_leg', cfg, shard_spawner=_make_spawner(hosts_legacy, False)
            )
            try:
                for clu in (c_dedup, c_leg):
                    clu.boot_gateway()
                    clu.ensure_shard('danm13')
                    # Clear boot/periodic timers before measuring steady-state tick IPC
                    for sh in clu.shards.values():
                        sh['daemon'].step()
                        sh['daemon'].step()
                    now_m = time.monotonic()
                    for sh in clu.shards.values():
                        d = sh['daemon']
                        d._last_vendor_tick = now_m
                        d._last_conquest_upkeep_at = now_m
                        d._last_vault_sync = now_m
                        d.last_status_write = now_m
                        d._world_clock_synced_at = now_m
                        d._last_hud_sent = {k: (v[0], now_m) for k, v in d._last_hud_sent.items()}
                        sh['host'].all_cmds.clear()
                    clu.step_all()

                # Legacy host needed extra coopchat+interact_poll+chat_poll (plus failed probe on tick 1 -> already cached False),
                # Dedup host uses only 3 IPC calls per occupied shard per cluster tick: dumpstate 1000, netstatus, coopsandbox poll_events.
                tar_dedup_cmds = list(hosts_dedup['tar_m02aa'].all_cmds)
                tar_leg_cmds = list(hosts_legacy['tar_m02aa'].all_cmds)
                self.assertEqual(len(tar_dedup_cmds), 3, f'Unexpected cmds: {tar_dedup_cmds}')
                self.assertEqual(len(tar_leg_cmds), 5, f'Unexpected legacy cmds: {tar_leg_cmds}')
                # Prior un-deduped cluster path also re-queried netstatus+dumpstate inside step_all() (= 7 calls/shard).
                self.assertLessEqual(len(tar_dedup_cmds), 3)
            finally:
                c_dedup.shutdown()
                c_leg.shutdown()

    def test_mmo_bug_11_tune_npc_damage_multiplier_args(self):
        host = _CountingFakeHost('tar_m03aa')
        d = type('FakeD', (), {})()
        d.host = host
        d.config = sbx_srv.SandboxServerConfig(
            zone_id='tar_m03aa',
            enemy_damage_multiplier=1.5,
            boss_damage_multiplier=2.25,
        ).clean()
        d.zone = sbx_mod.ZONE_BY_ID['tar_m03aa']
        d._sandbox_op = lambda op, *args: (host.ops.append((op, list(args))), {'ok': True, 'maxhp': 300})[1]
        d._is_force_blueprint = dir_mod.WorldDirectorMixin._is_force_blueprint
        d._is_ranged_blueprint = dir_mod.WorldDirectorMixin._is_ranged_blueprint
        d._effective_zone_target_level = lambda target_level=None: None
        d._FORCE_BOSS_SPELLS = ''
        d._FORCE_ADEPT_SPELLS = ''
        d._RANGED_FEATS = '-'
        d._MELEE_FEATS = '-'

        dir_mod.WorldDirectorMixin._tune_npc_combat_ai(d, 701, 'g_thug01', tier='mob')
        op1, args1 = host.ops[-1]
        self.assertEqual(op1, 'tune_npc')
        self.assertEqual(args1[6], '-')
        self.assertEqual(args1[7], '1.500')

        dir_mod.WorldDirectorMixin._tune_npc_combat_ai(d, 702, 'g_darkjedi005', tier='raid_boss')
        op2, args2 = host.ops[-1]
        self.assertEqual(args2[7], '2.250')

    def test_safe_zone_skips_dumpobject_ipc_but_combat_zone_polls_force_combos(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_fake_root(Path(tmp) / 'mod')
            hosts = {}

            def _spawner(shard_cfg, shard_dir):
                h = _CountingFakeHost(shard_cfg.zone_id, support_poll_events=True)
                h.clients = [
                    {'id': 1, 'name': 'Hero', 'guest': {'id': 201, 'name': 'Hero', 'level': 5, 'hp': 80}},
                    {'id': 2, 'name': 'Lyra', 'guest': {'id': 202, 'name': 'Lyra', 'level': 5, 'hp': 85}},
                ]
                if shard_cfg.zone_id == 'tar_m02aa':
                    # Distinct profiles and mock owners. Actor IDs are local to a zone.
                    for client, name in zip(h.clients, ('Rin', 'Sol')):
                        client['id'] += 2
                        client['name'] = client['guest']['name'] = name
                hosts[shard_cfg.zone_id] = h
                return dict(proc=None, host=h, log_handle=None, runtime_dir=shard_dir, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', port=27340, bot_count=0).clean()
            cluster = sbx_clu.SandboxClusterCoordinator(
                root, root / 'clu_safe', cfg, shard_spawner=_spawner
            )
            try:
                cluster.boot_gateway()
                cluster.ensure_shard('danm14aa')
                for sh in cluster.shards.values():
                    d = sh['daemon']
                    d.step()
                    d.step()
                now_m = time.monotonic()
                for sh in cluster.shards.values():
                    d = sh['daemon']
                    d._last_vendor_tick = now_m
                    d._last_conquest_upkeep_at = now_m
                    d._last_vault_sync = now_m
                    d.last_status_write = now_m
                    d._world_clock_synced_at = now_m
                    d._last_hud_sent = {k: (v[0], now_m) for k, v in d._last_hud_sent.items()}
                    sh['host'].all_cmds.clear()

                cluster.step_all()

                safe_cmds = list(hosts['tar_m02aa'].all_cmds)
                self.assertLessEqual(len(safe_cmds), 3, f'Safe hub leaked IPC: {safe_cmds}')
                self.assertFalse(any(c.startswith('dumpobject ') for c in safe_cmds), safe_cmds)

                combat_cmds = list(hosts['danm14aa'].all_cmds)
                self.assertTrue(any(c == 'dumpobject 201' for c in combat_cmds), combat_cmds)
                self.assertTrue(any(c == 'dumpobject 202' for c in combat_cmds), combat_cmds)
            finally:
                cluster.shutdown()

    def test_channel_buffered_readline_and_tcp_nodelay(self):
        srv = socket.create_server(('127.0.0.1', 0))
        port = srv.getsockname()[1]
        large_blob = 'A' * 65536
        payload1 = json.dumps({'ok': True, 'output': [json.dumps({'tick': 1, 'blob': large_blob})]}).encode('utf-8') + b'\n'
        payload2 = json.dumps({'ok': True, 'output': [json.dumps({'tick': 2, 'seq': 2})]}).encode('utf-8') + b'\n'
        received = []

        def _serve():
            conn, _ = srv.accept()
            try:
                f = conn.makefile('r', encoding='utf-8')
                for expected_payload in (payload1, payload2):
                    line = f.readline()
                    if not line:
                        break
                    received.append(line.strip())
                    conn.sendall(expected_payload)
                f.close()
            finally:
                conn.close()

        t = threading.Thread(target=_serve, daemon=True)
        t.start()
        ch = eng_mod.Channel(port, timeout=5)
        try:
            self.assertEqual(ch.socket.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY), 1)
            t0 = time.perf_counter()
            res1 = ch.state('dumpstate 1000')
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            res2 = ch.state('netstatus')
            self.assertEqual(res1['tick'], 1)
            self.assertEqual(len(res1['blob']), 65536)
            self.assertLess(elapsed_ms, 50.0)
            self.assertEqual(res2, {'tick': 2, 'seq': 2})
            self.assertEqual(received, ['dumpstate 1000', 'netstatus'])
        finally:
            ch.close()
            srv.close()
            t.join(timeout=2.0)

    def test_arch1_runtime_pruning_lru_cards_invites_and_cluster_cleanup(self):
        import collections
        from kotor_player2 import (
            ailive_cards as cards_mod,
            mmo_crafting as craft_mod,
            mmo_social as social_mod,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_fake_root(Path(tmp) / 'mod')
            hosts = {}

            def _spawner(scfg, sdir):
                h = _CountingFakeHost(scfg.zone_id)
                hosts[scfg.zone_id] = h
                return dict(proc=None, host=h, log_handle=None, runtime_dir=sdir, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(
                zone_id='tar_m02aa', port=27355, bot_count=0, idle_shard_ttl_sec=60,
            ).clean()
            cluster = sbx_clu.SandboxClusterCoordinator(
                root, root / 'cluster', cfg, shard_spawner=_spawner, async_shard_boot=False, keep_store_open=True,
            )
            try:
                cluster.boot_gateway()
                d = cluster.shards['tar_m02aa']['daemon']
                now_m = 5000.0
                wall_now = 1_700_700_000.0

                # 1. Server cooldown, HUD, negotiation, crafting session & router cooldown churn
                for idx in range(120):
                    p = f'OldPlayer{idx}'
                    d._unstuck_cd[p] = now_m - 10.0 - idx
                    d._rest_cd[p] = now_m - 5.0
                    d._rally_cd[p] = now_m - 1.0
                    d._medbay_grace_until[p] = now_m - 2.0
                    d._beacon_contestant_until[p] = now_m - 2.0
                    d._npc_bark_cd[9000 + idx] = now_m - 2.0
                    d._recently_evicted[p] = now_m - 2.0
                    d._sealed_transit_cd[f'{p}:tar_m03aa'] = now_m - 120.0
                    d._tech_cd[p] = now_m - 900.0
                    d._last_hud_sent[9000 + idx] = ('old', now_m - 120.0)
                    d._negotiations[f'{p}::npc'] = {'status': 'open', 'updated_at': wall_now - 1200.0}
                    d._negotiations[f'{p}::closed'] = {'status': 'agreed', 'updated_at': wall_now - 10.0}
                    d.ai_router._player_cooldowns[p.lower()] = now_m - 5.0

                # Active entries that MUST survive pruning
                d._unstuck_cd['ActiveHero'] = now_m + 12.0
                d._sealed_transit_cd['ActiveHero:tar_m03aa'] = now_m - 3.0
                d._last_hud_sent[1] = ('live', now_m - 100.0)
                d._last_hud_sent[99999] = ('recent_disc', now_m - 15.0)
                d._negotiations['ActiveHero::npc'] = {'status': 'open', 'updated_at': wall_now - 20.0}
                d.ai_router._player_cooldowns['activehero'] = now_m + 3.0

                # Stale vs fresh crafting sessions + work-order reclaim on stale session
                d.craft_mgr.sessions['stalecrafter'] = {
                    'player': 'StaleCrafter',
                    'started_at': wall_now - 3600.0,
                    'updated_at': wall_now - 2400.0,
                    'finished': False,
                }
                with d.craft_mgr.lock:
                    d.craft_mgr._load_unlocked()
                    d.craft_mgr.data['work_orders'].append({
                        'order_id': 'WO_STALE_CLAIM',
                        'customer': 'Patron',
                        'crafter': 'OldClaimer',
                        'frame_key': 'lightsaber',
                        'status': 'claimed',
                        'expires_at': wall_now + 600.0,
                        'created_at': wall_now - 100.0,
                    })
                    d.craft_mgr._save_unlocked()
                d.craft_mgr.sessions['oldclaimer'] = {
                    'player': 'OldClaimer',
                    'work_order_id': 'WO_STALE_CLAIM',
                    'started_at': wall_now - 2400.0,
                    'updated_at': wall_now - 2400.0,
                    'finished': False,
                }
                d.craft_mgr.sessions['activecrafter'] = {
                    'player': 'ActiveCrafter',
                    'started_at': wall_now - 60.0,
                    'updated_at': wall_now - 30.0,
                    'finished': False,
                }

                prune_res = d._prune_runtime_state(
                    now_m,
                    clients=[{'id': 1, 'name': 'ActiveHero', 'guest': {'id': 201, 'name': 'ActiveHero'}}],
                    wall_now=wall_now,
                )
                self.assertGreaterEqual(prune_res['cooldowns'], 1000)
                self.assertEqual(list(d._unstuck_cd.keys()), ['ActiveHero'])
                self.assertEqual(list(d._sealed_transit_cd.keys()), ['ActiveHero:tar_m03aa'])
                self.assertEqual(d._rest_cd, {})
                self.assertEqual(d._rally_cd, {})
                self.assertEqual(d._medbay_grace_until, {})
                self.assertEqual(d._beacon_contestant_until, {})
                self.assertEqual(d._npc_bark_cd, {})
                self.assertEqual(d._recently_evicted, {})
                self.assertEqual(d._tech_cd, {})
                self.assertEqual(set(d._last_hud_sent.keys()), {1, 99999})
                self.assertEqual(list(d._negotiations.keys()), ['ActiveHero::npc'])
                self.assertEqual(list(d.craft_mgr.sessions.keys()), ['activecrafter'])
                reopened = next(o for o in d.craft_mgr.list_work_orders(include_claimed=True, now_ts=wall_now) if o['order_id'] == 'WO_STALE_CLAIM')
                self.assertEqual(reopened['status'], 'open')
                with d.ai_router._async_lock:
                    self.assertEqual(list(d.ai_router._player_cooldowns.keys()), ['activehero'])

                # 2. Cluster shard-hibernation cleanup + _expected_shard_for_player TTL + OrderedDict _chat_seen_seqs
                s2 = cluster.ensure_shard('korr_m33aa')
                s2['booted_at'] = 10.0
                s2['last_occupied_at'] = 10.0
                s2['last_clients'] = []
                hosts['korr_m33aa'].clients = []
                cluster._shard_tick_state['korr_m33aa'] = (5, 10.0)
                cluster._shard_cached_npcs['korr_m33aa'] = [{'id': 99}]
                cluster._expected_shard_for_player['ghost'] = 'korr_m33aa'
                cluster._expected_shard_expiry['ghost'] = time.monotonic() - 10.0
                cluster._expected_shard_for_player['active_t'] = 'tar_m02aa'
                cluster._expected_shard_expiry['active_t'] = time.monotonic() + 120.0

                cluster.step_all(now=120.0)
                self.assertNotIn('korr_m33aa', cluster.shards)
                self.assertNotIn('korr_m33aa', cluster._shard_tick_state)
                self.assertNotIn('korr_m33aa', cluster._shard_cached_npcs)
                self.assertNotIn('ghost', cluster._expected_shard_for_player)
                self.assertEqual(cluster._expected_shard_for_player.get('active_t'), 'tar_m02aa')

                # OrderedDict partial eviction keeps recent 3,585 chat seqs deduplicated
                s3 = cluster.ensure_shard('danm14aa')
                self.assertIsInstance(cluster._chat_seen_seqs, collections.OrderedDict)
                for seq in range(1, 4092):
                    cluster._chat_seen_seqs[('danm14aa', seq)] = None
                hosts['danm14aa'].clients = [{'id': 2, 'name': 'Lyra'}]
                d_dan = s3['daemon']
                d_dan._supports_poll_events = True
                d_dan._last_relay_messages = [
                    {'seq': 4092 + i, 'channel': 'global', 'name': 'Lyra', 'text': f'hi {i}', 'colour': 0, 'phase': 0}
                    for i in range(10)
                ]
                cluster._relay_cross_shard_chat()
                self.assertLessEqual(len(cluster._chat_seen_seqs), 4096)
                self.assertNotIn(('danm14aa', 1), cluster._chat_seen_seqs)
                self.assertIn(('danm14aa', 4100), cluster._chat_seen_seqs)
                before_replay_cmds = list(hosts['tar_m02aa'].all_cmds)
                d_dan._last_relay_messages = [
                    {'seq': 4100, 'channel': 'global', 'name': 'Lyra', 'text': 'hi 8', 'colour': 0, 'phase': 0}
                ]
                cluster._relay_cross_shard_chat()
                self.assertEqual(hosts['tar_m02aa'].all_cmds, before_replay_cmds)

                # 3. NpcCardStore bounded LRU cache preserves disk persistence
                cstore = cards_mod.NpcCardStore(root / 'card_test', max_cache_entries=4)
                for idx in range(6):
                    cstore.load_or_mint(f'npc_{idx}', name=f'NPC {idx}', now=1000.0 + idx)
                self.assertEqual(len(cstore._cache), 4)
                self.assertEqual(len(cstore.existing_keys()), 6)
                # Accessing npc_2 moves it to MRU so minting npc_6 evicts npc_3, not npc_2
                self.assertIsNotNone(cstore.get_if_exists('npc_2'))
                cstore.load_or_mint('npc_6', name='NPC 6', now=1010.0)
                self.assertIn('npc_2', cstore._cache)
                self.assertNotIn('npc_3', cstore._cache)

                # 4. GuildManager.invites drops invalid guild tags and caps at MAX_GUILD_INVITES
                gm = d.guild_mgr
                self.assertTrue(gm.create('Leader', 'ORDO', 'Clan Ordo')[0])
                with gm.lock:
                    gm._load_unlocked()
                    for idx in range(social_mod.MAX_GUILD_INVITES + 25):
                        gm.invites[f'inv_{idx}'] = 'ORDO'
                    gm.invites['stale_deleted_tag'] = 'GONE'
                    gm._save_unlocked()
                with gm.lock:
                    gm._load_unlocked()
                    self.assertNotIn('stale_deleted_tag', gm.invites)
                    self.assertLessEqual(len(gm.invites), social_mod.MAX_GUILD_INVITES)
                    self.assertIn(f'inv_{social_mod.MAX_GUILD_INVITES + 24}', gm.invites)
                    self.assertNotIn('inv_0', gm.invites)
            finally:
                cluster.shutdown()

    def test_perf2_step_bundle_collapses_combat_shard_ipc_and_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_fake_root(Path(tmp) / 'mod')
            host = _CountingFakeHost('danm14aa', support_step_bundle=True, support_hud_batch=True)
            host.clients = [
                {'id': 1, 'name': 'Hero', 'guest': {'id': 201, 'name': 'Hero', 'level': 5, 'hp': 80}},
                {'id': 2, 'name': 'Lyra', 'guest': {'id': 202, 'name': 'Lyra', 'level': 5, 'hp': 85}},
            ]
            cfg = sbx_srv.SandboxServerConfig(zone_id='danm14aa', port=27360, bot_count=0).clean()
            d = sbx_srv.SandboxServerDaemon(root, host, Path(tmp) / 'state', cfg)
            try:
                d.initialize_world()
                d.step()
                now_m = time.monotonic()
                d._last_vendor_tick = now_m
                d._last_conquest_upkeep_at = now_m
                d._last_vault_sync = now_m
                d.last_status_write = now_m
                d._world_clock_synced_at = now_m
                d._last_hud_sent = {k: (v[0], now_m) for k, v in d._last_hud_sent.items()}
                host.all_cmds.clear()
                # Spell 23 = Stasis (Force Primer), target 9001 = mob id
                host.guest_actions = {
                    '201': [{'type': 'cast_spell_at_object', 'spell': 23, 'target': 9001}],
                }

                d.step()
                # Primer detection updates objective/primers -> batched in 1 mmo_hud_batch; zero dumpstate/netstatus/poll_events/dumpobject/mmo_hud_to
                self.assertEqual(len(host.all_cmds), 2, f'Unexpected IPC calls on primer change: {host.all_cmds}')
                self.assertTrue(host.all_cmds[0].startswith('coopsandbox step_bundle 1000 1'))
                self.assertTrue(host.all_cmds[1].startswith('coopsandbox mmo_hud_batch '))
                self.assertFalse(any(c.startswith('dumpobject ') for c in host.all_cmds), host.all_cmds)
                self.assertTrue(d._supports_step_bundle)
                self.assertIn(9001, d._force_primers)

                # Steady combat tick with unchanged HUD executes literally 1 IPC call total
                host.all_cmds.clear()
                d.step()
                self.assertEqual(host.all_cmds, ['coopsandbox step_bundle 1000 1'])

                # Legacy host without step_bundle falls back seamlessly without failing step()
                legacy = _CountingFakeHost('danm14aa', support_step_bundle=False)
                legacy.clients = list(host.clients)
                dl = sbx_srv.SandboxServerDaemon(root, legacy, Path(tmp) / 'state_legacy', cfg)
                dl.initialize_world()
                legacy.all_cmds.clear()
                net_l, dump_l = dl.step()
                self.assertFalse(dl._supports_step_bundle)
                self.assertIsInstance(net_l, dict)
                self.assertIsInstance(dump_l, dict)
                self.assertTrue(any(c == 'dumpstate 1000' for c in legacy.all_cmds), legacy.all_cmds)
            finally:
                d.shutdown()

    def test_perf2_mmo_hud_batch_coalesces_clients_chunks_and_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_fake_root(Path(tmp) / 'mod')
            host = _CountingFakeHost('tar_m02aa', support_step_bundle=True, support_hud_batch=True)
            cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', port=27362, bot_count=0).clean()
            d = sbx_srv.SandboxServerDaemon(root, host, Path(tmp) / 'state_b', cfg)
            try:
                clients_4 = [
                    {'id': i, 'name': f'P{i}', 'guest': {'id': 200 + i, 'name': f'P{i}', 'level': 5, 'hp': 80}}
                    for i in range(1, 5)
                ]
                host.all_cmds.clear()
                d._publish_mmo_hud(clients_4, {}, time.monotonic())
                self.assertTrue(d._supports_hud_batch)
                self.assertEqual(len(host.hud_batches), 1)
                self.assertEqual(len(host.hud_batches[0]), 4)
                self.assertFalse(any('mmo_hud_to' in c for c in host.all_cmds))

                # 35 dirty clients split across 2 bounded chunks (32 + 3)
                host.hud_batches.clear()
                d._last_hud_sent.clear()
                clients_35 = [
                    {'id': i, 'name': f'Q{i}', 'guest': {'id': 300 + i, 'name': f'Q{i}', 'level': 5, 'hp': 80}}
                    for i in range(1, 36)
                ]
                d._publish_mmo_hud(clients_35, {}, time.monotonic())
                self.assertEqual([len(b) for b in host.hud_batches], [32, 3])

                # Unsupported batch falls back transparently to individual mmo_hud_to calls
                host_no = _CountingFakeHost('tar_m02aa', support_hud_batch=False)
                d_no = sbx_srv.SandboxServerDaemon(root, host_no, Path(tmp) / 'state_nb', cfg)
                host_no.all_cmds.clear()
                d_no._publish_mmo_hud(clients_4, {}, time.monotonic())
                self.assertFalse(d_no._supports_hud_batch)
                to_calls = [c for c in host_no.all_cmds if ' mmo_hud_to ' in c]
                self.assertEqual(len(to_calls), 4)
            finally:
                d.shutdown()

    def test_perf2_parallel_step_all_overlaps_shard_io(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_fake_root(Path(tmp) / 'mod')
            hosts = {}

            def delayed_spawner(scfg, sdir):
                h = _CountingFakeHost(scfg.zone_id, support_step_bundle=True, support_hud_batch=True)
                h.step_delay_sec = 0.15
                hosts[scfg.zone_id] = h
                return dict(proc=None, host=h, log_handle=None, runtime_dir=sdir, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', port=27366, bot_count=0).clean()
            cluster = sbx_clu.SandboxClusterCoordinator(
                root, root / 'clu_par', cfg, shard_spawner=delayed_spawner, async_shard_boot=False,
            )
            try:
                cluster.boot_gateway()
                cluster.ensure_shard('danm13')
                cluster.ensure_shard('manm26aa')
                before_ticks = {k: hosts[k].tick for k in hosts}
                t0 = time.monotonic()
                cluster.step_all()
                elapsed = time.monotonic() - t0
                # 3 * 0.15s = 0.45s serial; parallel step_all finishes well under 0.35s
                self.assertLess(elapsed, 0.35, f'Parallel step_all took too long: {elapsed:.3f}s')
                self.assertEqual(cluster.recent_errors, [])
                for k, prev_t in before_ticks.items():
                    self.assertGreater(hosts[k].tick, prev_t)
            finally:
                cluster.shutdown()

    def test_net4_shared_nat_draining_transfers_batch_drain_and_forged_nonce_dos_guard(self):
        front_port = eng_mod.available_port(socket.SOCK_DGRAM)
        backend_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        backend_sock.bind(('127.0.0.1', 0))
        backend_sock.setblocking(False)
        bport = int(backend_sock.getsockname()[1])

        mux = sbx_clu.ClusterUdpMux(
            '127.0.0.1', front_port, bport,
            max_sessions=12, max_sessions_per_ip=4, max_pps_per_ip=50, max_pps_per_session=400,
        )
        try:
            nat_ip = '192.168.77.10'
            # 1. Bind 4 active clients behind one NAT IP first, then reserve 4 concurrent transfers
            old_addrs = [(nat_ip, 50000 + idx) for idx in range(4)]
            for old_addr in old_addrs:
                ps, _ = mux._route_packet_for_client(old_addr, b'HELLO')
                self.assertIsNotNone(ps)
            nonces = [
                bytes.fromhex(mux.reserve_transfer(nat_ip, bport + 1 + idx, old_client_addr=old_addrs[idx]))
                for idx in range(4)
            ]

            # All 4 old sockets are now draining; all 4 new transfer sockets MUST succeed concurrently
            for idx, nb in enumerate(nonces):
                pkt = sbx_clu.MUX_ROUTE_MAGIC + nb + b'GO'
                ps_new, payload = mux._route_packet_for_client((nat_ip, 50100 + idx), pkt)
                self.assertIsNotNone(ps_new)
                self.assertEqual(payload, b'GO')
            self.assertEqual(mux.transfer_matches, 4)

            # 5th unbound non-draining session on same NAT still enforces active cap (4)
            ps_extra, _ = mux._route_packet_for_client((nat_ip, 50199), b'FLOOD')
            self.assertIsNone(ps_extra)

            # 2. Verified nonce bypasses saturated unauth IP flood bucket; forged nonce is rejected
            shared_nonce_hex = mux.reserve_transfer(nat_ip, bport + 1)
            shared_nb = bytes.fromhex(shared_nonce_hex)
            now = time.monotonic()
            for _ in range(50):
                self.assertTrue(mux._allow_packet((nat_ip, 59999), 64, now, data=b'X' * 64))
            self.assertFalse(mux._allow_packet((nat_ip, 59999), 64, now, data=b'X' * 64))

            good_pkt = sbx_clu.MUX_ROUTE_MAGIC + shared_nb + b'OK'
            self.assertTrue(mux._allow_packet((nat_ip, 50201), len(good_pkt), now, data=good_pkt))

            forged_pkt = sbx_clu.MUX_ROUTE_MAGIC + (b'\xaa' * 8) + b'EVIL'
            self.assertFalse(mux._allow_packet((nat_ip, 50202), len(forged_pkt), now, data=forged_pkt))
            res_forged, _ = mux._route_packet_for_client((nat_ip, 50202), forged_pkt)
            self.assertIsNone(res_forged)
            self.assertGreaterEqual(mux.transfer_mismatches, 1)

            # 3. 64-datagram loopback burst drains cleanly via batch _loop with zero drops
            client_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            client_sock.bind(('127.0.0.1', 0))
            client_sock.setblocking(False)
            try:
                for seq in range(64):
                    client_sock.sendto(f'BURST_{seq:03d}'.encode('ascii'), ('127.0.0.1', front_port))
                got = set()
                deadline = time.monotonic() + 3.0
                while time.monotonic() < deadline and len(got) < 64:
                    try:
                        dgram, _ = backend_sock.recvfrom(1024)
                        got.add(dgram)
                    except BlockingIOError:
                        time.sleep(0.01)
                self.assertEqual(len(got), 64)
                self.assertEqual(mux.packets_dropped, 0)
            finally:
                client_sock.close()
        finally:
            mux.stop()
            backend_sock.close()

    def test_perf4_coordinator_caches_npcs_and_daemon_throttles_unoccupied_container_scans(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_fake_root(Path(tmp) / 'mod')
            host = _CountingFakeHost('tar_m02aa', support_step_bundle=True, support_hud_batch=True)
            cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', port=27368, bot_count=0).clean()
            cluster = sbx_clu.SandboxClusterCoordinator(
                root, root / 'clu_perf4', cfg,
                shard_spawner=lambda scfg, sdir: dict(proc=None, host=host, log_handle=None, runtime_dir=sdir, control_port=0),
                async_shard_boot=False,
            )
            scan_calls = []

            def fake_strip(*args, **kwargs):
                scan_calls.append(len(args))
                return (0, 0)

            try:
                # Patch where the daemon's step looks the name up (sandbox_server.py became the mmo_server/ package).
                with patch('kotor_player2.mmo_server.daemon_core.strip_and_seed_containers', side_effect=fake_strip):
                    cluster.boot_gateway()
                    d = cluster.shards['tar_m02aa']['daemon']
                    d.initialize_world()
                    scan_calls.clear()

                    collect_calls = 0

                    def counting_collect(*args, **kwargs):
                        nonlocal collect_calls
                        collect_calls += 1
                        return [{'id': 900, 'tag': 'mmo_guard', 'name': 'Guard'}]

                    cluster._collect_shard_npcs = counting_collect

                    # 1. Rapid unoccupied step_all calls cache shard NPC summaries (>= 1.0s)
                    #    and run initial container scan once while skipping < 2.0s repeats.
                    for _ in range(5):
                        cluster.step_all()
                    self.assertEqual(collect_calls, 1)
                    self.assertEqual(len(scan_calls), 1)

                    # write_cluster_status reads cached NPCs without re-collecting
                    cluster.write_cluster_status()
                    self.assertEqual(collect_calls, 1)

                    # Advancing the cache timestamp forces refresh on the next step_all
                    cluster.shards['tar_m02aa']['_npcs_collected_at'] -= 1.5
                    cluster.step_all()
                    self.assertEqual(collect_calls, 2)
                    self.assertEqual(len(scan_calls), 1)

                    # Negative/occupied check: a connected client forces immediate container scans,
                    # and once empty again after >= 2.0s elapsed the periodic scan resumes once.
                    host.clients = [{'id': 1, 'name': 'Hero', 'guest': {'id': 201, 'name': 'Hero'}}]
                    cluster.step_all()
                    self.assertEqual(len(scan_calls), 2)

                    host.clients = []
                    cluster.step_all()
                    self.assertEqual(len(scan_calls), 2)
                    d._last_container_scan_at -= 2.5
                    cluster.step_all()
                    self.assertEqual(len(scan_calls), 3)
            finally:
                cluster.shutdown()


if __name__ == '__main__':
    unittest.main()
