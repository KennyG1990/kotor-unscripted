"""They speak first. Without being asked, the companion may start talking when something gives them an opening:
they have arrived somewhere new, the player has just finished talking with someone else, or it has been quiet
for a long while. Whether an opening is taken up is a roll, with a wait after anything was last said between
them; what they say, and whether they say anything at all, is theirs. What they say is said and kept as said."""
import json
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_alignment import DeedBridge, Judge, VIEW, written  # noqa: E402
from test_any_model import Line as Wire, reply  # noqa: E402
from test_build import Mind  # noqa: E402
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402

from kotor_player2.controller import (OPENING_CHANCE, OPENING_COOLDOWN, SILENCE_SECONDS, UNPROMPTED_SECONDS,  # noqa: E402
                                      Controller)
from kotor_player2.persona import opening_messages  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import LOW_TRUST, ProfileStore  # noqa: E402

LINE = 'I have been here before. It was not this quiet then.'


def who(**more):
    return dict(dict(name='Dessa', personality='', sheet=sheet(), history=[], memories=[], actual_build=None,
                     build=dict(class_name='scout', gender='female', skill_priority=[])), **more)


class Talker(Judge):
    """Stands in for Player2: a fixed line when given an opening, counted."""
    line, asked = LINE, []

    def speak_first(self, profile, occasion, recent=(), partner=''):
        Talker.asked.append((occasion, list(recent), partner))
        return Talker.line


class WhatTheyAreAsked(unittest.TestCase):
    def test_it_is_an_opening_not_an_order_and_silence_is_allowed(self):
        history = [dict(role='user', content='[A fight has just ended.]'), dict(role='assistant', content='You left me there.'),
                   dict(role='user', content='I know. I am sorry.')]
        system, user = (m['content'] for m in opening_messages(
            who(history=history), 'You have just come somewhere new with Kaela. Arrived at the Undercity on Taris.',
            ['Fought two rakghouls at the gate. All of them went down.'], 'Kaela'))
        self.assertIn('nobody has asked you anything', system)
        self.assertIn('silence is fine, and often better', system)
        self.assertIn('so that your partner has something to answer', system)
        self.assertIn('It is not advice, an instruction, a warning to stay sharp or an offer of help', system)
        self.assertIn('WHO YOU ARE', system)
        self.assertIn('WHAT HAS HAPPENED LATELY (oldest first)\n- Fought two rakghouls at the gate.', user)
        self.assertIn('THE LAST THINGS SAID BETWEEN YOU (oldest first)\n- You: You left me there.\n- Kaela: I know. I am sorry.', user)
        self.assertNotIn('[A fight has just ended.]', user)              # stage directions are not things that were said
        self.assertTrue(user.endswith('YOUR OPENING NOW\nYou have just come somewhere new with Kaela. Arrived at the Undercity on Taris.'))

    def test_the_call_gives_the_line_tidied_or_nothing_at_all(self):
        said = Player2Client(GAME_ID, opener=Wire(reply(json.dumps(dict(say='  The docks  again. '))))).speak_first(who(), 'x')
        self.assertEqual(said, 'The docks again.')
        self.assertEqual(Player2Client(GAME_ID, opener=Wire(reply(json.dumps(dict(say=''))))).speak_first(who(), 'x'), '')


class InPlay(unittest.TestCase):
    def setUp(self):
        Mind.calls, Judge.seen, Judge.view, Talker.line, Talker.asked = [], [], dict(VIEW), LINE, []
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID})
        self.profile.set_sheet(written())
        __import__('test_character_sheet').past_first_hour(self.profile)
        self.profile.mark_introduced()
        self.bridge = DeedBridge()
        self.controller = Controller(self.temp.name, self.profile, bridge=self.bridge, client_factory=Talker)
        self.controller._set(mode='player2')
        self.controller.chance = lambda: 0.0                     # every opening is taken up, unless a test says otherwise

    def tearDown(self):
        for pool in (self.controller.executor, self.controller.health_executor, self.controller.memory_executor):
            pool.shutdown(wait=True, cancel_futures=True)
        self.controller.close_memory()
        self.temp.cleanup()

    run_for = __import__('test_build').TheirBuildInTheRunningCompanion.run_for

    def here(self):
        """They have been here a while and nothing has been said for longer than the wait."""
        self.run_for()
        self.controller.last_spoken = time.monotonic() - OPENING_COOLDOWN - 1

    def arrive(self, where='the Undercity on Taris'):
        self.controller._memory().append('arrival', 'Arrived at ' + where + '.', how='saw')
        self.run_for(2)

    def spoken(self):
        return [c for c in self.bridge.guest.commands if c.startswith('coopsay ')]

    def test_on_arriving_somewhere_new_they_may_speak_and_it_is_said_and_kept_as_said(self):
        self.here()
        self.arrive()
        self.assertEqual(len(Talker.asked), 1)
        occasion, recent, partner = Talker.asked[0]
        self.assertEqual((occasion, partner), ('You have just come somewhere new with Kaela. Arrived at the Undercity on Taris.', 'Kaela'))
        self.assertIn('Arrived at the Undercity on Taris.', recent)
        self.assertEqual(self.spoken(), ['coopsay ' + LINE])
        self.assertEqual(self.profile.snapshot()['history'][-2:], [
            dict(role='user', content='[Nobody had spoken to you. You spoke first, about the place you had come to.]'),
            dict(role='assistant', content=LINE)])
        self.assertIn('"' + LINE + '"', [e['text'] for e in self.controller._memory().select(kinds=('said_self',))])
        self.assertEqual((self.controller.snapshot()['last_action'], self.controller.snapshot()['error']), ('They spoke first.', ''))

    def test_where_they_had_come_to_before_they_were_here_is_no_opening(self):
        self.controller._memory().append('arrival', 'Arrived at the Upper City on Taris.', how='saw')
        self.controller._memory().append('conversation', 'Carth said: "Keep your head down."', how='heard')
        self.here()
        self.run_for(2)
        self.assertEqual(Talker.asked, [])

    def test_after_the_player_has_finished_talking_with_someone_else_they_may_speak_of_what_they_heard(self):
        self.here()
        self.controller._memory().append('conversation', 'A Republic officer said: "The Sith are searching every apartment."', how='heard')
        self.controller._memory().append('conversation', 'Kaela said: "[Lie] We are only refugees."', how='heard')
        self.run_for(2)
        self.assertEqual(Talker.asked, [])                         # the talk may still be going on: not yet
        self.controller.heard_latest = (self.controller.heard_latest[0], float('-inf'))     # and now it has been over a while
        self.run_for(2)
        self.assertEqual(len(Talker.asked), 1)
        self.assertEqual(Talker.asked[0][0], 'Kaela has just finished talking with someone else. You were standing there and heard it:\n'
                         '- A Republic officer said: "The Sith are searching every apartment."\n- Kaela said: "[Lie] We are only refugees."')
        self.assertEqual(self.profile.snapshot()['history'][-2]['content'],
                         '[Nobody had spoken to you. You spoke first, about what you had just heard.]')

    def test_after_a_long_quiet_they_may_speak_and_not_again_at_once(self):
        self.here()
        self.controller.last_spoken = time.monotonic() - SILENCE_SECONDS - 1
        self.controller.last_silence = float('-inf')
        self.run_for(2)
        self.assertEqual(len(Talker.asked), 1)
        self.assertTrue(Talker.asked[0][0].startswith('Neither of you has said anything for some minutes.'))
        self.run_for(3)
        self.assertEqual(len(Talker.asked), 1)

    def test_an_opening_the_roll_passes_over_is_gone(self):
        self.assertTrue(all(0 < chance < 1 for chance in OPENING_CHANCE.values()))
        self.here()
        self.controller.chance = lambda: 0.99
        self.arrive()
        self.controller.chance = lambda: 0.0
        self.run_for(2)
        self.assertEqual(Talker.asked, [])
        self.arrive('the Lower City on Taris')                     # a new place is a new opening
        self.assertEqual(len(Talker.asked), 1)

    def test_no_more_than_once_an_hour(self):
        # The rule: they do not start talking more than once an hour.
        self.assertEqual(UNPROMPTED_SECONDS, 3600)
        self.here()
        self.arrive()
        self.assertEqual(len(Talker.asked), 1)
        self.controller.last_spoken = time.monotonic() - OPENING_COOLDOWN - 1       # the short wait is over; the hour is not
        self.arrive('the Lower City on Taris')
        self.assertEqual(len(Talker.asked), 1)
        self.controller.last_unprompted = time.monotonic() - UNPROMPTED_SECONDS - 1  # an hour on
        self.controller.last_spoken = time.monotonic() - OPENING_COOLDOWN - 1
        self.arrive('the Undercity gate')
        self.assertEqual(len(Talker.asked), 2)

    def test_a_line_about_a_deed_or_a_fight_uses_up_the_hour_too(self):
        self.here()
        self.controller._take_appraisal(dict(shift=-8, partner='Kaela', happened=['Kaela shot the deserter.'], module='tar_m02ac'),
                                        dict(VIEW, matters=3))
        self.assertEqual(self.spoken(), ['coopsay ' + VIEW['say']])
        self.controller.last_spoken = time.monotonic() - OPENING_COOLDOWN - 1
        self.arrive()
        self.assertEqual(Talker.asked, [])

    def test_not_soon_after_anything_was_said_between_them(self):
        self.run_for()
        self.controller.last_spoken = time.monotonic() - 5
        self.arrive()
        self.assertEqual(Talker.asked, [])

    def test_the_player_speaking_starts_the_wait_again(self):
        self.here()
        before = self.controller.last_spoken
        self.controller._chat('Hello.')
        self.assertGreater(self.controller.last_spoken, before)
        self.run_for(2)
        self.arrive()
        self.assertEqual(Talker.asked, [])

    def test_with_nothing_to_say_nothing_is_said_or_kept(self):
        Talker.line = ''
        self.here()
        before = len(self.profile.snapshot()['history'])
        self.arrive()
        self.assertEqual((len(Talker.asked), self.spoken(), len(self.profile.snapshot()['history'])), (1, [], before))
        self.assertEqual(self.controller.snapshot()['last_action'], 'They had an opening to speak and let it pass.')

    def test_someone_who_does_not_trust_the_player_starts_no_conversation(self):
        self.profile.move_bond('trust', -6, 'They lied to you.')            # a stranger caught in one lie: 25 to 19
        self.assertLess(self.profile.snapshot()['bond']['trust'], LOW_TRUST)
        self.here()
        self.arrive()
        self.assertEqual((Talker.asked, self.spoken()), ([], []))
        self.profile.move_bond('trust', 3, 'They owned up.')                # back over the line, and they may again
        self.controller.last_spoken = time.monotonic() - OPENING_COOLDOWN - 1
        self.arrive('the Lower City on Taris')
        self.assertEqual(len(Talker.asked), 1)

    def test_never_when_it_is_not_their_place_to(self):
        self.assertEqual(self.profile.snapshot()['speaks_first'], 'sometimes')
        with self.assertRaises(ValueError):
            self.profile.configure({'speaks_first': 'always'})
        self.here()
        self.profile.configure({'speaks_first': 'never'})          # the player turned it off
        self.arrive('place one')
        self.profile.configure({'speaks_first': 'sometimes'})
        self.controller.unanswered = ['Wait.']                      # the player is waiting on an answer
        self.arrive('place two')
        self.controller.unanswered = []
        self.run_for(2)
        self.controller.last_spoken = time.monotonic() - OPENING_COOLDOWN - 1
        self.controller.talk = dict(phase='typing')                 # the conversation screen is open
        self.arrive('place three')
        self.controller.talk = None
        self.controller._set(mode='scripted')                       # Player2 is not driving them
        self.arrive('place four')
        self.controller._set(mode='player2')
        self.controller.client_factory = Judge                      # a mind that cannot be given an opening
        self.arrive('place five')
        self.assertEqual((Talker.asked, self.controller.snapshot()['error']), ([], ''))


if __name__ == '__main__':
    unittest.main()
