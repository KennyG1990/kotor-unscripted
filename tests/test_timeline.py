"""Their memory is tied to the save file (the owner, 2026-11-14). Different saves must not bleed into each other; the
companion stays with the player through the whole of a save file; it survives crashes and reloads. His case: ten hours
played with no save, then a crash: the game comes back ten hours earlier, and a companion kept outside the game would
believe they were ten hours further on.

So their state is kept again at every change, stamped with the game's own seconds played, on the branch of the journey
it belongs to. When the game says it stands somewhere else, they are put back to how that point can see them."""
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_character_sheet import sheet, temp_dir  # noqa: E402
from test_goal import Dreamer, Picks, STAND, WHY  # noqa: E402
from test_plan import InPlay  # noqa: E402

from kotor_player2 import goal as goals  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from kotor_player2.record import Record  # noqa: E402
from kotor_player2.timeline import KEPT_ACROSS, NEW_GAME_SECONDS, Timeline, journey_part, what_happened  # noqa: E402

HOUR = 3600
OURS = ('ab12cd34', 3)


def known(branch):
    return branch in (1, 2, 3)


class WhereTheGameStands(unittest.TestCase):
    def test_by_the_clock_alone_when_the_engine_marks_no_saves(self):
        self.assertEqual(what_happened(700, 600, None, OURS, known), ('on', None))
        self.assertEqual(what_happened(599, 600, None, OURS, known), ('on', None))             # a second's wobble is not a load
        self.assertEqual(what_happened(600, 600 + 10 * HOUR, None, OURS, known), ('load', 3))    # ten hours, no save, a crash
        self.assertEqual(what_happened(5, 600, None, OURS, known), ('new', None))              # back at the very beginning
        self.assertEqual(what_happened(NEW_GAME_SECONDS, 600, None, OURS, known), ('load', 3))
        self.assertEqual(what_happened(5, None, None, OURS, known), ('on', None))              # nothing yet to be back from

    def test_by_the_mark_its_save_carries_when_the_engine_keeps_one(self):
        self.assertEqual(what_happened(700, 600, 'ab12cd34.3', OURS, known), ('on', None))
        self.assertEqual(what_happened(100, 600, 'ab12cd34.3', OURS, known), ('load', 3))        # an earlier save of this branch
        self.assertEqual(what_happened(9000, 600, 'ab12cd34.1', OURS, known), ('load', 1))       # a later save of another branch
        self.assertEqual(what_happened(100, 600, 'ab12cd34.9', OURS, known), ('new', None))      # a branch this store never had
        self.assertEqual(what_happened(100, 600, 'ffffffff.1', OURS, known), ('new', None))      # a save from somewhere else
        self.assertEqual(what_happened(100, 600, 'nonsense', OURS, known), ('new', None))

    def test_by_who_is_played_when_there_is_no_mark_to_go_by(self):
        self.assertEqual(what_happened(5000, 600, None, OURS, known, other_player=True), ('new', None))
        self.assertEqual(what_happened(300, 600, '', OURS, known, other_player=True), ('new', None))
        self.assertEqual(what_happened(100, 600, 'ab12cd34.3', OURS, known, other_player=True), ('load', 3))   # a mark says more

    def test_a_save_made_in_the_first_minutes_is_not_taken_for_a_new_game(self):
        """Seen in a hidden game, 2026-11-14: a save made 84 seconds in was loaded and they were made nobody."""
        self.assertEqual(what_happened(84, 292, None, OURS, known), ('load', 3))
        self.assertEqual(what_happened(NEW_GAME_SECONDS - 1, 292, None, OURS, known), ('new', None))

    def test_a_game_carrying_no_mark_is_new_once_this_store_marks_its_own(self):
        self.assertEqual(what_happened(5000, 600, '', OURS, known, tagged_before=True), ('new', None))
        # Before it ever marked one (saves made before this was built): told by the clock, as above.
        self.assertEqual(what_happened(5000, 600, '', OURS, known), ('on', None))
        self.assertEqual(what_happened(300, 600, '', OURS, known), ('load', 3))


class TheirStateAtEachPoint(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()
        self.timeline = Timeline(Path(self.temp.name) / 'profile.timeline.sqlite')

    def tearDown(self):
        self.timeline.close()
        self.temp.cleanup()

    def test_the_newest_state_a_point_can_see_is_theirs(self):
        for played, trust in ((100, 25), (700, 31), (5000, 40)):
            self.timeline.keep(1, played, dict(trust=trust, played=played))
        one = [(1, None)]
        self.assertEqual(self.timeline.at(one, 699), (dict(trust=25, played=100), 100))
        self.assertEqual(self.timeline.at(one, 700)[0]['trust'], 31)
        self.assertEqual(self.timeline.at(one, 99999)[0]['trust'], 40)
        self.assertIsNone(self.timeline.at(one, 99))                                        # they were not there yet

    def test_a_branch_sees_its_own_and_what_came_before_it_was_begun_and_nothing_after(self):
        self.timeline.keep(1, 100, dict(trust=25))
        self.timeline.keep(1, 5000, dict(trust=40))           # on the branch the save was made on, after it
        self.timeline.keep(2, 900, dict(trust=28))            # on the branch begun by loading it at 700
        two = [(2, None), (1, 700)]
        self.assertEqual(self.timeline.at(two, 800)[0]['trust'], 25)
        self.assertEqual(self.timeline.at(two, 6000)[0]['trust'], 28)
        self.assertEqual(self.timeline.at([(1, None)], 6000)[0]['trust'], 40)
        self.assertIsNone(self.timeline.at([(3, None)], 6000))                              # another journey sees none of it

    def test_time_passing_alone_is_not_kept_again_and_a_second_is_kept_once(self):
        self.assertTrue(self.timeline.keep(1, 100, dict(trust=25, played=10.0)))
        self.assertFalse(self.timeline.keep(1, 130, dict(trust=25, played=40.0)))
        self.assertTrue(self.timeline.keep(1, 130, dict(trust=26, played=40.0)))
        self.assertTrue(self.timeline.keep(1, 130, dict(trust=27, played=40.0)))
        self.assertEqual((self.timeline.count(), self.timeline.at([(1, None)], 130)[0]['trust']), (2, 27))

    def test_old_states_keep_the_precise_save_second(self):
        for second in range(600):
            self.timeline.keep(1, second, dict(n=second))
        for second in range(3600, 3801):
            self.timeline.keep(1, second, dict(n=second))
        for second in range(600):
            self.assertEqual(self.timeline.at([(1, None)], second), (dict(n=second), second))

    def test_their_own_character_is_kept_when_it_changes_and_seen_the_same_way(self):
        self.assertTrue(self.timeline.keep_body(1, 100, 'Dessa', b'level one'))
        self.assertFalse(self.timeline.keep_body(1, 200, 'Dessa', b'level one'))
        self.assertTrue(self.timeline.keep_body(1, 5000, 'Dessa', b'level four'))
        self.assertEqual(self.timeline.body_at([(1, None)], 700), ('Dessa', b'level one'))
        self.assertEqual(self.timeline.body_at([(2, None), (1, 700)], 9000), ('Dessa', b'level one'))
        self.assertIsNone(self.timeline.body_at([(1, None)], 50))


class TheProfile(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.timeline = self.timeline = Timeline(Path(self.temp.name) / 'profile.timeline.sqlite')
        self.profile.place(1, 0)
        self.profile.set_sheet(sheet())

    def tearDown(self):
        self.timeline.close()
        self.temp.cleanup()

    def test_every_change_is_kept_where_the_game_stood(self):
        self.profile.place(1, 600)
        self.profile.move_bond('trust', 4, 'They shared their rations.')
        self.profile.place(1, 9000)
        self.profile.move_bond('trust', -9, 'They lied to you.')
        self.assertEqual(self.timeline.at([(1, None)], 8999)[0]['bond']['trust'], self.profile.snapshot()['bond']['trust'] + 9)
        self.assertNotIn('game_client_id', self.timeline.at([(1, None)], 8999)[0])          # the player's settings are no part of it

    def test_put_back_they_are_as_they_were_and_what_the_player_set_is_as_it_is_now(self):
        self.profile.place(1, 600)
        self.profile.mark_introduced()
        self.profile.set_goal(goals.first_goal(STAND, WHY))
        then = self.timeline.at([(1, None)], 600)
        self.profile.place(1, 600 + 10 * HOUR)
        self.profile.add_played(10 * HOUR)
        self.profile.move_bond('trust', -9, 'They lied to you.')
        self.profile.goal_done()
        self.profile.configure({'notices': False, 'speaks_first': 'never'})
        self.profile.place(2, 600)
        now = self.profile.restore(then[0], clock=600 - then[1])
        self.assertEqual((now['bond']['trust'], now['goal']['done'], now['played'], now['introduced']), (25, False, 0.0, True))
        self.assertEqual((now['notices'], now['speaks_first']), (False, 'never'))
        self.assertEqual(ProfileStore(self.profile.path).snapshot(), now)                   # and it is what is on disk
        self.assertEqual(self.timeline.at([(2, None), (1, 600)], 600)[0]['bond']['trust'], 25)   # the new branch begins there

    def test_put_back_to_before_they_existed_nobody_is_there_and_what_others_were_given_is_still_known(self):
        self.profile.set_goal(goals.first_goal(STAND, WHY))
        self.profile.configure({'notices': False})
        now = self.profile.restore(None)
        self.assertEqual((now['sheet'], now['goal'], now['history'], now['notices']), (None, None, [], False))
        self.assertEqual(now['goal_log'], [dict(kind='stand', detail='')])
        self.assertTrue(set(KEPT_ACROSS) & set(now) and 'goal_log' not in journey_part(now))

    def test_the_time_between_is_added_to_their_own_clock(self):
        self.profile.add_played(100)
        state = journey_part(self.profile.snapshot())
        self.assertEqual(self.profile.restore(state, clock=45)['played'], 145.0)


class TheRecord(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()
        self.record = Record(Path(self.temp.name) / 'profile.record.sqlite')

    def tearDown(self):
        self.record.close()
        self.temp.cleanup()

    def said(self):
        return [e['text'] for e in self.record.select(newest_first=False)]

    def test_a_branch_begun_from_a_point_remembers_up_to_it_and_another_journey_remembers_nothing(self):
        self.record.note_played(100)
        self.record.append('noted', 'Before the save.', how='saw', played=100)
        self.record.append('noted', 'Ten hours later.', how='saw', played=36000)
        first = self.record.branch
        second = self.record.fork(first, 600)
        self.record.append('noted', 'After coming back.', how='saw', played=700)
        self.assertEqual(self.said(), ['Before the save.', 'After coming back.'])
        self.assertEqual((self.record.last_played, self.record.lineage()), (700, [(second, None), (first, 600)]))
        third = self.record.fork(first, 40000)                # a later save of the first branch, loaded afterwards
        self.assertEqual(self.said(), ['Before the save.', 'Ten hours later.'])
        self.record.new_journey()
        self.assertEqual((self.said(), self.record.last_played, self.record.planets_visited()), ([], None, []))
        self.assertTrue(self.record.known(third) and not self.record.known(99))

    def test_it_has_a_name_of_its_own_and_knows_whether_it_has_marked_a_game(self):
        name = self.record.store_id()
        self.assertEqual((len(name), self.record.store_id()), (8, name))
        self.assertFalse(self.record.tagged())
        self.assertTrue(self.record.tagged(now=True))
        self.record.close()
        self.record = Record(Path(self.temp.name) / 'profile.record.sqlite')
        self.assertEqual((self.record.store_id(), self.record.tagged()), (name, True))


class InAGame(unittest.TestCase):
    """A companion in play beside Kaela, with the game saying where it stands as the engine does."""
    tearDown, look, noted = InPlay.tearDown, InPlay.look, InPlay.noted

    def setUp(self):
        InPlay.setUp(self)
        Dreamer.asked, Dreamer.spoken, Dreamer.fails = [], [], False
        self.shown, self.marks, self.joins = [], [], []
        self.bridge.hint = lambda text, seconds=14: self.shown.append(text) or True
        self.controller.hinted = True
        self.controller.client_factory = Dreamer
        self.controller.goal_rng = Picks(roll=0.99)
        self.controller.last_goal_try = float('inf')         # no want comes of a quiet stretch in these
        self.name = self.profile.snapshot()['name']
        self.bridge.where_in_journey = lambda: self.bridge.last_place
        self.at(60)

    def at(self, played, tag=None, looks=1):
        self.bridge.last_place = dict(playedSeconds=played) if tag is None else dict(playedSeconds=played, tag=tag)
        for _ in range(looks):
            self.controller.notice_after = self.controller.last_place_look = 0.0
            self.look()

    def trust(self):
        return self.profile.snapshot()['bond']['trust']

    def regard(self):
        return self.profile.snapshot()['bond']['regard']

    def test_load_restores_trust_before_another_change_in_the_same_minute(self):
        self.at(600)
        self.profile.move_bond('trust', 6, 'Helped.')
        saved = self.profile.snapshot()
        self.assertEqual(saved['bond']['trust'], 31)
        self.at(610)
        self.profile.move_bond('trust', -3, 'Left.')
        timeline = self.profile.timeline
        for second in range(3000, 3201):
            timeline.keep(self.controller.record.branch, second, dict(saved, future=second))
        self.at(600, looks=2)
        self.assertEqual(self.trust(), 31)
        self.assertNotIn('future', self.profile.snapshot())

    def test_ten_hours_with_no_save_then_a_crash_they_are_as_they_were_at_the_save(self):
        self.controller._goal_given(dict(STAND), WHY, 'It came to you.', {})
        self.controller._memory().append('noted', 'Before the save.', how='saw', played=60)
        self.at(600)                                          # the player saves here; nothing is told to anyone
        saved = self.profile.snapshot()
        self.at(601)
        self.profile.add_played(10 * HOUR)
        self.profile.move_bond('trust', -9, 'They lied to you.')
        self.profile.goal_update(dict(progress=4))
        self.profile.record_turn('What a day.', 'Ten hours of it.', ['They lied about the cargo.'])
        self.controller._memory().append('noted', 'Ten hours later.', how='saw', played=600 + 10 * HOUR - 5)
        self.profile.configure({'speaks_first': 'never'})
        self.at(600 + 10 * HOUR)
        self.assertEqual((self.trust(), self.profile.snapshot()['goal']['progress']), (saved['bond']['trust'] - 9, 4))
        self.shown.clear()
        self.at(600, looks=2)                                 # the game is back where it was saved
        now = self.profile.snapshot()
        self.assertEqual((now['bond'], now['goal'], now['history'], now['memories']),
                         (saved['bond'], saved['goal'], saved['history'], saved['memories']))
        self.assertLess(now['played'], 700)                   # they do not believe they are ten hours on
        self.assertEqual(now['speaks_first'], 'never')        # what the player set is not taken back
        self.assertEqual(self.noted(), ['Before the save.'])
        self.assertIn(f'{self.name} is as they were at this point of the journey.', self.shown)
        self.assertNotIn(f'{self.name} trusts you more.', self.shown)       # being put back is not something that happened between them
        self.controller._memory().append('noted', 'After coming back.', how='saw', played=640)
        self.at(700)
        self.assertEqual(self.noted(), ['Before the save.', 'After coming back.'])

    def test_what_they_had_in_hand_does_not_carry_over(self):
        self.at(600)
        self.controller.goal_due = dict(chosen=dict(STAND), born='x', facts={}, until=time.monotonic() + 99)
        self.controller.unanswered.append('Open that door.')
        self.controller._answer_waiting = lambda: None
        self.at(5000)
        epoch = self.controller.epoch
        self.at(600)
        self.assertEqual((self.controller.goal_due, self.controller.unanswered, self.controller.epoch > epoch), (None, [], True))

    def test_a_new_game_is_a_journey_of_its_own_with_nobody_in_it_yet(self):
        self.controller._memory().append('noted', 'In the first journey.', how='saw', played=60)
        self.controller._goal_given(dict(STAND), WHY, 'It came to you.', {})
        self.at(20 * HOUR)
        self.at(4)                                            # back at the very beginning: a new game
        now = self.profile.snapshot()
        self.assertEqual((now['sheet'], now['goal'], now['history'], self.noted()), (None, None, [], []))
        self.assertEqual(now['goal_log'], [dict(kind='stand', detail='')])   # so the next one is not given the same
        self.assertEqual(self.controller.record.lineage(), [(self.controller.record.branch, None)])

    def test_a_game_played_as_someone_else_is_another_journey_whatever_the_clock_says(self):
        self.bridge.last_place = dict(playedSeconds=600, player='Kaela')
        self.look()
        self.bridge.last_place = dict(playedSeconds=40 * HOUR, player='Jorran')    # another playthrough, further on
        self.controller.last_place_look = 0.0
        self.look()
        self.assertIsNone(self.profile.snapshot()['sheet'])
        self.assertEqual((self.controller.record.player(), self.noted()), ('Jorran', []))

    def test_loaded_from_before_they_existed_the_same_person_walks_in_again(self):
        """The owner's ruling, 2026-11-14: "same person, since the player expects Dessa to walk in"."""
        store = self.controller._memory()
        self.controller.timeline.db.execute('DELETE FROM states WHERE played < 300')   # nobody was with the player until 300
        self.controller.timeline.db.commit()
        self.at(300)
        self.at(305)                                           # (what happens in the very second they are first kept belongs to it)
        self.profile.move_bond('regard', 9, 'They stood by you.')
        self.profile.record_turn('Glad you are here.', 'So am I.', [])
        self.at(5000)
        self.shown.clear()
        self.at(120, looks=2)                                  # a save from before they were there
        now = self.profile.snapshot()
        self.assertEqual((now['name'], now['sheet'] is not None), (self.name, True))
        self.assertEqual((now['bond']['regard'], now['history']), (50, []))             # and they have not met yet
        self.assertIn(f'{self.name} is with you again, as on the day you met.', self.shown)
        self.assertEqual(store.lineage()[1:], [(1, 120)])

    def test_loaded_from_when_the_companion_program_was_running_but_nobody_was_there_yet(self):
        """Seen while preparing the hidden check, 2026-11-14: the program keeps "nobody yet" as a state of its own, so
        such a point is found, not missing, and the same person must still come back."""
        self.profile.restore(None)                             # the game begins with nobody
        self.at(20)
        self.at(25)
        self.profile.set_sheet(sheet())                        # and here they come to exist
        self.profile.mark_introduced()
        self.at(40)
        self.profile.move_bond('regard', 9, 'They stood by you.')
        self.at(5000)
        self.at(22, looks=2)
        now = self.profile.snapshot()
        self.assertEqual((now['name'], now['sheet'] is not None, now['bond']['regard']), (self.name, True, 50))

    def test_another_branch_of_the_same_journey_is_where_they_may_first_have_been(self):
        self.controller.timeline.db.execute('DELETE FROM states')
        self.controller.timeline.db.commit()
        self.at(900)                                           # (nothing was kept on the first branch)
        self.controller.timeline.db.execute('DELETE FROM states')
        self.controller.timeline.db.commit()
        self.at(400)                                           # an earlier save loaded: a second branch, and here they are kept
        self.profile.move_bond('regard', 4, 'They shared their rations.')
        self.at(800)
        self.assertEqual(len(self.controller.record.journey_branches()), 2)
        self.at(100, looks=2)                                  # and one from before that
        self.assertEqual((self.profile.snapshot()['name'], self.profile.snapshot()['sheet'] is not None), (self.name, True))

    def test_a_new_game_still_begins_with_nobody(self):
        self.at(5000)
        self.at(3)
        self.assertIsNone(self.profile.snapshot()['sheet'])

    def test_a_journey_older_than_this_keeping_is_left_as_it_is(self):
        self.at(5000)
        self.controller.timeline.db.execute('DELETE FROM states')        # as a journey begun before any of this was kept
        self.controller.timeline.db.commit()
        trust = self.trust()
        self.at(600)
        self.assertEqual((self.trust(), self.profile.snapshot()['sheet'] is not None), (trust, True))
        self.assertNotIn(f'{self.name} is as they were at this point of the journey.', self.shown)

    def with_marks(self):
        self.bridge.mark_save = lambda mark: self.marks.append(mark) or True
        store = self.controller._memory().store_id()
        return store, lambda branch: f'{store}.{branch}'

    def test_an_engine_that_marks_its_saves_is_told_which_branch_each_is_made_on(self):
        store, mark = self.with_marks()
        first = self.controller.record.branch
        self.at(600, tag='')                                  # a save from before any was marked: it is taken as theirs
        self.assertEqual((self.marks, self.controller.record.tagged()), ([mark(first)], True))
        self.at(700, tag=mark(first))
        self.assertEqual(len(self.marks), 1)                  # and not told again while it stands
        self.at(300, tag=mark(first))                         # an earlier save of this branch
        second = self.controller.record.branch
        self.assertEqual((second != first, self.marks[-1]), (True, mark(second)))

    def test_by_its_mark_a_later_save_of_another_branch_is_known_for_what_it_is(self):
        store, mark = self.with_marks()
        first = self.controller.record.branch
        self.at(600, tag=mark(first))
        self.profile.move_bond('regard', 5, 'They shared their rations.')
        self.at(HOUR, tag=mark(first))                        # save one is made here
        self.at(HOUR + 5, tag=mark(first))                    # (what happens in the very second of a save belongs to it)
        self.profile.move_bond('regard', 6, 'They stood by you.')
        self.at(3 * HOUR, tag=mark(first))                    # save two, later, on the same branch
        self.at(3 * HOUR + 5, tag=mark(first))
        high = self.regard()
        self.at(HOUR, tag=mark(first))                        # save one is loaded: a branch of its own
        second = self.controller.record.branch
        self.profile.move_bond('regard', -8, 'They left you behind.')
        self.at(2 * HOUR, tag=mark(second))
        self.assertEqual(self.regard(), high - 6 - 8)
        self.at(3 * HOUR, tag=mark(first))                    # save two is loaded: later by the clock, and not this branch
        self.assertEqual(self.regard(), high)
        self.assertEqual(self.controller.record.lineage()[1:], [(first, 3 * HOUR)])

    def test_a_game_with_no_mark_is_another_journey_once_theirs_are_marked(self):
        store, mark = self.with_marks()
        first = self.controller.record.branch
        self.at(600, tag='')
        self.at(900, tag=mark(first))
        self.at(40 * HOUR, tag='')                            # another playthrough's save, further on than this one
        self.assertIsNone(self.profile.snapshot()['sheet'])
        self.assertEqual(self.controller.record.lineage(), [(self.controller.record.branch, None)])
        self.at(900, tag=mark(first), looks=2)                # and back to the first: they are there, as they were
        self.assertEqual((self.profile.snapshot()['name'], self.profile.snapshot()['sheet'] is not None), (self.name, True))

    def test_an_engine_that_will_not_take_the_mark_is_told_by_the_clock_from_then_on(self):
        self.bridge.mark_save = lambda mark: False
        self.at(600, tag='')
        self.assertTrue(self.controller.mark_refused)
        self.at(700, tag='')
        self.assertIsNotNone(self.profile.snapshot()['sheet'])

    def test_their_own_character_is_kept_and_put_back_with_them(self):
        body = Path(self.temp.name) / 'coop_guest_Dessa.bin'
        self.bridge.body_file = lambda name: body
        self.controller._handle = lambda verb, payload=None: self.joins.append(verb)
        forgot = []
        self.bridge.forget_seat = forgot.append
        body.write_bytes(b'level one')
        self.at(600)
        body.write_bytes(b'level four, ten hours on')
        self.at(600 + 10 * HOUR)
        self.assertEqual(self.controller.timeline.body_at(self.controller.record.lineage(), 99999999)[1], b'level four, ten hours on')
        self.at(600)
        self.assertEqual((body.read_bytes(), self.bridge.guest, self.joins), (b'level one', None, ['connect']))
        # Seen in a hidden game, 2026-11-14: a game still running kept its own copy of them (two levels on) and handed
        # it back. It is asked to let go of that copy while they are out, and then takes the character they bring.
        self.assertEqual(forgot, ['Dessa'])

    def test_a_game_at_its_menu_counts_no_seconds_and_that_is_not_a_new_game(self):
        self.at(5000)
        self.bridge.last_place = dict(playedSeconds=0, module=None)
        self.controller.notice_after = self.controller.last_place_look = 0.0
        self.look()
        self.assertIsNotNone(self.profile.snapshot()['sheet'])
        self.assertEqual(self.controller.record.last_played, 5000)

    def test_coming_back_in_does_not_turn_the_journey_a_second_time(self):
        """Seen in a hidden game, 2026-11-14: each save loaded began two branches, and they stepped out and in twice."""
        body = Path(self.temp.name) / 'coop_guest_Dessa.bin'
        self.bridge.body_file = lambda name: body
        self.controller._handle = lambda verb, payload=None: self.joins.append(self.controller._journey(time.monotonic()))
        body.write_bytes(b'level one')
        self.at(600)
        body.write_bytes(b'level four')
        self.at(5000)
        before = self.controller.record.branch
        self.at(600)
        self.assertEqual((self.controller.record.branch, self.joins), (before + 1, [False]))

    def test_when_their_character_is_as_it_was_they_are_not_taken_out_of_the_game(self):
        body = Path(self.temp.name) / 'coop_guest_Dessa.bin'
        self.bridge.body_file = lambda name: body
        self.controller._handle = lambda verb, payload=None: self.joins.append(verb)
        body.write_bytes(b'level one')
        self.at(600)
        self.profile.move_bond('trust', 5, 'They shared their rations.')
        self.at(5000)
        self.at(600)
        self.assertEqual((self.joins, self.bridge.guest is not None), ([], True))


if __name__ == '__main__':
    unittest.main()
