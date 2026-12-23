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

#include "reone/scene/bodymarks.h"

#include <algorithm>
#include <array>
#include <cctype>
#include <cmath>
#include <functional>
#include <limits>

#include <glm/ext/matrix_transform.hpp>
#include <glm/geometric.hpp>
#include <glm/gtc/matrix_inverse.hpp>

#include "reone/scene/node/model.h"
#include "reone/scene/node/modelnode.h"

namespace reone {

namespace scene {

namespace {

bool isFiniteVec3(const glm::vec3 &v) {
    return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z);
}

std::string toLowerCopy(const std::string &s) {
    std::string out = s;
    for (char &ch : out) {
        ch = static_cast<char>(std::tolower(static_cast<unsigned char>(ch)));
    }
    return out;
}

glm::vec3 safeNormalize(const glm::vec3 &v, const glm::vec3 &fallback) {
    if (!isFiniteVec3(v)) {
        return fallback;
    }
    const float len = glm::length(v);
    if (len < 1e-4f || !std::isfinite(len)) {
        return fallback;
    }
    return v / len;
}

bool orthonormalizeSurfaceFrame(
    const glm::vec3 &normalIn,
    const glm::vec3 &tangentIn,
    glm::vec3 &normalOut,
    glm::vec3 &tangentOut) {
    if (!isFiniteVec3(normalIn)) {
        return false;
    }
    const float nLen = glm::length(normalIn);
    if (nLen < 1e-4f || !std::isfinite(nLen)) {
        return false;
    }
    normalOut = normalIn / nLen;

    glm::vec3 t = isFiniteVec3(tangentIn)
                      ? (tangentIn - glm::dot(tangentIn, normalOut) * normalOut)
                      : glm::vec3(0.0f);
    float tLen = glm::length(t);
    if (tLen < 1e-4f || !std::isfinite(tLen)) {
        const glm::vec3 fallbackAxis =
            (std::abs(normalOut.z) < 0.9f) ? glm::vec3(0.0f, 0.0f, 1.0f) : glm::vec3(1.0f, 0.0f, 0.0f);
        t = glm::cross(normalOut, fallbackAxis);
        tLen = glm::length(t);
    }
    if (tLen < 1e-4f || !std::isfinite(tLen)) {
        return false;
    }
    tangentOut = t / tLen;
    return true;
}

const ModelNodeSceneNode *resolveFirstBone(
    const ModelSceneNode &root,
    std::initializer_list<const char *> names,
    std::string *resolvedName = nullptr) {
    for (const char *name : names) {
        if (const auto *node = findBodyMarkBone(root, name)) {
            if (resolvedName) {
                *resolvedName = node->modelNode().name();
            }
            return node;
        }
    }
    return nullptr;
}

const ModelNodeSceneNode *findNearestCreatureBone(const ModelSceneNode &root, const glm::vec3 &worldPos) {
    static constexpr std::array<const char *, 12> kCandidateBones {
        "torsoUpr_g",
        "torso_g",
        "torso",
        "pelvis_g",
        "pelvis",
        "rbicep_g",
        "lbicep_g",
        "rforearm_g",
        "lforearm_g",
        "rthigh_g",
        "lthigh_g",
        "impact",
    };
    const ModelNodeSceneNode *best = nullptr;
    float bestDist2 = std::numeric_limits<float>::max();
    for (const char *name : kCandidateBones) {
        const auto *node = findBodyMarkBone(root, name);
        if (!node) {
            continue;
        }
        const glm::vec3 bonePos(node->absoluteTransform()[3]);
        const glm::vec3 diff = bonePos - worldPos;
        const float d2 = glm::dot(diff, diff);
        if (d2 < bestDist2) {
            bestDist2 = d2;
            best = node;
        }
    }
    return best;
}

bool isLimbBoneName(const std::string &name) {
    const std::string low = toLowerCopy(name);
    return low.find("bicep") != std::string::npos ||
           low.find("forearm") != std::string::npos ||
           low.find("thigh") != std::string::npos ||
           low.find("shin") != std::string::npos;
}

} // namespace

BodyHitMarkAppearance evaluateBodyHitMarkAppearance(
    float age,
    float lifetime,
    float intensity) {
    BodyHitMarkAppearance out;
    const float safeLife = std::max(lifetime, 0.001f);
    const float safeAge = std::max(age, 0.0f);
    const float t = std::clamp(safeAge / safeLife, 0.0f, 1.0f);
    const float safeIntensity = std::clamp(std::isfinite(intensity) ? intensity : 1.0f, 0.2f, 2.0f);

    // Phase 1 (~0..50% lifetime): bright molten plasma/blaster heat cools to dark red ember.
    const float coolFrac = std::clamp(t / 0.50f, 0.0f, 1.0f);
    const glm::vec3 hotWhiteOrange(1.85f, 1.15f, 0.48f);
    const glm::vec3 midOrange(1.55f, 0.42f, 0.05f);
    const glm::vec3 coolEmber(0.75f, 0.09f, 0.015f);
    out.glowColor = (coolFrac < 0.42f)
                        ? glm::mix(hotWhiteOrange, midOrange, coolFrac / 0.42f)
                        : glm::mix(midOrange, coolEmber, (coolFrac - 0.42f) / 0.58f);
    out.glowAlpha = (coolFrac < 1.0f) ? (std::pow(1.0f - coolFrac, 1.45f) * safeIntensity) : 0.0f;

    // Phase 2: carbonized scorch halo settles immediately and fades smoothly to zero before expiry.
    const float fadeIn = std::clamp(safeAge / 0.08f, 0.55f, 1.0f);
    const float fadeOut = (t > 0.70f) ? std::clamp(1.0f - (t - 0.70f) / 0.30f, 0.0f, 1.0f) : 1.0f;
    out.charAlpha = std::clamp(0.86f * fadeIn * fadeOut * std::min(safeIntensity, 1.25f), 0.0f, 0.92f);
    return out;
}

bool BodyHitMarkBuffer::add(
    const std::string &boneName,
    const glm::vec3 &localPos,
    const glm::vec3 &localNormal,
    const glm::vec3 &localTangent,
    float halfLength,
    float halfWidth,
    float intensity,
    BodyHitMarkKind kind,
    float lifetime) {
    if (!isFiniteVec3(localPos) || !isFiniteVec3(localNormal) ||
        !std::isfinite(halfLength) || !std::isfinite(halfWidth) ||
        !std::isfinite(intensity) || !std::isfinite(lifetime) ||
        lifetime <= 0.0f) {
        return false;
    }

    glm::vec3 n;
    glm::vec3 t;
    if (!orthonormalizeSurfaceFrame(localNormal, localTangent, n, t)) {
        return false;
    }

    if (_marks.size() >= kMaxBodyHitMarks) {
        _marks.pop_front();
    }

    BodyHitMark mark;
    mark.boneName = boneName;
    mark.localPos = localPos;
    mark.localNormal = n;
    mark.localTangent = t;
    mark.halfLength = std::clamp(halfLength, 0.03f, 0.35f);
    mark.halfWidth = std::clamp(halfWidth, 0.02f, 0.16f);
    mark.age = 0.0f;
    mark.lifetime = std::max(lifetime, 0.1f);
    mark.intensity = std::clamp(intensity, 0.2f, 2.0f);
    mark.kind = kind;
    _marks.push_back(std::move(mark));
    return true;
}

void BodyHitMarkBuffer::update(float dt) {
    if (!std::isfinite(dt) || dt <= 0.0f) {
        return;
    }
    for (auto it = _marks.begin(); it != _marks.end();) {
        it->age += dt;
        if (it->age >= it->lifetime) {
            it = _marks.erase(it);
        } else {
            ++it;
        }
    }
}

const ModelNodeSceneNode *findBodyMarkBone(const ModelSceneNode &root, const std::string &boneName) {
    if (boneName.empty()) {
        return nullptr;
    }
    auto &nonConst = const_cast<ModelSceneNode &>(root);
    if (auto *direct = nonConst.getNodeByName(boneName)) {
        return direct;
    }
    const std::string needle = toLowerCopy(boneName);
    std::function<const ModelNodeSceneNode *(const SceneNode &)> walk =
        [&](const SceneNode &cur) -> const ModelNodeSceneNode * {
        // Stay on this creature's skeleton; ignore attached weapons/heads/accessories.
        if (&cur != &root && cur.type() == SceneNodeType::Model) {
            return nullptr;
        }
        if (cur.type() == SceneNodeType::Dummy || cur.type() == SceneNodeType::Mesh) {
            const auto &mn = static_cast<const ModelNodeSceneNode &>(cur);
            if (toLowerCopy(mn.modelNode().name()) == needle) {
                return &mn;
            }
        }
        for (const auto *child : cur.children()) {
            if (child) {
                if (const auto *found = walk(*child)) {
                    return found;
                }
            }
        }
        return nullptr;
    };
    return walk(root);
}

bool addWorldBodyHitMark(
    ModelSceneNode &root,
    const glm::vec3 &worldPos,
    const glm::vec3 &worldNormal,
    const glm::vec3 &worldTangent,
    BodyHitMarkKind kind,
    float intensity,
    const std::string &preferredBone) {
    if (!isFiniteVec3(worldPos) || !isFiniteVec3(worldNormal) || !std::isfinite(intensity)) {
        return false;
    }
    const ModelNodeSceneNode *bone = findBodyMarkBone(root, preferredBone);
    if (!bone) {
        bone = findNearestCreatureBone(root, worldPos);
    }

    std::string boneName;
    glm::mat4 boneAbs = root.absoluteTransform();
    glm::mat4 boneAbsInv = root.absoluteTransformInverse();
    if (bone) {
        boneName = bone->modelNode().name();
        boneAbs = bone->absoluteTransform();
        boneAbsInv = bone->absoluteTransformInverse();
    }

    const glm::vec3 localPos(boneAbsInv * glm::vec4(worldPos, 1.0f));
    const glm::vec3 localNormal(boneAbsInv * glm::vec4(worldNormal, 0.0f));
    const glm::vec3 localTangent(boneAbsInv * glm::vec4(worldTangent, 0.0f));

    const bool slash = (kind == BodyHitMarkKind::Slash);
    const float halfLength = slash ? 0.165f : 0.052f;
    const float halfWidth = slash ? 0.026f : 0.052f;

    return root.bodyHitMarks().add(
        boneName,
        localPos,
        localNormal,
        localTangent,
        halfLength,
        halfWidth,
        intensity,
        kind,
        kBodyHitMarkLifetime);
}

bool addProceduralBodyHitMark(
    ModelSceneNode &root,
    BodyHitMarkKind kind,
    float intensity,
    const glm::vec3 *incomingDirWorld) {
    const glm::mat4 &rootAbs = root.absoluteTransform();
    const glm::vec3 rootRight = safeNormalize(glm::vec3(rootAbs[0]), glm::vec3(1.0f, 0.0f, 0.0f));
    const glm::vec3 rootFwd = safeNormalize(glm::vec3(rootAbs[1]), glm::vec3(0.0f, 1.0f, 0.0f));
    const glm::vec3 rootUp = safeNormalize(glm::vec3(rootAbs[2]), glm::vec3(0.0f, 0.0f, 1.0f));

    float bodyScale = 1.0f;
    const auto &aabb = root.aabb();
    if (!aabb.isDegenerate()) {
        const float height = aabb.max().z - aabb.min().z;
        if (std::isfinite(height) && height > 0.2f) {
            bodyScale = std::clamp(height / 1.75f, 0.75f, 1.45f);
        }
    }

    const uint32_t slot = root.nextBodyMarkSequence() % static_cast<uint32_t>(kMaxBodyHitMarks);
    const ModelNodeSceneNode *bone = nullptr;
    glm::vec3 worldPos(0.0f);
    glm::vec3 worldNormal(rootFwd);
    float slashAngleDeg = 38.0f;

    switch (slot) {
    case 0:
        bone = resolveFirstBone(root, {"torsoUpr_g", "torso_g", "torso", "pelvis_g", "impact"});
        {
            const glm::vec3 anchor = bone ? glm::vec3(bone->absoluteTransform()[3]) : (glm::vec3(rootAbs[3]) + 1.25f * bodyScale * rootUp);
            worldPos = anchor + (0.045f * rootRight + 0.105f * rootFwd + 0.05f * rootUp) * bodyScale;
            worldNormal = safeNormalize(0.90f * rootFwd + 0.34f * rootRight + 0.14f * rootUp, rootFwd);
            slashAngleDeg = 38.0f;
        }
        break;
    case 1:
        bone = resolveFirstBone(root, {"torso_g", "torso", "torsoUpr_g", "pelvis_g", "impact"});
        {
            const glm::vec3 anchor = bone ? glm::vec3(bone->absoluteTransform()[3]) : (glm::vec3(rootAbs[3]) + 1.05f * bodyScale * rootUp);
            worldPos = anchor + (-0.055f * rootRight + 0.105f * rootFwd + 0.01f * rootUp) * bodyScale;
            worldNormal = safeNormalize(0.90f * rootFwd - 0.36f * rootRight, rootFwd);
            slashAngleDeg = -35.0f;
        }
        break;
    case 2:
        bone = resolveFirstBone(root, {"rbicep_g", "rforearm_g", "torsoUpr_g", "torso_g", "impact"});
        {
            const glm::vec3 anchor = bone ? glm::vec3(bone->absoluteTransform()[3]) : (glm::vec3(rootAbs[3]) + 1.30f * bodyScale * rootUp);
            const bool limb = bone && isLimbBoneName(bone->modelNode().name());
            worldPos = limb
                           ? (anchor + (0.026f * rootRight + 0.042f * rootFwd - 0.085f * rootUp) * bodyScale)
                           : (anchor + (0.095f * rootRight + 0.105f * rootFwd + 0.07f * rootUp) * bodyScale);
            worldNormal = safeNormalize(0.74f * rootFwd + 0.64f * rootRight, rootFwd);
            slashAngleDeg = 55.0f;
        }
        break;
    case 3:
    default:
        bone = resolveFirstBone(root, {"lbicep_g", "lforearm_g", "lthigh_g", "torso_g", "impact"});
        {
            const glm::vec3 anchor = bone ? glm::vec3(bone->absoluteTransform()[3]) : (glm::vec3(rootAbs[3]) + 1.15f * bodyScale * rootUp);
            const bool limb = bone && isLimbBoneName(bone->modelNode().name());
            worldPos = limb
                           ? (anchor + (-0.026f * rootRight + 0.042f * rootFwd - 0.085f * rootUp) * bodyScale)
                           : (anchor + (-0.095f * rootRight + 0.105f * rootFwd - 0.02f * rootUp) * bodyScale);
            worldNormal = safeNormalize(0.74f * rootFwd - 0.64f * rootRight, rootFwd);
            slashAngleDeg = -48.0f;
        }
        break;
    }

    if (incomingDirWorld && isFiniteVec3(*incomingDirWorld)) {
        const glm::vec3 dir = safeNormalize(*incomingDirWorld, glm::vec3(0.0f));
        if (glm::length(dir) > 0.5f) {
            // Bias normal gently toward the incoming strike without losing surface continuity.
            worldNormal = safeNormalize(glm::mix(worldNormal, -dir, 0.35f), worldNormal);
        }
    }

    const float rad = glm::radians(slashAngleDeg);
    const glm::vec3 desiredTangent = std::cos(rad) * rootRight + std::sin(rad) * rootUp;
    const std::string preferredBone = bone ? bone->modelNode().name() : std::string();

    glm::vec3 orthoN;
    glm::vec3 orthoT;
    if (!orthonormalizeSurfaceFrame(worldNormal, desiredTangent, orthoN, orthoT)) {
        return false;
    }

    glm::mat4 boneAbsInv = bone ? bone->absoluteTransformInverse() : root.absoluteTransformInverse();
    const glm::vec3 localPos(boneAbsInv * glm::vec4(worldPos, 1.0f));
    const glm::vec3 localNormal(boneAbsInv * glm::vec4(orthoN, 0.0f));
    const glm::vec3 localTangent(boneAbsInv * glm::vec4(orthoT, 0.0f));

    const bool slash = (kind == BodyHitMarkKind::Slash);
    const float halfLength = (slash ? 0.165f : 0.052f) * std::clamp(bodyScale, 0.85f, 1.25f);
    const float halfWidth = (slash ? 0.026f : 0.052f) * std::clamp(bodyScale, 0.85f, 1.25f);

    return root.bodyHitMarks().add(
        preferredBone,
        localPos,
        localNormal,
        localTangent,
        halfLength,
        halfWidth,
        intensity,
        kind,
        kBodyHitMarkLifetime);
}

std::vector<EvaluatedBodyHitMark> evaluateModelBodyHitMarks(const ModelSceneNode &root) {
    std::vector<EvaluatedBodyHitMark> out;
    const auto &marks = root.bodyHitMarks().marks();
    if (marks.empty()) {
        return out;
    }
    out.reserve(marks.size());
    for (const auto &m : marks) {
        const auto app = evaluateBodyHitMarkAppearance(m.age, m.lifetime, m.intensity);
        if (app.glowAlpha < 1e-4f && app.charAlpha < 1e-4f) {
            continue;
        }
        const ModelNodeSceneNode *bone = findBodyMarkBone(root, m.boneName);
        const glm::mat4 &boneAbs = bone ? bone->absoluteTransform() : root.absoluteTransform();

        const glm::vec3 worldPos(boneAbs * glm::vec4(m.localPos, 1.0f));
        const glm::vec3 rawNormal(boneAbs * glm::vec4(m.localNormal, 0.0f));
        const glm::vec3 rawTangent(boneAbs * glm::vec4(m.localTangent, 0.0f));

        glm::vec3 worldNormal;
        glm::vec3 worldTangent;
        if (!orthonormalizeSurfaceFrame(rawNormal, rawTangent, worldNormal, worldTangent)) {
            continue;
        }

        EvaluatedBodyHitMark eval;
        eval.worldPos = worldPos;
        eval.worldNormal = worldNormal;
        eval.worldTangent = worldTangent;
        eval.halfLength = m.halfLength;
        eval.halfWidth = m.halfWidth;
        eval.glowColor = app.glowColor;
        eval.glowAlpha = app.glowAlpha;
        eval.charAlpha = app.charAlpha;
        out.push_back(eval);
    }
    return out;
}

} // namespace scene

} // namespace reone
