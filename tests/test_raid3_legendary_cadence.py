"""RAID-3 Phase 1 tests: LegendaryAction validation, LegendaryCadence scheduler, overlap guard, and raid manager wiring."""
from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kotor_player2 import flashpoint as fp_mod  # noqa: E402
from kotor_player2 import sandbox as sandbox_mod  # noqa: E402


class _FakeHost:
    def __init__(self, clients=()):
        self.ops = []
        self._clients = list(clients)
        self._next_id = 7000

    def state(self, name):
        if name == 'netstatus':
            return {'clients': list(self._clients)}
        return {}

    def cmd(self, line):
        return {'ok': True}

    def sandbox_op(self, op, *args):
        self.ops.append((op, args))
        if op == 'safe_point':
            return {'x': float(args[0]), 'y': float(args[1]), 'z': float(args[2])}
        if op == 'spawn':
            self._next_id += 1
            return {'id': self._next_id, 'maxhp': 30000, 'x': float(args[1]), 'y': float(args[2]), 'z': float(args[3])}
        if op == 'spawn_placeable':
            self._next_id += 1
            return {'id': self._next_id}
        if op == 'tune_npc':
            return {'maxhp': 30000, 'level': 50}
        if op == 'aoe_resolve':
            return {'ok': True, 'hit_count': 0, 'inside_count': 0, 'hit': [], 'inside': [], 'missed': []}
        return {'ok': True}


class _FakeDaemon:
    def __init__(self, zone_id: str, galaxy_mode: str = 'combined', clients=()):
        self.config = types.SimpleNamespace(
            galaxy_mode=galaxy_mode,
            boss_hp_multiplier=1.0,
            enforce_raid_level_gate=True,
        )
        self.zone = sandbox_mod.ZONE_BY_ID[zone_id]
        self.root = ROOT
        self.districts = {'hub_plaza': (10.0, 20.0, 0.0)}
        self.host = _FakeHost(clients=clients)
        self.boss = None
        self.boss_kills = 0
        self.wards_shattered = 0
        self._active_guest_names = {((c.get('guest') or {}).get('name') or c.get('name')) for c in clients}
        self._downed_players = {}
        self.players = {}
        self.messages = []
        self.world_events = []

    def _sandbox_op(self, op, *args):
        return self.host.sandbox_op(op, *args)

    def _safe_point(self, pos, clearance=0.75):
        return (float(pos[0]), float(pos[1]), float(pos[2]))

    def _say(self, text):
        self.messages.append(str(text))

    def broadcast_world_event(self, text, **_facts):
        self.world_events.append(str(text))

    def _ensure_player(self, name, mark_dirty=False, refresh_from_disk=False):
        return self.players.setdefault(name, {'last_level': 50, 'xp_granted': 0, 'alignment': 50})

    def _spawn_hostile_creature(self, templates, pos, *, boss_buff=False, tier='mob', player_count=1, target_level=None):
        tpl = templates[0] if isinstance(templates, (tuple, list)) else str(templates)
        res = self.host.sandbox_op('spawn', tpl, f'{pos[0]:.2f}', f'{pos[1]:.2f}', f'{pos[2]:.2f}', 1, 0)
        return int(res['id']), tpl, 30000

    def _tune_npc_combat_ai(self, cid, tpl, *, tier='mob', hp_override=None, player_count=1, target_level=None):
        return 30000

    def _send_npc_bark(self, *args, **kwargs):
        pass

    def _apply_npc_damage(self, cid, amount):
        self.host.sandbox_op('damage', cid, amount)

    def _grant_xp_and_credits(self, c, xp, credits):
        pass

    def _give_item_to_guest(self, tref, tpl, *, expected_name=None):
        return True

    def _save_players(self):
        pass

    def sync_vault_snapshots(self):
        pass


def _make_clients(count: int):
    return [
        {
            'id': i + 1,
            'name': f'Hero{i + 1}',
            'guest': {
                'id': 100 + i,
                'name': f'Hero{i + 1}',
                'level': 50,
                'hp': 400,
                'position': [10.0 + i * 1.5, 20.0, 0.0],
            },
        }
        for i in range(count)
    ]


def test_legendary_action_and_push_distance_validation():
    ok = fp_mod.LegendaryAction(
        name='Swat Away',
        cost=2,
        shape='cone',
        radius=6.0,
        arc_deg=90.0,
        effect_kind='push',
        push_m=4.5,
        key='swat',
    )
    assert ok.cost == 2
    assert ok.push_m == 4.5
    assert fp_mod.validate_push_distance(10.0) == 10.0

    # Negative checks for cost, shape, effect, ring bounds, and push distance bounds.
    for bad_cost in (0, 4, -1, True):
        with pytest.raises(ValueError):
            fp_mod.LegendaryAction(name='Bad', cost=bad_cost, shape='circle')

    with pytest.raises(ValueError):
        fp_mod.LegendaryAction(name='Bad', cost=1, shape='triangle')
    with pytest.raises(ValueError):
        fp_mod.LegendaryAction(name='Bad', cost=1, shape='circle', effect_kind='disintegrate')
    with pytest.raises(ValueError):
        fp_mod.LegendaryAction(name='Bad', cost=2, shape='ring', radius=4.0, inner_radius=4.5)

    for bad_push in (0.0, -0.5, 10.01, float('nan'), float('inf'), True):
        with pytest.raises(ValueError):
            fp_mod.validate_push_distance(bad_push)
        with pytest.raises(ValueError):
            fp_mod.LegendaryAction(name='BadPush', cost=2, shape='cone', radius=6.0, effect_kind='push', push_m=bad_push)


def test_telegraph_engine_push_bounds_and_wire_payload():
    d = _FakeDaemon('tat_m18aa', 'combined')
    tg = fp_mod.RaidTelegraphEngine(d)

    # Rejected push distance must raise BEFORE mutating active or sending _sandbox_op.
    for bad in (0.0, -2.0, 10.5, float('nan'), float('inf')):
        with pytest.raises(ValueError):
            tg.spawn('bad_push', 'cone', (1.0, 2.0, 0.0), 6.0, effect_kind='push', push_m=bad, now=10.0)
    assert tg.active == {}
    assert d.host.ops == []

    # Valid push passes trailing distance at tick(), while existing damage/heal keep exact 10-arg wire format.
    tg.spawn('ok_dmg', 'circle', (1.0, 2.0, 0.0), 3.0, effect_kind='damage', amount=200, dur_ms=1000, now=10.0)
    tg.spawn('ok_push', 'cone', (1.0, 2.0, 0.0), 6.0, arc_deg=90.0, effect_kind='push', amount=150, push_m=4.5, dur_ms=1000, cost=2, now=10.0)
    assert tg.has_heavy_telegraph(10.5) is True
    assert tg.has_heavy_telegraph(11.0) is False

    tg.tick(11.1, [])
    aoe_calls = [args for op, args in d.host.ops if op == 'aoe_resolve']
    assert len(aoe_calls) == 2
    assert len(aoe_calls[0]) == 10 and aoe_calls[0][8] == 'damage'
    assert len(aoe_calls[1]) == 11 and aoe_calls[1][8] == 'push' and aoe_calls[1][10] == '4.50'


def test_telegraph_engine_sends_a_shocked_actions_seconds():
    # COND-1 (#190): shocked sends its seconds as one trailing argument, like push; without them the engine's
    # 6 s default applies and the payload keeps the 10-argument form.
    d = _FakeDaemon('tat_m18aa', 'combined')
    tg = fp_mod.RaidTelegraphEngine(d)
    tg.spawn('zap', 'cone', (1.0, 2.0, 0.0), 8.0, arc_deg=30.0, effect_kind='shocked', shocked_sec=6.0, dur_ms=1000,
             cost=2, now=10.0)
    tg.spawn('zap_default', 'cone', (1.0, 2.0, 0.0), 8.0, arc_deg=30.0, effect_kind='shocked', dur_ms=1000, now=10.0)
    tg.tick(11.1, [])
    aoe_calls = [args for op, args in d.host.ops if op == 'aoe_resolve']
    assert len(aoe_calls) == 2
    assert len(aoe_calls[0]) == 11 and aoe_calls[0][8] == 'shocked' and aoe_calls[0][10] == '6.0'
    assert len(aoe_calls[1]) == 10 and aoe_calls[1][8] == 'shocked'
    rev = {a.key: a for a in fp_mod.REVAN_APEX_SW5E_LEGENDARY}
    assert rev['rev_lightning'].effect_kind == 'shocked' and rev['rev_lightning'].shocked_sec == 6.0


def test_cadence_group_scaling_no_starvation_and_pool_invariants():
    # 0 engaged players -> no-op and does not anchor cycle.
    acts = (
        fp_mod.LegendaryAction(name='Alpha', cost=1, shape='circle', radius=3.0, key='a'),
        fp_mod.LegendaryAction(name='Beta', cost=2, shape='cone', radius=6.0, key='b'),
        fp_mod.LegendaryAction(name='Gamma', cost=3, shape='ring', radius=10.0, inner_radius=3.0, key='g'),
    )
    cad0 = fp_mod.LegendaryCadence(acts)
    assert cad0.tick(10.0, 0) is None
    assert cad0._cycle_start is None
    assert cad0.points == 3

    # 1 player across 3 full cycles -> exactly 1 action per 9s cycle.
    solo_hits = []
    for i in range(54):  # 0.0s .. 26.5s
        t = i * 0.5
        a = cad0.tick(t, 1)
        if a is not None:
            solo_hits.append((t, a.key, a.cost, cad0.points))
    assert solo_hits == [
        (0.0, 'a', 1, 2),
        (9.0, 'b', 2, 1),
        (18.0, 'g', 3, 0),
    ]

    # 2 players on cheap actions -> 2 opportunities per cycle (0.0s & 4.5s), <= 3 points spent/cycle.
    cheap = (fp_mod.LegendaryAction(name='Strike', cost=1, shape='circle', radius=3.0, key='strike'),)
    cad2 = fp_mod.LegendaryCadence(cheap)
    duo_times = []
    for i in range(36):
        t = i * 0.5
        if cad2.tick(t, 2) is not None:
            duo_times.append((t, cad2.points))
    assert duo_times == [(0.0, 2), (4.5, 1), (9.0, 2), (13.5, 1)]

    # 4 players on Elder-Krayt-shaped [1, 2, 2] list -> zero starvation of either cost-2 action & pool never < 0.
    krayt_like = (
        fp_mod.LegendaryAction(name='Tail', cost=1, shape='circle', radius=3.0, key='tail'),
        fp_mod.LegendaryAction(name='Swat', cost=2, shape='cone', radius=6.0, arc_deg=90.0, effect_kind='push', push_m=4.5, key='swat'),
        fp_mod.LegendaryAction(name='Swim', cost=2, shape='ring', radius=4.5, inner_radius=1.8, key='swim'),
    )
    cad4 = fp_mod.LegendaryCadence(krayt_like)
    cycle_spent = {0: 0, 1: 0, 2: 0}
    seen_keys = []
    for i in range(54):  # 3 full 9s cycles (0..26.5s)
        t = i * 0.5
        a = cad4.tick(t, 4)
        assert 0 <= cad4.points <= 3
        if a is not None:
            seen_keys.append(a.key)
            cyc = int(t // 9.0)
            cycle_spent[cyc] += a.cost
    assert all(v <= 3 for v in cycle_spent.values())
    assert 'tail' in seen_keys and 'swat' in seen_keys and 'swim' in seen_keys


def test_cross_cycle_overlap_guard_blocks_heavy_until_previous_resolves():
    # Cycle 0 fires cost-3 heavy at t=6.0s (dur=3600ms -> resolves at 9.6s).
    # At Cycle 1 start t=9.0s (pool refills to 3), heavy telegraph is still live until 9.6s!
    d = _FakeDaemon('raid_star_forge', 'combined')
    tg = fp_mod.RaidTelegraphEngine(d)
    heavy_only = (
        fp_mod.LegendaryAction(name='Heavy Ring', cost=3, shape='ring', radius=12.0, inner_radius=4.0, dur_ms=3600, key='hring'),
    )
    cad = fp_mod.LegendaryCadence(heavy_only, telegraphs=tg)
    # Force heavy start at t=6.0s
    tg.spawn('late_heavy', 'ring', (0.0, 0.0, 0.0), 12.0, inner_radius=4.0, dur_ms=3600, cost=3, now=6.0)
    cad._cycle_start = 0.0
    cad._cycle_idx = 0
    cad.points = 0

    # At cycle boundary t=9.0s, pool refills to 3, but heavy is live until 9.6s -> must NOT start!
    assert cad.tick(9.0, 4) is None
    assert cad.points == 3
    assert cad.tick(9.5, 4) is None
    assert cad.points == 3

    # Once t=9.6s arrives (even before tg.tick pops late_heavy), heavy action starts cleanly in slot 0!
    act = cad.tick(9.6, 4)
    assert act is not None and act.key == 'hring'
    assert cad.points == 0

    # Log format includes cost and remaining points.
    assert 'cost 3, 0/3 pts left' in cad.format_log('Darth Malak', act)


def test_all_four_raid_managers_wire_cadence_preserve_soak_and_force_ward():
    # 1. StarForgeRaidEncounterManager: Lv50 vs Lv20 soak flags, Force Ward stays True, wipe resets cadence.
    clients4 = _make_clients(4)
    d_sf = _FakeDaemon('raid_star_forge', 'combined', clients=clients4)
    sf = fp_mod.StarForgeRaidEncounterManager(d_sf)
    sf._start_stage3()
    assert d_sf.boss['ward_active'] is True
    by_id = {
        int(sf.boss_id): {'dead': False, 'hp': 30000, 'maxhp': 30000, 'position': (17.2, 20.0, 0.0)},
    }
    d_sf.messages.clear()
    # First tick anchors initial_delay=5.0 at t=100.0 -> no cast yet; advancing across 105..114 fires full cycle.
    sf.tick(by_id, clients4, 100.0)
    assert sf.cadence.points == 3
    sf.tick(by_id, clients4, 105.0)
    sf.tick(by_id, clients4, 108.0)
    sf.tick(by_id, clients4, 111.0)
    # 4 players -> nova (cost 1) at 105.0, cleave (cost 2) at 108.0 -> pool spent cleanly, logs carry cost & pts left.
    assert d_sf.boss['ward_active'] is True
    assert any('cost 1, 2/3 pts left' in m for m in d_sf.messages)
    assert any('cost 2, 0/3 pts left' in m for m in d_sf.messages)
    # Next cycle at 114.0 fires surge (cost 3) preserving min_soak=2, strict_multiplayer=True!
    sf.tick(by_id, clients4, 114.0)
    surge_soak = next(rec for rec in sf.telegraphs.active.values() if rec['shape'] == 'soak')
    assert surge_soak['min_soak'] == 2 and surge_soak['strict_multiplayer'] is True

    # Reset cleanly restores 3/3 cadence points.
    sf.reset_encounter(reason='wipe', now=120.0)
    assert sf.cadence.points == 3

    # Pure K1 Lv20 mode keeps min_soak=1, strict_multiplayer=False.
    d_k1 = _FakeDaemon('raid_star_forge', 'k1', clients=clients4)
    sf_k1 = fp_mod.StarForgeRaidEncounterManager(d_k1)
    sf_k1._start_stage3()
    sf_k1.cadence._cursor = 2  # Start on Surge
    sf_k1.cadence.reset(now=200.0, initial_delay=0.0)
    sf_k1.cadence._cursor = 2
    sf_k1._run_malak_telegraphs((17.0, 20.0, 0.0), [('Hero1', (10.0, 20.0, 0.0))], 200.0)
    soak_k1 = next(rec for rec in sf_k1.telegraphs.active.values() if rec['shape'] == 'soak')
    assert soak_k1['min_soak'] == 1 and soak_k1['strict_multiplayer'] is False

    # 2. RavagerRaidEncounterManager
    d_rav = _FakeDaemon('raid_ravager', 'combined', clients=clients4)
    rav = fp_mod.RavagerRaidEncounterManager(d_rav)
    rav._start_stage3()
    rav_by_id = {int(rav.boss_id): {'dead': False, 'hp': 30000, 'maxhp': 30000, 'position': (17.4, 20.0, 0.0)}}
    rav.tick(rav_by_id, clients4, 100.0)
    rav.tick(rav_by_id, clients4, 104.5)
    assert any('cost 1, 2/3 pts left' in m for m in d_rav.messages)
    rav.tick(rav_by_id, clients4, 113.5)
    nih_soak = next((rec for rec in rav.telegraphs.active.values() if rec['shape'] == 'soak'), None)
    assert nih_soak is not None and nih_soak['min_soak'] == 2 and nih_soak['strict_multiplayer'] is True

    # 3. TrayusCoreRaidEncounterManager (Stage 2 Sion + Stage 3 Traya)
    d_tr = _FakeDaemon('raid_trayus', 'combined', clients=clients4)
    tr = fp_mod.TrayusCoreRaidEncounterManager(d_tr)
    tr._start_stage2()
    tr_by_id = {int(tr.stage2_overseer_id): {'dead': False, 'hp': 22000, 'maxhp': 22000, 'position': (17.0, 20.0, 0.0)}}
    tr.tick(tr_by_id, clients4, 100.0)
    tr.tick(tr_by_id, clients4, 104.5)
    assert any('Darth Sion slams PAIN CLEAVE' in m and 'cost 2, 1/3 pts left' in m for m in d_tr.messages)
    tr._start_stage3()
    traya_by_id = {int(tr.boss_id): {'dead': False, 'hp': 30000, 'maxhp': 30000, 'position': (17.4, 20.0, 0.0)}}
    tr.tick(traya_by_id, clients4, 200.0)
    tr.tick(traya_by_id, clients4, 204.0)
    assert any('TELEKINETIC SABER STORM' in m and 'cost 1, 2/3 pts left' in m for m in d_tr.messages)

    # 4. RevanApexRaidEncounterManager (Twin Revans d_dead predicate + Revan Reborn)
    d_rev = _FakeDaemon('raid_revan', 'combined', clients=clients4)
    rev = fp_mod.RevanApexRaidEncounterManager(d_rev)
    rev.stage = 3
    rev.twin_active = True
    rev.dark_revan_id = 8101
    rev.light_revan_id = 8102
    rev.twin_cadence.reset(now=300.0, initial_delay=0.0)
    twin_by_id = {
        8101: {'dead': True, 'hp': 0, 'maxhp': 30000, 'position': (10.0, 20.0, 0.0)},
        8102: {'dead': False, 'hp': 20000, 'maxhp': 30000, 'position': (4.0, 20.0, 0.0)},
    }
    rev.tick(twin_by_id, clients4, 300.0)
    # Dark Revan is dead -> predicate skips twin_dark (1) and casts twin_light (3) directly!
    assert any('BLINDING LIGHT SURGE!' in m and 'cost 3, 0/3 pts left' in m for m in d_rev.messages)

    rev._trigger_convergence_reborn({}, {})
    reb_by_id = {int(rev.boss_id): {'dead': False, 'hp': 30000, 'maxhp': 30000, 'position': (10.0, 20.0, 0.0)}}
    rev.tick(reb_by_id, clients4, 400.0)
    rev.tick(reb_by_id, clients4, 403.5)
    assert any('REVAN FORCE STORM' in m and 'cost 1, 2/3 pts left' in m for m in d_rev.messages)


def test_phase2_declarative_action_tables_match_spec():
    krayt = fp_mod.WORLD_BOSS_LEGENDARY['tat_m18aa']
    assert [a.name for a in krayt] == ['Tail Attack', 'Swat Away', 'Sand Swimmer']
    assert [a.cost for a in krayt] == [1, 2, 2]
    assert krayt[1].shape == 'cone' and krayt[1].arc_deg == 90.0 and krayt[1].radius == 6.0
    assert krayt[1].effect_kind == 'push' and krayt[1].push_m == 4.5
    assert krayt[2].shape == 'ring' and krayt[2].radius == 4.5 and krayt[2].teleport_after is True

    rev = fp_mod.REVAN_APEX_SW5E_LEGENDARY
    assert [a.name for a in rev] == ['Attack', 'Dark Lightning', 'Teleport']
    assert [a.cost for a in rev] == [1, 2, 2]
    assert rev[0].shape == 'circle' and rev[0].radius == 2.0
    assert rev[1].shape == 'cone' and rev[1].arc_deg == 30.0 and rev[1].effect_kind == 'shocked' and rev[1].shocked_sec == 6.0
    assert rev[2].teleport_after is True

    assert len(fp_mod.DEFAULT_WORLD_BOSS_LEGENDARY) >= 3
    assert len(fp_mod.HOLODECK_LEGENDARY_ACTIONS) >= 3
