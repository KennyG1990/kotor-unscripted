"""Unit & negative-path tests for PokeMMO Combined KotOR I + II Galaxy mode."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kotor_player2 import (  # noqa: E402
    dynamic_quests as dq_mod,
    engine as eng_mod,
    games as games_mod,
    launcher_app,
    preflight,
    sandbox as sbx_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
from tools import sandbox_client as sbx_cli  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402


class _FakeChannel:
    def __init__(self, level=1):
        self.commands = []
        self.level = level

    def cmd(self, line):
        self.commands.append(line)
        return {'output': []}

    def state(self, line):
        self.commands.append(line)
        return {}


def _make_fake_install(base: Path, *, exe_name: str, ini_name: str, modules: tuple[str, ...]):
    base.mkdir(parents=True, exist_ok=True)
    for d in ('data', 'lips', 'modules', 'override', 'streammusic', 'streamsounds', 'streamwaves', 'texturepacks'):
        (base / d).mkdir(exist_ok=True)
    if exe_name == 'swkotor2.exe':
        (base / 'streamvoice').mkdir(exist_ok=True)
    (base / exe_name).write_bytes(b'MZ' + b'x' * 2048)
    (base / ini_name).write_text('[Game]\n', encoding='utf-8')
    (base / 'chitin.key').write_bytes(b'KEY V1  ' + b'k' * 2048)
    (base / 'dialog.tlk').write_bytes(b'TLK V3.0' + b'k' * 2048)
    (base / 'data' / '2da.bif').write_bytes(b'BIF ' + b'd' * 1500)
    for m in modules:
        (base / 'modules' / f'{m}.rim').write_bytes(b'RIM ' + b'm' * 1500)


class _FakeDaemon:
    def __init__(self, zone_id: str, port: int):
        self.zone = sbx_mod.ZONE_BY_ID[zone_id]
        self.port = port
        self.redirects = []
        self.vault_imports = []
        self.players = {}
        self.boss = None
        self.camps = ()
        self.patrols = ()
        self.events = []
        self.host = mock.Mock()
        self.host.state.return_value = {'clients': [{'id': 2, 'guest': {'name': 'Hero'}, 'address': '127.0.0.1:50000'}]}
        self.hub_legends = {}
        self.roaming_bots = {}
        self.quest_broker = None
        self.quest_actors = ()

    def _ensure_player(self, name, mark_dirty=False):
        return {}

    def _save_players(self, names, write_vaults):
        assert write_vaults and names == ['Hero']

    def _sandbox_op(self, op, name, *args):
        if op == 'vault_export':
            return dict(ok=True, players=[dict(name=name, token='123', b64='AAAA')])
        assert op == 'vault_import' and args == ('123', 'AAAA')
        self.vault_imports.append(name)
        return dict(ok=True, name=name, token=args[0])

    def sync_vault_snapshots(self):
        return None

    def import_player_vault(self, name: str):
        self.vault_imports.append(name)

    def expect_player_phase(self, name: str, phase: int):
        return None

    def redirect_guest(self, tref: str, target: str, *, prepared_name=None, session=None,
                       check_destination=None) -> bool:
        if check_destination:
            check_destination()
        self.redirects.append((tref, target))
        return True


class CombinedGalaxyUnitTests(unittest.TestCase):
    def test_validate_galaxy_installs_positive_and_negative(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            k1_dir = root / 'test-install'
            k2_dir = root / 'games' / 'k2'
            _make_fake_install(k1_dir, exe_name='swkotor.exe', ini_name='swkotor.ini', modules=('tar_m02aa', 'manm26aa'))

            ok_k1, _err_k1, paths_k1 = games_mod.validate_galaxy_installs(root, 'k1')
            self.assertTrue(ok_k1)
            self.assertIsNotNone(paths_k1['k1'])
            self.assertIsNone(paths_k1['k2'])

            # Negative: combined and k2 must block cleanly when K2 is missing
            ok_comb_miss, err_comb_miss, _ = games_mod.validate_galaxy_installs(root, 'combined')
            self.assertFalse(ok_comb_miss)
            self.assertIn('KotOR II', err_comb_miss)
            ok_k2_miss, _err_k2_miss, _ = games_mod.validate_galaxy_installs(root, 'k2')
            self.assertFalse(ok_k2_miss)

            _make_fake_install(k2_dir, exe_name='swkotor2.exe', ini_name='swkotor2.ini', modules=('301nar', '401dxn'))
            ok_comb, err_comb, paths_comb = games_mod.validate_galaxy_installs(root, 'combined')
            self.assertTrue(ok_comb, err_comb)
            self.assertIsNotNone(paths_comb['k2'])
            self.assertTrue(games_mod.validate_galaxy_installs(root, 'k2')[0])

            # Windows-safe epoch separation in zone_installed (even when passing game_dir itself!)
            self.assertTrue(sbx_mod.zone_installed(k1_dir, 'tar_m02aa'))
            self.assertTrue(sbx_mod.zone_installed(k1_dir, '301nar'))  # finds sibling games/k2 via ws_root
            self.assertFalse(sbx_mod.zone_installed(k1_dir, '201tel'))  # not created in fake k2
            self.assertTrue(sbx_mod.zone_installed(k2_dir, '401dxn'))

    def test_build_dedicated_and_client_args_for_all_modes(self):
        exe = Path('engine.exe')
        k1_dir = Path('test-install')
        k2_dir = Path('games/k2')

        cfg_k1 = sbx_srv.SandboxServerConfig(galaxy_mode='k1', zone_id='tar_m02aa', port=27020).clean()
        # Negative path: without K2 installed, k1 stays pure K1
        cmd_k1 = sbx_clu.build_dedicated_args(exe, k1_dir, cfg_k1, 29001, k1_dir=k1_dir, k2_dir=None)
        self.assertIn('k1', cmd_k1[cmd_k1.index('--hud') + 1])
        self.assertNotIn('--k2merge', cmd_k1)
        self.assertNotIn('--coop-require-k2', cmd_k1)

        with tempfile.TemporaryDirectory() as tmp:
            real_k2 = Path(tmp) / 'games' / 'k2'
            _make_fake_install(real_k2, exe_name='swkotor2.exe', ini_name='swkotor2.ini', modules=('301nar',))
            cmd_k1_with_k2 = sbx_clu.build_dedicated_args(exe, k1_dir, cfg_k1, 29001, k1_dir=k1_dir, k2_dir=real_k2)
            self.assertEqual('k2', cmd_k1_with_k2[cmd_k1_with_k2.index('--hud') + 1])
            self.assertEqual('1', cmd_k1_with_k2[cmd_k1_with_k2.index('--k2merge') + 1])
            self.assertIn('--k2game', cmd_k1_with_k2)
            self.assertIn('--coop-require-k2', cmd_k1_with_k2)

        cfg_comb_k1 = sbx_srv.SandboxServerConfig(galaxy_mode='combined', zone_id='tar_m02aa', port=27020).clean()
        cmd_comb_k1 = sbx_clu.build_dedicated_args(exe, k1_dir, cfg_comb_k1, 29002, k1_dir=k1_dir, k2_dir=k2_dir)
        self.assertEqual('k2', cmd_comb_k1[cmd_comb_k1.index('--hud') + 1])
        self.assertEqual('1', cmd_comb_k1[cmd_comb_k1.index('--k2merge') + 1])
        self.assertIn('--k2game', cmd_comb_k1)
        self.assertIn('--coop-require-k2', cmd_comb_k1)

        cfg_comb_k2 = sbx_srv.SandboxServerConfig(galaxy_mode='combined', zone_id='301nar', port=27021).clean()
        cmd_comb_k2 = sbx_clu.build_dedicated_args(exe, k2_dir, cfg_comb_k2, 29003, k1_dir=k1_dir, k2_dir=k2_dir)
        self.assertEqual('k2', cmd_comb_k2[cmd_comb_k2.index('--hud') + 1])
        self.assertNotIn('--k2merge', cmd_comb_k2)
        self.assertIn('--k1game', cmd_comb_k2)
        self.assertIn('--coop-require-k2', cmd_comb_k2)

        cli_comb = sbx_cli.build_client_args(
            exe, k1_dir, 'RevanTest', '127.0.0.1:27020',
            galaxy_mode='combined', start_zone='tar_m02aa', k1_dir=k1_dir, k2_dir=k2_dir,
        )
        self.assertEqual('k2', cli_comb[cli_comb.index('--hud') + 1])
        self.assertEqual('1', cli_comb[cli_comb.index('--k2merge') + 1])
        self.assertIn('--k2game', cli_comb)

        for k2_start in ('301nar', '101per'):
            cli_comb_k2 = sbx_cli.build_client_args(
                exe, k1_dir, 'ExileTest', '127.0.0.1:27020',
                galaxy_mode='combined', start_zone=k2_start, k1_dir=k1_dir, k2_dir=k2_dir,
            )
            self.assertEqual('k2', cli_comb_k2[cli_comb_k2.index('--hud') + 1])
            self.assertEqual('1', cli_comb_k2[cli_comb_k2.index('--k2merge') + 1])
            self.assertIn('--k2game', cli_comb_k2)
            self.assertEqual(k2_start, cli_comb_k2[cli_comb_k2.index('--coop-start-zone') + 1])
            self.assertNotIn('--k1game', cli_comb_k2)

        cli_pure_k2 = sbx_cli.build_client_args(
            exe, k2_dir, 'ExileSoloK2', '127.0.0.1:27021',
            galaxy_mode='k2', start_zone='301nar', k1_dir=k1_dir, k2_dir=k2_dir,
        )
        self.assertEqual('k2', cli_pure_k2[cli_pure_k2.index('--hud') + 1])
        self.assertNotIn('--k2merge', cli_pure_k2)
        self.assertEqual('301nar', cli_pure_k2[cli_pure_k2.index('--coop-start-zone') + 1])

    def test_cluster_transfer_appends_epoch_meta_and_enforces_mode_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            k1_clu = sbx_clu.SandboxClusterCoordinator(
                root, root / 'srv1', sbx_srv.SandboxServerConfig(galaxy_mode='k1', zone_id='tar_m02aa', port=27100),
            )
            src = _FakeDaemon('tar_m02aa', 27100)
            k1_clu.shards['tar_m02aa'] = {'daemon': src, 'port': 27100, 'last_occupied_at': 0.0}
            # Negative: k1-only server rejects K2 transfer
            self.assertFalse(k1_clu.request_player_transfer(src, {'id': 2, 'guest': {'name': 'Hero'}}, '301nar'))
            self.assertEqual([], src.redirects)

            comb_clu = sbx_clu.SandboxClusterCoordinator(
                root, root / 'srv2', sbx_srv.SandboxServerConfig(galaxy_mode='combined', zone_id='tar_m02aa', port=27200),
            )
            src_k1 = _FakeDaemon('tar_m02aa', 27200)
            dst_k2 = _FakeDaemon('301nar', 27201)
            comb_clu.shards['tar_m02aa'] = {'daemon': src_k1, 'port': 27200, 'last_occupied_at': 0.0}
            comb_clu.shards['301nar'] = {'daemon': dst_k2, 'port': 27201, 'last_occupied_at': 0.0}
            guest = {'id': 2, 'guest': {'name': 'Hero'}, 'address': '127.0.0.1:50000'}

            self.assertFalse(comb_clu.request_player_transfer(src_k1, guest, '301nar'))
            self.assertFalse(src_k1.redirects or dst_k2.vault_imports)
            dst_k2.host.state.return_value = dict(clients=[])
            self.assertTrue(comb_clu.request_player_transfer(src_k1, guest, '301nar'))
            self.assertEqual([('2', ':27201|game=k2')], src_k1.redirects)
            self.assertIn('Hero', dst_k2.vault_imports)

            src_k1.host.state.return_value = dict(clients=[])
            dst_k2.host.state.return_value = dict(clients=[guest])
            self.assertTrue(comb_clu.request_player_transfer(dst_k2, guest, 'tar_m02aa'))
            self.assertEqual([('2', ':27200|game=k1')], dst_k2.redirects)

    def test_prestige_promotion_and_k2_dynamic_quests(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            chan = _FakeChannel()
            cfg_k1 = sbx_srv.SandboxServerConfig(galaxy_mode='k1', zone_id='tar_m02aa').clean()
            d_k1 = sbx_srv.SandboxServerDaemon(root, chan, root / 'k1s', cfg_k1)
            guest_lv20 = {'id': 5, 'guest': {'name': 'Malik', 'classes': [{'clazz': 3, 'level': 20}]}}
            # Negative: K1 ruleset rejects Prestige
            res_k1 = d_k1._promote_prestige_class('Malik', guest_lv20, 'sith_marauder')
            self.assertFalse(res_k1['promoted'])
            self.assertEqual('k1_mode_disallowed', res_k1['reason'])

            cfg_comb = sbx_srv.SandboxServerConfig(galaxy_mode='combined', zone_id='401dxn').clean()
            d_comb = sbx_srv.SandboxServerDaemon(root, chan, root / 'combs', cfg_comb)
            guest_lv10 = {'id': 5, 'guest': {'name': 'Malik', 'classes': [{'clazz': 3, 'level': 10}]}}
            # Negative: Level < 15 rejected
            res_low = d_comb._promote_prestige_class('Malik', guest_lv10, 'sith_marauder')
            self.assertFalse(res_low['promoted'])
            self.assertEqual('level_too_low', res_low['reason'])

            # Positive: Level 15+ in combined mode succeeds
            res_ok = d_comb._promote_prestige_class('Malik', guest_lv20, 'sith_marauder')
            self.assertTrue(res_ok['promoted'])
            self.assertEqual(14, res_ok['class_id'])
            self.assertIn('coopsandbox promote_class 5 14', chan.commands)
            self.assertIn('coopsandbox grant 5 0 0 a_robe_15,g_w_lghtsbr02,g_i_medeqpmnt01', chan.commands)

        for planet_zid in ('301nar', '201tel', '401dxn'):
            q = dq_mod.build_deterministic_quest(sbx_mod.ZONE_BY_ID[planet_zid], 'murder_investigation', player_level=22)
            self.assertEqual('murder_investigation', q['archetype'])
            self.assertEqual(sbx_mod.ZONE_BY_ID[planet_zid].planet, q['planet'])
            self.assertEqual(2, len(q['suspects']))

    def test_launcher_blocks_combined_without_k2(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'mod'
            root.mkdir(parents=True)
            _make_fake_install(root / 'test-install', exe_name='swkotor.exe', ini_name='swkotor.ini', modules=('tar_m02aa',))
            eng_bytes = b'fake-engine-bytes'
            sha = hashlib.sha256(eng_bytes).hexdigest()
            for seat in ('host', 'join'):
                d = root / 'play' / 'fork' / seat
                d.mkdir(parents=True, exist_ok=True)
                (d / 'engine.exe').write_bytes(eng_bytes)
                for dll in preflight.CORE_ENGINE_DLLS + preflight.VC_DLLS:
                    (d / dll).write_bytes(b'dll')
            (root / 'play' / 'fork' / 'engine.exe').write_bytes(eng_bytes)
            (root / 'play' / 'fork' / 'engine.json').write_text(
                json.dumps(dict(name='test', sha256=sha, source_commit='test', party_seats=1, guest_brain=True)),
                encoding='utf-8',
            )
            (root / 'player2-game.json').write_text(
                json.dumps(dict(game='KotOR: Unscripted', game_client_id='11111111-2222-3333-4444-555555555555')),
                encoding='utf-8',
            )
            state = launcher_app.LauncherState(root)
            snap_json = json.dumps(state.snapshot())
            self.assertIn('sandbox_server', snap_json)
            # Negative: missing games/k2 blocks combined server and combined client
            with self.assertRaises(ValueError) as ctx1:
                state.start_sandbox_server({'galaxy_mode': 'combined'})
            self.assertIn('KotOR II', str(ctx1.exception))
            with self.assertRaises(ValueError) as ctx2:
                state.connect_sandbox_client({'address': '127.0.0.1:27016', 'galaxy_mode': 'combined'})
            self.assertIn('KotOR II', str(ctx2.exception))

    def test_default_mmo_galaxy_mode_and_solo_bridge_k2_overlay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'mod'
            _make_fake_install(root / 'test-install', exe_name='swkotor.exe', ini_name='swkotor.ini', modules=('tar_m02aa',))
            self.assertEqual('k1', games_mod.default_mmo_galaxy_mode(root))
            self.assertEqual('k1', sbx_srv.load_server_config(root).galaxy_mode)

            k2_dir = root / 'games' / 'k2'
            _make_fake_install(k2_dir, exe_name='swkotor2.exe', ini_name='swkotor2.ini', modules=('301nar',))
            self.assertEqual('combined', games_mod.default_mmo_galaxy_mode(root))
            self.assertEqual('combined', sbx_srv.load_server_config(root).galaxy_mode)

            seen_cmds = []

            class _FakeProc:
                def poll(self):
                    return None

            def _fake_popen(cmd, **kw):
                seen_cmds.append(list(cmd))
                return _FakeProc()

            fake_exe = root / 'engine.exe'
            fake_exe.write_bytes(b'eng')
            fake_sha = hashlib.sha256(b'eng').hexdigest()
            with mock.patch.object(eng_mod.subprocess, 'Popen', side_effect=_fake_popen), \
                 mock.patch.object(eng_mod, 'Channel', return_value=object()):
                eng_mod.start_engine(
                    fake_exe, root / 'test-install', root, 'HostPlayer', 29000,
                    sha256=fake_sha, visible=False, hud='k2', k2_dir=k2_dir, k2_merge=True,
                )
                eng_mod.start_engine(
                    fake_exe, root / 'test-install', root, 'HostPlayer', 29001,
                    sha256=fake_sha, visible=False,
                )
            self.assertEqual('k2', seen_cmds[0][seen_cmds[0].index('--hud') + 1])
            self.assertEqual('1', seen_cmds[0][seen_cmds[0].index('--k2merge') + 1])
            self.assertEqual(str(k2_dir), seen_cmds[0][seen_cmds[0].index('--k2game') + 1])
            self.assertEqual('k1', seen_cmds[1][seen_cmds[1].index('--hud') + 1])
            self.assertNotIn('--k2game', seen_cmds[1])


if __name__ == '__main__':
    unittest.main()
