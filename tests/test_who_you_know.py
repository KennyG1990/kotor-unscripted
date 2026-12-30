"""Who-you-know (compiler.py stage 3, from SPEC-912): for each person around them who is not travelling with
them, and each person the line names, what their own record holds of them and how they know it, or that it holds
nothing. Seen 2026-11-23 in the explorer on gpt-oss-120b: of a Duros miner they had never met, "probably looking for work
or a shipment", and "I've heard nothing special about him" with nothing in the record."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_character_sheet import temp_dir  # noqa: E402

from kotor_player2.controller import KNOWN_PEOPLE, Controller  # noqa: E402
from kotor_player2.persona import memory_briefing  # noqa: E402
from kotor_player2.record import Record  # noqa: E402


class WhoYouKnow(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()
        self.record = Record(Path(self.temp.name) / 'record.sqlite')
        self.record.append('conversation', 'Gadon Thek said: "The Hidden Beks keep this base."', how='heard', people=['Gadon Thek'])
        self.record.append('fight', 'Fought two Black Vulkars at the Lower City.', how='saw')
        self.record.append('conversation', 'Kaela said: "Watch the Duros."', how='heard', people=['Kaela'])

    def tearDown(self):
        self.record.close()
        self.temp.cleanup()

    def known(self, context, named=()):
        return Controller._known(None, self.record, context, list(named), 100)

    def test_the_record_holds_what_it_holds_of_each_and_nothing_of_a_stranger(self):
        context = dict(leader=dict(id=2, name='Kaela'), own=dict(id=1, name='Dessa'), party_with_you=['Trask'],
                       nearby=[dict(id=5, name='Duros Miner', type='creature'), dict(id=6, name='Black Vulkar'),
                               dict(id=7, name='Standard Door', type='door'), dict(id=8, name='Trask'),
                               dict(id=9, name='Footlocker', type='placeable'), dict(id=10, name='Rodian', dead=True),
                               dict(id=11, name='static', type='creature')])
        got = dict(self.known(context, named=['Gadon Thek', 'Kaela']))
        self.assertEqual(list(got), ['Gadon Thek', 'Duros Miner', 'Black Vulkar'])   # not the party, things, the dead
        self.assertEqual(len(got['Gadon Thek']), 1)
        self.assertIn('you heard this', got['Gadon Thek'][0])
        self.assertIn('Black Vulkars', got['Black Vulkar'][0])
        self.assertEqual(got['Duros Miner'], [])

    def test_at_most_a_few_people_are_shown(self):
        context = dict(nearby=[dict(id=n, name=f'Guard {chr(65 + n)}') for n in range(KNOWN_PEOPLE + 3)])
        self.assertEqual(len(self.known(context)), KNOWN_PEOPLE)

    def test_the_section_stays_small_however_much_the_record_holds(self):
        # Seen 2026-11-23 in the prompt trace (explorer, gpt-oss-120b): a median 6,032 characters.
        from kotor_player2.controller import KNOWN_CHARS, KNOWN_LINE_CHARS
        names = [f'Guard {chr(65 + n)}' for n in range(KNOWN_PEOPLE)]
        for name in names:
            for n in range(3):
                self.record.append('conversation', name + ' said: "' + 'Long words. ' * 80 + '"', how='heard', people=[name])
        got = self.known(dict(nearby=[dict(id=n, name=name) for n, name in enumerate(names)]))
        lines = [line for _, about in got for line in about]
        self.assertTrue(lines)
        self.assertTrue(all(len(line) <= KNOWN_LINE_CHARS for line in lines))
        self.assertLessEqual(sum(len(line) for line in lines), KNOWN_CHARS)

    def test_a_later_branch_never_shows_what_an_earlier_save_has_not_seen(self):
        self.record.note_played(5000)
        self.record.append('conversation', 'Zelka Forn said: "Bring me the vaccine."', how='heard', people=['Zelka Forn'])
        self.record.note_played(50)      # an earlier save is loaded: what came after it is hidden
        self.assertEqual(self.known(dict(nearby=[dict(id=5, name='Zelka Forn')])), [('Zelka Forn', [])])

    def test_the_reply_is_told_plainly(self):
        text = memory_briefing(dict(recent=[], recalled=[], known=[('Gadon Thek', ['- you heard this: he leads the Beks.']),
                                                                   ('Duros Miner', [])]))
        self.assertIn('WHAT YOU KNOW OF THE PEOPLE HERE AND THOSE NAMED', text)
        self.assertIn('- Gadon Thek:\n  - - you heard this: he leads the Beks.', text)
        self.assertIn('- Never met, and nothing said of them in your hearing: Duros Miner.', text)
        self.assertIn('including of a droid', text)
        self.assertNotIn('WHAT YOU KNOW OF THE PEOPLE', memory_briefing(dict(recent=[], recalled=[], known=[])))


if __name__ == '__main__':
    unittest.main()
