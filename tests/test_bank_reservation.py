"""An operation is bound to the selection before any external inventory read."""
from copy import deepcopy

import pytest

from kotor_player2 import mmo_economy as bank, network_access, sandbox_server
from test_mmo_economy_and_comlink import _EconomyFakeHost


@pytest.fixture(params=[True, False], ids=['vault', 'legacy'])
def workers(tmp_path, monkeypatch, request):
    monkeypatch.setattr(network_access, 'detect_lan_ipv4', lambda: '127.0.0.1')
    host = _EconomyFakeHost()
    host.register_player('Aria', 7, credits=1000, items=[dict(resref='medpac', name='Medpac', stack=3)])
    cfg = sandbox_server.SandboxServerConfig(
        zone_id='tar_m02aa', bot_count=0, authoritative_vault=request.param).clean()
    a, b = [sandbox_server.SandboxServerDaemon(tmp_path, host, tmp_path/'state', cfg) for _ in range(2)]
    try:
        yield a, b, host, host.clients[0]
    finally:
        a.cluster_store.close()
        b.cluster_store.close()


@pytest.mark.parametrize('item', [True, False])
@pytest.mark.parametrize('withdraw', [True, False])
@pytest.mark.parametrize('saved', [True, False, 'unbound'])
def test_sibling_settles_during_roster_query(workers, monkeypatch, item, withdraw, saved):
    d, sibling, host, row = workers
    target = '#1' if item else '100'
    if saved is True:
        assert bank.bank_deposit(d, row, 'Aria', '1')[0]
        assert bank.bank_withdraw(d, row, 'Aria', '1')[0]
    elif saved:
        d._ensure_player('Aria')
        d._save_players(names=['Aria'])
    if withdraw:
        assert bank.bank_deposit(d, row, 'Aria', target)[0]
    action = bank.bank_withdraw if withdraw else bank.bank_deposit
    lookup = host.state
    seen = []

    def race(what):
        if not seen:
            seen.append(action)
            seen.append(action(sibling, row, 'Aria', target)[0])
            bank.bank_summary(d, row, 'Aria')
        return lookup(what)

    monkeypatch.setattr(host, 'state', race)
    ok, msg = action(d, row, 'Aria', target)
    assert seen == [action, True]
    assert not ok and 'review' in msg.lower()
    stored = d.cluster_store.load_player('Aria')
    assert 'bank_pending' not in stored
    assert stored['bank_credits'] == (0 if item or withdraw else 100)
    assert host.wallets['Aria'] + stored['bank_credits'] == 1000
    assert sum(i['count'] for i in stored['bank_items']) == int(item and not withdraw)
    assert sum(i['stack'] for i in host.bags['Aria']) == 3 - int(item and not withdraw)
    if not withdraw and (not saved or (saved == 'unbound' and d.config.authoritative_vault)):
        # No matching prior owner. Do not adopt the newly bound character.
        from kotor_player2.mmo_server import admission
        assert admission.held(d, 'Aria')
        assert not d.players['Aria']['bank_items'] and d.players['Aria']['bank_credits'] == 0
        d._save_players()
        assert d.cluster_store.load_player('Aria') == stored
        return
    assert d.players['Aria']['bank_items'] == stored['bank_items']
    assert d.players['Aria']['bank_credits'] == stored['bank_credits']


@pytest.mark.parametrize('item', [True, False])
def test_replaced_or_removed_before_dispatch(workers, monkeypatch, item):
    d, sibling, host, row = workers
    target = '#1' if item else '100'
    assert bank.bank_deposit(d, row, 'Aria', target)[0]
    module = bank.bank_items if item else bank.bank_credits
    original = module.transfer
    replacement = [dict(resref='different', count=1)]

    def replace(*args, **kwargs):
        new = sibling._ensure_player('Aria')
        new.update(bank_items=deepcopy(replacement), bank_credits=0)
        sibling._save_players(names=['Aria'])
        bank.bank_summary(d, row, 'Aria')
        return original(*args, **kwargs)

    monkeypatch.setattr(module, 'transfer', replace)
    before = deepcopy(host.bags)
    ok, message = bank.bank_withdraw(d, row, 'Aria', target)
    assert not ok and 'review' in message.lower()
    assert host.bags == before and host.wallets['Aria'] == (1000 if item else 900)
    assert d.cluster_store.load_player('Aria')['bank_items'] == replacement
    assert d.players['Aria']['bank_items'] == replacement


@pytest.mark.parametrize('item', [True, False])
@pytest.mark.parametrize('stage', [1, 2])
def test_newer_character_bytes_after_capture(workers, monkeypatch, item, stage):
    from kotor_player2.mmo_server import vaults
    d, _, host, row = workers
    if not d.config.authoritative_vault:
        from dataclasses import replace
        d.config = replace(d.config, authoritative_vault=True)
    target = '#1' if item else '100'
    assert bank.bank_deposit(d, row, 'Aria', target)[0]
    original = bank.bank_credits._capture
    captures = []
    changed = []

    def race(*args, **kwargs):
        old = original(*args, **kwargs)
        captures.append(old)
        if len(captures) == stage:
            host.wallets['Aria'] += 7
            newer = original(*args, **kwargs)
            vaults.persist(d, newer, check_revision=True)
            changed.append(newer['Aria'][2])
        return old

    monkeypatch.setattr(bank.bank_credits, '_capture', race)
    ok, msg = bank.bank_withdraw(d, row, 'Aria', target)
    assert not ok and 'review' in msg.lower()
    saved = d.cluster_store.load_player('Aria', include_vault=True)
    assert changed == [saved['vault_b64']] == [d.players['Aria']['vault_b64']]
    assert ('bank_pending' in saved) == (stage == 2)
    assert host.wallets['Aria'] == (907 if not item and stage == 1 else 1007)
    assert sum(i['stack'] for i in host.bags['Aria']) == (2 if item and stage == 1 else 3)


@pytest.mark.parametrize('stage', [1, 2])
def test_cancellation_cannot_flush_a_half_edit(workers, monkeypatch, stage):
    d, _, host, row = workers
    assert bank.bank_deposit(d, row, 'Aria', '100')[0]
    save = d.cluster_store.save_players_unlocked
    writes = []

    def cancel(*args, **kwargs):
        result = save(*args, **kwargs)
        writes.append(True)
        if len(writes) == stage:
            raise KeyboardInterrupt()
        return result

    with monkeypatch.context() as patch:
        patch.setattr(d.cluster_store, 'save_players_unlocked', cancel)
        with pytest.raises(KeyboardInterrupt):
            bank.bank_withdraw(d, row, 'Aria', '100')
    before = d.cluster_store.load_player('Aria', include_vault=True)
    assert ('bank_pending' in before) == (stage == 2)
    assert d.players['Aria'].get('bank_pending') == before.get('bank_pending')
    d._save_players(names=['Aria'])
    assert d.cluster_store.load_player('Aria', include_vault=True) == before
