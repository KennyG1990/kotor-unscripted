"""A day's allowance of joules for every companion together (the owner, 2026-11-16: under 200 joules a real day)."""
from datetime import date
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kotor_player2.budget import CALL_JOULES, DAILY_JOULES, PER_MINUTE, CallBudget, OverBudget  # noqa: E402


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class Day:
    def __init__(self, d=date(2026, 11, 16)):
        self.d = d

    def __call__(self):
        return self.d


def allowance(daily=10, balance=None, day_file=None, today=None):
    clock = Clock()
    wallet = dict(j=balance)
    b = CallBudget(1000, clock=clock, sleep=clock.sleep, daily=daily, day_file=day_file, today=today or Day(),
                   joules=(lambda: wallet['j']) if balance is not None else None)
    return b, clock, wallet


class TheDay(unittest.TestCase):
    def test_the_owners_numbers(self):
        self.assertEqual(DAILY_JOULES, 200)
        self.assertLessEqual(PER_MINUTE, 6)

    def test_every_call_counts_at_least_its_share_and_the_day_stops_when_spent(self):
        b, _, _ = allowance(daily=10)
        calls = int(10 / CALL_JOULES)
        for _ in range(calls):
            b.take('companion_decision', 'A')
        with self.assertRaises(OverBudget) as told:
            b.take('companion_decision', 'A')
        self.assertIn('used up', str(told.exception))

    def test_background_stops_at_half_the_day_and_replies_go_on(self):
        b, _, _ = allowance(daily=10)
        for _ in range(int(5 / CALL_JOULES)):
            b.take('companion_decision', 'A')
        with self.assertRaises(OverBudget):
            b.take('companion_life_chapter', 'A')
        b.take('companion_decision', 'A')

    def test_what_the_balance_says_was_spent_counts_when_it_is_more(self):
        b, clock, wallet = allowance(daily=10, balance=500)
        b.take('companion_decision', 'A')
        wallet['j'] = 489                                  # 11 joules gone: more than the calls counted
        clock.now += 31
        with self.assertRaises(OverBudget):
            b.take('companion_decision', 'A')

    def test_a_new_day_begins_afresh(self):
        today = Day()
        b, _, _ = allowance(daily=1, today=today)
        b.take('companion_decision', 'A')
        b.take('companion_decision', 'A')
        with self.assertRaises(OverBudget):
            b.take('companion_decision', 'A')
        today.d = date(2026, 11, 17)
        b.take('companion_decision', 'A')

    def test_a_restart_does_not_begin_the_day_again(self):
        with tempfile.TemporaryDirectory() as folder:
            kept = Path(folder) / 'joules-today.json'
            b, _, _ = allowance(daily=2, day_file=kept)
            for _ in range(3):
                b.take('companion_decision', 'A')
            self.assertEqual(json.loads(kept.read_text())['calls'], 3)
            again, _, _ = allowance(daily=2, day_file=kept)
            again.take('companion_decision', 'A')
            with self.assertRaises(OverBudget):
                again.take('companion_decision', 'A')

    def test_without_an_allowance_nothing_changes(self):
        b, _, _ = allowance(daily=None)
        for _ in range(50):
            b.take('companion_life_chapter', 'A')
        self.assertIsNone(b.snapshot()['spent_today'])


class EveryRealCall(unittest.TestCase):
    def test_a_companion_on_their_own_draws_on_the_day_and_a_stand_in_does_not(self):
        from kotor_player2.controller import Controller
        from kotor_player2.player2 import Player2Client
        from kotor_player2.profile import ProfileStore
        from kotor_player2 import budget as budgets
        with tempfile.TemporaryDirectory() as folder:
            store = ProfileStore(Path(folder) / 'p.json')

            class Bridge:
                guest = None

            real = Controller(folder, store, bridge=Bridge(), client_factory=Player2Client)
            client = real.client_factory('01234567-89ab-cdef-0123-456789abcdef')
            self.assertIs(client.budget, budgets.day_budget(folder))
            stand_in = Controller(folder, store, bridge=Bridge(),
                                  client_factory=lambda key: Player2Client(key, opener=object()))
            self.assertFalse(hasattr(stand_in.client_factory('01234567-89ab-cdef-0123-456789abcdef'), 'budget'))
            for c in (real, stand_in):
                for pool in (c.executor, c.health_executor, c.memory_executor):
                    pool.shutdown(wait=True, cancel_futures=True)
                c.close_memory()


if __name__ == '__main__':
    unittest.main()


class TestToolsOwnRate(unittest.TestCase):
    """KOTOR_PLAYER2_CALLS_PER_MINUTE: the test tools' checks ask in bursts (seen 2026-11-22 in GitHub's cloud:
    replies refused at 6 a minute and counted as faults of the model). A player's own setting is kept otherwise."""

    def test_set_it_is_used_and_unset_or_unreadable_the_setting_stands(self):
        import os
        from unittest import mock
        from kotor_player2.budget import calls_per_minute
        # Restoring os.environ in place can drop empty inherited values for later Windows child processes.
        with mock.patch.object(os, 'environ', dict(os.environ, KOTOR_PLAYER2_CALLS_PER_MINUTE='60')):
            self.assertEqual(calls_per_minute(6), 60)
        for value in ('', 'many', '0', '-3', '2.5'):
            with mock.patch.object(os, 'environ', dict(os.environ, KOTOR_PLAYER2_CALLS_PER_MINUTE=value)):
                self.assertEqual(calls_per_minute(6), 6)
        with mock.patch.object(os, 'environ', {}):
            self.assertEqual(calls_per_minute(PER_MINUTE), PER_MINUTE)
