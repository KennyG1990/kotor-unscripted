"""STAB-6. A grant command can succeed while skipping the requested item."""
import json
from unittest.mock import Mock

import pytest

from kotor_player2.sandbox_cluster import SandboxClusterCoordinator
from test_sandbox_server import FakeDedicatedHost, _make_fake_mod_root, sbx_srv

ITEM = 'g_i_medeqpmnt01'


@pytest.fixture
def world(tmp_path):
    root = _make_fake_mod_root(tmp_path / 'mod')
    host = FakeDedicatedHost()
    guest = dict(id=7, guest=dict(id=100, name='PrivateGuest', level=5))
    host.clients = [guest]

    def spawn(config, folder):
        return dict(host=host, proc=None, runtime_dir=folder, control_port=0)

    config = sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', bot_count=0, single_port_mux=False).clean()
    cluster = SandboxClusterCoordinator(root, tmp_path / 'state', config, shard_spawner=spawn, loopback_only=True)
    try:
        daemon = cluster.boot_gateway()['daemon']
        yield cluster, daemon, guest
    finally:
        cluster.shutdown()


def reply(items, skipped=(), *, ok=True, transport=True):
    body = dict(ok=ok, guest='PrivateGuest', items=items, skipped=skipped, xp=0, credits=0)
    return dict(ok=transport, output=[json.dumps(body)])


@pytest.mark.parametrize('response', [
    None, {}, dict(ok=True, output=[]), dict(ok=True, output=['bad']),
    reply([], [ITEM]), reply([]), reply(['different']), reply([ITEM, ITEM]),
    reply([ITEM], [ITEM]), reply([ITEM], ok=False), reply([ITEM], transport=False),
    reply(ITEM), reply([ITEM], None), TimeoutError('private exception'),
])
def test_item_rejection_is_visible_once(world, monkeypatch, response):
    cluster, daemon, guest = world
    send = Mock(side_effect=[response])
    with monkeypatch.context() as scope:
        scope.setattr(daemon.host, 'cmd', send)
        assert not daemon._give_item_to_guest(guest['id'], ITEM)
    assert send.call_count == 1
    assert len(cluster.recent_errors) == 1
    record = cluster.recent_errors[0]
    assert record['source'] == 'loot.grant'
    assert 'private' not in str((record, daemon.last_give_error)).lower()
    assert ITEM not in str(record)
    assert daemon._give_item_to_guest(guest['id'], ITEM)
    assert len(cluster.recent_errors) == 1


def test_quest_drop_survives_skip_then_advances_once(world, monkeypatch):
    cluster, daemon, guest = world
    meta = dict(drop_tpl=ITEM, drop_label='Medpac')
    quest = dict(qid='trial', stages=[dict(kind='loot_pickup', meta=meta)])
    daemon._ensure_player('PrivateGuest')['active_dynamic_quests'] = [quest]
    event = dict(clientId=7, player='PrivateGuest', role='dq_drop_trial', targetId=103)
    monkeypatch.setattr(daemon, '_say', Mock())
    monkeypatch.setattr(daemon, '_advance_dynamic_quest_stage', Mock())
    with monkeypatch.context() as scope:
        scope.setattr(daemon.host, 'cmd', Mock(return_value=reply([], [ITEM])))
        daemon._poll_interactions([guest], {}, 10, polled_events=[event])
        assert not meta.get('drop_claimed') and len(cluster.recent_errors) == 1
        assert 'inventory full' not in str(daemon._say.call_args).lower()
        daemon._advance_dynamic_quest_stage.assert_not_called()
        assert daemon.host.cmd.call_count == 1
    daemon._poll_interactions([guest], {}, 11, polled_events=[event, event])
    assert meta['drop_claimed']
    daemon._advance_dynamic_quest_stage.assert_called_once()
    assert sum('remove_object 103' in line for line in daemon.host.commands) == 1


def test_mob_drop_counters_follow_item_receipts(world, monkeypatch):
    cluster, daemon, guest = world
    monkeypatch.setattr(daemon, '_say', Mock())
    monkeypatch.setattr(daemon, '_leads_on_kill', Mock())
    monkeypatch.setattr(daemon.rng, 'choice', lambda table: (ITEM, 'Medpac'))
    camp = dict(name='Test')
    mob = dict(xp=0, credits=0)
    player = daemon._ensure_player('PrivateGuest')
    with monkeypatch.context() as scope:
        scope.setattr(daemon.host, 'cmd', Mock(return_value=reply([], [ITEM])))
        daemon._on_mob_killed(camp, mob, [guest], [guest])
        assert not player.get('drops_received') and not daemon.mob_drops_granted
        assert '[LOOT]' not in str(daemon._say.call_args_list)
        assert len(cluster.recent_errors) == 1
    daemon._on_mob_killed(camp, mob, [guest], [guest])
    assert player['drops_received'] == daemon.mob_drops_granted == 1
    assert '[LOOT]' in str(daemon._say.call_args_list)


@pytest.mark.parametrize('fault', ['numeric', 'missing', 'wrong_guest', 'timeout'])
def test_pickup_does_not_reward_another_player_or_replay(world, monkeypatch, fault):
    cluster, daemon, guest = world
    meta = dict(drop_tpl=ITEM)
    quest = dict(qid='trial', stages=[dict(kind='loot_pickup', meta=meta)])
    clients = daemon.host.clients
    if fault == 'numeric':
        clients.append(dict(id=8, guest=dict(id=101, name='7')))
    if fault == 'missing':
        daemon._ensure_player('Absent')['active_dynamic_quests'] = [quest]
        daemon.dq_spawns['trial'] = dict(owner='Absent')
        monkeypatch.setattr(daemon, '_same_dq_party', lambda *args: True)
    else:
        daemon._ensure_player('PrivateGuest')['active_dynamic_quests'] = [quest]
    event = dict(clientId=7, player='PrivateGuest', role='dq_drop_trial', targetId=103)
    monkeypatch.setattr(daemon, '_say', Mock())
    monkeypatch.setattr(daemon, '_advance_dynamic_quest_stage', Mock())
    bad = reply([ITEM])
    bad['output'][0] = bad['output'][0].replace('PrivateGuest', 'OtherGuest')
    send = Mock(side_effect=[TimeoutError() if fault == 'timeout' else bad])
    with monkeypatch.context() as scope:
        scope.setattr(daemon.host, 'cmd', send)
        daemon._poll_interactions(clients, {}, 10, polled_events=[event, event])
    assert send.call_count == (0 if fault in ('numeric', 'missing') else 1)
    assert not meta.get('drop_claimed') and len(cluster.recent_errors) == 1
    daemon._advance_dynamic_quest_stage.assert_not_called()


@pytest.mark.parametrize('fault', ['split', 'collision', 'missing_id', 'joining'])
def test_connection_name_and_character_name_are_distinct(world, fault):
    cluster, daemon, guest = world
    guest['name'] = 'Account'
    if fault in ('collision', 'missing_id'):
        daemon.host.clients.append(dict(id=8, name='7', guest=dict(id=101, name='Other')))
        if fault == 'missing_id':
            daemon.host.clients.remove(guest)
    elif fault == 'joining':
        daemon.host.clients.append(dict(id=8, name=''))
    allowed = fault in ('split', 'joining')
    assert daemon._give_item_to_guest(7, ITEM, expected_name='PrivateGuest') is allowed
    assert len(cluster.recent_errors) == int(not allowed)
    assert sum(line == 'coopsandbox grant 7 0 0 ' + ITEM for line in daemon.host.commands) == int(allowed)


@pytest.mark.parametrize('missing_id', [7, 8])
def test_world_boss_announces_individual_gear_only(tmp_path, monkeypatch, missing_id):
    root = _make_fake_mod_root(tmp_path / 'mod')
    host = FakeDedicatedHost()
    host.clients.append(dict(id=8, name='Lyra', guest=dict(id=201, name='Lyra', level=5,
                            xp=10000, credits=200, hp=60, position=[13., 12., 0.])))
    config = sbx_srv.SandboxServerConfig(zone_id='danm14aa', bot_count=0, boss_force_ward=False).clean()
    daemon = sbx_srv.SandboxServerDaemon(root, host, tmp_path / 'srv', config, seed=7)
    try:
        daemon.initialize_world()
        daemon.step()
        news = Mock()
        monkeypatch.setattr(daemon, '_boss_news', news)
        send = host.cmd
        notes = []

        def skip_one(command):
            if command.startswith(f'coopsandbox grant {missing_id} 0 0 '):
                return reply([], [command.split()[-1]])
            if command.startswith('coopsandbox say_to ') and ' falls.' in command:
                notes.append(command)
            return send(command)

        monkeypatch.setattr(host, 'cmd', skip_one)
        host.boss_hp, host.boss_dead = 0, True
        daemon.step()
        assert daemon.boss_kills == 1 and len(notes) == 2
        for note in notes:
            missed = int(note.split()[2]) == missing_id
            assert ('unconfirmed' in note) == missed
            assert ('You received' in note) != missed
        admin = news.call_args.kwargs['admin_line']
        assert 'WORLD BOSS SLAIN' in admin and 'looted' not in admin
    finally:
        daemon.ai_router.shutdown(wait=True)
