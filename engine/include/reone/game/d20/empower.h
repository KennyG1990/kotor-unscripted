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

#include "reone/game/types.h"

#include <cstdint>
#include <optional>
#include <string>
#include <vector>

namespace reone {

namespace game {

class CreatureAttributes;
class Spell;

/**
 * FORCE-4: SW5e Force-Empowered Casting for Jedi Consular, Jedi Master,
 * and Sith Lord (`feat.2da` 333..340, `spells.2da` 333..340, userType 7).
 */
namespace empower {

constexpr int kEmpowerUserType = 7;

constexpr int kFirstEmpowerFeat = 333;
constexpr int kLastEmpowerFeat = 340;
constexpr int kFirstEmpowerSpell = 333;
constexpr int kLastEmpowerSpell = 340;

enum class Option : uint8_t {
    Distant = 0,
    Extended = 1,
    Heightened = 2,
    Quickened = 3,
    Twinned = 4,
    Lingering = 5,
    Refocused = 6,
    Seeking = 7,
};

constexpr int kOptionCount = 8;
constexpr uint8_t kNonCombinableMask = 0x3F; // Distant..Lingering (bits 0..5)
constexpr uint8_t kCombinableMask = 0xC0;    // Refocused | Seeking (bits 6..7)

enum class ExtendedEligibility {
    No = 0,
    Yes,
    RuntimeDynamic,
};

constexpr uint8_t bit(Option opt) {
    return static_cast<uint8_t>(1u << static_cast<uint8_t>(opt));
}

constexpr bool isCombinable(Option opt) {
    return opt == Option::Refocused || opt == Option::Seeking;
}

constexpr bool isEmpowerFeat(FeatType feat) {
    const int id = static_cast<int>(feat);
    return id >= kFirstEmpowerFeat && id <= kLastEmpowerFeat;
}

constexpr bool isEmpowerSpell(int spellId) {
    return spellId >= kFirstEmpowerSpell && spellId <= kLastEmpowerSpell;
}

inline int spellForOption(Option opt) {
    return kFirstEmpowerSpell + static_cast<int>(opt);
}

inline FeatType featForOption(Option opt) {
    return static_cast<FeatType>(kFirstEmpowerFeat + static_cast<int>(opt));
}

inline std::optional<Option> optionForSpell(int spellId) {
    if (!isEmpowerSpell(spellId)) {
        return std::nullopt;
    }
    return static_cast<Option>(spellId - kFirstEmpowerSpell);
}

inline std::optional<Option> optionForFeat(FeatType feat) {
    if (!isEmpowerFeat(feat)) {
        return std::nullopt;
    }
    return static_cast<Option>(static_cast<int>(feat) - kFirstEmpowerFeat);
}

constexpr bool isConsularLineClass(ClassType ct) {
    return ct == ClassType::JediConsular ||
           ct == ClassType::JediMaster ||
           ct == ClassType::SithLord;
}

int consularLineLevel(const CreatureAttributes &attributes, ClassType gaining = ClassType::Invalid);
int ownedEmpowerCount(const CreatureAttributes &attributes);
std::vector<Option> knownOptions(const CreatureAttributes &attributes);

uint8_t toggleMask(uint8_t currentMask, Option opt);

const char *optionName(Option opt);
std::optional<Option> optionFromName(const std::string &name);
std::vector<std::string> maskNames(uint8_t mask);

bool isEmpowerableForcePower(const Spell &spell);
bool isConcentrationForcePower(int spellId);
ExtendedEligibility extendedEligibility(const Spell &spell);

bool qualifiesForDistant(const Spell &spell, float baseRange);
float distantRange(const Spell &spell, float baseRange);
bool qualifiesForHeightened(const Spell &spell);
bool qualifiesForQuickened(const Spell &spell, bool alreadyInstant);
bool qualifiesForTwinned(const Spell &spell, bool targetingSelf);
bool qualifiesForLingering(const Spell &spell);
bool qualifiesForRefocused(const Spell &spell);
bool qualifiesForSeeking(const Spell &spell);

uint8_t filterQualifyingMask(
    uint8_t armedMask,
    const Spell &spell,
    float baseRange,
    bool alreadyInstant,
    bool targetingSelf);

int optionSurchargeFp(const Spell &spell, Option opt);
int computeSurchargeForMask(const Spell &spell, uint8_t appliedMask);

} // namespace empower

} // namespace game

} // namespace reone
