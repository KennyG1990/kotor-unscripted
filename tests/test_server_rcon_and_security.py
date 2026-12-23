"""Security, RCON CLI, Health Watchdog, ClusterUdpMux, Safe UPnP, and GitHub Updater tests."""
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from kotor_player2 import (  # noqa: E402
    github_updater,
    launcher_app,
    network_access,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
from test_launcher_server import _make_fake_kotor, _make_fake_mod_root  # noqa: E402
from test_sandbox_server import FakeDedicatedHost  # noqa: E402


class SecurityHardeningTests(unittest.TestCase):
    def test_host_header_csrf_and_content_type_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            state = launcher_app.LauncherState(root, local_rcon_fn=lambda cmd: dict(ok=True, output_text='ok'))
            srv = launcher_app.make_launcher_server(state, port=0)
            port = srv.server_port
            t = threading.Thread(target=srv.serve_forever, kwargs=dict(poll_interval=0.05), daemon=True)
            t.start()
            base = f'http://127.0.0.1:{port}'
            try:
                # 1. Served HTML embeds the dynamic X-Launcher-Token CSRF meta tag
                html = urlopen(base + '/').read().decode('utf-8')
                self.assertIn(f'<meta name="launcher-csrf" content="{state.csrf_token}">', html)

                # 2. Negative: DNS rebinding Host header rejected on both GET and POST with 403
                with self.assertRaises(HTTPError) as g_err:
                    urlopen(Request(base + '/api/state', headers={'Host': 'evil.attacker.com:8080'}))
                self.assertEqual(g_err.exception.code, 403)

                with self.assertRaises(HTTPError) as p_err:
                    urlopen(Request(base + '/api/sandbox/rcon', data=b'{"command":"status"}',
                                    headers={'Host': 'evil.attacker.com', 'Content-Type': 'application/json'},
                                    method='POST'))
                self.assertEqual(p_err.exception.code, 403)

                # 3. Negative: Cross-origin browser POST or missing/wrong X-Launcher-Token rejected with 403
                with self.assertRaises(HTTPError) as o_err:
                    urlopen(Request(base + '/api/sandbox/rcon', data=b'{"command":"status"}',
                                    headers={'Origin': 'https://attacker.example',
                                             'Content-Type': 'application/json',
                                             'X-Launcher-Token': state.csrf_token},
                                    method='POST'))
                self.assertEqual(o_err.exception.code, 403)

                with self.assertRaises(HTTPError) as t_err:
                    urlopen(Request(base + '/api/sandbox/rcon', data=b'{"command":"status"}',
                                    headers={'Origin': base, 'Content-Type': 'application/json'},
                                    method='POST'))
                self.assertEqual(t_err.exception.code, 403)

                with self.assertRaises(HTTPError) as c_err:
                    urlopen(Request(base + '/api/sandbox/rcon', data=b'command=status',
                                    headers={'Content-Type': 'text/plain'},
                                    method='POST'))
                self.assertEqual(c_err.exception.code, 403)

                # 4. Positive: Valid same-origin + X-Launcher-Token passes
                res = json.loads(urlopen(Request(
                    base + '/api/sandbox/rcon',
                    data=b'{"command":"status"}',
                    headers={'Origin': base, 'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token},
                    method='POST',
                )).read())
                self.assertTrue(res['ok'])
            finally:
                srv.shutdown()
                srv.server_close()

    def test_upnp_ssrf_xxe_and_one_click_lease_cleanup(self):
        # SSRF guard blocks loopback, metadata (169.254.169.254), and public IPs
        self.assertTrue(network_access.is_rfc1918_private_ip('192.168.1.1'))
        self.assertTrue(network_access.is_rfc1918_private_ip('10.0.0.1'))
        self.assertTrue(network_access.is_rfc1918_private_ip('172.16.4.1'))
        self.assertFalse(network_access.is_rfc1918_private_ip('169.254.169.254'))
        self.assertFalse(network_access.is_rfc1918_private_ip('127.0.0.1'))
        self.assertFalse(network_access.is_rfc1918_private_ip('8.8.8.8'))

        # Negative: SSRF router location rejected
        ssrf_mapper = network_access.UpnpPortMapper(
            ssdp_fn=lambda st, to: ['http://169.254.169.254/latest/meta-data/'],
            http_fn=lambda *a, **kw: (200, '<root/>'),
        )
        with self.assertRaises(ValueError):
            ssrf_mapper.discover_gateway()

        # Negative: XXE DTD/ENTITY payload rejected before XML parse
        xxe_mapper = network_access.UpnpPortMapper(
            ssdp_fn=lambda st, to: ['http://192.168.1.1:5000/rootDesc.xml'],
            http_fn=lambda *a, **kw: (200, '<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///c:/windows/win.ini">]><root/>'),
        )
        with self.assertRaises(ValueError):
            xxe_mapper.discover_gateway()

        # Positive: Clean mock IGD router maps strictly UDP port 27016 with finite lease and revokes on disable
        soap_calls = []
        desc_xml = (
            '<root><device><serviceList><service>'
            '<serviceType>urn:schemas-upnp-org:service:WANIPConnection:1</serviceType>'
            '<controlURL>/ctl/IPConn</controlURL>'
            '</service></serviceList></device></root>'
        )

        def fake_http(url, *, method='GET', body=None, headers=None, timeout=3.0):
            if method == 'GET':
                return 200, desc_xml
            soap_action = (headers or {}).get('SOAPACTION', '')
            soap_calls.append((url, soap_action, (body or b'').decode('utf-8')))
            if 'GetExternalIPAddress' in soap_action:
                return 200, '<u:GetExternalIPAddressResponse><NewExternalIPAddress>203.0.113.42</NewExternalIPAddress></u:GetExternalIPAddressResponse>'
            return 200, '<u:Response/>'

        mapper = network_access.UpnpPortMapper(
            ssdp_fn=lambda st, to: ['http://192.168.1.1:5000/rootDesc.xml'],
            http_fn=fake_http,
        )
        mgr = network_access.NetworkAccessManager(
            mapper=mapper,
            firewall_runner=lambda op, p, cmd: True,
            lan_ip_fn=lambda: '192.168.1.77',
            register_atexit=False,
        )
        opened = mgr.enable_one_click_access(27016, open_upnp=True, open_firewall=False)
        self.assertTrue(opened['ok'])
        self.assertTrue(opened['upnp_active'])
        self.assertEqual(opened['external_ip'], '203.0.113.42')
        self.assertEqual(opened['external_ip_masked'], '203.0.***.***')
        self.assertTrue(any('<NewProtocol>UDP</NewProtocol>' in b and '<NewLeaseDuration>3600</NewLeaseDuration>' in b for _, _, b in soap_calls))

        closed = mgr.disable_access(27016)
        self.assertFalse(closed['upnp_active'])
        self.assertTrue(any('DeletePortMapping' in act and '<NewExternalPort>27016</NewExternalPort>' in b for _, act, b in soap_calls))

    def test_udp_mux_packet_filter_and_real_client_ip_resolution(self):
        front_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        front_sock.bind(('127.0.0.1', 0))
        front_port = front_sock.getsockname()[1]
        front_sock.close()

        backend_a = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        backend_a.bind(('127.0.0.1', 0))
        backend_a.settimeout(2.0)
        port_a = backend_a.getsockname()[1]

        backend_b = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        backend_b.bind(('127.0.0.1', 0))
        backend_b.settimeout(2.0)
        port_b = backend_b.getsockname()[1]

        mux = sbx_clu.ClusterUdpMux('127.0.0.1', front_port, port_a, max_pps_per_ip=200)
        cli = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        cli.settimeout(2.0)
        cli_redirected = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        cli_redirected.settimeout(2.0)
        try:
            # Oversized (>2048B) packet dropped cleanly without crashing mux
            cli.sendto(b'X' * 2500, ('127.0.0.1', front_port))
            time.sleep(0.1)
            self.assertGreaterEqual(mux.packets_dropped, 1)

            # Normal packet forwards to default backend A and resolves real client IP from proxy port
            cli.sendto(b'HELLO_A', ('127.0.0.1', front_port))
            pkt, proxy_addr = backend_a.recvfrom(1024)
            self.assertEqual(pkt, b'HELLO_A')
            resolved = mux.resolve_client_ip(f'127.0.0.1:{proxy_addr[1]}')
            self.assertEqual(resolved, '127.0.0.1')
            old_caddr = mux.resolve_client_addr(f'127.0.0.1:{proxy_addr[1]}')

            # Reserve transfer -> backend A can STILL deliver redirect to cli, then fresh ENet socket hits backend B
            mux.reserve_transfer(resolved, port_b, old_client_addr=old_caddr)
            backend_a.sendto(b'REDIRECT_B', proxy_addr)
            redir_pkt, _ = cli.recvfrom(1024)
            self.assertEqual(redir_pkt, b'REDIRECT_B')

            cli_redirected.sendto(b'HELLO_B', ('127.0.0.1', front_port))
            pkt_b, _ = backend_b.recvfrom(1024)
            self.assertEqual(pkt_b, b'HELLO_B')
        finally:
            cli.close()
            cli_redirected.close()
            backend_a.close()
            backend_b.close()
            mux.stop()


class RconHealthAndGithubUpdateTests(unittest.TestCase):
    def _init_git_repo_with_bare_remote(self, base: Path):
        bare = base / 'remote.git'
        work = base / 'local'
        seed = base / 'seed'
        subprocess.run(['git', 'init', '--bare', str(bare)], check=True, capture_output=True)
        subprocess.run(['git', 'clone', str(bare), str(seed)], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(seed), 'checkout', '-b', 'self-directed-build'], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(seed), 'config', 'user.email', 'test@example.com'], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(seed), 'config', 'user.name', 'Test'], check=True, capture_output=True)
        (seed / 'version.txt').write_text('v1\n', encoding='utf-8')
        subprocess.run(['git', '-C', str(seed), 'add', 'version.txt'], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(seed), 'commit', '-m', 'init v1'], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(seed), 'push', '-u', 'origin', 'self-directed-build'], check=True, capture_output=True)
        subprocess.run(['git', 'clone', '-b', 'self-directed-build', str(bare), str(work)], check=True, capture_output=True)
        return bare, seed, work

    def test_rcon_server_auth_npcs_health_and_rolling_restart(self):
        with tempfile.TemporaryDirectory() as td:
            mod_root = _make_fake_mod_root(Path(td))
            hosts = []

            def spawner(shard_cfg, shard_dir):
                h = FakeDedicatedHost(module=sbx_clu._module_for_zone(shard_cfg.zone_id))
                h.clients = [
                    dict(id=11, name='Vader', address='192.168.1.99:55123', pingMs=14, acks=90, resends=1,
                         commandsAccepted=40, commandsRejected=0, violations=0,
                         guest=dict(id=211, name='Vader', level=8, xp=28000, credits=500, hp=95, position=[12.0, 14.0, 0.0]))
                ]
                hosts.append(h)
                return dict(proc=None, host=h, log_handle=None, runtime_dir=shard_dir, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', server_name='ArmaOpsTest', port=29680, single_port_mux=False, bot_count=0).clean()
            cluster = sbx_clu.SandboxClusterCoordinator(mod_root, mod_root / 'cluster', cfg, shard_spawner=spawner, loopback_only=True)
            stop_bg = threading.Event()

            def pump():
                while not stop_bg.is_set():
                    cluster.step_all()
                    cluster.wait_next_tick(0.05)

            pump_thread = None
            try:
                rcon_info = cluster.start_rcon_server()
                cluster.boot_gateway()
                pump_thread = threading.Thread(target=pump, daemon=True)
                pump_thread.start()

                url = f"http://127.0.0.1:{rcon_info['port']}/rcon"
                # Negative: bad X-Rcon-Token rejected with 403
                with self.assertRaises(HTTPError) as auth_err:
                    urlopen(Request(url, data=b'{"command":"status"}',
                                    headers={'Content-Type': 'application/json', 'X-Rcon-Token': 'wrong'},
                                    method='POST'))
                self.assertEqual(auth_err.exception.code, 403)

                def rcon(cmd):
                    return json.loads(urlopen(Request(
                        url,
                        data=json.dumps(dict(command=cmd)).encode('utf-8'),
                        headers={'Content-Type': 'application/json', 'X-Rcon-Token': rcon_info['token']},
                        method='POST',
                    )).read())

                st = rcon('status')
                self.assertTrue(st['ok'])
                self.assertIn('Memory:', st['output_text'])
                self.assertGreater(float(st['data']['total_rss_mb']), 0.0)

                npcs = rcon('npcs')
                self.assertTrue(npcs['ok'])
                self.assertGreater(npcs['data']['count'], 0)
                self.assertIn('id=', npcs['output_text'])

                say_res = rcon('say Server reboot in 60s')
                self.assertTrue(any('Server reboot in 60s' in c for c in hosts[0].commands))

                # Inject runtime error and verify health watchdog surfaces it clearly
                cluster._record_error('tar_m02aa', 'test_fault', 'Simulated tick glitch')
                hres = rcon('health')
                self.assertEqual(hres['data']['status'], 'warn')
                self.assertIn('Simulated tick glitch', hres['output_text'])

                # Rolling restart works via RCON without crashing client loop
                rres = rcon('restart Manual RCON Test')
                self.assertTrue(rres['ok'])
                self.assertEqual(rres['data']['update_restarts'], 1)
                self.assertGreaterEqual(len(hosts), 2)
            finally:
                stop_bg.set()
                if pump_thread is not None:
                    pump_thread.join(timeout=2.0)
                cluster.shutdown()

    def test_launcher_github_mismatch_and_dirty_guard_and_update_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            bare, seed, work = self._init_git_repo_with_bare_remote(tpath)
            _make_fake_mod_root(work)
            retail = _make_fake_kotor(tpath / 'retail')

            # Push commit v2 from seed
            (seed / 'version.txt').write_text('v2\n', encoding='utf-8')
            subprocess.run(['git', '-C', str(seed), 'add', 'version.txt'], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(seed), 'commit', '-m', 'release v2'], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(seed), 'push', 'origin', 'self-directed-build'], check=True, capture_output=True)

            updater = github_updater.GitHubUpdateManager(work, remote_url=str(bare), branch='self-directed-build')

            class FakeProc:
                pid = 51515
                def poll(self): return None
                def wait(self, timeout=None): return 0
                def terminate(self): pass

            spawns = []
            state = launcher_app.LauncherState(
                work,
                updater=updater,
                server_spawner=lambda cmd, cfg_p: (spawns.append(cmd), FakeProc())[1],
                network_manager=network_access.NetworkAccessManager(register_atexit=False),
            )
            state.start_copy(str(retail), game_id='k1')
            deadline = time.monotonic() + 20.0
            while time.monotonic() < deadline and state.snapshot()['copy_job']['state'] not in ('done', 'error'):
                time.sleep(0.05)

            srv = launcher_app.make_launcher_server(state, port=0)
            base = f'http://127.0.0.1:{srv.server_port}'
            t = threading.Thread(target=srv.serve_forever, kwargs=dict(poll_interval=0.05), daemon=True)
            t.start()
            try:
                # 1. Detect version mismatch against remote
                tok_headers = {'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token}
                chk = json.loads(urlopen(Request(base + '/api/sandbox/check-update', data=b'{}',
                                                 headers=tok_headers, method='POST')).read())
                self.assertTrue(chk['ok'])
                self.assertTrue(chk['update_available'])
                self.assertEqual(chk['blocked_reason'], '')

                # 2. Negative: dirty tracked file blocks update cleanly without overwriting user edits
                (work / 'version.txt').write_text('local-edit\n', encoding='utf-8')
                blocked = json.loads(urlopen(Request(base + '/api/sandbox/apply-update',
                                                     data=json.dumps(dict(restart_server=False)).encode('utf-8'),
                                                     headers=tok_headers, method='POST')).read())
                self.assertFalse(blocked['ok'])
                self.assertEqual(blocked['error'], 'dirty_worktree')

                # Clean local edit, apply update + start/restart server cleanly
                subprocess.run(['git', '-C', str(work), 'checkout', '--', 'version.txt'], check=True, capture_output=True)
                applied = json.loads(urlopen(Request(base + '/api/sandbox/apply-update',
                                                     data=json.dumps(dict(restart_server=True)).encode('utf-8'),
                                                     headers=tok_headers, method='POST')).read())
                self.assertTrue(applied['ok'])
                self.assertTrue(applied['updated'])
                self.assertTrue(applied['restart_triggered'])
                self.assertEqual((work / 'version.txt').read_text(encoding='utf-8').strip(), 'v2')
                self.assertEqual(len(spawns), 1)
            finally:
                state.stop_sandbox_server()
                srv.shutdown()
                srv.server_close()

    def test_github_updater_packaged_build_version_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            bare, seed, _work = self._init_git_repo_with_bare_remote(tpath)
            v1_sha = subprocess.run(
                ['git', '-C', str(seed), 'rev-parse', 'HEAD'],
                check=True, capture_output=True, text=True,
            ).stdout.strip()
            # Push v2 commit on main branch in bare repo
            subprocess.run(['git', '-C', str(seed), 'checkout', '-b', 'main'], check=True, capture_output=True)
            (seed / 'version.txt').write_text('v2\n', encoding='utf-8')
            subprocess.run(['git', '-C', str(seed), 'add', 'version.txt'], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(seed), 'commit', '-m', 'release v2 on main'], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(seed), 'push', 'origin', 'main'], check=True, capture_output=True)

            packaged = tpath / 'unpacked_rc1'
            packaged.mkdir(parents=True, exist_ok=True)
            (packaged / 'build-version.json').write_text(json.dumps(dict(
                release_tag='v0.6.0-rc1',
                lab_commit=v1_sha,
                engine_commit='abc1234',
                branch='main',
                repo='KennyG1990/kotor-unscripted',
            )), encoding='utf-8')

            mgr = github_updater.GitHubUpdateManager(packaged, remote_url=str(bare), branch='main')
            self.assertFalse(mgr.is_git_checkout())
            self.assertEqual(mgr.current_head(), v1_sha)
            chk = mgr.check_for_update()
            self.assertTrue(chk['ok'])
            self.assertTrue(chk['update_available'])
            self.assertTrue(chk['packaged_install'])
            self.assertEqual(chk['release_tag'], 'v0.6.0-rc1')
            self.assertEqual(chk['blocked_reason'], 'packaged_install_download_release')

            # Negative path: packaged install with git remote fallback must not try git fetch/merge
            res = mgr.apply_update()
            self.assertFalse(res['ok'])
            self.assertFalse(res['updated'])
            self.assertEqual(res['error'], 'packaged_install_download_release')

    def test_packaged_release_updater_downloads_verifies_and_rejects_unsafe_sources(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        import io
        import struct
        import threading
        import zipfile
        from kotor_player2 import github_updater

        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            packaged = tpath / 'packaged_install'
            packaged.mkdir(parents=True, exist_ok=True)
            stage = tpath / 'external_stage'
            v9_sha = 'a' * 40
            (packaged / 'build-version.json').write_text(json.dumps(dict(
                release_tag='v0.6.0-rc9',
                lab_commit=v9_sha,
                engine_commit='b' * 40,
                branch='self-directed-build',
                repo='KennyG1990/kotor-unscripted',
            )), encoding='utf-8')

            # Build a valid synthetic Setup EXE with KOTORUNS trailer
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, 'w') as zf:
                zf.writestr('KotOR-Unscripted/hello.txt', 'ok')
            zip_bytes = buf.getvalue()
            stub = b'MZ' + (b'\x00' * 126)
            valid_exe = stub + zip_bytes + struct.pack('<QQ8s', len(stub), len(zip_bytes), b'KOTORUNS')
            corrupt_exe = b'<html>502 bad gateway</html>' + (b'\x00' * 64)

            srv_mode = {'tag': 'v0.6.0-rc10', 'include_asset': True, 'corrupt': False, 'bad_host': False}

            class Handler(BaseHTTPRequestHandler):
                def log_message(self, fmt, *args):
                    pass

                def do_GET(self):
                    host_port = f'127.0.0.1:{self.server.server_port}'
                    if self.path == '/releases/latest':
                        dl_host = 'evil.example.com' if srv_mode['bad_host'] else host_port
                        assets = []
                        if srv_mode['include_asset']:
                            assets.append(dict(
                                name='KotOR-Unscripted-Setup-test123.exe',
                                browser_download_url=f'http://{dl_host}/assets/KotOR-Unscripted-Setup-test123.exe',
                                size=len(corrupt_exe if srv_mode['corrupt'] else valid_exe),
                            ))
                        body = json.dumps(dict(
                            tag_name=srv_mode['tag'],
                            html_url='https://github.com/KennyG1990/kotor-unscripted/releases/latest',
                            assets=assets,
                        )).encode('utf-8')
                        self.send_response(200)
                        self.send_header('Content-Type', 'application/json')
                        self.send_header('Content-Length', str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                        return
                    if self.path.startswith('/assets/'):
                        blob = corrupt_exe if srv_mode['corrupt'] else valid_exe
                        self.send_response(200)
                        self.send_header('Content-Type', 'application/octet-stream')
                        self.send_header('Content-Length', str(len(blob)))
                        self.end_headers()
                        self.wfile.write(blob)
                        return
                    self.send_error(404)

            httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            launched = []
            try:
                api_url = f'http://127.0.0.1:{httpd.server_port}/releases/latest'
                mgr = github_updater.GitHubUpdateManager(
                    packaged,
                    release_api_url=api_url,
                    allow_local_release_url=True,
                    staging_dir=stage,
                    installer_launcher=lambda exe, argv: launched.append((exe, list(argv))),
                )

                # 1. Negative: non-GitHub SSRF download host rejected
                srv_mode['bad_host'] = True
                chk_bad_host = mgr.check_for_update()
                self.assertTrue(chk_bad_host['ok'])
                self.assertEqual(chk_bad_host['blocked_reason'], 'packaged_install_download_release')
                self.assertFalse(mgr._is_allowed_url('https://evil.example.com/Setup.exe'))
                self.assertTrue(mgr._is_allowed_url('https://github.com/KennyG1990/kotor-unscripted/releases'))

                # 2. Negative: corrupt non-EXE payload rejected without launching
                srv_mode['bad_host'] = False
                srv_mode['corrupt'] = True
                res_corrupt = mgr.apply_update()
                self.assertFalse(res_corrupt['ok'])
                self.assertEqual(res_corrupt['error'], 'invalid_installer_payload')
                self.assertEqual(launched, [])

                # 3. Negative: release without Setup .exe asset falls back cleanly
                srv_mode['corrupt'] = False
                srv_mode['include_asset'] = False
                chk_no_asset = mgr.check_for_update()
                self.assertEqual(chk_no_asset['blocked_reason'], 'packaged_install_download_release')

                # 4. Positive: valid Setup .exe downloads outside repo_dir, passes KOTORUNS check, and launches
                srv_mode['include_asset'] = True
                chk_ok = mgr.check_for_update()
                self.assertTrue(chk_ok['ok'])
                self.assertTrue(chk_ok['update_available'])
                self.assertEqual(chk_ok['update_mode'], 'release_installer')
                self.assertEqual(chk_ok['blocked_reason'], '')
                res_ok = mgr.apply_update()
                self.assertTrue(res_ok['ok'])
                self.assertTrue(res_ok['installer_launched'])
                self.assertEqual(len(launched), 1)
                staged_path, argv = launched[0]
                self.assertTrue(staged_path.is_file())
                self.assertFalse(staged_path.is_relative_to(packaged))
                self.assertIn('--unpack-to', argv)
                self.assertIn('--stop-running', argv)
                self.assertIn('--delay-ms', argv)

                # 5. Up-to-date tag check reports no update
                srv_mode['tag'] = 'v0.6.0-rc9'
                chk_same = mgr.check_for_update()
                self.assertTrue(chk_same['ok'])
                self.assertFalse(chk_same['update_available'])
            finally:
                httpd.shutdown()
                httpd.server_close()

    def test_prerelease_404_fallback_draft_filtering_and_semver_downgrade_guard(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        import io
        import struct
        import threading
        import zipfile
        from kotor_player2 import github_updater

        # 1. Semver ordering & downgrade guard
        self.assertTrue(github_updater.is_release_newer('v0.6.0-rc1', 'v0.6.0-rc9'))
        self.assertTrue(github_updater.is_release_newer('v0.6.0-rc9', 'v0.6.0-rc10'))
        self.assertTrue(github_updater.is_release_newer('v0.6.0-rc10', 'v0.6.0'))
        self.assertTrue(github_updater.is_release_newer('v0.6.0-rc1', 'v0.8.0'))
        self.assertFalse(github_updater.is_release_newer('v0.7.0', 'v0.6.0-rc1'))
        self.assertFalse(github_updater.is_release_newer('v0.8.0', 'v0.8.0-rc2'))
        self.assertFalse(github_updater.is_release_newer('v0.8.0', 'v0.8.0'))

        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            packaged = tpath / 'packaged_install'
            packaged.mkdir(parents=True, exist_ok=True)
            stage = tpath / 'external_stage'
            (packaged / 'build-version.json').write_text(json.dumps(dict(
                release_tag='v0.6.0-rc1',
                lab_commit='a' * 40,
                engine_commit='b' * 40,
                branch='main',
                repo='KennyG1990/kotor-unscripted',
            )), encoding='utf-8')

            buf = io.BytesIO()
            with zipfile.ZipFile(buf, 'w') as zf:
                zf.writestr('KotOR-Unscripted/hello.txt', 'ok')
            zip_bytes = buf.getvalue()
            stub = b'MZ' + (b'\x00' * 126)
            valid_exe = stub + zip_bytes + struct.pack('<QQ8s', len(stub), len(zip_bytes), b'KOTORUNS')

            state = {'mode': 'prerelease_only'}

            class Handler(BaseHTTPRequestHandler):
                def log_message(self, fmt, *args):
                    pass

                def do_GET(self):
                    host_port = f'127.0.0.1:{self.server.server_port}'
                    if self.path == '/releases/latest':
                        # GitHub returns 404 when only pre-releases exist
                        self.send_error(404)
                        return
                    if self.path.startswith('/releases'):
                        if state['mode'] == 'drafts_only':
                            items = [dict(tag_name='v0.9.0-rc1', draft=True, prerelease=True, assets=[])]
                        else:
                            items = [
                                dict(
                                    tag_name='v0.9.0-draft',
                                    draft=True,
                                    prerelease=False,
                                    assets=[dict(
                                        name='KotOR-Unscripted-Setup-v0.9.0-draft.exe',
                                        browser_download_url=f'http://{host_port}/assets/setup.exe',
                                        size=len(valid_exe),
                                    )],
                                ),
                                dict(
                                    tag_name='v0.8.0-rc2',
                                    draft=False,
                                    prerelease=True,
                                    html_url='https://github.com/KennyG1990/kotor-unscripted/releases/tag/v0.8.0-rc2',
                                    assets=[dict(
                                        name='KotOR-Unscripted-Setup-v0.8.0-rc2.exe',
                                        browser_download_url=f'http://{host_port}/assets/setup.exe',
                                        size=len(valid_exe),
                                    )],
                                ),
                                dict(
                                    tag_name='v0.6.0-rc1',
                                    draft=False,
                                    prerelease=True,
                                    assets=[],
                                ),
                            ]
                        body = json.dumps(items).encode('utf-8')
                        self.send_response(200)
                        self.send_header('Content-Type', 'application/json')
                        self.send_header('Content-Length', str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                        return
                    if self.path == '/assets/setup.exe':
                        self.send_response(200)
                        self.send_header('Content-Type', 'application/octet-stream')
                        self.send_header('Content-Length', str(len(valid_exe)))
                        self.end_headers()
                        self.wfile.write(valid_exe)
                        return
                    self.send_error(404)

            httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            launched = []
            try:
                api_url = f'http://127.0.0.1:{httpd.server_port}/releases/latest'
                mgr = github_updater.GitHubUpdateManager(
                    packaged,
                    release_api_url=api_url,
                    allow_local_release_url=True,
                    staging_dir=stage,
                    installer_launcher=lambda exe, argv: launched.append((exe, list(argv))),
                )

                # 2. Pre-release fallback when /releases/latest returns 404 (skips draft, picks v0.8.0-rc2)
                chk = mgr.check_for_update()
                self.assertTrue(chk['ok'])
                self.assertTrue(chk['update_available'])
                self.assertTrue(chk['prerelease'])
                self.assertEqual(chk['latest_release_tag'], 'v0.8.0-rc2')
                self.assertEqual(chk['update_mode'], 'release_installer')

                res = mgr.apply_update()
                self.assertTrue(res['ok'])
                self.assertTrue(res['installer_launched'])
                self.assertEqual(len(launched), 1)

                # 3. Local tag ahead of remote pre-release refuses downgrade cleanly
                (packaged / 'build-version.json').write_text(json.dumps(dict(
                    release_tag='v0.8.0',
                    lab_commit='a' * 40,
                    engine_commit='b' * 40,
                    branch='main',
                    repo='KennyG1990/kotor-unscripted',
                )), encoding='utf-8')
                chk_ahead = mgr.check_for_update()
                self.assertTrue(chk_ahead['ok'])
                self.assertFalse(chk_ahead['update_available'])
                self.assertIn('ahead_of_release', chk_ahead['summary'])

                # 4. Drafts-only fallback with no published release fails safely without launching
                state['mode'] = 'drafts_only'
                chk_drafts = mgr.check_for_update()
                self.assertFalse(chk_drafts['ok'])
                self.assertEqual(chk_drafts['error'], 'no_published_releases')
                self.assertEqual(len(launched), 1)
            finally:
                httpd.shutdown()
                httpd.server_close()


class Sec2AdversarialHardeningTests(unittest.TestCase):
    def test_launcher_csrf_without_origin_host_port_headers_open_url_unc_and_password_redaction(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            state = launcher_app.LauncherState(root, local_rcon_fn=lambda cmd: dict(ok=True, output_text='ok'))
            cfg = sbx_srv.SandboxServerConfig(password='UltraSecretPass99').clean()
            sbx_srv.save_server_config(root, cfg)

            srv = launcher_app.make_launcher_server(state, port=0)
            port = srv.server_port
            t = threading.Thread(target=srv.serve_forever, kwargs=dict(poll_interval=0.05), daemon=True)
            t.start()
            base = f'http://127.0.0.1:{port}'
            tok_hdrs = {'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token}
            try:
                # 1. Security headers on HTML and JSON responses
                with urlopen(base + '/') as resp_html:
                    csp_html = resp_html.headers.get('Content-Security-Policy', '')
                    self.assertIn("frame-ancestors 'none'", csp_html)
                    self.assertEqual(resp_html.headers.get('X-Frame-Options'), 'DENY')
                    self.assertEqual(resp_html.headers.get('X-Content-Type-Options'), 'nosniff')

                with urlopen(base + '/api/state') as resp_st:
                    self.assertEqual(resp_st.headers.get('X-Frame-Options'), 'DENY')
                    self.assertIn("frame-ancestors 'none'", resp_st.headers.get('Content-Security-Policy', ''))
                    st_data = json.loads(resp_st.read().decode('utf-8'))

                # 2. Server password is NEVER exposed in cleartext over HTTP snapshots
                self.assertNotIn('password', st_data['sandbox_server']['config'])
                self.assertTrue(st_data['sandbox_server']['config']['has_password'])
                self.assertTrue(st_data['sandbox_server']['has_password'])
                srv_status = json.loads(urlopen(base + '/api/sandbox/server-status').read().decode('utf-8'))
                self.assertNotIn('password', srv_status['config'])
                self.assertTrue(srv_status['config']['has_password'])

                # 3. Host header port mismatch blocked with 403
                with self.assertRaises(HTTPError) as port_err:
                    urlopen(Request(base + '/api/state', headers={'Host': '127.0.0.1:9999'}))
                self.assertEqual(port_err.exception.code, 403)

                # 4. POST without Origin AND without X-Launcher-Token blocked with 403 (unconditional CSRF gate)
                with self.assertRaises(HTTPError) as no_org_err:
                    urlopen(Request(
                        base + '/api/sandbox/rcon',
                        data=b'{"command":"status"}',
                        headers={'Content-Type': 'application/json'},
                        method='POST',
                    ))
                self.assertEqual(no_org_err.exception.code, 403)

                # 5. Missing Content-Type or non-dict JSON rejected
                with self.assertRaises(HTTPError) as no_ct_err:
                    urlopen(Request(
                        base + '/api/sandbox/rcon',
                        data=b'{"command":"status"}',
                        headers={'X-Launcher-Token': state.csrf_token},
                        method='POST',
                    ))
                self.assertEqual(no_ct_err.exception.code, 403)

                with self.assertRaises(HTTPError) as list_err:
                    urlopen(Request(base + '/api/sandbox/rcon', data=b'[]', headers=tok_hdrs, method='POST'))
                self.assertEqual(list_err.exception.code, 400)

                # 6. Raw Content-Length malformed (400) & oversized (413)
                for raw_cl, exp_code in (('abc', '400'), ('999999', '413')):
                    s = socket.create_connection(('127.0.0.1', port), timeout=3.0)
                    try:
                        req_bytes = (
                            f'POST /api/sandbox/rcon HTTP/1.1\r\n'
                            f'Host: 127.0.0.1:{port}\r\n'
                            f'Content-Type: application/json\r\n'
                            f'X-Launcher-Token: {state.csrf_token}\r\n'
                            f'Content-Length: {raw_cl}\r\n'
                            f'Connection: close\r\n\r\n'
                        ).encode('ascii')
                        s.sendall(req_bytes)
                        head = s.recv(512).decode('ascii', 'replace')
                        self.assertIn(f' {exp_code} ', head)
                    finally:
                        s.close()

                # 7. /api/open-url userinfo bypass attempts fail closed
                for bad_url in (
                    'http://127.0.0.1:@evil.example.com',
                    'http://127.0.0.1.evil.example.com:8080/',
                    'https://github.com/attacker/malicious-repo/releases',
                ):
                    with self.subTest(bad_url=bad_url):
                        with self.assertRaises(HTTPError) as o_err:
                            urlopen(Request(base + '/api/open-url', data=json.dumps({'url': bad_url}).encode('utf-8'), headers=tok_hdrs, method='POST'))
                        self.assertEqual(o_err.exception.code, 400)

                # 8. /api/check-source token gate & UNC/SMB NTLM leak prevention
                with self.assertRaises(HTTPError) as cs_tok_err:
                    urlopen(base + '/api/check-source?path=C%3A%5Ctest')
                self.assertEqual(cs_tok_err.exception.code, 403)

                for unc in (r'\\attacker.example\share', '//attacker.example/share', r'\\?\UNC\attacker\share'):
                    from urllib.parse import quote
                    with self.subTest(unc=unc):
                        with self.assertRaises(HTTPError) as unc_err:
                            urlopen(Request(base + f'/api/check-source?path={quote(unc)}', headers={'X-Launcher-Token': state.csrf_token}))
                        self.assertEqual(unc_err.exception.code, 400)
                        self.assertFalse(state.inspect_source_folder(unc)['valid'])
                        with self.assertRaises(ValueError):
                            state.start_copy(unc)

                # 9. /api/sandbox/directory blocks loopback/private/metadata SSRF & cross-host 302 redirects
                from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
                for ssrf_url in (
                    'http://127.0.0.1:8080',
                    'http://169.254.169.254/latest/meta-data/',
                    'http://10.0.0.1:8780',
                    'http://user:pass@directory.example.org',
                ):
                    from urllib.parse import quote
                    with self.assertRaises(HTTPError) as ssrf_err:
                        urlopen(Request(
                            base + f'/api/sandbox/directory?url={quote(ssrf_url, safe="")}',
                            headers={'X-Launcher-Token': state.csrf_token},
                        ))
                    self.assertEqual(ssrf_err.exception.code, 400)

                class _RedirHandler(BaseHTTPRequestHandler):
                    def log_message(self, *a): pass
                    def do_GET(self):
                        self.send_response(302)
                        self.send_header('Location', 'http://169.254.169.254/latest/meta-data/')
                        self.end_headers()

                redir_srv = ThreadingHTTPServer(('127.0.0.1', 0), _RedirHandler)
                threading.Thread(target=redir_srv.serve_forever, daemon=True).start()
                try:
                    # Even when sandbox_loopback_only=True in tests, 302 redirect to link-local metadata must fail closed
                    lb_state = launcher_app.LauncherState(root, sandbox_loopback_only=True)
                    from urllib.parse import quote
                    res_redir = lb_state.get_public_directory(directory_url=f'http://127.0.0.1:{redir_srv.server_port}')
                    self.assertFalse(res_redir['ok'])
                    self.assertEqual(res_redir['servers'], [])
                finally:
                    redir_srv.shutdown()
                    redir_srv.server_close()
            finally:
                srv.shutdown()
                srv.server_close()

    def test_smart_quote_powershell_env_vars_git_injection_and_redirect_ssrf(self):
        from unittest import mock
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        # 1. PowerShell smart-quote injection stays in env, never interpolated into -Command
        captured_calls = []

        def fake_ps_run(cmd, **kwargs):
            captured_calls.append((cmd, kwargs.get('env', {})))
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout='', stderr='')

        evil_str = "\u2019; Start-Process calc.exe; \u2018test"
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(launcher_app.subprocess, 'run', side_effect=fake_ps_run), \
                 mock.patch.object(launcher_app, 'os', wraps=launcher_app.os) as launcher_os:
                # Changing global os.name also changes the concrete Path class on Linux.
                import os as native_os
                launcher_os.name = 'nt'
                launcher_os.environ = dict(native_os.environ)
                launcher_app.pick_folder_dialog(initial_dir=evil_str, title=evil_str)
                desk = Path(td) / 'Desktop'
                desk.mkdir()
                with mock.patch.dict(launcher_app.os.environ, {'USERPROFILE': td}):
                    (Path(td) / 'tools').mkdir()
                    launcher_app.create_desktop_shortcut(Path(td))
        self.assertGreaterEqual(len(captured_calls), 2)
        for cmd_argv, env_map in captured_calls:
            joined = ' '.join(str(x) for x in cmd_argv)
            self.assertNotIn('Start-Process calc.exe', joined)
            self.assertNotIn('\u2019', joined)
        self.assertEqual(captured_calls[0][1].get('KOTOR_DLG_TITLE'), evil_str)
        self.assertEqual(captured_calls[0][1].get('KOTOR_DLG_INIT'), evil_str)

        # 2. SandboxServerConfig cleans poisoned git fields; GitHubUpdateManager rejects option injection
        dirty = sbx_srv.SandboxServerConfig(
            github_remote_url='--upload-pack=calc.exe',
            github_branch='--all',
            github_repo='../../evil',
        ).clean()
        self.assertEqual(dirty.github_remote_url, '')
        self.assertEqual(dirty.github_branch, 'main')
        self.assertEqual(dirty.github_repo, 'KennyG1990/kotor-unscripted')

        with tempfile.TemporaryDirectory() as td:
            for kw in (
                {'remote_url': '--upload-pack=calc.exe'},
                {'remote_url': 'ext::sh -c calc'},
                {'remote_url': 'file:///tmp/repo'},
                {'branch': '-v'},
                {'branch': 'feat..main'},
                {'github_repo': '../bad'},
            ):
                with self.subTest(kw=kw):
                    with self.assertRaises(ValueError):
                        github_updater.GitHubUpdateManager(td, **kw)

            # 3. GitHubUpdateManager blocks HTTP 302 redirect to disallowed download host
            class _AssetRedirHandler(BaseHTTPRequestHandler):
                def log_message(self, *a): pass
                def do_GET(self):
                    if self.path == '/releases/latest':
                        body = json.dumps({
                            'tag_name': 'v9.9.9',
                            'assets': [{
                                'name': 'KotOR-Unscripted-Setup-v9.9.9.exe',
                                'browser_download_url': f'http://127.0.0.1:{self.server.server_port}/asset.exe',
                                'size': 1024,
                            }],
                        }).encode('utf-8')
                        self.send_response(200)
                        self.send_header('Content-Type', 'application/json')
                        self.send_header('Content-Length', str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                        return
                    self.send_response(302)
                    self.send_header('Location', 'https://evil.example.com/payload.exe')
                    self.end_headers()

            srv = ThreadingHTTPServer(('127.0.0.1', 0), _AssetRedirHandler)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                mgr = github_updater.GitHubUpdateManager(
                    Path(td) / 'pkg',
                    release_api_url=f'http://127.0.0.1:{srv.server_port}/releases/latest',
                    allow_local_release_url=True,
                    staging_dir=Path(td) / 'stage',
                )
                upd = mgr.apply_update()
                self.assertFalse(upd['ok'])
                self.assertIn('disallowed_redirect_host', upd['error'])
            finally:
                srv.shutdown()
                srv.server_close()

    def test_upnp_redirect_ssrf_rcon_raw_dedicated_queue_bounds_and_launcher_ui_xss_free(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from unittest import mock

        # 1. UPnP HTTP redirect to cloud metadata is blocked by _SafeRouterRedirectHandler
        class _UpnpRedirHandler(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                self.send_response(302)
                self.send_header('Location', 'http://169.254.169.254/latest/meta-data/')
                self.end_headers()

        srv = ThreadingHTTPServer(('127.0.0.1', 0), _UpnpRedirHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            mapper = network_access.UpnpPortMapper()
            orig_rfc1918 = network_access.is_rfc1918_private_ip
            with mock.patch.object(
                network_access,
                'is_rfc1918_private_ip',
                side_effect=lambda h: True if h == '127.0.0.1' else orig_rfc1918(h),
            ):
                with self.assertRaises(ValueError):
                    mapper._default_http(f'http://127.0.0.1:{srv.server_port}/rootDesc.xml')
        finally:
            srv.shutdown()
            srv.server_close()

        # 2. RCON hardening: raw dedicated / multiline, host mismatch, Content-Length, queue full -> 503
        with tempfile.TemporaryDirectory() as td:
            mod_root = _make_fake_mod_root(Path(td))
            cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', port=29685, bot_count=0).clean()
            cluster = sbx_clu.SandboxClusterCoordinator(
                mod_root, mod_root / 'cluster', cfg,
                shard_spawner=lambda sc, sd: dict(proc=None, host=FakeDedicatedHost(), log_handle=None, runtime_dir=sd, control_port=0),
                loopback_only=True,
            )
            try:
                info = cluster.start_rcon_server()
                cluster.boot_gateway()
                url = f"http://127.0.0.1:{info['port']}/rcon"

                with self.assertRaises(ValueError):
                    cluster.execute_rcon('raw tar_m02aa dedicated shutdown')
                with self.assertRaises(ValueError):
                    cluster.execute_rcon('raw tar_m02aa status\nquit')

                # Host port mismatch -> 403
                with self.assertRaises(HTTPError) as h_err:
                    urlopen(Request(
                        url,
                        data=b'{"command":"status"}',
                        headers={'Host': '127.0.0.1:9999', 'Content-Type': 'application/json', 'X-Rcon-Token': info['token']},
                        method='POST',
                    ))
                self.assertEqual(h_err.exception.code, 403)

                # Non-dict JSON -> 400
                with self.assertRaises(HTTPError) as arr_err:
                    urlopen(Request(
                        url,
                        data=b'[]',
                        headers={'Content-Type': 'application/json', 'X-Rcon-Token': info['token']},
                        method='POST',
                    ))
                self.assertEqual(arr_err.exception.code, 400)

                # Raw malformed (400) & oversized (413) Content-Length
                for raw_cl, exp_code in (('bad', '400'), ('999999', '413')):
                    s = socket.create_connection(('127.0.0.1', info['port']), timeout=3.0)
                    try:
                        s.sendall((
                            f'POST /rcon HTTP/1.1\r\n'
                            f'Host: 127.0.0.1:{info["port"]}\r\n'
                            f'Content-Type: application/json\r\n'
                            f'X-Rcon-Token: {info["token"]}\r\n'
                            f'Content-Length: {raw_cl}\r\nConnection: close\r\n\r\n'
                        ).encode('ascii'))
                        self.assertIn(f' {exp_code} ', s.recv(512).decode('ascii', 'replace'))
                    finally:
                        s.close()

                # Fill bounded queue (64 items) -> next RCON returns 503 Service Unavailable
                for _ in range(64):
                    cluster._rcon_queue.put_nowait(('status', {'event': threading.Event(), 'result': None}))
                with self.assertRaises(HTTPError) as full_err:
                    urlopen(Request(
                        url,
                        data=b'{"command":"status"}',
                        headers={'Content-Type': 'application/json', 'X-Rcon-Token': info['token']},
                        method='POST',
                    ))
                self.assertEqual(full_err.exception.code, 503)
            finally:
                cluster.shutdown()

        # 3. Launcher UI contains zero inline onclick/onchange JS string interpolations
        import re as _re
        ui_text = (ROOT / 'kotor_player2' / 'launcher_ui.html').read_text(encoding='utf-8')
        self.assertIsNone(_re.search(r'(?:onclick|onchange)="[^"]*escapeHtml', ui_text))


class Sec3SessionChatMenuAndClusterSecurityTests(unittest.TestCase):
    def _make_daemon(self, root: Path, zone_id: str = 'tar_m02aa', *, motd: str = '', admins=(), transfer_cb=None):
        cfg = sbx_srv.SandboxServerConfig(
            zone_id=zone_id,
            bot_count=0,
            admin_players=list(admins),
            motd=motd,
        ).clean()
        host = FakeDedicatedHost(module=zone_id)
        d = sbx_srv.SandboxServerDaemon(
            root, host, root / 'srv', cfg, seed=17, transfer_callback=transfer_cb,
        )
        d.initialize_world()
        return d, host

    def test_chat_attribution_blocks_spoofed_sender_and_colon_names_plus_motd_and_sandbox_op_guard(self):
        with tempfile.TemporaryDirectory() as td:
            root = _make_fake_mod_root(Path(td) / 'mod')
            d, host = self._make_daemon(root, zone_id='tar_m02aa', motd='Welcome Spacer!', admins=['SysAdmin'])
            host.clients = [
                dict(id=7, name='Pilot', guest=dict(id=200, name='Pilot', level=5, xp=5000, credits=200, hp=60, position=[10.0, 10.0, 0.0])),
                dict(id=8, name='Spoof:Admin', guest=dict(id=201, name='Spoof:Admin', level=5, xp=5000, credits=200, hp=60, position=[12.0, 10.0, 0.0])),
            ]
            d.step()

            # MOTD _say_private arg order sends clean targeting ('7', '[MOTD] Welcome Spacer!'), not swapped dict string
            motd_msgs = [m for m in host.direct_messages if '[MOTD] Welcome Spacer!' in m[1]]
            self.assertEqual(len(motd_msgs), 2)
            self.assertEqual({m[0] for m in motd_msgs}, {'7', '8'})

            hour_before = float(d.world_hour)
            # 1. Structured chat_events: server (0), cross-shard (0xFFFFFFFE), and cid mismatch name='SysAdmin' on cid=7 MUST NOT elevate to SysAdmin!
            d._process_chat_and_clicks(
                {'clients': host.clients},
                chat_events=[
                    {'sender': 0, 'name': 'SysAdmin', 'text': '!settime 22', 'time': 1.0},
                    {'sender': 0xFFFFFFFE, 'name': 'SysAdmin', 'text': '!settime 22', 'time': 1.1},
                    {'sender': 7, 'name': 'SysAdmin', 'text': '!settime 22', 'time': 1.2},
                    {'sender': 7, 'name': 'Pilot', 'text': 'SysAdmin: !settime 22', 'time': 1.3},
                ],
            )
            self.assertAlmostEqual(float(d.world_hour), hour_before, places=4)

            # 2. Legacy string fallback rejects client names containing ':' and forged inner 'SysAdmin:' prefixes
            d._process_chat_and_clicks(
                {'clients': host.clients},
                chat_lines=[
                    'Spoof:Admin: !settime 22',
                    'Pilot: SysAdmin: !settime 22',
                ],
            )
            self.assertAlmostEqual(float(d.world_hour), hour_before, places=4)

            # 3. _sandbox_op rejects invalid op & CR/LF/NUL control characters
            for bad_args in (('say_to', '7', 'ok\nquit'), ('say_to', '7', 'bad\rcmd'), ('say_to', '7', 'bad\x00cmd')):
                with self.assertRaises(RuntimeError):
                    d._sandbox_op(*bad_args)
            with self.assertRaises(RuntimeError):
                d._sandbox_op('grant;quit', '7')

    def test_bound_menus_block_cid_reuse_nonce_mismatch_ttl_proximity_and_fire_on_dismiss(self):
        with tempfile.TemporaryDirectory() as td:
            root = _make_fake_mod_root(Path(td) / 'mod')
            d, host = self._make_daemon(root, zone_id='tar_m02aa')
            pilot = dict(id=7, name='Pilot', guest=dict(id=200, name='Pilot', level=5, xp=5000, credits=200, hp=60, position=[10.0, 10.0, 0.0]))
            hijacker = dict(id=7, name='Thief', guest=dict(id=209, name='Thief', level=5, xp=5000, credits=200, hp=60, position=[10.0, 10.0, 0.0]))
            host.clients = [pilot]
            d.step()

            hits = []
            dismissed = []
            spec = {'button': 'Test', 'title': 'BOUND TEST', 'text': 'Choose row', 'rows': ['1. Trigger'], 'back': 'Close'}

            # 1. Wrong nonce rejected without consuming menu; ! _menu -1 dismisses cleanly & fires on_dismiss
            self.assertTrue(d.send_remote_menu(7, spec, [lambda: hits.append('ok')], on_dismiss=lambda: dismissed.append('d1')))
            nonce = d._pending_menus[7].nonce
            host.chat_lines.append('Pilot: !_menu 0 wrongnonce')
            d.step()
            self.assertEqual(hits, [])
            self.assertIn(7, d._pending_menus)

            host.chat_lines.append('Pilot: !_menu -1')
            d.step()
            self.assertEqual(dismissed, ['d1'])
            self.assertNotIn(7, d._pending_menus)

            # 2. Moving > 20m away closes menu & fires on_dismiss without invoking action
            self.assertTrue(d.send_remote_menu(7, spec, [lambda: hits.append('far')], on_dismiss=lambda: dismissed.append('d_far')))
            pilot['guest']['position'] = [60.0, 10.0, 0.0]
            host.chat_lines.append(f'Pilot: !_menu 0 {d._pending_menus[7].nonce}')
            d.step()
            self.assertEqual(hits, [])
            self.assertIn('d_far', dismissed)

            # 3. TTL expiry (>120s) rejects & fires on_dismiss
            pilot['guest']['position'] = [10.0, 10.0, 0.0]
            self.assertTrue(d.send_remote_menu(7, spec, [lambda: hits.append('exp')], on_dismiss=lambda: dismissed.append('d_exp')))
            d._pending_menus[7].created_at = time.monotonic() - 130.0
            d._process_chat_and_clicks({'clients': [pilot]}, chat_lines=['Pilot: !_menu 0'])
            self.assertEqual(hits, [])
            self.assertIn('d_exp', dismissed)

            # 4. cid=7 disconnect & reassignment to Thief clears Pilot's menu and rejects hijack
            self.assertTrue(d.send_remote_menu(7, spec, [lambda: hits.append('hijack')], on_dismiss=lambda: dismissed.append('d_cid')))
            host.clients = [hijacker]
            d.step()
            self.assertIn('d_cid', dismissed)
            host.chat_lines.append('Thief: !_menu 0')
            d.step()
            self.assertEqual(hits, [])

    def test_async_transfer_preserves_state_until_redirect_and_cross_shard_ops_syncs_and_relays(self):
        with tempfile.TemporaryDirectory() as td:
            root = _make_fake_mod_root(Path(td) / 'mod')
            (root / 'test-install' / 'modules').mkdir(parents=True, exist_ok=True)
            for modname in ('danm13', 'raid_star_forge', 'tar_m02aa', 'tar_m03aa'):
                (root / 'test-install' / 'modules' / f'{modname}.rim').write_bytes(b'RIM ')

            # 1. Async transfer callback returning True without immediate redirect_guest must NOT evict player yet
            transfers = []
            d, host = self._make_daemon(
                root,
                zone_id='tar_m02aa',
                transfer_cb=lambda sd, ge, dst: (transfers.append(dst), True)[1],
            )
            host.clients = [dict(id=7, name='Pilot', guest=dict(id=200, name='Pilot', level=5, xp=5000, credits=200, hp=60, position=[10.0, 10.0, 0.0]))]
            d.step()
            ok_tr = d._travel_to_zone('Pilot', 'tar_m03aa', guest_entry=host.clients[0])
            self.assertTrue(ok_tr)
            self.assertEqual(transfers, ['tar_m03aa'])
            self.assertIn('Pilot', d.players)
            self.assertIn('Pilot', d._active_guest_names)

            # 2. Cross-shard OpsGroupManager reloads ClusterStore state across shards & relays Ops chat by player name
            hosts = {}

            def spawner(shard_cfg, shard_dir):
                h = FakeDedicatedHost(module=sbx_srv.sandbox_mod.ZONE_BY_ID[shard_cfg.zone_id].engine_module)
                hosts[shard_dir.name] = h
                return {'host': h, 'proc': None, 'log_handle': None}

            cfg = sbx_srv.SandboxServerConfig(
                zone_id='danm13', port=29740, max_players=16, shard_port_span=4, bot_count=0,
                enforce_raid_attunement=False, enforce_raid_level_gate=False,
            ).clean()
            cluster = sbx_clu.SandboxClusterCoordinator(root, Path(td) / 'cluster_srv', cfg, shard_spawner=spawner, loopback_only=True)
            try:
                s1 = cluster.ensure_shard('raid_star_forge')
                s2 = cluster.ensure_shard('danm13')
                h1, d1 = s1['host'], s1['daemon']
                h2, d2 = s2['host'], s2['daemon']
                h1.clients = [dict(id=11, name='LeadOps', guest=dict(id=301, name='LeadOps', level=50, xp=50000, credits=500, hp=300, position=[10.0, 10.0, 0.0]))]
                h2.clients = [dict(id=12, name='Mira Sol', guest=dict(id=302, name='Mira Sol', level=50, xp=50000, credits=500, hp=300, position=[15.0, 10.0, 0.0]))]
                d1.initialize_world()
                d2.initialize_world()

                self.assertTrue(d1.ops_mgr.create(d1, 'LeadOps')[0])
                self.assertTrue(d1.ops_mgr.invite(d1, 'LeadOps', 'Mira Sol', h2.clients)[0])
                # Fake raid-zone accept from d1 perspective -> shard d2 immediately sees membership via ClusterStore!
                self.assertTrue(d1.ops_mgr.accept(d1, 'Mira Sol')[0])
                self.assertIsNotNone(d2.ops_mgr.ops_of('Mira Sol'))
                self.assertTrue(d2.ops_mgr.same_ops('LeadOps', 'Mira Sol'))

                # Relay Ops chat across shards -> target MUST be exact name 'Mira Sol', never numeric cid!
                s1['last_clients'] = list(h1.clients)
                s2['last_clients'] = list(h2.clients)
                h1.outbound_cluster_chat.append(dict(seq=1, sender=11, name='LeadOps', colour=1, channel='ops', text='Pull boss left', phase=0))
                cluster._relay_cross_shard_chat()
                self.assertEqual(
                    h2.injected_chat,
                    [dict(channel='party', colour=1, name='LeadOps', text='Pull boss left', target='Mira Sol')],
                )
            finally:
                cluster.shutdown()

    def test_rcon_optional_sw5e_rules_set_config_and_invalid_bool_rejection(self):
        with tempfile.TemporaryDirectory() as td:
            root = _make_fake_mod_root(Path(td))

            def spawner(shard_cfg, shard_dir):
                h = FakeDedicatedHost(module=sbx_clu._module_for_zone(shard_cfg.zone_id))
                return dict(proc=None, host=h, log_handle=None, runtime_dir=shard_dir, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(
                zone_id='tar_m02aa', port=29760, max_players=16, shard_port_span=4, bot_count=0,
            ).clean()
            cluster = sbx_clu.SandboxClusterCoordinator(
                root, Path(td) / 'cluster_srv', cfg, shard_spawner=spawner, loopback_only=True,
            )
            try:
                s1 = cluster.ensure_shard('tar_m02aa')
                d1 = s1['daemon']
                cfg_out = cluster.execute_rcon('config')
                self.assertIn('Optional Rules:', cfg_out['output_text'])
                self.assertIn('species_traits=False', cfg_out['output_text'])

                for key in ('gear_attunement_enabled', 'species_traits', 'alignment_boons'):
                    res = cluster.execute_rcon(f'set {key} true')
                    self.assertTrue(res['ok'])
                    self.assertTrue(getattr(cluster.config, key))
                    self.assertTrue(getattr(d1.config, key))

                res_raid = cluster.execute_rcon('set enforce_raid_attunement false')
                self.assertTrue(res_raid['ok'])
                self.assertFalse(cluster.config.enforce_raid_attunement)
                self.assertFalse(d1.config.enforce_raid_attunement)

                # Negative check: non-boolean value must fail without mutating current config.
                with self.assertRaises(ValueError):
                    cluster.execute_rcon('set species_traits maybe')
                self.assertTrue(cluster.config.species_traits)
            finally:
                cluster.shutdown()

    def test_github_updater_url_port_and_control_char_hardening(self):
        for bad_remote in (
            'https://github.com:99999/KennyG1990/kotor-unscripted',
            'https://github.com:0/KennyG1990/kotor-unscripted',
            'https://github.com:abc/KennyG1990/kotor-unscripted',
            'https://github.com:/KennyG1990/kotor-unscripted',
            'https://github.com/KennyG1990/kotor-unscripted\n',
            'https://github.com/KennyG1990/kotor-unscripted\r\n',
            'https://github.com/KennyG1990/kotor-unscripted\x00',
        ):
            with self.subTest(bad_remote=bad_remote):
                with self.assertRaises(ValueError):
                    github_updater.validate_git_remote_url(bad_remote)

        self.assertEqual(
            github_updater.validate_git_remote_url('https://github.com:443/KennyG1990/kotor-unscripted'),
            'https://github.com:443/KennyG1990/kotor-unscripted',
        )

        with tempfile.TemporaryDirectory() as tmp:
            mgr_prod = github_updater.GitHubUpdateManager(Path(tmp), allow_local_release_url=False)
            for bad_url in (
                'https://github.com:99999/foo',
                'https://github.com:0/foo',
                'https://github.com:abc/foo',
                'https://github.com:/foo',
                'https://github.com:8443/foo',
                'https://github.com/foo\n',
                'https://github.com/foo\r\n',
                'https://github.com/foo\x00',
            ):
                with self.subTest(bad_url=bad_url):
                    self.assertFalse(mgr_prod._is_allowed_url(bad_url))
            self.assertTrue(mgr_prod._is_allowed_url('https://github.com:443/KennyG1990/kotor-unscripted'))
            self.assertTrue(mgr_prod._is_allowed_url('https://github.com/KennyG1990/kotor-unscripted'))

            mgr_local = github_updater.GitHubUpdateManager(Path(tmp), allow_local_release_url=True)
            self.assertTrue(mgr_local._is_allowed_url('http://127.0.0.1:18443/releases/latest'))
            self.assertFalse(mgr_local._is_allowed_url('http://127.0.0.1:99999/releases/latest'))


if __name__ == '__main__':
    unittest.main()
