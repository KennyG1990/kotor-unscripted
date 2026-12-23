"""Regression tests for Playtest Run 2 bugs `#258`, `#259`, and `#260`."""
from __future__ import annotations

from contextlib import contextmanager
import json
import math
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = Path(__file__).resolve().parent
for _p in (ROOT, TESTS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from test_sandbox_server import FakeDedicatedHost  # noqa: E402

from kotor_player2 import (  # noqa: E402
    area_card as area_mod,
    conquest as conquest_mod,
    flashpoint as flashpoint_mod,
    mmo_bounties as bounties_mod,
    mmo_comlink,
    mmo_economy as econ,
    mmo_krayt as krayt_mod,
    mmo_raids as raids_mod,
    mmo_ship_fleet as fleet_mod,
    sandbox as sandbox_mod,
    sandbox_server as sbx_srv,
    story_director as story_mod,
    vendor_claims,
    vendor_purchase,
)
from kotor_player2.mmo_server import admission, bank_reservation, handoff, rewards, travel_profiles, vaults  # noqa: E402
from kotor_player2.sandbox_cluster import SandboxClusterCoordinator  # noqa: E402


@contextmanager
def _temp_dir():
    path = Path(tempfile.mkdtemp())
    try:
        yield str(path)
    finally:
        for attempt in range(8):
            try:
                shutil.rmtree(path)
                break
            except OSError:
                if attempt == 7:
                    raise
                time.sleep(0.05)


def _make_galaxy_mod_root(base: Path, zones: tuple[str, ...]) -> Path:
    root = Path(base)
    root.mkdir(parents=True, exist_ok=True)
    (root / 'player2-game.json').write_text(
        json.dumps(dict(game='KotOR: Unscripted', game_client_id='11111111-2222-3333-4444-555555555555')),
        encoding='utf-8',
    )
    mods = root / 'test-install' / 'modules'
    mods.mkdir(parents=True, exist_ok=True)
    for zid in zones:
        mod_name = sandbox_mod.ZONE_BY_ID[zid].engine_module if zid in sandbox_mod.ZONE_BY_ID else zid
        (mods / f'{mod_name}.rim').write_bytes(b'RIM ')
    return root


class _CorridorWalkmeshHost(FakeDedicatedHost):
    """Simulates `tar_m03aa` winding hallway geometry where off-corridor points clamp back to spawn."""

    def __init__(self):
        super().__init__(module='tar_m03aa')
        self.base_pos = (355.3, 172.2, 8.25)
        self.corridor_pts = [
            (354.7, 174.1, 8.25),   # close waypoint (2m)
            (356.7, 197.2, 8.25),   # 25.0m north up lower city street
            (386.9, 147.4, 8.25),   # 40.1m east bend near bek/vulkar alley
            (329.8, 222.0, 8.25),   # 55.9m northwest bend
            (402.5, 162.7, 8.25),   # 48.1m east corridor
            (420.2, 147.8, 8.25),   # 69.3m east far corridor
        ]
        self.corridor_triggers = [
            (352.0, 185.0),
            (366.0, 160.0),
            (342.0, 195.0),
            (378.0, 152.0),
            (395.0, 155.0),
            (334.0, 208.0),
            (318.0, 218.0),
            (412.0, 152.0),
        ]

    def _on_corridor(self, x: float, y: float) -> bool:
        return any(math.hypot(x - cx, y - cy) <= 3.5 for cx, cy, _ in self.corridor_pts)

    def cmd(self, command):
        parts = str(command or '').split()
        if len(parts) >= 6 and parts[0] == 'coopsandbox' and parts[1].lower() == 'spawn':
            tpl = parts[2]
            x, y, z = float(parts[3]), float(parts[4]), float(parts[5])
            hp_ov = int(parts[7]) if len(parts) >= 8 else 0
            self.next_id += 1
            cid = self.next_id
            mhp = hp_ov if hp_ov > 0 else 80
            if self._on_corridor(x, y):
                ax, ay, az = x, y, z
            else:
                # Simulate off-mesh spawn falling back near player entry (<16m)
                ax, ay, az = self.base_pos[0] + 1.0, self.base_pos[1] - 1.0, self.base_pos[2]
            self.spawned.append(dict(id=cid, tpl=tpl, type='creature', maxhp=mhp, hp=mhp, dead=False, pos=[ax, ay, az]))
            self.commands.append(command)
            return dict(ok=True, output=[json.dumps(dict(ok=True, id=cid, tpl=tpl, x=ax, y=ay, z=az, hp=mhp, maxhp=mhp))])
        return super().cmd(command)

    def state(self, command='netstatus'):
        if str(command).startswith('dumpstate'):
            base = super().state(command)
            nearby = list(base.get('nearby') or [])
            for idx, pt in enumerate(self.corridor_pts):
                nearby.append({'id': 5000 + idx, 'type': 'waypoint', 'dead': False, 'pos': list(pt)})
            for idx, pt in enumerate(self.corridor_triggers):
                nearby.append({'id': 6000 + idx, 'type': 'trigger', 'pos': [pt[0], pt[1], 8.25]})
            base['leaderPos'] = list(self.base_pos)
            base['nearby'] = nearby
            return base
        return super().state(command)


class TestBug258ShipAndFrontierSpawns(unittest.TestCase):
    def test_ships_omit_hub_npcs_and_ebon_hawk_lockers_sit_clear_of_corridor(self):
        with _temp_dir() as tmp:
            tpath = Path(tmp)
            zones = ('tar_m02aa', 'ebo_m12aa', 'ship_corvette', 'tar_m03aa', 'danm14aa', 'danm13')
            root = _make_galaxy_mod_root(tpath / 'mod', zones)

            # 1. Private Ebon Hawk (ebo_m12aa): no HUB_NPCS, no quest_broker, upright lockers clear of doorway
            ebo_host = FakeDedicatedHost(module='ebo_m12aa')
            orig_state = ebo_host.state

            def _ebo_state(what='netstatus'):
                st = orig_state(what)
                if str(what).startswith('dumpstate'):
                    st['leaderPos'] = [52.76, 75.73, 1.8]
                return st

            ebo_host.state = _ebo_state
            cfg_ebo = sbx_srv.SandboxServerConfig(zone_id='ebo_m12aa', bot_count=0).clean()
            d_ebo = sbx_srv.SandboxServerDaemon(root, ebo_host, tpath / 'srv_ebo', cfg_ebo, seed=1)
            try:
                d_ebo.initialize_world()
                self.assertEqual(d_ebo.hub_legends, {})
                self.assertIsNone(d_ebo.quest_broker)
                self.assertEqual(d_ebo.board_offers, [])
                self.assertEqual(
                    set(d_ebo.terminals.keys()),
                    {'galaxy_map', 'ebon_ramp', 'kolto_tank', 'ship_vault', 'craft_bench', 'holodeck_term'},
                )
                self.assertEqual(d_ebo.terminals['kolto_tank']['appearance'], d_ebo.PLC_LARGE_LOCKER)
                self.assertEqual(d_ebo.terminals['ship_vault']['appearance'], d_ebo.PLC_LARGE_LOCKER)
                self.assertEqual(d_ebo.PLC_LARGE_LOCKER, 67)
                for role in ('kolto_tank', 'holodeck_term', 'ship_vault', 'craft_bench', 'ebon_ramp'):
                    px, py, _ = d_ebo.terminals[role]['pos']
                    in_doorway = (50.5 <= px <= 55.5) and (57.0 <= py <= 75.0)
                    self.assertFalse(in_doorway, f'{role} placed inside Ebon Hawk doorway corridor: {(px, py)}')
            finally:
                d_ebo.shutdown()

            # 2. Corvette ship hull also uses upright PLC_LARGE_LOCKER and spawns 0 HUB_NPCS / broker
            corv_host = FakeDedicatedHost(module='end_m01aa')
            cfg_corv = sbx_srv.SandboxServerConfig(zone_id='ship_corvette', bot_count=0).clean()
            d_corv = sbx_srv.SandboxServerDaemon(root, corv_host, tpath / 'srv_corv', cfg_corv, seed=2)
            try:
                d_corv.initialize_world()
                self.assertEqual(d_corv.hub_legends, {})
                self.assertIsNone(d_corv.quest_broker)
                self.assertEqual(d_corv.terminals['kolto_tank']['appearance'], d_corv.PLC_LARGE_LOCKER)
                self.assertEqual(d_corv.terminals['ship_vault']['appearance'], d_corv.PLC_LARGE_LOCKER)
            finally:
                d_corv.shutdown()

    def test_hostile_frontiers_omit_hub_npcs_and_broker_while_safe_hubs_keep_them(self):
        with _temp_dir() as tmp:
            tpath = Path(tmp)
            zones = ('tar_m02aa', 'tar_m03aa', 'danm14aa', 'danm13')
            root = _make_galaxy_mod_root(tpath / 'mod', zones)

            # Hostile combat zones (tar_m03aa contested, danm14aa frontier) must NOT spawn HUB_NPCS or job board broker
            for zid in ('tar_m03aa', 'danm14aa'):
                host = FakeDedicatedHost(module=zid)
                cfg = sbx_srv.SandboxServerConfig(zone_id=zid, bot_count=0).clean()
                d = sbx_srv.SandboxServerDaemon(root, host, tpath / f'srv_{zid}', cfg, seed=3)
                try:
                    d.initialize_world()
                    self.assertEqual(d.hub_legends, {}, zid)
                    self.assertIsNone(d.quest_broker, zid)
                    self.assertEqual(d.board_offers, [], zid)
                    self.assertNotIn('job_board', d.terminals, zid)
                    # Frontier veins and conquest beacon still spawn properly
                    self.assertTrue(d.zone_craft_nodes, zid)
                finally:
                    d.shutdown()

            # Negative controls: safe hub (tar_m02aa) and faction HQ (danm13) retain their NPCs and quest_broker
            tar_host = FakeDedicatedHost(module='tar_m02aa')
            d_tar = sbx_srv.SandboxServerDaemon(
                root, tar_host, tpath / 'srv_tar',
                sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', bot_count=0).clean(),
                seed=4,
            )
            try:
                d_tar.initialize_world()
                self.assertEqual(tar_host.doors_opened, 0)
                self.assertIn('p2legend_srv_jedi', d_tar.hub_legends)
                self.assertIn('p2legend_srv_sith', d_tar.hub_legends)
                self.assertIn('p2legend_srv_bounty', d_tar.hub_legends)
                self.assertIn(area_mod.GREETER_TAG, d_tar.hub_legends)
                self.assertIsNotNone(d_tar.quest_broker)
                self.assertIn('job_board', d_tar.terminals)
            finally:
                d_tar.shutdown()

            dan_host = FakeDedicatedHost(module='danm13')
            d_dan = sbx_srv.SandboxServerDaemon(
                root, dan_host, tpath / 'srv_dan',
                sbx_srv.SandboxServerConfig(zone_id='danm13', bot_count=0).clean(),
                seed=5,
            )
            try:
                d_dan.initialize_world()
                self.assertTrue(d_dan.hub_legends)
                self.assertIsNotNone(d_dan.quest_broker)
            finally:
                d_dan.shutdown()


class TestBug260FrontierCorridorAndBulkhead(unittest.TestCase):
    def test_tar_m03aa_opens_bulkhead_doors_and_spawns_walkable_corridor_camps(self):
        with _temp_dir() as tmp:
            tpath = Path(tmp)
            root = _make_galaxy_mod_root(tpath / 'mod', ('tar_m03aa', 'fp_enclave', 'danm13'))
            host = _CorridorWalkmeshHost()
            cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m03aa', bot_count=0).clean()
            d = sbx_srv.SandboxServerDaemon(root, host, tpath / 'srv_tar03', cfg, seed=6)
            try:
                d.initialize_world()
                # Bulkhead doors unsealed on hostile frontier zone
                self.assertEqual(host.doors_opened, 1)
                self.assertEqual(d.hub_legends, {})
                self.assertIsNone(d.quest_broker)

                # outer_anchors should select real corridor waypoints (NOT off-mesh synthetic rays)
                corridor_xy = {(pt[0], pt[1]) for pt in host.corridor_pts}
                self.assertGreaterEqual(len(d.outer_anchors), 2)
                for anc in d.outer_anchors:
                    self.assertIn((anc[0], anc[1]), corridor_xy)
                    dist_from_base = math.hypot(anc[0] - host.base_pos[0], anc[1] - host.base_pos[1])
                    self.assertGreaterEqual(dist_from_base, 18.0)

                # Starter camps (Rakghoul Pack, Sith Patrol Squad) + corridor patrols spawn alive on corridor floor
                camp_names = [c['name'] for c in d.camps]
                self.assertEqual(camp_names, ['Rakghoul Pack', 'Sith Patrol Squad'])
                total_camp_mobs = sum(len(c['mobs']) for c in d.camps)
                self.assertGreaterEqual(total_camp_mobs, 4)
                self.assertTrue(any(p.get('mob_id') for p in d.patrols))
            finally:
                d.shutdown()

            # Negative control: flashpoint still calls open_doors exactly once (no duplicate call)
            fp_host = FakeDedicatedHost(module='danm13')
            d_fp = sbx_srv.SandboxServerDaemon(
                root, fp_host, tpath / 'srv_fp',
                sbx_srv.SandboxServerConfig(zone_id='fp_enclave', bot_count=0).clean(),
                seed=7,
            )
            try:
                d_fp.initialize_world()
                self.assertEqual(fp_host.doors_opened, 1)
            finally:
                d_fp.shutdown()

    def test_260_corridor_anchor_nw_18m_excluded_so_slot1_never_violates_16m_clearance(self):
        with _temp_dir() as tmp:
            tpath = Path(tmp)
            root = _make_galaxy_mod_root(tpath / 'mod', ('tar_m03aa',))
            host = _CorridorWalkmeshHost()
            # Replace corridor points with an unsafe 18.00m NW anchor (slot 1 at +1.8,-1.4 = 15.72m < 16m)
            # alongside valid >= 19.0m NW corridor anchors.
            bx, by, bz = host.base_pos
            host.corridor_pts = [
                (bx - 14.21, by + 11.05, bz),  # 18.00m -> slot 1 lands 15.72m (<16m!)
                (bx - 15.50, by + 12.10, bz),  # 19.66m -> slot 1 lands ~17.38m (>16m!)
                (bx - 21.00, by + 16.50, bz),  # 26.71m -> >16m + district clearance
            ]
            cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m03aa', bot_count=0).clean()
            d = sbx_srv.SandboxServerDaemon(root, host, tpath / 'srv_nw', cfg, seed=8)
            try:
                d.initialize_world()
                unsafe_xy = (round(bx - 14.21, 2), round(by + 11.05, 2))
                for anc in d.outer_anchors:
                    self.assertNotEqual((round(anc[0], 2), round(anc[1], 2)), unsafe_xy)
                    self.assertGreaterEqual(math.hypot(anc[0] - bx, anc[1] - by), 19.0)
                # Both slots (0 and 1) of every camp survive spawning.py:121 clearance alive
                self.assertEqual(sum(len(c['mobs']) for c in d.camps), len(d.camps) * 2)
            finally:
                d.shutdown()


class TestBug259GatewayLastZoneReconnect(unittest.TestCase):
    def _spawn_cluster(self, tmp_path: Path):
        zones = ('tar_m02aa', 'ebo_m12aa', 'fp_enclave', 'ship_corvette', 'danm13')
        root = _make_galaxy_mod_root(tmp_path / 'mod', zones)

        def spawner(cfg, folder):
            mod = sandbox_mod.ZONE_BY_ID[cfg.zone_id].engine_module
            host = FakeDedicatedHost(module=mod)
            host.clients = []
            return dict(host=host, proc=None, log_handle=None, runtime_dir=folder, control_port=0)

        cfg = sbx_srv.SandboxServerConfig(
            zone_id='tar_m02aa',
            bot_count=0,
            authoritative_vault=True,
            galaxy_mode='k1',
        ).clean()
        cluster = SandboxClusterCoordinator(root, tmp_path / 'cluster', cfg, shard_spawner=spawner)
        return cluster

    def test_gateway_reconnect_resumes_ebon_hawk_and_respects_inbound_flashpoint_and_revoked_access(self):
        with _temp_dir() as tmp:
            tpath = Path(tmp)
            cluster = self._spawn_cluster(tpath)
            try:
                gw = cluster.ensure_shard('tar_m02aa')['daemon']
                ship = cluster.ensure_shard('ebo_m12aa')['daemon']

                # 1. Fresh arrival on gateway tar_m02aa sets last_zone='tar_m02aa'
                aria_gw = {'id': 7, 'name': 'Aria', 'welcomed': True, 'guest': {'id': 200, 'name': 'Aria', 'level': 3, 'position': [10.0, 20.0, 0.0]}}
                gw.host.clients = [aria_gw]
                cluster.step_all()
                saved1 = cluster.cluster_store.load_player('Aria')
                self.assertEqual(saved1['last_zone'], 'tar_m02aa')

                # 2. Player organically boards ebo_m12aa -> shard updates persisted last_zone='ebo_m12aa'
                self.assertTrue(cluster.request_player_transfer(gw, aria_gw, 'ebo_m12aa'))
                self.assertEqual(len(gw.host.redirects), 1)
                aria_ship = {'id': 11, 'name': 'Aria', 'welcomed': True, 'guest': {'id': 200, 'name': 'Aria', 'level': 3, 'position': [52.8, 75.7, 1.8]}}
                ship.host.clients = [aria_ship]
                cluster.step_all()
                saved2 = cluster.cluster_store.load_player('Aria')
                self.assertEqual(saved2['last_zone'], 'ebo_m12aa')

                # 3. Player quits cleanly from Ebon Hawk and reconnects fresh to gateway -> resumes ebo_m12aa!
                ship.host.clients.clear()
                cluster.step_all()  # evicts Aria from ebo_m12aa while keeping saved last_zone='ebo_m12aa'
                self.assertEqual(cluster.cluster_store.load_player('Aria')['last_zone'], 'ebo_m12aa')

                gw.host.redirects.clear()
                gw.host.direct_messages.clear()
                aria_rejoin = {'id': 19, 'name': 'Aria', 'welcomed': True, 'guest': {'id': 200, 'name': 'Aria', 'level': 3, 'position': [10.0, 20.0, 0.0]}}
                gw.host.clients = [aria_rejoin]
                cluster.step_all()
                self.assertEqual(len(gw.host.redirects), 1)
                self.assertTrue(any('Resuming your last location' in msg for _, msg in gw.host.direct_messages))
                self.assertNotIn('Aria', gw._pending_greetings)
                # last_zone stays 'ebo_m12aa' during transparent resume, not overwritten by gateway
                self.assertEqual(cluster.cluster_store.load_player('Aria')['last_zone'], 'ebo_m12aa')

                # Complete arrival on ebo_m12aa
                aria_ship2 = {'id': 12, 'name': 'Aria', 'welcomed': True, 'guest': {'id': 200, 'name': 'Aria', 'level': 3, 'position': [52.8, 75.7, 1.8]}}
                ship.host.clients = [aria_ship2]
                cluster.step_all()

                # 4. Negative Control 1: Intentional travel BACK to gateway (tar_m02aa) does NOT bounce back to ship!
                gw.host.redirects.clear()
                self.assertTrue(cluster.request_player_transfer(ship, aria_ship2, 'tar_m02aa'))
                aria_back = {'id': 23, 'name': 'Aria', 'welcomed': True, 'guest': {'id': 200, 'name': 'Aria', 'level': 3, 'position': [10.0, 20.0, 0.0]}}
                gw.host.clients = [aria_back]
                cluster.step_all()
                self.assertEqual(gw.host.redirects, [])
                self.assertEqual(cluster.cluster_store.load_player('Aria')['last_zone'], 'tar_m02aa')

                # 5. Negative Control 2: Disconnecting from a flashpoint (fp_enclave) never saves fp_enclave as last_zone
                fp = cluster.ensure_shard('fp_enclave')['daemon']
                self.assertTrue(cluster.request_player_transfer(gw, aria_back, 'fp_enclave'))
                aria_fp = {'id': 27, 'name': 'Aria', 'welcomed': True, 'guest': {'id': 200, 'name': 'Aria', 'level': 3, 'position': [5.0, 5.0, 0.0]}}
                fp.host.clients = [aria_fp]
                cluster.step_all()
                self.assertEqual(cluster.cluster_store.load_player('Aria')['last_zone'], 'tar_m02aa')

                # 6. Negative Control 3: Revoked ship invite / hull mismatch clears last_zone without bouncing
                fp.host.clients.clear()
                gw.host.clients.clear()
                cluster.step_all()
                guest_v = {'id': 31, 'name': 'GuestV', 'welcomed': True, 'guest': {'id': 301, 'name': 'GuestV', 'level': 4, 'position': [10.0, 20.0, 0.0]}}
                vp = dict(gw._new_player_record('GuestV'))
                vp.update(last_zone='ship_corvette', starter_kit_granted=True, unlocked_ships=['ship_ebon_hawk'], active_ship_hull='ship_ebon_hawk', visiting_ship_owner='')
                cluster.cluster_store.save_players({'GuestV': vp})
                gw.host.redirects.clear()
                gw.host.direct_messages.clear()
                gw.host.clients = [guest_v]
                cluster.step_all()
                self.assertEqual(gw.host.redirects, [])
                self.assertTrue(any('starship access changed' in msg.lower() for _, msg in gw.host.direct_messages))
                self.assertEqual(cluster.cluster_store.load_player('GuestV')['last_zone'], 'tar_m02aa')

                # 7. Negative Control 4 & Recovery: Failed resume transfer falls back cleanly to gateway and does not loop
                gw.host.clients.clear()
                cluster.step_all()
                fail_rec = dict(gw._new_player_record('FailBot'))
                fail_rec.update(last_zone='danm13', starter_kit_granted=True)
                cluster.cluster_store.save_players({'FailBot': fail_rec})
                gw.transfer_callback = lambda _src, _g, _z: False
                fb_entry = {'id': 41, 'name': 'FailBot', 'welcomed': True, 'guest': {'id': 401, 'name': 'FailBot', 'level': 4, 'position': [10.0, 20.0, 0.0]}}
                gw.host.direct_messages.clear()
                gw.host.clients = [fb_entry]
                cluster.step_all()
                self.assertTrue(any('Could not resume' in msg for _, msg in gw.host.direct_messages))
                self.assertEqual(cluster.cluster_store.load_player('FailBot')['last_zone'], 'tar_m02aa')
                # Next tick does not retry repeatedly
                gw.host.direct_messages.clear()
                cluster.step_all()
                self.assertEqual(gw.host.direct_messages, [])
                self.assertEqual(cluster.recent_errors, [])
            finally:
                cluster._udp_mux = None
                cluster.shutdown()

    def test_259_async_shard_boot_preserves_last_zone_across_ticks_and_recovers_on_boot_failure(self):
        with _temp_dir() as tmp:
            tpath = Path(tmp)
            zones = ('tar_m02aa', 'ebo_m12aa', 'danm13')
            root = _make_galaxy_mod_root(tpath / 'mod', zones)
            boot_gate = threading.Event()

            def spawner(cfg, folder):
                if cfg.zone_id == 'ebo_m12aa':
                    assert boot_gate.wait(timeout=5.0)
                elif cfg.zone_id == 'danm13':
                    raise RuntimeError('boot boom')
                mod = sandbox_mod.ZONE_BY_ID[cfg.zone_id].engine_module
                host = FakeDedicatedHost(module=mod)
                host.clients = []
                return dict(host=host, proc=None, log_handle=None, runtime_dir=folder, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(
                zone_id='tar_m02aa', bot_count=0, authoritative_vault=True, galaxy_mode='k1',
            ).clean()
            cluster = SandboxClusterCoordinator(
                root, tpath / 'cluster', cfg, shard_spawner=spawner, async_shard_boot=True,
            )
            try:
                gw = cluster.ensure_shard('tar_m02aa')['daemon']
                # Seed Aria directly on disk with last_zone='ebo_m12aa' (ebo_m12aa NOT booted yet)
                aria_rec = dict(gw._new_player_record('Aria'))
                aria_rec.update(last_zone='ebo_m12aa', starter_kit_granted=True)
                cluster.cluster_store.save_players({'Aria': aria_rec})

                # Tick 1: gateway queues async boot of ebo_m12aa without redirecting yet
                aria_gw = {'id': 7, 'name': 'Aria', 'welcomed': True, 'guest': {'id': 200, 'name': 'Aria', 'level': 3, 'position': [10.0, 20.0, 0.0]}}
                gw.host.clients = [aria_gw]
                cluster.step_all()
                self.assertEqual(gw.host.redirects, [])
                self.assertTrue(gw._has_outbound_transit(aria_gw))
                self.assertEqual(cluster.cluster_store.load_player('Aria')['last_zone'], 'ebo_m12aa')

                # Ticks 2 & 3 while async boot is STILL waiting on boot_gate -> last_zone stays 'ebo_m12aa'!
                cluster.step_all()
                cluster.step_all()
                self.assertEqual(gw.host.redirects, [])
                self.assertEqual(cluster.cluster_store.load_player('Aria')['last_zone'], 'ebo_m12aa')

                # Release boot gate -> async boot finishes & redirects Aria to ebo_m12aa!
                boot_gate.set()
                deadline = time.monotonic() + 4.0
                while len(gw.host.redirects) == 0 and time.monotonic() < deadline:
                    time.sleep(0.02)
                    cluster.step_all()
                self.assertEqual(len(gw.host.redirects), 1)
                self.assertEqual(cluster.cluster_store.load_player('Aria')['last_zone'], 'ebo_m12aa')
                self.assertEqual(cluster.recent_errors, [])

                # Failure recovery case: async boot of danm13 fails -> next tick clears last_zone & runs onboarding!
                gw.host.clients.clear()
                cluster.step_all()
                fail_rec = dict(gw._new_player_record('FailAsync'))
                fail_rec.update(last_zone='danm13', starter_kit_granted=True)
                cluster.cluster_store.save_players({'FailAsync': fail_rec})
                fail_entry = {'id': 9, 'name': 'FailAsync', 'welcomed': True, 'guest': {'id': 209, 'name': 'FailAsync', 'level': 3, 'position': [10.0, 20.0, 0.0]}}
                gw.host.redirects.clear()
                gw.host.direct_messages.clear()
                gw.host.clients = [fail_entry]
                cluster.step_all()
                self.assertEqual(cluster.cluster_store.load_player('FailAsync')['last_zone'], 'danm13')
                deadline = time.monotonic() + 4.0
                while gw._has_outbound_transit(fail_entry) and time.monotonic() < deadline:
                    time.sleep(0.02)
                    cluster.step_all()
                # Final tick once outbound transit cleared -> fallback onboarding + last_zone reset
                cluster.step_all()
                self.assertEqual(gw.host.redirects, [])
                self.assertEqual(cluster.cluster_store.load_player('FailAsync')['last_zone'], 'tar_m02aa')
                self.assertIn('FailAsync', gw._pending_greetings)
                self.assertTrue(any('Could not resume' in msg for _, msg in gw.host.direct_messages))
            finally:
                boot_gate.set()
                cluster._udp_mux = None
                cluster.shutdown()

    def test_259_mid_async_boot_disconnect_and_reconnect_resumes_new_session(self):
        with _temp_dir() as tmp:
            tpath = Path(tmp)
            zones = ('tar_m02aa', 'ebo_m12aa')
            root = _make_galaxy_mod_root(tpath / 'mod', zones)
            boot_gate = threading.Event()

            def spawner(cfg, folder):
                if cfg.zone_id == 'ebo_m12aa':
                    assert boot_gate.wait(timeout=5.0)
                mod = sandbox_mod.ZONE_BY_ID[cfg.zone_id].engine_module
                host = FakeDedicatedHost(module=mod)
                host.clients = []
                return dict(host=host, proc=None, log_handle=None, runtime_dir=folder, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(
                zone_id='tar_m02aa', bot_count=0, authoritative_vault=True, galaxy_mode='k1',
            ).clean()
            cluster = SandboxClusterCoordinator(
                root, tpath / 'cluster', cfg, shard_spawner=spawner, async_shard_boot=True,
            )
            try:
                gw = cluster.ensure_shard('tar_m02aa')['daemon']

                # Case A: Post-evict disconnect & reconnect with new client ID while ebo_m12aa is still booting
                aria_rec = dict(gw._new_player_record('Aria'))
                aria_rec.update(last_zone='ebo_m12aa', starter_kit_granted=True)
                cluster.cluster_store.save_players({'Aria': aria_rec})

                # Case B: Sub-tick reconnect with NO empty eviction tick while ebo_m12aa is still booting
                # Returning character carries persisted player_vaults binding matching host token
                bria_rec = dict(gw._new_player_record('Bria'))
                bria_rec.update(
                    last_zone='ebo_m12aa',
                    starter_kit_granted=True,
                    vault_connection='Bria',
                    owner_token='1008',
                    vault_b64='RkFLRV9WQVVMVA==',
                )
                cluster.cluster_store.save_players({'Bria': bria_rec}, write_vaults=True)
                gw.host.vault_store['Bria'] = dict(name='Bria', token='1008', b64='RkFLRV9WQVVMVA==')

                aria_1 = {'id': 7, 'name': 'Aria', 'welcomed': True, 'guest': {'id': 200, 'name': 'Aria', 'level': 3, 'position': [10.0, 20.0, 0.0]}}
                bria_1 = {'id': 8, 'name': 'Bria', 'welcomed': True, 'guest': {'id': 201, 'name': 'Bria', 'level': 3, 'position': [12.0, 20.0, 0.0]}}
                gw.host.clients = [aria_1, bria_1]
                cluster.step_all()
                self.assertEqual(gw.host.redirects, [])

                # Aria drops and gets evicted; Bria stays connected on Tick 2
                gw.host.clients = [bria_1]
                cluster.step_all()

                # Both Aria (post-evict <5s) and Bria (sub-tick) reconnect with new client IDs mid-boot
                gw.host.direct_messages.clear()
                aria_2 = {'id': 19, 'name': 'Aria', 'welcomed': True, 'guest': {'id': 200, 'name': 'Aria', 'level': 3, 'position': [10.0, 20.0, 0.0]}}
                bria_2 = {'id': 20, 'name': 'Bria', 'welcomed': True, 'guest': {'id': 201, 'name': 'Bria', 'level': 3, 'position': [12.0, 20.0, 0.0]}}
                gw.host.clients = [aria_2, bria_2]
                cluster.step_all()
                cluster.step_all()
                self.assertEqual(gw.host.redirects, [])
                self.assertEqual(cluster.cluster_store.load_player('Aria')['last_zone'], 'ebo_m12aa')
                self.assertEqual(cluster.cluster_store.load_player('Bria')['last_zone'], 'ebo_m12aa')
                self.assertFalse(any('Could not resume' in msg for _, msg in gw.host.direct_messages))

                # Boot finishes -> stale cid=7/8 waiters are dropped cleanly and new cid=19/20 sessions resume!
                boot_gate.set()
                deadline = time.monotonic() + 4.0
                while len(gw.host.redirects) < 2 and time.monotonic() < deadline:
                    time.sleep(0.02)
                    cluster.step_all()
                redirected_cids = {str(who) for who, _ in gw.host.redirects}
                self.assertEqual(redirected_cids, {'19', '20'})
                self.assertEqual(cluster.cluster_store.load_player('Aria')['last_zone'], 'ebo_m12aa')
                self.assertEqual(cluster.cluster_store.load_player('Bria')['last_zone'], 'ebo_m12aa')
                self.assertFalse(any(e.get('source') == 'daemon.step' for e in cluster.recent_errors))
            finally:
                boot_gate.set()
                cluster._udp_mux = None
                cluster.shutdown()

    def test_259_combined_mode_resumes_k2_last_zone_from_separate_k2_game_dir(self):
        with _temp_dir() as tmp:
            tpath = Path(tmp)
            root = tpath / 'empty_root'
            root.mkdir(parents=True, exist_ok=True)
            k1_dir = tpath / 'custom_k1'
            (k1_dir / 'modules').mkdir(parents=True, exist_ok=True)
            (k1_dir / 'modules' / 'tar_m02aa.rim').write_bytes(b'RIM ')
            k2_dir = tpath / 'custom_k2'
            (k2_dir / 'modules').mkdir(parents=True, exist_ok=True)
            (k2_dir / 'modules' / '301nar.rim').write_bytes(b'RIM ')

            def spawner(cfg, folder):
                mod = sandbox_mod.ZONE_BY_ID[cfg.zone_id].engine_module
                host = FakeDedicatedHost(module=mod)
                host.clients = []
                return dict(host=host, proc=None, log_handle=None, runtime_dir=folder, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(
                zone_id='tar_m02aa', bot_count=0, authoritative_vault=True, galaxy_mode='combined',
            ).clean()
            cluster = SandboxClusterCoordinator(
                root, tpath / 'cluster', cfg, shard_spawner=spawner, game_dir=k1_dir, k2_game_dir=k2_dir,
            )
            try:
                gw = cluster.ensure_shard('tar_m02aa')['daemon']
                cluster.ensure_shard('301nar')
                k2_rec = dict(gw._new_player_record('Exile'))
                k2_rec.update(last_zone='301nar', starter_kit_granted=True)
                cluster.cluster_store.save_players({'Exile': k2_rec})
                exile_gw = {'id': 15, 'name': 'Exile', 'welcomed': True, 'guest': {'id': 215, 'name': 'Exile', 'level': 12, 'position': [10.0, 20.0, 0.0]}}
                gw.host.clients = [exile_gw]
                cluster.step_all()
                self.assertEqual(len(gw.host.redirects), 1)
                self.assertEqual(cluster.cluster_store.load_player('Exile')['last_zone'], '301nar')
                self.assertTrue(any('Nar Shaddaa' in msg for _, msg in gw.host.direct_messages))
                self.assertEqual(cluster.recent_errors, [])
            finally:
                cluster._udp_mux = None
                cluster.shutdown()

    def test_259_combined_mode_k2_gateway_resumes_k1_last_zone_from_separate_k1_game_dir(self):
        with _temp_dir() as tmp:
            tpath = Path(tmp)
            root = tpath / 'empty_root'
            root.mkdir(parents=True, exist_ok=True)
            k1_dir = tpath / 'custom_k1'
            (k1_dir / 'modules').mkdir(parents=True, exist_ok=True)
            (k1_dir / 'modules' / 'tar_m02aa.rim').write_bytes(b'RIM ')
            k2_dir = tpath / 'custom_k2'
            (k2_dir / 'modules').mkdir(parents=True, exist_ok=True)
            (k2_dir / 'modules' / '301nar.rim').write_bytes(b'RIM ')

            def spawner(cfg, folder):
                mod = sandbox_mod.ZONE_BY_ID[cfg.zone_id].engine_module
                host = FakeDedicatedHost(module=mod)
                host.clients = []
                return dict(host=host, proc=None, log_handle=None, runtime_dir=folder, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(
                zone_id='301nar', bot_count=0, authoritative_vault=True, galaxy_mode='combined',
            ).clean()
            cluster = SandboxClusterCoordinator(
                root, tpath / 'cluster', cfg, shard_spawner=spawner, game_dir=k1_dir, k2_game_dir=k2_dir,
            )
            try:
                gw = cluster.ensure_shard('301nar')['daemon']
                cluster.ensure_shard('tar_m02aa')
                k1_rec = dict(gw._new_player_record('Revan'))
                k1_rec.update(last_zone='tar_m02aa', starter_kit_granted=True)
                cluster.cluster_store.save_players({'Revan': k1_rec})
                revan_gw = {'id': 16, 'name': 'Revan', 'welcomed': True, 'guest': {'id': 216, 'name': 'Revan', 'level': 12, 'position': [10.0, 20.0, 0.0]}}
                gw.host.clients = [revan_gw]
                cluster.step_all()
                self.assertEqual(len(gw.host.redirects), 1)
                self.assertEqual(cluster.cluster_store.load_player('Revan')['last_zone'], 'tar_m02aa')
                self.assertTrue(any('Taris' in msg for _, msg in gw.host.direct_messages))
                self.assertEqual(cluster.recent_errors, [])
            finally:
                cluster._udp_mux = None
                cluster.shutdown()

    def test_259_paused_ship_owner_preserves_last_zone_across_ticks_and_guards_errors_and_placement(self):
        with _temp_dir() as tmp:
            tpath = Path(tmp)
            cluster = self._spawn_cluster(tpath)
            try:
                gw = cluster.ensure_shard('tar_m02aa')['daemon']

                # 1. Paused ship owner preserves last_zone across 3 consecutive ticks (never clobbered on Tick 2/3)
                rec_p = dict(gw._new_player_record('VisitorP'))
                rec_p.update(last_zone='ebo_m12aa', starter_kit_granted=True)
                cluster.cluster_store.save_players({'VisitorP': rec_p})
                vp_gw = {'id': 21, 'name': 'VisitorP', 'welcomed': True, 'guest': {'id': 221, 'name': 'VisitorP', 'level': 5, 'position': [10.0, 20.0, 0.0]}}
                gw.host.clients = [vp_gw]
                with mock.patch.object(gw, '_ship_instance_for', side_effect=travel_profiles.Paused('busy owner')):
                    cluster.step_all()
                    self.assertEqual(cluster.cluster_store.load_player('VisitorP')['last_zone'], 'ebo_m12aa')
                    cluster.step_all()
                    self.assertEqual(cluster.cluster_store.load_player('VisitorP')['last_zone'], 'ebo_m12aa')
                    cluster.step_all()
                self.assertEqual(gw.host.redirects, [])
                self.assertEqual(cluster.cluster_store.load_player('VisitorP')['last_zone'], 'ebo_m12aa')
                self.assertEqual(cluster.recent_errors, [])

                # 2. Continuing guest under _weekly_refresh_required hitting _grant_starter_kit must not crash
                gw.host.clients.clear()
                cluster.step_all()
                w_rec = dict(gw._new_player_record('WeeklyBot'))
                w_rec.update(starter_kit_granted=True)
                cluster.cluster_store.save_players({'WeeklyBot': w_rec})
                wb_gw = {'id': 22, 'name': 'WeeklyBot', 'welcomed': True, 'guest': {'id': 222, 'name': 'WeeklyBot', 'level': 5, 'position': [10.0, 20.0, 0.0]}}
                gw.host.clients = [wb_gw]
                cluster.step_all()
                gw.players['WeeklyBot']['starter_kit_granted'] = False
                gw.players['WeeklyBot']['granted_kits'] = []
                gw._weekly_refresh_required.add('WeeklyBot')
                gw._provision_new_guests([wb_gw])
                cluster.step_all()
                self.assertTrue(gw.players['WeeklyBot']['starter_kit_granted'])
                self.assertIn('WeeklyBot', gw._dirty_players)
                self.assertEqual(cluster.recent_errors, [])

                # 3. Held profile mid-_provision_new_guests preserves last_zone while held, then recovers placement & onboarding
                gw.host.clients.clear()
                cluster.step_all()
                ex_held_rec = dict(gw._new_player_record('HeldNeighbor'))
                ex_held_rec.update(starter_kit_granted=True)
                held_rec = dict(gw._new_player_record('HeldBot'))
                held_rec.update(last_zone='danm13', starter_kit_granted=True)
                cluster.cluster_store.save_players({'HeldNeighbor': ex_held_rec, 'HeldBot': held_rec})

                def hold_during_transfer(_src, _g, _z):
                    gw._held_profiles.add('heldbot')
                    return False

                gw.transfer_callback = hold_during_transfer
                hn_gw = {'id': 29, 'name': 'HeldNeighbor', 'welcomed': True, 'guest': {'id': 229, 'name': 'HeldNeighbor', 'level': 5, 'position': [10.0, 20.0, 0.0]}}
                hb_gw = {'id': 23, 'name': 'HeldBot', 'welcomed': True, 'guest': {'id': 223, 'name': 'HeldBot', 'level': 5, 'position': [10.0, 20.0, 0.0]}}
                gw.host.positions.clear()
                gw.host.clients = [hn_gw, hb_gw]
                cluster.step_all()
                self.assertEqual(cluster.cluster_store.load_player('HeldBot')['last_zone'], 'danm13')
                self.assertIsNone(gw.host.positions.get('23'))
                self.assertNotIn('HeldBot', gw._pending_greetings)
                self.assertEqual(cluster.recent_errors, [])

                # Tick 2: HeldBot clears admission hold naturally -> completes arrival placement & onboarding!
                cluster.step_all()
                moved_held = gw.host.positions.get('23')
                self.assertIsNotNone(moved_held)
                self.assertGreaterEqual(math.hypot(moved_held[0] - 10.0, moved_held[1] - 20.0), 1.35)
                self.assertIn('HeldBot', gw._pending_greetings)
                self.assertEqual(cluster.cluster_store.load_player('HeldBot')['last_zone'], 'tar_m02aa')
                self.assertEqual(cluster.recent_errors, [])

                # 3b. Self-held during _resolve_reconnect_resume_zone is deferred (not trapped in _paused_resume_players)
                gw.host.clients.clear()
                cluster.step_all()
                sh_rec = dict(gw._new_player_record('SelfHeld'))
                sh_rec.update(last_zone='ebo_m12aa', starter_kit_granted=True)
                cluster.cluster_store.save_players({'SelfHeld': sh_rec})
                gw.transfer_callback = lambda src, g, z: cluster.request_player_transfer(src, g, z)
                gw.host.redirects.clear()
                sh_gw = {'id': 28, 'name': 'SelfHeld', 'welcomed': True, 'guest': {'id': 228, 'name': 'SelfHeld', 'level': 5, 'position': [10.0, 20.0, 0.0]}}
                gw.host.clients = [sh_gw]

                def pause_self_ship(_gname, refresh_owner=False):
                    gw._held_profiles.add('selfheld')
                    raise travel_profiles.Paused('self held during check')

                with mock.patch.object(gw, '_ship_instance_for', side_effect=pause_self_ship):
                    cluster.step_all()
                self.assertNotIn('SelfHeld', gw._paused_resume_players)
                self.assertEqual(cluster.cluster_store.load_player('SelfHeld')['last_zone'], 'ebo_m12aa')
                # Tick 2: ship check recovers cleanly & redirects SelfHeld to ebo_m12aa
                cluster.step_all()
                self.assertEqual(len(gw.host.redirects), 1)
                self.assertEqual(cluster.cluster_store.load_player('SelfHeld')['last_zone'], 'ebo_m12aa')
                self.assertEqual(cluster.recent_errors, [])

                # 4a. Overlapping arrival while resuming skips arrival spread; sync failure triggers overlap spread
                gw.host.clients.clear()
                cluster.step_all()
                gw._held_profiles.clear()
                hub_pt = gw.districts['hub_plaza']
                existing_rec = dict(gw._new_player_record('Existing'))
                existing_rec.update(starter_kit_granted=True)
                resume_overlap_rec = dict(gw._new_player_record('ResumeOverlap'))
                resume_overlap_rec.update(last_zone='ebo_m12aa', starter_kit_granted=True)
                fail_rec = dict(gw._new_player_record('SyncFail'))
                fail_rec.update(last_zone='danm13', starter_kit_granted=True)
                cluster.cluster_store.save_players({
                    'Existing': existing_rec,
                    'ResumeOverlap': resume_overlap_rec,
                    'SyncFail': fail_rec,
                })
                existing_gw = {'id': 24, 'name': 'Existing', 'welcomed': True, 'guest': {'id': 224, 'name': 'Existing', 'level': 5, 'position': list(hub_pt)}}
                resume_overlap_gw = {'id': 26, 'name': 'ResumeOverlap', 'welcomed': True, 'guest': {'id': 226, 'name': 'ResumeOverlap', 'level': 5, 'position': list(hub_pt)}}
                syncfail_gw = {'id': 25, 'name': 'SyncFail', 'welcomed': True, 'guest': {'id': 225, 'name': 'SyncFail', 'level': 5, 'position': list(hub_pt)}}

                gw.transfer_callback = lambda _src, g, z: z == 'ebo_m12aa'
                gw.host.positions.clear()
                gw.host.clients = [existing_gw, resume_overlap_gw, syncfail_gw]
                cluster.step_all()
                self.assertIsNone(gw.host.positions.get('26'))
                moved_pos = gw.host.positions.get('25')
                self.assertIsNotNone(moved_pos)
                self.assertGreaterEqual(math.hypot(moved_pos[0] - hub_pt[0], moved_pos[1] - hub_pt[1]), 1.35)
                self.assertIn('SyncFail', gw._pending_greetings)
                self.assertEqual(cluster.recent_errors, [])
            finally:
                cluster._udp_mux = None
                cluster.shutdown()

    def test_259_zone_hub_spawn_override_gateway_places_player_on_sync_fail_and_k2_mode(self):
        with _temp_dir() as tmp:
            tpath = Path(tmp)
            root = tpath / 'mod_empty'
            root.mkdir(parents=True, exist_ok=True)
            k2_dir = tpath / 'k2_install'
            (k2_dir / 'modules').mkdir(parents=True, exist_ok=True)
            (k2_dir / 'swkotor2.ini').write_text('[Display Options]\n', encoding='utf-8')
            (k2_dir / 'modules' / '901mal.rim').write_bytes(b'RIM ')
            (k2_dir / 'modules' / '301nar.rim').write_bytes(b'RIM ')

            def spawner(cfg, folder):
                mod = sandbox_mod.ZONE_BY_ID[cfg.zone_id].engine_module
                host = FakeDedicatedHost(module=mod)
                host.clients = []
                return dict(host=host, proc=None, log_handle=None, runtime_dir=folder, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(
                zone_id='901mal', bot_count=0, authoritative_vault=True, galaxy_mode='k2',
            ).clean()
            cluster = SandboxClusterCoordinator(
                root, tpath / 'cluster', cfg, shard_spawner=spawner, k2_game_dir=k2_dir,
            )
            try:
                gw = cluster.ensure_shard('901mal')['daemon']
                gw._vanilla_entry_pos = (0.0, 0.0, 0.0)
                fail_rec = dict(gw._new_player_record('MalFail'))
                fail_rec.update(last_zone='301nar', starter_kit_granted=True)
                cluster.cluster_store.save_players({'MalFail': fail_rec})
                transfer_calls = []
                gw.transfer_callback = lambda _src, _g, z: (transfer_calls.append(z), False)[1]
                mf_gw = {'id': 30, 'name': 'MalFail', 'welcomed': True, 'guest': {'id': 230, 'name': 'MalFail', 'level': 12, 'position': [0.0, 0.0, 0.0]}}
                gw.host.clients = [mf_gw]
                with mock.patch.object(
                    gw,
                    '_materialize_player_quests_for_zone',
                    wraps=gw._materialize_player_quests_for_zone,
                ) as mat_mock:
                    cluster.step_all()
                self.assertEqual(transfer_calls, ['301nar'])
                self.assertTrue(any('Could not resume Nar Shaddaa' in msg for _, msg in gw.host.direct_messages))
                moved = gw.host.positions.get('30')
                self.assertIsNotNone(moved)
                hub_pt = gw.districts['hub_plaza']
                self.assertLessEqual(math.hypot(moved[0] - hub_pt[0], moved[1] - hub_pt[1]), 4.5)
                self.assertGreaterEqual(mat_mock.call_count, 1)
                self.assertNotIn('MalFail', gw._pending_arrival_onboarding)
                self.assertEqual(cluster.cluster_store.load_player('MalFail')['last_zone'], '901mal')
                self.assertEqual(cluster.recent_errors, [])
            finally:
                cluster._udp_mux = None
                cluster.shutdown()

    def test_259_off_gateway_vault_progression_survives_disconnect_and_resume(self):
        with _temp_dir() as tmp:
            tpath = Path(tmp)
            zones = ('tar_m02aa', 'ebo_m12aa')
            root = _make_galaxy_mod_root(tpath / 'mod', zones)

            def spawner(cfg, folder):
                mod = sandbox_mod.ZONE_BY_ID[cfg.zone_id].engine_module
                host = FakeDedicatedHost(module=mod)
                host.clients = []
                return dict(host=host, proc=None, log_handle=None, runtime_dir=folder, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(
                zone_id='tar_m02aa', bot_count=0, authoritative_vault=True, galaxy_mode='k1',
            ).clean()
            cluster = SandboxClusterCoordinator(root, tpath / 'cluster', cfg, shard_spawner=spawner)
            try:
                gw = cluster.ensure_shard('tar_m02aa')['daemon']
                ship = cluster.ensure_shard('ebo_m12aa')['daemon']

                # A. Normal flow: ship progresses vault + syncs offline gw before/at disconnect -> gw holds NEW_LV5_B64
                aria_gw = {'id': 7, 'name': 'Aria', 'welcomed': True, 'guest': {'id': 200, 'name': 'Aria', 'level': 1, 'position': [10.0, 20.0, 0.0]}}
                gw.host.clients = [aria_gw]
                cluster.step_all()
                self.assertTrue(cluster.request_player_transfer(gw, aria_gw, 'ebo_m12aa'))
                aria_ship = {'id': 11, 'name': 'Aria', 'welcomed': True, 'guest': {'id': 200, 'name': 'Aria', 'level': 5, 'position': [52.8, 75.7, 1.8]}}
                ship.host.clients = [aria_ship]
                cluster.step_all()
                ship.host.vault_store['Aria'] = dict(name='Aria', token='1007', b64='NEW_LV5_B64')
                ship.sync_vault_snapshots()
                ship.host.clients.clear()
                cluster.step_all()
                self.assertEqual(gw.host.vault_store['Aria']['b64'], 'NEW_LV5_B64')
                self.assertEqual(cluster.cluster_store.load_player_vault('Aria'), ('1007', 'NEW_LV5_B64'))

                gw.host.redirects.clear()
                aria_rejoin = {'id': 19, 'name': 'Aria', 'welcomed': True, 'guest': {'id': 200, 'name': 'Aria', 'level': 5, 'position': [10.0, 20.0, 0.0]}}
                gw.host.clients = [aria_rejoin]
                cluster.step_all()
                self.assertEqual(len(gw.host.redirects), 1)
                self.assertEqual(cluster.cluster_store.load_player_vault('Aria'), ('1007', 'NEW_LV5_B64'))
                self.assertEqual(ship.host.vault_store['Aria']['b64'], 'NEW_LV5_B64')
                self.assertEqual(cluster.recent_errors, [])

                # B. Sub-tick race window: stale gw C++ _guests (STALE_V1_B64) when Aria reconnects to gw!
                aria_ship2 = {'id': 12, 'name': 'Aria', 'welcomed': True, 'guest': {'id': 200, 'name': 'Aria', 'level': 6, 'position': [52.8, 75.7, 1.8]}}
                ship.host.clients = [aria_ship2]
                cluster.step_all()
                ship.host.vault_store['Aria'] = dict(name='Aria', token='1007', b64='NEW_LV6_B64')
                ship.sync_vault_snapshots()
                ship.host.clients.clear()
                cluster.step_all()
                gw.host.vault_store['Aria'] = dict(name='Aria', token='1007', b64='STALE_V1_B64')
                cluster._pending_gateway_vault_sync.clear()

                gw.host.redirects.clear()
                aria_rejoin2 = {'id': 20, 'name': 'Aria', 'welcomed': True, 'guest': {'id': 200, 'name': 'Aria', 'level': 6, 'position': [10.0, 20.0, 0.0]}}
                gw.host.clients = [aria_rejoin2]
                cluster.step_all()
                self.assertEqual(len(gw.host.redirects), 1)
                self.assertEqual(cluster.cluster_store.load_player_vault('Aria'), ('1007', 'NEW_LV6_B64'))
                self.assertEqual(ship.host.vault_store['Aria']['b64'], 'NEW_LV6_B64')
                # Complete arrival on ship -> evicts Aria from gw & clears transit -> gw vault refreshes!
                ship.host.clients = [aria_ship2]
                cluster.step_all()
                self.assertEqual(gw.host.vault_store['Aria']['b64'], 'NEW_LV6_B64')
                self.assertEqual(cluster.recent_errors, [])

                # C. Security negative control: mismatched token on prepare_stored_character is refused
                gw.host.vault_store['Aria'] = dict(name='Aria', token='9999', b64='FAKE')
                ship.host.vault_store['Aria'] = dict(name='Aria', token='1007', b64='NEW_LV6_B64')
                bad_entry = {'id': 21, 'name': 'Aria', 'welcomed': True, 'guest': {'id': 200, 'name': 'Aria', 'level': 6, 'position': [10.0, 20.0, 0.0]}}
                gw.host.clients = [bad_entry]
                with self.assertRaises(handoff.HandoffRefused):
                    handoff.prepare_stored_character(gw, ship, bad_entry)
                self.assertEqual(cluster.cluster_store.load_player_vault('Aria'), ('1007', 'NEW_LV6_B64'))
                self.assertEqual(ship.host.vault_store['Aria']['b64'], 'NEW_LV6_B64')
            finally:
                cluster._udp_mux = None
                cluster.shutdown()

            # B2. Async boot variant: stale gw vault cannot overwrite cluster_store or destination while booting
            boot_gate = threading.Event()

            def async_spawner(cfg, folder):
                if cfg.zone_id == 'ebo_m12aa':
                    assert boot_gate.wait(timeout=5.0)
                mod = sandbox_mod.ZONE_BY_ID[cfg.zone_id].engine_module
                host = FakeDedicatedHost(module=mod)
                host.clients = []
                return dict(host=host, proc=None, log_handle=None, runtime_dir=folder, control_port=0)

            async_cluster = SandboxClusterCoordinator(
                root, tpath / 'cluster_async', cfg, shard_spawner=async_spawner, async_shard_boot=True,
            )
            try:
                gw_a = async_cluster.ensure_shard('tar_m02aa')['daemon']
                async_rec = dict(gw_a._new_player_record('Aria'))
                async_rec.update(
                    last_zone='ebo_m12aa',
                    starter_kit_granted=True,
                    vault_connection='Aria',
                    owner_token='1007',
                    vault_b64='NEW_ASYNC_B64',
                )
                async_cluster.cluster_store.save_players({'Aria': async_rec}, write_vaults=True)
                gw_a.host.vault_store['Aria'] = dict(name='Aria', token='1007', b64='STALE_V1_B64')

                aria_agw = {'id': 31, 'name': 'Aria', 'welcomed': True, 'guest': {'id': 200, 'name': 'Aria', 'level': 7, 'position': [10.0, 20.0, 0.0]}}
                gw_a.host.clients = [aria_agw]
                gw_a._last_vault_sync = time.monotonic() - 10.0
                async_cluster.step_all()
                gw_a._last_vault_sync = time.monotonic() - 10.0
                async_cluster.step_all()
                self.assertEqual(async_cluster.cluster_store.load_player_vault('Aria'), ('1007', 'NEW_ASYNC_B64'))

                boot_gate.set()
                deadline = time.monotonic() + 4.0
                while len(gw_a.host.redirects) == 0 and time.monotonic() < deadline:
                    time.sleep(0.02)
                    async_cluster.step_all()
                self.assertEqual(len(gw_a.host.redirects), 1)
                ship_a = async_cluster.shards['ebo_m12aa']['daemon']
                self.assertEqual(async_cluster.cluster_store.load_player_vault('Aria'), ('1007', 'NEW_ASYNC_B64'))
                self.assertEqual(ship_a.host.vault_store['Aria']['b64'], 'NEW_ASYNC_B64')
                ship_a.host.clients = [{'id': 41, 'name': 'Aria', 'welcomed': True, 'guest': {'id': 200, 'name': 'Aria', 'level': 7, 'position': [52.8, 75.7, 1.8]}}]
                async_cluster.step_all()
                self.assertEqual(gw_a.host.vault_store['Aria']['b64'], 'NEW_ASYNC_B64')
                self.assertEqual(async_cluster.recent_errors, [])
            finally:
                boot_gate.set()
                async_cluster._udp_mux = None
                async_cluster.shutdown()

    def test_259_level_checkpoint_and_failed_vault_import_requeue_sync_gateway(self):
        with _temp_dir() as tmp:
            tpath = Path(tmp)
            root = _make_galaxy_mod_root(tpath / 'mod', ('tar_m02aa', 'ebo_m12aa'))

            def spawner(cfg, folder):
                mod = sandbox_mod.ZONE_BY_ID[cfg.zone_id].engine_module
                host = FakeDedicatedHost(module=mod)
                host.clients = []
                return dict(host=host, proc=None, log_handle=None, runtime_dir=folder, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(
                zone_id='tar_m02aa', bot_count=0, authoritative_vault=True, galaxy_mode='k1',
            ).clean()
            cluster = SandboxClusterCoordinator(root, tpath / 'cluster', cfg, shard_spawner=spawner)
            try:
                gw = cluster.ensure_shard('tar_m02aa')['daemon']
                ship = cluster.ensure_shard('ebo_m12aa')['daemon']

                aria_gw = {'id': 7, 'name': 'Aria', 'welcomed': True, 'guest': {'id': 200, 'name': 'Aria', 'level': 1, 'position': [10.0, 20.0, 0.0]}}
                gw.host.clients = [aria_gw]
                cluster.step_all()
                self.assertTrue(cluster.request_player_transfer(gw, aria_gw, 'ebo_m12aa'))

                aria_ship = {'id': 11, 'name': 'Aria', 'welcomed': True, 'guest': {'id': 200, 'name': 'Aria', 'level': 1, 'position': [52.8, 75.7, 1.8]}}
                ship.host.clients = [aria_ship]
                ship._last_vault_sync = time.monotonic() + 60.0
                cluster.step_all()

                # Level-up via level_checkpoint (no sync_vault_snapshots call!) queues and syncs gw immediately
                aria_ship['guest']['level'] = 5
                ship.host.vault_store['Aria']['b64'] = 'LEVEL_UP_LV5_B64'
                ship._last_vault_sync = time.monotonic() + 60.0
                cluster.step_all()
                self.assertEqual(cluster.cluster_store.load_player_vault('Aria'), ('1007', 'LEVEL_UP_LV5_B64'))
                self.assertEqual(gw.host.vault_store['Aria']['b64'], 'LEVEL_UP_LV5_B64')

                # Failed import_player_vault returning False on Tick 1 requeues instead of dropping sync!
                ship.host.vault_store['Aria']['b64'] = 'RETRY_LV6_B64'
                ship.sync_vault_snapshots()
                ship.host.clients.clear()
                gw.host.clients.clear()
                calls = []
                orig_import = gw.import_player_vault

                def flaky_import(name, **kwargs):
                    calls.append(name)
                    if len(calls) == 1:
                        return False
                    return orig_import(name, **kwargs)

                with mock.patch.object(gw, 'import_player_vault', side_effect=flaky_import):
                    cluster.step_all()
                    self.assertIn('Aria', cluster._pending_gateway_vault_sync)
                    self.assertNotEqual(gw.host.vault_store['Aria']['b64'], 'RETRY_LV6_B64')
                    cluster.step_all()
                self.assertEqual(gw.host.vault_store['Aria']['b64'], 'RETRY_LV6_B64')
                self.assertEqual(cluster.recent_errors, [])
            finally:
                cluster._udp_mux = None
                cluster.shutdown()

    def test_259_stale_gateway_vault_never_overwrites_cluster_store_on_fallback_paths(self):
        with _temp_dir() as tmp:
            tpath = Path(tmp)
            root = _make_galaxy_mod_root(tpath / 'mod', ('tar_m02aa', 'ebo_m12aa', 'ship_corvette', 'danm13'))

            def spawner(cfg, folder):
                mod = sandbox_mod.ZONE_BY_ID[cfg.zone_id].engine_module
                host = FakeDedicatedHost(module=mod)
                host.clients = []
                return dict(host=host, proc=None, log_handle=None, runtime_dir=folder, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(
                zone_id='tar_m02aa', bot_count=0, authoritative_vault=True, galaxy_mode='k1',
            ).clean()

            # Paths 1 & 2 (synchronous cluster): ship_access_changed + sync resume fail + Minor #1
            cluster = SandboxClusterCoordinator(root, tpath / 'cluster_sync', cfg, shard_spawner=spawner)
            try:
                gw = cluster.ensure_shard('tar_m02aa')['daemon']

                # Path 1: ship_access_changed with stale gw vault ('STALE_V1_B64' vs 'NEW_LV5_B64')
                rec1 = dict(gw._new_player_record('Aria'))
                rec1.update(
                    last_zone='ship_corvette',
                    starter_kit_granted=True,
                    unlocked_ships=['ship_ebon_hawk'],
                    active_ship_hull='ship_ebon_hawk',
                    visiting_ship_owner='',
                    vault_connection='Aria',
                    owner_token='1007',
                    vault_b64='NEW_LV5_B64',
                )
                cluster.cluster_store.save_players({'Aria': rec1}, write_vaults=True)
                gw.host.vault_store['Aria'] = dict(name='Aria', token='1007', b64='STALE_V1_B64')

                aria_1 = {'id': 7, 'name': 'Aria', 'welcomed': True, 'guest': {'id': 200, 'name': 'Aria', 'level': 5, 'position': [10.0, 20.0, 0.0]}}
                gw.host.clients = [aria_1]
                gw.host.direct_messages.clear()
                gw._last_vault_sync = time.monotonic() - 10.0
                cluster.step_all()
                self.assertTrue(admission.held(gw, 'Aria'))
                self.assertEqual(cluster.cluster_store.load_player_vault('Aria'), ('1007', 'NEW_LV5_B64'))
                self.assertTrue(any('Syncing your latest saved character' in m for _, m in gw.host.direct_messages))

                # Stays held on Tick 2 while still connected; disconnect on Tick 3 refreshes gw vault!
                gw._last_vault_sync = time.monotonic() - 10.0
                cluster.step_all()
                self.assertTrue(admission.held(gw, 'Aria'))
                self.assertEqual(cluster.cluster_store.load_player_vault('Aria'), ('1007', 'NEW_LV5_B64'))
                gw.host.clients.clear()
                cluster.step_all()
                self.assertFalse(admission.held(gw, 'Aria'))
                self.assertEqual(gw.host.vault_store['Aria']['b64'], 'NEW_LV5_B64')

                # Reconnect now succeeds with NEW_LV5_B64 and updates last_zone='tar_m02aa'
                aria_2 = {'id': 19, 'name': 'Aria', 'welcomed': True, 'guest': {'id': 200, 'name': 'Aria', 'level': 5, 'position': [10.0, 20.0, 0.0]}}
                gw.host.direct_messages.clear()
                gw.host.clients = [aria_2]
                cluster.step_all()
                self.assertFalse(admission.held(gw, 'Aria'))
                self.assertTrue(any('starship access changed' in m.lower() for _, m in gw.host.direct_messages))
                self.assertEqual(cluster.cluster_store.load_player('Aria')['last_zone'], 'tar_m02aa')
                self.assertEqual(cluster.cluster_store.load_player_vault('Aria'), ('1007', 'NEW_LV5_B64'))

                # Path 2: Sync resume fail with stale gw vault holds instead of clobbering NEW_LV5_B64
                gw.host.clients.clear()
                cluster.step_all()
                rec2 = dict(gw._new_player_record('SyncStale'))
                rec2.update(
                    last_zone='danm13',
                    starter_kit_granted=True,
                    vault_connection='SyncStale',
                    owner_token='1015',
                    vault_b64='NEW_SYNC_B64',
                )
                cluster.cluster_store.save_players({'SyncStale': rec2}, write_vaults=True)
                gw.host.vault_store['SyncStale'] = dict(name='SyncStale', token='1015', b64='STALE_SYNC_V1')
                gw.transfer_callback = lambda _s, _g, _z: False
                ss_1 = {'id': 15, 'name': 'SyncStale', 'welcomed': True, 'guest': {'id': 215, 'name': 'SyncStale', 'level': 5, 'position': [10.0, 20.0, 0.0]}}
                gw.host.clients = [ss_1]
                gw._last_vault_sync = time.monotonic() - 10.0
                cluster.step_all()
                self.assertTrue(admission.held(gw, 'SyncStale'))
                self.assertEqual(cluster.cluster_store.load_player_vault('SyncStale'), ('1015', 'NEW_SYNC_B64'))
                gw._last_vault_sync = time.monotonic() - 10.0
                cluster.step_all()
                self.assertEqual(cluster.cluster_store.load_player_vault('SyncStale'), ('1015', 'NEW_SYNC_B64'))
                gw.host.clients.clear()
                cluster.step_all()
                self.assertEqual(gw.host.vault_store['SyncStale']['b64'], 'NEW_SYNC_B64')

                # Minor #1: say_to raising RuntimeError after sync redirect never broadcasts via coopsay!
                gw.host.clients.clear()
                cluster.step_all()
                cluster.ensure_shard('ebo_m12aa')
                gw.transfer_callback = lambda s, g, z: cluster.request_player_transfer(s, g, z)
                m1_rec = dict(gw._new_player_record('QuietSync'))
                m1_rec.update(
                    last_zone='ebo_m12aa',
                    starter_kit_granted=True,
                    vault_connection='QuietSync',
                    owner_token='1027',
                    vault_b64='QUIET_B64',
                )
                cluster.cluster_store.save_players({'QuietSync': m1_rec}, write_vaults=True)
                gw.host.vault_store['QuietSync'] = dict(name='QuietSync', token='1027', b64='QUIET_B64')
                orig_cmd = gw.host.cmd

                def cmd_say_to_fails_after_redirect(command):
                    if str(command).startswith('coopsandbox say_to ') and gw.host.redirects:
                        raise RuntimeError('unknown client after redirect')
                    return orig_cmd(command)

                gw.host.commands.clear()
                gw.host.redirects.clear()
                gw.host.clients = [{'id': 27, 'name': 'QuietSync', 'welcomed': True, 'guest': {'id': 227, 'name': 'QuietSync', 'level': 5, 'position': [10.0, 20.0, 0.0]}}]
                with mock.patch.object(gw.host, 'cmd', side_effect=cmd_say_to_fails_after_redirect):
                    cluster.step_all()
                self.assertEqual(len(gw.host.redirects), 1)
                self.assertFalse(any(str(c).startswith('coopsay') and 'Resuming your last location' in str(c) for c in gw.host.commands))
                self.assertEqual(cluster.recent_errors, [])
            finally:
                cluster._udp_mux = None
                cluster.shutdown()

            # Path 3: async_shard_boot fail with stale gw vault holds instead of clobbering NEW_ASYNC_FAIL_B64
            def fail_spawner(scfg, folder):
                if scfg.zone_id == 'danm13':
                    raise RuntimeError('boot boom')
                host = FakeDedicatedHost(module=sandbox_mod.ZONE_BY_ID[scfg.zone_id].engine_module)
                host.clients = []
                return dict(host=host, proc=None, log_handle=None, runtime_dir=folder, control_port=0)

            async_cluster = SandboxClusterCoordinator(
                root, tpath / 'cluster_async_fail', cfg, shard_spawner=fail_spawner, async_shard_boot=True,
            )
            try:
                gw_f = async_cluster.ensure_shard('tar_m02aa')['daemon']
                af_rec = dict(gw_f._new_player_record('AsyncFailStale'))
                af_rec.update(
                    last_zone='danm13',
                    starter_kit_granted=True,
                    vault_connection='AsyncFailStale',
                    owner_token='1033',
                    vault_b64='NEW_ASYNC_FAIL_B64',
                )
                async_cluster.cluster_store.save_players({'AsyncFailStale': af_rec}, write_vaults=True)
                gw_f.host.vault_store['AsyncFailStale'] = dict(name='AsyncFailStale', token='1033', b64='STALE_ASYNC_V1')

                af_1 = {'id': 33, 'name': 'AsyncFailStale', 'welcomed': True, 'guest': {'id': 233, 'name': 'AsyncFailStale', 'level': 6, 'position': [10.0, 20.0, 0.0]}}
                gw_f.host.clients = [af_1]
                gw_f._last_vault_sync = time.monotonic() - 10.0
                async_cluster.step_all()
                deadline = time.monotonic() + 4.0
                while gw_f._has_outbound_transit(af_1) and time.monotonic() < deadline:
                    time.sleep(0.02)
                    async_cluster.step_all()
                # Final fallback tick detects stale vault & holds session without clobbering NEW_ASYNC_FAIL_B64!
                gw_f._last_vault_sync = time.monotonic() - 10.0
                async_cluster.step_all()
                self.assertTrue(admission.held(gw_f, 'AsyncFailStale'))
                self.assertEqual(async_cluster.cluster_store.load_player_vault('AsyncFailStale'), ('1033', 'NEW_ASYNC_FAIL_B64'))
                gw_f._last_vault_sync = time.monotonic() - 10.0
                async_cluster.step_all()
                self.assertEqual(async_cluster.cluster_store.load_player_vault('AsyncFailStale'), ('1033', 'NEW_ASYNC_FAIL_B64'))

                gw_f.host.clients.clear()
                async_cluster.step_all()
                self.assertFalse(admission.held(gw_f, 'AsyncFailStale'))
                self.assertEqual(gw_f.host.vault_store['AsyncFailStale']['b64'], 'NEW_ASYNC_FAIL_B64')
                self.assertEqual(async_cluster.cluster_store.load_player_vault('AsyncFailStale'), ('1033', 'NEW_ASYNC_FAIL_B64'))
            finally:
                async_cluster._udp_mux = None
                async_cluster.shutdown()

    def test_259_rcon_save_refuses_stale_gateway_during_async_boot_and_preserves_last_level(self):
        with _temp_dir() as tmp:
            tpath = Path(tmp)
            root = _make_galaxy_mod_root(tpath / 'mod', ('tar_m02aa', 'ebo_m12aa'))
            boot_gate = threading.Event()

            def async_spawner(scfg, folder):
                if scfg.zone_id == 'ebo_m12aa':
                    assert boot_gate.wait(timeout=5.0)
                host = FakeDedicatedHost(module=sandbox_mod.ZONE_BY_ID[scfg.zone_id].engine_module)
                host.clients = []
                return dict(host=host, proc=None, log_handle=None, runtime_dir=folder, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(
                zone_id='tar_m02aa', bot_count=0, authoritative_vault=True, galaxy_mode='k1',
            ).clean()
            cluster = SandboxClusterCoordinator(
                root, tpath / 'cluster', cfg, shard_spawner=async_spawner, async_shard_boot=True,
            )
            try:
                gw = cluster.ensure_shard('tar_m02aa')['daemon']
                rec = dict(gw._new_player_record('Aria'))
                rec.update(
                    last_zone='ebo_m12aa',
                    last_level=5,
                    starter_kit_granted=True,
                    vault_connection='Aria',
                    owner_token='1007',
                    vault_b64='NEW_ASYNC_B64',
                )
                cluster.cluster_store.save_players({'Aria': rec}, write_vaults=True)
                gw.host.vault_store['Aria'] = dict(name='Aria', token='1007', b64='STALE_V1_B64')

                aria_gw = {'id': 7, 'name': 'Aria', 'welcomed': True, 'guest': {'id': 200, 'name': 'Aria', 'level': 1, 'position': [10.0, 20.0, 0.0]}}
                gw.host.clients = [aria_gw]
                cluster.step_all()
                self.assertIn('Aria', gw._stale_gateway_vault_sessions)
                self.assertEqual(gw._held_profiles, set())

                # Blocker #1: RCON save must refuse on gw holding stale guest and NEVER overwrite NEW_ASYNC_B64
                save_res = cluster.execute_rcon('save')
                self.assertFalse(save_res.get('ok'))
                self.assertEqual(cluster.cluster_store.load_player_vault('Aria'), ('1007', 'NEW_ASYNC_B64'))

                # Release boot gate -> redirect fires -> Minor #1 preserves last_level=5 on cluster_store
                boot_gate.set()
                deadline = time.monotonic() + 4.0
                while len(gw.host.redirects) == 0 and time.monotonic() < deadline:
                    time.sleep(0.02)
                    cluster.step_all()
                self.assertEqual(len(gw.host.redirects), 1)
                self.assertEqual(cluster.cluster_store.load_player('Aria')['last_level'], 5)
                self.assertEqual(cluster.cluster_store.load_player_vault('Aria'), ('1007', 'NEW_ASYNC_B64'))

                # Minor #2: failed poll (incomplete=True) must NOT prune _stale_gateway_vault_blocked
                gw._stale_gateway_vault_blocked['StaleHeld'] = dict(id=99, name='StaleHeld', guest=dict(id=299, name='StaleHeld'))
                gw._stale_gateway_vault_sessions['StaleHeld'] = dict(gw._stale_gateway_vault_blocked['StaleHeld'])
                admission.select(gw, [], incomplete=True)
                self.assertIn('StaleHeld', gw._stale_gateway_vault_blocked)
                self.assertIn('StaleHeld', gw._stale_gateway_vault_sessions)
            finally:
                boot_gate.set()
                cluster._udp_mux = None
                cluster.shutdown()

    def test_259_bank_and_vendor_vault_writes_sync_gateway_and_skip_does_not_block_other_players(self):
        with _temp_dir() as tmp:
            tpath = Path(tmp)
            root = _make_galaxy_mod_root(tpath / 'mod', ('tar_m02aa', 'ebo_m12aa'))

            def spawner(scfg, folder):
                host = FakeDedicatedHost(module=sandbox_mod.ZONE_BY_ID[scfg.zone_id].engine_module)
                host.clients = []
                return dict(host=host, proc=None, log_handle=None, runtime_dir=folder, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(
                zone_id='tar_m02aa', bot_count=0, authoritative_vault=True, galaxy_mode='k1',
            ).clean()
            cluster = SandboxClusterCoordinator(root, tpath / 'cluster', cfg, shard_spawner=spawner)
            try:
                gw = cluster.ensure_shard('tar_m02aa')['daemon']
                ship = cluster.ensure_shard('ebo_m12aa')['daemon']

                # Major #2: Skipping VisitorP on gw must NOT stop Bob from persisting via sync_vault_snapshots
                vp_rec = dict(gw._new_player_record('VisitorP'))
                vp_rec.update(
                    last_zone='ebo_m12aa',
                    starter_kit_granted=True,
                    vault_connection='VisitorP',
                    owner_token='1041',
                    vault_b64='NEW_VP_B64',
                )
                bob_rec = dict(gw._new_player_record('Bob'))
                bob_rec.update(
                    last_zone='tar_m02aa',
                    starter_kit_granted=True,
                    vault_connection='Bob',
                    owner_token='1042',
                    vault_b64='BOB_OLD_B64',
                )
                cluster.cluster_store.save_players({'VisitorP': vp_rec, 'Bob': bob_rec}, write_vaults=True)
                gw.host.vault_store['VisitorP'] = dict(name='VisitorP', token='1041', b64='NEW_VP_B64')
                gw.host.vault_store['Bob'] = dict(name='Bob', token='1042', b64='BOB_OLD_B64')
                vp_gw = {'id': 41, 'name': 'VisitorP', 'welcomed': True, 'guest': {'id': 241, 'name': 'VisitorP', 'level': 5, 'position': [10.0, 20.0, 0.0]}}
                bob_gw = {'id': 42, 'name': 'Bob', 'welcomed': True, 'guest': {'id': 242, 'name': 'Bob', 'level': 5, 'position': [15.0, 20.0, 0.0]}}
                gw.host.clients = [vp_gw, bob_gw]
                with mock.patch.object(gw, '_ship_instance_for', side_effect=travel_profiles.Paused('busy owner')):
                    cluster.step_all()
                self.assertIn('VisitorP', gw._paused_resume_players)

                # Simulate VisitorP stale/paused while Bob updates on gw; periodic sync must save Bob & skip VisitorP!
                with cluster.cluster_store.transaction() as conn:
                    conn.execute("UPDATE player_vaults SET vault_b64='NEW_VP_B64' WHERE name='VisitorP'")
                gw.host.vault_store['VisitorP']['b64'] = 'STALE_VP_B64'
                gw.host.vault_store['Bob']['b64'] = 'BOB_NEW_B64'
                gw._last_vault_sync = 0.0
                cluster.step_all()
                self.assertEqual(cluster.cluster_store.load_player_vault('Bob'), ('1042', 'BOB_NEW_B64'))
                self.assertEqual(cluster.cluster_store.load_player_vault('VisitorP'), ('1041', 'NEW_VP_B64'))
                self.assertGreater(gw._last_vault_sync, 0.0)

                # Major #1a: bank_reservation.commit on ship queues and syncs gateway when Aria leaves
                gw.host.clients.clear()
                cluster.step_all()
                aria_gw = {'id': 7, 'name': 'Aria', 'welcomed': True, 'guest': {'id': 200, 'name': 'Aria', 'level': 1, 'position': [10.0, 20.0, 0.0]}}
                gw.host.clients = [aria_gw]
                cluster.step_all()
                self.assertTrue(cluster.request_player_transfer(gw, aria_gw, 'ebo_m12aa'))
                aria_ship = {'id': 11, 'name': 'Aria', 'welcomed': True, 'guest': {'id': 200, 'name': 'Aria', 'level': 7, 'position': [52.8, 75.7, 1.8]}}
                ship.host.clients = [aria_ship]
                cluster.step_all()
                aria_player = ship.players['Aria']
                expected_pending = bank_reservation.select(ship, 'Aria', aria_player)
                expected_bank = bank_reservation.commit(
                    ship,
                    'Aria',
                    aria_player,
                    expected_pending,
                    {'id': 'dep-1', 'kind': 'deposit', 'credits': 500},
                    None,
                )
                bank_reservation.commit(
                    ship,
                    'Aria',
                    aria_player,
                    expected_bank,
                    None,
                    {'Aria': ('Aria', '1007', 'BANK_LV7_B64')},
                    bank_credits=500,
                )
                self.assertIn('Aria', cluster._pending_gateway_vault_sync)
                ship.host.clients.clear()
                cluster.step_all()
                self.assertEqual(gw.host.vault_store['Aria']['b64'], 'BANK_LV7_B64')

                # Major #1b: vendor_purchase.save_listing on ship queues and syncs gateway (requeuing if loading on gw)
                aria_ship2 = {'id': 12, 'name': 'Aria', 'welcomed': True, 'guest': {'id': 200, 'name': 'Aria', 'level': 8, 'position': [52.8, 75.7, 1.8]}}
                ship.host.clients = [aria_ship2]
                cluster.step_all()
                ship.host.vault_store['Aria']['b64'] = 'VENDOR_LV8_B64'
                vendor_purchase.save_listing(ship.vendor_mgr, ship, 'Aria')
                self.assertIn('Aria', cluster._pending_gateway_vault_sync)
                ship.host.clients.clear()
                # Minor #3: loading client on gw (guest={}) requeues instead of dropping Aria's sync!
                gw.host.clients = [{'id': 55, 'name': 'Aria', 'welcomed': True, 'guest': {}}]
                cluster._sync_gateway_vaults()
                self.assertIn('Aria', cluster._pending_gateway_vault_sync)
                gw.host.clients.clear()
                cluster.step_all()
                self.assertEqual(gw.host.vault_store['Aria']['b64'], 'VENDOR_LV8_B64')
                self.assertEqual(cluster.recent_errors, [])
            finally:
                cluster._udp_mux = None
                cluster.shutdown()

    def test_259_stale_gateway_async_boot_blocks_vendor_bank_trade_cues_and_level_downgrade(self):
        with _temp_dir() as tmp:
            tpath = Path(tmp)
            root = _make_galaxy_mod_root(tpath / 'mod', ('tar_m02aa', 'ebo_m12aa', 'tar_m03aa'))
            boot_gate = threading.Event()

            def spawner(cfg, folder):
                if cfg.zone_id == 'ebo_m12aa':
                    assert boot_gate.wait(timeout=5.0)
                mod = sandbox_mod.ZONE_BY_ID[cfg.zone_id].engine_module
                host = FakeDedicatedHost(module=mod)
                host.clients = []
                return dict(host=host, proc=None, log_handle=None, runtime_dir=folder, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(
                zone_id='tar_m02aa', bot_count=0, authoritative_vault=True, galaxy_mode='k1',
            ).clean()
            cluster = SandboxClusterCoordinator(
                root, tpath / 'cluster', cfg, shard_spawner=spawner, async_shard_boot=True,
            )
            try:
                gw = cluster.ensure_shard('tar_m02aa')['daemon']
                aria_rec = dict(gw._new_player_record('Aria'))
                aria_rec.update(
                    last_zone='ebo_m12aa',
                    last_level=5,
                    bank_credits=500,
                    starter_kit_granted=True,
                    vault_connection='Aria',
                    owner_token='1007',
                    vault_b64='NEW_ASYNC_B64',
                )
                bob_rec = dict(gw._new_player_record('Bob'))
                bob_rec.update(
                    last_zone='tar_m02aa',
                    last_level=5,
                    starter_kit_granted=True,
                    vault_connection='Bob',
                    owner_token='1008',
                    vault_b64='BOB_OLD_B64',
                )
                cluster.cluster_store.save_players({'Aria': aria_rec, 'Bob': bob_rec}, write_vaults=True)
                gw.host.vault_store['Aria'] = dict(name='Aria', token='1007', b64='STALE_V1_B64')
                gw.host.vault_store['Bob'] = dict(name='Bob', token='1008', b64='BOB_OLD_B64')

                aria_gw = {
                    'id': 31,
                    'name': 'Aria',
                    'welcomed': True,
                    'guest': {'id': 200, 'name': 'Aria', 'level': 1, 'credits': 2000, 'position': [10.0, 20.0, 0.0]},
                }
                bob_gw = {
                    'id': 32,
                    'name': 'Bob',
                    'welcomed': True,
                    'guest': {'id': 201, 'name': 'Bob', 'level': 5, 'credits': 2000, 'position': [16.0, 20.0, 0.0]},
                }
                gw.host.granted_by_who['31'] = ['g_i_medeqpmnt01']
                gw.host.clients = [aria_gw, bob_gw]

                # Tick 1: Aria enters _stale_gateway_vault_sessions while ebo_m12aa async boot is blocked
                cluster.step_all()
                self.assertIn('Aria', gw._stale_gateway_vault_sessions)
                self.assertTrue(admission.stale_gateway(gw, 'Aria'))
                self.assertTrue(admission.stale_gateway(gw, 'aria'))
                self.assertTrue(admission.service_blocked(gw, 'aria'))
                self.assertTrue(admission.paused(gw, 'Aria'))
                self.assertFalse(admission.held(gw, 'Aria'))
                self.assertEqual(cluster.cluster_store.load_player_vault('Aria'), ('1007', 'NEW_ASYNC_B64'))
                self.assertEqual(cluster.cluster_store.load_player('Aria')['last_level'], 5)

                # Round 6+7 Blocker & Major: Vendor, Bank, Trade, Vault, Comlink, Fleet, Progression, Conquest, Story, Raid, Crafting ALL refuse Aria
                ok_rent, msg_rent = gw.vendor_mgr.rent_shelf(gw, aria_gw, 'Aria')
                self.assertFalse(ok_rent)
                self.assertIn('transit', msg_rent.lower())
                ok_con, _ = gw.vendor_mgr.consign_item(gw, aria_gw, 'Aria', 'g_i_medeqpmnt01', 100)
                self.assertFalse(ok_con)
                with self.assertRaises(ValueError):
                    vendor_purchase.save_listing(gw.vendor_mgr, gw, 'Aria')
                delivered_cnt, warn_msg = vendor_claims.collect(
                    gw.vendor_mgr,
                    gw,
                    aria_gw,
                    'Aria',
                    'vc_tar_m02aa',
                    [{'resref': 'g_i_medeqpmnt01', 'name': 'Medpac'}],
                )
                self.assertEqual(delivered_cnt, 0)
                self.assertIn('transit', warn_msg.lower())

                ok_dep, msg_dep = econ.bank_deposit(gw, aria_gw, 'Aria', '100')
                self.assertFalse(ok_dep)
                self.assertIn('transit', msg_dep.lower())
                ok_wdr, _ = econ.bank_withdraw(gw, aria_gw, 'Aria', '50')
                self.assertFalse(ok_wdr)
                ok_res, _ = econ.respec_player(gw, aria_gw, 'Aria', confirm=True)
                self.assertFalse(ok_res)
                with self.assertRaises(vaults.OwnerConflict):
                    vaults.persist(gw, {'Aria': ('Aria', '1007', 'STALE_V1_B64')})
                with self.assertRaises(vaults.OwnerConflict):
                    gw._save_players(names=['Aria'])
                with self.assertRaises(RuntimeError):
                    gw._sandbox_op('grant', '31', 0, -100, '-')

                ok_open, msg_open = gw.trade_mgr.open_trade('Aria', 'Bob')
                self.assertFalse(ok_open)
                self.assertIn('transit', msg_open.lower())
                # Also verify pre-opened trade session cannot be mutated or confirmed during transit
                gw.trade_mgr.sessions[frozenset(('aria', 'bob'))] = {
                    'players': ('Aria', 'Bob'),
                    'offers': {
                        'aria': {'name': 'Aria', 'credits': 0, 'items': {}, 'forged': {}, 'schematics': {}, 'confirmed': False},
                        'bob': {'name': 'Bob', 'credits': 0, 'items': {}, 'forged': {}, 'schematics': {}, 'confirmed': False},
                    },
                }
                gw.trade_mgr.by_player['aria'] = frozenset(('aria', 'bob'))
                gw.trade_mgr.by_player['bob'] = frozenset(('aria', 'bob'))
                ok_tc, _ = gw.trade_mgr.set_credits(gw, aria_gw, 'Aria', 100)
                self.assertFalse(ok_tc)
                ok_ti, _ = gw.trade_mgr.add_item(gw, aria_gw, 'Aria', 'g_i_medeqpmnt01', 1)
                self.assertFalse(ok_ti)
                ok_tconf, msg_tconf = gw.trade_mgr.confirm(gw, 'Bob', {'aria': aria_gw, 'bob': bob_gw})
                self.assertFalse(ok_tconf)
                self.assertIn('transit', msg_tconf.lower())
                gw.trade_mgr.clear_player('Aria')

                menus_before = len(gw.host.menus_sent)
                self.assertFalse(mmo_comlink.open_main_comlink(gw, 31, 'Aria', aria_gw))
                self.assertEqual(len(gw.host.menus_sent), menus_before)

                self.assertFalse(fleet_mod.stage_ship(gw, aria_gw, 'Aria', 'ship_republic_corvette', 'taris')[0])
                self.assertFalse(fleet_mod.fire_crew(gw, 'Aria', 'captain')[0])
                self.assertFalse(conquest_mod.apply_daemon_beacon_push(gw, 31, 'Aria', aria_gw)['ok'])
                pdva_res = story_mod.validate_and_apply_pdva(
                    gw, {'name': 'Vrook', 'role': 'leader'}, 'Aria', aria_gw, {'proposed_action': 'start_induction'}, {}
                )
                self.assertEqual(pdva_res['applied_action'], 'none')
                self.assertFalse(raids_mod.use_transponder_key(gw, 'Aria', 'leviathan')[0])
                self.assertFalse(gw._unlock_ship_hull('Aria', aria_gw, 'ship_republic_corvette')[0])
                self.assertFalse(gw.craft_mgr.learn_specialization(gw, aria_gw, 'Aria', 'armsmith')[0])
                self.assertFalse(gw.craft_mgr.craft_transponder_key('Aria', 'leviathan')[0])
                self.assertFalse(gw._buy_kolto_crystal('Aria', aria_gw))
                self.assertFalse(gw._promote_player_class('Aria', aria_gw, 'guardian')['promoted'])

                # Round 6 Major #1: ops_board click + active same-planet world_event + _effective_level cannot downgrade
                gw.world_event(
                    'gang_surge',
                    phase='active',
                    what='Black Vulkar patrols sweep Taris',
                    zone_id='tar_m03aa',
                    key='test_cue_259',
                )
                handled_before = gw.interactions_handled
                gw.host.interactions.append(
                    {'clientId': 31, 'actorId': 200, 'player': 'Aria', 'role': 'ops_board', 'targetId': 901}
                )
                gw.host.vault_store['Bob']['b64'] = 'BOB_NEW_B64'
                gw._last_vault_sync = time.monotonic() - 10.0
                cluster.step_all()

                self.assertEqual(gw.interactions_handled, handled_before)
                self.assertEqual(gw._effective_level(aria_gw), 5)
                self.assertEqual(gw.players['Aria']['last_level'], 5)
                self.assertEqual(cluster.cluster_store.load_player('Aria')['last_level'], 5)
                self.assertEqual(cluster.cluster_store.load_player_vault('Aria'), ('1007', 'NEW_ASYNC_B64'))
                # Co-resident Bob STILL autosaves via clients_pre even while Aria is filtered out of net['clients']!
                self.assertEqual(cluster.cluster_store.load_player_vault('Bob'), ('1008', 'BOB_NEW_B64'))

                # Release ebo_m12aa async boot and verify clean handoff preserves vault AND last_level == 5
                boot_gate.set()
                deadline = time.monotonic() + 5.0
                while len(gw.host.redirects) == 0 and time.monotonic() < deadline:
                    time.sleep(0.02)
                    cluster.step_all()
                self.assertEqual(len(gw.host.redirects), 1)
                self.assertEqual(cluster.cluster_store.load_player_vault('Aria'), ('1007', 'NEW_ASYNC_B64'))
                self.assertEqual(cluster.cluster_store.load_player('Aria')['last_level'], 5)
                ship = cluster.shards['ebo_m12aa']['daemon']
                self.assertEqual(ship.host.vault_store['Aria']['b64'], 'NEW_ASYNC_B64')
                self.assertEqual(cluster.recent_errors, [])
            finally:
                boot_gate.set()
                cluster._udp_mux = None
                cluster.shutdown()

    def test_259_fast_reconnect_under_5s_eviction_never_bypasses_stale_gateway_lockdown(self):
        with _temp_dir() as tmp:
            tpath = Path(tmp)
            root = _make_galaxy_mod_root(tpath / 'mod', ('tar_m02aa', 'ebo_m12aa'))
            boot_gate = threading.Event()

            def spawner(cfg, folder):
                if cfg.zone_id == 'ebo_m12aa':
                    assert boot_gate.wait(timeout=5.0)
                mod = sandbox_mod.ZONE_BY_ID[cfg.zone_id].engine_module
                host = FakeDedicatedHost(module=mod)
                host.clients = []
                return dict(host=host, proc=None, log_handle=None, runtime_dir=folder, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(
                zone_id='tar_m02aa', bot_count=0, authoritative_vault=True, galaxy_mode='k1',
            ).clean()
            cluster = SandboxClusterCoordinator(
                root, tpath / 'cluster', cfg, shard_spawner=spawner, async_shard_boot=True,
            )
            try:
                gw = cluster.ensure_shard('tar_m02aa')['daemon']
                aria_rec = dict(gw._new_player_record('Aria'))
                aria_rec.update(
                    last_zone='ebo_m12aa',
                    last_level=5,
                    bank_credits=500,
                    starter_kit_granted=True,
                    vault_connection='Aria',
                    owner_token='1007',
                    vault_b64='NEW_ASYNC_B64',
                )
                bob_rec = dict(gw._new_player_record('Bob'))
                bob_rec.update(
                    last_zone='tar_m02aa',
                    last_level=5,
                    starter_kit_granted=True,
                    vault_connection='Bob',
                    owner_token='1008',
                    vault_b64='BOB_B64',
                )
                cluster.cluster_store.save_players({'Aria': aria_rec, 'Bob': bob_rec}, write_vaults=True)
                gw.host.vault_store['Aria'] = dict(name='Aria', token='1007', b64='STALE_V1_B64')
                gw.host.vault_store['Bob'] = dict(name='Bob', token='1008', b64='BOB_B64')

                aria_1 = {
                    'id': 31,
                    'name': 'Aria',
                    'welcomed': True,
                    'guest': {'id': 200, 'name': 'Aria', 'level': 1, 'credits': 2000, 'position': [10.0, 20.0, 0.0]},
                }
                bob_gw = {
                    'id': 32,
                    'name': 'Bob',
                    'welcomed': True,
                    'guest': {'id': 201, 'name': 'Bob', 'level': 5, 'credits': 2000, 'position': [16.0, 20.0, 0.0]},
                }
                gw.host.clients = [aria_1, bob_gw]
                cluster.step_all()
                self.assertIn('Aria', gw._stale_gateway_vault_sessions)

                # Disconnect -> evicted with 5s _recently_evicted TTL
                gw.host.clients = [bob_gw]
                cluster.step_all()
                self.assertGreater(gw._recently_evicted.get('Aria', 0.0), time.monotonic())

                # Part A: New-session <0.1s reconnect (NO manual _recently_evicted.pop!) still triggers stale lockdown
                aria_new = {
                    'id': 41,
                    'name': 'Aria',
                    'welcomed': True,
                    'guest': {'id': 200, 'name': 'Aria', 'level': 1, 'credits': 2000, 'position': [10.0, 20.0, 0.0]},
                }
                gw.host.clients = [aria_new, bob_gw]
                cluster.step_all()
                self.assertIn('Aria', gw._stale_gateway_vault_sessions)
                self.assertTrue(admission.stale_gateway(gw, 'Aria'))
                self.assertFalse(econ.bank_deposit(gw, aria_new, 'Aria', '100')[0])
                with self.assertRaises(ValueError):
                    vendor_purchase.save_listing(gw.vendor_mgr, gw, 'Aria')
                self.assertEqual(gw._effective_level(aria_new), 5)
                self.assertEqual(cluster.cluster_store.load_player_vault('Aria'), ('1007', 'NEW_ASYNC_B64'))
                self.assertEqual(cluster.cluster_store.load_player('Aria')['last_level'], 5)

                # Part B: Natural disconnect of cid=51 session then immediate SAME-session cid=51 reappear within <5s
                aria_same = {
                    'id': 51,
                    'name': 'Aria',
                    'welcomed': True,
                    'guest': {'id': 200, 'name': 'Aria', 'level': 1, 'credits': 2000, 'position': [10.0, 20.0, 0.0]},
                }
                gw.host.clients = [aria_same, bob_gw]
                cluster.step_all()
                gw.host.clients = [bob_gw]
                cluster.step_all()
                self.assertGreater(gw._recently_evicted.get('Aria', 0.0), time.monotonic())
                self.assertEqual((gw._evicted_sessions.get('Aria') or {}).get('id'), 51)
                gw.host.clients = [aria_same, bob_gw]
                gw.host.interactions.append(
                    {'clientId': 51, 'actorId': 200, 'player': 'Aria', 'role': 'ops_board', 'targetId': 901}
                )
                handled_before = gw.interactions_handled
                cluster.step_all()

                self.assertEqual(gw.interactions_handled, handled_before)
                self.assertTrue(admission.stale_gateway(gw, 'Aria'))
                self.assertTrue(admission.recently_evicted(gw, 'Aria'))
                self.assertTrue(admission.service_blocked(gw, 'Aria'))
                self.assertFalse(econ.bank_deposit(gw, aria_same, 'Aria', '100')[0])
                self.assertFalse(econ.respec_player(gw, aria_same, 'Aria', confirm=True)[0])
                with self.assertRaises(ValueError):
                    vendor_purchase.save_listing(gw.vendor_mgr, gw, 'Aria')
                with self.assertRaises(RuntimeError):
                    gw._sandbox_op('grant', '51', 0, -10, '-')
                self.assertEqual(gw._effective_level(aria_same), 5)
                self.assertEqual(cluster.cluster_store.load_player_vault('Aria'), ('1007', 'NEW_ASYNC_B64'))
                self.assertEqual(cluster.cluster_store.load_player('Aria')['last_level'], 5)

                # Slot reuse safety: brand-new guest Charlie claiming cid=51 must NOT be blocked by evicted Aria!
                charlie_gw = {
                    'id': 51,
                    'name': 'Charlie',
                    'welcomed': True,
                    'guest': {'id': 305, 'name': 'Charlie', 'level': 3, 'credits': 500, 'position': [18.0, 20.0, 0.0]},
                }
                gw.host.clients = [charlie_gw, bob_gw]
                cluster.step_all()
                res_charlie = gw._sandbox_op('grant', '51', 0, 10, '-')
                self.assertTrue(res_charlie.get('ok'))

                # Release async boot and reconnect Aria on a fresh session -> clean resume with NEW_ASYNC_B64 + level 5
                boot_gate.set()
                gw.host.clients = [
                    {
                        'id': 61,
                        'name': 'Aria',
                        'welcomed': True,
                        'guest': {'id': 200, 'name': 'Aria', 'level': 1, 'credits': 2000, 'position': [10.0, 20.0, 0.0]},
                    },
                    bob_gw,
                ]
                gw.host.redirects.clear()
                deadline = time.monotonic() + 5.0
                while len(gw.host.redirects) == 0 and time.monotonic() < deadline:
                    time.sleep(0.02)
                    cluster.step_all()
                self.assertEqual([str(who) for who, _ in gw.host.redirects], ['61'])
                self.assertEqual(cluster.cluster_store.load_player_vault('Aria'), ('1007', 'NEW_ASYNC_B64'))
                self.assertEqual(cluster.cluster_store.load_player('Aria')['last_level'], 5)
                ship = cluster.shards['ebo_m12aa']['daemon']
                self.assertEqual(ship.host.vault_store['Aria']['b64'], 'NEW_ASYNC_B64')
                self.assertFalse(any(e.get('source') == 'daemon.step' for e in cluster.recent_errors))
                self.assertLessEqual({e.get('source') for e in cluster.recent_errors}, {'character_handoff', 'handoff_notice'})
            finally:
                boot_gate.set()
                cluster._udp_mux = None
                cluster.shutdown()

    def test_259_stale_gateway_blocks_bounties_mercs_events_raids_materials_guilds_and_destiny(self):
        with _temp_dir() as tmp:
            tpath = Path(tmp)
            root = _make_galaxy_mod_root(tpath / 'mod', ('tar_m02aa', 'ebo_m12aa'))
            boot_gate = threading.Event()

            def spawner(cfg, folder):
                if cfg.zone_id == 'ebo_m12aa':
                    assert boot_gate.wait(timeout=5.0)
                host = FakeDedicatedHost(module=sandbox_mod.ZONE_BY_ID[cfg.zone_id].engine_module)
                host.clients = []
                return dict(host=host, proc=None, log_handle=None, runtime_dir=folder, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(
                zone_id='tar_m02aa', bot_count=0, authoritative_vault=True, galaxy_mode='k1',
            ).clean()
            cluster = SandboxClusterCoordinator(
                root, tpath / 'cluster', cfg, shard_spawner=spawner, async_shard_boot=True,
            )
            try:
                gw = cluster.ensure_shard('tar_m02aa')['daemon']
                wk = bounties_mod.week_key(*bounties_mod.current_iso_week())
                aria_rec = dict(gw._new_player_record('Aria'))
                aria_rec.update(
                    last_zone='ebo_m12aa',
                    last_level=5,
                    bank_credits=500,
                    starter_kit_granted=True,
                    vault_connection='Aria',
                    owner_token='1007',
                    vault_b64='NEW_ASYNC_B64',
                    unlocked_titles=['trailblazer'],
                    active_title='trailblazer',
                    signature_lieutenant={
                        'preset': 'vanguard',
                        'name': 'Vex',
                        'title': 'Signature Lieutenant',
                        'archetype': 'tank',
                        'personality': 'Calm under heavy blaster fire.',
                        'talks': 0,
                        'barks': 0,
                    },
                    weekly_bounties={
                        'week_key': wk,
                        'progress': {'cull': 6, 'contract': 1, 'elite': 0},
                        'claimed': [],
                        'completed_weeks': [],
                        'bounty_streak': 0,
                    },
                )
                cluster.cluster_store.save_players({'Aria': aria_rec}, write_vaults=True)
                gw.host.vault_store['Aria'] = dict(name='Aria', token='1007', b64='STALE_V1_B64')
                aria_gw = {
                    'id': 31,
                    'name': 'Aria',
                    'welcomed': True,
                    'guest': {'id': 200, 'name': 'Aria', 'level': 1, 'credits': 2000, 'position': [10.0, 20.0, 0.0]},
                }
                gw.host.clients = [aria_gw]
                cluster.step_all()
                self.assertTrue(admission.service_blocked(gw, 'Aria'))
                self.assertFalse(admission.held(gw, 'Aria'))

                # Major #1: Bounties, weekly_claims, rewards, titles, and coopsandbox title op
                self.assertEqual(gw.bounty_mgr.record_progress(gw, 'Aria', 'elite', 1), 0)
                ok_claim1, msg_claim1 = gw.bounty_mgr.claim_completed(gw, aria_gw, 'Aria', 'cull')
                self.assertFalse(ok_claim1)
                self.assertIn('transit', msg_claim1.lower())
                ok_claim2, msg_claim2 = gw.bounty_mgr.claim_completed(gw, None, 'Aria', 'cull')
                self.assertFalse(ok_claim2)
                self.assertIn('transit', msg_claim2.lower())
                self.assertNotIn('Aria', gw._weekly_refresh_required)
                self.assertEqual(gw.craft_mgr.salvage_balance('Aria'), {})

                ok_title, msg_title = gw.bounty_mgr.set_active_title(gw, 'Aria', 'clear', guest_entry=aria_gw)
                self.assertFalse(ok_title)
                self.assertIn('transit', msg_title.lower())
                self.assertEqual(gw.players['Aria']['active_title'], 'trailblazer')
                cmds_before = len(gw.host.commands)
                gw.bounty_mgr.sync_engine_title(gw, 'Aria', aria_gw)
                self.assertEqual(len(gw.host.commands), cmds_before)
                with self.assertRaises(RuntimeError):
                    gw._sandbox_op('title', '31', 'clear')

                # Major #2: MercenaryManager (lieutenant + generic mercs)
                prof_ro = gw.merc_mgr.get_or_init_lieutenant_profile(gw, 'Aria', 'medic')
                self.assertEqual(prof_ro['name'], 'Vex')
                self.assertEqual(gw.players['Aria']['signature_lieutenant']['preset'], 'vanguard')
                ok_sum, msg_sum, lt_rec = gw.merc_mgr.summon_lieutenant(gw, aria_gw, 'Aria', '', protocols=())
                self.assertFalse(ok_sum)
                self.assertIsNone(lt_rec)
                self.assertIn('transit', msg_sum.lower())
                self.assertEqual(gw.merc_mgr.active_mercs, {})
                ok_cust, _ = gw.merc_mgr.customize_lieutenant(gw, 'Aria', name='RenamedVex')
                self.assertFalse(ok_cust)
                self.assertEqual(gw.players['Aria']['signature_lieutenant']['name'], 'Vex')
                self.assertFalse(gw.merc_mgr.dismiss_lieutenant(gw, 'Aria')[0])
                self.assertFalse(gw.merc_mgr.talk_to_lieutenant(gw, aria_gw, 'Aria', 'status?')[0])
                ok_hire, msg_hire, merc_rec = gw.merc_mgr.hire_merc(gw, aria_gw, 'Aria', 'tank')
                self.assertFalse(ok_hire)
                self.assertIsNone(merc_rec)
                self.assertIn('transit', msg_hire.lower())
                self.assertEqual(gw.merc_mgr.dismiss_for_owner(gw, 'Aria')[0], 0)

                # Major #3: Events, Raid/Boss/Krayt rewards, and Crafting materials/scrolls/keyed gear
                gw.event_mgr.active_event = {
                    'event_id': 'ev-259',
                    'stage': 'chest',
                    'chest_id': 888,
                    'chest_expires_at': time.monotonic() + 120.0,
                    'participants': {'Aria'},
                    'claimed': set(),
                    'pack': {'commander_name': 'Sith Commander'},
                }
                ok_chest, msg_chest = gw.event_mgr.handle_chest_interact(
                    gw, aria_gw, 'Aria', 'ev-259', time.monotonic()
                )
                self.assertFalse(ok_chest)
                self.assertIn('transit', msg_chest.lower())
                self.assertEqual(gw.event_mgr.active_event['claimed'], set())

                self.assertEqual(raids_mod.award_raid_rewards(gw, aria_gw, 'Aria', 'fp_enclave'), {})
                self.assertEqual(raids_mod.award_world_boss_rewards(gw, aria_gw, 'Aria'), {})
                self.assertEqual(raids_mod.award_krayt_hunt_rewards(gw, aria_gw, 'Aria', level=50), {})

                self.assertFalse(gw.craft_mgr.grant_salvage_core('Aria', 'salvage_core_t1', 3)[0])
                ok_mat, _, lot = gw.craft_mgr.add_material_lot('Aria', 'alloy', 'Dantooine', {}, 2)
                self.assertFalse(ok_mat)
                self.assertIsNone(lot)
                self.assertFalse(gw.craft_mgr.grant_catalyst('Aria', 'krayt_dragon_pearl', 1)[0])
                self.assertFalse(gw.craft_mgr.grant_essence('Aria', 'focus_crystal', 1)[0])
                self.assertFalse(gw.craft_mgr.grant_schematic_scroll('Aria', 'blueprint_mandalorian_blade', 1)[0])
                self.assertFalse(gw.craft_mgr.take_schematic_scroll('Aria', 'blueprint_mandalorian_blade', 1))
                self.assertEqual(gw.craft_mgr.salvage_balance('Aria'), {})
                self.assertEqual(gw.craft_mgr.enforce_level_cap_after_respec(gw, aria_gw, 'Aria', 1), [])

                # Minors #1-#3: Guilds, Destiny, Faction induction/leave, and case-folded _recently_evicted
                ok_g, msg_g = gw.guild_mgr.create('Aria', 'TST', 'Test Guild')
                self.assertFalse(ok_g)
                self.assertIn('transit', msg_g.lower())
                self.assertIsNone(gw.guild_mgr.guild_of('Aria'))

                dest_res = gw._handle_destiny_spend_event('Aria', aria_gw, 'heroic')
                self.assertFalse(dest_res.get('ok'))
                self.assertEqual(dest_res.get('reason'), 'transit_blocked')
                self.assertEqual(gw._start_faction_induction(aria_gw, 'jedi_order'), dict(started=False, reason='transit_blocked'))
                self.assertEqual(gw._leave_faction(aria_gw, 'jedi_order'), dict(left=False, reason='transit_blocked'))

                gw._recently_evicted['aria'] = time.monotonic() + 5.0
                self.assertTrue(admission.recently_evicted(gw, 'Aria'))
                self.assertEqual(cluster.cluster_store.load_player_vault('Aria'), ('1007', 'NEW_ASYNC_B64'))
            finally:
                boot_gate.set()
                cluster._udp_mux = None
                cluster.shutdown()

    def test_259_victory_chest_krayt_flashpoint_comlink_and_held_evict_bypass(self):
        with _temp_dir() as tmp:
            tpath = Path(tmp)
            root = _make_galaxy_mod_root(tpath / 'mod', ('tar_m02aa', 'ebo_m12aa'))
            boot_gate = threading.Event()

            def spawner(cfg, folder):
                if cfg.zone_id == 'ebo_m12aa':
                    assert boot_gate.wait(timeout=5.0)
                host = FakeDedicatedHost(module=sandbox_mod.ZONE_BY_ID[cfg.zone_id].engine_module)
                host.clients = []
                return dict(host=host, proc=None, log_handle=None, runtime_dir=folder, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(
                zone_id='tar_m02aa', bot_count=0, authoritative_vault=True, galaxy_mode='k1',
            ).clean()
            cluster = SandboxClusterCoordinator(
                root, tpath / 'cluster', cfg, shard_spawner=spawner, async_shard_boot=True,
            )
            try:
                gw = cluster.ensure_shard('tar_m02aa')['daemon']
                aria_rec = dict(gw._new_player_record('Aria'))
                aria_rec.update(
                    last_zone='ebo_m12aa',
                    last_level=5,
                    starter_kit_granted=True,
                    vault_connection='Aria',
                    owner_token='1007',
                    vault_b64='NEW_ASYNC_B64',
                )
                bob_rec = dict(gw._new_player_record('Bob'))
                bob_rec.update(
                    last_zone='tar_m02aa',
                    last_level=5,
                    starter_kit_granted=True,
                    vault_connection='Bob',
                    owner_token='1008',
                    vault_b64='BOB_B64',
                )
                held_rec = dict(gw._new_player_record('HeldP'))
                held_rec.update(
                    last_zone='tar_m02aa',
                    last_level=5,
                    starter_kit_granted=True,
                    vault_connection='HeldP',
                    owner_token='1009',
                    vault_b64='HELDP_B64',
                )
                cluster.cluster_store.save_players(
                    {'Aria': aria_rec, 'Bob': bob_rec, 'HeldP': held_rec},
                    write_vaults=True,
                )
                gw.host.vault_store['Aria'] = dict(name='Aria', token='1007', b64='STALE_V1_B64')
                gw.host.vault_store['Bob'] = dict(name='Bob', token='1008', b64='BOB_B64')
                gw.host.vault_store['HeldP'] = dict(name='HeldP', token='1009', b64='STALE_HELDP')

                aria_gw = {
                    'id': 31,
                    'name': 'Aria',
                    'welcomed': True,
                    'guest': {'id': 200, 'name': 'Aria', 'level': 1, 'credits': 2000, 'position': [10.0, 20.0, 0.0]},
                }
                bob_gw = {
                    'id': 32,
                    'name': 'Bob',
                    'welcomed': True,
                    'guest': {'id': 201, 'name': 'Bob', 'level': 5, 'credits': 2000, 'position': [14.0, 20.0, 0.0]},
                }
                heldp_gw = {
                    'id': 33,
                    'name': 'HeldP',
                    'welcomed': True,
                    'guest': {'id': 202, 'name': 'HeldP', 'level': 5, 'credits': 2000, 'position': [16.0, 20.0, 0.0]},
                }
                gw.host.clients = [aria_gw, bob_gw, heldp_gw]
                cluster.step_all()
                self.assertTrue(admission.service_blocked(gw, 'Aria'))
                self.assertFalse(admission.held(gw, 'Aria'))
                self.assertTrue(admission.held(gw, 'HeldP'))
                self.assertFalse(admission.held(gw, 'Bob'))

                # Major #1: _spawn_victory_chest skips held + service_blocked without crashing, still rewards Bob
                ev = {
                    'event_id': 'ev-r10',
                    'stage': 'commander',
                    'anchor': [20.0, 20.0, 0.0],
                    'participants': {'Aria', 'HeldP', 'Bob'},
                    'claimed': set(),
                    'pack': {'commander_name': 'Sith Warlord', 'raiders': 'raiders'},
                }
                gw.event_mgr.active_event = ev
                gw.event_mgr._spawn_victory_chest(gw, ev, time.monotonic())
                self.assertEqual(ev['stage'], 'chest')
                self.assertEqual(gw.players['Bob']['events_completed'], 1)
                self.assertEqual(cluster.cluster_store.load_player('Bob')['events_completed'], 1)
                self.assertEqual(cluster.cluster_store.load_player('Aria').get('events_completed', 0), 0)
                self.assertNotIn('Aria', gw._dirty_players)
                self.assertEqual(cluster.cluster_store.load_player('HeldP').get('events_completed', 0), 0)

                # Minor #1: KraytHuntManager._finish_kill + mmo_raids.award_* skip held/service_blocked safely
                kmgr = krayt_mod.KraytHuntManager()
                hunt = {
                    'stage': 'active',
                    'krayt_id': 777,
                    'add_ids': [],
                    'layers_left': 1,
                    'frenzy_stacks': 0,
                    'participants': {'Aria', 'HeldP', 'Bob'},
                    'window_ends_at': time.monotonic() + 300.0,
                }
                kmgr.hunt = hunt
                kmgr._finish_kill(gw, hunt, [aria_gw, heldp_gw, bob_gw], time.monotonic())
                self.assertEqual(kmgr.hunts_completed, 1)
                self.assertIsNone(kmgr.hunt)
                self.assertEqual(raids_mod.award_raid_rewards(gw, heldp_gw, 'HeldP', 'fp_enclave'), {})
                self.assertEqual(raids_mod.award_world_boss_rewards(gw, heldp_gw, 'HeldP'), {})
                self.assertEqual(raids_mod.award_krayt_hunt_rewards(gw, heldp_gw, 'HeldP', level=50), {})

                # Minor #2: Direct Comlink & job-board entrypoints refuse held/service_blocked before _ensure_player
                for cid_val, pname_val, row_val in ((31, 'Aria', aria_gw), (33, 'HeldP', heldp_gw)):
                    self.assertFalse(mmo_comlink.open_main_comlink(gw, cid_val, pname_val, row_val))
                    self.assertFalse(mmo_comlink.open_character_menu(gw, cid_val, pname_val, row_val))
                    self.assertFalse(mmo_comlink.open_faction_leads_menu(gw, cid_val, pname_val, row_val))
                    self.assertFalse(mmo_comlink.open_social_menu(gw, cid_val, pname_val, row_val))
                    self.assertFalse(mmo_comlink.open_lieutenant_menu(gw, cid_val, pname_val, row_val))
                    self.assertFalse(mmo_comlink.open_mercenary_menu(gw, cid_val, pname_val, row_val))
                    self.assertFalse(gw._open_job_board_menu(cid_val, pname_val, row_val))
                self.assertTrue(mmo_comlink.open_main_comlink(gw, 32, 'Bob', bob_gw))

                # Minor #3: Bounty formatting methods return safe sync message without _ensure_player
                for pname_val in ('Aria', 'HeldP'):
                    self.assertIn('unavailable', ' '.join(gw.bounty_mgr.format_weekly_lines(gw, pname_val)).lower())
                    self.assertIn('unavailable', gw.bounty_mgr.format_title_summary(gw, pname_val).lower())

                # Minor #4: Case-folded _recently_evicted respected in admission.save_uncontested
                gw._recently_evicted['bob'] = time.monotonic() + 5.0
                self.assertEqual(admission.save_uncontested(gw, [bob_gw]), 0)
                gw._recently_evicted.pop('bob', None)

                # Minor #6: rewards.grant & flashpoint._reward_all_shard_players skip held/service_blocked cleanly
                self.assertIsNone(rewards.claimant(gw, heldp_gw, 'HeldP'))
                self.assertFalse(rewards.grant(gw, heldp_gw, 100, 50, expected='HeldP').confirmed)
                gw.host.commands.clear()
                fpm = flashpoint_mod.FlashpointEncounterManager(gw)
                fpm._reward_all_shard_players(250, 150)
                grant_cmds = [str(c) for c in gw.host.commands if str(c).startswith('coopsandbox grant ')]
                self.assertTrue(any(c.startswith('coopsandbox grant 32 ') for c in grant_cmds))
                self.assertFalse(any(c.startswith('coopsandbox grant 31 ') or c.startswith('coopsandbox grant 33 ') for c in grant_cmds))

                # Minor #5: _evict_player force-despawns active mercs even while service_blocked was active
                gw.merc_mgr.active_mercs[901] = {'id': 901, 'owner': 'Aria', 'name': 'Test Merc', 'role': 'tank'}
                gw._evict_player('Aria', transferring=True)
                self.assertEqual(gw.merc_mgr.active_mercs, {})
                self.assertFalse(admission.service_blocked(gw, 'Aria'))
            finally:
                boot_gate.set()
                cluster._udp_mux = None
                cluster.shutdown()


if __name__ == '__main__':
    unittest.main()
