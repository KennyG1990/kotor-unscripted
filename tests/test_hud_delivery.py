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


@pytest.mark.parametrize('batched', [False, True])
def test_advertised_id_routing_keeps_numeric_decoy_separate(standalone, monkeypatch, batched):
    d = standalone
    rows = guests(2)
    rows[1]['name'] = '1'
    d._supports_hud_batch = batched
    calls = []

    def send(command):
        calls.append(command)
        if ' step_bundle ' in command:
            return reply(ok=True, net=dict(clients=rows), dump={}, chat=[], events=[], hudClientIds=True)
        if ' mmo_hud_batch_ids ' in command:
            assert batched
            assert [item[0] for item in json.loads(base64.b64decode(command.split()[2]))] == ['1', '2']
            return reply(ok=True, sent=2, skipped=0)
        assert not batched and ' mmo_hud_to_id ' in command
        return reply(ok=True, clientId=int(command.split()[2]))

    monkeypatch.setattr(d.host, 'cmd', send)
    poll = d._poll_tick()
    d._publish_mmo_hud(poll.net['clients'], {}, 10)
    assert len(calls) == (2 if batched else 3)
    assert set(d._last_hud_sent) == {1, 2}


@pytest.mark.parametrize('ack', [reply(ok=True), reply(ok=True, clientId=True),
                                  reply(ok=True, clientId=2), reply(ok=False, clientId=1)])
def test_id_fallback_never_uses_legacy_or_caches_wrong_receipt(standalone, monkeypatch, ack):
    d = standalone
    d._hud_client_ids = True
    calls = []

    def send(command):
        calls.append(command.split()[1])
        if ' mmo_hud_batch_ids ' in command:
            raise RuntimeError('unsupported')
        assert ' mmo_hud_to_id ' in command
        return ack if command.split()[2] == '1' else reply(ok=True, clientId=2)

    monkeypatch.setattr(d.host, 'cmd', send)
    d._publish_mmo_hud(guests(2), {}, 10)
    assert calls == ['mmo_hud_batch_ids', 'mmo_hud_to_id', 'mmo_hud_to_id']
    assert set(d._last_hud_sent) == {2}


@pytest.mark.parametrize('batched', [False, True])
def test_legacy_collision_includes_waiting_and_held_connections(standalone, monkeypatch, batched):
    d = standalone
    rows = guests(3)
    rows[1]['name'] = '1'
    rows[2]['name'] = '2'
    rows[2].pop('guest')
    d._supports_hud_batch = batched
    sent = []

    def send(command):
        if ' mmo_hud_batch ' in command:
            entries = batch(command)
            sent.extend(target for target, _ in entries)
            return reply(ok=True, sent=len(entries), skipped=0)
        assert ' mmo_hud_to ' in command
        sent.append(command.split()[2])
        return reply(ok=True)

    monkeypatch.setattr(d.host, 'cmd', send)
    d._publish_mmo_hud(rows[:2], {}, 10, roster=rows)
    assert sent == ['P1']
    assert set(d._last_hud_sent) == {1}
    d._publish_mmo_hud(rows[:2], {}, 10.1, roster=rows[:2])
    assert sent == ['P1', '2']
    assert set(d._last_hud_sent) == {1, 2}


def test_id_batch_needs_explicit_skip_count(standalone, monkeypatch):
    d = standalone
    d._hud_client_ids = True
    monkeypatch.setattr(d.host, 'cmd', lambda _: reply(ok=True, sent=2))
    d._publish_mmo_hud(guests(2), {}, 10)
    assert not d._last_hud_sent


def test_legacy_numeric_name_can_match_own_id_but_not_hide_behind_a_duplicate():
    from kotor_player2.mmo_server.hud_delivery import _legacy_routes

    updates = [(1, 'data', 'digest')]
    assert _legacy_routes(updates, [dict(id=1, name='1')]) == {1: '1'}
    roster = [dict(id=1, name='P1'), dict(id=2, name='1'), dict(id=2, name='Held')]
    assert _legacy_routes(updates, roster) == {1: 'P1'}
    assert _legacy_routes(updates, roster[::-1]) == {1: 'P1'}
    assert not _legacy_routes(updates, roster + [dict(id=1, name='Ambiguous')])
