"""Exercise launcher consent with simulated services and temporary installations."""
import json
import threading
import time
from unittest.mock import Mock
from urllib.request import Request, urlopen

import pytest

from kotor_player2 import launcher_app
from test_launcher_server import _make_fake_kotor, _make_fake_mod_root


@pytest.fixture
def launcher(tmp_path, monkeypatch):
    monkeypatch.setenv('KOTOR_PLAYER2_BACKEND', 'player2')
    root = _make_fake_mod_root(tmp_path / 'mod')
    ai = Mock(last_model='test')
    ai.health.return_value = 'test'
    ai._structured_call.return_value = dict(ready=True, line='Test reply.')
    state = launcher_app.LauncherState(
        root, client_factory=lambda gid, root: ai, balance_fn=lambda: 500,
        voice_client_factory=lambda: Mock(list_voices=lambda gid: []))
    return state, ai


def test_install_and_repair_only_check_connection(launcher, tmp_path):
    state, ai = launcher
    source = _make_fake_kotor(tmp_path / 'retail')
    for repair in (False, True):
        assert state.start_copy(str(source), repair=repair)['started']
        until = time.monotonic() + 10
        while state.copy_job['state'] == 'running' and time.monotonic() < until:
            time.sleep(.02)
        assert state.copy_job['state'] == 'done'
        ai.health.assert_called_once()
        ai._structured_call.assert_not_called()
        assert not state.last_preflight['deep_ai']
        ai.reset_mock()


@pytest.mark.parametrize('provider', ['openrouter', 'player2'])
def test_provider_selection_keeps_connection_check_only(launcher, provider, monkeypatch):
    state, ai = launcher
    key_check = Mock()
    monkeypatch.setenv('KOTOR_PLAYER2_BACKEND', provider)
    monkeypatch.setattr(launcher_app, 'Locker', lambda root: Mock(has=lambda service: True))
    monkeypatch.setattr(launcher_app.openrouter_setup, 'check_key', key_check)
    monkeypatch.setattr(launcher_app.openrouter_setup, 'write_choice', Mock())
    assert state.configure_ai(dict(provider=provider))['ok']
    assert key_check.call_count == int(provider == 'openrouter')
    ai.health.assert_called_once()
    ai._structured_call.assert_not_called()


def test_live_verification_requires_json_true(launcher):
    state, ai = launcher
    server = launcher_app.make_launcher_server(state, port=0)
    thread = threading.Thread(target=server.serve_forever, kwargs=dict(poll_interval=.05), daemon=True)
    thread.start()
    try:
        url = f'http://127.0.0.1:{server.server_port}'
        with urlopen(url + '/', timeout=5) as response:
            html = response.read().decode('utf-8')
        for body in [{}, {'deep': False}, {'deep': 'false'}, {'deep': 'true'}, {'deep': 1},
                     {'deep': None}, {'deep': True}]:
            request = Request(url + '/api/verify', data=json.dumps(body).encode(),
                              headers={'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token})
            with urlopen(request, timeout=5) as response:
                result = json.load(response)['preflight']
            requested = body.get('deep') is True
            assert result['deep_ai'] is requested
            assert bool(result['checks'][-1]['sample_line']) is requested
            assert ai._structured_call.call_count == int(requested)
        assert 'onclick="runVerify(false)">Re-Verify' in html
        assert 'autodeep' not in html
        assert 'may use credits' in html.lower()
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


@pytest.mark.parametrize('fail', [False, True])
def test_late_prompt_cannot_replace_new_provider_or_game(launcher, monkeypatch, fail):
    from concurrent.futures import ThreadPoolExecutor
    from kotor_player2.player2 import Player2Error

    state, ai = launcher
    state.refresh_preflight()
    started, release = threading.Event(), threading.Event()

    def delayed(*args, **kwargs):
        started.set()
        assert release.wait(10)
        if fail:
            raise Player2Error('stale error')
        return dict(ready=True, line='stale reply')

    ai._structured_call.side_effect = delayed
    monkeypatch.setattr(launcher_app, 'Locker', lambda root: Mock(has=lambda service: True))
    monkeypatch.setattr(launcher_app.openrouter_setup, 'check_key', Mock())
    monkeypatch.setattr(launcher_app.openrouter_setup, 'write_choice', Mock())
    server = launcher_app.make_launcher_server(state, port=0)
    thread = threading.Thread(target=server.serve_forever, kwargs=dict(poll_interval=.05), daemon=True)
    thread.start()

    def post(route, **body):
        request = Request(f'http://127.0.0.1:{server.server_port}/api/{route}',
                          data=json.dumps(body).encode(),
                          headers={'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token})
        with urlopen(request, timeout=15) as response:
            return json.load(response)

    try:
        with ThreadPoolExecutor(1) as pool:
            old = pool.submit(post, 'verify', deep=True, game_id='k2')
            try:
                assert started.wait(5)
                monkeypatch.setenv('KOTOR_PLAYER2_BACKEND', 'openrouter')
                latest = post('configure-ai', provider='openrouter')['preflight']
                assert latest['game_id'] == 'k1'
                assert latest['checks'][-1]['provider'] == 'openrouter'
                assert not latest['deep_ai']
            finally:
                release.set()
            assert old.result() == dict(ok=False, superseded=True)
            assert state.last_preflight == latest
            ai._structured_call.assert_called_once()
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


def test_initial_poll_cannot_cancel_explicit_prompt(launcher):
    from concurrent.futures import ThreadPoolExecutor

    state, ai = launcher
    started, release = threading.Event(), threading.Event()

    def delayed(*args, **kwargs):
        started.set()
        assert release.wait(10)
        return dict(ready=True, line='current reply')

    ai._structured_call.side_effect = delayed
    with ThreadPoolExecutor(1) as pool:
        current = pool.submit(state.refresh_preflight, deep_ai=True)
        try:
            assert started.wait(5)
            initial = state._initial_preflight('k1')
            assert initial['passive'] and not initial['deep_ai']
        finally:
            release.set()
        assert current.result() == state.last_preflight
    assert state.last_preflight['checks'][-1]['sample_line'] == 'current reply'
    ai._structured_call.assert_called_once()


@pytest.mark.parametrize('provider', ['player2', 'openrouter'])
@pytest.mark.parametrize('fault', ['invalid', 'provider', 'http'])
def test_single_smoke_attempt_at_transport(launcher, provider, fault, monkeypatch):
    import io
    from urllib.error import HTTPError
    from kotor_player2 import backend, preflight
    from kotor_player2.player2 import Player2Client
    from test_player2_attribution import GAME

    state, _ = launcher
    monkeypatch.setenv('KOTOR_PLAYER2_BACKEND', provider)
    monkeypatch.setenv('APPDATA', str(state.root))
    monkeypatch.delenv('KOTOR_PLAYER2_AI_PROFILE', raising=False)
    route = backend.player2_route()
    if provider == 'openrouter':
        route = backend.openrouter_route('fixture', 'test/second')
        route.for_call = Mock(return_value=dict(layer='dialogue', model='test/first',
                                                effort='high', fallback_model='test/second'))
        monkeypatch.setattr(launcher_app.openrouter_catalog, 'model_thinks', lambda *args: True)

    def answer(request, **kwargs):
        if fault == 'http':
            raise HTTPError(request.full_url, 500, 'test', {}, io.BytesIO(b'fixture'))
        if fault == 'provider':
            return io.BytesIO(b'{"error":{"message":"fixture"}}')
        return io.BytesIO(b'{"choices":[{"message":{"content":"bad"}}]}')

    wire = Mock()
    wire.open.side_effect = answer
    client = Player2Client(GAME, opener=wire, root=state.root, route=route)
    client.health = Mock(return_value='test')
    result = preflight.check_ai_service(state.root, deep=True, client_factory=lambda *a, **kw: client,
                                        balance_fn=lambda: 500, voice_client_factory=Mock())
    assert result['status'] == 'fail'
    wire.open.assert_called_once()
    sent = json.loads(wire.open.call_args.args[0].data)
    assert sent['max_tokens'] == 200
    if provider == 'openrouter':
        assert sent['model'] == 'test/first'


def test_replaced_during_health_sends_no_prompt(launcher):
    from concurrent.futures import ThreadPoolExecutor

    state, ai = launcher
    started, release = threading.Event(), threading.Event()

    def health():
        if not started.is_set():
            started.set()
            assert release.wait(10)
        return 'test'

    ai.health.side_effect = health
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(state.refresh_preflight, deep_ai=True)
        try:
            assert started.wait(5)
            newest = state.refresh_preflight()
        finally:
            release.set()
        assert first.result()['superseded']
    assert state.last_preflight == newest
    ai._structured_call.assert_not_called()


def test_delayed_click_cannot_use_a_replacement_configuration(launcher, monkeypatch):
    state, ai = launcher
    before = state.refresh_preflight()
    monkeypatch.setattr(launcher_app.openrouter_setup, 'write_choice', Mock())
    after = state.configure_ai(dict(provider='player2'))['preflight']
    assert after['revision'] > before['revision']
    assert state.refresh_preflight(deep_ai=True, expected_revision=before['revision']) == dict(superseded=True)
    ai._structured_call.assert_not_called()
    assert state.last_preflight == after
    assert state.refresh_preflight(deep_ai=True, expected_revision=after['revision'])['deep_ai']
    ai._structured_call.assert_called_once()
