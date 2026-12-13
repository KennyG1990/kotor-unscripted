"""The operator save must not publish stale progress or authorize a restart."""
import pytest

import test_travel_profiles as profiles
from kotor_player2 import network_access
from kotor_player2.cluster_store import ClusterStore

route = profiles.route


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(network_access, 'detect_lan_ipv4', lambda: '127.0.0.1')


@pytest.mark.parametrize('authority', [True, False])
@pytest.mark.parametrize('online', [True, False])
@pytest.mark.parametrize('command', ['save', 'restart'])
def test_checkpoint_cannot_accept_an_older_profile(route, authority, online, command):
    c, d, _, row = route
    c.config.authoritative_vault = authority
    if not online:
        d.host.clients.clear()
    p = profiles.quest(d)
    profiles.other_save(d)
    host = d.host
    result = c.execute_rcon(command)
    assert not result['ok']
    assert c.shards['danm13']['host'] is host
    assert not any(cmd == 'dedicated save' or 'prepare_restart' in cmd or 'stage_restart' in cmd
                   or 'dedicated shutdown' in cmd for cmd in host.commands)
    assert profiles.progress(p) == 7
    d._save_players()
    with ClusterStore(c.state_dir) as disk:
        assert profiles.progress(disk.load_player('Aria')) == 12
        assert not disk.load_player_vault('Aria')[1]


@pytest.mark.parametrize('name', ['Aria', 'Other'])
def test_change_during_export_denies_checkpoint(route, name, monkeypatch):
    c, d, _, row = route
    profiles.quest(d)
    if name != 'Aria':
        profiles.quest(d, name)
    original = d._sandbox_op

    def reply(op, *args, **kwargs):
        result = original(op, *args, **kwargs)
        if op == 'vault_export':
            profiles.other_save(d, name)
        return result

    monkeypatch.setattr(d, '_sandbox_op', reply)
    assert not c.execute_rcon('save')['ok']
    assert 'dedicated save' not in d.host.commands
    assert profiles.progress(c.cluster_store.load_player(name)) == 12
    assert profiles.progress(d.players[name]) == 7


@pytest.mark.parametrize('authority', [True, False])
def test_checkpoint_reconciles_clean_player_and_saves_offline_progress(route, authority):
    c, d, _, row = route
    c.config.authoritative_vault = authority
    p = profiles.quest(d, dirty=False)
    profiles.other_save(d)
    profiles.quest(d, 'Other')
    assert c.execute_rcon('save')['ok']
    assert not d._held_profiles
    assert profiles.progress(p) == 12
    with ClusterStore(c.state_dir) as disk:
        assert profiles.progress(disk.load_player('Aria')) == 12
        assert profiles.progress(disk.load_player('Other')) == 7
        assert bool(disk.load_player_vault('Aria')[1]) is authority


@pytest.mark.parametrize('when', ['before', 'during'])
def test_checkpoint_holds_all_divergent_players_before_next_flush(route, monkeypatch, when):
    c, d, _, row = route
    names = ['Aria', 'Other']
    for name in names:
        profiles.quest(d, name)
    if when == 'before':
        for name in names:
            profiles.other_save(d, name)
    else:
        original = d._sandbox_op

        def reply(op, *args, **kwargs):
            result = original(op, *args, **kwargs)
            if op == 'vault_export':
                for name in names:
                    profiles.other_save(d, name)
            return result

        monkeypatch.setattr(d, '_sandbox_op', reply)
    assert not c.execute_rcon('save')['ok']
    d._save_players()
    for name in names:
        assert profiles.progress(c.cluster_store.load_player(name)) == 12
        assert profiles.progress(d.players[name]) == 7
        assert name.casefold() in d._held_profiles
