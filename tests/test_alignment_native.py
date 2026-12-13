"""#524. Confirm alignment on the current guest and character only."""
import base64
from unittest.mock import Mock

import pytest

from kotor_player2.mmo_server import alignment
import test_party_identity

world = test_party_identity.world


def setup(world, monkeypatch):
    d = world('manm26aa', 'Aria')
    row = d.host.clients[0]
    row.update(name='Pilot', generation=8)
    row['guest'].update(id=101, alignment=50)
    d._alignment_client_ids = True
    receipt = dict(ok=True, player='Pilot', character='Aria', clientId=row['id'], guestId=101,
                   generation=8, good_evil=85)
    send = Mock(return_value=receipt)
    monkeypatch.setattr(d, '_sandbox_op', send)
    profile = d._ensure_player('Aria')
    profile['alignment'] = 85
    return d, row, profile, send


def encoded(name):
    return base64.b64encode(name.encode()).decode()


@pytest.mark.parametrize('bundle', [True, False])
def test_detects_host_support_and_never_downgrades(world, monkeypatch, bundle):
    d = world('manm26aa', 'Aria')
    packet = dict(chat=[], events=[], net=dict(clients=[]), dump={}, alignmentClientIds=True)
    d._supports_step_bundle = bundle
    monkeypatch.setattr(d, '_sandbox_op', lambda *_: packet)
    d._poll_tick()
    assert d._alignment_client_ids is True
    for value in (None, False, 1):
        packet['alignmentClientIds'] = value
        d._poll_tick()
        assert d._alignment_client_ids is True


@pytest.mark.parametrize('value', [0, 85, 100])
def test_exact_guest_even_with_numeric_bystander(world, monkeypatch, value):
    d, row, profile, send = setup(world, monkeypatch)
    d.host.clients.append(dict(id=2, name=str(row['id']), generation=8))
    profile['alignment'] = send.return_value['good_evil'] = value
    alignment.sync(d, 'Aria', row, profile)
    send.assert_called_once_with('set_alignment_id', row['id'], 101, 8, encoded('Pilot'), encoded('Aria'),
                                 value, require_receipt=True)
    assert d._synced_align == {'Aria': value}


@pytest.mark.parametrize('bad', [
    dict(ok=1), dict(player='Other'), dict(character='Other'), dict(clientId=True),
    dict(guestId=102), dict(generation=9), dict(good_evil=85.0), dict(good_evil=0), None,
])
def test_refusal_never_retries_by_name_or_adopts_default(world, monkeypatch, bad):
    d, row, profile, send = setup(world, monkeypatch)
    good = send.return_value
    send.return_value = dict(good, **bad) if bad is not None else {}
    alignment.sync(d, 'Aria', row, profile)
    assert 'Aria' not in d._synced_align
    send.return_value = good
    alignment.sync(d, 'Aria', row, profile)
    assert profile['alignment'] == d._synced_align['Aria'] == 85
    assert [call.args[0] for call in send.call_args_list] == ['set_alignment_id'] * 2


@pytest.mark.parametrize('fault', ['missing', 'stale', 'paused', 'malformed', 'actor', 'name'])
def test_invalid_snapshot_cannot_send(world, monkeypatch, fault):
    d, row, profile, send = setup(world, monkeypatch)
    if fault == 'missing':
        row.pop('generation')
    elif fault == 'stale':
        row['generation'] = 0
    elif fault == 'paused':
        d._held_profiles.add('aria')
    elif fault == 'malformed':
        d._alignment_client_ids = None
    elif fault == 'actor':
        row['guest']['id'] = False
    else:
        row['guest'].pop('name')
        row['name'] = 'Aria'
    alignment.sync(d, 'Aria', row, profile)
    assert not send.called and 'Aria' not in d._synced_align


def test_changed_visit_and_capability_require_new_confirmation(world, monkeypatch):
    d, row, profile, send = setup(world, monkeypatch)
    d._alignment_client_ids = False
    monkeypatch.setattr(d.host, 'state', lambda _: dict(clients=[row], generation=8))
    alignment.sync(d, 'Aria', row, profile)
    assert d._synced_align == {'Aria': 85}
    d._alignment_client_ids = True
    alignment.sync(d, 'Aria', row, profile)
    row['generation'] = 9
    alignment.sync(d, 'Aria', row, profile)
    assert 'Aria' not in d._synced_align
    assert profile['alignment'] == 85
    send.return_value['generation'] = 9
    alignment.sync(d, 'Aria', row, profile)
    assert d._synced_align == {'Aria': 85}
    assert [call.args[0] for call in send.call_args_list] == ['set_alignment'] + ['set_alignment_id'] * 3
