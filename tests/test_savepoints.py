"""Same-second saves must select the last synchronized companion and journal."""
from pathlib import Path
import re
import unittest
from unittest.mock import Mock

import test_timeline as timeline_tests


class TestPinnedSaves(unittest.TestCase):
    tearDown = timeline_tests.InAGame.tearDown
    at = timeline_tests.InAGame.at
    look = timeline_tests.InAGame.look
    noted = timeline_tests.InAGame.noted

    def setUp(self):
        timeline_tests.InAGame.setUp(self)
        self.body = Path(self.temp.name) / 'body.bin'
        self.body.write_bytes(b'level one')
        self.bridge.body_file = lambda name: self.body
        self.bridge.forget_seat = lambda name: None
        self.controller._handle = lambda verb, payload=None: self.joins.append(verb)
        self.bridge.mark_save = lambda value: self.marks.append(value) or True
        self.bridge.mark_checkpoint = lambda value, previous, serial: self.marks.append(value) or True

    def sync(self, raw, serial=1):
        self.bridge.last_place = dict(playedSeconds=125, tag=raw, loadSerial=serial, module='tar_m02aa')
        self.controller._journey(100.0)
        return self.marks[-1] if self.marks else raw

    def test_two_slots_and_overwrite_reopen_exact_history_in_either_order(self):
        self.profile.move_bond('trust', 6, 'Helped.')
        record = self.controller._memory()
        first_entry = record.append('noted', 'earlier memory', how='saw', played=125)
        a = self.sync('')
        self.profile.move_bond('trust', 10, 'Returned.')
        self.body.write_bytes(b'level two')
        second_entry = record.append('noted', 'later memory', how='saw', played=125)
        record.store_vectors('test', 1, {first_entry: b'1', second_entry: b'2'})
        b = self.sync(a)
        self.assertNotEqual(a, b)
        self.assertEqual(self.sync(b), b)
        self.controller.close_memory()
        for serial, tag, expected, body in [(2, a, 31, b'level one'), (3, b, 41, b'level two'),
                                            (4, a, 31, b'level one')]:
            self.sync(tag, serial)
            self.assertEqual(self.profile.snapshot()['bond']['trust'], expected)
            self.assertEqual(self.body.read_bytes(), body)
            record = self.controller._memory()
            self.assertEqual(record.entries_with_word('later'), int(tag == b))
            self.assertEqual(second_entry in record.vectors('test')[0], tag == b)
        # Reuse the first slot with a new state, then revisit the unmodified second slot.
        self.profile.move_bond('trust', 2, 'Again.')
        replacement = self.sync(self.marks[-1], 4)
        self.sync(b, 5)
        self.assertEqual(self.profile.snapshot()['bond']['trust'], 41)
        self.sync(replacement, 6)
        self.assertEqual(self.profile.snapshot()['bond']['trust'], 33)
        self.assertEqual(record.entries_with_word('later'), 0)

    def test_load_even_when_the_tag_and_clock_have_not_changed(self):
        a = self.sync('')
        self.profile.move_bond('trust', 7, 'Unsaved.')
        self.sync(a, 2)
        self.assertEqual(self.profile.snapshot()['bond']['trust'], 25)

    def test_missing_pin_does_not_overwrite_the_save_or_choose_another_journey(self):
        record = self.controller._memory()
        branch = record.branch
        self.sync(record.store_id() + '.s000000000000')
        self.assertEqual(self.marks, [])
        self.assertEqual(record.branch, branch)
        self.assertIsNotNone(self.profile.snapshot()['sheet'])

        self.assertTrue(self.controller.savepoint_blocked)
        self.controller._witness = Mock()
        self.controller._finish = Mock()
        self.controller.tick()
        self.controller._witness.assert_not_called()
        self.controller._finish.assert_not_called()

    def test_solo_reopen_preserves_the_other_companions_token(self):
        a = self.sync('')
        peer = 'abcd1234.s123456789abc'
        combined = self.sync(a + '_' + peer, 2)
        self.assertIn(peer, combined.split('_'))
        self.assertFalse(self.controller.savepoint_blocked)

    def test_another_companions_token_survives_a_stale_writer(self):
        self.controller.company = Mock()
        peer = 'abcd1234.s123456789abc'
        self.bridge.mark_checkpoint = Mock(return_value=False)
        self.sync(peer)
        self.bridge.mark_checkpoint.assert_called_once()
        value, previous, serial = self.bridge.mark_checkpoint.call_args.args
        self.assertEqual((previous, serial), (peer, 1))
        self.assertIn(peer, value.split('_'))
        self.assertTrue(re.fullmatch(r'[a-zA-Z0-9._-]{1,48}', value))
        self.assertFalse(self.controller.mark_refused)
        self.assertFalse(self.controller.record.tagged())

    def test_failed_body_capture_is_retried_before_publishing_the_pin(self):
        timeline = self.controller._timeline()
        keep = timeline.keep_body
        timeline.keep_body = Mock(side_effect=OSError('busy'))
        self.sync('')
        self.assertTrue(self.controller.savepoint_blocked)
        self.assertEqual([], self.marks)
        timeline.keep_body = keep
        a = self.sync('')
        self.assertFalse(self.controller.savepoint_blocked)
        self.body.write_bytes(b'changed')
        self.sync(a, 2)
        self.assertEqual(self.body.read_bytes(), b'level one')

    def test_replacing_one_of_two_records_keeps_the_peer(self):
        from kotor_player2 import savepoints
        self.controller.company = Mock()
        previous = self.sync('')
        peer = 'abcd1234.s123456789abc'
        self.controller._retire_memory()
        self.controller._archive_timeline()
        record = self.controller._memory()
        self.controller._timeline()
        self.profile.place(record.branch, 125)
        self.profile._keep()
        place = dict(tag=previous + '_' + peer, loadSerial=1)
        savepoints.synchronize(self.controller, place)
        self.assertIn(peer, place['tag'].split('_'))
        self.assertNotIn(previous, place['tag'])
        self.assertIn(record.store_id(), place['tag'])

    def test_unsupported_host_blocks_instead_of_overwriting_a_snapshot(self):
        a = self.sync('')
        self.bridge.last_place = dict(playedSeconds=125, tag=a, module='tar_m02aa')
        self.controller._journey(110.0)
        self.assertTrue(self.controller.savepoint_blocked)
        self.assertEqual([a], self.marks)
        self.sync(a, 2)
        self.assertFalse(self.controller.savepoint_blocked)

    def finish_creation(self):
        future = Mock()
        future.result.return_value = timeline_tests.sheet()
        self.controller._finish_creation(future, self.controller.epoch,
                                         dict(gender='female', class_name='soldier'), '')

    def test_actual_first_creation_preserves_the_save_from_before_they_met(self):
        record = self.controller._memory()
        record.new_journey()
        self.profile.place(record.branch, 125)
        self.profile.restore(None)
        before = self.sync('')
        self.finish_creation()
        start = self.profile.snapshot()
        self.profile.move_bond('trust', 6, 'Helped.')
        self.controller._memory().append('noted', 'later memory', how='saw', played=125)
        after = self.sync(self.marks[-1])
        self.sync(before, 2)
        self.assertIsNotNone(self.profile.snapshot()['sheet'])
        self.assertEqual(start['name'], self.profile.snapshot()['name'])
        self.assertEqual(start['bond']['trust'], self.profile.snapshot()['bond']['trust'])
        self.assertEqual(0, self.controller._memory().entries_with_word('later'))
        self.sync(after, 3)
        self.assertEqual(start['bond']['trust'] + 6, self.profile.snapshot()['bond']['trust'])
        self.assertEqual(1, self.controller._memory().entries_with_word('later'))

    def test_creating_a_replacement_archives_the_old_timeline_and_record(self):
        self.profile.move_bond('trust', 8, 'Old character.')
        old = self.sync('')
        self.finish_creation()
        self.assertNotEqual(old[:8], self.controller._memory().store_id())
        self.assertTrue(list(self.profile.path.parent.glob('*timeline-archived-*.sqlite')))
        self.assertTrue(list(self.profile.path.parent.glob('*record-retired-*.sqlite')))
        self.assertNotIn(old, self.marks[-1])
