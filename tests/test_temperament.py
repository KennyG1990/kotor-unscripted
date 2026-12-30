"""How deep a line goes, and who it goes into. With every reply they say how deep the line went, 0 to 3. Once,
as themselves, they say what their temperament is, in a word for a kind of person: stoic, steady, proud,
easygoing, even-tempered, brooding, hot-tempered, sensitive or resentful. Each word stands for how easily they
are moved and how long they hold on. Code does the rest: a hurt stays by how deep it went and by who they are.
A stoic is over in one exchange what someone resentful carries for eight. It is eased only by a kindness that
went at least as deep."""
import json
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_any_model import Line, reply  # noqa: E402
from test_character_sheet import GAME_ID, Bridge, sheet, temp_dir  # noqa: E402

from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.persona import (HOW_DEEP, HOW_IT_SAT, NATURE_SCHEMA, STILL_SORE, TEMPERAMENT_WORDS, briefing,  # noqa: E402
                                   mood_stage, nature_lines, nature_messages)
from kotor_player2.player2 import DECISION_SCHEMA, Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import (HOLDS, HOLDS_BY, HURT_LASTS, INNER_KEPT, MOVED, TEMPERAMENTS, ProfileStore,  # noqa: E402
                                   clean_inner, depth_of, first_nature, hurt_lasts, lingering)

INSULT = 'You are dead weight.'
STOIC = dict(temperament='stoic', moved='rarely', holds='lets_go', why='I learned early not to let words in.')
VOLATILE = dict(temperament='resentful', moved='easily', holds='for_long', why='I feel everything and I forget none of it.')


def said(**private):
    return dict(private, reply='Fine.', intent=dict(kind='keep', target_id=None, skill=None), build=None, remember=[])


def who(**more):
    return dict(dict(name='Dessa', personality='', sheet=sheet(), history=[], memories=[], actual_build=None,
                     build=dict(class_name='scout', gender='female', skill_priority=[])), **more)


def after(*landings, first=INSULT):
    """The kept record of some exchanges, oldest first. Each is a word for how it landed, or (word, depth)."""
    kept = []
    for number, landed in enumerate(landings):
        word, depth = landed if isinstance(landed, tuple) else (landed, None)
        entry = dict(about=first if number == 0 else 'Line %d.' % number, thought='', landed=word)
        kept.append(dict(entry, depth=depth) if depth is not None else entry)
    return kept


def nature(moved, holds):
    return dict(moved=moved, holds=holds, why='')


class HowLongAHurtStays(unittest.TestCase):
    def test_by_how_deep_it_went_and_by_who_they_are(self):
        self.assertEqual((MOVED, HOLDS), (('rarely', 'sometimes', 'easily'), ('lets_go', 'a_while', 'for_long')))
        table = {  # (moved, holds): exchanges a hurt of depth 1, 2 and 3 stays
            ('sometimes', 'a_while'): (0, 4, 8), ('sometimes', 'lets_go'): (0, 2, 4), ('sometimes', 'for_long'): (0, 8, 16),
            ('rarely', 'lets_go'): (0, 1, 2), ('rarely', 'a_while'): (0, 2, 4), ('rarely', 'for_long'): (0, 4, 8),
            ('easily', 'lets_go'): (1, 2, 4), ('easily', 'a_while'): (2, 4, 8), ('easily', 'for_long'): (4, 8, 16)}
        for (moved, holds), lasts in table.items():
            self.assertEqual(tuple(hurt_lasts(depth, nature(moved, holds)) for depth in (1, 2, 3)), lasts, (moved, holds))
            self.assertEqual(hurt_lasts(0, nature(moved, holds)), 0)
        self.assertEqual([hurt_lasts(d) for d in (1, 2, 3)], [0, 4, 8])                 # nobody has said who they are yet
        self.assertGreaterEqual(INNER_KEPT, max(HURT_LASTS.values()) * max(HOLDS_BY.values()))   # enough is kept to know

    def test_every_temperament_is_a_word_for_a_kind_of_person_and_each_takes_things_its_own_way(self):
        # Stoic keeps its name; the others are named as temperaments and personalities.
        self.assertEqual(list(TEMPERAMENTS), ['stoic', 'steady', 'proud', 'easygoing', 'even_tempered', 'brooding',
                                              'hot_tempered', 'sensitive', 'resentful'])
        self.assertEqual(len(set(TEMPERAMENTS.values())), 9)                             # no two are the same underneath
        self.assertEqual(set(TEMPERAMENTS.values()), {(m, h) for m in MOVED for h in HOLDS})
        stays = {name: tuple(hurt_lasts(depth, first_nature(dict(temperament=name))) for depth in (1, 2, 3)) for name in TEMPERAMENTS}
        self.assertEqual(stays, dict(stoic=(0, 1, 2), steady=(0, 2, 4), proud=(0, 4, 8), easygoing=(0, 2, 4), even_tempered=(0, 4, 8),
                                     brooding=(0, 8, 16), hot_tempered=(1, 2, 4), sensitive=(2, 4, 8), resentful=(4, 8, 16)))
        self.assertEqual(set(TEMPERAMENT_WORDS), set(TEMPERAMENTS))                      # and each is said in words they can read

    def test_a_deep_wound_outlasts_a_passing_one(self):
        self.assertEqual(lingering(after(('stung', 3), *['unmoved'] * 7)), dict(about=INSULT, ago=8, depth=3, left=1))
        self.assertIsNone(lingering(after(('stung', 3), *['unmoved'] * 8)))
        self.assertIsNone(lingering(after(('stung', 1))))                                # a passing thing: gone at once
        self.assertEqual(lingering(after(('uneasy', 2)))['depth'], 2)                    # unease that went in stays as well

    def test_a_stoic_is_over_in_one_exchange_what_stays_with_someone_else_for_eight(self):
        # Measured on the free model: nothing said was rated deeper than 2. A stoic who felt only depth 3 carried nothing.
        self.assertEqual(lingering(after(('stung', 2)), STOIC), dict(about=INSULT, ago=1, depth=2, left=1))
        self.assertIsNone(lingering(after(('stung', 2), 'unmoved'), STOIC))
        self.assertEqual(lingering(after(('stung', 2)), VOLATILE), dict(about=INSULT, ago=1, depth=2, left=8))
        self.assertEqual(lingering(after(('stung', 2), *['unmoved'] * 7), VOLATILE)['left'], 1)
        self.assertIsNone(lingering(after(('uneasy', 1)), STOIC))                        # a passing thing never reaches them
        self.assertEqual(lingering(after(('uneasy', 1), 'unmoved'), VOLATILE)['left'], 3)
        wound = after(('stung', 3), 'unmoved')
        self.assertEqual(lingering(wound, STOIC), dict(about=INSULT, ago=2, depth=3, left=1))
        self.assertIsNone(lingering(wound + after('unmoved'), STOIC))
        self.assertEqual(lingering(wound + after('unmoved'), VOLATILE)['left'], 14)

    def test_of_several_it_is_the_deepest_they_carry(self):
        both = after(('stung', 3), 'unmoved') + [dict(about='And a coward.', thought='', landed='stung', depth=2)]
        self.assertEqual(lingering(both), dict(about=INSULT, ago=3, depth=3, left=6))
        twice = after(('stung', 2), 'unmoved') + [dict(about='And a coward.', thought='', landed='stung', depth=2)]
        self.assertEqual(lingering(twice)['about'], 'And a coward.')                     # of two as deep, the later

    def test_it_takes_a_kindness_as_deep_to_ease_it(self):
        self.assertIsNone(lingering(after(('stung', 2), ('warmed', 2))))
        self.assertIsNone(lingering(after(('stung', 2), ('pleased', 3))))
        self.assertEqual(lingering(after(('stung', 3), ('warmed', 2)))['ago'], 2)        # sorry is not enough for that
        self.assertIsNone(lingering(after(('stung', 3), ('warmed', 2), ('warmed', 3))))

    def test_when_they_do_not_say_how_deep_it_is_taken_from_the_word(self):
        self.assertEqual(lingering(after('stung'))['depth'], 2)
        self.assertIsNone(lingering(after('uneasy')))
        self.assertEqual(lingering(after('uneasy'), VOLATILE)['depth'], 1)
        self.assertIsNone(lingering(after('stung', 'warmed')))                           # warmed is taken as deep as a sting
        self.assertEqual(lingering(after(dict(), 'stung', None, 'x'))['ago'], 1 + 2)     # and what cannot be read is passed over


class HowDeepIsTheirsToSay(unittest.TestCase):
    def test_it_is_asked_with_how_it_landed_before_the_reply(self):
        self.assertEqual(list(DECISION_SCHEMA['properties'])[1:3], ['landed', 'depth'])
        self.assertIn('depth', DECISION_SCHEMA['required'])
        line = Line(reply(json.dumps(said(thought='', landed='stung', depth=3, trust='less'))))
        got = Player2Client(GAME_ID, opener=line).decide(who(), INSULT, {})
        self.assertIn(HOW_DEEP, line.sent[0]['payload']['messages'][0]['content'])
        self.assertEqual(got['inner'], dict(thought='', landed='stung', trust='less', depth=3))
        self.assertNotIn('depth', got)

    def test_each_step_says_what_belongs_on_it(self):
        # Measured on the free model: with the bare scale a mild jab and a grave insult both came back as 2.
        for step in ('0: nothing in it', '1: a passing thing', '2: something that stays a while', '3: something not forgotten'):
            self.assertIn(step, HOW_DEEP)
        self.assertIn('always 0 when it left you unmoved', HOW_DEEP)
        self.assertNotIn('the person you are', HOW_DEEP)                                 # who they are is applied once, by code
        self.assertIn('not about the news they brought', HOW_IT_SAT)                     # low water is not a slight
        self.assertEqual([depth_of(dict(landed='unmoved', depth=d)) for d in (0, 1, 3)], [0, 0, 0])
        self.assertEqual(depth_of(dict(landed='stung', depth=3)), 3)

    def test_only_a_whole_number_from_nought_to_three_is_kept(self):
        for depth in (0, 1, 2, 3):
            self.assertEqual(clean_inner(dict(landed='stung', depth=depth))['depth'], depth)
        for bad in (4, -1, '2', 2.0, True, None):
            self.assertNotIn('depth', clean_inner(dict(landed='stung', depth=bad)))
        self.assertNotIn('depth', clean_inner(dict(thought='Hm.', depth=2)))             # how deep what went?

    def test_what_they_are_told_of_it_is_worded_by_how_deep_it_went(self):
        self.assertEqual(sorted(STILL_SORE), [1, 2, 3])
        self.assertTrue(mood_stage(dict(inner=after(('stung', 3)))).startswith('[What they said a moment ago is still raw: "You are dead weight."'))
        self.assertTrue(mood_stage(dict(inner=after(('stung', 2)))).startswith('[You are still sore about what they said a moment ago:'))
        self.assertTrue(mood_stage(dict(inner=after(('uneasy', 1)), nature=VOLATILE)).startswith(
            '[You are still a little on edge after what they said a moment ago:'))      # not a grievance: it may be the news
        self.assertEqual(mood_stage(dict(inner=after(('uneasy', 1)), nature=STOIC)), '')  # the stoic is told of nothing so small
        self.assertEqual(mood_stage(dict(inner=after(('stung', 2), 'unmoved'), nature=STOIC)), '')   # and is soon over the rest


class WhoTheyAre(unittest.TestCase):
    def test_it_is_asked_once_as_themselves_from_what_is_written_of_them(self):
        system, question = [m['content'] for m in nature_messages(who())]
        self.assertIn('as that person: your temperament', system)
        self.assertIn(briefing(who()), system)
        self.assertEqual(question, 'What is your temperament?')
        for word in ('stoic (', 'steady (', 'proud (', 'easygoing (', 'even-tempered (', 'brooding (', 'hot-tempered (',
                     'sensitive (', 'resentful ('):
            self.assertIn(word, system)                                                  # every choice says what it means
        self.assertEqual((NATURE_SCHEMA['required'], NATURE_SCHEMA['properties']['temperament']['enum']),
                         (['temperament', 'why'], list(TEMPERAMENTS)))
        for setting in ('rarely', 'lets_go', 'for_long', 'easily moved'):
            self.assertNotIn(setting, system)                                            # they are asked who they are, not for settings
        # Measured live: with nine words and their meanings alone, a grudge-holder chose hot-tempered by the name.
        self.assertLess(system.index('Two things decide the word'), system.index('stoic ('))
        self.assertIn('hot-tempered (you flare and it is over as fast: you hold no grudge)', system)

    def test_only_a_usable_answer_is_kept_with_what_the_word_stands_for(self):
        self.assertEqual(first_nature(dict(temperament='stoic', why=STOIC['why'], extra=1)), STOIC)
        self.assertEqual(first_nature(dict(temperament='proud')), dict(temperament='proud', moved='rarely', holds='for_long', why=''))
        self.assertEqual(first_nature(dict(temperament='stoic', moved='easily', holds='for_long'))['moved'], 'rarely')   # the word decides
        for bad in (None, 'stoic', dict(temperament='moody'), dict(temperament=None), dict(moved='never', holds='a_while'),
                    dict(moved='rarely'), dict(holds='for_long', moved=None)):
            self.assertIsNone(first_nature(bad))
        line = Line(reply(json.dumps(dict(temperament='stoic', why=STOIC['why']))))
        self.assertEqual(Player2Client(GAME_ID, opener=line).state_nature(who()), STOIC)
        with self.assertRaises(Player2Error):
            Player2Client(GAME_ID, opener=Line(*[reply(json.dumps(dict(temperament='calm', why='')))] * 8)).state_nature(who())

    def test_one_kept_before_temperaments_had_names_is_given_its_name(self):
        self.assertEqual(first_nature(dict(moved='easily', holds='a_while')), dict(temperament='sensitive', moved='easily', holds='a_while', why=''))
        self.assertEqual(first_nature(dict(moved='rarely', holds='lets_go', why=STOIC['why'])), STOIC)

    def test_it_is_in_front_of_them_with_the_rest(self):
        self.assertEqual(nature_lines(who()), '')
        self.assertNotIn('HOW YOU TAKE THINGS', briefing(who()))
        lines = nature_lines(who(nature=STOIC))
        self.assertEqual(lines, 'HOW YOU TAKE THINGS\nYou are stoic: little that is said reaches you, and what does is gone within '
                                'the hour. "I learned early not to let words in."')
        self.assertIn(lines, briefing(who(nature=STOIC)))
        self.assertIn('You are resentful: you take offence easily and you hold a grudge for a long time.', nature_lines(who(nature=VOLATILE)))
        self.assertIn('You are hot-tempered: you flare at almost anything', nature_lines(who(nature=first_nature(dict(temperament='hot_tempered')))))


class Tempered:
    """Stands in for Player2: says who they are when asked, and counts the asking."""
    asked, answer = 0, STOIC

    def __init__(self, game_id):
        pass

    def decide(self, profile, message, context, memory=None):
        return said()

    def state_nature(self, profile):
        Tempered.asked += 1
        if Tempered.answer is None:
            raise Player2Error('Their temperament was not stated.')
        return dict(Tempered.answer)


class Here(Bridge):
    def observe(self):
        return dict(super().observe(), leader=dict(id=2, name='Kaela'))


class InPlay(unittest.TestCase):
    def setUp(self):
        Tempered.asked, Tempered.answer = 0, STOIC
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword', 'reads_you': 'words'})
        self.profile.set_sheet(sheet())
        self.profile.mark_introduced()
        self.controller = Controller(self.temp.name, self.profile, bridge=Here(), client_factory=Tempered)
        self.controller._set(mode='player2')
        self.controller.last_life = float('inf')

    def tearDown(self):
        for pool in (self.controller.executor, self.controller.early_executor, self.controller.health_executor,
                     self.controller.memory_executor, self.controller.life_executor):
            pool.shutdown(wait=True, cancel_futures=True)
        self.controller.close_memory()
        self.temp.cleanup()

    def run_for(self, ticks=1):
        for _ in range(ticks):
            self.controller.last_observe = 0
            deadline = time.monotonic() + 5
            self.controller.tick()
            while self.controller.pending and time.monotonic() < deadline:
                time.sleep(0.01)
                self.controller.tick()

    def test_they_are_asked_once_and_it_is_kept_and_shown(self):
        self.assertIsNone(self.profile.snapshot()['nature'])
        self.run_for(3)
        self.assertEqual((Tempered.asked, self.profile.snapshot()['nature']), (1, STOIC))
        self.assertEqual(self.controller.snapshot()['profile']['nature'], STOIC)
        self.assertEqual(self.controller.snapshot()['last_action'], 'They said what their temperament is: stoic.')
        self.assertEqual(json.loads(self.profile.path.read_text(encoding='utf-8'))['nature'], STOIC)
        self.assertEqual(ProfileStore(self.profile.path).snapshot()['nature'], STOIC)   # and it is still theirs when read back

    def test_it_is_never_replaced_until_they_are_someone_else(self):
        self.profile.set_nature(STOIC)
        self.assertEqual(self.profile.set_nature(VOLATILE), STOIC)
        self.run_for(2)
        self.assertEqual(Tempered.asked, 0)
        self.profile.set_sheet(sheet())                                                  # a new person has not said yet
        self.assertIsNone(self.profile.snapshot()['nature'])

    def test_a_failed_asking_stops_nothing_and_is_tried_again_later(self):
        Tempered.answer = None
        self.run_for(3)
        self.assertEqual((Tempered.asked, self.profile.snapshot()['nature']), (1, None))   # not again at once
        self.assertIn('could not be asked how they take things', self.controller.snapshot()['last_action'])
        Tempered.answer, self.controller.last_nature_try = VOLATILE, float('-inf')
        self.run_for(2)
        self.assertEqual(self.profile.snapshot()['nature'], VOLATILE)

    def test_a_profile_saved_before_this_has_none_and_one_that_is_spoiled_is_asked_again(self):
        data = json.loads(self.profile.path.read_text(encoding='utf-8'))
        for spoiled in ('absent', 'calm', dict(moved='never', holds='a_while')):
            if spoiled == 'absent':
                data.pop('nature', None)
            else:
                data['nature'] = spoiled
            self.profile.path.write_text(json.dumps(data), encoding='utf-8')
            self.assertIsNone(ProfileStore(self.profile.path).snapshot()['nature'], spoiled)


if __name__ == '__main__':
    unittest.main()
