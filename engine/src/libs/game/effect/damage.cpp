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

#include "reone/game/effect/damage.h"

#include "reone/game/d20/k2feats.h"
#include "reone/game/d20/tacticalabilities.h"

#include "reone/system/logutil.h"

#include "reone/game/effect/damageimmunitydecrease.h"
#include "reone/game/effect/damageimmunityincrease.h"
#include "reone/game/effect/forceshield.h"
#include "reone/game/effect/linkeffects.h"
#include "reone/game/game.h"
#include "reone/game/coopsession.h"
#include "reone/game/object.h"
#include "reone/game/object/creature.h"

namespace reone {

namespace game {

static constexpr int kDamageTypeCount = 15;

struct AbsorptionResult {
    int prevented {0};
    bool exhausted {false};
};

static AbsorptionResult absorbDamage(
    EffectInstance &effect,
    int damage,
    size_t amountParameter,
    size_t limitParameter) {
    int amount = effect.integerParameter(amountParameter);
    int limit = effect.integerParameter(limitParameter);
    if (damage <= 0 || amount <= 0) {
        return {};
    }
    if (limit <= 0) {
        return {std::min(damage, amount), false};
    }

    int prevented = std::min({damage, amount, limit});
    effect.integerParameters[limitParameter] = std::max(0, limit - damage);
    return {prevented, effect.integerParameters[limitParameter] == 0};
}

// Wears down the total limit of the chosen resistance or reduction, plain or
// linked. A spent one is removed; when it came in a link the whole link goes,
// as a link applies and ends as one.
static int absorbSelected(
    Object &object,
    const EffectInstance &selected,
    int damage,
    size_t amountParameter,
    size_t limitParameter,
    int prevented) {
    if (!selected.effect) {
        return prevented;
    }
    EffectInstance *instance = object.findEffectInstance(*selected.effect);
    bool linked = false;
    if (!instance || instance->id != selected.id) {
        instance = object.findLinkedChildInstance(selected.id, *selected.effect);
        linked = instance != nullptr;
    }
    if (!instance) {
        return prevented;
    }
    AbsorptionResult absorption = absorbDamage(*instance, damage, amountParameter, limitParameter);
    if (absorption.exhausted) {
        if (linked) {
            object.removeEffectsById(selected.id);
        } else {
            object.removeEffect(selected.effect);
        }
    }
    return absorption.prevented;
}

DamageType getPrimaryDamageType(int damageFlags) {
    assert(damageFlags > 0);

    int type = 1;
    while (damageFlags > 1) {
        damageFlags >>= 1;
        type <<= 1;
    }
    return static_cast<DamageType>(type);
}

bool damageTypeMatches(int modifierFlags, int damageFlags) {
    if (modifierFlags == kAllDamageTypeFlags) {
        return true;
    }
    if (modifierFlags <= 0 || damageFlags == 0) {
        return false;
    }
    if (modifierFlags == kPhysicalDamageTypeFlags) {
        return (damageFlags & static_cast<int>(DamageType::Physical)) != 0;
    }
    return (modifierFlags & damageFlags) != 0;
}

static int getDamageImmunity(const Object &object, DamageType damageType) {
    int damageFlags = static_cast<int>(damageType);
    int result = 0;

    for (int bit = 0; bit < kDamageTypeCount; ++bit) {
        int typeFlag = 1 << bit;
        if ((damageFlags & typeFlag) == 0) {
            continue;
        }

        auto type = static_cast<DamageType>(typeFlag);
        int immunity = 0;

        for (const EffectInstance *appliedPtr : object.flatEffects()) {
            const EffectInstance &applied = *appliedPtr;
            if (!applied.hasLiveRuntimeSource()) {
                continue;
            }
            switch (applied.type()) {
            case EffectType::DamageImmunityIncrease: {
                if (damageTypeMatches(
                        applied.integerParameter(0),
                        static_cast<int>(type))) {
                    immunity = std::clamp(
                        immunity + applied.integerParameter(1),
                        -100,
                        100);
                }
                break;
            }
            case EffectType::DamageImmunityDecrease: {
                if (damageTypeMatches(
                        applied.integerParameter(0),
                        static_cast<int>(type))) {
                    immunity = std::clamp(
                        immunity - applied.integerParameter(1),
                        -100,
                        100);
                }
                break;
            }
            default:
                break;
            }
        }

        if (result == 0 || immunity < result) {
            result = immunity;
        }
    }

    return std::clamp(result, -100, 100);
}

static int applyDamageImmunity(
    const Object &object,
    DamageType damageType,
    int damage) {

    if (damage <= 0) {
        return 0;
    }

    int immunity = getDamageImmunity(object, damageType);
    if (immunity > 0) {
        int prevented = std::max(1, damage * immunity / 100);
        return std::max(0, damage - prevented);
    }
    return damage - damage * immunity / 100;
}

static int applyDamageResistance(
    Object &object,
    DamageType damageType,
    int damage,
    bool weaponAttack = false,
    const Object *attacker = nullptr) {

    if (damage <= 0) {
        return 0;
    }

    int resistance = 0;
    int featBonus = 0;
    if (const auto *creature = dyn_cast<Creature>(&object)) {
        featBonus = creature->getDamageResistanceFeatBonus();
        // K2 feats (Ignore Pain, Inner Strength, Wookiee Toughness II/III)
        // come off first, as the K2 engine takes them.
        damage = k2feats::reduceDamage([creature](FeatType feat) { return creature->hasEffectiveFeat(feat); }, damage);
        if (damage <= 0) {
            return 0;
        }
        // COMBAT-4 Defense Mastery: weapon damage taken drops by PB (never below 1) in medium/heavy armor.
        if (weaponAttack &&
            creature->hasEffectiveFeat(static_cast<FeatType>(tactical_abilities::kFeatMasteryDefense)) &&
            creature->isWearingMediumOrHeavyArmor()) {
            const int pb = sw5e::proficiencyBonus(creature->attributes().getAggregateLevel());
            damage = std::max(1, damage - pb);
        }
        // COMBAT-4 Defense Style Mark: damage from marked enemy drops by half Str/Con mod (min 1, floor 1).
        if (int markReduction = creature->defenseStyleMarkReduction(attacker); markReduction > 0) {
            damage = std::max(1, damage - markReduction);
        }
    }

    const bool ignoreResistanceEffects = [&]() {
        const auto *atk = attacker ? dyn_cast<Creature>(attacker) : nullptr;
        return atk && atk->hasActiveDarkTier5Boon(sw5e::DarkTier5Boon::IrresistibleOffense);
    }();

    int prevented = 0;
    if (!ignoreResistanceEffects) {
        const EffectInstance *selected = nullptr;
        for (const EffectInstance *appliedPtr : object.flatEffects()) {
            const EffectInstance &applied = *appliedPtr;
            if (!applied.hasLiveRuntimeSource()) {
                continue;
            }
            if (applied.type() != EffectType::DamageResistance) {
                continue;
            }
            int amount = applied.integerParameter(1);
            if (!damageTypeMatches(
                    applied.integerParameter(0),
                    static_cast<int>(damageType)) ||
                amount <= resistance) {
                continue;
            }

            resistance = amount;
            selected = &applied;
        }

        prevented = std::min(damage, resistance);
        if (selected) {
            prevented = absorbSelected(object, *selected, damage, 1, 2, prevented);
        }
    }

    return std::max(0, damage - prevented - featBonus);
}

static int applyDamageReduction(
    Object &object,
    DamageType damageType,
    DamagePower damagePower,
    int damage) {

    if (damage <= 0) {
        return 0;
    }
    if (!damageTypeMatches(
            kPhysicalDamageTypeFlags,
            static_cast<int>(damageType))) {
        return damage;
    }

    int reduction = 0;
    DamagePower requiredPower = DamagePower::Normal;

    const EffectInstance *selected = nullptr;
    for (const EffectInstance *appliedPtr : object.flatEffects()) {
        const EffectInstance &applied = *appliedPtr;
        if (!applied.hasLiveRuntimeSource()) {
            continue;
        }
        if (applied.type() != EffectType::DamageReduction) {
            continue;
        }
        int amount = applied.integerParameter(0);
        if (amount <= reduction) {
            continue;
        }

        reduction = amount;
        requiredPower = static_cast<DamagePower>(
            applied.integerParameter(1));
        selected = &applied;
    }

    int prevented = std::min(damage, reduction);
    if (selected) {
        prevented = absorbSelected(object, *selected, damage, 0, 2, prevented);
    }

    if (static_cast<int>(damagePower) >= static_cast<int>(requiredPower)) {
        return damage;
    }
    return std::max(0, damage - prevented);
}

static ForceShieldEffect *findForceShield(const std::shared_ptr<Effect> &effect, EffectId instanceId) {
    if (!effect) {
        return nullptr;
    }
    if (auto link = std::dynamic_pointer_cast<LinkEffectsEffect>(effect)) {
        for (const auto &child : {link->childEffect(), link->parentEffect()}) {
            if (child && link->accepts(instanceId, *child)) {
                if (auto *shield = findForceShield(child, instanceId)) {
                    return shield;
                }
            }
        }
        return nullptr;
    }
    return dynamic_cast<ForceShieldEffect *>(effect.get());
}

// Energy shields take the hit first; a spent shield collapses.
static int applyForceShields(Object &object, int damageFlags, int damage) {
    std::vector<EffectId> spent;
    for (const EffectInstance &applied : object.effects()) {
        if (damage <= 0) {
            break;
        }
        if (!applied.hasLiveRuntimeSource()) {
            continue;
        }
        auto *shield = findForceShield(applied.effect, applied.id);
        if (!shield) {
            continue;
        }
        auto absorption = shield->absorb(object, damageFlags, damage);
        damage -= absorption.prevented;
        if (absorption.exhausted) {
            spent.push_back(applied.id);
        }
    }
    for (EffectId id : spent) {
        object.removeEffectsById(id);
    }
    return damage;
}

void DamagePacket::requireUnresolved() const {
    if (isResolved()) {
        throw std::logic_error("Damage packet has already been resolved");
    }
}

void DamagePacket::addResolved(int amount, DamageType type) {
    for (Component &component : _components) {
        if (component.type == type) {
            component.amount = std::max(component.amount + amount, 1);
            return;
        }
    }
    if (amount > 0) {
        _components.push_back({amount, type});
    }
}

void DamagePacket::add(int amount, DamageType type) {
    requireUnresolved();
    if (amount == 0) {
        return;
    }

    addResolved(amount, type);
}

void DamagePacket::setDamageFlags(int damageFlags) {
    requireUnresolved();
    if (damageFlags == 0) {
        throw std::invalid_argument("Damage flags must not be zero");
    }
    _damageFlags = damageFlags;
}

void DamagePacket::setPower(DamagePower power) {
    requireUnresolved();
    if (static_cast<int>(power) > static_cast<int>(_power)) {
        _power = power;
    }
}

void DamagePacket::resolve(Object &object) {
    requireUnresolved();
    if (_damageFlags == 0) {
        throw std::logic_error("Damage packet has no damage flags");
    }

    int amount = total();
    if (object.plotFlag()) {
        _resolvedDamage = 0;
        return;
    }

    auto attackerObj = _attacker.lock();
    if (_meleeAttack && _weaponAttack && !_fromReaction && !_offHand && amount > 0) {
        if (auto *attackerCreature = attackerObj ? dyn_cast<Creature>(attackerObj.get()) : nullptr) {
            if (int hatredBonus = attackerCreature->tryConsumeAuraHatredBonus(); hatredBonus > 0) {
                amount += hatredBonus;
            }
        }
    }

    auto *defenderCreature = dyn_cast<Creature>(&object);
    if (amount > 0 && !_fromReaction && !_fromProtectionRedirect && defenderCreature &&
        !defenderCreature->isReviveGraceActive()) {
        std::shared_ptr<Creature> guardGuardian;
        if (tactical_abilities::tryRedirectDestinyDamage(
                object.game(), *defenderCreature, attackerObj.get(), amount, guardGuardian) &&
            guardGuardian) {
            _redirectTarget = guardGuardian;
            _redirectTargetId = guardGuardian->id();
            _redirectDamage = amount;
            _redirectIsDestiny = true;
            _resolvedDamage = 0;
            return;
        }
        if (tactical_abilities::tryRedirectProtectionDamage(
                object.game(), *defenderCreature, attackerObj.get(), amount, guardGuardian) &&
            guardGuardian) {
            _redirectTarget = guardGuardian;
            _redirectTargetId = guardGuardian->id();
            _redirectDamage = amount;
            _redirectIsDestiny = false;
            _resolvedDamage = 0;
            return;
        }
    }

    if (!_weaponAttack && amount > 0 && defenderCreature &&
        (_forcePower || tactical_abilities::isForcePowerSpell(object.game(), _spellId)) &&
        defenderCreature->hasAuraOfWarding()) {
        const bool already = _alreadyHalved || defenderCreature->consumeSpellSaveHalved(_spellId);
        if (!already) {
            amount /= 2;
            _alreadyHalved = true;
        }
    }

    auto damageType = static_cast<DamageType>(_damageFlags);
    if (defenderCreature) {
        amount = std::max(0, amount - defenderCreature->absorbTutaminisDamage(_damageFlags, amount));
    }
    amount = applyForceShields(object, _damageFlags, amount);
    amount = applyDamageImmunity(object, damageType, amount);
    amount = applyDamageResistance(object, damageType, amount, _weaponAttack, attackerObj.get());
    amount = applyDamageReduction(object, damageType, _power, amount);
    if (_meleeAttack && !_fromReaction && amount > 0 && !object.plotFlag() && defenderCreature) {
        amount = defenderCreature->tryApplyParryReaction(amount, attackerObj.get());
    }
    if (amount > 0 && !object.plotFlag() && defenderCreature && !defenderCreature->isDead() &&
        defenderCreature->maxHitPoints() > 0 && object.game().alignmentBoonsEnabled() &&
        static_cast<int64_t>(amount) * sw5e::kAlignBigHitDenominator >=
            static_cast<int64_t>(defenderCreature->maxHitPoints()) * sw5e::kAlignBigHitNumerator) {
        if (defenderCreature->hasActiveDarkTier5Boon(sw5e::DarkTier5Boon::Invincibility) &&
            defenderCreature->spendCharge(sw5e::kAlignInvincibilityPoolId, 1)) {
            const int negated = amount;
            amount = 0;
            object.game().floatingText().addMessage(*defenderCreature, "INVINCIBILITY!");
            if (auto *coop = object.game().coop()) {
                coop->hostBroadcastAuraFloatingText(*defenderCreature, "INVINCIBILITY!");
                if (coop->isHost() && coop->freeMode()) {
                    coop->hostSendCombatLog(
                        defenderCreature,
                        attackerObj.get(),
                        defenderCreature->name() + " negates " + std::to_string(negated) +
                            " damage (Invincibility)");
                }
            }
        } else if (auto module = object.game().module(); module && module->area()) {
            std::shared_ptr<Creature> protector;
            uint32_t bestId = std::numeric_limits<uint32_t>::max();
            const float maxDist2 = sw5e::kAlignBoonRangeMeters * sw5e::kAlignBoonRangeMeters;
            for (const auto &obj : module->area()->getObjectsByType(ObjectType::Creature)) {
                auto ally = std::static_pointer_cast<Creature>(obj);
                if (!ally || ally.get() == defenderCreature || ally->isDead() ||
                    ally->isReplicaDowned() || ally->isDebilitated() || !ally->isRuntimeLive()) {
                    continue;
                }
                if (!tactical_abilities::isCoopAllyOf(object.game(), *ally, *defenderCreature)) {
                    continue;
                }
                if (defenderCreature->getSquareDistanceTo(*ally) > maxDist2) {
                    continue;
                }
                if (!ally->hasActiveLightTier5Boon(sw5e::LightTier5Boon::Protection)) {
                    continue;
                }
                const auto *pool = ally->chargePool(sw5e::kAlignProtectionPoolId);
                if (!pool || pool->current < 1) {
                    continue;
                }
                if (ally->id() < bestId) {
                    bestId = ally->id();
                    protector = std::move(ally);
                }
            }
            if (protector && protector->spendCharge(sw5e::kAlignProtectionPoolId, 1)) {
                const int negated = amount;
                amount = 0;
                object.game().floatingText().addMessage(*defenderCreature, "PROTECTION!");
                if (auto *coop = object.game().coop()) {
                    coop->hostBroadcastAuraFloatingText(*defenderCreature, "PROTECTION!");
                    if (coop->isHost() && coop->freeMode()) {
                        coop->hostSendCombatLog(
                            protector.get(),
                            defenderCreature,
                            protector->name() + " shields " + defenderCreature->name() +
                                " from " + std::to_string(negated) + " damage (Protection)");
                    }
                }
            }
        }
    }
    _resolvedDamage = amount;
}

int DamagePacket::resolvedDamage() const {
    if (!_resolvedDamage) {
        throw std::logic_error("Damage packet has not been resolved");
    }
    return *_resolvedDamage;
}

int DamagePacket::total() const {
    int result = 0;
    for (const Component &component : _components) {
        result += component.amount;
    }
    return result;
}

bool DamageEffect::onApply(
    Object &object,
    const EffectInstance &instance) {
    if (!_damage.isResolved()) {
        _damage.setSourceAttacker(instance.boundCreator());
        _damage.setSpellId(instance.spellId);
        if (_fromReaction) {
            _damage.setFromReaction(true);
        }
        _damage.resolve(object);
    }

    if (_damage.redirectDamage() > 0) {
        auto guardian = std::dynamic_pointer_cast<Creature>(_damage.redirectTarget());
        if (guardian && !guardian->isDead() && !guardian->isReplicaDowned() &&
            guardian->currentHitPoints() > 0 && guardian->isRuntimeLive()) {
            int redirectAmt = object.game().scaleDamageForDifficulty(
                _damage.redirectDamage(), *guardian);
            if (auto *coop = object.game().coop()) {
                auto creator = instance.boundCreator();
                redirectAmt = coop->scaleEnemyDamage(creator.get(), *guardian, redirectAmt);
            }
            debug(str(boost::format("Damage redirected: %s -> %s (%d)") % object.tag() % guardian->tag() % redirectAmt));
            guardian->recordTypedDamage(
                redirectAmt,
                static_cast<int>(getPrimaryDamageType(_damage.damageFlags())),
                instance.boundCreator());
            const bool byDestiny = _damage.redirectIsDestiny();
            const char *floatMsg = byDestiny ? "DESTINY INTERCEPT!" : "GUARDED!";
            object.game().floatingText().addMessage(object, floatMsg);
            if (auto *coop = object.game().coop()) {
                if (auto *targetCreature = dyn_cast<Creature>(&object)) {
                    coop->hostBroadcastAuraFloatingText(*targetCreature, floatMsg);
                }
                if (coop->isHost() && coop->freeMode()) {
                    coop->hostSendCombatLog(
                        guardian.get(),
                        &object,
                        byDestiny
                            ? (guardian->name() + " intercepts " + std::to_string(redirectAmt) +
                               " damage for " + object.name() + " (Call on Destiny)")
                            : (guardian->name() + " absorbs " + std::to_string(redirectAmt) +
                               " damage for " + object.name() + " (Aura of Protection)"));
                }
            }
            guardian->damage(redirectAmt, instance.boundCreator());
            return true;
        }
        // Guardian fell before onApply; apply scaled damage to original target.
        int fallbackAmt = object.game().scaleDamageForDifficulty(
            _damage.redirectDamage(), object);
        if (auto *coop = object.game().coop()) {
            auto creator = instance.boundCreator();
            fallbackAmt = coop->scaleEnemyDamage(creator.get(), object, fallbackAmt);
        }
        object.damage(fallbackAmt, instance.boundCreator());
        return true;
    }

    int amount = object.game().scaleDamageForDifficulty(
        _damage.resolvedDamage(), object);
    if (auto *coop = object.game().coop()) {
        // Co-op enemy scaling: damage an enemy deals to the party.
        auto creator = instance.boundCreator();
        amount = coop->scaleEnemyDamage(creator.get(), object, amount);
    }
    debug(str(boost::format("Damage taken: %s %d") % object.tag() % amount));
    if (auto creature = dynamic_cast<Creature *>(&object)) {
        // GetDamageDealtByType reads the typed parts of the last damage event.
        creature->recordTypedDamage(
            amount,
            static_cast<int>(getPrimaryDamageType(_damage.damageFlags())),
            instance.boundCreator());
    }
    object.damage(amount, instance.boundCreator());
    return true;
}

} // namespace game

} // namespace reone
