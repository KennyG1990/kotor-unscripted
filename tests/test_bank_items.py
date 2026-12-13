"""Physical inventory must never be paid out twice after an interrupted bank action."""
import base64
import json

import pytest

from kotor_player2 import mmo_economy as bank, network_access, sandbox_server
from test_mmo_economy_and_comlink import _EconomyFakeHost


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(network_access, 'detect_lan_ipv4', lambda: '127.0.0.1')
    opened = []

    def create(vault=True, forged=False, host=None):
        if host is None:
            host = _EconomyFakeHost()
            item = dict(resref='medpac', name='Medpac', stack=2)
            if forged:
                item.update(craftId='special_1', stack=1, makerMark='Maker', durability=85, craftFlags=2)
            host.register_player('Aria', 7, credits=1000, items=[item])
        cfg = sandbox_server.SandboxServerConfig(
            zone_id='tar_m02aa', bot_count=0, authoritative_vault=vault).clean()
        d = sandbox_server.SandboxServerDaemon(tmp_path, host, tmp_path/'state', cfg)
        opened.append(d)
        return d, host, host.clients[0]

    yield create
    for d in opened:
        d.cluster_store.close()


def stored(d):
    return d.cluster_store.load_player('Aria', include_vault=True)


def stock(items):
    return sum(i.get('stack', i.get('count', 1)) for i in items)


@pytest.mark.parametrize('vault', [True, False])
@pytest.mark.parametrize('forged', [True, False])
def test_round_trip(world, vault, forged):
    d, host, row = world(vault, forged)
    count = 1 if forged else 2
    assert bank.bank_deposit(d, row, 'Aria', '#1', count)[0]
    assert not host.bags['Aria'] and stock(stored(d)['bank_items']) == count
    if vault:
        assert not json.loads(base64.b64decode(stored(d)['vault_b64']))[1]
    assert bank.bank_withdraw(d, row, 'Aria', '#1', count)[0]
    record = stored(d)
    assert not record['bank_items'] and 'bank_pending' not in record
    assert stock(host.bags['Aria']) == count
    if vault:
        assert json.loads(base64.b64decode(record['vault_b64']))[1] == host.bags['Aria']
    if forged:
        assert host.bags['Aria'][0]['craftId'] == 'special_1'
        assert host.bags['Aria'][0]['makerMark'] == 'Maker'
        assert host.bags['Aria'][0]['durability'] == 85


@pytest.mark.parametrize('vault', [True, False])
@pytest.mark.parametrize('forged', [True, False])
@pytest.mark.parametrize('withdraw', [True, False])
def test_lost_reply_across_restart(world, monkeypatch, vault, forged, withdraw):
    d, host, row = world(vault, forged)
    if withdraw:
        assert bank.bank_deposit(d, row, 'Aria', '#1')[0]
    issued = []
    send = host.cmd

    def lost(command):
        reply = send(command)
        if command.split()[1] in ('take_item', 'grant', 'forge_item'):
            issued.append(command.split()[1])
            raise RuntimeError('private lost reply')
        return reply

    monkeypatch.setattr(host, 'cmd', lost)
    op = bank.bank_withdraw if withdraw else bank.bank_deposit
    ok, message = op(d, row, 'Aria', '#1')
    assert not ok and 'review' in message.lower() and 'private' not in message
    assert stock(host.bags['Aria']) == (2 - int(forged)) - int(not withdraw)
    d.cluster_store.close()
    other, _, _ = world(vault, host=host)
    record = stored(other)
    assert not record['bank_items'] and record['bank_pending']['item']['count'] == 1
    if forged:
        assert record['bank_pending']['item']['metadata']['craft_id'] == 'special_1'
    for action, target in [(op, '#1'), (bank.bank_deposit, '25'), (bank.bank_deposit, '#1')]:
        ok, message = action(other, row, 'Aria', target)
        assert not ok and 'review' in message.lower()
    assert issued == [('forge_item' if forged else 'grant') if withdraw else 'take_item']


@pytest.mark.parametrize('fault', ['raise', 'recipient', 'wrong_item', 'missing', 'session',
                                   'lying', 'stale_snapshot', 'save_failed'])
def test_no_blind_refund(world, monkeypatch, fault):
    d, host, row = world()
    assert bank.bank_deposit(d, row, 'Aria', '#1')[0]
    send = d._sandbox_op
    attempts = []

    def interrupt(op, *args, **kw):
        if op != 'grant':
            if op == 'vault_export' and attempts and fault == 'stale_snapshot':
                return dict(ok=True, players=[dict(name='Aria', token='123', b64=stored(d)['vault_b64'])])
            return send(op, *args, **kw)
        attempts.append(op)
        if fault == 'raise':
            raise RuntimeError('transport failed')
        if fault == 'lying':
            return dict(ok=True, guest='Aria', items=['medpac'], skipped=[])
        result = send(op, *args, **kw)
        if fault == 'recipient':
            result['guest'] = 'Other'
        if fault == 'wrong_item':
            result['items'] = ['other']
        if fault == 'missing':
            del result['skipped']
        if fault == 'session':
            row['address'] = 'other'
        if fault == 'save_failed':
            def fail(**kwargs):
                raise OSError('disk unavailable')
            monkeypatch.setattr(d, '_save_players', fail)
        return result

    with monkeypatch.context() as patch:
        patch.setattr(d, '_sandbox_op', interrupt)
        ok, message = bank.bank_withdraw(d, row, 'Aria', '#1')
    assert not ok and 'review' in message.lower() and attempts == ['grant']
    assert not stored(d)['bank_items'] and stored(d)['bank_pending']
    assert not d.players['Aria']['bank_items'] and d.players['Aria']['bank_pending']


@pytest.mark.parametrize('failure', ['none', 'lost', 'refused'])
@pytest.mark.parametrize('withdraw', [True, False])
def test_partial_transfer(world, monkeypatch, failure, withdraw):
    d, host, row = world()
    if withdraw:
        assert bank.bank_deposit(d, row, 'Aria', '#1', 2)[0]
    send = d._sandbox_op
    calls = []

    def partial(op, *args, **kw):
        if op not in ('grant', 'take_item'):
            return send(op, *args, **kw)
        calls.append(op)
        if len(calls) == 1:
            if op == 'take_item':
                return send(op, *args[:2], 1, *args[3:], **kw)
            result = send(op, *args[:3], 'medpac', *args[4:], **kw)
            result['skipped'] = ['medpac']
            return result
        if failure == 'refused':
            raise RuntimeError('no space')
        result = send(op, *args, **kw)
        if failure == 'lost':
            raise TimeoutError('lost')
        return result

    monkeypatch.setattr(d, '_sandbox_op', partial)
    op = bank.bank_withdraw if withdraw else bank.bank_deposit
    ok, message = op(d, row, 'Aria', '#1', 2)
    assert not ok and len(calls) == 2
    record = stored(d)
    if failure == 'none':
        assert 'rolled back' in message and 'bank_pending' not in record
        assert stock(record['bank_items']) == (2 if withdraw else 0)
        assert stock(host.bags['Aria']) == (0 if withdraw else 2)
    else:
        assert 'review' in message.lower() and 'rolled back' not in message
        assert record['bank_pending'] and not record['bank_items']


@pytest.mark.parametrize('forged', [False, True])
def test_host_refuses_full_saved_inventory_before_grant(world, monkeypatch, forged):
    d, host, row = world(forged=forged)
    count = 1 if forged else 2
    assert bank.bank_deposit(d, row, 'Aria', '#1', count)[0]
    send = host.cmd

    def capped(command):
        parts = command.split()
        if parts[1] in ('grant', 'forge_item'):
            assert parts[-2:] == ['bank', 'Aria']
            if forged:
                result = dict(ok=True, guest='Aria', resref='medpac', craftId='special_1', noSpace=True)
            else:
                result = dict(ok=True, guest='Aria', items=[], skipped=['medpac'] * count)
            return dict(ok=True, output=[json.dumps(result)])
        return send(command)

    monkeypatch.setattr(host, 'cmd', capped)
    ok, msg = bank.bank_withdraw(d, row, 'Aria', '#1', count)
    assert not ok and 'kept safely' in msg
    assert not host.bags['Aria'] and stock(stored(d)['bank_items']) == count
    assert 'bank_pending' not in stored(d)


def test_legacy_or_ambiguous_target_gets_no_mutation(world, monkeypatch):
    d, host, row = world()
    send = d._sandbox_op
    mutations = []

    def legacy(op, *args, **kw):
        if op in ('grant', 'take_item', 'forge_item'):
            mutations.append(op)
        result = send(op, *args, **kw)
        if op == 'inventory':
            result.pop('bankItems', None)
        return result

    monkeypatch.setattr(d, '_sandbox_op', legacy)
    assert not bank.bank_deposit(d, row, 'Aria', '#1')[0]
    assert not mutations and stock(host.bags['Aria']) == 2


def test_forged_deposit_uses_current_wear_and_flags(world):
    d, host, row = world(forged=True)
    item = host.bags['Aria'][0]
    item['metadata'] = dict(forge_spec=dict(resref='medpac', craft_id='special_1',
                                            maker_mark='Maker', durability=100, flags=16))
    assert bank.bank_deposit(d, row, 'Aria', '#1')[0]
    recipe = stored(d)['bank_items'][0]['metadata']['forge_spec']
    assert recipe['durability'] == 85 and recipe['flags'] == 2
    assert bank.bank_withdraw(d, row, 'Aria', '#1')[0]
    assert host.bags['Aria'][0]['durability'] == 85 and host.bags['Aria'][0]['craftFlags'] == 2


def test_forged_deposit_without_recipe_preserves_unrecoverable_properties(world):
    d, host, row = world(forged=True)
    host.bags['Aria'][0]['customProps'] = [dict(propertyName=9)]
    assert not bank.bank_deposit(d, row, 'Aria', '#1')[0]
    assert len(host.bags['Aria']) == 1 and host.bags['Aria'][0]['customProps']


def test_same_number_of_different_effects_refused_on_host(world, monkeypatch):
    d, host, row = world(forged=True)
    item = host.bags['Aria'][0]
    item['customProps'] = [dict(kind='attack_bonus', value=1)]
    item['metadata'] = dict(forge_spec=dict(resref='medpac', craft_id='special_1', maker_mark='Maker',
                                            props=[dict(kind='attack_bonus', value=2)]))
    send = host.cmd
    comparisons = []

    def compare(command):
        parts = command.split()
        if parts[1] == 'take_item':
            assert parts[5:8] == ['special_1', 'bank', 'Aria']
            recipe = json.loads(base64.b64decode(parts[8]))
            comparisons.append(recipe['props'] == item['customProps'])
            if not comparisons[-1]:
                result = dict(ok=True, guest='Aria', resref='medpac', craftId='special_1', removed=0)
                return dict(ok=True, output=[json.dumps(result)])
        return send(command)

    monkeypatch.setattr(host, 'cmd', compare)
    assert not bank.bank_deposit(d, row, 'Aria', '#1')[0]
    assert comparisons == [False] and not stored(d)['bank_items']
    assert 'bank_pending' not in stored(d) and host.bags['Aria'] == [item]


@pytest.mark.parametrize('vault', [True, False])
def test_uncommitted_reservation_cannot_issue_grant_or_debit_later(world, monkeypatch, vault):
    d, host, row = world(vault)
    assert bank.bank_deposit(d, row, 'Aria', '#1')[0]
    sent = []
    send = host.cmd

    def spy(command):
        if command.split()[1] == 'grant':
            sent.append(command)
        return send(command)

    saves = []

    def fail(*args, **kwargs):
        saves.append(True)
        raise OSError('disk unavailable')

    with monkeypatch.context() as patch:
        patch.setattr(host, 'cmd', spy)
        patch.setattr(d.cluster_store, 'save_players_unlocked', fail)
        assert not bank.bank_withdraw(d, row, 'Aria', '#1')[0]
    assert saves and not sent
    d._save_players()
    record = stored(d)
    assert 'bank_pending' not in record and stock(record['bank_items']) == 1
    assert stock(host.bags['Aria']) == 1
