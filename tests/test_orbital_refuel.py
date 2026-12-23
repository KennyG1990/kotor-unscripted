"""Automatic refuel commits the player's escrow and the rig cycles together."""
import sqlite3

import pytest

import test_ship_fleet_and_crew as fixtures
from kotor_player2 import network_access
from kotor_player2.crafting_storage import CraftingConflict
from kotor_player2.mmo_server import admission


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(network_access, 'detect_lan_ipv4', lambda: '127.0.0.1')
    _, daemon = fixtures.ShipFleetAndCrewTests()._make_daemon(tmp_path, zone_id='danm14aa')
    try:
        seed(daemon)
        yield daemon
    finally:
        daemon.cluster_store.close()


def seed(d, count=1, balance=5000, owner='Capt'):
    p = d._ensure_player(owner, mark_dirty=True)
    p.update(unlocked_ships=['ship_leviathan_cmd'], ship_staging={'ship_leviathan_cmd': 'danm13'},
             ship_fuel_escrow=balance, ship_crew={'engineer': {'rank': 1, 'paused': False}})
    d._save_players(names=[owner])
    m = d.craft_mgr
    with m.lock:
        m._load_unlocked()
        rigs = m.data['harvesters']
        rigs[:] = [h for h in rigs if h['owner'] != owner]
        for _ in range(count):
            rigs.append(dict(harvester_id=m._alloc_harvester_id_unlocked(), owner=owner,
                             zone_id='danm14aa', planet='Dantooine', family='ore',
                             fuel_cycles_left=0, last_cycle_at=1000))
        m._save_unlocked()


def state(d, owner='Capt'):
    s = d.cluster_store
    return (s.load_player(owner)['ship_fuel_escrow'],
            [r['fuel_cycles_left'] for r in s.load_crafting()['harvesters'] if r['owner'] == owner])


def tick(d):
    return d.craft_mgr.step_harvesters(d, now_ts=1020)


@pytest.mark.parametrize('failure', ['profile', 'rig', 'after_rig'])
def test_failed_save_then_retry(world, failure, monkeypatch):
    d = world
    s = d.cluster_store
    p = d.players['Capt']
    p['active_faction_quest'] = {'progress': 7}
    before = d._profile_versions.copy()
    write = s.save_crafting_unlocked

    def fail(*args, **kwargs):
        if failure == 'after_rig':
            write(*args, **kwargs)
        if failure == 'rig':
            raise CraftingConflict('stale')
        raise sqlite3.OperationalError('disposable failure')

    with monkeypatch.context() as patch:
        patch.setattr(s, 'save_players_unlocked' if failure == 'profile' else 'save_crafting_unlocked', fail)
        assert tick(d) == []
    assert state(d) == (5000, [0])
    assert d.players['Capt'] is p and p['ship_fuel_escrow'] == 5000
    assert d._profile_versions == before
    assert d.craft_mgr.data['harvesters'][0]['fuel_cycles_left'] == 0
    assert len(tick(d)) == 1 and not tick(d)
    assert state(d) == (4847, [3])
    assert s.load_player('Capt')['active_faction_quest']['progress'] == 7


@pytest.mark.parametrize('balance,remaining,cycles', [(5000, 4694, [3, 3]), (153, 0, [3, 0]), (152, 152, [0, 0])])
def test_multiple_rigs_share_one_balance(world, balance, remaining, cycles):
    seed(world, 2, balance)
    tick(world)
    assert state(world) == (remaining, cycles)
    assert world.players['Capt']['ship_fuel_escrow'] == remaining


@pytest.mark.parametrize('condition', ['held', 'paused', 'wrong_planet', 'unowned'])
def test_ordinary_eligibility_and_held_character(world, condition):
    d = world
    p = d.players['Capt']
    if condition == 'held':
        d._held_profiles.add(admission.folded('Capt'))
    elif condition == 'paused':
        p['ship_crew']['engineer']['paused'] = True
    elif condition == 'wrong_planet':
        p['ship_staging']['ship_leviathan_cmd'] = 'tar_m02aa'
    else:
        p['unlocked_ships'] = []
    assert all('ORBITAL ENGINEER' not in line for line in tick(d))
    assert state(d) == (5000, [0])


def test_other_owner_can_still_refuel(world):
    seed(world, owner='Second')
    world._held_profiles.add(admission.folded('Capt'))
    assert len(tick(world)) == 1
    assert state(world) == (5000, [0])
    assert state(world, 'Second') == (4847, [3])


def test_late_profile_change_keeps_external_save(world, monkeypatch):
    d = world
    s = d.cluster_store
    from kotor_player2 import mmo_ship_fleet as fleet
    original = fleet.orbital_refuel_cost

    def change(*args):
        cost = original(*args)
        record = s.load_player('Capt')
        record['ship_fuel_escrow'] = 900
        s.save_players({'Capt': record})
        return cost

    monkeypatch.setattr(fleet, 'orbital_refuel_cost', change)
    assert tick(d) == []
    assert state(d) == (900, [0])
    assert admission.held(d, 'Capt')


def test_plain_shared_lock_does_not_reenter(tmp_path):
    import subprocess
    import sys

    script = """
import sys, threading
sys.path.insert(0, 'tests')
import test_orbital_refuel as refuel
from pathlib import Path
refuel.network_access.detect_lan_ipv4 = lambda: '127.0.0.1'
_, d = refuel.fixtures.ShipFleetAndCrewTests()._make_daemon(Path(sys.argv[1]), zone_id='danm14aa')
refuel.seed(d)
d.craft_mgr.lock = d.shared_players_lock = d.cluster_store.lock = threading.Lock()
assert len(refuel.tick(d)) == 1
assert refuel.state(d) == (4847, [3])
d.cluster_store.close()
"""
    subprocess.run([sys.executable, '-c', script, str(tmp_path)], timeout=25, check=True)


def test_only_escrow_changes_and_next_area_can_refresh(world):
    d = world
    before = d.cluster_store.load_player('Capt')
    assert len(tick(d)) == 1
    saved = d.cluster_store.load_player('Capt')
    assert saved == dict(before, ship_fuel_escrow=4847)
    saved['ship_fuel_escrow'] = 600
    d.cluster_store.save_players({'Capt': saved})
    with d.craft_mgr.lock:
        d.craft_mgr._load_unlocked()
        d.craft_mgr.data['harvesters'][0]['fuel_cycles_left'] = 0
        d.craft_mgr._save_unlocked()
    assert len(tick(d)) == 1
    assert state(d) == (447, [3])
    assert not admission.held(d, 'Capt')


def test_nested_save_cannot_claim_commit(world):
    with world.cluster_store.transaction():
        assert tick(world) == []
    assert state(world) == (5000, [0])


def test_clashing_delivery_preserved(world, monkeypatch):
    from kotor_player2 import mmo_ship_fleet as fleet
    original = fleet.orbital_refuel_cost
    s = world.cluster_store

    def deliver(*args):
        with s.transaction():
            s.write_locker_unlocked('other', {'repair_kits': 3})
        return original(*args)

    monkeypatch.setattr(fleet, 'orbital_refuel_cost', deliver)
    assert tick(world) == []
    assert state(world) == (5000, [0])
    assert s.load_crafting()['players']['other']['repair_kits'] == 3


def test_read_failure_after_write_failure_keeps_cached_cycles_uncredited(world, monkeypatch):
    d = world
    store = d.cluster_store

    def blocked(*args, **kwargs):
        raise sqlite3.OperationalError('offline')

    def unavailable(*args, **kwargs):
        patch.setattr(store, 'load_crafting_unlocked', blocked)
        blocked()

    with monkeypatch.context() as patch:
        patch.setattr(store, 'save_crafting_unlocked', unavailable)
        assert tick(d) == []
        assert tick(d) == []  # the outage persists through another tick
        assert d.craft_mgr.data['harvesters'][0]['fuel_cycles_left'] == 0
    assert state(d) == (5000, [0])
    assert len(tick(d)) == 1


def test_two_owners_rollback_together(world, monkeypatch):
    seed(world, owner='Second')
    store = world.cluster_store
    save = store.save_players_unlocked

    def refuse(*args, **kwargs):
        assert save(*args, **kwargs) == 2
        raise sqlite3.OperationalError('before second table')

    with monkeypatch.context() as patch:
        patch.setattr(store, 'save_players_unlocked', refuse)
        assert tick(world) == []
    for name in ('Capt', 'Second'):
        assert state(world, name) == (5000, [0])
    assert len(tick(world)) == 2
    for name in ('Capt', 'Second'):
        assert state(world, name) == (4847, [3])
