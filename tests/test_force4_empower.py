"""FORCE-4 SW5e Force-Empowered Casting Python build.py & C++ registry parity tests (#196)."""
from __future__ import annotations

import sys
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kotor_player2 import arms as arms_mod  # noqa: E402
from kotor_player2 import build as build_mod  # noqa: E402


class Force4EmpowerTests(TestCase):
    def test_empower_ids_match_cpp_registry_and_headers(self):
        expected = [
            (arms_mod.EMPOWER_DISTANT, "SW_FEAT_EMPOWER_DISTANT", "SW_EMPOWER_DISTANT"),
            (arms_mod.EMPOWER_EXTENDED, "SW_FEAT_EMPOWER_EXTENDED", "SW_EMPOWER_EXTENDED"),
            (arms_mod.EMPOWER_HEIGHTENED, "SW_FEAT_EMPOWER_HEIGHTENED", "SW_EMPOWER_HEIGHTENED"),
            (arms_mod.EMPOWER_QUICKENED, "SW_FEAT_EMPOWER_QUICKENED", "SW_EMPOWER_QUICKENED"),
            (arms_mod.EMPOWER_TWINNED, "SW_FEAT_EMPOWER_TWINNED", "SW_EMPOWER_TWINNED"),
            (arms_mod.EMPOWER_LINGERING, "SW_FEAT_EMPOWER_LINGERING", "SW_EMPOWER_LINGERING"),
            (arms_mod.EMPOWER_REFOCUSED, "SW_FEAT_EMPOWER_REFOCUSED", "SW_EMPOWER_REFOCUSED"),
            (arms_mod.EMPOWER_SEEKING, "SW_FEAT_EMPOWER_SEEKING", "SW_EMPOWER_SEEKING"),
        ]
        self.assertEqual(set(fid for fid, _, _ in expected), set(arms_mod.FORCE_EMPOWER_FEATS))
        self.assertEqual(set(range(333, 341)), set(arms_mod.FORCE_EMPOWER_FEATS))

        k2merge_h = (ROOT / "engine" / "include" / "reone" / "resource" / "k2merge.h").read_text(encoding="utf-8")
        k2merge_cpp = (ROOT / "engine" / "src" / "libs" / "resource" / "k2merge.cpp").read_text(encoding="utf-8")
        empower_h = (ROOT / "engine" / "include" / "reone" / "game" / "d20" / "empower.h").read_text(encoding="utf-8")

        self.assertIn("constexpr int kOwnSpellForce4StartRow = 333;", k2merge_h)
        self.assertIn("constexpr int kOwnFeatForce4StartRow = 333;", k2merge_h)
        self.assertIn("constexpr int kEmpowerUserType = 7;", empower_h)
        self.assertIn("constexpr int kFirstEmpowerFeat = 333;", empower_h)
        self.assertIn("constexpr int kLastEmpowerFeat = 340;", empower_h)
        self.assertIn("constexpr int kOptionCount = 8;", empower_h)

        for idx, (_fid, feat_label, spell_label) in enumerate(expected):
            self.assertIn(f'{{kOwnSpellForce4StartRow + {idx}, "{spell_label}"', k2merge_cpp)
            self.assertIn(f'{{kOwnFeatForce4StartRow + {idx}, "{feat_label}"', k2merge_cpp)
        for col in ("jcn_list", "jma_list", "jm_list", "slo_list", "sl_list"):
            self.assertIn(f'setCol(cells, "{col}", "1");', k2merge_cpp)

    def test_build_skips_force4_feats_for_companions_and_bars_in_prompt(self):
        opts = {
            "class": 4,
            "className": "Jedi Consular",
            "level": 2,
            "ability": {"due": False, "scores": []},
            "skills": {"points": 0, "list": []},
            "feats": {
                "choices": 1,
                "candidates": [
                    {"id": 335, "name": "Heightened Power", "description": "Disadvantage on one save"},
                    {"id": 337, "name": "Twinned Power", "description": "Target a second creature"},
                    {"id": 47, "name": "Toughness", "description": "+1 HP per level"},
                ],
            },
            "powers": {"choices": 0, "candidates": []},
            "recommended": "c4|a-1|s|f335|p",
        }
        prompt = build_mod.level_request(opts)
        self.assertIn("id 335 Heightened Power: Disadvantage on one save [CANNOT BE TAKEN NOW]", prompt)
        self.assertIn("id 337 Twinned Power: Target a second creature [CANNOT BE TAKEN NOW]", prompt)
        self.assertNotIn("Toughness [CANNOT BE TAKEN NOW]", prompt)

        choice, summary = build_mod.legal_level_choice(opts, {"feats": [335]})
        parsed = build_mod.parse_choice(choice)
        self.assertTrue(summary["trimmed"])
        self.assertEqual(parsed["feats"], [47])
        self.assertEqual(summary["feats"], ["Toughness"])

        choice_default, _ = build_mod.legal_level_choice(opts, None)
        self.assertEqual(build_mod.parse_choice(choice_default)["feats"], [47])

    def test_build_falls_back_to_force4_only_if_no_other_feat_exists(self):
        opts = {
            "class": 4,
            "className": "Jedi Consular",
            "level": 2,
            "ability": {"due": False, "scores": []},
            "skills": {"points": 0, "list": []},
            "feats": {
                "choices": 1,
                "candidates": [
                    {"id": 333, "name": "Distant Power", "description": "Double range"},
                ],
            },
            "powers": {"choices": 0, "candidates": []},
            "recommended": "c4|a-1|s|f333|p",
        }
        choice, summary = build_mod.legal_level_choice(opts, None)
        self.assertEqual(build_mod.parse_choice(choice)["feats"], [333])
        self.assertEqual(summary["feats"], ["Distant Power"])

    def test_build_preserves_non_empower_prefer_behavior_when_wasted_empty(self):
        opts = {
            "class": 4,
            "className": "Jedi Consular",
            "level": 3,
            "ability": {"due": False, "scores": []},
            "skills": {"points": 0, "list": []},
            "feats": {
                "choices": 1,
                "candidates": [
                    {"id": 47, "name": "Toughness", "description": "+1 HP per level"},
                    {"id": 15, "name": "Conditioning", "description": "+1 saves"},
                    {"id": 333, "name": "Distant Power", "description": "Double range"},
                ],
            },
            "powers": {"choices": 0, "candidates": []},
            "prefer": [15],
            "recommended": "c4|a-1|s|f47|p",
        }
        choice, summary = build_mod.legal_level_choice(opts, None)
        self.assertFalse(summary["trimmed"])
        self.assertEqual(build_mod.parse_choice(choice)["feats"], [47])
