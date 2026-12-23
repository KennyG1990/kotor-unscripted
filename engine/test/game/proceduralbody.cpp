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

#include <gtest/gtest.h>

#include <cmath>
#include <limits>

#include <glm/gtc/constants.hpp>
#include <glm/trigonometric.hpp>

#include "reone/game/proceduralbody.h"
#include "reone/graphics/animation.h"
#include "reone/graphics/model.h"
#include "reone/graphics/modelnode.h"
#include "reone/graphics/options.h"
#include "reone/scene/graph.h"
#include "reone/scene/node/model.h"
#include "reone/scene/proceduralbody.h"
#include "reone/system/threadutil.h"

#include "../fixtures/audio.h"
#include "../fixtures/graphics.h"
#include "../fixtures/resource.h"
#include "../fixtures/scene.h"

using namespace reone;
using namespace reone::audio;
using namespace reone::game;
using namespace reone::graphics;
using namespace reone::resource;
using namespace reone::scene;

TEST(ProceduralBodyKinematicsTest, GazeTracksTargetWith30_70SplitAndClampsAt65Yaw35Pitch) {
    ProceduralBodyTrackState state;
    ProceduralKinematicInput in;
    in.creatureId = 42;
    in.position = glm::vec3(0.0f);
    in.eyePosition = glm::vec3(0.0f, 0.0f, 1.55f);
    in.facingRad = 0.0f; // facing +Y
    in.dt = 0.05f;
    in.hasGazeTarget = true;
    in.gazeSource = ProceduralGazeSource::Combat;
    in.gazeTargetId = 7;

    // 1. Target 40 deg to the character's LEFT (-X, +Y).
    const float angle40 = glm::radians(40.0f);
    in.gazeTargetPoint = glm::vec3(-4.0f * std::sin(angle40), 4.0f * std::cos(angle40), 1.55f);
    ProceduralBodyPose pose;
    for (int i = 0; i < 60; ++i) {
        pose = stepProceduralBodyKinematics(state, in);
    }
    EXPECT_NEAR(12.0f, glm::degrees(pose.torsoYawRad), 0.3f);
    EXPECT_NEAR(28.0f, glm::degrees(pose.headYawRad), 0.3f);
    EXPECT_NEAR(40.0f, glm::degrees(pose.torsoYawRad + pose.headYawRad), 0.4f);

    // 2. Extreme target 90 deg RIGHT (+X) and 60 deg UP: clamps at -65 deg yaw and +35 deg pitch.
    in.gazeTargetPoint = glm::vec3(3.0f, 0.0f, 1.55f + 3.0f * std::tan(glm::radians(60.0f)));
    for (int i = 0; i < 80; ++i) {
        pose = stepProceduralBodyKinematics(state, in);
    }
    const float totalYaw = glm::degrees(pose.torsoYawRad + pose.headYawRad);
    const float totalPitch = glm::degrees(pose.torsoPitchRad + pose.headPitchRad);
    EXPECT_NEAR(-65.0f, totalYaw, 1.0f);
    EXPECT_LE(std::abs(totalYaw), kProceduralMaxGazeYawDeg + 1e-3f);
    EXPECT_LE(std::abs(totalPitch), kProceduralMaxGazePitchDeg + 1e-3f);
    EXPECT_GT(totalPitch, 25.0f);

    // 3. Behind-spine nearby mover (> 105 deg) yields zero gaze override.
    in.gazeSource = ProceduralGazeSource::NearbyMover;
    in.gazeTargetPoint = glm::vec3(0.0f, -4.0f, 1.55f);
    for (int i = 0; i < 80; ++i) {
        pose = stepProceduralBodyKinematics(state, in);
    }
    EXPECT_NEAR(0.0f, glm::degrees(pose.torsoYawRad), 0.3f);
    EXPECT_NEAR(0.0f, glm::degrees(pose.headYawRad), 0.3f);
}

TEST(ProceduralBodyKinematicsTest, TurnBankingLeansIntoLeftAndRightTurnsWithin8Deg) {
    ProceduralBodyTrackState leftState;
    ProceduralKinematicInput leftIn;
    leftIn.creatureId = 100;
    leftIn.dt = 0.02f;
    leftIn.facingRad = 0.0f;

    // Sprint forward while turning LEFT (+dFacing > 0 -> forward=(-sin(f), cos(f))).
    ProceduralBodyPose leftPose;
    const float speed = 4.2f;
    const float turnRateRad = glm::radians(160.0f); // fast curve left
    for (int i = 0; i < 30; ++i) {
        leftIn.facingRad += turnRateRad * leftIn.dt;
        const glm::vec3 fwd(-std::sin(leftIn.facingRad), std::cos(leftIn.facingRad), 0.0f);
        leftIn.position += fwd * (speed * leftIn.dt);
        leftIn.eyePosition = leftIn.position + glm::vec3(0.0f, 0.0f, 1.55f);
        leftPose = stepProceduralBodyKinematics(leftState, leftIn);
    }
    EXPECT_LT(leftState.lastBankRollDeg, -1.0f) << "left turn must lean left (-X roll)";
    EXPECT_GE(leftState.lastBankRollDeg, -kProceduralMaxBankRollDeg - 1e-4f);
    EXPECT_GT(glm::degrees(leftPose.headRollRad), 0.0f) << "head gently counter-rolls toward horizon";

    // Sprint forward while turning RIGHT (-dFacing < 0).
    ProceduralBodyTrackState rightState;
    ProceduralKinematicInput rightIn;
    rightIn.creatureId = 101;
    rightIn.dt = 0.02f;
    rightIn.facingRad = 0.0f;
    for (int i = 0; i < 30; ++i) {
        rightIn.facingRad -= turnRateRad * rightIn.dt;
        const glm::vec3 fwd(-std::sin(rightIn.facingRad), std::cos(rightIn.facingRad), 0.0f);
        rightIn.position += fwd * (speed * rightIn.dt);
        rightIn.eyePosition = rightIn.position + glm::vec3(0.0f, 0.0f, 1.55f);
        stepProceduralBodyKinematics(rightState, rightIn);
    }
    EXPECT_GT(rightState.lastBankRollDeg, 1.0f) << "right turn must lean right (+X roll)";
    EXPECT_LE(rightState.lastBankRollDeg, kProceduralMaxBankRollDeg + 1e-4f);

    // Stationary pivot (speed == 0) must not bank sideways.
    ProceduralBodyTrackState idleSpinState;
    ProceduralKinematicInput idleSpinIn;
    idleSpinIn.creatureId = 102;
    idleSpinIn.dt = 0.02f;
    for (int i = 0; i < 20; ++i) {
        idleSpinIn.facingRad += glm::radians(90.0f) * idleSpinIn.dt;
        stepProceduralBodyKinematics(idleSpinState, idleSpinIn);
    }
    EXPECT_NEAR(0.0f, idleSpinState.lastBankRollDeg, 1e-4f);
}

TEST(ProceduralBodyKinematicsTest, StartStopPitchImpulseSpringsAndStaysWithin6Deg) {
    ProceduralBodyTrackState state;
    ProceduralKinematicInput in;
    in.creatureId = 200;
    in.dt = 0.02f;
    in.facingRad = 0.0f;

    // 1. Sudden launch from rest to 4.5 m/s sprint: torso leans forward (negative pitch about +X).
    float minLaunchPitch = 0.0f;
    for (int i = 0; i < 25; ++i) {
        in.position.y += 4.5f * in.dt;
        in.eyePosition = in.position + glm::vec3(0.0f, 0.0f, 1.55f);
        stepProceduralBodyKinematics(state, in);
        minLaunchPitch = std::min(minLaunchPitch, state.lastImpulsePitchDeg);
        EXPECT_LE(std::abs(state.lastImpulsePitchDeg), kProceduralMaxAccelPitchDeg + 1e-4f);
    }
    EXPECT_LT(minLaunchPitch, -2.0f) << "accelerating into sprint should pitch torso forward";

    // Settle steady run, then sudden halt: triggers positive rebound impulse <= 6 deg.
    for (int i = 0; i < 40; ++i) {
        in.position.y += 4.5f * in.dt;
        in.eyePosition = in.position + glm::vec3(0.0f, 0.0f, 1.55f);
        stepProceduralBodyKinematics(state, in);
    }
    float maxStopPitch = -10.0f;
    for (int i = 0; i < 30; ++i) {
        // position stops moving
        stepProceduralBodyKinematics(state, in);
        maxStopPitch = std::max(maxStopPitch, state.lastImpulsePitchDeg);
        EXPECT_LE(std::abs(state.lastImpulsePitchDeg), kProceduralMaxAccelPitchDeg + 1e-4f);
    }
    EXPECT_GT(maxStopPitch, 0.5f) << "sudden stop should rebound pitch upright briefly";

    // Settle back near 0 and check teleport warp guard (> 2.5 m jump produces zero spike).
    for (int i = 0; i < 50; ++i) {
        stepProceduralBodyKinematics(state, in);
    }
    in.position.y += 12.0f;
    in.eyePosition = in.position + glm::vec3(0.0f, 0.0f, 1.55f);
    stepProceduralBodyKinematics(state, in);
    EXPECT_NEAR(0.0f, state.lastImpulsePitchDeg, 1e-4f);
}

TEST(ProceduralBodyKinematicsTest, BreathingCadenceOscillatesSubtlyAndFasterInCombat) {
    ProceduralBodyTrackState idleState;
    ProceduralKinematicInput idleIn;
    idleIn.creatureId = 300;
    idleIn.dt = 0.05f;
    idleIn.inCombat = false;

    float minIdle = 10.0f;
    float maxIdle = -10.0f;
    for (int i = 0; i < 80; ++i) {
        stepProceduralBodyKinematics(idleState, idleIn);
        minIdle = std::min(minIdle, idleState.lastBreathPitchDeg);
        maxIdle = std::max(maxIdle, idleState.lastBreathPitchDeg);
    }
    EXPECT_LT(minIdle, -0.5f);
    EXPECT_GT(maxIdle, 0.5f);
    EXPECT_LE(std::max(std::abs(minIdle), std::abs(maxIdle)), 0.8f);

    ProceduralBodyTrackState combatState;
    ProceduralKinematicInput combatIn = idleIn;
    combatIn.inCombat = true;
    float maxCombat = 0.0f;
    for (int i = 0; i < 80; ++i) {
        stepProceduralBodyKinematics(combatState, combatIn);
        maxCombat = std::max(maxCombat, std::abs(combatState.lastBreathPitchDeg));
    }
    EXPECT_GT(maxCombat, 1.0f);
    EXPECT_LE(maxCombat, 1.3f);
}

TEST(ProceduralBodyKinematicsTest, CutsceneKnockdownForcePushAndDeadBlendWeightToZero) {
    ProceduralBodyTrackState state;
    ProceduralKinematicInput in;
    in.creatureId = 400;
    in.dt = 0.05f;
    in.position = glm::vec3(0.0f);
    in.eyePosition = glm::vec3(0.0f, 0.0f, 1.55f);
    in.hasGazeTarget = true;
    in.gazeSource = ProceduralGazeSource::Combat;
    in.gazeTargetPoint = glm::vec3(-4.0f, 4.0f, 1.55f);

    ProceduralBodyPose pose;
    for (int i = 0; i < 20; ++i) {
        pose = stepProceduralBodyKinematics(state, in);
    }
    EXPECT_FLOAT_EQ(1.0f, pose.weight);
    EXPECT_TRUE(pose.isActive());

    // Enter knockdown / cutscene / dead state: weight smoothly decays to 0.0.
    in.suppressed = true;
    pose = stepProceduralBodyKinematics(state, in);
    EXPECT_LT(pose.weight, 1.0f);
    EXPECT_GT(pose.weight, 0.0f) << "transition should blend smoothly rather than popping in one frame";

    for (int i = 0; i < 20; ++i) {
        pose = stepProceduralBodyKinematics(state, in);
    }
    EXPECT_FLOAT_EQ(0.0f, pose.weight);
    EXPECT_FALSE(pose.isActive());
}

TEST(ProceduralBodyKinematicsTest, AnimationSuppressionTokenMatchesCutsceneKnockdownSitKneelSleep) {
    EXPECT_TRUE(isProceduralSuppressedAnimation("cut01"));
    EXPECT_TRUE(isProceduralSuppressedAnimation("STUNT_WALK"));
    EXPECT_TRUE(isProceduralSuppressedAnimation("dead"));
    EXPECT_TRUE(isProceduralSuppressedAnimation("kdbck"));
    EXPECT_TRUE(isProceduralSuppressedAnimation("knockdown"));
    EXPECT_TRUE(isProceduralSuppressedAnimation("kneel"));
    EXPECT_TRUE(isProceduralSuppressedAnimation("choke"));
    EXPECT_TRUE(isProceduralSuppressedAnimation("whirlwind"));
    EXPECT_TRUE(isProceduralSuppressedAnimation("sleep"));
    EXPECT_TRUE(isProceduralSuppressedAnimation("sitloop"));

    EXPECT_FALSE(isProceduralSuppressedAnimation("pause1"));
    EXPECT_FALSE(isProceduralSuppressedAnimation("walk"));
    EXPECT_FALSE(isProceduralSuppressedAnimation("run"));
    EXPECT_FALSE(isProceduralSuppressedAnimation("tlknorm"));
    EXPECT_FALSE(isProceduralSuppressedAnimation("g1r1"));
}

TEST(ProceduralBodyKinematicsTest, NonFiniteGazeTargetDoesNotPoisonSmoothedState) {
    ProceduralBodyTrackState state;
    ProceduralKinematicInput in;
    in.creatureId = 500;
    in.dt = 0.05f;
    in.position = glm::vec3(0.0f);
    in.eyePosition = glm::vec3(0.0f, 0.0f, 1.55f);
    in.facingRad = 0.0f;
    in.hasGazeTarget = true;
    in.gazeSource = ProceduralGazeSource::Combat;
    in.gazeTargetId = 7;

    // Seed NaN in x only while z is finite (previously clamped(NaN) poisoned state).
    const float qnan = std::numeric_limits<float>::quiet_NaN();
    const float inf = std::numeric_limits<float>::infinity();
    in.gazeTargetPoint = glm::vec3(qnan, 3.0f, 2.5f);
    ProceduralBodyPose pose = stepProceduralBodyKinematics(state, in);
    EXPECT_EQ(ProceduralGazeSource::None, state.lastGazeSource);
    EXPECT_TRUE(std::isfinite(state.smoothedTorsoYawDeg));
    EXPECT_TRUE(std::isfinite(state.smoothedHeadYawDeg));
    EXPECT_TRUE(std::isfinite(state.smoothedTorsoPitchDeg));
    EXPECT_TRUE(std::isfinite(state.smoothedHeadPitchDeg));
    EXPECT_FLOAT_EQ(0.0f, state.smoothedHeadYawDeg);
    EXPECT_FLOAT_EQ(0.0f, pose.torsoYawRad);
    EXPECT_FLOAT_EQ(0.0f, pose.headYawRad);
    EXPECT_FLOAT_EQ(0.0f, state.smoothedTorsoPitchDeg);
    EXPECT_FLOAT_EQ(0.0f, state.smoothedHeadPitchDeg);
    EXPECT_NEAR(glm::radians(-0.35f * state.lastBreathPitchDeg), pose.headPitchRad, 1e-6f);

    // Infinite Z also safely rejected.
    in.gazeTargetPoint = glm::vec3(1.0f, 2.0f, inf);
    stepProceduralBodyKinematics(state, in);
    EXPECT_EQ(ProceduralGazeSource::None, state.lastGazeSource);
    EXPECT_FLOAT_EQ(0.0f, state.smoothedHeadPitchDeg);

    // Subsequent finite target recovers smoothly.
    in.gazeTargetPoint = glm::vec3(-4.0f, 4.0f, 1.55f);
    for (int i = 0; i < 40; ++i) {
        pose = stepProceduralBodyKinematics(state, in);
    }
    EXPECT_EQ(ProceduralGazeSource::Combat, state.lastGazeSource);
    EXPECT_GT(glm::degrees(pose.headYawRad), 20.0f);
}

TEST(ProceduralBodyKinematicsTest, GazeTargetPriorityCombatOverConversationOverNearbyAndHysteresis) {
    uint32_t tracked = 0;
    const glm::vec3 selfPos(0.0f);
    const ProceduralGazeCandidate combat {10, glm::vec3(-4.0f, 4.0f, 0.0f), glm::vec3(-4.0f, 4.0f, 1.55f), true};
    const ProceduralGazeCandidate conv {20, glm::vec3(3.0f, 3.0f, 0.0f), glm::vec3(3.0f, 3.0f, 1.55f), false};
    const std::vector<ProceduralGazeCandidate> nearby {
        {1, glm::vec3(0.0f, 2.0f, 0.0f), glm::vec3(0.0f, 2.0f, 1.55f), true},
        {30, glm::vec3(0.0f, 5.0f, 0.0f), glm::vec3(0.0f, 5.0f, 1.55f), true},
        {31, glm::vec3(0.0f, 4.8f, 0.0f), glm::vec3(0.0f, 4.8f, 1.55f), true},
        {32, glm::vec3(0.0f, 1.5f, 0.0f), glm::vec3(0.0f, 1.5f, 1.55f), false}, // stationary ignored
        {33, glm::vec3(0.0f, -2.0f, 0.0f), glm::vec3(0.0f, -2.0f, 1.55f), true}, // behind >105 deg ignored
    };

    // 1. Combat wins over conversation & nearby.
    ProceduralGazeChoice c1 = selectProceduralGazeTarget(1, selfPos, 0.0f, combat, conv, nearby, tracked);
    EXPECT_TRUE(c1.hasTarget);
    EXPECT_EQ(ProceduralGazeSource::Combat, c1.source);
    EXPECT_EQ(10u, c1.targetId);

    // 2. Out-of-range combat (>20 m) falls through to conversation.
    ProceduralGazeCandidate farCombat {11, glm::vec3(0.0f, 25.0f, 0.0f), glm::vec3(0.0f, 25.0f, 1.55f), true};
    ProceduralGazeChoice c2 = selectProceduralGazeTarget(1, selfPos, 0.0f, farCombat, conv, nearby, tracked);
    EXPECT_EQ(ProceduralGazeSource::Conversation, c2.source);
    EXPECT_EQ(20u, c2.targetId);

    // 3. Nearby picks closer moving actor (31 @ 4.8 m), then hysteresis keeps 31 even when 30 closes to 4.6 m.
    ProceduralGazeChoice c3 = selectProceduralGazeTarget(1, selfPos, 0.0f, std::nullopt, std::nullopt, nearby, tracked);
    EXPECT_EQ(ProceduralGazeSource::NearbyMover, c3.source);
    EXPECT_EQ(31u, c3.targetId);
    EXPECT_EQ(31u, tracked);

    std::vector<ProceduralGazeCandidate> nearbyCloser {
        {30, glm::vec3(0.0f, 4.6f, 0.0f), glm::vec3(0.0f, 4.6f, 1.55f), true},
        {31, glm::vec3(0.0f, 4.8f, 0.0f), glm::vec3(0.0f, 4.8f, 1.55f), true},
    };
    ProceduralGazeChoice c4 = selectProceduralGazeTarget(1, selfPos, 0.0f, std::nullopt, std::nullopt, nearbyCloser, tracked);
    EXPECT_EQ(31u, c4.targetId) << "0.5 m hysteresis should hold current tracked target";
}

TEST(ProceduralBodyKinematicsTest, LayeredTalkDoesNotMaskSuppressedBaseChannel) {
    markMainThread();
    GraphicsOptions graphicsOpt;
    MockRenderPipelineFactory pipelineFactory;
    TestGraphicsModule graphicsModule;
    TestAudioModule audioModule;
    TestResourceModule resourceModule;
    graphicsModule.init();
    audioModule.init();
    resourceModule.init();
    auto scene = std::make_unique<SceneGraph>("test_supp", pipelineFactory, graphicsOpt, graphicsModule.services(), audioModule.services(), resourceModule.services());

    auto root = std::make_shared<ModelNode>(0, "rootdummy", glm::vec3(0.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, nullptr);
    std::vector<std::shared_ptr<Animation>> anims {
        std::make_shared<Animation>("pause1", 1.0f, 0.0f, "rootdummy", nullptr, std::vector<Animation::Event>()),
        std::make_shared<Animation>("kneel", 1.0f, 0.0f, "rootdummy", nullptr, std::vector<Animation::Event>()),
        std::make_shared<Animation>("cut010l", 1.0f, 0.0f, "rootdummy", nullptr, std::vector<Animation::Event>()),
        std::make_shared<Animation>("talk", 1.0f, 0.0f, "rootdummy", nullptr, std::vector<Animation::Event>())};
    auto mdl = std::make_unique<Model>("test_human", 0, root, anims, "", 1.0f);
    mdl->init();
    auto node = scene->newModel(*mdl, ModelUsage::Creature);
    node->init();

    // Base idle + layered talk is NOT suppressed.
    node->playAnimation("pause1", nullptr, AnimationProperties::fromFlags(AnimationFlags::loop));
    node->playAnimation("talk", nullptr, AnimationProperties::fromFlags(AnimationFlags::loopOverlay | AnimationFlags::layer));
    EXPECT_EQ("talk", node->activeAnimationName());
    EXPECT_FALSE(isProceduralSuppressedModel(*node));

    // Base kneel + layered talk (DialogCamera while kneeling) MUST remain suppressed!
    node->playAnimation("kneel", nullptr, AnimationProperties::fromFlags(AnimationFlags::loop));
    EXPECT_EQ("talk", node->activeAnimationName());
    EXPECT_TRUE(isProceduralSuppressedModel(*node));

    // Overlay talk on top of loopOverlay cut010l MUST also remain suppressed.
    node->removeLayers();
    node->playAnimation("cut010l", nullptr, AnimationProperties::fromFlags(AnimationFlags::loopOverlay));
    node->playAnimation("talk", nullptr, AnimationProperties::fromFlags(AnimationFlags::loopOverlay));
    EXPECT_EQ(2u, node->animationChannels().size());
    EXPECT_EQ("talk", node->activeAnimationName());
    EXPECT_TRUE(isProceduralSuppressedModel(*node));
}
