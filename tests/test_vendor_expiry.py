"""Exercise the expiry transaction against real temporary cluster databases."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import sqlite3
import threading
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import test_mmo_vendors as fixtures
from kotor_player2 import mmo_vendors as market, vendor_expiry
from kotor_player2.cluster_store import profile_version, profile_payload, transaction_held

NOW = 1_700_000_000
ITEM = 'g_i_medeqpmnt01'


@pytest.fixture
def area(tmp_path):
    _, area = fixtures.MmoVendorsTests()._make_daemon(tmp_path)
    vendor = area.vendor_mgr
    vendor.data['player_vendors']['v1'] = dict(
        vendor_id='v1', owner='Revan', owner_lower='revan', name='Market',
        deployment_type='bazaar_stall', lease_expires_at=NOW - market.STALL_GRACE_SEC,
        accrued_credits=950, claim_items=[])
    vendor.data['listings']['L1'] = dict(
        listing_id='L1', vendor_id='v1', store_kind='player_vendor', owner='Revan',
        owner_lower='revan', resref=ITEM, name='Medpac', asking_price=1,
        status='listed', listed_at=NOW - 86400)
    vendor._save_unlocked()
    try:
        yield area
    finally:
        area.cluster_store.close()


def reap(area):
    return area.vendor_mgr.reap_expired_stalls(area, now_ts=NOW)


def check_once(area):
    db = area.cluster_store
    player = db.load_player('Revan')
    assert player['bank_credits'] == 950
    assert player['bank_items'] == [dict(resref=ITEM, name='Medpac', count=1)]
    state = db.load_vendors()
    stall = state['player_vendors']['v1']
    assert (stall['deployment_type'], stall['accrued_credits']) == ('packed', 0)
    assert state['listings']['L1']['status'] == 'reclaimed_to_vault'


@pytest.mark.parametrize('fault', ['late', 'cancel', 'player'])
def test_abort_rollback_retry_reopen(area, tmp_path, fault):
    store = area.cluster_store
    player = area._ensure_player('Revan', mark_dirty=True)
    area._save_players(names=['Revan'])
    player['xp_granted'] = 170
    old = deepcopy((area.players, area._profile_versions, area.vendor_mgr.data))
    before = store.load_player('Revan'), store.load_vendors()
    failure = KeyboardInterrupt if fault == 'cancel' else OSError
    method = 'save_players_unlocked' if fault == 'player' else 'save_vendors_unlocked'
    original = getattr(store, method)

    def interrupt(*args, **kwargs):
        original(*args, **kwargs)
        assert store.load_player_unlocked('Revan')['bank_credits'] == 950
        raise failure()

    with patch.object(store, method, interrupt), patch.object(market, 'sync_zone_vendors') as sync:
        with pytest.raises(failure):
            reap(area)
        sync.assert_not_called()
    assert old == (area.players, area._profile_versions, area.vendor_mgr.data)
    assert before == (store.load_player('Revan'), store.load_vendors())
    assert reap(area)[0]['credits_returned'] == 950
    assert player is area.players['Revan'] and player['bank_credits'] == 950
    assert area._profile_versions['Revan'] == profile_version(profile_payload(player))
    store.close()
    _, restarted = fixtures.MmoVendorsTests()._make_daemon(tmp_path)
    try:
        assert not reap(restarted)
        check_once(restarted)
        assert restarted.players['Revan']['xp_granted'] == 170
    finally:
        restarted.cluster_store.close()


def test_two_maintenance_workers(area, tmp_path):
    _, other = fixtures.MmoVendorsTests()._make_daemon(tmp_path)
    ready = threading.Barrier(2)

    def run(worker):
        ready.wait(timeout=5)
        return reap(worker)

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(len(out) for out in pool.map(run, [area, other])) == [0, 1]
        check_once(other)
    finally:
        other.cluster_store.close()


def test_shared_plain_lock_no_nested_commit_or_host_calls(area):
    store = area.cluster_store
    area.shared_players_lock = store.lock = area.vendor_mgr.lock = threading.Lock()
    with store.transaction():
        with pytest.raises(RuntimeError):
            reap(area)

    def outside(*args):
        assert not transaction_held(store.lock) and not store.lock.locked()

    with patch.object(market, 'sync_zone_vendors', outside), patch.object(
            area, '_sandbox_op', side_effect=AssertionError):
        assert reap(area)
    check_once(area)


@pytest.mark.parametrize('reason', ['held', 'refresh', 'newer', 'invalid', 'alias', 'pending',
                                    'items', 'dirty_bank', 'payout', 'purchase_pending', 'delivered',
                                    'owner', 'negative', 'metadata', 'claims'])
def test_defer_unresolved_returns(area, reason):
    store, vendor = area.cluster_store, area.vendor_mgr
    player = area._ensure_player('Revan', mark_dirty=True)
    area._save_players(names=['Revan'])
    stall = vendor.data['player_vendors']['v1']
    row = vendor.data['listings']['L1']
    if reason == 'held':
        area._held_profiles.add('revan')
    elif reason == 'refresh':
        area._weekly_refresh_required.add('Revan')
    elif reason == 'newer':
        store.save_players({'Revan': dict(player, bank_credits=17)})
    elif reason == 'invalid':
        with store.transaction() as db:
            db.execute("UPDATE players SET profile_json='broken'")
    elif reason == 'alias':
        store.save_players({'REVAN': dict(player, name='REVAN')})
    elif reason == 'pending':
        player['bank_pending'] = {}
    elif reason == 'items':
        player['bank_items'] = {'damaged': 'keep'}
    elif reason == 'dirty_bank':
        player['bank_items'] = [dict(resref=ITEM, count=-5)]
    elif reason == 'payout':
        stall['pending_payout'] = {}
    elif reason in ('purchase_pending', 'delivered'):
        row['status'] = reason
    elif reason == 'owner':
        row['owner'] = 'Bastila'
    elif reason == 'negative':
        stall['accrued_credits'] = -1
    elif reason == 'metadata':
        row['metadata'] = 'bad'
    elif reason == 'claims':
        stall['claim_items'] = [dict(listing_id='L1', resref=ITEM)]
    vendor._save_unlocked()
    before = deepcopy((store.load_vendors(), store.load_player('Revan'), player))
    assert not reap(area)
    assert before == (store.load_vendors(), store.load_player('Revan'), player)


def test_unreadable_listing_prevents_partial_rewrite(area):
    with area.cluster_store.transaction() as db:
        db.execute("INSERT INTO vendor_listings VALUES ('L2','unreadable',123)")
    assert market.sync_zone_vendors(area) == {'paused': True}
    assert market.step_vendors(area) == {'paused': True}
    assert sum('Trading paused' in event for event in area.events) == 1
    with pytest.raises(ValueError):
        reap(area)
    with area.cluster_store.transaction() as db:
        assert db.execute("SELECT state_json FROM vendor_listings WHERE listing_id='L2'").fetchone() == ('unreadable',)
    assert not area.cluster_store.load_player('Revan')


def test_real_sql_abort_preserves_new_owner_and_vault(area):
    store = area.cluster_store
    store.save_player_vault('Revan', '123', 'original')
    with store.transaction() as db:
        db.execute("""CREATE TRIGGER abort_stall BEFORE INSERT ON vendor_meta WHEN NEW.key='player_vendors'
                      BEGIN SELECT RAISE(ABORT, 'late failure'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        reap(area)
    assert 'Revan' not in area.players and store.load_player('Revan') is None
    with store.transaction() as db:
        db.execute('DROP TRIGGER abort_stall')
    assert reap(area)
    assert not reap(area)
    check_once(area)
    assert store.load_player_vault('Revan') == ('123', 'original')


def test_bank_capacity_metadata_and_overflow_message(area):
    player = area._ensure_player('Revan', mark_dirty=True)
    player['bank_items'] = [dict(resref=ITEM, count=2)] + [
        dict(resref=f'item_{i}', count=1) for i in range(market.econ.max_bank_slots_for(player) - 1)]
    rows = area.vendor_mgr.data['listings']
    meta = dict(craft_kind='forged', craft_id='forge8',
                forge_spec=dict(craft_id='forge8', resref=ITEM, durability=85))
    rows['L2'] = dict(rows['L1'], listing_id='L2', metadata=meta)
    area.vendor_mgr._save_unlocked()
    messages = []
    area._say = messages.append
    result = market.step_vendors(area)
    assert result['reaped'][0]['claims'] == 1
    assert any('1 item(s) and 950 cr' in m and '1 item(s) waiting' in m for m in messages)
    assert player['bank_items'][0]['count'] == 3
    assert not reap(area)
    state = area.cluster_store.load_vendors()
    assert state['player_vendors']['v1']['claim_items'] == [
        dict(listing_id='L2', resref=ITEM, name='Medpac', metadata=meta)]


def test_peer_owns_progress_and_expired_items_cannot_sell(area, tmp_path):
    _, peer = fixtures.MmoVendorsTests()._make_daemon(tmp_path)
    try:
        shards = [('a', dict(daemon=area)), ('b', dict(daemon=peer))]
        poll = SimpleNamespace(net=dict(clients=[]))
        polls = dict(a=poll, b=poll)
        vendor_expiry.route_returns(shards, {}, True)
        assert not reap(area) and not reap(peer)
        peer._ensure_player('Revan', mark_dirty=True)['xp_granted'] = 460
        vendor_expiry.route_returns(shards, polls, False)
        assert not reap(area)
        assert not area.vendor_mgr.tick_npc_buyers(area, now_ts=NOW)
        guest = area.host.clients[1]
        ok, message = area.vendor_mgr.buy_from_vendor(area, guest, 'Bastila', 'L1', now_ts=NOW)
        assert not ok and 'expired' in message
        assert not peer.vendor_mgr.reap_expired_stalls(peer, now_ts=NOW-1)
        assert reap(peer)
        check_once(area)
        assert area.cluster_store.load_player('Revan')['xp_granted'] == 460
    finally:
        peer.cluster_store.close()


def test_offline_peer_with_clean_stale_cache_reloads_without_reconnecting(area, tmp_path):
    original = area._ensure_player('Revan')
    area._save_players()
    _, idle = fixtures.MmoVendorsTests()._make_daemon(tmp_path)
    try:
        original.update(xp_granted=180, bank_credits=60)
        area._save_players(names=['Revan'])
        area.cluster_store.close()
        vendor_expiry.route_returns([('idle', dict(daemon=idle))],
                                    {'idle': SimpleNamespace(net=dict(clients=[]))}, False)
        assert reap(idle)
        assert not reap(idle)
        fresh = idle._ensure_player('Revan')
        assert (fresh['xp_granted'], fresh['bank_credits']) == (180, 1010)
        assert fresh['bank_items'][0]['count'] == 1
    finally:
        idle.cluster_store.close()


@pytest.mark.parametrize('reason', ['active', 'dirty', 'diverged', 'polled'])
def test_stale_cache_with_local_work_cannot_be_evicted(area, reason):
    player = area._ensure_player('Revan')
    area._save_players()
    before = dict(player, bank_credits=50)
    area.cluster_store.save_players({'Revan': before})
    clients = []
    if reason == 'active':
        area._active_guest_names.add('Revan')
    if reason == 'dirty':
        area._dirty_players.add('Revan')
    if reason == 'diverged':
        player['xp_granted'] = 170
    if reason == 'polled':
        clients = [area.host.clients[0]]
    vendor_expiry.route_returns([('a', dict(daemon=area))], {
        'a': SimpleNamespace(net=dict(clients=clients))}, False)
    assert not reap(area)
    assert area.players['Revan'] is player
    assert area.cluster_store.load_player('Revan')['bank_credits'] == 50


def test_boot_with_delivered_item_cannot_delete_damaged_listing(area):
    store = area.cluster_store
    row = area.vendor_mgr.data['listings']['L1']
    row.update(status='delivered', purchase=dict(price=400, fee=20, buyer='Bastila', at=NOW))
    area.vendor_mgr._save_unlocked()
    with store.transaction() as db:
        db.execute("INSERT INTO vendor_listings VALUES ('L2','unreadable',123)")
    restarted = market.VendorManager(area.server_dir, cluster_store=store)
    with pytest.raises(ValueError):
        restarted._save_unlocked()
    with store.transaction() as db:
        assert db.execute("SELECT state_json FROM vendor_listings WHERE listing_id='L2'").fetchone() == ('unreadable',)
    assert store.load_vendors()['listings']['L1']['status'] == 'delivered'
    assert store.load_vendors()['player_vendors']['v1']['accrued_credits'] == 950


@pytest.mark.parametrize('changed', ['bytes', 'active', 'binding', 'dirty'])
def test_native_only_peer_update(area, tmp_path, changed):
    player = area._ensure_player('Revan')
    player.update(owner_token='123', vault_b64='first')
    area._save_players()
    _, idle = fixtures.MmoVendorsTests()._make_daemon(tmp_path)
    try:
        assert idle.players['Revan']['vault_b64'] == 'first'
        store = area.cluster_store
        store.save_player_vault('Revan', '456' if changed == 'binding' else '123', 'second')
        if changed == 'active':
            idle._active_guest_names.add('Revan')
        if changed == 'dirty':
            idle._dirty_players.add('Revan')
        result = reap(idle)
        if changed == 'bytes':
            assert result and not reap(idle)
            check_once(idle)
            assert 'Revan' not in idle.players
        else:
            assert not result and idle.players['Revan']['vault_b64'] == 'first'
        assert store.load_player_vault('Revan')[1] == 'second'
    finally:
        idle.cluster_store.close()


def test_legacy_stack_merges_and_retries_once(area):
    player = area._ensure_player('Revan')
    player['bank_items'] = [dict(resref=ITEM)]
    assert reap(area) and not reap(area)
    assert area.cluster_store.load_player('Revan')['bank_items'] == [dict(resref=ITEM, count=2)]


@pytest.mark.parametrize('destination', ['claim', 'listing'])
def test_malformed_incoming_recipe_stays_at_stall(area, destination):
    shop = area.vendor_mgr
    item = dict(resref=ITEM, metadata=dict(craft_kind='forged', craft_id='x',
                                          forge_spec=dict(craft_id='x', resref='wrong', durability=85)))
    if destination == 'claim':
        shop.data['player_vendors']['v1']['claim_items'].append(item)
    else:
        shop.data['listings']['L1'].update(item)
    shop._save_unlocked()
    before = area.cluster_store.load_vendors()
    assert not reap(area)
    assert not area.cluster_store.load_player('Revan')
    assert area.cluster_store.load_vendors() == before


@pytest.mark.parametrize('invalid', [None, {}, [dict(resref=ITEM, count=2)], [dict(resref=ITEM, metadata='bad')]])
def test_unreadable_claim_cannot_be_discarded_or_paid(area, invalid):
    shop = area.vendor_mgr
    shop.data['player_vendors']['v1'].update(claim_items=invalid)
    shop._save_unlocked()
    before = area.cluster_store.load_vendors()
    with patch.object(area, '_sandbox_op', side_effect=AssertionError) as command:
        ok, reason = shop.collect_earnings(area, area.host.clients[0], 'Revan', vendor_id='v1')
        assert not ok and 'review' in reason
        command.assert_not_called()
    assert area.cluster_store.load_vendors() == before


def test_no_wear_forged_return(area):
    vendor = area.vendor_mgr
    recipe = dict(resref=ITEM, craft_id='f1', durability=255)
    vendor.data['listings']['L1']['metadata'] = dict(craft_kind='forged', craft_id='f1', forge_spec=recipe)
    vendor._save_unlocked()
    assert reap(area)
    assert area.cluster_store.load_player('Revan')['bank_items'][0]['metadata']['forge_spec'] == recipe
