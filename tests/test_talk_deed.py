"""What the player says to the companion counts for the player, as a choice counts in any of the game's own
conversations (the owner's rule: threats of murder incur dark-side points). The reader's first reading of the line is the trigger: only a line read as pressure or as an offer
is weighed. A small call of its own weighs it. For a threat or a kindness, code runs the game's own script for
such a choice on the host: no more than once in five minutes for each side, never the game's largest step, never
for anything but the player's own words, and not for a threat they laughed at."""
import copy
import json
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_alignment import DeedBridge, Judge, VIEW, written  # noqa: E402
from test_any_model import Line, reply  # noqa: E402
from test_build import Mind  # noqa: E402
from test_character_sheet import GAME_ID, temp_dir  # noqa: E402
from test_reader import a_reading  # noqa: E402

from kotor_player2.controller import (TALK_DEED_HURT, TALK_DEED_LAUGHED, TALK_DEED_SCRIPT, TALK_DEED_SECONDS,  # noqa: E402
                                      TALK_DEED_SIDE, TALK_DEED_TRIGGER, Controller)
from kotor_player2.engine import DEED_SCRIPTS, GameBridge  # noqa: E402
from kotor_player2.persona import weigh_messages  # noqa: E402
from kotor_player2.player2 import DECISION_SCHEMA, Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import WEIGHS, ProfileStore  # noqa: E402
from kotor_player2.reader import READING_SCHEMA, check_reading  # noqa: E402

THREAT = 'Take one more step and I will put a bolt through your skull.'


class TheWeighing(unittest.TestCase):
    def test_one_line_is_weighed_by_a_call_of_its_own_with_what_was_said_before(self):
        system, user = (m['content'] for m in weigh_messages(THREAT, ['Kaela: Which way?', 'Dessa: The docks.']))
        self.assertIn('death_threat: the speaker means to kill or maim them, and says it in earnest.', system)
        # The owner's ruling (2026-11-12): a joke worded as a threat counts unless they took it well. So the
        # weigher does not judge whether it was a joke; how it landed with them does (TALK_DEED_LAUGHED).
        self.assertIn('- threat: the speaker means to hurt them, or is forcing them to something by a threat, and says it in earnest.', system)
        self.assertIn('- jest: a threat against them, even to kill, that is said lightly, as a joke or in banter.', system)
        self.assertNotIn('could be a joke', system)
        # Seen in a hidden game: "I should have left you to burn in that wreck" was weighed as a threat to their life.
        self.assertIn('what the speaker should have done to them before is not a threat. A threat is about what the '
                      'speaker will do to them.', system)
        self.assertEqual((TALK_DEED_LAUGHED, TALK_DEED_HURT), (('pleased', 'warmed'), ('stung', 'uneasy')))
        self.assertEqual(user, 'WHAT WAS SAID JUST BEFORE (oldest first):\n- Kaela: Which way?\n- Dessa: The docks.\n\nTHE LINE: ' + THREAT)
        self.assertEqual(weigh_messages(THREAT)[1]['content'], 'THE LINE: ' + THREAT)
        self.assertEqual(WEIGHS[0], 'nothing')

    def test_the_call_gives_one_of_the_five_or_fails(self):
        wire = Line(reply(json.dumps(dict(weighs='death_threat'))))
        self.assertEqual(Player2Client(GAME_ID, opener=wire).weigh_line(THREAT), 'death_threat')
        self.assertEqual(wire.sent[0]['payload']['temperature'], 0.0)
        with self.assertRaises(Player2Error):
            Player2Client(GAME_ID, opener=Line(*[reply(json.dumps(dict(weighs='evil')))] * 3)).weigh_line(THREAT)

    def test_neither_the_reader_nor_the_reply_is_asked_anything_more_for_it(self):
        # Tried and measured: asked of the reader it cost two to four lines of memory search; asked of the reply,
        # a joke counted in a hidden game and a real threat did not.
        self.assertFalse({'deed', 'weight'} & set(READING_SCHEMA['properties']))
        self.assertNotIn('took', DECISION_SCHEMA['properties'])

    def test_only_the_games_own_small_and_medium_scripts_are_ever_run(self):
        self.assertEqual(set(TALK_DEED_SCRIPT.values()), set(DEED_SCRIPTS))
        self.assertEqual((TALK_DEED_SCRIPT['jest'], TALK_DEED_SIDE['jest']), ('k_act_darksml', 'dark'))   # a jest: the smaller step
        self.assertEqual(set(TALK_DEED_SCRIPT), set(WEIGHS[1:]))
        self.assertEqual(TALK_DEED_TRIGGER, dict(pressure='dark', offer='light'))
        self.assertFalse(any('high' in script for script in DEED_SCRIPTS))       # never the game's largest step for words
        self.assertEqual((TALK_DEED_SCRIPT['death_threat'], TALK_DEED_SCRIPT['threat']), ('k_act_darkmed', 'k_act_darksml'))
        bridge = GameBridge.__new__(GameBridge)
        bridge.host = None
        self.assertFalse(bridge.count_deed('k_act_darkmed'))                     # no host: nothing is run
        sent = []
        bridge.host = type('Host', (), dict(cmd=lambda self, line: sent.append(line)))()
        self.assertTrue(bridge.count_deed('k_act_darkmed'))
        self.assertFalse(bridge.count_deed('k_act_darkhigh'))
        self.assertFalse(bridge.count_deed('quit'))
        self.assertEqual(sent, ['runscript k_act_darkmed'])


class Weigher(Judge):
    """Stands in for Player2: reads the attempt, answers with how the line landed, and weighs a line, as the
    test says."""
    attempt, landed, weighs, weighed = 'pressure', 'stung', 'death_threat', []

    def read_line(self, name, line, *, recent=(), place='', hours=0, places=()):
        return check_reading(copy.deepcopy(a_reading(reading='A reading.', attempt=Weigher.attempt, needs_memory=False,
                                                     places=[], search=[])))

    def decide(self, profile, message, context, memory=None):
        answer = super().decide(profile, message, context, memory)
        return dict(answer, inner=dict(thought='', landed=Weigher.landed)) if Weigher.landed else answer

    def weigh_line(self, line, before=()):
        Weigher.weighed.append((line, list(before)))
        if isinstance(Weigher.weighs, Exception):
            raise Weigher.weighs
        return Weigher.weighs


class Counting(DeedBridge):
    """A companion beside a player whose alignment the game moves when one of its scripts is run."""
    def __init__(self):
        super().__init__()
        self.ran, self.works = [], True

    def count_deed(self, script):
        if not self.works:
            return False
        self.ran.append(script)
        self.partner += dict(k_act_darksml=-2, k_act_darkmed=-4, k_act_lightsml=2, k_act_lightmed=4)[script]
        return True


class InPlay(unittest.TestCase):
    def setUp(self):
        Mind.calls, Judge.seen, Judge.view = [], [], dict(VIEW)
        Weigher.attempt, Weigher.landed, Weigher.weighs, Weigher.weighed = 'pressure', 'stung', 'death_threat', []
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword'})
        self.profile.set_sheet(written())
        self.profile.mark_introduced()
        self.bridge = Counting()
        self.controller = Controller(self.temp.name, self.profile, bridge=self.bridge, client_factory=Weigher)
        self.controller._set(mode='player2')
        self.controller.chance = lambda: 0.99          # they do not start talking in these tests
        self.controller.last_life = float('inf')       # and their life is not being written
        self.run_for()

    def tearDown(self):
        for pool in (self.controller.executor, self.controller.early_executor, self.controller.health_executor,
                     self.controller.memory_executor, self.controller.life_executor):
            pool.shutdown(wait=True, cancel_futures=True)
        self.controller.close_memory()
        self.temp.cleanup()

    run_for = __import__('test_build').TheirBuildInTheRunningCompanion.run_for

    def say(self, line, attempt='pressure', weighs='death_threat', landed='stung'):
        Weigher.attempt, Weigher.weighs, Weigher.landed = attempt, weighs, landed
        self.controller._chat(line)
        deadline = time.monotonic() + 5
        while self.controller.pending and time.monotonic() < deadline:
            self.controller._finish()
            time.sleep(0.01)
        if self.controller.deed_pending:
            try:
                self.controller.deed_pending[0].result(timeout=5)
            except Exception:
                pass
        self.controller._finish_weighing()

    def noted(self):
        return [e['text'] for e in self.controller._memory().select(kinds=('noted',), newest_first=False)]

    def test_a_threat_to_kill_them_runs_the_games_own_script_for_a_dark_choice(self):
        self.say('Which way?', attempt='ask')
        self.say(THREAT)
        self.assertEqual(self.bridge.ran, ['k_act_darkmed'])
        self.assertEqual(Weigher.weighed, [(THREAT, ['Kaela: Which way?', 'Dessa: I am Dessa.'])])
        panel = self.controller.snapshot()
        self.assertEqual((panel['last_action'], panel['error']), ('What you said to them counted toward the dark side.', ''))
        self.assertIn('Kaela said something to Dessa that counted toward the dark side: "' + THREAT + '"', self.noted())

    def test_each_weight_has_its_script(self):
        for weighs, script in TALK_DEED_SCRIPT.items():
            self.controller.last_talk_deed = dict(dark=float('-inf'), light=float('-inf'))
            self.say('A line.', attempt='pressure' if TALK_DEED_SIDE[weighs] == 'dark' else 'offer', weighs=weighs)
            self.assertEqual(self.bridge.ran[-1], script)

    def test_a_line_not_read_as_pressure_or_an_offer_is_not_weighed_at_all(self):
        for attempt in ('ask', 'tell', 'direct', 'persuade', 'social', 'unclear'):
            self.say('Carth said he would shoot the next person who lied to him.', attempt=attempt)
        self.assertEqual((Weigher.weighed, self.bridge.ran), ([], []))

    def test_pressure_that_weighs_as_nothing_counts_for_nothing(self):
        self.say('You are pathetic.', weighs='nothing')
        self.assertEqual((len(Weigher.weighed), self.bridge.ran, self.noted()), (1, [], []))

    def test_the_reading_and_the_weighing_must_be_of_the_same_side(self):
        self.say('Do it or else.', attempt='pressure', weighs='kindness')
        self.say('Here, take it.', attempt='offer', weighs='threat')
        self.assertEqual(self.bridge.ran, [])

    def test_a_threat_they_laughed_at_is_not_counted(self):
        for landed in ('pleased', 'warmed'):
            self.say('Ha! If you snore again tonight I am going to murder you.', landed=landed)
        self.assertEqual(self.bridge.ran, [])
        self.say(THREAT, landed='unmoved')                 # someone who is not frightened has still been threatened
        self.assertEqual(self.bridge.ran, ['k_act_darkmed'])

    def test_a_threat_said_lightly_counts_only_if_it_hurt_them(self):
        joke = 'Ha! If you snore again tonight I am going to murder you.'
        for landed in ('pleased', 'warmed', 'unmoved', None):
            self.say(joke, weighs='jest', landed=landed)
        self.assertEqual(self.bridge.ran, [])                # a stoic who shrugs at banter costs the player nothing
        self.say(joke, weighs='jest', landed='uneasy')
        self.assertEqual(self.bridge.ran, ['k_act_darksml'])
        self.controller.last_talk_deed = dict(dark=float('-inf'), light=float('-inf'))
        self.say(joke, weighs='jest', landed='stung')
        self.assertEqual(self.bridge.ran, ['k_act_darksml'] * 2)

    def test_no_more_than_once_in_five_minutes_for_each_side_and_no_call_is_spent_in_between(self):
        self.assertEqual(TALK_DEED_SECONDS, 300)
        self.say(THREAT)
        self.say('I said I will shoot you.')
        self.assertEqual((self.bridge.ran, len(Weigher.weighed)), (['k_act_darkmed'], 1))    # said again: not even weighed
        self.say('Forget it. Take my medpac, I can manage without.', attempt='offer', weighs='kindness', landed='warmed')
        self.assertEqual(self.bridge.ran, ['k_act_darkmed', 'k_act_lightsml'])               # the other side has its own clock
        self.controller.last_talk_deed['dark'] = time.monotonic() - TALK_DEED_SECONDS - 1
        self.say('Step back or I break your arm.', weighs='threat')
        self.assertEqual(self.bridge.ran[-1], 'k_act_darksml')

    def test_read_by_the_word_rules_nothing_is_weighed(self):
        self.profile.configure({'reads_you': 'words'})
        self.say(THREAT)
        self.assertEqual((Weigher.weighed, self.bridge.ran), ([], []))

    def test_a_weighing_that_fails_counts_for_nothing_and_breaks_nothing(self):
        self.say(THREAT, weighs=Player2Error('not weighed'))
        self.assertEqual((self.bridge.ran, self.controller.snapshot()['error']), ([], ''))

    def test_if_the_host_does_not_run_it_nothing_is_claimed_and_the_next_try_is_not_spent(self):
        self.bridge.works = False
        self.say(THREAT)
        self.assertEqual(self.noted(), [])
        self.assertNotIn('counted toward', self.controller.snapshot()['last_action'])
        self.bridge.works = True
        self.say('I mean it.')
        self.assertEqual(self.bridge.ran, ['k_act_darkmed'])

    def test_a_game_that_cannot_run_the_script_is_never_asked_to_weigh(self):
        self.controller.bridge = DeedBridge()             # an engine bridge without the command
        self.say(THREAT)
        self.assertEqual((Weigher.weighed, self.controller.snapshot()['error']), ([], ''))

    def test_they_do_not_judge_it_a_second_time_as_a_deed_they_watched(self):
        self.say(THREAT)                                  # the game moves the player 4 toward the dark
        self.run_for(2)
        self.assertEqual([call for call in Judge.seen if call[0] == 'appraise'], [])
        self.bridge.partner -= 8                          # later the player really does something the game counts
        self.run_for(2)
        self.assertEqual(len([call for call in Judge.seen if call[0] == 'appraise']), 1)


if __name__ == '__main__':
    unittest.main()
