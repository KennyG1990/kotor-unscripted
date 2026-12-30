"""Reactance, and a debt that shows (the forces of 2026-11-14, the third, and the first made visible).

Made to do something, people do the least that satisfies it and hold a score, which is settled once, by refusing
their partner something later. And when they owe their partner enough to matter, the partner is offered a row to
call it in: what is asked next is asked on that debt, and doing it pays it."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_character_sheet import sheet, temp_dir  # noqa: E402
from test_life import who  # noqa: E402
from test_plan import FOLLOW, LOCKER, InPlay, use  # noqa: E402
import test_talk  # noqa: E402

from kotor_player2 import talk  # noqa: E402
from kotor_player2.persona import standing_lines  # noqa: E402
from kotor_player2.profile import DEBT_TELLS, ProfileStore, debt, first_bond  # noqa: E402

KEEP = dict(kind='keep', target_id=None, skill=None)


class TheScore(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.set_sheet(sheet())

    def tearDown(self):
        self.temp.cleanup()

    def test_it_is_held_with_its_cause_until_it_is_settled_once(self):
        self.assertIsNone(self.profile.open_score())
        self.profile.hold_score('They made you do it under threat: "Open it or else."')
        self.profile.hold_score('They bent your mind with the Force.')
        self.assertEqual(ProfileStore(self.profile.path).open_score()['cause'], 'They made you do it under threat: "Open it or else."')
        self.assertEqual(self.profile.settle_score()['cause'], 'They made you do it under threat: "Open it or else."')
        self.assertEqual(self.profile.open_score()['cause'], 'They bent your mind with the Force.')   # one refusal settles one score
        self.profile.settle_score()
        self.assertIsNone(self.profile.settle_score())

    def test_while_it_is_open_they_are_told_so_whenever_something_is_asked(self):
        profile = dict(who(), played=10, bond=dict(first_bond(), scores=[dict(cause='They made you do it under threat: "Open it."', played=5, settled=False)]))
        text = standing_lines(profile, 'effort')
        self.assertIn('You have not forgotten being made to do something: They made you do it under threat: "Open it."', text)
        self.assertIn('Refuse them something they ask, and it is settled', text)
        profile['bond']['scores'][0]['settled'] = True
        self.assertNotIn('You have not forgotten', standing_lines(profile, 'effort'))

    def test_one_holding_a_score_is_harder_to_talk_round(self):
        options = [dict(label='Push', line='y', attempt='persuade', hard='easy'), dict(label='Ask', line='x', attempt='none', hard='easy')]
        self.assertEqual([o['hard'] for o in talk.lean(options, 0, DEBT_TELLS, grudge=True)], ['medium', 'easy'])
        self.assertEqual([o['hard'] for o in talk.lean(options, DEBT_TELLS, DEBT_TELLS, grudge=True)], ['easy', 'easy'])   # a debt and a grudge cancel


class MadeTo(InPlay):
    def ask(self, line, intent, *then, ask='effort', attempt='direct'):
        self.controller.ask_read = (line, attempt, ask)
        self.say(line, intent, *then)

    def test_under_threat_they_do_the_one_thing_and_nothing_more_and_hold_a_score(self):
        self.ask('Open that locker or I leave you here.', use(LOCKER), FOLLOW, attempt='pressure')
        self.assertEqual(self.bridge.sent, [use(LOCKER)])
        self.assertIsNone(self.controller.step)                                 # no list was begun: the least that satisfies it
        self.assertEqual(self.controller.plan, [])
        self.assertIn('They made you do it under threat: "Open that locker or I leave you here."', self.profile.open_score()['cause'])
        self.assertIn('was made to do something under threat', ' '.join(self.noted()))
        self.assertEqual((debt(self.profile.snapshot()['bond'])['balance'], self.profile.recent_yeses()), (0, 0))   # it was no yes

    def test_asked_fairly_the_list_is_theirs_as_before(self):
        self.ask('Open that locker, then come back.', use(LOCKER), FOLLOW)
        self.assertIsNotNone(self.controller.step)
        self.assertEqual(self.controller.plan, [FOLLOW])
        self.assertIsNone(self.profile.open_score())

    def test_a_threat_they_did_not_give_way_to_is_no_score(self):
        self.ask('Open that locker or else.', KEEP, attempt='pressure')
        self.assertIsNone(self.profile.open_score())

    def test_refusing_something_that_would_cost_them_settles_the_score_once(self):
        self.profile.hold_score('They made you do it under threat: "Open it."')
        self.ask('Come along.', KEEP, ask='trifle')                             # not doing a trifle settles nothing
        self.assertIsNotNone(self.profile.open_score())
        self.ask('Go and open that footlocker for me.', KEEP)
        self.assertIsNone(self.profile.open_score())
        self.assertIn('a score they had held was settled', ' '.join(self.noted()))

    def test_with_no_score_held_a_refusal_is_only_a_refusal(self):
        self.ask('Go and open that footlocker for me.', KEEP)
        self.assertNotIn('settled', ' '.join(self.noted()))


class CalledIn(InPlay):
    def ask(self, line, intent, ask='effort'):
        self.controller.ask_read = (line, 'direct', ask)
        self.say(line, intent)

    def test_what_is_asked_while_a_debt_is_called_in_pays_it(self):
        self.profile.owe('to_partner', 2, 'They gave you a medpac.')
        self.controller.favour_due = 4
        self.ask('Then open that footlocker for me.', use(LOCKER))
        owed = debt(self.profile.snapshot()['bond'])
        self.assertEqual(owed['balance'], 0)
        self.assertIn('They called in what you owed them, and you paid it', owed['by_partner'][0])
        self.assertEqual(self.controller.favour_due, 0)
        self.assertIn('paid what they owed their partner', ' '.join(self.noted()))

    def test_the_call_lapses_after_a_few_lines_and_is_then_an_ordinary_ask(self):
        self.profile.owe('to_partner', 2, 'They gave you a medpac.')
        self.controller.favour_due = 1
        self.say('How are you holding up?', KEEP)                               # a line goes by
        self.ask('Open that footlocker for me.', use(LOCKER))
        self.assertEqual(debt(self.profile.snapshot()['bond'])['balance'], 2)       # an ordinary yes: the debt stands


class TheRowOnTheScreen(test_talk.AConversationOnTheGamesScreen):
    def labels(self):
        return [o['label'] for o in self.bridge.opened[-1]['options']]

    def test_it_is_offered_only_when_they_owe_enough_to_matter(self):
        self.open()
        self.assertNotIn(talk.CALL_IT_IN, self.labels())
        self.profile.owe('to_partner', DEBT_TELLS, 'They gave you a medpac.')
        self.bridge.pick(0)
        self.look()
        self.assertEqual(self.labels()[-2:], [talk.CALL_IT_IN, "That's all for now."])

    def test_choosing_it_tells_them_what_is_being_called_in_and_holds_for_what_is_asked_next(self):
        self.profile.owe('to_partner', DEBT_TELLS, 'They gave you a medpac.')
        self.open()
        row = self.labels().index(talk.CALL_IT_IN)
        self.bridge.pick(row)
        self.look()
        asked = test_talk.Mind.calls[-1]
        self.assertEqual(asked['message'], talk.CALL_IT_IN_SAID)
        self.assertEqual(self.controller.favour_due, 4 - 1)                     # their own line has gone by: three more
        note = talk.favour_note(['They gave you a medpac.'])
        self.assertIn('They are calling in what you owe them (They gave you a medpac.)', note)
        self.assertIn('do it, and the debt is paid', note)


class AnOrderWithAThreatBehindIt(unittest.TestCase):
    """Seen on the free model answering in the same call (hidden games, 2026-11-14): "open it or I leave you here" was
    called a plain order, though the reading itself named the threat. The threat is asked as a yes or no of its own."""
    def read(self, **given):
        from kotor_player2.reader import check_reading
        return check_reading(dict(dict(reading='x', attempt='direct', claim=False, in_play=False, ask='effort', wants='y',
                                       clear='clear', readings=[], needs_memory=False, search=[], people=[], places=[],
                                       happened='not_said', hours_ago=None), **given))

    def test_an_order_read_as_carrying_a_threat_is_pressure(self):
        self.assertEqual((self.read(threat=True)['attempt'], self.read(threat=True)['threat']), ('pressure', True))

    def test_an_order_with_no_threat_stays_an_order_and_a_reading_that_leaves_it_out_has_none(self):
        self.assertEqual((self.read(threat=False)['attempt'], self.read()['attempt'], self.read()['threat']), ('direct', 'direct', False))

    def test_a_threat_changes_only_what_was_read_as_an_order(self):
        for attempt in ('ask', 'tell', 'offer', 'persuade', 'social', 'pressure'):
            self.assertEqual(self.read(attempt=attempt, threat=True)['attempt'], attempt)

    def test_the_reader_is_asked_for_it(self):
        from kotor_player2.reader import READING_SCHEMA, reading_fields
        self.assertIn('threat', READING_SCHEMA['required'])
        self.assertIn('threat: true when the line threatens Dessa with harm or loss unless they comply', reading_fields('Dessa'))


if __name__ == '__main__':
    unittest.main()
