/* Copyright (c) 2026 The reone project contributors */

#pragma once

#include <glm/geometric.hpp>
#include <glm/gtc/matrix_transform.hpp>
#include <glm/mat4x4.hpp>
#include <glm/vec3.hpp>
#include <glm/vec4.hpp>

namespace reone {

namespace game {

struct CoopNameTagProjection {
    bool visible {false};
    float screenX {0.0f};
    float screenY {0.0f};
};

/**
 * Project a floating overhead co-op tag only when both the anchor above the head
 * and (optionally) the creature's torso are in front of the near plane and inside
 * the viewport, preventing characters directly under the 3rd-person camera from
 * dropping floor-level orphan nameplates.
 */
inline CoopNameTagProjection projectCoopNameTag(
    const glm::vec3 &objectPos,
    float tagHeight,
    float bodyHeight,
    bool requireBodyInView,
    const glm::vec3 &cameraPos,
    const glm::vec3 &cameraForward,
    const glm::mat4 &view,
    const glm::mat4 &projection,
    float screenWidth,
    float screenHeight,
    float maxDistance = 40.0f,
    float minForwardDistance = 0.35f) {
    CoopNameTagProjection out;
    if (screenWidth <= 0.0f || screenHeight <= 0.0f) {
        return out;
    }
    glm::vec3 headPos = objectPos + glm::vec3(0.0f, 0.0f, tagHeight);
    if (glm::dot(cameraForward, headPos - cameraPos) <= minForwardDistance ||
        glm::distance(cameraPos, headPos) > maxDistance) {
        return out;
    }
    const glm::vec4 viewport(0.0f, 0.0f, 1.0f, 1.0f);
    glm::vec3 pHead = glm::project(headPos, view, projection, viewport);
    if (pHead.z < 0.0f || pHead.z > 1.0f ||
        pHead.x < 0.0f || pHead.x > 1.0f ||
        pHead.y < 0.0f || pHead.y > 1.0f) {
        return out;
    }
    if (requireBodyInView) {
        glm::vec3 bodyPos = objectPos + glm::vec3(0.0f, 0.0f, bodyHeight);
        if (glm::dot(cameraForward, bodyPos - cameraPos) <= minForwardDistance) {
            return out;
        }
        glm::vec3 pBody = glm::project(bodyPos, view, projection, viewport);
        if (pBody.z < 0.0f || pBody.z > 1.0f || pBody.y < 0.0f) {
            return out;
        }
    }
    out.visible = true;
    out.screenX = pHead.x * screenWidth;
    out.screenY = (1.0f - pHead.y) * screenHeight;
    return out;
}

} // namespace game

} // namespace reone
