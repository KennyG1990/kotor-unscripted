"""The mod's own settings, shared by every companion, apart from each companion's own (2026-11-16)."""
import base64
from datetime import date
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kotor_player2 import settings as mod  # noqa: E402
from kotor_player2.budget import CALL_JOULES, CallBudget, OverBudget, apply_settings  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from kotor_player2.settings_page import RESET, SettingsPage, page  # noqa: E402
from kotor_player2 import talk  # noqa: E402


class Game:
    """The engine's modmenu command, as far as the page needs it."""

    def __init__(self):
        self.page, self.picks, self.commands = None, [], []

    def cmd(self, command):
        self.commands.append(command)
        verb, _, rest = command.partition(' ')
        assert verb == 'modmenu'
        if rest.startswith('set '):
            self.page = json.loads(base64.b64decode(rest[4:]))
            return dict(ok=True, output=['modmenu set 1'])
        if rest == 'off':
            self.page = None
            return dict(ok=True, output=['modmenu off'])
        taken, self.picks = self.picks, []
        return dict(ok=True, output=[json.dumps(dict(active=self.page is not None, picks=taken))])


def budget(daily=10):
    clock = [1000.0]
    b = CallBudget(1000, clock=lambda: clock[0], sleep=lambda s: None, daily=daily, today=lambda: date(2026, 11, 16))
    return b


class TheModsOwnSettings(unittest.TestCase):
    def test_the_owners_numbers_are_the_defaults(self):
        self.assertEqual(mod.DEFAULTS, dict(joules_per_day=200, calls_per_minute=6, background_share=0.5, joule_floor=None))

    def test_kept_across_a_restart_and_only_their_choices(self):
        with tempfile.TemporaryDirectory() as root:
            store = mod.GlobalSettings(root)
            store.set('joules_per_day', 100)
            self.assertEqual(mod.GlobalSettings(root).snapshot()['joules_per_day'], 100)
            with self.assertRaises(ValueError):
                store.set('joules_per_day', 7)
            with self.assertRaises(ValueError):
                store.set('equipment', 'player')            # a companion's own choice is not the mod's
            (Path(root) / mod.FILE).write_text(json.dumps(dict(joules_per_day=99999, calls_per_minute=True)))
            self.assertEqual(mod.GlobalSettings(root).snapshot(), mod.DEFAULTS)

    def test_a_click_steps_to_the_next_choice_and_round(self):
        with tempfile.TemporaryDirectory() as root:
            store = mod.GlobalSettings(root)
            seen = [store.cycle('background_share')['background_share'] for _ in range(4)]
            self.assertEqual(seen, [0.75, 0.0, 0.25, 0.5])

    def test_no_setting_is_both_the_mods_and_a_companions(self):
        self.assertEqual(len(mod.DEFAULTS), 4)
        self.assertEqual(len(mod.COMPANION_DEFAULTS), 11)
        self.assertFalse(set(mod.DEFAULTS) & set(mod.COMPANION_DEFAULTS))
        self.assertFalse(hasattr(talk, 'HOW_WE_WORK'))
        self.assertFalse(hasattr(talk, 'settings_exchange'))


class ThePageInTheGamesOptions(unittest.TestCase):
    def test_every_section_fits_the_games_modmenu_limits_and_never_mentions_conversation_settings(self):
        from kotor_player2.settings_page import SECTIONS
        for sec in SECTIONS:
            shown = page(
                mod.DEFAULTS,
                section=sec,
                companion=mod.COMPANION_DEFAULTS,
                companion_name='Nevdara',
                companion_names=('Nevdara', 'Cordelle'),
                spent=12.5,
                daily=200,
                balance=5213,
                companions=[('Nevdara', 50, 3.0), ('Cordelle', None, 9.5)],
            )
            self.assertTrue(1 <= len(shown['rows']) <= 5, sec)
            self.assertTrue(all(1 <= len(row) <= 64 for row in shown['rows']), (sec, shown['rows']))
            self.assertLessEqual(len(shown['button']), 24)
            self.assertLessEqual(len(shown['title']), 40)
            self.assertLessEqual(len(shown['back']), 16)
            self.assertEqual(shown['back'], 'Close' if sec == 'hub' else 'Exit to Options')
            self.assertLessEqual(len(shown['text']), 2000)
            self.assertTrue(all(len(line) <= 46 for line in shown['text'].splitlines()), (sec, shown['text']))
            self.assertNotIn('How we work together', shown['text'])
        hub = page(mod.DEFAULTS, spent=12.5, daily=200, balance=5213, companions=[('Nevdara', 50, 3.0)])
        self.assertIn('12.5 of 200 joules', ' '.join(hub['text'].split()))
        self.assertIn('Nevdara: 3 joules today, at most 50 of their own.', ' '.join(hub['text'].split()))

    def test_clicks_navigate_sections_and_change_both_companion_and_global_settings(self):
        with tempfile.TemporaryDirectory() as root:
            game, shared = Game(), budget(daily=200)
            shared.forced = dict(per_minute=None, floor=None)
            settings_page = SettingsPage(root, game.cmd, shared)
            settings_page.tick(0)
            self.assertEqual(game.page['rows'][0], 'Autonomy & Combat >')
            self.assertEqual(game.page['rows'][3], 'Global Mod & Joule Budget >')
            self.assertEqual(game.page['rows'][4], RESET)

            # 1. Open Autonomy & Combat (row 0), toggle `equipment` (row 0) and `fights` (row 2), then Back (row 4)
            game.picks = [0]
            settings_page.tick(1)
            self.assertEqual(game.page['rows'][0], 'What they wear: companion chooses')
            game.picks = [0, 2, 4]
            settings_page.tick(2)
            prof_now = ProfileStore(Path(root) / 'local' / 'player2' / 'profile.json').snapshot()
            self.assertEqual((prof_now['equipment'], prof_now['fights']), ('player', False))
            self.assertEqual(settings_page.section, 'hub')

            # 2. Open Speech & Voice (row 1), toggle `stt` (row 2), then Back (row 4)
            game.picks = [1, 2, 4]
            settings_page.tick(3)
            self.assertIs(ProfileStore(Path(root) / 'local' / 'player2' / 'profile.json').snapshot()['stt'], True)
            self.assertEqual(settings_page.section, 'hub')

            # 3. Open Global Mod & Joule Budget (row 3), step `joules_per_day` (row 0) + `calls_per_minute` (row 1)
            game.picks = [3]
            settings_page.tick(4)
            self.assertEqual(game.page['rows'][0], 'Joules a day: 200')
            game.picks = [0, 1]
            settings_page.tick(5)
            chosen = mod.GlobalSettings(root).snapshot()
            self.assertEqual((chosen['joules_per_day'], chosen['calls_per_minute']), (300, 10))
            self.assertEqual((shared.daily, shared.per_minute), (300, 10))
            self.assertEqual(game.page['rows'][:2], ['Joules a day: 300', 'Calls a minute, each companion: 10'])

            # 4. Return to Hub (row 4) and Restore all defaults (row 4)
            game.picks = [4, 4]
            settings_page.tick(6)
            self.assertEqual(game.page['rows'][4], RESET)
            self.assertEqual(mod.GlobalSettings(root).snapshot(), mod.DEFAULTS)
            reset_prof = ProfileStore(Path(root) / 'local' / 'player2' / 'profile.json').snapshot()
            self.assertEqual(mod.companion_snapshot(reset_prof), mod.COMPANION_DEFAULTS)
            settings_page.close()
            self.assertIsNone(game.page)

    def test_two_companions_can_be_switched_and_configured_independently_on_the_page(self):
        class StubCtrl:
            def __init__(self, store):
                self.profile = store
                self.applied = []

            def apply_companion_setting(self, key, value):
                self.applied.append((key, value))
                self.profile.configure({key: value})
                return True

        with tempfile.TemporaryDirectory() as root:
            one = ProfileStore(Path(root) / 'one.json')
            two = ProfileStore(Path(root) / 'two.json')
            one.configure({'name': 'Nevdara'})
            two.configure({'name': 'Cordelle'})
            c1, c2 = StubCtrl(one), StubCtrl(two)
            game = Game()
            settings_page = SettingsPage(root, game.cmd, controllers=lambda: [c1, c2])
            settings_page.tick(0)
            self.assertEqual(game.page['rows'][4], 'Companion: Nevdara (switch)')
            # Switch to Cordelle (row 4), open Autonomy (row 0), toggle `level_ups` (row 1)
            game.picks = [4, 0, 1]
            settings_page.tick(1)
            self.assertEqual(one.snapshot()['level_ups'], 'companion')
            self.assertEqual(two.snapshot()['level_ups'], 'player')
            self.assertEqual(c2.applied, [('level_ups', 'player')])

    def test_an_engine_without_the_page_is_left_alone(self):
        def old_engine(command):
            raise RuntimeError('Game refused modmenu: Unknown command modmenu')
        with tempfile.TemporaryDirectory() as root:
            settings_page = SettingsPage(root, old_engine)
            for second in range(3):
                settings_page.tick(second)
            self.assertTrue(settings_page.unsupported)


class EachCompanionsOwn(unittest.TestCase):
    def test_their_own_share_of_the_day_stops_only_them(self):
        b = budget(daily=100)
        b.member('Nevdara', joules_cap=1)
        for _ in range(int(1 / CALL_JOULES)):
            b.take('companion_decision', 'Nevdara')
        with self.assertRaises(OverBudget) as told:
            b.take('companion_decision', 'Nevdara')
        self.assertIn("Nevdara's own share", str(told.exception))
        b.take('companion_decision', 'Cordelle')                # the other goes on
        self.assertEqual(b.snapshot()['by']['Nevdara']['spent'], 1.0)

    def test_one_who_does_not_think_in_the_background_still_answers(self):
        b = budget(daily=100)
        b.member('Nevdara', background=False)
        with self.assertRaises(OverBudget):
            b.take('companion_life_chapter', 'Nevdara')
        b.take('companion_life_chapter', 'Cordelle')
        b.take('companion_decision', 'Nevdara')

    def test_background_off_for_every_companion(self):
        b = budget(daily=100)
        apply_settings(b, dict(mod.DEFAULTS, background_share=0.0))
        with self.assertRaises(OverBudget) as told:
            b.take('companion_life_chapter', 'Cordelle')
        self.assertIn('off for every companion', str(told.exception))
        b.take('companion_decision', 'Cordelle')

    def test_their_choices_are_kept_in_their_own_profile(self):
        with tempfile.TemporaryDirectory() as root:
            one, two = ProfileStore(Path(root) / 'a.json'), ProfileStore(Path(root) / 'b.json')
            one.configure(dict(joules_cap=50, background=False))
            self.assertEqual((one.snapshot()['joules_cap'], one.snapshot()['background']), (50, False))
            self.assertEqual((two.snapshot()['joules_cap'], two.snapshot()['background']), (None, True))
            with self.assertRaises(ValueError):
                one.configure(dict(joules_cap=7))
            self.assertEqual(ProfileStore(Path(root) / 'a.json').snapshot()['joules_cap'], 50)

    def test_wave12_soft_cap_notice_and_endar_spire_role_wording(self):
        from kotor_player2 import persona
        from kotor_player2.settings_page import SECTIONS

        for sec in SECTIONS:
            paused = page(
                mod.DEFAULTS,
                section=sec,
                spent=120,
                daily=200,
                balance=4900,
            )
            self.assertLessEqual(len(paused['text']), 2000)
            self.assertTrue(all(len(ln) <= 46 for ln in paused['text'].splitlines()), (sec, paused['text']))
            if sec in ('hub', 'life', 'global'):
                flat = ' '.join(paused['text'].split())
                self.assertIn('Background lore paused for today', flat)
                self.assertIn('50% soft cap hit', flat)

        exhausted = page(mod.DEFAULTS, section='hub', spent=200, daily=200, balance=4800)
        self.assertIn('Daily cap reached', ' '.join(exhausted['text'].split()))

        self.assertNotIn('boarding-party sergeant', persona.BACKGROUNDS['soldier'])
        self.assertIn('Republic crew or a passenger', persona.PREMISE)
        self.assertIn('Sith forces attacked and boarded it', persona.PREMISE)

    def test_validate_spec_and_clip_utf8_enforce_byte_limits(self):
        from kotor_player2.settings_page import _clip_utf8, _validate_spec

        # 39 ASCII + 1 UTF-8 em-dash = 40 Python chars, but 42 UTF-8 bytes (> 40 C++ limit).
        over_title = 'COMLINK // Dantooine \u2014 Jedi Enclave Land'
        self.assertEqual(len(over_title), 40)
        self.assertEqual(len(over_title.encode('utf-8')), 42)
        with self.assertRaises(AssertionError):
            _validate_spec(dict(button='Menu', title=over_title, text='ok', rows=['1. Ok'], back='Close'))

        # Clipping in the middle of a 3-byte codepoint stays valid UTF-8 and <= max_bytes.
        for lim in (40, 22, 23):
            clipped = _clip_utf8('COMLINK // Dantooine \u2014 Jedi Enclave Landing Pad', lim)
            self.assertLessEqual(len(clipped.encode('utf-8')), lim)
            clipped.encode('utf-8').decode('utf-8')


if __name__ == '__main__':
    unittest.main()
