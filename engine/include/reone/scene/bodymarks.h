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

#include <cstddef>
#include <deque>
#include <string>
#include <vector>

#include <glm/vec3.hpp>

namespace reone {

namespace scene {

class ModelNodeSceneNode;
class ModelSceneNode;

inline constexpr size_t kMaxBodyHitMarks = 4;
inline constexpr float kBodyHitMarkLifetime = 5.5f;

enum class BodyHitMarkKind {
    Slash,
    Blaster
};

struct BodyHitMark {
    std::string boneName; /**< bone on owning ModelSceneNode; empty falls back to model root */
    glm::vec3 localPos {0.0f};
    glm::vec3 localNormal {0.0f, 1.0f, 0.0f};
    glm::vec3 localTangent {1.0f, 0.0f, 0.0f};
    float halfLength {0.18f};
    float halfWidth {0.036f};
    float age {0.0f};
    float lifetime {kBodyHitMarkLifetime};
    float intensity {1.0f};
    BodyHitMarkKind kind {BodyHitMarkKind::Slash};
};

struct BodyHitMarkAppearance {
    glm::vec3 glowColor {1.85f, 1.15f, 0.48f};
    float glowAlpha {0.0f};
    float charAlpha {0.0f};
};

struct EvaluatedBodyHitMark {
    glm::vec3 worldPos {0.0f};
    glm::vec3 worldNormal {0.0f, 1.0f, 0.0f};
    glm::vec3 worldTangent {1.0f, 0.0f, 0.0f};
    float halfLength {0.18f};
    float halfWidth {0.036f};
    glm::vec3 glowColor {0.0f};
    float glowAlpha {0.0f};
    float charAlpha {0.0f};
};

BodyHitMarkAppearance evaluateBodyHitMarkAppearance(
    float age,
    float lifetime = kBodyHitMarkLifetime,
    float intensity = 1.0f);

/**
 * Bounded FIFO ring buffer of bone-local creature body hit scorch marks
 * (KJK-T2-3B). Presentation-only: zero impact on gameplay physics or sim RNG.
 */
class BodyHitMarkBuffer {
public:
    bool add(
        const std::string &boneName,
        const glm::vec3 &localPos,
        const glm::vec3 &localNormal,
        const glm::vec3 &localTangent,
        float halfLength,
        float halfWidth,
        float intensity = 1.0f,
        BodyHitMarkKind kind = BodyHitMarkKind::Slash,
        float lifetime = kBodyHitMarkLifetime);

    void update(float dt);
    void clear() { _marks.clear(); }

    size_t size() const { return _marks.size(); }
    bool empty() const { return _marks.empty(); }
    const std::deque<BodyHitMark> &marks() const { return _marks; }

private:
    std::deque<BodyHitMark> _marks;
};

/** Case-insensitive lookup for a bone node belonging to \p root (skips child equipment models). */
const ModelNodeSceneNode *findBodyMarkBone(const ModelSceneNode &root, const std::string &boneName);

/** Anchors a world-space hit onto \p preferredBone (or nearest creature body bone / root). */
bool addWorldBodyHitMark(
    ModelSceneNode &root,
    const glm::vec3 &worldPos,
    const glm::vec3 &worldNormal,
    const glm::vec3 &worldTangent,
    BodyHitMarkKind kind,
    float intensity = 1.0f,
    const std::string &preferredBone = "");

/** Stamps a deterministic bone-anchored scorch mark for a melee or blaster hit. */
bool addProceduralBodyHitMark(
    ModelSceneNode &root,
    BodyHitMarkKind kind,
    float intensity = 1.0f,
    const glm::vec3 *incomingDirWorld = nullptr);

/** Evaluates active marks into animated world space with current cooling glow and char alpha. */
std::vector<EvaluatedBodyHitMark> evaluateModelBodyHitMarks(const ModelSceneNode &root);

} // namespace scene

} // namespace reone
