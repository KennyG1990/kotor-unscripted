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

#include "reone/game/d20/sw5erules.h"

#include "reone/system/randomutil.h"

#include <algorithm>
#include <array>
#include <cctype>

namespace reone {

namespace game {

namespace sw5e {

Edge combineEdge(bool anyAdvantage, bool anyDisadvantage) {
    if (anyAdvantage == anyDisadvantage) {
        return Edge::None;
    }
    return anyAdvantage ? Edge::Advantage : Edge::Disadvantage;
}

D20Roll rollD20(Edge edge, const RandomIntFn &random) {
    auto draw = [&random]() {
        int value = random ? random(1, 20) : randomInt(1, 20);
        return std::clamp(value, 1, 20);
    };
    D20Roll roll;
    roll.edge = edge;
    roll.first = draw();
    if (edge == Edge::None) {
        roll.kept = roll.first;
        return roll;
    }
    roll.second = draw();
    roll.kept = edge == Edge::Advantage
                    ? std::max(roll.first, roll.second)
                    : std::min(roll.first, roll.second);
    return roll;
}

Edge edgeFromGrants(const std::vector<EdgeGrant> &grants, RollKind kind) {
    bool anyAdvantage = false;
    bool anyDisadvantage = false;
    for (const auto &grant : grants) {
        if (grant.kind != kind || grant.remaining <= 0.0f) {
            continue;
        }
        anyAdvantage = anyAdvantage || grant.edge == Edge::Advantage;
        anyDisadvantage = anyDisadvantage || grant.edge == Edge::Disadvantage;
    }
    return combineEdge(anyAdvantage, anyDisadvantage);
}

void addEdgeGrant(std::vector<EdgeGrant> &grants, RollKind kind, Edge edge, float seconds) {
    if (edge == Edge::None || !(seconds > 0.0f)) {
        return;
    }
    for (auto &grant : grants) {
        if (grant.kind == kind && grant.edge == edge) {
            grant.remaining = std::max(grant.remaining, seconds);
            return;
        }
    }
    grants.push_back(EdgeGrant {kind, edge, seconds});
}

void tickEdgeGrants(std::vector<EdgeGrant> &grants, float dt) {
    float step = std::max(0.0f, dt);
    for (auto &grant : grants) {
        grant.remaining -= step;
    }
    grants.erase(
        std::remove_if(grants.begin(), grants.end(), [](const EdgeGrant &grant) { return grant.remaining <= 0.0f; }),
        grants.end());
}

std::string describeD20(int kept, int first, int second, Edge edge) {
    std::string text = std::to_string(kept);
    if (edge == Edge::None) {
        return text;
    }
    text += edge == Edge::Advantage ? " (adv " : " (dis ";
    text += std::to_string(first) + "/" + std::to_string(second) + ")";
    return text;
}

RollHookResult applyRollHooks(const std::vector<RegisteredRollHook> &hooks,
                              const D20Roll &initialRoll,
                              const RollHookContext &context,
                              const RandomIntFn &random) {
    RollHookResult result;
    result.roll = initialRoll;
    result.originalKept = initialRoll.kept;

    auto draw = [&random]() {
        int value = random ? random(1, 20) : randomInt(1, 20);
        return std::clamp(value, 1, 20);
    };

    RollHookContext evalCtx = context;
    evalCtx.d20 = initialRoll.kept;
    for (const auto &hook : hooks) {
        if (!hook.fn) {
            continue;
        }
        RollHookDecision decision = hook.fn(evalCtx);
        if (decision.action == RollHookAction::None) {
            continue;
        }
        result.hookApplied = true;
        result.action = decision.action;
        result.appliedHookId = hook.id;
        result.consumed = decision.consume;
        result.tag = std::move(decision.tag);
        switch (decision.action) {
        case RollHookAction::Reroll:
            result.roll.kept = draw();
            return result;
        case RollHookAction::AddBonus:
            result.bonus = decision.bonus;
            return result;
        case RollHookAction::TurnOutcome:
            result.turnedOutcome = true;
            return result;
        case RollHookAction::ExtraDieKeepHigher:
            result.extraDie = draw();
            result.roll.kept = std::max(result.originalKept, result.extraDie);
            return result;
        case RollHookAction::ExtraDieKeepLower:
            result.extraDie = draw();
            result.roll.kept = std::min(result.originalKept, result.extraDie);
            return result;
        case RollHookAction::None:
        default:
            break;
        }
    }
    return result;
}

std::string describeD20WithHook(const RollHookResult &result) {
    std::string base = describeD20(result.roll.kept, result.roll.first, result.roll.second, result.roll.edge);
    if (!result.hookApplied) {
        return base;
    }
    switch (result.action) {
    case RollHookAction::Reroll: {
        std::string label = result.tag.empty() ? "reroll" : result.tag;
        std::string before = describeD20(result.originalKept, result.roll.first, result.roll.second, result.roll.edge);
        std::string text = std::to_string(result.roll.kept) + " (" + label + " from " + before + ")";
        if (result.bonus != 0) {
            text += (result.bonus >= 0 ? " +" : " ") + std::to_string(result.bonus);
        }
        return text;
    }
    case RollHookAction::AddBonus: {
        std::string sign = result.bonus >= 0 ? " +" : " ";
        std::string suffix = result.tag.empty() ? " bonus" : " (" + result.tag + ")";
        return base + sign + std::to_string(result.bonus) + suffix;
    }
    case RollHookAction::TurnOutcome: {
        std::string label = result.tag.empty() ? "turned" : result.tag;
        return base + " (" + label + ")";
    }
    case RollHookAction::ExtraDieKeepHigher:
    case RollHookAction::ExtraDieKeepLower: {
        std::string label = result.tag.empty() ? "lucky" : result.tag;
        std::string text = std::to_string(result.roll.kept) + " (" + label + " " +
                           std::to_string(result.originalKept) + "/" + std::to_string(result.extraDie) + ")";
        if (result.bonus != 0) {
            text += (result.bonus >= 0 ? " +" : " ") + std::to_string(result.bonus);
        }
        return text;
    }
    case RollHookAction::None:
    default:
        return base;
    }
}

SaveKind saveForAbility(Ability ability) {
    switch (ability) {
    case Ability::Strength:
    case Ability::Constitution:
        return SaveKind::Fortitude;
    case Ability::Dexterity:
        return SaveKind::Reflex;
    case Ability::Intelligence:
    case Ability::Wisdom:
    case Ability::Charisma:
    default:
        return SaveKind::Will;
    }
}

int proficiencyBonus(int characterLevel) {
    int level = std::clamp(characterLevel, 1, 20);
    return 2 + (level - 1) / 4;
}

int saveDC(int characterLevel, int abilityModifier) {
    return 10 + std::max(0, characterLevel) / 2 + abilityModifier;
}

int concentrationDC(int damage) {
    return std::max(10, std::max(0, damage) / 2);
}

float feetToMeters(float feet) {
    return feet / 5.0f * kMetersPerFiveFeet;
}

float roundsToSeconds(float rounds) {
    return rounds * kRoundSeconds;
}

float minutesToSeconds(float minutes) {
    return roundsToSeconds(minutes * kRoundsPerMinute);
}

int powerCostPoints(int powerLevel) {
    return std::max(0, powerLevel) + 1;
}

int pointsToForcePoints(int points) {
    return std::max(0, points) * kForcePointsPerPoint;
}

int powerForcePointCost(int powerLevel) {
    return pointsToForcePoints(powerCostPoints(powerLevel));
}

bool advanceShortRest(float &seconds, float step, bool quiet) {
    if (!quiet) {
        seconds = 0.0f;
        return false;
    }
    seconds += std::max(0.0f, step);
    if (seconds >= kShortRestSeconds) {
        seconds = 0.0f;
        return true;
    }
    return false;
}

void refillChargePools(std::vector<ChargePool> &pools, RestKind kind) {
    for (auto &pool : pools) {
        if (kind == RestKind::Short && pool.refill != RestKind::Short) {
            continue;
        }
        int amount = pool.refillAmount > 0 ? pool.refillAmount : pool.max;
        pool.current = std::min(pool.max, pool.current + amount);
    }
}

bool spendCharges(ChargePool &pool, int count) {
    if (count <= 0 || pool.current < count) {
        return false;
    }
    pool.current -= count;
    return true;
}

const char *restKindName(RestKind kind) {
    return kind == RestKind::Short ? "short" : "long";
}

bool parseRestKind(const std::string &text, RestKind &kind) {
    if (text == "short") {
        kind = RestKind::Short;
        return true;
    }
    if (text == "long") {
        kind = RestKind::Long;
        return true;
    }
    return false;
}

int superiorityDieCount(int martialLevel) {
    if (martialLevel < 2) {
        return 0;
    }
    if (martialLevel <= 4) {
        return 2;
    }
    if (martialLevel <= 8) {
        return 3;
    }
    if (martialLevel <= 12) {
        return 4;
    }
    if (martialLevel <= 16) {
        return 5;
    }
    return 6;
}

int superiorityDieSides(int martialLevel) {
    if (martialLevel < 2) {
        return 0;
    }
    if (martialLevel <= 4) {
        return 4;
    }
    if (martialLevel <= 8) {
        return 6;
    }
    if (martialLevel <= 12) {
        return 8;
    }
    if (martialLevel <= 16) {
        return 10;
    }
    return 12;
}

int maneuversKnownLimit(int martialLevel) {
    if (martialLevel < 2) {
        return 0;
    }
    if (martialLevel == 2) {
        return 1;
    }
    if (martialLevel <= 4) {
        return 2;
    }
    if (martialLevel <= 6) {
        return 4;
    }
    if (martialLevel <= 8) {
        return 5;
    }
    if (martialLevel <= 10) {
        return 6;
    }
    if (martialLevel <= 12) {
        return 7;
    }
    if (martialLevel <= 14) {
        return 9;
    }
    if (martialLevel <= 16) {
        return 10;
    }
    if (martialLevel <= 18) {
        return 11;
    }
    return 12;
}

int rollSuperiorityDie(int martialLevel, const RandomIntFn &random) {
    int sides = superiorityDieSides(martialLevel);
    if (sides <= 0) {
        return 0;
    }
    int rolled = random ? random(1, sides) : randomInt(1, sides);
    return std::clamp(rolled, 1, sides);
}

int minimumDamageDieThreshold(int dieSides) {
    if (dieSides < 4) {
        return 1;
    }
    if (dieSides <= 6) {
        return 2;
    }
    if (dieSides <= 8) {
        return 3;
    }
    if (dieSides <= 10) {
        return 4;
    }
    if (dieSides <= 12) {
        return 5;
    }
    return dieSides / 2 - 1;
}

int rollShareLifeDamage(const RandomIntFn &random) {
    int total = 0;
    for (int i = 0; i < kShareLifeDiceCount; ++i) {
        int roll = random ? random(1, kShareLifeDieSides) : randomInt(1, kShareLifeDieSides);
        total += std::clamp(roll, 1, kShareLifeDieSides);
    }
    return total;
}

ShareLifeResult computeShareLife(int casterCurrentHp, int rolled4d8) {
    int maxSacrifice = std::max(0, casterCurrentHp - 1);
    int selfDamage = std::min(std::max(0, rolled4d8), maxSacrifice);
    int maxRollCap = std::min(kShareLifeDiceCount * kShareLifeDieSides, maxSacrifice);
    return ShareLifeResult {selfDamage, selfDamage * 2, maxRollCap * 2};
}

int maximizedHealAmount(int amount, int explicitMax) {
    if (amount <= 0) {
        return 0;
    }
    if (explicitMax > 0) {
        return std::max(amount, explicitMax);
    }
    return std::max(amount + 1, (amount * 3 + 1) / 2);
}

int guardianAurasKnownLimit(int guardianLevel) {
    if (guardianLevel < 3) {
        return 0;
    }
    if (guardianLevel < 10) {
        return 1;
    }
    if (guardianLevel < 18) {
        return 2;
    }
    return 3;
}

float guardianAuraRadiusMeters(int guardianLevel) {
    if (guardianLevel < 3) {
        return 0.0f;
    }
    if (guardianLevel <= 8) {
        return 3.0f; // 5 ft SW5e adjacency -> 3 m KotOR melee adjacency
    }
    if (guardianLevel <= 16) {
        return 4.5f; // 15 ft -> 4.5 m
    }
    return 9.0f; // 30 ft -> 9 m
}

int guardianConquestDamage(int guardianLevel) {
    return guardianLevel < 3 ? 0 : std::max(1, guardianLevel / 2);
}

int guardianHatredDamageBonus(int chaMod) {
    return std::max(1, chaMod);
}

int guardianPresenceSaveBonus(int wisMod) {
    return std::max(0, wisMod);
}

int guardianVigorTempHp(int wisMod, int chaMod) {
    return std::max({1, wisMod, chaMod});
}

int forceEmpowerOptionsKnownLimit(int consularLineLevel) {
    if (consularLineLevel < 2) {
        return 0;
    }
    if (consularLineLevel < 9) {
        return 2;
    }
    if (consularLineLevel < 17) {
        return 3;
    }
    return 4;
}

int twinnedPowerSurchargeFp(int baseForcePoints, uint32_t pips) {
    if (baseForcePoints <= 0) {
        return kForcePointsPerPoint;
    }
    int powerLevel = std::max(1, static_cast<int>(pips));
    return pointsToForcePoints(powerLevel);
}

int abilityCapstoneFeatsLimit(int aggregateLevel) {
    if (aggregateLevel >= kSecondAbilityCapstoneLevel) {
        return 2;
    }
    if (aggregateLevel >= kFirstAbilityCapstoneLevel) {
        return 1;
    }
    return 0;
}

int unnaturalResilienceHealFloor(int aggregateLevel, int conModifier) {
    return std::max(0, aggregateLevel / 2 + conModifier);
}

WeaponFocusCritRider weaponFocusCritRider(FeatType focusFeat, bool isLightsaber) {
    if (isLightsaber) {
        return WeaponFocusCritRider::None;
    }
    switch (focusFeat) {
    case FeatType::WeaponFocusBlaster:
        return WeaponFocusCritRider::Sidearm;
    case FeatType::WeaponFocusBlasterRifle:
        return WeaponFocusCritRider::Rifle;
    case FeatType::WeaponFocusHeavyWeapons:
        return WeaponFocusCritRider::Heavy;
    case FeatType::WeaponFocusMeleeWeapons:
        return WeaponFocusCritRider::Blade;
    case FeatType::WeaponFocusSimpleWeapons:
        return WeaponFocusCritRider::Crushing;
    default:
        return WeaponFocusCritRider::None;
    }
}

int rollSecondWindTempHp(int scoutLevel, const RandomIntFn &random) {
    int rolled = random ? random(1, kSecondWindDieSides) : randomInt(1, kSecondWindDieSides);
    rolled = std::clamp(rolled, 1, kSecondWindDieSides);
    return std::max(1, rolled + std::max(0, scoutLevel));
}

namespace {

std::string trimLowerAscii(std::string_view raw) {
    size_t start = 0;
    while (start < raw.size() && std::isspace(static_cast<unsigned char>(raw[start])) != 0) {
        ++start;
    }
    size_t end = raw.size();
    while (end > start && std::isspace(static_cast<unsigned char>(raw[end - 1])) != 0) {
        --end;
    }
    std::string out;
    out.reserve(end - start);
    for (size_t i = start; i < end; ++i) {
        out.push_back(static_cast<char>(std::tolower(static_cast<unsigned char>(raw[i]))));
    }
    return out;
}

constexpr uint8_t skillBit(int index) {
    return static_cast<uint8_t>(1u << index);
}

constexpr std::array<OriginBackgroundSpec, 13> kOriginBackgrounds {{
    {"soldier", skillBit(4) | skillBit(3), true},
    {"mandalorian", skillBit(4) | skillBit(3), true},
    {"bounty_hunter", skillBit(2) | skillBit(4), false},
    {"criminal", skillBit(2) | skillBit(4), false},
    {"urchin", skillBit(2) | skillBit(4), false},
    {"smuggler", skillBit(2) | skillBit(4), false},
    {"noble", skillBit(4) | skillBit(3), true},
    {"scientist", skillBit(7) | skillBit(0), false},
    {"spacer", skillBit(0) | skillBit(3), true},
    {"insurgent", skillBit(4) | skillBit(2), false},
    {"force_adept", skillBit(3) | skillBit(4), false},
    {"jedi", skillBit(4) | skillBit(3), true},
    {"sith", skillBit(4) | skillBit(3), true},
}};

constexpr std::array<const char *, 8> kCanonicalSkillNames {{
    "computeruse",
    "demolitions",
    "stealth",
    "awareness",
    "persuade",
    "repair",
    "security",
    "treatinjury",
}};

} // namespace

const OriginBackgroundSpec *findOriginBackground(std::string_view id) {
    const std::string key = trimLowerAscii(id);
    if (key.empty()) {
        return nullptr;
    }
    for (const auto &spec : kOriginBackgrounds) {
        if (key == spec.id) {
            return &spec;
        }
    }
    return nullptr;
}

bool isKnownOriginBackground(std::string_view id) {
    return findOriginBackground(id) != nullptr;
}

uint8_t defaultOriginSkillMask(std::string_view id) {
    const auto *spec = findOriginBackground(id);
    return spec ? spec->defaultSkillMask : 0;
}

int countSkillMaskBits(uint8_t mask) {
    int count = 0;
    for (int i = 0; i < 8; ++i) {
        if ((mask & skillBit(i)) != 0) {
            ++count;
        }
    }
    return count;
}

int parseSkillIndex(std::string_view token) {
    const std::string key = trimLowerAscii(token);
    if (key.empty()) {
        return -1;
    }
    if (key.size() == 1 && key[0] >= '0' && key[0] <= '7') {
        return key[0] - '0';
    }
    for (size_t i = 0; i < kCanonicalSkillNames.size(); ++i) {
        if (key == kCanonicalSkillNames[i]) {
            return static_cast<int>(i);
        }
    }
    return -1;
}

const char *canonicalSkillName(int index) {
    if (index < 0 || index >= static_cast<int>(kCanonicalSkillNames.size())) {
        return "";
    }
    return kCanonicalSkillNames[static_cast<size_t>(index)];
}

bool parseOriginSkillMask(std::string_view csv, uint8_t &outMask) {
    uint8_t mask = 0;
    int count = 0;
    size_t pos = 0;
    while (pos <= csv.size()) {
        size_t comma = csv.find(',', pos);
        const std::string_view part = (comma == std::string_view::npos)
                                          ? csv.substr(pos)
                                          : csv.substr(pos, comma - pos);
        const int idx = parseSkillIndex(part);
        if (idx < 0) {
            return false;
        }
        const uint8_t bit = skillBit(idx);
        if ((mask & bit) != 0) {
            return false;
        }
        mask |= bit;
        ++count;
        if (comma == std::string_view::npos) {
            break;
        }
        pos = comma + 1;
    }
    if (count < 1 || count > kMaxOriginSkills) {
        return false;
    }
    outMask = mask;
    return true;
}

int techPointPoolMax(int characterLevel, int intModifier, bool isTechSpecialist) {
    const int lvl = std::max(1, characterLevel);
    const int rate = isTechSpecialist ? (2 * lvl) : lvl;
    return std::max(1, rate + intModifier);
}

int gadgetKoltoMaxHeals(int intModifier) {
    return std::max(2, 1 + std::max(0, intModifier));
}

float gadgetJumpJetDashMeters(int intModifier, int extraPowerLevels) {
    return kGadgetJumpJetStepMeters * static_cast<float>(std::max(1, intModifier)) +
           kGadgetJumpJetStepMeters * static_cast<float>(std::max(0, extraPowerLevels));
}

} // namespace sw5e

} // namespace game

} // namespace reone
