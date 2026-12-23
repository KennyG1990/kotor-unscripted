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

#include "reone/game/proceduralbody.h"

#include <algorithm>
#include <array>
#include <cctype>
#include <cmath>
#include <unordered_set>

#include <boost/json.hpp>
#include <glm/gtc/constants.hpp>
#include <glm/gtx/norm.hpp>
#include <glm/trigonometric.hpp>

#include "reone/game/game.h"
#include "reone/game/object/area.h"
#include "reone/game/object/creature.h"
#include "reone/game/object/module.h"
#include "reone/graphics/animation.h"
#include "reone/scene/node/model.h"
#include "reone/scene/node/modelnode.h"
#include "reone/scene/types.h"
#include "reone/script/types.h"

namespace reone {

namespace game {

namespace {

constexpr float kNearbyMoverRadiusM = 10.0f;
constexpr float kNearbyHysteresisM = 0.5f;
constexpr float kNearbyFovHalfDeg = 105.0f;
constexpr float kCombatGazeRadiusM = 20.0f;
constexpr float kWarpResetDistanceM = 2.5f;
constexpr float kMaxTurnSnapDeg = 120.0f;

bool isFiniteVec3(const glm::vec3 &v) {
    return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z);
}

float sanitize(float v) {
    return std::isfinite(v) ? v : 0.0f;
}

float expAlpha(float dt, float tau) {
    if (dt <= 0.0f) {
        return 0.0f;
    }
    if (tau <= 1e-5f) {
        return 1.0f;
    }
    return std::clamp(1.0f - std::exp(-dt / tau), 0.0f, 1.0f);
}

float wrapAnglePi(float a) {
    const float twoPi = glm::two_pi<float>();
    float r = std::fmod(a + glm::pi<float>(), twoPi);
    if (r < 0.0f) {
        r += twoPi;
    }
    return r - glm::pi<float>();
}

float deterministicPhase(uint32_t id) {
    uint32_t x = id * 2654435761u;
    x ^= x >> 16;
    const float frac = static_cast<float>(x & 0xFFFFu) / 65536.0f;
    return frac * glm::two_pi<float>();
}

const char *gazeSourceName(ProceduralGazeSource src) {
    switch (src) {
    case ProceduralGazeSource::Combat:
        return "combat";
    case ProceduralGazeSource::Conversation:
        return "conversation";
    case ProceduralGazeSource::NearbyMover:
        return "nearby";
    case ProceduralGazeSource::None:
    default:
        return "none";
    }
}

glm::vec3 creatureEyePosition(const Creature &creature) {
    if (auto node = creature.sceneNode(); node && node->type() == scene::SceneNodeType::Model) {
        auto *bodyModel = static_cast<scene::ModelSceneNode *>(node.get());
        if (auto *headAtt = bodyModel->getAttachment("headhook"); headAtt && headAtt->type() == scene::SceneNodeType::Model) {
            auto *headModel = static_cast<scene::ModelSceneNode *>(headAtt);
            if (auto *hg = scene::findProceduralBone(*headModel, "head_g")) {
                return hg->origin();
            }
            return headModel->origin() + glm::vec3(0.0f, 0.0f, 0.12f);
        }
        if (auto *hg = scene::findProceduralBone(*bodyModel, "head_g")) {
            return hg->origin();
        }
    }
    return creature.position() + glm::vec3(0.0f, 0.0f, 1.55f);
}

glm::vec3 targetFocusPoint(const Object &obj) {
    if (obj.type() == ObjectType::Creature) {
        return creatureEyePosition(static_cast<const Creature &>(obj));
    }
    return obj.getSelectablePosition();
}

} // namespace

bool isProceduralSuppressedAnimation(const std::string &animName) {
    if (animName.empty()) {
        return false;
    }
    std::string lower;
    lower.reserve(animName.size());
    for (unsigned char c : animName) {
        lower.push_back(static_cast<char>(std::tolower(c)));
    }
    static constexpr std::array<const char *, 19> kSuppressedTokens {{
        "cut", "stunt", "dead", "kd", "knock", "sleep", "sit",
        "kneel", "choke", "whirl", "stun", "horror", "freeze",
        "meditate", "lay", "fall", "die", "prone", "getup"}};
    for (const char *tok : kSuppressedTokens) {
        if (lower.find(tok) != std::string::npos) {
            return true;
        }
    }
    return false;
}

bool isProceduralSuppressedModel(const scene::ModelSceneNode &model) {
    for (const auto &ch : model.animationChannels()) {
        if (ch.finished && (ch.properties.flags & scene::AnimationFlags::layer) && ch.weight <= 0.0f) {
            continue;
        }
        if (ch.anim && isProceduralSuppressedAnimation(ch.anim->name())) {
            return true;
        }
    }
    return false;
}

ProceduralGazeChoice selectProceduralGazeTarget(
    uint32_t selfId,
    const glm::vec3 &selfPosition,
    float selfFacingRad,
    const std::optional<ProceduralGazeCandidate> &combatTarget,
    const std::optional<ProceduralGazeCandidate> &conversationPartner,
    const std::vector<ProceduralGazeCandidate> &nearbyActors,
    uint32_t &trackedNearbyId) {
    ProceduralGazeChoice out;
    if (!isFiniteVec3(selfPosition)) {
        trackedNearbyId = 0;
        return out;
    }
    const float combatRangeSq = kCombatGazeRadiusM * kCombatGazeRadiusM;
    if (combatTarget && combatTarget->id != selfId &&
        isFiniteVec3(combatTarget->position) && isFiniteVec3(combatTarget->eyePosition)) {
        const glm::vec2 d(combatTarget->position.x - selfPosition.x, combatTarget->position.y - selfPosition.y);
        if (glm::length2(d) <= combatRangeSq) {
            out.hasTarget = true;
            out.source = ProceduralGazeSource::Combat;
            out.targetId = combatTarget->id;
            out.targetPoint = combatTarget->eyePosition;
            return out;
        }
    }
    if (conversationPartner && conversationPartner->id != selfId &&
        isFiniteVec3(conversationPartner->position) && isFiniteVec3(conversationPartner->eyePosition)) {
        out.hasTarget = true;
        out.source = ProceduralGazeSource::Conversation;
        out.targetId = conversationPartner->id;
        out.targetPoint = conversationPartner->eyePosition;
        return out;
    }

    const float facing = sanitize(selfFacingRad);
    const glm::vec2 fwd(-std::sin(facing), std::cos(facing));
    const glm::vec2 rgt(std::cos(facing), std::sin(facing));
    const float nearbyRangeSq = kNearbyMoverRadiusM * kNearbyMoverRadiusM;
    float bestScore = kNearbyMoverRadiusM + 1.0f;
    const ProceduralGazeCandidate *bestSample = nullptr;

    for (const auto &sample : nearbyActors) {
        if (!sample.moving || sample.id == selfId ||
            !isFiniteVec3(sample.position) || !isFiniteVec3(sample.eyePosition)) {
            continue;
        }
        const glm::vec2 d2v(sample.position.x - selfPosition.x, sample.position.y - selfPosition.y);
        const float dist2 = glm::length2(d2v);
        if (dist2 > nearbyRangeSq || dist2 < 1e-4f) {
            continue;
        }
        const float localRight = glm::dot(d2v, rgt);
        const float localFwd = glm::dot(d2v, fwd);
        const float rawYawDeg = glm::degrees(std::atan2(-localRight, localFwd));
        if (std::abs(rawYawDeg) > kNearbyFovHalfDeg) {
            continue;
        }
        const float dist = std::sqrt(dist2);
        const float score = (sample.id == trackedNearbyId) ? std::max(0.0f, dist - kNearbyHysteresisM) : dist;
        if (score < bestScore) {
            bestScore = score;
            bestSample = &sample;
        }
    }
    if (bestSample) {
        trackedNearbyId = bestSample->id;
        out.hasTarget = true;
        out.source = ProceduralGazeSource::NearbyMover;
        out.targetId = bestSample->id;
        out.targetPoint = bestSample->eyePosition;
    } else {
        trackedNearbyId = 0;
    }
    return out;
}

scene::ProceduralBodyPose stepProceduralBodyKinematics(
    ProceduralBodyTrackState &state,
    const ProceduralKinematicInput &rawInput) {
    ProceduralKinematicInput input = rawInput;
    if (!std::isfinite(input.dt)) {
        input.dt = 0.0f;
    }
    const float dt = std::clamp(input.dt, 0.0f, 0.1f);
    if (!isFiniteVec3(input.position)) {
        input.position = glm::vec3(0.0f);
    }
    if (!isFiniteVec3(input.eyePosition)) {
        input.eyePosition = input.position + glm::vec3(0.0f, 0.0f, 1.55f);
    }
    if (!isFiniteVec3(input.gazeTargetPoint)) {
        input.hasGazeTarget = false;
        input.gazeTargetPoint = glm::vec3(0.0f);
    }
    const float facing = sanitize(input.facingRad);

    if (!state.initialized) {
        state.initialized = true;
        state.prevPosition = input.position;
        state.prevFacingRad = facing;
        state.breathPhase = deterministicPhase(input.creatureId);
        state.weight = input.suppressed ? 0.0f : 1.0f;
    }

    const glm::vec2 planarDelta(input.position.x - state.prevPosition.x, input.position.y - state.prevPosition.y);
    const bool warped = glm::length(planarDelta) > kWarpResetDistanceM;
    if (warped) {
        state.smoothedForwardSpeed = 0.0f;
        state.smoothedBankDeg = 0.0f;
        state.springPitchDeg = 0.0f;
        state.springPitchVel = 0.0f;
        state.prevPosition = input.position;
        state.prevFacingRad = facing;
    }

    const float targetWeight = input.suppressed ? 0.0f : 1.0f;
    const float tauWeight = input.suppressed ? 0.10f : 0.20f;
    state.weight += (targetWeight - state.weight) * expAlpha(dt, tauWeight);
    if (input.suppressed && state.weight < 1e-3f) {
        state.weight = 0.0f;
    }
    state.weight = std::clamp(state.weight, 0.0f, 1.0f);

    const glm::vec2 forward2D(-std::sin(facing), std::cos(facing));
    const glm::vec2 right2D(std::cos(facing), std::sin(facing));

    // 1. Split-weight gaze (30% torso_g, 70% head_g).
    float desiredYawDeg = 0.0f;
    float desiredPitchDeg = 0.0f;
    ProceduralGazeSource effectiveSource = ProceduralGazeSource::None;
    uint32_t effectiveTargetId = 0;

    if (input.hasGazeTarget && !input.suppressed) {
        const glm::vec3 d = input.gazeTargetPoint - input.eyePosition;
        const float localRight = d.x * right2D.x + d.y * right2D.y;
        const float localFwd = d.x * forward2D.x + d.y * forward2D.y;
        const float horizDist = std::hypot(localRight, localFwd);
        if (horizDist > 1e-3f || std::abs(d.z) > 1e-3f) {
            const float rawYawDeg = glm::degrees(std::atan2(-localRight, localFwd));
            const float rawPitchDeg = glm::degrees(std::atan2(d.z, horizDist));
            const bool outOfNearbyFov =
                (input.gazeSource == ProceduralGazeSource::NearbyMover) &&
                (std::abs(rawYawDeg) > kNearbyFovHalfDeg);
            if (!outOfNearbyFov) {
                desiredYawDeg = std::clamp(rawYawDeg, -scene::kProceduralMaxGazeYawDeg, scene::kProceduralMaxGazeYawDeg);
                desiredPitchDeg = std::clamp(rawPitchDeg, -scene::kProceduralMaxGazePitchDeg, scene::kProceduralMaxGazePitchDeg);
                effectiveSource = input.gazeSource;
                effectiveTargetId = input.gazeTargetId;
            }
        }
    }

    const float targetTorsoYawDeg = scene::kProceduralTorsoGazeShare * desiredYawDeg;
    const float targetTorsoPitchDeg = scene::kProceduralTorsoGazeShare * desiredPitchDeg;
    const float targetHeadYawDeg = scene::kProceduralHeadGazeShare * desiredYawDeg;
    const float targetHeadPitchDeg = scene::kProceduralHeadGazeShare * desiredPitchDeg;

    const float headAlpha = expAlpha(dt, 0.12f);
    const float torsoAlpha = expAlpha(dt, 0.20f);
    state.smoothedHeadYawDeg += (targetHeadYawDeg - state.smoothedHeadYawDeg) * headAlpha;
    state.smoothedHeadPitchDeg += (targetHeadPitchDeg - state.smoothedHeadPitchDeg) * headAlpha;
    state.smoothedTorsoYawDeg += (targetTorsoYawDeg - state.smoothedTorsoYawDeg) * torsoAlpha;
    state.smoothedTorsoPitchDeg += (targetTorsoPitchDeg - state.smoothedTorsoPitchDeg) * torsoAlpha;

    // 2. Angular-velocity banking (<= 8 deg) + spring-damped start/stop pitch (<= 6 deg).
    float targetBankDeg = 0.0f;
    float speedScale = 0.0f;
    float springTargetDeg = 0.0f;

    if (!warped && dt > 1e-4f && !input.suppressed) {
        const glm::vec2 planarVel = planarDelta / dt;
        const float rawForwardSpeed = std::clamp(glm::dot(planarVel, forward2D), -2.0f, 8.0f);
        const float prevSmoothedSpeed = state.smoothedForwardSpeed;
        state.smoothedForwardSpeed += (rawForwardSpeed - state.smoothedForwardSpeed) * expAlpha(dt, 0.08f);
        speedScale = std::clamp(state.smoothedForwardSpeed / 3.5f, 0.0f, 1.0f);

        const float dFacingRad = wrapAnglePi(facing - state.prevFacingRad);
        const float dFacingDeg = glm::degrees(dFacingRad);
        const float omegaDegSec = (std::abs(dFacingDeg) > kMaxTurnSnapDeg) ? 0.0f : (dFacingDeg / dt);
        targetBankDeg = std::clamp(
            -omegaDegSec * 0.065f * speedScale,
            -scene::kProceduralMaxBankRollDeg,
            scene::kProceduralMaxBankRollDeg);

        const float accel = std::clamp((state.smoothedForwardSpeed - prevSmoothedSpeed) / dt, -18.0f, 18.0f);
        const float steadyLeanDeg = -1.8f * speedScale;
        springTargetDeg = std::clamp(
            steadyLeanDeg - accel * 0.55f,
            -scene::kProceduralMaxAccelPitchDeg,
            scene::kProceduralMaxAccelPitchDeg);
    } else if (input.suppressed) {
        state.smoothedForwardSpeed += (0.0f - state.smoothedForwardSpeed) * expAlpha(dt, 0.10f);
        targetBankDeg = 0.0f;
        springTargetDeg = 0.0f;
    }

    state.smoothedBankDeg += (targetBankDeg - state.smoothedBankDeg) * expAlpha(dt, 0.11f);
    state.smoothedBankDeg = std::clamp(
        state.smoothedBankDeg,
        -scene::kProceduralMaxBankRollDeg,
        scene::kProceduralMaxBankRollDeg);

    if (dt > 0.0f) {
        constexpr float kOmegaN = 10.5f;
        constexpr float kZeta = 0.72f;
        constexpr float kMaxSubstep = 0.025f;
        const int steps = std::max(1, static_cast<int>(std::ceil(dt / kMaxSubstep)));
        const float subDt = dt / static_cast<float>(steps);
        for (int s = 0; s < steps; ++s) {
            const float acc = kOmegaN * kOmegaN * (springTargetDeg - state.springPitchDeg) -
                              2.0f * kZeta * kOmegaN * state.springPitchVel;
            state.springPitchVel += acc * subDt;
            state.springPitchDeg += state.springPitchVel * subDt;
        }
        state.springPitchDeg = std::clamp(
            state.springPitchDeg,
            -scene::kProceduralMaxAccelPitchDeg,
            scene::kProceduralMaxAccelPitchDeg);
    }

    // 3. Combat / idle stance breathing cadence.
    const float breathHz = (input.inCombat || speedScale > 0.5f) ? 0.48f : 0.28f;
    if (dt > 0.0f) {
        state.breathPhase = std::fmod(state.breathPhase + glm::two_pi<float>() * breathHz * dt, glm::two_pi<float>());
        if (state.breathPhase < 0.0f) {
            state.breathPhase += glm::two_pi<float>();
        }
    }
    const float breathAmpPitch = input.suppressed ? 0.0f : (input.inCombat ? 1.25f : 0.75f);
    const float breathAmpRoll = input.suppressed ? 0.0f : (input.inCombat ? 0.70f : 0.40f);
    const float breathPitchDeg = breathAmpPitch * std::sin(state.breathPhase);
    const float breathRollDeg = breathAmpRoll * std::sin(0.5f * state.breathPhase);

    state.prevPosition = input.position;
    state.prevFacingRad = facing;
    state.lastGazeSource = effectiveSource;
    state.lastGazeTargetId = effectiveTargetId;
    state.lastSuppressed = input.suppressed;
    state.lastBankRollDeg = state.smoothedBankDeg;
    state.lastImpulsePitchDeg = state.springPitchDeg;
    state.lastBreathPitchDeg = breathPitchDeg;

    scene::ProceduralBodyPose pose;
    pose.torsoYawRad = glm::radians(state.smoothedTorsoYawDeg);
    pose.torsoPitchRad = glm::radians(state.smoothedTorsoPitchDeg + state.springPitchDeg + breathPitchDeg);
    pose.torsoRollRad = glm::radians(state.smoothedBankDeg + breathRollDeg);
    pose.headYawRad = glm::radians(state.smoothedHeadYawDeg);
    pose.headPitchRad = glm::radians(state.smoothedHeadPitchDeg - 0.35f * breathPitchDeg);
    pose.headRollRad = glm::radians(-0.35f * state.smoothedBankDeg);
    pose.weight = state.weight;
    return scene::clampProceduralBodyPose(pose);
}

void ProceduralBodyController::reset() {
    _states.clear();
    _nearbyScratch.clear();
    _seenScratch.clear();
}

void ProceduralBodyController::update(Game &game, float dt) {
    auto module = game.module();
    auto area = module ? module->area() : nullptr;
    if (!area) {
        reset();
        _lastArea = nullptr;
        return;
    }
    if (area.get() != _lastArea) {
        reset();
        _lastArea = area.get();
    }

    const auto &creatures = area->getObjectsByType(ObjectType::Creature);
    if (!_enabled) {
        for (const auto &obj : creatures) {
            if (!obj) {
                continue;
            }
            if (auto node = obj->sceneNode(); node && node->type() == scene::SceneNodeType::Model) {
                static_cast<scene::ModelSceneNode *>(node.get())->clearProceduralBodyPose();
            }
        }
        return;
    }

    const bool globalCutscene = game.isCutsceneActive();
    Conversation::PresentationReport convReport;
    if (game.isConversationActive() && !globalCutscene) {
        convReport = game.conversationPresentationReport();
    }

    _nearbyScratch.clear();
    _seenScratch.clear();
    _nearbyScratch.reserve(creatures.size());
    _seenScratch.reserve(creatures.size());

    for (const auto &obj : creatures) {
        if (!obj || !obj->visible() || obj->isDead()) {
            continue;
        }
        const auto &cr = static_cast<const Creature &>(*obj);
        if (cr.isTemporarilyDead() || cr.isReplicaDowned() || cr.isCameo()) {
            continue;
        }
        bool moving = cr.movementType() != Creature::MovementType::None;
        if (!moving) {
            auto st = _states.find(cr.id());
            if (st != _states.end() && st->second.smoothedForwardSpeed > 0.25f) {
                moving = true;
            }
        }
        _nearbyScratch.push_back(ProceduralGazeCandidate {
            cr.id(),
            cr.position(),
            creatureEyePosition(cr),
            moving});
    }

    for (const auto &obj : creatures) {
        if (!obj) {
            continue;
        }
        auto &cr = static_cast<Creature &>(*obj);
        auto node = cr.sceneNode();
        if (!node || node->type() != scene::SceneNodeType::Model) {
            continue;
        }
        auto *bodyModel = static_cast<scene::ModelSceneNode *>(node.get());
        if (scene::findProceduralBone(*bodyModel, "torso_g") == nullptr) {
            continue;
        }

        _seenScratch.push_back(cr.id());
        ProceduralBodyTrackState &state = _states[cr.id()];

        ProceduralKinematicInput input;
        input.creatureId = cr.id();
        input.position = cr.position();
        input.eyePosition = creatureEyePosition(cr);
        input.facingRad = cr.getFacing();
        input.dt = dt;
        input.inCombat = cr.isInCombat();

        const bool animSuppressed = isProceduralSuppressedModel(*bodyModel);
        input.suppressed =
            globalCutscene ||
            cr.isStuntMode() ||
            cr.isDead() ||
            cr.isTemporarilyDead() ||
            cr.isReplicaDowned() ||
            cr.isKnockedDown() ||
            cr.knockbackRemaining() > 0.0f ||
            cr.isHeldInPose() ||
            cr.isChoked() ||
            cr.isDebilitated() ||
            animSuppressed;

        if (!input.suppressed) {
            std::optional<ProceduralGazeCandidate> combatCandidate;
            std::shared_ptr<Object> combatTarget = cr.getAttackTarget();
            if (!combatTarget) {
                const uint32_t attId = cr.getAttemptedAttackTarget();
                if (attId != script::kObjectInvalid) {
                    combatTarget = game.getObjectById(attId);
                }
            }
            if (!combatTarget) {
                const uint32_t spellId = cr.getAttemptedSpellTarget();
                if (spellId != script::kObjectInvalid) {
                    combatTarget = game.getObjectById(spellId);
                }
            }
            if (combatTarget && combatTarget->id() != cr.id() && !combatTarget->isDead()) {
                combatCandidate = ProceduralGazeCandidate {
                    combatTarget->id(),
                    combatTarget->position(),
                    targetFocusPoint(*combatTarget),
                    true};
            }

            std::optional<ProceduralGazeCandidate> convCandidate;
            if (convReport.speaker && convReport.listener) {
                const Object *partner = nullptr;
                if (cr.id() == convReport.listener->id() && convReport.speaker->id() != cr.id()) {
                    partner = convReport.speaker.get();
                } else if (cr.id() == convReport.speaker->id() && convReport.listener->id() != cr.id()) {
                    partner = convReport.listener.get();
                }
                if (partner) {
                    convCandidate = ProceduralGazeCandidate {
                        partner->id(),
                        partner->position(),
                        targetFocusPoint(*partner),
                        false};
                }
            }

            const ProceduralGazeChoice choice = selectProceduralGazeTarget(
                cr.id(),
                cr.position(),
                input.facingRad,
                combatCandidate,
                convCandidate,
                _nearbyScratch,
                state.trackedNearbyId);
            input.hasGazeTarget = choice.hasTarget;
            input.gazeSource = choice.source;
            input.gazeTargetId = choice.targetId;
            input.gazeTargetPoint = choice.targetPoint;
        }

        const scene::ProceduralBodyPose pose = stepProceduralBodyKinematics(state, input);
        bodyModel->setProceduralBodyPose(pose);
    }

    if (_states.size() > _seenScratch.size()) {
        std::unordered_set<uint32_t> aliveSet(_seenScratch.begin(), _seenScratch.end());
        for (auto it = _states.begin(); it != _states.end();) {
            if (!aliveSet.count(it->first)) {
                it = _states.erase(it);
            } else {
                ++it;
            }
        }
    }
}

std::string ProceduralBodyController::debugStatusJson(const Game &game, const Creature &creature) const {
    boost::json::object obj;
    obj["id"] = static_cast<uint64_t>(creature.id());
    obj["tag"] = creature.tag();
    obj["enabled"] = _enabled;

    bool hasTorso = false;
    bool hasHead = false;
    bool headAttached = false;
    bool lookingAt = false;
    scene::ProceduralBodyPose pose;

    if (auto node = creature.sceneNode(); node && node->type() == scene::SceneNodeType::Model) {
        auto *bodyModel = static_cast<scene::ModelSceneNode *>(node.get());
        hasTorso = scene::findProceduralBone(*bodyModel, "torso_g") != nullptr;
        if (auto *headAtt = bodyModel->getAttachment("headhook"); headAtt && headAtt->type() == scene::SceneNodeType::Model) {
            auto *headModel = static_cast<scene::ModelSceneNode *>(headAtt);
            headAttached = true;
            hasHead = scene::findProceduralBone(*headModel, "head_g") != nullptr;
            lookingAt = bodyModel->isLookingAt() || headModel->isLookingAt();
        } else {
            hasHead = scene::findProceduralBone(*bodyModel, "head_g") != nullptr;
            lookingAt = bodyModel->isLookingAt();
        }
        pose = bodyModel->proceduralBodyPose();
    }

    auto stIt = _states.find(creature.id());
    const ProceduralBodyTrackState *st = stIt != _states.end() ? &stIt->second : nullptr;

    const float w = sanitize(pose.weight);
    const float torsoYawDeg = sanitize(glm::degrees(pose.torsoYawRad) * w);
    const float torsoPitchDeg = sanitize(glm::degrees(pose.torsoPitchRad) * w);
    const float torsoRollDeg = sanitize(glm::degrees(pose.torsoRollRad) * w);
    const float headYawDeg = sanitize(glm::degrees(pose.headYawRad) * w);
    const float headPitchDeg = sanitize(glm::degrees(pose.headPitchRad) * w);
    const float headRollDeg = sanitize(glm::degrees(pose.headRollRad) * w);

    obj["hasTorso"] = hasTorso;
    obj["hasHead"] = hasHead;
    obj["headAttached"] = headAttached;
    obj["lookingAt"] = lookingAt;
    obj["suppressed"] = st ? st->lastSuppressed : false;
    obj["cutsceneActive"] = game.isCutsceneActive();
    obj["weight"] = static_cast<double>(w);
    obj["gazeSource"] = st ? gazeSourceName(st->lastGazeSource) : "none";
    obj["gazeTargetId"] = st ? static_cast<uint64_t>(st->lastGazeTargetId) : 0ULL;
    obj["torsoYawDeg"] = static_cast<double>(torsoYawDeg);
    obj["torsoPitchDeg"] = static_cast<double>(torsoPitchDeg);
    obj["torsoRollDeg"] = static_cast<double>(torsoRollDeg);
    obj["headYawDeg"] = static_cast<double>(headYawDeg);
    obj["headPitchDeg"] = static_cast<double>(headPitchDeg);
    obj["headRollDeg"] = static_cast<double>(headRollDeg);
    obj["totalYawDeg"] = static_cast<double>(torsoYawDeg + headYawDeg);
    obj["totalPitchDeg"] = static_cast<double>(torsoPitchDeg + headPitchDeg);
    obj["bankRollDeg"] = st ? static_cast<double>(sanitize(st->lastBankRollDeg) * w) : 0.0;
    obj["impulsePitchDeg"] = st ? static_cast<double>(sanitize(st->lastImpulsePitchDeg) * w) : 0.0;
    obj["breathPitchDeg"] = st ? static_cast<double>(sanitize(st->lastBreathPitchDeg) * w) : 0.0;

    return boost::json::serialize(obj);
}

} // namespace game

} // namespace reone
