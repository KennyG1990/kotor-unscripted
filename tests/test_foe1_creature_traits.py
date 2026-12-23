"""Unit tests for FOE-1 KotOR-native creature trait packages & World Director wiring."""
from __future__ import annotations

import base64
import json
from types import SimpleNamespace

from kotor_player2 import mmo_director
from kotor_player2.world_director import catalog, creature_traits
from kotor_player2.world_director.combat_loop import CombatLoopMixin
from kotor_player2.world_director.spawning import SpawningMixin


class _DummyDirector(SpawningMixin, CombatLoopMixin):
    _MELEE_FEATS = '-'
    _RANGED_FEATS = '-'
    _FORCE_ADEPT_SPELLS = '-'
    _FORCE_BOSS_SPELLS = '-'

    def __init__(self, *, galaxy_mode: str = 'combined', zone_id: str = 'tar_m03aa',
                 enemy_damage_multiplier: float = 1.0, boss_damage_multiplier: float = 1.0):
        self.config = SimpleNamespace(
            galaxy_mode=galaxy_mode,
            enemy_hp_multiplier=1.0,
            boss_hp_multiplier=1.0,
            enemy_damage_multiplier=enemy_damage_multiplier,
            boss_damage_multiplier=boss_damage_multiplier,
            enemy_scaling_per_player=0.0,
            camp_respawn_sec=60.0,
            patrol_respawn_sec=60.0,
        )
        self.zone = SimpleNamespace(zone_id=zone_id, kind='wild')
        self.districts = {}
        self.ops: list[tuple] = []
        self._next_id = 100
        self.camps = []
        self.patrols = []
        self.boss = None
        self.relic_rift = None
        self.trials = {}
        self.hidden_spawns = {}
        self.dq_spawns = {}
        self.zone_consignment_vendor = None
        self.zone_player_vendors = {}
        self.zone_conquest_beacon = None
        self.zone_garrison = None
        self.leader_id = None
        self.player_id = None
        self.flashpoint = None
        self._downed_players = {}
        self._medbay_grace_until = {}
        self._synced_sanctuary = {}
        self.last_combat_at = 0.0
        self.boss_spawned_at = 0.0
        self._boss_next_cycle_at = 0.0
        self.respawn_boss_at = None
        self.announced_zones = {}

    def _sandbox_op(self, op, *args):
        self.ops.append((op, *args))
        if op == 'spawn':
            cid = self._next_id
            self._next_id += 1
            return {'id': cid, 'maxhp': 120, 'x': 0.0, 'y': 0.0}
        if op == 'tune_npc':
            return {'maxhp': 150}
        if op == 'npc_trait':
            return {'ok': True}
        return {}

    # Stubs for unrelated subsystems invoked inside _update_combat_and_spawns.
    def _sync_guest_party_and_pvp(self, clients, now):
        return None

    def _poll_hostile_combat_barks(self, by_id, clients, now):
        return None

    def _zone_is_safe(self):
        return False

    def _respawn_due_camps(self, now, *, living_guests=()):
        return None

    def _respawn_due_patrols(self, now, *, living_guests=()):
        return None

    def _tick_patrols(self, now, by_id):
        return None

    def _maintain_ambient_and_hq_npcs(self, now, by_id):
        return None

    def _tick_hub_guides(self, now, clients):
        return None

    def _tick_leads(self, now, clients):
        return None

    def _tick_world_cues(self, now, clients):
        return None

    def _poll_force_combos(self, living_guests, by_id, now, *, guest_actions=None):
        return None

    def _tick_relic_rift(self, now, clients, by_id):
        return None

    def _tick_boss_monitoring(self, *args, **kwargs):
        return None

    def _poll_dynamic_world_events(self, *args, **kwargs):
        return None


def _decode_trait_b64(b64_str: str) -> dict:
    return json.loads(base64.b64decode(b64_str).decode('utf-8'))


def test_creature_traits_exported_and_catalog_aligned():
    expected_tokens = {'teren', 'g_rakghoul02', 'hulking', 'rakghoul', 'tukata', 'kath', 'gizka', 'mynock'}
    assert expected_tokens.issubset(set(creature_traits.CREATURE_TRAITS))
    assert mmo_director.CREATURE_TRAITS is creature_traits.CREATURE_TRAITS
    assert catalog.CREATURE_TRAITS is creature_traits.CREATURE_TRAITS

    # Boss zones stay Rancors until cross-module K1 Korriban wyrm archive loading exists (#182).
    assert 'Rancor' in catalog.BOSS_BY_ZONE['tar_m05aa'][0]
    assert catalog.BOSS_BY_ZONE['tar_m05aa'][1] == 'g_rancor01'
    assert 'Rancor' in catalog.BOSS_BY_ZONE['kas_m24aa'][0]
    assert catalog.BOSS_BY_ZONE['kas_m24aa'][1] == 'g_rancor01'
    assert len(catalog.DEFAULT_CAMPS) > 0


def test_token_precedence_and_dc_scaling():
    # Hulking Rakghoul token matches before generic 'rakghoul' (DC 13 vs 12).
    hulking = creature_traits.build_creature_trait_payload('g_rakghoul02', target_level=None)
    assert hulking is not None
    assert hulking['claws'][0]['value'] == 13
    assert hulking['claws'][0]['param'] == 'con'

    base_rak = creature_traits.build_creature_trait_payload('c_rakghoul', target_level=None)
    assert base_rak is not None
    assert base_rak['claws'][0]['value'] == 12
    assert base_rak['claws'][0]['param'] == 'con'

    # SW5e DC is a floor; scaling at higher target_level follows 10 + lvl/2 + Con mod, capped at 40.
    assert creature_traits.compute_trait_dc(15, target_level=1, con_mod=4) == 15
    assert creature_traits.compute_trait_dc(12, target_level=20, con_mod=2) == 22
    assert creature_traits.compute_trait_dc(15, target_level=50, con_mod=6) == 40
    # Unspecified target_level falls back to the SW5e floor.
    assert creature_traits.compute_trait_dc(13, target_level=0, con_mod=3) == 13


def test_mynock_and_teren_slot_caps_and_non_stacking():
    mynock = creature_traits.build_creature_trait_payload('c_mynock01', target_level=None)
    assert mynock is not None
    assert len(mynock['hide']) == 6
    assert len(mynock['claws']) == 2
    assert all(p['kind'] != 'damage_immunity_pct' for p in mynock['claws'])
    assert mynock['pack_tactics'] is True
    assert mynock['no_heal'] is True
    assert mynock['half_damage_when_bloodied'] is True

    teren = creature_traits.build_creature_trait_payload('kor34_terenwyrm', target_level=20)
    assert teren is not None
    assert len(teren['hide']) == 6
    assert teren['claws'][0]['value'] == 24  # 10 + 10 + 4


def test_spawn_applies_npc_trait_after_tune_and_bloodied_halves_once():
    director = _DummyDirector(galaxy_mode='k1', enemy_damage_multiplier=1.6)
    res = director._spawn_hostile_creature('c_gizka', (1.0, 2.0, 0.0), target_level=None)
    assert res is not None
    cid, tpl, _ = res
    assert tpl == 'c_gizka'

    op_names = [call[0] for call in director.ops]
    assert op_names == ['spawn', 'tune_npc', 'npc_trait']
    trait_call = director.ops[2]
    assert trait_call[1] == cid
    payload = _decode_trait_b64(trait_call[2])
    assert payload['no_heal'] is True
    assert payload['half_damage_when_bloodied'] is True
    assert [p['subtype'] for p in payload['hide']] == ['mind_affecting', 'fear', 'paralysis', 'stun']

    # Non-bloodied (>= 50% HP) must not emit extra tune_npc.
    director.ops.clear()
    director._tick_bloodied_traits({cid: {'id': cid, 'hp': 60, 'maxhp': 120, 'dead': False}})
    assert director.ops == []

    # Below 50% HP halves base_dmg_mult (1.6 -> 0.800) ONCE.
    director._tick_bloodied_traits({cid: {'id': cid, 'hp': 59, 'maxhp': 120, 'dead': False}})
    assert len(director.ops) == 1
    assert director.ops[0][0] == 'tune_npc'
    assert director.ops[0][1] == cid
    assert director.ops[0][-1] == '0.800'

    # Subsequent ticks while still bloodied never re-halve.
    director.ops.clear()
    director._tick_bloodied_traits({cid: {'id': cid, 'hp': 20, 'maxhp': 120, 'dead': False}})
    assert director.ops == []

    # Dead / missing creatures are pruned from tracking.
    director._tick_bloodied_traits({cid: {'id': cid, 'hp': 0, 'maxhp': 120, 'dead': True}})
    assert cid not in director._bloodied_tracked


def test_bloodied_respects_floor_and_full_update_loop():
    director = _DummyDirector(galaxy_mode='k1', enemy_damage_multiplier=0.30)
    res = director._spawn_hostile_creature('c_mynock', (0.0, 0.0, 0.0))
    assert res is not None
    cid, _, _ = res
    director.ops.clear()
    dump = {'nearby': [{'id': cid, 'type': 'creature', 'hp': 40, 'maxhp': 100, 'dead': False}]}
    director._update_combat_and_spawns({'clients': []}, dump, 1.0)
    assert director.ops == [('tune_npc', cid, '-', '-', '-', '-', '-', '-', '0.250')]

    # Empty nearby dump (e.g. world_init or leader transition) preserves tracking with zero RPCs.
    director.ops.clear()
    director._update_combat_and_spawns({'clients': []}, {'nearby': []}, 2.0)
    assert cid in director._bloodied_tracked
    assert director.ops == []


def test_bloodied_survives_out_of_range_and_polls_after_threshold():
    director = _DummyDirector(galaxy_mode='k1', enemy_damage_multiplier=1.0)
    res = director._spawn_hostile_creature('c_gizka', (0.0, 0.0, 0.0))
    assert res is not None
    cid, _, _ = res
    other = cid + 999

    # Missing from non-empty nearby stays tracked for 29 ticks with zero npc_status RPCs.
    director.ops.clear()
    for _ in range(29):
        director._tick_bloodied_traits({other: {'id': other, 'hp': 100, 'maxhp': 100, 'dead': False}})
    assert cid in director._bloodied_tracked
    assert director.ops == []

    # Tick 30 probes npc_status: if alive & bloodied, preserves tracking and halves damageMultiplier.
    def _alive_bloodied(op, *args):
        director.ops.append((op, *args))
        if op == 'npc_status':
            return {'ok': True, 'id': int(args[0]), 'hp': 30, 'maxhp': 100, 'dead': False}
        return {}

    director._sandbox_op = _alive_bloodied
    director._tick_bloodied_traits({other: {'id': other, 'hp': 100, 'maxhp': 100, 'dead': False}})
    assert cid in director._bloodied_tracked
    assert ('npc_status', cid) in director.ops
    assert ('tune_npc', cid, '-', '-', '-', '-', '-', '-', '0.500') in director.ops
    assert director._bloodied_tracked[cid]['bloodied'] is True

    # If tick 30 npc_status raises RuntimeError or reports dead, cid is pruned cleanly.
    def _missing_status(op, *args):
        director.ops.append((op, *args))
        if op == 'npc_status':
            raise RuntimeError('no such creature')
        return {}

    director._sandbox_op = _missing_status
    director.ops.clear()
    for _ in range(30):
        director._tick_bloodied_traits({other: {'id': other, 'hp': 100, 'maxhp': 100, 'dead': False}})
    assert cid not in director._bloodied_tracked


def test_raid_boss_multiplier_and_combined_zone_dc_scaling():
    director = _DummyDirector(
        galaxy_mode='combined',
        zone_id='korr_m33aa',
        enemy_damage_multiplier=1.2,
        boss_damage_multiplier=2.4,
    )
    res = director._spawn_hostile_creature('c_gizka', (0.0, 0.0, 0.0), tier='raid_boss')
    assert res is not None
    cid, _, _ = res
    assert director._bloodied_tracked[cid]['base_dmg_mult'] == 2.4

    rak = director._spawn_hostile_creature('c_rakghoul', (0.0, 0.0, 0.0))
    assert rak is not None
    trait_call = [call for call in director.ops if call[0] == 'npc_trait'][-1]
    payload = _decode_trait_b64(trait_call[2])
    expected_lvl = director._effective_zone_target_level(None)
    assert expected_lvl is not None and expected_lvl > 1
    assert payload['claws'][0]['value'] == creature_traits.compute_trait_dc(12, target_level=expected_lvl, con_mod=2)
