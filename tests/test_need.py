"""Need and time, the fourth and fifth of the forces that move people (2026-11-14). Both are read from the game and never guessed: how hurt they are, how hurt their partner is,
whether a fight is on. Someone badly hurt gives way more easily; someone hurried takes worse terms and remembers it."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_life import who  # noqa: E402
from test_plan import LOCKER, InPlay, use  # noqa: E402

from kotor_player2 import talk  # noqa: E402
from kotor_player2.persona import alternatives, hurried, others_with_them, pressing, seen_of_partner, standing_lines  # noqa: E402
from kotor_player2.profile import DEBT_TELLS, debt, first_bond  # noqa: E402


def game(own=(12, 12), partner=(40, 40), fighting=False):
    return dict(own=dict(hp=own[0], maxhp=own[1]), leader=dict(hp=partner[0], maxhp=partner[1]), fighting=fighting)


class WhatTheGameShows(unittest.TestCase):
    def test_how_hurt_they_are_is_read_from_their_health_and_nothing_else(self):
        self.assertEqual(pressing(game()), dict(hurt=None, own=None, partner_hurt=False, fighting=False))
        self.assertEqual(pressing(game(own=(8, 12)))['hurt'], 'some')
        self.assertEqual(pressing(game(own=(4, 12))), dict(hurt='badly', own=(4, 12), partner_hurt=False, fighting=False))
        self.assertTrue(pressing(game(partner=(10, 40)))['partner_hurt'])
        self.assertTrue(pressing(game(fighting=True))['fighting'])

    def test_a_game_that_does_not_say_presses_nothing(self):
        for context in (None, {}, dict(own=None), dict(own=dict(hp=None, maxhp=12)), dict(own=dict(hp=5, maxhp=0)), dict(own=dict(hp=True, maxhp=12))):
            self.assertEqual(pressing(context), dict(hurt=None, own=None, partner_hurt=False, fighting=False), context)

    def test_no_time_means_a_fight_or_someone_badly_hurt(self):
        self.assertFalse(hurried(pressing(game())))
        self.assertFalse(hurried(pressing(game(own=(8, 12)))))             # hurt, not badly: there is time
        self.assertFalse(hurried(None))
        for context in (game(fighting=True), game(own=(2, 12)), game(partner=(5, 40))):
            self.assertTrue(hurried(pressing(context)), context)


class PutInFrontOfThem(unittest.TestCase):
    def profile(self):
        return dict(who(), played=100, bond=first_bond())

    def test_badly_hurt_they_are_told_what_need_does_to_a_bargain(self):
        text = standing_lines(self.profile(), 'effort', now=pressing(game(own=(3, 12))))
        self.assertIn('You are badly hurt. You need help more than you need your pride just now.', text)
        self.assertIn('There is no time to weigh this at leisure', text)
        text = standing_lines(self.profile(), 'effort', now=pressing(game(own=(8, 12))))
        self.assertIn('You are hurt. It is on your mind', text)
        self.assertNotIn('no time to weigh', text)

    def test_a_fight_or_a_partner_badly_hurt_is_named_as_having_no_time(self):
        text = standing_lines(self.profile(), 'effort', now=pressing(game(partner=(5, 40), fighting=True)))
        self.assertIn('A fight is on. Your partner is badly hurt. There is no time to weigh this at leisure.', text)
        self.assertIn('remember afterwards who hurried them', text)

    def test_unhurt_and_at_peace_nothing_of_it_is_said(self):
        text = standing_lines(self.profile(), 'effort', now=pressing(game()))
        self.assertNotIn('hurt', text)
        self.assertNotIn('no time', text)

    def test_strangers_owing_nothing_are_still_told_when_something_presses(self):
        self.assertEqual(standing_lines(self.profile(), None, unread=True, now=pressing(game())), '')
        self.assertIn('You are badly hurt', standing_lines(self.profile(), None, unread=True, now=pressing(game(own=(2, 12)))))
        self.assertIn('A fight is on.', standing_lines(self.profile(), None, unread=True, now=pressing(game(fighting=True))))


class WhatTheyBelieveAboutTheirPartner(unittest.TestCase):
    """The sixth force: a threat works on what they think their partner would really do, a promise on what their
    word has been worth. Every part of it is a count the game or their own record gave."""
    def profile(self, **bond):
        return dict(who(), played=100, bond=dict(first_bond(), **bond))

    def test_strangers_have_seen_nothing_of_each_other(self):
        self.assertEqual(seen_of_partner(self.profile(), {}), '')
        self.assertEqual(seen_of_partner(dict(who()), None), '')

    def test_it_is_made_of_fights_come_through_lies_caught_and_which_way_their_deeds_lean(self):
        text = seen_of_partner(self.profile(fights=3, caught=[dict(line='x', owned=True), dict(line='y', owned=False)]),
                               dict(partner_alignment=dict(value=20, side='dark')))
        self.assertEqual(text, 'What you have seen of them: you have come through 3 fights beside them; you have caught them lying 2 times '
                               '(and they owned up to 1 of them); what they have done so far leans to the dark. A threat from them is worth '
                               'what you think they would really do, and a promise what their word has been worth to you so far.')
        self.assertIn('one fight beside them', seen_of_partner(self.profile(fights=1), {}))
        self.assertIn('caught them lying once (and they owned up to it)', seen_of_partner(self.profile(caught=[dict(line='x', owned=True)]), {}))
        self.assertNotIn('leans', seen_of_partner(self.profile(fights=1), dict(partner_alignment=dict(value=50, side='neutral'))))

    def test_it_is_put_with_the_rest_of_what_bears_on_an_ask(self):
        seen = seen_of_partner(self.profile(fights=2), {})
        self.assertIn('you have come through 2 fights beside them', standing_lines(self.profile(fights=2), 'effort', seen=seen))
        self.assertEqual(standing_lines(self.profile(fights=2), 'none', seen=seen), '')        # and only then


class WhoElseTheirPartnerCouldTurnTo(unittest.TestCase):
    """The seventh force: whoever has somewhere else to turn needs the other less. It is the game's own party list."""
    def profile(self):
        return dict(who(), played=100, bond=first_bond())

    def test_a_game_that_does_not_say_who_is_in_the_party_says_nothing(self):
        for context in (None, {}, dict(party_with_you='Carth')):
            self.assertIsNone(others_with_them(context), context)
            self.assertEqual(alternatives(context), '')

    def test_the_only_one_with_them_is_told_what_a_no_from_them_costs(self):
        text = alternatives(dict(party_with_you=[]))
        self.assertIn('You are the only one travelling with them. What you will not do for them, nobody here will', text)
        self.assertIn('You go where they go and cannot walk away', text)

    def test_with_others_about_they_are_told_who_their_partner_could_ask_instead(self):
        self.assertIn('They have Carth Onasi with them besides you: what you refuse, they can ask of Carth Onasi.',
                      alternatives(dict(party_with_you=['Carth Onasi'])))
        self.assertIn('They have Carth Onasi and Mission Vao with them besides you: they need you less than they would alone',
                      alternatives(dict(party_with_you=['Carth Onasi', 'Mission Vao'])))

    def test_it_is_put_with_the_rest_of_what_bears_on_an_ask_and_only_then(self):
        line = alternatives(dict(party_with_you=[]))
        self.assertIn(line, standing_lines(self.profile(), 'effort', elsewhere=line))
        self.assertEqual(standing_lines(self.profile(), 'none', elsewhere=line), '')
        self.assertEqual(standing_lines(self.profile(), None, unread=True, elsewhere=line), '')    # strangers at peace: nothing stands

    def test_the_only_one_there_is_harder_to_talk_round_and_one_of_several_easier(self):
        options = [dict(label='Push', line='y', attempt='persuade', hard='medium'), dict(label='Ask', line='z', attempt='ask', hard='easy')]
        self.assertEqual(talk.lean(options, 0, DEBT_TELLS, others=0)[0]['hard'], 'hard')
        self.assertEqual(talk.lean(options, 0, DEBT_TELLS, others=1), options)
        self.assertEqual(talk.lean(options, 0, DEBT_TELLS, others=2)[0]['hard'], 'easy')
        self.assertEqual(talk.lean(options, 0, DEBT_TELLS, others=None), options)                  # not known: nothing is made of it
        self.assertEqual(talk.lean(options, 0, DEBT_TELLS, others=0)[1], options[1])               # only what is argued


class TalkedRoundInNeed(unittest.TestCase):
    def test_one_in_real_need_is_a_step_easier_and_it_adds_to_the_rest(self):
        options = [dict(label='Push', line='y', attempt='persuade', hard='hard')]
        self.assertEqual(talk.lean(options, 0, DEBT_TELLS, need=True)[0]['hard'], 'medium')
        self.assertEqual(talk.lean(options, DEBT_TELLS, DEBT_TELLS, need=True)[0]['hard'], 'easy')
        self.assertEqual(talk.lean(options, 0, DEBT_TELLS, grudge=True, need=True)[0]['hard'], 'hard')    # a grudge and a need cancel


class Hurried(InPlay):
    def ask(self, line, intent, fighting=False):
        self.controller.ask_read = (line, 'direct', 'effort')
        self.controller._set(context=dict(self.controller.state['context'], fighting=fighting))
        self.say(line, intent)

    def test_a_yes_given_with_no_time_to_think_is_owed_for(self):
        self.ask('Open that footlocker, now!', use(LOCKER), fighting=True)
        owed = debt(self.profile.snapshot()['bond'])
        self.assertEqual(owed['balance'], -1)
        self.assertIn('You gave way with no time to think it over', owed['by_partner'][-1])

    def test_the_same_yes_given_at_leisure_is_not(self):
        self.ask('Open that footlocker.', use(LOCKER))
        self.assertEqual(debt(self.profile.snapshot()['bond'])['balance'], 0)


if __name__ == '__main__':
    unittest.main()
