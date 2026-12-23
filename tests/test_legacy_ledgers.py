"""First conversion of crafting and market records."""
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
from kotor_player2 import mmo_crafting as craft_mod  # noqa: E402
from kotor_player2 import mmo_vendors as vendors_mod  # noqa: E402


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


if __name__ == '__main__':
    unittest.main()
