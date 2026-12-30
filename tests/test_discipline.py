"""Their discipline: what they fight with, chosen once, and what follows from it (discipline.py)."""
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_build  # noqa: E402
from test_arms import FACTS, OWN, PISTOL, SWORD, holding, offered  # noqa: E402
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402
from test_doing import Port  # noqa: E402

from kotor_player2 import arms, discipline  # noqa: E402
from kotor_player2.build import legal_level_choice  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

KINDS = dict(FACTS, kinds=[dict(k, wield={12: 4, 14: 5, 1: 2}.get(k['base'], 0)) for k in FACTS['kinds']])
RIFLE = dict(tpl='g_w_blstrrfl001', name='Blaster Rifle', baseItem=14, slots=[4])


class WhatItIs(unittest.TestCase):
    def test_it_is_kept_as_a_way_of_fighting_and_a_reason(self):
        self.assertEqual(discipline.clean(dict(arms='rifle', why='  Ten years on a  picket line. ')),
                         dict(arms='rifle', why='Ten years on a picket line.', chosen_by='them'))
        for nothing in (None, {}, dict(arms='spoon'), 'rifle'):
            self.assertIsNone(discipline.clean(nothing))
        with self.assertRaises(ValueError):
            discipline.check(dict(why='I fight.'))

    def test_a_weapon_fits_a_discipline_by_how_the_game_says_it_is_held(self):
        pistol, rifle, sword = ({'wield': w, 'label': l} for w, l in ((4, 'Blaster_Pistol'), (5, 'Blaster_Rifle'), (2, 'Short_Sword')))
        self.assertTrue(discipline.fits('pistol', pistol))
        self.assertTrue(discipline.fits('two_pistols', pistol))
        self.assertFalse(discipline.fits('pistol', rifle))
        self.assertTrue(discipline.fits('two_blades', sword))
        self.assertFalse(discipline.fits('blade', {'wield': 2, 'label': 'Lightsaber'}))
        self.assertTrue(discipline.fits('lightsaber', {'wield': 2, 'label': 'Lightsaber'}))

    def test_the_side_they_are_on_holds_back_the_other_sides_powers(self):
        """2026-11-15: a light-side companion does not use Force lightning."""
        self.assertEqual(discipline.holds(90), discipline.HOLD_DARK)
        self.assertEqual(discipline.holds(10), discipline.HOLD_LIGHT)
        self.assertEqual(discipline.holds(50), 0)                   # neither: nothing held back
        self.assertEqual(discipline.holds(None), 0)
        self.assertIn('lightning', discipline.rule(dict(arms='pistol', why=''), 90))
        self.assertIn("light side's powers are not for you", discipline.rule(dict(arms='pistol', why=''), 10))

    def test_they_are_asked_from_their_own_life_or_to_explain_what_was_picked(self):
        system, user = (m['content'] for m in discipline.messages('WHO YOU ARE: Dessa.'))
        self.assertIn('Not what would be strongest; what they would actually carry.', system)
        self.assertEqual(user, 'What do you fight with?')
        self.assertIn('you fight with a blaster rifle', discipline.messages('x', chosen='rifle')[1]['content'])


class ItDecidesTheirGrowth(unittest.TestCase):
    """What they learn follows their discipline, whatever they happen to hold."""
    def test_with_a_rifle_discipline_a_pistol_in_hand_does_not_make_them_a_pistol_fighter(self):
        notes, wasted = arms.feat_notes(offered(32, 33, 35, 92, 91), KINDS, OWN, holding(PISTOL), 'rifle')
        self.assertEqual(notes[33], 'for a blaster rifle, your discipline')
        self.assertEqual(wasted, {32, 35, 91})                     # the pistol and blade focus, and a close-combat attack
        self.assertIn('which is your discipline', notes[92])

    def test_they_build_toward_it_before_they_find_such_a_weapon(self):
        notes, wasted = arms.feat_notes(offered(32, 35), KINDS, OWN, holding(), 'blade')
        self.assertEqual((notes[35], wasted), ('for a single blade, your discipline', {32}))
        self.assertIn(35, arms.preferred(offered(84, 35), KINDS, OWN, holding(), 'blade'))

    def test_a_level_takes_what_fits_it(self):
        options = offered(32, 33)
        notes, wasted = arms.feat_notes(options, KINDS, OWN, holding(PISTOL), 'rifle')
        options.update(notes=notes, wasted=sorted(wasted), prefer=arms.preferred(options, KINDS, OWN, holding(PISTOL), 'rifle'))
        _, summary = legal_level_choice(options, dict(feats=[32]))
        self.assertEqual(summary['feats'], ['Weapon Focus: Blaster Rifle'])

    def test_a_weapon_of_their_discipline_is_taken_up_first(self):
        self.assertEqual(arms.to_hand(KINDS, OWN, holding(bag=[PISTOL, SWORD, RIFLE]), 'blade')[0], 'g_w_shortswrd01')
        self.assertEqual(arms.to_hand(KINDS, OWN, holding(bag=[PISTOL, SWORD, RIFLE]), 'rifle')[0], 'g_w_blstrrfl001')


class TheGamesSide(unittest.TestCase):
    def test_their_alignment_is_read_from_the_hosts_list_of_players(self):
        temp = temp_dir()
        self.addCleanup(temp.cleanup)
        bridge = object.__new__(GameBridge)
        bridge.profile = ProfileStore(Path(temp.name) / 'p.json')
        name = bridge.profile.snapshot()['name']
        bridge.host = Port(dict(netstatus=dict(clients=[dict(name='Someone', guest=dict(alignment=10)), dict(name=name, guest=dict(alignment=85))])))
        self.assertEqual(bridge.own_alignment(), 85)
        bridge.host = None
        self.assertIsNone(bridge.own_alignment())

    def test_the_call_that_states_it_is_made_with_who_they_are(self):
        temp = temp_dir()
        self.addCleanup(temp.cleanup)
        profile = ProfileStore(Path(temp.name) / 'profile.json')
        profile.configure({'game_client_id': GAME_ID})
        profile.set_sheet(sheet())
        self.assertTrue(hasattr(Player2Client(GAME_ID), 'choose_discipline'))


class Stating(test_build.Mind):
    asked = []

    def choose_discipline(self, profile, own=None, chosen=None):
        Stating.asked.append(chosen)
        return discipline.check(dict(arms='rifle' if chosen is None else 'pistol', why='Ten years on a picket line.'))

    def choose_style(self, profile, own=None, gear=None):
        return dict(feats=True, powers=True, grenades=True, why='')

    def choose_gear(self, profile, gear_now, recent=(), asked=(), own=None):
        return dict(changes=[], why='')


class Sided(test_build.Bridge):
    def __init__(self):
        super().__init__()
        self.waiting, self.gear_tick, self.held, self.asked, self.alignment = [], None, [], [], 90

    def observe(self):
        return dict(connected=True, actions_allowed=True, module='end_m01aa', own=dict(id=340, name='Dessa', hp=9, maxhp=9),
                    own_sheet=dict(OWN))

    def brain_holds(self, body_id, mask):
        self.held.append(mask)
        return True

    def auto_fight(self, on):
        self.asked.append(on)
        return True

    def own_alignment(self):
        return self.alignment


class InTheRunningCompanion(unittest.TestCase):
    def setUp(self):
        Stating.asked = []
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID})
        self.profile.set_sheet(sheet())
        self.profile.mark_introduced()
        self.bridge = Sided()
        self.controller = Controller(self.temp.name, self.profile, bridge=self.bridge, client_factory=Stating)
        self.controller._set(mode='player2')

    tearDown = __import__('test_doing').WhatTheyAreToldHappened.tearDown
    remembered = __import__('test_doing').WhatTheyAreToldHappened.remembered

    def run_for(self, ticks=1):
        for _ in range(ticks):
            self.controller.last_observe = 0
            self.controller.tick()
            deadline = time.monotonic() + 5
            while any(f is not None and not f.done() for f in (self.controller.discipline_future, self.controller.style_future)) and time.monotonic() < deadline:
                time.sleep(0.01)

    def test_left_to_them_they_state_it_once_from_their_life(self):
        self.run_for(4)
        self.assertEqual(Stating.asked, [None])
        self.assertEqual(self.profile.snapshot()['discipline'], dict(arms='rifle', why='Ten years on a picket line.', chosen_by='them'))
        self.assertIn('Dessa fights with a blaster rifle. Their reason: "Ten years on a picket line."', self.remembered())

    def test_picked_by_the_player_it_is_theirs_and_they_only_explain_it(self):
        self.profile.choose_arms('pistol')
        self.run_for(3)
        self.assertEqual(Stating.asked, ['pistol'])
        self.assertEqual(self.profile.snapshot()['discipline']['arms'], 'pistol')
        self.assertEqual(self.profile.snapshot()['discipline']['chosen_by'], 'player')

    def test_while_the_game_cannot_say_the_last_side_it_said_stands(self):
        """Seen in a hidden game, 2026-11-15: with their body out of the world nothing was read, and the hold on the
        dark side's powers fell away."""
        self.run_for(3)
        self.bridge.alignment = None
        self.controller.alignment_seen = (0, self.controller.alignment_seen[1])
        self.controller.fight_set = None
        self.run_for(2)
        self.assertTrue(self.bridge.held[-1] & discipline.HOLD_DARK)

    def test_an_empty_hand_takes_up_a_weapon_of_their_discipline_without_waiting(self):
        """Seen with Player2 answering on Haiku, 2026-11-15: its look over its gear did not come round in time, and
        it fought four waves bare-handed with a pistol in its pack."""
        self.profile.set_discipline(dict(arms='blade', why='', chosen_by='them'))
        self.bridge.fight_facts = lambda: KINDS
        self.bridge.gear_now = test_build.gear(bag=[dict(PISTOL, description=''), dict(SWORD, description='')], on={})
        self.bridge.gear_tick = (1, 1)
        self.run_for(2)
        self.assertIn(('g_w_shortswrd01', 4), self.bridge.worn)
        self.assertIn('Dessa took up Short Sword; nothing was in their hand.', self.remembered())

    def test_a_weapon_not_of_their_discipline_in_hand_is_changed_for_one_that_is(self):
        """Seen with Player2 answering on Haiku, 2026-11-15: a blade discipline, and a rifle in hand."""
        self.profile.set_discipline(dict(arms='blade', why='', chosen_by='player'))
        self.bridge.fight_facts = lambda: KINDS
        self.bridge.gear_now = test_build.gear(bag=[dict(SWORD, description='')], on={4: dict(RIFLE, description='')})
        self.bridge.gear_tick = (1, 1)
        self.run_for(2)
        self.assertIn(('g_w_shortswrd01', 4), self.bridge.worn)
        self.assertIn('Dessa took up Short Sword in place of Blaster Rifle, which is not how they fight.', self.remembered())

    def test_when_the_player_chooses_what_they_wear_it_is_left_as_the_player_set_it(self):
        self.profile.configure({'equipment': 'player'})
        self.profile.set_discipline(dict(arms='blade', why='', chosen_by='player'))
        self.bridge.fight_facts = lambda: KINDS
        self.bridge.gear_now = test_build.gear(bag=[dict(SWORD, description='')], on={4: dict(RIFLE, description='')})
        self.bridge.gear_tick = (1, 1)
        self.run_for(2)
        self.assertEqual(self.bridge.worn, [])

    def test_on_the_light_side_the_dark_sides_powers_are_held_back_and_it_follows_them(self):
        self.run_for(3)
        self.assertTrue(self.bridge.held[-1] & discipline.HOLD_DARK)
        self.bridge.alignment = 10
        self.controller.alignment_seen = None
        self.controller.fight_set = None
        self.run_for(2)
        self.assertTrue(self.bridge.held[-1] & discipline.HOLD_LIGHT)
        self.assertFalse(self.bridge.held[-1] & discipline.HOLD_DARK)


if __name__ == '__main__':
    unittest.main()
