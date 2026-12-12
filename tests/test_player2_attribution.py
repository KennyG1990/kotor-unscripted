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


def test_balance_check_uses_registration(tmp_path, monkeypatch):
    import urllib.request
    from kotor_player2 import budget
    monkeypatch.setenv('KOTOR_PLAYER2_BACKEND', 'player2')
    opener = Mock()
    opener.open.return_value = io.BytesIO(b'{"joules": 500}')
    monkeypatch.setattr(urllib.request, 'build_opener', lambda *args: opener)
    assert budget.joules_balance(tmp_path) is None
    opener.open.assert_not_called()
    registration(tmp_path)
    assert budget.joules_balance(tmp_path) == 500
    assert key(opener.open.call_args.args[0]) == GAME


def test_solo_chat_is_explicit_and_budgeted(tmp_path, monkeypatch):
    from kotor_player2 import budget, player2, sandbox
    bot = dict(name='Ari', class_key='soldier', bio='A local guide.')
    args = bot, sandbox.ZONE_BY_ID['danm13'], 'Tess'
    fallback = sandbox.fallback_bot_chat(*args)
    model = Mock()
    model._structured.return_value = 'Welcome to the enclave.'
    factory = Mock(return_value=model)
    limit = Mock()
    limit.guard.return_value = model
    monkeypatch.setattr(player2, 'Player2Client', factory)
    monkeypatch.setattr(budget, 'day_budget', lambda root: limit)
    monkeypatch.setenv('KOTOR_PLAYER2_BACKEND', 'player2')
    assert sandbox.on_demand_bot_reply(tmp_path, *args, requested=True) == fallback
    registration(tmp_path)
    assert sandbox.on_demand_bot_reply(tmp_path, *args) == fallback
    factory.assert_not_called()
    assert sandbox.on_demand_bot_reply(tmp_path, *args, requested=True) == 'Welcome to the enclave.'
    assert factory.call_args.args == (GAME,)
    limit.guard.assert_called_once()
    assert model._structured.call_args.kwargs['resource'] == 'sandbox'
    check = model._structured.call_args.kwargs['check']
    with pytest.raises(ValueError):
        check({'reply': ' '})
    model._structured.side_effect = budget.OverBudget('limit')
    assert sandbox.on_demand_bot_reply(tmp_path, *args, requested=True) == fallback
    monkeypatch.setenv('KOTOR_PLAYER2_BACKEND', 'openrouter')
    assert sandbox.on_demand_bot_reply(tmp_path, *args, requested=True) == fallback
    assert factory.call_count == 2


@pytest.mark.parametrize('payload', [{'error': {'message': 'unavailable'}},
                                     {'choices': [{'message': {'content': '{"reply":"<<<<<<<<"}'}}]}])
def test_one_paid_choice_never_retries_invalid_answers(tmp_path, payload):
    from kotor_player2 import sandbox
    registration(tmp_path)
    wire = Mock()
    wire.open.side_effect = lambda *a, **kw: io.BytesIO(json.dumps(payload).encode())
    client = Player2Client(GAME, root=tmp_path, opener=wire)
    from kotor_player2.player2 import Player2Error
    with pytest.raises(Player2Error):
        client._structured([dict(role='user', content='test')], 'sandbox_bot_reply', {'type': 'object'},
                           'sandbox', sandbox._sandbox_reply, temperature=.6, max_tokens=100, failed='No reply')
    assert wire.open.call_count == 1
    assert json.loads(wire.open.call_args.args[0].data)['max_tokens'] == 100


def test_pending_player2_turn_does_not_block_requeue_or_reopen_closed_talk(tmp_path, monkeypatch):
    from kotor_player2 import sandbox
    from threading import Event
    registration(tmp_path)
    monkeypatch.setenv('KOTOR_PLAYER2_BACKEND', 'player2')
    started, release = Event(), Event()
    calls = []

    def stall(*args, **kwargs):
        calls.append(1)
        started.set()
        assert release.wait(2)
        return 'Hello there.'

    monkeypatch.setattr(sandbox, 'on_demand_bot_reply', stall)
    host = Mock()
    director = sandbox.SandboxDirector(tmp_path, host, 'Tess', 'guardian', 'danm13')
    director.local_bots = {'ari': dict(id=7, state='talking', entry=dict(name='Ari', class_key='soldier'))}
    turn = dict(bot_tag='ari', bot_id=7, opened=9, mode='root', rows=[dict(kind='player2_chat')])
    director.active_talk = turn.copy()
    state = dict(opened=9, node='waiting', option=0, running=False)
    host.state.return_value = state
    director._poll_talk({})
    assert not calls
    assert director.local_bots['ari']['state'] == 'roaming'
    director.local_bots['ari']['state'] = 'talking'
    state['running'] = True
    director.active_talk = turn.copy()
    try:
        director._poll_talk({})
        assert started.wait(1)
        director._poll_talk({})
        assert calls == [1]
        state['running'] = False
        director._poll_talk({})
    finally:
        release.set()
    director._reply_pending.result(timeout=2)
    director._poll_talk({})
    host.cmd.assert_not_called()


def test_selected_solo_reply_reaches_open_dialog_once(tmp_path, monkeypatch):
    from test_sandbox import FakeHostChannel
    from kotor_player2 import sandbox
    registration(tmp_path)
    monkeypatch.setenv('KOTOR_PLAYER2_BACKEND', 'player2')
    answer = Mock(return_value='Visit the enclave.')
    monkeypatch.setattr(sandbox, 'on_demand_bot_reply', answer)
    host = FakeHostChannel()
    director = sandbox.SandboxDirector(tmp_path, host, 'Tess', 'guardian', 'danm13')
    director.local_bots = {'ari': dict(id=7, name='Ari', state='talking', following=False,
                                       entry=dict(name='Ari', class_key='soldier'))}
    director._open_root_talk('ari')
    answer.assert_not_called()
    labels = [row['label'] for row in host.open_talks[-1]['options']]
    index = next(i for i, label in enumerate(labels) if 'Player2' in label and 'credits' in label)
    host.talk_state.update(node='said', option=index)
    director._poll_talk({})
    director._reply_pending.result(timeout=2)
    director._poll_talk({})
    assert host.open_talks[-1]['line'] == 'Visit the enclave.'
    assert answer.call_count == 1 and answer.call_args.kwargs == {'requested': True}


@pytest.mark.parametrize('failed', [False, True])
def test_play_preflight_is_first_heartbeat_and_recovers_at_sixty(tmp_path, monkeypatch, capsys, failed):
    import sys
    from kotor_player2.player2 import Player2Error

    registration(tmp_path)
    monkeypatch.setenv('KOTOR_PLAYER2_BACKEND', 'player2')
    monkeypatch.setattr(companion, 'ROOT', tmp_path)
    monkeypatch.setattr(companion, 'make_server', lambda *a: Mock(server_port=1234))
    monkeypatch.setattr(sys, 'argv', ['companion', '--play'])
    now = [100.]
    monkeypatch.setattr(companion, 'time', Mock(monotonic=lambda: now[0]))
    calls = []

    def ping(client):
        calls.append(client.game_client_id)
        if failed and len(calls) == 1:
            err = Player2Error('Not running')
            err.service, err.status = 'Player2', 'unreachable'
            raise err
        return 'fixture'

    monkeypatch.setattr(Player2Client, 'health', ping)
    seen = []

    def controller(root, profile):
        bridge = Mock(host=None, guest=None, host_proc=None)
        ctrl = Controller(root, profile, bridge=bridge,
                          client_factory=lambda gid: Player2Client(gid, opener=Capture()))
        seen.append(ctrl)
        ctrl._handle = lambda verb, value: ctrl._set(mode=value) if verb == 'mode' else None

        def start():
            ctrl._heartbeat(101)
            if ctrl.health_pending and not failed:
                ctrl.health_pending.result(timeout=2)
            ctrl._heartbeat(159)

        ctrl.start = start
        ctrl.stop = Mock()
        return ctrl

    monkeypatch.setattr(companion, 'Controller', controller)
    try:
        companion.main()
        ctrl = seen[0]
        assert calls == [GAME]
        assert ('Set up OpenRouter' in capsys.readouterr().out) == failed
        assert ('Not running' in ctrl.snapshot()['player2']) == failed
        assert bool(ctrl.outage.trouble) == failed
        ctrl._heartbeat(160)
        ctrl.health_pending.result(timeout=2)
        ctrl._heartbeat(161)
        assert calls == [GAME, GAME] and 'fixture' in ctrl.snapshot()['player2']
        assert not ctrl.outage.trouble
    finally:
        for ctrl in seen:
            ctrl.health_executor.shutdown(wait=True)
            ctrl.executor.shutdown(wait=True)


@pytest.fixture
def companions(tmp_path, monkeypatch):
    from kotor_player2.company import Company
    monkeypatch.setenv('KOTOR_PLAYER2_BACKEND', 'player2')
    registration(tmp_path)
    company = Company()
    members = []
    for i in range(2):
        ctrl = Controller(tmp_path, ProfileStore(tmp_path / f'guest{i}.json'), company=company,
                          client_factory=lambda gid: Player2Client(gid, opener=Capture()))
        ctrl._set(mode='player2')
        members.append(ctrl)
    try:
        yield members
    finally:
        for c in members:
            c.health_executor.shutdown(wait=True, cancel_futures=True)
            c.executor.shutdown(wait=True)


def test_simultaneous_companions_share_one_attempt_and_one_rate_limit(companions):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from kotor_player2.player2 import Player2Error

    gate = Barrier(2)
    calls = []

    def health():
        calls.append(1)
        err = Player2Error('Too busy')
        err.service, err.status = 'Player2', 429
        raise err

    def tick(c):
        c.client_factory = lambda gid: Mock(health=health)
        gate.wait(timeout=4)
        c._heartbeat(0)
        with pytest.raises(Player2Error):
            c.health_pending.result(timeout=2)
        c._heartbeat(1)

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(tick, companions))
    assert calls == [1]
    assert all('Too busy' in c.snapshot()['player2'] for c in companions)
    assert companions[0].outage.streak == 1
    assert not companions[0].outage.line()


def test_companion_with_cancelled_owner_can_retry_immediately(companions):
    first, second = companions
    pending = Future()
    first.health_executor.submit = Mock(return_value=pending)
    first._heartbeat(0)
    second._heartbeat(1)
    assert first.health_pending is second.health_pending
    assert pending.cancel()
    second._heartbeat(2)
    second.health_pending.result(timeout=2)
    second._heartbeat(3)
    assert 'test' in second.snapshot()['player2']


@pytest.mark.parametrize('change', ['provider', 'game', 'off'])
def test_late_health_is_discarded_when_context_changes(companions, monkeypatch, change):
    c, _ = companions
    late, replacement = Future(), Future()
    c.health_executor.submit = Mock(side_effect=[late, replacement])
    c._heartbeat(0)
    if change == 'provider':
        monkeypatch.setenv('KOTOR_PLAYER2_BACKEND', 'openrouter')
    elif change == 'game':
        monkeypatch.setattr(c.profile, 'snapshot', lambda: dict(game_client_id=OLD))
    else:
        c._set(mode='off')
    late.set_result('stale')
    c._heartbeat(1)
    assert 'stale' not in c.snapshot()['player2']
    assert c.health_pending is (None if change == 'off' else replacement)


@pytest.mark.parametrize('drift', ['provider', 'game'])
def test_waiting_probe_cannot_send_as_another_registration_or_service(companions, monkeypatch, drift):
    first, second = companions
    wire = Capture()
    queued = Future()
    first.health_executor.submit = Mock(return_value=queued)
    if drift == 'provider':
        monkeypatch.setenv('KOTOR_PLAYER2_BACKEND', 'openrouter')
    first._heartbeat(0)
    monkeypatch.setenv('KOTOR_PLAYER2_BACKEND', 'player2')
    first.client_factory = lambda gid: Player2Client(OLD if drift == 'game' else gid, opener=wire)
    second.client_factory = lambda gid: Player2Client(gid, opener=wire)
    if drift == 'provider':
        second._heartbeat(1)
        second.health_pending.result(timeout=2)
    queued.set_result(first.health_executor.submit.call_args.args[0]())
    if drift == 'game':
        second._heartbeat(1)
        second.health_pending.result(timeout=2)
    first._heartbeat(2)
    assert [key(req) for req in wire.requests] == [GAME]
    assert first.health_pending is second.health_pending


def test_switch_after_completed_ping_uses_new_clock_without_clearing_app_outage(companions, monkeypatch):
    from kotor_player2.player2 import Player2Error

    first, _ = companions
    first._heartbeat(0)
    first.health_pending.result(timeout=2)
    first._heartbeat(1)
    failure = Player2Error('No app')
    failure.service, failure.status = 'Player2', 'unreachable'
    first.outage.failed(failure)
    assert first.outage.trouble
    monkeypatch.setenv('KOTOR_PLAYER2_BACKEND', 'openrouter')
    other = Mock()
    other.route.provider = 'openrouter'
    other.health.return_value = 'OpenRouter ok'
    first.client_factory = lambda gid: other
    first._heartbeat(5)
    assert first.health_pending is not None
    first.health_pending.result(timeout=2)
    first._heartbeat(6)
    assert first.snapshot()['player2'] == 'OpenRouter ok'
    assert first.outage.trouble


def test_resuming_companion_skips_superseded_health_error(companions):
    first, second = companions
    failed, recovered = Future(), Future()
    first.health_executor.submit = Mock(side_effect=[failed, recovered])
    first._heartbeat(0)
    second._heartbeat(0)
    failed.set_exception(RuntimeError('superseded'))
    first._heartbeat(1)
    first._heartbeat(60)
    recovered.set_result('v2')
    first._heartbeat(61)
    second._heartbeat(62)
    assert 'superseded' not in second.snapshot()['player2']
    assert second.health_pending is recovered
    second._heartbeat(63)
    assert 'v2' in second.snapshot()['player2']
