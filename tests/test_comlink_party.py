"""Comlink party actions belong to the guest and group that opened the page."""
from copy import deepcopy
from unittest.mock import Mock

import pytest

from kotor_player2 import mmo_comlink as comlink


@pytest.fixture
def crew():
    host = Mock(spec=['_party_of', '_latest_clients', 'send_remote_menu', '_handle_party_command'])
    guest = dict(id=7, name='Aria', address='session', welcomed=True, guest=dict(id=59, name='Aria'))
    party = dict(id=3, leader='Jun', members=['Jun', 'Aria'])
    host._party_of.return_value = party
    host._latest_clients.return_value = [deepcopy(guest)]
    comlink.open_social_menu(host, 7, 'Aria', guest)
    host.send_remote_menu.call_args.args[2][0]()
    return host, party, guest


def test_leave_with_live_clients(crew):
    host, _, guest = crew
    cid, page, actions = host.send_remote_menu.call_args.args
    assert cid == 7 and 'Leave Strike Party' in page['rows'][1] and 'Back' in page['rows'][0]
    assert 'Jun' in page['text']
    actions[1]()
    host._handle_party_command.assert_called_once_with('Aria', guest, 'leave', [guest])


@pytest.mark.parametrize('change', ['disconnect', 'rejoin', 'connection', 'replace', 'membership', 'leader', 'numeric'])
def test_stale_actions_are_refused(crew, change):
    host, party, guest = crew
    back, action = host.send_remote_menu.call_args.args[2]
    if change == 'disconnect':
        host._latest_clients.return_value = []
    elif change == 'rejoin':
        guest['guest']['id'] += 1
        host._latest_clients.return_value = [guest]
    elif change == 'connection':
        host._latest_clients.return_value[0]['name'] = 'Replacement'
    elif change == 'replace':
        host._party_of.return_value = deepcopy(party)
    elif change == 'membership':
        party['members'].append('Guest')
    elif change == 'leader':
        party['leader'] = 'Aria'
    else:
        host._latest_clients.return_value.append(dict(id=8, name='7', guest=dict(name='7', id=60)))
    assert not back()
    assert not action()
    host._handle_party_command.assert_not_called()


def test_solo_create_stays_available(crew):
    host, _, guest = crew
    host._handle_party_command.reset_mock()
    host._party_of.return_value = None
    comlink.open_social_menu(host, 7, 'Aria', guest)
    cid, page, actions = host.send_remote_menu.call_args.args
    assert 'Form' in page['rows'][0] and len(actions) == 5
    actions[0]()
    host._handle_party_command.assert_called_once_with('Aria', guest, 'create', [guest])


def test_old_input_batch_cannot_activate_the_new_leave_row():
    import time
    from kotor_player2.mmo_chat.dispatch import ChatDispatchMixin
    from kotor_player2.mmo_server.menu_actions import _BoundMenuActions

    daemon = ChatDispatchMixin()
    daemon._active_guest_names = set()
    leave = Mock()
    net = dict(clients=[dict(id=7, name='Aria', guest=dict(id=77, name='Aria'))])

    def open_menu():
        daemon._pending_menus[7] = _BoundMenuActions([Mock(), leave], cid=7, player_name='Aria',
                                                    created_at=time.monotonic(), menu_kind='strike_party')

    daemon._pending_menus = {7: [open_menu]}
    first = [dict(sender=7, text='!_menu 0', time=1), dict(sender=7, text='!_menu 1', time=2)]
    daemon._process_chat_and_clicks(net, chat_events=first)
    leave.assert_not_called()
    daemon._pending_menus[7].created_at -= .01
    daemon._process_chat_and_clicks(net, chat_events=first + [dict(sender=7, text='!_menu 1', time=3)])
    leave.assert_called_once()


@pytest.fixture
def relay(tmp_path, monkeypatch):
    from collections import OrderedDict
    from types import SimpleNamespace

    from kotor_player2 import network_access, sandbox_server
    from kotor_player2.sandbox_cluster import SandboxClusterCoordinator
    from kotor_player2.mmo_server import group_chat
    from test_mmo_economy_and_comlink import _EconomyFakeHost

    monkeypatch.setattr(network_access, 'detect_lan_ipv4', lambda: '127.0.0.1')
    shards = {}
    cluster = SimpleNamespace(shards=shards, _incomplete_roster=False, _chat_seen_seqs=OrderedDict())
    try:
        for zone, name in [('tar_m02aa', 'Aria'), ('manm26aa', 'Kira')]:
            host = _EconomyFakeHost()
            host.register_player(name, 7, credits=20)
            cfg = sandbox_server.SandboxServerConfig(zone_id=zone, bot_count=0).clean()
            daemon = sandbox_server.SandboxServerDaemon(tmp_path, host, tmp_path/'world', cfg)
            shards[zone] = dict(daemon=daemon, host=host, last_clients=host.clients)
            row = daemon._ensure_player(name)
            row.update(party_id=3, xp_granted=11)
            daemon._save_players(names=[name])
            daemon._supports_poll_events = True
            daemon._party_chat_ids = group_chat.capability({})  # Simulated legacy event poll.
            daemon.consume_relay_messages = Mock(return_value=[])
        src, dst = [s['daemon'] for s in shards.values()]

        def send():
            src.consume_relay_messages.return_value = [dict(seq=1, channel='party', name='Aria', text='Hi')]
            SandboxClusterCoordinator._relay_cross_shard_chat(cluster)
            return [cmd for cmd in host.commands if cmd.startswith('coopsandbox chat_inject')]

        yield cluster, src, dst, send
    finally:
        for shard in shards.values():
            shard['daemon'].cluster_store.close()


def test_party_message_keeps_both_live_profiles_through_checkpoint(relay):
    _, src, dst, send = relay
    pair = [(src, 'Aria'), (dst, 'Kira')]
    rows = []
    for daemon, name in pair:
        row = daemon.players[name]
        row.update(xp_granted=85, party_id=9)
        daemon._dirty_players.add(name)
        rows.append(row)
    assert send() == ['coopsandbox chat_inject party 0 QXJpYQ== SGk= Kira']
    for (daemon, name), row in zip(pair, rows):
        assert daemon.players[name] is row and row['xp_granted'] == 85 and row['party_id'] == 9
        assert name in daemon._dirty_players
        assert daemon.cluster_store.load_player(name)['xp_granted'] == 11
        daemon._save_players()
    for daemon, _ in pair:
        daemon.cluster_store.close()
    for _, name in pair:
        saved = src.cluster_store.load_player(name)
        assert saved['xp_granted'] == 85 and saved['party_id'] == 9


@pytest.mark.parametrize('side', ['sender', 'receiver'])
@pytest.mark.parametrize('change', [
    'no-store', 'bad-name', 'bad-id', 'corrupt', 'offline', 'new-leave',
    'left', 'missing', 'deleted', 'conflict', 'held', 'incomplete', 'refresh', 'uncached', 'clean', 'live',
])
def test_party_lookup_never_enrolls_or_refreshes_a_character(relay, side, change, monkeypatch):
    cluster, src, dst, send = relay
    d, name = (src, 'Aria') if side == 'sender' else (dst, 'Kira')
    row = d.players[name]
    if change == 'left':
        row['party_id'] = 0
    elif change == 'bad-name':
        d.cluster_store.save_players({name: dict(row, name='Other')})
    elif change == 'bad-id':
        row['party_id'] = 3.5
    elif change == 'corrupt':
        with d.cluster_store.transaction() as db:
            db.execute("UPDATE players SET profile_json='?' WHERE name=?", (name,))
    elif change == 'offline':
        monkeypatch.setattr(d.cluster_store, 'load_player', Mock(side_effect=OSError))
    elif change == 'no-store':
        monkeypatch.setattr(d, 'cluster_store', None)
    elif change == 'new-leave':
        d.cluster_store.save_players({name: dict(row, party_id=0)})
    elif change in ('deleted', 'missing'):
        with d.cluster_store.transaction() as db:
            db.execute('DELETE FROM players WHERE name=?', (name,))
    elif change in ('conflict', 'clean'):
        d.cluster_store.save_players({name: dict(row, xp_granted=60)})
        if change == 'conflict':
            row['xp_granted'] = 85
    elif change == 'held':
        d._held_profiles.add(name.casefold())
    elif change == 'incomplete':
        cluster._incomplete_roster = True
    elif change == 'refresh':
        d._weekly_refresh_required.add(name)
    elif change == 'live':
        row['party_id'] = 0
        d.parties[3] = dict(id=3, members=[name])
    if change in ('missing', 'uncached'):
        d.players.pop(name)
        d._profile_versions.pop(name)
        d._dirty_players.discard(name)
    state = (d.players, d._profile_versions, d._dirty_players, d._weekly_refresh_required, d._held_profiles)
    before = deepcopy(state)
    delivered = send()
    if change == 'no-store':
        monkeypatch.undo()
    assert state == before
    assert bool(delivered) == (change in ('uncached', 'clean', 'live'))
