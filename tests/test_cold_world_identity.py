"""A cold server must not silently initialize over evidence of a saved galaxy."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import sqlite3
import subprocess
import sys
from threading import Barrier

import pytest

from kotor_player2.cluster_store import ClusterStore


def create(folder, credits=77):
    with ClusterStore(folder) as store:
        store.save_players({'Hero': dict(credits=credits)})
        return store.db_path


def verify(folder):
    with ClusterStore(folder) as store:
        assert store.load_player('Hero')['credits'] == 77


@pytest.mark.parametrize('pooled', [False, True])
def test_missing_database_after_cold_restart_never_imports_stale_json(tmp_path, pooled):
    folder = tmp_path / 'world #1 100%'
    db = create(folder)
    original = db.rename(tmp_path / 'held.db')
    (folder / 'players.json').write_text(json.dumps(dict(Hero=dict(credits=3))))
    with pytest.raises(sqlite3.OperationalError, match='[Ww]orld'):
        ClusterStore(folder, keep_open=pooled)
    assert not db.exists()
    assert not (folder / 'legacy-json-backup').exists()
    original.rename(db)
    verify(folder)


@pytest.mark.parametrize('fault', ['different', 'empty', 'unmarked', 'corrupt', 'damaged_id'])
def test_wrong_database_unchanged_and_handle_released(tmp_path, fault):
    folder = tmp_path / 'primary'
    db = create(folder)
    original = db.rename(tmp_path / 'held.db')
    if fault == 'different':
        create(tmp_path / 'other', credits=11).rename(db)
    elif fault == 'corrupt':
        db.write_bytes(b'broken')
    elif fault == 'empty':
        db.touch()
    else:
        with closing(sqlite3.connect(db, isolation_level=None)) as conn:
            conn.execute('CREATE TABLE notes(value TEXT)')
            if fault == 'damaged_id':
                conn.execute('CREATE TABLE schema_meta(key TEXT PRIMARY KEY, value TEXT)')
                conn.execute("INSERT INTO schema_meta VALUES('world_id', 'bad')")
    before = db.read_bytes()
    with pytest.raises(sqlite3.OperationalError, match='[Ww]orld'):
        ClusterStore(folder)
    assert db.read_bytes() == before
    db.rename(tmp_path / 'rejected.db')
    original.rename(db)
    verify(folder)


@pytest.mark.parametrize('data', [b'', b'invalid', b'x'*1024], ids=['empty', 'corrupt', 'oversized'])
def test_broken_marker_never_rewritten(tmp_path, data):
    db = create(tmp_path)
    marker = tmp_path / 'cluster.db.world'
    marker.write_bytes(data)
    before = db.read_bytes()
    with pytest.raises(sqlite3.OperationalError, match='[Ww]orld'):
        ClusterStore(tmp_path)
    assert marker.read_bytes() == data and db.read_bytes() == before


def test_cold_process_restart_and_database_only_backup(tmp_path):
    folder = tmp_path / 'original'
    db = create(folder)
    backup = tmp_path / 'restore'
    backup.mkdir()
    with closing(sqlite3.connect(db)) as src, closing(sqlite3.connect(backup / 'cluster.db')) as dst:
        src.backup(dst)
    code = """import sys
from kotor_player2.cluster_store import ClusterStore
with ClusterStore(sys.argv[1]) as store:
    assert store.load_player('Hero')['credits'] == 77
"""
    for root in (folder, backup):
        subprocess.run([sys.executable, '-B', '-c', code, str(root)], check=True, timeout=20)
    assert (folder / 'cluster.db.world').read_bytes() == (backup / 'cluster.db.world').read_bytes()


def test_existing_unmarked_schema_can_be_adopted_once(tmp_path):
    with closing(sqlite3.connect(tmp_path / 'cluster.db', isolation_level=None)) as conn:
        conn.execute('CREATE TABLE players(name TEXT PRIMARY KEY, profile_json TEXT, updated_at REAL)')
        conn.execute('INSERT INTO players VALUES(?,?,?)', ('Hero', json.dumps(dict(credits=77)), 1))
    verify(tmp_path)
    marker = tmp_path / 'cluster.db.world'
    data = marker.read_bytes()
    verify(tmp_path)
    assert marker.read_bytes() == data and data


def test_concurrent_first_opens_agree_on_world(tmp_path):
    gate = Barrier(2)

    def start(name):
        gate.wait(timeout=10)
        with ClusterStore(tmp_path) as store:
            store.save_players({name: dict(credits=77)})
        return (tmp_path / 'cluster.db.world').read_bytes()

    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(start, ['Hero', 'Other'])
    assert a and a == b
    with ClusterStore(tmp_path) as store:
        assert set(store.load_all_players()) == {'Hero', 'Other'}


def test_marker_publication_failure_blocks_use_and_allows_reopen(tmp_path, monkeypatch):
    from kotor_player2 import world_identity

    def fail(*args):
        raise OSError('fixture failure')

    (tmp_path / 'players.json').write_text(json.dumps(dict(Hero=dict(credits=77))))
    with monkeypatch.context() as scoped:
        scoped.setattr(world_identity, 'publish', fail)
        with pytest.raises((sqlite3.OperationalError, OSError)):
            ClusterStore(tmp_path)
    assert not (tmp_path / 'legacy-json-backup').exists()
    verify(tmp_path)


@pytest.mark.parametrize('code', [sqlite3.SQLITE_IOERR, sqlite3.SQLITE_BUSY])
def test_permanent_or_expired_setup_errors_do_not_retry(code, monkeypatch):
    from unittest.mock import Mock
    from kotor_player2 import cluster_store

    failure = sqlite3.OperationalError('fixture')
    failure.sqlite_errorcode = code
    conn = Mock()
    conn.execute.side_effect = failure
    clock = Mock()
    clock.monotonic.side_effect = [0, 6]
    monkeypatch.setattr(cluster_store, 'time', clock)
    with pytest.raises(sqlite3.OperationalError, match='fixture'):
        cluster_store._enable_wal(conn)
    conn.execute.assert_called_once_with('PRAGMA journal_mode=WAL')
    clock.sleep.assert_not_called()


def test_busy_setup_retries_only_journal_pragma(monkeypatch):
    from unittest.mock import Mock, call
    from kotor_player2 import cluster_store

    failure = sqlite3.OperationalError('fixture')
    failure.sqlite_errorcode = sqlite3.SQLITE_BUSY
    conn = Mock()
    cursor = Mock()
    cursor.fetchone.return_value = ('wal',)
    conn.execute.side_effect = [failure, cursor]
    monkeypatch.setattr(cluster_store, 'time', Mock(monotonic=Mock(return_value=0)))
    cluster_store._enable_wal(conn)
    assert conn.execute.call_args_list == [call('PRAGMA journal_mode=WAL')] * 2


def test_interrupted_marker_write_leaves_no_partial_file(tmp_path, monkeypatch):
    from kotor_player2 import world_identity

    def fail(_):
        raise OSError('storage unavailable')

    with monkeypatch.context() as scoped:
        scoped.setattr(world_identity.os, 'fsync', fail)
        with pytest.raises(sqlite3.OperationalError):
            ClusterStore(tmp_path)
    assert not (tmp_path / 'cluster.db.world').exists()
    with ClusterStore(tmp_path) as store:
        assert not store.load_all_players()


def test_concurrent_publication_does_not_expose_partial_marker(tmp_path, monkeypatch):
    import threading
    from kotor_player2 import world_identity

    synced, resume = threading.Event(), threading.Event()
    fsync = world_identity.os.fsync

    def pause(fd):
        fsync(fd)
        if not synced.is_set():
            synced.set()
            assert resume.wait(10)

    monkeypatch.setattr(world_identity.os, 'fsync', pause)
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(create, tmp_path)
        try:
            assert synced.wait(5)
            assert not (tmp_path / 'cluster.db.world').exists()
            with ClusterStore(tmp_path) as second:
                second.save_players({'Other': dict(credits=12)})
        finally:
            resume.set()
        first.result(timeout=10)
    with ClusterStore(tmp_path) as store:
        assert set(store.load_all_players()) == {'Hero', 'Other'}


@pytest.mark.parametrize('wrong', ['main', 'wal'])
def test_foreign_base_or_journal_cannot_mask_the_other_identity(tmp_path, wrong):
    import shutil

    primary, foreign, mixed = (tmp_path / name for name in ('primary', 'foreign', 'mix'))
    mixed.mkdir()
    create(primary)
    create(foreign, credits=11)
    journal = primary if wrong == 'main' else foreign
    with ClusterStore(journal) as active:
        with active.transaction() as db:
            # Put the identity page into the WAL without changing its final value.
            db.execute("INSERT INTO schema_meta VALUES('fixture', 'present')")
        shutil.copyfile(journal / 'cluster.db-wal', mixed / 'cluster.db-wal')
    shutil.copyfile(primary / 'cluster.db.world', mixed / 'cluster.db.world')
    base = (foreign if wrong == 'main' else primary) / 'cluster.db'
    db = mixed / 'cluster.db'
    shutil.copyfile(base, db)
    before = db.read_bytes()
    wal = mixed / 'cluster.db-wal'
    log = wal.read_bytes()
    with pytest.raises(sqlite3.OperationalError, match='[Ww]orld'):
        ClusterStore(mixed)
    assert db.read_bytes() == before and wal.read_bytes() == log
