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

#include "reone/game/d20/tacticalabilities.h"

#include <array>
#include <vector>

#include "reone/game/effect/linkeffects.h"
#include "reone/game/effect/movementspeeddecrease.h"
#include "reone/game/object/creature.h"
#include "reone/resource/k2merge.h"

namespace reone::game::tactical_abilities {

CcCategory ccCategoryOf(const Effect &effect) {
    switch (effect.type()) {
    case EffectType::Stunned:
    case EffectType::Paralyze:
    case EffectType::Sleep:
    case EffectType::DroidStun:
        return CcCategory::Stun;
    case EffectType::Knockdown:
        return CcCategory::Knockdown;
    case EffectType::Frightened:
    case EffectType::Horrified:
    case EffectType::Confused:
    case EffectType::DroidConfused:
        return CcCategory::Fear;
    case EffectType::Entangle:
        return CcCategory::Root;
    default:
        return CcCategory::None;
    }
}

float ccDuration(float baseSec, int recentCount) {
    if (!(baseSec > 0.0f)) {
        return 0.0f;
    }
    if (recentCount <= 0) {
        return baseSec;
    }
    if (recentCount == 1) {
        return baseSec * 0.5f;
    }
    return 0.0f;
}

const char *ccCategoryName(CcCategory category) {
    switch (category) {
    case CcCategory::Stun:
        return "stun";
    case CcCategory::Knockdown:
        return "knockdown";
    case CcCategory::Fear:
        return "fear";
    case CcCategory::Root:
        return "root";
    default:
        return "none";
    }
}

namespace {

// Slowed levels stack across all leaves of the same cast, even through
// nested links. Only level four is a root under the COND-1 speed table.
int incomingLevels(const Effect &effect) {
    if (auto *link = dynamic_cast<const LinkEffectsEffect *>(&effect)) {
        int levels = 0;
        for (const auto &child : {link->childEffect(), link->parentEffect()}) {
            if (child) {
                levels += incomingLevels(*child);
            }
        }
        return levels;
    }
    auto *slow = dynamic_cast<const MovementSpeedDecreaseEffect *>(&effect);
    return slow ? slow->slowedLevels() : 0;
}

// Plan one incoming application. Links keep one ID, including their non-control
// children. A refused child never advances its target's counter.
class ControlApplication {
public:
    ControlApplication(Creature &target, EffectInstance &instance) :
        _target(target), _instance(instance), _base(instance.duration) {}

    bool apply() {
        const int levels = incomingLevels(*_instance.effect);
        _root = levels > 0 && _target.slowedLevel() + levels >= 4;
        visit(*_instance.effect, nullptr);
        if (_instance.duration <= 0.0f) {
            return false;
        }
        const auto id = _instance.id;
        auto root = std::dynamic_pointer_cast<LinkEffectsEffect>(_instance.effect);
        if (!_target.restoreEffect(std::move(_instance))) {
            return false;
        }
        for (int category = 0; category < kCcCategoryCount; ++category) {
            for (auto type : _candidates[category]) {
                if (!root || root->containsType(type, id)) {
                    _target.diminishCrowdControl(category, _base);
                    break; // one tier per category per cast
                }
            }
        }
        return true;
    }

private:
    Creature &_target;
    EffectInstance &_instance;
    float _base;
    bool _root {false};
    std::array<std::vector<EffectType>, kCcCategoryCount> _candidates;
    std::array<bool, kCcCategoryCount> _reported {};

    void visit(Effect &effect, LinkEffectsEffect *parent) {
        if (auto *link = dynamic_cast<LinkEffectsEffect *>(&effect)) {
            for (const auto &child : {link->childEffect(), link->parentEffect()}) {
                if (child) {
                    visit(*child, link);
                }
            }
            return;
        }
        auto kind = ccCategoryOf(effect);
        if (auto *slow = dynamic_cast<MovementSpeedDecreaseEffect *>(&effect);
            _root && slow && slow->slowedLevels() > 0) {
            // Includes a repeat while the previous root is still active. An
            // immune root adds no slow: level three can also stop a walker.
            kind = CcCategory::Root;
        }
        if (kind == CcCategory::None) {
            return;
        }
        const int category = static_cast<int>(kind);
        const float seconds = ccDuration(_base, _target.ccRecentCount(category));
        if (seconds > 0.0f) {
            _candidates[category].push_back(effect.type());
        } else if (!_reported[category]) {
            _target.diminishCrowdControl(category, _base); // immunity feedback, no timer reset
            _reported[category] = true;
        }
        if (seconds == _base) {
            return;
        }
        if (parent) {
            parent->limitChild(_instance.id, effect, seconds);
        } else {
            _instance.duration = seconds;
            _instance.remainingDuration = seconds;
        }
    }
};

} // namespace

bool isSw5eDerivedEffect(const EffectInstance &applied) {
    if (applied.sw5eDerived) {
        return true;
    }
    if (applied.spellId == std::numeric_limits<uint32_t>::max()) {
        return false;
    }
    const int sid = static_cast<int>(applied.spellId);
    return sid >= resource::kOwnSpellStartRow && sid < resource::ownSpellEndRow();
}

bool applyDiminishingEffect(Creature &target, EffectInstance instance) {
    return ControlApplication(target, instance).apply();
}

} // namespace reone::game::tactical_abilities
