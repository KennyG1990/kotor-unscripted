"""Pazaak with their partner (pazaak.py): the model picks each move, the table decides if it is legal, and stakes are
the companion's own credits or nothing (2026-11-16)."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kotor_player2 import pazaak  # noqa: E402
from kotor_player2.player2 import KINDS, soften_decision, validate_decision  # noqa: E402

TABLE = dict(active=True, screen='board', wager=0, companionTurn=True, canEndTurn=True, canStand=True,
             companion=dict(total=14, stood=False, board=[8, 6], sets=1, hand=[
                 dict(i=0, card='+3', used=False, playable=True), dict(i=1, card='+-2', used=False, playable=True),
                 dict(i=2, card='-4', used=True, playable=False), dict(i=3, card='special1', used=False, playable=True)]),
             player=dict(total=17, stood=True, board=[10, 7], sets=0))


class AtTheTable(unittest.TestCase):
    """The controller's side of a game (_watch_pazaak), with a table and a Player2 that fails as told."""

    def table(self, error):
        from concurrent.futures import Future
        from kotor_player2.controller import Controller

        class Bridge:
            last_pazaak = None
            handed = 0

            def pazaak_state(self):
                return dict(TABLE)

            def pazaak_move(self, command):
                return True

            def pazaak_builtin(self):
                Bridge.handed += 1

        class Client:
            def pazaak_move(self, *args):
                raise error

        class Now:                                    # runs the call at once, as the life executor would later
            def submit(self, fn, *args):
                f = Future()
                try:
                    f.set_result(fn(*args))
                except Exception as e:
                    f.set_exception(e)
                return f

        class Profile:
            def snapshot(self):
                return dict(name='Dessa', game_client_id='x', history=[])

        c = Controller.__new__(Controller)
        c.bridge, c.profile, c.client_factory, c.life_executor = Bridge(), Profile(), lambda key: Client(), Now()
        c.table_executor = Now()
        c.state, c.said = dict(mode='player2'), []
        c._set = lambda **kw: c.said.append(kw.get('last_action'))
        c.pazaak = dict(partner='Host', calls=0, pending=None, last_look=0.0, moves=0, refused=0, said=0)
        return c, Bridge

    def turns(self, c, n):
        for t in range(n):
            c._watch_pazaak({}, 100.0 + t * 10)       # asks
            c._watch_pazaak({}, 100.0 + t * 10 + 5)   # takes the answer

    def test_player2_turning_requests_away_is_not_a_refused_move_and_they_keep_being_asked(self):
        from kotor_player2.player2 import Player2Error
        c, Bridge = self.table(Player2Error('Player2 HTTP 400. upstream turned it away'))
        self.turns(c, 6)
        self.assertEqual(c.pazaak['refused'], 0)
        self.assertGreaterEqual(c.pazaak['failed'], 6)
        self.assertFalse(c.pazaak.get('handed'))
        self.assertEqual(Bridge.handed, 0)

    def test_three_unusable_answers_in_a_row_hand_the_match_to_the_game(self):
        from kotor_player2.player2 import Player2Error, _with_answered
        c, Bridge = self.table(_with_answered(Player2Error('Player2 returned an invalid structured answer'), True))
        self.turns(c, 3)
        self.assertTrue(c.pazaak['handed'])
        self.assertEqual(Bridge.handed, 1)

    def test_a_full_minute_lets_the_game_play_one_turn_and_does_not_hand_over(self):
        from kotor_player2.budget import OverBudget
        c, Bridge = self.table(OverBudget('Player2 call limit reached', minute=True))
        self.turns(c, 4)
        self.assertGreaterEqual(c.pazaak.get('skipped'), 4)     # each look takes the last answer and asks again
        self.assertLessEqual(c.pazaak['calls'], 1)             # only the one still being asked counts
        self.assertFalse(c.pazaak.get('handed'))

    def test_the_day_used_up_hands_the_match_over_at_once(self):
        from kotor_player2.budget import OverBudget
        c, Bridge = self.table(OverBudget("Today's Player2 allowance is used up"))
        self.turns(c, 1)
        self.assertTrue(c.pazaak['handed'])


class TheirMove(unittest.TestCase):
    def test_a_legal_move_is_the_engines_command(self):
        self.assertEqual(pazaak.check_move(dict(action='play', hand_index=0, how='none', say=''), TABLE), 'play 0')
        self.assertEqual(pazaak.check_move(dict(action='play', hand_index=1, how='minus', say=''), TABLE), 'play 1 minus')
        self.assertEqual(pazaak.check_move(dict(action='play', hand_index=1, how='none', say=''), TABLE), 'play 1 plus')
        self.assertEqual(pazaak.check_move(dict(action='play', hand_index=3, how='-2', say=''), TABLE), 'play 3 -2')
        self.assertEqual(pazaak.check_move(dict(action='stand', hand_index=-1, how='none', say=''), TABLE), 'stand')
        self.assertEqual(pazaak.check_move(dict(action='end', hand_index=-1, how='none', say=''), TABLE), 'end')

    def test_what_the_table_does_not_allow_is_refused(self):
        for move in (dict(action='play', hand_index=2, how='none'), dict(action='play', hand_index=9, how='none'),
                     dict(action='play', hand_index=None, how='none'), dict(action='fold')):
            with self.assertRaises(ValueError):
                pazaak.check_move(move, TABLE)
        with self.assertRaises(ValueError):
            pazaak.check_move(dict(action='stand'), dict(TABLE, canStand=False))

    def test_a_card_that_only_adds_is_not_played_as_minus(self):
        # Seen 2026-11-17 on GPT-6 Luna: a plain +3 asked for 'as minus' ("Three off") was played as +3.
        with self.assertRaises(ValueError):
            pazaak.check_move(dict(action='play', hand_index=0, how='minus'), TABLE)
        hand = [dict(i=0, card='-4', used=False, playable=True)]
        with self.assertRaises(ValueError):
            pazaak.check_move(dict(action='play', hand_index=0, how='plus'), dict(TABLE, companion=dict(TABLE['companion'], hand=hand)))
        self.assertEqual(pazaak.check_move(dict(action='play', hand_index=0, how='none'), dict(TABLE, companion=dict(TABLE['companion'], hand=hand))), 'play 0')


class ALateMove(unittest.TestCase):
    """A move that comes back after the game has played that turn for them (seen 2026-11-17: 7 of 11 turns, and
    one move sent after the game had ended, which the table refused as a fault)."""

    def table(self, states, refuse=False):
        from concurrent.futures import Future
        from kotor_player2.controller import Controller

        class Bridge:
            last_pazaak = None
            sent = []

            def pazaak_state(self):
                return dict(states.pop(0) if len(states) > 1 else states[0])

            def pazaak_move(self, command):
                if refuse:
                    raise RuntimeError('Game refused companionpazaak: no companion game is on the board')
                Bridge.sent.append(command)
                return True

            def pazaak_builtin(self):
                pass

        class Client:
            def pazaak_move(self, *args):
                return dict(action='stand', hand_index=-1, how='none', say='')

        class Now:
            def submit(self, fn, *args):
                f = Future()
                f.set_result(fn(*args))
                return f

        class Profile:
            def snapshot(self):
                return dict(name='Dessa', game_client_id='x', history=[])

        c = Controller.__new__(Controller)
        c.bridge, c.profile, c.client_factory = Bridge(), Profile(), lambda key: Client()
        c.life_executor = c.table_executor = Now()
        c.state, c.said = dict(mode='player2'), []
        c._set = lambda **kw: c.said.append(kw.get('last_action'))
        c.pazaak = dict(partner='Host', calls=0, pending=None, last_look=0.0, moves=0, refused=0, said=0)
        return c, Bridge

    def test_a_move_for_a_board_that_has_moved_on_is_dropped(self):
        moved = dict(TABLE, companion=dict(TABLE['companion'], board=[8, 6, 3], total=17))
        c, Bridge = self.table([dict(TABLE), moved])
        c._watch_pazaak({}, 100.0)        # asks, on TABLE
        c._watch_pazaak({}, 105.0)        # the answer comes back; the board is now another
        self.assertEqual(Bridge.sent, [])
        self.assertEqual(c.pazaak['stale'], 1)
        self.assertEqual(c.pazaak['moves'], 0)

    def test_a_move_on_the_same_board_is_played(self):
        c, Bridge = self.table([dict(TABLE)])
        c._watch_pazaak({}, 100.0)
        c._watch_pazaak({}, 105.0)
        self.assertEqual(Bridge.sent, ['stand'])
        self.assertEqual(c.pazaak['moves'], 1)

    def test_a_move_after_the_game_has_ended_is_dropped_and_the_game_is_kept(self):
        ended = dict(active=False, last=dict(result='player_won', wager=0, moved=0))
        c, Bridge = self.table([dict(TABLE), ended])
        kept = []
        c._pazaak_over = lambda game, last: kept.append(last)
        c._watch_pazaak({}, 100.0)
        c._watch_pazaak({}, 105.0)
        self.assertEqual(Bridge.sent, [])
        self.assertEqual(kept, [ended['last']])

    def test_the_table_refusing_a_move_is_no_fault(self):
        c, Bridge = self.table([dict(TABLE)], refuse=True)
        c._watch_pazaak({}, 100.0)
        c._watch_pazaak({}, 105.0)        # must not raise
        self.assertEqual(c.pazaak['moves'], 0)
        self.assertEqual(c.pazaak['stale'], 1)

    def test_same_turn(self):
        self.assertTrue(pazaak.same_turn(TABLE, dict(TABLE)))
        self.assertFalse(pazaak.same_turn(TABLE, dict(TABLE, companionTurn=False)))
        self.assertFalse(pazaak.same_turn(TABLE, dict(TABLE, active=False)))
        self.assertFalse(pazaak.same_turn(TABLE, {}))
        self.assertFalse(pazaak.same_turn(TABLE, dict(TABLE, player=dict(TABLE['player'], sets=1))))
        used = [dict(c, used=True) if c['i'] == 0 else c for c in TABLE['companion']['hand']]
        self.assertFalse(pazaak.same_turn(TABLE, dict(TABLE, companion=dict(TABLE['companion'], hand=used))))

    def test_the_table_is_told_as_the_game_reports_it(self):
        words = pazaak.table_words(TABLE, 'Revan')
        self.assertIn('Your board: 8, 6 (total 14)', words)
        self.assertIn("Revan's board: 10, 7 (total 17); they have stood", words)
        self.assertIn('[2] -4, takes away only (used)', words)
        self.assertIn('[0] +3, adds only (playable)', words)
        self.assertIn('[1] +-2, played as plus or minus (playable)', words)
        self.assertIn('[3] special1 (playable)', words)
        self.assertIn('for fun', words)


class TheStake(unittest.TestCase):
    def test_for_fun_unless_credits_are_agreed(self):
        self.assertEqual(pazaak.stake_of(None), 0)
        self.assertEqual(pazaak.stake_of('50'), 50)
        for bad in ('-5', 'lots', '1e9', '9999999'):
            with self.assertRaises(ValueError):
                pazaak.stake_of(bad)

    def test_an_intent_to_play_is_with_their_partner_and_names_a_stake_or_none(self):
        self.assertIn('pazaak', KINDS)
        made = soften_decision(dict(reply='Deal them.', intent=dict(kind='pazaak', target_id=2, skill=None), build=None, remember=[]))
        self.assertEqual(made['intent'], dict(kind='pazaak', target_id=2, skill='0'))
        validate_decision(made)
        kept = soften_decision(dict(reply='Fifty says I win.', intent=dict(kind='pazaak', target_id=2, skill='50'), build=None, remember=[]))
        self.assertEqual(kept['intent']['skill'], '50')
        dropped = soften_decision(dict(reply='All your credits.', intent=dict(kind='pazaak', target_id=2, skill='all'), build=None, remember=[]))
        self.assertEqual(dropped['intent']['kind'], 'keep')


class WhatItLeaves(unittest.TestCase):
    def test_what_happened_says_whose_credits_moved(self):
        self.assertEqual(pazaak.outcome_words('Veya', 'Revan', dict(result='player_won', wager=40, moved=40)),
                         'Veya and Revan played a game of pazaak. Revan won, and Veya paid Revan 40 credits from their own purse.')
        self.assertIn('It was for fun', pazaak.outcome_words('Veya', 'Revan', dict(result='companion_won', wager=0, moved=0)))
        self.assertIn('you won', pazaak.over_note('Veya', 'Revan', dict(result='companion_won'), dict(pazaak_won=2, pazaak_lost=1)))


if __name__ == '__main__':
    unittest.main()
