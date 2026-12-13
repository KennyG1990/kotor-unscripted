"""Adversarial stress & exploit regression tests for MMO economy, bank locks, trade, guild state, ClusterUdpMux, and RCON."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from kotor_player2 import (  # noqa: E402
    mmo_comlink as comlink_mod,
    mmo_economy as econ_mod,
    mmo_social as social_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
from test_launcher_server import _make_fake_mod_root  # noqa: E402
from test_mmo_economy_and_comlink import _EconomyFakeHost  # noqa: E402
from test_sandbox_server import FakeDedicatedHost  # noqa: E402


class MmoAdversarialStressTests(unittest.TestCase):
    def _make_daemon(self, tmpdir: Path, *, zone_id: str = 'tar_m02aa', vendor_mult: float = 1.0):
        host = _EconomyFakeHost()
        host.register_player('Revan', 1, credits=50000, level=15)
        host.register_player('Bastila', 2, credits=50000, level=15)
        cfg = sbx_srv.SandboxServerConfig(
            zone_id=zone_id,
            server_name='StressShard',
            galaxy_mode='combined',
            vendor_price_multiplier=vendor_mult,
            bot_count=0,
        ).clean()
        daemon = sbx_srv.SandboxServerDaemon(ROOT, host, tmpdir, cfg, seed=11)
        daemon._say = lambda txt: host.say_log.append(txt)
        daemon._say_to_player = lambda _p, _g, txt: host.say_log.append(txt)
        return host, daemon

    def test_kolto_crate_cannot_print_credits_at_default_or_discounted_multipliers(self):
        for zone_id in ('tar_m02aa', '401dxn'):
            for mult in (1.0, 0.25):
                with tempfile.TemporaryDirectory() as td:
                    host, daemon = self._make_daemon(Path(td), zone_id=zone_id, vendor_mult=mult)
                    g1 = host.clients[0]
                    start_cr = 1000
                    host.wallets['Revan'] = start_cr
                    g1['guest']['credits'] = start_cr
                    host.bags['Revan'] = []

                    self.assertTrue(daemon._buy_kolto_crystal('Revan', g1))
                    # Sell every item dropped by Kolto Supply Crate back to the vendor
                    unequipped = [it for it in list(host.bags['Revan']) if not it.get('equipped')]
                    self.assertEqual(len(unequipped), 2)
                    for it in unequipped:
                        ok, msg = econ_mod.sell_item(daemon, g1, 'Revan', it['resref'], 1)
                        self.assertTrue(ok, msg)

                    self.assertLess(
                        host.wallets['Revan'],
                        start_cr,
                        f'Kolto Supply Crate infinite credit exploit in {zone_id} @ {mult}x: {start_cr} -> {host.wallets["Revan"]}',
                    )

    def test_discounted_vendor_never_allows_buy_sell_arbitrage_and_comlink_matches_price(self):
        for mult in (0.25, 0.40, 0.75, 1.0, 1.25, 2.5, 5.0):
            for zone_id, cat in (('tar_m02aa', econ_mod.K1_CATALOG), ('401dxn', econ_mod.K2_CATALOG)):
                gid = 'k2' if zone_id == '401dxn' else 'k1'
                for spec in cat:
                    buy_p = econ_mod.buy_price_for(spec, price_multiplier=mult)
                    sell_p = econ_mod.sell_value_for(spec.resref, game_id=gid, price_multiplier=mult)
                    self.assertLess(
                        sell_p,
                        buy_p,
                        f'Arbitrage detected for {spec.resref} ({gid}) @ {mult}x: buy={buy_p} sell={sell_p}',
                    )

            with tempfile.TemporaryDirectory() as td:
                host, daemon = self._make_daemon(Path(td), zone_id='tar_m02aa', vendor_mult=mult)
                g1 = host.clients[0]
                start_cr = 50000
                host.wallets['Revan'] = start_cr
                comlink_mod.open_shop_tier_menu(daemon, 1, 'Revan', g1, 1, page=0)
                menu_spec = host.menus[-1][1]
                expected_medpac = econ_mod.buy_price_for(econ_mod.K1_CATALOG[0], price_multiplier=mult)
                self.assertIn(f'({expected_medpac}cr', menu_spec['rows'][0])

                # Buy & immediately sell back all Tier 1..4 items; wallet must always strictly drop
                for code in ('medpac', 'vibro', 'medarmor', 'lightsaber', 'bluecrystal'):
                    before = host.wallets['Revan']
                    ok, msg = econ_mod.buy_item(daemon, g1, 'Revan', code, 1)
                    self.assertTrue(ok, msg)
                    ok, msg = econ_mod.sell_item(daemon, g1, 'Revan', code, 1)
                    self.assertTrue(ok, msg)
                    self.assertLess(host.wallets['Revan'], before, f'{code} @ {mult}x')

    def test_bank_withdraw_concurrent_threads_and_grant_failure_rollback(self):
        with tempfile.TemporaryDirectory() as td:
            tpath = Path(td)
            shared_lock = threading.RLock()
            grant_lock = threading.Lock()

            class _ThreadSafeEconomyHost(_EconomyFakeHost):
                def json(self, what):
                    with grant_lock:
                        return super().json(what)

            host = _ThreadSafeEconomyHost()
            host.register_player('Revan', 1, credits=2000, level=15)
            cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', galaxy_mode='combined', bot_count=0).clean()
            daemon = sbx_srv.SandboxServerDaemon(
                ROOT, host, tpath, cfg, seed=11, shared_players_lock=shared_lock,
            )
            g1 = host.clients[0]
            ok, msg = econ_mod.bank_deposit(daemon, g1, 'Revan', '1000')
            self.assertTrue(ok, msg)
            self.assertEqual(host.wallets['Revan'], 1000)

            start_gate = threading.Barrier(12)

            def worker():
                start_gate.wait(timeout=5.0)
                return econ_mod.bank_withdraw(daemon, g1, 'Revan', '500')

            with ThreadPoolExecutor(max_workers=12) as pool:
                outcomes = list(pool.map(lambda _: worker(), range(12)))

            success_count = sum(1 for ok_res, _ in outcomes if ok_res)
            self.assertEqual(success_count, 2)
            self.assertEqual(host.wallets['Revan'], 2000)
            self.assertEqual(daemon._ensure_player('Revan', refresh_from_disk=True)['bank_credits'], 0)

            # Negative: explicit grant refusal during withdraw leaves vault credits & items 100% intact
            self.assertTrue(econ_mod.bank_deposit(daemon, g1, 'Revan', '500')[0])
            self.assertTrue(econ_mod.buy_item(daemon, g1, 'Revan', 'medpac', 1)[0])
            self.assertTrue(econ_mod.bank_deposit(daemon, g1, 'Revan', 'medpac', 1)[0])
            host.fail_next_grant_credits = True
            ok, _ = econ_mod.bank_withdraw(daemon, g1, 'Revan', '500')
            self.assertFalse(ok)
            self.assertEqual(daemon._ensure_player('Revan', refresh_from_disk=True)['bank_credits'], 500)

            host.skip_grant_resrefs.add('g_i_medeqpmnt01')
            ok, _ = econ_mod.bank_withdraw(daemon, g1, 'Revan', 'medpac', 1)
            self.assertFalse(ok)
            items_after = daemon._ensure_player('Revan', refresh_from_disk=True)['bank_items']
            self.assertEqual(len(items_after), 1)
            self.assertEqual(items_after[0]['resref'], 'g_i_medeqpmnt01')

    def test_trade_cumulative_qty_cap_and_stress_rollback(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td))
            g1, g2 = host.clients[0], host.clients[1]
            self.assertTrue(econ_mod.buy_item(daemon, g1, 'Revan', 'medpac', 20)[0])
            self.assertTrue(econ_mod.buy_item(daemon, g1, 'Revan', 'medpac', 10)[0])
            start_r_cr = host.wallets['Revan']
            start_b_cr = host.wallets['Bastila']
            start_r_bags = len(host.bags['Revan'])

            self.assertTrue(daemon.trade_mgr.open_trade('Revan', 'Bastila')[0])
            self.assertTrue(daemon.trade_mgr.add_item(daemon, g1, 'Revan', 'medpac', 15)[0])
            # Adding another 15 exceeds MAX_TRADE_QTY=20 cumulatively
            ok, msg = daemon.trade_mgr.add_item(daemon, g1, 'Revan', 'medpac', 15)
            self.assertFalse(ok)
            self.assertIn('cannot offer more than', msg)

            online = {'revan': g1, 'bastila': g2}
            self.assertTrue(daemon.trade_mgr.set_credits(daemon, g2, 'Bastila', 250)[0])
            self.assertTrue(daemon.trade_mgr.confirm(daemon, 'Revan', online)[0])
            host.fail_next_grant_items = True
            ok, msg = daemon.trade_mgr.confirm(daemon, 'Bastila', online)
            self.assertFalse(ok)
            self.assertIn('ROLLED BACK', msg)
            self.assertEqual(host.wallets['Revan'], start_r_cr)
            self.assertEqual(host.wallets['Bastila'], start_b_cr)
            self.assertEqual(len(host.bags['Revan']), start_r_bags)

    def test_guild_disband_prunes_stale_invites_kick_clears_tag_and_thread_stress(self):
        with tempfile.TemporaryDirectory() as td:
            tpath = Path(td)
            host, daemon = self._make_daemon(tpath)
            gm = daemon.guild_mgr

            # Blank / whitespace target invite rejected
            self.assertTrue(gm.create('Revan', 'ORDO', 'Clan Ordo')[0])
            ok, msg = gm.invite('Revan', '   ')
            self.assertFalse(ok)
            self.assertIn('specify a player name', msg.lower())

            # Stale invite is pruned if founder disbands guild and someone else reuses the tag
            self.assertTrue(gm.invite('Revan', 'Mission')[0])
            self.assertTrue(gm.leave('Revan')[0])
            self.assertTrue(gm.create('Canderous', 'ORDO', 'New Ordo')[0])
            ok, msg = gm.accept('Mission')
            self.assertFalse(ok)
            self.assertIn('no pending guild invitation', msg.lower())

            # Guild kick clears persisted guild_tag even when target already had guild_tag stored
            daemon._handle_guild_command('Canderous', host.clients[0], 'invite Bastila', host.clients)
            daemon._handle_guild_command('Bastila', host.clients[1], 'accept', host.clients)
            self.assertEqual(daemon._ensure_player('Bastila', refresh_from_disk=True)['guild_tag'], 'ORDO')
            daemon._handle_guild_command('Canderous', host.clients[0], 'kick Bastila', host.clients)
            self.assertEqual(daemon._ensure_player('Bastila', refresh_from_disk=True)['guild_tag'], '')
            self.assertTrue(gm.leave('Canderous')[0])

            # 8-thread create/invite/accept/leave concurrency stress: no corrupt JSON or duplicate membership
            def churn(idx: int):
                pname = f'Runner{idx}'
                gm.create(pname, f'G{idx}', f'Guild {idx}')
                gm.invite(pname, f'Runner{(idx + 1) % 8}')
                gm.accept(f'Runner{(idx + 7) % 8}')
                gm.leave(pname)

            with ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(churn, range(8)))

            gm._load()
            seen_members: set[str] = set()
            for tag, grecord in gm.guilds.items():
                for m in grecord.get('members', ()):
                    self.assertNotIn(m.lower(), seen_members, f'Duplicate guild member {m} in {tag}')
                    seen_members.add(m.lower())

    def test_cluster_udp_mux_resists_single_ip_port_flood(self):
        # Measure IP cap enforcement cleanly across unique UDP source ports
        front_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        front_sock.bind(('127.0.0.1', 0))
        front_port = front_sock.getsockname()[1]
        front_sock.close()

        backend_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        backend_sock.bind(('127.0.0.1', 0))
        backend_sock.setblocking(False)
        backend_port = backend_sock.getsockname()[1]

        mux = sbx_clu.ClusterUdpMux(
            '127.0.0.1', front_port, backend_port, max_sessions=16, max_sessions_per_ip=4, max_pps_per_ip=2000,
        )
        try:
            # Simulate 25 distinct source ports from IP A directly into _route_for_client
            flood_socks = []
            for port_i in range(40000, 40025):
                res = mux._route_for_client(('10.20.30.40', port_i))
                if res is not None:
                    flood_socks.append(res)
            self.assertEqual(len(flood_socks), 4)

            # IP B must still connect cleanly and forward real UDP traffic end-to-end
            legit = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            legit.bind(('127.0.0.1', 0))
            legit.sendto(b'HELLO_MUX', ('127.0.0.1', front_port))
            deadline = time.monotonic() + 2.0
            got = None
            while time.monotonic() < deadline:
                try:
                    got, _ = backend_sock.recvfrom(1024)
                    break
                except BlockingIOError:
                    time.sleep(0.02)
            legit.close()
            self.assertEqual(got, b'HELLO_MUX')
        finally:
            mux.stop()
            backend_sock.close()

    def test_rcon_set_preserves_non_gateway_shard_identity_and_rejects_nan_inf(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            state_dir = Path(tmp) / 'state'

            def spawner(shard_cfg, shard_dir):
                return {'host': FakeDedicatedHost(), 'proc': None, 'log_handle': None}

            cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', port=29100, bot_count=0).clean()
            cluster = sbx_clu.SandboxClusterCoordinator(
                root, state_dir, cfg, shard_spawner=spawner, loopback_only=True, isolated_runtime=True,
            )
            cluster.ensure_shard('tar_m02aa')
            cluster.ensure_shard('korr_m36aa')
            try:
                korr_daemon = cluster.shards['korr_m36aa']['daemon']
                orig_zone = korr_daemon.config.zone_id
                orig_port = korr_daemon.config.port
                orig_slot = korr_daemon.config.save_slot
                self.assertEqual(orig_zone, 'korr_m36aa')

                res = cluster.execute_rcon('set xp_multiplier 2.5')
                self.assertTrue(res['ok'])
                self.assertEqual(cluster.config.xp_multiplier, 2.5)
                self.assertEqual(korr_daemon.config.xp_multiplier, 2.5)
                # Critical invariant: non-gateway shard keeps its own identity!
                self.assertEqual(korr_daemon.config.zone_id, orig_zone)
                self.assertEqual(korr_daemon.config.port, orig_port)
                self.assertEqual(korr_daemon.config.save_slot, orig_slot)

                # Negative: NaN / Inf values must raise cleanly without mutating config
                for bad_cmd in ('set xp_multiplier nan', 'set xp_multiplier inf', 'set bot_count inf'):
                    with self.assertRaises(ValueError):
                        cluster.execute_rcon(bad_cmd)
                self.assertEqual(cluster.config.xp_multiplier, 2.5)
            finally:
                cluster.shutdown()


if __name__ == '__main__':
    unittest.main()
