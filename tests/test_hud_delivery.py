"""Exercise the real daemon command parser with disposable HUD acknowledgements."""
import base64
import json

import pytest

import test_server_checkpoint

standalone = test_server_checkpoint.standalone


def guests(count):
    return [dict(id=i, name=f'P{i}', guest=dict(id=i+100, name=f'P{i}', level=4))
            for i in range(1, count+1)]


def reply(**payload):
    return dict(ok=True, output=[json.dumps(payload)])


def batch(command):
    assert command.startswith('coopsandbox mmo_hud_batch ')
    packet = command.split()[-1]
    assert len(packet) <= 42000
    return json.loads(base64.b64decode(packet))


@pytest.mark.parametrize('bad', [
    reply(ok=True, sent=1, skipped=1),
    reply(ok=True, sent=2, skipped=1),
    reply(ok=True, sent=1, skipped=0),
    reply(ok=False, sent=2, skipped=0),
    reply(ok=True, sent=2.0, skipped=0),
    reply(ok=True, sent=2, skipped=False),
    dict(ok=False, output=['{"ok":true,"sent":2,"skipped":0}']),
])
def test_unconfirmed_batch_is_retried_and_heartbeat_respected(standalone, monkeypatch, bad):
    d = standalone
    calls = []

    def send(command):
        calls.append(batch(command))
        return bad if len(calls) == 1 else reply(ok=True, sent=2, skipped=0)

    monkeypatch.setattr(d.host, 'cmd', send)
    d._publish_mmo_hud(guests(2), {}, 10)
    assert not d._last_hud_sent
    d._publish_mmo_hud(guests(2), {}, 10.1)
    assert set(d._last_hud_sent) == {1, 2}
    d._publish_mmo_hud(guests(2), {}, 11.5)
    assert len(calls) == 2
    d._publish_mmo_hud(guests(2), {}, 11.6)
    assert calls == [calls[0]] * 3


def test_retry_only_failed_chunk(standalone, monkeypatch):
    d = standalone
    calls = []

    def send(command):
        items = batch(command)
        calls.append([int(pair[0]) for pair in items])
        if len(calls) == 2:
            return reply(ok=True, sent=len(items)-1, skipped=1)
        return reply(ok=True, sent=len(items), skipped=0)

    monkeypatch.setattr(d.host, 'cmd', send)
    d._publish_mmo_hud(guests(66), {}, 10)
    assert [len(c) for c in calls] == [32, 32, 2]
    assert [cid for chunk in calls for cid in chunk] == list(range(1, 67))
    assert set(d._last_hud_sent) == set(calls[0] + calls[2])
    d._publish_mmo_hud(guests(66), {}, 10.2)
    assert len(calls) == 4
    assert calls[3] == calls[1] == list(range(33, 65))


@pytest.mark.parametrize('bad', [reply(ok=False), dict(ok=True, output=[]), dict(ok=True, output=['not json'])])
def test_legacy_fallback_only_retries_failed_recipient(standalone, monkeypatch, bad):
    d = standalone
    calls = []

    def send(command):
        if ' mmo_hud_batch ' in command:
            raise RuntimeError('unknown op: mmo_hud_batch')
        calls.append(int(command.split()[2]))
        return bad if len(calls) == 1 else reply(ok=True)

    monkeypatch.setattr(d.host, 'cmd', send)
    d._publish_mmo_hud(guests(2), {}, 10)
    assert set(d._last_hud_sent) == {2}
    d._publish_mmo_hud(guests(2), {}, 10.1)
    assert calls == [1, 2, 1]
    assert set(d._last_hud_sent) == {1, 2}


def test_encoded_size_bound_handles_oversize_first_and_last():
    from kotor_player2.mmo_server.hud_delivery import _batches

    rows = [(i, 'a' * n, '') for i, n in enumerate([32000, 16000, 16000, 32000])]
    chunks = list(_batches(rows))
    assert [chunk for chunk, packet in chunks] == [[row] for row in rows]
    assert [packet is None for chunk, packet in chunks] == [True, False, False, True]
    assert all(len(packet) <= 42000 for _, packet in chunks if packet)


@pytest.mark.parametrize('mode', ['partial', 'exception', 'single'])
def test_uncertain_delivery_cannot_suppress_return_to_previous_goal(standalone, monkeypatch, mode):
    from kotor_player2.mmo_server import hud_delivery

    d = standalone
    ids = [1] if mode == 'single' else [1, 2]
    calls = []

    def send(command):
        calls.append(command)
        if len(calls) == 2:
            if mode == 'exception':
                raise RuntimeError('missing response')
            if mode == 'partial':
                return reply(ok=True, sent=1, skipped=1)
            return reply(ok=False)
        return reply(ok=True, sent=len(ids), skipped=0)

    monkeypatch.setattr(d.host, 'cmd', send)
    for now, title in [(10, 'A'), (10.1, 'B'), (10.2, 'A')]:
        items = [hud_delivery.pending(d._last_hud_sent, i, {'ot': title}, now) for i in ids]
        hud_delivery.send(d, [item for item in items if item], now)
    assert len(calls) == 3
    assert calls[0] == calls[2]
    assert calls[0] != calls[1]
