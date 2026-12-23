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

#include <gtest/gtest.h>
#include <glm/gtc/matrix_transform.hpp>

#include "reone/graphics/animation.h"
#include "reone/graphics/material.h"
#include "reone/graphics/mesh.h"
#include "reone/graphics/model.h"
#include "reone/graphics/modelnode.h"
#include "reone/graphics/options.h"
#include "reone/graphics/texture.h"
#include "reone/graphics/types.h"
#include "reone/graphics/uniforms.h"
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

// Minimal creature-usage model with an arbitrary number of mesh nodes, built
// through the production scene graph so that MeshSceneNode::init and the
// setMainTexture propagation path are the real ones.
struct MeshFixture {
    GraphicsOptions graphicsOpt;
    MockRenderPipelineFactory pipelineFactory;
    TestGraphicsModule graphicsModule;
    TestAudioModule audioModule;
    TestResourceModule resourceModule;
    std::unique_ptr<SceneGraph> scene;
    std::shared_ptr<ModelNode> rootNode;
    std::vector<std::shared_ptr<ModelNode::TriangleMesh>> meshes;
    std::unique_ptr<Model> model;
    std::shared_ptr<ModelSceneNode> node;
    std::shared_ptr<Texture> texture;

    MeshFixture() {
        graphicsModule.init();
        audioModule.init();
        resourceModule.init();
        scene = std::make_unique<SceneGraph>("test", pipelineFactory, graphicsOpt,
                                             graphicsModule.services(),
                                             audioModule.services(),
                                             resourceModule.services());
        rootNode = std::make_shared<ModelNode>(0, "root_node", glm::vec3(0.0f),
                                               glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, nullptr);
        texture = std::make_shared<Texture>("some_texture", TextureType::TwoDim, Texture::Properties());
        EXPECT_CALL(resourceModule.textures(), get(_, _)).WillRepeatedly(Return(texture));
    }

    // Appends a mesh node to the model root. An empty diffuseMap models the K2
    // creature bodies that defer their skin to appearance.2da.
    std::shared_ptr<ModelNode::TriangleMesh> addMesh(int number,
                                                     const std::string &name,
                                                     const std::string &diffuseMap,
                                                     bool render = true) {
        auto mesh = std::make_shared<ModelNode::TriangleMesh>();
        mesh->render = render;
        mesh->diffuseMap = diffuseMap;
        auto meshNode = std::make_shared<ModelNode>(number, name, glm::vec3(0.0f),
                                                    glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, rootNode.get());
        meshNode->setMesh(mesh);
        rootNode->addChild(meshNode);
        meshes.push_back(mesh);
        return mesh;
    }

    void build() {
        model = std::make_unique<Model>("some_model", 0, rootNode,
                                        std::vector<std::shared_ptr<Animation>>(), "", 1.0f);
        node = std::make_shared<ModelSceneNode>(*model, ModelUsage::Creature, *scene,
                                                graphicsModule.services(),
                                                audioModule.services(),
                                                resourceModule.services());
        node->init();
    }

    MeshSceneNode &meshNode(const std::string &name) {
        auto sceneNode = node->getNodeByName(name);
        return *static_cast<MeshSceneNode *>(sceneNode);
    }
};

} // namespace

TEST(MeshSceneNode, should_render_mesh_with_embedded_diffuse_texture) {
    // given
    MeshFixture fixture;
    fixture.addMesh(1, "body_g", "c_mk1_drd");
    fixture.build();

    // when
    auto &mesh = fixture.meshNode("body_g");

    // then
    EXPECT_TRUE(mesh.shouldRender());
}

TEST(MeshSceneNode, should_cull_mesh_without_any_diffuse_texture) {
    // given
    MeshFixture fixture;
    fixture.addMesh(1, "body_g", "");
    fixture.build();

    // when
    auto &mesh = fixture.meshNode("body_g");

    // then
    EXPECT_FALSE(mesh.shouldRender());
}

TEST(MeshSceneNode, should_render_mesh_whose_diffuse_texture_is_supplied_at_runtime) {
    // given
    MeshFixture fixture;
    fixture.addMesh(1, "body_g", "");
    fixture.build();
    auto &mesh = fixture.meshNode("body_g");
    ASSERT_FALSE(mesh.shouldRender());

    // when
    fixture.node->setMainTexture(fixture.texture.get());

    // then
    EXPECT_TRUE(mesh.shouldRender());
}

TEST(MeshSceneNode, should_cull_mesh_with_render_flag_off_despite_runtime_texture) {
    // given
    MeshFixture fixture;
    fixture.addMesh(1, "body_g", "", false);
    fixture.build();

    // when
    fixture.node->setMainTexture(fixture.texture.get());

    // then
    EXPECT_FALSE(fixture.meshNode("body_g").shouldRender());
}

TEST(MeshSceneNode, should_cull_aabb_mesh_despite_runtime_texture) {
    // given
    MeshFixture fixture;
    auto mesh = fixture.addMesh(1, "walkmesh_g", "");
    mesh->aabbTree = std::make_shared<ModelNode::AABBTree>();
    fixture.build();

    // when
    fixture.node->setMainTexture(fixture.texture.get());

    // then
    EXPECT_FALSE(fixture.meshNode("walkmesh_g").shouldRender());
}

TEST(MeshSceneNode, should_propagate_runtime_texture_to_every_mesh_of_a_model) {
    // given
    MeshFixture fixture;
    fixture.addMesh(1, "torso_g", "n_rodian01");
    fixture.addMesh(2, "head_g", "");
    fixture.build();
    ASSERT_TRUE(fixture.meshNode("torso_g").shouldRender());
    ASSERT_FALSE(fixture.meshNode("head_g").shouldRender());

    // when
    fixture.node->setMainTexture(fixture.texture.get());

    // then
    EXPECT_TRUE(fixture.meshNode("torso_g").shouldRender());
    EXPECT_TRUE(fixture.meshNode("head_g").shouldRender());
}

namespace {

std::shared_ptr<Mesh> makeBoxMesh(float halfExtent) {
    Mesh::VertexLayout layout;
    layout.stride = 3 * sizeof(float);
    layout.offPosition = 0;
    std::vector<float> vertices {
        -halfExtent, -halfExtent, -halfExtent,
        halfExtent, halfExtent, halfExtent,
        halfExtent, -halfExtent, -halfExtent,
    };
    return std::make_shared<Mesh>(std::move(vertices), layout, std::vector<Mesh::Face>());
}

std::shared_ptr<Texture> makeNamedTexture(const std::string &name) {
    return std::make_shared<Texture>(name, TextureType::TwoDim, Texture::Properties());
}

} // namespace

TEST(MeshSceneNode, is_skybox_matches_large_unlightmapped_sky_texture) {
    MeshFixture fixture;
    auto skyTex = makeNamedTexture("lda_sky0001");
    ON_CALL(fixture.resourceModule.textures(), get("lda_sky0001", _)).WillByDefault(Return(skyTex));
    EXPECT_CALL(fixture.resourceModule.textures(), get("lda_sky0001", _)).WillRepeatedly(Return(skyTex));
    auto mesh = fixture.addMesh(1, "sky_g", "lda_sky0001");
    mesh->mesh = makeBoxMesh(100.0f);
    fixture.build();

    EXPECT_TRUE(fixture.meshNode("sky_g").isSkybox());
}

TEST(MeshSceneNode, is_skybox_rejects_skylines_small_holos_and_lightmapped_geometry) {
    MeshFixture fixture;
    auto tarisSkyline = makeNamedTexture("lts_bsky01");
    auto eboHolo = makeNamedTexture("leh_dantsky01");
    auto validSky = makeNamedTexture("lda_sky0001");
    auto lmTex = makeNamedTexture("m14aa_lm0");
    EXPECT_CALL(fixture.resourceModule.textures(), get("lts_bsky01", _)).WillRepeatedly(Return(tarisSkyline));
    EXPECT_CALL(fixture.resourceModule.textures(), get("leh_dantsky01", _)).WillRepeatedly(Return(eboHolo));
    EXPECT_CALL(fixture.resourceModule.textures(), get("lda_sky0001", _)).WillRepeatedly(Return(validSky));
    EXPECT_CALL(fixture.resourceModule.textures(), get("m14aa_lm0", _)).WillRepeatedly(Return(lmTex));

    auto skyline = fixture.addMesh(1, "skyline_g", "lts_bsky01");
    skyline->mesh = makeBoxMesh(100.0f);

    auto holo = fixture.addMesh(2, "holo_g", "leh_dantsky01");
    holo->mesh = makeBoxMesh(100.0f);

    auto smallMesh = fixture.addMesh(3, "small_g", "lda_sky0001");
    smallMesh->mesh = makeBoxMesh(5.0f);

    auto lightmapped = fixture.addMesh(4, "lit_g", "lda_sky0001");
    lightmapped->mesh = makeBoxMesh(100.0f);
    lightmapped->lightmap = "m14aa_lm0";

    auto explicitBg = fixture.addMesh(5, "bgflag_g", "lda_sky0001");
    explicitBg->mesh = makeBoxMesh(5.0f);
    explicitBg->backgroundGeometry = true;

    fixture.build();

    EXPECT_FALSE(fixture.meshNode("skyline_g").isSkybox());
    EXPECT_FALSE(fixture.meshNode("holo_g").isSkybox());
    EXPECT_FALSE(fixture.meshNode("small_g").isSkybox());
    EXPECT_FALSE(fixture.meshNode("lit_g").isSkybox());
    EXPECT_TRUE(fixture.meshNode("bgflag_g").isSkybox());
}

TEST(MeshSceneNode, is_skybox_handles_k2_skyboxes_and_rejects_k2_bg_terrain_and_space) {
    MeshFixture fixture;
    for (const char *name : {"tel_sb05", "dxn_sb05", "nar_sky1", "mal_sky05", "dan_grass07", "dxn_treeline2", "dxn_clif2", "per_stars", "tel_plan"}) {
        auto tex = makeNamedTexture(name);
        EXPECT_CALL(fixture.resourceModule.textures(), get(std::string(name), _)).WillRepeatedly(Return(tex));
    }

    auto telSky = fixture.addMesh(1, "tel_sky_g", "tel_sb05");
    telSky->mesh = makeBoxMesh(100.0f);
    telSky->backgroundGeometry = true;

    auto dxnSky = fixture.addMesh(2, "dxn_sky_g", "dxn_sb05");
    dxnSky->mesh = makeBoxMesh(100.0f);
    dxnSky->backgroundGeometry = true;

    auto narSky = fixture.addMesh(3, "nar_sky_g", "nar_sky1");
    narSky->mesh = makeBoxMesh(100.0f);
    narSky->backgroundGeometry = true;

    auto malSky = fixture.addMesh(4, "mal_sky_g", "mal_sky05");
    malSky->mesh = makeBoxMesh(100.0f);
    malSky->backgroundGeometry = false;

    auto danGrassBg = fixture.addMesh(5, "dan_grass_g", "dan_grass07");
    danGrassBg->mesh = makeBoxMesh(100.0f);
    danGrassBg->backgroundGeometry = true;

    auto dxnTreesBg = fixture.addMesh(6, "dxn_trees_g", "dxn_treeline2");
    dxnTreesBg->mesh = makeBoxMesh(100.0f);
    dxnTreesBg->backgroundGeometry = true;

    auto dxnCliffBg = fixture.addMesh(7, "dxn_clif_g", "dxn_clif2");
    dxnCliffBg->mesh = makeBoxMesh(100.0f);
    dxnCliffBg->backgroundGeometry = true;

    auto perStarsBg = fixture.addMesh(8, "per_stars_g", "per_stars");
    perStarsBg->mesh = makeBoxMesh(100.0f);
    perStarsBg->backgroundGeometry = true;

    auto telPlanetBg = fixture.addMesh(9, "tel_plan_g", "tel_plan");
    telPlanetBg->mesh = makeBoxMesh(100.0f);
    telPlanetBg->backgroundGeometry = true;

    fixture.build();

    EXPECT_TRUE(fixture.meshNode("tel_sky_g").isSkybox());
    EXPECT_TRUE(fixture.meshNode("dxn_sky_g").isSkybox());
    EXPECT_TRUE(fixture.meshNode("nar_sky_g").isSkybox());
    EXPECT_TRUE(fixture.meshNode("mal_sky_g").isSkybox());
    EXPECT_FALSE(fixture.meshNode("dan_grass_g").isSkybox());
    EXPECT_FALSE(fixture.meshNode("dxn_trees_g").isSkybox());
    EXPECT_FALSE(fixture.meshNode("dxn_clif_g").isSkybox());
    EXPECT_FALSE(fixture.meshNode("per_stars_g").isSkybox());
    EXPECT_FALSE(fixture.meshNode("tel_plan_g").isSkybox());
}

namespace {

class ShadowRecordingPass : public IRenderPass {
public:
    int drawCalls {0};
    int drawSkinnedCalls {0};
    int drawDanglyCalls {0};
    MaterialType lastMaterialType {MaterialType::OpaqueModel};

    void draw(Mesh &, Material &material, const glm::mat4 &, const glm::mat4 &) override {
        ++drawCalls;
        lastMaterialType = material.type;
    }
    void drawSkinned(Mesh &, Material &material, const glm::mat4 &, const glm::mat4 &, const std::vector<glm::mat4> &) override {
        ++drawSkinnedCalls;
        lastMaterialType = material.type;
    }
    void drawDangly(Mesh &, Material &material, const glm::mat4 &, const glm::mat4 &, const std::vector<glm::vec4> &) override {
        ++drawDanglyCalls;
        lastMaterialType = material.type;
    }
    void drawSaber(Mesh &, Material &, const glm::mat4 &, const glm::mat4 &, const glm::vec4 &) override {}
    void drawBillboard(Texture &, const glm::vec4 &, const glm::mat4 &, const glm::mat4 &, std::optional<float>) override {}
    void drawParticles(Texture &, FaceCullMode, bool, float, const glm::ivec2 &, const std::vector<ParticleInstance> &) override {}
    void drawProjectedBeam(Mesh &, const glm::mat4 &, const glm::mat4 &, const glm::vec4 &) override {}
    void drawGrass(float, float, Texture &, std::optional<std::reference_wrapper<Texture>> &, const std::vector<GrassInstance> &) override {}
    void drawAABB(const std::vector<glm::vec4> &) override {}
    void drawImage(Texture &, const glm::ivec2 &, const glm::ivec2 &, glm::vec4, glm::mat3x4, ImageAlphaMode) override {}
};

} // namespace

TEST(MeshSceneNode, creature_skinned_and_dangly_meshes_cast_shadows_while_proxies_and_sabers_do_not) {
    MeshFixture fixture;

    auto skinned = fixture.addMesh(1, "torso", "pmbbm01", true);
    skinned->mesh = makeBoxMesh(1.0f);
    skinned->shadow = true;
    skinned->skin = std::make_shared<ModelNode::Skin>();

    auto proxy = fixture.addMesh(2, "pelvis_g", "", false);
    proxy->mesh = makeBoxMesh(0.5f);
    proxy->shadow = true;

    auto dangly = fixture.addMesh(3, "hair", "p_carthh01", true);
    dangly->mesh = makeBoxMesh(0.3f);
    dangly->shadow = false;
    dangly->danglymesh = std::make_shared<ModelNode::Danglymesh>();
    dangly->danglymesh->positions.push_back(glm::vec3(0.0f));

    auto saber = fixture.addMesh(4, "blade", "w_lsabered01", true);
    saber->mesh = makeBoxMesh(0.2f);
    saber->shadow = true;
    saber->saber = true;

    fixture.build();

    EXPECT_TRUE(fixture.meshNode("torso").shouldCastShadows());
    EXPECT_FALSE(fixture.meshNode("pelvis_g").shouldCastShadows());
    EXPECT_TRUE(fixture.meshNode("hair").shouldCastShadows());
    EXPECT_FALSE(fixture.meshNode("blade").shouldCastShadows());

    ShadowRecordingPass pass;
    fixture.meshNode("torso").renderShadow(pass);
    fixture.meshNode("hair").renderShadow(pass);
    EXPECT_EQ(0, pass.drawCalls);
    EXPECT_EQ(1, pass.drawSkinnedCalls);
    EXPECT_EQ(1, pass.drawDanglyCalls);
    EXPECT_EQ(MaterialType::PointLightShadow, pass.lastMaterialType);

    fixture.node->setFadeAlpha(0.0f);
    EXPECT_FALSE(fixture.meshNode("torso").shouldCastShadows());
    EXPECT_FALSE(fixture.meshNode("hair").shouldCastShadows());
}

TEST(MeshSceneNode, equipment_opaque_casts_shadow_and_saber_blade_does_not) {
    MeshFixture fixture;
    auto hilt = fixture.addMesh(1, "hilt_g", "w_lghtsbr_001", true);
    hilt->mesh = makeBoxMesh(0.2f);
    hilt->shadow = false;

    auto blade = fixture.addMesh(2, "blade_g", "w_lsabered01", true);
    blade->mesh = makeBoxMesh(0.5f);
    blade->shadow = true;
    blade->saber = true;

    fixture.model = std::make_unique<Model>("eq_model", 0, fixture.rootNode,
                                            std::vector<std::shared_ptr<Animation>>(), "", 1.0f);
    fixture.node = std::make_shared<ModelSceneNode>(*fixture.model, ModelUsage::Equipment, *fixture.scene,
                                                    fixture.graphicsModule.services(),
                                                    fixture.audioModule.services(),
                                                    fixture.resourceModule.services());
    fixture.node->init();

    EXPECT_TRUE(fixture.meshNode("hilt_g").shouldCastShadows());
    EXPECT_FALSE(fixture.meshNode("blade_g").shouldCastShadows());
}

TEST(MeshSceneNode, eye_and_face_skin_mesh_classification) {
    MeshFixture fixture;

    auto eyeLa = fixture.addMesh(1, "eyeLA", "pmhc01", true);
    eyeLa->mesh = makeBoxMesh(0.05f);
    auto eyeRa = fixture.addMesh(2, "eyeRA", "pmhc01", true);
    eyeRa->mesh = makeBoxMesh(0.05f);
    auto eyeL01 = fixture.addMesh(3, "eyeL01", "n_darthmalakh01", true);
    eyeL01->mesh = makeBoxMesh(0.05f);
    auto selkathEye = fixture.addMesh(4, "L_eye", "n_selkath01", true);
    selkathEye->mesh = makeBoxMesh(0.05f);

    auto faceHead = fixture.addMesh(5, "head", "pmhc01", true);
    faceHead->mesh = makeBoxMesh(0.2f);
    faceHead->skin = std::make_shared<ModelNode::Skin>();
    auto faceNew = fixture.addMesh(6, "headnew", "p_juhanih01", true);
    faceNew->mesh = makeBoxMesh(0.2f);
    faceNew->skin = std::make_shared<ModelNode::Skin>();
    auto lid = fixture.addMesh(7, "eyeLlid", "pmhc01", true);
    lid->mesh = makeBoxMesh(0.06f);
    auto selkathLid = fixture.addMesh(8, "R_lid", "n_selkath01", true);
    selkathLid->mesh = makeBoxMesh(0.06f);

    auto hair = fixture.addMesh(9, "hair", "p_carthh01", true);
    hair->mesh = makeBoxMesh(0.2f);
    hair->skin = std::make_shared<ModelNode::Skin>();
    auto teeth = fixture.addMesh(10, "teethU", "pmhc01", true);
    teeth->mesh = makeBoxMesh(0.1f);
    auto tongue = fixture.addMesh(11, "tongue", "pmhc01", true);
    tongue->mesh = makeBoxMesh(0.1f);
    tongue->skin = std::make_shared<ModelNode::Skin>();
    auto boneProxy = fixture.addMesh(12, "f_llweye_g", "pmhc01", false);
    boneProxy->mesh = makeBoxMesh(0.05f);
    auto helmetedHead = fixture.addMesh(14, "head_env", "n_sithsoldier03", true);
    helmetedHead->mesh = makeBoxMesh(0.2f);
    helmetedHead->skin = std::make_shared<ModelNode::Skin>();

    fixture.build();
    auto envTex = makeNamedTexture("cm_baremetal");
    fixture.meshNode("head_env").setEnvironmentMap(envTex.get());

    for (const char *eyeName : {"eyeLA", "eyeRA", "eyeL01", "L_eye"}) {
        EXPECT_TRUE(fixture.meshNode(eyeName).isEyeMesh()) << eyeName;
        EXPECT_FALSE(fixture.meshNode(eyeName).isFaceSkinMesh()) << eyeName;
    }
    for (const char *skinName : {"head", "headnew", "eyeLlid", "R_lid"}) {
        EXPECT_TRUE(fixture.meshNode(skinName).isFaceSkinMesh()) << skinName;
        EXPECT_FALSE(fixture.meshNode(skinName).isEyeMesh()) << skinName;
    }
    for (const char *other : {"hair", "teethU", "tongue", "f_llweye_g", "head_env"}) {
        EXPECT_FALSE(fixture.meshNode(other).isEyeMesh()) << other;
        EXPECT_FALSE(fixture.meshNode(other).isFaceSkinMesh()) << other;
    }

    // Rigid droid "head" (skin == nullptr) and non-Creature Room must also reject.
    MeshFixture droidFix;
    auto rigHead = droidFix.addMesh(1, "head", "p_hk47_01", true);
    rigHead->mesh = makeBoxMesh(0.2f);
    droidFix.build();
    EXPECT_FALSE(droidFix.meshNode("head").isEyeMesh());
    EXPECT_FALSE(droidFix.meshNode("head").isFaceSkinMesh());

    MeshFixture roomFix;
    auto roomHead = roomFix.addMesh(1, "eyeLA", "some_tex", true);
    roomHead->mesh = makeBoxMesh(0.2f);
    roomFix.model = std::make_unique<Model>("room_model", 0, roomFix.rootNode,
                                            std::vector<std::shared_ptr<Animation>>(), "", 1.0f);
    roomFix.node = std::make_shared<ModelSceneNode>(*roomFix.model, ModelUsage::Room, *roomFix.scene,
                                                    roomFix.graphicsModule.services(),
                                                    roomFix.audioModule.services(),
                                                    roomFix.resourceModule.services());
    roomFix.node->init();
    EXPECT_FALSE(roomFix.meshNode("eyeLA").isEyeMesh());
    EXPECT_FALSE(roomFix.meshNode("eyeLA").isFaceSkinMesh());
}

TEST(SceneGraph, atmosphere_palettes_cover_k1_and_tsl_planets) {
    for (const char *k1 : {"dantooine", "tatooine", "korriban", "unknownworld", "manaan", "kashyyyk", "taris"}) {
        EXPECT_TRUE(hasAtmospherePalette(k1)) << k1;
    }
    for (const char *tsl : {"peragus", "telos", "narshaddaa", "dxun", "onderon", "malachor"}) {
        EXPECT_TRUE(hasAtmospherePalette(tsl)) << tsl;
    }
    EXPECT_FALSE(hasAtmospherePalette(""));
    EXPECT_FALSE(hasAtmospherePalette("unknown"));
}

namespace {

class SurfaceOverrideTestTextures : public ITextures {
public:
    SurfaceDetailState state {1, true, 1.0f};
    std::unordered_map<std::string, std::shared_ptr<Texture>> baseTextures;
    std::unordered_map<std::string, std::shared_ptr<Texture>> diffuseOverrides;
    std::unordered_map<std::string, std::shared_ptr<Texture>> normalOverrides;

    void clear() override {}

    std::shared_ptr<Texture> get(const std::string &resRef, TextureUsage) override {
        auto it = baseTextures.find(resRef);
        return it != baseTextures.end() ? it->second : nullptr;
    }

    SurfaceDetailState surfaceDetail() override { return state; }

    std::shared_ptr<Texture> getSurfaceMap(const std::string &texture, surfacedetail::MapKind kind) override {
        if (!state.enabled) {
            return nullptr;
        }
        if (kind == surfacedetail::MapKind::Diffuse) {
            auto it = diffuseOverrides.find(texture);
            return it != diffuseOverrides.end() ? it->second : nullptr;
        }
        if (kind == surfacedetail::MapKind::Normal) {
            auto it = normalOverrides.find(texture);
            return it != normalOverrides.end() ? it->second : nullptr;
        }
        return nullptr;
    }
};

class MainTexCapturePass : public IRenderPass {
public:
    const Texture *lastMainTex {nullptr};
    bool lastSurfaceDetail {false};

    void record(const Material &material) {
        auto it = material.textures.find(TextureUnits::mainTex);
        lastMainTex = it != material.textures.end() ? &it->second.get() : nullptr;
        lastSurfaceDetail = material.surfaceDetail;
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

} // namespace

TEST(MeshSceneNode, enhanced_diffuse_override_swaps_main_tex_preserves_features_and_skips_excluded_meshes) {
    GraphicsOptions graphicsOpt;
    MockRenderPipelineFactory pipelineFactory;
    TestGraphicsModule graphicsModule;
    TestAudioModule audioModule;
    TestResourceModule resourceModule;
    graphicsModule.init();
    audioModule.init();
    resourceModule.init();

    SurfaceOverrideTestTextures fakeTextures;
    auto &orig = resourceModule.services();
    ResourceServices customRes(
        orig.gffs, orig.resources, orig.replacements, orig.strings, orig.twoDas,
        orig.scripts, orig.movies, orig.audioClips, orig.cursors, orig.fonts,
        orig.lips, orig.models, fakeTextures, orig.walkmeshes, orig.dialogs,
        orig.layouts, orig.paths, orig.soundSets, orig.visibilities, orig.ltrs,
        orig.shaders, orig.director);

    auto makeTex = [](const std::string &name, PixelFormat fmt, Texture::Blending blend = Texture::Blending::None, float waterAlpha = -1.0f) {
        auto t = makeNamedTexture(name);
        t->setPixelFormat(fmt);
        Texture::Features f;
        f.blending = blend;
        f.waterAlpha = waterAlpha;
        t->setFeatures(f);
        return t;
    };

    auto headBase = makeTex("pmhc01", PixelFormat::DXT1, Texture::Blending::None, 0.35f);
    auto headHd = makeTex("pmhc01", PixelFormat::BC7);
    auto hairBase = makeTex("hair_tex", PixelFormat::DXT5, Texture::Blending::Default);
    auto hairHd = makeTex("hair_tex", PixelFormat::BC7);
    auto addBase = makeTex("fx_glow", PixelFormat::DXT5, Texture::Blending::Additive);
    auto addHd = makeTex("fx_glow", PixelFormat::BC7);
    auto animBase = makeTex("anim_tex", PixelFormat::DXT1);
    {
        auto f = animBase->features();
        f.procedureType = Texture::ProcedureType::Cycle;
        f.numX = 2;
        animBase->setFeatures(f);
    }
    auto animHd = makeTex("anim_tex", PixelFormat::BC7);
    auto skyBase = makeTex("lda_sky0001", PixelFormat::DXT1);
    auto skyHd = makeTex("lda_sky0001", PixelFormat::BC7);
    auto saberBase = makeTex("w_lsabered01", PixelFormat::DXT1);
    auto saberHd = makeTex("w_lsabered01", PixelFormat::BC7);

    fakeTextures.baseTextures = {
        {"pmhc01", headBase}, {"hair_tex", hairBase}, {"fx_glow", addBase},
        {"anim_tex", animBase}, {"lda_sky0001", skyBase}, {"w_lsabered01", saberBase},
    };
    fakeTextures.diffuseOverrides = {
        {"pmhc01", headHd}, {"hair_tex", hairHd}, {"fx_glow", addHd},
        {"anim_tex", animHd}, {"lda_sky0001", skyHd}, {"w_lsabered01", saberHd},
    };

    auto scene = std::make_unique<SceneGraph>("test", pipelineFactory, graphicsOpt,
                                              graphicsModule.services(),
                                              audioModule.services(),
                                              customRes);
    auto rootNode = std::make_shared<ModelNode>(0, "root", glm::vec3(0.0f),
                                                glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, nullptr);
    auto addM = [&](int num, const std::string &name, const std::string &diff, float boxHalf = 1.0f, bool saber = false) {
        auto m = std::make_shared<ModelNode::TriangleMesh>();
        m->render = true;
        m->diffuseMap = diff;
        m->saber = saber;
        m->mesh = makeBoxMesh(boxHalf);
        auto n = std::make_shared<ModelNode>(num, name, glm::vec3(0.0f),
                                             glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, rootNode.get());
        n->setMesh(m);
        rootNode->addChild(n);
    };
    addM(1, "head", "pmhc01");
    addM(2, "eyeLA", "pmhc01");
    addM(3, "hair", "hair_tex");
    addM(4, "glow", "fx_glow");
    addM(5, "flipbook", "anim_tex");
    addM(6, "sky_g", "lda_sky0001", 100.0f);
    addM(7, "blade", "w_lsabered01", 1.0f, true);

    auto model = std::make_unique<Model>("test_mdl", 0, rootNode, std::vector<std::shared_ptr<Animation>>(), "", 1.0f);
    auto node = std::make_shared<ModelSceneNode>(*model, ModelUsage::Creature, *scene,
                                                 graphicsModule.services(),
                                                 audioModule.services(),
                                                 customRes);
    node->init();

    auto meshAt = [&](const std::string &name) -> MeshSceneNode & {
        return *static_cast<MeshSceneNode *>(node->getNodeByName(name));
    };

    MainTexCapturePass pass;
    meshAt("head").render(pass);
    EXPECT_EQ(headHd.get(), pass.lastMainTex);
    EXPECT_FLOAT_EQ(0.35f, pass.lastMainTex->features().waterAlpha);

    meshAt("eyeLA").render(pass);
    EXPECT_EQ(headHd.get(), pass.lastMainTex);
    EXPECT_FALSE(pass.lastSurfaceDetail) << "eyeballs get enhanced diffuse without Sobel normal detail";

    meshAt("hair").render(pass);
    EXPECT_EQ(hairHd.get(), pass.lastMainTex);
    EXPECT_EQ(Texture::Blending::Default, pass.lastMainTex->features().blending);

    meshAt("glow").render(pass);
    EXPECT_EQ(addBase.get(), pass.lastMainTex);
    meshAt("flipbook").render(pass);
    EXPECT_EQ(animBase.get(), pass.lastMainTex);
    meshAt("sky_g").render(pass);
    EXPECT_EQ(skyBase.get(), pass.lastMainTex);
    meshAt("blade").render(pass);
    EXPECT_EQ(saberBase.get(), pass.lastMainTex);

    // Toggling off restores vanilla diffuse immediately on next draw.
    fakeTextures.state = {2, false, 1.0f};
    meshAt("head").render(pass);
    EXPECT_EQ(headBase.get(), pass.lastMainTex);
}

namespace {

class StubSkyRenderPipeline : public IRenderPipeline {
public:
    explicit StubSkyRenderPipeline(Texture &tex, IRenderPass *opaquePass = nullptr) :
        _tex(tex), _opaquePass(opaquePass) {}

    void init() override {}
    void reset() override {}
    void inRenderPass(RenderPassName name, std::function<void(IRenderPass &)> fn) override {
        if (_opaquePass && name == RenderPassName::OpaqueGeometry && fn) {
            fn(*_opaquePass);
        }
    }
    Texture &render() override { return _tex; }

private:
    Texture &_tex;
    IRenderPass *_opaquePass {nullptr};
};

} // namespace

TEST(SceneGraph, outdoor_skybox_persists_in_render_when_containing_room_is_culled) {
    reone::markMainThread();
    GraphicsOptions graphicsOpt;
    graphicsOpt.atmosphere = true;
    graphicsOpt.shadows = true;
    graphicsOpt.gradingProfile = "manaan";

    MockRenderPipelineFactory pipelineFactory;
    TestGraphicsModule graphicsModule;
    TestAudioModule audioModule;
    TestResourceModule resourceModule;
    graphicsModule.init();
    audioModule.init();
    resourceModule.init();

    Texture stubTex("stub_sky", TextureType::TwoDim, Texture::Properties {});
    EXPECT_CALL(pipelineFactory, create(_, _))
        .WillRepeatedly(testing::Invoke([&](RendererType, glm::ivec2) {
            return std::make_unique<StubSkyRenderPipeline>(stubTex);
        }));
    GlobalUniforms capturedGlobals;
    EXPECT_CALL(graphicsModule.uniforms(), setGlobals(_))
        .WillRepeatedly(testing::Invoke([&](const std::function<void(GlobalUniforms &)> &fn) {
            fn(capturedGlobals);
        }));
    EXPECT_CALL(graphicsModule.uniforms(), setScreenEffect(_))
        .WillRepeatedly(Return());

    auto skyTex = makeNamedTexture("lda_sky0001");
    ON_CALL(resourceModule.textures(), get(_, _)).WillByDefault(Return(skyTex));
    EXPECT_CALL(resourceModule.textures(), get(_, _)).WillRepeatedly(Return(skyTex));

    auto scene = std::make_unique<SceneGraph>(
        "test", pipelineFactory, graphicsOpt,
        graphicsModule.services(), audioModule.services(), resourceModule.services());

    auto camera = scene->newCamera();
    camera->setPerspectiveProjection(glm::radians(55.0f), 1.0f, 0.1f, 250.0f);
    camera->setLocalTransform(glm::mat4(1.0f));
    scene->setActiveCamera(camera.get());

    // Without any skybox root, outdoorAtmos / sun shadow remains inactive.
    scene->updatePresentation(0.016f);
    scene->render({64, 64});
    EXPECT_FALSE(scene->isShadowLightDirectional());

    // Add a Room model containing a skybox mesh, positioned beyond its draw distance so culling hides it.
    auto root = std::make_shared<ModelNode>(0, "room_root", glm::vec3(0.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, nullptr);
    auto skyNode = std::make_shared<ModelNode>(1, "sky_g", glm::vec3(0.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, root.get());
    auto skyTm = std::make_shared<ModelNode::TriangleMesh>();
    skyTm->render = true;
    skyTm->diffuseMap = "lda_sky0001";
    skyTm->mesh = makeBoxMesh(100.0f);
    skyNode->setMesh(skyTm);
    root->addChild(skyNode);

    Model roomModel("room_sky", 0, root, {}, "", 1.0f);
    auto roomSceneNode = scene->newModel(roomModel, ModelUsage::Room);
    roomSceneNode->setLocalTransform(glm::translate(glm::mat4(1.0f), glm::vec3(-500.0f, 0.0f, 0.0f)));
    roomSceneNode->setDrawDistance(10.0f);
    scene->addRoot(roomSceneNode);

    scene->updatePresentation(0.016f);
    ASSERT_TRUE(roomSceneNode->isCulled()) << "room beyond draw distance must be culled before render";

    scene->render({64, 64});
    EXPECT_TRUE(scene->isShadowLightDirectional())
        << "outdoor skybox detection across _modelRoots must keep outdoorAtmos active even when the skybox room is culled";
    EXPECT_FLOAT_EQ(0.0f, capturedGlobals.shadowLightPosition.w);

    // Explicit skyDayFactor in atmosParams.w must remain 1.0 at noon or with dayNightCycle=false even under storms,
    // and drop cleanly to 0.0 at midnight.
    graphicsOpt.gradingProfile = "kashyyyk";
    graphicsOpt.weatherOverride = "storm";
    graphicsOpt.dayNightCycle = true;
    graphicsOpt.dayNightHour = 12.0f;
    scene->render({64, 64});
    EXPECT_FLOAT_EQ(1.0f, capturedGlobals.atmosParams.x);
    EXPECT_FLOAT_EQ(1.0f, capturedGlobals.atmosParams.w);

    graphicsOpt.dayNightCycle = false;
    scene->render({64, 64});
    EXPECT_FLOAT_EQ(1.0f, capturedGlobals.atmosParams.w);

    graphicsOpt.dayNightCycle = true;
    graphicsOpt.dayNightHour = 1.0f;
    graphicsOpt.gradingProfile = "manaan";
    scene->render({64, 64});
    EXPECT_FLOAT_EQ(0.0f, capturedGlobals.atmosParams.w);

    scene->clear();
    scene.reset();
}

TEST(MeshSceneNode, set_local_main_texture_shared_retains_texture_lifetime) {
    MeshFixture fixture;
    fixture.addMesh(1, "selkath", "");
    fixture.build();
    auto &mesh = fixture.meshNode("selkath");
    ASSERT_FALSE(mesh.shouldRender());

    auto synthTex = makeNamedTexture("__species:selkath_test");
    std::weak_ptr<Texture> weakSynth = synthTex;
    mesh.setLocalMainTexture(synthTex);
    synthTex.reset();

    ASSERT_FALSE(weakSynth.expired());
    ASSERT_NE(nullptr, mesh.diffuseTexture());
    EXPECT_EQ("__species:selkath_test", mesh.diffuseTexture()->name());
    EXPECT_TRUE(mesh.shouldRender());
    EXPECT_FALSE(mesh.isSkybox());

    mesh.setLocalMainTexture(fixture.texture.get());
    EXPECT_TRUE(weakSynth.expired());
    EXPECT_EQ(fixture.texture.get(), mesh.diffuseTexture());
}

TEST(MeshSceneNode, scene_graph_clear_and_remove_root_scrub_cached_render_lists) {
    reone::markMainThread();
    GraphicsOptions graphicsOpt;
    graphicsOpt.atmosphere = false;
    graphicsOpt.shadows = false;
    graphicsOpt.particles = false;

    MockRenderPipelineFactory pipelineFactory;
    TestGraphicsModule graphicsModule;
    TestAudioModule audioModule;
    TestResourceModule resourceModule;
    graphicsModule.init();
    audioModule.init();
    resourceModule.init();

    Texture stubTex("stub_scene", TextureType::TwoDim, Texture::Properties {});
    MainTexCapturePass opaquePass;
    EXPECT_CALL(pipelineFactory, create(_, _))
        .WillRepeatedly(testing::Invoke([&](RendererType, glm::ivec2) {
            return std::make_unique<StubSkyRenderPipeline>(stubTex, &opaquePass);
        }));
    EXPECT_CALL(graphicsModule.uniforms(), setGlobals(_))
        .WillRepeatedly(Return());
    EXPECT_CALL(graphicsModule.uniforms(), setScreenEffect(_))
        .WillRepeatedly(Return());
    EXPECT_CALL(graphicsModule.uniforms(), setLocals(_))
        .WillRepeatedly(Return());

    auto scene = std::make_unique<SceneGraph>(
        "test", pipelineFactory, graphicsOpt,
        graphicsModule.services(), audioModule.services(), resourceModule.services());
    auto camera = scene->newCamera();
    camera->setPerspectiveProjection(glm::radians(55.0f), 1.0f, 0.1f, 250.0f);
    camera->setLocalTransform(glm::translate(glm::mat4(1.0f), glm::vec3(0.0f, 0.0f, 4.0f)));
    scene->setActiveCamera(camera.get());

    auto makeCreatureNode = [&]() {
        auto root = std::make_shared<ModelNode>(0, "root_c", glm::vec3(0.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, nullptr);
        auto bodyNode = std::make_shared<ModelNode>(1, "selkath", glm::vec3(0.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, root.get());
        auto tm = std::make_shared<ModelNode::TriangleMesh>();
        tm->render = true;
        tm->mesh = makeBoxMesh(1.0f);
        bodyNode->setMesh(tm);
        root->addChild(bodyNode);
        auto mdl = std::make_shared<Model>("n_selkath", 0, root, std::vector<std::shared_ptr<Animation>>(), "", 1.0f);
        auto modelNode = scene->newModel(*mdl, ModelUsage::Creature);
        auto *mesh = static_cast<MeshSceneNode *>(modelNode->getNodeByName("selkath"));
        auto syn = makeNamedTexture("__species:selkath_uaf_guard");
        mesh->setLocalMainTexture(syn);
        syn.reset();
        return std::make_pair(mdl, modelNode);
    };

    auto [mdl1, node1] = makeCreatureNode();
    scene->addRoot(node1);
    scene->updatePresentation(0.016f);
    scene->render({64, 64});
    EXPECT_NE(std::string::npos, scene->roomOcclusionStatsJson().find("\"opaqueMeshes\":1"))
        << scene->roomOcclusionStatsJson();

    scene->clear();
    node1.reset();
    mdl1.reset();
    opaquePass.lastMainTex = nullptr;
    scene->render({64, 64});
    EXPECT_NE(std::string::npos, scene->roomOcclusionStatsJson().find("\"opaqueMeshes\":0"))
        << scene->roomOcclusionStatsJson();
    EXPECT_EQ(nullptr, opaquePass.lastMainTex);

    auto [mdl2, node2] = makeCreatureNode();
    scene->addRoot(node2);
    scene->updatePresentation(0.016f);
    EXPECT_NE(std::string::npos, scene->roomOcclusionStatsJson().find("\"opaqueMeshes\":1"))
        << scene->roomOcclusionStatsJson();

    scene->removeRoot(*node2);
    opaquePass.lastMainTex = nullptr;
    scene->render({64, 64});
    EXPECT_NE(std::string::npos, scene->roomOcclusionStatsJson().find("\"opaqueMeshes\":0"))
        << scene->roomOcclusionStatsJson();
    EXPECT_EQ(nullptr, opaquePass.lastMainTex);

    scene->clear();
    scene.reset();
}
