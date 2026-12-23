"""Integration & negative-path tests for `kotor_player2/launcher_app.py` and native `KotOR Unscripted.exe` self-unpacker."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kotor_player2 import launcher_app, preflight  # noqa: E402
from kotor_player2.player2 import Player2Error  # noqa: E402
from tools.launcher_exe import build_exe  # noqa: E402


def _make_fake_kotor(folder):
    folder = Path(folder)
    for name in ('chitin.key', 'dialog.tlk', 'swkotor.exe'):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b'k' * 2048)
    for name in ('data/2da.bif', 'modules/end_m01aa.rim'):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b'd' * 1500)
    return folder


def _make_fake_mod_root(root):
    root = Path(root)
    eng = b'engine-binary-bytes-wave6'
    sha = hashlib.sha256(eng).hexdigest()
    for seat in ('host', 'join'):
        d = root / 'play' / 'fork' / seat
        d.mkdir(parents=True, exist_ok=True)
        (d / 'engine.exe').write_bytes(eng)
        for dll in preflight.CORE_ENGINE_DLLS + preflight.VC_DLLS:
            (d / dll).write_bytes(b'dll')
    (root / 'play' / 'fork' / 'engine.json').write_text(
        json.dumps(dict(name='test', sha256=sha, source_commit='4966840', party_seats=1, guest_brain=True)),
        encoding='utf-8',
    )
    (root / 'player2-game.json').write_text(
        json.dumps(dict(game='KotOR: Unscripted', game_client_id='11111111-2222-3333-4444-555555555555')),
        encoding='utf-8',
    )
    return root


class LauncherHttpServerTests(unittest.TestCase):
    def test_end_to_end_copy_verify_and_negative_launch_guard(self):
        ai_alive = {'up': False}

        class ToggleClient:
            last_model = 'openai/gpt-oss-120b'

            def __init__(self, gid, root=None):
                pass

            def health(self):
                if not ai_alive['up']:
                    raise Player2Error('Player2 app is not reachable.')
                return '0.2.19'

            def _structured_call(self, messages, name, schema, resource, check, **kwargs):
                if not ai_alive['up']:
                    raise Player2Error('Player2 app is not reachable.')
                return check(dict(ready=True, line='Hyperdrive online, partner.'))

        class FakeVoices:
            def list_voices(self, gid):
                return [dict(id='v1', name='Amelia', gender='female', language='en_GB')]

            def speak(self, gid, text, **kw):
                return 'ZmFrZS1hdWRpbw=='

        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            retail = _make_fake_kotor(Path(tmp) / 'retail-kotor')
            state = launcher_app.LauncherState(
                root,
                client_factory=ToggleClient,
                balance_fn=lambda: 5000.0,
                voice_client_factory=FakeVoices,
                folder_picker=lambda initial_dir='': str(retail),
            )
            server = launcher_app.make_launcher_server(state, port=0)
            threading.Thread(target=server.serve_forever, kwargs=dict(poll_interval=0.05), daemon=True).start()
            base = f'http://127.0.0.1:{server.server_port}'
            try:
                # 1. Serve HTML & slides
                html = urlopen(base + '/').read().decode('utf-8')
                self.assertIn('KOTOR: UNSCRIPTED', html)
                slide1 = urlopen(base + '/slides/slide-01-hero-ramp.jpg').read()
                self.assertGreater(len(slide1), 10_000)

                # 2. Initial state: game not copied yet, AI down -> thumbs_up False
                st0 = json.loads(urlopen(base + '/api/state').read())
                self.assertFalse(st0['preflight']['game_installed'])
                self.assertFalse(st0['preflight']['thumbs_up'])
                self.assertEqual(len(st0['slides']), 16)

                # 3. Native folder picker hook returns valid retail folder
                req = Request(
                    base + '/api/browse-folder',
                    data=b'{}',
                    headers={'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token},
                    method='POST',
                )
                picked = json.loads(urlopen(req).read())
                self.assertTrue(picked['valid'])
                self.assertEqual(picked['path'], str(retail))

                # 4. Start background SHA-256 game copy
                copy_req = Request(
                    base + '/api/start-copy',
                    data=json.dumps(dict(source=str(retail), game_id='k1')).encode('utf-8'),
                    headers={'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token},
                    method='POST',
                )
                started = json.loads(urlopen(copy_req).read())
                self.assertTrue(started['started'])
                deadline = time.monotonic() + 10.0
                while time.monotonic() < deadline:
                    st = json.loads(urlopen(base + '/api/state').read())
                    if st['copy_job']['state'] in ('done', 'error'):
                        break
                    time.sleep(0.05)
                self.assertEqual(st['copy_job']['state'], 'done')
                self.assertTrue(st['preflight']['game_installed'])

                # 5. Negative check: launching while AI is offline is blocked cleanly with 400 + reason
                launch_req = Request(
                    base + '/api/launch',
                    data=b'{}',
                    headers={'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token},
                    method='POST',
                )
                with self.assertRaises(HTTPError) as blocked:
                    urlopen(launch_req)
                self.assertEqual(blocked.exception.code, 400)
                err_payload = json.loads(blocked.exception.read())
                self.assertIn('AI service is not reachable', err_payload['error'])

                # 6. Bring AI online -> deep verify flips Thumbs Up to True!
                ai_alive['up'] = True
                ver_req = Request(
                    base + '/api/verify',
                    data=json.dumps(dict(deep=True)).encode('utf-8'),
                    headers={'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token},
                    method='POST',
                )
                verified = json.loads(urlopen(ver_req).read())
                self.assertTrue(verified['preflight']['thumbs_up'])

                # 7. Negative URL security gate: unapproved external URL is refused
                bad_url_req = Request(
                    base + '/api/open-url',
                    data=json.dumps(dict(url='https://evil.example.com')).encode('utf-8'),
                    headers={'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token},
                    method='POST',
                )
                with self.assertRaises(HTTPError) as url_blocked:
                    urlopen(bad_url_req)
                self.assertEqual(url_blocked.exception.code, 400)

                # 8. Mod & Companion Settings API: GET defaults, POST atomic updates, negative rejection, and reset
                ms0 = json.loads(urlopen(base + '/api/mod-settings').read())
                self.assertTrue(ms0['ok'])
                self.assertEqual(len(ms0['schema']['companion']), 11)
                self.assertEqual(len(ms0['schema']['global_settings']), 4)
                self.assertEqual(ms0['companion']['equipment'], 'companion')
                self.assertEqual(ms0['global_settings']['joules_per_day'], 200)

                save_req = Request(
                    base + '/api/mod-settings',
                    data=json.dumps(
                        dict(
                            companion=dict(
                                equipment='player',
                                level_ups='player',
                                fights=False,
                                heals=False,
                                speaks_first='never',
                                tts=False,
                                stt=True,
                                thoughts=False,
                                notices=False,
                                background=False,
                                joules_cap=50,
                            ),
                            global_settings=dict(
                                joules_per_day=300,
                                calls_per_minute=10,
                                background_share=0.25,
                                joule_floor=1000,
                            ),
                        )
                    ).encode('utf-8'),
                    headers={'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token},
                    method='POST',
                )
                saved_ms = json.loads(urlopen(save_req).read())
                self.assertTrue(saved_ms['ok'])
                self.assertEqual(saved_ms['mod_settings']['companion']['equipment'], 'player')
                self.assertEqual(saved_ms['mod_settings']['companion']['stt'], True)
                self.assertEqual(saved_ms['mod_settings']['companion']['joules_cap'], 50)
                self.assertEqual(saved_ms['mod_settings']['global_settings']['joules_per_day'], 300)

                # Negative check: invalid companion value returns 400 and does NOT partially overwrite global_settings
                bad_ms_req = Request(
                    base + '/api/mod-settings',
                    data=json.dumps(
                        dict(
                            global_settings=dict(joules_per_day=500),
                            companion=dict(equipment='droid_brain'),
                        )
                    ).encode('utf-8'),
                    headers={'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token},
                    method='POST',
                )
                with self.assertRaises(HTTPError) as bad_ms:
                    urlopen(bad_ms_req)
                self.assertEqual(bad_ms.exception.code, 400)
                self.assertEqual(json.loads(urlopen(base + '/api/mod-settings').read())['global_settings']['joules_per_day'], 300)

                # Reset restores both global and companion defaults
                reset_req = Request(
                    base + '/api/mod-settings',
                    data=json.dumps(dict(reset=True)).encode('utf-8'),
                    headers={'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token},
                    method='POST',
                )
                reset_ms = json.loads(urlopen(reset_req).read())
                self.assertTrue(reset_ms['ok'])
                self.assertEqual(reset_ms['mod_settings']['companion']['equipment'], 'companion')
                self.assertEqual(reset_ms['mod_settings']['global_settings']['joules_per_day'], 200)

                # 9. Budget status indicator: clean by default, reports background_paused at >=50% soft cap
                self.assertFalse(reset_ms['mod_settings']['budget_status']['background_paused'])
                self.assertEqual(reset_ms['mod_settings']['budget_status']['note'], '')
                from datetime import date as _date
                day_path = root / 'local' / 'player2' / 'joules-today.json'
                day_path.parent.mkdir(parents=True, exist_ok=True)
                day_path.write_text(json.dumps(dict(date=_date.today().isoformat(), start=5000, calls=220)), encoding='utf-8')
                paused_ms = json.loads(urlopen(base + '/api/mod-settings').read())
                self.assertTrue(paused_ms['budget_status']['background_paused'])
                self.assertFalse(paused_ms['budget_status']['daily_exhausted'])
                self.assertIn('Background lore is paused for today', paused_ms['budget_status']['note'])
            finally:
                server.shutdown()
                server.server_close()


class NativeSelfExtractingExeTests(unittest.TestCase):
    def test_self_extracting_setup_unpacks_and_rejects_crc_tampering(self):
        if build_exe.find_vcvars64() is None:
            self.skipTest('MSVC vcvars64 not installed')
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            stub = build_exe.compile_launcher_exe(tmp_dir / 'stub.exe')
            payload_zip = tmp_dir / 'payload.zip'
            with zipfile.ZipFile(payload_zip, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr('KotOR-Unscripted-test/README.txt', 'Hello Old Republic!' * 100)
                zf.writestr('KotOR-Unscripted-test/tools/launcher.py', 'print("ok")\n')
            setup_exe = build_exe.make_self_extracting_setup(stub, payload_zip, tmp_dir / 'Setup.exe')

            out_dir = tmp_dir / 'unpacked'
            res = subprocess.run([str(setup_exe), '--unpack-to', str(out_dir), '--no-launch'], timeout=20)
            self.assertEqual(res.returncode, 0)
            self.assertEqual((out_dir / 'README.txt').read_text(encoding='utf-8'), 'Hello Old Republic!' * 100)
            self.assertTrue((out_dir / 'KotOR Unscripted.exe').is_file())
            # Stripped installed launcher must NOT carry the appended zip payload
            self.assertEqual((out_dir / 'KotOR Unscripted.exe').stat().st_size, stub.stat().st_size)

            # Negative check: flip 1 byte inside compressed ZIP payload -> CRC-32 check MUST fail with non-zero exit
            corrupt_exe = tmp_dir / 'CorruptSetup.exe'
            raw = bytearray(setup_exe.read_bytes())
            # Flip a byte inside the compressed data of the first local file entry
            zip_off = stub.stat().st_size
            raw[zip_off + 68] ^= 0xFF
            corrupt_exe.write_bytes(bytes(raw))
            bad_out = tmp_dir / 'bad-unpacked'
            bad_res = subprocess.run([str(corrupt_exe), '--unpack-to', str(bad_out), '--no-launch'], timeout=20)
            self.assertNotEqual(bad_res.returncode, 0)

    def test_auto_detect_install_dir_persistence_shortcut_and_in_place_update(self):
        if build_exe.find_vcvars64() is None:
            self.skipTest('MSVC vcvars64 not installed')
        import uuid
        import winreg

        test_subkey = f'Software\\KotOR Unscripted Test_{uuid.uuid4().hex[:10]}'

        def _delete_test_key():
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, test_subkey)
            except OSError:
                pass

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            stub = build_exe.compile_launcher_exe(tmp_dir / 'stub.exe')
            v1_zip = tmp_dir / 'payload_v1.zip'
            with zipfile.ZipFile(v1_zip, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr('KotOR-Unscripted-v1/README.txt', 'v1-readme')
                zf.writestr('KotOR-Unscripted-v1/tools/launcher.py', 'print("v1")\n')
                zf.writestr('KotOR-Unscripted-v1/build-version.json', json.dumps({'release_tag': 'v1'}))
            setup_v1 = build_exe.make_self_extracting_setup(stub, v1_zip, tmp_dir / 'SetupV1.exe')

            v2_zip = tmp_dir / 'payload_v2.zip'
            with zipfile.ZipFile(v2_zip, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr('KotOR-Unscripted-v2/README.txt', 'v2-updated-readme')
                zf.writestr('KotOR-Unscripted-v2/tools/launcher.py', 'print("v2")\n')
                zf.writestr('KotOR-Unscripted-v2/build-version.json', json.dumps({'release_tag': 'v2'}))
            setup_v2 = build_exe.make_self_extracting_setup(stub, v2_zip, tmp_dir / 'SetupV2.exe')

            custom_dir = tmp_dir / 'CustomDrive' / 'Games' / 'KoToR Unscripted'
            test_lnk = tmp_dir / 'Desktop' / 'KotOR Unscripted.lnk'
            det_txt = tmp_dir / 'detect.txt'

            def _run_detect(exe_path):
                if det_txt.exists():
                    det_txt.unlink()
                r = subprocess.run([
                    str(exe_path),
                    '--reg-subkey', test_subkey,
                    '--lnk-path', str(test_lnk),
                    '--no-drive-scan',
                    '--detect-to', str(det_txt),
                ], timeout=20)
                self.assertEqual(r.returncode, 0)
                lines = det_txt.read_text(encoding='utf-8').splitlines()
                return lines[0] == '1', (lines[1] if len(lines) > 1 else ''), (lines[2] if len(lines) > 2 else '')

            try:
                # 1. Fresh machine (no HKCU, no shortcut) -> falls back cleanly (existing=False)
                exists, source, path_str = _run_detect(setup_v1)
                self.assertFalse(exists)
                self.assertEqual(source, '')
                self.assertTrue(path_str.endswith('KotOR Unscripted'))

                # 2. Unpack v1 with --save-install-dir and add user saves/game copy inside custom folder
                r1 = subprocess.run([
                    str(setup_v1),
                    '--unpack-to', str(custom_dir),
                    '--no-launch',
                    '--save-install-dir',
                    '--reg-subkey', test_subkey,
                ], timeout=20)
                self.assertEqual(r1.returncode, 0)
                (custom_dir / 'local' / 'player2').mkdir(parents=True, exist_ok=True)
                (custom_dir / 'local' / 'player2' / 'settings.json').write_text('{"keep": true}', encoding='utf-8')
                (custom_dir / 'test-install').mkdir(parents=True, exist_ok=True)
                (custom_dir / 'test-install' / 'chitin.key').write_bytes(b'USER_GAME_DATA')

                # New v2 Setup auto-detects saved install location from HKCU
                exists, source, path_str = _run_detect(setup_v2)
                self.assertTrue(exists)
                self.assertEqual(source, 'saved install location')
                self.assertEqual(Path(path_str).resolve(), custom_dir.resolve())

                # Capture real Win32 GUI preview in Update mode (verified by BMP creation)
                bmp_upd = tmp_dir / 'preview_upd.bmp'
                pr_upd = subprocess.run([
                    str(setup_v2),
                    '--reg-subkey', test_subkey,
                    '--lnk-path', str(test_lnk),
                    '--no-drive-scan',
                    '--preview-bmp', str(bmp_upd),
                ], timeout=20)
                self.assertEqual(pr_upd.returncode, 0)
                self.assertGreater(bmp_upd.stat().st_size, 50000)

                # 3. Delete HKCU key, create .lnk pointing to custom_dir -> v2 auto-detects via Desktop shortcut!
                _delete_test_key()
                test_lnk.parent.mkdir(parents=True, exist_ok=True)
                ps = (
                    f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{str(test_lnk).replace(chr(39), chr(39)*2)}');"
                    f"$s.TargetPath='{str(custom_dir / 'KotOR Unscripted.exe').replace(chr(39), chr(39)*2)}';"
                    f"$s.WorkingDirectory='{str(custom_dir).replace(chr(39), chr(39)*2)}';$s.Save()"
                )
                subprocess.run(['powershell', '-NoProfile', '-Command', ps], check=True, timeout=15)
                exists, source, path_str = _run_detect(setup_v2)
                self.assertTrue(exists)
                self.assertEqual(source, 'Desktop shortcut')
                self.assertEqual(Path(path_str).resolve(), custom_dir.resolve())

                # 4. In-place v2 update updates mod files while preserving local saves & isolated game install
                r2 = subprocess.run([
                    str(setup_v2),
                    '--unpack-to', str(custom_dir),
                    '--no-launch',
                    '--save-install-dir',
                    '--reg-subkey', test_subkey,
                ], timeout=20)
                self.assertEqual(r2.returncode, 0)
                self.assertEqual((custom_dir / 'README.txt').read_text(encoding='utf-8'), 'v2-updated-readme')
                self.assertEqual((custom_dir / 'local' / 'player2' / 'settings.json').read_text(encoding='utf-8'), '{"keep": true}')
                self.assertEqual((custom_dir / 'test-install' / 'chitin.key').read_bytes(), b'USER_GAME_DATA')

                # 5. Python _persist_install_dir_if_packaged writes HKCU only for packaged installs
                _delete_test_key()
                dev_dir = tmp_dir / 'dev-checkout'
                dev_dir.mkdir()
                self.assertFalse(launcher_app._persist_install_dir_if_packaged(dev_dir, subkey=test_subkey))
                self.assertTrue(launcher_app._persist_install_dir_if_packaged(custom_dir, subkey=test_subkey))
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, test_subkey) as hk:
                    val, _ = winreg.QueryValueEx(hk, 'InstallDir')
                    self.assertEqual(Path(val).resolve(), custom_dir.resolve())
            finally:
                _delete_test_key()

    def test_in_place_update_handles_locked_identical_dll_changed_dll_and_running_launcher(self):
        if build_exe.find_vcvars64() is None:
            self.skipTest('MSVC vcvars64 not installed')
        import ctypes
        import shutil

        GENERIC_READ = 0x80000000
        FILE_SHARE_READ = 0x00000001
        FILE_SHARE_DELETE = 0x00000004
        OPEN_EXISTING = 3
        FILE_ATTRIBUTE_NORMAL = 0x00000080
        INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            stub = build_exe.compile_launcher_exe(tmp_dir / 'stub.exe')

            def _make_setup(name, dll_bytes, readme_txt):
                zp = tmp_dir / f'{name}.zip'
                with zipfile.ZipFile(zp, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
                    zf.writestr(f'KotOR-Unscripted-{name}/README.txt', readme_txt)
                    zf.writestr(f'KotOR-Unscripted-{name}/python/libcrypto-3.dll', dll_bytes)
                    zf.writestr(f'KotOR-Unscripted-{name}/tools/launcher.py', 'print("ok")\n')
                return build_exe.make_self_extracting_setup(stub, zp, tmp_dir / f'{name}.exe')

            dll_v1 = b'LIBCRYPTO_V1_BYTES_' * 80
            dll_v3 = b'LIBCRYPTO_V3_UPDATED_' * 80
            s_v1 = _make_setup('v1', dll_v1, 'v1')
            s_v2 = _make_setup('v2', dll_v1, 'v2')
            s_v3 = _make_setup('v3', dll_v3, 'v3')

            dest = tmp_dir / 'install'
            self.assertEqual(subprocess.run([str(s_v1), '--unpack-to', str(dest), '--no-launch'], timeout=20).returncode, 0)
            dll_path = dest / 'python' / 'libcrypto-3.dll'
            aside_path = dest / 'python' / 'libcrypto-3.dll.old_update'

            # 1. Hold Windows read+delete lock (no write share, mirroring loaded DLL image) while updating:
            k32 = ctypes.windll.kernel32
            k32.CreateFileW.restype = ctypes.c_void_p
            handle = k32.CreateFileW(
                str(dll_path),
                GENERIC_READ,
                FILE_SHARE_READ | FILE_SHARE_DELETE,
                None,
                OPEN_EXISTING,
                FILE_ATTRIBUTE_NORMAL,
                None,
            )
            self.assertNotEqual(handle, INVALID_HANDLE_VALUE)
            try:
                # 1a) Identical DLL fast-skips cleanly without touching locked DLL or creating .old_update
                r_v2 = subprocess.run([str(s_v2), '--unpack-to', str(dest), '--no-launch'], timeout=20)
                self.assertEqual(r_v2.returncode, 0)
                self.assertEqual((dest / 'README.txt').read_text(encoding='utf-8'), 'v2')
                self.assertFalse(aside_path.exists())

                # 1b) Changed DLL renames locked file aside to .old_update and writes new version cleanly!
                r_v3 = subprocess.run([str(s_v3), '--unpack-to', str(dest), '--no-launch'], timeout=20)
                self.assertEqual(r_v3.returncode, 0)
                self.assertEqual((dest / 'README.txt').read_text(encoding='utf-8'), 'v3')
                self.assertEqual(dll_path.read_bytes(), dll_v3)
                self.assertTrue(aside_path.is_file())
            finally:
                k32.CloseHandle(ctypes.c_void_p(handle))

            # 2. Once lock releases, next run cleans up stale .old_update automatically
            self.assertEqual(subprocess.run([str(s_v3), '--unpack-to', str(dest), '--no-launch'], timeout=20).returncode, 0)
            self.assertFalse(aside_path.exists())

            # 3. Running process inside dest_dir (such as invisible background Launcher python.exe) is cleanly stopped by --stop-running
            py_src_dir = Path(sys.base_prefix)
            py_exe_src = Path(sys.executable)
            py_dst_dir = dest / 'python'
            for fname in ('python.exe', 'python3.dll', 'python312.dll', 'vcruntime140.dll', 'vcruntime140_1.dll'):
                src_f = (py_exe_src.parent / fname) if (py_exe_src.parent / fname).is_file() else (py_src_dir / fname)
                if src_f.is_file():
                    shutil.copy2(src_f, py_dst_dir / fname)
            bg_proc = subprocess.Popen(
                [str(py_dst_dir / 'python.exe'), '-c', 'import time; time.sleep(30)'],
                cwd=str(dest),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                (dest / 'local' / 'player2').mkdir(parents=True, exist_ok=True)
                (dest / 'local' / 'player2' / 'launcher-server.json').write_text(
                    json.dumps({'url': 'http://127.0.0.1:0/', 'pid': bg_proc.pid}),
                    encoding='utf-8',
                )
                r_stop = subprocess.run([
                    str(s_v3), '--unpack-to', str(dest), '--no-launch', '--stop-running', '--delay-ms', '250',
                ], timeout=20)
                self.assertEqual(r_stop.returncode, 0)
                bg_proc.wait(timeout=5)
                self.assertIsNotNone(bg_proc.poll())
            finally:
                if bg_proc.poll() is None:
                    bg_proc.kill()
                    bg_proc.wait(timeout=3)

    def test_launcher_ui_heartbeat_and_idle_exit(self):
        from tools import launcher as launcher_cli

        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            state = launcher_app.LauncherState(root)
            server = launcher_app.make_launcher_server(state, port=0)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                with urlopen(f'http://127.0.0.1:{server.server_port}/api/heartbeat') as resp:
                    status = resp.status
                    body = json.loads(resp.read().decode('utf-8'))
                self.assertEqual(status, 200)
                self.assertTrue(body['ok'])
                self.assertTrue(state.ui_seen)
                self.assertFalse(body['active_children'])
            finally:
                server.shutdown()
                server.server_close()

            # Active child process blocks idle shutdown, then idle triggers clean exit once child clears
            class AliveChild:
                def poll(self):
                    return None
            state.game_proc = AliveChild()
            ticks = {'now': 100.0, 'polls': 0}

            def fake_clock():
                return ticks['now']

            def fake_sleep(dt):
                ticks['polls'] += 1
                ticks['now'] += 10.0
                if ticks['polls'] >= 2:
                    state.game_proc = None

            reason = launcher_cli._wait_for_ui_idle(
                state,
                initial_grace_sec=30.0,
                idle_timeout_sec=15.0,
                poll_sec=0.5,
                clock=fake_clock,
                sleeper=fake_sleep,
            )
            self.assertEqual(reason, 'ui_closed_idle')
            self.assertGreaterEqual(ticks['polls'], 2)


class SandboxLauncherConfigTests(unittest.TestCase):
    def test_sandbox_start_server_persists_boss_hp_and_patrol_respawn_config(self):
        from kotor_player2 import sandbox_server as sbx_srv

        class FakeProc:
            pid = 42424

            def poll(self):
                return None

            def wait(self, timeout=None):
                return 0

            def terminate(self):
                pass

        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            retail = _make_fake_kotor(Path(tmp) / 'retail-kotor')
            spawned_cmds = []

            def fake_spawner(cmd, cfg_path):
                spawned_cmds.append((cmd, Path(cfg_path)))
                return FakeProc()

            state = launcher_app.LauncherState(root, server_spawner=fake_spawner)
            server = launcher_app.make_launcher_server(state, port=0)
            port = server.server_port
            thread = threading.Thread(target=server.serve_forever, kwargs=dict(poll_interval=0.05), daemon=True)
            thread.start()
            base = f'http://127.0.0.1:{port}'
            try:
                copy_req = Request(
                    base + '/api/start-copy',
                    data=json.dumps(dict(source=str(retail), game_id='k1')).encode('utf-8'),
                    headers={'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token},
                    method='POST',
                )
                urlopen(copy_req).read()
                deadline = time.monotonic() + 25.0
                while time.monotonic() < deadline:
                    st = json.loads(urlopen(base + '/api/state').read())
                    if st['copy_job']['state'] in ('done', 'error'):
                        break
                    time.sleep(0.05)
                self.assertEqual(st['copy_job']['state'], 'done')

                req = Request(
                    base + '/api/sandbox/start-server',
                    data=json.dumps(
                        dict(
                            zone_id='danm14aa',
                            boss_hp_multiplier=4.5,
                            patrol_respawn_sec=120.0,
                            npc_respawn_sec=25.0,
                            idle_shard_ttl_sec=90.0,
                            public_host='play.example.net',
                        )
                    ).encode('utf-8'),
                    headers={'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token},
                    method='POST',
                )
                res = json.loads(urlopen(req).read())
                self.assertTrue(res['ok'])
                self.assertEqual(len(spawned_cmds), 1)
                saved = sbx_srv.load_server_config(root)
                self.assertAlmostEqual(saved.boss_hp_multiplier, 4.5)
                self.assertAlmostEqual(saved.patrol_respawn_sec, 120.0)
                self.assertAlmostEqual(saved.npc_respawn_sec, 25.0)
                self.assertAlmostEqual(saved.idle_shard_ttl_sec, 90.0)
                self.assertEqual(saved.public_host, 'play.example.net')
            finally:
                state.stop_sandbox_server()
                server.shutdown()
                server.server_close()

    def test_start_server_auto_gateway_applies_cfg1_preset_and_omits_zone_in_cli_preview(self):
        import shutil
        from kotor_player2 import sandbox as sbx_mod, sandbox_server as sbx_srv

        class FakeProc:
            pid = 42425

            def poll(self):
                return None

            def wait(self, timeout=None):
                return 0

            def terminate(self):
                pass

        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            retail = _make_fake_kotor(Path(tmp) / 'retail-kotor')
            shutil.copytree(retail, root / 'test-install', dirs_exist_ok=True)
            k2 = root / 'games' / 'k2'
            k2.mkdir(parents=True, exist_ok=True)
            for d in ('data', 'lips', 'modules', 'override', 'streammusic', 'streamsounds', 'streamwaves', 'streamvoice', 'texturepacks'):
                (k2 / d).mkdir(exist_ok=True)
            (k2 / 'swkotor2.exe').write_bytes(b'MZ' + b'x' * 128)
            (k2 / 'swkotor2.ini').write_text('[Game]\n', encoding='utf-8')
            (k2 / 'chitin.key').write_bytes(b'KEY V1  ' + b'k' * 128)
            (k2 / 'dialog.tlk').write_bytes(b'TLK V3.0' + b'k' * 128)
            (k2 / 'data' / '2da.bif').write_bytes(b'BIF ' + b'd' * 128)
            (k2 / 'modules' / '301nar.rim').write_bytes(b'RIM ' + b'm' * 128)

            spawned = []
            state = launcher_app.LauncherState(
                root,
                server_spawner=lambda cmd, cfg_path: spawned.append(cmd) or FakeProc(),
            )
            try:
                # 1. Start without zone_id in combined mode + hardcore preset + explicit overrides
                out = state.start_sandbox_server(dict(
                    galaxy_mode='combined',
                    preset='hardcore',
                    boss_hp_multiplier=6.0,
                    starting_credits=1200,
                    enforce_raid_attunement=False,
                ))
                self.assertTrue(out['ok'])
                saved = sbx_srv.load_server_config(root)
                self.assertEqual(saved.zone_id, sbx_mod.DEFAULT_HUB_ZONE_ID)
                self.assertTrue(saved.pvp_enabled)
                self.assertAlmostEqual(saved.enemy_hp_multiplier, 1.75)
                self.assertAlmostEqual(saved.boss_hp_multiplier, 6.0)
                self.assertAlmostEqual(saved.credit_multiplier, 0.85)
                self.assertEqual(saved.death_credit_penalty_pct, 10)
                self.assertEqual(saved.starting_credits, 1200)
                self.assertFalse(saved.enforce_raid_attunement)

                snap = out['server']
                self.assertIn('presets', snap)
                self.assertIn('hardcore', snap['presets'])
                self.assertNotIn('--zone', snap['cli_preview'])
                self.assertIn('--pvp', snap['cli_preview'])
                self.assertIn('--galaxy-mode combined', snap['cli_preview'])

                state.stop_sandbox_server()

                # 2. Switch to k2 without zone_id -> auto-routes gateway hub to 301nar
                out_k2 = state.start_sandbox_server(dict(galaxy_mode='k2', preset='standard'))
                self.assertTrue(out_k2['ok'])
                self.assertEqual(sbx_srv.load_server_config(root).zone_id, '301nar')
                state.stop_sandbox_server()

                # 3. Negative: unknown preset must raise ValueError cleanly
                with self.assertRaises(ValueError):
                    state.start_sandbox_server(dict(galaxy_mode='k1', preset='nonexistent_preset_xyz'))
            finally:
                state.stop_sandbox_server()

    def test_net3_launcher_client_status_surfaces_reject_and_scrubs_paths(self):
        from kotor_player2 import games as games_mod, preflight

        class _FailedClientProc:
            pid = 45123

            def poll(self):
                return 3

        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            retail = _make_fake_kotor(Path(tmp) / 'retail-kotor')
            shutil.copytree(retail, root / 'test-install', dirs_exist_ok=True)
            k2 = root / 'games' / 'k2'
            k2.mkdir(parents=True, exist_ok=True)
            for d in ('data', 'lips', 'modules', 'override', 'streammusic', 'streamsounds', 'streamwaves', 'streamvoice', 'texturepacks'):
                (k2 / d).mkdir(exist_ok=True)
            (k2 / 'swkotor2.exe').write_bytes(b'MZ' + b'x' * 128)
            (k2 / 'swkotor2.ini').write_text('[Game]\n', encoding='utf-8')
            (k2 / 'chitin.key').write_bytes(b'KEY V1  ' + b'k' * 128)
            (k2 / 'dialog.tlk').write_bytes(b'TLK V3.0' + b'k' * 128)
            (k2 / 'data' / '2da.bif').write_bytes(b'BIF ' + b'd' * 128)
            (k2 / 'modules' / '301nar.rim').write_bytes(b'RIM ' + b'm' * 128)
            eng_bytes = b'eng-net3'
            eng_sha = __import__('hashlib').sha256(eng_bytes).hexdigest()
            for d in (root / 'play' / 'fork', root / 'play' / 'fork' / 'host', root / 'play' / 'fork' / 'join'):
                d.mkdir(parents=True, exist_ok=True)
                (d / 'engine.exe').write_bytes(eng_bytes)
                for dll in preflight.CORE_ENGINE_DLLS + preflight.VC_DLLS:
                    (d / dll).write_bytes(b'dll')
            (root / 'play' / 'fork' / 'engine.json').write_text(json.dumps({
                'name': 'test', 'source_commit': 'net3', 'sha256': eng_sha,
            }), encoding='utf-8')

            state = launcher_app.LauncherState(
                root,
                client_spawner=lambda cmd, meta: _FailedClientProc(),
                sandbox_server_dir=root / 'sbx',
            )
            res = state.connect_sandbox_client({
                'address': '127.0.0.1:27016',
                'player_name': 'RejectTest',
                'galaxy_mode': 'combined',
            })
            self.assertTrue(res['ok'])
            log_dir = root / 'local' / 'sandbox-client' / 'RejectTest'
            log_dir.mkdir(parents=True, exist_ok=True)
            (log_dir / 'engine.log').write_text(
                'Co-op: connecting to 127.0.0.1:27016\n'
                'Co-op: rejected by host [requires_k2_overlay]: This Combined Galaxy server requires KotOR II: The Sith Lords (--k2game) under C:\\Users\\SecretOwner\\game.\n',
                encoding='utf-8',
            )
            snap = state.snapshot()
            cs = snap['client_status']
            self.assertFalse(cs['running'])
            self.assertEqual(cs['exit_code'], 3)
            self.assertEqual(cs['reject_reason'], 'requires_k2_overlay')
            self.assertIn('KotOR II', cs['error_message'])
            self.assertNotIn('SecretOwner', cs['error_message'])

    def test_start1_launcher_validates_k1_k2_starting_worlds_and_rejects_mismatched_mode_or_missing_k2(self):
        from kotor_player2 import preflight, sandbox as sbx_mod

        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            retail = _make_fake_kotor(Path(tmp) / 'retail-kotor')
            shutil.copytree(retail, root / 'test-install', dirs_exist_ok=True)
            k2 = root / 'games' / 'k2'
            k2.mkdir(parents=True, exist_ok=True)
            for d in ('data', 'lips', 'modules', 'override', 'streammusic', 'streamsounds', 'streamwaves', 'streamvoice', 'texturepacks'):
                (k2 / d).mkdir(exist_ok=True)
            (k2 / 'swkotor2.exe').write_bytes(b'MZ' + b'x' * 128)
            (k2 / 'swkotor2.ini').write_text('[Game]\n', encoding='utf-8')
            (k2 / 'chitin.key').write_bytes(b'KEY V1  ' + b'k' * 128)
            (k2 / 'dialog.tlk').write_bytes(b'TLK V3.0' + b'k' * 128)
            (k2 / 'data' / '2da.bif').write_bytes(b'BIF ' + b'd' * 128)
            (k2 / 'modules' / '301nar.rim').write_bytes(b'RIM ' + b'm' * 128)
            eng_bytes = b'eng-start1'
            eng_sha = __import__('hashlib').sha256(eng_bytes).hexdigest()
            for d in (root / 'play' / 'fork', root / 'play' / 'fork' / 'host', root / 'play' / 'fork' / 'join'):
                d.mkdir(parents=True, exist_ok=True)
                (d / 'engine.exe').write_bytes(eng_bytes)
                for dll in preflight.CORE_ENGINE_DLLS + preflight.VC_DLLS:
                    (d / dll).write_bytes(b'dll')
            (root / 'play' / 'fork' / 'engine.json').write_text(json.dumps({
                'name': 'test', 'source_commit': 'start1', 'sha256': eng_sha,
            }), encoding='utf-8')

            spawned = []

            class _OkProc:
                pid = 51001

                def poll(self):
                    return None

            state = launcher_app.LauncherState(
                root,
                client_spawner=lambda cmd, meta: spawned.append((cmd, meta)) or _OkProc(),
                sandbox_server_dir=root / 'sbx',
            )
            snap = state.snapshot()
            self.assertEqual(len(snap['sandbox']['k1_starting_worlds']), 8)
            self.assertEqual(len(snap['sandbox']['k2_starting_worlds']), 8)
            self.assertEqual(len(sbx_mod.ALL_STARTING_WORLDS), 16)

            server = launcher_app.make_launcher_server(state, port=0)
            threading.Thread(target=server.serve_forever, kwargs=dict(poll_interval=0.05), daemon=True).start()
            try:
                base = f'http://127.0.0.1:{server.server_port}'
                html = urlopen(base + '/', timeout=5).read().decode('utf-8')
                self.assertIn('<optgroup label="KotOR I (8 Worlds)">', html)
                self.assertIn('<optgroup label="KotOR II: TSL (8 Worlds)">', html)
                self.assertIn('Persistent Galaxy', html)
                self.assertIn('id="sbxSrvMaxGalaxyPlayers"', html)
                self.assertIn('max="32"', html)
                self.assertIn('max="128"', html)
                for legacy in ('Standard MMO', 'MMO Slow Burn', 'MMO galaxies', 'Max Players (1–16)'):
                    self.assertNotIn(legacy, html)
                for w in sbx_mod.ALL_STARTING_WORLDS:
                    self.assertIn(f'value="{w["zone_id"]}"', html)
                self.assertIn('(Requires KotOR II install)', html)
                api_state = json.loads(urlopen(base + '/api/state', timeout=5).read().decode('utf-8'))
                self.assertEqual(len(api_state['sandbox']['k1_starting_worlds']), 8)
                self.assertEqual(len(api_state['sandbox']['k2_starting_worlds']), 8)
            finally:
                server.shutdown()
                server.server_close()

            for zid in ('101per', '601dan', '901mal', 'unk_m41aa', 'liv_m99aa'):
                spawned.clear()
                state.game_proc = None
                res = state.connect_sandbox_client({
                    'address': '127.0.0.1:27016',
                    'player_name': 'Tester',
                    'galaxy_mode': 'combined',
                    'start_zone': zid,
                })
                self.assertEqual(res['start_zone'], zid)
                self.assertIn(zid, spawned[0][0])

            # Negative checks: K2 world in K1 mode, K1 world in K2 mode, unknown zone, missing K2 install
            state.game_proc = None
            with self.assertRaisesRegex(ValueError, 'KotOR II|Combined'):
                state.connect_sandbox_client({'address': '127.0.0.1:27016', 'galaxy_mode': 'k1', 'start_zone': '101per'})
            with self.assertRaisesRegex(ValueError, 'KotOR II Only'):
                state.connect_sandbox_client({'address': '127.0.0.1:27016', 'galaxy_mode': 'k2', 'start_zone': 'liv_m99aa'})
            with self.assertRaisesRegex(ValueError, 'Unknown starting zone'):
                state.connect_sandbox_client({'address': '127.0.0.1:27016', 'galaxy_mode': 'combined', 'start_zone': 'coruscant_fake'})

            shutil.rmtree(k2)
            with self.assertRaisesRegex(ValueError, 'KotOR II'):
                state.connect_sandbox_client({'address': '127.0.0.1:27016', 'galaxy_mode': 'combined', 'start_zone': '601dan'})

    def test_load2_telemetry_endpoint_early_abort_and_bug_zip_inclusion(self):
        from kotor_player2 import diagnostics as diag_mod, preflight, sandbox_cluster as sbx_clu, sandbox_server as sbx_srv
        from tools import sandbox_client

        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            retail = _make_fake_kotor(Path(tmp) / 'retail-kotor')
            shutil.copytree(retail, root / 'test-install', dirs_exist_ok=True)
            for seat in ('host', 'join'):
                d = root / 'play' / 'fork' / seat
                for dll in preflight.CORE_ENGINE_DLLS + preflight.VC_DLLS:
                    (d / dll).write_bytes(b'dll')

            # 1. Verify build_dedicated_args & build_client_args attach --load-telemetry when provided.
            cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', port=29111).clean()
            ded_args = sbx_clu.build_dedicated_args(
                root / 'play' / 'fork' / 'host' / 'engine.exe',
                root / 'test-install',
                cfg,
                29112,
                load_telemetry_path=root / 'sbx' / 'load-telemetry-tar_m02aa.ndjson',
            )
            self.assertIn('--load-telemetry', ded_args)
            cli_args = sandbox_client.build_client_args(
                root / 'play' / 'fork' / 'join' / 'engine.exe',
                root / 'test-install',
                'Tester',
                '127.0.0.1:29111',
                visible=False,
                load_telemetry_path=root / 'sbx' / 'load-telemetry-client.ndjson',
            )
            self.assertIn('--load-telemetry', cli_args)

            # 2. Verify wait_for_dedicated_world aborts immediately (< 1s) when telemetry records fatal.
            sbx_dir = root / 'sbx'
            sbx_dir.mkdir(parents=True, exist_ok=True)
            fatal_nd = sbx_dir / 'load-telemetry-tar_m02aa.ndjson'
            fatal_nd.write_text(
                json.dumps(dict(
                    ts_ms=12, kind='fatal', stage='load_module',
                    resource='zzz_missing.rim', source='archive',
                    loaded_count=10, missing_count=1, error_count=1, ms=0.0,
                    fatal=True, detail=r'C:\Users\SecretPlayer\Desktop\zzz_missing.rim missing',
                )) + '\n',
                encoding='utf-8',
            )

            class _NeverCalledChannel:
                def state(self, *_):
                    return {}

                def cmd(self, *_):
                    return {}

            t0 = time.monotonic()
            with self.assertRaisesRegex(RuntimeError, 'zzz_missing\\.rim'):
                sbx_clu.wait_for_dedicated_world(_NeverCalledChannel(), 'tar_m02aa', timeout=30.0, telemetry_path=fatal_nd)
            self.assertLess(time.monotonic() - t0, 2.0)

            # 3. Verify HTTP /api/sandbox/load-events cursor pagination, scrubbing, and partial line safety.
            srv_nd = fatal_nd
            srv_nd.write_text(
                '\n'.join([
                    json.dumps(dict(ts_ms=1, kind='stage', stage='init', resource='', source='', loaded_count=0, missing_count=0, error_count=0, ms=0.0, fatal=False, detail='boot')),
                    json.dumps(dict(ts_ms=5, kind='file_loaded', stage='mount_k1', resource='chitin.key', source='archive_key', loaded_count=1, missing_count=0, error_count=0, ms=2.1, fatal=False, detail='')),
                    json.dumps(dict(ts_ms=9, kind='file_missing', stage='load_module', resource='opt_tex.tpc', source='texture', loaded_count=40, missing_count=1, error_count=0, ms=0.0, fatal=False, detail=r'C:\Users\SecretPlayer\opt_tex.tpc')),
                ]) + '\n{"truncated_partial": true',
                encoding='utf-8',
            )
            state = launcher_app.LauncherState(root, sandbox_server_dir=sbx_dir)
            server = launcher_app.make_launcher_server(state, port=0)
            threading.Thread(target=server.serve_forever, kwargs=dict(poll_interval=0.05), daemon=True).start()
            try:
                base = f'http://127.0.0.1:{server.server_port}'
                hdrs = {'X-Launcher-Token': state.csrf_token}
                res1 = json.loads(urlopen(Request(f'{base}/api/sandbox/load-events?source=server&cursor=0', headers=hdrs), timeout=5).read().decode('utf-8'))
                self.assertTrue(res1['ok'])
                self.assertEqual(res1['stage'], 'load_module')
                self.assertEqual(res1['loaded_count'], 40)
                self.assertEqual(res1['missing_count'], 1)
                self.assertEqual(len(res1['events']), 3)
                self.assertEqual(res1['next_cursor'], 3)
                self.assertNotIn('SecretPlayer', json.dumps(res1))

                # Append 4th event and confirm incremental cursor fetch only returns the new event.
                with srv_nd.open('a', encoding='utf-8') as f:
                    f.write('\n' + json.dumps(dict(ts_ms=15, kind='ready', stage='ready', resource='tar_m02aa', source='', loaded_count=120, missing_count=1, error_count=0, ms=0.0, fatal=False, detail='ready')) + '\n')
                res2 = json.loads(urlopen(Request(f'{base}/api/sandbox/load-events?source=server&cursor=3', headers=hdrs), timeout=5).read().decode('utf-8'))
                self.assertEqual(len(res2['events']), 1)
                self.assertEqual(res2['events'][0]['kind'], 'ready')
                self.assertTrue(res2['ready'])
                self.assertEqual(res2['next_cursor'], 4)

                # Bad cursor returns 400.
                with self.assertRaises(HTTPError) as ctx:
                    urlopen(Request(f'{base}/api/sandbox/load-events?source=server&cursor=abc', headers=hdrs), timeout=5)
                self.assertEqual(ctx.exception.code, 400)
            finally:
                server.shutdown()
                server.server_close()

            # 4. Verify bug-report ZIP includes scrubbed load-telemetry NDJSON.
            exported = diag_mod.export_bug_report_zip(root, note='load2 check', server_dir=sbx_dir)
            zpath = Path(tmp) / 'mod' / 'local' / 'bug-reports' / exported['filename']
            if not zpath.is_file():
                zpath = sbx_dir / 'bug-reports' / exported['filename']
            self.assertTrue(zpath.is_file())
            with zipfile.ZipFile(zpath) as zf:
                names = zf.namelist()
                self.assertIn('logs/load-telemetry-tar_m02aa.ndjson', names)
                nd_body = zf.read('logs/load-telemetry-tar_m02aa.ndjson').decode('utf-8')
                self.assertNotIn('SecretPlayer', nd_body)
                self.assertIn('opt_tex.tpc', nd_body)

    def test_sw5e_optional_host_rules_persist_cli_preview_and_ui_bounds(self):
        from unittest import mock
        from kotor_player2 import sandbox_server as sbx_srv
        from tools import sandbox_server as sbx_cli

        class _FakeProc:
            pid = 42499

            def poll(self):
                return None

            def wait(self, timeout=None):
                return 0

            def terminate(self):
                pass

        # 1. Defaults stay False and presets never silently flip SW5e optional rules on.
        default_cfg = sbx_srv.SandboxServerConfig().clean()
        self.assertFalse(default_cfg.gear_attunement_enabled)
        self.assertFalse(default_cfg.species_traits)
        self.assertFalse(default_cfg.alignment_boons)
        for pname in ('standard', 'hardcore', 'fast-progression', 'raid-night'):
            p_cfg = sbx_srv.apply_server_preset(sbx_srv.SandboxServerConfig(), pname)
            self.assertFalse(p_cfg.gear_attunement_enabled, msg=pname)
            self.assertFalse(p_cfg.species_traits, msg=pname)
            self.assertFalse(p_cfg.alignment_boons, msg=pname)

        # 2. Launcher UI HTML exposes SW5e checkboxes & aligns CFG-2 min/max input bounds to clean().
        html = (ROOT / 'kotor_player2' / 'launcher_ui.html').read_text(encoding='utf-8')
        for elem_id in ('sbxSrvGearAttunement', 'sbxSrvSpeciesTraits', 'sbxSrvAlignmentBoons'):
            self.assertIn(f'id="{elem_id}"', html)
        self.assertIn('id="sbxSrvEnemyHp" type="number" min="0.25" max="10"', html)
        self.assertIn('id="sbxSrvBossHp" type="number" min="2" max="12"', html)
        self.assertIn('id="sbxSrvCreditMult" type="number" min="0.25" max="10"', html)
        self.assertIn('id="sbxSrvStartCredits" type="number" min="0" max="100000"', html)

        # 3. tools/sandbox_server.py CLI exposes & applies --gear-attunement / --species-traits / --alignment-boons.
        help_res = subprocess.run(
            [sys.executable, str(ROOT / 'tools' / 'sandbox_server.py'), '--help'],
            capture_output=True, text=True, check=True,
        )
        for flag in ('--gear-attunement', '--species-traits', '--alignment-boons'):
            self.assertIn(flag, help_res.stdout)

        captured = []
        with mock.patch.object(
            sbx_cli, 'ping_ai_backend',
            side_effect=lambda _r, d: (captured.append(dict(d)), {'ok': True})[1],
        ):
            rc = sbx_cli.main(['--gear-attunement', '--species-traits', '--alignment-boons', '--ping-ai'])
        self.assertEqual(rc, 0)
        self.assertTrue(captured[0]['gear_attunement_enabled'])
        self.assertTrue(captured[0]['species_traits'])
        self.assertTrue(captured[0]['alignment_boons'])

        # 4. LauncherState.start_sandbox_server + /api/state persist rules & render CLI preview flags accurately.
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            retail = _make_fake_kotor(Path(tmp) / 'retail-kotor')
            shutil.copytree(retail, root / 'test-install', dirs_exist_ok=True)
            state = launcher_app.LauncherState(
                root,
                server_spawner=lambda cmd, cfg_path: _FakeProc(),
                sandbox_server_dir=root / 'sbx',
            )
            try:
                out_on = state.start_sandbox_server(dict(
                    galaxy_mode='k1',
                    preset='hardcore',
                    gear_attunement_enabled=True,
                    species_traits=True,
                    alignment_boons=True,
                ))
                self.assertTrue(out_on['ok'])
                saved_on = out_on['server']['config']
                self.assertTrue(saved_on['gear_attunement_enabled'])
                self.assertTrue(saved_on['species_traits'])
                self.assertTrue(saved_on['alignment_boons'])
                for flag in ('--gear-attunement', '--species-traits', '--alignment-boons'):
                    self.assertIn(flag, out_on['server']['cli_preview'])
                state.stop_sandbox_server()

                out_off = state.start_sandbox_server(dict(
                    galaxy_mode='k1',
                    gear_attunement_enabled=False,
                    species_traits=False,
                    alignment_boons=False,
                ))
                self.assertTrue(out_off['ok'])
                for flag in ('--gear-attunement', '--species-traits', '--alignment-boons'):
                    self.assertNotIn(flag, out_off['server']['cli_preview'])
            finally:
                state.stop_sandbox_server()

    def test_society_sim_opt_in_launcher_cli_and_availability(self):
        import os
        from unittest import mock
        from kotor_player2 import sandbox_server as sbx_srv
        from tools import sandbox_server as sbx_cli

        class _FakeProc:
            pid = 42511

            def poll(self):
                return None

            def wait(self, timeout=None):
                return 0

            def terminate(self):
                pass

        # 1. Defaults stay False and presets keep society_sim_enabled=False.
        default_cfg = sbx_srv.SandboxServerConfig().clean()
        self.assertFalse(default_cfg.society_sim_enabled)
        for pname in ('standard', 'hardcore', 'fast-progression', 'raid-night'):
            p_cfg = sbx_srv.apply_server_preset(sbx_srv.SandboxServerConfig(), pname)
            self.assertFalse(p_cfg.society_sim_enabled, msg=pname)

        # 2. Launcher UI exposes Society Sim opt-in checkbox and status pill.
        html = (ROOT / 'kotor_player2' / 'launcher_ui.html').read_text(encoding='utf-8')
        for elem_id in ('sbxSocietySimBox', 'sbxSrvSocietySim', 'sbxSrvSocietySimStatus'):
            self.assertIn(f'id="{elem_id}"', html)

        # 3. tools/sandbox_server.py CLI exposes & applies --society-sim and --society-sim-binary.
        help_res = subprocess.run(
            [sys.executable, str(ROOT / 'tools' / 'sandbox_server.py'), '--help'],
            capture_output=True, text=True, check=True,
        )
        for flag in ('--society-sim', '--society-sim-binary'):
            self.assertIn(flag, help_res.stdout)

        captured = []
        with mock.patch.object(
            sbx_cli, 'ping_ai_backend',
            side_effect=lambda _r, d: (captured.append(dict(d)), {'ok': True})[1],
        ):
            rc = sbx_cli.main(['--society-sim', '--ping-ai'])
        self.assertEqual(rc, 0)
        self.assertTrue(captured[0]['society_sim_enabled'])

        # 4. LauncherState availability exposes boolean-only status (no paths) + persists toggle.
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            retail = _make_fake_kotor(Path(tmp) / 'retail-kotor')
            shutil.copytree(retail, root / 'test-install', dirs_exist_ok=True)
            state = launcher_app.LauncherState(
                root,
                server_spawner=lambda cmd, cfg_path: _FakeProc(),
                sandbox_server_dir=root / 'sbx',
            )
            try:
                clean_env = {k: v for k, v in os.environ.items() if k != 'KOTOR_SOCIETY_SIM_DLL'}
                with mock.patch.dict(os.environ, clean_env, clear=True):
                    snap_missing = state.sandbox_server_snapshot()
                    avail_missing = snap_missing['society_sim']
                    self.assertEqual(set(avail_missing.keys()), {'ready', 'has_binary', 'has_dotnet'})
                    for k, v in avail_missing.items():
                        self.assertIsInstance(v, bool, msg=k)
                    self.assertFalse(avail_missing['has_binary'])
                    self.assertFalse(avail_missing['ready'])

                    dll_dir = root / 'local' / 'society_sim'
                    dll_dir.mkdir(parents=True, exist_ok=True)
                    (dll_dir / 'SocietySim.Cli.dll').write_bytes(b'stub-dll')
                    snap_staged = state.sandbox_server_snapshot()
                    avail_staged = snap_staged['society_sim']
                    self.assertEqual(set(avail_staged.keys()), {'ready', 'has_binary', 'has_dotnet'})
                    self.assertTrue(avail_staged['has_binary'])
                    self.assertEqual(avail_staged['ready'], avail_staged['has_dotnet'])

                out_on = state.start_sandbox_server(dict(
                    galaxy_mode='k1',
                    preset='standard',
                    society_sim_enabled=True,
                ))
                self.assertTrue(out_on['ok'])
                self.assertTrue(out_on['server']['config']['society_sim_enabled'])
                self.assertIn('--society-sim', out_on['server']['cli_preview'])
                state.stop_sandbox_server()

                out_off = state.start_sandbox_server(dict(
                    galaxy_mode='k1',
                    society_sim_enabled=False,
                ))
                self.assertTrue(out_off['ok'])
                self.assertFalse(out_off['server']['config']['society_sim_enabled'])
                self.assertNotIn('--society-sim', out_off['server']['cli_preview'])
            finally:
                state.stop_sandbox_server()

class TestRestartCheckpoint(unittest.TestCase):
    def test_no_control_keeps_running_server_and_update_untouched(self):
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as folder:
            state = Mock(_lock=threading.RLock(), sandbox_server_dir=Path(folder), _local_rcon_fn=None)
            state.sandbox_server_proc.poll.return_value = None
            state.start_sandbox_server.return_value = dict(ok=True)
            state.updater.apply_update.return_value = dict(ok=True)
            state.updater.is_git_checkout.return_value = True
            for method in (launcher_app.LauncherState.restart_sandbox_server,
                           launcher_app.LauncherState.apply_github_update):
                with self.assertRaisesRegex(ValueError, 'checkpoint'):
                    method(state)
                state.stop_sandbox_server.assert_not_called()
                state.updater.apply_update.assert_not_called()
                state.start_sandbox_server.assert_not_called()

    def test_no_control_allows_starting_a_stopped_server(self):
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as folder:
            state = Mock(_lock=threading.RLock(), sandbox_server_dir=Path(folder),
                         _local_rcon_fn=None, sandbox_server_proc=None)
            state.start_sandbox_server.return_value = dict(ok=True)
            self.assertTrue(launcher_app.LauncherState.restart_sandbox_server(state)['ok'])
            state.start_sandbox_server.assert_called_once_with({})


if __name__ == '__main__':
    unittest.main()
