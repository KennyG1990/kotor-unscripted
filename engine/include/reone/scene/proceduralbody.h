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

#include <glm/gtc/quaternion.hpp>
#include <glm/mat4x4.hpp>

namespace reone {

namespace scene {

class ModelNodeSceneNode;
class ModelSceneNode;

inline constexpr float kProceduralMaxGazeYawDeg = 65.0f;
inline constexpr float kProceduralMaxGazePitchDeg = 35.0f;
inline constexpr float kProceduralMaxBankRollDeg = 8.0f;
inline constexpr float kProceduralMaxAccelPitchDeg = 6.0f;

inline constexpr float kProceduralTorsoGazeShare = 0.30f;
inline constexpr float kProceduralHeadGazeShare = 0.70f;

inline constexpr float kProceduralMaxTorsoYawDeg = 22.0f;
inline constexpr float kProceduralMaxHeadYawDeg = 46.0f;
inline constexpr float kProceduralMaxTorsoPitchDeg = 20.0f;
inline constexpr float kProceduralMaxHeadPitchDeg = 28.0f;
inline constexpr float kProceduralMaxTorsoRollDeg = 10.0f;
inline constexpr float kProceduralMaxHeadRollDeg = 8.0f;

/**
 * View-only procedural pose offsets applied on humanoid skeletons after
 * animation evaluation (PHYS-1). Angles use KotOR model space (+X right,
 * +Y forward, +Z up) and are restored prior to the next tick's keyframe pass.
 */
struct ProceduralBodyPose {
    float torsoYawRad {0.0f};
    float torsoPitchRad {0.0f};
    float torsoRollRad {0.0f};
    float headYawRad {0.0f};
    float headPitchRad {0.0f};
    float headRollRad {0.0f};
    float weight {0.0f};

    bool isActive() const;
};

/**
 * Sanitizes non-finite inputs, clamps weight to [0, 1], enforces per-bone limits,
 * and caps combined (torso + head) yaw <= 65 deg and pitch <= 35 deg.
 */
ProceduralBodyPose clampProceduralBodyPose(const ProceduralBodyPose &pose);

/** Converts model-space Euler offsets into R_z(yaw) * R_x(pitch) * R_y(roll). */
glm::quat proceduralEulerToQuat(float yawRad, float pitchRad, float rollRad);

/**
 * Resolves a bone owned directly by \p model (Dummy or Mesh only), checking
 * exact name first and falling back to case-insensitive match without crossing
 * attachment boundaries.
 */
ModelNodeSceneNode *findProceduralBone(ModelSceneNode &model, const char *lowerName);

/**
 * Applies a body-model-space rotation delta \p deltaBodySpace around \p bone's
 * own pivot, translating cleanly through its parent chain and preserving scale.
 * Returns false without modifying \p bone on non-finite or degenerate transforms.
 */
bool applyModelSpaceRotationToBone(
    ModelNodeSceneNode &bone,
    const glm::mat4 &bodyAbsInv,
    const glm::quat &deltaBodySpace);

} // namespace scene

} // namespace reone
