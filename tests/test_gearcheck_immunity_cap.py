"""GEARCHECK-1 (#270): a crafted item carries two immunities at most (decided 2026-12-11)."""
from __future__ import annotations

import unittest

from kotor_player2.crafting import rules_crystals


class CraftedImmunityCapTest(unittest.TestCase):
    def test_the_cap_is_two(self):
        self.assertEqual(rules_crystals.MAX_CRAFTED_IMMUNITIES, 2)
        self.assertEqual(rules_crystals.MAX_IMMUNITIES_PER_CRAFTED_ITEM, 2)

    def test_a_ward_fits_beside_one_immunity(self):
        base = [{'kind': 'immunity', 'subtype': 'poison'}]
        ok, err, to_add = rules_crystals.check_essence_fit_cap(base, 'mind_ward')
        self.assertTrue(ok, err)
        self.assertEqual([p.get('subtype') for p in to_add], ['mind_affecting'])

    def test_a_third_immunity_on_one_item_is_refused(self):
        base = [{'kind': 'immunity', 'subtype': 'poison'}, {'kind': 'immunity', 'subtype': 'fear'}]
        ok, err, to_add = rules_crystals.check_essence_fit_cap(base, 'mind_ward')
        self.assertFalse(ok)
        self.assertEqual(to_add, [])
        self.assertIn('2 at most', err)

    def test_the_same_immunity_again_adds_nothing_and_is_not_refused(self):
        base = [{'kind': 'immunity', 'subtype': 'poison'}, {'kind': 'immunity', 'subtype': 'mind_affecting'}]
        ok, err, to_add = rules_crystals.check_essence_fit_cap(base, 'mind_ward')
        self.assertTrue(ok, err)
        self.assertEqual(to_add, [])


if __name__ == '__main__':
    unittest.main()
