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
