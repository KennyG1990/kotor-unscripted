"""Several actions in one reply (decided 2026-11-12). Up to three, carried out one at a time in the
order they gave; only safe ones (an attack is always a single action); if one fails the rest are dropped and
they are told what happened. They may refuse or reorder: the list is theirs. And what they can see: people within
a few paces, doors and things that can be used somewhat further, so that "go and open that door" has a door."""
import copy
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_build import Bridge, Mind  # noqa: E402
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402
from test_doing import Port  # noqa: E402
from test_life import who  # noqa: E402

from kotor_player2.controller import PLAN_REACH, PLAN_REACH_SOMEONE, PLAN_STEP_SECONDS, Controller  # noqa: E402
from kotor_player2.engine import SEE_NEAR, SEE_THINGS, GameBridge  # noqa: E402
from kotor_player2.player2 import (DECISION_SCHEMA, SAFE_KINDS, THEN_MOST, Player2Client, decision_with_inner,  # noqa: E402
                                   shape_note, take_then)
from kotor_player2.profile import ProfileStore  # noqa: E402

LOCKER = dict(id=85, name='Footlocker', tag='end_locker01', type='placeable', pos=[6, 0, 0], locked=False, open=False)
DOOR = dict(id=74, name='Metal Door', tag='end_door01', type='door', pos=[20, 0, 0], locked=True, open=False)
TRASK = dict(id=7, name='Trask', tag='end_trask', type='creature', pos=[4, 3, 0])
FOLLOW = dict(kind='follow', target_id=None, skill=None)
WAIT = dict(kind='wait', target_id=None, skill=None)


def use(thing):
    return dict(kind='interact', target_id=thing['id'], skill=None)


def pick(thing):
    return dict(kind='use_skill', target_id=thing['id'], skill='security')


def go(thing):
    return dict(kind='approach', target_id=thing['id'], skill=None)


def answer(intent, *then):
    return dict(reply='On it.', intent=intent, then=list(then), build=None, remember=[])


class TheShapeOfAList(unittest.TestCase):
    def test_the_reply_may_carry_two_more_steps_and_only_safe_ones(self):
        then = DECISION_SCHEMA['properties']['then']
        self.assertEqual((then['maxItems'], THEN_MOST), (2, 2))
        self.assertEqual(then['items']['properties']['kind']['enum'], list(SAFE_KINDS))
        self.assertEqual(SAFE_KINDS, ('follow', 'wait', 'approach', 'interact', 'use_skill', 'use_item', 'use_power',
                                      'stealth', 'upgrade', 'shop', 'hand_back'))
        self.assertNotIn('attack', SAFE_KINDS)
        self.assertIn('then', DECISION_SCHEMA['required'])
        self.assertIn('"then": list of {"kind": one of "follow", "wait", "approach", "interact", "use_skill", '
                      '"use_item", "use_power", "stealth", "upgrade", "shop", "hand_back"', shape_note(DECISION_SCHEMA))

    def test_they_are_told_how_a_list_works_and_that_it_is_theirs(self):
        rules = Player2Client(GAME_ID)._decision_request(who(), 'Open that locker, then come back.', dict(nearby=[]))[0][0]['content']
        self.assertIn('"then": when what you mean to do takes more than one step, the steps after the first, at most two', rules)
        self.assertIn('an attack is always a single intent with nothing after it', rules)
        self.assertIn('if one fails the rest are dropped and you are told', rules)
        self.assertIn('you may refuse, do in part or do in another order, as with any request: say which', rules)
        self.assertIn('doors and things that can be used somewhat further', rules)
        # Seen in a hidden game: ordered about while a scene had taken their body out of the world, they said "On my
        # way" and nothing could be sent.
        self.assertIn('When "connected" or "actions_allowed" under OBSERVED NOW is false, you cannot act at this moment', rules)
        self.assertIn('say that you cannot just now, as someone there would, instead of promising, and use keep', rules)

    def test_the_steps_are_tidied_and_the_first_unusable_one_ends_the_list(self):
        self.assertEqual(take_then(dict(then=[dict(kind='interact', target_id=85, skill='security'), dict(kind='follow', target_id=9, skill=None)])),
                         [use(LOCKER), FOLLOW])                                            # fields a step does not use are dropped
        self.assertEqual(take_then(dict(then=[use(LOCKER), FOLLOW, WAIT])), [use(LOCKER), FOLLOW])      # two at most
        for bad in (dict(kind='attack', target_id=7, skill=None), dict(kind='interact', target_id=None, skill=None),
                    dict(kind='use_skill', target_id=74, skill='lockpicking'), dict(kind='level_up', target_id=None, skill=None),
                    dict(kind='keep', target_id=None, skill=None), 'follow', None):
            self.assertEqual(take_then(dict(then=[use(LOCKER), bad, FOLLOW])), [use(LOCKER)], bad)   # nothing is done out of its order
        for nothing in (dict(), dict(then=None), dict(then='follow'), dict(then=[]), 'x'):
            self.assertEqual(take_then(nothing), [])

    def test_an_attack_heads_no_list_and_a_bad_list_never_costs_the_reply(self):
        attack = dict(kind='attack', target_id=7, skill=None)
        self.assertEqual(decision_with_inner(answer(attack, FOLLOW))['then'], [])
        self.assertEqual(decision_with_inner(answer(dict(kind='keep', target_id=None, skill=None), FOLLOW))['then'], [])
        got = decision_with_inner(dict(answer(use(LOCKER)), then='nonsense'))
        self.assertEqual((got['reply'], got['intent'], got['then']), ('On it.', use(LOCKER), []))
        self.assertEqual(decision_with_inner(answer(use(LOCKER), FOLLOW))['then'], [FOLLOW])
        old = answer(use(LOCKER))
        del old['then']                                                                   # an answer shaped as before lists were
        self.assertEqual(decision_with_inner(old)['then'], [])


class WhatTheySee(unittest.TestCase):
    def bridge(self, things):
        temp = temp_dir()
        self.addCleanup(temp.cleanup)
        bridge = object.__new__(GameBridge)
        bridge.profile = ProfileStore(Path(temp.name) / 'profile.json')
        bridge.host = Port(dict(
            dumpstate=dict(screen='in_game', leader=2, nearby=things, party=[dict(id=2, name='Host', tag='player', pos=[0, 0, 0])]),
            companionstate=dict(playedSeconds=120, module='end_m01aa')))
        bridge.guest = Port(dict(netstatus=dict(module='end_m01aa', sheet=dict(levelUp=False)),
                                 coopdump=dict(controlled=340, objects=[dict(id=340, name='Dessa', pos=[0, 0, 0], hp=9, maxhp=9)])))
        return bridge

    def test_people_within_a_few_paces_doors_and_things_further_nearest_first_and_never_the_games_markers(self):
        def at(far, **more):
            return dict(dict(id=int(far * 10), name='x', tag='x', type='creature', pos=[far, 0, 0]), **more)
        seen = self.bridge([
            at(29, type='door', name='Far Door'), at(17, name='Near Guard'), at(19, name='Far Guard'),
            at(31, type='door', name='Farther Door'), at(25, type='placeable', name='Crate'), at(1, type='waypoint'),
            at(2, type='trigger'), dict(id=340, name='Dessa', tag='coop_guest_1', type='creature', pos=[0, 0, 0]),
            at(3, type='placeable', name='Footlocker')]).observe()['nearby']
        self.assertEqual([(thing['name'], thing['dist']) for thing in seen],
                         [('Footlocker', 3.0), ('Near Guard', 17.0), ('Crate', 25.0), ('Far Door', 29.0)])
        self.assertEqual((SEE_NEAR, SEE_THINGS), (18, 30))

    def test_how_far_off_a_thing_was_is_kept_with_the_attempt_on_it(self):
        bridge = self.bridge([dict(DOOR, locked=False)])
        bridge.guest.replies['coopuse'] = ['coop use_object seq=5 actor=340 target=74']
        bridge.guest.answers['coopresult'] = dict(pending=False, accepted=True, reason='none')
        bridge.intent(use(DOOR))
        self.assertEqual((bridge.last_attempt['far'], bridge.last_attempt['type']), (20.0, 'door'))


class ListBridge(Bridge):
    """The build tests' companion, in a room with a footlocker, a locked door and Trask, able to act."""
    def __init__(self):
        super().__init__()
        self.waiting, self.gear_tick = [], None
        self.own, self.things, self.sent, self.last_attempt, self.allowed = [0, 0, 0], [dict(LOCKER), dict(DOOR), dict(TRASK)], [], None, True
        self.away, self.module = False, 'end_m01aa'

    def observe(self):
        if self.away:   # as the engine reports it during a scene: their body is not in the world, nothing is around them
            return dict(super().observe(), connected=False, actions_allowed=False, own=None, nearby=[])
        nearby = [dict(thing, dist=round(((thing['pos'][0] - self.own[0]) ** 2 + (thing['pos'][1] - self.own[1]) ** 2) ** 0.5, 1))
                  for thing in self.things]
        return dict(super().observe(), actions_allowed=self.allowed, own=dict(id=340, pos=list(self.own)), nearby=nearby,
                    module=self.module)

    def intent(self, intent):
        target = next((thing for thing in self.observe()['nearby'] if thing['id'] == intent.get('target_id')), None)
        if intent['kind'] in ('approach', 'interact', 'use_skill') and not target:
            raise ValueError('Target is absent from the current nearby observation or is dead.')
        self.sent.append(dict(intent))
        if intent['kind'] in ('interact', 'use_skill'):
            self.last_attempt = dict(kind=intent['kind'], skill=intent.get('skill'), id=target['id'], name=target['name'],
                                     locked=target.get('locked'), open=target.get('open'), since=time.monotonic(),
                                     type=target['type'], far=target['dist'])
            return 'The game accepted it; what comes of it is still to be seen.'
        return 'Queued.'

    def leave(self):
        self.guest = None
        return True


class Planner(Mind):
    """Stands in for Player2: answers the player's line with the intent and the steps the test set, and anything
    the world tells them with a word and no action."""
    next_answer, heard = None, []

    def decide(self, profile, message, context, memory=None):
        Planner.heard.append(message)
        if message.startswith('[') or Planner.next_answer is None:
            return dict(reply='Right.', intent=dict(kind='keep', target_id=None, skill=None), build=None, remember=[])
        return copy.deepcopy(Planner.next_answer)


class InPlay(unittest.TestCase):
    def setUp(self):
        Planner.next_answer, Planner.heard = None, []
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword', 'reads_you': 'words'})
        self.profile.set_sheet(sheet())
        self.profile.mark_introduced()
        self.profile.set_nature(dict(temperament='steady', why=''))
        self.bridge = ListBridge()
        self.controller = Controller(self.temp.name, self.profile, bridge=self.bridge, client_factory=Planner)
        self.controller._set(mode='player2')
        self.controller.chance = lambda: 0.99          # they do not start talking in these tests
        self.controller.last_life = float('inf')       # and their life is not being written
        self.look()

    def tearDown(self):
        for pool in (self.controller.executor, self.controller.early_executor, self.controller.health_executor,
                     self.controller.memory_executor, self.controller.life_executor):
            pool.shutdown(wait=True, cancel_futures=True)
        self.controller.close_memory()
        self.temp.cleanup()

    look = __import__('test_build').TheirBuildInTheRunningCompanion.run_for

    def say(self, line, intent, *then):
        Planner.next_answer = answer(intent, *then)
        self.controller._chat(line)
        deadline = time.monotonic() + 5
        while self.controller.pending and time.monotonic() < deadline:
            self.controller._finish()
            time.sleep(0.01)

    def later(self, seconds):
        """That much time has gone by since the step being carried out, and the attempt in it, began."""
        if self.controller.step:
            self.controller.step['since'] -= seconds
        if self.bridge.last_attempt:
            self.bridge.last_attempt['since'] -= seconds

    def told(self):
        return [line for line in Planner.heard if line.startswith('[What happened')]

    def noted(self):
        return [e['text'] for e in self.controller._memory().select(kinds=('noted',), newest_first=False)]

    def test_the_steps_are_carried_out_one_at_a_time_in_their_order_and_they_are_told_once_at_the_end(self):
        self.say('Open that footlocker, then come back to me.', use(LOCKER), FOLLOW)
        self.assertEqual(self.bridge.sent, [use(LOCKER)])                       # the first at once, the second waits
        self.assertIn('Then: take up following again.', self.controller.snapshot()['last_action'])
        self.look(2)
        self.assertEqual(self.bridge.sent, [use(LOCKER)])                       # they have not reached it yet
        self.bridge.own = [5, 0, 0]
        self.later(4)
        self.look()
        self.assertEqual(self.bridge.sent, [use(LOCKER), FOLLOW])               # reached and used: the next step is sent
        self.assertEqual(self.controller.intent, FOLLOW)
        self.assertEqual(self.told(), [])                                       # nothing is said between the steps
        self.look(2)
        self.assertEqual(len(self.told()), 1)
        self.assertIn('You used Footlocker. Then you took up following again.', self.told()[0])
        self.assertNotIn('undone', self.told()[0])
        self.assertIn('Tell your partner what happened in a few words, as it was.', self.told()[0])
        self.assertIsNone(self.controller.step)
        self.look(2)
        self.assertEqual((len(self.told()), self.bridge.sent), (1, [use(LOCKER), FOLLOW]))   # told once, nothing sent twice

    def test_a_step_that_fails_drops_the_rest_and_they_are_told_what_was_left_undone(self):
        self.say('Pick that lock, open the footlocker and come back.', pick(DOOR), use(LOCKER), FOLLOW)
        self.later(PLAN_STEP_SECONDS + DOOR['pos'][0] + 1)                      # the lock has had its time and held
        self.look(3)
        self.assertEqual(self.bridge.sent, [pick(DOOR)])                        # neither of the others was ever sent
        self.assertEqual(len(self.told()), 1)
        self.assertIn('You tried Security on Metal Door. It did not work: it is still locked. So you left the rest undone: '
                      'use Footlocker; then take up following again.', self.told()[0])
        self.assertTrue(any('Left undone: use Footlocker; then take up following again.' in text for text in self.noted()))
        self.assertEqual((self.controller.plan, self.controller.step), ([], None))

    def test_a_step_the_game_refuses_fails_with_the_games_reason(self):
        self.say('Open the footlocker, then wait.', use(LOCKER), WAIT)
        self.bridge.last_attempt['refused'] = 'target_too_far'
        self.look(3)
        self.assertEqual(self.bridge.sent, [use(LOCKER)])
        self.assertIn('It could not be done: it was out of your reach. So you left the rest undone: stay put.', self.told()[0])

    def test_a_door_they_went_to_open_that_stays_shut_is_a_failure(self):
        self.bridge.things[1]['locked'] = False
        self.say('Open that door and come back.', use(DOOR), FOLLOW)
        self.later(PLAN_STEP_SECONDS + 5)
        self.look()
        self.assertEqual(self.told(), [])                                       # twenty paces off: it has more time than that
        self.later(20)
        self.look(3)
        self.assertEqual(self.bridge.sent, [use(DOOR)])
        self.assertIn('Nothing came of it that can be seen. So you left the rest undone: take up following again.', self.told()[0])

    def test_a_door_that_opens_lets_the_list_go_on(self):
        self.bridge.things[1]['locked'] = False
        self.say('Open that door and come back.', use(DOOR), FOLLOW)
        self.bridge.things[1]['open'] = True
        self.look(4)
        self.assertEqual(self.bridge.sent, [use(DOOR), FOLLOW])
        self.assertIn('You tried to use Metal Door. It is open now. Then you took up following again.', self.told()[0])

    def test_going_over_to_someone_is_done_when_they_are_there_and_fails_when_they_never_get_there(self):
        self.say('Go to Trask, then wait there.', go(TRASK), WAIT)
        self.look(2)
        self.assertEqual(self.bridge.sent, [go(TRASK)])
        self.bridge.own = [4, 3 - PLAN_REACH_SOMEONE - 0.2, 0]
        self.look(2)
        self.assertEqual(self.bridge.sent, [go(TRASK)])                         # not there yet
        self.bridge.own = [4, 3 - PLAN_REACH_SOMEONE + 0.1, 0]                  # a person is not walked into: this is there
        self.assertGreater(PLAN_REACH_SOMEONE, PLAN_REACH)
        self.look(3)
        self.assertEqual(self.bridge.sent, [go(TRASK), WAIT])
        self.assertIn('You went over to Trask. Then you stayed put.', self.told()[0])
        Planner.heard = []
        self.bridge.own = [0, 0, 0]
        self.say('Go to Trask, then come back.', go(TRASK), FOLLOW)
        self.later(PLAN_STEP_SECONDS + 6)
        self.look(3)
        self.assertEqual(self.bridge.sent[-1], go(TRASK))
        self.assertIn('You did not reach Trask. So you left the rest undone: take up following again.', self.told()[0])

    def test_someone_who_walks_out_of_what_they_see_is_still_gone_over_to_while_the_game_lists_them(self):
        # Seen in a hidden game: Trask stood at the edge of what the companion sees, and "go over to Trask" was
        # given up at once as "lost sight of it on the way".
        self.bridge.where = lambda target_id: dict(TRASK, pos=[25, 0, 0]) if target_id == TRASK['id'] else None
        self.say('Go to Trask, then wait there.', go(TRASK), WAIT)
        self.bridge.things = [dict(LOCKER)]                                     # he is no longer among what they see
        self.look(2)
        self.assertEqual((self.bridge.sent, self.told()), ([go(TRASK)], []))    # still on their way
        self.bridge.own = [24, 0, 0]
        self.look(3)
        self.assertEqual(self.bridge.sent, [go(TRASK), WAIT])
        self.assertIn('You went over to Trask. Then you stayed put.', self.told()[0])

    def test_a_step_whose_target_is_gone_when_its_turn_comes_ends_the_list(self):
        self.say('Go to Trask, then open the footlocker.', go(TRASK), use(LOCKER))
        self.bridge.own = [4, 2, 0]
        self.bridge.things = [dict(TRASK)]                                      # the footlocker is no longer in sight
        self.look(3)
        self.assertEqual(self.bridge.sent, [go(TRASK)])
        self.assertIn('You went over to Trask. Then you could not use it: Target is absent', self.told()[0])

    def test_the_next_step_waits_while_the_game_is_paused_or_in_a_conversation(self):
        self.say('Go to Trask, then wait.', go(TRASK), WAIT)
        self.bridge.own, self.bridge.allowed = [4, 2, 0], False
        self.look(3)
        self.assertEqual(self.bridge.sent, [go(TRASK)])
        self.bridge.allowed = True
        self.look(2)
        self.assertEqual(self.bridge.sent, [go(TRASK), WAIT])

    def test_while_their_body_is_out_of_the_world_nothing_is_judged_and_the_wait_is_not_counted(self):
        # Seen in a hidden game: a conversation began, the game took their body away for some seconds, nothing was
        # listed around them, and the list gave up ("lost sight of it", "nothing came of it").
        self.say('Pick that lock, then come back.', pick(DOOR), FOLLOW)
        self.bridge.away = True                                                 # a scene: no body, nothing around them
        began = self.controller.step['since']
        self.look()
        self.controller.held_at -= 60                                           # a minute of it goes by
        self.look()
        self.assertEqual((self.told(), self.bridge.sent), ([], [pick(DOOR)]))   # nothing given up, nothing told
        self.assertGreaterEqual(self.controller.step['since'], began + 60)      # and the minute is not held against the step
        self.assertGreaterEqual(self.bridge.last_attempt['since'], began + 59)
        self.bridge.away = False
        self.bridge.things[1]['locked'] = False                                 # back in the world, and the lock gave
        self.look(4)
        self.assertEqual(self.bridge.sent, [pick(DOOR), FOLLOW])
        self.assertIn('You tried Security on Metal Door. It worked: it is unlocked now. Then you took up following again.', self.told()[0])

    def test_a_single_attempt_is_not_judged_while_their_body_is_away_either(self):
        self.say('Pick that lock.', pick(DOOR))
        self.bridge.away = True
        self.look()
        self.controller.held_at -= 60
        self.look(2)
        self.assertEqual(self.told(), [])
        self.bridge.away = False
        self.look(2)
        self.assertEqual(self.told(), [])                                       # still within its time: the minute did not count

    def test_a_new_action_takes_the_place_of_the_list_and_plain_talk_leaves_it_running(self):
        self.say('Go to Trask, then open the footlocker.', go(TRASK), use(LOCKER))
        self.say('How are you holding up?', dict(kind='keep', target_id=None, skill=None))
        self.assertEqual(self.controller.plan, [use(LOCKER)])                   # talk alone does not stop what they are doing
        self.say('Never mind. Stay here.', WAIT)
        self.assertEqual((self.controller.plan, self.controller.step), ([], None))
        self.bridge.own = [4, 2, 0]
        self.look(3)
        self.assertEqual(self.bridge.sent, [go(TRASK), WAIT])                   # the footlocker was never touched
        self.assertEqual(self.told(), [])                                       # and there is nothing to report of the old list

    def test_a_new_action_given_just_as_a_list_ended_is_not_followed_by_a_report_of_the_list(self):
        self.say('Go to Trask, then wait.', go(TRASK), WAIT)
        self.bridge.own = [4, 2, 0]
        for _ in range(4):
            self.controller._plan_tick(self.bridge.observe(), time.monotonic())
        self.assertIn('You went over to Trask. Then you stayed put.', self.controller.attempt_line)   # waiting to be told
        self.say('Come here.', FOLLOW)
        self.look(3)
        self.assertEqual(self.told(), [])
        self.say('Pick that lock.', pick(DOOR))                               # what a single attempt comes to is still told
        self.later(PLAN_STEP_SECONDS + DOOR['pos'][0] + 1)
        self.look(3)
        self.assertEqual(len(self.told()), 1)

    def test_player2_off_drops_the_list(self):
        self.say('Go to Trask, then open the footlocker.', go(TRASK), use(LOCKER))
        self.controller._handle('mode', 'off')
        self.assertEqual((self.controller.plan, self.controller.step), ([], None))

    def test_a_single_action_is_told_by_itself_as_before(self):
        self.say('Pick that lock.', pick(DOOR))
        self.assertIsNone(self.controller.step)
        self.later(PLAN_STEP_SECONDS + DOOR['pos'][0] + 1)
        self.look(3)
        self.assertIn('You tried Security on Metal Door. It did not work: it is still locked.', self.told()[0])
        self.assertNotIn('undone', self.told()[0])


if __name__ == '__main__':
    unittest.main()
