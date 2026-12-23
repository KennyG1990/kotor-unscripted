"""FORCE-3 SW5e Guardian Auras Python build.py & C++ registry parity tests (#195)."""
from __future__ import annotations

import sys
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kotor_player2 import arms as arms_mod  # noqa: E402
from kotor_player2 import build as build_mod  # noqa: E402


class Force3GuardianAurasTests(TestCase):
    def test_guardian_aura_ids_match_cpp_registry_and_headers(self):
        expected_ids = {
            arms_mod.AURA_CONQUEST: "SW_AURA_CONQUEST",
            arms_mod.AURA_CONVICTION: "SW_AURA_CONVICTION",
            arms_mod.AURA_HATRED: "SW_AURA_HATRED",
            arms_mod.AURA_PRESENCE: "SW_AURA_PRESENCE",
            arms_mod.AURA_PROTECTION: "SW_AURA_PROTECTION",
            arms_mod.AURA_VIGOR: "SW_AURA_VIGOR",
            arms_mod.AURA_WARDING: "SW_AURA_WARDING",
        }
        self.assertEqual(set(expected_ids), set(arms_mod.GUARDIAN_AURAS))
        self.assertEqual(set(range(326, 333)), set(arms_mod.GUARDIAN_AURAS))

        k2merge_h = (ROOT / "engine" / "include" / "reone" / "resource" / "k2merge.h").read_text(encoding="utf-8")
        k2merge_cpp = (ROOT / "engine" / "src" / "libs" / "resource" / "k2merge.cpp").read_text(encoding="utf-8")
        tac_h = (ROOT / "engine" / "include" / "reone" / "game" / "d20" / "tacticalabilities.h").read_text(encoding="utf-8")

        self.assertIn("constexpr int kOwnSpellForce3StartRow = 332;", k2merge_h)
        self.assertIn("constexpr int kOwnFeatForce3StartRow = 326;", k2merge_h)
        self.assertIn("constexpr int kGuardianGuard = 332;", tac_h)
        self.assertIn("constexpr int kFirstGuardianAuraFeat = kFeatAuraConquest;", tac_h)
        self.assertIn("constexpr int kLastGuardianAuraFeat = kFeatAuraWarding;", tac_h)
        self.assertIn('{kOwnSpellForce3StartRow + 0, "SW_GUARDIAN_GUARD"', k2merge_cpp)
        for idx, (_fid, label) in enumerate(expected_ids.items()):
            self.assertIn(f'{{kOwnFeatForce3StartRow + {idx}, "{label}"', k2merge_cpp)
        for col in ("jgd_list", "jwm_list", "wpm_list", "sma_list", "smr_list"):
            self.assertIn(f'setCol(cells, "{col}", "1");', k2merge_cpp)

    def test_build_allows_one_guardian_aura_and_trims_second_in_same_level(self):
        opts = {
            "class": 3,
            "className": "Jedi Guardian",
            "level": 3,
            "ability": {"due": False, "scores": []},
            "skills": {"points": 0, "list": []},
            "feats": {
                "choices": 2,
                "candidates": [
                    {"id": 330, "name": "Aura of Protection", "description": "Redirect guarded ally hit"},
                    {"id": 331, "name": "Aura of Vigor", "description": "Temp HP to nearby allies"},
                    {"id": 47, "name": "Toughness", "description": "+1 HP per level"},
                ],
            },
            "powers": {"choices": 0, "candidates": []},
            "recommended": "c3|a-1|s|f331,47|p",
        }
        choice, summary = build_mod.legal_level_choice(opts, {"feats": [331, 330]})
        parsed = build_mod.parse_choice(choice)
        self.assertTrue(summary["trimmed"])
        self.assertEqual(parsed["feats"], [331, 47])
        self.assertEqual(summary["feats"], ["Aura of Vigor", "Toughness"])
