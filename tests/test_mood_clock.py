"""Two more rules on mood (2026-11-12). A hurt also fades by the clock, minutes with them in the
game, whichever comes first; and a good mood lingers half as long as a hurt of the same depth would, is ended by
any new hurt, and earns the player nothing by itself. Both are scaled by temperament as the exchanges are. How
they play out with the controller is in test_mood."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from kotor_player2.controller import OPENING_CHANCE  # noqa: E402
from kotor_player2.persona import mood_stage  # noqa: E402
from kotor_player2.profile import (GLAD_PART, HURT_MINUTES, TEMPERAMENTS, first_nature, glad, glad_lasts, glad_minutes,  # noqa: E402
                                   hurt_lasts, hurt_minutes, lingering)


def nature(name):
    return first_nature(dict(temperament=name, why=''))


def kept(*lines):
    """Kept lines, oldest first: (how it landed, depth, seconds of play when it was said or None, carried)."""
    out = []
    for number, (landed, depth, at, *carried) in enumerate(lines):
        entry = dict(about='Line %d.' % number, thought='', landed=landed, depth=depth)
        out.append(dict(entry, **({} if at is None else dict(played=at)), **(dict(carried=True) if carried else {})))
    return out


class ByTheClock(unittest.TestCase):
    def test_the_owners_numbers(self):
        self.assertEqual(HURT_MINUTES, {1: 5, 2: 20, 3: 60})
        self.assertEqual(GLAD_PART, 0.5)
        self.assertEqual(OPENING_CHANCE['silence'], 0.2)        # speaking into a silence: lowered from 0.35

    def test_minutes_are_scaled_by_temperament_as_exchanges_are(self):
        table = {name: [hurt_minutes(depth, nature(name)) for depth in (1, 2, 3)] for name in TEMPERAMENTS}
        self.assertEqual(table, dict(
            stoic=[0, 5, 15], steady=[0, 10, 30], proud=[0, 20, 60],
            easygoing=[0, 10, 30], even_tempered=[0, 20, 60], brooding=[0, 40, 120],
            hot_tempered=[2.5, 10, 30], sensitive=[5, 20, 60], resentful=[10, 40, 120]))
        self.assertEqual([hurt_minutes(d) for d in (1, 2, 3)], [0, 20, 60])              # no temperament stated yet

    def test_a_hurt_fades_when_its_minutes_are_up_though_few_lines_were_said(self):
        record = kept(('stung', 2, 600))
        self.assertEqual(lingering(record, None, 600), dict(about='Line 0.', ago=1, depth=2, left=4, minutes=20))
        self.assertEqual(lingering(record, None, 600 + 19.5 * 60)['minutes'], 1)
        self.assertIsNone(lingering(record, None, 600 + 20 * 60))
        self.assertEqual(lingering(kept(('stung', 3, 0)), nature('brooding'), 119 * 60)['minutes'], 1)
        self.assertIsNone(lingering(kept(('stung', 3, 0)), nature('brooding'), 120 * 60))

    def test_and_when_its_exchanges_are_up_though_no_time_has_gone_by(self):
        record = kept(('stung', 2, 0), *[('unmoved', 0, 0)] * 4)
        self.assertIsNone(lingering(record, None, 1))

    def test_a_line_that_was_not_timed_fades_by_exchanges_alone(self):
        record = kept(('stung', 2, None))
        self.assertEqual(lingering(record, None, 10 ** 6), dict(about='Line 0.', ago=1, depth=2, left=4))
        self.assertEqual(lingering(kept(('stung', 2, 0))), dict(about='Line 0.', ago=1, depth=2, left=4))   # no clock given
        self.assertEqual(lingering(kept(('stung', 2, True)), None, 10 ** 6)['left'], 4)                     # not a time

    def test_a_deep_old_hurt_outlasts_a_slight_new_one_on_the_clock_too(self):
        record = kept(('stung', 3, 0), ('uneasy', 1, 1500))
        self.assertEqual(lingering(record, nature('sensitive'), 1800)['about'], 'Line 0.')     # 30 of its 60 minutes gone
        self.assertEqual(lingering(record, nature('sensitive'), 1500 + 4 * 60)['minutes'], 31)   # still the deep one's count
        self.assertIsNone(lingering(record, nature('sensitive'), 3600 + 60))                   # and then both are gone


class AGoodMood(unittest.TestCase):
    def test_it_stays_half_as_long_as_a_hurt_would(self):
        table = {name: [glad_lasts(depth, nature(name)) for depth in (1, 2, 3)] for name in TEMPERAMENTS}
        # Decided 2026-11-12: holding a grudge does not lengthen a good mood, and letting go does not
        # shorten it. Only how easily they are moved counts, so each row of three is alike.
        self.assertEqual(table, dict(
            stoic=[0, 1, 2], steady=[0, 1, 2], proud=[0, 1, 2],
            easygoing=[0, 2, 4], even_tempered=[0, 2, 4], brooding=[0, 2, 4],
            hot_tempered=[1, 2, 4], sensitive=[1, 2, 4], resentful=[1, 2, 4]))
        minutes = {name: [glad_minutes(depth, nature(name)) for depth in (1, 2, 3)] for name in TEMPERAMENTS}
        self.assertEqual((minutes['proud'], minutes['brooding'], minutes['resentful'], minutes['hot_tempered']),
                         ([0, 5, 15], [0, 10, 30], [2.5, 10, 30], [2.5, 10, 30]))
        self.assertEqual(hurt_lasts(3, nature('resentful')), 16)              # the grudge itself is as long as it was
        for name in TEMPERAMENTS:
            for depth in (1, 2, 3):
                self.assertLessEqual(glad_lasts(depth, nature(name)), max(1, hurt_lasts(depth, nature(name))))

    def test_a_line_that_warmed_them_is_still_with_them_for_the_next_two(self):
        self.assertEqual(glad(kept(('warmed', 2, 0))), dict(about='Line 0.', ago=1, depth=2, left=2))
        self.assertEqual(glad(kept(('warmed', 2, 0), ('unmoved', 0, 0))), dict(about='Line 0.', ago=2, depth=2, left=1))
        self.assertIsNone(glad(kept(('warmed', 2, 0), ('unmoved', 0, 0), ('unmoved', 0, 0))))
        self.assertIsNone(glad(kept(('pleased', 1, 0))))                 # a passing pleasure does not stay with most people
        self.assertEqual(glad(kept(('pleased', 1, 0)), nature('sensitive'))['left'], 1)
        for nothing in ([], None, kept(('unmoved', 0, 0)), kept(('stung', 2, 0))):
            self.assertIsNone(glad(nothing))

    def test_and_for_half_the_minutes(self):
        record = kept(('warmed', 2, 0))
        self.assertEqual(glad(record, None, 0)['minutes'], 10)
        self.assertEqual(glad(record, None, 9 * 60 + 1)['minutes'], 1)
        self.assertIsNone(glad(record, None, 10 * 60))

    def test_any_hurt_since_ends_it(self):
        self.assertIsNone(glad(kept(('warmed', 3, 0), ('uneasy', 1, 0))))
        self.assertIsNone(glad(kept(('warmed', 3, 0), ('stung', 2, 0), ('unmoved', 0, 0))))
        self.assertEqual(glad(kept(('warmed', 3, 0), ('uneasy', 1, 0, True)))['about'], 'Line 0.')   # the old hurt speaking is not one
        self.assertEqual(glad(kept(('stung', 2, 0), ('warmed', 2, 0)))['about'], 'Line 1.')          # a hurt before it does not

    def test_the_mood_speaking_is_not_a_new_good_mood(self):
        record = kept(('warmed', 2, 0), ('unmoved', 0, 0, True), ('unmoved', 0, 0, True))
        self.assertIsNone(glad(record))                                    # it did not start over with each line
        self.assertEqual(glad(kept(('pleased', 1, 0), ('warmed', 3, 0), ('unmoved', 0, 0)))['about'], 'Line 1.')   # the deepest

    def test_what_they_are_told_of_it(self):
        self.assertEqual(mood_stage(dict(inner=kept(('warmed', 2, 0)))),
                         '[You are still glad of what they said a moment ago: "Line 0." It is in your thought, and your '
                         'answer is a little warmer and easier for it.]')
        self.assertTrue(mood_stage(dict(inner=kept(('warmed', 3, 0), ('unmoved', 0, 0)))).startswith(
            '[What they said 2 exchanges ago still means a great deal to you: "Line 0."'))
        self.assertTrue(mood_stage(dict(inner=kept(('pleased', 1, 0)), nature=nature('sensitive'))).startswith(
            '[What they said a moment ago left you in slightly better spirits:'))
        self.assertEqual(mood_stage(dict(inner=kept(('warmed', 2, 0)), played=10 * 60)), '')       # the clock is theirs too

    def test_a_hurt_that_is_still_with_them_comes_before_a_good_mood(self):
        record = kept(('stung', 3, 0), ('warmed', 2, 0))          # the kindness did not go as deep as the hurt
        self.assertTrue(mood_stage(dict(inner=record)).startswith('[What they said 2 exchanges ago is still raw:'))


if __name__ == '__main__':
    unittest.main()
