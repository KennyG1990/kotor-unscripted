"""PROG-1 Non-Force Level 30-50 Capstones Python arms.py & C++ registry parity tests (#201)."""
from __future__ import annotations

import re
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kotor_player2 import arms as arms_mod  # noqa: E402
from kotor_player2 import build as build_mod  # noqa: E402
from kotor_player2 import companion_progression as comp_prog  # noqa: E402


class Prog1CapstoneTests(TestCase):
    def test_capstone_ids_match_cpp_registry_and_headers(self):
        class_expected = [
            (arms_mod.CAPSTONE_MASTER_OF_COMBAT, "SW_CAPSTONE_MASTER_OF_COMBAT", "kFeatCapstoneMasterOfCombat"),
            (arms_mod.CAPSTONE_FOE_SLAYER, "SW_CAPSTONE_FOE_SLAYER", "kFeatCapstoneFoeSlayer"),
            (arms_mod.CAPSTONE_STROKE_OF_LUCK, "SW_CAPSTONE_STROKE_OF_LUCK", "kFeatCapstoneStrokeOfLuck"),
        ]
        ability_expected = [
            (arms_mod.CAPSTONE_TITANS_POWER, "SW_CAPSTONE_TITANS_POWER", "kFeatCapstoneTitansPower"),
            (arms_mod.CAPSTONE_BLINDING_AGILITY, "SW_CAPSTONE_BLINDING_AGILITY", "kFeatCapstoneBlindingAgility"),
            (arms_mod.CAPSTONE_UNNATURAL_RESILIENCE, "SW_CAPSTONE_UNNATURAL_RESILIENCE", "kFeatCapstoneUnnaturalResilience"),
            (arms_mod.CAPSTONE_CUNNING_INTELLECT, "SW_CAPSTONE_CUNNING_INTELLECT", "kFeatCapstoneCunningIntellect"),
            (arms_mod.CAPSTONE_EXALTED_AWARENESS, "SW_CAPSTONE_EXALTED_AWARENESS", "kFeatCapstoneExaltedAwareness"),
            (arms_mod.CAPSTONE_OVERWHELMING_PRESENCE, "SW_CAPSTONE_OVERWHELMING_PRESENCE", "kFeatCapstoneOverwhelmingPresence"),
        ]

        self.assertEqual({341, 342, 343}, set(arms_mod.CLASS_CAPSTONE_FEATS))
        self.assertEqual({344, 345, 346, 347, 348, 349}, set(arms_mod.ABILITY_CAPSTONE_FEATS))
        self.assertEqual({fid for fid, _, _ in class_expected}, set(arms_mod.CLASS_CAPSTONE_FEATS))
        self.assertEqual({fid for fid, _, _ in ability_expected}, set(arms_mod.ABILITY_CAPSTONE_FEATS))

        k2merge_h = (ROOT / "engine" / "include" / "reone" / "resource" / "k2merge.h").read_text(encoding="utf-8")
        k2merge_cpp = (ROOT / "engine" / "src" / "libs" / "resource" / "k2merge.cpp").read_text(encoding="utf-8")
        tactical_h = (ROOT / "engine" / "include" / "reone" / "game" / "d20" / "tacticalabilities.h").read_text(encoding="utf-8")

        m_free = re.search(r"constexpr int kOwnSpellFirstFreeStringIndex = (\d+);", k2merge_h)
        self.assertIsNotNone(m_free, "kOwnSpellFirstFreeStringIndex missing from k2merge.h")
        self.assertGreaterEqual(int(m_free.group(1)), 166)
        self.assertIn("constexpr int kOwnFeatProg1StartRow = 341;", k2merge_h)
        for fid, label, sym in class_expected + ability_expected:
            offset = fid - 341
            self.assertIn(f"constexpr int {sym} = {fid};", tactical_h)
            self.assertIn(f'{{kOwnFeatProg1StartRow + {offset}, "{label}"', k2merge_cpp)

    def test_build_allows_prog1_ability_capstones_for_companions(self):
        opts = {
            "class": 0,
            "className": "Soldier",
            "level": 38,
            "ability": {"due": False, "scores": []},
            "skills": {"points": 0, "list": []},
            "feats": {
                "choices": 1,
                "candidates": [
                    {
                        "id": arms_mod.CAPSTONE_TITANS_POWER,
                        "name": "Titan's Power",
                        "description": "+6 Fortitude; missed melee deals Str modifier damage",
                    },
                ],
            },
            "powers": {"choices": 0, "candidates": []},
            "recommended": f"c0|a-1|s|f{arms_mod.CAPSTONE_TITANS_POWER}|p",
        }
        prompt = build_mod.level_request(opts)
        self.assertIn("Titan's Power", prompt)
        self.assertNotIn("CANNOT BE TAKEN NOW", prompt)

        choice, summary = build_mod.legal_level_choice(opts, {"feats": [arms_mod.CAPSTONE_TITANS_POWER]})
        parsed = build_mod.parse_choice(choice)
        self.assertFalse(summary["trimmed"])
        self.assertEqual(parsed["feats"], [arms_mod.CAPSTONE_TITANS_POWER])
        self.assertEqual(summary["feats"], ["Titan's Power"])

    def test_lv40_ability_unlock_updates_effective_choices_candidates_and_prompt(self):
        unnatural = {
            "id": arms_mod.CAPSTONE_UNNATURAL_RESILIENCE,
            "name": "Unnatural Resilience",
            "description": "+6 Fortitude; healing floor half level + Con mod",
        }
        opts = {
            "class": 0,
            "className": "Soldier",
            "level": 40,
            "ability": {
                "due": True,
                "scores": [
                    {"id": 0, "name": "strength", "score": 22},
                    {"id": 1, "name": "dexterity", "score": 14},
                    {"id": 2, "name": "constitution", "score": 19},
                    {"id": 3, "name": "intelligence", "score": 10},
                    {"id": 4, "name": "wisdom", "score": 12},
                    {"id": 5, "name": "charisma", "score": 10},
                ],
                "featChoices": {"2": 1},
                "unlocksFeats": {"2": [unnatural]},
            },
            "skills": {"points": 0, "list": []},
            "feats": {
                "baseChoices": 0,
                "choices": 0,
                "candidates": [],
            },
            "powers": {"choices": 0, "candidates": []},
            "recommended": f"c0|a2|s|f{arms_mod.CAPSTONE_UNNATURAL_RESILIENCE}|p",
        }
        prompt = build_mod.level_request(opts)
        self.assertNotIn("FEATS: none this level; answer an empty list.", prompt)
        self.assertIn("raising id 2 constitution gives 1 choice(s)", prompt)
        self.assertIn(
            f"id {arms_mod.CAPSTONE_UNNATURAL_RESILIENCE} Unnatural Resilience: +6 Fortitude; healing floor half level + Con mod [available if raising constitution]",
            prompt,
        )
        self.assertIn(f"raising to 20 unlocks feat: id {arms_mod.CAPSTONE_UNNATURAL_RESILIENCE} Unnatural Resilience", prompt)

        choice, summary = build_mod.legal_level_choice(
            opts, {"ability": 2, "feats": [arms_mod.CAPSTONE_UNNATURAL_RESILIENCE]}
        )
        parsed = build_mod.parse_choice(choice)
        self.assertEqual(parsed["ability"], 2)
        self.assertEqual(parsed["feats"], [arms_mod.CAPSTONE_UNNATURAL_RESILIENCE])
        self.assertEqual(summary["feats"], ["Unnatural Resilience"])

        # Fallback to recommended when wanted is None also preserves CON +20 and 346 cleanly.
        choice_rec, summary_rec = build_mod.legal_level_choice(opts, None)
        parsed_rec = build_mod.parse_choice(choice_rec)
        self.assertEqual(parsed_rec["ability"], 2)
        self.assertEqual(parsed_rec["feats"], [arms_mod.CAPSTONE_UNNATURAL_RESILIENCE])
        self.assertEqual(summary_rec["feats"], ["Unnatural Resilience"])

    def test_companion_progression_behind_does_not_waste_ability_capstones(self):
        facts = {
            "feats": [
                {"id": 30, "name": "Rapid Shot", "use": "ranged"},
                {"id": 92, "name": "Improved Rapid Shot", "use": "ranged", "after": [30]},
                {"id": 32, "name": "Weapon Focus: Blaster Pistol"},
                {"id": 344, "name": "Titan's Power"},
            ],
            "kinds": [
                {"base": 12, "label": "Blaster_Pistol", "weapon": True, "ranged": True, "focus": 32, "needs": [39]},
            ],
        }
        own = {
            "level": 38,
            "feats": [
                {"id": 30, "name": "Rapid Shot"},
                {"id": 39, "name": "Weapon Proficiency: Blaster Pistol"},
            ],
        }
        gear = {
            "slots": [
                {"slot": 1, "item": {"tpl": "g_a_clothes01", "name": "Clothing"}},
                {"slot": 4, "item": {"tpl": "g_w_blstrpstl001", "name": "Blaster Pistol", "baseItem": 12, "slots": [4, 5]}},
            ],
            "bag": [],
        }
        opts = {
            "class": 0,
            "className": "Soldier",
            "level": 38,
            "ability": {"due": False, "scores": []},
            "skills": {"points": 0, "list": []},
            "feats": {
                "baseChoices": 1,
                "choices": 2,
                "candidates": [
                    {"id": 92, "name": "Improved Rapid Shot", "description": "Ranged feat"},
                    {"id": 32, "name": "Weapon Focus: Blaster Pistol", "description": "Pistol focus"},
                    {"id": arms_mod.CAPSTONE_TITANS_POWER, "name": "Titan's Power", "description": "+6 Fortitude; melee graze"},
                ],
            },
            "powers": {"choices": 0, "candidates": []},
            "recommended": f"c0|a-1|s|f92,{arms_mod.CAPSTONE_TITANS_POWER}|p",
        }
        ctrl = SimpleNamespace(
            bridge=SimpleNamespace(fight_facts=lambda: facts),
            state={"context": {"own_sheet": own}, "gear": gear},
            profile=SimpleNamespace(snapshot=lambda: {"discipline": {}, "alignment": 50}),
            _own_alignment=lambda: 50,
            _arms_facts=lambda: facts,
            _memory=lambda: SimpleNamespace(select=lambda **_kw: []),
        )
        enriched = comp_prog._with_arms(ctrl, opts)
        self.assertNotIn(arms_mod.CAPSTONE_TITANS_POWER, enriched["wasted"])
        prompt = build_mod.level_request(enriched)
        self.assertNotIn("Titan's Power: +6 Fortitude; melee graze [CANNOT BE TAKEN NOW]", prompt)

        # Even if the model tries to put two non-capstone feats in both slots, legal_level_choice
        # enforces baseChoices=1 on non-capstones and fills the bonus slot with Titan's Power.
        choice, summary = build_mod.legal_level_choice(enriched, {"feats": [92, 32]})
        parsed = build_mod.parse_choice(choice)
        self.assertTrue(summary["trimmed"])
        self.assertEqual(parsed["feats"], [92, arms_mod.CAPSTONE_TITANS_POWER])

    def test_lv48_base_plus_ability_unlock_prompt_shows_conditional_count_and_unlocked_feat(self):
        unnatural = {
            "id": arms_mod.CAPSTONE_UNNATURAL_RESILIENCE,
            "name": "Unnatural Resilience",
            "description": "+6 Fortitude; healing floor half level + Con mod",
        }
        opts = {
            "class": 0,
            "className": "Soldier",
            "level": 48,
            "ability": {
                "due": True,
                "scores": [
                    {"id": 0, "name": "strength", "score": 22},
                    {"id": 1, "name": "dexterity", "score": 14},
                    {"id": 2, "name": "constitution", "score": 19},
                ],
                "featChoices": {"2": 2},
                "unlocksFeats": {"2": [unnatural]},
            },
            "skills": {"points": 0, "list": []},
            "feats": {
                "baseChoices": 1,
                "choices": 1,
                "abilityCapstoneLimit": 1,
                "candidates": [{"id": 92, "name": "Improved Rapid Shot", "description": "Ranged feat"}],
            },
            "powers": {"choices": 0, "candidates": []},
            "recommended": "c0|a0|s|f92|p",
        }
        prompt = build_mod.level_request(opts)
        self.assertIn("FEATS: choose 1 by id (or 2 if raising id 2 constitution).", prompt)
        self.assertIn(
            f"id {arms_mod.CAPSTONE_UNNATURAL_RESILIENCE} Unnatural Resilience: +6 Fortitude; healing floor half level + Con mod [available if raising constitution]",
            prompt,
        )

    def test_lv45_ability_capstone_limit_respects_already_owned_capstones(self):
        base_opts = {
            "class": 0,
            "className": "Soldier",
            "level": 45,
            "ability": {"due": False, "scores": []},
            "skills": {"points": 0, "list": []},
            "feats": {
                "baseChoices": 1,
                "choices": 2,
                "abilityCapstoneLimit": 1,
                "candidates": [
                    {"id": 92, "name": "Improved Rapid Shot", "description": "Ranged feat"},
                    {"id": arms_mod.CAPSTONE_BLINDING_AGILITY, "name": "Blinding Agility", "description": "+6 Reflex"},
                    {"id": arms_mod.CAPSTONE_UNNATURAL_RESILIENCE, "name": "Unnatural Resilience", "description": "+6 Fort"},
                ],
            },
            "powers": {"choices": 0, "candidates": []},
            "recommended": f"c0|a-1|s|f92,{arms_mod.CAPSTONE_BLINDING_AGILITY}|p",
        }
        choice, summary = build_mod.legal_level_choice(
            base_opts,
            {"feats": [arms_mod.CAPSTONE_BLINDING_AGILITY, arms_mod.CAPSTONE_UNNATURAL_RESILIENCE]},
        )
        parsed = build_mod.parse_choice(choice)
        self.assertTrue(summary["trimmed"])
        self.assertEqual(parsed["feats"], [arms_mod.CAPSTONE_BLINDING_AGILITY, 92])

        opts_two = {**base_opts, "feats": {**base_opts["feats"], "abilityCapstoneLimit": 2}}
        choice2, summary2 = build_mod.legal_level_choice(
            opts_two,
            {"feats": [arms_mod.CAPSTONE_BLINDING_AGILITY, arms_mod.CAPSTONE_UNNATURAL_RESILIENCE]},
        )
        parsed2 = build_mod.parse_choice(choice2)
        self.assertFalse(summary2["trimmed"])
        self.assertEqual(
            parsed2["feats"],
            [arms_mod.CAPSTONE_BLINDING_AGILITY, arms_mod.CAPSTONE_UNNATURAL_RESILIENCE],
        )

    def test_with_arms_ignores_prefer_and_due_when_base_feat_choices_zero(self):
        facts = {
            "feats": [
                {"id": 30, "name": "Rapid Shot", "use": "ranged"},
                {"id": 92, "name": "Improved Rapid Shot", "use": "ranged", "after": [30]},
                {"id": 32, "name": "Weapon Focus: Blaster Pistol"},
            ],
            "kinds": [
                {"base": 12, "label": "Blaster_Pistol", "weapon": True, "ranged": True, "focus": 32, "needs": [39]},
            ],
        }
        own = {
            "level": 40,
            "feats": [
                {"id": 30, "name": "Rapid Shot"},
                {"id": 39, "name": "Weapon Proficiency: Blaster Pistol"},
            ],
        }
        gear = {
            "slots": [
                {"slot": 1, "item": {"tpl": "g_a_clothes01", "name": "Clothing"}},
                {"slot": 4, "item": {"tpl": "g_w_blstrpstl001", "name": "Blaster Pistol", "baseItem": 12, "slots": [4, 5]}},
            ],
            "bag": [],
        }
        opts = {
            "class": 0,
            "className": "Soldier",
            "level": 40,
            "ability": {"due": True, "scores": []},
            "skills": {"points": 0, "list": []},
            "feats": {
                "baseChoices": 0,
                "choices": 0,
                "candidates": [
                    {"id": 92, "name": "Improved Rapid Shot", "description": "Ranged feat"},
                    {"id": 32, "name": "Weapon Focus: Blaster Pistol", "description": "Pistol focus"},
                ],
            },
            "powers": {"choices": 0, "candidates": []},
            "recommended": "c0|a0|s|f|p",
        }
        ctrl = SimpleNamespace(
            bridge=SimpleNamespace(fight_facts=lambda: facts),
            state={"context": {"own_sheet": own}, "gear": gear},
            profile=SimpleNamespace(snapshot=lambda: {"discipline": {}, "alignment": 50}),
            _own_alignment=lambda: 50,
            _arms_facts=lambda: facts,
            _memory=lambda: SimpleNamespace(select=lambda **_kw: []),
        )
        enriched = comp_prog._with_arms(ctrl, opts)
        self.assertEqual(enriched["prefer"], [])
        self.assertEqual(enriched["wasted"], [])
        self.assertNotIn("This time the feat is for that", enriched["fight_now"])
