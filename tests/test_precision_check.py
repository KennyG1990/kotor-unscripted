"""GEARCHECK-1 (#270): the Elder Dxun Zakkeg's Goring Charge, a Precision check answered by Crit Plating."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / 'tests'):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from kotor_player2 import boss_checks as checks_mod  # noqa: E402
from kotor_player2.crafting.catalog import AUGMENT_ESSENCES  # noqa: E402
from kotor_player2.crafting.rules_crystals import check_essence_fit_cap  # noqa: E402
from kotor_player2.world_director import boss_gear_checks as wbc  # noqa: E402
from kotor_player2.world_director.catalog import BOSS_BY_ZONE  # noqa: E402
from test_raid3_legendary_cadence import _FakeDaemon, _FakeHost, _make_clients  # noqa: E402

PLATED = ('Hero1', 'Hero2')


class _PrecisionHost(_FakeHost):
    def __init__(self, clients=()):
        super().__init__(clients)
        self.killed = []

    def sandbox_op(self, op, *args):
        if op == 'aoe_resolve' and 'check:crit' in [str(a) for a in args]:
            self.ops.append((op, args))
            names = [(c.get('guest') or {}).get('name') for c in self._clients]
            return {'ok': True, 'hit': [], 'inside': names, 'protected': [n for n in names if n in PLATED],
                    'unprotected': [n for n in names if n not in PLATED], 'uncrafted': []}
        if op == 'kill':
            self.ops.append((op, args))
            self.killed.append(int(args[0]))
            return {'ok': True, 'dead': True}
        return super().sandbox_op(op, *args)


def _arena(checks_on=True, near=True):
    clients = _make_clients(4)
    d = _FakeDaemon('401dxn', 'combined', clients=clients)
    d.host = _PrecisionHost(clients)
    d.config.boss_gear_checks = checks_on
    boss = dict(name='Elder Dxun Zakkeg', id=900, maxhp=20000, anchor=(0.0, 0.0, 0.0))
    bobj = {'id': 900, 'dead': False, 'hp': 15000, 'maxhp': 20000, 'position': (0.0, 0.0, 0.0)}
    far = 0.0 if near else 60.0
    by_id = {900: bobj}
    for c in clients:
        g = c['guest']
        by_id[g['id']] = {'id': g['id'], 'dead': False, 'position': (far + 2.0, 1.0, 0.0)}
    return d, wbc.WorldBossChecks(d), boss, bobj, clients, by_id


def test_the_precision_check_reads_crit_immunity():
    assert checks_mod.check_effect('precision') == 'check:crit'
    assert checks_mod.BOSS_CHECKS['zakkeg'] == dict(tier=2, checks=('precision', 'stasis'))
    assert BOSS_BY_ZONE['401dxn'][0] == 'Elder Dxun Zakkeg'
    assert set(wbc.WORLD_BOSS_CHECKS) <= {v[0] for v in BOSS_BY_ZONE.values()}


def test_crit_plating_is_a_bound_armour_ward():
    spec = AUGMENT_ESSENCES['crit_plating']
    assert spec['prop'] == {'kind': 'immunity', 'subtype': 'critical_hit'}
    assert spec['families'] == ('armor',)
    assert spec['ward'] and spec['bind_on_pickup']
    ok, err, add = check_essence_fit_cap([], 'crit_plating', frame_key='armor')
    assert ok, err
    assert not check_essence_fit_cap([], 'crit_plating', frame_key='robe')[0]
    assert 'crit_plating' in checks_mod.wards_dropped_by(10)


def test_the_goring_charge_waits_for_the_fight_then_kills_the_unplated():
    d, wb, boss, bobj, clients, by_id = _arena()
    bobj['hp'] = 20000                                   # untouched: no fight yet
    assert not wb.tick(boss, bobj, clients, by_id, 100.0)
    assert not any('crit plating' in m for m in d.messages)
    bobj['hp'] = 15000                                   # the fight starts
    assert not wb.tick(boss, bobj, clients, by_id, 101.0)
    assert any('only crit plating holds' in m for m in d.messages)
    assert not wb.tick(boss, bobj, clients, by_id, 120.0)
    assert wb.tick(boss, bobj, clients, by_id, 121.5)    # 20 s into the fight
    warn = [m for m in d.messages if 'lowers its horns' in m]
    assert warn
    wb.tick(boss, bobj, clients, by_id, 125.0)           # 3 s later it lands
    assert sorted(d.host.killed) == [102, 103]
    assert wb.last_check['killed'] == ['Hero3', 'Hero4']
    said = ' '.join(d.messages)
    assert 'The goring charge finds the gap in Hero3 and Hero4.' in said
    assert 'Hero1 and Hero2 hold firm.' in said
    assert sum('only crit plating holds' in m for m in d.messages) == 1   # named once per boss life


def test_no_charge_when_nobody_is_near():
    d, wb, boss, bobj, clients, by_id = _arena(near=False)
    for t in (100.0, 130.0, 160.0):
        assert not wb.tick(boss, bobj, clients, by_id, t)
    assert d.host.killed == []


def test_no_charge_with_checks_off_or_for_an_unlisted_boss():
    d, wb, boss, bobj, clients, by_id = _arena(checks_on=False)
    for t in (100.0, 130.0, 160.0):
        assert not wb.tick(boss, bobj, clients, by_id, t)
    d2, wb2, boss2, bobj2, clients2, by_id2 = _arena()
    boss2['name'] = 'Sewer Alpha Rancor'
    for t in (100.0, 130.0, 160.0):
        assert not wb2.tick(boss2, bobj2, clients2, by_id2, t)
    assert d.host.killed == [] and d2.host.killed == []


def test_a_new_boss_life_starts_the_timers_and_the_warning_again():
    d, wb, boss, bobj, clients, by_id = _arena()
    wb.tick(boss, bobj, clients, by_id, 100.0)
    wb.reset()                                            # it died
    boss['id'] = 901
    bobj['id'] = 901
    by_id[901] = bobj
    wb.tick(boss, bobj, clients, by_id, 700.0)
    assert sum('only crit plating holds' in m for m in d.messages) == 2
    assert not wb.tick(boss, bobj, clients, by_id, 719.0)
    assert wb.tick(boss, bobj, clients, by_id, 720.5)


def test_every_checked_world_boss_spawns_in_a_zone_with_wild_spawns():
    """Every world boss (especially gear-check bosses) must live in a zone with wild spawns (#273)."""
    from kotor_player2.sandbox import SANDBOX_ZONES as zones   # noqa: E402
    by_zone = {z.zone_id: z for z in zones}
    for zid in BOSS_BY_ZONE:
        spec = by_zone[zid]
        assert not spec.is_safe_zone and spec.kind not in ('hq', 'sanctuary', 'cantina', 'ship'), zid
    by_name = {v[0]: zid for zid, v in BOSS_BY_ZONE.items()}
    for name in wbc.WORLD_BOSS_CHECKS:
        spec = by_zone[by_name[name]]
        assert not spec.is_safe_zone and spec.kind not in ('hq', 'sanctuary', 'cantina', 'ship'), name
