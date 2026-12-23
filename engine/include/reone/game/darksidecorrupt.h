/* Copyright (c) 2026 The reone project contributors */

#pragma once

#include <cstdint>
#include <memory>
#include <string>
#include <vector>

#include "reone/game/species.h"

namespace reone {

namespace graphics {
class Texture;
}

namespace game {

enum class CorruptionRegion : uint8_t {
    Skin = 0,
    Eyelid = 1,
    Eyeball = 2,
    Portrait = 3,
};

/**
 * Pure CPU RGBA8 translator applying species skin/fur palette shifting and
 * KotOR-style Dark Side corruption (pallor/matted fur, capillary veins,
 * bruised eyelids, and Sith yellow-amber or Chiss crimson iris glowing).
 */
void transformSpeciesAndDarkSideRgba(
    std::vector<uint8_t> &rgba,
    int width,
    int height,
    const SpeciesSpec &spec,
    uint8_t skinVariant,
    uint8_t accentVariant,
    int darkSideStage,
    CorruptionRegion region,
    bool baseAlreadyDarkAuthored,
    int lightSideStage = 0);

/**
 * Decodes `source` (DXT1/DXT5/RGB8/RGBA8/BGR8/BGRA8) to RGBA8, runs
 * `transformSpeciesAndDarkSideRgba`, and uploads a new GPU texture named
 * `syntheticName` (owned by the caller's Creature so GL lifetimes stay scoped).
 */
std::shared_ptr<graphics::Texture> synthesizeSpeciesTexture(
    const graphics::Texture &source,
    const std::string &syntheticName,
    const SpeciesSpec &spec,
    uint8_t skinVariant,
    uint8_t accentVariant,
    int darkSideStage,
    CorruptionRegion region,
    bool baseAlreadyDarkAuthored,
    int lightSideStage = 0);

enum class SpeciesPortraitMode : uint8_t {
    NativePcHuman = 0,
    NativeCompanion = 1,
    ModelRendered = 2,
};

struct SpeciesPortraitResolution {
    SpeciesPortraitMode mode {SpeciesPortraitMode::NativePcHuman};
    std::vector<std::string> nativeCandidates;
    bool tintNative {true};
};

/**
 * Resolves how a playable species should obtain its small 2D portrait icon:
 *  - NativePcHuman: retail PC po_pfh* / po_pmh* portrait (+ palette shift)
 *  - NativeCompanion: retail K1/K2 companion portrait (e.g. Bao-Dur, Juhani,
 *    Visas, Handmaiden, Zaalbar/Hanharr), falling back to ModelRendered if
 *    absent in K1-only installs
 *  - ModelRendered: live offscreen 3D studio portrait capture of the species
 */
SpeciesPortraitResolution resolveSpeciesPortraitPolicy(
    const SpeciesSpec &spec,
    bool female,
    uint8_t skinVariant,
    int darkSideStage);

/**
 * Downsamples an offscreen studio portrait capture (`srcRgba`, bottom-to-top GL
 * orientation) onto KotOR's cool-slate radial portrait backdrop and returns
 * tightly packed `outSize * outSize * 3` RGB8 bytes.
 */
std::vector<uint8_t> compositePortraitPixelsRgb8(
    const std::vector<float> &srcRgba,
    int srcW,
    int srcH,
    int outSize = 128);

/**
 * Decodes a rendered GPU `Texture` (`RGBA8`/`BGRA8`/`RGBA16F`/`RGBA32F`/`RGB*`),
 * composites onto the portrait studio backdrop via `compositePortraitPixelsRgb8`,
 * and creates an opaque `RGB8` `Texture` (`Linear`, `ClampToEdge`).
 */
std::shared_ptr<graphics::Texture> compositeRenderedPortraitToTexture(
    const std::string &syntheticName,
    const graphics::Texture &rendered,
    int outSize = 128);

} // namespace game

} // namespace reone
