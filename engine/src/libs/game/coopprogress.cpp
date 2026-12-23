/* Copyright (c) 2026 The reone project contributors */

// Co-op progression (co-op design notes items 4 and 5): the character sheet a
// client needs for its companion's screens, and the client's level-up, which
// the host checks against its own rules before applying.

#include "reone/game/coopprogress.h"

#include <boost/json.hpp>

#include <algorithm>
#include <set>

#include <boost/algorithm/string.hpp>

#include "reone/game/d20/attributes.h"
#include "reone/game/d20/class.h"
#include "reone/game/d20/classes.h"
#include "reone/game/d20/feats.h"
#include "reone/game/autolevel.h"
#include "reone/game/d20/forms.h"
#include "reone/game/d20/k2feats.h"
#include "reone/game/d20/tacticalabilities.h"
#include "reone/game/d20/prestige.h"
#include "reone/game/d20/skills.h"
#include "reone/game/d20/spells.h"
#include "reone/game/game.h"
#include "reone/game/object/creature.h"
#include "reone/game/object/item.h"
#include "reone/resource/k2merge.h"

using namespace reone::net;

namespace reone {

namespace game {

namespace {

constexpr size_t kMaxChoiceList = 12;
constexpr int kSkillCount = 8;
constexpr int kAbilityCount = 6;

bool parseInt(const std::string &text, int lo, int hi, int &out) {
    if (text.empty() || text.size() > 6) {
        return false;
    }
    size_t start = text[0] == '-' ? 1 : 0;
    if (start == text.size() ||
        !std::all_of(text.begin() + start, text.end(), [](unsigned char c) { return std::isdigit(c) != 0; })) {
        return false;
    }
    int value = std::stoi(text);
    if (value < lo || value > hi) {
        return false;
    }
    out = value;
    return true;
}

bool parseList(const std::string &text, std::vector<int> &out) {
    out.clear();
    if (text.empty()) {
        return true;
    }
    std::vector<std::string> parts;
    boost::split(parts, text, boost::is_any_of(","));
    if (parts.size() > kMaxChoiceList) {
        return false;
    }
    for (const auto &part : parts) {
        int value = 0;
        if (!parseInt(part, 0, 65535, value)) {
            return false;
        }
        out.push_back(value);
    }
    return true;
}

std::string joinList(const std::vector<int> &values) {
    std::string out;
    for (size_t i = 0; i < values.size(); ++i) {
        if (i) {
            out += ",";
        }
        out += std::to_string(values[i]);
    }
    return out;
}

// The class's own skill list, or a Class Skill feat (K2 merge) the character
// owns: as the level-up skills screen decides.
bool isClassSkill(const CreatureClass &clazz, const CreatureAttributes &attributes, SkillType skill) {
    if (clazz.isClassSkill(skill)) {
        return true;
    }
    auto feat = k2feats::classSkillFeat(skill);
    return feat != FeatType::Invalid && attributes.hasFeat(feat);
}

// K2 Force forms due at the new Force-class level (K2 merge only), as the
// level-up screen grants them.
void grantDueForms(Game &game, CreatureAttributes &attributes, int goodEvil) {
    if (!game.services().game.spells.get(static_cast<SpellType>(forms::kShiiCho))) {
        return;
    }
    ClassType line = ClassType::Invalid;
    int forceLevel = 0;
    for (const auto &[clazz, level] : attributes.classLevels()) {
        if (clazz->forcePointsPerLevel() <= 0) {
            continue;
        }
        forceLevel += level;
        if (prestige::isPrestigeClass(clazz->type()) || line == ClassType::Invalid) {
            line = clazz->type();
        }
    }
    for (int form : forms::formsDue(line, forceLevel, goodEvil)) {
        attributes.addSpell(static_cast<SpellType>(form));
    }
    if (game.services().game.spells.get(static_cast<SpellType>(tactical_abilities::kTacticalRoll))) {
        for (int sid : tactical_abilities::abilitiesDue(attributes, goodEvil)) {
            attributes.addSpell(static_cast<SpellType>(sid));
        }
    }
}

} // namespace

std::string encodeCoopLevelUp(const CoopLevelUpChoice &choice) {
    std::string skills;
    for (const auto &[skill, ranks] : choice.skills) {
        if (!skills.empty()) {
            skills += ",";
        }
        skills += std::to_string(skill) + ":" + std::to_string(ranks);
    }
    return "c" + std::to_string(choice.clazz) + "|a" + std::to_string(choice.ability) + "|s" + skills + "|f" +
           joinList(choice.feats) + "|p" + joinList(choice.powers);
}

bool decodeCoopLevelUp(const std::string &text, CoopLevelUpChoice &choice) {
    choice = CoopLevelUpChoice();
    if (text.size() > kMaxStringBytes) {
        return false;
    }
    std::vector<std::string> parts;
    boost::split(parts, text, boost::is_any_of("|"));
    if (parts.size() != 5 || parts[0].rfind("c", 0) != 0 || parts[1].rfind("a", 0) != 0 || parts[2].rfind("s", 0) != 0 ||
        parts[3].rfind("f", 0) != 0 || parts[4].rfind("p", 0) != 0) {
        return false;
    }
    if (!parseInt(parts[0].substr(1), 0, 255, choice.clazz) || !parseInt(parts[1].substr(1), -1, kAbilityCount - 1, choice.ability)) {
        return false;
    }
    auto skills = parts[2].substr(1);
    if (!skills.empty()) {
        std::vector<std::string> entries;
        boost::split(entries, skills, boost::is_any_of(","));
        if (entries.size() > static_cast<size_t>(kSkillCount)) {
            return false;
        }
        for (const auto &entry : entries) {
            auto colon = entry.find(':');
            int skill = 0;
            int ranks = 0;
            if (colon == std::string::npos || !parseInt(entry.substr(0, colon), 0, kSkillCount - 1, skill) ||
                !parseInt(entry.substr(colon + 1), 1, 60, ranks) || choice.skills.count(skill)) {
                return false;
            }
            choice.skills[skill] = ranks;
        }
    }
    if (!parseList(parts[3].substr(1), choice.feats) || !parseList(parts[4].substr(1), choice.powers)) {
        return false;
    }
    return true;
}

CoopLevelUpChoice coopLevelUpDiff(const CreatureAttributes &before, const CreatureAttributes &after, int clazz) {
    CoopLevelUpChoice choice;
    choice.clazz = clazz;
    for (int ability = 0; ability < kAbilityCount; ++ability) {
        auto type = static_cast<Ability>(ability);
        if (after.getAbilityScore(type) > before.getAbilityScore(type)) {
            choice.ability = ability;
        }
    }
    for (int skill = 0; skill < kSkillCount; ++skill) {
        auto type = static_cast<SkillType>(skill);
        int added = after.getSkillRank(type) - before.getSkillRank(type);
        if (added > 0) {
            choice.skills[skill] = added;
        }
    }
    for (auto feat : after.feats()) {
        if (!before.hasFeat(feat)) {
            choice.feats.push_back(static_cast<int>(feat));
        }
    }
    for (auto spell : after.spells()) {
        if (!before.hasSpell(spell)) {
            choice.powers.push_back(static_cast<int>(spell));
        }
    }
    return choice;
}

CommandReject validateCoopLevelUp(Game &game, const Creature &companion, int hostLevel,
                                  const CoopLevelUpChoice &choice, CreatureAttributes &result,
                                  bool restrictJediMulticlass) {
    const auto &before = companion.attributes();
    int level = before.getAggregateLevel();
    if (!companion.isLevelUpPending() || level + 1 > hostLevel) {
        return CommandReject::LevelUpUnavailable;
    }
    auto &services = game.services().game;
    if (choice.clazz < 0 || choice.clazz > static_cast<int>(ClassType::Commando)) {
        return CommandReject::LevelUpInvalid;
    }
    auto classType = static_cast<ClassType>(choice.clazz);
    // The level goes into the class the level-up screen offers: the
    // character's current one, or a new one the host's rules allow: a second
    // base class, or a K2 prestige class once unlocked.
    bool newClass = classType != before.getEffectiveClass();
    bool known = false;
    for (const auto &[existing, existingLevel] : before.classLevels()) {
        known = known || existing->type() == classType;
    }
    if (newClass && known) {
        // Going back to an earlier slot is not something the screen offers.
        return CommandReject::LevelUpInvalid;
    }
    if (newClass) {
        const bool jediOrPrestige = classType == ClassType::JediGuardian ||
                                    classType == ClassType::JediConsular ||
                                    classType == ClassType::JediSentinel ||
                                    prestige::isPrestigeClass(classType);
        if (jediOrPrestige && companion.isForceInsensitiveSpecies()) {
            return CommandReject::ClassLocked;
        }
        if (restrictJediMulticlass && jediOrPrestige && !before.hasFeat(FeatType::ForceSensitive)) {
            return CommandReject::ClassLocked;
        }
        switch (prestige::checkNewClass(game.prestigeFactsFor(companion, true), classType)) {
        case prestige::NewClassVerdict::Allowed:
            break;
        case prestige::NewClassVerdict::Locked:
            return CommandReject::ClassLocked;
        case prestige::NewClassVerdict::Alignment:
            return CommandReject::ClassAlignment;
        case prestige::NewClassVerdict::SlotsFull:
            return CommandReject::ClassSlotsFull;
        default:
            return CommandReject::LevelUpInvalid;
        }
    }
    std::shared_ptr<CreatureClass> clazz;
    try {
        clazz = services.classes.get(classType);
    } catch (const std::exception &) {
        clazz.reset();
    }
    if (!clazz) {
        return CommandReject::LevelUpInvalid;
    }
    result = before;
    if (newClass) {
        bool added = prestige::isPrestigeClass(classType)
                         ? result.addPrestigeClass(clazz.get())
                         : result.addMultiClass(clazz.get());
        if (!added) {
            return CommandReject::ClassSlotsFull;
        }
        if (prestige::isPrestigeClass(classType) && prestige::grantsGreyFeat(companion.goodEvil())) {
            if (auto *merge = game.services().resource.k2Merge) {
                int grey = merge->ownRowIndex("feat", prestige::kGreyFeatLabel);
                if (grey >= 0) {
                    result.addFeat(static_cast<FeatType>(grey));
                }
            }
        }
    }
    int newLevel = level + 1;
    // Abilities: one point on every fourth level, never otherwise.
    if (choice.ability >= 0) {
        if (newLevel % 4 != 0) {
            return CommandReject::LevelUpInvalid;
        }
        auto ability = static_cast<Ability>(choice.ability);
        result.setAbilityScore(ability, result.getAbilityScore(ability) + 1);
    }
    // Skills: paid from this level's points; class skills cost one, others
    // two; ranks capped at level + 3 (half for cross-class).
    int points = std::max(1, (clazz->skillPointBase() + result.getAbilityModifier(Ability::Intelligence)) / 2);
    for (const auto &[skill, ranks] : choice.skills) {
        auto type = static_cast<SkillType>(skill);
        bool classSkill = isClassSkill(*clazz, result, type);
        int cost = (classSkill ? 1 : 2) * ranks;
        int cap = classSkill ? newLevel + 3 : (newLevel + 3) / 2;
        int rank = result.getSkillRank(type) + ranks;
        if (cost > points || rank > cap) {
            return CommandReject::LevelUpInvalid;
        }
        points -= cost;
        result.setSkillRank(type, rank);
    }
    // Feats: as many as the level grants, each a candidate given the ones before.
    int featChoices = services.feats.getLevelUpChoiceCount(result, *clazz);
    // The Grey feat comes with the prestige class (added above), not as a pick.
    int greyFeat = -1;
    if (auto *merge = game.services().resource.k2Merge; merge && newClass && prestige::isPrestigeClass(classType)) {
        greyFeat = merge->ownRowIndex("feat", prestige::kGreyFeatLabel);
    }
    std::vector<int> picks;
    for (int feat : choice.feats) {
        if (feat != greyFeat) {
            picks.push_back(feat);
        }
    }
    if (static_cast<int>(picks.size()) > featChoices) {
        return CommandReject::LevelUpInvalid;
    }
    const int baseFeatChoices = std::max(0, clazz->getFeatGain(result.getClassLevel(classType) + 1));
    const bool hasCapstoneBonus = newLevel >= sw5e::kFirstAbilityCapstoneLevel && featChoices > baseFeatChoices;
    int nonCapstonePicked = 0;
    for (int feat : picks) {
        auto type = static_cast<FeatType>(feat);
        if (result.hasFeat(type) || !services.feats.isLevelUpCandidate(type, result, *clazz)) {
            return CommandReject::LevelUpInvalid;
        }
        if (hasCapstoneBonus && !tactical_abilities::isAbilityCapstoneFeat(type)) {
            ++nonCapstonePicked;
            if (nonCapstonePicked > baseFeatChoices) {
                return CommandReject::LevelUpInvalid;
            }
        }
        result.addFeat(type);
    }
    // Powers: as many as the class gains at its new level.
    int powerGain = std::max(0, clazz->getPowerGain(result.getClassLevel(classType) + 1));
    if (static_cast<int>(choice.powers.size()) > powerGain) {
        return CommandReject::LevelUpInvalid;
    }
    std::set<SpellType> chosen;
    for (int power : choice.powers) {
        auto type = static_cast<SpellType>(power);
        if (result.hasSpell(type) || chosen.count(type) || !services.spells.isLevelUpCandidate(type, result, *clazz, chosen)) {
            return CommandReject::LevelUpInvalid;
        }
        chosen.insert(type);
    }
    for (auto type : chosen) {
        result.addSpell(type);
    }
    return CommandReject::None;
}

void applyCoopLevelUp(Game &game, Creature &companion, const CreatureAttributes &result) {
    // The level-up screen's finish, on the host's creature.
    CreatureAttributes attributes(result);
    ClassType classType = attributes.getEffectiveClass();
    auto clazz = game.services().game.classes.get(classType);
    if (!clazz) {
        return;
    }
    attributes.addClassLevels(clazz.get(), 1);
    clazz->grantFeatsUpToLevel(attributes, attributes.getClassLevel(classType));
    tactical_abilities::grantNonForceClassCapstoneIfDue(attributes);
    grantDueForms(game, attributes, companion.goodEvil());
    companion.attributes() = attributes;
    companion.setMaxHitPoints(companion.hitPoints() + clazz->hitdie());
    companion.addBaseForcePoints(clazz->forcePointsPerLevel());
    companion.syncSuperiorityPool();
    companion.syncAlignmentBoonAbilities();
    companion.syncSpeciesTraitsState();
    companion.recalculateForcePoints();
}

CoopLevelUpOptions coopLevelUpOptions(const IFeats &feats, const ISpells &spells, const CreatureClass &clazz,
                                      const CreatureAttributes &attributes, bool darkSide) {
    CoopLevelUpOptions options;
    options.clazz = static_cast<int>(clazz.type());
    options.className = clazz.name();
    int newLevel = attributes.getAggregateLevel() + 1;
    options.level = newLevel;
    options.abilityDue = newLevel % 4 == 0;
    for (int i = 0; i < 6; ++i) {
        options.abilities[i] = attributes.getAbilityScore(static_cast<Ability>(i));
    }
    // The same sums validateCoopLevelUp makes.
    options.skillPoints = std::max(1, (clazz.skillPointBase() + attributes.getAbilityModifier(Ability::Intelligence)) / 2);
    for (int i = 0; i <= static_cast<int>(SkillType::TreatInjury); ++i) {
        auto type = static_cast<SkillType>(i);
        CoopLevelUpOptions::Skill skill;
        skill.id = i;
        skill.rank = attributes.getSkillRank(type);
        skill.classSkill = isClassSkill(clazz, attributes, type);
        skill.cost = skill.classSkill ? 1 : 2;
        skill.cap = skill.classSkill ? newLevel + 3 : (newLevel + 3) / 2;
        options.skills.push_back(skill);
    }
    options.baseFeatChoices = std::max(0, clazz.getFeatGain(attributes.getClassLevel(clazz.type()) + 1));
    options.featChoices = std::max(0, feats.getLevelUpChoiceCount(attributes, clazz));
    options.abilityCapstoneLimit = std::max(
        0, sw5e::abilityCapstoneFeatsLimit(newLevel) - tactical_abilities::ownedAbilityCapstoneCount(attributes));
    std::set<int> preFeatIds;
    if (options.featChoices > 0) {
        for (auto type : feats.getLevelUpCandidates(attributes, clazz)) {
            CoopLevelUpOptions::Pick pick;
            pick.id = static_cast<int>(type);
            preFeatIds.insert(pick.id);
            if (auto feat = feats.get(type)) {
                pick.name = feat->name;
                pick.description = feat->description;
            }
            options.feats.push_back(std::move(pick));
        }
    }
    if (options.abilityDue) {
        for (int a = 0; a < 6; ++a) {
            CreatureAttributes withAb(attributes);
            Ability ab = static_cast<Ability>(a);
            withAb.setAbilityScore(ab, withAb.getAbilityScore(ab) + 1);
            int postChoices = std::max(0, feats.getLevelUpChoiceCount(withAb, clazz));
            if (postChoices != options.featChoices) {
                options.abilityFeatChoices[a] = postChoices;
            }
            std::vector<CoopLevelUpOptions::Pick> unlocked;
            if (postChoices > 0) {
                for (auto type : feats.getLevelUpCandidates(withAb, clazz)) {
                    int id = static_cast<int>(type);
                    if (preFeatIds.count(id)) {
                        continue;
                    }
                    CoopLevelUpOptions::Pick pick;
                    pick.id = id;
                    if (auto feat = feats.get(type)) {
                        pick.name = feat->name;
                        pick.description = feat->description;
                    }
                    unlocked.push_back(std::move(pick));
                }
            }
            if (!unlocked.empty()) {
                options.abilityUnlocksFeats[a] = std::move(unlocked);
            }
        }
    }
    options.powerChoices = std::max(0, clazz.getPowerGain(attributes.getClassLevel(clazz.type()) + 1));
    if (options.powerChoices > 0) {
        for (auto type : spells.getLevelUpCandidates(attributes, clazz, {})) {
            CoopLevelUpOptions::Pick pick;
            pick.id = static_cast<int>(type);
            if (auto spell = spells.get(type)) {
                pick.name = spell->name;
                pick.description = spell->description;
            }
            options.powers.push_back(std::move(pick));
        }
    }
    auto picks = autoLevelPicks(feats, spells, clazz, attributes, darkSide);
    options.recommended.clazz = options.clazz;
    options.recommended.ability = picks.ability;
    for (const auto &[skill, ranks] : picks.skills) {
        options.recommended.skills[static_cast<int>(skill)] = ranks;
    }
    for (auto feat : picks.feats) {
        options.recommended.feats.push_back(static_cast<int>(feat));
    }
    for (auto power : picks.powers) {
        options.recommended.powers.push_back(static_cast<int>(power));
    }
    return options;
}

std::string coopCutText(const std::string &text, size_t limit) {
    if (text.size() <= limit) {
        return text;
    }
    size_t end = limit;
    while (end > 0 && (static_cast<unsigned char>(text[end]) & 0xC0) == 0x80) {
        --end; // never end inside a character
    }
    return text.substr(0, end);
}

std::string coopLevelUpOptionsJson(const CoopLevelUpOptions &options) {
    namespace json = boost::json;
    static const char *kAbilityNames[] = {"strength", "dexterity", "constitution", "intelligence", "wisdom", "charisma"};
    static const char *kSkillNames[] = {"computeruse", "demolitions", "stealth", "awareness",
                                        "persuade", "repair", "security", "treatinjury"};
    auto cut = [](const std::string &text) { return coopCutText(text, 300); };
    auto picks = [&cut](const std::vector<CoopLevelUpOptions::Pick> &list) {
        json::array out;
        for (const auto &pick : list) {
            json::object entry;
            entry["id"] = pick.id;
            entry["name"] = pick.name;
            entry["description"] = cut(pick.description);
            out.push_back(std::move(entry));
        }
        return out;
    };
    json::object root;
    root["class"] = options.clazz;
    root["className"] = options.className;
    root["level"] = options.level;
    json::object ability;
    ability["due"] = options.abilityDue;
    json::array scores;
    for (int i = 0; i < 6; ++i) {
        json::object entry;
        entry["id"] = i;
        entry["name"] = kAbilityNames[i];
        entry["score"] = options.abilities[i];
        scores.push_back(std::move(entry));
    }
    ability["scores"] = std::move(scores);
    if (!options.abilityFeatChoices.empty()) {
        json::object fc;
        for (const auto &[abId, count] : options.abilityFeatChoices) {
            fc[std::to_string(abId)] = count;
        }
        ability["featChoices"] = std::move(fc);
    }
    if (!options.abilityUnlocksFeats.empty()) {
        json::object uf;
        for (const auto &[abId, list] : options.abilityUnlocksFeats) {
            uf[std::to_string(abId)] = picks(list);
        }
        ability["unlocksFeats"] = std::move(uf);
    }
    root["ability"] = std::move(ability);
    json::object skills;
    skills["points"] = options.skillPoints;
    json::array skillList;
    for (const auto &skill : options.skills) {
        json::object entry;
        entry["id"] = skill.id;
        entry["name"] = skill.id >= 0 && skill.id < 8 ? kSkillNames[skill.id] : "";
        entry["rank"] = skill.rank;
        entry["cost"] = skill.cost;
        entry["cap"] = skill.cap;
        entry["classSkill"] = skill.classSkill;
        skillList.push_back(std::move(entry));
    }
    skills["list"] = std::move(skillList);
    root["skills"] = std::move(skills);
    json::object feats;
    feats["baseChoices"] = options.baseFeatChoices;
    feats["choices"] = options.featChoices;
    feats["abilityCapstoneLimit"] = options.abilityCapstoneLimit;
    feats["candidates"] = picks(options.feats);
    root["feats"] = std::move(feats);
    json::object powers;
    powers["choices"] = options.powerChoices;
    powers["candidates"] = picks(options.powers);
    root["powers"] = std::move(powers);
    root["recommended"] = encodeCoopLevelUp(options.recommended);
    return json::serialize(root);
}

static CreatureAttributes attributesForFirstLevelCreation(
    const CreatureAttributes &attributes,
    const CreatureClass &clazz) {
    CreatureAttributes preLevel;
    for (const auto &[cls, lvl] : attributes.classLevels()) {
        int adjusted = (cls && cls->type() == clazz.type()) ? std::max(0, lvl - 1) : lvl;
        if (adjusted > 0) {
            preLevel.addClassLevels(cls, adjusted);
        }
    }
    for (const auto &[ability, score] : attributes.abilityScores()) {
        preLevel.setAbilityScore(ability, score);
    }
    for (const auto &[skill, rank] : attributes.skillRanks()) {
        preLevel.setSkillRank(skill, rank);
    }
    for (FeatType feat : attributes.feats()) {
        preLevel.addFeat(feat);
    }
    for (SpellType spell : attributes.spells()) {
        preLevel.addSpell(spell);
    }
    return preLevel;
}

CoopLevelUpOptions coopCreationOptions(const IFeats &feats, const CreatureClass &clazz, const CreatureAttributes &attributes) {
    CoopLevelUpOptions options;
    options.clazz = static_cast<int>(clazz.type());
    options.className = clazz.name();
    options.level = 1;
    options.abilityDue = false;
    for (int i = 0; i < 6; ++i) {
        options.abilities[i] = attributes.getAbilityScore(static_cast<Ability>(i));
    }
    // The creation skills screen: four times a level's points, caps of a first-level character.
    options.skillPoints = std::max(1, (clazz.skillPointBase() + attributes.getAbilityModifier(Ability::Intelligence)) / 2) * 4;
    for (int i = 0; i <= static_cast<int>(SkillType::TreatInjury); ++i) {
        auto type = static_cast<SkillType>(i);
        CoopLevelUpOptions::Skill skill;
        skill.id = i;
        skill.rank = 0;
        skill.classSkill = isClassSkill(clazz, attributes, type);
        skill.cost = skill.classSkill ? 1 : 2;
        skill.cap = skill.classSkill ? 4 : 2;
        options.skills.push_back(skill);
    }
    // The creation feats screen: the class's first-level gain.
    options.baseFeatChoices = std::max(0, clazz.getFeatGain(attributes.getClassLevel(clazz.type())));
    options.featChoices = options.baseFeatChoices;
    options.abilityCapstoneLimit = 0;
    CreatureAttributes eligibilityAttrs = attributesForFirstLevelCreation(attributes, clazz);
    if (options.featChoices > 0) {
        for (auto type : feats.getLevelUpCandidates(eligibilityAttrs, clazz)) {
            CoopLevelUpOptions::Pick pick;
            pick.id = static_cast<int>(type);
            if (auto feat = feats.get(type)) {
                pick.name = feat->name;
                pick.description = feat->description;
            }
            options.feats.push_back(std::move(pick));
        }
    }
    options.powerChoices = 0;
    // What the screens' Recommended buttons would choose.
    options.recommended.clazz = options.clazz;
    std::map<SkillType, int> ranks;
    allocateRecommendedSkills(
        clazz.recommendedSkills(), ranks, options.skillPoints,
        [&](SkillType skill) { return isClassSkill(clazz, attributes, skill) ? 1 : 2; },
        [&](SkillType skill) { return isClassSkill(clazz, attributes, skill) ? 4 : 2; });
    for (const auto &[skill, rank] : ranks) {
        if (rank > 0) {
            options.recommended.skills[static_cast<int>(skill)] = rank;
        }
    }
    if (options.featChoices > 0) {
        for (auto feat : pickRecommendedFeats(feats, eligibilityAttrs, clazz, options.featChoices)) {
            options.recommended.feats.push_back(static_cast<int>(feat));
        }
    }
    return options;
}

std::string applyCoopCreationChoice(const IFeats &feats, const CreatureClass &clazz, const CoopLevelUpChoice &choice,
                                    CreatureAttributes &attributes) {
    if (choice.clazz != static_cast<int>(clazz.type())) {
        return "the choice is for another class";
    }
    if (choice.ability != -1 || !choice.powers.empty()) {
        return "a new character has no ability point or power to choose";
    }
    CreatureAttributes result(attributes);
    int points = std::max(1, (clazz.skillPointBase() + result.getAbilityModifier(Ability::Intelligence)) / 2) * 4;
    for (const auto &[skill, ranks] : choice.skills) {
        if (skill < 0 || skill > static_cast<int>(SkillType::TreatInjury) || ranks < 0) {
            return "that is not a skill";
        }
        auto type = static_cast<SkillType>(skill);
        bool classSkill = isClassSkill(clazz, result, type);
        int cost = (classSkill ? 1 : 2) * ranks;
        if (cost > points) {
            return "more skill points than a new character has";
        }
        if (ranks > (classSkill ? 4 : 2)) {
            return "a skill above what a new character may have";
        }
        points -= cost;
        result.setSkillRank(type, ranks);
    }
    int featChoices = std::max(0, clazz.getFeatGain(result.getClassLevel(clazz.type())));
    if (static_cast<int>(choice.feats.size()) > featChoices) {
        return "more feats than a new character chooses";
    }
    CreatureAttributes eligibilityAttrs = attributesForFirstLevelCreation(result, clazz);
    for (int feat : choice.feats) {
        auto type = static_cast<FeatType>(feat);
        if (result.hasFeat(type) || !feats.isLevelUpCandidate(type, eligibilityAttrs, clazz)) {
            return "a feat a new character of this class cannot take";
        }
        result.addFeat(type);
        eligibilityAttrs.addFeat(type);
    }
    attributes = result;
    return std::string();
}

std::string coopOwnSheetJson(const IFeats &feats, const ISpells &spells, const CreatureAttributes &attributes,
                             const CoopOwnSheetState &state) {
    namespace json = boost::json;
    static const char *kAbilityNames[] = {"strength", "dexterity", "constitution", "intelligence", "wisdom", "charisma"};
    static const char *kSkillNames[] = {"computeruse", "demolitions", "stealth", "awareness",
                                        "persuade", "repair", "security", "treatinjury"};
    json::object root;
    json::array classes;
    for (const auto &[clazz, level] : attributes.classLevels()) {
        if (!clazz) {
            continue;
        }
        json::object entry;
        entry["id"] = static_cast<int>(clazz->type());
        entry["name"] = clazz->name();
        entry["level"] = level;
        classes.push_back(std::move(entry));
    }
    root["classes"] = std::move(classes);
    root["level"] = attributes.getAggregateLevel();
    json::array abilities;
    for (int i = 0; i < 6; ++i) {
        json::object entry;
        entry["name"] = kAbilityNames[i];
        entry["score"] = attributes.getAbilityScore(static_cast<Ability>(i));
        entry["modifier"] = attributes.getAbilityModifier(static_cast<Ability>(i));
        abilities.push_back(std::move(entry));
    }
    root["abilities"] = std::move(abilities);
    json::array skills;
    for (int i = 0; i < 8; ++i) {
        json::object entry;
        entry["id"] = i;
        entry["name"] = kSkillNames[i];
        entry["rank"] = attributes.getSkillRank(static_cast<SkillType>(i));
        entry["value"] = state.skillValues[i];
        entry["untrained"] = state.skillUntrained[i];
        skills.push_back(std::move(entry));
    }
    root["skills"] = std::move(skills);
    // A feat or power the game has no name for is one the player is never shown either.
    json::array held;
    for (auto type : attributes.feats()) {
        auto feat = feats.get(type);
        if (!feat || feat->name.empty()) {
            continue;
        }
        json::object entry;
        entry["id"] = static_cast<int>(type);
        entry["name"] = feat->name;
        entry["description"] = coopCutText(feat->description, 200);
        held.push_back(std::move(entry));
    }
    root["feats"] = std::move(held);
    json::array powers;
    for (auto type : attributes.spells()) {
        auto spell = spells.get(type);
        if (!spell || spell->name.empty()) {
            continue;
        }
        json::object entry;
        entry["id"] = static_cast<int>(type);
        entry["name"] = spell->name;
        entry["description"] = coopCutText(spell->description, 200);
        powers.push_back(std::move(entry));
    }
    root["powers"] = std::move(powers);
    root["hp"] = state.hitPoints;
    root["maxHp"] = state.maxHitPoints;
    root["force"] = state.force;
    root["maxForce"] = state.maxForce;
    root["xp"] = state.xp;
    root["stealthed"] = state.stealthed;
    if (!state.origin.empty()) {
        root["origin"] = state.origin;
        root["originSkillMask"] = static_cast<int>(state.originSkillMask);
    }
    return json::serialize(root);
}

net::ItemCraftMeta itemCraftMetaFromItem(const Item &item) {
    net::ItemCraftMeta meta;
    if (!item.hasCraftMetadata()) {
        return meta;
    }
    meta.craftId = item.craftId();
    meta.customName = item.customName();
    meta.makerMark = item.makerMark();
    meta.flags = item.craftFlags();
    meta.durability = item.durability();
    meta.modelVar = static_cast<int16_t>(item.craftModelVar());
    meta.textureVar = static_cast<int16_t>(item.craftTextureVar());
    meta.setId = item.craftSetId();
    for (const auto &p : item.customProperties()) {
        if (meta.customProps.size() >= net::kMaxItemCustomProps) {
            break;
        }
        meta.customProps.push_back(net::ItemCustomProp {
            p.propertyName,
            p.subtype,
            p.costTable,
            p.costValue,
            p.paramTable,
            p.paramValue,
            p.chanceAppear,
        });
    }
    return meta;
}

void applyItemCraftMeta(Item &item, const net::ItemCraftMeta &meta) {
    std::vector<Item::PropertyEntry> entries;
    entries.reserve(std::min(meta.customProps.size(), Item::kMaxCustomProperties));
    for (const auto &p : meta.customProps) {
        if (entries.size() >= Item::kMaxCustomProperties) {
            break;
        }
        Item::PropertyEntry e;
        e.propertyName = p.propertyName;
        e.subtype = p.subtype;
        e.costTable = p.costTable;
        e.costValue = p.costValue;
        e.paramTable = p.paramTable;
        e.paramValue = p.paramValue;
        e.chanceAppear = p.chanceAppear;
        e.upgradeType = Item::kNoUpgradeType;
        entries.push_back(e);
    }
    item.setCraftMetadata(
        meta.craftId,
        meta.customName,
        meta.makerMark,
        meta.flags,
        meta.durability,
        std::move(entries),
        meta.modelVar,
        meta.textureVar,
        meta.setId);
}

std::string crossEpochCraftChassisResRef(std::string_view resref) {
    static constexpr std::pair<const char *, const char *> kPairs[] {
        {"g_w_vbroswrd01", "w_melee_10"},
        {"g_a_class6001", "a_heavy_06"},
        {"g_a_jedirobe01", "a_robe_05"},
        {"g_a_jedirobe02", "a_robe_02"},
        {"g_a_jedirobe03", "a_robe_03"},
        {"g_w_blstrrfl001", "w_blaste_10"},
        {"g_w_blstrpstl001", "w_blaste_05"},
        {"g_i_implant101", "e_imp1_01"},
        {"g_i_implant201", "e_imp2_01"},
        {"g_i_implant301", "e_imp3_01"},
        {"g_i_frarmbnds10", "a_band_c01"},
    };
    static constexpr std::pair<const char *, const char *> kOneWay[] {
        {"g_a_jedirobe04", "a_robe_03"},
    };
    const std::string lower = boost::to_lower_copy(boost::trim_copy(std::string(resref)));
    for (const auto &[k1, k2] : kPairs) {
        if (lower == k1) {
            return k2;
        }
        if (lower == k2) {
            return k1;
        }
    }
    for (const auto &[src, dst] : kOneWay) {
        if (lower == src) {
            return dst;
        }
    }
    return std::string();
}

CharacterSheet coopCharacterSheet(const Creature &creature, bool levelUpAllowed) {
    CharacterSheet sheet;
    sheet.creature = creature.id();
    const auto &attributes = creature.attributes();
    sheet.xp = static_cast<int32_t>(creature.xp());
    sheet.levelUp = levelUpAllowed && creature.isLevelUpPending();
    for (const auto &[clazz, level] : attributes.classLevels()) {
        if (clazz && sheet.classes.size() < 3) {
            sheet.classes.push_back({static_cast<int16_t>(clazz->type()), static_cast<int16_t>(level)});
        }
    }
    for (int ability = 0; ability < kAbilityCount; ++ability) {
        sheet.abilities[ability] = static_cast<uint8_t>(std::clamp(attributes.getAbilityScore(static_cast<Ability>(ability)), 0, 255));
    }
    for (int skill = 0; skill < kSkillCount; ++skill) {
        sheet.skills[skill] = static_cast<uint8_t>(std::clamp(attributes.getSkillRank(static_cast<SkillType>(skill)), 0, 255));
    }
    for (auto feat : attributes.feats()) {
        if (sheet.feats.size() < kMaxSheetEntries && static_cast<int>(feat) >= 0) {
            sheet.feats.push_back(static_cast<uint16_t>(feat));
        }
    }
    for (auto spell : attributes.spells()) {
        if (sheet.spells.size() < kMaxSheetEntries && static_cast<int>(spell) >= 0) {
            sheet.spells.push_back(static_cast<uint16_t>(spell));
        }
    }
    sheet.baseHp = static_cast<int16_t>(std::clamp(creature.hitPoints(), 0, 32767));
    sheet.baseFp = static_cast<int16_t>(std::clamp(creature.forcePoints(), 0, 32767));
    sheet.activeForm = static_cast<uint16_t>(forms::isForm(creature.activeForm()) ? creature.activeForm() : forms::kNoForm);
    sheet.originId = creature.originId();
    sheet.originSkillMask = creature.originSkillMask();
    uint8_t dFlags = 0;
    if (creature.destinyConfigured()) {
        dFlags |= 0x01u;
    }
    if (creature.hasDestinyPoint()) {
        dFlags |= 0x02u;
    }
    if (creature.hasDestinyEnemyPoint()) {
        dFlags |= 0x04u;
    }
    if (creature.destinyFinal()) {
        dFlags |= 0x08u;
    }
    sheet.destinyFlags = dFlags;
    sheet.destinySkillMask = creature.destinySkillMask();
    sheet.destinyAllSavesBonus = static_cast<uint8_t>(std::clamp(creature.destinyAllSavesBonus(), 0, 5));
    const uint8_t lightBoon = std::min<uint8_t>(static_cast<uint8_t>(creature.lightTier5Boon()), 3u);
    const uint8_t darkBoon = std::min<uint8_t>(static_cast<uint8_t>(creature.darkTier5Boon()), 5u);
    sheet.alignBoonFlags = static_cast<uint8_t>(lightBoon | (darkBoon << 3));
    sheet.alignMasterySpell = (darkBoon == 5u) ? creature.alignMasterySpell() : 0;
    constexpr int kMaxWireTp = static_cast<int>(net::kMaxGuestChargePoolValue);
    if (const auto *tp = creature.chargePool(sw5e::kTechPointsPoolId); tp && tp->max > 0) {
        const int clampedMax = std::clamp(tp->max, 0, kMaxWireTp);
        sheet.techPointsMax = static_cast<uint8_t>(clampedMax);
        sheet.techPointsCurrent = static_cast<uint8_t>(std::clamp(tp->current, 0, clampedMax));
    } else if (int maxTp = creature.techPointsMax(); maxTp > 0) {
        const int clampedMax = std::clamp(maxTp, 0, kMaxWireTp);
        sheet.techPointsMax = static_cast<uint8_t>(clampedMax);
        sheet.techPointsCurrent = static_cast<uint8_t>(std::clamp(creature.techPointsCurrent(), 0, clampedMax));
    }
    for (const auto &[slot, item] : creature.equipment()) {
        if (!item || slot < 0 || slot > 255 || sheet.equipment.size() >= kMaxSheetEquipment) {
            continue;
        }
        auto resref = boost::to_lower_copy(item->blueprintResRef());
        if (resref.empty() || resref.size() > 16) {
            continue;
        }
        sheet.equipment.push_back({static_cast<uint8_t>(slot), item->id(), resref, itemCraftMetaFromItem(*item)});
    }
    return sheet;
}

void applyCoopCharacterSheet(Game &game, Creature &creature, const CharacterSheet &sheet) {
    auto &services = game.services().game;
    CreatureAttributes attributes;
    for (const auto &entry : sheet.classes) {
        if (auto clazz = services.classes.get(static_cast<ClassType>(entry.clazz))) {
            attributes.addClassLevels(clazz.get(), entry.level);
        }
    }
    for (int ability = 0; ability < kAbilityCount; ++ability) {
        attributes.setAbilityScore(static_cast<Ability>(ability), sheet.abilities[ability]);
    }
    for (int skill = 0; skill < kSkillCount; ++skill) {
        attributes.setSkillRank(static_cast<SkillType>(skill), sheet.skills[skill]);
    }
    for (auto feat : sheet.feats) {
        attributes.addFeat(static_cast<FeatType>(feat));
    }
    for (auto spell : sheet.spells) {
        attributes.addSpell(static_cast<SpellType>(spell));
    }
    creature.attributes() = attributes;
    creature.syncSuperiorityPool();
    {
        const auto lightBoon = static_cast<sw5e::LightTier5Boon>(sheet.alignBoonFlags & 0x07u);
        const auto darkBoon = static_cast<sw5e::DarkTier5Boon>((sheet.alignBoonFlags >> 3) & 0x07u);
        creature.setAlignmentTier5Boons(lightBoon, darkBoon, sheet.alignMasterySpell);
    }
    int wantFp = std::max<int>(sheet.baseFp, attributes.hasFeat(FeatType::ForceSensitive) ? 40 : 0);
    if (wantFp > creature.forcePoints()) {
        creature.addBaseForcePoints(wantFp - creature.forcePoints());
        creature.setCurrentForcePoints(creature.maxForcePoints());
    } else {
        creature.recalculateForcePoints();
    }
    creature.setXP(sheet.xp);
    int syncedForm = static_cast<int>(sheet.activeForm);
    creature.setActiveForm(forms::isForm(syncedForm) ? syncedForm : forms::kNoForm);
    if (!sheet.originId.empty() && sheet.originSkillMask != 0) {
        creature.setOrigin(sheet.originId, sheet.originSkillMask);
    } else {
        creature.clearOrigin();
    }
    if (sheet.destinyFlags & 0x01u) {
        creature.setDestinyState(
            true,
            (sheet.destinyFlags & 0x02u) != 0,
            (sheet.destinyFlags & 0x04u) != 0,
            (sheet.destinyFlags & 0x08u) != 0);
        creature.setDestinySkillMask(sheet.destinySkillMask);
        creature.setDestinyAllSavesBonus(sheet.destinyAllSavesBonus);
    } else {
        creature.clearDestinyState();
    }
    // Every equipment slot, by the client's own copy of the host's item.
    std::set<int> slots;
    bool refreshed = false;
    for (const auto &entry : sheet.equipment) {
        slots.insert(entry.slot);
        auto have = creature.getEquippedItem(entry.slot);
        if (have && boost::iequals(have->blueprintResRef(), entry.resref)) {
            if (itemCraftMetaFromItem(*have) != entry.craft) {
                applyItemCraftMeta(*have, entry.craft);
                refreshed = true;
            }
            continue;
        }
        if (have) {
            if (auto taken = creature.takeEquippedItem(have)) {
                game.destroyRuntimeObjectGraph(taken);
            }
        }
        auto item = game.newItemFromBlueprint(entry.resref);
        if (item) {
            applyItemCraftMeta(*item, entry.craft);
            if (!creature.equip(entry.slot, item)) {
                game.destroyRuntimeObjectGraph(item);
            } else {
                refreshed = true;
            }
        }
    }
    std::vector<std::shared_ptr<Item>> stale;
    for (const auto &[slot, item] : creature.equipment()) {
        if (item && !slots.count(slot)) {
            stale.push_back(item);
        }
    }
    for (auto &item : stale) {
        if (auto taken = creature.takeEquippedItem(item)) {
            game.destroyRuntimeObjectGraph(taken);
            refreshed = true;
        }
    }
    if (refreshed) {
        creature.refreshEquippedItems();
    }
    if (sheet.techPointsMax > 0) {
        creature.setChargePoolSynced(
            sw5e::kTechPointsPoolId,
            sheet.techPointsCurrent,
            sheet.techPointsMax,
            sw5e::RestKind::Short,
            sheet.techPointsMax);
    } else {
        creature.removeChargePool(sw5e::kTechPointsPoolId);
    }
}

} // namespace game

} // namespace reone
