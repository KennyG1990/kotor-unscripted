#include "u_globals.glsl"
#include "u_locals.glsl"

#include "i_fog.glsl"
#include "i_forcesight.glsl"
#include "i_hash.glsl"
#include "i_lighting.glsl"
#include "i_math.glsl"

#include "i_envmap.glsl"
#include "i_hashedalpha.glsl"
#include "i_normalmap.glsl"
#include "i_shadowmap.glsl"
#include "i_water.glsl"
#include "i_sky.glsl"
#include "i_bodymarks.glsl"

uniform sampler2D sMainTex;
uniform sampler2D sNormalMap;
uniform sampler2D sMaterialMap;
uniform sampler2D sLightmap;
uniform sampler2D sEnvMap;
uniform sampler2DArray sBumpMapArray;
uniform sampler2DArray sShadowMap;
uniform samplerCube sEnvMapCube;
uniform samplerCube sShadowMapCube;

in vec4 fragPosWorld;
in vec3 fragNormalWorld;
in mat3 fragTBN;
in vec2 fragUV1;
in vec2 fragUV2;
in vec3 fragObjectAmbient;
in vec3 fragObjectDiffuse;
in vec3 fragObjectLightDir;

layout(location = 0) out vec4 fragColor;
layout(location = 1) out vec4 fragHilights;

vec3 sanitizeHDR(vec3 c) {
    return vec3(
        (isnan(c.r) || isinf(c.r)) ? 0.0 : clamp(c.r, 0.0, 60000.0),
        (isnan(c.g) || isinf(c.g)) ? 0.0 : clamp(c.g, 0.0, 60000.0),
        (isnan(c.b) || isinf(c.b)) ? 0.0 : clamp(c.b, 0.0, 60000.0));
}

vec3 evalLightProbe(vec3 n) {
    vec3 w = n * n;
    vec3 xCol = (n.x >= 0.0) ? uLightProbe[0].rgb : uLightProbe[1].rgb;
    vec3 yCol = (n.y >= 0.0) ? uLightProbe[2].rgb : uLightProbe[3].rgb;
    vec3 zCol = (n.z >= 0.0) ? uLightProbe[4].rgb : uLightProbe[5].rgb;
    return w.x * xCol + w.y * yCol + w.z * zCol;
}

float evalContactShadow(vec3 worldPos, vec3 geomN) {
    if (uContactShadowParams.w <= 0.5 || uContactShadowParams.x < 0.5) {
        return 1.0;
    }
    int count = min(int(uContactShadowParams.x + 0.5), MAX_CONTACT_SHADOW_CAPSULES);
    float reach = max(uContactShadowParams.y, 0.05);
    float maxDarken = clamp(uContactShadowParams.z, 0.0, 0.85);
    float vis = 1.0;
    for (int i = 0; i < count; ++i) {
        vec4 br = uContactShadowCapsules[i].baseRadius;
        vec4 ts = uContactShadowCapsules[i].topStrength;
        float r = br.w;
        if (r <= 1e-4 || ts.w <= 1e-4) {
            continue;
        }
        vec3 capMin = min(br.xyz, ts.xyz) - vec3(r + reach);
        vec3 capMax = max(br.xyz, ts.xyz) + vec3(r + reach);
        if (any(lessThan(worldPos, capMin)) || any(greaterThan(worldPos, capMax))) {
            continue;
        }
        vec3 ab = ts.xyz - br.xyz;
        float abLen2 = max(dot(ab, ab), 1e-6);
        float t = clamp(dot(worldPos - br.xyz, ab) / abLen2, 0.0, 1.0);
        vec3 closest = br.xyz + ab * t;
        vec3 toCap = closest - worldPos;
        float dist = length(toCap);
        float gap = max(dist - r, 0.0);
        if (gap >= reach) {
            continue;
        }
        float facing = smoothstep(-0.12, 0.45, dot(geomN, toCap / max(dist, 1e-4)));
        float occ = (1.0 - smoothstep(0.0, reach, gap)) * facing * ts.w;
        vis *= (1.0 - occ * maxDarken);
    }
    return clamp(vis, 1.0 - maxDarken, 1.0);
}

float ggxDistribution(float NdotH, float alpha) {
    float a2 = alpha * alpha;
    float d = NdotH * NdotH * (a2 - 1.0) + 1.0;
    return a2 / (3.14159265 * d * d + 1e-6);
}

float ggxGeometrySchlick(float NdotX, float k) {
    return NdotX / (NdotX * (1.0 - k) + k + 1e-6);
}

vec3 ggxSpecular(vec3 N, vec3 V, vec3 L, float rough, vec3 F0) {
    float NdotL = max(dot(N, L), 0.0);
    float NdotV = max(dot(N, V), 1e-4);
    if (NdotL <= 0.0) {
        return vec3(0.0);
    }
    vec3 H = normalize(L + V);
    float NdotH = max(dot(N, H), 0.0);
    float HdotV = max(dot(H, V), 0.0);
    float r = clamp(rough, 0.14, 0.96);
    float alpha = r * r;
    float k = (r + 1.0) * (r + 1.0) * 0.125;
    float D = ggxDistribution(NdotH, alpha);
    float G = ggxGeometrySchlick(NdotV, k) * ggxGeometrySchlick(NdotL, k);
    vec3 F = F0 + (1.0 - F0) * pow(clamp(1.0 - HdotV, 0.0, 1.0), 5.0);
    vec3 spec = (D * G * F) / (4.0 * NdotV * NdotL + 1e-4);
    return min(spec * NdotL, vec3(2.2));
}

vec3 fresnelSchlickRoughness(float cosTheta, vec3 F0, float rough) {
    return F0 + (max(vec3(1.0 - rough), F0) - F0) * pow(clamp(1.0 - cosTheta, 0.0, 1.0), 5.0);
}

float eyeCorneaSpecular(vec3 N, vec3 V, vec3 L) {
    float NdotL = max(dot(N, L), 0.0);
    float NdotV = max(dot(N, V), 1e-4);
    if (NdotL <= 0.0) {
        return 0.0;
    }
    vec3 H = normalize(L + V);
    float NdotH = max(dot(N, H), 0.0);
    float HdotV = max(dot(H, V), 0.0);
    const float alpha = 0.0081; // rough ~ 0.09 wet cornea pinpoint catchlight
    float D = ggxDistribution(NdotH, alpha);
    const float k = 0.148;
    float G = ggxGeometrySchlick(NdotV, k) * ggxGeometrySchlick(NdotL, k);
    float F = 0.04 + 0.96 * pow(clamp(1.0 - HdotV, 0.0, 1.0), 5.0);
    return min((D * G * F) / (4.0 * NdotV * NdotL + 1e-4) * NdotL, 1.8);
}

vec2 steepParallaxUV(sampler2D matMap, vec2 baseUV, vec3 viewDirTS, float heightScale, vec2 dUVdx, vec2 dUVdy) {
    if (viewDirTS.z <= 0.06 || heightScale <= 1e-4) {
        return baseUV;
    }
    float numLayers = mix(16.0, 8.0, clamp(viewDirTS.z, 0.0, 1.0));
    float layerDepth = 1.0 / numLayers;
    vec2 P = (viewDirTS.xy / (viewDirTS.z + 0.30)) * heightScale;
    vec2 deltaUV = P / numLayers;

    vec2 currentUV = baseUV;
    float currentLayerDepth = 0.0;
    float currentDepthMap = 1.0 - textureGrad(matMap, currentUV, dUVdx, dUVdy).b;

    for (int i = 0; i < 16; ++i) {
        if (currentLayerDepth >= currentDepthMap || float(i) >= numLayers) {
            break;
        }
        currentUV -= deltaUV;
        currentDepthMap = 1.0 - textureGrad(matMap, currentUV, dUVdx, dUVdy).b;
        currentLayerDepth += layerDepth;
    }

    vec2 prevUV = currentUV + deltaUV;
    float afterDepth = currentDepthMap - currentLayerDepth;
    float beforeDepth = (1.0 - textureGrad(matMap, prevUV, dUVdx, dUVdy).b) - (currentLayerDepth - layerDepth);
    float denomW = afterDepth - beforeDepth;
    float weight = (abs(denomW) > 1e-5) ? clamp(afterDepth / denomW, 0.0, 1.0) : 0.0;
    return mix(currentUV, prevUV, weight);
}

float pomSelfShadow(sampler2D matMap, vec2 pomUV, float startHeight, vec3 lightDirTS, float heightScale, vec2 dUVdx, vec2 dUVdy) {
    if (lightDirTS.z <= 0.10 || heightScale <= 1e-4 || startHeight >= 0.96) {
        return 1.0;
    }
    vec2 stepUV = (lightDirTS.xy / (lightDirTS.z + 0.30)) * heightScale * 0.25;
    float heightStep = (1.0 - startHeight) * 0.25;
    vec2 sampleUV = pomUV;
    float rayH = startHeight;
    float maxOccl = 0.0;
    for (int i = 1; i <= 4; ++i) {
        sampleUV += stepUV;
        rayH += heightStep;
        float h = textureGrad(matMap, sampleUV, dUVdx, dUVdy).b;
        maxOccl = max(maxOccl, (h - rayH) * (1.0 - 0.14 * float(i)));
    }
    return clamp(1.0 - maxOccl * 1.15, 0.58, 1.0);
}

void main() {
    vec2 uv = vec2(uUV * vec3(fragUV1, 1.0));
    vec2 dUVdx = dFdx(uv);
    vec2 dUVdy = dFdy(uv);
    vec4 mainTexSample = texture(sMainTex, uv);
    if (!isFeatureEnabled(FEATURE_ENVMAP)) {
        if (isFeatureEnabled(FEATURE_HASHEDALPHATEST)) {
            hashedAlphaTest(mainTexSample.a, fragPosWorld.xyz);
        } else if (mainTexSample.a == 0.0) {
            discard;
        }
    }
    if (isFeatureEnabled(FEATURE_BACKGROUND) && uAtmosParams.x > 0.5 && uForceSight.x <= 0.5) {
        vec3 skyDir = normalize(fragPosWorld.xyz - uCameraPosition.xyz);
        vec3 sunDir = normalize(uAtmosSunDir.xyz);
        vec3 skyCol = skyRenderFull(
            skyDir,
            sunDir,
            uAtmosSunDir.w,
            mainTexSample.rgb,
            uAtmosZenithColor.rgb,
            uAtmosHorizonColor.rgb,
            uAtmosSunColor.rgb,
            uAtmosSunColor.w,
            uAtmosShadowTint.rgb,
            uAtmosShadowTint.w,
            uAtmosZenithColor.w,
            uAtmosHorizonColor.w,
            gl_FragCoord.xy,
            uShadowNoiseFrame,
            uWeatherParams,
            uWeatherConfig);
        fragColor = vec4(skyCol, uParticleParams.y > 0.5 ? 0.0 : 1.0);
        fragHilights = vec4(0.0, 0.0, 0.0, 1.0);
        return;
    }
    bool atmosWater = isFeatureEnabled(FEATURE_WATER) && (uAtmosParams.x > 0.5 || uAtmosParams.w > 0.5) && uForceSight.x <= 0.5;
    float faceSkin = clamp(uSurfaceParams.z, 0.0, 1.0);
    float eyeSpec = clamp(uSurfaceParams.w, 0.0, 1.0);
    vec3 geomNormal = normalize(fragNormalWorld);
    vec3 viewPos = uCameraPosition.xyz - fragPosWorld.xyz;
    float viewDist = length(viewPos);
    vec3 viewDir = viewPos / max(viewDist, 1e-4);

    // Surface detail (Tier 4): generated normal and material maps. The
    // baked light (lightmap) and the per-vertex object light carry no
    // direction per pixel, so the mapped normal shades them against the
    // direction their light mostly comes from: the object lights' weighted
    // direction, or for baked light the sun / sky-tilted normal. Off, none
    // of this runs.
    bool surfaceDetail = isFeatureEnabled(FEATURE_SURFACEDETAIL) && !atmosWater && uSurfaceParams.w <= 0.5;
    float surfaceStrength = uSurfaceParams.x;
    vec2 shadeUV = uv;
    vec4 materialSample = vec4(1.0, 0.0, 0.0, 1.0);
    bool usePom = false;
    float pomScale = 0.0;
    vec3 pomT = vec3(1.0, 0.0, 0.0);
    vec3 pomB = vec3(0.0, 1.0, 0.0);
    vec3 pomN = geomNormal;
    if (surfaceDetail && isFeatureEnabled(FEATURE_MATERIALMAP)) {
        materialSample = textureGrad(sMaterialMap, uv, dUVdx, dUVdy);
        if (materialSample.b > 0.015 && isFeatureEnabled(FEATURE_NORMALMAP) && !isFeatureEnabled(FEATURE_HASHEDALPHATEST) && faceSkin <= 0.01 && uForceSight.x <= 0.5) {
            float tLen = length(fragTBN[0]);
            float bLen = length(fragTBN[1]);
            float nLen = length(fragTBN[2]);
            if (tLen > 1e-4 && bLen > 1e-4 && nLen > 1e-4) {
                pomT = fragTBN[0] / tLen;
                pomB = fragTBN[1] / bLen;
                pomN = fragTBN[2] / nLen;
                vec3 viewDirTS = normalize(vec3(dot(viewDir, pomT), dot(viewDir, pomB), dot(viewDir, pomN)));
                float distFade = smoothstep(38.0, 8.0, viewDist);
                pomScale = (isFeatureEnabled(FEATURE_OBJECTLIGHTS) ? 0.012 : 0.042) * surfaceStrength * distFade;
                if (pomScale > 0.001 && viewDirTS.z > 0.06) {
                    shadeUV = steepParallaxUV(sMaterialMap, uv, viewDirTS, pomScale, dUVdx, dUVdy);
                    mainTexSample = textureGrad(sMainTex, shadeUV, dUVdx, dUVdy);
                    materialSample = textureGrad(sMaterialMap, shadeUV, dUVdx, dUVdy);
                    usePom = true;
                }
            }
        }
    }

    vec3 normal = geomNormal;
    if (isFeatureEnabled(FEATURE_NORMALMAP) && !atmosWater && uSurfaceParams.w <= 0.5) {
        vec3 mapped = normalFromNormalMap(sNormalMap, shadeUV, fragTBN);
        float mappedLen = length(mapped);
        if (mappedLen > 1e-4) {
            normal = mapped / mappedLen;
        }
    } else if (isFeatureEnabled(FEATURE_BUMPMAP)) {
        normal = normalFromBumpMap(sBumpMapArray, uv, fragTBN);
    }

    float detail = 1.0;
    float roughness = 1.0;
    float specularHint = 0.0;
    float cavityAO = 1.0;
    float pomShadow = 1.0;
    vec3 keyDir = geomNormal;
    if (surfaceDetail) {
        if (isFeatureEnabled(FEATURE_NORMALMAP)) {
            normal = normalize(mix(geomNormal, normal, surfaceStrength));
        }
        if (isFeatureEnabled(FEATURE_MATERIALMAP)) {
            roughness = materialSample.r;
            specularHint = materialSample.g;
            cavityAO = mix(1.0, clamp(materialSample.a, 0.25, 1.0), surfaceStrength * 0.85);
        }
        vec3 bakedSkyDir = normalize(geomNormal + 0.5 * vec3(0.35, 0.25, 0.9));
        if (isFeatureEnabled(FEATURE_OBJECTLIGHTS) && dot(fragObjectLightDir, fragObjectLightDir) > 1e-8) {
            keyDir = normalize(fragObjectLightDir);
        } else if (uAtmosParams.x > 0.5 && uForceSight.x <= 0.5) {
            vec3 sunDir = normalize(uAtmosSunDir.xyz);
            float sunFacing = smoothstep(-0.15, 0.35, dot(geomNormal, sunDir));
            keyDir = normalize(mix(bakedSkyDir, sunDir, sunFacing * 0.78));
        } else {
            keyDir = bakedSkyDir;
        }
        if (usePom) {
            vec3 keyDirTS = normalize(vec3(dot(keyDir, pomT), dot(keyDir, pomB), dot(keyDir, pomN)));
            pomShadow = pomSelfShadow(sMaterialMap, shadeUV, materialSample.b, keyDirTS, pomScale, dUVdx, dUVdy);
        }
        // Exactly 1 where the mapped normal is the vertex normal.
        detail = clamp((max(dot(normal, keyDir), 0.0) + 0.25) / (max(dot(geomNormal, keyDir), 0.0) + 0.25), 0.35, 1.6);
    }

    vec3 ambient = vec3(0.0);
    vec3 diffuse = vec3(0.0);
    vec3 keyLight = vec3(0.0);
    if (isFeatureEnabled(FEATURE_LIGHTMAP)) {
        vec4 lightmapSample = texture(sLightmap, fragUV2);
        diffuse += detail * lightmapSample.rgb;
        keyLight += lightmapSample.rgb;
    } else if (!isFeatureEnabled(FEATURE_STATIC) && !isFeatureEnabled(FEATURE_OBJECTLIGHTS)) {
        ambient += uAmbientColor.rgb * uWorldAmbientColor.rgb;
    }
    if (isFeatureEnabled(FEATURE_OBJECTLIGHTS)) {
        // Lit per vertex in v_model (fixed-function look), optionally modulated by 6-dir room light probes.
        float charAmbRelief = mix(0.68, 0.42, faceSkin);
        vec3 objAmb = fragObjectAmbient;
        vec3 objDiff = fragObjectDiffuse;
        if (isFeatureEnabled(FEATURE_LIGHTPROBES) && uForceSight.x <= 0.5) {
            float probeW = clamp(uLightProbe[0].w, 0.0, 1.0);
            vec3 probeIrr = max(evalLightProbe(normal), vec3(0.05));
            vec3 flatAmb = (!isFeatureEnabled(FEATURE_LIGHTMAP) && !isFeatureEnabled(FEATURE_STATIC))
                               ? clamp(uAmbientColor.rgb * uWorldAmbientColor.rgb, 0.0, 1.0)
                               : vec3(0.0);
            vec3 extraAmb = max(fragObjectAmbient - flatAmb, vec3(0.0));
            objAmb = mix(flatAmb, probeIrr * uAmbientColor.rgb, probeW * 0.85) + extraAmb;
            objDiff *= mix(1.0, 0.82, probeW);
        }
        ambient += (surfaceDetail ? mix(1.0, detail, charAmbRelief) : 1.0) * objAmb;
        diffuse += detail * objDiff;
        keyLight += objDiff;
    }
    for (int i = 0; i < uNumLights; ++i) {
        if (isFeatureEnabled(FEATURE_OBJECTLIGHTS)) {
            break;
        }
        if (isFeatureEnabled(FEATURE_STATIC) && uLights[i].dynamicType != LIGHT_DYNAMIC_TYPE_ALL) {
            continue;
        }
        vec3 lightPos = uLights[i].position.xyz - fragPosWorld.xyz;
        float lightDist = length(lightPos);
        if (lightDist > uLights[i].radius) { // reach ends at the radius (was compared with radius squared)
            continue;
        }
        vec3 lightDir = lightPos / max(1e-4, lightDist);
        float diff = max(0.0, dot(normal, lightDir));
        float attenuation = lightAttenuationQuadratic(uLights[i], lightDist);
        vec3 lightColor = uLights[i].color.rgb;
        if (uLights[i].ambientOnly) {
            ambient += uLights[i].multiplier * attenuation * uAmbientColor.rgb * lightColor;
        } else {
            diffuse += uLights[i].multiplier * diff * attenuation * uDiffuseColor.rgb * lightColor;
        }
    }
    ambient *= cavityAO;
    diffuse = diffuse * (cavityAO * pomShadow) + uSelfIllumColor.rgb;
    vec3 eyePos = (uView * fragPosWorld).xyz;
    float shadow = isFeatureEnabled(FEATURE_SHADOWS)
                       ? getShadow(eyePos, fragPosWorld.xyz, surfaceDetail ? geomNormal : normal, sShadowMap, sShadowMapCube)
                       : 0.0;
    // Lighting is exact up to 1 (retail saturation); the headroom above it, up to
    // uLightClamp with tone mapping, is approached smoothly. A hard clamp let
    // several overlapping lights drive a surface to the ceiling, which the
    // curve then showed as a blown-out white patch (doors under a bolt's light).
    bool outdoorLit = (uAtmosParams.x > 0.5 && !isFeatureEnabled(FEATURE_BACKGROUND) && uForceSight.x <= 0.5);
    vec3 outdoorSunDir = vec3(0.0, 0.0, 1.0);
    vec3 hemiIrr = vec3(1.0);
    float sunCloudTrans = 1.0;
    vec3 shadowFill = vec3(0.0);
    if (outdoorLit) {
        outdoorSunDir = normalize(uAtmosSunDir.xyz);
        sunCloudTrans = 1.0 - clamp(uWeatherConfig.y, 0.0, 1.0) * 0.80;
        hemiIrr = skyEvalHemisphereIrradiance(
            normal,
            outdoorSunDir,
            uAtmosZenithColor.rgb,
            uAtmosHorizonColor.rgb,
            uAtmosSunColor.rgb,
            uAtmosShadowTint.rgb,
            uWeatherParams,
            uWeatherConfig);
        if (isFeatureEnabled(FEATURE_LIGHTMAP)) {
            vec3 skyFill = clamp(mix(vec3(0.28), hemiIrr * 0.58, 0.72), vec3(0.14), vec3(0.54));
            shadowFill = shadow * max(vec3(0.0), diffuse) * skyFill;
        }
    }
    float contactVis = 1.0;
    if (!isFeatureEnabled(FEATURE_OBJECTLIGHTS) && !isFeatureEnabled(FEATURE_BACKGROUND) && uForceSight.x <= 0.5) {
        contactVis = mix(1.0, evalContactShadow(fragPosWorld.xyz, geomNormal), 1.0 - shadow * 0.45);
    }
    vec3 litSum = (ambient + (1.0 - shadow) * max(vec3(0.0), diffuse) + shadowFill) * contactVis;
    float headroom = max(uLightClamp - 1.0, 1e-4);
    vec3 lit = min(litSum, vec3(1.0)) + headroom * (1.0 - exp(-max(litSum - 1.0, vec3(0.0)) / headroom));
    vec3 foliageBacklight = vec3(0.0);
    if (outdoorLit) {
        float NdotSun = dot(normal, outdoorSunDir);
        float sunVis = (1.0 - shadow) * smoothstep(-0.08, 0.42, NdotSun);
        bool isChar = isFeatureEnabled(FEATURE_OBJECTLIGHTS);
        float strength = isChar ? mix(0.55, 0.34, faceSkin) : 0.85;

        float sunPeak = max(uAtmosSunColor.r, max(uAtmosSunColor.g, uAtmosSunColor.b));
        float skyDayFactor = clamp(uAtmosParams.w, 0.0, 1.0);
        vec3 sunNorm = uAtmosSunColor.rgb / max(sunPeak, 1.0);
        vec3 warmLift = mix(vec3(1.0), sunNorm * 1.14, (isChar ? 0.30 : 0.48) * sunVis * strength * sunCloudTrans);
        vec3 nightFloor = mix(vec3(0.32, 0.38, 0.52), vec3(0.56), skyDayFactor);
        vec3 hemiBalanced = clamp(hemiIrr * 0.96, nightFloor, vec3(1.16));
        vec3 hemiShade = isChar
                             ? mix(vec3(1.0), hemiBalanced, 0.24 * (1.0 - sunVis * sunCloudTrans * 0.65))
                             : mix(vec3(1.0), hemiBalanced, mix(0.28, 0.58, clamp(uWeatherConfig.y * 0.7 + (1.0 - sunVis * sunCloudTrans) * 0.4, 0.0, 1.0)));
        lit *= warmLift * hemiShade;
        if (!isChar && isFeatureEnabled(FEATURE_LIGHTMAP)) {
            lit *= mix(vec3(0.42, 0.50, 0.68), vec3(1.0), skyDayFactor);
        }

        float viewRim = pow(clamp(1.0 - dot(normal, viewDir), 0.0, 1.0), 3.0);
        lit += sunNorm * (viewRim * sunVis * sunCloudTrans * 0.14 * strength * mix(0.35, 1.0, skyDayFactor));

        if (isFeatureEnabled(FEATURE_HASHEDALPHATEST) && !isChar && !atmosWater) {
            float leafMask = smoothstep(0.04, 0.28, mainTexSample.g - mainTexSample.r * 0.48);
            float backCos = max(dot(-viewDir, outdoorSunDir), 0.0);
            float leafSSS = (0.18 + 0.82 * pow(backCos, 3.0)) * leafMask * sunCloudTrans * (1.0 - shadow * 0.65);
            foliageBacklight = mainTexSample.rgb * vec3(1.08, 1.16, 0.68) * sunNorm * (leafSSS * 0.42);
        }
    }
    vec3 color = lit * mainTexSample.rgb + foliageBacklight;
    float wetAmount = 0.0;
    float puddleMask = 0.0;
    float charRivulet = 0.0;
    float worldSlopeSoft = 0.0;
    float facetCrease = 0.0;
    if (uAtmosParams.x > 0.5 && !isFeatureEnabled(FEATURE_BACKGROUND) && !atmosWater && uForceSight.x <= 0.5 && eyeSpec <= 0.5) {
        float wetness = clamp(uWeatherParams.y, 0.0, 1.0);
        if (wetness > 0.01) {
            bool isChar = isFeatureEnabled(FEATURE_OBJECTLIGHTS);
            if (isChar) {
                float charShelter = 1.0 - shadow * 0.88;
                vec2 windDir2D = (dot(uWeatherConfig.zw, uWeatherConfig.zw) > 0.01) ? normalize(uWeatherConfig.zw) : vec2(0.76, -0.65);
                float topCatch = smoothstep(-0.25, 0.72, geomNormal.z);
                float windCatch = max(dot(geomNormal.xy, -windDir2D), 0.0);
                wetAmount = wetness * charShelter * clamp(0.42 + 0.46 * topCatch + 0.22 * windCatch, 0.0, 1.0);
                float riv1 = waterNoise(vec2(geomNormal.x * 5.2 + geomNormal.y * 3.4, fragPosWorld.z * 6.8 + uAtmosSunDir.w * 2.4));
                float riv2 = waterNoise(vec2(geomNormal.y * 8.1 - geomNormal.x * 4.9, fragPosWorld.z * 13.5 + uAtmosSunDir.w * 3.6));
                charRivulet = smoothstep(0.52, 0.85, riv1 * 0.62 + riv2 * 0.38) * (1.0 - abs(geomNormal.z) * 0.60) * wetAmount;

                if (viewDist < 14.0 && wetAmount > 0.05) {
                    float epsD = 0.018;
                    float b0 = waterNoise(shadeUV * 44.0);
                    float bx = waterNoise((shadeUV + vec2(epsD, 0.0)) * 44.0);
                    float by = waterNoise((shadeUV + vec2(0.0, epsD)) * 44.0);
                    float rivWave = sin(fragPosWorld.z * 26.0 + uAtmosSunDir.w * 5.2 + riv1 * 6.283) * charRivulet;
                    vec2 dropGrad = (vec2(b0 - bx, b0 - by) / epsD) * 0.012 + vec2(rivWave * 0.14, riv1 * 0.10 - 0.05);
                    float nearDropFade = smoothstep(14.0, 2.5, viewDist) * wetAmount * 0.22;
                    vec3 beadT;
                    vec3 beadB;
                    if (isFeatureEnabled(FEATURE_NORMALMAP) && length(fragTBN[0]) > 1e-4 && length(fragTBN[1]) > 1e-4) {
                        beadT = normalize(fragTBN[0]);
                        beadB = normalize(fragTBN[1]);
                    } else {
                        vec3 upAxis = abs(geomNormal.z) < 0.999 ? vec3(0.0, 0.0, 1.0) : vec3(1.0, 0.0, 0.0);
                        beadT = normalize(cross(upAxis, geomNormal));
                        beadB = normalize(cross(geomNormal, beadT));
                    }
                    normal = normalize(normal + (beadT * dropGrad.x + beadB * dropGrad.y) * nearDropFade);
                }

                if (faceSkin > 0.01) {
                    color *= mix(1.0, 0.93, wetAmount);
                } else {
                    float charEnv = isFeatureEnabled(FEATURE_ENVMAP) ? clamp(1.0 - mainTexSample.a, 0.0, 1.0) : 0.0;
                    float charPorosity = mix(0.78, 0.08, max(charEnv, specularHint * 0.70));
                    color *= mix(1.0, 1.0 - 0.38 * charPorosity, clamp(wetAmount * (0.80 + 0.20 * charRivulet), 0.0, 1.0));
                    color = mix(color, color * clamp(mainTexSample.rgb * 1.25 + vec3(0.18), vec3(0.45), vec3(1.15)), wetAmount * charPorosity * 0.26);
                }
            } else if (faceSkin <= 0.01) {
                float roofExposure = 1.0 - shadow * 0.78;
                float wetUp = smoothstep(0.15, 0.85, geomNormal.z);
                wetAmount = wetness * roofExposure * mix(0.28, 1.0, wetUp);
                facetCrease = clamp(length(fwidth(geomNormal)) * 6.5, 0.0, 1.0);
                float edgeOrganic = (waterNoise(fragPosWorld.xy * 1.35 + vec2(12.4, 5.7)) - 0.5) * 0.085;
                worldSlopeSoft = smoothstep(0.80, 0.965, geomNormal.z + edgeOrganic);
                if (worldSlopeSoft > 0.005) {
                    float pn = waterNoise(fragPosWorld.xy * 0.28) * 0.62
                             + waterNoise(fragPosWorld.xy * 0.72 + vec2(4.1, 7.9)) * 0.26
                             + waterNoise(fragPosWorld.xy * 1.85 - vec2(9.3, 3.4)) * 0.12;
                    puddleMask = smoothstep(0.57, 0.80, pn) * worldSlopeSoft * (1.0 - 0.55 * facetCrease) * wetAmount;
                }
                if (wetAmount > 0.04) {
                    vec2 swellGrad = (vec2(
                        waterNoise(fragPosWorld.xy * 0.52 + vec2(3.1, 8.4)),
                        waterNoise(fragPosWorld.xy * 0.52 + vec2(11.7, 2.6))) - 0.5) * 0.065;
                    vec3 softGroundN = normalize(geomNormal + vec3(swellGrad * wetAmount, 0.0));
                    normal = normalize(mix(normal, softGroundN, wetAmount * 0.28 * (1.0 - puddleMask)));
                }
                if (puddleMask > 0.01) {
                    vec2 rippleGrad = vec2(0.0);
                    if (uWeatherConfig.x > 0.5 && uWeatherConfig.x < 1.5 && uWeatherParams.x > 0.05 && viewDist < 26.0) {
                        rippleGrad = waterRainRipples(fragPosWorld.xy, uAtmosSunDir.w, viewDist, uWeatherParams.x) * 1.35;
                    }
                    vec3 puddleN = normalize(vec3(-rippleGrad.x, -rippleGrad.y, 1.0));
                    normal = normalize(mix(normal, puddleN, smoothstep(0.0, 0.35, puddleMask) * 0.95));
                }
                float porosity = (surfaceDetail && isFeatureEnabled(FEATURE_MATERIALMAP)) ? clamp(0.90 - specularHint * 0.65, 0.15, 0.95) : 0.72;
                color *= mix(1.0, 1.0 - 0.44 * porosity, clamp(wetAmount * 0.65 + puddleMask * 0.35, 0.0, 1.0));
            }
        }
    }
    float envScale = 1.0;
    float envTintMix = 0.0;
    float ssrMetallic = 0.0;
    float ssrSmoothness = 0.0;
    if (surfaceDetail && isFeatureEnabled(FEATURE_MATERIALMAP) && uForceSight.x <= 0.5) {
        float metallic = 0.0;
        float effRough = clamp(roughness, 0.24, 0.96);
        if (isFeatureEnabled(FEATURE_ENVMAP)) {
            float envMask = clamp(1.0 - mainTexSample.a, 0.0, 1.0);
            metallic = clamp(max(specularHint * envMask, envMask * 0.85), 0.0, 0.95);
            effRough = clamp(mix(max(roughness, 0.54), max(0.16, roughness * 0.48), envMask), 0.16, 0.96);
        } else {
            metallic = clamp(specularHint * 0.55, 0.0, 0.55);
            if (isFeatureEnabled(FEATURE_OBJECTLIGHTS)) {
                effRough = max(effRough, mix(0.28, 0.58, faceSkin));
            }
        }
        effRough = mix(effRough, mix(0.09, 0.22, facetCrease), clamp(puddleMask * 0.86 + wetAmount * 0.40 + charRivulet * 0.28, 0.0, 0.90));
        if (!isFeatureEnabled(FEATURE_OBJECTLIGHTS)) {
            effRough = max(effRough, facetCrease * 0.36 * wetAmount);
        }
        vec3 F0 = mix(vec3(0.04), max(mainTexSample.rgb, vec3(0.04)), metallic);
        color *= (1.0 - metallic * 0.10);

        float sunCloudTrans = 1.0 - clamp(uWeatherConfig.y, 0.0, 1.0) * 0.82;
        vec3 ggxSpec = vec3(0.0);
        float outdoorLightGate = smoothstep(0.12, 0.45, max(lit.r, max(lit.g, lit.b)));
        if (uAtmosParams.x > 0.5) {
            vec3 sunDir = normalize(uAtmosSunDir.xyz);
            vec3 sunNorm = uAtmosSunColor.rgb / max(max(uAtmosSunColor.r, max(uAtmosSunColor.g, uAtmosSunColor.b)), 1.0);
            ggxSpec += (1.0 - shadow) * outdoorLightGate * sunNorm * (0.95 * sunCloudTrans) * ggxSpecular(normal, viewDir, sunDir, effRough, F0);
        }
        if (isFeatureEnabled(FEATURE_OBJECTLIGHTS)) {
            for (int i = 0; i < uNumObjectLights; ++i) {
                if (uObjectLights[i].ambientOnly || uObjectLights[i].multiplier <= 0.0 || uObjectLights[i].radius <= 1e-4) {
                    continue;
                }
                vec3 lightPos = uObjectLights[i].position.xyz - fragPosWorld.xyz;
                float lightDist = length(lightPos);
                vec3 lightDir = lightPos / max(1e-4, lightDist);
                float att = objectLightAttenuation(uObjectLights[i].radius, lightDist);
                vec3 radiance = min(max(uObjectLights[i].color.rgb, vec3(0.0)) * uObjectLights[i].multiplier * att, vec3(2.2));
                ggxSpec += radiance * 0.85 * ggxSpecular(normal, viewDir, lightDir, effRough, F0);
            }
        } else {
            float staticSpecGate = isFeatureEnabled(FEATURE_LIGHTMAP) ? smoothstep(0.015, 0.14, max(lit.r, max(lit.g, lit.b))) : 1.0;
            for (int i = 0; i < uNumLights; ++i) {
                if (uLights[i].ambientOnly || uLights[i].multiplier <= 0.0 || uLights[i].radius <= 1e-4) {
                    continue;
                }
                vec3 lightPos = uLights[i].position.xyz - fragPosWorld.xyz;
                float lightDist = length(lightPos);
                if (lightDist > uLights[i].radius) {
                    continue;
                }
                vec3 lightDir = lightPos / max(1e-4, lightDist);
                float att = lightAttenuationQuadratic(uLights[i], lightDist);
                bool isDynamicLight = (uLights[i].dynamicType == LIGHT_DYNAMIC_TYPE_ALL);
                float lightWeight = isDynamicLight ? 1.0 : (0.70 * staticSpecGate);
                vec3 radiance = min(max(uLights[i].color.rgb, vec3(0.0)) * uLights[i].multiplier * att * lightWeight, vec3(2.2));
                ggxSpec += radiance * ggxSpecular(normal, viewDir, lightDir, effRough, F0);
            }
        }
        float keySpecGain = (uAtmosParams.x > 0.5) ? (mix(0.28, 0.46, metallic) * sunCloudTrans) : mix(0.44, 0.68, metallic);
        ggxSpec += (1.0 - shadow) * keySpecGain * min(keyLight, vec3(1.0)) * ggxSpecular(normal, viewDir, keyDir, max(effRough, 0.26), F0);

        float NdotV = max(dot(normal, viewDir), 0.0);
        vec3 Fenv = fresnelSchlickRoughness(NdotV, F0, effRough);
        vec3 R = reflect(-viewDir, normal);
        float faceSpecCalm = 1.0 - 0.55 * faceSkin;
        if (uAtmosParams.x > 0.5) {
            vec3 sunDir = normalize(uAtmosSunDir.xyz);
            vec3 sunNorm = uAtmosSunColor.rgb / max(max(uAtmosSunColor.r, max(uAtmosSunColor.g, uAtmosSunColor.b)), 1.0);
            vec3 skyProbe = skyEvalAtmosphere(
                normalize(vec3(R.xy, max(R.z, 0.02))),
                sunDir,
                uAtmosZenithColor.rgb,
                uAtmosHorizonColor.rgb,
                uAtmosSunColor.rgb,
                uAtmosShadowTint.rgb);
            vec3 groundBounce = uAtmosShadowTint.rgb * 0.42 + uAtmosHorizonColor.rgb * 0.22;
            vec3 hemiProbe = mix(groundBounce, skyProbe, smoothstep(-0.22, 0.18, R.z));
            float glintExp = mix(4.0, 26.0, 1.0 - effRough);
            vec3 sunGlint = sunNorm * pow(max(dot(R, sunDir), 0.0), glintExp) * (0.52 * sunCloudTrans * (1.0 - effRough) * (1.0 - shadow));
            float iblGain = mix(0.36, 0.82, metallic) * faceSpecCalm;
            ggxSpec += (hemiProbe + sunGlint) * Fenv * (iblGain * outdoorLightGate * mix(0.40, 1.0, 1.0 - shadow));
        } else {
            vec3 indoorBase = min(lit, vec3(1.0));
            if (isFeatureEnabled(FEATURE_OBJECTLIGHTS) && isFeatureEnabled(FEATURE_LIGHTPROBES)) {
                indoorBase = mix(indoorBase, max(evalLightProbe(R), vec3(0.06)), clamp(uLightProbe[0].w, 0.0, 1.0) * 0.70);
            }
            vec3 indoorProbe = mix(indoorBase * 0.48, indoorBase * 1.18, smoothstep(-0.35, 0.45, R.z));
            float iblGain = mix(0.30, 0.72, metallic) * faceSpecCalm;
            ggxSpec += indoorProbe * Fenv * iblGain;
        }

        ggxSpec *= mix(0.45, 1.0, cavityAO * pomShadow);
        color += surfaceStrength * ggxSpec;
        envScale = mix(1.0, clamp((0.28 - 0.22 * effRough) * (0.45 + 0.55 * metallic), 0.05, 0.24), surfaceStrength);
        envTintMix = surfaceStrength * (0.55 + 0.35 * metallic);
        ssrMetallic = metallic;
        ssrSmoothness = clamp(1.0 - effRough, 0.0, 1.0);
    }
    if (uAtmosParams.x > 0.5 && !isFeatureEnabled(FEATURE_BACKGROUND) && !atmosWater && uForceSight.x <= 0.5 && eyeSpec <= 0.5 && (wetAmount > 0.01 || uWeatherParams.w > 0.005)) {
        bool isChar = isFeatureEnabled(FEATURE_OBJECTLIGHTS);
        float NdotV = max(dot(normal, viewDir), 0.0);
        float wetMask = isChar ? mix(0.22, 0.34, charRivulet) : mix(0.16, 0.72, puddleMask);
        float wetF = (0.04 + 0.96 * pow(clamp(1.0 - NdotV, 0.0, 1.0), 4.0)) * wetAmount * wetMask;
        vec3 wetSkyTint = mix(uAtmosHorizonColor.rgb, uAtmosZenithColor.rgb * 0.85 + vec3(0.24, 0.31, 0.42), 0.55);
        color += wetSkyTint * wetF * (0.38 + 0.35 * uWeatherParams.w);
        if (isChar && wetAmount > 0.01) {
            if (faceSkin <= 0.01 && !(surfaceDetail && isFeatureEnabled(FEATURE_MATERIALMAP))) {
                float sunCloudTransChar = 1.0 - clamp(uWeatherConfig.y, 0.0, 1.0) * 0.82;
                float coatRough = mix(0.30, 0.11, clamp(wetAmount * 0.75 + charRivulet * 0.45, 0.0, 1.0));
                vec3 coatSpec = vec3(0.0);
                vec3 sunDir = normalize(uAtmosSunDir.xyz);
                vec3 sunNorm = uAtmosSunColor.rgb / max(max(uAtmosSunColor.r, max(uAtmosSunColor.g, uAtmosSunColor.b)), 1.0);
                coatSpec += (1.0 - shadow) * sunNorm * (0.75 * sunCloudTransChar) * ggxSpecular(normal, viewDir, sunDir, coatRough, vec3(0.04));
                for (int i = 0; i < uNumObjectLights; ++i) {
                    if (uObjectLights[i].ambientOnly || uObjectLights[i].multiplier <= 0.0 || uObjectLights[i].radius <= 1e-4) {
                        continue;
                    }
                    vec3 lightPos = uObjectLights[i].position.xyz - fragPosWorld.xyz;
                    float lightDist = length(lightPos);
                    vec3 lightDir = lightPos / max(1e-4, lightDist);
                    float att = objectLightAttenuation(uObjectLights[i].radius, lightDist);
                    vec3 radiance = min(max(uObjectLights[i].color.rgb, vec3(0.0)) * uObjectLights[i].multiplier * att, vec3(1.8));
                    coatSpec += radiance * ggxSpecular(normal, viewDir, lightDir, coatRough, vec3(0.04));
                }
                vec3 envR = reflect(-viewDir, normal);
                coatSpec += wetSkyTint * ((0.35 + 0.65 * max(envR.z, 0.0)) * (0.04 + 0.96 * pow(clamp(1.0 - NdotV, 0.0, 1.0), 4.0)) * 0.55);
                color += coatSpec * wetAmount;
            }
            color += wetSkyTint * (charRivulet * (0.10 + 0.16 * pow(clamp(1.0 - NdotV, 0.0, 1.0), 3.0)));
        }
        if (uWeatherParams.w > 0.005 && faceSkin <= 0.01) {
            float flashDiffuse = 0.25 + 0.75 * max(normal.z, 0.0);
            color += mainTexSample.rgb * vec3(0.45, 0.60, 1.05) * (uWeatherParams.w * 0.11 * flashDiffuse * (1.0 - shadow * 0.65));
        }
    }
    bool enhancedSkinEye = (uAtmosParams.x > 0.5 || uAtmosParams.w > 0.5) && uForceSight.x <= 0.5 && !atmosWater;
    if (enhancedSkinEye && faceSkin > 0.01) {
        vec3 albedoSafe = max(mainTexSample.rgb, vec3(0.02));
        vec3 sssTint = mix(vec3(0.94, 0.44, 0.28), normalize(albedoSafe) * vec3(1.16, 0.86, 0.72), 0.50);
        vec3 sssLight = vec3(0.0);
        vec3 skinSpec = vec3(0.0);
        float specScale = surfaceDetail ? 0.25 : 0.55;
        float sunCloudTransSkin = 1.0 - clamp(uWeatherConfig.y, 0.0, 1.0) * 0.82;
        float skinRough = mix(0.64, 0.13, clamp(wetAmount * 0.82 + charRivulet * 0.35, 0.0, 1.0));
        vec3 skinF0 = mix(vec3(0.028), vec3(0.046), wetAmount);
        float effSpecScale = mix(specScale, 0.96, wetAmount);
        if (uAtmosParams.x > 0.5) {
            vec3 sunDir = normalize(uAtmosSunDir.xyz);
            vec3 sunNorm = uAtmosSunColor.rgb / max(max(uAtmosSunColor.r, max(uAtmosSunColor.g, uAtmosSunColor.b)), 1.0);
            float NdotS = dot(normal, sunDir);
            float wrapS = clamp((NdotS + 0.35) / 1.35, 0.0, 1.0);
            float scatterS = max(wrapS - max(NdotS, 0.0), 0.0) * smoothstep(-0.35, 0.20, NdotS);
            float sunVisSkin = 1.0 - shadow * 0.5;
            sssLight += sunVisSkin * sunNorm * scatterS * 0.55;
            skinSpec += sunVisSkin * sunNorm * (effSpecScale * 0.55 * sunCloudTransSkin) * ggxSpecular(normal, viewDir, sunDir, skinRough, skinF0);
        }
        if (isFeatureEnabled(FEATURE_OBJECTLIGHTS)) {
            for (int i = 0; i < uNumObjectLights; ++i) {
                if (uObjectLights[i].ambientOnly || uObjectLights[i].multiplier <= 0.0 || uObjectLights[i].radius <= 1e-4) {
                    continue;
                }
                vec3 lightPos = uObjectLights[i].position.xyz - fragPosWorld.xyz;
                float lightDist = length(lightPos);
                vec3 lightDir = lightPos / max(1e-4, lightDist);
                float att = objectLightAttenuation(uObjectLights[i].radius, lightDist);
                vec3 radiance = min(max(uObjectLights[i].color.rgb, vec3(0.0)) * uObjectLights[i].multiplier * att, vec3(1.8));
                float NdotL = dot(normal, lightDir);
                float wrapL = clamp((NdotL + 0.38) / 1.38, 0.0, 1.0);
                float scatterL = max(wrapL - max(NdotL, 0.0), 0.0) * smoothstep(-0.38, 0.25, NdotL);
                sssLight += radiance * scatterL * 0.65;
                skinSpec += radiance * effSpecScale * ggxSpecular(normal, viewDir, lightDir, skinRough, skinF0);
            }
        }
        float NdotV = max(dot(normal, viewDir), 0.0);
        if (uAtmosParams.x > 0.5 && wetAmount > 0.01) {
            vec3 skinEnvR = reflect(-viewDir, normal);
            vec3 skinSkySheen = mix(uAtmosHorizonColor.rgb, uAtmosZenithColor.rgb * 0.85 + vec3(0.28, 0.36, 0.48), 0.55);
            skinSpec += skinSkySheen * ((0.35 + 0.65 * max(skinEnvR.z, 0.0)) * (0.04 + 0.42 * pow(clamp(1.0 - NdotV, 0.0, 1.0), 4.0)) * wetAmount * (0.42 + 0.45 * uWeatherParams.w));
            if (uWeatherParams.w > 0.005) {
                skinSpec += vec3(0.55, 0.72, 1.25) * ggxSpecular(normal, viewDir, normalize(vec3(0.25, 0.25, 0.92)), skinRough, skinF0) * (uWeatherParams.w * wetAmount * 0.85);
            }
        }
        float skinRim = pow(clamp(1.0 - NdotV, 0.0, 1.0), 3.2);
        vec3 rimCol = (uAtmosParams.x > 0.5)
                          ? mix(uAtmosHorizonColor.rgb, uAtmosSunColor.rgb * 0.5, 0.35)
                          : max(lit, vec3(0.12));
        color += faceSkin * (sssLight * sssTint * mainTexSample.rgb * 0.85 + skinSpec + rimCol * sssTint * mainTexSample.rgb * skinRim * 0.14);
    }
    if (enhancedSkinEye && eyeSpec > 0.01) {
        vec3 eyeGlint = vec3(0.0);
        if (uAtmosParams.x > 0.5) {
            vec3 sunDir = normalize(uAtmosSunDir.xyz);
            vec3 sunNorm = uAtmosSunColor.rgb / max(max(uAtmosSunColor.r, max(uAtmosSunColor.g, uAtmosSunColor.b)), 1.0);
            eyeGlint += (1.0 - shadow * 0.6) * sunNorm * 1.15 * eyeCorneaSpecular(geomNormal, viewDir, sunDir);
        }
        if (isFeatureEnabled(FEATURE_OBJECTLIGHTS)) {
            for (int i = 0; i < uNumObjectLights; ++i) {
                if (uObjectLights[i].ambientOnly || uObjectLights[i].multiplier <= 0.0 || uObjectLights[i].radius <= 1e-4) {
                    continue;
                }
                vec3 lightPos = uObjectLights[i].position.xyz - fragPosWorld.xyz;
                float lightDist = length(lightPos);
                vec3 lightDir = lightPos / max(1e-4, lightDist);
                float att = objectLightAttenuation(uObjectLights[i].radius, lightDist);
                vec3 radiance = min(max(uObjectLights[i].color.rgb, vec3(0.0)) * uObjectLights[i].multiplier * att, vec3(1.8));
                eyeGlint += radiance * 1.05 * eyeCorneaSpecular(geomNormal, viewDir, lightDir);
            }
        }
        vec3 skyKey = normalize(viewDir * 0.65 + vec3(0.25, 0.20, 0.72));
        vec3 skyTint = (uAtmosParams.x > 0.5) ? mix(uAtmosHorizonColor.rgb, vec3(1.0), 0.45) : max(lit, vec3(0.35));
        eyeGlint += skyTint * 0.42 * eyeCorneaSpecular(geomNormal, viewDir, skyKey);
        float NdotV = max(dot(geomNormal, viewDir), 0.0);
        float wetFresnel = 0.04 + 0.32 * pow(clamp(1.0 - NdotV, 0.0, 1.0), 4.0);
        color += eyeSpec * (min(eyeGlint, vec3(1.6)) + skyTint * wetFresnel * 0.18 + mainTexSample.rgb * 0.05);
    }
    if (uForceSight.x > 0.5) {
        // Force Sight (upstream #356): the lit colour turns grey.
        color = forceSightGrey(color);
    } else if (atmosWater) {
        vec3 envSample = vec3(0.0);
        if (isFeatureEnabled(FEATURE_ENVMAP)) {
            vec3 envR = reflect(-viewDir, normal);
            envSample = sampleEnvMap(sEnvMap, sEnvMapCube, envR).rgb;
        }
        bool outdoorAtmos = (uAtmosParams.x > 0.5) && (max(lit.r, max(lit.g, lit.b)) > 0.08);
        vec3 sunDir = normalize(uAtmosSunDir.xyz);
        vec3 sunNorm = uAtmosSunColor.rgb / max(max(uAtmosSunColor.r, max(uAtmosSunColor.g, uAtmosSunColor.b)), 1.0);
        if (abs(geomNormal.z) < 0.45) {
            color = waterShadeWaterfall(fragPosWorld.xyz, color, sunNorm, outdoorAtmos, uAtmosSunDir.w);
        } else {
            float waterFresnel = 0.5;
            color = waterShadeSurface(
                fragPosWorld.xyz,
                viewDir,
                length(viewPos),
                color,
                envSample,
                uAtmosSunDir.w,
                outdoorAtmos,
                sunDir,
                uAtmosSunColor.rgb,
                uAtmosZenithColor.rgb,
                uAtmosHorizonColor.rgb,
                uAtmosShadowTint.rgb,
                uAtmosZenithColor.w,
                uAtmosHorizonColor.w,
                uAtmosSunColor.w,
                (uWeatherConfig.x > 0.5 && uWeatherConfig.x < 1.5) ? uWeatherParams.x : 0.0,
                uWeatherConfig,
                uWeatherParams.w,
                waterFresnel);
        }
        if (isFeatureEnabled(FEATURE_FOG)) {
            float fog = getFog(fragPosWorld.xyz);
            vec3 waterFog = outdoorAtmos ? mix(uFogColor.rgb, uAtmosHorizonColor.rgb, 0.78) : uFogColor.rgb;
            color = mix(color, waterFog, outdoorAtmos ? fog * 0.45 : fog);
        }
        fragColor = vec4(sanitizeHDR(color), uParticleParams.y > 0.5 ? 0.97 : 1.0);
        fragHilights = vec4(0.0, 0.0, 0.0, 1.0);
        return;
    } else if (isFeatureEnabled(FEATURE_ENVMAP)) {
        vec3 R = reflect(-viewDir, normal);
        vec4 envmapSample = sampleEnvMap(sEnvMap, sEnvMapCube, R);
        float envLuma = dot(envmapSample.rgb, vec3(0.2126, 0.7152, 0.0722));
        vec3 envChroma = mix(envmapSample.rgb, vec3(envLuma) * mix(vec3(1.0), max(mainTexSample.rgb * 1.35, vec3(0.25)), 0.65), envTintMix);
        color += envChroma * (1.0 - mainTexSample.a) * envScale;
    }
    vec3 bodyMarkGlow = vec3(0.0);
    if (isFeatureEnabled(FEATURE_BODYMARKS) && uNumBodyMarks > 0 && uForceSight.x <= 0.5 && !atmosWater && !isFeatureEnabled(FEATURE_BACKGROUND)) {
        float bodyMarkChar = 0.0;
        evalBodyMarks(fragPosWorld.xyz, geomNormal, bodyMarkChar, bodyMarkGlow);
        color = mix(color, color * vec3(0.08, 0.06, 0.055) + vec3(0.020, 0.017, 0.015), bodyMarkChar);
        color += bodyMarkGlow;
    }
    vec3 skyFogCol = uFogColor.rgb;
    bool hasSkyFog = false;
    if (uAtmosParams.x > 0.5 && !isFeatureEnabled(FEATURE_BACKGROUND) && !atmosWater && uForceSight.x <= 0.5) {
        float atmosFog = skyEvalWeatherFog(
            fragPosWorld.xyz,
            uCameraPosition.xyz,
            viewDist,
            normalize(uAtmosSunDir.xyz),
            uAtmosZenithColor.rgb,
            uAtmosHorizonColor.rgb,
            uAtmosSunColor.rgb,
            uAtmosShadowTint.rgb,
            uAtmosParams.y,
            uWeatherParams,
            uWeatherConfig,
            skyFogCol);
        hasSkyFog = true;
        color = mix(color, skyFogCol, atmosFog);
    }
    if (isFeatureEnabled(FEATURE_FOG)) {
        float fog = getFog(fragPosWorld.xyz);
        vec3 targetFog = hasSkyFog ? mix(uFogColor.rgb, skyFogCol, 0.80) : uFogColor.rgb;
        color = mix(color, targetFog, hasSkyFog ? (fog * 0.55) : fog);
    }
    color = sanitizeHDR(color);
    vec3 hilights = sanitizeHDR(max(step(1e-4, uSelfIllumColor.rgb) * step(0.95, color) * color, step(0.65, bodyMarkGlow) * bodyMarkGlow * 0.85));
    // With reflections on, the alpha carries metallic/puddle reflectivity up
    // to 0.89 (leaving > 0.90 reserved for opaque water / GTAO skip sentinel).
    float envMask = isFeatureEnabled(FEATURE_ENVMAP) ? clamp(1.0 - mainTexSample.a, 0.0, 1.0) : 0.0;
    float envRefl = envMask * mix(0.95, clamp(0.35 + 0.78 * ssrSmoothness, 0.25, 1.0),
                                  (surfaceDetail && isFeatureEnabled(FEATURE_MATERIALMAP)) ? surfaceStrength : 0.0);
    float sheenDrive = max(ssrMetallic * 0.85 + ssrSmoothness * 0.25, ssrSmoothness * 0.52 * smoothstep(0.24, 0.68, ssrSmoothness));
    float matRefl = (surfaceDetail && isFeatureEnabled(FEATURE_MATERIALMAP) && faceSkin <= 0.01 && eyeSpec <= 0.01 && uForceSight.x <= 0.5)
                        ? clamp(sheenDrive * smoothstep(0.26, 0.68, ssrSmoothness) * surfaceStrength, 0.0, 0.80)
                        : 0.0;
    float reflectivity = max(envRefl, matRefl);
    if (wetAmount > 0.01 && !isFeatureEnabled(FEATURE_OBJECTLIGHTS)) {
        float wetRefl = clamp(wetAmount * (0.06 + 0.70 * puddleMask) * worldSlopeSoft * (1.0 - 0.55 * facetCrease), 0.0, 0.78);
        reflectivity = max(reflectivity, wetRefl);
    }
    reflectivity = min(0.89, reflectivity);
    fragColor = vec4(color, uParticleParams.y > 0.5 ? reflectivity : 1.0);
    fragHilights = vec4(hilights, 1.0);
}
