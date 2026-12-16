"""Stall overflow collection must never replay an uncertain delivery."""
import base64
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import threading
from unittest.mock import patch

import pytest

import test_mmo_economy_and_comlink as fixtures
from kotor_player2 import network_access
from kotor_player2.cluster_store import transaction_held

ITEM = dict(resref='medpac', name='Medpac', metadata={}, listing_id='L1')
PART = dict(resref='g_i_parts01', metadata=dict(craft_kind='essence', essence_id='keen_edge'))
GEAR = dict(resref='medpac', metadata=dict(craft_kind='forged', craft_id='c1',
            forge_spec=dict(resref='medpac', craft_id='c1', durability=85, props=[])))


@pytest.fixture
def shop(tmp_path, monkeypatch):
    monkeypatch.setattr(network_access, 'detect_lan_ipv4', lambda: '127.0.0.1')
    _, d = fixtures.EconomyAndComlinkTests()._make_daemon(tmp_path)
    vm = d.vendor_mgr
    vm.data['player_vendors']['v1'] = dict(
        owner='Revan', owner_lower='revan', deployment_type='packed', vendor_id='v1',
        accrued_credits=0, claim_items=[deepcopy(ITEM)])
    vm._save_unlocked()
    try:
        yield d
    finally:
        d.cluster_store.close()


def collect(d):
    return d.vendor_mgr.collect_earnings(d, d.host.clients[0], 'Revan', vendor_id='v1')


def stall(d):
    return d.cluster_store.load_vendors()['player_vendors']['v1']


def stock(d):
    return sum(i['stack'] for i in d.host.bags['Revan'] if i['resref'] == 'medpac')


def seed(d, items, **fields):
    d.vendor_mgr.data['player_vendors']['v1'].update(claim_items=deepcopy(items), **fields)
    d.vendor_mgr._save_unlocked()


@pytest.mark.parametrize('item', [ITEM, GEAR])
def test_delivered_once_and_persisted(shop, item, tmp_path):
    seed(shop, [item])
    assert collect(shop)[0]
    assert not collect(shop)[0]
    assert stock(shop) == 1 and not stall(shop)['claim_items']
    shop.cluster_store.close()
    _, restarted = fixtures.EconomyAndComlinkTests()._make_daemon(tmp_path)
    try:
        assert not collect(restarted)[0]
        saved = restarted.cluster_store.load_player('Revan', include_vault=True)
        _, bag = json.loads(base64.b64decode(saved['vault_b64']))
        assert bag == shop.host.bags['Revan']
        if item == GEAR:
            assert bag[-1]['durability'] == 85 and bag[-1]['craftId'] == 'c1'
    finally:
        restarted.cluster_store.close()


@pytest.mark.parametrize('failure', ['reserve', 'final', 'grant', 'snapshot', 'session', 'cancel'])
def test_interrupted_claim(shop, failure, tmp_path, monkeypatch):
    d, store = shop, shop.cluster_store
    original, save = d.host.cmd, store.save_vendors_unlocked
    attempts = []
    writes = []

    def command(text):
        assert not transaction_held(store.lock)
        reply = original(text)
        if text.split()[1] == 'grant':
            attempts.append(text)
            if failure == 'grant':
                raise RuntimeError('lost reply')
            if failure == 'session':
                d.host.clients[0]['guest']['id'] += 1
        elif attempts and failure == 'snapshot' and text.split()[1] == 'vault_export':
            raise RuntimeError('export failed')
        return reply

    def write(state):
        writes.append(1)
        save(state)
        if failure == 'cancel' and len(writes) == 2:
            raise KeyboardInterrupt()
        if (failure == 'reserve' and len(writes) == 1) or (failure == 'final' and len(writes) == 2):
            raise OSError('disk full')

    with monkeypatch.context() as m:
        m.setattr(d.host, 'cmd', command)
        m.setattr(store, 'save_vendors_unlocked', write)
        if failure == 'cancel':
            with pytest.raises(KeyboardInterrupt):
                collect(d)
        else:
            ok, message = collect(d)
            assert not ok and 'review' in message
    if failure == 'reserve':
        assert not attempts and stall(d)['claim_items'] == [ITEM]
        assert collect(d)[0] and stock(d) == 1
        return
    assert len(attempts) == stock(d) == 1
    assert stall(d)['pending_claim']['item'] == ITEM and not stall(d)['claim_items']
    assert not collect(d)[0] and stock(d) == 1
    store.close()
    _, restarted = fixtures.EconomyAndComlinkTests()._make_daemon(tmp_path)
    try:
        assert not collect(restarted)[0] and not stock(restarted)
        assert stall(restarted)['pending_claim']['item'] == ITEM
    finally:
        restarted.cluster_store.close()


def test_authoritative_refusal_restores_claim(shop):
    shop.host.skip_grant_resrefs.add('medpac')
    assert not collect(shop)[0] and not stock(shop)
    assert stall(shop)['claim_items'] == [ITEM] and 'pending_claim' not in stall(shop)
    shop.host.skip_grant_resrefs.clear()
    assert collect(shop)[0] and stock(shop) == 1


def test_shared_plain_lock_and_legacy_adjacent_claims(shop):
    store = shop.cluster_store
    shop.shared_players_lock = store.lock = shop.vendor_mgr.lock = shop.craft_mgr.lock = threading.Lock()
    with store.transaction():
        assert not collect(shop)[0]
    seed(shop, [dict(resref='medpac')] * 2 + [PART])
    assert collect(shop)[0] and stock(shop) == 2
    assert not collect(shop)[0] and not stall(shop)['claim_items']
    assert shop.craft_mgr.data['players']['revan']['essences']['keen_edge'] == 1


def test_locker_failure_reverts_both_writes(shop):
    seed(shop, [PART])
    store = shop.cluster_store
    with patch.object(store, 'save_vendors_unlocked', side_effect=OSError):
        assert not collect(shop)[0]
    with store.transaction():
        assert store.read_locker_unlocked('revan') is None
    assert stall(shop)['claim_items'] == [PART] and 'revan' not in shop.craft_mgr.data['players']
    assert collect(shop)[0] and not collect(shop)[0]
    with store.transaction():
        assert store.read_locker_unlocked('revan')['essences'] == {'keen_edge': 1}


def test_duplicate_listing_id_and_existing_gear_held(shop):
    seed(shop, [ITEM, ITEM])
    assert not collect(shop)[0] and not stock(shop)
    seed(shop, [GEAR])
    assert collect(shop)[0]
    seed(shop, [GEAR])
    assert not collect(shop)[0] and stock(shop) == 1
    assert stall(shop)['claim_items'] == [GEAR]


def test_credits_preserved_when_grant_reply_lost(shop):
    seed(shop, [ITEM], accrued_credits=95)
    shop.host.fail_next_grant_items = True
    ok, message = collect(shop)
    assert ok and '95 cr' in message and 'review' in message
    assert shop.host.wallets['Revan'] == 1595
    assert not collect(shop)[0] and shop.host.wallets['Revan'] == 1595


def test_competing_workers(shop, tmp_path):
    _, peer = fixtures.EconomyAndComlinkTests()._make_daemon(tmp_path)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(collect, [shop, peer]))
        assert sum(ok for ok, msg in results) == 1
        assert stock(shop) + stock(peer) == 1
        assert not stall(shop)['claim_items']
    finally:
        peer.cluster_store.close()


@pytest.mark.parametrize('item', [ITEM, PART])
@pytest.mark.parametrize('change', ['active', 'sold', 'owner', 'identity', 'other', 'valid'])
def test_surviving_listing_must_match(shop, item, change):
    item = dict(item, listing_id='L1')
    manager = shop.vendor_mgr
    state = manager.data
    state['listings']['L1'] = listing = dict(item, vendor_id='v1', owner='Revan',
                                           owner_lower='revan', status='reclaimed', store_kind='player_vendor')
    if change == 'active':
        listing['status'] = 'listed'
    elif change == 'sold':
        listing['status'] = 'sold_player'
    elif change == 'owner':
        listing['owner'] = 'Bastila'
    elif change == 'identity':
        listing['resref'] = 'other'
    elif change == 'other':
        state['player_vendors']['v2'] = dict(owner='Bastila', claim_items=[deepcopy(item)])
    seed(shop, [item])
    assert collect(shop)[0] == (change == 'valid')
    if change != 'valid':
        assert not stock(shop) and stall(shop)['claim_items'] == [item]
        assert 'revan' not in shop.craft_mgr.data['players']


@pytest.mark.parametrize('item', [ITEM, PART])
def test_stale_writer_cannot_restore_spent_return(shop, tmp_path, item):
    seed(shop, [item])
    _, stale = fixtures.EconomyAndComlinkTests()._make_daemon(tmp_path)
    try:
        assert collect(shop)[0]
        with pytest.raises(ValueError):
            stale.vendor_mgr._save_unlocked()
        assert not collect(stale)[0]
        assert not stall(shop)['claim_items']
    finally:
        stale.cluster_store.close()


def test_prior_inventory_change_during_grant_stays_on_hold(shop, monkeypatch):
    cmd = shop.host.cmd

    def change(text):
        result = cmd(text)
        if text.split()[1] == 'grant':
            shop.cluster_store.save_player_vault('Revan', '123', 'other')
        return result

    monkeypatch.setattr(shop.host, 'cmd', change)
    assert not collect(shop)[0] and not collect(shop)[0]
    assert shop.cluster_store.load_player_vault('Revan') == ('123', 'other')
    assert stock(shop) == 1 and stall(shop)['pending_claim']['item'] == ITEM


def test_pending_claim_blocks_expiry_and_collection(shop):
    seed(shop, [ITEM], pending_claim=dict(id='old'), deployment_type='bazaar_stall', lease_expires_at=1)
    assert not shop.vendor_mgr.reap_expired_stalls(shop)
    assert not collect(shop)[0] and not stock(shop)
    assert stall(shop)['pending_claim'] == dict(id='old')


@pytest.mark.parametrize('connection', ['Pilot', 'Two Words'])
def test_connection_binding(shop, connection):
    host = shop.host
    host.clients[0]['name'] = connection
    host.bags[connection] = host.bags['Revan']
    host.wallets[connection] = host.wallets['Revan']
    if connection == 'Pilot':
        assert collect(shop)[0] and stock(shop) == 1
        assert shop.cluster_store.load_vault_record('Revan')[0] == 'Pilot'
        assert not shop.cluster_store.load_player('Pilot')
    else:
        assert not collect(shop)[0] and not stock(shop)
        assert 'pending_claim' not in stall(shop)


@pytest.mark.parametrize('status', ['sold_player', 'reclaimed_to_vault'])
@pytest.mark.parametrize('pending', [True, False])
@pytest.mark.parametrize('limit', ['count', 'age'])
def test_retention_cannot_remove_evidence_of_a_conflicting_claim(shop, status, pending, limit):
    vm = shop.vendor_mgr
    row = dict(ITEM, vendor_id='v1', owner='Revan', owner_lower='revan',
               store_kind='player_vendor', status=status, sold_at=2)
    vm.data['listings'].update(L1=row, L2=dict(row, listing_id='L2'))
    if pending:
        seed(shop, [], pending_claim=dict(item=ITEM, id='op1'))
    else:
        vm._save_unlocked()
    assert vm.prune_terminal_listings_unlocked(
        now_ts=1000, retention_sec=100 if limit == 'age' else 2000,
        max_terminal=0 if limit == 'count' else 100) == 1
    vm._save_unlocked()
    assert set(shop.cluster_store.load_vendors()['listings']) == {'L1'}
    assert not collect(shop)[0] and not stock(shop)


def offer(d, item=ITEM, **fields):
    listing = dict(item, owner='Revan', owner_lower='revan', vendor_id='hub_tar_m02aa',
                   listing_id='L2', store_kind='consignment', status='listed', asking_price=100, listed_at=123)
    listing.update(fields)
    d.vendor_mgr.data['listings']['L2'] = listing
    d.vendor_mgr._save_unlocked()
    return deepcopy(listing)


def reclaim(d, **kw):
    return d.vendor_mgr.reclaim_unsold(d, d.host.clients[0], 'Revan', 'L2', **kw)


def saved_offer(d):
    return d.cluster_store.load_vendors()['listings']['L2']


@pytest.mark.parametrize('item', [ITEM, GEAR, dict(ITEM, metadata=dict(material_value=22))])
def test_reclaim_persists_one_item(shop, item, tmp_path):
    offer(shop, item)
    assert reclaim(shop)[0] and stock(shop) == 1
    assert not reclaim(shop)[0] and stock(shop) == 1
    shop.cluster_store.close()
    _, d = fixtures.EconomyAndComlinkTests()._make_daemon(tmp_path)
    try:
        assert not reclaim(d)[0] and saved_offer(d)['status'] == 'reclaimed'
        saved = d.cluster_store.load_player('Revan', include_vault=True)
        assert json.loads(base64.b64decode(saved['vault_b64']))[1] == shop.host.bags['Revan']
    finally:
        d.cluster_store.close()


@pytest.mark.parametrize('reason', ['reply', 'disconnect', 'final'])
def test_reclaim_lost_result_kept_off_market(shop, tmp_path, reason, monkeypatch):
    d, store = shop, shop.cluster_store
    offer(d)
    original, save = d.host.cmd, store.save_vendors_unlocked
    grants = []

    def command(text):
        assert not transaction_held(store.lock)
        result = original(text)
        if text.split()[1] == 'grant':
            grants.append(text)
            if reason == 'reply':
                raise RuntimeError('lost reply')
            if reason == 'disconnect':
                d.host.clients[0]['guest']['id'] += 1
        return result

    def write(state):
        rev = save(state)
        if grants:
            raise OSError('disk full')
        return rev

    with monkeypatch.context() as m:
        m.setattr(d.host, 'cmd', command)
        if reason == 'final':
            m.setattr(store, 'save_vendors_unlocked', write)
        ok, msg = reclaim(d)
        assert not ok and 'review' in msg.lower()
    pending = saved_offer(d)
    assert pending['status'] == 'reclaim_pending' and pending['pending_reclaim']['bag'] == 0
    assert not reclaim(d)[0] and len(grants) == stock(d) == 1
    assert not d.vendor_mgr.browse_vendor_stock('hub_tar_m02aa')
    assert d.vendor_mgr._active_count_for_vendor_owner('hub_tar_m02aa', 'revan') == 1
    assert not d.vendor_mgr.prune_terminal_listings_unlocked(max_terminal=0)
    store.close()
    _, other = fixtures.EconomyAndComlinkTests()._make_daemon(tmp_path)
    try:
        assert not reclaim(other)[0] and not stock(other)
        assert not other.vendor_mgr.buy_from_vendor(other, other.host.clients[1], 'Bastila', 'L2')[0]
        assert saved_offer(other) == pending
    finally:
        other.cluster_store.close()


@pytest.mark.parametrize('status', ['listed', 'expired'])
def test_reclaim_confirmed_refusal_can_retry(shop, status):
    original = offer(shop, status=status)
    shop.host.skip_grant_resrefs.add('medpac')
    assert not reclaim(shop)[0] and not stock(shop) and saved_offer(shop) == original
    shop.host.skip_grant_resrefs.clear()
    assert reclaim(shop)[0] and stock(shop) == 1


@pytest.mark.parametrize('fields', [dict(owner='Carth'), dict(count=2),
                                    dict(listing_id='L1'), dict(metadata={'craft_kind': 'unknown'})])
def test_reclaim_must_match_owner_and_one_item(shop, fields):
    original = offer(shop, **fields)
    assert not reclaim(shop)[0] and stock(shop) == 0 and saved_offer(shop) == original


def test_reclaim_conflict_with_overflow(shop):
    seed(shop, [dict(ITEM, listing_id='L2')])
    original = offer(shop)
    assert not reclaim(shop)[0] and not stock(shop) and saved_offer(shop) == original


@pytest.mark.parametrize('item,field,key', [
    (PART, 'essences', 'keen_edge'),
    (dict(PART, metadata=dict(craft_kind='schematic', blueprint_id='blueprint_arc_caster_robe')),
     'schematic_scrolls', 'blueprint_arc_caster_robe'),
])
def test_reclaim_locker_is_atomic(shop, item, field, key):
    original = offer(shop, item)
    store = shop.cluster_store
    with patch.object(store, 'save_vendors_unlocked', side_effect=OSError):
        assert not reclaim(shop)[0]
    with store.transaction():
        assert store.read_locker_unlocked('revan') is None
    assert saved_offer(shop) == original and 'revan' not in shop.craft_mgr.data['players']
    assert reclaim(shop)[0] and not reclaim(shop)[0]
    with store.transaction():
        assert store.read_locker_unlocked('revan')[field] == {key: 1}


def test_reclaim_competing_selection(shop, tmp_path, monkeypatch):
    offer(shop)
    original = shop.host.cmd
    _, other = fixtures.EconomyAndComlinkTests()._make_daemon(tmp_path)

    def replace(text):
        if text.split()[1] == 'inventory':
            offer(other, resref='other')
        return original(text)

    try:
        monkeypatch.setattr(shop.host, 'cmd', replace)
        assert not reclaim(shop)[0] and not stock(shop)
        assert saved_offer(shop)['resref'] == 'other'
    finally:
        other.cluster_store.close()


def test_reclaim_owner_menu_pins_selection_and_warns_on_hold(shop, monkeypatch):
    from kotor_player2.mmo_vendors import open_vendor_ledger_menu
    menus = []
    monkeypatch.setattr(shop, 'send_remote_menu', lambda cid, spec, actions: menus.append((spec, actions)))
    monkeypatch.setattr(shop, '_say_to_player', lambda *args: None)
    offer(shop)
    open_vendor_ledger_menu(shop, 1, 'Revan', shop.host.clients[0], vendor_id='hub_tar_m02aa')
    offer(shop, asking_price=999)
    menus[0][1][1]()
    assert not stock(shop) and saved_offer(shop)['status'] == 'listed'
    offer(shop, status='reclaim_pending')
    open_vendor_ledger_menu(shop, 1, 'Revan', shop.host.clients[0], vendor_id='hub_tar_m02aa')
    assert 'review' in menus[-1][0]['text'].lower() and '(None)' in menus[-1][0]['rows'][1]


def test_reclaim_after_ordinary_consignment(shop):
    h, manager = shop.host, shop.vendor_mgr
    h.bags['Revan'].append(dict(resref='medpac', name='Medpac', stack=1, equipped=False))
    assert manager.rent_shelf(shop, h.clients[0], 'Revan')[0]
    assert manager.consign_item(shop, h.clients[0], 'Revan', 'medpac', 350)[0] and not stock(shop)
    assert manager.reclaim_unsold(shop, h.clients[0], 'Revan', 'L0001')[0] and stock(shop) == 1
    saved = shop.cluster_store.load_player('Revan', include_vault=True)
    assert json.loads(base64.b64decode(saved['vault_b64']))[1] == h.bags['Revan']


@pytest.mark.parametrize('owner', ['Revan', 'Bastila'])
def test_reclaim_player_vendor_owner(shop, owner):
    shop.vendor_mgr.data['player_vendors']['v1'].update(owner=owner, owner_lower=owner.lower())
    offer(shop, store_kind='player_vendor', vendor_id='v1')
    assert reclaim(shop)[0] is (owner == 'Revan')
    assert stock(shop) == int(owner == 'Revan')


def test_reclaim_no_capture_no_delivery(shop):
    original = offer(shop)
    shop.config.authoritative_vault = False
    ok, message = reclaim(shop)
    assert not ok and 'saved inventory' in message.lower()
    assert not stock(shop) and saved_offer(shop) == original


@pytest.mark.parametrize('status', ['listed', 'reclaimed', 'delivered'])
def test_reclaim_inconsistent_hold_cannot_be_spent_or_pruned(shop, status):
    from kotor_player2 import vendor_storage
    store = shop.cluster_store
    original = offer(shop)
    bad = dict(original, pending_reclaim=dict(id='a'*32), status=status)
    state = store.load_vendors(strict=True)
    state['listings']['L2'] = bad
    with store.transaction() as db:
        db.execute('UPDATE vendor_listings SET state_json=? WHERE listing_id=?', (json.dumps(bad), 'L2'))
    assert not shop.vendor_mgr.browse_vendor_stock('hub_tar_m02aa')
    assert not shop.vendor_mgr.buy_from_vendor(shop, shop.host.clients[1], 'Bastila', 'L2')[0]
    assert not reclaim(shop)[0] and not stock(shop)
    assert saved_offer(shop) == bad
    with pytest.raises(vendor_storage.UnreadableMarket):
        vendor_storage.revision(state)


def test_reclaim_competing_workers(shop, tmp_path):
    offer(shop)
    _, other = fixtures.EconomyAndComlinkTests()._make_daemon(tmp_path)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(reclaim, (shop, other)))
        assert sum(ok for ok, _ in results) == stock(shop) + stock(other) == 1
        assert saved_offer(other)['status'] == 'reclaimed'
    finally:
        other.cluster_store.close()
