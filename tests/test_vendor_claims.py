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
