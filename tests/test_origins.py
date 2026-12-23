"""Unit & integration tests for ORIGIN-1 Phase 1 (SW5e Character Backgrounds: kotor_player2/origins.py)."""
import base64
import json
from pathlib import Path
import tempfile
import unittest

from kotor_player2 import factions as factions_mod
from kotor_player2 import mmo_economy as econ_mod
from kotor_player2 import origins as origins_mod
from kotor_player2 import sandbox_server as sbx_srv
from kotor_player2 import settings_page
from kotor_player2 import story_director as story_mod

ROOT = Path(__file__).resolve().parents[1]


class _OriginFakeHost:
    def __init__(self):
        self.commands = []
        self.said = []
        self.chat_inbox = []
        self.clients = [
            dict(
                id=7,
                name='Kaelen',
                guest=dict(id=100, name='Kaelen', level=5, credits=2000, class_id=1, classes=[{'class': 1, 'level': 5}]),
            )
        ]
        self.menus = []
        self.wallets = {'Kaelen': 2000}
        self.set_origin_calls = []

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
            return dict(output=list(self.chat_inbox[-100:]))
        if txt.startswith('coopsay '):
            self.said.append(txt[len('coopsay '):])
        if txt.startswith('coopsandbox '):
            return dict(ok=True, output=[json.dumps(self.json(txt))])
        return dict(output=[])

    def json(self, what):
        parts = str(what).split()
        if parts[:1] != ['coopsandbox'] or len(parts) < 2:
            return {}
        op = parts[1]
        if op == 'inventory':
            return dict(ok=True, guest='Kaelen', credits=self.wallets['Kaelen'], items=[])
        if op == 'grant':
            cr = int(parts[4]) if len(parts) > 4 else 0
            self.wallets['Kaelen'] = max(0, self.wallets['Kaelen'] + cr)
            return dict(ok=True, items=[])
        if op == 'respec':
            return dict(ok=True, base_class='Scout')
        if op == 'set_origin':
            who = parts[2] if len(parts) > 2 else ''
            bg = parts[3] if len(parts) > 3 else ''
            skills = parts[4] if len(parts) > 4 else '-'
            self.set_origin_calls.append((who, bg, skills))
            if bg not in ('clear', 'none') and origins_mod.resolve_background(bg) is None:
                return dict(ok=False, error=f'unknown background {bg!r}')
            return dict(
                ok=True,
                player=who,
                origin='' if bg in ('clear', 'none') else bg,
                skills=[] if skills == '-' else skills.split(','),
            )
        if op == 'send_menu':
            raw = base64.b64decode(parts[3]).decode('utf-8')
            self.menus.append((int(parts[2]), json.loads(raw)))
            return dict(ok=True)
        return dict(ok=True)


def _make_daemon(tmp_dir, *, zone_id='tar_m02aa'):
    cfg = sbx_srv.SandboxServerConfig(
        galaxy_mode='combined',
        zone_id=zone_id,
        bot_count=0,
    ).clean()
    host = _OriginFakeHost()
    daemon = sbx_srv.SandboxServerDaemon(
        ROOT,
        host,
        Path(tmp_dir),
        cfg,
        seed=42,
    )
    daemon._say = lambda txt: host.said.append(txt)
    return daemon, host


class OriginBackgroundsTests(unittest.TestCase):
    def test_all_13_backgrounds_valid_factions_traits_and_resolution(self):
        self.assertEqual(len(origins_mod.BACKGROUNDS), 13)
        for bg in origins_mod.BACKGROUNDS:
            self.assertEqual(origins_mod.resolve_background(bg.background_id), bg)
            self.assertEqual(origins_mod.resolve_background(bg.name), bg)
            if bg.faction_id:
                self.assertIn(bg.faction_id, factions_mod.FACTION_BY_ID)
            self.assertIn(bg.trait, story_mod.DEFAULT_TRAITS)
            for sk in bg.skills:
                self.assertIn(sk, origins_mod.KOTOR_SKILLS)

        self.assertIsNone(origins_mod.resolve_background('sith_emperor_godmode'))
        self.assertEqual(origins_mod.resolve_background('Bounty Hunter').background_id, 'bounty_hunter')
        self.assertEqual(origins_mod.resolve_background('force-adept').background_id, 'force_adept')

    def test_species_skill_deduplication_and_insurgent_pool(self):
        sk = origins_mod.effective_skills('soldier', skill_pick='repair', species_skills=('persuade',))
        self.assertEqual(len(sk), 2)
        self.assertNotIn('persuade', sk)
        self.assertIn('repair', sk)

        sk_ins = origins_mod.effective_skills('insurgent', skill_pick='Computer Use')
        self.assertEqual(sk_ins, ('persuade', 'computeruse'))

    def test_apply_standing_rival_deduction_traits_idempotence_and_flavour_safety(self):
        with tempfile.TemporaryDirectory() as td:
            daemon, _ = _make_daemon(td)
            prec = daemon._ensure_player('Kaelen')
            self.assertEqual(prec['background'], '')
            self.assertFalse(prec['background_offered'])
            self.assertFalse(prec['background_seeded'])

            # Unknown ID rejected cleanly without mutating state
            bad = origins_mod.apply_background(prec, 'invalid_origin')
            self.assertFalse(bad['ok'])
            self.assertEqual(prec['background'], '')

            # Jedi flavour background: +25 jedi_order (< 100 Rank 1), rival sith_academy loses half (-12), zero Force powers
            prec['reputation'] = {'sith_academy': 40}
            res = origins_mod.apply_background(prec, 'jedi', skill_pick='awareness')
            self.assertTrue(res['ok'])
            self.assertEqual(prec['background'], 'jedi')
            self.assertEqual(prec['background_skill_pick'], 'awareness')
            self.assertTrue(prec['background_seeded'])
            self.assertEqual(prec['reputation'].get('jedi_order'), 25)
            self.assertEqual(prec['reputation'].get('sith_academy'), 28)
            self.assertFalse(prec.get('awakened', False))
            self.assertEqual(prec.get('affiliations'), [])
            self.assertEqual(story_mod.ensure_chronicle(prec)['traits']['merciful'], 1)
            self.assertIn('Background: Jedi (Shelter of the Faithful)', story_mod.format_story_chronicle(prec))

            # Negative check: reconnect/double-pick must NOT re-apply standing or trait
            dup = origins_mod.apply_background(prec, 'soldier')
            self.assertFalse(dup['ok'])
            self.assertEqual(prec['background'], 'jedi')
            self.assertEqual(prec['reputation'].get('jedi_order'), 25)
            self.assertIsNone(prec['reputation'].get('republic_fleet'))

            # Noble is skills-only (zero extra credits, zero faction boost)
            noble_prec = daemon._ensure_player('LadyAria')
            res_n = origins_mod.apply_background(noble_prec, 'noble', skill_pick='computeruse')
            self.assertTrue(res_n['ok'])
            self.assertEqual(noble_prec['credits_granted'], 0)
            self.assertEqual(noble_prec['reputation'], {})
            self.assertEqual(story_mod.ensure_chronicle(noble_prec)['traits']['diplomat'], 1)

    def test_respec_allows_background_change_without_farming_standing(self):
        with tempfile.TemporaryDirectory() as td:
            daemon, host = _make_daemon(td)
            g1 = host.clients[0]
            prec = daemon._ensure_player('Kaelen')
            origins_mod.apply_background(prec, 'smuggler')
            self.assertEqual(prec['reputation'].get('the_exchange'), 25)
            self.assertEqual(story_mod.ensure_chronicle(prec)['traits']['corrupt'], 1)

            ok, msg = econ_mod.respec_player(daemon, g1, 'Kaelen', confirm=True)
            self.assertTrue(ok, msg)
            self.assertEqual(prec['background'], '')
            self.assertFalse(prec['background_offered'])
            self.assertTrue(prec['background_seeded'])

            # After respec, `!respec confirm` clears engine origin and allows re-picking cleanly
            self.assertEqual(host.set_origin_calls[-1], ('7', 'clear', '-'))
            res2 = origins_mod.apply_background(prec, 'bounty_hunter')
            self.assertTrue(res2['ok'])
            self.assertFalse(res2['seeded_now'])
            self.assertEqual(prec['background'], 'bounty_hunter')
            self.assertIsNone(prec['reputation'].get('hunters_lodge'))
            self.assertEqual(story_mod.ensure_chronicle(prec)['traits']['corrupt'], 1)

    def test_set_origin_engine_sync_skill_pick_menu_and_arrival_resync(self):
        with tempfile.TemporaryDirectory() as td:
            daemon, host = _make_daemon(td, zone_id='tar_m02aa')
            host.wallets['Kaelen'] = 5000
            g1 = host.clients[0]

            # 1. Fixed background (Scientist) pushes set_origin immediately
            daemon._open_background_menu(7, 'Kaelen', g1, page=1)
            host.chat_inbox.append('Kaelen: !_menu 3')
            daemon._process_chat_and_clicks({'clients': host.clients})
            self.assertEqual(host.set_origin_calls[-1], ('7', 'scientist', 'treatinjury,computeruse'))

            # 2. Respec clears engine origin, then Soldier opens paginated Skill Pick ModMenu
            ok, msg = econ_mod.respec_player(daemon, g1, 'Kaelen', confirm=True)
            self.assertTrue(ok, msg)
            self.assertEqual(host.set_origin_calls[-1], ('7', 'clear', '-'))

            daemon._open_background_menu(7, 'Kaelen', g1, page=0)
            host.chat_inbox.append('Kaelen: !_menu 0')  # Soldier -> opens skill-pick menu
            daemon._process_chat_and_clicks({'clients': host.clients})
            self.assertEqual(daemon._ensure_player('Kaelen')['background'], '')
            _, sk_page0 = host.menus[-1]
            settings_page._validate_spec(sk_page0)
            self.assertIn('SOLDIER: PICK SKILL (1/2)', sk_page0['title'])

            # Flip to page 2 (Index 4 = More Skills) -> verify valid spec, then pick Repair (Index 0)
            host.chat_inbox.append('Kaelen: !_menu 4')
            daemon._process_chat_and_clicks({'clients': host.clients})
            _, sk_page1 = host.menus[-1]
            settings_page._validate_spec(sk_page1)
            self.assertIn('SOLDIER: PICK SKILL (2/2)', sk_page1['title'])

            host.chat_inbox.append('Kaelen: !_menu 0')  # Repair (5th non-persuade skill)
            daemon._process_chat_and_clicks({'clients': host.clients})
            prec = daemon._ensure_player('Kaelen')
            self.assertEqual(prec['background'], 'soldier')
            self.assertEqual(prec['background_skill_pick'], 'repair')
            self.assertEqual(host.set_origin_calls[-1], ('7', 'soldier', 'persuade,repair'))

            # 3. Insurgent opens Insurgent skill-pick menu -> picking Computer Use pushes persuade,computeruse
            ok2, msg2 = econ_mod.respec_player(daemon, g1, 'Kaelen', confirm=True)
            self.assertTrue(ok2, msg2)
            daemon._open_background_menu(7, 'Kaelen', g1, page=2)  # Spacer, Insurgent, Force Adept, Jedi
            host.chat_inbox.append('Kaelen: !_menu 1')  # Insurgent -> opens skill-pick menu
            daemon._process_chat_and_clicks({'clients': host.clients})
            _, ins_page = host.menus[-1]
            settings_page._validate_spec(ins_page)
            self.assertIn('INSURGENT: PICK SKILL', ins_page['title'])
            host.chat_inbox.append('Kaelen: !_menu 1')  # Computer Use
            daemon._process_chat_and_clicks({'clients': host.clients})
            self.assertEqual(daemon._ensure_player('Kaelen')['background'], 'insurgent')
            self.assertEqual(daemon._ensure_player('Kaelen')['background_skill_pick'], 'computeruse')
            self.assertEqual(host.set_origin_calls[-1], ('7', 'insurgent', 'persuade,computeruse'))

            # 4. Arrival onboarding path syncs saved origin without re-offering menu or double-seeding traits
            arr_dir = Path(td) / 'arrival_resync'
            arr_dir.mkdir()
            (arr_dir / 'players.json').write_text(
                json.dumps(
                    {
                        'Kaelen': {
                            'name': 'Kaelen',
                            'origin_chosen': True,
                            'starting_zone': 'tar_m02aa',
                            'background': 'bounty_hunter',
                            'background_offered': True,
                            'background_seeded': True,
                            'reputation': {'hunters_lodge': 25},
                            'chronicle': {'traits': {'hunter': 1}},
                        }
                    }
                ),
                encoding='utf-8',
            )
            arr_daemon, arr_host = _make_daemon(arr_dir, zone_id='tar_m02aa')
            arr_host.clients = [
                dict(
                    id=12,
                    name='Kaelen',
                    guest=dict(
                        id=102,
                        name='Kaelen',
                        level=5,
                        credits=500,
                        class_id=1,
                        classes=[{'class': 1, 'level': 5}],
                    ),
                )
            ]
            arr_daemon._active_guest_names = set()
            arr_daemon.step()
            self.assertIn(('12', 'bounty_hunter', 'stealth,persuade'), arr_host.set_origin_calls)
            self.assertEqual(arr_host.menus, [])
            self.assertEqual(arr_daemon.players['Kaelen']['reputation']['hunters_lodge'], 25)
            self.assertEqual(arr_daemon.players['Kaelen']['chronicle']['traits']['hunter'], 1)

    def test_menu_pagination_validation_same_hub_flow_and_migration(self):
        with tempfile.TemporaryDirectory() as td:
            daemon, host = _make_daemon(td, zone_id='tar_m02aa')
            g1 = host.clients[0]

            # Choosing current hub via _apply_starting_world opens Background ModMenu automatically
            self.assertTrue(daemon._apply_starting_world('Kaelen', g1, 'tar_m02aa'))
            self.assertTrue(host.menus)
            # Walk all 4 pagination pages + Soldier skill-pick pages and verify every ModMenuSpec fits C++ limits
            for page_idx in range(4):
                daemon._open_background_menu(7, 'Kaelen', g1, page=page_idx)
                _, spec = host.menus[-1]
                settings_page._validate_spec(spec)
                self.assertIn(f'({page_idx + 1}/4)', spec['title'])
            for sp_idx in range(2):
                daemon._open_background_skill_pick_menu(7, 'Kaelen', g1, 'soldier', page=sp_idx)
                _, sp_spec = host.menus[-1]
                settings_page._validate_spec(sp_spec)

            # Open page 1 (chunk 4..7 = Urchin, Smuggler, Noble, Scientist) and select index 3 -> Scientist via !_menu 3
            daemon._open_background_menu(7, 'Kaelen', g1, page=1)
            host.chat_inbox.append('Kaelen: !_menu 3')
            daemon._process_chat_and_clicks({'clients': host.clients})
            prec = daemon._ensure_player('Kaelen')
            self.assertEqual(prec['background'], 'scientist')
            self.assertEqual(prec['reputation'].get('czerka_corp'), 25)
            self.assertIn(('7', 'scientist', 'treatinjury,computeruse'), host.set_origin_calls)
            self.assertTrue(any('[BACKGROUND] Kaelen: Background set: Scientist' in s for s in host.said))

            # Old player record migration populates origin background defaults from pre-existing players.json
            mig_dir = Path(td) / 'legacy_mig'
            mig_dir.mkdir()
            (mig_dir / 'players.json').write_text(
                json.dumps({'LegacyHero': {'name': 'LegacyHero', 'origin_chosen': True, 'starting_zone': 'tar_m02aa'}}),
                encoding='utf-8',
            )
            mig_daemon, mig_host = _make_daemon(mig_dir, zone_id='tar_m02aa')
            migrated = mig_daemon._ensure_player('LegacyHero')
            self.assertTrue(migrated['origin_chosen'])
            self.assertEqual(migrated['background'], '')
            self.assertFalse(migrated['background_offered'])

            # Migrated player receives background menu ONCE on arrival, never repeated
            mig_host.menus.clear()
            arriving_guest = dict(id=9, name='LegacyHero', guest=dict(id=101, name='LegacyHero', level=5, credits=500, class_id=1))
            self.assertTrue(mig_daemon._maybe_offer_background_once(9, 'LegacyHero', arriving_guest))
            self.assertTrue(mig_daemon.players['LegacyHero']['background_offered'])
            self.assertFalse(mig_daemon._maybe_offer_background_once(9, 'LegacyHero', arriving_guest))

    def test_apply_background_survives_corrupt_trait_values(self):
        prec = {'chronicle': {'traits': {'honorable': float('nan'), 'scholar': 'corrupt', 'hunter': True}}}
        res = origins_mod.apply_background(prec, 'soldier', skill_pick='repair')
        self.assertTrue(res['ok'])
        self.assertEqual(prec['chronicle']['traits']['honorable'], 1)
        json.dumps(prec, allow_nan=False)


if __name__ == '__main__':
    unittest.main()
