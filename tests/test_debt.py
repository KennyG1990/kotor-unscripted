"""What moves people, the first two forces (2026-11-14). More than the rolled values has to shape how a
conversation goes.

Debt: what each has done for the other is kept with its cause, and people repay what was done for them. The size
of an ask: a trifle and a sacrifice are not the same thing to be asked, and a yes makes the next yes easier for a
while. Both are put in front of them only when something is asked, and decide nothing: they weigh them."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402
from test_life import who  # noqa: E402
from test_plan import FOLLOW, LOCKER, InPlay, use  # noqa: E402

from kotor_player2 import reader, talk  # noqa: E402
from kotor_player2.persona import standing_lines  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import (ASK_OWED, ASKS, DEBT_MOST, DEBT_TELLS, LEDGER_KEPT, YES_LASTS_MINUTES, ProfileStore, debt,  # noqa: E402
                                   first_bond)

READ = dict(reading='They want the locker opened.', attempt='direct', claim=False, in_play=False, ask='effort', wants='the locker opened',
            clear='clear', readings=[], needs_memory=False, search=[], people=[], places=[], happened='not_said', hours_ago=None)


class TheLedger(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.set_sheet(sheet())

    def tearDown(self):
        self.temp.cleanup()

    def test_strangers_owe_each_other_nothing(self):
        self.assertEqual(debt(first_bond()), dict(balance=0, to_partner=[], by_partner=[]))
        self.assertEqual(debt(None)['balance'], 0)

    def test_what_each_did_for_the_other_is_kept_with_its_cause_and_survives_a_reload(self):
        self.assertEqual(self.profile.owe('to_partner', 2, 'You went down in a fight and they saw it through.'), 2)
        self.assertEqual(self.profile.owe('by_partner', 1, 'You did what they asked of you: "Open that locker."'), 1)
        owed = debt(ProfileStore(self.profile.path).snapshot()['bond'])
        self.assertEqual(owed, dict(balance=1, to_partner=['You went down in a fight and they saw it through.'],
                                    by_partner=['You did what they asked of you: "Open that locker."']))

    def test_nothing_is_owed_without_a_cause_a_side_and_a_fair_weight(self):
        for side, weight, cause in (('to_partner', 0, 'x'), ('to_partner', 4, 'x'), ('to_them', 1, 'x'), ('by_partner', 1, '  '), ('to_partner', 1.5, 'x')):
            with self.assertRaises(ValueError, msg=(side, weight, cause)):
                self.profile.owe(side, weight, cause)

    def test_it_is_counted_no_higher_than_its_ceiling_and_only_the_last_entries_are_kept(self):
        for number in range(LEDGER_KEPT + 4):
            self.profile.owe('to_partner', 3, 'Kindness %d.' % number)
        bond = self.profile.snapshot()['bond']
        self.assertEqual((debt(bond)['balance'], len(bond['ledger'])), (DEBT_MOST, LEDGER_KEPT))

    def test_a_yes_is_counted_for_a_while(self):
        self.assertEqual(self.profile.said_yes(), 1)
        self.assertEqual(self.profile.said_yes(), 2)
        self.profile.add_played(YES_LASTS_MINUTES * 60)
        self.assertEqual(self.profile.recent_yeses(), 0)


class WhatIsPutInFrontOfThem(unittest.TestCase):
    def profile(self, **bond):
        return dict(who(), played=100, bond=dict(first_bond(), **bond))

    def test_nothing_when_nothing_is_asked(self):
        self.assertEqual(standing_lines(self.profile(), 'none'), '')
        self.assertEqual(standing_lines(self.profile(), None), '')

    def test_what_it_would_cost_them_and_who_owes_whom_with_the_cause(self):
        text = standing_lines(self.profile(ledger=[dict(side='to_partner', weight=2, cause='They gave you a medpac.', played=10)]), 'sacrifice')
        self.assertIn('What it would cost you: a great deal', text)
        self.assertIn('You owe them. They gave you a medpac.', text)
        self.assertIn('it decides nothing for you', text)
        text = standing_lines(self.profile(ledger=[dict(side='by_partner', weight=3, cause='You carried them out of the fire.', played=10)]), 'trifle')
        self.assertIn('What it would cost you: next to nothing.', text)
        self.assertIn('They owe you a good deal. You carried them out of the fire.', text)
        self.assertIn('Neither of you owes the other anything to speak of.', standing_lines(self.profile(), 'effort'))

    def test_a_recent_yes_is_named_as_something_that_can_be_used_on_them(self):
        text = standing_lines(self.profile(yeses=[95]), 'effort')
        self.assertIn('You said yes to them a moment ago. A second yes comes easier than a first', text)
        self.assertNotIn('You said yes', standing_lines(self.profile(yeses=[]), 'effort'))
        self.assertNotIn('You said yes', standing_lines(dict(self.profile(yeses=[95]), played=95 + YES_LASTS_MINUTES * 60), 'effort'))

    def test_a_line_not_yet_read_is_given_what_stands_between_them_only_when_something_does(self):
        self.assertEqual(standing_lines(self.profile(), None, unread=True), '')            # strangers: nothing to weigh
        owing = self.profile(ledger=[dict(side='to_partner', weight=2, cause='They gave you a medpac.', played=10)])
        text = standing_lines(owing, None, unread=True)
        self.assertIn('WHAT BEARS ON ANYTHING THEY ASK OF YOU NOW', text)
        self.assertIn('You owe them. They gave you a medpac.', text)
        self.assertNotIn('What it would cost you', text)                                   # theirs to judge in that same call
        self.assertIn('You have not forgotten', standing_lines(self.profile(scores=[dict(cause='They made you.', played=1, settled=False)]), None, unread=True))
        self.assertIn('You said yes', standing_lines(self.profile(yeses=[95]), None, unread=True))
        rules = Player2Client(GAME_ID)._decision_request(owing, 'Open that locker.', dict(nearby=[]), memory=dict(unsearched=True, recent=[], recalled=[], unknown=[], places=[]))[0][0]['content']
        self.assertIn('WHAT BEARS ON ANYTHING THEY ASK OF YOU NOW', rules)                 # the one call that reads and answers

    def test_it_reaches_the_reply_only_for_a_line_that_asks_something(self):
        memory = dict(recent=[], recalled=[], unknown=[], places=[], reading=reader.check_reading(dict(READ)))
        rules = Player2Client(GAME_ID)._decision_request(self.profile(), 'Open that locker.', dict(nearby=[]), memory=memory)[0][0]['content']
        self.assertIn('WHAT BEARS ON WHAT THEY ARE ASKING', rules)
        memory['reading'] = reader.check_reading(dict(READ, ask='none'))
        rules = Player2Client(GAME_ID)._decision_request(self.profile(), 'Nice day.', dict(nearby=[]), memory=memory)[0][0]['content']
        self.assertNotIn('WHAT BEARS ON', rules)


class TheReaderSaysHowMuchIsAsked(unittest.TestCase):
    def test_it_is_one_word_of_four_and_left_out_means_nothing_asked(self):
        self.assertEqual((ASKS, set(ASK_OWED)), (('none', 'trifle', 'effort', 'sacrifice'), {'trifle', 'effort', 'sacrifice'}))
        self.assertIn('ask', reader.READING_SCHEMA['required'])
        self.assertEqual(reader.check_reading(dict(READ))['ask'], 'effort')
        self.assertEqual(reader.check_reading({k: v for k, v in READ.items() if k != 'ask'})['ask'], 'none')
        self.assertEqual(reader.check_reading(dict(READ, ask='a fortune'))['ask'], 'none')
        rules = '\n'.join(m['content'] for m in reader.reading_messages('Dessa', 'Give me your medpac.'))
        self.assertIn('ask: what doing it would cost Dessa', rules)


class TalkedRound(unittest.TestCase):
    OPTIONS = [dict(label='Ask', line='x', attempt='none', hard='easy'), dict(label='Push', line='y', attempt='persuade', hard='medium'),
               dict(label='Fib', line='z', attempt='lie', hard='hard'), dict(label='Mind', line='w', attempt='force_persuade', hard='medium')]

    def hardness(self, balance):
        return [o['hard'] for o in talk.lean(self.OPTIONS, balance, DEBT_TELLS)]

    def test_one_who_owes_is_easier_to_talk_round_and_one_who_is_owed_is_harder(self):
        self.assertEqual(self.hardness(0), ['easy', 'medium', 'hard', 'medium'])
        self.assertEqual(self.hardness(DEBT_TELLS - 1), ['easy', 'medium', 'hard', 'medium'])       # a small debt changes nothing
        self.assertEqual(self.hardness(DEBT_TELLS), ['easy', 'easy', 'medium', 'medium'])           # the Force is the game's own rule
        self.assertEqual(self.hardness(-DEBT_TELLS), ['easy', 'hard', 'hard', 'medium'])            # and never past the ends
        self.assertEqual(self.OPTIONS[1]['hard'], 'medium')                                         # what was given is not changed


class InTheRunningCompanion(InPlay):
    def ask(self, line, intent, *then, ask='effort', attempt='direct'):
        self.controller.ask_read = (line, attempt, ask)
        self.say(line, intent, *then)

    def owed(self):
        return debt(self.profile.snapshot()['bond'])

    def test_doing_what_was_asked_at_a_cost_is_a_yes_and_their_partner_owes_them_for_it(self):
        self.ask('Go and open that footlocker for me.', use(LOCKER), ask='sacrifice')
        self.assertEqual(self.owed()['balance'], -ASK_OWED['sacrifice'])
        self.assertIn('You did what they asked of you: "Go and open that footlocker for me."', self.owed()['by_partner'][0])
        self.assertEqual(self.profile.recent_yeses(), 1)

    def test_a_trifle_is_a_yes_and_nothing_owed(self):
        self.ask('Come along.', FOLLOW, ask='trifle')
        self.assertEqual((self.owed()['balance'], self.profile.recent_yeses()), (0, 1))

    def test_an_order_read_as_asking_nothing_is_still_a_yes_when_they_do_it(self):
        self.ask('Then open that footlocker for me.', use(LOCKER), ask='none')
        self.assertEqual(self.profile.recent_yeses(), 1)

    def test_a_plain_errand_is_not_owed_for_by_itself(self):
        self.ask('Go and open that footlocker for me.', use(LOCKER))             # an effort: counted with the small things
        self.assertEqual((self.owed()['balance'], self.profile.recent_yeses()), (0, 1))

    def test_one_small_thing_after_another_adds_up_to_something_owed(self):
        for number, size in enumerate(('trifle', 'effort', 'trifle')):
            self.ask('Come along, number %d.' % number, FOLLOW, ask=size)
        self.assertEqual(self.owed()['by_partner'], ['You have done one small thing after another for them.'])
        self.assertEqual(self.owed()['balance'], -1)

    def test_talk_alone_a_refusal_or_a_line_that_asked_nothing_is_no_yes(self):
        keep = dict(kind='keep', target_id=None, skill=None)
        self.ask('Open that footlocker.', keep)                              # they said something and did nothing
        self.ask('Lovely weather.', use(LOCKER), ask='none', attempt='social')   # nothing was asked
        self.ask('You owe me, open it.', use(LOCKER), attempt='pressure')    # pressed, not asked: that is for another day
        self.say('Open it.', use(LOCKER))                                    # a line nobody read
        self.assertEqual((self.owed()['balance'], self.profile.recent_yeses()), (0, 0))

    def test_a_fight_they_went_down_in_and_their_partner_saw_through_is_owed(self):
        name = self.profile.snapshot()['name']
        self.controller._memory().append('fight', 'Fought two Sith soldiers at the bridge. All of them went down. ' + name +
                                         ' fell during it. Kaela came out of it at 9 of 40 health.', how='saw', module='end_m01aa')
        self.look()
        self.assertEqual(self.owed()['to_partner'], ['You went down in a fight and they saw it through.'])

    def test_a_fight_they_stood_through_is_not(self):
        self.controller._memory().append('fight', 'Fought two Sith soldiers at the bridge. All of them went down. Kaela fell during it.',
                                         how='saw', module='end_m01aa')
        self.look()
        self.assertEqual(self.owed()['balance'], 0)


if __name__ == '__main__':
    unittest.main()
