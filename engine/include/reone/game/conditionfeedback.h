/* Copyright (c) 2026 The reone project contributors */

#pragma once

#include <charconv>
#include <cstdint>
#include <optional>
#include <string>
#include <string_view>

namespace reone::game::conditionfeedback {

enum class Label {
    None,
    Diminished,
    Immune,
    Slowed1,
    Slowed2,
    Slowed3,
    Slowed4,
    Shocked,
    Exhausted1,
    Exhausted2,
    Exhausted3,
    Exhausted4,
    Exhausted5,
    Exhausted6,
};

struct Cue {
    uint32_t target;
    Label label;
};

// This prefix cannot be a legacy numeric bark. No actor names or free-form text.
constexpr std::string_view prefix = "cc1|";

inline const char *labelText(Label label) {
    switch (label) {
    case Label::Diminished:
        return "Diminished";
    case Label::Immune:
        return "Immune";
    case Label::Slowed1:
        return "Slowed 1";
    case Label::Slowed2:
        return "Slowed 2";
    case Label::Slowed3:
        return "Slowed 3";
    case Label::Slowed4:
        return "Slowed 4";
    case Label::Shocked:
        return "Shocked";
    case Label::Exhausted1:
        return "Exhausted 1";
    case Label::Exhausted2:
        return "Exhausted 2";
    case Label::Exhausted3:
        return "Exhausted 3";
    case Label::Exhausted4:
        return "Exhausted 4";
    case Label::Exhausted5:
        return "Exhausted 5";
    case Label::Exhausted6:
        return "Exhausted 6";
    default:
        return "";
    }
}

inline Label slowedLabel(int level) {
    switch (level) {
    case 1:
        return Label::Slowed1;
    case 2:
        return Label::Slowed2;
    case 3:
        return Label::Slowed3;
    case 4:
        return Label::Slowed4;
    default:
        return Label::None;
    }
}

inline Label exhaustedLabel(int level) {
    switch (level) {
    case 1:
        return Label::Exhausted1;
    case 2:
        return Label::Exhausted2;
    case 3:
        return Label::Exhausted3;
    case 4:
        return Label::Exhausted4;
    case 5:
        return Label::Exhausted5;
    case 6:
        return Label::Exhausted6;
    default:
        return Label::None;
    }
}

inline std::string_view encodeCode(Label label) {
    switch (label) {
    case Label::Diminished:
        return "D";
    case Label::Immune:
        return "I";
    case Label::Slowed1:
        return "S1";
    case Label::Slowed2:
        return "S2";
    case Label::Slowed3:
        return "S3";
    case Label::Slowed4:
        return "S4";
    case Label::Shocked:
        return "SH";
    case Label::Exhausted1:
        return "E1";
    case Label::Exhausted2:
        return "E2";
    case Label::Exhausted3:
        return "E3";
    case Label::Exhausted4:
        return "E4";
    case Label::Exhausted5:
        return "E5";
    case Label::Exhausted6:
        return "E6";
    default:
        return {};
    }
}

inline Label decodeCode(std::string_view code) {
    if (code == "D")
        return Label::Diminished;
    if (code == "I")
        return Label::Immune;
    if (code == "S1")
        return Label::Slowed1;
    if (code == "S2")
        return Label::Slowed2;
    if (code == "S3")
        return Label::Slowed3;
    if (code == "S4")
        return Label::Slowed4;
    if (code == "SH")
        return Label::Shocked;
    if (code == "E1")
        return Label::Exhausted1;
    if (code == "E2")
        return Label::Exhausted2;
    if (code == "E3")
        return Label::Exhausted3;
    if (code == "E4")
        return Label::Exhausted4;
    if (code == "E5")
        return Label::Exhausted5;
    if (code == "E6")
        return Label::Exhausted6;
    return Label::None;
}

inline std::string encode(uint32_t generation, uint32_t target, Label label) {
    const auto code = encodeCode(label);
    if (!generation || !target || code.empty()) {
        return {};
    }
    std::string out;
    out.reserve(prefix.size() + 24);
    out.append(prefix);
    out.append(std::to_string(generation));
    out.push_back('|');
    out.append(std::to_string(target));
    out.push_back('|');
    out.append(code);
    return out;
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
    if (!readId(visit) || visit != generation || !readId(target)) {
        return std::nullopt;
    }
    const Label label = decodeCode(payload);
    if (label == Label::None) {
        return std::nullopt;
    }
    return Cue{target, label};
}

} // namespace reone::game::conditionfeedback
