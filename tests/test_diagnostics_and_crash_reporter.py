"""Unit & Adversarial Negative Tests for Sanitized Crash Diagnostics & Mini PC UAC Fallback."""
import io
import os
import json
from pathlib import Path
import sys
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kotor_player2 import diagnostics as diag_mod  # noqa: E402
from kotor_player2 import github_updater  # noqa: E402
from kotor_player2 import launcher_app  # noqa: E402
from kotor_player2 import sandbox_cluster  # noqa: E402
from kotor_player2 import sandbox_server  # noqa: E402
sys.path.insert(0, str(ROOT / 'tools'))
import package as package_mod  # noqa: E402


class _FakeHttpResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def test_scrub_sensitive_text_blocks_all_secrets_paths_and_public_ips():
    raw = (
        r'C:\Users\KennyG\AppData\Local\Programs\KotOR Unscripted '
        '/home/alice/.config/kotor '
        'key=sk-or-v1-secret1234567890abcdef '
        'pat=github_pat_11AABBCC_SecretToken99999 '
        'gh=ghp_SecretClassicToken12345678 '
        '--password SuperSecretServerPass12 '
        '"rcon_token": "MyRconSecret88" '
        'WAN=179.194.88.42 LAN=192.168.0.123 Loop=127.0.0.1 Build=v0.6.0.1 '
        'GPU=Meta Virtual Monitor (drv 17.45.54.132)'
    )
    cleaned = diag_mod.scrub_sensitive_text(raw, extra_secrets=('CustomSecretToken77',))
    assert 'CustomSecretToken77' not in diag_mod.scrub_sensitive_text('tok=CustomSecretToken77', extra_secrets=('CustomSecretToken77',))
    for leaked in (
        'KennyG',
        'alice',
        'sk-or-v1',
        'github_pat_11AABBCC',
        'ghp_SecretClassicToken',
        'SuperSecretServerPass12',
        'MyRconSecret88',
        '179.194.88.42',
    ):
        assert leaked not in cleaned, f'Sensitive value leaked into sanitized output: {leaked}'
    # Keep LAN / Loopback / build & GPU driver versions intact for troubleshooting
    assert '192.168.0.123' in cleaned
    assert '127.0.0.1' in cleaned
    assert 'v0.6.0.1' in cleaned
    assert '(drv 17.45.54.132)' in cleaned


def test_program_files_detection_and_readonly_fallback(tmp_path, monkeypatch):
    pf_path = Path(r'C:\Program Files (x86)\KotOR Unscripted\KotOR Unscripted')
    assert diag_mod.is_program_files_path(pf_path) is True
    assert diag_mod.is_program_files_path(tmp_path) is False

    fake_local_app = tmp_path / 'LocalAppData'
    monkeypatch.setenv('LOCALAPPDATA', str(fake_local_app))
    resolved_dir, is_local, warning = diag_mod.resolve_sandbox_server_dir(
        tmp_path / 'ro_install',
        probe_fn=lambda _p: False,
    )
    assert is_local is False
    assert str(fake_local_app) in str(resolved_dir)
    assert resolved_dir.is_dir()
    assert 'UAC' in warning or 'redirected' in warning.lower()


def test_diagnostic_bundle_collects_system_info_and_redacts_secrets(tmp_path):
    root = tmp_path / 'install'
    (root / 'play' / 'fork' / 'host').mkdir(parents=True)
    for dll in diag_mod.CORE_AND_VC_DLLS:
        (root / 'play' / 'fork' / 'host' / dll).write_text('dll', encoding='utf-8')
    binary = 'engine.exe' if os.name == 'nt' else 'engine'
    (root / 'play' / 'fork' / 'host' / binary).write_bytes(b'MZ')
    (root / 'play' / 'fork' / 'engine.json').write_text(json.dumps({'sha256': 'abcd1234abcd1234', 'source_commit': 'f857a4d'}), encoding='utf-8')
    (root / 'test-install').mkdir()
    (root / 'test-install' / 'chitin.key').write_bytes(b'KEY')

    sdir = root / 'local' / 'sandbox-server'
    sdir.mkdir(parents=True)
    cfg = sandbox_server.SandboxServerConfig(password='MiniPcPass99').clean()
    sandbox_server.save_server_config(root, cfg)
    (sdir / 'launcher-server.log').write_text(
        'Booting on 179.194.12.34\nError: Dedicated shard (manm26aa) control port did not open.\n',
        encoding='utf-8',
    )
    sh_host = sdir / 'shard_manm26aa' / 'host'
    sh_host.mkdir(parents=True)
    (sdir / 'shard_manm26aa' / 'dedicated-engine.log').write_text('Starting dedicated engine\n', encoding='utf-8')
    (sh_host / 'engine.log').write_text('Engine::init: initializing game session\nFATAL: OpenGL timeout\n', encoding='utf-8')

    bundle = diag_mod.collect_diagnostic_bundle(
        root,
        sdir,
        exit_code=1,
        hw_probe_fn=lambda: {'cpu': 'Intel N100 Test CPU', 'gpus': [{'name': 'Intel UHD Graphics', 'driver': '31.0.101'}]},
    )
    si = bundle['system_info']
    assert si['cpu'] == 'Intel N100 Test CPU'
    assert si['k1_installed'] is True
    assert si['engine_exe_present'] is True
    if os.name == 'nt':
        assert set(si['dlls']) == set(diag_mod.CORE_AND_VC_DLLS)
        assert all(si['dlls'].values())
    else:
        assert si['dlls'] == {}

    md = bundle['markdown']
    assert 'MiniPcPass99' not in md
    assert '179.194.12.34' not in md
    assert 'Engine::init: initializing game session' in md
    assert 'FATAL: OpenGL timeout' in md
    assert bundle['server_config']['password'] in ('<SET>', '<REDACTED>')

    url = diag_mod.build_github_issue_url(bundle, repo='KennyG1990/kotor-unscripted')
    assert len(url) <= 7850
    qs = parse_qs(urlparse(url).query)
    assert 'body' in qs and 'title' in qs
    assert 'MiniPcPass99' not in url


def test_github_issue_url_truncation_and_api_deduplication(tmp_path):
    sdir = tmp_path / 'local' / 'sandbox-server'
    sdir.mkdir(parents=True)
    giant_bundle = dict(
        issue_title='[Server Diagnostics] manm26aa: TimeoutError',
        error_signature='deadbeef1234',
        markdown='LINE\n' * 10000,
    )
    url = diag_mod.build_github_issue_url(giant_bundle, max_url_len=4000)
    assert len(url) <= 4000
    assert 'truncated' in parse_qs(urlparse(url).query)['body'][0]

    calls = []

    def fake_opener(req, timeout=10.0):
        calls.append((req.full_url, req.headers.get('Authorization'), json.loads(req.data.decode('utf-8'))))
        return _FakeHttpResponse(json.dumps({'html_url': 'https://github.com/KennyG1990/kotor-unscripted/issues/99', 'number': 99}).encode('utf-8'))

    res1 = diag_mod.upload_github_issue(
        giant_bundle,
        repo='KennyG1990/kotor-unscripted',
        token='github_pat_testtoken123456',
        state_dir=sdir,
        opener=fake_opener,
        cooldown_sec=600.0,
    )
    assert res1['ok'] is True
    assert res1['deduplicated'] is False
    assert res1['issue_number'] == 99
    assert len(calls) == 1

    # Immediate identical crash must deduplicate cleanly without spamming GitHub API
    res2 = diag_mod.upload_github_issue(
        giant_bundle,
        repo='KennyG1990/kotor-unscripted',
        token='github_pat_testtoken123456',
        state_dir=sdir,
        opener=fake_opener,
        cooldown_sec=600.0,
    )
    assert res2['ok'] is True
    assert res2['deduplicated'] is True
    assert len(calls) == 1

    # Verify FORBIDDEN list in tools/package.py blocks diagnostic secrets
    assert package_mod.forbidden(Path('github-diag-token.json')) is True
    assert package_mod.forbidden(Path('github-diag-uploads.json')) is True
    assert package_mod.forbidden(Path('latest-crash-report.json')) is True
    assert package_mod.skipped(Path('local/sandbox-server/crash-reports/crash-1.json')) is True


def test_default_spawn_shard_surfaces_engine_log_tail_on_early_exit(tmp_path, monkeypatch):
    root = tmp_path / 'root'
    host_dir = root / 'play' / 'fork' / 'host'
    host_dir.mkdir(parents=True)
    fake_exe = host_dir / ('engine.exe' if os.name == 'nt' else 'engine')
    fake_exe.write_bytes(b'FAKE_ENGINE_BYTES')
    import hashlib
    sha = hashlib.sha256(b'FAKE_ENGINE_BYTES').hexdigest()
    (root / 'play' / 'fork' / 'engine.json').write_text(json.dumps({'sha256': sha}), encoding='utf-8')
    (root / 'test-install').mkdir()
    (root / 'test-install' / 'chitin.key').write_bytes(b'KEY')

    state_dir = tmp_path / 'state'
    shard_dir = state_dir / 'shard_manm26aa'
    (shard_dir / 'host').mkdir(parents=True)
    (shard_dir / 'host' / 'engine.log').write_text('Engine::init: fatal GLSL compile stall\n', encoding='utf-8')

    cfg = sandbox_server.SandboxServerConfig(zone_id='manm26aa').clean()
    coord = sandbox_cluster.SandboxClusterCoordinator(root, state_dir, cfg, isolated_runtime=False)

    class _EarlyFailProc:
        returncode = 3
        pid = 12345

        def poll(self):
            return 3

        def terminate(self):
            pass

    def _fake_popen(cmd, cwd=None, stdout=None, stderr=None, env=None, creationflags=0):
        assert env['ALSOFT_DRIVERS'] == 'null'
        assert env['REONE_DEDICATED_NO_AUDIO'] == '1'
        stdout.write(b'MOCK DEDICATED STDERR FAILURE\n')
        return _EarlyFailProc()

    monkeypatch.setattr(sandbox_cluster.subprocess, 'Popen', _fake_popen)
    try:
        coord._default_spawn_shard(cfg, shard_dir)
        assert False, 'Expected RuntimeError'
    except RuntimeError as exc:
        msg = str(exc)
        assert 'MOCK DEDICATED STDERR FAILURE' in msg
        assert 'Engine::init: fatal GLSL compile stall' in msg


def test_launcher_state_diagnostics_endpoints_and_password_mask(tmp_path):
    root = tmp_path / 'root'
    (root / 'play' / 'fork' / 'host').mkdir(parents=True)
    (root / 'test-install').mkdir()
    (root / 'test-install' / 'chitin.key').write_bytes(b'KEY')

    class _DummyUpdater:
        branch = 'main'
        github_repo = 'KennyG1990/kotor-unscripted'
        remote_url = ''

        def current_head(self):
            return 'deadbeef'

        def check_for_update(self):
            return {'ok': True, 'update_available': False}

    class _DummyNet:
        upnp_active = False

        def status_snapshot(self, port):
            return {'lan_ip': '192.168.0.50', 'port': port, 'upnp_active': False}

    state = launcher_app.LauncherState(root, updater=_DummyUpdater(), network_manager=_DummyNet())
    cfg = sandbox_server.SandboxServerConfig(password='HideThisPass').clean()
    sandbox_server.save_server_config(root, cfg)

    snap = state.sandbox_server_snapshot()
    assert 'HideThisPass' not in snap['cli_preview']
    assert '--password <REDACTED>' in snap['cli_preview']

    saved = state.report_sandbox_issue({'mode': 'save_settings', 'token': 'github_pat_TestTokenValue1234', 'auto_upload': True})
    assert saved['ok'] is True
    assert saved['token_configured'] is True

    diag = state.get_sandbox_diagnostics()
    assert diag['ok'] is True
    assert diag['token_configured'] is True
    assert 'github_pat_TestTokenValue1234' not in diag['bundle']['markdown']
    assert 'HideThisPass' not in diag['bundle']['markdown']

    browser_rep = state.report_sandbox_issue({'mode': 'open_browser', 'open_browser': False, 'reason': 'Test failure'})
    assert browser_rep['ok'] is True
    assert Path(browser_rep['json_path']).is_file() or state.sandbox_server_dir.joinpath('latest-crash-report.json').is_file()

    exported = state.report_sandbox_issue({'mode': 'export_zip', 'note': 'Launcher ZIP check'})
    assert exported['ok'] is True
    assert exported['mode'] == 'export_zip'
    assert exported['scrubbed'] is True
    assert exported['filename'].endswith('.zip')
    assert (root / 'local' / 'bug-reports' / exported['filename']).is_file()


def _write_1x1_tga(path: Path):
    buf = bytearray(22)
    buf[2] = 2
    buf[12] = 1
    buf[14] = 1
    buf[16] = 32
    buf[17] = 8
    buf[18:22] = b'\x20\x80\xff\xff'
    path.write_bytes(bytes(buf))


def test_find_and_export_f12_bug_report_zip_scrubs_all_secrets_and_prunes(tmp_path):
    import os
    import zipfile

    root = tmp_path / 'root'
    f12_dir = root / 'bug-reports'
    srv_dir = root / 'local' / 'sandbox-server'
    out_dir = root / 'local' / 'bug-reports'
    f12_dir.mkdir(parents=True)
    srv_dir.mkdir(parents=True)
    (srv_dir / 'server-config.json').write_text(
        json.dumps({'password': 'TopSecretServerPassword99', 'zone': 'danm13'}),
        encoding='utf-8',
    )
    (srv_dir / 'sandbox-server.log').write_text(
        'connect host 179.194.88.42 API_KEY=sk-or-v1-secretkey9988776655 path=C:\\Users\\SecretTester\\AppData\n',
        encoding='utf-8',
    )

    # Older + newer F12 report pairs
    old_rep = f12_dir / 'f12-20261204-120000-001-report.json'
    old_rep.write_text(json.dumps({'stem': 'f12-20261204-120000-001', 'screen': 'in_game'}), encoding='utf-8')
    _write_1x1_tga(f12_dir / 'f12-20261204-120000-001.tga')
    os.utime(old_rep, (1000.0, 1000.0))

    new_rep = f12_dir / 'f12-20261204-120500-002-report.json'
    new_rep.write_text(
        json.dumps({
            'stem': 'f12-20261204-120500-002',
            'screen': 'in_game',
            'note': 'token ghp_abcdefghijklmnopqrstuvwxyz123456 at C:\\Users\\SecretTester\\file ip 45.77.12.34',
            'password': 'TopSecretServerPassword99',
        }),
        encoding='utf-8',
    )
    _write_1x1_tga(f12_dir / 'f12-20261204-120500-002.tga')
    os.utime(new_rep, (2000.0, 2000.0))

    found = diag_mod.find_latest_f12_reports(root, bug_report_dirs=[f12_dir])
    assert [r['stem'] for r in found] == ['f12-20261204-120500-002', 'f12-20261204-120000-001']

    z1 = diag_mod.export_bug_report_zip(
        root,
        note='sk-or-v1-noteleak123456',
        bug_report_dirs=[f12_dir],
        out_dir=out_dir,
        server_dir=srv_dir,
        keep=2,
    )
    assert z1['ok'] is True
    assert z1['f12_stem'] == 'f12-20261204-120500-002'
    assert z1['screenshot_included'] is True

    zip_file = out_dir / z1['filename']
    assert zip_file.is_file()
    with zipfile.ZipFile(zip_file, 'r') as zf:
        names = set(zf.namelist())
        assert 'README.md' in names
        assert 'diagnostic-bundle.json' in names
        assert 'f12/f12-20261204-120500-002-report.json' in names
        assert ('f12/f12-20261204-120500-002.png' in names) or ('f12/f12-20261204-120500-002.tga' in names)
        for member in names:
            if member.endswith(('.png', '.tga')):
                continue
            txt = zf.read(member).decode('utf-8', errors='replace')
            for forbidden in (
                'TopSecretServerPassword99',
                'sk-or-v1-secretkey9988776655',
                'sk-or-v1-noteleak123456',
                'ghp_abcdefghijklmnopqrstuvwxyz123456',
                'SecretTester',
                '179.194.88.42',
                '45.77.12.34',
            ):
                assert forbidden not in txt, f'Secret leaked into {member}: {forbidden}'

    # Retention keeps at most `keep=2` zip files
    diag_mod.export_bug_report_zip(root, bug_report_dirs=[f12_dir], out_dir=out_dir, server_dir=srv_dir, keep=2)
    diag_mod.export_bug_report_zip(root, bug_report_dirs=[f12_dir], out_dir=out_dir, server_dir=srv_dir, keep=2)
    zips = list(out_dir.glob('bug-report-*.zip'))
    assert len(zips) == 2


def test_sec2_diag_token_dpapi_at_rest_and_zip_scrubs_rcon_locker_and_diag_secrets(tmp_path):
    import sys as _sys
    import zipfile
    from kotor_player2 import locker as locker_mod

    root = tmp_path / 'root'
    srv_dir = root / 'local' / 'sandbox-server'
    f12_dir = root / 'bug-reports'
    out_dir = root / 'local' / 'bug-reports'
    srv_dir.mkdir(parents=True)
    f12_dir.mkdir(parents=True)

    diag_secret = 'ghp_DiagSecretTokenValue987654321'
    rcon_secret = 'rcon_secret_hex_abcdef1234567890abcdef'
    locker_secret = 'custom-locker-secret-xyz987654321'

    saved = diag_mod.save_diag_token_settings(srv_dir, token=diag_secret, auto_upload=True)
    assert saved['configured'] is True
    assert saved['token'] == diag_secret

    raw_token_file = (srv_dir / 'github-diag-token.json').read_text(encoding='utf-8')
    if _sys.platform == 'win32':
        assert diag_secret not in raw_token_file
        assert 'token_dpapi' in raw_token_file

    (srv_dir / 'rcon.json').write_text(json.dumps({'host': '127.0.0.1', 'port': 27019, 'token': rcon_secret}), encoding='utf-8')
    if _sys.platform == 'win32':
        locker_mod.Locker(root).put('openrouter', locker_secret, new_passphrase='')

    (srv_dir / 'launcher-server.log').write_text(
        f'rcon={rcon_secret} orkey={locker_secret} diag={diag_secret}\n',
        encoding='utf-8',
    )
    rep = f12_dir / 'f12-20261207-120000-001-report.json'
    rep.write_text(json.dumps({'stem': 'f12-20261207-120000-001', 'note': f'{rcon_secret} {locker_secret} {diag_secret}'}), encoding='utf-8')

    exported = diag_mod.export_bug_report_zip(root, note=f'secret {rcon_secret}', bug_report_dirs=[f12_dir], out_dir=out_dir, server_dir=srv_dir)
    with zipfile.ZipFile(out_dir / exported['filename'], 'r') as zf:
        for member in zf.namelist():
            if member.endswith(('.png', '.tga')):
                continue
            body = zf.read(member).decode('utf-8', errors='replace')
            for sec in (diag_secret, rcon_secret, locker_secret):
                assert sec not in body, f'Secret {sec} leaked into {member}'


def test_labelled_key_is_scrubbed_in_other_files_without_a_locker(tmp_path):
    state = tmp_path / 'state'
    state.mkdir()
    synthetic = 'synthetic-value-only-12345'
    log = f'orkey={synthetic} status=connected'
    (state / 'launcher-server.log').write_text(log, encoding='utf-8')
    known = diag_mod._collect_known_secrets(tmp_path, state)
    assert synthetic in known
    assert synthetic not in diag_mod.scrub_sensitive_text(log)
    assert diag_mod.scrub_sensitive_text(f'Note {synthetic}', extra_secrets=known) == 'Note <REDACTED>'
    assert 'status=connected' in diag_mod.scrub_sensitive_text(log)


def test_scrub_sensitive_text_blocks_kv_headers_rejoin_and_userinfo_secrets(tmp_path):
    import zipfile

    raw = (
        'password=MySecretPass123 '
        'rejoin_token=abcd1234efgh5678 '
        'rcon_token=MyRconSecret99 '
        '{"rejoinToken": "seatTokSecret9999"} '
        'X-Launcher-Token: abcdef0123456789abcdef '
        'X-Rcon-Token: rconHdr987654321 '
        'Authorization: Basic dXNlcjpzZWNyZXQ= '
        '--password=CliEqSecret99 '
        '--rejoin-token CliRejoinSecret77 '
        'https://admin:UrlPass99@host.example.org/dir '
        'has_password=True token_configured=True password=false '
        'LAN=192.168.0.123 Loop=127.0.0.1 Build=v0.6.0.1 '
        'GPU=Meta Virtual Monitor (drv 17.45.54.132)'
    )
    cleaned = diag_mod.scrub_sensitive_text(raw)
    for leaked in (
        'MySecretPass123',
        'abcd1234efgh5678',
        'MyRconSecret99',
        'seatTokSecret9999',
        'abcdef0123456789abcdef',
        'rconHdr987654321',
        'dXNlcjpzZWNyZXQ=',
        'CliEqSecret99',
        'CliRejoinSecret77',
        'UrlPass99',
    ):
        assert leaked not in cleaned, f'Secret leaked after scrub: {leaked}'

    for benign in (
        'has_password=True',
        'token_configured=True',
        'password=false',
        '192.168.0.123',
        '127.0.0.1',
        'v0.6.0.1',
        '(drv 17.45.54.132)',
    ):
        assert benign in cleaned, f'Benign diagnostic token was unexpectedly removed: {benign}'

    # End-to-end: export_bug_report_zip discovers and scrubs raw tokens in local/coop-join/coop_rejoin.json
    root = tmp_path / 'root'
    srv_dir = root / 'local' / 'sandbox-server'
    f12_dir = root / 'bug-reports'
    out_dir = root / 'local' / 'bug-reports'
    rejoin_dir = root / 'local' / 'coop-join'
    srv_dir.mkdir(parents=True)
    f12_dir.mkdir(parents=True)
    rejoin_dir.mkdir(parents=True)

    raw_rejoin_tok = 'rejoinRawTokenXYZ987654321'
    (rejoin_dir / 'coop_rejoin.json').write_text(
        json.dumps({'code:ABCD1234|Tester': {'token': raw_rejoin_tok, 'expires': 9999999999}}),
        encoding='utf-8',
    )
    (srv_dir / 'launcher-server.log').write_text(
        f'Unprefixed leak line containing {raw_rejoin_tok} on startup\n',
        encoding='utf-8',
    )
    exported = diag_mod.export_bug_report_zip(
        root,
        note=f'check {raw_rejoin_tok}',
        bug_report_dirs=[f12_dir],
        out_dir=out_dir,
        server_dir=srv_dir,
    )
    with zipfile.ZipFile(out_dir / exported['filename'], 'r') as zf:
        for member in zf.namelist():
            if member.endswith(('.png', '.tga')):
                continue
            body = zf.read(member).decode('utf-8', errors='replace')
            assert raw_rejoin_tok not in body, f'Raw coop_rejoin.json token leaked into {member}'
