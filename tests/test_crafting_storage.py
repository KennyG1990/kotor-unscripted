"""Full crafting saves cannot silently replace unreadable or newer data."""
import threading
from types import SimpleNamespace

import pytest

from kotor_player2.cluster_store import ClusterStore
from kotor_player2.crafting.manager import CraftingManager
from kotor_player2.crafting.world import sync_zone_harvesters


def saved(store):
    with store.transaction() as db:
        return (db.execute('SELECT * FROM crafting_players ORDER BY player_lower').fetchall(),
                db.execute('SELECT * FROM crafting_meta ORDER BY key').fetchall())


@pytest.mark.parametrize('target, payload', [
    ('locker', 'broken private data'), ('locker', '[]'), ('locker', '{"a":1,"a":2}'),
    ('locker', '{"a":NaN}'), ('locker', '{"a":1e400}'),
    ('players', '{}'), ('next_order_id', 'false'), ('next_craft_id', '0'),
    ('work_orders', '{}'), ('pending_payouts', '['), ('harvesters', 'null'),
])
def test_grant_refuses_incomplete_snapshot_then_recovers(tmp_path, target, payload):
    with ClusterStore(tmp_path) as store:
        manager = CraftingManager(tmp_path, cluster_store=store)
        assert manager.grant_salvage_core('Alice')[0]
        with store.transaction() as db:
            if target == 'locker':
                db.execute("UPDATE crafting_players SET state_json=?", (payload,))
            else:
                db.execute('INSERT OR REPLACE INTO crafting_meta VALUES (?, ?)', (target, payload))
        before = saved(store)
        with pytest.raises(ValueError, match='[Cc]rafting') as failure:
            manager.grant_salvage_core('Bob')
        assert 'private' not in str(failure.value)
        with pytest.raises(ValueError):
            store.save_crafting(manager.data)
        assert saved(store) == before
        with store.transaction() as db:
            if target == 'locker':
                store.write_locker_unlocked('alice', {'name': 'Alice', 'repair_kits': 3})
            else:
                db.execute('DELETE FROM crafting_meta WHERE key=?', (target,))
        assert manager.grant_salvage_core('Bob')[0]
        assert set(store.load_crafting()['players']) == {'alice', 'bob'}


@pytest.mark.parametrize('shared', [False, True])
@pytest.mark.parametrize('change', ['added', 'updated', 'metadata'])
def test_must_reload_after_another_writer(tmp_path, shared, change):
    with ClusterStore(tmp_path, lock=threading.Lock(), keep_open=shared) as store:
        m = CraftingManager(tmp_path, lock=store.lock if shared else None, cluster_store=store)
        assert m.grant_salvage_core('Alice')[0]
        with ClusterStore(tmp_path) as other, other.transaction() as db:
            if change == 'metadata':
                db.execute("UPDATE crafting_meta SET value_json='9' WHERE key='next_order_id'")
            else:
                key = 'new' if change == 'added' else 'alice'
                other.write_locker_unlocked(key, {'repair_kits': 3})
        before = saved(store)
        with m.lock, pytest.raises(ValueError, match='[Cc]rafting'):
            m._save_unlocked()
        assert saved(store) == before
        assert m.grant_salvage_core('Bob')[0]
        restored = store.load_crafting()
        if change == 'metadata':
            assert restored['next_order_id'] == 9
        else:
            assert restored['players'][key]['repair_kits'] == 3


def test_startup_and_periodic_work_leave_damaged_data_available(tmp_path, caplog):
    with ClusterStore(tmp_path) as store:
        with store.transaction() as db:
            db.execute("INSERT INTO crafting_players VALUES ('other', 'bad', 1)")
        before = saved(store)
        manager = CraftingManager(tmp_path, cluster_store=store)
        daemon = SimpleNamespace(craft_mgr=manager, zone=SimpleNamespace(zone_id='tar_m02aa'),
                                 _spawn_placeable_terminal=lambda *a: pytest.fail('spawn'))
        assert sync_zone_harvesters(daemon) == []
        assert manager.step_harvesters(daemon) == []
        assert len([r for r in caplog.records if 'crafting paused' in r.message.lower()]) == 1
        with pytest.raises(ValueError):
            manager._save_unlocked()
        assert saved(store) == before
        with store.transaction():
            store.write_locker_unlocked('other', {'name': 'Other'})
        assert manager.grant_salvage_core('Bob')[0]


def test_invalid_replacement_cannot_prune_saved_rows(tmp_path):
    with ClusterStore(tmp_path) as store:
        m = CraftingManager(tmp_path, cluster_store=store)
        assert m.grant_salvage_core('Alice')[0]
        before = saved(store)
        for state in ({'players': {}}, {'players': {'alice': []}}, {'players': None}):
            with pytest.raises(ValueError):
                store.save_crafting(state, expected=m._revision)
            assert saved(store) == before


def test_session_prune_retries_claim_after_repair(tmp_path):
    with ClusterStore(tmp_path) as store:
        m = CraftingManager(tmp_path, cluster_store=store)
        m.data['work_orders'] = [dict(order_id='wo1', status='claimed', crafter='Alice')]
        m.data['next_order_id'] = 2
        m._save_unlocked()
        m.sessions['alice'] = dict(work_order_id='wo1', updated_at=1)
        with store.transaction() as db:
            db.execute("INSERT INTO crafting_players VALUES ('other', 'bad', 1)")
        assert m.prune_stale_sessions(now_ts=3000) == []
        assert 'alice' in m.sessions
        with store.transaction():
            store.write_locker_unlocked('other', {'name': 'Other'})
        assert m.prune_stale_sessions(now_ts=3001) == ['alice']
        assert store.load_crafting()['work_orders'][0]['status'] == 'open'
        assert not m.sessions


@pytest.mark.parametrize('action', ['spawn', 'tick', 'remove'])
def test_background_save_conflict_keeps_delivery_and_does_not_repeat_spawn(tmp_path, action, monkeypatch):
    with ClusterStore(tmp_path) as store, ClusterStore(tmp_path) as other:
        m = CraftingManager(tmp_path, cluster_store=store)
        m.data['harvesters'] = [dict(harvester_id='hv1', owner='Alice', zone_id='tar_m02aa',
                                     family='ore', fuel_cycles_left=2, last_cycle_at=1)]
        m.data['next_harvester_id'] = 2
        m._save_unlocked()
        calls = []

        def deliver(*args):
            calls.append(1)
            with other.transaction():
                other.write_locker_unlocked('alice', {'repair_kits': 3})
            return {'id': 45}

        daemon = SimpleNamespace(craft_mgr=m, zone=SimpleNamespace(zone_id='tar_m02aa'),
                                 _spawn_placeable_terminal=deliver)
        if action == 'remove':
            assert len(sync_zone_harvesters(daemon)) == 1
            removed = []
            daemon._sandbox_op = lambda *args: removed.append(args)
            m._despawn_harvester_object(daemon, dict(harvester_id='hv1', obj_id=99))
            m._despawn_harvester_object(daemon, dict(harvester_id='hv1', obj_id=99))
            assert removed == [('remove_object', 45)]
        elif action == 'spawn':
            assert len(sync_zone_harvesters(daemon)) == 1
            assert sync_zone_harvesters(daemon) == []
            assert store.load_crafting()['harvesters'][0]['obj_id'] == 45
        else:
            save = m._save_unlocked

            def competing():
                deliver()
                save()

            monkeypatch.setattr(m, '_save_unlocked', competing)
            assert m.step_harvesters(daemon, now_ts=999999) == []
            assert store.load_crafting()['harvesters'][0]['fuel_cycles_left'] == 2
        assert calls == [1]
        assert store.load_crafting()['players']['alice']['repair_kits'] == 3


def test_broken_material_stock_is_never_reset_to_empty(tmp_path):
    with ClusterStore(tmp_path) as store:
        m = CraftingManager(tmp_path, cluster_store=store)
        with store.transaction() as db:
            db.execute("""INSERT INTO crafting_players VALUES ('alice', '{"materials":{"ore":7}}', 1)""")
        before = saved(store)
        with pytest.raises(ValueError, match='[Cc]rafting'):
            m.grant_salvage_core('Alice')
        assert saved(store) == before


def test_nested_rollback_requires_refresh_before_next_save(tmp_path):
    with ClusterStore(tmp_path) as store:
        m = CraftingManager(tmp_path, lock=store.lock, cluster_store=store)
        assert m.grant_salvage_core('Alice')[0]
        before = saved(store)
        with pytest.raises(RuntimeError, match='outer'):
            with store.transaction():
                m.data['players']['alice']['repair_kits'] = 2
                m._save_unlocked()
                raise RuntimeError('outer')
        assert saved(store) == before
        with pytest.raises(ValueError):
            m._save_unlocked()
        assert m.grant_salvage_core('Alice')[0]
        row = store.load_crafting()['players']['alice']
        assert row['repair_kits'] == 0
        assert row['salvage_cores']['salvage_core_t1'] == 2
