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

#include "reone/scene/graph.h"

#include "reone/audio/di/services.h"
#include "reone/graphics/camera/perspective.h"
#include "reone/graphics/context.h"
#include "reone/graphics/di/services.h"
#include "reone/graphics/mesh.h"
#include "reone/graphics/meshregistry.h"
#include "reone/graphics/options.h"
#include "reone/graphics/shaderregistry.h"
#include "reone/graphics/statistic.h"
#include "reone/graphics/texture.h"
#include "reone/graphics/uniforms.h"
#include "reone/graphics/walkmesh.h"
#include "reone/scene/collision.h"
#include "reone/scene/drawdebug.h"
#include "reone/scene/node/camera.h"
#include "reone/scene/node/emitter.h"
#include "reone/scene/node/grass.h"
#include "reone/scene/node/grasscluster.h"
#include "reone/scene/node/light.h"
#include "reone/scene/objectlights.h"
#include "reone/scene/node/mesh.h"
#include "reone/scene/node/model.h"
#include "reone/scene/node/particle.h"
#include "reone/scene/node/sound.h"
#include "reone/scene/node/trigger.h"
#include "reone/scene/node/walkmesh.h"
#include "reone/scene/render/pipeline.h"
#include "reone/scene/weather.h"
#include "reone/system/logutil.h"
#include "reone/system/renderdiag.h"

#include <algorithm>
#include <boost/json.hpp>
#include <cmath>
#include <glm/gtc/constants.hpp>

using namespace reone::graphics;

namespace reone {

namespace scene {

static constexpr int kMaxFlareLights = 4;
static constexpr int kMaxSoundCount = 4;

static constexpr float kShadowFadeSpeed = 2.0f;

static constexpr float kLightRadiusBias = 64.0f;

static constexpr float kMaxCollisionDistanceWalk = 8.0f;
static constexpr float kMaxCollisionDistanceWalk2 = kMaxCollisionDistanceWalk * kMaxCollisionDistanceWalk;

static constexpr float kMaxCollisionDistanceLineOfSight = 16.0f;
static constexpr float kMaxCollisionDistanceLineOfSight2 = kMaxCollisionDistanceLineOfSight * kMaxCollisionDistanceLineOfSight;

static constexpr float kPointLightShadowsFOV = glm::radians(90.0f);
static constexpr float kPointLightShadowsNearPlane = 0.25f;
static constexpr float kPointLightShadowsFarPlane = 2500.0f;

static const std::vector<float> g_shadowCascadeDivisors {
    0.005f,
    0.015f,
    0.045f,
    0.135f};

SceneGraph::~SceneGraph() {
    _roomOcclusion.clear([this](uint32_t id) { deleteOcclusionQuery(id); });
}

void SceneGraph::clear() {
    _modelRoots.clear();
    _walkmeshRoots.clear();
    _triggerRoots.clear();
    // A sound leaves the scene silent (#356): the mixer would otherwise keep
    // playing a looping source no node owns any more.
    for (auto &root : _soundRoots) {
        root->stopSound();
    }
    _soundRoots.clear();
    _grassRoots.clear();
    _activeLights.clear();
    _fadingModels.clear();
    _shadowLight = nullptr;
    _shadowActive = false;
    _shadowStrength = 0.0f;
    _atmosSunShadowActive = false;
    _lightProbeGrid.clear();
    _lightProbeRooms.clear();
    _contactShadowCapsules.clear();
    _weatherAudio.stopAll();
    _groundTelegraphs.clear();
    _saberMarks.clear();
    _transientLights.clear();
    _flareLights.clear();
    _opaqueMeshes.clear();
    _transparentMeshes.clear();
    _glowMeshes.clear();
    _overlayMeshes.clear();
    _shadowMeshes.clear();
    _lights.clear();
    _emitters.clear();
    _opaqueLeafs.clear();
    _transparentLeafs.clear();
    _walkObstacleFilter = nullptr;
    _roomOcclusion.clear([this](uint32_t id) { deleteOcclusionQuery(id); });
}

static bool isNodeInSubtree(const SceneNode *candidate, const SceneNode *root) {
    for (const SceneNode *p = candidate; p; p = p->parent()) {
        if (p == root) {
            return true;
        }
    }
    return false;
}

static void startLightPresence(SceneNode &node) {
    if (node.type() == SceneNodeType::Light) {
        static_cast<LightSceneNode &>(node).setPresence(0.0f);
    }
    for (auto &child : node.children()) {
        startLightPresence(*child);
    }
}

void SceneGraph::addRoot(std::shared_ptr<ModelSceneNode> node) {
    // Lights of a model that joins a running scene fade in.
    if (_updateRoots) {
        startLightPresence(*node);
    }
    _modelRoots.push_back(std::move(node));
}

void SceneGraph::addRoot(std::shared_ptr<WalkmeshSceneNode> node) {
    _walkmeshRoots.push_back(std::move(node));
}

void SceneGraph::addRoot(std::shared_ptr<TriggerSceneNode> node) {
    _triggerRoots.push_back(std::move(node));
}

void SceneGraph::addRoot(std::shared_ptr<GrassSceneNode> node) {
    _grassRoots.push_back(std::move(node));
}

void SceneGraph::addRoot(std::shared_ptr<SoundSceneNode> node) {
    _soundRoots.push_back(std::move(node));
}

void SceneGraph::removeRoot(ModelSceneNode &node) {
    // A model with lit lights lingers (not drawn) until they fade out.
    std::shared_ptr<ModelSceneNode> owner;
    for (auto &root : _modelRoots) {
        if (root.get() == &node) {
            owner = root;
            break;
        }
    }
    bool fadeOut = false;
    for (auto it = _activeLights.begin(); it != _activeLights.end();) {
        if (&(*it)->model() == &node) {
            if (owner && node.isEnabled() && (*it)->presence() > 0.0f && (*it)->strength() > 0.0f) {
                fadeOut = true;
                ++it;
            } else {
                it = _activeLights.erase(it);
            }
        } else {
            ++it;
        }
    }
    if (fadeOut) {
        _fadingModels.push_back(owner);
    }
    auto it = std::remove_if(
        _modelRoots.begin(),
        _modelRoots.end(),
        [&node](auto &root) { return root.get() == &node; });
    _modelRoots.erase(it, _modelRoots.end());
    auto scrubVec = [&node](auto &vec) {
        vec.erase(
            std::remove_if(vec.begin(), vec.end(), [&node](const auto *p) {
                return isNodeInSubtree(p, &node);
            }),
            vec.end());
    };
    scrubVec(_opaqueMeshes);
    scrubVec(_transparentMeshes);
    scrubVec(_glowMeshes);
    scrubVec(_overlayMeshes);
    scrubVec(_shadowMeshes);
    scrubVec(_lights);
    scrubVec(_emitters);
    scrubVec(_flareLights);
    auto scrubLeafs = [&node](auto &leafs) {
        for (auto lit = leafs.begin(); lit != leafs.end();) {
            if (isNodeInSubtree(lit->first, &node)) {
                lit = leafs.erase(lit);
                continue;
            }
            lit->second.erase(
                std::remove_if(lit->second.begin(), lit->second.end(), [&node](const auto *p) {
                    return isNodeInSubtree(p, &node);
                }),
                lit->second.end());
            if (lit->second.empty()) {
                lit = leafs.erase(lit);
            } else {
                ++lit;
            }
        }
    };
    scrubLeafs(_opaqueLeafs);
    scrubLeafs(_transparentLeafs);
    if (_shadowLight && isNodeInSubtree(_shadowLight, &node)) {
        _shadowLight = nullptr;
        _shadowActive = false;
    }
    _roomOcclusion.removeRoom(&node, [this](uint32_t id) { deleteOcclusionQuery(id); });
}

void SceneGraph::removeRoot(WalkmeshSceneNode &node) {
    auto it = std::remove_if(
        _walkmeshRoots.begin(),
        _walkmeshRoots.end(),
        [&node](auto &root) { return root.get() == &node; });
    _walkmeshRoots.erase(it, _walkmeshRoots.end());
}

void SceneGraph::removeRoot(TriggerSceneNode &node) {
    auto it = std::remove_if(
        _triggerRoots.begin(),
        _triggerRoots.end(),
        [&node](auto &root) { return root.get() == &node; });
    _triggerRoots.erase(it, _triggerRoots.end());
}

void SceneGraph::removeRoot(GrassSceneNode &node) {
    _opaqueLeafs.erase(
        std::remove_if(_opaqueLeafs.begin(), _opaqueLeafs.end(), [&node](const auto &entry) {
            return entry.first == &node;
        }),
        _opaqueLeafs.end());
    auto it = std::remove_if(
        _grassRoots.begin(),
        _grassRoots.end(),
        [&node](auto &root) { return root.get() == &node; });
    _grassRoots.erase(it, _grassRoots.end());
}

void SceneGraph::removeRoot(SoundSceneNode &node) {
    node.stopSound();
    auto it = std::remove_if(
        _soundRoots.begin(),
        _soundRoots.end(),
        [&node](auto &root) { return root.get() == &node; });
    _soundRoots.erase(it, _soundRoots.end());
}

static constexpr float kForceSightPulsePeriod = 2.048f;

void SceneGraph::update(float dt) {
    updateModelRoots(dt);
    updatePresentation(dt);
}

void SceneGraph::upsertGroundTelegraph(GroundTelegraph telegraph) {
    if (telegraph.id.empty()) {
        return;
    }
    for (auto &existing : _groundTelegraphs) {
        if (existing.id == telegraph.id) {
            existing = std::move(telegraph);
            return;
        }
    }
    _groundTelegraphs.push_back(std::move(telegraph));
}

void SceneGraph::removeGroundTelegraph(const std::string &id) {
    _groundTelegraphs.erase(
        std::remove_if(_groundTelegraphs.begin(), _groundTelegraphs.end(), [&id](const GroundTelegraph &t) {
            return t.id == id;
        }),
        _groundTelegraphs.end());
}

void SceneGraph::clearGroundTelegraphs() {
    _groundTelegraphs.clear();
}

void SceneGraph::addSaberScorch(
    const glm::vec3 &position,
    const glm::vec3 &normal,
    const glm::vec3 &tangent,
    float halfLength,
    float halfWidth) {
    _saberMarks.add(position, normal, tangent, halfLength, halfWidth);
}

void SceneGraph::addTransientPointLight(
    const glm::vec3 &position,
    const glm::vec3 &color,
    float radius,
    float multiplier,
    float duration) {
    if (!std::isfinite(position.x) || !std::isfinite(position.y) || !std::isfinite(position.z) ||
        !std::isfinite(radius) || !std::isfinite(multiplier) || !std::isfinite(duration) ||
        radius <= 0.05f || multiplier <= 0.0f || duration <= 0.001f) {
        return;
    }
    if (_transientLights.size() >= kMaxTransientLights) {
        _transientLights.erase(_transientLights.begin());
    }
    TransientPointLight tl;
    tl.id = _nextTransientLightId++;
    tl.position = position;
    tl.color = glm::clamp(color, glm::vec3(0.05f), glm::vec3(1.5f));
    tl.radius = radius;
    tl.multiplier = multiplier;
    tl.elapsed = 0.0f;
    tl.duration = duration;
    _transientLights.push_back(tl);
}

float SceneGraph::forceSightPulse() const {
    return 0.75f + 0.25f * std::sin(glm::two_pi<float>() * _forceSightPhase / kForceSightPulsePeriod);
}

void SceneGraph::updateModelRoots(float dt) {
    if (!_updateRoots) {
        return;
    }
    for (auto &root : _modelRoots) {
        root->update(dt);
    }
}

// With tone mapping, retro lighting may reach twice the retail saturation;
// the curve rolls the excess off instead of clipping it.
static constexpr float kToneMappedLightClamp = 2.0f;

namespace {

float smoothStep01(float edge0, float edge1, float x) {
    float t = glm::clamp((x - edge0) / std::max(edge1 - edge0, 1e-4f), 0.0f, 1.0f);
    return t * t * (3.0f - 2.0f * t);
}

} // namespace

uint64_t weatherEpochHash(const std::string &areaResRef, uint64_t epoch, uint32_t channel) {
    // 64-bit FNV-1a over lowercased areaResRef + ':' + epoch + ':' + channel.
    uint64_t h = 14695981039346656037ULL;
    auto feed = [&](unsigned char byte) {
        h ^= static_cast<uint64_t>(byte);
        h *= 1099511628211ULL;
    };
    for (unsigned char ch : areaResRef) {
        feed(static_cast<unsigned char>(std::tolower(ch)));
    }
    feed(':');
    for (int i = 0; i < 8; ++i) {
        feed(static_cast<unsigned char>((epoch >> (i * 8)) & 0xFF));
    }
    feed(':');
    for (int i = 0; i < 4; ++i) {
        feed(static_cast<unsigned char>((channel >> (i * 8)) & 0xFF));
    }
    return h;
}

int weatherEpochRollPercent(const std::string &areaResRef, uint64_t epoch, uint32_t channel) {
    uint64_t h = weatherEpochHash(areaResRef, epoch, channel);
    // SplitMix64 finalizer so consecutive integers diffuse uniformly.
    h += 0x9e3779b97f4a7c15ULL;
    h = (h ^ (h >> 30)) * 0xbf58476d1ce4e5b9ULL;
    h = (h ^ (h >> 27)) * 0x94d049bb133111ebULL;
    h ^= (h >> 31);
    return static_cast<int>(h % 100ULL);
}

WeatherState evaluateDeterministicWeather(
    const std::string &mode,
    const std::string &profile,
    const ISceneGraph::WeatherProperties &areaWeather,
    float windPower,
    float atmosTime,
    double weatherClock) {
    (void)profile;
    WeatherState ws;
    float wAngle = std::sin(atmosTime * 0.035f) * 0.18f;
    float ca = std::cos(wAngle);
    float sa = std::sin(wAngle);
    glm::vec2 baseDir = glm::normalize(glm::vec2(0.76f, -0.65f));
    ws.windDir = glm::vec2(baseDir.x * ca - baseDir.y * sa, baseDir.x * sa + baseDir.y * ca);
    float baseWind = 1.0f + 0.22f * glm::clamp(windPower, 0.0f, 2.0f);
    ws.windScale = baseWind;

    auto applyStormLightning = [&](double tSec) {
        float lp = std::fmod(static_cast<float>(tSec) + 4.9f, 5.2f);
        float d1 = (lp - 0.10f) / 0.055f;
        float d2 = (lp - 0.26f) / 0.085f;
        float f1 = std::exp(-(d1 * d1));
        float f2 = 0.75f * std::exp(-(d2 * d2));
        ws.lightningFlash = glm::clamp(f1 + f2, 0.0f, 1.0f);
    };

    if (mode == "off" || mode == "clear") {
        return ws;
    }
    if (mode == "overcast") {
        ws.wetness = 0.12f;
        ws.overcast = 0.78f;
        ws.windScale = baseWind * 1.35f;
        return ws;
    }
    if (mode == "rain") {
        ws.precipType = 1.0f;
        ws.precipIntensity = 0.76f;
        ws.wetness = 0.82f;
        ws.overcast = 0.74f;
        ws.windScale = baseWind * 1.45f;
        return ws;
    }
    if (mode == "storm") {
        ws.precipType = 1.0f;
        ws.precipIntensity = 1.0f;
        ws.wetness = 0.95f;
        ws.overcast = 0.90f;
        ws.windScale = baseWind * 2.15f;
        applyStormLightning(atmosTime);
        return ws;
    }
    if (mode == "lightning") {
        ws.precipType = 1.0f;
        ws.precipIntensity = 1.0f;
        ws.wetness = 0.95f;
        ws.overcast = 0.90f;
        ws.windScale = baseWind * 2.15f;
        ws.lightningFlash = 0.92f;
        return ws;
    }
    if (mode == "sandstorm") {
        ws.precipType = 2.0f;
        ws.precipIntensity = 0.92f;
        ws.wetness = 0.0f;
        ws.overcast = 0.72f;
        ws.windScale = baseWind * 2.35f;
        return ws;
    }
    if (mode == "snow") {
        ws.precipType = 3.0f;
        ws.precipIntensity = 0.82f;
        ws.wetness = 0.0f;
        ws.overcast = 0.76f;
        ws.windScale = baseWind * 1.25f;
        return ws;
    }

    if (areaWeather.interior || areaWeather.roomWeatherDisabled) {
        return ws;
    }
    if (areaWeather.chanceRain <= 0 && areaWeather.chanceSnow <= 0 && areaWeather.chanceLightning <= 0) {
        return ws;
    }

    const double clockSec = (weatherClock >= 0.0) ? weatherClock : static_cast<double>(std::max(0.0f, atmosTime));
    const uint64_t epoch = static_cast<uint64_t>(std::max(0.0, clockSec) / kWeatherEpochSeconds);
    const double tInEpoch = std::fmod(std::max(0.0, clockSec), kWeatherEpochSeconds);

    auto evalEpoch = [&](uint64_t ep) -> WeatherState {
        WeatherState e = ws;
        const int snowRoll = weatherEpochRollPercent(areaWeather.areaResRef, ep, 1);
        const int rainRoll = weatherEpochRollPercent(areaWeather.areaResRef, ep, 2);
        const int lightRoll = weatherEpochRollPercent(areaWeather.areaResRef, ep, 3);
        const int strengthRoll = weatherEpochRollPercent(areaWeather.areaResRef, ep, 4);
        const float epochStrength = 0.60f + 0.40f * (static_cast<float>(strengthRoll) / 99.0f);

        const bool snowHits = areaWeather.chanceSnow > 0 && snowRoll < areaWeather.chanceSnow;
        const bool rainHits = areaWeather.chanceRain > 0 && rainRoll < areaWeather.chanceRain;
        const bool lightHits = areaWeather.chanceLightning > 0 && lightRoll < areaWeather.chanceLightning;

        if (snowHits && (areaWeather.chanceSnow >= areaWeather.chanceRain || !rainHits)) {
            float amt = glm::clamp(static_cast<float>(areaWeather.chanceSnow) / 100.0f, 0.35f, 1.0f) * epochStrength;
            e.precipType = 3.0f;
            e.precipIntensity = amt * 0.85f;
            e.overcast = glm::clamp(e.precipIntensity * 0.90f, 0.30f, 0.85f);
            e.windScale = baseWind * (1.0f + 0.35f * amt);
        } else if (rainHits) {
            float amt = glm::clamp(static_cast<float>(areaWeather.chanceRain) / 100.0f, 0.35f, 1.0f) * epochStrength;
            e.precipType = 1.0f;
            e.precipIntensity = amt * 0.90f;
            e.wetness = glm::clamp(0.45f + 0.50f * e.precipIntensity, 0.0f, 0.95f);
            e.overcast = glm::clamp(0.35f + 0.55f * e.precipIntensity, 0.0f, 0.90f);
            e.windScale = baseWind * (1.0f + 0.95f * amt);
            if (lightHits) {
                float lp = std::fmod(static_cast<float>(clockSec) + 4.9f, 5.2f);
                float d1 = (lp - 0.10f) / 0.055f;
                float d2 = (lp - 0.26f) / 0.085f;
                e.lightningFlash = glm::clamp(std::exp(-(d1 * d1)) + 0.75f * std::exp(-(d2 * d2)), 0.0f, 1.0f);
            }
        } else if (lightHits) {
            e.overcast = 0.72f;
            e.windScale = baseWind * 1.55f;
            float lp = std::fmod(static_cast<float>(clockSec) + 4.9f, 5.2f);
            float d1 = (lp - 0.10f) / 0.055f;
            float d2 = (lp - 0.26f) / 0.085f;
            e.lightningFlash = glm::clamp(std::exp(-(d1 * d1)) + 0.75f * std::exp(-(d2 * d2)), 0.0f, 1.0f);
        }
        return e;
    };

    WeatherState cur = evalEpoch(epoch);
    if (epoch > 0 && tInEpoch < kWeatherEpochBlendSeconds) {
        WeatherState prev = evalEpoch(epoch - 1);
        float alpha = smoothStep01(0.0f, static_cast<float>(kWeatherEpochBlendSeconds), static_cast<float>(tInEpoch));
        WeatherState blended = cur;
        blended.precipIntensity = glm::mix(prev.precipIntensity, cur.precipIntensity, alpha);
        blended.wetness = glm::mix(prev.wetness, cur.wetness, alpha);
        blended.windScale = glm::mix(prev.windScale, cur.windScale, alpha);
        blended.lightningFlash = glm::mix(prev.lightningFlash, cur.lightningFlash, alpha);
        blended.overcast = glm::mix(prev.overcast, cur.overcast, alpha);
        blended.precipType = ((1.0f - alpha) * prev.precipIntensity >= alpha * cur.precipIntensity)
                                 ? prev.precipType
                                 : cur.precipType;
        return blended;
    }
    return cur;
}

namespace {

struct AtmospherePalette {
    const char *profile;
    glm::vec3 zenithColor;
    glm::vec3 horizonColor;
    glm::vec3 sunColor;
    glm::vec3 shadowTint;
    glm::vec3 defaultSunDir;
    float twinSun;
    float cloudCoverage;
    float cloudDensity;
    float skyBlend;
    float hazeStrength;
    float godrayStrength;
};

const AtmospherePalette *atmospherePalette(const std::string &profile) {
    static const AtmospherePalette kPalettes[] {
        {"dantooine",
         {0.11f, 0.23f, 0.52f},
         {0.94f, 0.56f, 0.32f},
         {1.42f, 0.94f, 0.46f},
         {0.28f, 0.36f, 0.56f},
         {0.48f, -0.78f, 0.30f},
         0.0f, 0.52f, 0.90f, 0.92f, 0.45f, 0.80f},
        {"tatooine",
         {0.06f, 0.26f, 0.68f},
         {0.94f, 0.76f, 0.50f},
         {1.48f, 1.18f, 0.72f},
         {0.26f, 0.36f, 0.54f},
         {-0.55f, 0.65f, 0.32f},
         1.0f, 0.34f, 0.72f, 0.92f, 0.36f, 0.65f},
        {"korriban",
         {0.20f, 0.09f, 0.22f},
         {0.88f, 0.40f, 0.18f},
         {1.42f, 0.68f, 0.28f},
         {0.30f, 0.20f, 0.32f},
         {0.42f, 0.82f, 0.28f},
         0.0f, 0.56f, 0.90f, 0.92f, 0.52f, 0.78f},
        {"unknownworld",
         {0.06f, 0.34f, 0.78f},
         {0.60f, 0.84f, 0.95f},
         {1.42f, 1.28f, 1.02f},
         {0.24f, 0.40f, 0.56f},
         {-0.82f, -0.35f, 0.30f},
         0.0f, 0.46f, 0.84f, 0.90f, 0.28f, 0.55f},
        {"manaan",
         {0.06f, 0.38f, 0.80f},
         {0.65f, 0.90f, 0.98f},
         {1.38f, 1.32f, 1.18f},
         {0.22f, 0.44f, 0.62f},
         {0.52f, -0.62f, 0.34f},
         0.0f, 0.42f, 0.78f, 0.90f, 0.28f, 0.55f},
        {"kashyyyk",
         {0.07f, 0.15f, 0.22f},
         {0.24f, 0.36f, 0.34f},
         {0.85f, 0.95f, 0.68f},
         {0.12f, 0.22f, 0.24f},
         {0.40f, 0.60f, 0.68f},
         0.0f, 0.30f, 0.45f, 0.25f, 0.60f, 0.85f},
        {"taris",
         {0.14f, 0.24f, 0.46f},
         {0.74f, 0.66f, 0.58f},
         {1.35f, 1.12f, 0.82f},
         {0.24f, 0.32f, 0.48f},
         {0.58f, 0.52f, 0.34f},
         0.0f, 0.44f, 0.75f, 0.72f, 0.32f, 0.55f},
        {"peragus",
         {0.03f, 0.04f, 0.07f},
         {0.36f, 0.22f, 0.14f},
         {0.92f, 0.62f, 0.36f},
         {0.14f, 0.18f, 0.24f},
         {0.62f, -0.52f, 0.28f},
         0.0f, 0.18f, 0.32f, 0.22f, 0.22f, 0.35f},
        {"telos",
         {0.08f, 0.26f, 0.56f},
         {0.68f, 0.80f, 0.90f},
         {1.34f, 1.32f, 1.24f},
         {0.24f, 0.34f, 0.50f},
         {0.44f, -0.72f, 0.36f},
         0.0f, 0.48f, 0.80f, 0.88f, 0.34f, 0.55f},
        {"narshaddaa",
         {0.16f, 0.15f, 0.28f},
         {0.76f, 0.60f, 0.38f},
         {1.28f, 0.94f, 0.48f},
         {0.20f, 0.28f, 0.38f},
         {-0.60f, -0.58f, 0.26f},
         0.0f, 0.62f, 0.88f, 0.84f, 0.54f, 0.64f},
        {"dxun",
         {0.11f, 0.20f, 0.22f},
         {0.44f, 0.56f, 0.50f},
         {1.16f, 1.22f, 1.00f},
         {0.18f, 0.30f, 0.30f},
         {0.38f, 0.62f, 0.52f},
         0.0f, 0.72f, 0.94f, 0.90f, 0.52f, 0.76f},
        {"onderon",
         {0.14f, 0.22f, 0.48f},
         {0.92f, 0.64f, 0.38f},
         {1.44f, 1.06f, 0.58f},
         {0.26f, 0.30f, 0.46f},
         {0.54f, -0.74f, 0.30f},
         0.0f, 0.48f, 0.84f, 0.88f, 0.38f, 0.76f},
        {"malachor",
         {0.05f, 0.11f, 0.09f},
         {0.30f, 0.46f, 0.32f},
         {0.92f, 1.12f, 0.82f},
         {0.14f, 0.22f, 0.20f},
         {-0.46f, 0.72f, 0.30f},
         0.0f, 0.78f, 0.96f, 0.88f, 0.66f, 0.68f},
    };
    for (const auto &p : kPalettes) {
        if (profile == p.profile) {
            return &p;
        }
    }
    return nullptr;
}

std::string resolveAtmosphereProfile(const graphics::GraphicsOptions &opt) {
    std::string profile = opt.gradingProfile;
    if (opt.gradingOverride != "auto" && !opt.gradingOverride.empty()) {
        profile = (opt.gradingOverride == "neutral") ? "" : opt.gradingOverride;
    }
    return profile;
}

bool nodeHasSkyboxMesh(const SceneNode &node) {
    if (!node.isEnabled()) {
        return false;
    }
    if (node.type() == SceneNodeType::Mesh) {
        const auto &meshNode = static_cast<const MeshSceneNode &>(node);
        if (meshNode.shouldRender() && !meshNode.isTransparent() && meshNode.isSkybox()) {
            return true;
        }
    }
    for (const auto &child : node.children()) {
        if (child && nodeHasSkyboxMesh(*child)) {
            return true;
        }
    }
    return false;
}

bool sceneRootsHaveSkyboxMesh(const std::list<std::shared_ptr<ModelSceneNode>> &roots) {
    for (const auto &root : roots) {
        if (root && nodeHasSkyboxMesh(*root)) {
            return true;
        }
    }
    return false;
}

} // namespace

bool hasAtmospherePalette(const std::string &profile) {
    return atmospherePalette(profile) != nullptr;
}

void SceneGraph::updatePresentation(float dt) {
    for (auto it = _groundTelegraphs.begin(); it != _groundTelegraphs.end();) {
        it->elapsed += std::max(0.0f, dt);
        if (it->elapsed >= it->duration + 0.25f) {
            it = _groundTelegraphs.erase(it);
        } else {
            ++it;
        }
    }
    _saberMarks.update(dt);
    for (auto it = _transientLights.begin(); it != _transientLights.end();) {
        it->elapsed += std::max(0.0f, dt);
        if (it->elapsed >= it->duration) {
            it = _transientLights.erase(it);
        } else {
            ++it;
        }
    }
    // Lights of removed models fade out, then go.
    for (auto it = _fadingModels.begin(); it != _fadingModels.end();) {
        bool lit = false;
        for (auto &light : _activeLights) {
            if (&light->model() == it->get()) {
                light->setPresence(std::max(0.0f, light->presence() - dt / 0.08f));
                lit = lit || light->presence() > 0.0f;
            }
        }
        if (lit) {
            ++it;
            continue;
        }
        for (auto lit2 = _activeLights.begin(); lit2 != _activeLights.end();) {
            if (&(*lit2)->model() == it->get()) {
                lit2 = _activeLights.erase(lit2);
            } else {
                ++lit2;
            }
        }
        it = _fadingModels.erase(it);
    }
    _presentationTime = dt;
    _trailFrameTime = dt;
    if (_updateRoots) {
        _forceSightPhase = std::fmod(_forceSightPhase + dt, kForceSightPulsePeriod);
        _atmosTime += dt;
        for (auto &root : _grassRoots) {
            root->update(dt);
        }
        for (auto &root : _soundRoots) {
            root->update(dt);
        }
    }
    if (!_activeCamera) {
        return;
    }
    cullRoots();
    refresh();
    updateLighting();
    updateObjectLighting(dt);
    updateLightProbes(dt);
    updateContactShadows();
    updateShadowLight(dt);
    updateFlareLights();
    updateSounds();

    bool guiScene = !_modelRoots.empty() && std::all_of(_modelRoots.begin(), _modelRoots.end(), [](const auto &root) {
        return root->usage() == ModelUsage::GUI;
    });
    std::string atmosProfile = resolveAtmosphereProfile(_graphicsOpt);
    const AtmospherePalette *palette = atmospherePalette(atmosProfile);
    bool outdoorAtmos = _graphicsOpt.atmosphere && !guiScene && palette != nullptr &&
                        sceneRootsHaveSkyboxMesh(_modelRoots) && !_areaWeather.interior;
    WeatherState ws;
    if (outdoorAtmos) {
        ws = evaluateDeterministicWeather(_graphicsOpt.weatherOverride, atmosProfile, _areaWeather, _windPower, _atmosTime, _weatherClock);
    }
    WeatherAudioInput waInput;
    waInput.outdoorActive = outdoorAtmos;
    waInput.simulationRunning = _updateRoots;
    waInput.precipType = ws.precipType;
    waInput.precipIntensity = ws.precipIntensity;
    waInput.overcast = ws.overcast;
    waInput.windScale = ws.windScale;
    waInput.lightningFlash = ws.lightningFlash;
    waInput.ambientScale = _listenerAmbientScale;
    waInput.mode = _graphicsOpt.weatherOverride;
    waInput.profile = atmosProfile;
    _weatherAudio.update(dt, waInput);

    prepareOpaqueLeafs();
    prepareTransparentLeafs();
    // Lightsaber trails follow the blades as drawn (presentation only).
    for (auto *mesh : _glowMeshes) {
        if (_graphicsOpt.saberFx) {
            mesh->recordTrail(_trailFrameTime);
        } else {
            mesh->clearTrail();
        }
    }
}

bool SceneGraph::isGpuRoomOcclusionSupported() const {
    return !graphics::isNoGpuMode() &&
           glGenQueries != nullptr &&
           glDeleteQueries != nullptr &&
           glBeginQuery != nullptr &&
           glEndQuery != nullptr &&
           glGetQueryObjectuiv != nullptr;
}

void SceneGraph::deleteOcclusionQuery(uint32_t queryId) {
    if (queryId != 0 && !graphics::isNoGpuMode() && glDeleteQueries != nullptr) {
        GLuint id = queryId;
        glDeleteQueries(1, &id);
    }
}

void SceneGraph::pollRoomOcclusionQueries() {
    if (!isGpuRoomOcclusionSupported()) {
        return;
    }
    std::vector<const void *> readyKeys;
    std::vector<bool> readyPassed;
    for (const auto &[key, entry] : _roomOcclusion.entries()) {
        if (!entry.queryPending || entry.queryId == 0) {
            continue;
        }
        GLuint available = GL_FALSE;
        glGetQueryObjectuiv(entry.queryId, GL_QUERY_RESULT_AVAILABLE, &available);
        if (available == GL_FALSE) {
            continue;
        }
        GLuint passed = 0;
        glGetQueryObjectuiv(entry.queryId, GL_QUERY_RESULT, &passed);
        readyKeys.push_back(key);
        readyPassed.push_back(passed != 0);
    }
    for (size_t i = 0; i < readyKeys.size(); ++i) {
        _roomOcclusion.recordQueryResult(readyKeys[i], readyPassed[i]);
    }
}

void SceneGraph::issueRoomOcclusionQueries() {
    if (!_activeCamera || (_probeCamera && _activeCamera == _probeCamera.get()) ||
        !_roomOcclusion.isEnabled() || !isGpuRoomOcclusionSupported()) {
        return;
    }
    std::vector<const void *> toQuery;
    for (const auto &[key, entry] : _roomOcclusion.entries()) {
        if (entry.touchedThisFrame && entry.queryEligibleThisFrame &&
            !entry.queryPending && !entry.worldAabb.isDegenerate()) {
            toQuery.push_back(key);
        }
    }
    if (toQuery.empty()) {
        return;
    }

    auto &entries = _roomOcclusion.entries();
    auto &program = _graphicsSvc.shaderRegistry.get(ShaderProgramId::aabbColor);
    auto &aabbMesh = _graphicsSvc.meshRegistry.get(MeshName::aabb);
    Statistic scratchStat;

    _graphicsSvc.context.useProgram(program);
    _graphicsSvc.uniforms.setLocals([](LocalUniforms &locals) {
        locals.reset();
        locals.color = glm::vec4(1.0f);
    });

    _graphicsSvc.context.withColorWrites(false, [&]() {
        _graphicsSvc.context.withDepthMask(false, [&]() {
            _graphicsSvc.context.withDepthTestMode(DepthTestMode::LessOrEqual, [&]() {
                _graphicsSvc.context.withFaceCullMode(FaceCullMode::None, [&]() {
                    _graphicsSvc.context.withPolygonMode(PolygonMode::Fill, [&]() {
                        for (const void *key : toQuery) {
                            auto it = entries.find(key);
                            if (it == entries.end()) {
                                continue;
                            }
                            if (it->second.queryId == 0) {
                                GLuint qid = 0;
                                glGenQueries(1, &qid);
                                if (qid == 0) {
                                    continue;
                                }
                                it->second.queryId = qid;
                            }
                            auto corners = RoomOcclusionCuller::buildInflatedCorners(it->second.worldAabb);
                            program.setUniform("uCorners", corners);
                            glBeginQuery(GL_ANY_SAMPLES_PASSED, it->second.queryId);
                            aabbMesh.draw(scratchStat);
                            glEndQuery(GL_ANY_SAMPLES_PASSED);
                            _roomOcclusion.markQueryIssued(key);
                        }
                    });
                });
            });
        });
    });
}

std::string SceneGraph::roomOcclusionStatsJson() const {
    auto s = _roomOcclusion.stats();
    boost::json::object obj;
    obj["enabled"] = s.enabled;
    obj["supported"] = s.supported;
    obj["roomsTracked"] = static_cast<uint64_t>(s.roomsTracked);
    obj["roomsQueried"] = static_cast<uint64_t>(s.roomsQueried);
    obj["roomsCulled"] = static_cast<uint64_t>(s.roomsCulled);
    obj["queriesIssued"] = s.queriesIssued;
    obj["queriesCompleted"] = s.queriesCompleted;
    obj["opaqueMeshes"] = static_cast<uint64_t>(_opaqueMeshes.size());
    obj["drawCalls"] = _graphicsSvc.statistic.numDrawCalls();
    return boost::json::serialize(obj);
}

void SceneGraph::cullRoots() {
    const bool useOcclusion = _activeCamera && _activeCamera->camera() &&
                              (!_probeCamera || _activeCamera != _probeCamera.get());
    bool occSupported = false;
    glm::vec3 camPos(0.0f);
    float nearGuard = 1.0f;
    if (useOcclusion) {
        occSupported = isGpuRoomOcclusionSupported();
        pollRoomOcclusionQueries();
        camPos = _activeCamera->camera()->position();
        nearGuard = RoomOcclusionCuller::computeNearGuardRadius(*_activeCamera->camera());
        _roomOcclusion.beginFrame(camPos, occSupported);
    }

    for (auto &root : _modelRoots) {
        const bool isRoom = (root->usage() == ModelUsage::Room);
        if (!root->isEnabled()) {
            if (useOcclusion && isRoom) {
                _roomOcclusion.evaluateRoom(root.get(), AABB(), camPos, nearGuard, false, occSupported);
            }
            root->setCulled(true);
            continue;
        }

        if (!root->isCullingEnabled()) {
            if (useOcclusion && isRoom) {
                _roomOcclusion.evaluateRoom(root.get(), AABB(), camPos, nearGuard, false, occSupported);
            }
            root->setCulled(false);
            continue; // disable distance and frustum culling
        }

        float distanceToCamera = root->getSquareDistanceTo(*_activeCamera);
        float drawDistance = root->drawDistance() * root->drawDistance();

        bool frustumVisible = (distanceToCamera <= drawDistance) && _activeCamera->isInFrustum(*root);
        bool occCulled = false;
        if (useOcclusion && isRoom) {
            AABB worldAabb = root->aabb() * root->absoluteTransform();
            occCulled = _roomOcclusion.evaluateRoom(
                root.get(), worldAabb, camPos, nearGuard, frustumVisible, occSupported);
        }
        root->setCulled(!frustumVisible || occCulled);
    }
}

void SceneGraph::updateLighting() {
    // Find closest lights and create a lookup
    int inReach = 0;
    auto closestLights = computeClosestLights(kMaxLights, [&inReach](auto &light, float distance2) {
        float radius = light.radius() + kLightRadiusBias;
        bool reach = distance2 < radius * radius;
        inReach += reach ? 1 : 0;
        return reach;
    });
    if (inReach > kMaxLights) {
        renderdiag::report("lights", "scene:" + _name,
                           str(boost::format("Scene %s has %d lights in reach of the camera, over the budget of %d; the farthest are dropped") %
                               _name % inReach % kMaxLights));
    }
    std::set<LightSceneNode *> lookup;
    for (auto &light : closestLights) {
        lookup.insert(light);
    }
    // De-activate active lights, unless found in a lookup. Active lights are removed from the lookup
    for (auto &light : _activeLights) {
        if (lookup.count(light) == 0) {
            light->setActive(false);
        } else {
            lookup.erase(light);
        }
    }
    // Remove active lights that are inactive and completely faded
    for (auto it = _activeLights.begin(); it != _activeLights.end();) {
        auto light = *it;
        if ((!light->isActive() && light->strength() == 0.0f) || (!light->model().isEnabled())) {
            it = _activeLights.erase(it);
        } else {
            ++it;
        }
    }
    // Add closest lights to active lights
    for (auto &light : lookup) {
        if (_activeLights.size() >= kMaxLights) {
            return;
        }
        light->setActive(true);
        _activeLights.push_back(light);
    }
}

namespace {

const void *transientLightKey(uint64_t id) {
    return reinterpret_cast<const void *>(static_cast<uintptr_t>(0x8000000000000000ULL | (id & 0x00FFFFFFFFFFFFFFULL)));
}

bool isTransientLightKey(const void *key) {
    return (reinterpret_cast<uintptr_t>(key) & 0x8000000000000000ULL) != 0ULL;
}

} // namespace

static void collectObjectLightSources(SceneNode &node,
                                      std::vector<const void *> &keys,
                                      std::vector<bool> &fadingFlags,
                                      std::vector<ObjectLightSource> &sources) {
    if (!node.isEnabled()) {
        return;
    }
    if (node.type() == SceneNodeType::Light) {
        auto &lightNode = static_cast<LightSceneNode &>(node);
        if (lightNode.modelNode().light() && lightNode.model().isEnabled()) {
            ObjectLightSource source;
            source.position = lightNode.origin();
            source.color = lightNode.color();
            source.multiplier = lightNode.multiplier() * lightNode.presence();
            source.radius = lightNode.radius();
            source.priority = lightNode.modelNode().light()->priority;
            source.dynamicType = lightNode.modelNode().light()->dynamicType;
            source.affectDynamic = lightNode.modelNode().light()->affectDynamic;
            source.ambientOnly = lightNode.modelNode().light()->ambientOnly;
            keys.push_back(&lightNode);
            fadingFlags.push_back(lightNode.modelNode().light()->fading);
            sources.push_back(std::move(source));
        }
    }
    for (auto &child : node.children()) {
        collectObjectLightSources(*child, keys, fadingFlags, sources);
    }
}

void SceneGraph::updateObjectLighting(float dt) {
    // Every light of every enabled model is a candidate, culled or not: a
    // light in a room behind the camera still lights a character in view.
    std::vector<const void *> lightKeys;
    std::vector<bool> lightFading;
    std::vector<ObjectLightSource> sources;
    for (auto &root : _modelRoots) {
        collectObjectLightSources(*root, lightKeys, lightFading, sources);
    }
    for (auto &root : _fadingModels) {
        collectObjectLightSources(*root, lightKeys, lightFading, sources);
    }
    for (const auto &tl : _transientLights) {
        const float frac = 1.0f - std::clamp(tl.elapsed / std::max(tl.duration, 0.001f), 0.0f, 1.0f);
        const float effMult = tl.multiplier * std::pow(frac, 1.4f);
        if (effMult <= 0.001f) {
            continue;
        }
        ObjectLightSource source;
        source.position = tl.position;
        source.color = tl.color;
        source.multiplier = effMult;
        source.radius = tl.radius;
        source.priority = 1;
        source.dynamicType = 1;
        source.affectDynamic = true;
        source.ambientOnly = false;
        lightKeys.push_back(transientLightKey(tl.id));
        lightFading.push_back(false);
        sources.push_back(std::move(source));
    }
    for (auto &root : _modelRoots) {
        if (!root->isEnabled() || !root->usesObjectLighting()) {
            continue;
        }
        glm::vec3 center = root->getWorldCenterOfAABB();
        // K2 behaviour: the object keeps its own light set; lights flagged
        // fading fade in and out of it (see updateObjectLightSlots).
        std::vector<const void *> wanted;
        bool requireReach = root->usage() != ModelUsage::GUI;
        for (int index : selectObjectLights(sources, center, graphics::kMaxObjectLights, requireReach)) {
            wanted.push_back(lightKeys[index]);
        }
        auto indexOf = [&lightKeys](const void *key) {
            auto it = std::find(lightKeys.begin(), lightKeys.end(), key);
            return it == lightKeys.end() ? -1 : static_cast<int>(it - lightKeys.begin());
        };
        auto &slots = root->objectLightSlots();
        // A light that is gone from the scene leaves the set at once.
        slots.erase(std::remove_if(slots.begin(), slots.end(), [&indexOf](const auto &slot) {
            return indexOf(slot.key) < 0;
        }), slots.end());
        updateObjectLightSlots(slots, wanted, [&](const void *key) {
            int index = indexOf(key);
            return index >= 0 && lightFading[index];
        }, dt);
        // Transient 120ms clash flashes need instant frame-1 illumination and must
        // not be blocked behind fading room lights that occupy kMaxObjectLights.
        for (const void *key : wanted) {
            if (!isTransientLightKey(key)) {
                continue;
            }
            auto it = std::find_if(slots.begin(), slots.end(), [key](const auto &s) { return s.key == key; });
            if (it == slots.end()) {
                if (static_cast<int>(slots.size()) >= graphics::kMaxObjectLights) {
                    auto victim = std::min_element(slots.begin(), slots.end(), [](const auto &a, const auto &b) {
                        const bool aTrans = isTransientLightKey(a.key);
                        const bool bTrans = isTransientLightKey(b.key);
                        if (aTrans != bTrans) {
                            return !aTrans;
                        }
                        return a.weight < b.weight;
                    });
                    if (victim != slots.end() && !isTransientLightKey(victim->key)) {
                        *victim = ObjectLightSlot {key, 1.0f};
                    }
                } else {
                    slots.push_back(ObjectLightSlot {key, 1.0f});
                }
            } else {
                it->weight = 1.0f;
            }
        }
        std::vector<MaterialLight> lights;
        for (const auto &slot : slots) {
            const auto &source = sources[indexOf(slot.key)];
            MaterialLight light;
            light.position = source.position;
            light.color = slot.weight * source.multiplier * source.color;
            light.radius = source.radius;
            light.ambientOnly = source.ambientOnly;
            lights.push_back(std::move(light));
        }
        root->setObjectLights(std::move(lights));
    }
}

namespace {

void collectRoomProbeSurfaces(
    const SceneNode &node,
    std::vector<ProbeTriangle> &surfaces,
    std::vector<DecodedTextureRGB> &lightmaps,
    std::vector<DecodedTextureRGB> &diffuses,
    std::unordered_map<const graphics::Texture *, int> &lightmapIndex,
    std::unordered_map<const graphics::Texture *, int> &diffuseIndex,
    bool &hasAnyLightmap) {
    if (!node.isEnabled()) {
        return;
    }
    if (node.type() == SceneNodeType::Mesh) {
        const auto &meshNode = static_cast<const MeshSceneNode &>(node);
        auto triMesh = meshNode.modelNode().mesh();
        if (triMesh && triMesh->mesh && meshNode.shouldRender() && !meshNode.isSkybox() && !meshNode.isTransparent()) {
            const auto *lmTex = meshNode.lightmapTexture();
            const auto *diffTex = meshNode.diffuseTexture();
            int lmIdx = -1;
            if (lmTex) {
                auto it = lightmapIndex.find(lmTex);
                if (it == lightmapIndex.end()) {
                    DecodedTextureRGB decoded = decodeTextureRGB(*lmTex, 128);
                    if (!decoded.empty()) {
                        lmIdx = static_cast<int>(lightmaps.size());
                        lightmaps.push_back(std::move(decoded));
                    }
                    lightmapIndex[lmTex] = lmIdx;
                } else {
                    lmIdx = it->second;
                }
                if (lmIdx >= 0) {
                    hasAnyLightmap = true;
                }
            }
            int diffIdx = -1;
            if (diffTex) {
                auto it = diffuseIndex.find(diffTex);
                if (it == diffuseIndex.end()) {
                    DecodedTextureRGB decoded = decodeTextureRGB(*diffTex, 64);
                    if (!decoded.empty()) {
                        diffIdx = static_cast<int>(diffuses.size());
                        diffuses.push_back(std::move(decoded));
                    }
                    diffuseIndex[diffTex] = diffIdx;
                } else {
                    diffIdx = it->second;
                }
            }
            const auto &mesh = *triMesh->mesh;
            const auto &verts = mesh.vertices();
            const glm::mat4 &xform = meshNode.absoluteTransform();
            const glm::vec3 selfIllum = meshNode.selfIllumColor();
            for (const auto &face : mesh.faces()) {
                const auto i0 = face.vertices[0];
                const auto i1 = face.vertices[1];
                const auto i2 = face.vertices[2];
                if (i0 >= verts.size() || i1 >= verts.size() || i2 >= verts.size()) {
                    continue;
                }
                const glm::vec3 p0 = glm::vec3(xform * glm::vec4(verts[i0].position, 1.0f));
                const glm::vec3 p1 = glm::vec3(xform * glm::vec4(verts[i1].position, 1.0f));
                const glm::vec3 p2 = glm::vec3(xform * glm::vec4(verts[i2].position, 1.0f));
                const glm::vec3 crossN = glm::cross(p1 - p0, p2 - p0);
                const float nLen = glm::length(crossN);
                if (nLen <= 1e-6f) {
                    continue;
                }
                ProbeTriangle pt;
                pt.corners = {p0, p1, p2};
                pt.normal = crossN / nLen;
                pt.lmUv = {
                    verts[i0].uv2.value_or(glm::vec2(0.0f)),
                    verts[i1].uv2.value_or(glm::vec2(0.0f)),
                    verts[i2].uv2.value_or(glm::vec2(0.0f)),
                };
                pt.diffUv = {
                    verts[i0].uv1.value_or(glm::vec2(0.0f)),
                    verts[i1].uv1.value_or(glm::vec2(0.0f)),
                    verts[i2].uv1.value_or(glm::vec2(0.0f)),
                };
                pt.lightmapIdx = lmIdx;
                pt.diffuseIdx = diffIdx;
                pt.selfIllum = selfIllum;
                surfaces.push_back(pt);
            }
        }
    }
    for (const auto &child : node.children()) {
        collectRoomProbeSurfaces(*child, surfaces, lightmaps, diffuses, lightmapIndex, diffuseIndex, hasAnyLightmap);
    }
}

} // namespace

void SceneGraph::updateLightProbes(float dt) {
    bool guiScene = !_modelRoots.empty() && std::all_of(_modelRoots.begin(), _modelRoots.end(), [](const auto &root) {
        return root->usage() == ModelUsage::GUI;
    });
    if (!_graphicsOpt.lightProbes || guiScene) {
        for (auto &root : _modelRoots) {
            if (root->usesObjectLighting()) {
                root->resetLightProbe();
            }
        }
        return;
    }

    std::vector<const ModelSceneNode *> roomSig;
    for (const auto &root : _modelRoots) {
        if (root->usage() == ModelUsage::Room) {
            roomSig.push_back(root.get());
        }
    }
    if (roomSig != _lightProbeRooms) {
        _lightProbeRooms = roomSig;
        _lightProbeGrid.clear();

        if (!roomSig.empty()) {
            std::vector<ProbeTriangle> surfaces;
            std::vector<DecodedTextureRGB> lightmaps;
            std::vector<DecodedTextureRGB> diffuses;
            std::unordered_map<const graphics::Texture *, int> lightmapIndex;
            std::unordered_map<const graphics::Texture *, int> diffuseIndex;
            bool hasAnyLightmap = false;

            for (const auto *room : roomSig) {
                collectRoomProbeSurfaces(*room, surfaces, lightmaps, diffuses, lightmapIndex, diffuseIndex, hasAnyLightmap);
            }
            if (hasAnyLightmap && !surfaces.empty()) {
                std::vector<const graphics::Walkmesh *> walkmeshes;
                for (const auto &wm : _walkmeshRoots) {
                    walkmeshes.push_back(&wm->walkmesh());
                }
                std::vector<glm::vec3> positions = generateProbePositionsFromWalkmeshes(walkmeshes);
                if (positions.empty()) {
                    for (const auto &tri : surfaces) {
                        if (tri.normal.z > 0.45f && tri.lightmapIdx >= 0) {
                            glm::vec3 center = (tri.corners[0] + tri.corners[1] + tri.corners[2]) / 3.0f;
                            positions.push_back(center + glm::vec3(0.0f, 0.0f, LightProbeGrid::kProbeHeight));
                        }
                    }
                }
                _lightProbeGrid.build(surfaces, lightmaps, diffuses, positions);
            }
        }
    }

    if (_lightProbeGrid.empty()) {
        for (auto &root : _modelRoots) {
            if (root->usesObjectLighting()) {
                root->resetLightProbe();
            }
        }
        return;
    }

    for (auto &root : _modelRoots) {
        if (!root->isEnabled() || !root->usesObjectLighting() || root->usage() == ModelUsage::GUI) {
            continue;
        }
        std::array<glm::vec3, 6> faces {};
        bool found = _lightProbeGrid.sample(root->origin(), faces);
        root->updateLightProbe(faces, found, dt);
    }
}

void SceneGraph::updateContactShadows() {
    _contactShadowCapsules.clear();
    bool guiScene = !_modelRoots.empty() && std::all_of(_modelRoots.begin(), _modelRoots.end(), [](const auto &root) {
        return root->usage() == ModelUsage::GUI;
    });
    if (!_graphicsOpt.contactShadows || guiScene || !_activeCamera || !_activeCamera->camera()) {
        return;
    }
    const glm::vec3 camPos = _activeCamera->camera()->position();
    struct Candidate {
        float dist2;
        graphics::ContactShadowCapsule capsule;
    };
    std::vector<Candidate> candidates;
    for (const auto &root : _modelRoots) {
        if (!root->isEnabled() || root->usage() != ModelUsage::Creature) {
            continue;
        }
        const float alpha = root->fadeAlpha() * root->bodyOpacity();
        if (alpha < 0.25f) {
            continue;
        }
        const auto &aabb = root->aabb();
        if (aabb.isDegenerate()) {
            continue;
        }
        const glm::vec3 halfExt = 0.5f * (aabb.max() - aabb.min());
        const glm::vec3 wCenter = glm::vec3(root->absoluteTransform() * glm::vec4(0.5f * (aabb.min() + aabb.max()), 1.0f));
        const glm::vec3 lo = wCenter - halfExt;
        const glm::vec3 hi = wCenter + halfExt;
        graphics::ContactShadowCapsule cap;
        if (!buildContactShadowCapsule(lo, hi, std::clamp(alpha, 0.0f, 1.0f), cap)) {
            continue;
        }
        const glm::vec3 d = glm::vec3(cap.baseRadius) - camPos;
        const float dist2 = glm::dot(d, d);
        if (dist2 > 45.0f * 45.0f) {
            continue;
        }
        candidates.push_back(Candidate {dist2, cap});
    }
    std::sort(candidates.begin(), candidates.end(), [](const Candidate &a, const Candidate &b) {
        return a.dist2 < b.dist2;
    });
    const size_t count = std::min(candidates.size(), static_cast<size_t>(graphics::kMaxContactShadowCapsules));
    _contactShadowCapsules.reserve(count);
    for (size_t i = 0; i < count; ++i) {
        _contactShadowCapsules.push_back(candidates[i].capsule);
    }
}

void SceneGraph::updateShadowLight(float dt) {
    auto closestLights = computeClosestLights(1, [this](auto &light, float distance2) {
        if (!light.modelNode().light()->shadow) {
            return false;
        }
        float radius = light.radius();
        return distance2 < radius * radius;
    });
    if (_shadowLight) {
        if (closestLights.empty() || _shadowLight != closestLights.front()) {
            _shadowActive = false;
        }
        if (_shadowActive) {
            _shadowStrength = glm::min(1.0f, _shadowStrength + kShadowFadeSpeed * dt);
        } else {
            _shadowStrength = glm::max(0.0f, _shadowStrength - kShadowFadeSpeed * dt);
            if (_shadowStrength == 0.0f) {
                _shadowLight = nullptr;
            }
        }
    }
    if (!_shadowLight && !closestLights.empty()) {
        _shadowLight = closestLights.front();
        _shadowActive = true;
    }
}

void SceneGraph::updateFlareLights() {
    _flareLights = computeClosestLights(kMaxFlareLights, [](auto &light, float distance2) {
        if (light.modelNode().light()->flares.empty()) {
            return false;
        }
        float radius = light.modelNode().light()->flareRadius;
        return distance2 < radius * radius;
    });
}

void SceneGraph::updateSounds() {
    std::vector<std::pair<SoundSceneNode *, float>> distances;
    glm::vec3 cameraPos(_activeCamera->localTransform()[3]);

    // For each sound, calculate its distance to the camera
    for (auto &root : _soundRoots) {
        if (!root->isEnabled()) {
            continue;
        }
        float dist2 = root->getSquareDistanceTo(cameraPos);
        float maxDist2 = root->maxDistance() * root->maxDistance();
        if (dist2 > maxDist2) {
            continue;
        }
        distances.push_back(std::make_pair(root.get(), dist2));
    }

    // Take up to N most closest sounds to the camera
    sort(distances.begin(), distances.end(), [](auto &left, auto &right) {
        int leftPriority = left.first->priority();
        int rightPriority = right.first->priority();
        if (leftPriority < rightPriority) {
            return true;
        }
        if (leftPriority > rightPriority) {
            return false;
        }
        return left.second < right.second;
    });
    if (distances.size() > kMaxSoundCount) {
        distances.erase(distances.begin() + kMaxSoundCount, distances.end());
    }

    // Mark closest sounds as audible and the rest inaudible. Decide first and
    // apply once: turning a sound inaudible stops it, so clearing every flag
    // before setting the chosen ones would restart each sound every frame.
    std::set<SoundSceneNode *> audible;
    for (auto &pair : distances) {
        audible.insert(pair.first);
    }
    for (auto &root : _soundRoots) {
        root->setAudible(audible.count(root.get()) != 0);
    }
}

void SceneGraph::refresh() {
    _opaqueMeshes.clear();
    _transparentMeshes.clear();
    _glowMeshes.clear();
    _overlayMeshes.clear();
    _shadowMeshes.clear();
    _lights.clear();
    _emitters.clear();

    for (auto &root : _modelRoots) {
        refreshFromNode(*root);
    }
}

static void collectCulledShadowLights(SceneNode &node, std::vector<LightSceneNode *> &lights) {
    if (!node.isEnabled()) {
        return;
    }
    if (node.type() == SceneNodeType::Light) {
        auto &light = static_cast<LightSceneNode &>(node);
        if (light.isDirectional() || (light.modelNode().light() && light.modelNode().light()->shadow)) {
            lights.push_back(&light);
        }
    }
    for (auto &child : node.children()) {
        collectCulledShadowLights(*child, lights);
    }
}

void SceneGraph::refreshFromNode(SceneNode &node) {
    // A disabled node (and its subtree) is skipped from the render lists, so
    // callers can suppress a specific mesh or emitter. The renderer otherwise
    // ignores isEnabled on child nodes.
    if (!node.isEnabled()) {
        return;
    }

    bool propagate = true;

    switch (node.type()) {
    case SceneNodeType::Model: {
        // Ignore models that have been culled, but keep directional and shadow
        // lights from culled rooms so looking away never drops the sun shadow.
        auto &model = static_cast<ModelSceneNode &>(node);
        if (model.isCulled()) {
            collectCulledShadowLights(model, _lights);
            propagate = false;
        }
        break;
    }
    case SceneNodeType::Mesh: {
        // For model nodes, determine whether they should be rendered and cast shadows
        auto &modelNode = static_cast<MeshSceneNode &>(node);
        if (modelNode.shouldRender()) {
            // Sort model nodes into transparent and opaque
            if (modelNode.isTransparent()) {
                _transparentMeshes.push_back(&modelNode);
                if (modelNode.isGlowMesh()) {
                    _glowMeshes.push_back(&modelNode);
                }
            } else {
                _opaqueMeshes.push_back(&modelNode);
            }
            if (modelNode.hasOverlays()) {
                _overlayMeshes.push_back(&modelNode);
            }
        }
        if (modelNode.shouldCastShadows()) {
            _shadowMeshes.push_back(&modelNode);
        }
        break;
    }
    case SceneNodeType::Light:
        _lights.push_back(static_cast<LightSceneNode *>(&node));
        break;
    case SceneNodeType::Emitter:
        _emitters.push_back(static_cast<EmitterSceneNode *>(&node));
        break;
    default:
        break;
    }

    if (propagate) {
        for (auto &child : node.children()) {
            refreshFromNode(*child);
        }
    }
}

void SceneGraph::prepareOpaqueLeafs() {
    _opaqueLeafs.clear();

    std::vector<SceneNode *> bucket;
    auto camera = _activeCamera->camera();

    // Group grass clusters into buckets without sorting
    for (auto &grass : _grassRoots) {
        if (!grass->isEnabled()) {
            continue;
        }
        for (auto &child : grass->children()) {
            if (child->type() != SceneNodeType::GrassCluster) {
                continue;
            }
            auto cluster = static_cast<GrassClusterSceneNode *>(child);
            if (!camera->isInFrustum(cluster->origin())) {
                continue;
            }
            if (bucket.size() >= kMaxGrassClusters) {
                _opaqueLeafs.push_back(std::make_pair(grass.get(), bucket));
                bucket.clear();
            }
            bucket.push_back(cluster);
        }
        if (!bucket.empty()) {
            _opaqueLeafs.push_back(std::make_pair(grass.get(), bucket));
            bucket.clear();
        }
    }
}

bool SceneGraph::hasShadowLight() const {
    return _graphicsOpt.shadows && (_shadowLight || _atmosSunShadowActive);
}

glm::vec3 SceneGraph::shadowLightPosition() const {
    if (_shadowLight) {
        return _shadowLight->origin();
    }
    if (_activeCamera && _activeCamera->camera()) {
        return _activeCamera->camera()->position() + _atmosSunShadowDir * 500.0f;
    }
    return _atmosSunShadowDir * 500.0f;
}

void sortByTransparencyHint(std::vector<MeshSceneNode *> &meshes) {
    // A higher hint is composed over a lower one.
    std::stable_sort(meshes.begin(), meshes.end(), [](auto a, auto b) {
        return a->modelNode().mesh()->transparency < b->modelNode().mesh()->transparency;
    });
}

void SceneGraph::prepareTransparentLeafs() {
    _transparentLeafs.clear();

    sortByTransparencyHint(_transparentMeshes);

    auto camera = _activeCamera->camera();

    // Add meshes and emitters to transparent leafs
    std::vector<SceneNode *> leafs;
    for (auto &mesh : _transparentMeshes) {
        leafs.push_back(mesh);
    }
    // Particles are dropped here rather than at the emitter, so the emitters
    // still simulate and still advance the shared random sequence. A switch
    // that also stopped the simulation would move every later draw's noise and
    // make two builds disagree for a reason that is not what is being compared.
    if (_graphicsOpt.particles) {
        // Emitters draw in ascending render order (the MDL emitter header's
        // uint16), so a higher order is composed later.
        std::vector<EmitterSceneNode *> emitters(_emitters.begin(), _emitters.end());
        std::stable_sort(emitters.begin(), emitters.end(), [](auto a, auto b) {
            return a->modelNode().emitter()->renderOrder < b->modelNode().emitter()->renderOrder;
        });
        for (auto &emitter : emitters) {
            for (auto &child : emitter->children()) {
                if (child->type() != SceneNodeType::Particle) {
                    continue;
                }
                auto particle = static_cast<ParticleSceneNode *>(child);
                // A particle is a quad about its position: one whose centre is
                // out of view can still cover the screen's edge (the
                // character screen's 3 m alignment streams and mist).
                float extent = 0.5f * glm::max(particle->size().x, particle->size().y);
                if (!camera->isInFrustum(AABB(particle->position() - glm::vec3(extent),
                                              particle->position() + glm::vec3(extent)))) {
                    continue;
                }
                leafs.push_back(particle);
            }
        }
    }

    // Group transparent leafs into buckets
    SceneNode *bucketParent = nullptr;
    std::vector<SceneNode *> bucket;
    for (auto leaf : leafs) {
        SceneNode *parent = leaf->parent();
        if (leaf->type() == SceneNodeType::Mesh) {
            parent = &static_cast<MeshSceneNode *>(leaf)->model();
        }
        if (!bucket.empty()) {
            int maxCount = 1;
            if (parent->type() == SceneNodeType::Emitter) {
                maxCount = kMaxParticles;
            } else if (parent->type() == SceneNodeType::Grass) {
                maxCount = kMaxGrassClusters;
            }
            if (bucketParent != parent || bucket.size() >= maxCount) {
                _transparentLeafs.push_back(std::make_pair(bucketParent, bucket));
                bucket.clear();
            }
        }
        bucketParent = parent;
        bucket.push_back(leaf);
    }
    if (bucketParent && !bucket.empty()) {
        _transparentLeafs.push_back(std::make_pair(bucketParent, bucket));
    }
}

void SceneGraph::captureReflectionProbe(const glm::vec3 &position, const glm::ivec2 &dim) {
    if (!_activeCamera) {
        return;
    }
    render(dim); // makes the pipeline for these options
    if (!_renderPipeline) {
        return;
    }
    if (!_probeCamera) {
        _probeCamera = newCamera();
        // 90 degrees both ways: rendered into the wide target stretched,
        // and squeezed back square when the face is stored.
        _probeCamera->setPerspectiveProjection(glm::radians(90.0f), 1.0f, graphics::kDefaultClipPlaneNear, graphics::kDefaultClipPlaneFar);
    }
    CameraSceneNode *previous = _activeCamera;
    auto prepare = [this]() {
        cullRoots();
        refresh();
        updateLighting();
        updateFlareLights();
        prepareOpaqueLeafs();
        prepareTransparentLeafs();
    };
    for (int face = 0; face < 6; ++face) {
        glm::vec3 dir = probeFaceDirection(face);
        glm::mat4 view = glm::lookAt(position, position + dir, probeFaceUp(face));
        _probeCamera->setLocalTransform(glm::inverse(view));
        _activeCamera = _probeCamera.get();
        prepare();
        render(dim);
        _renderPipeline->storeProbeFace(face);
    }
    _activeCamera = previous;
    prepare();
    _renderPipeline->setProbeValid(true);
    _renderPipeline->resetTemporal();
}

Texture &SceneGraph::render(const glm::ivec2 &dim) {
    // Options that change render targets make a new pipeline (Options >
    // Graphics applies at once). The same options keep the same pipeline.
    auto key = renderPipelineKey(_graphicsOpt) + "|" + std::to_string(dim.x) + "x" + std::to_string(dim.y);
    if (_renderPipeline && key != _renderPipelineKey) {
        _graphicsSvc.context.resetDrawFramebuffer();
        _graphicsSvc.context.resetReadFramebuffer();
        _renderPipeline.reset();
    }
    if (!_renderPipeline) {
        auto rendererType = _graphicsOpt.vkrt
                                ? RendererType::VulkanRT
                                : (_graphicsOpt.pbr ? RendererType::PBR : RendererType::Retro);
        _renderPipeline = _renderPipelineFactory.create(rendererType, dim);
        _renderPipeline->init();
        _renderPipelineKey = std::move(key);
    }
    auto &pipeline = *_renderPipeline;
    pipeline.reset();
    pipeline.setFrameTime(_presentationTime);
    bool guiScene = !_modelRoots.empty() && std::all_of(_modelRoots.begin(), _modelRoots.end(), [](auto &root) {
        return root->usage() == ModelUsage::GUI;
    });
    pipeline.setGuiScene(guiScene);

    auto cameraNode = this->camera();
    if (cameraNode) {
        auto camera = cameraNode->get().camera();
        std::string atmosProfile = resolveAtmosphereProfile(_graphicsOpt);
        const AtmospherePalette *palette = atmospherePalette(atmosProfile);
        bool hasSkyMesh = (palette && _graphicsOpt.atmosphere && !guiScene) ? sceneRootsHaveSkyboxMesh(_modelRoots) : false;
        bool outdoorAtmos = _graphicsOpt.atmosphere && !guiScene && palette != nullptr && hasSkyMesh;
        bool indoorAtmos = _graphicsOpt.atmosphere && !guiScene && !outdoorAtmos;

        glm::vec3 sunDir = palette ? glm::normalize(palette->defaultSunDir) : glm::normalize(glm::vec3(0.45f, -0.55f, 0.32f));
        bool foundDirLight = false;
        if (_shadowLight && _shadowLight->isDirectional()) {
            glm::vec3 delta = _shadowLight->origin() - camera->position();
            if (glm::dot(delta, delta) > 1e-4f) {
                sunDir = glm::normalize(delta);
                foundDirLight = true;
            }
        }
        if (!foundDirLight) {
            for (const auto *light : _activeLights) {
                if (light && light->isDirectional()) {
                    glm::vec3 delta = light->origin() - camera->position();
                    if (glm::dot(delta, delta) > 1e-4f) {
                        sunDir = glm::normalize(delta);
                        foundDirLight = true;
                        break;
                    }
                }
            }
        }
        if (foundDirLight) {
            float z = glm::clamp(sunDir.z, 0.18f, 0.34f);
            glm::vec2 xy(sunDir.x, sunDir.y);
            float xyLen = glm::length(xy);
            if (xyLen > 1e-4f) {
                sunDir = glm::vec3(xy * (std::sqrt(std::max(0.0f, 1.0f - z * z)) / xyLen), z);
            } else {
                sunDir = glm::normalize(glm::vec3(0.55f, -0.55f, z));
            }
        }
        float solarHour = 12.0f;
        glm::vec3 dayNightAmbientScale(1.0f);
        float nightFactor = 0.0f;
        float dawnFactor = 0.0f;
        float duskFactor = 0.0f;
        if (outdoorAtmos && palette && _graphicsOpt.dayNightCycle) {
            if (_graphicsOpt.dayNightHour >= 0.0f) {
                solarHour = std::fmod(_graphicsOpt.dayNightHour, 24.0f);
            } else {
                float cycleSec = std::max(10.0f, _graphicsOpt.dayNightCycleSeconds);
                solarHour = std::fmod(10.0f + (_atmosTime / cycleSec) * 24.0f, 24.0f);
            }
            if (solarHour < 0.0f) {
                solarHour += 24.0f;
            }
            auto smoothBand = [](float edge0, float edge1, float x) {
                float t = glm::clamp((x - edge0) / std::max(1e-4f, edge1 - edge0), 0.0f, 1.0f);
                return t * t * (3.0f - 2.0f * t);
            };
            dawnFactor = smoothBand(4.5f, 6.0f, solarHour) * (1.0f - smoothBand(6.2f, 7.8f, solarHour));
            duskFactor = smoothBand(16.8f, 18.25f, solarHour) * (1.0f - smoothBand(18.5f, 20.0f, solarHour));
            float dayWeight = smoothBand(5.2f, 7.4f, solarHour) * (1.0f - smoothBand(17.4f, 19.6f, solarHour));
            nightFactor = glm::clamp(1.0f - dayWeight - 0.55f * (dawnFactor + duskFactor), 0.0f, 1.0f);

            // Continuous sun orbit across the day, shifting to elevated moonlight at night so
            // directional shadow maps remain stable and terrains stay navigable.
            float az = ((solarHour - 6.0f) / 12.0f) * glm::pi<float>();
            float sunElev = std::sin(az) * 0.72f;
            float moonAz = ((solarHour + 6.0f) / 12.0f) * glm::pi<float>();
            float dayElev = glm::max(0.16f, sunElev);
            float nightElev = 0.42f + 0.14f * std::max(0.0f, std::cos(moonAz));
            glm::vec3 solarVec = glm::normalize(glm::vec3(std::cos(az), -0.58f, dayElev));
            glm::vec3 lunarVec = glm::normalize(glm::vec3(0.45f * std::cos(moonAz), 0.52f, nightElev));
            sunDir = glm::normalize(glm::mix(solarVec, lunarVec, nightFactor));
        }

        _atmosSunShadowActive = outdoorAtmos && _graphicsOpt.shadows && !_shadowLight;
        if (_atmosSunShadowActive) {
            _atmosSunShadowDir = glm::normalize(glm::vec3(sunDir.x, sunDir.y, glm::max(sunDir.z, 0.38f)));
        }

        // TAA jitters the projection of the draw only: the camera itself,
        // picking and everything the simulation sees keep the plain one.
        pipeline.setCamera(camera->projection(), camera->view());
        glm::vec2 jitter = pipeline.projectionJitter();
        float noiseFrame = pipeline.temporalNoiseFrame();
        _graphicsSvc.uniforms.setGlobals([this, &camera, &jitter, &dim, &noiseFrame, palette, outdoorAtmos, indoorAtmos, &sunDir, &atmosProfile, dawnFactor, duskFactor, nightFactor](auto &globals) {
            // Soft shadows (PCSS) or the retail filter; read per frame.
            globals.shadowSoftness = _graphicsOpt.softShadows ? 1.0f : 0.0f;
            globals.shadowNoiseFrame = noiseFrame;
            globals.lightClamp = _graphicsOpt.tonemap ? kToneMappedLightClamp : 1.0f;
            globals.particleParams.y = _graphicsOpt.reflections ? 1.0f : 0.0f;
            globals.particleParams.z = _graphicsOpt.saberFx ? 1.0f : 0.0f;
            globals.projection = camera->projection();
            globals.projectionInv = camera->projectionInv();
            if (jitter != glm::vec2(0.0f)) {
                globals.projection[2][0] += 2.0f * jitter.x / static_cast<float>(dim.x);
                globals.projection[2][1] += 2.0f * jitter.y / static_cast<float>(dim.y);
                globals.projectionInv = glm::inverse(globals.projection);
            }
            globals.view = camera->view();
            globals.viewInv = camera->viewInv();
            globals.cameraPosition = glm::vec4(camera->position(), 1.0f);
            globals.worldAmbientColor = glm::vec4(ambientLightColor(), 1.0f);
            globals.clipNear = camera->zNear();
            globals.clipFar = camera->zFar();
            size_t lightCount = std::min(_activeLights.size(), static_cast<size_t>(kMaxLights));
            for (size_t i = 0; i < lightCount; ++i) {
                auto &light = globals.lights[i];
                light.position = glm::vec4(_activeLights[i]->origin(), _activeLights[i]->isDirectional() ? 0.0f : 1.0f);
                light.color = glm::vec4(_activeLights[i]->color(), 1.0f);
                light.multiplier = _activeLights[i]->multiplier() * _activeLights[i]->strength() * _activeLights[i]->presence();
                light.radius = _activeLights[i]->radius();
                light.ambientOnly = static_cast<int>(_activeLights[i]->modelNode().light()->ambientOnly);
                light.dynamicType = _activeLights[i]->modelNode().light()->dynamicType;
            }
            for (const auto &tl : _transientLights) {
                const float frac = 1.0f - std::clamp(tl.elapsed / std::max(tl.duration, 0.001f), 0.0f, 1.0f);
                const float effMult = tl.multiplier * std::pow(frac, 1.4f);
                if (effMult <= 0.001f) {
                    continue;
                }
                size_t dstIdx = lightCount;
                if (dstIdx >= static_cast<size_t>(kMaxLights)) {
                    size_t replaceIdx = static_cast<size_t>(kMaxLights);
                    for (size_t i = lightCount; i-- > 0;) {
                        if (globals.lights[i].position.w > 0.5f) {
                            replaceIdx = i;
                            break;
                        }
                    }
                    if (replaceIdx >= static_cast<size_t>(kMaxLights)) {
                        break;
                    }
                    dstIdx = replaceIdx;
                } else {
                    ++lightCount;
                }
                auto &light = globals.lights[dstIdx];
                light.position = glm::vec4(tl.position, 1.0f);
                light.color = glm::vec4(tl.color, 1.0f);
                light.multiplier = effMult;
                light.radius = tl.radius;
                light.ambientOnly = 0;
                light.dynamicType = 1;
            }
            globals.numLights = static_cast<int>(lightCount);
            if (hasShadowLight()) {
                computeLightSpaceMatrices();
                for (int i = 0; i < kNumShadowLightSpace; ++i) {
                    globals.shadowLightSpace[i] = _shadowLightSpace[i];
                }
                globals.shadowLightPosition = glm::vec4(shadowLightPosition(), isShadowLightDirectional() ? 0.0 : 1.0);
                globals.shadowCascadeFarPlanes = _shadowCascadeFarPlanes;
                globals.shadowStrength = shadowStrength();
                globals.shadowRadius = shadowRadius();
            } else {
                globals.shadowStrength = 0.0f;
            }
            globals.forceSight = glm::vec4(isForceSightEnabled() ? 1.0f : 0.0f, 0.0f, 0.0f, 0.0f);
            if (isFogEnabled()) {
                globals.fogNear = fogNear();
                globals.fogFar = fogFar();
                // Under Force Sight the fog turns to the darkened grey of its
                // colour (upstream #356).
                static const glm::vec3 kForceSightFogLuminance {0.30f, 0.59f, 0.11f};
                globals.fogColor = isForceSightEnabled()
                                       ? glm::vec4(glm::vec3(glm::dot(fogColor(), kForceSightFogLuminance) * 0.65f), 1.0f)
                                       : glm::vec4(fogColor(), 1.0f);
            } else {
                globals.fogNear = 0.0f;
                globals.fogFar = 0.0f;
            }
            if (outdoorAtmos && palette) {
                WeatherState ws;
                if (!_areaWeather.interior) {
                    ws = evaluateDeterministicWeather(_graphicsOpt.weatherOverride, atmosProfile, _areaWeather, _windPower, _atmosTime, _weatherClock);
                }
                glm::vec3 effZenith = palette->zenithColor;
                glm::vec3 effHorizon = palette->horizonColor;
                glm::vec3 baseSunCol = palette->sunColor;
                glm::vec3 effShadowTint = palette->shadowTint;
                float effTwinSun = palette->twinSun;
                float godrayMul = 1.0f;

                if (_graphicsOpt.dayNightCycle) {
                    // Apply continuous 4-phase Dawn -> Day -> Golden Dusk -> Starlit Night palette blending.
                    effZenith = glm::mix(effZenith, glm::vec3(0.18f, 0.20f, 0.44f), dawnFactor * 0.85f);
                    effHorizon = glm::mix(effHorizon, glm::vec3(0.92f, 0.50f, 0.34f), dawnFactor * 0.85f);
                    baseSunCol = glm::mix(baseSunCol, glm::vec3(1.12f, 0.72f, 0.48f), dawnFactor * 0.85f);
                    effShadowTint = glm::mix(effShadowTint, glm::vec3(0.42f, 0.34f, 0.56f), dawnFactor * 0.75f);

                    effZenith = glm::mix(effZenith, glm::vec3(0.14f, 0.13f, 0.34f), duskFactor * 0.88f);
                    effHorizon = glm::mix(effHorizon, glm::vec3(0.95f, 0.36f, 0.18f), duskFactor * 0.90f);
                    baseSunCol = glm::mix(baseSunCol, glm::vec3(1.18f, 0.50f, 0.24f), duskFactor * 0.90f);
                    effShadowTint = glm::mix(effShadowTint, glm::vec3(0.36f, 0.22f, 0.44f), duskFactor * 0.80f);
                    godrayMul = glm::mix(godrayMul, 1.45f, duskFactor);

                    // Night zenith remains < 0.10 RGB so i_sky.glsl enables the twinkling starfield while
                    // keeping terrain illuminated with cool silver-blue moonlight.
                    effZenith = glm::mix(effZenith, glm::vec3(0.022f, 0.038f, 0.088f), nightFactor);
                    effHorizon = glm::mix(effHorizon, glm::vec3(0.060f, 0.100f, 0.190f), nightFactor);
                    baseSunCol = glm::mix(baseSunCol, glm::vec3(0.28f, 0.40f, 0.62f), nightFactor * 0.92f);
                    effShadowTint = glm::mix(effShadowTint, glm::vec3(0.18f, 0.24f, 0.42f), nightFactor * 0.88f);
                    effTwinSun = glm::mix(effTwinSun, 0.0f, nightFactor * 0.90f);

                    glm::vec3 ambientMul = glm::mix(glm::vec3(1.0f), glm::vec3(0.92f, 0.84f, 0.90f), dawnFactor * 0.65f);
                    ambientMul = glm::mix(ambientMul, glm::vec3(0.94f, 0.78f, 0.70f), duskFactor * 0.70f);
                    ambientMul = glm::mix(ambientMul, glm::vec3(0.46f, 0.56f, 0.78f), nightFactor);
                    globals.worldAmbientColor = glm::vec4(glm::vec3(globals.worldAmbientColor) * ambientMul, 1.0f);
                    if (isFogEnabled()) {
                        glm::vec3 nightFog(0.06f, 0.10f, 0.18f);
                        glm::vec3 duskFog(0.46f, 0.22f, 0.16f);
                        glm::vec3 fogTint = glm::mix(glm::vec3(globals.fogColor), duskFog, duskFactor * 0.50f);
                        fogTint = glm::mix(fogTint, nightFog, nightFactor * 0.80f);
                        globals.fogColor = glm::vec4(fogTint, 1.0f);
                    }
                }

                float effCov = glm::mix(palette->cloudCoverage, 0.90f, ws.overcast * 0.82f);
                float effDens = glm::mix(palette->cloudDensity, 1.12f, ws.overcast * 0.75f);
                glm::vec3 effSunCol = baseSunCol * glm::mix(1.0f, 0.46f, ws.overcast) +
                                      glm::vec3(0.50f, 0.65f, 1.05f) * (ws.lightningFlash * 0.45f);
                float effHaze = glm::mix(palette->hazeStrength, 0.95f, glm::max(ws.overcast * 0.55f, ws.precipIntensity * 0.85f));
                float effGodray = palette->godrayStrength * godrayMul * glm::mix(1.0f, 0.55f, ws.overcast);

                globals.atmosSunDir = glm::vec4(sunDir, _atmosTime);
                globals.atmosSunColor = glm::vec4(effSunCol, effTwinSun);
                globals.atmosZenithColor = glm::vec4(effZenith, effCov);
                globals.atmosHorizonColor = glm::vec4(effHorizon, effDens);
                globals.atmosShadowTint = glm::vec4(effShadowTint, palette->skyBlend);
                float skyDayFactor = _graphicsOpt.dayNightCycle ? glm::clamp(1.0f - nightFactor, 0.0f, 1.0f) : 1.0f;
                globals.atmosParams = glm::vec4(1.0f, effHaze, effGodray, skyDayFactor);
                globals.weatherParams = glm::vec4(ws.precipIntensity, ws.wetness, ws.windScale, ws.lightningFlash);
                globals.weatherConfig = glm::vec4(ws.precipType, ws.overcast, ws.windDir.x, ws.windDir.y);
            } else {
                globals.atmosSunDir = glm::vec4(sunDir, _atmosTime);
                globals.atmosSunColor = glm::vec4(0.0f);
                globals.atmosZenithColor = glm::vec4(0.0f);
                globals.atmosHorizonColor = glm::vec4(0.0f);
                globals.atmosShadowTint = glm::vec4(0.0f);
                globals.atmosParams = glm::vec4(0.0f, 0.0f, 0.0f, indoorAtmos ? 1.0f : 0.0f);
                globals.weatherParams = glm::vec4(0.0f, 0.0f, 1.0f, 0.0f);
                globals.weatherConfig = glm::vec4(0.0f, 0.0f, 0.76f, -0.65f);
            }
            const size_t capCount = std::min(_contactShadowCapsules.size(), static_cast<size_t>(graphics::kMaxContactShadowCapsules));
            const bool contactOn = _graphicsOpt.contactShadows && capCount > 0 && !isForceSightEnabled();
            globals.contactShadowParams = glm::vec4(static_cast<float>(capCount), 0.35f, 0.65f, contactOn ? 1.0f : 0.0f);
            for (size_t i = 0; i < static_cast<size_t>(graphics::kMaxContactShadowCapsules); ++i) {
                globals.contactShadowCapsules[i] = (i < capCount) ? _contactShadowCapsules[i] : graphics::ContactShadowCapsule();
            }
        });
        auto halfDim = dim / 2;
        auto screenProjection = glm::mat4(1.0f);
        screenProjection *= glm::scale(glm::vec3(halfDim.x, halfDim.y, 1.0f));
        screenProjection *= glm::translate(glm::vec3(0.5f, 0.5f, 0.0f));
        screenProjection *= glm::scale(glm::vec3(0.5f, 0.5f, 1.0f));
        screenProjection *= camera->projection();
        _graphicsSvc.uniforms.setScreenEffect([&camera, &screenProjection](auto &screenEffect) {
            screenEffect.projection = camera->projection();
            screenEffect.projectionInv = glm::inverse(screenEffect.projection);
            screenEffect.screenProjection = screenProjection;
            screenEffect.clipNear = camera->zNear();
            screenEffect.clipFar = camera->zFar();
        });
        if (hasShadowLight()) {
            auto passName = isShadowLightDirectional()
                                ? RenderPassName::DirLightShadowsPass
                                : RenderPassName::PointLightShadows;
            pipeline.inRenderPass(passName, [this](auto &pass) {
                renderShadows(pass);
            });
        }
        pipeline.inRenderPass(RenderPassName::OpaqueGeometry, [this](auto &pass) {
            renderOpaque(pass);
        });
        if (!_glowMeshes.empty()) {
            pipeline.inRenderPass(RenderPassName::GlowGeometry, [this](auto &pass) {
                renderGlow(pass);
            });
        }
        pipeline.inRenderPass(RenderPassName::TransparentGeometry, [this](auto &pass) {
            renderTransparent(pass);
        });
        pipeline.inRenderPass(RenderPassName::PostProcessing, [this, &camera](auto &pass) {
            if (!_flareLights.empty()) {
                renderLensFlares(pass);
            }
        });
        pipeline.inRenderPass(RenderPassName::Debug, [this, &camera](auto &pass) {
            renderDrawDebug(pass, _graphicsSvc, _resourceSvc, name());
        });
    }

    pipeline.setFrameEffects(_frameEffects);
    if (_graphicsOpt.vkrt) {
        RayTraceSceneData rtScene;
        rtScene.opaqueMeshes = &_opaqueMeshes;
        rtScene.glowMeshes = &_glowMeshes;
        rtScene.lights = &_lights;
        rtScene.ambientColor = ambientLightColor();
        rtScene.fogEnabled = isFogEnabled();
        rtScene.fogNear = fogNear();
        rtScene.fogFar = fogFar();
        rtScene.fogColor = fogColor();
        rtScene.isGuiScene = guiScene;
        if (cameraNode) {
            auto cam = cameraNode->get().camera();
            rtScene.cameraPos = cam->position();
            rtScene.view = cam->view();
            rtScene.projection = cam->projection();
            rtScene.viewProj = cam->projection() * cam->view();
            rtScene.invViewProj = glm::inverse(rtScene.viewProj);
        }
        pipeline.setRayTraceScene(rtScene);
    }
    return pipeline.render();
}

void SceneGraph::renderShadows(IRenderPass &pass) {
    if (!_activeCamera) {
        return;
    }
    _graphicsSvc.context.withFaceCullMode(FaceCullMode::None, [this, &pass]() {
        for (auto &mesh : _shadowMeshes) {
            mesh->renderShadow(pass);
        }
    });
}

void SceneGraph::renderOpaque(IRenderPass &pass) {
    if (!_activeCamera) {
        return;
    }
    if (_renderWalkmeshes || _renderTriggers) {
        _graphicsSvc.uniforms.setWalkmesh([this](auto &walkmesh) {
            for (int i = 0; i < kMaxWalkmeshMaterials - 1; ++i) {
                walkmesh.materials[i] = _walkableSurfaces.count(i) > 0 ? glm::vec4(0.0f, 1.0f, 0.0f, 1.0f) : glm::vec4(1.0f, 0.0f, 0.0f, 1.0f);
            }
            walkmesh.materials[kMaxWalkmeshMaterials - 1] = glm::vec4(0.0f, 0.0f, 1.0f, 1.0f); // triggers
        });
    }

    // Draw opaque meshes
    for (auto &mesh : _opaqueMeshes) {
        mesh->render(pass);
    }
    // Draw opaque leafs
    for (auto &[node, leafs] : _opaqueLeafs) {
        node->renderLeafs(pass, leafs);
    }

    issueRoomOcclusionQueries();

    if (_renderAABB) {
        for (auto &model : _modelRoots) {
            if (model->isEnabled() && !model->isCulled()) {
                model->renderAABB(pass);
            }
        }
    }
    if (_renderWalkmeshes) {
        for (auto &walkmesh : _walkmeshRoots) {
            if (walkmesh->isEnabled() && !walkmesh->isCulled()) {
                walkmesh->render(pass);
            }
        }
    }
    if (_renderTriggers) {
        for (auto &trigger : _triggerRoots) {
            if (trigger->isEnabled() && !trigger->isCulled()) {
                trigger->render(pass);
            }
        }
    }
}

void SceneGraph::renderTransparent(IRenderPass &pass) {
    if (!_activeCamera || _renderWalkmeshes) {
        return;
    }
    // Draw transparent leafs (incl. meshes)
    for (auto &[node, leafs] : _transparentLeafs) {
        node->renderLeafs(pass, leafs);
    }
    // Programmed body overlays: additive passes over the meshes beneath.
    for (auto &mesh : _overlayMeshes) {
        mesh->renderOverlays(pass);
    }
    if (!_groundTelegraphs.empty()) {
        renderGroundTelegraphs(pass);
    }
    if (!_saberMarks.empty()) {
        renderSaberMarks(pass);
    }
}

void SceneGraph::renderSaberMarks(IRenderPass &pass) {
    if (graphics::isNoGpuMode() || _saberMarks.empty()) {
        return;
    }
    if (!_saberMarkTex) {
        Texture::Properties props;
        props.minFilter = Texture::Filtering::Linear;
        props.magFilter = Texture::Filtering::Linear;
        props.wrap = Texture::Wrapping::ClampToEdge;
        _saberMarkTex = std::make_unique<Texture>("kjk_saber_scorch", TextureType::TwoDim, std::move(props));
        constexpr int kTexSize = 64;
        auto pixels = std::make_shared<ByteBuffer>(kTexSize * kTexSize * 4, 255);
        for (int y = 0; y < kTexSize; ++y) {
            const float ny = (static_cast<float>(y) + 0.5f) / static_cast<float>(kTexSize) * 2.0f - 1.0f;
            for (int x = 0; x < kTexSize; ++x) {
                const float nx = (static_cast<float>(x) + 0.5f) / static_cast<float>(kTexSize) * 2.0f - 1.0f;
                // Smooth capsule slash falloff: bright center ridge tapering to zero at edges.
                const float dx = std::max(0.0f, std::abs(nx) - 0.35f) / 0.65f;
                const float dy = std::abs(ny);
                const float r2 = dx * dx + dy * dy;
                const float profile = (r2 >= 1.0f) ? 0.0f : std::pow(1.0f - r2, 1.75f);
                const uint8_t alpha = static_cast<uint8_t>(std::clamp(std::lround(profile * 255.0f), 0L, 255L));
                const size_t idx = static_cast<size_t>((y * kTexSize + x) * 4);
                (*pixels)[idx + 0] = 255;
                (*pixels)[idx + 1] = 255;
                (*pixels)[idx + 2] = 255;
                (*pixels)[idx + 3] = alpha;
            }
        }
        _saberMarkTex->setPixels(kTexSize, kTexSize, PixelFormat::RGBA8, Texture::Layer {std::move(pixels)}, true);
        _saberMarkTex->init();
    }
    if (!_saberMarkMesh) {
        auto layout = Mesh::VertexLayoutBuilder()
                          .stride(8 * sizeof(float))
                          .offPosition(0)
                          .offNormals(3 * sizeof(float))
                          .offUV1(6 * sizeof(float))
                          .build();
        std::vector<Mesh::Vertex> initVerts;
        for (int i = 0; i < 4; ++i) {
            initVerts.push_back(Mesh::VertexBuilder().position(glm::vec3(0.0f)).normal(glm::vec3(0.0f, 0.0f, 1.0f)).uv1(glm::vec2(0.5f)).build());
        }
        std::vector<Mesh::Face> initFaces {{Mesh::Face({0, 1, 2})}, {Mesh::Face({0, 2, 3})}};
        _saberMarkMesh = std::make_unique<Mesh>(std::move(initVerts), std::move(layout), std::move(initFaces));
        _saberMarkMesh->init();
    }

    auto drawQuad = [&](const glm::vec3 &center,
                        const glm::vec3 &normal,
                        const glm::vec3 &uVec,
                        const glm::vec3 &vVec,
                        const glm::vec3 &color,
                        float alpha,
                        bool additive) {
        std::vector<Mesh::Vertex> verts {
            Mesh::VertexBuilder().position(center - uVec - vVec).normal(normal).uv1(glm::vec2(0.0f, 0.0f)).build(),
            Mesh::VertexBuilder().position(center + uVec - vVec).normal(normal).uv1(glm::vec2(1.0f, 0.0f)).build(),
            Mesh::VertexBuilder().position(center + uVec + vVec).normal(normal).uv1(glm::vec2(1.0f, 1.0f)).build(),
            Mesh::VertexBuilder().position(center - uVec + vVec).normal(normal).uv1(glm::vec2(0.0f, 1.0f)).build(),
        };
        std::vector<Mesh::Face> faces {{Mesh::Face({0, 1, 2})}, {Mesh::Face({0, 2, 3})}};
        _saberMarkMesh->update(verts, faces);

        Material mat;
        mat.type = MaterialType::TransparentModel;
        mat.textures.insert({TextureUnits::mainTex, *_saberMarkTex});
        mat.color = glm::vec4(color, alpha);
        mat.diffuseColor = glm::vec3(1.0f);
        mat.shell = glm::vec3(0.0f, 0.0f, additive ? 1.0f : 0.0f);
        mat.faceCulling = FaceCullMode::None;
        pass.draw(*_saberMarkMesh, mat, glm::mat4(1.0f), glm::mat4(1.0f));
    };

    for (const auto &mark : _saberMarks.marks()) {
        const auto app = evaluateSaberMarkAppearance(mark.age, mark.lifetime);
        glm::vec3 bitangent = glm::cross(mark.normal, mark.tangent);
        const float bLen = glm::length(bitangent);
        if (bLen < 1e-4f) {
            continue;
        }
        bitangent /= bLen;
        const glm::vec3 center = mark.position + mark.normal * kSaberMarkNormalBias;
        if (app.charAlpha > 0.01f) {
            drawQuad(
                center,
                mark.normal,
                mark.tangent * mark.halfLength,
                bitangent * mark.halfWidth,
                app.charColor,
                app.charAlpha,
                false);
        }
        if (app.glowAlpha > 0.01f) {
            drawQuad(
                center + mark.normal * 0.002f,
                mark.normal,
                mark.tangent * (mark.halfLength * 0.86f),
                bitangent * (mark.halfWidth * 0.58f),
                app.glowColor,
                app.glowAlpha,
                true);
        }
    }
}

void SceneGraph::renderGroundTelegraphs(IRenderPass &pass) {
    if (!_telegraphWhiteTex) {
        Texture::Properties props;
        props.minFilter = Texture::Filtering::Linear;
        props.magFilter = Texture::Filtering::Linear;
        props.wrap = Texture::Wrapping::ClampToEdge;
        _telegraphWhiteTex = std::make_unique<Texture>("telegraph_white", TextureType::TwoDim, std::move(props));
        auto pixels = std::make_shared<ByteBuffer>(16 * 4, 255);
        _telegraphWhiteTex->setPixels(4, 4, PixelFormat::RGBA8, Texture::Layer {std::move(pixels)}, true);
        _telegraphWhiteTex->init();
    }
    if (!_telegraphMesh) {
        auto layout = Mesh::VertexLayoutBuilder()
                          .stride(8 * sizeof(float))
                          .offPosition(0)
                          .offNormals(3 * sizeof(float))
                          .offUV1(6 * sizeof(float))
                          .build();
        std::vector<Mesh::Vertex> initVerts;
        for (int i = 0; i < 3; ++i) {
            initVerts.push_back(Mesh::VertexBuilder().position(glm::vec3(0.0f)).normal(glm::vec3(0.0f, 0.0f, 1.0f)).uv1(glm::vec2(0.5f)).build());
        }
        std::vector<Mesh::Face> initFaces {{Mesh::Face({0, 1, 2})}};
        _telegraphMesh = std::make_unique<Mesh>(std::move(initVerts), std::move(layout), std::move(initFaces));
        _telegraphMesh->init();
    }

    auto emitRingArc = [&](float innerR, float outerR, float z, float startAng, float endAng, int segs,
                           const glm::vec3 &center, const glm::vec3 &color, float alpha, bool additive) {
        if (outerR <= innerR + 0.01f || segs < 2) {
            return;
        }
        std::vector<Mesh::Vertex> verts;
        std::vector<Mesh::Face> faces;
        verts.reserve((segs + 1) * 2);
        faces.reserve(segs * 2);
        const glm::vec3 nrm(0.0f, 0.0f, 1.0f);
        const glm::vec2 uv(0.5f, 0.5f);
        if (innerR <= 0.01f) {
            verts.push_back(Mesh::VertexBuilder().position(glm::vec3(center.x, center.y, z)).normal(nrm).uv1(uv).build());
            for (int i = 0; i <= segs; ++i) {
                float t = static_cast<float>(i) / static_cast<float>(segs);
                float a = startAng + (endAng - startAng) * t;
                glm::vec3 p(center.x + outerR * std::cos(a), center.y + outerR * std::sin(a), z);
                verts.push_back(Mesh::VertexBuilder().position(p).normal(nrm).uv1(uv).build());
            }
            for (int i = 0; i < segs; ++i) {
                faces.push_back(Mesh::Face({0, static_cast<uint16_t>(i + 1), static_cast<uint16_t>(i + 2)}));
            }
        } else {
            for (int i = 0; i <= segs; ++i) {
                float t = static_cast<float>(i) / static_cast<float>(segs);
                float a = startAng + (endAng - startAng) * t;
                float ca = std::cos(a), sa = std::sin(a);
                verts.push_back(Mesh::VertexBuilder().position(glm::vec3(center.x + innerR * ca, center.y + innerR * sa, z)).normal(nrm).uv1(uv).build());
                verts.push_back(Mesh::VertexBuilder().position(glm::vec3(center.x + outerR * ca, center.y + outerR * sa, z)).normal(nrm).uv1(uv).build());
            }
            for (int i = 0; i < segs; ++i) {
                uint16_t b = static_cast<uint16_t>(i * 2);
                faces.push_back(Mesh::Face({b, static_cast<uint16_t>(b + 1), static_cast<uint16_t>(b + 3)}));
                faces.push_back(Mesh::Face({b, static_cast<uint16_t>(b + 3), static_cast<uint16_t>(b + 2)}));
            }
        }
        _telegraphMesh->update(verts, faces);
        Material mat;
        mat.type = MaterialType::TransparentModel;
        mat.textures.insert({TextureUnits::mainTex, *_telegraphWhiteTex});
        mat.color = glm::vec4(color, alpha);
        mat.diffuseColor = glm::vec3(1.0f);
        mat.shell = glm::vec3(0.0f, 0.0f, additive ? 1.0f : 0.0f);
        mat.faceCulling = FaceCullMode::None;
        pass.draw(*_telegraphMesh, mat, glm::mat4(1.0f), glm::mat4(1.0f));
    };

    for (const auto &t : _groundTelegraphs) {
        const float progress = glm::clamp(t.elapsed / std::max(0.1f, t.duration), 0.0f, 1.0f);
        const bool isCone = (t.shape == 1);
        const bool isRing = (t.shape == 2);
        const bool isSoak = (t.shape == 3);
        const bool isStanceAura = (t.shape == 4);
        if (isStanceAura) {
            const float outerR = std::max(0.35f, t.radius);
            const float innerR = std::clamp(t.innerRadius, 0.20f, outerR - 0.08f);
            const float z = t.center.z + 0.13f;
            const float pulse = 0.86f + 0.14f * std::sin(t.facingRad * 2.0f);
            // Crisp saturated concentric foot ring + twin opposing orbiting arcs + bright edge gleam
            emitRingArc(innerR, innerR + 0.09f, z, -glm::pi<float>(), glm::pi<float>(), 36, t.center, t.color, 0.58f * pulse, false);
            const float arcHalf = glm::clamp(t.arcRad * 0.5f, 0.28f, 1.25f);
            const float opp = t.facingRad + glm::pi<float>();
            emitRingArc(outerR - 0.11f, outerR, z + 0.015f, t.facingRad - arcHalf, t.facingRad + arcHalf, 16, t.center, t.color, 0.85f * pulse, false);
            emitRingArc(outerR - 0.11f, outerR, z + 0.015f, opp - arcHalf, opp + arcHalf, 16, t.center, t.color, 0.85f * pulse, false);
            emitRingArc(outerR - 0.04f, outerR, z + 0.020f, t.facingRad - arcHalf, t.facingRad + arcHalf, 16, t.center, t.color * 1.20f, 0.65f * pulse, true);
            emitRingArc(outerR - 0.04f, outerR, z + 0.020f, opp - arcHalf, opp + arcHalf, 16, t.center, t.color * 1.20f, 0.65f * pulse, true);
            continue;
        }
        const float halfArc = isCone ? glm::clamp(t.arcRad * 0.5f, 0.08f, glm::pi<float>()) : glm::pi<float>();
        const float startAng = t.facingRad - halfArc;
        const float endAng = t.facingRad + halfArc;
        const int segs = isCone ? std::clamp(static_cast<int>(std::ceil(halfArc * 20.0f)), 10, 40) : 40;
        const float baseInner = isRing ? std::max(0.25f, t.innerRadius) : 0.0f;
        const float rimW = std::clamp(t.radius * 0.06f, 0.14f, 0.42f);

        // Layer 1: translucent ground zone footprint
        emitRingArc(baseInner, t.radius, t.center.z + 0.12f, startAng, endAng, segs, t.center, t.color, 0.24f, false);
        // Layer 2: expanding charge fill showing exact detonation progress
        float fillOuter = isSoak ? t.radius : (baseInner + (t.radius - baseInner) * progress);
        float fillAlpha = isSoak ? (0.30f + 0.25f * std::sin(t.elapsed * 7.0f)) : (0.34f + 0.24f * progress);
        emitRingArc(baseInner, fillOuter, t.center.z + 0.14f, startAng, endAng, segs, t.center, t.color, fillAlpha, true);
        // Layer 3: high-contrast outer perimeter ring (and inner ring for donuts)
        float rimAlpha = 0.82f + 0.18f * std::abs(std::sin(t.elapsed * 6.0f));
        emitRingArc(std::max(0.05f, t.radius - rimW), t.radius, t.center.z + 0.16f, startAng, endAng, segs, t.center, t.color * 1.15f, rimAlpha, true);
        if (isRing && baseInner > 0.2f) {
            emitRingArc(baseInner, baseInner + rimW, t.center.z + 0.16f, startAng, endAng, segs, t.center, t.color * 1.15f, rimAlpha, true);
        }
    }
}

// Lightsaber glow: the halo is the glow buffer at this strength, and each
// trail interval is filled with this many interpolated blades.
static constexpr float kSaberHaloBoost = 1.35f;
static constexpr int kSaberTrailSubsteps = 4;
static constexpr float kSaberTrailAlpha = 0.55f;

void SceneGraph::renderGlow(IRenderPass &pass) {
    if (!_activeCamera || _renderWalkmeshes) {
        return;
    }
    for (auto &mesh : _glowMeshes) {
        if (!_graphicsOpt.saberFx) {
            mesh->render(pass);
            continue;
        }
        mesh->renderAt(pass, mesh->absoluteTransform(), kSaberHaloBoost, 1.0f);
        // The arc: blades between the remembered placements, fading out.
        const auto &trail = mesh->trail();
        int intervals = static_cast<int>(trail.size()) - 1;
        for (int i = 0; i < intervals; ++i) {
            for (int s = 1; s <= kSaberTrailSubsteps; ++s) {
                float f = static_cast<float>(s) / kSaberTrailSubsteps;
                glm::mat4 t = trail[i] * (1.0f - f) + trail[i + 1] * f;
                float age = (static_cast<float>(i) + f) / static_cast<float>(intervals);
                float fade = (1.0f - age) * (1.0f - age);
                mesh->renderAt(pass, t, 1.0f, kSaberTrailAlpha * fade);
            }
        }
    }
}

void SceneGraph::renderLensFlares(IRenderPass &pass) {
    // Draw lens flares
    if (_flareLights.empty() || _renderWalkmeshes) {
        return;
    }
    _graphicsSvc.context.withDepthTestMode(DepthTestMode::None, [this, &pass]() {
        for (auto &light : _flareLights) {
            Collision collision;
            if (testLineOfSight(_activeCamera->origin(), light->origin(), collision)) {
                continue;
            }
            // Every flare of the light, each at its own place on the line
            // from the light through the middle of the screen.
            const auto &flares = light->modelNode().light()->flares;
            for (const auto &flare : flares) {
                light->renderLensFlare(pass, flare);
            }
        }
    });
}

static std::vector<glm::vec4> computeFrustumCornersWorldSpace(const glm::mat4 &projection, const glm::mat4 &view) {
    auto inv = glm::inverse(projection * view);

    std::vector<glm::vec4> corners;
    for (auto x = 0; x < 2; ++x) {
        for (auto y = 0; y < 2; ++y) {
            for (auto z = 0; z < 2; ++z) {
                auto pt = inv * glm::vec4(
                                    2.0f * x - 1.0f,
                                    2.0f * y - 1.0f,
                                    2.0f * z - 1.0f,
                                    1.0f);
                corners.push_back(pt / pt.w);
            }
        }
    }

    return corners;
}

static glm::mat4 computeDirectionalLightSpaceMatrix(
    float fov,
    float aspect,
    float near, float far,
    const glm::vec3 &lightDir,
    const glm::mat4 &cameraView) {

    auto projection = glm::perspective(fov, aspect, near, far);

    glm::vec3 center(0.0f);
    auto corners = computeFrustumCornersWorldSpace(projection, cameraView);
    for (auto &v : corners) {
        center += glm::vec3(v);
    }
    center /= corners.size();

    glm::vec3 up = std::abs(lightDir.z) < 0.98f ? glm::vec3(0.0f, 0.0f, 1.0f) : glm::vec3(0.0f, 1.0f, 0.0f);
    auto lightView = glm::lookAt(center - lightDir, center, up);

    float minX = std::numeric_limits<float>::max();
    float maxX = std::numeric_limits<float>::lowest();
    float minY = std::numeric_limits<float>::max();
    float maxY = std::numeric_limits<float>::lowest();
    float minZ = std::numeric_limits<float>::max();
    float maxZ = std::numeric_limits<float>::lowest();
    for (auto &v : corners) {
        auto trf = lightView * v;
        minX = std::min(minX, trf.x);
        maxX = std::max(maxX, trf.x);
        minY = std::min(minY, trf.y);
        maxY = std::max(maxY, trf.y);
        minZ = std::min(minZ, trf.z);
        maxZ = std::max(maxZ, trf.z);
    }
    float zMult = 10.0f;
    if (minZ < 0.0f) {
        minZ *= zMult;
    } else {
        minZ /= zMult;
    }
    if (maxZ < 0.0f) {
        maxZ /= zMult;
    } else {
        maxZ *= zMult;
    }

    auto lightProjection = glm::ortho(minX, maxX, minY, maxY, minZ, maxZ);
    return lightProjection * lightView;
}

static glm::mat4 getPointLightView(const glm::vec3 &lightPos, CubeMapFace face) {
    switch (face) {
    case CubeMapFace::PositiveX:
        return glm::lookAt(lightPos, lightPos + glm::vec3(1.0, 0.0, 0.0), glm::vec3(0.0, -1.0, 0.0));
    case CubeMapFace::NegativeX:
        return glm::lookAt(lightPos, lightPos + glm::vec3(-1.0, 0.0, 0.0), glm::vec3(0.0, -1.0, 0.0));
    case CubeMapFace::PositiveY:
        return glm::lookAt(lightPos, lightPos + glm::vec3(0.0, 1.0, 0.0), glm::vec3(0.0, 0.0, 1.0));
    case CubeMapFace::NegativeY:
        return glm::lookAt(lightPos, lightPos + glm::vec3(0.0, -1.0, 0.0), glm::vec3(0.0, 0.0, -1.0));
    case CubeMapFace::PositiveZ:
        return glm::lookAt(lightPos, lightPos + glm::vec3(0.0, 0.0, 1.0), glm::vec3(0.0, -1.0, 0.0));
    case CubeMapFace::NegativeZ:
        return glm::lookAt(lightPos, lightPos + glm::vec3(0.0, 0.0, -1.0), glm::vec3(0.0, -1.0, 0.0));
    default:
        throw std::invalid_argument("Invalid cube map face: " + std::to_string(static_cast<int>(face)));
    }
}

void SceneGraph::computeLightSpaceMatrices() {
    if (isShadowLightDirectional()) {
        auto camera = std::static_pointer_cast<PerspectiveCamera>(this->camera()->get().camera());
        auto lightDir = glm::normalize(camera->position() - shadowLightPosition());
        float fovy = camera->fovy();
        float aspect = camera->aspect();
        float cameraNear = camera->zNear();
        float cameraFar = camera->zFar();
        for (int i = 0; i < kNumShadowCascades; ++i) {
            float far = cameraFar * g_shadowCascadeDivisors[i];
            float near = cameraNear;
            if (i > 0) {
                near = cameraFar * g_shadowCascadeDivisors[i - 1];
            }
            _shadowLightSpace[i] = computeDirectionalLightSpaceMatrix(fovy, aspect, near, far, lightDir, camera->view());
            _shadowCascadeFarPlanes[i] = far;
        }
    } else {
        glm::mat4 projection(glm::perspective(kPointLightShadowsFOV, 1.0f, kPointLightShadowsNearPlane, kPointLightShadowsFarPlane));
        for (int i = 0; i < kNumCubeFaces; ++i) {
            glm::mat4 lightView(getPointLightView(shadowLightPosition(), static_cast<CubeMapFace>(i)));
            _shadowLightSpace[i] = projection * lightView;
        }
    }
}

std::vector<LightSceneNode *> SceneGraph::computeClosestLights(int count, const std::function<bool(const LightSceneNode &, float)> &pred) const {
    // Compute distance from each light to the camera
    std::vector<std::pair<LightSceneNode *, float>> distances;
    for (auto &light : _lights) {
        float distance2 = light->getSquareDistanceTo(*_activeCamera);
        if (!pred(*light, distance2)) {
            continue;
        }
        distances.push_back(std::make_pair(light, distance2));
    }

    // Sort lights by distance to the camera. Directional lights are prioritizied
    sort(distances.begin(), distances.end(), [](auto &a, auto &b) {
        auto aLight = a.first;
        auto bLight = b.first;
        if (aLight->isDirectional() && !bLight->isDirectional()) {
            return true;
        }
        if (!aLight->isDirectional() && bLight->isDirectional()) {
            return false;
        }
        const bool aSynthetic = aLight->modelNode().light() && aLight->modelNode().light()->priority >= 100;
        const bool bSynthetic = bLight->modelNode().light() && bLight->modelNode().light()->priority >= 100;
        if (aSynthetic != bSynthetic) {
            return !aSynthetic;
        }
        float aDistance = a.second;
        float bDistance = b.second;
        return aDistance < bDistance;
    });

    // Keep up to maximum number of lights
    if (distances.size() > count) {
        distances.erase(distances.begin() + count, distances.end());
    }

    std::vector<LightSceneNode *> lights;
    for (auto &light : distances) {
        lights.push_back(light.first);
    }
    return lights;
}

bool SceneGraph::testElevation(const glm::vec3 &position, Collision &outCollision) const {
    static glm::vec3 down(0.0f, 0.0f, -1.0f);

    bool walkable = false;
    float minDistance = std::numeric_limits<float>::max();
    glm::vec3 origin {position.x, position.y, position.z + 0.1f};
    for (auto &root : _walkmeshRoots) {
        if (!root->isEnabled()) {
            continue;
        }
        if (!root->walkmesh().isAreaWalkmesh()) {
            float distance2 = root->getSquareDistanceTo2D(position);
            if (distance2 > kMaxCollisionDistanceWalk2) {
                continue;
            }
        }
        auto objSpaceOrigin = glm::vec3(root->absoluteTransformInverse() * glm::vec4(origin, 1.0f));
        auto raycast = root->walkmesh().raycast(_walkcheckSurfaces, objSpaceOrigin, down, 2.0f * kElevationTestZ, /*ignoreBackface=*/true);
        if (raycast.fail || raycast.distance >= minDistance) {
            continue;
        }
        uint32_t material = root->walkmesh().materials[raycast.face];
        glm::vec3 normal = root->walkmesh().normals[raycast.face];
        walkable = _walkableSurfaces.count(material) > 0;
        if (walkable) {
            outCollision.user = root->user();
            outCollision.intersection = origin + raycast.distance * down;
            outCollision.normal = root->absoluteTransform() * glm::vec4 {normal, 0.0f};
            outCollision.material = material;
        }
        minDistance = raycast.distance;
    }

    return walkable;
}

std::vector<float> SceneGraph::walkableElevationsAt(const glm::vec2 &point) const {
    if (_walkableSurfaces.empty()) {
        return {};
    }
    static const glm::vec3 down(0.0f, 0.0f, -1.0f);
    std::vector<float> elevations;
    for (auto &root : _walkmeshRoots) {
        if (!root->isEnabled()) {
            continue;
        }
        if (!root->walkmesh().isAreaWalkmesh()) {
            float distance2 = root->getSquareDistanceTo2D(glm::vec3(point.x, point.y, 0.0f));
            if (distance2 > kMaxCollisionDistanceWalk2) {
                continue;
            }
        }
        const glm::mat4 &inv = root->absoluteTransformInverse();
        const glm::mat4 &fwd = root->absoluteTransform();
        auto objSpaceDir = glm::vec3(inv * glm::vec4(down, 0.0f));
        float worldZ = 1000.0f;
        for (int step = 0; step < 16 && worldZ > -1000.0f; ++step) {
            auto objSpaceOrigin = glm::vec3(inv * glm::vec4(point.x, point.y, worldZ, 1.0f));
            auto raycast = root->walkmesh().raycast(_walkableSurfaces, objSpaceOrigin, objSpaceDir, worldZ + 1000.0f, /*ignoreBackface=*/true);
            if (raycast.fail) {
                break;
            }
            float hitZ = glm::vec3(fwd * glm::vec4(objSpaceOrigin + raycast.distance * objSpaceDir, 1.0f)).z;
            elevations.push_back(hitZ);
            worldZ = hitZ - 0.05f;
        }
    }
    if (elevations.empty()) {
        return elevations;
    }
    std::sort(elevations.begin(), elevations.end());
    std::vector<float> deduped;
    deduped.reserve(elevations.size());
    for (float z : elevations) {
        if (deduped.empty() || std::abs(z - deduped.back()) > 0.25f) {
            deduped.push_back(z);
        }
    }
    return deduped;
}

bool SceneGraph::testStaticGeometrySegment(
    const glm::vec3 &origin,
    const glm::vec3 &dest,
    Collision &outCollision) const {
    const glm::vec3 delta = dest - origin;
    const float segLen = glm::length(delta);
    if (segLen < 1e-4f || !std::isfinite(segLen) ||
        !std::isfinite(origin.x) || !std::isfinite(origin.y) || !std::isfinite(origin.z) ||
        !std::isfinite(dest.x) || !std::isfinite(dest.y) || !std::isfinite(dest.z)) {
        return false;
    }
    const glm::vec3 dir = delta / segLen;
    AABB segAabb;
    segAabb.expand(origin - glm::vec3(0.05f));
    segAabb.expand(origin + glm::vec3(0.05f));
    segAabb.expand(dest - glm::vec3(0.05f));
    segAabb.expand(dest + glm::vec3(0.05f));

    bool hitAny = false;
    float bestFrac = 1.0001f;
    glm::vec3 bestHit(0.0f);
    glm::vec3 bestNormal(0.0f, 0.0f, 1.0f);
    IUser *bestUser = nullptr;

    std::function<void(const SceneNode &, const ModelSceneNode &, IUser *)> walk =
        [&](const SceneNode &node, const ModelSceneNode &rootModel, IUser *rootUser) {
            if (!node.isEnabled()) {
                return;
            }
            if (&node != &rootModel && node.type() == SceneNodeType::Model) {
                const auto &sub = static_cast<const ModelSceneNode &>(node);
                if (sub.usage() != ModelUsage::Room &&
                    sub.usage() != ModelUsage::Placeable &&
                    sub.usage() != ModelUsage::Door) {
                    return;
                }
            }
            if (node.type() == SceneNodeType::Mesh) {
                const auto &meshNode = static_cast<const MeshSceneNode &>(node);
                const auto &mn = meshNode.modelNode();
                auto triMesh = mn.mesh();
                if (triMesh && triMesh->mesh && !triMesh->mesh->faces().empty() &&
                    meshNode.shouldRender() && !meshNode.isSkybox() && !meshNode.isTransparent() &&
                    !meshNode.isGlowMesh() && !mn.isSaberMesh() && !mn.isAABBMesh()) {
                    const AABB &localAabb = triMesh->mesh->aabb();
                    if (localAabb.isDegenerate() || (localAabb * meshNode.absoluteTransform()).intersect(segAabb)) {
                        const glm::mat4 &inv = meshNode.absoluteTransformInverse();
                        const glm::mat4 &fwd = meshNode.absoluteTransform();
                        const glm::mat3 normalMat = glm::transpose(glm::mat3(inv));
                        const glm::vec3 localA = glm::vec3(inv * glm::vec4(origin, 1.0f));
                        const glm::vec3 localB = glm::vec3(inv * glm::vec4(dest, 1.0f));
                        const glm::vec3 localDelta = localB - localA;
                        const float localLen = glm::length(localDelta);
                        if (localLen >= 1e-5f) {
                            const glm::vec3 localDir = localDelta / localLen;
                            const auto &verts = triMesh->mesh->vertices();
                            const size_t numVerts = verts.size();
                            for (const auto &face : triMesh->mesh->faces()) {
                                if (face.vertices[0] >= numVerts ||
                                    face.vertices[1] >= numVerts ||
                                    face.vertices[2] >= numVerts) {
                                    continue;
                                }
                                const glm::vec3 &v0 = verts[face.vertices[0]].position;
                                const glm::vec3 &v1 = verts[face.vertices[1]].position;
                                const glm::vec3 &v2 = verts[face.vertices[2]].position;
                                const glm::vec3 e1 = v1 - v0;
                                const glm::vec3 e2 = v2 - v0;
                                const glm::vec3 pvec = glm::cross(localDir, e2);
                                const float det = glm::dot(e1, pvec);
                                if (std::abs(det) < 1e-7f) {
                                    continue;
                                }
                                const float invDet = 1.0f / det;
                                const glm::vec3 tvec = localA - v0;
                                const float u = glm::dot(tvec, pvec) * invDet;
                                if (u < 0.0f || u > 1.0f) {
                                    continue;
                                }
                                const glm::vec3 qvec = glm::cross(tvec, e1);
                                const float v = glm::dot(localDir, qvec) * invDet;
                                if (v < 0.0f || (u + v) > 1.0f) {
                                    continue;
                                }
                                const float distLocal = glm::dot(e2, qvec) * invDet;
                                if (distLocal < 0.0f || distLocal > localLen) {
                                    continue;
                                }
                                const float frac = distLocal / localLen;
                                if (frac >= bestFrac) {
                                    continue;
                                }
                                const glm::vec3 triNormal = glm::cross(e1, e2);
                                glm::vec3 worldNormal = normalMat * triNormal;
                                const float wnLen = glm::length(worldNormal);
                                if (wnLen < 1e-6f) {
                                    continue;
                                }
                                worldNormal /= wnLen;
                                if (glm::dot(worldNormal, -dir) < 0.0f) {
                                    worldNormal = -worldNormal;
                                }
                                const glm::vec3 localHit = localA + localDir * distLocal;
                                bestHit = glm::vec3(fwd * glm::vec4(localHit, 1.0f));
                                bestNormal = worldNormal;
                                bestUser = rootUser;
                                bestFrac = frac;
                                hitAny = true;
                            }
                        }
                    }
                }
            }
            for (const auto *child : node.children()) {
                if (child) {
                    walk(*child, rootModel, rootUser);
                }
            }
        };

    for (const auto &root : _modelRoots) {
        if (!root || !root->isEnabled()) {
            continue;
        }
        const ModelUsage u = root->usage();
        if (u != ModelUsage::Room && u != ModelUsage::Placeable && u != ModelUsage::Door) {
            continue;
        }
        if (!root->aabb().isDegenerate() && !(root->aabb() * root->absoluteTransform()).intersect(segAabb)) {
            continue;
        }
        walk(*root, *root, root->user());
    }

    if (!hitAny) {
        return false;
    }
    outCollision.user = bestUser;
    outCollision.intersection = bestHit;
    outCollision.normal = bestNormal;
    outCollision.material = 0;
    return true;
}

bool SceneGraph::testLineOfSight(const glm::vec3 &origin, const glm::vec3 &dest, Collision &outCollision) const {
    auto originToDest = dest - origin;
    auto dir = glm::normalize(originToDest);
    float maxDistance = glm::length(originToDest);
    float minDistance = std::numeric_limits<float>::max();

    for (auto &root : _walkmeshRoots) {
        if (!root->isEnabled()) {
            continue;
        }
        glm::vec3 originLocal;
        glm::vec3 dirLocal;
        if (root->walkmesh().isAreaWalkmesh()) {
            if (!root->walkmesh().contains(origin) &&
                !root->walkmesh().contains(dest)) {
                continue;
            }
            originLocal = origin;
            dirLocal = dir;
        } else {
            if (root->getSquareDistanceTo(origin) > kMaxCollisionDistanceLineOfSight2) {
                continue;
            }
            originLocal = root->absoluteTransformInverse() * glm::vec4 {origin, 1.0f};
            dirLocal = root->absoluteTransformInverse() * glm::vec4 {dir, 0.0f};
        }
        auto raycast = root->walkmesh().raycast(_lineOfSightSurfaces, originLocal, dirLocal, maxDistance, /*ignoreBackface=*/false);
        if (raycast.fail || raycast.distance > minDistance) {
            continue;
        }
        uint32_t material = root->walkmesh().materials[raycast.face];
        glm::vec3 normal = root->walkmesh().normals[raycast.face];
        outCollision.user = root->user();
        outCollision.intersection = origin + raycast.distance * dir;
        outCollision.normal = root->absoluteTransform() * glm::vec4(normal, 0.0f);
        outCollision.material = material;
        minDistance = raycast.distance;
    }

    return minDistance != std::numeric_limits<float>::max();
}

bool SceneGraph::testWalk(const glm::vec3 &origin, const glm::vec3 &dest, const IUser *excludeUser, Collision &outCollision) const {
    glm::vec3 originToDest(dest - origin);
    glm::vec3 dir(glm::normalize(originToDest));
    float maxDistance = glm::length(originToDest);
    float minDistance = std::numeric_limits<float>::max();

    for (auto &root : _walkmeshRoots) {
        if (!root->isEnabled() || root->user() == excludeUser) {
            continue;
        }
        if (!root->walkmesh().isAreaWalkmesh()) {
            if (_walkObstacleFilter && !_walkObstacleFilter(excludeUser, root->user())) {
                continue;
            }
            float distance2 = root->getSquareDistanceTo(origin);
            if (distance2 > kMaxCollisionDistanceWalk2) {
                continue;
            }
        }
        glm::vec3 objSpaceOrigin(root->absoluteTransformInverse() * glm::vec4(origin, 1.0f));
        glm::vec3 objSpaceDir(root->absoluteTransformInverse() * glm::vec4(dir, 0.0f));
        auto raycast = root->walkmesh().raycast(_walkcheckSurfaces, objSpaceOrigin, objSpaceDir, kMaxCollisionDistanceWalk, /*ignoreBackface=*/false);
        if (raycast.fail || raycast.distance > maxDistance || raycast.distance > minDistance) {
            continue;
        }
        uint32_t material = root->walkmesh().materials[raycast.face];
        glm::vec3 normal = root->walkmesh().normals[raycast.face];
        outCollision.user = root->user();
        outCollision.intersection = origin + raycast.distance * dir;
        outCollision.normal = root->absoluteTransform() * glm::vec4(normal, 0.0f);
        outCollision.material = material;
        minDistance = raycast.distance;
    }

    return minDistance != std::numeric_limits<float>::max();
}

ModelSceneNode *SceneGraph::pickModelAt(int x, int y, IUser *except, float maxDistance) const {
    if (!_activeCamera) {
        return nullptr;
    }
    float range = maxDistance > 0.0f ? maxDistance : kMaxCollisionDistanceLineOfSight;

    auto camera = _activeCamera->camera();
    glm::vec4 viewport(0.0f, 0.0f, _graphicsOpt.width, _graphicsOpt.height);
    glm::vec3 start(glm::unProject(glm::vec3(x, _graphicsOpt.height - y, 0.0f), camera->view(), camera->projection(), viewport));
    glm::vec3 end(glm::unProject(glm::vec3(x, _graphicsOpt.height - y, 1.0f), camera->view(), camera->projection(), viewport));
    glm::vec3 dir(glm::normalize(end - start));

    std::vector<std::pair<ModelSceneNode *, float>> distances;
    for (auto &model : _modelRoots) {
        if (!model->isPickable() || (except == model->user())) {
            continue;
        }
        if (model->getSquareDistanceTo(start) > range * range) {
            continue;
        }
        auto objSpaceStart = model->absoluteTransformInverse() * glm::vec4(start, 1.0f);
        auto objSpaceInvDir = 1.0f / (model->absoluteTransformInverse() * glm::vec4(dir, 0.0f));
        float distance;
        if (model->aabb().raycast(objSpaceStart, objSpaceInvDir, range, distance) && distance > 0.0f) {
            Collision collision;
            if (testLineOfSight(start, start + distance * dir, collision) && collision.user != model->user()) {
                continue;
            }
            distances.push_back(std::make_pair(model.get(), distance));
        }
    }
    if (distances.empty()) {
        return nullptr;
    }
    sort(distances.begin(), distances.end(), [](auto &left, auto &right) { return left.second < right.second; });

    return distances[0].first;
}

std::optional<std::reference_wrapper<ModelSceneNode>> SceneGraph::pickModelRay(const glm::vec3 &origin, const glm::vec3 &dir) const {
    ModelSceneNode *model {nullptr};
    float minDistance = std::numeric_limits<float>::max();
    for (auto &root : _modelRoots) {
        if (!root->isEnabled() || root->isCulled() || !root->isPickable()) {
            continue;
        }
        auto aabbWorld = root->aabb() * root->absoluteTransform();
        float distance;
        if (aabbWorld.raycast(origin, 1.0f / dir, std::numeric_limits<float>::max(), distance) &&
            distance < minDistance) {
            model = root.get();
            minDistance = distance;
        }
    }
    if (!model) {
        return std::nullopt;
    }
    return *model;
}

std::shared_ptr<CameraSceneNode> SceneGraph::newCamera() {
    auto node = newSceneNode<CameraSceneNode>();
    return std::move(node);
}

std::shared_ptr<DummySceneNode> SceneGraph::newDummy(ModelNode &modelNode) {
    auto node = newSceneNode<DummySceneNode, ModelNode &>(modelNode);
    return std::move(node);
}

std::shared_ptr<ModelSceneNode> SceneGraph::newModel(Model &model, ModelUsage usage) {
    auto node = newSceneNode<ModelSceneNode, Model &, ModelUsage>(model, usage);
    node->init();
    return std::move(node);
}

std::shared_ptr<WalkmeshSceneNode> SceneGraph::newWalkmesh(Walkmesh &walkmesh) {
    auto node = newSceneNode<WalkmeshSceneNode, Walkmesh &>(walkmesh);
    node->init();
    return std::move(node);
}

std::shared_ptr<SoundSceneNode> SceneGraph::newSound() {
    auto node = newSceneNode<SoundSceneNode>();
    return std::move(node);
}

std::shared_ptr<MeshSceneNode> SceneGraph::newMesh(ModelSceneNode &model, ModelNode &modelNode) {
    auto node = newSceneNode<MeshSceneNode, ModelSceneNode &, ModelNode &>(model, modelNode);
    node->init();
    return std::move(node);
}

std::shared_ptr<LightSceneNode> SceneGraph::newLight(ModelSceneNode &model, ModelNode &modelNode) {
    auto node = newSceneNode<LightSceneNode, ModelSceneNode &, ModelNode &>(model, modelNode);
    node->init();
    return std::move(node);
}

std::shared_ptr<TriggerSceneNode> SceneGraph::newTrigger(std::vector<glm::vec3> geometry) {
    auto node = newSceneNode<TriggerSceneNode, std::vector<glm::vec3>>(std::move(geometry));
    node->init();
    return std::move(node);
}

std::shared_ptr<EmitterSceneNode> SceneGraph::newEmitter(ModelNode &modelNode) {
    auto node = newSceneNode<EmitterSceneNode, ModelNode &>(modelNode);
    node->init();
    return std::move(node);
}

std::shared_ptr<ParticleSceneNode> SceneGraph::newParticle(EmitterSceneNode &emitter) {
    auto node = newSceneNode<ParticleSceneNode, EmitterSceneNode &>(emitter);
    return std::move(node);
}

std::shared_ptr<GrassSceneNode> SceneGraph::newGrass(GrassProperties properties, ModelNode &aabbNode) {
    auto node = newSceneNode<GrassSceneNode, GrassProperties, ModelNode &>(properties, aabbNode);
    node->init();
    return std::move(node);
}

std::shared_ptr<GrassClusterSceneNode> SceneGraph::newGrassCluster(GrassSceneNode &grass) {
    auto node = newSceneNode<GrassClusterSceneNode>();
    return std::move(node);
}

bool SceneGraph::emissiveFittingsEnabled() const {
    return _graphicsOpt.emissiveFittings;
}

} // namespace scene

} // namespace reone
