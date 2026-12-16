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

#include "reone/game/d20/empower.h"

#include "reone/game/d20/attributes.h"
#include "reone/game/d20/forcepowers.h"
#include "reone/game/d20/forms.h"
#include "reone/game/d20/spell.h"
#include "reone/game/d20/sw5erules.h"
#include "reone/game/d20/tacticalabilities.h"

#include <algorithm>
#include <array>
#include <boost/algorithm/string/case_conv.hpp>
#include <boost/algorithm/string/predicate.hpp>
#include <boost/algorithm/string/trim.hpp>

namespace reone {

namespace game {

namespace empower {

int consularLineLevel(const CreatureAttributes &attributes, ClassType gaining) {
    int level = attributes.getClassLevel(ClassType::JediConsular) +
                attributes.getClassLevel(ClassType::JediMaster) +
                attributes.getClassLevel(ClassType::SithLord);
    if (isConsularLineClass(gaining)) {
        ++level;
    }
    return level;
}

int ownedEmpowerCount(const CreatureAttributes &attributes) {
    int count = 0;
    for (int f = kFirstEmpowerFeat; f <= kLastEmpowerFeat; ++f) {
        if (attributes.hasFeat(static_cast<FeatType>(f))) {
            ++count;
        }
    }
    return count;
}

std::vector<Option> knownOptions(const CreatureAttributes &attributes) {
    std::vector<Option> out;
    for (int f = kFirstEmpowerFeat; f <= kLastEmpowerFeat; ++f) {
        if (attributes.hasFeat(static_cast<FeatType>(f))) {
            if (auto opt = optionForFeat(static_cast<FeatType>(f))) {
                out.push_back(*opt);
            }
        }
    }
    return out;
}

uint8_t toggleMask(uint8_t currentMask, Option opt) {
    const uint8_t b = bit(opt);
    if ((currentMask & b) != 0) {
        return static_cast<uint8_t>(currentMask & ~b);
    }
    if (isCombinable(opt)) {
        return static_cast<uint8_t>(currentMask | b);
    }
    // Only one non-combinable option may be armed at a time; arming another disarms the prior one.
    return static_cast<uint8_t>((currentMask & kCombinableMask) | b);
}

const char *optionName(Option opt) {
    static constexpr std::array<const char *, kOptionCount> kNames {{
        "Distant Power",
        "Extended Power",
        "Heightened Power",
        "Quickened Power",
        "Twinned Power",
        "Lingering Power",
        "Refocused Power",
        "Seeking Power",
    }};
    const size_t idx = static_cast<size_t>(opt);
    return idx < kNames.size() ? kNames[idx] : "Empower";
}

std::optional<Option> optionFromName(const std::string &name) {
    std::string key = boost::to_lower_copy(boost::trim_copy(name));
    std::replace(key.begin(), key.end(), '-', '_');
    std::replace(key.begin(), key.end(), ' ', '_');
    if (key == "333" || key == "0" || key == "distant" || key == "distant_power" || key == "sw_empower_distant") {
        return Option::Distant;
    }
    if (key == "334" || key == "1" || key == "extended" || key == "extended_power" || key == "sw_empower_extended") {
        return Option::Extended;
    }
    if (key == "335" || key == "2" || key == "heightened" || key == "heightened_power" || key == "sw_empower_heightened") {
        return Option::Heightened;
    }
    if (key == "336" || key == "3" || key == "quickened" || key == "quickened_power" || key == "sw_empower_quickened") {
        return Option::Quickened;
    }
    if (key == "337" || key == "4" || key == "twinned" || key == "twinned_power" || key == "sw_empower_twinned") {
        return Option::Twinned;
    }
    if (key == "338" || key == "5" || key == "lingering" || key == "lingering_power" || key == "sw_empower_lingering") {
        return Option::Lingering;
    }
    if (key == "339" || key == "6" || key == "refocused" || key == "refocused_power" || key == "sw_empower_refocused") {
        return Option::Refocused;
    }
    if (key == "340" || key == "7" || key == "seeking" || key == "seeking_power" || key == "sw_empower_seeking") {
        return Option::Seeking;
    }
    return std::nullopt;
}

std::vector<std::string> maskNames(uint8_t mask) {
    std::vector<std::string> out;
    for (int i = 0; i < kOptionCount; ++i) {
        const Option opt = static_cast<Option>(i);
        if ((mask & bit(opt)) != 0) {
            out.emplace_back(optionName(opt));
        }
    }
    return out;
}

bool isEmpowerableForcePower(const Spell &spell) {
    if (spell.userType != kForcePowerUserType) {
        return false;
    }
    const int sid = static_cast<int>(spell.type);
    if (isEmpowerSpell(sid) || forms::isForm(sid)) {
        return false;
    }
    if (tactical_abilities::isCustomAbility(sid) && !tactical_abilities::isForceAbility(sid)) {
        return false;
    }
    std::string lowerLabel = boost::to_lower_copy(spell.label);
    return !boost::starts_with(lowerLabel, "g_") &&
           !boost::starts_with(lowerLabel, "item") &&
           lowerLabel.find("grenade") == std::string::npos;
}

bool isConcentrationForcePower(int spellId) {
    return spellId == tactical_abilities::kSenseShatterpoint ||
           spellId == tactical_abilities::kRevealShatterpoint ||
           spellId == tactical_abilities::kBeaconOfHope;
}

ExtendedEligibility extendedEligibility(const Spell &spell) {
    if (!isEmpowerableForcePower(spell)) {
        return ExtendedEligibility::No;
    }
    switch (static_cast<int>(spell.type)) {
    // Vanilla K1 & FORCE-2 Force powers with base durations >= 30 s:
    case 7:   // Affliction (poison 36 s, abil_dur 60 s)
    case 8:   // Burst of Speed (36 s)
    case 20:  // Force Immunity (60 s)
    case 34:  // Knight Speed (36 s)
    case 37:  // Master Speed (36 s)
    case 38:  // Plague (poison 72 s, abil_dur 100 s)
    case 40:  // Energy Resistance (120 s)
    case 41:  // Resist Force (60 s)
    case 42:  // Endure Elements (120 s)
    case 45:  // Slow (30 s)
    case 133: // K2 Master Energy Resistance (120 s)
    case 135: // K2 Force Barrier (30 s)
    case 136: // K2 Improved Force Barrier (30 s)
    case 137: // K2 Master Force Barrier (30 s)
    case 138: // K2 Battle Meditation (30 s)
    case 139: // K2 Improved Battle Meditation (30 s)
    case 140: // K2 Master Battle Meditation (30 s)
    case 150: // K2 Force Body (30 s)
    case 151: // K2 Improved Force Body (30 s)
    case 152: // K2 Master Force Body (30 s)
    case 156: // K2 Force Camouflage (30 s)
    case 157: // K2 Improved Force Camouflage (30 s)
    case 158: // K2 Master Force Camouflage (30 s)
    case tactical_abilities::kRevealShatterpoint: // 30 s
    case tactical_abilities::kBeaconOfHope:       // 30 s
        return ExtendedEligibility::Yes;

    // Known K1 & FORCE-1/2 powers whose effects are instant or shorter than 30 s:
    case 4:   // Advanced Throw Lightsaber
    case 6:   // Affect Mind
    case 9:   // Choke (6 s choke / 24 s ability decrease)
    case 10:  // Cure (instant)
    case 11:  // Death Field (instant)
    case 12:  // Disable Droid (12 s)
    case 13:  // Destroy Droid (12 s)
    case 14:  // Dominate Mind
    case 15:  // Drain Life (instant)
    case 16:  // Fear (6 s)
    case 17:  // Force Armor (20 s)
    case 18:  // Force Aura (20 s)
    case 19:  // Force Breach (instant)
    case 22:  // Force Valor (20 s)
    case 23:  // Force Push (2 s)
    case 24:  // Force Shield (20 s)
    case 25:  // Force Storm (instant)
    case 26:  // Force Wave (6 s)
    case 27:  // Force Whirlwind (9 s)
    case 28:  // Heal (instant)
    case 29:  // Stasis (12 s)
    case 30:  // Horror (12 s)
    case 31:  // Insanity (12 s)
    case 32:  // Kill (6 s)
    case 33:  // Knight Valor (20 s)
    case 35:  // Force Lightning (instant)
    case 36:  // Master Valor (20 s)
    case 43:  // Shock (instant)
    case 44:  // Stasis Field (12 s)
    case 46:  // Stun (9 s)
    case 47:  // Stun Droid (12 s)
    case 48:  // Suppress Force (instant)
    case 49:  // Throw Lightsaber (3 s)
    case 50:  // Wound (6 s)
    case tactical_abilities::kTutaminis:        // 4 s
    case tactical_abilities::kForcePull:        // instant
    case tactical_abilities::kForceRepulse:     // instant
    case tactical_abilities::kForceStep:        // instant
    case tactical_abilities::kBattleStrike:     // 8 s
    case tactical_abilities::kForceLightsabers: // 12 s
    case tactical_abilities::kDarkRegenerate:   // 10 s
    case tactical_abilities::kVoidDrain:        // instant
    case tactical_abilities::kRescue:           // instant
    case tactical_abilities::kShareLife:        // instant
    case tactical_abilities::kSenseShatterpoint:// 6 s
        return ExtendedEligibility::No;

    default:
        // Custom/test spells whose duration is decided by their NWScript ApplyEffectToObject call.
        return ExtendedEligibility::RuntimeDynamic;
    }
}

bool qualifiesForDistant(const Spell &spell, float baseRange) {
    if (!isEmpowerableForcePower(spell)) {
        return false;
    }
    if (static_cast<int>(spell.type) == tactical_abilities::kVoidDrain) {
        return false;
    }
    if (spell.rangeLetter == 'T') {
        return true;
    }
    if (spell.rangeLetter == 'P') {
        return false;
    }
    return baseRange > 0.0f;
}

float distantRange(const Spell &spell, float baseRange) {
    if (spell.rangeLetter == 'T') {
        return sw5e::kDistantTouchRangeMeters;
    }
    return baseRange * 2.0f;
}

bool qualifiesForHeightened(const Spell &spell) {
    if (!isEmpowerableForcePower(spell) || !spell.hostile) {
        return false;
    }
    switch (static_cast<int>(spell.type)) {
    case 4:  // Advanced Throw Lightsaber (auto-hit)
    case 19: // Force Breach (no save)
    case 48: // Suppress Force (no save)
    case 49: // Throw Lightsaber (auto-hit)
    case tactical_abilities::kTutaminis:
    case tactical_abilities::kForcePull:
    case tactical_abilities::kForceRepulse:
    case tactical_abilities::kForceStep:
    case tactical_abilities::kBattleStrike:
    case tactical_abilities::kForceLightsabers:
    case tactical_abilities::kDarkRegenerate:
    case tactical_abilities::kVoidDrain:
    case tactical_abilities::kSenseShatterpoint:
        return false;
    default:
        return true;
    }
}

bool qualifiesForQuickened(const Spell &spell, bool alreadyInstant) {
    if (!isEmpowerableForcePower(spell) || alreadyInstant) {
        return false;
    }
    if (tactical_abilities::isCustomAbility(static_cast<int>(spell.type))) {
        return false;
    }
    return spell.conjTime > 0.0f || spell.castTime > 0.0f;
}

bool qualifiesForTwinned(const Spell &spell, bool targetingSelf) {
    if (!isEmpowerableForcePower(spell) || targetingSelf) {
        return false;
    }
    const int sid = static_cast<int>(spell.type);
    switch (sid) {
    // Single-target non-self Force powers (K1 + FORCE-1/2):
    case 7:  // Affliction
    case 9:  // Choke
    case 15: // Drain Life
    case 16: // Fear
    case 19: // Force Breach
    case 23: // Force Push
    case 29: // Stasis
    case 32: // Kill
    case 38: // Plague
    case 43: // Shock
    case 45: // Slow
    case 46: // Stun
    case 47: // Stun Droid
    case 48: // Suppress Force
    case 49: // Throw Lightsaber
    case 50: // Wound
    case tactical_abilities::kForcePull:
    case tactical_abilities::kRescue:
    case tactical_abilities::kShareLife:
    case tactical_abilities::kSenseShatterpoint:
    case tactical_abilities::kRevealShatterpoint:
        return true;

    // Area, party-wide, self-only, or dialog-only powers:
    case 4:  // Advanced Throw Lightsaber (chain AoE)
    case 6:  // Affect Mind
    case 8:  // Burst of Speed
    case 10: // Cure (party AoE)
    case 11: // Death Field (AoE)
    case 12: // Disable Droid (AoE)
    case 13: // Destroy Droid (AoE)
    case 14: // Dominate Mind
    case 17: // Force Armor (self)
    case 18: // Force Aura (self)
    case 20: // Force Immunity (self)
    case 22: // Force Valor (party)
    case 24: // Force Shield (self)
    case 25: // Force Storm (AoE)
    case 26: // Force Wave (AoE)
    case 27: // Force Whirlwind (single target + 5m AoE blast)
    case 28: // Heal (party AoE)
    case 30: // Horror (AoE)
    case 31: // Insanity (AoE)
    case 33: // Knight Valor (party)
    case 34: // Knight Speed (self)
    case 35: // Force Lightning (cone AoE)
    case 36: // Master Valor (party)
    case 37: // Master Speed (self)
    case 40: // Energy Resistance (party)
    case 41: // Resist Force (self)
    case 42: // Endure Elements (self)
    case 44: // Stasis Field (AoE)
    case tactical_abilities::kTutaminis:
    case tactical_abilities::kForceRepulse:
    case tactical_abilities::kForceStep:
    case tactical_abilities::kBattleStrike:
    case tactical_abilities::kForceLightsabers:
    case tactical_abilities::kDarkRegenerate:
    case tactical_abilities::kVoidDrain:
    case tactical_abilities::kBeaconOfHope:
        return false;

    default:
        // K2/synthetic fallback: personal ('P') or area-tagged (0x2000 / 0x8000) spells cannot Twin.
        if (spell.rangeLetter == 'P' || spell.range <= 0.0f) {
            return false;
        }
        return (spell.category & 0x2000u) == 0 && (spell.category & 0x8000u) == 0;
    }
}

bool qualifiesForLingering(const Spell &spell) {
    return isEmpowerableForcePower(spell) &&
           isConcentrationForcePower(static_cast<int>(spell.type));
}

bool qualifiesForRefocused(const Spell &spell) {
    return isEmpowerableForcePower(spell) &&
           isConcentrationForcePower(static_cast<int>(spell.type));
}

bool qualifiesForSeeking(const Spell &spell) {
    return isEmpowerableForcePower(spell) && spell.makesAttackRoll;
}

uint8_t filterQualifyingMask(
    uint8_t armedMask,
    const Spell &spell,
    float baseRange,
    bool alreadyInstant,
    bool targetingSelf) {
    if (armedMask == 0 || !isEmpowerableForcePower(spell)) {
        return 0;
    }
    uint8_t out = 0;
    const int sid = static_cast<int>(spell.type);
    if ((armedMask & bit(Option::Distant)) != 0 &&
        (!alreadyInstant || tactical_abilities::isCustomAbility(sid)) &&
        qualifiesForDistant(spell, baseRange)) {
        out |= bit(Option::Distant);
    }
    if ((armedMask & bit(Option::Extended)) != 0 && extendedEligibility(spell) != ExtendedEligibility::No) {
        out |= bit(Option::Extended);
    }
    if ((armedMask & bit(Option::Heightened)) != 0 && qualifiesForHeightened(spell)) {
        out |= bit(Option::Heightened);
    }
    if ((armedMask & bit(Option::Quickened)) != 0 && qualifiesForQuickened(spell, alreadyInstant)) {
        out |= bit(Option::Quickened);
    }
    if ((armedMask & bit(Option::Twinned)) != 0 && qualifiesForTwinned(spell, targetingSelf)) {
        out |= bit(Option::Twinned);
    }
    if ((armedMask & bit(Option::Lingering)) != 0 && qualifiesForLingering(spell)) {
        out |= bit(Option::Lingering);
    }
    if ((armedMask & bit(Option::Refocused)) != 0 && qualifiesForRefocused(spell)) {
        out |= bit(Option::Refocused);
    }
    if ((armedMask & bit(Option::Seeking)) != 0 && qualifiesForSeeking(spell)) {
        out |= bit(Option::Seeking);
    }
    return out;
}

int optionSurchargeFp(const Spell &spell, Option opt) {
    switch (opt) {
    case Option::Distant:
        return sw5e::kEmpowerDistantFp;
    case Option::Extended:
        return sw5e::kEmpowerExtendedFp;
    case Option::Heightened:
        return sw5e::kEmpowerHeightenedFp;
    case Option::Quickened:
        return sw5e::kEmpowerQuickenedFp;
    case Option::Twinned:
        return sw5e::twinnedPowerSurchargeFp(spell.forcePoints, spell.pips);
    case Option::Lingering:
        return sw5e::kEmpowerLingeringFp;
    case Option::Refocused:
        return sw5e::kEmpowerRefocusedFp;
    case Option::Seeking:
        return sw5e::kEmpowerSeekingFp;
    default:
        return 0;
    }
}

int computeSurchargeForMask(const Spell &spell, uint8_t appliedMask) {
    int total = 0;
    for (int i = 0; i < kOptionCount; ++i) {
        const Option opt = static_cast<Option>(i);
        if ((appliedMask & bit(opt)) != 0) {
            total += optionSurchargeFp(spell, opt);
        }
    }
    return total;
}

} // namespace empower

} // namespace game

} // namespace reone
