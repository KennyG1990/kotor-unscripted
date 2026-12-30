"""A lie found out later (decided 2026-11-12). What the player tells them about themselves or about
what happened, and they take at their word because they cannot check it, is kept. When the game later shows them
something that goes against it (what the player says to someone else, a fight, someone falling), a small call of
its own sets the one against the other. A thing shown to be untrue costs trust as any caught lie does (6, then 8,
then 10), goes into their record, and they may bring it up themselves."""
import copy
import json
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_any_model import Line, reply  # noqa: E402
from test_belief import Here  # noqa: E402
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402
from test_reader import a_reading  # noqa: E402

from kotor_player2.controller import FOUND_OUT_KINDS, FOUND_OUT_SECONDS, Controller  # noqa: E402
from kotor_player2.persona import found_out_messages  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import BOND_START, CLAIMS_KEPT, LIE_STEPS, LOW_TRUST, OWNED_UP_STEP, ProfileStore  # noqa: E402
from kotor_player2.reader import check_reading  # noqa: E402

CLAIM = 'I have never shot anyone who had surrendered.'
OTHER = 'I grew up on Alderaan.'
SEEN = 'Kaela shot the deserter where he knelt, after he had thrown down his blaster.'
SHOWS = 'I watched her shoot a man who had surrendered'


class WhatTheyTookOnTrust(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()
        self.addCleanup(self.temp.cleanup)
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.set_sheet(sheet())

    def test_it_is_kept_once_newest_last_and_no_more_than_so_many(self):
        self.assertEqual(self.profile.taken_on_trust(), [])
        self.profile.take_on_trust('  ' + CLAIM + '  ')
        self.profile.take_on_trust(OTHER)
        self.profile.take_on_trust(CLAIM)
        self.assertEqual([claim['line'] for claim in self.profile.taken_on_trust()], [OTHER, CLAIM])
        self.assertEqual([c['line'] for c in ProfileStore(self.profile.path).taken_on_trust()], [OTHER, CLAIM])   # and is saved
        for number in range(CLAIMS_KEPT + 3):
            self.profile.take_on_trust('Claim %d.' % number)
        self.assertEqual(len(self.profile.taken_on_trust()), CLAIMS_KEPT)

    def test_found_untrue_it_is_no_longer_taken_on_trust_and_can_be_found_so_once(self):
        self.profile.take_on_trust(CLAIM)
        self.assertTrue(self.profile.found_untrue(CLAIM))
        self.assertFalse(self.profile.found_untrue(CLAIM))
        self.assertEqual(self.profile.taken_on_trust(), [])

    def test_a_profile_from_before_this_has_none_and_a_new_person_has_none(self):
        data = json.loads(self.profile.path.read_text(encoding='utf-8'))
        del data['bond']['taken']
        self.profile.path.write_text(json.dumps(data), encoding='utf-8')
        self.assertEqual(ProfileStore(self.profile.path).taken_on_trust(), [])
        self.profile.take_on_trust(CLAIM)
        self.profile.set_sheet(sheet('Marn'))
        self.assertEqual(self.profile.taken_on_trust(), [])


class TheSmallQuestion(unittest.TestCase):
    def test_what_they_have_seen_is_set_against_what_they_were_told(self):
        system, user = (m['content'] for m in found_out_messages('Dessa', [CLAIM, OTHER], [SEEN], 'Kaela'))
        self.assertIn('Earlier, Kaela told you the things numbered below, and you took them at their word', system)
        self.assertIn('Only when what you saw or heard plainly goes against it.', system)
        self.assertIn('Something you have merely not seen borne out is not untrue', system)
        self.assertEqual(user, 'WHAT THEY TOLD YOU\n1. "' + CLAIM + '"\n2. "' + OTHER + '"\n\nWHAT YOU HAVE SEEN AND HEARD SINCE '
                               '(oldest first)\n- ' + SEEN)

    def test_the_answer_is_one_of_the_things_they_were_told_or_none(self):
        def found(*answers):
            wire = Line(*[reply(json.dumps(answer)) for answer in answers])
            return Player2Client(GAME_ID, opener=wire).found_out('Dessa', [CLAIM, OTHER], [SEEN], 'Kaela')
        self.assertEqual(found(dict(untrue=1, shows='  ' + SHOWS + '.  ')), (0, SHOWS + '.'))
        self.assertEqual(found(dict(untrue=2, shows='')), (1, ''))
        self.assertIsNone(found(dict(untrue=None, shows='')))
        self.assertIsNone(found(dict(untrue=0, shows='')))
        with self.assertRaises(Player2Error):
            found(*[dict(untrue=3, shows='x')] * 3)                           # not one of the things they were told


class Finder:
    """Stands in for Player2: reads the line as the test says, answers it believing it or not, says whether what
    they have seen shows something untrue, and speaks first when given an opening."""
    attempt, claim, inner, answer, asked, line, openings = 'tell', True, None, None, [], '', []

    def __init__(self, game_id):
        pass

    def embed(self, texts):
        return [[1.0] + [0.0] * 255 for _ in texts]

    def read_line(self, name, line, *, recent=(), place='', hours=0, places=()):
        return check_reading(copy.deepcopy(a_reading(reading='A reading.', attempt=Finder.attempt, claim=Finder.claim,
                                                     needs_memory=False, places=[], search=[])))

    def decide(self, profile, message, context, memory=None):
        answer = dict(reply='Fine.', intent=dict(kind='keep', target_id=None, skill=None), build=None, remember=[])
        return dict(answer, inner=dict(Finder.inner)) if Finder.inner else answer

    def found_out(self, name, claims, seen, partner=''):
        Finder.asked.append((list(claims), list(seen), partner))
        if isinstance(Finder.answer, Exception):
            raise Finder.answer
        return Finder.answer

    def speak_first(self, profile, occasion, recent=(), partner=''):
        Finder.openings.append(occasion)
        return Finder.line


class InPlay(unittest.TestCase):
    def setUp(self):
        Finder.attempt, Finder.claim, Finder.inner, Finder.answer, Finder.asked, Finder.line, Finder.openings = 'tell', True, None, None, [], '', []
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword'})
        self.profile.set_sheet(sheet())
        __import__('test_character_sheet').past_first_hour(self.profile)
        __import__('test_character_sheet').fought_lately(self.profile)
        self.profile.mark_introduced()
        self.profile.set_nature(dict(temperament='steady', why=''))
        self.bridge = Here()
        self.controller = Controller(self.temp.name, self.profile, bridge=self.bridge, client_factory=Finder)
        self.controller._set(mode='player2')
        self.controller.chance = lambda: 0.99          # no other opening is taken up in these tests
        self.controller.last_life = float('inf')
        self.look()                                    # they have looked round: what was there before is not news

    def tearDown(self):
        for pool in (self.controller.executor, self.controller.early_executor, self.controller.health_executor,
                     self.controller.memory_executor, self.controller.life_executor):
            pool.shutdown(wait=True, cancel_futures=True)
        self.controller.close_memory()
        self.temp.cleanup()

    def look(self, ticks=1):
        for _ in range(ticks):
            self.controller.last_observe = 0
            self.controller.tick()
            deadline = time.monotonic() + 5
            while self.controller.pending and time.monotonic() < deadline:
                time.sleep(0.01)
                self.controller.tick()
            if self.controller.found_pending:
                try:
                    self.controller.found_pending[0].result(timeout=5)
                except Exception:
                    pass

    def say(self, line, claim=True, attempt='tell', **inner):
        Finder.claim, Finder.attempt, Finder.inner = claim, attempt, inner or None
        self.controller._chat(line)
        deadline = time.monotonic() + 5
        while self.controller.pending and time.monotonic() < deadline:
            self.controller._finish()
            time.sleep(0.01)

    def witness(self, text=SEEN, kind='fight'):
        self.controller._memory().append(kind, text, how='saw', module='end_m01aa')
        self.controller.last_found = float('-inf')     # and enough time has gone by to think it over

    def kept(self):
        return [claim['line'] for claim in self.profile.taken_on_trust()]

    def trust(self):
        return self.profile.snapshot()['bond']['trust']

    def noted(self):
        return [e['text'] for e in self.controller._memory().select(kinds=('noted',), newest_first=False)]

    def spoken(self):
        return [c for c in self.bridge.guest.commands if c.startswith('coopsay ')]

    def test_what_they_could_not_check_and_took_at_their_word_is_kept(self):
        self.say(CLAIM, landed='unmoved', trust='same', believed='unsure')
        self.say(OTHER, landed='unmoved', trust='same', believed='yes')
        self.assertEqual(self.kept(), [CLAIM, OTHER])
        self.say('Which way now?', claim=False, attempt='ask', landed='unmoved', trust='same')
        self.say('That was a hard fight.', claim=False, landed='unmoved', trust='same', believed='yes')   # telling, but no fact of theirs
        self.say('I never touched your pack.', landed='uneasy', trust='less', believed='no', doubt='I saw her in it')
        self.assertEqual(self.kept(), [CLAIM, OTHER])                         # a lie caught at once is counted at once, not kept

    def test_shown_to_be_untrue_it_costs_trust_as_a_caught_lie_and_goes_into_their_record(self):
        self.say(CLAIM, landed='unmoved', trust='same', believed='unsure')
        self.say(OTHER, landed='unmoved', trust='same', believed='yes')
        self.assertEqual(self.trust(), BOND_START['trust'])
        Finder.answer = (0, SHOWS)
        self.witness()
        self.look(2)
        self.assertEqual(Finder.asked, [([CLAIM, OTHER], [SEEN], 'Kaela')])   # asked once, with only what is new
        self.assertEqual(self.trust(), BOND_START['trust'] - LIE_STEPS[0])
        self.assertEqual(self.profile.snapshot()['bond']['moves'][-1]['cause'],
                         'They told you "' + CLAIM + '" and you have since seen otherwise: ' + SHOWS + '.')
        self.assertIn('Dessa found out that Kaela had not told the truth, having said: "' + CLAIM + '". What showed it: ' + SHOWS + '.',
                      self.noted())
        self.assertEqual(self.kept(), [OTHER])                                # it is not taken on trust any more

    def test_it_counts_among_the_lies_they_have_caught(self):
        self.say(CLAIM, landed='unmoved', trust='same', believed='unsure')
        Finder.answer = (0, SHOWS)
        self.witness()
        self.look(2)
        self.say('I never touched your pack.', landed='uneasy', trust='less', believed='no', doubt='I saw her in it')
        self.assertEqual(self.trust(), BOND_START['trust'] - LIE_STEPS[0] - LIE_STEPS[1])   # the second lie costs more
        self.say('I lied to you about that, and about the deserter.', claim=False, landed='unmoved', trust='same', owns_up=True)
        self.assertEqual(self.trust(), BOND_START['trust'] - LIE_STEPS[0] - LIE_STEPS[1] + OWNED_UP_STEP)

    def test_nothing_is_asked_without_something_new_to_set_against_something_told(self):
        self.witness()
        self.look(2)                                                          # something seen, nothing told on trust
        self.say(CLAIM, landed='unmoved', trust='same', believed='unsure')
        self.look(2)                                                          # something told, nothing new seen since
        self.assertEqual(Finder.asked, [])
        self.witness('Kaela bought a medpac from the trader.', kind='conversation')
        self.controller.last_found = time.monotonic()                         # asked only so often
        self.look(2)
        self.assertEqual(Finder.asked, [])
        self.assertEqual((FOUND_OUT_SECONDS, FOUND_OUT_KINDS), (45, ('conversation', 'fight', 'fell')))

    def test_an_answer_of_none_or_a_failed_one_changes_nothing(self):
        self.say(CLAIM, landed='unmoved', trust='same', believed='unsure')
        for answer in (None, Player2Error('not answered')):
            Finder.answer = answer
            self.witness('Kaela bought a medpac from the trader.', kind='conversation')
            self.look(2)
        self.assertEqual(len(Finder.asked), 2)
        self.assertEqual((self.trust(), self.kept()), (BOND_START['trust'], [CLAIM]))
        self.assertEqual(self.controller.snapshot()['error'], '')

    def trusted_a_little(self):
        """Not a stranger any more: a stranger who is lied to once no longer trusts enough to start a conversation
        (25 less 6 is under 20), and that rule stands here too."""
        for _ in range(2):
            self.profile.move_bond('trust', 10, 'They kept their word to you.')

    def test_they_may_bring_it_up_themselves_whatever_the_hour(self):
        self.trusted_a_little()
        self.say(CLAIM, landed='unmoved', trust='same', believed='unsure')
        self.controller.last_unprompted = time.monotonic()                    # they started talking only just now
        Finder.answer, Finder.line = (0, SHOWS), 'You told me you never shot a man who had given up. I watched you do it.'
        self.witness()
        self.look(3)
        self.assertEqual(len(Finder.openings), 1)
        self.assertIn('You have just realised that something Kaela told you was not true. They said: "' + CLAIM + '"', Finder.openings[0])
        self.assertIn('What has shown you otherwise: ' + SHOWS + '.', Finder.openings[0])
        self.assertIn('You may bring it up now, in your own manner, or keep it to yourself for the present.', Finder.openings[0])
        self.assertTrue(any('I watched you do it' in line for line in self.spoken()))
        self.look(3)
        self.assertEqual(len(Finder.openings), 1)                             # once

    def test_keeping_it_to_themselves_is_theirs_and_someone_who_no_longer_trusts_at_all_is_not_asked(self):
        self.trusted_a_little()
        self.say(CLAIM, landed='unmoved', trust='same', believed='unsure')
        said_so_far = len(self.spoken())
        Finder.answer, Finder.line = (0, SHOWS), ''
        self.witness()
        self.look(3)
        self.assertEqual((len(Finder.openings), len(self.spoken())), (1, said_so_far))   # they had the opening and said nothing
        self.say(OTHER, landed='unmoved', trust='same', believed='unsure')
        said_so_far = len(self.spoken())
        while self.trust() >= LOW_TRUST + LIE_STEPS[1]:
            self.profile.move_bond('trust', -5, 'They let you down.')
        Finder.answer, Finder.line = (0, 'her papers say Corellia'), 'So that was a lie too.'
        self.witness('Kaela showed the guard papers that named her a Corellian.', kind='conversation')
        self.look(3)
        self.assertLess(self.trust(), LOW_TRUST)
        self.assertEqual((len(Finder.openings), len(self.spoken())), (1, said_so_far))   # found out, counted, and nothing said

    def test_a_stranger_lied_to_once_no_longer_trusts_enough_to_bring_it_up(self):
        self.say(CLAIM, landed='unmoved', trust='same', believed='unsure')
        Finder.answer, Finder.line = (0, SHOWS), 'You lied to me.'
        self.witness()
        self.look(3)
        self.assertEqual(self.trust(), BOND_START['trust'] - LIE_STEPS[0])
        self.assertLess(self.trust(), LOW_TRUST)                              # the rule: below this they start nothing
        self.assertEqual(Finder.openings, [])


if __name__ == '__main__':
    unittest.main()
