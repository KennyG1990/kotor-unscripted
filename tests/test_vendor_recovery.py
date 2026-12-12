"""STAB-2. Evidence must survive a cold reopen and exact native round trip."""
from unittest.mock import Mock, patch

import pytest

from kotor_player2 import vendor_recovery
from kotor_player2.mmo_vendors import VendorManager
import test_vendor_purchase as market

shop = market.shop
buy = market.buy


HUB = 'hub_tar_m02aa'


def interrupt(shop, *, payout=False, live=False, strict=True):
    host, daemon, manager = shop
    daemon.market_strict = strict
    daemon.market_process = Mock()
    daemon.market_process.poll.return_value = None
    manager.lock = manager.cluster_store.lock
    daemon.players.update(Revan={}, Bastila={})
    original = daemon._sandbox_op
    stopped = False

    def command(op, *args):
        nonlocal stopped
        if stopped:
            raise RuntimeError('lost response')
        result = original(op, *args)
        if op == 'vault_export' and args[0] == 'Bastila':
            result['players'][0]['token'] = '456'
        if op == 'vendor_credits' and args[-1] == (380 if payout else -400):
            stopped = True
            if not live:
                daemon.market_process.poll.return_value = 9
            raise RuntimeError('lost response')
        return result

    with patch.object(daemon, '_sandbox_op', command):
        if payout:
            assert buy(shop)[0]
            assert not manager.collect_earnings(daemon, host.clients[0], 'Revan')[0]
        else:
            assert not buy(shop)[0]
    assert stopped
    manager.cluster_store.close()
    return VendorManager(manager.server_dir)


def boot(shop, *, fault='', failed_commit=False, after_import=None):
    host, daemon, old = shop
    manager = VendorManager(old.server_dir)
    daemon.cluster_store = store = manager.cluster_store
    daemon.vendor_mgr = manager
    daemon.market_strict = True
    daemon.market_process = Mock()
    daemon.market_process.poll.return_value = None
    daemon.shared_players_lock = manager.lock
    daemon.market_gateway = True
    restored = {}

    def command(op, name, *args):
        if op == 'vault_import':
            token, blob = args
            restored[name] = dict(name=name, token=str(int(token)), b64=blob)
            answer = dict(ok=True, name=name, token=str(int(token)))
            if after_import and name == 'Bastila':
                after_import(manager)
            if fault == 'ack':
                answer.pop('ok')
            if fault == 'wrong name':
                answer['name'] = 'Carth'
            return answer
        assert op == 'vault_export'
        row = dict(restored[name])
        if fault == 'blob':
            row['b64'] += 'xx'
        if fault == 'token':
            row['token'] = '999'
        return dict(ok=True, players=[row, row] if fault == 'duplicate' else [row])

    net = dict(clients=[], rejoinTokens=0)
    if fault == 'occupied':
        net['clients'] = [dict(name='Carth')]
    if fault == 'unknown':
        net.pop('clients')
    if fault == 'full':
        net['rejoinTokens'] = 256
    save = store.save_vendor_recovery_unlocked

    def commit(*args):
        save(*args)
        if failed_commit:
            raise OSError('storage fault')

    with patch.object(daemon, '_sandbox_op', command), patch.object(host, 'state', return_value=net), \
            patch.object(store, 'save_vendor_recovery_unlocked', commit):
        vendor_recovery.import_gateway_vaults(daemon)
    store.close()
    return VendorManager(manager.server_dir).data


def test_exact_rollback_is_durable_and_never_replays(shop):
    old = interrupt(shop).data['listings']['L0001']
    assert old['status'] == 'purchase_pending'
    for _ in range(2):
        row = boot(shop)['listings']['L0001']
        assert row['status'] == 'listed'
        assert row['purchase']['id'] == old['purchase']['id']
        assert row['purchase']['outcome'] == 'rolled_back'


def test_payout_restored_once_preserving_subsequent_earnings(shop):
    manager = interrupt(shop, payout=True)
    shelf = manager.data['shelves'][HUB]['revan']
    receipt = shelf['pending_payout']
    shelf['accrued_credits'] = 19
    manager._save_unlocked()
    for _ in range(2):
        state = boot(shop)
        shelf = state['shelves'][HUB]['revan']
        assert shelf['accrued_credits'] == 399
        assert 'pending_payout' not in shelf
        assert shelf['rolled_back_payout'] == receipt
        assert state['listings']['L0001']['status'] == 'sold_player'


@pytest.mark.parametrize('fault', ['ack', 'wrong name', 'blob', 'token', 'duplicate', 'occupied', 'unknown', 'full'])
def test_incomplete_restore_leaves_hold(shop, fault):
    interrupt(shop)
    assert boot(shop, fault=fault)['listings']['L0001']['status'] == 'purchase_pending'


@pytest.mark.parametrize('fault', ['alive', 'legacy', 'replace', 'delete', 'change back', 'receipt',
                                   'owner alias', 'token alias', 'profile alias', 'price', 'craft'])
def test_missing_or_invalidated_proof_keeps_hold(shop, fault):
    _, daemon, manager = shop
    if fault == 'craft':
        manager.data['listings']['L0001']['metadata'] = dict(craft_kind='essence', essence_id='keen_edge')
        manager._save_unlocked()
    manager = interrupt(shop, live=fault == 'alive', strict=fault != 'legacy')
    store = manager.cluster_store
    name = 'Bastila'
    token, blob = store.load_player_vault(name)
    if fault in ('replace', 'delete', 'change back'):
        with store.transaction() as conn:
            if fault == 'delete':
                conn.execute('DELETE FROM player_vaults WHERE name=?', (name,))
            if fault == 'change back':
                conn.execute("UPDATE player_vaults SET vault_b64='other' WHERE name=?", (name,))
            conn.execute('INSERT OR REPLACE INTO player_vaults (name, owner_token, vault_b64, updated_at) '
                         'VALUES(?,?,?,1)', (name, token, blob))
    if fault == 'owner alias':
        store.save_player_vault('BASTILA', '4567', blob)
    if fault == 'token alias':
        store.save_player_vault('Carth', '00' + token, blob)
    if fault == 'profile alias':
        daemon.players['Carth'] = dict(owner_token=token, vault_b64=blob)
    if fault in ('receipt', 'price'):
        row = manager.data['listings']['L0001']
        if fault == 'receipt':
            row['purchase']['id'] = 'other'
        else:
            row['asking_price'] = 5
        manager._save_unlocked()
    assert boot(shop)['listings']['L0001']['status'] == 'purchase_pending'


def test_recovery_does_not_delete_an_unrelated_damaged_listing(shop):
    manager = interrupt(shop)
    with manager.cluster_store.transaction() as conn:
        conn.execute("INSERT INTO vendor_listings VALUES('L0099','unreadable',123)")
    assert boot(shop)['listings']['L0001']['status'] == 'listed'
    with manager.cluster_store.transaction() as conn:
        assert conn.execute("SELECT state_json FROM vendor_listings WHERE listing_id='L0099'").fetchone() == ('unreadable',)


def test_new_operation_cannot_use_the_old_import(shop):
    interrupt(shop)

    def replace(manager):
        row = manager.data['listings']['L0001']
        row['purchase']['id'] = 'replacement'
        store = manager.cluster_store
        snapshot = store.load_player_vault('Bastila')
        digest = vendor_recovery._digest('Bastila', 'purchase', 'L0001', row, snapshot)
        with store.transaction() as conn:
            manager._save_unlocked()
            conn.execute("UPDATE vendor_rollback SET operation='replacement', digest=?", (digest,))

    row = boot(shop, after_import=replace)['listings']['L0001']
    assert row['purchase']['id'] == 'replacement'
    assert row['status'] == 'purchase_pending'


def test_rollback_storage_failure_preserves_hold_and_proof(shop):
    interrupt(shop)
    assert boot(shop, failed_commit=True)['listings']['L0001']['status'] == 'purchase_pending'
    assert boot(shop)['listings']['L0001']['status'] == 'listed'
