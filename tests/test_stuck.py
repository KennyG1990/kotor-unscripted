"""Following and getting nowhere (seen in play 2026-11-14: a companion stuck inside a door who could never
get out of it). Standing in one spot while their partner is further off than they follow at, they first open a
shut door beside them; still there, they are set down beside their partner, as the game does with one of the party."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_doing import Port  # noqa: E402

from kotor_player2.engine import STUCK_DOOR_REACH, STUCK_SECONDS, GameBridge  # noqa: E402

DOOR = dict(id=74, name='Door', type='door', pos=[2, 0, 0], dist=1.0, open=False, locked=False)


def bridge(nearby=(), own=(1.0, 0.0, 0.0), leader=(12.0, 0.0, 0.5), selected=9):
    made = object.__new__(GameBridge)
    made.host = Port(dict(dumpstate=dict(selected=selected)))
    made.guest = Port({})
    made.last_context = dict(actions_allowed=True, own=dict(id=340, pos=list(own)), leader=dict(id=2, pos=list(leader)),
                             nearby=[dict(x) for x in nearby])
    return made


def later(made, seconds=STUCK_SECONDS + 0.1):
    made.stuck['since'] -= seconds
    made.last_move = 0


class GettingNowhere(unittest.TestCase):
    def test_while_they_are_getting_somewhere_they_simply_follow(self):
        made = bridge()
        self.assertEqual(made.follow(), 'Follow movement queued.')
        made.last_context['own']['pos'] = [3.0, 0.0, 0.0]      # they have moved
        later(made)
        self.assertEqual(made.follow(), 'Follow movement queued.')
        self.assertEqual([c.split()[0] for c in made.guest.commands], ['coopmove', 'coopmove'])
        self.assertEqual(made.host.commands, [])

    def test_a_shut_door_beside_them_is_opened_first(self):
        made = bridge(nearby=[DOOR])
        made.follow()
        later(made)
        self.assertEqual(made.follow(), 'Stuck by a shut door: opening it.')
        self.assertIn('coopdoor 74', made.guest.commands)
        self.assertEqual(made.host.commands, [])                # nobody is moved by hand yet

    def test_still_there_they_are_set_down_beside_their_partner_and_the_players_selection_is_put_back(self):
        made = bridge(nearby=[DOOR])
        made.follow()
        later(made)
        made.follow()                                           # the door
        later(made)
        self.assertEqual(made.follow(), 'Stuck: set down beside their partner.')
        self.assertEqual(made.host.commands, ['selectobjectbyid 340', 'setposition 12.800 0.800 0.500', 'selectobjectbyid 9'])
        self.assertIsNone(made.stuck)

    def test_with_no_door_to_open_they_are_set_down_at_once(self):
        for nearby in ((), [dict(DOOR, locked=True)], [dict(DOOR, open=True)], [dict(DOOR, dist=STUCK_DOOR_REACH + 1)]):
            made = bridge(nearby=nearby)
            made.follow()
            later(made)
            self.assertEqual(made.follow(), 'Stuck: set down beside their partner.', nearby)
            self.assertNotIn('coopdoor 74', made.guest.commands)

    def test_standing_beside_their_partner_is_not_being_stuck(self):
        made = bridge(leader=(2.0, 0.0, 0.0))
        for _ in range(3):
            made.follow()
            if getattr(made, 'stuck', None):
                later(made)
        self.assertEqual((made.host.commands, made.guest.commands), ([], []))

    def test_a_game_that_refuses_leaves_them_following(self):
        made = bridge()

        def refuse(command):
            raise RuntimeError('Game refused ' + command)
        made.follow()
        later(made)
        made.host.cmd = refuse
        self.assertEqual(made.follow(), 'Follow movement queued.')


if __name__ == '__main__':
    unittest.main()
