"""Regression cases for the cross-game inventory comparison in #292."""
from copy import deepcopy

from tools.k2_travel_keeps_level_hidden_check import inventory_preserved


def test_inventory_requires_restoration_with_exactly_one_kit():
    original = [('k1only', 1, 'crafted'), ('g_i_medeqpmnt01', 1, '')]
    kit = [(k, 1, '') for k in ('a_light_01', 'w_melee_01', 'w_blaste_01', 'g_w_fraggren01',
                                'g_w_iongren01', 'g_i_medeqpmnt01')]
    k2 = kit + [('g_i_medeqpmnt01', 1, '')]
    returned = original + kit
    worlds = [dict(items=list(items)) for items in
              (original, original, k2, returned, returned, returned, k2, returned, returned)]
    assert inventory_preserved(worlds)
    for index, changed in [(3, returned[1:]), (8, returned + kit), (6, k2[:-1]),
                           (4, [('k1only', 1, 'other')] + returned[1:])]:
        bad = deepcopy(worlds)
        bad[index]['items'] = changed
        assert not inventory_preserved(bad)
