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

#include "reone/game/action/castspellatobject.h"
#include "reone/audio/mixer.h"
#include "reone/game/coopsession.h"
#include "reone/game/d20/empower.h"
#include "reone/game/d20/forms.h"
#include "reone/game/d20/spells.h"
#include "reone/game/d20/sw5erules.h"
#include "reone/game/d20/tacticalabilities.h"
#include "reone/game/di/services.h"
#include "reone/game/floatingtext.h"
#include "reone/game/game.h"
#include "reone/game/hitvisuals.h"
#include "reone/game/party.h"
#include "reone/game/object/area.h"
#include "reone/game/object/creature.h"
#include "reone/game/object/module.h"
#include "reone/game/reputes.h"

#include <algorithm>
#include <limits>

namespace reone {

namespace game {

CastSpellAtObjectAction::CastSpellAtObjectAction(
    Game &game,
    ServicesView &services,
    std::shared_ptr<Spell> spell,
    std::shared_ptr<Object> target,
    std::optional<std::shared_ptr<Item>> item,
    bool cheat) :
    Action(game, services, ActionType::CastSpellAtObject),
    _spell(std::move(spell)),
    _target(std::move(target)),
    _item(std::move(item)),
    _schedule(_spell->conjTime, _spell->castTime),
    _cheat(cheat) {
    requireRuntimeObject(_target);
    if (_item) {
        requireRuntimeObject(*_item);
    }
}

CastSpellAtObjectAction::~CastSpellAtObjectAction() {
    hitvisuals::endCastHand(_castHand);
}

// The impact script runs as the caster: OBJECT_SELF is the caster and
// GetSpellTargetObject() is the target (k_inc_force, k_sup_grenade).
static void runScript(
    Game &game,
    const Spell &spell,
    const Object &caster,
    const Object &target,
    uint32_t castItem = script::kObjectInvalid,
    uint32_t castSerial = 0) {
    if (spell.impactScript.empty()) {
        return;
    }

    auto location = std::make_shared<Location>(target.position(), target.getFacing());
    std::vector<script::Argument> args = {
        {script::ArgKind::Caller, script::Variable::ofObject(caster.id())},
        {script::ArgKind::SpellTargetObject, script::Variable::ofObject(target.id())},
        {script::ArgKind::SpellId, script::Variable::ofInt(static_cast<int>(spell.type))},
        {script::ArgKind::SpellLocation, script::Variable::ofLocation(std::move(location))},
    };
    // GetSpellCastItem: the item whose Activate Item property cast the spell.
    if (castItem != script::kObjectInvalid) {
        args.push_back({script::ArgKind::SpellCastItem, script::Variable::ofObject(castItem)});
    }
    if (castSerial != 0) {
        args.push_back({script::ArgKind::SpellCastSerial, script::Variable::ofInt(static_cast<int>(castSerial))});
    }
    game.scriptRunner().run(spell.impactScript, args, ScriptRunPolicy::Mechanics);
}

static bool isTwinnedCandidateLive(
    Game &game,
    const Area &area,
    const Creature &caster,
    const Creature &cand) {
    const auto &reputes = game.services().game.reputes;
    return &cand != &caster &&
           cand.isRuntimeLive() &&
           !area.isObjectPendingDestruction(cand) &&
           !cand.plotFlag() &&
           !reputes.phasesConflict(caster.id(), cand.id());
}

/** BOND-1 Phase 2 Tier 7: self-only Force powers cast by one bond-mate also apply to the partner within bond distance. */
static void mirrorForceBondSelfPower(
    Game &game,
    Creature &caster,
    const Spell &spell,
    const Object &target,
    uint32_t castItem,
    uint32_t castSerial) {
    static thread_local bool sMirroringForceBond = false;
    if (sMirroringForceBond) {
        return;
    }
    if (target.id() != caster.id() ||
        castItem != script::kObjectInvalid ||
        spell.userType != 1 ||
        spell.hostile ||
        (spell.rangeLetter != 'P' && spell.range > 0.0f) ||
        tactical_abilities::isCustomAbility(static_cast<int>(spell.type))) {
        return;
    }
    auto partner = caster.activeForceBondPartner(7);
    if (!partner) {
        return;
    }
    struct MirrorGuard {
        bool &flag;
        explicit MirrorGuard(bool &f) : flag(f) { flag = true; }
        ~MirrorGuard() { flag = false; }
    } guard(sMirroringForceBond);
    runScript(game, spell, *partner, *partner, script::kObjectInvalid, castSerial);
    game.floatingText().addMessage(*partner, "FORCE-BOND!");
    if (auto *coop = game.coop(); coop && coop->isHost()) {
        coop->hostSendCombatLog(
            &caster,
            partner.get(),
            "Combat: " + caster.name() + " shares " + spell.name + " with " + partner->name() + " via Force-Bond!");
    }
}

static std::shared_ptr<Object> findTwinnedSecondTarget(
    Game &game,
    Creature &caster,
    const Spell &spell,
    const Object &primaryTarget,
    float maxRange) {
    auto module = game.module();
    auto area = module ? module->area() : nullptr;
    if (!area) {
        return nullptr;
    }
    const auto &reputes = game.services().game.reputes;
    const int sid = static_cast<int>(spell.type);
    std::shared_ptr<Creature> best;
    float bestDist = std::numeric_limits<float>::infinity();
    for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
        auto cand = std::dynamic_pointer_cast<Creature>(obj);
        if (!cand || cand.get() == &primaryTarget || !isTwinnedCandidateLive(game, *area, caster, *cand)) {
            continue;
        }
        if ((spell.exclusion & 0x01u) != 0 && cand->racialType() != RacialType::Droid) {
            continue;
        }
        if (((spell.exclusion & 0x02u) != 0 || sid == tactical_abilities::kShareLife) &&
            cand->racialType() == RacialType::Droid) {
            continue;
        }
        if (spell.hostile) {
            if (cand->isDead()) {
                continue;
            }
            if (reputes.isPvpGuest(caster.id()) && reputes.isPvpGuest(cand->id())) {
                if (!reputes.canPvpEngage(caster, *cand, /*allowBreakSourceGrace=*/true)) {
                    continue;
                }
            } else if (reputes.isGarrisonFriendly(caster, *cand) || !reputes.getIsEnemy(caster, *cand)) {
                continue;
            }
        } else {
            if (reputes.getIsEnemy(caster, *cand)) {
                continue;
            }
            const bool allowDowned = (sid == tactical_abilities::kRescue);
            if (cand->isDead() && !allowDowned) {
                continue;
            }
            if (game.coop()) {
                if (!tactical_abilities::isCoopAllyOf(game, caster, *cand)) {
                    continue;
                }
            } else if (cand->faction() != Faction::Player && !game.party().isMember(*cand) &&
                       cand->faction() != caster.faction()) {
                continue;
            }
        }
        const float dist = caster.getDistanceTo(*cand);
        if (maxRange > 0.0f && dist > maxRange) {
            continue;
        }
        if (area->closedDoorOnLineOfSight(caster, *cand) != nullptr) {
            continue;
        }
        if (dist < bestDist || (dist == bestDist && (!best || cand->id() < best->id()))) {
            bestDist = dist;
            best = std::move(cand);
        }
    }
    return best;
}

static void refundUnusedRuntimeDynamicExtended(Creature &caster, const Spell &spell, uint8_t appliedMask, uint32_t castSerial) {
    if ((appliedMask & empower::bit(empower::Option::Extended)) == 0 ||
        empower::extendedEligibility(spell) != empower::ExtendedEligibility::RuntimeDynamic ||
        castSerial == 0 ||
        caster.wasEmpowerExtendedApplied(castSerial)) {
        return;
    }
    const uint8_t withoutExt = static_cast<uint8_t>(appliedMask & ~empower::bit(empower::Option::Extended));
    const int fpRefund = std::max(0, caster.forcePowerCostForMask(spell, appliedMask) - caster.forcePowerCostForMask(spell, withoutExt));
    if (fpRefund > 0) {
        caster.setCurrentForcePoints(std::min(caster.maxForcePoints(), caster.currentForce() + fpRefund));
        const int hpRefund = (caster.getForceBodyLevel() >= 0 ? fpRefund : 0) + (caster.hasBodyFuel() ? fpRefund : 0);
        if (hpRefund > 0 && !caster.isDead()) {
            caster.setCurrentHitPoints(std::min(caster.maxHitPoints(), caster.currentHitPoints() + hpRefund));
        }
    }
    constexpr uint8_t kCombinableBits = empower::bit(empower::Option::Refocused) | empower::bit(empower::Option::Seeking);
    if ((caster.armedEmpowerMask() & ~kCombinableBits) == 0) {
        caster.setArmedEmpowerMask(static_cast<uint8_t>(caster.armedEmpowerMask() | empower::bit(empower::Option::Extended)), true);
    }
}

void CastSpellAtObjectAction::execute(std::shared_ptr<Action> self, Object &actor, float dt) {
    // A placeable (a trap console, a turret) casts in full on its first update, whatever the
    // distance: it neither approaches, conjures nor waits for a cast time.
    if (actor.type() != ObjectType::Creature) {
        if (!_target->isDead()) {
            runScript(_game, *_spell, actor, *_target, _item ? _item.value()->id() : script::kObjectInvalid);
        }
        releaseConsumedItem();
        complete();
        return;
    }
    Creature &caster = cast<Creature>(actor);

    // A K2 Force form (the K2 systems merge): using it makes it the active
    // form at once, with no cost and no cast; using the active form again
    // drops it (design note k2_merge, "Force forms").
    if (_spell->userType == forms::kFormUserType && forms::isForm(static_cast<int>(_spell->type))) {
        int form = static_cast<int>(_spell->type);
        if (caster.attributes().hasSpell(_spell->type) && !caster.isDead() && !caster.isDebilitated()) {
            caster.setActiveForm(caster.activeForm() == form ? forms::kNoForm : form);
        }
        complete();
        return;
    }

    // FORCE-4: Consular Force-Empowered Casting Action Bar toggle rows (userType 7).
    if (_spell->userType == empower::kEmpowerUserType) {
        if (auto opt = empower::optionForSpell(static_cast<int>(_spell->type))) {
            if (caster.attributes().hasFeat(empower::featForOption(*opt)) &&
                !caster.isDead() && !caster.isDebilitated()) {
                caster.toggleEmpowerOption(*opt);
            }
        }
        complete();
        return;
    }

    const int spellId = static_cast<int>(_spell->type);
    const bool isSpecies = tactical_abilities::isSpeciesAbility(spellId);
    const bool isGadget = tactical_abilities::isGadgetSpell(spellId);
    if (isSpecies && !_game.speciesTraitsEnabled()) {
        finish(caster);
        return;
    }
    if (isGadget && !_cheat && caster.isTechImpairedSpecies()) {
        _game.floatingText().addMessage(caster, "Tech-Impaired");
        finish(caster);
        return;
    }
    if (!_cheat && caster.isForceInsensitiveSpecies() &&
        (tactical_abilities::isForcePowerSpell(_game, static_cast<uint32_t>(spellId)) ||
         tactical_abilities::isAlignmentBoonAbility(spellId) ||
         spellId == tactical_abilities::kDestinyChannelForce)) {
        _game.floatingText().addMessage(caster, "Force-Insensitive");
        finish(caster);
        return;
    }
    if (tactical_abilities::isCustomAbility(spellId) &&
        (!tactical_abilities::isNormalSpeedCustomAbility(spellId) || _instant)) {
        if ((isGadget || isSpecies) && (caster.isDead() || caster.isDebilitated())) {
            finish(caster);
            return;
        }
        if (!_empowerPrepared) {
            _empowerPrepared = true;
            const float baseRange = tactical_abilities::customAbilityCastRange(spellId, _spell->range);
            const bool selfAutoSelectsAlly =
                spellId == tactical_abilities::kRescue ||
                spellId == tactical_abilities::kShareLife ||
                spellId == tactical_abilities::kAlignLayOnHands;
            const bool targetingSelf = _target && _target.get() == &caster && !selfAutoSelectsAlly;
            _candidateEmpowerMask = (!isGadget && !isSpecies && paysForcePoints())
                                        ? empower::filterQualifyingMask(
                                              caster.armedEmpowerMask(),
                                              *_spell,
                                              baseRange,
                                              /*alreadyInstant=*/true,
                                              targetingSelf)
                                        : 0u;
            _effectiveRange = (_candidateEmpowerMask & empower::bit(empower::Option::Distant)) != 0
                                  ? empower::distantRange(*_spell, baseRange)
                                  : baseRange;
        }
        if (!_inRange) {
            float range = _effectiveRange;
            if (!_instant && range > 0.0f && _target && _target.get() != &caster &&
                caster.getDistanceTo(*_target) > range) {
                if (caster.navigationFailed()) {
                    finish(caster);
                    return;
                }
                caster.navigateTo(_target->position(), true, range, dt);
                return;
            }
            _inRange = true;
            caster.setMovementType(Creature::MovementType::None);
        }
        if (_target) {
            caster.face(*_target);
        }
        tactical_abilities::EmpowerCastContext empowerCtx;
        empowerCtx.appliedMask = _candidateEmpowerMask;
        empowerCtx.effectiveRange = _effectiveRange;
        empowerCtx.castItem = _item ? _item->get() : nullptr;
        if (tactical_abilities::executeCustomAbility(_game, caster, _target, *_spell, _cheat, &empowerCtx).ok) {
            if (tactical_abilities::isForce2Spell(spellId) ||
                spellId == tactical_abilities::kGadgetWireTow ||
                spellId == tactical_abilities::kGadgetOverload) {
                caster.recordForcePowerUsed(_spell->type);
            }
            if (!tactical_abilities::isDestinyAbility(spellId)) {
                caster.onInstantAbilityUsed(); // COND-1: a Shocked caster loses its next attack round
            }
        }
        finish(caster);
        return;
    }

    if (spellId == tactical_abilities::kSecondWind && _target.get() != &caster) {
        if (auto casterPtr = _game.getObjectById(caster.id())) {
            _target = casterPtr;
        }
    }

    if ((spellId != tactical_abilities::kSecondWind) && _target->isDead()) {
        finish(caster);
        return;
    }

    if (!_affordabilityChecked) {
        _affordabilityChecked = true;
        if (tactical_abilities::isCustomAbility(spellId)) {
            if (caster.isDead() || caster.isDebilitated()) {
                finish(caster);
                return;
            }
            if (caster.abilityCooldownRemaining(spellId) > 0.0f) {
                _game.floatingText().addMessage(caster, "Cooldown active");
                finish(caster);
                return;
            }
            if (spellId == tactical_abilities::kSecondWind && !_cheat) {
                if (caster.attributes().getClassLevel(ClassType::Scout) < sw5e::kCombat6SecondWindMinLevel) {
                    finish(caster);
                    return;
                }
                const auto *pool = caster.chargePool(sw5e::kSecondWindPoolId);
                if (!pool || pool->current < 1) {
                    _game.floatingText().addMessage(caster, "Requires Short Rest");
                    finish(caster);
                    return;
                }
            }
        }
        _candidateEmpowerMask = paysForcePoints()
                                    ? empower::filterQualifyingMask(
                                          caster.armedEmpowerMask(),
                                          *_spell,
                                          _spell->range,
                                          _instant,
                                          _target.get() == &caster)
                                    : 0u;
        _effectiveRange = (_candidateEmpowerMask & empower::bit(empower::Option::Distant)) != 0
                              ? empower::distantRange(*_spell, _spell->range)
                              : _spell->range;
        uint8_t affordCheckMask = _candidateEmpowerMask;
        if ((_candidateEmpowerMask & empower::bit(empower::Option::Twinned)) != 0) {
            const bool inRangeNow = _instant || _effectiveRange <= 0.0f || _target.get() == &caster ||
                                    caster.getDistanceTo(*_target) <= _effectiveRange;
            if (inRangeNow) {
                if (!findTwinnedSecondTarget(_game, caster, *_spell, *_target, _effectiveRange)) {
                    _candidateEmpowerMask &= ~empower::bit(empower::Option::Twinned);
                    affordCheckMask = _candidateEmpowerMask;
                }
            } else {
                // Target is still out of range: don't pre-refuse the cast solely for Twinned surcharge before closing.
                affordCheckMask &= ~empower::bit(empower::Option::Twinned);
            }
        }
        if (paysForcePoints() && !caster.canAffordForcePowerForMask(*_spell, affordCheckMask)) {
            _game.floatingText().addMessage(caster, "Not enough Force points");
            finish(caster);
            return;
        }
    }

    // Close to the spell's range (spells.2da range via ranges.2da, or doubled by Distant)
    // before the cast starts. Personal spells, spells on oneself and instant casts need no approach.
    if (!_inRange) {
        float range = _effectiveRange;
        if (!_instant && range > 0.0f && _target.get() != &caster && caster.getDistanceTo(*_target) > range) {
            if (caster.navigationFailed()) {
                finish(caster);
                return;
            }
            caster.navigateTo(_target->position(), true, range, dt);
            return;
        }
        _inRange = true;
        caster.setMovementType(Creature::MovementType::None);
    }
    if (!_forcePaid) {
        uint8_t finalMask = _candidateEmpowerMask;
        _twinnedTarget.reset();
        if ((finalMask & empower::bit(empower::Option::Twinned)) != 0) {
            _twinnedTarget = findTwinnedSecondTarget(_game, caster, *_spell, *_target, _effectiveRange);
            if (!_twinnedTarget) {
                finalMask &= ~empower::bit(empower::Option::Twinned);
            }
        }
        if (paysForcePoints() && !caster.canAffordForcePowerForMask(*_spell, finalMask)) {
            _game.floatingText().addMessage(caster, "Not enough Force points");
            finish(caster);
            return;
        }
        _forcePaid = true;
        _appliedEmpowerMask = finalMask;
        // The cost is recorded before it is paid, as the charge stands; an
        // item or cheat cast records it too.
        caster.recordSpellForcePointCostForMask(*_spell, _appliedEmpowerMask);
        if (paysForcePoints()) {
            caster.spendForcePointsForMask(*_spell, _appliedEmpowerMask);
        }
        if (_appliedEmpowerMask != 0) {
            caster.disarmEmpowerMask(_appliedEmpowerMask);
            _castSerial = caster.beginEmpowerCast(spellId, _appliedEmpowerMask, _target->id());
        }
    }
    caster.face(*_target);
    if (!_targetRecorded) {
        caster.setAttemptedSpellTarget(_target);
        _targetRecorded = true;
    }

    // FORCE-4 Quickened: casts immediately without using the caster's combat round.
    if ((_appliedEmpowerMask & empower::bit(empower::Option::Quickened)) != 0) {
        if (_spell->castSound) {
            _services.audio.mixer.play(
                _spell->castSound,
                audio::AudioType::Sound,
                /*gain=*/1.0f,
                /*loop=*/false,
                caster.position());
        }
        caster.recordForcePowerUsed(_spell->type);
        if (auto module = _game.module(); module && module->area()) {
            module->area()->exciteCombat(caster, 2);
            if (auto target = dyn_cast<Creature>(_target)) {
                module->area()->exciteCombat(*target, 1);
            }
        }
        runScript(_game, *_spell, _impactCaller ? *_impactCaller : static_cast<const Object &>(caster), *_target,
                  _item ? _item.value()->id() : script::kObjectInvalid, _castSerial);
        mirrorForceBondSelfPower(
            _game,
            caster,
            *_spell,
            *_target,
            _item ? _item.value()->id() : script::kObjectInvalid,
            _castSerial);
        if (paysForcePoints()) {
            refundUnusedRuntimeDynamicExtended(caster, *_spell, _appliedEmpowerMask, _castSerial);
        }
        if (_item) {
            if (auto module = _game.module()) {
                module->runOnActivateItem(*_item.value(), caster, *_target);
            }
        }
        _game.floatingText().addMessage(caster, "QUICKENED!");
        caster.onInstantAbilityUsed();
        releaseConsumedItem();
        finish(caster);
        return;
    }

    const CombatRound &round = _game.combat().addAction(self, actor);
    SpellSchedule::State state = _schedule.update(round, *self, dt);
    if (_grenade) {
        _grenade->update(state, *_target, dt);
    }

    // Gameplay updates
    switch (state) {
    case SpellSchedule::Conjure: {
        lock();

        bool lastItem = false;
        if (!_cheat && _item && _item.value()->activateSpellCost()) {
            bool removed = caster.removeItem(_item.value(), lastItem);
            if (!removed) {
                // A party member uses an item from the shared party
                // inventory, which the player character holds (K1 has one
                // party inventory): a companion the player controls, a
                // co-op client's companion or stand-in, a C13 companion.
                auto owner = _game.party().sharedItemHolder(caster);
                if (owner && _item.value()->owner() == owner->id()) {
                    removed = owner->removeItem(_item.value(), lastItem);
                }
            }
            if (!removed) {
                // Ran out of items since this action was enqueued. This may happen
                // in case of shared inventory (not implemented yet).
                //
                // Cheats ignore all requirements and do not remove the item.
                finish(caster);
                return;
            }
            if (lastItem) {
                _consumedItem = _item.value();
            }
        }

        caster.setMovementType(Creature::MovementType::None);
        caster.setMovementRestricted(true);

        scene::AnimationProperties animProp =
            scene::AnimationProperties::fromFlags(scene::AnimationFlags::blend);

        // A grenade is thrown, an item used, a Force power cast in the
        // pose of its spells.2da conjanim/castanim, held through the cast
        // time (design note v14_programmed_effects, section 9).
        CastAnimations anims = castActionAnimations(_spell->conjAnim, _spell->castAnim,
                                                    _item.has_value(), _spell->projModel != nullptr,
                                                    _spell->itemTargeting != 0);
        if (_spell->projModel) {
            _grenade = Grenade();
            _grenade->fire(caster, *_spell->projModel, /*swingTime=*/0.8f, /*throwTime=*/0.5f);
            caster.playAnimation(anims.conjure);
        } else {
            caster.playAnimation(anims.conjure, animProp);
            _castLoop = anims.cast;
        }
        return;
    }
    case SpellSchedule::Cast: {
        // The cast-hand visual (spells.2da casthandvisual) for the cast.
        if (!_castHand) {
            _castHand = hitvisuals::beginCastHand(_game, _services, static_cast<int>(_spell->type), caster);
        }
        if (!_castLoop.empty()) {
            caster.playAnimation(_castLoop, scene::AnimationProperties::fromFlags(scene::AnimationFlags::loopBlend));
        }
        if (_spell->castSound) {
            _services.audio.mixer.play(
                _spell->castSound,
                audio::AudioType::Sound,
                /*gain=*/1.0f,
                /*loop=*/false,
                caster.position());
        }
        return;
    }
    case SpellSchedule::Effect: {
        hitvisuals::endCastHand(_castHand);
        releaseCastPose(caster);
        if (tactical_abilities::isCustomAbility(spellId)) {
            tactical_abilities::EmpowerCastContext effectCtx;
            effectCtx.castItem = _item ? _item->get() : nullptr;
            tactical_abilities::executeCustomAbility(_game, caster, _target, *_spell, _cheat, &effectCtx);
            releaseConsumedItem();
            break;
        }
        caster.recordForcePowerUsed(_spell->type);
        // A cast excites the caster (excitedduration.2da row 2) and the
        // target (row 1): battle music, see Area::exciteCombat.
        if (auto module = _game.module(); module && module->area()) {
            module->area()->exciteCombat(caster, 2);
            if (auto target = dyn_cast<Creature>(_target)) {
                module->area()->exciteCombat(*target, 1);
            }
        }
        runScript(_game, *_spell, _impactCaller ? *_impactCaller : static_cast<const Object &>(caster), *_target,
                  _item ? _item.value()->id() : script::kObjectInvalid, _castSerial);
        mirrorForceBondSelfPower(
            _game,
            caster,
            *_spell,
            *_target,
            _item ? _item.value()->id() : script::kObjectInvalid,
            _castSerial);
        auto effectModule = _game.module();
        auto effectArea = effectModule ? effectModule->area() : nullptr;
        auto twinnedCreature = std::dynamic_pointer_cast<Creature>(_twinnedTarget);
        if ((_appliedEmpowerMask & empower::bit(empower::Option::Twinned)) != 0 &&
            effectArea && twinnedCreature && !twinnedCreature->isDead() &&
            isTwinnedCandidateLive(_game, *effectArea, caster, *twinnedCreature)) {
            effectArea->exciteCombat(*twinnedCreature, 1);
            runScript(_game, *_spell, _impactCaller ? *_impactCaller : static_cast<const Object &>(caster), *_twinnedTarget,
                      _item ? _item.value()->id() : script::kObjectInvalid, _castSerial);
            _game.floatingText().addMessage(*_twinnedTarget, "TWINNED!");
            if (auto *coop = _game.coop(); coop && coop->isHost() && coop->freeMode()) {
                coop->hostSendCombatLog(&caster, _twinnedTarget.get(),
                                        caster.name() + " twins " + _spell->name + " onto " + _twinnedTarget->name());
            }
        }
        if (paysForcePoints()) {
            refundUnusedRuntimeDynamicExtended(caster, *_spell, _appliedEmpowerMask, _castSerial);
        }
        // Using an item's Activate Item property is an item activation: the
        // module hears of it once the spell has taken effect.
        if (_item) {
            if (auto module = _game.module()) {
                module->runOnActivateItem(*_item.value(), caster, *_target);
            }
        }
        releaseConsumedItem();
        break;
    }
    case SpellSchedule::Finish: {
        finish(caster);
        return;
    }
    default:
        break;
    }
}

void CastSpellAtObjectAction::cancel(std::shared_ptr<Action> self, Object &actor) {
    // A cancelled cast (e.g. its combat round was pruned) must release the
    // movement restriction it took at Conjure, like finishing does.
    if (auto *caster = dyn_cast<Creature>(&actor)) {
        finish(*caster);
        return;
    }
    complete();
}

void CastSpellAtObjectAction::releaseCastPose(Creature &caster) {
    if (!_castLoop.empty()) {
        _castLoop.clear();
        caster.resumeStateDrivenAnimation();
    }
}

void CastSpellAtObjectAction::finish(Creature &caster) {
    hitvisuals::endCastHand(_castHand);
    releaseCastPose(caster);
    releaseConsumedItem();
    caster.setMovementRestricted(false);
    complete();
}

void CastSpellAtObjectAction::releaseConsumedItem() {
    if (_consumedItem) {
        auto item = std::move(_consumedItem);
        _consumedItem.reset();
        _game.destroyRuntimeObjectGraph(item);
    }
}

} // namespace game

} // namespace reone
