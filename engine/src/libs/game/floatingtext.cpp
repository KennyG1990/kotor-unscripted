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

#include "reone/game/floatingtext.h"

#include <algorithm>
#include <map>
#include <sstream>

#include <glm/gtc/matrix_transform.hpp>

#include "reone/game/game.h"
#include "reone/game/gui.h"
#include "reone/game/object.h"
#include "reone/game/object/camera.h"
#include "reone/game/object/creature.h"
#include "reone/graphics/camera.h"
#include "reone/graphics/context.h"
#include "reone/graphics/di/services.h"
#include "reone/graphics/font.h"
#include "reone/graphics/mesh.h"
#include "reone/graphics/meshregistry.h"
#include "reone/graphics/shaderregistry.h"
#include "reone/graphics/uniforms.h"
#include "reone/resource/exception/notfound.h"
#include "reone/resource/provider/fonts.h"
#include "reone/resource/strings.h"
#include "reone/scene/node/camera.h"

using namespace reone::graphics;

namespace reone {

namespace game {

static constexpr float kFloatingTextOffsetY = 32.0f;
static constexpr float kFloatingTextDuration = 1.5f;
static constexpr int kMaxFloatingTextEntries = 5;
static constexpr int kMissStrRef = 1373;
// K2 floats kill XP as "XP <n>" (TLK 38551) for 3 s in magenta
// (design note p2_ui, "Floating XP").
static constexpr int kExperienceStrRef = 38551;
static constexpr float kExperienceTextDuration = 3.0f;

static const glm::vec3 kDamageColor(0.74f, 0.11f, 0.0f);
static const glm::vec3 kHealColor(0.28f, 0.92f, 0.11f);
static const glm::vec3 kMissColor(1.0f);
static const glm::vec3 kExperienceColor(0.95f, 0.0f, 0.85f);

static glm::vec2 projectToScreen(
    const glm::vec3 &position,
    const glm::mat4 &view,
    const glm::mat4 &projection,
    int width,
    int height) {

    static const glm::vec4 viewport(0.0f, 0.0f, 1.0f, 1.0f);
    glm::vec3 screen = glm::project(position, view, projection, viewport);
    return glm::vec2(
        width * screen.x,
        height * (1.0f - screen.y));
}

void FloatingText::addDamage(
    const Object &object, int amount, int adjustedAmount, uint32_t damager) {

    if (_game.isTSL()) {
        return;
    }

    auto leader = _game.party().getLeader();
    if (!leader) {
        return;
    }

    if (damager == leader->id()) {
        add(object, std::to_string(amount), Style::Damage, kFloatingTextDuration);
    } else if (object.id() == leader->id()) {
        add(object, std::to_string(adjustedAmount), Style::Damage, kFloatingTextDuration);
    }
}

void FloatingText::addHeal(const Object &object, int amount) {
    if (_game.isTSL() || !_game.party().isMember(object)) {
        return;
    }

    add(object, std::to_string(amount), Style::Heal, kFloatingTextDuration);
}

void FloatingText::addMiss(const Creature &attacker, const Object &target) {
    if (_game.isTSL()) {
        return;
    }

    auto leader = _game.party().getLeader();
    if (!leader || attacker.id() != leader->id()) {
        return;
    }

    add(
        target,
        _services.resource.strings.getText(kMissStrRef),
        Style::Miss,
        kFloatingTextDuration);
}

void FloatingText::addExperience(const Object &victim, int amount) {
    // Shown in both games (K2 floats it too), unlike the K1-only combat
    // numbers above.
    if (amount <= 0) {
        return;
    }
    std::string label = _services.resource.strings.getText(kExperienceStrRef);
    if (label.empty()) {
        label = "XP";
    }
    add(victim, label + " " + std::to_string(amount), Style::Experience, kExperienceTextDuration);
}

void FloatingText::addMessage(const Object &object, const std::string &text) {
    if (!text.empty()) {
        add(object, text, Style::Experience, kExperienceTextDuration);
    }
}

void FloatingText::addCondition(const Object &object, const std::string &text) {
    add(object, text, Style::Condition, kExperienceTextDuration);
}

void FloatingText::addSpeech(const Object &object, std::string text, int styleCode, float duration) {
    if (text.empty()) {
        return;
    }
    if (text.size() > 140) {
        text = text.substr(0, 137) + "...";
    }
    Style style = styleCode == 2 ? Style::BossSpeech
                  : (styleCode == 1 ? Style::AllySpeech : Style::HostileSpeech);
    float life = std::clamp(duration, 1.0f, 12.0f);
    _entries.erase(
        std::remove_if(_entries.begin(), _entries.end(), [&object](const Entry &entry) {
            bool isSpeech = entry.style == Style::HostileSpeech ||
                            entry.style == Style::BossSpeech ||
                            entry.style == Style::AllySpeech;
            return isSpeech && entry.objectId == object.id();
        }),
        _entries.end());
    _entries.push_back({object.id(),
                        std::move(text),
                        style,
                        life,
                        life,
                        1,
                        std::nullopt});
}

size_t FloatingText::activeSpeechCount() const {
    size_t count = 0;
    for (const auto &entry : _entries) {
        if (entry.style == Style::HostileSpeech ||
            entry.style == Style::BossSpeech ||
            entry.style == Style::AllySpeech) {
            ++count;
        }
    }
    return count;
}

std::string FloatingText::activeSpeechJson() const {
    auto esc = [](const std::string &s) {
        std::string out;
        out.reserve(s.size());
        for (char c : s) {
            if (c == '"' || c == '\\') {
                out.push_back('\\');
                out.push_back(c);
            } else if (static_cast<unsigned char>(c) >= 0x20) {
                out.push_back(c);
            }
        }
        return out;
    };
    std::ostringstream ss;
    ss << "[";
    bool first = true;
    for (const auto &entry : _entries) {
        if (entry.style != Style::HostileSpeech &&
            entry.style != Style::BossSpeech &&
            entry.style != Style::AllySpeech) {
            continue;
        }
        if (!first) {
            ss << ",";
        }
        first = false;
        ss << "{\"objectId\":" << entry.objectId
           << ",\"style\":" << (entry.style == Style::BossSpeech ? 2 : (entry.style == Style::AllySpeech ? 1 : 0))
           << ",\"remaining\":" << entry.remaining
           << ",\"text\":\"" << esc(entry.text) << "\"}";
    }
    ss << "]";
    return ss.str();
}

bool FloatingText::hasText(uint32_t objectId, const std::string &text) const {
    return std::any_of(_entries.begin(), _entries.end(), [&](const Entry &entry) {
        return entry.objectId == objectId && entry.text == text;
    });
}

void FloatingText::add(const Object &object, std::string text, Style style, float duration) {
    for (Entry &entry : _entries) {
        if (style == Style::Condition && (entry.style == Style::HostileSpeech ||
                                         entry.style == Style::BossSpeech || entry.style == Style::AllySpeech)) {
            continue;
        }
        if (entry.objectId == object.id()) {
            ++entry.stack;
        }
    }
    _entries.erase(
        std::remove_if(_entries.begin(), _entries.end(), [&object](const Entry &entry) {
            return entry.objectId == object.id() && entry.stack > kMaxFloatingTextEntries;
        }),
        _entries.end());

    std::optional<glm::vec2> anchorOffset;
    auto model = object.sceneNode();
    auto camera = _game.getActiveCamera();
    auto cameraNode = camera ? camera->cameraSceneNode() : nullptr;
    auto graphicsCamera = cameraNode ? cameraNode->camera() : nullptr;
    if (model && graphicsCamera) {
        const auto &options = _game.options().graphics;
        const glm::mat4 &projection = graphicsCamera->projection();
        const glm::mat4 &view = graphicsCamera->view();
        glm::vec2 originScreen = projectToScreen(
            model->origin(),
            view,
            projection,
            options.width,
            options.height);
        glm::vec2 reticleScreen = projectToScreen(
            object.getSelectablePosition(),
            view,
            projection,
            options.width,
            options.height);
        anchorOffset = reticleScreen - originScreen;
    }

    _entries.push_back({object.id(),
                        std::move(text),
                        style,
                        duration,
                        duration,
                        1,
                        std::move(anchorOffset)});
}

void FloatingText::update(float dt) {
    for (Entry &entry : _entries) {
        entry.remaining -= dt;
    }
    _entries.erase(
        std::remove_if(_entries.begin(), _entries.end(), [](const Entry &entry) {
            return entry.remaining <= 0.0f;
        }),
        _entries.end());
}

bool FloatingText::hasConditions() const {
    return std::any_of(_entries.begin(), _entries.end(), [](const Entry &entry) {
        return entry.style == Style::Condition;
    });
}

void FloatingText::renderConditions(std::vector<conditionlayout::Box> &occupied) {
    // The ordinary pass has already populated the current font.
    auto camera = _game.getActiveCamera();
    auto node = camera ? camera->cameraSceneNode() : nullptr;
    auto graphicsCamera = node ? node->camera() : nullptr;
    if (!_font || !graphicsCamera) {
        return;
    }
    const auto &options = _game.options().graphics;
    const glm::mat4 &projection = graphicsCamera->projection();
    const glm::mat4 &view = graphicsCamera->view();
    const glm::vec3 cameraForward = graphicsCamera->forward();
    const glm::vec3 cameraPosition = graphicsCamera->position();
    const float layoutScale = std::min(options.width / 800.0f, options.height / 600.0f) * options.guiScale;
    const float textScale = layoutScale * options.guiTextScale * kK1CombatTextScale;
    const float lineHeight = _font->height() * textScale;

    _services.graphics.uniforms.setGlobals([&options](auto &globals) {
        globals.reset();
        globals.projection = glm::ortho(
            0.0f,
            static_cast<float>(options.width),
            static_cast<float>(options.height),
            0.0f,
            0.0f,
            100.0f);
        globals.projectionInv = glm::inverse(globals.projection);
    });

    // Conditions share an actor anchor and move as a single unit. Use the
    // current camera rather than an offset captured before the camera moved.
    std::map<uint32_t, std::vector<const Entry *>> groups;
    for (const auto &entry : _entries) {
        if (entry.style == Style::Condition) {
            groups[entry.objectId].push_back(&entry);
        }
    }
    _services.graphics.context.withViewport({0, 0, options.width, options.height}, [&]() {
        _services.graphics.context.withDepthTestMode(DepthTestMode::None, [&]() {
            _services.graphics.context.withDepthMask(false, [&]() {
                _services.graphics.context.withBlendMode(BlendMode::Normal, [&]() {
                    const float gap = std::max(2.0f, layoutScale * 3.0f);
                    for (const auto &[id, lines] : groups) {
                        auto actor = _game.getObjectById(id);
                        if (!actor || !actor->isRuntimeLive() || !actor->visible() || !actor->sceneNode()) {
                            continue;
                        }
                        auto head = actor->getSelectablePosition();
                        if (glm::dot(cameraForward, head - cameraPosition) <= 0.0f) {
                            continue;
                        }
                        auto point = projectToScreen(head, view, projection, options.width, options.height);
                        if (!(point.x >= 0 && point.x <= options.width && point.y >= 0 && point.y <= options.height)) {
                            continue;
                        }
                        float halfWidth = 0.0f;
                        int first = lines.front()->stack, last = first;
                        for (const auto *line : lines) {
                            halfWidth = std::max(halfWidth, _font->measure(line->text, textScale) * 0.5f);
                            first = std::min(first, line->stack);
                            last = std::max(last, line->stack);
                        }
                        halfWidth += gap;
                        float x = std::clamp(point.x, halfWidth, std::max(halfWidth, options.width - halfWidth));
                        float y = point.y - kFloatingTextOffsetY * layoutScale;
                        conditionlayout::Box stack{x - halfWidth, y - last * lineHeight, x + halfWidth,
                                                   y - (first - 1) * lineHeight};
                        auto placed = conditionlayout::place(stack, occupied, options.height, gap);
                        occupied.push_back(placed);
                        for (const auto *line : lines) {
                            float cy = placed.top + (last - line->stack + 0.5f) * lineHeight;
                            float alpha = std::clamp(line->remaining * 2.0f, 0.0f, 1.0f);
                            _font->render(line->text, glm::vec3(x, cy + layoutScale, 0.0f),
                                          glm::vec4(0.03f, 0.01f, 0.05f, alpha), TextGravity::CenterCenter, textScale);
                            _font->render(line->text, glm::vec3(x, cy, 0.0f),
                                          glm::vec4(1.0f, 0.48f, 0.92f, alpha), TextGravity::CenterCenter, textScale);
                        }
                    }
                });
            });
        });
    });
}

void FloatingText::render(std::vector<conditionlayout::Box> *occupied) {
    // Entries are only added where the running game floats them.
    if (_entries.empty()) {
        return;
    }
    const auto &options = _game.options().graphics;
    const std::string fontResRef(
        options.width > 1279 ? "fnt_d16x16b" : "fnt_d16x16a");
    if (!_font || _fontResRef != fontResRef) {
        _font = _services.resource.fonts.get(fontResRef);
        _fontResRef = fontResRef;
    }
    if (!_font) {
        throw resource::ResourceNotFoundException(
            "Floating-text font not found: " + fontResRef);
    }

    auto camera = _game.getActiveCamera();
    if (!camera) {
        return;
    }

    auto cameraNode = camera->cameraSceneNode();
    auto graphicsCamera = cameraNode ? cameraNode->camera() : nullptr;
    if (!graphicsCamera) {
        return;
    }

    const glm::mat4 &projection = graphicsCamera->projection();
    const glm::mat4 &view = graphicsCamera->view();
    const glm::vec3 cameraForward = graphicsCamera->forward();
    const glm::vec3 cameraPosition = graphicsCamera->position();
    const float layoutScale = std::min(options.width / 800.0f, options.height / 600.0f) * options.guiScale;
    const float textScale = layoutScale * options.guiTextScale * kK1CombatTextScale;
    const float lineHeight = _font->height() * textScale;

    _services.graphics.uniforms.setGlobals([&options](auto &globals) {
        globals.reset();
        globals.projection = glm::ortho(
            0.0f,
            static_cast<float>(options.width),
            static_cast<float>(options.height),
            0.0f,
            0.0f,
            100.0f);
        globals.projectionInv = glm::inverse(globals.projection);
    });

    _services.graphics.context.withViewport(
        {0, 0, options.width, options.height},
        [this, &projection, &view, cameraForward, cameraPosition, occupied,
         &options, layoutScale, textScale, lineHeight]() {
            _services.graphics.context.withDepthTestMode(
                DepthTestMode::None,
                [this, &projection, &view, cameraForward, cameraPosition, occupied,
                 &options, layoutScale, textScale, lineHeight]() {
                    _services.graphics.context.withDepthMask(
                        false,
                        [this, &projection, &view, cameraForward, cameraPosition, occupied,
                         &options, layoutScale, textScale, lineHeight]() {
                            _services.graphics.context.withBlendMode(
                                BlendMode::Normal,
                                [this, &projection, &view, cameraForward, cameraPosition, occupied,
                                 &options, layoutScale, textScale, lineHeight]() {
                                    for (auto it = _entries.rbegin();
                                         it != _entries.rend();
                                         ++it) {
                                        const Entry &entry = *it;
                                        if (entry.style == Style::Condition) {
                                            continue;
                                        }
                                        auto object = _game.getObjectById(entry.objectId);
                                        if (!object) {
                                            continue;
                                        }

                                        auto model = object->sceneNode();
                                        if (!model) {
                                            continue;
                                        }

                                        const glm::vec3 position = model->origin();
                                        bool isSpeech = entry.style == Style::HostileSpeech ||
                                                        entry.style == Style::BossSpeech ||
                                                        entry.style == Style::AllySpeech;
                                        if (isSpeech) {
                                            glm::vec3 headPos = position + glm::vec3(0.0f, 0.0f, 2.22f);
                                            if (glm::dot(cameraForward, headPos - cameraPosition) <= 0.0f ||
                                                glm::distance(cameraPosition, headPos) > 38.0f) {
                                                continue;
                                            }
                                            glm::vec2 sp = projectToScreen(
                                                headPos,
                                                view,
                                                projection,
                                                options.width,
                                                options.height);
                                            float elapsed = std::max(0.0f, entry.duration - entry.remaining);
                                            float alpha = std::clamp(std::min(elapsed * 6.0f, entry.remaining * 2.5f), 0.0f, 1.0f);
                                            float speechScale = std::max(0.45f, layoutScale * options.guiTextScale * 0.95f);
                                            float lineH = _font->height() * speechScale * 1.25f;
                                            float padX = 10.0f * speechScale;
                                            float padY = 4.0f * speechScale;
                                            float tw = _font->measure(entry.text, speechScale);
                                            float boxW = tw + padX * 2.0f;
                                            float boxH = lineH + padY * 2.0f;
                                            float bx = std::clamp(sp.x - boxW * 0.5f, 8.0f, std::max(8.0f, static_cast<float>(options.width) - boxW - 8.0f));
                                            float by = std::clamp(sp.y - boxH, 8.0f, std::max(8.0f, static_cast<float>(options.height) - boxH - 8.0f));
                                            glm::vec3 accent = entry.style == Style::BossSpeech
                                                                   ? glm::vec3(1.0f, 0.84f, 0.30f)
                                                                   : (entry.style == Style::AllySpeech
                                                                          ? glm::vec3(0.48f, 0.88f, 1.0f)
                                                                          : glm::vec3(1.0f, 0.50f, 0.25f));
                                            if (occupied) {
                                                occupied->push_back({bx, by, bx + boxW, by + boxH});
                                            }
                                            auto drawQuad = [&](float qx, float qy, float qw, float qh, const glm::vec4 &col) {
                                                glm::mat4 transform(1.0f);
                                                transform = glm::translate(transform, glm::vec3(qx, qy, 0.0f));
                                                transform = glm::scale(transform, glm::vec3(qw, qh, 1.0f));
                                                _services.graphics.uniforms.setLocals([transform, col](auto &locals) {
                                                    locals.reset();
                                                    locals.model = transform;
                                                    locals.color = col;
                                                });
                                                _services.graphics.context.useProgram(_services.graphics.shaderRegistry.get(ShaderProgramId::mvpColor));
                                                _services.graphics.meshRegistry.get(MeshName::quad).draw(_services.graphics.statistic);
                                            };
                                            drawQuad(bx, by, boxW, boxH, glm::vec4(0.04f, 0.055f, 0.09f, 0.82f * alpha));
                                            float trimH = std::max(1.5f, 2.0f * speechScale);
                                            drawQuad(bx, by, boxW, trimH, glm::vec4(accent, 0.92f * alpha));
                                            drawQuad(bx, by + boxH - trimH, boxW, trimH, glm::vec4(accent, 0.55f * alpha));
                                            _font->render(
                                                entry.text,
                                                glm::vec3(bx + boxW * 0.5f, by + boxH * 0.5f, 0.0f),
                                                glm::vec4(1.0f, 0.96f, 0.90f, alpha),
                                                TextGravity::CenterCenter,
                                                speechScale);
                                            continue;
                                        }
                                        if (glm::dot(cameraForward, position) <=
                                            glm::dot(cameraForward, cameraPosition)) {
                                            continue;
                                        }

                                        if (!entry.anchorOffset) {
                                            continue;
                                        }

                                        glm::vec2 screen = projectToScreen(
                                            position,
                                            view,
                                            projection,
                                            options.width,
                                            options.height);

                                        glm::vec3 color(kDamageColor);
                                        switch (entry.style) {
                                        case Style::Damage:
                                            color = kDamageColor;
                                            break;
                                        case Style::Heal:
                                            color = kHealColor;
                                            break;
                                        case Style::Miss:
                                            color = kMissColor;
                                            break;
                                        case Style::Experience:
                                        default:
                                            color = kExperienceColor;
                                            break;
                                        }

                                        float x = screen.x + entry.anchorOffset->x;
                                        float y = screen.y + entry.anchorOffset->y -
                                                  kFloatingTextOffsetY * layoutScale -
                                                  (entry.stack - 0.5f) * lineHeight;
                                        float alpha = entry.remaining / entry.duration;
                                        if (occupied) {
                                            const float half = 0.5f * _font->measure(entry.text, textScale);
                                            occupied->push_back({x - half, y - lineHeight * 0.5f,
                                                                 x + half, y + lineHeight * 0.5f});
                                        }

                                        _font->render(
                                            entry.text,
                                            glm::vec3(x, y, 0.0f),
                                            glm::vec4(color, alpha),
                                            TextGravity::CenterCenter,
                                            textScale);
                                    }
                                });
                        });
                });
        });
}

void FloatingText::reset() {
    _entries.clear();
    _font.reset();
    _fontResRef.clear();
}

} // namespace game

} // namespace reone
