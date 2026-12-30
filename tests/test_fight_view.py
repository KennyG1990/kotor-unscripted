"""After a fight they have come through, the companion forms its own view of it: how it went, how the player
fought, whether they were looked out for. It is the same private judgement they form of a deed the game counts,
and it does the same things: it goes into their record, it may be said aloud, it moves trust and regard by how
much it mattered, and it can leave a mark on where they stand. Only fights that end while they are here are
judged, and never more than one a minute."""
import copy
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

from kotor_player2.controller import FIGHT_VIEW_SECONDS, Controller  # noqa: E402
from kotor_player2.persona import appraisal_messages  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

FIGHT = 'Fought two Sith Troopers at the docks. All of them went down. Dessa fell during it. Kaela came out of it at 31 of 40 health.'
AFTER = dict(touches='"Nobody gets left behind while I can still carry them" - went against it', feeling='disapprove', matters=3,
             thought='I went down and she kept shooting. Nobody came for me.', shaken='no', toward='neither',
             say='Next time I fall, you look round.')


def who():
    return dict(name='Dessa', personality='', sheet=sheet(), history=[], memories=[], actual_build=None,
                build=dict(class_name='scout', gender='female', skill_priority=[]))


class Fighter(Judge):
    """Stands in for Player2: a fixed view of a fight, counted."""
    view = dict(AFTER)

    def after_fight(self, profile, happened, partner=''):
        Judge.seen.append(('fight', list(happened), partner))
        return copy.deepcopy(Fighter.view)


class Crowded(Fighter):
    """The minute's calls are full the first time they are asked (or the day's share is, when minute is False)."""
    refusals, minute = 1, True

    def after_fight(self, profile, happened, partner=''):
        if Crowded.refusals:
            Crowded.refusals -= 1
            from kotor_player2.budget import OverBudget
            raise OverBudget('Player2 call limit reached (6 a minute for all companions); companion_appraisal was not made.',
                             minute=Crowded.minute)
        return Fighter.after_fight(self, profile, happened, partner)


class WhatIsAskedAfterAFight(unittest.TestCase):
    def test_it_is_asked_as_a_fight_they_were_in_and_judged_as_themselves(self):
        system, user = (m['content'] for m in appraisal_messages(who(), ['Kaela said: "Take them."', FIGHT], 'Kaela', 0, 'fight'))
        self.assertTrue(system.startswith('A fight has just ended, and you were in it.'))
        self.assertIn('how your travelling partner fought and whether they looked out for you', system)
        self.assertIn('about how your travelling partner handled the fight', system)
        self.assertIn('If you yourself were hurt or went down, weigh what your partner did about it', system)
        self.assertIn('After most fights there is nothing that needs saying', system)
        self.assertIn('WHO YOU ARE', system)
        self.assertTrue(user.startswith('THE FIGHT, AND WHAT LED UP TO IT (oldest first)\n- Kaela said: "Take them."\n- Fought two'))
        self.assertNotIn("galaxy's own measure", user)        # no deed was counted; nothing is said of light or dark

    def test_a_deed_is_still_asked_about_as_it_always_was(self):
        system, user = (m['content'] for m in appraisal_messages(who(), ['x'], 'Kaela', -8))
        self.assertTrue(system.startswith('Something has just happened in front of you.'))
        self.assertIn('about what your travelling partner did', system)
        self.assertNotIn('After most fights', system)
        self.assertIn('WHAT JUST HAPPENED IN FRONT OF YOU', user)

    def test_the_call_gives_the_same_checked_judgement(self):
        wire = Wire(reply(json.dumps(dict(AFTER, matters=9))))
        got = Player2Client(GAME_ID, opener=wire).after_fight(who(), [FIGHT], 'Kaela')
        self.assertEqual((got['feeling'], got['matters'], got['say']), ('disapprove', 3, AFTER['say']))
        self.assertIn('A fight has just ended', wire.sent[0]['payload']['messages'][0]['content'])


class InPlay(unittest.TestCase):
    def setUp(self):
        Mind.calls, Judge.seen, Judge.view, Fighter.view = [], [], dict(VIEW), dict(AFTER)
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID})
        self.profile.set_sheet(written())
        __import__('test_character_sheet').fought_lately(self.profile)
        self.profile.mark_introduced()
        self.bridge = DeedBridge()
        self.controller = Controller(self.temp.name, self.profile, bridge=self.bridge, client_factory=Fighter)
        self.controller._set(mode='player2')

    def tearDown(self):
        for pool in (self.controller.executor, self.controller.health_executor, self.controller.memory_executor):
            pool.shutdown(wait=True, cancel_futures=True)
        self.controller.close_memory()
        self.temp.cleanup()

    run_for = __import__('test_build').TheirBuildInTheRunningCompanion.run_for

    def a_fight(self, text=FIGHT):
        self.controller._memory().append('fight', text, how='saw')
        self.run_for(2)

    def fights(self):
        return [call for call in Judge.seen if call[0] == 'fight']

    def texts(self, kind):
        return [e['text'] for e in self.controller._memory().select(kinds=(kind,), newest_first=False)]

    def test_a_fight_from_before_they_were_here_is_not_judged(self):
        self.controller._memory().append('fight', 'Fought a Sith Trooper on the bridge.', how='saw')
        self.run_for(2)
        self.assertEqual(self.fights(), [])

    def test_a_fight_that_ends_while_they_are_here_is_judged_with_what_led_up_to_it(self):
        self.run_for()
        self.controller._memory().append('conversation', 'Kaela said: "Take them."', how='heard')
        self.a_fight()
        self.assertEqual(len(self.fights()), 1)
        _, happened, partner = self.fights()[0]
        self.assertEqual((happened, partner), (['Kaela said: "Take them."', FIGHT], 'Kaela'))
        self.assertEqual(self.controller.snapshot()['last_action'], 'They disapproved of how the fight went.')
        self.assertEqual(self.controller.snapshot()['error'], '')

    def test_what_led_up_to_it_begins_after_the_fight_before(self):
        # Seen 2026-11-19 on gpt-oss-120b: the Manaan fight was asked with the Tatooine one before it, where they went
        # down, and they judged that one again.
        self.run_for()
        self.controller._memory().append('fell', 'Dessa went down in the fight.', how='saw')
        self.a_fight('Fought a Sith Trooper on Tatooine. All of them went down. Dessa fell during it.')
        self.controller.last_fight_view = float('-inf')
        self.controller._memory().append('conversation', 'Kaela said: "Manaan, then."', how='heard')
        self.a_fight('Fought a Tuk\'ata on Manaan. All of them went down.')
        _, happened, _ = self.fights()[-1]
        self.assertEqual(happened, ['Kaela said: "Manaan, then."', 'Fought a Tuk\'ata on Manaan. All of them went down.'])

    def test_whether_they_went_down_themselves_is_said_from_the_game_record(self):
        # Seen 2026-11-22 on gpt-oss-120b: after fights nobody fell in, "Explorer1 ran off while I lay broken".
        self.run_for()
        for fell, said in (([], 'You yourself did not go down in it.'), (['Dessa'], 'You yourself went down in it.')):
            self.controller.last_fight_view = float('-inf')
            self.controller._memory().append('fight', 'Fought a Sith Trooper.', how='saw', source=dict(fell=fell))
            self.run_for(2)
            self.assertEqual(self.fights()[-1][1][-1], said)

    def test_an_older_memory_that_bears_on_the_fight_is_set_before_them(self):
        # SPEC-912 for the companion (compiler.py, stage 2b): a life call's memory is searched from its own
        # situation, not only the last few lines.
        record = self.controller._memory()
        record.append('fell', 'Dessa went down in the fight on Taris and Kaela ran on without her.', how='saw')
        for n in range(8):
            record.append('conversation', f'A stranger said: "Nice weather, number {n}."', how='heard')
        profile = dict(self.profile.snapshot(), long_memory='keyword', played=999)
        situation = ['Fought two Sith Troopers at the docks. All of them went down. Dessa fell during it.']
        got = self.controller._evidence(profile, situation)
        self.assertEqual(len(got), 1)
        self.assertIn('Kaela ran on without her', got[0])
        self.assertIn('you saw this', got[0])
        self.assertEqual(self.controller._evidence(dict(profile, long_memory='off'), situation), [])
        # Shown to the call, and in the briefing under its own heading.
        seen = []
        self.controller._evidenced(lambda p, *a: seen.append((p.get('_evidence'), a)), profile, situation, 'x', 'Kaela')
        self.assertEqual(seen, [(got, ('x', 'Kaela'))])
        from kotor_player2.persona import briefing
        self.assertIn('WHAT YOU REMEMBER THAT BEARS ON THIS', briefing(dict(profile, _evidence=got)))
        self.assertNotIn('WHAT YOU REMEMBER THAT BEARS ON THIS', briefing(profile))
        # What the call already shows is not shown twice, and a fault leaves the call as it was.
        self.assertEqual(self.controller._evidence(profile, situation + ['Dessa went down in the fight on Taris and Kaela ran '
                                                                        'on without her.']), [])
        self.controller._evidence = lambda *a: 1 / 0
        seen.clear()
        self.controller._evidenced(lambda p, *a: seen.append(p.get('_evidence')), profile, situation)
        self.assertEqual(seen, [None])

    def test_their_view_goes_into_their_record_and_what_they_say_is_said(self):
        self.run_for()
        self.a_fight()
        self.assertIn('Dessa thought, after the fight: "I went down and she kept shooting. Nobody came for me."', self.texts('opinion'))
        self.assertIn('coopsay Next time I fall, you look round.', self.bridge.guest.commands)
        self.assertEqual(self.profile.snapshot()['history'][-2:], [dict(role='user', content='[A fight has just ended.]'),
                                                                   dict(role='assistant', content='Next time I fall, you look round.')])

    def test_it_moves_regard_and_trust_by_how_much_it_mattered_with_the_fight_as_the_cause(self):
        self.run_for()
        self.a_fight()
        bond = self.profile.snapshot()['bond']
        self.assertEqual((bond['regard'], bond['trust']), (47, 23))
        self.assertTrue(bond['moves'][0]['cause'].startswith('You came through a fight with Kaela: Fought two Sith Troopers'))
        self.assertEqual(self.profile.snapshot()['alignment']['value'], 78)     # judged, and their stand not moved by it

    def test_within_the_hour_a_fight_that_changed_little_is_judged_and_kept_to_themselves(self):
        # The rule: they do not start talking more than once an hour, unless something has just happened
        # that changed their view of the player substantially.
        Fighter.view = dict(AFTER, matters=2)
        self.run_for()
        self.controller.last_unprompted = time.monotonic() - 60          # they began talking a minute ago
        self.a_fight()
        self.assertEqual(len(self.fights()), 1)
        self.assertTrue(any('after the fight' in text for text in self.texts('opinion')))      # the view is still theirs
        self.assertEqual(self.profile.snapshot()['bond']['regard'], 48)                         # and still counts
        self.assertFalse(any(c.startswith('coopsay') for c in self.bridge.guest.commands))      # but nothing is said
        self.assertTrue(self.controller.snapshot()['last_action'].endswith('They kept what they made of it to themselves.'))
        self.assertNotEqual(self.profile.snapshot()['history'][-1:], [dict(role='assistant', content=AFTER['say'])])

    def test_a_fight_that_mattered_as_much_as_anything_can_is_spoken_of_whatever_the_hour(self):
        self.run_for()
        self.controller.last_unprompted = time.monotonic() - 60
        self.a_fight()                                                   # AFTER: matters 3
        self.assertIn('coopsay Next time I fall, you look round.', self.bridge.guest.commands)

    def test_so_is_one_that_shook_where_they_stand(self):
        Fighter.view = dict(AFTER, matters=1, shaken='troubled', toward='darker')
        self.run_for()
        self.controller.last_unprompted = time.monotonic() - 60
        self.a_fight()
        self.assertIn('coopsay Next time I fall, you look round.', self.bridge.guest.commands)

    def test_a_fight_they_thought_well_of_draws_them_closer(self):
        Fighter.view = dict(AFTER, feeling='approve', matters=2, thought='She covered me the whole way.', say='')
        self.run_for()
        self.a_fight()
        bond = self.profile.snapshot()['bond']
        self.assertEqual((bond['regard'], bond['trust']), (52, 25))
        self.assertEqual(self.controller.snapshot()['last_action'], 'They approved of how the fight went.')
        self.assertFalse(any(c.startswith('coopsay') for c in self.bridge.guest.commands))    # nothing to say: nothing said

    def test_no_more_than_one_view_a_minute_and_the_fight_passed_over_is_not_come_back_to(self):
        self.assertGreaterEqual(FIGHT_VIEW_SECONDS, 30)
        self.run_for()
        self.a_fight()
        self.a_fight('Fought a Sith Trooper at the docks. All of them went down.')
        self.assertEqual(len(self.fights()), 1)
        self.controller.last_fight_view = float('-inf')        # the minute has passed
        self.run_for(2)
        self.assertEqual(len(self.fights()), 1)                # the one passed over stays passed over
        self.a_fight('Fought a rancor in the sewers.')
        self.assertEqual(len(self.fights()), 2)

    def test_a_view_the_minute_had_no_room_for_is_asked_again_with_what_they_saw_then(self):
        # Seen 2026-11-19 in the explorer on gpt-oss-120b: the minute's calls were full when a fight ended, and the
        # view of it was lost. Now it waits, and is asked once there is room.
        Crowded.refusals, Crowded.minute = 1, True
        self.controller.client_factory = Crowded
        self.run_for()
        self.controller._memory().append('conversation', 'Kaela said: "Take them."', how='heard')
        self.a_fight()
        self.assertEqual(self.fights(), [])
        self.assertTrue(self.controller.snapshot()['last_action'].startswith('They formed no view of what just happened'))
        waiting = self.controller.appraise_again
        self.assertIsNotNone(waiting)
        self.run_for(2)
        self.assertEqual(self.fights(), [])                        # not before the minute has had time to clear
        waiting['at'] = 0
        self.controller._memory().append('conversation', 'Kaela said: "Onward."', how='heard')   # said since
        self.run_for(2)
        self.assertEqual(self.fights(), [('fight', ['Kaela said: "Take them."', FIGHT], 'Kaela')])   # what they saw then
        self.assertIn('Dessa thought, after the fight: "I went down and she kept shooting. Nobody came for me."', self.texts('opinion'))
        self.assertIsNone(self.controller.appraise_again)

    def test_turned_away_for_the_day_or_too_long_ago_it_is_not_asked_again(self):
        Crowded.refusals, Crowded.minute = 1, False                # the day's share, not the minute
        self.controller.client_factory = Crowded
        self.run_for()
        self.a_fight()
        self.assertIsNone(self.controller.appraise_again)
        Crowded.refusals, Crowded.minute = 2, True
        self.controller.last_fight_view = float('-inf')
        self.a_fight('Fought a rancor in the sewers.')
        self.controller.appraise_again['at'] = 0
        self.run_for(2)                                            # asked again, and turned away again
        self.assertEqual(self.fights(), [])
        waiting = self.controller.appraise_again
        self.assertIsNotNone(waiting)
        waiting['at'], waiting['until'] = 0, time.monotonic() - 1  # the moment has passed
        self.run_for(2)
        self.assertEqual(self.fights(), [])
        self.assertIsNone(self.controller.appraise_again)

    def test_a_deed_the_game_counted_is_judged_before_the_fight_it_came_with(self):
        self.run_for()
        self.bridge.partner -= 8
        self.a_fight()
        self.assertEqual([call[0] for call in Judge.seen][:1], ['appraise'])

    def test_without_player2_or_with_a_mind_that_cannot_be_asked_nothing_is_formed_and_nothing_breaks(self):
        self.controller._set(mode='scripted')
        self.run_for()
        self.a_fight()
        self.assertEqual(self.fights(), [])
        self.controller.client_factory = Judge                 # an older stand-in with no view of fights
        self.controller._set(mode='player2')
        self.controller.last_fight_view = float('-inf')
        self.a_fight('Fought a rancor in the sewers.')
        self.assertEqual((self.fights(), self.controller.snapshot()['error']), ([], ''))


if __name__ == '__main__':
    unittest.main()
