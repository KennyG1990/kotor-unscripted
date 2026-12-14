"""A level earned on an ordinary tick must survive before the periodic save."""
from unittest.mock import Mock
import http.client

import pytest

from kotor_player2.cluster_store import ClusterStore
from kotor_player2 import network_access
from kotor_player2.mmo_server import level_checkpoint
import test_server_checkpoint
import test_travel_handoff
from test_vault_names import joined

standalone = test_server_checkpoint.standalone
route = test_travel_handoff.route


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def refuse(*args, **kwargs):
        pytest.fail('Unexpected HTTP request in offline checkpoint test')

    monkeypatch.setattr(network_access, 'detect_lan_ipv4', lambda: '127.0.0.1')
    monkeypatch.setattr(http.client.HTTPConnection, 'request', refuse)


@pytest.fixture
def clock(monkeypatch):
    timer = Mock()
    timer.monotonic.return_value = 1000.0
    monkeypatch.setattr(level_checkpoint, 'time', timer)
    return timer.monotonic


def start(d, key='Hero'):
    d.initialize_world()
    row = joined(1, 'Hero', 7, key)
    d.host.clients = [row]
    d.host.vault_store[key] = dict(name=key, token='111', b64='T0xE')
    d.step()
    assert d.cluster_store.load_vault_record('Hero') == (key, '111', 'T0xE')
    d.host.vault_store[key]['b64'] = 'TkVX'
    return row


@pytest.mark.parametrize('stop', [True, False])
@pytest.mark.parametrize('key', ['Hero', 'Link'])
def test_immediate_exit(standalone, key, stop):
    d = standalone
    row = start(d, key)
    sync = d._last_vault_sync
    row['guest']['level'] = 8
    d.step()
    assert d._last_vault_sync == sync
    if not stop:
        d.host.clients = []
        d.step()
        assert 'Hero' not in d.players
    assert d.shutdown().saved == 0
    with ClusterStore(d.server_dir) as disk:
        assert disk.load_player('Hero')['last_level'] == 8
        assert disk.load_vault_record('Hero') == (key, '111', 'TkVX')
        if key != 'Hero':
            assert disk.load_player(key) is None


def test_cluster_effective_level_and_no_unrelated_write(route):
    cluster, src, ship, row = route
    src.host.clients.append(joined(8, 'Other', 4))
    cluster.step_all()
    src._ensure_player('Other', mark_dirty=True)['bank_credits'] = 300
    src.host.vault_store['Aria']['b64'] = 'TkVX'
    row['guest']['classes'] = [{'level': 3}, {'level': 2}]
    cluster.step_all()
    assert not cluster.recent_errors
    assert cluster.shutdown().saved == 0
    with ClusterStore(cluster.state_dir) as disk:
        assert disk.load_player('Aria')['last_level'] == 5
        assert disk.load_player_vault('Aria')[1] == 'TkVX'
        assert disk.load_player('Other')['bank_credits'] != 300


def test_no_new_export_or_write_for_stable_level(standalone, monkeypatch):
    d = standalone
    row = start(d)
    count = d.cluster_store.hot_player_writes
    op = Mock(wraps=d._sandbox_op)
    monkeypatch.setattr(d, '_sandbox_op', op)
    d.step()
    assert d.cluster_store.hot_player_writes == count
    row['guest']['level'] = 8
    d.step()
    d.step()
    assert d.cluster_store.hot_player_writes == count + 1
    assert [c.args for c in op.call_args_list if c.args[0] == 'vault_export'] == [('vault_export', 'Hero')]


@pytest.mark.parametrize('fault', ['profile', 'vault', 'token', 'session', 'changed_level', 'missing',
                                   'padded_name', 'padded_key'])
def test_race_during_export_cannot_be_undone_by_bulk_save(standalone, monkeypatch, fault):
    d = standalone
    row = start(d)
    row['guest']['level'] = 8
    original = d._sandbox_op
    attempted = []

    def interfere(op, *args, **kwargs):
        result = original(op, *args, **kwargs)
        if op == 'vault_export' and args == ('Hero',):
            attempted.append(op)
            if fault == 'profile':
                newer = d.cluster_store.load_player('Hero')
                newer['bank_credits'] = 444
                d.cluster_store.save_players({'Hero': newer})
            elif fault == 'vault':
                d.cluster_store.save_player_vault('Hero', '111', 'RlJFU0g=')
            elif fault == 'token':
                result['players'][0]['token'] = '555'
            elif fault == 'padded_name':
                d.host.clients.append(joined(3, ' Hero ', 7, 'Second'))
            elif fault == 'padded_key':
                d.host.clients.append(joined(3, 'Third', 7, ' Hero '))
            elif fault == 'session':
                row['guest']['id'] += 1
            elif fault == 'changed_level':
                row['guest']['level'] = 9
            else:
                result['players'] = []
        return result

    monkeypatch.setattr(d, '_sandbox_op', interfere)
    d.host.clients.append(joined(2, 'Other', 3))
    d._last_vault_sync = 0
    d.step()
    assert attempted == ['vault_export']
    assert 'hero' in d._held_profiles
    assert d.players['Hero']['vault_b64'] == 'T0xE'
    saved = d.cluster_store.load_player('Hero')
    assert saved['last_level'] == 7
    if fault == 'profile':
        assert saved['bank_credits'] == 444
    assert d.cluster_store.load_player_vault('Hero')[1] == ('RlJFU0g=' if fault == 'vault' else 'T0xE')
    assert d.cluster_store.load_player('Other')['last_level'] == 3


def test_retry_only_after_backoff_and_outer_commit(standalone, monkeypatch, clock):
    d = standalone
    row = start(d)
    row['guest']['level'] = 8
    before = d._profile_versions.copy()
    original = d.cluster_store.save_players_unlocked
    failures = []

    def refused(records, **kwargs):
        result = original(records, **kwargs)
        if 'Hero' in records:
            failures.append(1)
            raise OSError('scratch fault')
        return result

    with monkeypatch.context() as patch:
        patch.setattr(d.cluster_store, 'save_players_unlocked', refused)
        d.step()
        d.step()
        assert failures == [1]
        assert d._profile_versions == before
        assert d.players['Hero']['vault_b64'] == 'T0xE'
        assert d.cluster_store.load_player('Hero')['last_level'] == 7
        assert d.cluster_store.load_player_vault('Hero')[1] == 'T0xE'
    clock.return_value += 1.1
    d.step()
    assert not d._held_profiles
    assert d.cluster_store.load_player('Hero')['last_level'] == 8
    assert d.cluster_store.load_player_vault('Hero')[1] == 'TkVX'


@pytest.mark.parametrize('release', [False, True])
def test_connection_with_spaces_and_release_from_duplicate(standalone, release):
    d = standalone
    row = start(d, 'Link Two')
    if release:
        d.host.clients.append(joined(3, 'Hero', 9, 'Else'))
        d.step()
        d.host.clients.pop()
    row['guest']['level'] = 8
    d.step()
    assert not d._held_profiles
    assert d.cluster_store.load_player('Hero')['last_level'] == 8
    assert d.cluster_store.load_vault_record('Hero') == ('Link Two', '111', 'TkVX')


def test_missing_creature_is_not_a_downgrade(standalone):
    d = standalone
    row = start(d)
    del row['guest']['level']
    d._last_vault_sync = 0
    d.step()
    assert d.players['Hero']['last_level'] == 7
    assert d.cluster_store.load_player('Hero')['last_level'] == 7
    row['guest']['level'] = 8
    d.step()
    assert d.cluster_store.load_player('Hero')['last_level'] == 8


@pytest.mark.parametrize('dirty', [True, False])
def test_new_escrow_without_artificial_flush(standalone, dirty):
    d = standalone
    row = start(d)
    if dirty:
        d._ensure_player('Hero', mark_dirty=True)['bank_credits'] = 333
    fresh = d.cluster_store.load_player('Hero')
    fresh['ship_fuel_escrow'] = 600
    d.cluster_store.save_players({'Hero': fresh})
    d._last_fleet_payroll_tick = 0
    row['guest']['level'] = 8
    d.step()
    saved = d.cluster_store.load_player('Hero')
    assert saved['ship_fuel_escrow'] == 600
    if dirty:
        assert d.players['Hero']['bank_credits'] == 333
        assert saved['bank_credits'] != 333
        assert d._held_profiles == {'hero'}
    else:
        assert not d._held_profiles
        assert saved['last_level'] == 8


@pytest.mark.parametrize('same_owner', [True, False])
def test_new_session_after_missed_export(standalone, same_owner, clock):
    d = standalone
    row = start(d)
    row['guest']['level'] = 8
    d.host.vault_store['Hero']['b64'] = ''
    d.step()
    assert d._held_profiles == {'hero'}
    d.host.vault_store['Hero'].update(token='111' if same_owner else '222', b64='UkVKT0lO')
    d.host.clients = [joined(2, 'Hero', 9)]
    clock.return_value += 1.1
    d.step()
    assert bool(d._held_profiles) != same_owner
    assert d.cluster_store.load_player('Hero')['last_level'] == (9 if same_owner else 7)
    assert d.cluster_store.load_player_vault('Hero')[1] == ('UkVKT0lO' if same_owner else 'T0xE')


def test_split_name_guest_admitted_and_checkpointed_beside_numeric_bystander(standalone):
    from kotor_player2 import sandbox_server
    from kotor_player2.mmo_server import transit

    d = standalone
    d.initialize_world()
    dax = joined(1, 'Dax', 7, '2')
    bryn = joined(2, 'Bryn', 7, 'PilotB')
    d.host.clients = [dax, bryn]
    d.host.vault_store = {
        '2': dict(name='2', token='101', b64='REFY'),
        'PilotB': dict(name='PilotB', token='202', b64='QlJZTg=='),
    }
    d.step()
    assert not d._held_profiles
    assert transit.matches_roster(bryn, d.host.clients) is False
    assert transit.matches_roster(bryn, d.host.clients, numeric_guard=False) is True

    bryn['guest']['level'] = 8
    d.host.vault_store['PilotB']['b64'] = 'TElWRQ=='
    d.step()
    assert not d._held_profiles
    assert d.cluster_store.load_player('Bryn')['last_level'] == 8
    assert d.cluster_store.load_vault_record('Bryn') == ('PilotB', '202', 'TElWRQ==')

    dest = sandbox_server.SandboxServerDaemon(
        d.root,
        test_server_checkpoint.FakeDedicatedHost(module='tar_m03aa'),
        d.server_dir,
        sandbox_server.SandboxServerConfig(zone_id='tar_m03aa', port=d.config.port + 1, bot_count=0),
        cluster_store=d.cluster_store,
        shared_players_lock=d.cluster_store.lock,
    )
    dest.initialize_world()
    dest.host.clients = [dict(id=1, name='2', guest=dict(id=101, name='Dax', level=7))]
    dest.host.vault_store = {'2': dict(name='2', token='101', b64='REFY')}
    dest.step()
    dest.host.clients.append(dict(id=2, name='PilotB', guest=dict(id=202, name='Bryn', level=8)))
    dest.host.vault_store['PilotB'] = dict(name='PilotB', token='202', b64='TElWRQ==')
    dest.step()
    assert not dest._held_profiles
    assert 'Bryn' in dest._active_guest_names


@pytest.mark.parametrize('fault', ['dup_id', 'dup_conn', 'padded_conn', 'dup_char', 'padded_char'])
def test_duplicate_or_padded_bystander_still_blocks_admission_and_checkpoint(standalone, fault):
    from kotor_player2.mmo_server import admission

    d = standalone
    row = start(d, 'PilotB')
    d.cluster_store.save_players({'Other': {'name': 'Other', 'credits': 1}})
    extra = {
        'dup_id': joined(1, 'Dax', 7, 'Other'),
        'dup_conn': joined(3, 'Dax', 7, 'pilotb'),
        'padded_conn': joined(3, 'Dax', 7, ' PilotB '),
        'dup_char': joined(3, 'hero', 7, 'Other'),
        'padded_char': joined(3, ' Hero ', 7, 'Other'),
    }[fault]
    row['guest']['level'] = 8
    d.host.clients = [row, extra]
    accepted = admission.select(d, d.host.clients)
    assert row not in accepted
    assert 'hero' in d._held_profiles
    assert d.cluster_store.load_player('Hero')['last_level'] == 7
