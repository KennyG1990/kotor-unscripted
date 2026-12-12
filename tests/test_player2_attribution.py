"""Verify the requests leaving the game, without talking to a model."""
import io
import json
from concurrent.futures import Future
from unittest.mock import Mock

import pytest

from kotor_player2 import backend, preflight
from kotor_player2.controller import Controller
from kotor_player2.mmo_server.ai_router import SandboxAiRouter
from kotor_player2.mmo_server.config import SandboxServerConfig
from kotor_player2.player2 import EMBED_DIMS, Player2Client
from kotor_player2.profile import ProfileStore
from kotor_player2.voice import VoiceClient
from tools import companion, package

GAME = '12345678-1234-4234-abcd-123456789abc'
OLD = '12345678-1234-4234-abcd-123456789aaa'
ACTIVE = [dict(welcomed=True, guest=dict(id=123, name='Visitor'))]


class Capture:
    def __init__(self):
        self.requests = []

    def open(self, req, timeout):
        self.requests.append(req)
        payload = {
            'health': dict(client_version='test'),
            'completions': dict(choices=[dict(message=dict(content='{"ok":true}'))]),
            'embeddings': dict(data=[dict(index=0, embedding=[0.0] * EMBED_DIMS)]),
            'voices': [],
        }[req.full_url.rsplit('/', 1)[1]]
        return io.BytesIO(json.dumps(payload).encode())


def registration(root, key=GAME):
    (root / 'player2-game.json').write_text(json.dumps(dict(game_client_id=key)), encoding='utf-8')


def key(req):
    return dict((k.lower(), v) for k, v in req.header_items()).get('player2-game-key')


def test_wire_headers_for_health_and_prompts(tmp_path, monkeypatch):
    monkeypatch.delenv('KOTOR_PLAYER2_AI_PROFILE', raising=False)
    monkeypatch.setenv('APPDATA', str(tmp_path))
    registration(tmp_path)
    wire = Capture()
    client = Player2Client(OLD, opener=wire, root=tmp_path)
    assert client.health() == 'test'
    assert client._structured_call([dict(role='user', content='test')], 'test', {'type': 'object'},
                                   'sandbox', lambda data: data, temperature=0, max_tokens=20,
                                   failed='No answer') == {'ok': True}
    client.embed(['test'])
    VoiceClient(opener=wire).list_voices(client.game_client_id)
    assert [r.full_url.split('/v1/')[-1] for r in wire.requests] == [
        'health', 'chat/completions', 'embeddings', 'tts/voices']
    assert all(key(req) == GAME for req in wire.requests)
    assert GAME.encode() not in wire.requests[1].data
    assert wire.requests[1].get_header('Player2-resource') == 'sandbox'
    assert 'player2-game-key' not in backend.openrouter_route('dummy').headers(GAME)


def test_existing_profile_uses_registration_without_rewriting_it(tmp_path, monkeypatch):
    registration(tmp_path)
    profile = ProfileStore(tmp_path / 'local/player2/profile.json')
    profile.configure({'game_client_id': OLD})
    before = profile.path.read_bytes()
    monkeypatch.setattr(package, 'ROOT', tmp_path)
    assert package.game_client_id() == GAME
    assert preflight.resolve_game_client_id(tmp_path) == GAME
    assert preflight.ensure_shipped_id_saved(tmp_path) == GAME
    assert companion.take_shipped_id(profile, tmp_path) == GAME
    assert profile.snapshot()['game_client_id'] == GAME
    assert before == profile.path.read_bytes()
    profile.configure({'name': 'Test', 'game_client_id': profile.snapshot()['game_client_id']})
    assert json.loads(profile.path.read_bytes())['game_client_id'] == OLD


def test_source_lab_resolves_existing_registration_for_the_server(tmp_path):
    profile = ProfileStore(tmp_path / 'local/player2/profile.json')
    profile.configure({'game_client_id': GAME})
    server = SandboxAiRouter(tmp_path, SandboxServerConfig(ai_provider='player2'))
    try:
        assert server.game_client_id == GAME
    finally:
        server.shutdown()


def test_companion_only_pings_once_per_active_minute(tmp_path):
    registration(tmp_path)
    store = ProfileStore(tmp_path / 'local/player2/profile.json')
    wire = Capture()
    ctrl = Controller(tmp_path, store, client_factory=lambda gid: Player2Client(gid, opener=wire))
    try:
        assert ctrl.snapshot()['profile']['registration_bound']
        ctrl.state['mode'] = 'off'
        ctrl._heartbeat(0)
        assert not wire.requests
        ctrl.state['mode'] = 'player2'
        ctrl._heartbeat(0)
        ctrl.health_pending.result(timeout=2)
        ctrl._heartbeat(59)
        assert len(wire.requests) == 1
        ctrl._heartbeat(60)
        ctrl.health_pending.result(timeout=2)
        assert [key(r) for r in wire.requests] == [GAME, GAME]
    finally:
        ctrl.health_executor.shutdown(wait=True)
        ctrl.executor.shutdown(wait=True)


def test_server_uses_one_active_clock_across_shards(tmp_path):
    registration(tmp_path)
    wire = Capture()
    server = SandboxAiRouter(tmp_path, SandboxServerConfig(ai_provider='player2'),
                             client_factory=lambda gid, **kw: Player2Client(gid, opener=wire, **kw))
    try:
        assert not server.heartbeat([], now=0)
        assert not server.heartbeat([dict(welcomed=True, guest=dict(id=0))], now=0)
        assert not server.heartbeat([dict(welcomed=False, guest=dict(id=2))], now=0)
        assert server.heartbeat(ACTIVE, now=0)
        server._health_pending.result(timeout=2)
        assert not server.heartbeat(ACTIVE, now=0)
        assert not server.heartbeat(ACTIVE, now=59)
        assert server.heartbeat(ACTIVE, now=60)
        server._health_pending.result(timeout=2)
        assert [key(r) for r in wire.requests] == [GAME, GAME]
        assert all(r.full_url.endswith('/v1/health') for r in wire.requests)
        response, _, _ = server._call_structured([dict(role='user', content='test')], 'test',
                                                 {'type': 'object'}, lambda data: data)
        assert response == {'ok': True}
        assert key(wire.requests[-1]) == GAME
        assert wire.requests[-1].get_header('Player2-resource') == 'sandbox'
        server.config.ai_provider = 'openrouter'
        assert not server.heartbeat(ACTIVE, now=120)
        server.config.ai_provider = 'player2'
        server._health_pending = Future()
        assert not server.heartbeat(ACTIVE, now=180)
    finally:
        server.shutdown()
    assert not server.heartbeat(ACTIVE, now=240)


@pytest.mark.parametrize('gid', ['', 'bad-id', '00000000-0000-4000-8000-000000000001', '0' * 32])
def test_unregistered_server_never_counts_playtime(tmp_path, gid):
    registration(tmp_path, gid)
    client = Mock()
    server = SandboxAiRouter(tmp_path, SandboxServerConfig(ai_provider='player2'), client_factory=client)
    try:
        assert not server.heartbeat(ACTIVE, now=0)
        client.assert_not_called()
    finally:
        server.shutdown()
