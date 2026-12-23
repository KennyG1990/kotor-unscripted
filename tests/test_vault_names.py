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


standalone = test_server_checkpoint.standalone


def joined(cid, character, level, connection=None):
    return dict(id=cid, name=connection or character, guest=dict(id=cid+100, name=character, level=level))


@pytest.mark.parametrize('other', ['Hero', 'hERO', ' Hero '])
def test_duplicate_never_registers_and_unrelated_guest_keeps_playing(standalone, other):
    d = standalone
    d.initialize_world()
    # FakeDedicatedHost defaults to character keys. Native hosts export by connection.
    d.host.vault_store['LinkA'] = dict(name='LinkA', token='111', b64='TElWRQ==')
    rows = [joined(1, 'Hero', 7, 'LinkA'), joined(2, other, 14, 'LinkB'), joined(3, 'Other', 4)]
    for order in (rows, rows[::-1]):
        d.host.clients = order
        net, _ = d.step()
        assert len(net['clients']) == 3
        d._save_players()
        assert set(d.players) == {'Other'}
        assert d.cluster_store.load_player('Other')['last_level'] == 4
        assert d.cluster_store.load_player_vault('Other')[1]
    d.host.clients = [rows[0], rows[2]]
    d.step()
    assert d.players['Hero']['last_level'] == 7


def test_old_profile_held_until_original_owner_returns(standalone):
    d = standalone
    d.initialize_world()
    original = joined(1, 'Hero', 7)
    d.host.clients = [original]
    d.step()
    d._save_players()
    before = d.cluster_store.load_player('Hero')
    d._ensure_player('Hero', mark_dirty=True)['bank_credits'] = 891
    impostor = joined(2, 'Hero', 14, 'LinkB')
    d.host.vault_store['LinkB'] = dict(name='LinkB', token='2222', b64='OTHER')
    for order in ([original, impostor], [impostor], [impostor, original]):
        d.host.clients = order
        d.step()
        d._save_players()
        assert d.cluster_store.load_player('Hero') == before
        assert 'Hero' in d._dirty_players
        assert d.players['Hero']['bank_credits'] == 891
        assert not d.sync_vault_snapshots()
    d.host.clients = [original]
    d._last_fleet_payroll_tick = 0
    d.step()
    d._save_players()
    with cluster_store.ClusterStore(d.server_dir) as reopened:
        assert reopened.load_player('Hero')['bank_credits'] == 891
        assert reopened.load_player('Hero')['last_level'] == 7


@pytest.mark.parametrize('mode', ['wrong', 'missing', 'renamed', 'same_key'])
def test_bound_arrival_checks_owner_before_gameplay(cluster, mode):
    d, name = split(cluster)
    assert d.sync_vault_snapshots() == 1
    before = d.cluster_store.load_player(name)
    key = 'Connection' if mode == 'same_key' else 'Replacement'
    d.host.clients = [joined(5, name, 12, key)]
    if mode != 'missing':
        d.host.vault_store[key] = dict(name=key, token='111' if mode == 'renamed' else '999', b64='NEW')
    cluster.step_all()
    d._save_players()
    if mode == 'renamed':
        assert d.cluster_store.load_player(name)['last_level'] == 12
        assert d.cluster_store.load_vault_record(name) == ('Replacement', '111', 'NEW')
    else:
        assert d.cluster_store.load_player(name) == before
        assert not cluster.execute_rcon('save')['ok']
        assert d.cluster_store.load_vault_record(name) == ('Connection', '111', 'TElWRQ==')


def test_parallel_first_claims_preserve_both_transport_rows(route):
    cluster, source, ship, guest = route
    ship.host.clients = [joined(8, 'Aria', 17, 'Other')]
    cluster.step_all()
    assert not cluster.recent_errors
    assert cluster.cluster_store.load_player('Aria') is None
    assert len(cluster.write_cluster_status()['players']) == 2
    assert not cluster.execute_rcon('save')['ok']
    assert not cluster.request_player_transfer(source, guest, 'ebo_m12aa')
    ship.host.clients = []
    cluster.step_all()
    assert cluster.cluster_store.load_player('Aria')['last_level'] == 3


@pytest.mark.parametrize('key,token,name', [
    ('Connection', '333', 'New'), ('Other', '111', 'New'),
    ('Other', '333', 'privateguest'), ('Other', '333', ' PrivateGuest '),
])
def test_first_arrival_cannot_alias_stored_owner(cluster, key, token, name):
    d, saved = split(cluster)
    assert d.sync_vault_snapshots() == 1
    d.host.clients = [joined(10, name, 17, key)]
    d.host.vault_store[key] = dict(name=key, token=token, b64='OTHER')
    d.step()
    assert name not in d.players
    assert not d._active_guest_names
    assert d.cluster_store.load_vault_record(saved) == ('Connection', '111', 'TElWRQ==')


def test_complete_history_consumed_during_hold(standalone, monkeypatch):
    from unittest.mock import Mock

    d = standalone
    d.initialize_world()
    hero = joined(1, 'Hero', 7)
    d.host.clients = [hero, joined(2, 'Hero', 14, 'Other')]
    d.host.chat_lines = ['Hero: hello']
    d.host.interactions.append(dict(clientId=1, actorId=101, player='Hero', role='ebon_board'))
    partner = Mock(return_value=None)
    monkeypatch.setattr(d, '_conversation_partner', partner)
    d.step()
    assert not d.host.interactions
    d.host.clients = [hero]
    d.step()
    partner.assert_not_called()
    assert d.interactions_handled == 0


@pytest.mark.parametrize('dirty', [True, False])
def test_held_changes_do_not_overwrite_a_newer_disk_profile(standalone, dirty):
    d = standalone
    d.initialize_world()
    hero = joined(1, 'Hero', 7)
    d.host.clients = [hero]
    d.step()
    d._save_players()
    if dirty:
        d._ensure_player('Hero', mark_dirty=True)['bank_credits'] = 891
    before = d.players['Hero'].get('bank_credits')
    d.host.clients.append(joined(2, 'Hero', 14, 'Other'))
    d.step()
    current = d.cluster_store.load_player('Hero')
    current['bank_credits'] = 444
    d.cluster_store.save_players({'Hero': current})
    d.host.clients = [hero]
    d.step()
    d._save_players()
    assert d.cluster_store.load_player('Hero')['bank_credits'] == 444
    assert d.players['Hero'].get('bank_credits') == before
    assert ('Hero' in d._dirty_players) == dirty


def test_explicit_same_key_binding_cannot_be_replaced_by_checkpoint(cluster):
    d = cluster.shards[cluster.gateway_zone]['daemon']
    assert d.sync_vault_snapshots() == 1
    original = d.cluster_store.load_vault_record('PrivateGuest')
    d.host.vault_store['PrivateGuest']['token'] = '999'
    assert not cluster.execute_rcon('save')['ok']
    assert d.cluster_store.load_vault_record('PrivateGuest') == original


def test_departure_recovers_original_dirty_progress_only(standalone):
    d = standalone
    d.initialize_world()
    d.host.clients = [joined(1, 'Hero', 7)]
    d.step()
    d._ensure_player('Hero', mark_dirty=True)['bank_credits'] = 891
    d.host.clients.append(joined(2, 'Hero', 14, 'Other'))
    d.step()
    d.host.clients = []
    d.step()
    assert not d._held_profiles
    assert 'Hero' not in d._active_guest_names
    with cluster_store.ClusterStore(d.server_dir) as reopened:
        assert reopened.load_player('Hero')['bank_credits'] == 891
        assert reopened.load_player('Hero')['last_level'] == 7


def test_held_stale_record_blocks_idle_area_shutdown(route):
    import time

    cluster, src, ship, guest = route
    src.host.clients = []
    ship.host.clients = [guest]
    cluster.step_all()
    ship._ensure_player('Aria', mark_dirty=True)['bank_credits'] = 891
    src.host.clients = [joined(1, 'Aria', 17, 'Other')]
    cluster.step_all()
    current = cluster.cluster_store.load_player('Aria')
    current['bank_credits'] = 444
    cluster.cluster_store.save_players({'Aria': current})
    ship.host.clients = src.host.clients = []
    cluster.step_all(now=time.monotonic() + cluster.config.idle_shard_ttl_sec + 60)
    assert 'ebo_m12aa' in cluster.shards
    assert ship.players['Aria']['bank_credits'] == 891
    assert cluster.cluster_store.load_player('Aria')['bank_credits'] == 444
    assert not cluster.execute_rcon('save')['ok']


@pytest.mark.parametrize('occupied', [False, True])
def test_missing_poll_holds_arrivals_then_recovers(route, monkeypatch, occupied):
    cluster, src, ship, guest = route
    with monkeypatch.context() as patch:
        def missing():
            raise RuntimeError('missing host sample')
        patch.setattr(src if occupied else ship, '_poll_tick', missing)
        cluster.step_all()
        assert cluster.cluster_store.load_player('Aria') is None
        assert not cluster.execute_rcon('save')['ok']
        assert not cluster.request_player_transfer(src, guest, 'ebo_m12aa')
    cluster.step_all()
    assert cluster.cluster_store.load_player('Aria')['last_level'] == 3


def test_sender_alias_does_not_relay_from_held_connection(route):
    cluster, src, ship, guest = route
    src.host.clients.append(joined(8, 'Aria', 17, 'Other'))
    src.host.clients.append(joined(9, 'Kael', 4))
    for cid, alias in [(8, 'Other'), (7, 'Aria'), (9, 'Kael')]:
        src.host.outbound_cluster_chat.append(dict(seq=cid, sender=cid, name=alias, channel='global', text=alias))
    cluster.step_all()
    assert not cluster.recent_errors
    assert [m['text'] for m in ship.host.injected_chat] == ['Kael']
    assert not src.host.outbound_cluster_chat


def test_level_gained_before_hold_is_flushed_on_departure(standalone):
    d = standalone
    d.initialize_world()
    hero = joined(1, 'Hero', 7)
    d.host.clients = [hero]
    d.step()
    d._save_players()
    hero['guest']['level'] = 8
    d.step()
    assert d.players['Hero']['last_level'] == 8
    assert 'Hero' not in d._dirty_players
    d.host.clients.append(joined(2, 'Hero', 14, 'Other'))
    d.step()
    d.host.clients = []
    d.step()
    assert d.cluster_store.load_player('Hero')['last_level'] == 8


@pytest.mark.parametrize('change', ['missing', 'legacy', 'new'])
def test_lost_binding_does_not_release_a_held_cache(standalone, change):
    d = standalone
    d.initialize_world()
    d.host.clients = [joined(1, 'Hero', 7)]
    d.step()
    d._ensure_player('Hero', mark_dirty=True)['bank_credits'] = 891
    d.host.clients.append(joined(2, 'Hero', 14, 'Other'))
    d.step()
    before = d.cluster_store.load_player('Hero')
    with d.cluster_store.transaction() as db:
        if change == 'missing':
            db.execute('DELETE FROM player_vaults WHERE name=?', ('Hero',))
        else:
            db.execute('UPDATE player_vaults SET connection_name=? WHERE name=?',
                       ('' if change == 'legacy' else 'Other', 'Hero'))
    d.host.clients = []
    d.step()
    assert d.cluster_store.load_player('Hero') == before
    assert 'Hero' in d._dirty_players


@pytest.mark.parametrize('bad', [{}, {'clients': None}, {'clients': [None]},
                                  {'clients': [{'id': 9, 'guest': 'bad'}]},
                                  {'clients': [{'id': 'bad'}]},
                                  {'clients': [{'id': 9, 'guest': {'id': 'bad', 'name': 'Hero'}}]}])
def test_malformed_poll_is_not_an_empty_area(route, monkeypatch, bad):
    cluster, src, ship, guest = route
    original = ship.host.state
    monkeypatch.setattr(ship.host, 'state', lambda cmd: bad if cmd == 'netstatus' else original(cmd))
    ship._supports_step_bundle = False
    cluster.step_all()
    assert cluster.cluster_store.load_player('Aria') is None
    assert cluster.recent_errors


@pytest.mark.parametrize('changed', [True, False])
def test_failed_occupied_poll_freezes_progress_until_reconciliation(route, monkeypatch, changed):
    cluster, src, ship, guest = route
    cluster.step_all()
    src._ensure_player('Aria', mark_dirty=True)['bank_credits'] = 891
    with monkeypatch.context() as patch:
        def missing():
            raise RuntimeError('missing host sample')
        patch.setattr(src, '_poll_tick', missing)
        cluster.step_all()
    if changed:
        current = cluster.cluster_store.load_player('Aria')
        current['bank_credits'] = 444
        cluster.cluster_store.save_players({'Aria': current})
    else:
        src.host.clients = []
    cluster.step_all()
    src._save_players()
    assert cluster.cluster_store.load_player('Aria')['bank_credits'] == (444 if changed else 891)
    if changed:
        assert src.players['Aria']['bank_credits'] == 891
        assert not cluster.execute_rcon('save')['ok']
    else:
        assert not src._held_profiles


@pytest.mark.parametrize('issue', ['failed_step', 'missing_area', 'duplicate'])
def test_arrival_needs_a_complete_admitted_tick(route, monkeypatch, issue):
    import time

    cluster, src, ship, guest = route
    guest['welcomed'] = True
    cluster._transit.arrivals['aria'] = 'danm13'
    cluster._transit.expires['aria'] = time.monotonic() + 60
    with monkeypatch.context() as patch:
        def missing(*args, **kwargs):
            raise RuntimeError('unavailable')
        if issue == 'failed_step':
            patch.setattr(src, '_advance_tick', missing)
        elif issue == 'missing_area':
            patch.setattr(ship, '_poll_tick', missing)
        else:
            ship.host.clients = [joined(8, 'Aria', 17, 'Other')]
        cluster.step_all()
        assert 'aria' in cluster._transit.arrivals
    ship.host.clients = []
    cluster.step_all()
    assert 'aria' not in cluster._transit.arrivals
