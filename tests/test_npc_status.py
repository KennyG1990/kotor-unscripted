"""Status projection never needs an engine, world, or player store."""
from copy import deepcopy
from types import SimpleNamespace

from kotor_player2.sandbox_cluster import SandboxClusterCoordinator


def collect(daemon, *, net=None, nearby=(), last=()):
    coordinator = object.__new__(SandboxClusterCoordinator)
    shard = dict(daemon=daemon, last_clients=last)
    return coordinator._collect_shard_npcs('tar_m02aa', shard, net=net, dstate=dict(nearby=nearby))


def test_excludes_guests_from_every_source_and_ignores_invalid_objects():
    daemon = SimpleNamespace(boss=dict(id=12), camps=[dict(mobs={'12': {}})], patrols=[dict(mob_id=12)])
    clients = [dict(guest=dict(id=12)), dict(guest=None)]
    nearby = [dict(id=0), dict(id=-1), dict(id='?'), dict(id=12), dict(id=9, type='Door')]
    net = dict(clients=clients, legends=[dict(id='12')])
    assert collect(daemon, net=net, nearby=nearby) == []
    assert collect(daemon, last=clients, nearby=nearby) == []


def test_sources_merge_by_id_and_positions_do_not_alias_inputs():
    nearby = [dict(id=20, type='Creature', name='Scout', hp=7, maxhp=9, pos=[1, 2, 3]),
              dict(id=9, name='Guard', hp=8, tag='guard'), dict(id=2, tag='trader', dead=True)]
    net = dict(legends=[dict(id=2, name='Trader', tpl='vendor')])
    daemon = SimpleNamespace(
        boss=dict(id=9, name='Chief', maxhp=200, anchor=[0, 4, 3]),
        camps=[dict(name='East', mobs={'20': dict(tpl='camp_scout', hp=6), '5': None}, anchor=[4, 5, 6])],
        patrols=[dict(mob_id=20, name='Lead'), dict(mob_id=None)],
    )
    original = deepcopy((nearby, net, daemon))
    rows = collect(daemon, net=net, nearby=nearby)
    assert [row['id'] for row in rows] == [2, 5, 9, 20]
    assert rows[0]['dead'] and rows[0]['role'] == 'Hub Legend' and rows[0]['tag'] == 'trader'
    assert rows[1]['name'] == 'East' and rows[1]['role'] == 'Camp: East'
    assert rows[2]['name'] == 'Chief' and rows[2]['role'] == 'World Boss'
    assert rows[2]['hp'] == 8 and rows[2]['maxhp'] == 200
    assert rows[3] == dict(id=20, name='Lead', tag='', tpl='camp_scout', role='Patrol',
                           hp=6, maxhp=9, dead=False, pos=[1, 2, 3])
    for row in rows:
        row['pos'][0] = 99
    assert (nearby, net, daemon) == original


def test_minimal_area_has_no_required_optional_collections():
    daemon = SimpleNamespace(boss=None)
    assert collect(daemon) == []
    assert collect(daemon, nearby=[dict(id='17')]) == [
        dict(id=17, name='NPC #17', tag='', tpl='', role='Creature', hp=0, maxhp=0,
             dead=False, pos=[0.0, 0.0, 0.0])]
