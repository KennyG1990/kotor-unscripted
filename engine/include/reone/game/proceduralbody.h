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

#include <cstdint>
#include <optional>
#include <string>
#include <unordered_map>
#include <vector>

#include <glm/vec3.hpp>

#include "reone/scene/proceduralbody.h"

namespace reone {

namespace scene {
class ModelSceneNode;
}

namespace game {

class Area;
class Creature;
class Game;

enum class ProceduralGazeSource {
    None,
    Combat,
    Conversation,
    NearbyMover
};

struct ProceduralGazeCandidate {
    uint32_t id {0};
    glm::vec3 position {0.0f};
    glm::vec3 eyePosition {0.0f};
    bool moving {false};
};

struct ProceduralGazeChoice {
    bool hasTarget {false};
    ProceduralGazeSource source {ProceduralGazeSource::None};
    uint32_t targetId {0};
    glm::vec3 targetPoint {0.0f};
};

struct ProceduralKinematicInput {
    uint32_t creatureId {0};
    glm::vec3 position {0.0f};
    glm::vec3 eyePosition {0.0f};
    float facingRad {0.0f};
    float dt {0.0f};
    bool inCombat {false};
    bool suppressed {false};
    bool hasGazeTarget {false};
    ProceduralGazeSource gazeSource {ProceduralGazeSource::None};
    uint32_t gazeTargetId {0};
    glm::vec3 gazeTargetPoint {0.0f};
};

struct ProceduralBodyTrackState {
    bool initialized {false};
    glm::vec3 prevPosition {0.0f};
    float prevFacingRad {0.0f};
    float smoothedForwardSpeed {0.0f};
    float smoothedBankDeg {0.0f};
    float springPitchDeg {0.0f};
    float springPitchVel {0.0f};
    float smoothedTorsoYawDeg {0.0f};
    float smoothedTorsoPitchDeg {0.0f};
    float smoothedHeadYawDeg {0.0f};
    float smoothedHeadPitchDeg {0.0f};
    float breathPhase {0.0f};
    float weight {0.0f};
    uint32_t trackedNearbyId {0};
    ProceduralGazeSource lastGazeSource {ProceduralGazeSource::None};
    uint32_t lastGazeTargetId {0};
    bool lastSuppressed {false};
    float lastBankRollDeg {0.0f};
    float lastImpulsePitchDeg {0.0f};
    float lastBreathPitchDeg {0.0f};
};

/**
 * Returns true if \p animName is a cutscene, knockdown, sleep, sit, kneel, or
 * held-pose clip whose keyframes must not be blended with procedural motion.
 */
bool isProceduralSuppressedAnimation(const std::string &animName);

/**
 * Returns true if any active animation channel on \p model (including base
 * channels masked beneath a layered or overlay "talk" clip) is suppressed.
 */
bool isProceduralSuppressedModel(const scene::ModelSceneNode &model);

/**
 * Selects the highest-priority gaze target in strict order:
 * Combat (<= 20 m) > Conversation partner > nearest moving nearby actor
 * within 10 m and 105 deg half-FOV (with 0.5 m sticky hysteresis).
 */
ProceduralGazeChoice selectProceduralGazeTarget(
    uint32_t selfId,
    const glm::vec3 &selfPosition,
    float selfFacingRad,
    const std::optional<ProceduralGazeCandidate> &combatTarget,
    const std::optional<ProceduralGazeCandidate> &conversationPartner,
    const std::vector<ProceduralGazeCandidate> &nearbyActors,
    uint32_t &trackedNearbyId);

/**
 * Advances one creature's view-only gaze (30% torso / 70% head, clamped to
 * |yaw| <= 65 deg and |pitch| <= 35 deg), locomotion banking (<= 8 deg),
 * sprint start/stop pitch spring (<= 6 deg), and breathing cadence.
 */
scene::ProceduralBodyPose stepProceduralBodyKinematics(
    ProceduralBodyTrackState &state,
    const ProceduralKinematicInput &input);

/**
 * View-only per-tick driver updating humanoid `ModelSceneNode` poses in the
 * active area without touching simulation state, pathfinding, or network RNG.
 */
class ProceduralBodyController {
public:
    void update(Game &game, float dt);
    void reset();

    void setEnabled(bool enabled) { _enabled = enabled; }
    bool isEnabled() const { return _enabled; }

    std::string debugStatusJson(const Game &game, const Creature &creature) const;

private:
    bool _enabled {true};
    const Area *_lastArea {nullptr};
    std::unordered_map<uint32_t, ProceduralBodyTrackState> _states;
    std::vector<ProceduralGazeCandidate> _nearbyScratch;
    std::vector<uint32_t> _seenScratch;
};

} // namespace game

} // namespace reone
