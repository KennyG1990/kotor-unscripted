"""A display or transfer must never convert damaged vault data to empty storage."""
from copy import deepcopy
from unittest.mock import patch

import pytest

import test_mmo_economy_and_comlink as fixtures
from kotor_player2 import mmo_comlink, mmo_economy as bank, network_access, settings_page
from kotor_player2.mmo_server import bank_state


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(network_access, 'detect_lan_ipv4', lambda: '127.0.0.1')
    host, daemon = fixtures.EconomyAndComlinkTests()._make_daemon(tmp_path)
    try:
        yield daemon, host.clients[0]
    finally:
        daemon.cluster_store.close()


@pytest.mark.parametrize('damaged', [
    dict(bank_items={'legacy': 'retain'}),
    dict(bank_items=None),
    dict(bank_credits='unknown'),
    dict(bank_credits=-2),
    dict(bank_credits=True),
    dict(bank_credits=1.5),
    dict(bank_items=[None]),
    dict(bank_items=[dict(resref='medpac', count=0)]),
    dict(bank_items=[dict(resref='medpac', count=True)]),
    dict(bank_items=[dict(resref='medpac', count=1.0)]),
    dict(bank_items=[dict(resref='medpac', metadata=[])]),
    dict(bank_items=[dict(resref='medpac', metadata=dict(craft_kind='forged', craft_id='x'))]),
    dict(bank_items=[dict(resref='medpac', metadata=dict(craft_kind='essence', essence_id=None))]),
])
def test_held_across_display_transfer_and_autosave(world, tmp_path, damaged):
    d, row = world
    player = d._ensure_player('Revan', mark_dirty=True)
    player.update(deepcopy(damaged), last_level=row['guest']['level'])
    d._save_players(names=['Revan'])
    before = d.cluster_store.load_player('Revan')
    assert 'review' in bank.bank_summary(d, row, 'Revan').lower()
    assert mmo_comlink.open_main_comlink(d, 1, 'Revan', row)
    assert 'Bank: REVIEW' in d.host.menus[-1][1]['text']
    with patch.object(bank, 'inspect_inventory', side_effect=AssertionError):
        assert mmo_comlink.open_bank_menu(d, 1, 'Revan', row)
    menu = d.host.menus[-1][1]
    settings_page._validate_spec(menu)
    assert 'review' in menu['text'] and len(menu['rows']) == 1
    with patch.object(d, '_sandbox_op', side_effect=AssertionError) as send:
        for action in (bank.bank_deposit, bank.bank_withdraw):
            for target in ('#1', '10'):
                ok, reason = action(d, row, 'Revan', target)
                assert not ok and 'review' in reason.lower()
        assert not d.vendor_mgr._store_item_in_player_vault_unlocked(d, 'Revan', 'medpac', 'Medpac')
        send.assert_not_called()
    d._save_players()
    d.cluster_store.close()
    _, other = fixtures.EconomyAndComlinkTests()._make_daemon(tmp_path)
    try:
        assert other.cluster_store.load_player('Revan') == before
        assert not bank_state.readable(other.players['Revan'])
    finally:
        other.cluster_store.close()


def test_pending_precedes_damage(world):
    d, row = world
    d._ensure_player('Revan').update(bank_pending={}, bank_items=None)
    assert 'pending' in bank.bank_summary(d, row, 'Revan')
    assert mmo_comlink.open_bank_menu(d, 1, 'Revan', row)
    assert 'Do not repeat' in d.host.menus[-1][1]['text']


def test_legacy_single_item_is_usable_without_read_repair(world):
    d, row = world
    player = d._ensure_player('Revan')
    player['bank_items'] = [dict(resref='medpac')]
    assert 'medpacx1' in bank.bank_summary(d, row, 'Revan')
    assert player['bank_items'] == [dict(resref='medpac')]
    assert bank.bank_withdraw(d, row, 'Revan', '#1')[0]
    assert not d.cluster_store.load_player('Revan')['bank_items']


@pytest.mark.parametrize('amount', [True, 1.0])
@pytest.mark.parametrize('kind', ['item', 'credit', 'locker'])
def test_equal_but_invalid_replacement_during_host_read(world, monkeypatch, amount, kind):
    d, row = world
    player = d._ensure_player('Revan')
    item = dict(resref='medpac', count=1)
    if kind == 'locker':
        item.update(resref='g_i_parts01', metadata=dict(craft_kind='essence', essence_id='keen_edge'))
    player.update(bank_credits=1, bank_items=[item])
    d._save_players(names=['Revan'])
    inventory = deepcopy(d.host.bags)
    initial = d.cluster_store.load_player('Revan')
    original = d.host.state
    attempts = []

    def replace(what):
        attempts.append(what)
        if kind == 'credit':
            player['bank_credits'] = amount
        else:
            item['count'] = amount
        return original(what)

    monkeypatch.setattr(d.host, 'state', replace)
    ok, message = bank.bank_withdraw(d, row, 'Revan', '1' if kind == 'credit' else '#1')
    assert attempts and not ok and 'review' in message.lower()
    assert d.cluster_store.load_player('Revan') == initial
    assert d.host.wallets['Revan'] == 1500 and d.host.bags == inventory
    assert not d.craft_mgr.data['players'].get('revan', {}).get('essences')


@pytest.mark.parametrize('props', [None, 1, [False]])
def test_corrupt_recipe_not_deposited(world, props):
    d, row = world
    item = dict(resref='medpac', name='Forged', craftId='x', stack=1, durability=85,
                customProps=[{}] if props else [], metadata=dict(
                    forge_spec=dict(resref='medpac', craft_id='x', props=props)))
    d.host.bags['Revan'].append(item)
    initial = deepcopy(d.host.bags)
    ok, reason = bank.bank_deposit(d, row, 'Revan', 'x')
    assert not ok and 'backpack' in reason
    assert d.host.bags == initial
    assert not d.players['Revan']['bank_items'] and 'bank_pending' not in d.players['Revan']


@pytest.mark.parametrize('changes', [
    dict(props=[{}]), dict(props=[dict(kind=False)]), dict(props=[dict(kind=' ')]),
    dict(props=[dict(kind='attack_bonus', value=1)] * 7), dict(maker_mark=False),
    dict(name=['invalid']), dict(durability=101), dict(model_var=1001), dict(name='é' * 33),
])
def test_bad_saved_recipe_cannot_open_a_reservation(world, changes):
    d, row = world
    recipe = dict(resref='medpac', craft_id='f1', durability=85)
    recipe.update(changes)
    meta = dict(craft_kind='forged', craft_id='f1', forge_spec=recipe)
    player = d._ensure_player('Revan')
    player['bank_items'] = [dict(resref='medpac', metadata=meta)]
    d._save_players()
    before = d.cluster_store.load_player('Revan')
    with patch.object(d, '_sandbox_op', side_effect=AssertionError) as send:
        ok, message = bank.bank_withdraw(d, row, 'Revan', '#1')
        assert not ok and 'review' in message
        send.assert_not_called()
    assert d.cluster_store.load_player('Revan') == before


def test_no_durability_item_round_trip(world):
    d, row = world
    d.host.bags['Revan'].append(dict(resref='medpac', name='Forged', craftId='f1',
                                     stack=1, durability=255, craftFlags=0))
    assert bank.bank_deposit(d, row, 'Revan', 'f1')[0]
    saved = d.cluster_store.load_player('Revan')
    assert bank_state.readable(saved)
    assert saved['bank_items'][0]['metadata']['forge_spec']['durability'] == 255
    assert bank.bank_withdraw(d, row, 'Revan', '#1')[0]
    assert next(item for item in d.host.bags['Revan'] if item.get('craftId') == 'f1')['durability'] == 255
