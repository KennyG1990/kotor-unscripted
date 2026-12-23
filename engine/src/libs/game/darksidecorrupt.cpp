/* Copyright (c) 2026 The reone project contributors */

#include "reone/game/darksidecorrupt.h"

#include <algorithm>
#include <array>
#include <cctype>
#include <cmath>
#include <cstring>
#include <queue>

#include "reone/graphics/texture.h"
#include "reone/graphics/textureutil.h"
#include "reone/graphics/types.h"

namespace reone {

namespace game {

namespace {

float clamp01(float v) {
    return std::max(0.0f, std::min(1.0f, v));
}

float mixf(float a, float b, float t) {
    return a + (b - a) * clamp01(t);
}

glm::vec3 mix3(const glm::vec3 &a, const glm::vec3 &b, float t) {
    float k = clamp01(t);
    return a * (1.0f - k) + b * k;
}

float smoothstepf(float edge0, float edge1, float x) {
    float t = clamp01((x - edge0) / std::max(edge1 - edge0, 1e-5f));
    return t * t * (3.0f - 2.0f * t);
}

void rgbToHsv(const glm::vec3 &c, float &hDeg, float &s, float &v) {
    float mx = std::max({c.r, c.g, c.b});
    float mn = std::min({c.r, c.g, c.b});
    float d = mx - mn;
    v = mx;
    s = (mx > 1e-5f) ? (d / mx) : 0.0f;
    if (d <= 1e-5f) {
        hDeg = 0.0f;
        return;
    }
    if (mx == c.r) {
        hDeg = 60.0f * std::fmod(((c.g - c.b) / d) + 6.0f, 6.0f);
    } else if (mx == c.g) {
        hDeg = 60.0f * (((c.b - c.r) / d) + 2.0f);
    } else {
        hDeg = 60.0f * (((c.r - c.g) / d) + 4.0f);
    }
}

glm::vec3 hsvToRgb(float hDeg, float s, float v) {
    float h = std::fmod(hDeg, 360.0f);
    if (h < 0.0f) {
        h += 360.0f;
    }
    float c = clamp01(s) * clamp01(v);
    float x = c * (1.0f - std::fabs(std::fmod(h / 60.0f, 2.0f) - 1.0f));
    float m = clamp01(v) - c;
    glm::vec3 r(0.0f);
    if (h < 60.0f) r = {c, x, 0.0f};
    else if (h < 120.0f) r = {x, c, 0.0f};
    else if (h < 180.0f) r = {0.0f, c, x};
    else if (h < 240.0f) r = {0.0f, x, c};
    else if (h < 300.0f) r = {x, 0.0f, c};
    else r = {c, 0.0f, x};
    return r + glm::vec3(m);
}

float lumaOf(const glm::vec3 &c) {
    return 0.299f * c.r + 0.587f * c.g + 0.114f * c.b;
}

glm::vec3 clipColor(glm::vec3 c) {
    float l = lumaOf(c);
    float mn = std::min({c.r, c.g, c.b});
    float mx = std::max({c.r, c.g, c.b});
    if (mn < 0.0f) {
        float denom = std::max(l - mn, 1e-5f);
        c = glm::vec3(l) + (c - glm::vec3(l)) * (l / denom);
    }
    if (mx > 1.0f) {
        float denom = std::max(mx - l, 1e-5f);
        c = glm::vec3(l) + (c - glm::vec3(l)) * ((1.0f - l) / denom);
    }
    return glm::vec3(clamp01(c.r), clamp01(c.g), clamp01(c.b));
}

glm::vec3 setLum(const glm::vec3 &c, float targetL) {
    float d = targetL - lumaOf(c);
    return clipColor(c + glm::vec3(d));
}

float organicMaskWeight(const SpeciesSpec &spec, float hDeg, float s, float v, float lum, bool baseAlreadyDarkAuthored) {
    // Smooth fade out for pitch black hair roots / deep shadow crevices without a hard lip/stubble cutoff
    float lumW = smoothstepf(0.06f, 0.16f, lum);
    if (lumW <= 0.001f) {
        return 0.0f;
    }
    // Protect teeth & bright near-achromatic ocular/metal specular highlights
    float teethW = 1.0f - smoothstepf(0.76f, 0.88f, lum) * (1.0f - smoothstepf(0.06f, 0.14f, s));
    if (spec.darkSideMode == DarkSideMode::FurredDarkPelt) {
        if (s < 0.11f && v > 0.62f) {
            return 0.0f;
        }
        return lumW * teethW;
    }
    if (spec.darkSideMode == DarkSideMode::MaskedWeathering) {
        return smoothstepf(0.10f, 0.22f, lum) * teethW;
    }
    // Twi'lek silver headband / metallic trinkets have very low saturation across medium/high luminance
    if (spec.id == "twilek" && lum > 0.24f) {
        return lumW * teethW * smoothstepf(0.10f, 0.20f, s);
    }
    // Devaronian horns & eyebrows are dark charcoal
    if (spec.id == "devaronian" && v < 0.24f) {
        return 0.0f;
    }
    // Miraluka Visas crimson trim/scarf vs warm facial skin
    if (spec.id == "miraluka" && (hDeg < 10.0f || hDeg > 335.0f) && v < 0.40f && s > 0.45f) {
        return 0.0f;
    }
    // Duros eyes are crimson-red texels inside N_Duros01's head mesh without separate eye submeshes
    if (spec.id == "duros" && (hDeg <= 22.0f || hDeg >= 338.0f) && s > 0.44f && v > 0.22f) {
        return 0.0f;
    }
    // Selkath N_Selkath01 keeps warm tan bare skin (h < 75 or h > 320, lum >= 0.24) distinct from dark wetsuit and cool steel trim
    if (spec.id == "selkath") {
        if (lum < 0.24f || (hDeg >= 75.0f && hDeg <= 320.0f)) {
            return 0.0f;
        }
        return smoothstepf(0.24f, 0.34f, lum) * teethW * smoothstepf(0.10f, 0.20f, s);
    }
    if (spec.id == "zabrak") {
        // Bao-Dur's dark facial tattoos stay protected below v=0.14 while lit skin tints vividly
        if (v < 0.14f) {
            return 0.0f;
        }
        return smoothstepf(0.14f, 0.22f, v) * smoothstepf(0.02f, 0.06f, s) * teethW;
    }
    // BioWare/Obsidian Dark Side textures drain pale cheeks and hand-painted veins to low chroma (0.02..0.22);
    // give full mask weight across them so tinted Chiss/Mirialan Dark Side bases shift uniformly.
    float satW = baseAlreadyDarkAuthored ? 1.0f : smoothstepf(0.02f, 0.10f, s);
    return lumW * teethW * satW;
}

glm::vec3 recolorSkinPixel(
    const glm::vec3 &rgb,
    const SpeciesSpec &spec,
    const SpeciesPalette &pal,
    int stage,
    bool baseAlreadyDarkAuthored,
    float mask) {
    if (mask <= 0.005f) {
        return rgb;
    }
    if (pal.hueBlend <= 0.001f && std::fabs(pal.satScale - 1.0f) <= 0.001f && std::fabs(pal.valScale - 1.0f) <= 0.001f) {
        return rgb;
    }
    float lum = lumaOf(rgb);
    float hDeg = 0.0f, sat = 0.0f, val = 0.0f;
    rgbToHsv(rgb, hDeg, sat, val);
    float targetY = clamp01(lum * mixf(1.0f, pal.valScale, mask));

    float sOut = 0.0f;
    if (baseAlreadyDarkAuthored) {
        float sf = static_cast<float>(stage) / 4.0f;
        sOut = clamp01((sat * 0.90f + 0.18f * pal.hueBlend) * pal.satScale * (1.0f - 0.30f * sf));
    } else if (spec.id == "zabrak") {
        sOut = clamp01(mixf(sat * pal.satScale, std::min(0.82f, 0.52f * pal.satScale), pal.hueBlend * 0.85f));
    } else {
        sOut = clamp01(sat * pal.satScale);
    }

    // Rec.601 Photoshop Color-blend preserves the original sculpted facial shading luminance while
    // cleanly locking onto pal.targetHueDeg without passing through magenta between warm skin & blue.
    glm::vec3 targetRgb = setLum(hsvToRgb(pal.targetHueDeg, sOut, 1.0f), targetY);
    if (pal.hueBlend >= 0.65f) {
        float blend = clamp01(pal.hueBlend * 1.12f) * mask;
        return mix3(rgb, targetRgb, blend);
    }
    glm::vec3 origAdjusted = setLum(hsvToRgb(hDeg, sOut, 1.0f), targetY);
    glm::vec3 blended = mix3(origAdjusted, targetRgb, pal.hueBlend);
    return mix3(rgb, blended, mask);
}

const SpeciesPalette &pickPalette(const SpeciesSpec &spec, uint8_t skinVariant) {
    static const SpeciesPalette kDefault;
    if (spec.palettes.empty()) {
        return kDefault;
    }
    size_t idx = static_cast<size_t>(skinVariant) % spec.palettes.size();
    return spec.palettes[idx];
}

ByteBuffer decodeDxtRgba8(const ByteBuffer &blocks, int width, int height, bool dxt5) {
    ByteBuffer out(static_cast<size_t>(width) * height * 4, 0);
    int bw = (width + 3) / 4;
    int bh = (height + 3) / 4;
    size_t blockSize = dxt5 ? 16 : 8;
    auto rgb565 = [](uint16_t c, uint8_t *rgb) {
        rgb[0] = static_cast<uint8_t>(((c >> 11) & 31) * 255 / 31);
        rgb[1] = static_cast<uint8_t>(((c >> 5) & 63) * 255 / 63);
        rgb[2] = static_cast<uint8_t>((c & 31) * 255 / 31);
    };
    for (int by = 0; by < bh; ++by) {
        for (int bx = 0; bx < bw; ++bx) {
            size_t offset = (static_cast<size_t>(by) * bw + bx) * blockSize;
            if (offset + blockSize > blocks.size()) {
                return out;
            }
            const auto *b = reinterpret_cast<const uint8_t *>(blocks.data()) + offset;
            uint8_t alpha[8] {};
            uint64_t alphaBits = 0;
            if (dxt5) {
                alpha[0] = b[0];
                alpha[1] = b[1];
                for (int i = 0; i < 6; ++i) {
                    alphaBits |= static_cast<uint64_t>(b[2 + i]) << (8 * i);
                }
                if (alpha[0] > alpha[1]) {
                    for (int i = 1; i < 7; ++i) {
                        alpha[1 + i] = static_cast<uint8_t>(((7 - i) * alpha[0] + i * alpha[1]) / 7);
                    }
                } else {
                    for (int i = 1; i < 5; ++i) {
                        alpha[1 + i] = static_cast<uint8_t>(((5 - i) * alpha[0] + i * alpha[1]) / 5);
                    }
                    alpha[6] = 0;
                    alpha[7] = 255;
                }
                b += 8;
            }
            uint16_t c0 = static_cast<uint16_t>(b[0] | (b[1] << 8));
            uint16_t c1 = static_cast<uint16_t>(b[2] | (b[3] << 8));
            uint8_t col[4][4];
            rgb565(c0, col[0]);
            rgb565(c1, col[1]);
            col[0][3] = col[1][3] = col[2][3] = 255;
            col[3][3] = 255;
            bool fourColors = dxt5 || c0 > c1;
            for (int k = 0; k < 3; ++k) {
                if (fourColors) {
                    col[2][k] = static_cast<uint8_t>((2 * col[0][k] + col[1][k]) / 3);
                    col[3][k] = static_cast<uint8_t>((col[0][k] + 2 * col[1][k]) / 3);
                } else {
                    col[2][k] = static_cast<uint8_t>((col[0][k] + col[1][k]) / 2);
                    col[3][k] = 0;
                }
            }
            uint32_t bits = b[4] | (b[5] << 8) | (b[6] << 16) | (static_cast<uint32_t>(b[7]) << 24);
            for (int py = 0; py < 4; ++py) {
                for (int px = 0; px < 4; ++px) {
                    int x = bx * 4 + px;
                    int y = by * 4 + py;
                    if (x >= width || y >= height) {
                        continue;
                    }
                    int idx = (bits >> (2 * (py * 4 + px))) & 3;
                    uint8_t *o = reinterpret_cast<uint8_t *>(out.data()) + (static_cast<size_t>(y) * width + x) * 4;
                    o[0] = col[idx][0];
                    o[1] = col[idx][1];
                    o[2] = col[idx][2];
                    o[3] = dxt5 ? alpha[(alphaBits >> (3 * (py * 4 + px))) & 7] : col[idx][3];
                }
            }
        }
    }
    return out;
}

} // namespace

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
    int lightSideStage) {
    (void)accentVariant;
    if (width <= 0 || height <= 0 || rgba.size() < static_cast<size_t>(width) * height * 4) {
        return;
    }
    int stage = std::clamp(darkSideStage, 0, 4);
    int lightStage = (stage > 0) ? 0 : std::clamp(lightSideStage, 0, 5);
    float s = static_cast<float>(stage) / 4.0f;
    const SpeciesPalette &pal = pickPalette(spec, skinVariant);

    // Pure vanilla human on natural default skin with neutral alignment needs zero synthetic modification
    if (spec.id == "human" && skinVariant == 0 && lightStage == 0 && (stage == 0 || baseAlreadyDarkAuthored)) {
        return;
    }

    for (int y = 0; y < height; ++y) {
        float fy = (static_cast<float>(y) + 0.5f) / static_cast<float>(height);
        for (int x = 0; x < width; ++x) {
            float fx = (static_cast<float>(x) + 0.5f) / static_cast<float>(width);
            size_t idx = (static_cast<size_t>(y) * width + x) * 4;
            glm::vec3 rgb(
                static_cast<float>(rgba[idx + 0]) / 255.0f,
                static_cast<float>(rgba[idx + 1]) / 255.0f,
                static_cast<float>(rgba[idx + 2]) / 255.0f);

            if (region == CorruptionRegion::Eyeball) {
                float lum = lumaOf(rgb);
                float hDeg = 0.0f, sat = 0.0f, val = 0.0f;
                rgbToHsv(rgb, hDeg, sat, val);
                const bool isPupil = (lum < 0.022f) || (lum < 0.055f && sat < 0.28f);
                const bool isSclera = !pal.forceNeutralEyeTint &&
                                      ((lum >= 0.54f && sat < 0.40f) ||
                                       (lum >= 0.26f && sat < 0.38f));
                if (!isPupil) {
                    if (isSclera) {
                        if (stage > 0) {
                            rgb *= mix3(glm::vec3(1.0f), glm::vec3(0.76f, 0.72f, 0.74f), s);
                        } else if (lightStage >= 5) {
                            rgb = mix3(rgb, glm::vec3(0.98f, 0.99f, 1.0f), 0.16f);
                        }
                    } else if (lightStage >= 1 && stage == 0) {
                        // ALIGN-1 Light Side stages (1..5):
                        // 1: brighten; 2: vivid; 3..4: complementary color; 5: luminous faint glow.
                        if (pal.forceNeutralEyeTint) {
                            float shade = clamp01((lum - 0.03f) / 0.28f) * 0.48f + 0.54f;
                            rgb = mix3(rgb, pal.eyeTint * shade, 0.88f);
                            lum = lumaOf(rgb);
                            rgbToHsv(rgb, hDeg, sat, val);
                        }
                        if (lightStage == 1) {
                            glm::vec3 bright = hsvToRgb(hDeg, clamp01(sat * 1.18f + 0.08f), clamp01(val * 1.24f + 0.10f));
                            rgb = mix3(rgb, bright, 0.75f);
                        } else if (lightStage == 2) {
                            glm::vec3 vivid = hsvToRgb(hDeg, clamp01(sat * 1.35f + 0.16f), clamp01(val * 1.42f + 0.18f));
                            rgb = mix3(rgb, vivid, 0.88f);
                        } else {
                            const bool coolIris = (hDeg >= 165.0f && hDeg <= 270.0f);
                            glm::vec3 compBase = coolIris
                                                     ? glm::vec3(0.96f, 0.82f, 0.30f)  // serene warm gold
                                                     : glm::vec3(0.28f, 0.76f, 1.00f); // luminous cerulean-blue
                            float shade = clamp01((lum - 0.03f) / 0.28f) * 0.48f + 0.52f;
                            float blend = (lightStage == 3) ? 0.78f : (lightStage == 4) ? 0.88f : 0.94f;
                            if (lightStage >= 5) {
                                compBase = mix3(compBase, glm::vec3(1.0f, 0.99f, 0.94f), 0.28f);
                                shade = clamp01(shade * 1.18f + 0.12f);
                            }
                            rgb = mix3(rgb, compBase * shade, blend);
                        }
                    } else {
                        // Iris pixels: preserve shading while applying Chiss neutral red or Sith sulfur-amber/crimson glow
                        glm::vec3 targetIris = pal.eyeTint;
                        float eyeBlend = 0.0f;
                        if (stage >= 1) {
                            if (stage >= 4 && !pal.forceNeutralEyeTint && spec.id != "zabrak") {
                                targetIris = mix3(pal.eyeTint, glm::vec3(0.94f, 0.38f, 0.08f), 0.72f);
                            } else if (stage >= 4 && (pal.forceNeutralEyeTint || spec.id == "zabrak")) {
                                targetIris = glm::vec3(0.86f, 0.14f, 0.10f);
                            }
                            eyeBlend = (stage == 1) ? 0.30f : (stage == 2) ? 0.58f : (stage == 3) ? 0.84f : 0.96f;
                        } else if (pal.forceNeutralEyeTint) {
                            eyeBlend = 0.88f;
                        }
                        if (eyeBlend > 0.0f) {
                            float shade = clamp01((lum - 0.03f) / 0.28f) * 0.48f + 0.56f;
                            rgb = mix3(rgb, targetIris * shade, eyeBlend);
                        }
                    }
                }
            } else {
                float lum = lumaOf(rgb);
                float hDeg = 0.0f, sat = 0.0f, val = 0.0f;
                rgbToHsv(rgb, hDeg, sat, val);
                float mask = organicMaskWeight(spec, hDeg, sat, val, lum, baseAlreadyDarkAuthored);
                if (region == CorruptionRegion::Portrait) {
                    float dx = (fx - 0.5f) * 2.0f;
                    float dy = (fy - 0.48f) * 2.0f;
                    float vignette = 1.0f - smoothstepf(0.45f, 1.08f, std::sqrt(dx * dx + dy * dy));
                    mask *= vignette;
                }
                // Skin, Eyelid, and Portrait all share clean species recoloring with zero procedural veins;
                // Dark Side skin textures are used only when BioWare/Obsidian authored real D1..D artwork.
                rgb = recolorSkinPixel(rgb, spec, pal, stage, baseAlreadyDarkAuthored, mask);
                if (lightStage >= 1 && stage == 0 && spec.id == "human" && mask > 0.005f) {
                    // Humans receive subtle clean luminance radiance across light stages 1..5;
                    // aliens keep their natural skin tone unchanged (eyes-only per RACE-3).
                    float postLum = lumaOf(rgb);
                    float lift = (0.015f * static_cast<float>(lightStage)) * mask;
                    rgb = setLum(rgb, clamp01(postLum + lift));
                    if (lightStage >= 4) {
                        float warmMix = (lightStage == 5 ? 0.14f : 0.07f) * mask;
                        rgb = mix3(rgb, setLum(glm::vec3(0.99f, 0.94f, 0.86f), clamp01(lumaOf(rgb) + 0.015f)), warmMix);
                    }
                }
            }

            rgba[idx + 0] = static_cast<uint8_t>(std::lround(clamp01(rgb.r) * 255.0f));
            rgba[idx + 1] = static_cast<uint8_t>(std::lround(clamp01(rgb.g) * 255.0f));
            rgba[idx + 2] = static_cast<uint8_t>(std::lround(clamp01(rgb.b) * 255.0f));
        }
    }
}

std::shared_ptr<graphics::Texture> synthesizeSpeciesTexture(
    const graphics::Texture &source,
    const std::string &syntheticName,
    const SpeciesSpec &spec,
    uint8_t skinVariant,
    uint8_t accentVariant,
    int darkSideStage,
    CorruptionRegion region,
    bool baseAlreadyDarkAuthored,
    int lightSideStage) {
    int w = source.width();
    int h = source.height();
    if (!source.is2D() || w <= 0 || h <= 0 || source.layers().empty() || !source.layers()[0].pixels) {
        return nullptr;
    }

    const ByteBuffer &srcBytes = *source.layers()[0].pixels;
    graphics::PixelFormat fmt = source.pixelFormat();
    std::vector<uint8_t> rgba(static_cast<size_t>(w) * h * 4, 255);

    if (fmt == graphics::PixelFormat::DXT1 || fmt == graphics::PixelFormat::DXT5) {
        ByteBuffer decoded = decodeDxtRgba8(srcBytes, w, h, fmt == graphics::PixelFormat::DXT5);
        std::memcpy(rgba.data(), decoded.data(), std::min(rgba.size(), decoded.size()));
    } else if (fmt == graphics::PixelFormat::RGBA8 || fmt == graphics::PixelFormat::BGRA8) {
        bool swapRb = (fmt == graphics::PixelFormat::BGRA8);
        size_t pxCount = static_cast<size_t>(w) * h;
        if (srcBytes.size() < pxCount * 4) {
            return nullptr;
        }
        const auto *p = reinterpret_cast<const uint8_t *>(srcBytes.data());
        for (size_t i = 0; i < pxCount; ++i) {
            rgba[i * 4 + 0] = swapRb ? p[i * 4 + 2] : p[i * 4 + 0];
            rgba[i * 4 + 1] = p[i * 4 + 1];
            rgba[i * 4 + 2] = swapRb ? p[i * 4 + 0] : p[i * 4 + 2];
            rgba[i * 4 + 3] = p[i * 4 + 3];
        }
    } else if (fmt == graphics::PixelFormat::RGB8 || fmt == graphics::PixelFormat::BGR8) {
        bool swapRb = (fmt == graphics::PixelFormat::BGR8);
        size_t pxCount = static_cast<size_t>(w) * h;
        if (srcBytes.size() < pxCount * 3) {
            return nullptr;
        }
        const auto *p = reinterpret_cast<const uint8_t *>(srcBytes.data());
        for (size_t i = 0; i < pxCount; ++i) {
            rgba[i * 4 + 0] = swapRb ? p[i * 3 + 2] : p[i * 3 + 0];
            rgba[i * 4 + 1] = p[i * 3 + 1];
            rgba[i * 4 + 2] = swapRb ? p[i * 3 + 0] : p[i * 3 + 2];
            rgba[i * 4 + 3] = 255;
        }
    } else {
        return nullptr;
    }

    transformSpeciesAndDarkSideRgba(
        rgba,
        w,
        h,
        spec,
        skinVariant,
        accentVariant,
        darkSideStage,
        region,
        baseAlreadyDarkAuthored,
        lightSideStage);

    graphics::Texture::Properties props;
    if (region == CorruptionRegion::Portrait) {
        props.minFilter = graphics::Texture::Filtering::Linear;
        props.magFilter = graphics::Texture::Filtering::Linear;
        props.wrap = graphics::Texture::Wrapping::ClampToEdge;
    } else {
        props.minFilter = graphics::Texture::Filtering::LinearMipmapLinear;
        props.magFilter = graphics::Texture::Filtering::Linear;
        props.wrap = graphics::Texture::Wrapping::Repeat;
    }

    const bool keepAlpha = graphics::hasAlphaChannel(fmt);
    auto outTex = std::make_shared<graphics::Texture>(syntheticName, source.type(), props);
    outTex->setFeatures(source.features());
    if (keepAlpha) {
        auto outBuf = std::make_shared<ByteBuffer>(rgba.begin(), rgba.end());
        outTex->setPixels(w, h, graphics::PixelFormat::RGBA8, graphics::Texture::Layer {std::move(outBuf)});
    } else {
        size_t pxCount = static_cast<size_t>(w) * h;
        auto outBuf = std::make_shared<ByteBuffer>(pxCount * 3);
        for (size_t i = 0; i < pxCount; ++i) {
            (*outBuf)[i * 3 + 0] = static_cast<char>(rgba[i * 4 + 0]);
            (*outBuf)[i * 3 + 1] = static_cast<char>(rgba[i * 4 + 1]);
            (*outBuf)[i * 3 + 2] = static_cast<char>(rgba[i * 4 + 2]);
        }
        outTex->setPixels(w, h, graphics::PixelFormat::RGB8, graphics::Texture::Layer {std::move(outBuf)});
    }
    if (source.nameGL() != 0) {
        outTex->init();
    }
    return outTex;
}

SpeciesPortraitResolution resolveSpeciesPortraitPolicy(
    const SpeciesSpec &spec,
    bool female,
    uint8_t skinVariant,
    int darkSideStage) {
    SpeciesPortraitResolution out;
    int stage = std::clamp(darkSideStage, 0, 4);

    std::string id = spec.id;
    std::transform(id.begin(), id.end(), id.begin(), [](unsigned char c) {
        return static_cast<char>(std::tolower(c));
    });

    auto pushStageCompanion = [&](const char *base, const char *d1, const char *d2) {
        out.mode = SpeciesPortraitMode::NativeCompanion;
        if (stage >= 4 && d2) {
            out.nativeCandidates.emplace_back(d2);
        }
        if (stage >= 1 && d1) {
            out.nativeCandidates.emplace_back(d1);
        }
        out.nativeCandidates.emplace_back(base);
        out.tintNative = true;
    };

    if (id == "human" || id == "chiss" || id == "mirialan" || id == "rattataki") {
        out.mode = SpeciesPortraitMode::NativePcHuman;
        out.tintNative = true;
        return out;
    }
    if (id == "echani") {
        if (female) {
            pushStageCompanion("po_phandm", "po_phandmd1", "po_phandmd2");
        } else {
            out.mode = SpeciesPortraitMode::NativePcHuman;
            out.tintNative = true;
        }
        return out;
    }
    if (id == "zabrak") {
        pushStageCompanion("po_pbaodur", "po_pbaodurd1", "po_pbaodurd2");
        return out;
    }
    if (id == "cathar") {
        out.mode = SpeciesPortraitMode::NativeCompanion;
        out.nativeCandidates = {"po_pjuhani"};
        out.tintNative = true;
        return out;
    }
    if (id == "miraluka") {
        pushStageCompanion("po_pvisas", "po_pvisasd1", "po_pvisasd2");
        return out;
    }
    if (id == "wookiee") {
        if (!female) {
            out.mode = SpeciesPortraitMode::NativeCompanion;
            if (skinVariant == 4) {
                out.nativeCandidates = {"po_phanharr", "po_pzaalbar"};
            } else {
                out.nativeCandidates = {"po_pzaalbar"};
            }
            out.tintNative = true;
        } else {
            out.mode = SpeciesPortraitMode::ModelRendered;
            out.tintNative = false;
        }
        return out;
    }

    // Remaining Tier 2/Tier 3 species + Female Wookiee have no native retail icon.
    out.mode = SpeciesPortraitMode::ModelRendered;
    out.tintNative = false;
    return out;
}

std::vector<uint8_t> compositePortraitPixelsRgb8(
    const std::vector<float> &srcRgba,
    int srcW,
    int srcH,
    int outSize) {
    if (srcW <= 0 || srcH <= 0 || outSize <= 0 ||
        srcRgba.size() < static_cast<size_t>(srcW) * srcH * 4) {
        return {};
    }

    auto sanitizeHdr = [](float c) -> float {
        if (!std::isfinite(c) || c <= 0.0f) {
            return 0.0f;
        }
        if (c <= 0.85f) {
            return c;
        }
        float t = c - 0.85f;
        return clamp01(0.85f + 0.15f * (t / (t + 0.15f)));
    };

    const size_t pixelCount = static_cast<size_t>(srcW) * srcH;
    auto pxAt = [&](int x, int y) -> size_t {
        return (static_cast<size_t>(y) * srcW + x) * 4;
    };

    const size_t topLeft = pxAt(0, srcH - 1);
    const size_t topRight = pxAt(srcW - 1, srcH - 1);
    const bool useHardwareAlpha =
        (std::isfinite(srcRgba[topLeft + 3]) && srcRgba[topLeft + 3] < 0.05f) &&
        (std::isfinite(srcRgba[topRight + 3]) && srcRgba[topRight + 3] < 0.05f);

    std::vector<uint8_t> bgMask;
    std::vector<uint8_t> edgeFeather;
    if (!useHardwareAlpha) {
        // Passes such as SSR may overwrite background alpha to 1.0 while keeping
        // the cleared black void at ~0. Flood-fill from border black pixels only so
        // dark hair or pupils inside the silhouette stay opaque.
        bgMask.assign(pixelCount, 0);
        std::queue<size_t> q;
        auto isBgBlack = [&](size_t idx) -> bool {
            float r = std::isfinite(srcRgba[idx * 4 + 0]) ? srcRgba[idx * 4 + 0] : 0.0f;
            float g = std::isfinite(srcRgba[idx * 4 + 1]) ? srcRgba[idx * 4 + 1] : 0.0f;
            float b = std::isfinite(srcRgba[idx * 4 + 2]) ? srcRgba[idx * 4 + 2] : 0.0f;
            return std::max({r, g, b}) < 0.006f;
        };
        auto trySeed = [&](int x, int y) {
            size_t idx = static_cast<size_t>(y) * srcW + x;
            if (!bgMask[idx] && isBgBlack(idx)) {
                bgMask[idx] = 1;
                q.push(idx);
            }
        };
        // Seed top, left, and right borders only (never y == 0 bottom edge, where dark
        // chest/robe creases leave the portrait frame).
        for (int x = 0; x < srcW; ++x) {
            trySeed(x, srcH - 1);
        }
        for (int y = 0; y < srcH; ++y) {
            trySeed(0, y);
            trySeed(srcW - 1, y);
        }
        static constexpr std::array<int, 4> kDx {1, -1, 0, 0};
        static constexpr std::array<int, 4> kDy {0, 0, 1, -1};
        while (!q.empty()) {
            size_t cur = q.front();
            q.pop();
            int cx = static_cast<int>(cur % srcW);
            int cy = static_cast<int>(cur / srcW);
            for (int d = 0; d < 4; ++d) {
                int nx = cx + kDx[d];
                int ny = cy + kDy[d];
                if (nx < 0 || nx >= srcW || ny < 0 || ny >= srcH) {
                    continue;
                }
                size_t ni = static_cast<size_t>(ny) * srcW + nx;
                if (!bgMask[ni] && isBgBlack(ni)) {
                    bgMask[ni] = 1;
                    q.push(ni);
                }
            }
        }
        edgeFeather.assign(pixelCount, 0);
        for (int y = 0; y < srcH; ++y) {
            for (int x = 0; x < srcW; ++x) {
                size_t idx = static_cast<size_t>(y) * srcW + x;
                if (bgMask[idx]) {
                    continue;
                }
                for (int d = 0; d < 4; ++d) {
                    int nx = x + kDx[d];
                    int ny = y + kDy[d];
                    if (nx >= 0 && nx < srcW && ny >= 0 && ny < srcH &&
                        bgMask[static_cast<size_t>(ny) * srcW + nx]) {
                        edgeFeather[idx] = 1;
                        break;
                    }
                }
            }
        }
    }

    auto backdropAt = [](float nx, float ny) -> glm::vec3 {
        float dx = (nx - 0.50f) * 1.15f;
        float dy = (ny - 0.58f) * 1.15f;
        float dist = clamp01(std::sqrt(dx * dx + dy * dy));
        float t = smoothstepf(0.0f, 0.92f, dist);
        glm::vec3 bg = mix3(glm::vec3(0.25f, 0.31f, 0.36f), glm::vec3(0.09f, 0.12f, 0.15f), t);
        float bottomGround = mixf(0.84f, 1.0f, smoothstepf(0.0f, 0.25f, ny));
        return bg * bottomGround;
    };

    std::vector<glm::vec3> compHi(pixelCount);
    for (int y = 0; y < srcH; ++y) {
        float ny = (static_cast<float>(y) + 0.5f) / static_cast<float>(srcH);
        for (int x = 0; x < srcW; ++x) {
            float nx = (static_cast<float>(x) + 0.5f) / static_cast<float>(srcW);
            size_t idx = static_cast<size_t>(y) * srcW + x;
            glm::vec3 bg = backdropAt(nx, ny);
            glm::vec3 fg(
                sanitizeHdr(srcRgba[idx * 4 + 0]),
                sanitizeHdr(srcRgba[idx * 4 + 1]),
                sanitizeHdr(srcRgba[idx * 4 + 2]));
            if (useHardwareAlpha) {
                float rawA = srcRgba[idx * 4 + 3];
                float cov = std::isfinite(rawA) ? clamp01(rawA) : 0.0f;
                // RenderTarget output is premultiplied alpha over black.
                compHi[idx] = glm::vec3(
                    clamp01(fg.r + bg.r * (1.0f - cov)),
                    clamp01(fg.g + bg.g * (1.0f - cov)),
                    clamp01(fg.b + bg.b * (1.0f - cov)));
            } else {
                if (bgMask[idx]) {
                    compHi[idx] = bg;
                } else if (edgeFeather[idx]) {
                    float maxRgb = std::max({fg.r, fg.g, fg.b});
                    float cov = smoothstepf(0.006f, 0.045f, maxRgb);
                    compHi[idx] = glm::vec3(
                        clamp01(fg.r + bg.r * (1.0f - cov)),
                        clamp01(fg.g + bg.g * (1.0f - cov)),
                        clamp01(fg.b + bg.b * (1.0f - cov)));
                } else {
                    compHi[idx] = fg;
                }
            }
        }
    }

    std::vector<uint8_t> out(static_cast<size_t>(outSize) * outSize * 3, 0);
    for (int oy = 0; oy < outSize; ++oy) {
        int y0 = (oy * srcH) / outSize;
        int y1 = std::max(y0 + 1, ((oy + 1) * srcH) / outSize);
        for (int ox = 0; ox < outSize; ++ox) {
            int x0 = (ox * srcW) / outSize;
            int x1 = std::max(x0 + 1, ((ox + 1) * srcW) / outSize);
            glm::vec3 acc(0.0f);
            int cnt = 0;
            for (int sy = y0; sy < y1; ++sy) {
                for (int sx = x0; sx < x1; ++sx) {
                    acc += compHi[static_cast<size_t>(sy) * srcW + sx];
                    ++cnt;
                }
            }
            glm::vec3 avg = acc / static_cast<float>(std::max(1, cnt));
            size_t di = (static_cast<size_t>(oy) * outSize + ox) * 3;
            out[di + 0] = static_cast<uint8_t>(std::lround(clamp01(avg.r) * 255.0f));
            out[di + 1] = static_cast<uint8_t>(std::lround(clamp01(avg.g) * 255.0f));
            out[di + 2] = static_cast<uint8_t>(std::lround(clamp01(avg.b) * 255.0f));
        }
    }
    return out;
}

std::shared_ptr<graphics::Texture> compositeRenderedPortraitToTexture(
    const std::string &syntheticName,
    const graphics::Texture &rendered,
    int outSize) {
    int w = rendered.width();
    int h = rendered.height();
    if (!rendered.is2D() || w <= 0 || h <= 0 || outSize <= 0 ||
        rendered.layers().empty() || !rendered.layers()[0].pixels) {
        return nullptr;
    }

    const ByteBuffer &raw = *rendered.layers()[0].pixels;
    graphics::PixelFormat fmt = rendered.pixelFormat();
    const size_t pxCount = static_cast<size_t>(w) * h;
    std::vector<float> srcRgba(pxCount * 4, 1.0f);

    if (fmt == graphics::PixelFormat::RGBA8 || fmt == graphics::PixelFormat::BGRA8) {
        if (raw.size() < pxCount * 4) {
            return nullptr;
        }
        const bool swapRb = (fmt == graphics::PixelFormat::BGRA8);
        const auto *p = reinterpret_cast<const uint8_t *>(raw.data());
        for (size_t i = 0; i < pxCount; ++i) {
            srcRgba[i * 4 + 0] = static_cast<float>(swapRb ? p[i * 4 + 2] : p[i * 4 + 0]) / 255.0f;
            srcRgba[i * 4 + 1] = static_cast<float>(p[i * 4 + 1]) / 255.0f;
            srcRgba[i * 4 + 2] = static_cast<float>(swapRb ? p[i * 4 + 0] : p[i * 4 + 2]) / 255.0f;
            srcRgba[i * 4 + 3] = static_cast<float>(p[i * 4 + 3]) / 255.0f;
        }
    } else if (fmt == graphics::PixelFormat::RGB8 || fmt == graphics::PixelFormat::BGR8) {
        if (raw.size() < pxCount * 3) {
            return nullptr;
        }
        const bool swapRb = (fmt == graphics::PixelFormat::BGR8);
        const auto *p = reinterpret_cast<const uint8_t *>(raw.data());
        for (size_t i = 0; i < pxCount; ++i) {
            srcRgba[i * 4 + 0] = static_cast<float>(swapRb ? p[i * 3 + 2] : p[i * 3 + 0]) / 255.0f;
            srcRgba[i * 4 + 1] = static_cast<float>(p[i * 3 + 1]) / 255.0f;
            srcRgba[i * 4 + 2] = static_cast<float>(swapRb ? p[i * 3 + 0] : p[i * 3 + 2]) / 255.0f;
            srcRgba[i * 4 + 3] = 1.0f;
        }
    } else if (fmt == graphics::PixelFormat::RGBA16F || fmt == graphics::PixelFormat::RGBA32F) {
        // Texture::flushGPUToCPU reads RGBA16F as GL_FLOAT (16 bytes/px).
        if (raw.size() < pxCount * 4 * sizeof(float)) {
            return nullptr;
        }
        const auto *f = reinterpret_cast<const float *>(raw.data());
        std::memcpy(srcRgba.data(), f, pxCount * 4 * sizeof(float));
    } else if (fmt == graphics::PixelFormat::RGB16F) {
        if (raw.size() < pxCount * 3 * sizeof(float)) {
            return nullptr;
        }
        const auto *f = reinterpret_cast<const float *>(raw.data());
        for (size_t i = 0; i < pxCount; ++i) {
            srcRgba[i * 4 + 0] = f[i * 3 + 0];
            srcRgba[i * 4 + 1] = f[i * 3 + 1];
            srcRgba[i * 4 + 2] = f[i * 3 + 2];
            srcRgba[i * 4 + 3] = 1.0f;
        }
    } else {
        return nullptr;
    }

    auto rgbOut = compositePortraitPixelsRgb8(srcRgba, w, h, outSize);
    if (rgbOut.empty()) {
        return nullptr;
    }

    graphics::Texture::Properties props;
    props.minFilter = graphics::Texture::Filtering::Linear;
    props.magFilter = graphics::Texture::Filtering::Linear;
    props.wrap = graphics::Texture::Wrapping::ClampToEdge;

    auto outTex = std::make_shared<graphics::Texture>(syntheticName, graphics::TextureType::TwoDim, props);
    auto outBuf = std::make_shared<ByteBuffer>(rgbOut.begin(), rgbOut.end());
    outTex->setPixels(outSize, outSize, graphics::PixelFormat::RGB8, graphics::Texture::Layer {std::move(outBuf)});
    if (rendered.nameGL() != 0) {
        outTex->init();
    }
    return outTex;
}

} // namespace game

} // namespace reone
