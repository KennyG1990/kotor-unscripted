"""The native team controls same-area chat, even after the profile has left."""
import json

import pytest

import test_party_identity

world = test_party_identity.world
command = test_party_identity.command


def tick(d):
    d._sync_guest_party_and_pvp(d.host.clients, 52)


def wire(d, monkeypatch, respond):
    calls = []
    original = d.host.cmd

    def cmd(line):
        args = line.split()[1:]
        if args[:1] in (['party'], ['party_member']) or args[:2] == ['pvp', 'peace']:
            calls.append(args)
            reply = respond(args)
            return dict(ok=True, output=[json.dumps(reply)])
        return original(line)

    monkeypatch.setattr(d.host, 'cmd', cmd)
    return calls


def current(d, monkeypatch):
    for row in d.host.clients:
        row.update(generation=7, welcomed=True)
    monkeypatch.setattr(d.host, 'state', lambda _: dict(clients=d.host.clients, generation=7))
    d._party_member_ids = True


def receipt(args):
    op, cid, guest, visit, party, peace = args
    assert op == 'party_member'
    return dict(ok=True, clientId=int(cid), guestId=int(guest), generation=int(visit), party_id=int(party))


def test_failed_leave_not_cached_and_no_repeat_peace(world, monkeypatch):
    d = world('tar_m02aa', 'Aria')
    command(d)
    failed = True

    def respond(args):
        if failed:
            raise RuntimeError('lost reply')
        return dict(ok=True, members=['Aria'], party_id=0)

    calls = wire(d, monkeypatch, respond)
    assert command(d, 'leave') == 1
    assert d.cluster_store.load_player('Aria')['party_id'] == 0
    assert 'Aria' not in d._synced_party
    failed = False
    tick(d)
    tick(d)
    assert calls == [['party', 'clear', '1'], ['party', 'set', '0', '1']]
    assert d._synced_party['Aria'] == 0


@pytest.mark.parametrize('bad', [dict(ok=True), dict(ok=True, members=[], party_id=1),
                                 dict(ok=True, members=['Aria'], party_id=True),
                                 dict(ok=True, members=['Other'], party_id=1),
                                 dict(ok=False, members=['Aria'], party_id=1)])
def test_legacy_no_false_cache(world, monkeypatch, bad):
    d = world('tar_m02aa', 'Aria')
    calls = wire(d, monkeypatch, lambda _: bad)
    command(d)
    tick(d)
    assert len(calls) == 2 and 'Aria' not in d._synced_party


@pytest.mark.parametrize('alias', ['1', 'All'])
def test_legacy_avoid_name_collision_including_waiting(world, monkeypatch, alias):
    d = world('tar_m02aa', 'Aria', alias)
    d.host.clients[1].pop('guest')
    calls = wire(d, monkeypatch, lambda _: dict(ok=True, members=['Aria'], party_id=1))
    d._handle_party_command('Aria', d.host.clients[0], 'create', d.host.clients[:1])
    assert calls == ([] if alias == '1' else [['party', 'set', '1', '1']])


def test_eviction_never_mutates_replacement(world, monkeypatch):
    d = world('tar_m02aa', 'Aria')
    command(d)
    calls = wire(d, monkeypatch, lambda _: {})
    d.host.clients[0]['guest']['id'] = 203
    d._evict_player('Aria', transferring=True)
    assert not calls
    assert d.cluster_store.load_player('Aria')['party_id'] == 1


def test_exact_names_and_replacement(world, monkeypatch):
    d = world('tar_m02aa', 'Aria', '1')
    current(d, monkeypatch)
    calls = wire(d, monkeypatch, receipt)
    command(d)
    tick(d)
    tick(d)
    assert calls == [['party_member', '1', '101', '7', '1', '0'],
                     ['party_member', '2', '102', '7', '0', '0']]
    d.host.clients[0]['guest']['id'] = 201
    tick(d)
    assert calls[-1] == ['party_member', '1', '201', '7', '1', '0']
    assert len(calls) == 3


@pytest.mark.parametrize('bad', [dict(clientId=True), dict(clientId=2), dict(guestId=102),
                                 dict(generation=8), dict(party_id=0), dict(ok=False)])
def test_exact_wrong_receipt_never_downgrades(world, monkeypatch, bad):
    d = world('tar_m02aa', 'Aria')
    current(d, monkeypatch)
    calls = wire(d, monkeypatch, lambda args: dict(receipt(args), **bad))
    command(d)
    tick(d)
    assert len(calls) == 2 and 'Aria' not in d._synced_party
    assert all(c[0] == 'party_member' for c in calls)


@pytest.mark.parametrize('leave', [False, True])
def test_retry_join_bound_to_same_transition(world, monkeypatch, leave):
    d = world('tar_m02aa', 'Aria', 'Bryn')
    current(d, monkeypatch)
    failed = True

    def respond(args):
        if args[1] == '2' and failed:
            raise RuntimeError('lost reply')
        return receipt(args)

    calls = wire(d, monkeypatch, respond)
    command(d, 'invite Bryn')
    command(d, 'accept', 1)
    assert 'Bryn' not in d._synced_party
    failed = False
    if leave:
        command(d, 'leave', 1)
    tick(d)
    tick(d)
    join = ['party_member', '2', '102', '7', '1', '1']
    assert calls[1:] == [join, ['party_member', '2', '102', '7', '0', '0'] if leave else join]
    assert d._synced_party['Bryn'] == (0 if leave else 1)


def test_ops_mapped_immediately(world, monkeypatch):
    d = world('tar_m02aa', 'Aria')
    current(d, monkeypatch)
    monkeypatch.setattr(d.ops_mgr, 'effective_cpp_party_id', lambda *_: 10003)
    calls = wire(d, monkeypatch, receipt)
    command(d)
    command(d, 'leave')
    assert [args[4] for args in calls] == ['10003', '10003']

@pytest.mark.parametrize('bundle', [True, False])
def test_poll_capability_does_not_downgrade(world, monkeypatch, bundle):
    d = world('tar_m02aa', 'Aria')
    packet = dict(chat=[], events=[], net=dict(clients=[]), dump={}, partyMemberIds='invalid')
    d._supports_step_bundle = bundle
    monkeypatch.setattr(d, '_sandbox_op', lambda *_: packet)
    d._poll_tick()
    assert d._party_member_ids is None
    packet['partyMemberIds'] = True
    d._poll_tick()
    assert d._party_member_ids is True
    packet.pop('partyMemberIds')
    d._poll_tick()
    assert d._party_member_ids is True


def test_no_legacy_write_after_change(world, monkeypatch):
    d = world('tar_m02aa', 'Aria')
    other = dict(d.host.clients[0], guest=dict(name='Aria', id=222))
    monkeypatch.setattr(d.host, 'state', lambda _: dict(clients=[other]))
    calls = wire(d, monkeypatch, lambda _: {})
    command(d)
    assert calls == [] and not d._synced_party


def test_pending_join_never_makes_peace_for_a_new_guest(world, monkeypatch):
    d = world('tar_m02aa', 'Aria', 'Bryn')
    current(d, monkeypatch)
    calls = wire(d, monkeypatch, lambda _: {})
    command(d, 'invite Bryn')
    command(d, 'accept', 1)
    d.host.clients[1]['guest']['id'] = 202
    tick(d)
    assert calls[-1] == ['party_member', '2', '202', '7', '1', '0']

@pytest.mark.parametrize('successor', [True, False])
def test_failed_ops_read_cannot_interrupt_committed_leave(world, monkeypatch, successor):
    import sqlite3
    d = world('tar_m02aa', 'Aria', 'Bryn', 'Dax')
    current(d, monkeypatch)
    calls = wire(d, monkeypatch, receipt)
    party = command(d, 'invite Bryn')
    if successor:
        command(d, 'accept', 1)
    command(d, 'invite Dax')
    calls.clear()

    def unavailable(*_):
        raise sqlite3.OperationalError('busy')

    monkeypatch.setattr(d.ops_mgr, 'effective_cpp_party_id', unavailable)
    assert command(d, 'leave') == 1
    assert not calls and 'Aria' not in d._synced_party
    assert d.cluster_store.load_player('Aria')['party_id'] == 0
    if successor:
        assert party['leader'] == 'Bryn'
        assert d.cluster_store.load_player('Bryn')['party_leader'] == 'Bryn'
    else:
        assert not d.parties and not d.party_invites
    monkeypatch.setattr(d.ops_mgr, 'effective_cpp_party_id', lambda *args: args[-1])
    tick(d)
    assert d._synced_party['Aria'] == 0


@pytest.mark.parametrize('change', ['other', 'generation', 'global_generation'])
def test_check_roster_again_before_legacy_peace(world, monkeypatch, change):
    d = world('tar_m02aa', 'Aria', 'Bryn')
    for row in d.host.clients:
        row['generation'] = 7
    command(d, 'invite Bryn')
    live = dict(clients=[dict(row) for row in d.host.clients], generation=7)
    monkeypatch.setattr(d.host, 'state', lambda _: live)

    def respond(args):
        if change == 'other':
            live['clients'].append(dict(id=3, name='2'))
        elif change == 'generation':
            live['clients'][1]['generation'] = 8
        else:
            live['generation'] = 8
        return dict(ok=True, members=['Bryn'], party_id=1, cleared='Bryn')

    calls = wire(d, monkeypatch, respond)
    command(d, 'accept', 1)
    assert calls == [['party', 'set', '1', '2']]
    assert 'Bryn' not in d._synced_party


def test_legacy_unsent_join_still_clears_hostility_once_when_safe(world, monkeypatch):
    d = world('tar_m02aa', 'Aria', 'Bryn')
    command(d, 'invite Bryn')
    d.host.clients.append(dict(id=3, name='2'))
    calls = wire(d, monkeypatch, lambda _: dict(ok=True, members=['Bryn'], party_id=1, cleared='Bryn'))
    command(d, 'accept', 1)
    assert not calls
    d.host.clients.pop()
    tick(d)
    tick(d)
    assert calls == [['party', 'set', '1', '2'], ['pvp', 'peace', '2']]


@pytest.mark.parametrize('lost', ['set', 'peace'])
def test_legacy_lost_reply_never_repeats_peace(world, monkeypatch, lost):
    d = world('tar_m02aa', 'Aria', 'Bryn')
    command(d, 'invite Bryn')
    failed = False

    def respond(args):
        nonlocal failed
        if not failed and args[1] == lost:
            failed = True
            raise RuntimeError('receipt lost')
        return dict(ok=True, members=['Bryn'], party_id=1, cleared='Bryn')

    calls = wire(d, monkeypatch, respond)
    command(d, 'accept', 1)
    tick(d)
    tick(d)
    assert calls.count(['pvp', 'peace', '2']) == 1
    assert d._synced_party['Bryn'] == 1

def test_changed_ops_after_lost_join_cannot_repeat_peace(world, monkeypatch):
    d = world('tar_m02aa', 'Aria', 'Bryn')
    current(d, monkeypatch)
    calls = wire(d, monkeypatch, lambda _: {})
    command(d, 'invite Bryn')
    command(d, 'accept', 1)
    monkeypatch.setattr(d.ops_mgr, 'effective_cpp_party_id', lambda *_: 10004)
    tick(d)
    assert calls[-1] == ['party_member', '2', '102', '7', '10004', '0']


def test_failed_lookup_preserves_confirmed_solo_for_retry(world, monkeypatch):
    import sqlite3
    d = world('tar_m02aa', 'Aria')
    calls = wire(d, monkeypatch, lambda _: dict(ok=True, player='Aria', members=['Aria'], party_id=0))
    tick(d)

    def unavailable(*_):
        raise sqlite3.Error('busy')

    with monkeypatch.context() as m:
        m.setattr(d.ops_mgr, 'effective_cpp_party_id', unavailable)
        tick(d)
    tick(d)
    assert calls == [['party', 'clear', '1'], ['party', 'set', '0', '1']]
    assert d._synced_party == {'Aria': 0}
