"""A job they have taken on (decided 2026-11-12: lists first, tasks after). A goal in their own words
and what they have done toward it, kept by code in their profile and shown in the panel. It is carried forward a
set of steps at a time: after each set they are told what came of it and set the next. It ends when they say it
is done, when a step fails, when their partner has them stop or gives a new order, when the area changes, and in
any case after a fixed number of sets. Whether a line means "stop" is never read from its words."""
import copy
import json
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402
from test_life import who  # noqa: E402
from test_plan import DOOR, FOLLOW, LOCKER, TRASK, WAIT, ListBridge, Planner, go, pick, use  # noqa: E402

from kotor_player2.controller import TASK_MARK, TASK_ROUNDS, Controller  # noqa: E402
from kotor_player2.persona import task_lines  # noqa: E402
from kotor_player2.player2 import DECISION_SCHEMA, Player2Client, decision_with_inner, take_task  # noqa: E402
from kotor_player2.profile import TASK_LENGTH, TASK_STEPS_KEPT, ProfileStore  # noqa: E402

PANEL = (Path(__file__).resolve().parents[1] / 'kotor_player2/ui.html').read_text(encoding='utf-8')
GOAL = 'search this room for anything useful'
KEEP = dict(kind='keep', target_id=None, skill=None)


def answer(intent, *then, task=None):
    return dict(reply='On it.', intent=intent, then=list(then), task=task, build=None, remember=[])


class TheShapeOfAJob(unittest.TestCase):
    def test_the_reply_may_name_a_job_in_their_own_words(self):
        self.assertEqual(DECISION_SCHEMA['properties']['task'], dict(type=['string', 'null'], maxLength=TASK_LENGTH))
        self.assertIn('task', DECISION_SCHEMA['required'])
        self.assertEqual(take_task(dict(task='  search  this room\n for anything useful ')), GOAL)
        self.assertEqual(len(take_task(dict(task='x' * 500))), TASK_LENGTH)
        for nothing in (dict(), dict(task=None), dict(task=''), dict(task='null'), dict(task='None.'), dict(task=7), dict(task=['a']), 'x'):
            self.assertIsNone(take_task(nothing), nothing)
        self.assertEqual(decision_with_inner(answer(use(LOCKER), task=GOAL))['task'], GOAL)
        self.assertIsNone(decision_with_inner(answer(use(LOCKER)))['task'])
        old = answer(use(LOCKER))
        del old['task']                                                      # an answer shaped as before there were jobs
        self.assertIsNone(decision_with_inner(old)['task'])

    def test_they_are_told_what_a_job_is_and_when_to_give_it_up(self):
        rules = Player2Client(GAME_ID)._decision_request(who(), 'Search the room.', dict(nearby=[]))[0][0]['content']
        self.assertIn('"task": a job you have taken on that will go on beyond the steps you can list now', rules)
        self.assertIn('While you are on it, give it again unchanged in every answer', rules)
        self.assertIn('Give null when you have no such job, when it is done, when you give it up, or when your partner tells you to stop.', rules)
        self.assertNotIn('THE JOB YOU HAVE TAKEN ON', rules)                 # nobody is on one here

    def test_while_it_lasts_it_is_in_front_of_them_with_what_they_have_done(self):
        self.assertEqual(task_lines(who()), '')
        self.assertEqual(task_lines(who(task=dict(goal=GOAL, module='end_m01aa', rounds=0, done=[]))),
                         'THE JOB YOU HAVE TAKEN ON\n"' + GOAL + '" You have only just begun. While you are still on it, give "task" '
                         'again exactly as it is here.')
        going = who(task=dict(goal=GOAL, module='end_m01aa', rounds=1, done=['went over to Footlocker', 'used Footlocker']))
        self.assertIn('So far you have: went over to Footlocker; used Footlocker.', task_lines(going))
        rules = Player2Client(GAME_ID)._decision_request(going, 'How is it going?', dict(nearby=[]))[0][0]['content']
        self.assertIn('THE JOB YOU HAVE TAKEN ON\n"' + GOAL + '"', rules)


class KeptInTheirProfile(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()
        self.addCleanup(self.temp.cleanup)
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.set_sheet(sheet())

    def test_it_is_kept_with_what_was_done_and_is_still_there_when_read_back(self):
        self.assertIsNone(self.profile.snapshot()['task'])
        self.assertEqual(self.profile.begin_task('  ' + GOAL + '  ', 'end_m01aa'), dict(goal=GOAL, module='end_m01aa', rounds=0, done=[]))
        self.assertEqual(self.profile.task_round(['went over to Footlocker', 'used Footlocker']), 1)
        again = ProfileStore(self.profile.path).snapshot()['task']
        self.assertEqual(again, dict(goal=GOAL, module='end_m01aa', rounds=1, done=['went over to Footlocker', 'used Footlocker']))
        for number in range(TASK_STEPS_KEPT + 3):
            self.profile.task_round(['step %d' % number])
        self.assertEqual(len(self.profile.snapshot()['task']['done']), TASK_STEPS_KEPT)       # the newest are kept

    def test_ending_it_gives_it_back_and_leaves_none(self):
        self.profile.begin_task(GOAL)
        self.assertEqual(self.profile.end_task()['goal'], GOAL)
        self.assertIsNone(self.profile.snapshot()['task'])
        self.assertIsNone(self.profile.end_task())
        self.assertEqual(self.profile.task_round(['x']), 0)                  # nothing to count toward

    def test_a_new_person_has_no_job_and_a_broken_one_is_dropped(self):
        self.profile.begin_task(GOAL)
        self.profile.set_sheet(sheet('Marn'))
        self.assertIsNone(self.profile.snapshot()['task'])
        data = json.loads(self.profile.path.read_text(encoding='utf-8'))
        data['task'] = 'search'
        self.profile.path.write_text(json.dumps(data), encoding='utf-8')
        self.assertIsNone(ProfileStore(self.profile.path).snapshot()['task'])

    def test_the_panel_shows_it(self):
        self.assertIn("if(p.task)L.push('','Their job: \"'+p.task.goal+'\"'", PANEL)


class Worker(Planner):
    """The list tests' stand-in, with answers of its own to what the world tells them (the sets of steps)."""
    rounds = []

    def decide(self, profile, message, context, memory=None):
        if message.startswith('[What happened') and Worker.rounds:
            Planner.heard.append(message)
            return copy.deepcopy(Worker.rounds.pop(0))
        return super().decide(profile, message, context, memory)


class InPlay(unittest.TestCase):
    def setUp(self):
        Planner.next_answer, Planner.heard, Worker.rounds = None, [], []
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword', 'reads_you': 'words'})
        self.profile.set_sheet(sheet())
        self.profile.mark_introduced()
        self.profile.set_nature(dict(temperament='steady', why=''))
        self.bridge = ListBridge()
        self.controller = Controller(self.temp.name, self.profile, bridge=self.bridge, client_factory=Worker)
        self.controller._set(mode='player2')
        self.controller.chance = lambda: 0.99
        self.controller.last_life = float('inf')
        self.look()

    def tearDown(self):
        for pool in (self.controller.executor, self.controller.early_executor, self.controller.health_executor,
                     self.controller.memory_executor, self.controller.life_executor):
            pool.shutdown(wait=True, cancel_futures=True)
        self.controller.close_memory()
        self.temp.cleanup()

    look = __import__('test_build').TheirBuildInTheRunningCompanion.run_for

    def say(self, line, intent, *then, task=None):
        Planner.next_answer = answer(intent, *then, task=task)
        self.controller._chat(line)
        deadline = time.monotonic() + 5
        while self.controller.pending and time.monotonic() < deadline:
            self.controller._finish()
            time.sleep(0.01)

    def at(self, thing):
        """They get to it, and time goes by, until the set of steps in hand is over and they have been told of it
        (and have answered: the next set, if they set one, has then only just begun)."""
        before = len(self.told())
        self.bridge.own = [thing['pos'][0] - 1, thing['pos'][1], 0]
        for _ in range(8):
            if len(self.told()) > before:
                break
            if self.controller.step:
                self.controller.step['since'] -= 5
            if self.bridge.last_attempt:
                self.bridge.last_attempt['since'] -= 5
            self.look()

    def told(self):
        return [line for line in Planner.heard if line.startswith('[What happened')]

    def job(self):
        return self.profile.snapshot()['task']

    def noted(self):
        return [e['text'] for e in self.controller._memory().select(kinds=('noted',), newest_first=False)]

    def begin(self):
        self.say('Search this room for anything useful.', go(LOCKER), use(LOCKER), task=GOAL)
        self.assertEqual(self.job(), dict(goal=GOAL, module='end_m01aa', rounds=0, done=[]))

    def test_a_job_is_kept_shown_and_carried_forward_a_set_of_steps_at_a_time(self):
        self.begin()
        self.assertIn('Dessa took on a job: "' + GOAL + '".', self.noted())
        self.assertEqual(self.controller.snapshot()['profile']['task']['goal'], GOAL)          # the panel has it
        Worker.rounds = [answer(go(DOOR), task=GOAL), answer(KEEP)]            # the door is well away from the footlocker
        self.at(LOCKER)
        self.look(4)
        self.assertEqual(self.bridge.sent[:2], [go(LOCKER), use(LOCKER)])
        first = self.told()[0]
        self.assertIn('You went over to Footlocker. Then you used Footlocker. ' + TASK_MARK + ' "' + GOAL + '". If there is more to do '
                      'toward it, set the next steps now and give "task" again; if it is done, or cannot be done, say so and give '
                      '"task": null. Tell your partner in a few words how it stands.', first)
        self.assertNotIn('Do not try again', first)
        self.assertEqual(self.bridge.sent, [go(LOCKER), use(LOCKER), go(DOOR)])               # the next set, set by them
        self.assertEqual(self.job()['done'], ['went over to Footlocker', 'used Footlocker'])
        self.at(DOOR)
        self.look(4)
        self.assertEqual(len(self.told()), 2)
        self.assertIsNone(self.job())                                         # told how it went, they said it was done
        self.assertTrue(any('It ended: they said it was done.' in text for text in self.noted()))
        self.look(3)
        self.assertEqual(len(self.told()), 2)                                 # and nothing more is asked of them

    def test_a_step_that_fails_ends_the_job_and_they_are_told_so(self):
        self.say('Get every lock on this deck open.', pick(DOOR), task='open every lock on this deck')
        self.assertIsNotNone(self.controller.step)                            # a job runs even a single step as a list
        self.controller.step['since'] -= 60
        self.bridge.last_attempt['since'] -= 60
        self.look(3)
        self.assertIn('It did not work: it is still locked. That ends the job you had taken on ("open every lock on this deck").', self.told()[0])
        self.assertIn('Do not try again unless they ask.', self.told()[0])
        self.assertIsNone(self.job())
        self.assertTrue(any('It ended: a step failed.' in text for text in self.noted()))

    def test_it_never_runs_for_ever(self):
        self.begin()
        Worker.rounds = [answer(go(TRASK if number % 2 == 0 else LOCKER), task=GOAL) for number in range(TASK_ROUNDS + 3)]
        for number in range(TASK_ROUNDS):
            self.at(LOCKER if number % 2 == 0 else TRASK)
            self.look(4)
        self.assertEqual(len(self.told()), TASK_ROUNDS)
        self.assertIn('You have been at your job ("' + GOAL + '") a good while now: leave it there.', self.told()[-1])
        self.assertNotIn(TASK_MARK, self.told()[-1])
        self.assertIsNone(self.job())
        self.assertTrue(any('It ended: it had gone on long enough.' in text for text in self.noted()))

    def test_told_to_stop_they_give_it_up_and_the_steps_still_to_come_are_dropped(self):
        self.begin()
        self.say('Stop. Leave it.', WAIT)                                     # their answer gives no job any more
        self.assertIsNone(self.job())
        self.assertEqual((self.controller.plan, self.controller.step), ([], None))
        self.assertTrue(any('It ended: their partner had them stop.' in text for text in self.noted()))
        self.at(LOCKER)
        self.look(3)
        self.assertEqual((self.bridge.sent, self.told()), ([go(LOCKER), WAIT], []))

    def test_told_to_stop_just_as_a_set_of_steps_ended_they_are_not_asked_for_the_next(self):
        # Seen in a hidden game: the set had ended and its report was waiting to be put to them when the player said
        # stop. The report then asked for the next steps of the job just given up, and they went on with it.
        self.begin()
        self.bridge.own = [LOCKER['pos'][0] - 1, 0, 0]
        for _ in range(8):                                                    # the set of steps runs to its end...
            if self.controller.step is None:
                break
            self.controller.step['since'] -= 5
            self.controller.last_observe = 0
            self.controller._hold(self.bridge.observe(), time.monotonic())
            self.controller._plan_tick(self.bridge.observe(), time.monotonic())
        self.assertIn(TASK_MARK, self.controller.attempt_line)                # ...and its report is waiting
        self.say('Stop. Leave it.', WAIT)
        self.assertIsNone(self.controller.attempt_line)
        self.look(4)
        self.assertEqual(self.told(), [])                                     # they are never asked for more
        self.assertEqual(self.bridge.sent[-1], WAIT)
        self.assertIsNone(self.job())

    def test_a_new_order_takes_its_place(self):
        self.begin()
        self.say('Forget that. Go to Trask.', go(TRASK))
        self.assertIsNone(self.job())
        self.assertTrue(any('It ended: their partner gave a new order.' in text for text in self.noted()))
        self.say('Now check every door on this deck.', go(DOOR), task='check every door on this deck')
        self.assertEqual(self.job()['goal'], 'check every door on this deck')

    def test_plain_talk_does_not_end_it_whether_or_not_they_name_it_again(self):
        self.begin()
        self.say('How are you holding up?', KEEP)                             # they forgot to give it again
        self.assertEqual(self.job()['goal'], GOAL)
        self.say('Anything yet?', KEEP, task=GOAL)
        self.assertEqual(self.job()['goal'], GOAL)
        self.assertEqual(self.controller.plan, [use(LOCKER)])                 # and the steps go on

    def test_told_how_it_went_a_reply_that_sets_no_step_ends_it(self):
        self.begin()
        Worker.rounds = [answer(KEEP, task=GOAL)]                             # "still on it", but nothing to do next
        self.at(LOCKER)
        self.look(4)
        self.assertIsNone(self.job())
        self.assertTrue(any('It ended: they set no further step.' in text for text in self.noted()))

    def test_leaving_the_area_ends_it(self):
        self.begin()
        self.bridge.module = 'end_m01ab'
        self.look(2)
        self.assertIsNone(self.job())
        self.assertEqual((self.controller.plan, self.controller.step), ([], None))
        self.assertTrue(any('It ended: they left the area.' in text for text in self.noted()))
        self.assertEqual(self.told(), [])

    def test_player2_off_ends_it_and_a_job_in_hand_is_taken_up_again_after_a_restart(self):
        self.begin()
        again = Controller(self.temp.name, self.profile, bridge=ListBridge(), client_factory=Worker)
        try:
            self.assertEqual(again.task['goal'], GOAL)                        # the profile had it
        finally:
            for pool in (again.executor, again.early_executor, again.health_executor, again.memory_executor, again.life_executor):
                pool.shutdown(wait=True, cancel_futures=True)
            again.close_memory()
        self.controller._handle('mode', 'off')
        self.assertIsNone(self.job())
        self.assertTrue(any('It ended: Player2 was turned off.' in text for text in self.noted()))

    def test_a_job_needs_something_safe_to_begin_with(self):
        self.say('Kill everything on this deck.', dict(kind='attack', target_id=TRASK['id'], skill=None), task='kill everything on this deck')
        self.assertIsNone(self.job())                                         # nothing violent is carried forward unattended
        self.assertEqual(self.told(), [])

    def test_a_job_named_with_no_step_is_taken_on_and_they_are_asked_for_its_first_steps(self):
        # Seen on the free model: "I'll keep moving between the footlocker and Trask", the job named, and no step.
        Worker.rounds = [answer(go(LOCKER), use(LOCKER), task=GOAL)]
        self.say('Search this room for anything useful.', KEEP, task=GOAL)
        self.assertEqual(self.job()['goal'], GOAL)
        self.assertEqual(self.bridge.sent, [])
        self.look(3)
        self.assertEqual(len(self.told()), 1)
        self.assertIn('You have taken on a job and not yet begun it. ' + TASK_MARK + ' "' + GOAL + '". Set its first steps now: an intent '
                      'other than keep, on something listed under "nearby"', self.told()[0])
        self.assertIn('Tell your partner in a few words what you are starting with.', self.told()[0])
        self.assertEqual(self.bridge.sent, [go(LOCKER)])                      # the steps they then set are carried out
        self.assertEqual(self.controller.plan, [use(LOCKER)])
        self.assertEqual(self.job()['goal'], GOAL)

    def test_asked_for_its_first_steps_and_setting_none_they_have_no_job(self):
        Worker.rounds = [answer(KEEP, task=GOAL)]
        self.say('Search this room for anything useful.', KEEP, task=GOAL)
        self.look(3)
        self.assertIsNone(self.job())
        self.assertEqual(self.bridge.sent, [])
        self.assertTrue(any('It ended: they set no further step.' in text for text in self.noted()))


if __name__ == '__main__':
    unittest.main()
