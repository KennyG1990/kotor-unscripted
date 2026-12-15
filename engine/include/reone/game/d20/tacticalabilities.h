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
#include <utility>
#include <vector>

namespace reone {

namespace game {

class Creature;
class CreatureAttributes;
class Effect;
struct EffectInstance;
class Game;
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

constexpr int kFirstAbility = kTacticalRoll;
constexpr int kLastAbility = kParryManeuver;

constexpr int kMaxSunderPenalty = 4;
constexpr int kMaxForceBlades = 3;
constexpr float kTutaminisAbsorbFraction = 0.65f;
constexpr float kTutaminisFpReturnFraction = 0.50f;
constexpr float kBossTauntWindowSec = 18.0f;

struct AbilityExecResult {
    bool ok {false};
    std::string reason;
};

inline bool isCustomAbility(int spellId) {
    return spellId >= kFirstAbility && spellId <= kLastAbility;
}

inline bool isForceAbility(int spellId) {
    return spellId >= kTutaminis && spellId <= kVoidDrain;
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

/** Wave 2 abilities due to `attributes` based on class, level, and alignment. */
std::vector<int> abilitiesDue(const CreatureAttributes &attributes, int goodEvil);

bool isBossLike(const Creature &creature);

/** Resolve lightsaber model resref for orbiting Force Lightsabers, ignoring blasters/vibroblades. */
std::string resolveForceBladeModelName(const Creature &creature);

/** Remove all runtime-tagged effects belonging to `spellId` from `object`. */
void removeEffectsBySpellId(Object &object, int32_t spellId);

AbilityExecResult executeCustomAbility(
    Game &game,
    Creature &caster,
    const std::shared_ptr<Object> &target,
    const Spell &spell,
    bool cheat = false);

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

} // namespace tactical_abilities

} // namespace game

} // namespace reone
