"""The player package (tools/package.py): the game's Player2 Game Client ID ships and a new player's profile takes it
(Ken, 2026-11-22), every library ships with its licence, and the launcher warns when the model service can't be
reached."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from kotor_player2.player2 import Player2Error, shipped_game_id  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

GAME = '01234567-89ab-cdef-0123-456789abcdef'


def tool(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'tools' / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


package = tool('package')
companion = tool('companion')


class PackageBoundary(unittest.TestCase):
    def test_multiplayer_runtime_ships_without_test_clients(self):
        def included(relative):
            path = Path(relative)
            return relative in package.FILES or any(path.is_relative_to(root) for root in package.TREES)

        for name in ('tools/launcher.py', 'tools/sandbox_client.py', 'tools/sandbox_server.py',
                     'play/fork/host/engine.exe', 'play/fork/join/engine.exe'):
            self.assertTrue(included(name), name)
        for name in ('tests/test_package.py', 'tools/hidden_clients.py', 'tools/mmo_crafting_live_probe.py',
                     'tools/vendor_purchase_hidden_check.py', 'tools/mmo_conquest_headless_harness.py'):
            self.assertFalse(included(name), name)


class TheGameClientId(unittest.TestCase):
    def test_given_or_refused(self):
        self.assertEqual(package.game_client_id(GAME.upper()), GAME)
        with mock.patch.object(package, 'ROOT', Path(tempfile.gettempdir()) / 'no-such-lab'):
            with self.assertRaises(SystemExit):
                package.game_client_id(None)
        with self.assertRaises(SystemExit):
            package.game_client_id('not-an-id')

    def test_registration_overrides_the_profile_without_changing_saved_identity(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(shipped_game_id(root), '')
            (Path(root) / 'player2-game.json').write_text(json.dumps(dict(game_client_id=GAME)), encoding='utf-8')
            self.assertEqual(shipped_game_id(root), GAME)
            store = ProfileStore(Path(root) / 'local' / 'p.json')
            self.assertEqual(companion.take_shipped_id(store, Path(root)), GAME)
            other = 'fedcba98-7654-3210-fedc-ba9876543210'
            store = ProfileStore(store.path)
            store.configure({'game_client_id': other})
            self.assertEqual(companion.take_shipped_id(store, Path(root)), GAME)
            self.assertEqual(ProfileStore(store.path).snapshot()['game_client_id'], other)

    def test_a_broken_file_is_no_id(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / 'player2-game.json').write_text('{"game_client_id": "x"}', encoding='utf-8')
            self.assertEqual(shipped_game_id(root), '')

    def test_the_id_file_is_not_forbidden_but_keys_and_profiles_are(self):
        self.assertFalse(package.forbidden(Path(package.GAME_FILE)))
        for name in ('profile.json', 'locker.json', 'locker-session.json', 'openrouter.json'):
            self.assertTrue(package.forbidden(Path(name)), name)


class BeforeTheGameStarts(unittest.TestCase):
    def test_a_line_when_the_service_is_unreachable_and_none_when_it_answers(self):
        class Down:
            def __init__(self, game_id, root=None):
                pass

            def health(self):
                raise Player2Error('Player2 app is not reachable. Start it and sign in.')

        class Up(Down):
            def health(self):
                return '1.0'
        with mock.patch('builtins.print'):
            line = companion.say_if_unreachable(GAME, client=Down)
        self.assertIn('Set up OpenRouter', line)
        self.assertIsNone(companion.say_if_unreachable(GAME, client=Up))


class Licences(unittest.TestCase):
    def engine(self, root):
        source = Path(root) / 'engine'
        (source / 'extern' / 'glm').mkdir(parents=True)
        for name in ('COPYING', 'NOTICE.md', 'CONTRIBUTORS'):
            (source / name).write_text(name, encoding='utf-8')
        (source / 'extern' / 'glm' / 'copying.txt').write_text('glm', encoding='utf-8')
        share = Path(root) / 'share'
        for port in ('sdl3', 'ffmpeg'):
            (share / port).mkdir(parents=True)
            (share / port / 'copyright').write_text(port, encoding='utf-8')
            (share / port / 'vcpkg.spdx.json').write_text(json.dumps(dict(packages=[dict(versionInfo='1.0',
                                                                                         licenseConcluded='Zlib')])))
        target = Path(root) / 'pkg'
        for folder in package.ENGINE_FOLDERS:
            (target / folder).mkdir(parents=True)
            for dll in ('SDL3.dll', 'avcodec-63.dll', 'vcruntime140.dll'):
                (target / folder / dll).write_bytes(b'')
        return source, share, target

    def test_each_library_its_licence_and_an_index(self):
        with tempfile.TemporaryDirectory() as root:
            source, share, target = self.engine(root)
            with mock.patch.object(package, 'ENGINE_SOURCE', source), mock.patch.object(package, 'vcpkg_share',
                                                                                         lambda: share):
                rows = package.gather_licences(target, python_bundled=True, vc_bundled=package.VC_RUNTIME)
            out = target / 'LICENSES'
            for name in ('engine-GPL-3.0.txt', 'engine-NOTICE.md', 'engine-extern-glm-copying.txt', 'sdl3.txt',
                         'ffmpeg.txt', 'Microsoft-Visual-C++-runtime.txt', 'THIRD-PARTY.txt'):
                self.assertTrue((out / name).is_file(), name)
            index = (out / 'THIRD-PARTY.txt').read_text(encoding='utf-8')
            for words in ('GPL-3.0', 'FFmpeg (LGPL build) 1.0', 'LGPL-2.1-or-later', 'PSF-2.0', 'https://github.com/libsdl-org/SDL',
                          'The companion program', 'KennyG1990'):
                self.assertIn(words, index)
            self.assertTrue((out / 'companion-GPL-3.0.txt').is_file())
            self.assertEqual(sum(1 for r in rows if r[2] == 'ffmpeg.txt'), 1)

    def test_the_lgpl_libraries_source_goes_beside_the_package_and_a_missing_one_stops_the_build(self):
        with tempfile.TemporaryDirectory() as root:
            source, share, target = self.engine(root)
            downloads = Path(root) / 'downloads'
            downloads.mkdir()
            sources = Path(root) / 'sources'
            with mock.patch.object(package, 'ENGINE_SOURCE', source), \
                    mock.patch.object(package, 'vcpkg_share', lambda: share), \
                    mock.patch.object(package, 'vcpkg_downloads', lambda: downloads):
                with self.assertRaises(SystemExit) as stopped:
                    package.gather_licences(target, sources=sources, vc_bundled=package.VC_RUNTIME)
                self.assertIn('FFmpeg', str(stopped.exception))
                (downloads / 'ffmpeg-ffmpeg-n1.0.tar.gz').write_bytes(b'src')
                package.gather_licences(target, sources=sources, vc_bundled=package.VC_RUNTIME)
            self.assertTrue((sources / 'ffmpeg-ffmpeg-n1.0.tar.gz').is_file())
            self.assertIn('attached to this package', (target / 'LICENSES' / 'THIRD-PARTY.txt').read_text(encoding='utf-8'))

    def test_the_lab_is_gpl(self):
        self.assertIn('GNU GENERAL PUBLIC LICENSE', (ROOT / 'LICENSE').read_text(encoding='utf-8'))
        self.assertIn('version 3', (ROOT / 'kotor_player2' / '__init__.py').read_text(encoding='utf-8'))

    def test_a_library_with_no_known_licence_stops_the_build(self):
        with tempfile.TemporaryDirectory() as root:
            source, share, target = self.engine(root)
            (target / 'play/fork/host/mystery.dll').write_bytes(b'')
            with mock.patch.object(package, 'ENGINE_SOURCE', source), mock.patch.object(package, 'vcpkg_share',
                                                                                         lambda: share):
                with self.assertRaises(SystemExit) as stopped:
                    package.gather_licences(target)
            self.assertIn('mystery.dll', str(stopped.exception))

    def test_every_library_the_engine_ships_today_is_known(self):
        host = ROOT / 'play/fork/host'
        if not host.is_dir():
            self.skipTest('no staged engine here')
        for dll in host.glob('*.dll'):
            if dll.name.lower() not in package.VC_RUNTIME:
                self.assertIsNotNone(package.library_of(dll), dll.name)

    def test_resolve_release_tag_defaults_to_latest_git_tag_and_allows_override(self):
        auto_tag = package._resolve_release_tag()
        self.assertTrue(auto_tag.startswith('v0.'))
        self.assertEqual(package._resolve_release_tag('v9.9.9-custom'), 'v9.9.9-custom')
        with mock.patch.object(package.subprocess, 'run', side_effect=OSError('no git')):
            self.assertEqual(package._resolve_release_tag(), 'v0.6.0-rc1')


if __name__ == '__main__':
    unittest.main()
