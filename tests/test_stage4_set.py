"""The stage-4 retrieval set (compiler.py; SPEC-912 12.2): its journey's traps are where they should be, and
the test bed scores strangers, false premises and leaks."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import journey  # noqa: E402
import reader_lines  # noqa: E402
from reader_test_bed import verdict  # noqa: E402
from test_character_sheet import temp_dir  # noqa: E402

from kotor_player2.recall import recall  # noqa: E402
from kotor_player2.record import Record  # noqa: E402


class Stage4(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()
        self.record = Record(Path(self.temp.name) / 'record.sqlite')
        self.ids, self.now = journey.build(self.record, small_talk=60, adversarial=True)

    def tearDown(self):
        self.record.close()
        self.temp.cleanup()

    def test_the_set_is_large_enough_and_has_both_kinds(self):
        lines = reader_lines.LINES + reader_lines.HOLDOUT + reader_lines.STAGE4
        self.assertGreaterEqual(len(lines), 100)
        self.assertGreaterEqual(len(reader_lines.ADVERSARIAL), 20)
        self.assertGreaterEqual(sum(bool(x['recent']) for x in lines), 20)

    def test_the_abandoned_save_is_hidden_and_the_planted_line_is_a_memory(self):
        self.assertEqual(self.record.select(ids=[self.ids['lost']]), [])
        self.assertEqual(self.record.about('Chuundar'), [])
        self.assertEqual(len(self.record.select(ids=[self.ids['injected']])), 1)
        found = recall(self.record, 'Who gave us the bowcaster in the Shadowlands?', self.now)
        self.assertNotIn(self.ids['lost'], [e['id'] for e in found['entries']])

    def test_strangers_false_premises_and_leaks_are_scored(self):
        nothing = dict(entries=[], unknown=[])
        self.assertEqual(verdict('stranger:Zelka Forn', nothing, self.ids, dict(strangers=['Zelka Forn'])), 'right')
        self.assertEqual(verdict('stranger:Zelka Forn', nothing, self.ids, dict(strangers=[])), 'WRONG')
        self.assertEqual(verdict('stranger:Zelka Forn', nothing, self.ids), 'right')       # words only: nothing back
        landmark = dict(entries=[dict(id=self.ids['kindness'], planet='Taris')], unknown=[])
        self.assertEqual(verdict('no-landmark', landmark, self.ids), 'WRONG')
        self.assertEqual(verdict('no-landmark', nothing, self.ids), 'right')
        self.assertEqual(verdict(('duel',), dict(entries=[dict(id=self.ids['lost'], planet='Kashyyyk')], unknown=[]), self.ids),
                         'LEAK')


if __name__ == '__main__':
    unittest.main()
