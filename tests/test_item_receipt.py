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


@pytest.mark.parametrize('fault', ['empty', 'denied', 'wrong_owner', 'wrong_xp', 'wrong_credits',
                                   'float', 'mixed', 'lost', 'expired_guest', 'unreadable'])
def test_reward_needs_exact_live_balances(world, monkeypatch, fault):
    cluster, daemon, entry = world
    entry['guest'].update(xp=500, credits=125)
    player = daemon._ensure_player('PrivateGuest')
    snapshot = (player['xp_granted'], player['credits_granted'], player.get('server_credits'))
    response = dict(ok=True, guest='PrivateGuest', xp=600, credits=175, items=[], skipped=[])
    if fault == 'denied':
        response['ok'] = False
    elif fault == 'wrong_owner':
        response['guest'] = 'Other'
    elif fault == 'wrong_xp':
        response['xp'] = 100
    elif fault == 'wrong_credits':
        response['credits'] += 1
    elif fault == 'float':
        response['xp'] = 600.0
    elif fault == 'mixed':
        response['items'] = [ITEM]
    elif fault == 'unreadable':
        del entry['guest']['xp']
    send = Mock(return_value=dict(ok=True, output=[] if fault == 'empty' else [json.dumps(response)]))
    if fault == 'lost':
        send.side_effect = RuntimeError('private error')
    if fault == 'expired_guest':
        daemon.host.clients = [dict(id=7, guest=dict(entry['guest'], id=200))]
    monkeypatch.setattr(daemon.config, 'xp_multiplier', 1)
    monkeypatch.setattr(daemon.config, 'credit_multiplier', 1)
    with monkeypatch.context() as scope:
        scope.setattr(daemon.host, 'cmd', send)
        assert daemon._grant_xp_and_credits(entry, 100, 50) == 0
    assert send.call_count == (0 if fault in ('expired_guest', 'unreadable') else 1)
    assert (player['xp_granted'], player['credits_granted'], player.get('server_credits')) == snapshot
    assert len(cluster.recent_errors) == 1 and cluster.recent_errors[0]['source'] == 'reward.grant'
    assert 'private' not in str((cluster.recent_errors, daemon.last_give_error)).lower()


def test_reward_counts_only_room_under_each_limit(world, monkeypatch):
    cluster, daemon, entry = world
    entry['guest'].update(xp=2147483640, credits=9999997)
    player = daemon._ensure_player('PrivateGuest')
    assert daemon._grant_xp_and_credits(entry, 100, 50) == 7
    assert daemon._grant_xp_and_credits(entry, 100, 50) == 0
    grants = [s for s in daemon.host.commands if s.startswith('coopsandbox grant ')]
    assert grants == ['coopsandbox grant 7 7 3 -']
    assert (player['xp_granted'], player['credits_granted'], player['server_credits']) == (7, 3, 10000000)
    assert not cluster.recent_errors


@pytest.mark.parametrize('denied', [True, False])
def test_bounty_retains_clear_and_reports_only_confirmed_reward(world, monkeypatch, denied):
    cluster, daemon, entry = world
    entry['guest'].update(xp=500, credits=125)
    monkeypatch.setattr(daemon.config, 'xp_multiplier', 2)
    monkeypatch.setattr(daemon.config, 'credit_multiplier', 0.5)
    player = daemon._ensure_player('PrivateGuest')
    player['active_quest'] = dict(kills=3, target=3, title='A trial')
    monkeypatch.setattr(daemon, '_say', Mock())
    with monkeypatch.context() as scope:
        if denied:
            scope.setattr(daemon.host, 'cmd', Mock(return_value=dict(ok=True, output=[])))
        assert daemon._assign_or_turn_in_bounty(entry)['completed']
    assert player['active_quest'] is None and player['quests_completed'] == 1
    notice = daemon._say.call_args.args[0]
    if denied:
        assert 'unconfirmed' in notice and '1300' not in notice and '300 cr' not in notice
        assert player['xp_granted'] == player['credits_granted'] == 0
    else:
        assert '1300 XP' in notice and '150 cr' in notice
        assert (player['xp_granted'], player['credits_granted']) == (1300, 150)
        assert not cluster.recent_errors


@pytest.mark.parametrize('bad', [False, True])
def test_legacy_counters_are_checked_before_payment(world, bad):
    cluster, daemon, entry = world
    entry['guest'].update(xp=1000, credits=250)
    player = daemon._ensure_player('PrivateGuest')
    del player['credits_granted']
    if bad:
        player['xp_granted'] = 'invalid'
    before = len(daemon.host.commands)
    received = daemon._grant_xp_and_credits(entry, 10, 0)
    grants = [s for s in daemon.host.commands[before:] if s.startswith('coopsandbox grant ')]
    if bad:
        assert not grants and not received and len(cluster.recent_errors) == 1
        assert entry['guest']['xp'] == 1000
    else:
        assert len(grants) == 1 and received == 10 and not cluster.recent_errors
        assert (player['xp_granted'], player['credits_granted']) == (10, 0)


def _invasion(daemon):
    daemon.event_mgr.active_event = dict(event_id='abc', stage='chest', chest_id=108,
                                        chest_expires_at=100, claimed=set(), participants={'PrivateGuest'})
    return daemon.event_mgr.active_event


@pytest.mark.parametrize('fault', ['expired', 'time', 'reused', 'actor', 'chest', 'connection'])
def test_cache_requires_current_interaction_and_deadline(world, fault):
    cluster, daemon, entry = world
    entry['guest'].update(xp=1000, credits=360)
    event = _invasion(daemon)
    click = dict(clientId=7, actorId=100, targetId=108, role='event_chest_abc', player='PrivateGuest')
    now = 50
    if fault == 'expired':
        now = 100
    elif fault == 'time':
        now = float('nan')
    elif fault == 'reused':
        click['clientId'] = 9
    elif fault == 'actor':
        click['actorId'] = 302
    elif fault == 'chest':
        click['targetId'] = 209
    else:
        entry['name'] = 'Account'
    daemon._poll_interactions([entry], {}, now, polled_events=[click])
    assert not event['claimed'] and entry['guest']['credits'] == 360
    assert not any(s.startswith('coopsandbox grant ') for s in daemon.host.commands)


@pytest.mark.parametrize('kind', ['weekly', 'cache'])
@pytest.mark.parametrize('outcome', ['paid', 'denied', 'stale', 'capped', 'changed_connection'])
def test_reward_claim_uses_fresh_session_and_direct_totals(world, monkeypatch, kind, outcome):
    from kotor_player2 import mmo_comlink
    cluster, daemon, entry = world
    entry['name'] = 'Account'
    name = entry['guest']['name']
    entry['guest'].update(xp=1000, credits=9999999 if outcome == 'capped' else 360)
    initial = entry['guest']['credits']
    monkeypatch.setattr(daemon.config, 'credit_multiplier', 2)
    monkeypatch.setattr(daemon.config, 'xp_multiplier', 1)
    monkeypatch.setattr(daemon, '_say', Mock())
    original = daemon.host.cmd
    grants = []
    def observe(command):
        if command.startswith('coopsandbox grant '):
            grants.append(command)
            if outcome == 'denied':
                return dict(ok=True, output=[])
        return original(command)
    monkeypatch.setattr(daemon.host, 'cmd', observe)
    menus = []
    if kind == 'weekly':
        manager = daemon.bounty_mgr
        manager.record_progress(daemon, name, 'cull', 20)
        daemon._save_players()
        monkeypatch.setattr(daemon, 'send_remote_menu', lambda cid, spec, actions: menus.append(actions) or True)
        mmo_comlink.open_bounties_and_titles_menu(daemon, 7, name, entry)
        callback = menus[0][0]
        def claim():
            callback()
    else:
        event = _invasion(daemon)
        click = dict(clientId=7, actorId=100, targetId=108, role='event_chest_abc', player='Account')
        def claim():
            daemon._poll_interactions([entry], {}, 10, polled_events=[click])
    if outcome == 'stale':
        entry['guest']['id'] = 102
    if outcome == 'changed_connection':
        daemon.host.clients = [dict(entry, name='DifferentAccount')]
    claim()
    if outcome in ('stale', 'changed_connection'):
        assert not grants
        if kind == 'weekly':
            assert len(menus) == 1
            assert not daemon._ensure_player(name)['weekly_bounties']['claimed']
        else:
            assert not event['claimed']
        return
    assert len(grants) == 1
    messages = [text for who, text in daemon.host.direct_messages if who == '7']
    assert messages and not daemon._say.called
    if outcome == 'denied':
        assert 'unconfirmed' in messages[-1] and entry['guest']['credits'] == initial
        assert len(cluster.recent_errors) == 1
    else:
        delta = entry['guest']['credits'] - initial
        assert delta > 0 and f'+{delta} cr' in messages[-1]
        if outcome == 'capped':
            assert delta == 1 and 'limit reached' in messages[-1]
    claim()
    assert len(grants) == 1
