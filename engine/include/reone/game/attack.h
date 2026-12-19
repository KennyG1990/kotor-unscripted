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

#pragma once

#include "reone/game/d20/sw5erules.h"
#include "reone/game/effect/damage.h"
#include "reone/game/types.h"
#include "reone/system/smallvector.h"
#include "reone/system/timeevents.h"

namespace reone {

namespace scene {
class ModelSceneNode;
class ISceneGraph;
} // namespace scene

namespace game {

class Action;
struct CombatRound;
class Creature;
class Game;
class IAnimations;
class Item;
class Object;
class ProjectileSpec;
class ServicesView;

static constexpr float kAttackDamageDelay = 1.0f;

/**
 * Make an attack roll with a weapon.
 *
 * Attack bonus is calculated from \p attacker ability modifier (STR for melee,
 * DEX for ranged), \p weapon attack modifier, and \p rollBonus.
 *
 * Critical hit is calculated from \p weapon threat and \p threatBonus. When an
 * attack roll is greater than (20 - threat), it is a critical hit.
 */
AttackResultType computeWeaponAttack(
    const Creature &attacker, const Object &target, const Item &weapon,
    int rollBonus = 0, int threatBonus = 0);

/**
 * Predicate for melee weapon.
 *
 * Stun Baton and Hand-to-Hand is NOT a melee weapon. These require special
 * animations that are different from regular melee weapons.
 */
bool isMeleeWieldType(CreatureWieldType type);

/**
 * Predicate for ranged weapon: blasters, rifles, etc.
 */
bool isRangedWieldType(CreatureWieldType type);

/**
 * Returns true if \p result is HitSuccessful, CriticalHit, AutomaticHit.
 * The rest are variouns forms for failed attacks (Parried, Deflected, etc.)
 */
bool isAttackSuccessful(AttackResultType result);

/**
 * Predicate for feats that resolve as a physical weapon or unarmed attack.
 */
bool isPhysicalAttackFeat(FeatType feat);

/**
 * Base physical damage of a weapon hit before item damage properties: at
 * least 1, or at least 0 for a weapon with the no-damage property.
 */
int weaponBaseDamage(int amount, bool noDamage);

/**
 * Whether a creature can attempt to deflect an incoming blaster bolt: a
 * lightsaber equipped in either hand, and Weapon Proficiency (Lightsaber).
 * True in both K1 and K2 (K2 additionally grants a bonus through the Deflect
 * feat; see blasterDeflectionFeatBonus).
 */
bool canAttemptBlasterDeflection(const Creature &target);

/**
 * K2's Deflect feat (Weapon Master's capstone; not present in K1's
 * feat.2da): +1 at level 1, plus 1 more every 2 levels after (+2 at 3rd, +3
 * at 5th, etc).
 */
int blasterDeflectionFeatBonus(const Creature &target);

/**
 * A lightsaber wielder's deflect roll (a d20 plus their Deflect feat bonus)
 * against the attacker's total ranged attack roll (roll plus attack bonus).
 */
bool resolveBlasterDeflection(int deflectRoll, int deflectBonus, int attackTotal);

/**
 * Pure non-Force combat balance helpers: Disruptor / Sonic / Ion / elemental
 * ranged weapons and Sniper Shot / Power Blast feats bypass lightsaber
 * deflection, while Rapid Shot and heavy repeating blasters penalize it.
 */
bool isUndeflectableRangedAttack(const Item *weapon, FeatType feat);
int rangedDeflectionPenalty(const Item *weapon, FeatType feat);
bool isPureNonForceHero(const Creature &creature);

struct AttackBonusBreakdown {
    int baseAttackBonus {0};
    int strengthModifier {0};
    int dexterityModifier {0};
    int dualWieldPenalty {0};
    int smallOffhandBonus {0};
    int featBonus {0};
    FeatType duelingFeat {FeatType::Invalid};
    int duelingBonus {0};
    int closeProximityRangedBonus {0};
    int meleeOnRangedBonus {0};
    int weaponFocusBonus {0};
    int effectBonus {0};
    /// K2 feats merged into K1 (Targeting, Close Combat, Superior Weapon
    /// Focus: Lightsaber, Superior Two-Weapon Fighting, Dual Strike).
    int k2FeatBonus {0};

    int total() const {
        return baseAttackBonus +
               strengthModifier +
               dexterityModifier +
               dualWieldPenalty +
               smallOffhandBonus +
               featBonus +
               duelingBonus +
               closeProximityRangedBonus +
               meleeOnRangedBonus +
               weaponFocusBonus +
               effectBonus +
               k2FeatBonus;
    }
};

/**
 * Make and collect multiple attacks, but delay damage effects until later.
 */
class AttackBuffer {
public:
    enum class Source {
        Main,
        Offhand,
    };

    /**
     * Construct an ordered physical attack round from the attacker's equipped
     * weapons, active effects, and optional combat feat.
     */
    void addPhysicalAttacks(const Creature &attacker, const Object &target,
                            FeatType feat = FeatType::Invalid);
    /** COMBAT-3 / FORMS-4: queue one weapon attack flagged `fromReaction`. */
    void addReactionAttack(const Creature &attacker, const Object &target, int extraDamage = 0);
    /** COMBAT-5 / COMBAT-4: queue one bonus weapon attack flagged `fromBonusAttack` (cannot re-trigger crit/kill bonus). */
    void addBonusAttack(const Creature &attacker, const Object &target);
    /** COMBAT-4 Great Weapon Mastery: repeat one missed 2H melee attack for Str mod kinetic damage only. */
    void addGwmRepeatAttack(const Creature &attacker, const Object &target, const Item *weapon);

    /**
     * Apply the once-per-action effects of a melee combat feat.
     */
    void resolveMeleeSpecialAttack(
        FeatType feat,
        Creature &attacker,
        Object &target,
        Game &game);

    void resolve(Creature &attacker, Object &target);
    void signal(
        Game &game,
        ServicesView &services,
        Creature &attacker,
        Object &target);

    size_t attackCount() const { return _attacks.size(); }
    void prepareMeleeSequence(
        const IAnimations &animations,
        const std::vector<std::string> &attackAnimations);
    size_t signalReadyMelee(
        int elapsedMilliseconds,
        Game &game,
        ServicesView &services,
        Creature &attacker,
        Object &target);
    int latestMeleeImpactMilliseconds() const;
    void discardPendingMelee();
    bool hasPendingMelee() const;
    // True when any attack in the buffer was made with a ranged weapon.
    bool hasRangedAttack() const;

    /**
     * Get the best result for a series of attacks collected in AttackBuffer.
     */
    AttackResultType result() const;
    bool hasRedirectedShot() const;

private:
    struct Attack {
        Attack(
            Source source,
            bool ranged,
            AttackResultType result,
            int roll,
            AttackBonusBreakdown attackBonusBreakdown,
            int defense,
            bool assuredHit) :
            source(source),
            ranged(ranged),
            result(result),
            roll(roll),
            attackBonusBreakdown(std::move(attackBonusBreakdown)),
            defense(defense),
            assuredHit(assuredHit) {}

        Source source;
        bool ranged;
        bool hasWeapon {true};
        AttackResultType result;
        int roll;
        AttackBonusBreakdown attackBonusBreakdown;
        int defense;
        bool assuredHit;
        bool stunTarget {false};
        int impactTimeMilliseconds {0};
        bool meleeSignaled {false};
        bool redirected {false};
        // COMBAT-2: both dice when an edge applied (roll is the kept one).
        int firstDie {0};
        int secondDie {0};
        int edge {0}; // sw5e::Edge as int: 0 none, 1 advantage, 2 disadvantage
        sw5e::RollHookResult d20Hook;
        bool fromReaction {false}; // COMBAT-2: made as a reaction; no reaction or on-hit proc fires on it
        bool fromBonusAttack {false}; // COMBAT-5 / COMBAT-4: shared once-per-round bonus attack on crit or kill
        bool fromGwmRepeat {false}; // COMBAT-4: GWM missed two-handed repeat (Str mod kinetic only)
        bool usedDuelistReroll {false}; // COMBAT-4: missed attack consumed Duelist reroll
        bool turnedByEquilibrium {false}; // COMBAT-4: hit turned into miss by Equilibrium Mastery
        std::string damageDiceText;
        sw5e::WeaponFocusCritRider focusCritRider {sw5e::WeaponFocusCritRider::None};
        std::string focusCritRiderLog;
        int damageFlags {static_cast<int>(DamageType::Bludgeoning)};
        int pureNonForceHeroBonus {0};
        int foeSlayerAttackBonus {0};
        int foeSlayerDamageBonus {0};
        int titanGrazeDamage {0};
        DamagePacket damage;
        DamagePacket redirectedDamage;
    };

    void addPhysicalAttack(
        const Creature &attacker,
        const Object &target,
        const Item *weapon,
        Source source,
        int attackRollBonus,
        int attackThreatBonus,
        int damageBonus,
        bool fromReaction = false,
        bool suppressStyleReroll = false);
    void resolveDamage(Creature &attacker, Object &target);
    void playAttackSounds(const Attack &attack, Game &game, ServicesView &services, Creature &attacker, Object &target);
    void signalAttack(
        Attack &attack,
        Game &game,
        ServicesView &services,
        Creature &attacker,
        Object &target);
    void applyEffects(
        Attack &attack,
        Creature &attacker,
        Object &target,
        Game &game);
    void addCombatFeedback(
        Game &game,
        ServicesView &services,
        const Creature &attacker,
        const Object &target,
        const Attack &attack) const;

    SmallVector<Attack, 8> _attacks;
    FeatType _feat {FeatType::Invalid};
    size_t _pendingMeleeAttacks {0};
    bool _meleeSequencePrepared {false};
};

/**
 * Projectile is a visual effect of a blaster shot flying from a weapon towards
 * a target on a straight line trajectory.
 */
class Projectile {
public:
    enum Source {
        Main,
        Offhand,
    };

    /**
     * Create a projectile that fires from either the main hand (from a single
     * blaster or a rifle) or the offhand (dual blasters).
     */
    explicit Projectile(Source source, bool miss, bool deflected = false, bool redirected = false) :
        _source(source), _miss(miss), _deflected(deflected), _redirected(redirected) {}

    ~Projectile() { reset(); }

    /**
     * Fires a projectile from \p attacker to \p target. This adds a new model
     * to the \p sceneGraph located at the weapon attachment slot.
     */
    void fire(Creature &attacker, Object &target, scene::ISceneGraph &sceneGraph);

    /**
     * Move the model created by fire() towards the target. When the target is
     * reached, return true. The caller may either continue calling update() to
     * keep the projectile flying in the same direction, or call reset() to
     * remove it.
     */
    bool update(float dt);

    /**
     * Presentation when the projectile arrives: a hit shows its damage
     * types' damagehitvisual rows on \p target, a miss that struck geometry
     * the ground-impact sparks there.
     */
    void presentImpact(Creature &attacker, Object &target);

    /**
     * Redirect a deflected blaster bolt outward from the defender's lightsaber
     * blade on first contact, emitting parry sparks and a transient flash light.
     */
    bool beginRicochet(Creature &attacker, Object &target, scene::ISceneGraph &sceneGraph);

    /**
     * Remove the projectile model from the scene graph.
     */
    void reset();

private:
    Source _source;
    bool _miss;
    bool _deflected {false};
    bool _redirected {false};
    bool _ricocheted {false};
    bool _struckGeometry {false};
    int _damageFlags {0};
    std::shared_ptr<scene::ModelSceneNode> _model;
    std::shared_ptr<scene::ModelSceneNode> _flash;
    glm::vec3 _origin {0.0f};
    glm::vec3 _target {0.0f};
};

/**
 * ProjectileSequence keeps track of multiple projectiles that are supposed to
 * fire at specific time points that match the animation.
 */
class ProjectileSequence {
public:
    /**
     * Add a projectile to the sequence.
     */
    void push_back(float time, Projectile::Source source, bool miss, bool deflected = false, bool redirected = false);

    /**
     * Keep track of time and fire projectiles when necessary. Remove
     * projectiles that reach the target.
     */
    void update(float dt, Creature &attacker, Object &target, scene::ISceneGraph &sceneGraph);

    /**
     * Remove all projectile models.
     */
    void reset();

    bool empty() const { return _projectiles.empty(); }

private:
    TimeEvents _events;
    SmallVector<Projectile, 16> _projectiles;
};

void addProjectilesFromSpec(ProjectileSequence &seq, const ProjectileSpec &spec, bool deflected = false, bool redirected = false);

class AttackSchedule {
public:
    enum State {
        WaitAttack,
        Attack,
        WaitDamage,
        Damage,
        WaitFinish,
        Finish,
    };

    State update(const CombatRound &round, Action &action, float dt);
    void startMelee(int latestImpactMilliseconds);

    bool isMelee() const { return _melee; }
    int meleeElapsedMilliseconds() const { return _meleeElapsedMilliseconds; }

private:
    State _state {WaitAttack};
    float _time {0.0f};
    bool _melee {false};
    int _meleeElapsedMilliseconds {0};
    int _meleeCompletionMilliseconds {0};
    float _meleeElapsedRemainderMilliseconds {0.0f};
};

bool navigateToAttackTarget(Game &game, Creature &attacker, Object &actor, float dt, bool &reachedOnce, bool *doorApproach = nullptr);

std::string getRangedAttackAnim(Creature &attacker, int kind);

} // namespace game

} // namespace reone
