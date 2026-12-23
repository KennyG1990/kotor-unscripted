"""Unit tests for Wave 6 Setup & Launcher foundations:
- `kotor_player2/hype_deck.py` (16-slide convention hype deck & media verification)
- `kotor_player2/games.py` (KotOR 1 active + KotOR 2 Coming Soon multi-game profiles)
- `kotor_player2/install.py` (smooth `on_progress` real-time callback compatibility)
- `kotor_player2/preflight.py` (5-point post-install & pre-launch AI/voice readiness gate + negative checks)
"""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kotor_player2 import games, hype_deck, install, preflight  # noqa: E402
from kotor_player2.player2 import Player2Error  # noqa: E402


def _make_fake_kotor(folder, *, second=False):
    folder = Path(folder)
    for name in ('chitin.key', 'dialog.tlk', 'swkotor2.exe' if second else 'swkotor.exe'):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b'k' * 2048)
    for name in ('data/2da.bif', 'modules/end_m01aa.rim'):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b'd' * 1024)
    return folder


def _make_fake_mod_root(root, *, with_game=True, bad_sha=False):
    root = Path(root)
    engine_bytes = b'fake-engine-binary-payload-v1'
    sha = hashlib.sha256(engine_bytes).hexdigest()
    for seat in ('host', 'join'):
        seat_dir = root / 'play' / 'fork' / seat
        seat_dir.mkdir(parents=True, exist_ok=True)
        (seat_dir / 'engine.exe').write_bytes(engine_bytes)
        for dll in preflight.CORE_ENGINE_DLLS + preflight.VC_DLLS:
            (seat_dir / dll).write_bytes(b'dll')
    manifest = dict(
        name='KotOR: Unscripted test build',
        sha256=('0' * 64) if bad_sha else sha,
        source_commit='4966840abcdef',
        party_seats=1,
        guest_brain=True,
    )
    (root / 'play' / 'fork' / 'engine.json').write_text(json.dumps(manifest), encoding='utf-8')
    (root / 'player2-game.json').write_text(
        json.dumps(dict(game='KotOR: Unscripted', game_client_id='11111111-2222-3333-4444-555555555555')),
        encoding='utf-8',
    )
    if with_game:
        _make_fake_kotor(root / 'test-install', second=False)
    return root


class HypeDeckTests(unittest.TestCase):
    def test_sixteen_slides_exist_with_convention_copy_and_media(self):
        slides = hype_deck.slides_payload('/slides/')
        self.assertEqual(len(slides), 16)
        kinds = {s['kind'] for s in slides}
        self.assertEqual(kinds, {'art', 'gameplay'})
        for s in slides:
            self.assertTrue(s['headline'].endswith(('?', '!')))
            self.assertGreaterEqual(len(s['pitch']), 60)
            self.assertTrue(s['url'].startswith('/slides/slide-'))
        self.assertEqual(hype_deck.verify_slide_assets(), [])


class MultiGameProfileTests(unittest.TestCase):
    def test_k1_active_and_k2_active_profiles(self):
        k1 = games.profile_for('k1')
        k2 = games.profile_for('k2')
        self.assertTrue(k1['enabled'])
        self.assertEqual(k1['status'], 'active')
        self.assertTrue(k2['enabled'])
        self.assertEqual(k2['status'], 'active')
        self.assertEqual(k2['steam_app'], '208580')

    def test_k1_and_k2_source_validation_distinguishes_games(self):
        with tempfile.TemporaryDirectory() as tmp:
            k1_dir = _make_fake_kotor(Path(tmp) / 'swkotor', second=False)
            k2_dir = _make_fake_kotor(Path(tmp) / 'swkotor2', second=True)
            self.assertIsNone(games.check_game_source('k1', k1_dir))
            self.assertIsNone(games.check_game_source('k2', k2_dir))
            self.assertIn('II', games.check_game_source('k1', k2_dir))
            self.assertIn('first', games.check_game_source('k2', k1_dir))

    def test_catalog_snapshot_reports_copied_and_detected_states(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod', with_game=True)
            retail_k2 = _make_fake_kotor(Path(tmp) / 'GOG' / 'KotOR2', second=True)
            reg = lambda path, val: str(retail_k2) if '1421404581' in path else None  # noqa: E731
            snap = games.catalog_snapshot(root, env={}, registry=reg)
            self.assertEqual(len(snap), 2)
            self.assertTrue(snap[0]['copied'])
            self.assertEqual(snap[1]['id'], 'k2')
            self.assertEqual(snap[1]['retail_detected'], str(retail_k2))


class SmoothInstallProgressTests(unittest.TestCase):
    def test_copy_game_emits_structured_on_progress_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = _make_fake_kotor(Path(tmp) / 'retail')
            dst = Path(tmp) / 'mod' / 'test-install'
            dst.parent.mkdir(parents=True)
            events = []
            res = install.copy_game(src, dst, progress=lambda _: None, on_progress=events.append)
            self.assertEqual(res['files'], 5)
            self.assertGreaterEqual(len(events), 3)
            self.assertEqual(events[0]['phase'], 'starting')
            self.assertEqual(events[-1]['phase'], 'done')
            self.assertEqual(events[-1]['files_done'], events[-1]['files_total'])
            self.assertEqual(events[-1]['bytes_done'], events[-1]['bytes_total'])


class PreflightGateTests(unittest.TestCase):
    def test_active_installation_owns_every_player2_check(self):
        import io
        import os
        from unittest.mock import patch
        from kotor_player2.player2 import Player2Client
        from kotor_player2.voice import VoiceClient

        calls = []
        reply = dict(choices=[dict(message=dict(content='{"ready":true,"line":"Ready."}'))])

        class LocalApp:
            def open(self, request, timeout):
                endpoint = request.full_url.split('/v1/')[-1]
                calls.append((endpoint, request.get_header('Player2-game-key')))
                payload = {'health': dict(client_version='test'), 'joules': dict(joules=345),
                           'tts/voices': [], 'chat/completions': reply}[endpoint]
                return io.BytesIO(json.dumps(payload).encode('utf-8'))

        app = LocalApp()
        with tempfile.TemporaryDirectory() as tmp, patch('urllib.request.build_opener', return_value=app), \
                patch.object(os, 'environ', dict(os.environ, KOTOR_PLAYER2_BACKEND='player2',
                                                 APPDATA=tmp, KOTOR_PLAYER2_AI_PROFILE='')):
            root = _make_fake_mod_root(Path(tmp) / 'mod', with_game=True)
            game = json.loads((root / 'player2-game.json').read_text(encoding='utf-8'))['game_client_id']
            for deep in (False, True):
                with self.subTest(deep=deep):
                    calls.clear()
                    result = preflight.run_preflight(
                        root, deep_ai=deep,
                        client_factory=lambda gid, root: Player2Client(gid, root=root, opener=app),
                        voice_client_factory=lambda: VoiceClient(opener=app),
                    )
                    expected = ['health', 'joules', 'tts/voices'] + (['chat/completions'] if deep else [])
                    self.assertEqual([path for path, _ in calls], expected)
                    self.assertTrue(all(gid == game for _, gid in calls))
                    self.assertEqual(result['checks'][-1]['joules'], 345)
                    self.assertTrue(result['thumbs_up'])

    def test_all_five_checks_give_thumbs_up_when_healthy_and_deep_verified(self):
        class HealthyClient:
            last_model = 'openai/gpt-oss-120b'

            def __init__(self, gid, root=None):
                self.gid = gid

            def health(self):
                return '0.2.19'

            def _structured_call(self, messages, name, schema, resource, check, **kwargs):
                return check(dict(ready=True, line='All thrusters green, Captain.'))

        class HealthyVoices:
            def list_voices(self, gid):
                return [dict(id='v1', name='Amelia', gender='female', language='en_GB')]

        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod', with_game=True)
            report = preflight.run_preflight(
                root,
                deep_ai=True,
                client_factory=HealthyClient,
                balance_fn=lambda: 4850.0,
                voice_client_factory=HealthyVoices,
            )
            self.assertTrue(report['all_passed'])
            self.assertTrue(report['thumbs_up'])
            self.assertEqual([c['status'] for c in report['checks']], ['pass', 'pass', 'pass', 'pass', 'pass'])
            ai_check = report['checks'][4]
            self.assertEqual(ai_check['answering_model'], 'openai/gpt-oss-120b')
            self.assertIn('All thrusters green', ai_check['sample_line'])
            self.assertEqual(ai_check['voice_count'], 1)

    def test_negative_gates_block_thumbs_up_on_bad_sha_missing_game_or_dead_ai(self):
        class DeadClient:
            def __init__(self, gid, root=None):
                pass

            def health(self):
                raise Player2Error('Player2 app is not reachable. Start it and sign in.')

        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod', with_game=False, bad_sha=True)
            report = preflight.run_preflight(
                root,
                deep_ai=False,
                client_factory=DeadClient,
                balance_fn=lambda: None,
            )
            self.assertFalse(report['all_passed'])
            self.assertFalse(report['thumbs_up'])
            by_id = {c['id']: c for c in report['checks']}
            self.assertEqual(by_id['engine_integrity']['status'], 'fail')
            self.assertEqual(by_id['game_data']['status'], 'needs_setup')
            self.assertEqual(by_id['ai_service']['status'], 'fail')


if __name__ == '__main__':
    unittest.main()
