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

#include "../types.h"

#include <cstdint>
#include <functional>
#include <string>
#include <string_view>
#include <vector>

namespace reone {

namespace game {

class Object;

/**
 * COMBAT-2: the shared SW5e-to-d20 conversion layer. Pure rules, built once
 * so every SW5e-inspired spec (COND-1, COMBAT-3..6, FORCE-2..4, FORMS-4)
 * uses the same advantage roll, save DC, proficiency table and unit
 * conversions. Nothing here changes a roll unless a caller passes an edge.
 */
namespace sw5e {

/** Advantage or disadvantage on one d20 roll (SW5e's rule as written). */
enum class Edge {
    None,
    Advantage,
    Disadvantage
};

/**
 * Several sources of the same kind count as one; any advantage and any
 * disadvantage cancel, whatever the count.
 */
Edge combineEdge(bool anyAdvantage, bool anyDisadvantage);

/** Which d20 roll an edge applies to. */
enum class RollKind {
    Attack,
    Save,
    Skill
};

/**
 * A timed advantage or disadvantage on one kind of roll, held by a creature.
 * Consuming specs (COND-1, COMBAT-3..6, FORCE-2..4) add sources through
 * Creature::edgeFor; this list is the generic, timed source.
 */
struct EdgeGrant {
    RollKind kind {RollKind::Attack};
    Edge edge {Edge::None};
    float remaining {0.0f};
};

/** Folds every live grant for \p kind into one edge (combineEdge). */
Edge edgeFromGrants(const std::vector<EdgeGrant> &grants, RollKind kind);

/** Adds a grant, or extends the matching one to the longer time. */
void addEdgeGrant(std::vector<EdgeGrant> &grants, RollKind kind, Edge edge, float seconds);

/** Counts grants down and drops expired ones. */
void tickEdgeGrants(std::vector<EdgeGrant> &grants, float dt);

/** Short text for the combat log: "17" or "17 (adv 4/17)". */
std::string describeD20(int kept, int first, int second, Edge edge);

/** One d20 roll: the kept die and, when an edge applied, both dice. */
struct D20Roll {
    int kept {0};
    int first {0};
    int second {0}; // 0 when only one die was rolled
    Edge edge {Edge::None};

    bool twoDice() const { return edge != Edge::None; }
    bool natural20() const { return kept == 20; }
    bool natural1() const { return kept == 1; }
};

/** Inclusive [min, max] integer source; empty means the gameplay stream. */
using RandomIntFn = std::function<int(int, int)>;

/**
 * Rolls a d20 with the given edge. Edge::None draws exactly one number from
 * the source, so a plain roll consumes the gameplay stream the way
 * randomInt(1, 20) always has (determinism and replay are unchanged).
 */
D20Roll rollD20(Edge edge, const RandomIntFn &random = {});

/** COMBAT-2: single-pass outcome modification on an attack or save roll. */
enum class RollHookAction {
    None,
    Reroll,
    AddBonus,
    TurnOutcome,
    ExtraDieKeepHigher,
    ExtraDieKeepLower,
};

struct RollHookContext {
    RollKind kind {RollKind::Attack};
    const Object *roller {nullptr};
    const Object *opponent {nullptr};
    int savingThrow {0}; // 1 Fortitude, 2 Reflex, 3 Will (for RollKind::Save)
    int d20 {0};
    int modifier {0};
    int targetNumber {0};
    bool currentlyPassing {false};
    int rerollCount {0};
    bool criticalThreat {false};
    bool hostileRoll {true};
    int savingThrowType {0};
    bool isFearSave {false};
};

struct RollHookDecision {
    RollHookAction action {RollHookAction::None};
    int bonus {0};
    bool consume {false};
    std::string tag;
};

struct RollHookResult {
    D20Roll roll;
    int bonus {0};
    bool turnedOutcome {false};
    bool hookApplied {false};
    RollHookAction action {RollHookAction::None};
    int originalKept {0};
    int extraDie {0};
    int appliedHookId {0};
    bool consumed {false};
    std::string tag;
};

using RollHookFn = std::function<RollHookDecision(const RollHookContext &)>;

struct RegisteredRollHook {
    int id {0};
    RollHookFn fn;
};

/**
 * Evaluates registered hooks in order against an initial d20 roll. At most
 * one hook acts per roll: a reroll draws one fresh d20 (standing even if
 * worse, and stopping immediately so a rerolled natural 1 cannot chain).
 */
RollHookResult applyRollHooks(const std::vector<RegisteredRollHook> &hooks,
                              const D20Roll &initialRoll,
                              const RollHookContext &context,
                              const RandomIntFn &random = {});

/** Combat-log formatting including any applied hook (shows both dice on reroll). */
std::string describeD20WithHook(const RollHookResult &result);

/** KotOR's save kinds, numbered as the NWScript SAVING_THROW_* constants. */
enum class SaveKind {
    Fortitude = 1,
    Reflex = 2,
    Will = 3
};

/** Str/Con -> Fortitude, Dex -> Reflex, Int/Wis/Cha -> Will. */
SaveKind saveForAbility(Ability ability);

/**
 * SW5e's proficiency table by character level: +2 (1-4), +3 (5-8),
 * +4 (9-12), +5 (13-16), +6 (17 and above). Used only where SW5e scales uses
 * or riders by proficiency; never added to attack rolls (KotOR's base attack
 * bonus already covers that).
 */
int proficiencyBonus(int characterLevel);

/**
 * Engine-scale save DC for SW5e features: 10 + level / 2 + ability modifier
 * (Saga Edition's form of the d20 rule; KotOR's base saves grow faster than
 * 5e proficiency, so SW5e's 8 + proficiency + modifier would be too easy).
 */
int saveDC(int characterLevel, int abilityModifier);

/** Concentration check after damage: Fortitude DC max(10, damage / 2). */
int concentrationDC(int damage);

// Units: 5 ft = 1.5 m; 1 round = 3 s (onhit.cpp kRoundSeconds); "1 minute"
// = 10 rounds = 30 s; "until the end of your next turn" = 6 s.
constexpr float kMetersPerFiveFeet = 1.5f;
constexpr float kRoundSeconds = 3.0f;
constexpr float kRoundsPerMinute = 10.0f;
constexpr float kUntilEndOfNextTurnSeconds = 6.0f;

float feetToMeters(float feet);
float roundsToSeconds(float rounds);
float minutesToSeconds(float minutes);

/**
 * SW5e power cost: level + 1 points; one SW5e point is 5 KotOR Force
 * points (FORCE-1's anchor: a 2nd-level power, 3 points, costs 15 FP).
 * A vanilla power's level is its spells.2da pips.
 */
constexpr int kForcePointsPerPoint = 5;

int powerCostPoints(int powerLevel);
int pointsToForcePoints(int points);
int powerForcePointCost(int powerLevel);

/**
 * Reactions: one per creature per round (3 s, one KotOR turn). A reaction
 * is refused while one was spent inside the window, when its trigger was
 * itself a reaction (reactions never chain), and for dead or plot-flagged
 * triggers.
 */
constexpr float kReactionWindowSeconds = kRoundSeconds;

/**
 * The rest signal. A long rest is the game's own rest (finishRest). KotOR
 * has no short rest, so 120 s in a row out of combat with no hostile
 * within 30 m (the rest action's refusal radius) counts as one. Combat or
 * a hostile starts the count again. A long rest also counts as a short rest.
 */
enum class RestKind {
    Short,
    Long
};

constexpr float kShortRestSeconds = 120.0f;
constexpr float kRestHostileRangeMeters = 30.0f;

/** Advance the short-rest count by \p step; true, and back to 0, when it completes. */
bool advanceShortRest(float &seconds, float step, bool quiet);

/** A creature's pool of uses (superiority dice, luck points, Channel the Force...). */
struct ChargePool {
    std::string id;
    int max {0};
    int current {0};
    RestKind refill {RestKind::Long};
    int refillAmount {0}; // 0 refills to max
};

/** After a rest: a long rest refills every pool, a short rest only the short-rest pools. */
void refillChargePools(std::vector<ChargePool> &pools, RestKind kind);
/** Spend \p count uses. Refused, and nothing spent, when the pool holds fewer. */
bool spendCharges(ChargePool &pool, int count);
const char *restKindName(RestKind kind);
bool parseRestKind(const std::string &text, RestKind &kind);

/**
 * COMBAT-3: SW5e Fighter Combat Superiority tables (values above level 20
 * stay at the level 20 row).
 */
constexpr char kSuperiorityPoolId[] = "superiority";
constexpr float kArmedManeuverWindowSeconds = kRoundSeconds;
constexpr float kDistractingBlowDurationSeconds = kUntilEndOfNextTurnSeconds;
constexpr float kCommandersStrikeRangeMeters = 9.0f;
constexpr float kSweepingRangeMeters = 1.5f;
constexpr float kPenetratingRangeMeters = 4.5f;
constexpr float kPushingDistanceMeters = 4.5f;
constexpr float kMenacingDurationSeconds = kUntilEndOfNextTurnSeconds;

int superiorityDieCount(int martialLevel);
int superiorityDieSides(int martialLevel);
int maneuversKnownLimit(int martialLevel);
int rollSuperiorityDie(int martialLevel, const RandomIntFn &random = {});

/**
 * COMBAT-5: SW5e Luck and Leadership feats & shared crit/kill hook constants.
 */
constexpr char kLuckPoolId[] = "luck";
constexpr char kGalvanizingPoolId[] = "galvanizing_presence";
constexpr char kSnappyInterjectionPoolId[] = "snappy_interjection";
constexpr int kLuckyMaxPoints = 3;
constexpr float kBountifulLuckRangeMeters = 9.0f;
constexpr float kBountifulLuckLockoutSeconds = kUntilEndOfNextTurnSeconds;
constexpr float kInspiringLeaderRangeMeters = 9.0f;
constexpr int kInspiringLeaderMaxTargets = 6;
constexpr float kInspiringLeaderDurationSeconds = 600.0f;
constexpr float kGalvanizingRangeMeters = 10.0f;
constexpr float kSnappyInterjectionRangeMeters = 10.0f;
constexpr float kFanaticTempHpRangeMeters = 9.0f;
constexpr float kFanaticTempHpDurationSeconds = 60.0f;

/**
 * COMBAT-4: SW5e Fighting Styles, Masteries & Minimum Roll Threshold.
 */
enum class ArmorWeight {
    None = 0,
    Light,
    Medium,
    Heavy,
};

enum class StyleMarkKind {
    None = 0,
    Defense,
    Equilibrium,
};

constexpr float kSnapshotRangeMeters = 9.0f;
constexpr float kStyleMarkRangeMeters = 9.0f;
constexpr float kStyleMarkDurationSeconds = 6.0f;
constexpr float kDuelistFeintDurationSeconds = 6.0f;
constexpr float kDefenseMasteryShoveMeters = 3.0f;

int minimumDamageDieThreshold(int dieSides);

/**
 * FORCE-2: SW5e Co-op Force Powers (`Rescue`, `Share Life`,
 * `Sense Shatterpoint`, `Reveal Shatterpoint`, `Beacon of Hope`).
 */
constexpr float kForce2ShortRangeMeters = 9.0f;
constexpr float kForce2LongRangeMeters = 18.0f;
constexpr float kRescueLandingRadiusMeters = 1.5f;
constexpr float kSenseShatterpointSeconds = 6.0f;
constexpr float kRevealShatterpointSeconds = 30.0f;
constexpr float kBeaconOfHopeSeconds = 30.0f;
constexpr int kShareLifeDiceCount = 4;
constexpr int kShareLifeDieSides = 8;

enum class ShatterpointKind {
    None = 0,
    Sense,
    RevealFull,
    RevealSaved,
};

struct ShareLifeResult {
    int selfDamage {0};
    int allyHeal {0};
    int maxAllyHeal {0};
};

int rollShareLifeDamage(const RandomIntFn &random = {});
ShareLifeResult computeShareLife(int casterCurrentHp, int rolled4d8);
int maximizedHealAmount(int amount, int explicitMax = 0);

/**
 * FORCE-3: SW5e Guardian Auras for the Jedi Guardian line
 * (Jedi Guardian, Jedi Weapon Master, Sith Marauder).
 */
constexpr float kGuardianAuraNearTierCapMeters = 65.0f;
constexpr float kGuardianGuardCastRangeMeters = 18.0f;

int guardianAurasKnownLimit(int guardianLevel);
float guardianAuraRadiusMeters(int guardianLevel);
int guardianConquestDamage(int guardianLevel);
int guardianHatredDamageBonus(int chaMod);
int guardianPresenceSaveBonus(int wisMod);
int guardianVigorTempHp(int wisMod, int chaMod);

/**
 * FORCE-4: SW5e Force-Empowered Casting for the Jedi Consular line
 * (Jedi Consular, Jedi Master, Sith Lord).
 */
constexpr float kDistantTouchRangeMeters = 9.0f;
constexpr float kExtendedMinDurationSeconds = 30.0f;
constexpr float kLingeringGraceSeconds = 6.0f;
constexpr int kEmpowerDistantFp = 5;
constexpr int kEmpowerExtendedFp = 5;
constexpr int kEmpowerHeightenedFp = 15;
constexpr int kEmpowerQuickenedFp = 10;
constexpr int kEmpowerLingeringFp = 15;
constexpr int kEmpowerRefocusedFp = 10;
constexpr int kEmpowerSeekingFp = 10;

int forceEmpowerOptionsKnownLimit(int consularLineLevel);
int twinnedPowerSurchargeFp(int baseForcePoints, uint32_t pips);

/**
 * PROG-1: Non-Force Level 30-50 Class Capstones & SW5e Ability Capstone Feats.
 */
constexpr char kStrokeOfLuckPoolId[] = "stroke_of_luck";
constexpr char kOverwhelmingPresencePoolId[] = "overwhelming_presence";
constexpr int kClassCapstoneLevel = 30;
constexpr int kFirstAbilityCapstoneLevel = 38;
constexpr int kSecondAbilityCapstoneLevel = 45;
constexpr int kAbilityCapstoneMinScore = 20;
constexpr float kExaltedAwarenessRangeMeters = 18.0f;
constexpr float kOverwhelmingPresenceRangeMeters = 9.0f;

int abilityCapstoneFeatsLimit(int aggregateLevel);
int unnaturalResilienceHealFloor(int aggregateLevel, int conModifier);

/**
 * COMBAT-6: SW5e Weapon-Focus Critical Riders and Class Improvements
 * (Steady Aim, Channel for Force Points, Scout Second Wind).
 */
enum class WeaponFocusCritRider {
    None = 0,
    Sidearm,  // WeaponFocusBlaster (32): next attack anyone makes vs target within 6 s has Advantage
    Rifle,    // WeaponFocusBlasterRifle (33): roll 1 extra weapon damage die (outside crit mult)
    Heavy,    // WeaponFocusHeavyWeapons (35): add governing ability mod once (outside crit mult)
    Blade,    // WeaponFocusMeleeWeapons (37): target's next attack within 6 s has Disadvantage
    Crushing, // WeaponFocusSimpleWeapons (38): add Strength mod once (outside crit mult)
};

constexpr char kChannelForcePoolId[] = "channel_force";
constexpr char kSecondWindPoolId[] = "second_wind";
constexpr float kWeaponFocusRiderDurationSeconds = kUntilEndOfNextTurnSeconds; // 6.0f
constexpr float kSteadyAimDurationSeconds = kRoundSeconds;                     // 3.0f
constexpr float kSteadyAimMoveWindowSeconds = kRoundSeconds;                   // 3.0f
constexpr int kCombat6SteadyAimMinLevel = 3;
constexpr int kCombat6ChannelForceMinLevel = 3;
constexpr int kCombat6SecondWindMinLevel = 3;
constexpr int kChannelForceSw5ePoints = 2; // pointsToForcePoints(2) = 10 FP
constexpr int kSecondWindDieSides = 10;
constexpr float kSecondWindTempHpDurationSeconds = 600.0f;

WeaponFocusCritRider weaponFocusCritRider(FeatType focusFeat, bool isLightsaber);
int rollSecondWindTempHp(int scoutLevel, const RandomIntFn &random = {});

/**
 * ORIGIN-1: SW5e Character Backgrounds for Persistent Galaxy origin skill proficiencies.
 * Skill indices match SkillType 0..7 (ComputerUse..TreatInjury).
 */
constexpr int kMaxOriginSkills = 2;

struct OriginBackgroundSpec {
    const char *id;
    uint8_t defaultSkillMask;
    bool needsFreePick;
};

const OriginBackgroundSpec *findOriginBackground(std::string_view id);
bool isKnownOriginBackground(std::string_view id);
uint8_t defaultOriginSkillMask(std::string_view id);
int countSkillMaskBits(uint8_t mask);
int parseSkillIndex(std::string_view token);
const char *canonicalSkillName(int index);
bool parseOriginSkillMask(std::string_view csv, uint8_t &outMask);

/**
 * PROG-2: SW5e Destiny & Destiny Points constants.
 * One point max per player character (no action, 6 s spend window, 1.5 m ally reach).
 */
constexpr float kDestinySpendWindowSeconds = kUntilEndOfNextTurnSeconds; // 6.0f
constexpr float kDestinyFinalCooldownSeconds = kRoundSeconds;            // 3.0f
constexpr float kDestinyAllyReachMeters = kMetersPerFiveFeet;            // 1.5f
constexpr int kDestinyChannelSw5eForcePoints = 2;                        // pointsToForcePoints(2) = 10 FP

/**
 * ALIGN-1: SW5e Force Alignment Benevolence & Corruption Boons (gated on host option).
 */
enum class LightTier5Boon : uint8_t {
    None = 0,
    Lightbringer = 1, // +50 max FP (10 SW5e force points)
    Protection = 2,   // Big hit (>=25% max HP) against ally within 9 m becomes 0 (short rest)
    LayOnHands = 3,   // Action-bar row: ally within 9 m heals half its max HP (long rest)
};

enum class DarkTier5Boon : uint8_t {
    None = 0,
    Deathbringer = 1,        // +50 max FP (10 SW5e force points)
    Invincibility = 2,       // Big hit (>=25% max HP) against self becomes 0 (short rest)
    IrresistibleOffense = 3, // Your attacks ignore damage resistance effects
    Recovery = 4,            // Action-bar row: self heals half max HP (long rest)
    PowerMastery = 5,        // One known first-tier dark power costs 0 FP
};

constexpr float kAlignBoonRangeMeters = 9.0f;
constexpr int kAlignRerollForcePoints = 1 * kForcePointsPerPoint; // 5 FP
constexpr int kAlignBenevolence1PersuadeBonus = 2;
constexpr int kAlignTier5BonusForcePoints = 10 * kForcePointsPerPoint; // 50 FP
constexpr int kAlignBigHitNumerator = 1;
constexpr int kAlignBigHitDenominator = 4; // >= 25% of target max HP
constexpr char kAlignProtectionPoolId[] = "align_protection";
constexpr char kAlignInvincibilityPoolId[] = "align_invincibility";
constexpr char kAlignLayOnHandsPoolId[] = "align_lay_on_hands";
constexpr char kAlignRecoveryPoolId[] = "align_recovery";

/**
 * GEAR-1: Tech Gadget Framework constants and Tech Point rules.
 */
constexpr char kTechPointsPoolId[] = "tech_points";
constexpr float kGadgetOverloadRadiusMeters = 4.5f;
constexpr float kGadgetOverloadPushMeters = 3.0f;
constexpr float kGadgetWireTowMaxRangeMeters = 18.0f;
constexpr float kGadgetWireTowMaxPullMeters = 7.5f;
constexpr float kGadgetKoltoRadiusMeters = 1.5f;
constexpr float kGadgetKoltoDurationSeconds = 30.0f;
constexpr float kGadgetKoltoPulseIntervalSeconds = kRoundSeconds;
constexpr float kGadgetTargetLockMaxRangeMeters = 28.0f;
constexpr float kGadgetTargetLockDurationSeconds = 1800.0f;
constexpr float kGadgetJumpJetStepMeters = 1.5f;

int techPointPoolMax(int characterLevel, int intModifier, bool isTechSpecialist);
int gadgetKoltoMaxHeals(int intModifier);
float gadgetJumpJetDashMeters(int intModifier, int extraPowerLevels);

/**
 * RACE-5: SW5e Species Gameplay Trait pool IDs and timing/range constants.
 */
constexpr char kSpeciesSecondHeartPoolId[] = "species_second_heart";
constexpr char kSpeciesHitDicePoolId[] = "species_hit_dice";
constexpr char kSpeciesSavingFacePoolId[] = "species_saving_face";
constexpr char kSpeciesDefiantPoolId[] = "species_defiant";
constexpr char kSpeciesInkCloudPoolId[] = "species_ink_cloud";
constexpr char kSpeciesFearsomeRoarPoolId[] = "species_fearsome_roar";
constexpr char kSpeciesVenomousClawsPoolId[] = "species_venomous_claws";

constexpr float kSpeciesRangeMeters = 9.0f;
constexpr float kSpeciesInkCloudRangeMeters = 3.0f;
constexpr float kSpeciesVenomClawsRangeMeters = 3.0f;
constexpr float kSpeciesVenomClawsDurationSeconds = 12.0f;
constexpr float kSpeciesVenomClawsPeriodSeconds = 3.0f;
constexpr float kSpeciesInkCloudDurationSeconds = kUntilEndOfNextTurnSeconds; // 6.0f
constexpr float kSpeciesFearsomeRoarDurationSeconds = kUntilEndOfNextTurnSeconds; // 6.0f
constexpr float kSpeciesBoostSpeedDurationSeconds = kRoundSeconds;              // 3.0f
constexpr int kSpeciesMaxHitDice = 20;
constexpr int kSpeciesSavingFaceCap = 5;

/**
 * BOND-1 Phase 2: Persistent Galaxy hired-companion Force-Bond constants (Tiers 5, 7, 8, 10).
 */
constexpr char kForceBondSharePoolId[] = "force_bond_share";
constexpr int kForceBondMaxTier = 10;
constexpr float kForceBondTier1RangeMeters = 3.0f;
constexpr float kForceBondTier2RangeMeters = 9.0f;
constexpr float kForceBondTier3RangeMeters = 90.0f;

} // namespace sw5e

} // namespace game

} // namespace reone
