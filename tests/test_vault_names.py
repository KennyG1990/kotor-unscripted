"""Connection names belong to native vaults. Profiles use the character name."""
import json
import sqlite3
import subprocess
import sys

import pytest

from kotor_player2 import cluster_store, vendor_recovery
import test_server_checkpoint
import test_travel_handoff

cluster = test_server_checkpoint.cluster
route = test_travel_handoff.route


def split(cluster):
    daemon = cluster.shards[cluster.gateway_zone]['daemon']
    entry = daemon.host.clients[0]
    entry['name'] = 'Connection'
    name = entry['guest']['name']
    daemon.host.vault_store = {
        'Connection': dict(name='Connection', token='111', b64='TElWRQ=='),
        name: dict(name=name, token='222', b64='U1RBTEU='),
    }
    return daemon, name


@pytest.mark.parametrize('method', ['checkpoint', 'auto', 'filtered'])
def test_split_owner_survives_save_and_reopen(cluster, method, monkeypatch):
    d, name = split(cluster)
    if method == 'checkpoint':
        assert cluster.execute_rcon('save')['ok']
    else:
        assert d.sync_vault_snapshots(name if method == 'filtered' else '') == 1
    assert cluster.cluster_store.load_player_vault(name) == ('111', 'TElWRQ==')
    assert cluster.cluster_store.load_player('Connection') is None
    cluster.cluster_store.close()
    with cluster_store.ClusterStore(cluster.state_dir) as reopened:
        with monkeypatch.context() as patch:
            patch.setattr(d, 'cluster_store', reopened)
            patch.setattr(d, 'players', reopened.load_all_players())
            d.host.vault_store.clear()
            assert d.import_player_vault(name, require_ack=True)
            assert list(d.host.vault_store) == ['Connection']
            assert d.host.vault_store['Connection']['token'] == '111'


@pytest.mark.parametrize('method', ['checkpoint', 'auto', 'filtered'])
def test_replacement_during_export_keeps_last_good_record(cluster, method, monkeypatch):
    d, name = split(cluster)
    store = cluster.cluster_store
    store.save_player_vault(name, '111', 'ORIGINAL')
    original = d._sandbox_op

    def replace(op, *args):
        reply = original(op, *args)
        if op == 'vault_export':
            d.host.clients[0]['name'] = 'Other'
        return reply

    monkeypatch.setattr(d, '_sandbox_op', replace)
    if method == 'checkpoint':
        assert not cluster.execute_rcon('save')['ok']
    else:
        assert d.sync_vault_snapshots(name if method == 'filtered' else '') == 0
    assert store.load_player_vault(name) == ('111', 'ORIGINAL')


def test_migration_preserves_old_vault_and_binding(tmp_path):
    with sqlite3.connect(tmp_path / 'cluster.db') as db:
        db.execute('CREATE TABLE player_vaults (name TEXT PRIMARY KEY, owner_token TEXT, vault_b64 TEXT, updated_at REAL)')
        db.execute("INSERT INTO player_vaults VALUES('Old', '77', 'ORIGINAL', 1)")
    db.close()
    for _ in range(2):
        with cluster_store.ClusterStore(tmp_path) as store:
            assert store.load_player_vault('Old') == ('77', 'ORIGINAL')
            assert store.load_vault_record('Old') == ('Old', '77', 'ORIGINAL')


def test_split_mapping_blocks_stale_profile_and_bare_vault_write(cluster):
    d, name = split(cluster)
    store = cluster.cluster_store
    store.save_players({name: dict(vault_b64='OLD', owner_token='111')})
    stale = store.load_player(name, include_vault=True)
    assert d.sync_vault_snapshots() == 1
    store.save_players({name: stale})
    with pytest.raises(ValueError):
        store.save_player_vault(name, '111', 'STALE')
    with pytest.raises(ValueError):
        store.save_players({name: stale}, write_vaults=True)
    assert store.load_vault_record(name) == ('Connection', '111', 'TElWRQ==')


@pytest.mark.parametrize('fault', ['alias', 'token'])
def test_initial_import_excludes_both_conflicting_profiles(cluster, fault, monkeypatch):
    d, name = split(cluster)
    assert d.sync_vault_snapshots() == 1
    other = 'CONNECTION' if fault == 'alias' else 'Another'
    cluster.cluster_store.save_players({
        other: dict(owner_token='333' if fault == 'alias' else '0111', vault_b64='CONFLICT'),
        'Unrelated': dict(owner_token='444', vault_b64='VALID'),
    })
    d.players = cluster.cluster_store.load_all_players()
    d.host.vault_store.clear()
    monkeypatch.setattr(d, 'market_strict', False)
    vendor_recovery.import_gateway_vaults(d)
    assert list(d.host.vault_store) == ['Unrelated']


def test_mapping_changes_with_identical_payload(cluster):
    d, name = split(cluster)
    assert d.sync_vault_snapshots() == 1
    d.host.clients[0]['name'] = 'NewConnection'
    record = d.host.vault_store.pop('Connection')
    d.host.vault_store['NewConnection'] = dict(record, name='NewConnection')
    assert d.sync_vault_snapshots() == 1
    assert cluster.cluster_store.load_vault_record(name) == ('NewConnection', '111', 'TElWRQ==')


@pytest.mark.parametrize('fault', ['alias', 'token'])
def test_checkpoint_cannot_store_an_unrestorable_pair(cluster, fault):
    d, name = split(cluster)
    store = cluster.cluster_store
    store.save_player_vault(name, '111', 'ORIGINAL')
    other = 'CONNECTION' if fault == 'alias' else 'Another'
    store.save_players({other: dict(owner_token='333' if fault == 'alias' else '0111', vault_b64='OTHER')})
    result = cluster.execute_rcon('save')
    assert result['data']['failed'] == {'tar_m02aa': 'character storage'}
    assert name not in str(result)
    assert store.load_player_vault(name) == ('111', 'ORIGINAL')
    assert d.players.get(name, {}).get('vault_b64') != 'TElWRQ=='


def test_last_minute_collision_denies_checkpoint(cluster, monkeypatch):
    d, name = split(cluster)
    original = d.host.cmd

    def command(line):
        if line == 'dedicated save':
            cluster.cluster_store.save_player_vault('Another', '0111', 'OTHER')
        return original(line)

    monkeypatch.setattr(d.host, 'cmd', command)
    assert not cluster.execute_rcon('save')['ok']


def test_handoff_survives_another_process_reopening_disk(route):
    coordinator, source, ship, guest = route
    guest['name'] = 'Connection'
    source.host.vault_store['Connection'] = dict(name='Connection', token='700', b64='TElWRQ==')
    assert source._board_ship('Aria', guest, clients=[guest])
    code = """from kotor_player2.cluster_store import ClusterStore
import sys
with ClusterStore(sys.argv[1]) as store:
    assert store.load_vault_record('Aria') == ('Connection', '700', 'TElWRQ==')
    assert store.load_all_players()['Aria']['vault_connection'] == 'Connection'
"""
    subprocess.run([sys.executable, '-B', '-c', code, str(coordinator.state_dir)], check=True, timeout=15)


def test_migration_from_split_json_keeps_binding(tmp_path):
    (tmp_path / 'players.json').write_text(json.dumps(dict(
        Hero=dict(vault_connection='Other', owner_token='55', vault_b64='VAULT'))))
    with cluster_store.ClusterStore(tmp_path) as store:
        with store.lock:
            store.migrate_legacy_json_if_needed_unlocked()
        assert store.load_vault_record('Hero') == ('Other', '55', 'VAULT')
        assert 'vault_connection' not in store.load_player('Hero')


@pytest.mark.parametrize('bad', ['0', '-1', 'None', '²', str(2**64), '9' * 5000], ids=range(6))
def test_bad_export_keeps_previous_snapshot(cluster, bad):
    d, name = split(cluster)
    cluster.cluster_store.save_player_vault(name, '77', 'ORIGINAL')
    d.host.vault_store['Connection']['token'] = bad
    assert d.sync_vault_snapshots() == 0
    assert cluster.cluster_store.load_player_vault(name) == ('77', 'ORIGINAL')


def test_new_connection_cannot_claim_existing_character(cluster):
    d, name = split(cluster)
    assert d.sync_vault_snapshots() == 1
    d.host.clients[0]['name'] = 'Other'
    d.host.vault_store['Other'] = dict(name='Other', token='333', b64='OTHER')
    assert not cluster.execute_rcon('save')['ok']
    assert cluster.cluster_store.load_vault_record(name) == ('Connection', '111', 'TElWRQ==')


def test_handoff_collision_cannot_displace_existing_offline_hero(route):
    coordinator, source, ship, guest = route
    coordinator.cluster_store.save_players(
        {'Aria': dict(vault_connection='Former', owner_token='111', vault_b64='OLD')}, write_vaults=True)
    assert not source._board_ship('Aria', guest, clients=[guest])
    assert coordinator.cluster_store.load_vault_record('Aria') == ('Former', '111', 'OLD')
    assert not ship.host.vault_store and not source.host.redirects


@pytest.mark.parametrize('damage', ['token', 'payload'])
def test_missing_field_never_falls_back_to_cached_half(cluster, damage):
    d, name = split(cluster)
    assert d.sync_vault_snapshots() == 1
    with cluster.cluster_store.transaction() as conn:
        if damage == 'token':
            conn.execute("UPDATE player_vaults SET owner_token='' WHERE name=?", (name,))
        else:
            conn.execute("UPDATE player_vaults SET vault_b64='' WHERE name=?", (name,))
    d.host.vault_store.clear()
    assert not d.import_player_vault(name, require_ack=True)
    assert not d.host.vault_store


def test_gateway_imports_split_owner_but_vendor_proof_stays_ineligible(cluster, monkeypatch):
    d, name = split(cluster)
    assert d.sync_vault_snapshots() == 1
    monkeypatch.setattr(d, 'market_strict', True)
    d.host.vault_store.clear()
    vendor_recovery.import_gateway_vaults(d)
    assert list(d.host.vault_store) == ['Connection']
    from unittest.mock import Mock

    monkeypatch.setattr(d, 'market_process', Mock(), raising=False)
    d.market_process.poll.return_value = None
    monkeypatch.setattr(d, '_sandbox_op', Mock(side_effect=AssertionError('unexpected proof request')))
    with cluster.cluster_store.transaction() as conn:
        assert not vendor_recovery._restored(d, conn, name)
