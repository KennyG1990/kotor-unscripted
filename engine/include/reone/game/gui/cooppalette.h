/* Copyright (c) 2026 The reone project contributors */

#pragma once

#include <glm/vec3.hpp>
#include <glm/vec4.hpp>

#include "reone/game/types.h"

namespace reone {

namespace game {

/**
 * Color palette for custom co-op & Persistent Galaxy HUD overlays (HoloChat,
 * sanctuary badge, objective tracker, raid boss frame, quick wheel, reconnect
 * banner, and in-world tag/primer accents).
 *
 * K1 keeps its classic cyan/navy palette bit-for-bit; K2 (--hud k2) switches to
 * obsidian-jade & warm-cream tones matching the TSL HUD art.
 */
struct CoopHudPalette {
    // HoloChat (hudchat.cpp)
    glm::vec3 panelBg;
    glm::vec3 panelBorder;
    glm::vec3 panelBorderActive;
    glm::vec3 headerBg;
    glm::vec3 headerDivider;
    glm::vec3 pillOffBg;
    glm::vec3 pillOffText;
    glm::vec3 hdrBtnBg;
    glm::vec3 hdrBtnBorder;
    glm::vec3 hdrBtnText;
    glm::vec3 hdrAllAccent;
    glm::vec3 hdrPinAccent;
    glm::vec3 scrollTrack;
    glm::vec3 scrollThumb;
    glm::vec3 scrollNewBg;
    glm::vec3 scrollNewBorder;
    glm::vec3 inputBg;
    glm::vec3 inputBorderIdle;
    glm::vec3 inputHintOpen;
    glm::vec3 inputHintIdle;
    glm::vec3 caret;
    glm::vec3 restoreBg;
    glm::vec3 restoreBorderIdle;
    glm::vec3 restoreTextIdle;

    // Zone / Sanctuary / Objective / Boss / QuickWheel / Reconnect (hudcoop.cpp)
    glm::vec4 sanctuaryBorder;
    glm::vec4 sanctuaryBg;
    glm::vec4 sanctuaryText;
    glm::vec4 objectiveBorder;
    glm::vec4 objectiveBg;
    glm::vec4 objectiveTitle;
    glm::vec4 objectiveDetail;
    glm::vec4 bossBg;
    glm::vec4 bossWardBorder;
    glm::vec4 bossWardTrack;
    glm::vec4 bossWardFill;
    glm::vec4 bossWardText;
    glm::vec4 wheelHubBorder;
    glm::vec4 wheelHubBg;
    glm::vec4 wheelHubSub;
    glm::vec4 wheelCardBg;
    glm::vec4 wheelCardBgSelected;
    glm::vec4 wheelCardRimSelected;
    glm::vec4 wheelCardNum;
    glm::vec4 reconnectBorder;
    glm::vec4 reconnectBg;
    glm::vec4 reconnectTitle;
    glm::vec4 reviveHintBg;
    glm::vec4 primerBg;
    glm::vec4 primerText;
};

inline CoopHudPalette coopHudPalette(bool tsl) {
    if (tsl) {
        return CoopHudPalette {
            // HoloChat (K2 obsidian-jade chrome)
            {0.024f, 0.064f, 0.058f},
            kTSLGUIColorBase,
            {0.34f, 0.94f, 0.78f},
            {0.042f, 0.112f, 0.098f},
            {0.192f, 0.72f, 0.60f},
            {0.032f, 0.078f, 0.070f},
            {0.52f, 0.68f, 0.63f},
            {0.045f, 0.105f, 0.092f},
            {0.22f, 0.56f, 0.48f},
            {0.74f, 0.90f, 0.84f},
            kTSLGUIColorBase,
            kTSLGUIColorHilight,
            {0.05f, 0.15f, 0.13f},
            {0.26f, 0.86f, 0.72f},
            {0.08f, 0.26f, 0.22f},
            {0.30f, 0.90f, 0.76f},
            {0.015f, 0.048f, 0.044f},
            {0.20f, 0.58f, 0.50f},
            {0.54f, 0.72f, 0.66f},
            {0.58f, 0.76f, 0.70f},
            {0.40f, 0.96f, 0.82f},
            {0.025f, 0.068f, 0.062f},
            kTSLGUIColorBase,
            {0.70f, 0.94f, 0.86f},

            // Zone / Sanctuary / Objective / Boss / QuickWheel / Reconnect (K2)
            {0.192f, 0.86f, 0.68f, 0.95f},
            {0.025f, 0.12f, 0.10f, 0.90f},
            {0.62f, 0.98f, 0.86f, 1.0f},
            {0.192f, 0.769f, 0.647f, 0.92f},
            {0.024f, 0.066f, 0.060f, 0.88f},
            {0.88f, 0.90f, 0.72f, 1.0f},
            {0.88f, 0.97f, 0.94f, 1.0f},
            {0.028f, 0.066f, 0.060f, 0.92f},
            {0.26f, 0.92f, 0.78f, 0.96f},
            {0.04f, 0.16f, 0.14f, 0.95f},
            {0.22f, 0.88f, 0.74f, 0.96f},
            {0.54f, 0.98f, 0.88f, 1.0f},
            {0.192f, 0.769f, 0.647f, 0.94f},
            {0.024f, 0.064f, 0.058f, 0.94f},
            {0.62f, 0.92f, 0.84f, 1.0f},
            {0.03f, 0.075f, 0.068f, 0.92f},
            {0.08f, 0.21f, 0.18f, 0.96f},
            {0.88f, 0.90f, 0.72f, 1.0f},
            {0.70f, 0.88f, 0.82f, 1.0f},
            {0.22f, 0.86f, 0.72f, 0.98f},
            {0.028f, 0.068f, 0.062f, 0.95f},
            {0.56f, 0.96f, 0.86f, 1.0f},
            {0.03f, 0.08f, 0.075f, 0.90f},
            {0.03f, 0.14f, 0.13f, 0.90f},
            {0.46f, 0.98f, 0.86f, 1.0f},
        };
    }

    return CoopHudPalette {
        // HoloChat (K1 cyan/navy palette preserved)
        {0.035f, 0.055f, 0.105f},
        {0.20f, 0.66f, 0.88f},
        {0.32f, 0.88f, 1.0f},
        {0.06f, 0.10f, 0.17f},
        {0.20f, 0.64f, 0.86f},
        {0.05f, 0.07f, 0.11f},
        {0.55f, 0.62f, 0.70f},
        {0.07f, 0.10f, 0.16f},
        {0.28f, 0.45f, 0.60f},
        {0.75f, 0.84f, 0.92f},
        {0.35f, 0.86f, 1.0f},
        {1.0f, 0.82f, 0.34f},
        {0.08f, 0.14f, 0.22f},
        {0.32f, 0.84f, 1.0f},
        {0.10f, 0.28f, 0.42f},
        {0.34f, 0.88f, 1.0f},
        {0.02f, 0.035f, 0.07f},
        {0.24f, 0.48f, 0.66f},
        {0.55f, 0.65f, 0.76f},
        {0.62f, 0.72f, 0.82f},
        {0.45f, 0.94f, 1.0f},
        {0.04f, 0.06f, 0.11f},
        {0.24f, 0.72f, 0.92f},
        {0.70f, 0.88f, 0.98f},

        // Zone / Sanctuary / Objective / Boss / QuickWheel / Reconnect (K1)
        {0.22f, 0.86f, 0.48f, 0.95f},
        {0.04f, 0.16f, 0.10f, 0.88f},
        {0.42f, 1.0f, 0.62f, 1.0f},
        {0.25f, 0.64f, 0.96f, 0.88f},
        {0.04f, 0.07f, 0.14f, 0.86f},
        {1.0f, 0.84f, 0.32f, 1.0f},
        {0.90f, 0.95f, 1.0f, 1.0f},
        {0.05f, 0.06f, 0.11f, 0.90f},
        {0.32f, 0.88f, 1.0f, 0.96f},
        {0.06f, 0.14f, 0.24f, 0.95f},
        {0.28f, 0.86f, 1.0f, 0.96f},
        {0.42f, 0.95f, 1.0f, 1.0f},
        {0.32f, 0.72f, 0.96f, 0.92f},
        {0.04f, 0.06f, 0.11f, 0.92f},
        {0.66f, 0.86f, 1.0f, 1.0f},
        {0.05f, 0.07f, 0.12f, 0.90f},
        {0.11f, 0.16f, 0.26f, 0.96f},
        {1.0f, 0.88f, 0.34f, 1.0f},
        {0.75f, 0.82f, 0.92f, 1.0f},
        {0.25f, 0.80f, 1.0f, 0.98f},
        {0.05f, 0.07f, 0.12f, 0.94f},
        {0.55f, 0.92f, 1.0f, 1.0f},
        {0.06f, 0.08f, 0.12f, 0.88f},
        {0.04f, 0.12f, 0.20f, 0.88f},
        {0.38f, 0.94f, 1.0f, 1.0f},
    };
}

} // namespace game

} // namespace reone
