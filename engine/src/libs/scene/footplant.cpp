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

#include "reone/scene/footplant.h"

#include <algorithm>
#include <cmath>
#include <initializer_list>
#include <vector>

#include <boost/algorithm/string.hpp>
#include <glm/gtc/matrix_transform.hpp>
#include <glm/gtx/quaternion.hpp>

#include "reone/scene/collision.h"
#include "reone/scene/graph.h"
#include "reone/scene/node/model.h"
#include "reone/scene/node/modelnode.h"
#include "reone/scene/types.h"

namespace reone {

namespace scene {

namespace {

bool isFiniteVec3(const glm::vec3 &v) {
    return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z);
}

bool isFiniteMat4(const glm::mat4 &m) {
    for (int c = 0; c < 4; ++c) {
        for (int r = 0; r < 4; ++r) {
            if (!std::isfinite(m[c][r])) {
                return false;
            }
        }
    }
    return true;
}

glm::vec3 safeNormalize(const glm::vec3 &v, const glm::vec3 &fallback) {
    if (!isFiniteVec3(v)) {
        return fallback;
    }
    float len2 = glm::dot(v, v);
    if (len2 < 1e-8f) {
        return fallback;
    }
    return v * (1.0f / std::sqrt(len2));
}

glm::quat safeRotationBetween(const glm::vec3 &fromIn, const glm::vec3 &toIn, const glm::vec3 &fallbackAxis = glm::vec3(1.0f, 0.0f, 0.0f)) {
    glm::vec3 from = safeNormalize(fromIn, glm::vec3(0.0f, 0.0f, -1.0f));
    glm::vec3 to = safeNormalize(toIn, from);
    float d = glm::clamp(glm::dot(from, to), -1.0f, 1.0f);
    if (d > 0.99999f) {
        return glm::quat(1.0f, 0.0f, 0.0f, 0.0f);
    }
    if (d < -0.99999f) {
        glm::vec3 ortho = glm::cross(from, fallbackAxis);
        if (glm::dot(ortho, ortho) < 1e-6f) {
            ortho = glm::cross(from, std::abs(from.x) < 0.9f ? glm::vec3(1.0f, 0.0f, 0.0f) : glm::vec3(0.0f, 1.0f, 0.0f));
        }
        return glm::angleAxis(glm::pi<float>(), safeNormalize(ortho, glm::vec3(1.0f, 0.0f, 0.0f)));
    }
    return glm::normalize(glm::rotation(from, to));
}

ModelNodeSceneNode *findBoneCaseInsensitive(ModelSceneNode &model, const char *name) {
    if (!name || !*name) {
        return nullptr;
    }
    if (auto *direct = model.getNodeByName(name)) {
        return direct;
    }
    std::string target = boost::to_lower_copy(std::string(name));
    std::vector<SceneNode *> stack;
    for (SceneNode *child : model.children()) {
        stack.push_back(child);
    }
    while (!stack.empty()) {
        SceneNode *cur = stack.back();
        stack.pop_back();
        if (!cur || cur->type() == SceneNodeType::Model) {
            continue;
        }
        if (cur->type() == SceneNodeType::Dummy || cur->type() == SceneNodeType::Mesh) {
            auto *mn = static_cast<ModelNodeSceneNode *>(cur);
            if (boost::to_lower_copy(mn->modelNode().name()) == target) {
                return mn;
            }
        }
        for (SceneNode *child : cur->children()) {
            stack.push_back(child);
        }
    }
    return nullptr;
}

ModelNodeSceneNode *findFirstBoneOf(ModelSceneNode &model, std::initializer_list<const char *> names) {
    for (const char *name : names) {
        if (auto *found = findBoneCaseInsensitive(model, name)) {
            return found;
        }
    }
    return nullptr;
}

bool isAncestor(const SceneNode *candidateAncestor, const SceneNode *node) {
    for (const SceneNode *cur = node ? node->parent() : nullptr; cur; cur = cur->parent()) {
        if (cur == candidateAncestor) {
            return true;
        }
    }
    return false;
}

bool validateLegSegments(
    const ModelNodeSceneNode &pelvis,
    const ModelNodeSceneNode &thigh,
    const ModelNodeSceneNode &shin,
    const ModelNodeSceneNode &foot) {
    if (!isAncestor(&pelvis, &thigh) || !isAncestor(&thigh, &shin) || !isAncestor(&shin, &foot)) {
        return false;
    }
    glm::vec3 hipPos = glm::vec3(thigh.modelNode().absoluteTransform()[3]);
    glm::vec3 kneePos = glm::vec3(shin.modelNode().absoluteTransform()[3]);
    glm::vec3 anklePos = glm::vec3(foot.modelNode().absoluteTransform()[3]);
    glm::vec3 pelvisPos = glm::vec3(pelvis.modelNode().absoluteTransform()[3]);
    if (!isFiniteVec3(hipPos) || !isFiniteVec3(kneePos) || !isFiniteVec3(anklePos) || !isFiniteVec3(pelvisPos)) {
        return false;
    }
    float upperLen = glm::distance(hipPos, kneePos);
    float lowerLen = glm::distance(kneePos, anklePos);
    if (upperLen < 0.15f || upperLen > 1.20f || lowerLen < 0.15f || lowerLen > 1.20f) {
        return false;
    }
    glm::vec3 legSpan = anklePos - pelvisPos;
    float spanLen = glm::length(legSpan);
    if (spanLen < 0.30f || legSpan.z >= -0.30f || std::abs(legSpan.z) <= 0.70f * spanLen) {
        return false;
    }
    return true;
}

glm::vec3 computeKneePoleHint(
    const glm::vec3 &modelForward,
    const ModelNodeSceneNode *foot,
    const ModelNodeSceneNode *toe) {
    if (foot && toe) {
        glm::vec3 footToToe = toe->origin() - foot->origin();
        footToToe.z = 0.0f;
        if (glm::dot(footToToe, footToToe) > 0.0004f) {
            glm::vec3 toeFwd = safeNormalize(footToToe, modelForward);
            if (glm::dot(toeFwd, modelForward) > 0.35f) {
                return safeNormalize(0.55f * modelForward + 0.45f * toeFwd, modelForward);
            }
        }
    }
    return modelForward;
}

glm::vec3 clampSlopeNormal(const glm::vec3 &rawNormal, float maxTiltRad) {
    const glm::vec3 worldUp(0.0f, 0.0f, 1.0f);
    glm::vec3 n = safeNormalize(rawNormal, worldUp);
    if (n.z < 0.0f) {
        n = -n;
    }
    float cosTheta = glm::clamp(glm::dot(worldUp, n), 0.0f, 1.0f);
    float angle = std::acos(cosTheta);
    if (angle <= maxTiltRad || angle < 1e-4f) {
        return n;
    }
    glm::vec3 axis = safeNormalize(glm::cross(worldUp, n), glm::vec3(1.0f, 0.0f, 0.0f));
    return glm::normalize(glm::angleAxis(maxTiltRad, axis) * worldUp);
}

void solveAndApplySingleLeg(
    ModelNodeSceneNode &thigh,
    ModelNodeSceneNode &shin,
    ModelNodeSceneNode &foot,
    const ModelNodeSceneNode *toe,
    const glm::vec3 &preFootWorld,
    float effFootDeltaZ,
    const glm::vec3 &groundNormal,
    float weight,
    bool hasGroundHit,
    const glm::vec3 &modelForward,
    float maxAnkleTiltRad) {
    glm::vec3 hip = thigh.origin();
    glm::vec3 knee = shin.origin();
    glm::vec3 ankle = foot.origin();
    glm::vec3 poleHint = computeKneePoleHint(modelForward, &foot, toe);
    glm::vec3 target = preFootWorld + glm::vec3(0.0f, 0.0f, effFootDeltaZ);

    TwoBoneLegSolveResult ik = solveTwoBoneLegIK(hip, knee, ankle, target, poleHint);
    if (!ik.valid) {
        return;
    }

    applyWorldRotationToBone(thigh, ik.thighWorldDelta);

    // Re-read post-thigh world joint coordinates before rotating shin so parent scale/skew cannot introduce error.
    glm::vec3 kneeNow = shin.origin();
    glm::vec3 ankleNow = foot.origin();
    glm::vec3 currShinDir = safeNormalize(ankleNow - kneeNow, glm::vec3(0.0f, 0.0f, -1.0f));
    glm::vec3 wantShinDir = safeNormalize(ik.clampedTarget - kneeNow, currShinDir);
    glm::quat shinDelta = safeRotationBetween(currShinDir, wantShinDir, poleHint);
    applyWorldRotationToBone(shin, shinDelta);

    // Keep the boot sole level relative to pre-IK orientation, then tilt smoothly onto the terrain normal.
    glm::quat legWorldDelta = glm::normalize(shinDelta * ik.thighWorldDelta);
    glm::quat slopeWorldDelta(1.0f, 0.0f, 0.0f, 0.0f);
    if (hasGroundHit && weight > 1e-3f) {
        glm::vec3 clampedNormal = clampSlopeNormal(groundNormal, maxAnkleTiltRad);
        glm::quat targetSlope = safeRotationBetween(glm::vec3(0.0f, 0.0f, 1.0f), clampedNormal);
        slopeWorldDelta = glm::slerp(slopeWorldDelta, targetSlope, glm::clamp(weight, 0.0f, 1.0f));
    }
    glm::quat footWorldDelta = glm::normalize(slopeWorldDelta * glm::inverse(legWorldDelta));
    applyWorldRotationToBone(foot, footWorldDelta);
}

bool containsAnyToken(const std::string &haystack, std::initializer_list<const char *> tokens) {
    for (const char *tok : tokens) {
        if (haystack.find(tok) != std::string::npos) {
            return true;
        }
    }
    return false;
}

} // namespace

BipedalLegRig resolveBipedalLegRig(ModelSceneNode &model) {
    BipedalLegRig rig;
    rig.pelvis = findFirstBoneOf(model, {"pelvis_g"});
    rig.lThigh = findFirstBoneOf(model, {"lthigh_g"});
    rig.lShin = findFirstBoneOf(model, {"lshin_g"});
    rig.lFoot = findFirstBoneOf(model, {"lfoot_g"});
    rig.lToe = findFirstBoneOf(model, {"lfootT_g", "ltoes_g"});
    rig.rThigh = findFirstBoneOf(model, {"rthigh_g"});
    rig.rShin = findFirstBoneOf(model, {"rshin_g"});
    rig.rFoot = findFirstBoneOf(model, {"rfoot_g"});
    rig.rToe = findFirstBoneOf(model, {"rfootT_g", "rtoes_g"});

    if (!rig.pelvis || !rig.lThigh || !rig.lShin || !rig.lFoot || !rig.rThigh || !rig.rShin || !rig.rFoot) {
        return {};
    }
    if (!validateLegSegments(*rig.pelvis, *rig.lThigh, *rig.lShin, *rig.lFoot) ||
        !validateLegSegments(*rig.pelvis, *rig.rThigh, *rig.rShin, *rig.rFoot)) {
        return {};
    }

    rig.restPelvisHeight = rig.pelvis->modelNode().absoluteTransform()[3].z;
    rig.restLeftAnkleHeight = rig.lFoot->modelNode().absoluteTransform()[3].z;
    rig.restRightAnkleHeight = rig.rFoot->modelNode().absoluteTransform()[3].z;
    rig.valid = std::isfinite(rig.restPelvisHeight) &&
                std::isfinite(rig.restLeftAnkleHeight) &&
                std::isfinite(rig.restRightAnkleHeight) &&
                rig.restPelvisHeight > 0.45f;
    if (!rig.valid) {
        return {};
    }
    return rig;
}

bool isFootPlantSuppressedAnimation(const std::string &animName) {
    if (animName.empty()) {
        return false;
    }
    std::string lower = boost::to_lower_copy(animName);
    if (boost::starts_with(lower, "kd")) {
        return true;
    }
    return containsAnyToken(lower, {
        "sit",
        "kneel",
        "meditat",
        "cardplay",
        "dead",
        "die",
        "prone",
        "sleep",
        "ckdbck",
        "getup",
        "g1y1",
        "g1z1",
        "whirlwind",
        "choke",
        "cut",
        "stunt",
        "swim",
        "fly",
        "hover",
        "jump",
        "leap",
    });
}

TwoBoneLegSolveResult solveTwoBoneLegIK(
    const glm::vec3 &hip,
    const glm::vec3 &knee,
    const glm::vec3 &ankle,
    const glm::vec3 &target,
    const glm::vec3 &kneePoleHint) {
    TwoBoneLegSolveResult out;
    if (!isFiniteVec3(hip) || !isFiniteVec3(knee) || !isFiniteVec3(ankle) ||
        !isFiniteVec3(target) || !isFiniteVec3(kneePoleHint)) {
        return out;
    }

    glm::vec3 thighVec = knee - hip;
    glm::vec3 shinVec = ankle - knee;
    float l1 = glm::length(thighVec);
    float l2 = glm::length(shinVec);
    if (!std::isfinite(l1) || !std::isfinite(l2) || l1 < 0.05f || l2 < 0.05f) {
        return out;
    }

    glm::vec3 dirHT = safeNormalize(target - hip, glm::vec3(0.0f, 0.0f, -1.0f));
    float minReach = std::max(0.05f, std::abs(l1 - l2) + 0.04f);
    float maxReach = std::max(minReach + 1e-4f, (l1 + l2) * 0.995f);
    float dist = glm::clamp(glm::distance(hip, target), minReach, maxReach);
    out.clampedTarget = hip + dirHT * dist;

    glm::vec3 poleProj = kneePoleHint - dirHT * glm::dot(kneePoleHint, dirHT);
    if (glm::dot(poleProj, poleProj) < 1e-6f) {
        glm::vec3 fallback = std::abs(dirHT.y) < 0.9f ? glm::vec3(0.0f, 1.0f, 0.0f) : glm::vec3(1.0f, 0.0f, 0.0f);
        poleProj = fallback - dirHT * glm::dot(fallback, dirHT);
    }
    glm::vec3 pole = safeNormalize(poleProj, glm::vec3(0.0f, 1.0f, 0.0f));

    float cosAlpha = glm::clamp((l1 * l1 + dist * dist - l2 * l2) / (2.0f * l1 * dist), -1.0f, 1.0f);
    float sinAlpha = std::sqrt(std::max(0.0f, 1.0f - cosAlpha * cosAlpha));
    out.desiredKnee = hip + dirHT * (l1 * cosAlpha) + pole * (l1 * sinAlpha);

    glm::vec3 thighDir = safeNormalize(thighVec, dirHT);
    glm::vec3 desiredThighDir = safeNormalize(out.desiredKnee - hip, dirHT);
    out.thighWorldDelta = safeRotationBetween(thighDir, desiredThighDir, pole);

    glm::vec3 rotatedShinDir = glm::normalize(out.thighWorldDelta * safeNormalize(shinVec, dirHT));
    glm::vec3 desiredShinDir = safeNormalize(out.clampedTarget - out.desiredKnee, rotatedShinDir);
    out.shinWorldDelta = safeRotationBetween(rotatedShinDir, desiredShinDir, pole);

    out.valid = isFiniteVec3(out.desiredKnee) && isFiniteVec3(out.clampedTarget);
    return out;
}

bool applyWorldRotationToBone(ModelNodeSceneNode &bone, const glm::quat &worldDeltaRot) {
    if (!std::isfinite(worldDeltaRot.x) || !std::isfinite(worldDeltaRot.y) ||
        !std::isfinite(worldDeltaRot.z) || !std::isfinite(worldDeltaRot.w)) {
        return false;
    }
    glm::mat3 parentRot(1.0f);
    if (const SceneNode *parent = bone.parent()) {
        parentRot = glm::mat3(parent->absoluteTransform());
    }
    float det = glm::determinant(parentRot);
    if (!std::isfinite(det) || std::abs(det) < 1e-6f) {
        return false;
    }
    glm::mat3 parentInv = glm::inverse(parentRot);
    glm::mat3 localDelta = parentInv * glm::mat3_cast(glm::normalize(worldDeltaRot)) * parentRot;

    glm::mat4 nextLocal = bone.localTransform();
    glm::mat3 nextBasis = localDelta * glm::mat3(nextLocal);
    for (int c = 0; c < 3; ++c) {
        nextLocal[c] = glm::vec4(nextBasis[c], 0.0f);
    }
    if (!isFiniteMat4(nextLocal)) {
        return false;
    }
    bone.setLocalTransform(nextLocal);
    return true;
}

void restoreFootPlantBasePose(FootPlantState &state) {
    if (!state.hasSavedBasePose) {
        return;
    }
    if (state.rig.valid) {
        ModelNodeSceneNode *bones[7] = {
            state.rig.pelvis,
            state.rig.lThigh,
            state.rig.lShin,
            state.rig.lFoot,
            state.rig.rThigh,
            state.rig.rShin,
            state.rig.rFoot,
        };
        for (size_t i = 0; i < 7; ++i) {
            if (bones[i] && isFiniteMat4(state.savedBasePose[i])) {
                bones[i]->setLocalTransform(state.savedBasePose[i]);
            }
        }
    }
    state.hasSavedBasePose = false;
}

void applyFootPlanting(
    ModelSceneNode &model,
    float dt,
    FootPlantState &state,
    const FootPlantConfig &config) {
    state.active = false;
    state.eligible = false;
    state.leftGroundHit = false;
    state.rightGroundHit = false;
    state.appliedPelvisOffsetZ = 0.0f;
    state.appliedLeftFootDeltaZ = 0.0f;
    state.appliedRightFootDeltaZ = 0.0f;

    if (model.usage() != ModelUsage::Creature || &model.lightingRoot() != &model) {
        return;
    }
    if (!state.rigResolved) {
        state.rig = resolveBipedalLegRig(model);
        state.rigResolved = true;
    }
    if (!state.rig.valid) {
        return;
    }

    const BipedalLegRig &rig = state.rig;
    const glm::mat4 &modelAbs = model.absoluteTransform();
    glm::vec3 rootPos = glm::vec3(modelAbs[3]);
    if (!isFiniteVec3(rootPos)) {
        return;
    }

    bool cutsceneRetarget = false;
    for (const auto &ch : model.animationChannels()) {
        if (ch.properties.flags & AnimationFlags::retargetRoot) {
            cutsceneRetarget = true;
            break;
        }
    }

    bool suppressedAnim = cutsceneRetarget || isFootPlantSuppressedAnimation(model.activeAnimationName());
    if (!suppressedAnim) {
        if (auto base = model.baseAnimationChannel(); base && base->get().anim) {
            suppressedAnim = isFootPlantSuppressedAnimation(base->get().anim->name());
        }
    }

    const glm::mat4 &invModel = model.absoluteTransformInverse();
    float pelvisHeight = (invModel * glm::vec4(rig.pelvis->origin(), 1.0f)).z;
    float leftFootHeight = (invModel * glm::vec4(rig.lFoot->origin(), 1.0f)).z;
    float rightFootHeight = (invModel * glm::vec4(rig.rFoot->origin(), 1.0f)).z;
    bool standingPosture = pelvisHeight >= 0.62f * rig.restPelvisHeight &&
                           std::min(leftFootHeight, rightFootHeight) <=
                               std::max(rig.restLeftAnkleHeight, rig.restRightAnkleHeight) + 0.25f;

    bool eligible = !suppressedAnim && standingPosture;
    float rawPelvisDeltaZ = 0.0f;
    float rawLeftFootDeltaZ = 0.0f;
    float rawRightFootDeltaZ = 0.0f;
    glm::vec3 rawLeftNormal(0.0f, 0.0f, 1.0f);
    glm::vec3 rawRightNormal(0.0f, 0.0f, 1.0f);
    bool leftHitValid = false;
    bool rightHitValid = false;

    if (eligible) {
        Collision rootCol;
        bool rootHit = model.graph().testElevation(
            glm::vec3(rootPos.x, rootPos.y, rootPos.z + config.probeLift),
            rootCol);
        float rootDelta = rootHit ? (rootCol.intersection.z - rootPos.z) : 0.0f;
        glm::vec3 rootNormal = safeNormalize(rootCol.normal, glm::vec3(0.0f, 0.0f, 1.0f));
        if (rootNormal.z < 0.0f) {
            rootNormal = -rootNormal;
        }
        if (!rootHit || !std::isfinite(rootDelta) ||
            std::abs(rootDelta) > config.maxRootGroundDelta ||
            rootNormal.z < config.minWalkableNormalZ) {
            eligible = false;
        } else {
            auto sampleFoot = [&](ModelNodeSceneNode &foot, ModelNodeSceneNode *toe, float &outDeltaZ, glm::vec3 &outNormal) -> bool {
                glm::vec3 footPos = foot.origin();
                glm::vec2 probeXY(footPos.x, footPos.y);
                if (toe) {
                    glm::vec3 mid = glm::mix(footPos, toe->origin(), 0.35f);
                    probeXY = glm::vec2(mid.x, mid.y);
                }
                Collision col;
                if (!model.graph().testElevation(glm::vec3(probeXY.x, probeXY.y, rootPos.z + config.probeLift), col)) {
                    return false;
                }
                float dz = col.intersection.z - rootPos.z;
                glm::vec3 n = safeNormalize(col.normal, glm::vec3(0.0f, 0.0f, 1.0f));
                if (n.z < 0.0f) {
                    n = -n;
                }
                if (!std::isfinite(dz) || std::abs(dz) > config.maxGroundDelta || n.z < config.minWalkableNormalZ) {
                    return false;
                }
                outDeltaZ = glm::clamp(dz, -config.maxFootOffset, config.maxFootOffset);
                outNormal = n;
                return true;
            };

            leftHitValid = sampleFoot(*rig.lFoot, rig.lToe, rawLeftFootDeltaZ, rawLeftNormal);
            rightHitValid = sampleFoot(*rig.rFoot, rig.rToe, rawRightFootDeltaZ, rawRightNormal);
            if (!leftHitValid && !rightHitValid) {
                eligible = false;
            } else {
                rawPelvisDeltaZ = glm::clamp(std::min({rawLeftFootDeltaZ, rawRightFootDeltaZ, 0.0f}), -config.maxPelvisDrop, 0.0f);
            }
        }
    }

    state.eligible = eligible;
    state.leftGroundHit = leftHitValid;
    state.rightGroundHit = rightHitValid;

    bool warped = state.lastRootPos.has_value() && glm::distance(rootPos, *state.lastRootPos) > config.warpSnapDistance;
    state.lastRootPos = rootPos;

    float safeDt = std::max(0.0f, dt);
    float alpha = (warped || dt <= 0.0f || config.smoothTime <= 1e-4f)
                      ? 1.0f
                      : glm::clamp(1.0f - std::exp(-safeDt / config.smoothTime), 0.0f, 1.0f);

    float targetWeight = eligible ? 1.0f : 0.0f;
    float targetPelvis = eligible ? rawPelvisDeltaZ : 0.0f;
    float targetLeft = eligible ? rawLeftFootDeltaZ : 0.0f;
    float targetRight = eligible ? rawRightFootDeltaZ : 0.0f;
    glm::vec3 targetLeftNormal = eligible ? rawLeftNormal : glm::vec3(0.0f, 0.0f, 1.0f);
    glm::vec3 targetRightNormal = eligible ? rawRightNormal : glm::vec3(0.0f, 0.0f, 1.0f);

    state.weight = glm::mix(state.weight, targetWeight, alpha);
    state.pelvisOffsetZ = glm::mix(state.pelvisOffsetZ, targetPelvis, alpha);
    state.leftFootDeltaZ = glm::mix(state.leftFootDeltaZ, targetLeft, alpha);
    state.rightFootDeltaZ = glm::mix(state.rightFootDeltaZ, targetRight, alpha);
    state.leftGroundNormal = safeNormalize(glm::mix(state.leftGroundNormal, targetLeftNormal, alpha), glm::vec3(0.0f, 0.0f, 1.0f));
    state.rightGroundNormal = safeNormalize(glm::mix(state.rightGroundNormal, targetRightNormal, alpha), glm::vec3(0.0f, 0.0f, 1.0f));

    if (!eligible && state.weight < 1e-3f &&
        std::abs(state.pelvisOffsetZ) < 1e-4f &&
        std::abs(state.leftFootDeltaZ) < 1e-4f &&
        std::abs(state.rightFootDeltaZ) < 1e-4f) {
        state.weight = 0.0f;
        state.pelvisOffsetZ = 0.0f;
        state.leftFootDeltaZ = 0.0f;
        state.rightFootDeltaZ = 0.0f;
        state.leftGroundNormal = glm::vec3(0.0f, 0.0f, 1.0f);
        state.rightGroundNormal = glm::vec3(0.0f, 0.0f, 1.0f);
        return;
    }

    float effPelvis = state.pelvisOffsetZ * state.weight;
    float effLeft = state.leftFootDeltaZ * state.weight;
    float effRight = state.rightFootDeltaZ * state.weight;

    if (std::abs(effPelvis) < 1e-4f &&
        std::abs(effLeft) < 1e-4f &&
        std::abs(effRight) < 1e-4f &&
        state.leftGroundNormal.z > 0.9995f &&
        state.rightGroundNormal.z > 0.9995f) {
        return;
    }

    ModelNodeSceneNode *bones[7] = {
        rig.pelvis,
        rig.lThigh,
        rig.lShin,
        rig.lFoot,
        rig.rThigh,
        rig.rShin,
        rig.rFoot,
    };
    for (size_t i = 0; i < 7; ++i) {
        state.savedBasePose[i] = bones[i]->localTransform();
    }
    state.hasSavedBasePose = true;

    glm::vec3 preLeftFoot = rig.lFoot->origin();
    glm::vec3 preRightFoot = rig.rFoot->origin();
    glm::vec3 modelForwardWorld = safeNormalize(glm::vec3(modelAbs * glm::vec4(0.0f, 1.0f, 0.0f, 0.0f)), glm::vec3(0.0f, 1.0f, 0.0f));
    modelForwardWorld.z = 0.0f;
    modelForwardWorld = safeNormalize(modelForwardWorld, glm::vec3(0.0f, 1.0f, 0.0f));

    if (std::abs(effPelvis) >= 1e-4f) {
        glm::mat4 pelvisParentInv = rig.pelvis->parent()
                                        ? rig.pelvis->parent()->absoluteTransformInverse()
                                        : glm::mat4(1.0f);
        if (isFiniteMat4(pelvisParentInv)) {
            glm::vec3 localOffset = glm::vec3(pelvisParentInv * glm::vec4(0.0f, 0.0f, effPelvis, 0.0f));
            if (isFiniteVec3(localOffset)) {
                glm::mat4 nextPelvis = rig.pelvis->localTransform();
                nextPelvis[3] = glm::vec4(glm::vec3(nextPelvis[3]) + localOffset, nextPelvis[3].w);
                rig.pelvis->setLocalTransform(nextPelvis);
            }
        }
    }

    solveAndApplySingleLeg(
        *rig.lThigh,
        *rig.lShin,
        *rig.lFoot,
        rig.lToe,
        preLeftFoot,
        effLeft,
        state.leftGroundNormal,
        state.weight,
        leftHitValid,
        modelForwardWorld,
        config.maxAnkleTiltRad);
    solveAndApplySingleLeg(
        *rig.rThigh,
        *rig.rShin,
        *rig.rFoot,
        rig.rToe,
        preRightFoot,
        effRight,
        state.rightGroundNormal,
        state.weight,
        rightHitValid,
        modelForwardWorld,
        config.maxAnkleTiltRad);

    state.active = true;
    state.appliedPelvisOffsetZ = effPelvis;
    state.appliedLeftFootDeltaZ = effLeft;
    state.appliedRightFootDeltaZ = effRight;
}

} // namespace scene

} // namespace reone
