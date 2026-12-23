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

#include "reone/game/d20/tacticalabilities.h"

#include <algorithm>
#include <cmath>
#include <limits>

#include <boost/algorithm/string.hpp>
#include <boost/format.hpp>
#include <glm/gtc/constants.hpp>

#include "reone/game/action/attackobject.h"
#include "reone/game/attack.h"
#include "reone/game/combatfeedback.h"
#include "reone/game/coopsession.h"
#include "reone/game/d20/attributes.h"
#include "reone/game/d20/class.h"
#include "reone/game/d20/empower.h"
#include "reone/game/d20/forms.h"
#include "reone/game/d20/k2feats.h"
#include "reone/game/d20/speciestraits.h"
#include "reone/game/d20/spell.h"
#include "reone/game/d20/sw5erules.h"
#include "reone/game/effect/acincrease.h"
#include "reone/game/effect/attackdecrease.h"
#include "reone/game/effect/attackincrease.h"
#include "reone/game/effect/blind.h"
#include "reone/game/effect/damage.h"
#include "reone/game/effect/damageforcepoints.h"
#include "reone/game/effect/damageincrease.h"
#include "reone/game/effect/frightened.h"
#include "reone/game/effect/heal.h"
#include "reone/game/effect/horrified.h"
#include "reone/game/effect/knockdown.h"
#include "reone/game/effect/linkeffects.h"
#include "reone/game/effect/movementspeeddecrease.h"
#include "reone/game/effect/movementspeedincrease.h"
#include "reone/game/effect/poison.h"
#include "reone/game/effect/savingthrowincrease.h"
#include "reone/game/effect/temporaryhitpoints.h"
#include "reone/game/effect/visual.h"
#include "reone/game/di/services.h"
#include "reone/game/floatingtext.h"
#include "reone/game/game.h"
#include "reone/game/hitvisuals.h"
#include "reone/game/object/area.h"
#include "reone/game/object/creature.h"
#include "reone/game/object/door.h"
#include "reone/game/object/item.h"
#include "reone/game/object/module.h"
#include "reone/game/party.h"
#include "reone/game/reputes.h"
#include "reone/graphics/context.h"
#include "reone/scene/graphs.h"
#include "reone/scene/node/model.h"
#include "reone/system/logutil.h"
#include "reone/system/randomutil.h"

namespace reone {

namespace game {

namespace tactical_abilities {

namespace {

constexpr int kAllDamageTypeFlags = (1 << 15) - 1;
constexpr int kAllSavingThrows = 0;
constexpr int kReflexSavingThrow = 2;

float pointToSegmentDistXY(const glm::vec2 &p, const glm::vec2 &a, const glm::vec2 &b) {
    glm::vec2 ab = b - a;
    float len2 = glm::dot(ab, ab);
    if (len2 <= 1e-6f) {
        return glm::distance(p, a);
    }
    float t = std::clamp(glm::dot(p - a, ab) / len2, 0.0f, 1.0f);
    return glm::distance(p, a + ab * t);
}

bool closedDoorBlocksSegment(Area &area, const glm::vec3 &a, const glm::vec3 &b, float clearance = 1.15f) {
    glm::vec2 a2(a.x, a.y);
    glm::vec2 b2(b.x, b.y);
    for (const auto &obj : area.getObjectsByType(ObjectType::Door)) {
        auto door = std::static_pointer_cast<Door>(obj);
        if (!door || door->isOpen() || !door->isRuntimeLive()) {
            continue;
        }
        glm::vec2 d2(door->position().x, door->position().y);
        if (pointToSegmentDistXY(d2, a2, b2) <= clearance) {
            return true;
        }
    }
    return false;
}

struct WalkStepResult {
    glm::vec3 pos {0.0f};
    float moved {0.0f};
    bool blockedByDoor {false};
};

WalkStepResult stepWalkmeshPath(
    Area &area,
    const Creature &mover,
    const glm::vec3 &start,
    const glm::vec2 &dirXY,
    float maxDistance) {
    WalkStepResult res;
    res.pos = start;
    float len = glm::length(dirXY);
    if (len <= 1e-4f || maxDistance <= 0.0f) {
        return res;
    }
    glm::vec2 unitDir = dirXY / len;
    constexpr float kStepSize = 0.25f;
    int steps = std::max(1, static_cast<int>(std::floor(maxDistance / kStepSize + 0.001f)));
    glm::vec3 prev = start;
    for (int i = 1; i <= steps; ++i) {
        float dist = std::min(maxDistance, static_cast<float>(i) * kStepSize);
        glm::vec3 cand(start.x + unitDir.x * dist, start.y + unitDir.y * dist, prev.z);
        auto grounded = area.walkablePointAt(cand);
        if (!grounded || std::abs(grounded->z - prev.z) > 1.25f) {
            break;
        }
        if (closedDoorBlocksSegment(area, prev, *grounded)) {
            res.blockedByDoor = true;
            break;
        }
        glm::vec3 zLift(0.0f, 0.0f, 0.55f);
        if (!area.isStraightWalkClear(prev + zLift, *grounded + zLift, &mover)) {
            break;
        }
        prev = *grounded;
        res.pos = prev;
        res.moved = glm::distance(glm::vec2(start.x, start.y), glm::vec2(prev.x, prev.y));
    }
    return res;
}

void applyTaggedTempEffect(
    Object &target,
    const std::shared_ptr<Object> &creator,
    int32_t spellId,
    std::shared_ptr<Effect> effect,
    float duration) {
    effect->setSaveFacingCreator(creator);
    effect->setSaveFacingSpellId(spellId);
    target.applyEffect(std::move(effect), DurationType::Temporary, duration);
}

void emitHostLog(Game &game, const Creature *attacker, const Object *target, const std::string &line) {
    if (auto *coop = game.coop(); coop && coop->isHost()) {
        coop->hostSendCombatLog(attacker, target, line);
    }
}

void addCombatFlashRing(Game &game, const std::string &id, const glm::vec3 &center, float radius, const glm::vec3 &color, float duration) {
    if (graphics::isNoGpuMode()) {
        return;
    }
    scene::GroundTelegraph flash;
    flash.id = id;
    flash.shape = 0;
    flash.center = center;
    flash.radius = radius;
    flash.elapsed = 0.0f;
    flash.duration = duration;
    flash.color = color;
    auto &sceneGraph = game.services().scene.graphs.get(kSceneMain);
    sceneGraph.upsertGroundTelegraph(std::move(flash));
    sceneGraph.addTransientPointLight(center + glm::vec3(0.0f, 0.0f, 1.0f), color, std::max(3.5f, radius), 1.8f, std::min(0.45f, duration));
}

bool hasTaggedEffect(const Object &object, int32_t spellId, uint32_t creatorId = 0) {
    if (spellId < 0) {
        return false;
    }
    const uint32_t targetId = static_cast<uint32_t>(spellId);
    for (const auto &applied : object.effects()) {
        if (applied.spellId != targetId || applied.id == kUnassignedEffectId || !applied.hasLiveRuntimeSource()) {
            continue;
        }
        if (creatorId == 0 || creatorId == kSavedEffectInvalidObjectId) {
            return true;
        }
        auto bound = applied.boundCreator();
        uint32_t effCreator = bound ? bound->id() : applied.creatorId;
        if (effCreator == 0 || effCreator == kSavedEffectInvalidObjectId || effCreator == creatorId) {
            return true;
        }
    }
    return false;
}

} // namespace

bool isEnemyBetween(Game &game, const Creature &a, const Creature &b) {
    if (a.id() == b.id() || game.services().game.reputes.phasesConflict(a.id(), b.id())) {
        return false;
    }
    return game.services().game.reputes.getIsEnemy(a, b);
}

namespace {

bool isAllyBetween(Game &game, const Creature &a, const Creature &b) {
    if (a.id() == b.id()) {
        return true;
    }
    if (isEnemyBetween(game, a, b)) {
        return false;
    }
    return a.faction() == b.faction();
}

} // namespace

bool isCoopAllyOf(Game &game, const Creature &caster, const Creature &cand) {
    auto *coop = game.coop();
    if (coop && coop->isDedicatedHostDummy(cand)) {
        return false;
    }
    const auto &reputes = game.services().game.reputes;
    if (reputes.phasesConflict(caster.id(), cand.id()) || isEnemyBetween(game, caster, cand)) {
        return false;
    }
    if (caster.id() == cand.id()) {
        return true;
    }
    if (reputes.isPvpGuest(caster.id()) && reputes.isPvpGuest(cand.id())) {
        return reputes.sameCustomParty(caster.id(), cand.id());
    }
    if (isAllyBetween(game, caster, cand)) {
        return true;
    }
    return coop && coop->isRevivableCoopAlly(cand);
}

static bool isEligibleLayOnHandsTarget(Game &game, const Creature &caster, const Creature &cand) {
    return &cand != &caster &&
           cand.isRuntimeLive() &&
           !cand.isDead() &&
           !cand.isReplicaDowned() &&
           !cand.plotFlag() &&
           isCoopAllyOf(game, caster, cand);
}

std::shared_ptr<Creature> selectAutoLayOnHandsTarget(Game &game, const Creature &caster) {
    auto module = game.module();
    auto area = module ? module->area() : nullptr;
    if (!area) {
        return nullptr;
    }
    std::shared_ptr<Creature> best;
    float bestRatio = std::numeric_limits<float>::infinity();
    float bestDist = std::numeric_limits<float>::infinity();
    for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
        auto cand = std::static_pointer_cast<Creature>(obj);
        if (!cand || !isEligibleLayOnHandsTarget(game, caster, *cand)) {
            continue;
        }
        const float dist = glm::distance(caster.position(), cand->position());
        if (dist > sw5e::kAlignBoonRangeMeters) {
            continue;
        }
        const float ratio = static_cast<float>(cand->currentHitPoints()) /
                            static_cast<float>(std::max(1, cand->maxHitPoints()));
        constexpr float kEps = 1e-4f;
        const bool better = !best ||
                            ratio < bestRatio - kEps ||
                            (std::abs(ratio - bestRatio) <= kEps &&
                             (dist < bestDist - kEps ||
                              (std::abs(dist - bestDist) <= kEps && cand->id() < best->id())));
        if (better) {
            best = std::move(cand);
            bestRatio = ratio;
            bestDist = dist;
        }
    }
    return best;
}

namespace {

bool isRevivableAllyFor(Game &game, const Creature &caster, const Creature &cand) {
    if (cand.id() == caster.id()) {
        return false;
    }
    auto *coop = game.coop();
    if (coop && coop->isDedicatedHostDummy(cand)) {
        return false;
    }
    const auto &reputes = game.services().game.reputes;
    if (reputes.phasesConflict(caster.id(), cand.id()) || isEnemyBetween(game, caster, cand)) {
        return false;
    }
    if (!cand.isDead() && !cand.isReplicaDowned()) {
        return false;
    }
    if (reputes.isPvpGuest(caster.id()) && reputes.isPvpGuest(cand.id())) {
        return reputes.sameCustomParty(caster.id(), cand.id());
    }
    if (coop) {
        return coop->isRevivableCoopAlly(cand);
    }
    return game.party().isMember(cand);
}

bool hasRangedWeaponEquipped(const Creature &creature) {
    auto weapon = creature.getEquippedItem(InventorySlots::rightWeapon);
    return weapon && weapon->isRanged();
}

bool inWeaponReach(const Creature &attacker, const Object &target) {
    float reach = hasRangedWeaponEquipped(attacker) ? 26.0f : 4.5f;
    return glm::distance(attacker.position(), target.position()) <= reach;
}

std::string remainingDiceSuffix(const Creature &creature) {
    const auto *pool = creature.chargePool(sw5e::kSuperiorityPoolId);
    if (!pool) {
        return "";
    }
    return " [" + std::to_string(pool->current) + "/" + std::to_string(pool->max) + " dice]";
}

void dealBonusManeuverDamage(
    Creature &attacker,
    const std::shared_ptr<Object> &attackerPtr,
    Object &target,
    int dieRoll,
    int damageFlags) {
    if (dieRoll <= 0 || target.isDead()) {
        return;
    }
    DamageType dtype = getPrimaryDamageType(damageFlags);
    auto dmg = std::make_shared<DamageEffect>(dieRoll, dtype, DamagePower::Normal);
    dmg->setFromReaction(true);
    dmg->setSaveFacingCreator(attackerPtr);
    target.applyEffect(std::move(dmg), DurationType::Instant);
}

void removeNonTempHpEffectsBySpellId(Object &object, int32_t spellId) {
    if (spellId < 0) {
        return;
    }
    std::vector<EffectId> toRemove;
    const uint32_t targetId = static_cast<uint32_t>(spellId);
    for (const auto &applied : object.effects()) {
        if (applied.spellId == targetId &&
            applied.id != kUnassignedEffectId &&
            applied.type() != EffectType::TemporaryHitpoints) {
            toRemove.push_back(applied.id);
        }
    }
    for (EffectId id : toRemove) {
        object.removeEffectsById(id);
    }
}

std::shared_ptr<Creature> findAllyTargetEnemy(Game &game, Area &area, const Creature &ally) {
    if (auto current = ally.getAttackTarget()) {
        if (auto enemy = std::dynamic_pointer_cast<Creature>(current);
            enemy && !enemy->isDead() && !enemy->plotFlag() && isEnemyBetween(game, ally, *enemy) &&
            inWeaponReach(ally, *enemy) && !closedDoorBlocksSegment(area, ally.position(), enemy->position())) {
            return enemy;
        }
    }
    std::shared_ptr<Creature> best;
    float bestDist = std::numeric_limits<float>::infinity();
    for (const auto &obj : area.getObjectsByType(ObjectType::Creature)) {
        auto foe = std::static_pointer_cast<Creature>(obj);
        if (!foe || foe->isDead() || foe->plotFlag() || !isEnemyBetween(game, ally, *foe)) {
            continue;
        }
        if (!inWeaponReach(ally, *foe) || closedDoorBlocksSegment(area, ally.position(), foe->position())) {
            continue;
        }
        float d = glm::distance(ally.position(), foe->position());
        if (d < bestDist) {
            bestDist = d;
            best = std::move(foe);
        }
    }
    return best;
}

bool hasLivingCreatureNear(
    Area &area,
    const glm::vec3 &pos,
    const Creature *ignoreA,
    const Creature *ignoreB,
    float radius = 0.45f,
    const Creature *relocatedCreature = nullptr,
    const glm::vec3 *relocatedPos = nullptr) {
    const float radius2 = radius * radius;
    const glm::vec2 p2(pos.x, pos.y);
    for (const auto &obj : area.getObjectsByType(ObjectType::Creature)) {
        auto cr = std::static_pointer_cast<Creature>(obj);
        if (!cr || cr.get() == ignoreA || cr.get() == ignoreB || cr->isDead()) {
            continue;
        }
        const glm::vec3 &crPos =
            (relocatedCreature && relocatedPos && cr.get() == relocatedCreature) ? *relocatedPos : cr->position();
        glm::vec2 c2(crPos.x, crPos.y);
        glm::vec2 d = c2 - p2;
        if (glm::dot(d, d) < radius2 && std::abs(crPos.z - pos.z) <= 1.5f) {
            return true;
        }
    }
    if (relocatedPos &&
        relocatedCreature != ignoreA &&
        relocatedCreature != ignoreB &&
        (!relocatedCreature || relocatedCreature->isDead())) {
        glm::vec2 c2(relocatedPos->x, relocatedPos->y);
        glm::vec2 d = c2 - p2;
        if (glm::dot(d, d) < radius2 && std::abs(relocatedPos->z - pos.z) <= 1.5f) {
            return true;
        }
    }
    return false;
}

std::optional<glm::vec3> findRescueLandingSpot(
    Area &area,
    const Creature &caster,
    const Creature &target,
    const glm::vec3 &anchorPos,
    const Creature *relocatedCreature = nullptr,
    const glm::vec3 *relocatedPos = nullptr) {
    const glm::vec3 zLift(0.0f, 0.0f, 0.55f);
    auto validLanding = [&](const glm::vec3 &cand, glm::vec3 &out) -> bool {
        auto grounded = area.walkablePointAt(cand);
        if (!grounded || std::abs(grounded->z - caster.position().z) > 1.5f) {
            return false;
        }
        float d = glm::distance(glm::vec2(caster.position().x, caster.position().y),
                                glm::vec2(grounded->x, grounded->y));
        if (d > sw5e::kRescueLandingRadiusMeters) {
            return false;
        }
        if (closedDoorBlocksSegment(area, caster.position(), *grounded) ||
            closedDoorBlocksSegment(area, anchorPos, *grounded)) {
            return false;
        }
        if (!area.isStraightWalkClear(anchorPos + zLift, *grounded + zLift, &target)) {
            return false;
        }
        if (hasLivingCreatureNear(area, *grounded, &caster, &target, 0.45f, relocatedCreature, relocatedPos)) {
            return false;
        }
        out = *grounded;
        return true;
    };

    glm::vec3 chosen;
    if (glm::distance(glm::vec2(caster.position().x, caster.position().y),
                      glm::vec2(anchorPos.x, anchorPos.y)) <= sw5e::kRescueLandingRadiusMeters &&
        validLanding(anchorPos, chosen)) {
        return chosen;
    }
    glm::vec2 baseDir(anchorPos.x - caster.position().x, anchorPos.y - caster.position().y);
    float baseAngle = glm::length(baseDir) > 1e-4f ? std::atan2(baseDir.y, baseDir.x) : caster.getFacing();
    static constexpr float kOffsets[] {
        0.0f, 0.5236f, -0.5236f, 1.0472f, -1.0472f, 1.5708f, -1.5708f, 2.3562f, -2.3562f, 3.1416f};
    for (float offset : kOffsets) {
        float ang = baseAngle + offset;
        glm::vec3 probe(
            caster.position().x + std::cos(ang) * 1.15f,
            caster.position().y + std::sin(ang) * 1.15f,
            caster.position().z);
        if (validLanding(probe, chosen)) {
            return chosen;
        }
    }
    return std::nullopt;
}

bool isTwinnedCustomCandidateBase(
    const Area &area,
    Game &game,
    const Creature &caster,
    const Creature &primary,
    const Creature &cand) {
    return &cand != &caster &&
           &cand != &primary &&
           cand.isRuntimeLive() &&
           !area.isObjectPendingDestruction(cand) &&
           !cand.plotFlag() &&
           !game.services().game.reputes.phasesConflict(caster.id(), cand.id());
}

bool isTwinnedHostileCandidate(Game &game, const Creature &caster, const Creature &cand) {
    if (cand.isDead()) {
        return false;
    }
    const auto &reputes = game.services().game.reputes;
    if (reputes.isPvpGuest(caster.id()) && reputes.isPvpGuest(cand.id())) {
        return reputes.canPvpEngage(caster, cand, /*allowBreakSourceGrace=*/true);
    }
    return !reputes.isGarrisonFriendly(caster, cand) && isEnemyBetween(game, caster, cand);
}

} // namespace

int martialClassLevel(const CreatureAttributes &attributes, ClassType gaining) {
    int level = attributes.getClassLevel(ClassType::Soldier) + attributes.getClassLevel(ClassType::Commando);
    if (gaining == ClassType::Soldier || gaining == ClassType::Commando) {
        ++level;
    }
    return level;
}

int ownedManeuverCount(const CreatureAttributes &attributes) {
    int count = 0;
    for (int f = kFirstManeuverFeat; f <= kLastManeuverFeat; ++f) {
        if (attributes.hasFeat(static_cast<FeatType>(f))) {
            ++count;
        }
    }
    return count;
}

int fightingStyleClassLevel(const CreatureAttributes &attributes, ClassType gaining) {
    if (gaining == ClassType::Soldier || gaining == ClassType::Commando) {
        return attributes.getClassLevel(ClassType::Soldier) + attributes.getClassLevel(ClassType::Commando) + 1;
    }
    if (gaining == ClassType::Scout || gaining == ClassType::JediGuardian) {
        return attributes.getClassLevel(gaining) + 1;
    }
    return 0;
}

bool hasAnyFightingStyle(const CreatureAttributes &attributes) {
    for (int f = kFirstStyleFeat; f <= kLastStyleFeat; ++f) {
        if (attributes.hasFeat(static_cast<FeatType>(f))) {
            return true;
        }
    }
    return false;
}

int guardianLineLevel(const CreatureAttributes &attributes, ClassType gaining) {
    int level = attributes.getClassLevel(ClassType::JediGuardian) +
                attributes.getClassLevel(ClassType::JediWeaponMaster) +
                attributes.getClassLevel(ClassType::SithMarauder);
    if (isGuardianLineClass(gaining)) {
        ++level;
    }
    return level;
}

int ownedGuardianAuraCount(const CreatureAttributes &attributes) {
    int count = 0;
    for (int f = kFirstGuardianAuraFeat; f <= kLastGuardianAuraFeat; ++f) {
        if (attributes.hasFeat(static_cast<FeatType>(f))) {
            ++count;
        }
    }
    return count;
}

bool hasAnyGuardianAura(const CreatureAttributes &attributes) {
    return ownedGuardianAuraCount(attributes) > 0;
}

bool isForceCapable(const CreatureAttributes &attributes) {
    if (attributes.hasFeat(FeatType::ForceSensitive)) {
        return true;
    }
    for (const auto &[clazz, level] : attributes.classLevels()) {
        if (clazz && level > 0 && clazz->forcePointsPerLevel() > 0) {
            return true;
        }
    }
    return false;
}

ClassType dominantNonForceBaseClass(const CreatureAttributes &attributes) {
    static constexpr ClassType kBaseClasses[] {
        ClassType::Soldier,
        ClassType::Scout,
        ClassType::Scoundrel,
    };
    ClassType best = ClassType::Invalid;
    int bestLevel = 0;
    for (ClassType ct : kBaseClasses) {
        int lvl = attributes.getClassLevel(ct);
        if (lvl > bestLevel) {
            bestLevel = lvl;
            best = ct;
        }
    }
    return best;
}

bool hasAnyNonForceClassCapstone(const CreatureAttributes &attributes) {
    for (int f = kFirstClassCapstoneFeat; f <= kLastClassCapstoneFeat; ++f) {
        if (attributes.hasFeat(static_cast<FeatType>(f))) {
            return true;
        }
    }
    return false;
}

int ownedAbilityCapstoneCount(const CreatureAttributes &attributes) {
    int count = 0;
    for (int f = kFirstAbilityCapstoneFeat; f <= kLastAbilityCapstoneFeat; ++f) {
        if (attributes.hasFeat(static_cast<FeatType>(f))) {
            ++count;
        }
    }
    return count;
}

FeatType nonForceClassCapstoneDue(const CreatureAttributes &attributes) {
    if (attributes.getAggregateLevel() < sw5e::kClassCapstoneLevel || isForceCapable(attributes)) {
        return FeatType::Invalid;
    }
    switch (dominantNonForceBaseClass(attributes)) {
    case ClassType::Soldier:
        return static_cast<FeatType>(kFeatCapstoneMasterOfCombat);
    case ClassType::Scout:
        return static_cast<FeatType>(kFeatCapstoneFoeSlayer);
    case ClassType::Scoundrel:
        return static_cast<FeatType>(kFeatCapstoneStrokeOfLuck);
    default:
        return FeatType::Invalid;
    }
}

bool grantNonForceClassCapstoneIfDue(CreatureAttributes &attributes) {
    if (hasAnyNonForceClassCapstone(attributes)) {
        return false;
    }
    FeatType capstone = nonForceClassCapstoneDue(attributes);
    if (capstone == FeatType::Invalid) {
        return false;
    }
    attributes.addFeat(capstone);
    switch (static_cast<int>(capstone)) {
    case kFeatCapstoneMasterOfCombat: {
        Ability primary = attributes.dexterity() > attributes.strength() ? Ability::Dexterity : Ability::Strength;
        attributes.setAbilityScore(primary, attributes.getAbilityScore(primary) + 2);
        attributes.setAbilityScore(Ability::Constitution, attributes.getAbilityScore(Ability::Constitution) + 2);
        break;
    }
    case kFeatCapstoneFoeSlayer: {
        Ability primary = attributes.dexterity() > attributes.strength() ? Ability::Dexterity : Ability::Strength;
        attributes.setAbilityScore(primary, attributes.getAbilityScore(primary) + 2);
        attributes.setAbilityScore(Ability::Intelligence, attributes.getAbilityScore(Ability::Intelligence) + 2);
        break;
    }
    case kFeatCapstoneStrokeOfLuck:
        attributes.setAbilityScore(Ability::Dexterity, attributes.getAbilityScore(Ability::Dexterity) + 2);
        attributes.setAbilityScore(Ability::Intelligence, attributes.getAbilityScore(Ability::Intelligence) + 2);
        break;
    default:
        break;
    }
    return true;
}

bool revokeNonForceClassCapstone(CreatureAttributes &attributes) {
    auto dec = [&](Ability ability) {
        attributes.setAbilityScore(ability, std::max(8, attributes.getAbilityScore(ability) - 2));
    };
    if (auto f = static_cast<FeatType>(kFeatCapstoneMasterOfCombat); attributes.hasFeat(f)) {
        Ability primary = attributes.dexterity() > attributes.strength() ? Ability::Dexterity : Ability::Strength;
        attributes.removeFeat(f);
        dec(primary);
        dec(Ability::Constitution);
        return true;
    }
    if (auto f = static_cast<FeatType>(kFeatCapstoneFoeSlayer); attributes.hasFeat(f)) {
        Ability primary = attributes.dexterity() > attributes.strength() ? Ability::Dexterity : Ability::Strength;
        attributes.removeFeat(f);
        dec(primary);
        dec(Ability::Intelligence);
        return true;
    }
    if (auto f = static_cast<FeatType>(kFeatCapstoneStrokeOfLuck); attributes.hasFeat(f)) {
        attributes.removeFeat(f);
        dec(Ability::Dexterity);
        dec(Ability::Intelligence);
        return true;
    }
    return false;
}

template <typename HasFeatFn>
static int computeAbilityCapstoneSaveBonus(int aggregateLevel, int savingThrow, HasFeatFn &&hasFeat) {
    const int pb = sw5e::proficiencyBonus(aggregateLevel);
    int count = 0;
    if (savingThrow == static_cast<int>(sw5e::SaveKind::Fortitude)) {
        if (hasFeat(static_cast<FeatType>(kFeatCapstoneTitansPower))) {
            ++count;
        }
        if (hasFeat(static_cast<FeatType>(kFeatCapstoneUnnaturalResilience))) {
            ++count;
        }
    } else if (savingThrow == static_cast<int>(sw5e::SaveKind::Reflex)) {
        if (hasFeat(static_cast<FeatType>(kFeatCapstoneBlindingAgility))) {
            ++count;
        }
    } else if (savingThrow == static_cast<int>(sw5e::SaveKind::Will)) {
        if (hasFeat(static_cast<FeatType>(kFeatCapstoneCunningIntellect))) {
            ++count;
        }
        if (hasFeat(static_cast<FeatType>(kFeatCapstoneExaltedAwareness))) {
            ++count;
        }
        if (hasFeat(static_cast<FeatType>(kFeatCapstoneOverwhelmingPresence))) {
            ++count;
        }
    }
    return count * pb;
}

int abilityCapstoneSaveBonus(const CreatureAttributes &attributes, int savingThrow) {
    return computeAbilityCapstoneSaveBonus(attributes.getAggregateLevel(), savingThrow, [&](FeatType f) {
        return attributes.hasFeat(f);
    });
}

int abilityCapstoneSaveBonus(const Creature &creature, int savingThrow) {
    return computeAbilityCapstoneSaveBonus(creature.attributes().getAggregateLevel(), savingThrow, [&](FeatType f) {
        return creature.hasEffectiveFeat(f);
    });
}

bool isForcePowerSpell(Game &game, uint32_t spellId) {
    if (spellId == std::numeric_limits<uint32_t>::max()) {
        return false;
    }
    const int sid = static_cast<int>(spellId);
    if (isCustomAbility(sid)) {
        return isForceAbility(sid);
    }
    auto spell = game.services().game.spells.get(static_cast<SpellType>(spellId));
    if (!spell || spell->userType != 1) {
        return false;
    }
    std::string lowerLabel = boost::to_lower_copy(spell->label);
    return !boost::starts_with(lowerLabel, "g_") &&
           !boost::starts_with(lowerLabel, "item") &&
           lowerLabel.find("grenade") == std::string::npos;
}

float customAbilityCastRange(int spellId, float spellRange) {
    if (isStyleAbility(spellId) || spellId == kRescue || spellId == kShareLife || spellId == kSenseShatterpoint) {
        const float limit = isStyleAbility(spellId) ? sw5e::kStyleMarkRangeMeters : sw5e::kForce2ShortRangeMeters;
        const float maxCastDist = std::max(0.5f, limit - 0.5f);
        return spellRange > 0.0f ? std::min(spellRange, maxCastDist) : maxCastDist;
    }
    if (spellId == kRevealShatterpoint) {
        const float maxCastDist = std::max(0.5f, sw5e::kForce2LongRangeMeters - 0.5f);
        return spellRange > 0.0f ? std::min(spellRange, maxCastDist) : maxCastDist;
    }
    if (spellId == kGuardianGuard) {
        return std::max(0.5f, sw5e::kGuardianGuardCastRangeMeters - 0.5f);
    }
    if (spellId == kAlignLayOnHands) {
        return std::max(0.5f, sw5e::kAlignBoonRangeMeters - 0.5f);
    }
    if (spellId == kBeaconOfHope || isDestinyAbility(spellId) || spellId == kAlignRecovery ||
        spellId == kGadgetJumpJet || spellId == kGadgetKoltoDispenser) {
        return 0.0f;
    }
    if (spellId == kGadgetOverload) {
        return std::max(0.5f, sw5e::kGadgetOverloadRadiusMeters - 0.5f);
    }
    if (spellId == kGadgetWireTow) {
        return std::max(0.5f, sw5e::kGadgetWireTowMaxRangeMeters - 0.5f);
    }
    if (spellId == kGadgetTargetLock) {
        return std::max(0.5f, sw5e::kGadgetTargetLockMaxRangeMeters - 0.5f);
    }
    if (spellId == kSpeciesLeonineAgility) {
        return 0.0f;
    }
    if (spellId == kSpeciesAggressive) {
        return sw5e::kGadgetTargetLockMaxRangeMeters;
    }
    if (spellId == kSpeciesInkCloud) {
        return std::max(0.5f, sw5e::kSpeciesInkCloudRangeMeters - 0.5f);
    }
    if (spellId == kSpeciesFearsomeRoar) {
        return std::max(0.5f, sw5e::kSpeciesRangeMeters - 0.5f);
    }
    if (spellId == kSpeciesVenomousClaws) {
        return std::max(0.5f, sw5e::kSpeciesVenomClawsRangeMeters - 0.5f);
    }
    return spellRange;
}

void removeEffectsBySpellId(Object &object, int32_t spellId) {
    removeEffectsBySpellIdFromCreator(object, spellId, 0);
}

void removeEffectsBySpellIdFromCreator(Object &object, int32_t spellId, uint32_t creatorId) {
    if (spellId < 0) {
        return;
    }
    std::vector<EffectId> toRemove;
    const uint32_t targetId = static_cast<uint32_t>(spellId);
    for (const auto &applied : object.effects()) {
        if (applied.spellId != targetId || applied.id == kUnassignedEffectId) {
            continue;
        }
        if (creatorId != 0 && creatorId != kSavedEffectInvalidObjectId) {
            auto bound = applied.boundCreator();
            uint32_t effCreator = bound ? bound->id() : applied.creatorId;
            if (effCreator != 0 && effCreator != kSavedEffectInvalidObjectId && effCreator != creatorId) {
                continue;
            }
        }
        toRemove.push_back(applied.id);
    }
    for (EffectId id : toRemove) {
        object.removeEffectsById(id);
    }
}

int abilityFromName(const std::string &name) {
    std::string key = boost::to_lower_copy(boost::trim_copy(name));
    if (key == "300" || key == "tactical_roll" || key == "roll" || key == "sw_tactical_roll") {
        return kTacticalRoll;
    }
    if (key == "301" || key == "suppressing_fire" || key == "suppress" || key == "sw_suppressing_fire") {
        return kSuppressingFire;
    }
    if (key == "302" || key == "sundering_strike" || key == "sunder" || key == "sw_sundering_strike") {
        return kSunderingStrike;
    }
    if (key == "303" || key == "taunt_rally" || key == "taunt" || key == "rally" || key == "sw_taunt_rally") {
        return kTauntRally;
    }
    if (key == "304" || key == "tutaminis" || key == "sw_tutaminis") {
        return kTutaminis;
    }
    if (key == "305" || key == "force_pull" || key == "pull" || key == "sw_force_pull") {
        return kForcePull;
    }
    if (key == "306" || key == "force_repulse" || key == "repulse" || key == "sw_force_repulse") {
        return kForceRepulse;
    }
    if (key == "307" || key == "force_step" || key == "step" || key == "sw_force_step") {
        return kForceStep;
    }
    if (key == "308" || key == "battle_strike" || key == "sw_battle_strike") {
        return kBattleStrike;
    }
    if (key == "309" || key == "force_lightsabers" || key == "force_blades" || key == "sw_force_lightsabers") {
        return kForceLightsabers;
    }
    if (key == "310" || key == "dark_regenerate" || key == "dark_regen" || key == "sw_dark_regenerate") {
        return kDarkRegenerate;
    }
    if (key == "311" || key == "void_drain" || key == "sw_void_drain") {
        return kVoidDrain;
    }
    if (key == "312" || key == "commanders_strike" || key == "commander" || key == "sw_commanders_strike") {
        return kCommandersStrike;
    }
    if (key == "313" || key == "distracting_blow" || key == "distracting" || key == "sw_distracting_blow") {
        return kDistractingBlow;
    }
    if (key == "314" || key == "trip_attack" || key == "trip" || key == "sw_trip_attack") {
        return kTripAttack;
    }
    if (key == "315" || key == "pushing_attack" || key == "push" || key == "sw_pushing_attack") {
        return kPushingAttack;
    }
    if (key == "316" || key == "menacing_attack" || key == "menacing" || key == "sw_menacing_attack") {
        return kMenacingAttack;
    }
    if (key == "317" || key == "sweeping_attack" || key == "sweeping" || key == "sw_sweeping_attack") {
        return kSweepingAttack;
    }
    if (key == "318" || key == "penetrating_shot" || key == "penetrating" || key == "sw_penetrating_shot") {
        return kPenetratingShot;
    }
    if (key == "319" || key == "riposte" || key == "sw_riposte") {
        return kRiposte;
    }
    if (key == "320" || key == "return_fire" || key == "sw_return_fire") {
        return kReturnFire;
    }
    if (key == "321" || key == "parry" || key == "sw_parry") {
        return kParryManeuver;
    }
    if (key == "322" || key == "inspiring_leader" || key == "inspire" || key == "sw_inspiring_leader") {
        return kInspiringLeader;
    }
    if (key == "323" || key == "galvanizing_presence" || key == "galvanizing" || key == "sw_galvanizing_presence") {
        return kGalvanizingPresence;
    }
    if (key == "324" || key == "duelist_feint" || key == "feint" || key == "sw_duelist_feint") {
        return kDuelistFeint;
    }
    if (key == "325" || key == "defense_mark" || key == "sw_defense_mark") {
        return kDefenseMark;
    }
    if (key == "326" || key == "equilibrium_mark" || key == "sw_equilibrium_mark") {
        return kEquilibriumMark;
    }
    if (key == "327" || key == "rescue" || key == "sw_rescue") {
        return kRescue;
    }
    if (key == "328" || key == "share_life" || key == "sharelife" || key == "sw_share_life") {
        return kShareLife;
    }
    if (key == "329" || key == "sense_shatterpoint" || key == "sw_sense_shatterpoint") {
        return kSenseShatterpoint;
    }
    if (key == "330" || key == "reveal_shatterpoint" || key == "sw_reveal_shatterpoint") {
        return kRevealShatterpoint;
    }
    if (key == "331" || key == "beacon_of_hope" || key == "beacon" || key == "sw_beacon_of_hope") {
        return kBeaconOfHope;
    }
    if (key == "332" || key == "guardian_guard" || key == "guard" || key == "sw_guardian_guard") {
        return kGuardianGuard;
    }
    if (key == "341" || key == "steady_aim" || key == "sw_steady_aim") {
        return kSteadyAim;
    }
    if (key == "342" || key == "channel_force_points" || key == "channel_fp" ||
        key == "channel_force" || key == "sw_channel_force_points") {
        return kChannelForcePoints;
    }
    if (key == "343" || key == "second_wind" || key == "sw_second_wind") {
        return kSecondWind;
    }
    if (key == "344" || key == "call_on_destiny" || key == "destiny" || key == "sw_call_on_destiny") {
        return kCallOnDestiny;
    }
    if (key == "345" || key == "destiny_channel_force" || key == "destiny_fp" ||
        key == "sw_destiny_channel_force") {
        return kDestinyChannelForce;
    }
    if (key == "346" || key == "lay_on_hands" || key == "align_lay_on_hands" ||
        key == "sw_align_lay_on_hands") {
        return kAlignLayOnHands;
    }
    if (key == "347" || key == "recovery" || key == "align_recovery" ||
        key == "sw_align_recovery") {
        return kAlignRecovery;
    }
    if (key == "348" || key == "jump_jet" || key == "gadget_jump_jet") {
        return kGadgetJumpJet;
    }
    if (key == "349" || key == "wire_tow" || key == "gadget_wire_tow") {
        return kGadgetWireTow;
    }
    if (key == "350" || key == "overload" || key == "gadget_overload") {
        return kGadgetOverload;
    }
    if (key == "351" || key == "kolto_dispenser" || key == "gadget_kolto_dispenser") {
        return kGadgetKoltoDispenser;
    }
    if (key == "352" || key == "target_lock" || key == "gadget_target_lock") {
        return kGadgetTargetLock;
    }
    if (key == "358" || key == "leonine_agility" || key == "sw_leonine_agility") {
        return kSpeciesLeonineAgility;
    }
    if (key == "359" || key == "aggressive" || key == "sw_aggressive") {
        return kSpeciesAggressive;
    }
    if (key == "360" || key == "ink_cloud" || key == "sw_ink_cloud") {
        return kSpeciesInkCloud;
    }
    if (key == "361" || key == "fearsome_roar" || key == "sw_fearsome_roar") {
        return kSpeciesFearsomeRoar;
    }
    if (key == "362" || key == "venomous_claws" || key == "sw_venomous_claws") {
        return kSpeciesVenomousClaws;
    }
    return 0;
}

const char *abilityName(int spellId) {
    switch (spellId) {
    case kTacticalRoll:
        return "Tactical Roll";
    case kSuppressingFire:
        return "Suppressing Fire";
    case kSunderingStrike:
        return "Sundering Strike";
    case kTauntRally:
        return "Taunt & Rallying Cry";
    case kTutaminis:
        return "Tutaminis";
    case kForcePull:
        return "Force Pull";
    case kForceRepulse:
        return "Force Repulse";
    case kForceStep:
        return "Force Step";
    case kBattleStrike:
        return "Battle Strike";
    case kForceLightsabers:
        return "Force Lightsabers";
    case kDarkRegenerate:
        return "Dark Regenerate";
    case kVoidDrain:
        return "Void Drain";
    case kCommandersStrike:
        return "Commander's Strike";
    case kDistractingBlow:
        return "Distracting Blow";
    case kTripAttack:
        return "Trip Attack";
    case kPushingAttack:
        return "Pushing Attack";
    case kMenacingAttack:
        return "Menacing Attack";
    case kSweepingAttack:
        return "Sweeping Attack";
    case kPenetratingShot:
        return "Penetrating Shot";
    case kRiposte:
        return "Riposte";
    case kReturnFire:
        return "Return Fire";
    case kParryManeuver:
        return "Parry";
    case kInspiringLeader:
        return "Inspiring Leader";
    case kGalvanizingPresence:
        return "Galvanizing Presence";
    case kDuelistFeint:
        return "Duelist Feint";
    case kDefenseMark:
        return "Defense Mark";
    case kEquilibriumMark:
        return "Equilibrium Mark";
    case kRescue:
        return "Rescue";
    case kShareLife:
        return "Share Life";
    case kSenseShatterpoint:
        return "Sense Shatterpoint";
    case kRevealShatterpoint:
        return "Reveal Shatterpoint";
    case kBeaconOfHope:
        return "Beacon of Hope";
    case kGuardianGuard:
        return "Guardian Guard";
    case kSteadyAim:
        return "Steady Aim";
    case kChannelForcePoints:
        return "Channel for Force Points";
    case kSecondWind:
        return "Second Wind";
    case kCallOnDestiny:
        return "Call on Destiny";
    case kDestinyChannelForce:
        return "Destiny: Channel Force";
    case kAlignLayOnHands:
        return "Lay On Hands";
    case kAlignRecovery:
        return "Recovery";
    case kGadgetJumpJet:
        return "Jump Jet";
    case kGadgetWireTow:
        return "Wire Tow";
    case kGadgetOverload:
        return "Overload";
    case kGadgetKoltoDispenser:
        return "Kolto Dispenser";
    case kGadgetTargetLock:
        return "Target Lock";
    case kSpeciesLeonineAgility:
        return "Leonine Agility";
    case kSpeciesAggressive:
        return "Aggressive";
    case kSpeciesInkCloud:
        return "Ink Cloud";
    case kSpeciesFearsomeRoar:
        return "Fearsome Roar";
    case kSpeciesVenomousClaws:
        return "Venomous Claws";
    default:
        return "Ability";
    }
}

float cooldownSeconds(int spellId) {
    if (isManeuverSpell(spellId)) {
        return sw5e::kRoundSeconds;
    }
    switch (spellId) {
    case kTacticalRoll:
        return 6.0f;
    case kSuppressingFire:
        return 8.0f;
    case kSunderingStrike:
        return 8.0f;
    case kTauntRally:
        return 12.0f;
    case kTutaminis:
        return 14.0f;
    case kForcePull:
        return 8.0f;
    case kForceRepulse:
        return 12.0f;
    case kForceStep:
        return 10.0f;
    case kBattleStrike:
        return 10.0f;
    case kForceLightsabers:
        return 30.0f;
    case kDarkRegenerate:
        return 45.0f;
    case kVoidDrain:
        return 25.0f;
    case kInspiringLeader:
    case kGalvanizingPresence:
    case kDefenseMark:
    case kEquilibriumMark:
    case kRescue:
    case kShareLife:
    case kSenseShatterpoint:
    case kRevealShatterpoint:
    case kBeaconOfHope:
    case kGuardianGuard:
    case kChannelForcePoints:
    case kSecondWind:
    case kCallOnDestiny:
    case kDestinyChannelForce:
    case kAlignLayOnHands:
    case kAlignRecovery:
        return 0.0f;
    case kDuelistFeint:
    case kSteadyAim:
        return sw5e::kRoundSeconds;
    case kGadgetJumpJet:
    case kGadgetOverload:
        return 8.0f;
    case kGadgetWireTow:
        return 10.0f;
    case kGadgetKoltoDispenser:
        return 12.0f;
    case kGadgetTargetLock:
        return 6.0f;
    case kSpeciesAggressive:
        return sw5e::kRoundSeconds;
    case kSpeciesLeonineAgility:
    case kSpeciesInkCloud:
    case kSpeciesFearsomeRoar:
    case kSpeciesVenomousClaws:
        return 0.0f;
    default:
        return 0.0f;
    }
}

bool isTutaminisDamageFlags(int damageFlags) {
    constexpr int kEnergyForceMask =
        static_cast<int>(DamageType::Blaster) |
        static_cast<int>(DamageType::Electrical) |
        static_cast<int>(DamageType::Fire) |
        static_cast<int>(DamageType::Cold) |
        static_cast<int>(DamageType::Ion) |
        static_cast<int>(DamageType::Universal) |
        static_cast<int>(DamageType::LightSide) |
        static_cast<int>(DamageType::DarkSide);
    return (damageFlags & kEnergyForceMask) != 0;
}

std::pair<int, int> computeTutaminisAbsorption(
    int incomingDamage,
    int remainingFpBudget,
    int currentFp,
    int maxFp) {
    if (incomingDamage <= 0) {
        return {0, 0};
    }
    int prevented = std::clamp(
        static_cast<int>(std::lround(static_cast<float>(incomingDamage) * kTutaminisAbsorbFraction)),
        1,
        incomingDamage);
    int headroom = std::max(0, maxFp - currentFp);
    int rawRefund = static_cast<int>(std::lround(static_cast<float>(prevented) * kTutaminisFpReturnFraction));
    int fpRestored = std::min({rawRefund, std::max(0, remainingFpBudget), headroom});
    return {prevented, std::max(0, fpRestored)};
}

float computeBossTauntDuration(bool isBoss, int recentBossTauntCount) {
    if (!isBoss) {
        return 6.0f;
    }
    if (recentBossTauntCount <= 0) {
        return 4.0f;
    }
    if (recentBossTauntCount == 1) {
        return 2.0f;
    }
    return 0.0f;
}

std::vector<int> abilitiesDue(const CreatureAttributes &attributes, int goodEvil) {
    std::vector<int> due;
    int aggLevel = attributes.getAggregateLevel();
    if (aggLevel <= 0) {
        return due;
    }

    due.push_back(kTacticalRoll);

    bool martial = false;
    bool sunderCapable = false;
    bool commander = false;
    int forceLevel = 0;

    for (const auto &[clazz, level] : attributes.classLevels()) {
        if (!clazz || level <= 0) {
            continue;
        }
        ClassType ct = clazz->type();
        if (clazz->forcePointsPerLevel() > 0) {
            forceLevel += level;
        }
        if (ct == ClassType::Soldier || ct == ClassType::Commando || ct == ClassType::Scout || ct == ClassType::Scoundrel) {
            martial = true;
            sunderCapable = true;
            commander = true;
        }
        if (ct == ClassType::JediGuardian || ct == ClassType::JediWeaponMaster || ct == ClassType::SithMarauder) {
            sunderCapable = true;
            commander = true;
        }
        if (ct == ClassType::JediSentinel || ct == ClassType::JediWatchman || ct == ClassType::TechSpecialist) {
            commander = true;
        }
    }

    if (martial && aggLevel >= 2) {
        due.push_back(kSuppressingFire);
    }
    if (sunderCapable && aggLevel >= 3) {
        due.push_back(kSunderingStrike);
    }
    if (commander && aggLevel >= (martial ? 4 : 6)) {
        due.push_back(kTauntRally);
    }

    bool forceCapable = forceLevel > 0 || attributes.hasFeat(FeatType::ForceSensitive);
    if (forceCapable) {
        int effectiveForce = std::max(forceLevel, aggLevel);
        if (effectiveForce >= 4) {
            due.push_back(kForcePull);
        }
        if (effectiveForce >= 5) {
            due.push_back(kBattleStrike);
        }
        if (effectiveForce >= 6) {
            due.push_back(kTutaminis);
        }
        if (effectiveForce >= 8) {
            due.push_back(kForceStep);
        }
        if (effectiveForce >= 10) {
            due.push_back(kForceRepulse);
        }
        if (aggLevel >= 30) {
            due.push_back(kForceLightsabers);
        }
        if (aggLevel >= 38 && goodEvil <= 40) {
            due.push_back(kDarkRegenerate);
        }
        if (aggLevel >= 45) {
            due.push_back(kVoidDrain);
        }
    }

    for (int f = kFirstManeuverFeat; f <= kLastManeuverFeat; ++f) {
        if (attributes.hasFeat(static_cast<FeatType>(f))) {
            int sid = maneuverSpellForFeat(static_cast<FeatType>(f));
            if (sid > 0) {
                due.push_back(sid);
            }
        }
    }
    if (attributes.hasFeat(static_cast<FeatType>(kFeatInspiringLeader))) {
        due.push_back(kInspiringLeader);
    }
    if (attributes.hasFeat(static_cast<FeatType>(kFeatGalvanizingPresence))) {
        due.push_back(kGalvanizingPresence);
    }
    if (attributes.hasFeat(static_cast<FeatType>(kFeatStyleDuelist))) {
        due.push_back(kDuelistFeint);
    }
    if (attributes.hasFeat(static_cast<FeatType>(kFeatStyleDefense))) {
        due.push_back(kDefenseMark);
    }
    if (attributes.hasFeat(static_cast<FeatType>(kFeatStyleEquilibrium))) {
        due.push_back(kEquilibriumMark);
    }
    if (attributes.hasFeat(static_cast<FeatType>(kFeatAuraProtection))) {
        due.push_back(kGuardianGuard);
    }
    if (attributes.getClassLevel(ClassType::Scoundrel) >= sw5e::kCombat6SteadyAimMinLevel) {
        due.push_back(kSteadyAim);
    }
    if (guardianLineLevel(attributes) >= sw5e::kCombat6ChannelForceMinLevel) {
        due.push_back(kChannelForcePoints);
    }
    if (attributes.getClassLevel(ClassType::Scout) >= sw5e::kCombat6SecondWindMinLevel) {
        due.push_back(kSecondWind);
    }
    for (auto opt : empower::knownOptions(attributes)) {
        due.push_back(empower::spellForOption(opt));
    }

    return due;
}

std::vector<int> speciesAbilitiesDue(std::string_view speciesId) {
    std::vector<int> due;
    const auto *traits = speciesTraits(speciesId);
    if (!traits) {
        return due;
    }
    if (traits->hasLeonineAgility) {
        due.push_back(kSpeciesLeonineAgility);
    }
    if (traits->hasAggressive) {
        due.push_back(kSpeciesAggressive);
    }
    if (traits->hasInkCloud) {
        due.push_back(kSpeciesInkCloud);
    }
    if (traits->hasFearsomeRoar) {
        due.push_back(kSpeciesFearsomeRoar);
    }
    if (traits->hasVenomousClaws) {
        due.push_back(kSpeciesVenomousClaws);
    }
    return due;
}

bool isBossLike(const Creature &creature) {
    if (creature.faction() == Faction::Player) {
        return false;
    }
    auto prof = creature.tacticalAIProfile();
    if (prof == tactical::TacticalAIProfile::ForceBoss || prof == tactical::TacticalAIProfile::RaidBoss) {
        return true;
    }
    return creature.maxHitPoints() >= 1000 || creature.attributes().getAggregateLevel() >= 25;
}

std::string resolveForceBladeModelName(const Creature &creature) {
    auto isSaberModel = [](const std::string &name) {
        if (name.empty()) {
            return false;
        }
        return boost::to_lower_copy(name).find("sbr") != std::string::npos;
    };
    std::string right = creature.weaponModelName(InventorySlots::rightWeapon);
    if (isSaberModel(right)) {
        return right;
    }
    std::string left = creature.weaponModelName(InventorySlots::leftWeapon);
    if (isSaberModel(left)) {
        return left;
    }
    return "w_lghtsbr_001";
}

AbilityExecResult executeCustomAbility(
    Game &game,
    Creature &caster,
    const std::shared_ptr<Object> &target,
    const Spell &spell,
    bool cheat,
    const EmpowerCastContext *empowerCtx) {
    const int spellId = static_cast<int>(spell.type);
    if (!isCustomAbility(spellId) || caster.isDead()) {
        return {false, "unavailable"};
    }
    if ((isForce2Spell(spellId) || isGadgetSpell(spellId) || isSpeciesAbility(spellId)) &&
        caster.isDebilitated()) {
        return {false, "unavailable"};
    }
    if (isGadgetSpell(spellId) && !cheat && caster.isTechImpairedSpecies()) {
        game.floatingText().addMessage(caster, "Tech-Impaired");
        return {false, "tech-impaired"};
    }
    if ((isForceAbility(spellId) || isAlignmentBoonAbility(spellId) || spellId == kDestinyChannelForce) &&
        !cheat && caster.isForceInsensitiveSpecies()) {
        game.floatingText().addMessage(caster, "Force-Insensitive");
        return {false, "force-insensitive"};
    }
    if (isSpeciesAbility(spellId) && !game.speciesTraitsEnabled()) {
        return {false, "unavailable"};
    }
    if (!cheat && isForce2Spell(spellId) && !caster.attributes().hasSpell(spell.type)) {
        game.floatingText().addMessage(caster, "Power Not Learned");
        return {false, "not_learned"};
    }

    if (caster.abilityCooldownRemaining(spellId) > 0.0f) {
        game.floatingText().addMessage(caster, "Cooldown active");
        info(str(boost::format("Wave2 custom ability %d rejected: cooldown (%.2fs remaining) for '%s'") % spellId % caster.abilityCooldownRemaining(spellId) % caster.name()));
        return {false, "cooldown"};
    }

    uint8_t appliedMask = (!cheat && empowerCtx) ? empowerCtx->appliedMask : 0u;
    const float rangeScale = (appliedMask & empower::bit(empower::Option::Distant)) != 0 ? 2.0f : 1.0f;
    const float extendedScale = (appliedMask & empower::bit(empower::Option::Extended)) != 0 ? 2.0f : 1.0f;
    const bool lingering = (appliedMask & empower::bit(empower::Option::Lingering)) != 0;
    const bool refocused = (appliedMask & empower::bit(empower::Option::Refocused)) != 0;
    std::shared_ptr<Object> twinnedObj =
        (appliedMask & empower::bit(empower::Option::Twinned)) != 0 && empowerCtx
            ? empowerCtx->twinnedTarget
            : nullptr;

    int level = std::max(1, caster.attributes().getAggregateLevel());
    if (!cheat) {
        if (spellId == kForceLightsabers && level < 30) {
            game.floatingText().addMessage(caster, "Requires Level 30");
            info(str(boost::format("Wave2 custom ability %d rejected: level_req (level=%d) for '%s'") % spellId % level % caster.name()));
            return {false, "level_req"};
        }
        if (spellId == kDarkRegenerate && (level < 38 || caster.goodEvil() > 40)) {
            game.floatingText().addMessage(caster, "Requires Dark Side & Lv 38");
            info(str(boost::format("Wave2 custom ability %d rejected: alignment_or_level_req (level=%d goodEvil=%d) for '%s'") % spellId % level % caster.goodEvil() % caster.name()));
            return {false, "alignment_or_level_req"};
        }
        if (spellId == kVoidDrain && level < 45) {
            game.floatingText().addMessage(caster, "Requires Level 45");
            info(str(boost::format("Wave2 custom ability %d rejected: level_req (level=%d) for '%s'") % spellId % level % caster.name()));
            return {false, "level_req"};
        }
        const bool hasCustomTwinnedValidation =
            spellId == kForcePull || spellId == kRescue || spellId == kShareLife ||
            spellId == kSenseShatterpoint || spellId == kRevealShatterpoint;
        const uint8_t earlyAffordMask =
            hasCustomTwinnedValidation
                ? static_cast<uint8_t>(appliedMask & ~empower::bit(empower::Option::Twinned))
                : appliedMask;
        if ((spell.forcePoints > 0 || earlyAffordMask != 0) && !caster.canAffordForcePowerForMask(spell, earlyAffordMask)) {
            game.floatingText().addMessage(caster, "Insufficient Force");
            info(str(boost::format("Wave2 custom ability %d rejected: insufficient_fp (fp=%d cost=%d) for '%s'") % spellId % caster.currentForce() % caster.forcePowerCostForMask(spell, earlyAffordMask) % caster.name()));
            return {false, "insufficient_fp"};
        }
    }

    auto module = game.module();
    auto area = module ? module->area() : nullptr;
    if (!area) {
        return {false, "no_area"};
    }

    auto casterPtr = game.getObjectById(caster.id());
    const int activeForm = caster.activeForm();
    const float dmgMult = forms::forcePowerDamageMultiplier(activeForm);
    const float buffMult = forms::forceBuffDurationMultiplier(activeForm);
    uint32_t castSerial = empowerCtx ? empowerCtx->castSerial : 0u;

    auto stripTwinned = [&]() {
        twinnedObj.reset();
        appliedMask &= ~empower::bit(empower::Option::Twinned);
    };

    auto canAffordFinalCost = [&]() -> bool {
        if (!cheat && (spell.forcePoints > 0 || appliedMask != 0) && !caster.canAffordForcePowerForMask(spell, appliedMask)) {
            game.floatingText().addMessage(caster, "Insufficient Force");
            info(str(boost::format("Wave2 custom ability %d rejected: insufficient_fp (fp=%d cost=%d) for '%s'") % spellId % caster.currentForce() % caster.forcePowerCostForMask(spell, appliedMask) % caster.name()));
            return false;
        }
        return true;
    };

    auto spendCostAndStartCooldown = [&](uint32_t resolvedPrimaryId = 0) {
        if (!cheat && (spell.forcePoints > 0 || appliedMask != 0)) {
            caster.recordSpellForcePointCostForMask(spell, appliedMask);
            caster.spendForcePointsForMask(spell, appliedMask);
            if (appliedMask != 0) {
                caster.disarmEmpowerMask(appliedMask);
                if (castSerial == 0) {
                    const uint32_t primaryId = resolvedPrimaryId != 0 ? resolvedPrimaryId : (target ? target->id() : 0u);
                    castSerial = caster.beginEmpowerCast(spellId, appliedMask, primaryId);
                }
            }
        }
        caster.startAbilityCooldown(spellId, cooldownSeconds(spellId));
    };

    auto pickTwinnedCustomTarget = [&](const Creature &primary, auto &&predicate) -> std::shared_ptr<Creature> {
        if ((appliedMask & empower::bit(empower::Option::Twinned)) == 0) {
            return nullptr;
        }
        if (twinnedObj) {
            auto cand = std::dynamic_pointer_cast<Creature>(twinnedObj);
            if (cand && isTwinnedCustomCandidateBase(*area, game, caster, primary, *cand) && predicate(*cand)) {
                return cand;
            }
            return nullptr;
        }
        std::shared_ptr<Creature> best;
        float bestDist = std::numeric_limits<float>::infinity();
        for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
            auto cand = std::dynamic_pointer_cast<Creature>(obj);
            if (!cand || !isTwinnedCustomCandidateBase(*area, game, caster, primary, *cand) || !predicate(*cand)) {
                continue;
            }
            const float dist = glm::distance(caster.position(), cand->position());
            if (dist < bestDist || (dist == bestDist && (!best || cand->id() < best->id()))) {
                bestDist = dist;
                best = std::move(cand);
            }
        }
        return best;
    };

    const int martialLevel = caster.superiorityMartialLevel();
    if (isManeuverSpell(spellId)) {
        const auto *supPool = caster.chargePool(sw5e::kSuperiorityPoolId);
        if (sw5e::superiorityDieCount(martialLevel) <= 0 || !supPool || supPool->current < 1) {
            game.floatingText().addMessage(caster, "No Superiority Dice");
            return {false, "no_superiority_dice"};
        }
    }

    switch (spellId) {
    case kTacticalRoll: {
        if (caster.isSteadyAimRooted()) {
            game.floatingText().addMessage(caster, "Steady Aim Active");
            return {false, "steady_aim_rooted"};
        }
        glm::vec2 dirXY {0.0f};
        if (target && target.get() != &caster) {
            glm::vec2 away(caster.position().x - target->position().x, caster.position().y - target->position().y);
            if (glm::length(away) > 1e-3f) {
                dirXY = away;
            }
        }
        if (glm::length(dirXY) <= 1e-3f) {
            float facing = caster.getFacing();
            dirXY = glm::vec2(-std::sin(facing), std::cos(facing));
        }
        WalkStepResult step = stepWalkmeshPath(*area, caster, caster.position(), dirXY, 3.5f);
        if (step.moved < 0.75f) {
            game.floatingText().addMessage(caster, "Path blocked");
            return {false, step.blockedByDoor ? "blocked_by_door" : "blocked_path"};
        }
        spendCostAndStartCooldown();
        caster.setPosition(step.pos);
        area->snapObjectToWalkmeshSafe(caster, 0.40f, 2.0f);
        caster.recordVoluntaryMovement();
        removeEffectsBySpellId(caster, spellId);
        applyTaggedTempEffect(
            caster,
            casterPtr,
            spellId,
            std::make_shared<SavingThrowIncreaseEffect>(kReflexSavingThrow, 4, SavingThrowType::All),
            2.5f);
        applyTaggedTempEffect(
            caster,
            casterPtr,
            spellId,
            std::make_shared<ACIncreaseEffect>(2, ACBonus::Dodge, kAllDamageTypeFlags),
            2.5f);
        addCombatFlashRing(game, "wave2_roll_" + std::to_string(caster.id()), step.pos, 1.3f, glm::vec3(0.45f, 0.85f, 1.0f), 0.35f);
        game.floatingText().addMessage(caster, "TACTICAL ROLL");
        emitHostLog(game, &caster, nullptr, "Combat: " + caster.name() + " executes Tactical Roll (+4 Reflex, +2 Defense)");
        return {true, "ok"};
    }

    case kSuppressingFire: {
        auto tgtCreature = target ? std::dynamic_pointer_cast<Creature>(target) : nullptr;
        if (!tgtCreature || tgtCreature->isDead() || !isEnemyBetween(game, caster, *tgtCreature)) {
            return {false, "invalid_target"};
        }
        glm::vec2 toTarget(tgtCreature->position().x - caster.position().x, tgtCreature->position().y - caster.position().y);
        float targetDist = glm::length(toTarget);
        if (targetDist > 26.0f) {
            return {false, "out_of_range"};
        }
        glm::vec2 fwd = targetDist > 1e-4f ? (toTarget / targetDist) : glm::vec2(-std::sin(caster.getFacing()), std::cos(caster.getFacing()));
        spendCostAndStartCooldown();

        int hits = 0;
        const int baseDamage = randomInt(6, 12) + level / 2;
        const auto areaCreatures = area->getObjectsByType(ObjectType::Creature);
        for (const auto &obj : areaCreatures) {
            auto foe = std::static_pointer_cast<Creature>(obj);
            if (!foe || foe->isDead() || !isEnemyBetween(game, caster, *foe)) {
                continue;
            }
            glm::vec2 delta(foe->position().x - caster.position().x, foe->position().y - caster.position().y);
            float dist = glm::length(delta);
            if (dist > 16.0f) {
                continue;
            }
            if (foe.get() != tgtCreature.get() && dist > 1e-3f) {
                float cosAngle = glm::dot(delta / dist, fwd);
                if (cosAngle < 0.86f) { // ~30 deg half-angle cone
                    continue;
                }
            }
            auto dmg = std::make_shared<DamageEffect>(baseDamage, DamageType::Blaster, DamagePower::Normal);
            dmg->setSaveFacingCreator(casterPtr);
            foe->applyEffect(dmg, DurationType::Instant);
            removeEffectsBySpellId(*foe, spellId);
            // COND-1: one slowed level (-50% at base speed), adding to other sources.
            if (!foe->plotFlag()) {
                applyTaggedTempEffect(*foe, casterPtr, spellId, std::make_shared<MovementSpeedDecreaseEffect>(0, 1), 6.0f);
            }
            applyTaggedTempEffect(*foe, casterPtr, spellId, std::make_shared<AttackDecreaseEffect>(3, AttackBonus::Misc), 6.0f);
            if (auto *coop = game.coop(); coop && coop->isHost()) {
                coop->onProjectileFired(caster, *foe, false, false);
            }
            if (auto model = std::dynamic_pointer_cast<scene::ModelSceneNode>(foe->sceneNode())) {
                model->triggerHitRecoil(caster.position(), 0.7f);
            }
            game.floatingText().addMessage(*foe, "SUPPRESSED!");
            ++hits;
            if (hits >= 4) {
                break;
            }
        }
        emitHostLog(game, &caster, tgtCreature.get(),
                    "Combat: " + caster.name() + " fires Suppressing Volley across " + std::to_string(hits) + " target(s)");
        return {true, "ok"};
    }

    case kSunderingStrike: {
        auto tgtCreature = target ? std::dynamic_pointer_cast<Creature>(target) : nullptr;
        if (!tgtCreature || tgtCreature->isDead() || !isEnemyBetween(game, caster, *tgtCreature)) {
            return {false, "invalid_target"};
        }
        if (glm::distance(caster.position(), tgtCreature->position()) > 4.2f) {
            return {false, "out_of_range"};
        }
        spendCostAndStartCooldown();
        int strMod = caster.getEffectiveAbilityModifier(Ability::Strength);
        int damageAmt = std::max(4, randomInt(8, 16) + std::max(0, strMod) + level / 2);
        auto dmg = std::make_shared<DamageEffect>(damageAmt, DamageType::Slashing, DamagePower::Normal);
        dmg->setSaveFacingCreator(casterPtr);
        tgtCreature->applyEffect(dmg, DurationType::Instant);
        tgtCreature->applySunder(8.0f, kMaxSunderPenalty);
        if (auto model = std::dynamic_pointer_cast<scene::ModelSceneNode>(tgtCreature->sceneNode())) {
            model->triggerHitRecoil(caster.position(), 1.0f);
        }
        hitvisuals::presentOn(game, game.services(), hitvisuals::kSparksMelee, *tgtCreature);
        game.floatingText().addMessage(*tgtCreature, "SUNDERED (-4 DEF)");
        emitHostLog(game, &caster, tgtCreature.get(),
                    "Combat: " + caster.name() + " Sundering Strike hits " + tgtCreature->name() + " for " +
                        std::to_string(damageAmt) + " dmg (-4 Defense for 8s)");
        return {true, "ok"};
    }

    case kTauntRally: {
        spendCostAndStartCooldown();
        int tauntedCount = 0;
        int ralliedCount = 0;
        const int tempHp = std::clamp(12 + level * 2, 12, 80);

        const auto areaCreatures = area->getObjectsByType(ObjectType::Creature);
        for (const auto &obj : areaCreatures) {
            auto creature = std::static_pointer_cast<Creature>(obj);
            if (!creature || creature->isDead()) {
                continue;
            }
            if (glm::distance(caster.position(), creature->position()) > 10.0f) {
                continue;
            }
            if (isEnemyBetween(game, caster, *creature)) {
                bool boss = isBossLike(*creature);
                float appliedDur = creature->applyTaunt(caster.id(), 6.0f, boss);
                if (appliedDur > 0.0f) {
                    ++tauntedCount;
                    if (!boss && !creature->isDebilitated()) {
                        creature->clearAllActions();
                        creature->addAction(game.newAction<AttackObjectAction>(casterPtr));
                    }
                    game.floatingText().addMessage(*creature, boss ? "TAUNTED (BOSS DR)" : "TAUNTED!");
                } else if (boss) {
                    game.floatingText().addMessage(*creature, "TAUNT IMMUNE");
                }
            } else if (isAllyBetween(game, caster, *creature)) {
                removeNonTempHpEffectsBySpellId(*creature, spellId);
                applyTaggedTempEffect(*creature, casterPtr, spellId, std::make_shared<TemporaryHitPointsEffect>(tempHp), 10.0f);
                applyTaggedTempEffect(
                    *creature,
                    casterPtr,
                    spellId,
                    std::make_shared<SavingThrowIncreaseEffect>(kAllSavingThrows, 2, SavingThrowType::All),
                    10.0f);
                ++ralliedCount;
            }
        }
        addCombatFlashRing(game, "wave2_rally_" + std::to_string(caster.id()), caster.position(), 3.8f, glm::vec3(1.0f, 0.80f, 0.22f), 0.45f);
        game.floatingText().addMessage(caster, "RALLYING CRY!");
        emitHostLog(game, &caster, nullptr,
                    "Combat: " + caster.name() + " Taunts " + std::to_string(tauntedCount) +
                        " foe(s) and rallies " + std::to_string(ralliedCount) + " ally/allies (+" +
                        std::to_string(tempHp) + " Temp HP)");
        return {true, "ok"};
    }

    case kTutaminis: {
        spendCostAndStartCooldown();
        float duration = 4.0f * buffMult;
        int fpBudget = std::max(20, caster.maxForcePoints());
        caster.activateTutaminis(duration, fpBudget);
        addCombatFlashRing(game, "wave2_tutaminis_" + std::to_string(caster.id()), caster.position(), 1.6f, glm::vec3(0.20f, 0.90f, 1.0f), 0.45f);
        game.floatingText().addMessage(caster, "TUTAMINIS");
        emitHostLog(game, &caster, nullptr,
                    "Combat: " + caster.name() + " channels Tutaminis (65% Energy/Force absorb for " +
                        std::to_string(static_cast<int>(std::lround(duration))) + "s)");
        return {true, "ok"};
    }

    case kForcePull: {
        auto tgtCreature = target ? std::dynamic_pointer_cast<Creature>(target) : nullptr;
        if (!tgtCreature || tgtCreature->isDead() || !isEnemyBetween(game, caster, *tgtCreature)) {
            return {false, "invalid_target"};
        }
        float dist = glm::distance(caster.position(), tgtCreature->position());
        if (dist > 18.0f * rangeScale) {
            return {false, "out_of_range"};
        }
        if (!area->walkablePointAt(tgtCreature->position())) {
            game.floatingText().addMessage(caster, "Invalid target path");
            return {false, "off_walkmesh"};
        }
        if (closedDoorBlocksSegment(*area, caster.position(), tgtCreature->position())) {
            game.floatingText().addMessage(caster, "Blocked by door");
            return {false, "blocked_by_door"};
        }
        std::shared_ptr<Creature> twinFoe = pickTwinnedCustomTarget(*tgtCreature, [&](const Creature &cand) {
            return isTwinnedHostileCandidate(game, caster, cand) &&
                   glm::distance(caster.position(), cand.position()) <= 18.0f * rangeScale &&
                   area->walkablePointAt(cand.position()) &&
                   !closedDoorBlocksSegment(*area, caster.position(), cand.position());
        });
        if (!twinFoe) {
            stripTwinned();
        }
        if (!canAffordFinalCost()) {
            return {false, "insufficient_fp"};
        }
        spendCostAndStartCooldown(tgtCreature->id());
        auto applyForcePullTo = [&](Creature &foe, const std::shared_ptr<Object> &casterObj) {
            int dmgAmt = std::max(6, static_cast<int>(std::lround((10.0f + static_cast<float>(level)) * dmgMult)));
            auto dmg = std::make_shared<DamageEffect>(dmgAmt, DamageType::Universal, DamagePower::Normal);
            dmg->setSaveFacingCreator(casterObj);
            dmg->setSaveFacingSpellId(spellId);
            foe.applyEffect(dmg, DurationType::Instant);

            bool boss = isBossLike(foe);
            if (boss) {
                foe.applyTaunt(caster.id(), computeBossTauntDuration(true, 0), true);
                if (auto model = std::dynamic_pointer_cast<scene::ModelSceneNode>(foe.sceneNode())) {
                    model->triggerHitRecoil(caster.position(), 0.9f);
                }
                game.floatingText().addMessage(foe, "BOSS RESISTED PULL");
                emitHostLog(game, &caster, &foe,
                            "Combat: " + caster.name() + " Force Pull strikes boss " + foe.name() +
                                " for " + std::to_string(dmgAmt) + " dmg (relocation resisted)");
            } else {
                glm::vec2 pullDir(caster.position().x - foe.position().x, caster.position().y - foe.position().y);
                float pullDist = std::max(0.0f, glm::length(pullDir) - 1.85f);
                if (pullDist > 0.25f) {
                    WalkStepResult step = stepWalkmeshPath(*area, foe, foe.position(), pullDir, pullDist);
                    foe.clearAllActions();
                    foe.setPosition(step.pos);
                    area->snapObjectToWalkmeshSafe(foe, 0.40f, 2.0f);
                }
                if (auto model = std::dynamic_pointer_cast<scene::ModelSceneNode>(foe.sceneNode())) {
                    model->triggerHitRecoil(caster.position(), 1.0f);
                }
                game.floatingText().addMessage(foe, "FORCE PULL!");
                emitHostLog(game, &caster, &foe,
                            "Combat: " + caster.name() + " Force Pulls " + foe.name() +
                                " into melee (" + std::to_string(dmgAmt) + " dmg)");
            }
        };
        applyForcePullTo(*tgtCreature, casterPtr);
        if (twinFoe && !twinFoe->isDead()) {
            applyForcePullTo(*twinFoe, casterPtr);
            game.floatingText().addMessage(*twinFoe, "TWINNED!");
        }
        return {true, "ok"};
    }

    case kForceRepulse: {
        spendCostAndStartCooldown();
        constexpr float kRepulseRadius = 6.5f;
        int hitCount = 0;
        int dmgAmt = std::max(10, static_cast<int>(std::lround((static_cast<float>(randomInt(12, 24)) + static_cast<float>(level) * 1.5f) * dmgMult)));

        const auto areaCreatures = area->getObjectsByType(ObjectType::Creature);
        for (const auto &obj : areaCreatures) {
            auto foe = std::static_pointer_cast<Creature>(obj);
            if (!foe || foe->isDead() || !isEnemyBetween(game, caster, *foe)) {
                continue;
            }
            if (glm::distance(caster.position(), foe->position()) > kRepulseRadius) {
                continue;
            }
            auto dmg = std::make_shared<DamageEffect>(dmgAmt, DamageType::Universal, DamagePower::Normal);
            dmg->setSaveFacingCreator(casterPtr);
            dmg->setSaveFacingSpellId(spellId);
            foe->applyEffect(dmg, DurationType::Instant);
            if (!isBossLike(*foe) && !foe->isDead()) {
                glm::vec2 away(foe->position().x - caster.position().x, foe->position().y - caster.position().y);
                if (glm::length(away) <= 1e-3f) {
                    away = glm::vec2(1.0f, 0.0f);
                }
                foe->startKnockback(glm::normalize(away), 5.5f, false);
            } else if (auto model = std::dynamic_pointer_cast<scene::ModelSceneNode>(foe->sceneNode())) {
                model->triggerHitRecoil(caster.position(), 1.0f);
            }
            ++hitCount;
        }
        addCombatFlashRing(game, "wave2_repulse_" + std::to_string(caster.id()), caster.position(), kRepulseRadius, glm::vec3(0.75f, 0.35f, 1.0f), 0.50f);
        game.floatingText().addMessage(caster, "FORCE REPULSE!");
        emitHostLog(game, &caster, nullptr,
                    "Combat: " + caster.name() + " unleashes Force Repulse (" + std::to_string(hitCount) +
                        " target(s), " + std::to_string(dmgAmt) + " dmg)");
        return {true, "ok"};
    }

    case kForceStep: {
        if (caster.isSteadyAimRooted()) {
            game.floatingText().addMessage(caster, "Steady Aim Active");
            return {false, "steady_aim_rooted"};
        }
        glm::vec2 dirXY {0.0f};
        const float dashCap = 7.0f * rangeScale;
        float maxDash = dashCap;
        if (target && target.get() != &caster) {
            if (!area->walkablePointAt(target->position())) {
                game.floatingText().addMessage(caster, "Invalid target path");
                return {false, "off_walkmesh"};
            }
            glm::vec2 toward(target->position().x - caster.position().x, target->position().y - caster.position().y);
            float dist = glm::length(toward);
            if (dist > 0.1f) {
                dirXY = toward;
                maxDash = std::min(dashCap, std::max(0.0f, dist - 1.35f));
                if (closedDoorBlocksSegment(*area, caster.position(), caster.position() + glm::vec3((toward / dist).x * std::min(dist, dashCap), (toward / dist).y * std::min(dist, dashCap), 0.0f))) {
                    game.floatingText().addMessage(caster, "Blocked by door");
                    return {false, "blocked_by_door"};
                }
            }
        }
        if (glm::length(dirXY) <= 1e-3f) {
            float facing = caster.getFacing();
            dirXY = glm::vec2(-std::sin(facing), std::cos(facing));
        }
        WalkStepResult step = stepWalkmeshPath(*area, caster, caster.position(), dirXY, maxDash);
        if (step.blockedByDoor || step.moved < 1.0f) {
            game.floatingText().addMessage(caster, step.blockedByDoor ? "Blocked by door" : "Path blocked");
            return {false, step.blockedByDoor ? "blocked_by_door" : "blocked_path"};
        }
        spendCostAndStartCooldown();
        addCombatFlashRing(game, "wave2_step_from_" + std::to_string(caster.id()), caster.position(), 1.1f, glm::vec3(0.30f, 0.85f, 1.0f), 0.35f);
        caster.setPosition(step.pos);
        area->snapObjectToWalkmeshSafe(caster, 0.40f, 2.0f);
        caster.recordVoluntaryMovement();
        addCombatFlashRing(game, "wave2_step_to_" + std::to_string(caster.id()), step.pos, 1.3f, glm::vec3(0.30f, 0.85f, 1.0f), 0.35f);
        game.floatingText().addMessage(caster, "FORCE STEP!");
        emitHostLog(game, &caster, target.get(), "Combat: " + caster.name() + " Force Steps " + std::to_string(static_cast<int>(std::lround(step.moved))) + "m");
        return {true, "ok"};
    }

    case kBattleStrike: {
        spendCostAndStartCooldown();
        float duration = 8.0f * buffMult;
        int dmgBonus = std::clamp(4 + level / 4, 4, 16);
        removeEffectsBySpellId(caster, spellId);
        applyTaggedTempEffect(caster, casterPtr, spellId, std::make_shared<AttackIncreaseEffect>(3, AttackBonus::Misc), duration);
        applyTaggedTempEffect(caster, casterPtr, spellId, std::make_shared<DamageIncreaseEffect>(dmgBonus, DamageType::Blaster), duration);
        addCombatFlashRing(game, "wave2_battlestrike_" + std::to_string(caster.id()), caster.position(), 1.5f, glm::vec3(1.0f, 0.55f, 0.15f), 0.40f);
        game.floatingText().addMessage(caster, "BATTLE STRIKE!");
        emitHostLog(game, &caster, nullptr,
                    "Combat: " + caster.name() + " activates Battle Strike (+3 Attack, +" + std::to_string(dmgBonus) + " Blaster dmg)");
        return {true, "ok"};
    }

    case kForceLightsabers: {
        spendCostAndStartCooldown();
        float duration = 12.0f * buffMult;
        caster.activateForceBlades(kMaxForceBlades, duration);
        game.floatingText().addMessage(caster, "FORCE LIGHTSABERS");
        emitHostLog(game, &caster, nullptr,
                    "Combat: " + caster.name() + " summons " + std::to_string(kMaxForceBlades) + " orbiting Force Lightsabers");
        return {true, "ok"};
    }

    case kDarkRegenerate: {
        spendCostAndStartCooldown();
        float duration = 10.0f * buffMult;
        caster.activateDarkRegenerate(duration);
        addCombatFlashRing(game, "wave2_darkregen_" + std::to_string(caster.id()), caster.position(), 1.7f, glm::vec3(0.95f, 0.12f, 0.15f), 0.50f);
        game.floatingText().addMessage(caster, "DARK REGENERATE");
        emitHostLog(game, &caster, nullptr,
                    "Combat: " + caster.name() + " binds Undying Rage (Dark Regenerate)");
        return {true, "ok"};
    }

    case kVoidDrain: {
        spendCostAndStartCooldown();
        constexpr float kDrainRadius = 10.0f;
        int drainedTargets = 0;
        int totalHpDrained = 0;
        int totalFpDrained = 0;
        const int hpPerTarget = std::max(18, static_cast<int>(std::lround((24.0f + static_cast<float>(level) * 2.0f) * dmgMult)));
        const int fpDrainCap = 15 + level;

        const auto areaCreatures = area->getObjectsByType(ObjectType::Creature);
        for (const auto &obj : areaCreatures) {
            auto foe = std::static_pointer_cast<Creature>(obj);
            if (!foe || foe->isDead() || !isEnemyBetween(game, caster, *foe)) {
                continue;
            }
            if (glm::distance(caster.position(), foe->position()) > kDrainRadius) {
                continue;
            }
            if (closedDoorBlocksSegment(*area, caster.position(), foe->position())) {
                continue;
            }
            int beforeHp = std::max(0, foe->currentHitPoints());
            auto dmg = std::make_shared<DamageEffect>(hpPerTarget, DamageType::Universal, DamagePower::Normal);
            dmg->setSaveFacingCreator(casterPtr);
            dmg->setSaveFacingSpellId(spellId);
            foe->applyEffect(dmg, DurationType::Instant);
            int actualHp = std::max(1, beforeHp - std::max(0, foe->currentHitPoints()));
            totalHpDrained += actualHp;

            int fpAvailable = std::max(0, foe->currentForce());
            int fpTaken = std::min(fpAvailable, fpDrainCap);
            if (fpTaken > 0) {
                auto fpDmg = std::make_shared<DamageForcePointsEffect>(fpTaken);
                fpDmg->setSaveFacingCreator(casterPtr);
                foe->applyEffect(fpDmg, DurationType::Instant);
                totalFpDrained += fpTaken;
            }
            game.floatingText().addMessage(*foe, "VOID DRAIN");
            ++drainedTargets;
            if (drainedTargets >= 3) {
                break;
            }
        }
        int healHp = std::max(0, totalHpDrained / 2);
        if (healHp > 0 && !caster.isDead()) {
            auto heal = std::make_shared<HealEffect>(healHp);
            heal->setSaveFacingCreator(casterPtr);
            caster.applyEffect(std::move(heal), DurationType::Instant);
        }
        if (totalFpDrained > 0 && !caster.isDead()) {
            int newFp = std::min(caster.maxForcePoints(), caster.currentForce() + totalFpDrained);
            caster.setCurrentForcePoints(newFp);
        }
        addCombatFlashRing(game, "wave2_voiddrain_" + std::to_string(caster.id()), caster.position(), kDrainRadius * 0.55f, glm::vec3(0.65f, 0.10f, 0.90f), 0.50f);
        game.floatingText().addMessage(caster, "VOID DRAIN");
        emitHostLog(game, &caster, target.get(),
                    "Combat: " + caster.name() + " casts Void Drain across " + std::to_string(drainedTargets) +
                        " target(s), restoring " + std::to_string(healHp) + " HP and " +
                        std::to_string(totalFpDrained) + " FP");
        return {true, "ok"};
    }

    case kCommandersStrike: {
        std::shared_ptr<Creature> ally;
        std::shared_ptr<Creature> enemy;
        if (auto tgtCreature = target ? std::dynamic_pointer_cast<Creature>(target) : nullptr) {
            if (tgtCreature.get() != &caster && !isEnemyBetween(game, caster, *tgtCreature) &&
                (isAllyBetween(game, caster, *tgtCreature) || tgtCreature->faction() == Faction::Player)) {
                if (tgtCreature->isDead() || tgtCreature->isDebilitated() || tgtCreature->isShocked() ||
                    !tgtCreature->reactionReady() ||
                    glm::distance(caster.position(), tgtCreature->position()) > sw5e::kCommandersStrikeRangeMeters ||
                    closedDoorBlocksSegment(*area, caster.position(), tgtCreature->position())) {
                    game.floatingText().addMessage(caster, "Ally unavailable");
                    return {false, "ally_unavailable"};
                }
                ally = tgtCreature;
                enemy = findAllyTargetEnemy(game, *area, *ally);
            } else if (tgtCreature.get() != &caster && isEnemyBetween(game, caster, *tgtCreature)) {
                if (tgtCreature->isDead() || tgtCreature->plotFlag()) {
                    return {false, "invalid_target"};
                }
                enemy = tgtCreature;
            }
        }
        if (!ally && enemy) {
            float bestDist = std::numeric_limits<float>::infinity();
            for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
                auto cand = std::static_pointer_cast<Creature>(obj);
                if (!cand || cand.get() == &caster || cand->isDead() || cand->isDebilitated() || cand->isShocked() ||
                    !cand->reactionReady() || isEnemyBetween(game, caster, *cand) ||
                    !(isAllyBetween(game, caster, *cand) || cand->faction() == Faction::Player)) {
                    continue;
                }
                float distToCaster = glm::distance(caster.position(), cand->position());
                if (distToCaster > sw5e::kCommandersStrikeRangeMeters ||
                    closedDoorBlocksSegment(*area, caster.position(), cand->position())) {
                    continue;
                }
                if (!inWeaponReach(*cand, *enemy) || closedDoorBlocksSegment(*area, cand->position(), enemy->position())) {
                    continue;
                }
                if (distToCaster < bestDist) {
                    bestDist = distToCaster;
                    ally = cand;
                }
            }
        } else if (!ally && !enemy) {
            float bestDist = std::numeric_limits<float>::infinity();
            for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
                auto cand = std::static_pointer_cast<Creature>(obj);
                if (!cand || cand.get() == &caster || cand->isDead() || cand->isDebilitated() || cand->isShocked() ||
                    !cand->reactionReady() || isEnemyBetween(game, caster, *cand) ||
                    !(isAllyBetween(game, caster, *cand) || cand->faction() == Faction::Player)) {
                    continue;
                }
                float distToCaster = glm::distance(caster.position(), cand->position());
                if (distToCaster > sw5e::kCommandersStrikeRangeMeters ||
                    closedDoorBlocksSegment(*area, caster.position(), cand->position())) {
                    continue;
                }
                auto foe = findAllyTargetEnemy(game, *area, *cand);
                if (foe && distToCaster < bestDist) {
                    bestDist = distToCaster;
                    ally = cand;
                    enemy = foe;
                }
            }
        }
        if (!ally) {
            game.floatingText().addMessage(caster, "No ready ally");
            return {false, "ally_unavailable"};
        }
        if (!enemy) {
            game.floatingText().addMessage(caster, "No target in reach");
            return {false, "invalid_target"};
        }
        const int dieSides = sw5e::superiorityDieSides(martialLevel);
        const int dieRoll = sw5e::rollSuperiorityDie(martialLevel);
        if (!grantAllyFreeAttack(game, *ally, *enemy, dieRoll, "COMMANDER'S STRIKE")) {
            game.floatingText().addMessage(caster, "Ally unavailable");
            return {false, "ally_unavailable"};
        }
        caster.spendCharge(sw5e::kSuperiorityPoolId, 1);
        caster.setCommanderAttackForfeit(true);
        spendCostAndStartCooldown();
        game.floatingText().addMessage(caster, "COMMANDER'S STRIKE");
        emitHostLog(
            game,
            &caster,
            enemy.get(),
            caster.name() + " uses Commander's Strike -> " + ally->name() + " strikes " +
                enemy->name() + " (rolled " + std::to_string(dieRoll) + "/d" + std::to_string(dieSides) + ")" +
                remainingDiceSuffix(caster));
        return {true, "ok"};
    }

    case kDistractingBlow:
    case kTripAttack:
    case kPushingAttack:
    case kMenacingAttack:
    case kSweepingAttack:
    case kPenetratingShot: {
        if (spellId == kSweepingAttack && hasRangedWeaponEquipped(caster)) {
            game.floatingText().addMessage(caster, "Requires Melee Weapon");
            return {false, "requires_melee_weapon"};
        }
        if (spellId == kPenetratingShot && !hasRangedWeaponEquipped(caster)) {
            game.floatingText().addMessage(caster, "Requires Ranged Weapon");
            return {false, "requires_ranged_weapon"};
        }
        caster.armManeuver(spellId, sw5e::kArmedManeuverWindowSeconds);
        spendCostAndStartCooldown();
        game.floatingText().addMessage(caster, abilityName(spellId));
        emitHostLog(game, &caster, target.get(), caster.name() + " arms " + std::string(abilityName(spellId)));
        return {true, "ok"};
    }

    case kRiposte:
    case kReturnFire:
    case kParryManeuver: {
        if (spellId == kRiposte && hasRangedWeaponEquipped(caster)) {
            game.floatingText().addMessage(caster, "Requires Melee Weapon");
            return {false, "requires_melee_weapon"};
        }
        if (spellId == kReturnFire && !hasRangedWeaponEquipped(caster)) {
            game.floatingText().addMessage(caster, "Requires Ranged Weapon");
            return {false, "requires_ranged_weapon"};
        }
        caster.setReactionManeuverReady(spellId);
        spendCostAndStartCooldown();
        game.floatingText().addMessage(caster, abilityName(spellId));
        emitHostLog(game, &caster, nullptr, caster.name() + " readies " + std::string(abilityName(spellId)));
        return {true, "ok"};
    }

    case kInspiringLeader: {
        if (!cheat && caster.hostileWithin(sw5e::kRestHostileRangeMeters)) {
            game.floatingText().addMessage(caster, "Hostiles Nearby");
            return {false, "hostile_within_30m"};
        }
        std::vector<std::pair<float, std::shared_ptr<Creature>>> candidates;
        for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
            auto creature = std::static_pointer_cast<Creature>(obj);
            if (!creature || creature->isDead() || !isAllyBetween(game, caster, *creature)) {
                continue;
            }
            float dist = glm::distance(caster.position(), creature->position());
            if (dist > sw5e::kInspiringLeaderRangeMeters || creature->inspiringLeaderReceivedSinceRest()) {
                continue;
            }
            float sortKey = (creature.get() == &caster) ? -1.0f : dist;
            candidates.emplace_back(sortKey, std::move(creature));
        }
        std::sort(candidates.begin(), candidates.end(), [](const auto &a, const auto &b) {
            if (a.first != b.first) {
                return a.first < b.first;
            }
            return a.second->id() < b.second->id();
        });
        if (static_cast<int>(candidates.size()) > sw5e::kInspiringLeaderMaxTargets) {
            candidates.resize(sw5e::kInspiringLeaderMaxTargets);
        }
        if (candidates.empty()) {
            game.floatingText().addMessage(caster, "Already Inspired");
            return {false, "already_inspired_this_rest"};
        }
        spendCostAndStartCooldown();
        const int chaMod = caster.getEffectiveAbilityModifier(Ability::Charisma);
        const int tempHp = std::max(1, level + chaMod);
        int appliedCount = 0;
        for (const auto &entry : candidates) {
            auto &ally = *entry.second;
            ally.setInspiringLeaderReceivedSinceRest(true);
            applyTaggedTempEffect(
                ally,
                casterPtr,
                spellId,
                std::make_shared<TemporaryHitPointsEffect>(tempHp),
                sw5e::kInspiringLeaderDurationSeconds);
            ++appliedCount;
        }
        addCombatFlashRing(game, "combat5_inspire_" + std::to_string(caster.id()), caster.position(), 3.6f, glm::vec3(1.0f, 0.85f, 0.30f), 0.45f);
        game.floatingText().addMessage(caster, "INSPIRING LEADER!");
        emitHostLog(
            game,
            &caster,
            nullptr,
            caster.name() + " rallies " + std::to_string(appliedCount) +
                " ally/allies with Inspiring Leader (+" + std::to_string(tempHp) + " Temp HP)");
        return {true, "ok"};
    }

    case kGalvanizingPresence: {
        const auto *pool = caster.chargePool(sw5e::kGalvanizingPoolId);
        if (!cheat && (!pool || pool->current < 1)) {
            game.floatingText().addMessage(caster, "Requires Short Rest");
            return {false, "no_charges"};
        }
        if (!cheat) {
            caster.spendCharge(sw5e::kGalvanizingPoolId, 1);
        }
        spendCostAndStartCooldown();
        auto isFearOrConfusion = [](EffectType type) {
            switch (type) {
            case EffectType::Frightened:
            case EffectType::Horrified:
            case EffectType::Confused:
            case EffectType::DroidConfused:
                return true;
            default:
                return false;
            }
        };
        auto matchesFearOrConfusion = [&](const EffectInstance &applied) {
            if (!applied.hasLiveRuntimeSource()) {
                return false;
            }
            const EffectType appliedType = applied.type();
            if (isFearOrConfusion(appliedType)) {
                return true;
            }
            if (appliedType != EffectType::LinkEffects) {
                return false;
            }
            auto link = std::dynamic_pointer_cast<LinkEffectsEffect>(applied.effect);
            if (!link) {
                return false;
            }
            return link->containsType(EffectType::Frightened, applied.id) ||
                   link->containsType(EffectType::Horrified, applied.id) ||
                   link->containsType(EffectType::Confused, applied.id) ||
                   link->containsType(EffectType::DroidConfused, applied.id);
        };
        auto hasFearOrConfusion = [&](const Creature &c) {
            for (const auto &applied : c.effects()) {
                if (matchesFearOrConfusion(applied)) {
                    return true;
                }
            }
            return false;
        };
        auto clearFearConfusion = [&](Creature &c) {
            std::vector<EffectId> toRemove;
            for (const auto &applied : c.effects()) {
                if (applied.id != kUnassignedEffectId && matchesFearOrConfusion(applied)) {
                    toRemove.push_back(applied.id);
                }
            }
            for (EffectId id : toRemove) {
                c.removeEffectsById(id);
            }
            return static_cast<int>(toRemove.size());
        };
        int clearedTotal = clearFearConfusion(caster);
        int affectedCount = clearedTotal > 0 ? 1 : 0;
        std::vector<std::pair<float, std::shared_ptr<Creature>>> afflictedAllies;
        for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
            auto creature = std::static_pointer_cast<Creature>(obj);
            if (!creature || creature.get() == &caster || creature->isDead() || !isAllyBetween(game, caster, *creature)) {
                continue;
            }
            float dist = glm::distance(caster.position(), creature->position());
            if (dist <= sw5e::kGalvanizingRangeMeters && hasFearOrConfusion(*creature)) {
                afflictedAllies.emplace_back(dist, std::move(creature));
            }
        }
        std::sort(afflictedAllies.begin(), afflictedAllies.end(), [](const auto &a, const auto &b) {
            if (a.first != b.first) {
                return a.first < b.first;
            }
            return a.second->id() < b.second->id();
        });
        const int maxAllies = std::max(1, caster.getEffectiveAbilityModifier(Ability::Charisma));
        for (int i = 0; i < static_cast<int>(afflictedAllies.size()) && i < maxAllies; ++i) {
            int n = clearFearConfusion(*afflictedAllies[i].second);
            if (n > 0) {
                clearedTotal += n;
                ++affectedCount;
            }
        }
        addCombatFlashRing(game, "combat5_galvanize_" + std::to_string(caster.id()), caster.position(), 3.6f, glm::vec3(0.45f, 0.90f, 1.0f), 0.45f);
        game.floatingText().addMessage(caster, "GALVANIZED!");
        emitHostLog(
            game,
            &caster,
            nullptr,
            caster.name() + " uses Galvanizing Presence (" + std::to_string(clearedTotal) +
                " effect(s) cleared across " + std::to_string(affectedCount) + " creature(s))");
        return {true, "ok"};
    }

    case kDuelistFeint: {
        if (!cheat && !caster.hasEffectiveFeat(static_cast<FeatType>(kFeatStyleDuelist))) {
            game.floatingText().addMessage(caster, "Requires Duelist Style");
            return {false, "missing_feat"};
        }
        if (!caster.isSingleWeaponWield()) {
            game.floatingText().addMessage(caster, "Requires Single Weapon");
            return {false, "requires_single_weapon"};
        }
        auto tgtCreature = target ? std::dynamic_pointer_cast<Creature>(target) : nullptr;
        if (!tgtCreature || tgtCreature->isDead() || tgtCreature->plotFlag() ||
            !isEnemyBetween(game, caster, *tgtCreature)) {
            return {false, "invalid_target"};
        }
        if (glm::distance(caster.position(), tgtCreature->position()) > sw5e::kStyleMarkRangeMeters) {
            game.floatingText().addMessage(caster, "Out of range");
            return {false, "out_of_range"};
        }
        if (closedDoorBlocksSegment(*area, caster.position(), tgtCreature->position())) {
            game.floatingText().addMessage(caster, "Blocked by door");
            return {false, "blocked_by_door"};
        }
        spendCostAndStartCooldown();
        caster.face(*tgtCreature);
        const int casterMod = std::max(caster.getEffectiveAbilityModifier(Ability::Dexterity),
                                       caster.getEffectiveAbilityModifier(Ability::Charisma));
        const int targetMod = tgtCreature->getEffectiveAbilityModifier(Ability::Wisdom);
        const int casterRoll = caster.rollD20ForCombat(sw5e::Edge::None).kept;
        const int targetRoll = tgtCreature->rollD20ForCombat(sw5e::Edge::None).kept;
        const int casterTotal = casterRoll + casterMod;
        const int targetTotal = targetRoll + targetMod;
        if (casterTotal > targetTotal) {
            caster.setDuelistFeint(tgtCreature->id(), sw5e::kDuelistFeintDurationSeconds);
            addCombatFlashRing(game, "combat4_feint_" + std::to_string(caster.id()), tgtCreature->position(), 1.5f,
                               glm::vec3(1.0f, 0.85f, 0.25f), 0.45f);
            game.floatingText().addMessage(caster, "FEINT!");
            emitHostLog(
                game,
                &caster,
                tgtCreature.get(),
                caster.name() + " Feints " + tgtCreature->name() + " (" + std::to_string(casterTotal) +
                    " vs " + std::to_string(targetTotal) + " -> Advantage for 6s)");
            return {true, "ok"};
        }
        game.floatingText().addMessage(caster, "FEINT RESISTED");
        emitHostLog(
            game,
            &caster,
            tgtCreature.get(),
            caster.name() + " Feint vs " + tgtCreature->name() + " (" + std::to_string(casterTotal) +
                " vs " + std::to_string(targetTotal) + " -> resisted)");
        return {true, "resisted"};
    }

    case kDefenseMark: {
        if (!cheat && !caster.hasEffectiveFeat(static_cast<FeatType>(kFeatStyleDefense))) {
            game.floatingText().addMessage(caster, "Requires Defense Style");
            return {false, "missing_feat"};
        }
        if (!caster.isWearingMediumOrHeavyArmor()) {
            game.floatingText().addMessage(caster, "Requires Medium/Heavy Armor");
            return {false, "requires_medium_or_heavy_armor"};
        }
        auto tgtCreature = target ? std::dynamic_pointer_cast<Creature>(target) : nullptr;
        if (!tgtCreature || tgtCreature->isDead() || !isEnemyBetween(game, caster, *tgtCreature)) {
            return {false, "invalid_target"};
        }
        if (glm::distance(caster.position(), tgtCreature->position()) > sw5e::kStyleMarkRangeMeters) {
            game.floatingText().addMessage(caster, "Out of range");
            return {false, "out_of_range"};
        }
        if (closedDoorBlocksSegment(*area, caster.position(), tgtCreature->position())) {
            game.floatingText().addMessage(caster, "Blocked by door");
            return {false, "blocked_by_door"};
        }
        spendCostAndStartCooldown();
        caster.face(*tgtCreature);
        caster.setStyleMark(sw5e::StyleMarkKind::Defense, tgtCreature->id(), sw5e::kStyleMarkDurationSeconds);
        const int reduction = caster.defenseStyleMarkReduction(tgtCreature.get());
        addCombatFlashRing(game, "combat4_defmark_" + std::to_string(caster.id()), tgtCreature->position(), 1.6f,
                           glm::vec3(0.35f, 0.75f, 1.0f), 0.45f);
        game.floatingText().addMessage(caster, "DEFENSE MARK");
        emitHostLog(
            game,
            &caster,
            tgtCreature.get(),
            caster.name() + " Defense Marks " + tgtCreature->name() + " (-" + std::to_string(reduction) +
                " dmg for 6s)");
        return {true, "ok"};
    }

    case kEquilibriumMark: {
        if (!cheat && !caster.hasEffectiveFeat(static_cast<FeatType>(kFeatStyleEquilibrium))) {
            game.floatingText().addMessage(caster, "Requires Equilibrium Style");
            return {false, "missing_feat"};
        }
        if (!caster.isWearingLightOrNoArmor()) {
            game.floatingText().addMessage(caster, "Requires Light/No Armor");
            return {false, "requires_light_or_no_armor"};
        }
        auto tgtCreature = target ? std::dynamic_pointer_cast<Creature>(target) : nullptr;
        if (!tgtCreature || tgtCreature->isDead() || !isEnemyBetween(game, caster, *tgtCreature)) {
            return {false, "invalid_target"};
        }
        if (glm::distance(caster.position(), tgtCreature->position()) > sw5e::kStyleMarkRangeMeters) {
            game.floatingText().addMessage(caster, "Out of range");
            return {false, "out_of_range"};
        }
        if (closedDoorBlocksSegment(*area, caster.position(), tgtCreature->position())) {
            game.floatingText().addMessage(caster, "Blocked by door");
            return {false, "blocked_by_door"};
        }
        spendCostAndStartCooldown();
        caster.face(*tgtCreature);
        caster.setStyleMark(sw5e::StyleMarkKind::Equilibrium, tgtCreature->id(), sw5e::kStyleMarkDurationSeconds);
        const int bonus = caster.equilibriumMarkBonus(tgtCreature.get());
        addCombatFlashRing(game, "combat4_eqmark_" + std::to_string(caster.id()), tgtCreature->position(), 1.6f,
                           glm::vec3(0.45f, 1.0f, 0.70f), 0.45f);
        game.floatingText().addMessage(caster, "EQUILIBRIUM MARK");
        emitHostLog(
            game,
            &caster,
            tgtCreature.get(),
            caster.name() + " Equilibrium Marks " + tgtCreature->name() + " (+" + std::to_string(bonus) +
                " Defense/Reflex for 6s)");
        return {true, "ok"};
    }

    case kRescue: {
        auto isEligibleRescueTarget = [&](const Creature &cand) -> bool {
            if (&cand == &caster || cand.plotFlag() || isEnemyBetween(game, caster, cand)) {
                return false;
            }
            if (!cand.isDead() && !cand.isReplicaDowned()) {
                return isCoopAllyOf(game, caster, cand);
            }
            return isRevivableAllyFor(game, caster, cand);
        };
        std::shared_ptr<Creature> tgtCreature;
        if (target && target.get() != &caster) {
            tgtCreature = std::dynamic_pointer_cast<Creature>(target);
            if (!tgtCreature) {
                return {false, "invalid_target"};
            }
            if (tgtCreature->plotFlag()) {
                return {false, "plot_target"};
            }
            if (!isEligibleRescueTarget(*tgtCreature)) {
                return {false, "invalid_target"};
            }
        } else {
            float bestScore = std::numeric_limits<float>::infinity();
            for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
                auto cand = std::static_pointer_cast<Creature>(obj);
                if (!cand || !isEligibleRescueTarget(*cand)) {
                    continue;
                }
                if (glm::distance(caster.position(), cand->position()) > sw5e::kForce2ShortRangeMeters * rangeScale ||
                    std::abs(caster.position().z - cand->position().z) > 2.2f) {
                    continue;
                }
                if (!cand->isDead() && !cand->isReplicaDowned() && !cand->reactionReady()) {
                    continue;
                }
                if (!area->walkablePointAt(cand->position()) ||
                    closedDoorBlocksSegment(*area, caster.position(), cand->position())) {
                    continue;
                }
                float ratio = cand->isDead() ? -1.0f : static_cast<float>(cand->currentHitPoints()) / static_cast<float>(std::max(1, cand->maxHitPoints()));
                if (ratio < bestScore) {
                    bestScore = ratio;
                    tgtCreature = std::move(cand);
                }
            }
            if (!tgtCreature) {
                game.floatingText().addMessage(caster, "No Ally in Range");
                return {false, "no_ally"};
            }
        }
        const glm::vec2 c2(caster.position().x, caster.position().y);
        const glm::vec2 t2(tgtCreature->position().x, tgtCreature->position().y);
        const float dist = glm::distance(c2, t2);
        if (glm::distance(caster.position(), tgtCreature->position()) > sw5e::kForce2ShortRangeMeters * rangeScale ||
            std::abs(caster.position().z - tgtCreature->position().z) > 2.2f) {
            game.floatingText().addMessage(caster, "Out of range");
            return {false, "out_of_range"};
        }
        if (!area->walkablePointAt(tgtCreature->position())) {
            game.floatingText().addMessage(caster, "Invalid target path");
            return {false, "off_walkmesh"};
        }
        if (closedDoorBlocksSegment(*area, caster.position(), tgtCreature->position())) {
            game.floatingText().addMessage(caster, "Blocked by door");
            return {false, "blocked_by_door"};
        }
        const bool targetDowned = tgtCreature->isDead() || tgtCreature->isReplicaDowned();
        if (!targetDowned && !tgtCreature->reactionReady()) {
            game.floatingText().addMessage(caster, "Ally Has No Reaction");
            return {false, "no_reaction"};
        }

        glm::vec3 anchorPos = tgtCreature->position();
        if (dist > sw5e::kRescueLandingRadiusMeters) {
            glm::vec2 pullDir(caster.position().x - tgtCreature->position().x,
                              caster.position().y - tgtCreature->position().y);
            float pullDist = std::max(0.0f, dist - 1.15f);
            WalkStepResult step = stepWalkmeshPath(*area, *tgtCreature, tgtCreature->position(), pullDir, pullDist);
            if (step.blockedByDoor) {
                game.floatingText().addMessage(caster, "Blocked by door");
                return {false, "blocked_by_door"};
            }
            float stepDist = glm::distance(c2, glm::vec2(step.pos.x, step.pos.y));
            if (stepDist > sw5e::kRescueLandingRadiusMeters + 0.05f) {
                game.floatingText().addMessage(caster, "Path blocked");
                return {false, "blocked_path"};
            }
            anchorPos = step.pos;
        }
        auto landing = findRescueLandingSpot(*area, caster, *tgtCreature, anchorPos);
        if (!landing) {
            game.floatingText().addMessage(caster, "No Free Spot");
            return {false, "blocked_path"};
        }

        auto tryBuildTwinRescue = [&](const Creature &cand, std::optional<glm::vec3> &outLanding, bool &outDowned) -> bool {
            outLanding.reset();
            outDowned = false;
            if (!isEligibleRescueTarget(cand)) {
                return false;
            }
            if (glm::distance(caster.position(), cand.position()) > sw5e::kForce2ShortRangeMeters * rangeScale ||
                std::abs(caster.position().z - cand.position().z) > 2.2f ||
                !area->walkablePointAt(cand.position()) ||
                closedDoorBlocksSegment(*area, caster.position(), cand.position())) {
                return false;
            }
            outDowned = cand.isDead() || cand.isReplicaDowned();
            if (!outDowned && !cand.reactionReady()) {
                return false;
            }
            glm::vec3 candAnchor = cand.position();
            const float candDist = glm::distance(c2, glm::vec2(candAnchor.x, candAnchor.y));
            if (candDist > sw5e::kRescueLandingRadiusMeters) {
                glm::vec2 pdir(caster.position().x - candAnchor.x, caster.position().y - candAnchor.y);
                WalkStepResult tstep = stepWalkmeshPath(*area, cand, candAnchor, pdir, std::max(0.0f, candDist - 1.15f));
                if (tstep.blockedByDoor ||
                    glm::distance(c2, glm::vec2(tstep.pos.x, tstep.pos.y)) > sw5e::kRescueLandingRadiusMeters + 0.05f) {
                    return false;
                }
                candAnchor = tstep.pos;
            }
            outLanding = findRescueLandingSpot(*area, caster, cand, candAnchor, tgtCreature.get(), &*landing);
            return outLanding.has_value();
        };

        std::shared_ptr<Creature> twinAlly = pickTwinnedCustomTarget(*tgtCreature, [&](const Creature &cand) {
            std::optional<glm::vec3> tmpLanding;
            bool tmpDowned = false;
            return tryBuildTwinRescue(cand, tmpLanding, tmpDowned);
        });
        std::optional<glm::vec3> twinLanding;
        bool twinDowned = false;
        if (!twinAlly || !tryBuildTwinRescue(*twinAlly, twinLanding, twinDowned)) {
            twinAlly.reset();
            twinLanding.reset();
            stripTwinned();
        }
        if (!canAffordFinalCost()) {
            return {false, "insufficient_fp"};
        }
        if (!targetDowned && !tgtCreature->tryConsumeReaction(&caster, false)) {
            game.floatingText().addMessage(caster, "Ally Has No Reaction");
            return {false, "no_reaction"};
        }
        if (twinAlly && !twinDowned && !twinAlly->tryConsumeReaction(&caster, false)) {
            twinAlly.reset();
            twinLanding.reset();
            stripTwinned();
        }

        spendCostAndStartCooldown(tgtCreature->id());
        if (!targetDowned) {
            tgtCreature->clearAllActions();
        }
        addCombatFlashRing(game, "force2_rescue_from_" + std::to_string(tgtCreature->id()),
                           tgtCreature->position(), 1.2f, glm::vec3(0.35f, 0.85f, 1.0f), 0.35f);
        tgtCreature->setPosition(*landing);
        addCombatFlashRing(game, "force2_rescue_to_" + std::to_string(tgtCreature->id()),
                           tgtCreature->position(), 1.3f, glm::vec3(0.35f, 0.95f, 1.0f), 0.40f);
        game.floatingText().addMessage(*tgtCreature, "RESCUED!");
        emitHostLog(
            game,
            &caster,
            tgtCreature.get(),
            caster.name() + " pulls " + tgtCreature->name() + " to safety via Rescue" +
                (targetDowned ? " (downed ally)" : " (spent reaction)"));
        if (twinAlly && twinLanding) {
            if (!twinDowned) {
                twinAlly->clearAllActions();
            }
            addCombatFlashRing(game, "force2_rescue_from_" + std::to_string(twinAlly->id()),
                               twinAlly->position(), 1.2f, glm::vec3(0.35f, 0.85f, 1.0f), 0.35f);
            twinAlly->setPosition(*twinLanding);
            addCombatFlashRing(game, "force2_rescue_to_" + std::to_string(twinAlly->id()),
                               twinAlly->position(), 1.3f, glm::vec3(0.35f, 0.95f, 1.0f), 0.40f);
            game.floatingText().addMessage(*twinAlly, "TWINNED RESCUE!");
            emitHostLog(
                game,
                &caster,
                twinAlly.get(),
                caster.name() + " pulls " + twinAlly->name() + " to safety via Twinned Rescue" +
                    (twinDowned ? " (downed ally)" : " (spent reaction)"));
        }
        return {true, "ok"};
    }

    case kShareLife: {
        auto isEligibleShareTarget = [&](const Creature &cand) -> bool {
            return &cand != &caster &&
                   !cand.isDead() &&
                   !cand.plotFlag() &&
                   !isEnemyBetween(game, caster, cand) &&
                   isCoopAllyOf(game, caster, cand);
        };
        std::shared_ptr<Creature> tgtCreature;
        if (target && target.get() != &caster) {
            tgtCreature = std::dynamic_pointer_cast<Creature>(target);
            if (!tgtCreature) {
                return {false, "invalid_target"};
            }
            if (tgtCreature->racialType() == RacialType::Droid) {
                game.floatingText().addMessage(caster, "No Effect on Droids");
                return {false, "droid_target"};
            }
            if (!isEligibleShareTarget(*tgtCreature)) {
                return {false, "invalid_target"};
            }
        } else {
            float bestRatio = std::numeric_limits<float>::infinity();
            for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
                auto cand = std::static_pointer_cast<Creature>(obj);
                if (!cand || cand->racialType() == RacialType::Droid || !isEligibleShareTarget(*cand)) {
                    continue;
                }
                if (glm::distance(caster.position(), cand->position()) > sw5e::kForce2ShortRangeMeters * rangeScale ||
                    closedDoorBlocksSegment(*area, caster.position(), cand->position())) {
                    continue;
                }
                float ratio = static_cast<float>(cand->currentHitPoints()) / static_cast<float>(std::max(1, cand->maxHitPoints()));
                if (ratio < bestRatio) {
                    bestRatio = ratio;
                    tgtCreature = std::move(cand);
                }
            }
            if (!tgtCreature) {
                game.floatingText().addMessage(caster, "No Organic Ally in Range");
                return {false, "no_ally"};
            }
        }
        if (glm::distance(caster.position(), tgtCreature->position()) > sw5e::kForce2ShortRangeMeters * rangeScale) {
            game.floatingText().addMessage(caster, "Out of range");
            return {false, "out_of_range"};
        }
        if (closedDoorBlocksSegment(*area, caster.position(), tgtCreature->position())) {
            game.floatingText().addMessage(caster, "Blocked by door");
            return {false, "blocked_by_door"};
        }
        if (caster.currentHitPoints() <= 1) {
            game.floatingText().addMessage(caster, "Too Weak to Share Life");
            return {false, "caster_low_hp"};
        }
        std::shared_ptr<Creature> twinAlly = pickTwinnedCustomTarget(*tgtCreature, [&](const Creature &cand) {
            return cand.racialType() != RacialType::Droid &&
                   isEligibleShareTarget(cand) &&
                   glm::distance(caster.position(), cand.position()) <= sw5e::kForce2ShortRangeMeters * rangeScale &&
                   !closedDoorBlocksSegment(*area, caster.position(), cand.position());
        });
        if (!twinAlly) {
            stripTwinned();
        }
        if (!canAffordFinalCost()) {
            return {false, "insufficient_fp"};
        }

        const int fpCost = (!cheat && (spell.forcePoints > 0 || appliedMask != 0)) ? caster.forcePowerCostForMask(spell, appliedMask) : 0;
        const int projectedSpellHpCost =
            (fpCost > 0)
                ? ((caster.getForceBodyLevel() >= 0 ? fpCost : 0) + (caster.hasBodyFuel() ? fpCost : 0))
                : 0;
        if (std::max(1, caster.currentHitPoints() - projectedSpellHpCost) <= 1) {
            game.floatingText().addMessage(caster, "Too Weak to Share Life");
            return {false, "caster_low_hp"};
        }

        spendCostAndStartCooldown(tgtCreature->id());
        const int afterCostHp = caster.currentHitPoints();
        const int rolled = sw5e::rollShareLifeDamage();
        const sw5e::ShareLifeResult share = sw5e::computeShareLife(afterCostHp, rolled);
        const int nextCasterHp = std::max(1, afterCostHp - share.selfDamage);
        caster.setCurrentHitPoints(nextCasterHp);
        const int actualTaken = std::max(0, afterCostHp - caster.currentHitPoints());
        if (actualTaken > 0) {
            game.floatingText().addDamage(caster, actualTaken, actualTaken, caster.id());
            caster.checkConcentrationOnDamage(actualTaken);
        }
        const int healAmount = actualTaken * 2;
        if (healAmount > 0 && !tgtCreature->isDead()) {
            auto heal = std::make_shared<HealEffect>(healAmount, share.maxAllyHeal);
            heal->setSaveFacingCreator(casterPtr);
            heal->setSaveFacingSpellId(spellId);
            tgtCreature->applyEffect(std::move(heal), DurationType::Instant);
        }
        if (twinAlly && !twinAlly->isDead()) {
            if (healAmount > 0) {
                auto heal2 = std::make_shared<HealEffect>(healAmount, share.maxAllyHeal);
                heal2->setSaveFacingCreator(casterPtr);
                heal2->setSaveFacingSpellId(spellId);
                twinAlly->applyEffect(std::move(heal2), DurationType::Instant);
            }
            game.floatingText().addMessage(*twinAlly, "TWINNED SHARE LIFE!");
        }
        addCombatFlashRing(game, "force2_sharelife_" + std::to_string(tgtCreature->id()),
                           tgtCreature->position(), 1.5f, glm::vec3(0.35f, 1.0f, 0.55f), 0.45f);
        game.floatingText().addMessage(*tgtCreature, "SHARE LIFE!");
        emitHostLog(
            game,
            &caster,
            tgtCreature.get(),
            caster.name() + " sacrifices " + std::to_string(actualTaken) + " HP to heal " +
                tgtCreature->name() + " for " + std::to_string(healAmount) + " via Share Life");
        return {true, "ok"};
    }

    case kSenseShatterpoint: {
        auto tgtCreature = target ? std::dynamic_pointer_cast<Creature>(target) : nullptr;
        if (!tgtCreature || tgtCreature->isDead() || tgtCreature->plotFlag() ||
            !isEnemyBetween(game, caster, *tgtCreature)) {
            return {false, "invalid_target"};
        }
        if (glm::distance(caster.position(), tgtCreature->position()) > sw5e::kForce2ShortRangeMeters * rangeScale) {
            game.floatingText().addMessage(caster, "Out of range");
            return {false, "out_of_range"};
        }
        if (closedDoorBlocksSegment(*area, caster.position(), tgtCreature->position())) {
            game.floatingText().addMessage(caster, "Blocked by door");
            return {false, "blocked_by_door"};
        }
        std::shared_ptr<Creature> twinFoe = pickTwinnedCustomTarget(*tgtCreature, [&](const Creature &cand) {
            return isTwinnedHostileCandidate(game, caster, cand) &&
                   glm::distance(caster.position(), cand.position()) <= sw5e::kForce2ShortRangeMeters * rangeScale &&
                   !closedDoorBlocksSegment(*area, caster.position(), cand.position());
        });
        if (!twinFoe) {
            stripTwinned();
        }
        if (!canAffordFinalCost()) {
            return {false, "insufficient_fp"};
        }
        spendCostAndStartCooldown(tgtCreature->id());
        if (caster.isConcentrating()) {
            caster.endConcentration("replaced");
        }
        std::vector<uint32_t> concTargets {tgtCreature->id()};
        auto marker = std::make_shared<VisualEffect>(-1, false, game.services());
        applyTaggedTempEffect(*tgtCreature, casterPtr, spellId, std::move(marker), sw5e::kSenseShatterpointSeconds);
        if (twinFoe) {
            auto marker2 = std::make_shared<VisualEffect>(-1, false, game.services());
            applyTaggedTempEffect(*twinFoe, casterPtr, spellId, std::move(marker2), sw5e::kSenseShatterpointSeconds);
            concTargets.push_back(twinFoe->id());
        }
        caster.beginConcentration(spellId, std::move(concTargets), lingering, refocused);
        caster.setShatterpoint(
            sw5e::ShatterpointKind::Sense, tgtCreature->id(), 2, sw5e::kSenseShatterpointSeconds);
        if (twinFoe) {
            caster.addShatterpointTarget(twinFoe->id(), sw5e::ShatterpointKind::Sense, 2);
            game.floatingText().addMessage(*twinFoe, "TWINNED SHATTERPOINT!");
        }
        caster.recordLandedManeuver(spellId, tgtCreature->id());
        addCombatFlashRing(game, "force2_sense_" + std::to_string(caster.id()),
                           tgtCreature->position(), 1.5f, glm::vec3(1.0f, 0.85f, 0.25f), 0.45f);
        game.floatingText().addMessage(*tgtCreature, "SHATTERPOINT SENSED");
        emitHostLog(
            game,
            &caster,
            tgtCreature.get(),
            caster.name() + " senses a Shatterpoint on " + tgtCreature->name() + " (2 attacks with Advantage)");
        return {true, "ok"};
    }

    case kRevealShatterpoint: {
        auto tgtCreature = target ? std::dynamic_pointer_cast<Creature>(target) : nullptr;
        if (!tgtCreature || tgtCreature->isDead() || tgtCreature->plotFlag() ||
            !isEnemyBetween(game, caster, *tgtCreature)) {
            return {false, "invalid_target"};
        }
        if (glm::distance(caster.position(), tgtCreature->position()) > sw5e::kForce2LongRangeMeters * rangeScale) {
            game.floatingText().addMessage(caster, "Out of range");
            return {false, "out_of_range"};
        }
        if (closedDoorBlocksSegment(*area, caster.position(), tgtCreature->position())) {
            game.floatingText().addMessage(caster, "Blocked by door");
            return {false, "blocked_by_door"};
        }
        std::shared_ptr<Creature> twinFoe = pickTwinnedCustomTarget(*tgtCreature, [&](const Creature &cand) {
            return isTwinnedHostileCandidate(game, caster, cand) &&
                   glm::distance(caster.position(), cand.position()) <= sw5e::kForce2LongRangeMeters * rangeScale &&
                   !closedDoorBlocksSegment(*area, caster.position(), cand.position());
        });
        if (!twinFoe) {
            stripTwinned();
        }
        if (!canAffordFinalCost()) {
            return {false, "insufficient_fp"};
        }
        spendCostAndStartCooldown(tgtCreature->id());
        const int castMod = std::max(
            caster.getEffectiveAbilityModifier(Ability::Wisdom),
            caster.getEffectiveAbilityModifier(Ability::Charisma));
        const int dc = sw5e::saveDC(level, castMod);
        const bool saved = tgtCreature->rollSavingThrowVersus(
            static_cast<int>(sw5e::SaveKind::Will),
            dc,
            SavingThrowType::ForcePower,
            &caster,
            CcCategory::None,
            false,
            castSerial,
            spellId);
        if (caster.isConcentrating()) {
            caster.endConcentration("replaced");
        }
        const float revealSeconds = sw5e::kRevealShatterpointSeconds * extendedScale;
        std::vector<uint32_t> concTargets {tgtCreature->id()};
        auto marker = std::make_shared<VisualEffect>(-1, false, game.services());
        applyTaggedTempEffect(*tgtCreature, casterPtr, spellId, std::move(marker), revealSeconds);
        bool saved2 = true;
        if (twinFoe) {
            saved2 = twinFoe->rollSavingThrowVersus(
                static_cast<int>(sw5e::SaveKind::Will),
                dc,
                SavingThrowType::ForcePower,
                &caster,
                CcCategory::None,
                false,
                castSerial,
                spellId);
            auto marker2 = std::make_shared<VisualEffect>(-1, false, game.services());
            applyTaggedTempEffect(*twinFoe, casterPtr, spellId, std::move(marker2), revealSeconds);
            concTargets.push_back(twinFoe->id());
            game.floatingText().addMessage(*twinFoe, saved2 ? "TWINNED (SAVED)" : "TWINNED SHATTERPOINT!");
        }
        caster.beginConcentration(spellId, std::move(concTargets), lingering, refocused);
        if (!saved) {
            caster.setShatterpoint(
                sw5e::ShatterpointKind::RevealFull, tgtCreature->id(), -1, revealSeconds);
        } else {
            caster.setShatterpoint(
                sw5e::ShatterpointKind::RevealSaved, tgtCreature->id(), 1, revealSeconds);
        }
        if (twinFoe) {
            caster.addShatterpointTarget(
                twinFoe->id(),
                saved2 ? sw5e::ShatterpointKind::RevealSaved : sw5e::ShatterpointKind::RevealFull,
                saved2 ? 1 : -1);
        }
        caster.recordLandedManeuver(spellId, tgtCreature->id());
        addCombatFlashRing(game, "force2_reveal_" + std::to_string(caster.id()),
                           tgtCreature->position(), 1.8f, glm::vec3(1.0f, 0.55f, 0.20f), 0.50f);
        game.floatingText().addMessage(
            *tgtCreature, saved ? "SHATTERPOINT (SAVED)" : "SHATTERPOINT REVEALED!");
        emitHostLog(
            game,
            &caster,
            tgtCreature.get(),
            caster.name() + " casts Reveal Shatterpoint vs " + tgtCreature->name() +
                " (DC " + std::to_string(dc) + (saved ? " Will saved -> 1 Advantage" : " failed -> 30s Advantage/Disadvantage") + ")");
        return {true, "ok"};
    }

    case kBeaconOfHope: {
        spendCostAndStartCooldown();
        if (caster.isConcentrating()) {
            caster.endConcentration("replaced");
        }
        const float beaconSeconds = sw5e::kBeaconOfHopeSeconds * extendedScale;
        std::vector<uint32_t> targetIds;
        for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
            auto ally = std::static_pointer_cast<Creature>(obj);
            if (!ally || ally->isDead() || isEnemyBetween(game, caster, *ally)) {
                continue;
            }
            if (!isCoopAllyOf(game, caster, *ally)) {
                continue;
            }
            if (ally.get() != &caster &&
                glm::distance(caster.position(), ally->position()) > sw5e::kForce2ShortRangeMeters) {
                continue;
            }
            auto aura = std::make_shared<VisualEffect>(-1, false, game.services());
            aura->setEffectIcon(8); // FORCE_POWER_FORCE_AURA icon (ip_aura)
            applyTaggedTempEffect(*ally, casterPtr, spellId, std::move(aura), beaconSeconds);
            targetIds.push_back(ally->id());
            game.floatingText().addMessage(*ally, "BEACON OF HOPE");
        }
        caster.beginConcentration(spellId, std::move(targetIds), lingering, refocused);
        addCombatFlashRing(game, "force2_beacon_" + std::to_string(caster.id()),
                           caster.position(), 3.0f, glm::vec3(1.0f, 0.92f, 0.45f), 0.50f);
        emitHostLog(
            game,
            &caster,
            nullptr,
            caster.name() + " radiates Beacon of Hope (" + std::to_string(caster.concentrationTargetIds().size()) +
                " ally/allies: Will Advantage & maximum healing for " +
                std::to_string(static_cast<int>(beaconSeconds)) + "s)");
        return {true, "ok"};
    }

    case kGuardianGuard: {
        if (!cheat &&
            (!caster.hasEffectiveFeat(static_cast<FeatType>(kFeatAuraProtection)) ||
             guardianLineLevel(caster.attributes()) < 3)) {
            game.floatingText().addMessage(caster, "Requires Aura of Protection (Guardian 3+)");
            return {false, "not_learned"};
        }
        std::shared_ptr<Creature> tgtCreature;
        if (target && target.get() != &caster) {
            tgtCreature = std::dynamic_pointer_cast<Creature>(target);
            if (!tgtCreature || tgtCreature->isDead() || tgtCreature->isReplicaDowned() ||
                tgtCreature->plotFlag() || !isCoopAllyOf(game, caster, *tgtCreature)) {
                game.floatingText().addMessage(caster, "Invalid guard target");
                return {false, "invalid_target"};
            }
            if (glm::distance(caster.position(), tgtCreature->position()) > sw5e::kGuardianGuardCastRangeMeters) {
                game.floatingText().addMessage(caster, "Out of range");
                return {false, "out_of_range"};
            }
        } else {
            float bestDist = sw5e::kGuardianGuardCastRangeMeters + 0.01f;
            for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
                auto cand = std::static_pointer_cast<Creature>(obj);
                if (!cand || cand.get() == &caster || cand->isDead() || cand->isReplicaDowned() ||
                    cand->plotFlag() || !isCoopAllyOf(game, caster, *cand)) {
                    continue;
                }
                float dist = glm::distance(caster.position(), cand->position());
                if (dist <= sw5e::kGuardianGuardCastRangeMeters &&
                    (dist < bestDist - 1e-4f ||
                     (std::abs(dist - bestDist) <= 1e-4f && (!tgtCreature || cand->id() < tgtCreature->id())))) {
                    bestDist = dist;
                    tgtCreature = cand;
                }
            }
            if (!tgtCreature) {
                game.floatingText().addMessage(caster, "No ally to guard in range");
                return {false, "no_ally"};
            }
        }
        spendCostAndStartCooldown();
        caster.setGuardianGuardTarget(tgtCreature->id());
        addCombatFlashRing(game, "force3_guard_" + std::to_string(caster.id()),
                           tgtCreature->position(), 1.3f, glm::vec3(0.95f, 0.84f, 0.34f), 0.45f);
        game.floatingText().addMessage(*tgtCreature, "GUARDING " + tgtCreature->name());
        if (auto *coop = game.coop()) {
            coop->hostBroadcastAuraFloatingText(*tgtCreature, "GUARDED BY " + caster.name());
        }
        emitHostLog(
            game,
            &caster,
            tgtCreature.get(),
            caster.name() + " guards " + tgtCreature->name() + " via Aura of Protection");
        return {true, "ok"};
    }

    case kSteadyAim: {
        if (caster.isDebilitated()) {
            return {false, "unavailable"};
        }
        if (!cheat && caster.attributes().getClassLevel(ClassType::Scoundrel) < sw5e::kCombat6SteadyAimMinLevel) {
            game.floatingText().addMessage(caster, "Requires Scoundrel 3+");
            return {false, "class_req"};
        }
        if (!cheat && caster.movedRecentlyForSteadyAim()) {
            game.floatingText().addMessage(caster, "Moved Recently");
            return {false, "moved_recently"};
        }
        spendCostAndStartCooldown();
        caster.activateSteadyAim(sw5e::kSteadyAimDurationSeconds);
        addCombatFlashRing(game, "combat6_steady_aim_" + std::to_string(caster.id()),
                           caster.position(), 1.4f, glm::vec3(0.95f, 0.78f, 0.28f), 0.40f);
        game.floatingText().addMessage(caster, "STEADY AIM!");
        emitHostLog(game, &caster, nullptr, caster.name() + " takes Steady Aim (Advantage next attack, rooted 3s)");
        return {true, "ok"};
    }

    case kChannelForcePoints: {
        if (caster.isDebilitated()) {
            return {false, "unavailable"};
        }
        if (!cheat && guardianLineLevel(caster.attributes()) < sw5e::kCombat6ChannelForceMinLevel) {
            game.floatingText().addMessage(caster, "Requires Guardian 3+");
            return {false, "class_req"};
        }
        if (caster.maxForcePoints() <= 0 || caster.currentForce() >= caster.maxForcePoints()) {
            game.floatingText().addMessage(caster, "Force Points Full");
            return {false, "full_fp"};
        }
        const auto *pool = caster.chargePool(sw5e::kChannelForcePoolId);
        if (!cheat && (!pool || pool->current < 1)) {
            game.floatingText().addMessage(caster, "Requires Long Rest");
            return {false, "no_charges"};
        }
        if (!cheat) {
            caster.spendCharge(sw5e::kChannelForcePoolId, 1);
        }
        spendCostAndStartCooldown();
        const int beforeFp = caster.currentForce();
        const int restoreFp = sw5e::pointsToForcePoints(sw5e::kChannelForceSw5ePoints);
        const int afterFp = std::min(caster.maxForcePoints(), beforeFp + restoreFp);
        caster.setCurrentForcePoints(afterFp);
        const int gained = afterFp - beforeFp;
        addCombatFlashRing(game, "combat6_channel_" + std::to_string(caster.id()),
                           caster.position(), 1.5f, glm::vec3(0.35f, 0.80f, 1.0f), 0.45f);
        game.floatingText().addMessage(caster, "CHANNEL FORCE (+" + std::to_string(gained) + " FP)");
        emitHostLog(
            game,
            &caster,
            nullptr,
            caster.name() + " channels the Force (+" + std::to_string(gained) + " FP)");
        return {true, "ok"};
    }

    case kSecondWind: {
        if (caster.isDebilitated()) {
            return {false, "unavailable"};
        }
        const int scoutLevel = caster.attributes().getClassLevel(ClassType::Scout);
        if (!cheat && scoutLevel < sw5e::kCombat6SecondWindMinLevel) {
            game.floatingText().addMessage(caster, "Requires Scout 3+");
            return {false, "class_req"};
        }
        const auto *pool = caster.chargePool(sw5e::kSecondWindPoolId);
        if (!cheat && (!pool || pool->current < 1)) {
            game.floatingText().addMessage(caster, "Requires Short Rest");
            return {false, "no_charges"};
        }
        if (!cheat) {
            caster.spendCharge(sw5e::kSecondWindPoolId, 1);
        }
        spendCostAndStartCooldown();
        const bool removedEx = caster.removeExhaustionLevels(1);
        const int effectiveScoutLevel = scoutLevel > 0 ? scoutLevel : level;
        const int tempHp = sw5e::rollSecondWindTempHp(effectiveScoutLevel);
        const int tempBefore = caster.temporaryHitPoints();
        applyTaggedTempEffect(
            caster,
            casterPtr,
            spellId,
            std::make_shared<TemporaryHitPointsEffect>(tempHp),
            sw5e::kSecondWindTempHpDurationSeconds);
        const int tempAfter = caster.temporaryHitPoints();
        const int netTempGain = std::max(0, tempAfter - tempBefore);
        addCombatFlashRing(game, "combat6_second_wind_" + std::to_string(caster.id()),
                           caster.position(), 1.6f, glm::vec3(0.35f, 0.95f, 0.55f), 0.45f);
        if (netTempGain > 0) {
            game.floatingText().addMessage(caster, "SECOND WIND (+" + std::to_string(netTempGain) + " TEMP HP)");
            emitHostLog(
                game,
                &caster,
                nullptr,
                caster.name() + " uses Second Wind (+" + std::to_string(netTempGain) + " Temp HP" +
                    (removedEx ? ", -1 Exhaustion)" : ")"));
        } else {
            game.floatingText().addMessage(
                caster,
                removedEx ? "SECOND WIND (-1 EXHAUSTION)" : "SECOND WIND (TEMP HP HELD)");
            emitHostLog(
                game,
                &caster,
                nullptr,
                caster.name() + " uses Second Wind (" +
                    (removedEx ? "-1 Exhaustion, Temp HP superseded)" : "Temp HP superseded)"));
        }
        return {true, "ok"};
    }

    case kCallOnDestiny:
    case kDestinyChannelForce: {
        // PROG-2: Host-authoritative & completely inert unless configured via coopsandbox destiny.
        if (!caster.destinyConfigured()) {
            return {false, "destiny_inactive"};
        }
        if (caster.isDebilitated()) {
            return {false, "unavailable"};
        }
        if (caster.destinyWindowRemaining() > 0.0f) {
            game.floatingText().addMessage(caster, "Destiny window active");
            return {false, "window_active"};
        }
        std::string mode;
        std::shared_ptr<Creature> tgtCreature;
        uint32_t resolvedTargetId = caster.id();
        float targetDistance = 0.0f;
        const bool targetAlive = true;

        if (spellId == kDestinyChannelForce) {
            if (!isForceCapable(caster.attributes()) && caster.maxForcePoints() <= 0) {
                game.floatingText().addMessage(caster, "Requires Force Sensitivity");
                return {false, "not_force_user"};
            }
            mode = "force_points";
        } else if (!target || target.get() == &caster) {
            mode = "self";
        } else {
            tgtCreature = std::dynamic_pointer_cast<Creature>(target);
            if (!tgtCreature || !tgtCreature->isRuntimeLive() || tgtCreature->plotFlag()) {
                return {false, "invalid_target"};
            }
            const auto &reputes = game.services().game.reputes;
            if (reputes.phasesConflict(caster.id(), tgtCreature->id())) {
                return {false, "invalid_target"};
            }
            bool hostile = isEnemyBetween(game, caster, *tgtCreature);
            if (!hostile && reputes.isPvpGuest(caster.id()) && reputes.isPvpGuest(tgtCreature->id()) &&
                !reputes.sameCustomParty(caster.id(), tgtCreature->id())) {
                if (!reputes.canPvpEngage(caster, *tgtCreature, /*allowBreakSourceGrace=*/true)) {
                    return {false, "invalid_target"};
                }
                hostile = true;
            }
            if (hostile) {
                if (tgtCreature->isDead()) {
                    return {false, "target_dead"};
                }
                mode = "enemy";
                resolvedTargetId = tgtCreature->id();
                targetDistance = glm::distance(caster.position(), tgtCreature->position());
            } else {
                const bool friendly = game.coop() ? isCoopAllyOf(game, caster, *tgtCreature)
                                                  : isAllyBetween(game, caster, *tgtCreature);
                if (!friendly) {
                    return {false, "invalid_target"};
                }
                if (tgtCreature->isDead() || tgtCreature->isReplicaDowned()) {
                    game.floatingText().addMessage(caster, "Ally is down (point kept)");
                    return {false, "ally_dead"};
                }
                targetDistance = glm::distance(caster.position(), tgtCreature->position());
                if (targetDistance > sw5e::kDestinyAllyReachMeters) {
                    game.floatingText().addMessage(caster, "Ally out of reach (1.5 m)");
                    return {false, "ally_out_of_reach"};
                }
                mode = "ally";
                resolvedTargetId = tgtCreature->id();
            }
        }

        if (caster.destinyFinal()) {
            if (caster.destinyFinalCooldownRemaining() > 0.0f) {
                game.floatingText().addMessage(caster, "Destiny round cooldown");
                return {false, "final_round_cooldown"};
            }
        } else if (!caster.hasDestinyPoint()) {
            game.floatingText().addMessage(caster, "No Destiny Point");
            return {false, "no_destiny_point"};
        }

        caster.commitDestinySpend(sw5e::kDestinySpendWindowSeconds, sw5e::kDestinyFinalCooldownSeconds);
        if (mode == "self") {
            caster.activateDestinySelfAdvantage(sw5e::kDestinySpendWindowSeconds);
            addCombatFlashRing(game, "prog2_destiny_self_" + std::to_string(caster.id()),
                               caster.position(), 1.6f, glm::vec3(1.0f, 0.85f, 0.25f), 0.5f);
            game.floatingText().addMessage(caster, "CALL ON DESTINY!");
            emitHostLog(game, &caster, nullptr,
                        caster.name() + " calls on Destiny (Advantage on next attack or save)");
        } else if (mode == "enemy") {
            tgtCreature->activateDestinyDisadvantage(sw5e::kDestinySpendWindowSeconds);
            addCombatFlashRing(game, "prog2_destiny_enemy_" + std::to_string(tgtCreature->id()),
                               tgtCreature->position(), 1.5f, glm::vec3(0.95f, 0.40f, 0.15f), 0.5f);
            game.floatingText().addMessage(*tgtCreature, "DESTINY DISADVANTAGE!");
            emitHostLog(game, &caster, tgtCreature.get(),
                        caster.name() + " calls on Destiny against " + tgtCreature->name() + " (Disadvantage)");
        } else if (mode == "ally") {
            caster.activateDestinyGuard(tgtCreature->id(), sw5e::kDestinySpendWindowSeconds);
            addCombatFlashRing(game, "prog2_destiny_ally_" + std::to_string(tgtCreature->id()),
                               tgtCreature->position(), 1.5f, glm::vec3(0.45f, 0.85f, 1.0f), 0.5f);
            game.floatingText().addMessage(caster, "DESTINY GUARD!");
            emitHostLog(game, &caster, tgtCreature.get(),
                        caster.name() + " steps in by Destiny to intercept for " + tgtCreature->name());
        } else {
            const int beforeFp = caster.currentForce();
            const int gainFp = sw5e::pointsToForcePoints(sw5e::kDestinyChannelSw5eForcePoints);
            const int afterFp = std::min(caster.maxForcePoints(), beforeFp + gainFp);
            caster.setCurrentForcePoints(afterFp);
            const int netFp = std::max(0, afterFp - beforeFp);
            addCombatFlashRing(game, "prog2_destiny_fp_" + std::to_string(caster.id()),
                               caster.position(), 1.5f, glm::vec3(0.35f, 0.85f, 1.0f), 0.5f);
            game.floatingText().addMessage(caster, "DESTINY CHANNEL (+" + std::to_string(netFp) + " FP)");
            emitHostLog(game, &caster, nullptr,
                        caster.name() + " channels Destiny (+" + std::to_string(netFp) + " FP)");
        }
        if (auto *coop = game.coop(); coop && coop->isHost()) {
            coop->onDestinySpend(caster, mode, resolvedTargetId, targetDistance, targetAlive);
        }
        return {true, mode};
    }

    case kAlignLayOnHands: {
        if (!caster.hasActiveLightTier5Boon(sw5e::LightTier5Boon::LayOnHands) && !cheat) {
            return {false, "boon_inactive"};
        }
        if (caster.isDebilitated()) {
            return {false, "unavailable"};
        }
        std::shared_ptr<Creature> tgtCreature;
        if (target && target.get() != &caster) {
            tgtCreature = std::dynamic_pointer_cast<Creature>(target);
            if (!tgtCreature || !isEligibleLayOnHandsTarget(game, caster, *tgtCreature)) {
                return {false, "invalid_target"};
            }
            if (glm::distance(caster.position(), tgtCreature->position()) > sw5e::kAlignBoonRangeMeters) {
                return {false, "out_of_range"};
            }
        } else {
            tgtCreature = selectAutoLayOnHandsTarget(game, caster);
            if (!tgtCreature) {
                game.floatingText().addMessage(caster, "No Ally in Range");
                return {false, "no_ally"};
            }
        }
        const auto *pool = caster.chargePool(sw5e::kAlignLayOnHandsPoolId);
        if (!cheat && (!pool || pool->current < 1)) {
            game.floatingText().addMessage(caster, "Requires Long Rest");
            return {false, "rest_req"};
        }
        if (!cheat) {
            caster.spendCharge(sw5e::kAlignLayOnHandsPoolId, 1);
        }
        spendCostAndStartCooldown();
        const int amount = std::max(1, tgtCreature->maxHitPoints() / 2);
        auto heal = std::make_shared<HealEffect>(amount);
        heal->setSaveFacingCreator(game.getObjectById(caster.id()));
        heal->setSaveFacingSpellId(spellId);
        tgtCreature->applyEffect(std::move(heal), DurationType::Instant);
        game.floatingText().addMessage(*tgtCreature, "LAY ON HANDS!");
        emitHostLog(
            game,
            &caster,
            tgtCreature.get(),
            caster.name() + " uses Lay On Hands on " + tgtCreature->name());
        return {true, "lay_on_hands"};
    }

    case kAlignRecovery: {
        if (!caster.hasActiveDarkTier5Boon(sw5e::DarkTier5Boon::Recovery) && !cheat) {
            return {false, "boon_inactive"};
        }
        if (caster.isDebilitated()) {
            return {false, "unavailable"};
        }
        const auto *pool = caster.chargePool(sw5e::kAlignRecoveryPoolId);
        if (!cheat && (!pool || pool->current < 1)) {
            game.floatingText().addMessage(caster, "Requires Long Rest");
            return {false, "rest_req"};
        }
        if (!cheat) {
            caster.spendCharge(sw5e::kAlignRecoveryPoolId, 1);
        }
        spendCostAndStartCooldown();
        const int amount = std::max(1, caster.maxHitPoints() / 2);
        auto heal = std::make_shared<HealEffect>(amount);
        heal->setSaveFacingCreator(game.getObjectById(caster.id()));
        heal->setSaveFacingSpellId(spellId);
        caster.applyEffect(std::move(heal), DurationType::Instant);
        game.floatingText().addMessage(caster, "RECOVERY!");
        emitHostLog(
            game,
            &caster,
            &caster,
            caster.name() + " channels Recovery");
        return {true, "recovery"};
    }

    case kGadgetJumpJet:
    case kGadgetWireTow:
    case kGadgetOverload:
    case kGadgetKoltoDispenser:
    case kGadgetTargetLock: {
        const int basePowerLvl = gadgetBasePowerLevel(spellId);
        int powerLvl = basePowerLvl;
        if (empowerCtx && empowerCtx->castItem && empowerCtx->castItem->activateGadgetPowerLevel() > 0) {
            powerLvl = std::clamp(empowerCtx->castItem->activateGadgetPowerLevel(), basePowerLvl, 9);
        }
        const int extraLevels = std::max(0, powerLvl - basePowerLvl);
        const int tpCost = sw5e::powerCostPoints(powerLvl);
        const int intMod = caster.getEffectiveAbilityModifier(Ability::Intelligence);
        const int saveDc = sw5e::saveDC(level, intMod);

        auto trySpendTechPointsAndCooldown = [&]() -> bool {
            caster.syncTechPointsPool(true);
            if (!cheat && !caster.spendCharge(sw5e::kTechPointsPoolId, tpCost)) {
                game.floatingText().addMessage(caster, "Not Enough Tech Points");
                return false;
            }
            caster.startAbilityCooldown(spellId, cooldownSeconds(spellId));
            return true;
        };

        if (spellId == kGadgetJumpJet) {
            if (caster.isSteadyAimRooted()) {
                game.floatingText().addMessage(caster, "Steady Aim Active");
                return {false, "steady_aim_rooted"};
            }
            const float maxDash = sw5e::gadgetJumpJetDashMeters(intMod, extraLevels);
            const float facing = caster.getFacing();
            const glm::vec2 dirXY(-std::sin(facing), std::cos(facing));
            WalkStepResult step = stepWalkmeshPath(*area, caster, caster.position(), dirXY, maxDash);
            if (step.blockedByDoor || step.moved < 0.5f) {
                game.floatingText().addMessage(caster, step.blockedByDoor ? "Blocked by door" : "Path blocked");
                return {false, step.blockedByDoor ? "blocked_by_door" : "blocked_path"};
            }
            if (!trySpendTechPointsAndCooldown()) {
                return {false, "insufficient_tech_points"};
            }
            addCombatFlashRing(game, "gear1_jump_from_" + std::to_string(caster.id()), caster.position(), 1.1f, glm::vec3(1.0f, 0.65f, 0.15f), 0.35f);
            caster.setPosition(step.pos);
            area->snapObjectToWalkmeshSafe(caster, 0.40f, 2.0f);
            caster.recordVoluntaryMovement();
            addCombatFlashRing(game, "gear1_jump_to_" + std::to_string(caster.id()), step.pos, 1.3f, glm::vec3(1.0f, 0.65f, 0.15f), 0.40f);
            game.floatingText().addMessage(caster, "JUMP JET!");
            emitHostLog(
                game,
                &caster,
                nullptr,
                caster.name() + " engages Jump Jet (" +
                    std::to_string(static_cast<int>(std::lround(step.moved))) + "m, -" +
                    std::to_string(tpCost) + " TP)");
            return {true, "ok"};
        }

        if (spellId == kGadgetWireTow) {
            auto tgtCreature = target ? std::dynamic_pointer_cast<Creature>(target) : nullptr;
            if (!tgtCreature || tgtCreature->isDead() || !isEnemyBetween(game, caster, *tgtCreature)) {
                return {false, "invalid_target"};
            }
            if (glm::distance(caster.position(), tgtCreature->position()) > sw5e::kGadgetWireTowMaxRangeMeters) {
                return {false, "out_of_range"};
            }
            if (!area->walkablePointAt(tgtCreature->position())) {
                game.floatingText().addMessage(caster, "Invalid target path");
                return {false, "off_walkmesh"};
            }
            if (closedDoorBlocksSegment(*area, caster.position(), tgtCreature->position())) {
                game.floatingText().addMessage(caster, "Blocked by door");
                return {false, "blocked_by_door"};
            }
            if (!trySpendTechPointsAndCooldown()) {
                return {false, "insufficient_tech_points"};
            }
            const sw5e::Edge attackEdge = cheat ? sw5e::Edge::None : caster.edgeFor(sw5e::RollKind::Attack, tgtCreature.get());
            const sw5e::D20Roll d20 = caster.rollD20ForCombat(attackEdge);
            const int bab = caster.attributes().getAggregateAttackBonus();
            const int dexMod = caster.getEffectiveAbilityModifier(Ability::Dexterity);
            const int targetTouchAc = std::max(10, 10 + tgtCreature->getEffectiveAbilityModifier(Ability::Dexterity));
            const bool hit = !d20.natural1() && (d20.natural20() || (d20.kept + bab + dexMod >= targetTouchAc));
            if (!hit) {
                game.floatingText().addMessage(caster, "WIRE TOW MISSED");
                emitHostLog(
                    game,
                    &caster,
                    tgtCreature.get(),
                    caster.name() + " fires Wire Tow at " + tgtCreature->name() +
                        " (" + sw5e::describeD20(d20.kept, d20.first, d20.second, d20.edge) +
                        " + " + std::to_string(bab + dexMod) + " vs Touch " + std::to_string(targetTouchAc) + ": miss)");
                return {true, "miss"};
            }
            const int dice = 2 + extraLevels;
            int dmgAmt = 0;
            for (int d = 0; d < dice; ++d) {
                dmgAmt += randomInt(1, 10);
            }
            auto dmg = std::make_shared<DamageEffect>(dmgAmt, DamageType::Bludgeoning, DamagePower::Normal);
            dmg->setSaveFacingCreator(casterPtr);
            dmg->setSaveFacingSpellId(spellId);
            tgtCreature->applyEffect(std::move(dmg), DurationType::Instant);

            if (isBossLike(*tgtCreature)) {
                tgtCreature->applyTaunt(caster.id(), computeBossTauntDuration(true, 0), true);
            } else if (!tgtCreature->isDead()) {
                glm::vec2 pullDir(caster.position().x - tgtCreature->position().x, caster.position().y - tgtCreature->position().y);
                const float pullMax = std::min(sw5e::kGadgetWireTowMaxPullMeters, std::max(0.0f, glm::length(pullDir) - 1.85f));
                if (pullMax > 0.25f) {
                    WalkStepResult step = stepWalkmeshPath(*area, *tgtCreature, tgtCreature->position(), pullDir, pullMax);
                    if (step.moved > 0.1f) {
                        tgtCreature->clearAllActions();
                        tgtCreature->setPosition(step.pos);
                        area->snapObjectToWalkmeshSafe(*tgtCreature, 0.40f, 2.0f);
                    }
                }
            }
            caster.beginConcentration(kGadgetWireTow, {tgtCreature->id()});
            caster.recordLandedManeuver(kGadgetWireTow, tgtCreature->id());
            addCombatFlashRing(game, "gear1_wiretow_" + std::to_string(tgtCreature->id()), tgtCreature->position(), 1.6f, glm::vec3(0.35f, 0.85f, 1.0f), 0.45f);
            game.floatingText().addMessage(*tgtCreature, "WIRE TOW!");
            emitHostLog(
                game,
                &caster,
                tgtCreature.get(),
                caster.name() + " hits " + tgtCreature->name() + " with Wire Tow (" +
                    std::to_string(dmgAmt) + " kinetic dmg, -" + std::to_string(tpCost) + " TP)");
            return {true, "ok"};
        }

        if (spellId == kGadgetOverload) {
            if (!trySpendTechPointsAndCooldown()) {
                return {false, "insufficient_tech_points"};
            }
            const int dice = 2 + extraLevels;
            int rawDmg = 0;
            for (int d = 0; d < dice; ++d) {
                rawDmg += randomInt(1, 6);
            }
            int hitCount = 0;
            uint32_t primaryHitId = 0;
            float primaryHitDist = std::numeric_limits<float>::max();
            const auto areaCreatures = area->getObjectsByType(ObjectType::Creature);
            for (const auto &obj : areaCreatures) {
                auto foe = std::static_pointer_cast<Creature>(obj);
                if (!foe || foe->isDead() || !isEnemyBetween(game, caster, *foe)) {
                    continue;
                }
                const float foeDist = glm::distance(caster.position(), foe->position());
                if (foeDist > sw5e::kGadgetOverloadRadiusMeters) {
                    continue;
                }
                if (closedDoorBlocksSegment(*area, caster.position(), foe->position())) {
                    continue;
                }
                const bool saved = foe->rollSavingThrowVersus(
                    static_cast<int>(sw5e::SaveKind::Reflex),
                    saveDc,
                    SavingThrowType::None,
                    &caster,
                    CcCategory::None,
                    false,
                    0,
                    spellId);
                const bool evasion = k2feats::hasEvasion([&](FeatType f) { return foe->hasEffectiveFeat(f); });
                const int finalDmg = k2feats::reflexAdjustedDamage(rawDmg, saved, evasion);
                if (finalDmg > 0) {
                    auto dmg = std::make_shared<DamageEffect>(finalDmg, DamageType::Ion, DamagePower::Normal);
                    dmg->setSaveFacingCreator(casterPtr);
                    dmg->setSaveFacingSpellId(spellId);
                    foe->applyEffect(std::move(dmg), DurationType::Instant);
                }
                if (!saved && !isBossLike(*foe) && !foe->isDead()) {
                    glm::vec2 away(foe->position().x - caster.position().x, foe->position().y - caster.position().y);
                    if (glm::length(away) <= 1e-3f) {
                        away = glm::vec2(1.0f, 0.0f);
                    }
                    foe->startKnockback(glm::normalize(away), sw5e::kGadgetOverloadPushMeters, false);
                }
                if ((target && foe->id() == target->id()) ||
                    ((!target || primaryHitId != target->id()) && foeDist < primaryHitDist)) {
                    primaryHitId = foe->id();
                    primaryHitDist = foeDist;
                }
                ++hitCount;
            }
            if (primaryHitId != 0) {
                caster.recordLandedManeuver(kGadgetOverload, primaryHitId);
            }
            addCombatFlashRing(game, "gear1_overload_" + std::to_string(caster.id()), caster.position(), sw5e::kGadgetOverloadRadiusMeters, glm::vec3(0.30f, 0.70f, 1.0f), 0.50f);
            game.floatingText().addMessage(caster, "OVERLOAD!");
            emitHostLog(
                game,
                &caster,
                nullptr,
                caster.name() + " discharges Overload (" + std::to_string(hitCount) +
                    " foe(s), " + std::to_string(rawDmg) + " base ion dmg, DC " +
                    std::to_string(saveDc) + ", -" + std::to_string(tpCost) + " TP)");
            return {true, "ok"};
        }

        if (spellId == kGadgetKoltoDispenser) {
            if (!trySpendTechPointsAndCooldown()) {
                return {false, "insufficient_tech_points"};
            }
            const int maxHeals = sw5e::gadgetKoltoMaxHeals(intMod);
            const int dice = 1 + extraLevels;
            caster.beginConcentration(kGadgetKoltoDispenser, {});
            caster.startKoltoDispenserZone(
                caster.position(),
                sw5e::kGadgetKoltoDurationSeconds,
                maxHeals,
                dice);
            tickKoltoDispenserZone(game, caster, sw5e::kGadgetKoltoPulseIntervalSeconds);
            game.floatingText().addMessage(caster, "KOLTO DISPENSER!");
            emitHostLog(
                game,
                &caster,
                nullptr,
                caster.name() + " activates Kolto Dispenser (" + std::to_string(dice) +
                    "d6, " + std::to_string(maxHeals) + " pulses, -" + std::to_string(tpCost) + " TP)");
            return {true, "ok"};
        }

        // kGadgetTargetLock
        auto tgtCreature = target ? std::dynamic_pointer_cast<Creature>(target) : nullptr;
        if (!tgtCreature || tgtCreature->isDead() || !isEnemyBetween(game, caster, *tgtCreature)) {
            return {false, "invalid_target"};
        }
        if (glm::distance(caster.position(), tgtCreature->position()) > sw5e::kGadgetTargetLockMaxRangeMeters) {
            return {false, "out_of_range"};
        }
        if (closedDoorBlocksSegment(*area, caster.position(), tgtCreature->position())) {
            return {false, "blocked_by_door"};
        }
        if (!trySpendTechPointsAndCooldown()) {
            return {false, "insufficient_tech_points"};
        }
        caster.beginConcentration(kGadgetTargetLock, {tgtCreature->id()});
        caster.setTargetLock(tgtCreature->id(), sw5e::kGadgetTargetLockDurationSeconds);
        addCombatFlashRing(game, "gear1_targetlock_" + std::to_string(tgtCreature->id()), tgtCreature->position(), 1.4f, glm::vec3(1.0f, 0.25f, 0.20f), 0.50f);
        game.floatingText().addMessage(*tgtCreature, "TARGET LOCKED!");
        emitHostLog(
            game,
            &caster,
            tgtCreature.get(),
            caster.name() + " locks Target Lock on " + tgtCreature->name() +
                " (+1d6 weapon dmg, -" + std::to_string(tpCost) + " TP)");
        return {true, "ok"};
    }

    case kSpeciesLeonineAgility: {
        const auto *traits = caster.activeSpeciesTraits();
        if (!traits || !traits->hasLeonineAgility) {
            return {false, "unavailable"};
        }
        if (!cheat && !caster.leonineAgilityReady()) {
            game.floatingText().addMessage(caster, "Stand Still 3s");
            return {false, "leonine_not_ready"};
        }
        if (!cheat) {
            caster.consumeLeonineAgility();
        }
        removeEffectsBySpellId(caster, kSpeciesLeonineAgility);
        applyTaggedTempEffect(
            caster,
            casterPtr,
            kSpeciesLeonineAgility,
            std::make_shared<MovementSpeedIncreaseEffect>(200),
            sw5e::kSpeciesBoostSpeedDurationSeconds);
        addCombatFlashRing(
            game,
            "race5_leonine_" + std::to_string(caster.id()),
            caster.position(),
            1.4f,
            glm::vec3(1.0f, 0.78f, 0.20f),
            0.45f);
        game.floatingText().addMessage(caster, "LEONINE AGILITY!");
        emitHostLog(
            game,
            &caster,
            nullptr,
            caster.name() + " surges with Leonine Agility (2x speed 3 s)");
        return {true, "ok"};
    }

    case kSpeciesAggressive: {
        const auto *traits = caster.activeSpeciesTraits();
        if (!traits || !traits->hasAggressive) {
            return {false, "unavailable"};
        }
        auto tgtCreature = target ? std::dynamic_pointer_cast<Creature>(target) : nullptr;
        if (!tgtCreature || tgtCreature->isDead() || tgtCreature->plotFlag() ||
            !isEnemyBetween(game, caster, *tgtCreature)) {
            tgtCreature.reset();
            float bestDist = std::numeric_limits<float>::infinity();
            for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
                auto cand = std::static_pointer_cast<Creature>(obj);
                if (!cand || cand->isDead() || cand->plotFlag() ||
                    !isEnemyBetween(game, caster, *cand)) {
                    continue;
                }
                const float d = glm::distance(caster.position(), cand->position());
                if (d <= sw5e::kGadgetTargetLockMaxRangeMeters && d < bestDist &&
                    !closedDoorBlocksSegment(*area, caster.position(), cand->position())) {
                    bestDist = d;
                    tgtCreature = std::move(cand);
                }
            }
        }
        if (!tgtCreature) {
            game.floatingText().addMessage(caster, "No Hostile Target");
            return {false, "invalid_target"};
        }
        if (glm::distance(caster.position(), tgtCreature->position()) > sw5e::kGadgetTargetLockMaxRangeMeters) {
            return {false, "out_of_range"};
        }
        if (closedDoorBlocksSegment(*area, caster.position(), tgtCreature->position())) {
            return {false, "blocked_by_door"};
        }
        caster.face(*tgtCreature);
        removeEffectsBySpellId(caster, kSpeciesAggressive);
        applyTaggedTempEffect(
            caster,
            casterPtr,
            kSpeciesAggressive,
            std::make_shared<MovementSpeedIncreaseEffect>(200),
            sw5e::kSpeciesBoostSpeedDurationSeconds);
        caster.startAbilityCooldown(kSpeciesAggressive, cooldownSeconds(kSpeciesAggressive));
        if (!caster.isSteadyAimRooted()) {
            caster.addAction(game.newAction<AttackObjectAction>(tgtCreature));
        }
        addCombatFlashRing(
            game,
            "race5_aggressive_" + std::to_string(caster.id()),
            caster.position(),
            1.3f,
            glm::vec3(0.95f, 0.35f, 0.15f),
            0.40f);
        game.floatingText().addMessage(caster, "AGGRESSIVE!");
        emitHostLog(
            game,
            &caster,
            tgtCreature.get(),
            caster.name() + " charges " + tgtCreature->name() + " aggressively (2x speed 3 s)");
        return {true, "ok"};
    }

    case kSpeciesInkCloud: {
        const auto *traits = caster.activeSpeciesTraits();
        if (!traits || !traits->hasInkCloud) {
            return {false, "unavailable"};
        }
        caster.syncSpeciesPools();
        if (!cheat && !caster.spendCharge(sw5e::kSpeciesInkCloudPoolId, 1)) {
            game.floatingText().addMessage(caster, "Requires Long Rest");
            return {false, "no_charges"};
        }
        const float facing = caster.getFacing();
        glm::vec2 forwardXY(-std::sin(facing), std::cos(facing));
        if (target && target.get() != &caster) {
            glm::vec2 delta(target->position().x - caster.position().x,
                            target->position().y - caster.position().y);
            const float len = glm::length(delta);
            if (len > 0.01f) {
                forwardXY = delta / len;
            }
        }
        const int dc = sw5e::saveDC(
            caster.attributes().getAggregateLevel(),
            caster.getEffectiveAbilityModifier(Ability::Constitution));
        std::vector<std::shared_ptr<Creature>> victims;
        for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
            auto foe = std::static_pointer_cast<Creature>(obj);
            if (!foe || foe->isDead() || foe->plotFlag() ||
                !isEnemyBetween(game, caster, *foe)) {
                continue;
            }
            const float dist = glm::distance(caster.position(), foe->position());
            if (dist > sw5e::kSpeciesInkCloudRangeMeters) {
                continue;
            }
            if (closedDoorBlocksSegment(*area, caster.position(), foe->position())) {
                continue;
            }
            if (foe.get() != target.get() && dist > 0.05f) {
                const glm::vec2 dir = glm::normalize(glm::vec2(
                    foe->position().x - caster.position().x,
                    foe->position().y - caster.position().y));
                if (glm::dot(forwardXY, dir) < 0.5f) {
                    continue; // outside 120-degree front cone (half-angle 60 deg)
                }
            }
            victims.push_back(std::move(foe));
        }
        int blinded = 0;
        for (const auto &foe : victims) {
            if (foe->hasEffectImmunity(ImmunityType::Blindness, &caster)) {
                addEffectImmunityFeedback(game, &caster, *foe, ImmunityType::Blindness);
                continue;
            }
            if (!foe->rollSavingThrowVersus(
                    static_cast<int>(sw5e::SaveKind::Fortitude),
                    dc,
                    SavingThrowType::None,
                    &caster,
                    CcCategory::None,
                    false,
                    0,
                    spellId)) {
                removeEffectsBySpellId(*foe, kSpeciesInkCloud);
                applyTaggedTempEffect(
                    *foe,
                    casterPtr,
                    kSpeciesInkCloud,
                    std::make_shared<BlindEffect>(),
                    sw5e::kSpeciesInkCloudDurationSeconds);
                game.floatingText().addMessage(*foe, "BLINDED!");
                ++blinded;
            }
        }
        addCombatFlashRing(
            game,
            "race5_inkcloud_" + std::to_string(caster.id()),
            caster.position() + glm::vec3(forwardXY.x * 1.5f, forwardXY.y * 1.5f, 0.0f),
            sw5e::kSpeciesInkCloudRangeMeters,
            glm::vec3(0.20f, 0.25f, 0.55f),
            0.55f);
        game.floatingText().addMessage(caster, "INK CLOUD!");
        emitHostLog(
            game,
            &caster,
            target.get(),
            caster.name() + " sprays Ink Cloud (3 m cone, DC " + std::to_string(dc) +
                ": " + std::to_string(blinded) + "/" + std::to_string(victims.size()) + " blinded 6 s)");
        return {true, "ok"};
    }

    case kSpeciesFearsomeRoar: {
        const auto *traits = caster.activeSpeciesTraits();
        if (!traits || !traits->hasFearsomeRoar) {
            return {false, "unavailable"};
        }
        caster.syncSpeciesPools();
        if (!cheat && !caster.spendCharge(sw5e::kSpeciesFearsomeRoarPoolId, 1)) {
            game.floatingText().addMessage(caster, "Requires Long Rest");
            return {false, "no_charges"};
        }
        const int roarStat = std::max(
            caster.getEffectiveAbilityModifier(Ability::Constitution),
            caster.getEffectiveAbilityModifier(Ability::Charisma));
        const int dc = sw5e::saveDC(caster.attributes().getAggregateLevel(), roarStat);
        auto tgtCreature = target ? std::dynamic_pointer_cast<Creature>(target) : nullptr;
        std::vector<std::shared_ptr<Creature>> victims;
        const glm::vec3 center = (tgtCreature && tgtCreature.get() != &caster)
                                     ? tgtCreature->position()
                                     : caster.position();
        const float radius = (tgtCreature && tgtCreature.get() != &caster) ? 3.5f : sw5e::kSpeciesRangeMeters;
        for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
            auto foe = std::static_pointer_cast<Creature>(obj);
            if (!foe || foe->isDead() || foe->plotFlag() ||
                !isEnemyBetween(game, caster, *foe)) {
                continue;
            }
            const bool isPrimary = (tgtCreature && foe.get() == tgtCreature.get());
            if (!isPrimary && glm::distance(center, foe->position()) > radius) {
                continue;
            }
            if (glm::distance(caster.position(), foe->position()) > sw5e::kSpeciesRangeMeters + 0.5f) {
                continue;
            }
            if (closedDoorBlocksSegment(*area, caster.position(), foe->position())) {
                continue;
            }
            victims.push_back(std::move(foe));
        }
        int feared = 0;
        for (const auto &foe : victims) {
            if (foe->hasEffectImmunity(ImmunityType::Fear, &caster) ||
                foe->hasEffectImmunity(ImmunityType::MindSpells, &caster)) {
                addEffectImmunityFeedback(game, &caster, *foe, ImmunityType::Fear);
                continue;
            }
            if (!foe->rollSavingThrowVersus(
                    static_cast<int>(sw5e::SaveKind::Will),
                    dc,
                    SavingThrowType::Fear,
                    &caster,
                    CcCategory::Fear,
                    false,
                    0,
                    spellId)) {
                removeEffectsBySpellId(*foe, kSpeciesFearsomeRoar);
                applyTaggedTempEffect(
                    *foe,
                    casterPtr,
                    kSpeciesFearsomeRoar,
                    std::make_shared<HorrifiedEffect>(),
                    sw5e::kSpeciesFearsomeRoarDurationSeconds);
                game.floatingText().addMessage(*foe, "FRIGHTENED!");
                ++feared;
            }
        }
        addCombatFlashRing(
            game,
            "race5_roar_" + std::to_string(caster.id()),
            center,
            radius,
            glm::vec3(0.85f, 0.20f, 0.20f),
            0.55f);
        game.floatingText().addMessage(caster, "FEARSOME ROAR!");
        emitHostLog(
            game,
            &caster,
            tgtCreature.get(),
            caster.name() + " lets out a Fearsome Roar (DC " + std::to_string(dc) +
                ": " + std::to_string(feared) + "/" + std::to_string(victims.size()) + " frightened 6 s)");
        return {true, "ok"};
    }

    case kSpeciesVenomousClaws: {
        const auto *traits = caster.activeSpeciesTraits();
        if (!traits || !traits->hasVenomousClaws) {
            return {false, "unavailable"};
        }
        auto tgtCreature = target ? std::dynamic_pointer_cast<Creature>(target) : nullptr;
        if (!tgtCreature || tgtCreature->isDead() || tgtCreature->plotFlag() ||
            !isEnemyBetween(game, caster, *tgtCreature)) {
            tgtCreature.reset();
            float bestDist = std::numeric_limits<float>::infinity();
            for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
                auto cand = std::static_pointer_cast<Creature>(obj);
                if (!cand || cand->isDead() || cand->plotFlag() ||
                    !isEnemyBetween(game, caster, *cand)) {
                    continue;
                }
                const float d = glm::distance(caster.position(), cand->position());
                if (d <= sw5e::kSpeciesVenomClawsRangeMeters && d < bestDist &&
                    !closedDoorBlocksSegment(*area, caster.position(), cand->position())) {
                    bestDist = d;
                    tgtCreature = std::move(cand);
                }
            }
        }
        if (!tgtCreature) {
            game.floatingText().addMessage(caster, "No Hostile Target");
            return {false, "invalid_target"};
        }
        if (glm::distance(caster.position(), tgtCreature->position()) > sw5e::kSpeciesVenomClawsRangeMeters) {
            return {false, "out_of_range"};
        }
        if (closedDoorBlocksSegment(*area, caster.position(), tgtCreature->position())) {
            return {false, "blocked_by_door"};
        }
        caster.syncSpeciesPools();
        if (!cheat && !caster.spendCharge(sw5e::kSpeciesVenomousClawsPoolId, 1)) {
            game.floatingText().addMessage(caster, "Requires Short Rest");
            return {false, "no_charges"};
        }
        caster.face(*tgtCreature);
        const int strMod = caster.getEffectiveAbilityModifier(Ability::Strength);
        const int dexMod = caster.getEffectiveAbilityModifier(Ability::Dexterity);
        const int clawDmg = std::max(1, randomInt(1, 4) + std::max(strMod, dexMod));
        auto dmg = std::make_shared<DamageEffect>(clawDmg, DamageType::Slashing, DamagePower::Normal);
        dmg->setSaveFacingCreator(casterPtr);
        dmg->setSaveFacingSpellId(spellId);
        tgtCreature->applyEffect(std::move(dmg), DurationType::Instant);

        const int conMod = caster.getEffectiveAbilityModifier(Ability::Constitution);
        const int dc = sw5e::saveDC(level, conMod);
        bool poisoned = false;
        bool immune = false;
        if (!tgtCreature->isDead()) {
            if (tgtCreature->hasEffectImmunity(ImmunityType::Poison, &caster)) {
                addEffectImmunityFeedback(game, &caster, *tgtCreature, ImmunityType::Poison);
                immune = true;
            } else {
                PoisonProfile profile;
                profile.saveDC = dc;
                profile.duration = sw5e::kSpeciesVenomClawsDurationSeconds;
                profile.period = sw5e::kSpeciesVenomClawsPeriodSeconds;
                profile.hitPointDamage = std::max(2, sw5e::proficiencyBonus(level));
                removeEffectsBySpellId(*tgtCreature, kSpeciesVenomousClaws);
                applyTaggedTempEffect(
                    *tgtCreature,
                    casterPtr,
                    kSpeciesVenomousClaws,
                    std::make_shared<PoisonEffect>(Poison::DamageAverage, profile),
                    sw5e::kSpeciesVenomClawsDurationSeconds);
                poisoned = hasTaggedEffect(*tgtCreature, kSpeciesVenomousClaws, caster.id());
                game.floatingText().addMessage(*tgtCreature, poisoned ? "POISONED!" : "RESISTED!");
            }
        }
        addCombatFlashRing(
            game,
            "race6_claws_" + std::to_string(caster.id()),
            tgtCreature->position(),
            1.2f,
            glm::vec3(0.20f, 0.85f, 0.35f),
            0.45f);
        game.floatingText().addMessage(caster, "VENOMOUS CLAWS!");
        emitHostLog(
            game,
            &caster,
            tgtCreature.get(),
            caster.name() + " slashes " + tgtCreature->name() + " with Venomous Claws for " +
                std::to_string(clawDmg) + " damage (" +
                (immune ? "poison immune" : (poisoned ? "poisoned DC " + std::to_string(dc) : "resisted DC " + std::to_string(dc))) + ")");
        return {true, "ok"};
    }

    default:
        return {false, "unknown"};
    }
}

void tickKoltoDispenserZone(Game &game, Creature &caster, float dt) {
    auto &zone = caster.koltoDispenserZone();
    if (!zone.active) {
        return;
    }
    if (caster.isDead() || caster.isDebilitated() || caster.concentrationSpellId() != kGadgetKoltoDispenser) {
        caster.clearKoltoDispenserZone();
        return;
    }
    const float step = std::max(0.0f, dt);
    zone.remainingSeconds = std::max(0.0f, zone.remainingSeconds - step);
    zone.pulseTimer += step;
    if (zone.healsRemaining > 0 && zone.pulseTimer >= sw5e::kGadgetKoltoPulseIntervalSeconds) {
        zone.pulseTimer -= sw5e::kGadgetKoltoPulseIntervalSeconds;
        auto module = game.module();
        auto area = module ? module->area() : nullptr;
        if (area) {
            int rawHeal = 0;
            for (int d = 0; d < zone.diceCount; ++d) {
                rawHeal += randomInt(1, 6);
            }
            const int maxPossible = zone.diceCount * 6;
            auto casterPtr = game.getObjectById(caster.id());
            for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
                auto ally = std::static_pointer_cast<Creature>(obj);
                if (!ally || ally->isDead() || ally->isReplicaDowned() ||
                    ally->racialType() == RacialType::Droid ||
                    !isCoopAllyOf(game, caster, *ally)) {
                    continue;
                }
                if (glm::distance(zone.center, ally->position()) > sw5e::kGadgetKoltoRadiusMeters) {
                    continue;
                }
                if (closedDoorBlocksSegment(*area, zone.center, ally->position())) {
                    continue;
                }
                const int healAmt = ally->hasBeaconOfHope() ? maxPossible : rawHeal;
                auto heal = std::make_shared<HealEffect>(healAmt, maxPossible);
                heal->setSaveFacingCreator(casterPtr);
                heal->setSaveFacingSpellId(kGadgetKoltoDispenser);
                ally->applyEffect(std::move(heal), DurationType::Instant);
            }
            addCombatFlashRing(
                game,
                "gear1_kolto_" + std::to_string(caster.id()),
                zone.center,
                sw5e::kGadgetKoltoRadiusMeters,
                glm::vec3(0.20f, 0.90f, 0.45f),
                0.55f);
        }
        --zone.healsRemaining;
    }
    if (zone.healsRemaining <= 0 || zone.remainingSeconds <= 0.0f) {
        caster.clearKoltoDispenserZone();
        if (caster.concentrationSpellId() == kGadgetKoltoDispenser) {
            caster.endConcentration(nullptr);
        }
    }
}

bool grantAllyFreeAttack(
    Game &game,
    Creature &ally,
    Object &target,
    int bonusDamage,
    const std::string &sourceLabel) {
    auto module = game.module();
    auto area = module ? module->area() : nullptr;
    if (!area) {
        return false;
    }
    if (ally.isDead() || ally.isDebilitated() || ally.isShocked() || target.isDead() || target.plotFlag() ||
        ally.id() == target.id()) {
        return false;
    }
    if (!inWeaponReach(ally, target) || closedDoorBlocksSegment(*area, ally.position(), target.position())) {
        return false;
    }
    if (!ally.tryConsumeReaction(&target, false)) {
        return false;
    }
    ally.face(target);
    AttackBuffer buffer;
    buffer.addReactionAttack(ally, target, std::max(0, bonusDamage));
    buffer.resolve(ally, target);
    buffer.signal(game, game.services(), ally, target);
    if (hasRangedWeaponEquipped(ally)) {
        if (auto *coop = game.coop(); coop && coop->isHost()) {
            coop->onProjectileFired(
                ally,
                target,
                false,
                !isAttackSuccessful(buffer.result()));
        }
    }
    if (!sourceLabel.empty()) {
        game.floatingText().addMessage(ally, sourceLabel);
    }
    return true;
}

void applyArmedManeuverOnHit(
    Game &game,
    Creature &attacker,
    Object &target,
    int attackTotal,
    int rawD20,
    int damageFlags,
    bool ranged) {
    if (attacker.isDead() || dynamic_cast<Creature *>(&target) == nullptr) {
        return;
    }
    const int maneuver = attacker.armedManeuver();
    if (maneuver <= 0) {
        return;
    }
    if ((maneuver == kSweepingAttack && ranged) || (maneuver == kPenetratingShot && !ranged)) {
        return;
    }
    const int martial = attacker.superiorityMartialLevel();
    const auto *pool = attacker.chargePool(sw5e::kSuperiorityPoolId);
    if (!pool || pool->current < 1 || sw5e::superiorityDieCount(martial) <= 0) {
        attacker.consumeArmedManeuver();
        return;
    }
    auto module = game.module();
    auto area = module ? module->area() : nullptr;
    if (!area) {
        return;
    }
    attacker.consumeArmedManeuver();
    attacker.spendCharge(sw5e::kSuperiorityPoolId, 1);
    attacker.recordLandedManeuver(maneuver, target.id());

    const int dieSides = sw5e::superiorityDieSides(martial);
    const int dieRoll = sw5e::rollSuperiorityDie(martial);
    auto attackerPtr = game.getObjectById(attacker.id());
    if (attackerPtr.get() != &attacker) {
        attackerPtr.reset();
    }
    auto *tgtCreature = dynamic_cast<Creature *>(&target);

    switch (maneuver) {
    case kDistractingBlow: {
        dealBonusManeuverDamage(attacker, attackerPtr, target, dieRoll, damageFlags);
        if (tgtCreature && !tgtCreature->isDead()) {
            tgtCreature->markDistracted(attacker.id(), sw5e::kDistractingBlowDurationSeconds);
            game.floatingText().addMessage(*tgtCreature, "DISTRACTED");
        }
        emitHostLog(
            game,
            &attacker,
            &target,
            attacker.name() + "'s Distracting Blow hits " + target.name() + " (rolled " +
                std::to_string(dieRoll) + "/d" + std::to_string(dieSides) + ", next ally has Advantage)" +
                remainingDiceSuffix(attacker));
        break;
    }

    case kTripAttack: {
        dealBonusManeuverDamage(attacker, attackerPtr, target, dieRoll, damageFlags);
        const int dc = attacker.maneuverSaveDC(true);
        std::string outcome = "target dead/plot";
        if (tgtCreature && !tgtCreature->isDead() && !tgtCreature->plotFlag()) {
            if (!tgtCreature->isLargeOrSmaller()) {
                outcome = "immune (Huge)";
            } else if (tgtCreature->hasEffectImmunity(ImmunityType::Knockdown, &attacker)) {
                addEffectImmunityFeedback(game, &attacker, *tgtCreature, ImmunityType::Knockdown);
                outcome = "immune (Knockdown)";
            } else if (tgtCreature->rollSavingThrowVersus(
                           1 /* Fortitude */,
                           dc,
                           SavingThrowType::None,
                           &attacker,
                           CcCategory::Knockdown,
                           false)) {
                outcome = "Fortitude saved";
            } else {
                removeEffectsBySpellId(*tgtCreature, kTripAttack);
                applyTaggedTempEffect(*tgtCreature, attackerPtr, kTripAttack, std::make_shared<KnockdownEffect>(), 3.0f);
                game.floatingText().addMessage(*tgtCreature, "TRIPPED!");
                outcome = "knocked prone";
            }
        }
        emitHostLog(
            game,
            &attacker,
            &target,
            attacker.name() + "'s Trip Attack hits " + target.name() + " (rolled " +
                std::to_string(dieRoll) + "/d" + std::to_string(dieSides) + ", DC " + std::to_string(dc) + ": " + outcome + ")" +
                remainingDiceSuffix(attacker));
        break;
    }

    case kPushingAttack: {
        dealBonusManeuverDamage(attacker, attackerPtr, target, dieRoll, damageFlags);
        const int dc = attacker.maneuverSaveDC(true);
        std::string outcome = "target dead/plot";
        if (tgtCreature && !tgtCreature->isDead() && !tgtCreature->plotFlag()) {
            if (!tgtCreature->isLargeOrSmaller()) {
                outcome = "immune (Huge)";
            } else if (tgtCreature->hasEffectImmunity(ImmunityType::Knockdown, &attacker)) {
                addEffectImmunityFeedback(game, &attacker, *tgtCreature, ImmunityType::Knockdown);
                outcome = "immune (Knockdown)";
            } else if (tgtCreature->rollSavingThrowVersus(
                           1 /* Fortitude */,
                           dc,
                           SavingThrowType::None,
                           &attacker,
                           CcCategory::Knockdown,
                           true)) {
                outcome = "Fortitude saved";
            } else {
                glm::vec2 away(tgtCreature->position().x - attacker.position().x, tgtCreature->position().y - attacker.position().y);
                if (glm::length(away) <= 1e-3f) {
                    float facing = attacker.getFacing();
                    away = glm::vec2(-std::sin(facing), std::cos(facing));
                }
                tgtCreature->startKnockback(glm::normalize(away), sw5e::kPushingDistanceMeters, false);
                game.floatingText().addMessage(*tgtCreature, "PUSHED!");
                outcome = "pushed";
            }
        }
        emitHostLog(
            game,
            &attacker,
            &target,
            attacker.name() + "'s Pushing Attack hits " + target.name() + " (rolled " +
                std::to_string(dieRoll) + "/d" + std::to_string(dieSides) + ", DC " + std::to_string(dc) + ": " + outcome + ")" +
                remainingDiceSuffix(attacker));
        break;
    }

    case kMenacingAttack: {
        dealBonusManeuverDamage(attacker, attackerPtr, target, dieRoll, damageFlags);
        const int dc = attacker.maneuverSaveDC(false);
        std::string outcome = "target dead/plot";
        if (tgtCreature && !tgtCreature->isDead() && !tgtCreature->plotFlag()) {
            if (tgtCreature->hasEffectImmunity(ImmunityType::Fear, &attacker)) {
                addEffectImmunityFeedback(game, &attacker, *tgtCreature, ImmunityType::Fear);
                outcome = "immune (Fear)";
            } else if (tgtCreature->rollSavingThrowVersus(3 /* Will */, dc, SavingThrowType::Fear, &attacker)) {
                outcome = "Will saved";
            } else {
                removeEffectsBySpellId(*tgtCreature, kMenacingAttack);
                applyTaggedTempEffect(
                    *tgtCreature,
                    attackerPtr,
                    kMenacingAttack,
                    std::make_shared<FrightenedEffect>(),
                    sw5e::kMenacingDurationSeconds);
                game.floatingText().addMessage(*tgtCreature, "MENACED!");
                outcome = "Frightened";
            }
        }
        emitHostLog(
            game,
            &attacker,
            &target,
            attacker.name() + "'s Menacing Attack hits " + target.name() + " (rolled " +
                std::to_string(dieRoll) + "/d" + std::to_string(dieSides) + ", DC " + std::to_string(dc) + ": " + outcome + ")" +
                remainingDiceSuffix(attacker));
        break;
    }

    case kSweepingAttack: {
        std::shared_ptr<Creature> swept;
        float bestDist = std::numeric_limits<float>::infinity();
        for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
            auto foe = std::static_pointer_cast<Creature>(obj);
            if (!foe || foe.get() == &target || foe->isDead() || foe->plotFlag() ||
                !isEnemyBetween(game, attacker, *foe)) {
                continue;
            }
            float dTarget = glm::distance(target.position(), foe->position());
            float dAttacker = glm::distance(attacker.position(), foe->position());
            if (dTarget > sw5e::kSweepingRangeMeters || dAttacker > 4.5f) {
                continue;
            }
            if (closedDoorBlocksSegment(*area, target.position(), foe->position()) ||
                closedDoorBlocksSegment(*area, attacker.position(), foe->position())) {
                continue;
            }
            if (dTarget < bestDist) {
                bestDist = dTarget;
                swept = foe;
            }
        }
        if (!swept) {
            emitHostLog(
                game,
                &attacker,
                &target,
                attacker.name() + "'s Sweeping Attack rolled " + std::to_string(dieRoll) + "/d" +
                    std::to_string(dieSides) + " (no adjacent enemy)" + remainingDiceSuffix(attacker));
            break;
        }
        const int secDef = swept->getDefense(&attacker, damageFlags);
        const bool secHits = (rawD20 == 20) || (rawD20 != 1 && attackTotal >= secDef);
        if (secHits) {
            dealBonusManeuverDamage(attacker, attackerPtr, *swept, dieRoll, damageFlags);
            hitvisuals::presentOn(game, game.services(), hitvisuals::kSparksMelee, *swept);
            game.floatingText().addMessage(*swept, "SWEEPING STRIKE");
        }
        emitHostLog(
            game,
            &attacker,
            swept.get(),
            attacker.name() + "'s Sweeping Attack " + std::string(secHits ? "cleaves " : "misses ") +
                swept->name() + " (rolled " + std::to_string(dieRoll) + "/d" + std::to_string(dieSides) + ", " +
                std::to_string(attackTotal) + " vs Def " + std::to_string(secDef) + ")" +
                remainingDiceSuffix(attacker));
        break;
    }

    case kPenetratingShot: {
        glm::vec2 rayXY(target.position().x - attacker.position().x, target.position().y - attacker.position().y);
        float targetAlong = glm::length(rayXY);
        glm::vec2 dirXY = targetAlong > 1e-4f
                              ? (rayXY / targetAlong)
                              : glm::vec2(-std::sin(attacker.getFacing()), std::cos(attacker.getFacing()));
        struct LineCandidate {
            float along {0.0f};
            std::shared_ptr<Creature> foe;
        };
        std::vector<LineCandidate> line;
        for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
            auto foe = std::static_pointer_cast<Creature>(obj);
            if (!foe || foe.get() == &target || foe->isDead() || foe->plotFlag() ||
                !isEnemyBetween(game, attacker, *foe)) {
                continue;
            }
            glm::vec2 rel(foe->position().x - attacker.position().x, foe->position().y - attacker.position().y);
            float along = glm::dot(rel, dirXY) - targetAlong;
            if (along < 0.1f || along > sw5e::kPenetratingRangeMeters) {
                continue;
            }
            float lateral = std::abs(rel.x * (-dirXY.y) + rel.y * dirXY.x);
            if (lateral > 1.25f) {
                continue;
            }
            line.push_back(LineCandidate {along, foe});
        }
        std::sort(line.begin(), line.end(), [](const LineCandidate &a, const LineCandidate &b) {
            return a.along < b.along;
        });
        int penetrated = 0;
        int considered = 0;
        glm::vec3 segStart = target.position();
        for (const auto &cand : line) {
            if (closedDoorBlocksSegment(*area, segStart, cand.foe->position())) {
                break;
            }
            const int secDef = cand.foe->getDefense(&attacker, damageFlags);
            const bool secHits = (rawD20 == 20) || (rawD20 != 1 && attackTotal >= secDef);
            if (secHits) {
                dealBonusManeuverDamage(attacker, attackerPtr, *cand.foe, dieRoll, damageFlags);
                hitvisuals::presentOn(game, game.services(), hitvisuals::kBlasterDeflection, *cand.foe);
                game.floatingText().addMessage(*cand.foe, "PENETRATING SHOT");
                ++penetrated;
            }
            emitHostLog(
                game,
                &attacker,
                cand.foe.get(),
                attacker.name() + "'s Penetrating Shot " +
                    std::string(secHits ? "pierces " : "misses ") + cand.foe->name() + " (rolled " +
                    std::to_string(dieRoll) + "/d" + std::to_string(dieSides) + ", " +
                    std::to_string(attackTotal) + " vs Def " + std::to_string(secDef) + ")" +
                    remainingDiceSuffix(attacker));
            segStart = cand.foe->position();
            if (++considered >= 2 || penetrated >= 2) {
                break;
            }
        }
        if (considered == 0) {
            emitHostLog(
                game,
                &attacker,
                &target,
                attacker.name() + "'s Penetrating Shot rolled " + std::to_string(dieRoll) + "/d" +
                    std::to_string(dieSides) + " (no lined-up target)" + remainingDiceSuffix(attacker));
        }
        break;
    }

    default:
        break;
    }
}

void tryTriggerMissReaction(
    Game &game,
    Creature &attacker,
    Creature &defender,
    bool ranged) {
    if (defender.isDead() || attacker.isDead() || attacker.plotFlag() || &attacker == &defender) {
        return;
    }
    if (!defender.reactionReady()) {
        return;
    }
    const int expectedSpell = ranged ? kReturnFire : kRiposte;
    if (!defender.isReactionManeuverReady(expectedSpell)) {
        return;
    }
    if (ranged && !hasRangedWeaponEquipped(defender)) {
        return;
    }
    if (!ranged && hasRangedWeaponEquipped(defender)) {
        return;
    }
    const int martial = defender.superiorityMartialLevel();
    const auto *pool = defender.chargePool(sw5e::kSuperiorityPoolId);
    if (!pool || pool->current < 1 || sw5e::superiorityDieCount(martial) <= 0) {
        return;
    }
    const int dieSides = sw5e::superiorityDieSides(martial);
    const int dieRoll = sw5e::rollSuperiorityDie(martial);
    if (!grantAllyFreeAttack(game, defender, attacker, dieRoll, ranged ? "RETURN FIRE" : "RIPOSTE")) {
        return;
    }
    defender.spendCharge(sw5e::kSuperiorityPoolId, 1);
    defender.clearReactionManeuver();
    emitHostLog(
        game,
        &defender,
        &attacker,
        defender.name() + " triggers " + std::string(ranged ? "Return Fire" : "Riposte") +
            " vs " + attacker.name() + " (rolled " + std::to_string(dieRoll) + "/d" + std::to_string(dieSides) + ")" +
            remainingDiceSuffix(defender));
}

bool grantBonusAttackOnCritOrKill(
    Game &game,
    Creature &attacker,
    Object &triggerTarget,
    bool meleeOnly,
    const std::string &sourceLabel) {
    auto module = game.module();
    auto area = module ? module->area() : nullptr;
    if (!area || attacker.isDead() || attacker.isDebilitated() || !attacker.critKillBonusAttackReady()) {
        return false;
    }
    if (meleeOnly && hasRangedWeaponEquipped(attacker)) {
        return false;
    }
    Object *chosen = nullptr;
    if (&triggerTarget != &attacker &&
        !triggerTarget.isDead() &&
        !triggerTarget.plotFlag() &&
        inWeaponReach(attacker, triggerTarget) &&
        !closedDoorBlocksSegment(*area, attacker.position(), triggerTarget.position())) {
        if (auto *tc = dynamic_cast<Creature *>(&triggerTarget); !tc || isEnemyBetween(game, attacker, *tc)) {
            chosen = &triggerTarget;
        }
    }
    std::shared_ptr<Creature> fallbackEnemy;
    if (!chosen) {
        fallbackEnemy = findAllyTargetEnemy(game, *area, attacker);
        chosen = fallbackEnemy.get();
    }
    if (!chosen || !attacker.tryConsumeCritKillBonusAttack()) {
        return false;
    }
    attacker.face(*chosen);
    AttackBuffer buffer;
    buffer.addBonusAttack(attacker, *chosen);
    buffer.resolve(attacker, *chosen);
    buffer.signal(game, game.services(), attacker, *chosen);
    if (hasRangedWeaponEquipped(attacker)) {
        if (auto *coop = game.coop(); coop && coop->isHost()) {
            coop->onProjectileFired(
                attacker,
                *chosen,
                false,
                !isAttackSuccessful(buffer.result()));
        }
    }
    if (!sourceLabel.empty()) {
        game.floatingText().addMessage(attacker, sourceLabel);
    }
    emitHostLog(
        game,
        &attacker,
        chosen,
        attacker.name() + " gains a bonus attack (" +
            (sourceLabel.empty() ? std::string("Crit/Kill") : sourceLabel) + ")");
    return true;
}

void onCreatureDroppedToZeroHp(Game &game, Creature &fallen) {
    auto module = game.module();
    auto area = module ? module->area() : nullptr;
    if (!area) {
        return;
    }
    const float maxDist2 = sw5e::kFanaticTempHpRangeMeters * sw5e::kFanaticTempHpRangeMeters;
    for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
        auto other = std::static_pointer_cast<Creature>(obj);
        if (!other || other.get() == &fallen || other->isDead()) {
            continue;
        }
        if (fallen.getSquareDistanceTo(*other) > maxDist2) {
            continue;
        }
        if (!other->hasEffectiveFeat(static_cast<FeatType>(kFeatFanatic))) {
            continue;
        }
        const int conMod = other->getEffectiveAbilityModifier(Ability::Constitution);
        const int tempHp = std::max(1, randomInt(1, 4) + conMod);
        const int prevTemp = other->temporaryHitPoints();
        auto creatorPtr = game.getObjectById(other->id());
        if (creatorPtr.get() != other.get()) {
            creatorPtr.reset();
        }
        // Pass -1 (UINT32_MAX) instead of kFeatFanatic (315) so Fanatic Temp HP never aliases kPushingAttack.
        applyTaggedTempEffect(
            *other,
            creatorPtr,
            -1,
            std::make_shared<TemporaryHitPointsEffect>(tempHp),
            sw5e::kFanaticTempHpDurationSeconds);
        if (other->temporaryHitPoints() > prevTemp) {
            game.floatingText().addMessage(*other, "FANATIC (+" + std::to_string(tempHp) + " Temp HP)");
            emitHostLog(
                game,
                other.get(),
                &fallen,
                other->name() + " gains +" + std::to_string(tempHp) +
                    " Temp HP from Fanatic (" + fallen.name() + " dropped to 0 HP)");
        }
    }
}

void tryTriggerDefenseMasteryShove(Game &game, Creature &attacker, Creature &defender) {
    if (attacker.isDead() || attacker.plotFlag() || defender.isDead() || &attacker == &defender ||
        !isEnemyBetween(game, defender, attacker)) {
        return;
    }
    if (!defender.hasEffectiveFeat(static_cast<FeatType>(kFeatMasteryDefense)) ||
        !defender.isWearingMediumOrHeavyArmor()) {
        return;
    }
    if (!defender.tryConsumeReaction(&attacker, false)) {
        return;
    }
    const int dc = defender.maneuverSaveDC(true);
    std::string outcome;
    if (!attacker.isLargeOrSmaller()) {
        outcome = "immune (Huge)";
    } else if (attacker.hasEffectImmunity(ImmunityType::Knockdown, &defender)) {
        addEffectImmunityFeedback(game, &defender, attacker, ImmunityType::Knockdown);
        outcome = "immune (Knockdown)";
    } else if (attacker.rollSavingThrowVersus(
                   1 /* Fortitude */,
                   dc,
                   SavingThrowType::None,
                   &defender,
                   CcCategory::Knockdown,
                   true)) {
        outcome = "Fortitude saved";
    } else {
        glm::vec2 away(attacker.position().x - defender.position().x, attacker.position().y - defender.position().y);
        if (glm::length(away) <= 1e-3f) {
            float facing = defender.getFacing();
            away = glm::vec2(-std::sin(facing), std::cos(facing));
        }
        attacker.startKnockback(glm::normalize(away), sw5e::kDefenseMasteryShoveMeters, false);
        game.floatingText().addMessage(attacker, "SHOVED!");
        outcome = "shoved 3m";
    }
    emitHostLog(
        game,
        &defender,
        &attacker,
        defender.name() + " Defense Mastery shove vs " + attacker.name() +
            " (DC " + std::to_string(dc) + ": " + outcome + ")");
}

void clearProjectedGuardianAuras(Game &game, Creature &guardian) {
    guardian.clearGuardianAuraMembers();
    guardian.setGuardianAuraProjected(false);
    guardian.setGuardianGuardTarget(0);
    guardian.clearGuardianAuraVisual();
    if (auto *coop = game.coop(); coop && coop->isHost()) {
        coop->hostBroadcastGuardianAuraVisual(guardian, false);
    }
    auto module = game.module();
    auto area = module ? module->area() : nullptr;
    if (!area) {
        return;
    }
    for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
        if (!obj) {
            continue;
        }
        for (int32_t tag : {kAuraConvictionTag, kAuraHatredTag, kAuraPresenceTag, kAuraWardingTag}) {
            removeEffectsBySpellIdFromCreator(*obj, tag, guardian.id());
        }
    }
}

namespace {

class GuardianAuraTagEffect final : public VisualEffect {
public:
    GuardianAuraTagEffect(int bonus, ServicesView &services) :
        VisualEffect(-1, false, services) {
        setSaveFacingInteger(1, bonus);
    }
};

} // namespace

void updateGuardianAurasForCreature(Game &game, Creature &guardian) {
    auto *coop = game.coop();
    if (coop && coop->isClient()) {
        return;
    }
    if (!guardian.hasActiveGuardianAura()) {
        if (guardian.guardianAuraProjected()) {
            clearProjectedGuardianAuras(game, guardian);
        }
        return;
    }
    auto module = game.module();
    auto area = module ? module->area() : nullptr;
    if (!area) {
        return;
    }

    const int gLevel = guardianLineLevel(guardian.attributes());
    const float radius = std::min(sw5e::guardianAuraRadiusMeters(gLevel), sw5e::kGuardianAuraNearTierCapMeters);
    if (radius <= 0.0f) {
        if (guardian.guardianAuraProjected()) {
            clearProjectedGuardianAuras(game, guardian);
        }
        return;
    }

    guardian.setGuardianAuraProjected(true);
    if (coop) {
        coop->hostBroadcastGuardianAuraVisual(guardian, true);
    }

    const bool hasConquest = guardian.hasEffectiveFeat(static_cast<FeatType>(kFeatAuraConquest));
    const bool hasConviction = guardian.hasEffectiveFeat(static_cast<FeatType>(kFeatAuraConviction));
    const bool hasHatred = guardian.hasEffectiveFeat(static_cast<FeatType>(kFeatAuraHatred));
    const bool hasPresence = guardian.hasEffectiveFeat(static_cast<FeatType>(kFeatAuraPresence));
    const bool hasVigor = guardian.hasEffectiveFeat(static_cast<FeatType>(kFeatAuraVigor));
    const bool hasWarding = guardian.hasEffectiveFeat(static_cast<FeatType>(kFeatAuraWarding));

    const int hatredBonus = sw5e::guardianHatredDamageBonus(guardian.getEffectiveAbilityModifier(Ability::Charisma));
    const int presenceBonus = sw5e::guardianPresenceSaveBonus(guardian.getEffectiveAbilityModifier(Ability::Wisdom));
    const int vigorHp = sw5e::guardianVigorTempHp(
        guardian.getEffectiveAbilityModifier(Ability::Wisdom),
        guardian.getEffectiveAbilityModifier(Ability::Charisma));
    const int conquestDmg = sw5e::guardianConquestDamage(gLevel);

    auto guardianPtr = game.getObjectById(guardian.id());
    std::set<uint32_t> nextMembers;
    const auto creatures = area->getObjectsByType(ObjectType::Creature);

    auto notifyEntry = [&](Creature &ally, const std::string &label) {
        game.floatingText().addMessage(ally, label);
        if (coop) {
            coop->hostBroadcastAuraFloatingText(ally, label);
        }
    };

    for (const auto &obj : creatures) {
        auto cand = std::static_pointer_cast<Creature>(obj);
        if (!cand || !cand->isRuntimeLive()) {
            continue;
        }
        const bool alive = !cand->isDead() && !cand->isReplicaDowned();
        const bool inRadius = alive && glm::distance(guardian.position(), cand->position()) <= radius;

        // Conquest targets frightened enemies of this guardian only (including LinkEffects-wrapped); never affects allies.
        if (hasConquest && inRadius && !cand->plotFlag() && isEnemyBetween(game, guardian, *cand)) {
            bool frightenedOfGuardian = false;
            for (const EffectInstance *appliedPtr : cand->flatEffects()) {
                const EffectInstance &applied = *appliedPtr;
                if (!applied.hasLiveRuntimeSource()) {
                    continue;
                }
                const EffectType et = applied.type();
                if (et != EffectType::Frightened &&
                    et != EffectType::Horrified &&
                    et != EffectType::CutSceneHorrified) {
                    continue;
                }
                auto bound = applied.boundCreator();
                const uint32_t effCreator = bound ? bound->id() : applied.creatorId;
                if (effCreator == guardian.id()) {
                    frightenedOfGuardian = true;
                    break;
                }
            }
            if (frightenedOfGuardian) {
                cand->applySlowedLevels(4, sw5e::kRoundSeconds, guardianPtr);
                int delta = cand->consumeConquestAuraDelta(conquestDmg);
                if (delta > 0 && !cand->isDead()) {
                    auto dmg = std::make_shared<DamageEffect>(delta, DamageType::Universal, DamagePower::Normal);
                    dmg->setSaveFacingCreator(guardianPtr);
                    dmg->setSaveFacingSpellId(kAuraConquestTag);
                    cand->applyEffect(std::move(dmg), DurationType::Instant);
                    emitHostLog(
                        game,
                        &guardian,
                        cand.get(),
                        guardian.name() + "'s Aura of Conquest deals " + std::to_string(delta) +
                            " psychic damage to " + cand->name());
                }
            }
        }

        const bool hadConvBefore = hasTaggedEffect(*cand, kAuraConvictionTag);
        const bool hadHatBefore = hasTaggedEffect(*cand, kAuraHatredTag);
        const bool hadPresBefore = hasTaggedEffect(*cand, kAuraPresenceTag);
        const bool hadWardBefore = hasTaggedEffect(*cand, kAuraWardingTag);
        const bool hadVigorBefore = hasTaggedEffect(*cand, kAuraVigorTag);

        for (int32_t tag : {kAuraConvictionTag, kAuraHatredTag, kAuraPresenceTag, kAuraWardingTag}) {
            removeEffectsBySpellIdFromCreator(*cand, tag, guardian.id());
        }

        const bool eligibleAlly = inRadius && isCoopAllyOf(game, guardian, *cand);
        if (!eligibleAlly) {
            continue;
        }

        nextMembers.insert(cand->id());
        const bool wasMember = guardian.hasGuardianAuraMember(cand->id());

        if (hasConviction) {
            auto eff = std::make_shared<VisualEffect>(-1, false, game.services());
            applyTaggedTempEffect(*cand, guardianPtr, kAuraConvictionTag, std::move(eff), sw5e::kRoundSeconds);
            if (!wasMember && !hadConvBefore) {
                notifyEntry(*cand, "Aura of Conviction");
            }
        }
        if (hasHatred && hatredBonus > 0) {
            auto eff = std::make_shared<GuardianAuraTagEffect>(hatredBonus, game.services());
            applyTaggedTempEffect(*cand, guardianPtr, kAuraHatredTag, std::move(eff), sw5e::kRoundSeconds);
            if (!wasMember && !hadHatBefore) {
                notifyEntry(*cand, "Aura of Hatred");
            }
        }
        if (hasPresence && presenceBonus > 0) {
            auto eff = std::make_shared<GuardianAuraTagEffect>(presenceBonus, game.services());
            applyTaggedTempEffect(*cand, guardianPtr, kAuraPresenceTag, std::move(eff), sw5e::kRoundSeconds);
            if (!wasMember && !hadPresBefore) {
                notifyEntry(*cand, "Aura of Presence");
            }
        }
        if (hasWarding) {
            auto eff = std::make_shared<VisualEffect>(-1, false, game.services());
            applyTaggedTempEffect(*cand, guardianPtr, kAuraWardingTag, std::move(eff), sw5e::kRoundSeconds);
            if (!wasMember && !hadWardBefore) {
                notifyEntry(*cand, "Aura of Warding");
            }
        }
        if (hasVigor && vigorHp > 0) {
            auto eff = std::make_shared<TemporaryHitPointsEffect>(vigorHp);
            applyTaggedTempEffect(*cand, guardianPtr, kAuraVigorTag, std::move(eff), sw5e::kRoundSeconds + 0.15f);
            if (!wasMember && !hadVigorBefore && hasTaggedEffect(*cand, kAuraVigorTag)) {
                notifyEntry(*cand, "Aura of Vigor");
            }
        }
    }

    guardian.setGuardianAuraMembers(std::move(nextMembers));
}

bool tryRedirectProtectionDamage(
    Game &game,
    Creature &defender,
    const Object *attacker,
    int incomingDamage,
    std::shared_ptr<Creature> &outGuardian) {
    outGuardian.reset();
    if (incomingDamage <= 0 || defender.isDead() || defender.isReplicaDowned() ||
        defender.protectionRedirectCooldown() > 0.0f) {
        return false;
    }
    auto module = game.module();
    auto area = module ? module->area() : nullptr;
    if (!area) {
        return false;
    }

    std::shared_ptr<Creature> bestGuardian;
    uint32_t bestId = std::numeric_limits<uint32_t>::max();
    for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
        auto cand = std::static_pointer_cast<Creature>(obj);
        if (!cand || cand.get() == &defender || cand.get() == attacker ||
            !cand->isRuntimeLive() || cand->isDead() || cand->isReplicaDowned() ||
            cand->currentHitPoints() <= 0) {
            continue;
        }
        if (cand->guardianGuardTargetId() != defender.id()) {
            continue;
        }
        const int gLevel = guardianLineLevel(cand->attributes());
        if (gLevel < 3 || !cand->hasEffectiveFeat(static_cast<FeatType>(kFeatAuraProtection)) ||
            !cand->hasActiveGuardianAura() || !cand->reactionReady()) {
            continue;
        }
        const float radius = std::min(sw5e::guardianAuraRadiusMeters(gLevel), sw5e::kGuardianAuraNearTierCapMeters);
        if (glm::distance(cand->position(), defender.position()) > radius) {
            continue;
        }
        if (!isCoopAllyOf(game, *cand, defender)) {
            continue;
        }
        if (cand->id() < bestId) {
            bestId = cand->id();
            bestGuardian = std::move(cand);
        }
    }

    if (!bestGuardian || !bestGuardian->tryConsumeReaction(attacker, false)) {
        return false;
    }
    defender.markProtectionRedirected();
    outGuardian = std::move(bestGuardian);
    return true;
}

bool tryRedirectDestinyDamage(
    Game &game,
    Creature &defender,
    const Object *attacker,
    int incomingDamage,
    std::shared_ptr<Creature> &outProtector) {
    outProtector.reset();
    if (incomingDamage <= 0 || defender.isDead() || defender.isReplicaDowned()) {
        return false;
    }
    auto module = game.module();
    auto area = module ? module->area() : nullptr;
    if (!area) {
        return false;
    }
    std::shared_ptr<Creature> bestProtector;
    uint32_t bestId = std::numeric_limits<uint32_t>::max();
    for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
        auto cand = std::static_pointer_cast<Creature>(obj);
        if (!cand || cand.get() == &defender || cand.get() == attacker ||
            !cand->isRuntimeLive() || cand->isDead() || cand->isReplicaDowned() ||
            cand->currentHitPoints() <= 0) {
            continue;
        }
        if (cand->destinyGuardTargetId() != defender.id() || cand->destinyGuardSeconds() <= 0.0f) {
            continue;
        }
        if (glm::distance(cand->position(), defender.position()) > sw5e::kDestinyAllyReachMeters) {
            continue;
        }
        const bool friendly = game.coop() ? isCoopAllyOf(game, *cand, defender)
                                          : isAllyBetween(game, *cand, defender);
        if (!friendly) {
            continue;
        }
        if (cand->id() < bestId) {
            bestId = cand->id();
            bestProtector = std::move(cand);
        }
    }
    if (!bestProtector) {
        return false;
    }
    bestProtector->consumeDestinyGuard();
    outProtector = std::move(bestProtector);
    return true;
}

} // namespace tactical_abilities

} // namespace game

} // namespace reone
