"""Portable output preservation and new-build compatibility with disposable files."""
import hashlib
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest import mock
import zipfile

from test_package import GAME, package, tool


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
