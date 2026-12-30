"""What is in a container they open goes to the player and is what they are told (loot.py); and the player hands
them a thing on the game's own conversation screen (talk.give_exchange)."""
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_build  # noqa: E402
from test_build import Mind  # noqa: E402
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402
from test_doing import DoorBridge, Port, attempt  # noqa: E402
import test_talk  # noqa: E402

from kotor_player2 import loot, talk  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore, debt  # noqa: E402

LOCKER = dict(id=77, name='Footlocker', tag='footlker001', type='placeable', pos=[2, 0, 0], locked=False, open=False, hasInventory=True, itemCount=2)
TAKEN = dict(container='Footlocker', items=[dict(tpl='g_i_medeqpmnt01', name='Medpac', stack=2), dict(tpl='g_w_fraggren01', name='Frag Grenade', stack=1)], credits=50)


class TheWords(unittest.TestCase):
    def test_what_was_in_it_is_named_as_the_game_gave_it(self):
        self.assertEqual(loot.found(TAKEN), 'Frag Grenade, Medpac x2 and 50 credits')
        self.assertEqual(loot.found(dict(items=[dict(name='Medpac', stack=1)], credits=0)), 'Medpac')
        self.assertEqual(loot.found(dict(items=[dict(name='Medpac'), dict(name='Medpac')])), 'Medpac x2')
        self.assertEqual(loot.found({}), '')
        self.assertEqual(loot.found(None), '')

    def test_what_they_are_told_says_where_it_went(self):
        self.assertEqual(loot.outcome(TAKEN, 'Kaela'),
                         "It is open now. In it, by the game: Frag Grenade, Medpac x2 and 50 credits. All of it went into Kaela's pack.")
        self.assertEqual(loot.outcome(dict(container='Footlocker', items=[], credits=0), 'Kaela'), 'It is open now. There was nothing in it.')

    def test_the_notice_is_short_enough_for_the_bar(self):
        self.assertEqual(loot.notice('Dessa', TAKEN), 'Dessa opened Footlocker: Frag Grenade, Medpac x2 and 50 credits. Now in your inventory.')
        many = dict(container='Crate', items=[dict(name=n) for n in ('A', 'B', 'C', 'D', 'E')], credits=5)
        self.assertEqual(loot.notice('Dessa', many), 'Dessa opened Crate: A, B, C and more. Now in your inventory.')
        self.assertEqual(loot.notice('Dessa', {}, 'Footlocker'), 'Dessa opened Footlocker: nothing in it.')

    def test_every_reply_is_told_that_contents_are_the_games_to_say(self):
        temp = temp_dir()
        self.addCleanup(temp.cleanup)
        profile = ProfileStore(Path(temp.name) / 'profile.json')
        profile.configure({'game_client_id': GAME_ID})
        profile.set_sheet(sheet())
        messages = Player2Client(GAME_ID)._decision_request(profile.snapshot(), 'What was in it?', {}, None, False)[0]
        self.assertIn(loot.RULE, messages[0]['content'])
        self.assertIn('Never name contents yourself.', loot.RULE)


def bridge_at_a_locker(temp, replies=None, fail=None):
    bridge = object.__new__(GameBridge)
    bridge.profile = ProfileStore(Path(temp) / 'profile.json')
    bridge.host = Port(dict(
        dumpstate=dict(screen='in_game', leader=2, nearby=[dict(LOCKER)], party=[dict(id=2, name='Host', tag='player', pos=[0, 0, 0])]),
        companionstate=dict(playedSeconds=120, module='end_m01aa')), replies=replies)
    if fail:
        def cmd(command):
            raise RuntimeError(fail)
        bridge.host.cmd = cmd
    bridge.guest = Port(dict(netstatus=dict(module='end_m01aa', sheet=dict(levelUp=False)),
                             coopdump=dict(controlled=340, objects=[dict(id=340, name='Dessa', pos=[1, 0, 0], hp=9, maxhp=9)]),
                             coopresult=dict(seq=5, accepted=True, reason='none')),
                        replies=dict(coopuse=['coop use seq=5 actor=340 target=77']))
    return bridge


class TheGamesAnswer(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()

    def tearDown(self):
        self.temp.cleanup()

    def test_a_thing_that_holds_things_is_seen_as_one_and_an_attempt_on_it_is_marked(self):
        bridge = bridge_at_a_locker(self.temp.name)
        self.assertTrue(bridge.observe()['nearby'][0]['container'])
        bridge.intent(dict(kind='interact', target_id=77, skill=None))
        self.assertTrue(bridge.last_attempt['container'])

    def test_what_the_game_gave_the_player_is_read_and_their_own_view_is_closed(self):
        bridge = bridge_at_a_locker(self.temp.name, replies=dict(takefrom=['{"container":"Footlocker","items":[{"tpl":"g_i_medeqpmnt01","name":"Medpac","stack":2}],"credits":50}']))
        self.assertEqual(bridge.take_for_player(77), dict(container='Footlocker', items=[dict(tpl='g_i_medeqpmnt01', name='Medpac', stack=2)], credits=50))
        self.assertEqual(bridge.host.commands, ['takefrom 77 Veya'])   # named: their own copy of it is cleared
        self.assertEqual(bridge.guest.commands, ['coopclose'])

    def test_an_engine_before_names_is_asked_without_one(self):
        bridge = bridge_at_a_locker(self.temp.name)
        sent = []

        def cmd(command):
            sent.append(command)
            if command != 'takefrom 77':
                raise RuntimeError('Game refused takefrom: Command failed: Usage: takefrom <object id|tag>')
            return dict(ok=True, output=['{"container":"Footlocker","items":[],"credits":0}'])
        bridge.host.cmd = cmd
        self.assertEqual(bridge.take_for_player(77), dict(container='Footlocker', items=[], credits=0))
        self.assertEqual(sent, ['takefrom 77 Veya', 'takefrom 77'])

    def test_the_games_reason_for_not_yet_is_raised(self):
        bridge = bridge_at_a_locker(self.temp.name, fail='Game refused takefrom: Command failed: takefrom: it has not been opened')
        with self.assertRaisesRegex(ValueError, '^it has not been opened$'):
            bridge.take_for_player(77)
        self.assertEqual(bridge.guest.commands, [])

    def test_an_engine_without_the_command_cannot_say(self):
        self.assertIsNone(bridge_at_a_locker(self.temp.name, fail="Game refused takefrom: Command 'takefrom' not found").take_for_player(77))
        self.assertIsNone(bridge_at_a_locker(self.temp.name, replies=dict(takefrom=['not json'])).take_for_player(77))


class LockerBridge(DoorBridge):
    """The companion at a footlocker they went to open. The game answers takefrom as the test sets it."""
    def __init__(self):
        super().__init__()
        self.door = dict(id=77, name='Footlocker', tag='footlker001', type='placeable', pos=[2, 0, 0], locked=False, open=False, container=True, dist=1.2)
        self.gives, self.asked, self.shown = dict(TAKEN), [], []

    def observe(self):
        return dict(super().observe(), leader=dict(id=2, name='Kaela', pos=[0, 0, 0]))

    def take_for_player(self, target_id):
        self.asked.append(target_id)
        if isinstance(self.gives, Exception):
            raise self.gives
        return self.gives

    def hint(self, text, seconds=14):
        self.shown.append(text)
        return True


class WhatTheyOpenGoesToTheirPartner(unittest.TestCase):
    """Seen in play, 2026-11-14: they opened a lockbox and nothing reached him; asked what was in a
    footlocker they said "a medpack and some power cells", which they had made up."""
    setUp = lambda self: (test_build.Mind.calls.clear(), self.make())[1]  # noqa: E731
    tearDown = __import__('test_doing').WhatTheyAreToldHappened.tearDown
    run_for = test_build.TheirBuildInTheRunningCompanion.run_for
    remembered = __import__('test_doing').WhatTheyAreToldHappened.remembered
    told = __import__('test_doing').WhatTheyAreToldHappened.told

    def make(self):
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID})
        self.profile.set_sheet(sheet())
        self.profile.mark_introduced()
        self.bridge = LockerBridge()
        self.controller = Controller(self.temp.name, self.profile, bridge=self.bridge, client_factory=Mind)
        self.controller._set(mode='player2')

    def tried(self, **changes):
        self.bridge.last_attempt = attempt(kind='interact', skill=None, locked=False, name='Footlocker', container=True, **changes)

    def test_what_the_game_held_in_it_is_given_recorded_and_told(self):
        self.tried()
        self.run_for()
        line = "Footlocker. It is open now. In it, by the game: Frag Grenade, Medpac x2 and 50 credits. All of it went into Kaela's pack."
        self.assertEqual(self.bridge.asked, [77])
        self.assertIn('Dessa tried to use ' + line, self.remembered())
        self.assertIn('You tried to use ' + line, self.told()[0])
        self.assertIsNone(self.bridge.last_attempt)
        self.run_for(2)
        self.assertEqual((self.bridge.asked, len(self.told())), ([77], 1))        # asked of the game once, told once

    def test_the_player_is_shown_what_reached_them(self):
        self.tried()
        self.run_for()
        self.assertIn('Dessa opened Footlocker: Frag Grenade, Medpac x2 and 50 credits. Now in your inventory.',
                      self.controller.to_tell + self.bridge.shown)

    def test_an_empty_one_is_told_as_empty_and_nothing_is_shown(self):
        self.bridge.gives = dict(container='Footlocker', items=[], credits=0)
        self.tried()
        self.run_for()
        self.assertIn('Dessa tried to use Footlocker. It is open now. There was nothing in it.', self.remembered())
        self.assertEqual([t for t in self.controller.to_tell + self.bridge.shown if 'opened' in t], [])

    def test_until_it_has_opened_the_game_is_asked_again_and_nothing_is_said(self):
        self.bridge.gives = ValueError('it has not been opened')
        self.tried()
        self.run_for(2)
        self.assertEqual((self.bridge.asked, self.remembered(), self.told()), ([77, 77], [], []))
        self.bridge.gives = dict(TAKEN)
        self.run_for()
        self.assertIn('In it, by the game: Frag Grenade, Medpac x2 and 50 credits.', self.told()[0])

    def test_while_they_are_still_on_their_way_nothing_is_taken(self):
        self.bridge.door['dist'] = 9.0
        self.tried()
        self.run_for()
        self.assertEqual(self.bridge.asked, [])
        self.assertIsNotNone(self.bridge.last_attempt)

    def test_one_that_never_opened_is_told_as_such_with_nothing_made_of_its_contents(self):
        self.bridge.gives = ValueError('it has not been opened')
        self.tried(since=time.monotonic() - 13)
        self.run_for()
        self.assertIn('Dessa tried to use Footlocker. Nothing came of it that can be seen. ' + loot.UNSEEN, self.remembered())

    def test_an_engine_that_cannot_say_leaves_them_knowing_they_do_not_know(self):
        self.bridge.gives = None
        self.tried(since=time.monotonic() - 13)
        self.run_for()
        self.assertIn('Dessa tried to use Footlocker. Nothing came of it that can be seen. ' + loot.UNSEEN, self.remembered())
        self.assertIn('it is not known', self.told()[0])

    def test_a_lock_they_picked_on_it_is_told_with_what_was_inside(self):
        self.bridge.last_attempt = attempt(name='Footlocker', container=True)       # Security on a locked one
        self.bridge.door['locked'] = False
        self.run_for()
        self.assertIn('Dessa tried Security on Footlocker. It worked: it is unlocked now. It is open now. In it, by the game: '
                      "Frag Grenade, Medpac x2 and 50 credits. All of it went into Kaela's pack.", self.remembered())

    def test_a_refusal_is_told_as_before_and_nothing_is_asked_of_the_game(self):
        self.tried(refused='target too far')
        self.run_for()
        self.assertEqual(self.bridge.asked, [])
        self.assertIn('Dessa tried to use Footlocker. It could not be done: it was out of your reach.', self.remembered())

    def test_a_door_is_not_a_container(self):
        self.bridge.door = dict(_doing_door(), open=True)
        self.bridge.last_attempt = attempt(kind='interact', skill=None, locked=False)
        self.run_for()
        self.assertEqual(self.bridge.asked, [])
        self.assertIn('Dessa tried to use Metal Door. It is open now.', self.remembered())


def _doing_door():
    return dict(__import__('test_doing').DOOR, locked=False)


PACK = [dict(tpl='g_w_lghtsbr01', name='Lightsaber', stack=1), dict(tpl='g_i_medeqpmnt01', name='Medpac', stack=2),
        dict(tpl='g_i_medeqpmnt01', name='Medpac', stack=1)]


class TheScreenForHandingOver(unittest.TestCase):
    def test_the_row_is_offered_only_where_the_game_can_hand_things_over(self):
        self.assertNotIn(talk.GIVE, [o['label'] for o in talk.exchange('Yes?', [], 'player')[0]['options']])
        spec, rows = talk.exchange('Yes?', [], 'player', give=True)
        self.assertEqual([o['label'] for o in spec['options']], [talk.SAY_SOMETHING_ELSE, talk.GIVE, talk.LEAVE])
        self.assertEqual(rows[1], dict(kind='give', page=0))
        self.assertTrue(spec['options'][1]['line'])       # words to say, or the game passes over the row unread

    def test_every_row_stays_in_sight_whatever_else_is_offered(self):
        """Seen in a frame of a hidden game, 2026-11-15: the screen shows seven rows, and the row that leaves the
        conversation had been pushed out of sight. Even with hub overflow, dialogue options stay visible."""
        options = [dict(label=f'Option {n}', line=f'Line {n}.', attempt='none', hard='easy') for n in range(4)]
        spec, rows = talk.exchange('Yes?', options, 'player', owed=('They gave you a medpac.',), give=True, journal=False)
        self.assertEqual(len(spec['options']), talk.ROWS)
        self.assertEqual(([r['kind'] for r in rows][-5:], spec['options'][-1]['label']),
                         (['type', 'give', 'favour', 'journal', 'leave'], talk.LEAVE))
        # When extra hub actions also pile on (4+ utilities), [More actions together] keeps >= 2 dialogue replies visible
        hub_spec, hub_rows = talk.exchange(
            'Yes?',
            options,
            'player',
            owed=('They gave you a medpac.',),
            give=True,
            journal=False,
            extra=[(dict(label='[Part ways here]', line='Goodbye.'), dict(kind='retire_ask'))],
        )
        self.assertEqual(len(hub_spec['options']), talk.ROWS)
        self.assertEqual([r['kind'] for r in hub_rows[:2]], ['option', 'option'])
        self.assertEqual(hub_rows[-2]['kind'], 'more_actions')
        self.assertEqual(len(talk.exchange('Yes?', options, 'player')[0]['options']), 6)

    def test_what_they_carry_is_listed_one_row_a_kind_by_name(self):
        spec, rows = talk.give_exchange('Dessa', PACK, player_tag='player')
        self.assertEqual(spec['line'], '(What do you hand Dessa?)')
        self.assertEqual([o['label'] for o in spec['options']], ['Lightsaber', 'Medpac (x3)', talk.BACK, talk.LEAVE])
        self.assertEqual(rows, [dict(kind='hand', tpl='g_w_lghtsbr01', name='Lightsaber'), dict(kind='hand', tpl='g_i_medeqpmnt01', name='Medpac'),
                                dict(kind='back'), dict(kind='leave')])

    def test_more_than_fits_goes_on_to_further_screens_and_round_again(self):
        many = [dict(tpl=f'item{n:02d}', name=f'Thing {n:02d}', stack=1) for n in range(2 * talk.GIVE_SHOWN + 3)]
        first, rows = talk.give_exchange('Dessa', many)
        self.assertEqual(len([r for r in rows if r['kind'] == 'hand']), talk.GIVE_SHOWN)
        self.assertEqual(rows[talk.GIVE_SHOWN], dict(kind='give', page=1))
        last, rows = talk.give_exchange('Dessa', many, page=2)
        start = 2 * talk.GIVE_SHOWN
        self.assertEqual([o['label'] for o in last['options']][:4], [f'Thing {start:02d}', f'Thing {start + 1:02d}', f'Thing {start + 2:02d}', talk.GIVE_MORE])
        self.assertLessEqual(len(first['options']), talk.ROWS)               # the game's screen takes eight rows
        self.assertEqual(rows[3], dict(kind='give', page=0))

    def test_an_empty_pack_says_so(self):
        spec, rows = talk.give_exchange('Dessa', [])
        self.assertEqual((spec['line'], [r['kind'] for r in rows]), ('(You carry nothing you could hand over.)', ['back', 'leave']))


class Carrying(test_talk.Bridge):
    """A host with the conversation screen whose player carries a lightsaber."""
    def __init__(self):
        super().__init__()
        self.gear_now, self.gear_tick, self.worn, self.given = test_build.gear(bag=[]), (1, 1), [], []

    gear = test_build.Bridge.gear
    wear = test_build.Bridge.wear
    give = test_build.Bridge.give

    def host_items(self):
        return [] if self.given else [dict(tpl='g_w_lghtsbr01', name='Lightsaber', stack=1)]


class Dresser(test_talk.Mind):
    """A mind that, shown what they carry, keeps what they have on."""
    def choose_gear(self, profile, gear_now, recent=(), asked=(), own=None):
        return dict(changes=[], why='')


class HandingThemSomethingInTheGame(unittest.TestCase):
    """Seen in play, 2026-11-14: there was no way to give a companion something to equip."""
    Screen = test_talk.AConversationOnTheGamesScreen
    tearDown, look, open, remembered = Screen.tearDown, Screen.look, Screen.open, Screen.remembered

    def setUp(self):
        self.Screen.setUp(self)
        self.bridge = self.controller.bridge = Carrying()
        self.controller.client_factory = Dresser

    def to_the_pack(self):
        self.open()
        rows = [o['label'] for o in self.bridge.opened[-1]['options']]
        self.bridge.pick(rows.index(talk.GIVE))
        self.look()

    def test_the_pack_is_opened_from_the_conversation_and_a_thing_chosen_is_handed_over(self):
        self.to_the_pack()
        asked = len(test_talk.Mind.calls)
        shown = self.bridge.opened[-1]
        self.assertEqual((shown['line'], shown['options'][0]['label']), ('(What do you hand Dessa?)', 'Lightsaber'))
        self.bridge.pick(0)
        self.look()
        self.assertEqual(self.bridge.given, ['g_w_lghtsbr01'])
        self.assertEqual(self.bridge.opened[-1]['line'], '(You handed Dessa Lightsaber. Anything else?)')
        self.assertIn('The player handed Dessa Lightsaber.', self.remembered())
        self.assertEqual(debt(self.profile.snapshot()['bond'])['to_partner'][-1], 'They gave you Lightsaber.')
        self.assertEqual(len(test_talk.Mind.calls), asked)                   # no model is asked for any of it

    def test_a_thing_the_game_will_not_hand_over_says_why_on_the_screen(self):
        self.to_the_pack()
        self.bridge.give = lambda tpl: (_ for _ in ()).throw(ValueError('Could not hand it over: no such item in the inventory'))
        self.bridge.pick(0)
        self.look()
        self.assertEqual(self.bridge.opened[-1]['line'], '(Could not hand it over: no such item in the inventory)')

    def test_back_returns_to_what_they_last_said(self):
        self.to_the_pack()
        said = self.bridge.opened[-2]['line']
        self.bridge.pick(1)                                                    # Back to talking.
        self.look()
        self.assertEqual(self.bridge.opened[-1]['line'], said)

    def test_where_the_player_chooses_what_they_wear_a_thing_handed_over_is_put_on(self):
        self.profile.configure({'equipment': 'player'})
        self.to_the_pack()
        self.bridge.observe = lambda: dict(connected=True, actions_allowed=False)   # the screen is up
        self.bridge.pick(0)
        self.look()
        self.assertEqual(self.bridge.opened[-1]['line'], '(You handed Dessa Lightsaber. They will put it on. Anything else?)')
        self.assertEqual(self.bridge.worn, [])                 # not with the screen up: the game refuses it then
        self.look()
        self.assertEqual(self.bridge.worn, [])
        self.bridge.observe = lambda: dict(connected=True, actions_allowed=True)
        self.look()
        self.assertEqual(self.bridge.worn, [('g_w_lghtsbr01', 4)])
        self.look()
        self.assertEqual(self.bridge.worn, [('g_w_lghtsbr01', 4)])   # once

    def test_where_they_choose_for_themselves_it_is_only_handed_over(self):
        self.to_the_pack()
        self.bridge.pick(0)
        self.look()
        self.assertEqual(self.bridge.worn, [])


if __name__ == '__main__':
    unittest.main()
