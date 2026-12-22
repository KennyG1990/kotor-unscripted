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

#include <cstdint>
#include <limits>
#include <memory>
#include <optional>
#include <stdexcept>

#include "reone/system/smallvector.h"

#include "../effect.h"

namespace reone {

namespace game {

inline constexpr int kAllDamageTypeFlags = 8199;
inline constexpr int kPhysicalDamageTypeFlags = 16391;

DamageType getPrimaryDamageType(int damageFlags);
bool damageTypeMatches(int modifierFlags, int damageFlags);

/**
 * Typed damage caused by one hit.
 *
 * A packet may contain multiple damage types, but it is applied to the target
 * as one damage event.
 */
class DamagePacket {
public:
    explicit DamagePacket(DamagePower power = DamagePower::Normal) :
        _power(power) {
    }

    void add(int amount, DamageType type);
    void setDamageFlags(int damageFlags);
    void setPower(DamagePower power);
    void setAttackContext(bool melee, bool fromReaction, std::weak_ptr<Object> attacker = {}, bool weaponAttack = true, bool offHand = false) {
        _meleeAttack = melee;
        _fromReaction = fromReaction;
        _weaponAttack = weaponAttack;
        _offHand = offHand;
        _attacker = std::move(attacker);
    }
    void setSourceAttacker(std::weak_ptr<Object> attacker) {
        if (_attacker.expired()) {
            _attacker = std::move(attacker);
        }
    }
    void setSpellId(uint32_t spellId) { _spellId = spellId; }
    void setForcePower(bool forcePower) { _forcePower = forcePower; }
    void setAlreadyHalved(bool halved) { _alreadyHalved = halved; }
    void setFromProtectionRedirect(bool redirect) { _fromProtectionRedirect = redirect; }
    void setFromReaction(bool fromReaction) { _fromReaction = fromReaction; }
    bool fromReaction() const { return _fromReaction; }
    void resolve(Object &object);

    int total() const;
    int resolvedDamage() const;
    int damageFlags() const { return _damageFlags; }
    bool alreadyHalved() const { return _alreadyHalved; }
    std::shared_ptr<Object> redirectTarget() const { return _redirectTarget.lock(); }
    uint32_t redirectTargetId() const { return _redirectTargetId; }
    int redirectDamage() const { return _redirectDamage; }
    bool redirectIsDestiny() const { return _redirectIsDestiny; }
    bool empty() const { return _components.empty(); }
    bool isResolved() const { return _resolvedDamage.has_value(); }

private:
    struct Component {
        int amount;
        DamageType type;
    };

    void requireUnresolved() const;
    void addResolved(int amount, DamageType type);

    DamagePower _power;
    int _damageFlags {0};
    SmallVector<Component, 4> _components;
    std::optional<int> _resolvedDamage;
    bool _meleeAttack {false};
    bool _fromReaction {false};
    bool _weaponAttack {false};
    bool _offHand {false};
    bool _forcePower {false};
    bool _alreadyHalved {false};
    bool _fromProtectionRedirect {false};
    uint32_t _spellId {std::numeric_limits<uint32_t>::max()};
    std::weak_ptr<Object> _attacker;
    std::weak_ptr<Object> _redirectTarget;
    uint32_t _redirectTargetId {0};
    int _redirectDamage {0};
    bool _redirectIsDestiny {false};
};

class DamageEffect : public Effect {
public:
    DamageEffect(int amount,
                 DamageType type,
                 DamagePower power) :
        Effect(EffectType::Damage),
        _damage(power) {
        _damage.add(amount, type);
        _damage.setDamageFlags(static_cast<int>(type));
    }

    explicit DamageEffect(DamagePacket damage) :
        Effect(EffectType::Damage),
        _damage(std::move(damage)),
        _fromReaction(_damage.fromReaction()) {
        if (!_damage.isResolved()) {
            throw std::invalid_argument("Damage packet has not been resolved");
        }
    }

    bool onApply(Object &object, const EffectInstance &instance) override;

    // COMBAT-2: damage made as a reaction. No reaction or proc fires on it.
    void setFromReaction(bool fromReaction) {
        _fromReaction = fromReaction;
        if (!_damage.isResolved()) {
            _damage.setFromReaction(fromReaction);
        }
    }
    bool fromReaction() const { return _fromReaction; }

private:
    DamagePacket _damage;
    bool _fromReaction {false};
};

} // namespace game

} // namespace reone
