"""The OpenRouter gate (backend.py): the companion's calls can go to OpenRouter with the player's own key instead of
the Player2 app, the way the owner's AiLive mod routes them (aic_uix.lua BACKENDS / ActiveBackend / sendNow, and its
tools/backendgate_test.py). Pinned here: Player2 stays the default and its calls are unchanged; an OpenRouter call
is the same OpenAI-shaped request with the key as a bearer and the player's model or none; JSON mode refused and
provider faults are retried a bounded number of times; anything else is reported; the key is never shown."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_any_model import GOOD, Line as _Line, reply  # noqa: E402
from test_character_sheet import GAME_ID  # noqa: E402

from kotor_player2 import backend, settings as mod  # noqa: E402
from kotor_player2.budget import joules_balance  # noqa: E402
from kotor_player2.player2 import EMBED_DIMS, EMBED_MODEL, Player2Client, Player2Error, UPSTREAM_TRIES  # noqa: E402
from kotor_player2.settings_page import page  # noqa: E402

KEY = 'sk-or-v1-0123456789abcdef'
CLEAN = {k: '' for k in ('KOTOR_PLAYER2_BACKEND', 'OPENROUTER_API_KEY', 'KOTOR_OPENROUTER_MODEL')}


def http(code, body=''):
    import io
    return HTTPError('https://openrouter.ai', code, 'error', {}, io.BytesIO(body.encode()))


class Line(_Line):
    """The same stand-in, also for a GET (no body)."""
    def open(self, request, timeout):
        if request.data is None:
            request.data = b'null'
        return super().open(request, timeout)


def via_openrouter(*answers, model=''):
    line = Line(*answers)
    client = Player2Client(GAME_ID, opener=line, route=backend.openrouter_route(KEY, model))
    return client, line


def read(client):
    return client.read_line('Dessa', 'What did we do on Tatooine?', places=['Tatooine'])


class PlayerTwoStaysTheDefault(unittest.TestCase):
    def test_a_call_to_player2_is_as_it_was(self):
        line = Line(reply(GOOD))
        read(Player2Client(GAME_ID, opener=line))
        sent = line.sent[0]
        self.assertTrue(sent['url'].startswith('http://127.0.0.1:') and sent['url'].endswith('/v1/chat/completions'))
        self.assertEqual(sent['headers']['player2-game-key'], GAME_ID)
        self.assertIn('player2-resource', sent['headers'])
        self.assertNotIn('authorization', sent['headers'])
        self.assertNotIn('model', sent['payload'])                  # the player chooses the model in the app

    def test_with_no_file_it_is_player2(self):
        self.assertNotIn('backend', mod.DEFAULTS)                   # the Options page's five rows are unchanged
        with tempfile.TemporaryDirectory() as root, mock.patch.object(os, 'environ', {**os.environ, **CLEAN}):
            self.assertEqual(backend.provider(root), 'player2')
            self.assertEqual(backend.active(root).provider, 'player2')


class AnOpenRouterCall(unittest.TestCase):
    def test_the_same_openai_shaped_request_with_the_key_as_a_bearer(self):
        client, line = via_openrouter(reply(GOOD, model='openai/gpt-oss-120b'))
        self.assertEqual(read(client)['places'], ['Tatooine'])
        sent = line.sent[0]
        self.assertEqual(sent['url'], 'https://openrouter.ai/api/v1/chat/completions')
        self.assertEqual(sent['headers']['authorization'], 'Bearer ' + KEY)
        self.assertEqual(sent['headers']['content-type'], 'application/json')
        self.assertNotIn('player2-game-key', sent['headers'])       # this game's Player2 ID does not go to OpenRouter
        self.assertNotIn('player2-resource', sent['headers'])
        for field in ('messages', 'max_tokens', 'response_format', 'temperature'):
            self.assertIn(field, sent['payload'])
        self.assertEqual(client.last_model, 'openai/gpt-oss-120b')  # which model answered is kept, as with Player2

    def test_the_players_model_goes_in_and_no_model_means_their_account_default(self):
        client, line = via_openrouter(reply(GOOD), model='anthropic/claude-haiku-4.5')
        read(client)
        self.assertEqual(line.sent[0]['payload']['model'], 'anthropic/claude-haiku-4.5')
        client, line = via_openrouter(reply(GOOD))
        read(client)
        self.assertNotIn('model', line.sent[0]['payload'])

    def test_json_mode_refused_is_asked_again_without_it_and_only_once(self):
        client, line = via_openrouter(http(400, '{"error":{"message":"response_format is not supported"}}'), reply(GOOD))
        read(client)
        self.assertIn('response_format', line.sent[0]['payload'])
        self.assertNotIn('response_format', line.sent[1]['payload'])
        self.assertEqual(len(line.sent), 2)

    def test_a_provider_fault_is_tried_again_a_bounded_number_of_times(self):
        client, line = via_openrouter(http(502, 'bad gateway'), reply(GOOD))
        read(client)
        self.assertEqual(len(line.sent), 2)
        client, line = via_openrouter(*[http(503, 'no provider')] * (UPSTREAM_TRIES + 3))
        with self.assertRaises(Player2Error) as raised:
            read(client)
        self.assertLessEqual(len(line.sent), UPSTREAM_TRIES + 1)
        self.assertFalse(raised.exception.answered)                  # nothing answered: the call is given back

    def test_an_error_in_a_200_answer_is_a_provider_fault(self):
        client, line = via_openrouter(dict(error=dict(code=502, message='Upstream error from the model provider')), reply(GOOD))
        self.assertEqual(read(client)['places'], ['Tatooine'])
        self.assertEqual(len(line.sent), 2)

    def test_a_refused_key_is_reported_in_plain_words_and_not_retried(self):
        client, line = via_openrouter(http(401, '{"error":{"message":"No auth credentials found"}}'))
        with self.assertRaises(Player2Error) as raised:
            read(client)
        self.assertIn('OpenRouter HTTP 401. OpenRouter refused the key.', str(raised.exception))
        self.assertEqual(len(line.sent), 1)
        self.assertFalse(raised.exception.answered)
        client, _ = via_openrouter(http(402, 'credits'))
        with self.assertRaisesRegex(Player2Error, 'OpenRouter reports insufficient credits'):
            read(client)

    def test_no_key_says_where_to_put_one_and_calls_nothing(self):
        line = Line()
        client = Player2Client(GAME_ID, opener=line, route=backend.openrouter_route(''))
        with self.assertRaises(Player2Error) as raised:
            read(client)
        self.assertIn('local/player2/openrouter.json', str(raised.exception))
        self.assertFalse(raised.exception.answered)
        self.assertEqual(line.sent, [])
        with self.assertRaises(Player2Error):
            client.health()
        with self.assertRaises(Player2Error):
            client.embed(['a'])

    def test_the_key_is_never_shown(self):
        route = backend.openrouter_route(KEY, 'x/y')
        self.assertNotIn(KEY, repr(route))
        echoes = (lambda: http(401, 'bad key ' + KEY), lambda: http(500, 'echo ' + KEY), lambda: http(418, KEY),
                  lambda: dict(error=dict(message='echo ' + KEY)), lambda: OSError('down'))
        for failure in echoes:
            client, _ = via_openrouter(*[failure() for _ in range(UPSTREAM_TRIES + 3)])   # a fresh body every try
            with self.assertRaises(Player2Error) as raised:
                read(client)
            self.assertNotIn(KEY, str(raised.exception) + repr(raised.exception))
        self.assertEqual(route.scrub('x ' + KEY), 'x [key]')

    def test_memory_by_meaning_uses_the_same_openai_model_through_openrouter(self):
        vectors = [[0.1] * EMBED_DIMS, [0.2] * EMBED_DIMS]
        client, line = via_openrouter(dict(data=[dict(index=1, embedding=vectors[1]), dict(index=0, embedding=vectors[0])]))
        self.assertEqual(client.embed(['one', 'two']), vectors)
        sent = line.sent[0]
        self.assertEqual(sent['url'], 'https://openrouter.ai/api/v1/embeddings')
        self.assertEqual(sent['payload']['model'], 'openai/' + EMBED_MODEL)
        self.assertEqual(sent['payload']['dimensions'], EMBED_DIMS)

    def test_the_health_ping_checks_the_key_instead_of_counting_player2_play_time(self):
        client, line = via_openrouter(dict(data=dict(label='sk-or-v1-...', usage=0)), model='openai/gpt-oss-120b')
        said = client.health()
        self.assertTrue(said.startswith('OpenRouter reachable, key accepted'))
        self.assertIn('openai/gpt-oss-120b', said)
        self.assertEqual(line.sent[0]['url'], 'https://openrouter.ai/api/v1/key')


class WhereTheChoiceComesFrom(unittest.TestCase):
    def test_the_players_file_chooses_and_supplies(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(os, 'environ', {**os.environ, **CLEAN}):
            path = Path(root) / backend.OPENROUTER_FILE
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(dict(use=True)), encoding='utf-8')
            self.assertEqual((backend.active(root).provider, backend.active(root).has_key), ('openrouter', False))
            path.write_text(json.dumps(dict(use=True, key=KEY, model='openai/gpt-oss-120b')), encoding='utf-8')
            route = backend.active(root)
            self.assertEqual((route.provider, route.has_key, route.model), ('openrouter', True, 'openai/gpt-oss-120b'))
            path.write_text(json.dumps(dict(use=False, key=KEY)), encoding='utf-8')
            self.assertEqual(backend.active(root).provider, 'player2')     # a key kept but not in use

    def test_the_environment_overrides_for_the_test_tools(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(os, 'environ', dict(os.environ,
                KOTOR_PLAYER2_BACKEND='openrouter', OPENROUTER_API_KEY=KEY, KOTOR_OPENROUTER_MODEL='z-ai/glm-4.6')):
            route = backend.active(root)
            self.assertEqual((route.provider, route.has_key, route.model), ('openrouter', True, 'z-ai/glm-4.6'))

    def test_what_is_not_a_key_or_a_model_name_is_left_out(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(os, 'environ', {**os.environ, **CLEAN}):
            (Path(root) / backend.OPENROUTER_FILE).parent.mkdir(parents=True)
            (Path(root) / backend.OPENROUTER_FILE).write_text(json.dumps(dict(key='sk-or\r\nX-Evil: 1', model='a b; c')))
            self.assertEqual(backend.openrouter_choice(root), ('', ''))

    def test_a_player2_floor_does_not_stop_openrouter_calls(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(os, 'environ', {**os.environ, **CLEAN}):
            (Path(root) / backend.OPENROUTER_FILE).parent.mkdir(parents=True)
            (Path(root) / backend.OPENROUTER_FILE).write_text(json.dumps(dict(use=True, key=KEY)))
            self.assertIsNone(joules_balance(root))

    def test_the_options_page_says_whether_the_key_is_set(self):
        self.assertIn('No key is set yet', page(mod.DEFAULTS, service='openrouter')['text'])
        self.assertIn('Your key is set.', page(mod.DEFAULTS, service='openrouter', has_key=True)['text'])
        self.assertEqual(len(page(mod.DEFAULTS, service='openrouter')['rows']), 5)
        self.assertNotIn('OpenRouter', page(mod.DEFAULTS)['text'])


if __name__ == '__main__':
    unittest.main()
