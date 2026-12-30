"""Making the companion in the game (2026-11-14): how the Player2 companion is generated is picked in the game, through
its own UI. A few questions on the game's own conversation screen
before they exist; any of them, and all that follow, may be left to chance; then they are written and walk in."""
import base64
import json
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402

from kotor_player2 import talk  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.persona import resolve_creation  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402


class TheQuestions(unittest.TestCase):
    def test_each_is_a_few_choices_a_way_to_leave_it_to_chance_and_a_way_out(self):
        spec, rows = talk.creation_exchange(0, 'player')
        self.assertEqual(spec['line'], '(Someone is about to join you. Who are they?)')
        self.assertEqual([o['label'] for o in spec['options']], ['A woman.', 'A man.', talk.SURPRISE, 'Not now.'])
        self.assertEqual(rows, [dict(kind='choose', key='gender', value='female'), dict(kind='choose', key='gender', value='male'),
                                dict(kind='surprise'), dict(kind='leave')])
        for step in range(len(talk.CREATION)):
            self.assertLessEqual(len(talk.creation_exchange(step)[0]['options']), 8)   # the most the game's screen takes

    def test_one_left_to_say_for_themselves_how_they_take_things_is_not_asked_the_rest_of_it(self):
        self.assertEqual(talk.creation_next(0, dict(gender='male')), 1)
        self.assertEqual(talk.creation_next(3, dict(moved='own')), None)
        self.assertEqual(talk.creation_next(3, dict(moved='easily')), 4)
        self.assertEqual(talk.creation_next(4, dict(moved='easily', holds='lets_go')), None)

    def test_what_they_fight_with_is_asked_and_may_be_left_to_them(self):
        key, question, choices = talk.CREATION[2]
        self.assertEqual((key, question), ('arms', 'What do they fight with?'))
        self.assertEqual(talk.creation_choices(dict(arms='rifle'))['arms'], 'rifle')
        self.assertNotIn('arms', talk.creation_choices(dict(arms='own')))           # theirs to say, from their own life
        self.assertNotIn('arms', talk.creation_choices({}))

    def test_what_was_picked_is_what_is_made_and_the_rest_is_left_to_chance(self):
        self.assertEqual(talk.creation_choices({}), dict(gender='random', class_name='random', temperament='own'))
        picked = dict(gender='female', class_name='soldier', moved='easily', holds='lets_go')
        self.assertEqual(talk.creation_choices(picked), dict(gender='female', class_name='soldier', temperament='hot_tempered'))
        seed = resolve_creation(talk.creation_choices(picked))
        self.assertEqual((seed['gender'], seed['class_name'], seed['temperament']), ('female', 'soldier', 'hot_tempered'))
        self.assertEqual(talk.creation_choices(dict(moved='rarely'))['temperament'], 'own')   # half an answer is theirs to finish


class Screen:
    """A game in play with the player alone in it, and the conversation screen."""
    def __init__(self):
        self.host, self.guest, self.in_play = object(), None, True
        self.opened, self.owners, self.closed, self.state = [], [], 0, dict(running=False, node='none', option=-1, opened=0)

    def player_in_play(self):
        return 2 if self.in_play else None

    def talk_open_with(self, owner, word):
        self.owners.append(owner)
        self.opened.append(json.loads(base64.b64decode(word).decode('utf-8')))
        self.state = dict(running=True, node='line', option=-1, opened=len(self.opened))
        return dict(self.state)

    def talk_state(self):
        return dict(self.state)

    def talk_close(self):
        self.closed += 1

    def pick(self, row):
        self.state = dict(self.state, node='said', option=row)

    def ready(self):
        return False

    def close(self):
        pass


class Writer:
    seeds, fail = [], None

    def __init__(self, game_id):
        pass

    def create_sheet(self, seed):
        Writer.seeds.append(dict(seed))
        if Writer.fail:
            raise Writer.fail
        return sheet('Marn')


class OnTheGamesScreen(unittest.TestCase):
    def setUp(self):
        Writer.seeds, Writer.fail = [], None
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID})
        self.bridge = Screen()
        self.controller = Controller(self.temp.name, self.profile, bridge=self.bridge, client_factory=Writer)
        self.controller._set(mode='player2')
        self.asked = []
        handle = self.controller._handle

        def record(verb, payload):
            self.asked.append(verb)
            if verb != 'connect':
                handle(verb, payload)
        self.controller._handle = record

    def tearDown(self):
        for pool in (self.controller.executor, self.controller.health_executor, self.controller.memory_executor):
            pool.shutdown(wait=True, cancel_futures=True)
        self.controller.close_memory()
        self.temp.cleanup()

    def look(self, times=1):
        for _ in range(times):
            self.controller.last_making = float('-inf')
            deadline = time.monotonic() + 5
            self.controller.tick()
            while self.controller.pending and time.monotonic() < deadline:
                time.sleep(0.01)
                self.controller.tick()

    def test_nothing_is_shown_unless_it_was_asked_for(self):
        self.look(2)
        self.assertEqual(self.bridge.opened, [])

    def test_with_nobody_yet_and_the_game_in_play_the_first_question_is_put_to_the_player_themselves(self):
        self.controller.make_in_game = True
        self.bridge.in_play = False
        self.look()
        self.assertEqual(self.bridge.opened, [])                    # a scene is playing: not yet
        self.bridge.in_play = True
        self.look(2)
        self.assertEqual((len(self.bridge.opened), self.bridge.owners), (1, [2]))
        self.assertEqual(self.bridge.opened[0]['line'], '(Someone is about to join you. Who are they?)')
        self.assertEqual(Writer.seeds, [])                          # nothing is asked of a model until the last choice

    def test_every_choice_made_they_are_written_as_chosen_and_walk_in(self):
        self.controller.make_in_game = True
        self.look()
        for row in (0, 1, 1, 2, 1):                                 # a woman, a soldier, a rifle, easily moved, carries it a while
            self.bridge.pick(row)
            self.look()
        self.assertEqual([spec['line'] for spec in self.bridge.opened][-1], talk.ON_THEIR_WAY)
        self.assertEqual((Writer.seeds[0]['gender'], Writer.seeds[0]['class_name'], Writer.seeds[0]['temperament']),
                         ('female', 'soldier', 'sensitive'))
        self.look(2)
        self.assertEqual(self.profile.snapshot()['name'], 'Marn')
        self.assertEqual(self.profile.snapshot()['arms_chosen'], 'rifle')         # what they fight with, as picked
        self.assertEqual((self.bridge.closed, self.asked[-1]), (1, 'connect'))
        self.assertIsNone(self.controller.making)

    def test_one_who_exists_walks_in_by_themselves_once_the_game_is_in_play(self):
        self.profile.set_sheet(sheet())
        self.controller.make_in_game = True
        self.bridge.in_play = False
        self.look(2)
        self.assertEqual(self.asked, [])                            # a scene is playing: not yet
        self.bridge.in_play = True
        self.look(3)
        self.assertEqual((self.asked, self.bridge.opened), (['connect'], []))   # asked once, and nothing to choose

    def test_surprise_me_leaves_that_and_everything_after_it_to_chance(self):
        self.controller.make_in_game = True
        self.look()
        self.bridge.pick(1)                                         # a man
        self.look()
        self.bridge.pick(3)                                         # surprise me, on this and the rest
        self.look()
        self.assertEqual(len(self.bridge.opened), 3)                # two questions, then the wait
        self.assertEqual((Writer.seeds[0]['gender'], Writer.seeds[0]['temperament']), ('male', None))

    def test_not_now_makes_nobody_and_does_not_ask_again(self):
        self.controller.make_in_game = True
        self.look()
        self.bridge.pick(3)                                         # Not now.
        self.look(3)
        self.assertEqual((len(self.bridge.opened), Writer.seeds, self.asked), (1, [], []))
        self.assertFalse(self.controller.make_in_game)

    def test_one_who_already_exists_is_never_asked_about(self):
        self.profile.set_sheet(sheet())
        self.controller.make_in_game = True
        self.look(2)
        self.assertEqual(self.bridge.opened, [])

    def test_without_the_switch_nobody_walks_in_by_themselves(self):
        self.profile.set_sheet(sheet())
        self.look(3)
        self.assertEqual(self.asked, [])

    def test_if_they_cannot_be_written_the_screen_is_let_go_and_nobody_walks_in(self):
        Writer.fail = RuntimeError('Player2 is not answering')
        self.controller.make_in_game = True
        self.look()
        self.bridge.pick(2)                                         # surprise me from the start
        try:
            self.look(2)
        except RuntimeError:
            pass
        self.assertEqual((self.bridge.closed, self.asked), (1, []))
        self.assertIsNone(self.controller.making)


if __name__ == '__main__':
    unittest.main()
