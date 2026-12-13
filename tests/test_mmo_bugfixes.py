from __future__ import annotations

import base64
import json
from pathlib import Path
import tempfile
import unittest

from kotor_player2 import mmo_comlink as comlink_mod
from kotor_player2 import mmo_economy as econ_mod
from kotor_player2 import mmo_social as social_mod
from kotor_player2 import sandbox_server as srv_mod
from kotor_player2 import settings_page

ROOT = Path(__file__).resolve().parents[1]


class _BugHuntFakeHost:
    def __init__(self, *, zone_game_id: str = 'k1'):
        self.zone_game_id = zone_game_id
        self.commands: list[str] = []
        self.granted: list[tuple[str, int, str]] = []
        self.wallets: dict[str, int] = {'1': 500}
        self.bags: dict[str, list[dict]] = {'1': []}
        self.menus: list[tuple[int, dict, list]] = []
        self.clients = [
            {
                'id': 1,
                'name': 'Revan',
                'guest': {'id': 201, 'name': 'Revan', 'level': 10, 'credits': 500, 'position': [0.0, 0.0, 0.0]},
            }
        ]
        self.force_partial_take_removed: int | None = None

    def cmd(self, text):
        s = str(text)
        self.commands.append(s)
        if s.startswith('coopsandbox vault_export '):
            data = json.dumps([self.wallets['1'], self.bags['1']]).encode()
            record = dict(name='Revan', token='123', b64=base64.b64encode(data).decode())
            return dict(ok=True, output=[json.dumps(dict(ok=True, players=[record]))])
        if s.startswith('coopsandbox inventory '):
            tref = s.split()[2]
            return {
                'ok': True,
                'output': [json.dumps({'ok': True, 'guest': 'Revan', 'clientId': 1, 'bankItems': True, 'credits': self.wallets.get(tref, 0), 'items': list(self.bags.get(tref, ()))})],
            }
        if s.startswith('coopsandbox grant '):
            parts = s.split()
            tref, cr, tpl = parts[2], int(parts[4]), parts[5]
            self.wallets[tref] = self.wallets.get(tref, 0) + cr
            added = []
            if tpl != '-':
                for item_rr in tpl.split(','):
                    self.bags.setdefault(tref, []).append({'resref': item_rr, 'name': item_rr, 'stack': 1, 'equipped': False})
                    added.append(item_rr)
            self.granted.append((tref, cr, tpl))
            return {'ok': True, 'output': [json.dumps({'ok': True, 'guest': 'Revan', 'credits': self.wallets[tref], 'items': added, 'skipped': []})]}
        if s.startswith('coopsandbox take_item '):
            parts = s.split()
            tref, rr, qty = parts[2], parts[3].lower(), int(parts[4])
            if self.force_partial_take_removed is not None:
                rem = self.force_partial_take_removed
                self.force_partial_take_removed = None
                bag = self.bags.get(tref, [])
                actually_removed = 0
                for idx in range(len(bag) - 1, -1, -1):
                    if actually_removed >= rem:
                        break
                    if bag[idx]['resref'].lower() == rr and not bag[idx].get('equipped'):
                        bag.pop(idx)
                        actually_removed += 1
                return {'ok': True, 'output': [json.dumps({'ok': True, 'guest': 'Revan', 'resref': rr, 'removed': actually_removed})]}
            bag = self.bags.get(tref, [])
            removed = 0
            for idx in range(len(bag) - 1, -1, -1):
                if removed >= qty:
                    break
                if bag[idx]['resref'].lower() == rr and not bag[idx].get('equipped'):
                    bag.pop(idx)
                    removed += 1
            return {'ok': True, 'output': [json.dumps({'ok': True, 'guest': 'Revan', 'resref': rr, 'removed': removed})]}
        if s.startswith('coopsandbox '):
            return {'ok': True, 'output': [json.dumps({'ok': True})]}
        return {'ok': True}

    def state(self, what):
        if what == 'netstatus':
            return {'clients': list(self.clients)}
        return {}


class MmoBugfixTests(unittest.TestCase):
    def _make_daemon(self, tmpdir: Path, zone_id: str = 'tar_m02aa', galaxy_mode: str = 'combined'):
        host = _BugHuntFakeHost()
        cfg = srv_mod.SandboxServerConfig(zone_id=zone_id, galaxy_mode=galaxy_mode, bot_count=0).clean()
        daemon = srv_mod.SandboxServerDaemon(ROOT, host, tmpdir, cfg, seed=7)
        daemon._say = lambda _txt: None
        daemon._say_to_player = lambda _p, _g, _t: None
        orig_menu = daemon.send_remote_menu

        def _cap_menu(cid, spec, actions=()):
            host.menus.append((cid, spec, list(actions)))
            return orig_menu(cid, spec, actions)

        daemon.send_remote_menu = _cap_menu
        return host, daemon

    def test_mmo_bug_1_comlink_pagination_sell_clamp_and_kolto_label(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td))
            g1 = host.clients[0]

            # Character Services lists accurate Kolto Supply Crate (200 cr) instead of "(Free)"
            self.assertTrue(comlink_mod.open_character_menu(daemon, 1, 'Revan', g1))
            char_spec = host.menus[-1][1]
            settings_page._validate_spec(char_spec)
            self.assertIn('200 cr', char_spec['rows'][2])
            self.assertNotIn('Free', char_spec['rows'][2])

            # Shop tier 1 page 0 offers items 1..4 + More Items, page 1 exposes 5th item (belt1) + Tier 2 jump
            self.assertTrue(comlink_mod.open_shop_tier_menu(daemon, 1, 'Revan', g1, 1, page=0))
            p0_spec, p0_actions = host.menus[-1][1], host.menus[-1][2]
            settings_page._validate_spec(p0_spec)
            self.assertEqual(len(p0_spec['rows']), 5)
            self.assertIn('More Items', p0_spec['rows'][4])

            p0_actions[4]()  # Click page 2
            p1_spec = host.menus[-1][1]
            settings_page._validate_spec(p1_spec)
            self.assertIn('Adrenaline Stim Belt', p1_spec['rows'][0])
            self.assertIn('Tier 2', p1_spec['rows'][-1])

            # Negative/edge: open_sell_menu past final page clamps back to last populated page
            host.bags['1'] = [
                {'resref': 'g_i_medeqpmnt01', 'name': 'Medpac', 'stack': 1, 'equipped': False},
                {'resref': 'g_w_vbroswrd01', 'name': 'Vibroblade', 'stack': 1, 'equipped': False},
            ]
            self.assertTrue(comlink_mod.open_sell_menu(daemon, 1, 'Revan', g1, page=3))
            sell_spec = host.menus[-1][1]
            settings_page._validate_spec(sell_spec)
            self.assertIn('Sell Medpac', sell_spec['rows'][0])
            self.assertIn('Sell Vibroblade', sell_spec['rows'][1])

    def test_mmo_bug_2_partial_take_item_rolls_back_in_sell_and_bank(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td))
            g1 = host.clients[0]
            host.bags['1'] = [
                {'resref': 'g_i_medeqpmnt01', 'name': 'Medpac', 'stack': 1, 'equipped': False},
                {'resref': 'g_i_medeqpmnt01', 'name': 'Medpac', 'stack': 1, 'equipped': False},
            ]

            # Sell 2 when engine can only remove 1 -> must refund the 1 removed item!
            host.force_partial_take_removed = 1
            ok, msg = econ_mod.sell_item(daemon, g1, 'Revan', 'medpac', count=2)
            self.assertFalse(ok)
            self.assertIn('rolled back', msg)
            self.assertEqual(len(host.bags['1']), 2)
            self.assertEqual(host.wallets['1'], 500)

            # Bank deposit 2 when engine only removes 1 -> must refund the 1 removed item and credit nothing to vault!
            host.force_partial_take_removed = 1
            ok, msg = econ_mod.bank_deposit(daemon, g1, 'Revan', 'medpac', count=2)
            self.assertFalse(ok)
            self.assertIn('rolled back', msg)
            self.assertEqual(len(host.bags['1']), 2)
            self.assertEqual(daemon._ensure_player('Revan').get('bank_items', []), [])

    def test_mmo_bug_3_guild_cross_shard_invites_and_member_cap(self):
        with tempfile.TemporaryDirectory() as td:
            tpath = Path(td)
            gm_shard_a = social_mod.GuildManager(tpath)
            gm_shard_b = social_mod.GuildManager(tpath)

            ok, msg = gm_shard_a.create('Carth', 'ORDO', 'Clan Ordo')
            self.assertTrue(ok, msg)
            ok, msg = gm_shard_a.invite('Carth', 'Bastila')
            self.assertTrue(ok, msg)

            # Separate GuildManager instance (Shard B) reads persisted invite cleanly
            ok, msg = gm_shard_b.accept('Bastila')
            self.assertTrue(ok, msg)
            self.assertEqual(gm_shard_b.guild_of('Bastila')['tag'], 'ORDO')

            # Negative: enforce MAX_GUILD_MEMBERS inside accept() when guild fills up before acceptance
            ok, msg = gm_shard_a.invite('Carth', 'LateJoiner')
            self.assertTrue(ok, msg)
            gm_shard_a._load_unlocked()
            gm_shard_a.guilds['ORDO']['members'] = [f'Member{i}' for i in range(social_mod.MAX_GUILD_MEMBERS)]
            gm_shard_a._save_unlocked()

            ok, msg = gm_shard_b.accept('LateJoiner')
            self.assertFalse(ok)
            self.assertIn('full', msg)

    def test_mmo_bug_4_kolto_zero_credit_guard_and_k2_crystal(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td), zone_id='tar_m02aa')
            g1 = host.clients[0]

            # Negative: stale server_credits=999 must NOT let a 0-credit live player pass!
            daemon._ensure_player('Revan')['server_credits'] = 999
            host.wallets['1'] = 0
            g1['guest']['credits'] = 0
            host.bags['1'] = []
            self.assertFalse(daemon._buy_kolto_crystal('Revan', g1))
            self.assertEqual(host.bags['1'], [])

            # Positive in K2 zone (401dxn): deducts 200 cr and grants u_l_crys_01
            host2, daemon2 = self._make_daemon(Path(td) / 'k2', zone_id='401dxn', galaxy_mode='combined')
            g2 = host2.clients[0]
            host2.wallets['1'] = 500
            self.assertTrue(daemon2._buy_kolto_crystal('Revan', g2))
            self.assertEqual(host2.wallets['1'], 300)
            granted_tpls = [it['resref'] for it in host2.bags['1']]
            self.assertIn('g_i_medeqpmnt02', granted_tpls)
            self.assertIn('u_l_crys_01', granted_tpls)


if __name__ == '__main__':
    unittest.main()
