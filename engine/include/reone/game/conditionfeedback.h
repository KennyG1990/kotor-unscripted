/* Copyright (c) 2026 The reone project contributors */

#pragma once

#include <charconv>
#include <cstdint>
#include <optional>
#include <string>
#include <string_view>

namespace reone::game::conditionfeedback {

enum class Label { None, Diminished, Immune };

struct Cue {
    uint32_t target;
    Label label;
};

// This prefix cannot be a legacy numeric bark. No actor names or free-form text.
constexpr std::string_view prefix = "cc1|";

inline std::string encode(uint32_t generation, uint32_t target, Label label) {
    if (!generation || !target || (label != Label::Diminished && label != Label::Immune)) {
        return {};
    }
    return std::string(prefix) + std::to_string(generation) + "|" + std::to_string(target) +
           (label == Label::Immune ? "|I" : "|D");
}

inline std::optional<Cue> decode(std::string_view payload, uint32_t generation) {
    if (!generation || payload.substr(0, prefix.size()) != prefix) {
        return std::nullopt;
    }
    payload.remove_prefix(prefix.size());
    auto readId = [&payload](uint32_t &id) {
        auto end = payload.find('|');
        if (end == 0 || end == std::string_view::npos || end > 10 || payload.front() == '0') {
            return false;
        }
        const auto stop = payload.data() + end;
        const auto parsed = std::from_chars(payload.data(), stop, id);
        if (parsed.ec != std::errc{} || parsed.ptr != stop) {
            return false;
        }
        payload.remove_prefix(end + 1);
        return true;
    };
    uint32_t visit, target;
    if (!readId(visit) || visit != generation || !readId(target) || (payload != "D" && payload != "I")) {
        return std::nullopt;
    }
    return Cue{target, payload == "I" ? Label::Immune : Label::Diminished};
}

} // namespace reone::game::conditionfeedback
