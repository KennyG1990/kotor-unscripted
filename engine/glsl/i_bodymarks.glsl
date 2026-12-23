void evalBodyMarks(vec3 worldPos, vec3 geomNormal, out float outCharMask, out vec3 outGlow) {
    outCharMask = 0.0;
    outGlow = vec3(0.0);
    int count = min(uNumBodyMarks, MAX_BODY_MARKS);
    for (int i = 0; i < count; ++i) {
        vec4 pr = uBodyMarks[i].posRadius;
        vec4 nl = uBodyMarks[i].normalLen;
        vec4 tg = uBodyMarks[i].tangentGlow;
        vec4 gc = uBodyMarks[i].glowColorChar;

        float nLen = length(nl.xyz);
        float tLen = length(tg.xyz);
        if (nLen < 1e-4 || tLen < 1e-4) {
            continue;
        }
        vec3 C = pr.xyz;
        float halfW = max(pr.w, 1e-4);
        vec3 M = nl.xyz / nLen;
        float halfL = max(nl.w, halfW);
        vec3 T = normalize(tg.xyz - dot(tg.xyz, M) * M);
        float glowA = max(tg.w, 0.0);
        vec3 glowCol = max(gc.rgb, vec3(0.0));
        float charA = clamp(gc.w, 0.0, 1.0);

        vec3 B = normalize(cross(M, T));
        vec3 d = worldPos - C;
        float u = dot(d, T);
        float v = dot(d, B);
        float w = dot(d, M);

        // Front-facing rejection prevents marks from bleeding onto the creature's back.
        float facing = smoothstep(0.08, 0.48, dot(geomNormal, M));
        float depthMax = max(halfW * 4.5, 0.22);
        float depthFade = 1.0 - smoothstep(depthMax * 0.45, depthMax, abs(w));

        float segHalf = max(halfL - halfW, 0.0);
        float uCap = u - clamp(u, -segHalf, segHalf);
        float dist = length(vec2(uCap, v));

        // Deterministic mark-local noise keeps charred edges organic without swimming during animation.
        float n = sin(u * 48.0 + v * 31.0) * 0.5 + sin(u * 93.0 - v * 67.0) * 0.5;
        float rNorm = dist / halfW + n * 0.12;

        float cMask = (1.0 - smoothstep(0.55, 1.42, rNorm)) * facing * depthFade * charA;
        outCharMask = max(outCharMask, cMask);

        float coreMask = (1.0 - smoothstep(0.0, 0.85, rNorm)) * facing * depthFade * glowA;
        float hotCenter = (1.0 - smoothstep(0.0, 0.40, rNorm)) * facing * depthFade * glowA;
        outGlow += glowCol * coreMask + vec3(1.1, 0.72, 0.30) * (hotCenter * 0.55 * glowA);
    }
    outCharMask = clamp(outCharMask, 0.0, 0.90);
    outGlow = min(outGlow, vec3(6.0));
}
