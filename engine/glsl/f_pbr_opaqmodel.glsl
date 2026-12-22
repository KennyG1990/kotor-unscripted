#include "u_globals.glsl"
#include "u_locals.glsl"

#include "i_gbuf.glsl"
#include "i_hash.glsl"
#include "i_hashedalpha.glsl"
#include "i_math.glsl"
#include "i_normalmap.glsl"

#include "i_envmap.glsl"
#include "i_bodymarks.glsl"

uniform sampler2D sMainTex;
uniform sampler2D sLightmap;
uniform sampler2D sEnvMap;
uniform sampler2D sNormalMap;
uniform sampler2DArray sBumpMapArray;
uniform samplerCube sEnvMapCube;

in vec4 fragPos;
in vec4 fragPosWorld;
in vec3 fragNormalWorld;
in vec2 fragUV1;
in vec2 fragUV2;
in mat3 fragTBN;

layout(location = 0) out vec4 fragDiffuseColor;
layout(location = 1) out vec4 fragEyeNormal;
layout(location = 2) out vec4 fragLightmapColor;
layout(location = 3) out vec4 fragSelfIllumColor;

vec3 getNormal(vec2 uv) {
    if (isFeatureEnabled(FEATURE_NORMALMAP)) {
        vec3 mapped = normalFromNormalMap(sNormalMap, uv, fragTBN);
        if (isFeatureEnabled(FEATURE_SURFACEDETAIL)) {
            // Surface detail (Tier 4): a generated map, at its strength.
            return normalize(mix(normalize(fragNormalWorld), mapped, uSurfaceParams.x));
        }
        return mapped;
    } else if (isFeatureEnabled(FEATURE_BUMPMAP)) {
        return normalFromBumpMap(sBumpMapArray, uv, fragTBN);
    } else {
        return normalize(fragNormalWorld);
    }
}

void main() {
    vec2 uv = vec2(uUV * vec3(fragUV1, 1.0));
    vec3 normal = getNormal(uv);
    vec4 mainTexSample = texture(sMainTex, uv);

    if (!isFeatureEnabled(FEATURE_ENVMAP)) {
        if (isFeatureEnabled(FEATURE_HASHEDALPHATEST)) {
            hashedAlphaTest(mainTexSample.a, fragPos.xyz);
        } else if (mainTexSample.a == 0.0) {
            discard;
        }
    }

    vec4 diffuseColor = mainTexSample;
    if (isFeatureEnabled(FEATURE_WATER)) {
        diffuseColor *= uWaterAlpha;
    }

    vec3 bodyMarkGlow = vec3(0.0);
    if (isFeatureEnabled(FEATURE_BODYMARKS) && uNumBodyMarks > 0 && uForceSight.x <= 0.5 && !isFeatureEnabled(FEATURE_WATER)) {
        float bodyMarkChar = 0.0;
        evalBodyMarks(fragPosWorld.xyz, normalize(fragNormalWorld), bodyMarkChar, bodyMarkGlow);
        diffuseColor.rgb = mix(diffuseColor.rgb, diffuseColor.rgb * vec3(0.08, 0.06, 0.055) + vec3(0.020, 0.017, 0.015), bodyMarkChar);
    }

    float features = packGeometryFeatures(isFeatureEnabled(FEATURE_ENVMAPCUBE),
                                          isFeatureEnabled(FEATURE_SHADOWS),
                                          isFeatureEnabled(FEATURE_FOG));

    vec3 eyeNormal = transpose(mat3(uViewInv)) * normal;
    eyeNormal = 0.5 * eyeNormal + 0.5;

    fragDiffuseColor = diffuseColor;
    fragLightmapColor = isFeatureEnabled(FEATURE_LIGHTMAP)
                            ? vec4(texture(sLightmap, fragUV2).rgb, features)
                            : vec4(vec3(1.0), features);
    fragSelfIllumColor = vec4(uSelfIllumColor.rgb + bodyMarkGlow, uEnvMapDerivedLayer / 255.0);
    fragEyeNormal = vec4(eyeNormal, 0.0);
}
