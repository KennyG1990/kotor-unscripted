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

#pragma once

#include "reone/game/d20/sw5erules.h"
#include "reone/game/types.h"

#include <array>
#include <cstdint>
#include <string_view>
#include <vector>

namespace reone {

namespace game {

/**
 * RACE-5: Pure static SW5e gameplay trait profile for a playable species ID.
 * Holds no runtime state; Creature caches and evaluates active hooks only when
 * `Game::speciesTraitsEnabled()` is enabled.
 */
struct SpeciesTraitsSpec {
    std::string_view speciesId;
    /** SW5e +2/+1 ability score increases ordered [Str, Dex, Con, Int, Wis, Cha]. */
    std::array<int8_t, 6> abilityBonus {0, 0, 0, 0, 0, 0};
    /** True for Human (+2 highest base ability, +1 second-highest base ability). */
    bool versatileAbilityBonus {false};

    int unarmedDieSides {0}; // 0 = engine default (1d3)
    bool unarmedFinesse {false};
    int naturalArmorBase {0}; // 0 = none; 12 or 13 + Dex floor when unarmored/light
    int bonusHpPerLevel {0};  // stacks with Toughness

    bool advantagePoisonSave {false};
    bool advantageDiseaseSave {false};
    bool resistPoisonDamage {false};
    bool disadvantageSonicSave {false};

    bool techResistance {false};     // advantage on saves vs GEAR-1 gadget rows
    bool adaptiveResilience {false}; // advantage on saves vs GEAR-1 gadget rows
    bool forceInsensitive {false};   // Rakata: no Force powers or Force classes
    bool techImpaired {false};       // Tusken: cannot activate GEAR-1 gadget rows

    bool hasSecondHeart {false};     // Zabrak: 0->1 HP once/long rest (shared cheat-death gate)
    bool hasSurpriseAttack {false};  // Mirialan, Rattataki: +2d6 once/combat vs !inCombat target
    bool hasSavageAttacks {false};   // Weequay: extra melee weapon die on crit
    bool hasRegenerative {false};    // Trandoshan, Gand: reaction heal 1 Hit Die + Con mod
    bool hasSavingFace {false};      // Trandoshan: +allies within 9m (max 5) on miss/fail if turning; short rest
    bool hasDefiant {false};         // Human: +1d4 on own/ally miss/fail within 9m that 1d4 can turn; short rest

    bool hasLeonineAgility {false};  // Cathar: SW_LEONINE_AGILITY (double speed 3s, recharge stand still 3s)
    bool hasAggressive {false};      // Tusken, Aqualish: SW_AGGRESSIVE (double speed toward target 3s, 3s CD)
    bool hasInkCloud {false};        // Quarren: SW_INK_CLOUD (3m cone, Con save or blinded 6s, prof/long rest)
    bool hasFearsomeRoar {false};    // Tusken: SW_FEARSOME_ROAR (Fear effect, 1/long rest)

    uint8_t skillMask {0};           // bitmask over SkillType 0..7
    bool humanFlexibleSkill {false}; // Human: host/chargen may pick 1 skill (defaults to skillMask)
    std::array<FeatType, 4> proficiencyFeats {
        FeatType::Invalid,
        FeatType::Invalid,
        FeatType::Invalid,
        FeatType::Invalid};
    uint8_t proficiencyFeatCount {0};
    bool hasVenomousClaws {false};   // Selkath: SW_VENOMOUS_CLAWS (1d4+mod melee strike + Poison, 1/short rest)
};

const std::vector<SpeciesTraitsSpec> &allSpeciesTraits();

/** Returns nullptr for empty or unknown species IDs (case-insensitive trimmed lookup). */
const SpeciesTraitsSpec *speciesTraits(std::string_view speciesId);

/**
 * Effective racial ability bonus for `ability` given unmodified base ability
 * scores [Str, Dex, Con, Int, Wis, Cha]. Always returns 0 for unknown abilities.
 */
int speciesAbilityBonusFor(
    const SpeciesTraitsSpec &spec,
    const std::array<int, 6> &baseScores,
    Ability ability);

/** COMBAT-2/SW5e proficiency bonus (+2 at Lv1..4 scaling to +6 at Lv17+). */
inline int speciesProficiencyBonus(int level) {
    return sw5e::proficiencyBonus(level);
}

bool speciesHasProficiencyFeat(const SpeciesTraitsSpec &spec, FeatType feat);

} // namespace game

} // namespace reone
