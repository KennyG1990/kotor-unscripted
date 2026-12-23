"""Unit tests for spoken companion voice (TTS) and microphone speech (STT) (`kotor_player2/voice.py`)."""
import copy
import io
import json
from pathlib import Path
import sys
import time
import unittest
from urllib.error import HTTPError, URLError

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402
from test_talk import OPTIONS, Bridge as TalkBridge  # noqa: E402

from kotor_player2 import talk, voice  # noqa: E402
from kotor_player2.company import Company  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.player2 import Player2Client, decision_schema, decision_with_inner  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

CATALOG = [
    dict(id='v-us-f1', name='Claire', gender='female', language='american_english'),
    dict(id='v-us-f2', name='Maya', gender='female', language='american_english'),
    dict(id='v-gb-f1', name='Eleanor', gender='female', language='british_english'),
    dict(id='v-gb-f2', name='Imogen', gender='female', language='british_english'),
    dict(id='v-us-m1', name='Caleb', gender='male', language='american_english'),
    dict(id='v-gb-m1', name='Arthur', gender='male', language='british_english'),
]


class FakeVoiceOpener:
    def __init__(self, *, transcript='Check that locked locker.', fail_tts=False, fail_stt_start=''):
        self.calls = []
        self.transcript = transcript
        self.fail_tts = fail_tts
        self.fail_stt_start = fail_stt_start

    def open(self, request, timeout=10):
        path = '/' + request.full_url.split('/v1/', 1)[1]
        body = json.loads(request.data.decode('utf-8')) if request.data else None
        headers = {k.lower(): v for k, v in request.header_items()}
        self.calls.append(dict(path=path, method=request.get_method(), body=body, headers=headers))
        if path == '/tts/voices':
            return io.BytesIO(json.dumps(dict(voices=CATALOG)).encode('utf-8'))
        if path == '/tts/speak':
            if self.fail_tts:
                raise URLError('connection refused')
            return io.BytesIO(json.dumps(dict(data='' if body.get('play_in_app') else 'SUQzBAAAAAA=')).encode('utf-8'))
        if path == '/tts/stop':
            return io.BytesIO(b'{}')
        if path == '/stt/start':
            if self.fail_stt_start:
                err = io.BytesIO(json.dumps(dict(message=self.fail_stt_start)).encode('utf-8'))
                raise HTTPError(request.full_url, 503, 'Service Unavailable', {}, err)
            return io.BytesIO(b'{}')
        if path == '/stt/stop':
            return io.BytesIO(json.dumps(dict(text=self.transcript)).encode('utf-8'))
        raise AssertionError('Unexpected path: ' + path)


class FakeMind:
    calls = []

    def __init__(self, game_id):
        pass

    def embed(self, texts):
        return [[1.0] + [0.0] * 255 for _ in texts]

    def decide(self, profile, message, context, memory=None, talk=False):
        FakeMind.calls.append(dict(message=message, talk=talk))
        ans = dict(
            reply=f'Heard you: {message[:60]}',
            delivery='dry, low and unhurried',
            inner=dict(thought='Steady.', landed='warmed', trust='same'),
            intent=dict(kind='keep', target_id=None, skill=None),
            build=None,
            remember=[],
        )
        if talk:
            ans['options'] = copy.deepcopy(OPTIONS)
        return ans


class VoiceCastingAndSchemaTests(unittest.TestCase):
    def test_gender_accent_and_deduplication_across_companions(self):
        core_sheet = sheet()
        core_sheet['identity'].update(name='Dessa', homeworld='Corellia', voice='Crisp, clipped Corellian cadence.')
        core_prof = dict(name='Dessa', sheet=core_sheet, build=dict(class_name='scout', gender='female', skill_priority=['repair']))
        first = voice.pick_voice(CATALOG, core_prof)
        self.assertEqual((first['gender'], first['language']), ('female', 'british_english'))
        # A second female Corellian companion in the same Company or after retirement gets the other UK female voice.
        second_sheet = sheet()
        second_sheet['identity'].update(name='Dessa', homeworld='Corellia', voice='Crisp, clipped Corellian cadence.')
        second_prof = dict(name='Veya', sheet=second_sheet, build=dict(class_name='scout', gender='female', skill_priority=['repair']))
        second = voice.pick_voice(CATALOG, second_prof, used_ids=[first['id']])
        self.assertNotEqual(second['id'], first['id'])
        self.assertEqual(second['gender'], 'female')

        rim_sheet = sheet()
        rim_sheet['identity'].update(name='Marn', homeworld='Nar Shaddaa', voice='Rough street drawl, gravelly.')
        rim_prof = dict(name='Marn', sheet=rim_sheet, build=dict(class_name='scoundrel', gender='male', skill_priority=['security']))
        male_pick = voice.pick_voice(CATALOG, rim_prof)
        self.assertEqual((male_pick['id'], male_pick['gender'], male_pick['language']), ('v-us-m1', 'male', 'american_english'))

        manual = voice.pick_voice(CATALOG, dict(rim_prof, voice_id='v-gb-m1'))
        self.assertEqual(manual['id'], 'v-gb-m1')

    def test_delivery_schema_and_softening_never_break_decisions(self):
        plain = decision_schema(False)
        self.assertNotIn('delivery', plain['required'])
        voiced = decision_schema(False, delivery=True)
        self.assertIn('delivery', voiced['required'])

        checked = decision_with_inner(dict(
            reply='Stay behind cover.',
            delivery='  "quiet, urgent, clipped" ',
            intent=dict(kind='keep', target_id=None, skill=None),
            build=None,
            remember=[],
        ))
        self.assertEqual(checked['delivery'], 'quiet, urgent, clipped')

        missing = decision_with_inner(dict(
            reply='Stay behind cover.',
            delivery=123,
            intent=dict(kind='keep', target_id=None, skill=None),
            build=None,
            remember=[],
        ))
        self.assertNotIn('delivery', missing)
        self.assertEqual(missing['reply'], 'Stay behind cover.')

    def test_spoken_text_and_instructions_skip_stage_notes(self):
        self.assertEqual(voice.spoken_text('(Dessa turns to you.)'), '')
        self.assertEqual(voice.spoken_text('[A fight has just ended.]'), '')
        self.assertEqual(
            voice.spoken_text('All right, show me. (Dessa closes her eyes and listens, and feels nothing.)'),
            'All right, show me.',
        )
        prof = dict(sheet=sheet())
        inst = voice.compose_instructions(prof, delivery='quiet, clipped', inner=dict(landed='stung'))
        self.assertIn('This line: quiet, clipped', inst)
        fallback = voice.compose_instructions(prof, delivery='', inner=dict(landed='stung'))
        self.assertIn('clipped, stung', fallback)

    def test_unregistered_voice_calls_stop_before_transport(self):
        opener = FakeVoiceOpener()
        client = voice.VoiceClient(opener=opener)
        for gid in (None, '', 'bad', '0' * 32, '00000000-0000-4000-8000-000000000001'):
            for method, args in ((client.list_voices, ()), (client.speak, ('Hello',)),
                                 (client.stop_speaking, ()), (client.start_stt, ()), (client.stop_stt, ())):
                with self.subTest(method=method.__name__, gid=gid), self.assertRaises(voice.VoiceError):
                    method(gid, *args)
        self.assertEqual(opener.calls, [])

    def test_voice_client_matches_player2_openapi_contracts(self):
        opener = FakeVoiceOpener(transcript='Head for the Ebon Hawk.')
        client = voice.VoiceClient(opener=opener, base_url='http://127.0.0.1:4315/v1')
        voices = client.list_voices(GAME_ID)
        self.assertEqual(len(voices), 6)
        audio = client.speak(
            GAME_ID,
            'Keep moving.',
            voice_id='v-gb-f1',
            gender='female',
            language='british_english',
            instructions='Dry and clipped.',
            play_in_app=False,
        )
        self.assertEqual(audio, 'SUQzBAAAAAA=')
        speak_call = next(c for c in opener.calls if c['path'] == '/tts/speak')
        self.assertEqual(speak_call['headers']['player2-game-key'], GAME_ID)
        self.assertEqual(speak_call['headers']['player2-resource'], 'companion-tts')
        self.assertEqual(speak_call['body']['speed'], 1.0)
        self.assertIs(speak_call['body']['play_in_app'], False)
        self.assertEqual(speak_call['body']['voice_ids'], ['v-gb-f1'])
        self.assertEqual(speak_call['body']['voice_language'], 'en_GB')
        self.assertEqual(speak_call['body']['advanced_voice'], dict(instructions='Dry and clipped.'))

        terms = voice.keyterms_for(dict(name='Dessa', sheet=sheet()), partner='Kaela',
                                   context=dict(party_with_you=['Carth', 'Bastila']))
        self.assertIn('Dessa', terms)
        self.assertIn('Kaela', terms)
        self.assertIn('Ebon Hawk', terms)
        client.start_stt(GAME_ID, keyterms=terms)
        start_call = next(c for c in opener.calls if c['path'] == '/stt/start')
        self.assertEqual(start_call['body']['timeout'], 30.0)
        self.assertIn('Dessa', start_call['body']['keyterms'])
        self.assertEqual(client.stop_stt(GAME_ID), 'Head for the Ebon Hawk.')


class ControllerVoiceIntegrationTests(unittest.TestCase):
    def setUp(self):
        FakeMind.calls = []
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword', 'reads_you': 'words', 'stt': True})
        s = sheet()
        s['identity'].update(name='Dessa', homeworld='Corellia', voice='Low, clipped Corellian cadence.')
        self.profile.set_sheet(s)
        self.profile.mark_introduced()
        self.bridge = TalkBridge()
        self.opener = FakeVoiceOpener(transcript='What do you make of Bastila?')
        self.vclient = voice.VoiceClient(opener=self.opener, base_url='http://127.0.0.1:4315/v1')
        self.controller = Controller(
            self.temp.name,
            self.profile,
            bridge=self.bridge,
            client_factory=FakeMind,
            voice_client=self.vclient,
        )
        self.controller._set(mode='player2')

    def tearDown(self):
        self.controller.voice.close(GAME_ID)
        for pool in (self.controller.executor, self.controller.health_executor, self.controller.memory_executor):
            pool.shutdown(wait=True, cancel_futures=True)
        self.controller.close_memory()
        self.temp.cleanup()

    def pump(self, predicate=None, timeout=3.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.controller.last_observe = 0
            self.controller.tick()
            if not self.controller.pending and (predicate is None or predicate()):
                return
            time.sleep(0.01)

    def test_conversation_screen_speaks_with_delivery_stops_on_skip_and_transcribes_mic(self):
        self.pump()
        self.bridge.clicks += 1
        self.pump(lambda: any(c['path'] == '/tts/speak' for c in self.opener.calls))
        speak_calls = [c for c in self.opener.calls if c['path'] == '/tts/speak']
        self.assertEqual(len(speak_calls), 1)
        self.assertIn('dry, low and unhurried', speak_calls[0]['body']['advanced_voice']['instructions'])
        # Cast voice is persisted on the profile and shown in snapshot.
        snap = self.controller.snapshot()
        self.assertEqual(snap['profile']['voice_tts']['gender'], 'female')
        self.assertEqual(snap['profile']['voice_tts']['language'], 'british_english')
        # With stt=True, row 4 on the conversation screen is [Speak or type something else].
        shown = self.bridge.opened[-1]
        self.assertEqual(shown['options'][4]['label'], voice.SPEAK_OR_TYPE)
        self.assertLessEqual(len(shown['options']), talk.ROWS)

        # Picking [Speak or type something else] stops active TTS, starts STT, and opens the listening screen.
        self.bridge.pick(4)
        self.pump(lambda: any(c['path'] == '/stt/start' for c in self.opener.calls))
        self.assertTrue(any(c['path'] == '/tts/stop' for c in self.opener.calls))
        listen_screen = self.bridge.opened[-1]
        self.assertIn('Listening through your microphone', listen_screen['line'])
        self.assertEqual(listen_screen['options'][0]['label'], voice.SEND_SPOKEN)

        # Picking [Send what I said] stops STT and feeds the spoken line into the conversation screen.
        before_speaks = len([c for c in self.opener.calls if c['path'] == '/tts/speak'])
        self.bridge.pick(0)
        self.pump(lambda: len([c for c in self.opener.calls if c['path'] == '/tts/speak']) > before_speaks)
        self.assertEqual(FakeMind.calls[-1]['message'], 'What do you make of Bastila?')
        self.assertTrue(FakeMind.calls[-1]['talk'])
        self.assertIn('What do you make of Bastila?', self.bridge.opened[-1]['line'])

    def test_panel_stt_commands_and_two_companion_voice_deduplication(self):
        # Peer companion in the same Company gets a distinct female voice.
        company = Company()
        self.controller.company = company
        company.join('Dessa', self.controller)
        self.profile.set_voice_tts(dict(id='v-gb-f1', name='Eleanor', gender='female', language='british_english'))

        peer_prof = ProfileStore(Path(self.temp.name) / 'peer.json')
        peer_prof.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword', 'reads_you': 'words'})
        s2 = sheet()
        s2['identity'].update(name='Dessa', homeworld='Corellia', voice='Low, clipped Corellian cadence.')
        s2['identity']['name'] = 'Kira'
        peer_prof.set_sheet(s2)
        peer_opener = FakeVoiceOpener(transcript='Cover the left flank.')
        peer_ctrl = Controller(
            self.temp.name,
            peer_prof,
            bridge=TalkBridge(),
            client_factory=FakeMind,
            company=company,
            voice_client=voice.VoiceClient(opener=peer_opener, base_url='http://127.0.0.1:4315/v1'),
        )
        peer_ctrl._set(mode='player2')
        company.join('Kira', peer_ctrl)
        try:
            self.assertIn('v-gb-f1', peer_ctrl._used_voice_ids())
            peer_ctrl.submit('stt_start', dict(source='panel'))
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and not any(c['path'] == '/stt/start' for c in peer_opener.calls):
                peer_ctrl.tick()
                time.sleep(0.01)
            peer_ctrl.submit('stt_stop', dict(send=True))
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and not any(c['path'] == '/tts/speak' for c in peer_opener.calls):
                peer_ctrl.tick()
                time.sleep(0.01)
            self.assertEqual(FakeMind.calls[-1]['message'], 'Cover the left flank.')
            peer_speak = next(c for c in peer_opener.calls if c['path'] == '/tts/speak')
            self.assertNotEqual(peer_speak['body']['voice_ids'], ['v-gb-f1'])
        finally:
            peer_ctrl.voice.close(GAME_ID)
            for pool in (peer_ctrl.executor, peer_ctrl.health_executor, peer_ctrl.memory_executor):
                pool.shutdown(wait=True, cancel_futures=True)
            peer_ctrl.close_memory()

    def test_tts_outage_never_blocks_or_raises_in_controller(self):
        self.opener.fail_tts = True
        self.controller.unanswered.append('Everything quiet ahead?')
        self.pump(lambda: any(c.startswith('coopsay ') for c in self.bridge.guest.commands))
        self.assertEqual(self.controller.snapshot()['error'], '')
        self.assertTrue(any('Everything quiet ahead?' in c for c in self.bridge.guest.commands))

    def test_ui_html_exposes_tts_stt_and_voice_controls(self):
        html = (Path(__file__).resolve().parents[1] / 'kotor_player2' / 'ui.html').read_text(encoding='utf-8')
        for elem_id in ('id="mic"', 'id="mic-cancel"', 'id="tts"', 'id="stt"', 'id="voice-id"'):
            self.assertIn(elem_id, html)


if __name__ == '__main__':
    unittest.main()
