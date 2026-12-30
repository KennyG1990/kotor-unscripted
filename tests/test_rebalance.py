"""The rebalance (2026-11-13, on review findings E1 to E3).

Trust can be earned: by time together with no cause for doubt, and by a fight come through side by side; in the
first hour it does not fall below the point where they go quiet; and what is said in play is not a lie. Regard is
not used up in a quarter of an hour: pleasant talk lifts it only so far in any hour of play.

E1 ("they do nothing in a fight") was wrong: seen in a hidden game, the game itself sends an idle co-op character
into a fight it stands in. What was wrong was around it: they were walked after their partner in the middle of one,
a list went on being judged through one, and the witness never saw a fight end where others were duelling."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402
from test_life import who  # noqa: E402
from test_plan import FOLLOW, LOCKER, InPlay, ListBridge, use  # noqa: E402

from kotor_player2 import reader  # noqa: E402
from kotor_player2.persona import HOW_FAR_BELIEVED  # noqa: E402
from kotor_player2.player2 import DECISION_SCHEMA, Player2Client  # noqa: E402
from kotor_player2.profile import (FIRST_HOUR_FLOOR, FIRST_HOUR_MINUTES, LOW_TRUST, REGARD_HOUR_MOST, REGARD_STEP,  # noqa: E402
                                   TRUST_FIGHT_MINUTES, TRUST_FIGHT_MOST, TRUST_TIME_MINUTES, TRUST_TIME_MOST, ProfileStore)
from kotor_player2.record import Record  # noqa: E402
from kotor_player2.witness import Witness  # noqa: E402


def store(temp):
    profile = ProfileStore(Path(temp.name) / 'profile.json')
    profile.set_sheet(sheet())
    return profile


def bond(profile):
    return profile.snapshot()['bond']


class Kept(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()
        self.profile = store(self.temp)

    def tearDown(self):
        self.temp.cleanup()


class RegardIsNotUsedUpInAnAfternoon(Kept):
    def test_pleasant_talk_lifts_it_only_so_far_in_an_hour_of_play(self):
        self.assertEqual((REGARD_STEP['warmed'], REGARD_HOUR_MOST), (2, 6))
        for _ in range(3):
            self.profile.move_bond('regard', REGARD_STEP['warmed'], 'They said something kind.', talk=True)
        self.assertEqual(bond(self.profile)['regard'], 56)
        moves = len(bond(self.profile)['moves'])
        self.assertEqual(self.profile.move_bond('regard', 2, 'And again.', talk=True), (56, 56))
        self.assertEqual((bond(self.profile)['regard'], len(bond(self.profile)['moves'])), (56, moves))   # nothing earned, nothing kept

    def test_the_last_of_the_hour_is_earned_in_part(self):
        self.profile.move_bond('regard', 2, 'One.', talk=True)
        self.profile.move_bond('regard', 2, 'Two.', talk=True)
        self.profile.move_bond('regard', 1, 'Three.', talk=True)
        self.assertEqual(self.profile.move_bond('regard', 2, 'Four.', talk=True), (55, 56))

    def test_an_hour_of_play_later_it_can_be_earned_again(self):
        for _ in range(4):
            self.profile.move_bond('regard', 2, 'Kind.', talk=True)
        self.profile.add_played(3599)
        self.assertEqual(self.profile.move_bond('regard', 2, 'Kind.', talk=True), (56, 56))
        self.profile.add_played(1)
        self.assertEqual(self.profile.move_bond('regard', 2, 'Kind.', talk=True), (56, 58))

    def test_what_they_see_done_and_what_hurts_them_are_not_capped(self):
        for _ in range(4):
            self.profile.move_bond('regard', 2, 'Kind.', talk=True)
        self.assertEqual(self.profile.move_bond('regard', 3, 'You saw what they did.'), (56, 59))        # a deed
        self.assertEqual(self.profile.move_bond('regard', -4, 'They said something cruel.', talk=True), (59, 55))


class TrustCanBeEarned(Kept):
    def test_time_together_with_no_cause_for_doubt_earns_a_point(self):
        self.assertIsNone(self.profile.trust_by_time())
        self.profile.add_played(TRUST_TIME_MINUTES * 60 - 1)
        self.assertIsNone(self.profile.trust_by_time())
        self.profile.add_played(1)
        self.assertEqual(self.profile.trust_by_time(), (25, 26))
        self.assertIn('no cause to doubt them', bond(self.profile)['moves'][-1]['cause'])
        self.assertIsNone(self.profile.trust_by_time())                 # and not again until as long has gone by
        self.profile.add_played(TRUST_TIME_MINUTES * 60)
        self.assertEqual(self.profile.trust_by_time(), (26, 27))

    def test_anything_that_costs_trust_starts_the_wait_again(self):
        self.profile.add_played(FIRST_HOUR_MINUTES * 60 + 500)
        self.profile.trust_by_time()
        self.profile.add_played(500)
        self.profile.move_bond('trust', -4, 'They said something and you trusted them less for it.')
        self.profile.add_played(TRUST_TIME_MINUTES * 60 - 1)
        self.assertIsNone(self.profile.trust_by_time())
        self.profile.add_played(1)
        self.assertEqual(self.profile.trust_by_time(), (22, 23))

    def test_time_alone_lifts_it_no_higher_than_its_ceiling(self):
        self.profile.move_bond('trust', 10, 'A.')
        self.profile.move_bond('trust', 10, 'B.')
        self.profile.move_bond('trust', TRUST_TIME_MOST - 46, 'C.')
        self.profile.add_played(TRUST_TIME_MINUTES * 60)
        self.assertEqual(self.profile.trust_by_time(), (TRUST_TIME_MOST - 1, TRUST_TIME_MOST))
        self.profile.add_played(TRUST_TIME_MINUTES * 60)
        self.assertIsNone(self.profile.trust_by_time())
        self.assertEqual(bond(self.profile)['trust'], TRUST_TIME_MOST)

    def test_a_companion_from_before_this_was_counted_starts_from_now(self):
        self.profile.add_played(5000)
        path = Path(self.temp.name) / 'profile.json'
        data = json.loads(path.read_text(encoding='utf-8'))
        for key in ('clean_from', 'fought_at', 'talk'):
            data['bond'].pop(key)
        path.write_text(json.dumps(data), encoding='utf-8')
        old = ProfileStore(path)
        self.assertIsNone(old.trust_by_time())                          # nothing for the hours before
        old.add_played(TRUST_TIME_MINUTES * 60)
        self.assertEqual(old.trust_by_time(), (25, 26))

    def test_a_fight_come_through_side_by_side_earns_a_point_now_and_then(self):
        self.assertEqual(self.profile.trust_by_fight(), (25, 26))
        self.assertEqual(bond(self.profile)['moves'][-1]['cause'], 'You came through a fight side by side.')
        self.profile.add_played(TRUST_FIGHT_MINUTES * 60 - 1)
        self.assertIsNone(self.profile.trust_by_fight())
        self.profile.add_played(1)
        self.assertEqual(self.profile.trust_by_fight(), (26, 27))

    def test_fights_alone_do_not_make_them_trust_someone_with_their_life(self):
        for _ in range(6):
            self.profile.move_bond('trust', 10, 'They kept their word.')
        self.assertEqual(bond(self.profile)['trust'], 85)
        self.assertGreaterEqual(85, TRUST_FIGHT_MOST)
        self.assertIsNone(self.profile.trust_by_fight())


class TheFirstHour(Kept):
    def test_their_trust_does_not_fall_below_where_they_would_go_quiet(self):
        self.assertEqual(FIRST_HOUR_FLOOR, LOW_TRUST)
        self.assertEqual(self.profile.move_bond('trust', -6, 'They told you a thing and you did not believe it.'), (25, LOW_TRUST))
        moves = len(bond(self.profile)['moves'])
        self.assertEqual(self.profile.move_bond('trust', -8, 'And another.'), (LOW_TRUST, LOW_TRUST))
        self.assertEqual(len(bond(self.profile)['moves']), moves + 1)    # what happened is still kept, with its cause

    def test_after_it_a_lie_costs_what_it_costs(self):
        self.profile.add_played(FIRST_HOUR_MINUTES * 60)
        self.assertEqual(self.profile.move_bond('trust', -6, 'They told you a thing and you did not believe it.'), (25, 19))

    def test_it_does_not_lift_someone_who_was_already_lower(self):
        self.profile.add_played(FIRST_HOUR_MINUTES * 60)
        self.profile.move_bond('trust', -10, 'A.')
        fresh = ProfileStore(Path(self.temp.name) / 'profile.json')
        fresh.data['played'] = 0.0
        self.assertEqual(fresh.move_bond('trust', -4, 'B.'), (15, 15))


class WhatIsSaidInPlay(unittest.TestCase):
    def test_a_tall_tale_is_neither_a_claim_nor_a_lie(self):
        self.assertIn('What is said in play is not a lie, whatever it claims', HOW_FAR_BELIEVED)
        rules = '\n'.join(m['content'] for m in reader.reading_messages('Dessa', 'I once wrestled a rancor.'))
        self.assertIn('in_play: true when the line is banter that nobody is meant to take for fact', rules)
        self.assertIn('in_play', reader.READING_SCHEMA['required'])

    def test_what_the_reader_took_as_play_is_not_a_claim_and_is_not_put_to_belief(self):
        read = dict(reading='A boast.', attempt='tell', claim=True, in_play=True, wants='nothing', clear='clear', readings=[],
                    needs_memory=False, search=[], people=[], places=[], happened='not_said', hours_ago=None)
        self.assertEqual((reader.check_reading(dict(read))['claim'], reader.check_reading(dict(read))['in_play']), (False, True))
        earnest = reader.check_reading(dict(read, in_play=False))
        self.assertEqual((earnest['claim'], earnest['in_play']), (True, False))
        self.assertFalse(reader.check_reading({k: v for k, v in read.items() if k != 'in_play'})['in_play'])   # left out: in earnest

        def asked(reading):
            rules = Player2Client(GAME_ID)._decision_request(who(), 'I once wrestled a rancor.', dict(nearby=[]),
                                                             memory=dict(recent=[], recalled=[], unknown=[], places=[], reading=reading))[0][0]['content']
            return '"believed": whether you believe' in rules
        self.assertFalse(asked(reader.check_reading(dict(read))))
        self.assertTrue(asked(earnest))


class WhatTheyKnowOfAFight(unittest.TestCase):
    def test_they_are_told_that_in_a_fight_they_fight_without_choosing_it(self):
        rules = Player2Client(GAME_ID)._decision_request(who(), 'Behind you!', dict(nearby=[], fighting=True))[0][0]['content']
        self.assertIn('"fighting" under OBSERVED NOW is true while a fight is going on around you', rules)
        self.assertIn('"fighting": true', rules)
        self.assertNotIn('stance', DECISION_SCHEMA['properties'])           # no field was added to the reply for it


class TheWitnessKnowsWhoseFightItIs(unittest.TestCase):
    """Seen in a hidden game: the first area has scripted duels in other rooms the whole time. By the host's list of
    combat rounds alone a fight was always on, none ever ended, and none was ever written down."""
    def setUp(self):
        self.temp = temp_dir()
        self.record = Record(Path(self.temp.name) / 'record.sqlite')
        self.witness = Witness(self.record, 'Dessa')

    def tearDown(self):
        self.record.close()
        self.temp.cleanup()

    def host(self, combat=(), fighting=False, nearby=()):
        return dict(module='end_m01aa', area='Command Module', screen='in_game', leader=2, conversation=None, combat=list(combat),
                    party=[dict(id=2, name='Kaela', hp=6, maxhp=6, level=1, inCombat=fighting, dead=False)], nearby=list(nearby))

    def fights(self):
        return [e['text'] for e in self.record.select(kinds=('fight',), newest_first=False)]

    def test_a_duel_between_others_elsewhere_is_not_their_fight(self):
        duel = [dict(duel=True, actions=[dict(attacker=10, target=12)])]
        for _ in range(8):
            self.witness.see(self.host(combat=duel), None, own_id=340)
        self.assertIsNone(self.witness.fight)
        self.assertEqual(self.fights(), [])

    def test_their_own_fight_ends_and_is_written_while_the_duel_goes_on(self):
        duel = [dict(duel=True, actions=[dict(attacker=10, target=12)])]
        soldier = dict(id=332, name='Sith Soldier', type='creature', hostile=True, hp=2, dead=False)
        ours = duel + [dict(duel=False, actions=[dict(attacker=332, target=2)])]
        self.witness.see(self.host(combat=ours, nearby=[soldier]), None, own_id=340)
        self.assertIsNotNone(self.witness.fight)
        for _ in range(5):
            self.witness.see(self.host(combat=duel, nearby=[dict(soldier, hp=0, dead=True)]), None, own_id=340)
        self.assertEqual(len(self.fights()), 1)
        self.assertIn('Fought a Sith Soldier', self.fights()[0])

    def test_who_did_not_go_down_is_written_too(self):
        # Seen 2026-11-22 on gpt-oss-120b: told only that the Kinrath went down, they said the droid was taken down too.
        droid = dict(id=331, name='War Droid', type='creature', hostile=True, hp=9, dead=False)
        kinrath = dict(id=332, name='Kinrath', type='creature', hostile=True, hp=2, dead=False)
        rounds = [dict(duel=False, actions=[dict(attacker=331, target=2), dict(attacker=332, target=2)])]
        self.witness.see(self.host(combat=rounds, nearby=[droid, kinrath]), None, own_id=340)
        for _ in range(5):
            self.witness.see(self.host(nearby=[droid, dict(kinrath, hp=0, dead=True)]), None, own_id=340)
        self.assertIn('A Kinrath went down. A War Droid did not go down.', self.fights()[0])
        lone = dict(id=333, name='Tach', type='creature', hostile=True, hp=3, dead=False)
        self.witness.see(self.host(combat=[dict(duel=False, actions=[dict(attacker=333, target=2)])], nearby=[lone]), None, own_id=340)
        for _ in range(5):
            self.witness.see(self.host(nearby=[lone]), None, own_id=340)
        self.assertIn('None of them went down.', self.fights()[1])

    def test_whether_any_of_the_party_went_down_is_said_outright(self):
        # Seen 2026-11-22 in the hidden-game explorer on gpt-oss-120b: with nothing said of the party after "All of them
        # went down.", their account was "no one fell", which reads as no enemy fell either.
        soldier = dict(id=332, name='Sith Soldier', type='creature', hostile=True, hp=2, dead=False)
        rounds = [dict(duel=False, actions=[dict(attacker=332, target=2)])]
        self.witness.see(self.host(combat=rounds, nearby=[soldier]), None, own_id=340)
        for _ in range(5):
            self.witness.see(self.host(nearby=[dict(soldier, hp=0, dead=True)]), None, own_id=340)
        self.assertIn('All of them went down. None of the party went down.', self.fights()[0])
        self.witness.see(self.host(combat=rounds, nearby=[dict(soldier, id=333, hp=2, dead=False)]), None, own_id=340)
        fallen = self.host(nearby=[dict(soldier, id=333, hp=0, dead=True)])
        fallen['party'][0].update(hp=0, dead=True)
        for _ in range(5):
            self.witness.see(fallen, None, own_id=340)
        self.assertIn('Kaela fell during it.', self.fights()[1])
        self.assertNotIn('None of the party', self.fights()[1])

    def test_a_round_in_which_the_companion_is_attacked_is_theirs_too(self):
        self.witness.see(self.host(combat=[dict(actions=[dict(attacker=332, target=340)])]), None, own_id=340)
        self.assertIsNotNone(self.witness.fight)


class FightBridge(ListBridge):
    """The list tests' room, with the game's own word on whether a fight is on."""
    def __init__(self):
        super().__init__()
        self.fighting, self.followed = False, 0

    def observe(self):
        return dict(super().observe(), fighting=self.fighting)

    def follow(self):
        self.followed += 1


class InAFight(InPlay):
    def setUp(self):
        super().setUp()
        self.bridge = FightBridge()
        self.controller.bridge = self.bridge
        self.look()

    def test_while_a_fight_is_on_they_are_not_walked_after_their_partner(self):
        self.controller.intent = dict(FOLLOW)
        self.look()
        walked = self.bridge.followed
        self.assertGreater(walked, 0)
        self.bridge.fighting = True
        self.look(3)
        self.assertEqual(self.bridge.followed, walked)
        self.bridge.fighting = False
        self.look()
        self.assertGreater(self.bridge.followed, walked)                 # and they take it up again when it is over

    def test_a_list_they_were_carrying_out_ends_when_a_fight_begins_and_they_are_told(self):
        self.say('Open that footlocker, then come back to me.', use(LOCKER), FOLLOW)
        self.bridge.fighting = True
        self.look(2)
        self.assertIsNone(self.controller.step)
        self.assertIsNone(self.bridge.last_attempt)                      # and it is not reported again as a failed try
        self.assertEqual(len(self.told()), 1)
        self.assertIn('You broke off because a fight began.', self.told()[0])
        self.assertIn('take up following again', self.told()[0])         # what was left undone

    def fight_ends(self):
        self.controller._memory().append('fight', 'Fought two Sith soldiers at the bridge. All of them went down.', how='saw',
                                         module='end_m01aa')
        self.look()

    def test_a_fight_come_through_beside_their_partner_earns_trust(self):
        self.fight_ends()
        self.assertEqual(self.profile.snapshot()['bond']['trust'], 26)
        self.fight_ends()                                # another straight after: not twice in a few minutes
        self.assertEqual(self.profile.snapshot()['bond']['trust'], 26)

    def test_what_was_there_before_them_is_marked_at_the_first_look_however_busy_they_are(self):
        from concurrent.futures import Future
        from kotor_player2.controller import Controller
        fresh = Controller(self.temp.name, self.profile, bridge=self.bridge, client_factory=type(self.controller.client_factory('x')))
        try:
            fresh._set(mode='player2')
            fresh.record, fresh.witness = self.controller.record, self.controller.witness
            fresh.pending = (Future(), fresh.epoch, 'something they are still thinking over')
            fresh.last_observe = 0
            fresh.tick()
            self.assertEqual(fresh.fight_seen, 0)                       # no fight yet: the next one is theirs to judge
            self.assertIsNotNone(fresh.heard_seen)
        finally:
            fresh.pending = None
            for pool in (fresh.executor, fresh.early_executor, fresh.health_executor, fresh.memory_executor, fresh.life_executor):
                pool.shutdown(wait=True, cancel_futures=True)

    def test_time_in_the_game_reaches_their_trust_through_the_play_clock(self):
        self.controller.played_unsaved = TRUST_TIME_MINUTES * 60
        self.controller._play_clock(0, save=True)
        self.assertEqual(self.profile.snapshot()['bond']['trust'], 26)

    def test_a_run_of_kind_lines_stops_earning_regard(self):
        for number in range(5):
            self.controller._move_bond(dict(landed='warmed'), 'Kind line ' + str(number))
        self.assertEqual(self.profile.snapshot()['bond']['regard'], 50 + REGARD_HOUR_MOST)


if __name__ == '__main__':
    unittest.main()
