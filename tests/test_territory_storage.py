"""Cross-area territory updates must survive contention, rollback and cold reopen."""
import threading

import pytest

from kotor_player2.cluster_store import ClusterStore
from kotor_player2.conquest import ConquestManager


@pytest.fixture
def world(tmp_path):
    with ClusterStore(tmp_path, lock=threading.Lock()) as store:
        manager = ConquestManager(tmp_path, cluster_store=store, lock=store.lock)
        assert manager.apply_beacon_action('tar_m03aa', 'Ann', 'hidden_beks', delta=100, now=100)['flipped']
        yield manager, store


def snapshot(store):
    with store.transaction() as db:
        return (db.execute('SELECT * FROM conquest_territories ORDER BY zone_id').fetchall(),
                db.execute('SELECT * FROM conquest_meta ORDER BY key').fetchall())


def capture(manager):
    return manager.apply_beacon_action('manm27aa', 'Chris', 'black_vulkars', delta=100, now=300)


@pytest.mark.parametrize('key,payload', [
    ('territory', 'private data'), ('territory', '[]'),
    ('territory', '{"owner":"","owner":"hidden_beks"}'),
    ('territory', '{"owner":"hidden_beks","progress":NaN}'),
    ('territory', '{"owner":["hidden_beks"]}'),
    ('cooldowns', 'bad'), ('cooldowns', '[]'), ('rally_cooldowns', 'null'),
    ('history', '[null]'), ('save_seq', 'false'), ('save_seq', '-1'),
    ('save_seq', '1.5'), ('save_seq', None),
])
def test_unreadable_row_survives_unrelated_beacon_and_upkeep(world, tmp_path, key, payload, caplog):
    manager, store = world
    with store.transaction() as db:
        if key == 'territory':
            original = db.execute("SELECT state_json FROM conquest_territories WHERE zone_id='tar_m03aa'").fetchone()[0]
            db.execute("UPDATE conquest_territories SET state_json=? WHERE zone_id='tar_m03aa'", (payload,))
        else:
            original = db.execute('SELECT value_json FROM conquest_meta WHERE key=?', (key,)).fetchone()[0]
            if payload is None:
                db.execute('DELETE FROM conquest_meta WHERE key=?', (key,))
            else:
                db.execute('UPDATE conquest_meta SET value_json=? WHERE key=?', (payload, key))
    before = snapshot(store)
    for m in (manager, ConquestManager(tmp_path)):
        for result in (capture(m), m.activate_rally_warrant('manm27aa', 'Chris', 'black_vulkars', now=400),
                       m.award_war_kill_pressure('manm27aa', 'Chris', 'black_vulkars', base_pressure=5, now=500)):
            assert not result['ok'] and 'paused' in result['message'].lower()
            assert 'private' not in result['message']
        assert not m.tick_upkeep(now=9999999)
        assert m.get_territory('tar_m03aa') is None
        assert 'paused' in m.format_conquest_status()[0].lower()
    assert snapshot(store) == before and 'private' not in caplog.text
    with store.transaction() as db:
        if key == 'territory':
            db.execute("UPDATE conquest_territories SET state_json=? WHERE zone_id='tar_m03aa'", (original,))
        else:
            db.execute('INSERT OR REPLACE INTO conquest_meta VALUES (?, ?)', (key, original))
    assert capture(manager)['flipped']
    assert manager.get_territory('tar_m03aa')['owner'] == 'hidden_beks'


def test_competing_capture_survives_and_loser_can_retry(world, tmp_path, monkeypatch):
    m, store = world
    commit = m._save_unlocked

    def collision():
        other = ConquestManager(tmp_path)
        assert other.apply_beacon_action('tat_m18aa', 'Bob', 'hidden_beks', delta=100, now=200)['flipped']
        return commit()

    with monkeypatch.context() as patch:
        patch.setattr(m, '_save_unlocked', collision)
        result = capture(m)
    assert not result['ok'] and 'retry' in result['message'].lower()
    assert store.load_conquest()['save_seq'] == 2
    assert m.get_territory('tat_m18aa')['owner'] == 'hidden_beks'
    assert m.get_territory('manm27aa')['owner'] == ''
    assert capture(m)['flipped']
    reopened = ConquestManager(tmp_path)
    assert reopened.get_territory('manm27aa')['owner'] == 'black_vulkars'
    assert reopened.get_territory('tat_m18aa')['owner'] == 'hidden_beks'
    assert reopened.data['save_seq'] == 3


def test_failed_commit_does_not_publish_ownership_or_cooldowns(world):
    m, store = world
    with store.transaction() as db:
        db.execute("""CREATE TRIGGER reject_metadata BEFORE INSERT ON conquest_meta
                   BEGIN SELECT RAISE(ABORT,'private'); END""")
    before = snapshot(store)
    result = capture(m)
    assert not result['ok'] and 'private' not in result['message']
    assert snapshot(store) == before
    assert m.get_territory('manm27aa')['owner'] == ''
    with store.transaction() as db:
        db.execute('DROP TRIGGER reject_metadata')
    assert capture(m)['flipped']


def test_nested_update_cannot_promise_capture(world):
    m, store = world
    before = snapshot(store)
    with store.transaction():
        assert not capture(m)['ok']
        assert not m.tick_upkeep(now=900000)
    assert snapshot(store) == before


def test_preserve_areas_outside_current_game(tmp_path):
    combined = ConquestManager(tmp_path, galaxy_mode='combined')
    k1 = ConquestManager(tmp_path, galaxy_mode='k1')
    zone = next(z for z in combined.data['territories'] if z not in k1.data['territories'])
    assert combined.apply_beacon_action(zone, 'Bob', 'hidden_beks', delta=100, now=200)['flipped']
    assert capture(k1)['flipped']
    assert ConquestManager(tmp_path, galaxy_mode='combined').get_territory(zone)['owner'] == 'hidden_beks'
