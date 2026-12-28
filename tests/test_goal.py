"""What they have set their heart on: wants the game can prove (the owner's rulings, 2026-11-14).

The companion is random every time, so no quest is written in advance. A want is made only of facts the game already
reports. Code chooses it and counts it; the model gives the reason once and afterwards only voices it.

The owner, of the first two kinds: vary companion goals across playthroughs So there are ten kinds; a want is born
from what happens in play and filled in from it; what was lately given is passed over; and when one is done, after a
rest, another may come."""
import json
from pathlib import Path
import random
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_any_model import Line as Wire, reply  # noqa: E402
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402
from test_life import who  # noqa: E402
from test_plan import InPlay, Planner  # noqa: E402

from kotor_player2 import goal as goals  # noqa: E402
from kotor_player2.controller import (ARRIVAL_SETTLE, GOAL_DUE_SECONDS, GOAL_OWED, GOAL_QUIET_MINUTES, GOAL_REGARD,  # noqa: E402
                                      GOAL_REST_MINUTES, GOAL_TRUST)
from kotor_player2.persona import briefing  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import GOAL_LOG_KEPT, ProfileStore, debt  # noqa: E402
from kotor_player2.record import PLANETS, Record  # noqa: E402
from kotor_player2.witness import Witness  # noqa: E402

WHY = 'My brother talked about the dunes his whole last leave. I want to see what he saw.'
REACH = dict(kind='reach', detail='Tatooine', count=1)
STAND = dict(kind='stand', detail='', count=5)
SAID = 'So this is it. He said the light was different here. He was right.'
# One of every kind, as code might fill it in.
EVERY = (REACH, dict(kind='home', detail='Manaan', count=1), dict(kind='worlds', detail='', count=3), STAND,
         dict(kind='foe', detail='Sith Soldier', count=6), dict(kind='side', detail='light', count=3),
         dict(kind='grow', detail='', count=5), dict(kind='company', detail='', count=30),
         dict(kind='crew', detail='', count=2), dict(kind='skill', detail='security', count=3),
         dict(kind='ground', detail='', count=2))
FACTS = dict(planet='Taris', been=['the Endar Spire', 'Taris'], homeworld='Manaan', others=0, level=2, stand=70,
             beaten={'Sith Soldier': 2}, skill='security', partner='Kaela', own='Dessa')


def a(chosen, **more):
    return dict(goals.first_goal(chosen, WHY), **more)


class Picks:
    """Stands in for chance: gives the prepared picks in turn, keeps what each was chosen from, and rolls what it is told to."""
    def __init__(self, *picks, roll=0.0):
        self.picks, self.offered, self.roll = list(picks), [], roll

    def random(self):
        return self.roll

    def choice(self, options):
        self.offered.append(list(options))
        pick = self.picks.pop(0)
        assert pick in options, (pick, options)
        return pick


class TheKinds(unittest.TestCase):
    def test_there_are_eleven_and_one_of_each_is_a_want(self):
        self.assertEqual(len(goals.KINDS), 11)
        self.assertEqual(tuple(chosen['kind'] for chosen in EVERY), goals.KINDS)
        for chosen in EVERY:
            self.assertIsNotNone(goals.first_goal(chosen, WHY), chosen)
        self.assertEqual(set(goals.MOVES), set(goals.KINDS))

    def test_every_place_is_one_of_the_games_own_worlds_and_none_is_where_the_story_begins_or_ends(self):
        worlds = {name for _, name in PLANETS}
        self.assertTrue(set(goals.WORLDS) <= worlds)
        for kept_back in ('the Endar Spire', 'Taris', 'the Ebon Hawk', 'the Star Forge', 'the Unknown World', 'the Leviathan'):
            self.assertNotIn(kept_back, goals.REACH_PLACES)

    def test_each_is_filled_in_only_from_what_the_game_shows(self):
        can = goals.possible
        self.assertEqual(can('reach', dict(planet='Dantooine', been=['Taris', 'tatooine'], homeworld='Manaan'))['details'],
                         ['Kashyyyk', 'Korriban'])                                   # not where they are, were, or come from
        self.assertIsNone(can('reach', dict(been=goals.REACH_PLACES)))
        self.assertEqual(can('home', dict(homeworld='Manaan'))['details'], ['Manaan'])
        for no_home in (dict(homeworld='Telos'), dict(homeworld='Manaan', planet='Manaan'), dict(homeworld='Manaan', been=['Manaan'])):
            self.assertIsNone(can('home', no_home), no_home)                         # not one of the game's worlds, or seen already
        self.assertEqual(can('worlds', dict(been=['Taris', 'Dantooine', 'Tatooine', 'Kashyyyk']))['counts'], (2,))
        self.assertIsNone(can('worlds', dict(been=list(goals.WORLDS)[:-1])))         # one left: no number of them to want
        self.assertEqual(can('foe', dict(beaten={'Sith Soldier': 2, 'Rakghoul': 0}))['details'], ['Sith Soldier'])
        self.assertIsNone(can('foe', dict(beaten={})))
        self.assertEqual((can('side', dict(stand=70))['details'], can('side', dict(stand=25))['details']), (['light'], ['dark']))
        self.assertIsNone(can('side', dict(stand=50)))                               # one who is neither has no side to hope for
        self.assertIsNone(can('side', dict()))
        self.assertEqual(can('grow', dict(level=3))['counts'], (5, 6))
        self.assertIsNone(can('grow', dict()))
        self.assertEqual((can('crew', dict(others=0))['counts'], can('crew', dict(others=1))['counts']), ((1, 2), (2,)))
        self.assertIsNone(can('crew', dict(others=2)))                               # the game lets no more travel with them
        self.assertEqual(can('skill', dict(skill='repair'))['details'], ['repair'])
        self.assertIsNone(can('skill', dict(skill='juggling')))
        self.assertEqual((can('stand', {})['counts'], can('company', {})['counts']), ((5, 8, 12), (30, 60, 90)))

    def test_what_is_not_a_want_is_not_kept_and_a_count_never_runs_past_its_end(self):
        for junk in (None, 'reach', {}, dict(kind='marry'), dict(kind='reach', detail='Alderaan'), dict(kind='stand', count=0),
                     dict(kind='stand', count='five'), dict(kind='stand', count=True), dict(kind='foe', detail='', count=6),
                     dict(kind='side', detail='grey', count=3), dict(kind='skill', detail='juggling', count=3)):
            self.assertIsNone(goals.clean_goal(junk), junk)
        self.assertEqual(goals.clean_goal(dict(STAND, progress=9))['progress'], 5)
        self.assertEqual(goals.clean_goal(dict(STAND, progress=2, done=True))['progress'], 5)
        self.assertEqual(goals.clean_goal(dict(kind='reach', place='Tatooine', count=None))['detail'], 'Tatooine')   # as first saved

    def test_some_begin_from_where_things_stood(self):
        self.assertEqual(goals.first_goal(EVERY[2], WHY, facts=dict(planet='Taris', been=['the Endar Spire', 'Taris']))['seen'], ['Taris'])
        self.assertEqual(goals.first_goal(EVERY[6], WHY, facts=dict(level=3))['progress'], 3)
        self.assertEqual(goals.first_goal(EVERY[8], WHY, facts=dict(others=1))['progress'], 1)
        got = goals.first_goal(REACH, '  It   matters. ', played=61.4, born='You have just arrived.')
        self.assertEqual((got['why'], got['played'], got['since'], got['born'], got['done']), ('It matters.', 61, 61, 'You have just arrived.', False))


class BornFromWhatHappens(unittest.TestCase):
    def test_whether_anything_arises_is_a_roll_and_a_long_quiet_always_gives_one(self):
        self.assertIsNone(goals.arise(Picks(roll=0.99), 'fight', FACTS))
        self.assertIsNone(goals.arise(Picks(), 'a sneeze', FACTS))
        self.assertEqual(goals.arise(Picks('company', '', 60, roll=0.99), 'time', FACTS), dict(kind='company', detail='', count=60))

    def test_what_happened_decides_which_kinds_and_some_are_likelier(self):
        rng = Picks('foe', 'Sith Soldier', 10)
        self.assertEqual(goals.arise(rng, 'fight', FACTS), dict(kind='foe', detail='Sith Soldier', count=10))
        self.assertEqual(rng.offered, [['foe', 'foe', 'foe', 'stand', 'stand'], ['Sith Soldier'], [6, 10, 15]])
        self.assertEqual(goals.arise(Picks('stand', '', 5), 'fell', FACTS)['kind'], 'stand')
        self.assertEqual(goals.arise(Picks('side', 'light', 3), 'deed', FACTS), dict(kind='side', detail='light', count=3))
        self.assertEqual(goals.arise(Picks('grow', '', 4), 'level', FACTS), dict(kind='grow', detail='', count=4))
        self.assertEqual(goals.arise(Picks('crew', '', 1), 'joined', FACTS), dict(kind='crew', detail='', count=1))
        self.assertEqual(goals.arise(Picks('skill', 'security', 5), 'skill', FACTS), dict(kind='skill', detail='security', count=5))
        self.assertEqual(goals.arise(Picks('worlds', '', 3), 'arrival', FACTS)['kind'], 'worlds')
        # Not every want is one their partner helps with: made to do something, or run off their feet with errands,
        # they may set their heart on saying no.
        self.assertEqual(goals.arise(Picks('ground', '', 2), 'made', FACTS), dict(kind='ground', detail='', count=2))
        self.assertEqual(goals.arise(Picks('ground', '', 3), 'errands', FACTS), dict(kind='ground', detail='', count=3))
        self.assertEqual(goals.born_words('made', FACTS), 'You have just been made to do something by Kaela, under threat.')

    def test_what_the_game_cannot_offer_is_not_among_them(self):
        rng = Picks('stand', '', 5)
        goals.arise(rng, 'fight', dict(FACTS, beaten={}))                 # nobody went down: no enemy to want more of
        self.assertEqual(rng.offered[0], ['stand', 'stand'])
        self.assertIsNone(goals.arise(Picks(), 'deed', dict(FACTS, stand=50)))
        self.assertIsNone(goals.arise(Picks(), 'joined', dict(FACTS, others=2)))

    def test_the_kinds_lately_given_and_the_ones_they_have_had_are_passed_over_while_another_can_be_given(self):
        lately = [dict(kind='foe', detail='Rakghoul')]
        rng = Picks('stand', '', 8)
        goals.arise(rng, 'fight', FACTS, recent=lately)
        self.assertEqual(rng.offered[0], ['stand', 'stand'])
        rng = Picks('foe', 'Sith Soldier', 6)
        goals.arise(rng, 'fight', FACTS, had=['stand'])
        self.assertEqual(rng.offered[0], ['foe', 'foe', 'foe'])
        rng = Picks('side', 'light', 3)                                   # the only kind a deed gives: given again
        self.assertEqual(goals.arise(rng, 'deed', FACTS, recent=[dict(kind='side', detail='light')], had=['side'])['kind'], 'side')
        old = [dict(kind='crew', detail='')] * 4 + [dict(kind='home', detail='Manaan')] * 3
        rng = Picks('crew', '', 1)
        goals.arise(rng, 'joined', FACTS, recent=old)                     # only the last few are passed over
        self.assertEqual(rng.offered[0], ['crew'])

    def test_another_of_the_horizon_they_have_open_is_not_given(self):
        rng = Picks('stand', '', 5)
        goals.arise(rng, 'fell', FACTS, open_now=['long'])
        self.assertEqual(rng.offered[0], ['stand'] * 4 + ['foe'])           # both short: a long one open does not stand in their way
        self.assertIsNone(goals.arise(Picks(), 'fight', FACTS, open_now=['short']))
        rng = Picks('company', '', 30)
        goals.arise(rng, 'time', FACTS, open_now=['short'])
        self.assertNotIn('stand', rng.offered[0])
        self.assertIsNone(goals.arise(Picks(), 'time', FACTS, open_now=['short', 'long']))

    def test_a_place_lately_set_out_for_is_not_the_next_ones_place(self):
        rng = Picks('reach', 'Kashyyyk', 1)
        goals.arise(rng, 'time', dict(FACTS, homeworld='Telos'), recent=[dict(kind='reach', detail='Tatooine'), dict(kind='stand', detail=''),
                                                                         dict(kind='foe', detail='x'), dict(kind='side', detail='light')])
        self.assertNotIn('Tatooine', rng.offered[1])

    def test_left_to_chance_every_kind_comes_up_and_no_one_kind_is_most_of_them(self):
        rng, given, log = random.Random(7), [], []
        for turn in range(600):
            event = list(goals.ARISES)[turn % len(goals.ARISES)]
            chosen = goals.arise(rng, event, dict(FACTS, been=[], planet='the Endar Spire'), recent=log)
            if chosen:
                given.append(chosen['kind'])
                log = (log + [chosen])[-GOAL_LOG_KEPT:]
                self.assertIsNotNone(goals.first_goal(chosen, WHY), chosen)
        self.assertEqual(set(given), set(goals.KINDS))
        for kind in goals.KINDS:
            self.assertLess(given.count(kind) / len(given), 0.25, kind)
        self.assertLess(given.count('reach') / len(given), 0.12)          # "I don't exactly want every NPC to want to visit a planet"


class WhatCounts(unittest.TestCase):
    def fight(self, **facts):
        return dict(dict(enemies=2, defeated=2, fell=[], leader='Kaela', beaten={'Sith Soldier': 2}), **facts)

    def after(self, goal, event, **facts):
        return goals.advance(goal, event, facts)

    def test_a_place_by_the_world_the_game_reports_them_on(self):
        self.assertEqual(self.after(a(REACH), 'look', planet='Tatooine'), dict(progress=1))
        self.assertIsNone(self.after(a(REACH), 'look', planet='Taris'))
        self.assertEqual(self.after(a(EVERY[1]), 'look', planet='Manaan'), dict(progress=1))
        self.assertTrue(goals.arrived(a(REACH), 'Tatooine'))
        self.assertFalse(goals.arrived(a(STAND), 'Tatooine'))

    def test_new_worlds_one_each_and_a_ship_is_no_world(self):
        goal = a(EVERY[2], seen=['Taris'])
        self.assertEqual(self.after(goal, 'look', planet='Dantooine'), dict(progress=1, seen=['Taris', 'Dantooine']))
        for nothing_new in ('Taris', 'the Ebon Hawk', '', None):
            self.assertIsNone(self.after(goal, 'look', planet=nothing_new), nothing_new)

    def test_a_fight_when_the_other_side_lost_someone_and_neither_of_the_two_went_down(self):
        goal = a(STAND)
        self.assertEqual(self.after(goal, 'fight', source=self.fight(), own='Dessa', partner='Kaela'), dict(progress=1))
        self.assertTrue(goals.fight_counts(goal, self.fight(fell=['Carth']), 'Dessa', 'Kaela'))     # it is about the two of them
        for fell, defeated in ((['Dessa'], 2), (['Kaela'], 2), ([], 0)):
            self.assertFalse(goals.fight_counts(goal, self.fight(fell=fell, defeated=defeated), 'Dessa', 'Kaela'))
        self.assertFalse(goals.fight_counts(goal, dict(enemies=2, defeated=2), 'Dessa', 'Kaela'))   # written before the fallen were kept
        self.assertFalse(goals.fight_counts(goal, self.fight(), 'Dessa', ''))                       # nobody known to be beside them
        self.assertFalse(goals.fight_counts(goal, None, 'Dessa', 'Kaela'))

    def test_an_enemy_by_how_many_of_that_name_went_down(self):
        goal = a(EVERY[4], progress=3)
        self.assertEqual(self.after(goal, 'fight', source=self.fight()), dict(progress=5))
        self.assertEqual(self.after(goal, 'fight', source=self.fight(beaten={'Sith Soldier': 9})), dict(progress=6))   # never past the count
        self.assertIsNone(self.after(goal, 'fight', source=self.fight(beaten={'Rakghoul': 3})))
        self.assertIsNone(self.after(goal, 'fight', source=dict(enemies=2, defeated=2)))            # written before names were kept

    def test_a_side_by_the_deeds_the_game_counts_that_way(self):
        goal = a(EVERY[5])
        self.assertEqual(self.after(goal, 'deed', toward='light'), dict(progress=1))
        self.assertIsNone(self.after(goal, 'deed', toward='dark'))
        self.assertIsNone(self.after(goal, 'look', planet='Taris'))

    def test_their_level_and_who_travels_with_them_as_the_game_has_them(self):
        self.assertEqual(self.after(a(EVERY[6], progress=3), 'look', level=4), dict(progress=4))
        self.assertIsNone(self.after(a(EVERY[6], progress=3), 'look', level=None))
        self.assertEqual(self.after(a(EVERY[8]), 'look', others=1), dict(progress=1))
        self.assertEqual(self.after(a(EVERY[8], progress=1), 'look', others=0), dict(progress=0))   # someone left again

    def test_a_stretch_of_the_journey_by_time_in_play_begun_again_when_trust_falls(self):
        goal = a(EVERY[7], since=600)
        self.assertEqual(self.after(goal, 'look', played=600 + 12 * 60 + 30), dict(progress=12))
        self.assertEqual(self.after(a(EVERY[7], since=600, progress=12), 'look', played=1500, trust_fell=True), dict(progress=0, since=1500))
        self.assertEqual(self.after(goal, 'look', played=600 + 99 * 60), dict(progress=30))
        self.assertTrue(goals.worth_telling(a(EVERY[7], progress=14), a(EVERY[7], progress=15)))    # half of it behind them
        self.assertFalse(goals.worth_telling(a(EVERY[7], progress=15), a(EVERY[7], progress=16)))   # not every minute
        self.assertTrue(goals.worth_telling(a(EVERY[7], progress=12), a(EVERY[7], progress=0)))     # begun again

    def test_a_skill_by_each_use_of_it_that_worked(self):
        self.assertEqual(self.after(a(EVERY[9]), 'skill', skill='security'), dict(progress=1))
        self.assertIsNone(self.after(a(EVERY[9]), 'skill', skill='repair'))

    def test_their_ground_by_each_time_they_did_not_give_way(self):
        self.assertEqual(self.after(a(EVERY[10]), 'refused'), dict(progress=1))
        self.assertIsNone(self.after(a(EVERY[10]), 'skill', skill='security'))
        self.assertIsNone(self.after(a(STAND), 'refused'))

    def test_nothing_is_counted_toward_what_is_done_or_is_no_want(self):
        for chosen in EVERY:
            done = a(chosen, done=True)
            for event, facts in (('look', dict(planet='Tatooine', level=9, others=2, played=99999)),
                                 ('fight', dict(source=self.fight(), own='Dessa', partner='Kaela')),
                                 ('deed', dict(toward='light')), ('skill', dict(skill='security'))):
                self.assertIsNone(goals.advance(done, event, facts), (chosen, event))
        self.assertIsNone(goals.advance(None, 'look', {}))
        self.assertTrue(goals.met(a(STAND, progress=5)) and not goals.met(a(STAND, progress=4)) and not goals.met(None))


class TheWords(unittest.TestCase):
    def test_each_kind_is_put_to_them_in_its_own_words(self):
        self.assertEqual([goals.aim(a(chosen)) for chosen in EVERY], [
            'to reach Tatooine with your partner',
            'to stand on Manaan again, where you come from, with your partner beside you',
            'to set foot on three worlds you have never seen, beside your partner',
            'to come through five fights beside your partner with neither of you going down',
            'to see six more Sith Soldiers go down in fights you and your partner are in',
            'to see your partner choose the light three times, by deeds and not by words',
            'to reach level 5 of your own skill',
            'to get through 30 minutes of the journey with no cause to doubt your partner',
            'to have two others travelling with you and your partner',
            'to put your lock-picking to use three more times and have it work',
            'to hold your own with your partner: to say no to them two times when they ask something that would cost you, or threaten you'])

    def test_the_player_is_told_in_a_line_that_fits_the_games_notice_bar(self):
        self.assertEqual([goals.given_notice('Dessa', a(chosen)) for chosen in EVERY], [
            'Dessa has set their heart on reaching Tatooine.',
            'Dessa wants to stand on Manaan again: it is home.',
            'Dessa wants to set foot on three worlds they have never seen.',
            'Dessa means to come through five fights beside you, neither of you falling.',
            'Dessa wants to see six more Sith Soldiers go down.',
            'Dessa wants to see you choose the light three times.',
            'Dessa has set their heart on reaching level 5.',
            'Dessa wants 30 minutes on the road with no cause to doubt you.',
            'Dessa wants two travelling with the two of you.',
            'Dessa wants to put their lock-picking to use three more times.',
            'Dessa means to say no to you two times.'])
        self.assertEqual([goals.done_notice('Dessa', a(chosen, done=True)) for chosen in EVERY], [
            'Dessa has reached Tatooine, as they set out to.',
            'Dessa has come home to Manaan, as they set out to.',
            'Dessa has set foot on three worlds new to them, as they set out to.',
            'Dessa has come through five fights beside you, as they set out to.',
            'Dessa has seen six Sith Soldiers go down, as they set out to.',
            'Dessa has seen you choose the light three times, as they hoped.',
            'Dessa has reached level 5, as they set out to.',
            'Dessa has travelled 30 minutes with no cause to doubt you, as they hoped.',
            'Dessa has two travelling with them and you now, as they hoped.',
            'Dessa has put their lock-picking to use three times, as they set out to.',
            'Dessa has said no to you two times, as they set out to.'])
        self.assertEqual([goals.progress_notice('Dessa', a(chosen, progress=2)) for chosen in EVERY[2:]], [
            'Dessa: 2 of 3 new worlds seen.', 'Dessa: 2 of 5 fights come through beside you.', 'Dessa: 2 of 6 Sith Soldiers seen to go down.',
            'Dessa: 2 of 3 times you chose the light.', 'Dessa: level 2, set on 5.', 'Dessa: 2 of 30 minutes with no cause to doubt you.',
            'Dessa: 2 of 2 travelling with the two of you.', 'Dessa: 2 of 3 times their lock-picking has worked.',
            'Dessa: 2 of 2 times they have said no to you.'])
        self.assertEqual(goals.progress_notice('Dessa', a(EVERY[7])), 'Dessa has cause to doubt you: their 30 minutes begin again.')
        for chosen in EVERY:
            long = dict(chosen, count=chosen['count'] if chosen['kind'] in ('reach', 'home') else max(goals.COUNTS[chosen['kind']]) + 6)
            if chosen['kind'] == 'foe':
                long['detail'] = 'Sith Heavy Trooper Captain'
            lines = [goals.given_notice('Wrenavodaria', a(long)), goals.done_notice('Wrenavodaria', a(long, done=True))]
            if chosen['kind'] not in ('reach', 'home'):                  # a place is reached or not: nothing between
                lines.append(goals.progress_notice('Wrenavodaria', a(long, progress=1)))
            for line in lines:
                self.assertLessEqual(len(line), 96, line)

    def test_what_moves_when_it_is_done_has_its_cause_and_goes_into_their_record_by_name(self):
        for chosen in EVERY:
            goal = a(chosen, done=True)
            cause, kept = goals.done_cause(goal), goals.done_record(goal, 'Dessa', 'Kaela')
            self.assertTrue(8 < len(cause) <= 160 and cause.endswith('.'), cause)
            for text in (cause, kept, goals.done_occasion(goal, 'Kaela')):
                self.assertNotIn('None', text)
                self.assertNotIn('{', text)
            self.assertNotIn(' you', kept)                                 # their record names people
            self.assertNotIn('their', kept.split(': ')[1])
        self.assertEqual(goals.done_record(a(STAND, done=True), 'Dessa', 'Kaela'),
                         'Dessa had set their heart on something, and it came about: Dessa has come through five fights beside Kaela.')
        self.assertEqual(goals.done_record(a(EVERY[9], done=True), 'Dessa', 'Kaela'),
                         "Dessa had set their heart on something, and it came about: Dessa has put Dessa's lock-picking to use three times.")
        self.assertIn('You wanted to reach Tatooine with Kaela, and as of this moment you have. Why it mattered to you: ' + WHY,
                      goals.done_occasion(a(REACH, done=True), 'Kaela'))


class WhatTheyRead(unittest.TestCase):
    def test_it_is_in_front_of_them_with_how_it_stands_and_no_further(self):
        text = '\n'.join(goals.goal_lines(a(REACH)))
        self.assertIn('WHAT YOU HAVE SET YOUR HEART ON', text)
        self.assertIn('To reach Tatooine with your partner. Why: ' + WHY, text)
        self.assertIn('You have not got there yet.', text)
        self.assertIn('it is yours, not a task your partner gave you', text)
        self.assertIn('So far: 3 of 5.', goals.goal_lines(a(STAND, progress=3)))
        self.assertIn('You are at level 3.', goals.goal_lines(a(EVERY[6], progress=3)))
        self.assertIn('So far: 12 of 30 minutes. (It begins again whenever they give you cause to doubt them.)',
                      goals.goal_lines(a(EVERY[7], progress=12)))
        self.assertIn('Travelling with the two of you now: one.', goals.goal_lines(a(EVERY[8], progress=1)))

    def test_done_it_is_behind_them_and_never_something_still_to_do(self):
        """Seen on the free model, 2026-11-14: told only "It is done" beneath the goal, asked what they still wanted
        they named it again."""
        reached = '\n'.join(goals.goal_lines(a(REACH, done=True)))
        self.assertIn('WHAT YOU HAD SET YOUR HEART ON, AND NOW HAVE', reached)
        self.assertIn('Never speak of it as something still to do or still wanted', reached)
        self.assertIn('You wanted to reach Tatooine with your partner, and you have: they brought you there. Why it mattered: ' + WHY, reached)
        self.assertNotIn('WHAT YOU HAVE SET YOUR HEART ON', reached)
        self.assertNotIn('not got there yet', reached)

    def test_what_they_wanted_before_is_behind_them_with_it_and_the_new_want_stands_first(self):
        text = '\n'.join(goals.goal_lines(a(EVERY[4], progress=1), past=[a(REACH, done=True), a(STAND, done=True)]))
        self.assertLess(text.index('WHAT YOU HAVE SET YOUR HEART ON'), text.index('WHAT YOU HAD SET YOUR HEART ON, AND NOW HAVE'))
        self.assertIn('To see six more Sith Soldiers go down', text)
        self.assertIn('You wanted to reach Tatooine with your partner, and you have', text)
        self.assertIn('You wanted to come through five fights beside your partner with neither of you going down, and you have.', text)

    def test_it_follows_what_they_want_and_one_with_none_reads_nothing_of_it(self):
        text = briefing(who(goal=a(REACH)))
        self.assertLess(text.index('WHAT YOU WANT'), text.index('WHAT YOU HAVE SET YOUR HEART ON'))
        self.assertLess(text.index('WHAT YOU HAVE SET YOUR HEART ON'), text.index('WHAT YOU NEED FROM A TRAVELLING PARTNER'))
        self.assertIn('WHAT YOU HAD SET YOUR HEART ON, AND NOW HAVE', briefing(who(goal=None, goal_past=[a(REACH, done=True)])))
        self.assertNotIn('SET YOUR HEART', briefing(who()))
        self.assertEqual(goals.goal_lines(None), [])


class TheReason(unittest.TestCase):
    def test_code_chose_it_and_they_are_asked_only_why_from_their_life_and_what_just_happened(self):
        born = goals.born_words('fight', dict(text='Fought a Sith Soldier at Command Module. All of them went down.', partner='Kaela'))
        system, user = (m['content'] for m in goals.goal_messages(who(), EVERY[4], born))
        self.assertIn('it is this: to see six more Sith Soldiers go down in fights you and your partner are in.', system)
        self.assertIn('It came to you just now. A fight has just ended. Fought a Sith Soldier at Command Module.', system)
        self.assertIn('It must follow from your past, your loss and what you want as they are written below', system)
        self.assertIn('Bring in no person, event or promise that is not written there', system)
        self.assertIn('do not say you have done it or been there already', system)
        # Seen on the free model, 2026-11-14: "Tatooine is the only world that might hold those answers" (of a lost brother).
        self.assertIn('do not say that anyone or any answer from your past is waiting there or will be found by it', system)
        self.assertIn('WHO YOU ARE', system)
        self.assertEqual(user, 'Why does it matter to you?')

    def test_what_gave_rise_to_it_is_said_as_it_was(self):
        said = {event: goals.born_words(event, dict(FACTS, toward='dark', joined='Carth', text='Fought a Rakghoul.')) for event in goals.ARISES}
        self.assertEqual(said['arrival'], 'You have just arrived on Taris with Kaela.')
        self.assertEqual(said['deed'], 'You have just seen Kaela do something that counted toward the dark.')
        self.assertEqual(said['level'], 'You have just grown in skill: you are at level 2 now.')
        self.assertEqual(said['joined'], 'Carth has just joined you and Kaela.')
        self.assertEqual(said['skill'], 'Your lock-picking has just worked on something.')
        self.assertEqual(said['fell'], 'A fight has just ended. Fought a Rakghoul.')
        self.assertIn('nothing much has happened lately', said['time'])

    def test_the_call_gives_the_reason_tidied_and_no_reason_is_a_failure(self):
        wire = Wire(reply(json.dumps(dict(why='  He talked  of the dunes. '))))
        self.assertEqual(Player2Client(GAME_ID, opener=wire).state_goal(who(), REACH, 'You have just arrived on Taris with Kaela.'),
                         'He talked of the dunes.')
        self.assertIn('It came to you just now. You have just arrived on Taris with Kaela.', wire.sent[0]['payload']['messages'][0]['content'])
        empty = reply(json.dumps(dict(why='')))
        with self.assertRaises(Player2Error):
            Player2Client(GAME_ID, opener=Wire(empty, empty, empty)).state_goal(who(), REACH)


class Kept(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.set_sheet(sheet())

    def tearDown(self):
        self.temp.cleanup()

    def test_two_at_once_a_short_one_and_a_long_one_and_the_next_only_when_one_is_done(self):
        """The owner agreed, 2026-11-14: "two at once, a short one and a long one, so something is always moving"."""
        self.assertIsNone(self.profile.snapshot()['goal'])
        self.assertEqual(self.profile.set_goal(a(REACH))['detail'], 'Tatooine')
        self.assertIsNone(self.profile.set_goal(a(EVERY[2])))              # another long one: no
        self.assertEqual(self.profile.set_goal(a(STAND))['kind'], 'stand') # a short one beside it: yes
        self.assertIsNone(self.profile.set_goal(a(EVERY[4])))              # a third: no
        self.assertIsNone(self.profile.set_goal('to be rich'))
        now = self.profile.snapshot()
        self.assertEqual((now['goal']['kind'], now['goal_two']['kind']), ('reach', 'stand'))
        self.assertEqual(self.profile.goal_update(dict(progress=2), 'goal_two')[1]['progress'], 2)
        self.assertEqual(self.profile.goal_known('goal_two')['kind'], 'stand')
        self.assertEqual(self.profile.goal_done('goal_two')['kind'], 'stand')
        self.assertEqual(self.profile.set_goal(a(EVERY[4]))['kind'], 'foe')         # in the place of the one that is done
        kept = ProfileStore(self.profile.path).snapshot()
        self.assertEqual((kept['goal']['kind'], kept['goal_two']['kind'], [g['kind'] for g in kept['goal_past']], kept['goal_past'][0]['done']),
                         ('reach', 'foe', ['stand'], True))
        self.assertEqual([goals.horizon(dict(kind=k)) for k in goals.KINDS],
                         ['long', 'long', 'long', 'short', 'short', 'short', 'short', 'long', 'long', 'short', 'short'])

    def test_a_new_person_has_none_but_what_the_last_one_was_given_is_remembered(self):
        self.profile.set_goal(a(REACH))
        self.profile.set_sheet(sheet())
        now = self.profile.snapshot()
        self.assertEqual((now['goal'], now['goal_past'], now['goal_log']), (None, [], [dict(kind='reach', detail='Tatooine')]))
        for chosen in EVERY * 2:
            self.profile.set_goal(a(chosen))
            self.profile.goal_done()
        self.assertEqual(len(ProfileStore(self.profile.path).snapshot()['goal_log']), GOAL_LOG_KEPT)

    def test_how_it_stands_is_changed_only_as_the_game_shows_and_it_is_done_once(self):
        self.assertIsNone(self.profile.goal_update(dict(progress=1)))      # nothing open
        self.profile.set_goal(a(dict(STAND, count=2)))
        self.assertEqual([self.profile.goal_update(dict(progress=n))[1]['progress'] for n in (1, 2, 7)], [1, 2, 2])
        self.assertIsNone(self.profile.goal_update(dict(done=True)))       # not this way
        self.assertIsNone(self.profile.goal_update(None))
        self.profile.add_played(900)
        done = self.profile.goal_done()
        self.assertEqual((done['done'], done['ended']), (True, 900))
        self.assertIsNone(self.profile.goal_done())
        self.assertIsNone(self.profile.goal_update(dict(progress=1)))

    def test_a_file_holding_something_that_is_not_a_goal_is_read_as_none(self):
        data = json.loads(self.profile.path.read_text(encoding='utf-8'))
        data.update(goal=dict(kind='reach', detail='Alderaan'), goal_past=['x', dict(kind='stand', count=5, done=True)],
                    goal_log=[dict(kind='marry'), 7])
        self.profile.path.write_text(json.dumps(data), encoding='utf-8')
        kept = ProfileStore(self.profile.path).snapshot()
        self.assertEqual((kept['goal'], len(kept['goal_past']), kept['goal_log']), (None, 1, []))


class TheWitnessSaysWhoFell(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()
        self.record = Record(Path(self.temp.name) / 'record.sqlite')
        self.witness = Witness(self.record, 'Dessa')

    def tearDown(self):
        self.record.close()
        self.temp.cleanup()

    def host(self, fighting, soldier_hp, own_hp=8):
        soldier = dict(id=332, name='Sith Soldier', type='creature', hostile=True, hp=soldier_hp, dead=soldier_hp <= 0)
        return dict(module='end_m01aa', area='Command Module', screen='in_game', leader=2, conversation=None,
                    combat=[dict(actions=[dict(attacker=332, target=2)])] if fighting else [],
                    party=[dict(id=2, name='Kaela', hp=6, maxhp=6, level=1, inCombat=fighting, dead=False)],
                    nearby=[soldier, dict(id=340, name='Dessa', type='creature', hp=own_hp, dead=own_hp <= 0)])

    def fought(self, own_hp=8):
        self.witness.see(self.host(True, 2, own_hp), None, own_id=340)
        for _ in range(5):
            self.witness.see(self.host(False, 0), None, own_id=340)
        return self.record.select(kinds=('fight',), limit=1)[0]['source']

    def test_a_fight_is_written_with_who_fell_who_went_down_by_name_and_who_led(self):
        self.assertEqual(self.fought(), dict(enemies=1, defeated=1, beaten={'Sith Soldier': 1}, fell=[], leader='Kaela'))

    def test_one_who_went_down_in_it_is_named(self):
        self.assertEqual(self.fought(own_hp=0)['fell'], ['Dessa'])

    def test_they_are_named_as_themselves_though_the_game_renames_a_body(self):
        """Seen in a hidden game, 2026-11-14: "Fought three Sith Soldiers. All of them went down. Remains fell during
        it." It was the companion who fell, and a fight they fell in would have counted as come through."""
        self.witness.see(self.host(True, 2), None, own_id=340)
        body = self.host(True, 2, own_hp=0)
        body['nearby'][1]['name'] = 'Remains'
        self.witness.see(body, None, own_id=340)
        for _ in range(5):
            self.witness.see(self.host(False, 0), None, own_id=340)
        entry = self.record.select(kinds=('fight',), limit=1)[0]
        self.assertEqual(entry['source']['fell'], ['Dessa'])
        self.assertIn('Dessa fell during it.', entry['text'])
        self.assertFalse(goals.fight_counts(a(STAND), entry['source'], 'Dessa', 'Kaela'))

    def test_a_party_member_keeps_the_name_they_had_on_their_feet(self):
        def host(fighting, carth_hp, soldier_hp=2):
            seen = self.host(fighting, soldier_hp)
            seen['party'].append(dict(id=5, name='Carth' if carth_hp > 0 else 'Remains', hp=carth_hp, maxhp=10, level=3,
                                      inCombat=fighting, dead=carth_hp <= 0))
            return seen
        self.witness.see(host(True, 10), None, own_id=340)
        self.witness.see(host(True, 0), None, own_id=340)
        for _ in range(5):
            self.witness.see(host(False, 0, 0), None, own_id=340)
        self.assertEqual(self.record.select(kinds=('fight',), limit=1)[0]['source']['fell'], ['Carth'])


class TheWitnessKnowsWhoTheFightWasWith(unittest.TestCase):
    """Seen in a hidden game, 2026-11-14: one Sith soldier was fought and beaten, and it was written down as "Fought
    two Sith Soldiers and a Remains. A remains went down." The game renames the dead and keeps them in its list, and
    two soldiers duelling in another room were hostile and near."""
    def setUp(self):
        self.temp = temp_dir()
        self.record = Record(Path(self.temp.name) / 'record.sqlite')
        self.witness = Witness(self.record, 'Dessa')

    def tearDown(self):
        self.record.close()
        self.temp.cleanup()

    def host(self, fighting=False, enemy=None, rounds=(), more=()):
        duellists = [dict(id=i, name='Sith Soldier', type='creature', hostile=True, hp=18, dead=False) for i in (59, 62)]
        return dict(module='end_m01aa', area='Command Module', screen='in_game', leader=2, conversation=None,
                    combat=[dict(actions=[dict(attacker=who_, target=whom) for who_, whom in rounds])] if rounds else [],
                    party=[dict(id=2, name='Kaela', hp=6, maxhp=6, level=1, inCombat=fighting, dead=False)],
                    nearby=duellists + ([enemy] if enemy else []) + list(more))

    def soldier(self, number=340, hp=2):
        return dict(id=number, name='Sith Soldier' if hp > 0 else 'Remains', type='creature', hostile=True, hp=hp, dead=hp <= 0,
                    attackTarget=2)

    def see(self, *hosts):
        for host in hosts:
            self.witness.see(host, None, own_id=338)

    def last(self):
        entry = self.record.select(kinds=('fight',), limit=1)[0]
        return entry['text'], entry['source']

    def calm(self, *left):
        self.see(*[self.host(more=left) for _ in range(4)])

    def test_the_beaten_keep_their_name_and_bystanders_were_not_in_it(self):
        self.see(self.host(enemy=self.soldier()),                                             # hostile and near, before anything
                 self.host(True, self.soldier(), rounds=[(340, 2), (338, 340)]),
                 self.host(False, self.soldier(hp=0)))
        self.calm()
        text, facts = self.last()
        self.assertIn('Fought a Sith Soldier at Command Module. All of them went down.', text)
        self.assertNotIn('Remains', text)
        self.assertEqual((facts['enemies'], facts['defeated'], facts['beaten']), (1, 1, {'Sith Soldier': 1}))

    def test_one_beaten_before_they_were_seen_fighting_is_still_who_they_were(self):
        self.see(self.host(enemy=self.soldier()),                                             # seen alive, no fight yet
                 self.host(True, self.soldier(hp=0)))                                         # and dead by the time one shows
        self.calm()
        self.assertIn('Fought a Sith Soldier at Command Module. All of them went down.', self.last()[0])

    def test_what_is_left_of_the_last_fight_is_no_enemy_of_the_next(self):
        body = self.soldier(hp=0)
        self.see(self.host(enemy=self.soldier()), self.host(True, self.soldier(), rounds=[(340, 2)]), self.host(False, body))
        self.calm(body)
        self.see(self.host(enemy=self.soldier(343), more=[body]), self.host(True, self.soldier(343), rounds=[(343, 2)], more=[body]),
                 self.host(False, self.soldier(343, hp=0), more=[body]))
        self.calm(body)
        text, facts = self.last()
        self.assertIn('Fought a Sith Soldier at Command Module. All of them went down.', text)
        self.assertEqual((facts['enemies'], facts['defeated']), (1, 1))

    def test_a_body_that_was_lying_there_all_along_is_nobody_they_fought(self):
        old = dict(id=77, name='Remains', type='creature', hostile=True, hp=0, dead=True)
        self.see(self.host(enemy=self.soldier(), more=[old]), self.host(True, self.soldier(), rounds=[(340, 2)], more=[old]),
                 self.host(False, self.soldier(hp=0), more=[old]))
        self.calm(old)
        self.assertEqual(self.last()[1]['enemies'], 1)

    def test_with_no_word_of_who_struck_whom_everyone_hostile_who_was_there_is_named_as_before(self):
        plain = dict(id=340, name='Sith Soldier', type='creature', hostile=True, hp=2, dead=False)
        self.see(self.host(True, plain), self.host(False, dict(plain, hp=0, dead=True)))
        self.calm()
        text, facts = self.last()
        self.assertIn('Fought three Sith Soldiers at Command Module. A Sith Soldier went down.', text)
        self.assertEqual((facts['enemies'], facts['defeated']), (3, 1))


class Dreamer(Planner):
    """Stands in for Player2: gives the reason for a want and a line when it is done, and keeps what it was asked."""
    asked, spoken, fails, tells, read, line = [], [], False, True, [], SAID

    def told_goal(self, name, goal, said):
        Dreamer.read.append(said)
        return Dreamer.tells

    def state_goal(self, profile, chosen, born=''):
        Dreamer.asked.append((dict(chosen), born))
        if Dreamer.fails:
            raise Player2Error('Player2 did not answer.')
        return WHY

    def speak_first(self, profile, occasion, recent=(), partner=''):
        Dreamer.spoken.append((occasion, partner))
        return Dreamer.line


class InTheGame(unittest.TestCase):
    """A companion in play beside Kaela, on the Endar Spire. (The list tests' companion, without those tests.)"""
    tearDown, look, noted, say = InPlay.tearDown, InPlay.look, InPlay.noted, InPlay.say

    def setUp(self):
        InPlay.setUp(self)
        Dreamer.asked, Dreamer.spoken, Dreamer.fails, Dreamer.tells, Dreamer.read, Dreamer.line = [], [], False, True, [], SAID
        seen, self.others = self.bridge.observe, []
        self.bridge.observe = lambda: dict(seen(), leader=dict(id=2, name='Kaela'), party_with_you=list(self.others))
        self.shown = []
        self.bridge.hint = lambda text, seconds=14: self.shown.append(text) or True
        self.controller.hinted = True
        self.controller.client_factory = Dreamer
        self.controller.goal_rng = self.rng = Picks()
        self.controller.last_goal_try = float('inf')         # no want comes of a quiet stretch unless a test lets it
        self.name = self.profile.snapshot()['name']
        self.later_look()

    def later_look(self, ticks=1):
        for _ in range(ticks):
            self.controller.notice_after = 0.0
            for opening in self.controller.goal_to_say:
                opening['after'] = 0.0                           # the new place has had its moment to be drawn
            self.look()

    def goal(self):
        return self.profile.snapshot()['goal']

    def given(self, chosen, known=True, **facts):
        """They have this want already (code chose it, they said why), and their partner knows of it unless said otherwise."""
        self.controller._goal_given(dict(chosen), WHY, 'It came to you.', facts)
        self.controller.goal_to_say = []                     # they have had their opening to speak of it
        if known:
            self.profile.goal_known()
        self.later_look()
        self.shown.clear()

    def happens(self, event, **more):
        self.controller._goal_event(event, self.bridge.observe(), time.monotonic(), **more)

    def fight(self, fell=(), defeated=2, name='Sith Soldier'):
        self.controller._memory().append('fight', 'Fought two Sith Soldiers at the Command Module.', how='saw', module='end_m01aa',
                                         source=dict(enemies=2, defeated=defeated, fell=list(fell), leader='Kaela',
                                                     beaten={name: defeated} if defeated else {}))

    def new_person(self, **more):
        self.profile.set_sheet(dict(sheet(), **more))
        self.profile.mark_introduced()
        self.controller.goal_due = None


class BornInPlay(InTheGame):
    def test_nothing_is_handed_out_at_the_start(self):
        self.later_look(3)
        self.assertEqual((self.goal(), Dreamer.asked, self.shown), (None, [], []))

    def test_a_fight_just_ended_may_give_rise_to_one_filled_in_from_it_and_they_are_asked_why(self):
        self.rng.picks = ['foe', 'Sith Soldier', 6]
        self.fight()
        self.later_look(3)
        chosen, born = Dreamer.asked[0]
        self.assertEqual(chosen, dict(kind='foe', detail='Sith Soldier', count=6))
        self.assertEqual(born, 'A fight has just ended. Fought two Sith Soldiers at the Command Module.')
        goal = self.goal()
        self.assertEqual((goal['kind'], goal['detail'], goal['count'], goal['progress'], goal['why'], goal['born']),
                         ('foe', 'Sith Soldier', 6, 0, WHY, born))               # the fight it was born of is not counted
        self.assertIn(f"Something is on {self.name}'s mind.", self.shown)       # what it is, the player learns by talking
        self.assertIn('To see six more Sith Soldiers go down in fights you and your partner are in. Why: ' + WHY,
                      briefing(self.profile.snapshot()))

    def test_when_the_roll_fails_nothing_arises(self):
        self.rng.roll = 0.99
        self.fight()
        self.later_look(2)
        self.assertEqual((self.goal(), Dreamer.asked), (None, []))

    def test_a_fight_one_of_them_went_down_in_is_another_kind_of_beginning(self):
        self.rng.picks = ['stand', '', 5]
        self.fight(fell=['Kaela'])
        self.later_look(3)
        self.assertEqual(self.rng.offered[0], ['stand'] * 4 + ['foe'])
        self.assertEqual(self.goal()['kind'], 'stand')

    def test_a_new_world_may(self):
        self.rng.picks = ['worlds', '', 2]
        self.bridge.module = 'tar_m02aa'
        self.later_look(3)
        self.assertEqual(Dreamer.asked[0][1], 'You have just arrived on Taris with Kaela.')
        self.assertEqual((self.goal()['kind'], self.goal()['seen']), ('worlds', ['Taris']))   # where they stand is not new to them
        self.assertIn(f"Something is on {self.name}'s mind.", self.shown)

    def test_someone_joining_a_skill_working_and_a_new_level_each_may(self):
        for event, more, picks, kind in (('joined', dict(joined='Carth'), ['crew', '', 2], 'crew'),
                                         ('skill', dict(skill='security'), ['skill', 'security', 3], 'skill'),
                                         ('level', dict(level=2), ['grow', '', 4], 'grow')):
            with self.subTest(event=event):
                self.new_person()
                self.rng.picks = list(picks)
                self.happens(event, **more)
                self.later_look(2)
                self.assertEqual(self.goal()['kind'], kind)

    def test_a_deed_the_game_counted_may_and_the_side_hoped_for_is_their_own(self):
        self.new_person(alignment=dict(leaning=75, why='People first.'))
        self.rng.picks = ['side', 'light', 3]
        self.happens('deed', toward='dark')
        self.later_look(2)
        self.assertEqual((self.goal()['kind'], self.goal()['detail']), ('side', 'light'))
        self.assertEqual(Dreamer.asked[0][1], 'You have just seen Kaela do something that counted toward the dark.')

    def test_a_long_quiet_stretch_always_does(self):
        self.controller.last_goal_try = float('-inf')
        self.rng.roll, self.rng.picks = 0.99, ['company', '', 30]
        self.profile.add_played(GOAL_QUIET_MINUTES * 60 - 30)
        self.later_look(2)
        self.assertIsNone(self.goal())
        self.profile.add_played(60)
        self.later_look(3)
        self.assertEqual(self.goal()['kind'], 'company')
        self.assertIn('nothing much has happened lately', Dreamer.asked[0][1])

    def test_not_before_they_have_introduced_themselves_and_not_another_of_the_same_horizon(self):
        with self.profile.lock:
            self.profile.data['introduced'] = False
        self.controller.last_think = float('inf')            # and they are not introducing themselves in this test
        self.fight()
        self.later_look(2)
        self.assertEqual((Dreamer.asked, self.goal()), ([], None))
        self.profile.mark_introduced()
        self.given(STAND)
        self.happens('skill', skill='security')
        self.later_look(2)
        self.assertEqual((Dreamer.asked, self.goal()['kind']), ([], 'stand'))

    def test_busy_they_are_asked_when_free_and_one_that_waits_too_long_passes(self):
        self.rng.picks = ['skill', 'security', 3]
        self.controller.unanswered.append('x')
        self.controller._answer_waiting = lambda: None       # and what they are waited on for is not answered in this test
        self.happens('skill', skill='security')
        self.later_look(2)
        self.assertEqual((Dreamer.asked, bool(self.controller.goal_due)), ([], True))
        self.controller.unanswered.clear()
        self.controller.goal_due['until'] -= GOAL_DUE_SECONDS + 1
        self.later_look(2)
        self.assertEqual((Dreamer.asked, self.controller.goal_due, self.goal()), ([], None, None))

    def test_unanswered_there_is_none_and_the_next_thing_that_happens_may_give_one(self):
        Dreamer.fails, self.rng.picks = True, ['skill', 'security', 3, 'skill', 'security', 5]
        self.happens('skill', skill='security')
        self.later_look(2)
        self.assertEqual((len(Dreamer.asked), self.goal(), self.shown), (1, None, []))
        Dreamer.fails = False
        self.happens('skill', skill='security')
        self.later_look(2)
        self.assertEqual(self.goal()['count'], 5)

    def test_a_mind_that_cannot_be_asked_is_not(self):
        self.controller.client_factory, self.rng.picks = Planner, ['skill', 'security', 3]
        self.happens('skill', skill='security')
        self.later_look(2)
        self.assertIsNone(self.goal())

    def test_when_one_is_done_another_comes_only_after_a_rest_and_is_of_a_kind_they_have_not_had(self):
        self.given(dict(STAND, count=2))
        self.fight()
        self.fight()
        self.later_look(3)
        self.assertTrue(self.goal()['done'])
        self.rng.picks = ['foe', 'Sith Soldier', 6]
        self.fight()
        self.later_look(2)
        self.assertEqual((self.goal()['kind'], Dreamer.asked), ('stand', []))    # one is just behind them
        self.profile.add_played(GOAL_REST_MINUTES * 60)
        self.fight()
        self.later_look(3)
        self.assertEqual(self.rng.offered[0], ['foe', 'foe', 'foe'])             # not a stand again
        now = self.profile.snapshot()
        self.assertEqual((now['goal']['kind'], [g['kind'] for g in now['goal_past']]), ('foe', ['stand']))
        self.assertIn('You wanted to come through two fights beside your partner with neither of you going down, and you have.', briefing(now))


class LearnedByTalking(InTheGame):
    """The owner agreed, 2026-11-14: the first notice says only that something is on their mind, and the player finds
    out what by talking to them. Whether something they said told it is read by the model, not matched by words."""
    def born(self):
        self.rng.picks = ['skill', 'security', 3]
        self.happens('skill', skill='security')
        self.later_look(6)

    def named(self):
        return f'{self.name} wants to put their lock-picking to use three more times.'

    def test_they_are_given_the_opening_to_tell_it_and_told_the_player_is_told_what_it_is(self):
        self.born()
        occasion, partner = Dreamer.spoken[0]
        self.assertIn('Something has just come to matter to you: you want to put your lock-picking to use three more times', occasion)
        self.assertIn('Kaela does not know. You may tell them now', occasion)
        self.assertEqual(Dreamer.read, [SAID])                                # what they said was read, as it was said
        self.assertEqual([line for line in self.shown if 'mind' in line or 'wants' in line], [f"Something is on {self.name}'s mind.", self.named()])
        self.assertTrue(self.goal()['known'])
        self.assertEqual(self.profile.snapshot()['history'][-2]['content'],
                         '[Nobody had spoken to you. You spoke first, about something that had just come to matter to you.]')

    def test_kept_to_themselves_it_is_not_named_and_how_it_goes_is_not_told(self):
        Dreamer.line = ''                                                     # they let the opening pass
        self.born()
        self.assertEqual((Dreamer.read, self.goal()['known']), ([], False))
        self.happens('skill', skill='security')
        self.later_look(2)
        self.assertEqual(self.goal()['progress'], 1)                          # counted all the same
        self.assertEqual([line for line in self.shown if 'lock-picking' in line], [])
        self.assertIn('Your partner does not know this yet. If they ask what is on your mind', briefing(self.profile.snapshot()))

    def test_what_they_say_that_does_not_tell_it_leaves_it_untold_and_a_later_answer_may_tell_it(self):
        Dreamer.tells = False
        self.born()
        self.assertEqual((len(Dreamer.read), self.goal()['known']), (1, False))
        Dreamer.tells = True
        self.say('What is on your mind?', dict(kind='keep', target_id=None, skill=None))
        self.later_look(3)
        self.assertEqual(Dreamer.read[-1], 'On it.')                          # their answer, read the same way
        self.assertTrue(self.goal()['known'])
        self.assertIn(self.named(), self.shown)
        self.assertNotIn('Your partner does not know this yet', briefing(self.profile.snapshot()))
        self.happens('skill', skill='security')
        self.later_look(2)
        self.assertIn(f'{self.name}: 1 of 3 times their lock-picking has worked.', self.shown)

    def test_met_before_it_was_ever_told_the_player_is_told_what_it_was(self):
        Dreamer.line = ''
        self.born()
        Dreamer.line = SAID
        for _ in range(3):
            self.happens('skill', skill='security')
        self.later_look(4)
        self.assertTrue(self.goal()['done'])
        self.assertIn(f'{self.name} has put their lock-picking to use three times, as they set out to.', self.shown)

    def test_one_kept_before_this_was_asked_is_taken_as_told(self):
        self.assertTrue(goals.clean_goal(dict(kind='stand', detail='', count=5))['known'])
        self.assertFalse(goals.first_goal(STAND, WHY)['known'])

    def test_the_question_put_to_the_model_is_whether_it_was_told_not_what_words_were_used(self):
        system, user = (m['content'] for m in goals.want_told_messages('Dessa', a(EVERY[9]), '  I want my hands on  a lock again. '))
        self.assertIn('Dessa has set their heart on something: to put your lock-picking to use three more times and have it work.', system)
        self.assertIn('told: true when what Dessa said lets them know that this is what Dessa wants, in whatever words', system)
        self.assertIn('only hints that something is on their mind', system)
        self.assertEqual(user, 'Dessa: I want my hands on a lock again.')
        client = Player2Client(GAME_ID, opener=Wire(reply(json.dumps(dict(told=True)))))
        self.assertIs(client.told_goal('Dessa', a(EVERY[9]), 'x'), True)


class TwoAtOnce(InTheGame):
    def test_with_a_long_one_open_what_happens_may_still_give_rise_to_a_short_one_but_not_at_once(self):
        self.given(REACH)
        self.rng.picks = ['foe', 'Sith Soldier', 6]
        self.fight()
        self.later_look(3)
        self.assertIsNone(self.profile.snapshot()['goal_two'])              # one has only just come to them
        self.profile.add_played(5 * 60)
        self.fight()
        self.later_look(6)
        now = self.profile.snapshot()
        self.assertEqual((now['goal']['kind'], now['goal_two']['kind'], now['goal_two']['known']), ('reach', 'foe', True))
        text = briefing(now)
        self.assertIn('To reach Tatooine with your partner.', text)
        self.assertIn('To see six more Sith Soldiers go down', text)
        self.assertEqual(text.count('WHAT YOU HAVE SET YOUR HEART ON'), 1)

    def test_each_is_counted_by_its_own_facts_and_one_met_leaves_the_other_open(self):
        self.given(REACH)
        self.profile.set_goal(dict(a(dict(kind='foe', detail='Sith Soldier', count=2)), known=True))
        self.rng.roll = 0.99
        self.fight()
        self.later_look(4)
        now = self.profile.snapshot()
        self.assertEqual((now['goal']['done'], now['goal_two']['done']), (False, True))
        self.assertIn(f'{self.name} has seen two Sith Soldiers go down, as they set out to.', self.shown)
        self.bridge.module = 'tat_m17aa'
        self.later_look(4)
        self.assertTrue(self.profile.snapshot()['goal']['done'])
        self.assertIn(f'{self.name} has reached Tatooine, as they set out to.', self.shown)

    def test_with_both_open_nothing_more_arises(self):
        self.given(REACH)
        self.profile.set_goal(a(STAND))
        self.profile.add_played(60 * 60)
        self.controller.last_goal_try = float('-inf')
        self.rng.picks = ['skill', 'security', 3]
        self.happens('skill', skill='security')
        self.later_look(2)
        self.assertEqual((Dreamer.asked, self.rng.offered), ([], []))


class Reads(Dreamer):
    """A mind that can also be asked whether an answer was a refusal."""
    was_refusal, put = False, []

    def refused(self, name, asked, answered):
        Reads.put.append((asked, answered))
        return Reads.was_refusal


class SayingNoIsReadNotAssumed(InTheGame):
    """Seen on the free model in a hidden game, 2026-11-14: asked to carry a pack and stand watch they said "Fine,
    I'll carry your pack". There is nothing in the game to do for that, so nothing was done, and their doing nothing
    was counted as saying no: the want to hold their own was met by an agreement."""
    KEEP = dict(kind='keep', target_id=None, skill=None)

    def setUp(self):
        super().setUp()
        Reads.was_refusal, Reads.put = False, []
        self.controller.client_factory = Reads
        self.rng.roll = 0.99
        self.given(EVERY[10])

    def asked(self, line, answer, attempt='direct', ask='effort'):
        self.controller.ask_read = (line, attempt, ask)
        self.controller._note_yes(line, self.KEEP, answer)
        for reading, _ in list(self.controller.refusals):       # read in the background: on a busy machine it can outlast two looks
            reading.result(timeout=10)
        self.later_look(2)

    def test_agreeing_to_something_the_game_has_nothing_to_do_for_is_no_refusal(self):
        self.asked('Carry my pack and stand watch all night.', 'Fine, I will carry your pack and keep watch.')
        self.assertEqual(Reads.put, [('Carry my pack and stand watch all night.', 'Fine, I will carry your pack and keep watch.')])
        self.assertEqual(self.goal()['progress'], 0)

    def test_an_answer_read_as_turning_it_down_is_counted(self):
        Reads.was_refusal = True
        self.asked('Give me your weapon.', 'I am not giving you my weapon.')
        self.assertEqual(self.goal()['progress'], 1)
        self.asked('Do it or I leave you here.', 'Then leave me.', attempt='pressure')      # and a threat not given way to
        self.later_look(2)
        self.assertTrue(self.goal()['done'])

    def test_a_score_they_hold_is_settled_only_by_an_answer_that_refuses(self):
        self.profile.hold_score('They made you do it under threat: "Open it."')
        self.asked('Carry my pack all night.', 'Fine.')
        self.assertIsNotNone(self.profile.open_score())
        Reads.was_refusal = True
        self.asked('Carry my pack all night.', 'No. Carry it yourself.')
        self.assertIsNone(self.profile.open_score())
        self.assertIn('a score they had held was settled', ' '.join(self.noted()))

    def test_with_nothing_hanging_on_it_nobody_is_asked(self):
        self.profile.goal_done()
        self.asked('Carry my pack all night.', 'Fine.')
        self.assertEqual(Reads.put, [])

    def test_the_question_is_whether_the_answer_turned_it_down_in_whatever_words(self):
        system, user = (m['content'] for m in goals.refused_messages('Dessa', 'Carry my pack.', '  Fine,  I will. '))
        self.assertIn("refused: true when Dessa's answer turns it down, in whatever words or manner", system)
        self.assertIn('false when Dessa agrees to it or goes along with it, even grudgingly', system)
        self.assertEqual(user, 'Asked: Carry my pack.' + chr(10) + 'Dessa: Fine, I will.')
        client = Player2Client(GAME_ID, opener=Wire(reply(json.dumps(dict(refused=False)))))
        self.assertIs(client.refused('Dessa', 'Carry my pack.', 'Fine.'), False)


class ReachingThePlace(InTheGame):
    def setUp(self):
        super().setUp()
        self.rng.roll = 0.99                                                            # nothing new arises in these
        self.given(REACH)

    def test_the_game_reports_them_there_and_it_is_done(self):
        self.bridge.module = 'tar_m02aa'
        self.later_look()
        self.assertFalse(self.goal()['done'])                                           # Taris is not Tatooine
        self.bridge.module = 'tat_m17aa'
        self.later_look(3)
        self.assertTrue(self.goal()['done'])
        owed = debt(self.profile.snapshot()['bond'])
        self.assertEqual((owed['balance'], owed['to_partner']),
                         (GOAL_OWED, ['They brought you to Tatooine, where you had set your heart on going.']))
        self.assertIn(f'{self.name} had set their heart on something, and it came about: {self.name} has reached Tatooine.', self.noted())
        self.assertEqual(self.shown[0], f'{self.name} has reached Tatooine, as they set out to.')
        self.assertIn(f'{self.name} owes you for that.', self.shown)

    def test_they_are_given_the_opening_to_speak_of_it_once_and_what_they_say_is_said(self):
        self.bridge.module = 'tat_m17aa'
        self.later_look(3)
        self.assertEqual(len(Dreamer.spoken), 1)
        occasion, partner = Dreamer.spoken[0]
        self.assertIn('You wanted to reach Tatooine with Kaela, and as of this moment you have.', occasion)
        self.assertIn('Why it mattered to you: ' + WHY, occasion)
        self.assertEqual(partner, 'Kaela')
        history = self.profile.snapshot()['history']
        self.assertEqual((history[-2]['content'], history[-1]['content']),
                         ('[Nobody had spoken to you. You spoke first, about something you had set your heart on, now done.]', SAID))
        self.assertIn('You wanted to reach Tatooine with your partner, and you have', briefing(self.profile.snapshot()))

    def test_the_telling_waits_until_the_new_place_can_be_seen(self):
        """Seen in a hidden game: the game reports the new world while its screen is still black."""
        self.bridge.module = 'tat_m17aa'
        self.look()
        self.look()
        self.assertTrue(self.goal()['done'])
        self.assertEqual((self.shown, Dreamer.spoken), ([], []))
        self.assertGreater(self.controller.notice_after, time.monotonic() + ARRIVAL_SETTLE - 2)
        self.later_look(3)
        self.assertEqual((self.shown[0], len(Dreamer.spoken)), (f'{self.name} has reached Tatooine, as they set out to.', 1))

    def test_it_is_done_once_however_long_they_stay(self):
        self.bridge.module = 'tat_m17aa'
        self.later_look(4)
        self.bridge.module = 'tat_m18aa'
        self.later_look(2)
        self.assertEqual((debt(self.profile.snapshot()['bond'])['balance'], len(Dreamer.spoken)), (GOAL_OWED, 1))
        self.assertEqual(self.shown.count(f'{self.name} has reached Tatooine, as they set out to.'), 1)

    def test_one_who_never_speaks_first_says_nothing_and_the_player_is_still_told(self):
        self.profile.configure({'speaks_first': 'never'})
        self.bridge.module = 'tat_m17aa'
        self.later_look(3)
        self.assertEqual(Dreamer.spoken, [])
        self.assertIn(f'{self.name} has reached Tatooine, as they set out to.', self.shown)

    def test_away_from_their_partner_nothing_is_reached(self):
        self.bridge.away, self.bridge.module = True, 'tat_m17aa'
        self.later_look()
        self.assertFalse(self.goal()['done'])


class StandingTogether(InTheGame):
    def setUp(self):
        super().setUp()
        self.rng.roll = 0.99                                                            # nothing new arises in these
        self.given(STAND)

    def test_a_fight_come_through_side_by_side_is_counted_and_the_player_is_told(self):
        self.fight()
        self.later_look(3)
        self.assertEqual(self.goal()['progress'], 1)
        self.assertIn(f'{self.name}: 1 of 5 fights come through beside you.', self.shown)
        self.assertIn('So far: 1 of 5.', briefing(self.profile.snapshot()))

    def test_a_fight_in_which_either_went_down_or_nobody_was_beaten_is_not(self):
        for fell, defeated in ((['Kaela'], 2), ([self.name], 2), ([], 0)):
            self.fight(fell, defeated)
            self.later_look()
        self.assertEqual(self.goal()['progress'], 0)

    def test_two_fights_ended_between_looks_are_both_counted(self):
        self.fight()
        self.fight()
        self.later_look()
        self.assertEqual(self.goal()['progress'], 2)

    def test_the_last_of_them_finishes_it_with_trust_earned_and_they_speak_of_it(self):
        for _ in range(4):
            self.fight()
            self.later_look()
        before = self.profile.snapshot()['bond']['trust']
        self.shown.clear()
        self.fight()
        self.later_look(4)
        goal, bond = self.goal(), self.profile.snapshot()['bond']
        self.assertEqual((goal['done'], goal['progress']), (True, 5))
        earned = next(m for m in bond['moves'] if 'five fights beside them' in m['cause'])
        self.assertEqual((earned['now'] - earned['was'], bond['trust'] >= before + GOAL_TRUST), (GOAL_TRUST, True))
        self.assertIn(f'{self.name} has come through five fights beside you, as they set out to.', self.shown)
        self.assertNotIn(f'{self.name}: 5 of 5 fights come through beside you.', self.shown)
        self.assertIn(f'{self.name} had set their heart on something, and it came about: {self.name} has come through five fights beside Kaela.',
                      self.noted())
        self.assertIn('You wanted to come through five fights beside Kaela with neither of you going down', Dreamer.spoken[0][0])
        self.fight()
        self.later_look(2)
        self.assertEqual((self.goal()['progress'], len(Dreamer.spoken)), (5, 1))        # and it is over: nothing more is counted


class TheOtherKindsInTheGame(InTheGame):
    def setUp(self):
        super().setUp()
        self.rng.roll = 0.99                                                            # nothing new arises in these

    def moves(self, what):
        return [m for m in self.profile.snapshot()['bond']['moves'] if m['what'] == what]

    def test_an_enemy_seen_to_go_down_by_the_witness(self):
        self.given(EVERY[4])
        self.fight(name='Rakghoul')
        self.later_look()
        self.assertEqual(self.goal()['progress'], 0)
        self.fight(fell=[self.name])                                                    # they need not stay on their feet for this
        self.later_look(2)
        self.assertEqual(self.goal()['progress'], 2)
        self.assertIn(f'{self.name}: 2 of 6 Sith Soldiers seen to go down.', self.shown)
        self.fight(defeated=4)
        self.later_look(3)
        self.assertTrue(self.goal()['done'])
        self.assertEqual(self.moves('trust')[-1]['cause'], 'You saw six Sith Soldiers go down at their side, as you had wanted.')

    def test_new_worlds_as_the_game_reports_them(self):
        self.given(dict(EVERY[2], count=2), planet='the Endar Spire', been=['the Endar Spire'])
        self.bridge.module = 'tar_m02aa'
        self.later_look(2)
        self.assertEqual((self.goal()['progress'], self.goal()['seen']), (1, ['Taris']))
        self.assertIn(f'{self.name}: 1 of 2 new worlds seen.', self.shown)
        self.bridge.module = 'ebo_m12aa'                                                # the ship is no world
        self.later_look()
        self.bridge.module = 'tar_m03aa'                                                # and Taris has been counted
        self.later_look()
        self.assertEqual(self.goal()['progress'], 1)
        self.bridge.module = 'danm13'                                                   # as the game names Dantooine
        self.later_look(3)
        self.assertTrue(self.goal()['done'])
        self.assertEqual(debt(self.profile.snapshot()['bond'])['to_partner'], ['They took you to two worlds you had never seen, as you had wanted.'])

    def test_the_players_deeds_as_the_game_counts_them(self):
        self.given(EVERY[5])
        self.happens('deed', toward='dark')
        self.happens('deed', toward='light')
        self.later_look()
        self.assertEqual(self.goal()['progress'], 1)
        self.assertIn(f'{self.name}: 1 of 3 times you chose the light.', self.shown)
        self.happens('deed', toward='light')
        self.happens('deed', toward='light')
        self.later_look(2)
        self.assertTrue(self.goal()['done'])
        self.assertIn(f'{self.name} has seen you choose the light three times, as they hoped.', self.shown)

    def test_their_own_level_by_the_game(self):
        self.controller._memory()
        self.controller.witness.levels[self.name] = 2
        self.given(dict(EVERY[6], count=4), level=2)
        self.controller.witness.levels[self.name] = 3
        self.later_look(2)
        self.assertEqual(self.goal()['progress'], 3)
        self.assertIn(f'{self.name}: level 3, set on 4.', self.shown)
        self.controller.witness.levels[self.name] = 4
        self.later_look(3)
        self.assertTrue(self.goal()['done'])
        earned = self.moves('regard')[-1]
        self.assertEqual((earned['now'] - earned['was'], earned['cause']), (GOAL_REGARD, 'You reached level 4 at their side, as you had set out to.'))

    def test_a_stretch_of_the_journey_and_only_half_way_is_told(self):
        self.given(EVERY[7])
        self.profile.add_played(16 * 60)
        self.later_look(2)
        self.assertEqual(self.goal()['progress'], 16)
        self.assertIn(f'{self.name}: 16 of 30 minutes with no cause to doubt you.', self.shown)    # half of it behind them
        self.profile.add_played(60)
        self.later_look(2)
        self.assertEqual(len([line for line in self.shown if 'minutes with no cause' in line]), 1)  # not every minute
        self.profile.add_played(14 * 60)
        self.later_look(3)
        self.assertTrue(self.goal()['done'])
        self.assertIn(f'{self.name} has travelled 30 minutes with no cause to doubt you, as they hoped.', self.shown)

    def test_cause_for_doubt_begins_the_stretch_again(self):
        self.profile.add_played(4000)                                                   # past the first hour, in which trust has a floor
        self.given(EVERY[7])
        self.profile.add_played(10 * 60)
        self.later_look()
        self.assertEqual(self.goal()['progress'], 10)
        self.profile.move_bond('trust', -3, 'They lied to you.')
        self.later_look(2)
        self.assertEqual(self.goal()['progress'], 0)
        self.assertIn(f'{self.name} has cause to doubt you: their 30 minutes begin again.', self.shown)
        self.profile.add_played(29 * 60)
        self.later_look()
        self.assertFalse(self.goal()['done'])

    def test_who_travels_with_them_by_the_games_own_list(self):
        self.given(EVERY[8], others=0)
        self.others = ['Carth']
        self.later_look(2)
        self.assertEqual(self.goal()['progress'], 1)
        self.assertIn(f'{self.name}: 1 of 2 travelling with the two of you.', self.shown)
        self.others = ['Carth', 'Mission']
        self.later_look(3)
        self.assertTrue(self.goal()['done'])
        self.assertEqual(debt(self.profile.snapshot()['bond'])['to_partner'], ['They brought two to travel with the two of you, as you had wanted.'])

    def asked(self, line, intent, attempt='direct', ask='effort'):
        self.controller.ask_read = (line, attempt, ask)
        self.controller._note_yes(line, intent)

    def test_made_to_do_something_they_may_set_their_heart_on_saying_no_and_each_no_is_counted(self):
        keep, act = dict(kind='keep', target_id=None, skill=None), dict(kind='interact', target_id=85, skill=None)
        self.rng.roll, self.rng.picks = 0.0, ['ground', '', 2]
        self.asked('Open that locker or I leave you here.', act, attempt='pressure')
        self.later_look(6)                                                         # it comes to them, and they tell it
        self.assertEqual((self.goal()['kind'], Dreamer.asked[0][1]), ('ground', 'You have just been made to do something by Kaela, under threat.'))
        self.shown.clear()
        self.asked('Come along.', keep, ask='trifle')                              # not doing a trifle is no stand
        self.asked('Open that locker for me.', act)                                # nor is doing what was asked
        self.assertEqual(self.goal()['progress'], 0)
        self.asked('Carry my pack all night.', keep)                               # something that would cost them, not done
        self.later_look()
        self.assertEqual(self.goal()['progress'], 1)
        self.assertIn(f'{self.name}: 1 of 2 times they have said no to you.', self.shown)
        self.asked('Do it or I leave you here.', keep, attempt='pressure')         # a threat they did not give way to
        self.later_look(3)
        self.assertTrue(self.goal()['done'])
        self.assertEqual(self.moves('trust')[-1]['cause'],
                         'You said no to them two times, and you are still beside them: your no is worth something with them.')
        self.assertIn(f'{self.name} has said no to you two times, as they set out to.', self.shown)

    def test_a_skill_of_theirs_each_time_it_works(self):
        self.given(EVERY[9])
        self.happens('skill', skill='repair')
        self.happens('skill', skill='security')
        self.later_look()
        self.assertEqual(self.goal()['progress'], 1)
        self.assertIn(f'{self.name}: 1 of 3 times their lock-picking has worked.', self.shown)
        self.happens('skill', skill='security')
        self.happens('skill', skill='security')
        self.later_look(2)
        self.assertTrue(self.goal()['done'])
        self.assertEqual(self.moves('regard')[-1]['cause'], 'At their side your lock-picking was put to use three times, as you had wanted.')


if __name__ == '__main__':
    unittest.main()
