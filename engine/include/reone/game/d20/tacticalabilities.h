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
#include <memory>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace reone {

namespace game {

class Creature;
class CreatureAttributes;
class Effect;
struct EffectInstance;
class Game;
class Item;
class Object;
class Spell;

/**
 * Runtime Star Wars d20 / SW5e tactical combat maneuvers (`COMBAT-1`) and
 * Force powers / Lv 25-50 capstones (`FORCE-1`) injected into `spells.2da`
 * at rows 300..311 without modifying any retail game files.
 */
namespace tactical_abilities {

constexpr int kTacticalRoll = 300;
constexpr int kSuppressingFire = 301;
constexpr int kSunderingStrike = 302;
constexpr int kTauntRally = 303;
constexpr int kTutaminis = 304;
constexpr int kForcePull = 305;
constexpr int kForceRepulse = 306;
constexpr int kForceStep = 307;
constexpr int kBattleStrike = 308;
constexpr int kForceLightsabers = 309;
constexpr int kDarkRegenerate = 310;
constexpr int kVoidDrain = 311;

// COMBAT-3: SW5e Maneuver Pack (`spells.2da` rows 312..321, `feat.2da` rows 300..309).
constexpr int kCommandersStrike = 312;
constexpr int kDistractingBlow = 313;
constexpr int kTripAttack = 314;
constexpr int kPushingAttack = 315;
constexpr int kMenacingAttack = 316;
constexpr int kSweepingAttack = 317;
constexpr int kPenetratingShot = 318;
constexpr int kRiposte = 319;
constexpr int kReturnFire = 320;
constexpr int kParryManeuver = 321;

constexpr int kFirstManeuver = kCommandersStrike;
constexpr int kLastManeuver = kParryManeuver;

// COMBAT-5: SW5e Luck & Leadership (`spells.2da` rows 322..323, `feat.2da` rows 310..315).
constexpr int kInspiringLeader = 322;
constexpr int kGalvanizingPresence = 323;

// COMBAT-4: SW5e Fighting Styles & Masteries (`spells.2da` rows 324..326, `feat.2da` rows 316..325).
constexpr int kDuelistFeint = 324;
constexpr int kDefenseMark = 325;
constexpr int kEquilibriumMark = 326;

// FORCE-2: SW5e Co-op Force Powers (`spells.2da` rows 327..331).
constexpr int kRescue = 327;
constexpr int kShareLife = 328;
constexpr int kSenseShatterpoint = 329;
constexpr int kRevealShatterpoint = 330;
constexpr int kBeaconOfHope = 331;
constexpr int kFirstForce2Spell = kRescue;
constexpr int kLastForce2Spell = kBeaconOfHope;

// FORCE-3: SW5e Guardian Auras (`feat.2da` rows 326..332, `SW_GUARDIAN_GUARD` spell row 332).
constexpr int kGuardianGuard = 332;
constexpr int kFeatAuraConquest = 326;
constexpr int kFeatAuraConviction = 327;
constexpr int kFeatAuraHatred = 328;
constexpr int kFeatAuraPresence = 329;
constexpr int kFeatAuraProtection = 330;
constexpr int kFeatAuraVigor = 331;
constexpr int kFeatAuraWarding = 332;
constexpr int kFirstGuardianAuraFeat = kFeatAuraConquest;
constexpr int kLastGuardianAuraFeat = kFeatAuraWarding;

// Non-colliding runtime effect spell-tag IDs for passive Guardian Auras.
constexpr int32_t kAuraConquestTag = 9301;
constexpr int32_t kAuraConvictionTag = 9302;
constexpr int32_t kAuraHatredTag = 9303;
constexpr int32_t kAuraPresenceTag = 9304;
constexpr int32_t kAuraProtectionTag = 9305;
constexpr int32_t kAuraVigorTag = 9306;
constexpr int32_t kAuraWardingTag = 9307;

constexpr int kFeatCommandersStrike = 300;
constexpr int kFeatDistractingBlow = 301;
constexpr int kFeatTripAttack = 302;
constexpr int kFeatPushingAttack = 303;
constexpr int kFeatMenacingAttack = 304;
constexpr int kFeatSweepingAttack = 305;
constexpr int kFeatPenetratingShot = 306;
constexpr int kFeatRiposte = 307;
constexpr int kFeatReturnFire = 308;
constexpr int kFeatParryManeuver = 309;

constexpr int kFirstManeuverFeat = kFeatCommandersStrike;
constexpr int kLastManeuverFeat = kFeatParryManeuver;

constexpr int kFeatLucky = 310;
constexpr int kFeatBountifulLuck = 311;
constexpr int kFeatInspiringLeader = 312;
constexpr int kFeatGalvanizingPresence = 313;
constexpr int kFeatSnappyInterjection = 314;
constexpr int kFeatFanatic = 315;

constexpr int kFirstCombat5Feat = kFeatLucky;
constexpr int kLastCombat5Feat = kFeatFanatic;

constexpr int kFeatStyleGreatWeapon = 316;
constexpr int kFeatStyleDualWield = 317;
constexpr int kFeatStyleDuelist = 318;
constexpr int kFeatStyleSnapshot = 319;
constexpr int kFeatStyleDefense = 320;
constexpr int kFeatStyleEquilibrium = 321;
constexpr int kFeatMasteryGreatWeapon = 322;
constexpr int kFeatMasteryDualWield = 323;
constexpr int kFeatMasteryDefense = 324;
constexpr int kFeatMasteryEquilibrium = 325;

constexpr int kFirstStyleFeat = kFeatStyleGreatWeapon;
constexpr int kLastStyleFeat = kFeatStyleEquilibrium;
constexpr int kFirstMasteryFeat = kFeatMasteryGreatWeapon;
constexpr int kLastMasteryFeat = kFeatMasteryEquilibrium;
constexpr int kFirstCombat4Feat = kFeatStyleGreatWeapon;
constexpr int kLastCombat4Feat = kFeatMasteryEquilibrium;

// PROG-1: Non-Force Level 30-50 Class Capstones (341..343) & SW5e Ability Capstone Feats (344..349).
constexpr int kFeatCapstoneMasterOfCombat = 341;
constexpr int kFeatCapstoneFoeSlayer = 342;
constexpr int kFeatCapstoneStrokeOfLuck = 343;
constexpr int kFeatCapstoneTitansPower = 344;
constexpr int kFeatCapstoneBlindingAgility = 345;
constexpr int kFeatCapstoneUnnaturalResilience = 346;
constexpr int kFeatCapstoneCunningIntellect = 347;
constexpr int kFeatCapstoneExaltedAwareness = 348;
constexpr int kFeatCapstoneOverwhelmingPresence = 349;

constexpr int kFirstClassCapstoneFeat = kFeatCapstoneMasterOfCombat;
constexpr int kLastClassCapstoneFeat = kFeatCapstoneStrokeOfLuck;
constexpr int kFirstAbilityCapstoneFeat = kFeatCapstoneTitansPower;
constexpr int kLastAbilityCapstoneFeat = kFeatCapstoneOverwhelmingPresence;
constexpr int kFirstProg1Feat = kFeatCapstoneMasterOfCombat;
constexpr int kLastProg1Feat = kFeatCapstoneOverwhelmingPresence;

constexpr int kFirstAbility = kTacticalRoll;
constexpr int kLastAbility = kGuardianGuard;

// COMBAT-6: Class Improvements (`spells.2da` rows 341..343).
constexpr int kSteadyAim = 341;
constexpr int kChannelForcePoints = 342;
constexpr int kSecondWind = 343;
constexpr int kFirstCombat6Ability = kSteadyAim;
constexpr int kLastCombat6Ability = kSecondWind;

// PROG-2: SW5e Destiny action-bar rows (`spells.2da` rows 344..345).
constexpr int kCallOnDestiny = 344;
constexpr int kDestinyChannelForce = 345;
constexpr int kFirstDestinyAbility = kCallOnDestiny;
constexpr int kLastDestinyAbility = kDestinyChannelForce;

// ALIGN-1: SW5e Tier V Alignment Boon action-bar rows (`spells.2da` rows 346..347).
constexpr int kAlignLayOnHands = 346;
constexpr int kAlignRecovery = 347;
constexpr int kFirstAlignAbility = kAlignLayOnHands;
constexpr int kLastAlignAbility = kAlignRecovery;

// GEAR-1: Tech Gadget Framework action rows (`spells.2da` rows 348..352; 353..357 reserved).
constexpr int kGadgetJumpJet = 348;
constexpr int kGadgetWireTow = 349;
constexpr int kGadgetOverload = 350;
constexpr int kGadgetKoltoDispenser = 351;
constexpr int kGadgetTargetLock = 352;
constexpr int kFirstGadgetSpell = kGadgetJumpJet;
constexpr int kLastPhase1GadgetSpell = kGadgetTargetLock;
constexpr int kGadgetRowMax = 357;

// RACE-5 / RACE-6: Playable Species Activated Traits (`spells.2da` rows 358..362).
constexpr int kSpeciesLeonineAgility = 358;
constexpr int kSpeciesAggressive = 359;
constexpr int kSpeciesInkCloud = 360;
constexpr int kSpeciesFearsomeRoar = 361;
constexpr int kSpeciesVenomousClaws = 362;
constexpr int kFirstSpeciesAbility = kSpeciesLeonineAgility;
constexpr int kLastSpeciesAbility = kSpeciesVenomousClaws;

constexpr int kMaxSunderPenalty = 4;
constexpr int kMaxForceBlades = 3;
constexpr float kTutaminisAbsorbFraction = 0.65f;
constexpr float kTutaminisFpReturnFraction = 0.50f;
constexpr float kBossTauntWindowSec = 18.0f;

struct AbilityExecResult {
    bool ok {false};
    std::string reason;
};

inline bool isCombat6Ability(int spellId) {
    return spellId >= kFirstCombat6Ability && spellId <= kLastCombat6Ability;
}

inline bool isDestinyAbility(int spellId) {
    return spellId >= kFirstDestinyAbility && spellId <= kLastDestinyAbility;
}

inline bool isAlignmentBoonAbility(int spellId) {
    return spellId >= kFirstAlignAbility && spellId <= kLastAlignAbility;
}

inline bool isGadgetSpell(int spellId) {
    return spellId >= kFirstGadgetSpell && spellId <= kLastPhase1GadgetSpell;
}

inline bool isSpeciesAbility(int spellId) {
    return spellId >= kFirstSpeciesAbility && spellId <= kLastSpeciesAbility;
}

inline int gadgetBasePowerLevel(int spellId) {
    switch (spellId) {
    case kGadgetWireTow:
    case kGadgetKoltoDispenser:
        return 2;
    case kGadgetJumpJet:
    case kGadgetOverload:
    case kGadgetTargetLock:
    default:
        return 1;
    }
}

inline bool isNormalSpeedCustomAbility(int spellId) {
    return spellId == kSecondWind;
}

inline bool isCustomAbility(int spellId) {
    return (spellId >= kFirstAbility && spellId <= kLastAbility) ||
           isCombat6Ability(spellId) ||
           isDestinyAbility(spellId) ||
           isAlignmentBoonAbility(spellId) ||
           isGadgetSpell(spellId) ||
           isSpeciesAbility(spellId);
}

inline bool isForce2Spell(int spellId) {
    return spellId >= kFirstForce2Spell && spellId <= kLastForce2Spell;
}

inline bool isForceAbility(int spellId) {
    return (spellId >= kTutaminis && spellId <= kVoidDrain) || isForce2Spell(spellId);
}

inline bool isManeuverSpell(int spellId) {
    return spellId >= kFirstManeuver && spellId <= kLastManeuver;
}

inline bool isHitRiderManeuver(int spellId) {
    return spellId >= kDistractingBlow && spellId <= kPenetratingShot;
}

inline bool isReactionManeuver(int spellId) {
    return spellId >= kRiposte && spellId <= kParryManeuver;
}

inline bool isManeuverFeat(FeatType feat) {
    int id = static_cast<int>(feat);
    return id >= kFirstManeuverFeat && id <= kLastManeuverFeat;
}

inline bool isCombat5Feat(FeatType feat) {
    int id = static_cast<int>(feat);
    return id >= kFirstCombat5Feat && id <= kLastCombat5Feat;
}

inline bool isFightingStyleFeat(FeatType feat) {
    int id = static_cast<int>(feat);
    return id >= kFirstStyleFeat && id <= kLastStyleFeat;
}

inline bool isFightingMasteryFeat(FeatType feat) {
    int id = static_cast<int>(feat);
    return id >= kFirstMasteryFeat && id <= kLastMasteryFeat;
}

inline bool isCombat4Feat(FeatType feat) {
    int id = static_cast<int>(feat);
    return id >= kFirstCombat4Feat && id <= kLastCombat4Feat;
}

inline bool isStyleAbility(int spellId) {
    return spellId >= kDuelistFeint && spellId <= kEquilibriumMark;
}

inline bool isGuardianAuraFeat(FeatType feat) {
    int id = static_cast<int>(feat);
    return id >= kFirstGuardianAuraFeat && id <= kLastGuardianAuraFeat;
}

inline bool isClassCapstoneFeat(FeatType feat) {
    int id = static_cast<int>(feat);
    return id >= kFirstClassCapstoneFeat && id <= kLastClassCapstoneFeat;
}

inline bool isAbilityCapstoneFeat(FeatType feat) {
    int id = static_cast<int>(feat);
    return id >= kFirstAbilityCapstoneFeat && id <= kLastAbilityCapstoneFeat;
}

inline bool isProg1Feat(FeatType feat) {
    int id = static_cast<int>(feat);
    return id >= kFirstProg1Feat && id <= kLastProg1Feat;
}

inline bool isGuardianLineClass(ClassType ct) {
    return ct == ClassType::JediGuardian ||
           ct == ClassType::JediWeaponMaster ||
           ct == ClassType::SithMarauder;
}

int guardianLineLevel(const CreatureAttributes &attributes, ClassType gaining = ClassType::Invalid);
int ownedGuardianAuraCount(const CreatureAttributes &attributes);
bool hasAnyGuardianAura(const CreatureAttributes &attributes);
bool isForcePowerSpell(Game &game, uint32_t spellId);
bool isEnemyBetween(Game &game, const Creature &a, const Creature &b);
bool isCoopAllyOf(Game &game, const Creature &caster, const Creature &cand);
/** ALIGN-1: Pick lowest-HP-ratio eligible living ally within 9 m for Lay On Hands self/Action-Bar activation. */
std::shared_ptr<Creature> selectAutoLayOnHandsTarget(Game &game, const Creature &caster);
void updateGuardianAurasForCreature(Game &game, Creature &guardian);
void clearProjectedGuardianAuras(Game &game, Creature &guardian);
bool tryRedirectProtectionDamage(
    Game &game,
    Creature &defender,
    const Object *attacker,
    int incomingDamage,
    std::shared_ptr<Creature> &outGuardian);

/** PROG-2: Call on Destiny 1.5 m ally hit intercept (no reaction or Guardian Aura required). */
bool tryRedirectDestinyDamage(
    Game &game,
    Creature &defender,
    const Object *attacker,
    int incomingDamage,
    std::shared_ptr<Creature> &outProtector);

float customAbilityCastRange(int spellId, float spellRange);

inline int fightingStyleMinClassLevel(ClassType ct) {
    switch (ct) {
    case ClassType::Soldier:
    case ClassType::Commando:
        return 1;
    case ClassType::Scout:
    case ClassType::JediGuardian:
        return 2;
    default:
        return 0;
    }
}

inline int featMinAbility(FeatType feat, Ability ability) {
    const int id = static_cast<int>(feat);
    switch (ability) {
    case Ability::Strength:
        return id == kFeatCapstoneTitansPower ? 20 : 0;
    case Ability::Dexterity:
        return id == kFeatCapstoneBlindingAgility ? 20 : 0;
    case Ability::Constitution:
        return id == kFeatCapstoneUnnaturalResilience ? 20 : 0;
    case Ability::Intelligence:
        return id == kFeatCapstoneCunningIntellect ? 20 : 0;
    case Ability::Wisdom:
        return id == kFeatCapstoneExaltedAwareness ? 20 : 0;
    case Ability::Charisma:
        if (id == kFeatCapstoneOverwhelmingPresence) {
            return 20;
        }
        return id == kFeatInspiringLeader ? 13 : 0;
    default:
        return 0;
    }
}

inline int featMinCharisma(FeatType feat) {
    return featMinAbility(feat, Ability::Charisma);
}

bool isForceCapable(const CreatureAttributes &attributes);
ClassType dominantNonForceBaseClass(const CreatureAttributes &attributes);
bool hasAnyNonForceClassCapstone(const CreatureAttributes &attributes);
int ownedAbilityCapstoneCount(const CreatureAttributes &attributes);
FeatType nonForceClassCapstoneDue(const CreatureAttributes &attributes);
bool grantNonForceClassCapstoneIfDue(CreatureAttributes &attributes);
bool revokeNonForceClassCapstone(CreatureAttributes &attributes);
int abilityCapstoneSaveBonus(const CreatureAttributes &attributes, int savingThrow);
int abilityCapstoneSaveBonus(const Creature &creature, int savingThrow);

inline int maneuverSpellForFeat(FeatType feat) {
    return isManeuverFeat(feat) ? kFirstManeuver + (static_cast<int>(feat) - kFirstManeuverFeat) : -1;
}

inline FeatType maneuverFeatForSpell(int spellId) {
    return isManeuverSpell(spellId)
               ? static_cast<FeatType>(kFirstManeuverFeat + (spellId - kFirstManeuver))
               : FeatType::Invalid;
}

int martialClassLevel(const CreatureAttributes &attributes, ClassType gaining = ClassType::Invalid);
int ownedManeuverCount(const CreatureAttributes &attributes);
int fightingStyleClassLevel(const CreatureAttributes &attributes, ClassType gaining = ClassType::Invalid);
bool hasAnyFightingStyle(const CreatureAttributes &attributes);

int abilityFromName(const std::string &name);
const char *abilityName(int spellId);
float cooldownSeconds(int spellId);

bool isTutaminisDamageFlags(int damageFlags);

/**
 * Compute `{damagePrevented, fpRestored}` for one incoming Energy/Force hit
 * under active Tutaminis, strictly capping FP restored at `remainingFpBudget`
 * and `maxFp - currentFp`.
 */
std::pair<int, int> computeTutaminisAbsorption(
    int incomingDamage,
    int remainingFpBudget,
    int currentFp,
    int maxFp);

/** Diminishing taunt durations against boss enemies (`4s -> 2s -> 0s` immune). */
float computeBossTauntDuration(bool isBoss, int recentBossTauntCount);

/**
 * COND-1: crowd-control diminishing returns. Each category counts on its own
 * per target: full duration, then half, then immune until `kCcWindowSec` pass
 * with nothing landing. Taunt keeps computeBossTauntDuration. Cutscene holds
 * (CutSceneStunned and the like) are not crowd control.
 */
enum class CcCategory {
    None = -1,
    Stun = 0,  // Stunned, Paralyze, Sleep, DroidStun
    Knockdown, // Knockdown
    Fear,      // Frightened, Horrified, Confused, DroidConfused
    Root,      // Entangle, and reaching slowed level 4
};
constexpr int kCcCategoryCount = 4;
constexpr float kCcWindowSec = 18.0f;

/** Apply a new temporary effect to a target already selected for diminishing returns. */
bool applyDiminishingEffect(Creature &target, EffectInstance instance);
/** Only individual effects have a category. A link may contain several. */
CcCategory ccCategoryOf(const Effect &effect);
/** Seconds a crowd-control effect of `baseSec` lasts after `recentCount` landed in the window. */
float ccDuration(float baseSec, int recentCount);
const char *ccCategoryName(CcCategory category);

/** COND-1: KotOR's Will-save mind effects that map to SW5e charmed/frightened. */
inline bool isCharmedOrFrightenedEffect(EffectType type) {
    return type == EffectType::Frightened ||
           type == EffectType::Horrified ||
           type == EffectType::Confused ||
           type == EffectType::DroidConfused;
}

/** COND-1: True when an applied effect came from an SW5e-derived source (ownSpellRegistry or flagged). */
bool isSw5eDerivedEffect(const EffectInstance &applied);

/** Wave 2 abilities due to `attributes` based on class, level, and alignment. */
std::vector<int> abilitiesDue(const CreatureAttributes &attributes, int goodEvil);

/** RACE-5: Activated ability spell rows due to a playable species ID when species traits are enabled. */
std::vector<int> speciesAbilitiesDue(std::string_view speciesId);

bool isBossLike(const Creature &creature);

/** Resolve lightsaber model resref for orbiting Force Lightsabers, ignoring blasters/vibroblades. */
std::string resolveForceBladeModelName(const Creature &creature);

/** Remove all runtime-tagged effects belonging to `spellId` from `object`. */
void removeEffectsBySpellId(Object &object, int32_t spellId);
/** Remove runtime-tagged effects belonging to `spellId` cast by `creatorId` (or unowned when `creatorId == 0`). */
void removeEffectsBySpellIdFromCreator(Object &object, int32_t spellId, uint32_t creatorId);

struct EmpowerCastContext {
    uint32_t castSerial {0};
    uint8_t appliedMask {0};
    float effectiveRange {0.0f};
    std::shared_ptr<Object> twinnedTarget;
    const Item *castItem {nullptr};
};

/** GEAR-1: advance active Kolto Dispenser mist heals on `caster` (calls pulse & clears when spent/expired). */
void tickKoltoDispenserZone(Game &game, Creature &caster, float dt);

AbilityExecResult executeCustomAbility(
    Game &game,
    Creature &caster,
    const std::shared_ptr<Object> &target,
    const Spell &spell,
    bool cheat = false,
    const EmpowerCastContext *empowerCtx = nullptr);

/** COMBAT-3 / FORMS-4 Vonil shared ally reaction attack helper. */
bool grantAllyFreeAttack(
    Game &game,
    Creature &ally,
    Object &target,
    int bonusDamage,
    const std::string &sourceLabel);

void applyArmedManeuverOnHit(
    Game &game,
    Creature &attacker,
    Object &target,
    int attackTotal,
    int rawD20,
    int damageFlags,
    bool ranged);

void tryTriggerMissReaction(
    Game &game,
    Creature &attacker,
    Creature &defender,
    bool ranged);

/** COMBAT-5 / COMBAT-4 shared once-per-round bonus weapon attack on a critical hit or kill. */
bool grantBonusAttackOnCritOrKill(
    Game &game,
    Creature &attacker,
    Object &triggerTarget,
    bool meleeOnly,
    const std::string &sourceLabel);

/** COMBAT-5 Fanatic: nearby allies within 9 m with Fanatic gain 1d4 + Con Temp HP when a creature drops to 0 HP. */
void onCreatureDroppedToZeroHp(Game &game, Creature &fallen);

/** COMBAT-4 Defense Mastery: on a landed melee hit while wearing medium/heavy armor, spend reaction to shove attacker 3 m on failed Fort save. */
void tryTriggerDefenseMasteryShove(
    Game &game,
    Creature &attacker,
    Creature &defender);

} // namespace tactical_abilities

} // namespace game

} // namespace reone
