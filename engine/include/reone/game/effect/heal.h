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

#pragma once

#include "../effect.h"

namespace reone {

namespace game {

class HealEffect : public Effect {
public:
    HealEffect(int damageToHeal, int maxHeal = 0) :
        Effect(EffectType::Heal),
        _damageToHeal(damageToHeal),
        _maxHeal(maxHeal) {
    }

    int damageToHeal() const { return _damageToHeal; }
    int maxHeal() const { return _maxHeal; }

    void applyTo(Object &object) override;
    /** Heals and tells the healed creature and the creator how much was restored. */
    bool onApply(Object &object, const EffectInstance &instance) override;

private:
    int resolveHealAmount(Object &object, uint32_t spellId) const;
    void applyToWithSpellId(Object &object, uint32_t spellId);

    int _damageToHeal;
    int _maxHeal {0};
};

} // namespace game

} // namespace reone
