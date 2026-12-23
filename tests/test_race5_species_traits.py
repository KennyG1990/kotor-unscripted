"""Tests for RACE-5 playable species gameplay traits daemon/RCON/spec integration."""
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from kotor_player2 import (  # noqa: E402
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
from test_launcher_server import _make_fake_mod_root  # noqa: E402
from test_sandbox_server import FakeDedicatedHost  # noqa: E402


class _FakeHostWithSandboxLog(FakeDedicatedHost):
    def __init__(self, module='tar_m02aa'):
        super().__init__(module=module)
        self.sandbox_calls = []

    def cmd(self, command):
        q = str(command or '').strip()
        if q.startswith('coopsandbox '):
            parts = q.split()[1:]
            if parts and parts[0].lower() == 'species_traits' and len(parts) >= 2:
                self.commands.append(command)
                self.sandbox_calls.append(parts)
                arg = str(parts[1]).lower()
                enabled = arg in ('1', 'on', 'true')
                return dict(ok=True, output=[json.dumps({'ok': True, 'enabled': enabled})])
        return super().cmd(command)


class Race5SpeciesTraitsTests(unittest.TestCase):
    def test_daemon_sync_species_traits_config_only_pushes_when_enabled_or_changed(self):
        with tempfile.TemporaryDirectory() as td:
            root = _make_fake_mod_root(Path(td))

            def spawner(shard_cfg, shard_dir):
                h = _FakeHostWithSandboxLog(module=sbx_clu._module_for_zone(shard_cfg.zone_id))
                return dict(proc=None, host=h, log_handle=None, runtime_dir=shard_dir, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(
                zone_id='tar_m02aa',
                port=29780,
                max_players=8,
                shard_port_span=4,
                bot_count=0,
                species_traits=False,
            ).clean()
            cluster = sbx_clu.SandboxClusterCoordinator(
                root, Path(td) / 'cluster', cfg, shard_spawner=spawner, loopback_only=True,
            )
            try:
                shard = cluster.ensure_shard('tar_m02aa')
                daemon = shard['daemon']
                host = shard['host']

                # Default off: _sync_species_traits_config caches False without redundant IPC.
                self.assertFalse(daemon._sync_species_traits_config())
                st_calls = [c for c in host.sandbox_calls if c and c[0] == 'species_traits']
                self.assertEqual(st_calls, [])

                # RCON set species_traits true clears cached sync and pushes ('species_traits', 1) live.
                res_on = cluster.execute_rcon('set species_traits true')
                self.assertTrue(res_on['ok'])
                self.assertTrue(daemon.config.species_traits)
                st_calls = [c for c in host.sandbox_calls if c and c[0] == 'species_traits']
                self.assertEqual(st_calls, [['species_traits', '1']])

                # Idempotent call does not re-send.
                self.assertTrue(daemon._sync_species_traits_config())
                self.assertEqual(len([c for c in host.sandbox_calls if c and c[0] == 'species_traits']), 1)

                # RCON toggle off pushes ('species_traits', 0).
                res_off = cluster.execute_rcon('set species_traits false')
                self.assertTrue(res_off['ok'])
                self.assertFalse(daemon.config.species_traits)
                st_calls = [c for c in host.sandbox_calls if c and c[0] == 'species_traits']
                self.assertEqual(st_calls, [['species_traits', '1'], ['species_traits', '0']])
            finally:
                cluster.shutdown()

    def test_race5_spec_and_cpp_constants_aligned(self):
        spec_text = (ROOT / 'docs' / 'specs' / 'race-5-species-gameplay-traits.md').read_text(encoding='utf-8')
        k2merge_h = (ROOT / 'engine' / 'include' / 'reone' / 'resource' / 'k2merge.h').read_text(encoding='utf-8')
        tactical_h = (ROOT / 'engine' / 'include' / 'reone' / 'game' / 'd20' / 'tacticalabilities.h').read_text(encoding='utf-8')
        coopgame_cpp = (ROOT / 'engine' / 'src' / 'libs' / 'game' / 'coopgame.cpp').read_text(encoding='utf-8')

        self.assertIn('id: RACE-5', spec_text)
        self.assertIn('constexpr int kOwnSpellRace5StartRow = 358;', k2merge_h)
        m_free = re.search(r"constexpr int kOwnSpellFirstFreeStringIndex = (\d+);", k2merge_h)
        self.assertIsNotNone(m_free)
        self.assertGreaterEqual(int(m_free.group(1)), 198)
        for name in ('kSpeciesLeonineAgility = 358', 'kSpeciesAggressive = 359', 'kSpeciesInkCloud = 360', 'kSpeciesFearsomeRoar = 361'):
            self.assertIn(name, tactical_h)
        self.assertRegex(coopgame_cpp, r'kotor-unscripted-2026\.12-mp\d+')


if __name__ == '__main__':
    unittest.main()
