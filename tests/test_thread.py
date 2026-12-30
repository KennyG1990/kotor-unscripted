"""The hidden answer (design of 2026-11-14): what really happened in the one matter of their
life they most want to know is written once and kept from the player and from them. It is found out in pieces, each
released only at a real moment of the game, never two close together. They word each discovery themselves; they
cannot invent the answer, because it exists, nor give away what is not released, because it is not in front of them.
It ends in learning what happened, never in meeting anyone."""
import json
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_any_model import Line as Wire, reply  # noqa: E402
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402
from test_goal import Dreamer, InTheGame, Picks, REACH  # noqa: E402
from test_life import who  # noqa: E402

from kotor_player2 import thread as threads  # noqa: E402
from kotor_player2.controller import THREAD_TRUST  # noqa: E402
from kotor_player2.persona import briefing  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from kotor_player2.timeline import journey_part  # noqa: E402

ABOUT = 'the fate of the Telos garrison'
PIECES = ['The garrison was ordered off Telos two days before the bombing, on sealed orders.',
          'Its transport never reached the fleet: it was logged as lost with all hands in the Serroco lanes.',
          'The loss was an ambush. One escape pod was launched and picked up by a hospital ship.',
          'The man in that pod was not her brother. He died with the transport, at his post.']
WRITTEN = dict(about=ABOUT, pieces=PIECES)


def thread(found=0, **more):
    return threads.clean_thread(dict(WRITTEN, found=found, how=['from talk you caught on arriving on Taris'] * found, **more))


class Rolls:
    def __init__(self, roll=0.0):
        self.roll = roll

    def random(self):
        return self.roll


class TheShapeOfIt(unittest.TestCase):
    def test_it_is_three_or_four_pieces_about_something(self):
        got = threads.check_thread(dict(about='  the fate of  the Telos garrison. ', pieces=[' ' + p + ' ' for p in PIECES]))
        self.assertEqual(got, WRITTEN)
        for junk in (None, 'x', {}, dict(about=ABOUT), dict(about=ABOUT, pieces=PIECES[:2]), dict(about=ABOUT, pieces=PIECES + ['One more piece of it.']),
                     dict(about='', pieces=PIECES), dict(about=ABOUT, pieces=PIECES[:3] + [7]), dict(about=ABOUT, pieces=PIECES[:3] + ['short'])):
            with self.assertRaises(ValueError):
                threads.check_thread(junk)
        self.assertIsNone(threads.clean_thread(dict(about=ABOUT, pieces='all of it')))
        self.assertEqual(threads.clean_thread(dict(WRITTEN, found=9))['found'], 4)

    def test_it_is_written_by_an_author_who_is_held_to_the_agreed_limits(self):
        system, user = (m['content'] for m in threads.thread_messages(who()))
        self.assertIn('You are the author of the person described below', system)
        self.assertIn('They do not know it.', system)
        self.assertIn('It ends in knowing what happened, never in a meeting', system)
        self.assertIn('Nothing about Revan, Malak, the Jedi Council or how the war ends', system)
        self.assertIn('Send them nowhere: no piece says where to go or what to do next', system)
        self.assertIn('as a short noun phrase with no name and no pronoun in it', system)
        self.assertIn('WHO YOU ARE', system)
        self.assertIn('She left a wounded officer behind', system)        # the author is shown their secret; nobody else is

    def test_the_call_gives_it_checked_and_a_broken_one_is_a_failure(self):
        client = Player2Client(GAME_ID, opener=Wire(reply(json.dumps(WRITTEN))))
        self.assertEqual(client.write_thread(who()), WRITTEN)
        broken = reply(json.dumps(dict(about=ABOUT, pieces=PIECES[:1])))
        with self.assertRaises(Player2Error):
            Player2Client(GAME_ID, opener=Wire(broken, broken, broken)).write_thread(who())


class WhenAPieceComes(unittest.TestCase):
    def test_only_at_a_moment_of_a_kind_that_can_bring_one_and_then_by_a_roll(self):
        waiting = thread(written=0)
        for event in threads.CHANCE:
            self.assertTrue(threads.may_release(Rolls(), waiting, event, 3600), event)
        for event in ('fight', 'fell', 'deed', 'level', 'time', 'look', 'refused'):
            self.assertFalse(threads.may_release(Rolls(), waiting, event, 3600), event)   # fights are too many to be moments
        self.assertFalse(threads.may_release(Rolls(0.99), waiting, 'arrival', 3600))
        self.assertFalse(threads.may_release(Rolls(), None, 'arrival', 3600))

    def test_not_before_it_has_lain_a_while_and_never_close_on_the_piece_before(self):
        self.assertFalse(threads.may_release(Rolls(), thread(written=100), 'arrival', 100 + threads.FIRST_MINUTES * 60 - 1))
        self.assertTrue(threads.may_release(Rolls(), thread(written=100), 'arrival', 100 + threads.FIRST_MINUTES * 60))
        one = thread(1, last=5000)
        self.assertFalse(threads.may_release(Rolls(), one, 'arrival', 5000 + threads.APART_MINUTES * 60 - 1))
        self.assertTrue(threads.may_release(Rolls(), one, 'arrival', 5000 + threads.APART_MINUTES * 60))
        self.assertFalse(threads.may_release(Rolls(), thread(4), 'arrival', 10 ** 6))     # all of it is found

    def test_how_they_came_by_it_is_the_moment_that_really_happened(self):
        self.assertEqual(threads.how_words('arrival', dict(planet='Taris')), 'from talk you caught on arriving on Taris')
        self.assertEqual(threads.how_words('skill', dict(skill='computeruse')), 'from what your slicing turned up just now')
        self.assertEqual(threads.how_words('joined', dict(joined='Carth')), 'from something Carth said in passing on joining you')
        self.assertIn('now that something you wanted has come about', threads.how_words('met', {}))


class WhatIsInFrontOfThem(unittest.TestCase):
    def test_nothing_of_it_until_a_piece_is_released_and_then_only_what_is(self):
        self.assertEqual(threads.thread_lines(thread()), [])
        self.assertEqual(threads.thread_lines(None), [])
        one = '\n'.join(threads.thread_lines(thread(1)))
        self.assertIn('WHAT YOU HAVE FOUND OUT ON THIS JOURNEY ABOUT THE FATE OF THE TELOS GARRISON', one)
        self.assertIn('- ' + PIECES[0] + ' (You learned it from talk you caught on arriving on Taris.)', one)
        self.assertIn('You know no more of it than is written here, and you do not guess at the rest as if you knew', one)
        self.assertIn('There is more to it that you do not know yet.', one)
        for unreleased in PIECES[1:]:
            self.assertNotIn(unreleased, one)
        whole = '\n'.join(threads.thread_lines(thread(4)))
        self.assertIn('That settles it: you know now what happened.', whole)
        self.assertIn(PIECES[3], whole)

    def test_their_briefing_never_holds_what_is_not_released(self):
        for found in range(5):
            text = briefing(who(thread=thread(found)))
            for at, piece in enumerate(PIECES):
                self.assertEqual(piece in text, at < found, (found, at))
        self.assertNotIn('FOUND OUT', briefing(who()))

    def test_they_word_the_discovery_and_the_player_is_told_only_that_there_was_one(self):
        occasion = threads.learned_occasion(thread(2), 'Kaela')
        self.assertIn('You have just learned something about the fate of the Telos garrison, from talk you caught on arriving on Taris. '
                      'It is this: ' + PIECES[1], occasion)
        self.assertIn('What you knew of it before: ' + PIECES[0], occasion)
        self.assertIn('It is yours to tell Kaela or to keep.', occasion)
        self.assertIn('Add nothing to what you learned as if you knew it.', occasion)
        self.assertNotIn(PIECES[2], occasion)
        self.assertIn('That settles it: you know now what happened.', threads.learned_occasion(thread(4), 'Kaela'))
        self.assertEqual(threads.learned_notice('Dessa', thread(1)), 'Dessa has learned something about the fate of the Telos garrison.')
        self.assertEqual(threads.settled_notice('Dessa', thread(4)), 'Dessa knows now what happened: the fate of the Telos garrison.')
        self.assertLessEqual(len(threads.learned_notice('Wrenavodaria', dict(about='x' * threads.ABOUT_LENGTH))), 96)
        self.assertEqual(threads.learned_record('Dessa', thread(1)),
                         'Dessa learned something about the fate of the Telos garrison, from talk you caught on arriving on Taris: ' + PIECES[0])


class Kept(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.set_sheet(sheet())

    def tearDown(self):
        self.temp.cleanup()

    def test_it_is_written_once_and_found_a_piece_at_a_time(self):
        self.profile.add_played(300)
        self.assertEqual(self.profile.set_thread(WRITTEN)['written'], 300)
        self.assertIsNone(self.profile.set_thread(dict(WRITTEN, about='something else')))
        self.assertIsNone(ProfileStore(Path(self.temp.name) / 'other.json').set_thread('all of it'))
        self.profile.add_played(900)
        now = self.profile.thread_found('from talk you caught on arriving on Taris')
        self.assertEqual((now['found'], now['how'], now['last']), (1, ['from talk you caught on arriving on Taris'], 1200))
        for _ in range(3):
            self.profile.thread_found('x')
        self.assertIsNone(self.profile.thread_found('x'))
        kept = ProfileStore(self.profile.path).snapshot()['thread']
        self.assertEqual((kept['found'], kept['pieces']), (4, PIECES))

    def test_a_new_person_has_none_and_it_is_part_of_where_the_journey_stands(self):
        self.profile.set_thread(WRITTEN)
        self.assertIn('thread', journey_part(self.profile.snapshot()))      # a save loaded takes back what they had learned since
        self.profile.set_sheet(sheet())
        self.assertIsNone(self.profile.snapshot()['thread'])


class Author(Dreamer):
    """Stands in for Player2: writes the hidden answer when asked, and keeps count."""
    wrote, fails_writing = 0, False

    def write_thread(self, profile):
        Author.wrote += 1
        if Author.fails_writing:
            raise Player2Error('Player2 did not answer.')
        return dict(WRITTEN)


class InPlay(InTheGame):
    def setUp(self):
        super().setUp()
        Author.wrote, Author.fails_writing = 0, False
        self.controller.client_factory = Author
        self.controller.thread_rng = self.rolls = Rolls()
        self.controller.last_thread_try = float('-inf')        # the mind before this one could not be asked
        self.rng.roll = 0.99                                    # no want arises in these

    def written(self):
        self.later_look(2)
        self.profile.add_played(threads.FIRST_MINUTES * 60)
        return self.profile.snapshot()['thread']

    def thread(self):
        return self.profile.snapshot()['thread']

    def test_it_is_written_once_after_they_have_introduced_themselves_and_nobody_is_told(self):
        self.later_look(3)
        self.assertEqual((Author.wrote, self.thread()['pieces'], self.thread()['found']), (1, PIECES, 0))
        self.assertEqual(self.shown, [])
        self.assertNotIn('garrison', briefing(self.profile.snapshot()))

    def test_unwritten_it_is_asked_for_again_later_and_not_before_they_are_introduced(self):
        Author.fails_writing = True
        self.later_look(2)
        self.assertEqual((Author.wrote, self.thread()), (1, None))
        Author.fails_writing = False
        self.controller.last_thread_try -= 120
        self.later_look(2)
        self.assertIsNotNone(self.thread())
        self.profile.set_sheet(sheet())
        self.controller.last_thread_try, self.controller.last_think = float('-inf'), float('inf')
        self.later_look(2)
        self.assertIsNone(self.thread())                        # not introduced yet

    def test_a_real_moment_brings_them_a_piece_and_they_are_given_the_opening_to_speak_of_it(self):
        self.written()
        self.bridge.module = 'tar_m02aa'
        self.later_look(4)
        now = self.thread()
        self.assertEqual((now['found'], now['how']), (1, ['from talk you caught on arriving on Taris']))
        self.assertIn(f'{self.name} has learned something about the fate of the Telos garrison.', self.shown)
        self.assertFalse([line for line in self.shown if 'sealed orders' in line])            # the player is not told what
        self.assertIn(f'{self.name} learned something about the fate of the Telos garrison, from talk you caught on arriving on Taris: ' + PIECES[0],
                      self.noted())
        occasion = Dreamer.spoken[-1][0]
        self.assertIn('It is this: ' + PIECES[0], occasion)
        self.assertNotIn(PIECES[1], occasion)
        self.assertEqual(self.profile.snapshot()['history'][-2]['content'],
                         '[Nobody had spoken to you. You spoke first, about something you had just learned about your own past.]')
        self.assertIn(PIECES[0], briefing(self.profile.snapshot()))
        self.assertNotIn(PIECES[1], briefing(self.profile.snapshot()))

    def test_never_two_close_together_and_not_when_the_roll_fails(self):
        self.written()
        self.bridge.module = 'tar_m02aa'
        self.later_look(2)
        self.bridge.module = 'tat_m17aa'
        self.later_look(2)
        self.assertEqual(self.thread()['found'], 1)
        self.profile.add_played(threads.APART_MINUTES * 60)
        self.rolls.roll = 0.99
        self.happens('skill', skill='computeruse')
        self.assertEqual(self.thread()['found'], 1)
        self.rolls.roll = 0.0
        self.happens('skill', skill='computeruse')
        self.assertEqual((self.thread()['found'], self.thread()['how'][1]), (2, 'from what your slicing turned up just now'))

    def test_a_fight_brings_nothing(self):
        self.written()
        self.fight()
        self.later_look(2)
        self.assertEqual(self.thread()['found'], 0)

    def test_the_last_piece_settles_it_and_earns_trust_with_its_cause(self):
        self.written()
        before = self.profile.snapshot()['bond']['trust']
        for event, more in (('skill', dict(skill='security')), ('joined', dict(joined='Carth')), ('skill', dict(skill='repair')),
                            ('joined', dict(joined='Mission'))):
            self.happens(event, **more)
            self.profile.add_played(threads.APART_MINUTES * 60)
        self.later_look(8)
        self.assertEqual(self.thread()['found'], 4)
        earned = [m for m in self.profile.snapshot()['bond']['moves'] if 'You learned what happened' in m['cause']]
        self.assertEqual((len(earned), earned[0]['now'] - earned[0]['was']), (1, THREAD_TRUST))
        self.assertGreaterEqual(self.profile.snapshot()['bond']['trust'], before + THREAD_TRUST)
        self.assertIn(f'{self.name} knows now what happened: the fate of the Telos garrison.', self.shown)
        self.assertIn('That settles it: you know now what happened.', briefing(self.profile.snapshot()))
        self.happens('skill', skill='security')
        self.assertEqual(self.thread()['found'], 4)

    def test_a_want_met_is_such_a_moment(self):
        self.written()
        self.given(REACH)
        self.bridge.module = 'tat_m17aa'
        self.later_look(5)
        self.assertGreaterEqual(self.thread()['found'], 1)

    def test_a_mind_that_cannot_write_it_is_not_asked(self):
        self.controller.client_factory = Dreamer
        self.later_look(2)
        self.assertIsNone(self.thread())


if __name__ == '__main__':
    unittest.main()
