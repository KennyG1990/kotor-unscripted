"""Character membership and native connection addressing must agree."""
import base64
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from kotor_player2.sandbox_cluster import SandboxClusterCoordinator


def client(cid, connection, character):
    return dict(id=cid, name=connection, guest=dict(id=cid+100, name=character))


def shard(*clients):
    host = Mock()
    host.state.return_value = dict(clients=deepcopy(list(clients)))
    members = {'Aria', 'Kira'}
    daemon = SimpleNamespace(
        _supports_poll_events=True, _party_chat_ids=False, _held_profiles=set(), _held_senders=set(),
        _party_of=lambda name: dict(id=1, leader='Aria') if name in members else dict(id=4),
        ops_mgr=SimpleNamespace(ops_of=lambda name: dict(id=7 if name in members else 3)),
        consume_relay_messages=Mock(return_value=[]),
    )
    return dict(daemon=daemon, host=host, last_clients=list(clients))


@pytest.fixture
def relay():
    src = shard(client(1, 'Pilot One', 'Aria'))
    # The bystander owns the connection named after the intended character.
    dst = shard(client(2, 'Pilot Two', 'Kira'), client(3, 'Kira', 'Dax'))
    cluster = SimpleNamespace(shards={'tar_m02aa': src, 'manm26aa': dst},
                              _incomplete_roster=False, _chat_seen_seqs={})
    msg = dict(seq=1, sender=1, name='[Knight] Pilot One', channel='party', text='Hi')
    src['daemon'].consume_relay_messages.return_value = [msg]

    def send():
        SandboxClusterCoordinator._relay_cross_shard_chat(cluster)
        return [call.args[0] for call in dst['host'].cmd.call_args_list]
    return src, dst, msg, send


@pytest.mark.parametrize('channel', ['ops', 'party'])
@pytest.mark.parametrize('label', ['[Knight] Pilot One', 'Pilot One', 'Aria'])
def test_titles_and_character_names_never_select_a_bystander(relay, channel, label):
    src, dst, msg, send = relay
    msg.update(name=label, channel=channel)
    if label != 'Aria':
        # An unrelated character with the display name may be on hold.
        src['daemon']._held_profiles.add(label.casefold())
    b64 = base64.b64encode(label.encode()).decode()
    assert send() == [f'coopsandbox chat_inject party 0 {b64} SGk= Pilot Two']


@pytest.mark.parametrize('side', ['source', 'destination'])
@pytest.mark.parametrize('fault', ['reconnect', 'switch', 'duplicate', 'no-guest', 'held', 'offline', 'bad-roster'])
def test_unresolved_group_member_never_sends(relay, side, fault):
    src, dst, msg, send = relay
    msg['name'] = 'Aria'
    area = src if side == 'source' else dst
    current = area['host'].state.return_value['clients']
    first = current[0]
    if fault == 'reconnect':
        first['id'] += 30
    elif fault == 'switch':
        first['guest']['id'] += 40
    elif fault == 'duplicate':
        current.append(client(6, first['name'].upper(), 'Other'))
    elif fault == 'no-guest':
        first.pop('guest')
    elif fault == 'held':
        area['daemon']._held_profiles.add(first['guest']['name'].casefold())
    elif fault == 'offline':
        area['host'].state.side_effect = OSError()
    elif fault == 'bad-roster':
        current.append(None)
    assert send() == []


@pytest.mark.parametrize('sender', [0, 5, None, '1', True])
def test_unresolved_sender_id_cannot_fall_back_to_label(relay, sender):
    src, dst, msg, send = relay
    msg.update(sender=sender, name='Aria')
    assert send() == []


@pytest.mark.parametrize('connection', ['2', '3', ' Pilot', 'Double  Space', 'Bad\nName', ''])
def test_ambiguous_name_or_lossy_native_target_is_refused(relay, connection):
    src, dst, msg, send = relay
    msg.update(name='Aria')
    dst['last_clients'][0]['name'] = connection
    dst['host'].state.return_value['clients'][0]['name'] = connection
    assert send() == []


def test_unlabelled_old_event_requires_plain_connection_name(relay):
    src, dst, msg, send = relay
    msg.pop('sender')
    src['last_clients'][0]['name'] = msg['name']
    src['host'].state.return_value['clients'][0]['name'] = msg['name']
    assert send() == []


@pytest.mark.parametrize('side', ['source', 'destination'])
@pytest.mark.parametrize('status', [None, 'missing'])
def test_unknown_capability_cannot_select_the_legacy_path(relay, side, status):
    src, dst, msg, send = relay
    d = (src if side == 'source' else dst)['daemon']
    if status is None:
        d._party_chat_ids = None
    else:
        del d._party_chat_ids
    assert send() == []


def test_global_still_broadcasts_without_a_group_lookup(relay):
    src, dst, msg, send = relay
    msg.update(channel='global', name='Aria')
    assert send() == ['coopsandbox chat_inject global 0 QXJpYQ== SGk=']
    for area in src, dst:
        area['host'].state.assert_not_called()


@pytest.mark.parametrize('side', ['source', 'destination'])
def test_numeric_bystander_cannot_shadow_an_unrelated_named_connection(relay, side):
    src, dst, msg, send = relay
    area = src if side == 'source' else dst
    bystander = client(8, str(area['last_clients'][0]['id']), 'Other')
    area['last_clients'].append(bystander)
    area['host'].state.return_value['clients'].append(deepcopy(bystander))
    assert len(delivered := send()) == 1
    assert delivered[0].endswith(' Pilot Two')


@pytest.mark.parametrize('side', ['source', 'destination'])
@pytest.mark.parametrize('change', ['character', 'connection', 'id', 'malformed'])
def test_bad_cached_roster_never_targets_a_group(relay, side, change):
    src, dst, msg, send = relay
    area = src if side == 'source' else dst
    row = area['last_clients'][0]
    duplicate = client(8, 'Other', 'Someone')
    if change == 'character':
        duplicate['guest']['name'] = row['guest']['name'].swapcase()
    elif change == 'connection':
        duplicate['name'] = row['name'].swapcase()
    elif change == 'id':
        duplicate['id'] = row['id']
    else:
        duplicate = None
    area['last_clients'].append(duplicate)
    assert send() == []


def exact_hosts(relay):
    src, dst, msg, send = relay
    for area, generation in [(src, 4), (dst, 7)]:
        area['daemon']._party_chat_ids = True
        area['daemon'].ops_mgr.effective_cpp_party_id = lambda daemon, name, base: base
        for row in area['last_clients']:
            row['generation'] = generation
        area['host'].state.return_value.update(generation=generation, clients=deepcopy(area['last_clients']))
    msg.update(senderGuest=101, senderGeneration=4, senderParty=1)
    return src, dst, msg, send


def test_exact_delivery_checks_the_receiving_area_visit(relay):
    src, dst, msg, send = exact_hosts(relay)
    msg['name'] = 'Aria'
    assert send() == ['coopsandbox chat_party_to 2 102 7 1 0 QXJpYQ== SGk=']


@pytest.mark.parametrize('field, value', [
    ('senderGuest', 100), ('senderGuest', None), ('senderGeneration', 7),
    ('senderParty', 2), ('senderParty', 0), ('senderParty', True), ('senderParty', '1'),
    ('sender', None), ('sender', 0),
])
def test_exact_message_rejects_a_different_sender_or_group(relay, field, value):
    src, dst, msg, send = exact_hosts(relay)
    if value is None:
        msg.pop(field)
    else:
        msg[field] = value
    assert send() == []


@pytest.mark.parametrize('side', ['source', 'destination'])
@pytest.mark.parametrize('change', ['disabled', 'new-visit', 'old-guest', 'missing', 'malformed'])
def test_no_downgrade_or_stale_guest(relay, side, change):
    src, dst, msg, send = exact_hosts(relay)
    area = src if side == 'source' else dst
    status = area['host'].state.return_value
    if change == 'disabled':
        area['daemon']._party_chat_ids = False
    elif change == 'new-visit':
        status['generation'] += 1
    elif change == 'old-guest':
        status['clients'][0]['generation'] -= 1
    elif change == 'missing':
        area['last_clients'][0].pop('generation')
    else:
        status['generation'] = float(status['generation'])
    assert send() == []


def test_refused_delivery_never_retries_by_name(relay):
    src, dst, msg, send = exact_hosts(relay)
    dst['host'].cmd.side_effect = RuntimeError('guest moved')
    sent = send()
    assert len(sent) == 1 and sent[0].startswith('coopsandbox chat_party_to 2 102 7 1 ')


@pytest.mark.parametrize('match', [True, False])
def test_native_raid_message_never_uses_the_strike_number(relay, match):
    src, dst, msg, send = exact_hosts(relay)
    msg['senderParty'] = 10007
    src['daemon'].ops_mgr.effective_cpp_party_id = lambda d, n, pid: 10007
    if match:
        dst['daemon'].ops_mgr.effective_cpp_party_id = lambda d, n, pid: 10007 if n == 'Kira' else 10008
    sent = send()
    if match:
        assert len(sent) == 1 and sent[0].startswith('coopsandbox chat_party_to 2 102 7 10007 ')
    else:
        assert sent == []


@pytest.mark.parametrize('bundle', [True, False])
def test_host_advertises_exact_delivery_in_either_poll(bundle):
    from kotor_player2.mmo_server.daemon_core import DaemonCoreMixin

    packet = dict(chat=[], events=[], net=dict(clients=[]), dump={}, partyChatIds=True)
    d = SimpleNamespace(_supports_step_bundle=bundle, _sandbox_op=Mock(return_value=packet),
                        host=Mock(), _supports_poll_events=None)
    d.host.state.return_value = dict(clients=[])
    DaemonCoreMixin._poll_tick(d)
    assert d._party_chat_ids is True
    packet['partyChatIds'] = 'unsupported'
    DaemonCoreMixin._poll_tick(d)
    assert d._party_chat_ids is None
    packet.pop('partyChatIds')
    DaemonCoreMixin._poll_tick(d)
    assert d._party_chat_ids is False


@pytest.mark.parametrize('source_first', [True, False])
@pytest.mark.parametrize('capability', [True, False, 'failed', 'invalid'])
def test_poll_only_area_capabilities_resolved_before_delivery(relay, source_first, capability):
    src, dst, msg, send = relay
    msg.update(name='Aria')
    src['daemon']._supports_poll_events = False
    dst['daemon']._supports_poll_events = False
    src['daemon']._sandbox_op = Mock(return_value=dict(messages=[msg]))
    dst['daemon']._sandbox_op = Mock(return_value=dict(partyChatIds=capability, messages=[]))
    if capability == 'failed':
        dst['daemon']._sandbox_op.side_effect = OSError('unavailable')
    entries = [('tar_m02aa', src), ('manm26aa', dst)]
    cluster = SimpleNamespace(shards=dict(entries if source_first else reversed(entries)),
                              _incomplete_roster=False, _chat_seen_seqs={})
    SandboxClusterCoordinator._relay_cross_shard_chat(cluster)
    assert dst['host'].cmd.call_count == int(capability is False)
    for area in src, dst:
        area['daemon']._sandbox_op.assert_called_once_with('chat_poll')
