#include <gtest/gtest.h>

#include <filesystem>
#include <fstream>
#include <iterator>
#include <string>
#include <string_view>

namespace {

std::string readShader(std::string_view name) {
    auto path = std::filesystem::path(__FILE__).parent_path().parent_path().parent_path() / "glsl" / name;
    std::ifstream stream(path);
    return std::string(
        std::istreambuf_iterator<char>(stream),
        std::istreambuf_iterator<char>());
}

} // namespace

TEST(OITModelShader, transparent_material_keeps_authored_alpha_and_lighting) {
    auto shader = readShader("f_oit_model.glsl");
    ASSERT_FALSE(shader.empty());

    auto textureAlpha = shader.find("float diffuseAlpha = mainTexSample.a;");
    auto applyTextureAlpha = shader.find("objectAlpha *= diffuseAlpha;");
    auto lightLoop = shader.find("for (int i = 0; i < uNumLights; ++i)");
    auto litColor = shader.find("vec3 objectColor = lighting * uColor.rgb * diffuseColor;");
    auto applyAuthoredAlpha = shader.find("objectColor *= objectAlpha;");
    auto encodeContribution = shader.find("objectAlpha = clamp(rgbToLuma(objectColor), 0.0, 1.0);");

    EXPECT_NE(std::string::npos, textureAlpha);
    EXPECT_NE(std::string::npos, applyTextureAlpha);
    EXPECT_NE(std::string::npos, lightLoop);
    EXPECT_NE(std::string::npos, litColor);
    EXPECT_NE(std::string::npos, applyAuthoredAlpha);
    EXPECT_NE(std::string::npos, encodeContribution);
    EXPECT_LT(textureAlpha, applyTextureAlpha);
    EXPECT_LT(lightLoop, litColor);
    EXPECT_LT(litColor, applyAuthoredAlpha);
    EXPECT_LT(applyAuthoredAlpha, encodeContribution);

    // The old path replaced texture alpha with RGB luminance before lighting,
    // which made a blue additive texture visible even under zero light.
    EXPECT_EQ(std::string::npos, shader.find("diffuseAlpha = rgbToLuma(mainTexSample.rgb);"));
}

TEST(WaterShader, water_include_wired_into_opaque_transparent_and_ssr_shaders) {
    auto waterInc = readShader("i_water.glsl");
    ASSERT_FALSE(waterInc.empty());
    EXPECT_EQ(std::string::npos, waterInc.find("#include"));
    EXPECT_NE(std::string::npos, waterInc.find("waterWaveGradient("));
    EXPECT_NE(std::string::npos, waterInc.find("waterShadeSurface("));
    EXPECT_NE(std::string::npos, waterInc.find("waterShadeWaterfall("));

    auto opaq = readShader("f_rtr_opaqmodel.glsl");
    auto oit = readShader("f_oit_model.glsl");
    auto ssr = readShader("f_pp_ssr.glsl");
    ASSERT_FALSE(opaq.empty());
    ASSERT_FALSE(oit.empty());
    ASSERT_FALSE(ssr.empty());

    EXPECT_NE(std::string::npos, opaq.find("#include \"i_water.glsl\""));
    EXPECT_NE(std::string::npos, opaq.find("waterShadeSurface("));
    EXPECT_NE(std::string::npos, oit.find("#include \"i_water.glsl\""));
    EXPECT_NE(std::string::npos, oit.find("waterShadeSurface("));
    EXPECT_NE(std::string::npos, ssr.find("#include \"i_water.glsl\""));
    EXPECT_NE(std::string::npos, ssr.find("waterWaveGradient("));
}

TEST(StepAShader, grass_wind_and_depth_feathered_water_shorelines) {
    auto waterInc = readShader("i_water.glsl");
    auto vGrass = readShader("v_grass.glsl");
    auto fGrass = readShader("f_rtr_grass.glsl");
    auto oit = readShader("f_oit_model.glsl");
    ASSERT_FALSE(waterInc.empty());
    ASSERT_FALSE(vGrass.empty());
    ASSERT_FALSE(fGrass.empty());
    ASSERT_FALSE(oit.empty());

    EXPECT_EQ(std::string::npos, waterInc.find("#include"));
    EXPECT_NE(std::string::npos, waterInc.find("waterShoreFoam("));

    EXPECT_NE(std::string::npos, vGrass.find("fragWindGust"));
    EXPECT_NE(std::string::npos, vGrass.find("uAtmosSunDir.w"));
    EXPECT_NE(std::string::npos, vGrass.find("aPosition.y"));
    EXPECT_NE(std::string::npos, fGrass.find("fragWindGust"));

    EXPECT_NE(std::string::npos, oit.find("sGBufDepth"));
    EXPECT_NE(std::string::npos, oit.find("waterLinearizeDepth("));
    EXPECT_NE(std::string::npos, oit.find("waterShoreFoam("));
}

TEST(StepBShader, skinned_shadows_grass_shadows_and_contact_shadows) {
    auto vShadows = readShader("v_shadows.glsl");
    auto opaq = readShader("f_rtr_opaqmodel.glsl");
    auto fGrass = readShader("f_rtr_grass.glsl");
    auto aoApply = readShader("f_pp_aoapply.glsl");
    ASSERT_FALSE(vShadows.empty());
    ASSERT_FALSE(opaq.empty());
    ASSERT_FALSE(fGrass.empty());
    ASSERT_FALSE(aoApply.empty());

    EXPECT_NE(std::string::npos, vShadows.find("#include \"u_bones.glsl\""));
    EXPECT_NE(std::string::npos, vShadows.find("#include \"u_dangly.glsl\""));
    EXPECT_NE(std::string::npos, vShadows.find("FEATURE_SKIN"));
    EXPECT_NE(std::string::npos, vShadows.find("FEATURE_DANGLY"));
    EXPECT_NE(std::string::npos, vShadows.find("aBoneIndices"));
    EXPECT_NE(std::string::npos, vShadows.find("aBoneWeights"));

    auto eyePosDecl = opaq.find("vec3 eyePos = (uView * fragPosWorld).xyz;");
    auto shadowCall = opaq.find("getShadow(eyePos,");
    EXPECT_NE(std::string::npos, eyePosDecl);
    EXPECT_NE(std::string::npos, shadowCall);
    EXPECT_LT(eyePosDecl, shadowCall);
    EXPECT_NE(std::string::npos, opaq.find("shadowFill"));

    EXPECT_NE(std::string::npos, fGrass.find("#include \"i_math.glsl\""));
    EXPECT_NE(std::string::npos, fGrass.find("#include \"i_shadowmap.glsl\""));
    EXPECT_NE(std::string::npos, fGrass.find("getShadow("));

    EXPECT_NE(std::string::npos, aoApply.find("#include \"u_globals.glsl\""));
    EXPECT_NE(std::string::npos, aoApply.find("#include \"i_coords.glsl\""));
    EXPECT_EQ(std::string::npos, aoApply.find("u_screeneffect.glsl"));
    EXPECT_NE(std::string::npos, aoApply.find("sGBufDepth"));
    EXPECT_NE(std::string::npos, aoApply.find("contactShadow("));
}

TEST(StepCShader, ggx_specular_sun_lights_envmask_and_water_guard) {
    auto opaq = readShader("f_rtr_opaqmodel.glsl");
    ASSERT_FALSE(opaq.empty());

    EXPECT_NE(std::string::npos, opaq.find("ggxDistribution("));
    EXPECT_NE(std::string::npos, opaq.find("ggxGeometrySchlick("));
    EXPECT_NE(std::string::npos, opaq.find("ggxSpecular("));
    EXPECT_NE(std::string::npos, opaq.find("fresnelSchlickRoughness("));
    EXPECT_NE(std::string::npos, opaq.find("uObjectLights"));
    EXPECT_NE(std::string::npos, opaq.find("uLights"));
    EXPECT_NE(std::string::npos, opaq.find("uAtmosSunDir"));
    EXPECT_NE(std::string::npos, opaq.find("1.0 - mainTexSample.a"));
    EXPECT_NE(std::string::npos, opaq.find("multiplier <= 0.0"));

    auto atmosWaterDecl = opaq.find("bool atmosWater =");
    auto surfaceDetailDecl = opaq.find("bool surfaceDetail =");
    ASSERT_NE(std::string::npos, atmosWaterDecl);
    ASSERT_NE(std::string::npos, surfaceDetailDecl);
    EXPECT_LT(atmosWaterDecl, surfaceDetailDecl);
    EXPECT_NE(std::string::npos, opaq.find("isFeatureEnabled(FEATURE_SURFACEDETAIL) && !atmosWater"));
}

TEST(StepDShader, face_skin_wrap_diffuse_and_eye_cornea_catchlight) {
    auto opaq = readShader("f_rtr_opaqmodel.glsl");
    ASSERT_FALSE(opaq.empty());

    EXPECT_NE(std::string::npos, opaq.find("eyeCorneaSpecular("));
    EXPECT_NE(std::string::npos, opaq.find("uSurfaceParams.z"));
    EXPECT_NE(std::string::npos, opaq.find("uSurfaceParams.w"));
    EXPECT_NE(std::string::npos, opaq.find("uSurfaceParams.w <= 0.5"));
    EXPECT_NE(std::string::npos, opaq.find("enhancedSkinEye"));
    EXPECT_NE(std::string::npos, opaq.find("sssTint"));
    EXPECT_NE(std::string::npos, opaq.find("uForceSight.x <= 0.5"));
}

TEST(StepE3Shader, character_roughness_unshackled_and_envmap_hemi_ibl) {
    auto opaq = readShader("f_rtr_opaqmodel.glsl");
    ASSERT_FALSE(opaq.empty());

    EXPECT_NE(std::string::npos, opaq.find("mix(0.28, 0.58, faceSkin)"));
    EXPECT_NE(std::string::npos, opaq.find("hemiProbe"));
    EXPECT_NE(std::string::npos, opaq.find("envTintMix"));
    EXPECT_NE(std::string::npos, opaq.find("charAmbRelief"));
}

TEST(StepE4Shader, steep_pom_cavity_ao_and_backward_compat_gate) {
    auto opaq = readShader("f_rtr_opaqmodel.glsl");
    ASSERT_FALSE(opaq.empty());

    EXPECT_NE(std::string::npos, opaq.find("steepParallaxUV("));
    EXPECT_NE(std::string::npos, opaq.find("pomSelfShadow("));
    EXPECT_NE(std::string::npos, opaq.find("textureGrad(sMaterialMap"));
    EXPECT_NE(std::string::npos, opaq.find("materialSample.b > 0.015"));
    EXPECT_NE(std::string::npos, opaq.find("cavityAO"));
    EXPECT_NE(std::string::npos, opaq.find("!isFeatureEnabled(FEATURE_HASHEDALPHATEST)"));
}

TEST(StepF1SkyShader, volumetric_clouds_physical_scattering_and_aerial_perspective) {
    auto skyInc = readShader("i_sky.glsl");
    auto opaq = readShader("f_rtr_opaqmodel.glsl");
    ASSERT_FALSE(skyInc.empty());
    ASSERT_FALSE(opaq.empty());

    EXPECT_EQ(std::string::npos, skyInc.find("#include"));
    EXPECT_NE(std::string::npos, skyInc.find("skyShellDist("));
    EXPECT_NE(std::string::npos, skyInc.find("skyEvalAtmosphere("));
    EXPECT_NE(std::string::npos, skyInc.find("skyWorley3D("));
    EXPECT_NE(std::string::npos, skyInc.find("skyMarchClouds("));
    EXPECT_NE(std::string::npos, skyInc.find("skyRenderFull("));

    EXPECT_NE(std::string::npos, opaq.find("#include \"i_sky.glsl\""));
    EXPECT_NE(std::string::npos, opaq.find("skyRenderFull("));
    EXPECT_NE(std::string::npos, opaq.find("skyEvalAtmosphere("));
}

TEST(StepF2WeatherShader, sky_advection_surface_wetness_and_gpu_precipitation) {
    auto globals = readShader("u_globals.glsl");
    auto skyInc = readShader("i_sky.glsl");
    auto waterInc = readShader("i_water.glsl");
    auto opaq = readShader("f_rtr_opaqmodel.glsl");
    auto volComp = readShader("f_pp_volcomp.glsl");
    ASSERT_FALSE(globals.empty());
    ASSERT_FALSE(skyInc.empty());
    ASSERT_FALSE(waterInc.empty());
    ASSERT_FALSE(opaq.empty());
    ASSERT_FALSE(volComp.empty());

    EXPECT_NE(std::string::npos, globals.find("uWeatherParams"));
    EXPECT_NE(std::string::npos, globals.find("uWeatherConfig"));

    EXPECT_EQ(std::string::npos, skyInc.find("#include"));
    EXPECT_NE(std::string::npos, skyInc.find("driftKm"));

    EXPECT_EQ(std::string::npos, waterInc.find("#include"));
    EXPECT_NE(std::string::npos, waterInc.find("waterRainRipples("));

    EXPECT_NE(std::string::npos, opaq.find("puddleMask"));
    EXPECT_NE(std::string::npos, opaq.find("charRivulet"));
    EXPECT_NE(std::string::npos, opaq.find("sunCloudTrans"));

    EXPECT_NE(std::string::npos, volComp.find("#include \"u_globals.glsl\""));
    EXPECT_NE(std::string::npos, volComp.find("sShadowMap"));
    EXPECT_EQ(std::string::npos, volComp.find("u_screeneffect.glsl"));
}

TEST(StepF3WowForeverShader, sky_height_fog_assao_detail_water_and_catmull_taa) {
    auto skyInc = readShader("i_sky.glsl");
    auto waterInc = readShader("i_water.glsl");
    auto opaq = readShader("f_rtr_opaqmodel.glsl");
    auto grass = readShader("f_rtr_grass.glsl");
    auto aoApply = readShader("f_pp_aoapply.glsl");
    auto taa = readShader("f_pp_taa.glsl");
    ASSERT_FALSE(skyInc.empty());
    ASSERT_FALSE(waterInc.empty());
    ASSERT_FALSE(opaq.empty());
    ASSERT_FALSE(grass.empty());
    ASSERT_FALSE(aoApply.empty());
    ASSERT_FALSE(taa.empty());

    EXPECT_EQ(std::string::npos, skyInc.find("#include"));
    EXPECT_NE(std::string::npos, skyInc.find("skyEvalWeatherFog("));

    EXPECT_EQ(std::string::npos, waterInc.find("#include"));
    EXPECT_NE(std::string::npos, waterInc.find("waterSampleSkyWeather("));

    EXPECT_NE(std::string::npos, opaq.find("skyEvalWeatherFog("));
    EXPECT_NE(std::string::npos, grass.find("skyEvalWeatherFog("));
    EXPECT_NE(std::string::npos, aoApply.find("multiBounceAO"));
    EXPECT_NE(std::string::npos, aoApply.find("detailCrevice"));
    EXPECT_NE(std::string::npos, taa.find("sampleHistoryCatmullRom("));
}

TEST(StepF4WowForeverShader, sky_hemisphere_clouds_particulate_rain_and_foliage) {
    auto skyInc = readShader("i_sky.glsl");
    auto waterInc = readShader("i_water.glsl");
    auto opaq = readShader("f_rtr_opaqmodel.glsl");
    auto grass = readShader("f_rtr_grass.glsl");
    auto volComp = readShader("f_pp_volcomp.glsl");
    ASSERT_FALSE(skyInc.empty());
    ASSERT_FALSE(waterInc.empty());
    ASSERT_FALSE(opaq.empty());
    ASSERT_FALSE(grass.empty());
    ASSERT_FALSE(volComp.empty());

    EXPECT_EQ(std::string::npos, skyInc.find("#include"));
    EXPECT_EQ(std::string::npos, waterInc.find("#include"));
    EXPECT_NE(std::string::npos, skyInc.find("skyEvalHemisphereIrradiance("));
    EXPECT_NE(std::string::npos, skyInc.find("skyAccumulateCloudStep("));
    EXPECT_NE(std::string::npos, opaq.find("skyEvalHemisphereIrradiance("));
    EXPECT_NE(std::string::npos, opaq.find("foliageBacklight"));
    EXPECT_NE(std::string::npos, grass.find("skyEvalHemisphereIrradiance("));
    EXPECT_NE(std::string::npos, volComp.find("splashSpray"));
}

TEST(StepF6ReflectionsAndRefraction, metallic_conductor_ssr_npc_water_and_snell_refraction) {
    auto skyInc = readShader("i_sky.glsl");
    auto waterInc = readShader("i_water.glsl");
    auto opaq = readShader("f_rtr_opaqmodel.glsl");
    auto ssr = readShader("f_pp_ssr.glsl");
    auto oitModel = readShader("f_oit_model.glsl");
    ASSERT_FALSE(skyInc.empty());
    ASSERT_FALSE(waterInc.empty());
    ASSERT_FALSE(opaq.empty());
    ASSERT_FALSE(ssr.empty());
    ASSERT_FALSE(oitModel.empty());

    EXPECT_EQ(std::string::npos, skyInc.find("#include"));
    EXPECT_EQ(std::string::npos, waterInc.find("#include"));
    EXPECT_NE(std::string::npos, waterInc.find("waterCausticPattern("));
    EXPECT_NE(std::string::npos, opaq.find("ssrSmoothness"));
    EXPECT_NE(std::string::npos, ssr.find("smoothViewNormal("));
    EXPECT_NE(std::string::npos, ssr.find("conductorTint"));
    EXPECT_NE(std::string::npos, oitModel.find("sSSR"));
    EXPECT_NE(std::string::npos, oitModel.find("refrOff"));
}

TEST(StepF7GraphicsPolishAndPerf, adaptive_cloud_steps_horizon_shoulder_and_facet_softening) {
    auto skyInc = readShader("i_sky.glsl");
    auto opaq = readShader("f_rtr_opaqmodel.glsl");
    ASSERT_FALSE(skyInc.empty());
    ASSERT_FALSE(opaq.empty());

    EXPECT_EQ(std::string::npos, skyInc.find("#include"));
    EXPECT_NE(std::string::npos, skyInc.find("steps = int(mix(26.0, 18.0"));
    EXPECT_NE(std::string::npos, skyInc.find("skyHighlightShoulder("));
    EXPECT_NE(std::string::npos, skyInc.find("worleyGate"));
    EXPECT_NE(std::string::npos, opaq.find("facetCrease"));
    EXPECT_NE(std::string::npos, opaq.find("worldSlopeSoft"));
}

TEST(StepF7GraphicsPolishAndPerf, night_outdoor_lightmap_and_rim_scale_by_sky_day_factor) {
    auto opaq = readShader("f_rtr_opaqmodel.glsl");
    ASSERT_FALSE(opaq.empty());

    auto dayFactor = opaq.find("float skyDayFactor = clamp(uAtmosParams.w, 0.0, 1.0);");
    auto nightFloor = opaq.find("vec3 nightFloor = mix(vec3(0.32, 0.38, 0.52), vec3(0.56), skyDayFactor);");
    auto nightLm = opaq.find("lit *= mix(vec3(0.42, 0.50, 0.68), vec3(1.0), skyDayFactor);");
    auto viewRim = opaq.find("mix(0.35, 1.0, skyDayFactor)");

    EXPECT_NE(std::string::npos, dayFactor);
    EXPECT_NE(std::string::npos, nightFloor);
    EXPECT_NE(std::string::npos, nightLm);
    EXPECT_NE(std::string::npos, viewRim);
    EXPECT_EQ(std::string::npos, opaq.find("smoothstep(0.55, 1.05, sunPeak)"));
    EXPECT_LT(dayFactor, nightFloor);
    EXPECT_LT(dayFactor, nightLm);
    EXPECT_LT(nightLm, viewRim);
}

TEST(KjkT23BBodyMarksShader, body_marks_include_locals_and_stealth_oit_isolation) {
    auto bodyInc = readShader("i_bodymarks.glsl");
    auto locals = readShader("u_locals.glsl");
    auto opaq = readShader("f_rtr_opaqmodel.glsl");
    auto pbr = readShader("f_pbr_opaqmodel.glsl");
    auto oit = readShader("f_oit_model.glsl");
    ASSERT_FALSE(bodyInc.empty());
    ASSERT_FALSE(locals.empty());
    ASSERT_FALSE(opaq.empty());
    ASSERT_FALSE(pbr.empty());
    ASSERT_FALSE(oit.empty());

    EXPECT_EQ(std::string::npos, bodyInc.find("#include"));
    EXPECT_NE(std::string::npos, bodyInc.find("evalBodyMarks("));

    EXPECT_NE(std::string::npos, locals.find("FEATURE_BODYMARKS"));
    EXPECT_NE(std::string::npos, locals.find("MAX_BODY_MARKS"));
    EXPECT_NE(std::string::npos, locals.find("uBodyMarks"));
    EXPECT_NE(std::string::npos, locals.find("uNumBodyMarks"));

    EXPECT_NE(std::string::npos, opaq.find("#include \"i_bodymarks.glsl\""));
    EXPECT_NE(std::string::npos, opaq.find("FEATURE_BODYMARKS"));
    EXPECT_NE(std::string::npos, opaq.find("evalBodyMarks("));

    EXPECT_NE(std::string::npos, pbr.find("#include \"i_bodymarks.glsl\""));
    EXPECT_NE(std::string::npos, pbr.find("FEATURE_BODYMARKS"));
    EXPECT_NE(std::string::npos, pbr.find("evalBodyMarks("));

    EXPECT_EQ(std::string::npos, oit.find("FEATURE_BODYMARKS"));
    EXPECT_EQ(std::string::npos, oit.find("evalBodyMarks"));
}
