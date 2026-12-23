"""First conversion of shared territories, guilds and raid groups."""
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


if __name__ == '__main__':
    unittest.main()
