"""The limit on Player2 calls shared by every companion (budget.py)."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kotor_player2.budget import BACKGROUND_SHARE, OverBudget, CallBudget, WAIT_SECONDS  # noqa: E402
from kotor_player2.player2 import Player2Error  # noqa: E402


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def budget(per_minute=4, **more):
    clock = Clock()
    return CallBudget(per_minute, clock=clock, sleep=clock.sleep, **more), clock


class Answering(unittest.TestCase):
    def test_up_to_the_limit_goes_through_at_once(self):
        b, clock = budget(4)
        for _ in range(4):
            b.take('companion_decision', 'A')
        self.assertEqual(clock.now, 1000.0)
        self.assertEqual(b.snapshot()['counts']['A'], dict(made=4, refused=0))

    def test_past_the_limit_a_reply_waits_for_room_instead_of_being_dropped(self):
        b, clock = budget(2)
        b.take('companion_decision', 'A')
        clock.now += 35
        b.take('companion_decision', 'A')
        b.take('companion_read_and_answer', 'A')       # waits until the first call is a minute old
        self.assertGreaterEqual(clock.now, 1060.0)
        self.assertLess(clock.now, 1000.0 + 35 + WAIT_SECONDS + 1)

    def test_a_reply_that_cannot_get_room_in_time_is_refused(self):
        b, clock = budget(1)
        b.take('companion_decision', 'A')
        clock.now += 1
        with self.assertRaises(OverBudget):
            b.take('companion_decision', 'A')
        self.assertEqual(b.snapshot()['counts']['A'], dict(made=1, refused=1))


class EachCompanion(unittest.TestCase):
    """Raised for two companions on 2026-11-17. Seen that day on GPT-6 Luna: with two companions sharing 6 a minute,
    a talk aboard never began and a reply waited 30 s for room and was dropped."""

    def test_two_companions_in_play_have_the_limit_each(self):
        b, clock = budget(3)
        b.take('companion_decision', 'A')
        for _ in range(5):
            b.take('companion_decision', 'B')
        self.assertEqual(clock.now, 1000.0)                 # six between two, at once
        self.assertEqual(b.snapshot()['minute_limit'], 6)
        with self.assertRaises(OverBudget):
            b.take('companion_appraisal', 'A')              # background still only below half of it

    def test_one_who_has_stopped_asking_no_longer_counts(self):
        from kotor_player2.budget import ACTIVE_SECONDS
        b, clock = budget(3)
        b.take('companion_decision', 'A')
        b.take('companion_decision', 'B')
        clock.now += ACTIVE_SECONDS
        self.assertEqual(b.minute_limit(), 3)
        b.take('companion_decision', 'A')
        self.assertEqual(b.snapshot()['minute_limit'], 3)

    def test_the_day_is_the_same_for_two(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            b, clock = budget(6, daily=2, day_file=Path(folder) / 'day.json')   # 2 J: four calls at 0.5
            for who in 'ABAB':
                b.take('companion_decision', who)
            with self.assertRaises(OverBudget) as told:
                b.take('companion_decision', 'A')
            self.assertFalse(told.exception.minute)


class Waits(unittest.TestCase):
    def test_a_character_being_written_waits_the_whole_minute_and_always_finds_room(self):
        b, clock = budget(1)
        b.take('companion_character', 'A')
        clock.now += 1
        b.take('companion_character', 'A')             # 59 s more: past WAIT_SECONDS, still let through
        self.assertGreaterEqual(clock.now, 1060.0)
        self.assertGreater(clock.now - 1001.0, WAIT_SECONDS)

    def test_a_pazaak_turn_is_answering_but_waits_less_than_the_games_own_20_s(self):
        b, clock = budget(4)
        for _ in range(3):
            b.take('companion_decision', 'A')
        b.take('companion_pazaak', 'A')                # past half the minute: background would be refused here
        with self.assertRaises(OverBudget) as refused:
            b.take('companion_pazaak', 'A')
        self.assertTrue(refused.exception.minute)
        self.assertLess(clock.now - 1000.0, 20)

    def test_a_refusal_says_whether_only_the_minute_was_full(self):
        b, clock = budget(1, floor=1000, joules=lambda: 10)
        with self.assertRaises(OverBudget) as poor:
            b.take('companion_decision', 'A')
        self.assertFalse(poor.exception.minute)


class Background(unittest.TestCase):
    def test_background_only_while_the_minute_is_less_than_half_spent(self):
        b, clock = budget(4)
        self.assertEqual(BACKGROUND_SHARE, 0.5)
        b.take('companion_life_chapter', 'A')
        b.take('companion_appraisal', 'A')
        with self.assertRaises(OverBudget):
            b.take('companion_thread', 'A')                 # refused at once, no waiting
        self.assertEqual(clock.now, 1000.0)
        b.take('companion_decision', 'A')                   # the player's reply still has room
        b.take('companion_decision', 'A')

    def test_a_refusal_is_a_player2_error_the_program_already_handles(self):
        self.assertTrue(issubclass(OverBudget, Player2Error))


class Floor(unittest.TestCase):
    def test_below_the_floor_nothing_is_called(self):
        balance = [3200]
        b, clock = budget(10, floor=3000, joules=lambda: balance[0])
        b.take('companion_decision', 'A')
        balance[0] = 2900
        clock.now += 31                                     # the balance is looked at again
        with self.assertRaises(OverBudget):
            b.take('companion_decision', 'A')

    def test_an_unreadable_balance_does_not_stop_them(self):
        def broken():
            raise OSError('no app')
        b, _ = budget(10, floor=3000, joules=broken)
        b.take('companion_decision', 'A')


class Guard(unittest.TestCase):
    def test_every_structured_call_of_a_client_is_counted(self):
        class Client:
            def _structured(self, messages, name, *rest, **named):
                return name
        b, _ = budget(1)
        one, two = b.guard(Client(), 'A'), b.guard(Client(), 'B')
        self.assertEqual(one._structured([], 'companion_decision'), 'companion_decision')
        with self.assertRaises(OverBudget):
            two._structured([], 'companion_life_chapter')
        self.assertIs(one.budget, b)

    def test_only_a_call_a_model_answered_counts_against_the_minute_and_the_day(self):
        from kotor_player2.player2 import _with_answered
        outcome = []

        class Client:
            def _structured(self, messages, name, *rest, **named):
                raise outcome[0]
        b, clock = budget(2, daily=200)
        c = b.guard(Client(), 'A')
        outcome[:] = [Player2Error('Player2 HTTP 400. turned away upstream')]
        for _ in range(10):                                # turned away ten times: none of it counted
            with self.assertRaises(Player2Error):
                c._structured([], 'companion_decision')
        self.assertEqual(len(b.calls), 0)
        self.assertEqual(b.day['calls'], 0)
        self.assertEqual(clock.now, 1000.0)                # never waited for room
        self.assertEqual(b.counts['A'], dict(made=0, refused=0, unanswered=10))
        outcome[:] = [_with_answered(Player2Error('Player2 returned an invalid structured answer'), True)]
        with self.assertRaises(Player2Error):
            c._structured([], 'companion_decision')
        self.assertEqual(len(b.calls), 1)                  # a model answered (and cost joules), even if unusably
        self.assertEqual(b.day['calls'], 1)

    def test_a_refusal_by_the_limit_itself_gives_nothing_back(self):
        class Client:
            def _structured(self, messages, name, *rest, **named):
                return name
        b, _ = budget(1)
        c = b.guard(Client(), 'A')
        c._structured([], 'companion_decision')
        with self.assertRaises(OverBudget):
            c._structured([], 'companion_life_chapter')
        self.assertEqual(len(b.calls), 1)

    def test_a_limit_must_be_a_whole_number(self):
        for bad in (0, -1, 2.5, None):
            with self.assertRaises(ValueError):
                CallBudget(bad)


if __name__ == '__main__':
    unittest.main()
