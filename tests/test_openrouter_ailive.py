"""Tests for AiLive-style OpenRouter layer routing, live catalog browser, clipboard/credit APIs, spend cap, and Wave 11 bug fixes."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from test_any_model import Line, reply  # noqa: E402
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402
from test_launcher_server import _make_fake_mod_root  # noqa: E402
from test_plan import ListBridge, Planner  # noqa: E402

from kotor_player2 import backend, launcher_app, life, openrouter_catalog, openrouter_setup, persona  # noqa: E402
from kotor_player2.controller import Controller, _claim_active_here, _is_non_factual_claim  # noqa: E402
from kotor_player2.locker import Locker, LockerError  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error, answer_text, json_in  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

GOOD_READING = json.dumps(dict(
    reading='Partner asked a question.', attempt='ask', threat=False, claim=False, in_play=False,
    ask='none', wants='nothing', clear='clear', readings=[], needs_memory=False, search=[],
    people=[], places=['Tatooine'], happened='not_said', hours_ago=None,
))


class CatalogAndLayerRoutingTests(unittest.TestCase):
    def test_parse_models_filters_non_text_and_embeddings_and_tags_capabilities(self):
        payload = dict(data=[
            dict(
                id='anthropic/claude-haiku-5.5',
                name='Claude Haiku 5.5',
                description='Built for roleplay and creative storytelling.',
                context_length=200000,
                pricing=dict(prompt='0.0000001', completion='0.0000005'),
                supported_parameters=['response_format', 'structured_outputs'],
                architecture=dict(output_modalities=['text']),
                top_provider=dict(context_length=200000, max_completion_tokens=8192, is_moderated=False),
            ),
            dict(
                id='openai/text-embedding-3-small',
                name='Embedding Small',
                context_length=8192,
                pricing=dict(prompt='0.00000002', completion='0'),
                architecture=dict(output_modalities=['text']),
            ),
            dict(
                id='google/lyria-audio-test',
                name='Audio Model',
                context_length=32000,
                pricing=dict(prompt='0.000001', completion='0.000001'),
                architecture=dict(output_modalities=['audio', 'text']),
            ),
            dict(
                id='qwen/tiny-free:free',
                name='Tiny Free',
                context_length=8192,
                pricing=dict(prompt='0', completion='0'),
                supported_parameters=['reasoning'],
                architecture=dict(output_modalities=['text']),
                top_provider=dict(context_length=8192, max_completion_tokens=4096, is_moderated=True),
            ),
        ])
        parsed = openrouter_catalog.parse_models(payload)
        self.assertEqual([m['id'] for m in parsed], ['anthropic/claude-haiku-5.5', 'qwen/tiny-free:free'])
        haiku, tiny = parsed
        self.assertEqual((haiku['tier'], haiku['fits'], haiku['rp'], haiku['open']), ('budget', True, True, True))
        self.assertIn('RECOMMENDED', haiku['tags'])
        self.assertEqual((tiny['tier'], tiny['think'], tiny['open']), ('free', True, False))
        self.assertIn('FILTERED', tiny['tags'])
        self.assertEqual(set(openrouter_catalog.fit_warnings('combat', tiny)), {'NO JSON', 'TOO SMALL', 'SLOW', 'RATE LIMITED'})

    def test_filter_models_and_layer_map_cover_all_six_kotor_layers(self):
        self.assertEqual(openrouter_catalog.layer_for_call('companion_talk'), 'talk')
        self.assertEqual(openrouter_catalog.layer_for_call('companion_jedi_probe'), 'jedi')
        self.assertEqual(openrouter_catalog.layer_for_call('companion_interject'), 'combat')
        self.assertEqual(openrouter_catalog.layer_for_call('companion_level'), 'build')
        self.assertEqual(openrouter_catalog.layer_for_call('companion_life_chapter'), 'story')
        self.assertEqual(openrouter_catalog.layer_for_call('companion_reading'), 'upkeep')
        models = openrouter_catalog.seeded_fallback_models()
        page = openrouter_catalog.filter_models(models, kind='fits', sort='tested', layer='upkeep', page=1, per=3)
        self.assertEqual(len(page['rows']), 3)
        self.assertEqual(page['rows'][0]['id'], 'google/gemini-2.5-flash-lite')

    def test_layer_routing_reasoning_headroom_usage_cap_and_automatic_fallback(self):
        with tempfile.TemporaryDirectory() as root:
            route = backend.openrouter_route(
                'sk-or-v1-testkey1234567890',
                'anthropic/claude-haiku-5.5',
                layers=dict(upkeep='openai/gpt-oss-120b', jedi='qwen/broken-layer'),
                efforts=dict(upkeep='medium'),
                usd_hour_cap=0.50,
                root=root,
            )
            # Fake JSON answer with usage.cost
            line = Line(dict(
                choices=[dict(message=dict(content=GOOD_READING))],
                model='openai/gpt-oss-120b',
                usage=dict(cost=0.0025),
            ))
            client = Player2Client(GAME_ID, opener=line, route=route)
            client.read_line('Kellar', 'Hello?', places=[])
            sent = line.sent[0]['payload']
            self.assertEqual(sent['model'], 'openai/gpt-oss-120b')
            self.assertEqual(sent['usage'], dict(include=True))
            self.assertEqual(sent['reasoning'], dict(effort='medium', exclude=True))
            # Thinking headroom added above baseline 1500
            self.assertGreater(sent['max_tokens'], 1500)
            spend = openrouter_catalog.spend_summary(root)
            self.assertEqual(spend['calls_1h'], 1)
            self.assertAlmostEqual(spend['cost_1h'], 0.0025, places=6)

            # Cap enforcement negative check
            openrouter_catalog.record_spend(root, 0.60, layer='talk', model='anthropic/claude-haiku-5.5')
            with self.assertRaises(Player2Error) as raised:
                client.read_line('Kellar', 'Blocked?', places=[])
            self.assertIn('hourly cap', str(raised.exception))
            self.assertFalse(raised.exception.answered)

        # Layer automatic fallback to default model when layer model repeatedly returns empty
        with tempfile.TemporaryDirectory() as root2:
            route2 = backend.openrouter_route(
                'sk-or-v1-testkey1234567890',
                'anthropic/claude-haiku-5.5',
                layers=dict(upkeep='broken/empty-model'),
                root=root2,
            )
            line2 = Line(
                *[reply('') for _ in range(3)],
                reply(GOOD_READING, model='anthropic/claude-haiku-5.5'),
            )
            client2 = Player2Client(GAME_ID, opener=line2, route=route2)
            got = client2.read_line('Kellar', 'Fallback check?', places=['Tatooine'])
            self.assertEqual(got['reading'], 'Partner asked a question.')
            self.assertEqual(line2.sent[-1]['payload']['model'], 'anthropic/claude-haiku-5.5')

    def test_reply_wrapper_unwrap_and_degenerate_whitespace(self):
        wrapped = json.dumps({'final': json.dumps({'places': ['Korriban']})})
        self.assertEqual(json_in(wrapped)['places'], ['Korriban'])
        self.assertEqual(json.loads(answer_text(dict(content=wrapped)))['places'], ['Korriban'])
        junk = '{"final' + ' ' * 600
        self.assertEqual(answer_text(dict(content=junk)), '')


class ClipboardAndLauncherEndpointsTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == 'win32', 'the key locker uses Windows Data Protection')
    def test_clipboard_capture_scrubs_and_rejects_bad_keys(self):
        with tempfile.TemporaryDirectory() as root:
            scrubbed = []
            with self.assertRaises(LockerError):
                openrouter_catalog.save_key_from_clipboard(
                    root,
                    read_clip=lambda: 'not-a-valid-key',
                    clear_clip=lambda: scrubbed.append(True),
                )
            self.assertEqual(scrubbed, [])

            res = openrouter_catalog.save_key_from_clipboard(
                root,
                read_clip=lambda: '  sk-or-v1-clipsecret9876  ',
                clear_clip=lambda: scrubbed.append(True),
                check_fn=lambda r: dict(ok=True, state='ok', text='OpenRouter accepts this key: $4.20 left.'),
            )
            self.assertTrue(res['saved'])
            self.assertEqual(res['hint'], 'ending 9876')
            self.assertEqual(scrubbed, [True])
            self.assertTrue(Locker(root).has('openrouter'))

            status, msg = openrouter_catalog.format_key_check(200, dict(data=dict(limit_remaining=4.2, limit=10.0)))
            self.assertEqual(status, 'ok')
            self.assertIn('$4.20 of its $10.00 limit left', msg)
            self.assertEqual(openrouter_catalog.format_key_check(401, '')[0], 'refused')
            self.assertEqual(openrouter_catalog.format_key_check(402, '')[0], 'refused')

            openrouter_catalog.forget_key(root)
            self.assertFalse(Locker(root).has('openrouter'))

    def test_launcher_openrouter_http_endpoints_and_layer_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            state = launcher_app.LauncherState(root, balance_fn=lambda: 5000.0)
            server = launcher_app.make_launcher_server(state, port=0)
            threading.Thread(target=server.serve_forever, kwargs=dict(poll_interval=0.05), daemon=True).start()
            base = f'http://127.0.0.1:{server.server_port}'
            try:
                catalog = json.loads(urlopen(base + '/api/openrouter/models?kind=fits&per=4').read())
                self.assertTrue(catalog['ok'])
                self.assertGreaterEqual(len(catalog['rows']), 1)

                with mock.patch.object(
                    openrouter_catalog,
                    'save_key_from_clipboard',
                    return_value=dict(saved=True, hint='ending 4321', clipboard_cleared=True, check=dict(ok=True, text='OK')),
                ), mock.patch.object(openrouter_setup, 'check_key', return_value='OpenRouter reachable, key accepted.'):
                    req = Request(
                        base + '/api/openrouter/key-clipboard',
                        data=b'{}',
                        headers={'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token},
                        method='POST',
                    )
                    clip_res = json.loads(urlopen(req).read())
                    self.assertTrue(clip_res['ok'])
                    self.assertEqual(clip_res['hint'], 'ending 4321')

                    Locker(root).put('openrouter', 'sk-or-v1-testkey4321', new_passphrase='')
                    cfg_req = Request(
                        base + '/api/configure-ai',
                        data=json.dumps(dict(
                            provider='openrouter',
                            model='anthropic/claude-haiku-5.5',
                            layers=dict(combat='google/gemini-2.5-flash', upkeep='google/gemini-2.5-flash-lite'),
                            efforts=dict(story='high'),
                            usd_hour_cap=1.0,
                        )).encode('utf-8'),
                        headers={'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token},
                        method='POST',
                    )
                    cfg_res = json.loads(urlopen(cfg_req).read())
                    self.assertTrue(cfg_res['ok'])

                st = json.loads(urlopen(base + '/api/state').read())['ai_config']
                self.assertEqual(st['layers'], dict(combat='google/gemini-2.5-flash', upkeep='google/gemini-2.5-flash-lite'))
                self.assertEqual(st['efforts'], dict(story='high'))
                self.assertEqual(st['usd_hour_cap'], 1.0)
            finally:
                server.shutdown()
                server.server_close()


class LiveTranscriptRegressionTests(unittest.TestCase):
    def test_spatial_claims_and_rallying_pep_talk_do_not_relapse_on_taris(self):
        self.assertTrue(_is_non_factual_claim("There's only survivors here, and it's our job to survive.", 'tell'))
        self.assertFalse(_claim_active_here(dict(line='No enemies here right now.', module='end_m01aa'), 'tar_m02aa'))
        self.assertTrue(_claim_active_here(dict(line='I was born on Corellia.', module='end_m01aa'), 'tar_m02aa'))
        sys_msg, _ = (m['content'] for m in persona.found_out_messages(
            'Kellar',
            ['[Said at Endar Spire - Command Module, which you have since left] Only survivors here.'],
            ['Arrived at Taris.'],
            'OrganicHost',
        ))
        self.assertIn('which you have since left', sys_msg)
        self.assertIn('is not a lie', sys_msg.lower())

    def test_fight_appraisal_blocks_impossible_midcombat_revive_blame(self):
        sys_msg, _ = (m['content'] for m in persona.appraisal_messages(
            dict(name='Kellar', sheet=sheet('Kellar'), personality=''),
            ['Fought two Battle Droids. All of them went down. Kellar fell during it.'],
            'OrganicHost',
            0,
            'fight',
        ))
        self.assertIn('no one can lift a fallen ally mid-battle', sys_msg)

    def test_life_sibling_only_child_rejection_and_no_midword_truncation(self):
        bad_bones = dict(
            family=[
                dict(name='Mara', relation='mother', older_by=22, alive=True, fate='Lives on Tatooine.'),
                dict(name='Lysa', relation='sister', older_by=-2, alive=True, fate='Younger sister.'),
            ],
            timeline=[
                dict(age=0, what='Born as the only child of Mara on Tatooine.'),
                dict(age=3, what='Walked in the dunes.'),
                dict(age=6, what='Learned repairs.'),
                dict(age=10, what='Helped travelers.'),
                dict(age=14, what='Apprenticed at dockyard.'),
                dict(age=16, what='Fixed a freighter.'),
                dict(age=18, what='Joined Republic security.'),
                dict(age=19, what='Stationed on Endar Spire.'),
            ],
        )
        with self.assertRaisesRegex(ValueError, 'only child'):
            life.check_skeleton(bad_bones, dict(identity=dict(name='Kellar', age=19)))

        valid_bones = dict(bad_bones, timeline=[dict(age=0, what='Born on Tatooine to Mara.')] + bad_bones['timeline'][1:])
        valid_bones['timeline'][5]['what'] = 'A very long event ' + ('sentence ' * 25) + 'that ended cleanly.'
        prof = dict(name='Kellar', sheet=dict(identity=dict(name='Kellar', age=19, homeworld='Tatooine', occupation='Guard')), life=valid_bones)
        bones_text = '\n'.join(life.bones(prof, valid_bones))
        self.assertIn('(2 years younger than you.)', bones_text)
        ch = life.fallback_chapter(prof, valid_bones, 'born')
        self.assertTrue(ch['text'].rstrip().endswith(('.', '!', '?')))
        long_text = ('The shipyard bells echoed over the oil docks every dawn. ' * 18).strip()
        long_ch = life.check_chapter(dict(text=long_text, from_age=0, to_age=8, people=[], tell='freely', public=''), 19, 'home')
        self.assertLessEqual(len(long_ch['text']), 700)
        self.assertTrue(long_ch['text'].endswith('.'))

    def test_area_sweep_redirects_non_container_placeable_and_skips_unreachable_step(self):
        import time

        tmp = temp_dir()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        prof = ProfileStore(root / 'profile.json')
        prof.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword', 'reads_you': 'words'})
        prof.set_sheet(sheet('Kellar'))
        prof.mark_introduced()
        prof.set_nature(dict(temperament='steady', why=''))

        bench = dict(id=300, name='Workbench', tag='bench', type='placeable', pos=[20.0, 0.0, 0.0], open=False, locked=False, container=False, dist=20.0)
        box_a = dict(id=302, name='Plasteel cylinder', tag='b2', type='placeable', pos=[22.0, 0.0, 0.0], open=False, locked=False, container=True, dist=22.0)
        box_b = dict(id=301, name='Metal Box', tag='b1', type='placeable', pos=[26.0, 0.0, 0.0], open=False, locked=False, container=True, dist=26.0)

        class BenchSweepBridge(ListBridge):
            def __init__(self):
                super().__init__()
                self.things = [dict(bench), dict(box_a), dict(box_b)]
                self.looted = []

            def take_for_player(self, target_id):
                t = next((x for x in self.things if x['id'] == target_id), None)
                if not t:
                    return None
                t['empty'] = True
                self.looted.append(target_id)
                return dict(container=t['name'], items=[dict(tpl='g_i_medeqpmnt01', name='Medpac', stack=1)], credits=5)

            def intent(self, intent):
                res = super().intent(intent)
                if intent['kind'] == 'interact':
                    t = next((x for x in self.things if x['id'] == intent['target_id']), None)
                    if t:
                        self.last_attempt = dict(
                            kind='interact', skill=None, id=t['id'], name=t['name'],
                            locked=t.get('locked'), open=t.get('open'), container=bool(t.get('container')),
                            since=time.monotonic(), type='placeable', far=1.0,
                        )
                return res

        class BenchPickingMind(Planner):
            def decide(self, profile, message, context, memory=None, talk=False):
                return dict(
                    reply='Checking containers and the workbench.',
                    intent=dict(kind='interact', target_id=300, skill=None),
                    then=[dict(kind='interact', target_id=300, skill=None)],
                    task='search area for gear', build=None, remember=[],
                )

        br = BenchSweepBridge()
        ctrl = Controller(root, prof, bridge=br, client_factory=lambda gid: BenchPickingMind(gid))
        self.addCleanup(lambda: (
            [p.shutdown(wait=True, cancel_futures=True) for p in (
                ctrl.executor, ctrl.early_executor, ctrl.held_executor, ctrl.health_executor,
                ctrl.memory_executor, ctrl.life_executor, ctrl.table_executor,
            )],
            ctrl.close_memory(),
        ))
        ctrl._set(mode='player2')
        ctrl.chance = lambda: 0.99
        ctrl.last_life = float('inf')
        ctrl.last_observe = 0
        ctrl.tick()
        ctrl._chat('explore this area for gear and grab anything useful')
        while ctrl.pending:
            ctrl._finish()
            time.sleep(0.01)

        # Redirected off non-container Workbench (300) onto closest container (302 @ 22m), queuing 301 (@ 26m) next!
        self.assertEqual(ctrl.intent['target_id'], 302)
        self.assertTrue(ctrl.area_sweep_active)
        # Even if first box (302 @ 22m) times out unreachable, area_sweep skips cleanly to next queued container (301) instead of aborting!
        ctrl.step['since'] -= 60
        br.last_attempt['since'] -= 60
        ctrl.last_observe = 0
        ctrl.tick()
        self.assertEqual(ctrl.intent['target_id'], 301)
        br.own = [box_b['pos'][0] - 0.5, box_b['pos'][1], 0.0]
        for _ in range(4):
            ctrl.last_observe = 0
            ctrl.tick()
            time.sleep(0.01)
        self.assertEqual(br.looted, [301])

    def test_said_again_note_bans_paraphrase_stems_and_preserves_short_contract(self):
        from kotor_player2.player2 import said_again_note
        from kotor_player2.talk import options_rules

        short_note = said_again_note("I'm not a medic; get to the exit.")
        self.assertIn('the very words you said a little while ago: "I\'m not a medic; get to the exit."', short_note)
        self.assertIn('you may hold to the same thing', short_note)
        self.assertNotIn('Do NOT re-introduce yourself', short_note)

        intro_note = said_again_note(
            "Kellar here - drill instructor from the Endar Spire, lost my freighter but still hunting a ship that can cut through the unknown.",
            ignore_names=('Kellar', 'OrganicHost'),
        )
        self.assertIn('Do NOT re-introduce yourself', intro_note)
        for stem in ('drill', 'freighter', 'instructor', 'spire'):
            self.assertIn(stem, intro_note)
        self.assertNotIn('kellar', intro_note.lower().split('concrete new details')[0].split('earlier line:')[1])

        rules_txt = options_rules('Kellar')
        self.assertIn('Never offer an option that asks who you are or repeats a topic or question', rules_txt)

    def test_enet_reconnect_reapplies_talkable_pack_ui_and_resets_talk_seen(self):
        import time
        from kotor_player2.controller import Controller

        tmp = temp_dir()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / 'local' / 'player2').mkdir(parents=True, exist_ok=True)
        prof = ProfileStore(root / 'profile.json')
        prof.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword', 'reads_you': 'words'})
        prof.set_sheet(sheet('Kellar'))
        prof.mark_introduced()

        class ReconnectBridge:
            host = type('DummyHost', (), {'cmd': staticmethod(lambda c: {'ok': True, 'output': []}), 'state': staticmethod(lambda c='': {})})()
            guest = type('DummyGuest', (), {'cmd': staticmethod(lambda c: {'ok': True, 'output': []}), 'state': staticmethod(lambda c='': {})})()
            gear_tick = None

            def __init__(self):
                self.cid = 1
                self.talkable = False
                self.reqs = 0
                self.talk_marks = []
                self.pack_marks = []

            def observe(self):
                return dict(
                    connected=True, module='ebo_m12aa', actions_allowed=True,
                    own=dict(id=812, name='Kellar', hp=20, maxhp=20, pos=[0, 0, 0]),
                    leader=dict(id=2, name='Host', hp=20, maxhp=20, pos=[1, 0, 0]),
                    party_with_you=[], travellers={}, nearby=[], fighting=False,
                    security_camera=False, legends=[],
                )

            def _host_seat(self):
                return dict(id=self.cid, name='Kellar', welcomed=True, guest=dict(id=812, talkable=self.talkable, talkRequests=self.reqs))

            def seat_talk_status(self):
                return (self.cid, self.talkable, self.reqs)

            def talk_mark(self, on=True):
                self.talk_marks.append((self.cid, on))
                self.talkable = bool(on)
                return True

            def pack_mark(self, on=True):
                self.pack_marks.append((self.cid, on))
                return True

            def pack_events(self):
                return []

            def chat_time(self):
                pass

            def talk_requests(self):
                return self.reqs

            def talk_open(self, spec):
                return dict(opened=len(self.talk_marks), running=True)

            def talk_state(self):
                return dict(opened=1, running=False)

            def gear(self):
                return dict(bag=[], slots=[])

            def ready(self):
                return False

            def follow(self):
                return 'Following'

            def intent(self, intent):
                return 'Follow'

            def level_offers(self):
                return None

            def player_stats(self):
                return dict(tag='player')

            def close(self):
                pass

        asked = []

        class TalkMind:
            def __init__(self, gid):
                pass

            def decide(self, profile, message, context, memory=None, talk=False):
                asked.append((message, talk))
                return dict(
                    reply='Back with you.', intent=dict(kind='follow', target_id=None, skill=None),
                    build=None, remember=[],
                    options=[dict(label='Ask what happened', line='Did you drop out?', attempt='none', hard='easy')] * 3,
                )

        br = ReconnectBridge()
        ctrl = Controller(root, prof, bridge=br, client_factory=lambda gid: TalkMind(gid))
        self.addCleanup(lambda: (
            [p.shutdown(wait=True, cancel_futures=True) for p in (
                ctrl.executor, ctrl.early_executor, ctrl.held_executor, ctrl.health_executor,
                ctrl.memory_executor, ctrl.life_executor, ctrl.table_executor,
            )],
            ctrl.close_memory(),
        ))
        ctrl._set(mode='player2')
        ctrl.last_life = float('inf')
        ctrl.last_observe = 0
        ctrl.tick()
        self.assertEqual(br.talk_marks, [(1, True)])
        self.assertEqual(br.pack_marks, [(1, True)])

        # Simulate prior clicks on coop_guest_1 raising talk_seen to 2
        br.reqs = 2
        ctrl.talk_seen = 2

        # Simulate ENet auto-reconnect spawning coop_guest_2 (cid=2, talkable=False, talkRequests=0)
        br.cid = 2
        br.talkable = False
        br.reqs = 0
        ctrl.last_observe = 0
        ctrl.tick()
        self.assertEqual(br.talk_marks, [(1, True), (2, True)])
        self.assertEqual(br.pack_marks, [(1, True), (2, True)])
        self.assertEqual(ctrl.talk_seen, 0)

        # Very first click on coop_guest_2 (talkRequests=1) MUST trigger TURN_TO_TALK!
        br.reqs = 1
        ctrl.last_observe = 0
        ctrl.tick()
        while ctrl.pending:
            ctrl._finish()
            time.sleep(0.01)
        self.assertEqual(len(asked), 1)
        self.assertTrue(asked[0][1])

    def test_openrouter_layers_live_check_script_compiles_and_fails_cleanly_without_key(self):
        import importlib.util
        import io
        from contextlib import redirect_stdout

        target = ROOT / 'tools' / 'openrouter_layers_live_check.py'
        self.assertTrue(target.is_file())
        spec = importlib.util.spec_from_file_location('openrouter_layers_live_check', target)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        # Negative check: without OPENROUTER_API_KEY and when backend=player2, returns 1 cleanly instead of throwing
        with mock.patch.object(os, 'environ', dict(os.environ, KOTOR_PLAYER2_BACKEND='player2',
                                                   OPENROUTER_API_KEY='')):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = mod.main([])
            self.assertEqual(rc, 1)
            self.assertIn('[FAIL]', buf.getvalue())

    def test_wave12_life_bones_age_hint_structured_validation_retry_and_appraisal_partner_grounding(self):
        import io
        from kotor_player2 import life, persona
        from kotor_player2.player2 import Player2Client

        # 1. Older companions (age >= 45) get explicit max_living_gap guidance in skeleton_messages
        older_prof = dict(sheet('Kellar'))
        older_prof['identity'] = dict(older_prof['identity'], age=63)
        skel_sys = life.skeleton_messages(dict(name='Kellar', sheet=older_prof))[0]['content']
        self.assertIn('older_by > 32', skel_sys)
        self.assertIn('"alive": false', skel_sys)

        # 2. _structured sends validation error hint on retry after ValueError
        seen_user = []

        class ValidationRetryOpener:
            def open(self, request, timeout):
                payload = json.loads(request.data)
                seen_user.append(payload['messages'][-1]['content'])
                ans = dict(ok=True) if len(seen_user) >= 2 else dict(ok=False)
                return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=json.dumps(ans)))])).encode('utf-8'))

        def _check(v):
            if not v.get('ok'):
                raise ValueError('bad gap for Kaden')
            return v

        client = Player2Client(GAME_ID, opener=ValidationRetryOpener())
        got = client._structured(
            [dict(role='system', content='Sys'), dict(role='user', content='Go')],
            'companion_life_bones',
            dict(type='object', additionalProperties=False, required=['ok'], properties=dict(ok=dict(type='boolean'))),
            'companion-persona',
            _check,
            temperature=0.0,
            max_tokens=300,
            failed='Failed.',
        )
        self.assertEqual(got, dict(ok=True))
        self.assertEqual(len(seen_user), 2)
        self.assertIn('[Fix this validation error in your JSON: bad gap for Kaden]', seen_user[1])

        # 3. Post-fight appraisal_messages grounds travelling partner explicitly
        app_sys, app_usr = (m['content'] for m in persona.appraisal_messages(
            dict(name='Kellar', sheet=older_prof, alignment=dict(value=65, why='Mercy matters.'), played=100),
            ['Duros said: "I will move the bodies."', 'OrganicHost came out of it unhurt.'],
            partner='OrganicHost',
            shift=0,
            kind='fight',
        ))
        self.assertIn('Your travelling partner is OrganicHost', app_sys)
        self.assertIn('never thank, praise, or address a bystander or NPC', app_sys)
        self.assertIn('YOUR TRAVELLING PARTNER: OrganicHost', app_usr)

    def test_wave13_partner_name_persistence_and_epilogue_lowercase_fallback(self):
        from kotor_player2 import epilogue

        with temp_dir() as raw_run:
            run = Path(raw_run)
            store = ProfileStore(run / 'profile.json')
            store.set_sheet(sheet('Dessa'))
            ctrl = Controller(run, store, bridge=ListBridge(), client_factory=Planner)
            self.addCleanup(lambda: (
                [p.shutdown(wait=True, cancel_futures=True) for p in (
                    ctrl.executor, ctrl.early_executor, ctrl.held_executor, ctrl.health_executor,
                    ctrl.memory_executor, ctrl.life_executor, ctrl.table_executor,
                )],
                ctrl.close_memory(),
            ))
            # Negative/empty fallback is lowercase (never mid-sentence "Your partner")
            self.assertEqual(ctrl._partner_name(), 'your partner')
            # Observing a leader caches real name across transient warps when leader is absent
            ctrl._set(context=dict(leader=dict(name='Revan'), module='ebo_m12aa'))
            self.assertEqual(ctrl._partner_name(), 'Revan')
            ctrl._set(context=dict(leader={}, module='sta_m45ad'))
            self.assertEqual(ctrl._partner_name(), 'Revan')
            # Journey reset clears cached partner
            ctrl._journey_reset()
            self.assertEqual(ctrl._partner_name(), 'your partner')

        facts = epilogue.journey_facts(dict(name='Dessa', sheet=sheet('Dessa')), partner='Your partner')
        self.assertEqual(facts['partner'], 'their partner')

    def test_wave13_side_goal_stands_and_diary_spoken_notes(self):
        from kotor_player2 import diary, goal

        side0 = dict(kind='side', detail='light', count=3, why='Reason.', born='', progress=0, done=False, played=0, since=0, ended=0, seen=[], known=True)
        side1 = dict(side0, progress=1)
        self.assertEqual(goal._stands(side0), 'So far: 0 of 3 (none seen yet).')
        self.assertEqual(goal._stands(side1), 'So far: 1 of 3 (1 time already seen, 2 more to go).')

        msgs = diary.entry_messages('WHO YOU ARE\nOren.', ['A fight.'], '', 'Host', voice='Long sentences.')
        sys_txt = msgs[0]['content']
        self.assertIn('Write no image or comparison', sys_txt)
        self.assertIn('Do not bring in old wishes or backstory', sys_txt)
        self.assertIn('first person ("I")', sys_txt)
        self.assertIn('first person ("I")', diary.ENTRY_SCHEMA['properties']['entry']['description'])

    def test_wave13_chat_lines_semicolon_style_dedup_and_overbudget_error(self):
        from concurrent.futures import Future
        from kotor_player2.budget import OverBudget
        from kotor_player2.engine import chat_lines

        self.assertEqual(
            chat_lines('I fell; the Rakghoul and Sith Trooper lie dead.'),
            ['I fell - the Rakghoul and Sith Trooper lie dead.'],
        )
        self.assertEqual(chat_lines('Hello\nquit;warp somewhere\x00'), ['Hello quit warp somewhere'])

        with temp_dir() as raw_run:
            run = Path(raw_run)
            store = ProfileStore(run / 'profile.json')
            store.set_sheet(sheet('Bror'))
            ctrl = Controller(run, store, bridge=ListBridge(), client_factory=Planner)
            self.addCleanup(lambda: (
                [p.shutdown(wait=True, cancel_futures=True) for p in (
                    ctrl.executor, ctrl.early_executor, ctrl.held_executor, ctrl.health_executor,
                    ctrl.memory_executor, ctrl.life_executor, ctrl.table_executor,
                )],
                ctrl.close_memory(),
            ))

            # OverBudget message (85 chars) is not clipped mid-word to "...was not )."
            err_fut = Future()
            err_fut.set_exception(OverBudget(
                'Call limit reached (6 a minute for all companions); companion_appraisal was not made.',
                minute=True,
            ))
            ctrl.pending = (err_fut, ctrl.epoch, ('appraise', dict(asked='fight')))
            ctrl._finish()
            self.assertIn('companion_appraisal was not made.', ctrl.snapshot()['last_action'])

            # Identical _maybe_style result does not duplicate "settled how they fight" in memory
            ctx = dict(module='danm13', own_sheet=dict(feats=[], powers=[]))
            f1 = Future()
            f1.set_result(dict(feats=True, powers=True, grenades=False, why='Trained attacks first.'))
            ctrl.style_future = f1
            ctrl._maybe_style(ctx, now=100.0)
            f2 = Future()
            f2.set_result(dict(feats=True, powers=True, grenades=False, why='Reworded identical pick.'))
            ctrl.style_future = f2
            ctrl._maybe_style(ctx, now=200.0)
            noted = [e['text'] for e in ctrl._memory().select(kinds=('noted',)) if 'settled how they fight' in e['text']]
            self.assertEqual(len(noted), 1)
            f3 = Future()
            f3.set_result(dict(feats=True, powers=True, grenades=True, why='Now carrying grenades.'))
            ctrl.style_future = f3
            ctrl._maybe_style(ctx, now=300.0)
            noted2 = [e['text'] for e in ctrl._memory().select(kinds=('noted',)) if 'settled how they fight' in e['text']]
            self.assertEqual(len(noted2), 2)


if __name__ == '__main__':
    unittest.main()
