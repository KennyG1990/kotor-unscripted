"""A running store may only reopen its own database, including for diagnostics."""
import sqlite3
from unittest.mock import patch

import pytest

from kotor_player2.cluster_store import ClusterStore
from kotor_player2.mmo_server import weekly_claims


@pytest.mark.parametrize('op', ['load', 'save', 'transaction', 'direct'])
def test_displaced_database_never_recreated(tmp_path, op):
    with ClusterStore(tmp_path / 'store #1 100%', keep_open=False) as store:
        store.save_players({'Seed': {'credits': 123}})
        original = store.db_path.rename(tmp_path / 'held.db')
        with pytest.raises(sqlite3.OperationalError):
            if op == 'load':
                store.load_player('Seed')
            elif op == 'save':
                store.save_players({'Seed': {'credits': 1}})
            elif op == 'transaction':
                with store.transaction():
                    pytest.fail('transaction entered')
            else:
                with store._use_conn_unlocked():
                    pytest.fail('connection opened')
        assert not store.db_path.exists()
        original.rename(store.db_path)
        assert store.load_player('Seed')['credits'] == 123


def test_parent_directory_is_not_recreated(tmp_path):
    folder = tmp_path / 'state'
    with ClusterStore(folder, keep_open=False) as store:
        held = folder.rename(tmp_path / 'elsewhere')
        with pytest.raises(sqlite3.OperationalError):
            store.save_players({'New': {}})
        assert not folder.exists()
        held.rename(folder)
        store.save_players({'New': {'credits': 9}})
        assert store.load_player('New')['credits'] == 9


@pytest.mark.parametrize('pooled', [True, False])
def test_wrong_valid_world_refused_and_original_reusable(tmp_path, pooled):
    with ClusterStore(tmp_path / 'primary', keep_open=pooled) as store:
        store.save_players({'Same': {'credits': 10}})
        with ClusterStore(tmp_path / 'other') as other:
            other.save_players({'Same': {'credits': 70}})
        # Patching the path also works when Windows prevents moving a live handle.
        with patch.object(store, 'db_path', other.db_path):
            assert weekly_claims.health_check(store)[0] is False
            with pytest.raises(sqlite3.OperationalError):
                store.save_players({'Same': {'credits': 11}})
            with pytest.raises(sqlite3.OperationalError):
                store.load_player('Same')
        assert store.load_player('Same')['credits'] == 10
        with ClusterStore(tmp_path / 'other') as reopened:
            assert reopened.load_player('Same')['credits'] == 70


def test_removed_after_preflight_does_not_create_even_empty_file(tmp_path, monkeypatch):
    with ClusterStore(tmp_path, keep_open=False) as store:
        original = tmp_path / 'original.db'
        connect = sqlite3.connect

        def displaced(*args, **kwargs):
            store.db_path.rename(original)
            return connect(*args, **kwargs)

        with monkeypatch.context() as scope:
            scope.setattr(sqlite3, 'connect', displaced)
            with pytest.raises(sqlite3.OperationalError):
                store.load_player('Seed')
        assert not store.db_path.exists()
        original.rename(store.db_path)
        assert store.load_player('Seed') is None


@pytest.mark.parametrize('nested', [True, False])
def test_vault_retry_after_rollback(tmp_path, nested):
    data = {'A': {'owner_token': 'token', 'vault_b64': 'retry'}}
    with ClusterStore(tmp_path) as store:
        def aborted_attempt():
            with pytest.raises(RuntimeError, match='rollback'):
                with store.transaction_unlocked():
                    store.save_players_unlocked(data)
                    raise RuntimeError('rollback')

        if nested:
            with store.transaction():
                aborted_attempt()
        else:
            with store.lock:
                aborted_attempt()
        store.save_players(data)
        with store.transaction() as db:
            assert db.execute('SELECT vault_b64 FROM player_vaults').fetchone() == ('retry',)


def test_displacement_before_commit_rolls_back_and_allows_retry(tmp_path):
    data = {'A': {'owner_token': 'token', 'vault_b64': 'retry'}}
    with ClusterStore(tmp_path) as store:
        with patch.object(store, 'db_path', store.db_path):
            with pytest.raises(sqlite3.OperationalError):
                with store.transaction():
                    store.save_players_unlocked(data)
                    store.db_path = tmp_path / 'missing.db'
        assert store.load_player('A') is None
        store.save_players(data)
        assert store.load_player_vault('A') == ('token', 'retry')


def test_failure_at_commit_leaves_connection_usable(tmp_path):
    with ClusterStore(tmp_path) as store:
        with pytest.raises(sqlite3.IntegrityError):
            with store.transaction() as db:
                db.execute('CREATE TABLE parent(id INTEGER PRIMARY KEY)')
                db.execute('CREATE TABLE child(id INTEGER REFERENCES parent(id) DEFERRABLE INITIALLY DEFERRED)')
                db.execute('INSERT INTO child VALUES(5)')
        assert not db.in_transaction
        store.save_players({'A': {'credits': 90}})
        assert store.load_player('A')['credits'] == 90


@pytest.mark.parametrize('nested', [False, True])
@pytest.mark.parametrize('affected', ['A', 'B'])
def test_rollback_keeps_prior_vault_digests(tmp_path, affected, nested):
    with ClusterStore(tmp_path) as a, ClusterStore(tmp_path) as b:
        cached = {'A': dict(owner_token='token', vault_b64='old')}
        a.save_players(cached)
        b.save_player_vault('A', 'token', 'newer')

        def abort():
            with pytest.raises(RuntimeError, match='abort'):
                with a.transaction_unlocked():
                    a.save_player_vault_unlocked(affected, 'token', 'uncommitted')
                    assert a.load_player_vault_unlocked(affected)[1] == 'uncommitted'
                    raise RuntimeError('abort')

        if nested:
            with a.transaction():
                abort()
        else:
            with a.lock:
                abort()
        a.save_players(cached)
        assert b.load_player_vault('A') == ('token', 'newer')
