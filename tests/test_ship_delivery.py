"""#519. The profile owner, connection and native ship assignment must agree."""
import json

import pytest

from kotor_player2 import sandbox
import test_party_identity

world = test_party_identity.world
command = test_party_identity.command


def fixture(world, monkeypatch, *, exact=True, bystander=False):
    d = world('ebo_m12aa', 'Aria')
    d._phase_client_ids = exact
    row = d.host.clients[0]
    row['name'] = 'Pilot Two'
    row.update(generation=8, welcomed=True)
    if bystander:
        d.host.clients.append(dict(id=2, name='1', generation=8))
    monkeypatch.setattr(d.host, 'state', lambda _: dict(clients=d.host.clients, generation=row['generation']))
    return d, row


def phase(name):
    return sandbox.ebon_hawk_phase_id(player_name=name)


def tick(d):
    d._sync_guest_party_and_pvp(d.host.clients, 32)


def collect(d, monkeypatch, respond=None):
    calls = []
    original = d.host.cmd

    def cmd(line):
        parts = line.split()[1:]
        if parts[:2] not in (['phase', 'set'], ['phase', 'set_id']):
            return original(line)
        calls.append(parts)
        doc = dict(ok=True, player='Pilot Two', phase_id=int(parts[-1]))
        if parts[1] == 'set_id':
            doc.update(clientId=int(parts[2]), guestId=int(parts[3]), generation=int(parts[4]))
        if respond:
            doc = respond(doc)
        return dict(ok=True, output=[json.dumps(doc)])

    monkeypatch.setattr(d.host, 'cmd', cmd)
    return calls


@pytest.mark.parametrize('exact', [True, False])
def test_numeric_waiting_name_cannot_take_ship(world, monkeypatch, exact):
    d, row = fixture(world, monkeypatch, exact=exact, bystander=True)
    calls = collect(d, monkeypatch)
    tick(d)
    tick(d)
    if exact:
        assert calls == [['phase', 'set_id', '1', '101', '8', str(phase('Aria'))]]
    else:
        assert not calls and 'Aria' not in d._synced_phase
        d.host.clients.pop()
        tick(d)
        assert calls == [['phase', 'set', '1', str(phase('Aria'))]]
    assert d._synced_phase == {'Aria': phase('Aria')}


@pytest.mark.parametrize('field,value', [('clientId', True), ('guestId', 102), ('generation', 7),
                                         ('phase_id', 1), ('ok', False), ('player', 'Aria')])
def test_missing_or_wrong_receipt_never_sticks(world, monkeypatch, field, value):
    d, row = fixture(world, monkeypatch)
    first = True

    def reply(doc):
        return dict(doc, **{field: value}) if first else doc

    calls = collect(d, monkeypatch, reply)
    tick(d)
    assert not d._synced_phase
    first = False
    tick(d)
    tick(d)
    assert len(calls) == 2 and all(c[1] == 'set_id' for c in calls)
    assert d._synced_phase['Aria'] == phase('Aria')


@pytest.mark.parametrize('exact', [True, False])
def test_new_guest_and_visit_require_new_receipts(world, monkeypatch, exact):
    d, row = fixture(world, monkeypatch, exact=exact)
    calls = collect(d, monkeypatch)
    tick(d)
    row['guest']['id'] = 321
    tick(d)
    row['generation'] += 1
    tick(d)
    assert len(calls) == 3
    if exact:
        assert calls[-1][3:5] == ['321', '9']
    d._evict_player('Aria', transferring=True)
    assert 'Aria' not in d._synced_phase and not d._phase_bindings


def test_no_eject_replay_after_unconfirmed_leave(world, monkeypatch):
    d, row = fixture(world, monkeypatch)

    def lose_zero(doc):
        if not doc['phase_id']:
            raise RuntimeError('unconfirmed')
        return doc

    calls = collect(d, monkeypatch, lose_zero)
    tick(d)
    d._eject_guest_from_ship('Aria', row)
    assert 'Aria' not in d._synced_phase
    tick(d)
    assert [int(c[-1]) for c in calls] == [phase('Aria'), 0, phase('Aria')]


@pytest.mark.parametrize('failure', [False, True])
def test_expect_invalidates_the_cached_connection(world, monkeypatch, failure):
    d, row = fixture(world, monkeypatch)
    row['name'] = 'Pilot'
    calls = collect(d, monkeypatch, lambda doc: dict(doc, player='Pilot'))
    tick(d)
    assert d._synced_phase['Aria'] == phase('Aria')
    old = d._sandbox_op

    def expect(op, *args, **kwargs):
        if args[:1] == ('expect',):
            if failure:
                raise RuntimeError('no receipt')
            return dict(ok=True, player='PILOT', phase_id=91)
        return old(op, *args, **kwargs)

    monkeypatch.setattr(d, '_sandbox_op', expect)
    assert d.expect_player_phase('PILOT', 91) is not failure
    tick(d)
    assert len(calls) == 2


def test_explicit_party_change_and_ejection_use_current_guest(world, monkeypatch):
    d, row = fixture(world, monkeypatch)
    calls = collect(d, monkeypatch)
    d._enforce_ship_access_on_membership_change('Aria', row, d.host.clients)
    d._eject_guest_from_ship('Aria', row)
    assert calls == [['phase', 'set_id', '1', '101', '8', str(phase('Aria'))],
                     ['phase', 'set_id', '1', '101', '8', '0']]


@pytest.mark.parametrize('bundle', [True, False])
def test_phase_capability_survives_missing_flag(world, monkeypatch, bundle):
    d = world('ebo_m12aa', 'Aria')
    packet = dict(chat=[], events=[], net=dict(clients=[]), dump={}, phaseClientIds=True)
    d._supports_step_bundle = bundle
    monkeypatch.setattr(d, '_sandbox_op', lambda *_: packet)
    d._poll_tick()
    assert d._phase_client_ids is True
    packet.pop('phaseClientIds')
    d._poll_tick()
    assert d._phase_client_ids is True


def test_held_and_missing_passengers_never_change_phase(world, monkeypatch):
    d, row = fixture(world, monkeypatch)
    calls = collect(d, monkeypatch)
    d._eject_guest_from_ship('Aria', None)
    d._held_profiles.add('aria')
    d._eject_guest_from_ship('Aria', row)
    assert not calls
