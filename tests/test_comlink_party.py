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
