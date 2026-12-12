"""Tests for RAID-2: non-BiS raid drops, BoP Catalyst locks, tradeable Schematic Scrolls, and Trophies."""
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from kotor_player2 import flashpoint as fp_mod  # noqa: E402
from kotor_player2 import mmo_economy as econ_mod  # noqa: E402
from kotor_player2 import mmo_raids as raids_mod  # noqa: E402
from kotor_player2 import mmo_vendors as vendors_mod  # noqa: E402
from kotor_player2 import sandbox as sandbox_mod  # noqa: E402
from kotor_player2 import sandbox_server as sbx_srv  # noqa: E402
from test_launcher_server import _make_fake_mod_root  # noqa: E402
from test_mmo_vendors import _VendorFakeHost  # noqa: E402


class RaidLootSplitTest(unittest.TestCase):
    def _make_world(self, tmp_path: Path, zone_id: str = 'manm26aa', galaxy_mode: str = 'combined'):
        root = _make_fake_mod_root(tmp_path / 'mod')
        host = _VendorFakeHost()
        host.register_player('Revan', 7, credits=2000, level=50, items=[{'resref': 'g_w_lghtsbr06', 'name': 'Banned Saber', 'stack': 1, 'equipped': False}])
        host.register_player('Lyra', 8, credits=2000, level=50, items=[])
        hero, lyra = host.clients[0], host.clients[1]
        cfg = sbx_srv.SandboxServerConfig(zone_id=zone_id, bot_count=0, galaxy_mode=galaxy_mode).clean()
        daemon = sbx_srv.SandboxServerDaemon(root, host, tmp_path / 'srv', cfg, seed=19)
        daemon.initialize_world()
        return host, daemon, hero, lyra

    def test_all_raid_encounters_and_world_boss_never_drop_finished_bis(self):
        with tempfile.TemporaryDirectory() as tmp:
            for idx, enc in enumerate(('fp_enclave', 'raid_leviathan', 'raid_star_forge', 'raid_star_forge_hm', 'raid_ravager', 'raid_trayus', 'raid_revan')):
                sub = Path(tmp) / f'e_{idx}'
                zid = enc if enc in sandbox_mod.ZONE_BY_ID else 'raid_star_forge'
                host, daemon, hero, _ = self._make_world(sub, zone_id=zid)
                before = len(host.bags['Revan'])
                res = raids_mod.award_raid_rewards(daemon, hero, 'Revan', enc)
                granted = [it['resref'] for it in host.bags['Revan'][before:]]
                self.assertEqual(tuple(granted), res['items'])
                self.assertTrue(len(granted) >= 1, enc)
                self.assertFalse(any(econ_mod.is_raid_restricted(it) for it in granted), f'{enc} dropped BiS {granted}')
                self.assertTrue(res['trophy'], enc)
                self.assertTrue(res['title'], enc)
                self.assertTrue(res['schematic'], enc)
                if zid != 'fp_enclave':
                    self.assertTrue(len(res['catalysts']) >= 1, enc)

    def test_partial_delivery_only_records_confirmed_items(self):
        with tempfile.TemporaryDirectory() as tmp:
            host, daemon, hero, other = self._make_world(Path(tmp), zone_id='fp_enclave')
            planned = raids_mod.RAID_REWARD_TABLES['fp_enclave']['physical_k1']
            other_bag = list(host.bags['Lyra'])
            host.skip_grant_resrefs.add(planned[0])
            before = len(host.bags['Revan'])
            result = raids_mod.award_raid_rewards(daemon, hero, 'Revan', 'fp_enclave')
            actual = tuple(it['resref'] for it in host.bags['Revan'][before:])
            self.assertEqual(actual, planned[1:])
            self.assertEqual(result['items'], actual)
            self.assertEqual(result['unconfirmed_items'], planned[:1])
            player = daemon._ensure_player('Revan')
            self.assertEqual(tuple(player['uniques_earned']), actual)
            self.assertTrue(player['fp_enclave_mastery'])
            self.assertIn(result['trophy'], player['raid_trophies'])
            self.assertTrue(result['schematic'])
            self.assertEqual(host.bags['Lyra'], other_bag)

    def test_refused_world_boss_item_has_no_label(self):
        with tempfile.TemporaryDirectory() as tmp:
            host, daemon, hero, _ = self._make_world(Path(tmp))
            host.fail_next_grant_items = True
            before = list(host.bags['Revan'])
            result = raids_mod.award_world_boss_rewards(daemon, hero, 'Revan')
            self.assertFalse(result['item'])
            self.assertFalse(result['label'])
            self.assertTrue(result['trophy'])
            self.assertEqual(before, host.bags['Revan'])
            self.assertFalse(host.fail_next_grant_items)

    def test_mixed_party_preserves_clear_without_claiming_everyone_got_gear(self):
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as tmp:
            host, daemon, hero, other = self._make_world(Path(tmp), zone_id='fp_enclave')
            host.fail_next_grant_items = True
            daemon._callout = Mock()
            daemon._say = Mock()
            daemon.flashpoint._finish_flashpoint([hero, other])
            self.assertEqual(daemon.flashpoint.clears, 1)
            for name in ('Revan', 'Lyra'):
                self.assertEqual(daemon._ensure_player(name)['flashpoint_clears'], 1)
            self.assertEqual(len(daemon._ensure_player('Revan')['uniques_earned']), 1)
            self.assertEqual(len(daemon._ensure_player('Lyra')['uniques_earned']), 2)
            notes = [s for s in host.commands if 'unconfirmed' in s.lower()]
            self.assertEqual(len(notes), 1)
            self.assertTrue(notes[0].startswith('coopsandbox say_to 7 '))
            announced = str((daemon._say.call_args_list, daemon._callout.call_args_list))
            self.assertIn('FLASHPOINT CLEARED', announced)
            self.assertNotIn('vaulted', announced.lower())
            self.assertNotIn('chassis', announced.lower())

    def test_restricted_template_is_never_a_delivery(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            host, daemon, hero, _ = self._make_world(Path(tmp), zone_id='fp_enclave')
            forbidden, allowed = raids_mod.RAID_REWARD_TABLES['fp_enclave']['physical_k1']
            before = len(host.bags['Revan'])
            player = daemon._ensure_player('Revan')
            player['uniques_earned'] = ['prior']
            with patch.object(econ_mod, 'is_raid_restricted', side_effect=lambda tpl: tpl == forbidden):
                result = raids_mod.award_raid_rewards(daemon, hero, 'Revan', 'fp_enclave')
            self.assertEqual(result['items'], (allowed,))
            self.assertEqual(result['unconfirmed_items'], ())
            self.assertEqual(player['uniques_earned'], ['prior', allowed])
            self.assertEqual([row['resref'] for row in host.bags['Revan'][before:]], [allowed])

    def test_lost_private_notice_never_broadcasts_or_replays(self):
        with tempfile.TemporaryDirectory() as tmp:
            host, daemon, hero, other = self._make_world(Path(tmp), zone_id='fp_enclave')
            original = host.cmd
            notices = []
            def drop_notice(command):
                if command.startswith('coopsandbox say_to ') and 'unconfirmed' in command:
                    notices.append(command)
                    raise RuntimeError('offline')
                return original(command)

            host.cmd = drop_notice
            host.fail_next_grant_items = True
            daemon.flashpoint._finish_flashpoint([other, hero])
            self.assertEqual(len(notices), 1)
            self.assertTrue(notices[0].startswith('coopsandbox say_to 8 '))
            self.assertFalse(any('unconfirmed' in line for line in host.commands))
            self.assertEqual(len(daemon._ensure_player('Lyra')['uniques_earned']), 1)
            self.assertEqual(len(daemon._ensure_player('Revan')['uniques_earned']), 2)
            self.assertEqual(daemon.flashpoint.clears, 1)

    def test_notice_rechecks_identity_before_dispatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            host, daemon, hero, _ = self._make_world(Path(tmp))
            host.commands.clear()
            self.assertFalse(raids_mod.item_receipt.notify(daemon, hero, 'Absent', 'Do not broadcast'))
            self.assertFalse(raids_mod.item_receipt.notify(daemon, None, 'Revan', 'Missing'))
            self.assertFalse(host.commands)

    def test_duplicate_entry_does_not_send_twice(self):
        with tempfile.TemporaryDirectory() as tmp:
            host, daemon, hero, _ = self._make_world(Path(tmp))
            item = raids_mod.RAID_REWARD_TABLES['fp_enclave']['physical_k1'][0]
            before = len(host.bags['Revan'])
            result = raids_mod._deliver_gear(daemon, hero, 'Revan', [item, item, item.upper()])
            self.assertEqual(result, ((item,), ()))
            self.assertEqual(len(host.bags['Revan']), before + 1)

    def test_bop_catalysts_blocked_while_schematics_trade_and_consign_safely(self):
        with tempfile.TemporaryDirectory() as tmp:
            host, daemon, hero, lyra = self._make_world(Path(tmp), zone_id='manm26aa')
            daemon.craft_mgr.grant_catalyst('Revan', 'star_forge_alloy', 1)
            res = raids_mod.award_raid_rewards(daemon, hero, 'Revan', 'raid_star_forge')
            bp_id = res['schematic']

            # 1. BoP Catalysts strictly rejected from !trade, !sell, and MARKET-1
            self.assertTrue(econ_mod.is_raid_restricted('star_forge_alloy'))
            self.assertTrue(daemon.trade_mgr.open_trade('Revan', 'Lyra')[0])
            ok_cat, msg_cat = daemon.trade_mgr.add_item(daemon, hero, 'Revan', 'star_forge_alloy', 1)
            self.assertFalse(ok_cat)
            self.assertIn('Bind-on-Pickup', msg_cat)
            ok_vcat, _rr, msg_vcat, _meta = vendors_mod._take_marketable_asset(daemon, hero, 'Revan', '7', 'star_forge_alloy')
            self.assertFalse(ok_vcat)
            self.assertIn('Bind-on-Pickup', msg_vcat)

            # 2. Tradeable Schematic Scroll transfers atomically via !trade to Lyra
            ok_bp, msg_bp = daemon.trade_mgr.add_item(daemon, hero, 'Revan', bp_id, 1)
            self.assertTrue(ok_bp, msg_bp)
            self.assertTrue(daemon.trade_mgr.confirm(daemon, 'Revan', {'revan': hero, 'lyra': lyra})[0])
            ok_fin, msg_fin = daemon.trade_mgr.confirm(daemon, 'Lyra', {'revan': hero, 'lyra': lyra})
            self.assertTrue(ok_fin, msg_fin)
            self.assertEqual(daemon.craft_mgr.data['players']['lyra']['schematic_scrolls'].get(bp_id), 1)
            self.assertNotIn(bp_id, daemon.craft_mgr.data['players']['revan'].get('schematic_scrolls', {}))

            # 3. Learning schematic unlocks variant; spare duplicate refuses cleanly & supports salvage (< buy cap)
            ok_learn, _ = daemon.craft_mgr.learn_schematic_scroll('Lyra', bp_id)
            self.assertTrue(ok_learn)
            daemon.craft_mgr.grant_schematic_scroll('Lyra', bp_id, 2)
            ok_dup, msg_dup = daemon.craft_mgr.learn_schematic_scroll('Lyra', bp_id)
            self.assertFalse(ok_dup)
            self.assertIn('already learned', msg_dup)

            # Consign 1 spare on MARKET-1 & buy back cleanly, salvage the other
            ok_r, msg_r = daemon.vendor_mgr.rent_shelf(daemon, lyra, 'Lyra', now_ts=95.0)
            self.assertTrue(ok_r, msg_r)
            ok_c, msg_c = daemon.vendor_mgr.consign_item(daemon, lyra, 'Lyra', bp_id, 400, now_ts=100.0)
            self.assertTrue(ok_c, msg_c)
            self.assertGreaterEqual(len(daemon.vendor_mgr.data['listings']), 1)
            lid = list(daemon.vendor_mgr.data['listings'].keys())[-1]
            ok_b, msg_b = daemon.vendor_mgr.buy_from_vendor(daemon, hero, 'Revan', lid, now_ts=105.0)
            self.assertTrue(ok_b, msg_b)
            self.assertEqual(daemon.craft_mgr.data['players']['revan']['schematic_scrolls'].get(bp_id), 1)
            ok_sal, _ = daemon.craft_mgr.salvage_schematic_scroll(daemon, lyra, 'Lyra', bp_id)
            self.assertTrue(ok_sal)


if __name__ == '__main__':
    unittest.main()
