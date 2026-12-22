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
#include <memory>
#include <vector>

#include <glm/gtc/matrix_transform.hpp>

#include "reone/graphics/animation.h"
#include "reone/graphics/context.h"
#include "reone/graphics/model.h"
#include "reone/graphics/modelnode.h"
#include "reone/graphics/options.h"
#include "reone/graphics/walkmesh.h"
#include "reone/scene/footplant.h"
#include "reone/scene/graph.h"
#include "reone/scene/interp.h"
#include "reone/scene/node/model.h"
#include "reone/scene/node/walkmesh.h"
#include "reone/system/threadutil.h"

#include "../fixtures/audio.h"
#include "../fixtures/graphics.h"
#include "../fixtures/resource.h"
#include "../fixtures/scene.h"

using namespace reone;
using namespace reone::audio;
using namespace reone::graphics;
using namespace reone::resource;
using namespace reone::scene;

namespace {

constexpr float kDt = 1.0f / 30.0f;

struct ScopedNoGpuMode {
    bool previous;
    explicit ScopedNoGpuMode(bool enabled) :
        previous(graphics::isNoGpuMode()) {
        graphics::setNoGpuMode(enabled);
    }
    ~ScopedNoGpuMode() {
        graphics::setNoGpuMode(previous);
    }
};

std::shared_ptr<Animation> makeIdleAnim(const std::string &name) {
    auto animRoot = std::make_shared<ModelNode>(0, "rootdummy", glm::vec3(0.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), false, nullptr);
    animRoot->vectorTracks()[ControllerTypes::position].add(0.0f, glm::vec3(0.0f));
    animRoot->vectorTracks()[ControllerTypes::position].add(1.0f, glm::vec3(0.0f));
    return std::make_shared<Animation>(name, 1.0f, 0.0f, "rootdummy", animRoot, std::vector<Animation::Event>());
}

std::shared_ptr<Model> makeBipedModel(const std::string &name = "biped_test", bool mixedCaseFeet = false) {
    auto root = std::make_shared<ModelNode>(0, "root_node", glm::vec3(0.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, nullptr);
    auto rootDummy = std::make_shared<ModelNode>(1, "rootdummy", glm::vec3(0.0f, 0.0f, 1.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, root.get());
    auto pelvis = std::make_shared<ModelNode>(2, "pelvis_g", glm::vec3(0.0f, 0.0f, 0.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, rootDummy.get());

    auto lThigh = std::make_shared<ModelNode>(3, "lthigh_g", glm::vec3(-0.12f, 0.0f, -0.10f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, pelvis.get());
    auto lShin = std::make_shared<ModelNode>(4, "lshin_g", glm::vec3(0.0f, 0.0f, -0.40f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, lThigh.get());
    auto lFoot = std::make_shared<ModelNode>(5, mixedCaseFeet ? "LFoot_g" : "lfoot_g", glm::vec3(0.0f, 0.0f, -0.40f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, lShin.get());
    auto lToe = std::make_shared<ModelNode>(6, "lfootT_g", glm::vec3(0.0f, 0.10f, -0.06f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, lFoot.get());

    auto rThigh = std::make_shared<ModelNode>(7, "rthigh_g", glm::vec3(0.12f, 0.0f, -0.10f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, pelvis.get());
    auto rShin = std::make_shared<ModelNode>(8, "rshin_g", glm::vec3(0.0f, 0.0f, -0.40f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, rThigh.get());
    auto rFoot = std::make_shared<ModelNode>(9, mixedCaseFeet ? "RFoot_g" : "rfoot_g", glm::vec3(0.0f, 0.0f, -0.40f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, rShin.get());
    auto rToe = std::make_shared<ModelNode>(10, "rfootT_g", glm::vec3(0.0f, 0.10f, -0.06f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, rFoot.get());

    lFoot->addChild(lToe);
    lShin->addChild(lFoot);
    lThigh->addChild(lShin);
    pelvis->addChild(lThigh);

    rFoot->addChild(rToe);
    rShin->addChild(rFoot);
    rThigh->addChild(rShin);
    pelvis->addChild(rThigh);

    rootDummy->addChild(pelvis);
    root->addChild(rootDummy);

    std::vector<std::shared_ptr<Animation>> anims {
        makeIdleAnim("default"),
        makeIdleAnim("pause1"),
        makeIdleAnim("kneel"),
        makeIdleAnim("meditate"),
    };
    auto mdl = std::make_shared<Model>(name, 0, root, std::move(anims), "", 1.0f);
    mdl->init();
    return mdl;
}

std::shared_ptr<Model> makeAstromechModel() {
    auto root = std::make_shared<ModelNode>(0, "c_drdastro", glm::vec3(0.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, nullptr);
    auto body = std::make_shared<ModelNode>(1, "body", glm::vec3(0.0f, 0.0f, 0.50f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, root.get());
    auto footL = std::make_shared<ModelNode>(2, "FootL", glm::vec3(-0.26f, 0.0f, -0.45f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, body.get());
    auto footR = std::make_shared<ModelNode>(3, "FootR", glm::vec3(0.26f, 0.0f, -0.45f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, body.get());
    body->addChild(footL);
    body->addChild(footR);
    root->addChild(body);
    auto mdl = std::make_shared<Model>("c_drdastro", 0, root, std::vector<std::shared_ptr<Animation>> {makeIdleAnim("default")}, "", 1.0f);
    mdl->init();
    return mdl;
}

std::shared_ptr<Walkmesh> makePlaneWalkmesh(float slopeDegX, float baseZ = 0.0f) {
    float tanSlope = std::tan(glm::radians(slopeDegX));
    glm::vec3 n = glm::normalize(glm::vec3(-tanSlope, 0.0f, 1.0f));
    float s = 4.0f;
    auto wm = std::make_shared<Walkmesh>();
    wm->vertices = {
        glm::vec3(-s, -s, baseZ + (-s) * tanSlope),
        glm::vec3(s, -s, baseZ + (s) * tanSlope),
        glm::vec3(s, s, baseZ + (s) * tanSlope),
        glm::vec3(-s, s, baseZ + (-s) * tanSlope),
    };
    wm->faces = {{0, 1, 2}, {0, 2, 3}};
    wm->normals = {n, n};
    wm->materials = {0, 0};
    return wm;
}

struct FootPlantSceneFixture {
    GraphicsOptions graphicsOpt;
    MockRenderPipelineFactory pipelineFactory;
    TestGraphicsModule graphicsModule;
    TestAudioModule audioModule;
    TestResourceModule resourceModule;
    std::unique_ptr<SceneGraph> scene;

    FootPlantSceneFixture() {
        markMainThread();
        interp::resetForTest();
        graphicsModule.init();
        audioModule.init();
        resourceModule.init();
        scene = std::make_unique<SceneGraph>(
            "footplant_test",
            pipelineFactory,
            graphicsOpt,
            graphicsModule.services(),
            audioModule.services(),
            resourceModule.services());
        scene->setWalkableSurfaces({0});
        scene->setWalkcheckSurfaces({0});
    }

    std::shared_ptr<WalkmeshSceneNode> addWalkmesh(Walkmesh &wm) {
        auto node = std::make_shared<WalkmeshSceneNode>(
            wm,
            *scene,
            graphicsModule.services(),
            audioModule.services(),
            resourceModule.services());
        scene->addRoot(node);
        return node;
    }

    ~FootPlantSceneFixture() {
        if (scene) {
            scene->clear();
        }
        interp::resetForTest();
    }
};

} // namespace

TEST(FootPlantTest, TwoBoneIKAnalyticalAccuracyAndKneePole) {
    const glm::vec3 hip(-0.12f, 0.0f, 0.90f);
    const glm::vec3 knee(-0.12f, 0.01f, 0.50f);
    const glm::vec3 ankle(-0.12f, 0.0f, 0.10f);
    const float l1 = glm::distance(hip, knee);
    const float l2 = glm::distance(knee, ankle);

    const glm::vec3 target(-0.12f, 0.0f, 0.30f);
    const glm::vec3 poleHint(0.0f, 1.0f, 0.0f);
    const TwoBoneLegSolveResult ik = solveTwoBoneLegIK(hip, knee, ankle, target, poleHint);

    ASSERT_TRUE(ik.valid);
    EXPECT_NEAR(glm::distance(hip, ik.desiredKnee), l1, 1e-4f);
    EXPECT_NEAR(glm::distance(ik.desiredKnee, ik.clampedTarget), l2, 1e-4f);
    EXPECT_NEAR(glm::distance(ik.clampedTarget, target), 0.0f, 1e-3f);
    EXPECT_GT(ik.desiredKnee.y, hip.y + 0.05f);

    const glm::vec3 solvedKnee = hip + ik.thighWorldDelta * (knee - hip);
    const glm::vec3 totalDelta = ik.shinWorldDelta * (ik.thighWorldDelta * (ankle - knee));
    const glm::vec3 solvedAnkle = solvedKnee + totalDelta;
    EXPECT_NEAR(glm::distance(solvedKnee, ik.desiredKnee), 0.0f, 1e-4f);
    EXPECT_NEAR(glm::distance(solvedAnkle, target), 0.0f, 1e-3f);

    // Over-extended target clamps cleanly inside reach instead of failing or returning NaN.
    const TwoBoneLegSolveResult stretched = solveTwoBoneLegIK(hip, knee, ankle, glm::vec3(-0.12f, 0.0f, -1.0f), poleHint);
    ASSERT_TRUE(stretched.valid);
    EXPECT_NEAR(glm::distance(hip, stretched.clampedTarget), (l1 + l2) * 0.995f, 1e-3f);

    // Non-finite and degenerate inputs reject safely.
    float nan = std::numeric_limits<float>::quiet_NaN();
    EXPECT_FALSE(solveTwoBoneLegIK(glm::vec3(nan, 0.0f, 0.9f), knee, ankle, target, poleHint).valid);
    EXPECT_FALSE(solveTwoBoneLegIK(hip, hip, ankle, target, poleHint).valid);
}

TEST(FootPlantTest, BipedalRigDetectionAndNonBipedBypass) {
    FootPlantSceneFixture fx;
    auto wm = makePlaneWalkmesh(30.0f);
    auto walkNode = fx.addWalkmesh(*wm);

    auto bipedModel = makeBipedModel("biped_mixed", true);
    auto bipedNode = fx.scene->newModel(*bipedModel, ModelUsage::Creature);
    bipedNode->init();
    const BipedalLegRig rig = resolveBipedalLegRig(*bipedNode);
    EXPECT_TRUE(rig.valid);
    EXPECT_NE(rig.pelvis, nullptr);
    EXPECT_NE(rig.lToe, nullptr);
    EXPECT_NE(rig.rToe, nullptr);

    auto droidModel = makeAstromechModel();
    auto droidNode = fx.scene->newModel(*droidModel, ModelUsage::Creature);
    droidNode->init();
    EXPECT_FALSE(resolveBipedalLegRig(*droidNode).valid);

    droidNode->update(kDt);
    EXPECT_FALSE(droidNode->footPlantState().active);
    EXPECT_FALSE(droidNode->footPlantState().rig.valid);

    // GUI and Placeable usages must also skip foot planting cleanly.
    auto guiBiped = fx.scene->newModel(*bipedModel, ModelUsage::GUI);
    guiBiped->init();
    guiBiped->update(kDt);
    EXPECT_FALSE(guiBiped->footPlantState().active);
    EXPECT_FALSE(guiBiped->footPlantState().rigResolved);
}

TEST(FootPlantTest, SlopedWalkmeshPlantsBothFeetAndLowersPelvis) {
    ScopedNoGpuMode gpuOn(false);
    FootPlantSceneFixture fx;
    auto slopeWm = makePlaneWalkmesh(30.0f, 0.0f);
    auto walkNode = fx.addWalkmesh(*slopeWm);

    auto bipedModel = makeBipedModel("biped_slope");
    auto charNode = fx.scene->newModel(*bipedModel, ModelUsage::Creature);
    charNode->init();
    charNode->setLocalTransform(glm::mat4(1.0f));

    for (int i = 0; i < 20; ++i) {
        charNode->update(kDt);
    }

    const FootPlantState &st = charNode->footPlantState();
    ASSERT_TRUE(st.active);
    ASSERT_TRUE(st.eligible);
    EXPECT_TRUE(st.leftGroundHit);
    EXPECT_TRUE(st.rightGroundHit);
    EXPECT_LT(st.appliedPelvisOffsetZ, -0.04f);

    const BipedalLegRig &rig = st.rig;
    float tan30 = std::tan(glm::radians(30.0f));
    glm::vec3 lFootWorld = rig.lFoot->origin();
    glm::vec3 rFootWorld = rig.rFoot->origin();
    float lMidX = rig.lToe ? glm::mix(lFootWorld.x, rig.lToe->origin().x, 0.35f) : lFootWorld.x;
    float rMidX = rig.rToe ? glm::mix(rFootWorld.x, rig.rToe->origin().x, 0.35f) : rFootWorld.x;
    float expectedLZ = lMidX * tan30 + rig.restLeftAnkleHeight;
    float expectedRZ = rMidX * tan30 + rig.restRightAnkleHeight;

    EXPECT_NEAR(lFootWorld.z, expectedLZ, 0.015f);
    EXPECT_NEAR(rFootWorld.z, expectedRZ, 0.015f);
    EXPECT_GT(rig.lShin->origin().y, rig.lThigh->origin().y + 0.02f);

    // Swap walkmesh to flat ground and settle: pelvis offset must decay back to 0 without residual bone offsets.
    fx.scene->removeRoot(*walkNode);
    auto flatWm = makePlaneWalkmesh(0.0f, 0.0f);
    auto flatNode = fx.addWalkmesh(*flatWm);
    for (int i = 0; i < 30; ++i) {
        charNode->update(kDt);
    }
    EXPECT_LT(std::abs(charNode->footPlantState().pelvisOffsetZ), 1e-3f);
}

TEST(FootPlantTest, SeatedCutsceneAndOffWalkmeshDecaySmoothlyToZero) {
    ScopedNoGpuMode gpuOn(false);
    FootPlantSceneFixture fx;
    auto slopeWm = makePlaneWalkmesh(30.0f, 0.0f);
    auto walkNode = fx.addWalkmesh(*slopeWm);

    auto bipedModel = makeBipedModel("biped_decay");
    auto charNode = fx.scene->newModel(*bipedModel, ModelUsage::Creature);
    charNode->init();
    for (int i = 0; i < 20; ++i) {
        charNode->update(kDt);
    }
    const float peakPelvis = std::abs(charNode->footPlantState().pelvisOffsetZ);
    ASSERT_GT(peakPelvis, 0.04f);

    // 1. Seated/kneeling clip triggers monotonic smooth decay (not an abrupt 1-frame snap).
    charNode->playAnimation("kneel", nullptr, AnimationProperties::fromFlags(AnimationFlags::loop));
    charNode->update(kDt);
    const float afterOneFrame = std::abs(charNode->footPlantState().pelvisOffsetZ);
    EXPECT_LT(afterOneFrame, peakPelvis);
    EXPECT_GT(afterOneFrame, 0.01f);
    for (int i = 0; i < 20; ++i) {
        charNode->update(kDt);
    }
    EXPECT_LT(std::abs(charNode->footPlantState().pelvisOffsetZ), 1e-3f);

    // Re-settle on slope, then play a cutscene-retargeted clip.
    charNode->playAnimation("default", nullptr, AnimationProperties::fromFlags(AnimationFlags::loop));
    for (int i = 0; i < 20; ++i) {
        charNode->update(kDt);
    }
    ASSERT_GT(std::abs(charNode->footPlantState().pelvisOffsetZ), 0.04f);
    charNode->playAnimation(
        "pause1",
        nullptr,
        AnimationProperties::fromFlags(AnimationFlags::loop | AnimationFlags::retargetRoot));
    for (int i = 0; i < 20; ++i) {
        charNode->update(kDt);
    }
    EXPECT_LT(std::abs(charNode->footPlantState().pelvisOffsetZ), 1e-3f);

    // 2. Return to idle on slope, then move model well off walkmesh vertically -> decays cleanly to 0.
    charNode->playAnimation("default", nullptr, AnimationProperties::fromFlags(AnimationFlags::loop));
    for (int i = 0; i < 20; ++i) {
        charNode->update(kDt);
    }
    ASSERT_GT(std::abs(charNode->footPlantState().pelvisOffsetZ), 0.04f);
    charNode->setLocalTransform(glm::translate(glm::mat4(1.0f), glm::vec3(0.0f, 0.0f, 1.0f)));
    for (int i = 0; i < 20; ++i) {
        charNode->update(kDt);
    }
    EXPECT_LT(std::abs(charNode->footPlantState().pelvisOffsetZ), 1e-3f);
}

TEST(FootPlantTest, NoAccumulativeDriftOnUnkeyedBonesAndSetModelReset) {
    ScopedNoGpuMode gpuOn(false);
    FootPlantSceneFixture fx;
    auto slopeWm = makePlaneWalkmesh(25.0f, 0.0f);
    auto walkNode = fx.addWalkmesh(*slopeWm);

    auto bipedModel = makeBipedModel("biped_drift");
    auto charNode = fx.scene->newModel(*bipedModel, ModelUsage::Creature);
    charNode->init();

    for (int i = 0; i < 30; ++i) {
        charNode->update(kDt);
    }
    const glm::vec3 lFootAt30 = charNode->footPlantState().rig.lFoot->origin();
    for (int i = 0; i < 90; ++i) {
        charNode->update(kDt);
    }
    const glm::vec3 lFootAt120 = charNode->footPlantState().rig.lFoot->origin();
    EXPECT_NEAR(glm::distance(lFootAt30, lFootAt120), 0.0f, 1e-3f);

    // Replacing the model clears cached rig pointers and smoothed state cleanly without crashing.
    auto altModel = makeBipedModel("biped_alt");
    charNode->setModel(*altModel);
    EXPECT_FALSE(charNode->footPlantState().rigResolved);
    EXPECT_EQ(charNode->footPlantState().rig.pelvis, nullptr);
    charNode->update(kDt);
    EXPECT_TRUE(charNode->footPlantState().rigResolved);
    EXPECT_TRUE(charNode->footPlantState().rig.valid);
}

TEST(FootPlantTest, HeadlessNoGpuModeSkipsFootPlanting) {
    FootPlantSceneFixture fx;
    auto slopeWm = makePlaneWalkmesh(30.0f, 0.0f);
    auto walkNode = fx.addWalkmesh(*slopeWm);

    auto bipedModel = makeBipedModel("biped_nogpu");
    auto charNode = fx.scene->newModel(*bipedModel, ModelUsage::Creature);
    charNode->init();

    const glm::mat4 prePelvis = charNode->getNodeByName("pelvis_g")->localTransform();
    const glm::mat4 preLThigh = charNode->getNodeByName("lthigh_g")->localTransform();
    {
        ScopedNoGpuMode noGpu(true);
        for (int i = 0; i < 10; ++i) {
            charNode->update(kDt);
        }
    }
    EXPECT_FALSE(charNode->footPlantState().active);
    EXPECT_FALSE(charNode->footPlantState().rigResolved);
    EXPECT_EQ(charNode->getNodeByName("pelvis_g")->localTransform(), prePelvis);
    EXPECT_EQ(charNode->getNodeByName("lthigh_g")->localTransform(), preLThigh);
}
