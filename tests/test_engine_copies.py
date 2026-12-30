"""A test run's own copy of the engine is thrown away when the run ends (2026-11-13: 219
runs had left 13 GB behind). Only a copy inside a test run's folder is ever removed, its logs and pictures stay, and
what the game is played from is never touched."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_character_sheet import temp_dir  # noqa: E402

from kotor_player2 import engine  # noqa: E402
from kotor_player2.engine import copy_runtime, discard_engine_copy, discard_engine_copy_at_exit, is_test_engine_copy  # noqa: E402


class WhatCountsAsATestCopy(unittest.TestCase):
    def test_only_a_folder_inside_one_run_of_a_test_tool(self):
        lab = Path('/somewhere/kotor-coop')
        for inside in ('local/player2-engine-runs/20261113T000000Z-fight-bot/host', 'local/player2-engine-runs/run/guest',
                       'local/reone-runs/run/friend', 'local/player2-engine-runs/run/host/saves'):
            self.assertTrue(is_test_engine_copy(lab / inside), inside)
        for outside in ('play/fork/host', 'play/host', 'play/join', 'local/player2/guest-fork', 'local/player2', 'test-install',
                        'local/player2-engine-runs', 'local/player2-engine-runs/run', 'local/live-demos/run/host', ''):
            self.assertFalse(is_test_engine_copy(lab / outside), outside)

    def test_anything_else_is_refused_outright(self):
        with temp_dir() as temp:
            play = Path(temp) / 'play/fork/host'
            play.mkdir(parents=True)
            (play / 'engine.exe').write_bytes(b'x')
            with self.assertRaises(ValueError):
                discard_engine_copy(play)
            self.assertFalse(discard_engine_copy_at_exit(play))
            self.assertTrue((play / 'engine.exe').exists())


class ThrownAwayWhenTheRunEnds(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()
        self.run = Path(self.temp.name) / 'local/player2-engine-runs/20261113T000000Z-fight-bot'
        self.queued = list(engine._copies_to_discard)

    def tearDown(self):
        engine._copies_to_discard[:] = self.queued   # nothing of this test is left waiting for the end of the program
        self.temp.cleanup()

    def test_the_copy_goes_and_its_logs_and_pictures_and_the_results_stay(self):
        host = self.run / 'host'
        (host / 'saves/000001').mkdir(parents=True)
        for name in ('engine.exe', 'SDL2.dll', 'coop.erf', 'settings.ini', 'saves/000001/savegame.sav'):
            (host / name).write_bytes(b'x' * 10)
        for name in ('engine.log', 'process-output.log', 'capture.tga'):
            (host / name).write_bytes(b'kept')
        (self.run / 'report.json').write_text('{}', encoding='utf-8')
        self.assertEqual(discard_engine_copy(host), 0)
        self.assertEqual(sorted(p.name for p in host.rglob('*')), ['capture.tga', 'engine.log', 'process-output.log'])
        self.assertTrue((self.run / 'report.json').exists())

    def test_copying_an_engine_into_a_test_run_marks_it_for_removal_and_play_is_never_marked(self):
        source = Path(self.temp.name) / 'play/fork/host'
        source.mkdir(parents=True)
        (source / 'engine.exe').write_bytes(b'x')
        copy_runtime(source, self.run / 'host')
        self.assertIn((self.run / 'host').resolve(), engine._copies_to_discard)
        copy_runtime(source, Path(self.temp.name) / 'local/player2/guest-fork')
        self.assertNotIn((Path(self.temp.name) / 'local/player2/guest-fork').resolve(), engine._copies_to_discard)
        self.assertNotIn(source.resolve(), engine._copies_to_discard)

    def test_the_owner_can_keep_a_copy_to_look_into_a_fault(self):
        import os
        os.environ['KOTOR_KEEP_TEST_ENGINES'] = '1'
        try:
            self.assertFalse(discard_engine_copy_at_exit(self.run / 'guest'))
        finally:
            del os.environ['KOTOR_KEEP_TEST_ENGINES']


if __name__ == '__main__':
    unittest.main()
