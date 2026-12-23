/* Copyright (c) 2026 The reone project contributors */
#pragma once

#include <algorithm>
#include <vector>

namespace reone::game::conditionlayout {

struct Box {
    float left, top, right, bottom;
};

inline bool overlaps(Box a, Box b, float gap) {
    return a.left < b.right + gap && a.right > b.left - gap &&
           a.top < b.bottom + gap && a.bottom > b.top - gap;
}

// Keep the stack over its actor. Search only along the vertical axis, preferring
// above the obstruction. If neither direction fits, retain the original anchor.
inline Box place(Box stack, const std::vector<Box> &occupied, float height, float gap) {
    const float size = stack.bottom - stack.top;
    if (size + 2 * gap > height) {
        return stack;
    }
    stack.top = std::clamp(stack.top, gap, height - gap - size);
    stack.bottom = stack.top + size;
    for (bool above : {true, false}) {
        auto candidate = stack;
        for (std::size_t pass = 0; pass <= occupied.size(); ++pass) {
            bool moved = false;
            for (const auto &other : occupied) {
                if (!overlaps(candidate, other, gap)) {
                    continue;
                }
                if (above) {
                    candidate.bottom = other.top - gap;
                    candidate.top = candidate.bottom - size;
                } else {
                    candidate.top = other.bottom + gap;
                    candidate.bottom = candidate.top + size;
                }
                moved = true;
            }
            if (candidate.top < gap || candidate.bottom > height - gap) {
                break;
            }
            if (!moved) {
                return candidate;
            }
        }
    }
    return stack;
}

} // namespace reone::game::conditionlayout
