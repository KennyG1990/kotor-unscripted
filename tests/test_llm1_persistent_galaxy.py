"""Tests for #243 (`[LLM-1]`) Persistent Galaxy Slice: R5 (model ToneRead + NpcRoleRag embedder),
R6 (full shape_note + strict OpenRouter json_schema + 400 downgrade), R7 (unified MMO trace,
CallBudget, hourly caps), R8 (cached default opener), and Gap 8 (`CALL_TO_LAYER`).
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = Path(__file__).resolve().parent
for _p in (ROOT, TESTS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from test_any_model import Line, reply  # noqa: E402
from test_character_sheet import GAME_ID  # noqa: E402
from test_dynamic_quests_and_origins import ChatCapableHost  # noqa: E402
from test_sandbox_server import _make_fake_mod_root  # noqa: E402

from kotor_player2 import (  # noqa: E402
    ailive_cards as cards_mod,
    ailive_decisions as dec_mod,
    ailive_negotiate as neg_mod,
    backend,
    budget as budget_mod,
    compiler,
    dynamic_quests as dq_mod,
    openrouter_catalog as or_cat,
    player2 as p2_mod,
    sandbox as sbx_mod,
    sandbox_server as sbx_srv,
    story_director as story_mod,
)
from kotor_player2.mmo_server.ai_router import HourlyCapError  # noqa: E402


def _http_err(code: int, body: str = '') -> HTTPError:
    import io
    return HTTPError('https://openrouter.ai', code, 'err', {}, io.BytesIO(body.encode('utf-8')))


class _CapturingLiveLine(Line):
    """Test opener returning queued answers plus embedding vectors on `/embeddings` requests."""

    def __init__(self, *answers, vectors=None):
        super().__init__(*answers)
        self.vectors = list(vectors or ())
        self.embed_batches: list[list[str]] = []

    def open(self, request, timeout):
        raw = json.loads(request.data.decode('utf-8')) if request.data else {}
        if str(getattr(request, 'full_url', '')).endswith('/embeddings'):
            inputs = list(raw.get('input') or ())
            self.embed_batches.append(inputs)
            self.sent.append({'url': request.full_url, 'payload': raw, 'headers': {k.lower(): v for k, v in request.header_items()}})
            rows = []
            for idx, txt in enumerate(inputs):
                low = str(txt).lower()
                vec = [1.0 if ('reactor' in low or 'sabotage' in low) else 0.0,
                       1.0 if ('cantina' in low or 'ale' in low) else 0.0] + [0.0] * (p2_mod.EMBED_DIMS - 2)
                rows.append({'index': idx, 'embedding': vec})
            import io
            resp = io.BytesIO(json.dumps({'data': rows}).encode('utf-8'))
            resp.status = 200
            return resp
        return super().open(request, timeout)


class TestR6ShapeNoteAndStrictJsonSchema(unittest.TestCase):
    def test_shape_note_describes_bounds_required_and_optional_fields(self):
        schema = {
            'type': 'object',
            'additionalProperties': False,
            'properties': {
                'reply': {'type': 'string', 'minLength': 6, 'maxLength': 220},
                'offer_index': {'type': 'integer', 'minimum': -1, 'maximum': 4},
                'tags': {'type': 'array', 'minItems': 1, 'maxItems': 3, 'items': {'type': 'string', 'maxLength': 24}},
                'note': {'type': 'string', 'maxLength': 80},
                'meta': {
                    'type': 'object',
                    'properties': {
                        'kind': {'type': 'string', 'enum': ['a', 'b']},
                        'hint': {'type': 'string', 'maxLength': 40},
                    },
                    'required': ['kind'],
                },
            },
            'required': ['reply', 'offer_index', 'tags', 'meta'],
        }
        note = p2_mod.shape_note(schema)
        self.assertIn('"reply": string (6..220 chars)', note)
        self.assertIn('"offer_index": integer (-1..4)', note)
        self.assertIn('"tags": list of string (<=24 chars) (1..3 items)', note)
        self.assertIn('"note": string (<=80 chars) (optional)', note)
        self.assertIn('"hint": string (<=40 chars) (optional)', note)
        self.assertIn('Required: "reply", "offer_index", "tags", "meta"; optional: "note".', note)

        all_req_note = p2_mod.shape_note(dec_mod.TONE_READ_SCHEMA)
        self.assertIn('All fields are required.', all_req_note)
        self.assertNotIn('(optional)', all_req_note)

    def test_strict_json_schema_used_for_capable_openrouter_models_and_downgrades_cleanly(self):
        strict_schema = {
            'type': 'object',
            'additionalProperties': False,
            'properties': {
                'tone': {'type': 'string', 'enum': ['threatening', 'neutral']},
                'reason': {'type': 'string', 'maxLength': 60},
            },
            'required': ['tone', 'reason'],
        }
        non_strict_schema = {
            'type': 'object',
            'additionalProperties': False,
            'properties': {'tone': {'type': 'string'}, 'extra': {'type': 'string'}},
            'required': ['tone'],
        }
        models = or_cat.parse_models({'data': [
            {
                'id': 'strict/capable-model',
                'pricing': {'prompt': '0.0001', 'completion': '0.0002'},
                'supported_parameters': ['response_format', 'structured_outputs', 'reasoning'],
                'context_length': 128000,
                'top_provider': {'max_completion_tokens': 4096},
            },
            {
                'id': 'loose/json-only-model',
                'pricing': {'prompt': '0.0001', 'completion': '0.0002'},
                'supported_parameters': ['response_format'],
                'context_length': 64000,
                'top_provider': {'max_completion_tokens': 4096},
            },
        ]})
        with mock.patch.object(or_cat, 'current_models', return_value=models):
            # 1. Strict OpenRouter model + strict schema -> response_format='json_schema'
            line1 = Line(reply(json.dumps({'tone': 'neutral', 'reason': 'ok'})))
            c1 = p2_mod.Player2Client(GAME_ID, opener=line1, route=backend.openrouter_route('sk-or-v1-testkey1234', 'strict/capable-model'))
            c1._structured_call([{'role': 'user', 'content': 'hi'}], 'sandbox_tone_read', strict_schema, 'sandbox', lambda v: v, temperature=0.2, max_tokens=120, failed='fail')
            rf1 = line1.sent[0]['payload']['response_format']
            self.assertEqual(rf1['type'], 'json_schema')
            self.assertTrue(rf1['json_schema']['strict'])
            self.assertEqual(rf1['json_schema']['name'], 'sandbox_tone_read')
            self.assertEqual(rf1['json_schema']['schema'], strict_schema)

            # 2. Same strict model + non-strict schema (optional key) -> json_object
            line2 = Line(reply(json.dumps({'tone': 'neutral'})))
            c2 = p2_mod.Player2Client(GAME_ID, opener=line2, route=backend.openrouter_route('sk-or-v1-testkey1234', 'strict/capable-model'))
            c2._structured_call([{'role': 'user', 'content': 'hi'}], 'opt_call', non_strict_schema, 'sandbox', lambda v: v, temperature=0.2, max_tokens=120, failed='fail')
            self.assertEqual(line2.sent[0]['payload']['response_format'], {'type': 'json_object'})

            # 3. Loose OpenRouter model (no structured_outputs) -> json_object
            line3 = Line(reply(json.dumps({'tone': 'neutral', 'reason': 'ok'})))
            c3 = p2_mod.Player2Client(GAME_ID, opener=line3, route=backend.openrouter_route('sk-or-v1-testkey1234', 'loose/json-only-model'))
            c3._structured_call([{'role': 'user', 'content': 'hi'}], 'sandbox_tone_read', strict_schema, 'sandbox', lambda v: v, temperature=0.2, max_tokens=120, failed='fail')
            self.assertEqual(line3.sent[0]['payload']['response_format'], {'type': 'json_object'})

            # 4. Player2 route keeps json_object
            line4 = Line(reply(json.dumps({'tone': 'neutral', 'reason': 'ok'})))
            c4 = p2_mod.Player2Client(GAME_ID, opener=line4, route=backend.player2_route())
            c4._structured_call([{'role': 'user', 'content': 'hi'}], 'sandbox_tone_read', strict_schema, 'sandbox', lambda v: v, temperature=0.2, max_tokens=120, failed='fail')
            self.assertEqual(line4.sent[0]['payload']['response_format'], {'type': 'json_object'})

            # 5. Recovery: 400 rejecting json_schema downgrades FIRST to json_object (keeping usage/reasoning),
            #    then 400 rejecting json_object drops extras cleanly on retry 3.
            line5 = Line(
                _http_err(400, '{"error":{"message":"json_schema unsupported"}}'),
                _http_err(400, '{"error":{"message":"response_format unsupported"}}'),
                reply(json.dumps({'tone': 'neutral', 'reason': 'ok'})),
            )
            c5 = p2_mod.Player2Client(GAME_ID, opener=line5, route=backend.openrouter_route('sk-or-v1-testkey1234', 'strict/capable-model'))
            c5._structured_call([{'role': 'user', 'content': 'hi'}], 'sandbox_tone_read', strict_schema, 'sandbox', lambda v: v, temperature=0.2, max_tokens=120, failed='fail')
            self.assertEqual(len(line5.sent), 3)
            self.assertEqual(line5.sent[0]['payload']['response_format']['type'], 'json_schema')
            self.assertEqual(line5.sent[1]['payload']['response_format'], {'type': 'json_object'})
            self.assertEqual(line5.sent[1]['payload']['usage'], {'include': True})
            self.assertNotIn('response_format', line5.sent[2]['payload'])


class TestR7UnifiedMmoTraceBudgetAndCaps(unittest.TestCase):
    def test_mmo_calls_write_sanitized_trace_and_respect_call_budget_without_blocking(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            secret_token = 'SUPER_SECRET_USER_SPEECH_XYZ'
            line = Line(
                reply(json.dumps({'title': 'Track Smugglers', 'briefing': 'Sweep the lower docks cleanly.'})),
                _http_err(503, 'upstream unavailable'),
                _http_err(503, 'upstream unavailable'),
                _http_err(503, 'upstream unavailable'),
                _http_err(503, 'upstream unavailable'),
                _http_err(503, 'upstream unavailable'),
            )

            def live_flag_client(gid, *, route=None, root=None, **kw):
                c = p2_mod.Player2Client(gid, opener=line, route=route, root=root)
                # Force trace_path explicitly as if opener were None (live=True) while keeping mock opener
                c.trace_path = compiler.trace_path(root)
                return c

            cb = budget_mod.CallBudget(per_minute=2, clock=lambda: 100.0, sleep=lambda s: None)
            cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', ai_provider='player2', max_llm_calls_per_hour=10).clean()
            router = sbx_srv.SandboxAiRouter(root, cfg, explicit_key='', client_factory=live_flag_client, call_budget=cb)
            try:
                out, _, _ = router._call_structured(
                    [{'role': 'system', 'content': 'Write contract.'}, {'role': 'user', 'content': secret_token}],
                    'sandbox_dynamic_quest',
                    {'type': 'object', 'additionalProperties': False, 'properties': {'title': {'type': 'string'}, 'briefing': {'type': 'string'}}, 'required': ['title', 'briefing']},
                    lambda v: v,
                )
                self.assertEqual(out['title'], 'Track Smugglers')
                # Sanitized trace written without prompt words
                tpath = compiler.trace_path(root)
                self.assertTrue(tpath.exists())
                raw_trace = tpath.read_text(encoding='utf-8')
                self.assertNotIn(secret_token, raw_trace)
                row = json.loads(raw_trace.splitlines()[-1])
                self.assertEqual(row['call'], 'sandbox_dynamic_quest')
                self.assertEqual(row['surface'], 'sandbox')
                self.assertEqual(len(cb.calls), 1)

                # Unanswered upstream error calls give_back (charge refunded!)
                with self.assertRaises(p2_mod.Player2Error):
                    router._call_structured(
                        [{'role': 'user', 'content': 'retry check'}],
                        'sandbox_dynamic_quest',
                        {'type': 'object', 'properties': {'x': {'type': 'string'}}},
                        lambda v: v,
                    )
                self.assertEqual(len(cb.calls), 1)
                self.assertGreaterEqual(cb.snapshot()['counts']['sandbox'].get('unanswered', 0), 1)

                # Fill minute capacity -> next sandbox_ call raises OverBudget IMMEDIATELY (0s wait, never 30s)
                cb.take('sandbox_dynamic_quest', 'sandbox')
                t0 = time.monotonic()
                with self.assertRaises(budget_mod.OverBudget):
                    router._call_structured(
                        [{'role': 'user', 'content': 'over cap'}],
                        'sandbox_dynamic_quest',
                        {'type': 'object', 'properties': {'x': {'type': 'string'}}},
                        lambda v: v,
                    )
                self.assertLess(time.monotonic() - t0, 0.2)
            finally:
                router.shutdown()

    def test_hourly_cap_guards_every_mmo_call_kind_and_never_blocks_ping(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            calls = []

            class SpyClient:
                last_model = 'mock-p2'

                def __init__(self, gid, *, route=None, root=None, **kw):
                    pass

                def _structured_call(self, messages, name, schema, resource, check, **kw):
                    calls.append(name)
                    if name == 'sandbox_server_ping':
                        return check({'connected': True, 'greeting': 'Online.'})
                    if name == 'sandbox_npc_chat':
                        return check({'reply': 'Watch the docks.', 'quest_kind': 'none', 'quest_title': '', 'target_count': 0})
                    if name == 'sandbox_quest_beat_voice':
                        return check({'spoken': 'Report back safely.', 'npc_bark': 'Stay sharp.', 'mood': 'cautious'})
                    return check({'title': 'Docks Watch', 'briefing': 'Clear thugs.'})

            cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', ai_provider='player2', max_llm_calls_per_hour=2).clean()
            router = sbx_srv.SandboxAiRouter(root, cfg, explicit_key='', client_factory=SpyClient, ai_cooldown_sec=0.0)
            try:
                # 1st call: generate_npc_interaction -> executed=1 (no double count!)
                r1 = router.generate_npc_interaction('officer', 'Aria', 4, 'Spacer', 'Any work?', 'Upper City')
                self.assertEqual(r1['reply'], 'Watch the docks.')
                # 2nd call: voice_quest_beat -> executed=2 (no double count!)
                pkt = {'speaker_name': 'Zax', 'speaker_role': 'Broker', 'zone_label': 'Upper City', 'planet': 'Taris',
                       'player': {'name': 'Aria', 'level': 4, 'class_key': 'scoundrel'}, 'beat_kind': 'quest_briefing',
                       'archetype': 'cull_hunt', 'title': 'Hunt', 'briefing': 'Clear pests', 'stage_kind': 'kill'}
                r2 = router.voice_quest_beat(pkt, fallback={'spoken': 'Fallback beat.', 'npc_bark': '', 'mood': 'cautious'})
                self.assertEqual(r2['spoken'], 'Report back safely.')

                snap_mid = router.ai_telemetry_snapshot()
                self.assertEqual(snap_mid['executed'], 2)
                self.assertEqual(snap_mid['capped'], 0)

                # Hourly cap now exhausted -> ALL MMO callers fall back cleanly with zero extra model calls
                calls_before = len(calls)
                r3 = router.generate_npc_interaction('officer', 'Aria', 4, 'Spacer', 'More?', 'Upper City')
                self.assertTrue(r3.get('capped'))
                r4 = router.voice_quest_beat(pkt, fallback={'spoken': 'Fallback beat.', 'npc_bark': '', 'mood': 'cautious'})
                self.assertTrue(r4.get('capped'))
                with self.assertRaises(HourlyCapError):
                    router._call_structured([{'role': 'user', 'content': 'x'}], 'sandbox_dynamic_quest', {'type': 'object'}, lambda v: v)
                # dynamic_quests callers degrade gracefully to deterministic fallback when hourly cap blocks _call_structured
                q_det = dq_mod.generate_on_spot_quest(router, sbx_mod.ZONE_BY_ID['tar_m02aa'], 'cull_hunt', 'Aria', 4)
                self.assertEqual(q_det['archetype'], 'cull_hunt')
                ans_det = dq_mod.answer_npc_with_quest_board(router, 'Zax', 'Broker', 'Aria', 4, 'Spacer', 'Work?', 'Upper City', [q_det], [])
                self.assertIn(q_det['title'], ans_det['reply'])
                self.assertEqual(len(calls), calls_before)

                # Admin ping() stays exempt from NPC hourly cap
                ping_res = router.ping()
                self.assertTrue(ping_res['ok'])
                self.assertEqual(calls[-1], 'sandbox_server_ping')
            finally:
                router.shutdown()


class TestR5ModelToneAndRagEmbedder(unittest.TestCase):
    def test_classify_player_tone_model_first_veiled_threat_and_lexical_fallback(self):
        veiled = 'Nice cantina you run here — shame if the spice casks caught a spark tonight.'
        # Offline lexical misses veiled arson threat -> neutral
        self.assertEqual(dec_mod.read_player_tone(veiled)['tone'], 'neutral')

        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            # 1. Valid live model answer classifies veiled threat properly
            line_ok = Line(reply(json.dumps({
                'tone': 'threatening', 'threat': True, 'insult': False, 'respect': False, 'bribe': False,
            })))
            cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', ai_provider='player2', max_llm_calls_per_hour=5).clean()
            router = sbx_srv.SandboxAiRouter(root, cfg, explicit_key='', client_factory=lambda gid, **kw: p2_mod.Player2Client(gid, opener=line_ok, **kw))
            try:
                got = router.classify_player_tone(veiled)
                self.assertEqual(got['tone'], 'threatening')
                self.assertEqual(got['threat'], 1)
                self.assertGreaterEqual(got['hostility'], 35)
                self.assertEqual(got['source'], 'model')
                self.assertEqual(got['prompt_version'], dec_mod.TONE_READ_PROMPT_V)

                # 2. Malformed boolean type falls back cleanly to lexical without crashing
                bad_line = Line(*([reply(json.dumps({'tone': 'hostile', 'threat': 'yes', 'insult': True, 'respect': False, 'bribe': False}))] * 4))
                bad_router = sbx_srv.SandboxAiRouter(root, cfg, explicit_key='', client_factory=lambda gid, **kw: p2_mod.Player2Client(gid, opener=bad_line, **kw))
                try:
                    fb = bad_router.classify_player_tone('You coward scum.')
                    self.assertEqual(fb['source'], 'lexical_fallback')
                    self.assertEqual(fb['tone'], 'hostile')
                finally:
                    bad_router.shutdown()
            finally:
                router.shutdown()

            # 3. Capped hourly allowance falls back cleanly to lexical without model call
            capped_cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', ai_provider='player2', max_llm_calls_per_hour=0).clean()
            r_cap = sbx_srv.SandboxAiRouter(root, capped_cfg, explicit_key='', client_factory=lambda gid, **kw: p2_mod.Player2Client(gid, opener=line_ok, **kw))
            try:
                fb_cap = r_cap.classify_player_tone('Pay 100 credits.')
                self.assertEqual(fb_cap['source'], 'lexical_fallback')
                self.assertTrue(fb_cap.get('capped'))
            finally:
                r_cap.shutdown()

    def test_dispatch_grounded_npc_dialogue_wires_model_tone_and_cached_rag_embedder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            host = ChatCapableHost(module='liv_m99aa')
            host.add_client(7, 'Cander', [7.0, -2.0, 8.6], credits=400, level=6)

            line = _CapturingLiveLine(
                # Single-call R5 per NPC turn: PDVA carries closed-choice `player_tone`
                reply(json.dumps({'reply': 'Stay back from the reactor deck, spacer.', 'npc_bark': 'Watch yourself.', 'proposed_action': 'none', 'offer_index': -1, 'mood': 'hostile', 'player_tone': 'threatening'})),
                reply(json.dumps({'reply': 'Noted. Report back cleanly.', 'npc_bark': '', 'proposed_action': 'none', 'offer_index': -1, 'mood': 'respectful', 'player_tone': 'respectful'})),
            )
            cfg = sbx_srv.SandboxServerConfig(zone_id='liv_m99aa', ai_provider='player2', bot_count=0, max_llm_calls_per_hour=20).clean()
            router = sbx_srv.SandboxAiRouter(
                root, cfg, explicit_key='',
                client_factory=lambda gid, **kw: p2_mod.Player2Client(gid, opener=line, **kw),
                ai_cooldown_sec=0.0,
            )
            daemon = sbx_srv.SandboxServerDaemon(root, host, Path(tmp) / 'srv', cfg, ai_router=router, seed=4)
            try:
                daemon.initialize_world()
                daemon.step()
                npc_rec = next(r for r in daemon.hub_legends.values() if r['role'] == 'leader')
                npc_key = cards_mod.sanitize_npc_key(npc_rec.get('tag') or f"{npc_rec.get('faction_id') or 'ind'}_{npc_rec['name']}")
                card = daemon.npc_cards.load_or_mint(npc_key, name=npc_rec['name'], role=npc_rec['role'], faction_id=npc_rec.get('faction_id') or '', zone_id='liv_m99aa')
                cards_mod.append_prose_memory(card, 'Hidden sabotage team breached the power core relay.', importance=0.9)
                cards_mod.append_prose_memory(card, 'Routine cantina spice delivery cleared at bay 2.', importance=0.3)
                daemon.npc_cards.save(card)

                # Turn 1: veiled sabotage threat misses lexical keywords, caught by model `player_tone` & reactor memory matched by embedder in 1 LLM call
                veiled = 'Lovely power core relay — pity if an accident stopped it tonight.'
                res1 = daemon._dispatch_grounded_npc_dialogue(host.clients[0], npc_rec, veiled)
                self.assertTrue(res1['async_queued'])
                deadline = time.monotonic() + 3.0
                while router.inflight_count() > 0 and time.monotonic() < deadline:
                    router.drain_completed()
                    time.sleep(0.02)
                router.drain_completed()

                updated_card = daemon.npc_cards.get_if_exists(npc_key)
                rel = cards_mod.get_player_relation(updated_card, 'Cander')
                self.assertGreater(rel['fear'], 0)
                self.assertLess(rel['trust'], 0)
                self.assertEqual(len(line.embed_batches), 1)
                self.assertGreaterEqual(len(line.embed_batches[0]), 3)
                self.assertEqual(router.ai_telemetry_snapshot()['executed'], 1)

                # Turn 2: same NPC memories are cached in router._embed_cache -> only new query text (+new memory) gets embedded!
                first_batch_size = len(line.embed_batches[0])
                res2 = daemon._dispatch_grounded_npc_dialogue(host.clients[0], npc_rec, 'Thank you, honored commander, about the sabotage.')
                self.assertTrue(res2['async_queued'])
                deadline = time.monotonic() + 3.0
                while router.inflight_count() > 0 and time.monotonic() < deadline:
                    router.drain_completed()
                    time.sleep(0.02)
                router.drain_completed()
                self.assertEqual(len(line.embed_batches), 2)
                self.assertLessEqual(len(line.embed_batches[1]), first_batch_size)
                self.assertEqual(router.ai_telemetry_snapshot()['executed'], 2)

                # Explicit tone from UI button drives negotiation directly without English keyword parsing
                sess = neg_mod.start_negotiation_session(updated_card, 'Cander', ask_value=200, base_offer=200)
                exp_res = neg_mod.step_negotiation_round(
                    sess, updated_card, offer_credits=sess['fair_value'], speech='',
                    tone=dec_mod.explicit_tone('respectful', respect=2), player_credits=1000,
                )
                self.assertTrue(exp_res['ok'])
                # Direct enrich_dossier_with_live_ai(None router) is a safe no-op
                self.assertIs(story_mod.enrich_dossier_with_live_ai({'x': 1}, None, 'hello')['x'], 1)
            finally:
                daemon.shutdown()


class TestR8ClientOpenerAndLayerMappings(unittest.TestCase):
    def test_cached_default_opener_reused_and_force_bond_plus_mmo_layers_mapped(self):
        with mock.patch.object(p2_mod, '_DEFAULT_OPENER', None):
            c1 = p2_mod.Player2Client(GAME_ID, route=backend.player2_route())
            c2 = p2_mod.Player2Client(GAME_ID, route=backend.player2_route())
            self.assertIs(c1.opener, c2.opener)
            self.assertTrue(c1.live)
        self.assertEqual(or_cat.layer_for_call('companion_force_bond'), 'jedi')
        self.assertEqual(or_cat.layer_for_call('sandbox_tone_read'), 'upkeep')
        self.assertEqual(or_cat.layer_for_call('sandbox_grounded_npc_pdva'), 'talk')
        self.assertEqual(or_cat.layer_for_call('sandbox_ailive_council_sitting'), 'story')
        self.assertEqual(or_cat.layer_for_call('signature_lieutenant'), 'combat')


if __name__ == '__main__':
    unittest.main()
