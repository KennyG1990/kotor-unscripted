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

#include "reone/game/effect/heal.h"

#include <algorithm>

#include "reone/game/combatfeedback.h"
#include "reone/game/d20/spell.h"
#include "reone/game/d20/sw5erules.h"
#include "reone/game/d20/tacticalabilities.h"
#include "reone/game/game.h"
#include "reone/game/object/creature.h"

namespace reone {

namespace game {

int HealEffect::resolveHealAmount(Object &object, uint32_t spellId) const {
    int amount = _damageToHeal;
    if (auto *creature = dyn_cast<Creature>(&object)) {
        if (creature->hasBeaconOfHope()) {
            amount = sw5e::maximizedHealAmount(amount, _maxHeal);
        }
        if (amount > 0 &&
            creature->hasEffectiveFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneUnnaturalResilience))) {
            const int floor = sw5e::unnaturalResilienceHealFloor(
                creature->attributes().getAggregateLevel(),
                creature->getEffectiveAbilityModifier(Ability::Constitution));
            amount = std::max(amount, floor);
        }
        // ALIGN-1 Corruption III: Light-side Force heals ('G') are halved at goodEvil <= 20.
        if (amount > 0 &&
            object.game().alignmentBoonsEnabled() &&
            creature->goodEvil() <= 20 &&
            spellId != std::numeric_limits<uint32_t>::max()) {
            if (auto spell = object.game().services().game.spells.get(static_cast<SpellType>(spellId));
                spell && spell->userType == 1 && spell->goodEvil == 'G') {
                amount = std::max(1, amount / 2);
            }
        }
    }
    return amount;
}

void HealEffect::applyToWithSpellId(Object &object, uint32_t spellId) {
    object.heal(resolveHealAmount(object, spellId));
}

void HealEffect::applyTo(Object &object) {
    applyToWithSpellId(object, saveFacingSpellId());
}

bool HealEffect::onApply(Object &object, const EffectInstance &instance) {
    const int before = object.currentHitPoints();
    const uint32_t spellId = instance.spellId != std::numeric_limits<uint32_t>::max()
                                 ? instance.spellId
                                 : saveFacingSpellId();
    applyToWithSpellId(object, spellId);
    // The line names the hit points restored, not those asked for.
    const int healed = std::max(0, object.currentHitPoints() - before);
    if (const auto *creature = dyn_cast<Creature>(&object)) {
        auto creator = instance.boundCreator();
        addHitPointHealingFeedback(object.game(), creator.get(), *creature, healed);
    }
    return true;
}

} // namespace game

} // namespace reone
