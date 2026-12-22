/* Copyright (c) 2026 The reone project contributors */

#include <algorithm>
#include <vector>

#include <gtest/gtest.h>

#include <glm/gtc/matrix_transform.hpp>

#include "reone/game/gui/coopnametag.h"

using namespace reone::game;

namespace {

TEST(CoopNameTagLayout, projection_populates_camera_distance_when_visible) {
    const glm::vec3 camPos(0.0f, -3.0f, 1.8f);
    const glm::vec3 lookTarget(0.0f, 2.0f, 1.3f);
    const glm::vec3 camFwd = glm::normalize(lookTarget - camPos);
    const glm::mat4 view = glm::lookAt(camPos, lookTarget, glm::vec3(0.0f, 0.0f, 1.0f));
    const glm::mat4 proj = glm::perspective(glm::radians(55.0f), 1280.0f / 720.0f, 0.1f, 250.0f);

    auto p = projectCoopNameTag(
        glm::vec3(0.0f, 4.0f, 0.0f), 1.9f, 1.0f, true,
        camPos, camFwd, view, proj, 1280.0f, 720.0f);
    EXPECT_TRUE(p.visible);
    EXPECT_GT(p.distance, 6.0f);
    EXPECT_LT(p.distance, 8.0f);
}

TEST(CoopNameTagLayout, resolves_2d_overlap_by_distance_and_priority_lifting) {
    // Same priority (0), different distances -> nearer keeps baseline, farther lifts upward.
    std::vector<CoopNameTagLayoutItem> samePriority {
        {0, 640.0f, 300.0f, 120.0f, 20.0f, 15.0f, 0, false},
        {1, 640.0f, 300.0f, 120.0f, 20.0f, 5.0f, 0, false},
    };
    resolveCoopNameTagOverlaps(samePriority, 1280.0f, 720.0f);
    EXPECT_FALSE(samePriority[0].suppressed);
    EXPECT_FALSE(samePriority[1].suppressed);
    EXPECT_FLOAT_EQ(samePriority[1].screenY, 300.0f);
    EXPECT_LT(samePriority[0].screenY, samePriority[1].screenY);
    EXPECT_LE(samePriority[0].screenY + 10.0f + 3.0f, samePriority[1].screenY - 10.0f + 1e-4f);

    // Higher priority (2, PvP/interact) keeps baseline even when farther away.
    std::vector<CoopNameTagLayoutItem> mixedPriority {
        {0, 640.0f, 300.0f, 120.0f, 20.0f, 15.0f, 2, false},
        {1, 640.0f, 300.0f, 120.0f, 20.0f, 5.0f, 0, false},
    };
    resolveCoopNameTagOverlaps(mixedPriority, 1280.0f, 720.0f);
    EXPECT_FALSE(mixedPriority[0].suppressed);
    EXPECT_FALSE(mixedPriority[1].suppressed);
    EXPECT_FLOAT_EQ(mixedPriority[0].screenY, 300.0f);
    EXPECT_LT(mixedPriority[1].screenY, mixedPriority[0].screenY);
}

TEST(CoopNameTagLayout, suppresses_excess_dense_crowd_while_preserving_leader_and_revivables) {
    // 6 identical overlapping regular NPCs at 640,300 -> nearest 4 stack cleanly, 5th/6th suppressed.
    std::vector<CoopNameTagLayoutItem> crowd;
    for (size_t i = 0; i < 6; ++i) {
        crowd.push_back({i, 640.0f, 300.0f, 140.0f, 20.0f, 2.0f + 2.0f * static_cast<float>(i), 0, false});
    }
    resolveCoopNameTagOverlaps(crowd, 1280.0f, 720.0f);

    int visibleRegular = 0;
    int suppressedRegular = 0;
    std::vector<float> visibleYs;
    for (const auto &item : crowd) {
        if (item.suppressed) {
            ++suppressedRegular;
        } else {
            ++visibleRegular;
            visibleYs.push_back(item.screenY);
        }
    }
    EXPECT_EQ(4, visibleRegular);
    EXPECT_EQ(2, suppressedRegular);
    std::sort(visibleYs.begin(), visibleYs.end());
    for (size_t i = 1; i < visibleYs.size(); ++i) {
        EXPECT_GE(visibleYs[i] - visibleYs[i - 1], 22.99f);
    }

    // Priority >= 3 (party leader / revivable teammate) is never suppressed even beyond lift cap,
    // and off-edge anchors clamp inside the safe margin.
    std::vector<CoopNameTagLayoutItem> crowdedLeaders {
        {0, 640.0f, 300.0f, 140.0f, 20.0f, 2.0f, 3, false},
        {1, 640.0f, 300.0f, 140.0f, 20.0f, 4.0f, 3, false},
        {2, 640.0f, 300.0f, 140.0f, 20.0f, 6.0f, 3, false},
        {3, 640.0f, 300.0f, 140.0f, 20.0f, 8.0f, 3, false},
        {4, 640.0f, 300.0f, 140.0f, 20.0f, 10.0f, 3, false},
        {5, 2.0f, 4.0f, 100.0f, 20.0f, 12.0f, 3, false},
    };
    resolveCoopNameTagOverlaps(crowdedLeaders, 1280.0f, 720.0f);
    for (const auto &item : crowdedLeaders) {
        EXPECT_FALSE(item.suppressed);
    }
    EXPECT_FLOAT_EQ(crowdedLeaders[5].screenX, 58.0f);
    EXPECT_FLOAT_EQ(crowdedLeaders[5].screenY, 34.0f);
}

TEST(CoopNameTagLayout, handles_fractional_height_ulp_boundary_and_negative_max_lift_steps) {
    // Regression: fractional 720p lineHeight (23.04f) near 75.5201f caused float32
    // `(lowestCollidingTop - halfH - gapY) + halfH + gapY` to round 1 ULP above `pb.top`
    // and stall until suppression.
    std::vector<CoopNameTagLayoutItem> ulpStack {
        {0, 640.0f, 75.5201f + 11.52f, 120.0f, 23.04f, 4.0f, 0, false},
        {1, 640.0f, 75.5201f + 11.52f, 120.0f, 23.04f, 8.0f, 0, false},
        {2, 640.0f, 267.5201f, 120.0f, 23.04f, 5.0f, 0, false},
        {3, 640.0f, 267.5201f, 120.0f, 23.04f, 10.0f, 0, false},
    };
    resolveCoopNameTagOverlaps(ulpStack, 1280.0f, 720.0f);
    for (const auto &item : ulpStack) {
        EXPECT_FALSE(item.suppressed);
    }
    EXPECT_LE(ulpStack[1].screenY + 11.52f + 3.0f, ulpStack[0].screenY - 11.52f);
    EXPECT_LE(ulpStack[3].screenY + 11.52f + 3.0f, ulpStack[2].screenY - 11.52f);

    // Negative maxLiftSteps must clamp to 0 and suppress overlap rather than skipping collision checks.
    std::vector<CoopNameTagLayoutItem> noLift {
        {0, 640.0f, 300.0f, 120.0f, 20.0f, 3.0f, 0, false},
        {1, 640.0f, 300.0f, 120.0f, 20.0f, 6.0f, 0, false},
    };
    resolveCoopNameTagOverlaps(noLift, 1280.0f, 720.0f, 3.0f, 8.0f, 24.0f, 48.0f, -2);
    EXPECT_FALSE(noLift[0].suppressed);
    EXPECT_TRUE(noLift[1].suppressed);
}

TEST(CoopNameTagLayout, advances_los_ray_origin_past_wall_rest_position) {
    const glm::vec3 cam(10.0f, 0.0f, 2.0f);
    const glm::vec3 target(15.0f, 0.0f, 2.0f);
    const glm::vec3 nudged = advanceCoopNameTagLosOrigin(cam, target, 0.15f);
    EXPECT_NEAR(10.15f, nudged.x, 1e-5f);
    EXPECT_FLOAT_EQ(0.0f, nudged.y);
    EXPECT_FLOAT_EQ(2.0f, nudged.z);

    // Short segment clamps to 25% of length; zero-length is NaN-safe.
    const glm::vec3 shortNudged = advanceCoopNameTagLosOrigin(cam, cam + glm::vec3(0.4f, 0.0f, 0.0f), 0.15f);
    EXPECT_NEAR(10.10f, shortNudged.x, 1e-5f);
    const glm::vec3 zeroNudged = advanceCoopNameTagLosOrigin(cam, cam, 0.15f);
    EXPECT_FLOAT_EQ(cam.x, zeroNudged.x);
    EXPECT_FLOAT_EQ(cam.y, zeroNudged.y);
    EXPECT_FLOAT_EQ(cam.z, zeroNudged.z);
}

} // namespace
