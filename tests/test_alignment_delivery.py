"""Saved alignment survives arrival, later choices and guest replacement."""
import copy
import json
from unittest.mock import patch

import pytest

from kotor_player2 import network_access, sandbox_server
from kotor_player2.mmo_server import vaults
from test_sandbox_server import FakeDedicatedHost


class Host(FakeDedicatedHost):
    reply = None

    def state(self, command='netstatus'):
        # Native JSON snapshots cannot change when a command changes the actor.
        return copy.deepcopy(super().state(command))

    def cmd(self, command):
        if not command.startswith('coopsandbox set_alignment '):
            return super().cmd(command)
        self.commands.append(command)
        _, _, target, value = command.split()
        row = next((r for r in self.clients if r['name'] == target), None)
        if row is None:
            row = next(r for r in self.clients if r['id'] == int(target))
        if self.reply is not None:
            return self.reply
        row['guest']['alignment'] = int(value)
        body = dict(ok=True, player=row['name'], good_evil=int(value))
        return dict(ok=True, output=[json.dumps(body)])


def client(cid=7, name='Aria', value=50):
    return dict(id=cid, name=name, guest=dict(id=193 + cid, name=name, alignment=value, level=5,
                xp=10000, credits=100, hp=80, position=[1.0, 2.0, 0.0]))


@pytest.fixture
def daemon(tmp_path, monkeypatch):
    monkeypatch.setattr(network_access, 'detect_lan_ipv4', lambda: '127.0.0.1')
    host = Host(module='manm26aa')
    host.clients = [client()]
    cfg = sandbox_server.SandboxServerConfig(zone_id=host.module, bot_count=0, max_llm_calls_per_hour=0,
                                             council_enabled=False, council_max_llm_calls_per_hour=0).clean()
    d = sandbox_server.SandboxServerDaemon(tmp_path, host, tmp_path / 'world', cfg, seed=7)
    monkeypatch.setattr(d, 'sync_vault_snapshots', lambda **kw: None)
    try:
        yield d
    finally:
        d.shutdown()
        d.cluster_store.close()


def seed(d, value=85, name='Aria'):
    d._ensure_player(name).update(alignment=value, starter_kit_granted=True)
    d._save_players(names=[name])


def start(d, value=85):
    seed(d, value)
    d.initialize_world()
    d.step()


def disk(d, name='Aria'):
    return d.cluster_store.load_player(name)['alignment']


def sync(d, force=False):
    d._sync_guest_party_and_pvp(d.host.state()['clients'], 1.0, force=force)


@pytest.mark.parametrize('saved,choice', [(0, 50), (85, 50), (50, 0), (85, 15), (0, 85), (50, 50)])
def test_first_update_ignores_only_the_pre_write_sample(daemon, saved, choice):
    d = daemon
    start(d, saved)
    assert disk(d) == saved == d.host.clients[0]['guest']['alignment']
    d.host.clients[0]['guest']['alignment'] = choice
    d.step()
    assert disk(d) == choice
    assert d.host.commands.count(f'coopsandbox set_alignment 7 {saved}') == 1


def test_new_arrival_does_not_suppress_another_guests_choice(daemon):
    d = daemon
    start(d, 50)
    seed(d, 85, 'Bryn')
    d.host.clients[0]['guest']['alignment'] = 0
    d.host.clients.append(client(8, 'Bryn'))
    d.step()
    assert (disk(d), disk(d, 'Bryn')) == (0, 85)


@pytest.mark.parametrize('change', ['client', 'guest', 'address', 'generation', 'connection'])
def test_replacement_cannot_inherit_a_confirmation(daemon, change):
    d = daemon
    d.host.clients[0]['guest']['alignment'] = 85
    start(d)
    row = d.host.clients[0]
    if change == 'guest':
        row['guest']['id'] += 1
    else:
        row.update(dict(client=dict(id=8), address=dict(address='other'), generation=dict(generation=2),
                        connection=dict(name='Visitor'))[change])
    row['guest']['alignment'] = 50
    sync(d)
    assert disk(d) == 85
    if change == 'generation':
        assert 'Aria' not in d._synced_align
    else:
        assert row['guest']['alignment'] == 85


@pytest.mark.parametrize('reply', [
    dict(ok=True, output=[]),
    dict(ok=True, output=['invalid']),
    dict(ok=False, output=['{"ok":true,"player":"Aria","good_evil":85}']),
    dict(ok=True, output=['{"ok":false,"player":"Aria","good_evil":85}']),
    dict(ok=True, output=['{"ok":true,"player":"Bryn","good_evil":85}']),
    dict(ok=True, output=['{"ok":true,"player":"Aria","good_evil":true}']),
    dict(ok=True, output=['{"ok":true,"player":"Aria","good_evil":50}']),
])
def test_forced_update_with_bad_receipt_leaves_no_confirmation(daemon, reply):
    d = daemon
    d.host.clients[0]['guest']['alignment'] = 85
    start(d)
    d.host.reply = reply
    sync(d, force=True)
    d.host.clients[0]['guest']['alignment'] = 50
    sync(d)
    assert disk(d) == 85 and 'Aria' not in d._synced_align
    assert sum(event.startswith('[ALIGNMENT]') for event in d.events) == 1
    d.host.reply = None
    sync(d)
    assert d.host.clients[0]['guest']['alignment'] == 85
    assert d._synced_align['Aria'] == 85


def test_numeric_connection_never_receives_another_guests_alignment(daemon):
    d = daemon
    seed(d)
    d.host.clients.append(client(8, '7'))
    sync(d)
    assert not any(cmd.startswith('coopsandbox set_alignment 7 ') for cmd in d.host.commands)
    assert d.host.clients[1]['guest']['alignment'] == 50
    d.host.clients.pop()
    sync(d)
    assert d.host.clients[0]['guest']['alignment'] == 85


def test_failed_save_retries_before_confirming(daemon):
    d = daemon
    d.host.clients[0]['guest']['alignment'] = 85
    start(d)
    d.host.clients[0]['guest']['alignment'] = 0
    with patch.object(d, '_save_players', side_effect=OSError('synthetic')):
        d.step()
    assert 'aria' in d._held_profiles
    assert disk(d) == 85 and d._synced_align.get('Aria') != 0
    d.step()
    assert disk(d) == 0 == d._synced_align['Aria']


def test_conflict_keeps_local_choice_and_separate_newer_save(daemon):
    d = daemon
    d.host.clients[0]['guest']['alignment'] = 85
    start(d)
    newer = dict(d.cluster_store.load_player('Aria'), alignment=15)
    d.cluster_store.save_players({'Aria': newer})
    d.host.clients[0]['guest']['alignment'] = 0
    d.step()
    assert 'aria' in d._held_profiles
    with pytest.raises(vaults.OwnerConflict):
        sync(d)
    assert d._synced_align.get('Aria') != 0
    assert disk(d) == 15 and d.players['Aria']['alignment'] == 0


@pytest.mark.parametrize('action,expected', [('profile', 0), ('trial', 85), ('induct', 15), ('quest', 42)])
def test_profile_writers_require_a_receipt_before_accepting_new_observations(daemon, action, expected):
    d = daemon
    start(d, 50)
    d.host.reply = dict(ok=True, output=['{"ok":true}'])
    change(d, action)
    row = d.host.clients[0]
    assert disk(d) == expected
    assert 'Aria' not in d._synced_align
    d.host.reply = None
    sync(d)
    assert disk(d) == row['guest']['alignment'] == expected


def test_reused_guest_after_eviction_starts_without_confirmation(daemon):
    d = daemon
    seed(d)
    sync(d)
    assert d._synced_align['Aria'] == 85
    d._evict_player('Aria')
    d.host.clients[0]['guest']['alignment'] = 50
    sync(d)
    assert disk(d) == 85 == d.host.clients[0]['guest']['alignment']


def test_failed_adoption_followed_by_a_different_choice(daemon):
    d = daemon
    start(d)
    d.host.clients[0]['guest']['alignment'] = 0
    with patch.object(d, '_save_players', side_effect=OSError('synthetic')):
        d.step()
    assert 'aria' in d._held_profiles
    d.host.clients[0]['guest']['alignment'] = 50
    d.step()
    assert disk(d) == 50 == d.host.clients[0]['guest']['alignment']


@pytest.mark.parametrize('value', [False, 101, -1, '15', float('nan'), float('inf')])
def test_bad_alignment_sample_does_not_change_the_saved_character(daemon, value):
    d = daemon
    seed(d)
    sync(d)
    d.host.clients[0]['guest']['alignment'] = value
    sync(d)
    assert disk(d) == d._synced_align['Aria'] == 85


def test_saved_arrival_in_fresh_process(daemon):
    import subprocess
    import sys

    d = daemon
    start(d, 0)
    assert d.shutdown().code == 0
    read = """import sys
from kotor_player2.cluster_store import ClusterStore
with ClusterStore(sys.argv[1]) as store:
    print(store.load_player('Aria')['alignment'])
"""
    data = subprocess.check_output([sys.executable, '-c', read, str(d.server_dir)], timeout=30)
    assert int(data) == 0


def test_disconnect_during_a_failed_save_retains_progress(daemon):
    d = daemon
    start(d)
    d.host.clients[0]['guest']['alignment'] = 0
    with patch.object(d, '_save_players', side_effect=OSError('synthetic')):
        d.step()
    assert 'aria' in d._held_profiles
    d.host.clients.clear()
    d.step()
    assert disk(d) == 0


def test_repeated_failure_before_disconnect_keeps_the_only_copy(daemon):
    d = daemon
    start(d)
    d.host.clients[0]['guest']['alignment'] = 0
    with patch.object(d, '_save_players', side_effect=OSError('synthetic')):
        d.step()
    d.host.clients.clear()
    with patch.object(d.cluster_store, 'save_players_unlocked', side_effect=OSError('synthetic')):
        d.step()
    assert disk(d) == 85
    assert d.players['Aria']['alignment'] == 0
    assert 'Aria' in d._active_guest_names
    d.step()
    assert disk(d) == 0
    assert 'Aria' not in d.players


def test_newer_disk_value_survives_disconnect_retry(daemon):
    d = daemon
    start(d)
    d.host.clients[0]['guest']['alignment'] = 0
    with patch.object(d, '_save_players', side_effect=OSError('synthetic')):
        d.step()
    assert 'aria' in d._held_profiles
    newer = dict(d.cluster_store.load_player('Aria'), alignment=15)
    d.cluster_store.save_players({'Aria': newer})
    d.host.clients.clear()
    d.step()
    assert disk(d) == 15
    assert d.players['Aria']['alignment'] == 0
    assert 'aria' in d._held_profiles


def choice(d, value):
    d.host.clients[0]['guest']['alignment'] = value


def test_stop_after_refused_save_preserves_private_copy(daemon):
    d = daemon
    start(d)
    choice(d, 0)
    with patch.object(d, '_save_players', side_effect=OSError('synthetic')):
        d.step()
    assert d.shutdown().code == 3
    path, = d.server_dir.glob('held-progress-*/*.json')
    assert json.loads(path.read_text(encoding='utf8'))['profile']['alignment'] == 0
    assert disk(d) == 85


def test_one_failed_save_does_not_discard_another_players_choice(daemon):
    d = daemon
    d.host.clients.append(client(8, 'Bryn'))
    seed(d, 50, 'Bryn')
    start(d)
    choice(d, 0)
    d.host.clients[1]['guest']['alignment'] = 15
    save = d._save_players

    def save_other(names=None, **kw):
        if names == ['Aria']:
            raise OSError('synthetic')
        return save(names=names, **kw)

    with patch.object(d, '_save_players', side_effect=save_other):
        d.step()
    assert disk(d, 'Bryn') == 15 and disk(d) == 85
    assert d.players['Aria']['alignment'] == 0
    d.host.clients.pop()
    d.step()
    assert disk(d, 'Bryn') == 15 and disk(d) == 0


def test_weekly_retry_can_run_before_adoption(daemon):
    d = daemon
    start(d)
    choice(d, 0)
    d._weekly_refresh_required.add('Aria')
    with patch.object(d, '_poll_interactions') as actions:
        d.step()
    assert actions.call_count == 1
    assert disk(d) == d.players['Aria']['alignment'] == 85
    d._weekly_refresh_required.clear()
    d.step()
    assert disk(d) == 0


def change(d, action):
    from kotor_player2 import factions

    row = d.host.clients[0]
    if action == 'profile':
        d._handle_align_command('Aria', row, '0')
    elif action == 'trial':
        d._complete_trial(row, dict(side='jedi'))
    elif action == 'induct':
        d._complete_faction_induction(row, factions.FACTION_BY_ID['sith_academy'], d.players['Aria'])
    else:
        d._complete_dynamic_quest('Aria', row, dict(title='Test'), resolution='false_accuse')


@pytest.mark.parametrize('action,expected', [('profile', 0), ('trial', 85), ('induct', 15), ('quest', 42)])
def test_failed_direct_writer_keeps_the_choice_for_review(daemon, action, expected):
    d = daemon
    start(d, 50)
    save = d._save_players

    def refuse(*args, **kwargs):
        if d.players['Aria']['alignment'] == expected:
            raise OSError('synthetic')
        return save(*args, **kwargs)

    with patch.object(d, '_save_players', side_effect=refuse), pytest.raises(OSError):
        change(d, action)
    assert disk(d) == 50
    assert d.shutdown().code == 3
    path, = d.server_dir.glob('held-progress-*/*.json')
    assert json.loads(path.read_text(encoding='utf8'))['profile']['alignment'] == expected
    assert d.host.clients[0]['guest']['alignment'] == 50



@pytest.mark.parametrize('action,expected', [('profile', 0), ('trial', 85), ('induct', 15), ('quest', 42)])
def test_direct_save_recovery_does_not_repeat_the_action(daemon, action, expected):
    d = daemon
    start(d, 50)
    save = d._save_players

    def refuse(*args, **kwargs):
        if d.players['Aria']['alignment'] == expected:
            raise OSError('synthetic')
        return save(*args, **kwargs)

    with patch.object(d, '_save_players', side_effect=refuse), pytest.raises(OSError):
        change(d, action)
    assert disk(d) == d.host.clients[0]['guest']['alignment'] == 50
    before = [cmd for cmd in d.host.commands if cmd.startswith('coopsandbox grant ')]
    d.step()
    assert 'aria' not in d._held_profiles
    assert disk(d) == d.host.clients[0]['guest']['alignment'] == expected
    assert [cmd for cmd in d.host.commands if cmd.startswith('coopsandbox grant ')] == before


def pause_weekly(d):
    from kotor_player2.mmo_server import weekly_claims
    with patch.object(d, '_ensure_player', side_effect=OSError('synthetic')):
        weekly_claims.recover(d, 'Aria', 'synthetic')
    assert 'Aria' in d._weekly_refresh_required
    return weekly_claims


@pytest.mark.parametrize('action', ['profile', 'trial', 'induct', 'quest'])
def test_direct_action_leaves_weekly_recovery_available(daemon, action):
    d = daemon
    start(d, 50)
    weekly = pause_weekly(d)
    profile = copy.deepcopy(d.players['Aria'])
    d.host.commands.clear()
    change(d, action)
    assert d.players['Aria'] == profile
    assert not any(cmd.startswith(('coopsandbox grant ', 'coopsandbox set_alignment ')) for cmd in d.host.commands)
    assert 'aria' not in d._held_profiles
    weekly.retry_menu_reload(d, 'Aria')
    assert 'Aria' not in d._weekly_refresh_required
    change(d, action)
    assert disk(d) != 50


def test_completed_trial_waits_for_weekly_menu_retry(daemon):
    d = daemon
    start(d, 50)
    weekly = pause_weekly(d)
    d.trials['Aria'] = dict(champion_id=9876, side='jedi')
    with patch.object(d, '_complete_trial', wraps=d._complete_trial) as finish:
        d.step()
        assert 'Aria' in d.trials and not finish.called
        weekly.retry_menu_reload(d, 'Aria')
        assert 'Aria' not in d._weekly_refresh_required
        d.step()
        d.step()
        assert finish.call_count == 1 and 'Aria' not in d.trials
    assert disk(d) == 85


def test_paused_quest_cannot_consume_an_item_or_report_success(daemon):
    d = daemon
    start(d, 50)
    pause_weekly(d)
    row = d.host.clients[0]
    quest = dict(title='Test', stages=[dict(kind='deliver_item')])
    original = copy.deepcopy(quest)
    with patch('kotor_player2.dynamic_quests.quest_requires_item', return_value=('test', 'parcel')), \
            patch.object(d, '_check_quest_inventory_item', return_value=(True, None)), \
            patch.object(d, '_consume_quest_inventory_item', return_value=True) as consume:
        ok, _ = d._handle_dynamic_quest_turnin('Aria', row, quest)
        assert not ok and not consume.called
    assert d._advance_dynamic_quest_stage('Aria', row, quest) == (False, False)
    assert not d._resolve_murder_verdict('Aria', row, quest, 0)
    assert quest == original


@pytest.mark.parametrize('role,index', [('force_nexus', 1), ('mediation_verdict', 2), ('thief', 1)])
def test_menu_opened_before_pause_cannot_stack_rewards(daemon, role, index):
    d = daemon
    start(d, 50)
    row = d.host.clients[0]
    quest = dict(title='Test', qid='quest', stages=[dict(kind='moral_choice_nexus', meta=dict(role=role))])
    d.players['Aria']['active_dynamic_quests'] = [quest]
    with patch.object(d, 'send_remote_menu') as menu:
        if role == 'thief':
            d._open_thief_confront_menu(7, 'Aria', row, quest, 912)
        else:
            d._open_nexus_choice_menu(7, 'Aria', row, quest)
    action = menu.call_args.args[2][index]
    weekly = pause_weekly(d)
    original = copy.deepcopy(d.players['Aria'])
    action()
    action()
    assert d.players['Aria'] == original
    weekly.retry_menu_reload(d, 'Aria')
    assert 'Aria' not in d._weekly_refresh_required


@pytest.mark.parametrize('role', ['dq_node_quest_0', 'dq_drop_quest', 'dq_salvage_quest'])
@pytest.mark.parametrize('teammate', [True, False])
def test_paused_owners_props_survive_clicks(daemon, role, teammate):
    d = daemon
    start(d, 50)
    if teammate:
        d.host.clients.append(client(8, 'Bryn'))
        seed(d, 50, 'Bryn')
    stage = dict(kind='loot_pickup', meta=dict(drop_tpl='g_i_medeqpmnt02'))
    quest = dict(title='Test', qid='quest', stages=[stage])
    d.players['Aria']['active_dynamic_quests'] = [quest]
    d.dq_spawns['quest'] = dict(owner='Aria', node_ids=[912], salvage_id=912)
    weekly = pause_weekly(d)
    original = copy.deepcopy((quest, d.dq_spawns))
    row = d.host.clients[-1]
    click = dict(clientId=row['id'], player=row['name'], role=role, targetId=912)
    with patch.object(d, '_same_dq_party', return_value=True), patch.object(d, '_give_item_to_guest') as give:
        d._poll_interactions(d.host.clients, {}, 1.0, polled_events=[click])
    assert not give.called
    assert 'coopsandbox remove_object 912' not in d.host.commands
    assert (quest, d.dq_spawns) == original
    weekly.retry_menu_reload(d, 'Aria')
    assert 'Aria' not in d._weekly_refresh_required
    with patch.object(d, '_same_dq_party', return_value=True):
        assert d._resolve_dq_click_target(row['name'], row, 'quest', d.host.clients)[2] == quest


def test_paused_kill_does_not_interrupt_another_recipient(daemon):
    d = daemon
    start(d, 50)
    d.host.clients.append(client(8, 'Bryn'))
    seed(d, 50, 'Bryn')
    quest = dict(title='Test', qid='quest', archetype='cull_hunt', progress=0)
    d.players['Aria']['active_dynamic_quests'] = [quest]
    weekly = pause_weekly(d)
    with patch.object(d, '_grant_xp_and_credits') as grant, patch.object(d, '_leads_on_kill') as leads:
        d._on_mob_killed(dict(name='Test'), dict(xp=10, credits=1), d.host.clients, d.host.clients)
    assert grant.call_count == 1 and grant.call_args.args[0]['name'] == 'Bryn'
    assert leads.call_args.args[1] == [d.host.clients[1]]
    assert quest['progress'] == 0
    weekly.retry_menu_reload(d, 'Aria')
    assert 'Aria' not in d._weekly_refresh_required


def test_defeated_quest_target_waits_for_owner_recovery(daemon):
    d = daemon
    start(d, 50)
    quest = dict(title='Test', qid='quest')
    d.players['Aria']['active_dynamic_quests'] = [quest]
    d.dq_spawns['quest'] = dict(owner='Aria', champion_id=912)
    weekly = pause_weekly(d)
    with patch.object(d, '_complete_dynamic_quest', return_value=True) as finish:
        d.step()
        assert 'quest' in d.dq_spawns and not finish.called
        weekly.retry_menu_reload(d, 'Aria')
        assert 'Aria' not in d._weekly_refresh_required
        d.step()
        assert finish.call_count == 1 and 'quest' not in d.dq_spawns


def test_weekly_pause_and_conflicting_recipient_do_not_roll_back_other_kills(daemon):
    from kotor_player2.mmo_server import travel_profiles

    d = daemon
    start(d, 50)
    for cid, name in [(8, 'Bryn'), (9, 'Cora')]:
        d.host.clients.append(client(cid, name))
        seed(d, 50, name)
        d.players[name]['active_quest'] = dict(kills=0, target=3)
        d._save_players(names=[name])
    weekly = pause_weekly(d)
    newer = dict(d.cluster_store.load_player('Cora'), alignment=15)
    d.cluster_store.save_players({'Cora': newer})
    with patch.object(d, '_grant_xp_and_credits'), pytest.raises(travel_profiles.Paused):
        d._on_mob_killed(dict(name='Test'), dict(xp=10, credits=1), d.host.clients, d.host.clients)
    assert d.cluster_store.load_player('Bryn')['active_quest']['kills'] == 1
    assert d.cluster_store.load_player('Cora')['active_quest']['kills'] == 0
    assert d.players['Cora']['active_quest']['kills'] == 1
    assert 'cora' in d._held_profiles and disk(d, 'Cora') == 15
    weekly.retry_menu_reload(d, 'Aria')
    assert 'Aria' not in d._weekly_refresh_required
