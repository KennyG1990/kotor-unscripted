from __future__ import annotations

import pathlib
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kotor_player2 import factions as factions_mod
from kotor_player2 import flashpoint as fp_mod
from kotor_player2 import sandbox as sandbox_mod
from kotor_player2 import sandbox_cluster as cluster_mod
from kotor_player2 import sandbox_server as server_mod
from tools import sandbox_client


class _FakeHost:
    def __init__(self, clients=()):
        self.ops = []
        self.cmds = []
        self._clients = list(clients)

    def state(self, name):
        if name == 'netstatus':
            return {'clients': list(self._clients)}
        return {}

    def cmd(self, line):
        self.cmds.append(str(line))
        return {'ok': True}

    def sandbox_op(self, op, *args):
        self.ops.append((op, args))
        if op == 'safe_point':
            return {'x': float(args[0]), 'y': float(args[1]), 'z': float(args[2])}
        if op == 'spawn':
            return {'id': 9001, 'maxhp': 1000, 'x': float(args[1]), 'y': float(args[2]), 'z': float(args[3])}
        if op == 'spawn_placeable':
            return {'id': 9101}
        if op == 'tune_npc':
            return {'maxhp': 42000, 'level': int(args[6]) if len(args) >= 7 else 20}
        if op == 'min_one_hp':
            return {'ok': True, 'id': int(args[0]), 'min_one_hp': str(args[1]) == '1'}
        if op == 'aoe_resolve':
            # Default: return 1 player inside unless mocked.
            return {'ok': True, 'hit_count': 1, 'inside_count': 1, 'hit': ['SoloHero'], 'inside': ['SoloHero'], 'missed': []}
        return {'ok': True}


class _FakeDaemon:
    _is_force_blueprint = staticmethod(server_mod.SandboxServerDaemon._is_force_blueprint)
    _is_ranged_blueprint = staticmethod(server_mod.SandboxServerDaemon._is_ranged_blueprint)
    _RANGED_FEATS = server_mod.SandboxServerDaemon._RANGED_FEATS
    _MELEE_FEATS = server_mod.SandboxServerDaemon._MELEE_FEATS
    _FORCE_BOSS_SPELLS = server_mod.SandboxServerDaemon._FORCE_BOSS_SPELLS
    _FORCE_ADEPT_SPELLS = server_mod.SandboxServerDaemon._FORCE_ADEPT_SPELLS

    def __init__(self, zone_id: str, galaxy_mode: str = 'k1', clients=()):
        self.config = types.SimpleNamespace(
            galaxy_mode=galaxy_mode,
            boss_hp_multiplier=1.0,
            enforce_raid_level_gate=True,
        )
        self.zone = sandbox_mod.ZONE_BY_ID[zone_id]
        self.root = ROOT
        self.game_dir = ROOT / 'games' / ('k2' if self.zone.game_id == 'k2' else 'k1')
        self.districts = {'hub_plaza': (10.0, 20.0, 0.0)}
        self.host = _FakeHost(clients=clients)
        self.boss = None
        self.boss_kills = 0
        self.wards_shattered = 0
        self._active_guest_names = set()
        self.messages = []
        self.players = {}

    def _sandbox_op(self, op, *args):
        return self.host.sandbox_op(op, *args)

    def _safe_point(self, pos, clearance=0.75):
        return (float(pos[0]), float(pos[1]), float(pos[2]))

    def _say(self, text):
        self.messages.append(str(text))

    def _say_to_player(self, speaker, actor_c, text):
        self.messages.append(str(text))

    def _say_to_ship(self, speaker, text):
        self.messages.append(str(text))

    def _ensure_player(self, name, mark_dirty=False, refresh_from_disk=False):
        return self.players.setdefault(name, {
            'last_level': 1, 'xp_granted': 0, 'alignment': 50, 'affiliations': [], 'reputation': {},
        })

    def _find_guest_by_name(self, clients, name):
        for c in (clients or ()):
            g = c.get('guest') or {}
            if str(g.get('name') or c.get('name') or '').lower() == str(name or '').lower():
                return c
        return None

    def _effective_level(self, client_entry):
        g = (client_entry or {}).get('guest') or {}
        if 'level' in g:
            return int(g['level'])
        name = g.get('name') or (client_entry or {}).get('name')
        return int(self.players.get(name, {}).get('last_level') or 1)

    def _spawn_hostile_creature(self, templates, pos, *, boss_buff=False, tier='mob', player_count=1, target_level=None):
        tpl = templates[0] if isinstance(templates, (tuple, list)) else str(templates)
        return 9200, tpl, 1000

    def _tune_npc_combat_ai(self, cid, tpl, *, tier='mob', hp_override=None, player_count=1, target_level=None):
        return self.host.sandbox_op('tune_npc', cid, hp_override or 1000, 1400, tier, '-', '11,28', target_level or 20)['maxhp']

    def _send_npc_bark(self, *args, **kwargs):
        pass

    def _apply_npc_damage(self, cid, amount):
        self.host.sandbox_op('damage_npc', cid, amount)

    def _grant_xp_and_credits(self, c, xp, credits):
        pass

    def _give_item_to_guest(self, tref, tpl, *, expected_name=None):
        return True

    def _save_players(self):
        pass

    def _effective_zone_target_level(self, target_level=None):
        return server_mod.SandboxServerDaemon._effective_zone_target_level(self, target_level)

    def sync_vault_snapshots(self):
        pass


def test_no_pause_and_no_story_cli_flags_wired():
    client_args = sandbox_client.build_client_args(
        ROOT / 'play' / 'fork' / 'join' / 'engine.exe',
        ROOT / 'games' / 'k1',
        'TestHero',
        '127.0.0.1:27015',
    )
    assert '--coop-no-pause' in client_args

    cfg = server_mod.SandboxServerConfig(
        zone_id='tar_m02aa',
        port=27099,
        galaxy_mode='k1',
    )
    ded_args = cluster_mod.build_dedicated_args(
        ROOT / 'play' / 'fork' / 'host' / 'engine.exe',
        ROOT / 'games' / 'k1',
        cfg,
        control_port=27199,
    )
    assert '--coop-no-pause' in ded_args
    assert '--coop-no-story' in ded_args


def test_pure_k1_isolation_vs_combined_lv50_scaling_and_hqs():
    # Pure K1 stays capped at <= 20 and preserves original HQ zones.
    assert sandbox_mod.zone_target_level('tar_m02aa', 'k1') <= 20
    assert sandbox_mod.zone_target_level('raid_star_forge', 'k1') == 20
    assert factions_mod.hq_zone_for_mode('mandalorians', 'k1') == 'liv_m99aa'
    assert factions_mod.hq_zone_for_mode('hunters_lodge', 'k1') == 'tat_m17ad'

    # Combined scales K1 up to Lv 40-42 and puts endgame raids at Lv 50 + upgrades HQs to K2 hubs.
    assert sandbox_mod.zone_target_level('501ond', 'combined') == 36
    assert sandbox_mod.zone_target_level('unk_m41aa', 'combined') == 40
    assert sandbox_mod.zone_target_level('raid_leviathan', 'combined') == 42
    assert sandbox_mod.zone_target_level('raid_star_forge', 'combined') == 50
    assert sandbox_mod.zone_target_level('raid_ravager', 'combined') == 50
    assert sandbox_mod.zone_target_level('raid_trayus', 'combined') == 50
    assert sandbox_mod.zone_target_level('raid_revan', 'combined') == 50
    assert factions_mod.hq_zone_for_mode('mandalorians', 'combined') == '402dxn'
    assert factions_mod.hq_zone_for_mode('hunters_lodge', 'combined') == '301nar'

    # Server daemon tuning stays 6-arg in pure K1 and passes target_level + 4p floor in combined.
    d_k1 = _FakeDaemon('tar_m02aa', 'k1')
    server_mod.SandboxServerDaemon._tune_npc_combat_ai(d_k1, 501, 'g_darkjedi005', tier='raid_boss')
    assert len(d_k1.host.ops[-1][1]) == 6  # cid, hp, fp, profile, spells, feats

    d_comb = _FakeDaemon('unk_m41aa', 'combined')
    server_mod.SandboxServerDaemon._tune_npc_combat_ai(d_comb, 501, 'g_darkjedi005', tier='raid_boss')
    op, args = d_comb.host.ops[-1]
    assert op == 'tune_npc'
    assert len(args) == 7 and int(args[6]) == 40

    # Pure K1 blocks K2 raids on Galaxy Map & Travel; combined allows if Lv 50 and blocks Lv 49.
    d_ship_k1 = _FakeDaemon(sandbox_mod.EBON_HAWK_ZONE_ID, 'k1')
    d_ship_k1.menus = []
    d_ship_k1.send_remote_menu = lambda cid, spec, cbs: d_ship_k1.menus.append(spec)
    d_ship_k1._ship_instance_for = lambda pname, refresh_owner=True: {'is_captain': True, 'ship_planet': 'tar_m02aa', 'mode': 'solo', 'owner': pname}
    server_mod.SandboxServerDaemon._open_galaxy_map_menu(d_ship_k1, 1, 'Hero', {}, [], page=3)
    assert all('Nihilus' not in row and 'Revan' not in row for row in d_ship_k1.menus[-1]['rows'])
    assert 'K2 Worlds' not in ' '.join(d_ship_k1.menus[-1]['rows'])

    d_ship_comb = _FakeDaemon(sandbox_mod.EBON_HAWK_ZONE_ID, 'combined', clients=[{'name': 'Lowbie', 'guest': {'name': 'Lowbie', 'level': 49}}])
    d_ship_comb.menus = []
    d_ship_comb.send_remote_menu = lambda cid, spec, cbs: d_ship_comb.menus.append(spec)
    d_ship_comb._ship_instance_for = lambda pname, refresh_owner=True: {'is_captain': True, 'ship_planet': 'tar_m02aa', 'mode': 'solo', 'owner': pname}
    d_ship_comb._party_of = lambda pname: None
    assert server_mod.SandboxServerDaemon._raid_level_block(d_ship_comb, 'raid_ravager', 'Lowbie', {'guest': {'name': 'Lowbie', 'level': 49}}, ['Lowbie']) is True
    assert 'Level 50' in d_ship_comb.messages[-1]
    assert server_mod.SandboxServerDaemon._raid_level_block(d_ship_comb, 'raid_ravager', 'Ace', {'guest': {'name': 'Ace', 'level': 50}}, ['Ace']) is False


def test_lv50_raid_encounter_managers_and_telegraph_soak_mechanics():
    for zid, expected_cls in (
        ('raid_star_forge', fp_mod.StarForgeRaidEncounterManager),
        ('raid_ravager', fp_mod.RavagerRaidEncounterManager),
        ('raid_trayus', fp_mod.TrayusCoreRaidEncounterManager),
        ('raid_revan', fp_mod.RevanApexRaidEncounterManager),
    ):
        d = _FakeDaemon(zid, 'combined')
        mgr = fp_mod.create_encounter_manager(d)
        assert isinstance(mgr, expected_cls)

    sf_k1 = fp_mod.StarForgeRaidEncounterManager(_FakeDaemon('raid_star_forge', 'k1'))
    sf_k1.stage = 3
    assert 'Lv20' in sf_k1.current_objective()[0]

    sf_comb = fp_mod.StarForgeRaidEncounterManager(_FakeDaemon('raid_star_forge', 'combined'))
    sf_comb.stage = 3
    assert 'Lv50' in sf_comb.current_objective()[0]

    # Telegraph engine schedules, expires, clears, and rejects soloing a strict 2P soak.
    d_tg = _FakeDaemon('raid_revan', 'combined', clients=[{'name': 'SoloHero', 'guest': {'id': 1, 'name': 'SoloHero'}}])
    eng = fp_mod.RaidTelegraphEngine(d_tg)
    soak_state = {'passed': 0, 'failed': 0}
    eng.spawn(
        'test_soak', 'soak', (10.0, 20.0, 0.0), 3.0, dur_ms=1000, color_kind='soak',
        amount=300, min_soak=2, strict_multiplayer=True,
        on_soak_pass=lambda *_a: soak_state.__setitem__('passed', soak_state['passed'] + 1),
        on_soak_fail=lambda *_a: soak_state.__setitem__('failed', soak_state['failed'] + 1),
        now=100.0,
    )
    assert any(op == 'telegraph' and args[0] == 'test_soak' for op, args in d_tg.host.ops)
    eng.tick(101.5, d_tg.host.state('netstatus')['clients'])
    assert soak_state['failed'] == 1 and soak_state['passed'] == 0
    assert any(op == 'telegraph_clear' and args[0] == 'test_soak' for op, args in d_tg.host.ops)

    # Mock 2 players standing in the soak -> passes!
    d_tg.host.sandbox_op = lambda op, *args: (
        {'ok': True, 'inside_count': 2, 'inside': ['HeroA', 'HeroB'], 'missed': []}
        if op == 'aoe_resolve' and args[0] == 'soak'
        else {'ok': True}
    )
    eng.spawn(
        'test_soak_ok', 'soak', (10.0, 20.0, 0.0), 3.0, dur_ms=1000, color_kind='soak',
        amount=300, min_soak=2, strict_multiplayer=True,
        on_soak_pass=lambda *_a: soak_state.__setitem__('passed', soak_state['passed'] + 1),
        on_soak_fail=lambda *_a: soak_state.__setitem__('failed', soak_state['failed'] + 1),
        now=200.0,
    )
    eng.tick(201.5, d_tg.host.state('netstatus')['clients'])
    assert soak_state['passed'] == 1

    # Soak fail punishment sends additive +heal (never overwrites max HP). #208: a boss designed above the engine's
    # 30k ceiling is held as layers under it, and the announcement gives the whole designed HP.
    d_sf = _FakeDaemon('raid_star_forge', 'combined')
    d_sf._tune_npc_combat_ai = lambda *a, **k: min(int(k.get('hp_override') or 1000), 30000)
    d_sf._spawn_hostile_creature = lambda *a, **k: (777, 'n_darthmalak01', 30000)
    sf_mgr = fp_mod.create_encounter_manager(d_sf)
    sf_mgr.boss_id = 777
    sf_mgr._soak_punish_callback('Darth Malak', 1.0, 2.0, 0.0, 460, 1800)(0, 2)
    assert any(op == 'tune_npc' and args[0] == 777 and args[1] == '+1800' for op, args in d_sf.host.ops)
    sf_mgr._start_stage3()
    assert d_sf.boss['maxhp'] == 18000                        # 36,000 designed: two layers of 18,000
    assert any('(36000 HP,' in m for m in d_sf.messages)
    assert any(op == 'min_one_hp' and args == (777, 1) for op, args in d_sf.host.ops)


def test_quick_local_solo_no_story_wiring():
    import hashlib
    import tempfile
    from pathlib import Path
    from unittest import mock

    from kotor_player2 import engine as eng_mod
    from tools import sandbox_runner

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        game_dir = root / 'game'
        game_dir.mkdir(parents=True)
        (game_dir / 'chitin.key').write_bytes(b'key')
        fake_exe = root / 'engine.exe'
        fake_exe.write_bytes(b'eng')
        fake_sha = hashlib.sha256(b'eng').hexdigest()

        seen_cmds = []

        class _FakeProc:
            pid = 12345

            def poll(self):
                return None

        def _fake_popen(cmd, **kw):
            seen_cmds.append(list(cmd))
            return _FakeProc()

        with mock.patch.object(eng_mod.subprocess, 'Popen', side_effect=_fake_popen), \
             mock.patch.object(eng_mod, 'Channel', return_value=object()):
            eng_mod.start_engine(
                fake_exe, game_dir, root, 'HostPlayer', 29100,
                host_port=27099, sha256=fake_sha, visible=False, no_story=True,
            )
            eng_mod.start_engine(
                fake_exe, game_dir, root, 'HostPlayer', 29101,
                host_port=27099, sha256=fake_sha, visible=False, no_story=False,
            )

        assert '--coop-no-story' in seen_cmds[0]
        assert '--coop-no-story' not in seen_cmds[1]

        captured_calls = []

        class _FakeBridge:
            def __init__(self, *args, **kwargs):
                captured_calls.append(kwargs)

            def launch_host(self, **_kw):
                raise RuntimeError('stop-before-launch')

        with mock.patch.object(sandbox_runner, 'GameBridge', _FakeBridge), \
             mock.patch.object(sandbox_runner, 'ProfileStore', lambda p: object()):
            for argv in (['--state-dir', str(root / 'run1'), '--headless'], ['--headless']):
                try:
                    sandbox_runner.main(argv)
                except RuntimeError as exc:
                    assert 'stop-before-launch' in str(exc)

        assert len(captured_calls) == 2
        assert all(call.get('no_story') is True for call in captured_calls)

