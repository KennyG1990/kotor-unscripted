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

#include "reone/game/effect/temporaryhitpoints.h"

#include <limits>
#include <vector>

#include "reone/game/object/creature.h"

namespace reone {

namespace game {

// A separate pool, as for temporary force points: the current hit points
// include it, the maximum does not. Damage lowers the current value as usual;
// when the effect ends the pool is taken away again, and a creature left
// below 1 hit point dies (design note c08b_effects).
// COMBAT-5 (5e): Temporary HP pools do not stack; keep the highest single pool
// (adding the incoming pool BEFORE removing superseded pools so a damaged
// creature never dips below 1 HP mid-swap).

bool TemporaryHitPointsEffect::onApply(Object &object, const EffectInstance &instance) {
    auto *creature = dyn_cast<Creature>(&object);
    if (!creature || creature->isDead() || _hitPoints <= 0) {
        return false;
    }
    constexpr uint32_t kNoSpellId = std::numeric_limits<uint32_t>::max();
    const int currentTemp = creature->temporaryHitPoints();
    if (_hitPoints < currentTemp) {
        return false;
    }
    std::vector<EffectId> previousPools;
    bool matchesSameSpell = false;
    for (const EffectInstance &applied : creature->effects()) {
        if (applied.type() == EffectType::TemporaryHitpoints &&
            applied.id != instance.id &&
            applied.id != kUnassignedEffectId) {
            previousPools.push_back(applied.id);
            if (instance.spellId != kNoSpellId && applied.spellId == instance.spellId) {
                matchesSameSpell = true;
            }
        }
    }
    if (_hitPoints == currentTemp && currentTemp > 0 && !matchesSameSpell) {
        return false;
    }
    creature->addTemporaryHitPoints(_hitPoints);
    for (EffectId oldId : previousPools) {
        creature->removeEffectsById(oldId);
    }
    return true;
}

void TemporaryHitPointsEffect::onRemove(Object &object, const EffectInstance &) {
    if (auto *creature = dyn_cast<Creature>(&object)) {
        creature->removeTemporaryHitPoints(_hitPoints);
    }
}

} // namespace game

} // namespace reone
