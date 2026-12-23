"""A missing bank response must never create a second copy of the credits."""
import base64
import json
import subprocess
import sys

import pytest

from kotor_player2 import mmo_economy as bank, network_access, sandbox_server
from test_mmo_economy_and_comlink import _EconomyFakeHost
from test_mmo_vendors import _VendorFakeHost


class LegacyHost(_EconomyFakeHost):
    def cmd(self, command):
        if command.startswith('coopsandbox inventory '):
            command = command.removesuffix(' vendor')
        assert not command.startswith('coopsandbox vendor_credits ')
        return super().cmd(command)


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(network_access, 'detect_lan_ipv4', lambda: '127.0.0.1')
    opened = []

    def create(modern=True, vault=True, host=None):
        host = host or (_VendorFakeHost() if modern else LegacyHost())
        if not host.clients:
            host.register_player('Aria', 7, credits=1000)
        cfg = sandbox_server.SandboxServerConfig(
            zone_id='tar_m02aa', bot_count=0, authoritative_vault=vault).clean()
        d = sandbox_server.SandboxServerDaemon(tmp_path, host, tmp_path/'state', cfg)
        opened.append(d)
        return d, host, host.clients[0]

    yield create
    for d in opened:
        d.cluster_store.close()


def action(d, row, withdrawal):
    call = bank.bank_withdraw if withdrawal else bank.bank_deposit
    return call(d, row, 'Aria', '100')


def stored(d):
    return d.cluster_store.load_player('Aria', include_vault=True)


def wallet(saved):
    return json.loads(base64.b64decode(saved['vault_b64']))[0]


@pytest.mark.parametrize('modern', [True, False])
@pytest.mark.parametrize('withdrawal', [True, False])
@pytest.mark.parametrize('vault', [True, False])
def test_only_correlated_lost_reply_settles_once(world, monkeypatch, modern, withdrawal, vault):
    d, host, row = world(modern, vault)
    if withdrawal:
        assert action(d, row, False)[0]
    send = host.cmd
    attempts = []

    def lost(command):
        reply = send(command)
        if command.startswith(('coopsandbox grant ', 'coopsandbox vendor_credits ')):
            attempts.append(command.split()[1])
            raise RuntimeError('private lost reply')
        return reply

    monkeypatch.setattr(host, 'cmd', lost)
    ok, message = action(d, row, withdrawal)
    assert 'private' not in message
    assert attempts == ['vendor_credits' if modern else 'grant']
    saved = stored(d)
    assert host.wallets['Aria'] == (1000 if withdrawal else 900)
    if not modern:
        assert not ok and 'review' in message.lower()
        assert saved['bank_pending']['delta'] == (100 if withdrawal else -100)
        assert saved['bank_credits'] == 0
        other, _, _ = world(False, vault, host)
        assert not action(other, row, withdrawal)[0] and len(attempts) == 1
        return
    assert ok
    assert host.wallets['Aria'] + saved['bank_credits'] == 1000
    assert not saved.get('bank_pending')
    if vault:
        assert wallet(saved) == host.wallets['Aria']


@pytest.mark.parametrize('withdrawal', [True, False])
def test_unobservable_outcome_blocks_repeat_across_processes(world, monkeypatch, withdrawal):
    d, host, row = world()
    if withdrawal:
        assert action(d, row, False)[0]
    send = host.cmd
    attempts = []

    def unavailable(command):
        if attempts and command.startswith('coopsandbox inventory '):
            raise OSError('private failure')
        reply = send(command)
        if command.startswith(('coopsandbox grant ', 'coopsandbox vendor_credits ')):
            attempts.append(command)
            raise OSError('private timeout')
        return reply

    with monkeypatch.context() as patch:
        patch.setattr(host, 'cmd', unavailable)
        ok, message = action(d, row, withdrawal)
        assert not ok and 'review' in message.lower() and 'private' not in message
    assert len(attempts) == 1
    before = host.wallets['Aria']
    read = """import sys
from kotor_player2.cluster_store import ClusterStore
with ClusterStore(sys.argv[1]) as store:
    assert store.load_player('Aria')['bank_pending']['delta'] == int(sys.argv[2])
"""
    subprocess.run([sys.executable, '-c', read, str(d.cluster_store.state_dir),
                    '100' if withdrawal else '-100'], timeout=20, check=True)
    other, _, _ = world(host=host)
    assert 'review' in bank.bank_summary(other, row, 'Aria').lower()
    for direction in (True, False):
        ok, message = action(other, row, direction)
        assert not ok and 'review' in message.lower()
    assert host.wallets['Aria'] == before and stored(other)['bank_pending']


def test_positive_refusal_releases_reservation(world):
    d, host, row = world()
    assert action(d, row, False)[0]
    host.fail_next_grant_credits = True
    assert not action(d, row, True)[0]
    assert not stored(d).get('bank_pending')
    assert stored(d)['bank_credits'] == 100 and host.wallets['Aria'] == 900
    assert action(d, row, True)[0] and host.wallets['Aria'] == 1000


@pytest.mark.parametrize('fault', ['changed', 'limit', 'owner', 'wrong_receipt', 'save'])
def test_no_unverified_delivery_or_automatic_refund(world, monkeypatch, fault):
    d, host, row = world()
    assert action(d, row, False)[0]
    send = host.cmd
    attempts = []

    def interrupted(command):
        reply = send(command)
        if command.startswith(('coopsandbox vendor_credits ', 'coopsandbox grant ')):
            attempts.append(command)
            if fault == 'save':
                def unavailable(*args, **kwargs):
                    raise OSError('private failure')
                monkeypatch.setattr(d.cluster_store, 'save_players_unlocked', unavailable)
        if fault == 'owner' and command.startswith('coopsandbox vault_export'):
            return dict(ok=True, output=[json.dumps(dict(ok=True, players=[
                dict(name='Aria', token='777', b64='T0xE')]))])
        if fault == 'wrong_receipt' and attempts:
            data = json.loads(reply['output'][0])
            data['guest'] = 'SomeoneElse'
            reply['output'] = [json.dumps(data)]
        return reply

    if fault == 'changed':
        row = dict(row, guest=dict(row['guest'], id=888))
    if fault == 'limit':
        host.wallets['Aria'] = 10_000_000
    before = host.wallets['Aria']
    monkeypatch.setattr(host, 'cmd', interrupted)
    ok, message = action(d, row, True)
    assert not ok and 'private' not in message
    if fault in ('changed', 'limit', 'owner'):
        assert not attempts and host.wallets['Aria'] == before
        assert stored(d)['bank_credits'] == 100
    else:
        assert len(attempts) == 1 and 'review' in message.lower()
        assert stored(d)['bank_credits'] == 0 and stored(d)['bank_pending']


@pytest.mark.parametrize('unrelated', [0, 100])
def test_legacy_delayed_payment_stays_pending(world, monkeypatch, unrelated):
    d, host, row = world(False)
    assert action(d, row, False)[0]
    send = host.cmd
    delayed = []

    def queue(command):
        if command.startswith('coopsandbox grant '):
            delayed.append(command)
            host.wallets['Aria'] += unrelated
            raise TimeoutError('response delayed')
        return send(command)

    monkeypatch.setattr(host, 'cmd', queue)
    ok, message = action(d, row, True)
    assert not ok and 'review' in message.lower()
    assert len(delayed) == 1
    send(delayed[0])
    other, _, _ = world(False, host=host)
    assert not action(other, row, True)[0]
    assert len(delayed) == 1 and host.wallets['Aria'] == 1000 + unrelated
    assert stored(other)['bank_pending'] and stored(other)['bank_credits'] == 0


def test_real_refusal_after_an_unrelated_wallet_change(world, monkeypatch):
    d, host, row = world()
    assert action(d, row, False)[0]
    send = host.cmd

    def changed(command):
        if command.startswith('coopsandbox vendor_credits '):
            host.wallets['Aria'] += 3
        return send(command)

    monkeypatch.setattr(host, 'cmd', changed)
    assert not action(d, row, True)[0]
    record = stored(d)
    assert not record.get('bank_pending') and record['bank_credits'] == 100
    assert wallet(record) == host.wallets['Aria'] == 903


@pytest.mark.parametrize('fault', ['stale_export', 'write'])
def test_interrupted_settlement_does_not_later_pair_new_bank_and_old_wallet(world, monkeypatch, fault):
    from kotor_player2 import mmo_comlink
    from kotor_player2.mmo_server import admission
    d, host, row = world()
    send = host.cmd
    exports = []
    original_save = d.cluster_store.save_players_unlocked

    def interrupted(command):
        result = send(command)
        if command.startswith('coopsandbox vault_export '):
            exports.append(result)
            if fault == 'stale_export':
                return exports[0]
        if fault == 'write' and command.startswith('coopsandbox vendor_credits '):
            def fail(*args, **kwargs):
                raise OSError('save failed')
            monkeypatch.setattr(d.cluster_store, 'save_players_unlocked', fail)
        return result

    monkeypatch.setattr(host, 'cmd', interrupted)
    ok, message = action(d, row, False)
    assert not ok and 'review' in message.lower()
    monkeypatch.setattr(network_access, 'detect_lan_ipv4', lambda: '127.0.0.1')
    monkeypatch.setattr(d.cluster_store, 'save_players_unlocked', original_save)
    admission.select(d, [])
    record = stored(d)
    assert wallet(record) + record['bank_credits'] == 1000
    assert record['bank_pending']
    other, _, _ = world(host=host)
    menus = []
    other.send_remote_menu = lambda cid, spec, callbacks: menus.append(spec) or True
    assert mmo_comlink.open_bank_menu(other, 7, 'Aria', row)
    assert 'review' in menus[-1]['text'].lower()
    assert not any('withdraw' in label.lower() for label in menus[-1]['rows'])


def test_legacy_acknowledged_roundtrip_updates_both_stores(world):
    d, host, row = world(False)
    for direction in (False, True):
        assert action(d, row, direction)[0]
        saved = stored(d)
        assert wallet(saved) == host.wallets['Aria']
        assert saved['bank_credits'] + wallet(saved) == 1000


@pytest.mark.parametrize('cause', ['invalid', 'divergent', 'vault_only', 'other_owner', 'clean'])
def test_sibling_wallet_requires_matching_snapshot_and_clean_cache(world, cause):
    d, host, row = world()
    assert action(d, row, False)[0]
    other, _, _ = world(host=host)
    if cause == 'invalid':
        d.players['Aria']['bad'] = float('nan')
    if cause == 'divergent':
        d.players['Aria']['district'] = 'unsaved'
    assert action(other, row, False)[0]
    if cause in ('vault_only', 'other_owner'):
        d.cluster_store.save_player_vault('Aria', '777' if cause == 'other_owner' else '123', 'T0xE')
    ok, _ = action(d, row, True)
    assert ok == (cause == 'clean')
    assert host.wallets['Aria'] == (900 if ok else 800)
    if cause == 'divergent':
        assert d.players['Aria']['district'] == 'unsaved'


def test_stale_second_host_cannot_overwrite_sibling_settlement(world):
    d, host, row = world()
    assert action(d, row, False)[0]
    other, stale, stale_row = world()
    stale.wallets['Aria'] = 900
    assert action(d, row, False)[0]
    assert not action(other, stale_row, False)[0]
    assert stale.wallets['Aria'] == 900
    assert wallet(stored(d)) == host.wallets['Aria'] == 800
    assert stored(d)['bank_credits'] == 200
