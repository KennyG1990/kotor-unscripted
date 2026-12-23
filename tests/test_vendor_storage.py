"""Atomic vendor ledger storage, concurrency, rollback and recovery checks (#579)."""
from __future__ import annotations

import sqlite3
import sys
import threading
from pathlib import Path

import pytest

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

import test_mmo_vendors as fixtures  # noqa: E402
from kotor_player2 import cluster_store as store_mod, vendor_purchase, vendor_storage  # noqa: E402
from kotor_player2.mmo_vendors import (  # noqa: E402
    CURATED_HUB_VENDORS,
    SHELF_RENT_COST,
    VendorManager,
)

TARIS_VENDOR_ID = CURATED_HUB_VENDORS['tar_m02aa'].vendor_id


def _make_world(tmp_path: Path, cleanup: list):
    host, daemon = fixtures.MmoVendorsTests()._make_daemon(tmp_path, zone_id='tar_m02aa')
    cleanup.append(daemon.cluster_store)
    return host, daemon


def _snapshot(db_path: Path) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    conn = sqlite3.connect(db_path)
    try:
        listings = conn.execute(
            'SELECT listing_id, state_json FROM vendor_listings ORDER BY listing_id'
        ).fetchall()
        meta = conn.execute(
            'SELECT key, value_json FROM vendor_meta ORDER BY key'
        ).fetchall()
        return listings, meta
    finally:
        conn.close()


def _add_pistol(host, player: str) -> None:
    host.bags[player].append(
        {'resref': 'g_w_blstrpstl001', 'name': 'Blaster Pistol', 'stack': 1, 'equipped': False}
    )


def _add_saber(host, player: str) -> None:
    host.bags[player].append(
        {'resref': 'g_w_lghtsbr01', 'name': 'Lightsaber', 'stack': 1, 'equipped': False}
    )


def _count_resref(host, player: str, resref: str) -> int:
    return sum(
        int(it.get('stack') or 1)
        for it in host.bags[player]
        if not it.get('equipped') and str(it.get('resref') or '').lower() == resref
    )


def _seed_listing(host, daemon, *, now_ts: float = 1_700_000_000.0) -> tuple[bool, str]:
    vm = daemon.vendor_mgr
    ok_s, msg_s = vm.rent_shelf(daemon, host.clients[1], 'Bastila', now_ts=now_ts)
    assert ok_s, msg_s
    ok_r, msg_r = vm.rent_shelf(daemon, host.clients[0], 'Revan', now_ts=now_ts)
    assert ok_r, msg_r
    _add_pistol(host, 'Bastila')
    ok_c, msg_c = vm.consign_item(
        daemon, host.clients[1], 'Bastila', 'Blaster Pistol', 250, now_ts=now_ts
    )
    assert ok_c, msg_c
    return ok_c, msg_c


def _assert_all_operations_paused_safely(
    host,
    daemon,
    db_path: Path,
    before: tuple[list[tuple[str, str]], list[tuple[str, str]]],
    caplog,
) -> None:
    vm = daemon.vendor_mgr
    carth = host.clients[2]
    revan = host.clients[0]
    _add_pistol(host, 'Revan')
    pistol_before = _count_resref(host, 'Revan', 'g_w_blstrpstl001')

    with caplog.at_level('WARNING'):
        ok_rent, msg_rent = vm.rent_shelf(daemon, carth, 'Carth')
        ok_con, msg_con = vm.consign_item(daemon, revan, 'Revan', 'Blaster Pistol', 300)
        npc_sales = vm.tick_npc_buyers(daemon, now_ts=1_700_100_000.0)
        stock = vm.browse_vendor_stock(TARIS_VENDOR_ID)
        ledger = vm.get_owner_ledger('Bastila')
        ok_deed, msg_deed = vm.buy_vendor_deed(daemon, carth, 'Carth')
        directory = vm.list_bazaar_directory('tar_m02aa')

    assert not ok_rent and 'private' not in msg_rent.lower()
    assert not ok_con and 'private' not in msg_con.lower()
    assert not ok_deed and 'private' not in msg_deed.lower()
    assert npc_sales == []
    assert stock == []
    assert ledger['listings'] == []
    assert directory['consignment_vendor'] is None
    assert vm._paused
    assert _count_resref(host, 'Revan', 'g_w_blstrpstl001') == pistol_before
    assert host.wallets['Carth'] == 5000
    assert 'private' not in caplog.text.lower()
    assert _snapshot(db_path) == before


@pytest.mark.parametrize(
    'bad_payload',
    [
        'private data',
        '[]',
        '{"listing_id":"L0001","listing_id":"L0001"}',
        '{"listing_id":"L0001","asking_price":NaN}',
    ],
)
def test_damaged_listing_pauses_without_losing_data_or_leaking(tmp_path, caplog, bad_payload):
    stores: list = []
    try:
        host, daemon = _make_world(tmp_path, stores)
        _seed_listing(host, daemon)
        db_path = daemon.cluster_store.db_path
        conn = sqlite3.connect(db_path)
        try:
            orig_json = conn.execute(
                "SELECT state_json FROM vendor_listings WHERE listing_id = 'L0001'"
            ).fetchone()[0]
            conn.execute(
                "UPDATE vendor_listings SET state_json = ? WHERE listing_id = 'L0001'",
                (bad_payload,),
            )
            conn.commit()
        finally:
            conn.close()

        before = _snapshot(db_path)
        _assert_all_operations_paused_safely(host, daemon, db_path, before, caplog)

        conn = sqlite3.connect(db_path)
        try:
            conn.execute(
                "UPDATE vendor_listings SET state_json = ? WHERE listing_id = 'L0001'",
                (orig_json,),
            )
            conn.commit()
        finally:
            conn.close()

        ok_repair, msg_repair = daemon.vendor_mgr.rent_shelf(daemon, host.clients[2], 'Carth')
        assert ok_repair, msg_repair
        assert not daemon.vendor_mgr._paused
        assert [row['listing_id'] for row in daemon.vendor_mgr.browse_vendor_stock(TARIS_VENDOR_ID)] == ['L0001']
    finally:
        for st in stores:
            st.close()


@pytest.mark.parametrize(
    ('bad_key', 'bad_json'),
    [
        ('shelves', '[1]'),
        ('player_vendors', '[1]'),
        ('npc_quota', '1'),
        ('payout_history', '[null]'),
        ('next_listing_id', 'false'),
        ('next_listing_id', '-1'),
        ('next_listing_id', '1.5'),
        ('next_listing_id', '0'),
        ('next_vendor_id', '0'),
        ('listings', '{}'),
    ],
)
def test_damaged_meta_pauses_without_losing_data_or_leaking(tmp_path, caplog, bad_key, bad_json):
    stores: list = []
    try:
        host, daemon = _make_world(tmp_path, stores)
        _seed_listing(host, daemon)
        db_path = daemon.cluster_store.db_path
        conn = sqlite3.connect(db_path)
        try:
            orig_row = conn.execute(
                'SELECT value_json FROM vendor_meta WHERE key = ?', (bad_key,)
            ).fetchone()
            conn.execute(
                'INSERT OR REPLACE INTO vendor_meta (key, value_json) VALUES (?, ?)',
                (bad_key, bad_json),
            )
            conn.commit()
        finally:
            conn.close()

        before = _snapshot(db_path)
        _assert_all_operations_paused_safely(host, daemon, db_path, before, caplog)

        conn = sqlite3.connect(db_path)
        try:
            if orig_row is None:
                conn.execute('DELETE FROM vendor_meta WHERE key = ?', (bad_key,))
            else:
                conn.execute(
                    'INSERT OR REPLACE INTO vendor_meta (key, value_json) VALUES (?, ?)',
                    (bad_key, orig_row[0]),
                )
            conn.commit()
        finally:
            conn.close()

        ok_repair, msg_repair = daemon.vendor_mgr.rent_shelf(daemon, host.clients[2], 'Carth')
        assert ok_repair, msg_repair
        assert not daemon.vendor_mgr._paused
        assert [row['listing_id'] for row in daemon.vendor_mgr.browse_vendor_stock(TARIS_VENDOR_ID)] == ['L0001']
    finally:
        for st in stores:
            st.close()


def test_competing_shelf_rent_preserves_winner_refunds_loser_and_retries(tmp_path):
    stores: list = []
    try:
        host1, d1 = _make_world(tmp_path, stores)
        host2, d2 = _make_world(tmp_path, stores)
        vm1, vm2 = d1.vendor_mgr, d2.vendor_mgr
        t0 = 1_700_000_000.0

        # Let a separate writer win after debit but before the atomic wallet + shelf commit.
        original = d1._sandbox_op
        competed = {'ran': False}

        def race(op, *args, **kw):
            result = original(op, *args, **kw)
            if op == 'vendor_credits' and not competed['ran']:
                competed['ran'] = True
                ok2, msg2 = vm2.rent_shelf(d2, host2.clients[1], 'Bastila', now_ts=t0 + 1)
                assert ok2, msg2
            return result

        d1._sandbox_op = race
        try:
            ok1, msg1 = vm1.rent_shelf(d1, host1.clients[0], 'Revan', now_ts=t0)
        finally:
            d1._sandbox_op = original

        assert competed['ran']
        assert not ok1
        assert 'refunded' in msg1.lower()
        assert host1.wallets['Revan'] == 5000
        assert 'revan' not in vm1.data['shelves'].get(TARIS_VENDOR_ID, {})

        ok_retry, msg_retry = vm1.rent_shelf(d1, host1.clients[0], 'Revan', now_ts=t0 + 2)
        assert ok_retry, msg_retry
        assert host1.wallets['Revan'] == 5000 - SHELF_RENT_COST

        cold = store_mod.ClusterStore(tmp_path, keep_open=False)
        try:
            state = cold.load_vendors(strict=True)
            shelves = state['shelves'][TARIS_VENDOR_ID]
            assert {'revan', 'bastila'} <= set(shelves.keys())
        finally:
            cold.close()
    finally:
        for st in stores:
            st.close()


def test_competing_consignment_l0002_checks_identity_refunds_item_and_retries_l0003(tmp_path):
    stores: list = []
    try:
        host0, d0 = _make_world(tmp_path, stores)
        t0 = 1_700_000_000.0
        assert d0.vendor_mgr.rent_shelf(d0, host0.clients[2], 'Carth', now_ts=t0)[0]
        assert d0.vendor_mgr.rent_shelf(d0, host0.clients[0], 'Revan', now_ts=t0)[0]
        assert d0.vendor_mgr.rent_shelf(d0, host0.clients[1], 'Bastila', now_ts=t0)[0]
        _add_pistol(host0, 'Carth')
        assert d0.vendor_mgr.consign_item(d0, host0.clients[2], 'Carth', 'Blaster Pistol', 150, now_ts=t0)[0]
        d0.cluster_store.close()
        stores.remove(d0.cluster_store)

        host1, d1 = _make_world(tmp_path, stores)
        host2, d2 = _make_world(tmp_path, stores)
        vm1, vm2 = d1.vendor_mgr, d2.vendor_mgr
        _add_pistol(host1, 'Revan')
        _add_saber(host2, 'Bastila')

        orig_save = vendor_purchase.save_listing
        competed = {'ran': False, 'ok2': False, 'msg2': ''}

        def raced_save(manager, daemon, seller):
            if manager is vm1 and not competed['ran']:
                competed['ran'] = True
                ok2, msg2 = vm2.consign_item(
                    d2, host2.clients[1], 'Bastila', 'Lightsaber', 900, now_ts=t0 + 1
                )
                competed['ok2'] = ok2
                competed['msg2'] = msg2
            return orig_save(manager, daemon, seller)

        vendor_purchase.save_listing = raced_save
        try:
            ok1, msg1 = vm1.consign_item(
                d1, host1.clients[0], 'Revan', 'Blaster Pistol', 450, now_ts=t0
            )
        finally:
            vendor_purchase.save_listing = orig_save

        assert competed['ran']
        assert competed['ok2'] and 'L0002' in competed['msg2'], competed['msg2']
        assert not ok1
        assert 'item returned' in msg1.lower()
        # _same_listing must not confuse Bastila's L0002 with Revan's competing L0002.
        assert _count_resref(host1, 'Revan', 'g_w_blstrpstl001') == 1
        assert not vm1._paused

        ok_retry, msg_retry = vm1.consign_item(
            d1, host1.clients[0], 'Revan', 'Blaster Pistol', 450, now_ts=t0 + 2
        )
        assert ok_retry and 'L0003' in msg_retry, msg_retry
        assert _count_resref(host1, 'Revan', 'g_w_blstrpstl001') == 0

        cold = store_mod.ClusterStore(tmp_path, keep_open=False)
        try:
            state = cold.load_vendors(strict=True)
            assert state['next_listing_id'] == 4
            assert state['listings']['L0001']['owner'] == 'Carth'
            assert state['listings']['L0002']['owner'] == 'Bastila'
            assert state['listings']['L0002']['resref'] == 'g_w_lghtsbr01'
            assert state['listings']['L0003']['owner'] == 'Revan'
            assert state['listings']['L0003']['resref'] == 'g_w_blstrpstl001'
        finally:
            cold.close()
    finally:
        for st in stores:
            st.close()


def test_trigger_commit_failure_rolls_back_atomically_without_leak_and_recovers(tmp_path, caplog):
    stores: list = []
    try:
        host, daemon = _make_world(tmp_path, stores)
        _seed_listing(host, daemon)
        db_path = daemon.cluster_store.db_path
        conn = sqlite3.connect(db_path)
        try:
            conn.execute(
                "CREATE TRIGGER abort_vendor_meta BEFORE INSERT ON vendor_meta "
                "BEGIN SELECT RAISE(ABORT, 'private trigger secret'); END;"
            )
            conn.commit()
        finally:
            conn.close()

        before = _snapshot(db_path)
        _add_pistol(host, 'Revan')
        with caplog.at_level('WARNING'):
            ok, msg = daemon.vendor_mgr.consign_item(
                daemon, host.clients[0], 'Revan', 'Blaster Pistol', 400, now_ts=1_700_000_050.0
            )
        assert not ok
        assert 'private' not in msg.lower()
        assert 'private' not in caplog.text.lower()
        assert _count_resref(host, 'Revan', 'g_w_blstrpstl001') == 1
        assert _snapshot(db_path) == before

        conn = sqlite3.connect(db_path)
        try:
            conn.execute('DROP TRIGGER abort_vendor_meta')
            conn.commit()
        finally:
            conn.close()

        ok_retry, msg_retry = daemon.vendor_mgr.consign_item(
            daemon, host.clients[0], 'Revan', 'Blaster Pistol', 400, now_ts=1_700_000_060.0
        )
        assert ok_retry and 'L0002' in msg_retry, msg_retry
    finally:
        for st in stores:
            st.close()


def test_nested_transaction_guard_refuses_without_deadlock_or_mutation(tmp_path):
    host, daemon = fixtures.MmoVendorsTests()._make_daemon(tmp_path, zone_id='tar_m02aa')
    daemon.cluster_store.close()
    nested_dir = tmp_path / 'nested_state'
    lock = threading.Lock()
    store = store_mod.ClusterStore(nested_dir, lock=lock, keep_open=True)
    vm = VendorManager(nested_dir, lock=lock, cluster_store=store)
    daemon.cluster_store = store
    daemon.vendor_mgr = vm
    try:
        assert vm.rent_shelf(daemon, host.clients[0], 'Revan', now_ts=1_700_000_000.0)[0]
        _add_pistol(host, 'Revan')
        assert vm.consign_item(
            daemon, host.clients[0], 'Revan', 'Blaster Pistol', 300, now_ts=1_700_000_000.0
        )[0]
        _add_pistol(host, 'Revan')
        before = _snapshot(store.db_path)
        revan_cr = host.wallets['Revan']
        bastila_cr = host.wallets['Bastila']
        pistol_n = _count_resref(host, 'Revan', 'g_w_blstrpstl001')

        with store.transaction():
            assert vm._nested()
            assert vm.rent_shelf(daemon, host.clients[2], 'Carth') == (False, vm._PAUSED_MSG)
            assert vm.consign_item(daemon, host.clients[0], 'Revan', 'Blaster Pistol', 350) == (False, vm._PAUSED_MSG)
            assert vm.buy_vendor_deed(daemon, host.clients[1], 'Bastila') == (False, vm._PAUSED_MSG)
            assert vm.tick_npc_buyers(daemon, now_ts=1_700_100_000.0) == []
            assert vm.browse_vendor_stock(TARIS_VENDOR_ID) == []

        assert _snapshot(store.db_path) == before
        assert host.wallets['Revan'] == revan_cr
        assert host.wallets['Bastila'] == bastila_cr
        assert _count_resref(host, 'Revan', 'g_w_blstrpstl001') == pistol_n
        assert [row['listing_id'] for row in vm.browse_vendor_stock(TARIS_VENDOR_ID)] == ['L0001']
        assert not vm._paused
    finally:
        store.close()


def test_sequence_regression_raises_unreadable_market(tmp_path):
    store = store_mod.ClusterStore(tmp_path, keep_open=False)
    try:
        base = {
            'version': 1,
            'next_listing_id': 4,
            'next_vendor_id': 3,
            'shelves': {},
            'player_vendors': {},
            'listings': {},
            'npc_quota': {},
            'payout_history': [],
        }
        rev = store.save_vendors(base, expected=None)

        bad_listing_seq = dict(base, next_listing_id=3)
        with pytest.raises(vendor_storage.UnreadableMarket):
            store.save_vendors(bad_listing_seq, expected=rev)
        with pytest.raises(vendor_storage.UnreadableMarket):
            store.save_vendors(bad_listing_seq)

        bad_vendor_seq = dict(base, next_vendor_id=2)
        with pytest.raises(vendor_storage.UnreadableMarket):
            store.save_vendors(bad_vendor_seq, expected=rev)
        with pytest.raises(vendor_storage.UnreadableMarket):
            store.save_vendors(bad_vendor_seq)

        saved = store.load_vendors(strict=True)
        assert saved['next_listing_id'] == 4
        assert saved['next_vendor_id'] == 3
    finally:
        store.close()


@pytest.mark.parametrize('operation', ['consign', 'stock', 'deed'])
@pytest.mark.parametrize('damage', ['missing', 'reset'])
def test_saved_counter_cannot_replace_another_seller(tmp_path, operation, damage):
    from copy import deepcopy

    stores = []
    try:
        host, daemon = _make_world(tmp_path, stores)
        vm = daemon.vendor_mgr
        buyer, seller = host.clients[:2]
        ts = 1_700_000_000
        if operation == 'deed':
            assert vm.buy_vendor_deed(daemon, seller, 'Bastila')[0]
            counter, table, prefix = 'next_vendor_id', 'player_vendors', 'v'
        else:
            _seed_listing(host, daemon, now_ts=ts)
            if operation == 'stock':
                assert vm.buy_vendor_deed(daemon, buyer, 'Revan')[0]
                assert vm.deploy_vendor(daemon, buyer, 'Revan', 'v0001', 'stronghold', hook_index=3, now_ts=ts)[0]
            host.bags['Revan'].append(dict(resref='g_i_medpac001', name='Medpac', stack=1, equipped=False))
            counter, table, prefix = 'next_listing_id', 'listings', 'L'

        def submit():
            if operation == 'deed':
                return vm.buy_vendor_deed(daemon, buyer, 'Revan')
            if operation == 'stock':
                return vm.stock_vendor_item(daemon, buyer, 'Revan', 'v0001', 'Medpac', 350, now_ts=ts + 1)
            return vm.consign_item(daemon, buyer, 'Revan', 'Medpac', 350, now_ts=ts + 1)

        store = daemon.cluster_store
        original = store.load_vendors(strict=True)[table][prefix + '0001']
        with store.transaction() as db:
            if damage == 'reset':
                db.execute("UPDATE vendor_meta SET value_json='1' WHERE key=?", (counter,))
            else:
                db.execute('DELETE FROM vendor_meta WHERE key=?', (counter,))
        before = _snapshot(store.db_path)
        bags, wallets, commands = deepcopy(host.bags), host.wallets.copy(), len(host.commands)
        ok, message = submit()
        assert not ok and 'paused' in message.lower()
        assert _snapshot(store.db_path) == before
        assert (host.bags, host.wallets, len(host.commands)) == (bags, wallets, commands)
        with store.transaction() as db:
            db.execute("INSERT OR REPLACE INTO vendor_meta (key, value_json) VALUES (?, '2')", (counter,))
        ok, message = submit()
        assert ok, message
        with store_mod.ClusterStore(tmp_path, keep_open=False) as reopened:
            state = reopened.load_vendors(strict=True)
        assert state[table][prefix + '0001'] == original
        assert state[table][prefix + '0002']['owner'] == 'Revan'
        assert state[counter] == 3
    finally:
        for store in stores:
            store.close()


@pytest.mark.parametrize('table,counter,prefix', [
    ('listings', 'next_listing_id', 'L'),
    ('player_vendors', 'next_vendor_id', 'v'),
])
@pytest.mark.parametrize('number', [4, 10000, 2**53 + 1])
def test_counter_behind_a_gap_cannot_be_saved(tmp_path, table, counter, prefix, number):
    state = VendorManager._empty_state()
    state[table] = {prefix + '1': {}, prefix + '_old': {}, f'{prefix}{number:04d}': {}}
    with store_mod.ClusterStore(tmp_path) as store:
        with pytest.raises(vendor_storage.UnreadableMarket):
            store.save_vendors(state, expected=None)
        assert store.load_vendors(strict=True) is None
        state[counter] = number + 1
        store.save_vendors(state, expected=None)
        assert store.load_vendors(strict=True) == state


@pytest.mark.parametrize('pending', [False, True])
def test_older_return_still_reserves_its_original_number(pending):
    item = {'listing_id': 'L0020'}
    stall = {'pending_claim': {'item': item}} if pending else {'claim_items': [item]}
    state = VendorManager._empty_state()
    state['player_vendors']['v1'] = stall
    with pytest.raises(vendor_storage.UnreadableMarket):
        vendor_storage.revision(state)
    state['next_listing_id'] = 21
    assert vendor_storage.revision(state)


@pytest.mark.parametrize('records', [
    {'listings': {'custom': {'listing_id': 'L0001'}}},
    {'listings': {'custom': {'vendor_id': 'v0001'}}},
    {'player_vendors': {'custom': {'vendor_id': 'v0001'}}},
    {'npc_quota': {'seller': [{'listing_id': 'L0001'}]}},
    {'payout_history': [{'vendor_id': 'v0001'}]},
])
def test_retained_market_references_also_reserve_numbers(records):
    state = dict(VendorManager._empty_state(), **records)
    with pytest.raises(vendor_storage.UnreadableMarket):
        vendor_storage.revision(state)
    state.update(next_listing_id=2, next_vendor_id=2)
    assert vendor_storage.revision(state)


def test_unpadded_or_custom_keys_do_not_collide_with_new_ids():
    state = VendorManager._empty_state()
    state['listings'] = {'L1': {}, 'L00001': {}, 'L_pending': {}}
    state['player_vendors'] = {'v1': {}, 'v00001': {}}
    assert vendor_storage.revision(state)
