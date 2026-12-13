"""SQLite WAL concurrency, atomic rollback, blob separation, and legacy migration tests (`DATA-1`)."""
from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kotor_player2 import cluster_store as store_mod  # noqa: E402
from kotor_player2 import conquest as conquest_mod  # noqa: E402
from kotor_player2 import mmo_crafting as craft_mod  # noqa: E402
from kotor_player2 import mmo_social as social_mod  # noqa: E402
from kotor_player2 import mmo_vendors as vendors_mod  # noqa: E402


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


class LegacyLedgerImport(unittest.TestCase):
    domains = (('crafting', 'players', 'crafting_meta'), ('vendors', 'listings', 'vendor_meta'))

    def check_refusal(self, root, kind, payload):
        from contextlib import closing

        source = root / (kind + '.json')
        source.write_bytes(payload)
        with self.assertRaisesRegex(ValueError, '[Ll]egacy'):
            with store_mod.ClusterStore(root):
                pass
        self.assertEqual(source.read_bytes(), payload)
        with closing(sqlite3.connect(root / 'cluster.db')) as db:
            self.assertIsNone(db.execute('SELECT value FROM schema_meta WHERE key=?',
                                         ('legacy_' + kind + '_migrated',)).fetchone())
        self.assertFalse((root / 'legacy-json-backup' / source.name).exists())

    def test_unreadable_or_partial_ledger_does_not_hide_rows(self):
        for kind, key, _ in self.domains:
            cases = [b'{', b'[]', b'{"version":1,"unknown_records":{}}',
                     json.dumps({key: {'a': {}, 'b': None}}).encode(),
                     json.dumps({key: []}).encode(),
                     json.dumps({key: {' a': {}}}).encode(),
                     ('{"' + key + '":{"a":{},"a":{}}}').encode()]
            for data in cases:
                with self.subTest(kind=kind, data=data), tempfile.TemporaryDirectory() as tmp:
                    self.check_refusal(Path(tmp), kind, data)

    def test_bad_metadata_and_ambiguous_rows(self):
        for kind, data in [('crafting', {'players': {'A': {}, 'a': {}}}),
                           ('crafting', {'pending_payouts': []}),
                           ('crafting', {'next_order_id': False}),
                           ('vendors', {'payout_history': {}}),
                           ('vendors', {'shelves': []}),
                           ('vendors', {'next_listing_id': 0})]:
            with self.subTest(kind=kind, data=data), tempfile.TemporaryDirectory() as tmp:
                self.check_refusal(Path(tmp), kind, json.dumps(data).encode())

    def test_unmarked_ledger_metadata_is_preserved(self):
        from contextlib import closing

        for kind, key, table in self.domains:
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                with store_mod.ClusterStore(root) as store:
                    with store.transaction() as db:
                        db.execute('DELETE FROM schema_meta WHERE key=?', ('legacy_' + kind + '_migrated',))
                        db.execute(f"INSERT INTO {table} VALUES ('version', '2')")
                self.check_refusal(root, kind, json.dumps({key: {}, 'version': 1}).encode())
                with closing(sqlite3.connect(root / 'cluster.db')) as db:
                    self.assertEqual(db.execute(f'SELECT * FROM {table}').fetchall(), [('version', '2')])

    def test_first_allocation_cannot_reuse_an_imported_id(self):
        examples = (
            ('vendors', {'listings': {'L0001': {}}}),
            ('vendors', {'player_vendors': {'v0010': {}}, 'next_vendor_id': 3}),
            ('crafting', {'crafted_ledger': {'cr00001': {}}}),
            ('crafting', {'players': {'a': {'subcomponents': [{'sub_id': 'sc0002'}]}}}),
            ('crafting', {'work_orders': [{'order_id': 'wo0005'}]}),
            ('crafting', {'harvesters': [{'harvester_id': 'hv0007'}], 'next_harvester_id': 7}),
        )
        for kind, data in examples:
            with self.subTest(kind=kind, data=data), tempfile.TemporaryDirectory() as tmp:
                self.check_refusal(Path(tmp), kind, json.dumps(data).encode())

    def test_fresh_managers_allocate_after_imported_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            craft = dict(crafted_ledger={'cr00001': {}}, next_craft_id=2,
                         players={'a': {'subcomponents': [{'sub_id': 'sc0002'}]}}, next_sub_id=3,
                         work_orders=[{'order_id': 'wo0005'}], next_order_id=6,
                         harvesters=[{'harvester_id': 'hv0007'}], next_harvester_id=8)
            vendor = dict(listings={'L0001': {'status': 'listed'}}, next_listing_id=2,
                          player_vendors={'v0010': {}}, next_vendor_id=11)
            (root / 'vendors.json').write_text(json.dumps(vendor), encoding='utf-8')
            (root / 'crafting.json').write_text(json.dumps(craft), encoding='utf-8')
            with store_mod.ClusterStore(root):
                pass
            with store_mod.ClusterStore(root) as store:
                market = vendors_mod.VendorManager(root, lock=store.lock, cluster_store=store)
                maker = craft_mod.CraftingManager(root, lock=store.lock, cluster_store=store)
                self.assertEqual(market._alloc_listing_id(), 'L0002')
                self.assertEqual(market._alloc_vendor_id(), 'v0011')
                self.assertEqual(maker._alloc_sub_id_unlocked(), 'sc0003')
                self.assertEqual(maker._alloc_craft_id_unlocked(), 'cr00002')
                self.assertEqual(maker._alloc_order_id_unlocked(), 'wo0006')
                self.assertEqual(maker._alloc_harvester_id_unlocked(), 'hv0008')

    def test_repair_rolls_forward_all_domains_once(self):
        from contextlib import closing

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'players.json').write_bytes(b'{"Owner":{"credits":77}}')
            craft = {'players': {'owner': {'stock': 3}}, 'pending_payouts': {'owner': 7}}
            (root / 'crafting.json').write_text(json.dumps(craft), encoding='utf-8')
            self.check_refusal(root, 'vendors', b'{"listings":{"a":{},"b":null}}')
            with closing(sqlite3.connect(root / 'cluster.db')) as db:
                for table in ('players', 'crafting_players', 'vendor_listings', 'crafting_meta'):
                    self.assertEqual(db.execute(f'SELECT count(*) FROM {table}').fetchone()[0], 0)
            vendor = {'listings': {'L1': {'price': 120}}, 'next_listing_id': 2, 'payout_history': []}
            (root / 'vendors.json').write_text(json.dumps(vendor), encoding='utf-8')
            for keep in (True, False):
                with store_mod.ClusterStore(root, keep_open=keep) as store:
                    self.assertEqual(store.load_player('Owner')['credits'], 77)
                    self.assertEqual(store.load_crafting(), craft)
                    self.assertEqual(store.load_vendors(strict=True), vendor)
                (root / 'vendors.json').write_bytes(b'{')
                (root / 'crafting.json').write_bytes(b'{')


class WorldImport(unittest.TestCase):
    def test_identifiers_survive_manager_save_and_disband(self):
        from kotor_player2.mmo_raids import OpsGroupManager
        from kotor_player2.mmo_social import GuildManager

        for identity in ({}, {'id': '5'}, {'id': 5.0}):
            with self.subTest(identity=identity), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                row = dict(identity, leader='Leader', squads=[['Leader']])
                (root / 'ops_groups.json').write_text(json.dumps({'groups': {'5': row}}), encoding='utf-8')
                with store_mod.ClusterStore(root) as store:
                    manager = OpsGroupManager(root, cluster_store=store)
                    self.assertTrue(manager.leave('Leader')[0])
                    self.assertEqual(store.load_ops_groups(), ({}, {}, 6))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'guilds.json').write_bytes(b'{"abc":{"tag":"abc","leader":"a","members":["a"]}}')
            (root / 'guild_invites.json').write_bytes(b'{"New":"abc"}')
            with store_mod.ClusterStore(root) as store:
                GuildManager(root, cluster_store=store)._save()
                records, invites = store.load_guilds()
                self.assertEqual(invites, {'new': 'ABC'})
                self.assertEqual(records['ABC']['tag'], 'ABC')

    def test_oversized_invites_do_not_abort_or_round_group_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            group = 2**53 + 1
            data = {'groups': {str(group): {'id': group}}, 'next_ops_id': 2**63,
                    'invites': {'Bad': 2**63, 'Good': str(group), 'AlsoBad': '1e500', 'Stale': group + 1}}
            (root / 'ops_groups.json').write_text(json.dumps(data), encoding='utf-8')
            with store_mod.ClusterStore(root) as store:
                self.assertEqual(store.load_ops_groups(),
                                 ({group: {'id': group}}, {'good': group}, group + 1))

    def test_incomplete_sources_remain_retryable(self):
        from contextlib import closing

        for name, raw in (
                ('conquest', b'{"territories":{"tar_m03aa":{},"x":null}}'),
                ('conquest', b'{"territories":{},"history":{}}'),
                ('conquest', b'{"territories":{},"save_seq":-1}'),
                ('conquest', b'{"territories":{},"cooldowns":{"Hero:z":1,"hero:z":2}}'),
                ('conquest', b'{"territories":{},"rally_cooldowns":{"Hero:z":1,"hero:z":2}}'),
                ('conquest', b'{"territories":{},"extra_saved_data":123}'),
                ('guilds', b'{"ABC":{"leader":"a"},"DEF":null}'),
                ('guilds', b'{"ABC":{},"ABC":{}}'),
                ('guild_invites', b'{"Owner":"ABC","owner":"DEF"}'),
                ('guild_invites', b'{"Owner":null}'),
                ('guild_invites', b'{"Owner":"MISSING"}'),
                ('guilds', b'{"ABC":{"tag":"DEF"}}'),
                ('ops_groups', b'{"groups":{"9223372036854775807":{}}}'),
                ('ops_groups', b'{"groups":{"1":{"id":1},"01":{"id":1}}}'),
                ('ops_groups', b'{"groups":{"1":{"id":2}}}'),
                ('ops_groups', b'{"groups":{"1":null}}'),
                ('ops_groups', b'{"groups":[]}'),
                ('ops_groups', b'{"groups":{"1":{"id":1}},"invites":{"a":1,"A":2}}')):
            with self.subTest(name=name, raw=raw), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / 'players.json').write_bytes(b'{"Player":{"credits":7}}')
                path = root / (name + '.json')
                path.write_bytes(raw)
                with self.assertRaisesRegex(ValueError, '[Ll]egacy'):
                    with store_mod.ClusterStore(root):
                        pass
                self.assertEqual(path.read_bytes(), raw)
                with closing(sqlite3.connect(root / 'cluster.db')) as db:
                    self.assertEqual(db.execute('SELECT count(*) FROM players').fetchone()[0], 0)
                    self.assertEqual(db.execute(
                        "SELECT count(*) FROM schema_meta WHERE key LIKE 'legacy_%_migrated'").fetchone()[0], 0)
                self.assertFalse((root / 'legacy-json-backup').exists())

    def test_conquest_backup_and_no_fallback_on_unavailable_storage(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p = root / 'conquest.json'
            p.write_bytes(b'{"territories":')
            (root / 'conquest.json.bak').write_bytes(b'{"territories":{},"save_seq":3}')
            read = Path.read_bytes

            def busy(path):
                if path == p:
                    raise PermissionError('private')
                return read(path)

            with patch.object(Path, 'read_bytes', busy):
                with self.assertRaisesRegex(ValueError, '[Ll]egacy'):
                    with store_mod.ClusterStore(root):
                        pass
            with store_mod.ClusterStore(root) as store:
                self.assertEqual(store.load_conquest()['save_seq'], 3)
            p.write_bytes(b'{"territories":{},"save_seq":4}')
            with store_mod.ClusterStore(root) as store:
                self.assertEqual(store.load_conquest()['save_seq'], 3)

    def test_corrupt_guild_file_with_valid_invites_can_be_repaired(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            guild = root / 'guilds.json'
            guild.write_bytes(b'{')
            (root / 'guild_invites.json').write_bytes(b'{"New":"ABC"}')
            with self.assertRaisesRegex(ValueError, '[Ll]egacy'):
                with store_mod.ClusterStore(root):
                    pass
            guild.write_bytes(b'{"ABC":{"tag":"ABC","leader":"a","members":["a"]}}')
            for mode in (False, True):
                with store_mod.ClusterStore(root, keep_open=mode) as store:
                    records, invites = store.load_guilds()
                    self.assertEqual(records['ABC']['leader'], 'a')
                    self.assertEqual(invites, {'new': 'ABC'})

    def test_unmarked_tables_cannot_be_overwritten(self):
        for domain, filename, payload, sql in (
            ('conquest', 'conquest', b'{"territories":{}}', "INSERT INTO conquest_meta VALUES ('save_seq','9')"),
            ('guilds', 'guilds', b'{}', "INSERT INTO guild_invites VALUES ('a','ABC')"),
            ('ops_groups', 'ops_groups', b'{}', "INSERT INTO ops_invites VALUES ('a',5)"),
            ('ops_groups', 'ops_groups', b'{}', "INSERT INTO ops_meta VALUES ('next_ops_id','8')"),
        ):
            with self.subTest(sql=sql), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                with store_mod.ClusterStore(root) as store:
                    with store.transaction() as db:
                        db.execute('DELETE FROM schema_meta WHERE key=?', ('legacy_' + domain + '_migrated',))
                        db.execute(sql)
                path = root / (filename + '.json')
                path.write_bytes(payload)
                with self.assertRaisesRegex(ValueError, '[Ll]egacy'):
                    with store_mod.ClusterStore(root):
                        pass
                path.rename(root / 'held.json')
                with store_mod.ClusterStore(root) as store:
                    with store.transaction() as db:
                        self.assertEqual(db.execute('SELECT count(*) FROM ' + sql.split()[2]).fetchone()[0], 1)


class ClusterStoreTests(unittest.TestCase):
    def test_vault_blob_separation_and_submillisecond_hot_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            with store_mod.ClusterStore(tmp, keep_open=True) as store:
                heavy_b64 = 'Q' * 32768
                seed_players = {
                    f'Hero{i}': {
                        'name': f'Hero{i}',
                        'credits': 500 + i,
                        'xp_granted': 100 * i,
                        'owner_token': f'tok_{i}',
                        'vault_b64': heavy_b64,
                    }
                    for i in range(20)
                }
                self.assertEqual(store.save_players(seed_players, write_vaults=True), 20)
                self.assertEqual(store.vault_blob_writes, 20)

                # Confirm WAL mode + vault_b64 excluded from players.profile_json
                conn = sqlite3.connect(store.db_path)
                try:
                    jmode = conn.execute('PRAGMA journal_mode').fetchone()[0]
                    self.assertEqual(str(jmode).lower(), 'wal')
                    pjson = conn.execute("SELECT profile_json FROM players WHERE name = 'Hero5'").fetchone()[0]
                    self.assertNotIn('vault_b64', pjson)
                    self.assertNotIn('QQQQ', pjson)
                    v_ts_before = conn.execute(
                        "SELECT updated_at FROM player_vaults WHERE name = 'Hero5'"
                    ).fetchone()[0]
                finally:
                    conn.close()

                # 200 hot-path profile updates on Hero5 MUST skip player_vaults & stay < 1.0ms avg
                t0 = time.perf_counter()
                for step in range(200):
                    store.save_players(
                        {'Hero5': {**seed_players['Hero5'], 'credits': 505 + step, 'xp_granted': 500 + step}},
                        write_vaults=False,
                    )
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                avg_ms = elapsed_ms / 200.0
                self.assertEqual(store.vault_blob_writes, 20)
                self.assertLess(avg_ms, 1.0, f'Expected <1.0ms per WAL row update, got {avg_ms:.3f}ms')

                loaded_single = store.load_player('Hero5', include_vault=False)
                self.assertEqual(loaded_single['credits'], 505 + 199)
                tok, b64 = store.load_player_vault('Hero5')
                self.assertEqual(tok, 'tok_5')
                self.assertEqual(len(b64), 32768)

                conn2 = sqlite3.connect(store.db_path)
                try:
                    v_ts_after = conn2.execute(
                        "SELECT updated_at FROM player_vaults WHERE name = 'Hero5'"
                    ).fetchone()[0]
                    self.assertEqual(v_ts_before, v_ts_after)
                finally:
                    conn2.close()

    def test_atomic_multi_system_transaction_rollback_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            with store_mod.ClusterStore(tmp, keep_open=True) as store:
                store.save_players({'Hero': {'name': 'Hero', 'credits': 500}})
                cmgr = conquest_mod.ConquestManager(tmp, galaxy_mode='k1', cluster_store=store, lock=store.lock)
                cmgr.apply_beacon_action('tar_m03aa', 'Scout', 'hidden_beks', delta=10.0, now=100.0)
                initial_conquest = dict(cmgr.data)

                with self.assertRaises(RuntimeError):
                    with store.transaction():
                        store.save_players_unlocked({'Hero': {'name': 'Hero', 'credits': 99999}})
                        bad_state = json.loads(json.dumps(initial_conquest))
                        bad_state['territories']['tar_m03aa']['owner'] = 'jedi_order'
                        bad_state['save_seq'] = int(bad_state.get('save_seq') or 0) + 1
                        store.save_conquest_unlocked(bad_state)
                        raise RuntimeError('simulated crash mid-transaction')

                self.assertEqual(store.load_player('Hero')['credits'], 500)
                self.assertEqual(store.load_conquest()['territories']['tar_m03aa']['owner'], '')

    def test_legacy_json_and_corrupt_backup_lossless_migration_all_5_domains(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Corrupt primary players.json + valid players.json.bak
            (root / 'players.json').write_text('{"Hero": {"credits":', encoding='utf-8')
            (root / 'players.json.bak').write_text(json.dumps({
                'Hero': {'name': 'Hero', 'credits': 1234, 'owner_token': 'tok9', 'vault_b64': 'QUJD'},
                'Mira': {'name': 'Mira', 'credits': 777},
            }), encoding='utf-8')

            cmgr_seed = {'version': 1, 'galaxy_mode': 'k1', 'save_seq': 7, 'territories': {
                'tar_m03aa': {'zone_id': 'tar_m03aa', 'owner': 'sith_academy', 'challenger': 'hidden_beks', 'progress': 40.0, 'challenger_pressure': {'hidden_beks': 40.0}},
            }, 'cooldowns': {'h:tar_m03aa': 1234.0}, 'rally_cooldowns': {}, 'history': [{'winner': 'sith_academy'}]}
            (root / 'conquest.json').write_text(json.dumps(cmgr_seed), encoding='utf-8')

            (root / 'guilds.json').write_text(json.dumps({
                'ORDO': {'tag': 'ORDO', 'name': 'Clan Ordo', 'leader': 'Hero', 'members': ['Hero', 'Mira']}
            }), encoding='utf-8')
            (root / 'guild_invites.json').write_text(json.dumps({'cando': 'ORDO'}), encoding='utf-8')

            (root / 'crafting.json').write_text(json.dumps({
                'version': 1, 'server_seed': 42, 'next_sub_id': 9, 'next_craft_id': 4, 'next_order_id': 2,
                'players': {'hero': {'name': 'Hero', 'specializations': ['artifice']}},
                'crafted_ledger': {'cr00001': {'name': 'Master Saber'}},
                'work_orders': [], 'pending_deliveries': {}, 'pending_payouts': {},
            }), encoding='utf-8')

            (root / 'vendors.json').write_text(json.dumps({
                'version': 1, 'next_listing_id': 3, 'next_vendor_id': 2,
                'shelves': {}, 'player_vendors': {}, 'npc_quota': {}, 'payout_history': [],
                'listings': {'L0001': {'listing_id': 'L0001', 'resref': 'g_w_vbroswrd01', 'price': 250, 'status': 'listed'}},
            }), encoding='utf-8')

            with store_mod.ClusterStore(root, keep_open=True) as store:
                self.assertEqual(set(store.migrated_domains), {'players', 'conquest', 'guilds', 'crafting', 'vendors'})
                self.assertEqual(store.load_player('Hero')['credits'], 1234)
                self.assertEqual(store.load_player_vault('Hero'), ('tok9', 'QUJD'))
                self.assertEqual(store.load_player('Mira')['credits'], 777)

                cm = conquest_mod.ConquestManager(root, galaxy_mode='k1', cluster_store=store, lock=store.lock)
                self.assertEqual(cm.get_territory('tar_m03aa')['owner'], 'sith_academy')
                self.assertEqual(cm.data['save_seq'], 7)

                gm = social_mod.GuildManager(root, cluster_store=store, lock=store.lock)
                self.assertEqual(gm.guild_of('Mira')['tag'], 'ORDO')
                self.assertEqual(gm.invites['cando'], 'ORDO')

                crm = craft_mod.CraftingManager(root, cluster_store=store, lock=store.lock)
                self.assertEqual(crm.get_specializations('Hero'), ['artifice'])
                self.assertIn('cr00001', crm.data['crafted_ledger'])

                vm = vendors_mod.VendorManager(root, cluster_store=store, lock=store.lock)
                self.assertEqual(vm.data['listings']['L0001']['price'], 250)

                for fname in ('players.json.bak', 'conquest.json', 'guilds.json', 'crafting.json', 'vendors.json'):
                    self.assertTrue((root / 'legacy-json-backup' / fname).is_file())

    def test_12_thread_concurrent_writes_under_wal(self):
        with tempfile.TemporaryDirectory() as tmp:
            shared_lock = threading.RLock()
            with store_mod.ClusterStore(tmp, lock=shared_lock, keep_open=True) as store:
                cm = conquest_mod.ConquestManager(tmp, galaxy_mode='k1', lock=shared_lock, cluster_store=store, cooldown_sec=0.0)
                errors = []

                def _worker(tid: int):
                    try:
                        for step in range(15):
                            pname = f'P{tid}'
                            store.save_players({pname: {'name': pname, 'credits': 100 + step}})
                            cm.apply_beacon_action('tar_m03aa', pname, 'jedi_order', delta=1.0, now=1000.0 + step)
                    except Exception as exc:
                        errors.append(exc)

                threads = [threading.Thread(target=_worker, args=(i,)) for i in range(12)]
                for th in threads:
                    th.start()
                for th in threads:
                    th.join(timeout=15.0)
                self.assertEqual(errors, [])
                self.assertEqual(len(store.load_all_players(include_vaults=False)), 12)

    def test_ops_groups_legacy_json_migration_and_cross_shard_reload(self):
        from kotor_player2 import mmo_raids as raids_mod
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'ops_groups.json').write_text(
                json.dumps({
                    'next_ops_id': 4,
                    'groups': {'3': {'id': 3, 'leader': 'Hero1', 'zone_id': 'raid_star_forge', 'squads': [['Hero1', 'Hero2']]}},
                    'invites': {'Hero3': 3},
                }),
                encoding='utf-8',
            )
            with store_mod.ClusterStore(root, keep_open=True) as store:
                self.assertIn('ops_groups', store.migrated_domains)
                self.assertTrue((root / 'legacy-json-backup' / 'ops_groups.json').is_file())
                om1 = raids_mod.OpsGroupManager(root, lock=store.lock, cluster_store=store)
                om2 = raids_mod.OpsGroupManager(root, lock=store.lock, cluster_store=store)
                self.assertEqual(om2.ops_of('Hero2')['id'], 3)
                om1.leave('Hero2')
                self.assertIsNone(om2.ops_of('Hero2'))
                self.assertTrue(om2.same_ops('Hero1', 'Hero1'))

    def test_arch1_targeted_vendor_listing_upsert_delta(self):
        with tempfile.TemporaryDirectory() as tmp:
            with store_mod.ClusterStore(tmp, keep_open=True) as store:
                listings = {
                    f'L{i:04d}': {
                        'listing_id': f'L{i:04d}',
                        'vendor_id': 'hub_tar_m02aa',
                        'owner': f'Player{i % 3}',
                        'asking_price': 100 + i,
                        'status': 'listed',
                    }
                    for i in range(1, 21)
                }
                state = {'version': 1, 'next_listing_id': 21, 'next_vendor_id': 1, 'listings': listings}
                store.save_vendors(state)
                self.assertEqual(store.vendor_listing_row_writes, 20)

                # Mutate ONLY 1 listing -> exactly 1 row mutation executed in SQLite
                b0 = store.vendor_listing_row_writes
                state['listings']['L0005']['asking_price'] = 999
                store.save_vendors(state)
                self.assertEqual(store.vendor_listing_row_writes - b0, 1)

                # Unchanged save executes 0 row writes
                b1 = store.vendor_listing_row_writes
                store.save_vendors(state)
                self.assertEqual(store.vendor_listing_row_writes - b1, 0)

                # Delete ONLY 1 listing -> exactly 1 row delete executed
                b2 = store.vendor_listing_row_writes
                state['listings'].pop('L0001')
                store.save_vendors(state)
                self.assertEqual(store.vendor_listing_row_writes - b2, 1)

            with store_mod.ClusterStore(tmp, keep_open=False) as store2:
                reloaded = store2.load_vendors()
                self.assertEqual(len(reloaded['listings']), 19)
                self.assertNotIn('L0001', reloaded['listings'])
                self.assertEqual(reloaded['listings']['L0005']['asking_price'], 999)

    def test_nan_inf_rejected_in_save_and_resilient_ops_migration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Legacy ops_groups.json with malformed invite values + bad next_ops_id must NOT abort cluster boot
            (root / 'ops_groups.json').write_text(
                json.dumps({
                    'next_ops_id': 'bad-id',
                    'groups': {'5': {'id': 5, 'leader': 'Hero1', 'zone_id': 'raid_star_forge', 'squads': [['Hero1', 'Hero2']]}},
                    'invites': {'BadStr': 'bad', 'NoneInvite': None, 'BoolInvite': True, 'ValidInvite': 5},
                }),
                encoding='utf-8',
            )
            with store_mod.ClusterStore(root, keep_open=True) as store:
                self.assertIn('ops_groups', store.migrated_domains)
                groups, invites, next_oid = store.load_ops_groups()
                self.assertIn(5, groups)
                self.assertEqual(invites, {'validinvite': 5})
                self.assertEqual(next_oid, 6)

                # save_players rejects NaN / Infinity and rolls back cleanly without corrupting SQLite
                store.save_players({'Hero1': {'name': 'Hero1', 'credits': 750}})
                with self.assertRaises(ValueError):
                    store.save_players({'Hero1': {'name': 'Hero1', 'credits': float('nan')}})
                with self.assertRaises(ValueError):
                    store.save_players({'Hero1': {'name': 'Hero1', 'credits': float('inf')}})
                self.assertEqual(store.load_player('Hero1')['credits'], 750)


if __name__ == '__main__':
    unittest.main()
