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

#pragma once

#include <optional>

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <deque>
#include <limits>
#include <set>
#include <utility>
#include <vector>

#include "reone/audio/clip.h"
#include "reone/audio/source.h"
#include "reone/graphics/lipanimation.h"
#include "reone/resource/format/2dareader.h"
#include "reone/resource/format/gffreader.h"
#include "reone/resource/parser/gff/git.h"
#include "reone/resource/strings.h"
#include "reone/resource/types.h"
#include "reone/scene/animeventlistener.h"
#include "reone/scene/node/model.h"
#include "reone/script/types.h"
#include "reone/system/timer.h"

#include "../d20/attributes.h"
#include "../d20/empower.h"
#include "../d20/itemattributes.h"
#include "../d20/speciestraits.h"
#include "../d20/sw5erules.h"
#include "../d20/tacticalabilities.h"
#include "../object.h"
#include <unordered_map>

#include "../menupresentation.h"
#include "../runtimeref.h"
#include "../hitphysics.h"
#include "../pathfinder.h"
#include "../tacticalbrain.h"
#include "../visualeffectpresenter.h"

#include "item.h"
#include "../species.h"

namespace reone {

namespace resource {
class Gff;
}

namespace graphics {
class Texture;
}

namespace scene {
class MeshSceneNode;
}

namespace game {

constexpr float kDefaultAttackRange = 2.0f;

/**
 * Playback rate of a walk/run clip whose loop covers clipDistance metres in
 * clipLength seconds, for a creature moving at groundSpeed metres per second.
 * 1 when any input is missing.
 */
float gaitPlaybackRate(float groundSpeed, float clipLength, float clipDistance);

class DamagePacket;
class Spell;
class ModuleSnapshotBuilder;
struct AttackBonusBreakdown;

class Creature : public Object, public scene::IAnimationEventListener {
public:
    enum class ModelType {
        Creature,
        Droid,
        Character
    };

    enum class MovementType {
        None,
        Walk,
        Run
    };

    struct BodyBag {
        std::string name;
        int appearance {0}; /**< index into placeables.2da */
        bool corpse {false};
    };

    struct Perception {
        float sightRange {0.0f};
        float hearingRange {0.0f};
        std::map<uint32_t, RuntimeObjectRef<Object>> seen;
        std::map<uint32_t, RuntimeObjectRef<Object>> heard;

        bool sees(uint32_t id) const {
            auto found = seen.find(id);
            return found != seen.end() && found->second.resolve() != nullptr;
        }
        bool hears(uint32_t id) const {
            auto found = heard.find(id);
            return found != heard.end() && found->second.resolve() != nullptr;
        }
    };

    struct CombatState {
        bool active {false};
        bool shouldDeactivate {false};
        bool debilitated {false};
        RuntimeObjectRef<Object> attackTarget;
        RuntimeObjectRef<Object> attemptedAttackTarget;
        RuntimeObjectRef<Object> attemptedSpellTarget;
        ActionType attackAction {ActionType::QueueEmpty};
        FeatType combatFeat {FeatType::Invalid};
        Timer deactivationTimer;
    };

    struct CombatStats {
        int damageDealt {0};
        int damageTaken {0};
        int hitsLanded {0};
        int critsLanded {0};
        int shotsDeflected {0};
        int attacksParried {0};
        int boltsRedirected {0};
    };

    Creature(
        uint32_t id,
        std::string sceneName,
        Game &game,
        ServicesView &services);

    static bool classof(const Object *from) {
        return from->type() == ObjectType::Creature;
    }

    void loadFromBlueprint(const std::string &resRef);
    void loadAppearance();

    void deserialize(
        const resource::Gff &gff,
        const SerializedIdentityContext &identityContext);

    /**
     * Invalidate state that only exists while this retained creature inhabits
     * one Area. The owning Area supplies its still-live Pathfinder so path
     * handles are released before that owner is destroyed.
     */
    void retireAreaRuntime(
        Pathfinder &pathfinder,
        const std::set<const Object *> &retainedObjects);

    void update(float dt) override;

    void clearAllActions(bool force = false) override;
    void damage(
        int amount,
        const std::shared_ptr<Object> &damager) override;

    void giveXP(int amount);
    void setXP(int xp);

    void playSound(resource::SoundSetEntry entry, bool positional = true);
    void ensureFallbackSoundSet();
    void playSituationalBark(int soundEntry, const std::string &overheadText, int styleCode = 0, float duration = 4.0f);

    void startTalking(const std::shared_ptr<graphics::LipAnimation> &animation);
    void stopTalking();

    bool isSelectable() const override;
    bool isMovementRestricted() const { return _movementRestricted || !canExecuteActions(); }
    bool isLevelUpPending() const;

    glm::vec3 getSelectablePosition() const override;
    float getAttackRange() const;
    int getNeededXP() const;
    float challengeRating() const { return _challengeRating; }
    void setChallengeRating(float rating) { _challengeRating = rating; }
    /** PartyInteract: a companion leading the party may talk to it itself. */
    bool isPartyInteract() const { return _partyInteract; }

    Gender gender() const { return _gender; }
    const std::string &firstNameText() const { return _firstName.str(); }
    const std::string &lastNameText() const { return _lastName.str(); }
    ModelType modelType() const { return _modelType; }
    int appearance() const { return _appearance; }
    CreaturePresentation presentation() const;
    void setPresentation(const CreaturePresentation &presentation);
    uint16_t portraitId() const { return _portraitId; }
    std::shared_ptr<graphics::Texture> portrait() const { return _portrait; }
    // Movement speeds in m/s from creaturespeed.2da, selected by the
    // creature's movement rate (7 = the appearance's moverate row).
    float walkSpeed() const;
    float runSpeed() const;
    int walkRate() const { return _walkRate; }
    void setWalkRate(int rate) { _walkRate = rate; }
    float creaturePersonalSpace() const { return _creaturePersonalSpace; }
    CreatureSize size() const { return _size; }
    void setSize(CreatureSize size) { _size = size; }
    bool isLargeOrSmaller() const { return static_cast<int>(_size) <= static_cast<int>(CreatureSize::Large); }
    CreatureAttributes &attributes() { return _attributes; }
    const CreatureAttributes &attributes() const { return _attributes; }
    ItemAttributes &itemAttributes() { return _itemAttributes; }
    const ItemAttributes &itemAttributes() const { return _itemAttributes; }
    Faction faction() const { return _faction; }

    /**
     * Faction used for reputation between creatures: a party member counts
     * as the player faction whatever its own faction (K2 behaviour; Trask's
     * template is Neutral). design note p1_combat.
     */
    Faction reputationFaction() const;
    int xp() const { return _xp; }
    Alignment alignment() const;
    RacialType racialType() const { return _race; }

    /**
     * @return the skill value scripts see (GetSkillRank): ranks plus the key
     *         ability modifier, or -1/0 per the skills.2da use rules
     */
    int getSkillValue(SkillType skill) const;
    Subrace subrace() const { return _subrace; }
    void setRacialType(RacialType race) { _race = race; }
    void setSubrace(Subrace subrace) { _subrace = subrace; }
    NPCAIStyle aiStyle() const { return _aiStyle; }
    int walkmeshMaterial() const { return _walkmeshMaterial; }
    bool isPC() const { return _isPC; }
    /** Marks the player character (template/save IsPC); re-derives force points. */
    void setIsPC(bool isPC);
    int assignedPuppet() const { return _assignedPuppet; }
    bool isPuppet() const { return _puppet; }
    /**
     * An ambient cameo (cameo.h): a stage prop. Scripts never see it (searches,
     * shapes, faction loops), nothing perceives it, it is not saved.
     */
    bool isCameo() const { return _cameo; }

    void setGender(Gender gender) { _gender = gender; }
    void setAppearance(int appearance) { _appearance = appearance; }
    void setMovementType(MovementType type);
    void setFaction(Faction faction) { _faction = faction; }
    /** Set the serialized base maximum and preserve the existing damage. */
    void setMaxHitPoints(int baseHitPoints) override;
    void setCurrentHitPoints(int hitPoints) override;

    /**
     * Recalculate permanent vitality after attributes, levels or feats change,
     * preserving the exact amount of damage already sustained.
     */
    void recalculatePermanentVitality();

    /** Initialize a newly generated creature at full derived vitality. */
    void initializeGeneratedVitality();

    /** Current vitality translated back to the serialized base-HP axis. */
    int serializedCurrentHitPoints() const;
    void setMovementRestricted(bool restricted) { _movementRestricted = restricted; }
    /**
     * Its player is steering it right now (a co-op guest's movement keys):
     * it is not idle, so the idle engage and the auto-combat retry wait.
     */
    void noteDirectControl() {
        _engageIdle = 0.0f;
        _autoCombatIdle = 0.0f;
    }
    void setImmortal(bool immortal) { _immortal = immortal; }
    bool isImmortal() const { return _immortal; }
    // A friendly player character or companion that is not in the local
    // party, e.g. another co-op player's. Friendly collision treats it like a
    // party member.
    void setCoopPartyCharacter(bool value) { _coopPartyCharacter = value; }
    bool isCoopPartyCharacter() const { return _coopPartyCharacter; }

    /**
     * Encounter provenance (GetIsEncounterCreature): the encounter that
     * spawned this creature, or kObjectInvalid.
     */
    uint32_t encounterId() const;
    void setEncounterId(uint32_t encounterId) {
        _encounterId = encounterId;
        _encounterNotified = false;
    }
    /**
     * Tell the spawning encounter, once, that this creature died or left
     * alive; see Encounter::onSpawnedCreatureGone.
     */
    void notifyEncounterGone(bool died);

    // Death handling (SetIsDestroyable). Defaults: destroyable, raiseable,
    // not selectable when dead.
    bool isDestroyable() const { return _destroyable; }
    bool isRaiseable() const { return _raiseable; }
    void setRaiseable(bool raiseable) { _raiseable = raiseable; }
    bool isSelectableWhenDead() const { return _selectableWhenDead; }
    void setDestroyable(bool destroyable, bool raiseable, bool selectableWhenDead);

    /**
     * Bring a dead, raiseable creature back to life with hpPercent of its
     * maximum hit points (at least 1). Returns false when there was nothing
     * to raise.
     */
    bool resurrect(int hpPercent);

    /**
     * Script control of the lightsaber blades (SetLightsaberPowered). While an
     * override stands, the game's own power changes keep the overridden state.
     */
    void setLightsaberPowerOverride(bool override, bool powered, bool showTransition);
    std::optional<bool> lightsaberPowerOverride() const { return _lightsaberPowerOverride; }

    /** Held in the choke pose by a Choke effect. */
    bool isChoked() const;

    // Knockdown and held poses (design note c08_effects)

    enum class KnockdownPhase {
        None,
        Falling,
        Down,
        GettingUp
    };

    /** Throw speed of a knockback, metres per second. */
    // K2 behaviour: a pushed creature slides at 25 m/s (5 m in 0.2 s).
    static constexpr float kKnockbackSpeed = 25.0f;

    /**
     * Knock the creature off its feet: the fall, held down while a knockdown
     * effect remains, then the get-up. A creature already down is not knocked
     * down again. Advanced in the simulation tick.
     */
    void knockDown();

    /**
     * Throw the creature along the ground, away along direction, over the
     * following ticks. Walls, doors and creatures stop the throw unless
     * ignoreObstacles; it never leaves the walkmesh.
     */
    void startKnockback(const glm::vec2 &direction, float distance, bool ignoreObstacles);

    KnockdownPhase knockdownPhase() const { return _knockdown.phase; }
    bool isKnockedDown() const { return _knockdown.phase != KnockdownPhase::None; }
    float knockbackRemaining() const { return _knockback.remaining; }

    /** The looping clip a held-state effect (whirlwind, paralysis, ...) keeps, if any. */
    std::string getHeldPoseAnimation() const;

    /**
     * Knocked down or held in a pose by an effect: no actions, no movement,
     * no combat reactions.
     */
    bool isHeldInPose() const;

    /**
     * SurrenderToEnemies / SurrenderRetainBuffs: become neutral to everyone
     * and make every creature within 10 m stop what it is doing. Unless
     * retainOwnEffects, effects another creature put on this one are removed
     * (design note c08_effects). The player character is exempt.
     */
    void surrender(bool retainOwnEffects);

    /** Re-evaluate the shown appearance after a Disguise effect or item changed. */
    void refreshDisguise() { updateEquipmentPresentation(); }

    /** Walk and run speed multiplier from movement speed effects. */
    float getMovementSpeedFactor() const;

    /** Held in place by an Entangle effect: it can act, but not move. */
    bool isEntangled() const;

    // Batch C08b effect queries (design note c08b_effects).

    /** Blinded (EffectBlind): the creature sees nothing. */
    bool isBlind() const;
    /**
     * Distracted by Mind Trick or Droid Trick: sees party members only when
     * they come within kDistractedNoticeRange.
     */
    bool isDistracted() const;
    static constexpr float kDistractedNoticeRange = 2.0f;
    /** Under Psychic Static (a confusion effect). */
    bool isConfused() const;
    /** The best Force resistance increase, less every decrease, never below 0. */
    int getForceResistance() const;
    /** Blaster bolt deflection increases less decreases, from effects. */
    int getBlasterDeflectionModifier() const;
    /** Vitality / force point regeneration modifiers, percent, summed. */
    int getVitalityRegenPercent() const;
    int getForcePointRegenPercent() const;
    /** Live VP regeneration modifier effects, counted (each doubles natural HP regeneration). */
    int getVitalityRegenModifierCount() const;
    /**
     * Summed value of the equipped, active Regeneration (hit points) or
     * RegenerationForcePoints (force points) item properties.
     */
    int getItemRegeneration(bool forcePoints) const;
    /** Force Body level (0, 1, 2) while one applies, else -1; the best one wins. */
    int getForceBodyLevel() const;
    /** Body Fuel is on. */
    bool hasBodyFuel() const;
    /** Fury is on; each kill while it is adds 1 to its damage bonus, up to 6. */
    bool isInFury() const;
    int furyDamageBonus() const { return isInFury() ? _furyDamageBonus : 0; }
    void resetFury() { _furyDamageBonus = 0; }
    void addFuryKill();
    static constexpr int kMaximumFuryDamageBonus = 6;

    /**
     * EffectFactionModifier: the creature belongs to another faction while
     * the effect lasts. The latest modifier wins; with none left the creature
     * returns to the faction it had before the first one.
     */
    void refreshFactionModifier();
    /** The faction to save: the creature's own, not a modifier's. */
    Faction serializedFaction() const;

    /** A held-state effect began: stop moving and take its pose. */
    void enterHeldPose();

    /** A held-state effect ended: take whatever pose the state now calls for. */
    void leaveHeldPose();

    void setAIStyle(NPCAIStyle style) { _aiStyle = style; }
    void setAssignedPuppet(int puppet) { _assignedPuppet = puppet; }
    void setPuppet(bool puppet) { _puppet = puppet; }
    void setCameo(bool cameo) { _cameo = cameo; }
    void setWalkmeshMaterial(int material) { _walkmeshMaterial = material; }

    // Animation

    void playAnimation(AnimationType type, scene::AnimationProperties properties = scene::AnimationProperties()) override;

    void playAnimation(CombatAnimation anim, CreatureWieldType wield, int variant = 1);
    void playAnimation(const std::string &name, scene::AnimationProperties properties = scene::AnimationProperties());
    bool playAnimation(const std::shared_ptr<graphics::Animation> &anim, scene::AnimationProperties properties = scene::AnimationProperties());
    // Holds an externally sourced animation until resumeStateDrivenAnimation is called.
    bool playExternalAnimation(const std::shared_ptr<graphics::Animation> &anim, scene::AnimationProperties properties = scene::AnimationProperties());
    void resumeStateDrivenAnimation();

    /**
     * Play an animation as a layer over whatever the creature is already doing,
     * including while it is walking or running. Unlike the other playAnimation
     * overloads this neither waits for the creature to stand still nor takes
     * over its state-driven animation, so locomotion carries on underneath and
     * the layer disappears on its own once it has run.
     */
    void playOverlayAnimation(AnimationType type);

    void updateModelAnimation();
    void syncTalkLayer(scene::ModelSceneNode &model);
    void updateDecay(float dt);
    void spawnBodyBag();

    // END Animation

    // Equipment

    bool equip(const std::string &resRef);
    /** Validate an equipment commit without changing ownership. */
    bool canEquip(int slot, const std::shared_ptr<Item> &item) const;
    bool equip(int slot, const std::shared_ptr<Item> &item);
    /** Validate an equipment replacement without changing ownership. */
    bool canReplaceEquipment(
        int slot,
        const std::shared_ptr<Item> &item,
        const Object &displacedReceiver) const;
    bool replaceEquipment(
        int slot,
        const std::shared_ptr<Item> &item,
        Object &displacedReceiver);
    /** Remove the equipment ownership edge for immediate transfer or retirement. */
    std::shared_ptr<Item> takeEquippedItem(const std::shared_ptr<Item> &item);
    /** Unequip an Item directly into an explicit owning inventory. */
    bool moveEquippedItemTo(
        const std::shared_ptr<Item> &item,
        Object &receiver);

    bool isSlotEquipped(int slot) const;

    /**
     * Exchange the two weapon sets: the items in the main- and off-hand slots
     * trade places with those in the second set's slots, empty slots
     * included. Returns false, changing nothing, when all four are empty.
     */
    bool swapWeaponSets();
    /**
     * Rebuild the effects of every equipped item and its presentation, after
     * an equipped item's properties or model changed (an upgrade assembled).
     */
    void refreshEquippedItems();
    void syncUnarmouredImplantProperties();

    std::shared_ptr<Item> getEquippedItem(int slot) const;
    CreatureWieldType getWieldType() const;
    /**
     * Conversation UnequipItems/UnequipHItem: hide the weapon models and the
     * head item for a scene. Presentation only; equipment is unchanged.
     */
    void setSceneHiddenEquipment(bool weapons, bool headItem);
    /** Plays a sound-set entry: always for the leader, by chance for others within 30 m. */
    bool bark(resource::SoundSetEntry entry, int othersPercent);
    /** Swing/clash/parry and body-fall model events; true when handled. */
    bool playFoleyEvent(const std::string &name);
    void presentBladeContact();
    void presentSaberClashWith(Creature *opponent, const glm::vec3 *forcedPoint = nullptr);
    void onSaberParryClash(Creature &opponent);
    bool isRightSaberStowed() const { return _saberStowedRight; }
    bool isLeftSaberStowed() const { return _saberStowedLeft; }
    float saberHipOffsetX() const { return _saberHipOffsetX; }
    bool sceneHidesWeapons() const { return _sceneHideWeapons; }
    bool sceneHidesHeadItem() const { return _sceneHideHeadItem; }

    const std::map<int, std::shared_ptr<Item>> &equipment() const { return _equipment; }
    std::vector<std::shared_ptr<Object>> ownedRuntimeObjects() const override;

    // END Equipment

    // Pathfinding
    bool navigateTo(const glm::vec3 &dest, bool run, float distance, float dt);
    void clearPath();
    // True once repeated path requests toward the current destination have
    // failed. Callers use it to abandon an action instead of waiting forever.
    bool navigationFailed() const { return _pathRequestFailures >= kMaxPathRequestFailures; }
    // Backstop (ours): seconds without getting closer to the destination
    // before navigation gives up even when nothing counted as a bump.
    static constexpr float kNavigationGiveUpSeconds = 6.0f;
    void advanceOnPath(const glm::vec3 &dest, const glm::vec3 &dir, bool run, float distance, float dt);
    glm::vec3 computeSteeringForce(const Uniwalk &uni, const glm::vec3 &next, float dt);
    // Direction of a side-step away from an obstruction: perpendicular to
    // \p desired, towards the side that is on the walkmesh and clear of
    // creatures. Deterministic; attempts alternate sides.
    glm::vec3 chooseSideStep(const Uniwalk &uni, const glm::vec3 &desired, const glm::vec3 &keepout) const;
    // Lateral force that steers around creatures standing in the way along
    // \p forward. Creatures are considered in object-id order; a creature
    // straight ahead is passed on the right.
    glm::vec3 computeCreatureAvoidance(const glm::vec3 &forward) const;
    void registerBump();
    void rememberPassSide();
    MovementType movementType() const { return _movementType; }
    bool isTalking() const { return _talking; }
    /**
     * A party member that arrived on a FollowLeader keeps following: when
     * the leader moves off, it goes after it again at once instead of
     * standing until its heartbeat re-issues the follow (up to 6 s, the
     * follower's "inefficient" bursts). Anything else it is ordered ends it.
     */
    void setFollowingLeader(bool following) { _followingLeader = following; }
    bool isFollowingLeader() const { return _followingLeader; }
    // END Pathfinding

    // Blocking doors

    /**
     * Remember the door that obstructed the last attempted step. Written by the
     * collision layer for every mover, including the directly controlled player.
     *
     * This lives only to carry the obstruction from the collision test to the
     * blocked event raised after the step. It is not what scripts read:
     * GetBlockingDoor answers from the argument captured when the event was
     * raised, so it stays fixed for that run while this keeps changing.
     */
    void setBlockingDoor(uint32_t doorId) { _blockingDoorId = doorId; }

    void clearBlockingDoor() { _blockingDoorId = script::kObjectInvalid; }
    // What stopped this tick's step, if anything: another creature, or static
    // geometry (walls, doors, placeables). Recorded by Area::moveCreature.
    void recordStepBlock(uint32_t creatureId, bool staticObstruction) {
        _stepBlockCreature = creatureId;
        _stepBlockStatic = staticObstruction;
    }
    // The side this creature passes a blocker on when both sides score the
    // same (K2: one remembered flag per creature, flipped by every detour).
    bool passesOnLeft() const { return _passLeft; }
    void setPassesOnLeft(bool left) { _passLeft = left; }
    int bumpCount() const { return _bumpCount; }

    uint32_t blockingDoorId() const { return _blockingDoorId; }

    /**
     * Edge-trigger ScriptOnBlocked for the door currently obstructing this
     * creature. Called by navigation after each attempted step, so it only
     * applies to AI, script and action driven movement. A continuous
     * obstruction by the same door reports once; an unobstructed step re-arms.
     */
    void dispatchBlockedEvent();

    // END Blocking doors

    // Perception

    void onObjectSeen(const std::shared_ptr<Object> &object);
    void onObjectVanished(const std::shared_ptr<Object> &object);
    void onObjectHeard(const std::shared_ptr<Object> &object);
    void onObjectInaudible(const std::shared_ptr<Object> &object);

    void setObjectSeen(const std::shared_ptr<Object> &object, bool seen);
    void setObjectHeard(const std::shared_ptr<Object> &object, bool heard);
    void runOnNotice(const Object &object, bool heard, bool seen);
    void refreshVisibilityPerception();

    static constexpr uint8_t kSeeInvisibleCounter = 0x01;
    static constexpr uint8_t kUltravisionCounter = 0x02;
    static constexpr uint8_t kTrueSeeingCounter = 0x04;

    void setVisibilityCounter(uint8_t bit);
    void restoreVisibilityCounter(
        EffectType type,
        uint8_t bit,
        EffectId removedEffect,
        bool trueSeeingRemovalQuirk = false);
    bool hasVisibilityCounter(uint8_t bits) const;

    const Perception &perception() const { return _perception; }

    // END Perception

    // Combat

    void activateCombat();
    void deactivateCombat(float delay);
    void setLightsabersPowered(bool powered, bool animate);
    void updateLightsaberSoundPositions();
    void updateLightsaberStow(bool immediate = false);
    void updateLightsaberStow(scene::ModelSceneNode &body, bool immediate);
    void updateLightsaberPresentationEffects(float dt);
    bool areLightsabersPowered() const { return _lightsabersPowered; }
    void flourishLightsaber();
    std::string weaponModelName(int slot) const { return getWeaponModelName(slot); }

    /**
     * Hand this creature's combat to its AI: on its next update with an empty
     * action queue, and while it is not a player-controlled leader, it runs
     * its end-of-round script once (the generic AI decides its next round).
     */
    void requestCombatHandover() { _combatHandoverPending = true; }
    bool isCombatHandoverPending() const { return _combatHandoverPending; }

    /**
     * Auto-combat (opt-in, per character; it stays with the character across
     * leader switches): while this creature leads, its combat rounds are
     * decided by the same generic AI party members use. Queued player actions
     * run first.
     */
    bool autoCombat() const { return _autoCombat; }
    void setAutoCombat(bool autoCombat) { _autoCombat = autoCombat; }
    /** What the companion brain holds back for this creature (console brainholds); 0, the default, is nothing.
     *  1 attack feats, 2 Force powers, 4 grenades, 8 healing items, 16 other items. Not kept in saves. */
    uint32_t brainHolds() const { return _brainHolds; }
    void setBrainHolds(uint32_t holds) { _brainHolds = holds; }
    /** How fast the mouth moves on a line with no voice (1: as the game plays it). */
    void setSilentTalkSpeed(float speed) {
        speed = speed < 0.1f ? 0.1f : (speed > 1.0f ? 1.0f : speed);
        if (speed != _silentTalkSpeed) {
            _silentTalkSpeed = speed;
            _talkLayerOn = false; // the loop is started again at the new speed
            _animDirty = true;
        }
    }
    // Stealth Mode (design note stealth)

    /** In Stealth Mode: hostile observers notice it only by an Awareness check. */
    bool isStealthed() const { return _stealthMode; }
    /** Turn the mode on or off with no checks (the game's request path checks). */
    void setStealthMode(bool on);
    /** A stealth unit (baseitems.2da Stealth_Unit) in the belt or creature armour slot. */
    bool hasStealthUnitEquipped() const;
    /** Stealthed and without K2's Stealth Run feat: walking only. */
    bool stealthWalkOnly() const;
    /** Co-op client: the host's word on the mode, for the HUD and walking (no visual of its own). */
    void setReplicaStealthMode(bool on) { _stealthMode = on; }
    /** Co-op client: keep combat guard stance synced with host replicas. */
    void setReplicaCombatActive(bool active);
    /** Co-op client: the host's level-up state for this creature (HUD icon, level-up button). */
    void setReplicaLevelUp(bool due);

    bool brainRepositioned() const { return _brainRepositioned; }
    void setBrainRepositioned(bool value) { _brainRepositioned = value; }

    tactical::TacticalAIProfile tacticalAIProfile() const { return _tacticalAIProfile; }
    void setTacticalAIProfile(tactical::TacticalAIProfile profile) { _tacticalAIProfile = profile; }
    float mmoDamageMultiplier() const { return _mmoDamageMultiplier; }
    void setMmoDamageMultiplier(float mult) {
        _mmoDamageMultiplier = std::isfinite(mult) ? std::clamp(mult, 0.25f, 5.0f) : 1.0f;
    }
    // A host-tuned boss's flat attack and defence bonuses (coopsandbox
    // tune_npc ab_bonus / ac_bonus), 0..20. Zero unless a host sets them.
    int mmoAttackBonus() const { return _mmoAttackBonus; }
    void setMmoAttackBonus(int bonus) { _mmoAttackBonus = std::clamp(bonus, 0, 20); }
    int mmoDefenseBonus() const { return _mmoDefenseBonus; }
    void setMmoDefenseBonus(int bonus) { _mmoDefenseBonus = std::clamp(bonus, 0, 20); }
    // CRAFT-6: passive 2-piece / 4-piece planetary crafted set synergies.
    void recomputeCraftedSetBonuses();
    int craftedSetSaveBonus() const { return _craftedSetSaveBonus; }
    int craftedSetDefenseBonus() const { return _craftedSetDefenseBonus; }
    int craftedSetRegenBonus() const { return _craftedSetRegenBonus; }
    uint8_t craftedSet2pcId() const { return _craftedSet2pcId; }
    uint8_t craftedSet4pcId() const { return _craftedSet4pcId; }
    std::string bodyTextureName() const { return getBodyTextureName(); }
    // RAID-3 Legendary Resistance: a tuned boss turns a failed save against an
    // enemy's effect into a success, spending one charge (coopsandbox
    // tune_npc legendary_resist, 0..5). Zero, the default, never applies.
    int legendaryResistanceLeft() const { return _legendaryResistLeft; }
    int legendaryResistanceUsed() const { return _legendaryResistUsed; }
    void setLegendaryResistance(int charges) {
        _legendaryResistLeft = std::clamp(charges, 0, 5);
        _legendaryResistUsed = 0;
    }
    tactical::TacticalCombatState &tacticalState() { return _tacticalState; }
    const tactical::TacticalCombatState &tacticalState() const { return _tacticalState; }

    /**
     * Cancel Combat: clear the queue and leave combat mode now.
     */
    void cancelCombatNow();

    /**
     * Cancel Combat holds a player's character back: no automatic attack is
     * queued for it (end-of-round continuation, co-op idle engage) until its
     * player gives another order or no enemy is in sight.
     */
    bool isCombatHeld() const { return _cancelCombatPending || _combatHeld; }

    /** Run the end-of-round AI for this leader as if it were a follower. */
    void runAutoCombatRound();

    bool isInCombat() const { return _combatState.active; }
    bool isDebilitated() const;
    bool isTemporarilyDead() const;
    bool isInvisibleTo(const Creature &observer) const;
    void clearHostileActionsAgainst(const Object &object);
    bool isTwoWeaponFighting() const;
    std::shared_ptr<Item> getOffhandAttackWeapon() const;

    /** The stored base force points (ForcePoints), before Wisdom. */
    int forcePoints() const { return _forcePoints; }
    int currentForce() const { return _currentForce; }
    /** The derived maximum (design note c03_stats, "Maximum"). */
    int maxForcePoints() const { return _maxForcePoints; }

    /**
     * Raises the base (blueprint) force points, as a level-up does; the
     * maximum is re-derived and current moves by the same change.
     */
    void addBaseForcePoints(int amount);

    /**
     * Re-derive the maximum after levels, classes or Wisdom change. Current
     * force points move by the change and stay within 0..maximum.
     */
    void recalculateForcePoints();

    /** Lowers the current force points, not below zero. */
    void drainForcePoints(int amount);

    /** Sets current force points within 0..maximum plus the temporary pool. */
    void setCurrentForcePoints(int value);

    /** Current force points on the serialized base axis (CurrentForce). */
    int serializedCurrentForce() const;

    /**
     * Temporary force points and hit points (design note c08b_effects): a
     * separate pool that the current value includes and the maximum does not.
     * Adding raises the current value by the amount; removing lowers it by the
     * amount (never below 0 for force points; hit points that fall below 1
     * kill the creature).
     */
    int temporaryForcePoints() const { return _temporaryForce; }
    void addTemporaryForcePoints(int amount);
    void removeTemporaryForcePoints(int amount);
    int temporaryHitPoints() const { return _temporaryHitPoints; }
    void addTemporaryHitPoints(int amount);
    void removeTemporaryHitPoints(int amount);

    /**
     * What spell costs this creature in force points (spells.2da forcepoints,
     * forceadjust.2da; under Force Body, only its force point share),
     * including any qualifying armed FORCE-4 empower surcharge.
     */
    int forcePowerCost(const Spell &spell) const;
    int forcePowerCostForMask(const Spell &spell, uint8_t appliedMask) const;
    /** Under Force Body, the share of a cost paid in force points (and again in hit points). */
    int forceBodyShare(int cost) const;
    bool canAffordForcePower(const Spell &spell) const;
    bool canAffordForcePowerForMask(const Spell &spell, uint8_t appliedMask) const;
    /** Pays for a power at the start of its cast; never fails, clamps at 0. */
    void spendForcePoints(const Spell &spell);
    void spendForcePointsForMask(const Spell &spell, uint8_t appliedMask);
    /**
     * The cast of \p spell has begun: its force point cost is recorded as the
     * charge stands now, whether or not this cast pays it (an item or cheat
     * cast does not). GetSpellForcePointCost reads the recorded cost.
     */
    void recordSpellForcePointCost(const Spell &spell);
    void recordSpellForcePointCostForMask(const Spell &spell, uint8_t appliedMask);
    /** The cost recorded by the last cast of \p spell, if that was the last cast recorded. */
    std::optional<int> recordedSpellForcePointCost(SpellType spell) const;

    // COMBAT-2: the one place an attack or save roll's edge is decided.
    // No edge unless something grants one, so plain rolls are unchanged.
    struct EdgeSources {
        bool advantage {false};
        bool disadvantage {false};
    };
    EdgeSources edgeSourcesFor(
        sw5e::RollKind kind,
        const Object *opponent = nullptr,
        int savingThrow = 0,
        SavingThrowType savingThrowType = SavingThrowType::All,
        bool isFearSave = false) const;
    sw5e::Edge edgeFor(
        sw5e::RollKind kind,
        const Object *opponent = nullptr,
        int savingThrow = 0,
        SavingThrowType savingThrowType = SavingThrowType::All,
        bool isFearSave = false) const;
    void grantEdge(sw5e::RollKind kind, sw5e::Edge edge, float seconds);
    void clearEdgeGrants() { _edgeGrants.clear(); }
    const std::vector<sw5e::EdgeGrant> &edgeGrants() const { return _edgeGrants; }

    // COMBAT-2: single re-roll / bonus-die / turn-outcome hook registration.
    int registerRollHook(sw5e::RollHookFn hook);
    bool unregisterRollHook(int hookId);
    void clearRollHooks();
    size_t rollHookCount() const { return _rollHooks.size(); }
    sw5e::RollHookResult applyRollHooks(
        sw5e::RollKind kind,
        const sw5e::D20Roll &initialRoll,
        const Object *opponent = nullptr,
        int savingThrow = 0,
        int modifier = 0,
        int targetNumber = 0,
        bool currentlyPassing = false,
        bool criticalThreat = false,
        bool hostileRoll = true,
        bool suppressStyleReroll = false,
        SavingThrowType savingThrowType = SavingThrowType::All,
        bool isFearSave = false) const;

    // COMBAT-2: single-slot caster concentration.
    void beginConcentration(
        int32_t spellId,
        std::vector<uint32_t> targetIds = {},
        bool lingering = false,
        bool refocusedAvailable = false);
    void addConcentrationTarget(uint32_t targetId);
    void endConcentration(const char *reason = nullptr);
    bool isConcentrating() const { return _concentration.spellId >= 0; }
    int32_t concentrationSpellId() const { return _concentration.spellId; }
    const std::vector<uint32_t> &concentrationTargetIds() const { return _concentration.targetIds; }
    bool concentrationLingering() const { return _concentration.lingering; }
    bool concentrationRefocusedAvailable() const { return _concentration.refocusedAvailable; }
    bool checkConcentrationOnDamage(int damage);

    // COMBAT-2: one reaction per 3 s round. Refused while spent, while
    // debilitated (stunned), when dead, when the trigger was itself a
    // reaction, and for a dead or plot-flagged trigger.
    bool reactionReady() const;
    bool tryConsumeReaction(const Object *trigger = nullptr, bool triggerFromReaction = false) const;
    float reactionCooldown() const { return _reactionCooldown; }

    // COND-1 slowed levels (SW5e): every live slowed source adds its levels,
    // up to 4. Levels 1-3 cut 0.5, 0.833 and 1.0 of base speed after speed
    // bonuses; level 4 roots. Each source keeps its own duration. Returns
    // false, applying nothing, for a plot-flagged or dead creature.
    int slowedLevel() const;
    bool applySlowedLevels(int levels, float seconds, const std::shared_ptr<Object> &source = nullptr);
    static float slowedSpeedCut(int level);

    // COND-1 Shocked (SW5e Player's Handbook): no reactions, and an instant
    // ability (the bonus-action rows) costs the next attack round, which
    // becomes one forced miss. Host-side and timed; a plot-flagged or dead
    // creature takes none.
    bool isShocked() const { return _shockedSeconds > 0.0f && !isDead(); }
    float shockedSecondsLeft() const { return _shockedSeconds; }
    bool applyShocked(float seconds);
    void onInstantAbilityUsed();
    bool attackRoundForfeitPending() const { return _attackRoundForfeit || _commanderAttackForfeit; }
    bool consumeAttackRoundForfeit() const;
    void setCommanderAttackForfeit(bool forfeit = true) { _commanderAttackForfeit = forfeit; }

    // COND-1 Exhaustion (SW5e Player's Handbook, 6 cumulative levels) & Restrained:
    // L1 skill dis, L2 +1 slowed level, L3 attack/save dis, L4 max HP halved,
    // L5 4 slowed levels, L6 downed (co-op allies) or death. Long Rest -1 level.
    static constexpr int kMaxExhaustionLevel = 6;
    int exhaustionLevel() const { return _exhaustionLevel; }
    int exhaustionSlowedLevels() const;
    bool applyExhaustionLevels(int levels);
    bool removeExhaustionLevels(int levels);
    void clearExhaustion();
    void restoreExhaustionLevel(int level);
    bool applyRestrained(
        float seconds,
        const std::shared_ptr<Object> &source = nullptr,
        int32_t spellId = -1,
        const RepeatSaveSpec *repeatSave = nullptr);

    // COND-1 crowd-control diminishing returns. On the Persistent Galaxy (sandbox) host,
    // a boss-like creature, or a guest player hit by another guest player,
    // takes each category in full, then for half, then not at all until 18 s
    // pass with none landing. Story and friend co-op keep vanilla durations.
    bool crowdControlDiminishes(uint32_t sourceId) const;
    /** Count one landed `category` (tactical_abilities::CcCategory) and return what it lasts. */
    float diminishCrowdControl(int category, float baseSec);
    int ccRecentCount(int category) const;
    float ccWindowLeft(int category) const;

    // COMBAT-2: the rest signal and the pools it refills. The short-rest
    // count only runs for a creature that has a pool.
    void onRested(sw5e::RestKind kind);
    float shortRestProgress() const { return _shortRestSeconds; }
    int restCount(sw5e::RestKind kind) const { return kind == sw5e::RestKind::Short ? _shortRests : _longRests; }
    bool hostileWithin(float meters) const;
    void setChargePool(const std::string &id, int max, sw5e::RestKind refill, int refillAmount);
    void setChargePoolSynced(const std::string &id, int current, int max, sw5e::RestKind refill, int refillAmount);

    /** COMBAT-3: Superiority pool sync, save DCs, armed maneuvers, and reactions. */
    void syncSuperiorityPool();
    int superiorityMartialLevel() const;
    int maneuverAbilityModifier(bool physical) const;
    int maneuverSaveDC(bool physical) const;

    void armManeuver(int spellId, float seconds);
    int armedManeuver() const { return _armedManeuverSeconds > 0.0f ? _armedManeuverSpellId : 0; }
    int consumeArmedManeuver();

    bool isReactionManeuverReady(int spellId) const {
        return _reactionManeuverSpellId > 0 && _reactionManeuverSpellId == spellId;
    }
    int readyReactionManeuver() const {
        return _reactionManeuverSpellId;
    }
    void setReactionManeuverReady(int spellId);
    void clearReactionManeuver();

    void markDistracted(uint32_t byCreatureId, float seconds);
    bool isCurrentlyDistracted() const { return _distractedSeconds > 0.0f && _distractedById != 0; }
    bool isDistractedFor(const Creature &attacker) const;
    bool consumeDistractedFor(const Creature &attacker) const;

    void recordLandedManeuver(int spellId, uint32_t targetId);
    int lastLandedManeuverSpellId() const { return _lastLandedManeuverTtl > 0.0f ? _lastLandedManeuverSpellId : 0; }
    uint32_t lastLandedManeuverTargetId() const { return _lastLandedManeuverTtl > 0.0f ? _lastLandedManeuverTargetId : 0; }

    /** COMBAT-3: Parry reaction reduction; runs after immunity/resistance/reduction. */
    int tryApplyParryReaction(int incomingDamage, const Object *attacker);
    bool spendCharge(const std::string &id, int count = 1) const;
    bool removeChargePool(const std::string &id);
    const sw5e::ChargePool *chargePool(const std::string &id) const;

    /** COMBAT-5: SW5e Luck, Inspiring Leader, and Fanatic bonus attack state. */
    void syncCombat5Pools();
    void resetCombat5State();
    float luckLockoutRemaining() const { return _luckLockoutSeconds; }
    bool isLuckLocked() const { return _luckLockoutSeconds > 0.0f; }
    void startLuckLockout(float seconds) const { _luckLockoutSeconds = std::max(_luckLockoutSeconds, std::max(0.0f, seconds)); }
    bool inspiringLeaderReceivedSinceRest() const { return _inspiringLeaderReceivedSinceRest; }
    void setInspiringLeaderReceivedSinceRest(bool used) { _inspiringLeaderReceivedSinceRest = used; }
    bool critKillBonusAttackReady() const { return _critKillBonusAttackCooldown <= 0.0f; }
    bool tryConsumeCritKillBonusAttack();
    void setForcedNextD20(int d20) const { _forcedNextD20 = (d20 >= 1 && d20 <= 20) ? d20 : 0; }
    int forcedNextD20() const { return _forcedNextD20; }
    sw5e::D20Roll rollD20ForCombat(sw5e::Edge edge) const;
    const std::vector<sw5e::ChargePool> &chargePools() const { return _chargePools; }
    /** Restore pools as saved: invalid entries are dropped, current is clamped to max. */
    void setChargePools(const std::vector<sw5e::ChargePool> &pools);
    /** The pools a saved creature record carries (its optional COOPChargePools list), unvalidated. */
    static std::vector<sw5e::ChargePool> chargePoolsFromSave(const resource::Gff &gff);

    /** COMBAT-4: SW5e Fighting Styles & Masteries state and equipment helpers. */
    bool isSingleWeaponWield() const;
    bool isTwoHandedMeleeWeapon(const Item *weapon) const;
    sw5e::ArmorWeight equippedArmorWeight() const;
    bool isWearingMediumOrHeavyArmor() const;
    bool isWearingLightOrNoArmor() const;
    void setStyleMark(sw5e::StyleMarkKind kind, uint32_t targetId, float seconds);
    void clearStyleMark();
    bool isStyleMarkActive(sw5e::StyleMarkKind kind, const Object *opponent = nullptr) const;
    int defenseStyleMarkReduction(const Object *attacker) const;
    int equilibriumMarkBonus(const Object *opponent) const;
    bool hasForcedMovementSaveAdvantage() const;
    void setDuelistFeint(uint32_t targetId, float seconds);
    bool duelistFeintActiveFor(const Object *opponent) const;
    bool consumeDuelistFeintFor(const Object *opponent) const;
    bool duelistRerollReady() const { return !isDead() && !isDebilitated() && _duelistRerollCooldown <= 0.0f; }
    bool tryConsumeDuelistReroll() const;
    bool gwmRepeatReady() const { return !isDead() && !isDebilitated() && _gwmRepeatCooldown <= 0.0f; }
    bool tryConsumeGwmRepeat();
    void validateStyleStateForEquipment();
    void resetCombat4State();

    /** PROG-1: Non-Force Level 30-50 Class Capstones & SW5e Ability Capstone Feats. */
    bool canUseFoeSlayer() const;
    int tryConsumeFoeSlayerBonus() const;
    void syncProg1Pools();

    /** GEAR-1: Tech Gadget Framework state, Tech Point pool, Kolto Dispenser zone & Target Lock. */
    struct KoltoDispenserZone {
        bool active {false};
        glm::vec3 center {0.0f};
        float remainingSeconds {0.0f};
        float pulseTimer {0.0f};
        int healsRemaining {0};
        int diceCount {1};
    };
    void refreshItemAttributes();
    bool hasAnyGadgetItem() const;
    void syncTechPointsPool(bool createIfMissing = false);
    int techPointsCurrent() const;
    int techPointsMax() const;
    void startKoltoDispenserZone(const glm::vec3 &center, float durationSec, int maxHeals, int diceCount);
    void clearKoltoDispenserZone();
    const KoltoDispenserZone &koltoDispenserZone() const { return _koltoDispenser; }
    KoltoDispenserZone &koltoDispenserZone() { return _koltoDispenser; }
    void setTargetLock(uint32_t targetId, float durationSec);
    void clearTargetLock();
    uint32_t targetLockTargetId() const { return _targetLockTargetId; }
    float targetLockSeconds() const { return _targetLockSeconds; }
    bool hasTargetLockOn(const Object &target) const;
    void resetProg1State();

    /** BOND-1 Phase 2: Hired-companion Force-Bond state and combat hooks (Tiers 5, 7, 8, 10). */
    uint32_t forceBondPartnerId() const { return _forceBondPartnerId; }
    int forceBondTier() const { return _forceBondTier; }
    bool cheatDeathUsedThisLongRest() const { return _cheatDeathUsedThisLongRest; }
    void markCheatDeathUsedThisLongRest() {
        _cheatDeathUsedThisLongRest = true;
        _darkRegenCheatUsed = true;
    }
    bool isForceBondSharingActive() const { return _forceBondSharingActive; }
    void setForceBondSharingActive(bool active) { _forceBondSharingActive = active; }
    void setForceBond(uint32_t partnerId, int tier);
    void syncForceBondSharePool(const Creature *partner);
    std::shared_ptr<Creature> activeForceBondPartner(int minTier) const;
    void recordAttackTarget(uint32_t targetId) const;
    bool recentlyAttackedTarget(uint32_t targetId) const;
    bool tryConsumeForceBondReroll() const;

    /** COMBAT-6: Weapon-Focus timed riders & Class Improvements (Steady Aim, Channel, Second Wind). */
    void syncCombat6Pools();
    void resetCombat6State();
    void setNextIncomingAttackAdvantage(float seconds);
    bool hasNextIncomingAttackAdvantage() const { return !isDead() && _nextIncomingAttackAdvantageSeconds > 0.0f; }
    float nextIncomingAttackAdvantageSeconds() const { return _nextIncomingAttackAdvantageSeconds; }
    bool consumeNextIncomingAttackAdvantage() const;
    void setNextAttackDisadvantage(float seconds);
    bool hasNextAttackDisadvantage() const { return !isDead() && _nextAttackDisadvantageSeconds > 0.0f; }
    float nextAttackDisadvantageSeconds() const { return _nextAttackDisadvantageSeconds; }
    bool consumeNextAttackDisadvantage() const;
    void recordVoluntaryMovement();
    bool movedRecentlyForSteadyAim() const { return _recentMoveBlockSeconds > 0.0f; }
    float recentMoveBlockSeconds() const { return _recentMoveBlockSeconds; }
    void activateSteadyAim(float seconds);
    bool hasSteadyAimAdvantage() const { return !isDead() && _steadyAimAdvSeconds > 0.0f; }
    bool consumeSteadyAimAdvantage() const;
    bool isSteadyAimRooted() const { return !isDead() && _steadyAimRootSeconds > 0.0f; }
    float steadyAimRootSeconds() const { return _steadyAimRootSeconds; }

    /** FOE-1: Creature trait package flags and healing-block timer. */
    void setPackTactics(bool value) { _packTactics = value; }
    bool hasPackTactics() const { return _packTactics; }
    void setPermanentHealBlock(bool value) { _permanentHealBlock = value; }
    bool permanentHealBlock() const { return _permanentHealBlock; }
    void applyHealBlock(float seconds) {
        _healBlockSeconds = std::max(_healBlockSeconds, std::max(0.0f, seconds));
    }
    bool isHealBlocked() const { return _permanentHealBlock || _healBlockSeconds > 0.0f; }
    void setHalfDamageWhenBloodied(bool value) { _halfDamageWhenBloodied = value; }
    bool halfDamageWhenBloodied() const { return _halfDamageWhenBloodied; }

    /** CRAFT-8: Finesse resolution, Bright Burn delayed fire damage, and Reactive Armour. */
    bool usesFinesseForWeapon(const Item *weapon) const;
    void applyBrightBurn(int fireDamage, float delaySeconds = 3.0f, std::shared_ptr<Object> source = nullptr);
    bool hasBrightBurn() const { return !isDead() && _brightBurnSeconds > 0.0f && _brightBurnDamage > 0; }
    float brightBurnSecondsLeft() const { return _brightBurnSeconds; }
    int brightBurnDamage() const { return _brightBurnDamage; }
    int equippedReactiveArmorBonus() const;
    bool tryTriggerReactiveArmor(const Object &attacker);
    int reactiveArmorBonus(const Object *attacker) const;
    float reactiveArmorSecondsLeft() const { return _reactiveArmorSeconds; }
    uint32_t reactiveArmorAttackerId() const { return _reactiveArmorAttackerId; }

    /** FORCE-2: Shatterpoint concentration state & Beacon of Hope helpers. */
    struct ShatterpointTarget {
        uint32_t id {0};
        sw5e::ShatterpointKind kind {sw5e::ShatterpointKind::None};
        int remainingAttacks {0};
    };
    struct ShatterpointState {
        sw5e::ShatterpointKind kind {sw5e::ShatterpointKind::None};
        uint32_t targetId {0};
        std::vector<ShatterpointTarget> targets;
        int remainingAttacks {0};
        float seconds {0.0f};
        bool lingering {false};
    };
    void setShatterpoint(sw5e::ShatterpointKind kind, uint32_t targetId, int remainingAttacks, float seconds);
    void addShatterpointTarget(uint32_t targetId, sw5e::ShatterpointKind kind, int remainingAttacks);
    void clearShatterpoint();
    const ShatterpointState &shatterpointState() const { return _shatterpoint; }
    bool hasShatterpointAdvantageOn(const Object *opponent) const;
    bool hasRevealShatterpointDebuffOn(const Creature &attacker) const;
    bool consumeShatterpointAttackOn(const Object *opponent) const;
    bool hasBeaconOfHope() const;
    void resetForce2State();

    /** FORCE-4: SW5e Force-Empowered Casting toggle mask & active cast tracking. */
    uint8_t armedEmpowerMask() const { return _armedEmpowerMask; }
    bool isEmpowerArmed(empower::Option opt) const { return (_armedEmpowerMask & empower::bit(opt)) != 0; }
    void setArmedEmpowerMask(uint8_t mask, bool broadcast = true);
    bool toggleEmpowerOption(empower::Option opt, bool bypassOwnership = false);
    void disarmEmpowerMask(uint8_t mask);
    uint32_t beginEmpowerCast(int32_t spellId, uint8_t appliedMask, uint32_t primaryTargetId);
    bool isEmpowerExtendedCast(uint32_t castSerial, int32_t spellId) const;
    void markEmpowerExtendedApplied(uint32_t castSerial);
    bool wasEmpowerExtendedApplied(uint32_t castSerial) const;
    bool tryConsumeHeightenedDisadvantage(uint32_t castSerial, int32_t spellId, uint32_t targetId) const;
    bool tryConsumeSeekingReroll(uint32_t castSerial, int32_t spellId) const;
    bool resolveSpellAttackRoll(
        const Creature &target,
        int attackBonus,
        uint32_t castSerial = 0,
        int32_t spellId = -1) const;
    void resetForce4State();

    /** FORCE-3: SW5e Guardian Auras & Guardian Guard state. */
    uint32_t guardianGuardTargetId() const { return _guardianGuardTargetId; }
    void setGuardianGuardTarget(uint32_t targetId) { _guardianGuardTargetId = targetId; }
    bool hasAuraOfConviction() const;
    int auraHatredBonus() const;
    int auraPresenceBonus() const;
    bool hasAuraOfWarding() const;
    bool hasActiveGuardianAura() const;
    int tryConsumeAuraHatredBonus() const;
    float protectionRedirectCooldown() const { return _protectionRedirectCooldown; }
    void markProtectionRedirected() const { _protectionRedirectCooldown = sw5e::kRoundSeconds; }
    int consumeConquestAuraDelta(int rawDamage) const;
    void recordSpellSaveHalved(uint32_t spellId) const;
    bool consumeSpellSaveHalved(uint32_t spellId) const;
    void clearSpellSaveHalved(uint32_t spellId) const;
    void forceGuardianAuraPulse();
    bool hasGuardianAuraMember(uint32_t id) const { return _guardianAuraMembers.count(id) > 0; }
    void setGuardianAuraMembers(std::set<uint32_t> members) { _guardianAuraMembers = std::move(members); }
    void clearGuardianAuraMembers() { _guardianAuraMembers.clear(); }
    void setGuardianAuraProjected(bool on) { _guardianAuraProjected = on; }
    bool guardianAuraProjected() const { return _guardianAuraProjected; }
    void clearGuardianAuraVisual();
    void resetForce3State();

    // Wave 2 COMBAT-1 & FORCE-1 state
    float abilityCooldownRemaining(int spellId) const;
    void startAbilityCooldown(int spellId, float seconds);
    int sunderPenalty() const { return _sunderPenalty; }
    void applySunder(float durationSec, int penalty);
    uint32_t activeTauntTarget() const { return _tauntTimer > 0.0f ? _tauntTargetId : 0u; }
    float applyTaunt(uint32_t taunterId, float durationSec, bool isBoss);
    void activateTutaminis(float durationSec, int fpBudget);
    bool isTutaminisActive() const { return _tutaminisTimer > 0.0f; }
    int absorbTutaminisDamage(int damageFlags, int incomingDamage);
    void activateDarkRegenerate(float durationSec);
    bool isDarkRegenActive() const { return _darkRegenTimer > 0.0f && !_darkRegenCheatUsed; }
    bool darkRegenCheatUsed() const { return _darkRegenCheatUsed; }
    void activateForceBlades(int bladeCount, float durationSec);
    void clearForceBlades();
    int activeForceBladeCount() const { return _forceBladesTimer > 0.0f ? _forceBladesCount : 0; }

    // Wave 3 REVIVE-1 state
    bool isReplicaDowned() const { return _replicaDowned; }
    void setReplicaDowned(bool downed) { _replicaDowned = downed; }
    void activateReviveGrace(float durationSec);
    bool isReviveGraceActive() const { return _reviveGraceTimer > 0.0f; }

    // Wave 4 ARENA-1 state

    bool isPracticeActor() const { return _practiceActor; }
    void setPracticeActor(bool on) { _practiceActor = on; }
    const CombatStats &combatStats() const { return _combatStats; }
    CombatStats &mutableCombatStats() { return _combatStats; }
    void resetCombatStats() { _combatStats = CombatStats {}; }

    /**
     * AddMultiClass: the class joins at level 0 (appended, or replacing the
     * second slot) and XP is topped up to the next level's threshold.
     * @return false if nothing changed
     */
    bool addMultiClass(ClassType classType);

    /** Shift GoodEvil by delta, kept within 0..100. */
    void adjustGoodEvil(int delta);
    void setGoodEvil(int value);
    void setGoodEvilQuiet(int value);
    int darkSideStage() const;
    int lightSideStage() const;

    /** ALIGN-1: SW5e Tier V Alignment Boon lifetime state & sync. */
    sw5e::LightTier5Boon lightTier5Boon() const { return _lightTier5Boon; }
    sw5e::DarkTier5Boon darkTier5Boon() const { return _darkTier5Boon; }
    uint16_t alignMasterySpell() const { return _alignMasterySpell; }
    void setAlignmentTier5Boons(
        sw5e::LightTier5Boon lightBoon,
        sw5e::DarkTier5Boon darkBoon,
        uint16_t masterySpell = 0);
    bool hasActiveLightTier5Boon(sw5e::LightTier5Boon boon) const;
    bool hasActiveDarkTier5Boon(sw5e::DarkTier5Boon boon) const;
    bool ensureTier5AlignmentBoonRolled();
    void syncAlignmentBoonAbilities();

    const SpeciesLook &speciesLook() const { return _speciesLook; }
    void setSpeciesLook(const SpeciesLook &look);
    void clearSpeciesLook();
    void refreshSpeciesAndDarkSideVisuals();

    /** RACE-5: SW5e playable species gameplay traits (active only when `Game::speciesTraitsEnabled()`). */
    const SpeciesTraitsSpec *activeSpeciesTraits() const;
    bool isForceInsensitiveSpecies() const;
    bool isTechImpairedSpecies() const;
    void syncSpeciesTraitsState();
    void syncSpeciesPools();
    uint8_t speciesHumanSkillMask() const { return _speciesHumanSkillMask; }
    void setSpeciesHumanSkillMask(uint8_t skillMask);
    bool leonineAgilityReady() const { return _leonineReady; }
    void consumeLeonineAgility();
    bool surpriseAttackAvailable() const;
    bool consumeSurpriseAttack() const;

    /** ORIGIN-1 / RACE-5: SW5e background & species skill proficiencies (non-stacking bitmasks over SkillType 0..7). */
    const std::string &originId() const { return _originId; }
    uint8_t originSkillMask() const { return _originSkillMask; }
    void setOrigin(const std::string &originId, uint8_t skillMask);
    void clearOrigin();
    uint8_t speciesSkillMask() const { return _speciesSkillMask; }
    void setSpeciesSkillMask(uint8_t skillMask) { _speciesSkillMask = skillMask; }
    uint8_t effectiveSkillProficiencyMask() const { return static_cast<uint8_t>(_originSkillMask | _speciesSkillMask | _destinySkillMask); }
    bool hasSkillProficiency(SkillType skill) const;

    /** PROG-2: SW5e Destiny & Destiny Points runtime state (host-authoritative). */
    bool destinyConfigured() const { return _destinyConfigured; }
    bool hasDestinyPoint() const { return _destinyConfigured && _destinyPoint; }
    bool hasDestinyEnemyPoint() const { return _destinyConfigured && _destinyEnemyPoint; }
    bool destinyFinal() const { return _destinyConfigured && _destinyFinal; }
    float destinyWindowRemaining() const { return _destinyWindowSeconds; }
    float destinyFinalCooldownRemaining() const { return _destinyFinalCooldownSeconds; }
    float destinySelfAdvantageRemaining() const { return _destinySelfAdvantageSeconds; }
    float destinyDisadvantageRemaining() const { return _destinyDisadvantageSeconds; }
    bool hasDestinySelfAdvantage() const { return !isDead() && _destinySelfAdvantageSeconds > 0.0f; }
    bool hasDestinyDisadvantage() const { return !isDead() && _destinyDisadvantageSeconds > 0.0f; }
    uint32_t destinyGuardTargetId() const { return _destinyGuardTargetId; }
    float destinyGuardSeconds() const { return _destinyGuardSeconds; }
    uint8_t destinySkillMask() const { return _destinySkillMask; }
    int destinyAllSavesBonus() const { return _destinyAllSavesBonus; }
    void setDestinyState(bool configured, bool point, bool enemyPoint, bool finalActive);
    void restoreDestinyTransientState(
        float windowSec,
        float finalCooldownSec,
        float selfAdvSec,
        uint32_t guardTargetId,
        float guardSec);
    void clearDestinyState();
    void commitDestinySpend(float windowSec, float finalCooldownSec);
    void activateDestinySelfAdvantage(float seconds);
    bool consumeDestinySelfAdvantage() const;
    void activateDestinyDisadvantage(float seconds);
    bool consumeDestinyDisadvantage() const;
    bool consumeDestinyEnemyPoint() const;
    void activateDestinyGuard(uint32_t targetId, float seconds);
    void consumeDestinyGuard();
    void addDestinySkillProficiency(uint8_t skillMask);
    void setDestinySkillMask(uint8_t mask) { _destinySkillMask = mask; }
    void setDestinyAllSavesBonus(int bonus);

    /** GetDamageDealtByType: damage of one DAMAGE_TYPE_* bit in the last damage event. */
    int lastDamageOfType(int damageTypeBit) const;
    /** Record a typed part of damage about to be applied by damage(). */
    void recordTypedDamage(int amount, int damageFlags, const std::shared_ptr<Object> &damager);
    /** GetLastKiller: the object whose damage killed this creature. */
    uint32_t lastKiller() const;

    uint32_t getAttemptedAttackTarget() const {
        auto target = _combatState.attemptedAttackTarget.resolve();
        return target ? target->id() : script::kObjectInvalid;
    }
    std::shared_ptr<Object> getAttackTarget() const {
        return _combatState.attackTarget.resolve();
    }
    uint32_t getLastHostileTarget() const {
        auto target = _lastHostileTarget.resolve();
        return target ? target->id() : script::kObjectInvalid;
    }
    uint32_t getAttemptedSpellTarget() const {
        auto target = _combatState.attemptedSpellTarget.resolve();
        return target ? target->id() : script::kObjectInvalid;
    }
    ActionType getLastAttackAction() const { return _lastAttackAction; }
    int getLastForcePower() const { return _lastForcePower; }
    bool wasLastForcePowerSuccessful() const { return _lastForcePowerSuccess; }
    int lastDamageTotal() const { return _lastDamageTotal; }
    uint32_t blockingCreature() const {
        auto blocker = _blockingCreature.resolve();
        return blocker ? blocker->id() : script::kObjectInvalid;
    }
    uint32_t foundEnemyCreature() const {
        auto enemy = _foundEnemyCreature.resolve();
        return enemy ? enemy->id() : script::kObjectInvalid;
    }
    int goodEvil() const { return _goodEvil; }

    // K2 Force forms (design note k2_merge): the active form, a spells.2da
    // row of user type 6, or 0. Saved as "CurrentForm", only while set.
    int activeForm() const { return _activeForm; }
    void setActiveForm(int form);
    void markUnderRangedFire(float durationSec = 5.0f);
    /// True when the right-hand weapon (or a double-bladed one) is a lightsaber.
    bool wieldsLightsaber() const;
    /// The lightsaber form in effect (form and lightsaber both), or 0.
    int saberFormInEffect() const;
    FeatType getLastCombatFeat() const { return _lastCombatFeat; }
    AttackResultType getLastAttackResult() const { return _lastAttackResult; }
    int modifiedAttacks() const { return _modifiedAttacks; }
    bool hasAssuredHit() const { return _assuredHit; }
    AttackBonusBreakdown getAttackBonusBreakdown(
        const Creature *target,
        const Item *weapon,
        bool offHand) const;
    /// Attack bonus from the K2 feats the K2 systems merge adds (0 without).
    int getK2FeatAttackBonus(const Creature *target, const Item *weapon, bool offHand) const;
    int getAttackBonus(bool offHand = false) const;
    bool hasEffectImmunity(
        ImmunityType immunityType,
        const Creature *creator = nullptr) const;
    /** GEARCHECK-1: the crafted immunity kinds that count (two at most), and those left dormant. */
    std::vector<ImmunityType> craftedImmunities(std::vector<ImmunityType> *dormant = nullptr) const;
    /**
     * GEARCHECK-1: whether this creature passes a boss check of this immunity.
     * Only crafted gear passes (one of the two active crafted kinds); an
     * immunity from a retail, vendor or dropped item does not. An immunity
     * from a non-item source (a Force power, a feat) does.
     */
    bool passesGearCheck(ImmunityType immunityType) const;
    /**
     * GEARCHECK-1 Void check: the Force resistance a boss check reads. As
     * getForceResistance (the best increase, less every decrease), but an
     * increase from an equipped retail, vendor or dropped item does not count;
     * crafted gear and non-item sources (a Force power, a feat) do.
     */
    int gearCheckForceResistance() const;
    /**
     * GEARCHECK-1 Element check: this creature's resistance to one damage type,
     * as damage takes it (the best matching resistance; they do not stack).
     * Unless retail is set, a resistance from an equipped retail, vendor or
     * dropped item does not count; crafted gear and non-item sources do.
     */
    int gearCheckDamageResistance(DamageType damageType, bool retail = false) const;
    /**
     * GEARCHECK-1 Resolve check: the save total a boss check reads (savingThrow
     * 1 = Fortitude, 2 = Reflex, 3 = Will). As getSavingThrow, but bonuses and
     * penalties from equipped retail, vendor or dropped items do not count.
     */
    int gearCheckSavingThrow(int savingThrow) const;
    int savingThrowTotal(int savingThrow, SavingThrowType savingThrowType, bool craftedItemsOnly) const;
    int getAbilityEffectModifier(Ability ability) const;
    int getEffectiveAbilityScore(Ability ability) const;
    int getEffectiveAbilityModifier(Ability ability) const;
    bool hasEffectiveFeat(FeatType feat) const;
    int getDefense(const Creature *attacker, int damageFlags) const;
    int getDefense() const;
    int getFortitudeSave(SavingThrowType savingThrowType = SavingThrowType::All) const;
    // savingThrow: 1 = Fortitude, 2 = Reflex, 3 = Will (nwscript SAVING_THROW_*).
    int getSavingThrow(int savingThrow, SavingThrowType savingThrowType = SavingThrowType::All) const;
    bool rollSavingThrow(
        int savingThrow,
        int difficultyClass,
        SavingThrowType savingThrowType = SavingThrowType::All,
        tactical_abilities::CcCategory ccCategory = tactical_abilities::CcCategory::None,
        bool forcedMovement = false) const;
    /// A save against a Force power (or anything) cast by `versus`, whose
    /// active form can lower it (Force Mastery).
    bool rollSavingThrowVersus(
        int savingThrow,
        int difficultyClass,
        SavingThrowType savingThrowType,
        const Creature *versus,
        tactical_abilities::CcCategory ccCategory = tactical_abilities::CcCategory::None,
        bool forcedMovement = false,
        uint32_t castSerial = 0,
        int32_t castSpellId = -1) const;
    /// RAID-3: spends a Legendary Resistance charge on a failed save against
    /// an enemy `versus`, so the save succeeds. Nothing is spent, and false is
    /// returned, with no charge left or for a missing or friendly source.
    bool spendLegendaryResistance(int savingThrow, const Creature *versus) const;
    bool rollFortitudeSave(
        int difficultyClass,
        SavingThrowType savingThrowType = SavingThrowType::All) const;
    int getPhysicalDamageBonus(const Item *weapon, bool offHand) const;
    int getMassiveCriticalDamage(const Item *weapon, bool criticalHit) const;
    int getDamageResistanceFeatBonus() const;
    void addPhysicalDamageModifiers(
        DamagePacket &damage,
        const Creature *target,
        const Item *weapon,
        bool offHand,
        int criticalMultiplier) const;
    void getMainHandDamage(int &min, int &max) const;
    void getOffhandDamage(int &min, int &max) const;

    void setAttemptedAttackTarget(uint32_t target);
    /** A cast has begun at target: GetAttemptedSpellTarget / GetSpellTarget. */
    void setAttemptedSpellTarget(const std::shared_ptr<Object> &target);
    /** A cast reached its effect point; it counts as successful until resisted. */
    void recordForcePowerUsed(SpellType spell);
    void setLastForcePowerFailed() { _lastForcePowerSuccess = false; }
    void setBlockingCreature(const std::shared_ptr<Object> &blocker) { _blockingCreature = blocker; }
    void setFoundEnemyCreature(const std::shared_ptr<Object> &enemy) { _foundEnemyCreature = enemy; }
    /** CancelCombat: end combat now and forget this creature's combat record. */
    void cancelCombat();
    void beginCombatAttack(std::shared_ptr<Object> target, FeatType feat);
    void finishCombatRound();
    void setLastAttackResult(AttackResultType result) { _lastAttackResult = result; }
    /** The weapon of the creature's latest attack (GetLastWeaponUsed); invalid when unarmed. */
    /** The combat feat mode in effect (power attack, flurry and so on), Invalid when none. */
    FeatType activeCombatFeat() const { return _combatState.combatFeat; }
    uint32_t lastWeaponUsed() const { return _lastWeaponUsed; }
    void setLastWeaponUsed(uint32_t item) { _lastWeaponUsed = item; }
    void adjustModifiedAttacks(int amount);
    bool applyAssuredHit();
    void removeAssuredHit() { _assuredHit = false; }

    // END Combat

    // Gold

    void giveGold(int amount);
    void takeGold(int amount);

    int gold() const { return _gold; }

    // END Gold

    // Scripts

    void runSpawnScript();
    void runBlockedScript(uint32_t blockingDoorId);
    void runEndRoundScript();
    void updateCombatHandover(float dt);
    void updateIdleEngage(float dt);
    void updateIdleFollow(float dt);
    bool seesLiveEnemy() const;
    void runDialogueScript(uint32_t speakerId, int32_t listenNumber);
    void runAttackedScript(uint32_t attackerId);

    /**
     * Another object changed this creature's inventory. The OnDisturbed
     * script runs on the creature's next simulation update, with the
     * disturber, the disturb type and the item as its event values.
     */
    void signalInventoryDisturbed(InventoryDisturbType type, uint32_t disturberId, uint32_t itemId);

    /**
     * A conversation ended normally. The OnEndDialogue script runs on the
     * creature's next simulation update.
     */
    void signalEndDialogue();

    /**
     * A rest completed: the creature recovers its hit points and force
     * points and its OnRested script runs.
     */
    void finishRest();
    const std::string &getOnRested() const { return _onRested; }

    /** Queued object events (disturbed, end of dialogue) not yet run. */
    size_t pendingScriptEventCount() const { return _pendingScriptEvents.size(); }

    const std::string &getOnDisturbed() const { return _onDisturbed; }
    const std::string &getOnEndDialogue() const { return _onEndDialogue; }

    bool spawnScriptFired() const { return _spawnScriptFired; }

    void setOnHeartbeat(std::string onHeartbeat) { _onHeartbeat = onHeartbeat; }
    void setOnSpawn(std::string onSpawn) { _onSpawn = onSpawn; }
    void setOnDeath(std::string onDeath) { _onDeath = onDeath; }
    void setOnNotice(std::string onNotice) { _onNotice = onNotice; }
    void setOnEndRound(std::string onEndRound) { _onEndRound = onEndRound; }
    const std::string &getOnEndRound() const { return _onEndRound; }
    void setOnSpellAt(std::string onSpellAt) { _onSpellAt = onSpellAt; }
    const std::string &getOnSpellAt() const { return _onSpellAt; }
    void setOnAttacked(std::string onAttacked) { _onAttacked = onAttacked; }
    void setOnDamaged(std::string onDamaged) { _onDamaged = onDamaged; }
    void setOnDisturbed(std::string onDisturbed) { _onDisturbed = onDisturbed; }
    void setOnEndDialogue(std::string onEndDialogue) { _onEndDialogue = onEndDialogue; }
    void setOnRested(std::string onRested) { _onRested = std::move(onRested); }
    void setOnBlocked(std::string onBlocked) { _onBlocked = onBlocked; }
    void setOnDialogue(std::string onDialogue) { _onDialogue = onDialogue; }
    const std::string &getOnDialogue() const { return _onDialogue; }

    // END Scripts

    // IAnimationEventListener

    void onEventSignalled(const std::string &name) override;

    // END IAnimationEventListener

    // Listeners

    bool isListening() { return _isListening; }
    void setIsListening(bool value) { _isListening = value; }

    // END Listeners

    /**
     * heads.2da row shown now: the DuplicateHeadAppearance override, else
     * the appearance's normalhead, else -1.
     */
    int headRow() const;

    /** DuplicateHeadAppearance: show this heads.2da row. Rebuilds the model. */
    void setHeadOverride(int headRow);

    /**
     * Co-op: the body model letter (a = 0) and texture variation a stand-in
     * shows, as the host built them; -1 for both returns to the body armour's.
     * Presentation only. Rebuilds the model.
     */
    void setReplicaBodyLook(int bodyVariation, int textureVariation);
    int replicaBodyVariation() const { return _replicaBodyVariation; }
    int replicaTextureVariation() const { return _replicaTextureVariation; }

protected:
    bool canExecuteActions() const override;

private:
    friend class ModuleSnapshotBuilder;
    friend class TestGameModule;
    std::optional<int> _headOverride; /**< DuplicateHeadAppearance; runtime only */
    int _replicaBodyVariation {-1};    /**< co-op stand-in look; runtime only */
    int _replicaTextureVariation {-1}; /**< co-op stand-in look; runtime only */
    bool _alignmentVisualsEnabled {false};
    SpeciesLook _speciesLook;
    std::string _originId;
    uint8_t _originSkillMask {0};
    uint8_t _speciesSkillMask {0};
    uint8_t _destinySkillMask {0};
    int _destinyAllSavesBonus {0};
    int _craftedSetSaveBonus {0};
    int _craftedSetDefenseBonus {0};
    int _craftedSetRegenBonus {0};
    uint8_t _craftedSet2pcId {0};
    uint8_t _craftedSet4pcId {0};
    bool _destinyConfigured {false};
    bool _destinyPoint {false};
    mutable bool _destinyEnemyPoint {false};
    bool _destinyFinal {false};
    float _destinyWindowSeconds {0.0f};
    float _destinyFinalCooldownSeconds {0.0f};
    mutable float _destinySelfAdvantageSeconds {0.0f};
    mutable float _destinyDisadvantageSeconds {0.0f};
    uint32_t _destinyGuardTargetId {0};
    float _destinyGuardSeconds {0.0f};
    sw5e::LightTier5Boon _lightTier5Boon {sw5e::LightTier5Boon::None};
    sw5e::DarkTier5Boon _darkTier5Boon {sw5e::DarkTier5Boon::None};
    uint16_t _alignMasterySpell {0};
    std::vector<std::pair<scene::MeshSceneNode *, graphics::Texture *>> _originalMeshTextures;
    std::vector<std::shared_ptr<graphics::Texture>> _speciesVisualTextures;
    // Serializable
    RacialType _race {RacialType::Unknown};
    Subrace _subrace {Subrace::None};
    uint32_t _appearance {0};
    uint32_t _appearanceBeforeDisguise {0};
    bool _disguised {false};
    Gender _gender {Gender::Male};
    uint16_t _portraitId {0};
    bool _isPC {false};
    int32_t _assignedPuppet {-1};
    bool _puppet {false};
    bool _cameo {false};
    Faction _faction {Faction::Invalid};
    std::optional<Faction> _factionBeforeModifier;
    int _furyDamageBonus {0};
    bool _disarmable {false};
    bool _noPermDeath {false};
    bool _notReorienting {false};
    uint8_t _bodyVariation {0};
    std::optional<CreaturePresentation> _presentation;
    uint8_t _textureVar {0};
    bool _partyInteract {false};
    int32_t _walkRate {0};
    uint8_t _naturalAC {0};
    int16_t _forcePoints {0};
    int16_t _currentForce {0};
    int _temporaryForce {0};
    int _temporaryHitPoints {0};
    int16_t _maxForcePoints {0};
    // The last cast's spell and the force point cost recorded when it began
    // (not saved: after a load the cost is worked out again).
    std::optional<std::pair<SpellType, int>> _recordedSpellCost;
    // GetDamageDealtByType: amounts per DAMAGE_TYPE_* bit of the last damage
    // event (one damager, one tick).
    std::array<int, 15> _lastDamageByType {};
    uint64_t _lastDamageEventTick {0};
    uint32_t _lastDamageEventDamager {0};
    bool _lastDamageEventOpen {false};
    RuntimeObjectRef<Object> _lastKiller;
    int16_t _refBonus {0};
    int16_t _willBonus {0};
    int16_t _fortBonus {0};
    uint8_t _goodEvil {0};
    int32_t _activeForm {0};
    float _formAuraPhase {0.0f};
    bool _formAuraActive {false};
    float _recentRangedHitTimer {0.0f};
    float _enemyFormAiTimer {0.0f};
    float _challengeRating {0};
    uint32_t _xp {0};

    std::string _onNotice;
    std::string _onSpellAt;
    std::string _onAttacked;
    std::string _onDamaged;
    std::string _onDisturbed;
    std::string _onEndRound;
    std::string _onEndDialogue;
    std::string _onRested;
    std::string _onDialogue;
    std::string _onSpawn;
    std::string _onDeath;
    std::string _onBlocked;

    struct PendingScriptEvent {
        enum class Kind {
            Disturbed,
            EndDialogue
        };
        Kind kind {Kind::Disturbed};
        InventoryDisturbType disturbType {InventoryDisturbType::Added};
        uint32_t disturberId {0};
        uint32_t itemId {0};
    };

    // Object events raised outside the creature's own update (inventory
    // changes, conversation ends) wait here so their scripts run in the
    // simulation tick, in the order they were raised.
    std::deque<PendingScriptEvent> _pendingScriptEvents;

    void runPendingScriptEvents();
    void runDisturbedScript(InventoryDisturbType type, uint32_t disturberId, uint32_t itemId);
    void runEndDialogueScript();
    void runRestedScript();

    // Retail CreatnScrptFird. The creation script belongs to the creature, not
    // to any one area attachment: it fires at most once per creature and the
    // flag travels with the creature through saves.
    bool _spawnScriptFired {false};

    // Door currently obstructing this creature, and the door the blocked event
    // was last reported for. Object ids rather than pointers, so a door that is
    // destroyed while remembered simply resolves to no object.
    uint32_t _blockingDoorId {script::kObjectInvalid};
    uint32_t _blockedEventDoorId {script::kObjectInvalid};

    resource::LocString _firstName;
    resource::LocString _lastName;

    uint16_t _soundSetId {0xFFFF};
    uint8_t _bodyBagId {0xFF};
    uint8_t _perceptionId {0xFF};

    CreatureAttributes _attributes;
    std::map<int, std::shared_ptr<Item>> _equipment;
    // END Serializable

    ModelType _modelType {ModelType::Creature};
    std::shared_ptr<graphics::Texture> _portrait;

    // Current path that the creature is following, its velocity and position at
    // the previous frame.
    std::optional<Path> _path;
    // Destination the current path was planned for. A path planned for an
    // earlier destination is stale and must be replanned.
    glm::vec3 _pathDestination {0.0f};
    // Door-barrier revision the path was planned against.
    uint32_t _pathBarrierRevision {0};
    // Consecutive failed path requests toward the same destination.
    static constexpr int kMaxPathRequestFailures = 30;
    int _pathRequestFailures {0};
    glm::vec3 _pathRequestDestination {0.0f};
    glm::vec3 _pathVelocity {0.0f};
    glm::vec3 _previousPosition {0.0f};
    // When steering makes no progress, the creature side-steps along the
    // walkmesh (_stuckForce) for a moment and then replans. The side is
    // chosen from the walkmesh and nearby creatures, never at random.
    glm::vec3 _stuckForce {0.0f};
    float _sideStepTime {0.0f};
    int _sideStepCount {0};
    bool _replanPending {false};
    bool _steeringStarted {false};
    // K2 give-up rule. A bump is a steering tick that made no progress
    // because something blocked the step. The walk gives up on the sixth
    // bump, or on bumping the same creature again when it has not moved.
    // The count restarts when the destination moves 0.1 m or more.
    static constexpr int kMaxBumps = 5;
    int _bumpCount {0};
    uint32_t _lastBumpCreature {script::kObjectInvalid};
    glm::vec3 _lastBumpCreaturePosition {0.0f};
    glm::vec3 _bumpDestination {0.0f};
    bool _bumpGiveUp {false};
    uint32_t _stepBlockCreature {script::kObjectInvalid};
    bool _stepBlockStatic {false};
    bool _passLeft {false};
    // Give-up rule: the shortest remaining route this navigation has had,
    // and how long it has gone without shortening it.
    float _navBestDistance {FLT_MAX};
    float _navNoProgressTime {0.0f};

    // Ground one loop of the walk/run clip covers at normal playback
    // (appearance.2da walkdist/rundist); playback is scaled to the actual speed.
    float _walkSpeed {0.0f};
    float _runSpeed {0.0f};
    std::string _appearanceMoveRate;
    mutable float _resolvedWalkSpeed {0.0f};
    mutable float _resolvedRunSpeed {0.0f};
    mutable int _resolvedForRate {-1};
    mutable int _resolvedForAppearance {-1};
    void resolveMovementSpeeds() const;
    float _creaturePersonalSpace {0.6f};
    CreatureSize _size {CreatureSize::Invalid};
    MovementType _movementType {MovementType::None};
    bool _talking {false};

    ItemAttributes _itemAttributes;

    bool _movementRestricted {false};
    CombatState _combatState;
    RuntimeObjectRef<Object> _lastHostileTarget;
    ActionType _lastAttackAction {ActionType::QueueEmpty};
    FeatType _lastCombatFeat {FeatType::Invalid};
    int _lastForcePower {-1};
    bool _lastForcePowerSuccess {false};
    int _lastDamageTotal {0};
    RuntimeObjectRef<Object> _blockingCreature;
    RuntimeObjectRef<Object> _foundEnemyCreature;
    uint32_t _lastWeaponUsed {script::kObjectInvalid};
    AttackResultType _lastAttackResult {AttackResultType::Invalid};
    int _modifiedAttacks {0};
    bool _assuredHit {false};
    bool _immortal {false};
    bool _coopPartyCharacter {false};
    std::shared_ptr<resource::SoundSet> _soundSet;
    BodyBag _bodyBag;
    // Body decay (design note p1_game "Body decay and body bags").
    std::optional<float> _decayTimer;
    bool _decayed {false};
    Perception _perception;
    uint8_t _visibilityCounterBits {0};
    bool _trueSeeingUltravisionQuirk {false};
    NPCAIStyle _aiStyle {NPCAIStyle::DefaultAttack};

    uint32_t _footstepType {0};
    int _walkmeshMaterial {-1};
    int _gold {0}; /**< aka credits */
    std::string _envmap;
    bool _isListening {false};

    std::shared_ptr<audio::AudioSource> _audioSourceVoice;
    std::shared_ptr<audio::AudioSource> _audioSourceFootstep;
    bool _lightsabersPowered {false};
    bool _lightsaberIdlePowerDownPending {false};
    Timer _lightsaberIdlePowerDownTimer;
    std::optional<bool> _lightsaberPowerOverride;
    bool _saberStowedRight {false};
    bool _saberStowedLeft {false};
    float _saberHipOffsetX {0.0f};
    float _saberClashCooldown {0.0f};
    float _saberScorchCooldown {0.0f};
    std::array<glm::vec3, 2> _prevSaberTip {};
    std::array<bool, 2> _hasPrevSaberTip {false, false};

    uint32_t _encounterId {script::kObjectInvalid};
    bool _encounterNotified {false};
    bool _combatHandoverPending {false};
    bool _cancelCombatPending {false};
    std::vector<std::weak_ptr<Action>> _cancelledActions;
    bool _autoCombat {false};
    uint32_t _brainHolds {0};
    // Smarter companions: the brain moved this creature last round (C13).
    bool _brainRepositioned {false};
    tactical::TacticalAIProfile _tacticalAIProfile {tactical::TacticalAIProfile::Default};
    float _mmoDamageMultiplier {1.0f};
    int _mmoAttackBonus {0};
    int _mmoDefenseBonus {0};
    // Spent from the const save rolls (rollSavingThrowVersus).
    mutable int _legendaryResistLeft {0};
    mutable int _legendaryResistUsed {0};
    tactical::TacticalCombatState _tacticalState;
    float _autoCombatIdle {0.0f};
    // Cancel Combat's hold, see isCombatHeld.
    bool _combatHeld {false};
    // Co-op: how long a client's character has stood with nothing queued.
    float _engageIdle {0.0f};
    bool _followingLeader {false}; /**< arrived on a FollowLeader and nothing else ordered since */
    float _followCheck {0.0f};
    // Stealth Mode and the stealth field visual it wears while on.
    bool _stealthMode {false};
    std::optional<bool> _replicaLevelUp; // co-op client: the host's level-up state, when it sent one
    std::shared_ptr<VisualEffectPresenter::Request> _stealthVisual;
    uint32_t _stealthVisualGeneration {0};
    void updateStealth();

    bool _destroyable {true};
    bool _raiseable {true};
    bool _selectableWhenDead {false};

    // Animation

    bool _animDirty {true};
    bool _animFireForget {false};
    bool _talkLayerOn {false};
    float _silentTalkSpeed {1.0f};
    std::shared_ptr<graphics::LipAnimation> _talkLayerLip;
    std::shared_ptr<graphics::LipAnimation> _lipAnimation;

    struct KnockdownState {
        KnockdownPhase phase {KnockdownPhase::None};
        float phaseTime {0.0f};
        std::string fallAnim;
        std::string downAnim; /**< empty: hold the fall's last frame */
        std::string getUpAnim;
        float fallLength {0.0f};
        float getUpLength {0.0f};
        bool clipStarted {false}; /**< this phase's clip is on the model */
    } _knockdown;

    hitphysics::KnockbackState _knockback;

    bool isKnockdownHeld() const;
    void updateKnockdown(float dt);
    void setKnockdownPhase(KnockdownPhase phase);
    void updateFormAuraVisual(float dt);
    void clearFormAuraVisual();
    void updateGuardianAuraVisual(float dt);
    void updateEnemyFormAI(float dt);
    void updateTacticalAbilityTimers(float dt);
    void updateConcentrationState();
    void updateForceBlades(float dt);

    std::unordered_map<int, float> _abilityCooldowns;
    std::vector<sw5e::EdgeGrant> _edgeGrants;
    mutable std::vector<sw5e::RegisteredRollHook> _rollHooks;
    mutable int _nextRollHookId {1};
    struct ConcentrationSlot {
        int32_t spellId {-1};
        std::vector<uint32_t> targetIds;
        bool observedActiveEffect {false};
        bool lingering {false};
        bool refocusedAvailable {false};
    } _concentration;
    struct ActiveEmpowerCast {
        uint32_t serial {0};
        int32_t spellId {-1};
        uint8_t appliedMask {0};
        uint32_t primaryTargetId {0};
        bool heightenedConsumed {false};
        bool seekingConsumed {false};
        bool extendedApplied {false};
    };
    uint8_t _armedEmpowerMask {0};
    uint32_t _nextEmpowerCastSerial {1};
    mutable std::vector<ActiveEmpowerCast> _activeEmpowerCasts;
    mutable float _reactionCooldown {0.0f};
    mutable float _luckLockoutSeconds {0.0f};
    bool _inspiringLeaderReceivedSinceRest {false};
    float _critKillBonusAttackCooldown {0.0f};
    mutable int _forcedNextD20 {0};
    sw5e::StyleMarkKind _styleMarkKind {sw5e::StyleMarkKind::None};
    uint32_t _styleMarkTargetId {0};
    float _styleMarkSeconds {0.0f};
    mutable uint32_t _duelistFeintTargetId {0};
    mutable float _duelistFeintSeconds {0.0f};
    mutable float _duelistRerollCooldown {0.0f};
    float _gwmRepeatCooldown {0.0f};
    mutable float _foeSlayerCooldown {0.0f};
    mutable float _nextIncomingAttackAdvantageSeconds {0.0f};
    mutable float _nextAttackDisadvantageSeconds {0.0f};
    mutable float _steadyAimAdvSeconds {0.0f};
    float _steadyAimRootSeconds {0.0f};
    float _recentMoveBlockSeconds {0.0f};
    bool _packTactics {false};
    bool _permanentHealBlock {false};
    float _healBlockSeconds {0.0f};
    float _brightBurnSeconds {0.0f};
    int _brightBurnDamage {0};
    RuntimeObjectRef<Object> _brightBurnSource;
    uint32_t _reactiveArmorAttackerId {0};
    int _reactiveArmorBonus {0};
    float _reactiveArmorSeconds {0.0f};
    bool _halfDamageWhenBloodied {false};
    mutable ShatterpointState _shatterpoint;
    uint32_t _guardianGuardTargetId {0};
    float _guardianAuraTimer {0.0f};
    bool _guardianAuraProjected {false};
    float _guardianAuraPhase {0.0f};
    bool _guardianAuraVisualActive {false};
    std::set<uint32_t> _guardianAuraMembers;
    mutable float _hatredAuraCooldown {0.0f};
    mutable float _protectionRedirectCooldown {0.0f};
    mutable float _conquestAuraCooldown {0.0f};
    mutable int _conquestAuraMaxDmgThisRound {0};
    mutable uint32_t _lastSpellSaveHalvedId {std::numeric_limits<uint32_t>::max()};
    mutable uint64_t _lastSpellSaveHalvedTick {0};
    float _shockedSeconds {0.0f};           // COND-1
    mutable bool _attackRoundForfeit {false}; // COND-1: a Shocked instant ability spent the next attack round
    int _exhaustionLevel {0};               // COND-1: SW5e Exhaustion 0..6
    float _shortRestSeconds {0.0f};
    mutable bool _commanderAttackForfeit {false}; // COMBAT-3: Commander's Strike next-attack forfeit
    int _armedManeuverSpellId {0};                // COMBAT-3: armed hit-rider maneuver
    float _armedManeuverSeconds {0.0f};
    int _reactionManeuverSpellId {0};             // COMBAT-3: readied Riposte / Return Fire / Parry (persists until triggered)
    mutable uint32_t _distractedById {0};         // COMBAT-3: Distracting Blow mark
    mutable float _distractedSeconds {0.0f};
    int _lastLandedManeuverSpellId {0};           // COMBAT-3: recent landed hit-rider maneuver for step_bundle primer bridge
    uint32_t _lastLandedManeuverTargetId {0};
    float _lastLandedManeuverTtl {0.0f};
    float _shortRestScan {0.0f};
    bool _shortRestQuiet {false};
    int _shortRests {0};
    int _longRests {0};
    mutable std::vector<sw5e::ChargePool> _chargePools;
    int _sunderPenalty {0};
    float _sunderTimer {0.0f};
    uint32_t _tauntTargetId {0};
    float _tauntTimer {0.0f};
    int _bossTauntCount {0};
    float _bossTauntWindowTimer {0.0f};
    std::array<int, 4> _ccRecentCount {};   // COND-1, per tactical_abilities::CcCategory
    std::array<float, 4> _ccWindowTimer {};
    float _tutaminisTimer {0.0f};
    int _tutaminisFpBudget {0};
    float _darkRegenTimer {0.0f};
    bool _darkRegenCheatUsed {false};
    float _forceBladesTimer {0.0f};
    float _forceBladesStrikeTimer {0.0f};
    float _forceBladesPhase {0.0f};
    int _forceBladesCount {0};
    std::vector<std::shared_ptr<scene::ModelSceneNode>> _forceBladeNodes;
    bool _replicaDowned {false};
    float _reviveGraceTimer {0.0f};
    std::string _preDeathName;
    bool _practiceActor {false};
    CombatStats _combatStats;
    KoltoDispenserZone _koltoDispenser;
    uint32_t _targetLockTargetId {0};
    float _targetLockSeconds {0.0f};
    uint8_t _speciesHumanSkillMask {0};
    bool _cheatDeathUsedThisLongRest {false};
    bool _leonineGranted {false};
    bool _leonineReady {false};
    bool _leoninePosInit {false};
    float _leonineStillSeconds {0.0f};
    glm::vec3 _leonineLastPos {0.0f};
    mutable bool _surpriseAttackUsedThisCombat {false};
    uint32_t _forceBondPartnerId {0};
    int _forceBondTier {0};
    mutable float _forceBondRerollCooldown {0.0f};
    mutable uint32_t _lastAttackedTargetId {0};
    mutable float _lastAttackedTargetTimer {0.0f};
    bool _forceBondSharingActive {false};

    // END Animation

    // Scripts

    // END Scripts

    void loadTransformFromGIT(const resource::generated::GIT_Creature_List &git);

    void onEffectsCleared() override;
    void updateModel();

    // Refresh appearance-derived state (model type, size, speeds, footstep, envmap,
    // portrait) for the current _appearance, without building a scene node.
    void loadAppearanceProperties();

    // Recompute the disguise appearance override from equipped items: switch to a
    // disguise item's appearance when one is equipped, and restore the original
    // appearance when none remains. Updates _appearance only; callers rebuild the model.
    void updateDisguise();
    void updateEquipmentPresentation();
    void updateCombat(float dt);

    void runDeathScript();
    void awardKillExperience();
    void runDamagedScript();

    ModelType parseModelType(const std::string &s) const;

    // Appearance

    std::shared_ptr<scene::ModelSceneNode> buildModel();
    void finalizeModel(scene::ModelSceneNode &body);
    void applySpeciesAndDarkSideTextures();

    std::string getBodyModelName() const;
    std::string getBodyTextureName() const;
    std::string getHeadModelName() const;

    bool _sceneHideWeapons {false};
    bool _sceneHideHeadItem {false};
    std::string getMaskModelName() const;
    std::string getWeaponModelName(int slot) const;

    // END Appearance

    // Animation

    bool doPlayAnimation(bool fireForget, const std::function<void()> &callback);

    std::string getAnimationName(AnimationType anim) const override;
    std::string getAnimationName(CombatAnimation anim, CreatureWieldType wield, int variant) const;
    std::string getActiveAnimationName() const override;

    std::string getDeadAnimation() const;
    std::string getDieAnimation() const;
    std::string getHeadTalkAnimation() const;
    std::string getPauseAnimation() const;
    std::string getRunAnimation() const;
    std::string getTalkNormalAnimation() const;
    std::string getWalkAnimation() const;

    /**
     * @return creatureAnim if model type is creature, elseAnim otherwise
     */
    inline std::string getFirstIfCreatureModel(std::string creatureAnim, std::string elseAnim) const;

    bool getWeaponInfo(WeaponType &type, WeaponWield &wield) const;
    int getWeaponWieldNumber(WeaponWield wield) const;
    int getRelativeWeaponSize(const Item &weapon) const;
    int getTwoWeaponAttackPenalty(
        const Item *weapon,
        bool offHand,
        int *smallOffhandBonus = nullptr) const;
    int getDuelingBonus() const;
    void getWeaponDamage(const Item *weapon, int &min, int &max) const;

    // END Animation

    // Blueprint
    void deserializeAll(
        const resource::Gff &gff,
        const SerializedIdentityContext &identityContext);
    void deserializeName(const resource::Gff &gff);
    void deserializeSoundSet(const resource::Gff &gff);
    void deserializeBodyBag(const resource::Gff &gff);
    void deserializeAttributes(const resource::Gff &gff);
    void deserializeClass(const resource::Gff &gff);
    void deserializePerception(const resource::Gff &gff);
    void deserializeOwnedItemsAndEquipment(
        const resource::Gff &gff,
        const SerializedIdentityContext &identityContext);
    void appendEquippedItemEffects(
        std::deque<EffectInstance> &effects,
        int slot,
        const std::shared_ptr<Item> &item) const;
    std::deque<EffectInstance> effectsWithoutEquippedSource(
        const Item *source) const;
    std::deque<EffectInstance> rebuildEquippedItemEffects(
        const std::map<int, std::shared_ptr<Item>> &equipment) const;
    int derivePermanentMaxHitPoints() const;
    int deriveMaxForcePoints() const;
    void restoreSerializedVitality();
    void updateDeathFromCurrentHitPoints();
    // END Blueprint
};

/** Whether the object is an ambient cameo creature (see Creature::isCameo). */
inline bool isCameoObject(const Object &object) {
    return object.type() == ObjectType::Creature && static_cast<const Creature &>(object).isCameo();
}

} // namespace game

} // namespace reone
