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


@pytest.mark.parametrize('change', ['disconnect', 'rejoin', 'replace', 'membership', 'leader', 'numeric'])
def test_stale_actions_are_refused(crew, change):
    host, party, guest = crew
    back, action = host.send_remote_menu.call_args.args[2]
    if change == 'disconnect':
        host._latest_clients.return_value = []
    elif change == 'rejoin':
        guest['guest']['id'] += 1
        host._latest_clients.return_value = [guest]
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
