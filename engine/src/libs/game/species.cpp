/* Copyright (c) 2026 The reone project contributors */

#include "reone/game/species.h"

#include <algorithm>
#include <cctype>

namespace reone {

namespace game {

namespace {

std::string lowerCopy(std::string_view s) {
    std::string out(s);
    std::transform(out.begin(), out.end(), out.begin(), [](unsigned char c) {
        return static_cast<char>(std::tolower(c));
    });
    return out;
}

bool startsWith(const std::string &s, const char *prefix) {
    size_t len = std::char_traits<char>::length(prefix);
    return s.size() >= len && s.compare(0, len, prefix) == 0;
}

std::vector<SpeciesPalette> makeHumanPalettes() {
    return {
        {"natural", "Natural", 25.0f, 0.0f, 1.0f, 1.0f, {0.92f, 0.72f, 0.08f}, {0.17f, 0.14f, 0.21f}, false},
        {"fair", "Fair", 24.0f, 0.18f, 0.85f, 1.06f, {0.92f, 0.72f, 0.08f}, {0.17f, 0.14f, 0.21f}, false},
        {"tan", "Tanned", 26.0f, 0.24f, 1.08f, 0.94f, {0.92f, 0.72f, 0.08f}, {0.17f, 0.14f, 0.21f}, false},
        {"ebony", "Deep", 24.0f, 0.30f, 1.05f, 0.72f, {0.92f, 0.72f, 0.08f}, {0.15f, 0.12f, 0.18f}, false},
    };
}

std::vector<SpeciesPalette> makeTwilekPalettes() {
    return {
        {"emerald", "Emerald", 136.0f, 0.82f, 0.92f, 0.98f, {0.92f, 0.72f, 0.08f}, {0.14f, 0.18f, 0.22f}, false},
        {"teal", "Teal", 172.0f, 0.88f, 0.94f, 0.98f, {0.92f, 0.72f, 0.08f}, {0.14f, 0.16f, 0.24f}, false},
        {"cobalt", "Cobalt", 214.0f, 0.90f, 0.96f, 0.96f, {0.92f, 0.72f, 0.08f}, {0.15f, 0.12f, 0.26f}, false},
        {"scarlet", "Lethan Scarlet", 4.0f, 0.92f, 1.10f, 0.94f, {0.95f, 0.76f, 0.10f}, {0.16f, 0.08f, 0.10f}, false},
        {"amber", "Amber Gold", 38.0f, 0.86f, 1.02f, 1.02f, {0.92f, 0.72f, 0.08f}, {0.18f, 0.13f, 0.18f}, false},
        {"violet", "Violet", 282.0f, 0.86f, 0.78f, 0.95f, {0.92f, 0.72f, 0.08f}, {0.16f, 0.12f, 0.22f}, false},
        {"ice", "Pale Cyan", 192.0f, 0.84f, 0.56f, 1.08f, {0.92f, 0.72f, 0.08f}, {0.15f, 0.15f, 0.24f}, false},
        {"obsidian", "Shadow Slate", 220.0f, 0.75f, 0.34f, 0.68f, {0.90f, 0.28f, 0.12f}, {0.11f, 0.10f, 0.15f}, false},
    };
}

std::vector<SpeciesPalette> makeChissPalettes() {
    return {
        {"cobalt", "Cobalt Blue", 216.0f, 0.88f, 0.86f, 0.92f, {0.94f, 0.14f, 0.12f}, {0.14f, 0.14f, 0.24f}, true},
        {"cerulean", "Cerulean", 202.0f, 0.86f, 0.78f, 0.98f, {0.94f, 0.14f, 0.12f}, {0.14f, 0.14f, 0.24f}, true},
        {"ice_blue", "Ice Blue", 198.0f, 0.84f, 0.55f, 1.06f, {0.94f, 0.14f, 0.12f}, {0.16f, 0.16f, 0.24f}, true},
        {"deep_indigo", "Deep Indigo", 228.0f, 0.90f, 0.82f, 0.78f, {0.96f, 0.16f, 0.12f}, {0.13f, 0.11f, 0.22f}, true},
        {"slate", "Storm Slate", 212.0f, 0.82f, 0.42f, 0.84f, {0.94f, 0.14f, 0.12f}, {0.14f, 0.14f, 0.22f}, true},
    };
}

std::vector<SpeciesPalette> makeMirialanPalettes() {
    return {
        {"olive", "Olive", 76.0f, 0.76f, 0.76f, 0.96f, {0.92f, 0.72f, 0.08f}, {0.16f, 0.15f, 0.19f}, false},
        {"emerald", "Emerald", 122.0f, 0.82f, 0.78f, 0.94f, {0.92f, 0.72f, 0.08f}, {0.14f, 0.17f, 0.20f}, false},
        {"jade", "Jade", 142.0f, 0.80f, 0.66f, 0.98f, {0.92f, 0.72f, 0.08f}, {0.14f, 0.17f, 0.20f}, false},
        {"ochre_gold", "Sun Gold", 56.0f, 0.76f, 0.82f, 0.98f, {0.92f, 0.72f, 0.08f}, {0.17f, 0.14f, 0.18f}, false},
        {"moss", "Deep Moss", 98.0f, 0.80f, 0.72f, 0.84f, {0.92f, 0.72f, 0.08f}, {0.14f, 0.16f, 0.18f}, false},
    };
}

std::vector<SpeciesPalette> makeEchaniPalettes() {
    return {
        {"porcelain", "Porcelain", 24.0f, 0.20f, 0.34f, 1.08f, {0.82f, 0.84f, 0.90f}, {0.17f, 0.15f, 0.22f}, false},
        {"pale_ivory", "Pale Ivory", 32.0f, 0.26f, 0.28f, 1.12f, {0.84f, 0.86f, 0.92f}, {0.17f, 0.15f, 0.22f}, false},
        {"frost", "Frost", 210.0f, 0.35f, 0.24f, 1.10f, {0.80f, 0.86f, 0.95f}, {0.15f, 0.16f, 0.24f}, false},
        {"silver", "Moon Silver", 215.0f, 0.42f, 0.16f, 1.04f, {0.84f, 0.86f, 0.92f}, {0.15f, 0.16f, 0.24f}, false},
    };
}

std::vector<SpeciesPalette> makeRattatakiPalettes() {
    return {
        {"chalk", "Chalk White", 220.0f, 0.45f, 0.12f, 1.10f, {0.90f, 0.70f, 0.10f}, {0.14f, 0.12f, 0.18f}, false},
        {"ash", "Cold Ash", 215.0f, 0.50f, 0.14f, 0.96f, {0.90f, 0.70f, 0.10f}, {0.14f, 0.12f, 0.18f}, false},
        {"bone", "Warm Bone", 34.0f, 0.35f, 0.20f, 1.05f, {0.90f, 0.70f, 0.10f}, {0.16f, 0.13f, 0.18f}, false},
        {"pale_slate", "Pale Slate", 218.0f, 0.55f, 0.22f, 0.90f, {0.90f, 0.70f, 0.10f}, {0.14f, 0.13f, 0.20f}, false},
    };
}

std::vector<SpeciesPalette> makeZabrakPalettes() {
    return {
        {"iridonian_tan", "Iridonian Tan", 26.0f, 0.0f, 1.0f, 1.0f, {0.92f, 0.72f, 0.08f}, {0.16f, 0.13f, 0.19f}, false},
        {"dathomirian_crimson", "Dathomirian Crimson", 2.0f, 0.96f, 1.55f, 0.96f, {0.94f, 0.24f, 0.10f}, {0.16f, 0.08f, 0.10f}, false},
        {"ochre", "Iridonian Ochre", 34.0f, 0.65f, 1.05f, 0.98f, {0.92f, 0.72f, 0.08f}, {0.17f, 0.13f, 0.18f}, false},
        {"ash", "Zabrak Ash", 215.0f, 0.48f, 0.26f, 0.96f, {0.92f, 0.72f, 0.08f}, {0.15f, 0.14f, 0.20f}, false},
        {"bronze", "Bronze", 22.0f, 0.68f, 1.04f, 0.86f, {0.92f, 0.72f, 0.08f}, {0.16f, 0.12f, 0.16f}, false},
        {"obsidian", "Nightbrother", 12.0f, 0.60f, 0.45f, 0.68f, {0.95f, 0.22f, 0.10f}, {0.12f, 0.09f, 0.14f}, false},
    };
}

std::vector<SpeciesPalette> makeCatharPalettes() {
    return {
        {"tawny", "Tawny", 32.0f, 0.0f, 1.0f, 1.0f, {0.94f, 0.72f, 0.08f}, {0.15f, 0.12f, 0.16f}, false},
        {"russet", "Russet", 16.0f, 0.62f, 1.05f, 0.92f, {0.94f, 0.72f, 0.08f}, {0.15f, 0.11f, 0.14f}, false},
        {"snow", "Snow Pelt", 210.0f, 0.25f, 0.22f, 1.08f, {0.92f, 0.72f, 0.08f}, {0.16f, 0.15f, 0.20f}, false},
        {"shadow", "Shadow Pelt", 220.0f, 0.35f, 0.32f, 0.66f, {0.94f, 0.28f, 0.10f}, {0.12f, 0.10f, 0.15f}, false},
        {"golden", "Sunmane", 42.0f, 0.64f, 1.08f, 1.04f, {0.94f, 0.72f, 0.08f}, {0.16f, 0.13f, 0.16f}, false},
        {"amber", "Amber", 26.0f, 0.56f, 1.06f, 0.96f, {0.94f, 0.72f, 0.08f}, {0.16f, 0.12f, 0.16f}, false},
    };
}

std::vector<SpeciesPalette> makeMiralukaPalettes() {
    return {
        {"natural", "Natural", 24.0f, 0.0f, 1.0f, 1.0f, {0.90f, 0.70f, 0.08f}, {0.17f, 0.14f, 0.21f}, false},
        {"pale_ivory", "Pale Ivory", 28.0f, 0.22f, 0.62f, 1.06f, {0.90f, 0.70f, 0.08f}, {0.17f, 0.14f, 0.21f}, false},
        {"olive", "Olive", 70.0f, 0.55f, 0.74f, 0.96f, {0.90f, 0.70f, 0.08f}, {0.15f, 0.15f, 0.19f}, false},
        {"dusk", "Dusk", 18.0f, 0.45f, 0.88f, 0.82f, {0.90f, 0.70f, 0.08f}, {0.15f, 0.12f, 0.18f}, false},
        {"ashen", "Ashen", 215.0f, 0.42f, 0.28f, 0.92f, {0.90f, 0.70f, 0.08f}, {0.15f, 0.14f, 0.21f}, false},
    };
}

std::vector<SpeciesPalette> makeDevaronianPalettes() {
    return {
        {"terracotta", "Terracotta", 12.0f, 0.0f, 1.0f, 1.0f, {0.94f, 0.72f, 0.10f}, {0.17f, 0.09f, 0.11f}, false},
        {"crimson", "Crimson", 2.0f, 0.85f, 1.14f, 0.92f, {0.94f, 0.72f, 0.10f}, {0.16f, 0.08f, 0.10f}, false},
        {"ochre", "Burnt Ochre", 28.0f, 0.72f, 1.02f, 0.96f, {0.94f, 0.72f, 0.10f}, {0.17f, 0.11f, 0.12f}, false},
        {"blood_red", "Blood Red", 356.0f, 0.90f, 1.16f, 0.80f, {0.96f, 0.28f, 0.10f}, {0.14f, 0.06f, 0.08f}, false},
        {"ebony", "Ebony", 12.0f, 0.45f, 0.42f, 0.64f, {0.96f, 0.24f, 0.10f}, {0.10f, 0.08f, 0.10f}, false},
        {"ash", "Cinder Ash", 210.0f, 0.55f, 0.28f, 0.88f, {0.94f, 0.72f, 0.10f}, {0.14f, 0.13f, 0.18f}, false},
    };
}

std::vector<SpeciesPalette> makeWookieePalettes() {
    return {
        {"brown", "Kashyyyk Brown", 24.0f, 0.0f, 1.0f, 1.0f, {0.94f, 0.72f, 0.08f}, {0.13f, 0.11f, 0.14f}, false},
        {"chestnut", "Chestnut", 16.0f, 0.60f, 1.05f, 0.94f, {0.94f, 0.72f, 0.08f}, {0.13f, 0.10f, 0.12f}, false},
        {"auburn", "Auburn", 10.0f, 0.68f, 1.10f, 0.90f, {0.94f, 0.72f, 0.08f}, {0.14f, 0.09f, 0.11f}, false},
        {"ash_grey", "Elder Ash", 215.0f, 0.45f, 0.28f, 0.96f, {0.94f, 0.72f, 0.08f}, {0.12f, 0.12f, 0.15f}, false},
        {"obsidian", "Hanharr Black", 220.0f, 0.40f, 0.22f, 0.62f, {0.96f, 0.22f, 0.08f}, {0.09f, 0.08f, 0.11f}, false},
    };
}

std::vector<SpeciesPalette> makeScalePalettes(const std::initializer_list<std::pair<const char *, const char *>> &names,
                                              const std::initializer_list<float> &hues,
                                              const std::initializer_list<float> &blends) {
    std::vector<SpeciesPalette> out;
    auto ni = names.begin();
    auto hi = hues.begin();
    auto bi = blends.begin();
    for (; ni != names.end() && hi != hues.end() && bi != blends.end(); ++ni, ++hi, ++bi) {
        out.push_back({ni->first, ni->second, *hi, *bi, 1.0f, 1.0f, {0.94f, 0.74f, 0.10f}, {0.15f, 0.13f, 0.20f}, false});
    }
    return out;
}

std::vector<SpeciesPalette> makeSelkathPalettes() {
    return {
        {"reef_teal", "Reef Teal", 162.0f, 0.0f, 1.0f, 1.0f, {0.94f, 0.74f, 0.10f}, {0.14f, 0.18f, 0.20f}, false},
        {"cobalt_deep", "Deep Cobalt", 214.0f, 0.78f, 0.96f, 0.96f, {0.94f, 0.74f, 0.10f}, {0.14f, 0.14f, 0.22f}, false},
        {"coral_fin", "Coral Reef", 16.0f, 0.76f, 1.04f, 0.98f, {0.94f, 0.74f, 0.10f}, {0.17f, 0.12f, 0.14f}, false},
        {"emerald_kelp", "Kelp Emerald", 138.0f, 0.78f, 0.95f, 0.96f, {0.94f, 0.74f, 0.10f}, {0.13f, 0.18f, 0.18f}, false},
        {"abyssal_slate", "Abyssal Slate", 218.0f, 0.68f, 0.42f, 0.84f, {0.96f, 0.26f, 0.10f}, {0.11f, 0.11f, 0.16f}, false},
    };
}

std::vector<SpeciesSpec> buildSpeciesCatalog() {
    std::vector<SpeciesSpec> list;

    // Tier 1: Full-armor compatible (10 species)
    list.push_back({
        "human", "Human", SpeciesTier::Tier1FullArmor, DarkSideMode::AuthoredBaseTint, true,
        137, 92, "", "", "", "", "pmha01", "pfha01", true,
        makeHumanPalettes(),
        "All K1+K2 PFH/PMH player faces; full armor & robes; authored D1..D dark-side art."
    });
    list.push_back({
        "twilek", "Twi'lek", SpeciesTier::Tier1FullArmor, DarkSideMode::ProceduralSkin, true,
        48, 47, "", "", "", "", "twilek_m", "twilek_f", false,
        makeTwilekPalettes(),
        "Full M/F armor & robes with clean skin/lekku palettes & glowing Sith eyes."
    });
    list.push_back({
        "chiss", "Chiss", SpeciesTier::Tier1FullArmor, DarkSideMode::AuthoredBaseTint, true,
        137, 92, "", "", "", "", "pmha01", "pfha01", true,
        makeChissPalettes(),
        "All human PC faces shifted into Ascendancy blue tones with crimson eyes & authored dark-side veins."
    });
    list.push_back({
        "mirialan", "Mirialan", SpeciesTier::Tier1FullArmor, DarkSideMode::AuthoredBaseTint, true,
        137, 92, "", "", "", "", "pmha01", "pfha01", true,
        makeMirialanPalettes(),
        "All human PC faces shifted into olive/emerald tones with authored dark-side veins."
    });
    list.push_back({
        "echani", "Echani", SpeciesTier::Tier1FullArmor, DarkSideMode::AuthoredBaseTint, true,
        137, 92, "", "", "", "", "pmhc01", "p_handmaidenh", true,
        makeEchaniPalettes(),
        "Pale Echani & Handmaiden heads; full armor & robes; authored Obsidian dark-side textures."
    });
    list.push_back({
        "rattataki", "Rattataki", SpeciesTier::Tier1FullArmor, DarkSideMode::AuthoredBaseTint, true,
        137, 92, "", "", "", "", "pmhc01", "pfhc01", true,
        makeRattatakiPalettes(),
        "Ashen/chalk near-human heads across K1+K2 armor & robes with authored dark-side veining."
    });
    list.push_back({
        "zabrak", "Zabrak", SpeciesTier::Tier1FullArmor, DarkSideMode::AuthoredBaseTint, true,
        137, 92, "", "", "", "", "p_baodurh", "p_baodurh", true,
        makeZabrakPalettes(),
        "Horned Zabrak head over full armor & Jedi robes; authored Bao-Dur D1/D2 veins & crimson glow."
    });
    list.push_back({
        "cathar", "Cathar", SpeciesTier::Tier1FullArmor, DarkSideMode::FurredDarkPelt, true,
        137, 92, "", "", "", "", "p_juhanih", "p_juhanih", false,
        makeCatharPalettes(),
        "Cathar head over full armor & robes with pelt palettes & glowing Sith eyes."
    });
    list.push_back({
        "miraluka", "Miraluka", SpeciesTier::Tier1FullArmor, DarkSideMode::AuthoredBaseTint, true,
        137, 92, "", "", "", "", "p_visash", "p_visash", true,
        makeMiralukaPalettes(),
        "Veiled Miraluka head over armor & robes protecting crimson trim while authoring skin veins."
    });
    list.push_back({
        "devaronian", "Devaronian", SpeciesTier::Tier1FullArmor, DarkSideMode::ProceduralSkin, false,
        137, 92, "", "", "", "", "n_devh", "n_devh", false,
        makeDevaronianPalettes(),
        "Horned Male Devaronian over full armor & robes; clean skin palettes, dark horns & Sith eyes."
    });

    // Tier 2: Full-animation fixed-attire bipedal aliens (13 species; all chain into S_Male02/S_Female02)
    list.push_back({
        "wookiee", "Wookiee", SpeciesTier::Tier2FixedAttire, DarkSideMode::FurredDarkPelt, true,
        137, 92, "n_wookiem", "n_wookief", "", "", "", "", false,
        makeWookieePalettes(),
        "Full saber/blaster/Force anims; Kashyyyk pelt palettes & glowing Sith eyes; fixed attire."
    });
    list.push_back({
        "rodian", "Rodian", SpeciesTier::Tier2FixedAttire, DarkSideMode::ProceduralSkin, true,
        137, 92, "n_rodian", "n_rodian", "", "", "", "", false,
        makeScalePalettes({{"emerald", "Emerald"}, {"teal", "Teal"}, {"turquoise", "Turquoise"}, {"olive", "Olive"}, {"ochre", "Ochre"}},
                          {126.0f, 170.0f, 186.0f, 82.0f, 38.0f}, {0.0f, 0.78f, 0.80f, 0.72f, 0.78f}),
        "Full combat & Force anims; Rodian scale palettes & dark-side eyes; fixed attire."
    });
    list.push_back({
        "duros", "Duros", SpeciesTier::Tier2FixedAttire, DarkSideMode::ProceduralSkin, true,
        137, 92, "n_duros", "n_duros", "", "", "", "", false,
        makeScalePalettes({{"slate_blue", "Slate Blue"}, {"cyan_grey", "Cyan Grey"}, {"deep_blue", "Deep Blue"}, {"pale_ice", "Pale Ice"}, {"dusk", "Dusk Slate"}},
                          {212.0f, 195.0f, 224.0f, 200.0f, 250.0f}, {0.0f, 0.65f, 0.80f, 0.70f, 0.72f}),
        "Full combat & Force anims; Duros skin palettes & fixed attire."
    });
    list.push_back({
        "trandoshan", "Trandoshan", SpeciesTier::Tier2FixedAttire, DarkSideMode::ProceduralSkin, true,
        137, 92, "n_trandoshan", "n_trandoshan", "", "", "", "", false,
        makeScalePalettes({{"moss", "Moss Scale"}, {"sandstone", "Sandstone"}, {"crimson_scale", "Crimson Scale"}, {"swamp", "Swamp Olive"}},
                          {92.0f, 36.0f, 8.0f, 74.0f}, {0.0f, 0.72f, 0.78f, 0.65f}),
        "Full combat & Force anims; Trandoshan scale palettes & dark-side eyes; fixed attire."
    });
    list.push_back({
        "tusken", "Tusken Raider", SpeciesTier::Tier2FixedAttire, DarkSideMode::MaskedWeathering, true,
        137, 92, "n_tusken", "n_tuskenf", "", "", "", "", false,
        makeScalePalettes({{"desert", "Desert Tan"}, {"ash_wrap", "Ash Wraps"}, {"umber", "Dark Umber"}, {"crimson_sand", "Crimson Nomad"}},
                          {34.0f, 210.0f, 24.0f, 10.0f}, {0.0f, 0.55f, 0.45f, 0.65f}),
        "Full combat & Force anims; Tusken wrap palettes; fixed attire."
    });
    list.push_back({
        "rakata", "Rakata", SpeciesTier::Tier2FixedAttire, DarkSideMode::ProceduralSkin, true,
        137, 92, "n_rakata", "n_rakata", "", "", "", "", false,
        makeScalePalettes({{"sandstone", "Sandstone"}, {"amber", "Amber"}, {"slate", "Ancient Slate"}, {"ivory", "Pale Ivory"}},
                          {30.0f, 38.0f, 212.0f, 34.0f}, {0.0f, 0.65f, 0.72f, 0.60f}),
        "Full combat & Force anims; Rakata skin palettes & glowing Sith eyes; fixed attire."
    });
    list.push_back({
        "aqualish", "Aqualish", SpeciesTier::Tier2FixedAttire, DarkSideMode::ProceduralSkin, true,
        137, 92, "n_walrusman", "n_walrusman", "", "", "", "", false,
        makeScalePalettes({{"russet", "Russet"}, {"ochre", "Ochre"}, {"deep_teal", "Deep Teal"}, {"charcoal", "Charcoal"}},
                          {18.0f, 34.0f, 178.0f, 220.0f}, {0.0f, 0.65f, 0.72f, 0.58f}),
        "Full combat & Force anims; Aqualish skin palettes & dark-side eyes; fixed attire."
    });
    list.push_back({
        "weequay", "Weequay", SpeciesTier::Tier2FixedAttire, DarkSideMode::ProceduralSkin, true,
        137, 92, "n_weeq", "n_weeq", "", "", "", "", false,
        makeScalePalettes({{"bronze", "Weathered Bronze"}, {"sienna", "Sienna"}, {"ash_tan", "Ash Tan"}, {"leather", "Dark Hide"}},
                          {26.0f, 16.0f, 38.0f, 20.0f}, {0.0f, 0.62f, 0.52f, 0.48f}),
        "Full combat & Force anims; Weequay skin palettes & dark-side eyes; fixed attire."
    });
    list.push_back({
        "bith", "Bith", SpeciesTier::Tier2FixedAttire, DarkSideMode::ProceduralSkin, true,
        137, 92, "n_bith", "n_bith", "", "", "", "", false,
        makeScalePalettes({{"ivory", "Ivory"}, {"peach", "Peach Pale"}, {"mint", "Pale Mint"}, {"slate", "Slate Pale"}},
                          {30.0f, 22.0f, 146.0f, 212.0f}, {0.0f, 0.52f, 0.56f, 0.54f}),
        "Full combat & Force anims; Bith skin palettes & dark-side eyes; fixed attire."
    });
    list.push_back({
        "quarren", "Quarren", SpeciesTier::Tier2FixedAttire, DarkSideMode::ProceduralSkin, true,
        137, 92, "n_quarren", "n_quarren", "", "", "", "", false,
        makeScalePalettes({{"coral", "Coral"}, {"rust", "Deep Rust"}, {"ochre", "Tidal Ochre"}, {"slate", "Abyssal Slate"}},
                          {14.0f, 8.0f, 34.0f, 214.0f}, {0.0f, 0.68f, 0.65f, 0.72f}),
        "Full combat & Force anims; Quarren head & tentacle palettes with dark-side eyes; fixed attire."
    });
    list.push_back({
        "gand", "Gand", SpeciesTier::Tier2FixedAttire, DarkSideMode::MaskedWeathering, true,
        137, 92, "n_gand", "n_gand", "", "", "", "", false,
        makeScalePalettes({{"chitin", "Bronze Chitin"}, {"obsidian", "Obsidian"}, {"emerald", "Moss Carapace"}, {"slate", "Ash Chitin"}},
                          {28.0f, 220.0f, 132.0f, 210.0f}, {0.0f, 0.55f, 0.60f, 0.50f}),
        "Full combat & Force anims; Gand carapace palettes; fixed attire."
    });
    list.push_back({
        "gran", "Gran", SpeciesTier::Tier2FixedAttire, DarkSideMode::ProceduralSkin, true,
        137, 92, "n_gran", "n_gran", "", "", "", "", false,
        makeScalePalettes({{"tan", "Malastare Tan"}, {"terracotta", "Terracotta"}, {"sand", "Pale Sand"}, {"umber", "Dusk Umber"}},
                          {28.0f, 14.0f, 36.0f, 20.0f}, {0.0f, 0.66f, 0.52f, 0.58f}),
        "Full combat & Force anims; Gran skin palettes & dark-side eyes; fixed attire."
    });
    list.push_back({
        "sullustan", "Sullustan", SpeciesTier::Tier2FixedAttire, DarkSideMode::ProceduralSkin, true,
        137, 92, "n_sullustan", "n_sullustan", "", "", "", "", false,
        makeScalePalettes({{"warm_tan", "Warm Tan"}, {"pale", "Ash Flesh"}, {"russet", "Russet"}, {"ochre", "Dusty Ochre"}},
                          {22.0f, 200.0f, 14.0f, 34.0f}, {0.0f, 0.52f, 0.62f, 0.58f}),
        "Full combat & Force anims; Sullustan skin palettes & dark-side eyes; fixed attire."
    });

    // Tier 3: Whole-body creature-animation species (1 species; non-Force only)
    list.push_back({
        "selkath", "Selkath", SpeciesTier::Tier3CreatureModel, DarkSideMode::ProceduralSkin, true,
        40, 40, "n_selkath", "n_selkath", "", "", "", "", false,
        makeSelkathPalettes(),
        "Whole-body Selkath creature model; melee & blaster hooks; non-Force only; fixed attire.",
        true
    });

    return list;
}

} // namespace

const std::vector<SpeciesSpec> &allPlayableSpecies() {
    static const std::vector<SpeciesSpec> kCatalog = buildSpeciesCatalog();
    return kCatalog;
}

const SpeciesSpec *findPlayableSpecies(std::string_view id) {
    std::string low = lowerCopy(id);
    for (const auto &spec : allPlayableSpecies()) {
        if (spec.id == low) {
            return &spec;
        }
    }
    return nullptr;
}

int darkSideStageFromGoodEvil(int goodEvil) {
    if (goodEvil <= 10) {
        return 4;
    }
    if (goodEvil <= 20) {
        return 3;
    }
    if (goodEvil <= 30) {
        return 2;
    }
    if (goodEvil <= 40) {
        return 1;
    }
    return 0;
}

int lightSideStageFromGoodEvil(int goodEvil) {
    if (goodEvil >= 100) {
        return 5;
    }
    if (goodEvil >= 90) {
        return 4;
    }
    if (goodEvil >= 80) {
        return 3;
    }
    if (goodEvil >= 70) {
        return 2;
    }
    if (goodEvil >= 60) {
        return 1;
    }
    return 0;
}

std::vector<std::string> resolveAuthoredHeadDarkCandidates(const std::string &headModelLower, int stage) {
    std::vector<std::string> out;
    if (stage <= 0 || headModelLower.empty()) {
        return out;
    }
    std::string h = lowerCopy(headModelLower);
    auto pushStageList = [&](const char *d1, const char *d2, const char *d3, const char *d4) {
        if (stage >= 4 && d4 && *d4) out.emplace_back(d4);
        if (stage >= 3 && d3 && *d3) out.emplace_back(d3);
        if (stage >= 2 && d2 && *d2) out.emplace_back(d2);
        if (stage >= 1 && d1 && *d1) out.emplace_back(d1);
    };

    if (h == "p_baodurh") {
        pushStageList("p_bao_durhd1", "p_bao_durhd1", "p_bao_durhd1", "p_bao_durhd2");
        return out;
    }
    if (h == "p_visash") {
        pushStageList("p_visashd01", "p_visashd01", "p_visashd01", "p_visashd02");
        return out;
    }
    if (h == "p_handmaidenh") {
        pushStageList("p_handmaidenhd1", "p_handmaidenhd1", "p_handmaidenhd1", "p_handmaidenhd2");
        return out;
    }
    if (startsWith(h, "pfh") || startsWith(h, "pmh")) {
        // K1 convention: <base>d1, <base>d2, <base>d3, <base>d; K2 overrides e.g. pfha01d1/d2 or pfhc01ad1/ad2
        if (stage >= 4) {
            out.push_back(h + "d");
            out.push_back(h + "ad2");
            out.push_back(h + "d2");
            out.push_back(h + "d3");
        }
        if (stage >= 3) {
            out.push_back(h + "d3");
            out.push_back(h + "ad1");
            out.push_back(h + "d2");
        }
        if (stage >= 2) {
            out.push_back(h + "d2");
            out.push_back(h + "ad1");
            out.push_back(h + "d1");
        }
        out.push_back(h + "d1");
        out.push_back(h + "ad1");
        return out;
    }
    return out;
}

std::string resolveAuthoredHeadDarkTexture(const std::string &headModelLower, int stage) {
    auto cands = resolveAuthoredHeadDarkCandidates(headModelLower, stage);
    return cands.empty() ? std::string() : cands.front();
}

} // namespace game

} // namespace reone
