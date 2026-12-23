"""What they fight with, and whether a thing they might learn or hold fits it (arms.py)."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_build  # noqa: E402

from kotor_player2 import arms  # noqa: E402
from kotor_player2.build import gear_request, legal_level_choice, level_request  # noqa: E402

# The game's tables, as coopfightfacts prints them (cut down to what these tests need).
FACTS = dict(
    feats=[dict(id=11, name='Flurry', use='melee'), dict(id=91, name='Improved Flurry', use='melee', after=[11]),
           dict(id=30, name='Rapid Shot', use='ranged'), dict(id=92, name='Improved Rapid Shot', use='ranged', after=[30]),
           dict(id=32, name='Weapon Focus: Blaster Pistol'), dict(id=33, name='Weapon Focus: Blaster Rifle'),
           dict(id=35, name='Weapon Focus: Melee Weapons'), dict(id=84, name='Toughness'), dict(id=41, name='Weapon Proficiency: Heavy Weapons')],
    kinds=[dict(base=12, label='Blaster_Pistol', weapon=True, ranged=True, focus=32, needs=[39]),
           dict(base=14, label='Blaster_Rifle', weapon=True, ranged=True, focus=33, needs=[40]),
           dict(base=1, label='Short_Sword', weapon=True, ranged=False, focus=35, needs=[44]),
           dict(base=20, label='Heavy_Repeater', weapon=True, ranged=True, needs=[41]),
           dict(base=40, label='Armor_Class_8', weapon=False, ranged=False, needs=[7])])
PISTOL = dict(tpl='g_w_blstrpstl001', name='Blaster Pistol', baseItem=12, slots=[4, 5])
SWORD = dict(tpl='g_w_shortswrd01', name='Short Sword', baseItem=1, slots=[4, 5])
OWN = dict(feats=[dict(id=11, name='Flurry'), dict(id=30, name='Rapid Shot'), dict(id=39, name='Weapon Proficiency: Blaster Pistol')])


def holding(*held, bag=()):
    return test_build.gear(bag=[dict(i) for i in bag], on={1: dict(tpl='g_a_clothes01', name='Clothing', description=''),
                                                           **{slot: dict(item) for slot, item in zip((4, 5), held)}})


def offered(*ids):
    names = {f['id']: f['name'] for f in FACTS['feats']}
    options = test_build.options()
    options['feats'] = dict(choices=1, candidates=[dict(id=i, name=names[i], description='') for i in ids])
    options['recommended'] = options['recommended'].rsplit('|f', 1)[0] + f'|f{ids[0]}|p'
    return options


class WhatAFeatIsFor(unittest.TestCase):
    """The owner, 2026-11-15: no "speccing into swords and guns and using neither"."""
    def test_a_weapon_feat_is_marked_with_whether_they_hold_that_weapon(self):
        notes, wasted = arms.feat_notes(offered(32, 33, 35, 84), FACTS, OWN, holding(PISTOL, bag=[SWORD]))
        self.assertEqual(notes[32], 'for the Blaster Pistol in your hand')
        self.assertEqual(notes[33], 'for a kind of weapon you do not have')
        self.assertEqual(notes[35], 'for the Short Sword you carry but do not hold')
        self.assertNotIn(84, notes)
        self.assertEqual(wasted, {33, 35})          # neither a rifle they do not have, nor a blade kept in the pack

    def test_an_attack_is_marked_with_whether_it_goes_with_what_they_hold(self):
        notes, wasted = arms.feat_notes(offered(91, 92), FACTS, OWN, holding(PISTOL))
        self.assertEqual(notes[92], 'the next step of Rapid Shot, which you have; a way of shooting, which suits what is in your hand')
        self.assertEqual(notes[91], 'the next step of Flurry, which you have; a way of striking in close; you have no weapon it works with')
        self.assertEqual(wasted, {91})
        notes, wasted = arms.feat_notes(offered(91, 92), FACTS, OWN, holding(PISTOL, bag=[SWORD]))
        self.assertIn('you carry a weapon for it but do not hold it', notes[91])
        self.assertEqual(wasted, {91})              # a blade in the pack and a pistol in the hand: not until they hold the blade
        self.assertEqual(arms.feat_notes(offered(91, 92), FACTS, OWN, holding(SWORD, bag=[PISTOL]))[1], {92})   # and the other way about

    def test_a_later_step_of_an_attack_is_what_the_first_step_is(self):
        facts = dict(FACTS, feats=[dict(f) for f in FACTS['feats']])
        for feat in facts['feats']:
            if feat['id'] in (91, 92):
                del feat['use']                       # as the game has it: only the first step is marked
        notes, wasted = arms.feat_notes(offered(91, 92), facts, OWN, holding(PISTOL))
        self.assertEqual(notes[92], 'the next step of Rapid Shot, which you have; a way of shooting, which suits what is in your hand')
        self.assertEqual(wasted, {91})

    def test_a_second_line_of_attack_beside_the_one_they_have_is_called_that(self):
        """Seen with Player2 answering, 2026-11-15: Power Blast taken at level 17, with Rapid Shot, the attack they
        use, still at its first step."""
        facts = dict(FACTS, feats=FACTS['feats'] + [dict(id=29, name='Power Blast', use='ranged')])
        options = offered(92, 84)
        options['feats']['candidates'].append(dict(id=29, name='Power Blast', description=''))
        notes, wasted = arms.feat_notes(options, facts, OWN, holding(PISTOL))
        self.assertEqual(notes[29], 'a way of shooting, which suits what is in your hand; it is another way beside Rapid Shot, which you '
                                    'have: only one is used at a time, and taking the one you have further makes it stronger')
        self.assertNotIn('another way', notes[92])
        self.assertEqual(wasted, {29})              # not while a further step of the one they have is on offer
        del options['feats']['candidates'][0]       # Rapid Shot taken as far as it goes: now a second line may be learned
        self.assertEqual(arms.feat_notes(options, facts, OWN, holding(PISTOL))[1], set())

    def test_a_place_they_cannot_fill_as_asked_goes_to_what_they_fight_with(self):
        options = offered(91, 84, 32, 92)           # the game recommends Improved Flurry
        notes, wasted = arms.feat_notes(options, FACTS, OWN, holding(PISTOL))
        options.update(notes=notes, wasted=sorted(wasted), prefer=arms.preferred(options, FACTS, OWN, holding(PISTOL)))
        self.assertEqual(options['prefer'], [92, 32])
        _, summary = legal_level_choice(options, dict(feats=[91]))
        self.assertEqual(summary['feats'], ['Improved Rapid Shot'])                 # not the first thing on the list
        _, summary = legal_level_choice(options, dict(feats=[84]))
        self.assertEqual(summary['feats'], ['Toughness'])                           # what they may take is still theirs to take

    def test_fighting_with_two_weapons_or_with_one_is_for_those_who_hold_them_so(self):
        """Seen with Player2 answering on the free model, 2026-11-15: Two-Weapon Fighting taken twice by one holding
        a single pistol."""
        facts = dict(FACTS, twoWeaponFeat=3, duelFeat=113, doubleWield=3, bothHandsWield=[5, 6],
                     feats=FACTS['feats'] + [dict(id=3, name='Two-Weapon Fighting'), dict(id=9, name='Improved Two-Weapon Fighting', after=[3]),
                                             dict(id=113, name='Dueling'), dict(id=114, name='Improved Dueling', after=[113])],
                     kinds=[dict(k, wield={12: 4, 14: 5, 1: 2}.get(k['base'], 0)) for k in FACTS['kinds']])
        options = offered(84)
        options['feats']['candidates'] += [dict(id=i, name=n, description='') for i, n in ((3, 'Two-Weapon Fighting'), (9, 'Improved Two-Weapon Fighting'),
                                                                                             (113, 'Dueling'), (114, 'Improved Dueling'))]
        notes, wasted = arms.feat_notes(options, facts, OWN, holding(PISTOL))
        self.assertEqual(notes[3], 'for fighting with a weapon in each hand; that is not how you hold your weapons')
        self.assertEqual(notes[113], 'for fighting with a single weapon and the other hand empty, which is how you fight')
        self.assertEqual(wasted, {3, 9})
        self.assertEqual(arms.feat_notes(options, facts, OWN, holding(PISTOL, PISTOL))[1], {113, 114})     # a pistol in each hand
        rifle = dict(tpl='g_w_blstrrfl001', name='Blaster Rifle', baseItem=14, slots=[4])
        self.assertEqual(arms.feat_notes(options, facts, OWN, holding(rifle))[1], {3, 9, 113, 114})        # both hands on one weapon
        self.assertEqual(arms.feat_notes(options, facts, OWN, holding())[1], set())                         # nothing held: nothing kept out

    def test_fighting_with_one_weapon_counts_as_put_into_how_they_fight(self):
        """Seen with Player2 answering on Haiku, 2026-11-15: two duelling feats counted for nothing, and Master
        Dueling was refused as not being for fighting."""
        facts = dict(FACTS, twoWeaponFeat=3, duelFeat=113, doubleWield=3, bothHandsWield=[5, 6],
                     feats=FACTS['feats'] + [dict(id=113, name='Dueling'), dict(id=114, name='Improved Dueling', after=[113]),
                                             dict(id=115, name='Master Dueling', after=[114])],
                     kinds=[dict(k, wield={12: 4, 14: 5, 1: 2}.get(k['base'], 0)) for k in FACTS['kinds']])
        own = dict(feats=OWN['feats'] + [dict(id=113, name='Dueling'), dict(id=114, name='Improved Dueling')])
        options = offered(84, 92)
        options['feats']['candidates'].append(dict(id=115, name='Master Dueling', description=''))
        gear = holding(PISTOL)
        self.assertFalse(arms.behind(dict(options, level=11), facts, own, gear))          # two for how they fight by level eleven
        self.assertEqual(arms.preferred(options, facts, own, gear), [92, 115])
        self.assertTrue(arms.behind(dict(options, level=18), facts, own, gear))           # and by eighteen a third is due
        self.assertIn(115, arms.preferred(options, facts, own, gear))                     # which Master Dueling would be

    def test_training_to_wear_what_they_do_not_have_is_kept_out(self):
        facts = dict(FACTS, feats=FACTS['feats'] + [dict(id=7, name='Armor Proficiency: Heavy')])
        options = offered(84)
        options['feats']['candidates'].append(dict(id=7, name='Armor Proficiency: Heavy', description=''))
        notes, wasted = arms.feat_notes(options, facts, OWN, holding(PISTOL))
        self.assertEqual((notes[7], wasted), ('lets you wear a kind of thing you do not have', {7}))
        armour = dict(tpl='g_a_class8001', name='Battle Armor', baseItem=40, slots=[], cannot='needs training this character does not have')
        notes, wasted = arms.feat_notes(options, facts, OWN, holding(PISTOL, bag=[armour]))
        self.assertEqual((notes[7], wasted), ('lets you wear the Battle Armor you have', set()))

    def test_one_who_has_put_nothing_into_how_they_fight_is_behind(self):
        """Seen with Player2 answering on the free model, 2026-11-15: twenty levels, a pistol in their hand, and not
        one further step of the attack they use."""
        options = offered(84, 92, 32)
        gear = holding(PISTOL)
        self.assertFalse(arms.behind(dict(options, level=5), FACTS, OWN, gear))             # early days
        self.assertTrue(arms.behind(dict(options, level=6), FACTS, OWN, gear))
        trained = dict(feats=OWN['feats'] + [dict(id=32, name='Weapon Focus: Blaster Pistol')])
        self.assertFalse(arms.behind(dict(options, level=6), FACTS, trained, gear))         # one for their hand by level six
        self.assertTrue(arms.behind(dict(options, level=12), FACTS, trained, gear))
        self.assertFalse(arms.behind(dict(offered(84), level=12), FACTS, OWN, gear))        # nothing for it on offer: not held against them
        self.assertFalse(arms.behind(dict(options, level=12), FACTS, OWN, holding()))       # nothing in their hands: nothing to keep up
        self.assertIn('This time the feat is for that', arms.fight_now(FACTS, OWN, gear, due=True))

    def test_strength_is_not_for_one_who_fights_by_shooting(self):
        """Seen with Player2 answering on the free model, 2026-11-15: a point put into strength by one who fights
        with a pistol."""
        said, closed = arms.ability_notes(FACTS, holding(PISTOL))
        self.assertEqual((closed, 'does nothing for how you fight' in said[0]), ({0}, True))
        blade, shut = arms.ability_notes(FACTS, holding(SWORD))
        self.assertEqual((shut, 'aim and the harm' in blade[0], 'adds nothing to your aim' in blade[1]), (set(), True, True))
        self.assertEqual(arms.ability_notes(FACTS, holding(SWORD, PISTOL)), ({}, set()))
        self.assertEqual(arms.ability_notes(FACTS, holding()), ({}, set()))
        options = test_build.options(level=4, ability_due=True)
        options.update(ability_notes=said, ability_barred=sorted(closed))
        self.assertIn('[CANNOT BE TAKEN NOW]', [line for line in level_request(options).splitlines() if 'id 0 strength' in line][0])
        _, summary = legal_level_choice(options, dict(ability=0))
        self.assertNotEqual(summary['ability'], 'Strength')
        _, summary = legal_level_choice(options, dict(ability=1))
        self.assertEqual(summary['ability'], 'Dexterity')

    def test_training_for_a_weapon_they_carry_and_cannot_yet_hold_is_not_kept_out(self):
        repeater = dict(tpl='g_w_hvrptbltr01', name='Heavy Repeater', baseItem=20, slots=[])
        notes, wasted = arms.feat_notes(offered(41), FACTS, OWN, holding(PISTOL, bag=[repeater]))
        self.assertEqual((notes[41], wasted), ('for the Heavy Repeater you carry but do not hold', set()))
        self.assertEqual(arms.feat_notes(offered(41), FACTS, OWN, holding(PISTOL))[1], {41})

    def test_with_no_weapon_at_all_nothing_is_kept_out(self):
        notes, wasted = arms.feat_notes(offered(32, 91, 92), FACTS, OWN, holding())
        self.assertEqual(wasted, set())
        self.assertIn('which suits bare hands', notes[91])

    def test_without_the_games_tables_nothing_is_said_or_kept_out(self):
        self.assertEqual(arms.feat_notes(offered(32, 33), None, OWN, holding(PISTOL)), ({}, set()))
        self.assertEqual(arms.fight_now(None, OWN, holding(PISTOL)), '')


class NeverEmptyHanded(unittest.TestCase):
    """Seen with Player2 answering on the free model, 2026-11-15: handed a short sword and a stun baton, they kept
    both in the pack and fought with bare hands."""
    BATON = dict(tpl='g_w_stunbaton01', name='Stun Baton', baseItem=1, slots=[4, 5])

    def test_a_weapon_they_can_use_is_taken_up_when_the_hand_is_empty(self):
        self.assertEqual(arms.to_hand(FACTS, OWN, holding(bag=[SWORD, self.BATON])), ('g_w_shortswrd01', 'Short Sword'))

    def test_the_one_their_training_goes_with_comes_first(self):
        trained = dict(feats=OWN['feats'] + [dict(id=32, name='Weapon Focus: Blaster Pistol')])
        self.assertEqual(arms.to_hand(FACTS, trained, holding(bag=[SWORD, PISTOL]))[0], 'g_w_blstrpstl001')

    def test_nothing_is_changed_when_something_is_in_hand_or_nothing_fits(self):
        self.assertIsNone(arms.to_hand(FACTS, OWN, holding(PISTOL, bag=[SWORD])))
        self.assertIsNone(arms.to_hand(FACTS, OWN, holding(bag=[dict(SWORD, cannot='needs training', slots=[])])))
        self.assertIsNone(arms.to_hand(FACTS, OWN, holding()))


class AtALevel(unittest.TestCase):
    def options(self):
        options = offered(33, 32, 84)
        notes, wasted = arms.feat_notes(options, FACTS, OWN, holding(PISTOL))
        return dict(options, notes=notes, wasted=sorted(wasted), fight_now=arms.fight_now(FACTS, OWN, holding(PISTOL), ['In that fight Dessa used Rapid Shot.']))

    def test_they_are_shown_how_they_fight_and_what_each_feat_is_for(self):
        text = level_request(self.options())
        self.assertIn('id 32 Weapon Focus: Blaster Pistol:  [for the Blaster Pistol in your hand]', text)
        self.assertIn('id 33 Weapon Focus: Blaster Rifle:  [for a kind of weapon you do not have] [CANNOT BE TAKEN NOW]', text)
        self.assertIn('In your hands: Blaster Pistol (shoots)', text)
        self.assertIn('Rapid Shot (shooting; goes with what you hold)', text)
        self.assertIn('Flurry (in close; does not go with what you hold)', text)
        self.assertIn('In that fight Dessa used Rapid Shot.', text)

    def test_a_feat_for_a_weapon_they_do_not_have_is_not_taken_even_when_asked_for(self):
        _, summary = legal_level_choice(self.options(), dict(feats=[33]))
        self.assertEqual(summary['feats'], ['Weapon Focus: Blaster Pistol'])      # the next that is not wasted, here the game's own
        self.assertTrue(summary['trimmed'])
        _, summary = legal_level_choice(self.options(), dict(feats=[84]))
        self.assertEqual((summary['feats'], summary['trimmed']), (['Toughness'], False))

    def test_the_games_own_pick_is_passed_over_too_when_it_is_for_a_weapon_they_do_not_have(self):
        options = self.options()                    # the game recommends id 33, the rifle feat
        _, summary = legal_level_choice(options, None)
        self.assertNotIn('Weapon Focus: Blaster Rifle', summary['feats'])

    def test_when_everything_offered_is_for_weapons_they_lack_the_level_is_still_taken(self):
        options = offered(33)
        options.update(wasted=[33])
        _, summary = legal_level_choice(options, dict(feats=[33]))
        self.assertEqual(summary['feats'], ['Weapon Focus: Blaster Rifle'])


class WhatTheyHold(unittest.TestCase):
    def test_a_weapon_is_shown_with_their_training_for_it(self):
        own = dict(feats=OWN['feats'] + [dict(id=32, name='Weapon Focus: Blaster Pistol')])
        gear = holding(SWORD, bag=[PISTOL])
        notes = arms.gear_notes(FACTS, own, gear)
        self.assertEqual(notes['g_w_blstrpstl001'], 'shoots; you have Weapon Focus: Blaster Pistol; your trained attacks that go with it: Rapid Shot')
        self.assertEqual(notes['g_w_shortswrd01'], 'for striking in close; your trained attacks that go with it: Flurry')
        text = gear_request(dict(gear, notes=notes))
        self.assertIn('[shoots; you have Weapon Focus: Blaster Pistol; your trained attacks that go with it: Rapid Shot]', text)
        self.assertIn('WHAT IS IN YOUR HANDS, AND YOUR TRAINING FOR IT\n  Short Sword: for striking in close; your trained attacks that go with it: Flurry', text)


class FightingStylesAndMasteries(unittest.TestCase):
    """COMBAT-4: Styles and Masteries filter by discipline, hands, armor, and one-style limit."""
    @staticmethod
    def combat4_facts():
        return dict(
            FACTS,
            twoWeaponFeat=3, duelFeat=113, doubleWield=3, bothHandsWield=[5, 6],
            feats=FACTS['feats'] + [
                dict(id=316, name='Great Weapon Style'),
                dict(id=317, name='Dual Wield Style'),
                dict(id=318, name='Duelist Style'),
                dict(id=319, name='Snapshot Style'),
                dict(id=320, name='Defense Style'),
                dict(id=321, name='Equilibrium Style'),
                dict(id=322, name='Great Weapon Mastery', after=[316]),
                dict(id=323, name='Dual Wield Mastery', after=[317]),
                dict(id=324, name='Defense Mastery', after=[320]),
                dict(id=325, name='Equilibrium Mastery', after=[321]),
            ],
            kinds=[
                dict(base=12, label='Blaster_Pistol', weapon=True, ranged=True, wield=4, focus=32, needs=[39]),
                dict(base=14, label='Blaster_Rifle', weapon=True, ranged=True, wield=5, focus=33, needs=[40]),
                dict(base=1, label='Short_Sword', weapon=True, ranged=False, wield=2, focus=35, needs=[44]),
                dict(base=2, label='Double_Sword', weapon=True, ranged=False, wield=3, focus=35, needs=[44]),
                dict(base=3, label='Lightsaber', weapon=True, ranged=False, wield=2, focus=35, needs=[]),
                dict(base=4, label='Double_Saber', weapon=True, ranged=False, wield=3, focus=35, needs=[]),
                dict(base=40, label='Armor_Class_8', weapon=False, ranged=False, needs=[4]),
                dict(base=41, label='Armor_Class_5', weapon=False, ranged=False, needs=[5]),
                dict(base=42, label='Armor_Class_7', weapon=False, ranged=False, needs=[6]),
            ])

    @staticmethod
    def combat4_options(*ids, choices=1):
        names = {f['id']: f['name'] for f in FightingStylesAndMasteries.combat4_facts()['feats']}
        options = test_build.options(feat_choices=choices)
        options['feats'] = dict(choices=choices, candidates=[dict(id=i, name=names[i], description='') for i in ids])
        options['recommended'] = options['recommended'].rsplit('|f', 1)[0] + f'|f{ids[0]}|p'
        return options

    def test_styles_match_discipline_and_armor_weights(self):
        facts = self.combat4_facts()
        dbl = dict(tpl='g_w_dblswrd001', name='Double Sword', baseItem=2, slots=[4])
        heavy_armor = dict(tpl='g_a_class8001', name='Heavy Battle Armor', baseItem=40, slots=[1])
        light_armor = dict(tpl='g_a_class5001', name='Light Armor', baseItem=41, slots=[1])

        opts = self.combat4_options(316, 317, 318, 319, 320, 321, 84)
        # Double blade discipline + heavy armor -> Great Weapon, Dual Wield, Defense fit; Duelist, Snapshot, Equilibrium wasted
        gear_heavy = test_build.gear(bag=[], on={1: heavy_armor, 4: dbl})
        notes, wasted = arms.feat_notes(opts, facts, OWN, gear_heavy, way='double_blade')
        self.assertEqual(wasted, {318, 319, 321})
        self.assertIn('two-handed', notes[316])

        # Single blade discipline + light armor -> Duelist, Equilibrium fit; Great Weapon, Dual Wield, Snapshot, Defense wasted
        gear_light = test_build.gear(bag=[], on={1: light_armor, 4: SWORD})
        _, wasted_blade = arms.feat_notes(opts, facts, OWN, gear_light, way='blade')
        self.assertEqual(wasted_blade, {316, 317, 319, 320})

        # Pistol discipline + no armor -> Duelist, Snapshot, Equilibrium fit
        _, wasted_pistol = arms.feat_notes(opts, facts, OWN, holding(PISTOL), way='pistol')
        self.assertEqual(wasted_pistol, {316, 317, 320})

        # Lightsaber discipline defaults to single-blade until holding/carrying a double saber
        saber = dict(tpl='g_w_lghtsbr01', name='Lightsaber', baseItem=3, slots=[4, 5])
        dsaber = dict(tpl='g_w_dblsbr01', name='Double Saber', baseItem=4, slots=[4])
        _, wasted_saber = arms.feat_notes(opts, facts, OWN, holding(saber), way='lightsaber')
        self.assertEqual(wasted_saber, {316, 317, 319, 320})
        _, wasted_dsaber = arms.feat_notes(opts, facts, OWN, holding(dsaber), way='lightsaber')
        self.assertEqual(wasted_dsaber, {318, 319, 320})

    def test_masteries_and_single_style_limit_enforced_by_build(self):
        facts = self.combat4_facts()
        heavy_armor = dict(tpl='g_a_class8001', name='Heavy Battle Armor', baseItem=40, slots=[1])
        med_armor_bag = dict(tpl='g_a_class7001', name='Medium Armor', baseItem=42, slots=[1])
        own_med_prof = dict(feats=OWN['feats'] + [dict(id=6, name='Armor Proficiency: Medium')])
        m_opts = self.combat4_options(322, 323, 324, 325, 84)

        # Defense Mastery allowed when carrying usable medium armor; Equilibrium Mastery wasted in heavy armor
        _, m_wasted = arms.feat_notes(m_opts, facts, own_med_prof, test_build.gear(bag=[med_armor_bag], on={1: heavy_armor, 4: SWORD}), way='two_blades')
        self.assertEqual(m_wasted, {322, 325})

        # Owning one style wastes every other style
        own_with_style = dict(feats=OWN['feats'] + [dict(id=318, name='Duelist Style')])
        opts = self.combat4_options(316, 319, 321, 84)
        notes, wasted = arms.feat_notes(opts, facts, own_with_style, holding(PISTOL), way='pistol')
        self.assertEqual(wasted, {316, 319, 321})
        self.assertIn('only one style is allowed', notes[319])
        opts.update(notes=notes, wasted=sorted(wasted), prefer=arms.preferred(opts, facts, own_with_style, holding(PISTOL), way='pistol'))
        _, summary = legal_level_choice(opts, dict(feats=[319]))
        self.assertEqual(summary['feats'], ['Toughness'])

        # legal_level_choice picks fitting style and refuses taking two fighting styles in a 2-choice level-up
        two_opts = self.combat4_options(318, 319, 84, choices=2)
        notes2, wasted2 = arms.feat_notes(two_opts, facts, OWN, holding(PISTOL), way='pistol')
        two_opts.update(notes=notes2, wasted=sorted(wasted2), prefer=arms.preferred(two_opts, facts, OWN, holding(PISTOL), way='pistol'))
        _, summary2 = legal_level_choice(two_opts, dict(feats=[318, 319]))
        self.assertEqual(summary2['feats'], ['Duelist Style', 'Toughness'])


if __name__ == '__main__':
    unittest.main()
