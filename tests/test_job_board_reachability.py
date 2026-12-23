"""Reachability and word-only place formatting checks for job board contracts (#267)."""
from __future__ import annotations

import random
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / 'tests'):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from kotor_player2 import sandbox as sandbox_mod  # noqa: E402
from kotor_player2 import sandbox_server as sbx_srv  # noqa: E402
from kotor_player2 import story_director as story_mod  # noqa: E402
from kotor_player2 import leads as leads_mod  # noqa: E402
from test_dynamic_quests_and_origins import ChatCapableHost, _OfflineAiRouter  # noqa: E402
from test_launcher_server import _make_fake_mod_root  # noqa: E402
from test_leads import _boot  # noqa: E402

ZONE_ID_RE = re.compile(r'\b(?:[a-z]{3}_m\d\d[a-z]{2}|\d{3}[a-z]{3})\b', re.IGNORECASE)


class JobBoardReachabilityTests(unittest.TestCase):
    def test_level_3_anchorhead_offers_exclude_dune_sea_and_show_reachables_at_12(self):
        tatooine_hub = sandbox_mod.ZONE_BY_ID['tat_m17aa']
        prec = {'name': 'Tessa'}
        low_offers = story_mod.StoryDirector.compose_offers_for_player(
            prec,
            tatooine_hub,
            player_name='Tessa',
            player_level=3,
            planet_hunting_zone='tat_m18aa',
            rng=random.Random(7),
            galaxy_mode='k1',
        )
        self.assertTrue(low_offers)
        for off in low_offers:
            self.assertNotEqual(off.get('target_zone'), 'tat_m18aa')
            self.assertTrue(leads_mod.zone_reachable(off.get('target_zone'), 3, 'k1'))

        high_offers = story_mod.StoryDirector.compose_offers_for_player(
            {'name': 'Tessa'},
            tatooine_hub,
            player_name='Tessa',
            player_level=12,
            planet_hunting_zone='tat_m18aa',
            rng=random.Random(7),
            galaxy_mode='k1',
        )
        self.assertTrue(any(off.get('target_zone') == 'tat_m18aa' for off in high_offers))

    def test_job_board_hides_dune_sea_for_level_3_and_shows_words_when_12(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host, _clock = _boot(Path(tmp), 'tat_m17aa', level=3)
            board = daemon.terminals['job_board']
            menus = []
            daemon.send_remote_menu = lambda cid, spec, acts, **k: menus.append((spec, acts)) or True
            daemon.board_offers = [
                dict(qid='b1', title='Bounty: Sand-Skiff Killer Marok', target_zone='tat_m18aa', archetype='bounty_execution'),
                dict(qid='m1', title='Mediate: Water Guild vs Czerka', target_zone='tat_m17aa', archetype='faction_diplomacy_mediation'),
            ]
            daemon._poll_interactions(host.clients, {}, 0.0, polled_events=[
                dict(clientId=7, player='Aria', role='job_board', targetId=int(board['id']))])
            rows_lv3 = menus[-1][0]['rows']
            self.assertIn('1. Mediate: Water Guild vs Czerka - here', rows_lv3)
            self.assertFalse(any('Marok' in r or 'Dune Sea' in r for r in rows_lv3), rows_lv3)
            self.assertFalse([r for r in rows_lv3 if ZONE_ID_RE.search(r)], rows_lv3)

            # Once level 12 (within reach of tat_m18aa), the Dune Sea contract is shown in plain words.
            host.clients[0]['guest']['level'] = 12
            daemon._poll_interactions(host.clients, {}, 0.0, polled_events=[
                dict(clientId=7, player='Aria', role='job_board', targetId=int(board['id']))])
            rows_lv12 = menus[-1][0]['rows']
            self.assertIn('1. Bounty: Sand-Skiff Killer Marok - Dune Sea', rows_lv12)
            self.assertFalse([r for r in rows_lv12 if ZONE_ID_RE.search(r)], rows_lv12)

    def test_job_board_fallback_in_out_of_reach_zone_marks_dangerous_without_zone_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host, _clock = _boot(Path(tmp), 'tat_m17aa', level=3)
            daemon.zone = sandbox_mod.ZONE_BY_ID['tat_m18aa']
            board = daemon.terminals['job_board']
            menus = []
            daemon.send_remote_menu = lambda cid, spec, acts, **k: menus.append((spec, acts)) or True
            daemon.board_offers = [
                dict(qid='b1', title='Bounty: Sand-Skiff Killer Marok', target_zone='tat_m18aa', archetype='bounty_execution'),
            ]
            daemon._poll_interactions(host.clients, {}, 0.0, polled_events=[
                dict(clientId=7, player='Aria', role='job_board', targetId=int(board['id']))])
            rows = menus[-1][0]['rows']
            self.assertEqual(rows[0], '1. Bounty: Sand-Skiff Killer Marok - here, dangerous')
            self.assertFalse([r for r in rows if ZONE_ID_RE.search(r)], rows)

    def test_k2_combined_offers_notice_lead_and_dossier_fallback_reach_hunting_zone(self):
        dxun_hq = sandbox_mod.ZONE_BY_ID['402dxn']
        for gm in ('combined', ''):
            offers_hi = story_mod.StoryDirector.compose_offers_for_player(
                {'name': 'Vorn'},
                dxun_hq,
                player_name='Vorn',
                player_level=38,
                planet_hunting_zone='401dxn',
                rng=random.Random(11),
                galaxy_mode=gm,
            )
            self.assertTrue(any(off.get('target_zone') == '401dxn' for off in offers_hi), (gm, offers_hi))

        offers_lo = story_mod.StoryDirector.compose_offers_for_player(
            {'name': 'Vorn'},
            dxun_hq,
            player_name='Vorn',
            player_level=5,
            planet_hunting_zone='401dxn',
            rng=random.Random(11),
            galaxy_mode='combined',
        )
        self.assertTrue(offers_lo)
        for off in offers_lo:
            self.assertEqual(off.get('target_zone'), '402dxn', offers_lo)

        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            k1_mods = root / 'test-install' / 'modules'
            k2_mods = root / 'games' / 'k2' / 'modules'
            k1_mods.mkdir(parents=True, exist_ok=True)
            k2_mods.mkdir(parents=True, exist_ok=True)
            (k1_mods / 'tar_m02aa.rim').write_bytes(b'RIM ')
            for zid in ('401dxn', '402dxn'):
                (k2_mods / f'{zid}.rim').write_bytes(b'RIM ')
            host = ChatCapableHost(module='402dxn')
            host.add_client(7, 'Vorn', [10.0, 20.0, 0.0], credits=500, level=38)
            cfg = sbx_srv.SandboxServerConfig(
                zone_id='402dxn', galaxy_mode='combined', bot_count=0, jedi_unlock_level=8,
            ).clean()
            daemon = sbx_srv.SandboxServerDaemon(
                root, host, Path(tmp) / 'srv', cfg, ai_router=_OfflineAiRouter(), seed=17,
            )
            daemon.initialize_world()
            daemon.step()

            broker = daemon.terminals['job_board']
            lead = daemon._notice_lead('Vorn', host.clients[0], broker, 38, 120.0, 'work:notice:401dxn')
            self.assertIsNotNone(lead)
            self.assertEqual(lead.get('notice_zone'), '401dxn', lead)

            daemon.board_offers = []
            dossier = story_mod.build_npc_ground_truth_dossier(
                daemon, {'id': 99, 'name': 'Kelborn', 'role': 'quest_broker'}, 'Vorn', host.clients[0], 'What work?',
            )
            self.assertIsInstance(dossier, dict)
            self.assertTrue(any(o.get('target_zone') == '401dxn' for o in daemon.board_offers), daemon.board_offers)


if __name__ == '__main__':
    unittest.main()
