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

#include <array>
#include <optional>
#include <string>

#include <glm/gtc/quaternion.hpp>
#include <glm/mat4x4.hpp>
#include <glm/vec3.hpp>

namespace reone {

namespace scene {

class ModelNodeSceneNode;
class ModelSceneNode;

/** Tuning parameters for post-animation bipedal slope and stair foot-planting IK. */
struct FootPlantConfig {
    float probeLift {0.55f};
    float maxGroundDelta {0.42f};
    float maxRootGroundDelta {0.35f};
    float maxFootOffset {0.32f};
    float maxPelvisDrop {0.30f};
    float minWalkableNormalZ {0.50f};
    float maxAnkleTiltRad {0.5585f}; /**< ~32 degrees */
    float smoothTime {0.075f};
    float warpSnapDistance {1.5f};
};

/** Resolved KotOR bipedal skeleton bone pointers owned by a ModelSceneNode. */
struct BipedalLegRig {
    ModelNodeSceneNode *pelvis {nullptr};
    ModelNodeSceneNode *lThigh {nullptr};
    ModelNodeSceneNode *lShin {nullptr};
    ModelNodeSceneNode *lFoot {nullptr};
    ModelNodeSceneNode *lToe {nullptr};
    ModelNodeSceneNode *rThigh {nullptr};
    ModelNodeSceneNode *rShin {nullptr};
    ModelNodeSceneNode *rFoot {nullptr};
    ModelNodeSceneNode *rToe {nullptr};

    float restPelvisHeight {0.0f};
    float restLeftAnkleHeight {0.0f};
    float restRightAnkleHeight {0.0f};
    bool valid {false};
};

/** Analytical two-bone IK solver result in world space. */
struct TwoBoneLegSolveResult {
    bool valid {false};
    glm::vec3 desiredKnee {0.0f};
    glm::vec3 clampedTarget {0.0f};
    glm::quat thighWorldDelta {1.0f, 0.0f, 0.0f, 0.0f};
    glm::quat shinWorldDelta {1.0f, 0.0f, 0.0f, 0.0f};
};

/** Per-model smoothed state, base-pose snapshot, and diagnostics for foot-planting IK. */
struct FootPlantState {
    bool rigResolved {false};
    BipedalLegRig rig;

    bool hasSavedBasePose {false};
    std::array<glm::mat4, 7> savedBasePose {
        glm::mat4(1.0f),
        glm::mat4(1.0f),
        glm::mat4(1.0f),
        glm::mat4(1.0f),
        glm::mat4(1.0f),
        glm::mat4(1.0f),
        glm::mat4(1.0f),
    };

    std::optional<glm::vec3> lastRootPos;

    float weight {0.0f};
    float pelvisOffsetZ {0.0f};
    float leftFootDeltaZ {0.0f};
    float rightFootDeltaZ {0.0f};
    glm::vec3 leftGroundNormal {0.0f, 0.0f, 1.0f};
    glm::vec3 rightGroundNormal {0.0f, 0.0f, 1.0f};

    bool active {false};
    bool eligible {false};
    bool leftGroundHit {false};
    bool rightGroundHit {false};
    float appliedPelvisOffsetZ {0.0f};
    float appliedLeftFootDeltaZ {0.0f};
    float appliedRightFootDeltaZ {0.0f};

    void reset() {
        rigResolved = false;
        rig = BipedalLegRig {};
        hasSavedBasePose = false;
        lastRootPos.reset();
        weight = 0.0f;
        pelvisOffsetZ = 0.0f;
        leftFootDeltaZ = 0.0f;
        rightFootDeltaZ = 0.0f;
        leftGroundNormal = glm::vec3(0.0f, 0.0f, 1.0f);
        rightGroundNormal = glm::vec3(0.0f, 0.0f, 1.0f);
        active = false;
        eligible = false;
        leftGroundHit = false;
        rightGroundHit = false;
        appliedPelvisOffsetZ = 0.0f;
        appliedLeftFootDeltaZ = 0.0f;
        appliedRightFootDeltaZ = 0.0f;
    }
};

/** Resolves a standard KotOR bipedal pelvis/thigh/shin/foot skeleton on \p model (false for non-bipeds). */
BipedalLegRig resolveBipedalLegRig(ModelSceneNode &model);

/** True for seated, kneeling, meditating, prone, dead, or stunt/cutscene animation clip names. */
bool isFootPlantSuppressedAnimation(const std::string &animName);

/** Analytical two-bone law-of-cosines leg IK solver with forward knee pole constraint. */
TwoBoneLegSolveResult solveTwoBoneLegIK(
    const glm::vec3 &hip,
    const glm::vec3 &knee,
    const glm::vec3 &ankle,
    const glm::vec3 &target,
    const glm::vec3 &kneePoleHint);

/** Applies a world-space delta rotation to \p bone while preserving its local translation. */
bool applyWorldRotationToBone(ModelNodeSceneNode &bone, const glm::quat &worldDeltaRot);

/** Restores the saved pre-IK local bone transforms before the next frame's animation evaluation. */
void restoreFootPlantBasePose(FootPlantState &state);

/** Samples walkmesh elevations under both feet and applies smoothed pelvis + two-bone leg IK. */
void applyFootPlanting(
    ModelSceneNode &model,
    float dt,
    FootPlantState &state,
    const FootPlantConfig &config = FootPlantConfig {});

} // namespace scene

} // namespace reone
