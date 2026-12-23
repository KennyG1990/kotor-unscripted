"""Tests for RACE-6 Phase 1 playable Selkath Tier 3 creature model, traits, and gates."""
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


class _FakeSelkathHost(FakeDedicatedHost):
    def __init__(self, module='danm13'):
        super().__init__(module=module)
        self.species_sets = []

    def cmd(self, command):
        q = str(command or '').strip()
        if q.startswith('coopsandbox '):
            parts = q.split()[1:]
            if parts and parts[0].lower() == 'set_species' and len(parts) >= 3:
                self.commands.append(command)
                self.species_sets.append(parts)
                return dict(ok=True, output=[json.dumps({
                    'ok': True,
                    'player': parts[1],
                    'species': parts[2].lower(),
                    'tier': 3 if parts[2].lower() == 'selkath' else 1,
                })])
        return super().cmd(command)


class Race6Tier3SelkathTests(unittest.TestCase):
    def test_race6_constants_catalog_and_exclusions_aligned(self):
        species_h = (ROOT / 'engine' / 'include' / 'reone' / 'game' / 'species.h').read_text(encoding='utf-8')
        species_cpp = (ROOT / 'engine' / 'src' / 'libs' / 'game' / 'species.cpp').read_text(encoding='utf-8')
        traits_cpp = (ROOT / 'engine' / 'src' / 'libs' / 'game' / 'd20' / 'speciestraits.cpp').read_text(encoding='utf-8')
        k2merge_h = (ROOT / 'engine' / 'include' / 'reone' / 'resource' / 'k2merge.h').read_text(encoding='utf-8')
        tactical_h = (ROOT / 'engine' / 'include' / 'reone' / 'game' / 'd20' / 'tacticalabilities.h').read_text(encoding='utf-8')
        coopgame_cpp = (ROOT / 'engine' / 'src' / 'libs' / 'game' / 'coopgame.cpp').read_text(encoding='utf-8')
        spec_text = (ROOT / 'docs' / 'specs' / 'race-6-new-playable-species-on-existing-models.md').read_text(encoding='utf-8')

        self.assertIn('Tier3CreatureModel = 3', species_h)
        self.assertIn('bool nonForceOnly {false};', species_h)
        self.assertIn('"selkath", "Selkath", SpeciesTier::Tier3CreatureModel', species_cpp)
        self.assertIn('"n_selkath", "n_selkath"', species_cpp)
        self.assertIn('"selkath",', traits_cpp)
        self.assertIn('constexpr int kOwnSpellRace6StartRow = 362;', k2merge_h)
        self.assertIn('kSpeciesVenomousClaws = 362', tactical_h)
        self.assertIn('kLastSpeciesAbility = kSpeciesVenomousClaws', tactical_h)
        self.assertIn('kotor-unscripted-2026.12-mp15', coopgame_cpp)
        self.assertIn('id: RACE-6', spec_text)

        # Failed / unapproved Phase 0 candidates must not exist in buildSpeciesCatalog()
        catalog_ids = re.findall(r'list\.push_back\(\{\s*"([a-z0-9_]+)"', species_cpp)
        self.assertEqual(len(catalog_ids), 24)
        self.assertIn('selkath', catalog_ids)
        for excluded in ('ithorian', 'jawa', 'gamorrean', 'hk47', 'drdprot', 'drdwar'):
            self.assertNotIn(excluded, catalog_ids)

    def test_set_species_selkath_host_roundtrip_mock(self):
        with tempfile.TemporaryDirectory() as td:
            root = _make_fake_mod_root(Path(td))

            def spawner(shard_cfg, shard_dir):
                h = _FakeSelkathHost(module=sbx_clu._module_for_zone(shard_cfg.zone_id))
                return dict(proc=None, host=h, log_handle=None, runtime_dir=shard_dir, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(
                zone_id='danm13',
                port=29820,
                max_players=8,
                shard_port_span=4,
                bot_count=0,
                species_traits=True,
            ).clean()
            cluster = sbx_clu.SandboxClusterCoordinator(
                root, Path(td) / 'cluster', cfg, shard_spawner=spawner, loopback_only=True,
            )
            try:
                shard = cluster.ensure_shard('danm13')
                resp = shard['host'].cmd('coopsandbox set_species Alice selkath 1')
                self.assertTrue(resp['ok'])
                payload = json.loads(resp['output'][0])
                self.assertEqual(payload['species'], 'selkath')
                self.assertEqual(payload['tier'], 3)
            finally:
                cluster.shutdown()


if __name__ == '__main__':
    unittest.main()
