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

#include "reone/graphics/animation.h"
#include "reone/graphics/material.h"
#include "reone/graphics/mesh.h"
#include "reone/graphics/model.h"
#include "reone/graphics/modelnode.h"
#include "reone/graphics/options.h"
#include "reone/graphics/texture.h"
#include "reone/scene/bodymarks.h"
#include "reone/scene/graph.h"
#include "reone/scene/node/mesh.h"
#include "reone/scene/node/model.h"
#include "reone/scene/render/pass.h"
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

using testing::_;
using testing::Return;

namespace {

class BodyMarkCapturePass : public IRenderPass {
public:
    MaterialType lastType {MaterialType::OpaqueModel};
    int lastNumBodyMarks {0};
    Material::BodyMarkData lastFirstMark {};

    void record(const Material &material) {
        lastType = material.type;
        lastNumBodyMarks = material.numBodyMarks;
        if (material.numBodyMarks > 0) {
            lastFirstMark = material.bodyMarks[0];
        } else {
            lastFirstMark = {};
        }
    }

    void draw(Mesh &, Material &material, const glm::mat4 &, const glm::mat4 &) override { record(material); }
    void drawSkinned(Mesh &, Material &material, const glm::mat4 &, const glm::mat4 &, const std::vector<glm::mat4> &) override { record(material); }
    void drawDangly(Mesh &, Material &material, const glm::mat4 &, const glm::mat4 &, const std::vector<glm::vec4> &) override { record(material); }
    void drawSaber(Mesh &, Material &material, const glm::mat4 &, const glm::mat4 &, const glm::vec4 &) override { record(material); }
    void drawBillboard(Texture &, const glm::vec4 &, const glm::mat4 &, const glm::mat4 &, std::optional<float>) override {}
    void drawParticles(Texture &, FaceCullMode, bool, float, const glm::ivec2 &, const std::vector<ParticleInstance> &) override {}
    void drawProjectedBeam(Mesh &, const glm::mat4 &, const glm::mat4 &, const glm::vec4 &) override {}
    void drawGrass(float, float, Texture &, std::optional<std::reference_wrapper<Texture>> &, const std::vector<GrassInstance> &) override {}
    void drawAABB(const std::vector<glm::vec4> &) override {}
    void drawImage(Texture &, const glm::ivec2 &, const glm::ivec2 &, glm::vec4, glm::mat3x4, ImageAlphaMode) override {}
};

std::shared_ptr<Mesh> makeTestBoxMesh() {
    Mesh::VertexLayout layout;
    layout.stride = 3 * sizeof(float);
    layout.offPosition = 0;
    std::vector<float> vertices {
        -0.25f, -0.25f, 0.0f,
        0.25f, 0.25f, 1.5f,
        0.25f, -0.25f, 0.0f,
    };
    return std::make_shared<Mesh>(std::move(vertices), layout, std::vector<Mesh::Face>());
}

} // namespace

TEST(BodyMarksTest, RingBufferCapsAt4AndRecyclesOldest) {
    BodyHitMarkBuffer buf;
    for (int i = 0; i < 10; ++i) {
        const bool added = buf.add(
            "torso_g",
            glm::vec3(static_cast<float>(i), 0.1f, 0.0f),
            glm::vec3(0.0f, 1.0f, 0.0f),
            glm::vec3(1.0f, 0.0f, 0.0f),
            0.18f,
            0.036f);
        EXPECT_TRUE(added);
    }
    ASSERT_EQ(buf.size(), kMaxBodyHitMarks);
    EXPECT_EQ(kMaxBodyHitMarks, 4u);
    EXPECT_FLOAT_EQ(buf.marks().front().localPos.x, 6.0f);
    EXPECT_FLOAT_EQ(buf.marks().back().localPos.x, 9.0f);
}

TEST(BodyMarksTest, CoolingCurveProgressesMoltenToCharToExpiry) {
    const auto fresh = evaluateBodyHitMarkAppearance(0.0f, kBodyHitMarkLifetime);
    const auto midCool = evaluateBodyHitMarkAppearance(1.5f, kBodyHitMarkLifetime);
    const auto cooled = evaluateBodyHitMarkAppearance(3.0f, kBodyHitMarkLifetime);
    const auto late = evaluateBodyHitMarkAppearance(5.0f, kBodyHitMarkLifetime);

    EXPECT_GT(fresh.glowAlpha, 0.9f);
    EXPECT_GT(fresh.glowColor.g, midCool.glowColor.g);
    EXPECT_GT(fresh.glowAlpha, midCool.glowAlpha);
    EXPECT_FLOAT_EQ(cooled.glowAlpha, 0.0f);
    EXPECT_GT(cooled.charAlpha, 0.6f);
    EXPECT_LT(late.charAlpha, cooled.charAlpha);
    EXPECT_GT(late.charAlpha, 0.0f);

    BodyHitMarkBuffer buf;
    ASSERT_TRUE(buf.add("torso_g", {0.0f, 0.1f, 0.0f}, {0.0f, 1.0f, 0.0f}, {1.0f, 0.0f, 0.0f}, 0.18f, 0.036f));
    buf.update(3.0f);
    EXPECT_EQ(buf.size(), 1u);
    buf.update(2.6f);
    EXPECT_EQ(buf.size(), 0u);
}

TEST(BodyMarksTest, RejectsInvalidAndNonFiniteInputs) {
    BodyHitMarkBuffer buf;
    const float qnan = std::numeric_limits<float>::quiet_NaN();
    const float inf = std::numeric_limits<float>::infinity();

    EXPECT_FALSE(buf.add("torso_g", {qnan, 0.0f, 0.0f}, {0.0f, 1.0f, 0.0f}, {1.0f, 0.0f, 0.0f}, 0.18f, 0.04f));
    EXPECT_FALSE(buf.add("torso_g", {0.0f, 0.0f, 0.0f}, {0.0f, inf, 0.0f}, {1.0f, 0.0f, 0.0f}, 0.18f, 0.04f));
    EXPECT_FALSE(buf.add("torso_g", {0.0f, 0.0f, 0.0f}, {0.0f, 0.0f, 0.0f}, {1.0f, 0.0f, 0.0f}, 0.18f, 0.04f));
    EXPECT_FALSE(buf.add("torso_g", {0.0f, 0.0f, 0.0f}, {0.0f, 1.0f, 0.0f}, {1.0f, 0.0f, 0.0f}, 0.18f, 0.04f, 1.0f, BodyHitMarkKind::Slash, 0.0f));
    EXPECT_TRUE(buf.empty());
}

TEST(BodyMarksTest, BoneLocalAnchoringFollowsBoneTransform) {
    markMainThread();
    GraphicsOptions graphicsOpt;
    MockRenderPipelineFactory pipelineFactory;
    TestGraphicsModule graphicsModule;
    TestAudioModule audioModule;
    TestResourceModule resourceModule;
    graphicsModule.init();
    audioModule.init();
    resourceModule.init();
    SceneGraph scene("test", pipelineFactory, graphicsOpt, graphicsModule.services(), audioModule.services(), resourceModule.services());

    auto rootNode = std::make_shared<ModelNode>(0, "root_node", glm::vec3(0.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, nullptr);
    auto torsoNode = std::make_shared<ModelNode>(1, "torso_g", glm::vec3(0.0f, 0.0f, 1.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, rootNode.get());
    rootNode->addChild(torsoNode);

    Model model("human", MdlClassification::character, rootNode, {}, "", 1.0f);
    auto creature = scene.newModel(model, ModelUsage::Creature);
    creature->update(0.0f);

    ASSERT_TRUE(creature->addBodyHitMarkWorld(
        glm::vec3(0.0f, 0.14f, 1.05f),
        glm::vec3(0.0f, 1.0f, 0.0f),
        glm::vec3(1.0f, 0.0f, 0.0f),
        BodyHitMarkKind::Slash,
        1.0f,
        "torso_g"));

    auto initialEval = creature->evaluateBodyHitMarks();
    ASSERT_EQ(initialEval.size(), 1u);
    EXPECT_NEAR(initialEval[0].worldPos.x, 0.0f, 1e-4f);
    EXPECT_NEAR(initialEval[0].worldPos.y, 0.14f, 1e-4f);
    EXPECT_NEAR(initialEval[0].worldPos.z, 1.05f, 1e-4f);

    auto *torsoSceneNode = creature->getNodeByName("torso_g");
    ASSERT_NE(torsoSceneNode, nullptr);
    torsoSceneNode->setLocalTransform(
        glm::translate(glm::vec3(1.0f, 2.0f, 1.25f)) *
        glm::rotate(glm::mat4(1.0f), glm::half_pi<float>(), glm::vec3(0.0f, 0.0f, 1.0f)));
    creature->update(0.0f);

    auto movedEval = creature->evaluateBodyHitMarks();
    ASSERT_EQ(movedEval.size(), 1u);
    EXPECT_NEAR(movedEval[0].worldPos.x, 0.86f, 1e-4f);
    EXPECT_NEAR(movedEval[0].worldPos.y, 2.0f, 1e-4f);
    EXPECT_NEAR(movedEval[0].worldPos.z, 1.30f, 1e-4f);
    EXPECT_NEAR(movedEval[0].worldNormal.x, -1.0f, 1e-4f);
    EXPECT_NEAR(movedEval[0].worldNormal.y, 0.0f, 1e-4f);
    EXPECT_NEAR(movedEval[0].worldTangent.x, 0.0f, 1e-4f);
    EXPECT_NEAR(movedEval[0].worldTangent.y, 1.0f, 1e-4f);
}

TEST(BodyMarksTest, RapidFlurryCyclesZonesAndIsolatesTargets) {
    markMainThread();
    GraphicsOptions graphicsOpt;
    MockRenderPipelineFactory pipelineFactory;
    TestGraphicsModule graphicsModule;
    TestAudioModule audioModule;
    TestResourceModule resourceModule;
    graphicsModule.init();
    audioModule.init();
    resourceModule.init();
    SceneGraph scene("test", pipelineFactory, graphicsOpt, graphicsModule.services(), audioModule.services(), resourceModule.services());

    auto makeCreature = [&](const std::string &name) {
        auto root = std::make_shared<ModelNode>(0, name + "_root", glm::vec3(0.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, nullptr);
        root->addChild(std::make_shared<ModelNode>(1, "torsoUpr_g", glm::vec3(0.0f, 0.0f, 1.25f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, root.get()));
        root->addChild(std::make_shared<ModelNode>(2, "torso_g", glm::vec3(0.0f, 0.0f, 1.05f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, root.get()));
        root->addChild(std::make_shared<ModelNode>(3, "rbicep_g", glm::vec3(0.18f, 0.0f, 1.32f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, root.get()));
        root->addChild(std::make_shared<ModelNode>(4, "lbicep_g", glm::vec3(-0.18f, 0.0f, 1.32f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, root.get()));
        auto model = std::make_shared<Model>(name, MdlClassification::character, root, std::vector<std::shared_ptr<Animation>>(), "", 1.0f);
        auto node = scene.newModel(*model, ModelUsage::Creature);
        node->update(0.0f);
        return std::pair {model, node};
    };

    auto [modelA, creatureA] = makeCreature("a");
    auto [modelB, creatureB] = makeCreature("b");

    for (int i = 0; i < 6; ++i) {
        EXPECT_TRUE(creatureA->addBodyHitMark(i % 2 == 0 ? BodyHitMarkKind::Slash : BodyHitMarkKind::Blaster));
    }
    EXPECT_TRUE(creatureB->addBodyHitMark(BodyHitMarkKind::Blaster));

    EXPECT_EQ(creatureA->bodyHitMarks().size(), kMaxBodyHitMarks);
    EXPECT_EQ(creatureB->bodyHitMarks().size(), 1u);
    auto evalA = creatureA->evaluateBodyHitMarks();
    ASSERT_EQ(evalA.size(), kMaxBodyHitMarks);
    EXPECT_GT(glm::length(evalA[0].worldPos - evalA[1].worldPos), 0.02f);
}

TEST(BodyMarksTest, StealthTransparencyAndForceSightSuppressMaterialBodyMarks) {
    markMainThread();
    GraphicsOptions graphicsOpt;
    MockRenderPipelineFactory pipelineFactory;
    TestGraphicsModule graphicsModule;
    TestAudioModule audioModule;
    TestResourceModule resourceModule;
    graphicsModule.init();
    audioModule.init();
    resourceModule.init();

    auto tex = std::make_shared<Texture>("opaque_body", TextureType::TwoDim, Texture::Properties());
    tex->setPixelFormat(PixelFormat::BGR8);
    auto shellTex = std::make_shared<Texture>("fx_tex_stealth", TextureType::TwoDim, Texture::Properties());
    shellTex->setPixelFormat(PixelFormat::RGBA8);
    EXPECT_CALL(resourceModule.textures(), get(_, _)).WillRepeatedly(Return(tex));

    SceneGraph scene("test", pipelineFactory, graphicsOpt, graphicsModule.services(), audioModule.services(), resourceModule.services());
    auto rootNode = std::make_shared<ModelNode>(0, "root_node", glm::vec3(0.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, nullptr);

    auto bodyMesh = std::make_shared<ModelNode::TriangleMesh>();
    bodyMesh->render = true;
    bodyMesh->diffuseMap = "opaque_body";
    bodyMesh->mesh = makeTestBoxMesh();
    auto torsoNode = std::make_shared<ModelNode>(1, "torso_g", glm::vec3(0.0f, 0.0f, 1.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, rootNode.get());
    torsoNode->setMesh(bodyMesh);
    rootNode->addChild(torsoNode);

    auto eyeMesh = std::make_shared<ModelNode::TriangleMesh>();
    eyeMesh->render = true;
    eyeMesh->diffuseMap = "opaque_body";
    eyeMesh->mesh = makeTestBoxMesh();
    auto eyeNode = std::make_shared<ModelNode>(2, "eyeLA", glm::vec3(0.0f, 0.0f, 1.6f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, rootNode.get());
    eyeNode->setMesh(eyeMesh);
    rootNode->addChild(eyeNode);

    Model model("stealth_check", MdlClassification::character, rootNode, {}, "", 1.0f);
    auto creature = scene.newModel(model, ModelUsage::Creature);
    creature->update(0.0f);
    ASSERT_TRUE(creature->addBodyHitMark(BodyHitMarkKind::Slash, 1.0f));

    auto &bodySceneMesh = *static_cast<MeshSceneNode *>(creature->getNodeByName("torso_g"));
    auto &eyeSceneMesh = *static_cast<MeshSceneNode *>(creature->getNodeByName("eyeLA"));
    BodyMarkCapturePass pass;

    // 1. Normal opaque creature receives the body mark.
    bodySceneMesh.render(pass);
    EXPECT_EQ(pass.lastType, MaterialType::OpaqueModel);
    EXPECT_EQ(pass.lastNumBodyMarks, 1);

    // 2. Eyeballs never receive body scorch marks.
    eyeSceneMesh.render(pass);
    EXPECT_EQ(pass.lastNumBodyMarks, 0);

    // 3. Stealth bumped-out shell suppresses body marks cleanly.
    creature->setBumpedOutShell(shellTex, 0.01f);
    bodySceneMesh.render(pass);
    EXPECT_EQ(pass.lastNumBodyMarks, 0);
    creature->clearBumpedOutShell();
    bodySceneMesh.render(pass);
    EXPECT_EQ(pass.lastNumBodyMarks, 1);

    // 4. Cloak / opacity overlay < 0.99 switches to transparent OIT and suppresses body marks.
    creature->setBodyOverlays({}, 0.35f);
    bodySceneMesh.render(pass);
    EXPECT_EQ(pass.lastType, MaterialType::TransparentModel);
    EXPECT_EQ(pass.lastNumBodyMarks, 0);
    creature->setBodyOverlays({}, 1.0f);

    // 5. Fade alpha < 0.99 suppresses body marks.
    creature->setFadeAlpha(0.5f);
    bodySceneMesh.render(pass);
    EXPECT_EQ(pass.lastNumBodyMarks, 0);
    creature->setFadeAlpha(1.0f);

    // 6. Force Sight suppresses body marks.
    VideoEffect forceSight;
    forceSight.forceSight = true;
    scene.setVideoEffect(forceSight);
    bodySceneMesh.render(pass);
    EXPECT_EQ(pass.lastNumBodyMarks, 0);
    scene.setVideoEffect(std::nullopt);

    // 7. Re-setting the model clears active body marks so stale bone anchors never persist.
    creature->setModel(model);
    EXPECT_TRUE(creature->bodyHitMarks().empty());
}
