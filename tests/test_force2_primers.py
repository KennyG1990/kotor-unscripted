"""FORCE-2 Persistent Galaxy Shatterpoint primers and companion build tests (#194)."""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / 'tests') not in sys.path:
    sys.path.insert(0, str(ROOT / 'tests'))

from kotor_player2 import build as build_mod  # noqa: E402
from kotor_player2 import mmo_director as dir_mod  # noqa: E402
from kotor_player2 import sandbox_server as srv_mod  # noqa: E402
from test_launcher_server import _make_fake_mod_root  # noqa: E402
from test_sandbox_server import FakeDedicatedHost, _entry  # noqa: E402


class Force2PrimersAndBuildTests(TestCase):
    def test_shatterpoint_rows_registered_as_force_primers_and_companion_legal(self):
        self.assertIn(329, dir_mod.FORCE_PRIMER_SPELLS)
        self.assertIn(330, dir_mod.FORCE_PRIMER_SPELLS)
        self.assertEqual(dir_mod.PRIMER_SPELL_LABELS.get(329), 'SENSE SHATTERPOINT')
        self.assertEqual(dir_mod.PRIMER_SPELL_LABELS.get(330), 'REVEAL SHATTERPOINT')

        opts = {
            'class': 4,
            'className': 'Jedi Consular',
            'level': 9,
            'ability': {'due': False, 'scores': []},
            'skills': {'points': 0, 'list': []},
            'feats': {'choices': 0, 'candidates': []},
            'powers': {
                'choices': 2,
                'candidates': [
                    {'id': 327, 'name': 'Rescue', 'description': 'Pull ally'},
                    {'id': 328, 'name': 'Share Life', 'description': 'Sacrifice HP to heal'},
                    {'id': 329, 'name': 'Sense Shatterpoint', 'description': '2 attacks Advantage'},
                    {'id': 330, 'name': 'Reveal Shatterpoint', 'description': 'Mark target weak point'},
                    {'id': 331, 'name': 'Beacon of Hope', 'description': 'Will Advantage & max heal'},
                ],
            },
            'recommended': 'c4|a-1|s|f|p327,328',
        }
        choice, summary = build_mod.legal_level_choice(opts, {'powers': [327, 331]})
        parsed = build_mod.parse_choice(choice)
        self.assertEqual(parsed['powers'], [327, 331])
        self.assertEqual(summary['powers'], ['Rescue', 'Beacon of Hope'])

    def test_sense_and_reveal_shatterpoint_combos_enforce_coop_and_alignment_rules(self):
        with tempfile.TemporaryDirectory() as td:
            mod_root = _make_fake_mod_root(Path(td) / 'mod')
            host = FakeDedicatedHost(module='tar_m05aa')
            host.clients = [
                {
                    'id': 1, 'name': 'Aria',
                    'guest': {'id': 101, 'name': 'Aria', 'level': 12, 'hp': 120, 'maxHp': 120,
                              'dead': False, 'x': 10.0, 'y': 10.0, 'z': 0.0, 'xp': 0, 'credits': 0, 'goodEvil': 85},
                },
                {
                    'id': 2, 'name': 'Lyra',
                    'guest': {'id': 102, 'name': 'Lyra', 'level': 12, 'hp': 120, 'maxHp': 120,
                              'dead': False, 'x': 12.0, 'y': 10.0, 'z': 0.0, 'xp': 0, 'credits': 0, 'goodEvil': 85},
                },
                {
                    'id': 3, 'name': 'Malgus',
                    'guest': {'id': 103, 'name': 'Malgus', 'level': 12, 'hp': 120, 'maxHp': 120,
                              'dead': False, 'x': 14.0, 'y': 10.0, 'z': 0.0, 'xp': 0, 'credits': 0, 'goodEvil': 15},
                },
            ]
            cfg = srv_mod.SandboxServerConfig(zone_id='tar_m05aa', port=29194, bot_count=0).clean()
            d = srv_mod.SandboxServerDaemon(mod_root, host, Path(td) / 'srv', cfg, seed=7)
            d.initialize_world()
            d._handle_align_command('Aria', _entry(host, 'Aria'), 'light')
            d._handle_align_command('Lyra', _entry(host, 'Lyra'), 'light')
            d._handle_align_command('Malgus', _entry(host, 'Malgus'), 'dark')

            target_id = int(d.boss['id']) if d.boss else 901

            # 1. Sense Shatterpoint (329) -> self-detonation refused; same-alignment partner detonates.
            d._poll_force_combos(host.clients, {}, 100.0, guest_actions={'101': [
                {'type': 'cast_spell_at_object', 'spell': 329, 'target': target_id},
            ]})
            self.assertEqual(d.force_combos_triggered, 0)
            d._poll_force_combos(host.clients, {}, 101.0, guest_actions={'101': [
                {'type': 'cast_spell_at_object', 'spell': 49, 'target': target_id},
            ]})
            self.assertEqual(d.force_combos_triggered, 0)
            # Light vs Dark pair refused (not in party)
            d._poll_force_combos(host.clients, {}, 101.5, guest_actions={'103': [
                {'type': 'cast_spell_at_object', 'spell': 49, 'target': target_id},
            ]})
            self.assertEqual(d.force_combos_triggered, 0)
            # Same-alignment Light partner Lyra detonates -> SHATTERPOINT!
            d._poll_force_combos(host.clients, {}, 102.0, guest_actions={'102': [
                {'type': 'cast_spell_at_object', 'spell': 49, 'target': target_id},
            ]})
            self.assertEqual(d.force_combos_triggered, 1)
            self.assertTrue(any('SHATTERPOINT!' in e for e in d.events))

            # 2. Reveal Shatterpoint (330) -> partner ForceThrow detonator triggers SHATTERPOINT!
            d._poll_force_combos(host.clients, {}, 106.0, guest_actions={'101': [
                {'type': 'cast_spell_at_object', 'spell': 330, 'target': target_id},
            ]})
            d._poll_force_combos(host.clients, {}, 107.0, guest_actions={'102': [
                {'type': 'cast_spell_at_object', 'spell': 4, 'target': target_id},
            ]})
            self.assertEqual(d.force_combos_triggered, 2)

            # 3. Real C++ k2merge.cpp rows 329/330 stay aligned with Python FORCE_PRIMER_SPELLS & PRIMER_SPELL_LABELS.
            k2merge_text = (ROOT / 'engine' / 'src' / 'libs' / 'resource' / 'k2merge.cpp').read_text(encoding='utf-8')
            self.assertIn('{kOwnSpellForce2StartRow + 2, "SW_SENSE_SHATTERPOINT"', k2merge_text)
            self.assertIn('{kOwnSpellForce2StartRow + 3, "SW_REVEAL_SHATTERPOINT"', k2merge_text)
            self.assertIn('constexpr int kOwnSpellForce2StartRow = 327;', (ROOT / 'engine' / 'include' / 'reone' / 'resource' / 'k2merge.h').read_text(encoding='utf-8'))
