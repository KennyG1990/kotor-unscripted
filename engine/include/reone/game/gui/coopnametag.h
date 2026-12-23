/* Copyright (c) 2026 The reone project contributors */

#pragma once

#include <algorithm>
#include <cstddef>
#include <vector>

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
    float distance {0.0f};
};

struct CoopNameTagLayoutItem {
    size_t index {0};
    float screenX {0.0f};
    float screenY {0.0f};
    float width {0.0f};
    float height {0.0f};
    float distance {0.0f};
    int priority {0};
    bool suppressed {false};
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
    float dist = glm::distance(cameraPos, headPos);
    if (glm::dot(cameraForward, headPos - cameraPos) <= minForwardDistance || dist > maxDistance) {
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
    out.distance = dist;
    return out;
}

inline glm::vec3 advanceCoopNameTagLosOrigin(
    const glm::vec3 &cameraPos,
    const glm::vec3 &targetPos,
    float backoff = 0.15f) {
    glm::vec3 delta = targetPos - cameraPos;
    float len = glm::length(delta);
    if (len <= 1e-4f || backoff <= 0.0f) {
        return cameraPos;
    }
    float step = std::min(backoff, len * 0.25f);
    return cameraPos + (delta / len) * step;
}

/**
 * Clamp projected nameplates inside screen safe margins and greedily resolve
 * 2D collisions in (priority desc, distance asc, index asc) order by lifting
 * lower-priority plates upward or suppressing distant lower-priority overlap.
 */
inline void resolveCoopNameTagOverlaps(
    std::vector<CoopNameTagLayoutItem> &items,
    float screenWidth,
    float screenHeight,
    float gapY = 3.0f,
    float marginX = 8.0f,
    float marginTop = 24.0f,
    float marginBottom = 48.0f,
    int maxLiftSteps = 3) {
    if (items.empty() || screenWidth <= 0.0f || screenHeight <= 0.0f) {
        return;
    }
    maxLiftSteps = std::max(0, maxLiftSteps);
    std::vector<size_t> order(items.size());
    for (size_t i = 0; i < items.size(); ++i) {
        order[i] = i;
    }
    std::sort(order.begin(), order.end(), [&items](size_t a, size_t b) {
        const auto &ia = items[a];
        const auto &ib = items[b];
        if (ia.priority != ib.priority) {
            return ia.priority > ib.priority;
        }
        if (ia.distance != ib.distance) {
            return ia.distance < ib.distance;
        }
        return ia.index < ib.index;
    });

    struct PlacedBox {
        float left;
        float top;
        float right;
        float bottom;
    };
    std::vector<PlacedBox> placed;
    placed.reserve(items.size());

    constexpr float kPadX = 4.0f;
    for (size_t idx : order) {
        auto &item = items[idx];
        item.suppressed = false;
        float itemH = std::max(1.0f, item.height);
        float halfW = std::max(1.0f, item.width * 0.5f);
        float halfH = itemH * 0.5f;

        float minX = halfW + marginX;
        float maxX = screenWidth - halfW - marginX;
        item.screenX = (minX <= maxX) ? std::clamp(item.screenX, minX, maxX) : (screenWidth * 0.5f);

        float minY = marginTop + halfH;
        float maxY = screenHeight - marginBottom - halfH;
        item.screenY = (minY <= maxY) ? std::clamp(item.screenY, minY, maxY) : (screenHeight * 0.5f);

        float baseY = item.screenY;
        float left = item.screenX - halfW;
        float right = item.screenX + halfW;

        bool fits = true;
        for (int step = 0; step <= maxLiftSteps; ++step) {
            float top = item.screenY - halfH;
            float bottom = item.screenY + halfH;
            bool collided = false;
            float lowestCollidingTop = top;
            for (const auto &pb : placed) {
                bool overlapsX = (left - kPadX < pb.right) && (right + kPadX > pb.left);
                bool overlapsY = (top < pb.bottom + gapY) && (bottom + gapY > pb.top);
                if (overlapsX && overlapsY) {
                    if (!collided || pb.top < lowestCollidingTop) {
                        lowestCollidingTop = pb.top;
                    }
                    collided = true;
                }
            }
            if (!collided) {
                break;
            }
            if (step == maxLiftSteps) {
                fits = false;
                break;
            }
            constexpr float kClearanceEps = 1e-3f;
            float nextY = std::min(item.screenY - kClearanceEps, lowestCollidingTop - halfH - gapY - kClearanceEps);
            if ((nextY - halfH < marginTop) || ((baseY - nextY) > 3.5f * itemH)) {
                fits = false;
                break;
            }
            item.screenY = nextY;
        }

        if (!fits) {
            if (item.priority >= 3) {
                item.screenY = baseY;
                item.suppressed = false;
                placed.push_back({left, item.screenY - halfH, right, item.screenY + halfH});
            } else {
                item.suppressed = true;
            }
        } else {
            placed.push_back({left, item.screenY - halfH, right, item.screenY + halfH});
        }
    }
}

} // namespace game

} // namespace reone
