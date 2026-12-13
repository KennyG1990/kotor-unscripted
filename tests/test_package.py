"""The player package (tools/package.py): the game's Player2 Game Client ID ships and a new player's profile takes it
(Ken, 2026-11-22), every library ships with its licence, and the launcher warns when the model service can't be
reached."""
import hashlib
import importlib.util
import struct
import zipfile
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


class PackageRetry(unittest.TestCase):
    """Never run a real installer or use staged game files for rebuild checks."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name) / 'fixture'
        self.out = Path(temp.name) / 'output'
        self.target = self.out / f'{package.NAME}-v1.2.3'
        self.archive = self.out / (self.target.name + '.zip')
        self.sources = self.out / (self.target.name + '-sources')
        self.setup = package.setup_exe_path(self.out, 'v1.2.3')
        for name in (*package.FILES, 'LICENSE', 'kotor_player2/install_repair.py',
                     'play/fork/host/engine.exe', 'play/fork/join/engine.exe'):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'fixture')
        manifest = dict(sha256=hashlib.sha256(b'fixture').hexdigest(), source_commit='a' * 40)
        (root / 'play/fork/engine.json').write_text(json.dumps(manifest), encoding='utf-8')
        self.enterContext(mock.patch.object(package, 'ROOT', root))
        self.enterContext(mock.patch.object(package, 'vcpkg_share', return_value=None))

    def build(self, **overrides):
        options = dict(version='v1.2.3', game_id=GAME, launcher_exe=False,
                       lab_commit='b' * 40, release_tag='v1.2.3')
        return package.build(self.out, **{**options, **overrides})

    def test_preserves_played_portable_copy_even_if_next_build_fails(self):
        save = self.target / 'test-install' / 'saves' / 'traveller' / 'savegame.sav'
        save.parent.mkdir(parents=True)
        save.write_bytes(b'progress')
        with mock.patch.object(package, 'gather_licences', side_effect=SystemExit('later failure')) as gather:
            with self.assertRaises(SystemExit):
                self.build()
        self.assertTrue(save.is_file(), 'Existing player save disappeared during repackaging')
        self.assertEqual(save.read_bytes(), b'progress')
        gather.assert_not_called()

    def test_prior_siblings_each_stop_before_creating_any_output(self):
        for old in (self.sources / 'library.tar.gz', self.archive, self.setup):
            with self.subTest(name=old.name):
                old.parent.mkdir(parents=True, exist_ok=True)
                old.write_bytes(b'original')
                with self.assertRaisesRegex(SystemExit, 'fresh --out'):
                    self.build()
                self.assertFalse(self.target.exists())
                self.assertEqual(old.read_bytes(), b'original')
                old.unlink()
                if old.parent == self.sources:
                    self.sources.rmdir()

    def test_interrupted_output_is_retained_and_fresh_retry_works(self):
        with mock.patch.object(package, 'gather_licences', side_effect=OSError('copy interrupted')):
            with self.assertRaisesRegex(OSError, 'interrupted'):
                self.build()
        self.assertTrue(self.target.is_dir())
        self.assertFalse(self.archive.exists())
        with self.assertRaisesRegex(SystemExit, 'fresh --out'):
            self.build()
        self.out = self.out.parent / 'retry'
        target, archive, _, size, sources = self.build()
        self.assertGreater(size, 0)
        self.assertEqual(archive.name, self.archive.name)
        self.assertEqual(sources.name, self.sources.name)
        with zipfile.ZipFile(archive) as packed:
            self.assertIsNone(packed.testzip())
            self.assertEqual({path.relative_to(target.parent).as_posix() for path in target.rglob('*')
                              if path.is_file()}, {name for name in packed.namelist() if not name.endswith('/')})
            self.assertEqual(packed.read(target.name + '/kotor_player2/install_repair.py'), b'fixture')

    def test_zip_created_during_assembly_is_preserved(self):
        def arrive(*args, **kwargs):
            self.archive.write_bytes(b'other build')

        with mock.patch.object(package, 'gather_licences', side_effect=arrive):
            with self.assertRaises((FileExistsError, SystemExit)):
                self.build()
        self.assertEqual(self.archive.read_bytes(), b'other build')

    def test_no_launcher_never_reports_unrelated_setup(self):
        def arrive(*args, **kwargs):
            self.setup.write_bytes(b'unrelated')

        with mock.patch.object(package, 'gather_licences', side_effect=arrive), \
                mock.patch('builtins.print') as output:
            result = package.main(['--out', str(self.out), '--version', 'v1.2.3', '--no-launcher-exe',
                                   '--no-python', '--no-vc-runtime', '--game-client-id', GAME,
                                   '--lab-commit', 'b' * 40, '--release-tag', 'v1.2.3'])
        self.assertEqual(result, 0)
        self.assertEqual(self.setup.read_bytes(), b'unrelated')
        self.assertNotIn('Installer EXE:', str(output.call_args_list))

    def test_fresh_release_names_and_one_archive_root(self):
        from tools.launcher_exe import build_exe

        def stub(path):
            path.write_bytes(b'stub')
            return path

        with mock.patch.object(build_exe, 'compile_launcher_exe', side_effect=stub):
            target, archive, _, _, sources = self.build(launcher_exe=True)
        self.assertEqual((target, archive, sources), (self.target, self.archive, self.sources))
        self.assertEqual(tool('publish_release').collect_release_assets(self.out, 'v1.2.3'),
                         [self.setup, self.archive])
        from tools.package_pair import check_pair
        check_pair(self.setup, self.archive, 'v1.2.3', 'b' * 40)
        self.assertEqual(self.setup.read_bytes()[4:-24], self.archive.read_bytes())
        with zipfile.ZipFile(archive) as packed:
            self.assertTrue(all(name.startswith(target.name + '/') for name in packed.namelist()))
            self.assertEqual(packed.read(target.name + '/KotOR Unscripted.exe'), b'stub')

    def test_bad_version_labels_fail_before_writing(self):
        for label in ('v1.', 'nightly/test', 'v1\\test'):
            with self.subTest(label=label), self.assertRaises(SystemExit):
                self.build(version=label)
        self.assertFalse(self.out.exists())

    def test_new_setup_trailer_and_existing_setup_preserved(self):
        from tools.launcher_exe.build_exe import make_self_extracting_setup

        self.out.mkdir()
        stub = self.out / 'stub'
        stub.write_bytes(b'stub')
        self.archive.write_bytes(b'payload')
        make_self_extracting_setup(stub, self.archive, self.setup)
        original = b'stubpayload' + struct.pack('<QQ8s', 4, 7, b'KOTORUNS')
        self.assertEqual(self.setup.read_bytes(), original)
        self.archive.write_bytes(b'different')
        with self.assertRaises(FileExistsError):
            make_self_extracting_setup(stub, self.archive, self.setup)
        self.assertEqual(self.setup.read_bytes(), original)


class PackagePair(unittest.TestCase):
    """Exercise the local preflight only. All Git, build and remote operations are fake."""
    tag = 'v1.2.3'
    head = 'b' * 40
    stub = b'stub'

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)
        self.setup = package.setup_exe_path(self.out, self.tag)
        self.archive = self.out / f'{package.NAME}-{self.tag}.zip'
        self.pub = tool('publish_release')
        self.refs = dict.fromkeys(('HEAD', 'refs/heads/main'), self.head)
        self.enterContext(mock.patch.object(self.pub, 'resolve_github_token', return_value=''))
        self.git = self.enterContext(mock.patch.object(self.pub, '_run_git', side_effect=self.fake_git))
        self.build = self.enterContext(mock.patch.object(self.pub.subprocess, 'run'))
        self.upload = self.enterContext(mock.patch.object(self.pub, 'upsert_release_and_assets',
                                                        return_value=dict(html_url='mock', uploaded_assets=[], prerelease=False)))

    def fake_git(self, repo, op, *args, **kw):
        self.assertIn(op, ('status', 'ls-remote', 'rev-parse', 'tag', 'push'))
        return mock.Mock(stdout=self.refs[args[-1]] if op == 'rev-parse' else '')

    def pair(self, **metadata):
        prefix = f'{package.NAME}-{self.tag}/'
        version = dict(release_tag=self.tag, lab_commit=self.head)
        version.update(metadata)
        with zipfile.ZipFile(self.archive, 'w') as packed:
            packed.writestr(prefix + 'build-version.json', json.dumps(version))
            packed.writestr(prefix + 'KotOR Unscripted.exe', self.stub)
            packed.writestr(prefix + 'tools/launcher.py', b'fixture contents')
        self.wrap(self.archive.read_bytes())

    def wrap(self, payload):
        self.setup.write_bytes(self.stub + payload + struct.pack('<QQ8s', len(self.stub), len(payload), b'KOTORUNS'))

    def invoke(self, *options):
        return self.pub.main(['--tag', self.tag, '--out', str(self.out), *options])

    def reject(self, *options):
        with self.assertRaises(ValueError):
            self.invoke(*options)
        self.upload.assert_not_called()
        self.assertFalse(any(call.args[1] in ('tag', 'push') for call in self.git.call_args_list))

    def test_refuses_other_checkout_before_build_or_reuse(self):
        self.pair()
        self.refs['refs/heads/main'] = 'a' * 40
        self.reject()
        self.reject('--skip-package')
        self.build.assert_not_called()

    def test_refuses_change_in_preparation_before_packaging(self):
        def move_during_checks(repo, op, *args, **kw):
            if op == 'ls-remote':
                self.refs = dict.fromkeys(self.refs, 'd' * 40)
            return self.fake_git(repo, op, *args, **kw)

        self.git.side_effect = move_during_checks
        self.build.side_effect = lambda *a, **kw: self.pair()
        self.reject()
        self.build.assert_not_called()

    def test_refuses_move_while_local_tag_is_made(self):
        self.pair()

        def move_at_tag(repo, op, *args, **kw):
            if op == 'tag':
                self.refs['refs/heads/main'] = 'd' * 40
            return self.fake_git(repo, op, *args, **kw)

        self.git.side_effect = move_at_tag
        with self.assertRaises(ValueError):
            self.invoke('--skip-package')
        self.upload.assert_not_called()
        self.assertFalse(any(call.args[1] == 'push' for call in self.git.call_args_list))

    def test_refuses_checkout_moving_during_build(self):
        def change_checkout(*a, **kwargs):
            self.pair()
            self.refs['HEAD'] = 'c' * 40

        self.build.side_effect = change_checkout
        self.reject()

    def test_refuses_main_moving_during_build(self):
        def change_branch(*a, **kwargs):
            self.pair()
            self.refs['refs/heads/main'] = 'a' * 40

        self.build.side_effect = change_branch
        self.reject()

    def test_refuses_both_moving_together_during_build(self):
        def change_both(*a, **kwargs):
            self.pair()
            self.refs = dict.fromkeys(self.refs, 'a' * 40)

        self.build.side_effect = change_both
        self.reject()

    def test_local_tag_uses_exact_checked_commit(self):
        self.pair()
        self.assertEqual(self.invoke('--skip-package'), 0)
        tags = [call.args[2:] for call in self.git.call_args_list if call.args[1] == 'tag']
        self.assertEqual(tags, [('-f', self.tag, self.head)])

    def test_explicit_skip_push_no_local_main_or_tag(self):
        self.pair()
        del self.refs['refs/heads/main']
        self.assertEqual(self.invoke('--skip-push', '--skip-package'), 0)
        self.assertFalse(any(call.args[1] in ('tag', 'push') for call in self.git.call_args_list))

    def test_complete_pair_reaches_mock_with_original_names(self):
        self.pair()
        self.assertEqual(self.invoke('--skip-package'), 0)
        self.assertEqual(self.upload.call_args.kwargs['assets'], [self.setup, self.archive])
        self.build.assert_not_called()

    def test_rebuilt_pair_reaches_mock_only_after_build(self):
        self.build.side_effect = lambda *a, **kw: self.pair()
        self.assertEqual(self.invoke(), 0)
        self.build.assert_called_once()
        self.upload.assert_called_once()

    def test_late_difference_in_large_embedded_archive(self):
        self.pair()
        with zipfile.ZipFile(self.archive, 'a') as packed:
            packed.writestr(f'{package.NAME}-{self.tag}/data.bin', b'a' * (1024 * 1024 + 19))
        payload = self.archive.read_bytes()
        self.wrap(payload)
        from tools.package_pair import check_pair
        check_pair(self.setup, self.archive, self.tag, self.head)
        self.wrap(payload[:-1] + b'x')
        self.reject('--skip-package', '--skip-push')

    def test_interrupted_setup_rejected_before_tag_on_either_path(self):
        self.pair()
        self.setup.write_bytes(self.setup.read_bytes()[:-1])
        self.reject('--skip-package')
        self.reject()
        self.build.assert_called_once()

    def test_different_archives_of_equal_size(self):
        self.pair()
        saved = self.setup.read_bytes()
        self.pair(lab_commit='c' * 40)
        self.archive.write_bytes(saved[len(self.stub):-24])
        self.reject('--skip-package')

    def test_stale_or_wrong_version_even_when_zip_and_setup_match(self):
        for metadata in (dict(lab_commit='c' * 40), dict(release_tag='v0.9.0')):
            with self.subTest(metadata=metadata):
                self.pair(**metadata)
                self.reject('--skip-package')

    def test_mismatched_launcher(self):
        self.pair()
        self.setup.write_bytes(b'fake' + self.setup.read_bytes()[4:])
        self.reject('--skip-package')

    def test_identical_damage_to_both_artifacts(self):
        self.pair()
        payload = self.archive.read_bytes()
        self.assertIn(b'fixture contents', payload)
        damaged = payload.replace(b'fixture contents', b'fixture mismatch')
        self.archive.write_bytes(damaged)
        self.wrap(damaged)
        self.reject('--skip-package')

    def test_broken_trailer_fields(self):
        self.pair()
        body = self.setup.read_bytes()[:-24]
        size = self.archive.stat().st_size
        for fields in ((0, size + 4, b'KOTORUNS'), (4, size - 1, b'KOTORUNS'), (4, size, b'OTHERZIP')):
            with self.subTest(fields=fields):
                self.setup.write_bytes(body + struct.pack('<QQ8s', *fields))
                self.reject('--skip-package')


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
