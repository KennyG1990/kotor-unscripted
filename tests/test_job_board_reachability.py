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
from kotor_player2 import story_director as story_mod  # noqa: E402
from kotor_player2 import leads as leads_mod  # noqa: E402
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


if __name__ == '__main__':
    unittest.main()
