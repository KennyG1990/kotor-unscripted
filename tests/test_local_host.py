"""A game only this PC has to reach listens on this PC only, so Windows Firewall has nothing to ask about."""
from pathlib import Path
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_seat  # noqa: E402

from kotor_player2 import engine  # noqa: E402


class Started(Exception):
    """Raised by the stand-in for Popen: the test only needs what the engine would have been started with."""


class WhereTheHostListens(unittest.TestCase):
    def env_of(self, **how):
        seen = {}

        def popen(command, **given):
            seen.update(command=command, env=given.get('env'))
            raise Started

        folder = Path(__file__).resolve().parent
        with mock.patch.object(engine, 'verify_engine'), \
                mock.patch.object(Path, 'is_file', return_value=True), \
                mock.patch.object(Path, 'open', mock.mock_open()), \
                mock.patch.object(engine.subprocess, 'Popen', popen):
            with self.assertRaises(Started):
                engine.start_engine(folder / 'engine.exe', folder, folder, 'HostPlayer', 1, **how)
        return seen['env']

    def test_a_hidden_host_listens_on_this_pc_only(self):
        self.assertEqual(self.env_of(host_port=27999, visible=False)['REONE_COOP_LOOPBACK'], '1')

    def test_the_game_started_for_the_companion_listens_on_this_pc_only(self):
        self.assertEqual(self.env_of(host_port=27015, visible=True, this_pc_only=True)['REONE_COOP_LOOPBACK'], '1')

    def test_the_game_started_for_a_friend_is_not_restricted(self):
        with mock.patch.dict(os.environ, {'REONE_COOP_LOOPBACK': '1'}):                 # even if it leaked in from a test shell
            self.assertEqual(self.env_of(host_port=27015, visible=True)['REONE_COOP_LOOPBACK'], '0')

    def test_a_guest_is_started_as_it_always_was(self):
        self.assertIsNone(self.env_of(visible=False))

    def started_with(self, bridge, **how):
        from tempfile import TemporaryDirectory
        from test_launcher_server import _make_fake_kotor
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        bridge.root = Path(folder.name)
        _make_fake_kotor(bridge.root / 'test-install')
        seen = {}

        def start(*args, **given):
            seen.update(given)
            return mock.Mock(pid=1), object()

        with mock.patch.object(engine, 'engine_set', return_value=dict(host=Path('.'), sha256='', host_args=(), name='fork')), \
                mock.patch.object(engine, 'start_engine', start), \
                mock.patch.object(engine, 'available_port', return_value=1), \
                mock.patch.object(engine.socket, 'socket'):
            bridge.launch_host(**how)
        return seen['this_pc_only']

    def test_who_the_game_is_started_for_decides(self):
        with mock.patch.dict(os.environ, {engine.OPEN_HOST: ''}):
            bridge = engine.GameBridge('.', None)
            self.assertTrue(self.started_with(bridge, for_companion=True))
            self.assertTrue(bridge.host_local)
            self.assertFalse(self.started_with(bridge))                                  # Player2 off: for a friend
            self.assertFalse(bridge.host_local)
            self.assertTrue(self.started_with(engine.GameBridge('.', None, visible=False)))   # test hosts, always

    def test_the_owner_can_keep_the_companion_game_open_to_a_friend(self):
        with mock.patch.dict(os.environ, {engine.OPEN_HOST: '1'}):
            self.assertFalse(self.started_with(engine.GameBridge('.', None), for_companion=True))
        self.assertFalse(self.started_with(engine.GameBridge('.', None, this_pc_only=False), for_companion=True))


class TurningPlayer2Off(test_seat.TheSeat):
    def said(self, local):
        bridge = test_seat.Bridge()
        bridge.host_local = local
        controller = self.start(bridge)
        self.look()
        controller._handle('mode', 'off')
        return controller.snapshot()['last_action']

    def test_a_game_on_this_pc_only_says_a_friend_cannot_reach_it(self):
        self.assertIn('listens on this PC only', self.said(True))

    def test_a_game_open_to_friends_says_nothing_of_it(self):
        self.assertNotIn('this PC only', self.said(False))


for _name in [n for n in dir(test_seat.TheSeat) if n.startswith('test_')]:
    setattr(TurningPlayer2Off, _name, None)   # the seat's own tests are run where they are written, not twice


if __name__ == '__main__':
    unittest.main()
