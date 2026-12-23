"""Unit & integration tests for PROG-2 Phase 1 (SW5e Destiny & Destiny Points: kotor_player2/destiny.py)."""
import base64
import json
from pathlib import Path
import random
import tempfile
import unittest

from kotor_player2 import (
    destiny as destiny_mod,
    mmo_comlink as comlink_mod,
    sandbox_server as sbx_srv,
    settings_page,
    story_director as story_mod,
)

ROOT = Path(__file__).resolve().parents[1]


class _DestinyFakeHost:
    def __init__(self, *, level: int = 5, awakened: bool = True):
        self.commands = []
        self.said = []
        self.chat_inbox = []
        self.menus = []
        self.clients = [
            dict(
                id=7,
                name='Kaelen',
                guest=dict(
                    id=100,
                    name='Kaelen',
                    level=level,
                    credits=1200,
                    class_id=4 if awakened else 0,
                    classes=[{'class': 4 if awakened else 0, 'level': level}],
                ),
            )
        ]

    def state(self, what=None):
        if what == 'netstatus':
            return dict(clients=list(self.clients))
        if what == 'dumpstate 1000':
            return dict(module='tar_m02aa', leader=1, player=1, leaderPos=[0.0, 0.0, 0.0], objs=[])
        return {}

    def cmd(self, line):
        txt = str(line)
        self.commands.append(txt)
        if txt.startswith('coopchat'):
            lines = list(self.chat_inbox)
            self.chat_inbox.clear()
            return dict(output=lines)
        if txt.startswith('coopsay '):
            self.said.append(txt[len('coopsay '):])
            return dict(ok=True)
        if txt.startswith('coopsandbox '):
            return dict(ok=True, output=[json.dumps(self.json(txt))])
        return dict(output=[])

    def json(self, what):
        parts = str(what).split()
        if parts[:1] != ['coopsandbox'] or len(parts) < 2:
            return {}
        op = parts[1]
        if op == 'chat_poll':
            lines = list(self.chat_inbox)
            self.chat_inbox.clear()
            return dict(ok=True, messages=lines)
        if op == 'send_menu':
            raw = base64.b64decode(parts[3]).decode('utf-8')
            self.menus.append((int(parts[2]), json.loads(raw)))
            return dict(ok=True)
        return dict(ok=True)


def _make_daemon(tmp_dir, *, level: int = 5, awakened: bool = True):
    cfg = sbx_srv.SandboxServerConfig(
        galaxy_mode='combined',
        zone_id='tar_m02aa',
        bot_count=0,
    ).clean()
    host = _DestinyFakeHost(level=level, awakened=awakened)
    daemon = sbx_srv.SandboxServerDaemon(
        ROOT,
        host,
        Path(tmp_dir),
        cfg,
        seed=42,
    )
    return daemon, host


class DestinyTests(unittest.TestCase):
    def test_catalog_gates_and_host_authority_rejections(self):
        self.assertEqual(len(destiny_mod.DESTINIES), 8)
        self.assertEqual(len(destiny_mod.ACTIVE_DESTINIES), 5)
        self.assertIsNone(destiny_mod.resolve_destiny('creation'))

        for held_id in ('discovery', 'liberation', 'rescue'):
            res = destiny_mod.choose_destiny({}, held_id, level=5)
            self.assertFalse(res['ok'])
            self.assertEqual(res['reason'], 'awaiting_story1_deed_kind')

        # Level-3 gate, unknown id, double choose, companion & guest rejections
        low = destiny_mod.choose_destiny({}, 'champion', level=2)
        self.assertFalse(low['ok'])
        self.assertEqual(low['reason'], 'level_too_low')

        comp = destiny_mod.choose_destiny({}, 'champion', level=5, is_companion=True)
        self.assertFalse(comp['ok'])
        self.assertEqual(comp['reason'], 'companion_disallowed')

        guest = destiny_mod.choose_destiny({}, 'champion', level=5, guest_origin=True)
        self.assertFalse(guest['ok'])
        self.assertEqual(guest['reason'], 'guest_disallowed')

        unk = destiny_mod.choose_destiny({}, 'emperors_hand', level=5)
        self.assertFalse(unk['ok'])
        self.assertEqual(unk['reason'], 'unknown_destiny')

        prec = {}
        ok_res = destiny_mod.choose_destiny(prec, 'Champion', level=3)
        self.assertTrue(ok_res['ok'])
        self.assertEqual(prec['destiny']['id'], 'champion')
        self.assertIsNone(destiny_mod.engine_op_args({}, 7))
        self.assertEqual(destiny_mod.engine_op_args(prec, 7), ('7', 0, 0, 0))

        again = destiny_mod.choose_destiny(prec, 'destruction', level=5)
        self.assertFalse(again['ok'])
        self.assertEqual(again['reason'], 'already_chosen')

        # Companions, companion moments, and guests cannot award or spend
        self.assertEqual(destiny_mod.award(prec, is_companion=True)['reason'], 'companion_disallowed')
        self.assertEqual(destiny_mod.award(prec, companion_moment=True)['reason'], 'companion_moment_disallowed')
        self.assertEqual(destiny_mod.award(prec, guest_origin=True)['reason'], 'guest_disallowed')
        self.assertEqual(destiny_mod.spend(prec, 'self', is_companion=True)['reason'], 'companion_disallowed')
        self.assertEqual(destiny_mod.spend(prec, 'self', guest_origin=True)['reason'], 'guest_disallowed')
        self.assertFalse(prec['destiny']['point'])

    def test_point_enemy_point_state_machine_and_deed_mapping(self):
        prec = {}
        self.assertTrue(destiny_mod.choose_destiny(prec, 'redemption', level=4)['ok'])
        self.assertEqual(destiny_mod.deed_effect('redemption', 'spared_thief'), 'toward')
        self.assertEqual(destiny_mod.deed_effect('redemption', 'dark_siphon'), 'away')
        self.assertEqual(destiny_mod.deed_effect('redemption', 'cull_hunt'), 'none')

        # 1. Neutral deed does nothing
        r0 = destiny_mod.apply_deed_to_player(prec, 'cull_hunt')
        self.assertFalse(r0['changed'])

        # 2. Away with no point grants Enemy Point
        r1 = destiny_mod.apply_deed_to_player(prec, 'dark_siphon')
        self.assertEqual(r1['penalise']['action'], 'enemy_gained_point')
        self.assertFalse(prec['destiny']['point'])
        self.assertTrue(prec['destiny']['enemy_point'])
        self.assertEqual(destiny_mod.engine_op_args(prec, 'Kaelen'), ('Kaelen', 0, 1, 0))

        # 3. Toward while Enemy Point active clears Enemy Point FIRST without granting player point
        r2 = destiny_mod.apply_deed_to_player(prec, 'spared_thief')
        self.assertEqual(r2['award']['action'], 'cleared_enemy_point')
        self.assertFalse(prec['destiny']['enemy_point'])
        self.assertFalse(prec['destiny']['point'])

        # 4. Next toward deed grants single point (no stockpile on extra toward deeds)
        r3 = destiny_mod.apply_deed_to_player(prec, 'light_cleanse')
        self.assertEqual(r3['award']['action'], 'awarded_point')
        self.assertTrue(prec['destiny']['point'])

        r4 = destiny_mod.apply_deed_to_player(prec, 'peace_brokered')
        self.assertEqual(r4['award']['action'], 'already_held')
        self.assertTrue(prec['destiny']['point'])

        # 5. Away while holding point removes player point cleanly without granting Enemy Point
        r5 = destiny_mod.apply_deed_to_player(prec, 'bribed')
        self.assertEqual(r5['penalise']['action'], 'lost_point')
        self.assertFalse(prec['destiny']['point'])
        self.assertFalse(prec['destiny']['enemy_point'])

        # 6. Away again gives Enemy Point; consume_enemy_point clears it on hostile attack
        destiny_mod.apply_deed_to_player(prec, 'false_verdict')
        self.assertTrue(prec['destiny']['enemy_point'])
        self.assertTrue(destiny_mod.consume_enemy_point(prec))
        self.assertFalse(prec['destiny']['enemy_point'])
        self.assertFalse(destiny_mod.consume_enemy_point(prec))

    def test_all_four_spend_modes_window_and_reconnect_guard(self):
        prec = {'awakened': False}
        destiny_mod.choose_destiny(prec, 'champion', level=5)

        # Spend fails without a point
        no_pt = destiny_mod.spend(prec, 'self', now=100.0)
        self.assertFalse(no_pt['ok'])
        self.assertEqual(no_pt['reason'], 'no_destiny_point')

        # Grant point; ally dead/out-of-reach & non-Force force_points keep point intact
        destiny_mod.award(prec)
        self.assertTrue(prec['destiny']['point'])

        dead_ally = destiny_mod.spend(prec, 'ally', now=100.0, target_alive=False, ally_distance_m=0.8)
        self.assertFalse(dead_ally['ok'])
        self.assertEqual(dead_ally['reason'], 'ally_dead')
        self.assertTrue(prec['destiny']['point'])

        far_ally = destiny_mod.spend(prec, 'ally', now=100.0, target_alive=True, ally_distance_m=2.1)
        self.assertFalse(far_ally['ok'])
        self.assertEqual(far_ally['reason'], 'ally_out_of_reach')
        self.assertTrue(prec['destiny']['point'])

        non_force = destiny_mod.spend(prec, 'force_points', now=100.0, is_force_user=False)
        self.assertFalse(non_force['ok'])
        self.assertEqual(non_force['reason'], 'not_force_user')
        self.assertTrue(prec['destiny']['point'])

        # Valid spends across all 4 modes + 6s window / reconnect persistence guard
        ok_self = destiny_mod.spend(prec, 'self', now=100.0)
        self.assertTrue(ok_self['ok'])
        self.assertTrue(ok_self['point_consumed'])
        self.assertFalse(prec['destiny']['point'])

        # Reconnect mid-window (serializing/deserializing prec) must NOT refund or double spend
        reconnected = json.loads(json.dumps(prec))
        destiny_mod.award(reconnected)
        mid_win = destiny_mod.spend(reconnected, 'enemy', now=104.5)
        self.assertFalse(mid_win['ok'])
        self.assertEqual(mid_win['reason'], 'window_active')
        self.assertTrue(reconnected['destiny']['point'])  # point never eaten on window rejection

        ok_enemy = destiny_mod.spend(reconnected, 'enemy', now=106.1)
        self.assertTrue(ok_enemy['ok'])
        self.assertFalse(reconnected['destiny']['point'])

        destiny_mod.award(reconnected)
        ok_ally = destiny_mod.spend(reconnected, 'ally', now=113.0, target_alive=True, ally_distance_m=1.5)
        self.assertTrue(ok_ally['ok'])

        destiny_mod.award(reconnected)
        ok_fp = destiny_mod.spend(reconnected, 'force_points', now=120.0, is_force_user=True)
        self.assertTrue(ok_fp['ok'])
        self.assertEqual(ok_fp['force_points_gain'], 10)

    def test_final_destiny_non_consuming_and_fulfil_once_persistence(self):
        prec = {}
        destiny_mod.choose_destiny(prec, 'destruction', level=10)
        destiny_mod.award(prec)
        self.assertTrue(destiny_mod.begin_final(prec)['ok'])
        self.assertEqual(destiny_mod.engine_op_args(prec, 7), ('7', 1, 0, 1))

        # Final Destiny keeps point unspent across rounds (>6s window)
        s1 = destiny_mod.spend(prec, 'self', now=200.0)
        self.assertTrue(s1['ok'])
        self.assertTrue(s1['final_free'])
        self.assertFalse(s1['point_consumed'])
        self.assertTrue(prec['destiny']['point'])

        s2 = destiny_mod.spend(prec, 'enemy', now=207.0)
        self.assertTrue(s2['ok'])
        self.assertTrue(prec['destiny']['point'])

        # Fulfilling via nemesis_defeated sets permanent reward_applied strictly once across restart
        upd = destiny_mod.apply_deed_to_player(prec, 'nemesis_defeated', outcome='defeated')
        self.assertTrue(upd['fulfilled']['applied_now'])
        self.assertTrue(prec['destiny']['fulfilled'])
        self.assertFalse(prec['destiny']['final'])

        reloaded = json.loads(json.dumps(prec))
        rep = destiny_mod.fulfil(reloaded)
        self.assertTrue(rep['ok'])
        self.assertFalse(rep['applied_now'])
        self.assertTrue(rep['already_fulfilled'])

    def test_story_director_integration_and_chronicle_unchanged_when_unset(self):
        rng = random.Random(7)
        plain = {'class_key': 'soldier', 'alignment': 50, 'last_level': 6}
        unchanged_chronicle = story_mod.format_story_chronicle(plain)
        self.assertNotIn('Destiny:', unchanged_chronicle)
        self.assertNotIn('destiny', plain)

        # Deed on player with NO destiny leaves prec free of any destiny key
        d_plain = story_mod.record_deed(plain, 'peace_brokered', title='Treaty', planet='Taris', rng=rng)
        self.assertEqual(d_plain['destiny_update'], {'changed': False, 'effect': 'none'})
        self.assertNotIn('destiny', plain)

        # Nemesis defection + Final Settlement quest + Nemesis defeat fulfills Destruction
        hero = {
            'class_key': 'soldier',
            'alignment': 25,
            'last_level': 15,
            'affiliations': ['mandalorians'],
            'reputation': {'mandalorians': 300},
        }
        destiny_mod.choose_destiny(hero, 'destruction', level=15)
        def_res = story_mod.record_deed(hero, 'faction_defected', title='Rift', planet='Dantooine', faction_id='black_vulkars', rng=rng)
        nem = def_res['forged_nemesis']
        self.assertIsNotNone(nem)

        # Ensure Nemesis final settlement storylet carries is_final_destiny=True when rolled
        zspec = story_mod.dq_mod.sandbox_mod.ZONE_BY_ID['danm13']
        offers = story_mod.StoryDirector.compose_offers_for_player(hero, zspec, player_name='Hero', player_level=15, rng=rng)
        final_offers = [o for o in offers if o.get('storylet_id') == 'act4_nemesis_final_settlement']
        if final_offers:
            self.assertTrue(final_offers[0].get('is_final_destiny'))

        destiny_mod.begin_final(hero)
        story_mod.record_deed(hero, 'bounty_execution', title='Final Hunt', planet='Dantooine', nemesis_id=nem['nemesis_id'], rng=rng)
        self.assertTrue(hero['destiny']['fulfilled'])
        self.assertIn('Destiny: Destruction (Fulfilled)', story_mod.format_story_chronicle(hero))

    def test_daemon_migration_comlink_menus_pagination_and_spend_handler(self):
        with tempfile.TemporaryDirectory() as td:
            # 1. Legacy players.json migration in fresh subdir BEFORE daemon construction
            mig_dir = Path(td) / 'legacy_dest'
            mig_dir.mkdir()
            (mig_dir / 'players.json').write_text(
                json.dumps({'LegacyHero': {'name': 'LegacyHero', 'origin_chosen': True, 'starting_zone': 'tar_m02aa'}}),
                encoding='utf-8',
            )
            mig_daemon, _ = _make_daemon(mig_dir, level=5)
            migrated = mig_daemon._ensure_player('LegacyHero')
            self.assertEqual(migrated['destiny']['id'], '')
            self.assertFalse(migrated['destiny']['point'])

            # 2. Level-2 lock menu validation
            low_dir = Path(td) / 'low_lvl'
            low_dir.mkdir()
            low_daemon, low_host = _make_daemon(low_dir, level=2)
            low_g = low_host.clients[0]
            self.assertTrue(low_daemon._open_destiny_menu(7, 'Kaelen', low_g, page=0))
            settings_page._validate_spec(low_host.menus[-1][1])
            self.assertIn('LEVEL 3+', low_host.menus[-1][1]['title'])

            # 3. Full Comlink -> Story & Destiny -> paginated chooser + !_menu 0 Champion pick
            srv_dir = Path(td) / 'active_srv'
            srv_dir.mkdir()
            daemon, host = _make_daemon(srv_dir, level=6, awakened=True)
            g1 = host.clients[0]

            self.assertTrue(comlink_mod.open_factions_menu(daemon, 7, 'Kaelen', g1))
            settings_page._validate_spec(host.menus[-1][1])
            self.assertEqual(host.menus[-1][1]['rows'][2], '3. Story Chronicle & Destiny (>View)')

            host.chat_inbox.append('Kaelen: !_menu 2')
            daemon._process_chat_and_clicks({'clients': host.clients})
            settings_page._validate_spec(host.menus[-1][1])
            self.assertEqual(host.menus[-1][1]['title'], 'STORY CHRONICLE & DESTINY')

            # Walk both chooser pages and validate against C++ ModMenuModel caps
            for pg in (0, 1):
                self.assertTrue(daemon._open_destiny_menu(7, 'Kaelen', g1, page=pg))
                settings_page._validate_spec(host.menus[-1][1])
                self.assertIn(f'({pg + 1}/2)', host.menus[-1][1]['title'])

            # Select row 0 (Champion) on page 0 via !_menu 0
            daemon._open_destiny_menu(7, 'Kaelen', g1, page=0)
            host.chat_inbox.append('Kaelen: !_menu 0')
            daemon._process_chat_and_clicks({'clients': host.clients})
            prec = daemon._ensure_player('Kaelen')
            self.assertEqual(prec['destiny']['id'], 'champion')
            self.assertIn('Destiny: Champion (Seeking)', story_mod.format_story_chronicle(prec))

            # Status view validates cleanly once bound
            self.assertTrue(daemon._open_destiny_menu(7, 'Kaelen', g1, page=0))
            settings_page._validate_spec(host.menus[-1][1])

            # Host-authoritative spend handler rejects without point, then spends after deed
            bad = daemon._handle_destiny_spend_event('Kaelen', g1, 'self', now=300.0)
            self.assertFalse(bad['ok'])
            story_mod.record_deed(prec, 'peace_brokered', title='Peace', planet='Taris', rng=random.Random(1))
            good = daemon._handle_destiny_spend_event('Kaelen', g1, 'force_points', now=300.0)
            self.assertTrue(good['ok'])
            self.assertEqual(good['force_points_gain'], 10)
            self.assertFalse(prec['destiny']['point'])

            # 4. Secret Destiny via page 1 !_menu 1 reveals after 2 toward deeds
            sec_dir = Path(td) / 'secret_srv'
            sec_dir.mkdir()
            sdaemon, shost = _make_daemon(sec_dir, level=7, awakened=False)
            sg = shost.clients[0]
            sprec = sdaemon._ensure_player('Kaelen', mark_dirty=True)
            sprec['alignment'] = 20
            sprec['background'] = 'sith'
            sdaemon._open_destiny_menu(7, 'Kaelen', sg, page=1)
            shost.chat_inbox.append('Kaelen: !_menu 1')
            sdaemon._process_chat_and_clicks({'clients': shost.clients})
            self.assertTrue(sprec['destiny']['secret'])
            self.assertFalse(sprec['destiny']['revealed'])
            self.assertEqual(sprec['destiny']['id'], 'corruption')
            self.assertIn('Destiny: Secret Destiny', story_mod.format_story_chronicle(sprec))
            destiny_mod.apply_deed_to_player(sprec, 'dark_siphon')
            self.assertFalse(sprec['destiny']['revealed'])
            r_rev = destiny_mod.apply_deed_to_player(sprec, 'bribed')
            self.assertTrue(r_rev['award']['revealed_now'])
            self.assertTrue(sprec['destiny']['revealed'])
            self.assertIn('Destiny: Corruption', story_mod.format_story_chronicle(sprec))

    def test_nonfinite_reach_timestamp_corrupt_state_self_heal_and_nondict_safety(self):
        import sqlite3
        from kotor_player2.cluster_store import ClusterStore

        prec = {}
        self.assertTrue(destiny_mod.choose_destiny(prec, 'champion', level=5)['ok'])
        story_mod.record_deed(prec, 'peace_brokered', title='Peace', planet='Taris', rng=random.Random(1))
        self.assertTrue(prec['destiny']['point'])

        # 1. Ally reach bypass rejection (NaN, Inf, negative, bool) preserves point
        for bad_reach in (float('nan'), float('inf'), -1.0, True):
            r_reach = destiny_mod.spend(prec, 'ally', now=100.0, target_alive=True, ally_distance_m=bad_reach)
            self.assertFalse(r_reach['ok'], bad_reach)
            self.assertEqual(r_reach['reason'], 'ally_out_of_reach', bad_reach)
            self.assertTrue(prec['destiny']['point'])

        # 2. Invalid/non-finite timestamp rejection preserves point and keeps window_until finite
        for bad_now in (float('nan'), float('inf'), True, 'nan'):
            r_ts = destiny_mod.spend(prec, 'self', now=bad_now)
            self.assertFalse(r_ts['ok'], bad_now)
            self.assertEqual(r_ts['reason'], 'invalid_timestamp', bad_now)
            self.assertTrue(prec['destiny']['point'])
            self.assertEqual(prec['destiny']['window_until'], 0.0)

        # 3. Non-finite/bool level or corrupt traits/alignment safely rejected without crash
        for bad_lvl in (True, float('nan'), float('inf'), 'bad'):
            self.assertEqual(destiny_mod.choose_destiny({}, 'champion', level=bad_lvl)['reason'], 'level_too_low')
            self.assertEqual(destiny_mod.assign_secret_destiny({}, level=bad_lvl)['reason'], 'level_too_low')

        corrupt_sec = {
            'alignment': float('nan'),
            'chronicle': {'traits': {'honorable': float('nan'), 'corrupt': True, 'scholar': 'bad'}},
        }
        sec_res = destiny_mod.assign_secret_destiny(corrupt_sec, level=5)
        self.assertTrue(sec_res['ok'])

        # 4. Non-dict prec['destiny'] does not crash any helper
        bad_prec = {'destiny': 'corrupt_string'}
        self.assertEqual(destiny_mod.award(bad_prec)['action'], 'no_destiny')
        self.assertEqual(destiny_mod.penalise(bad_prec)['action'], 'no_destiny')
        self.assertEqual(destiny_mod.begin_final(bad_prec)['reason'], 'no_destiny')
        self.assertEqual(destiny_mod.fulfil(bad_prec)['reason'], 'no_destiny')
        self.assertEqual(destiny_mod.spend(bad_prec, 'self', now=10.0)['reason'], 'no_destiny')
        self.assertIsNone(destiny_mod.engine_op_args(bad_prec, 'Kaelen'))

        # 5. Legacy SQLite row with NaN/Inf self-heals cleanly before allow_nan=False ClusterStore save
        with tempfile.TemporaryDirectory() as td:
            store = ClusterStore(td)
            db_path = store.db_path
            legacy_prec = {
                'name': 'Legacy',
                'destiny': {
                    'id': 'champion',
                    'point': True,
                    'toward_count': True,
                    'away_count': 'bad',
                    'window_until': float('nan'),
                    'last_final_spend_at': float('inf'),
                },
            }
            store.close()
            con = sqlite3.connect(db_path)
            try:
                with con:
                    con.execute(
                        'INSERT OR REPLACE INTO players(name, profile_json, updated_at) VALUES(?, ?, ?)',
                        ('Legacy', json.dumps(legacy_prec, allow_nan=True), 1.0),
                    )
            finally:
                con.close()

            store2 = ClusterStore(td)
            try:
                loaded = store2.load_player('Legacy')
                self.assertIsNotNone(loaded)
                healed = destiny_mod.ensure_destiny_fields(loaded)
                self.assertEqual(healed['toward_count'], 0)
                self.assertEqual(healed['away_count'], 0)
                self.assertEqual(healed['window_until'], 0.0)
                self.assertEqual(healed['last_final_spend_at'], 0.0)
                store2.save_players({'Legacy': loaded})
                json.dumps(loaded, allow_nan=False)
            finally:
                store2.close()

    def test_phase2_engine_sync_fulfillment_reward_once_arrivals_and_poll_events(self):
        with tempfile.TemporaryDirectory() as td:
            daemon, host = _make_daemon(Path(td), level=6, awakened=True)
            g1 = host.clients[0]

            # 1. Inert when no destiny chosen
            idle_sync = destiny_mod.sync_destiny_to_engine(daemon, 'Kaelen', g1)
            self.assertTrue(idle_sync.get('skipped'))
            self.assertFalse(any(c.startswith('coopsandbox destiny ') for c in host.commands))

            # 2. Choose Champion -> pushes coopsandbox destiny 7 0 0 0
            host.commands.clear()
            daemon._choose_destiny('Kaelen', g1, 'champion')
            dest_cmds = [c for c in host.commands if c.startswith('coopsandbox destiny ')]
            self.assertIn('coopsandbox destiny 7 0 0 0', dest_cmds)

            # 3. Deed award -> enemy point -> clear -> award -> poll_events spend + enemy consumed
            prec = daemon._ensure_player('Kaelen')
            story_mod.record_deed(prec, 'peace_brokered', title='Peace', planet='Taris', rng=random.Random(1))
            destiny_mod.sync_destiny_to_engine(daemon, 'Kaelen', g1)
            self.assertIn('coopsandbox destiny 7 1 0 0', host.commands)

            # Poll event: destiny_spend(self) consumes point and re-syncs 7 0 0 0
            host.commands.clear()
            daemon._poll_interactions(
                host.clients,
                {},
                100.0,
                polled_events=[{
                    'clientId': 7,
                    'player': 'Kaelen',
                    'actorId': 100,
                    'targetId': 100,
                    'tag': 'alive',
                    'role': 'destiny_spend',
                    'action': 'self',
                    'skill': -1,
                    'distance': 0.0,
                }],
            )
            self.assertFalse(prec['destiny']['point'])
            self.assertIn('coopsandbox destiny 7 0 0 0', host.commands)

            # Poll event: destiny_enemy_consumed clears enemy_point cleanly and syncs
            destiny_mod.apply_deed_to_player(prec, 'bribed')
            self.assertTrue(prec['destiny']['enemy_point'])
            host.commands.clear()
            daemon._poll_interactions(
                host.clients,
                {},
                108.0,
                polled_events=[{
                    'clientId': 7,
                    'player': 'Kaelen',
                    'actorId': 100,
                    'targetId': 200,
                    'tag': 'consumed',
                    'role': 'destiny_enemy_consumed',
                    'action': 'enemy_point',
                    'skill': -1,
                    'distance': 0.0,
                }],
            )
            self.assertFalse(prec['destiny']['enemy_point'])
            self.assertIn('coopsandbox destiny 7 0 0 0', host.commands)

            # 4. Fulfillment permanent ability reward applies ONCE even across repeated syncs / restarts
            destiny_mod.begin_final(prec)
            destiny_mod.fulfil(prec)
            host.commands.clear()
            r1 = destiny_mod.sync_destiny_to_engine(daemon, 'Kaelen', g1)
            self.assertTrue(r1.get('ok'))
            self.assertTrue(prec['destiny']['engine_reward_applied'])
            reward_cmds_1 = [c for c in host.commands if c.startswith('coopsandbox destiny 7 reward ')]
            self.assertEqual(reward_cmds_1, ['coopsandbox destiny 7 reward cha 2'])

            # Second sync & simulated restart: ability reward NOT re-applied
            daemon._save_players(names=['Kaelen'])
            daemon.shutdown()
            daemon2, host2 = _make_daemon(Path(td), level=6, awakened=True)
            g2 = host2.clients[0]
            host2.commands.clear()
            r2 = destiny_mod.sync_destiny_to_engine(daemon2, 'Kaelen', g2)
            self.assertTrue(r2['reward_sync'].get('already_applied'))
            self.assertFalse(any(c.startswith('coopsandbox destiny 7 reward ') for c in host2.commands))

            # 5. Education skill_proficiency idempotently re-syncs non-origin skill across restarts, and daemon_arrivals syncs on arrive
            edu_dir = Path(td) / 'edu_srv'
            edu_dir.mkdir()
            edaemon, ehost = _make_daemon(edu_dir, level=6, awakened=False)
            eg = ehost.clients[0]
            eprec = edaemon._ensure_player('Kaelen', mark_dirty=True)
            eprec['background'] = 'soldier'
            edaemon._choose_destiny('Kaelen', eg, 'education')
            destiny_mod.begin_final(eprec)
            destiny_mod.fulfil(eprec)
            ehost.commands.clear()
            destiny_mod.sync_destiny_to_engine(edaemon, 'Kaelen', eg)
            self.assertTrue(any(c.startswith('coopsandbox destiny 7 reward skill ') for c in ehost.commands))
            # Soldier already has persuade + repair -> defaults to computer_use
            self.assertIn('coopsandbox destiny 7 reward skill computer_use', ehost.commands)

            # Arrival re-sync invokes sync_destiny_to_engine for players with a Destiny
            ehost.commands.clear()
            edaemon._active_guest_names.discard('Kaelen')
            edaemon._provision_new_guests(ehost.clients)
            self.assertIn('coopsandbox destiny 7 0 0 0', ehost.commands)
            self.assertIn('coopsandbox destiny 7 reward skill computer_use', ehost.commands)

    def test_force_points_spend_uses_netstatus_force_telemetry_without_awakened(self):
        with tempfile.TemporaryDirectory() as td:
            daemon, host = _make_daemon(Path(td), level=8, awakened=False)
            g_entry = host.clients[0]
            prec = daemon._ensure_player('Kaelen', mark_dirty=True)
            prec['awakened'] = False
            prec['class_key'] = 'soldier'
            daemon._choose_destiny('Kaelen', g_entry, 'champion')

            # Without Force telemetry (forceUser=False, maxFp=0), 10 FP spend rejects preserving point
            prec['destiny']['point'] = True
            g_entry['guest'] = {'id': 100, 'name': 'Kaelen', 'level': 8, 'forceUser': False, 'maxFp': 0}
            res_nonforce = daemon._handle_destiny_spend_event('Kaelen', g_entry, 'force_points', now=100.0)
            self.assertFalse(res_nonforce.get('ok'))
            self.assertEqual(res_nonforce.get('reason'), 'not_force_user')
            self.assertTrue(prec['destiny']['point'])

            # With engine netstatus Force telemetry (forceUser=True, maxFp=13) and no guest['classes'],
            # 10 FP spend succeeds and clears the Destiny point.
            g_entry['guest'] = {'id': 100, 'name': 'Kaelen', 'level': 8, 'forceUser': True, 'maxFp': 13}
            res_force = daemon._handle_destiny_spend_event('Kaelen', g_entry, 'force_points', now=110.0)
            self.assertTrue(res_force.get('ok'))
            self.assertEqual(res_force.get('force_points_gain'), 10)
            self.assertFalse(prec['destiny']['point'])


if __name__ == '__main__':
    unittest.main()
