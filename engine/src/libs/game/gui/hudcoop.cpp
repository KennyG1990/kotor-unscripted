/* Copyright (c) 2026 The reone project contributors */

// Co-op name tags above each player's character, and presentation-only HUD
// portraits for guest characters (stand-ins, Free Mode guests). Text and flat
// quads in the engine's HUD font plus the creature's own portrait texture, so
// the K1 and K2 layouts share it and it adds nothing to the party table.

#include "reone/game/gui/hud.h"
#include "reone/game/gui/coopnametag.h"

#include "reone/game/coopsession.h"
#include "reone/game/d20/forms.h"
#include "reone/game/d20/spell.h"
#include "reone/game/d20/spells.h"
#include "reone/game/di/services.h"
#include "reone/game/game.h"
#include "reone/game/gui/actionslot.h"
#include "reone/game/object/area.h"
#include "reone/game/object/camera.h"
#include "reone/game/object/creature.h"
#include "reone/game/object/item.h"
#include "reone/game/object/module.h"
#include "reone/game/party.h"
#include "reone/game/quickwheel.h"
#include "reone/graphics/camera.h"
#include "reone/graphics/context.h"
#include "reone/graphics/font.h"
#include "reone/graphics/mesh.h"
#include "reone/graphics/meshregistry.h"
#include "reone/graphics/shaderregistry.h"
#include "reone/graphics/texture.h"
#include "reone/graphics/uniforms.h"
#include "reone/resource/provider/fonts.h"
#include "reone/scene/collision.h"
#include "reone/scene/graphs.h"
#include "reone/scene/node/camera.h"

#include <algorithm>
#include <cmath>

#include <glm/gtc/matrix_transform.hpp>

using namespace reone::graphics;

namespace reone {

namespace game {

namespace {

void fillRect(ServicesView &services, glm::vec2 position, glm::vec2 size, glm::vec4 color) {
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

glm::vec3 tint(uint8_t index) {
    auto c = chatColour(index);
    return glm::vec3(c.r, c.g, c.b);
}

std::vector<std::string> wrapHudText(const Font &font, const std::string &text, float textScale, float maxWidth, size_t maxLines) {
    std::vector<std::string> lines;
    if (text.empty() || maxLines == 0) {
        return lines;
    }
    auto fitWithEllipsis = [&](std::string s) {
        if (font.measure(s, textScale) <= maxWidth) {
            return s;
        }
        while (s.size() > 1 && font.measure(s + "...", textScale) > maxWidth) {
            s.pop_back();
        }
        return s + "...";
    };
    std::vector<std::string> words;
    size_t pos = 0;
    while (pos < text.size()) {
        while (pos < text.size() && (text[pos] == ' ' || text[pos] == '\t' || text[pos] == '\n')) {
            ++pos;
        }
        if (pos >= text.size()) {
            break;
        }
        size_t end = pos;
        while (end < text.size() && text[end] != ' ' && text[end] != '\t' && text[end] != '\n') {
            ++end;
        }
        words.push_back(text.substr(pos, end - pos));
        pos = end;
    }
    if (words.empty()) {
        return lines;
    }
    std::string cur;
    for (size_t i = 0; i < words.size(); ++i) {
        const std::string &w = words[i];
        std::string cand = cur.empty() ? w : (cur + " " + w);
        if (font.measure(cand, textScale) <= maxWidth) {
            cur = std::move(cand);
            continue;
        }
        if (lines.size() + 1 >= maxLines) {
            std::string tail = cur.empty() ? w : cand;
            for (size_t j = i + 1; j < words.size(); ++j) {
                tail += " " + words[j];
            }
            lines.push_back(fitWithEllipsis(std::move(tail)));
            cur.clear();
            break;
        }
        if (cur.empty()) {
            lines.push_back(fitWithEllipsis(w));
        } else {
            lines.push_back(std::move(cur));
            cur = font.measure(w, textScale) <= maxWidth ? w : fitWithEllipsis(w);
        }
    }
    if (!cur.empty() && lines.size() < maxLines) {
        lines.push_back(std::move(cur));
    }
    return lines;
}

bool isNameTagOccludedByWall(
    const scene::ISceneGraph *sceneGraph,
    const glm::vec3 &cameraPos,
    const Object &obj,
    float headHeight = 1.75f) {
    if (!sceneGraph) {
        return false;
    }
    glm::vec3 chest = obj.position() + glm::vec3(0.0f, 0.0f, 1.15f);
    if (glm::distance(cameraPos, chest) <= 0.20f) {
        return false;
    }
    scene::Collision chestCol;
    glm::vec3 chestOrigin = advanceCoopNameTagLosOrigin(cameraPos, chest, 0.15f);
    if (!sceneGraph->testLineOfSight(chestOrigin, chest, chestCol) || chestCol.user == &obj) {
        return false;
    }
    glm::vec3 head = obj.position() + glm::vec3(0.0f, 0.0f, headHeight);
    if (glm::distance(cameraPos, head) <= 0.20f) {
        return false;
    }
    scene::Collision headCol;
    glm::vec3 headOrigin = advanceCoopNameTagLosOrigin(cameraPos, head, 0.15f);
    return sceneGraph->testLineOfSight(headOrigin, head, headCol) && headCol.user != &obj;
}

} // namespace

BossHudLayout computeBossHudLayout(
    const std::string &rawBossName,
    int phase,
    int maxPhase,
    int hp,
    int maxHp,
    float boxW,
    float pad,
    float scale,
    const std::function<float(std::string_view, float)> &measureFn) {
    BossHudLayout out;
    out.innerWidth = std::max(60.0f, boxW - 2.0f * pad);
    out.gutter = std::max(12.0f, 12.0f * scale);

    auto pos = rawBossName.find(" -> ");
    std::string bossPart = pos == std::string::npos ? rawBossName : rawBossName.substr(0, pos);
    std::string targetPart = pos == std::string::npos ? std::string() : rawBossName.substr(pos + 4);

    out.rightLine = "[P" + std::to_string(phase) + "/" + std::to_string(maxPhase) + "] " +
                    std::to_string(hp) + " / " + std::to_string(maxHp);

    float bossScale = scale * 0.92f;
    float rightScale = scale * 0.84f;
    float targetScale = scale * 0.78f;

    auto fitClip = [&](std::string s, float textScale, float maxWidth) {
        if (s.empty() || measureFn(s, textScale) <= maxWidth) {
            return s;
        }
        while (!s.empty() && measureFn(s + "...", textScale) > maxWidth) {
            while (!s.empty() && (static_cast<unsigned char>(s.back()) & 0xC0) == 0x80) {
                s.pop_back();
            }
            if (!s.empty()) {
                s.pop_back();
            }
        }
        while (!s.empty() && s.back() == ' ') {
            s.pop_back();
        }
        if (s.empty()) {
            return measureFn("...", textScale) <= maxWidth ? std::string("...") : std::string();
        }
        return s + "...";
    };

    out.rightWidth = measureFn(out.rightLine, rightScale);
    float maxBossW = std::max(24.0f, out.innerWidth - out.rightWidth - out.gutter);
    out.bossLine = fitClip(std::move(bossPart), bossScale, maxBossW);
    out.bossWidth = measureFn(out.bossLine, bossScale);

    if (!targetPart.empty()) {
        out.targetLine = fitClip("Target: " + targetPart, targetScale, out.innerWidth);
        out.targetWidth = measureFn(out.targetLine, targetScale);
    }
    return out;
}

bool HUD::coopOverlaysShown() const {
    auto *coop = _game.coop();
    if (!coop || !_game.coopNameTags()) {
        return false;
    }
    // Hidden in conversations, cutscenes (a scripted camera), movies and minigames.
    if (_game.currentScreen() != Game::Screen::InGame || _game.isMoviePlaying() || _game.miniGame()) {
        return false;
    }
    auto camera = _game.cameraType();
    return camera == CameraType::ThirdPerson || camera == CameraType::FirstPerson;
}

void HUD::renderCoopNameTags(std::vector<conditionlayout::Box> *bounds) {
    _coopPortraits.clear();
    if (!coopOverlaysShown()) {
        return;
    }
    auto *coop = _game.coop();
    auto presences = coop->presences();
    if (presences.empty()) {
        return;
    }
    const auto &options = _game.options().graphics;
    std::string fontResRef(options.width > 1279 ? "fnt_d16x16b" : "fnt_d16x16a");
    if (!_guestListFont) {
        _guestListFont = _services.resource.fonts.get(fontResRef);
    }
    if (!_guestListFont) {
        return;
    }
    auto &font = *_guestListFont;
    float scale = std::min(options.width / 800.0f, options.height / 600.0f) * options.guiScale * options.guiTextScale;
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
    _services.graphics.context.withBlendMode(BlendMode::Normal, [&]() {
        if (!graphicsCamera) {
            return;
        }
        glm::vec4 viewport(0.0f, 0.0f, 1.0f, 1.0f);
        float pad = 4.0f * scale;
        float lineHeight = font.height() * scale * 1.2f;
        auto reserve = [bounds](float x, float y, float width, float height) {
            if (bounds) {
                bounds->push_back({x - width * 0.5f, y - height * 0.5f, x + width * 0.5f, y + height * 0.5f});
            }
        };
        const auto &mmoHud = coop->mmoHudState();
        std::set<uint32_t> partyLocalIds;
        std::set<uint32_t> pvpLocalIds;
        uint32_t carrierLocalId = mmoHud.carrierHostId ? coop->resolveLocalEntityId(mmoHud.carrierHostId) : 0;
        for (uint32_t hid : mmoHud.partyHostIds) {
            partyLocalIds.insert(coop->resolveLocalEntityId(hid));
        }
        for (uint32_t hid : mmoHud.pvpHostileHostIds) {
            pvpLocalIds.insert(coop->resolveLocalEntityId(hid));
        }

        auto module = _game.module();
        auto area = module ? module->area() : nullptr;
        const scene::ISceneGraph *sceneGraph = area ? &_services.scene.graphs.get(kSceneMain) : nullptr;
        std::shared_ptr<Object> selectedObj = area ? area->selectedObject() : nullptr;
        std::shared_ptr<Object> hoveredObj = area ? area->hilightedObject() : nullptr;

        auto leader = _game.party().getLeader();
        const auto &reviveChannels = coop->activeReviveChannels();

        struct PendingNameTag {
            const CoopSession::Presence *presence {nullptr};
            uint32_t cid {0};
            bool isPvp {false};
            bool isRevivable {false};
            bool isParty {false};
            bool isCarrier {false};
            std::string displayName;
            glm::vec3 nameColor {1.0f};
            float width {0.0f};
        };
        std::vector<PendingNameTag> pending;
        std::vector<CoopNameTagLayoutItem> layoutItems;
        pending.reserve(presences.size());
        layoutItems.reserve(presences.size());

        for (const auto &presence : presences) {
            if (!presence.object) {
                continue;
            }
            const auto &obj = *presence.object;
            auto *creaturePtr = dynamic_cast<const Creature *>(presence.object.get());
            uint32_t cid = obj.id();
            bool isPvp = pvpLocalIds.count(cid) > 0;
            bool isDead = obj.isDead() || (creaturePtr && creaturePtr->isReplicaDowned());
            bool isRevivable = isDead && !isPvp && creaturePtr && coop->isRevivableCoopAlly(*creaturePtr);
            if (!obj.visible() || (isDead && !isRevivable)) {
                continue;
            }
            bool isLeader = (leader && leader.get() == &obj);
            if (!isLeader && !isRevivable && isNameTagOccludedByWall(sceneGraph, graphicsCamera->position(), obj)) {
                continue;
            }
            auto proj = projectCoopNameTag(
                obj.position(),
                isRevivable ? 1.35f : 1.9f,
                isRevivable ? 0.45f : 1.0f,
                !isLeader,
                graphicsCamera->position(),
                graphicsCamera->forward(),
                graphicsCamera->view(),
                graphicsCamera->projection(),
                static_cast<float>(options.width),
                static_cast<float>(options.height),
                40.0f);
            if (!proj.visible) {
                continue;
            }
            bool isParty = partyLocalIds.count(cid) > 0;
            bool isCarrier = (carrierLocalId != 0 && cid == carrierLocalId);
            std::string displayName = presence.name;
            glm::vec3 nameColor = tint(presence.colour);
            if (isRevivable) {
                displayName = "[DOWNED] " + displayName;
                nameColor = glm::vec3(1.0f, 0.42f, 0.42f);
            } else if (isPvp) {
                displayName = "[PVP] " + displayName;
                nameColor = glm::vec3(1.0f, 0.34f, 0.34f);
            } else if (isParty) {
                displayName = "[PARTY] " + displayName;
            }
            float width = font.measure(displayName, scale);
            bool isSelected = (selectedObj && selectedObj.get() == &obj);
            bool isHovered = (hoveredObj && hoveredObj.get() == &obj);
            int priority = (isSelected || isHovered) ? 4 : ((isRevivable || isLeader) ? 3 : (isPvp ? 2 : (isParty ? 1 : 0)));
            size_t itemIdx = pending.size();
            pending.push_back({&presence, cid, isPvp, isRevivable, isParty, isCarrier, std::move(displayName), nameColor, width});
            layoutItems.push_back({itemIdx, proj.screenX, proj.screenY, width + 2.0f * pad, lineHeight, proj.distance, priority, false});
        }

        resolveCoopNameTagOverlaps(
            layoutItems,
            static_cast<float>(options.width),
            static_cast<float>(options.height));

        for (size_t i = 0; i < pending.size(); ++i) {
            if (layoutItems[i].suppressed) {
                continue;
            }
            const auto &tagItem = pending[i];
            const auto &presence = *tagItem.presence;
            const auto &obj = *presence.object;
            uint32_t cid = tagItem.cid;
            bool isPvp = tagItem.isPvp;
            bool isRevivable = tagItem.isRevivable;
            bool isCarrier = tagItem.isCarrier;
            float x = layoutItems[i].screenX;
            float y = layoutItems[i].screenY;
            float width = tagItem.width;
            const std::string &displayName = tagItem.displayName;
            glm::vec3 nameColor = tagItem.nameColor;
            reserve(x, y, width + 2.0f * pad, lineHeight);
            glm::vec4 bg = (isRevivable || isPvp) ? glm::vec4(0.32f, 0.04f, 0.06f, 0.86f) : glm::vec4(0.0f, 0.0f, 0.0f, 0.55f);
            fillRect(_services, {x - width * 0.5f - pad, y - lineHeight * 0.5f}, {width + 2.0f * pad, lineHeight}, bg);
            font.render(displayName, glm::vec3(x, y, 0.0f), glm::vec4(nameColor, 1.0f), TextGravity::CenterCenter, scale);
            if (isRevivable) {
                const CoopSession::ClientReviveChannel *activeRevive = nullptr;
                for (const auto &ch : reviveChannels) {
                    if (coop->resolveLocalEntityId(ch.targetHostId) == cid || ch.targetHostId == cid) {
                        activeRevive = &ch;
                        break;
                    }
                }
                if (activeRevive) {
                    int pct = std::clamp(static_cast<int>(std::round(activeRevive->progress * 100.0f)), 0, 100);
                    std::string rTag = "REVIVING " + presence.name + " " + std::to_string(pct) + "%";
                    float rw = std::max(148.0f * scale, font.measure(rTag, scale * 0.86f) + 2.0f * pad);
                    float ry = y + lineHeight * 0.9f;
                    float barH = 6.0f * scale;
                    reserve(x, ry + barH * 0.5f, rw, lineHeight + barH + 8.0f * scale);
                    fillRect(_services, {x - rw * 0.5f, ry - lineHeight * 0.48f}, {rw, lineHeight + barH + 3.0f * scale},
                             glm::vec4(0.04f, 0.16f, 0.12f, 0.90f));
                    font.render(rTag, glm::vec3(x, ry - 1.0f * scale, 0.0f), glm::vec4(0.42f, 1.0f, 0.72f, 1.0f),
                                TextGravity::CenterCenter, scale * 0.86f);
                    float bx = x - rw * 0.5f + pad * 0.5f;
                    float bw = rw - pad;
                    float by = ry + lineHeight * 0.42f;
                    fillRect(_services, {bx, by}, {bw, barH}, glm::vec4(0.0f, 0.0f, 0.0f, 0.85f));
                    fillRect(_services, {bx, by}, {bw * std::clamp(activeRevive->progress, 0.0f, 1.0f), barH},
                             glm::vec4(0.28f, 0.95f, 0.62f, 1.0f));
                } else if (leader && !leader->isDead() && leader->id() != cid) {
                    float dist = glm::distance(glm::vec2(leader->position().x, leader->position().y),
                                               glm::vec2(obj.position().x, obj.position().y));
                    if (dist <= 10.0f) {
                        bool inRange = dist <= 2.6f;
                        std::string hint = inRange ? "HOLD [E] REVIVE" : "MOVE CLOSER [E] REVIVE";
                        float hw = font.measure(hint, scale * 0.82f) + 2.0f * pad;
                        float hy = y + lineHeight * 0.85f;
                        reserve(x, hy, hw + 3.0f, lineHeight + 3.0f);
                        glm::vec4 borderCol = inRange ? glm::vec4(0.24f, 0.92f, 0.54f, 0.92f)
                                                      : glm::vec4(0.95f, 0.72f, 0.22f, 0.92f);
                        glm::vec4 textCol = inRange ? glm::vec4(0.48f, 1.0f, 0.68f, 1.0f)
                                                    : glm::vec4(1.0f, 0.84f, 0.36f, 1.0f);
                        fillRect(_services, {x - hw * 0.5f - 1.5f, hy - lineHeight * 0.44f - 1.5f},
                                 {hw + 3.0f, lineHeight * 0.88f + 3.0f}, borderCol);
                        fillRect(_services, {x - hw * 0.5f, hy - lineHeight * 0.44f},
                                 {hw, lineHeight * 0.88f}, glm::vec4(0.06f, 0.08f, 0.12f, 0.88f));
                        font.render(hint, glm::vec3(x, hy, 0.0f), textCol, TextGravity::CenterCenter, scale * 0.82f);
                    }
                }
            } else if (isCarrier) {
                std::string crown = "[HOLOCRON CARRIER]";
                float cw = font.measure(crown, scale * 0.85f);
                float cy = y - lineHeight * 1.1f;
                reserve(x, cy, cw + 2.0f * pad, lineHeight);
                fillRect(_services, {x - cw * 0.5f - pad, cy - lineHeight * 0.45f}, {cw + 2.0f * pad, lineHeight * 0.9f},
                         glm::vec4(0.24f, 0.16f, 0.02f, 0.82f));
                font.render(crown, glm::vec3(x, cy, 0.0f), glm::vec4(1.0f, 0.84f, 0.24f, 1.0f), TextGravity::CenterCenter, scale * 0.85f);
            }
        }

        // 3D Force Combo Primer countdown indicators over primed targets
        for (const auto &primer : mmoHud.primers) {
            if (primer.secondsLeft <= 0.05f || primer.hostTargetId == 0) {
                continue;
            }
            uint32_t localId = coop->resolveLocalEntityId(primer.hostTargetId);
            auto obj = _game.getObjectById(localId);
            auto *creature = obj ? dynamic_cast<Creature *>(obj.get()) : nullptr;
            if (!creature || !creature->visible() || creature->isDead()) {
                continue;
            }
            if (isNameTagOccludedByWall(sceneGraph, graphicsCamera->position(), *creature, 2.38f)) {
                continue;
            }
            auto proj = projectCoopNameTag(
                creature->position(),
                2.38f,
                1.0f,
                false,
                graphicsCamera->position(),
                graphicsCamera->forward(),
                graphicsCamera->view(),
                graphicsCamera->projection(),
                static_cast<float>(options.width),
                static_cast<float>(options.height),
                45.0f);
            if (!proj.visible) {
                continue;
            }
            std::string tag = "[PRIMER: " + primer.label + " - DETONATE!]";
            float pw = std::max(150.0f * scale, font.measure(tag, scale * 0.88f) + 2.0f * pad);
            float barH = 4.0f * scale;
            float totalH = lineHeight + barH + 6.0f * scale;
            float minX = pw * 0.5f + 8.0f;
            float maxX = static_cast<float>(options.width) - pw * 0.5f - 8.0f;
            float minY = totalH * 0.5f + 24.0f;
            float maxY = static_cast<float>(options.height) - totalH * 0.5f - 48.0f;
            float x = (minX <= maxX) ? std::clamp(proj.screenX, minX, maxX) : (static_cast<float>(options.width) * 0.5f);
            float y = (minY <= maxY) ? std::clamp(proj.screenY, minY, maxY) : (static_cast<float>(options.height) * 0.5f);
            reserve(x, y + barH * 0.5f, pw, totalH);
            fillRect(_services, {x - pw * 0.5f, y - lineHeight * 0.52f}, {pw, lineHeight + barH + 2.0f * scale},
                     glm::vec4(0.04f, 0.12f, 0.20f, 0.88f));
            font.render(tag, glm::vec3(x, y - 2.0f * scale, 0.0f), glm::vec4(0.38f, 0.94f, 1.0f, 1.0f),
                        TextGravity::CenterCenter, scale * 0.88f);
            float frac = std::clamp(primer.secondsLeft / 5.0f, 0.0f, 1.0f);
            fillRect(_services, {x - pw * 0.5f + 2.0f * scale, y + lineHeight * 0.42f},
                     {(pw - 4.0f * scale) * frac, barH}, glm::vec4(1.0f, 0.82f, 0.22f, 1.0f));
        }
    });

    std::vector<PortraitSource> sources;
    for (const auto &presence : presences) {
        if (presence.outsideParty && !presence.own) {
            if (auto creature = std::dynamic_pointer_cast<Creature>(presence.object)) {
                if (_seatedGuestIds.count(creature->id()) > 0) {
                    continue; // in a party portrait already (partyseats.h); its name tag stays
                }
                sources.push_back({std::move(creature), presence.name, presence.colour});
            }
        }
    }
    renderCoopPortraits(sources, scale);
}

void HUD::renderCoopPortraits(const std::vector<PortraitSource> &sources, float scale) {
    const auto &options = _game.options().graphics;
    auto &font = *_guestListFont;
    float size = 52.0f * scale;
    float gap = 6.0f * scale;
    float right = static_cast<float>(options.width) - 12.0f * scale;
    float top = 12.0f * scale;
    if (_controls.LBL_MAPVIEW) {
        const auto &extent = _controls.LBL_MAPVIEW->extent();
        right = static_cast<float>(_gui->controlOffset().x + extent.left + extent.width);
        top = static_cast<float>(_gui->controlOffset().y + extent.top + extent.height) + 8.0f * scale;
        // The Free Mode guest list is drawn first.
        auto *coop = _game.coop();
        if (coop && coop->freeMode()) {
            // Less the guests a party portrait shows: the list skips their lines.
            size_t listed = coop->guestList().size();
            listed -= std::min(listed, _seatedGuestNames.size());
            top += static_cast<float>(listed) * font.height() * scale * 1.15f;
        }
    }
    float x = right - size;
    float y = top;
    float labelHeight = font.height() * scale * 1.6f;
    for (const auto &presence : sources) {
        const auto &creature = presence.creature;
        _coopPortraits.push_back({creature, glm::vec4(x - 4.0f * scale, y - 4.0f * scale, size + 8.0f * scale, size + 12.0f * scale + labelHeight)});
        auto status = memberStatus(_services.resource.twoDas, *creature);
        float share = creature->maxHitPoints() > 0 ? std::clamp(static_cast<float>(creature->currentHitPoints()) / creature->maxHitPoints(), 0.0f, 1.0f) : 0.0f;
        bool selected = _game.module() && _game.module()->area() && _game.module()->area()->selectedObject() == creature;
        glm::vec3 colour = tint(presence.colour);
        _services.graphics.context.withBlendMode(BlendMode::Normal, [&]() {
            // Frame in the player's colour (white when selected), then the portrait.
            float frame = (selected ? 3.0f : 2.0f) * scale;
            fillRect(_services, {x - frame, y - frame}, {size + 2.0f * frame, size + 2.0f * frame}, selected ? glm::vec4(1.0f) : glm::vec4(colour, 1.0f));
            fillRect(_services, {x, y}, {size, size}, glm::vec4(0.0f, 0.0f, 0.0f, 1.0f));
            if (auto portrait = creature->portrait()) {
                _services.graphics.context.bindTexture(*portrait);
                glm::mat4 transform(1.0f);
                transform = glm::translate(transform, glm::vec3(x, y, 0.0f));
                transform = glm::scale(transform, glm::vec3(size, size, 1.0f));
                _services.graphics.uniforms.setLocals([transform](auto &locals) {
                    locals.reset();
                    locals.model = transform;
                });
                _services.graphics.context.useProgram(_services.graphics.shaderRegistry.get(ShaderProgramId::mvpTexture));
                _services.graphics.meshRegistry.get(MeshName::quad).draw(_services.graphics.statistic);
            }
            // Status markers: down darkens it red; chips for cannot-act, effects and combat.
            if (status.down) {
                fillRect(_services, {x, y}, {size, size}, glm::vec4(0.6f, 0.0f, 0.0f, 0.55f));
            }
            float chip = 8.0f * scale;
            if (status.debilitated) {
                fillRect(_services, {x, y}, {chip, chip}, glm::vec4(1.0f, 0.85f, 0.2f, 1.0f));
            }
            if (status.helped) {
                fillRect(_services, {x + size - chip, y}, {chip, chip}, glm::vec4(0.3f, 0.8f, 1.0f, 1.0f));
            }
            if (status.hindered) {
                fillRect(_services, {x + size - chip, y + chip + scale}, {chip, chip}, glm::vec4(1.0f, 0.3f, 0.3f, 1.0f));
            }
            if (creature->isInCombat()) {
                fillRect(_services, {x, y + size - chip}, {chip, chip}, glm::vec4(1.0f, 0.5f, 0.1f, 1.0f));
            }
            // Health bar + Force Point bar under it, then the name.
            float barTop = y + size + 2.0f * scale;
            float barHeight = 5.0f * scale;
            float fpHeight = 4.0f * scale;
            glm::vec4 bar = share > 0.5f ? glm::vec4(0.3f, 0.85f, 0.3f, 1.0f) : share > 0.25f ? glm::vec4(0.95f, 0.8f, 0.2f, 1.0f) : glm::vec4(0.9f, 0.25f, 0.2f, 1.0f);
            fillRect(_services, {x, barTop}, {size, barHeight}, glm::vec4(0.0f, 0.0f, 0.0f, 0.7f));
            fillRect(_services, {x, barTop}, {size * share, barHeight}, bar);

            int curFp = creature->currentForce();
            int maxFp = creature->maxForcePoints();
            if (auto *hudCoop = _game.coop()) {
                for (const auto &[hid, fpair] : hudCoop->mmoHudState().fpByHostId) {
                    if (hudCoop->resolveLocalEntityId(hid) == creature->id()) {
                        curFp = fpair.first;
                        maxFp = fpair.second;
                        break;
                    }
                }
            }
            float nameYOffset = barTop + barHeight;
            if (maxFp > 0) {
                float fpTop = barTop + barHeight + 1.5f * scale;
                float fpShare = std::clamp(static_cast<float>(curFp) / static_cast<float>(maxFp), 0.0f, 1.0f);
                fillRect(_services, {x, fpTop}, {size, fpHeight}, glm::vec4(0.0f, 0.0f, 0.0f, 0.7f));
                fillRect(_services, {x, fpTop}, {size * fpShare, fpHeight}, glm::vec4(0.22f, 0.62f, 1.0f, 1.0f));
                nameYOffset = fpTop + fpHeight;
            }
            font.render(presence.name, glm::vec3(x + size * 0.5f, nameYOffset + font.height() * scale * 0.7f, 0.0f), glm::vec4(colour, 1.0f),
                        TextGravity::CenterCenter, scale);
        });
        y += size + gap + 11.0f * scale + labelHeight;
    }
}

bool HUD::handleCoopPortraitClick(const input::Event &event) {
    if (event.type != input::EventType::MouseButtonDown || event.button.button != input::MouseButton::Left || _coopPortraits.empty()) {
        return false;
    }
    auto module = _game.module();
    if (!module || !module->area()) {
        return false;
    }
    for (const auto &entry : _coopPortraits) {
        const auto &r = entry.rect;
        if (event.button.x >= r.x && event.button.x <= r.x + r.z && event.button.y >= r.y && event.button.y <= r.y + r.w) {
            // Selecting it targets it like any creature clicked in the world.
            module->area()->selectObject(entry.creature);
            return true;
        }
    }
    return false;
}

float HUD::mmoSidePanelTopY(float panelX, float panelW, float scale, float screenHeight) const {
    float topY = 14.0f * scale;
    if (!_gui) {
        return topY;
    }
    const auto &offset = _gui->controlOffset();
    float bandLeft = panelX - 8.0f * scale;
    float bandRight = panelX + panelW + 8.0f * scale;
    const gui::Control *topStrip[] = {
        _controls.LBL_MENUBG.get(),
        _controls.BTN_EQU.get(),
        _controls.BTN_INV.get(),
        _controls.BTN_CHAR.get(),
        _controls.BTN_ABI.get(),
        _controls.BTN_MSG.get(),
        _controls.BTN_JOU.get(),
        _controls.BTN_MAP.get(),
        _controls.BTN_OPT.get(),
        _controls.BTN_MINIMAP.get(),
        _controls.LBL_MOULDING1.get(),
        _controls.LBL_MOULDING2.get(),
        _controls.LBL_MOULDING3.get(),
    };
    for (const auto *ctrl : topStrip) {
        if (!ctrl) {
            continue;
        }
        const auto &ext = ctrl->extent();
        if (ext.width <= 0 || ext.height <= 0) {
            continue;
        }
        float ctrlLeft = static_cast<float>(offset.x + ext.left);
        float ctrlRight = ctrlLeft + static_cast<float>(ext.width);
        float ctrlTop = static_cast<float>(offset.y + ext.top);
        float ctrlBottom = ctrlTop + static_cast<float>(ext.height);
        if (ctrlBottom > 0.0f && ctrlTop < screenHeight * 0.35f &&
            ctrlRight > bandLeft && ctrlLeft < bandRight) {
            topY = std::max(topY, ctrlBottom + 10.0f * scale);
        }
    }
    return topY;
}

void HUD::renderMmoHudOverlays() {
    auto *coop = _game.coop();
    if (!coopOverlaysShown() || !coop || !coop->mmoHudState().active) {
        return;
    }
    const auto &hudState = coop->mmoHudState();
    const auto &options = _game.options().graphics;
    std::string fontResRef(options.width > 1279 ? "fnt_d16x16b" : "fnt_d16x16a");
    if (!_guestListFont) {
        _guestListFont = _services.resource.fonts.get(fontResRef);
    }
    if (!_guestListFont) {
        return;
    }
    auto &font = *_guestListFont;
    float scale = std::clamp(std::min(options.width / 800.0f, options.height / 600.0f) * options.guiScale * options.guiTextScale, 0.85f, 3.2f);
    float pad = 8.0f * scale;

    _services.graphics.uniforms.setGlobals([&options](auto &globals) {
        globals.reset();
        globals.projection = glm::ortho(0.0f, static_cast<float>(options.width), static_cast<float>(options.height), 0.0f, 0.0f, 100.0f);
        globals.projectionInv = glm::inverse(globals.projection);
    });
    _services.graphics.context.withViewport({0, 0, options.width, options.height}, [&]() {
        _services.graphics.context.withDepthTestMode(DepthTestMode::None, [&]() {
            _services.graphics.context.withDepthMask(false, [&]() {
                _services.graphics.context.withFaceCullMode(FaceCullMode::None, [&]() {
                    _services.graphics.context.withBlendMode(BlendMode::Normal, [&]() {
                        // 1. Top-Center Raid Boss & Force Ward Shield Frame
                        if (hudState.bossActive && !hudState.bossName.empty()) {
                            float boxW = std::clamp(410.0f * scale, 280.0f, static_cast<float>(options.width) * 0.46f);
                            auto layout = computeBossHudLayout(
                                hudState.bossName,
                                hudState.bossPhase,
                                hudState.bossMaxPhase,
                                hudState.bossHp,
                                hudState.bossMaxHp,
                                boxW,
                                pad,
                                scale,
                                [&font](std::string_view text, float s) { return font.measure(text, s); });
                            bool hasTarget = !layout.targetLine.empty();
                            float baseH = (hudState.bossWardActive ? 68.0f : 44.0f) + (hasTarget ? 14.0f : 0.0f);
                            float boxH = baseH * scale;
                            float boxX = (static_cast<float>(options.width) - boxW) * 0.5f;
                            float boxY = 12.0f * scale;
                            float borderPx = std::max(1.5f, 1.5f * scale);
                            glm::vec4 frameBorder = hudState.bossWardActive
                                                        ? glm::vec4(0.32f, 0.88f, 1.0f, 0.96f)
                                                        : glm::vec4(0.88f, 0.24f, 0.24f, 0.94f);
                            fillRect(_services, {boxX - borderPx, boxY - borderPx}, {boxW + 2.0f * borderPx, boxH + 2.0f * borderPx}, frameBorder);
                            fillRect(_services, {boxX, boxY}, {boxW, boxH}, glm::vec4(0.05f, 0.06f, 0.11f, 0.90f));

                            if (!layout.bossLine.empty()) {
                                font.render(layout.bossLine, glm::vec3(boxX + pad, boxY + 12.0f * scale, 0.0f),
                                            glm::vec4(1.0f, 0.86f, 0.42f, 1.0f), TextGravity::RightCenter, scale * 0.92f);
                            }
                            font.render(layout.rightLine, glm::vec3(boxX + boxW - pad, boxY + 12.0f * scale, 0.0f),
                                        glm::vec4(0.95f, 0.96f, 1.0f, 1.0f), TextGravity::LeftCenter, scale * 0.84f);
                            if (hasTarget) {
                                font.render(layout.targetLine, glm::vec3(boxX + pad, boxY + 26.0f * scale, 0.0f),
                                            glm::vec4(1.0f, 0.78f, 0.56f, 1.0f), TextGravity::RightCenter, scale * 0.78f);
                            }

                            float hpShare = std::clamp(static_cast<float>(hudState.bossHp) / static_cast<float>(std::max(1, hudState.bossMaxHp)), 0.0f, 1.0f);
                            float barW = boxW - 2.0f * pad;
                            float barY = boxY + (hasTarget ? 37.0f : 24.0f) * scale;
                            float barH = 11.0f * scale;
                            fillRect(_services, {boxX + pad, barY}, {barW, barH}, glm::vec4(0.0f, 0.0f, 0.0f, 0.80f));
                            fillRect(_services, {boxX + pad, barY}, {barW * hpShare, barH}, glm::vec4(0.86f, 0.16f, 0.18f, 1.0f));

                            if (hudState.bossWardActive) {
                                float wardY = barY + barH + 5.0f * scale;
                                float wardH = 8.0f * scale;
                                fillRect(_services, {boxX + pad, wardY}, {barW, wardH}, glm::vec4(0.06f, 0.14f, 0.24f, 0.95f));
                                fillRect(_services, {boxX + pad + 1.0f, wardY + 1.0f}, {barW - 2.0f, std::max(2.0f, wardH - 2.0f)},
                                         glm::vec4(0.28f, 0.86f, 1.0f, 0.96f));
                                font.render("FORCE WARD (80% DR) - 2P COMBO OR GRENADE!",
                                            glm::vec3(boxX + boxW * 0.5f, wardY + wardH + 9.0f * scale, 0.0f),
                                            glm::vec4(0.42f, 0.95f, 1.0f, 1.0f), TextGravity::CenterCenter, scale * 0.78f);
                            }
                        }

                        // 2. Sanctuary Badge & Objective Tracker (docked on opposite top corner from LBL_MAPVIEW)
                        bool minimapLeft = _controls.LBL_MAPVIEW &&
                                           (_gui->controlOffset().x + _controls.LBL_MAPVIEW->extent().left) < (static_cast<float>(options.width) * 0.4f);
                        float panelW = std::clamp(310.0f * scale, 210.0f, static_cast<float>(options.width) * 0.26f);
                        float panelX = minimapLeft ? (static_cast<float>(options.width) - panelW - 14.0f * scale) : (14.0f * scale);
                        float curY = mmoSidePanelTopY(panelX, panelW, scale, static_cast<float>(options.height));

                        if (hudState.inSanctuary) {
                            std::string sBadge = "[SANCTUARY - SAFE ZONE]";
                            float sh = 24.0f * scale;
                            fillRect(_services, {panelX - 1.5f, curY - 1.5f}, {panelW + 3.0f, sh + 3.0f}, glm::vec4(0.22f, 0.86f, 0.48f, 0.95f));
                            fillRect(_services, {panelX, curY}, {panelW, sh}, glm::vec4(0.04f, 0.16f, 0.10f, 0.88f));
                            font.render(sBadge, glm::vec3(panelX + panelW * 0.5f, curY + sh * 0.5f, 0.0f),
                                        glm::vec4(0.42f, 1.0f, 0.62f, 1.0f), TextGravity::CenterCenter, scale * 0.88f);
                            curY += sh + 6.0f * scale;
                        }

                        if (!hudState.objectiveTitle.empty()) {
                            float innerW = std::max(80.0f, panelW - 2.0f * pad);
                            float titleScale = scale * 0.86f;
                            float detailScale = scale * 0.78f;
                            auto titleLines = wrapHudText(font, hudState.objectiveTitle, titleScale, innerW, 2);
                            auto detailLines = wrapHudText(font, hudState.objectiveDetail, detailScale, innerW, 3);
                            float titleLineH = std::max(14.0f * scale, font.height() * titleScale * 1.15f);
                            float detailLineH = std::max(13.0f * scale, font.height() * detailScale * 1.15f);
                            float oh = 10.0f * scale +
                                       static_cast<float>(titleLines.size()) * titleLineH +
                                       (detailLines.empty() ? 0.0f : (3.0f * scale + static_cast<float>(detailLines.size()) * detailLineH));
                            fillRect(_services, {panelX - 1.5f, curY - 1.5f}, {panelW + 3.0f, oh + 3.0f}, glm::vec4(0.25f, 0.64f, 0.96f, 0.88f));
                            fillRect(_services, {panelX, curY}, {panelW, oh}, glm::vec4(0.04f, 0.07f, 0.14f, 0.86f));
                            float lineY = curY + 6.0f * scale + titleLineH * 0.5f;
                            for (const auto &ln : titleLines) {
                                font.render(ln, glm::vec3(panelX + pad, lineY, 0.0f),
                                            glm::vec4(1.0f, 0.84f, 0.32f, 1.0f), TextGravity::RightCenter, titleScale);
                                lineY += titleLineH;
                            }
                            if (!detailLines.empty()) {
                                lineY += 2.0f * scale;
                                for (const auto &ln : detailLines) {
                                    font.render(ln, glm::vec3(panelX + pad, lineY, 0.0f),
                                                glm::vec4(0.90f, 0.95f, 1.0f, 1.0f), TextGravity::RightCenter, detailScale);
                                    lineY += detailLineH;
                                }
                            }
                        }
                    });
                });
            });
        });
    });
}

void HUD::renderQuickWheel() {
    if (graphics::isNoGpuMode() || _game.currentScreen() != Game::Screen::InGame ||
        _game.isMoviePlaying() || _game.miniGame()) {
        return;
    }
    auto camera = _game.cameraType();
    if (camera != CameraType::ThirdPerson && camera != CameraType::FirstPerson) {
        return;
    }
    auto leader = _game.party().getLeader();
    if (!leader || !_game.quickWheel().isOpen()) {
        return;
    }

    const auto &options = _game.options().graphics;
    std::string fontResRef(options.width > 1279 ? "fnt_d16x16b" : "fnt_d16x16a");
    if (!_guestListFont) {
        _guestListFont = _services.resource.fonts.get(fontResRef);
    }
    if (!_guestListFont) {
        return;
    }
    auto &font = *_guestListFont;
    float scale = std::clamp(std::min(options.width / 800.0f, options.height / 600.0f) * options.guiScale * options.guiTextScale, 0.85f, 3.0f);

    _services.graphics.uniforms.setGlobals([&options](auto &globals) {
        globals.reset();
        globals.projection = glm::ortho(0.0f, static_cast<float>(options.width), static_cast<float>(options.height), 0.0f, 0.0f, 100.0f);
        globals.projectionInv = glm::inverse(globals.projection);
    });
    _services.graphics.context.withViewport({0, 0, options.width, options.height}, [&]() {
        _services.graphics.context.withDepthTestMode(DepthTestMode::None, [&]() {
            _services.graphics.context.withDepthMask(false, [&]() {
                _services.graphics.context.withFaceCullMode(FaceCullMode::None, [&]() {
                    _services.graphics.context.withBlendMode(BlendMode::Normal, [&]() {
                        // The Quick-Pin radial wheel (hold overlay).
                        {
                            _game.ensureQuickWheelLoaded();
                            auto slots = _game.quickWheel().resolve(_game, *leader);
                            glm::vec2 center = _game.quickWheel().center();
                            if (center.x <= 1.0f && center.y <= 1.0f) {
                                center = {static_cast<float>(options.width) * 0.5f, static_cast<float>(options.height) * 0.5f};
                            }
                            float radius = 140.0f * scale;
                            float cardW = 84.0f * scale;
                            float cardH = 72.0f * scale;
                            float iconSize = 28.0f * scale;
                            int selected = _game.quickWheel().selectedSlot();

                            // Center hub readout
                            float hubW = 148.0f * scale;
                            float hubH = 66.0f * scale;
                            float hubX = center.x - hubW * 0.5f;
                            float hubY = center.y - hubH * 0.5f;
                            fillRect(_services, {hubX - 2.0f, hubY - 2.0f}, {hubW + 4.0f, hubH + 4.0f},
                                     glm::vec4(0.32f, 0.72f, 0.96f, 0.92f));
                            fillRect(_services, {hubX, hubY}, {hubW, hubH}, glm::vec4(0.04f, 0.06f, 0.11f, 0.92f));
                            std::string hubTitle = "QUICK WHEEL";
                            std::string hubSub = "Hover or Wheel | Esc cancel";
                            if (selected >= 0 && selected < static_cast<int>(kQuickWheelSlots)) {
                                const auto &sel = slots[static_cast<size_t>(selected)];
                                if (!sel.resref.empty()) {
                                    std::string trimmed = sel.label;
                                    if (trimmed.size() > 18) {
                                        trimmed = trimmed.substr(0, 16) + "..";
                                    }
                                    hubTitle = trimmed;
                                    hubSub = sel.available ? ("Use (x" + std::to_string(sel.stackCount) + ")") : "DEPLETED (0)";
                                } else {
                                    hubTitle = "Slot " + std::to_string(selected + 1) + ": Empty";
                                    hubSub = "Use quickwheel pin";
                                }
                            }
                            font.render(hubTitle, glm::vec3(center.x, center.y - 10.0f * scale, 0.0f),
                                        glm::vec4(0.96f, 0.98f, 1.0f, 1.0f), TextGravity::CenterCenter, scale * 0.80f);
                            font.render(hubSub, glm::vec3(center.x, center.y + 12.0f * scale, 0.0f),
                                        glm::vec4(0.66f, 0.86f, 1.0f, 1.0f), TextGravity::CenterCenter, scale * 0.70f);

                            constexpr float kTwoPi = 6.28318530718f;
                            for (size_t i = 0; i < kQuickWheelSlots; ++i) {
                                float theta = static_cast<float>(i) * (kTwoPi / static_cast<float>(kQuickWheelSlots));
                                glm::vec2 pos = center + glm::vec2(std::sin(theta), -std::cos(theta)) * radius;
                                float cx = pos.x - cardW * 0.5f;
                                float cy = pos.y - cardH * 0.5f;
                                const auto &slot = slots[i];
                                bool isSel = (static_cast<int>(i) == selected);

                                glm::vec4 rim(0.36f, 0.42f, 0.50f, 0.88f);
                                if (slot.available) {
                                    if (slot.category == QuickWheelCategory::Healing) {
                                        rim = glm::vec4(0.24f, 0.88f, 0.46f, 0.94f);
                                    } else if (slot.category == QuickWheelCategory::Defensive) {
                                        rim = glm::vec4(0.26f, 0.76f, 1.0f, 0.94f);
                                    } else if (slot.category == QuickWheelCategory::Grenade) {
                                        rim = glm::vec4(1.0f, 0.44f, 0.22f, 0.94f);
                                    }
                                } else if (!slot.resref.empty()) {
                                    rim = glm::vec4(0.58f, 0.26f, 0.26f, 0.82f);
                                }
                                if (isSel) {
                                    rim = glm::vec4(1.0f, 0.88f, 0.34f, 1.0f);
                                }
                                float borderW = isSel ? 3.0f : 1.5f;
                                glm::vec4 bg = isSel ? glm::vec4(0.11f, 0.16f, 0.26f, 0.96f) : glm::vec4(0.05f, 0.07f, 0.12f, 0.90f);
                                fillRect(_services, {cx - borderW, cy - borderW}, {cardW + 2.0f * borderW, cardH + 2.0f * borderW}, rim);
                                fillRect(_services, {cx, cy}, {cardW, cardH}, bg);

                                std::string numStr = std::to_string(i + 1);
                                font.render(numStr, glm::vec3(cx + 8.0f * scale, cy + 10.0f * scale, 0.0f),
                                            glm::vec4(0.75f, 0.82f, 0.92f, 1.0f), TextGravity::CenterCenter, scale * 0.70f);

                                if (slot.spell) {
                                    ContextAction iconAction(slot.item, slot.spell);
                                    glm::mat4 iconXform(1.0f);
                                    iconXform = glm::translate(iconXform, glm::vec3(pos.x - iconSize * 0.5f, cy + 8.0f * scale, 0.0f));
                                    iconXform = glm::scale(iconXform, glm::vec3(iconSize, iconSize, 1.0f));
                                    renderContextActionIcon(iconAction, iconXform, _services, _game.hudPresentation().resource.textures);
                                }

                                if (!slot.resref.empty()) {
                                    std::string cnt = slot.available ? ("x" + std::to_string(slot.stackCount)) : "(0)";
                                    glm::vec4 cntCol = slot.available ? glm::vec4(0.88f, 1.0f, 0.90f, 1.0f)
                                                                      : glm::vec4(1.0f, 0.42f, 0.42f, 1.0f);
                                    font.render(cnt, glm::vec3(cx + cardW - 14.0f * scale, cy + 10.0f * scale, 0.0f),
                                                cntCol, TextGravity::CenterCenter, scale * 0.72f);

                                    std::string lbl = slot.label;
                                    if (lbl.size() > 11) {
                                        lbl = lbl.substr(0, 9) + "..";
                                    }
                                    glm::vec4 lblCol = slot.available ? glm::vec4(0.95f, 0.97f, 1.0f, 1.0f)
                                                                      : glm::vec4(0.62f, 0.62f, 0.66f, 0.85f);
                                    font.render(lbl, glm::vec3(pos.x, cy + cardH - 13.0f * scale, 0.0f),
                                                lblCol, TextGravity::CenterCenter, scale * 0.68f);
                                } else {
                                    font.render("Empty", glm::vec3(pos.x, pos.y + 6.0f * scale, 0.0f),
                                                glm::vec4(0.50f, 0.54f, 0.62f, 0.80f), TextGravity::CenterCenter, scale * 0.68f);
                                }
                            }
                        }
                    });
                });
            });
        });
    });
}

void HUD::renderCoopReconnectOverlay() {
    auto *coop = _game.coop();
    if (!coop || !coop->isReconnectingToHost() || _game.currentScreen() != Game::Screen::InGame) {
        return;
    }
    const auto &options = _game.options().graphics;
    std::string fontResRef(options.width > 1279 ? "fnt_d16x16b" : "fnt_d16x16a");
    if (!_guestListFont) {
        _guestListFont = _services.resource.fonts.get(fontResRef);
    }
    if (!_guestListFont) {
        return;
    }
    auto &font = *_guestListFont;
    float scale = std::clamp(std::min(options.width / 800.0f, options.height / 600.0f) * options.guiScale * options.guiTextScale, 0.85f, 3.0f);

    bool updating = coop->isServerRestarting();
    std::string title = updating
                            ? "SERVER UPDATING - HOLDING YOUR CONNECTION"
                            : "CONNECTION INTERRUPTED - RECONNECTING...";
    std::string detail = coop->serverRestartMessage();
    if (detail.empty()) {
        detail = updating
                     ? "Stay in game - your character will rejoin automatically when the server returns."
                     : "Waiting for host response. Keeping your live world state active...";
    } else {
        detail += "  |  Stay in game - automatic rejoin queued.";
    }

    float titleW = font.measure(title, scale * 1.05f);
    float detailW = font.measure(detail, scale * 0.85f);
    float boxW = std::clamp(std::max(titleW, detailW) + 56.0f * scale, 420.0f * scale, static_cast<float>(options.width) * 0.88f);
    float boxH = 68.0f * scale;
    float boxX = (static_cast<float>(options.width) - boxW) * 0.5f;
    float boxY = 84.0f * scale;

    _services.graphics.uniforms.setGlobals([&options](auto &globals) {
        globals.reset();
        globals.projection = glm::ortho(0.0f, static_cast<float>(options.width), static_cast<float>(options.height), 0.0f, 0.0f, 100.0f);
        globals.projectionInv = glm::inverse(globals.projection);
    });
    _services.graphics.context.withViewport({0, 0, options.width, options.height}, [&]() {
        _services.graphics.context.withDepthTestMode(DepthTestMode::None, [&]() {
            _services.graphics.context.withDepthMask(false, [&]() {
                _services.graphics.context.withFaceCullMode(FaceCullMode::None, [&]() {
                    _services.graphics.context.withBlendMode(BlendMode::Normal, [&]() {
                        glm::vec4 border = updating ? glm::vec4(0.95f, 0.72f, 0.22f, 0.98f) : glm::vec4(0.25f, 0.80f, 1.0f, 0.98f);
                        float borderPx = std::max(2.0f, 2.0f * scale);
                        fillRect(_services, {boxX - borderPx, boxY - borderPx}, {boxW + 2.0f * borderPx, boxH + 2.0f * borderPx}, border);
                        fillRect(_services, {boxX, boxY}, {boxW, boxH}, glm::vec4(0.05f, 0.07f, 0.12f, 0.94f));
                        fillRect(_services, {boxX, boxY}, {boxW, 4.0f * scale}, border);

                        font.render(title, glm::vec3(boxX + boxW * 0.5f, boxY + 23.0f * scale, 0.0f),
                                    updating ? glm::vec4(1.0f, 0.84f, 0.36f, 1.0f) : glm::vec4(0.55f, 0.92f, 1.0f, 1.0f),
                                    TextGravity::CenterCenter, scale * 1.05f);
                        font.render(detail, glm::vec3(boxX + boxW * 0.5f, boxY + 47.0f * scale, 0.0f),
                                    glm::vec4(0.92f, 0.95f, 1.0f, 1.0f),
                                    TextGravity::CenterCenter, scale * 0.85f);
                    });
                });
            });
        });
    });
}

} // namespace game

} // namespace reone
