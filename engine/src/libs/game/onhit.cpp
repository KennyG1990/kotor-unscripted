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

#include "reone/game/onhit.h"
#include "reone/game/coopsession.h"

#include <algorithm>
#include <boost/algorithm/string/case_conv.hpp>

#include "reone/game/di/services.h"
#include "reone/game/effect.h"
#include "reone/game/effect/abilitydecrease.h"
#include "reone/game/effect/confused.h"
#include "reone/game/effect/death.h"
#include "reone/game/effect/frightened.h"
#include "reone/game/effect/movementspeeddecrease.h"
#include "reone/game/effect/paralyze.h"
#include "reone/game/effect/poison.h"
#include "reone/game/effect/sleep.h"
#include "reone/game/effect/stunned.h"
#include "reone/game/game.h"
#include "reone/game/object/creature.h"
#include "reone/game/object/item.h"
#include "reone/resource/2da.h"
#include "reone/resource/di/services.h"
#include "reone/resource/provider/2das.h"
#include "reone/system/randomutil.h"

namespace reone {

namespace game {

static constexpr int kFortitude = 1;
static constexpr int kReflex = 2;
static constexpr int kWill = 3;
static constexpr int kOnHitDCCostTable = 25;
static constexpr int kDefaultOnHitDC = 20;
static constexpr int kOnHitDurationParamTable = 1;
static constexpr float kRoundSeconds = 3.0f;
static constexpr float kAbilityDrainSeconds = 30.0f;
static constexpr uint32_t kOnHitAbilityDrainSpellId = 0x464F4501u;
/** Slow: the movement rate is halved (reone choice; the K2 effect's scale is not known). */
// COND-1: on-hit Slow is one slowed level (-50% at base speed); see Creature::applySlowedLevels.

std::optional<OnHitRule> onHitRule(int subtype) {
    switch (static_cast<OnHitKind>(subtype)) {
    case OnHitKind::Sleep:
    case OnHitKind::Stun:
    case OnHitKind::Confusion:
        return OnHitRule {kWill, SavingThrowType::MindAffecting, true, 0};
    case OnHitKind::Paralyze:
        return OnHitRule {kFortitude, SavingThrowType::Paralysis, true, 0};
    case OnHitKind::Fear:
        return OnHitRule {kWill, SavingThrowType::Fear, true, 0};
    case OnHitKind::Slow:
        return OnHitRule {kWill, SavingThrowType::None, true, 0};
    case OnHitKind::AbilityDrain:
        return OnHitRule {kReflex, SavingThrowType::None, false, 100};
    case OnHitKind::ItemPoison:
        // The poison makes its own save.
        return OnHitRule {0, SavingThrowType::None, false, 100};
    case OnHitKind::SlayRacialGroup:
    case OnHitKind::SlayAlignmentGroup:
        // Their chance is never set, so they never fire.
        return OnHitRule {kFortitude, SavingThrowType::Death, false, 0};
    case OnHitKind::InstantDeath:
        return OnHitRule {0, SavingThrowType::None, false, 100};
    case OnHitKind::AttackDisadvantage:
        return OnHitRule {kFortitude, SavingThrowType::Acid, false, 50};
    case OnHitKind::Burn:
        return OnHitRule {kReflex, SavingThrowType::Fire, false, 50};
    case OnHitKind::HealBlock:
        return OnHitRule {kWill, SavingThrowType::DarkSide, false, 50};
    case OnHitKind::Shocked:
        return OnHitRule {kFortitude, SavingThrowType::Electrical, false, 50};
    default:
        return std::nullopt;
    }
}

OnHitRoll resolveOnHitRoll(
    resource::ITwoDAs &twoDas,
    int subtype,
    int param1Value,
    int costValue,
    const OnHitRule &rule,
    uint8_t costTable,
    uint8_t paramTable) {
    OnHitRoll roll;
    roll.chance = rule.chance;
    if (rule.timed) {
        auto onHit = twoDas.get("iprp_onhit");
        auto durations = twoDas.get("iprp_onhitdur");
        if (onHit && durations && subtype < onHit->getRowCount() &&
            onHit->getInt(subtype, "param1resref", -1) == kOnHitDurationParamTable &&
            param1Value < durations->getRowCount()) {
            roll.chance = durations->getInt(param1Value, "effectchance", 0);
            roll.durationRounds = durations->getInt(param1Value, "durationrounds", 0);
        }
    }
    if (paramTable == Item::kDirectOnHitChanceParamTable) {
        roll.chance = std::clamp(param1Value, 0, 100);
    }
    if (costTable == Item::kDirectOnHitDCCostTable) {
        roll.saveDC = std::clamp(costValue, 10, 40);
        return roll;
    }
    std::string dcTableName = "iprp_onhitdc";
    if (auto costTables = twoDas.get("iprp_costtable")) {
        if (kOnHitDCCostTable < costTables->getRowCount()) {
            dcTableName = boost::to_lower_copy(costTables->getString(kOnHitDCCostTable, "name", dcTableName));
        }
    }
    auto dcTable = twoDas.get(dcTableName);
    if (dcTable && costValue < dcTable->getRowCount()) {
        roll.saveDC = dcTable->getInt(costValue, "value", kDefaultOnHitDC);
    }
    return roll;
}

void applyOnHitProperties(
    Game &game,
    ServicesView &services,
    Creature &attacker,
    const Item &weapon,
    Creature &target,
    bool customOnly) {
    auto &twoDas = services.resource.twoDas;
    const auto &propList = customOnly ? weapon.customProperties() : weapon.properties();
    const bool skipCustomPositive = customOnly && weapon.isAttenuated();
    for (const auto &property : propList) {
        if (property.propertyName != static_cast<uint16_t>(ItemProperty::OnHitProperties) ||
            !weapon.isPropertyActive(property) ||
            skipCustomPositive) {
            continue;
        }
        auto rule = onHitRule(property.subtype);
        if (!rule) {
            continue;
        }
        OnHitRule effRule = *rule;
        if (static_cast<OnHitKind>(property.subtype) == OnHitKind::AbilityDrain &&
            static_cast<Ability>(property.paramValue) == Ability::Constitution) {
            effRule.save = kFortitude;
        }
        OnHitRoll roll = resolveOnHitRoll(
            twoDas,
            property.subtype,
            property.paramValue,
            property.costValue,
            effRule,
            property.costTable,
            property.paramTable);
        if (roll.chance <= 0 || (effRule.timed && roll.durationRounds <= 0)) {
            continue;
        }
        if (roll.chance < 100 && randomInt(0, 99) >= roll.chance) {
            continue;
        }
        // Versus the attacker, so a tuned boss's Legendary Resistance (RAID-3) can answer it.
        if (effRule.save != 0 && target.rollSavingThrowVersus(effRule.save, roll.saveDC, effRule.saveType, &attacker)) {
            continue;
        }
        float duration = static_cast<float>(roll.durationRounds) * kRoundSeconds;
        auto *coop = game.coop();
        auto source = coop && coop->isSandboxHost() ? game.getObjectById(attacker.id()) : nullptr;
        auto control = [&](const std::shared_ptr<Effect> &effect) {
            if (source) {
                effect->setSaveFacingCreator(source);
            }
            target.applyEffect(effect, DurationType::Temporary, duration);
        };
        switch (static_cast<OnHitKind>(property.subtype)) {
        case OnHitKind::Sleep:
            control(game.newEffect<SleepEffect>());
            break;
        case OnHitKind::Stun:
            control(game.newEffect<StunnedEffect>());
            break;
        case OnHitKind::Paralyze:
            control(game.newEffect<ParalyzeEffect>());
            break;
        case OnHitKind::Confusion:
            control(game.newEffect<ConfusedEffect>());
            break;
        case OnHitKind::Fear:
            control(game.newEffect<FrightenedEffect>());
            break;
        case OnHitKind::Slow:
            // COND-1: one slowed level, which is -50% at base speed and adds
            // to other sources' levels.
            target.applySlowedLevels(1, duration, source);
            break;
        case OnHitKind::AbilityDrain: {
            const int abilityIdx = static_cast<int>(property.paramValue);
            std::vector<EffectId> toRemove;
            for (const EffectInstance *applied : target.flatEffects()) {
                if (applied &&
                    applied->type() == EffectType::AbilityDecrease &&
                    applied->spellId == kOnHitAbilityDrainSpellId &&
                    applied->integerParameter(0, -1) == abilityIdx &&
                    applied->id != kUnassignedEffectId) {
                    toRemove.push_back(applied->id);
                }
            }
            for (EffectId id : toRemove) {
                target.removeEffectsById(id);
            }
            auto drain = game.newEffect<AbilityDecreaseEffect>(static_cast<Ability>(property.paramValue), 1);
            drain->setSaveFacingCreator(source);
            drain->setSaveFacingSpellId(static_cast<int32_t>(kOnHitAbilityDrainSpellId));
            target.applyEffect(std::move(drain), DurationType::Temporary, kAbilityDrainSeconds);
            break;
        }
        case OnHitKind::ItemPoison: {
            std::optional<PoisonProfile> profile;
            if (auto poison = twoDas.get("poison"); poison && poison->getRowCount() > 0) {
                int rowIdx = static_cast<int>(property.paramValue);
                if (rowIdx < 0 || rowIdx >= poison->getRowCount()) {
                    rowIdx = 0;
                }
                profile = loadPoisonProfile(*poison, rowIdx);
            }
            if (profile && property.costTable == Item::kDirectOnHitDCCostTable) {
                profile->saveDC = roll.saveDC;
            }
            auto eff = game.newEffect<PoisonEffect>(static_cast<Poison>(property.paramValue), std::move(profile));
            eff->setSaveFacingCreator(source);
            target.applyEffect(std::move(eff), DurationType::Permanent);
            break;
        }
        case OnHitKind::InstantDeath:
            target.applyEffect(game.newEffect<DeathEffect>(false, true, false), DurationType::Instant);
            break;
        case OnHitKind::AttackDisadvantage:
            // CRAFT-8 Biting: next attack within 6 s has disadvantage (refresh only).
            target.setNextAttackDisadvantage(2.0f * kRoundSeconds);
            break;
        case OnHitKind::Burn: {
            // CRAFT-8 Bright: delayed fire damage = Str mod (or Dex mod if finesse), min 1, 3 s timer.
            int mod = attacker.getEffectiveAbilityModifier(Ability::Strength);
            if (attacker.usesFinesseForWeapon(&weapon)) {
                mod = std::max(mod, attacker.getEffectiveAbilityModifier(Ability::Dexterity));
            }
            target.applyBrightBurn(std::max(1, mod), kRoundSeconds, game.getObjectById(attacker.id()));
            break;
        }
        case OnHitKind::HealBlock:
            // CRAFT-8 Corruption: block HP regeneration/healing for 3 s (non-stacking).
            target.applyHealBlock(kRoundSeconds);
            break;
        case OnHitKind::Shocked:
            // CRAFT-8 Shocking: COND-1 Shocked for 6 s (blocks reactions, forfeits instant attack).
            target.applyShocked(2.0f * kRoundSeconds);
            break;
        default:
            break;
        }
    }
}

} // namespace game

} // namespace reone
