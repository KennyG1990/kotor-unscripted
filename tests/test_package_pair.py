"""Offline consistency checks for installer, ZIP and release checkout."""
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest import mock
import zipfile

from test_package import package, tool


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
