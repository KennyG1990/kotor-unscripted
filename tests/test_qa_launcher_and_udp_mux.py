"""Regression & isolation tests for ClusterUdpMux multi-client same-IP routing and Launcher server lifecycle."""
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kotor_player2 import engine as eng_mod  # noqa: E402
from kotor_player2 import launcher_app  # noqa: E402
from kotor_player2 import sandbox_cluster  # noqa: E402
from tools import sandbox_client  # noqa: E402


class TestClusterUdpMuxAndLauncherQA(unittest.TestCase):
    def test_udp_mux_preserves_redirect_and_same_ip_peer_on_transfer(self):
        shard1 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        shard2 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        shard1.bind(('127.0.0.1', 0))
        shard2.bind(('127.0.0.1', 0))
        shard1.settimeout(2.0)
        shard2.settimeout(2.0)
        s1_port = int(shard1.getsockname()[1])
        s2_port = int(shard2.getsockname()[1])
        front_port = eng_mod.available_port(socket.SOCK_DGRAM)

        mux = sandbox_cluster.ClusterUdpMux('127.0.0.1', front_port, s1_port, idle_timeout_sec=30.0)
        c_a = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        c_b = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        c_a_new = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        c_cancel = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        for sock in (c_a, c_b, c_a_new, c_cancel):
            sock.bind(('127.0.0.1', 0))
            sock.settimeout(2.0)

        try:
            # Both Player A and Player B connect from 127.0.0.1 -> default backend shard1
            c_a.sendto(b'hello-a', ('127.0.0.1', front_port))
            c_b.sendto(b'hello-b', ('127.0.0.1', front_port))
            seen1 = {}
            for _ in range(2):
                pkt, proxy_addr = shard1.recvfrom(1024)
                seen1[pkt] = proxy_addr
            self.assertIn(b'hello-a', seen1)
            self.assertIn(b'hello-b', seen1)
            proxy_a = seen1[b'hello-a']
            proxy_b = seen1[b'hello-b']

            # Resolve exact client (ip, port) for Player A from shard1's view
            old_a_addr = mux.resolve_client_addr(f'127.0.0.1:{proxy_a[1]}')
            self.assertEqual(old_a_addr, ('127.0.0.1', int(c_a.getsockname()[1])))
            self.assertEqual(mux.resolve_client_ip(f'127.0.0.1:{proxy_a[1]}'), '127.0.0.1')

            # Queue transfer for Player A onto shard2 BEFORE sending NoticeKind::Redirect
            mux.reserve_transfer('127.0.0.1', s2_port, ttl_sec=10.0, old_client_addr=old_a_addr)

            # 1) Positive check: shard1 MUST still deliver NoticeKind::Redirect to Player A over old_a_addr!
            shard1.sendto(b'redirect:shard2', proxy_a)
            redir_pkt, _ = c_a.recvfrom(1024)
            self.assertEqual(redir_pkt, b'redirect:shard2')

            # 2) Same-IP peer (Player B) MUST NOT be evicted or hijacked to shard2!
            c_b.sendto(b'still-on-taris', ('127.0.0.1', front_port))
            pkt_b, reply_proxy_b = shard1.recvfrom(1024)
            self.assertEqual(pkt_b, b'still-on-taris')
            shard1.sendto(b'taris-ack', reply_proxy_b)
            ack_b, _ = c_b.recvfrom(1024)
            self.assertEqual(ack_b, b'taris-ack')

            # 3) Player A opens a brand-new ENet ephemeral UDP port after receiving Redirect -> routes to shard2!
            c_a_new.sendto(b'arrived-korriban', ('127.0.0.1', front_port))
            pkt_a2, proxy_a2 = shard2.recvfrom(1024)
            self.assertEqual(pkt_a2, b'arrived-korriban')
            shard2.sendto(b'welcome-korriban', proxy_a2)
            ack_a2, _ = c_a_new.recvfrom(1024)
            self.assertEqual(ack_a2, b'welcome-korriban')

            # Player B STILL communicates seamlessly with shard1 after Player A arrived on shard2!
            c_b.sendto(b'taris-round2', ('127.0.0.1', front_port))
            pkt_b2, _ = shard1.recvfrom(1024)
            self.assertEqual(pkt_b2, b'taris-round2')

            # 4) Negative path: cancel_transfer clears unconsumed reservation back to default backend shard1
            mux.reserve_transfer('127.0.0.1', s2_port, ttl_sec=10.0, old_client_addr=c_b.getsockname())
            mux.cancel_transfer('127.0.0.1', s2_port, old_client_addr=c_b.getsockname())
            c_cancel.sendto(b'new-login-gateway', ('127.0.0.1', front_port))
            pkt_gw, _ = shard1.recvfrom(1024)
            self.assertEqual(pkt_gw, b'new-login-gateway')
        finally:
            mux.stop()
            for sock in (shard1, shard2, c_a, c_b, c_a_new, c_cancel):
                try:
                    sock.close()
                except OSError:
                    pass

    def test_launcher_isolated_server_dir_and_client_flags(self):
        with tempfile.TemporaryDirectory() as td:
            isolated_dir = Path(td) / 'isolated-server'
            captured = {}

            class FakeProc:
                pid = 42424

                def poll(self):
                    return None

                def wait(self, timeout=None):
                    captured['signalled'] = (isolated_dir / captured['signal']).is_file()
                    return 0

                def terminate(self):
                    pass

                def kill(self):
                    pass

            def fake_spawner(cmd, cfg_path):
                captured['cmd'] = list(cmd)
                captured['cfg_path'] = Path(cfg_path)
                return FakeProc()

            state = launcher_app.LauncherState(
                Path(td),
                server_spawner=fake_spawner,
                sandbox_server_dir=isolated_dir,
                sandbox_loopback_only=True,
            )
            state._require_core_install = lambda galaxy_mode='k1': None
            res = state.start_sandbox_server(dict(port=27444, zone_id='tar_m02aa', galaxy_mode='combined', single_port_mux=True))
            self.assertTrue(res['ok'])
            self.assertEqual(captured['cfg_path'].parent, isolated_dir.resolve())
            self.assertIn('--state-dir', captured['cmd'])
            self.assertIn(str(isolated_dir.resolve()), captured['cmd'])
            self.assertIn('--loopback-only', captured['cmd'])
            captured['signal'] = captured['cmd'][captured['cmd'].index('--launcher-guard') + 1]
            stop_res = state.stop_sandbox_server()
            self.assertTrue(stop_res['ok'])
            self.assertTrue(captured['signalled'])
            self.assertFalse((isolated_dir / 'stop-server').exists())

        args = sandbox_client.build_client_args(
            'engine.exe',
            'test-install',
            'Tester',
            '127.0.0.1:27444',
            visible=False,
            galaxy_mode='combined',
        )
        self.assertIn('--coop-no-pause', args)
        self.assertIn('--coop-no-story', args)

    def test_launcher_ui_start_button_syncs_in_finally(self):
        html_text = (ROOT / 'kotor_player2' / 'launcher_ui.html').read_text(encoding='utf-8')
        start_idx = html_text.index('async function startSandboxServer()')
        end_idx = html_text.index('async function stopSandboxServer()')
        fn_body = html_text[start_idx:end_idx]
        self.assertIn('_syncServerActionButtons(curSrv)', fn_body)
        self.assertNotIn('finally {\n    btn.disabled = false;', fn_body)

    def test_udp_mux_concurrent_same_ip_nonce_out_of_order_and_spoof_rejection(self):
        shard_korr = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        shard_dant = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        shard_gw = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        for s in (shard_korr, shard_dant, shard_gw):
            s.bind(('127.0.0.1', 0))
            s.settimeout(2.0)
        korr_port = int(shard_korr.getsockname()[1])
        dant_port = int(shard_dant.getsockname()[1])
        gw_port = int(shard_gw.getsockname()[1])
        front_port = eng_mod.available_port(socket.SOCK_DGRAM)

        mux = sandbox_cluster.ClusterUdpMux('127.0.0.1', front_port, gw_port, idle_timeout_sec=30.0)
        c_korr = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        c_dant = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        c_spoof = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        for s in (c_korr, c_dant, c_spoof):
            s.bind(('127.0.0.1', 0))
            s.settimeout(2.0)

        try:
            # Player A & Player B share 127.0.0.1 and concurrently reserve transfers to korr_m33aa & danm13
            nonce_korr = mux.reserve_transfer('127.0.0.1', korr_port, ttl_sec=10.0)
            nonce_dant = mux.reserve_transfer('127.0.0.1', dant_port, ttl_sec=10.0)
            self.assertEqual(len(nonce_korr), 16)
            self.assertNotEqual(nonce_korr, nonce_dant)

            # Negative spoof checks: wrong nonce + wrong IP + expired nonce MUST be dropped without opening sockets
            bad_pkt = sandbox_cluster.MUX_ROUTE_MAGIC + b'\xde\xad\xbe\xef\xca\xfe\xba\xbe' + b'spoof'
            c_spoof.sendto(bad_pkt, ('127.0.0.1', front_port))
            nonce_wrong_ip = mux.reserve_transfer('10.20.30.40', dant_port, ttl_sec=10.0)
            c_spoof.sendto(
                sandbox_cluster.MUX_ROUTE_MAGIC + bytes.fromhex(nonce_wrong_ip) + b'wrong-ip',
                ('127.0.0.1', front_port),
            )
            deadline = time.monotonic() + 1.0
            while time.monotonic() < deadline and mux.transfer_mismatches < 2:
                time.sleep(0.02)
            self.assertGreaterEqual(mux.transfer_mismatches, 2)
            self.assertGreaterEqual(mux.packets_dropped, 2)

            # Out-of-order arrival: Player B (danm13) arrives BEFORE Player A (korr_m33aa) -> 100% isolated!
            c_dant.sendto(
                sandbox_cluster.MUX_ROUTE_MAGIC + bytes.fromhex(nonce_dant) + b'hello-dantooine',
                ('127.0.0.1', front_port),
            )
            pkt_d, _ = shard_dant.recvfrom(1024)
            self.assertEqual(pkt_d, b'hello-dantooine')

            c_korr.sendto(
                sandbox_cluster.MUX_ROUTE_MAGIC + bytes.fromhex(nonce_korr) + b'hello-korriban',
                ('127.0.0.1', front_port),
            )
            pkt_k, _ = shard_korr.recvfrom(1024)
            self.assertEqual(pkt_k, b'hello-korriban')

            self.assertEqual(mux.transfer_matches, 2)
            self.assertTrue(mux.transfer_claimed(nonce_korr))
            self.assertTrue(mux.transfer_claimed(nonce_dant))
        finally:
            mux.stop()
            for s in (shard_korr, shard_dant, shard_gw, c_korr, c_dant, c_spoof):
                try:
                    s.close()
                except OSError:
                    pass


if __name__ == '__main__':
    unittest.main()
