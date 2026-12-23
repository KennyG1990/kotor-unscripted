/*
 * Copyright (c) 2026 The reone project contributors
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <https://www.gnu.org/licenses/>.
 */

#include "reone/game/d20/speciestraits.h"

#include <cctype>
#include <string>

namespace reone {

namespace game {

namespace {

constexpr uint8_t skillBit(SkillType skill) {
    return static_cast<uint8_t>(1u << static_cast<int>(skill));
}

std::string normalizeSpeciesKey(std::string_view id) {
    size_t start = 0;
    size_t end = id.size();
    while (start < end && std::isspace(static_cast<unsigned char>(id[start]))) {
        ++start;
    }
    while (end > start && std::isspace(static_cast<unsigned char>(id[end - 1]))) {
        --end;
    }
    std::string out;
    out.reserve(end - start);
    for (size_t i = start; i < end; ++i) {
        out.push_back(static_cast<char>(std::tolower(static_cast<unsigned char>(id[i]))));
    }
    return out;
}

} // namespace

const std::vector<SpeciesTraitsSpec> &allSpeciesTraits() {
    static const std::vector<SpeciesTraitsSpec> kTraits = {
        // 1. Human: versatile +2/+1 ability choice, Defiant, 1 skill of choice (default Persuade).
        SpeciesTraitsSpec {
            "human",
            {0, 0, 0, 0, 0, 0},
            true,
            0, false, 0, 0,
            false, false, false, false,
            false, false, false, false,
            false, false, false, false, false, true,
            false, false, false, false,
            skillBit(SkillType::Persuade), true,
            {FeatType::Invalid, FeatType::Invalid, FeatType::Invalid, FeatType::Invalid},
            0},
        // 2. Twi'lek: Cha +2, Dex +1; Unarmed 1d4 finesse; Adv vs Poison & Disease, resist Poison; Persuade.
        SpeciesTraitsSpec {
            "twilek",
            {0, 1, 0, 0, 0, 2},
            false,
            4, true, 0, 0,
            true, true, true, false,
            false, false, false, false,
            false, false, false, false, false, false,
            false, false, false, false,
            skillBit(SkillType::Persuade), false,
            {FeatType::Invalid, FeatType::Invalid, FeatType::Invalid, FeatType::Invalid},
            0},
        // 3. Chiss: Int +2, Cha +1; Tech Resistance; Light/Medium Armor, Blaster, Blaster Rifle.
        SpeciesTraitsSpec {
            "chiss",
            {0, 0, 0, 2, 0, 1},
            false,
            0, false, 0, 0,
            false, false, false, false,
            true, false, false, false,
            false, false, false, false, false, false,
            false, false, false, false,
            0, false,
            {FeatType::ArmourProfLight, FeatType::ArmourProfMedium,
             FeatType::WeaponProficiencyBlaster, FeatType::WeaponProficiencyBlasterRifle},
            4},
        // 4. Mirialan: Dex +2, Int +1; Unarmed 1d4 finesse; Surprise Attack +2d6.
        SpeciesTraitsSpec {
            "mirialan",
            {0, 2, 0, 1, 0, 0},
            false,
            4, true, 0, 0,
            false, false, false, false,
            false, false, false, false,
            false, true, false, false, false, false,
            false, false, false, false,
            0, false,
            {FeatType::Invalid, FeatType::Invalid, FeatType::Invalid, FeatType::Invalid},
            0},
        // 5. Echani: Dex +2, Wis +1; Unarmed 1d6 finesse; Light Armor & Melee Weapons.
        SpeciesTraitsSpec {
            "echani",
            {0, 2, 0, 0, 1, 0},
            false,
            6, true, 0, 0,
            false, false, false, false,
            false, false, false, false,
            false, false, false, false, false, false,
            false, false, false, false,
            0, false,
            {FeatType::ArmourProfLight, FeatType::WeaponProficiencyMeleeWeapons,
             FeatType::Invalid, FeatType::Invalid},
            2},
        // 6. Rattataki: Wis +2, Dex +1; Unarmed 1d4 finesse; Surprise Attack +2d6.
        SpeciesTraitsSpec {
            "rattataki",
            {0, 1, 0, 0, 2, 0},
            false,
            4, true, 0, 0,
            false, false, false, false,
            false, false, false, false,
            false, true, false, false, false, false,
            false, false, false, false,
            0, false,
            {FeatType::Invalid, FeatType::Invalid, FeatType::Invalid, FeatType::Invalid},
            0},
        // 7. Zabrak: Con +2, Str +1; Unarmed 1d4 finesse; +1 HP/lvl; Second Heart; Persuade.
        SpeciesTraitsSpec {
            "zabrak",
            {1, 0, 2, 0, 0, 0},
            false,
            4, true, 0, 1,
            false, false, false, false,
            false, false, false, false,
            true, false, false, false, false, false,
            false, false, false, false,
            skillBit(SkillType::Persuade), false,
            {FeatType::Invalid, FeatType::Invalid, FeatType::Invalid, FeatType::Invalid},
            0},
        // 8. Cathar: Dex +2, Cha +1; Unarmed 1d6 finesse; Leonine Agility; Stealth.
        SpeciesTraitsSpec {
            "cathar",
            {0, 2, 0, 0, 0, 1},
            false,
            6, true, 0, 0,
            false, false, false, false,
            false, false, false, false,
            false, false, false, false, false, false,
            true, false, false, false,
            skillBit(SkillType::Stealth), false,
            {FeatType::Invalid, FeatType::Invalid, FeatType::Invalid, FeatType::Invalid},
            0},
        // 9. Miraluka: Wis +2, Cha +1.
        SpeciesTraitsSpec {
            "miraluka",
            {0, 0, 0, 0, 2, 1},
            false,
            0, false, 0, 0,
            false, false, false, false,
            false, false, false, false,
            false, false, false, false, false, false,
            false, false, false, false,
            0, false,
            {FeatType::Invalid, FeatType::Invalid, FeatType::Invalid, FeatType::Invalid},
            0},
        // 10. Devaronian: Con +2, Cha +1; Poison resist/adv; Tech Resistance; Persuade.
        SpeciesTraitsSpec {
            "devaronian",
            {0, 0, 2, 0, 0, 1},
            false,
            0, false, 0, 0,
            true, false, true, false,
            true, false, false, false,
            false, false, false, false, false, false,
            false, false, false, false,
            skillBit(SkillType::Persuade), false,
            {FeatType::Invalid, FeatType::Invalid, FeatType::Invalid, FeatType::Invalid},
            0},
        // 11. Wookiee: Str +2, Con +1; Claws 1d4 (no finesse); Natural Armor 13+Dex; Persuade.
        SpeciesTraitsSpec {
            "wookiee",
            {2, 0, 1, 0, 0, 0},
            false,
            4, false, 13, 0,
            false, false, false, false,
            false, false, false, false,
            false, false, false, false, false, false,
            false, false, false, false,
            skillBit(SkillType::Persuade), false,
            {FeatType::Invalid, FeatType::Invalid, FeatType::Invalid, FeatType::Invalid},
            0},
        // 12. Rodian: Dex +2, Con +1; Stealth.
        SpeciesTraitsSpec {
            "rodian",
            {0, 2, 1, 0, 0, 0},
            false,
            0, false, 0, 0,
            false, false, false, false,
            false, false, false, false,
            false, false, false, false, false, false,
            false, false, false, false,
            skillBit(SkillType::Stealth), false,
            {FeatType::Invalid, FeatType::Invalid, FeatType::Invalid, FeatType::Invalid},
            0},
        // 13. Duros: Dex +2, Int +1; Tech Resistance; Computer Use.
        SpeciesTraitsSpec {
            "duros",
            {0, 2, 0, 1, 0, 0},
            false,
            0, false, 0, 0,
            false, false, false, false,
            true, false, false, false,
            false, false, false, false, false, false,
            false, false, false, false,
            skillBit(SkillType::ComputerUse), false,
            {FeatType::Invalid, FeatType::Invalid, FeatType::Invalid, FeatType::Invalid},
            0},
        // 14. Trandoshan: Str +2, Wis +1; Claws 1d4; Natural Armor 12+Dex; Regenerative; Saving Face.
        SpeciesTraitsSpec {
            "trandoshan",
            {2, 0, 0, 0, 1, 0},
            false,
            4, false, 12, 0,
            false, false, false, false,
            false, false, false, false,
            false, false, false, true, true, false,
            false, false, false, false,
            0, false,
            {FeatType::Invalid, FeatType::Invalid, FeatType::Invalid, FeatType::Invalid},
            0},
        // 15. Tusken: Con +2, Str +1; Tech-Impaired; Blaster Rifle & Melee; Aggressive; Fearsome Roar.
        SpeciesTraitsSpec {
            "tusken",
            {1, 0, 2, 0, 0, 0},
            false,
            0, false, 0, 0,
            false, false, false, false,
            false, false, false, true,
            false, false, false, false, false, false,
            false, true, false, true,
            0, false,
            {FeatType::WeaponProficiencyBlasterRifle, FeatType::WeaponProficiencyMeleeWeapons,
             FeatType::Invalid, FeatType::Invalid},
            2},
        // 16. Rakata: Str +2, Int +1; Unarmed 1d6 (no finesse); Force-Insensitive; Adaptive Resilience.
        SpeciesTraitsSpec {
            "rakata",
            {2, 0, 0, 1, 0, 0},
            false,
            6, false, 0, 0,
            false, false, false, false,
            false, true, true, false,
            false, false, false, false, false, false,
            false, false, false, false,
            0, false,
            {FeatType::Invalid, FeatType::Invalid, FeatType::Invalid, FeatType::Invalid},
            0},
        // 17. Aqualish: Str +2, Cha +1; Aggressive.
        SpeciesTraitsSpec {
            "aqualish",
            {2, 0, 0, 0, 0, 1},
            false,
            0, false, 0, 0,
            false, false, false, false,
            false, false, false, false,
            false, false, false, false, false, false,
            false, true, false, false,
            0, false,
            {FeatType::Invalid, FeatType::Invalid, FeatType::Invalid, FeatType::Invalid},
            0},
        // 18. Weequay: Cha +2, Con +1; Natural Armor 13+Dex; Savage Attacks; Light Armor & Melee; Persuade.
        SpeciesTraitsSpec {
            "weequay",
            {0, 0, 1, 0, 0, 2},
            false,
            0, false, 13, 0,
            false, false, false, false,
            false, false, false, false,
            false, false, true, false, false, false,
            false, false, false, false,
            skillBit(SkillType::Persuade), false,
            {FeatType::ArmourProfLight, FeatType::WeaponProficiencyMeleeWeapons,
             FeatType::Invalid, FeatType::Invalid},
            2},
        // 19. Bith: Int +2, Dex +1; Sonic Sensitivity (disadvantage on Sonic saves).
        SpeciesTraitsSpec {
            "bith",
            {0, 1, 0, 2, 0, 0},
            false,
            0, false, 0, 0,
            false, false, false, true,
            false, false, false, false,
            false, false, false, false, false, false,
            false, false, false, false,
            0, false,
            {FeatType::Invalid, FeatType::Invalid, FeatType::Invalid, FeatType::Invalid},
            0},
        // 20. Quarren: Con +2, Wis +1; Ink Cloud.
        SpeciesTraitsSpec {
            "quarren",
            {0, 0, 2, 0, 1, 0},
            false,
            0, false, 0, 0,
            false, false, false, false,
            false, false, false, false,
            false, false, false, false, false, false,
            false, false, true, false,
            0, false,
            {FeatType::Invalid, FeatType::Invalid, FeatType::Invalid, FeatType::Invalid},
            0},
        // 21. Gand: Con +2, Int +1; Natural Armor 12+Dex; Poison resist/adv; Regenerative.
        SpeciesTraitsSpec {
            "gand",
            {0, 0, 2, 1, 0, 0},
            false,
            0, false, 12, 0,
            true, false, true, false,
            false, false, false, false,
            false, false, false, true, false, false,
            false, false, false, false,
            0, false,
            {FeatType::Invalid, FeatType::Invalid, FeatType::Invalid, FeatType::Invalid},
            0},
        // 22. Gran: Con +2, Wis +1; +1 HP/lvl.
        SpeciesTraitsSpec {
            "gran",
            {0, 0, 2, 0, 1, 0},
            false,
            0, false, 0, 1,
            false, false, false, false,
            false, false, false, false,
            false, false, false, false, false, false,
            false, false, false, false,
            0, false,
            {FeatType::Invalid, FeatType::Invalid, FeatType::Invalid, FeatType::Invalid},
            0},
        // 23. Sullustan: Int +2, Dex +1; Computer Use.
        SpeciesTraitsSpec {
            "sullustan",
            {0, 1, 0, 2, 0, 0},
            false,
            0, false, 0, 0,
            false, false, false, false,
            false, false, false, false,
            false, false, false, false, false, false,
            false, false, false, false,
            skillBit(SkillType::ComputerUse), false,
            {FeatType::Invalid, FeatType::Invalid, FeatType::Invalid, FeatType::Invalid},
            0},
        // 24. Selkath: Int +2, Cha +1; Claws 1d4 finesse; Force-Insensitive (non-Force only); Venomous Claws.
        SpeciesTraitsSpec {
            "selkath",
            {0, 0, 0, 2, 0, 1},
            false,
            4, true, 0, 0,
            false, false, false, false,
            false, false, true, false,
            false, false, false, false, false, false,
            false, false, false, false,
            0, false,
            {FeatType::Invalid, FeatType::Invalid, FeatType::Invalid, FeatType::Invalid},
            0,
            true},
    };
    return kTraits;
}

const SpeciesTraitsSpec *speciesTraits(std::string_view speciesId) {
    const std::string key = normalizeSpeciesKey(speciesId);
    if (key.empty()) {
        return nullptr;
    }
    for (const auto &entry : allSpeciesTraits()) {
        if (entry.speciesId == key) {
            return &entry;
        }
    }
    return nullptr;
}

int speciesAbilityBonusFor(
    const SpeciesTraitsSpec &spec,
    const std::array<int, 6> &baseScores,
    Ability ability) {
    const int idx = static_cast<int>(ability);
    if (idx < 0 || idx >= 6) {
        return 0;
    }
    if (!spec.versatileAbilityBonus) {
        return static_cast<int>(spec.abilityBonus[static_cast<size_t>(idx)]);
    }
    int bestIdx = 0;
    for (int i = 1; i < 6; ++i) {
        if (baseScores[static_cast<size_t>(i)] > baseScores[static_cast<size_t>(bestIdx)]) {
            bestIdx = i;
        }
    }
    int secondIdx = (bestIdx == 0) ? 1 : 0;
    for (int i = 0; i < 6; ++i) {
        if (i == bestIdx) {
            continue;
        }
        if (baseScores[static_cast<size_t>(i)] > baseScores[static_cast<size_t>(secondIdx)]) {
            secondIdx = i;
        }
    }
    if (idx == bestIdx) {
        return 2;
    }
    if (idx == secondIdx) {
        return 1;
    }
    return 0;
}

bool speciesHasProficiencyFeat(const SpeciesTraitsSpec &spec, FeatType feat) {
    if (feat == FeatType::Invalid) {
        return false;
    }
    for (uint8_t i = 0; i < spec.proficiencyFeatCount && i < spec.proficiencyFeats.size(); ++i) {
        if (spec.proficiencyFeats[i] == feat) {
            return true;
        }
    }
    return false;
}

} // namespace game

} // namespace reone
