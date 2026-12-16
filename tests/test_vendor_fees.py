"""Market fees must survive missing host replies and interrupted saves."""
import base64
import json
from unittest.mock import patch

import pytest

import test_mmo_vendors as fixtures
from kotor_player2 import network_access
from kotor_player2.cluster_store import transaction_held


@pytest.fixture
def shop(tmp_path, monkeypatch):
    monkeypatch.setattr(network_access, 'detect_lan_ipv4', lambda: '127.0.0.1')
    _, d = fixtures.MmoVendorsTests()._make_daemon(tmp_path)
    try:
        yield d
    finally:
        d.cluster_store.close()


def action(d, kind):
    manager = d.vendor_mgr
    args = (d, d.host.clients[0], 'Revan')
    if kind == 'deed':
        return manager.buy_vendor_deed(*args)
    if kind == 'shelf':
        return manager.rent_shelf(*args)
    if kind == 'stall':
        return manager.deploy_vendor(*args, 'v0001', 'stall', pad_index=1)
    return manager.renew_bazaar_stall(*args, 'v0001')


def pending(d):
    with d.cluster_store.transaction() as db:
        return db.execute('SELECT name, amount FROM vendor_fees').fetchall()


def saved(d):
    token, data = d.cluster_store.load_player_vault('Revan')
    return json.loads(base64.b64decode(data))[0]


@pytest.mark.parametrize('kind,amount', [('deed', 750), ('shelf', 100), ('stall', 500), ('renew', 500)])
def test_lost_fee_reply_uses_native_receipt(shop, kind, amount):
    if kind in ('stall', 'renew'):
        assert action(shop, 'deed')[0]
    if kind == 'renew':
        assert action(shop, 'stall')[0]
    initial = shop.host.wallets['Revan']
    old = shop._sandbox_op
    moves = []

    def lose(op, *args, **kw):
        assert not transaction_held(shop.cluster_store.lock)
        result = old(op, *args, **kw)
        if op in ('grant', 'vendor_credits'):
            moves.append(op)
            raise RuntimeError('lost reply')
        return result

    with patch.object(shop, '_sandbox_op', lose):
        assert action(shop, kind)[0]
    assert moves == ['vendor_credits']
    assert saved(shop) == shop.host.wallets['Revan'] == initial - amount
    assert not pending(shop)


@pytest.mark.parametrize('failure', ['missing', 'declined', 'interrupted', 'replacement', 'snapshot'])
def test_unresolved_payment_survives_reopen(shop, tmp_path, failure):
    old = shop._sandbox_op
    debits = []

    def op(verb, *args, **kwargs):
        if debits and failure == 'missing':
            raise RuntimeError('unavailable')
        if debits and failure == 'snapshot' and verb == 'vault_export':
            raise RuntimeError('missing snapshot')
        if debits and failure == 'declined' and verb in ('vendor_credits', 'grant'):
            raise RuntimeError('refused refund')
        reply = old(verb, *args, **kwargs)
        if verb in ('vendor_credits', 'grant'):
            debits.append(verb)
            if failure == 'interrupted':
                raise KeyboardInterrupt
            if failure == 'replacement':
                shop.host.clients[0]['guest']['id'] += 1
        return reply

    with patch.object(shop, '_sandbox_op', op):
        if failure == 'interrupted':
            with pytest.raises(KeyboardInterrupt):
                action(shop, 'deed')
        elif failure == 'declined':
            with patch.object(shop.vendor_mgr, '_save_unlocked', side_effect=OSError):
                ok, message = action(shop, 'deed')
            assert not ok and 'review' in message and 'refunded' not in message
        else:
            ok, message = action(shop, 'deed')
            assert not ok and 'review' in message
    assert len(debits) == 1 and shop.host.wallets['Revan'] == 4250
    assert pending(shop) == [('Revan', 750)]
    assert not action(shop, 'deed')[0] and shop.host.wallets['Revan'] == 4250
    shop.cluster_store.close()
    host, restarted = fixtures.MmoVendorsTests()._make_daemon(tmp_path)
    try:
        assert not action(restarted, 'shelf')[0] and host.wallets['Revan'] == 5000
        assert not restarted.vendor_mgr.data['player_vendors']
        assert pending(restarted) == [('Revan', 750)]
    finally:
        restarted.cluster_store.close()


@pytest.mark.parametrize('kind', ['deed', 'shelf'])
def test_rollback_requires_confirmed_refund(shop, kind):
    with patch.object(shop.vendor_mgr, '_save_unlocked', side_effect=OSError):
        ok, msg = action(shop, kind)
    assert not ok and 'refunded' in msg
    assert shop.host.wallets['Revan'] == saved(shop) == 5000 and not pending(shop)
    assert not shop.vendor_mgr.data['shelves'] and not shop.vendor_mgr.data['player_vendors']
    assert action(shop, kind)[0]


def test_declined_charge_and_no_reservation(shop):
    shop.host.fail_next_grant_credits = True
    assert not action(shop, 'shelf')[0] and shop.host.wallets['Revan'] == 5000
    assert not pending(shop)
    assert action(shop, 'shelf')[0] and saved(shop) == 4900


@pytest.mark.parametrize('kind', ['shelf', 'deed', 'stall', 'renew'])
def test_refresh_during_debit_does_not_discard_service(shop, kind):
    if kind in ('stall', 'renew'):
        assert action(shop, 'deed')[0]
    if kind == 'renew':
        assert action(shop, 'stall')[0]
    vm = shop.vendor_mgr
    before = vm.data['player_vendors'].get('v0001', {}).get('lease_expires_at', 0)
    original = shop._sandbox_op

    def refresh(verb, *args, **kw):
        result = original(verb, *args, **kw)
        if verb == 'vendor_credits':
            vm.browse_vendor_stock('hub_tar_m02aa')
        return result

    with patch.object(shop, '_sandbox_op', refresh):
        assert action(shop, kind)[0]
    state = shop.cluster_store.load_vendors(strict=True)
    if kind == 'shelf':
        assert 'revan' in state['shelves']['hub_tar_m02aa']
    elif kind == 'deed':
        assert state['player_vendors']['v0001']['owner'] == 'Revan'
    else:
        assert state['player_vendors']['v0001']['lease_expires_at'] > before


@pytest.mark.parametrize('shared', [True, False])
def test_plain_lock_not_entered_twice(shop, shared):
    import threading

    class StrictLock:
        def __init__(self):
            self.lock = threading.Lock()

        def __enter__(self):
            if not self.lock.acquire(timeout=0.1):
                raise RuntimeError('recursive acquisition')

        def __exit__(self, *_):
            self.lock.release()

    vm = shop.vendor_mgr
    vm.data['listings']['L1'] = dict(
        listing_id='L1', owner='Revan', owner_lower='revan', vendor_id='hub_tar_m02aa',
        status='delivered', store_kind='consignment', purchase=dict(
            slots=6, at=123, buyer='Carth', price=100, fee=5))
    vm._save_unlocked()
    shop.cluster_store.lock = StrictLock()
    shop.vendor_mgr.lock = shop.cluster_store.lock if shared else StrictLock()
    assert action(shop, 'deed')[0]
    assert vm.data['shelves']['hub_tar_m02aa']['revan']['accrued_credits'] == 95
    assert action(shop, 'stall')[0]
    balance = shop.host.wallets['Revan']
    assert action(shop, 'stall')[0] and shop.host.wallets['Revan'] == balance
    assert action(shop, 'renew')[0]


def test_exception_after_commit_never_refunds_or_loses_success(shop):
    from kotor_player2 import vendor_fees
    original = vendor_fees._checkpoint

    def late(*a, **kw):
        original(*a, **kw)
        if not kw.get('reserve'):
            raise OSError('lost local commit acknowledgement')

    with patch.object(vendor_fees, '_checkpoint', late):
        assert action(shop, 'deed')[0]
    assert not pending(shop)
    assert list(shop.cluster_store.load_vendors()['player_vendors']) == ['v0001']
    assert saved(shop) == shop.host.wallets['Revan'] == 4250


def test_cannot_replace_newer_inventory(shop):
    original = shop._sandbox_op

    def competing(verb, *args, **kw):
        result = original(verb, *args, **kw)
        if verb == 'vendor_credits':
            shop.cluster_store.save_player_vault('Revan', '123', 'changed')
        return result

    with patch.object(shop, '_sandbox_op', competing):
        ok, message = action(shop, 'deed')
    assert not ok and 'review' in message and pending(shop)
    assert shop.cluster_store.load_player_vault('Revan') == ('123', 'changed')
    assert not shop.vendor_mgr.data['player_vendors']


def test_no_capture_no_fee(shop):
    shop.config.authoritative_vault = False
    assert not action(shop, 'deed')[0]
    assert not pending(shop) and shop.host.wallets['Revan'] == 5000


def test_no_fee_without_exact_wallet_support(shop):
    original = shop._sandbox_op

    def legacy(verb, *args, **kw):
        reply = original(verb, *args, **kw)
        if verb == 'inventory':
            reply.pop('vendorCredits', None)
        return reply

    with patch.object(shop, '_sandbox_op', legacy):
        assert not action(shop, 'shelf')[0]
    assert not pending(shop) and shop.host.wallets['Revan'] == 5000


def test_insufficient_credits_unchanged(shop):
    shop.host.wallets['Revan'] = 749
    ok, message = action(shop, 'deed')
    assert not ok and '750' in message and '749' in message
    assert not pending(shop) and shop.host.wallets['Revan'] == 749


def test_interrupted_fee_does_not_block_another_owner(shop):
    original = shop._sandbox_op

    def disconnect(verb, *args, **kw):
        result = original(verb, *args, **kw)
        if verb == 'vendor_credits':
            raise KeyboardInterrupt
        return result

    with patch.object(shop, '_sandbox_op', disconnect), pytest.raises(KeyboardInterrupt):
        action(shop, 'deed')
    assert shop.vendor_mgr.rent_shelf(shop, shop.host.clients[1], 'Bastila')[0]
    assert pending(shop) == [('Revan', 750)] and not action(shop, 'shelf')[0]


def test_sql_commit_interruption_still_refreshes_gateway(shop):
    from contextlib import contextmanager
    from kotor_player2 import vendor_purchase

    shop.players['Revan'] = shop._new_player_record('Revan')
    notify = []
    shop._on_vault_persisted = lambda names: notify.append((names, saved(shop)))
    transaction = vendor_purchase._transaction
    store = shop.cluster_store

    @contextmanager
    def lose_commit_ack(manager):
        with transaction(manager) as db:
            yield db
        if shop.host.wallets['Revan'] == 4250 and ('lost', None) not in notify and not pending(shop):
            notify.append(('lost', None))
            raise OSError('interrupted before publishing the cache')

    with patch.object(vendor_purchase, '_transaction', lose_commit_ack):
        assert action(shop, 'deed')[0]
    assert notify == [(['Revan'], 5000), ('lost', None), (['Revan'], 4250)]
    assert store.load_player_vault('Revan')[1] == shop.players['Revan']['vault_b64']
