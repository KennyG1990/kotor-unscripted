/* Copyright (c) 2026 The reone project contributors */

// AAA-style HoloCom MMO chat box and 3D world ping markers (hudchat.cpp).

#include "reone/game/gui/hud.h"
#include "reone/game/gui/cooppalette.h"

#include "reone/game/coopsession.h"
#include "reone/game/game.h"
#include "reone/game/object/camera.h"
#include "reone/graphics/camera.h"
#include "reone/graphics/context.h"
#include "reone/graphics/font.h"
#include "reone/graphics/mesh.h"
#include "reone/graphics/meshregistry.h"
#include "reone/graphics/shaderregistry.h"
#include "reone/graphics/uniforms.h"
#include "reone/resource/provider/fonts.h"
#include "reone/scene/node/camera.h"

#include <algorithm>
#include <cmath>
#include <vector>

#include <glm/gtc/matrix_transform.hpp>

using namespace reone::graphics;

namespace reone {

namespace game {

namespace {

constexpr size_t kFeedVisibleRows = 8;

void drawRect(ServicesView &services, glm::vec2 position, glm::vec2 size, glm::vec4 color) {
    if (size.x <= 0.0f || size.y <= 0.0f || color.a <= 0.001f) {
        return;
    }
    glm::mat4 transform(1.0f);
    transform = glm::translate(transform, glm::vec3(position.x, position.y, 0.0f));
    transform = glm::scale(transform, glm::vec3(size.x, size.y, 1.0f));
    services.graphics.uniforms.setLocals([transform, color](auto &locals) {
        locals.reset();
        locals.model = transform;
        locals.color = color;
    });
    services.graphics.context.useProgram(services.graphics.shaderRegistry.get(ShaderProgramId::mvpColor));
    services.graphics.meshRegistry.get(MeshName::quad).draw(services.graphics.statistic);
}

void drawBorder(ServicesView &services, glm::vec2 pos, glm::vec2 size, float thickness, glm::vec4 color) {
    drawRect(services, {pos.x, pos.y}, {size.x, thickness}, color);
    drawRect(services, {pos.x, pos.y + size.y - thickness}, {size.x, thickness}, color);
    drawRect(services, {pos.x, pos.y}, {thickness, size.y}, color);
    drawRect(services, {pos.x + size.x - thickness, pos.y}, {thickness, size.y}, color);
}

glm::vec3 colourOf(uint8_t index) {
    auto c = chatColour(index);
    return glm::vec3(c.r, c.g, c.b);
}

glm::vec3 badgeRgb(MmoChatChannel ch) {
    auto c = mmoChannelBadgeColour(ch);
    return glm::vec3(c.r, c.g, c.b);
}

std::string clipRightToWidth(const Font &font, const std::string &text, float scale, float maxWidth) {
    if (text.empty() || maxWidth <= 8.0f || font.measure(text, scale) <= maxWidth) {
        return text;
    }
    size_t start = 0;
    while (start < text.size()) {
        size_t next = start + 1;
        while (next < text.size() && (static_cast<unsigned char>(text[next]) & 0xC0) == 0x80) {
            ++next;
        }
        start = next;
        if (font.measure(text.substr(start), scale) <= maxWidth) {
            return text.substr(start);
        }
    }
    return std::string();
}

std::string clipLeftToWidth(const Font &font, const std::string &text, float scale, float maxWidth) {
    if (text.empty() || maxWidth <= 8.0f || font.measure(text, scale) <= maxWidth) {
        return text;
    }
    size_t end = text.size();
    while (end > 0) {
        --end;
        while (end > 0 && (static_cast<unsigned char>(text[end]) & 0xC0) == 0x80) {
            --end;
        }
        if (font.measure(text.substr(0, end), scale) <= maxWidth) {
            return text.substr(0, end);
        }
    }
    return std::string();
}

struct WrappedRow {
    std::string prefix;
    glm::vec3 prefixRgb {1.0f};
    std::string sender;
    glm::vec3 senderRgb {1.0f};
    std::string body;
    glm::vec3 bodyRgb {0.95f, 0.96f, 0.98f};
    float alpha {1.0f};
    bool isFirstLine {true};
};

std::vector<WrappedRow> wrapChatLine(const Font &font, const ChatShown &shown, float scale, float maxWidth) {
    std::vector<WrappedRow> rows;
    if (!shown.line) {
        return rows;
    }
    const auto &line = *shown.line;
    std::string chTag = std::string("[") + mmoChannelShortLabel(line.mmoChannel) + "] ";
    glm::vec3 chRgb = badgeRgb(line.mmoChannel);

    bool showSender = !line.name.empty() &&
                      line.mmoChannel != MmoChatChannel::Combat &&
                      line.mmoChannel != MmoChatChannel::Server;
    std::string senderPart = showSender ? (line.name + ": ") : std::string();
    glm::vec3 senderRgb = colourOf(line.colour);

    glm::vec3 bodyRgb(0.92f, 0.94f, 0.97f);
    if (line.mmoChannel == MmoChatChannel::Combat) {
        bodyRgb = glm::vec3(1.0f, 0.78f, 0.62f);
    } else if (line.mmoChannel == MmoChatChannel::Server) {
        bodyRgb = glm::vec3(1.0f, 0.90f, 0.56f);
    } else if (line.mmoChannel == MmoChatChannel::Party) {
        bodyRgb = glm::vec3(0.76f, 0.88f, 1.0f);
    } else if (line.mmoChannel == MmoChatChannel::Global) {
        bodyRgb = glm::vec3(0.96f, 0.90f, 0.78f);
    }

    float headW = font.measure(chTag + senderPart, scale);
    float firstAvail = std::max(60.0f, maxWidth - headW);
    float contAvail = std::max(80.0f, maxWidth - 14.0f * scale);

    std::string remaining = line.text;
    bool first = true;
    while (!remaining.empty() || first) {
        float avail = first ? firstAvail : contAvail;
        if (remaining.empty()) {
            WrappedRow r;
            r.prefix = chTag;
            r.prefixRgb = chRgb;
            r.sender = senderPart;
            r.senderRgb = senderRgb;
            r.body = "";
            r.bodyRgb = bodyRgb;
            r.alpha = shown.alpha;
            r.isFirstLine = true;
            rows.push_back(std::move(r));
            break;
        }
        size_t fit = remaining.size();
        if (font.measure(remaining, scale) > avail) {
            std::vector<size_t> bounds;
            bounds.reserve(remaining.size());
            for (size_t idx = 0; idx < remaining.size();) {
                ++idx;
                while (idx < remaining.size() && (static_cast<unsigned char>(remaining[idx]) & 0xC0) == 0x80) {
                    ++idx;
                }
                bounds.push_back(idx);
            }
            size_t lo = 0;
            size_t hi = bounds.size();
            size_t best = bounds.empty() ? remaining.size() : bounds[0];
            while (lo < hi) {
                size_t mid = lo + (hi - lo) / 2;
                size_t endOff = bounds[mid];
                if (font.measure(remaining.substr(0, endOff), scale) <= avail) {
                    best = endOff;
                    lo = mid + 1;
                } else {
                    hi = mid;
                }
            }
            size_t space = remaining.rfind(' ', best);
            if (space != std::string::npos && space > best / 3) {
                fit = space;
            } else {
                fit = best;
            }
        }
        std::string chunk = remaining.substr(0, fit);
        remaining = remaining.substr(fit);
        while (!remaining.empty() && remaining.front() == ' ') {
            remaining.erase(remaining.begin());
        }
        WrappedRow r;
        if (first) {
            r.prefix = chTag;
            r.prefixRgb = chRgb;
            r.sender = senderPart;
            r.senderRgb = senderRgb;
        } else {
            r.prefix = "   ";
            r.prefixRgb = chRgb;
        }
        r.body = std::move(chunk);
        r.bodyRgb = bodyRgb;
        r.alpha = shown.alpha;
        r.isFirstLine = first;
        rows.push_back(std::move(r));
        first = false;
        if (rows.size() >= 4) {
            break;
        }
    }
    return rows;
}

} // namespace

float HUD::chatOverlayBottom() const {
    const auto &options = _game.options().graphics;
    float width = static_cast<float>(options.width);
    float height = static_cast<float>(options.height);
    float bottom = height * 0.82f;
    auto &root = _gui->rootControl();
    const auto &offset = _gui->controlOffset();
    for (auto &child : root.children()) {
        auto &control = child.get();
        if (!control.isVisible()) {
            continue;
        }
        const auto &extent = control.extent();
        float left = static_cast<float>(offset.x + extent.left);
        float top = static_cast<float>(offset.y + extent.top);
        if (extent.width <= 0 || extent.height <= 0 || extent.width > width * 0.9f) {
            continue;
        }
        if (left < width * 0.4f && top > height * 0.6f) {
            bottom = std::min(bottom, top);
        }
    }
    return bottom;
}

HUD::ChatUiLayout HUD::computeCoopChatLayout() const {
    ChatUiLayout layout;
    auto *coop = _game.coop();
    if (!coop) {
        return layout;
    }
    const auto &options = _game.options().graphics;
    std::string fontResRef(options.width > 1279 ? "fnt_d16x16b" : "fnt_d16x16a");
    if (!_guestListFont) {
        const_cast<HUD *>(this)->_guestListFont = _services.resource.fonts.get(fontResRef);
    }
    if (!_guestListFont) {
        return layout;
    }
    auto &font = *_guestListFont;
    float asked = static_cast<float>(coop->chatLog().textScale());
    float baseScale = std::clamp(std::min(options.width / 800.0f, options.height / 600.0f) * options.guiScale * options.guiTextScale * asked, 0.85f, 3.2f);
    float bodyScale = baseScale * 0.72f;
    float headerScale = baseScale * 0.66f;
    float lineH = std::max(14.0f, font.height() * bodyScale * 1.18f);
    float pad = 6.0f * baseScale;
    float panelX = 12.0f * baseScale;
    float bottom = chatOverlayBottom() - 8.0f * baseScale;

    layout.valid = true;
    layout.hidden = coop->chatLog().hidden();
    layout.scale = baseScale;
    layout.headerScale = headerScale;
    layout.bodyScale = bodyScale;
    layout.lineHeight = lineH;
    layout.pad = pad;

    float pillH = std::max(20.0f, font.height() * headerScale * 1.55f + 4.0f * baseScale);
    if (layout.hidden) {
        size_t unread = coop->chatLog().unreadWhileHidden();
        std::string label = unread > 0
            ? ("[HoloChat (" + std::to_string(unread) + ") ^]")
            : std::string("[HoloChat ^]");
        float pillW = std::max(118.0f * baseScale, font.measure(label, headerScale) + 18.0f * baseScale);
        layout.restorePillRect = {panelX, bottom - pillH, pillW, pillH};
        layout.panelRect = layout.restorePillRect;
        return layout;
    }

    float maxAllowedW = std::max(320.0f, static_cast<float>(options.width) * 0.36f);
    float panelW = std::clamp(378.0f * baseScale, 320.0f, maxAllowedW);
    float headerH = std::max(22.0f, font.height() * headerScale * 1.6f + 6.0f * baseScale);
    float inputH = std::max(22.0f, lineH + 8.0f * baseScale);
    float maxPanelH = std::max(150.0f, bottom - static_cast<float>(options.height) * 0.28f);
    float feedH = std::min(kFeedVisibleRows * lineH + 10.0f * baseScale, maxPanelH - headerH - inputH - 4.0f * pad);
    feedH = std::max(4.0f * lineH, feedH);
    float panelH = headerH + feedH + inputH + 2.0f * pad;
    float panelY = bottom - panelH;

    layout.panelRect = {panelX, panelY, panelW, panelH};
    layout.headerRect = {panelX, panelY, panelW, headerH};

    // Header right controls: [—] Hide, [Pin], [All]
    float btnH = headerH - 6.0f * baseScale;
    float btnY = panelY + 3.0f * baseScale;
    float gap = 4.0f * baseScale;
    float rx = panelX + panelW - pad;

    float hideW = std::max(20.0f * baseScale, font.measure("-", headerScale) + 10.0f * baseScale);
    rx -= hideW;
    layout.hideBtnRect = {rx, btnY, hideW, btnH};
    rx -= gap;

    float pinW = std::max(26.0f * baseScale, font.measure("Pin", headerScale) + 10.0f * baseScale);
    rx -= pinW;
    layout.pinBtnRect = {rx, btnY, pinW, btnH};
    rx -= gap;

    float allW = std::max(24.0f * baseScale, font.measure("All", headerScale) + 10.0f * baseScale);
    rx -= allW;
    layout.allPillRect = {rx, btnY, allW, btnH};

    // Header left channel filter pills: Global, Planet, Local, Party, Combat, Server
    float lx = panelX + pad;
    float availLeft = std::max(60.0f, rx - gap - lx);
    float pillGap = 3.0f * baseScale;
    float naturalSum = 0.0f;
    std::array<float, static_cast<size_t>(MmoChatChannel::Count)> naturalW {};
    for (size_t i = 0; i < static_cast<size_t>(MmoChatChannel::Count); ++i) {
        auto ch = static_cast<MmoChatChannel>(i);
        naturalW[i] = font.measure(mmoChannelShortLabel(ch), headerScale) + 9.0f * baseScale;
        naturalSum += naturalW[i];
    }
    naturalSum += pillGap * (static_cast<float>(MmoChatChannel::Count) - 1.0f);
    float shrink = naturalSum > availLeft ? (availLeft / naturalSum) : 1.0f;
    for (size_t i = 0; i < static_cast<size_t>(MmoChatChannel::Count); ++i) {
        float w = std::floor(naturalW[i] * shrink);
        layout.filterPills[i] = {lx, btnY, w, btnH};
        lx += w + pillGap * shrink;
    }

    // Feed area + [v New] button
    float feedY = panelY + headerH + pad * 0.4f;
    layout.feedRect = {panelX + pad, feedY, panelW - 2.0f * pad, feedH};
    float newBtnW = std::max(44.0f * baseScale, font.measure("v New", headerScale) + 10.0f * baseScale);
    float newBtnH = std::max(16.0f, font.height() * headerScale * 1.35f);
    layout.scrollNewRect = {
        layout.feedRect.x + layout.feedRect.w - newBtnW - 10.0f * baseScale,
        layout.feedRect.y + layout.feedRect.h - newBtnH - 3.0f * baseScale,
        newBtnW,
        newBtnH};

    // Bottom input row: [Channel v] + Input box
    float inputY = panelY + panelH - inputH - pad * 0.4f;
    layout.inputBarRect = {panelX + pad, inputY, panelW - 2.0f * pad, inputH};
    std::string selText = std::string(mmoChannelShortLabel(_game.chatInput().sendChannel())) + " v";
    float selW = std::max(54.0f * baseScale, font.measure(selText, bodyScale) + 12.0f * baseScale);
    layout.channelSelectorRect = {layout.inputBarRect.x, inputY, selW, inputH};
    layout.inputBoxRect = {
        layout.channelSelectorRect.x + selW + gap,
        inputY,
        std::max(80.0f, layout.inputBarRect.w - selW - gap),
        inputH};

    return layout;
}

bool HUD::handleCoopChatEvent(const input::Event &event) {
    auto *coop = _game.coop();
    if (!coop || _game.currentScreen() != Game::Screen::InGame) {
        return false;
    }
    if (event.type == input::EventType::MouseMotion) {
        _chatCursorX = static_cast<float>(event.motion.x);
        _chatCursorY = static_cast<float>(event.motion.y);
        _chatUi = computeCoopChatLayout();
        if (_chatUi.valid) {
            _chatHovered = _chatUi.hidden
                ? _chatUi.restorePillRect.contains(_chatCursorX, _chatCursorY)
                : _chatUi.panelRect.contains(_chatCursorX, _chatCursorY);
            if (_chatHovered) {
                _chatHoverLastTime = coop->chatNow();
            }
        }
        return false;
    }
    if (event.type == input::EventType::MouseWheel) {
        _chatUi = computeCoopChatLayout();
        if (!_chatUi.valid || _chatUi.hidden) {
            return false;
        }
        if (!_chatUi.panelRect.contains(_chatCursorX, _chatCursorY) && !_chatHovered) {
            return false;
        }
        _chatHoverLastTime = coop->chatNow();
        int step = (event.wheel.y > 0.0f) ? 3 : ((event.wheel.y < 0.0f) ? -3 : 0);
        if (event.wheel.direction == input::MouseWheelDirection::Flipped) {
            step = -step;
        }
        if (step != 0) {
            coop->chatLog().scroll(step, kFeedVisibleRows);
        }
        return true;
    }
    if (event.type == input::EventType::MouseButtonDown &&
        event.button.pressed &&
        event.button.button == input::MouseButton::Left) {
        float px = static_cast<float>(event.button.x);
        float py = static_cast<float>(event.button.y);
        _chatCursorX = px;
        _chatCursorY = py;
        _chatUi = computeCoopChatLayout();
        if (!_chatUi.valid) {
            return false;
        }
        auto &log = coop->chatLog();
        if (_chatUi.hidden) {
            if (_chatUi.restorePillRect.contains(px, py)) {
                log.setHidden(false);
                _chatHoverLastTime = coop->chatNow();
                _game.saveChatSettings();
                return true;
            }
            return false;
        }
        if (!_chatUi.panelRect.contains(px, py)) {
            return false;
        }
        _chatHoverLastTime = coop->chatNow();
        if (_chatUi.hideBtnRect.contains(px, py)) {
            log.setHidden(true);
            _game.closeChatInput();
            log.setOpen(false);
            _game.saveChatSettings();
            return true;
        }
        if (_chatUi.pinBtnRect.contains(px, py)) {
            log.setPinned(!log.pinned());
            _game.saveChatSettings();
            return true;
        }
        if (_chatUi.allPillRect.contains(px, py)) {
            log.setChannelMask(kAllMmoChannelsMask);
            _game.saveChatSettings();
            return true;
        }
        for (size_t i = 0; i < _chatUi.filterPills.size(); ++i) {
            if (_chatUi.filterPills[i].contains(px, py)) {
                log.toggleChannel(static_cast<MmoChatChannel>(i));
                _game.saveChatSettings();
                return true;
            }
        }
        if (log.offset() > 0 && _chatUi.scrollNewRect.contains(px, py)) {
            log.scrollToEnd();
            return true;
        }
        if (_chatUi.channelSelectorRect.contains(px, py)) {
            _game.chatInput().cycleSendChannel(1);
            _game.saveChatSettings();
            return true;
        }
        if (_chatUi.inputBoxRect.contains(px, py)) {
            if (!_game.chatInput().isOpen()) {
                _game.chatInput().open();
                log.setOpen(true);
            }
            return true;
        }
        return true;
    }
    return false;
}

void HUD::renderCoopChat() {
    auto *coop = _game.coop();
    if (!coop) {
        return;
    }
    const auto &input = _game.chatInput();
    double now = coop->chatNow();
    auto pings = coop->pingBoard().active(now);
    const auto &options = _game.options().graphics;

    _chatUi = computeCoopChatLayout();
    if (!_chatUi.valid) {
        return;
    }
    auto &font = *_guestListFont;
    float scale = _chatUi.scale;
    float lineHeight = _chatUi.lineHeight;
    float pad = _chatUi.pad;

    _services.graphics.uniforms.setGlobals([&options](auto &globals) {
        globals.reset();
        globals.projection = glm::ortho(0.0f, static_cast<float>(options.width), static_cast<float>(options.height), 0.0f, 0.0f, 100.0f);
        globals.projectionInv = glm::inverse(globals.projection);
    });

    std::shared_ptr<graphics::Camera> graphicsCamera;
    if (auto camera = _game.getActiveCamera()) {
        if (auto node = camera->cameraSceneNode()) {
            graphicsCamera = node->camera();
        }
    }

    _services.graphics.context.withViewport({0, 0, options.width, options.height}, [&]() {
        _services.graphics.context.withDepthTestMode(DepthTestMode::None, [&]() {
            _services.graphics.context.withDepthMask(false, [&]() {
                _services.graphics.context.withFaceCullMode(FaceCullMode::None, [&]() {
                    _services.graphics.context.withBlendMode(BlendMode::Normal, [&]() {
                        // World ping markers render even when chat window is minimized.
                        if (graphicsCamera) {
                            glm::vec4 viewport(0.0f, 0.0f, 1.0f, 1.0f);
                            for (const auto &shown : pings) {
                                const auto &marker = *shown.marker;
                                glm::vec3 position(marker.position.x, marker.position.y, marker.position.z);
                                if (glm::dot(graphicsCamera->forward(), position - graphicsCamera->position()) <= 0.0f) {
                                    continue;
                                }
                                glm::vec3 ground = glm::project(position, graphicsCamera->view(), graphicsCamera->projection(), viewport);
                                glm::vec3 above = glm::project(position + glm::vec3(0.0f, 0.0f, 1.8f), graphicsCamera->view(), graphicsCamera->projection(), viewport);
                                glm::vec2 base(ground.x * options.width, (1.0f - ground.y) * options.height);
                                glm::vec2 top(above.x * options.width, (1.0f - above.y) * options.height);
                                glm::vec3 colour = colourOf(marker.colour);
                                float alpha = shown.alpha;
                                float pulse = 0.5f + 0.5f * static_cast<float>(std::sin(now * 6.0));
                                float ring = (10.0f + 4.0f * pulse) * scale;
                                float t = 2.0f * scale;
                                glm::vec4 c(colour, alpha);
                                drawRect(_services, {base.x - ring, base.y - ring}, {2.0f * ring, t}, c);
                                drawRect(_services, {base.x - ring, base.y + ring - t}, {2.0f * ring, t}, c);
                                drawRect(_services, {base.x - ring, base.y - ring}, {t, 2.0f * ring}, c);
                                drawRect(_services, {base.x + ring - t, base.y - ring}, {t, 2.0f * ring}, c);
                                float stemTop = std::min(top.y, base.y - ring);
                                drawRect(_services, {base.x - t * 0.5f, stemTop}, {t, std::max(0.0f, base.y - ring - stemTop)}, glm::vec4(colour, alpha * 0.8f));
                                std::string label = marker.targetName.empty() ? marker.name : marker.targetName + "  (" + marker.name + ")";
                                float labelWidth = font.measure(label, scale);
                                float labelX = std::clamp(top.x, labelWidth * 0.5f + 2.0f * pad, static_cast<float>(options.width) - labelWidth * 0.5f - 2.0f * pad);
                                drawRect(_services, {labelX - labelWidth * 0.5f - pad, stemTop - lineHeight - pad * 0.5f}, {labelWidth + 2.0f * pad, lineHeight},
                                         glm::vec4(0.0f, 0.0f, 0.0f, 0.55f * alpha));
                                font.render(label, glm::vec3(labelX, stemTop - lineHeight * 0.5f - pad * 0.5f, 0.0f), glm::vec4(colour, alpha), TextGravity::CenterCenter, scale);
                            }
                        }

                        const auto &log = coop->chatLog();
                        const auto pal = coopHudPalette(isTSL());
                        if (_chatUi.hidden) {
                            size_t unread = log.unreadWhileHidden();
                            const auto &r = _chatUi.restorePillRect;
                            glm::vec4 border = unread > 0
                                ? glm::vec4(1.0f, 0.82f, 0.34f, 0.94f)
                                : glm::vec4(pal.restoreBorderIdle, 0.65f);
                            drawRect(_services, {r.x, r.y}, {r.w, r.h}, glm::vec4(pal.restoreBg, unread > 0 ? 0.88f : 0.62f));
                            drawBorder(_services, {r.x, r.y}, {r.w, r.h}, std::max(1.2f, 1.2f * scale), border);
                            std::string label = unread > 0
                                ? ("[HoloChat (" + std::to_string(unread) + ") ^]")
                                : std::string("[HoloChat ^]");
                            font.render(label, glm::vec3(r.x + r.w * 0.5f, r.y + r.h * 0.5f, 0.0f),
                                        unread > 0 ? glm::vec4(1.0f, 0.92f, 0.62f, 0.98f) : glm::vec4(pal.restoreTextIdle, 0.90f),
                                        TextGravity::CenterCenter, _chatUi.headerScale);
                            return;
                        }

                        auto shownLines = log.visible(now, 16);
                        float maxLineAlpha = 0.0f;
                        for (const auto &entry : shownLines) {
                            maxLineAlpha = std::max(maxLineAlpha, entry.alpha);
                        }
                        bool activeWindow = input.isOpen() || _chatHovered || log.pinned() || ((now - _chatHoverLastTime) < 3.5);
                        float chromeAlpha = activeWindow ? 1.0f : std::max(0.22f, maxLineAlpha * 0.85f);

                        // Outer obsidian HoloCom glass frame
                        const auto &panel = _chatUi.panelRect;
                        float borderPx = std::max(1.2f, 1.2f * scale);
                        drawRect(_services, {panel.x, panel.y}, {panel.w, panel.h}, glm::vec4(pal.panelBg, 0.84f * chromeAlpha));
                        drawBorder(_services, {panel.x, panel.y}, {panel.w, panel.h}, borderPx,
                                   input.isOpen()
                                       ? glm::vec4(pal.panelBorderActive, 0.95f)
                                       : glm::vec4(pal.panelBorder, 0.72f * chromeAlpha));

                        // Header bar backdrop + divider
                        const auto &hdr = _chatUi.headerRect;
                        drawRect(_services, {hdr.x, hdr.y}, {hdr.w, hdr.h}, glm::vec4(pal.headerBg, 0.90f * chromeAlpha));
                        drawRect(_services, {hdr.x, hdr.y + hdr.h - borderPx}, {hdr.w, borderPx}, glm::vec4(pal.headerDivider, 0.60f * chromeAlpha));

                        // 6 channel filter pills
                        for (size_t i = 0; i < _chatUi.filterPills.size(); ++i) {
                            auto ch = static_cast<MmoChatChannel>(i);
                            const auto &pr = _chatUi.filterPills[i];
                            bool on = log.isChannelEnabled(ch);
                            glm::vec3 rgb = badgeRgb(ch);
                            drawRect(_services, {pr.x, pr.y}, {pr.w, pr.h},
                                     on ? glm::vec4(rgb * 0.24f, 0.92f * chromeAlpha)
                                        : glm::vec4(pal.pillOffBg, 0.58f * chromeAlpha));
                            drawRect(_services, {pr.x, pr.y + pr.h - 2.0f * borderPx}, {pr.w, 2.0f * borderPx},
                                     on ? glm::vec4(rgb, 0.96f * chromeAlpha)
                                        : glm::vec4(rgb * 0.4f, 0.35f * chromeAlpha));
                            std::string pillLbl = clipLeftToWidth(font, mmoChannelShortLabel(ch), _chatUi.headerScale, pr.w - 4.0f);
                            font.render(pillLbl, glm::vec3(pr.x + pr.w * 0.5f, pr.y + pr.h * 0.47f, 0.0f),
                                        on ? glm::vec4(0.95f, 0.98f, 1.0f, chromeAlpha)
                                           : glm::vec4(pal.pillOffText, 0.70f * chromeAlpha),
                                        TextGravity::CenterCenter, _chatUi.headerScale);
                        }

                        // [All], [Pin], [-] controls
                        bool allOn = (log.channelMask() == kAllMmoChannelsMask);
                        auto drawHdrBtn = [&](const ChatUiRect &r, const char *txt, bool highlighted, glm::vec3 accent) {
                            drawRect(_services, {r.x, r.y}, {r.w, r.h},
                                     highlighted ? glm::vec4(accent * 0.28f, 0.92f * chromeAlpha)
                                                 : glm::vec4(pal.hdrBtnBg, 0.75f * chromeAlpha));
                            drawBorder(_services, {r.x, r.y}, {r.w, r.h}, 1.0f,
                                       highlighted ? glm::vec4(accent, 0.92f * chromeAlpha)
                                                   : glm::vec4(pal.hdrBtnBorder, 0.55f * chromeAlpha));
                            font.render(txt, glm::vec3(r.x + r.w * 0.5f, r.y + r.h * 0.5f, 0.0f),
                                        highlighted ? glm::vec4(1.0f, 0.97f, 0.85f, chromeAlpha)
                                                    : glm::vec4(pal.hdrBtnText, 0.85f * chromeAlpha),
                                        TextGravity::CenterCenter, _chatUi.headerScale);
                        };
                        drawHdrBtn(_chatUi.allPillRect, "All", allOn, pal.hdrAllAccent);
                        drawHdrBtn(_chatUi.pinBtnRect, "Pin", log.pinned(), pal.hdrPinAccent);
                        drawHdrBtn(_chatUi.hideBtnRect, "-", false, glm::vec3(0.85f, 0.45f, 0.45f));

                        // Scrollable wrapped message feed
                        const auto &feed = _chatUi.feedRect;
                        float scrollTrackW = 4.0f * scale;
                        float textMaxW = feed.w - scrollTrackW - 6.0f * scale;
                        std::vector<WrappedRow> wrapped;
                        wrapped.reserve(32);
                        for (const auto &entry : shownLines) {
                            auto rows = wrapChatLine(font, entry, _chatUi.bodyScale, textMaxW);
                            for (auto &row : rows) {
                                wrapped.push_back(std::move(row));
                            }
                        }
                        float cursorY = feed.y + feed.h - 4.0f * scale;
                        for (auto it = wrapped.rbegin(); it != wrapped.rend(); ++it) {
                            if (cursorY - lineHeight < feed.y - 2.0f) {
                                break;
                            }
                            float rowTop = cursorY - lineHeight;
                            float baseY = rowTop + lineHeight * 0.5f;
                            float rowAlpha = (input.isOpen() || _chatHovered || log.pinned()) ? std::max(0.86f, it->alpha) : it->alpha;
                            float x = feed.x + 2.0f * scale;
                            if (!it->prefix.empty()) {
                                font.render(it->prefix, glm::vec3(x, baseY, 0.0f),
                                            glm::vec4(it->prefixRgb, rowAlpha), TextGravity::RightCenter, _chatUi.bodyScale);
                                x += font.measure(it->prefix, _chatUi.bodyScale);
                            }
                            if (!it->sender.empty()) {
                                font.render(it->sender, glm::vec3(x, baseY, 0.0f),
                                            glm::vec4(it->senderRgb, rowAlpha), TextGravity::RightCenter, _chatUi.bodyScale);
                                x += font.measure(it->sender, _chatUi.bodyScale);
                            }
                            if (!it->body.empty()) {
                                font.render(it->body, glm::vec3(x, baseY, 0.0f),
                                            glm::vec4(it->bodyRgb, rowAlpha), TextGravity::RightCenter, _chatUi.bodyScale);
                            }
                            cursorY = rowTop;
                        }

                        // Scrollbar indicator
                        size_t totalFiltered = log.filteredCount();
                        if (totalFiltered > kFeedVisibleRows || log.offset() > 0) {
                            float trackX = feed.x + feed.w - scrollTrackW;
                            drawRect(_services, {trackX, feed.y + 2.0f}, {scrollTrackW, feed.h - 4.0f},
                                     glm::vec4(pal.scrollTrack, 0.55f * chromeAlpha));
                            float ratio = std::clamp(static_cast<float>(kFeedVisibleRows) / static_cast<float>(std::max<size_t>(1, totalFiltered)), 0.14f, 1.0f);
                            float thumbH = (feed.h - 4.0f) * ratio;
                            float maxOff = static_cast<float>(std::max<size_t>(1, totalFiltered > kFeedVisibleRows ? totalFiltered - kFeedVisibleRows : 1));
                            float fracFromBottom = std::clamp(static_cast<float>(log.offset()) / maxOff, 0.0f, 1.0f);
                            float thumbY = (feed.y + feed.h - 2.0f - thumbH) - fracFromBottom * ((feed.h - 4.0f) - thumbH);
                            drawRect(_services, {trackX, thumbY}, {scrollTrackW, thumbH},
                                     glm::vec4(pal.scrollThumb, 0.85f * chromeAlpha));
                        }
                        if (log.offset() > 0) {
                            const auto &nr = _chatUi.scrollNewRect;
                            drawRect(_services, {nr.x, nr.y}, {nr.w, nr.h}, glm::vec4(pal.scrollNewBg, 0.92f));
                            drawBorder(_services, {nr.x, nr.y}, {nr.w, nr.h}, 1.0f, glm::vec4(pal.scrollNewBorder, 0.95f));
                            font.render("v New", glm::vec3(nr.x + nr.w * 0.5f, nr.y + nr.h * 0.5f, 0.0f),
                                        glm::vec4(0.95f, 0.98f, 1.0f, 1.0f), TextGravity::CenterCenter, _chatUi.headerScale);
                        }

                        // Bottom channel selector + input box
                        const auto &sel = _chatUi.channelSelectorRect;
                        glm::vec3 sendRgb = badgeRgb(input.sendChannel());
                        drawRect(_services, {sel.x, sel.y}, {sel.w, sel.h}, glm::vec4(sendRgb * 0.26f, 0.92f * chromeAlpha));
                        drawBorder(_services, {sel.x, sel.y}, {sel.w, sel.h}, borderPx, glm::vec4(sendRgb, 0.90f * chromeAlpha));
                        std::string selLabel = std::string(mmoChannelShortLabel(input.sendChannel())) + " v";
                        font.render(selLabel, glm::vec3(sel.x + sel.w * 0.5f, sel.y + sel.h * 0.5f, 0.0f),
                                    glm::vec4(0.95f, 0.98f, 1.0f, chromeAlpha), TextGravity::CenterCenter, _chatUi.bodyScale);

                        const auto &box = _chatUi.inputBoxRect;
                        drawRect(_services, {box.x, box.y}, {box.w, box.h},
                                 glm::vec4(pal.inputBg, input.isOpen() ? 0.94f : 0.72f * chromeAlpha));
                        drawBorder(_services, {box.x, box.y}, {box.w, box.h}, borderPx,
                                   input.isOpen()
                                       ? glm::vec4(sendRgb, 0.98f)
                                       : glm::vec4(pal.inputBorderIdle, 0.62f * chromeAlpha));

                        float textX = box.x + 7.0f * scale;
                        float textBaseY = box.y + box.h * 0.5f;
                        float textAvail = std::max(40.0f, box.w - 14.0f * scale);
                        if (input.isOpen()) {
                            if (input.text().empty()) {
                                std::string hint = clipLeftToWidth(font, "Type message or /g /pl /l /p /clear /hide", _chatUi.bodyScale, textAvail);
                                font.render(hint, glm::vec3(textX, textBaseY, 0.0f),
                                            glm::vec4(pal.inputHintOpen, 0.72f), TextGravity::RightCenter, _chatUi.bodyScale);
                            }
                            size_t curPos = std::min(input.cursor(), input.text().size());
                            std::string before = input.text().substr(0, curPos);
                            std::string visibleAll = clipRightToWidth(font, input.text(), _chatUi.bodyScale, textAvail);
                            if (visibleAll.size() < input.text().size() && curPos < input.text().size() - visibleAll.size()) {
                                visibleAll = clipLeftToWidth(font, input.text().substr(curPos), _chatUi.bodyScale, textAvail);
                            }
                            // Keep cursor visible inside text box
                            std::string visibleBefore = clipRightToWidth(font, before, _chatUi.bodyScale, textAvail);
                            std::string displayText = visibleAll;
                            if (before.size() == visibleBefore.size()) {
                                displayText = clipLeftToWidth(font, input.text(), _chatUi.bodyScale, textAvail);
                            } else {
                                displayText = clipLeftToWidth(font, visibleBefore + input.text().substr(curPos), _chatUi.bodyScale, textAvail);
                            }
                            if (!displayText.empty()) {
                                font.render(displayText, glm::vec3(textX, textBaseY, 0.0f),
                                            glm::vec4(0.98f, 0.99f, 1.0f, 1.0f), TextGravity::RightCenter, _chatUi.bodyScale);
                            }
                            // Blinking caret at cursor offset
                            bool caretVisible = (static_cast<int>(now * 2.0) % 2) == 0;
                            if (caretVisible) {
                                float caretX = std::min(box.x + box.w - 5.0f * scale, textX + font.measure(visibleBefore, _chatUi.bodyScale));
                                float caretH = std::max(10.0f, lineHeight * 0.72f);
                                drawRect(_services, {caretX, textBaseY - caretH * 0.5f}, {std::max(1.5f, 1.6f * scale), caretH},
                                         glm::vec4(pal.caret, 0.96f));
                            }
                        } else {
                            std::string hint = clipLeftToWidth(font, "Enter or / to type  (Tab channel, Ctrl+H hide)", _chatUi.bodyScale, textAvail);
                            font.render(hint, glm::vec3(textX, textBaseY, 0.0f),
                                        glm::vec4(pal.inputHintIdle, 0.62f * chromeAlpha), TextGravity::RightCenter, _chatUi.bodyScale);
                        }
                    });
                });
            });
        });
    });
}

} // namespace game

} // namespace reone
