from pathlib import Path
import struct
import unittest

from kotor_player2 import (
    dynamic_quests as dq_mod,
    flashpoint as fp_mod,
    sandbox as sandbox_mod,
    sandbox_server as srv_mod,
)


ROOT = Path(__file__).resolve().parents[1]


def _load_key_resrefs(key_path: Path, res_type: int) -> set[str]:
    data = key_path.read_bytes()
    _, key_count, _, key_off = struct.unpack_from('<IIII', data, 8)
    out = set()
    for i in range(key_count):
        off = key_off + i * 22
        rtype = struct.unpack_from('<H', data, off + 16)[0]
        if rtype == res_type:
            out.add(data[off:off + 16].split(b'\x00', 1)[0].decode('latin1').lower())
    return out


class All39ZonesIntegrityTests(unittest.TestCase):
    def test_exact_39_zone_inventory_and_ebon_hawk_reachability(self):
        self.assertEqual(len(sandbox_mod.SANDBOX_ZONES), 53)
        self.assertEqual(sum(1 for z in sandbox_mod.SANDBOX_ZONES if z.game_id == 'k1'), 37)
        self.assertEqual(sum(1 for z in sandbox_mod.SANDBOX_ZONES if z.game_id == 'k2'), 16)
        for z in sandbox_mod.SANDBOX_ZONES:
            if z.zone_id == sandbox_mod.EBON_HAWK_ZONE_ID:
                continue
            sp = sandbox_mod.PLANET_SPACEPORT.get(z.planet, '')
            out_ok = sandbox_mod.validate_travel_route(z.zone_id, sandbox_mod.EBON_HAWK_ZONE_ID)[0] or (
                bool(sp)
                and sandbox_mod.validate_travel_route(z.zone_id, sp)[0]
                and sandbox_mod.validate_travel_route(sp, sandbox_mod.EBON_HAWK_ZONE_ID)[0]
            )
            in_ok = sandbox_mod.validate_travel_route(sandbox_mod.EBON_HAWK_ZONE_ID, z.zone_id)[0] or (
                bool(sp)
                and sandbox_mod.validate_travel_route(sandbox_mod.EBON_HAWK_ZONE_ID, sp)[0]
                and sandbox_mod.validate_travel_route(sp, z.zone_id)[0]
            )
            self.assertTrue(out_ok, f'Stranded zone without Ebon Hawk return: {z.zone_id}')
            self.assertTrue(in_ok, f'Unreachable zone from Ebon Hawk: {z.zone_id}')

    def test_all_boss_camp_loot_and_quest_blueprints_exist_in_chitin_keys(self):
        k1_key = ROOT / 'test-install' / 'chitin.key'
        k2_key = ROOT / 'games' / 'k2' / 'chitin.key'
        if not (k1_key.is_file() and k2_key.is_file()):
            self.skipTest('Local K1/K2 test-install chitin.key not present')
        k1_utc = _load_key_resrefs(k1_key, 2027)
        k2_utc = _load_key_resrefs(k2_key, 2027)
        k1_uti = _load_key_resrefs(k1_key, 2025)
        k2_uti = _load_key_resrefs(k2_key, 2025)

        for zid, boss in srv_mod.BOSS_BY_ZONE.items():
            z = sandbox_mod.ZONE_BY_ID[zid]
            pool = k2_utc if z.game_id == 'k2' else k1_utc
            self.assertIn(boss[1].lower(), pool, f'{zid} boss {boss[1]}')
            self.assertIn(boss[2].lower(), pool, f'{zid} add {boss[2]}')

        for zid, arena in srv_mod.ARENA_CHALLENGER_BY_ZONE.items():
            z = sandbox_mod.ZONE_BY_ID[zid]
            self.assertFalse(z.is_safe_zone, f'{zid} arena challenge must not be in a safe zone')
            pool = k2_utc if z.game_id == 'k2' else k1_utc
            self.assertIn(arena[1].lower(), pool, f'{zid} arena {arena[1]}')
            self.assertIn(arena[2].lower(), pool, f'{zid} arena add {arena[2]}')

        for zid, camps in srv_mod.CAMP_BLUEPRINTS_BY_ZONE.items():
            z = sandbox_mod.ZONE_BY_ID[zid]
            pool = k2_utc if z.game_id == 'k2' else k1_utc
            for camp in camps:
                for tpl in camp['templates']:
                    self.assertIn(tpl.lower(), pool, f'{zid} camp {tpl}')

        all_utc = k1_utc | k2_utc
        for pl, flavor in dq_mod.PLANET_FLAVOR.items():
            self.assertIn(flavor['broker_tpl'].lower(), all_utc, f'{pl} broker')
            for sname, _title, stpl in flavor['suspects']:
                self.assertIn(stpl.lower(), all_utc, f'{pl} suspect {sname}: {stpl}')

        for tpl, _lbl in srv_mod.CHEST_LOOT_TABLE:
            self.assertIn(tpl.lower(), k1_uti)
        for tpl, _lbl in srv_mod.K2_CHEST_LOOT_TABLE:
            self.assertIn(tpl.lower(), k2_uti)
        for items in srv_mod.STARTER_KITS.values():
            for tpl in items:
                self.assertIn(tpl.lower(), k1_uti)
        for items in srv_mod.K2_STARTER_KITS.values():
            for tpl in items:
                self.assertIn(tpl.lower(), k2_uti)

        # Verify fixed K2 Trayus Core saber reward exists in K2 chitin.key
        self.assertIn('g_w_drkjdisbr001', k2_uti)

    def test_hub_terminals_spawn_on_402dxn_even_with_transient_hostiles(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            class _MinHost:
                def cmd(self, _): return {'ok': True}
                def state(self, _): return {'nearby': []}
            cfg = srv_mod.SandboxServerConfig(zone_id='402dxn', server_name='DxnHubTest', galaxy_mode='combined')
            daemon = srv_mod.SandboxServerDaemon(ROOT, _MinHost(), Path(td), cfg, seed=1)
            daemon._zone_has_default_hostiles = True
            daemon._spawn_placeable_terminal = lambda plc, tag, role, pos, name, **kw: daemon.terminals.setdefault(role, {'id': 500 + len(daemon.terminals), 'role': role, 'pos': pos})
            daemon._spawn_hub_terminals((19.0, 28.0, -1.2), [], safe_zone_active=False)
            self.assertIn('ops_board', daemon.terminals)
            self.assertIn('kolto_tank', daemon.terminals)
            self.assertIn('local_transit', daemon.terminals)


if __name__ == '__main__':
    unittest.main()
