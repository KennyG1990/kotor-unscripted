/* Copyright (c) 2026 The reone project contributors */

#pragma once

#include <cstdint>
#include <string>
#include <string_view>
#include <vector>

#include <glm/vec3.hpp>

namespace reone {

namespace game {

enum class SpeciesTier : uint8_t {
    Tier1FullArmor = 1,
    Tier2FixedAttire = 2,
    Tier3CreatureModel = 3,
};

enum class DarkSideMode : uint8_t {
    AuthoredBaseTint = 0,
    ProceduralSkin = 1,
    FurredDarkPelt = 2,
    MaskedWeathering = 3,
};

struct SpeciesPalette {
    std::string id;
    std::string label;
    float targetHueDeg {0.0f};
    float hueBlend {0.0f};
    float satScale {1.0f};
    float valScale {1.0f};
    glm::vec3 eyeTint {0.90f, 0.72f, 0.10f};
    glm::vec3 veinColor {0.16f, 0.13f, 0.20f};
    bool forceNeutralEyeTint {false};
};

struct SpeciesSpec {
    std::string id;
    std::string displayName;
    SpeciesTier tier {SpeciesTier::Tier1FullArmor};
    DarkSideMode darkSideMode {DarkSideMode::ProceduralSkin};
    bool supportsFemale {true};
    int k1k2MaleBodyApp {137};
    int k1k2FemaleBodyApp {92};
    std::string fixedMaleBodyModel;
    std::string fixedFemaleBodyModel;
    std::string fixedMaleBodyTex;
    std::string fixedFemaleBodyTex;
    std::string defaultMaleHead;
    std::string defaultFemaleHead;
    bool authoredDarkBase {false};
    std::vector<SpeciesPalette> palettes;
    std::string notes;
    bool nonForceOnly {false};
};

struct SpeciesLook {
    std::string speciesId;
    std::string headResRef;
    uint8_t skinVariant {0};
    uint8_t accentVariant {0};

    bool empty() const { return speciesId.empty(); }
    bool operator==(const SpeciesLook &o) const {
        return speciesId == o.speciesId && headResRef == o.headResRef &&
               skinVariant == o.skinVariant && accentVariant == o.accentVariant;
    }
    bool operator!=(const SpeciesLook &o) const { return !(*this == o); }
};

/** Canonical Tier 1 (full armor), Tier 2 (full-anim fixed-attire) and Tier 3 (creature-anim) playable species. */
const std::vector<SpeciesSpec> &allPlayableSpecies();

/** Case-insensitive lookup by species id (e.g. "twilek", "chiss", "wookiee"). */
const SpeciesSpec *findPlayableSpecies(std::string_view id);

/** KotOR GoodEvil (0=Dark .. 100=Light) -> Dark Side corruption stage (0..4). */
int darkSideStageFromGoodEvil(int goodEvil);

/** KotOR GoodEvil (0=Dark .. 100=Light) -> Light Side benevolence visual stage (0..5). */
int lightSideStageFromGoodEvil(int goodEvil);

/** Candidate K1/K2 authored Dark Side head textures ordered best-first for stage (1..4). */
std::vector<std::string> resolveAuthoredHeadDarkCandidates(const std::string &headModelLower, int stage);

/** Primary authored Dark Side head texture resref for headModelLower at stage (empty when none). */
std::string resolveAuthoredHeadDarkTexture(const std::string &headModelLower, int stage);

} // namespace game

} // namespace reone
