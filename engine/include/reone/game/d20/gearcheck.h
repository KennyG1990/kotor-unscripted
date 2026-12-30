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

#pragma once

#include <vector>

namespace reone {

namespace game {

namespace gearcheck {

/**
 * GEARCHECK-1 (decided 2026-12-11): a character benefits from at
 * most two kinds of immunity from crafted items. Immunity from Force
 * powers, feats and vanilla items is not capped.
 */
constexpr int kMaxCraftedImmunities = 2;

/** The most immunities one crafted item may carry: a third could never be active. */
constexpr int kMaxImmunitiesPerCraftedItem = kMaxCraftedImmunities;

/**
 * Which crafted immunity kinds are active. \p perItem lists each worn
 * crafted item's immunity kinds, in equipment-slot order. The first
 * \p cap distinct kinds are active; a kind already counted costs nothing
 * again. Every further kind goes to \p dormant, if given, once.
 */
std::vector<int> selectCraftedImmunities(
    const std::vector<std::vector<int>> &perItem,
    int cap = kMaxCraftedImmunities,
    std::vector<int> *dormant = nullptr);

} // namespace gearcheck

} // namespace game

} // namespace reone
