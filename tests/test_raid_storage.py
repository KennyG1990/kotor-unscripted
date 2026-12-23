"""Raid registry failures must not erase another group's progress."""
from types import SimpleNamespace
import threading

import pytest

from kotor_player2.cluster_store import ClusterStore
from kotor_player2.mmo_raids import OpsGroupManager


@pytest.fixture
def area():
    return SimpleNamespace(zone=SimpleNamespace(kind='raid', zone_id='raid_star_forge'),
                           _party_of=lambda name: None,
                           _find_guest_by_name=lambda clients, name: {'guest': {'name': name}})


@pytest.fixture
def registry(tmp_path, area):
    with ClusterStore(tmp_path, lock=threading.Lock()) as store:
        manager = OpsGroupManager(tmp_path, cluster_store=store, lock=store.lock)
        assert manager.create(area, 'Ann')[0]
        assert manager.create(area, 'Bob')[0]
        assert manager.invite(area, 'Ann', 'First', [])[0]
        yield manager, store


def snapshot(store):
    with store.transaction() as db:
        return (db.execute('SELECT * FROM ops_groups ORDER BY ops_id').fetchall(),
                db.execute('SELECT * FROM ops_invites ORDER BY player_lower').fetchall(),
                db.execute('SELECT * FROM ops_meta ORDER BY key').fetchall())


@pytest.mark.parametrize('raw', [
    'private text', '[]', 'null', '{}',
    '{"id":1,"id":1,"leader":"Ann","squads":[["Ann"]]}',
    '{"id":1,"leader":"Ann","squads":[["Ann"]],"field":NaN}',
    '{"id":1,"leader":"Ann","squads":"Ann"}',
    '{"id":2,"leader":"Ann","squads":[["Ann"]]}',
    '{"id":1,"leader":"Ann","squads":[["Other"]]}',
    '{"id":1,"leader":"Ann","squads":[["Ann","bob"]]}',
    '{"id":1,"leader":"Ann","squads":[["Ann"],["ANN"]]}',
    '{"id":1,"leader":"Ann","squads":[["Ann","A","B","C","D"]]}',
])
def test_unreadable_group_survives_unrelated_invitation(registry, area, tmp_path, raw, caplog):
    m, store = registry
    with store.transaction() as db:
        original = db.execute('SELECT state_json FROM ops_groups WHERE ops_id=1').fetchone()[0]
        db.execute('UPDATE ops_groups SET state_json=? WHERE ops_id=1', (raw,))
    before = snapshot(store)
    with ClusterStore(tmp_path, keep_open=False) as other:
        for manager in (m, OpsGroupManager(tmp_path, cluster_store=other)):
            for result in (manager.invite(area, 'Bob', 'Last', []), manager.leave('Bob'),
                           manager.accept(area, 'First'), manager.kick('Bob', 'Last'),
                           manager.create(area, 'New')):
                assert not result[0] and 'paused' in result[1].lower()
                assert 'private' not in result[1]
            manager.prune_player('Bob')
            assert not manager.ops_of('Bob') and not manager.same_ops('Bob', 'Bob')
            assert not manager.ops_chat(area, 'Bob', {}, 'hello', [])[0]
            assert 'paused' in manager.status('Bob').lower()
    assert 'private' not in caplog.text
    assert snapshot(store) == before
    with store.transaction() as db:
        db.execute('UPDATE ops_groups SET state_json=? WHERE ops_id=1', (original,))
    assert m.accept(area, 'First')[0]
    assert m.same_ops('First', 'Ann')


@pytest.mark.parametrize('sql', [
    "UPDATE ops_meta SET value_json='true'", "UPDATE ops_meta SET value_json='2'",
    "UPDATE ops_meta SET value_json='bad'", 'DELETE FROM ops_meta',
    "UPDATE ops_invites SET ops_id=99", "UPDATE ops_invites SET player_lower='First'",
])
def test_bad_counter_or_invite(registry, area, sql):
    m, store = registry
    with store.transaction() as db:
        db.execute(sql)
    before = snapshot(store)
    assert not m.invite(area, 'Bob', 'Last', [])[0]
    assert snapshot(store) == before


@pytest.mark.parametrize('change', ['invitation', 'leader', 'counter'])
def test_competing_area_commits_first(registry, tmp_path, area, monkeypatch, change):
    m, store = registry
    commit = m._save_unlocked

    def conflict():
        with ClusterStore(tmp_path) as other:
            writer = OpsGroupManager(tmp_path, cluster_store=other)
            if change == 'invitation':
                assert writer.invite(area, 'Ann', 'Later', [])[0]
            elif change == 'leader':
                assert writer.accept(area, 'First')[0]
                assert writer.leave('Ann')[0]
            else:
                assert writer.create(area, 'New')[0]
                assert writer.leave('New')[0]
        return commit()

    with monkeypatch.context() as patch:
        patch.setattr(m, '_save_unlocked', conflict)
        ok, msg = m.invite(area, 'Bob', 'Last', [])
    assert not ok and 'retry' in msg.lower()
    groups, invites, counter = store.load_ops_groups()
    assert 'last' not in invites
    if change == 'invitation':
        assert invites == {'first': 1, 'later': 1}
    elif change == 'leader':
        assert groups[1]['leader'] == 'First'
    else:
        assert counter == 4
    assert m.invite(area, 'Bob', 'Last', [])[0]
    assert m.accept(area, 'Last')[0]
    assert m.leave('Bob')[0]
    assert m.ops_of('Last')['leader'] == 'Last'


def test_failed_invitation_has_no_partial_group(registry, area):
    m, store = registry
    with store.transaction() as db:
        db.execute("""CREATE TRIGGER stop_invite BEFORE INSERT ON ops_invites
                      WHEN NEW.player_lower='last' BEGIN SELECT RAISE(ABORT,'private'); END""")
    before = snapshot(store)
    ok, msg = m.invite(area, 'New', 'Last', [])
    assert not ok and 'private' not in msg
    assert snapshot(store) == before and m.ops_of('New') is None
    with store.transaction() as db:
        db.execute('DROP TRIGGER stop_invite')
    assert m.invite(area, 'New', 'Last', [])[0]
    assert m.ops_of('New')['id'] == 3
    assert m.accept(area, 'Last')[0]
    assert m.kick('New', 'Last')[0]


def test_nested_calls_cannot_publish_uncommitted_results(registry, area):
    m, store = registry
    before = snapshot(store)
    with store.transaction():
        assert not m.invite(area, 'Bob', 'Last', [])[0]
        assert not m.ops_of('Bob')
        assert not m.same_ops('Ann', 'Ann')
        m.prune_player('Ann')
    assert snapshot(store) == before


def test_replacement_requires_revision_and_monotonic_counter(registry):
    _, store = registry
    before = snapshot(store)
    with pytest.raises(ValueError):
        store.save_ops_groups({}, {}, 1)
    groups, invites, counter, revision = store.load_ops_groups(with_revision=True)
    with pytest.raises(ValueError):
        store.save_ops_groups({}, {}, counter - 1, expected=revision)
    assert snapshot(store) == before


def test_never_invite_an_implicitly_enrolled_member(registry, area):
    m, store = registry
    before = snapshot(store)
    area._party_of = lambda n: {'leader': 'New', 'members': ['New', 'Last']}
    assert not m.invite(area, 'New', 'Last', [])[0]
    assert snapshot(store) == before
    assert m.ops_of('Last') is None


def test_roster_failure_cannot_unlock_solo_hires(registry, area):
    from kotor_player2.mmo_mercenaries import MercenaryManager

    m, store = registry
    area.ops_mgr = m
    area._ensure_player = lambda *a, **kw: {}
    hired = MercenaryManager()
    with store.transaction() as db:
        db.execute("UPDATE ops_groups SET state_json='bad' WHERE ops_id=1")
    assert not hired.check_eligibility(area, {}, 'Bob', None)[0]
    assert not hired.summon_lieutenant(area, {}, 'Bob')[0]
    assert not hired.active_mercs and hired.llm_calls_submitted == 0
    with pytest.raises(ValueError):
        m.effective_cpp_party_id(area, 'Bob', 4)


def test_prune_serializes_with_other_invitations(registry, area, tmp_path, monkeypatch):
    m, store = registry
    assert m.accept(area, 'First')[0]
    entered = threading.Event()
    loaded = threading.Event()
    leave = m._leave_unlocked
    replies = []
    with ClusterStore(tmp_path) as second:
        writer = OpsGroupManager(tmp_path, cluster_store=second)

        def delayed(*args, **kwargs):
            entered.set()
            assert loaded.wait(5)
            return leave(*args, **kwargs)

        save = writer._save_unlocked

        def competing_save():
            loaded.set()
            return save()

        monkeypatch.setattr(writer, '_save_unlocked', competing_save)

        def invite():
            if entered.wait(3):
                replies.append(writer.invite(area, 'Bob', 'Later', [])[0])

        monkeypatch.setattr(m, '_leave_unlocked', delayed)
        worker = threading.Thread(target=invite)
        worker.start()
        m.prune_player('Ann')
        worker.join(5)
        assert not worker.is_alive()
        assert replies == [False]
        groups, invites, _ = store.load_ops_groups()
        assert groups[1]['leader'] == 'First'
        assert invites == {}
        assert writer.invite(area, 'Bob', 'Later', [])[0]
    groups, invites, _ = store.load_ops_groups()
    assert groups[1]['leader'] == 'First'
    assert invites == {'later': 2}
