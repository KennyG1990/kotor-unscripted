/*
 * Copyright (c) 2025 The reone project contributors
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

#include "reone/game/coopsession.h"
#include "reone/game/onhit.h"
#include "reone/game/attack.h"

#include "reone/game/d20/forms.h"
#include "reone/game/d20/k2feats.h"
#include "reone/game/d20/speciestraits.h"
#include "reone/game/d20/sw5erules.h"
#include "reone/game/d20/tacticalabilities.h"

#include "action/commonactions.h"
#include "reone/game/hitvisuals.h"
#include "reone/game/saberclash.h"
#include "reone/resource/provider/2das.h"

#include "reone/game/animations.h"
#include "reone/game/combatfeedback.h"
#include "reone/game/combatsounds.h"
#include "reone/game/d20/feats.h"
#include "reone/game/di/services.h"
#include "reone/game/difficultyoptions.h"
#include "reone/game/effect/acdecrease.h"
#include "reone/game/effect/damage.h"
#include "reone/game/effect/immunity.h"
#include "reone/game/effect/stunned.h"
#include "reone/game/floatingtext.h"
#include "reone/game/game.h"
#include "reone/game/object/area.h"
#include "reone/game/object/creature.h"
#include "reone/game/reputes.h"
#include "reone/game/object/door.h"
#include "reone/game/object/item.h"
#include "reone/game/object/module.h"
#include "reone/game/object/placeable.h"
#include "reone/game/projectiles.h"
#include "reone/graphics/animation.h"
#include "reone/graphics/context.h"
#include "reone/scene/collision.h"
#include "reone/scene/graph.h"
#include "reone/scene/node/model.h"
#include "reone/system/arrayref.h"
#include "reone/system/randomutil.h"

#include <algorithm>
#include <cctype>
#include <initializer_list>

namespace reone {

namespace game {

static constexpr char kModelEventDetonate[] = "detonate";
static constexpr float kProjectileSpeed = 16.0f;
static constexpr int kUnarmedCriticalThreat = 1;
static constexpr float kSpecialAttackDefensePenaltyDuration = 3.0f;
static constexpr float kCriticalStrikeStunDuration = 6.0f;

bool isMeleeWieldType(CreatureWieldType type) {
    switch (type) {
    case CreatureWieldType::SingleSword:
    case CreatureWieldType::DoubleBladedSword:
    case CreatureWieldType::DualSwords:
        return true;
    default:
        return false;
    }
}

bool isRangedWieldType(CreatureWieldType type) {
    switch (type) {
    case CreatureWieldType::BlasterPistol:
    case CreatureWieldType::DualPistols:
    case CreatureWieldType::BlasterRifle:
    case CreatureWieldType::HeavyWeapon:
        return true;
    default:
        return false;
    }
}

bool isAttackSuccessful(AttackResultType result) {
    switch (result) {
    case AttackResultType::HitSuccessful:
    case AttackResultType::CriticalHit:
    case AttackResultType::AutomaticHit:
        return true;
    default:
        return false;
    }
}

bool isPhysicalAttackFeat(FeatType feat) {
    switch (feat) {
    case FeatType::CriticalStrike:
    case FeatType::ImprovedCriticalStrike:
    case FeatType::MasterCriticalStrike:
    case FeatType::Flurry:
    case FeatType::ImprovedFlurry:
    case FeatType::WhirlwindAttack:
    case FeatType::PowerAttack:
    case FeatType::ImprovedPowerAttack:
    case FeatType::MasterPowerAttack:
    case FeatType::RapidShot:
    case FeatType::ImprovedRapidShot:
    case FeatType::MultiShot:
    case FeatType::SniperShot:
    case FeatType::ImprovedSniperShot:
    case FeatType::MasterSniperShot:
    case FeatType::PowerBlast:
    case FeatType::ImprovedPowerBlast:
    case FeatType::MasterPowerBlast:
        return true;
    default:
        return false;
    }
}

static bool hasActiveItemProperty(
    const Item &item,
    ItemProperty type,
    int subtype = -1) {

    for (const Item::PropertyEntry &property : item.properties()) {
        if (!item.isPropertyActive(property) ||
            property.propertyName != static_cast<uint16_t>(type) ||
            (subtype >= 0 && property.subtype != subtype)) {
            continue;
        }
        return true;
    }
    return false;
}

static bool hasEffectImmunity(
    const Creature &target,
    ImmunityType immunityType) {

    for (const EffectInstance *appliedPtr : target.flatEffects()) {
        const EffectInstance &applied = *appliedPtr;
        if (!applied.hasLiveRuntimeSource()) {
            continue;
        }
        if (!applied.effect) {
            continue;
        }
        if (applied.effect->type() != EffectType::Immunity) {
            continue;
        }

        const auto &effect = static_cast<const ImmunityEffect &>(*applied.effect);
        if (effect.immunityType() == immunityType) {
            return true;
        }
    }
    return false;
}

static bool hasStunImmunity(const Creature &target) {
    return hasEffectImmunity(target, ImmunityType::Stun) ||
           target.hasEffectiveFeat(FeatType::ForceImmunityStun) ||
           target.hasEffectiveFeat(FeatType::ForceImmunityParalysis);
}

static bool hasCriticalHitImmunity(const Creature &target) {
    return hasEffectImmunity(target, ImmunityType::CriticalHit);
}

bool canAttemptBlasterDeflection(const Creature &target) {
    if (!target.hasEffectiveFeat(FeatType::WeaponProficiencyLightsaber)) {
        return false;
    }
    for (int slot : {InventorySlots::rightWeapon, InventorySlots::leftWeapon}) {
        auto weapon = target.getEquippedItem(slot);
        if (weapon && weapon->isLightsaber()) {
            return true;
        }
    }
    return false;
}

int blasterDeflectionFeatBonus(const Creature &target) {
    if (!target.hasEffectiveFeat(FeatType::Deflect)) {
        return 0;
    }
    int level = target.attributes().getAggregateLevel();
    return 1 + std::max(0, (level - 1) / 2);
}

bool resolveBlasterDeflection(int deflectRoll, int deflectBonus, int attackTotal) {
    return (deflectRoll + deflectBonus) >= attackTotal;
}

static int getBaseCriticalThreat(const Item *weapon) {
    return weapon ? weapon->criticalThreat() : kUnarmedCriticalThreat;
}

static int getCriticalThreat(const Item *weapon, int threatBonus) {
    int threat = getBaseCriticalThreat(weapon);
    if (weapon && hasActiveItemProperty(*weapon, ItemProperty::Keen)) {
        threat *= 2;
    }
    return threat + threatBonus;
}

struct AttackResolution {
    AttackResultType result {AttackResultType::Invalid};
    int roll {0};
    int firstDie {0};
    int secondDie {0};
    sw5e::Edge edge {sw5e::Edge::None};
    sw5e::RollHookResult d20Hook;
    int defense {0};
    bool assuredHit {false};
    int foeSlayerAttackBonus {0};
    bool redirected {false};
    bool turnedByEquilibrium {false};
};

static bool asciiContainsLower(const std::string &haystack, const char *needle) {
    if (!needle || !*needle || haystack.empty()) {
        return false;
    }
    std::string low;
    low.reserve(haystack.size());
    for (unsigned char ch : haystack) {
        low.push_back(static_cast<char>(std::tolower(ch)));
    }
    return low.find(needle) != std::string::npos;
}

bool isUndeflectableRangedAttack(const Item *weapon, FeatType feat) {
    switch (feat) {
    case FeatType::SniperShot:
    case FeatType::ImprovedSniperShot:
    case FeatType::MasterSniperShot:
    case FeatType::PowerBlast:
    case FeatType::ImprovedPowerBlast:
    case FeatType::MasterPowerBlast:
        return true;
    default:
        break;
    }
    if (!weapon) {
        return false;
    }
    constexpr int kUndeflectableMask =
        static_cast<int>(DamageType::Sonic) |
        static_cast<int>(DamageType::Ion) |
        static_cast<int>(DamageType::Acid) |
        static_cast<int>(DamageType::Cold) |
        static_cast<int>(DamageType::Fire) |
        static_cast<int>(DamageType::Universal);
    if ((weapon->damageFlags() & kUndeflectableMask) != 0) {
        return true;
    }
    return asciiContainsLower(weapon->blueprintResRef(), "dsrpt") ||
           asciiContainsLower(weapon->blueprintResRef(), "disrupt") ||
           asciiContainsLower(weapon->blueprintResRef(), "sonic") ||
           asciiContainsLower(weapon->blueprintResRef(), "snc") ||
           asciiContainsLower(weapon->tag(), "dsrpt") ||
           asciiContainsLower(weapon->tag(), "disrupt") ||
           asciiContainsLower(weapon->tag(), "sonic") ||
           asciiContainsLower(weapon->tag(), "snc");
}

int rangedDeflectionPenalty(const Item *weapon, FeatType feat) {
    switch (feat) {
    case FeatType::RapidShot:
    case FeatType::ImprovedRapidShot:
    case FeatType::MultiShot:
        return 6;
    default:
        break;
    }
    if (weapon && (asciiContainsLower(weapon->blueprintResRef(), "rptn") ||
                   asciiContainsLower(weapon->tag(), "rptn"))) {
        return 6;
    }
    return 0;
}

bool isPureNonForceHero(const Creature &creature) {
    return !creature.hasEffectiveFeat(FeatType::ForceSensitive) &&
           creature.attributes().getAggregateLevel() >= 1 &&
           (creature.faction() == Faction::Player || creature.isPuppet());
}

/**
 * A ranged hit against a lightsaber wielder gets an independent deflect
 * roll; on success the shot misses instead (attack.cpp's blaster_deflect,
 * design note blaster_deflect).
 */
static void applyBlasterDeflection(
    AttackResolution &resolution,
    bool ranged,
    const Creature *targetCreature,
    int attackBonus,
    const Item *weapon,
    FeatType feat) {

    if (!ranged || !targetCreature || !isAttackSuccessful(resolution.result)) {
        return;
    }
    if (isUndeflectableRangedAttack(weapon, feat)) {
        return;
    }
    if (!canAttemptBlasterDeflection(*targetCreature)) {
        return;
    }
    int deflectRoll = randomInt(1, 20);
    int deflectBonus = blasterDeflectionFeatBonus(*targetCreature) +
                       targetCreature->getBlasterDeflectionModifier() -
                       rangedDeflectionPenalty(weapon, feat);
    int attackTotal = resolution.roll + attackBonus;
    if (resolveBlasterDeflection(deflectRoll, deflectBonus, attackTotal)) {
        resolution.result = AttackResultType::Deflected;
        const int deflectMargin = (deflectRoll + deflectBonus) - attackTotal;
        resolution.redirected = forms::redirectsBlasterBolts(targetCreature->saberFormInEffect(), deflectMargin);
        debug(str(boost::format("computeAttack: deflected: roll(%d), bonus(%d), attackTotal(%d), redirected(%d)") %
                  deflectRoll % deflectBonus % attackTotal % (resolution.redirected ? 1 : 0)),
              LogChannel::Combat);
    }
}

static AttackResolution computeAttack(
    const Creature &attacker,
    const Object &target,
    int attackBonus,
    int criticalThreat,
    int damageFlags,
    bool ranged,
    const Item *weapon,
    FeatType feat,
    bool fromReaction = false,
    bool suppressStyleReroll = false) {

    AttackResolution resolution;

    // Determine defense of a target
    const auto *targetCreature = dyn_cast<Creature>(&target);
    resolution.defense = targetCreature
                             ? targetCreature->getDefense(&attacker, damageFlags)
                             : 0;

    // Attack roll (COMBAT-2: through the attacker's edge and single-pass roll hook)
    resolution.edge = attacker.edgeFor(sw5e::RollKind::Attack, &target);
    attacker.consumeDestinySelfAdvantage();
    attacker.consumeDestinyDisadvantage();
    if (targetCreature) {
        targetCreature->consumeDistractedFor(attacker);
        targetCreature->consumeNextIncomingAttackAdvantage();
        if (attacker.game().services().game.reputes.getIsEnemy(attacker, *targetCreature) &&
            targetCreature->consumeDestinyEnemyPoint()) {
            if (auto *coop = attacker.game().coop(); coop && coop->isHost()) {
                coop->onDestinyEnemyPointConsumed(*targetCreature, attacker);
            }
        }
    }
    attacker.consumeNextAttackDisadvantage();
    attacker.consumeSteadyAimAdvantage();
    attacker.consumeDuelistFeintFor(&target);
    attacker.consumeShatterpointAttackOn(&target);
    attacker.recordAttackTarget(target.id());
    {
        auto d20 = attacker.rollD20ForCombat(resolution.edge);
        bool initialPassing = attacker.hasAssuredHit() ||
                              d20.kept == 20 ||
                              (d20.kept != 1 && (d20.kept + attackBonus) >= resolution.defense);
        bool initialCriticalThreat = !attacker.hasAssuredHit() &&
                                     initialPassing &&
                                     (d20.kept >= (21 - criticalThreat));
        bool hostileAttack = !attacker.plotFlag() && !target.plotFlag();
        resolution.d20Hook = attacker.applyRollHooks(
            sw5e::RollKind::Attack,
            d20,
            &target,
            0,
            attackBonus,
            resolution.defense,
            initialPassing,
            initialCriticalThreat,
            hostileAttack,
            suppressStyleReroll);
        resolution.roll = resolution.d20Hook.roll.kept;
        resolution.firstDie = resolution.d20Hook.roll.first;
        resolution.secondDie = resolution.d20Hook.roll.second;
    }
    const int effectiveAttackBonus = attackBonus + resolution.d20Hook.bonus;

    if (attacker.hasAssuredHit()) {
        resolution.result = AttackResultType::HitSuccessful;
        resolution.assuredHit = true;
        debug(str(boost::format("computeAttack: assured hit: roll(%d)") % resolution.roll),
              LogChannel::Combat);
        applyBlasterDeflection(resolution, ranged, targetCreature, effectiveAttackBonus, weapon, feat);
        return resolution;
    }

    bool outcomeHits = (resolution.roll == 20) ||
                       (resolution.roll != 1 && (resolution.roll + effectiveAttackBonus) >= resolution.defense);
    if (resolution.d20Hook.turnedOutcome) {
        outcomeHits = !outcomeHits;
    }
    if (!outcomeHits &&
        resolution.roll != 1 &&
        !resolution.d20Hook.turnedOutcome &&
        attacker.canUseFoeSlayer()) {
        int intMod = attacker.getEffectiveAbilityModifier(Ability::Intelligence);
        if (intMod > 0 && (resolution.roll + effectiveAttackBonus + intMod) >= resolution.defense) {
            int bonus = attacker.tryConsumeFoeSlayerBonus();
            if (bonus > 0) {
                outcomeHits = true;
                resolution.foeSlayerAttackBonus = bonus;
                attacker.game().floatingText().addMessage(
                    attacker,
                    "FOE SLAYER (+" + std::to_string(bonus) + " ATK)!");
            }
        }
    }
    const int finalAttackBonus = effectiveAttackBonus + resolution.foeSlayerAttackBonus;
    if (outcomeHits &&
        !fromReaction &&
        resolution.roll != 20 &&
        targetCreature &&
        !targetCreature->isDead() &&
        !targetCreature->plotFlag() &&
        targetCreature->hasEffectiveFeat(static_cast<FeatType>(tactical_abilities::kFeatMasteryEquilibrium)) &&
        targetCreature->isWearingLightOrNoArmor()) {
        const int margin = (resolution.roll + finalAttackBonus) - resolution.defense;
        const int pb = sw5e::proficiencyBonus(targetCreature->attributes().getAggregateLevel());
        if (margin >= 0 && margin < pb && targetCreature->tryConsumeReaction(&attacker, false)) {
            outcomeHits = false;
            resolution.turnedByEquilibrium = true;
            attacker.game().floatingText().addMessage(*targetCreature, "EQUILIBRIUM!");
        }
    }
    if (!outcomeHits) {
        resolution.result = AttackResultType::Miss;
        debug(str(boost::format("computeAttack: miss: roll(%d), bonus(%d), defense(%d)") %
                  resolution.roll % finalAttackBonus % resolution.defense),
              LogChannel::Combat);
        return resolution;
    }

    // Critical threat
    if (!resolution.d20Hook.turnedOutcome && resolution.roll >= (21 - criticalThreat)) {
        // Critical confirmation
        int confirmationRoll = randomInt(1, 20);
        // Juyo (a K2 lightsaber form): +4 to confirm.
        int confirmationBonus = forms::criticalConfirmationBonus(attacker.saberFormInEffect());
        if ((confirmationRoll + attackBonus + confirmationBonus) >= resolution.defense) {
            bool criticalHitImmune =
                targetCreature && hasCriticalHitImmunity(*targetCreature);
            if (criticalHitImmune) {
                // The confirmed critical lands as an ordinary hit; the
                // target and the attacker are told why.
                addEffectImmunityFeedback(attacker.game(), &attacker, *targetCreature, ImmunityType::CriticalHit);
            } else {
                resolution.result = AttackResultType::CriticalHit;
                debug(str(boost::format("computeAttack: critical hit: roll(%d), confirmation(%d),"
                                        " bonus(%d), defense(%d), critical threat(%d)") %
                          resolution.roll % confirmationRoll % attackBonus %
                          resolution.defense % criticalThreat),
                      LogChannel::Combat);
                applyBlasterDeflection(resolution, ranged, targetCreature, finalAttackBonus, weapon, feat);
                return resolution;
            }
        }
    }

    resolution.result = AttackResultType::HitSuccessful;
    debug(str(boost::format("computeAttack: hit: roll(%d), bonus(%d), defense(%d),"
                            " critical threat(%d)") %
              resolution.roll % finalAttackBonus % resolution.defense % criticalThreat),
          LogChannel::Combat);

    applyBlasterDeflection(resolution, ranged, targetCreature, finalAttackBonus, weapon, feat);
    return resolution;
}

int weaponBaseDamage(int amount, bool noDamage) {
    // A weapon with the no-damage property rolls no dice and has no one-point
    // floor: it hurts only through its bonus-damage properties (the Endar
    // Spire's end_onedam rifles deal exactly their +1).
    return noDamage ? std::max(amount, 0) : std::max(amount, 1);
}

struct RolledDamageDice {
    int total {0};
    std::string text;
};

static RolledDamageDice rollDamageDiceDetailed(int numDice, int die, int minPerDie = 0) {
    RolledDamageDice rolled;
    if (numDice <= 0 || die <= 0) {
        return rolled;
    }
    const int floor = (minPerDie > 1) ? std::min(minPerDie, die) : 0;
    if (floor > 1) {
        rolled.text = std::to_string(numDice) + "d" + std::to_string(die) + " min " + std::to_string(floor) + ": ";
    }
    for (int i = 0; i < numDice; ++i) {
        int raw = randomInt(1, die);
        int kept = (floor > 1 && raw < floor) ? floor : raw;
        rolled.total += kept;
        if (floor > 1) {
            if (i > 0) {
                rolled.text += ',';
            }
            if (kept != raw) {
                rolled.text += std::to_string(raw) + "->" + std::to_string(kept);
            } else {
                rolled.text += std::to_string(raw);
            }
        }
    }
    return rolled;
}

static int rollDamageDice(int numDice, int die, int minPerDie = 0) {
    return rollDamageDiceDetailed(numDice, die, minPerDie).total;
}

/**
 * One roll of damage dice with the diffsettings damage-percent rule applied
 * (a no-op at the game's fixed "normal" column). "PC" is a party member.
 */
static int rollDamageDiceForDifficulty(
    const Creature &attacker,
    const Object &target,
    int numDice,
    int die,
    int minPerDie = 0,
    std::string *diceLogOut = nullptr) {
    RolledDamageDice rolled = rollDamageDiceDetailed(numDice, die, minPerDie);
    if (diceLogOut && !rolled.text.empty()) {
        if (!diceLogOut->empty()) {
            *diceLogOut += "; ";
        }
        *diceLogOut += rolled.text;
    }
    Game &game = attacker.game();
    return adjustDamageRollForDifficulty(
        game.services().game.difficultyOptions, rolled.total, numDice * die,
        game.party().isMember(attacker), game.party().isMember(target),
        [](int n) { return n > 0 ? randomInt(0, n - 1) : 0; });
}

static void computeWeaponDamage(
    const Creature &attacker, const Object &target, const Item &weapon,
    AttackBuffer::Source source, AttackResultType result,
    int damageBonus, DamagePacket &damage,
    std::string *diceLogOut = nullptr,
    bool allowStyleFloor = true,
    std::string *focusRiderLogOut = nullptr) {

    if (diceLogOut) {
        diceLogOut->clear();
    }
    if (focusRiderLogOut) {
        focusRiderLogOut->clear();
    }

    int multiplier = result == AttackResultType::CriticalHit
                         ? weapon.criticalHitMultiplier()
                         : 1;
    if (result == AttackResultType::CriticalHit && weapon.isLightsaber()) {
        // Shien (a K2 lightsaber form): +1 critical multiplier.
        multiplier += forms::criticalMultiplierModifier(attacker.saberFormInEffect());
    }
    bool offHand = source == AttackBuffer::Source::Offhand;

    int amount = multiplier * (damageBonus + attacker.getPhysicalDamageBonus(&weapon, offHand));
    if (isPureNonForceHero(attacker)) {
        amount += 3 + (attacker.attributes().getAggregateLevel() / 2);
    }
    int minPerDie = 0;
    if (allowStyleFloor) {
        if (!weapon.isRanged() &&
            attacker.hasEffectiveFeat(static_cast<FeatType>(tactical_abilities::kFeatStyleGreatWeapon)) &&
            attacker.isTwoHandedMeleeWeapon(&weapon)) {
            minPerDie = sw5e::minimumDamageDieThreshold(weapon.dieToRoll());
        } else if (weapon.isRanged() &&
                   attacker.hasEffectiveFeat(static_cast<FeatType>(tactical_abilities::kFeatStyleSnapshot)) &&
                   attacker.getSquareDistanceTo(target) <=
                       (sw5e::kSnapshotRangeMeters * sw5e::kSnapshotRangeMeters)) {
            minPerDie = sw5e::minimumDamageDieThreshold(weapon.dieToRoll());
        }
    }
    if (!hasActiveItemProperty(weapon, ItemProperty::NoDamage)) {
        for (int multiple = 0; multiple < multiplier; ++multiple) {
            amount += rollDamageDiceForDifficulty(
                attacker,
                target,
                weapon.numDice(),
                weapon.dieToRoll(),
                minPerDie,
                diceLogOut);
        }
    }

    amount += attacker.getMassiveCriticalDamage(
        &weapon, result == AttackResultType::CriticalHit);

    // COMBAT-6: Rifle (+1 weapon die), Heavy (+ability mod), Crushing (+Str mod) outside critical multiplier.
    if (result == AttackResultType::CriticalHit &&
        weapon.weaponFocusFeat() != FeatType::Invalid &&
        attacker.hasEffectiveFeat(weapon.weaponFocusFeat()) &&
        !hasActiveItemProperty(weapon, ItemProperty::NoDamage)) {
        switch (sw5e::weaponFocusCritRider(weapon.weaponFocusFeat(), weapon.isLightsaber())) {
        case sw5e::WeaponFocusCritRider::Rifle:
            if (weapon.dieToRoll() > 0) {
                const int extra = rollDamageDiceForDifficulty(
                    attacker, target, 1, weapon.dieToRoll(), minPerDie, nullptr);
                amount += extra;
                if (focusRiderLogOut) {
                    *focusRiderLogOut = "Critical (Rifle focus): +1d" + std::to_string(weapon.dieToRoll()) +
                                        " (+" + std::to_string(extra) + ")";
                }
            }
            break;
        case sw5e::WeaponFocusCritRider::Heavy: {
            const int mod = weapon.isRanged()
                                ? attacker.getEffectiveAbilityModifier(Ability::Dexterity)
                                : attacker.getEffectiveAbilityModifier(Ability::Strength);
            if (mod > 0) {
                amount += mod;
                if (focusRiderLogOut) {
                    *focusRiderLogOut = "Critical (Heavy focus): +" + std::to_string(mod);
                }
            }
            break;
        }
        case sw5e::WeaponFocusCritRider::Crushing: {
            const int mod = attacker.getEffectiveAbilityModifier(Ability::Strength);
            if (mod > 0) {
                amount += mod;
                if (focusRiderLogOut) {
                    *focusRiderLogOut = "Critical (Crushing focus): +" + std::to_string(mod);
                }
            }
            break;
        }
        default:
            break;
        }
    }

    if (result == AttackResultType::CriticalHit &&
        !weapon.isRanged() &&
        !hasActiveItemProperty(weapon, ItemProperty::NoDamage) &&
        weapon.dieToRoll() > 0) {
        if (const auto *traits = attacker.activeSpeciesTraits(); traits && traits->hasSavageAttacks) {
            const int savageExtra = rollDamageDiceForDifficulty(
                attacker, target, 1, weapon.dieToRoll(), minPerDie, nullptr);
            amount += savageExtra;
            if (diceLogOut) {
                if (!diceLogOut->empty()) {
                    *diceLogOut += "; ";
                }
                *diceLogOut += "Savage Attacks: +1d" + std::to_string(weapon.dieToRoll()) +
                               " (+" + std::to_string(savageExtra) + ")";
            }
        }
    }

    DamageType type = getPrimaryDamageType(weapon.damageFlags());
    damage.add(weaponBaseDamage(amount, hasActiveItemProperty(weapon, ItemProperty::NoDamage)), type);
    if (attacker.hasTargetLockOn(target)) {
        const int tlExtra = randomInt(1, 6);
        damage.add(tlExtra, type);
        if (diceLogOut) {
            if (!diceLogOut->empty()) {
                *diceLogOut += "; ";
            }
            *diceLogOut += "+1d6 Target Lock (" + std::to_string(tlExtra) + ")";
        }
    }
    damage.setDamageFlags(weapon.damageFlags());
    attacker.addPhysicalDamageModifiers(
        damage,
        dyn_cast<Creature>(&target),
        &weapon,
        offHand,
        multiplier);

    debug(str(boost::format("computeWeaponDamage: %s -> %s (%d)") % attacker.tag() % target.tag() % damage.total()),
          LogChannel::Combat);
}

static int getUnarmedDamageDie(const Creature &attacker) {
    if (const auto *traits = attacker.activeSpeciesTraits(); traits && traits->unarmedDieSides > 0) {
        return traits->unarmedDieSides;
    }
    return attacker.size() <= CreatureSize::Small ? 2 : 1;
}

static void computeUnarmedDamage(
    const Creature &attacker, const Object &target,
    AttackResultType result, int damageBonus, DamagePacket &damage) {

    int multiplier = (result == AttackResultType::CriticalHit) ? 2 : 1;

    int amount = multiplier * (damageBonus + attacker.getPhysicalDamageBonus(nullptr, false));
    // Unarmed Specialist (a K2 feat): the highest tier N adds Nd4.
    int specialistDice = k2feats::unarmedSpecialistDice([&attacker](FeatType feat) { return attacker.hasEffectiveFeat(feat); });
    for (int multiple = 0; multiple < multiplier; ++multiple) {
        amount += rollDamageDiceForDifficulty(attacker, target, 1, getUnarmedDamageDie(attacker));
        if (specialistDice > 0) {
            amount += rollDamageDiceForDifficulty(attacker, target, specialistDice, 4);
        }
    }

    amount += attacker.getMassiveCriticalDamage(
        nullptr, result == AttackResultType::CriticalHit);

    damage.add(std::max(amount, 1), DamageType::Bludgeoning);
    damage.setDamageFlags(static_cast<int>(DamageType::Bludgeoning));
    attacker.addPhysicalDamageModifiers(
        damage,
        dyn_cast<Creature>(&target),
        nullptr,
        false,
        multiplier);

    debug(str(boost::format("computeUnarmedDamage: %s -> %s (%d)") % attacker.tag() % target.tag() % damage.total()),
          LogChannel::Combat);
}

static bool grantsExtraMainHandAttack(FeatType feat) {
    switch (feat) {
    case FeatType::Flurry:
    case FeatType::ImprovedFlurry:
    case FeatType::WhirlwindAttack:
    case FeatType::RapidShot:
    case FeatType::ImprovedRapidShot:
    case FeatType::MultiShot:
        return true;
    default:
        return false;
    }
}

static int getSpecialAttackRollBonus(FeatType feat) {
    switch (feat) {
    case FeatType::PowerAttack:
    case FeatType::ImprovedPowerAttack:
    case FeatType::MasterPowerAttack:
        return -3;
    case FeatType::Flurry:
        return -4;
    case FeatType::ImprovedFlurry:
        return -2;
    case FeatType::WhirlwindAttack:
        return -1;
    default:
        return 0;
    }
}

static int getSpecialAttackDamageBonus(FeatType feat) {
    switch (feat) {
    case FeatType::PowerAttack:
        return 5;
    case FeatType::ImprovedPowerAttack:
        return 8;
    case FeatType::MasterPowerAttack:
        return 10;
    default:
        return 0;
    }
}

static int getSpecialAttackThreatBonus(
    FeatType feat,
    const Item *weapon) {

    int multiplier = 0;
    switch (feat) {
    case FeatType::CriticalStrike:
        multiplier = 1;
        break;
    case FeatType::ImprovedCriticalStrike:
        multiplier = 2;
        break;
    case FeatType::MasterCriticalStrike:
        multiplier = 3;
        break;
    default:
        break;
    }
    return multiplier * getBaseCriticalThreat(weapon);
}

static int getMeleeSpecialAttackDefensePenalty(FeatType feat) {
    switch (feat) {
    case FeatType::CriticalStrike:
    case FeatType::ImprovedCriticalStrike:
    case FeatType::MasterCriticalStrike:
        return 5;
    case FeatType::Flurry:
        return 4;
    case FeatType::ImprovedFlurry:
        return 2;
    case FeatType::WhirlwindAttack:
        return 1;
    default:
        return 0;
    }
}

static bool isCriticalStrikeFeat(FeatType feat) {
    switch (feat) {
    case FeatType::CriticalStrike:
    case FeatType::ImprovedCriticalStrike:
    case FeatType::MasterCriticalStrike:
        return true;
    default:
        return false;
    }
}

void AttackBuffer::addPhysicalAttacks(const Creature &attacker, const Object &target,
                                      FeatType feat) {
    _feat = feat;

    // COND-1 Shocked: an instant ability spent this round. The swing still
    // plays, as one forced miss with no damage and nothing triggered by it.
    if (attacker.consumeAttackRoundForfeit()) {
        auto weapon = attacker.getEquippedItem(InventorySlots::rightWeapon);
        _attacks.emplace_back(Source::Main, weapon && weapon->isRanged(), AttackResultType::Miss, 1,
                              AttackBonusBreakdown {}, 0, false);
        _attacks.back().fromReaction = true;
        return;
    }

    int mainHandAttacks = 1 + attacker.modifiedAttacks();
    if (grantsExtraMainHandAttack(feat)) {
        ++mainHandAttacks;
    }
    // Juyo (a K2 lightsaber form): one more attack per round.
    mainHandAttacks += forms::extraAttacks(attacker.saberFormInEffect());
    if (isPureNonForceHero(attacker) && attacker.attributes().getAggregateLevel() >= 6) {
        ++mainHandAttacks;
    }

    int attackRollBonus = getSpecialAttackRollBonus(feat);
    int damageBonus = getSpecialAttackDamageBonus(feat);

    auto main = attacker.getEquippedItem(InventorySlots::rightWeapon);
    if (!main) {
        auto gloves = attacker.getEquippedItem(InventorySlots::hands);
        int attackThreatBonus = getSpecialAttackThreatBonus(feat, gloves.get());
        for (int i = 0; i < mainHandAttacks; ++i) {
            addPhysicalAttack(
                attacker,
                target,
                nullptr,
                Source::Main,
                attackRollBonus,
                attackThreatBonus,
                damageBonus);
        }
        return;
    }

    int mainThreatBonus = getSpecialAttackThreatBonus(feat, main.get());
    for (int i = 0; i < mainHandAttacks; ++i) {
        addPhysicalAttack(
            attacker,
            target,
            main.get(),
            Source::Main,
            attackRollBonus,
            mainThreatBonus,
            damageBonus);
    }

    auto offhand = attacker.getOffhandAttackWeapon();
    if (offhand) {
        int offhandThreatBonus = getSpecialAttackThreatBonus(feat, offhand.get());
        addPhysicalAttack(
            attacker,
            target,
            offhand.get(),
            Source::Offhand,
            attackRollBonus,
            offhandThreatBonus,
            damageBonus);
    }
}

void AttackBuffer::resolveMeleeSpecialAttack(
    FeatType feat,
    Creature &attacker,
    Object &target,
    Game &game) {

    if (_attacks.empty() || _attacks.front().ranged) {
        return;
    }

    int defensePenalty = getMeleeSpecialAttackDefensePenalty(feat);
    if (defensePenalty != 0) {
        auto effect = game.newEffect<ACDecreaseEffect>(
            defensePenalty,
            ACBonus::Dodge,
            kAllDamageTypeFlags);
        attacker.applyEffect(
            std::move(effect),
            DurationType::Temporary,
            kSpecialAttackDefensePenaltyDuration);
    }

    if (!isCriticalStrikeFeat(feat) ||
        !isAttackSuccessful(_attacks.front().result)) {
        return;
    }

    auto *targetCreature = dyn_cast<Creature>(&target);
    if (!targetCreature || hasStunImmunity(*targetCreature)) {
        return;
    }

    int difficultyClass =
        attacker.attributes().getAggregateLevel() +
        attacker.getEffectiveAbilityModifier(Ability::Strength);
    // Versus the attacker, so a tuned boss's Legendary Resistance (RAID-3) can answer it.
    if (!targetCreature->rollSavingThrowVersus(
            1,
            difficultyClass,
            SavingThrowType::All,
            &attacker,
            tactical_abilities::CcCategory::Stun)) {
        _attacks.front().stunTarget = true;
    }
}

void AttackBuffer::addPhysicalAttack(
    const Creature &attacker,
    const Object &target,
    const Item *weapon,
    Source source,
    int attackRollBonus,
    int attackThreatBonus,
    int damageBonus,
    bool fromReaction,
    bool suppressStyleReroll) {

    bool offHand = source == Source::Offhand;
    const auto *targetCreature = dyn_cast<Creature>(&target);
    AttackBonusBreakdown attackBonusBreakdown = attacker.getAttackBonusBreakdown(
        targetCreature,
        weapon,
        offHand);
    attackBonusBreakdown.featBonus = attackRollBonus;
    const int heroBonus = isPureNonForceHero(attacker)
                              ? (2 + std::min(4, attacker.attributes().getAggregateLevel() / 5))
                              : 0;
    attackRollBonus = attackBonusBreakdown.total() + heroBonus;

    auto handItem = weapon
                        ? std::shared_ptr<Item>()
                        : attacker.getEquippedItem(InventorySlots::hands);
    const Item *criticalWeapon = weapon ? weapon : handItem.get();
    if (weapon && weapon->isLightsaber()) {
        // Soresu / Ataru (K2 lightsaber forms): threat range -1 / +1.
        attackThreatBonus += forms::threatRangeModifier(attacker.saberFormInEffect());
    }
    int criticalThreat = getCriticalThreat(criticalWeapon, attackThreatBonus);
    int damageFlags = weapon
                          ? weapon->damageFlags()
                          : static_cast<int>(DamageType::Bludgeoning);

    AttackResolution resolution = computeAttack(
        attacker,
        target,
        attackRollBonus,
        criticalThreat,
        damageFlags,
        weapon && weapon->isRanged(),
        weapon,
        _feat,
        fromReaction,
        suppressStyleReroll);

    debug(str(boost::format("attackroll: %s -> %s weapon(%s) roll(%d) bab(%d) str(%d) dex(%d) "
                            "effect(%d) feat(%d) total(%d) defense(%d) result(%d)") %
              attacker.tag() % target.tag() % (weapon ? weapon->blueprintResRef() : std::string("unarmed")) %
              resolution.roll % attackBonusBreakdown.baseAttackBonus %
              attackBonusBreakdown.strengthModifier % attackBonusBreakdown.dexterityModifier %
              attackBonusBreakdown.effectBonus % attackBonusBreakdown.featBonus %
              attackRollBonus % resolution.defense % static_cast<int>(resolution.result)),
          LogChannel::Combat);

    _attacks.emplace_back(
        source,
        weapon && weapon->isRanged(),
        resolution.result,
        resolution.roll,
        std::move(attackBonusBreakdown),
        resolution.defense,
        resolution.assuredHit);
    _attacks.back().firstDie = resolution.firstDie;
    _attacks.back().secondDie = resolution.secondDie;
    _attacks.back().edge = static_cast<int>(resolution.edge);
    _attacks.back().d20Hook = resolution.d20Hook;
    _attacks.back().fromReaction = fromReaction;
    _attacks.back().usedDuelistReroll =
        (resolution.d20Hook.hookApplied &&
         resolution.d20Hook.action == sw5e::RollHookAction::Reroll &&
         resolution.d20Hook.tag == "Duelist");
    _attacks.back().turnedByEquilibrium = resolution.turnedByEquilibrium;
    _attacks.back().damageFlags = damageFlags;
    _attacks.back().hasWeapon = (weapon != nullptr);
    _attacks.back().pureNonForceHeroBonus = heroBonus;
    _attacks.back().foeSlayerAttackBonus = resolution.foeSlayerAttackBonus;

    if (resolution.result == AttackResultType::Deflected && resolution.redirected && weapon) {
        _attacks.back().redirected = true;
        computeWeaponDamage(
            attacker,
            attacker,
            *weapon,
            source,
            AttackResultType::HitSuccessful,
            damageBonus,
            _attacks.back().redirectedDamage,
            nullptr,
            false);
        return;
    }

    if (!isAttackSuccessful(resolution.result)) {
        if (resolution.result == AttackResultType::Miss &&
            !(weapon && weapon->isRanged()) &&
            attacker.hasEffectiveFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneTitansPower))) {
            const int grazeDmg = attacker.getEffectiveAbilityModifier(Ability::Strength);
            if (grazeDmg > 0) {
                DamageType type = weapon ? getPrimaryDamageType(weapon->damageFlags()) : DamageType::Bludgeoning;
                _attacks.back().damage.add(grazeDmg, type);
                _attacks.back().damage.setDamageFlags(damageFlags);
                _attacks.back().titanGrazeDamage = grazeDmg;
            }
        }
        return;
    }

    if (weapon) {
        if (resolution.result == AttackResultType::CriticalHit &&
            weapon->weaponFocusFeat() != FeatType::Invalid &&
            attacker.hasEffectiveFeat(weapon->weaponFocusFeat()) &&
            !hasActiveItemProperty(*weapon, ItemProperty::NoDamage)) {
            _attacks.back().focusCritRider =
                sw5e::weaponFocusCritRider(weapon->weaponFocusFeat(), weapon->isLightsaber());
        }
        computeWeaponDamage(
            attacker,
            target,
            *weapon,
            source,
            resolution.result,
            damageBonus,
            _attacks.back().damage,
            &_attacks.back().damageDiceText,
            true,
            &_attacks.back().focusCritRiderLog);
    } else {
        computeUnarmedDamage(
            attacker,
            target,
            resolution.result,
            damageBonus,
            _attacks.back().damage);
    }
    if (resolution.foeSlayerAttackBonus == 0 && attacker.canUseFoeSlayer()) {
        const int foeSlayerDmg = attacker.tryConsumeFoeSlayerBonus();
        if (foeSlayerDmg > 0) {
            DamageType type = weapon ? getPrimaryDamageType(weapon->damageFlags()) : DamageType::Bludgeoning;
            _attacks.back().damage.add(foeSlayerDmg, type);
            _attacks.back().foeSlayerDamageBonus = foeSlayerDmg;
            attacker.game().floatingText().addMessage(
                attacker,
                "FOE SLAYER (+" + std::to_string(foeSlayerDmg) + " DMG)!");
        }
    }
    if (targetCreature && !targetCreature->isDead() && !targetCreature->isInCombat() &&
        attacker.consumeSurpriseAttack()) {
        const int surpriseDmg = rollDamageDiceForDifficulty(attacker, target, 2, 6, 0, nullptr);
        DamageType type = weapon ? getPrimaryDamageType(weapon->damageFlags()) : DamageType::Bludgeoning;
        _attacks.back().damage.add(surpriseDmg, type);
        attacker.game().floatingText().addMessage(
            attacker,
            "SURPRISE ATTACK (+" + std::to_string(surpriseDmg) + " DMG)!");
        if (auto *coop = attacker.game().coop(); coop && coop->isHost() && coop->freeMode()) {
            coop->hostSendCombatLog(
                &attacker,
                targetCreature,
                attacker.name() + " deals Surprise Attack (+2d6 = +" + std::to_string(surpriseDmg) + ") to " + targetCreature->name());
        }
    }
}

void AttackBuffer::addReactionAttack(
    const Creature &attacker,
    const Object &target,
    int extraDamage) {
    auto weapon = attacker.getEquippedItem(InventorySlots::rightWeapon);
    addPhysicalAttack(
        attacker,
        target,
        weapon.get(),
        Source::Main,
        0,
        0,
        std::max(0, extraDamage),
        /*fromReaction=*/true,
        /*suppressStyleReroll=*/false);
    _attacks.back().fromReaction = true;
}

void AttackBuffer::addBonusAttack(const Creature &attacker, const Object &target) {
    auto weapon = attacker.getEquippedItem(InventorySlots::rightWeapon);
    addPhysicalAttack(attacker, target, weapon.get(), Source::Main, 0, 0, 0);
    _attacks.back().fromBonusAttack = true;
}

void AttackBuffer::addGwmRepeatAttack(
    const Creature &attacker,
    const Object &target,
    const Item *weapon) {

    const auto *targetCreature = dyn_cast<Creature>(&target);
    AttackBonusBreakdown attackBonusBreakdown = attacker.getAttackBonusBreakdown(
        targetCreature,
        weapon,
        /*offHand=*/false);
    const int heroBonus = isPureNonForceHero(attacker)
                              ? (2 + std::min(4, attacker.attributes().getAggregateLevel() / 5))
                              : 0;
    const int attackRollBonus = attackBonusBreakdown.total() + heroBonus;
    const int criticalThreat = getCriticalThreat(weapon, 0);
    const int damageFlags = static_cast<int>(DamageType::Bludgeoning);

    AttackResolution resolution = computeAttack(
        attacker,
        target,
        attackRollBonus,
        criticalThreat,
        damageFlags,
        /*ranged=*/false,
        weapon,
        FeatType::Invalid,
        /*fromReaction=*/false,
        /*suppressStyleReroll=*/true);

    _attacks.emplace_back(
        Source::Main,
        false,
        resolution.result,
        resolution.roll,
        std::move(attackBonusBreakdown),
        resolution.defense,
        resolution.assuredHit);
    _attacks.back().firstDie = resolution.firstDie;
    _attacks.back().secondDie = resolution.secondDie;
    _attacks.back().edge = static_cast<int>(resolution.edge);
    _attacks.back().d20Hook = resolution.d20Hook;
    _attacks.back().fromGwmRepeat = true;
    _attacks.back().turnedByEquilibrium = resolution.turnedByEquilibrium;
    _attacks.back().damageFlags = damageFlags;
    _attacks.back().hasWeapon = (weapon != nullptr);
    _attacks.back().pureNonForceHeroBonus = heroBonus;
    _attacks.back().foeSlayerAttackBonus = resolution.foeSlayerAttackBonus;

    if (!isAttackSuccessful(resolution.result)) {
        return;
    }

    const int strDmg = attacker.getEffectiveAbilityModifier(Ability::Strength);
    if (strDmg > 0) {
        _attacks.back().damage.add(strDmg, DamageType::Bludgeoning);
    }
    if (resolution.foeSlayerAttackBonus == 0 && attacker.canUseFoeSlayer()) {
        const int foeSlayerDmg = attacker.tryConsumeFoeSlayerBonus();
        if (foeSlayerDmg > 0) {
            _attacks.back().damage.add(foeSlayerDmg, DamageType::Bludgeoning);
            _attacks.back().foeSlayerDamageBonus = foeSlayerDmg;
            attacker.game().floatingText().addMessage(
                attacker,
                "FOE SLAYER (+" + std::to_string(foeSlayerDmg) + " DMG)!");
        }
    }
    if (!_attacks.back().damage.empty()) {
        _attacks.back().damage.setDamageFlags(damageFlags);
    }
}

void AttackBuffer::resolveDamage(Creature &attacker, Object &target) {
    std::weak_ptr<Object> attackerWeak;
    if (auto live = attacker.game().getObjectById(attacker.id()); live.get() == &attacker) {
        attackerWeak = live;
    }
    for (Attack &attack : _attacks) {
        if (attack.damage.empty()) {
            continue;
        }
        attack.damage.setAttackContext(
            !attack.ranged,
            attack.fromReaction,
            attackerWeak,
            attack.hasWeapon,
            attack.source == Source::Offhand);
        attack.damage.resolve(target);
    }
}

void AttackBuffer::resolve(Creature &attacker, Object &target) {
    if (_attacks.empty()) {
        throw std::logic_error("Physical attack buffer is empty");
    }

    resolveDamage(attacker, target);
    std::weak_ptr<Object> targetWeak;
    if (auto live = target.game().getObjectById(target.id()); live.get() == &target) {
        targetWeak = live;
    }
    for (Attack &attack : _attacks) {
        if (attack.redirected && !attack.redirectedDamage.empty()) {
            attack.redirectedDamage.setAttackContext(false, true, targetWeak, true);
            attack.redirectedDamage.resolve(attacker);
        }
    }
    if (auto *targetCreature = dyn_cast<Creature>(&target)) {
        const bool anyRanged = std::any_of(_attacks.begin(), _attacks.end(), [](const Attack &a) { return a.ranged; });
        if (anyRanged) {
            targetCreature->markUnderRangedFire();
        }
    }
    attacker.setLastAttackResult(_attacks.back().result);
    auto weapon = attacker.getEquippedItem(
        _attacks.back().source == Source::Offhand ? InventorySlots::leftWeapon : InventorySlots::rightWeapon);
    attacker.setLastWeaponUsed(weapon ? weapon->id() : script::kObjectInvalid);

    if (auto *targetCreature = dyn_cast<Creature>(&target)) {
        targetCreature->runAttackedScript(attacker.id());
    } else if (auto *targetPlaceable = dyn_cast<Placeable>(&target)) {
        targetPlaceable->runMeleeAttackedScript(attacker.id());
    } else if (auto *targetDoor = dyn_cast<Door>(&target)) {
        targetDoor->runMeleeAttackedScript(attacker.id());
    }
}

void AttackBuffer::applyEffects(
    Attack &attack,
    Creature &attacker,
    Object &target,
    Game &game) {

    // Failed ranged attacks do not produce floating miss text.
    if (!attack.ranged && !isAttackSuccessful(attack.result)) {
        game.floatingText().addMiss(attacker, target);
    }
    if (!attack.damage.empty()) {
        auto effect = game.newEffect<DamageEffect>(
            std::move(attack.damage));
        effect->setFromReaction(attack.fromReaction);
        auto liveAttacker = game.getObjectById(attacker.id());
        if (liveAttacker.get() == &attacker) {
            effect->setSaveFacingCreator(liveAttacker);
        }
        target.applyEffect(std::move(effect), DurationType::Instant);
    }
    if (attack.result == AttackResultType::CriticalHit) {
        if (auto *targetCreature = dyn_cast<Creature>(&target); targetCreature && !targetCreature->isDead()) {
            if (attack.focusCritRider == sw5e::WeaponFocusCritRider::Sidearm) {
                targetCreature->setNextIncomingAttackAdvantage(sw5e::kWeaponFocusRiderDurationSeconds);
                if (auto *coop = game.coop(); coop && coop->isHost() && coop->freeMode()) {
                    coop->hostSendCombatLog(
                        &attacker,
                        targetCreature,
                        "Critical (Sidearm focus): next attack against " + targetCreature->name() + " has advantage");
                }
            } else if (attack.focusCritRider == sw5e::WeaponFocusCritRider::Blade) {
                targetCreature->setNextAttackDisadvantage(sw5e::kWeaponFocusRiderDurationSeconds);
                if (auto *coop = game.coop(); coop && coop->isHost() && coop->freeMode()) {
                    coop->hostSendCombatLog(
                        &attacker,
                        targetCreature,
                        "Critical (Blade focus): " + targetCreature->name() + "'s next attack has disadvantage");
                }
            }
        }
    }
    if (attack.redirected && !attacker.isDead()) {
        if (!attack.redirectedDamage.empty()) {
            auto effect = game.newEffect<DamageEffect>(std::move(attack.redirectedDamage));
            effect->setFromReaction(true); // COMBAT-2: a redirected bolt is a reaction
            auto liveTarget = game.getObjectById(target.id());
            if (liveTarget.get() == &target) {
                effect->setSaveFacingCreator(liveTarget);
            }
            attacker.applyEffect(std::move(effect), DurationType::Instant);
        }
        incrementRedirectShotCount();
        if (auto *defender = dyn_cast<Creature>(&target)) {
            defender->mutableCombatStats().boltsRedirected += 1;
        }
        game.floatingText().addMessage(target, "REDIRECTED!");
        if (!graphics::isNoGpuMode()) {
            if (auto atkModel = std::dynamic_pointer_cast<scene::ModelSceneNode>(attacker.sceneNode())) {
                atkModel->triggerHitRecoil(attacker.position() - target.position(), 1.05f);
            }
        }
        if (auto *coop = game.coop(); coop && coop->isHost() && coop->freeMode()) {
            coop->hostSendCombatLog(dyn_cast<Creature>(&target), &attacker, target.name() + " redirects blaster bolt back at " + attacker.name());
        }
    }
    if (attack.stunTarget) {
        auto effect = game.newEffect<StunnedEffect>();
        if (auto *coop = game.coop(); coop && coop->isSandboxHost()) {
            effect->setSaveFacingCreator(game.getObjectById(attacker.id()));
        }
        target.applyEffect(
            std::move(effect),
            DurationType::Temporary,
            kCriticalStrikeStunDuration);
    }
}

void AttackBuffer::signalAttack(
    Attack &attack,
    Game &game,
    ServicesView &services,
    Creature &attacker,
    Object &target) {

    addCombatFeedback(game, services, attacker, target, attack);
    playAttackSounds(attack, game, services, attacker, target);
    bool landed = isAttackSuccessful(attack.result);
    bool deflected = attack.result == AttackResultType::Deflected;
    bool parried = attack.result == AttackResultType::Parried;
    bool crit = attack.result == AttackResultType::CriticalHit;
    if (landed) {
        attacker.mutableCombatStats().hitsLanded += 1;
        if (crit) {
            attacker.mutableCombatStats().critsLanded += 1;
        }
    }
    if (auto *tcStats = dyn_cast<Creature>(&target)) {
        if (deflected) {
            tcStats->mutableCombatStats().shotsDeflected += 1;
        }
        if (parried) {
            tcStats->mutableCombatStats().attacksParried += 1;
        }
    }
    if (attack.ranged) {
        if (auto *tc = dyn_cast<Creature>(&target)) {
            tc->markUnderRangedFire();
        }
    }
    if (landed && !graphics::isNoGpuMode()) {
        if (auto targetModel = std::dynamic_pointer_cast<scene::ModelSceneNode>(target.sceneNode())) {
            targetModel->triggerHitRecoil(target.position() - attacker.position(), crit ? 1.55f : (attack.ranged ? 0.75f : 1.0f));
        }
    }
    if (auto *coop = game.coop()) {
        coop->onCombatHit(attacker, target,
                          target.position() + glm::vec3(0.0f, 0.0f, 1.0f),
                          attack.ranged, landed, deflected, parried, crit);
        if (coop->isHost() && coop->freeMode()) {
            int totalRoll = attack.roll + attack.attackBonusBreakdown.total() + attack.pureNonForceHeroBonus +
                            attack.d20Hook.bonus + attack.foeSlayerAttackBonus;
            int dmg = attack.damage.empty() ? 0 : game.scaleDamageForDifficulty(attack.damage.resolvedDamage(), target);
            std::string verb = deflected ? " deflected by "
                             : parried   ? " parried by "
                             : landed    ? (crit ? " CRIT " : " hits ")
                                         : " misses ";
            std::string d20Text = attack.d20Hook.hookApplied
                                      ? sw5e::describeD20WithHook(attack.d20Hook)
                                      : sw5e::describeD20(attack.roll, attack.firstDie, attack.secondDie,
                                                          static_cast<sw5e::Edge>(attack.edge));
            std::string summary = attacker.name() + verb + target.name() +
                                  " (d20 " + d20Text +
                                  " -> " + std::to_string(totalRoll) +
                                  " vs Def " + std::to_string(attack.defense);
            if (landed && dmg > 0) {
                summary += ", " + std::to_string(dmg) + " dmg";
                if (!attack.damageDiceText.empty()) {
                    summary += " [" + attack.damageDiceText + "]";
                }
                if (attack.foeSlayerDamageBonus > 0) {
                    summary += " [Foe Slayer +" + std::to_string(attack.foeSlayerDamageBonus) + "]";
                }
            } else if (attack.titanGrazeDamage > 0 && dmg > 0) {
                summary += ", " + std::to_string(dmg) + " Titan's Power graze";
            } else if (attack.turnedByEquilibrium) {
                summary += ", Equilibrium Mastery -PB";
            }
            if (attack.foeSlayerAttackBonus > 0) {
                summary += " [Foe Slayer +" + std::to_string(attack.foeSlayerAttackBonus) + " atk]";
            }
            summary += ")";
            coop->hostSendCombatLog(&attacker, &target, summary);
            if (landed && !attack.focusCritRiderLog.empty()) {
                coop->hostSendCombatLog(&attacker, &target, attack.focusCritRiderLog);
            }
        }
    }
    hitvisuals::presentAttack(game, services, target, attack.ranged,
                              landed, deflected,
                              attack.damage.damageFlags(),
                              parried);
    if (!attack.ranged && parried) {
        if (auto *targetCreature = dyn_cast<Creature>(&target);
            targetCreature && !targetCreature->isDead() &&
            attacker.areLightsabersPowered() && targetCreature->areLightsabersPowered()) {
            attacker.onSaberParryClash(*targetCreature);
        }
    }
    auto *targetCreature = dyn_cast<Creature>(&target);
    bool targetWasAlive = targetCreature && !targetCreature->isDead();
    applyEffects(attack, attacker, target, game);
    // Weapon on-hit properties (design note c11_data, "Item properties").
    if (isAttackSuccessful(attack.result) && targetCreature && !targetCreature->isDead() &&
        !attack.fromReaction && !attack.fromGwmRepeat) {
        auto isCreatureWeaponItem = [](const Item &it) {
            return it.isEquippable(InventorySlots::cWeaponL) ||
                   it.isEquippable(InventorySlots::cWeaponR) ||
                   it.isEquippable(InventorySlots::cWeaponB);
        };
        auto weapon = attacker.getEquippedItem(
            attack.source == Source::Offhand ? InventorySlots::leftWeapon : InventorySlots::rightWeapon);
        if (weapon) {
            const bool naturalInHand = isCreatureWeaponItem(*weapon);
            if (!naturalInHand || !weapon->customProperties().empty()) {
                applyOnHitProperties(game, services, attacker, *weapon, *targetCreature, /*customOnly=*/naturalInHand);
            }
        } else if (!attacker.getEquippedItem(InventorySlots::rightWeapon) &&
                   !attacker.getEquippedItem(InventorySlots::leftWeapon)) {
            std::shared_ptr<Item> natural;
            const std::array<int, 3> slots = (attack.source == Source::Offhand)
                                                 ? std::array<int, 3> {InventorySlots::cWeaponL, InventorySlots::cWeaponR, InventorySlots::cWeaponB}
                                                 : std::array<int, 3> {InventorySlots::cWeaponR, InventorySlots::cWeaponL, InventorySlots::cWeaponB};
            for (int slot : slots) {
                auto candidate = attacker.getEquippedItem(slot);
                if (candidate) {
                    natural = std::move(candidate);
                    break;
                }
            }
            if (natural && !natural->customProperties().empty()) {
                applyOnHitProperties(game, services, attacker, *natural, *targetCreature, /*customOnly=*/true);
            }
        }
    }
    if (!attack.fromReaction && !attack.fromGwmRepeat) {
        if (isAttackSuccessful(attack.result)) {
            const int attackTotal = attack.roll + attack.attackBonusBreakdown.total() + attack.pureNonForceHeroBonus +
                                    attack.d20Hook.bonus + attack.foeSlayerAttackBonus;
            tactical_abilities::applyArmedManeuverOnHit(
                game,
                attacker,
                target,
                attackTotal,
                attack.roll,
                attack.damageFlags,
                attack.ranged);
        } else if (targetCreature &&
                   (attack.result == AttackResultType::Miss ||
                    (!attack.ranged && attack.result == AttackResultType::Parried))) {
            tactical_abilities::tryTriggerMissReaction(game, attacker, *targetCreature, attack.ranged);
        }
    }
    if (!attack.ranged && !attack.fromReaction && isAttackSuccessful(attack.result) &&
        targetCreature && !targetCreature->isDead()) {
        tactical_abilities::tryTriggerDefenseMasteryShove(game, attacker, *targetCreature);
    }
    if (!attack.fromReaction && isAttackSuccessful(attack.result) &&
        targetCreature && !targetCreature->isDead()) {
        targetCreature->tryTriggerReactiveArmor(attacker);
    }
    const bool targetKilledByDirectHit =
        isAttackSuccessful(attack.result) && targetWasAlive && targetCreature->isDead();
    if (!attacker.isDead() && !attack.ranged && !attack.fromReaction && !attack.fromBonusAttack &&
        !attack.fromGwmRepeat && !attack.usedDuelistReroll &&
        (attack.result == AttackResultType::Miss || attack.result == AttackResultType::Parried) &&
        targetCreature && !targetCreature->isDead() && !targetCreature->plotFlag() &&
        attacker.hasEffectiveFeat(static_cast<FeatType>(tactical_abilities::kFeatMasteryGreatWeapon)) &&
        attacker.getEffectiveAbilityModifier(Ability::Strength) > 0) {
        auto mainWeapon = attacker.getEquippedItem(InventorySlots::rightWeapon);
        if (attacker.isTwoHandedMeleeWeapon(mainWeapon.get()) && attacker.tryConsumeGwmRepeat()) {
            AttackBuffer repeat;
            repeat.addGwmRepeatAttack(attacker, target, mainWeapon.get());
            repeat.resolve(attacker, target);
            repeat.signal(game, services, attacker, target);
            game.floatingText().addMessage(attacker, "GWM REPEAT!");
        }
    }
    if (!attack.fromReaction && !attack.fromBonusAttack && !attack.fromGwmRepeat &&
        targetCreature != nullptr && (crit || targetKilledByDirectHit)) {
        if (!attack.ranged &&
            attacker.hasEffectiveFeat(static_cast<FeatType>(tactical_abilities::kFeatMasteryGreatWeapon))) {
            tactical_abilities::grantBonusAttackOnCritOrKill(game, attacker, target, true, "GREAT WEAPON MASTERY");
        } else if (attacker.hasEffectiveFeat(static_cast<FeatType>(tactical_abilities::kFeatFanatic))) {
            tactical_abilities::grantBonusAttackOnCritOrKill(game, attacker, target, false, "FANATIC");
        }
    }
}

void AttackBuffer::playAttackSounds(
    const Attack &attack,
    Game &game,
    ServicesView &services,
    Creature &attacker,
    Object &target) {
    // Presentation (K2 behaviour): a melee hit plays the weapon's sound for
    // the target's material, a parried or deflected blow the parry sound.
    // The attacker grunts (leader always, others 20%) and calls a critical.
    if (attack.result == AttackResultType::CriticalHit) {
        attacker.bark(resource::SoundSetEntry::CriticalHit, 100);
    } else {
        attacker.bark(static_cast<resource::SoundSetEntry>(
                          static_cast<int>(resource::SoundSetEntry::AttackGrunt1) + cosmeticRandomInt(0, 2)),
                      20);
    }
    if (attack.ranged && attack.result != AttackResultType::Deflected) {
        return;
    }
    auto &twoDas = services.resource.twoDas;
    std::string family;
    Creature *soundCreature = &attacker;
    if (attack.ranged) {
        family = "parry";
        if (auto *defender = dyn_cast<Creature>(&target)) {
            soundCreature = defender;
        }
    } else if (isAttackSuccessful(attack.result)) {
        family = combatsounds::targetMaterial(twoDas, target);
    } else if (attack.result == AttackResultType::Parried || attack.result == AttackResultType::Deflected) {
        family = "parry";
    } else {
        return;
    }
    int row = combatsounds::weaponSoundRow(twoDas, *soundCreature);
    std::string sound(combatsounds::weaponSound(twoDas, row, family, cosmeticRandomInt(0, 1)));
    game.playSoundCue("hit", sound, target.position() + glm::vec3(0.0f, 0.0f, 1.0f));
}

void AttackBuffer::signal(
    Game &game,
    ServicesView &services,
    Creature &attacker,
    Object &target) {

    for (Attack &attack : _attacks) {
        signalAttack(attack, game, services, attacker, target);
    }
}

void AttackBuffer::prepareMeleeSequence(
    const IAnimations &animations,
    const std::vector<std::string> &attackAnimations) {

    if (_attacks.empty()) {
        throw std::logic_error("Physical attack buffer is empty");
    }
    if (std::any_of(
            _attacks.begin(),
            _attacks.end(),
            [](const Attack &attack) { return attack.ranged; })) {
        throw std::logic_error("Ranged attack in melee sequence");
    }
    if (attackAnimations.size() != _attacks.size()) {
        throw std::logic_error(
            "Melee attack animation count does not match attack count");
    }

    for (size_t index = 0; index < _attacks.size(); ++index) {
        Attack &attack = _attacks[index];
        attack.impactTimeMilliseconds =
            animations.getMeleeImpactTime(attackAnimations[index], index);
        attack.meleeSignaled = false;
    }
    _pendingMeleeAttacks = _attacks.size();
    _meleeSequencePrepared = true;
}

size_t AttackBuffer::signalReadyMelee(
    int elapsedMilliseconds,
    Game &game,
    ServicesView &services,
    Creature &attacker,
    Object &target) {

    if (!_meleeSequencePrepared) {
        throw std::logic_error("Melee attack sequence is not prepared");
    }
    if (!hasPendingMelee()) {
        return 0;
    }

    std::vector<size_t> ready;
    ready.reserve(_pendingMeleeAttacks);
    for (size_t index = 0; index < _attacks.size(); ++index) {
        const Attack &attack = _attacks[index];
        if (!attack.meleeSignaled &&
            elapsedMilliseconds >= attack.impactTimeMilliseconds) {
            ready.push_back(index);
        }
    }
    std::stable_sort(
        ready.begin(),
        ready.end(),
        [this](size_t left, size_t right) {
            return _attacks[left].impactTimeMilliseconds <
                   _attacks[right].impactTimeMilliseconds;
        });

    for (size_t index : ready) {
        Attack &attack = _attacks[index];
        signalAttack(attack, game, services, attacker, target);
        attack.meleeSignaled = true;
        --_pendingMeleeAttacks;
    }
    return ready.size();
}

int AttackBuffer::latestMeleeImpactMilliseconds() const {
    if (!_meleeSequencePrepared) {
        throw std::logic_error("Melee attack sequence is not prepared");
    }
    int latest = 0;
    for (const Attack &attack : _attacks) {
        latest = std::max(latest, attack.impactTimeMilliseconds);
    }
    return latest;
}

void AttackBuffer::discardPendingMelee() {
    if (!_meleeSequencePrepared) {
        return;
    }
    for (Attack &attack : _attacks) {
        attack.meleeSignaled = true;
    }
    _pendingMeleeAttacks = 0;
}

bool AttackBuffer::hasPendingMelee() const {
    return _meleeSequencePrepared && _pendingMeleeAttacks != 0;
}

bool AttackBuffer::hasRangedAttack() const {
    return std::any_of(_attacks.begin(), _attacks.end(), [](const Attack &attack) { return attack.ranged; });
}

static constexpr int kStrRefAttackSummary = 42042;
static constexpr int kStrRefAttackSuccessVerb = 42043;
static constexpr int kStrRefAttackFailureVerb = 42044;
static constexpr int kStrRefAttackFeat = 42046;
static constexpr int kStrRefAttackRoll = 42119;
static constexpr int kStrRefAttackRollSuccess = 42133;
static constexpr int kStrRefAttackRollFailure = 42134;
static constexpr int kStrRefAttackBreakdown = 42146;
static constexpr int kStrRefStrengthModifier = 42154;
static constexpr int kStrRefMainhand = 42314;
static constexpr int kStrRefOffhand = 42315;
static constexpr int kStrRefAttackRollComponent = 42316;
static constexpr int kStrRefMeleeOnRangedBonus = 42317;
static constexpr int kStrRefFeatAttackBonus = 42318;
static constexpr int kStrRefCloseProximityRangedBonus = 42330;
static constexpr int kStrRefWeaponFocusBonus = 42331;
static constexpr int kStrRefEffectBonus = 42332;
static constexpr int kStrRefDualWieldPenalty = 42333;
static constexpr int kStrRefSmallOffhandBonus = 42334;
static constexpr int kStrRefDexterityModifier = 42375;
static constexpr int kStrRefAutomaticHit = 42390;
static constexpr int kStrRefAutomaticMiss = 42391;
static constexpr int kStrRefBaseAttackBonus = 42392;

static std::string getFeedbackString(
    Game &game,
    ServicesView &,
    int strRef,
    std::initializer_list<std::pair<int, std::string>> tokens) {

    return feedbackText(game, strRef, tokens);
}

void AttackBuffer::addCombatFeedback(
    Game &game,
    ServicesView &services,
    const Creature &attacker,
    const Object &target,
    const Attack &attack) const {

    if (game.isTSL()) {
        return;
    }

    auto leader = game.party().getLeader();
    if (!leader) {
        return;
    }

    bool broadcastFromAttacker = canReceiveCombatFeedback(*leader, attacker);
    const auto *targetCreature = dyn_cast<Creature>(&target);
    bool broadcastFromTarget = targetCreature &&
                               canReceiveCombatFeedback(*leader, *targetCreature);
    int broadcasts = static_cast<int>(broadcastFromAttacker) +
                     static_cast<int>(broadcastFromTarget);
    if (broadcasts == 0) {
        return;
    }

    const std::string &attackerName = attacker.name();
    const std::string &targetName = target.name();

    bool successful = isAttackSuccessful(attack.result);
    std::string feedback = getFeedbackString(
        game,
        services,
        kStrRefAttackSummary,
        {
            {0, attackerName},
            {1, services.resource.strings.getText(
                    successful ? kStrRefAttackSuccessVerb : kStrRefAttackFailureVerb)},
            {2, targetName},
        });
    feedback += ". ";

    if (isPhysicalAttackFeat(_feat)) {
        auto feat = services.game.feats.get(_feat);
        feedback += getFeedbackString(
            game,
            services,
            kStrRefAttackFeat,
            {{0, feat->name}});
        feedback += ". ";
    }

    feedback += getFeedbackString(
        game,
        services,
        kStrRefAttackRoll,
        {
            {0, services.resource.strings.getText(
                    successful ? kStrRefAttackRollSuccess : kStrRefAttackRollFailure)},
            {1, std::to_string(
                    attack.roll + attack.attackBonusBreakdown.total())},
            {2, std::to_string(attack.defense)},
            {3, std::to_string(
                    attack.damage.empty()
                        ? 0
                        : game.scaleDamageForDifficulty(
                              attack.damage.resolvedDamage(), target))},
        });
    if (successful && !attack.damageDiceText.empty()) {
        feedback += " [" + attack.damageDiceText + "]";
    } else if (!successful && attack.turnedByEquilibrium) {
        feedback += " [Equilibrium Mastery -PB]";
    }

    for (int broadcast = 0; broadcast < broadcasts; ++broadcast) {
        game.messageLog().add(
            MessageLog::kFeedbackMessageType,
            MessageLog::Style::Combat,
            feedback);
    }

    const AttackBonusBreakdown &bonus = attack.attackBonusBreakdown;
    std::string breakdown = getFeedbackString(
        game,
        services,
        kStrRefAttackBreakdown,
        {
            {0, services.resource.strings.getText(
                    attack.source == Source::Main
                        ? kStrRefMainhand
                        : kStrRefOffhand)},
            {1, std::to_string(
                    attack.roll + attack.attackBonusBreakdown.total())},
        });
    breakdown += getFeedbackString(
        game,
        services,
        kStrRefAttackRollComponent,
        {{0, std::to_string(attack.roll)}});

    if (!attack.assuredHit && attack.roll == 20) {
        breakdown += " ";
        breakdown += services.resource.strings.getText(kStrRefAutomaticHit);
    } else if (!attack.assuredHit && attack.roll == 1) {
        breakdown += " ";
        breakdown += services.resource.strings.getText(kStrRefAutomaticMiss);
    } else {
        breakdown += getFeedbackString(
            game,
            services,
            kStrRefBaseAttackBonus,
            {{0, std::to_string(bonus.baseAttackBonus)}});

        if (bonus.dualWieldPenalty != 0) {
            breakdown += getFeedbackString(
                game,
                services,
                kStrRefDualWieldPenalty,
                {{0, std::to_string(bonus.dualWieldPenalty)}});
        }
        if (bonus.smallOffhandBonus != 0) {
            breakdown += getFeedbackString(
                game,
                services,
                kStrRefSmallOffhandBonus,
                {{0, std::to_string(bonus.smallOffhandBonus)}});
        }
        if (_feat != FeatType::Invalid && bonus.featBonus != 0) {
            auto feat = services.game.feats.get(_feat);
            breakdown += getFeedbackString(
                game,
                services,
                kStrRefFeatAttackBonus,
                {
                    {0, feat->name},
                    {1, std::to_string(bonus.featBonus)},
                });
        }
        if (bonus.duelingBonus != 0) {
            auto feat = services.game.feats.get(bonus.duelingFeat);
            breakdown += getFeedbackString(
                game,
                services,
                kStrRefFeatAttackBonus,
                {
                    {0, feat->name},
                    {1, std::to_string(bonus.duelingBonus)},
                });
        }
        if (bonus.closeProximityRangedBonus != 0) {
            breakdown += getFeedbackString(
                game,
                services,
                kStrRefCloseProximityRangedBonus,
                {{0, std::to_string(bonus.closeProximityRangedBonus)}});
        }
        if (bonus.meleeOnRangedBonus != 0) {
            breakdown += getFeedbackString(
                game,
                services,
                kStrRefMeleeOnRangedBonus,
                {{0, std::to_string(bonus.meleeOnRangedBonus)}});
        }
        if (bonus.dexterityModifier != 0) {
            breakdown += getFeedbackString(
                game,
                services,
                kStrRefDexterityModifier,
                {{0, std::to_string(bonus.dexterityModifier)}});
        } else if (bonus.strengthModifier != 0) {
            breakdown += getFeedbackString(
                game,
                services,
                kStrRefStrengthModifier,
                {{0, std::to_string(bonus.strengthModifier)}});
        }
        if (bonus.weaponFocusBonus != 0) {
            breakdown += getFeedbackString(
                game,
                services,
                kStrRefWeaponFocusBonus,
                {{0, std::to_string(bonus.weaponFocusBonus)}});
        }
        if (bonus.effectBonus != 0) {
            breakdown += getFeedbackString(
                game,
                services,
                kStrRefEffectBonus,
                {{0, std::to_string(bonus.effectBonus)}});
        }
    }

    for (int broadcast = 0; broadcast < broadcasts; ++broadcast) {
        game.messageLog().add(
            MessageLog::kFeedbackMessageType,
            MessageLog::Style::Normal,
            breakdown);
    }
}

AttackResultType AttackBuffer::result() const {
    AttackResultType sorted[] {
        AttackResultType::Invalid,
        AttackResultType::Miss,
        AttackResultType::AttackResisted,
        AttackResultType::AttackFailed,
        AttackResultType::Parried,
        AttackResultType::Deflected,
        AttackResultType::HitSuccessful,
        AttackResultType::CriticalHit,
        AttackResultType::AutomaticHit,
    };
    ArrayRef<AttackResultType> sortedByScore(sorted);

    unsigned bestIndex = 0;

    for (const Attack &attack : _attacks) {
        for (unsigned i = 0; i < sortedByScore.size(); ++i) {
            if (sortedByScore[i] == attack.result) {
                bestIndex = std::max(bestIndex, i);
            }
        }
    }

    return sortedByScore[bestIndex];
}

bool AttackBuffer::hasRedirectedShot() const {
    return std::any_of(_attacks.begin(), _attacks.end(), [](const Attack &attack) {
        return attack.redirected;
    });
}

std::shared_ptr<Item> determineProjectileWeapon(Creature &attacker, Projectile::Source source) {
    int slot = (source == Projectile::Main)
                   ? InventorySlots::rightWeapon
                   : InventorySlots::leftWeapon;

    std::shared_ptr<Item> weapon(attacker.getEquippedItem(slot));
    if (!weapon) {
        slot = (source == Projectile::Main)
                   ? InventorySlots::leftWeapon
                   : InventorySlots::rightWeapon;

        weapon = attacker.getEquippedItem(slot);
    }

    return weapon;
}

static glm::vec3 determineProjectileOrigin(scene::ModelSceneNode &model, Projectile::Source source) {
    std::string attachment = (source == Projectile::Main) ? "rhand" : "lhand";
    auto weaponModel = static_cast<scene::ModelSceneNode *>(model.getAttachment(attachment));
    if (weaponModel) {
        auto bulletHook = weaponModel->getNodeByName("bullethook");
        if (bulletHook) {
            return bulletHook->origin();
        }
        return weaponModel->origin();
    }

    // Droids do not have weapon model, but they have hooks in the main (body) model.
    std::string directAttachment = (source == Projectile::Main) ? "rbullet" : "lbullet";
    if (scene::SceneNode *direct = model.getNodeByName(directAttachment)) {
        return direct->origin();
    }

    return model.origin();
}

static std::optional<glm::vec3> determineMuzzleFlashOrigin(scene::ModelSceneNode &model, Projectile::Source source) {
    std::string attachment = (source == Projectile::Main) ? "rhand" : "lhand";
    auto weaponModel = static_cast<scene::ModelSceneNode *>(model.getAttachment(attachment));
    if (weaponModel) {
        if (auto muzzleHook = weaponModel->getNodeByName("muzzlehook")) {
            return muzzleHook->origin();
        }
    }
    return std::nullopt;
}

// Blaster bolt and muzzle-flash models point along their local +Y (their
// emitters sit on +Y and emit along it). Turn +Y onto dir, yaw then pitch.
static glm::mat4 orientAlongY(const glm::vec3 &position, const glm::vec3 &dir) {
    glm::mat4 transform = glm::translate(glm::mat4(1.0f), position);
    float length = glm::length(dir);
    if (length < 1e-5f) {
        return transform;
    }
    glm::vec3 d = dir / length;
    float yaw = glm::atan(d.y, d.x) - glm::half_pi<float>();
    float pitch = glm::asin(glm::clamp(d.z, -1.0f, 1.0f));
    return transform * glm::eulerAngleZ(yaw) * glm::eulerAngleX(pitch);
}

// Plays an effect model's animation. The scene signals an animation's events
// only once time has moved past them, so an event at time 0 (a bolt's
// detonate, a muzzle flash's first burst) is signalled here instead.
static void playEffectAnimation(scene::ModelSceneNode &model, const std::string &name) {
    auto anim = model.model().getAnimation(name);
    if (!anim) {
        model.signalEvent(kModelEventDetonate);
        return;
    }
    model.playAnimation(*anim, nullptr, scene::AnimationProperties::fromFlags(0));
    for (const auto &event : anim->events()) {
        if (event.time <= 0.0f) {
            model.signalEvent(event.name);
        }
    }
}

void Projectile::fire(Creature &attacker, Object &target, scene::ISceneGraph &sceneGraph) {
    auto attackerModel = std::static_pointer_cast<scene::ModelSceneNode>(attacker.sceneNode());
    auto targetModel = std::static_pointer_cast<scene::ModelSceneNode>(target.sceneNode());
    if (!attackerModel || !targetModel)
        return;

    std::shared_ptr<Item> weapon = determineProjectileWeapon(attacker, _source);
    if (!weapon)
        return;

    std::shared_ptr<Item::AmmunitionType> ammunitionType(weapon->ammunitionType());
    if (!ammunitionType)
        return;

    glm::vec3 projectilePos = determineProjectileOrigin(*attackerModel, _source);
    _origin = projectilePos;
    _ricocheted = false;
    _damageFlags = weapon->damageFlags();

    // Determine projectile direction
    auto impact = targetModel->getNodeByName("impact");
    if (impact) {
        _target = impact->origin();
    } else {
        _target = targetModel->origin();
    }

    if (_deflected) {
        if (auto *defender = dyn_cast<Creature>(&target)) {
            auto segs = extractCreatureSaberSegments(*defender);
            if (!segs.empty()) {
                const float bladeT = cosmeticRandomFloat(0.35f, 0.72f);
                _target = glm::mix(segs.front().hilt, segs.front().tip, bladeT);
            } else {
                const float fAngle = defender->getFacing();
                const glm::vec3 fwd(-std::sin(fAngle), std::cos(fAngle), 0.0f);
                _target = defender->position() + glm::vec3(0.0f, 0.0f, 1.15f) + fwd * 0.35f;
            }
        }
    } else if (_miss) {
        float offsetRadius = 1.5f * glm::length(targetModel->origin() - _target);
        // A miss flies past the target, not through it: aim at a point off
        // to one side (cosmetic stream only) and carry on beyond it.
        glm::vec3 offsetDir(cosmeticRandomFloat(-1.0f, 1.0f),
                            cosmeticRandomFloat(-1.0f, 1.0f),
                            cosmeticRandomFloat(-0.5f, 0.5f));
        if (glm::length(offsetDir) < 1e-3f) {
            offsetDir = glm::vec3(1.0f, 0.0f, 0.0f);
        }
        // Close enough to read as a near miss, never through the body.
        offsetRadius = glm::clamp(offsetRadius, 0.5f, 1.0f);
        glm::vec3 offsetTarget = _target + glm::normalize(offsetDir) * offsetRadius;
        glm::vec3 dir = offsetTarget - projectilePos;
        _target = projectilePos + dir * 1000.0f;

        scene::Collision collision;
        if (sceneGraph.testLineOfSight(projectilePos, _target, collision)) {
            _target = collision.intersection;
            _struckGeometry = true;
        }
    }

    // Create and add a projectile to the scene graph, facing its flight.
    glm::vec3 flight = _target - projectilePos;
    _model = sceneGraph.newModel(*ammunitionType->model, scene::ModelUsage::Projectile);
    _model->setLocalTransform(orientAlongY(projectilePos, flight));
    sceneGraph.addRoot(_model);
    // The bolt's travel animation keys its light colour and detonates the
    // bolt emitter; a model without one is detonated directly.
    playEffectAnimation(*_model, "travel01");

    if (ammunitionType->muzzleFlash) {
        glm::vec3 origin = determineMuzzleFlashOrigin(*attackerModel, _source)
                               .value_or(projectilePos);

        _flash = sceneGraph.newModel(*ammunitionType->muzzleFlash, scene::ModelUsage::Projectile);
        _flash->setLocalTransform(orientAlongY(origin, _target - origin));
        sceneGraph.addRoot(_flash);
        // The flash's impact animation detonates its emitters in turn.
        playEffectAnimation(*_flash, "impact");
    }

    // Play shot sound, if any
    weapon->playShotSound(0, projectilePos);

    if (auto *coop = attacker.game().coop()) {
        coop->onProjectileFired(attacker, target, _source == Offhand, _miss);
    }
}

bool Projectile::update(float dt) {
    if (!_model) {
        return false;
    }

    glm::vec3 position = _model->origin();
    glm::vec3 vec = _target - position;
    float length = glm::length(vec);

    float dist = dt * kProjectileSpeed;
    if (dist >= length) {
        return true;
    }

    glm::vec3 dir = vec / length;
    position += dir * dist;

    _model->setLocalTransform(orientAlongY(position, dir));

    return false;
}

void Projectile::presentImpact(Creature &attacker, Object &target) {
    if (!_model) {
        return;
    }
    Game &game = attacker.game();
    ServicesView &services = game.services();
    if (!_miss) {
        if (auto table = services.resource.twoDas.get("damagehitvisual")) {
            for (int row : hitvisuals::damageTypeVisuals(*table, _damageFlags, /*ranged=*/true)) {
                hitvisuals::presentOn(game, services, row, target);
            }
        }
    } else if (_struckGeometry) {
        hitvisuals::presentAt(game, services, hitvisuals::kBlasterImpactGround, _target, 0.0f);
    }
}

bool Projectile::beginRicochet(Creature &attacker, Object &target, scene::ISceneGraph &sceneGraph) {
    if (!_deflected || _ricocheted || !_model) {
        return false;
    }
    _ricocheted = true;
    _miss = true;
    _struckGeometry = false;

    Game &game = attacker.game();
    ServicesView &services = game.services();
    const glm::vec3 hitPoint = _target;
    const float defFacing = target.getFacing();
    const glm::vec3 defFwd(-std::sin(defFacing), std::cos(defFacing), 0.0f);

    glm::vec3 flashColor(0.65f, 0.85f, 1.0f);
    if (auto *defender = dyn_cast<Creature>(&target)) {
        auto segs = extractCreatureSaberSegments(*defender);
        if (!segs.empty()) {
            flashColor = segs.front().color;
        }
        if (auto defModel = std::dynamic_pointer_cast<scene::ModelSceneNode>(defender->sceneNode())) {
            defModel->triggerHitstop(0.035f, -defFwd);
        }
    }

    hitvisuals::presentAt(game, services, hitvisuals::kBlasterDeflection, hitPoint, defFacing);
    hitvisuals::presentAt(game, services, hitvisuals::kSparksParry, hitPoint, defFacing);
    sceneGraph.addTransientPointLight(hitPoint, blendClashColors(flashColor, glm::vec3(1.0f, 0.45f, 0.25f)), 4.5f, 2.2f, 0.12f);

    glm::vec3 incomingDir = hitPoint - _origin;
    if (glm::length(incomingDir) < 1e-4f) {
        incomingDir = target.position() - attacker.position();
    }
    glm::vec3 ricochetDir(0.0f);
    glm::vec3 ricochetEnd(0.0f);
    if (_redirected && !attacker.isDead()) {
        ricochetEnd = attacker.position() + glm::vec3(0.0f, 0.0f, 1.15f);
        glm::vec3 aimVec = ricochetEnd - hitPoint;
        if (glm::length(aimVec) >= 1e-4f) {
            ricochetDir = glm::normalize(aimVec);
        }
    }
    if (glm::length(ricochetDir) < 1e-4f) {
        ricochetDir = computeRicochetDirection(
            incomingDir,
            defFwd,
            cosmeticRandomFloat(-0.55f, 0.55f),
            cosmeticRandomFloat(-0.12f, 0.28f));
        ricochetEnd = hitPoint + ricochetDir * 24.0f;
    }

    scene::Collision collision;
    if (sceneGraph.testStaticGeometrySegment(hitPoint + ricochetDir * 0.15f, ricochetEnd, collision) ||
        sceneGraph.testLineOfSight(hitPoint + ricochetDir * 0.15f, ricochetEnd, collision)) {
        ricochetEnd = collision.intersection;
        _struckGeometry = true;
    }

    _origin = hitPoint;
    _target = ricochetEnd;
    _model->setLocalTransform(orientAlongY(_origin, ricochetDir));
    incrementBoltRicochetCount();
    return true;
}

void Projectile::reset() {
    if (!_model) {
        return;
    }

    _model->graph().removeRoot(*_model);
    _model.reset();
    if (_flash) {
        _flash->graph().removeRoot(*_flash);
        _flash.reset();
    }
}

void ProjectileSequence::push_back(float time, Projectile::Source source, bool miss, bool deflected, bool redirected) {
    _projectiles.emplace_back(source, miss, deflected, redirected);
    _events.push_back(time, _projectiles.size());
}

void ProjectileSequence::update(float dt, Creature &attacker, Object &target,
                                scene::ISceneGraph &sceneGraph) {
    // Update projectiles in flight
    for (Projectile &proj : _projectiles) {
        if (proj.update(dt)) {
            if (proj.beginRicochet(attacker, target, sceneGraph)) {
                continue;
            }
            // Projectile arrived without ricochet
            proj.presentImpact(attacker, target);
            proj.reset();
        }
    }

    // Fire new projectiles
    _events.update(dt);
    while (TimeEvents::Event ev = _events.next()) {
        size_t index = ev - 1;
        _projectiles[index].fire(attacker, target, sceneGraph);
    }
}

void ProjectileSequence::reset() {
    for (Projectile &proj : _projectiles) {
        proj.reset();
    }
}

static void addProjectile(ProjectileSequence &seq, std::pair<float, int> timeKind, bool miss, bool deflected, bool redirected) {
    float time = timeKind.first;
    float kind = timeKind.second;
    seq.push_back(time, kind == 0 ? Projectile::Main : Projectile::Offhand, miss, deflected, redirected);
}

void addProjectilesFromSpec(ProjectileSequence &seq, const ProjectileSpec &spec, bool deflected, bool redirected) {
    uint32_t remainingMisses = spec.misses;
    size_t numProjectiles = spec.projectiles.size();
    for (size_t i = 0; i < numProjectiles; ++i) {
        bool autoMiss = (i + remainingMisses) >= numProjectiles;
        bool miss = autoMiss || (remainingMisses && cosmeticRandomInt(0, 1));
        if (miss) {
            --remainingMisses;
        }
        addProjectile(seq, spec.projectiles[i], miss, deflected, redirected);
    }
}

AttackSchedule::State AttackSchedule::update(
    const CombatRound &round, Action &action, float dt) {

    _time += dt;
    if (_melee && _state != AttackSchedule::WaitAttack) {
        float elapsedMilliseconds =
            dt * 1000.0f + _meleeElapsedRemainderMilliseconds;
        int wholeMilliseconds = static_cast<int>(elapsedMilliseconds);
        _meleeElapsedRemainderMilliseconds =
            elapsedMilliseconds - wholeMilliseconds;
        _meleeElapsedMilliseconds += wholeMilliseconds;
    }

    switch (_state) {
    case AttackSchedule::WaitAttack: {
        if (round.canExecute(action)) {
            _state = AttackSchedule::Attack;
        }
        break;
    }
    case AttackSchedule::Attack: {
        if (_melee &&
            _meleeElapsedMilliseconds >= _meleeCompletionMilliseconds) {
            _state = AttackSchedule::Damage;
        } else {
            _state = AttackSchedule::WaitDamage;
        }
        break;
    }
    case AttackSchedule::WaitDamage: {
        if ((_melee &&
             _meleeElapsedMilliseconds >= _meleeCompletionMilliseconds) ||
            (!_melee && _time >= kAttackDamageDelay)) {
            _state = AttackSchedule::Damage;
        }
        break;
    }
    case AttackSchedule::Damage: {
        _state = AttackSchedule::WaitFinish;
        break;
    }
    case AttackSchedule::WaitFinish: {
        if (round.hasEnded(action)) {
            _state = AttackSchedule::Finish;
        }
        break;
    }
    case AttackSchedule::Finish: {
        break;
    }
    }

    return _state;
}

void AttackSchedule::startMelee(int latestImpactMilliseconds) {
    if (_state != AttackSchedule::Attack) {
        throw std::logic_error("Melee attack schedule has not started");
    }

    // Standard physical attack actions use a 1500 ms pause. A malformed
    // authored impact beyond it extends the execution window rather than
    // dropping the pending hit.
    static constexpr int kPhysicalAttackPauseMilliseconds = 1500;
    _melee = true;
    _meleeElapsedMilliseconds = 0;
    _meleeCompletionMilliseconds = std::max(
        kPhysicalAttackPauseMilliseconds,
        latestImpactMilliseconds);
    _meleeElapsedRemainderMilliseconds = 0.0f;
}

static constexpr float kLineOfFireCloseInDistance = 2.0f;
// How near the attacker comes to a shut door between it and its target to open it.
static constexpr float kDoorOpenDistance = 2.0f;
// Slack past the touching distance of two bodies (Area keeps creatures their
// personal spaces plus 0.01 m apart) within which an attacker counts as there.
static constexpr float kBodyContactMargin = 0.5f;

// How near the attacker must come, centre to centre, to strike. Creatures
// keep apart by their personal spaces (appearance.2da creperspace), so with a
// large body on either side the weapon's reach from the centre could never be
// met: the walk stopped at the edge of the body and the blow never came. A
// krayt dragon (creperspace 9.5) stood 9.9 m from a human for good, a rancor
// (3.06) 3.5 m, a wraid (1.6) 2.0 m, while a melee weapon reaches 2 m. The
// distance is now at least the touching distance; for two human-size bodies
// (0.4-0.6 each) that is under 2 m, so their fights are as before.
static float attackApproachDistance(const Creature &attacker, const Object &target, float range) {
    auto creature = dyn_cast<Creature>(&target);
    if (!creature) {
        return range;
    }
    float touching = attacker.creaturePersonalSpace() + creature->creaturePersonalSpace() + kBodyContactMargin;
    return std::max(range, touching);
}

bool navigateToAttackTarget(Game &game, Creature &attacker, Object &target, float dt, bool &reachedOnce, bool *doorApproach) {
    if (reachedOnce) {
        return true;
    }

    // A shut door stands in its doorway, often off the walkmesh: when no path
    // leads to it, walk to where the door is used from, as for opening it.
    if (auto door = dyn_cast<Door>(&target); door && doorApproach) {
        if (!approachDoor(game, attacker, *door, *doorApproach, attacker.getAttackRange(), dt)) {
            return false;
        }
        reachedOnce = true;
        return true;
    }

    auto module = game.module();
    auto area = module ? module->area() : nullptr;
    float range = attacker.getAttackRange();

    // A shut door between the two stops blows and bolts alike. In range, the
    // attacker opens an unlocked one, as a player's click on it and the AI's
    // OnBlocked (k_ai_master: DoDoorAction) do, and attacks once it stands
    // open; behind a locked one the target is out of reach. Before, the
    // close-in rule below let an attack land through a shut door (the
    // tar_m10aa patrol droids, shot through ptar_secdoor from 2 m). Tested
    // before the walk to the target: that walk ends (and drops its path) at
    // once in range, which would undo the walk to the door every frame.
    Door *door = nullptr;
    if (area && attacker.getSquareDistanceTo(target) <= range * range) {
        door = area->closedDoorOnLineOfSight(attacker, target);
    }
    if (door) {
        if (door->isLocked() || door->isStatic()) {
            // No blow lands through it, but the target may be reachable
            // another way: walk the path to it (a locked door is a path
            // barrier, so the path goes round) until the sight line clears.
            // Before, the attacker stood in place for good (tar_m10aa: the
            // PC 28 m from a rec-room Vulkar for 900 ticks while the Vulkar's
            // friends shot it).
            attacker.navigateTo(target.position(), true, kLineOfFireCloseInDistance, dt);
            return false;
        }
        // Walk to where the door is used from, on the ground at the
        // attacker's level: the use point's own height can lie off the
        // walkmesh (ptar_highdoor in tar_m05aa, 0.2 m low), and a walk there
        // plans no path and never starts.
        glm::vec3 use = doorApproachPoint(game, *door, attacker);
        if (auto z = walkmeshElevationAt(area->pathfinder().uni, glm::vec2(use), attacker.position().z)) {
            use.z = *z;
        }
        if (!attacker.navigateTo(use, true, 0.5f, dt) &&
            attacker.getSquareDistanceTo(glm::vec2(door->position())) > kDoorOpenDistance * kDoorOpenDistance) {
            return false;
        }
        if (!door->isOpening()) {
            attacker.face(*door);
            door->open(&attacker);
            door->onOpen(attacker.id());
        }
        return false;
    }

    // In range is not enough for a ranged attacker: with a wall in the way it
    // closes in until it has a clear line of fire. Close up it attacks anyway,
    // so an attack can never wait forever on the sight test. The close-in is
    // its own walk, not a second one after the walk into range: that walk
    // ended "reached" every frame and cleared the close-in's failed path
    // requests and its no-progress clock, so an attack on a target behind a
    // wall with no path to it (tar08_davikguest03, locked in a side room
    // 23 m from the hall) never gave up.
    float approach = attackApproachDistance(attacker, target, range);
    if (isRangedWieldType(attacker.getWieldType()) && area &&
        attacker.getSquareDistanceTo(target) <= range * range &&
        !area->hasLineOfSight(attacker, target)) {
        approach = attackApproachDistance(attacker, target, kLineOfFireCloseInDistance);
    }
    if (!attacker.navigateTo(target.position(), true, approach, dt)) {
        return false;
    }

    reachedOnce = true;
    return true;
}

static bool hasAnim(const graphics::Model &model, const std::string &anim) {
    if (model.animations().count(anim)) {
        return true;
    }

    if (std::shared_ptr<graphics::Model> super = model.superModel()) {
        return hasAnim(*super, anim);
    }

    return false;
}

std::string getRangedAttackAnim(Creature &attacker, int kind) {
    CreatureWieldType wield = attacker.getWieldType();
    assert(isRangedWieldType(wield) && "invalid wield");

    // A headless creature (dedicated server, tests) has no model to animate.
    auto attackerModel = std::static_pointer_cast<scene::ModelSceneNode>(attacker.sceneNode());
    if (!attackerModel) {
        return "";
    }
    const graphics::Model &model = attackerModel->model();

    std::string animByWield = str(boost::format("b%da%d") % static_cast<int>(wield) % kind);
    if (hasAnim(model, animByWield)) {
        return animByWield;
    }

    std::string animBasic = str(boost::format("b0a%d") % kind);
    if (hasAnim(model, animBasic)) {
        return animBasic;
    }

    return "";
}

} // namespace game

} // namespace reone
