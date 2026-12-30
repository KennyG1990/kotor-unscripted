"""How the game you watch is shown: the whole screen as a borderless window, unless a window size is asked for.
(2026-11-13: the fixed 1024 by 768 window it used to open in did not support full screen.)"""
import unittest

from kotor_player2.engine import window_arguments


class TheWindow(unittest.TestCase):
    def test_it_fills_the_desktop_without_a_border(self):
        self.assertEqual(window_arguments('', desktop=(2560, 1440)),
                         ['--fullscreen', '0', '--borderless', '1', '--width', '2560', '--height', '1440'])

    def test_a_size_asked_for_gives_a_window_of_that_size(self):
        self.assertEqual(window_arguments(' 1280x720 ', desktop=(2560, 1440)),
                         ['--fullscreen', '0', '--borderless', '0', '--width', '1280', '--height', '720'])

    def test_anything_else_is_not_a_size_and_an_unknown_desktop_falls_back_to_the_old_window(self):
        self.assertIn('2560', window_arguments('big', desktop=(2560, 1440)))
        self.assertEqual(window_arguments('', desktop=()),
                         ['--fullscreen', '0', '--borderless', '0', '--width', '1024', '--height', '768'])


if __name__ == '__main__':
    unittest.main()
