"""What they privately think of a line, and how it landed with them, are written inside the reply's own
call, before the words they say aloud. That private part is theirs: it is kept beside the conversation and
read back to them before the next reply, it is never said, and a missing or broken one never costs the reply."""
import copy
import json
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_any_model import Line, reply  # noqa: E402
from test_character_sheet import GAME_ID, Bridge, sheet, temp_dir  # noqa: E402
from test_reader import a_reading  # noqa: E402

from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.persona import INNER_RULE, LANDED_RULE, inner_lines  # noqa: E402
from kotor_player2.player2 import DECISION_SCHEMA, Player2Client, decision_schema, validate_decision  # noqa: E402
from kotor_player2.profile import INNER_KEPT, LANDED, ProfileStore, clean_inner  # noqa: E402

THOUGHT = 'She says it like an order. I pulled three of her kind out of worse and none of them thanked me either.'


def said(**private):
    return dict(private, reply='Fine. Lead on.', intent=dict(kind='follow', target_id=None, skill=None), build=None,
                remember=[])


def who(**more):
    """Someone whose player has turned private thoughts on (pass thoughts=False for the setting a player starts with)."""
    return dict(dict(name='Dessa', personality='', sheet=sheet(), history=[], memories=[], actual_build=None, thoughts=True,
                     build=dict(class_name='scout', gender='female', skill_priority=[])), **more)


def decide(answer, profile=None, **how):
    line = Line(reply(json.dumps(answer)))
    got = Player2Client(GAME_ID, opener=line).decide(profile or who(), 'Move. Now.', dict(module='tar_m02ac'), **how)
    return got, line.sent


class ThePrivatePartOfAnAnswer(unittest.TestCase):
    def test_it_is_asked_for_before_the_words_said_aloud(self):
        _, sent = decide(said(thought=THOUGHT, landed='stung'))
        system = sent[0]['payload']['messages'][0]['content']
        self.assertIn(INNER_RULE, system)
        shape = system.split('Answer with one JSON object')[1]
        self.assertLess(shape.index('"thought"'), shape.index('"landed"'))
        self.assertLess(shape.index('"landed"'), shape.index('"reply"'))
        self.assertEqual(list(DECISION_SCHEMA['properties'])[:8],
                         ['thought', 'landed', 'depth', 'trust', 'believed', 'doubt', 'owns_up', 'reply'])
        for word in LANDED:
            self.assertIn(word, INNER_RULE)

    def test_until_the_player_turns_thoughts_on_only_the_one_word_is_asked_for(self):
        # Measured on the free model: the thought in words makes a reply about three seconds slower, the word does not.
        got, sent = decide(said(landed='uneasy'), profile=who(thoughts=False))
        system = sent[0]['payload']['messages'][0]['content']
        self.assertIn(LANDED_RULE, system)
        self.assertNotIn(INNER_RULE, system)
        shape = system.split('Answer with one JSON object')[1]
        self.assertNotIn('"thought"', shape)
        self.assertLess(shape.index('"landed"'), shape.index('"reply"'))
        self.assertEqual(got['inner'], dict(thought='', landed='uneasy'))
        self.assertEqual(list(decision_schema(False)['properties'])[:4], ['landed', 'depth', 'trust', 'reply'])
        self.assertNotIn('thought', decision_schema(False)['required'])
        self.assertIs(decision_schema(True, True), DECISION_SCHEMA)

    def test_it_comes_back_beside_the_decision_and_the_decision_is_still_the_same_decision(self):
        got, sent = decide(said(thought=THOUGHT, landed='stung'))
        self.assertEqual(got.pop('inner'), dict(thought=THOUGHT, landed='stung'))
        self.assertEqual(got.pop('then'), [])                                  # and no list of further steps (test_plan)
        self.assertIsNone(got.pop('task'))                                     # nor a job (test_task)
        self.assertEqual((got.pop('promised'), got.pop('promise_settled')), (None, None))   # nor a promise (test_promise)
        self.assertEqual(validate_decision(got)['reply'], 'Fine. Lead on.')
        self.assertEqual(len(sent), 1)

    def test_a_missing_one_never_costs_the_reply(self):
        got, sent = decide(said())
        self.assertNotIn('inner', got)
        self.assertEqual((got['reply'], len(sent)), ('Fine. Lead on.', 1))

    def test_a_broken_one_is_dropped_and_the_reply_kept(self):
        for private in (dict(thought=17, landed=['stung']), dict(thought='   ', landed='furious'), dict(thought=None)):
            got, sent = decide(said(**private))
            self.assertNotIn('inner', got, private)
            self.assertEqual((got['reply'], len(sent)), ('Fine. Lead on.', 1))
        got, _ = decide(said(thought=THOUGHT, landed='furious'))   # a word that is not one of theirs is not kept
        self.assertEqual(got['inner'], dict(thought=THOUGHT, landed=None))
        got, _ = decide(said(landed='warmed'))
        self.assertEqual(got['inner'], dict(thought='', landed='warmed'))

    def test_a_long_thought_is_cut_and_its_spacing_tidied(self):
        got, _ = decide(said(thought='I do  not\n trust this. ' * 40, landed='uneasy'))
        self.assertEqual(len(got['inner']['thought']), 240)
        self.assertTrue(got['inner']['thought'].startswith('I do not trust this. I do not'))

    def test_on_the_conversation_screen_it_is_kept_as_well(self):
        got, _ = decide(said(thought=THOUGHT, landed='stung'), talk=True)
        self.assertEqual((got['inner']['landed'], got['options']), ('stung', []))

    def test_read_and_answered_in_one_call_it_is_kept_as_well(self):
        read = a_reading(reading='The partner tells Dessa to move.', attempt='direct', needs_memory=False, places=[],
                         people=[], search=[])
        line = Line(reply(json.dumps(dict(read=read, answer=said(thought=THOUGHT, landed='stung')))))
        memory = dict(recent=[], recalled=[], unknown=[], places=['Taris'], unsearched=True)
        reading, answer = Player2Client(GAME_ID, opener=line).read_and_answer(
            who(), 'Move. Now.', dict(module='tar_m02ac'), memory=memory, place='Upper City on Taris', hours=2, places=['Taris'])
        self.assertEqual((reading['attempt'], answer['inner']['thought'], answer['reply']), ('direct', THOUGHT, 'Fine. Lead on.'))
        # Slim flat hot-path omits inner reaction from the blocking call and classifies it asynchronously in post_turn().
        slim_line = Line(reply(json.dumps(dict(needs_memory=False, claim=False, vague=False, **said()))))
        _, slim_answer = Player2Client(GAME_ID, opener=slim_line).read_and_answer(
            who(thoughts=True), 'Move. Now.', dict(module='tar_m02ac'), memory=memory, place='Upper City on Taris', hours=2,
            places=['Taris'])
        self.assertTrue(slim_answer['_slim'])
        self.assertNotIn('inner', slim_answer)
        shape = slim_line.sent[0]['payload']['messages'][0]['content'].split('Answer with one JSON object')[1]
        self.assertNotIn('"thought"', shape)
        self.assertNotIn('"landed"', shape)
        post_line = Line(reply(json.dumps(dict(attempt='direct', threat=False, in_play=False, ask='effort',
                                               thought=THOUGHT, landed='stung', depth=2, trust='less'))))
        post = Player2Client(GAME_ID, opener=post_line).post_turn(who(thoughts=True), 'Move. Now.', 'Fine. Lead on.')
        self.assertEqual((post['attempt'], post['inner']['thought'], post['inner']['landed']), ('direct', THOUGHT, 'stung'))
        post_off = Line(reply(json.dumps(dict(attempt='direct', threat=False, in_play=False, ask='effort',
                                              landed='uneasy', depth=1, trust='same'))))
        post_no_thought = Player2Client(GAME_ID, opener=post_off).post_turn(who(thoughts=False), 'Move. Now.', 'Fine. Lead on.')
        self.assertNotIn('"thought"', post_off.sent[0]['payload']['messages'][0]['content'].split('Answer with one JSON object')[1])
        self.assertEqual(post_no_thought['inner'], dict(thought='', landed='uneasy', depth=1, trust='same'))

    def test_what_is_safe_to_keep(self):
        self.assertIsNone(clean_inner(None))
        self.assertIsNone(clean_inner('stung'))
        self.assertIsNone(clean_inner(dict(thought='', landed='')))
        self.assertEqual(clean_inner(dict(thought=' a  b ', landed='pleased', more='x')), dict(thought='a b', landed='pleased'))


class KeptBesideTheConversation(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.set_sheet(sheet())

    def tearDown(self):
        self.temp.cleanup()

    def test_it_is_kept_with_the_line_it_was_about_and_never_in_what_was_said(self):
        self.profile.record_turn('Move.   Now.', 'Fine. Lead on.', [], None, dict(thought=THOUGHT, landed='stung'))
        data = self.profile.snapshot()
        self.assertEqual(data['inner'], [dict(about='Move. Now.', played=0, thought=THOUGHT, landed='stung')])
        self.assertEqual(data['history'], [dict(role='user', content='Move.   Now.'),
                                           dict(role='assistant', content='Fine. Lead on.')])

    def test_a_turn_without_one_keeps_nothing(self):
        self.profile.record_turn('Move.', 'Fine.', [])
        self.profile.record_turn('Move.', 'Fine.', [], None, dict(thought=7))
        self.assertEqual(self.profile.snapshot()['inner'], [])

    def test_only_the_last_few_are_kept(self):
        for number in range(INNER_KEPT + 5):
            self.profile.record_turn('Line %d.' % number, 'Fine.', [], None, dict(thought='Thought %d.' % number, landed='unmoved'))
        kept = self.profile.snapshot()['inner']
        self.assertEqual((len(kept), kept[0]['thought'], kept[-1]['thought']),
                         (INNER_KEPT, 'Thought 5.', 'Thought %d.' % (INNER_KEPT + 4)))

    def test_it_survives_a_reload_and_a_new_person_starts_with_none(self):
        self.profile.record_turn('Move.', 'Fine.', [], None, dict(thought=THOUGHT, landed='stung'))
        again = ProfileStore(self.profile.path)
        self.assertEqual(again.snapshot()['inner'][0]['thought'], THOUGHT)
        again.set_sheet(sheet('Marn'))
        self.assertEqual(again.snapshot()['inner'], [])

    def test_a_profile_written_before_this_existed_still_loads(self):
        old = json.loads(self.profile.path.read_text(encoding='utf-8'))
        del old['inner'], old['thoughts']
        self.profile.path.write_text(json.dumps(old), encoding='utf-8')
        data = ProfileStore(self.profile.path).snapshot()
        self.assertEqual((data['inner'], data['thoughts']), ([], True))

    def test_putting_thoughts_into_words_is_a_switch_that_is_on_until_turned_off(self):
        self.assertTrue(self.profile.snapshot()['thoughts'])           # decided 2026-11-12
        self.assertFalse(self.profile.configure({'thoughts': False})['thoughts'])
        self.assertFalse(ProfileStore(self.profile.path).snapshot()['thoughts'])    # turned off, it stays off
        with self.assertRaises(ValueError):
            self.profile.configure({'thoughts': 'yes'})

    def test_a_profile_saved_while_thoughts_were_off_by_default_has_them_turned_on_once(self):
        old = json.loads(self.profile.path.read_text(encoding='utf-8'))
        del old['thoughts_moved']
        old['thoughts'] = False
        self.profile.path.write_text(json.dumps(old), encoding='utf-8')
        self.assertTrue(ProfileStore(self.profile.path).snapshot()['thoughts'])

    def test_the_word_alone_is_kept_with_its_line(self):
        self.profile.record_turn('Move.', 'Fine.', [], None, dict(landed='uneasy'))
        self.assertEqual(self.profile.snapshot()['inner'], [dict(about='Move.', played=0, thought='', landed='uneasy')])


class ReadBackBeforeTheNextReply(unittest.TestCase):
    KEPT = [dict(about='Line %d.' % n, thought='Thought %d.' % n, landed=landed)
            for n, landed in enumerate(('pleased', 'unmoved', None, 'stung', 'uneasy'))]

    def test_the_last_three_are_read_back_as_their_own_and_unheard(self):
        text = inner_lines(dict(inner=self.KEPT))
        self.assertIn('WHAT YOU HAVE KEPT TO YOURSELF', text)
        self.assertIn('nobody has heard them', text)
        self.assertEqual(text.count('\n- After'), 3)
        self.assertNotIn('Thought 1.', text)
        self.assertIn('- After "Line 3." you thought: Thought 3. It left you stung.', text)
        self.assertIn('- After "Line 2." you thought: Thought 2.\n', text)   # no word for how it landed: none given

    def test_with_only_the_word_kept_that_is_what_is_read_back(self):
        text = inner_lines(dict(inner=[dict(about='You are dead weight.', thought='', landed='stung'),
                                       dict(about='Which way?', thought='', landed=None)]))
        self.assertEqual(text.split('\n')[1:], ['- "You are dead weight." left you stung.'])

    def test_with_none_nothing_is_added(self):
        self.assertEqual(inner_lines(dict(inner=[])), '')
        self.assertEqual(inner_lines(dict()), '')
        _, sent = decide(said())
        self.assertNotIn('WHAT YOU HAVE KEPT TO YOURSELF', sent[0]['payload']['messages'][0]['content'])

    def test_they_ride_in_the_next_replys_request(self):
        _, sent = decide(said(), profile=who(inner=copy.deepcopy(self.KEPT)))
        system = sent[0]['payload']['messages'][0]['content']
        self.assertIn('you thought: Thought 4. It left you uneasy.', system)
        self.assertLess(system.index('WHAT YOU HAVE KEPT TO YOURSELF'), system.index('CURRENT STATE'))
        # They are not put into the turns: what was thought is not what was said.
        self.assertFalse(any('Thought' in m['content'] for m in sent[0]['payload']['messages'][1:]))


class Mind:
    """Stands in for Player2: a reply with a private part."""
    asked = []

    def __init__(self, game_id):
        pass

    def decide(self, profile, message, context, memory=None):
        Mind.asked.append(copy.deepcopy(profile.get('inner')))
        return dict(said(), inner=dict(thought=THOUGHT, landed='stung'))


class InPlay(unittest.TestCase):
    def setUp(self):
        Mind.asked = []
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword', 'reads_you': 'words'})
        self.profile.set_sheet(sheet())
        self.profile.mark_introduced()
        self.controller = Controller(self.temp.name, self.profile, bridge=Bridge(), client_factory=Mind)
        self.controller._set(mode='player2')

    def tearDown(self):
        for pool in (self.controller.executor, self.controller.early_executor, self.controller.health_executor,
                     self.controller.memory_executor):
            pool.shutdown(wait=True, cancel_futures=True)
        self.controller.close_memory()
        self.temp.cleanup()

    def say(self, line):
        self.controller._chat(line)
        deadline = time.monotonic() + 5
        while self.controller.pending and time.monotonic() < deadline:
            self.controller._finish()
            time.sleep(0.01)

    def test_the_thought_is_kept_and_only_the_reply_is_said_and_remembered(self):
        self.say('Move. Now.')
        data = self.profile.snapshot()
        self.assertEqual(data['inner'], [dict(about='Move. Now.', played=0, thought=THOUGHT, landed='stung')])
        self.assertEqual(data['history'][-1], dict(role='assistant', content='Fine. Lead on.'))
        self.assertEqual(self.controller.snapshot()['error'], '')
        self.controller.memory_executor.submit(lambda: None).result(timeout=5)
        remembered = ' '.join(str(row) for row in self.controller._memory().select(limit=20))
        self.assertIn('Fine. Lead on.', remembered)
        self.assertNotIn('pulled three of her kind', remembered)

    def test_the_next_reply_is_given_what_they_thought_last_time(self):
        self.say('Move. Now.')
        self.say('I said move.')
        self.assertEqual(Mind.asked[0], [])
        self.assertEqual(Mind.asked[1][0]['thought'], THOUGHT)


class NothingInIt(unittest.TestCase):
    def test_a_line_they_rate_as_nothing_leaves_them_unmoved_whatever_word_came_with_it(self):
        # Measured in a hidden game on the free model: "Did you get any sleep at all?" came back "uneasy, 0" (it was
        # the war they were uneasy about) and cost the player regard.
        from kotor_player2.profile import clean_inner
        for word in ('uneasy', 'stung', 'pleased', 'warmed'):
            self.assertEqual(clean_inner(dict(thought='', landed=word, depth=0)), dict(thought='', landed='unmoved', depth=0))
            self.assertEqual(clean_inner(dict(thought='', landed=word, depth=1))['landed'], word)
            self.assertEqual(clean_inner(dict(thought='', landed=word))['landed'], word)       # no number: the word stands
        self.assertEqual(clean_inner(dict(thought='', landed='uneasy', depth=False))['landed'], 'uneasy')   # not a number


if __name__ == '__main__':
    unittest.main()
