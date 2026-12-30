"""How they fight: their own stated way, what the game is told to hold back, and what they used (fight.py)."""
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_build  # noqa: E402
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402
from test_doing import Port  # noqa: E402
from test_heal import Fighter, GRENADE, MEDPAC, bodies  # noqa: E402

from kotor_player2 import fight  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

OWN = dict(level=1, classes=[dict(id=1, name='Scout', level=1)], feats=[dict(id=11, name='Flurry'), dict(id=30, name='Rapid Shot')],
           powers=[dict(id=3, name='Stun')])


class TheirWay(unittest.TestCase):
    def test_a_stated_way_is_kept_as_three_plain_choices_and_a_reason(self):
        self.assertEqual(fight.clean_style(dict(feats=True, powers=False, grenades=False, why='  I do not   throw fire into a crowd. ')),
                         dict(feats=True, powers=False, grenades=False, why='I do not throw fire into a crowd.'))
        self.assertEqual(fight.clean_style(dict(grenades=False))['feats'], True)        # what was not said plainly is used
        for nothing in (None, {}, dict(feats='yes'), 'all of it'):
            self.assertIsNone(fight.clean_style(nothing))
        with self.assertRaises(ValueError):
            fight.check_style(dict(why='I fight.'))

    def test_what_the_game_is_told_to_hold_back(self):
        self.assertEqual(fight.holds(None), 0)
        self.assertEqual(fight.holds(dict(feats=True, powers=True, grenades=True)), 0)
        self.assertEqual(fight.holds(dict(feats=True, powers=False, grenades=False)), 6)
        self.assertEqual(fight.holds(dict(feats=False, powers=True, grenades=True)), 1)
        self.assertEqual(fight.holds(None, heals=False), 8)                             # their partner's say, above theirs
        self.assertEqual(fight.holds(dict(feats=True, powers=True, grenades=False), heals=False), 12)

    def test_it_is_asked_again_only_when_what_they_can_do_has_changed(self):
        gear = dict(bag=[dict(MEDPAC)])
        first = fight.stamp(OWN, gear)
        self.assertEqual(fight.stamp(dict(OWN, hp=3), dict(bag=[dict(MEDPAC, stack=1)])), first)
        self.assertNotEqual(fight.stamp(dict(OWN, feats=OWN['feats'] + [dict(id=8, name='Critical Strike')]), gear), first)
        self.assertNotEqual(fight.stamp(dict(OWN, powers=[]), gear), first)
        self.assertNotEqual(fight.stamp(OWN, dict(bag=[dict(GRENADE)])), first)

    def test_the_question_is_put_to_them_as_a_habit_of_theirs(self):
        system, user = (m['content'] for m in fight.style_messages('WHO YOU ARE: Dessa.', 'WHAT YOU ARE AND CAN DO: Flurry.', ['Frag Grenade']))
        self.assertIn('not from what would win fastest', system)
        self.assertIn('WHO YOU ARE: Dessa.', system)
        self.assertIn('WHAT YOU ARE AND CAN DO: Flurry.', system)
        self.assertEqual(user, 'What you carry that is thrown: Frag Grenade.\nHow do you fight?')
        self.assertIn('nothing just now', fight.style_messages('x', '', [])[1]['content'])

    def test_their_record_says_it_in_plain_words(self):
        self.assertEqual(fight.style_line('Dessa', dict(feats=True, powers=True, grenades=False, why='Fire does not choose.')),
                         'Dessa settled how they fight: they use their trained attacks and the Force; they leave grenades alone. '
                         'Their reason: "Fire does not choose."')
        self.assertEqual(fight.style_line('Dessa', dict(feats=False, powers=False, grenades=False, why='')), 'Dessa settled how they fight: plain attacks only.')

    def test_one_with_no_powers_is_not_said_to_use_the_force(self):
        self.assertEqual(fight.style_line('Dessa', dict(feats=True, powers=True, grenades=False, why=''), powers=False),
                         'Dessa settled how they fight: they use their trained attacks; they leave grenades alone.')

    def test_a_trained_attack_is_told_as_what_it_looks_like_beside_its_name(self):
        # Seen 2026-11-22 on gpt-oss-120b: "my Critical Strike took them down".
        self.assertEqual(fight.move_words('Master Critical Strike'), 'blows aimed at a weak spot')
        self.assertEqual(fight.move_words('Improved Flurry'), 'a flurry of quick blows')
        self.assertEqual(fight.move_words('Force Push'), 'Force Push')
        from kotor_player2.persona import IN_WORLD
        self.assertIn("trainer's list, not talk", IN_WORLD)

    def test_what_the_game_queued_is_named_from_the_games_own_lists(self):
        gear = dict(bag=[dict(GRENADE)])
        used = fight.named([('attack_object', None, None, None), ('use_feat', 30, None, None), ('use_talent_on_object', None, None, None),
                            ('cast_spell_at_object', None, 'G_W_FRAGGREN01', 87), ('cast_spell_at_object', None, None, 3)], OWN, gear)
        self.assertEqual(used, dict(feats={'Rapid Shot'}, powers={'Stun'}, items={'Frag Grenade'}))
        self.assertEqual(fight.used_line('Dessa', used), 'In that fight Dessa used Rapid Shot, Stun and Frag Grenade.')
        self.assertEqual(fight.used_line('Dessa', used, told=True),
                         'In that fight Dessa used quick volleys of shots, Stun and Frag Grenade.')
        self.assertEqual(fight.used_line('Dessa', fight.named([('attack_object', None, None, None)], OWN, gear)), '')
        gone = fight.named([('cast_spell_at_object', None, 'g_w_fraggren01', 87)], OWN, dict(bag=[]), known={'g_w_fraggren01': 'Frag Grenade'})
        self.assertEqual(gone['items'], {'Frag Grenade'})                              # the last one, thrown: still named


class WhatTheyCarry(unittest.TestCase):
    """Seen on the free model in a hidden game, 2026-11-15: handed heavy armour they have no training for and told to
    put it on, they said "Got it, I'll suit up now", and nothing happened."""
    BAG = [dict(tpl='g_a_class8001', name='Battle Armor', slots=[], cannot='needs training this character does not have'),
           dict(tpl='g_w_blstrpstl001', name='Blaster Pistol', slots=[4, 5]), dict(MEDPAC), dict(MEDPAC, stack=1), dict(GRENADE)]

    def test_a_reply_is_shown_what_they_carry_and_what_each_thing_is_good_for(self):
        from kotor_player2.build import can_do, carried_line
        line = carried_line(dict(bag=self.BAG))
        self.assertEqual(line, 'WHAT YOU CARRY: Battle Armor (id g_a_class8001; you cannot wear it: needs training this character does not have); '
                               'Blaster Pistol (id g_w_blstrpstl001; can go on your main hand or off hand); Medpac x3 (id g_i_medeqpmnt01; heals); '
                               'Frag Grenade (id g_w_fraggren01; is thrown)')
        self.assertIn(line, can_do(dict(OWN), dict(slots=[], bag=self.BAG)))
        self.assertEqual(carried_line(dict(bag=[])), '')

    def test_what_came_of_the_look_is_told_only_when_there_is_something_to_put_right(self):
        from kotor_player2.build import looked_over
        gear = dict(bag=self.BAG)
        self.assertIsNone(looked_over('', gear, 'g_w_blstrpstl001'))              # nothing changed, nothing they cannot wear just given
        self.assertEqual(looked_over('', gear, 'g_a_class8001'),
                         'looked over what you carry, as your partner spoke of it, and changed nothing. What they just gave you, '
                         'you cannot wear: Battle Armor (needs training this character does not have).')
        self.assertEqual(looked_over('Blaster Pistol in main hand.', gear, 'g_w_blstrpstl001'),
                         'looked over what you carry, as your partner spoke of it, and changed what you wear: Blaster Pistol in main hand.')

    def test_every_reply_is_told_they_dress_themselves_after_and_never_say_it_is_done(self):
        from kotor_player2.build import GEAR_RULE
        from kotor_player2.player2 import Player2Client
        temp = temp_dir()
        self.addCleanup(temp.cleanup)
        profile = ProfileStore(Path(temp.name) / 'profile.json')
        profile.configure({'game_client_id': GAME_ID})
        profile.set_sheet(sheet())
        system = Player2Client(GAME_ID)._decision_request(profile.snapshot(), 'Put it on.', {}, None, False)[0][0]['content']
        self.assertIn(GEAR_RULE, system)
        self.assertIn('never say it is done', GEAR_RULE)

    def test_what_their_partner_said_is_put_to_them_when_they_look_over_what_they_carry(self):
        heard, said = [], []

        class Dresser(test_build.Mind):
            def choose_gear(self, profile, gear_now, recent=(), asked=(), own=None):
                heard.append(list(asked))
                return dict(changes=[], why='')

            def decide(self, profile, message, context, memory=None, talk=False):
                said.append(message)
                return dict(reply='I will see to it.', intent=dict(kind='keep', target_id=None, skill=None), build=None, remember=[])

        temp = temp_dir()
        profile = ProfileStore(Path(temp.name) / 'profile.json')
        profile.configure({'game_client_id': GAME_ID})
        profile.set_sheet(sheet())
        profile.mark_introduced()
        bridge = test_build.Bridge()
        bridge.waiting = []
        controller = Controller(temp.name, profile, bridge=bridge, client_factory=Dresser)
        controller._set(mode='player2')
        try:
            run = lambda ticks=1: test_build.TheirBuildInTheRunningCompanion.run_for(type('T', (), dict(controller=controller))(), ticks)  # noqa: E731
            run(2)                                           # they look over what they carry once, unasked
            asked_before = len(heard)
            controller._handle('chat', 'Nice weather.')
            controller.last_gear_try = float('-inf')
            run(3)
            self.assertEqual(len(heard), asked_before)       # not after any line: only after being handed something
            controller._hand('g_w_lghtsbr01')
            run(3)
            asked_before = len(heard)                        # (a new thing in their bag is looked over, unasked)
            controller._handle('chat', 'Put on what I gave you.')
            controller.last_gear_try = float('-inf')
            run(4)
            self.assertEqual(len(heard), asked_before + 1)   # looked over again, because of what was said
            self.assertEqual(heard[-1][-1], 'Just now your partner said to you: "Put on what I gave you."')
            self.assertNotIn('looked over', getattr(controller, 'attempt_line', None) or '')   # a lightsaber they could wear and did not: nothing to put right
            controller._handle('chat', 'And another thing.') if not controller.pending else None
            controller.last_gear_try = float('-inf')
            run(3)
            self.assertEqual(len(heard), asked_before + 1)   # once
        finally:
            for pool in (controller.executor, controller.health_executor, controller.memory_executor):
                pool.shutdown(wait=True, cancel_futures=True)
            controller.close_memory()
            temp.cleanup()



class HandingItBack(unittest.TestCase):
    """2026-11-15: asked for a thing back, they hand it over at once; the item itself moves, with
    whatever was done to it (the engine fork's cooptakeback)."""
    def test_a_reply_may_hand_a_thing_back_by_its_id(self):
        from kotor_player2.player2 import soften_decision as sanitize_decision, validate_decision
        good = dict(reply='Here.', intent=dict(kind='hand_back', target_id=None, skill='g_w_blstrpstl001'), build=None, remember=[])
        self.assertEqual(validate_decision(dict(good))['intent']['skill'], 'g_w_blstrpstl001')
        for bad in ('', 'pistol; quit', None, 'x' * 40):
            cleaned = sanitize_decision(dict(good, intent=dict(kind='hand_back', target_id=None, skill=bad)))
            self.assertEqual(cleaned['intent']['kind'], 'keep')
        kept = sanitize_decision(dict(good, intent=dict(kind='hand_back', target_id=77, skill='g_w_blstrpstl001')))
        self.assertEqual(kept['intent'], dict(kind='hand_back', target_id=None, skill='g_w_blstrpstl001'))

    def test_every_reply_is_told_how_to_hand_a_thing_back(self):
        from kotor_player2.player2 import Player2Client
        temp = temp_dir()
        self.addCleanup(temp.cleanup)
        profile = ProfileStore(Path(temp.name) / 'profile.json')
        profile.configure({'game_client_id': GAME_ID})
        profile.set_sheet(sheet())
        system = Player2Client(GAME_ID)._decision_request(profile.snapshot(), 'Give it back.', {}, None, False)[0][0]['content']
        self.assertIn('- hand_back gives your partner a thing you carry', system)
        self.assertNotIn('never say "here you go"', system)

    def test_what_they_carry_is_read_afresh_for_every_answer(self):
        """Seen with Player2 answering on Haiku, 2026-11-15: a pistol handed a moment before was in their bag, their
        view of it was older, and asked for it back they said they did not have it."""
        temp = temp_dir()
        profile = ProfileStore(Path(temp.name) / 'profile.json')
        profile.configure({'game_client_id': GAME_ID})
        profile.set_sheet(sheet())
        profile.mark_introduced()
        shown = []

        class Looker(test_build.Mind):
            def decide(self, profile, message, context, memory=None, talk=False):
                shown.append([i['tpl'] for i in (context.get('own_gear') or {}).get('bag') or []])
                return dict(reply='Yes.', intent=dict(kind='keep', target_id=None, skill=None), build=None, remember=[])

        bridge = test_build.Bridge()
        bridge.waiting, bridge.gear_tick = [], None
        bridge.observe = lambda: dict(connected=True, actions_allowed=True, module='end_m01aa', own_sheet=dict(level=1))
        controller = Controller(temp.name, profile, bridge=bridge, client_factory=Looker)
        controller._set(mode='player2', gear=test_build.gear(bag=[]), context=bridge.observe())
        bridge.gear_now = test_build.gear(bag=[dict(tpl='g_w_blstrpstl001', name='Blaster Pistol', description='', slots=[4, 5])])
        try:
            controller._chat('Give me the pistol back.')
            deadline = time.monotonic() + 5
            while controller.pending and time.monotonic() < deadline:
                controller._finish()
                time.sleep(0.01)
            self.assertEqual(shown, [['g_w_blstrpstl001']])
        finally:
            for pool in (controller.executor, controller.health_executor, controller.memory_executor):
                pool.shutdown(wait=True, cancel_futures=True)
            controller.close_memory()
            temp.cleanup()

    def test_a_thing_handed_back_while_they_were_choosing_is_not_put_on(self):
        """Seen with Player2 answering, 2026-11-15: a pistol handed back was put on again from the older view."""
        temp = temp_dir()
        profile = ProfileStore(Path(temp.name) / 'profile.json')
        profile.configure({'game_client_id': GAME_ID})
        profile.set_sheet(sheet())
        bridge = test_build.Bridge()
        bridge.waiting, bridge.gear_tick = [], None
        pistol = dict(tpl='g_w_blstrpstl001', name='Blaster Pistol', description='', slots=[4, 5])
        shown = test_build.gear(bag=[dict(pistol)])
        bridge.gear_now = test_build.gear(bag=[])                 # handed back while they were choosing
        controller = Controller(temp.name, profile, bridge=bridge, client_factory=test_build.Mind)
        try:
            controller._take_gear(shown, dict(changes=[dict(slot=4, item=1)], why='I will hold it.'), '')
            self.assertEqual(bridge.worn, [])
        finally:
            for pool in (controller.executor, controller.health_executor, controller.memory_executor):
                pool.shutdown(wait=True, cancel_futures=True)
            controller.close_memory()
            temp.cleanup()

    def test_the_host_is_asked_to_take_it_and_its_refusal_comes_back(self):
        bridge = object.__new__(GameBridge)
        temp = temp_dir()
        self.addCleanup(temp.cleanup)
        bridge.profile = ProfileStore(Path(temp.name) / 'p.json')
        bridge.host = Port({})
        self.assertEqual(bridge.hand_back('g_w_blstrpstl001'), 'Handed over: g_w_blstrpstl001.')
        self.assertEqual(bridge.host.commands, ['cooptakeback Companion g_w_blstrpstl001'.replace('Companion', bridge.profile.snapshot()['name'])])
        def refuse(command):
            raise RuntimeError('Game refused cooptakeback: Command failed: they have it on')
        bridge.host.cmd = refuse
        bridge.gear = lambda: dict(slots=[dict(slot=4, item=dict(tpl='g_w_blstrpstl001'))])
        bridge.wear = lambda tpl, slot: False
        with self.assertRaisesRegex(ValueError, 'would not come off'):
            bridge.hand_back('g_w_blstrpstl001')
        with self.assertRaises(ValueError):
            bridge.hand_back('pistol; quit')
        bridge.gear = lambda: dict(slots=[])
        bridge.host.cmd = lambda command: (_ for _ in ()).throw(RuntimeError('Game refused cooptakeback: Command failed: they carry no such item'))
        with self.assertRaisesRegex(ValueError, '^they carry no such item$'):
            bridge.hand_back('g_w_blstrpstl001')            # not carried and not on them either: the game's word stands

    def test_what_they_hold_is_taken_off_before_it_is_handed_over(self):
        # Seen in a hidden game, 2026-11-15: the pistol in their hand was refused as "they carry no such item" (the
        # game does not count what is worn as carried).
        bridge = object.__new__(GameBridge)
        temp = temp_dir()
        self.addCleanup(temp.cleanup)
        bridge.profile = ProfileStore(Path(temp.name) / 'p.json')
        sent, off = [], []
        worn = {4: 'g_w_blstrpstl001'}
        def cmd(command):
            sent.append(command)
            if 4 in worn:
                raise RuntimeError('Game refused cooptakeback: Command failed: they carry no such item')
        bridge.host = Port({})
        bridge.host.cmd = cmd
        bridge.gear = lambda: dict(slots=[dict(slot=s, item=dict(tpl=t)) for s, t in worn.items()])
        def wear(tpl, slot):
            off.append((tpl, slot))
            worn.pop(slot)
            return True
        bridge.wear = wear
        self.assertEqual(bridge.hand_back('g_w_blstrpstl001'), 'Handed over: g_w_blstrpstl001.')
        self.assertEqual(off, [(None, 4)])
        self.assertEqual(len(sent), 2)

    def test_in_the_running_companion_it_is_recorded_and_a_refusal_is_told_to_them(self):
        temp = temp_dir()
        profile = ProfileStore(Path(temp.name) / 'profile.json')
        profile.configure({'game_client_id': GAME_ID})
        profile.set_sheet(sheet())
        profile.mark_introduced()
        answer = dict(reply='Here you go.', intent=dict(kind='hand_back', target_id=None, skill='g_w_blstrpstl001'), build=None, remember=[])

        class Giver(test_build.Mind):
            def decide(self, profile, message, context, memory=None, talk=False):
                return dict(answer)

        bridge = test_build.Bridge()
        bridge.waiting, bridge.gear_tick = [], None
        bridge.gear_now = test_build.gear(bag=[dict(tpl='g_w_blstrpstl001', name='Blaster Pistol', description='', slots=[4, 5])])
        handed, refusal = [], []

        def intent(i):
            if refusal:
                raise ValueError(refusal[0])
            handed.append(i['skill'])
            return 'Handed over.'
        bridge.intent = intent
        bridge.observe = lambda: dict(connected=True, actions_allowed=True, module='end_m01aa')
        controller = Controller(temp.name, profile, bridge=bridge, client_factory=Giver)
        controller._set(mode='player2', gear=bridge.gear_now)
        try:
            controller._chat('Give me the pistol back.')
            deadline = time.monotonic() + 5
            while controller.pending and time.monotonic() < deadline:
                controller._finish()
                time.sleep(0.01)
            self.assertEqual(handed, ['g_w_blstrpstl001'])
            noted = [e['text'] for e in controller._memory().select(kinds=('noted',), newest_first=False)]
            self.assertIn('Dessa handed Blaster Pistol to their partner.', noted)
            refusal.append('they have it on')
            controller._chat('And the other one.')
            deadline = time.monotonic() + 5
            while controller.pending and time.monotonic() < deadline:
                controller._finish()
                time.sleep(0.01)
            self.assertEqual(controller.attempt_line, 'You went to hand Blaster Pistol to your partner, but it could not be done: they have it on.')
        finally:
            for pool in (controller.executor, controller.health_executor, controller.memory_executor):
                pool.shutdown(wait=True, cancel_futures=True)
            controller.close_memory()
            temp.cleanup()


class TheGamesSide(unittest.TestCase):
    def test_the_hold_is_sent_to_the_host_and_their_queue_is_read_from_it(self):
        bridge = object.__new__(GameBridge)
        bridge.host = Port(dict(dumpobject=dict(actions=[dict(type='use_talent_on_object', sub=dict(type='cast_spell_at_object', item='g_w_fraggren01', spell=87)),
                                                         dict(type='use_feat', feat=30)])))
        self.assertTrue(bridge.brain_holds(340, 6))
        self.assertEqual(bridge.host.commands, ['brainholds 340 6'])
        self.assertEqual(bridge.own_actions(340), [('use_talent_on_object', None, None, None), ('cast_spell_at_object', None, 'g_w_fraggren01', 87),
                                                   ('use_feat', 30, None, None)])
        bridge.host = None
        self.assertEqual((bridge.brain_holds(340, 6), bridge.own_actions(340)), (False, []))


class Styled(test_build.Mind):
    """A mind that, asked how it fights, leaves grenades alone."""
    asked, answer = 0, dict(feats=True, powers=True, grenades=False, why='I will not throw fire into a room I am standing in.')

    def choose_style(self, profile, own=None, gear=None):
        Styled.asked += 1
        if isinstance(Styled.answer, Exception):
            raise Styled.answer
        return fight.check_style(Styled.answer)


class Armed(Fighter):
    """Their character with a sheet the game reports, on a host that can hold things back and list their queue."""
    def __init__(self):
        super().__init__()
        self.held, self.queue, self.fighting = [], [], False

    def observe(self):
        return dict(super().observe(), own_sheet=dict(OWN), fighting=self.fighting)

    def brain_holds(self, body_id, mask):
        self.held.append((body_id, mask))
        return True

    def own_actions(self, body_id):
        return list(self.queue)


class InTheRunningCompanion(unittest.TestCase):
    def setUp(self):
        test_build.Mind.calls = []
        Styled.asked, Styled.answer = 0, dict(feats=True, powers=True, grenades=False, why='I will not throw fire into a room I am standing in.')
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID, 'equipment': 'player'})
        self.profile.set_sheet(sheet())
        self.profile.mark_introduced()
        self.bridge = Armed()
        self.controller = Controller(self.temp.name, self.profile, bridge=self.bridge, client_factory=Styled)
        self.controller._set(mode='player2')

    tearDown = __import__('test_doing').WhatTheyAreToldHappened.tearDown
    remembered = __import__('test_doing').WhatTheyAreToldHappened.remembered

    def run_for(self, ticks=1):
        for _ in range(ticks):
            self.controller.last_observe = 0
            self.controller.tick()
            deadline = time.monotonic() + 5
            while self.controller.style_future is not None and not self.controller.style_future.done() and time.monotonic() < deadline:
                time.sleep(0.01)

    def test_they_state_their_way_once_and_the_game_is_told_what_to_hold_back(self):
        self.run_for(4)
        self.assertEqual(Styled.asked, 1)
        self.assertEqual(self.profile.snapshot()['fight_style'], dict(feats=True, powers=True, grenades=False, why='I will not throw fire into a room I am standing in.'))
        self.assertEqual(self.bridge.held[-1], (340, 4))                    # grenades held back, by their own say
        self.assertEqual(self.bridge.asked[-1], True)
        self.assertIn('Dessa settled how they fight: they use their trained attacks and the Force; they leave grenades alone. '
                      'Their reason: "I will not throw fire into a room I am standing in."', self.remembered())

    def test_a_word_about_the_force_said_with_no_powers_decides_nothing(self):
        """Seen with Player2 answering on Haiku, 2026-11-15: "I don't reach for the Force", said with no powers, kept
        every power unused later."""
        Styled.answer = dict(feats=True, powers=False, grenades=True, why='I do not reach for the Force.')
        self.bridge.observe = lambda: dict(Armed.observe(self.bridge), own_sheet=dict(OWN, powers=[]))
        self.run_for(3)
        self.assertIs(self.profile.snapshot()['fight_style']['powers'], True)
        self.assertEqual(self.bridge.held[-1], (340, 0))

    def test_said_with_powers_to_their_name_it_stands(self):
        Styled.answer = dict(feats=True, powers=False, grenades=True, why='The Force is not a weapon.')
        self.run_for(3)
        self.assertIs(self.profile.snapshot()['fight_style']['powers'], False)
        self.assertEqual(self.bridge.held[-1], (340, 2))

    def test_until_they_have_said_the_game_uses_what_they_have(self):
        Styled.answer = RuntimeError('no answer')
        self.run_for(3)
        self.assertEqual(self.bridge.held[-1], (340, 0))
        self.assertIsNone(self.profile.snapshot()['fight_style'])
        self.assertEqual(Styled.asked, 1)                                   # and they are not asked again at once

    def test_it_is_stated_again_when_what_they_can_do_has_changed(self):
        self.run_for(3)
        self.bridge.gear_now = test_build.gear(bag=[dict(MEDPAC)])          # the grenades are gone
        self.bridge.gear_tick = (self.bridge.gear_tick[0] + 1, self.bridge.gear_tick[1])
        self.controller.style_tried = float('-inf')
        self.run_for(3)
        self.assertEqual(Styled.asked, 2)

    def test_their_partners_say_about_medpacs_is_held_too(self):
        self.run_for(3)
        self.profile.configure({'heals': False})
        self.run_for()
        self.assertEqual(self.bridge.held[-1], (340, 12))

    def test_told_to_hold_back_the_brain_is_taken_off_and_they_are_not_asked_how_they_fight(self):
        self.profile.configure({'fights': False})
        self.run_for(3)
        self.assertEqual((self.bridge.asked, self.bridge.held, Styled.asked), ([False], [], 0))

    def test_what_they_used_in_a_fight_goes_into_their_record_when_it_is_over(self):
        self.run_for(3)
        self.bridge.fighting, self.bridge.queue = True, [('use_feat', 30, None, None)]
        self.run_for()
        self.bridge.queue = [('cast_spell_at_object', None, 'g_w_fraggren01', 87)]
        self.run_for()
        self.assertNotIn('In that fight', ' '.join(self.remembered()))      # not while it lasts
        self.bridge.fighting, self.bridge.queue = False, []
        self.run_for(2)
        self.assertEqual([t for t in self.remembered() if t.startswith('In that fight')], ['In that fight Dessa used quick volleys of shots and Frag Grenade.'])

    def test_a_fight_of_plain_attacks_leaves_no_such_line(self):
        self.run_for(3)
        self.bridge.fighting, self.bridge.queue = True, [('attack_object', None, None, None)]
        self.run_for()
        self.bridge.fighting = False
        self.run_for()
        self.assertEqual([t for t in self.remembered() if t.startswith('In that fight')], [])

    def test_they_are_not_asked_in_the_middle_of_a_fight(self):
        self.bridge.fighting = True
        self.run_for(3)
        self.assertEqual(Styled.asked, 0)


if __name__ == '__main__':
    unittest.main()
