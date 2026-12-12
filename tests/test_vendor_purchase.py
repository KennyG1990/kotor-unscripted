"""STAB-2. Faults at the shared store and live inventory boundaries."""
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import pytest

import test_mmo_vendors as fixtures
from kotor_player2.mmo_vendors import VendorManager

ITEM = 'g_i_medeqpmnt01'


@pytest.fixture
def shop(tmp_path):
    host, daemon = fixtures.MmoVendorsTests()._make_daemon(tmp_path)
    seller = host.clients[0]
    host.bags['Revan'].append(dict(resref=ITEM, name='Medpac', stack=1, equipped=False))
    shop = daemon.vendor_mgr
    assert shop.rent_shelf(daemon, seller, 'Revan')[0]
    assert shop.consign_item(daemon, seller, 'Revan', ITEM, 400)[0]
    return host, daemon, shop


def buy(shop, index=1):
    host, daemon, manager = shop
    client = host.clients[index]
    return manager.buy_from_vendor(daemon, client, client['name'], 'L0001')


def balance(host):
    return (host.wallets['Bastila'], sum(i.get('stack', 1) for i in host.bags['Bastila']
                                       if i['resref'] == ITEM))


def test_storage_outage_does_not_charge_or_deliver(shop):
    host, _, manager = shop
    before = balance(host)
    with patch.object(manager, '_save_unlocked', side_effect=OSError('disk full')):
        assert not buy(shop)[0]
    assert balance(host) == before
    assert manager.data['listings']['L0001']['status'] == 'listed'
    assert buy(shop)[0]
    assert balance(host) == (before[0] - 400, before[1] + 1)


def test_missing_refund_must_not_be_reported_or_resold(shop):
    host, daemon, manager = shop
    host.skip_grant_resrefs.add(ITEM)
    original = daemon._sandbox_op

    def no_refund(op, *args):
        if op == 'vendor_credits' and args[-1] == 400:
            raise RuntimeError('offline')
        return original(op, *args)

    with patch.object(daemon, '_sandbox_op', no_refund):
        ok, message = buy(shop)
    assert not ok and 'refunded' not in message.lower()
    reopened = VendorManager(manager.server_dir)
    assert reopened.prune_terminal_listings_unlocked(retention_sec=0, max_terminal=0) == 0
    assert reopened.data['listings']['L0001']['status'] == 'purchase_pending'
    assert not reopened.browse_vendor_stock('hub_tar_m02aa')
    assert not buy(shop, 2)[0]


def test_reopen_after_delivery_before_seller_settlement(shop):
    host, _, manager = shop
    before = balance(host)
    save = manager._save_unlocked

    def reject_final():
        if manager.data['listings']['L0001']['status'] == 'sold_player':
            raise OSError('ledger unavailable')
        save()

    with patch.object(manager, '_save_unlocked', reject_final):
        assert not buy(shop)[0]
    for _ in range(2):
        reopened = VendorManager(manager.server_dir)
        assert reopened.data['listings']['L0001']['status'] == 'sold_player'
        assert reopened.data['shelves']['hub_tar_m02aa']['revan']['accrued_credits'] == 380
        assert reopened.cluster_store.load_player_vault('Bastila')[1]
    assert not buy(shop)[0]
    assert balance(host) == (before[0] - 400, before[1] + 1)


@pytest.mark.parametrize('phase', ['debit', 'delivery', 'refund'])
def test_lost_reply_must_not_repeat_a_completed_action(shop, phase):
    host, daemon, _ = shop
    original = daemon._sandbox_op
    before = balance(host)
    if phase == 'refund':
        host.skip_grant_resrefs.add(ITEM)

    def drop_reply(op, *args):
        result = original(op, *args)
        if ((op == 'vendor_item' and phase == 'delivery')
                or (op == 'vendor_credits' and args[-1] == {'debit': -400, 'refund': 400}.get(phase))):
            raise RuntimeError('reply lost')
        return result

    with patch.object(daemon, '_sandbox_op', drop_reply):
        ok, message = buy(shop)
    if phase == 'refund':
        assert not ok and 'refunded' in message and balance(host) == before
    else:
        assert ok, message
        assert balance(host) == (before[0] - 400, before[1] + 1)


@pytest.mark.parametrize('event', ['deposit', 'spend', 'before', 'missing', 'refund deposit', 'refund full'])
def test_buyer_wallet_changes_require_distinct_operation_receipts(shop, event):
    host, daemon, manager = shop
    original = daemon._sandbox_op
    actions = []
    if event.startswith('refund'):
        host.skip_grant_resrefs.add(ITEM)

    def simulate(op, *args):
        delta = args[-1] if op == 'vendor_credits' else args[2] if op == 'grant' else 0
        if delta == -400 and event == 'before':
            host.wallets['Bastila'] += 20
        result = original(op, *args)
        if delta:
            actions.append((op, delta, args[3]))
        if delta == -400:
            if event in ('deposit', 'refund deposit'):
                host.wallets['Bastila'] += 400
            elif event == 'spend':
                host.wallets['Bastila'] -= 20
            elif event == 'refund full':
                host.wallets['Bastila'] = 10_000_000
            elif event == 'missing':
                host.vendor_receipts.clear()
                raise RuntimeError('readback lost')
        return result

    with patch.object(daemon, '_sandbox_op', simulate):
        ok, message = buy(shop)
    reopened = VendorManager(manager.server_dir)
    row = reopened.data['listings']['L0001']
    if event in ('deposit', 'spend'):
        assert ok and balance(host) == (5000 if event == 'deposit' else 4580, 1)
        assert row['status'] == 'sold_player'
    elif event in ('missing', 'refund full'):
        assert not ok and row['status'] == 'purchase_pending'
        assert 'refunded' not in message and not buy(shop, 2)[0]
    else:
        assert not ok and row['status'] == 'listed'
        assert balance(host) == (5020 if event == 'before' else 5400, 0)
        assert row['purchase']['outcome'] == ('declined' if event == 'before' else 'refunded')
    assert actions[0] == ('vendor_credits', -400, row['purchase']['id'])
    if event == 'refund deposit':
        assert actions[1] == ('vendor_credits', 400, row['purchase']['refund_id'])
        assert actions[0][2] != actions[1][2]
    if row['status'] != 'purchase_pending':
        import base64
        import json
        snapshot = reopened.cluster_store.load_player_vault('Bastila')[1]
        assert json.loads(base64.b64decode(snapshot)) == [host.wallets['Bastila'], host.bags['Bastila']]


@pytest.mark.parametrize('fault', ['consumed', 'other grant', 'lost', 'wrong debit', 'wrong item', 'old host'])
def test_uncertain_delivery_never_refunds_or_sells_again(shop, fault):
    host, daemon, manager = shop
    original = daemon._sandbox_op
    refunds = []
    if fault in ('other grant', 'lost', 'wrong debit'):
        host.skip_grant_resrefs.add(ITEM)

    def command(op, *args):
        if op == 'vendor_credits' and args[-1] > 0:
            refunds.append(args[-1])
        response = original(op, *args)
        if op == 'inventory' and fault == 'old host':
            response.pop('vendorItem', None)
        if op == 'vendor_item':
            last = host.vendor_receipts['Bastila']
            if fault == 'consumed':
                host.bags['Bastila'].pop()
            elif fault == 'other grant':
                host.bags['Bastila'].append(dict(resref=ITEM, stack=1))
            elif fault == 'lost':
                last.pop('item')
                raise RuntimeError('reply missing')
            elif fault == 'wrong debit':
                last['delta'] = -200
            elif fault == 'wrong item':
                last['item']['resref'] = 'something_else'
        return response

    with patch.object(daemon, '_sandbox_op', command):
        ok, message = buy(shop)
    assert not ok and not refunds and 'refunded' not in message
    state = VendorManager(manager.server_dir).data
    if fault == 'old host':
        assert state['listings']['L0001']['status'] == 'listed'
        assert balance(host) == (5000, 0)
    else:
        assert state['listings']['L0001']['status'] == 'purchase_pending'
        assert not buy(shop, 2)[0]
    assert not state['shelves']['hub_tar_m02aa']['revan']['accrued_credits']


@pytest.mark.parametrize('read', [1, 2, 3])
def test_contradictory_item_receipts_never_authorize_compensation(shop, read):
    host, daemon, manager = shop
    original = daemon._sandbox_op
    host.skip_grant_resrefs.add(ITEM)
    reads = 0

    def command(op, *args):
        nonlocal reads
        result = original(op, *args)
        if op == 'inventory' and result.get('vendorCredits', {}).get('item'):
            reads += 1
            if reads == read:
                result['vendorCredits']['item'] = dict(kind='grant', applied=True, resref=ITEM)
        return result

    with patch.object(daemon, '_sandbox_op', command):
        assert not buy(shop)[0]
    assert reads >= read
    assert balance(host) == (4600, 0)
    assert VendorManager(manager.server_dir).data['listings']['L0001']['status'] == 'purchase_pending'


def test_two_buyers_only_one_payment(shop):
    host, _, manager = shop
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda i: buy(shop, i), [1, 2]))
    assert sum(ok for ok, _ in results) == 1
    assert host.wallets['Bastila'] + host.wallets['Carth'] == 9600
    assert manager.data['shelves']['hub_tar_m02aa']['revan']['accrued_credits'] == 380


def test_receipt_retry_only_retries_storage(shop):
    host, _, manager = shop
    save = manager._save_unlocked
    before = balance(host)
    failures = []

    def interrupt_receipt():
        if manager.data['listings']['L0001']['status'] == 'delivered' and not failures:
            failures.append(True)
            raise OSError('interrupted write')
        save()

    with patch.object(manager, '_save_unlocked', interrupt_receipt):
        assert buy(shop)[0]
    assert failures
    assert balance(host) == (before[0] - 400, before[1] + 1)
    reopened = VendorManager(manager.server_dir)
    assert reopened.get_owner_ledger('Revan')['accrued_credits'] == 380


def test_crafting_rollback_when_receipt_unwritable(shop):
    host, daemon, manager = shop
    row = manager.data['listings']['L0001']
    row['metadata'] = dict(craft_kind='essence', essence_id='keen_edge')
    manager._save_unlocked()
    save = manager._save_unlocked

    def reject_receipt():
        if manager.data['listings']['L0001']['status'] == 'delivered':
            raise OSError('disk full')
        save()

    with patch.object(manager, '_save_unlocked', reject_receipt):
        assert not buy(shop)[0]
    reopened = VendorManager(manager.server_dir)
    crafting = reopened.cluster_store.load_crafting() or {}
    record = crafting.get('players', {}).get('bastila', {})
    assert not record.get('essences', {}).get('keen_edge')
    assert host.wallets['Bastila'] == 5000
    assert reopened.data['listings']['L0001']['status'] == 'listed'


def test_payout_reply_lost_cannot_be_collected_twice(shop):
    host, daemon, manager = shop
    assert buy(shop)[0]
    before = host.wallets['Revan']
    original = daemon._sandbox_op

    def lose_reply(op, *args):
        result = original(op, *args)
        if op == 'vendor_credits':
            raise RuntimeError('reply lost')
        return result

    with patch.object(daemon, '_sandbox_op', lose_reply):
        assert manager.collect_earnings(daemon, host.clients[0], 'Revan')[0]
    assert not manager.collect_earnings(daemon, host.clients[0], 'Revan')[0]
    assert host.wallets['Revan'] == before + 380


@pytest.mark.parametrize('room', [0, 1, 100, 379, 380, 381])
def test_wallet_limit_rejects_before_any_partial_payment(shop, room):
    host, daemon, manager = shop
    assert buy(shop)[0]
    seller = host.clients[0]
    host.wallets['Revan'] = start = 10_000_000 - room
    original = daemon._sandbox_op
    grants = []

    def clamping_host(op, *args):
        if op == 'vendor_credits':
            grants.append(args[-1])
        if op == 'grant':
            grants.append(args[2])
            args = (*args[:2], min(args[2], 10_000_000 - host.wallets['Revan']), *args[3:])
        return original(op, *args)

    with patch.object(daemon, '_sandbox_op', clamping_host):
        ok, message = manager.collect_earnings(daemon, seller, 'Revan')
        if room < 380:
            assert not ok and not grants and '380' in message
            assert host.wallets['Revan'] == start
            state = VendorManager(manager.server_dir).data
            shelf = state['shelves']['hub_tar_m02aa']['revan']
            assert shelf['accrued_credits'] == 380 and not shelf.get('pending_payout')
            assert not state['payout_history']
            host.wallets['Revan'] = start = 9_999_620
            assert manager.collect_earnings(daemon, seller, 'Revan')[0]
        else:
            assert ok
        assert not manager.collect_earnings(daemon, seller, 'Revan')[0]
    assert grants == [380] and host.wallets['Revan'] == start + 380


def test_oversized_earnings_preserve_uncollected_portion(shop):
    host, daemon, manager = shop
    total = 10_001_000
    manager.data['shelves']['hub_tar_m02aa']['revan']['accrued_credits'] = total
    manager._save_unlocked()
    seller = host.clients[0]
    host.wallets['Revan'] = 200
    host.fail_next_grant_credits = True
    assert not manager.collect_earnings(daemon, seller, 'Revan')[0]
    assert VendorManager(manager.server_dir).get_owner_ledger('Revan')['accrued_credits'] == total
    assert host.wallets['Revan'] == 200
    ok, message = manager.collect_earnings(daemon, seller, 'Revan')
    assert ok and '+9999800 cr' in message and '1200 cr' in message
    assert host.wallets['Revan'] == 10_000_000
    reopened = VendorManager(manager.server_dir)
    assert reopened.get_owner_ledger('Revan')['accrued_credits'] == 1200
    assert not reopened.collect_earnings(daemon, seller, 'Revan')[0]
    host.wallets['Revan'] = 0
    assert reopened.collect_earnings(daemon, seller, 'Revan')[0]
    assert host.wallets['Revan'] == 1200
    assert sum(r['amount'] for r in reopened.data['payout_history']) == total


@pytest.mark.parametrize('interleave', ['deposit', 'spend', 'lost', 'forged', 'old host'])
def test_collection_requires_the_native_operation_receipt(shop, interleave):
    host, daemon, manager = shop
    assert buy(shop)[0]
    host.wallets['Revan'] = 9_999_620
    original = daemon._sandbox_op
    mutations = []

    def command(op, *args):
        if op == 'vendor_credits':
            mutations.append(args[3])
            if interleave == 'deposit':
                host.wallets['Revan'] += 100
        result = original(op, *args)
        if op == 'inventory' and interleave == 'old host':
            result.pop('vendorCredits', None)
        if op == 'vendor_credits':
            if interleave == 'spend':
                host.wallets['Revan'] -= 380
                raise RuntimeError('reply lost after spend')
            if interleave == 'lost':
                host.vendor_receipts.clear()
                raise RuntimeError('no receipt')
            if interleave == 'forged':
                result['vendorCredits']['id'] = 'stale'
        return result

    with patch.object(daemon, '_sandbox_op', command):
        ok, _ = manager.collect_earnings(daemon, host.clients[0], 'Revan')
    state = VendorManager(manager.server_dir).data
    shelf = state['shelves']['hub_tar_m02aa']['revan']
    assert len(mutations) == int(interleave != 'old host')
    if interleave in ('deposit', 'old host'):
        assert not ok and not shelf.get('pending_payout') and shelf['accrued_credits'] == 380
        assert host.wallets['Revan'] == 9_999_620 + 100 * (interleave == 'deposit')
    elif interleave == 'spend':
        assert ok and not shelf.get('pending_payout') and shelf['accrued_credits'] == 0
        assert state['payout_history'][0]['payout_id'] == mutations[0]
        assert host.wallets['Revan'] == 9_999_620
    else:
        assert not ok and shelf['pending_payout']['id'] == mutations[0]
        assert not state['payout_history']
        assert not manager.collect_earnings(daemon, host.clients[0], 'Revan')[0]


def test_wrong_live_identity_cannot_be_charged(shop):
    host, daemon, manager = shop
    assert not manager.buy_from_vendor(daemon, host.clients[2], 'Bastila', 'L0001')[0]
    assert host.wallets['Carth'] == 5000


def test_stale_managers_do_not_both_reserve(shop):
    from threading import Barrier
    host, daemon, manager = shop
    second = VendorManager(manager.server_dir)
    gate = Barrier(2)
    original = daemon._sandbox_op

    def align(op, *args):
        result = original(op, *args)
        if op == 'vault_export' and host.wallets[args[0]] == 5000:
            gate.wait(timeout=5)
        return result

    with patch.object(daemon, '_sandbox_op', align), ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(buy, shop, 1), pool.submit(buy, (host, daemon, second), 2)]
        assert sum(f.result()[0] for f in results) == 1
    assert host.wallets['Bastila'] + host.wallets['Carth'] == 9600


def test_stale_managers_cannot_both_pay_seller(shop):
    from threading import Barrier
    host, daemon, manager = shop
    assert buy(shop)[0]
    before = host.wallets['Revan']
    second = VendorManager(manager.server_dir)
    gate = Barrier(2)
    original = daemon._sandbox_op

    def align(op, *args):
        result = original(op, *args)
        if op == 'inventory' and result['credits'] == before:
            gate.wait(timeout=5)
        return result

    with patch.object(daemon, '_sandbox_op', align), ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(m.collect_earnings, daemon, host.clients[0], 'Revan') for m in (manager, second)]
        assert sum(f.result()[0] for f in results) == 1
    assert host.wallets['Revan'] == before + 380


def test_separate_crafting_storage_refuses_before_debit(shop, tmp_path):
    from kotor_player2.mmo_crafting import CraftingManager
    host, daemon, manager = shop
    manager.data['listings']['L0001']['metadata'] = dict(craft_kind='essence', essence_id='keen_edge')
    manager._save_unlocked()
    daemon.craft_mgr = CraftingManager(tmp_path / 'other')
    with patch.object(daemon, '_sandbox_op', wraps=daemon._sandbox_op) as commands:
        assert not buy(shop)[0]
        commands.assert_not_called()
    assert host.wallets['Bastila'] == 5000
    assert manager.data['listings']['L0001']['status'] == 'listed'


def test_listing_and_seller_snapshot_commit_together(shop):
    import base64
    import json
    host, _, manager = shop
    reopened = VendorManager(manager.server_dir)
    _, blob = reopened.cluster_store.load_player_vault('Revan')
    assert json.loads(base64.b64decode(blob)) == [host.wallets['Revan'], host.bags['Revan']]
    assert reopened.data['listings']['L0001']['status'] == 'listed'


def test_renewal_preserves_unresolved_payout(shop):
    host, daemon, manager = shop
    before = host.wallets['Revan']
    receipt = dict(id='interrupted', amount=380)
    manager.data['shelves']['hub_tar_m02aa']['revan']['pending_payout'] = receipt
    manager._save_unlocked()
    assert not manager.rent_shelf(daemon, host.clients[0], 'Revan')[0]
    reopened = VendorManager(manager.server_dir)
    assert reopened.data['shelves']['hub_tar_m02aa']['revan']['pending_payout'] == receipt
    assert host.wallets['Revan'] == before
