"""First conversion of profiles and character vaults."""
from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kotor_player2 import cluster_store as store_mod  # noqa: E402


class LegacyCharacterImport(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.primary = self.root / 'players.json'
        self.backup = self.root / 'players.json.bak'
        self.valid = b'{"Owner":{"credits":17},"Guest":{"credits":34}}'

    def open_store(self, keep_open=True):
        return store_mod.ClusterStore(self.root, keep_open=keep_open)

    def assert_paused(self):
        from contextlib import closing

        for keep_open in (True, False):
            with self.assertRaisesRegex(ValueError, '[Ll]egacy') as error:
                with self.open_store(keep_open):
                    pass
            self.assertNotIn('Owner', str(error.exception))
            with closing(sqlite3.connect(self.root / 'cluster.db')) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM players').fetchone()[0], 0)
                self.assertEqual(db.execute('SELECT count(*) FROM player_vaults').fetchone()[0], 0)
                self.assertIsNone(db.execute(
                    "SELECT value FROM schema_meta WHERE key='legacy_players_migrated'").fetchone())
        self.assertFalse((self.root / 'legacy-json-backup').exists())

    def test_truncated_then_repaired_and_reopened(self):
        self.primary.write_bytes(b'{"Owner":')
        self.assert_paused()
        self.assertEqual(self.primary.read_bytes(), b'{"Owner":')
        self.primary.write_bytes(self.valid)
        with self.open_store(False) as store:
            self.assertIn('players', store.migrated_domains)
            self.assertEqual(store.load_player('Guest')['credits'], 34)
            store.save_players({'Owner': {'credits': 88}})
        self.primary.write_bytes(b'{"broken"')
        with self.open_store() as store:
            self.assertNotIn('players', store.migrated_domains)
            self.assertEqual(store.load_player('Owner')['credits'], 88)
            self.assertEqual(store.load_player('Guest')['credits'], 34)

    def test_no_usable_backup_cannot_create_an_empty_world(self):
        self.backup.write_bytes(b'[]')
        self.assert_paused()
        self.primary.write_bytes(b'\xff')
        self.assert_paused()

    def test_mixed_rows_and_duplicate_keys_require_repair(self):
        self.backup.write_bytes(self.valid)
        for data in (b'{"Owner":{"credits":91},"Other":null}', b'{"Owner":{}," ":{} }',
                     b'{"Owner":{},"Owner":{}}', b'{"Owner":{"credits":15,"credits":16}}'):
            with self.subTest(data=data):
                self.primary.write_bytes(data)
                self.assert_paused()
                self.assertEqual(self.primary.read_bytes(), data)
        self.assertEqual(self.backup.read_bytes(), self.valid)

    def test_access_error_does_not_load_older_backup(self):
        from unittest.mock import patch

        self.primary.write_bytes(self.valid)
        self.backup.write_bytes(b'{"Owner":{"credits":1}}')
        read = Path.read_bytes

        def busy(path):
            if path == self.primary:
                raise PermissionError('Owner')
            return read(path)

        with patch.object(Path, 'read_bytes', busy):
            self.assert_paused()
        with self.open_store() as store:
            self.assertEqual(store.load_player('Owner')['credits'], 17)

    def test_directory_is_not_missing(self):
        self.primary.mkdir()
        self.assert_paused()

    def test_absent_primary_and_complete_backup(self):
        self.backup.write_bytes(self.valid)
        with self.open_store() as store:
            self.assertEqual(set(store.load_all_players()), {'Owner', 'Guest'})

    def test_existing_empty_map_is_authoritative(self):
        self.primary.write_bytes(b'{}')
        self.backup.write_bytes(self.valid)
        with self.open_store() as store:
            self.assertEqual(store.load_all_players(), {})
            self.assertIn('players', store.migrated_domains)

    def test_no_unreachable_or_lossy_legacy_binding(self):
        for data in ({' Owner ': {}}, {'Owner': {'name': 'Visitor'}},
                     {'Owner': {'vault_connection': 'Login'}},
                     {'Owner': {'vault_connection': 'Login', 'owner_token': '0'}},
                     {'Owner': {'vault_b64': ['data']}}, {'Owner': {'owner_token': True}},
                     {'Owner': {'vault_connection': 1, 'vault_b64': 'A'}},
                     {'Owner': {'vault_b64': '  '}}):
            with self.subTest(data=data):
                self.primary.write_text(json.dumps(data), encoding='utf-8')
                self.assert_paused()

    def test_numeric_token_and_split_binding_survive_reopen(self):
        self.primary.write_bytes(b'{"Owner":{"vault_connection":"Pilot","owner_token":55,"vault_b64":"QUJD"}}')
        for keep in (True, False):
            with self.open_store(keep) as store:
                self.assertEqual(store.load_vault_record('Owner'), ('Pilot', '55', 'QUJD'))
                self.assertEqual(store.load_player('Owner', include_vault=True)['vault_connection'], 'Pilot')

    def test_second_row_failure_rolls_back_profile_vault_and_marker(self):
        from contextlib import closing

        self.primary.write_bytes(b'{"Owner":')
        self.assert_paused()
        self.primary.write_bytes(b'{"Owner":{"owner_token":"a","vault_b64":"QUJD"},"Guest":{"credits":1}}')
        with closing(sqlite3.connect(self.root / 'cluster.db')) as db:
            db.execute("CREATE TRIGGER fail_next BEFORE INSERT ON players WHEN NEW.name='Guest' "
                       "BEGIN SELECT RAISE(ABORT, 'interrupted'); END")
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'interrupted'):
            with self.open_store():
                pass
        with closing(sqlite3.connect(self.root / 'cluster.db')) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM players').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT count(*) FROM player_vaults').fetchone()[0], 0)
            self.assertIsNone(db.execute(
                "SELECT value FROM schema_meta WHERE key='legacy_players_migrated'").fetchone())
            db.execute('DROP TRIGGER fail_next')
        with self.open_store() as store:
            self.assertEqual(store.load_player('Guest')['credits'], 1)
            self.assertEqual(store.load_vault_record('Owner'), ('Owner', 'a', 'QUJD'))

    def test_unmarked_database_never_merges_or_overwrites_existing_rows(self):
        from contextlib import closing

        for table in ('players', 'player_vaults'):
            with self.subTest(table=table):
                work = self.root / table
                with store_mod.ClusterStore(work) as store:
                    with store.transaction() as db:
                        db.execute("DELETE FROM schema_meta WHERE key='legacy_players_migrated'")
                        if table == 'players':
                            db.execute("INSERT INTO players VALUES ('Owner', '{}', 1)")
                        else:
                            db.execute("INSERT INTO player_vaults (name,owner_token,vault_b64,updated_at) "
                                       "VALUES ('Owner','55','original',1)")
                        before = db.execute(f'SELECT * FROM {table}').fetchall()
                source = work / 'players.json'
                source.write_bytes(b'{"Owner":{"owner_token":"66","vault_b64":"replacement"}}')
                with self.assertRaisesRegex(ValueError, '[Ll]egacy'):
                    with store_mod.ClusterStore(work):
                        pass
                with closing(sqlite3.connect(work / 'cluster.db')) as db:
                    self.assertEqual(db.execute(f'SELECT * FROM {table}').fetchall(), before)
                source.rename(work / 'operator-preserved.json')
                with store_mod.ClusterStore(work) as store:
                    with store.transaction() as db:
                        self.assertEqual(db.execute(f'SELECT * FROM {table}').fetchall(), before)


if __name__ == '__main__':
    unittest.main()
