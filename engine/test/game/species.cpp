/* Copyright (c) 2026 The reone project contributors */

#include <gtest/gtest.h>

#include <cmath>
#include <set>
#include <vector>

#include "../fixtures/engine.h"
#include "../fixtures/game.h"

#include "reone/game/darksidecorrupt.h"
#include "reone/game/game.h"
#include "reone/game/object/creature.h"
#include "reone/game/species.h"
#include "reone/graphics/texture.h"
#include "reone/graphics/textureutil.h"

using namespace reone;
using namespace reone::game;

namespace {

float pixelSat(uint8_t r, uint8_t g, uint8_t b) {
    uint8_t mx = std::max({r, g, b});
    uint8_t mn = std::min({r, g, b});
    return mx > 0 ? static_cast<float>(mx - mn) / static_cast<float>(mx) : 0.0f;
}

float pixelLum(uint8_t r, uint8_t g, uint8_t b) {
    return (0.299f * r + 0.587f * g + 0.114f * b) / 255.0f;
}

std::vector<uint8_t> solidPatch(int w, int h, uint8_t r, uint8_t g, uint8_t b, uint8_t a = 255) {
    std::vector<uint8_t> buf(static_cast<size_t>(w) * h * 4);
    for (int i = 0; i < w * h; ++i) {
        buf[i * 4 + 0] = r;
        buf[i * 4 + 1] = g;
        buf[i * 4 + 2] = b;
        buf[i * 4 + 3] = a;
    }
    return buf;
}

} // namespace

TEST(SpeciesRegistry, lists_all_24_t1_t2_and_t3_species_with_valid_palettes) {
    const auto &all = allPlayableSpecies();
    ASSERT_EQ(24u, all.size());

    int t1 = 0;
    int t2 = 0;
    int t3 = 0;
    std::set<std::string> ids;
    for (const auto &s : all) {
        EXPECT_TRUE(ids.insert(s.id).second) << "Duplicate species id: " << s.id;
        EXPECT_FALSE(s.displayName.empty()) << s.id;
        EXPECT_FALSE(s.palettes.empty()) << s.id;
        if (s.tier == SpeciesTier::Tier1FullArmor) {
            ++t1;
            EXPECT_FALSE(s.defaultMaleHead.empty()) << s.id;
            EXPECT_GE(s.k1k2MaleBodyApp, 0);
            EXPECT_GE(s.k1k2FemaleBodyApp, 0);
        } else if (s.tier == SpeciesTier::Tier2FixedAttire) {
            ++t2;
            EXPECT_FALSE(s.fixedMaleBodyModel.empty()) << s.id;
            EXPECT_TRUE(s.fixedMaleBodyTex.empty()) << s.id;
            EXPECT_TRUE(s.fixedFemaleBodyTex.empty()) << s.id;
        } else {
            ++t3;
            EXPECT_EQ(SpeciesTier::Tier3CreatureModel, s.tier);
            EXPECT_EQ("n_selkath", s.fixedMaleBodyModel);
            EXPECT_EQ(40, s.k1k2MaleBodyApp);
            EXPECT_EQ(40, s.k1k2FemaleBodyApp);
            EXPECT_TRUE(s.nonForceOnly);
            EXPECT_TRUE(s.fixedMaleBodyTex.empty()) << s.id;
            EXPECT_TRUE(s.fixedFemaleBodyTex.empty()) << s.id;
        }
    }
    EXPECT_EQ(10, t1);
    EXPECT_EQ(13, t2);
    EXPECT_EQ(1, t3);
    ASSERT_NE(nullptr, findPlayableSpecies("Twilek"));
    ASSERT_NE(nullptr, findPlayableSpecies("WOOKIEE"));
    const SpeciesSpec *selkath = findPlayableSpecies("SELKATH");
    ASSERT_NE(nullptr, selkath);
    EXPECT_EQ(SpeciesTier::Tier3CreatureModel, selkath->tier);
    EXPECT_TRUE(selkath->nonForceOnly);
    EXPECT_EQ(5u, selkath->palettes.size());
    // Failed / out-of-scope Phase 0 candidates never appear in the playable registry.
    EXPECT_EQ(nullptr, findPlayableSpecies("hutt"));
    EXPECT_EQ(nullptr, findPlayableSpecies("ithorian"));
    EXPECT_EQ(nullptr, findPlayableSpecies("jawa"));
    EXPECT_EQ(nullptr, findPlayableSpecies("gamorrean"));
    EXPECT_EQ(nullptr, findPlayableSpecies("hk47"));
    EXPECT_EQ(nullptr, findPlayableSpecies("drdprot"));
}

TEST(SpeciesDarkSide, good_evil_thresholds_map_to_stages_0_through_4) {
    EXPECT_EQ(0, darkSideStageFromGoodEvil(100));
    EXPECT_EQ(0, darkSideStageFromGoodEvil(50));
    EXPECT_EQ(0, darkSideStageFromGoodEvil(41));
    EXPECT_EQ(1, darkSideStageFromGoodEvil(40));
    EXPECT_EQ(2, darkSideStageFromGoodEvil(30));
    EXPECT_EQ(3, darkSideStageFromGoodEvil(20));
    EXPECT_EQ(4, darkSideStageFromGoodEvil(10));
    EXPECT_EQ(4, darkSideStageFromGoodEvil(0));

    EXPECT_EQ("pfha01d", resolveAuthoredHeadDarkTexture("PFHA01", 4));
    EXPECT_EQ("p_bao_durhd2", resolveAuthoredHeadDarkTexture("p_baodurh", 4));
    EXPECT_EQ("p_visashd01", resolveAuthoredHeadDarkTexture("p_visash", 2));
}

TEST(SpeciesDarkSide, twilek_skin_recolors_cleanly_without_veins_and_keeps_stage4_skin_identical) {
    const SpeciesSpec *twilek = findPlayableSpecies("twilek");
    ASSERT_NE(nullptr, twilek);

    auto neutralTeal = solidPatch(8, 8, 95, 165, 95);
    // Set two corner guard pixels: silver headband (140,140,140) and pitch black hair root (12,12,12)
    neutralTeal[0] = 140; neutralTeal[1] = 140; neutralTeal[2] = 140;
    neutralTeal[4] = 12;  neutralTeal[5] = 12;  neutralTeal[6] = 12;
    auto stage4Teal = neutralTeal;
    transformSpeciesAndDarkSideRgba(neutralTeal, 8, 8, *twilek, 1, 0, 0, CorruptionRegion::Skin, false);
    transformSpeciesAndDarkSideRgba(stage4Teal, 8, 8, *twilek, 1, 0, 4, CorruptionRegion::Skin, false);

    // Non-skin guard pixels stay untouched
    EXPECT_EQ(140, neutralTeal[0]);
    EXPECT_EQ(140, neutralTeal[1]);
    EXPECT_EQ(140, neutralTeal[2]);
    EXPECT_EQ(12, neutralTeal[4]);
    EXPECT_EQ(12, neutralTeal[5]);
    EXPECT_EQ(12, neutralTeal[6]);

    // Teal shift stays teal (G & B clearly above R), and Stage 4 alien Skin has zero synthetic noise or veins
    size_t p1 = 10 * 4;
    size_t p2 = 22 * 4;
    EXPECT_GT(neutralTeal[p1 + 1], neutralTeal[p1 + 0] + 40);
    EXPECT_GT(neutralTeal[p1 + 2], neutralTeal[p1 + 0] + 35);
    EXPECT_EQ(neutralTeal, stage4Teal);
    EXPECT_EQ(stage4Teal[p1 + 0], stage4Teal[p2 + 0]);
    EXPECT_EQ(stage4Teal[p1 + 1], stage4Teal[p2 + 1]);
    EXPECT_EQ(stage4Teal[p1 + 2], stage4Teal[p2 + 2]);
}

TEST(SpeciesDarkSide, alien_meshes_without_authored_dark_base_leave_skin_clean_across_stages) {
    const SpeciesSpec *wookiee = findPlayableSpecies("wookiee");
    const SpeciesSpec *devaronian = findPlayableSpecies("devaronian");
    ASSERT_NE(nullptr, wookiee);
    ASSERT_NE(nullptr, devaronian);

    auto w0 = solidPatch(8, 8, 138, 92, 58);
    auto w4 = w0;
    transformSpeciesAndDarkSideRgba(w0, 8, 8, *wookiee, 0, 0, 0, CorruptionRegion::Skin, false);
    transformSpeciesAndDarkSideRgba(w4, 8, 8, *wookiee, 0, 0, 4, CorruptionRegion::Skin, false);
    EXPECT_EQ(w0, w4);

    auto d0 = solidPatch(8, 8, 220, 92, 22);
    auto d4 = d0;
    transformSpeciesAndDarkSideRgba(d0, 8, 8, *devaronian, 0, 0, 0, CorruptionRegion::Skin, false);
    transformSpeciesAndDarkSideRgba(d4, 8, 8, *devaronian, 0, 0, 4, CorruptionRegion::Skin, false);
    EXPECT_EQ(std::vector<uint8_t>(d0), std::vector<uint8_t>(d4));
}

TEST(SpeciesDarkSide, selkath_recolors_skin_preserves_wetsuit_and_steel_trim_cleanly) {
    const SpeciesSpec *selkath = findPlayableSpecies("selkath");
    ASSERT_NE(nullptr, selkath);

    auto patch = solidPatch(4, 1, 164, 137, 82);
    // Pixel 0: warm Selkath tan skin (h=40, s=0.50, lum=0.54)
    // Pixel 1: dark charcoal wetsuit (lum=0.14 < 0.24) -> must remain unchanged
    patch[4] = 36; patch[5] = 34; patch[6] = 38;
    // Pixel 2: cool slate harness/flipper trim (h=215, s=0.23, lum=0.25) -> must remain unchanged
    patch[8] = 57; patch[9] = 64; patch[10] = 74;
    // Pixel 3: white tooth highlight -> must remain unchanged
    patch[12] = 230; patch[13] = 230; patch[14] = 228;

    auto cobalt = patch;
    transformSpeciesAndDarkSideRgba(cobalt, 4, 1, *selkath, 1, 0, 0, CorruptionRegion::Skin, false);
    EXPECT_GT(cobalt[2], cobalt[0] + 35); // Skin shifted to Deep Cobalt (B > R)
    EXPECT_EQ(36, cobalt[4]);
    EXPECT_EQ(34, cobalt[5]);
    EXPECT_EQ(38, cobalt[6]);
    EXPECT_EQ(57, cobalt[8]);
    EXPECT_EQ(64, cobalt[9]);
    EXPECT_EQ(74, cobalt[10]);
    EXPECT_EQ(230, cobalt[12]);

    // Eyeball shifts to Sith glow at Dark IV
    auto eye = solidPatch(2, 1, 45, 85, 65);
    eye[0] = 0; eye[1] = 0; eye[2] = 0;
    transformSpeciesAndDarkSideRgba(eye, 2, 1, *selkath, 0, 0, 4, CorruptionRegion::Eyeball, false);
    EXPECT_EQ(0, eye[0]);
    EXPECT_GT(eye[4], eye[6] + 60);
}

TEST(SpeciesLightSide, good_evil_thresholds_and_visual_transforms_leave_alien_skin_untouched) {
    EXPECT_EQ(5, lightSideStageFromGoodEvil(100));
    EXPECT_EQ(4, lightSideStageFromGoodEvil(99));
    EXPECT_EQ(4, lightSideStageFromGoodEvil(90));
    EXPECT_EQ(3, lightSideStageFromGoodEvil(89));
    EXPECT_EQ(3, lightSideStageFromGoodEvil(80));
    EXPECT_EQ(2, lightSideStageFromGoodEvil(79));
    EXPECT_EQ(2, lightSideStageFromGoodEvil(70));
    EXPECT_EQ(1, lightSideStageFromGoodEvil(69));
    EXPECT_EQ(1, lightSideStageFromGoodEvil(60));
    EXPECT_EQ(0, lightSideStageFromGoodEvil(59));
    EXPECT_EQ(0, lightSideStageFromGoodEvil(50));
    EXPECT_EQ(0, lightSideStageFromGoodEvil(0));

    for (int ge = 0; ge <= 100; ++ge) {
        EXPECT_TRUE(darkSideStageFromGoodEvil(ge) == 0 || lightSideStageFromGoodEvil(ge) == 0) << "ge=" << ge;
    }

    const SpeciesSpec *human = findPlayableSpecies("human");
    const SpeciesSpec *twilek = findPlayableSpecies("twilek");
    const SpeciesSpec *chiss = findPlayableSpecies("chiss");
    const SpeciesSpec *zabrak = findPlayableSpecies("zabrak");
    ASSERT_NE(nullptr, human);
    ASSERT_NE(nullptr, twilek);
    ASSERT_NE(nullptr, chiss);
    ASSERT_NE(nullptr, zabrak);

    // Light eye stages: green iris -> brighter (1), vivid (2), complementary cerulean (3..5);
    // blue iris -> complementary warm gold (3..5); Chiss neutral red -> bright red (1..2), cerulean (3..5).
    auto greenBase = solidPatch(4, 4, 72, 162, 72);
    auto g1 = greenBase, g2 = greenBase, g3 = greenBase, g5 = greenBase;
    transformSpeciesAndDarkSideRgba(g1, 4, 4, *human, 0, 0, 0, CorruptionRegion::Eyeball, false, 1);
    transformSpeciesAndDarkSideRgba(g2, 4, 4, *human, 0, 0, 0, CorruptionRegion::Eyeball, false, 2);
    transformSpeciesAndDarkSideRgba(g3, 4, 4, *human, 0, 0, 0, CorruptionRegion::Eyeball, false, 3);
    transformSpeciesAndDarkSideRgba(g5, 4, 4, *human, 0, 0, 0, CorruptionRegion::Eyeball, false, 5);
    EXPECT_GT(pixelLum(g1[0], g1[1], g1[2]), pixelLum(greenBase[0], greenBase[1], greenBase[2]));
    EXPECT_GT(pixelSat(g2[0], g2[1], g2[2]), pixelSat(greenBase[0], greenBase[1], greenBase[2]) - 0.01f);
    EXPECT_GT(g3[2], g3[0] + 50); // cerulean B > R
    EXPECT_GT(pixelLum(g5[0], g5[1], g5[2]), pixelLum(g3[0], g3[1], g3[2]));

    auto blueBase = solidPatch(4, 4, 42, 122, 212);
    auto b3 = blueBase;
    transformSpeciesAndDarkSideRgba(b3, 4, 4, *human, 0, 0, 0, CorruptionRegion::Eyeball, false, 3);
    EXPECT_GT(b3[0], b3[2] + 40); // warm gold R > B
    EXPECT_GT(b3[1], b3[2] + 30);

    auto chissEyeBase = solidPatch(4, 4, 155, 130, 130);
    auto c2 = chissEyeBase, c4 = chissEyeBase;
    transformSpeciesAndDarkSideRgba(c2, 4, 4, *chiss, 0, 0, 0, CorruptionRegion::Eyeball, false, 2);
    transformSpeciesAndDarkSideRgba(c4, 4, 4, *chiss, 0, 0, 0, CorruptionRegion::Eyeball, false, 4);
    EXPECT_GT(c2[0], c2[2] + 40); // crimson iris at stage 2
    EXPECT_GT(c4[2], c4[0] + 40); // complementary cerulean at stage 4

    // Human skin gains subtle luminance radiance at stage 5; alien skin is unchanged (eyes-only per RACE-3).
    auto humanSkin0 = solidPatch(4, 4, 175, 135, 110);
    auto humanSkin5 = humanSkin0;
    transformSpeciesAndDarkSideRgba(humanSkin5, 4, 4, *human, 0, 0, 0, CorruptionRegion::Skin, false, 5);
    EXPECT_GT(pixelLum(humanSkin5[0], humanSkin5[1], humanSkin5[2]),
              pixelLum(humanSkin0[0], humanSkin0[1], humanSkin0[2]));

    auto twi0 = solidPatch(4, 4, 80, 160, 145);
    auto twi5 = twi0;
    transformSpeciesAndDarkSideRgba(twi0, 4, 4, *twilek, 1, 0, 0, CorruptionRegion::Skin, false, 0);
    transformSpeciesAndDarkSideRgba(twi5, 4, 4, *twilek, 1, 0, 0, CorruptionRegion::Skin, false, 5);
    EXPECT_EQ(twi0, twi5);

    auto zab0 = solidPatch(4, 4, 175, 80, 50);
    auto zab5 = zab0;
    transformSpeciesAndDarkSideRgba(zab5, 4, 4, *zabrak, 0, 0, 0, CorruptionRegion::Skin, false, 5);
    EXPECT_EQ(zab0, zab5);
}

TEST(SpeciesDarkSide, eyeball_shifts_to_sith_glow_and_eyelid_matches_species_palette) {
    const SpeciesSpec *twilek = findPlayableSpecies("twilek");
    const SpeciesSpec *chiss = findPlayableSpecies("chiss");
    ASSERT_NE(nullptr, twilek);
    ASSERT_NE(nullptr, chiss);

    // Chiss neutral eyes (stage 0) get crimson iris while black pupil stays dark
    auto chissEye = solidPatch(4, 1, 90, 70, 50);
    chissEye[0] = 10; chissEye[1] = 10; chissEye[2] = 10;
    transformSpeciesAndDarkSideRgba(chissEye, 4, 1, *chiss, 0, 0, 0, CorruptionRegion::Eyeball, false);
    EXPECT_EQ(10, chissEye[0]);
    EXPECT_GT(chissEye[4], chissEye[5] + 40); // Red > Green
    EXPECT_GT(chissEye[4], chissEye[6] + 40); // Red > Blue

    // Twi'lek Dark Side Stage 3 shifts brown iris to amber/sulfur yellow (R > B, G > B)
    auto twiEye = solidPatch(4, 1, 90, 70, 50);
    twiEye[0] = 10; twiEye[1] = 10; twiEye[2] = 10;
    transformSpeciesAndDarkSideRgba(twiEye, 4, 1, *twilek, 1, 0, 3, CorruptionRegion::Eyeball, false);
    EXPECT_EQ(10, twiEye[0]);
    EXPECT_GT(twiEye[4], twiEye[6] + 60);
    EXPECT_GT(twiEye[5], twiEye[6] + 40);

    // Eyelids match the species palette instead of staying untinted human flesh or lime green
    auto chissLid = solidPatch(4, 4, 185, 138, 110);
    transformSpeciesAndDarkSideRgba(chissLid, 4, 4, *chiss, 0, 0, 0, CorruptionRegion::Eyelid, false);
    EXPECT_GT(chissLid[2], chissLid[1] + 25); // Blue > Green
    EXPECT_GT(chissLid[1], chissLid[0]);      // Cobalt (not violet)

    auto twiLid = solidPatch(4, 4, 95, 165, 95);
    transformSpeciesAndDarkSideRgba(twiLid, 4, 4, *twilek, 1, 0, 4, CorruptionRegion::Eyelid, false);
    EXPECT_GT(twiLid[2], twiLid[0] + 30);     // Teal Blue > Red
}

TEST(SpeciesCreatureAlignment, uninitialized_creature_zero_goodevil_does_not_corrupt_until_set) {
    TestEngine engine;
    engine.init();
    StubConsole console;
    Game game(resource::GameID::KotOR, std::filesystem::path {}, engine.options(), engine.services(), console);
    game.initLocalServices();
    auto creature = game.newCreature();
    EXPECT_EQ(0, creature->goodEvil());
    EXPECT_EQ(0, creature->darkSideStage());

    creature->setGoodEvil(5);
    EXPECT_EQ(5, creature->goodEvil());
    EXPECT_EQ(4, creature->darkSideStage());

    creature->setGoodEvil(50);
    EXPECT_EQ(50, creature->goodEvil());
    EXPECT_EQ(0, creature->darkSideStage());
}

TEST(SpeciesDarkSide, zabrak_dathomirian_crimson_tints_low_chroma_skin_vivid_red_preserving_dark_tattoos) {
    const SpeciesSpec *zabrak = findPlayableSpecies("zabrak");
    ASSERT_NE(nullptr, zabrak);

    // Low-chroma neutral Bao-Dur pixel (144, 134, 128) + dark tattoo pixel (30, 26, 24)
    auto patch = solidPatch(8, 8, 144, 134, 128);
    patch[0] = 30; patch[1] = 26; patch[2] = 24;
    transformSpeciesAndDarkSideRgba(patch, 8, 8, *zabrak, 1, 0, 0, CorruptionRegion::Skin, false);

    // Dark tattoo stays untouched
    EXPECT_EQ(30, patch[0]);
    EXPECT_EQ(26, patch[1]);
    EXPECT_EQ(24, patch[2]);

    // Lit skin shifts clearly into vivid crimson (R well above G & B)
    size_t p = 10 * 4;
    EXPECT_GT(patch[p + 0], patch[p + 1] + 45);
    EXPECT_GT(patch[p + 0], patch[p + 2] + 45);
}

TEST(SpeciesDarkSide, chiss_cobalt_neutral_and_authored_dark4_stay_cobalt_blue_without_blotch_or_fake_veins) {
    const SpeciesSpec *chiss = findPlayableSpecies("chiss");
    ASSERT_NE(nullptr, chiss);

    // Neutral human cheek + shaded lip/stubble pixel: smooth monotonic blue shift with no magenta cast
    auto neutralCheek = solidPatch(4, 4, 194, 143, 112);
    auto neutralShadow = solidPatch(4, 4, 76, 51, 41);
    transformSpeciesAndDarkSideRgba(neutralCheek, 4, 4, *chiss, 0, 0, 0, CorruptionRegion::Skin, false);
    transformSpeciesAndDarkSideRgba(neutralShadow, 4, 4, *chiss, 0, 0, 0, CorruptionRegion::Skin, false);
    EXPECT_GT(neutralCheek[2], neutralCheek[1] + 40);
    EXPECT_GE(neutralCheek[1], neutralCheek[0]);
    EXPECT_GT(neutralShadow[2], neutralShadow[1] + 30);
    EXPECT_LT(pixelLum(neutralShadow[0], neutralShadow[1], neutralShadow[2]),
              pixelLum(neutralCheek[0], neutralCheek[1], neutralCheek[2]));

    // Authored Dark IV BioWare base (pmha01d pale cheek + hand-painted vein): cold slate-blue without spatial noise
    auto darkCheek = solidPatch(8, 8, 163, 155, 153);
    auto darkVein = solidPatch(4, 4, 66, 61, 66);
    transformSpeciesAndDarkSideRgba(darkCheek, 8, 8, *chiss, 0, 0, 4, CorruptionRegion::Skin, true);
    transformSpeciesAndDarkSideRgba(darkVein, 4, 4, *chiss, 0, 0, 4, CorruptionRegion::Skin, true);
    EXPECT_GT(darkCheek[2], darkCheek[0] + 15);
    EXPECT_LT(pixelSat(darkCheek[0], darkCheek[1], darkCheek[2]),
              pixelSat(neutralCheek[0], neutralCheek[1], neutralCheek[2]));
    EXPECT_LT(pixelLum(darkVein[0], darkVein[1], darkVein[2]),
              pixelLum(darkCheek[0], darkCheek[1], darkCheek[2]) * 0.65f);
    // Flat input stays spatially uniform (no procedural UV vein overlay)
    EXPECT_EQ(darkCheek[0], darkCheek[15 * 4 + 0]);
    EXPECT_EQ(darkCheek[1], darkCheek[15 * 4 + 1]);
    EXPECT_EQ(darkCheek[2], darkCheek[15 * 4 + 2]);
}

TEST(SpeciesDarkSide, synthesize_preserves_opaque_rgb8_for_dxt1_and_rgba8_for_dxt5) {
    const SpeciesSpec *chiss = findPlayableSpecies("chiss");
    ASSERT_NE(nullptr, chiss);

    auto props = graphics::getTextureProperties(graphics::TextureUsage::MainTex);
    auto checkCase = [&](const char *name, graphics::PixelFormat srcFmt, size_t srcBytesCount, graphics::PixelFormat expectedFmt, size_t expectedBytes) {
        auto pixels = std::make_shared<ByteBuffer>(srcBytesCount, static_cast<char>(0x7f));
        graphics::Texture src(name, graphics::TextureType::TwoDim, props);
        src.setPixels(4, 4, srcFmt, graphics::Texture::Layer {pixels}, false);
        auto out = synthesizeSpeciesTexture(src, std::string(name) + "_syn", *chiss, 0, 0, 0, CorruptionRegion::Skin, false);
        ASSERT_NE(nullptr, out);
        EXPECT_EQ(expectedFmt, out->pixelFormat()) << name;
        EXPECT_EQ(graphics::hasAlphaChannel(srcFmt), graphics::hasAlphaChannel(out->pixelFormat())) << name;
        ASSERT_FALSE(out->layers().empty());
        ASSERT_NE(nullptr, out->layers()[0].pixels);
        EXPECT_EQ(expectedBytes, out->layers()[0].pixels->size()) << name;
    };

    checkCase("dxt1_4x4", graphics::PixelFormat::DXT1, 8u, graphics::PixelFormat::RGB8, 4u * 4u * 3u);
    checkCase("rgb8_4x4", graphics::PixelFormat::RGB8, 4u * 4u * 3u, graphics::PixelFormat::RGB8, 4u * 4u * 3u);
    checkCase("dxt5_4x4", graphics::PixelFormat::DXT5, 16u, graphics::PixelFormat::RGBA8, 4u * 4u * 4u);
    checkCase("rgba8_4x4", graphics::PixelFormat::RGBA8, 4u * 4u * 4u, graphics::PixelFormat::RGBA8, 4u * 4u * 4u);
}

TEST(SpeciesPortraitPolicy, classifies_all_24_species_and_genders_without_gaps) {
    const auto &all = allPlayableSpecies();
    ASSERT_EQ(24u, all.size());

    std::set<std::string> nativePcIds {"human", "chiss", "mirialan", "rattataki"};
    std::set<std::string> companionIds {"zabrak", "cathar", "miraluka"};

    for (const auto &spec : all) {
        for (bool female : {false, true}) {
            auto pol = resolveSpeciesPortraitPolicy(spec, female, 0, 0);
            if (nativePcIds.count(spec.id)) {
                EXPECT_EQ(SpeciesPortraitMode::NativePcHuman, pol.mode) << spec.id << " f=" << female;
            } else if (spec.id == "echani") {
                if (!female) {
                    EXPECT_EQ(SpeciesPortraitMode::NativePcHuman, pol.mode);
                } else {
                    EXPECT_EQ(SpeciesPortraitMode::NativeCompanion, pol.mode);
                    ASSERT_FALSE(pol.nativeCandidates.empty());
                    EXPECT_EQ("po_phandm", pol.nativeCandidates.back());
                }
            } else if (companionIds.count(spec.id)) {
                EXPECT_EQ(SpeciesPortraitMode::NativeCompanion, pol.mode) << spec.id << " f=" << female;
                EXPECT_FALSE(pol.nativeCandidates.empty()) << spec.id;
            } else if (spec.id == "wookiee") {
                if (!female) {
                    EXPECT_EQ(SpeciesPortraitMode::NativeCompanion, pol.mode);
                    ASSERT_EQ(1u, pol.nativeCandidates.size());
                    EXPECT_EQ("po_pzaalbar", pol.nativeCandidates.front());
                } else {
                    EXPECT_EQ(SpeciesPortraitMode::ModelRendered, pol.mode);
                }
            } else {
                EXPECT_EQ(SpeciesPortraitMode::ModelRendered, pol.mode) << spec.id << " f=" << female;
            }
        }
    }

    // Dark IV companion resolution prefers d2 -> d1 -> base
    auto zabDark = resolveSpeciesPortraitPolicy(*findPlayableSpecies("zabrak"), false, 1, 4);
    ASSERT_EQ(3u, zabDark.nativeCandidates.size());
    EXPECT_EQ("po_pbaodurd2", zabDark.nativeCandidates[0]);
    EXPECT_EQ("po_pbaodurd1", zabDark.nativeCandidates[1]);
    EXPECT_EQ("po_pbaodur", zabDark.nativeCandidates[2]);

    auto mirDark = resolveSpeciesPortraitPolicy(*findPlayableSpecies("miraluka"), true, 0, 4);
    ASSERT_EQ(3u, mirDark.nativeCandidates.size());
    EXPECT_EQ("po_pvisasd2", mirDark.nativeCandidates[0]);

    auto hanDark = resolveSpeciesPortraitPolicy(*findPlayableSpecies("echani"), true, 0, 4);
    ASSERT_EQ(3u, hanDark.nativeCandidates.size());
    EXPECT_EQ("po_phandmd2", hanDark.nativeCandidates[0]);

    // Male Wookiee variant 4 ("Hanharr Black") prefers po_phanharr -> po_pzaalbar
    auto wookHan = resolveSpeciesPortraitPolicy(*findPlayableSpecies("wookiee"), false, 4, 0);
    ASSERT_EQ(2u, wookHan.nativeCandidates.size());
    EXPECT_EQ("po_phanharr", wookHan.nativeCandidates[0]);
    EXPECT_EQ("po_pzaalbar", wookHan.nativeCandidates[1]);
}

TEST(SpeciesPortraitCompositor, composites_alpha_and_opaque_black_floodfill_cleanly) {
    // 1. Hardware alpha transparent corners + HDR/NaN foreground patch in center (16x16 -> 8x8)
    std::vector<float> alphaSrc(16u * 16u * 4u, 0.0f);
    for (int y = 4; y < 12; ++y) {
        for (int x = 4; x < 12; ++x) {
            size_t i = (static_cast<size_t>(y) * 16 + x) * 4u;
            alphaSrc[i + 0] = 0.80f;
            alphaSrc[i + 1] = 0.25f;
            alphaSrc[i + 2] = 0.15f;
            alphaSrc[i + 3] = 1.0f;
        }
    }
    // Inject extreme HDR value & NaN at non-background corner neighbor to verify clamping
    alphaSrc[0] = std::numeric_limits<float>::quiet_NaN();
    alphaSrc[3] = 0.0f;
    alphaSrc[(7 * 16 + 7) * 4 + 0] = 3.5f;

    auto outAlpha = compositePortraitPixelsRgb8(alphaSrc, 16, 16, 8);
    ASSERT_EQ(8u * 8u * 3u, outAlpha.size());
    // Top corner -> slate backdrop (B > R)
    size_t topCorner = (7u * 8u + 0u) * 3u;
    EXPECT_GT(outAlpha[topCorner + 2], outAlpha[topCorner + 0]);
    EXPECT_GT(outAlpha[topCorner + 2], 25);
    // Center -> composited red-terracotta foreground
    size_t centerPx = (4u * 8u + 4u) * 3u;
    EXPECT_GT(outAlpha[centerPx + 0], 180);
    EXPECT_LT(outAlpha[centerPx + 2], 70);

    // 2. Opaque SSR black background (a=1.0 everywhere) must flood-fill ONLY exterior black
    // and keep interior pitch-black pupil/hair opaque (0,0,0) instead of keying out holes.
    std::vector<float> opaqueSrc(16u * 16u * 4u, 0.0f);
    for (size_t i = 0; i < 16u * 16u; ++i) {
        opaqueSrc[i * 4 + 3] = 1.0f;
    }
    for (int y = 3; y < 13; ++y) {
        for (int x = 3; x < 13; ++x) {
            size_t i = (static_cast<size_t>(y) * 16 + x) * 4u;
            // Ring of bright teal head around an interior pitch-black pupil (x=6..9, y=6..9)
            if (x < 6 || x > 9 || y < 6 || y > 9) {
                opaqueSrc[i + 0] = 0.12f;
                opaqueSrc[i + 1] = 0.72f;
                opaqueSrc[i + 2] = 0.68f;
            }
        }
    }
    auto outSsr = compositePortraitPixelsRgb8(opaqueSrc, 16, 16, 8);
    ASSERT_EQ(8u * 8u * 3u, outSsr.size());
    // Exterior corner turned into slate backdrop
    EXPECT_GT(outSsr[topCorner + 2], 25);
    // Interior pupil at out(3,3) corresponds to src(6..7, 6..7) and stays near pure black!
    size_t innerBlack = (3u * 8u + 3u) * 3u;
    EXPECT_LE(outSsr[innerBlack + 0], 5);
    EXPECT_LE(outSsr[innerBlack + 1], 5);
    EXPECT_LE(outSsr[innerBlack + 2], 5);
    // Ring pixel at out(2,2) corresponds to src(4..5, 4..5) -> bright teal
    size_t ringPx = (2u * 8u + 2u) * 3u;
    EXPECT_GT(outSsr[ringPx + 1], 140);
    EXPECT_GT(outSsr[ringPx + 2], 140);

    // 3. HDR RGBA16F Texture upload path (GL_FLOAT -> 16 bytes/px)
    graphics::Texture hdrTex("hdr_port_test", graphics::TextureType::TwoDim, graphics::getTextureProperties(graphics::TextureUsage::GUI));
    auto buf = std::make_shared<ByteBuffer>(16u * 16u * 4u * sizeof(float));
    std::memcpy(buf->data(), alphaSrc.data(), buf->size());
    hdrTex.setPixels(16, 16, graphics::PixelFormat::RGBA16F, graphics::Texture::Layer {std::move(buf)}, false);
    auto portTex = compositeRenderedPortraitToTexture("hdr_out_test", hdrTex, 8);
    ASSERT_NE(nullptr, portTex);
    EXPECT_EQ(graphics::PixelFormat::RGB8, portTex->pixelFormat());
    EXPECT_EQ(8, portTex->width());
    EXPECT_EQ(8, portTex->height());
}

TEST(SpeciesLightSide, real_dark_brown_and_olive_irises_recolor_without_tinting_shaded_sclera) {
    const SpeciesSpec *human = findPlayableSpecies("human");
    const SpeciesSpec *twilek = findPlayableSpecies("twilek");
    ASSERT_NE(nullptr, human);
    ASSERT_NE(nullptr, twilek);

    auto makeEyePatch = [](uint8_t ir, uint8_t ig, uint8_t ib, uint8_t sr, uint8_t sg, uint8_t sb) {
        std::vector<uint8_t> buf(3u * 4u, 255);
        // Pixel 0: pitch-black pupil
        buf[0] = 0; buf[1] = 0; buf[2] = 0;
        // Pixel 1: iris
        buf[4] = ir; buf[5] = ig; buf[6] = ib;
        // Pixel 2: shaded sclera
        buf[8] = sr; buf[9] = sg; buf[10] = sb;
        return buf;
    };

    // Human pmhb01-like dark brown iris + warm-shaded sclera across Light 1, 2, 3, 5
    const auto hBase = makeEyePatch(24, 8, 8, 125, 92, 82);
    auto h1 = hBase, h2 = hBase, h3 = hBase, h5 = hBase;
    transformSpeciesAndDarkSideRgba(h1, 3, 1, *human, 0, 0, 0, CorruptionRegion::Eyeball, false, 1);
    transformSpeciesAndDarkSideRgba(h2, 3, 1, *human, 0, 0, 0, CorruptionRegion::Eyeball, false, 2);
    transformSpeciesAndDarkSideRgba(h3, 3, 1, *human, 0, 0, 0, CorruptionRegion::Eyeball, false, 3);
    transformSpeciesAndDarkSideRgba(h5, 3, 1, *human, 0, 0, 0, CorruptionRegion::Eyeball, false, 5);

    EXPECT_EQ(0, h1[0]);
    EXPECT_EQ(0, h3[0]);
    EXPECT_EQ(0, h5[0]);
    EXPECT_GT(pixelLum(h1[4], h1[5], h1[6]), pixelLum(hBase[4], hBase[5], hBase[6]));
    EXPECT_GT(pixelLum(h2[4], h2[5], h2[6]), pixelLum(h1[4], h1[5], h1[6]));
    EXPECT_GT(h3[6], h3[4] + 50); // Cerulean iris at Light III
    EXPECT_GT(pixelLum(h5[4], h5[5], h5[6]), pixelLum(h3[4], h3[5], h3[6]));
    EXPECT_GT(h5[6], h5[4] + 50);
    // Shaded sclera never picks up a blue/cyan shift
    EXPECT_LE(h3[10], h3[8]);
    EXPECT_LE(h5[10], h5[8]);

    // Twi'lek twilek_f01-like dark olive iris + shaded sclera across Light 5 and Dark 4
    const auto tBase = makeEyePatch(29, 39, 2, 140, 109, 90);
    auto tL5 = tBase, tD4 = tBase;
    transformSpeciesAndDarkSideRgba(tL5, 3, 1, *twilek, 1, 0, 0, CorruptionRegion::Eyeball, false, 5);
    transformSpeciesAndDarkSideRgba(tD4, 3, 1, *twilek, 1, 0, 4, CorruptionRegion::Eyeball, false, 0);

    EXPECT_EQ(0, tL5[0]);
    EXPECT_EQ(0, tD4[0]);
    EXPECT_GT(tL5[6], tL5[4] + 60); // Cerulean iris
    EXPECT_LE(tL5[10], tL5[8]);     // Clean sclera
    EXPECT_GT(tD4[4], tD4[6] + 60); // Amber iris
    EXPECT_LT(static_cast<int>(tD4[8]) - static_cast<int>(tD4[10]), 55); // Sclera not turned orange
}
