from __future__ import annotations

import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kotor_player2 import flashpoint as fp_mod
from kotor_player2 import sandbox as sandbox_mod
from kotor_player2 import sandbox_server as server_mod


class _FakeHost:
    def __init__(self, clients=()):
        self.ops = []
        self._clients = list(clients)
        self._next_id = 8000
        self.pad_occupancy = {}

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
            return {'id': self._next_id, 'maxhp': 1000, 'x': float(args[1]), 'y': float(args[2]), 'z': float(args[3])}
        if op == 'spawn_placeable':
            self._next_id += 1
            return {'id': self._next_id}
        if op == 'tune_npc':
            return {'maxhp': min(30000, int(args[1])) if str(args[1]).isdigit() else 30000, 'level': 50}
        if op == 'aoe_resolve' and args[0] == 'soak':
            key = (round(float(args[1]), 1), round(float(args[2]), 1))
            if key in self.pad_occupancy:
                cnt = int(self.pad_occupancy[key])
                return {'ok': True, 'inside_count': cnt, 'inside': [f'Hero{i}' for i in range(cnt)], 'missed': []}
            if 'default' in self.pad_occupancy:
                cnt = int(self.pad_occupancy['default'])
                return {'ok': True, 'inside_count': cnt, 'inside': [f'Hero{i}' for i in range(cnt)], 'missed': []}
            return {'ok': True, 'inside_count': 0, 'inside': [], 'missed': []}
        return {'ok': True}


class _EventFakeDaemon:
    grant_revan_echo = server_mod.SandboxServerDaemon.grant_revan_echo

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
        self._dirty_players = set()
        self.players = {}
        self.messages = []
        self.world_events = []
        self.world_event_facts = []
        self.menus = []

    def _sandbox_op(self, op, *args):
        return self.host.sandbox_op(op, *args)

    def _safe_point(self, pos, clearance=0.75):
        return (float(pos[0]), float(pos[1]), float(pos[2]))

    def _say(self, text):
        self.messages.append(str(text))

    def broadcast_world_event(self, text, **facts):
        # GUIDE-4: world news, not a banner; the facts say what and where for the world's cues.
        self.world_events.append(str(text))
        self.world_event_facts.append(dict(facts))

    def _ensure_player(self, name, mark_dirty=False, refresh_from_disk=False):
        return self.players.setdefault(name, {
            'last_level': 50, 'xp_granted': 0, 'alignment': 50, 'affiliations': [], 'reputation': {}, 'revan_echoes': [],
        })

    def send_remote_menu(self, cid, spec, callbacks):
        self.menus.append((cid, spec, callbacks))

    def _spawn_hostile_creature(self, templates, pos, *, boss_buff=False, tier='mob', player_count=1, target_level=None):
        tpl = templates[0] if isinstance(templates, (tuple, list)) else str(templates)
        res = self.host.sandbox_op('spawn', tpl, f'{pos[0]:.2f}', f'{pos[1]:.2f}', f'{pos[2]:.2f}', 1, 0)
        return int(res['id']), tpl, 1000

    def _tune_npc_combat_ai(self, cid, tpl, *, tier='mob', hp_override=None, player_count=1, target_level=None):
        res = self.host.sandbox_op('tune_npc', cid, hp_override or 1000, 1400, tier, '-', '11,28', target_level or 50)
        return int(res['maxhp'])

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


def test_star_forge_normal_clear_vs_hard_mode_crucible_revan():
    clients = [{'id': 1, 'name': 'HeroA', 'guest': {'id': 1, 'name': 'HeroA'}}, {'id': 2, 'name': 'HeroB', 'guest': {'id': 2, 'name': 'HeroB'}}]

    # 1. Normal mode (both tanks light-severed, dark_drains == 0) completes cleanly with ZERO Darth Revan unlock!
    d_norm = _EventFakeDaemon('raid_star_forge', 'combined', clients=clients)
    mgr_n = fp_mod.StarForgeRaidEncounterManager(d_norm)
    mgr_n._start_stage3()
    for tid in list(mgr_n.stasis_tanks):
        assert mgr_n._sever_stasis_tank('HeroA', clients[0], tid, dark_drain=False) is True
    assert mgr_n.dark_drains == 0 and not mgr_n.stasis_tanks
    # Simulate Malak dead
    mgr_n.tick({mgr_n.boss_id: {'dead': True, 'hp': 0, 'maxhp': 30000}}, clients, 100.0)
    assert mgr_n.stage == 4
    assert mgr_n.secret_revan_unlocked is False
    assert mgr_n.revan_altar_id is None
    assert 'star_forge' in d_norm.players['HeroA']['revan_echoes']

    # 2. Hard Mode (1 tank left intact OR dark_drain >= 1) unlocks Crucible Altar + requires Awakening Soak -> Secret Darth Revan!
    d_hm = _EventFakeDaemon('raid_star_forge', 'combined', clients=clients)
    mgr_h = fp_mod.StarForgeRaidEncounterManager(d_hm)
    mgr_h._start_stage3()
    assert mgr_h._sever_stasis_tank('HeroA', clients[0], mgr_h.stasis_tanks[0], dark_drain=True) is True
    assert mgr_h.dark_drains == 1
    mgr_h.tick({mgr_h.boss_id: {'dead': True, 'hp': 0, 'maxhp': 30000}}, clients, 100.0)
    assert mgr_h.stage == 3
    assert mgr_h.secret_revan_unlocked is True
    assert mgr_h.revan_phase == 'altar_ready'
    assert mgr_h.revan_altar_id is not None

    # Failed Awakening Soak (1 player only) returns to altar_ready and does NOT summon Darth Revan.
    d_hm.host.pad_occupancy['default'] = 1
    assert mgr_h.handle_interact(clients[0], 1, 'HeroA', 'fp_sf_revan_altar', mgr_h.revan_altar_id) is True
    mgr_h._begin_revan_awakening_ritual('HeroA')
    assert mgr_h.revan_phase == 'ritual'
    mgr_h.telegraphs.tick(9999999999.0, clients)
    assert mgr_h.revan_phase == 'altar_ready'
    assert mgr_h.boss_id is None

    # Passing Awakening Soak (>= 2 players) summons Darth Revan & fires galaxy-wide broadcast!
    d_hm.host.pad_occupancy['default'] = 2
    mgr_h._begin_revan_awakening_ritual('HeroA')
    mgr_h.telegraphs.tick(9999999999.0, clients)
    assert mgr_h.revan_phase == 'boss'
    assert mgr_h.boss_id is not None
    assert 'Darth Revan' in d_hm.boss['name']
    assert any('DARTH REVAN' in we for we in d_hm.world_events)


def test_korriban_secret_tomb_opens_empty_and_requires_beacons_then_twin_ritual():
    clients = [
        {'id': 1, 'name': 'HeroLight', 'guest': {'id': 1, 'name': 'HeroLight'}},
        {'id': 2, 'name': 'HeroDark', 'guest': {'id': 2, 'name': 'HeroDark'}},
    ]
    d = _EventFakeDaemon('raid_revan', 'combined', clients=clients)
    mgr = fp_mod.RevanApexRaidEncounterManager(d)
    mgr.start()

    # Negative check 1: Starting raid spawns ZERO Revan bosses and exposes 4 dormant beacons + Mirror!
    assert mgr.stage == 1
    assert mgr.boss_id is None and mgr.dark_revan_id is None and mgr.light_revan_id is None
    assert d.boss is None
    assert len(mgr.beacon_props) == 4 and len(mgr.lit_beacons) == 0 and mgr.mirror_id is not None

    # Negative check 2: Mirror refuses to summon before all 4 beacons are lit.
    assert mgr.handle_interact(clients[0], 1, 'HeroLight', 'fp_rev_mirror', mgr.mirror_id) is True
    assert mgr.stage == 1
    assert any('Dormant:' in m for m in d.messages)

    # Grant 3 echoes via daemon + clear 4th beacon via Trial Guardians fallback!
    for ek in ('star_forge', 'ravager', 'malachor'):
        assert d.grant_revan_echo('HeroLight', ek) is True
    for role in ('fp_rev_beacon_sf', 'fp_rev_beacon_rav', 'fp_rev_beacon_tr'):
        assert mgr.handle_interact(clients[1], 2, 'HeroDark', role, 0) is True
        # Invoke first callback ("Channel Held Echo -> Light Beacon")
        d.menus[-1][2][0]()
    assert len(mgr.lit_beacons) == 3

    # 4th beacon ('rift') has no echo yet -> invoke Trial Guardians and kill them in tick()!
    mgr._summon_beacon_trial('rift', 'fp_rev_beacon_rift', 'HeroLight', ('hssiss',))
    assert len(mgr.beacon_guards.get('rift') or ()) == 2
    dead_map = {gid: {'dead': True} for gid in mgr.beacon_guards['rift']}
    mgr.tick(dead_map, clients, 100.0)
    assert len(mgr.lit_beacons) == 4

    # All 4 beacons lit -> Mirror opens Stage 2 Twin Polarity Ritual!
    assert mgr._begin_twin_ritual('HeroLight') is True
    assert mgr.stage == 2
    lp_key = (round(mgr.light_pad[0], 1), round(mgr.light_pad[1], 1))
    dp_key = (round(mgr.dark_pad[0], 1), round(mgr.dark_pad[1], 1))
    assert lp_key != dp_key

    # Negative check 3: Only 1 pad occupied FAILS ritual and resets cleanly to Stage 1!
    d.host.pad_occupancy = {lp_key: 1, dp_key: 0}
    mgr.tick({}, clients, mgr.ritual_resolve_at + 0.1)
    assert mgr.stage == 1
    assert mgr.dark_revan_id is None and mgr.light_revan_id is None

    # Positive check: BOTH West Light & East Dark pads occupied -> summons BOTH Revans & World Event!
    assert mgr._begin_twin_ritual('HeroLight') is True
    d.host.pad_occupancy = {lp_key: 1, dp_key: 1}
    mgr.tick({}, clients, mgr.ritual_resolve_at + 0.1)
    assert mgr.stage == 3 and mgr.twin_active is True
    assert mgr.dark_revan_id is not None and mgr.light_revan_id is not None
    assert mgr.dark_revan_id != mgr.light_revan_id
    assert any('DARTH REVAN & REVAN THE PRODIGAL KNIGHT' in we for we in d.world_events)

    # Check 20% Balance Tether: unequal HP triggers Force Equalization healing the weaker twin!
    by_id = {
        mgr.dark_revan_id: {'dead': False, 'hp': 12000, 'maxhp': 30000, 'position': (10.0, 20.0, 0.0)},
        mgr.light_revan_id: {'dead': False, 'hp': 29000, 'maxhp': 30000, 'position': (4.0, 20.0, 0.0)},
    }
    mgr.next_balance_at = 0.0
    mgr.tick(by_id, clients, 200.0)
    assert any('FRACTURED BALANCE' in m for m in d.messages)
    assert by_id[mgr.dark_revan_id]['hp'] == 14500

    # When BOTH drop <= 25%, Phase 2 Convergence merges them into REVAN REBORN!
    by_id[mgr.dark_revan_id]['hp'] = 6000
    by_id[mgr.light_revan_id]['hp'] = 6000
    mgr.tick(by_id, clients, 210.0)
    assert mgr.twin_active is False and mgr.reborn_active is True
    assert mgr.reborn_id is not None and mgr.boss_id == mgr.reborn_id
    assert len(mgr.pylon_ids) == 2
    assert any('REVAN REBORN' in we for we in d.world_events)
