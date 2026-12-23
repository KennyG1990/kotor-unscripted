/*
 * Copyright (c) 2020-2023 The reone project contributors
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

#include "reone/game/d20/feats.h"

#include "reone/resource/2da.h"
#include "reone/resource/provider/2das.h"
#include "reone/resource/provider/textures.h"
#include "reone/resource/strings.h"

#include "reone/game/d20/attributes.h"
#include "reone/game/d20/class.h"
#include "reone/game/d20/empower.h"
#include "reone/game/d20/sw5erules.h"
#include "reone/game/d20/tacticalabilities.h"

using namespace reone::graphics;
using namespace reone::resource;

namespace reone {

namespace game {

static bool isValidFeat(FeatType type) {
    return type != FeatType::Invalid;
}

static bool isManualFeatListValue(int value) {
    return value == 0 || value == 1;
}

static bool hasPrerequisite(const Feat &feat, FeatType prerequisite) {
    return feat.preReqFeat1 == prerequisite || feat.preReqFeat2 == prerequisite;
}

static bool meetsAbilityPrereqs(FeatType type, const Feat &feat, const CreatureAttributes &attributes) {
    struct Check {
        Ability ability;
        uint32_t tableMin;
    };
    const Check checks[] {
        {Ability::Strength, feat.minStrength},
        {Ability::Dexterity, feat.minDexterity},
        {Ability::Constitution, feat.minConstitution},
        {Ability::Intelligence, feat.minIntelligence},
        {Ability::Wisdom, feat.minWisdom},
        {Ability::Charisma, feat.minCharisma},
    };
    for (const auto &c : checks) {
        const int req = std::max<int>(static_cast<int>(c.tableMin), tactical_abilities::featMinAbility(type, c.ability));
        if (req > 0 && attributes.getAbilityScore(c.ability) < req) {
            return false;
        }
    }
    return true;
}

static std::vector<FeatType> getValidPrerequisites(
    const Feat &feat,
    const std::unordered_map<FeatType, std::shared_ptr<Feat>> &feats) {

    std::vector<FeatType> result;
    if (isValidFeat(feat.preReqFeat1) && feats.count(feat.preReqFeat1) > 0) {
        result.push_back(feat.preReqFeat1);
    }
    if (isValidFeat(feat.preReqFeat2) && feats.count(feat.preReqFeat2) > 0) {
        result.push_back(feat.preReqFeat2);
    }
    return result;
}

static bool dependsOn(
    FeatType type,
    FeatType prerequisite,
    const std::unordered_map<FeatType, std::shared_ptr<Feat>> &feats,
    std::set<FeatType> &visited) {

    if (!visited.insert(type).second) {
        return false;
    }

    auto maybeFeat = feats.find(type);
    if (maybeFeat == feats.end()) {
        return false;
    }

    for (auto directPrerequisite : getValidPrerequisites(*maybeFeat->second, feats)) {
        if (directPrerequisite == prerequisite ||
            dependsOn(directPrerequisite, prerequisite, feats, visited)) {
            return true;
        }
    }
    return false;
}

static bool dependsOn(
    FeatType type,
    FeatType prerequisite,
    const std::unordered_map<FeatType, std::shared_ptr<Feat>> &feats) {

    std::set<FeatType> visited;
    return dependsOn(type, prerequisite, feats, visited);
}

static bool isCoherentSuccessor(
    const Feat &parent,
    FeatType parentType,
    const Feat &child,
    const std::unordered_map<FeatType, std::shared_ptr<Feat>> &feats) {

    if (hasPrerequisite(child, parentType)) {
        return true;
    }

    auto childPrerequisites = getValidPrerequisites(child, feats);
    return childPrerequisites.empty() && child.pips == parent.pips + 1;
}

static std::optional<FeatType> getPrerequisiteParent(
    const Feat &feat,
    const std::unordered_map<FeatType, std::shared_ptr<Feat>> &feats) {

    auto prerequisites = getValidPrerequisites(feat, feats);
    if (prerequisites.size() == 1) {
        return prerequisites.front();
    }
    if (prerequisites.size() != 2) {
        return std::nullopt;
    }

    if (dependsOn(prerequisites[0], prerequisites[1], feats)) {
        return prerequisites[0];
    }
    if (dependsOn(prerequisites[1], prerequisites[0], feats)) {
        return prerequisites[1];
    }
    return std::nullopt;
}

static std::unordered_map<FeatType, FeatType> getDisplayParents(
    const std::unordered_map<FeatType, std::shared_ptr<Feat>> &feats) {

    std::unordered_map<FeatType, std::vector<FeatType>> successorParents;
    for (auto &feat : feats) {
        if (!isValidFeat(feat.second->successor) || feats.count(feat.second->successor) == 0) {
            continue;
        }

        const Feat &child = *feats.at(feat.second->successor);
        if (isCoherentSuccessor(*feat.second, feat.first, child, feats)) {
            successorParents[feat.second->successor].push_back(feat.first);
        }
    }

    std::unordered_map<FeatType, FeatType> result;
    for (auto &feat : feats) {
        auto maybeSuccessorParents = successorParents.find(feat.first);
        if (maybeSuccessorParents != successorParents.end() && maybeSuccessorParents->second.size() == 1) {
            result.insert({feat.first, maybeSuccessorParents->second.front()});
            continue;
        }

        auto prerequisiteParent = getPrerequisiteParent(*feat.second, feats);
        if (prerequisiteParent) {
            result.insert({feat.first, *prerequisiteParent});
        }
    }
    return result;
}

static FeatType getChainRoot(
    FeatType type,
    const std::unordered_map<FeatType, FeatType> &parents) {

    FeatType result = type;
    std::set<FeatType> visited;
    while (visited.insert(result).second) {
        auto maybeParent = parents.find(result);
        if (maybeParent == parents.end()) {
            break;
        }
        result = maybeParent->second;
    }
    return result;
}

static int getVisualIndex(
    FeatType type,
    const std::unordered_map<FeatType, FeatType> &parents) {

    int result = 0;
    FeatType current = type;
    std::set<FeatType> visited;
    while (visited.insert(current).second) {
        auto maybeParent = parents.find(current);
        if (maybeParent == parents.end()) {
            break;
        }
        ++result;
        current = maybeParent->second;
    }
    return result;
}

static bool hasOwnedChainMember(
    FeatType type,
    const CreatureAttributes &attributes,
    const std::unordered_map<FeatType, FeatType> &parents) {

    FeatType current = type;
    std::set<FeatType> visited;
    while (visited.insert(current).second) {
        if (attributes.hasFeat(current)) {
            return true;
        }

        auto maybeParent = parents.find(current);
        if (maybeParent == parents.end()) {
            break;
        }
        current = maybeParent->second;
    }
    return false;
}

std::vector<FeatType> pickRecommendedFeats(
    const IFeats &feats,
    const CreatureAttributes &attributes,
    const CreatureClass &clazz,
    int count) {

    std::vector<FeatType> result;
    CreatureAttributes effective(attributes);
    const int baseGain = std::max(0, clazz.getFeatGain(attributes.getClassLevel(clazz.type()) + 1));
    if (attributes.getAggregateLevel() + 1 >= sw5e::kFirstAbilityCapstoneLevel &&
        feats.getLevelUpChoiceCount(attributes, clazz) > baseGain &&
        count > baseGain) {
        for (auto feat : feats.getLevelUpCandidates(effective, clazz)) {
            if (static_cast<int>(result.size()) >= count) {
                break;
            }
            if (tactical_abilities::isAbilityCapstoneFeat(feat)) {
                result.push_back(feat);
                effective.addFeat(feat);
                break;
            }
        }
    }
    for (auto feat : clazz.recommendedFeats()) {
        if (static_cast<int>(result.size()) >= count) {
            break;
        }
        if (feats.isLevelUpCandidate(feat, effective, clazz)) {
            result.push_back(feat);
            effective.addFeat(feat);
        }
    }
    return result;
}

std::vector<FeatType> selectAttackFeats(
    const std::set<FeatType> &owned,
    bool rangedWeapon,
    const std::function<std::shared_ptr<Feat>(FeatType)> &lookup) {

    std::vector<FeatType> result;
    int wanted = rangedWeapon ? 1 : 0;
    for (FeatType type : owned) {
        auto feat = lookup(type);
        if (!feat || feat->useType != wanted) {
            continue;
        }
        // Blank successor cells read as 0, so the successor only counts when
        // it is an attack feat of the same kind.
        if (isValidFeat(feat->successor) && feat->successor != type && owned.count(feat->successor) > 0) {
            auto next = lookup(feat->successor);
            if (next && next->useType == wanted) {
                continue;
            }
        }
        result.push_back(type);
    }
    return result;
}

void Feats::init() {
    std::shared_ptr<TwoDA> feats(_twoDas.get("feat"));
    if (!feats) {
        return;
    }

    for (int row = 0; row < feats->getRowCount(); ++row) {
        std::string name(_strings.getText(feats->getInt(row, "name", -1)));
        std::string description(_strings.getText(feats->getInt(row, "description", -1)));
        std::shared_ptr<Texture> icon(_textures.getIcon(feats->getString(row, "icon"), TextureUsage::GUI));
        uint32_t minCharLevel = feats->getInt(row, "mincharlevel");
        uint32_t minStrength = feats->getInt(row, "minstr", 0);
        uint32_t minDexterity = feats->getInt(row, "mindex", 0);
        uint32_t minConstitution = feats->getInt(row, "mincon", 0);
        uint32_t minIntelligence = feats->getInt(row, "minint", 0);
        uint32_t minWisdom = feats->getInt(row, "minwis", 0);
        uint32_t minCharisma = feats->getInt(row, "mincha", 0);
        auto preReqFeat1 = static_cast<FeatType>(feats->getInt(row, "prereqfeat1"));
        auto preReqFeat2 = static_cast<FeatType>(feats->getInt(row, "prereqfeat2"));
        auto successor = static_cast<FeatType>(feats->getInt(row, "successor"));
        uint32_t pips = feats->getInt(row, "pips");
        uint32_t category = feats->getHexInt(row, "category");
        int maxCR = feats->getInt(row, "maxcr");
        uint32_t exclusion = feats->getHexInt(row, "exclusion");

        auto feat = std::make_shared<Feat>();
        feat->name = std::move(name);
        feat->description = std::move(description);
        feat->icon = std::move(icon);
        feat->minCharLevel = minCharLevel;
        feat->minStrength = minStrength;
        feat->minDexterity = minDexterity;
        feat->minConstitution = minConstitution;
        feat->minIntelligence = minIntelligence;
        feat->minWisdom = minWisdom;
        feat->minCharisma = minCharisma;
        feat->preReqFeat1 = preReqFeat1;
        feat->preReqFeat2 = preReqFeat2;
        feat->successor = successor;
        feat->pips = pips;
        feat->category = category;
        feat->maxCR = maxCR;
        feat->exclusion = exclusion;
        feat->useType = feats->getInt(row, "usetype", -1);
        feat->spellId = feats->getIntOpt(row, "spellid");
        _feats.insert(std::make_pair(static_cast<FeatType>(row), std::move(feat)));
    }
}

std::shared_ptr<Feat> Feats::get(FeatType type) const {
    auto it = _feats.find(type);
    return it != _feats.end() ? it->second : nullptr;
}

bool Feats::hasEligibleAbilityCapstone(const CreatureAttributes &attributes, const CreatureClass &clazz) const {
    const int nextAggLevel = attributes.getAggregateLevel() + 1;
    if (nextAggLevel < sw5e::kFirstAbilityCapstoneLevel) {
        return false;
    }
    if (tactical_abilities::ownedAbilityCapstoneCount(attributes) >= sw5e::abilityCapstoneFeatsLimit(nextAggLevel)) {
        return false;
    }
    for (int f = tactical_abilities::kFirstAbilityCapstoneFeat;
         f <= tactical_abilities::kLastAbilityCapstoneFeat;
         ++f) {
        const auto ft = static_cast<FeatType>(f);
        if (attributes.hasFeat(ft) || !clazz.isFeatSelectable(ft)) {
            continue;
        }
        auto it = _feats.find(ft);
        if (it != _feats.end() && it->second && meetsAbilityPrereqs(ft, *it->second, attributes)) {
            return true;
        }
    }
    return false;
}

int Feats::getLevelUpChoiceCount(const CreatureAttributes &attributes, const CreatureClass &clazz) const {
    int nextClassLevel = attributes.getClassLevel(clazz.type()) + 1;
    int base = std::max(0, clazz.getFeatGain(nextClassLevel));
    return base + (hasEligibleAbilityCapstone(attributes, clazz) ? 1 : 0);
}

bool Feats::isLevelUpCandidate(FeatType type, const CreatureAttributes &attributes, const CreatureClass &clazz) const {
    if (!isValidFeat(type) || attributes.hasFeat(type) || !clazz.isFeatSelectable(type)) {
        return false;
    }
    if (tactical_abilities::isClassCapstoneFeat(type)) {
        return false;
    }

    std::shared_ptr<Feat> feat(get(type));
    if (!feat) {
        return false;
    }

    int nextCharacterLevel = attributes.getAggregateLevel() + 1;
    if (nextCharacterLevel < static_cast<int>(feat->minCharLevel)) {
        return false;
    }
    if (!meetsAbilityPrereqs(type, *feat, attributes)) {
        return false;
    }

    if (tactical_abilities::isAbilityCapstoneFeat(type)) {
        if (nextCharacterLevel < sw5e::kFirstAbilityCapstoneLevel ||
            tactical_abilities::ownedAbilityCapstoneCount(attributes) >=
                sw5e::abilityCapstoneFeatsLimit(nextCharacterLevel)) {
            return false;
        }
    } else {
        int baseGain = std::max(0, clazz.getFeatGain(attributes.getClassLevel(clazz.type()) + 1));
        if (baseGain <= 0 && hasEligibleAbilityCapstone(attributes, clazz)) {
            return false;
        }
    }

    if (isValidFeat(feat->preReqFeat1) && !attributes.hasFeat(feat->preReqFeat1)) {
        return false;
    }
    if (isValidFeat(feat->preReqFeat2) && !attributes.hasFeat(feat->preReqFeat2)) {
        return false;
    }

    if (tactical_abilities::isManeuverFeat(type)) {
        ClassType ct = clazz.type();
        if (ct != ClassType::Soldier && ct != ClassType::Commando) {
            return false;
        }
        int martialLevel = tactical_abilities::martialClassLevel(attributes, ct);
        if (martialLevel < 2 ||
            tactical_abilities::ownedManeuverCount(attributes) >= sw5e::maneuversKnownLimit(martialLevel)) {
            return false;
        }
    }
    if (tactical_abilities::isFightingStyleFeat(type)) {
        int minStyleLevel = tactical_abilities::fightingStyleMinClassLevel(clazz.type());
        if (minStyleLevel <= 0 ||
            tactical_abilities::fightingStyleClassLevel(attributes, clazz.type()) < minStyleLevel ||
            tactical_abilities::hasAnyFightingStyle(attributes)) {
            return false;
        }
    }
    if (tactical_abilities::isGuardianAuraFeat(type)) {
        if (!tactical_abilities::isGuardianLineClass(clazz.type())) {
            return false;
        }
        int gLevel = tactical_abilities::guardianLineLevel(attributes, clazz.type());
        if (gLevel < 3 ||
            tactical_abilities::ownedGuardianAuraCount(attributes) >= sw5e::guardianAurasKnownLimit(gLevel)) {
            return false;
        }
    }
    if (empower::isEmpowerFeat(type)) {
        if (!empower::isConsularLineClass(clazz.type())) {
            return false;
        }
        int cLevel = empower::consularLineLevel(attributes, clazz.type());
        if (cLevel < 2 ||
            empower::ownedEmpowerCount(attributes) >= sw5e::forceEmpowerOptionsKnownLimit(cLevel)) {
            return false;
        }
    }

    return true;
}

std::vector<FeatType> Feats::getLevelUpCandidates(const CreatureAttributes &attributes, const CreatureClass &clazz) const {
    std::vector<FeatType> result;
    for (auto &feat : _feats) {
        if (isLevelUpCandidate(feat.first, attributes, clazz)) {
            result.push_back(feat.first);
        }
    }
    std::sort(result.begin(), result.end());
    return result;
}

std::vector<FeatDisplayEntry> Feats::getLevelUpDisplayEntries(const CreatureAttributes &attributes, const CreatureClass &clazz) const {
    auto parents = getDisplayParents(_feats);

    std::vector<FeatDisplayEntry> result;
    for (auto &feat : _feats) {
        FeatType chainRoot = getChainRoot(feat.first, parents);

        bool owned = attributes.hasFeat(feat.first);
        int listValue = clazz.getFeatListValue(feat.first);
        bool chainVisible = clazz.isFeatSelectable(chainRoot);
        bool manualFeatVisible = isManualFeatListValue(listValue) &&
                                 (chainVisible || hasOwnedChainMember(feat.first, attributes, parents));
        bool visible = owned || manualFeatVisible;
        if (!owned && tactical_abilities::isManeuverFeat(feat.first) &&
            clazz.type() != ClassType::Soldier && clazz.type() != ClassType::Commando) {
            visible = false;
        }
        if (!owned && tactical_abilities::isFightingStyleFeat(feat.first) &&
            tactical_abilities::fightingStyleMinClassLevel(clazz.type()) <= 0) {
            visible = false;
        }
        if (!owned && tactical_abilities::isFightingMasteryFeat(feat.first)) {
            const bool ownsPrereqStyle = !isValidFeat(feat.second->preReqFeat1) ||
                                          attributes.hasFeat(feat.second->preReqFeat1);
            if (!ownsPrereqStyle && tactical_abilities::fightingStyleMinClassLevel(clazz.type()) <= 0) {
                visible = false;
            }
        }
        if (!owned && tactical_abilities::isGuardianAuraFeat(feat.first) &&
            !tactical_abilities::isGuardianLineClass(clazz.type())) {
            visible = false;
        }
        if (!owned && empower::isEmpowerFeat(feat.first) &&
            !empower::isConsularLineClass(clazz.type())) {
            visible = false;
        }
        if (!owned && tactical_abilities::isClassCapstoneFeat(feat.first)) {
            visible = false;
        }
        if (!visible) {
            continue;
        }

        FeatAvailability availability = FeatAvailability::Owned;
        if (owned) {
            availability = FeatAvailability::Owned;
        } else if (isManualFeatListValue(listValue)) {
            int nextCharacterLevel = attributes.getAggregateLevel() + 1;
            int martialLevel = tactical_abilities::isManeuverFeat(feat.first)
                                   ? tactical_abilities::martialClassLevel(attributes, clazz.type())
                                   : nextCharacterLevel;
            int baseGain = std::max(0, clazz.getFeatGain(attributes.getClassLevel(clazz.type()) + 1));
            if (nextCharacterLevel < static_cast<int>(feat.second->minCharLevel) ||
                (tactical_abilities::isManeuverFeat(feat.first) && martialLevel < 2) ||
                (tactical_abilities::isGuardianAuraFeat(feat.first) &&
                 tactical_abilities::guardianLineLevel(attributes, clazz.type()) < 3) ||
                (empower::isEmpowerFeat(feat.first) &&
                 empower::consularLineLevel(attributes, clazz.type()) < 2) ||
                (tactical_abilities::isFightingStyleFeat(feat.first) &&
                 tactical_abilities::fightingStyleClassLevel(attributes, clazz.type()) <
                     tactical_abilities::fightingStyleMinClassLevel(clazz.type()))) {
                availability = FeatAvailability::LockedMinLevel;
            } else if (!meetsAbilityPrereqs(feat.first, *feat.second, attributes) ||
                       (tactical_abilities::isAbilityCapstoneFeat(feat.first) &&
                        tactical_abilities::ownedAbilityCapstoneCount(attributes) >=
                            sw5e::abilityCapstoneFeatsLimit(nextCharacterLevel)) ||
                       (!tactical_abilities::isAbilityCapstoneFeat(feat.first) &&
                        baseGain <= 0 &&
                        hasEligibleAbilityCapstone(attributes, clazz)) ||
                       (tactical_abilities::isFightingStyleFeat(feat.first) &&
                        tactical_abilities::hasAnyFightingStyle(attributes)) ||
                       (tactical_abilities::isGuardianAuraFeat(feat.first) &&
                        tactical_abilities::ownedGuardianAuraCount(attributes) >=
                            sw5e::guardianAurasKnownLimit(
                                tactical_abilities::guardianLineLevel(attributes, clazz.type()))) ||
                       (empower::isEmpowerFeat(feat.first) &&
                        empower::ownedEmpowerCount(attributes) >=
                            sw5e::forceEmpowerOptionsKnownLimit(
                                empower::consularLineLevel(attributes, clazz.type()))) ||
                       (tactical_abilities::isManeuverFeat(feat.first) &&
                        tactical_abilities::ownedManeuverCount(attributes) >= sw5e::maneuversKnownLimit(martialLevel)) ||
                       (isValidFeat(feat.second->preReqFeat1) && !attributes.hasFeat(feat.second->preReqFeat1)) ||
                       (isValidFeat(feat.second->preReqFeat2) && !attributes.hasFeat(feat.second->preReqFeat2))) {
                availability = FeatAvailability::LockedMissingPrerequisite;
            } else {
                availability = FeatAvailability::Selectable;
            }
        }

        FeatDisplayEntry entry;
        entry.type = feat.first;
        entry.availability = availability;
        entry.chainRoot = chainRoot;
        entry.tier = static_cast<int>(feat.second->pips);
        entry.visualIndex = getVisualIndex(feat.first, parents);
        result.push_back(std::move(entry));
    }

    std::sort(result.begin(), result.end(), [](const auto &left, const auto &right) {
        if (left.chainRoot != right.chainRoot) {
            return static_cast<int>(left.chainRoot) < static_cast<int>(right.chainRoot);
        }
        if (left.visualIndex != right.visualIndex) {
            return left.visualIndex < right.visualIndex;
        }
        return static_cast<int>(left.type) < static_cast<int>(right.type);
    });
    return result;
}

} // namespace game

} // namespace reone
