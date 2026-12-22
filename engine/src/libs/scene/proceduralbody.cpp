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

#include "reone/scene/proceduralbody.h"

#include <algorithm>
#include <cmath>
#include <string>

#include <boost/algorithm/string/predicate.hpp>
#include <glm/ext/matrix_transform.hpp>
#include <glm/gtx/quaternion.hpp>
#include <glm/trigonometric.hpp>

#include "reone/scene/node/model.h"
#include "reone/scene/node/modelnode.h"
#include "reone/scene/types.h"

namespace reone {

namespace scene {

namespace {

constexpr float kMinScaleEpsilon = 1e-5f;

float sanitizeFinite(float v) {
    return std::isfinite(v) ? v : 0.0f;
}

bool isFiniteVec3(const glm::vec3 &v) {
    return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z);
}

bool isFiniteQuat(const glm::quat &q) {
    return std::isfinite(q.w) && std::isfinite(q.x) && std::isfinite(q.y) && std::isfinite(q.z);
}

bool isFiniteMat4(const glm::mat4 &m) {
    for (int col = 0; col < 4; ++col) {
        for (int row = 0; row < 4; ++row) {
            if (!std::isfinite(m[col][row])) {
                return false;
            }
        }
    }
    return true;
}

bool isProceduralBoneType(SceneNodeType type) {
    return type == SceneNodeType::Dummy || type == SceneNodeType::Mesh;
}

} // namespace

bool ProceduralBodyPose::isActive() const {
    if (!std::isfinite(weight) || weight <= 1e-4f) {
        return false;
    }
    const float maxAbs = std::max({
        std::abs(torsoYawRad),
        std::abs(torsoPitchRad),
        std::abs(torsoRollRad),
        std::abs(headYawRad),
        std::abs(headPitchRad),
        std::abs(headRollRad)});
    return std::isfinite(maxAbs) && maxAbs > 1e-5f;
}

ProceduralBodyPose clampProceduralBodyPose(const ProceduralBodyPose &pose) {
    ProceduralBodyPose out;
    out.weight = std::clamp(sanitizeFinite(pose.weight), 0.0f, 1.0f);

    const float maxTorsoYaw = glm::radians(kProceduralMaxTorsoYawDeg);
    const float maxHeadYaw = glm::radians(kProceduralMaxHeadYawDeg);
    const float maxTorsoPitch = glm::radians(kProceduralMaxTorsoPitchDeg);
    const float maxHeadPitch = glm::radians(kProceduralMaxHeadPitchDeg);
    const float maxTorsoRoll = glm::radians(kProceduralMaxTorsoRollDeg);
    const float maxHeadRoll = glm::radians(kProceduralMaxHeadRollDeg);

    out.torsoYawRad = std::clamp(sanitizeFinite(pose.torsoYawRad), -maxTorsoYaw, maxTorsoYaw);
    out.headYawRad = std::clamp(sanitizeFinite(pose.headYawRad), -maxHeadYaw, maxHeadYaw);
    out.torsoPitchRad = std::clamp(sanitizeFinite(pose.torsoPitchRad), -maxTorsoPitch, maxTorsoPitch);
    out.headPitchRad = std::clamp(sanitizeFinite(pose.headPitchRad), -maxHeadPitch, maxHeadPitch);
    out.torsoRollRad = std::clamp(sanitizeFinite(pose.torsoRollRad), -maxTorsoRoll, maxTorsoRoll);
    out.headRollRad = std::clamp(sanitizeFinite(pose.headRollRad), -maxHeadRoll, maxHeadRoll);

    const float maxTotalYaw = glm::radians(kProceduralMaxGazeYawDeg);
    const float sumYaw = out.torsoYawRad + out.headYawRad;
    if (std::abs(sumYaw) > maxTotalYaw && std::abs(sumYaw) > 1e-6f) {
        const float scale = maxTotalYaw / std::abs(sumYaw);
        out.torsoYawRad *= scale;
        out.headYawRad *= scale;
    }

    const float maxTotalPitch = glm::radians(kProceduralMaxGazePitchDeg);
    const float sumPitch = out.torsoPitchRad + out.headPitchRad;
    if (std::abs(sumPitch) > maxTotalPitch && std::abs(sumPitch) > 1e-6f) {
        const float scale = maxTotalPitch / std::abs(sumPitch);
        out.torsoPitchRad *= scale;
        out.headPitchRad *= scale;
    }

    return out;
}

glm::quat proceduralEulerToQuat(float yawRad, float pitchRad, float rollRad) {
    const glm::quat qYaw = glm::angleAxis(sanitizeFinite(yawRad), glm::vec3(0.0f, 0.0f, 1.0f));
    const glm::quat qPitch = glm::angleAxis(sanitizeFinite(pitchRad), glm::vec3(1.0f, 0.0f, 0.0f));
    const glm::quat qRoll = glm::angleAxis(sanitizeFinite(rollRad), glm::vec3(0.0f, 1.0f, 0.0f));
    return glm::normalize(qYaw * qPitch * qRoll);
}

ModelNodeSceneNode *findProceduralBone(ModelSceneNode &model, const char *lowerName) {
    if (!lowerName || *lowerName == '\0') {
        return nullptr;
    }
    if (auto *exact = model.getNodeByName(lowerName)) {
        return isProceduralBoneType(exact->type()) ? exact : nullptr;
    }
    const std::string target(lowerName);
    for (const auto &entry : model.namedNodes()) {
        if (entry.second && isProceduralBoneType(entry.second->type()) && boost::iequals(entry.first, target)) {
            return entry.second;
        }
    }
    return nullptr;
}

bool applyModelSpaceRotationToBone(
    ModelNodeSceneNode &bone,
    const glm::mat4 &bodyAbsInv,
    const glm::quat &deltaBodySpace) {
    if (!isFiniteMat4(bodyAbsInv) || !isFiniteQuat(deltaBodySpace)) {
        return false;
    }

    const glm::mat4 local = bone.localTransform();
    if (!isFiniteMat4(local)) {
        return false;
    }

    const glm::vec3 pos(local[3]);
    const glm::vec3 c0(local[0]);
    const glm::vec3 c1(local[1]);
    const glm::vec3 c2(local[2]);
    float s0 = glm::length(c0);
    const float s1 = glm::length(c1);
    const float s2 = glm::length(c2);
    if (!isFiniteVec3(pos) || !std::isfinite(s0) || !std::isfinite(s1) || !std::isfinite(s2) ||
        s0 < kMinScaleEpsilon || s1 < kMinScaleEpsilon || s2 < kMinScaleEpsilon) {
        return false;
    }
    if (glm::dot(glm::cross(c0, c1), c2) < 0.0f) {
        s0 = -s0;
    }
    const glm::mat3 rLocal(c0 / s0, c1 / s1, c2 / s2);
    const glm::quat qLocal = glm::normalize(glm::quat_cast(rLocal));
    if (!isFiniteQuat(qLocal)) {
        return false;
    }

    glm::quat qParent(1.0f, 0.0f, 0.0f, 0.0f);
    if (const SceneNode *parent = bone.parent()) {
        const glm::mat4 &parentAbs = parent->absoluteTransform();
        if (isFiniteMat4(parentAbs)) {
            const glm::mat4 relParent = bodyAbsInv * parentAbs;
            const glm::vec3 p0(relParent[0]);
            const glm::vec3 p1(relParent[1]);
            const glm::vec3 p2(relParent[2]);
            float ps0 = glm::length(p0);
            const float ps1 = glm::length(p1);
            const float ps2 = glm::length(p2);
            if (std::isfinite(ps0) && std::isfinite(ps1) && std::isfinite(ps2) &&
                ps0 >= kMinScaleEpsilon && ps1 >= kMinScaleEpsilon && ps2 >= kMinScaleEpsilon) {
                if (glm::dot(glm::cross(p0, p1), p2) < 0.0f) {
                    ps0 = -ps0;
                }
                const glm::mat3 rParent(p0 / ps0, p1 / ps1, p2 / ps2);
                const glm::quat candidate = glm::normalize(glm::quat_cast(rParent));
                if (isFiniteQuat(candidate)) {
                    qParent = candidate;
                }
            }
        }
    }

    const glm::quat qBodyDelta = glm::normalize(deltaBodySpace);
    const glm::quat qLocalDelta = glm::normalize(glm::conjugate(qParent) * qBodyDelta * qParent);
    const glm::quat qNew = glm::normalize(qLocalDelta * qLocal);
    if (!isFiniteQuat(qNew)) {
        return false;
    }

    const glm::mat4 newLocal =
        glm::translate(glm::mat4(1.0f), pos) *
        glm::mat4_cast(qNew) *
        glm::scale(glm::mat4(1.0f), glm::vec3(s0, s1, s2));
    if (!isFiniteMat4(newLocal)) {
        return false;
    }

    bone.setLocalTransform(newLocal);
    return true;
}

} // namespace scene

} // namespace reone
