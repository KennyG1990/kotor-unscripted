"""GEARCHECK-1 Phase 1 (#270): the boss check module, the ward essences and where wards come from."""
import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kotor_player2 import boss_checks as checks_mod  # noqa: E402
from kotor_player2 import mmo_raids as raids_mod  # noqa: E402
from kotor_player2.crafting.catalog import AUGMENT_ESSENCES  # noqa: E402


class CheckModuleTest(unittest.TestCase):
    def test_check_effects_use_the_engine_immunity_words(self):
        self.assertEqual('check:poison', checks_mod.check_effect('toxin'))
        self.assertEqual('damage+check:fear', checks_mod.check_effect('terror', damage_protected=True))
        self.assertEqual('check:mind', checks_mod.check_effect('MIND'))
        with self.assertRaises(KeyError):
            checks_mod.check_effect('telepathy')

    def test_settle_kills_only_the_unprotected_it_can_find(self):
        calls = []

        def op(*args):
            calls.append(args)
            if args[1] == 13:
                raise RuntimeError('Game refused')
            return {'ok': True, 'dead': True}

        res = {'protected': ['Ann'], 'unprotected': ['Bo', 'Cy', 'Ghost', 'Dee'], 'uncrafted': ['Cy']}
        out = checks_mod.settle(op, 'toxin', res, {'Ann': 10, 'Bo': 11, 'Cy': 12, 'Dee': 13})
        self.assertEqual([('kill', 11), ('kill', 12), ('kill', 13)], calls)
        self.assertEqual(['Bo', 'Cy'], out['killed'])
        self.assertEqual(['Ann'], out['protected'])
        self.assertEqual(['Cy'], out['uncrafted'])
        self.assertEqual('toxin', out['kind'])
        self.assertEqual([], checks_mod.settle(op, 'toxin', None, {})['killed'])

    def test_names_reads_as_plain_english(self):
        self.assertEqual('', checks_mod.names([]))
        self.assertEqual('Ann', checks_mod.names(['Ann']))
        self.assertEqual('Ann and Bo', checks_mod.names(['Ann', 'Bo']))
        self.assertEqual('Ann, Bo and Cy', checks_mod.names(['Ann', 'Bo', 'Cy']))

    def test_every_check_has_a_ward_in_the_catalog(self):
        for kind in checks_mod.CHECK_KINDS.values():
            self.assertIn(kind.ward, AUGMENT_ESSENCES, kind.key)
            prop = AUGMENT_ESSENCES[kind.ward]['prop']
            if kind.dc:
                # A threshold check: the ward carries that stat at the DC or more.
                self.assertEqual(kind.prop or kind.immunity, prop['kind'], kind.key)
                if kind.prop == 'damage_resistance':
                    self.assertEqual(kind.immunity, f"resist:{prop['subtype']}", kind.key)
                self.assertGreaterEqual(int(prop['value']), kind.dc, kind.key)
            else:
                self.assertEqual('immunity', prop['kind'], kind.key)
        for boss in checks_mod.BOSS_CHECKS.values():
            for key in boss['checks']:
                self.assertIn(key, checks_mod.CHECK_KINDS)


class WardEssenceTest(unittest.TestCase):
    def test_new_wards_are_bound_and_answer_their_threat(self):
        for wid, subtype, answers in (('antitoxin_filter', 'poison', 'venom'), ('steadfast_core', 'fear', 'terror')):
            spec = AUGMENT_ESSENCES[wid]
            self.assertEqual(subtype, spec['prop']['subtype'])
            self.assertTrue(spec['ward'])
            self.assertTrue(spec['bind_on_pickup'])
            self.assertEqual(answers, spec['answers'])
            self.assertIn('armor', spec['families'])

    def test_wards_drop_only_from_level_30_and_up(self):
        self.assertEqual(('stasis_dampener', 'crit_plating', 'insulated_weave', 'heat_sink_weave'),
                         checks_mod.wards_dropped_by(29))   # tier II's, from tier I
        self.assertEqual((), checks_mod.wards_dropped_by(9))
        self.assertEqual(('antitoxin_filter', 'steadfast_core', 'mind_ward', 'void_weave', 'stasis_dampener',
                          'crit_plating', 'insulated_weave', 'heat_sink_weave'), checks_mod.wards_dropped_by(34))

    def test_dismantling_never_yields_a_ward(self):
        src = (ROOT / 'kotor_player2' / 'crafting' / 'mgr_repair.py').read_text(encoding='utf-8')
        self.assertIn("and not v.get('ward')", src)

    def test_a_bound_ward_cannot_be_listed_for_trade(self):
        src = (ROOT / 'kotor_player2' / 'mmo_vendors.py').read_text(encoding='utf-8')
        self.assertIn("ess_spec.get('bind_on_pickup')", src)


class _Zone:
    def __init__(self, zone_id):
        self.zone_id = zone_id
        self.planet = 'Korriban'
        self.game_id = 'k1'


class _Cfg:
    galaxy_mode = 'combined'


class _Craft:
    server_seed = 7

    def __init__(self):
        self.essences = []

    def grant_salvage_core(self, *a):
        pass

    def add_material_lot(self, *a):
        pass

    def grant_schematic_scroll(self, *a):
        pass

    def grant_essence(self, name, eid, qty):
        self.essences.append((name, eid, qty))
        return True, ''


class _Daemon:
    def __init__(self, zone_id):
        self.zone = _Zone(zone_id)
        self.config = _Cfg()
        self.craft_mgr = _Craft()
        self.boss = {'name': 'Dread Lord of Korriban'}
        self.players = {}
        self._dirty_players = set()
        self.given = []

    def _give_item_to_guest(self, tref, tpl, *, expected_name=None):
        self.given.append((tref, tpl))
        return True

    def _ensure_player(self, name, mark_dirty=False):
        return self.players.setdefault(name, {'reputation': {}})


class _AlwaysLow(random.Random):
    def random(self):
        return 0.0


class _AlwaysHigh(random.Random):
    def random(self):
        return 0.99


class WorldBossWardDropTest(unittest.TestCase):
    def test_a_level_30_plus_world_boss_can_drop_a_krayt_ward(self):
        daemon = _Daemon('korr_m36aa')  # level 34 in the combined galaxy
        out = raids_mod.award_world_boss_rewards(daemon, {'id': 5}, 'Ann', rng=_AlwaysLow(3))
        self.assertIn(out['ward'], ('antitoxin_filter', 'steadfast_core'))
        self.assertEqual([('Ann', out['ward'], 1)], daemon.craft_mgr.essences)

    def test_no_ward_on_a_miss_or_below_level_30(self):
        daemon = _Daemon('korr_m36aa')
        self.assertIsNone(raids_mod.award_world_boss_rewards(daemon, {'id': 5}, 'Ann', rng=_AlwaysHigh(3))['ward'])
        daemon = _Daemon('tar_m03aa')  # level 8
        self.assertIsNone(raids_mod.award_world_boss_rewards(daemon, {'id': 5}, 'Ann', rng=_AlwaysLow(3))['ward'])
        self.assertEqual([], daemon.craft_mgr.essences)


if __name__ == '__main__':
    unittest.main()
