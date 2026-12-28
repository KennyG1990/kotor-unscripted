"""How to talk to them, shown once on the game's own screen (Design, 2026-11-14: make conversation controls discoverable). The game says it, not the companion: nothing of it is in their voice or their record."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_plan import InPlay  # noqa: E402

from kotor_player2 import talk  # noqa: E402
from kotor_player2.engine import GameBridge  # noqa: E402


class ShownOnce(InPlay):
    def setUp(self):
        super().setUp()
        self.shown = []
        self.bridge.hint = lambda text, seconds=14: self.shown.append(text) or True
        self.controller.hinted = False

    def test_beside_the_player_and_free_to_act_the_game_says_how_to_talk_to_them_once(self):
        name = self.profile.snapshot()['name']
        self.look()
        self.look()
        self.assertEqual(self.shown, [f'Click {name} to talk with them. Press Enter to type to them.'])
        self.assertEqual(len(self.profile.snapshot()['history']), 0)          # nothing was said by anyone

    def test_it_waits_while_the_player_is_in_a_menu_or_a_conversation(self):
        self.bridge.allowed = False
        self.look()
        self.assertEqual(self.shown, [])
        self.bridge.allowed = True
        self.look()
        self.assertEqual(len(self.shown), 1)

    def test_switched_off_nothing_is_shown(self):
        self.controller._set(mode='off')
        self.look()
        self.assertEqual(self.shown, [])

    def test_an_engine_that_cannot_show_it_is_asked_once_and_no_more(self):
        asked = []
        self.bridge.hint = lambda text, seconds=14: asked.append(text) and False
        self.look()
        self.look()
        self.assertEqual(len(asked), 1)


class ToldWhenSomethingChangesBetweenThem(InPlay):
    """The forces must show in the game: a change in trust, regard, what is owed or a score held is told to the
    player in the game's own notice, as the game tells of a journal entry."""
    def setUp(self):
        super().setUp()
        self.shown = []
        self.bridge.hint = lambda text, seconds=14: self.shown.append(text) or True
        self.controller.hinted = True
        self.look()                                          # how things stand now is where the telling starts from
        self.name = self.profile.snapshot()['name']

    def later_look(self):
        self.controller.notice_after = 0.0
        self.look()

    def test_nothing_changed_nothing_is_told(self):
        self.later_look()
        self.assertEqual(self.shown, [])

    def test_trust_and_regard_are_told_as_more_or_less_never_as_numbers(self):
        self.profile.add_played(4000)
        self.profile.move_bond('trust', -3, 'x')
        self.profile.move_bond('regard', 2, 'y')
        self.later_look()
        self.assertEqual(self.shown, [f'{self.name} trusts you less.'])            # one line at a time: the bar holds one
        self.later_look()
        self.assertEqual(self.shown, [f'{self.name} trusts you less.', f'{self.name} thinks better of you.'])

    def test_what_is_owed_and_a_score_held_are_told(self):
        self.profile.owe('to_partner', 1, 'They gave you a medpac.')
        self.later_look()
        self.profile.owe('by_partner', 2, 'You carried their pack.')
        self.later_look()
        self.profile.hold_score('They made you do it.')
        self.later_look()
        self.profile.settle_score()
        self.later_look()
        self.assertEqual(self.shown, [f'{self.name} owes you for that.', f'You owe {self.name} for that.',
                                      f'{self.name} will remember being made to do that.', f'{self.name} has settled a score with you.'])

    def test_a_debt_paid_is_not_told_as_a_new_one(self):
        before = dict(trust=50, regard=50, balance=2, scores=0)
        self.assertEqual(talk.notice('Dessa', before, dict(before, balance=0)), ['Dessa owes you less than they did.'])
        self.assertEqual(talk.notice('Dessa', dict(before, balance=-2), dict(before, balance=0)), ['You owe Dessa less than you did.'])
        self.assertEqual(talk.notice('Dessa', before, before), [])

    def test_it_waits_for_a_menu_or_conversation_to_close_and_for_the_last_notice_and_then_tells_it_in_one(self):
        self.bridge.allowed = False
        self.profile.move_bond('regard', 2, 'y')
        self.later_look()
        self.profile.owe('to_partner', 1, 'They gave you a medpac.')
        self.later_look()
        self.assertEqual(self.shown, [])
        self.bridge.allowed = True
        self.controller.notice_after = float('inf')
        self.look()
        self.assertEqual(self.shown, [])
        self.later_look()
        self.later_look()
        self.assertEqual(self.shown, [f'{self.name} thinks better of you.', f'{self.name} owes you for that.'])

    def test_turned_off_nothing_is_told_then_or_afterwards_of_what_changed_meanwhile(self):
        self.profile.configure({'notices': False})
        self.profile.move_bond('regard', 2, 'y')
        self.later_look()
        self.profile.configure({'notices': True})
        self.later_look()
        self.assertEqual(self.shown, [])
        with self.assertRaises(ValueError):
            self.profile.configure({'notices': 'loud'})

    def test_a_job_taken_on_and_a_job_ended_are_told(self):
        self.controller.task = self.profile.begin_task('Search this room for anything we can use against the Sith boarding party', 'end_m01aa')
        self.controller._tell(talk.job_notice(self.name, self.controller.task['goal']))
        self.later_look()
        self.controller._task_end('they said it was done')
        self.later_look()
        self.assertEqual(self.shown, [f'{self.name} has taken on a job: "Search this room for anything we can use ag\u2026"',
                                      f'{self.name}\'s job ("Search this room for anything we can use ag\u2026") is over: they said it was done.'])

    def test_it_is_a_choice_on_the_mod_settings_page(self):
        from kotor_player2 import settings as mod
        from kotor_player2.settings_page import page
        shown = page(mod.DEFAULTS, section='life', companion=self.profile.snapshot(), companion_name=self.name)
        self.assertIn('Relationship notices: on', shown['rows'])
        self.assertLessEqual(len(shown['rows']), 5)


class Sent(unittest.TestCase):
    class Host:
        def __init__(self, fails=False):
            self.sent, self.fails = [], fails

        def cmd(self, line):
            if self.fails:
                raise RuntimeError('refused')
            self.sent.append(line)

    def bridge(self, host):
        bridge = GameBridge.__new__(GameBridge)
        bridge.host = host
        return bridge

    def test_it_goes_to_the_players_screen_as_the_games_own_notice(self):
        host = self.Host()
        self.assertTrue(self.bridge(host).hint(talk.how_to_talk('Dessa')))
        self.assertEqual(host.sent, ['showbark 14 Click Dessa to talk with them. Press Enter to type to them.'])

    def test_a_game_that_refuses_or_is_not_there_is_not_an_error(self):
        self.assertFalse(self.bridge(self.Host(fails=True)).hint('x'))
        self.assertFalse(self.bridge(None).hint('x'))


if __name__ == '__main__':
    unittest.main()
