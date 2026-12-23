/* Copyright (c) 2026 The reone project contributors */

// Co-op Free Mode (co-op design notes, "Session modes: Free Mode";
// design note coop_net, "Free Mode"). Each guest plays their own character,
// made with character generation and saved on the guest's machine. On the
// host it is a puppet outside the party table, as the stand-ins are; the
// host keeps its full AI party and owns the story. Guests get every XP award
// the host gets and trade with their own credits.

#include "reone/game/coopsession.h"
#include "reone/game/vendorcapacity.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <fstream>
#include <iterator>
#include <limits>
#include <stdexcept>

#include <boost/algorithm/string.hpp>
#include <boost/format.hpp>

#include "reone/game/character.h"
#include "reone/game/action/attackobject.h"
#include "reone/game/coopprogress.h"
#include "reone/game/coopstandin.h"
#include "reone/game/onhit.h"
#include "reone/game/d20/attributes.h"
#include "reone/game/d20/class.h"
#include "reone/game/d20/classes.h"
#include "reone/game/d20/empower.h"
#include "reone/game/d20/feats.h"
#include "reone/game/d20/forms.h"
#include "reone/game/d20/gearcheck.h"
#include "reone/game/d20/k2feats.h"
#include "reone/game/d20/prestige.h"
#include "reone/game/d20/speciestraits.h"
#include "reone/game/d20/spells.h"
#include "reone/game/d20/sw5erules.h"
#include "reone/game/d20/tacticalabilities.h"
#include "reone/game/effect/blind.h"
#include "reone/game/effect/damage.h"
#include "reone/game/effect/entangle.h"
#include "reone/game/effect/frightened.h"
#include "reone/game/effect/knockdown.h"
#include "reone/game/effect/poison.h"
#include "reone/game/effect/stunned.h"
#include "reone/system/randomutil.h"
#include "reone/game/equipmentrules.h"
#include "reone/game/experience.h"
#include "reone/game/game.h"
#include "reone/game/modmenu.h"
#include "reone/game/outsidedialog.h"
#include "reone/game/gui/chargen.h"
#include "reone/game/gui/confirmpopup.h"
#include "reone/game/reputes.h"
#include "reone/game/gui/conversation.h"
#include "reone/game/hitvisuals.h"
#include "reone/game/visualeffects.h"
#include "reone/game/object/door.h"
#include "reone/game/object/placeable.h"
#include "reone/game/location.h"
#include "reone/game/object/area.h"
#include "reone/game/object/creature.h"
#include "reone/scene/node/model.h"
#include "reone/game/object/item.h"
#include "reone/game/object/module.h"
#include "reone/game/object/store.h"
#include "reone/game/party.h"
#include "reone/game/partyseats.h"
#include "reone/game/pathfinder.h"
#include "reone/scene/collision.h"
#include "reone/scene/graph.h"
#include "reone/scene/graphs.h"
#include "reone/scene/types.h"
#include "reone/game/species.h"
#include "reone/game/storesession.h"
#include "reone/game/tacticalbrain.h"
#include "reone/resource/dialog.h"
#include "reone/resource/2da.h"
#include "reone/resource/provider/2das.h"
#include "reone/resource/provider/audioclips.h"
#include "reone/resource/provider/dialogs.h"
#include "reone/resource/resources.h"
#include "reone/resource/provider/gffs.h"
#include "reone/resource/provider/models.h"
#include "reone/resource/provider/scripts.h"
#include "reone/resource/provider/textures.h"
#include "reone/script/program.h"
#include "reone/script/routines.h"
#include "reone/system/logutil.h"

using namespace reone::net;

namespace reone {

namespace game {

namespace {

constexpr int kSkillCount = 8;
constexpr int kAbilityCount = 6;
/** Ticks between refreshing a guest's saved state from its creature. */
constexpr uint64_t kGuestSyncTicks = 30;
constexpr int32_t kMaxGuestCredits = 10000000;

template <typename DestinyState>
void snapshotDestinyTransient(const Creature &creature, DestinyState &st, double clockSec) {
    st.windowUntilSec = creature.destinyWindowRemaining() > 0.0f
                            ? (clockSec + creature.destinyWindowRemaining())
                            : 0.0;
    st.finalCooldownUntilSec = creature.destinyFinalCooldownRemaining() > 0.0f
                                   ? (clockSec + creature.destinyFinalCooldownRemaining())
                                   : 0.0;
    st.selfAdvantageUntilSec = creature.hasDestinySelfAdvantage()
                                   ? (clockSec + creature.destinySelfAdvantageRemaining())
                                   : 0.0;
    st.guardTargetId = creature.destinyGuardSeconds() > 0.0f ? creature.destinyGuardTargetId() : 0u;
    st.guardUntilSec = creature.destinyGuardSeconds() > 0.0f
                           ? (clockSec + creature.destinyGuardSeconds())
                           : 0.0;
}

CreatureAttributes guestAttributes(Game &game, const GuestCharacter &guest) {
    auto &classes = game.services().game.classes;
    CreatureAttributes attributes;
    for (const auto &entry : guest.classes) {
        if (auto clazz = classes.get(static_cast<ClassType>(entry.clazz))) {
            attributes.addClassLevels(clazz.get(), entry.level);
        }
    }
    for (int ability = 0; ability < kAbilityCount; ++ability) {
        attributes.setAbilityScore(static_cast<Ability>(ability), guest.abilities[ability]);
    }
    for (int skill = 0; skill < kSkillCount; ++skill) {
        attributes.setSkillRank(static_cast<SkillType>(skill), guest.skills[skill]);
    }
    for (auto feat : guest.feats) {
        attributes.addFeat(static_cast<FeatType>(feat));
    }
    for (auto spell : guest.spells) {
        attributes.addSpell(static_cast<SpellType>(spell));
    }
    tactical_abilities::grantNonForceClassCapstoneIfDue(attributes);
    if (game.services().game.spells.get(static_cast<SpellType>(tactical_abilities::kTacticalRoll))) {
        for (int sid : tactical_abilities::abilitiesDue(attributes, guest.goodEvil)) {
            attributes.addSpell(static_cast<SpellType>(sid));
        }
    }
    return attributes;
}

void writeAttributes(const CreatureAttributes &attributes, GuestCharacter &guest) {
    guest.classes.clear();
    for (const auto &[clazz, level] : attributes.classLevels()) {
        if (clazz && level > 0 && guest.classes.size() < 3) {
            guest.classes.push_back({static_cast<int16_t>(clazz->type()), static_cast<int16_t>(level)});
        }
    }
    for (int ability = 0; ability < kAbilityCount; ++ability) {
        guest.abilities[ability] = static_cast<uint8_t>(std::clamp(attributes.getAbilityScore(static_cast<Ability>(ability)), 0, 255));
    }
    for (int skill = 0; skill < kSkillCount; ++skill) {
        guest.skills[skill] = static_cast<uint8_t>(std::clamp(attributes.getSkillRank(static_cast<SkillType>(skill)), 0, 255));
    }
    guest.feats.clear();
    for (auto feat : attributes.feats()) {
        if (static_cast<int>(feat) >= 0 && guest.feats.size() < kMaxSheetEntries) {
            guest.feats.push_back(static_cast<uint16_t>(feat));
        }
    }
    guest.spells.clear();
    for (auto spell : attributes.spells()) {
        if (tactical_abilities::isDestinyAbility(static_cast<int>(spell)) ||
            tactical_abilities::isAlignmentBoonAbility(static_cast<int>(spell)) ||
            tactical_abilities::isSpeciesAbility(static_cast<int>(spell))) {
            continue;
        }
        if (static_cast<int>(spell) >= 0 && guest.spells.size() < kMaxSheetEntries) {
            guest.spells.push_back(static_cast<uint16_t>(spell));
        }
    }
}

std::string itemResRef(const Item &item) {
    auto resref = boost::to_lower_copy(item.blueprintResRef());
    return resref.size() <= 16 ? resref : std::string();
}

/**
 * The store a merchant's conversation opens: the tag its action script looks
 * up just before OpenStore (OpenStore(GetObjectByTag("..."), ...)). Read
 * from the compiled code, never run.
 */
std::string storeTagFromDialog(Game &game, const std::string &dialogResRef) {
    if (dialogResRef.empty()) {
        return std::string();
    }
    auto &routines = game.routines();
    int getObjectByTag = routines.getIndexByName("GetObjectByTag");
    int openStore = routines.getIndexByName("OpenStore");
    try {
        auto dialog = game.services().resource.dialogs.get(boost::to_lower_copy(dialogResRef));
        if (!dialog) {
            return std::string();
        }
        for (const auto *nodes : {&dialog->entries, &dialog->replies}) {
            for (const auto &node : *nodes) {
                for (const auto *name : {&node.script, &node.script2}) {
                    if (name->empty()) {
                        continue;
                    }
                    auto program = game.services().resource.scripts.get(boost::to_lower_copy(*name));
                    if (!program) {
                        continue;
                    }
                    std::string lastString;
                    std::string lastTag;
                    for (const auto &instruction : program->instructions()) {
                        if (instruction.type == script::InstructionType::CONSTS) {
                            lastString = instruction.strValue;
                        } else if (instruction.type == script::InstructionType::ACTION) {
                            if (instruction.routine == getObjectByTag) {
                                lastTag = lastString;
                            } else if (instruction.routine == openStore && !lastTag.empty()) {
                                return boost::to_lower_copy(lastTag);
                            }
                        }
                    }
                }
            }
        }
    } catch (const std::exception &) {
    }
    return std::string();
}

} // namespace

GuestCharacter coopGuestFromCharacter(Game &game, const Character &character) {
    GuestCharacter guest;
    guest.name = character.name.substr(0, 32);
    if (guest.name.empty()) {
        guest.name = "Guest";
    }
    guest.appearance = character.appearance;
    guest.gender = static_cast<uint8_t>(character.gender);
    if (!character.species.empty()) {
        guest.species.speciesId = character.species.speciesId;
        guest.species.headResRef = character.species.headResRef;
        guest.species.skinVariant = character.species.skinVariant;
        guest.species.accentVariant = character.species.accentVariant;
    }
    writeAttributes(character.attributes, guest);
    // As a new player character: hit and force points from the class dice.
    guest.baseHp = static_cast<int16_t>(std::clamp(character.attributes.getAggregateHitDie(), 1, 32767));
    guest.currentHp = 0; // full
    guest.baseFp = static_cast<int16_t>(std::clamp(character.attributes.getAggregateForceDie(), 0, 32767));
    guest.goodEvil = 50;
    guest.items.push_back({"g_a_clothes01", 1, static_cast<uint8_t>(InventorySlots::body)});
    return guest;
}

// Host

std::string CoopSession::hostCheckGuest(const GuestCharacter &guest, bool trustedVault) const {
    // Design, "Guest characters": level within the cap, valid items, stats
    // consistent with its class and level.
    auto &services = _game.services().game;
    int level = 0;
    for (const auto &entry : guest.classes) {
        if (!services.classes.get(static_cast<ClassType>(entry.clazz))) {
            return "unknown class " + std::to_string(entry.clazz);
        }
        level += entry.level;
    }
    if (level < 1 || level > kCoopGuestLevelCap) {
        return "level " + std::to_string(level) + " is outside 1-" + std::to_string(kCoopGuestLevelCap);
    }
    const int capstoneHeadroom = trustedVault ? 4 : 2;
    for (int ability = 0; ability < kAbilityCount; ++ability) {
        // 3-18 at creation, one point every fourth level, and item-free (+PROG-1/+PROG-2 caps on trusted vault).
        if (guest.abilities[ability] < 3 || guest.abilities[ability] > 18 + level / 4 + capstoneHeadroom) {
            return "ability score out of range";
        }
    }
    for (int skill = 0; skill < kSkillCount; ++skill) {
        if (guest.skills[skill] > level + 3) {
            return "skill rank above level + 3";
        }
    }
    const bool featsLoaded = services.feats.get(FeatType::ArmourProfLight) != nullptr;
    for (auto feat : guest.feats) {
        if ((featsLoaded && !services.feats.get(static_cast<FeatType>(feat))) || feat >= 1024) {
            return "unknown feat " + std::to_string(feat);
        }
    }
    const bool spellsLoaded = services.spells.get(SpellType::ForcePush) != nullptr;
    for (auto spell : guest.spells) {
        if ((spellsLoaded && !services.spells.get(static_cast<SpellType>(spell))) || spell >= 1024) {
            return "unknown power " + std::to_string(spell);
        }
    }
    if (guest.baseHp > 30 * level + 30 || guest.credits > kMaxGuestCredits) {
        return "hit points or credits out of range";
    }
    if (!guest.species.empty()) {
        const SpeciesSpec *sp = findPlayableSpecies(guest.species.speciesId);
        if (!sp || guest.species.headResRef.size() > 32) {
            return "unknown species";
        }
        if (sp->nonForceOnly) {
            for (const auto &entry : guest.classes) {
                auto ct = static_cast<ClassType>(entry.clazz);
                if (ct == ClassType::JediGuardian ||
                    ct == ClassType::JediConsular ||
                    ct == ClassType::JediSentinel ||
                    prestige::isPrestigeClass(ct)) {
                    return sp->displayName + " are non-Force only";
                }
            }
        }
    }
    if (!guest.originId.empty() || guest.originSkillMask != 0) {
        if (!sw5e::isKnownOriginBackground(guest.originId)) {
            return "unknown origin";
        }
        const int bits = sw5e::countSkillMaskBits(guest.originSkillMask);
        if (bits < 1 || bits > sw5e::kMaxOriginSkills) {
            return "invalid origin skills";
        }
    }
    for (const auto &item : guest.items) {
        if (item.craft.customProps.size() > net::kMaxItemCustomProps ||
            (item.craft.durability > 100 && item.craft.durability != 255)) {
            return "invalid item craft metadata";
        }
    }
    return std::string();
}

GuestCharacter sanitizeNewDedicatedGuest(Game &game, const GuestCharacter &raw) {
    GuestCharacter clean;
    for (unsigned char c : raw.name) {
        if ((std::isalnum(c) != 0 || c == '_' || c == '-') && clean.name.size() < 28) {
            clean.name.push_back(static_cast<char>(c));
        }
    }
    if (clean.name.empty()) {
        clean.name = "Hero";
    }
    clean.appearance = raw.appearance;
    clean.gender = raw.gender;
    clean.portrait = raw.portrait;
    if (!raw.species.empty()) {
        if (const SpeciesSpec *sp = findPlayableSpecies(raw.species.speciesId);
            sp && raw.species.headResRef.size() <= 32) {
            clean.species.speciesId = boost::to_lower_copy(raw.species.speciesId);
            clean.species.headResRef = boost::to_lower_copy(raw.species.headResRef);
            if (!sp->palettes.empty()) {
                clean.species.skinVariant =
                    raw.species.skinVariant < sp->palettes.size() ? raw.species.skinVariant : 0;
                clean.species.accentVariant =
                    raw.species.accentVariant < sp->palettes.size() ? raw.species.accentVariant : 0;
            } else {
                clean.species.skinVariant = 0;
                clean.species.accentVariant = 0;
            }
        }
    }

    int16_t pickedClass = static_cast<int16_t>(ClassType::Soldier);
    if (!raw.classes.empty()) {
        int16_t c = raw.classes.front().clazz;
        if (c == static_cast<int16_t>(ClassType::Soldier) ||
            c == static_cast<int16_t>(ClassType::Scout) ||
            c == static_cast<int16_t>(ClassType::Scoundrel)) {
            pickedClass = c;
        }
    }
    clean.classes.push_back({pickedClass, 1});

    auto abilityPointCost = [](int v) {
        if (v <= 14) {
            return std::max(0, v - 8);
        }
        if (v <= 16) {
            return 6 + (v - 14) * 2;
        }
        return 10 + (v - 16) * 3;
    };
    int totalCost = 0;
    for (int i = 0; i < kAbilityCount; ++i) {
        int v = std::clamp<int>(raw.abilities[i], 8, 18);
        clean.abilities[i] = static_cast<uint8_t>(v);
        totalCost += abilityPointCost(v);
    }
    while (totalCost > 30) {
        int bestIdx = -1;
        int bestScore = 8;
        for (int i = 0; i < kAbilityCount; ++i) {
            if (clean.abilities[i] > bestScore) {
                bestScore = clean.abilities[i];
                bestIdx = i;
            }
        }
        if (bestIdx < 0) {
            break;
        }
        totalCost -= abilityPointCost(clean.abilities[bestIdx]);
        --clean.abilities[bestIdx];
        totalCost += abilityPointCost(clean.abilities[bestIdx]);
    }

    auto &services = game.services().game;
    std::shared_ptr<CreatureClass> cls;
    try {
        cls = services.classes.get(static_cast<ClassType>(pickedClass));
    } catch (const std::exception &) {
        cls.reset();
    }

    const int defaultHitDie = (pickedClass == static_cast<int16_t>(ClassType::Soldier))
                                  ? 10
                                  : (pickedClass == static_cast<int16_t>(ClassType::Scout) ? 8 : 6);
    const int defaultSkillBase = (pickedClass == static_cast<int16_t>(ClassType::Soldier))
                                     ? 2
                                     : (pickedClass == static_cast<int16_t>(ClassType::Scout) ? 6 : 8);
    const int intel = clean.abilities[static_cast<int>(Ability::Intelligence)];
    const int intMod = (intel >= 10) ? ((intel - 10) / 2) : ((intel - 11) / 2);
    const int skillBase = (cls && cls->skillPointBase() > 0) ? cls->skillPointBase() : defaultSkillBase;
    int budget = 4 * std::max(1, (skillBase + intMod) / 2);
    for (int i = 0; i < kSkillCount; ++i) {
        const bool classSkill = cls ? cls->isClassSkill(static_cast<SkillType>(i)) : true;
        const int cost = classSkill ? 1 : 2;
        const int cap = classSkill ? 4 : 2;
        int want = std::clamp<int>(raw.skills[i], 0, cap);
        int maxAffordable = budget / cost;
        int granted = std::min(want, maxAffordable);
        clean.skills[i] = static_cast<uint8_t>(granted);
        budget -= granted * cost;
    }

    auto hasFeatInClean = [&clean](uint16_t id) {
        return std::find(clean.feats.begin(), clean.feats.end(), id) != clean.feats.end();
    };
    // Keep tempAttrs at aggregate level 0 (pre-level-1) so Feats::isLevelUpCandidate
    // evaluates Lv1 creation (nextCharacterLevel == 1, martialLevel == 1).
    CreatureAttributes tempAttrs;
    for (int i = 0; i < kAbilityCount; ++i) {
        tempAttrs.setAbilityScore(static_cast<Ability>(i), clean.abilities[i]);
    }
    if (cls) {
        for (auto f : cls->getGrantedFeats(1)) {
            uint16_t id = static_cast<uint16_t>(f);
            if (!hasFeatInClean(id) && id < 1024 && clean.feats.size() < 8) {
                clean.feats.push_back(id);
                tempAttrs.addFeat(f);
            }
        }
    }
    const bool featsLoaded = services.feats.get(FeatType::ArmourProfLight) != nullptr;
    int bonusPicked = 0;
    for (auto feat : raw.feats) {
        if (bonusPicked >= 1) {
            break;
        }
        if (feat == static_cast<uint16_t>(FeatType::ForceSensitive) || feat >= 1024 || hasFeatInClean(feat)) {
            continue;
        }
        const auto fType = static_cast<FeatType>(feat);
        if (featsLoaded) {
            if (!services.feats.get(fType)) {
                continue;
            }
            if (cls && !services.feats.isLevelUpCandidate(fType, tempAttrs, *cls)) {
                continue;
            }
        }
        clean.feats.push_back(feat);
        tempAttrs.addFeat(fType);
        ++bonusPicked;
    }
    clean.spells.clear();
    clean.items.clear();
    clean.goodEvil = 50;
    clean.xp = 0;
    clean.credits = 0;
    clean.baseHp = static_cast<int16_t>((cls && cls->hitdie() > 0) ? cls->hitdie() : defaultHitDie);
    clean.currentHp = 0;
    clean.baseFp = 0;
    return clean;
}

void CoopSession::hostHandleGuest(HostClient &client, const GuestCharacter &guest) {
    if (client.guestReceived) {
        return; // the host's record is the character from here on
    }
    auto findCaseKey = [](const auto &map, const std::string &target) {
        for (const auto &entry : map) {
            if (boost::iequals(entry.first, target)) {
                return entry.first;
            }
        }
        return std::string();
    };
    const std::string existingKey = findCaseKey(_guests, client.name);
    const std::string lookupName = existingKey.empty() ? client.name : existingKey;
    auto known = _guests.find(lookupName);
    auto owner = _guestOwners.find(lookupName);
    if (owner == _guestOwners.end()) {
        if (const std::string ownerKey = findCaseKey(_guestOwners, client.name); !ownerKey.empty()) {
            owner = _guestOwners.find(ownerKey);
        }
    }
    if (known != _guests.end() && owner != _guestOwners.end() && client.rejoinToken && owner->second == client.rejoinToken) {
        // A rejoin with the token the record belongs to: the host's copy is the current one.
        if (known->first != client.name) {
            _guests[client.name] = known->second;
            _guests.erase(known);
            _guestOwners[client.name] = client.rejoinToken;
            if (owner->first != client.name) {
                _guestOwners.erase(owner);
            }
            known = _guests.find(client.name);
        }
        client.guestReceived = true;
        client.requestOrder = _nextRequestOrder++;
        if (_authoritativeVault) {
            send(client.connection, encode(known->second));
        }
        info("Co-op: " + client.name + " rejoins as " + known->second.name);
        return;
    }
    if (known != _guests.end() || (owner != _guestOwners.end() && owner->second != 0)) {
        if (_authoritativeVault && owner != _guestOwners.end() && owner->second != 0) {
            warn("Co-op: refused " + client.name + ": registered vault character belongs to another token");
            hostReject(client, RejectReason::Declined, "character name is already registered on this server");
            return;
        }
        // Someone else's record under this name (their token is gone): the
        // name is only a label, and this player brings their own character.
        hostRetireGuest(lookupName, true);
    }
    GuestCharacter accepted = _authoritativeVault ? sanitizeNewDedicatedGuest(_game, guest) : guest;
    for (auto &item : accepted.items) {
        item.craft.flags &= static_cast<uint8_t>(~Item::kCraftFlagAttuned);
    }
    // ORIGIN-1: hosts/servers assign backgrounds; clients cannot self-grant one on join.
    accepted.originId.clear();
    accepted.originSkillMask = 0;
    // PROG-2 / ALIGN-1 / RACE-5: hosts/servers own Destiny, Tier V alignment & species rows and pools; strip client-forged ones on join.
    accepted.spells.erase(
        std::remove_if(accepted.spells.begin(), accepted.spells.end(), [](uint16_t sid) {
            return tactical_abilities::isDestinyAbility(static_cast<int>(sid)) ||
                   tactical_abilities::isAlignmentBoonAbility(static_cast<int>(sid)) ||
                   tactical_abilities::isSpeciesAbility(static_cast<int>(sid));
        }),
        accepted.spells.end());
    accepted.chargePools.erase(
        std::remove_if(accepted.chargePools.begin(), accepted.chargePools.end(), [](const net::GuestChargePool &p) {
            return p.id == sw5e::kSpeciesSecondHeartPoolId ||
                   p.id == sw5e::kSpeciesHitDicePoolId ||
                   p.id == sw5e::kSpeciesSavingFacePoolId ||
                   p.id == sw5e::kSpeciesDefiantPoolId ||
                   p.id == sw5e::kSpeciesInkCloudPoolId ||
                   p.id == sw5e::kSpeciesFearsomeRoarPoolId ||
                   p.id == sw5e::kSpeciesVenomousClawsPoolId ||
                   p.id == sw5e::kForceBondSharePoolId;
        }),
        accepted.chargePools.end());
    auto why = hostCheckGuest(accepted);
    if (!why.empty()) {
        warn("Co-op: refused " + client.name + "'s character: " + why);
        hostReject(client, RejectReason::Malformed, "character: " + why);
        return;
    }
    _guests[client.name] = accepted;
    _unloadedGuestItems.erase(client.name);
    _guestOwners[client.name] = client.rejoinToken;
    client.guestReceived = true;
    client.requestOrder = _nextRequestOrder++;
    hostTrimAbsentGuests();
    if (_authoritativeVault) {
        send(client.connection, encode(_guests[client.name]));
    }
    info("Co-op: " + client.name + " brings " + accepted.name + " (" + std::to_string(accepted.items.size()) + " items, " +
         std::to_string(accepted.credits) + " credits)");
}

void CoopSession::hostUpdateGuests() {
    if (_inModuleSnapshot) {
        return;
    }
    _standInPause = hostStandInPause();
    auto leader = _game.party().getLeader();
    uint64_t tick = _game.tickCount();
    int index = 0;
    for (auto &[connection, client] : _clients) {
        if (!client.welcomed || !client.guestReceived) {
            continue;
        }
        // Design, "Handshake" step 4: the host accepts or declines a new
        // player before their character enters the world, as in Story Mode.
        if (client.approval == HostClient::Approval::None && !client.trusted) {
            auto record = _guests.find(client.name);
            std::string character = record != _guests.end() ? record->second.name : client.name;
            if (_approver) {
                bool accept = _approver(CoopJoinRequest {client.clientId, client.name, std::string()});
                client.approval = accept ? HostClient::Approval::Accepted : HostClient::Approval::Declined;
            } else if (_config.askToJoin) {
                client.approval = HostClient::Approval::Pending;
                client.approvalTag.clear();
                client.approvalName = character + ", their own character";
                info("Co-op: " + client.name + " wants to join as " + client.approvalName + "; waiting for the host");
                hostQueueJoin(client);
            }
        }
        if (client.approval == HostClient::Approval::Declined) {
            if (client.slot.status != SlotStatus::Declined) {
                client.slot = SlotAssign();
                client.slot.status = SlotStatus::Declined;
                send(client.connection, encode(client.slot));
                hostReject(client, RejectReason::Declined, "the host declined the request");
            }
            continue;
        }
        if (client.approval == HostClient::Approval::Pending) {
            continue;
        }
        if (!client.approved) {
            hostMarkApproved(client); // accepted, or nobody to ask
        }
        std::shared_ptr<Creature> existing = client.guestId ? _game.getObjectById<Creature>(client.guestId) : nullptr;
        if (client.guestId && (!existing || !existing->isRuntimeLive())) {
            _game.services().game.reputes.setPvpGuest(client.guestId, false);
            _standInSource.erase(client.guestId);
            client.guestId = 0;
            existing.reset();
        }
        // Guests leave for scenes, as the stand-ins do, and come back beside
        // the host's leader (design, "Cutscenes and conversations").
        // A guest operating a handed-over terminal stays: it is the speaker.
        bool out = (_standInPause.empty() || (client.terminalControl && existing)) && leader;
        if (!out && existing) {
            hostDespawnGuest(client);
        } else if (out && !existing) {
            hostSpawnGuest(client, *leader, index);
        } else if (existing && tick >= client.guestSyncTick + kGuestSyncTicks) {
            hostSyncGuest(client, true);
        }
        ++index;
        if (client.slotAnswered) {
            hostSendSlot(client, false);
        }
    }
}

std::shared_ptr<Creature> CoopSession::hostSpawnGuest(HostClient &client, const Creature &leader, int index) {
    auto module = _game.module();
    auto record = _guests.find(client.name);
    if (!module || !module->area() || record == _guests.end()) {
        return nullptr;
    }
    if (!client.levelFloorChecked) {
        // Design, "Guest characters": a character arrives at the host's level.
        // A lower one gets the XP for it and takes the levels through its own
        // level-up screens (the host checks each); a higher one keeps its own.
        client.levelFloorChecked = true;
        auto pc = _game.party().actualPlayer();
        int hostLevel = pc ? pc->attributes().getAggregateLevel() : 0;
        int guestLevel = 0;
        for (const auto &entry : record->second.classes) {
            guestLevel += entry.level;
        }
        if (hostLevel > guestLevel && hostLevel > 1) {
            int floor = experienceForNextLevel(_game.services().resource.twoDas, std::min(hostLevel, kCoopGuestLevelCap) - 1);
            if (record->second.xp < floor) {
                record->second.xp = floor;
                info("Co-op: " + client.name + "'s " + record->second.name + " starts at the host's level " + std::to_string(hostLevel) +
                     " (" + std::to_string(floor) + " XP)");
            }
        }
    }
    const auto &guest = record->second;
    auto &area = *module->area();
    std::shared_ptr<Creature> creature;
    try {
        creature = _game.newCreature();
        creature->setTag("coop_guest_" + std::to_string(client.clientId));
        creature->setName(guest.name);
        creature->setGender(static_cast<Gender>(guest.gender));
        int chosenAppearance = guest.appearance;
        if (auto app2da = _game.services().resource.twoDas.get("appearance")) {
            bool validApp = chosenAppearance >= 0 && chosenAppearance < app2da->getRowCount();
            std::string mtype = validApp ? app2da->getString(chosenAppearance, "modeltype") : std::string();
            if (!validApp || (mtype != "B" && mtype != "F")) {
                int fallbackApp = (static_cast<Gender>(guest.gender) == Gender::Female) ? 92 : 137;
                if (fallbackApp < app2da->getRowCount()) {
                    chosenAppearance = fallbackApp;
                }
            }
        }
        creature->setAppearance(chosenAppearance);
        try {
            creature->loadAppearance();
        } catch (const std::exception &e) {
            warn(std::string("Co-op: a guest's appearance did not load: ") + e.what());
        }
        creature->setFaction(Faction::Player);
        creature->attributes() = guestAttributes(_game, guest);
        creature->setGoodEvilQuiet(guest.goodEvil);
        if (!guest.species.empty()) {
            if (const auto *spec = findPlayableSpecies(guest.species.speciesId)) {
                SpeciesLook look;
                look.speciesId = spec->id;
                look.headResRef = boost::to_lower_copy(guest.species.headResRef);
                look.skinVariant = guest.species.skinVariant;
                look.accentVariant = guest.species.accentVariant;
                creature->setSpeciesLook(look);
            }
        }
        if (!guest.originId.empty() && guest.originSkillMask != 0) {
            creature->setOrigin(guest.originId, guest.originSkillMask);
        }
        creature->restoreExhaustionLevel(
            std::min<int>(guest.exhaustionLevel, Creature::kMaxExhaustionLevel - 1));
        creature->setMaxHitPoints(guest.baseHp);
        int maximum = creature->maxHitPoints();
        creature->setCurrentHitPoints(guest.currentHp > 0 ? std::min<int>(guest.currentHp, maximum) : maximum);
        creature->addBaseForcePoints(guest.baseFp);
        creature->setCurrentForcePoints(creature->maxForcePoints());
        creature->setXP(guest.xp);
        auto &unloaded = _unloadedGuestItems[client.name];
        unloaded.clear();
        for (const auto &entry : guest.items) {
            std::string loadResRef = entry.resref;
            bool remappedChassis = false;
            if (!_game.services().resource.gffs.get(loadResRef, resource::ResType::Uti)) {
                if (!entry.craft.craftId.empty()) {
                    const std::string alt = crossEpochCraftChassisResRef(loadResRef);
                    if (!alt.empty() && _game.services().resource.gffs.get(alt, resource::ResType::Uti)) {
                        loadResRef = alt;
                        remappedChassis = true;
                        info("Co-op: remapped cross-epoch crafted item '" + entry.resref + "' -> '" + loadResRef +
                             "' (" + entry.craft.craftId + ") for " + client.name);
                    }
                }
                if (!remappedChassis) {
                    if (unloaded.size() < kMaxGuestItems) {
                        unloaded.push_back(entry);
                    }
                    info("Co-op: preserving cross-epoch item '" + entry.resref + "' for " + client.name);
                    continue;
                }
            }
            auto item = _game.newItemFromBlueprint(loadResRef);
            if (!item || itemResRef(*item).empty()) {
                if (item) {
                    _game.destroyRuntimeObjectGraph(item);
                }
                if (unloaded.size() < kMaxGuestItems) {
                    unloaded.push_back(entry);
                }
                info("Co-op: preserving unloaded item '" + entry.resref + "' for " + client.name);
                continue;
            }
            item->setStackSize(entry.stack);
            if (entry.upgrades != 0) {
                item->setUpgrades(entry.upgrades);
            }
            if (!remappedChassis && entry.modelVariation >= 0) {
                item->setModelVariation(entry.modelVariation);
            }
            net::ItemCraftMeta craftMeta = entry.craft;
            if (remappedChassis) {
                craftMeta.modelVar = -1;
                craftMeta.textureVar = -1;
            }
            applyItemCraftMeta(*item, craftMeta);
            if (entry.slot != kGuestInventory) {
                if (!creature->equip(entry.slot, item)) {
                    creature->addItem(item);
                }
            } else {
                creature->addItem(item);
            }
        }
        creature->refreshEquippedItems();
        if (!guest.chargePools.empty()) {
            std::vector<sw5e::ChargePool> pools;
            for (const auto &pool : guest.chargePools) {
                pools.push_back(sw5e::ChargePool {pool.id, pool.max, pool.current,
                                                  pool.refill == 0 ? sw5e::RestKind::Short : sw5e::RestKind::Long, pool.amount});
            }
            creature->setChargePools(pools);
        }
        creature->syncSuperiorityPool();
        hostApplyDestinyToGuest(client.name, creature.get(), &record->second);
        hostApplyAlignBoonsToGuest(client.name, creature.get(), &record->second);
        creature->syncSpeciesTraitsState();
        // Keep fallen guest bodies revivable on the walkmesh (never decaying into body bags at 3s).
        creature->setDestroyable(false, true, true);
        // Outside the party table (K2's puppet mechanism): scripts that count
        // or check the party still see the host's party.
        creature->setPuppet(true);
    } catch (const std::exception &e) {
        warn(std::string("Co-op: cannot build a guest's character: ") + e.what());
        return nullptr;
    }
    // Back after a scene or a save: where it stood, while that spot still
    // joins the leader; else beside the leader without overlapping NPCs or guests.
    auto minCreatureClearance = [&](const glm::vec3 &pos) -> float {
        float best = std::numeric_limits<float>::infinity();
        for (const auto &obj : area.objects()) {
            if (!obj || obj.get() == creature.get() || obj->type() != ObjectType::Creature || obj->isDead() ||
                !obj->visible() || isDedicatedHostDummy(*obj)) {
                continue;
            }
            float d = glm::distance(glm::vec2(pos.x, pos.y), glm::vec2(obj->position().x, obj->position().y));
            best = std::min(best, d);
        }
        return best;
    };
    auto isReachableFrom = [&](const glm::vec3 &from, const glm::vec3 &to) -> bool {
        auto &pathfinder = area.pathfinder();
        if (pathfinder.uni.regions.empty()) {
            return true;
        }
        if (!pathExists(pathfinder, from, to)) {
            return false;
        }
        area.refreshPathBarriers();
        bool slot = std::any_of(pathfinder.paths.begin(), pathfinder.paths.end(), [](const AStarPath &path) { return !path.active; });
        if (!slot) {
            return true;
        }
        if (auto path = createPath(pathfinder, from, to)) {
            releasePath(pathfinder, *path);
            return true;
        }
        return false;
    };
    auto trySnapClearSpot = [&](const glm::vec3 &anchor, const glm::vec3 &cand, float radiusLimit, glm::vec3 &outPos, float &outClearance) -> bool {
        creature->setPosition(cand);
        if (!area.snapObjectToWalkmeshSafe(*creature, 0.75f, radiusLimit)) {
            return false;
        }
        glm::vec3 snapped = creature->position();
        if (glm::distance(glm::vec2(snapped.x, snapped.y), glm::vec2(cand.x, cand.y)) > radiusLimit + 0.5f) {
            return false;
        }
        if (std::abs(snapped.z - anchor.z) > 0.65f) {
            return false;
        }
        auto &sceneGraph = _game.services().scene.graphs.get(kSceneMain);
        scene::Collision walkCol;
        if (sceneGraph.testWalk(
                glm::vec3(anchor.x, anchor.y, anchor.z + 0.5f),
                glm::vec3(snapped.x, snapped.y, snapped.z + 0.5f),
                creature.get(), walkCol)) {
            return false;
        }
        if (!isReachableFrom(snapped, leader.position())) {
            return false;
        }
        outPos = snapped;
        outClearance = minCreatureClearance(snapped);
        return true;
    };

    bool returned = hostPlaceAtAwaySpot(client, *creature, leader);
    bool placed = returned;
    if (returned && minCreatureClearance(creature->position()) < 1.15f) {
        glm::vec3 basePos = creature->position();
        glm::vec3 bestPos = basePos;
        float bestClearance = minCreatureClearance(basePos);
        bool adjusted = false;
        for (float ring : {1.6f, 2.4f}) {
            for (int k = 0; k < 8 && !adjusted; ++k) {
                float ang = static_cast<float>((k + index) % 8) * (glm::two_pi<float>() / 8.0f);
                glm::vec3 cand(basePos.x + ring * std::cos(ang), basePos.y + ring * std::sin(ang), basePos.z);
                glm::vec3 snapped;
                float clr = 0.0f;
                if (trySnapClearSpot(basePos, cand, 2.5f, snapped, clr) && clr > bestClearance) {
                    bestClearance = clr;
                    bestPos = snapped;
                    if (clr >= 1.25f) {
                        adjusted = true;
                    }
                }
            }
            if (adjusted) {
                break;
            }
        }
        creature->setPosition(bestPos);
    }
    if (!placed) {
        std::vector<glm::vec2> candidates = coopStandInOffsets(leader.getFacing(), index);
        for (float ring : {1.8f, 2.8f}) {
            for (int k = 0; k < 8; ++k) {
                float ang = static_cast<float>((k + index) % 8) * (glm::two_pi<float>() / 8.0f);
                candidates.emplace_back(ring * std::cos(ang), ring * std::sin(ang));
            }
        }
        bool haveBest = false;
        bool bestClearOk = false;
        float bestClearance = -1.0f;
        float bestLeaderDist = std::numeric_limits<float>::infinity();
        glm::vec3 bestPos = leader.position();
        for (const auto &offset : candidates) {
            glm::vec3 cand = leader.position() + glm::vec3(offset, 0.0f);
            glm::vec3 snapped;
            float clr = 0.0f;
            if (!trySnapClearSpot(leader.position(), cand, 2.5f, snapped, clr)) {
                continue;
            }
            bool clearOk = clr >= 1.35f;
            float ldist = glm::distance(glm::vec2(snapped.x, snapped.y), glm::vec2(leader.position().x, leader.position().y));
            bool better = !haveBest ||
                          (clearOk != bestClearOk ? clearOk : (clearOk ? ldist < bestLeaderDist : clr > bestClearance));
            if (better) {
                haveBest = true;
                bestClearOk = clearOk;
                bestClearance = clr;
                bestLeaderDist = ldist;
                bestPos = snapped;
                if (clearOk && ldist <= 3.5f) {
                    break;
                }
            }
        }
        if (haveBest) {
            creature->setPosition(bestPos);
            placed = true;
        }
    }
    if (!placed) {
        creature->setPosition(leader.position());
        area.snapObjectToWalkmeshSafe(*creature, 0.55f, 14.0f);
    }
    if (!returned) {
        creature->setFacing(leader.getFacing());
    }
    area.add(creature);
    client.guestId = creature->id();
    client.guestSyncTick = _game.tickCount();
    _standInSource[creature->id()] = creature->id();
    _game.services().game.reputes.setPvpGuest(creature->id(), true);
    if (client.phaseId == 0) {
        client.phaseId = hostResolveInitialPhase(client);
    }
    if (client.phaseId != 0) {
        _game.services().game.reputes.setPhase(creature->id(), client.phaseId);
    }
    info("Co-op: " + client.name + "'s " + guest.name + " is in " + module->name() + " (id " + std::to_string(creature->id()) + ")");
    return creature;
}

void CoopSession::hostSyncGuest(HostClient &client, bool sendIt) {
    auto record = _guests.find(client.name);
    auto creature = client.guestId ? _game.getObjectById<Creature>(client.guestId) : nullptr;
    if (record == _guests.end()) {
        return;
    }
    auto &guest = record->second;
    if (creature) {
        writeAttributes(creature->attributes(), guest);
        guest.xp = static_cast<int32_t>(creature->xp());
        guest.baseHp = static_cast<int16_t>(std::clamp(creature->hitPoints(), 1, 32767));
        const int realHp = creature->currentHitPoints() - creature->temporaryHitPoints();
        guest.currentHp = creature->isDead() ? 1 : static_cast<int16_t>(std::clamp(realHp, 1, 32767));
        guest.baseFp = static_cast<int16_t>(std::clamp(creature->forcePoints(), 0, 32767));
        guest.goodEvil = static_cast<uint8_t>(creature->goodEvil());
        const int syncedEx = creature->isDead()
                                 ? std::min(creature->exhaustionLevel(), Creature::kMaxExhaustionLevel - 1)
                                 : creature->exhaustionLevel();
        guest.exhaustionLevel = static_cast<uint8_t>(std::clamp(syncedEx, 0, Creature::kMaxExhaustionLevel));
        // COMBAT-2: pools ride in the record, so a reconnect does not refill them.
        guest.chargePools.clear();
        constexpr int kMaxWirePool = static_cast<int>(net::kMaxGuestChargePoolValue);
        for (const auto &pool : creature->chargePools()) {
            if (pool.id == sw5e::kForceBondSharePoolId) {
                continue; // Transient pair-bound pool: never exported in guest vault state
            }
            if (guest.chargePools.size() >= net::kMaxGuestChargePools) {
                break;
            }
            const int clampedMax = std::clamp(pool.max, 1, kMaxWirePool);
            guest.chargePools.push_back(net::GuestChargePool {
                pool.id,
                static_cast<uint8_t>(clampedMax),
                static_cast<uint8_t>(std::clamp(pool.current, 0, clampedMax)),
                static_cast<uint8_t>(pool.refill == sw5e::RestKind::Short ? 0 : 1),
                static_cast<uint8_t>(std::clamp(pool.refillAmount, 0, kMaxWirePool))});
        }
        const auto &sp = creature->speciesLook();
        if (!sp.empty()) {
            guest.species.speciesId = sp.speciesId;
            guest.species.headResRef = sp.headResRef;
            guest.species.skinVariant = sp.skinVariant;
            guest.species.accentVariant = sp.accentVariant;
        } else {
            guest.species = net::SpeciesLookData {};
        }
        guest.originId = creature->originId();
        guest.originSkillMask = creature->originSkillMask();
        if (creature->destinyConfigured()) {
            auto dit = _destinyState.find(boost::to_lower_copy(client.name));
            if (dit != _destinyState.end() && dit->second.configured) {
                dit->second.point = creature->hasDestinyPoint();
                dit->second.enemyPoint = creature->hasDestinyEnemyPoint();
                dit->second.finalActive = creature->destinyFinal();
                dit->second.windowUntilSec = creature->destinyWindowRemaining() > 0.0f
                                                 ? (_destinyClockSec + creature->destinyWindowRemaining())
                                                 : 0.0;
                dit->second.finalCooldownUntilSec = creature->destinyFinalCooldownRemaining() > 0.0f
                                                        ? (_destinyClockSec + creature->destinyFinalCooldownRemaining())
                                                        : 0.0;
                dit->second.selfAdvantageUntilSec = creature->hasDestinySelfAdvantage()
                                                        ? (_destinyClockSec + creature->destinySelfAdvantageRemaining())
                                                        : 0.0;
                dit->second.guardTargetId = creature->destinyGuardSeconds() > 0.0f ? creature->destinyGuardTargetId() : 0u;
                dit->second.guardUntilSec = creature->destinyGuardSeconds() > 0.0f
                                                ? (_destinyClockSec + creature->destinyGuardSeconds())
                                                : 0.0;
                dit->second.skillMask = creature->destinySkillMask();
                dit->second.allSavesBonus = creature->destinyAllSavesBonus();
            }
        }
        if (creature->lightTier5Boon() != sw5e::LightTier5Boon::None ||
            creature->darkTier5Boon() != sw5e::DarkTier5Boon::None) {
            auto &ab = _alignBoonState[boost::to_lower_copy(client.name)];
            if (ab.light == sw5e::LightTier5Boon::None &&
                creature->lightTier5Boon() != sw5e::LightTier5Boon::None) {
                ab.light = creature->lightTier5Boon();
            }
            if (ab.dark == sw5e::DarkTier5Boon::None &&
                creature->darkTier5Boon() != sw5e::DarkTier5Boon::None) {
                ab.dark = creature->darkTier5Boon();
            }
            if (ab.dark == sw5e::DarkTier5Boon::PowerMastery &&
                ab.masterySpell == 0 &&
                creature->alignMasterySpell() != 0) {
                ab.masterySpell = creature->alignMasterySpell();
            }
        }
        guest.items.clear();
        for (const auto &[slot, item] : creature->equipment()) {
            auto resref = item ? itemResRef(*item) : std::string();
            if (!resref.empty() && slot >= 0 && slot <= 30 && guest.items.size() < kMaxGuestItems) {
                guest.items.push_back({resref, static_cast<uint16_t>(std::clamp(item->stackSize(), 1, 65535)), static_cast<uint8_t>(slot),
                                       item->upgrades(), static_cast<int16_t>(std::clamp(item->modelVariation(), -1, 1000)),
                                       itemCraftMetaFromItem(*item)});
            }
        }
        for (const auto &item : creature->items()) {
            auto resref = item ? itemResRef(*item) : std::string();
            if (!resref.empty() && guest.items.size() < kMaxGuestItems) {
                guest.items.push_back({resref, static_cast<uint16_t>(std::clamp(item->stackSize(), 1, 65535)), kGuestInventory,
                                       item->upgrades(), static_cast<int16_t>(std::clamp(item->modelVariation(), -1, 1000)),
                                       itemCraftMetaFromItem(*item)});
            }
        }
        if (auto uit = _unloadedGuestItems.find(client.name); uit != _unloadedGuestItems.end()) {
            for (const auto &preserved : uit->second) {
                if (guest.items.size() >= kMaxGuestItems) {
                    break;
                }
                guest.items.push_back(preserved);
            }
        }
    }
    client.guestSyncTick = _game.tickCount();
    if (sendIt) {
        // The guest's machine keeps the character (Diablo-style): it saves
        // what the host sends.
        auto bytes = encode(guest);
        if (bytes != client.guestSent && bytes.size() <= kMaxGuestCharacterBytes) {
            client.guestSent = bytes;
            send(client.connection, bytes);
        }
    }
}

void CoopSession::hostDespawnGuest(HostClient &client) {
    if (!client.guestId) {
        return;
    }
    hostSyncGuest(client, true);
    if (client.storeOpen) {
        hostSendStore(client, false);
        client.storeOpen = 0;
    }
    if (client.benchOpen) {
        hostSendBench(client, false);
        client.benchOpen = 0;
    }
    if (client.viewing) {
        hostSendContainer(client, false);
        client.viewing = 0;
        client.viewSent.clear();
    }
    uint32_t id = client.guestId;
    client.guestId = 0;
    _standInSource.erase(id);
    _game.services().game.reputes.setPvpGuest(id, false);
    auto creature = _game.getObjectById<Creature>(id);
    auto module = _game.module();
    if (creature && module && module->area()) {
        hostRememberAwaySpot(client, *creature);
        if (creature->destinyConfigured()) {
            auto dit = _destinyState.find(boost::to_lower_copy(client.name));
            if (dit != _destinyState.end()) {
                snapshotDestinyTransient(*creature, dit->second, _destinyClockSec);
            }
        }
        tactical_abilities::clearProjectedGuardianAuras(_game, *creature);
        creature->clearAllActions();
        module->area()->destroyObject(*creature);
        flushDestroyedObjects(*module->area());
    }
}

void CoopSession::onPartyXP(int amount) {
    if (!isHost() || !freeMode() || amount <= 0) {
        return;
    }
    // Design, "XP: mirrors the host": each guest gets the same award.
    for (auto &[connection, client] : _clients) {
        auto record = _guests.find(client.name);
        if (!client.guestReceived || record == _guests.end()) {
            continue;
        }
        record->second.xp = static_cast<int32_t>(std::min<int64_t>(static_cast<int64_t>(record->second.xp) + amount, INT32_MAX));
        if (auto creature = client.guestId ? _game.getObjectById<Creature>(client.guestId) : nullptr) {
            creature->setXP(record->second.xp);
        }
    }
}

void CoopSession::hostSendGuestInventory(HostClient &client) {
    auto creature = client.guestId ? _game.getObjectById<Creature>(client.guestId) : nullptr;
    auto record = _guests.find(client.name);
    if (!client.welcomed || client.moduleGeneration != _generation || !creature || record == _guests.end()) {
        return;
    }
    // A guest's own bag and credits (design, "separate per player").
    SharedInventory inventory;
    inventory.owner = creature->id();
    inventory.credits = record->second.credits;
    for (const auto &item : creature->items()) {
        auto resref = item ? itemResRef(*item) : std::string();
        if (resref.empty() || inventory.items.size() >= kMaxInventoryItems) {
            continue;
        }
        InventoryItem entry;
        entry.id = item->id();
        entry.resref = resref;
        entry.stack = static_cast<uint16_t>(std::clamp(item->stackSize(), 1, 65535));
        entry.flags = item->activateSpell() ? kInventoryUsable : 0;
        entry.craft = itemCraftMetaFromItem(*item);
        inventory.items.push_back(std::move(entry));
    }
    auto bytes = encode(inventory);
    if (bytes != client.inventorySent) {
        client.inventorySent = bytes;
        send(client.connection, bytes);
    }
}

// Stores (design, "Stores": guests buy and sell with their own credits; the
// stock is shared, so a unique item one player buys is gone for everyone)

bool CoopSession::hostOpenGuestStore(HostClient &client, const std::shared_ptr<Object> &merchant) {
    auto module = _game.module();
    if (!merchant || !module || !module->area()) {
        return false;
    }
    auto &area = *module->area();
    std::shared_ptr<Store> store;
    auto tag = storeTagFromDialog(_game, merchant->conversation());
    if (!tag.empty()) {
        store = std::dynamic_pointer_cast<Store>(area.getObjectByTag(tag));
    }
    if (!store) {
        auto stores = area.getObjectsByType(ObjectType::Store);
        if (stores.size() == 1) {
            store = std::static_pointer_cast<Store>(stores.front());
        }
    }
    if (!store) {
        warn("Co-op: no store found for " + merchant->tag() + (tag.empty() ? std::string() : " (tag " + tag + ")"));
        return false;
    }
    client.storeOpen = store->id();
    client.storeMerchant = merchant->id();
    client.storeSent.clear();
    info("Co-op: " + client.name + " browses " + store->tag());
    hostSendStore(client, true);
    return true;
}

void CoopSession::hostSendStore(HostClient &client, bool open) {
    StoreView view;
    view.store = client.storeOpen;
    view.open = open;
    // Free Mode: the guest's own wallet. Story Mode: the shared party pool.
    auto record = _guests.find(client.name);
    view.credits = freeMode() ? (record != _guests.end() ? record->second.credits : 0) : _game.party().gold();
    auto store = open ? _game.getObjectById<Store>(client.storeOpen) : nullptr;
    auto actor = hostControlledId(client) ? _game.getObjectById<Creature>(hostControlledId(client)) : nullptr;
    // Story Mode: the actor's non-equipped items are the shared party
    // inventory (Party::sharedInventoryReceiver), not just what this one
    // companion happens to be carrying.
    auto inventoryOwner = actor ? _game.party().sharedInventoryReceiver(actor) : nullptr;
    if (!view.store) {
        return;
    }
    if (store && actor && inventoryOwner) {
        StoreSession session(_game);
        session.open(store, actor, 0, 0);
        for (const auto &item : store->items()) {
            auto resref = item ? itemResRef(*item) : std::string();
            if (resref.empty() || view.stock.size() >= kMaxStoreItems) {
                continue;
            }
            view.stock.push_back({item->id(), resref, static_cast<uint16_t>(std::clamp(item->stackSize(), 1, 65535)),
                                  session.buyPrice(*item)});
        }
        for (const auto &item : inventoryOwner->items()) {
            auto resref = item ? itemResRef(*item) : std::string();
            if (resref.empty() || !session.isSellable(*item) || view.sellable.size() >= kMaxStoreItems) {
                continue;
            }
            view.sellable.push_back({item->id(), resref, static_cast<uint16_t>(std::clamp(item->stackSize(), 1, 65535)),
                                     session.sellPrice(*item)});
        }
    } else {
        view.open = false;
    }
    auto bytes = encode(view);
    if (bytes != client.storeSent) {
        client.storeSent = bytes;
        send(client.connection, bytes);
    }
}

CommandReject CoopSession::hostStoreCommand(HostClient &client, const Command &command, bool &handled) {
    handled = true;
    if (command.type != CommandType::StoreBuy && command.type != CommandType::StoreSell && command.type != CommandType::StoreClose) {
        handled = false;
        return CommandReject::None;
    }
    if (!client.storeOpen || command.target != client.storeOpen) {
        return CommandReject::StoreClosed;
    }
    if (command.type == CommandType::StoreClose) {
        hostSendStore(client, false);
        client.storeOpen = 0;
        client.storeMerchant = 0;
        return CommandReject::None;
    }
    bool story = !freeMode();
    auto store = _game.getObjectById<Store>(client.storeOpen);
    auto actor = hostControlledId(client) ? _game.getObjectById<Creature>(hostControlledId(client)) : nullptr;
    auto record = _guests.find(client.name);
    auto anchor = client.storeMerchant ? _game.getObjectById(client.storeMerchant) : nullptr;
    if (!anchor) {
        anchor = store;
    }
    auto outOfReach = [](const glm::vec3 &a, const glm::vec3 &b) {
        const float dx = a.x - b.x;
        const float dy = a.y - b.y;
        return (dx * dx + dy * dy) > (8.0f * 8.0f);
    };
    if (!store || !actor || actor->isDead() || actor->isInCombat() ||
        outOfReach(actor->position(), anchor->position()) || (!story && record == _guests.end())) {
        hostSendStore(client, false);
        client.storeOpen = 0;
        client.storeMerchant = 0;
        return CommandReject::StoreClosed;
    }
    // Story Mode debits/credits the shared party pool and inventory
    // (Party::sharedInventoryReceiver); Free Mode uses the guest's own.
    auto inventoryOwner = story ? _game.party().sharedInventoryReceiver(actor) : actor;
    StoreSession session(_game);
    session.open(store, actor, 0, 0);
    auto item = _game.getObjectById<Item>(static_cast<uint32_t>(command.param));
    if (command.type == CommandType::StoreBuy) {
        const auto &stock = store->items();
        if (!store->sellsToPlayer()) {
            return CommandReject::StoreClosed;
        }
        if (!item || std::find(stock.begin(), stock.end(), item) == stock.end()) {
            return CommandReject::ItemUnavailable; // someone else bought it first
        }
        int price = session.buyPrice(*item);
        int credits = story ? _game.party().gold() : record->second.credits;
        if (credits < price) {
            return CommandReject::NotEnoughCredits;
        }
        if (story) {
            _game.party().takeGold(price);
        } else {
            record->second.credits -= price;
        }
        auto bought = _game.newItemClone(*item);
        bought->setStackSize(1);
        bought->setInfinite(false);
        bought->setOwner(0);
        bought->setCraftAttuned(false);
        inventoryOwner->addItem(bought);
        if (!item->isInfinite()) {
            bool last = false;
            store->removeItem(item, last);
            if (last) {
                _game.destroyRuntimeObjectGraph(item);
            }
        }
        info("Co-op: " + client.name + " bought " + bought->tag() + " for " + std::to_string(price) + " (" +
             std::to_string(credits - price) + " left)");
    } else {
        const auto &owned = inventoryOwner->items();
        if (!store->buysFromPlayer()) {
            return CommandReject::StoreClosed;
        }
        if (!item || std::find(owned.begin(), owned.end(), item) == owned.end() || !session.isSellable(*item)) {
            return CommandReject::ItemUnavailable;
        }
        int price = session.sellPrice(*item);
        auto sold = _game.newItemClone(*item);
        sold->setStackSize(1);
        sold->setInfinite(false);
        sold->setOwner(0);
        sold->setCraftAttuned(false);
        store->addItem(sold);
        bool last = false;
        inventoryOwner->removeItem(item, last);
        if (last) {
            _game.destroyRuntimeObjectGraph(item);
        }
        if (story) {
            _game.party().giveGold(price);
        } else {
            record->second.credits = std::min(kMaxGuestCredits, record->second.credits + price);
        }
        info("Co-op: " + client.name + " sold " + sold->tag() + " for " + std::to_string(price));
    }
    hostSendStore(client, true);
    // Every other guest trading here sees the stock change.
    for (auto &[connection, other] : _clients) {
        if (&other != &client && other.storeOpen == client.storeOpen) {
            hostSendStore(other, true);
        }
    }
    return CommandReject::None;
}

namespace {

/** Free Mode clients whose character has arrived, in the order they joined. */
template <class Clients>
std::vector<const typename Clients::mapped_type *> seatedClients(const Clients &clients, int seats) {
    std::vector<const typename Clients::mapped_type *> result;
    for (const auto &[connection, client] : clients) {
        if (client.welcomed && client.guestReceived) {
            result.push_back(&client);
        }
    }
    // Client ids are handed out in join order; the map is keyed by connection.
    std::sort(result.begin(), result.end(), [](const auto *left, const auto *right) {
        return left->clientId < right->clientId;
    });
    if (static_cast<int>(result.size()) > seats) {
        result.resize(std::max(0, seats));
    }
    return result;
}

} // namespace

std::vector<std::shared_ptr<Creature>> CoopSession::partySeatGuests() const {
    std::vector<std::shared_ptr<Creature>> result;
    if (!isHost() || !freeMode() || _config.partySeats <= 0) {
        return result;
    }
    for (const auto *client : seatedClients(_clients, _config.partySeats)) {
        if (auto creature = client->guestId ? _game.getObjectById<Creature>(client->guestId) : nullptr) {
            result.push_back(std::move(creature));
        }
    }
    return result;
}

int CoopSession::partySeatsTaken() const {
    if (!isHost() || !freeMode() || _config.partySeats <= 0) {
        return 0;
    }
    return static_cast<int>(seatedClients(_clients, _config.partySeats).size());
}

std::vector<GuestRosterEntry> CoopSession::guestList() const {
    std::vector<GuestRosterEntry> result;
    if (!freeMode()) {
        return result;
    }
    if (isClient()) {
        for (const auto &entry : _roster) {
            if (entry.name != _guest.name) {
                result.push_back(entry);
            }
        }
        return result;
    }
    for (const auto &[connection, client] : _clients) {
        auto record = _guests.find(client.name);
        if (!client.welcomed || !client.guestReceived || record == _guests.end()) {
            continue;
        }
        GuestRosterEntry entry;
        entry.name = record->second.name.substr(0, 32);
        int level = 0;
        for (const auto &clazz : record->second.classes) {
            level += clazz.level;
        }
        entry.hp = record->second.currentHp > 0 ? record->second.currentHp : record->second.baseHp;
        entry.maxHp = record->second.baseHp;
        entry.present = false;
        if (auto creature = client.guestId ? _game.getObjectById<Creature>(client.guestId) : nullptr) {
            entry.hp = static_cast<int16_t>(std::clamp(creature->currentHitPoints(), -32768, 32767));
            entry.maxHp = static_cast<int16_t>(std::clamp(creature->maxHitPoints(), 0, 32767));
            level = creature->attributes().getAggregateLevel();
            entry.present = true;
        }
        entry.level = static_cast<uint8_t>(std::clamp(level, 1, 50));
        if (result.size() < 16) {
            result.push_back(std::move(entry));
        }
    }
    return result;
}

std::vector<GuestRosterEntry> CoopSession::guestListForPhase(uint32_t phaseId) const {
    std::vector<GuestRosterEntry> result;
    if (!freeMode() || isClient()) {
        return result;
    }
    for (const auto &[connection, client] : _clients) {
        auto record = _guests.find(client.name);
        if (!client.welcomed || !client.guestReceived || record == _guests.end()) {
            continue;
        }
        if ((phaseId != 0 || client.phaseId != 0) && client.phaseId != phaseId) {
            continue;
        }
        GuestRosterEntry entry;
        entry.name = record->second.name.substr(0, 32);
        int level = 0;
        for (const auto &clazz : record->second.classes) {
            level += clazz.level;
        }
        entry.hp = record->second.currentHp > 0 ? record->second.currentHp : record->second.baseHp;
        entry.maxHp = record->second.baseHp;
        entry.present = false;
        if (auto creature = client.guestId ? _game.getObjectById<Creature>(client.guestId) : nullptr) {
            entry.hp = static_cast<int16_t>(std::clamp(creature->currentHitPoints(), -32768, 32767));
            entry.maxHp = static_cast<int16_t>(std::clamp(creature->maxHitPoints(), 0, 32767));
            level = creature->attributes().getAggregateLevel();
            entry.present = true;
        }
        entry.level = static_cast<uint8_t>(std::clamp(level, 1, 50));
        if (result.size() < 16) {
            result.push_back(std::move(entry));
        }
    }
    return result;
}

void CoopSession::hostSendRoster() {
    bool anyPhased = _isolateNewGuests || std::any_of(_clients.begin(), _clients.end(), [](const auto &entry) {
        return entry.second.phaseId != 0;
    });
    if (!anyPhased) {
        GuestRoster roster;
        roster.entries = guestList();
        auto bytes = encode(roster);
        if (bytes == _rosterSent) {
            return;
        }
        _rosterSent = bytes;
        for (auto &[connection, client] : _clients) {
            if (client.welcomed) {
                send(connection, bytes);
            }
        }
        return;
    }
    for (auto &[connection, client] : _clients) {
        if (!client.welcomed) {
            continue;
        }
        GuestRoster roster;
        roster.entries = guestListForPhase(client.phaseId);
        auto bytes = encode(roster);
        if (bytes == client.rosterSent) {
            continue;
        }
        client.rosterSent = std::move(bytes);
        send(connection, client.rosterSent);
    }
}

// Store and minigame prompts (design, "Store and minigame prompts for
// non-hosts"): a guest who clicks an NPC whose conversation leads to a
// store or a minigame gets a prompt instead. The dialog's own scripts never
// run, so no story state changes; a guest's Pazaak wagers only its own
// credits, and module minigames (swoop races, turrets) stay the host's.

namespace {

/** Largest Pazaak wager a guest's own game takes. */
constexpr int32_t kGuestPazaakMaxWager = 100;

OfferKind offerKindFromDialog(Game &game, const std::string &dialogResRef) {
    if (dialogResRef.empty()) {
        return OfferKind::None;
    }
    auto &routines = game.routines();
    int openStore = routines.getIndexByName("OpenStore");
    int playPazaak = routines.getIndexByName("PlayPazaak");
    int startNewModule = routines.getIndexByName("StartNewModule");
    OfferKind kind = OfferKind::None;
    try {
        auto dialog = game.services().resource.dialogs.get(boost::to_lower_copy(dialogResRef));
        if (!dialog) {
            return OfferKind::None;
        }
        for (const auto *nodes : {&dialog->entries, &dialog->replies}) {
            for (const auto &node : *nodes) {
                for (const auto *name : {&node.script, &node.script2}) {
                    if (name->empty()) {
                        continue;
                    }
                    auto program = game.services().resource.scripts.get(boost::to_lower_copy(*name));
                    if (!program) {
                        continue;
                    }
                    bool minigameModule = false;
                    for (const auto &instruction : program->instructions()) {
                        if (instruction.type == script::InstructionType::CONSTS) {
                            auto value = boost::to_lower_copy(instruction.strValue);
                            minigameModule = minigameModule || (value.size() > 2 && value.compare(value.size() - 2, 2, "mg") == 0);
                        } else if (instruction.type == script::InstructionType::ACTION) {
                            if (instruction.routine == openStore) {
                                return OfferKind::Store;
                            }
                            if (instruction.routine == playPazaak) {
                                kind = OfferKind::Pazaak;
                            } else if (instruction.routine == startNewModule && minigameModule && kind == OfferKind::None) {
                                kind = OfferKind::MiniGame;
                            }
                        }
                    }
                }
            }
        }
    } catch (const std::exception &) {
        return OfferKind::None;
    }
    return kind;
}

std::string refusalText(const Object &npc, OfferKind kind) {
    auto name = npc.name().empty() ? npc.tag() : npc.name();
    return name.substr(0, 64) + (kind == OfferKind::Pazaak ? " won't play Pazaak right now" : " won't trade right now");
}

} // namespace

bool CoopSession::hostDialogReaches(HostClient &client, const Object &npc, OfferKind kind) {
    uint32_t saved = _pcSpeaker;
    _pcSpeaker = hostControlledId(client);
    bool reaches = coopDialogReachesOffer(_game, npc, kind);
    _pcSpeaker = saved;
    return reaches;
}

bool CoopSession::hostRefusesTrade(HostClient &client, const Object &merchant) {
    if (offerKindFromDialog(_game, merchant.conversation()) != OfferKind::Store || hostDialogReaches(client, merchant, OfferKind::Store)) {
        return false;
    }
    hostNotice(client, NoticeKind::Refusal, refusalText(merchant, OfferKind::Store));
    info("Co-op: " + merchant.tag() + " won't trade with " + client.name + " right now");
    return true;
}

bool CoopSession::hostOfferGuest(HostClient &client, const std::shared_ptr<Object> &npc) {
    if (!npc) {
        return false;
    }
    auto kind = offerKindFromDialog(_game, npc->conversation());
    if (kind == OfferKind::None) {
        return false;
    }
    if ((kind == OfferKind::Store || kind == OfferKind::Pazaak) && !hostDialogReaches(client, *npc, kind)) {
        // The retail conversation would not get there now (a quest not done,
        // a merchant who refuses): no prompt, a notice instead.
        if (kind == OfferKind::Store && hostDialogReaches(client, *npc, OfferKind::Pazaak)) {
            kind = OfferKind::Pazaak;
        } else {
            hostNotice(client, NoticeKind::Refusal, refusalText(*npc, kind));
            client.offer = Offer();
            info("Co-op: " + npc->tag() + " won't " + (kind == OfferKind::Store ? "trade" : "play Pazaak") + " with " + client.name + " right now");
            return true;
        }
    }
    auto record = _guests.find(client.name);
    Offer offer;
    offer.kind = kind;
    offer.target = npc->id();
    offer.name = (npc->name().empty() ? npc->tag() : npc->name()).substr(0, 64);
    offer.maximumWager = kind == OfferKind::Pazaak && record != _guests.end() ? std::min(record->second.credits, kGuestPazaakMaxWager) : 0;
    client.offer = offer;
    client.pazaakPlaying = false;
    send(client.connection, encode(offer));
    info("Co-op: offered " + client.name + " a " +
         (kind == OfferKind::Store ? "store" : kind == OfferKind::Pazaak ? "Pazaak game" : "minigame") + " at " + npc->tag());
    return true;
}

CommandReject CoopSession::hostOfferCommand(HostClient &client, const Command &command, bool &handled) {
    handled = true;
    if (command.type == CommandType::PickReply) {
        // A reply in the terminal session the host handed this guest.
        bool active = false;
        if (client.terminalControl && _game.currentScreen() == Game::Screen::Conversation && _game._conversation) {
            auto state = _game._conversation->inspectionState();
            active = state.owner && state.owner->id() == client.terminalControl;
        }
        if (!active) {
            return CommandReject::NotYourTerminal;
        }
        return _game._conversation->pickReplyAtRow(command.param) ? CommandReject::None : CommandReject::TargetInvalid;
    }
    if (command.type != CommandType::OfferAnswer && command.type != CommandType::PazaakResult) {
        handled = false;
        return CommandReject::None;
    }
    if (!freeMode() || client.offer.kind == OfferKind::None || command.target != client.offer.target) {
        return CommandReject::NoOffer;
    }
    if (command.type == CommandType::OfferAnswer) {
        if (command.param != 1) {
            client.offer = Offer();
            return CommandReject::None;
        }
        switch (client.offer.kind) {
        case OfferKind::Store: {
            auto npc = _game.getObjectById(client.offer.target);
            client.offer = Offer();
            return npc && hostOpenGuestStore(client, npc) ? CommandReject::None : CommandReject::StoreClosed;
        }
        case OfferKind::Pazaak:
            client.pazaakPlaying = true;
            info("Co-op: " + client.name + " plays Pazaak at their own table (no story effect)");
            return CommandReject::None;
        default:
            return hostRequestGuestMiniGame(client);
        }
    }
    // The guest's own Pazaak game ended: settle its own credits, nothing else.
    if (!client.pazaakPlaying) {
        return CommandReject::NoOffer;
    }
    if (_authoritativeVault) {
        client.offer = Offer();
        client.pazaakPlaying = false;
        return CommandReject::NotSupported;
    }
    int32_t delta = command.param;
    auto record = _guests.find(client.name);
    if (record == _guests.end() || delta == std::numeric_limits<int32_t>::min()) {
        client.offer = Offer();
        client.pazaakPlaying = false;
        return CommandReject::NoOffer;
    }
    const int64_t absDelta = std::llabs(static_cast<int64_t>(delta));
    const int64_t nextCredits = static_cast<int64_t>(record->second.credits) + static_cast<int64_t>(delta);
    if (absDelta > client.offer.maximumWager || nextCredits < 0 || nextCredits > kMaxGuestCredits) {
        client.offer = Offer();
        client.pazaakPlaying = false;
        return CommandReject::NoOffer;
    }
    record->second.credits = static_cast<int32_t>(nextCredits);
    client.offer = Offer();
    client.pazaakPlaying = false;
    info("Co-op: " + client.name + (delta >= 0 ? " won " : " lost ") + std::to_string(absDelta) + " credits at Pazaak");
    return CommandReject::None;
}

void CoopSession::clientHandleOffer(const Offer &offer) {
    _offer = offer;
    if (offer.kind == OfferKind::MiniGame) {
        // A prompt like the others: the answer starts the minigame on the host, which this player then drives.
        if (!showsPrompts()) {
            return; // headless: coopoffer answers
        }
        if (!_game._confirmPopup) {
            _game._confirmPopup = _game.tryLoadGUI<ConfirmPopup>();
        }
        if (_game._confirmPopup) {
            _game._confirmPopup->showChoices(offer.name + " offers a race.",
                                             {{"Race", [this]() { clientAnswerOffer(true); }}, {"Cancel", [this]() { clientAnswerOffer(false); }}});
        }
        return;
    }
    if (!showsPrompts()) {
        return; // headless: coopoffer answers
    }
    if (!_game._confirmPopup) {
        _game._confirmPopup = _game.tryLoadGUI<ConfirmPopup>();
    }
    if (!_game._confirmPopup) {
        return;
    }
    bool store = offer.kind == OfferKind::Store;
    _game._confirmPopup->showChoices(store ? offer.name + " has goods for sale." : offer.name + " offers a game of Pazaak.",
                                     {{store ? "Browse store" : "Play Pazaak", [this]() { clientAnswerOffer(true); }},
                                      {"Cancel", [this]() { clientAnswerOffer(false); }}});
}

bool CoopSession::clientAnswerOffer(bool yes) {
    if (!isClient() || _offer.kind == OfferKind::None) {
        return false;
    }
    submitRequest(CommandType::OfferAnswer, _offer.target, yes ? 1 : 0);
    if (yes && _offer.kind == OfferKind::Pazaak) {
        // A Pazaak game of this guest's own, on its own machine: it runs no
        // script, so the host's story never hears of it.
        int wager = std::min<int>(_offer.maximumWager, _game.party().gold());
        _guestPazaak = _game.startDevelopmentPazaak(_offer.name, std::max(0, wager));
        if (!_guestPazaak) {
            _offer = Offer();
        }
        return true;
    }
    _offer = Offer();
    return true;
}

void CoopSession::clientPazaakFinished(bool won, int wager) {
    if (!_guestPazaak) {
        return;
    }
    _guestPazaak = false;
    submitRequest(CommandType::PazaakResult, _offer.target, won ? wager : -wager);
    _offer = Offer();
}

// Computer terminals in Free Mode (design, "Computer terminals" item 5):
// guests use story terminals only through the host's hand-over; info-only
// terminals (logs, messages) can be read by anyone at any time. A story
// terminal is one whose dialog's scripts change story state or journal.

namespace {

/** 0: not a terminal; 1: info-only; 2: a story terminal. Read from the data, never run. */
int terminalKind(Game &game, const std::string &dialogResRef) {
    static std::map<std::string, int> cache;
    auto key = boost::to_lower_copy(dialogResRef);
    if (key.empty()) {
        return 0;
    }
    auto cached = cache.find(key);
    if (cached != cache.end()) {
        return cached->second;
    }
    int kind = 0;
    try {
        auto dialog = game.services().resource.dialogs.get(key);
        if (dialog && dialog->conversationType == resource::ConversationType::Computer) {
            kind = 1;
            for (const auto *nodes : {&dialog->entries, &dialog->replies}) {
                for (const auto &node : *nodes) {
                    if (!node.quest.empty() || coopScriptChangesStory(game, node.script) || coopScriptChangesStory(game, node.script2)) {
                        kind = 2;
                    }
                }
            }
        }
    } catch (const std::exception &) {
        kind = 0;
    }
    cache[key] = kind;
    return kind;
}

} // namespace

CommandReject CoopSession::hostGuestTerminal(HostClient &client, const std::shared_ptr<Object> &terminal) {
    int kind = terminalKind(_game, terminal->conversation());
    if (kind == 0) {
        return CommandReject::HostLeadsConversation;
    }
    if (kind == 1) {
        // Changes nothing: the guest reads it on its own screen.
        hostNotice(client, NoticeKind::TerminalRead, std::to_string(terminal->id()) + " " + boost::to_lower_copy(terminal->conversation()));
        info("Co-op: " + client.name + " reads " + terminal->tag());
        return CommandReject::None;
    }
    if (!client.handedOver.count(terminal->id())) {
        hostPromptHandOver(client, *terminal);
        return CommandReject::NotHandedOver;
    }
    if (_game.currentScreen() == Game::Screen::Conversation || client.terminalControl) {
        return CommandReject::Busy;
    }
    // The host's own session of the terminal, shown to everyone as
    // conversations are; the guest makes the choices and its character's
    // skills make the checks.
    _pcSpeaker = client.guestId;
    client.terminalControl = terminal->id();
    client.terminalStartTick = _game.tickCount();
    _game.startDialog(terminal, terminal->conversation());
    hostNotice(client, NoticeKind::TerminalControl, "on");
    info("Co-op: " + client.name + " operates " + terminal->tag());
    return CommandReject::None;
}

void CoopSession::hostUpdateTerminals() {
    for (auto &[connection, client] : _clients) {
        if (!client.terminalControl) {
            continue;
        }
        bool active = false;
        if (_game.currentScreen() == Game::Screen::Conversation && _game._conversation) {
            auto state = _game._conversation->inspectionState();
            active = state.owner && state.owner->id() == client.terminalControl;
        }
        if (active || _game.tickCount() < client.terminalStartTick + 30) {
            continue;
        }
        client.terminalControl = 0;
        _pcSpeaker = 0;
        hostNotice(client, NoticeKind::TerminalControl, "off");
    }
}

void CoopSession::clientHandleTerminalNotice(const Notice &notice) {
    if (notice.kind == NoticeKind::TerminalControl) {
        _clientTerminal = notice.text == "on";
        showNotice(NoticeKind::Info, _clientTerminal ? "You operate the terminal" : "The terminal session ended");
        return;
    }
    auto space = notice.text.find(' ');
    if (space == std::string::npos) {
        return;
    }
    uint32_t host = 0;
    try {
        host = static_cast<uint32_t>(std::stoul(notice.text.substr(0, space)));
    } catch (const std::exception &) {
        return;
    }
    auto dialog = notice.text.substr(space + 1);
    auto local = localObjectForHost(host);
    if (!local || dialog.empty() || dialog.size() > 16) {
        return;
    }
    // An info-only terminal read on this machine: this client runs no
    // scripts, so reading it changes nothing anywhere.
    _terminalRead = dialog;
    _game.startDialog(local, dialog);
}

bool CoopSession::clientPickReply(int row) {
    if (!isClient() || !_clientTerminal || row < 0) {
        return false;
    }
    submitRequest(CommandType::PickReply, 0, row);
    return true;
}

namespace {

// One item from a stack is handed over, not the whole stack (fork addition, 2026-11-15: a companion carrying two
// pistols said it would keep one, and both went). A stack holds only things made alike, so the one handed over is
// made afresh from the same template; a single item moves itself, with whatever was done to it.
bool handOverOne(Game &game, const std::shared_ptr<Item> &item, Object &receiver) {
    if (item->stackSize() <= 1) {
        return transferItemTo(game, item, receiver);
    }
    auto cloned = game.newItemClone(*item);
    if (!cloned) {
        return false;
    }
    cloned->setStackSize(1);
    cloned->setCraftAttuned(false);
    receiver.addItem(cloned);
    item->setStackSize(item->stackSize() - 1);
    return true;
}

} // namespace

std::string CoopSession::hostGiveToGuest(const std::string &who, const std::string &which) {
    if (!isHost() || !freeMode()) {
        return "only the host of a Free Mode session can give";
    }
    auto giver = _game.party().actualPlayer();
    if (!giver) {
        return "there is no player to give from";
    }
    for (auto &[connection, client] : _clients) {
        if (!boost::iequals(client.name, who) && std::to_string(client.clientId) != who) {
            continue;
        }
        auto creature = client.guestId ? _game.getObjectById<Creature>(client.guestId) : nullptr;
        if (!creature || !creature->isRuntimeLive() || creature->isDead()) {
            return "that player's character is not here";
        }
        std::shared_ptr<Item> found;
        for (const auto &item : giver->items()) {
            if (item && !item->isEquipped() &&
                (boost::iequals(item->blueprintResRef(), which) || boost::iequals(item->tag(), which))) {
                found = item; // a copy: the transfer changes the list being read
                break;
            }
        }
        if (!found) {
            return "no such item in the inventory";
        }
        if (!handOverOne(_game, found, *creature)) {
            return "the item could not be moved";
        }
        info("Co-op: the host gave " + found->tag() + " to " + client.name);
        hostSendGuestInventory(client);
        return "";
    }
    return "no such player";
}

// The other way about (fork addition): a guest's character hands the player a thing it carries. The item itself
// moves, with whatever was done to it, exactly as hostGiveToGuest moves one the other way. Nothing unless called.
std::string CoopSession::hostTakeFromGuest(const std::string &who, const std::string &which) {
    if (!isHost() || !freeMode()) {
        return "only the host of a Free Mode session can take";
    }
    auto taker = _game.party().actualPlayer();
    if (!taker) {
        return "there is no player to hand it to";
    }
    for (auto &[connection, client] : _clients) {
        if (!boost::iequals(client.name, who) && std::to_string(client.clientId) != who) {
            continue;
        }
        auto creature = client.guestId ? _game.getObjectById<Creature>(client.guestId) : nullptr;
        if (!creature || !creature->isRuntimeLive() || creature->isDead()) {
            return "that player's character is not here";
        }
        std::shared_ptr<Item> found;
        bool worn = false;
        for (const auto &item : creature->items()) {
            if (item && (boost::iequals(item->blueprintResRef(), which) || boost::iequals(item->tag(), which))) {
                if (item->isEquipped()) {
                    worn = true;
                    continue;
                }
                found = item; // a copy: the transfer changes the list being read
                break;
            }
        }
        if (!found) {
            return worn ? "they have it on" : "they carry no such item";
        }
        if (!handOverOne(_game, found, *taker)) {
            return "the item could not be moved";
        }
        info("Co-op: " + client.name + " handed " + found->tag() + " to the host");
        hostSendGuestInventory(client);
        return "";
    }
    return "no such player";
}

bool CoopSession::hostSetPackManageable(const std::string &who, bool on) {
    if (!isHost() || !freeMode()) {
        return false;
    }
    for (auto &[connection, client] : _clients) {
        if (!boost::iequals(client.name, who) && std::to_string(client.clientId) != who) {
            continue;
        }
        client.packManageable = on;
        return true;
    }
    return false;
}

std::vector<std::shared_ptr<Creature>> CoopSession::packManageableGuests() const {
    std::vector<std::shared_ptr<Creature>> result;
    if (!isHost() || !freeMode()) {
        return result;
    }
    std::vector<const HostClient *> ordered;
    for (const auto &[connection, client] : _clients) {
        if (client.welcomed && client.packManageable && client.guestId != 0) {
            ordered.push_back(&client);
        }
    }
    std::sort(ordered.begin(), ordered.end(), [](const HostClient *a, const HostClient *b) {
        return a->clientId < b->clientId;
    });
    for (const HostClient *client : ordered) {
        auto creature = _game.getObjectById<Creature>(client->guestId);
        if (creature && creature->isRuntimeLive() && !creature->isDead()) {
            result.push_back(std::move(creature));
        }
    }
    return result;
}

bool CoopSession::isPackManageableGuest(uint32_t creatureId, std::string *guestPlayerName) const {
    if (!isHost() || !freeMode() || creatureId == 0) {
        return false;
    }
    for (const auto &[connection, client] : _clients) {
        if (client.welcomed && client.packManageable && client.guestId == creatureId) {
            if (guestPlayerName) {
                *guestPlayerName = client.name;
            }
            return true;
        }
    }
    return false;
}

bool CoopSession::hostTransferMenuItem(uint32_t guestCreatureId, const std::shared_ptr<Item> &item, bool toGuest) {
    if (!isHost() || !freeMode() || !item || item->isEquipped() || item->isCredits()) {
        return false;
    }
    if (toGuest && item->plotFlag()) {
        return false;
    }
    auto player = _game.party().actualPlayer();
    if (!player || !player->isRuntimeLive()) {
        return false;
    }
    for (auto &[connection, client] : _clients) {
        if (!client.welcomed || !client.packManageable || client.guestId != guestCreatureId) {
            continue;
        }
        auto guest = _game.getObjectById<Creature>(client.guestId);
        if (!guest || !guest->isRuntimeLive() || guest->isDead()) {
            return false;
        }
        Object &source = toGuest ? static_cast<Object &>(*player) : static_cast<Object &>(*guest);
        Object &dest = toGuest ? static_cast<Object &>(*guest) : static_cast<Object &>(*player);
        const auto &srcItems = source.items();
        if (std::find(srcItems.begin(), srcItems.end(), item) == srcItems.end()) {
            return false;
        }
        std::string tpl = item->blueprintResRef();
        std::string name = item->localizedName();
        if (!handOverOne(_game, item, dest)) {
            return false;
        }
        hostSendGuestInventory(client);
        if (_hostPackEvents.size() >= 64) {
            _hostPackEvents.pop_front();
        }
        _hostPackEvents.push_back(HostPackEvent {client.name, toGuest ? "gave" : "took", std::move(tpl), std::move(name), -1});
        return true;
    }
    return false;
}

bool CoopSession::hostRecordGuestEquipChange(uint32_t guestCreatureId, int slot,
                                             const std::shared_ptr<Item> &beforeItem,
                                             const std::shared_ptr<Item> &afterItem) {
    if (!isHost() || !freeMode() || beforeItem == afterItem) {
        return false;
    }
    for (auto &[connection, client] : _clients) {
        if (!client.welcomed || !client.packManageable || client.guestId != guestCreatureId) {
            continue;
        }
        client.sheetSent.clear();
        hostSendGuestInventory(client);
        if (_hostPackEvents.size() >= 64) {
            _hostPackEvents.pop_front();
        }
        if (afterItem) {
            _hostPackEvents.push_back(HostPackEvent {
                client.name, "equipped", afterItem->blueprintResRef(), afterItem->localizedName(), slot});
        } else if (beforeItem) {
            _hostPackEvents.push_back(HostPackEvent {
                client.name, "unequipped", beforeItem->blueprintResRef(), beforeItem->localizedName(), slot});
        }
        return true;
    }
    return false;
}

std::vector<CoopSession::HostPackEvent> CoopSession::takeHostPackEvents(const std::string &who) {
    std::vector<HostPackEvent> out;
    if (who.empty()) {
        out.assign(_hostPackEvents.begin(), _hostPackEvents.end());
        _hostPackEvents.clear();
        return out;
    }
    std::deque<HostPackEvent> kept;
    for (auto &ev : _hostPackEvents) {
        if (boost::iequals(ev.guest, who)) {
            out.push_back(std::move(ev));
        } else {
            kept.push_back(std::move(ev));
        }
    }
    _hostPackEvents = std::move(kept);
    return out;
}

bool CoopSession::hostSetTalkable(const std::string &who, bool on) {
    if (!isHost()) {
        return false;
    }
    for (auto &[connection, client] : _clients) {
        if (boost::iequals(client.name, who) || std::to_string(client.clientId) == who) {
            client.talkable = on;
            return true;
        }
    }
    return false;
}

void CoopSession::hostRegisterLegend(uint32_t creatureId, std::string tag, std::string name, std::string module) {
    if (!isHost() || creatureId == 0) {
        return;
    }
    _standInSource[creatureId] = creatureId;
    for (auto &leg : _legends) {
        if (leg.creatureId == creatureId || (!tag.empty() && boost::iequals(leg.tag, tag) && leg.module == module)) {
            if (leg.creatureId != 0 && leg.creatureId != creatureId) {
                _standInSource.erase(leg.creatureId);
            }
            leg.creatureId = creatureId;
            leg.tag = std::move(tag);
            leg.name = std::move(name);
            leg.module = std::move(module);
            return;
        }
    }
    _legends.push_back(LegendNpc {creatureId, std::move(tag), std::move(name), std::move(module), 0});
}

bool CoopSession::hostTalkClick(const Creature &creature) {
    if (!isHost()) {
        return false;
    }
    for (auto &[connection, client] : _clients) {
        if (client.talkable && client.guestId != 0 && client.guestId == creature.id()) {
            ++client.talkRequests;
            return true;
        }
    }
    for (auto &leg : _legends) {
        if (leg.creatureId != 0 && leg.creatureId == creature.id()) {
            ++leg.talkRequests;
            return true;
        }
    }
    return false;
}

bool CoopSession::setGuestCredits(uint32_t clientId, int credits) {
    for (auto &[connection, client] : _clients) {
        auto record = _guests.find(client.name);
        if (client.clientId == clientId && record != _guests.end()) {
            record->second.credits = std::clamp(credits, 0, kMaxGuestCredits);
            return true;
        }
    }
    return false;
}

std::optional<std::pair<std::string, int>> CoopSession::hostGuestPurse(uint32_t guestId) const {
    if (!isHost() || !freeMode() || !guestId) {
        return std::nullopt;
    }
    for (const auto &[connection, client] : _clients) {
        if (client.guestReceived && client.guestId == guestId) {
            auto record = _guests.find(client.name);
            if (record != _guests.end()) {
                return std::make_pair(client.name, static_cast<int>(record->second.credits));
            }
        }
    }
    return std::nullopt;
}

int CoopSession::hostMoveGuestCredits(const std::string &player, int delta) {
    auto record = _guests.find(player);
    if (!isHost() || record == _guests.end()) {
        return 0;
    }
    int32_t before = record->second.credits;
    int64_t after = std::clamp<int64_t>(static_cast<int64_t>(before) + delta, 0, kMaxGuestCredits);
    record->second.credits = static_cast<int32_t>(after);
    int moved = static_cast<int>(after - before);
    info("Co-op: " + player + (moved >= 0 ? " gains " : " pays ") + std::to_string(std::abs(moved)) + " credits (companion Pazaak)");
    return moved;
}

std::string CoopSession::hostAwakenGuest(const std::string &who, int spellId, int baseFp, boost::json::object &out) {
    if (!isHost() || !freeMode()) {
        return "coopawaken: host, Free Mode only";
    }
    if (spellId < 0) {
        return "invalid spell id";
    }
    auto spell = _game.services().game.spells.get(static_cast<SpellType>(spellId));
    if (!spell) {
        return "invalid spell id";
    }
    baseFp = std::clamp(baseFp, 10, 500);
    for (auto &[connection, client] : _clients) {
        if (!boost::iequals(client.name, who) && std::to_string(client.clientId) != who) {
            continue;
        }
        auto creature = client.guestId ? _game.getObjectById<Creature>(client.guestId) : nullptr;
        if (!creature || !creature->isRuntimeLive() || creature->isDead()) {
            return "that player's character is not here";
        }
        if (creature->isForceInsensitiveSpecies()) {
            const SpeciesSpec *sp = !creature->speciesLook().empty()
                                        ? findPlayableSpecies(creature->speciesLook().speciesId)
                                        : nullptr;
            return (sp ? sp->displayName : std::string("This species")) + " are Force-Insensitive";
        }
        creature->attributes().addFeat(FeatType::ForceSensitive);
        creature->attributes().addSpell(static_cast<SpellType>(spellId));
        creature->syncAlignmentBoonAbilities();
        if (creature->forcePoints() < baseFp) {
            creature->addBaseForcePoints(baseFp - creature->forcePoints());
        } else {
            creature->recalculateForcePoints();
        }
        creature->setCurrentForcePoints(creature->maxForcePoints());
        client.sheetSent.clear();
        hostSyncGuest(client, true);
        hostSendSheets();
        out["guest"] = client.name;
        out["id"] = creature->id();
        out["feat"] = static_cast<int>(FeatType::ForceSensitive);
        out["spell"] = spellId;
        out["spellName"] = spell->name;
        out["force"] = creature->currentForce();
        out["maxForce"] = creature->maxForcePoints();
        info("Co-op: " + client.name + " awakened in the Force (" + spell->name + ")");
        return "";
    }
    return "no such player";
}

std::string CoopSession::hostSetForceBond(const std::string &aRef, const std::string &bRef, int tier, boost::json::object &out) {
    if (!isHost() || !freeMode()) {
        return "coopbond: host, Free Mode only";
    }
    if (tier < 0 || tier > sw5e::kForceBondMaxTier) {
        return "coopbond: tier must be 0..10";
    }
    auto resolveCreature = [&](const std::string &ref) -> std::shared_ptr<Creature> {
        if (boost::iequals(ref, "@player") || boost::iequals(ref, "@leader")) {
            auto leader = _game.party().getLeader();
            return (leader && leader->isRuntimeLive()) ? leader : nullptr;
        }
        for (const auto &[connection, client] : _clients) {
            (void)connection;
            if (boost::iequals(client.name, ref) || std::to_string(client.clientId) == ref) {
                auto c = client.guestId ? _game.getObjectById<Creature>(client.guestId) : nullptr;
                return (c && c->isRuntimeLive()) ? c : nullptr;
            }
        }
        try {
            size_t idx = 0;
            int oid = std::stoi(ref, &idx);
            if (idx == ref.size() && oid > 0) {
                auto c = _game.getObjectById<Creature>(static_cast<uint32_t>(oid));
                return (c && c->isRuntimeLive()) ? c : nullptr;
            }
        } catch (const std::exception &) {
        }
        return nullptr;
    };
    auto clearBacklink = [&](Creature &c, uint32_t keepId) {
        const uint32_t prevId = c.forceBondPartnerId();
        if (prevId != 0 && prevId != keepId) {
            if (auto prev = _game.getObjectById<Creature>(prevId); prev && prev->forceBondPartnerId() == c.id()) {
                prev->setForceBond(0, 0);
            }
        }
    };
    auto a = resolveCreature(aRef);
    auto b = resolveCreature(bRef);
    if (!a || !b) {
        return "coopbond: no such creature";
    }
    if (a->id() == b->id()) {
        return "coopbond: cannot bond a creature to itself";
    }
    if (tier > 0 && (a->isDead() || b->isDead())) {
        return "coopbond: bonded creatures must be alive";
    }
    if (tier == 0) {
        clearBacklink(*a, 0);
        clearBacklink(*b, 0);
        a->setForceBond(0, 0);
        b->setForceBond(0, 0);
    } else {
        clearBacklink(*a, b->id());
        clearBacklink(*b, a->id());
        a->setForceBond(b->id(), tier);
        b->setForceBond(a->id(), tier);
        a->syncForceBondSharePool(b.get());
        b->syncForceBondSharePool(a.get());
    }
    out["ok"] = true;
    out["a"] = a->id();
    out["b"] = b->id();
    out["tier"] = tier;
    const auto *pool = a->chargePool(sw5e::kForceBondSharePoolId);
    out["sharePoolMax"] = pool ? pool->max : 0;
    out["sharePoolCurrent"] = pool ? pool->current : 0;
    return "";
}

std::string CoopSession::hostSettleWager(const std::string &who, int deltaToGuest, boost::json::object &out) {
    if (!isHost() || !freeMode()) {
        return "coopwager: host, Free Mode only";
    }
    for (auto &[connection, client] : _clients) {
        if (!boost::iequals(client.name, who) && std::to_string(client.clientId) != who) {
            continue;
        }
        auto record = _guests.find(client.name);
        if (record == _guests.end()) {
            return "no guest record for that player";
        }
        int partyBefore = _game.party().gold();
        int guestBefore = record->second.credits;
        int moved = 0;
        if (deltaToGuest > 0) {
            int cap = std::min(partyBefore, kMaxGuestCredits - guestBefore);
            int amount = std::max(0, std::min(deltaToGuest, cap));
            if (amount > 0) {
                int gained = hostMoveGuestCredits(client.name, amount);
                if (gained > 0) {
                    _game.party().takeGold(gained);
                }
                moved = gained;
            }
        } else if (deltaToGuest < 0) {
            int64_t want64 = -static_cast<int64_t>(deltaToGuest);
            int amount = static_cast<int>(std::max<int64_t>(0, std::min<int64_t>(want64, guestBefore)));
            if (amount > 0) {
                int paid = -hostMoveGuestCredits(client.name, -amount);
                if (paid > 0) {
                    _game.party().giveGold(paid);
                }
                moved = -paid;
            }
        }
        hostSyncGuest(client, true);
        out["guest"] = client.name;
        out["moved"] = moved;
        out["partyGold"] = _game.party().gold();
        out["guestCredits"] = record->second.credits;
        return "";
    }
    return "no such player";
}

namespace {

int parseOptionalIntStr(const std::string &s, int fallback) {
    try {
        size_t idx = 0;
        int v = std::stoi(boost::trim_copy(s), &idx, 0);
        if (idx == boost::trim_copy(s).size()) {
            return v;
        }
    } catch (const std::exception &) {
    }
    return fallback;
}

uint8_t findCostTableIndex(resource::ITwoDAs &twoDas, const std::string &tableName, uint8_t fallbackIdx) {
    if (auto ct = twoDas.get("iprp_costtable")) {
        for (int row = 0; row < ct->getRowCount(); ++row) {
            if (boost::iequals(boost::trim_copy(ct->getString(row, "name")), tableName)) {
                return static_cast<uint8_t>(std::clamp(row, 0, 255));
            }
        }
    }
    return fallbackIdx;
}

bool findCostRowByInt(
    resource::ITwoDAs &twoDas,
    const std::string &tableName,
    const std::vector<std::string> &cols,
    int targetVal,
    uint16_t &outRow) {

    auto table = twoDas.get(tableName);
    if (!table) {
        return false;
    }
    for (int row = 0; row < table->getRowCount(); ++row) {
        for (const auto &col : cols) {
            if (auto opt = table->getIntOpt(row, col); opt && *opt == targetVal) {
                outRow = static_cast<uint16_t>(row);
                return true;
            }
        }
    }
    return false;
}

bool findClosestRowByInt(
    resource::ITwoDAs &twoDas,
    const std::string &tableName,
    const std::vector<std::string> &cols,
    int targetVal,
    int minAllowed,
    int maxAllowed,
    uint16_t &outRow) {

    auto table = twoDas.get(tableName);
    if (!table) {
        return false;
    }
    int bestRow = -1;
    int bestDiff = INT32_MAX;
    for (int row = 0; row < table->getRowCount(); ++row) {
        for (const auto &col : cols) {
            if (auto opt = table->getIntOpt(row, col); opt && *opt >= minAllowed && *opt <= maxAllowed) {
                int diff = std::abs(*opt - targetVal);
                if (diff < bestDiff) {
                    bestDiff = diff;
                    bestRow = row;
                }
            }
        }
    }
    if (bestRow < 0) {
        return false;
    }
    outRow = static_cast<uint16_t>(bestRow);
    return true;
}

bool findDamageCostRow(
    resource::ITwoDAs &twoDas,
    const boost::json::value &val,
    uint16_t &outRow) {

    auto table = twoDas.get("iprp_damagecost");
    int wantDice = 0;
    int wantDie = 0;
    int wantFlat = 0;
    if (val.is_int64() || val.is_uint64()) {
        int flat = static_cast<int>(val.to_number<int64_t>());
        if (flat < 1 || flat > 8) {
            return false;
        }
        wantFlat = flat;
    } else if (val.is_string()) {
        std::string s = boost::to_lower_copy(boost::trim_copy(std::string(val.as_string())));
        if (s == "1d4") {
            wantDice = 1;
            wantDie = 4;
        } else if (s == "1d6") {
            wantDice = 1;
            wantDie = 6;
        } else if (s == "1d8") {
            wantDice = 1;
            wantDie = 8;
        } else if (s == "1d10") {
            wantDice = 1;
            wantDie = 10;
        } else if (s == "2d4") {
            wantDice = 2;
            wantDie = 4;
        } else if (s == "2d6") {
            wantDice = 2;
            wantDie = 6;
        } else {
            return false;
        }
    } else {
        return false;
    }
    if (!table) {
        return false;
    }
    for (int row = 0; row < table->getRowCount(); ++row) {
        auto nd = table->getIntOpt(row, "numdice");
        auto die = table->getIntOpt(row, "die");
        if (wantFlat > 0) {
            if (!nd) {
                if (row == wantFlat) {
                    outRow = static_cast<uint16_t>(row);
                    return true;
                }
                if (auto cv = table->getIntOpt(row, "value"); cv && *cv == wantFlat) {
                    outRow = static_cast<uint16_t>(row);
                    return true;
                }
            }
        } else if (nd && die && *nd == wantDice && *die == wantDie) {
            outRow = static_cast<uint16_t>(row);
            return true;
        }
    }
    return false;
}

bool findDamageTypeSubtype(resource::ITwoDAs &twoDas, const std::string &raw, uint16_t &outSubtype) {
    std::string low = boost::to_lower_copy(boost::trim_copy(raw));
    if (low == "blaster") {
        low = "energy";
    } else if (low == "light") {
        low = "lightside";
    } else if (low == "dark") {
        low = "darkside";
    }
    if (auto dt = twoDas.get("iprp_damagetype")) {
        for (int row = 0; row < dt->getRowCount(); ++row) {
            std::string lbl = boost::to_lower_copy(boost::trim_copy(dt->getString(row, "label")));
            std::string normalized;
            for (char c : lbl) {
                if (std::isalnum(static_cast<unsigned char>(c))) {
                    normalized += c;
                }
            }
            if (normalized == low || (low == "energy" && normalized == "blaster")) {
                outSubtype = static_cast<uint16_t>(row);
                return true;
            }
        }
    }
    static const std::pair<const char *, uint16_t> kFallback[] = {
        {"bludgeoning", 0}, {"piercing", 1}, {"slashing", 2}, {"universal", 3},
        {"acid", 4}, {"cold", 5}, {"lightside", 6}, {"electrical", 7},
        {"fire", 8}, {"darkside", 9}, {"sonic", 10}, {"ion", 11}, {"energy", 12},
    };
    for (const auto &[k, idx] : kFallback) {
        if (low == k) {
            outSubtype = idx;
            return true;
        }
    }
    return false;
}

int parseAbilityName(const std::string &raw) {
    std::string low = boost::to_lower_copy(boost::trim_copy(raw));
    if (low == "str" || low == "strength") return static_cast<int>(Ability::Strength);
    if (low == "dex" || low == "dexterity") return static_cast<int>(Ability::Dexterity);
    if (low == "con" || low == "constitution") return static_cast<int>(Ability::Constitution);
    if (low == "int" || low == "intelligence") return static_cast<int>(Ability::Intelligence);
    if (low == "wis" || low == "wisdom") return static_cast<int>(Ability::Wisdom);
    if (low == "cha" || low == "charisma") return static_cast<int>(Ability::Charisma);
    return -1;
}

int parseSkillName(const std::string &raw) {
    std::string low = boost::to_lower_copy(boost::trim_copy(raw));
    if (low == "computer_use" || low == "computer" || low == "computeruse") return static_cast<int>(SkillType::ComputerUse);
    if (low == "demolitions" || low == "demo") return static_cast<int>(SkillType::Demolitions);
    if (low == "stealth") return static_cast<int>(SkillType::Stealth);
    if (low == "awareness") return static_cast<int>(SkillType::Awareness);
    if (low == "persuade") return static_cast<int>(SkillType::Persuade);
    if (low == "repair") return static_cast<int>(SkillType::Repair);
    if (low == "security") return static_cast<int>(SkillType::Security);
    if (low == "treat_injury" || low == "treatinjury" || low == "medicine") return static_cast<int>(SkillType::TreatInjury);
    return -1;
}

struct ParsedSaveSubtype {
    bool valid {false};
    bool byType {false};
    int subtype {0};
};

ParsedSaveSubtype parseSaveSubtype(const std::string &raw) {
    std::string low = boost::to_lower_copy(boost::trim_copy(raw));
    if (low == "all") return {true, false, 0};
    if (low == "fort" || low == "fortitude") return {true, false, 1};
    if (low == "ref" || low == "reflex") return {true, false, 2};
    if (low == "will") return {true, false, 3};
    static const std::pair<const char *, SavingThrowType> kTypeMap[] = {
        {"vs_all", SavingThrowType::All},
        {"vs_acid", SavingThrowType::Acid},
        {"vs_sneak_attack", SavingThrowType::SneakAttack},
        {"vs_sneak", SavingThrowType::SneakAttack},
        {"vs_cold", SavingThrowType::Cold},
        {"vs_death", SavingThrowType::Death},
        {"vs_disease", SavingThrowType::Disease},
        {"vs_light_side", SavingThrowType::LightSide},
        {"vs_light", SavingThrowType::LightSide},
        {"vs_electrical", SavingThrowType::Electrical},
        {"vs_fear", SavingThrowType::Fear},
        {"vs_fire", SavingThrowType::Fire},
        {"vs_mind_affecting", SavingThrowType::MindAffecting},
        {"vs_mind", SavingThrowType::MindAffecting},
        {"vs_dark_side", SavingThrowType::DarkSide},
        {"vs_dark", SavingThrowType::DarkSide},
        {"vs_poison", SavingThrowType::Poison},
        {"vs_sonic", SavingThrowType::Sonic},
        {"vs_trap", SavingThrowType::Trap},
        {"vs_force_power", SavingThrowType::ForcePower},
        {"vs_force", SavingThrowType::ForcePower},
        {"vs_ion", SavingThrowType::Ion},
        {"vs_blaster", SavingThrowType::Blaster},
        {"vs_paralysis", SavingThrowType::Paralysis},
    };
    for (const auto &[k, svType] : kTypeMap) {
        if (low == k) {
            return {true, true, static_cast<int>(svType)};
        }
    }
    return {};
}

bool allowlistedBonusFeat(const std::string &raw, FeatType &outFeat, bool k2Available, std::string &err) {
    std::string low = boost::to_lower_copy(boost::trim_copy(raw));
    if (low == "evasion") {
        if (!k2Available) {
            err = "bonus_feat 'evasion' requires KotOR II content";
            return false;
        }
        outFeat = FeatType::Evasion;
        return true;
    }
    static const std::pair<const char *, FeatType> kFeats[] = {
        {"toughness", FeatType::Toughness},
        {"double_weapon_fighting", FeatType::DoubleWeaponFighting},
        {"two_weapon_fighting", FeatType::DoubleWeaponFighting},
        {"dueling", FeatType::Dueling},
        {"armor_prof_light", FeatType::ArmourProfLight},
        {"armor_prof_medium", FeatType::ArmourProfMedium},
        {"armor_prof_heavy", FeatType::ArmourProfHeavy},
        {"weapon_focus_lightsaber", FeatType::WeaponFocusLightsaber},
        {"weapon_focus_melee", FeatType::WeaponFocusMeleeWeapons},
        {"weapon_focus_blaster", FeatType::WeaponFocusBlaster},
        {"weapon_focus_rifle", FeatType::WeaponFocusBlasterRifle},
        {"iron_will", FeatType::IronWill},
        {"great_fortitude", FeatType::GreatFortitude},
        {"lightning_reflexes", FeatType::LightningReflexes},
        {"gear_head", FeatType::GearHead},
        {"empathy", FeatType::Empathy},
        {"cautious", FeatType::Cautious},
        {"flurry", FeatType::Flurry},
        {"power_attack", FeatType::PowerAttack},
        {"critical_strike", FeatType::CriticalStrike},
        {"rapid_shot", FeatType::RapidShot},
        {"power_blast", FeatType::PowerBlast},
        {"sniper_shot", FeatType::SniperShot},
        {"finesse_lightsabers", FeatType::FinesseLightsabers},
        {"finesse_melee", FeatType::FinesseMeleeWeapons},
    };
    for (const auto &[k, f] : kFeats) {
        if (low == k) {
            outFeat = f;
            return true;
        }
    }
    err = "bonus_feat '" + raw + "' not allowlisted";
    return false;
}

bool allowlistedImmunity(const std::string &raw, ImmunityType &outImm) {
    std::string low = boost::to_lower_copy(boost::trim_copy(raw));
    if (low == "mind_affecting" || low == "mind_spells") { outImm = ImmunityType::MindSpells; return true; }
    if (low == "poison") { outImm = ImmunityType::Poison; return true; }
    if (low == "fear") { outImm = ImmunityType::Fear; return true; }
    if (low == "paralysis") { outImm = ImmunityType::Paralysis; return true; }
    if (low == "slow") { outImm = ImmunityType::Slow; return true; }
    if (low == "stun") { outImm = ImmunityType::Stun; return true; }
    if (low == "critical_hit" || low == "crit") { outImm = ImmunityType::CriticalHit; return true; }
    return false;
}

bool findOnHitDurRow(
    resource::ITwoDAs &twoDas,
    int maxChance,
    int maxRounds,
    uint8_t &outParamValue) {

    auto dur = twoDas.get("iprp_onhitdur");
    if (!dur) {
        return false;
    }
    int bestRow = -1;
    int bestChance = -1;
    for (int row = 0; row < dur->getRowCount(); ++row) {
        int ch = dur->getInt(row, "effectchance", 0);
        int rnd = dur->getInt(row, "durationrounds", 0);
        if (ch > 0 && ch <= maxChance && rnd > 0 && rnd <= maxRounds) {
            if (ch > bestChance) {
                bestChance = ch;
                bestRow = row;
            }
        }
    }
    if (bestRow < 0) {
        return false;
    }
    outParamValue = static_cast<uint8_t>(std::clamp(bestRow, 0, 255));
    return true;
}

bool buildAllowlistedCraftProperty(
    ServicesView &services,
    const boost::json::object &obj,
    Item::PropertyEntry &entry,
    std::string &err,
    bool k2Available = false,
    bool npc = false) {

    entry = Item::PropertyEntry();
    entry.chanceAppear = 100;
    entry.upgradeType = Item::kNoUpgradeType;
    if (!obj.contains("kind") || !obj.at("kind").is_string()) {
        err = "property missing kind";
        return false;
    }
    std::string kind = boost::to_lower_copy(boost::trim_copy(std::string(obj.at("kind").as_string())));
    std::string subtypeStr = (obj.contains("subtype") && obj.at("subtype").is_string())
                                 ? boost::to_lower_copy(boost::trim_copy(std::string(obj.at("subtype").as_string())))
                                 : std::string();
    auto intVal = [&](int fallback) -> int {
        if (obj.contains("value") && (obj.at("value").is_int64() || obj.at("value").is_uint64())) {
            return static_cast<int>(obj.at("value").to_number<int64_t>());
        }
        return fallback;
    };
    auto &twoDas = services.resource.twoDas;

    if (kind == "attack_bonus" || kind == "enhancement") {
        int v = intVal(0);
        if (v < 1 || v > 5) {
            err = kind + " value must be 1..5";
            return false;
        }
        entry.propertyName = static_cast<uint16_t>(
            kind == "enhancement" ? ItemProperty::EnhancementBonus : ItemProperty::AttackBonus);
        entry.subtype = 0;
        entry.costTable = findCostTableIndex(twoDas, "iprp_meleecost", 4);
        if (!findCostRowByInt(twoDas, "iprp_meleecost", {"value", "cost"}, v, entry.costValue)) {
            err = "iprp_meleecost missing row for " + std::to_string(v);
            return false;
        }
        return true;
    }

    if (kind == "damage_bonus") {
        if (!obj.contains("value")) {
            err = "damage_bonus requires value";
            return false;
        }
        entry.propertyName = static_cast<uint16_t>(ItemProperty::DamageBonus);
        if (!findDamageTypeSubtype(twoDas, subtypeStr, entry.subtype)) {
            err = "invalid damage_bonus subtype '" + subtypeStr + "'";
            return false;
        }
        entry.costTable = findCostTableIndex(twoDas, "iprp_damagecost", 4);
        if (!findDamageCostRow(twoDas, obj.at("value"), entry.costValue)) {
            err = "damage_bonus value out of allowlist";
            return false;
        }
        return true;
    }

    if (kind == "massive_criticals") {
        if (!obj.contains("value") || !obj.at("value").is_string()) {
            err = "massive_criticals requires dice string";
            return false;
        }
        std::string dv = boost::to_lower_copy(boost::trim_copy(std::string(obj.at("value").as_string())));
        if (dv != "1d6" && dv != "1d8" && dv != "1d10" && dv != "2d6") {
            err = "massive_criticals value must be 1d6|1d8|1d10|2d6";
            return false;
        }
        entry.propertyName = static_cast<uint16_t>(ItemProperty::MassiveCriticals);
        entry.subtype = 0;
        entry.costTable = findCostTableIndex(twoDas, "iprp_damagecost", 4);
        if (!findDamageCostRow(twoDas, obj.at("value"), entry.costValue)) {
            err = "iprp_damagecost missing massive_criticals row " + dv;
            return false;
        }
        return true;
    }

    if (kind == "keen") {
        entry.propertyName = static_cast<uint16_t>(ItemProperty::Keen);
        entry.subtype = 0;
        return true;
    }

    if (kind == "ac_bonus") {
        int v = intVal(0);
        if (v < 1 || v > 4) {
            err = "ac_bonus value must be 1..4";
            return false;
        }
        entry.propertyName = static_cast<uint16_t>(ItemProperty::AcBonus);
        entry.subtype = 0;
        entry.costTable = findCostTableIndex(twoDas, "iprp_bonuscost", 1);
        if (!findCostRowByInt(twoDas, "iprp_bonuscost", {"value", "cost"}, v, entry.costValue)) {
            err = "iprp_bonuscost missing row for " + std::to_string(v);
            return false;
        }
        return true;
    }

    if (kind == "ability_bonus") {
        int ab = parseAbilityName(subtypeStr);
        int v = intVal(0);
        if (ab < 0 || v < 1 || v > 4) {
            err = "invalid ability_bonus subtype or value (1..4)";
            return false;
        }
        entry.propertyName = static_cast<uint16_t>(ItemProperty::AbilityBonus);
        entry.subtype = static_cast<uint16_t>(ab);
        entry.costTable = findCostTableIndex(twoDas, "iprp_bonuscost", 1);
        if (!findCostRowByInt(twoDas, "iprp_bonuscost", {"value", "cost"}, v, entry.costValue)) {
            err = "iprp_bonuscost missing row for " + std::to_string(v);
            return false;
        }
        return true;
    }

    if (kind == "skill_bonus") {
        int sk = parseSkillName(subtypeStr);
        int v = intVal(0);
        if (sk < 0 || v < 1 || v > 6) {
            err = "invalid skill_bonus subtype or value (1..6)";
            return false;
        }
        entry.propertyName = static_cast<uint16_t>(ItemProperty::SkillBonus);
        entry.subtype = static_cast<uint16_t>(sk);
        entry.costTable = findCostTableIndex(twoDas, "iprp_bonuscost", 1);
        if (!findCostRowByInt(twoDas, "iprp_bonuscost", {"value", "cost"}, v, entry.costValue)) {
            err = "iprp_bonuscost missing row for skill " + std::to_string(v);
            return false;
        }
        return true;
    }

    if (kind == "save_bonus") {
        ParsedSaveSubtype sv = parseSaveSubtype(subtypeStr);
        int v = intVal(0);
        if (!sv.valid || v < 1 || v > 4) {
            err = "invalid save_bonus subtype or value (1..4)";
            return false;
        }
        entry.propertyName = static_cast<uint16_t>(
            sv.byType ? ItemProperty::ImprovedSavingThrow : ItemProperty::ImprovedSavingThrowSpecific);
        entry.subtype = static_cast<uint16_t>(sv.subtype);
        entry.costTable = findCostTableIndex(twoDas, "iprp_bonuscost", 1);
        if (!findCostRowByInt(twoDas, "iprp_bonuscost", {"value", "cost"}, v, entry.costValue)) {
            err = "iprp_bonuscost missing row for save " + std::to_string(v);
            return false;
        }
        return true;
    }

    if (kind == "damage_resistance") {
        int v = intVal(0);
        if (v != 5 && v != 10) {
            err = "damage_resistance value must be 5 or 10";
            return false;
        }
        entry.propertyName = static_cast<uint16_t>(ItemProperty::DamageResistance);
        if (!findDamageTypeSubtype(twoDas, subtypeStr, entry.subtype)) {
            err = "invalid damage_resistance subtype '" + subtypeStr + "'";
            return false;
        }
        entry.costTable = findCostTableIndex(twoDas, "iprp_resistcost", 7);
        if (!findCostRowByInt(twoDas, "iprp_resistcost", {"amount", "value", "cost"}, v, entry.costValue)) {
            err = "iprp_resistcost missing row for " + std::to_string(v);
            return false;
        }
        return true;
    }

    if (kind == "damage_reduction") {
        int v = intVal(0);
        int pwr = 1;
        if (obj.contains("param") && (obj.at("param").is_int64() || obj.at("param").is_uint64())) {
            pwr = static_cast<int>(obj.at("param").to_number<int64_t>());
        } else if (!subtypeStr.empty()) {
            pwr = parseOptionalIntStr(subtypeStr, 1);
        }
        if ((v != 5 && v != 10) || pwr < 1 || pwr > 3) {
            err = "damage_reduction value must be 5|10 and soak power 1..3";
            return false;
        }
        entry.propertyName = static_cast<uint16_t>(ItemProperty::DamageReduction);
        entry.subtype = static_cast<uint16_t>(pwr - 1);
        entry.costTable = findCostTableIndex(twoDas, "iprp_soakcost", 8);
        if (!findCostRowByInt(twoDas, "iprp_soakcost", {"amount", "value", "cost"}, v, entry.costValue)) {
            err = "iprp_soakcost missing row for " + std::to_string(v);
            return false;
        }
        return true;
    }

    if (kind == "regen_hp" || kind == "regen_fp") {
        int v = intVal(0);
        if (v < 1 || v > 3) {
            err = kind + " value must be 1..3";
            return false;
        }
        entry.propertyName = static_cast<uint16_t>(
            kind == "regen_fp" ? ItemProperty::RegenerationForcePoints : ItemProperty::Regeneration);
        entry.subtype = 0;
        entry.costTable = findCostTableIndex(twoDas, "iprp_bonuscost", 1);
        if (!findCostRowByInt(twoDas, "iprp_bonuscost", {"value", "cost"}, v, entry.costValue)) {
            err = "iprp_bonuscost missing row for regen " + std::to_string(v);
            return false;
        }
        return true;
    }

    if (kind == "blaster_deflect") {
        int v = intVal(0);
        if (v < 1 || v > 4) {
            err = "blaster_deflect value must be 1..4";
            return false;
        }
        entry.propertyName = static_cast<uint16_t>(ItemProperty::BlasterBoltDeflectIncrease);
        entry.subtype = 0;
        entry.costTable = findCostTableIndex(twoDas, "iprp_bonuscost", 1);
        if (!findCostRowByInt(twoDas, "iprp_bonuscost", {"value", "cost"}, v, entry.costValue)) {
            err = "iprp_bonuscost missing row for deflect " + std::to_string(v);
            return false;
        }
        return true;
    }

    if (kind == "force_resistance") {
        int v = intVal(0);
        if (v < 12 || v > 24) {
            err = "force_resistance value must be 12..24";
            return false;
        }
        entry.propertyName = static_cast<uint16_t>(ItemProperty::ImprovedForceResistance);
        entry.subtype = 0;
        std::string tbl = twoDas.get("iprp_srcost") ? "iprp_srcost" : "iprp_bonuscost";
        entry.costTable = findCostTableIndex(twoDas, tbl, 1);
        if (!findClosestRowByInt(twoDas, tbl, {"value", "cost"}, v, 1, 24, entry.costValue)) {
            err = tbl + " missing row for force_resistance " + std::to_string(v);
            return false;
        }
        return true;
    }

    if (kind == "immunity") {
        ImmunityType imm = ImmunityType::None;
        if (!allowlistedImmunity(subtypeStr, imm)) {
            err = "immunity subtype '" + subtypeStr + "' not allowlisted";
            return false;
        }
        entry.propertyName = static_cast<uint16_t>(ItemProperty::Immunity);
        entry.subtype = static_cast<uint16_t>(imm);
        return true;
    }

    if (kind == "bonus_feat") {
        FeatType feat = FeatType::Invalid;
        if (!allowlistedBonusFeat(subtypeStr, feat, k2Available, err)) {
            return false;
        }
        entry.propertyName = static_cast<uint16_t>(ItemProperty::BonusFeat);
        entry.subtype = static_cast<uint16_t>(feat);
        return true;
    }

    if (kind == "damage_immunity_pct") {
        if (!npc) {
            err = "damage_immunity_pct is restricted to NPC traits";
            return false;
        }
        int v = intVal(0);
        if (v != 25 && v != 50) {
            err = "damage_immunity_pct value must be 25 or 50";
            return false;
        }
        entry.propertyName = static_cast<uint16_t>(ItemProperty::ImmunityDamageType);
        if (!findDamageTypeSubtype(twoDas, subtypeStr, entry.subtype)) {
            err = "invalid damage_immunity_pct subtype '" + subtypeStr + "'";
            return false;
        }
        entry.costTable = findCostTableIndex(twoDas, "iprp_immuncost", 5);
        if (!findCostRowByInt(twoDas, "iprp_immuncost", {"value", "cost"}, v, entry.costValue)) {
            err = "iprp_immuncost missing row for " + std::to_string(v);
            return false;
        }
        return true;
    }

    if (kind == "on_hit") {
        int rawDc = intVal(14);
        OnHitKind ohKind = OnHitKind::Slow;
        bool timed = true;
        bool directSoftRider = false;
        int maxChance = 25;
        int maxRounds = 2;
        if (subtypeStr == "slow") { ohKind = OnHitKind::Slow; maxChance = 50; }
        else if (subtypeStr == "stun") { ohKind = OnHitKind::Stun; maxChance = 25; }
        else if (subtypeStr == "paralyze") { ohKind = OnHitKind::Paralyze; maxChance = 25; }
        else if (subtypeStr == "confusion") { ohKind = OnHitKind::Confusion; maxChance = 25; }
        else if (subtypeStr == "fear") { ohKind = OnHitKind::Fear; maxChance = 25; }
        else if (subtypeStr == "ability_drain") { ohKind = OnHitKind::AbilityDrain; timed = false; }
        else if (subtypeStr == "poison") { ohKind = OnHitKind::ItemPoison; timed = false; }
        else if (subtypeStr == "attack_disadvantage") { ohKind = OnHitKind::AttackDisadvantage; timed = false; directSoftRider = true; maxChance = 50; }
        else if (subtypeStr == "burn") { ohKind = OnHitKind::Burn; timed = false; directSoftRider = true; maxChance = 50; }
        else if (subtypeStr == "heal_block") { ohKind = OnHitKind::HealBlock; timed = false; directSoftRider = true; maxChance = 50; }
        else if (subtypeStr == "shocked") { ohKind = OnHitKind::Shocked; timed = false; directSoftRider = true; maxChance = 50; }
        else {
            err = "on_hit subtype '" + subtypeStr + "' rejected by security policy";
            return false;
        }
        int requestedChance = maxChance;
        if (obj.contains("chance")) {
            if (!obj.at("chance").is_int64() && !obj.at("chance").is_uint64()) {
                err = "on_hit chance must be an integer";
                return false;
            }
            requestedChance = static_cast<int>(obj.at("chance").to_number<int64_t>());
            if (requestedChance < 1 || requestedChance > maxChance) {
                err = "on_hit chance must be 1.." + std::to_string(maxChance);
                return false;
            }
        }
        bool isHardCc = (ohKind == OnHitKind::Stun || ohKind == OnHitKind::Paralyze ||
                         ohKind == OnHitKind::Confusion || ohKind == OnHitKind::Fear);
        int maxDc = npc ? 40 : (isHardCc ? 14 : 18);
        if (rawDc < 10 || rawDc > maxDc) {
            err = npc
                      ? "on_hit NPC DC must be 10..40"
                      : (isHardCc
                             ? "on_hit hard-CC DC must be 10..14 (boss stunlock cap)"
                             : "on_hit DC must be 10..18");
            return false;
        }
        entry.propertyName = static_cast<uint16_t>(ItemProperty::OnHitProperties);
        entry.subtype = static_cast<uint16_t>(ohKind);
        if (directSoftRider) {
            entry.costTable = Item::kDirectOnHitDCCostTable;
            entry.costValue = static_cast<uint16_t>(rawDc);
            entry.paramTable = Item::kDirectOnHitChanceParamTable;
            entry.paramValue = static_cast<uint8_t>(requestedChance);
            return true;
        }
        if (npc) {
            entry.costTable = Item::kDirectOnHitDCCostTable;
            entry.costValue = static_cast<uint16_t>(rawDc);
        } else {
            entry.costTable = findCostTableIndex(twoDas, "iprp_onhitdc", 25);
            if (!findClosestRowByInt(twoDas, "iprp_onhitdc", {"value", "cost"}, rawDc, 10, maxDc, entry.costValue)) {
                err = "iprp_onhitdc missing DC row";
                return false;
            }
        }
        if (timed) {
            entry.paramTable = 1;
            if (!findOnHitDurRow(twoDas, maxChance, maxRounds, entry.paramValue)) {
                err = "iprp_onhitdur missing bounded duration row";
                return false;
            }
        } else if (ohKind == OnHitKind::AbilityDrain) {
            int ab = 1; // Dexterity default
            if (obj.contains("param") && obj.at("param").is_string()) {
                int parsedAb = parseAbilityName(std::string(obj.at("param").as_string()));
                if (parsedAb >= 0) {
                    ab = parsedAb;
                }
            }
            entry.paramTable = 0;
            entry.paramValue = static_cast<uint8_t>(std::clamp(ab, 0, 5));
        } else {
            int p = npc ? 3 : 0;
            if (obj.contains("param") && (obj.at("param").is_int64() || obj.at("param").is_uint64())) {
                p = static_cast<int>(obj.at("param").to_number<int64_t>());
            }
            entry.paramTable = 0;
            entry.paramValue = static_cast<uint8_t>(std::clamp(p, 0, npc ? 255 : 5));
        }
        return true;
    }

    if (kind == "reactive_armor") {
        int v = intVal(0);
        if (v < 1 || v > 3) {
            err = "reactive_armor value must be 1..3";
            return false;
        }
        entry.propertyName = static_cast<uint16_t>(ItemProperty::ReactiveArmor);
        entry.subtype = 0;
        entry.costTable = 0;
        entry.costValue = static_cast<uint16_t>(v);
        return true;
    }

    if (kind == "damage_vulnerability") {
        int v = intVal(0);
        if (v != 25 && v != 50) {
            err = "damage_vulnerability value must be 25 or 50";
            return false;
        }
        entry.propertyName = static_cast<uint16_t>(ItemProperty::DamageVulnerability);
        if (!findDamageTypeSubtype(twoDas, subtypeStr, entry.subtype)) {
            err = "invalid damage_vulnerability subtype '" + subtypeStr + "'";
            return false;
        }
        entry.costTable = findCostTableIndex(twoDas, "iprp_damvulcost", 16);
        if (!findCostRowByInt(twoDas, "iprp_damvulcost", {"value", "cost", "amount"}, v, entry.costValue)) {
            err = "iprp_damvulcost missing row for " + std::to_string(v);
            return false;
        }
        return true;
    }

    if (kind == "decreased_ac") {
        int v = intVal(0);
        if (v < 1 || v > 4) {
            err = "decreased_ac value must be 1..4";
            return false;
        }
        entry.propertyName = static_cast<uint16_t>(ItemProperty::DecreasedAc);
        entry.subtype = 0; // Dodge
        entry.costTable = findCostTableIndex(twoDas, "iprp_neg5cost", 12);
        if (!findCostRowByInt(twoDas, "iprp_neg5cost", {"value", "cost"}, -v, entry.costValue)) {
            err = "iprp_neg5cost missing row for -" + std::to_string(v);
            return false;
        }
        return true;
    }

    if (kind == "decreased_save") {
        ParsedSaveSubtype sv = parseSaveSubtype(subtypeStr);
        int v = intVal(0);
        if (!sv.valid || v < 1 || v > 4) {
            err = "invalid decreased_save subtype or value (1..4)";
            return false;
        }
        entry.propertyName = static_cast<uint16_t>(
            sv.byType ? ItemProperty::DecreasedSavingThrows : ItemProperty::DecreasedSavingThrowsSpecific);
        entry.subtype = static_cast<uint16_t>(sv.subtype);
        entry.costTable = findCostTableIndex(twoDas, "iprp_neg5cost", 12);
        if (!findCostRowByInt(twoDas, "iprp_neg5cost", {"value", "cost"}, -v, entry.costValue)) {
            err = "iprp_neg5cost missing row for -" + std::to_string(v);
            return false;
        }
        return true;
    }

    if (kind == "save_edge") {
        ParsedSaveSubtype sv = parseSaveSubtype(subtypeStr);
        if (!sv.valid) {
            err = "invalid save_edge subtype '" + subtypeStr + "'";
            return false;
        }
        std::string valStr = (obj.contains("value") && obj.at("value").is_string())
                                 ? boost::to_lower_copy(boost::trim_copy(std::string(obj.at("value").as_string())))
                                 : std::string();
        const bool isAdv = (valStr == "adv" || valStr == "advantage");
        const bool isDis = (valStr == "dis" || valStr == "disadvantage");
        if (!isAdv && !isDis) {
            err = "save_edge value must be adv or dis";
            return false;
        }
        entry.propertyName = static_cast<uint16_t>(ItemProperty::SaveEdge);
        entry.subtype = static_cast<uint16_t>(sv.subtype);
        entry.paramTable = sv.byType ? 1 : 0;
        entry.costTable = 0;
        entry.costValue = isAdv ? Item::kSaveEdgeAdvantage : Item::kSaveEdgeDisadvantage;
        return true;
    }

    if (kind == "decreased_ability") {
        int ab = parseAbilityName(subtypeStr);
        int v = intVal(0);
        if (ab < 0 || v < 1 || v > 4) {
            err = "invalid decreased_ability subtype or value (1..4)";
            return false;
        }
        entry.propertyName = static_cast<uint16_t>(ItemProperty::DecreasedAbilityScore);
        entry.subtype = static_cast<uint16_t>(ab);
        entry.costTable = findCostTableIndex(twoDas, "iprp_neg10cost", 21);
        if (!findCostRowByInt(twoDas, "iprp_neg10cost", {"value", "cost"}, -v, entry.costValue) &&
            !findCostRowByInt(twoDas, "iprp_neg10cost", {"value", "cost"}, v, entry.costValue)) {
            err = "iprp_neg10cost missing row for -" + std::to_string(v);
            return false;
        }
        return true;
    }

    if (kind == "decreased_skill") {
        int sk = parseSkillName(subtypeStr);
        int v = intVal(0);
        if (sk < 0 || v < 1 || v > 6) {
            err = "invalid decreased_skill subtype or value (1..6)";
            return false;
        }
        entry.propertyName = static_cast<uint16_t>(ItemProperty::DecreasedSkillModifier);
        entry.subtype = static_cast<uint16_t>(sk);
        entry.costTable = findCostTableIndex(twoDas, "iprp_neg10cost", 21);
        if (!findCostRowByInt(twoDas, "iprp_neg10cost", {"value", "cost"}, -v, entry.costValue) &&
            !findCostRowByInt(twoDas, "iprp_neg10cost", {"value", "cost"}, v, entry.costValue)) {
            err = "iprp_neg10cost missing row for -" + std::to_string(v);
            return false;
        }
        return true;
    }

    if (kind == "activate_gadget") {
        int row = intVal(-1);
        if (!tactical_abilities::isGadgetSpell(row)) {
            err = "activate_gadget row must be a valid Phase 1 gadget spell";
            return false;
        }
        const int baseLvl = tactical_abilities::gadgetBasePowerLevel(row);
        int powerLvl = baseLvl;
        if (obj.contains("power_level")) {
            if (!(obj.at("power_level").is_int64() || obj.at("power_level").is_uint64())) {
                err = "activate_gadget power_level must be integer";
                return false;
            }
            powerLvl = static_cast<int>(obj.at("power_level").to_number<int64_t>());
            if (powerLvl < baseLvl || powerLvl > 9) {
                err = "activate_gadget power_level out of range";
                return false;
            }
        }
        entry.propertyName = static_cast<uint16_t>(ItemProperty::ActivateItem);
        entry.subtype = static_cast<uint16_t>(row);
        entry.costTable = 3;  // iprp_chargecost.2da
        entry.costValue = 13; // Unlimited_Use (never consumed)
        entry.paramTable = 0;
        entry.paramValue = static_cast<uint8_t>(powerLvl);
        return true;
    }

    err = "unknown craft property kind '" + kind + "'";
    return false;
}

bool isCraftMetaAttenuated(const net::ItemCraftMeta &craft) {
    if ((craft.durability != Item::kNoDurability && craft.durability < 20) ||
        (craft.flags & Item::kCraftFlagAttenuated) != 0) {
        return true;
    }
    return (craft.flags & Item::kCraftFlagRequiresAttunement) != 0 &&
           (craft.flags & Item::kCraftFlagAttuned) == 0;
}

void attachCraftFieldsToInventoryJson(boost::json::object &entry, const net::ItemCraftMeta &craft, bool attenuated) {
    if (craft.empty()) {
        return;
    }
    entry["craftId"] = craft.craftId;
    entry["makerMark"] = craft.makerMark;
    entry["durability"] = static_cast<int>(craft.durability);
    entry["craftFlags"] = static_cast<int>(craft.flags);
    entry["requiresAttunement"] = (craft.flags & Item::kCraftFlagRequiresAttunement) != 0;
    entry["attuned"] = (craft.flags & Item::kCraftFlagAttuned) != 0;
    entry["attenuated"] = attenuated;
    if (craft.modelVar >= 0) {
        entry["modelVar"] = static_cast<int>(craft.modelVar);
    }
    if (craft.textureVar >= 0) {
        entry["textureVar"] = static_cast<int>(craft.textureVar);
    }
    if (craft.setId != 0) {
        entry["setId"] = static_cast<int>(craft.setId);
        entry["setPlanet"] = Item::craftedSetPlanetName(craft.setId);
        entry["setName"] = Item::craftedSetDisplayName(craft.setId);
    }
    boost::json::array parr;
    for (const auto &p : craft.customProps) {
        boost::json::object po;
        po["propertyName"] = static_cast<int>(p.propertyName);
        po["subtype"] = static_cast<int>(p.subtype);
        po["costTable"] = static_cast<int>(p.costTable);
        po["costValue"] = static_cast<int>(p.costValue);
        po["paramTable"] = static_cast<int>(p.paramTable);
        po["paramValue"] = static_cast<int>(p.paramValue);
        parr.push_back(std::move(po));
        if (!attenuated &&
            p.propertyName == static_cast<uint16_t>(ItemProperty::ActivateItem) &&
            tactical_abilities::isGadgetSpell(p.subtype)) {
            entry["activateSpell"] = static_cast<int>(p.subtype);
            entry["gadgetPowerLevel"] = std::clamp<int>(
                p.paramValue,
                tactical_abilities::gadgetBasePowerLevel(p.subtype),
                9);
        }
    }
    entry["customProps"] = std::move(parr);
}

// One effect of an aoe_resolve, e.g. "venom:3:40" -> {venom, 3, 40}.
struct AoeEffectPart {
    std::string kind;
    float first {0.0f};
    float second {0.0f};
    std::string word; // check:<kind>
    std::string sub;  // check:resist:<damage type>:<n> and check:save:<save>:<dc>
};

// GEARCHECK-1 Element check: the damage types a check:resist can name.
static const std::map<std::string, DamageType> &gearCheckDamageTypes() {
    static const std::map<std::string, DamageType> table {
        {"acid", DamageType::Acid}, {"cold", DamageType::Cold}, {"electrical", DamageType::Electrical},
        {"fire", DamageType::Fire}, {"sonic", DamageType::Sonic}, {"ion", DamageType::Ion},
        {"blaster", DamageType::Blaster}, {"dark_side", DamageType::DarkSide}, {"light_side", DamageType::LightSide}};
    return table;
}

// GEARCHECK-1 Resolve check: the saves a check:save can name (nwscript SAVING_THROW_*).
static const std::map<std::string, int> &gearCheckSaves() {
    static const std::map<std::string, int> table {{"fortitude", 1}, {"reflex", 2}, {"will", 3}};
    return table;
}

// GEARCHECK-1: the immunities a boss gear check can ask about.
static const std::map<std::string, ImmunityType> &gearCheckImmunities() {
    static const std::map<std::string, ImmunityType> table {
        {"mind", ImmunityType::MindSpells},
        {"poison", ImmunityType::Poison},
        {"disease", ImmunityType::Disease},
        {"fear", ImmunityType::Fear},
        {"paralysis", ImmunityType::Paralysis},
        {"slow", ImmunityType::Slow},
        {"stun", ImmunityType::Stun},
        {"sleep", ImmunityType::Sleep},
        {"knockdown", ImmunityType::Knockdown},
        {"crit", ImmunityType::CriticalHit},
        {"death", ImmunityType::Death},
    };
    return table;
}

std::string parseAoeEffects(const std::string &spec, std::vector<AoeEffectPart> &parts) {
    static const std::set<std::string> legacy {"damage", "heal", "stun"};
    std::vector<std::string> tokens;
    boost::split(tokens, spec, boost::is_any_of("+"));
    for (const auto &token : tokens) {
        std::vector<std::string> fields;
        boost::split(fields, token, boost::is_any_of(":"));
        AoeEffectPart part;
        part.kind = boost::trim_copy(fields[0]);
        auto number = [&](size_t index, float fallback, float lo, float hi, float &value) -> bool {
            if (index >= fields.size()) {
                value = fallback;
                return true;
            }
            try {
                size_t used = 0;
                value = std::stof(fields[index], &used);
                return used == fields[index].size() && std::isfinite(value) && value >= lo && value <= hi;
            } catch (const std::exception &) {
                return false;
            }
        };
        bool ok = true;
        if (legacy.count(part.kind)) {
            ok = fields.size() == 1;
        } else if (part.kind == "venom") {
            // Stacks to add (1..5) and the Fortitude DC that resists them
            // (default 99: no save; antidotes and cures are the counter).
            ok = fields.size() >= 2 && fields.size() <= 3 &&
                 number(1, 1.0f, 1.0f, 5.0f, part.first) && number(2, 99.0f, 0.0f, 99.0f, part.second);
        } else if (part.kind == "push") {
            ok = fields.size() == 2 && number(1, 0.0f, 0.1f, 12.0f, part.first);
        } else if (part.kind == "knockdown") {
            ok = fields.size() <= 2 && number(1, 3.0f, 0.5f, 10.0f, part.first);
        } else if (part.kind == "fear") {
            ok = fields.size() >= 2 && fields.size() <= 3 &&
                 number(1, 0.0f, 1.0f, 99.0f, part.first) && number(2, 30.0f, 1.0f, 60.0f, part.second);
        } else if (part.kind == "shocked") {
            // COND-1: shocked[:<seconds>], default 6 s (two rounds).
            ok = fields.size() <= 2 && number(1, 6.0f, 0.5f, 60.0f, part.first);
        } else if (part.kind == "slowed") {
            // COND-1: slowed:<levels 1..4>[:<seconds>], default 6 s.
            ok = fields.size() >= 2 && fields.size() <= 3 && number(1, 1.0f, 1.0f, 4.0f, part.first) &&
                 number(2, 6.0f, 0.5f, 60.0f, part.second);
        } else if (part.kind == "exhaustion") {
            // COND-1: exhaustion[:<levels 1..6>], default 1.
            ok = fields.size() <= 2 && number(1, 1.0f, 1.0f, 6.0f, part.first);
        } else if (part.kind == "check") {
            // GEARCHECK-1: applies nothing; reports who is protected by the named immunity,
            // or (check:force_resistance:<dc>, the Void check) by Force resistance of at least dc.
            auto word = fields.size() >= 2 ? boost::trim_copy(fields[1]) : std::string();
            if (word == "force_resistance") {
                ok = fields.size() == 3 && number(2, 0.0f, 1.0f, 99.0f, part.first);
            } else if (word == "resist" || word == "save") {
                // check:resist:<damage type>:<amount> (the Element check) and
                // check:save:<fortitude|reflex|will>:<dc> (the Resolve check).
                auto sub = fields.size() == 4 ? boost::trim_copy(fields[2]) : std::string();
                bool known = word == "resist" ? gearCheckDamageTypes().count(sub) > 0 : gearCheckSaves().count(sub) > 0;
                ok = known && number(3, 0.0f, 1.0f, 99.0f, part.first);
                if (ok) {
                    part.sub = sub;
                }
            } else {
                ok = fields.size() == 2 && gearCheckImmunities().count(word) > 0;
            }
            if (ok) {
                part.word = word;
            }
        } else if (tokens.size() == 1 && fields.size() == 1) {
            continue; // an unknown single word does nothing, as before
        } else {
            return "unknown effect '" + part.kind + "'";
        }
        if (!ok) {
            return "invalid effect '" + token + "'";
        }
        parts.push_back(std::move(part));
    }
    return "";
}

// Krayt Venom (EVENT-2): a poison of 1% of max HP every 3 s for 30 s per
// stack, at most 5 stacks. At the cap the oldest stack gives way, so a
// fresh dose always lasts its 30 s.
constexpr int kKraytVenomMaxStacks = 5;
constexpr float kKraytVenomDuration = 30.0f;
constexpr float kKraytVenomPeriod = 3.0f;

bool isKraytVenom(const EffectInstance &instance) {
    auto poison = std::dynamic_pointer_cast<PoisonEffect>(instance.effect);
    return poison && poison->poisonType() == Poison::DamageVirulent && poison->profile() &&
           poison->profile()->duration == kKraytVenomDuration && poison->profile()->period == kKraytVenomPeriod;
}

int countKraytVenom(const Creature &creature) {
    return static_cast<int>(std::count_if(creature.effects().begin(), creature.effects().end(), isKraytVenom));
}

int applyKraytVenom(Creature &creature, int stacks, int saveDC) {
    PoisonProfile profile;
    profile.saveDC = saveDC;
    profile.duration = kKraytVenomDuration;
    profile.period = kKraytVenomPeriod;
    profile.hitPointDamage = std::max(1, creature.maxHitPoints() / 100);
    for (int i = 0; i < stacks; ++i) {
        if (countKraytVenom(creature) >= kKraytVenomMaxStacks) {
            auto oldest = std::find_if(creature.effects().begin(), creature.effects().end(), isKraytVenom);
            if (oldest != creature.effects().end()) {
                creature.removeEffect(oldest->effect);
            }
        }
        creature.applyEffect(std::make_shared<PoisonEffect>(Poison::DamageVirulent, profile), DurationType::Temporary, kKraytVenomDuration);
    }
    return countKraytVenom(creature);
}

bool parseSandboxInt(const std::string &s, int &val) {
    try {
        size_t idx = 0;
        val = std::stoi(s, &idx);
        return idx == s.size();
    } catch (const std::exception &) {
        return false;
    }
}

} // namespace

void CoopSession::hostApplyAlignBoonsToGuest(
    const std::string &playerKey,
    Creature *creature,
    GuestCharacter *guest) {
    (void)guest;
    if (!creature) {
        return;
    }
    const std::string key = boost::to_lower_copy(boost::trim_copy(playerKey));
    auto it = _alignBoonState.find(key);
    if (it != _alignBoonState.end()) {
        creature->setAlignmentTier5Boons(it->second.light, it->second.dark, it->second.masterySpell);
    } else {
        creature->syncAlignmentBoonAbilities();
        creature->recalculateForcePoints();
    }
}

void CoopSession::hostApplyDestinyToGuest(const std::string &playerKey, Creature *creature, GuestCharacter *guest) {
    (void)guest;
    const std::string key = boost::to_lower_copy(boost::trim_copy(playerKey));
    auto it = _destinyState.find(key);
    const bool active = it != _destinyState.end() && it->second.configured;
    const auto callId = static_cast<SpellType>(tactical_abilities::kCallOnDestiny);
    const auto fpId = static_cast<SpellType>(tactical_abilities::kDestinyChannelForce);
    const auto hasLoadedCall = _game.services().game.spells.get(callId) != nullptr;
    const auto hasLoadedFp = _game.services().game.spells.get(fpId) != nullptr;

    if (!active) {
        if (creature) {
            creature->clearDestinyState();
            creature->attributes().removeSpell(callId);
            creature->attributes().removeSpell(fpId);
        }
        return;
    }

    HostDestinyState &st = it->second;
    bool forceUser = false;
    if (creature) {
        const bool wasConfigured = creature->destinyConfigured();
        if (wasConfigured) {
            snapshotDestinyTransient(*creature, st, _destinyClockSec);
        }
        forceUser = tactical_abilities::isForceCapable(creature->attributes()) || creature->maxForcePoints() > 0;
        creature->setDestinyState(true, st.point, st.enemyPoint, st.finalActive);
        if (!wasConfigured) {
            creature->restoreDestinyTransientState(
                static_cast<float>(std::max(0.0, st.windowUntilSec - _destinyClockSec)),
                static_cast<float>(std::max(0.0, st.finalCooldownUntilSec - _destinyClockSec)),
                static_cast<float>(std::max(0.0, st.selfAdvantageUntilSec - _destinyClockSec)),
                st.guardUntilSec > _destinyClockSec ? st.guardTargetId : 0u,
                static_cast<float>(std::max(0.0, st.guardUntilSec - _destinyClockSec)));
        }
        creature->setDestinySkillMask(st.skillMask);
        creature->setDestinyAllSavesBonus(st.allSavesBonus);
        if (hasLoadedCall) {
            creature->attributes().addSpell(callId);
        }
        if (forceUser && hasLoadedFp) {
            creature->attributes().addSpell(fpId);
        } else {
            creature->attributes().removeSpell(fpId);
        }
    }
}

void CoopSession::onDestinySpend(Creature &caster, const std::string &mode, uint32_t targetId, float distance, bool targetAlive) {
    if (!isHost()) {
        return;
    }
    HostClient *owner = nullptr;
    for (auto &[connection, client] : _clients) {
        (void)connection;
        if (client.welcomed && (client.guestId == caster.id() || hostControlledId(client) == caster.id())) {
            owner = &client;
            break;
        }
    }
    std::string playerName = owner ? owner->name : caster.name();
    std::string key;
    if (owner) {
        key = boost::to_lower_copy(owner->name);
    } else if (_game.party().actualPlayer().get() == &caster) {
        key = "__leader__";
    } else {
        key = boost::to_lower_copy(playerName);
    }
    if (auto it = _destinyState.find(key); it != _destinyState.end()) {
        it->second.point = caster.hasDestinyPoint();
        it->second.enemyPoint = caster.hasDestinyEnemyPoint();
        it->second.finalActive = caster.destinyFinal();
        snapshotDestinyTransient(caster, it->second, _destinyClockSec);
    }
    if (_sandboxInteractions.size() >= 128) {
        _sandboxInteractions.pop_front();
    }
    _sandboxInteractions.push_back(SandboxInteraction {
        owner ? owner->clientId : 0u,
        playerName,
        caster.id(),
        targetId,
        targetAlive ? "alive" : "dead",
        "destiny_spend",
        mode,
        -1,
        distance,
    });
    if (owner) {
        owner->sheetSent.clear();
        owner->guestSent.clear();
        hostSyncGuest(*owner, true);
        hostSendSheets();
    }
}

void CoopSession::onDestinyEnemyPointConsumed(const Creature &victim, const Creature &attacker) {
    if (!isHost()) {
        return;
    }
    HostClient *owner = nullptr;
    for (auto &[connection, client] : _clients) {
        (void)connection;
        if (client.welcomed && (client.guestId == victim.id() || hostControlledId(client) == victim.id())) {
            owner = &client;
            break;
        }
    }
    std::string playerName = owner ? owner->name : victim.name();
    std::string key = owner ? boost::to_lower_copy(owner->name)
                            : (_game.party().actualPlayer().get() == &victim ? "__leader__" : boost::to_lower_copy(playerName));
    if (auto it = _destinyState.find(key); it != _destinyState.end()) {
        it->second.enemyPoint = false;
    }
    _game.floatingText().addMessage(victim, "ENEMY DESTINY EDGE!");
    hostSendCombatLog(&attacker, &victim,
                      attacker.name() + " claims Destiny Advantage against " + victim.name());
    if (_sandboxInteractions.size() >= 128) {
        _sandboxInteractions.pop_front();
    }
    _sandboxInteractions.push_back(SandboxInteraction {
        owner ? owner->clientId : 0u,
        playerName,
        victim.id(),
        attacker.id(),
        "consumed",
        "destiny_enemy_consumed",
        "enemy_point",
        -1,
        0.0f,
    });
    if (owner) {
        owner->sheetSent.clear();
        owner->guestSent.clear();
        hostSyncGuest(*owner, true);
        hostSendSheets();
    }
}

std::string CoopSession::hostVendorCredits(const std::vector<std::string> &args, boost::json::object &out) {
    // Single host tick. Never infer the result from a later balance, which
    // may include spending or income unrelated to this trade.
    int expected = 0, delta = 0;
    if (args.size() != 7 || args[4].size() != 32 ||
        args[4].find_first_not_of("0123456789abcdef") != std::string::npos ||
        !parseSandboxInt(args[5], expected) || !parseSandboxInt(args[6], delta) || delta == 0) {
        return "Usage: coopsandbox vendor_credits <client> <name> <previous|-> <id> <expected> <delta>";
    }
    for (auto &[connection, client] : _clients) {
        if (!client.welcomed || !client.guestReceived || client.replaced ||
            std::to_string(client.clientId) != args[1] || client.name != args[2]) {
            continue;
        }
        auto record = _guests.find(client.name);
        if (record == _guests.end()) {
            break;
        }
        auto &last = client.vendorCredits;
        if (!last.empty() && last.at("id").as_string() == args[4]) {
            if (last.at("previous").as_string() != args[3] ||
                last.at("expected").as_int64() != expected || last.at("delta").as_int64() != delta) {
                return "vendor_credits: conflicting operation";
            }
        } else {
            if (last.empty() ? args[3] != "-" : last.at("id").as_string() != args[3]) {
                return "vendor_credits: stale operation";
            }
            auto &wallet = record->second.credits;
            const int64_t after = static_cast<int64_t>(wallet) + delta;
            const bool apply = wallet == expected && after >= 0 && after <= kMaxGuestCredits;
            last = {{"id", args[4]}, {"previous", args[3]}, {"expected", expected}, {"delta", delta}, {"applied", apply}};
            if (apply) {
                wallet = static_cast<int32_t>(after);
                client.sheetSent.clear();
                client.inventorySent.clear();
                client.guestSent.clear();
                hostSyncGuest(client, true);
                hostSendGuestInventory(client);
                hostSendSheets();
            }
        }
        out["ok"] = true;
        out["guest"] = client.name;
        out["clientId"] = client.clientId;
        out["vendorCredits"] = last;
        return "";
    }
    return "vendor_credits: guest unavailable";
}

static void restoreLiveGuestVitalityAfterBuildChange(
    Creature &creature,
    int16_t baseHp,
    const std::string &fallbackName = std::string()) {
    const bool wasDead = creature.isDead();
    if (wasDead && creature.exhaustionLevel() >= Creature::kMaxExhaustionLevel) {
        creature.restoreExhaustionLevel(Creature::kMaxExhaustionLevel - 1);
    }
    creature.setMaxHitPoints(baseHp);
    if (wasDead) {
        creature.setRaiseable(true);
        if (!creature.resurrect(100)) {
            creature.setCurrentHitPoints(creature.maxHitPoints());
        }
        if (creature.name().empty() && !fallbackName.empty()) {
            creature.setName(fallbackName);
        }
    }
    creature.setCurrentHitPoints(creature.maxHitPoints() + creature.temporaryHitPoints());
}

std::string CoopSession::hostSandboxOp(const std::vector<std::string> &args, boost::json::object &out) {
    if (args.empty()) {
        return "Usage: coopsandbox <init_host|spawn|grant|perk|move|revive|redirect|set_faction|kill|inspect_barks> ...";
    }
    const std::string op = boost::to_lower_copy(args[0]);
    if (op != "inspect_barks" && op != "inspect_hud" && (!isHost() || !freeMode())) {
        return "coopsandbox: host, Free Mode only";
    }
    auto findClient = [&](const std::string &who) -> HostClient * {
        for (auto &[connection, client] : _clients) {
            if (boost::iequals(client.name, who)) {
                return &client;
            }
        }
        for (auto &[connection, client] : _clients) {
            if (std::to_string(client.clientId) == who) {
                return &client;
            }
        }
        return nullptr;
    };
    auto parseFloat = [](const std::string &s, float &val) -> bool {
        try {
            size_t idx = 0;
            val = std::stof(s, &idx);
            return idx == s.size() && std::isfinite(val);
        } catch (const std::exception &) {
            return false;
        }
    };
    auto drainInteractionsJson = [this]() -> boost::json::array {
        boost::json::array items;
        for (const auto &ev : _sandboxInteractions) {
            boost::json::object item;
            item["clientId"] = ev.clientId;
            item["player"] = ev.player;
            item["actorId"] = ev.actorId;
            item["targetId"] = ev.targetId;
            item["tag"] = ev.tag;
            item["role"] = ev.role;
            item["action"] = ev.action;
            item["skill"] = ev.skill;
            item["distance"] = ev.distance;
            items.push_back(std::move(item));
        }
        _sandboxInteractions.clear();
        return items;
    };
    auto drainClusterChatJson = [this]() -> boost::json::array {
        auto drained = takeOutboundClusterChat();
        boost::json::array arr;
        for (const auto &item : drained) {
            boost::json::object obj;
            obj["seq"] = static_cast<int64_t>(item.seq);
            obj["sender"] = item.sender;
            obj["name"] = item.name;
            obj["colour"] = static_cast<int>(item.colour);
            obj["channel"] = mmoChannelId(item.channel);
            obj["text"] = item.text;
            obj["phase"] = item.phaseId;
            if (isSandboxHost() && item.channel == MmoChatChannel::Party) {
                obj["senderGuest"] = item.senderGuest;
                obj["senderGeneration"] = item.senderGeneration;
                obj["senderParty"] = item.senderParty;
            }
            arr.push_back(std::move(obj));
        }
        return arr;
    };
    auto parseInt = parseSandboxInt;
    auto appendPollEventsFields = [&](boost::json::object &target) {
        boost::json::array chatArr;
        boost::json::array chatEventsArr;
        const auto &lines = _chatLog.lines();
        const size_t count = std::min<size_t>(lines.size(), 100);
        for (size_t i = lines.size() - count; i < lines.size(); ++i) {
            chatArr.push_back(boost::json::value(lines[i].name + ": " + lines[i].text));
            boost::json::object evObj;
            evObj["sender"] = lines[i].sender;
            evObj["name"] = lines[i].name;
            evObj["text"] = lines[i].text;
            evObj["time"] = lines[i].time;
            chatEventsArr.push_back(std::move(evObj));
        }
        target["chat"] = std::move(chatArr);
        target["chat_events"] = std::move(chatEventsArr);
        target["events"] = drainInteractionsJson();
        target["partyChatIds"] = isSandboxHost();
        target["partyMemberIds"] = isSandboxHost();
        target["phaseClientIds"] = isSandboxHost();
        target["alignmentClientIds"] = isSandboxHost();
        target["messages"] = drainClusterChatJson();
    };

    if (op == "init_host") {
        _sandboxHostActive = true;
        syncNoStoryState();
        _game._globalFade.resetSession();
        _game._dialogFade.resetSession();
        {
            Notice msg {NoticeKind::SessionFlags, hostSessionFlagsPayload()};
            auto bytes = encode(msg);
            for (auto &[connection, client] : _clients) {
                if (client.welcomed) {
                    send(connection, bytes);
                }
            }
        }
        auto module = _game.module();
        auto area = module ? module->area() : nullptr;
        if (!module || !area) {
            return "no active area";
        }
        if (auto pc = _game.party().actualPlayer()) {
            pc->setImmortal(true);
            pc->setFaction(Faction::Neutral);
        }
        bool neutralize = args.size() < 2 || args[1] != "0";
        int neutralized = 0;
        if (neutralize) {
            for (auto &obj : area->getObjectsByType(ObjectType::Creature)) {
                auto c = std::static_pointer_cast<Creature>(obj);
                if (!c || c->isDead() || !c->isRuntimeLive() ||
                    _game.party().isMember(*c) || isStandIn(c->id()) || isPlayerControlled(c->id())) {
                    continue;
                }
                if (c->faction() != Faction::Neutral) {
                    c->setFaction(Faction::Neutral);
                    ++neutralized;
                }
            }
        }
        out["ok"] = true;
        out["module"] = module->name();
        out["leader"] = _game.party().actualPlayer() ? _game.party().actualPlayer()->id() : 0;
        out["neutralized"] = neutralized;
        return "";
    }

    if (op == "spawn") {
        if (args.size() < 6) {
            return "Usage: coopsandbox spawn <tpl> <x> <y> <z> <faction> [hp]";
        }
        auto module = _game.module();
        auto area = module ? module->area() : nullptr;
        if (!area) {
            return "no active area";
        }
        std::string tpl = boost::to_lower_copy(args[1]);
        float x = 0.0f, y = 0.0f, z = 0.0f;
        int fac = 1, hpOverride = 0;
        if (!parseFloat(args[2], x) || !parseFloat(args[3], y) || !parseFloat(args[4], z) || !parseInt(args[5], fac)) {
            return "coopsandbox spawn: invalid coordinates or faction";
        }
        if (args.size() >= 7 && !parseInt(args[6], hpOverride)) {
            return "coopsandbox spawn: invalid hp override";
        }
        if (!_game.services().resource.gffs.get(tpl, resource::ResType::Utc)) {
            return "blueprint not found: " + tpl;
        }
        auto creature = _game.newCreatureFromBlueprint(tpl);
        if (!creature || creature->maxHitPoints() <= 0) {
            return "failed to spawn creature: " + tpl;
        }
        creature->setPosition(glm::vec3(x, y, z));
        area->snapObjectToWalkmeshSafe(*creature, 0.75f, 14.0f);
        area->add(creature);
        creature->runSpawnScript();
        creature->setFaction(static_cast<Faction>(fac));
        if (hpOverride > 0) {
            creature->setMaxHitPoints(hpOverride);
            creature->setCurrentHitPoints(hpOverride);
        }
        const glm::vec3 snappedPos = creature->position();
        out["ok"] = true;
        out["id"] = creature->id();
        out["tpl"] = tpl;
        out["hp"] = creature->currentHitPoints();
        out["maxhp"] = creature->maxHitPoints();
        out["x"] = snappedPos.x;
        out["y"] = snappedPos.y;
        out["z"] = snappedPos.z;
        return "";
    }

    // Bank operations opt in with a trailing marker and connection. Verify both
    // on this tick, before a numeric name could redirect the ordinary command.
    const size_t bankArg = op == "forge_item" ? 3 : 5;
    const bool bank = (op == "grant" || op == "forge_item" || op == "take_item") &&
                      args.size() > bankArg && args[bankArg] == "bank";
    const bool bankDeposit = bank && op == "take_item" && args.size() == 8;
    if (bank) {
        auto *client = findClient(args[1]);
        if ((!bankDeposit && args.size() != bankArg + 2) || !client || client->name != args[bankArg + 1] ||
            std::to_string(client->clientId) != args[1] || !client->welcomed ||
            !client->guestReceived || client->replaced) {
            return "bank: guest unavailable";
        }
        hostSyncGuest(*client, false);
    }

    if (op == "vendor_item") {
        if (args.size() != 6 || (args[4] != "grant" && args[4] != "forge_item") ||
            args[5].empty() || args[5].find(',') != std::string::npos) {
            return "Usage: coopsandbox vendor_item <client> <name> <debit> <grant|forge_item> <item>";
        }
        // Resolve by exact name first, then require the original live ID.
        // The inner command uses that same name on this same host tick.
        auto *client = findClient(args[2]);
        if (!client || client->name != args[2] || std::to_string(client->clientId) != args[1] ||
            !client->welcomed || !client->guestReceived || client->replaced) {
            return "vendor_item: guest unavailable";
        }
        auto &debit = client->vendorCredits;
        if (debit.empty() || debit.at("id").as_string() != args[3] ||
            !debit.at("applied").as_bool() || debit.at("delta").as_int64() >= 0 || debit.contains("item")) {
            return "vendor_item: no unused debit";
        }
        // Reserve before calling into the existing delivery code. An exception
        // leaves a consumed request with no verdict, never a second delivery.
        debit["item"] = nullptr;
        boost::json::object result;
        const bool forge = args[4] == "forge_item";
        hostSyncGuest(*client, false);
        auto record = _guests.find(client->name);
        if (record == _guests.end()) {
            return "vendor_item: guest unavailable";
        }
        std::string error;
        if (forge) {
            error = hostSandboxOp({"forge_item", client->name, args[5], "vendor"}, result);
        } else if (args[5].size() > 16 || !vendorItemFits(record->second, GuestItem {args[5]})) {
            error = "vendor_item: no saved inventory space";
        } else {
            error = hostSandboxOp({"grant", client->name, "0", "0", args[5]}, result);
        }
        const bool applied = error.empty() && result.at("ok").as_bool() &&
                             (forge || result.at("items").as_array().size() == 1);
        boost::json::object item;
        item["kind"] = args[4];
        item["applied"] = applied;
        if (applied) {
            item["resref"] = forge ? result.at("resref") : result.at("items").as_array().front();
            if (forge) {
                item["craftId"] = result.at("craftId");
            }
        }
        debit["item"] = std::move(item);
        out["ok"] = true;
        out["guest"] = client->name;
        out["clientId"] = client->clientId;
        out["vendorCredits"] = debit;
        return "";
    }

    if (op == "vendor_credits") {
        return hostVendorCredits(args, out);
    }

    if (op == "grant") {
        if (args.size() < 4) {
            return "Usage: coopsandbox grant <who> <xp_delta> <credit_delta> [csv_items]";
        }
        auto *client = findClient(args[1]);
        if (!client) {
            return "no such player";
        }
        auto record = _guests.find(client->name);
        if (record == _guests.end()) {
            return "no guest record for that player";
        }
        int xpDelta = 0, crDelta = 0;
        if (!parseInt(args[2], xpDelta) || !parseInt(args[3], crDelta)) {
            return "coopsandbox grant: invalid xp or credit delta";
        }
        auto creature = client->guestId ? _game.getObjectById<Creature>(client->guestId) : nullptr;
        if (bank) {
            std::vector<std::string> batch;
            boost::split(batch, args[4], boost::is_any_of(","));
            if (xpDelta || crDelta || batch.empty() || batch.size() > 20 ||
                batch.front().empty() || batch.front().size() > 16 ||
                !std::all_of(batch.begin(), batch.end(), [&](const auto &s) { return s == batch.front(); })) {
                return "bank: invalid batch";
            }
            if (!vendorItemFits(record->second, GuestItem {batch.front()}, batch.size())) {
                boost::json::array skipped;
                for (const auto &item : batch) {
                    skipped.emplace_back(item);
                }
                out["ok"] = true;
                out["guest"] = client->name;
                out["items"] = boost::json::array {};
                out["skipped"] = std::move(skipped);
                return "";
            }
        }
        if (xpDelta > 0) {
            if (creature && creature->isRuntimeLive()) {
                creature->giveXP(xpDelta);
                record->second.xp = static_cast<int32_t>(creature->xp());
            } else {
                record->second.xp = static_cast<int32_t>(std::min<int64_t>(static_cast<int64_t>(record->second.xp) + xpDelta, INT32_MAX));
            }
        }
        if (crDelta != 0) {
            record->second.credits = static_cast<int32_t>(std::clamp<int64_t>(static_cast<int64_t>(record->second.credits) + crDelta, 0, kMaxGuestCredits));
        }
        boost::json::array added;
        boost::json::array skipped;
        auto validItemResRef = [](const std::string &resref) -> bool {
            if (resref.empty() || resref.size() > 16) {
                return false;
            }
            for (char c : resref) {
                if (!(std::isalnum(static_cast<unsigned char>(c)) || c == '_')) {
                    return false;
                }
            }
            return true;
        };
        if (args.size() >= 5 && !args[4].empty() && args[4] != "-") {
            std::vector<std::string> tokens;
            boost::split(tokens, args[4], boost::is_any_of(","));
            for (auto &rawTok : tokens) {
                std::string itemTpl = boost::to_lower_copy(boost::trim_copy(rawTok));
                if (itemTpl.empty() || itemTpl == "-") {
                    continue;
                }
                if (!validItemResRef(itemTpl) ||
                    !_game.services().resource.gffs.get(itemTpl, resource::ResType::Uti)) {
                    skipped.push_back(boost::json::value(itemTpl));
                    continue;
                }
                if (creature && creature->isRuntimeLive()) {
                    auto item = _game.newItemFromBlueprint(itemTpl);
                    if (item) {
                        bool equippedNow = false;
                        if (item->isEquippable(InventorySlots::body) &&
                            !creature->getEquippedItem(InventorySlots::body)) {
                            equippedNow = creature->equip(InventorySlots::body, item);
                        } else if (item->isEquippable(InventorySlots::rightWeapon) &&
                                   !creature->getEquippedItem(InventorySlots::rightWeapon)) {
                            equippedNow = creature->equip(InventorySlots::rightWeapon, item);
                        }
                        if (!equippedNow) {
                            creature->addItem(item);
                        }
                        added.push_back(boost::json::value(itemTpl));
                    } else {
                        skipped.push_back(boost::json::value(itemTpl));
                    }
                } else if (record->second.items.size() < kMaxGuestItems) {
                    record->second.items.push_back({itemTpl, 1, kGuestInventory, 0, -1});
                    added.push_back(boost::json::value(itemTpl));
                }
            }
        }
        client->sheetSent.clear();
        client->inventorySent.clear();
        client->guestSent.clear();
        hostSyncGuest(*client, true);
        hostSendGuestInventory(*client);
        hostSendSheets();
        out["ok"] = true;
        out["guest"] = client->name;
        out["xp"] = record->second.xp;
        out["credits"] = record->second.credits;
        out["items"] = std::move(added);
        out["skipped"] = std::move(skipped);
        return "";
    }

    if (op == "move") {
        if (args.size() < 5) {
            return "Usage: coopsandbox move <who_or_id> <x> <y> <z> [hp]";
        }
        auto *client = findClient(args[1]);
        std::shared_ptr<Creature> creature;
        if (client) {
            creature = client->guestId ? _game.getObjectById<Creature>(client->guestId) : nullptr;
        } else {
            int objId = 0;
            if (parseInt(args[1], objId) && objId > 0) {
                creature = _game.getObjectById<Creature>(static_cast<uint32_t>(objId));
            }
        }
        auto area = _game.module() ? _game.module()->area() : nullptr;
        if (!creature || !creature->isRuntimeLive() || !area) {
            return client ? "that player's character is not here" : "no such player or creature";
        }
        float x = 0.0f, y = 0.0f, z = 0.0f;
        if (!parseFloat(args[2], x) || !parseFloat(args[3], y) || !parseFloat(args[4], z)) {
            return "coopsandbox move: invalid coordinates";
        }
        creature->clearAllActions();
        creature->setPosition(glm::vec3(x, y, z));
        area->snapObjectToWalkmeshSafe(*creature, 0.75f, 14.0f);
        if (args.size() >= 6) {
            int hpVal = 0;
            if (!parseInt(args[5], hpVal)) {
                return "coopsandbox move: invalid hp";
            }
            if (hpVal > 0 && !creature->isDead()) {
                creature->setCurrentHitPoints(std::clamp(hpVal, 1, std::max(1, creature->maxHitPoints())) + creature->temporaryHitPoints());
            }
        }
        const glm::vec3 finalPos = creature->position();
        out["ok"] = true;
        out["id"] = creature->id();
        out["hp"] = creature->currentHitPoints();
        out["x"] = finalPos.x;
        out["y"] = finalPos.y;
        out["z"] = finalPos.z;
        return "";
    }

    if (op == "revive") {
        if (args.size() < 5) {
            return "Usage: coopsandbox revive <who> <x> <y> <z> [hp_pct]";
        }
        auto *client = findClient(args[1]);
        if (!client) {
            return "no such player";
        }
        auto creature = client->guestId ? _game.getObjectById<Creature>(client->guestId) : nullptr;
        auto area = _game.module() ? _game.module()->area() : nullptr;
        if (!creature || !creature->isRuntimeLive() || !area) {
            return "that player's character is not here";
        }
        float x = 0.0f, y = 0.0f, z = 0.0f;
        int hpPct = 100;
        if (!parseFloat(args[2], x) || !parseFloat(args[3], y) || !parseFloat(args[4], z)) {
            return "coopsandbox revive: invalid coordinates";
        }
        if (args.size() >= 6 && !parseInt(args[5], hpPct)) {
            return "coopsandbox revive: invalid hp_pct";
        }
        hpPct = std::clamp(hpPct, 1, 100);
        if (creature->isDead()) {
            creature->setRaiseable(true);
            if (!creature->resurrect(hpPct)) {
                int targetHp = std::max(1, static_cast<int>((static_cast<int64_t>(creature->maxHitPoints()) * hpPct) / 100));
                creature->setCurrentHitPoints(targetHp);
            }
        } else {
            int targetHp = std::max(1, static_cast<int>((static_cast<int64_t>(creature->maxHitPoints()) * hpPct) / 100));
            creature->setCurrentHitPoints(std::max(creature->currentHitPoints(), targetHp + creature->temporaryHitPoints()));
        }
        creature->deactivateCombat(0.0f);
        creature->clearAllActions();
        creature->setPosition(glm::vec3(x, y, z));
        area->snapObjectToWalkmeshSafe(*creature, 0.75f, 14.0f);
        client->sheetSent.clear();
        client->guestSent.clear();
        hostSyncGuest(*client, true);
        hostSendSheets();
        hostNotice(*client, NoticeKind::Info, "Medbay evac: revived at sanctuary");
        out["ok"] = true;
        out["id"] = creature->id();
        out["hp"] = creature->currentHitPoints();
        out["dead"] = creature->isDead();
        return "";
    }

    if (op == "redirect") {
        if (args.size() < 3 || args[2].empty()) {
            return "Usage: coopsandbox redirect <who> <target_addr>";
        }
        auto *client = findClient(args[1]);
        if (!client) {
            return "no such player";
        }
        std::string guestName = client->name;
        uint64_t tok = client->rejoinToken;
        client->guestSent.clear();
        hostSyncGuest(*client, true);
        std::string vaultB64;
        if (auto grecord = _guests.find(guestName); grecord != _guests.end()) {
            auto raw = encode(grecord->second);
            vaultB64 = encodeBase64(std::string(raw.begin(), raw.end()));
        }
        hostNotice(*client, NoticeKind::Redirect, args[2]);
        hostDespawnGuest(*client);
        client->rejoinToken = 0;
        if (!_authoritativeVault) {
            if (tok) {
                hostRetireToken(tok);
            } else {
                hostRetireGuest(guestName, true);
            }
        } else if (tok) {
            _guestOwners[guestName] = tok;
            if (!_rejoinTokens.count(tok)) {
                _rejoinTokens[tok] = RejoinToken {guestName, true};
                _rejoinTokenOrder.push_back(tok);
            }
        }
        out["ok"] = true;
        out["guest"] = guestName;
        out["target"] = args[2];
        out["token"] = std::to_string(tok);
        if (!vaultB64.empty()) {
            out["vault_b64"] = std::move(vaultB64);
        }
        return "";
    }

    if (op == "set_faction") {
        if (args.size() < 3) {
            return "Usage: coopsandbox set_faction <obj_id> <faction>";
        }
        int oid = 0, fac = 5;
        if (!parseInt(args[1], oid) || oid <= 0 || !parseInt(args[2], fac)) {
            return "coopsandbox set_faction: invalid object id or faction";
        }
        auto c = _game.getObjectById<Creature>(static_cast<uint32_t>(oid));
        if (!c || !c->isRuntimeLive()) {
            return "object not found";
        }
        c->setFaction(static_cast<Faction>(fac));
        out["ok"] = true;
        out["id"] = oid;
        out["faction"] = fac;
        return "";
    }

    if (op == "kill") {
        if (args.size() < 2) {
            return "Usage: coopsandbox kill <obj_id>";
        }
        int oid = 0;
        if (!parseInt(args[1], oid) || oid <= 0) {
            return "coopsandbox kill: invalid object id";
        }
        auto c = _game.getObjectById<Creature>(static_cast<uint32_t>(oid));
        if (!c || !c->isRuntimeLive()) {
            return "object not found";
        }
        c->setMinOneHP(false);
        c->setImmortal(false);
        auto dmg = _game.newEffect<DamageEffect>(100000, DamageType::Universal, DamagePower::Normal);
        c->applyEffect(std::move(dmg), DurationType::Instant);
        out["ok"] = true;
        out["id"] = oid;
        out["dead"] = c->isDead();
        return "";
    }

    if (op == "perk") {
        if (args.size() < 4) {
            return "Usage: coopsandbox perk <who> <feats_csv|-> <spells_csv|-> [fp_bonus]";
        }
        auto *client = findClient(args[1]);
        if (!client) {
            return "no such player";
        }
        auto record = _guests.find(client->name);
        if (record == _guests.end()) {
            return "guest record not found";
        }
        auto creature = client->guestId ? _game.getObjectById<Creature>(client->guestId) : nullptr;
        auto &services = _game.services().game;

        boost::json::array addedFeats;
        if (!args[2].empty() && args[2] != "-") {
            std::vector<std::string> tokens;
            boost::split(tokens, args[2], boost::is_any_of(","));
            for (auto &tok : tokens) {
                boost::trim(tok);
                int fid = 0;
                if (tok.empty() || tok == "-") {
                    continue;
                }
                if (!parseInt(tok, fid) || fid <= 0 || fid >= 256 ||
                    !services.feats.get(static_cast<FeatType>(fid))) {
                    return "coopsandbox perk: invalid feat " + tok;
                }
                auto ftype = static_cast<FeatType>(fid);
                if (creature && creature->isRuntimeLive()) {
                    creature->attributes().addFeat(ftype);
                }
                auto &vec = record->second.feats;
                if (std::find(vec.begin(), vec.end(), static_cast<uint16_t>(fid)) == vec.end() && vec.size() < 128) {
                    vec.push_back(static_cast<uint16_t>(fid));
                    addedFeats.push_back(fid);
                }
            }
        }

        boost::json::array addedSpells;
        if (!args[3].empty() && args[3] != "-") {
            std::vector<std::string> tokens;
            boost::split(tokens, args[3], boost::is_any_of(","));
            for (auto &tok : tokens) {
                boost::trim(tok);
                int sid = 0;
                if (tok.empty() || tok == "-") {
                    continue;
                }
                if (!parseInt(tok, sid) || sid < 0 ||
                    !services.spells.get(static_cast<SpellType>(sid))) {
                    return "coopsandbox perk: invalid spell " + tok;
                }
                auto stype = static_cast<SpellType>(sid);
                if (creature && creature->isRuntimeLive()) {
                    creature->attributes().addSpell(stype);
                }
                auto &vec = record->second.spells;
                if (std::find(vec.begin(), vec.end(), static_cast<uint16_t>(sid)) == vec.end() && vec.size() < 128) {
                    vec.push_back(static_cast<uint16_t>(sid));
                    addedSpells.push_back(sid);
                }
            }
        }

        if (args.size() >= 5 && !args[4].empty() && args[4] != "-") {
            int fpBonus = 0;
            if (!parseInt(args[4], fpBonus)) {
                return "coopsandbox perk: invalid fp_bonus";
            }
            fpBonus = std::clamp(fpBonus, 0, 500);
            if (fpBonus > 0) {
                record->second.baseFp = static_cast<int16_t>(std::min<int>(32767, static_cast<int>(record->second.baseFp) + fpBonus));
                if (creature && creature->isRuntimeLive()) {
                    creature->addBaseForcePoints(fpBonus);
                    creature->setCurrentForcePoints(creature->maxForcePoints());
                }
            }
        }

        if (!addedFeats.empty() && creature && creature->isRuntimeLive()) {
            creature->recalculatePermanentVitality();
        }
        client->sheetSent.clear();
        client->guestSent.clear();
        hostSyncGuest(*client, true);
        hostSendSheets();
        out["ok"] = true;
        out["guest"] = client->name;
        out["feats"] = std::move(addedFeats);
        out["spells"] = std::move(addedSpells);
        out["fp"] = (creature && creature->isRuntimeLive()) ? creature->maxForcePoints() : static_cast<int>(record->second.baseFp);
        return "";
    }

    if (op == "abort_dialog") {
        if (_game.outsideDialogRunning()) {
            out["ok"] = true;
            out["aborted"] = false;
            out["reason"] = "outside_dialog";
            return "";
        }
        _game._globalFade.resetSession();
        _game._dialogFade.resetSession();
        if (_game._conversation && _game._conversation->isRunning()) {
            auto st = _game._conversation->inspectionState();
            std::string res = st.dialog ? st.dialog->resRef : "";
            _game._conversation->abort();
            out["ok"] = true;
            out["aborted"] = true;
            out["dialog"] = res;
            return "";
        }
        out["ok"] = true;
        out["aborted"] = false;
        return "";
    }

    if (op == "tune_npc") {
        if (args.size() < 5) {
            return "Usage: coopsandbox tune_npc <obj_id> <hp_or_xMult> <fp_pool> <ai_profile> [spells_csv|-] [feats_csv|-] [target_level|-] [dmg_mult|-] [ab_bonus|-] [ac_bonus|-] [legendary_resist|-]";
        }
        int objIdInt = 0;
        if (!parseInt(args[1], objIdInt) || objIdInt <= 0) {
            return "coopsandbox tune_npc: invalid object id";
        }
        auto creature = _game.getObjectById<Creature>(static_cast<uint32_t>(objIdInt));
        if (!creature || !creature->isRuntimeLive()) {
            return "no such creature";
        }
        std::string hpSpec = boost::trim_copy(args[2]);
        int desiredMaxHp = creature->maxHitPoints();
        bool healBlocked = false;
        if (!hpSpec.empty() && hpSpec != "-") {
            if (hpSpec.front() == '+') {
                int healDelta = 0;
                if (!parseInt(hpSpec.substr(1), healDelta) || healDelta <= 0) {
                    return "coopsandbox tune_npc: invalid heal delta";
                }
                if (creature->isHealBlocked()) {
                    _game.floatingText().addMessage(*creature, "HEAL BLOCKED");
                    healBlocked = true;
                } else {
                    healDelta = std::clamp(healDelta, 1, 50000);
                    int actualCap = std::max(1, creature->maxHitPoints()) + creature->temporaryHitPoints();
                    int curHp = std::max(0, creature->currentHitPoints());
                    creature->setCurrentHitPoints(std::min(actualCap, curHp + healDelta));
                }
            } else {
                bool isMult = false;
                std::string numStr = hpSpec;
                if (numStr.front() == 'x' || numStr.front() == 'X') {
                    isMult = true;
                    numStr.erase(numStr.begin());
                } else if (numStr.back() == 'x' || numStr.back() == 'X') {
                    isMult = true;
                    numStr.pop_back();
                }
                if (isMult) {
                    float mult = 1.0f;
                    if (!parseFloat(numStr, mult) || mult <= 0.0f) {
                        return "coopsandbox tune_npc: invalid hp multiplier";
                    }
                    desiredMaxHp = static_cast<int>(std::lround(static_cast<double>(std::max(1, creature->maxHitPoints())) * mult));
                } else {
                    int absHp = 0;
                    if (!parseInt(hpSpec, absHp) || absHp <= 0) {
                        return "coopsandbox tune_npc: invalid hp";
                    }
                    desiredMaxHp = absHp;
                }
                desiredMaxHp = std::clamp(desiredMaxHp, 50, 50000);
                int curMax = std::max(1, creature->maxHitPoints());
                int tempHp = creature->temporaryHitPoints();
                int curRealHp = std::max(0, creature->currentHitPoints() - tempHp);
                int safeBase = std::min(desiredMaxHp, 30000);
                creature->setMaxHitPoints(safeBase);
                int actualMax = creature->maxHitPoints();
                if (curRealHp >= curMax) {
                    creature->setCurrentHitPoints(actualMax + tempHp);
                } else if (curRealHp > 0) {
                    int scaledCur = std::max(1, static_cast<int>(std::lround(static_cast<double>(curRealHp) * actualMax / curMax)));
                    creature->setCurrentHitPoints(std::min(actualMax, scaledCur) + tempHp);
                }
            }
        }
        int fpPool = -1;
        if (!args[3].empty() && args[3] != "-") {
            if (!parseInt(args[3], fpPool) || fpPool < 0) {
                return "coopsandbox tune_npc: invalid fp_pool";
            }
            fpPool = std::clamp(fpPool, 0, 5000);
            if (fpPool > creature->maxForcePoints()) {
                int delta = fpPool - creature->maxForcePoints();
                creature->addBaseForcePoints(delta);
                if (creature->maxForcePoints() < fpPool) {
                    creature->addTemporaryForcePoints(fpPool - creature->maxForcePoints());
                }
            }
            creature->setCurrentForcePoints(std::max(fpPool, creature->maxForcePoints()));
        }
        std::string profLower = boost::to_lower_copy(boost::trim_copy(args[4]));
        auto profile = tactical::parseTacticalAIProfile(profLower);
        if (profile == tactical::TacticalAIProfile::Default &&
            profLower != "default" && profLower != "0" && !profLower.empty() && profLower != "-") {
            return "coopsandbox tune_npc: invalid ai_profile";
        }
        // '-' keeps the current profile, as it keeps every other field: a
        // boss heal or a Legendary Resistance refill must not reset its AI.
        if (profLower != "-") {
            creature->setTacticalAIProfile(profile);
        }

        auto &services = _game.services().game;
        boost::json::array spellsAdded;
        if (args.size() >= 6 && !args[5].empty() && args[5] != "-") {
            std::vector<std::string> tokens;
            boost::split(tokens, args[5], boost::is_any_of(","));
            for (auto &tok : tokens) {
                boost::trim(tok);
                if (tok.empty() || tok == "-") {
                    continue;
                }
                int sid = 0;
                if (!parseInt(tok, sid) || sid < 0 || !services.spells.get(static_cast<SpellType>(sid))) {
                    return "coopsandbox tune_npc: invalid spell " + tok;
                }
                auto stype = static_cast<SpellType>(sid);
                if (!creature->attributes().hasSpell(stype)) {
                    creature->attributes().addSpell(stype);
                    spellsAdded.push_back(sid);
                }
            }
        }
        boost::json::array featsAdded;
        if (args.size() >= 7 && !args[6].empty() && args[6] != "-") {
            std::vector<std::string> tokens;
            boost::split(tokens, args[6], boost::is_any_of(","));
            for (auto &tok : tokens) {
                boost::trim(tok);
                if (tok.empty() || tok == "-") {
                    continue;
                }
                int fid = 0;
                if (!parseInt(tok, fid) || fid <= 0 || fid >= 256 || !services.feats.get(static_cast<FeatType>(fid))) {
                    return "coopsandbox tune_npc: invalid feat " + tok;
                }
                auto ftype = static_cast<FeatType>(fid);
                if (!creature->attributes().hasFeat(ftype)) {
                    creature->attributes().addFeat(ftype);
                    featsAdded.push_back(fid);
                }
            }
        }
        if (args.size() >= 8 && !args[7].empty() && args[7] != "-") {
            int targetLevel = 0;
            if (!parseInt(args[7], targetLevel) || targetLevel < 1 || targetLevel > 50) {
                return "coopsandbox tune_npc: invalid target_level (1..50)";
            }
            auto &attrs = creature->attributes();
            int curLevel = std::max(0, attrs.getAggregateLevel());
            if (targetLevel > curLevel) {
                CreatureClass *primaryClazz = nullptr;
                if (!attrs.classLevels().empty()) {
                    primaryClazz = attrs.classLevels().front().first;
                }
                if (!primaryClazz) {
                    if (auto c = services.classes.get(ClassType::JediGuardian)) {
                        primaryClazz = c.get();
                    } else if (auto c = services.classes.get(ClassType::Soldier)) {
                        primaryClazz = c.get();
                    }
                    if (primaryClazz) {
                        attrs.addClassLevels(primaryClazz, targetLevel - curLevel);
                    }
                } else {
                    attrs.addClassLevels(primaryClazz, targetLevel - curLevel);
                }
            }
            int scaledAbility = std::min(38, 14 + static_cast<int>(std::lround((targetLevel - 1) * 0.45)));
            for (Ability ab : {Ability::Strength, Ability::Dexterity, Ability::Constitution, Ability::Wisdom, Ability::Charisma}) {
                if (attrs.getAbilityScore(ab) < scaledAbility) {
                    attrs.setAbilityScore(ab, scaledAbility);
                }
            }
            if (targetLevel > 20) {
                int saveBonus = (targetLevel - 20) / 5;
                if (saveBonus > 0) {
                    for (int sv = 0; sv < 3; ++sv) {
                        attrs.modifyBaseSavingThrow(sv, saveBonus);
                    }
                }
            }
            if (creature->faction() == Faction::Player &&
                services.spells.get(static_cast<SpellType>(tactical_abilities::kTacticalRoll))) {
                for (int sid : tactical_abilities::abilitiesDue(attrs, creature->goodEvil())) {
                    auto stype = static_cast<SpellType>(sid);
                    if (!attrs.hasSpell(stype)) {
                        attrs.addSpell(stype);
                        spellsAdded.push_back(sid);
                    }
                }
            }
        }
        creature->syncSuperiorityPool();
        if (args.size() >= 9 && !args[8].empty() && args[8] != "-") {
            float dmgMult = 1.0f;
            if (!parseFloat(args[8], dmgMult) || !std::isfinite(dmgMult) || dmgMult <= 0.0f) {
                return "coopsandbox tune_npc: invalid dmg_mult";
            }
            creature->setMmoDamageMultiplier(dmgMult);
        }
        // A raid boss's margins over a level-matched creature (EVENT-2, from
        // SW5e's CR margins): flat attack and defence bonuses, 0..20.
        if (args.size() >= 10 && !args[9].empty() && args[9] != "-") {
            int abBonus = 0;
            if (!parseInt(args[9], abBonus) || abBonus < 0 || abBonus > 20) {
                return "coopsandbox tune_npc: invalid ab_bonus (0..20)";
            }
            creature->setMmoAttackBonus(abBonus);
        }
        if (args.size() >= 11 && !args[10].empty() && args[10] != "-") {
            int acBonus = 0;
            if (!parseInt(args[10], acBonus) || acBonus < 0 || acBonus > 20) {
                return "coopsandbox tune_npc: invalid ac_bonus (0..20)";
            }
            creature->setMmoDefenseBonus(acBonus);
        }
        // RAID-3: Legendary Resistance charges for this attempt, 0..5. Sent
        // again at each attempt, which refills them.
        if (args.size() >= 12 && !args[11].empty() && args[11] != "-") {
            int resist = 0;
            if (!parseInt(args[11], resist) || resist < 0 || resist > 5) {
                return "coopsandbox tune_npc: invalid legendary_resist (0..5)";
            }
            creature->setLegendaryResistance(resist);
        }
        out["ok"] = true;
        out["legendaryResist"] = creature->legendaryResistanceLeft();
        out["id"] = creature->id();
        out["attackBonusTuned"] = creature->mmoAttackBonus();
        out["defenseBonusTuned"] = creature->mmoDefenseBonus();
        out["hp"] = creature->currentHitPoints();
        out["maxhp"] = creature->maxHitPoints();
        out["fp"] = creature->currentForce();
        out["maxfp"] = creature->maxForcePoints();
        out["level"] = creature->attributes().getAggregateLevel();
        out["defense"] = creature->getDefense();
        out["damageMultiplier"] = creature->mmoDamageMultiplier();
        out["ai_profile"] = tactical::tacticalAIProfileName(creature->tacticalAIProfile());
        out["spells_added"] = std::move(spellsAdded);
        out["feats_added"] = std::move(featsAdded);
        if (healBlocked) {
            out["healBlocked"] = true;
        }
        return "";
    }

    auto resolveCreatureArg = [&](const std::string &arg, std::shared_ptr<Creature> &creature, std::string &err, const std::string &opName) -> bool {
        if (auto *client = findClient(arg)) {
            creature = client->guestId ? _game.getObjectById<Creature>(client->guestId) : nullptr;
            if (!creature || !creature->isRuntimeLive()) {
                err = "no such creature";
                return false;
            }
            return true;
        }
        int objIdInt = 0;
        if (!parseInt(arg, objIdInt) || objIdInt <= 0) {
            err = "coopsandbox " + opName + ": invalid object id";
            return false;
        }
        creature = _game.getObjectById<Creature>(static_cast<uint32_t>(objIdInt));
        if (!creature || !creature->isRuntimeLive()) {
            err = "no such creature";
            return false;
        }
        return true;
    };

    // COMBAT-2: a timed advantage or disadvantage on a creature's attack or
    // save rolls. Does nothing unless called.
    if (op == "grant_edge") {
        if (args.size() < 5) {
            return "Usage: coopsandbox grant_edge <obj_id|player> <attack|save|skill> <adv|dis|none> <seconds>";
        }
        sw5e::RollKind kind;
        if (args[2] == "attack") {
            kind = sw5e::RollKind::Attack;
        } else if (args[2] == "save") {
            kind = sw5e::RollKind::Save;
        } else if (args[2] == "skill") {
            kind = sw5e::RollKind::Skill;
        } else {
            return "coopsandbox grant_edge: expected attack, save or skill";
        }
        float seconds = 0.0f;
        try {
            seconds = std::stof(args[4]);
        } catch (...) {
            return "coopsandbox grant_edge: invalid seconds";
        }
        if (!(seconds >= 0.0f) || seconds > 3600.0f) {
            return "coopsandbox grant_edge: seconds must be 0-3600";
        }
        std::shared_ptr<Creature> creature;
        std::string err;
        if (!resolveCreatureArg(args[1], creature, err, op) || creature->isDead()) {
            return err.empty() ? "no such creature" : err;
        }
        if (args[3] == "none") {
            creature->clearEdgeGrants();
        } else if (args[3] == "adv" || args[3] == "dis") {
            creature->grantEdge(kind, args[3] == "adv" ? sw5e::Edge::Advantage : sw5e::Edge::Disadvantage, seconds);
        } else {
            return "coopsandbox grant_edge: expected adv, dis or none";
        }
        auto edge = creature->edgeFor(kind);
        out["ok"] = true;
        out["id"] = creature->id();
        out["edge"] = edge == sw5e::Edge::Advantage ? "adv" : edge == sw5e::Edge::Disadvantage ? "dis" : "none";
        out["grants"] = static_cast<int>(creature->edgeGrants().size());
        return "";
    }

    // COMBAT-2: a creature's reaction, its pools and its rests. Each does nothing unless called.
    if (op == "reaction" || op == "charge_pool" || op == "rest") {
        if (args.size() < 2) {
            return "Usage: coopsandbox reaction <obj_id|player> [use [chain]] | charge_pool <obj_id|player> "
                   "[set <pool> <max> <short|long> [refill] | spend <pool> [n] | clear <pool>] | rest <obj_id|player> [short|long]";
        }
        std::shared_ptr<Creature> creature;
        std::string err;
        if (!resolveCreatureArg(args[1], creature, err, op)) {
            return err;
        }
        auto restState = [&]() {
            boost::json::array pools;
            for (const auto &pool : creature->chargePools()) {
                boost::json::object entry;
                entry["id"] = pool.id;
                entry["max"] = pool.max;
                entry["current"] = pool.current;
                entry["refill"] = sw5e::restKindName(pool.refill);
                entry["amount"] = pool.refillAmount;
                pools.push_back(std::move(entry));
            }
            out["pools"] = std::move(pools);
            out["short_rest_seconds"] = creature->shortRestProgress();
            out["short_rests"] = creature->restCount(sw5e::RestKind::Short);
            out["long_rests"] = creature->restCount(sw5e::RestKind::Long);
            out["in_combat"] = creature->isInCombat();
        };
        out["id"] = creature->id();
        if (op == "reaction") {
            if (args.size() >= 3 && args[2] != "use") {
                return "coopsandbox reaction: expected use";
            }
            if (args.size() >= 3) {
                bool chain = args.size() >= 4 && args[3] == "chain";
                out["used"] = creature->tryConsumeReaction(nullptr, chain);
            }
            out["ok"] = true;
            out["ready"] = creature->reactionReady();
            out["cooldown"] = creature->reactionCooldown();
            return "";
        }
        if (op == "rest") {
            sw5e::RestKind restKind = sw5e::RestKind::Long;
            if (args.size() >= 3) {
                if (args.size() > 3 || !sw5e::parseRestKind(args[2], restKind)) {
                    return "Usage: coopsandbox rest <obj_id|player> [short|long]";
                }
            }
            // The game's own rest (finishRest, the long-rest signal); refused as RestAction refuses it.
            if (creature->isDead()) {
                return "coopsandbox rest: the creature is dead";
            }
            if (creature->isInCombat() || creature->hostileWithin(sw5e::kRestHostileRangeMeters)) {
                out["ok"] = true;
                out["rested"] = false;
                restState();
                return "";
            }
            if (restKind == sw5e::RestKind::Short) {
                creature->onRested(sw5e::RestKind::Short);
            } else {
                creature->finishRest();
            }
            out["ok"] = true;
            out["rested"] = true;
            restState();
            return "";
        }
        if (args.size() >= 3) {
            constexpr int kMaxPoolVal = static_cast<int>(net::kMaxGuestChargePoolValue);
            const std::string &verb = args[2];
            if (verb == "set") {
                int max = 0;
                int amount = 0;
                sw5e::RestKind refill;
                if (args.size() < 6 || args[3].empty() || args[3].size() > 32 || !parseInt(args[4], max) ||
                    max < 1 || max > kMaxPoolVal || !sw5e::parseRestKind(args[5], refill) ||
                    (args.size() >= 7 && (!parseInt(args[6], amount) || amount < 0 || amount > kMaxPoolVal))) {
                    return "Usage: coopsandbox charge_pool <obj_id> set <pool> <max 1-200> <short|long> [refill 0-200]";
                }
                creature->setChargePool(args[3], max, refill, amount);
            } else if (verb == "spend") {
                int count = 1;
                if (args.size() < 4 || (args.size() >= 5 && (!parseInt(args[4], count) || count < 1 || count > kMaxPoolVal))) {
                    return "Usage: coopsandbox charge_pool <obj_id> spend <pool> [n 1-200]";
                }
                if (!creature->chargePool(args[3])) {
                    return "coopsandbox charge_pool: no pool '" + args[3] + "'";
                }
                out["spent"] = creature->spendCharge(args[3], count);
            } else if (verb == "clear") {
                if (args.size() < 4) {
                    return "Usage: coopsandbox charge_pool <obj_id> clear <pool>";
                }
                out["cleared"] = creature->removeChargePool(args[3]);
            } else {
                return "coopsandbox charge_pool: expected set, spend or clear";
            }
        }
        out["ok"] = true;
        restState();
        return "";
    }

    // COMBAT-3: maneuver state inspection and verification harness.
    if (op == "maneuver") {
        if (args.size() < 2) {
            return "Usage: coopsandbox maneuver <obj_id|player> [status | sync | grant <feat_300_309> | cast <spell> [target_obj]]";
        }
        std::shared_ptr<Creature> creature;
        std::string err;
        if (!resolveCreatureArg(args[1], creature, err, op)) {
            return err;
        }
        auto writeStatus = [&]() {
            int martial = creature->superiorityMartialLevel();
            const auto *sup = creature->chargePool(sw5e::kSuperiorityPoolId);
            out["id"] = creature->id();
            out["martial_level"] = martial;
            out["die_sides"] = sw5e::superiorityDieSides(martial);
            out["dice_current"] = sup ? sup->current : 0;
            out["dice_max"] = sup ? sup->max : 0;
            out["maneuvers_known_limit"] = sw5e::maneuversKnownLimit(martial);
            out["maneuvers_owned"] = tactical_abilities::ownedManeuverCount(creature->attributes());
            out["armed"] = creature->armedManeuver();
            out["ready_reaction"] = creature->readyReactionManeuver();
            out["reaction_ready"] = creature->reactionReady();
            out["reaction_cooldown"] = creature->reactionCooldown();
            out["commander_forfeit"] = creature->attackRoundForfeitPending();
            out["distracted"] = creature->isCurrentlyDistracted();
        };
        std::string verb = args.size() >= 3 ? args[2] : "status";
        auto syncOwnerSheet = [&]() {
            HostClient *owner = findClient(args[1]);
            if (!owner) {
                for (auto &[connection, client] : _clients) {
                    if (client.welcomed &&
                        (client.guestId == creature->id() || hostControlledId(client) == creature->id())) {
                        owner = &client;
                        break;
                    }
                }
            }
            if (owner) {
                owner->sheetSent.clear();
                hostSendSheets();
            }
        };
        if (verb == "status") {
            out["ok"] = true;
            writeStatus();
            return "";
        }
        if (verb == "sync") {
            creature->syncSuperiorityPool();
            syncOwnerSheet();
            out["ok"] = true;
            writeStatus();
            return "";
        }
        if (verb == "grant") {
            int fid = -1;
            if (args.size() < 4 || !parseInt(args[3], fid)) {
                return "Usage: coopsandbox maneuver <obj_id|player> grant <feat_300_309>";
            }
            auto feat = static_cast<FeatType>(fid);
            if (!tactical_abilities::isManeuverFeat(feat)) {
                return "coopsandbox maneuver grant: feat must be 300..309";
            }
            creature->attributes().addFeat(feat);
            int sid = tactical_abilities::maneuverSpellForFeat(feat);
            if (sid > 0) {
                creature->attributes().addSpell(static_cast<SpellType>(sid));
            }
            creature->syncSuperiorityPool();
            syncOwnerSheet();
            out["ok"] = true;
            out["feat"] = fid;
            out["spell"] = sid;
            writeStatus();
            return "";
        }
        if (verb == "cast") {
            if (args.size() < 4) {
                return "Usage: coopsandbox maneuver <obj_id|player> cast <spell> [target_obj]";
            }
            int sid = 0;
            if (!parseInt(args[3], sid) || sid <= 0) {
                sid = tactical_abilities::abilityFromName(args[3]);
            }
            if (!tactical_abilities::isManeuverSpell(sid)) {
                return "coopsandbox maneuver cast: unknown maneuver '" + args[3] + "'";
            }
            auto spell = _game.services().game.spells.get(static_cast<SpellType>(sid));
            if (!spell) {
                return "coopsandbox maneuver cast: maneuver spell not loaded";
            }
            std::shared_ptr<Object> tgt;
            if (args.size() >= 5 && !args[4].empty() && args[4] != "-") {
                std::shared_ptr<Creature> tgtCreature;
                if (!resolveCreatureArg(args[4], tgtCreature, err, op)) {
                    return err;
                }
                tgt = tgtCreature;
            }
            auto res = tactical_abilities::executeCustomAbility(_game, *creature, tgt, *spell, false);
            out["ok"] = res.ok;
            out["reason"] = res.reason;
            out["spell"] = sid;
            writeStatus();
            return "";
        }
        return "coopsandbox maneuver: expected status, sync, grant, or cast";
    }

    // COMBAT-5: luck/leadership state inspection, granting, casting, and deterministic d20 injection.
    if (op == "combat5") {
        if (args.size() < 2) {
            return "Usage: coopsandbox combat5 <obj_id|player> [status | sync | grant <feat_310_315> | cast <spell> [target_obj] | force_d20 <0..20>]";
        }
        std::shared_ptr<Creature> creature;
        std::string err;
        if (!resolveCreatureArg(args[1], creature, err, op)) {
            return err;
        }
        auto poolCur = [&](const char *id) {
            const auto *p = creature->chargePool(id);
            return p ? p->current : 0;
        };
        auto poolMax = [&](const char *id) {
            const auto *p = creature->chargePool(id);
            return p ? p->max : 0;
        };
        auto writeStatus = [&]() {
            out["id"] = creature->id();
            out["luck_current"] = poolCur(sw5e::kLuckPoolId);
            out["luck_max"] = poolMax(sw5e::kLuckPoolId);
            out["luck_lockout"] = creature->luckLockoutRemaining();
            out["galvanizing_current"] = poolCur(sw5e::kGalvanizingPoolId);
            out["snappy_current"] = poolCur(sw5e::kSnappyInterjectionPoolId);
            out["temp_hp"] = creature->temporaryHitPoints();
            out["hp"] = creature->currentHitPoints();
            out["max_hp"] = creature->maxHitPoints();
            out["inspired_since_rest"] = creature->inspiringLeaderReceivedSinceRest();
            out["bonus_attack_ready"] = creature->critKillBonusAttackReady();
            out["reaction_ready"] = creature->reactionReady();
            out["reaction_cooldown"] = creature->reactionCooldown();
            out["forced_d20"] = creature->forcedNextD20();
        };
        auto syncOwnerSheet = [&]() {
            HostClient *owner = findClient(args[1]);
            if (!owner) {
                for (auto &[connection, client] : _clients) {
                    if (client.welcomed &&
                        (client.guestId == creature->id() || hostControlledId(client) == creature->id())) {
                        owner = &client;
                        break;
                    }
                }
            }
            if (owner) {
                owner->sheetSent.clear();
                hostSendSheets();
            }
        };
        std::string verb = args.size() >= 3 ? args[2] : "status";
        if (verb == "status") {
            out["ok"] = true;
            writeStatus();
            return "";
        }
        if (verb == "sync") {
            creature->syncCombat5Pools();
            syncOwnerSheet();
            out["ok"] = true;
            writeStatus();
            return "";
        }
        if (verb == "grant") {
            int fid = -1;
            if (args.size() < 4 || !parseInt(args[3], fid)) {
                return "Usage: coopsandbox combat5 <obj_id|player> grant <feat_310_315>";
            }
            auto feat = static_cast<FeatType>(fid);
            if (!tactical_abilities::isCombat5Feat(feat)) {
                return "coopsandbox combat5 grant: feat must be 310..315";
            }
            creature->attributes().addFeat(feat);
            if (fid == tactical_abilities::kFeatInspiringLeader) {
                creature->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kInspiringLeader));
            } else if (fid == tactical_abilities::kFeatGalvanizingPresence) {
                creature->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kGalvanizingPresence));
            }
            creature->syncCombat5Pools();
            syncOwnerSheet();
            out["ok"] = true;
            out["feat"] = fid;
            writeStatus();
            return "";
        }
        if (verb == "force_d20") {
            int val = -1;
            if (args.size() < 4 || !parseInt(args[3], val) || val < 0 || val > 20) {
                return "Usage: coopsandbox combat5 <obj_id|player> force_d20 <0..20>";
            }
            creature->setForcedNextD20(val);
            out["ok"] = true;
            writeStatus();
            return "";
        }
        if (verb == "cast") {
            if (args.size() < 4) {
                return "Usage: coopsandbox combat5 <obj_id|player> cast <spell> [target_obj]";
            }
            int sid = 0;
            if (!parseInt(args[3], sid) || sid <= 0) {
                sid = tactical_abilities::abilityFromName(args[3]);
            }
            if (sid != tactical_abilities::kInspiringLeader && sid != tactical_abilities::kGalvanizingPresence) {
                return "coopsandbox combat5 cast: unknown COMBAT-5 spell '" + args[3] + "'";
            }
            auto spell = _game.services().game.spells.get(static_cast<SpellType>(sid));
            if (!spell) {
                return "coopsandbox combat5 cast: spell not loaded";
            }
            std::shared_ptr<Object> tgt;
            if (args.size() >= 5 && !args[4].empty() && args[4] != "-") {
                std::shared_ptr<Creature> tgtCreature;
                if (!resolveCreatureArg(args[4], tgtCreature, err, op)) {
                    return err;
                }
                tgt = tgtCreature;
            }
            auto res = tactical_abilities::executeCustomAbility(_game, *creature, tgt, *spell, false);
            out["ok"] = res.ok;
            out["reason"] = res.reason;
            out["spell"] = sid;
            writeStatus();
            return "";
        }
        return "coopsandbox combat5: expected status, sync, grant, force_d20, or cast";
    }

    // COMBAT-4: Fighting Styles & Masteries inspection, granting, and casting.
    if (op == "combat4") {
        if (args.size() < 2) {
            return "Usage: coopsandbox combat4 <obj_id|player> [status [target_obj] | grant <feat_316_325> | cast <spell> [target_obj]]";
        }
        std::shared_ptr<Creature> creature;
        std::string err;
        if (!resolveCreatureArg(args[1], creature, err, op)) {
            return err;
        }
        auto armorWeightName = [](sw5e::ArmorWeight w) -> const char * {
            switch (w) {
            case sw5e::ArmorWeight::Light:
                return "light";
            case sw5e::ArmorWeight::Medium:
                return "medium";
            case sw5e::ArmorWeight::Heavy:
                return "heavy";
            default:
                return "none";
            }
        };
        auto mainWeapon = creature->getEquippedItem(InventorySlots::rightWeapon);
        auto writeStatus = [&](const Object *tgtObj) {
            const bool defActive = creature->isStyleMarkActive(sw5e::StyleMarkKind::Defense, tgtObj);
            const bool eqActive = creature->isStyleMarkActive(sw5e::StyleMarkKind::Equilibrium, tgtObj);
            out["id"] = creature->id();
            out["armor_weight"] = armorWeightName(creature->equippedArmorWeight());
            out["single_weapon_wield"] = creature->isSingleWeaponWield();
            out["two_handed_melee"] = creature->isTwoHandedMeleeWeapon(mainWeapon.get());
            out["style_mark_active"] = defActive || eqActive;
            out["defense_mark_active"] = defActive;
            out["equilibrium_mark_active"] = eqActive;
            out["defense_mark_reduction"] = creature->defenseStyleMarkReduction(tgtObj);
            out["equilibrium_mark_bonus"] = creature->equilibriumMarkBonus(tgtObj);
            out["duelist_feint_active"] = creature->duelistFeintActiveFor(tgtObj);
            out["duelist_reroll_ready"] = creature->duelistRerollReady();
            out["gwm_repeat_ready"] = creature->gwmRepeatReady();
            out["bonus_attack_ready"] = creature->critKillBonusAttackReady();
            out["reaction_ready"] = creature->reactionReady();
            out["hp"] = creature->currentHitPoints();
            out["max_hp"] = creature->maxHitPoints();
        };
        auto syncOwnerSheet = [&]() {
            HostClient *owner = findClient(args[1]);
            if (!owner) {
                for (auto &[connection, client] : _clients) {
                    if (client.welcomed &&
                        (client.guestId == creature->id() || hostControlledId(client) == creature->id())) {
                        owner = &client;
                        break;
                    }
                }
            }
            if (owner) {
                owner->sheetSent.clear();
                hostSendSheets();
            }
        };
        std::string verb = args.size() >= 3 ? args[2] : "status";
        if (verb == "status") {
            std::shared_ptr<Object> tgtHolder;
            const Object *tgtPtr = nullptr;
            if (args.size() >= 4 && !args[3].empty() && args[3] != "-") {
                std::shared_ptr<Creature> tgtCreature;
                if (!resolveCreatureArg(args[3], tgtCreature, err, op)) {
                    return err;
                }
                tgtHolder = tgtCreature;
                tgtPtr = tgtHolder.get();
            } else if (auto currentTgt = creature->getAttackTarget()) {
                tgtHolder = currentTgt;
                tgtPtr = tgtHolder.get();
            }
            out["ok"] = true;
            writeStatus(tgtPtr);
            return "";
        }
        if (verb == "grant") {
            int fid = -1;
            if (args.size() < 4 || !parseInt(args[3], fid)) {
                return "Usage: coopsandbox combat4 <obj_id|player> grant <feat_316_325>";
            }
            auto feat = static_cast<FeatType>(fid);
            if (!tactical_abilities::isCombat4Feat(feat)) {
                return "coopsandbox combat4 grant: feat must be 316..325";
            }
            creature->attributes().addFeat(feat);
            if (fid == tactical_abilities::kFeatStyleDuelist) {
                creature->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kDuelistFeint));
            } else if (fid == tactical_abilities::kFeatStyleDefense) {
                creature->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kDefenseMark));
            } else if (fid == tactical_abilities::kFeatStyleEquilibrium) {
                creature->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kEquilibriumMark));
            }
            syncOwnerSheet();
            out["ok"] = true;
            out["feat"] = fid;
            writeStatus(creature->getAttackTarget().get());
            return "";
        }
        if (verb == "cast") {
            if (args.size() < 4) {
                return "Usage: coopsandbox combat4 <obj_id|player> cast <spell> [target_obj]";
            }
            int sid = 0;
            if (!parseInt(args[3], sid) || sid <= 0) {
                sid = tactical_abilities::abilityFromName(args[3]);
            }
            if (sid != tactical_abilities::kDuelistFeint &&
                sid != tactical_abilities::kDefenseMark &&
                sid != tactical_abilities::kEquilibriumMark) {
                return "coopsandbox combat4 cast: unknown COMBAT-4 spell '" + args[3] + "'";
            }
            auto spell = _game.services().game.spells.get(static_cast<SpellType>(sid));
            if (!spell) {
                return "coopsandbox combat4 cast: spell not loaded";
            }
            std::shared_ptr<Object> tgt;
            if (args.size() >= 5 && !args[4].empty() && args[4] != "-") {
                std::shared_ptr<Creature> tgtCreature;
                if (!resolveCreatureArg(args[4], tgtCreature, err, op)) {
                    return err;
                }
                tgt = tgtCreature;
            }
            auto res = tactical_abilities::executeCustomAbility(_game, *creature, tgt, *spell, false);
            out["ok"] = res.ok;
            out["reason"] = res.reason;
            out["spell"] = sid;
            writeStatus(tgt.get());
            return "";
        }
        return "coopsandbox combat4: expected status, grant, or cast";
    }

    // FORCE-2: SW5e Co-op Force Powers inspection, granting, and casting.
    if (op == "force2") {
        if (args.size() < 2) {
            return "Usage: coopsandbox force2 <obj_id|player> [status [target_obj] | grant <spell_327_331> | cast <spell> [target_obj]]";
        }
        std::shared_ptr<Creature> creature;
        std::string err;
        if (!resolveCreatureArg(args[1], creature, err, op)) {
            return err;
        }
        auto writeStatus = [&](const Object *tgtObj) {
            const auto &sp = creature->shatterpointState();
            out["id"] = creature->id();
            out["hp"] = creature->currentHitPoints();
            out["max_hp"] = creature->maxHitPoints();
            out["fp"] = creature->currentForce();
            out["max_fp"] = creature->maxForcePoints();
            out["concentrating"] = creature->isConcentrating();
            out["concentration_spell"] = creature->concentrationSpellId();
            out["beacon_active"] = creature->hasBeaconOfHope();
            out["shatterpoint_kind"] = static_cast<int>(sp.kind);
            out["shatterpoint_target"] = sp.targetId;
            out["shatterpoint_attacks"] = sp.remainingAttacks;
            out["shatterpoint_seconds"] = sp.seconds;
            out["shatterpoint_adv"] = tgtObj ? creature->hasShatterpointAdvantageOn(tgtObj) : false;
            out["reaction_ready"] = creature->reactionReady();
            out["x"] = creature->position().x;
            out["y"] = creature->position().y;
            out["z"] = creature->position().z;
        };
        auto syncOwnerSheet = [&]() {
            HostClient *owner = findClient(args[1]);
            if (!owner) {
                for (auto &[connection, client] : _clients) {
                    if (client.welcomed &&
                        (client.guestId == creature->id() || hostControlledId(client) == creature->id())) {
                        owner = &client;
                        break;
                    }
                }
            }
            if (owner) {
                owner->sheetSent.clear();
                hostSendSheets();
                hostSyncGuest(*owner, true);
            }
        };
        std::string verb = args.size() >= 3 ? args[2] : "status";
        if (verb == "status") {
            std::shared_ptr<Object> tgtHolder;
            const Object *tgtPtr = nullptr;
            if (args.size() >= 4 && !args[3].empty() && args[3] != "-") {
                std::shared_ptr<Creature> tgtCreature;
                if (!resolveCreatureArg(args[3], tgtCreature, err, op)) {
                    return err;
                }
                tgtHolder = tgtCreature;
                tgtPtr = tgtHolder.get();
            } else if (auto currentTgt = creature->getAttackTarget()) {
                tgtHolder = currentTgt;
                tgtPtr = tgtHolder.get();
            }
            out["ok"] = true;
            writeStatus(tgtPtr);
            return "";
        }
        if (verb == "grant") {
            int sid = 0;
            if (args.size() < 4) {
                return "Usage: coopsandbox force2 <obj_id|player> grant <spell_327_331>";
            }
            if (!parseInt(args[3], sid) || sid <= 0) {
                sid = tactical_abilities::abilityFromName(args[3]);
            }
            if (!tactical_abilities::isForce2Spell(sid)) {
                return "coopsandbox force2 grant: spell must be 327..331";
            }
            creature->attributes().addSpell(static_cast<SpellType>(sid));
            syncOwnerSheet();
            out["ok"] = true;
            out["spell"] = sid;
            writeStatus(creature->getAttackTarget().get());
            return "";
        }
        if (verb == "cast") {
            if (args.size() < 4) {
                return "Usage: coopsandbox force2 <obj_id|player> cast <spell> [target_obj]";
            }
            int sid = 0;
            if (!parseInt(args[3], sid) || sid <= 0) {
                sid = tactical_abilities::abilityFromName(args[3]);
            }
            if (!tactical_abilities::isForce2Spell(sid)) {
                return "coopsandbox force2 cast: spell must be 327..331";
            }
            auto spell = _game.services().game.spells.get(static_cast<SpellType>(sid));
            if (!spell) {
                return "coopsandbox force2 cast: spell not loaded";
            }
            std::shared_ptr<Object> tgt;
            if (args.size() >= 5 && !args[4].empty() && args[4] != "-") {
                std::shared_ptr<Creature> tgtCreature;
                if (!resolveCreatureArg(args[4], tgtCreature, err, op)) {
                    return err;
                }
                tgt = tgtCreature;
            }
            auto res = tactical_abilities::executeCustomAbility(_game, *creature, tgt, *spell, false);
            out["ok"] = res.ok;
            out["reason"] = res.reason;
            out["spell"] = sid;
            writeStatus(tgt.get());
            return "";
        }
        return "coopsandbox force2: expected status, grant, or cast";
    }

    // FORCE-3: SW5e Guardian Auras inspection, granting, guard targeting, and pulse.
    if (op == "force3") {
        if (args.size() < 2) {
            return "Usage: coopsandbox force3 <obj_id|player> [status | grant <aura|326_332> | guard [target_obj] | tick]";
        }
        std::shared_ptr<Creature> creature;
        std::string err;
        if (!resolveCreatureArg(args[1], creature, err, op)) {
            return err;
        }
        auto auraFeatFromArg = [](const std::string &token) -> int {
            int fid = 0;
            try {
                size_t used = 0;
                int parsed = std::stoi(token, &used);
                if (used == token.size() &&
                    parsed >= tactical_abilities::kFirstGuardianAuraFeat &&
                    parsed <= tactical_abilities::kLastGuardianAuraFeat) {
                    return parsed;
                }
            } catch (...) {
            }
            std::string key = boost::to_lower_copy(token);
            if (key == "conquest" || key == "aura_of_conquest" || key == "sw_aura_conquest") {
                fid = tactical_abilities::kFeatAuraConquest;
            } else if (key == "conviction" || key == "aura_of_conviction" || key == "sw_aura_conviction") {
                fid = tactical_abilities::kFeatAuraConviction;
            } else if (key == "hatred" || key == "aura_of_hatred" || key == "sw_aura_hatred") {
                fid = tactical_abilities::kFeatAuraHatred;
            } else if (key == "presence" || key == "aura_of_presence" || key == "sw_aura_presence") {
                fid = tactical_abilities::kFeatAuraPresence;
            } else if (key == "protection" || key == "aura_of_protection" || key == "sw_aura_protection") {
                fid = tactical_abilities::kFeatAuraProtection;
            } else if (key == "vigor" || key == "aura_of_vigor" || key == "sw_aura_vigor") {
                fid = tactical_abilities::kFeatAuraVigor;
            } else if (key == "warding" || key == "aura_of_warding" || key == "sw_aura_warding") {
                fid = tactical_abilities::kFeatAuraWarding;
            }
            return fid;
        };
        auto writeStatus = [&]() {
            const int gLevel = tactical_abilities::guardianLineLevel(creature->attributes());
            boost::json::array auras;
            for (int f = tactical_abilities::kFirstGuardianAuraFeat;
                 f <= tactical_abilities::kLastGuardianAuraFeat;
                 ++f) {
                if (creature->hasEffectiveFeat(static_cast<FeatType>(f))) {
                    auras.push_back(f);
                }
            }
            out["id"] = creature->id();
            out["guardian_level"] = gLevel;
            out["auras_limit"] = sw5e::guardianAurasKnownLimit(gLevel);
            out["aura_radius"] = sw5e::guardianAuraRadiusMeters(gLevel);
            out["auras"] = std::move(auras);
            out["active_aura"] = creature->hasActiveGuardianAura();
            out["guard_target"] = creature->guardianGuardTargetId();
            out["conviction"] = creature->hasAuraOfConviction();
            out["hatred_bonus"] = creature->auraHatredBonus();
            out["presence_bonus"] = creature->auraPresenceBonus();
            out["warding"] = creature->hasAuraOfWarding();
            out["temp_hp"] = creature->temporaryHitPoints();
            out["hp"] = creature->currentHitPoints();
            out["max_hp"] = creature->maxHitPoints();
            out["reaction_ready"] = creature->reactionReady();
            out["x"] = creature->position().x;
            out["y"] = creature->position().y;
            out["z"] = creature->position().z;
        };
        auto syncForce3OwnerSheet = [&]() {
            HostClient *owner = findClient(args[1]);
            if (!owner) {
                for (auto &[connection, client] : _clients) {
                    if (client.welcomed &&
                        (client.guestId == creature->id() || hostControlledId(client) == creature->id())) {
                        owner = &client;
                        break;
                    }
                }
            }
            if (owner) {
                owner->sheetSent.clear();
                hostSendSheets();
                hostSyncGuest(*owner, true);
            }
        };
        std::string verb = args.size() >= 3 ? args[2] : "status";
        if (verb == "status") {
            out["ok"] = true;
            writeStatus();
            return "";
        }
        if (verb == "grant") {
            if (args.size() < 4) {
                return "Usage: coopsandbox force3 <obj_id|player> grant <aura|326_332>";
            }
            int fid = auraFeatFromArg(args[3]);
            if (fid < tactical_abilities::kFirstGuardianAuraFeat ||
                fid > tactical_abilities::kLastGuardianAuraFeat) {
                return "coopsandbox force3 grant: aura must be 326..332 or aura name";
            }
            creature->attributes().addFeat(static_cast<FeatType>(fid));
            if (fid == tactical_abilities::kFeatAuraProtection) {
                creature->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kGuardianGuard));
            }
            syncForce3OwnerSheet();
            if (creature->hasActiveGuardianAura()) {
                creature->forceGuardianAuraPulse();
            }
            out["ok"] = true;
            out["feat"] = fid;
            writeStatus();
            return "";
        }
        if (verb == "guard") {
            if (args.size() >= 4 && (args[3] == "clear" || args[3] == "0")) {
                creature->setGuardianGuardTarget(0);
                out["ok"] = true;
                out["reason"] = "cleared";
                writeStatus();
                return "";
            }
            auto spell = _game.services().game.spells.get(
                static_cast<SpellType>(tactical_abilities::kGuardianGuard));
            if (!spell) {
                return "coopsandbox force3 guard: SW_GUARDIAN_GUARD not loaded";
            }
            std::shared_ptr<Object> tgt;
            if (args.size() >= 4 && !args[3].empty() && args[3] != "-") {
                std::shared_ptr<Creature> tgtCreature;
                if (!resolveCreatureArg(args[3], tgtCreature, err, op)) {
                    return err;
                }
                tgt = tgtCreature;
            }
            auto res = tactical_abilities::executeCustomAbility(_game, *creature, tgt, *spell, false);
            out["ok"] = res.ok;
            out["reason"] = res.reason;
            out["spell"] = tactical_abilities::kGuardianGuard;
            writeStatus();
            return "";
        }
        if (verb == "tick") {
            creature->forceGuardianAuraPulse();
            out["ok"] = true;
            writeStatus();
            return "";
        }
        return "coopsandbox force3: expected status, grant, guard, or tick";
    }

    if (op == "force4") {
        if (args.size() < 2) {
            return "Usage: coopsandbox force4 <obj_id|player> [status | grant <opt|333_340> | toggle <opt|333_340> | clear]";
        }
        std::shared_ptr<Creature> creature;
        std::string err;
        if (!resolveCreatureArg(args[1], creature, err, op)) {
            return err;
        }
        auto writeStatus = [&]() {
            const int cLevel = empower::consularLineLevel(creature->attributes());
            boost::json::array known;
            for (int f = empower::kFirstEmpowerFeat; f <= empower::kLastEmpowerFeat; ++f) {
                if (creature->attributes().hasFeat(static_cast<FeatType>(f))) {
                    known.push_back(f);
                }
            }
            boost::json::array armed;
            for (const auto &nm : empower::maskNames(creature->armedEmpowerMask())) {
                armed.push_back(boost::json::string(nm));
            }
            out["id"] = creature->id();
            out["consular_level"] = cLevel;
            out["options_limit"] = sw5e::forceEmpowerOptionsKnownLimit(cLevel);
            out["known"] = std::move(known);
            out["armed_mask"] = static_cast<unsigned>(creature->armedEmpowerMask());
            out["armed"] = std::move(armed);
            out["fp"] = creature->currentForce();
            out["max_fp"] = creature->maxForcePoints();
            out["reaction_ready"] = creature->reactionReady();
            out["concentrating"] = creature->isConcentrating();
            out["conc_spell"] = creature->concentrationSpellId();
            out["x"] = creature->position().x;
            out["y"] = creature->position().y;
            out["z"] = creature->position().z;
        };
        auto syncForce4OwnerSheet = [&]() {
            HostClient *owner = findClient(args[1]);
            if (!owner) {
                for (auto &[connection, client] : _clients) {
                    if (client.welcomed &&
                        (client.guestId == creature->id() || hostControlledId(client) == creature->id())) {
                        owner = &client;
                        break;
                    }
                }
            }
            if (owner) {
                owner->sheetSent.clear();
                hostSendSheets();
                hostSyncGuest(*owner, true);
            }
        };
        std::string verb = args.size() >= 3 ? args[2] : "status";
        if (verb == "status") {
            out["ok"] = true;
            writeStatus();
            return "";
        }
        if (verb == "grant") {
            if (args.size() < 4) {
                return "Usage: coopsandbox force4 <obj_id|player> grant <opt|333_340>";
            }
            auto opt = empower::optionFromName(args[3]);
            if (!opt) {
                return "coopsandbox force4 grant: option must be 333..340 or option name";
            }
            creature->attributes().addFeat(empower::featForOption(*opt));
            creature->attributes().addSpell(static_cast<SpellType>(empower::spellForOption(*opt)));
            syncForce4OwnerSheet();
            out["ok"] = true;
            out["feat"] = static_cast<int>(empower::featForOption(*opt));
            out["spell"] = empower::spellForOption(*opt);
            out["option"] = empower::optionName(*opt);
            writeStatus();
            return "";
        }
        if (verb == "toggle") {
            if (args.size() < 4) {
                return "Usage: coopsandbox force4 <obj_id|player> toggle <opt|333_340>";
            }
            auto opt = empower::optionFromName(args[3]);
            if (!opt) {
                return "coopsandbox force4 toggle: option must be 333..340 or option name";
            }
            const bool toggled = creature->toggleEmpowerOption(*opt);
            out["ok"] = toggled;
            out["option"] = empower::optionName(*opt);
            writeStatus();
            if (!toggled) {
                out["reason"] = (creature->isDead() || creature->isDebilitated())
                                    ? "creature_incapacitated"
                                    : "option_not_owned";
            }
            return "";
        }
        if (verb == "clear") {
            creature->resetForce4State();
            out["ok"] = true;
            writeStatus();
            return "";
        }
        return "coopsandbox force4: expected status, grant, toggle, or clear";
    }

    // COMBAT-6: Weapon-Focus riders & Class Improvements inspection, focus grants, and casting.
    if (op == "combat6") {
        if (args.size() < 2) {
            return "Usage: coopsandbox combat6 <obj_id|player> [status | sync | grant_focus <feat> | cast <spell> [target_obj] | spend_fp <amount>]";
        }
        std::shared_ptr<Creature> creature;
        std::string err;
        if (!resolveCreatureArg(args[1], creature, err, op)) {
            return err;
        }
        auto poolCur = [&](const char *id) {
            const auto *p = creature->chargePool(id);
            return p ? p->current : 0;
        };
        auto poolMax = [&](const char *id) {
            const auto *p = creature->chargePool(id);
            return p ? p->max : 0;
        };
        auto writeStatus = [&]() {
            out["id"] = creature->id();
            out["channel_current"] = poolCur(sw5e::kChannelForcePoolId);
            out["channel_max"] = poolMax(sw5e::kChannelForcePoolId);
            out["second_wind_current"] = poolCur(sw5e::kSecondWindPoolId);
            out["second_wind_max"] = poolMax(sw5e::kSecondWindPoolId);
            out["fp"] = creature->currentForce();
            out["max_fp"] = creature->maxForcePoints();
            out["hp"] = creature->currentHitPoints();
            out["max_hp"] = creature->maxHitPoints();
            out["temp_hp"] = creature->temporaryHitPoints();
            out["exhaustion_level"] = creature->exhaustionLevel();
            out["steady_aim_adv"] = creature->hasSteadyAimAdvantage();
            out["steady_aim_rooted"] = creature->isSteadyAimRooted();
            out["moved_recently"] = creature->movedRecentlyForSteadyAim();
            out["next_incoming_adv"] = creature->hasNextIncomingAttackAdvantage();
            out["next_attack_dis"] = creature->hasNextAttackDisadvantage();
            out["speed_factor"] = creature->getMovementSpeedFactor();
            out["slowed_level"] = creature->slowedLevel();
        };
        auto syncOwnerSheet = [&]() {
            HostClient *owner = findClient(args[1]);
            if (!owner) {
                for (auto &[connection, client] : _clients) {
                    if (client.welcomed &&
                        (client.guestId == creature->id() || hostControlledId(client) == creature->id())) {
                        owner = &client;
                        break;
                    }
                }
            }
            if (owner) {
                owner->sheetSent.clear();
                hostSendSheets();
            }
        };
        std::string verb = args.size() >= 3 ? args[2] : "status";
        if (verb == "status") {
            out["ok"] = true;
            writeStatus();
            return "";
        }
        if (verb == "sync") {
            if (_game.services().game.spells.get(static_cast<SpellType>(tactical_abilities::kTacticalRoll))) {
                for (int sid : tactical_abilities::abilitiesDue(creature->attributes(), creature->goodEvil())) {
                    creature->attributes().addSpell(static_cast<SpellType>(sid));
                }
            }
            creature->syncCombat6Pools();
            syncOwnerSheet();
            out["ok"] = true;
            writeStatus();
            return "";
        }
        if (verb == "grant_focus") {
            if (args.size() < 4) {
                return "Usage: coopsandbox combat6 <obj_id|player> grant_focus <feat_32_38|name>";
            }
            const std::string key = boost::to_lower_copy(boost::trim_copy(args[3]));
            FeatType ft = FeatType::Invalid;
            int fid = -1;
            if (parseInt(key, fid) &&
                fid >= static_cast<int>(FeatType::WeaponFocusBlaster) &&
                fid <= static_cast<int>(FeatType::WeaponFocusSimpleWeapons)) {
                ft = static_cast<FeatType>(fid);
            } else if (key == "blaster" || key == "sidearm" || key == "pistol") {
                ft = FeatType::WeaponFocusBlaster;
            } else if (key == "rifle" || key == "blaster_rifle") {
                ft = FeatType::WeaponFocusBlasterRifle;
            } else if (key == "grenade") {
                ft = FeatType::WeaponFocusGrenade;
            } else if (key == "heavy" || key == "heavy_weapons") {
                ft = FeatType::WeaponFocusHeavyWeapons;
            } else if (key == "lightsaber") {
                ft = FeatType::WeaponFocusLightsaber;
            } else if (key == "melee" || key == "blade") {
                ft = FeatType::WeaponFocusMeleeWeapons;
            } else if (key == "simple" || key == "crushing") {
                ft = FeatType::WeaponFocusSimpleWeapons;
            } else {
                return "coopsandbox combat6 grant_focus: unknown focus feat '" + args[3] + "'";
            }
            creature->attributes().addFeat(ft);
            syncOwnerSheet();
            out["ok"] = true;
            out["feat"] = static_cast<int>(ft);
            writeStatus();
            return "";
        }
        if (verb == "spend_fp") {
            int amt = 0;
            if (args.size() < 4 || !parseInt(args[3], amt) || amt < 0) {
                return "Usage: coopsandbox combat6 <obj_id|player> spend_fp <amount>";
            }
            creature->setCurrentForcePoints(std::max(0, creature->currentForce() - amt));
            out["ok"] = true;
            writeStatus();
            return "";
        }
        if (verb == "cast") {
            if (args.size() < 4) {
                return "Usage: coopsandbox combat6 <obj_id|player> cast <spell> [target_obj]";
            }
            int sid = 0;
            if (!parseInt(args[3], sid) || sid <= 0) {
                sid = tactical_abilities::abilityFromName(args[3]);
            }
            if (!tactical_abilities::isCombat6Ability(sid)) {
                return "coopsandbox combat6 cast: unknown COMBAT-6 spell '" + args[3] + "'";
            }
            auto spell = _game.services().game.spells.get(static_cast<SpellType>(sid));
            if (!spell) {
                return "coopsandbox combat6 cast: spell not loaded";
            }
            std::shared_ptr<Object> tgt = creature;
            if (args.size() >= 5 && !args[4].empty() && args[4] != "-") {
                std::shared_ptr<Creature> tgtCreature;
                if (!resolveCreatureArg(args[4], tgtCreature, err, op)) {
                    return err;
                }
                tgt = tgtCreature;
            }
            auto res = tactical_abilities::executeCustomAbility(_game, *creature, tgt, *spell, false);
            out["ok"] = res.ok;
            out["reason"] = res.reason;
            out["spell"] = sid;
            writeStatus();
            return "";
        }
        return "coopsandbox combat6: expected status, sync, grant_focus, spend_fp, or cast";
    }

    // COMBAT-2: caster concentration inspection and verification harness.
    if (op == "concentration") {
        if (args.size() < 2) {
            return "Usage: coopsandbox concentration <obj_id|player> [begin <spell_id> [target...] | target <id> | damage <n> | check <n> | end [reason]]";
        }
        std::shared_ptr<Creature> creature;
        std::string err;
        if (!resolveCreatureArg(args[1], creature, err, op)) {
            return err;
        }
        if (args.size() >= 3) {
            const std::string &verb = args[2];
            if (verb == "begin") {
                int spellId = -1;
                if (args.size() < 4 || !parseInt(args[3], spellId) || spellId < 0) {
                    return "Usage: coopsandbox concentration <target> begin <spell_id> [target...]";
                }
                std::vector<uint32_t> targetIds;
                for (size_t i = 4; i < args.size(); ++i) {
                    std::shared_ptr<Creature> tgt;
                    std::string terr;
                    if (resolveCreatureArg(args[i], tgt, terr, op)) {
                        targetIds.push_back(tgt->id());
                    } else {
                        int rawId = 0;
                        if (!parseInt(args[i], rawId) || rawId <= 0) {
                            return terr;
                        }
                        targetIds.push_back(static_cast<uint32_t>(rawId));
                    }
                }
                creature->beginConcentration(spellId, std::move(targetIds));
            } else if (verb == "target") {
                if (args.size() < 4) {
                    return "Usage: coopsandbox concentration <target> target <obj_id|player>";
                }
                std::shared_ptr<Creature> tgt;
                std::string terr;
                if (resolveCreatureArg(args[3], tgt, terr, op)) {
                    creature->addConcentrationTarget(tgt->id());
                } else {
                    int rawId = 0;
                    if (!parseInt(args[3], rawId) || rawId <= 0) {
                        return terr;
                    }
                    creature->addConcentrationTarget(static_cast<uint32_t>(rawId));
                }
            } else if (verb == "damage" || verb == "check") {
                int dmg = 0;
                if (args.size() < 4 || !parseInt(args[3], dmg) || dmg < 1 || dmg > 100000) {
                    return "Usage: coopsandbox concentration <target> " + verb + " <amount>";
                }
                if (verb == "damage") {
                    creature->damage(dmg, nullptr);
                } else {
                    out["saved"] = creature->checkConcentrationOnDamage(dmg);
                }
            } else if (verb == "end") {
                creature->endConcentration(args.size() >= 4 ? args[3].c_str() : nullptr);
            } else {
                return "coopsandbox concentration: expected begin, target, damage, check or end";
            }
        }
        boost::json::array targetsJson;
        for (uint32_t tid : creature->concentrationTargetIds()) {
            targetsJson.push_back(tid);
        }
        out["ok"] = true;
        out["id"] = creature->id();
        out["concentrating"] = creature->isConcentrating();
        out["spell_id"] = creature->concentrationSpellId();
        out["targets"] = std::move(targetsJson);
        out["hp"] = creature->currentHitPoints();
        return "";
    }

    // COMBAT-2: single-pass d20 roll hook registration and testing.
    if (op == "roll_hook") {
        if (args.size() < 2) {
            return "Usage: coopsandbox roll_hook <obj_id|player> [add <reroll [tag] [oneshot]|bonus <n> [tag] [oneshot]|turn [tag] [oneshot]> | clear | test <attack|save> <d20> [mod] [target]]";
        }
        std::shared_ptr<Creature> creature;
        std::string err;
        if (!resolveCreatureArg(args[1], creature, err, op)) {
            return err;
        }
        if (args.size() >= 3) {
            const std::string &verb = args[2];
            if (verb == "add") {
                if (args.size() < 4) {
                    return "coopsandbox roll_hook: expected reroll, bonus or turn";
                }
                const std::string &kindStr = args[3];
                if (kindStr == "reroll") {
                    std::string tag = (args.size() >= 5 && args[4] != "oneshot") ? args[4] : "reroll";
                    bool consume = (args.size() >= 5 && args[4] == "oneshot") ||
                                   (args.size() >= 6 && args[5] == "oneshot");
                    int id = creature->registerRollHook([tag, consume](const sw5e::RollHookContext &) {
                        return sw5e::RollHookDecision {sw5e::RollHookAction::Reroll, 0, consume, tag};
                    });
                    out["hook_id"] = id;
                } else if (kindStr == "bonus") {
                    int bonus = 0;
                    if (args.size() < 5 || !parseInt(args[4], bonus) || bonus < -50 || bonus > 50) {
                        return "Usage: coopsandbox roll_hook <target> add bonus <n> [tag] [oneshot]";
                    }
                    std::string tag = (args.size() >= 6 && args[5] != "oneshot") ? args[5] : "";
                    bool consume = (args.size() >= 6 && args[5] == "oneshot") ||
                                   (args.size() >= 7 && args[6] == "oneshot");
                    int id = creature->registerRollHook([bonus, tag, consume](const sw5e::RollHookContext &) {
                        return sw5e::RollHookDecision {sw5e::RollHookAction::AddBonus, bonus, consume, tag};
                    });
                    out["hook_id"] = id;
                } else if (kindStr == "turn") {
                    std::string tag = (args.size() >= 5 && args[4] != "oneshot") ? args[4] : "turned";
                    bool consume = (args.size() >= 5 && args[4] == "oneshot") ||
                                   (args.size() >= 6 && args[5] == "oneshot");
                    int id = creature->registerRollHook([tag, consume](const sw5e::RollHookContext &) {
                        return sw5e::RollHookDecision {sw5e::RollHookAction::TurnOutcome, 0, consume, tag};
                    });
                    out["hook_id"] = id;
                } else {
                    return "coopsandbox roll_hook: expected reroll, bonus or turn";
                }
            } else if (verb == "clear") {
                creature->clearRollHooks();
            } else if (verb == "test") {
                if (args.size() < 5) {
                    return "Usage: coopsandbox roll_hook <target> test <attack|save> <d20> [mod] [target]";
                }
                sw5e::RollKind rkind;
                if (args[3] == "attack") {
                    rkind = sw5e::RollKind::Attack;
                } else if (args[3] == "save") {
                    rkind = sw5e::RollKind::Save;
                } else {
                    return "coopsandbox roll_hook: expected attack or save";
                }
                int d20 = 0;
                int mod = 0;
                int tgtNum = 10;
                if (!parseInt(args[4], d20) || d20 < 1 || d20 > 20 ||
                    (args.size() >= 6 && !parseInt(args[5], mod)) ||
                    (args.size() >= 7 && !parseInt(args[6], tgtNum))) {
                    return "coopsandbox roll_hook test: invalid numbers";
                }
                sw5e::D20Roll initRoll {d20, d20, 0, sw5e::Edge::None};
                bool initialPassing = (rkind == sw5e::RollKind::Attack)
                                          ? (d20 == 20 || (d20 != 1 && (d20 + mod) >= tgtNum))
                                          : ((d20 + mod) >= tgtNum);
                auto res = creature->applyRollHooks(rkind, initRoll, nullptr, 1, mod, tgtNum, initialPassing);
                out["hook_applied"] = res.hookApplied;
                out["kept"] = res.roll.kept;
                out["original_kept"] = res.originalKept;
                out["bonus"] = res.bonus;
                out["turned"] = res.turnedOutcome;
                out["log"] = sw5e::describeD20WithHook(res);
            } else {
                return "coopsandbox roll_hook: expected add, clear or test";
            }
        }
        out["ok"] = true;
        out["id"] = creature->id();
        out["hook_count"] = static_cast<int>(creature->rollHookCount());
        return "";
    }

    // A layered raid boss (EVENT-2): while on, damage stops at 1 HP (retail
    // Min1HP), so the host can refill the next layer with sethp.
    if (op == "min_one_hp") {
        if (args.size() < 3) {
            return "Usage: coopsandbox min_one_hp <obj_id> <0|1>";
        }
        int objIdInt = 0;
        if (!parseInt(args[1], objIdInt) || objIdInt <= 0) {
            return "coopsandbox min_one_hp: invalid object id";
        }
        if (args[2] != "0" && args[2] != "1") {
            return "coopsandbox min_one_hp: expected 0 or 1";
        }
        auto creature = _game.getObjectById<Creature>(static_cast<uint32_t>(objIdInt));
        if (!creature || !creature->isRuntimeLive() || creature->isDead()) {
            return "no such creature";
        }
        creature->setMinOneHP(args[2] == "1");
        out["ok"] = true;
        out["id"] = creature->id();
        out["min_one_hp"] = creature->isMinOneHP();
        out["hp"] = creature->currentHitPoints();
        return "";
    }

    // COND-1 (#190): put a condition on a player or creature. Nothing calls it
    // unless a host feature does.
    if (op == "condition") {
        if (args.size() < 5) {
            return "Usage: coopsandbox condition <who_or_id> "
                   "<slowed|shocked|stunned|knockdown|frightened|entangle|blinded|restrained|exhaustion> "
                   "<levels|clear|-> <seconds|-> [from_id|-] [sw5e] [repeat:<fort|ref|will>:<dc>]";
        }
        auto *client = findClient(args[1]);
        std::shared_ptr<Creature> creature;
        if (client) {
            creature = client->guestId ? _game.getObjectById<Creature>(client->guestId) : nullptr;
        } else {
            int objId = 0;
            if (parseInt(args[1], objId) && objId > 0) {
                creature = _game.getObjectById<Creature>(static_cast<uint32_t>(objId));
            }
        }
        if (!creature || !creature->isRuntimeLive()) {
            return client ? "that player's character is not here" : "no such player or creature";
        }
        const std::string kind = boost::to_lower_copy(args[2]);
        float seconds = 0.0f;
        if (kind == "exhaustion") {
            if (args[4] != "-" && (!parseFloat(args[4], seconds) || !std::isfinite(seconds) || seconds < 0.0f || seconds > 600.0f)) {
                return "coopsandbox condition: invalid seconds (0..600 or -)";
            }
        } else if (!parseFloat(args[4], seconds) || !std::isfinite(seconds) || !(seconds > 0.0f) || seconds > 600.0f) {
            return "coopsandbox condition: invalid seconds (0..600)";
        }
        std::shared_ptr<Creature> source;
        if (args.size() >= 6 && args[5] != "-") {
            int fromId = 0;
            if (!parseInt(args[5], fromId) || fromId <= 0) {
                return "coopsandbox condition: invalid from_id";
            }
            source = _game.getObjectById<Creature>(static_cast<uint32_t>(fromId));
            if (!source || !source->isRuntimeLive()) {
                return "coopsandbox condition: unknown source";
            }
        }
        bool sw5eDerived = false;
        RepeatSaveSpec repeatSave;
        for (size_t i = 6; i < args.size(); ++i) {
            std::string opt = boost::to_lower_copy(boost::trim_copy(args[i]));
            if (opt == "sw5e") {
                sw5eDerived = true;
            } else if (boost::starts_with(opt, "repeat:")) {
                std::vector<std::string> fields;
                boost::split(fields, opt, boost::is_any_of(":"));
                if (fields.size() != 3) {
                    return "coopsandbox condition: expected repeat:<fort|ref|will>:<dc>";
                }
                int saveKind = 0;
                if (fields[1] == "fort" || fields[1] == "fortitude") {
                    saveKind = static_cast<int>(sw5e::SaveKind::Fortitude);
                } else if (fields[1] == "ref" || fields[1] == "reflex") {
                    saveKind = static_cast<int>(sw5e::SaveKind::Reflex);
                } else if (fields[1] == "will") {
                    saveKind = static_cast<int>(sw5e::SaveKind::Will);
                } else {
                    return "coopsandbox condition: repeat save must be fort, ref or will";
                }
                int dc = 0;
                if (!parseInt(fields[2], dc) || dc < 1 || dc > 99) {
                    return "coopsandbox condition: repeat save DC must be 1..99";
                }
                repeatSave.savingThrow = saveKind;
                repeatSave.dc = dc;
                repeatSave.saveType = (kind == "frightened") ? SavingThrowType::Fear : SavingThrowType::None;
                repeatSave.intervalSeconds = sw5e::kRoundSeconds;
                sw5eDerived = true;
            } else {
                return "coopsandbox condition: unknown option '" + args[i] + "'";
            }
        }
        if (!(kind == "stunned" || kind == "knockdown" || kind == "frightened" ||
              kind == "entangle" || kind == "blinded" || kind == "restrained") &&
            (sw5eDerived || repeatSave.savingThrow > 0)) {
            return "coopsandbox condition: sw5e/repeat options are not supported for " + kind;
        }
        bool applied = false;
        float appliedSeconds = 0.0f;
        std::shared_ptr<Effect> ccEffect;
        if (kind == "stunned") {
            ccEffect = _game.newEffect<StunnedEffect>();
        } else if (kind == "knockdown") {
            ccEffect = _game.newEffect<KnockdownEffect>();
        } else if (kind == "frightened") {
            ccEffect = _game.newEffect<FrightenedEffect>();
        } else if (kind == "entangle") {
            ccEffect = _game.newEffect<EntangleEffect>();
        } else if (kind == "blinded") {
            ccEffect = _game.newEffect<BlindEffect>();
        }
        if (ccEffect) {
            ccEffect->setSaveFacingCreator(source);
            if (sw5eDerived) {
                ccEffect->setSw5eDerived(true);
            }
            if (repeatSave.savingThrow > 0) {
                ccEffect->setRepeatSave(
                    repeatSave.savingThrow,
                    repeatSave.dc,
                    repeatSave.saveType,
                    repeatSave.intervalSeconds);
            }
            const size_t count = creature->effects().size();
            creature->applyEffect(ccEffect, DurationType::Temporary, seconds);
            applied = creature->effects().size() > count;
            if (applied) {
                for (auto it = creature->effects().rbegin(); it != creature->effects().rend(); ++it) {
                    if (it->effect == ccEffect) {
                        appliedSeconds = it->remainingDuration.value_or(0.0f);
                        break;
                    }
                }
            }
        } else if (kind == "restrained") {
            applied = creature->applyRestrained(
                seconds,
                source,
                -1,
                repeatSave.savingThrow > 0 ? &repeatSave : nullptr);
            if (applied && !creature->effects().empty()) {
                const EffectId linkId = creature->effects().back().id;
                float effectiveSeconds = 0.0f;
                for (const EffectInstance *child : creature->flatEffects()) {
                    if (child && child->id == linkId && child->remainingDuration) {
                        effectiveSeconds = std::max(effectiveSeconds, *child->remainingDuration);
                    }
                }
                appliedSeconds = effectiveSeconds > 0.0f
                                     ? effectiveSeconds
                                     : creature->effects().back().remainingDuration.value_or(0.0f);
            }
        } else if (kind == "slowed") {
            int levels = 0;
            if (!parseInt(args[3], levels) || levels < 1 || levels > 4) {
                return "coopsandbox condition: invalid slowed levels (1..4)";
            }
            applied = creature->applySlowedLevels(levels, seconds, source);
        } else if (kind == "shocked") {
            applied = creature->applyShocked(seconds);
        } else if (kind == "exhaustion") {
            const std::string arg = boost::to_lower_copy(boost::trim_copy(args[3]));
            if (arg == "clear") {
                applied = creature->removeExhaustionLevels(creature->exhaustionLevel());
            } else {
                int levels = 0;
                if (!parseInt(arg, levels) || levels == 0 || levels < -6 || levels > 6) {
                    return "coopsandbox condition: invalid exhaustion levels (-6..-1, 1..6 or clear)";
                }
                applied = levels > 0
                              ? creature->applyExhaustionLevels(levels)
                              : creature->removeExhaustionLevels(-levels);
            }
        } else {
            return "coopsandbox condition: unknown condition (slowed, shocked, stunned, knockdown, frightened, "
                   "entangle, blinded, restrained, exhaustion)";
        }
        auto edgeStr = [](sw5e::Edge e) {
            return e == sw5e::Edge::Advantage ? "adv" : e == sw5e::Edge::Disadvantage ? "dis" : "none";
        };
        out["ok"] = true;
        out["id"] = creature->id();
        out["applied"] = applied;
        if (ccEffect || kind == "restrained") {
            out["appliedSeconds"] = appliedSeconds;
        }
        {
            boost::json::object cc;
            cc["stun"] = creature->ccRecentCount(0);
            cc["knockdown"] = creature->ccRecentCount(1);
            cc["fear"] = creature->ccRecentCount(2);
            cc["root"] = creature->ccRecentCount(3);
            out["ccRecent"] = std::move(cc);
        }
        out["slowedLevel"] = creature->slowedLevel();
        out["shocked"] = creature->isShocked();
        out["shockedSeconds"] = creature->shockedSecondsLeft();
        out["heal_blocked"] = creature->isHealBlocked();
        out["next_attack_disadvantage"] = creature->hasNextAttackDisadvantage();
        out["next_attack_disadvantage_seconds"] = creature->nextAttackDisadvantageSeconds();
        out["bright_burn"] = creature->hasBrightBurn();
        out["bright_burn_seconds"] = creature->brightBurnSecondsLeft();
        out["bright_burn_damage"] = creature->brightBurnDamage();
        out["equipped_reactive_armor_bonus"] = creature->equippedReactiveArmorBonus();
        out["reactive_armor_bonus"] = source ? creature->reactiveArmorBonus(source.get()) : 0;
        out["reactive_armor_seconds"] = creature->reactiveArmorSecondsLeft();
        out["reactive_armor_attacker"] = creature->reactiveArmorAttackerId();
        out["speedFactor"] = creature->getMovementSpeedFactor();
        out["exhaustionLevel"] = creature->exhaustionLevel();
        out["maxhp"] = creature->maxHitPoints();
        out["hp"] = creature->currentHitPoints();
        out["dead"] = creature->isDead();
        out["revivable_downed"] = creature->isDead() && isRevivableCoopAlly(*creature);
        out["attackEdge"] = edgeStr(creature->edgeFor(sw5e::RollKind::Attack, source.get()));
        out["saveEdge"] = edgeStr(creature->edgeFor(
            sw5e::RollKind::Save, source.get(), static_cast<int>(sw5e::SaveKind::Fortitude)));
        out["reflexSaveEdge"] = edgeStr(creature->edgeFor(
            sw5e::RollKind::Save, source.get(), static_cast<int>(sw5e::SaveKind::Reflex)));
        out["skillEdge"] = edgeStr(creature->edgeFor(sw5e::RollKind::Skill, source.get()));
        return "";
    }

    if (op == "npc_status") {
        if (args.size() < 2) {
            return "Usage: coopsandbox npc_status <obj_id> [versus_id]";
        }
        int objIdInt = 0;
        if (!parseInt(args[1], objIdInt) || objIdInt <= 0) {
            return "coopsandbox npc_status: invalid object id";
        }
        auto creature = _game.getObjectById<Creature>(static_cast<uint32_t>(objIdInt));
        if (!creature) {
            return "no such creature";
        }
        const auto &st = creature->tacticalState();
        out["ok"] = true;
        out["id"] = creature->id();
        out["hp"] = creature->currentHitPoints();
        out["maxhp"] = creature->maxHitPoints();
        out["fp"] = creature->currentForce();
        out["maxfp"] = creature->maxForcePoints();
        out["level"] = creature->attributes().getAggregateLevel();
        out["defense"] = creature->getDefense();
        out["dead"] = creature->isDead();
        out["min_one_hp"] = creature->isMinOneHP();
        out["attackBonusTuned"] = creature->mmoAttackBonus();
        out["defenseBonusTuned"] = creature->mmoDefenseBonus();
        out["legendaryResist"] = creature->legendaryResistanceLeft();
        out["legendaryResistUsed"] = creature->legendaryResistanceUsed();
        // Observe actual landed stuns, including the creator and remaining
        // time of each overlapping hit, without changing combat state.
        boost::json::array stuns;
        for (const auto &instance : creature->effects()) {
            if (instance.effect && instance.effect->type() == EffectType::Stunned && instance.remainingDuration) {
                auto source = instance.boundCreator();
                boost::json::object stun;
                stun["creator"] = source ? source->id() : 0;
                stun["seconds"] = instance.duration;
                stun["left"] = *instance.remainingDuration;
                stuns.push_back(std::move(stun));
            }
        }
        out["stuns"] = std::move(stuns);
        out["debilitated"] = creature->isDebilitated();   // stunned, or held by combat (RAID-3 evidence)
        out["slowedLevel"] = creature->slowedLevel();      // COND-1
        out["shocked"] = creature->isShocked();
        out["speedFactor"] = creature->getMovementSpeedFactor();
        out["exhaustionLevel"] = creature->exhaustionLevel();
        out["revivable_downed"] = creature->isDead() && isRevivableCoopAlly(*creature);
        {
            boost::json::object cc;   // COND-1 diminishing returns: landed in the window, per category
            cc["stun"] = creature->ccRecentCount(0);
            cc["knockdown"] = creature->ccRecentCount(1);
            cc["fear"] = creature->ccRecentCount(2);
            cc["root"] = creature->ccRecentCount(3);
            out["ccRecent"] = std::move(cc);
        }
        out["faction"] = static_cast<int>(creature->faction());
        // RAID-3: with a second id, whether that creature counts as this one's enemy, which Legendary Resistance needs.
        int versusId = 0;
        if (args.size() >= 3 && parseInt(args[2], versusId) && versusId > 0) {
            if (auto versus = _game.getObjectById<Creature>(static_cast<uint32_t>(versusId))) {
                out["versusFaction"] = static_cast<int>(versus->reputationFaction());
                out["enemyOf"] = _game.services().game.reputes.getIsEnemy(*versus, *creature);
            }
        }
        out["ai_profile"] = tactical::tacticalAIProfileName(creature->tacticalAIProfile());
        out["rounds"] = st.roundCount;
        out["force_casts"] = st.totalForceCasts;
        out["combos"] = st.combosExecuted;
        out["last_reason"] = st.lastReason;
        out["last_spell"] = st.lastSpellId;
        out["damageMultiplier"] = creature->mmoDamageMultiplier();
        out["sunder_penalty"] = creature->sunderPenalty();
        out["tutaminis_active"] = creature->isTutaminisActive();
        out["taunt_target"] = creature->activeTauntTarget();
        out["dark_regen_active"] = creature->isDarkRegenActive();
        out["dark_regen_cheat_used"] = creature->darkRegenCheatUsed();
        out["active_blades"] = creature->activeForceBladeCount();
        out["good_evil"] = creature->goodEvil();
        out["downed"] = creature->isDead();
        out["being_revived"] = _reviveManager.isTargetBeingRevived(creature->id());
        out["revive_grace_active"] = creature->isReviveGraceActive();
        out["pack_tactics"] = creature->hasPackTactics();
        out["heal_blocked"] = creature->isHealBlocked();
        out["next_attack_disadvantage"] = creature->hasNextAttackDisadvantage();
        out["next_attack_disadvantage_seconds"] = creature->nextAttackDisadvantageSeconds();
        out["bright_burn"] = creature->hasBrightBurn();
        out["bright_burn_seconds"] = creature->brightBurnSecondsLeft();
        out["bright_burn_damage"] = creature->brightBurnDamage();
        out["shockedSeconds"] = creature->shockedSecondsLeft();
        out["equipped_reactive_armor_bonus"] = creature->equippedReactiveArmorBonus();
        out["reactive_armor_seconds"] = creature->reactiveArmorSecondsLeft();
        out["reactive_armor_attacker"] = creature->reactiveArmorAttackerId();
        if (int vsId = 0; args.size() >= 3 && parseInt(args[2], vsId) && vsId > 0) {
            if (auto versus = _game.getObjectById<Creature>(static_cast<uint32_t>(vsId))) {
                out["reactive_armor_bonus"] = creature->reactiveArmorBonus(versus.get());
                out["defense_versus"] = creature->getDefense(versus.get(), 0);
            }
        }
        out["half_damage_when_bloodied"] = creature->halfDamageWhenBloodied();
        if (!creature->originId().empty()) {
            out["origin"] = creature->originId();
            out["originSkillMask"] = static_cast<int>(creature->originSkillMask());
        }
        out["species_traits_enabled"] = _game.speciesTraitsEnabled();
        out["species_traits_active"] = (creature->activeSpeciesTraits() != nullptr);
        out["species_skill_mask"] = static_cast<int>(creature->speciesSkillMask());
        out["leonine_ready"] = creature->leonineAgilityReady();
        out["force_insensitive"] = creature->isForceInsensitiveSpecies();
        out["tech_impaired"] = creature->isTechImpairedSpecies();
        out["destiny_configured"] = creature->destinyConfigured();
        out["destiny_point"] = creature->hasDestinyPoint();
        out["destiny_enemy_point"] = creature->hasDestinyEnemyPoint();
        out["destiny_final"] = creature->destinyFinal();
        out["destiny_window"] = creature->destinyWindowRemaining();
        out["destiny_self_adv"] = creature->hasDestinySelfAdvantage();
        out["destiny_disadv"] = creature->hasDestinyDisadvantage();
        out["destiny_guard_target"] = creature->destinyGuardTargetId();
        out["tech_points_current"] = creature->techPointsCurrent();
        out["tech_points_max"] = creature->techPointsMax();
        out["kolto_dispenser_active"] = creature->koltoDispenserZone().active;
        out["kolto_dispenser_heals_remaining"] = creature->koltoDispenserZone().healsRemaining;
        out["target_lock_target"] = creature->targetLockTargetId();
        out["target_lock_seconds"] = creature->targetLockSeconds();
        out["concentration_spell"] = creature->concentrationSpellId();
        out["crafted_set_save_bonus"] = creature->craftedSetSaveBonus();
        out["crafted_set_defense_bonus"] = creature->craftedSetDefenseBonus();
        out["crafted_set_regen_bonus"] = creature->craftedSetRegenBonus();
        out["crafted_set_2pc"] =
            creature->craftedSet2pcId() != 0 ? Item::craftedSetPlanetName(creature->craftedSet2pcId()) : "";
        out["crafted_set_4pc"] =
            creature->craftedSet4pcId() != 0 ? Item::craftedSetPlanetName(creature->craftedSet4pcId()) : "";
        out["save_fortitude"] = creature->getSavingThrow(1);
        out["save_reflex"] = creature->getSavingThrow(2);
        out["save_will"] = creature->getSavingThrow(3);
        out["item_regen_hp"] = creature->getItemRegeneration(false);
        out["body_texture"] = _game.services().resource.twoDas.get("appearance") ? creature->bodyTextureName() : std::string();
        out["right_weapon_model"] = creature->weaponModelName(InventorySlots::rightWeapon);
        out["left_weapon_model"] = creature->weaponModelName(InventorySlots::leftWeapon);
        {
            boost::json::object skillsObj;
            for (int i = 0; i < 8; ++i) {
                skillsObj[sw5e::canonicalSkillName(i)] = creature->getSkillValue(static_cast<SkillType>(i));
            }
            out["skills"] = std::move(skillsObj);
        }
        return "";
    }

    if (op == "set_alignment") {
        if (args.size() < 3) {
            return "Usage: coopsandbox set_alignment <who> <0..100>";
        }
        auto *client = findClient(args[1]);
        if (!client) {
            return "no such player";
        }
        int val = 50;
        if (!parseInt(args[2], val)) {
            return "coopsandbox set_alignment: invalid value";
        }
        val = std::clamp(val, 0, 100);
        if (auto rec = _guests.find(client->name); rec != _guests.end()) {
            rec->second.goodEvil = static_cast<uint8_t>(val);
        }
        if (auto creature = client->guestId ? _game.getObjectById<Creature>(client->guestId) : nullptr) {
            creature->setGoodEvil(val);
        }
        hostSyncGuest(*client, true);
        client->sheetSent.clear();
        hostSendSheets();
        out["ok"] = true;
        out["player"] = client->name;
        out["good_evil"] = val;
        return "";
    }

    if (op == "set_species") {
        if (args.size() < 3) {
            return "Usage: coopsandbox set_species <who> <speciesId|clear> [skinVariant] [accentVariant] [headResRef|-] [human_skill|-]";
        }
        auto *client = findClient(args[1]);
        if (!client) {
            return "no such player";
        }
        std::string sid = boost::to_lower_copy(args[2]);
        auto creature = client->guestId ? _game.getObjectById<Creature>(client->guestId) : nullptr;
        if (sid == "clear" || sid == "none") {
            if (auto rec = _guests.find(client->name); rec != _guests.end()) {
                rec->second.species = net::SpeciesLookData {};
            }
            if (creature) {
                creature->setSpeciesHumanSkillMask(0);
                creature->clearSpeciesLook();
            }
            hostSyncGuest(*client, true);
            client->sheetSent.clear();
            hostSendSheets();
            out["ok"] = true;
            out["player"] = client->name;
            out["species"] = "";
            out["species_skill_mask"] = 0;
            return "";
        }
        const SpeciesSpec *spec = findPlayableSpecies(sid);
        if (!spec) {
            return "coopsandbox set_species: unknown species '" + sid + "'";
        }
        SpeciesLook look;
        look.speciesId = spec->id;
        auto parseHumanSkillArg = [](const std::string &raw, uint8_t &maskOut) -> bool {
            int idx = -1;
            try {
                size_t pos = 0;
                int parsed = std::stoi(raw, &pos);
                if (pos == raw.size()) {
                    idx = parsed;
                }
            } catch (...) {
                idx = -1;
            }
            if (idx >= 0 && idx < 8) {
                maskOut = static_cast<uint8_t>(1u << idx);
                return true;
            }
            uint8_t parsedMask = 0;
            if (sw5e::parseOriginSkillMask(raw, parsedMask) &&
                sw5e::countSkillMaskBits(parsedMask) == 1) {
                maskOut = parsedMask;
                return true;
            }
            return false;
        };
        uint8_t humanSkillMask = 0;
        bool hasExplicitHumanSkill = false;
        bool shortHumanSkillForm = false;
        if (args.size() == 4 && look.speciesId == "human") {
            int dummy = 0;
            if (!parseInt(args[3], dummy)) {
                if (!parseHumanSkillArg(args[3], humanSkillMask)) {
                    return "coopsandbox set_species: invalid human skill '" + args[3] + "'";
                }
                hasExplicitHumanSkill = true;
                shortHumanSkillForm = true;
            }
        }
        if (!shortHumanSkillForm && args.size() >= 4) {
            int sv = 0;
            if (!parseInt(args[3], sv) || sv < 0 || sv > 255) {
                return "coopsandbox set_species: skinVariant must be 0..255";
            }
            look.skinVariant = static_cast<uint8_t>(sv);
        }
        if (args.size() >= 5) {
            int av = 0;
            if (!parseInt(args[4], av) || av < 0 || av > 255) {
                return "coopsandbox set_species: accentVariant must be 0..255";
            }
            look.accentVariant = static_cast<uint8_t>(av);
        }
        if (args.size() >= 6 && args[5] != "-" && args[5].size() <= 32) {
            look.headResRef = boost::to_lower_copy(args[5]);
        }
        if (args.size() >= 7 && args[6] != "-" && !args[6].empty()) {
            if (!parseHumanSkillArg(args[6], humanSkillMask)) {
                return "coopsandbox set_species: invalid human skill '" + args[6] + "'";
            }
            hasExplicitHumanSkill = true;
        }
        if (auto rec = _guests.find(client->name); rec != _guests.end()) {
            rec->second.species.speciesId = look.speciesId;
            rec->second.species.headResRef = look.headResRef;
            rec->second.species.skinVariant = look.skinVariant;
            rec->second.species.accentVariant = look.accentVariant;
        }
        if (creature) {
            if (hasExplicitHumanSkill) {
                creature->setSpeciesHumanSkillMask(humanSkillMask);
            }
            creature->setSpeciesLook(look);
        }
        hostSyncGuest(*client, true);
        client->sheetSent.clear();
        hostSendSheets();
        out["ok"] = true;
        out["player"] = client->name;
        out["species"] = look.speciesId;
        out["skin_variant"] = static_cast<int>(look.skinVariant);
        out["species_skill_mask"] = creature ? static_cast<int>(creature->speciesSkillMask()) : 0;
        return "";
    }

    if (op == "set_origin") {
        if (args.size() < 3) {
            return "Usage: coopsandbox set_origin <who> <background_id|clear> [skills_csv|-]";
        }
        auto *client = findClient(args[1]);
        if (!client) {
            return "no such player";
        }
        const std::string bg = boost::to_lower_copy(boost::trim_copy(args[2]));
        auto creature = client->guestId ? _game.getObjectById<Creature>(client->guestId) : nullptr;
        if (bg == "clear" || bg == "none") {
            if (auto rec = _guests.find(client->name); rec != _guests.end()) {
                rec->second.originId.clear();
                rec->second.originSkillMask = 0;
            }
            if (creature) {
                creature->clearOrigin();
            }
            client->sheetSent.clear();
            hostSyncGuest(*client, true);
            hostSendSheets();
            out["ok"] = true;
            out["player"] = client->name;
            out["origin"] = "";
            out["originSkillMask"] = 0;
            out["skills"] = boost::json::array {};
            out["proficiency_bonus"] = 0;
            if (creature) {
                boost::json::object skillVals;
                for (int i = 0; i < 8; ++i) {
                    skillVals[sw5e::canonicalSkillName(i)] = creature->getSkillValue(static_cast<SkillType>(i));
                }
                out["skill_values"] = std::move(skillVals);
            }
            return "";
        }
        if (!sw5e::isKnownOriginBackground(bg)) {
            return "coopsandbox set_origin: unknown background '" + bg + "'";
        }
        uint8_t mask = 0;
        if (args.size() >= 4 && args[3] != "-" && !args[3].empty()) {
            if (!sw5e::parseOriginSkillMask(args[3], mask)) {
                return "coopsandbox set_origin: invalid skills '" + args[3] + "'";
            }
        } else {
            mask = sw5e::defaultOriginSkillMask(bg);
        }
        int guestLevel = 1;
        if (auto rec = _guests.find(client->name); rec != _guests.end()) {
            rec->second.originId = bg;
            rec->second.originSkillMask = mask;
            int summed = 0;
            for (const auto &c : rec->second.classes) {
                summed += c.level;
            }
            if (summed > 0) {
                guestLevel = summed;
            }
        }
        if (creature) {
            creature->setOrigin(bg, mask);
            const int clvl = creature->attributes().getAggregateLevel();
            if (clvl > 0) {
                guestLevel = clvl;
            }
        }
        client->sheetSent.clear();
        hostSyncGuest(*client, true);
        hostSendSheets();
        boost::json::array skillsArr;
        for (int i = 0; i < 8; ++i) {
            if ((mask & static_cast<uint8_t>(1u << i)) != 0) {
                skillsArr.push_back(boost::json::value(sw5e::canonicalSkillName(i)));
            }
        }
        out["ok"] = true;
        out["player"] = client->name;
        out["origin"] = bg;
        out["originSkillMask"] = static_cast<int>(mask);
        out["skills"] = std::move(skillsArr);
        out["proficiency_bonus"] = sw5e::proficiencyBonus(guestLevel);
        if (creature) {
            boost::json::object skillVals;
            for (int i = 0; i < 8; ++i) {
                skillVals[sw5e::canonicalSkillName(i)] = creature->getSkillValue(static_cast<SkillType>(i));
            }
            out["skill_values"] = std::move(skillVals);
        }
        return "";
    }

    if (op == "destiny") {
        if (args.size() < 3) {
            return "Usage: coopsandbox destiny <who> <point 0|1> <enemy 0|1> <final 0|1> | status | clear | cast <call|fp|344|345> [target] | reward <attr|all_saves|skill> <val>";
        }
        HostClient *client = findClient(args[1]);
        std::shared_ptr<Creature> creature;
        net::GuestCharacter *guestRec = nullptr;
        std::string playerKey;
        std::string playerName;
        if (client) {
            playerName = client->name;
            playerKey = boost::to_lower_copy(playerName);
            if (auto it = _guests.find(client->name); it != _guests.end()) {
                guestRec = &it->second;
            }
            creature = client->guestId ? _game.getObjectById<Creature>(client->guestId) : nullptr;
        } else {
            auto actual = _game.party().actualPlayer();
            int oid = 0;
            const std::string lowWho = boost::to_lower_copy(boost::trim_copy(args[1]));
            const bool matchesLeader =
                actual && actual->isRuntimeLive() &&
                (lowWho == "player" || lowWho == "leader" ||
                 boost::iequals(actual->name(), args[1]) ||
                 (parseInt(args[1], oid) && oid > 0 && static_cast<uint32_t>(oid) == actual->id()));
            if (matchesLeader) {
                playerName = actual->name();
                playerKey = "__leader__";
                creature = actual;
            } else {
                if (parseInt(args[1], oid) && oid > 0) {
                    if (auto other = _game.getObjectById<Creature>(static_cast<uint32_t>(oid))) {
                        return "coopsandbox destiny: companions and NPCs cannot hold a destiny";
                    }
                }
                return "no such player";
            }
        }

        auto writeStatus = [&]() {
            const auto stIt = _destinyState.find(playerKey);
            const bool conf = creature ? creature->destinyConfigured() : (stIt != _destinyState.end() && stIt->second.configured);
            out["ok"] = true;
            out["player"] = playerName;
            out["configured"] = conf;
            out["point"] = creature ? creature->hasDestinyPoint() : (conf && stIt->second.point);
            out["enemy_point"] = creature ? creature->hasDestinyEnemyPoint() : (conf && stIt->second.enemyPoint);
            out["final"] = creature ? creature->destinyFinal() : (conf && stIt->second.finalActive);
            out["window_remaining"] = creature ? creature->destinyWindowRemaining()
                                               : (conf ? static_cast<float>(std::max(0.0, stIt->second.windowUntilSec - _destinyClockSec)) : 0.0f);
            out["self_adv"] = creature ? creature->hasDestinySelfAdvantage() : false;
            out["guard_target"] = creature ? creature->destinyGuardTargetId() : 0u;
            out["skill_mask"] = static_cast<int>(creature ? creature->destinySkillMask() : (stIt != _destinyState.end() ? stIt->second.skillMask : 0u));
            out["all_saves_bonus"] = creature ? creature->destinyAllSavesBonus() : (stIt != _destinyState.end() ? stIt->second.allSavesBonus : 0);
            if (creature) {
                out["id"] = creature->id();
                out["fp"] = creature->currentForce();
                out["max_fp"] = creature->maxForcePoints();
                out["has_call_spell"] = creature->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kCallOnDestiny));
                out["has_fp_spell"] = creature->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kDestinyChannelForce));
            }
        };

        auto syncClientOut = [&]() {
            if (client) {
                client->sheetSent.clear();
                client->guestSent.clear();
                hostSyncGuest(*client, true);
                hostSendSheets();
            }
        };

        const std::string sub = boost::to_lower_copy(boost::trim_copy(args[2]));
        if (sub == "status") {
            writeStatus();
            return "";
        }
        if (sub == "clear") {
            _destinyState.erase(playerKey);
            hostApplyDestinyToGuest(playerKey, creature.get(), guestRec);
            syncClientOut();
            writeStatus();
            return "";
        }
        if (sub == "cast") {
            if (args.size() < 4) {
                return "Usage: coopsandbox destiny <who> cast <call|fp|344|345> [target_obj|self]";
            }
            if (!creature || !creature->isRuntimeLive()) {
                return "no live creature";
            }
            const std::string skey = boost::to_lower_copy(boost::trim_copy(args[3]));
            int sid = 0;
            if (skey == "call" || skey == "call_on_destiny" || skey == "344" || skey == "sw_call_on_destiny") {
                sid = tactical_abilities::kCallOnDestiny;
            } else if (skey == "fp" || skey == "channel" || skey == "destiny_fp" || skey == "345" || skey == "sw_destiny_channel_force") {
                sid = tactical_abilities::kDestinyChannelForce;
            } else {
                return "coopsandbox destiny cast: unknown destiny row '" + args[3] + "'";
            }
            auto spell = _game.services().game.spells.get(static_cast<SpellType>(sid));
            if (!spell) {
                return "coopsandbox destiny cast: spell not loaded";
            }
            std::shared_ptr<Object> tgt = creature;
            if (args.size() >= 5 && !args[4].empty() && args[4] != "-" && !boost::iequals(args[4], "self")) {
                std::shared_ptr<Creature> tgtCreature;
                std::string err;
                if (!resolveCreatureArg(args[4], tgtCreature, err, op)) {
                    return err;
                }
                tgt = tgtCreature;
            }
            auto res = tactical_abilities::executeCustomAbility(_game, *creature, tgt, *spell, false);
            out["spell"] = sid;
            out["reason"] = res.reason;
            writeStatus();
            out["ok"] = res.ok;
            return "";
        }
        if (sub == "reward") {
            if (args.size() < 5) {
                return "Usage: coopsandbox destiny <who> reward <str|dex|con|int|wis|cha|all_saves|skill> <val>";
            }
            auto &st = _destinyState[playerKey];
            st.configured = true;
            const std::string what = boost::to_lower_copy(boost::trim_copy(args[3]));
            if (what == "skill") {
                int sidx = sw5e::parseSkillIndex(args[4]);
                if (sidx < 0 || sidx >= 8) {
                    return "coopsandbox destiny reward: unknown skill '" + args[4] + "'";
                }
                const uint8_t bit = static_cast<uint8_t>(1u << sidx);
                st.skillMask = static_cast<uint8_t>(st.skillMask | bit);
                if (creature && creature->isRuntimeLive()) {
                    creature->addDestinySkillProficiency(bit);
                }
                hostApplyDestinyToGuest(playerKey, creature.get(), guestRec);
                syncClientOut();
                writeStatus();
                out["reward"] = "skill";
                out["skill"] = sw5e::canonicalSkillName(sidx);
                return "";
            }
            int val = 0;
            if (!parseInt(args[4], val) || val < 1 || val > 2) {
                return "coopsandbox destiny reward: delta must be 1 or 2";
            }
            if (what == "all_saves") {
                st.allSavesBonus = std::clamp(val, 1, 2);
                hostApplyDestinyToGuest(playerKey, creature.get(), guestRec);
                syncClientOut();
                writeStatus();
                out["reward"] = "all_saves";
                out["delta"] = val;
                return "";
            }
            Ability ab = Ability::Strength;
            if (what == "str" || what == "strength") {
                ab = Ability::Strength;
            } else if (what == "dex" || what == "dexterity") {
                ab = Ability::Dexterity;
            } else if (what == "con" || what == "constitution") {
                ab = Ability::Constitution;
            } else if (what == "int" || what == "intelligence") {
                ab = Ability::Intelligence;
            } else if (what == "wis" || what == "wisdom") {
                ab = Ability::Wisdom;
            } else if (what == "cha" || what == "charisma") {
                ab = Ability::Charisma;
            } else {
                return "coopsandbox destiny reward: unknown reward '" + args[3] + "'";
            }
            if (creature && creature->isRuntimeLive()) {
                int cur = creature->attributes().getAbilityScore(ab);
                int next = std::min(38, cur + val);
                creature->attributes().setAbilityScore(ab, next);
                if (guestRec) {
                    writeAttributes(creature->attributes(), *guestRec);
                }
            } else if (guestRec) {
                int idx = static_cast<int>(ab);
                guestRec->abilities[idx] = static_cast<uint8_t>(std::min(38, static_cast<int>(guestRec->abilities[idx]) + val));
            }
            hostApplyDestinyToGuest(playerKey, creature.get(), guestRec);
            syncClientOut();
            writeStatus();
            out["reward"] = what;
            out["delta"] = val;
            return "";
        }

        if (args.size() < 5) {
            return "Usage: coopsandbox destiny <who> <point 0|1> <enemy 0|1> <final 0|1>";
        }
        int pt = 0, en = 0, fn = 0;
        if (!parseInt(args[2], pt) || (pt != 0 && pt != 1) ||
            !parseInt(args[3], en) || (en != 0 && en != 1) ||
            !parseInt(args[4], fn) || (fn != 0 && fn != 1)) {
            return "coopsandbox destiny: expected 0 or 1 flags";
        }
        auto &st = _destinyState[playerKey];
        st.configured = true;
        st.point = (pt == 1);
        st.enemyPoint = (en == 1);
        st.finalActive = (fn == 1);
        hostApplyDestinyToGuest(playerKey, creature.get(), guestRec);
        syncClientOut();
        writeStatus();
        return "";
    }

    if (op == "party") {
        if (args.size() < 2) {
            return "Usage: coopsandbox party <set|clear|clear_all> ...";
        }
        std::string sub = boost::to_lower_copy(args[1]);
        auto &reputes = _game.services().game.reputes;
        if (sub == "clear_all") {
            reputes.clearAllCustomParties();
            out["ok"] = true;
            return "";
        }
        if (sub == "clear") {
            if (args.size() < 3) {
                return "Usage: coopsandbox party clear <who>";
            }
            auto *client = findClient(args[2]);
            if (!client || !client->guestId) {
                return "no such player";
            }
            reputes.setCustomParty(client->guestId, 0);
            reputes.clearPvpHostilityFor(client->guestId);
            out["ok"] = true;
            out["player"] = client->name;
            out["party_id"] = 0;
            return "";
        }
        if (sub == "set") {
            if (args.size() < 4) {
                return "Usage: coopsandbox party set <party_id> <who1> [who2 ...]";
            }
            int pidInt = 0;
            if (!parseInt(args[2], pidInt) || pidInt < 0) {
                return "coopsandbox party set: invalid party_id";
            }
            boost::json::array updated;
            for (size_t i = 3; i < args.size(); ++i) {
                auto *client = findClient(args[i]);
                if (!client || !client->guestId) {
                    continue;
                }
                reputes.setPvpGuest(client->guestId, true);
                reputes.setCustomParty(client->guestId, static_cast<uint32_t>(pidInt));
                updated.push_back(boost::json::value(client->name));
            }
            out["ok"] = true;
            out["party_id"] = pidInt;
            out["members"] = std::move(updated);
            return "";
        }
        return "Usage: coopsandbox party <set|clear|clear_all> ...";
    }

    if (op == "pvp") {
        if (args.size() < 2) {
            return "Usage: coopsandbox pvp <sanctuary|ffa|align|order|rival|contest|grace|hostile|peace|status> ...";
        }
        std::string sub = boost::to_lower_copy(args[1]);
        auto &reputes = _game.services().game.reputes;
        auto parsePvpOrder = [](const std::string &raw, PvpOrder &outOrd) -> bool {
            std::string s = boost::to_lower_copy(boost::trim_copy(raw));
            if (s == "none" || s == "0") { outOrd = PvpOrder::None; return true; }
            if (s == "jedi" || s == "jedi_order") { outOrd = PvpOrder::Jedi; return true; }
            if (s == "sith" || s == "sith_academy") { outOrd = PvpOrder::Sith; return true; }
            if (s == "hidden_beks" || s == "beks") { outOrd = PvpOrder::HiddenBeks; return true; }
            if (s == "black_vulkars" || s == "vulkars") { outOrd = PvpOrder::BlackVulkars; return true; }
            if (s == "the_exchange" || s == "exchange") { outOrd = PvpOrder::TheExchange; return true; }
            if (s == "hunters_lodge" || s == "hunters") { outOrd = PvpOrder::HuntersLodge; return true; }
            if (s == "czerka_corp" || s == "czerka") { outOrd = PvpOrder::CzerkaCorp; return true; }
            if (s == "sand_people" || s == "tuskens") { outOrd = PvpOrder::SandPeople; return true; }
            if (s == "wookiee_resistance" || s == "wookiees") { outOrd = PvpOrder::WookieeResistance; return true; }
            if (s == "genoharadan") { outOrd = PvpOrder::GenoHaradan; return true; }
            if (s == "republic_fleet" || s == "republic") { outOrd = PvpOrder::RepublicFleet; return true; }
            if (s == "mandalorians" || s == "mandalorian") { outOrd = PvpOrder::Mandalorians; return true; }
            return false;
        };
        auto orderStr = [](PvpOrder o) -> std::string {
            switch (o) {
            case PvpOrder::Jedi: return "jedi";
            case PvpOrder::Sith: return "sith";
            case PvpOrder::HiddenBeks: return "hidden_beks";
            case PvpOrder::BlackVulkars: return "black_vulkars";
            case PvpOrder::TheExchange: return "the_exchange";
            case PvpOrder::HuntersLodge: return "hunters_lodge";
            case PvpOrder::CzerkaCorp: return "czerka_corp";
            case PvpOrder::SandPeople: return "sand_people";
            case PvpOrder::WookieeResistance: return "wookiee_resistance";
            case PvpOrder::GenoHaradan: return "genoharadan";
            case PvpOrder::RepublicFleet: return "republic_fleet";
            case PvpOrder::Mandalorians: return "mandalorians";
            default: return "none";
            }
        };
        if (sub == "status") {
            boost::json::array arr;
            for (const auto &[connection, client] : _clients) {
                if (!client.guestId) {
                    continue;
                }
                auto creature = _game.getObjectById<Creature>(client.guestId);
                auto rec = _guests.find(client.name);
                boost::json::object row;
                row["client_id"] = client.clientId;
                row["id"] = client.guestId;
                row["name"] = client.name;
                row["party_id"] = reputes.customPartyOf(client.guestId);
                row["good_evil"] = creature ? creature->goodEvil() : (rec != _guests.end() ? static_cast<int>(rec->second.goodEvil) : 50);
                row["sanctuary"] = reputes.isSanctuaryProtected(client.guestId);
                row["ffa"] = reputes.isFfaPvp(client.guestId);
                row["align_pvp"] = reputes.isAlignPvp(client.guestId);
                row["order"] = orderStr(reputes.pvpOrderOf(client.guestId));
                row["contestant"] = reputes.isBeaconContestant(client.guestId);
                row["grace"] = reputes.isPvpGraceProtected(client.guestId);
                arr.push_back(std::move(row));
            }
            out["ok"] = true;
            out["guests"] = std::move(arr);
            return "";
        }
        if (sub == "sanctuary" || sub == "ffa" || sub == "align" || sub == "contest") {
            if (args.size() < 4) {
                return "Usage: coopsandbox pvp " + sub + " <who> <0|1>";
            }
            auto *client = findClient(args[2]);
            if (!client || !client->guestId) {
                return "no such player";
            }
            bool on = args[3] != "0";
            reputes.setPvpGuest(client->guestId, true);
            if (sub == "sanctuary") {
                reputes.setSanctuaryProtected(client->guestId, on);
            } else if (sub == "align") {
                reputes.setAlignPvp(client->guestId, on);
            } else if (sub == "contest") {
                reputes.setBeaconContestant(client->guestId, on);
                if (on) {
                    reputes.clearPvpGrace(client->guestId);
                }
            } else {
                reputes.setFfaPvp(client->guestId, on);
            }
            out["ok"] = true;
            out["player"] = client->name;
            out[sub] = on;
            return "";
        }
        if (sub == "order") {
            if (args.size() < 4) {
                return "Usage: coopsandbox pvp order <who> <faction_order>";
            }
            auto *client = findClient(args[2]);
            if (!client || !client->guestId) {
                return "no such player";
            }
            PvpOrder ord = PvpOrder::None;
            if (!parsePvpOrder(args[3], ord)) {
                return "Usage: coopsandbox pvp order <who> <none|jedi|sith|faction_id>";
            }
            reputes.setPvpGuest(client->guestId, true);
            reputes.setPvpOrder(client->guestId, ord);
            out["ok"] = true;
            out["player"] = client->name;
            out["order"] = orderStr(ord);
            return "";
        }
        if (sub == "rival") {
            if (args.size() >= 3 && boost::iequals(args[2], "clear")) {
                reputes.clearOrderRivals();
                out["ok"] = true;
                out["cleared"] = true;
                return "";
            }
            if (args.size() < 5) {
                return "Usage: coopsandbox pvp rival <orderA> <orderB> <0|1> | clear";
            }
            PvpOrder oa = PvpOrder::None;
            PvpOrder ob = PvpOrder::None;
            if (!parsePvpOrder(args[2], oa) || !parsePvpOrder(args[3], ob) || oa == PvpOrder::None || ob == PvpOrder::None) {
                return "coopsandbox pvp rival: invalid faction order";
            }
            bool on = args[4] != "0";
            reputes.setOrderRival(oa, ob, on);
            out["ok"] = true;
            out["order_a"] = orderStr(oa);
            out["order_b"] = orderStr(ob);
            out["rival"] = on;
            return "";
        }
        if (sub == "grace") {
            if (args.size() < 4) {
                return "Usage: coopsandbox pvp grace <who> <seconds>";
            }
            auto *client = findClient(args[2]);
            if (!client || !client->guestId) {
                return "no such player";
            }
            float sec = 0.0f;
            if (!parseFloat(args[3], sec) || !std::isfinite(sec) || sec < 0.0f) {
                return "coopsandbox pvp grace: invalid seconds";
            }
            reputes.setPvpGuest(client->guestId, true);
            reputes.setPvpGraceSeconds(client->guestId, static_cast<double>(sec));
            out["ok"] = true;
            out["player"] = client->name;
            out["grace"] = reputes.isPvpGraceProtected(client->guestId);
            return "";
        }
        if (sub == "hostile") {
            if (args.size() < 4) {
                return "Usage: coopsandbox pvp hostile <whoA> <whoB>";
            }
            auto *cA = findClient(args[2]);
            auto *cB = findClient(args[3]);
            if (!cA || !cA->guestId || !cB || !cB->guestId) {
                return "no such player";
            }
            reputes.triggerPartyPvp(cA->guestId, cB->guestId);
            out["ok"] = true;
            return "";
        }
        if (sub == "peace") {
            if (args.size() < 3 || boost::iequals(args[2], "all")) {
                reputes.clearAllPvpHostility();
                out["ok"] = true;
                out["cleared"] = "all";
                return "";
            }
            auto *client = findClient(args[2]);
            if (!client || !client->guestId) {
                return "no such player";
            }
            reputes.clearPvpHostilityFor(client->guestId);
            out["ok"] = true;
            out["cleared"] = client->name;
            return "";
        }
        return "Usage: coopsandbox pvp <sanctuary|ffa|align|order|rival|contest|grace|hostile|peace|status> ...";
    }

    if (op == "npc_order") {
        if (args.size() < 3) {
            return "Usage: coopsandbox npc_order <npc_id> <order>";
        }
        int objIdInt = 0;
        if (!parseInt(args[1], objIdInt) || objIdInt <= 0) {
            return "coopsandbox npc_order: invalid npc id";
        }
        auto creature = _game.getObjectById<Creature>(static_cast<uint32_t>(objIdInt));
        if (!creature || !creature->isRuntimeLive()) {
            return "no such creature";
        }
        std::string s = boost::to_lower_copy(boost::trim_copy(args[2]));
        PvpOrder ord = PvpOrder::None;
        if (s == "none" || s == "0") ord = PvpOrder::None;
        else if (s == "jedi" || s == "jedi_order") ord = PvpOrder::Jedi;
        else if (s == "sith" || s == "sith_academy") ord = PvpOrder::Sith;
        else if (s == "hidden_beks" || s == "beks") ord = PvpOrder::HiddenBeks;
        else if (s == "black_vulkars" || s == "vulkars") ord = PvpOrder::BlackVulkars;
        else if (s == "the_exchange" || s == "exchange") ord = PvpOrder::TheExchange;
        else if (s == "hunters_lodge" || s == "hunters") ord = PvpOrder::HuntersLodge;
        else if (s == "czerka_corp" || s == "czerka") ord = PvpOrder::CzerkaCorp;
        else if (s == "sand_people" || s == "tuskens") ord = PvpOrder::SandPeople;
        else if (s == "wookiee_resistance" || s == "wookiees") ord = PvpOrder::WookieeResistance;
        else if (s == "genoharadan") ord = PvpOrder::GenoHaradan;
        else if (s == "republic_fleet" || s == "republic") ord = PvpOrder::RepublicFleet;
        else if (s == "mandalorians" || s == "mandalorian") ord = PvpOrder::Mandalorians;
        else return "coopsandbox npc_order: invalid faction order";

        creature->setFaction(Faction::Neutral);
        _game.services().game.reputes.setGarrisonOrder(creature->id(), ord);
        out["ok"] = true;
        out["id"] = creature->id();
        out["order"] = s;
        return "";
    }

    if (op == "safe_point") {
        if (args.size() < 4) {
            return "Usage: coopsandbox safe_point <x> <y> <z> [min_clearance]";
        }
        auto area = _game.module() ? _game.module()->area() : nullptr;
        if (!area) {
            return "no active area";
        }
        float x = 0.0f, y = 0.0f, z = 0.0f, clearance = 0.75f;
        if (!parseFloat(args[1], x) || !parseFloat(args[2], y) || !parseFloat(args[3], z)) {
            return "coopsandbox safe_point: invalid coordinates";
        }
        if (args.size() >= 5 && !parseFloat(args[4], clearance)) {
            return "coopsandbox safe_point: invalid clearance";
        }
        glm::vec3 safe = area->findSafeWalkmeshPoint(glm::vec3(x, y, z), clearance, 14.0f, nullptr);
        out["ok"] = true;
        out["x"] = safe.x;
        out["y"] = safe.y;
        out["z"] = safe.z;
        out["clearance"] = area->measureWallClearance(safe, 2.0f, nullptr);
        out["on_walkmesh"] = static_cast<bool>(area->walkablePointAt(safe));
        return "";
    }

    if (op == "saber") {
        if (args.size() < 3) {
            return "Usage: coopsandbox saber <id|player> <on|off|flourish>";
        }
        std::shared_ptr<Creature> creature;
        int oid = 0;
        if (parseInt(args[1], oid) && oid > 0) {
            creature = _game.getObjectById<Creature>(static_cast<uint32_t>(oid));
        } else if (auto *client = findClient(args[1]); client && client->guestId) {
            creature = _game.getObjectById<Creature>(client->guestId);
        }
        if (!creature || !creature->isRuntimeLive()) {
            return "no such creature";
        }
        std::string mode = boost::to_lower_copy(args[2]);
        if (mode == "on") {
            creature->setLightsabersPowered(true, true);
        } else if (mode == "off") {
            creature->setLightsabersPowered(false, true);
        } else if (mode == "flourish") {
            creature->flourishLightsaber();
        } else {
            return "coopsandbox saber: expected on|off|flourish";
        }
        out["ok"] = true;
        out["id"] = creature->id();
        out["powered"] = creature->areLightsabersPowered();
        return "";
    }

    if (op == "vfx") {
        if (args.size() < 3) {
            return "Usage: coopsandbox vfx <row> <target_id|player> [source_id|player]";
        }
        int row = -1;
        if (!parseInt(args[1], row) || row < 0) {
            return "coopsandbox vfx: invalid visualeffects row";
        }
        auto resolveObj = [&](const std::string &tok) -> std::shared_ptr<Object> {
            int oid = 0;
            if (parseInt(tok, oid) && oid > 0) {
                return _game.getObjectById(static_cast<uint32_t>(oid));
            }
            if (auto *client = findClient(tok); client && client->guestId) {
                return _game.getObjectById(client->guestId);
            }
            return nullptr;
        };
        auto target = resolveObj(args[2]);
        if (!target || !target->isRuntimeLive()) {
            return "no such target";
        }
        auto desc = _game._services.game.visualEffects.get(row);
        if (!desc || !*desc) {
            return "coopsandbox vfx: unknown visualeffects row";
        }
        if (args.size() >= 4) {
            auto source = resolveObj(args[3]);
            auto req = std::make_shared<VisualEffectPresenter::Request>();
            req->desc = *desc;
            req->targetId = target->id();
            req->location = target->position();
            req->facing = target->getFacing();
            if (source) {
                req->sourceId = source->id();
                req->sourceBodyNode = 0;
            }
            onVisualEffectBegin(req);
            _game.visualEffectPresenter().begin(std::move(req));
        } else {
            hitvisuals::presentOn(_game, _game._services, row, *target);
        }
        out["ok"] = true;
        out["row"] = row;
        out["target_id"] = target->id();
        return "";
    }

    if (op == "inspect_sabers") {
        auto area = _game.module() ? _game.module()->area() : nullptr;
        if (!area) {
            return "no active area";
        }
        boost::json::array arr;
        for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
            auto *creature = dynamic_cast<Creature *>(obj.get());
            if (!creature || creature->isDead()) {
                continue;
            }
            std::string bladeAnim = "none";
            if (auto body = std::dynamic_pointer_cast<scene::ModelSceneNode>(creature->sceneNode())) {
                for (const char *hook : {"rhand", "lhand"}) {
                    if (auto *w = dynamic_cast<scene::ModelSceneNode *>(body->getAttachment(hook))) {
                        if (w->model().classification() == graphics::MdlClassification::lightsaber) {
                            bladeAnim = w->activeAnimationName();
                            break;
                        }
                    }
                }
            }
            boost::json::object item;
            item["id"] = creature->id();
            item["tag"] = creature->tag();
            item["name"] = creature->name();
            item["saber_powered"] = creature->areLightsabersPowered();
            item["in_combat"] = creature->isInCombat();
            item["blade_anim"] = bladeAnim;
            item["on_walkmesh"] = static_cast<bool>(area->walkablePointAt(creature->position()));
            item["wall_clearance"] = area->measureWallClearance(creature->position(), 2.0f, creature);
            item["x"] = creature->position().x;
            item["y"] = creature->position().y;
            item["z"] = creature->position().z;
            arr.push_back(std::move(item));
        }
        out["ok"] = true;
        out["creatures"] = std::move(arr);
        return "";
    }

    if (op == "gear2") {
        if (args.size() < 2) {
            return "Usage: coopsandbox gear2 <who> [save <fort|ref|will> <dc> [vs_type] | damage <amount> <type> | unequip_body | equip_body [resref] | equip_implant <craft_id>]";
        }
        std::shared_ptr<Creature> creature;
        std::string err;
        if (!resolveCreatureArg(args[1], creature, err, op) || !creature->isRuntimeLive()) {
            return err.empty() ? "no such creature" : err;
        }
        HostClient *owner = findClient(args[1]);
        if (!owner) {
            for (auto &[connId, c] : _clients) {
                (void)connId;
                if (c.guestId == creature->id()) {
                    owner = &c;
                    break;
                }
            }
        }
        auto syncOwner = [&]() {
            if (!owner) {
                return;
            }
            owner->sheetSent.clear();
            owner->inventorySent.clear();
            owner->guestSent.clear();
            hostSyncGuest(*owner, true);
            hostSendGuestInventory(*owner);
            hostSendSheets();
        };
        auto takeSingleFromBag = [&](const std::shared_ptr<Item> &found) -> std::shared_ptr<Item> {
            bool last = false;
            if (!creature->removeItem(found, last)) {
                return nullptr;
            }
            if (last) {
                return found;
            }
            auto single = _game.newItem();
            single->clone(*found);
            single->setStackSize(1);
            return single;
        };
        std::string action = args.size() >= 3 ? boost::to_lower_copy(boost::trim_copy(args[2])) : "";
        if (!action.empty() && creature->isDead()) {
            return "coopsandbox gear2: creature is dead";
        }
        if (action == "save") {
            if (args.size() < 5) {
                return "Usage: coopsandbox gear2 <who> save <fort|ref|will> <dc> [vs_type]";
            }
            std::string saveStr = boost::to_lower_copy(boost::trim_copy(args[3]));
            int saveIdx = (saveStr == "fort" || saveStr == "fortitude") ? 1
                        : (saveStr == "ref" || saveStr == "reflex")     ? 2
                        : (saveStr == "will")                           ? 3
                                                                        : 0;
            int dc = 0;
            if (saveIdx == 0 || !parseInt(args[4], dc) || dc < -100 || dc > 500) {
                return "coopsandbox gear2 save: invalid save type or dc";
            }
            SavingThrowType svType = SavingThrowType::All;
            if (args.size() >= 6) {
                std::string rawType = boost::to_lower_copy(boost::trim_copy(args[5]));
                ParsedSaveSubtype parsed = parseSaveSubtype(rawType);
                if (!parsed.valid || !parsed.byType) {
                    parsed = parseSaveSubtype("vs_" + rawType);
                }
                if (!parsed.valid || !parsed.byType) {
                    return "coopsandbox gear2 save: invalid saving throw type '" + args[5] + "'";
                }
                svType = static_cast<SavingThrowType>(parsed.subtype);
            }
            bool saved = false;
            try {
                saved = creature->rollSavingThrow(saveIdx, dc, svType);
            } catch (const std::logic_error &e) {
                return std::string("coopsandbox gear2 save: ") + e.what();
            }
            out["save_result"] = saved;
        } else if (action == "damage") {
            if (args.size() < 5) {
                return "Usage: coopsandbox gear2 <who> damage <amount> <type>";
            }
            int amount = 0;
            if (!parseInt(args[3], amount) || amount <= 0 || amount > 10000) {
                return "coopsandbox gear2 damage: invalid amount";
            }
            std::string rawDmg = boost::to_lower_copy(boost::trim_copy(args[4]));
            DamageType dmgType = DamageType::Universal;
            if (rawDmg == "physical") {
                dmgType = DamageType::Physical;
            } else if (rawDmg == "bludgeoning") {
                dmgType = DamageType::Bludgeoning;
            } else if (rawDmg == "piercing") {
                dmgType = DamageType::Piercing;
            } else if (rawDmg == "slashing") {
                dmgType = DamageType::Slashing;
            } else if (rawDmg == "energy") {
                dmgType = DamageType::Blaster;
            } else if (rawDmg != "universal") {
                const auto &dtMap = gearCheckDamageTypes();
                auto it = dtMap.find(rawDmg);
                if (it == dtMap.end()) {
                    return "coopsandbox gear2 damage: unknown type '" + args[4] + "'";
                }
                dmgType = it->second;
            }
            int hpBefore = creature->currentHitPoints();
            creature->applyEffect(
                std::make_shared<DamageEffect>(amount, dmgType, DamagePower::Normal),
                DurationType::Instant);
            out["damage_dealt"] = hpBefore - creature->currentHitPoints();
        } else if (action == "unequip_body") {
            auto body = creature->getEquippedItem(InventorySlots::body);
            bool unequipped = body && creature->moveEquippedItemTo(body, *creature);
            creature->refreshEquippedItems();
            syncOwner();
            out["unequipped_body"] = unequipped;
        } else if (action == "equip_body") {
            if (creature->getEquippedItem(InventorySlots::body)) {
                return "coopsandbox gear2 equip_body: body slot already occupied";
            }
            std::string wantRes = args.size() >= 4 ? boost::to_lower_copy(boost::trim_copy(args[3])) : "";
            std::shared_ptr<Item> found;
            for (const auto &it : creature->items()) {
                if (!it || !it->isEquippable(InventorySlots::body)) {
                    continue;
                }
                if (getItemUseRestriction(*creature, *it) != EquipmentCandidateReason::None) {
                    continue;
                }
                if (wantRes.empty() || boost::iequals(it->blueprintResRef(), wantRes)) {
                    found = it;
                    break;
                }
            }
            if (!found) {
                return "coopsandbox gear2 equip_body: matching wearable body item not in inventory";
            }
            auto toEquip = takeSingleFromBag(found);
            if (!toEquip || !creature->equip(InventorySlots::body, toEquip)) {
                if (toEquip) {
                    creature->addItem(toEquip);
                }
                return "coopsandbox gear2 equip_body: equip failed";
            }
            creature->refreshEquippedItems();
            syncOwner();
            out["equipped_body"] = true;
        } else if (action == "equip_implant") {
            if (args.size() < 4) {
                return "Usage: coopsandbox gear2 <who> equip_implant <craft_id>";
            }
            std::string wantCid = boost::trim_copy(args[3]);
            if (wantCid.empty()) {
                return "coopsandbox gear2 equip_implant: craft_id required";
            }
            auto curImp = creature->getEquippedItem(InventorySlots::implant);
            if (curImp && boost::iequals(curImp->craftId(), wantCid)) {
                out["equipped_implant"] = true;
            } else {
                std::shared_ptr<Item> found;
                for (const auto &it : creature->items()) {
                    if (it && boost::iequals(it->craftId(), wantCid)) {
                        found = it;
                        break;
                    }
                }
                if (!found) {
                    return "coopsandbox gear2 equip_implant: craft_id not in inventory";
                }
                if (!found->isEquippable(InventorySlots::implant) ||
                    getItemUseRestriction(*creature, *found) != EquipmentCandidateReason::None) {
                    return "coopsandbox gear2 equip_implant: missing required Implant feat or slot incompatible";
                }
                auto toEquip = takeSingleFromBag(found);
                if (!toEquip) {
                    return "coopsandbox gear2 equip_implant: item unavailable";
                }
                const bool ok = curImp
                    ? creature->replaceEquipment(InventorySlots::implant, toEquip, *creature)
                    : creature->equip(InventorySlots::implant, toEquip);
                if (!ok) {
                    creature->addItem(toEquip);
                    return "coopsandbox gear2 equip_implant: equip failed";
                }
                creature->refreshEquippedItems();
                syncOwner();
                out["equipped_implant"] = true;
            }
        } else if (!action.empty()) {
            return "coopsandbox gear2: unknown subcommand '" + action + "'";
        }

        auto edgeStr = [](sw5e::Edge e) -> const char * {
            return e == sw5e::Edge::Advantage ? "adv" : e == sw5e::Edge::Disadvantage ? "dis" : "none";
        };
        auto body = creature->getEquippedItem(InventorySlots::body);
        auto implant = creature->getEquippedItem(InventorySlots::implant);
        out["ok"] = true;
        out["id"] = creature->id();
        out["name"] = creature->name();
        out["defense"] = creature->getDefense();
        out["hp"] = creature->currentHitPoints();
        out["maxhp"] = creature->maxHitPoints();
        out["dead"] = creature->isDead();
        out["body_equipped"] = (body != nullptr);
        out["body_resref"] = body ? body->blueprintResRef() : "";
        out["implant_equipped"] = (implant != nullptr);
        out["implant_craft_id"] = implant ? implant->craftId() : "";
        out["implant_unarmoured_only"] = (implant && implant->isUnarmouredOnly());
        out["implant_suppressed"] = (implant && implant->isUnarmouredSuppressed());
        out["has_evasion"] = k2feats::hasEvasion([&](FeatType f) { return creature->hasEffectiveFeat(f); });
        out["save_edge_ion"] = edgeStr(creature->edgeFor(sw5e::RollKind::Save, nullptr, 2, SavingThrowType::Ion));
        out["save_edge_fort"] = edgeStr(creature->edgeFor(sw5e::RollKind::Save, nullptr, 1, SavingThrowType::None));
        out["save_edge_ref"] = edgeStr(creature->edgeFor(sw5e::RollKind::Save, nullptr, 2, SavingThrowType::None));
        out["save_edge_will"] = edgeStr(creature->edgeFor(sw5e::RollKind::Save, nullptr, 3, SavingThrowType::None));
        out["save_edge_force"] = edgeStr(creature->edgeFor(sw5e::RollKind::Save, nullptr, 3, SavingThrowType::ForcePower));
        return "";
    }

    if (op == "damage") {
        if (args.size() < 3) {
            return "Usage: coopsandbox damage <obj_id> <amount>";
        }
        int oid = 0, amount = 0;
        if (!parseInt(args[1], oid) || oid <= 0 || !parseInt(args[2], amount) || amount <= 0) {
            return "coopsandbox damage: invalid arguments";
        }
        auto creature = _game.getObjectById<Creature>(static_cast<uint32_t>(oid));
        if (!creature || !creature->isRuntimeLive()) {
            return "no such creature";
        }
        auto effect = std::make_shared<DamageEffect>(amount, DamageType::Universal, DamagePower::Normal);
        creature->applyEffect(std::move(effect), DurationType::Instant);
        out["ok"] = true;
        out["id"] = creature->id();
        out["hp"] = creature->currentHitPoints();
        out["maxhp"] = creature->maxHitPoints();
        out["dead"] = creature->isDead();
        return "";
    }

    if (op == "sethp") {
        if (args.size() < 3) {
            return "Usage: coopsandbox sethp <obj_id> <hp>";
        }
        int oid = 0, hpVal = 0;
        if (!parseInt(args[1], oid) || oid <= 0 || !parseInt(args[2], hpVal) || hpVal < 1) {
            return "coopsandbox sethp: invalid arguments";
        }
        auto creature = _game.getObjectById<Creature>(static_cast<uint32_t>(oid));
        if (!creature || !creature->isRuntimeLive()) {
            return "no such creature";
        }
        creature->setCurrentHitPoints(std::clamp(hpVal, 1, std::max(1, creature->maxHitPoints())) + creature->temporaryHitPoints());
        out["ok"] = true;
        out["id"] = creature->id();
        out["hp"] = creature->currentHitPoints();
        out["maxhp"] = creature->maxHitPoints();
        return "";
    }

    if (op == "sound") {
        // GUIDE-4 (#269): a sound at a place, heard by the players near it (a distant roar, a siren).
        if (args.size() < 6) {
            return "Usage: coopsandbox sound <resref> <x> <y> <z> <radius_m|0 for the whole area> [loudness_percent]";
        }
        std::string resRef(boost::to_lower_copy(args[1]));
        bool validName = !resRef.empty() && resRef.size() <= 16 &&
                         std::all_of(resRef.begin(), resRef.end(), [](char c) {
                             return std::isalnum(static_cast<unsigned char>(c)) || c == '_' || c == '-';
                         });
        float x = 0.0f, y = 0.0f, z = 0.0f, radius = 0.0f;
        int loudness = 100;
        auto number = [](const std::string &text, float &value) {
            try {
                size_t used = 0;
                value = std::stof(text, &used);
                return used == text.size() && std::isfinite(value);
            } catch (...) {
                return false;
            }
        };
        if (!validName || !number(args[2], x) || !number(args[3], y) || !number(args[4], z) ||
            !number(args[5], radius) || radius < 0.0f || radius > net::kMaxSoundRadius ||
            (args.size() >= 7 && (!parseInt(args[6], loudness) || loudness < 1 || loudness > 100))) {
            return "coopsandbox sound: invalid arguments";
        }
        if (!_game._services.resource.audioClips.get(resRef)) {
            return "coopsandbox sound: unknown sound";
        }
        glm::vec3 at(x, y, z);
        boost::json::array heard;
        for (auto &[connection, client] : _clients) {
            if (!client.guestId) {
                continue;
            }
            auto guest = _game.getObjectById(client.guestId);
            if (guest && (radius <= 0.0f || glm::distance(guest->position(), at) <= radius)) {
                heard.emplace_back(client.name);
            }
        }
        if (!_config.dedicated) {
            auto leader = _game.party().getLeader();
            if (leader && (radius <= 0.0f || glm::distance(leader->position(), at) <= radius)) {
                float gain = loudness / 100.0f;
                if (radius > 0.0f) {
                    gain *= 1.0f - 0.7f * glm::distance(leader->position(), at) / radius;
                }
                _game.playSoundCue("world", resRef, std::nullopt, audio::AudioType::Sound, false, gain);
            }
        }
        onSoundAt(resRef, at, radius, loudness);
        out["ok"] = true;
        out["sound"] = resRef;
        out["radius"] = radius;
        out["loudness"] = loudness;
        out["heard"] = std::move(heard);
        return "";
    }

    if (op == "npc_bark") {
        if (args.size() < 6) {
            return "Usage: coopsandbox npc_bark <obj_id> <sound_entry> <style> <duration> <text...>";
        }
        int oid = 0, soundEntry = -1, style = 0;
        float duration = 4.0f;
        if (!parseInt(args[1], oid) || oid <= 0 || !parseInt(args[2], soundEntry) ||
            !parseInt(args[3], style) || !parseFloat(args[4], duration)) {
            return "coopsandbox npc_bark: invalid arguments";
        }
        std::string text;
        for (size_t i = 5; i < args.size(); ++i) {
            if (i > 5) {
                text += ' ';
            }
            text += args[i];
        }
        auto creature = _game.getObjectById<Creature>(static_cast<uint32_t>(oid));
        if (!creature || !creature->isRuntimeLive()) {
            return "no such creature";
        }
        hostBroadcastCreatureBark(creature->id(), soundEntry, style, duration, text);
        out["ok"] = true;
        out["id"] = creature->id();
        out["soundEntry"] = soundEntry;
        out["style"] = style;
        return "";
    }

    if (op == "inspect_barks") {
        out["ok"] = true;
        out["barksReceived"] = _creatureBarksReceived;
        out["activeSpeechCount"] = _game.floatingText().activeSpeechCount();
        out["activeSpeech"] = boost::json::parse(_game.floatingText().activeSpeechJson());
        return "";
    }

    if (op == "set_time") {
        if (args.size() < 2) {
            return "Usage: coopsandbox set_time <hour> [cycle_sec] [enabled]";
        }
        float hour = 12.0f;
        if (!parseFloat(args[1], hour)) {
            return "coopsandbox set_time: invalid hour";
        }
        float cycleSec = _game.options().graphics.dayNightCycleSeconds;
        if (args.size() >= 3) {
            parseFloat(args[2], cycleSec);
        }
        bool enabled = _game.options().graphics.dayNightCycle;
        if (args.size() >= 4) {
            int flag = 1;
            if (parseInt(args[3], flag)) {
                enabled = (flag != 0);
            }
        }
        hostBroadcastWorldClock(hour, cycleSec, enabled);
        out["ok"] = true;
        out["hour"] = _game.options().graphics.dayNightHour;
        out["cycleSeconds"] = _game.options().graphics.dayNightCycleSeconds;
        out["enabled"] = _game.options().graphics.dayNightCycle;
        return "";
    }

    if (op == "stage_restart" || op == "cancel_restart") {
        const bool stage = op == "stage_restart";
        if (!_config.dedicated || args.size() < (stage ? 3u : 2u) || args[1].size() != 32 ||
            args[1].find_first_not_of("0123456789abcdef") != std::string::npos) {
            return "Expected dedicated restart request and attempt ID";
        }
        if (_restartingServer && (stage || _pendingRestartId != args[1])) {
            return "Another restart is already pending";
        }
        if (_restartingServer || stage) {
            _restartingServer = stage;
            _pendingRestartId = stage ? args[1] : "";
            _restartByePayload.clear();
            if (stage) {
                std::string reason = args[2];
                for (size_t i = 3; i < args.size(); ++i) {
                    reason += " " + args[i];
                }
                std::replace(reason.begin(), reason.end(), '|', '/');
                _restartByePayload = "server_restarting:180|" + reason.substr(0, 140);
            }
            const auto flags = hostSessionFlagsPayload() + (stage ? "|stage=" : "|cancel=") + args[1];
            for (auto &[connection, client] : _clients) {
                if (client.welcomed) {
                    hostNotice(client, NoticeKind::SessionFlags, flags);
                }
            }
        }
        out["ok"] = true;
        out["restartPending"] = _restartingServer;
        out["attempt"] = args[1];
        return "";
    }

    if (op == "prepare_restart") {
        int eta = 180;
        if (args.size() >= 2) {
            parseInt(args[1], eta);
        }
        std::string reason;
        for (size_t i = 2; i < args.size(); ++i) {
            if (i > 2) {
                reason += ' ';
            }
            reason += args[i];
        }
        prepareForServerRestart(eta, reason);
        out["ok"] = true;
        out["eta"] = std::clamp(eta, 5, 600);
        out["reason"] = reason;
        return "";
    }

    if (op == "vault_mode") {
        if (args.size() < 2) {
            return "Usage: coopsandbox vault_mode <0|1>";
        }
        int flag = 1;
        if (!parseInt(args[1], flag)) {
            return "coopsandbox vault_mode: invalid flag";
        }
        _authoritativeVault = (flag != 0);
        if (flag != 0) {
            _sandboxHostActive = true;
            syncNoStoryState();
        }
        out["ok"] = true;
        out["strict"] = _authoritativeVault;
        out["vaultArrival"] = true;
        return "";
    }

    if (op == "vault_export") {
        std::string filter = args.size() >= 2 ? args[1] : std::string();
        for (auto &[connection, client] : _clients) {
            if (!client.welcomed || !client.guestReceived) {
                continue;
            }
            if (!filter.empty() && !boost::iequals(client.name, filter) && std::to_string(client.clientId) != filter) {
                continue;
            }
            hostSyncGuest(client, false);
        }
        boost::json::array playersOut;
        for (const auto &[pname, grecord] : _guests) {
            if (!filter.empty() && !boost::iequals(pname, filter)) {
                continue;
            }
            uint64_t tok = 0;
            if (auto oit = _guestOwners.find(pname); oit != _guestOwners.end()) {
                tok = oit->second;
            }
            for (const auto &[connection, client] : _clients) {
                if (client.welcomed && client.name == pname && client.rejoinToken) {
                    tok = client.rejoinToken;
                    break;
                }
            }
            auto raw = encode(grecord);
            boost::json::object entry;
            entry["name"] = pname;
            entry["token"] = std::to_string(tok);
            entry["b64"] = encodeBase64(std::string(raw.begin(), raw.end()));
            playersOut.push_back(std::move(entry));
        }
        out["ok"] = true;
        out["players"] = std::move(playersOut);
        return "";
    }

    const bool arrival = op == "vault_arrive";
    if (arrival || op == "vault_import") {
        if (arrival && (args.size() != 5 || args[4].size() > 48 * 1024)) {
            return "coopsandbox vault_arrive: missing or oversized roster";
        }
        if (args.size() < 4) {
            return "Usage: coopsandbox vault_import <player_name> <token_u64> <b64>";
        }
        const std::string &pname = args[1];
        if (pname.empty() || pname.size() > 32) {
            return "coopsandbox vault_import: invalid player_name";
        }
        uint64_t tok = 0;
        try {
            size_t idx = 0;
            tok = std::stoull(args[2], &idx);
            if (idx != args[2].size()) {
                return "coopsandbox vault_import: invalid token";
            }
        } catch (const std::exception &) {
            return "coopsandbox vault_import: invalid token";
        }
        std::string decodedStr;
        try {
            decodedStr = decodeBase64(args[3]);
        } catch (const std::exception &e) {
            return std::string("coopsandbox vault_import: ") + e.what();
        }
        std::vector<uint8_t> raw(decodedStr.begin(), decodedStr.end());
        GuestCharacter g;
        if (!decode(raw, g)) {
            return "coopsandbox vault_import: malformed guest record";
        }
        auto why = hostCheckGuest(g, /*trustedVault=*/true);
        if (!why.empty()) {
            return "coopsandbox vault_import: " + why;
        }
        if (arrival) {
            if (!tok || args[2] != std::to_string(tok) || boost::trim_copy(g.name).empty()) {
                return "coopsandbox vault_arrive: incomplete identity";
            }
            // Match the exact statusJson() identities that Python checked with Unicode
            // case folding. Never accept even an unrelated roster change without retry.
            boost::json::array roster;
            for (const auto &[connection, client] : _clients) {
                if (boost::iequals(boost::trim_copy(client.name), boost::trim_copy(pname)) ||
                    client.rejoinToken == tok) {
                    return "coopsandbox vault_arrive: connection occupied";
                }
                boost::json::value character = nullptr;
                if (client.guestReceived) {
                    auto live = _guests.find(client.name);
                    if (live == _guests.end() || boost::trim_copy(live->second.name).empty() ||
                        boost::iequals(boost::trim_copy(live->second.name), boost::trim_copy(g.name))) {
                        return "coopsandbox vault_arrive: character occupied or unavailable";
                    }
                    character = live->second.name;
                }
                roster.push_back(boost::json::array {client.clientId, client.name, character});
            }
            try {
                const auto expected = boost::json::parse(decodeBase64(args[4]));
                if (expected != boost::json::array {g.name, roster}) {
                    return "coopsandbox vault_arrive: character or roster changed";
                }
            } catch (const std::exception &) {
                return "coopsandbox vault_arrive: invalid roster";
            }
        }
        auto eraseCaseVariants = [](auto &map, const std::string &canonical) {
            for (auto it = map.begin(); it != map.end();) {
                if (boost::iequals(it->first, canonical) && it->first != canonical) {
                    it = map.erase(it);
                } else {
                    ++it;
                }
            }
        };
        eraseCaseVariants(_guests, pname);
        eraseCaseVariants(_unloadedGuestItems, pname);
        eraseCaseVariants(_guestOwners, pname);
        _destinyState.erase(boost::to_lower_copy(pname));
        _guests[pname] = std::move(g);
        _unloadedGuestItems.erase(pname);
        _guestOwners[pname] = tok;
        if (tok != 0) {
            constexpr size_t kMaxVaultRejoinTokens = 256;
            if (_rejoinTokens.size() >= kMaxVaultRejoinTokens && !_rejoinTokens.count(tok)) {
                for (auto it = _rejoinTokenOrder.begin(); it != _rejoinTokenOrder.end(); ++it) {
                    uint64_t oldest = *it;
                    bool inUse = std::any_of(_clients.begin(), _clients.end(), [&](const auto &e) {
                        return e.second.welcomed && e.second.rejoinToken == oldest;
                    });
                    if (!inUse) {
                        _rejoinTokens.erase(oldest);
                        _rejoinTokenOrder.erase(it);
                        break;
                    }
                }
            }
            if (!_rejoinTokens.count(tok)) {
                _rejoinTokenOrder.push_back(tok);
            }
            _rejoinTokens[tok] = RejoinToken {pname, true};
        }
        out["ok"] = true;
        out["name"] = pname;
        out["token"] = std::to_string(tok);
        if (arrival) {
            out["arrived"] = true;
            out["character"] = _guests.at(pname).name;
        }
        return "";
    }

    auto spawnSandboxPlaceable = [&](uint32_t phaseId, size_t argOffset, boost::json::object &outObj) -> std::string {
        if (args.size() < argOffset + 8) {
            return argOffset == 3u
                       ? "Usage: coopsandbox phase spawn_placeable <phase_id> <appearance> <tag> <role> <x> <y> <z> <facing> <name...>"
                       : "Usage: coopsandbox spawn_placeable <appearance> <tag> <role> <x> <y> <z> <facing> <name...>";
        }
        auto module = _game.module();
        auto area = module ? module->area() : nullptr;
        if (!area) {
            return "no active area";
        }
        int appearance = 0;
        float x = 0.0f, y = 0.0f, z = 0.0f, facing = 0.0f;
        if (!parseInt(args[argOffset], appearance) || appearance < 0 || appearance >= 100000 ||
            !parseFloat(args[argOffset + 3], x) || !parseFloat(args[argOffset + 4], y) ||
            !parseFloat(args[argOffset + 5], z) || !parseFloat(args[argOffset + 6], facing)) {
            return "coopsandbox spawn_placeable: invalid numeric argument";
        }
        std::string tag = args[argOffset + 1].substr(0, 32);
        std::string role = args[argOffset + 2].substr(0, 32);
        std::string name;
        for (size_t i = argOffset + 7; i < args.size(); ++i) {
            if (i > argOffset + 7) {
                name += ' ';
            }
            name += args[i];
        }
        if (name.empty()) {
            name = tag;
        }
        auto gff = resource::Gff::Builder()
                       .field(resource::Gff::Field::newCExoString("Tag", tag))
                       .field(resource::Gff::Field::newDword("Appearance", static_cast<uint32_t>(appearance)))
                       .field(resource::Gff::Field::newByte("Useable", 1))
                       .field(resource::Gff::Field::newByte("HasInventory", 0))
                       .field(resource::Gff::Field::newFloat("Bearing", facing))
                       .field(resource::Gff::Field::newFloat("X", x))
                       .field(resource::Gff::Field::newFloat("Y", y))
                       .field(resource::Gff::Field::newFloat("Z", z))
                       .build();
        auto placeable = _game.newPlaceableFromGff(*gff, "mmo_plc");
        if (!placeable) {
            return "coopsandbox spawn_placeable: failed to instantiate";
        }
        placeable->setName(name.substr(0, 32));
        if (phaseId != 0u) {
            _game.services().game.reputes.setPhase(placeable->id(), phaseId);
        }
        bool wallHugged = false;
        if (role == "rift_holo") {
            area->snapObjectToWalkmeshSafe(*placeable, 0.75f, 14.0f);
        } else if (role == "ship3_bay_trophy_hall") {
            area->snapObjectToWalkmeshSafe(*placeable, 0.60f, 8.0f);
        } else if (role.rfind("ship3_bay_", 0) == 0) {
            wallHugged = area->snapPlaceableAgainstWall(*placeable, 0.45f, 4.5f);
        } else {
            wallHugged = area->snapPlaceableAgainstWall(*placeable, 0.45f, 7.0f);
        }
        area->add(placeable);
        _sandboxInteractables[placeable->id()] = role;
        outObj["ok"] = true;
        outObj["id"] = placeable->id();
        outObj["tag"] = placeable->tag();
        outObj["role"] = role;
        outObj["x"] = placeable->position().x;
        outObj["y"] = placeable->position().y;
        outObj["z"] = placeable->position().z;
        outObj["facing"] = placeable->getFacing();
        outObj["wall_hugged"] = wallHugged;
        if (phaseId != 0u) {
            outObj["phase_id"] = phaseId;
        }
        return "";
    };

    if (op == "spawn_placeable") {
        return spawnSandboxPlaceable(0u, 1u, out);
    }

    if (op == "remove_object") {
        if (args.size() < 2) {
            return "Usage: coopsandbox remove_object <obj_id>";
        }
        int oid = 0;
        if (!parseInt(args[1], oid) || oid <= 0) {
            return "coopsandbox remove_object: invalid object id";
        }
        const uint32_t uid = static_cast<uint32_t>(oid);
        _sandboxInteractables.erase(uid);
        _game.services().game.reputes.setPhase(uid, 0u);
        _standInSource.erase(uid);
        _legends.erase(
            std::remove_if(_legends.begin(), _legends.end(), [uid](const LegendNpc &leg) {
                return leg.creatureId == uid;
            }),
            _legends.end());
        auto module = _game.module();
        auto area = module ? module->area() : nullptr;
        auto obj = area ? _game.getObjectById(static_cast<uint32_t>(oid)) : nullptr;
        if (!area || !obj || !obj->isRuntimeLive() || isPlayerControlled(obj->id()) || _game.party().isMember(*obj)) {
            out["ok"] = true;
            out["removed"] = false;
            return "";
        }
        area->destroyObject(*obj);
        out["ok"] = true;
        out["removed"] = true;
        out["id"] = static_cast<uint32_t>(oid);
        return "";
    }

    if (op == "interact_register") {
        if (args.size() < 3) {
            return "Usage: coopsandbox interact_register <obj_id> <role>";
        }
        int oid = 0;
        if (!parseInt(args[1], oid) || oid <= 0) {
            return "coopsandbox interact_register: invalid object id";
        }
        auto obj = _game.getObjectById(static_cast<uint32_t>(oid));
        if (!obj || !obj->isRuntimeLive()) {
            return "no such object";
        }
        _sandboxInteractables[obj->id()] = args[2].substr(0, 32);
        out["ok"] = true;
        out["id"] = obj->id();
        out["role"] = _sandboxInteractables[obj->id()];
        return "";
    }

    if (op == "interact_poll") {
        out["ok"] = true;
        out["events"] = drainInteractionsJson();
        return "";
    }

    if (op == "poll_events") {
        out["ok"] = true;
        appendPollEventsFields(out);
        return "";
    }

    if (op == "step_bundle") {
        float radius = 1000.0f;
        if (args.size() >= 2) {
            if (!parseFloat(args[1], radius) || radius < 0.0f || radius > 100000.0f) {
                return "Usage: coopsandbox step_bundle [radius] [include_actions=1|0]";
            }
        }
        int includeActions = 1;
        if (args.size() >= 3) {
            if (!parseInt(args[2], includeActions) || (includeActions != 0 && includeActions != 1)) {
                return "Usage: coopsandbox step_bundle [radius] [include_actions=1|0]";
            }
        }
        out["ok"] = true;
        out["dump"] = boost::json::parse(_game.dumpStateJson(radius));
        out["net"] = statusJson();
        out["hudClientIds"] = true;
        appendPollEventsFields(out);
        boost::json::object guestActions;
        if (includeActions != 0) {
            for (const auto &[connection, client] : _clients) {
                if (!client.welcomed || !client.guestId) {
                    continue;
                }
                auto obj = _game.getObjectById(client.guestId);
                if (!obj || !obj->isRuntimeLive()) {
                    continue;
                }
                auto *cr = dynamic_cast<Creature *>(obj.get());
                const int landedSpell = cr ? cr->lastLandedManeuverSpellId() : 0;
                const uint32_t landedTarget = cr ? cr->lastLandedManeuverTargetId() : 0u;
                const bool hasLanded = landedSpell > 0 && landedTarget > 0;
                if (obj->actions().empty() && !hasLanded) {
                    continue;
                }
                boost::json::array acts;
                if (!obj->actions().empty()) {
                    auto dumped = boost::json::parse(_game.dumpObjectJson(*obj, false));
                    if (dumped.is_object()) {
                        if (auto it = dumped.as_object().find("actions"); it != dumped.as_object().end() && it->value().is_array()) {
                            acts = it->value().as_array();
                        }
                    }
                }
                if (hasLanded) {
                    acts.push_back(boost::json::object {
                        {"type", "cast_spell_at_object"},
                        {"spell", landedSpell},
                        {"target", landedTarget}});
                }
                if (!acts.empty()) {
                    guestActions[std::to_string(client.guestId)] = std::move(acts);
                }
            }
        }
        out["guest_actions"] = std::move(guestActions);
        return "";
    }

    if (op == "send_menu") {
        if (args.size() < 3) {
            return "Usage: coopsandbox send_menu <who> <base64_json_or_close>";
        }
        auto *client = findClient(args[1]);
        if (!client) {
            return "no such player";
        }
        if (args[2] != "close") {
            try {
                (void)ModMenuModel::parse(decodeBase64(args[2]));
            } catch (const std::exception &e) {
                return std::string("coopsandbox send_menu: ") + e.what();
            }
        }
        if (args[2].size() > kMaxStructuredNoticeBytes) {
            return "coopsandbox send_menu: payload too large";
        }
        hostNotice(*client, NoticeKind::RemoteModMenu, args[2]);
        out["ok"] = true;
        out["guest"] = client->name;
        return "";
    }

    if (op == "title") {
        if (args.size() < 2) {
            return "Usage: coopsandbox title <who> [title...]";
        }
        auto *client = findClient(args[1]);
        if (!client) {
            return "no such player";
        }
        std::string titleJoined;
        for (size_t i = 2; i < args.size(); ++i) {
            if (!titleJoined.empty()) {
                titleJoined.push_back(' ');
            }
            titleJoined += args[i];
        }
        boost::trim(titleJoined);
        std::string low = boost::to_lower_copy(titleJoined);
        if (titleJoined.empty() || low == "clear" || low == "none" || low == "-") {
            client->activeTitle.clear();
        } else {
            if (!net::validUtf8(titleJoined)) {
                return "coopsandbox title: invalid utf-8";
            }
            std::string cleanTitle = stripChatControls(titleJoined);
            cleanTitle.erase(std::remove(cleanTitle.begin(), cleanTitle.end(), ':'), cleanTitle.end());
            cleanTitle.erase(std::remove(cleanTitle.begin(), cleanTitle.end(), '['), cleanTitle.end());
            cleanTitle.erase(std::remove(cleanTitle.begin(), cleanTitle.end(), ']'), cleanTitle.end());
            boost::trim(cleanTitle);
            if (cleanTitle.size() > 18) {
                size_t end = 18;
                while (end > 0 && (static_cast<unsigned char>(cleanTitle[end]) & 0xC0) == 0x80) {
                    --end;
                }
                cleanTitle.resize(end);
            }
            client->activeTitle = std::move(cleanTitle);
        }
        out["ok"] = true;
        out["guest"] = client->name;
        out["title"] = client->activeTitle;
        return "";
    }

    if (op == "journal_to") {
        if (args.size() < 3) {
            return "Usage: coopsandbox journal_to <who> <base64_json>";
        }
        auto *client = findClient(args[1]);
        if (!client) {
            return "no such player";
        }
        if (args[2].size() > kMaxStructuredNoticeBytes) {
            return "coopsandbox journal_to: payload too large";
        }
        try {
            auto parsed = boost::json::parse(decodeBase64(args[2]));
            if (!parsed.is_object()) {
                return "coopsandbox journal_to: expected json object";
            }
            const auto &obj = parsed.as_object();
            if (!obj.contains("plot_id") || !obj.at("plot_id").is_string() || obj.at("plot_id").as_string().empty() ||
                !obj.contains("title") || !obj.at("title").is_string() || obj.at("title").as_string().empty()) {
                return "coopsandbox journal_to: requires non-empty plot_id and title";
            }
        } catch (const std::exception &e) {
            return std::string("coopsandbox journal_to: ") + e.what();
        }
        hostNotice(*client, NoticeKind::JournalQuest, args[2]);
        out["ok"] = true;
        out["guest"] = client->name;
        return "";
    }

    if (op == "mmo_hud") {
        if (args.size() < 2) {
            return "Usage: coopsandbox mmo_hud <base64_json>";
        }
        if (args[1].size() > kMaxStructuredNoticeBytes) {
            return "coopsandbox mmo_hud: payload too large";
        }
        std::string jsonText;
        try {
            jsonText = decodeBase64(args[1]);
        } catch (const std::exception &e) {
            return std::string("coopsandbox mmo_hud: ") + e.what();
        }
        if (!applyMmoHudJson(jsonText)) {
            return "coopsandbox mmo_hud: invalid json";
        }
        Notice msg {NoticeKind::MmoHudState, args[1]};
        auto bytes = encode(msg);
        for (auto &[connection, client] : _clients) {
            if (client.welcomed) {
                send(connection, bytes);
            }
        }
        out["ok"] = true;
        out["updates"] = _mmoHudUpdates;
        return "";
    }

    // Legacy console commands resolve names before numbers. The daemon can
    // opt into a connection-only address without changing those commands.
    const bool hudById = op == "mmo_hud_to_id" || op == "mmo_hud_batch_ids";
    auto hudRecipient = [&](const std::string &who) -> HostClient * {
        if (!hudById) {
            return findClient(who);
        }
        for (auto &[connection, client] : _clients) {
            if (client.welcomed && std::to_string(client.clientId) == who) {
                return &client;
            }
        }
        return nullptr;
    };

    if (op == "mmo_hud_to" || op == "mmo_hud_to_id") {
        if (args.size() < 3) {
            return "Usage: coopsandbox mmo_hud_to <who> <base64_json>";
        }
        auto *client = hudRecipient(args[1]);
        if (!client) {
            return "no such player";
        }
        if (args[2].size() > kMaxStructuredNoticeBytes) {
            return "coopsandbox mmo_hud_to: payload too large";
        }
        std::string jsonText;
        try {
            jsonText = decodeBase64(args[2]);
        } catch (const std::exception &e) {
            return std::string("coopsandbox mmo_hud_to: ") + e.what();
        }
        if (!applyMmoHudJson(jsonText)) {
            return "coopsandbox mmo_hud_to: invalid json";
        }
        hostNotice(*client, NoticeKind::MmoHudState, args[2]);
        out["ok"] = true;
        out["guest"] = client->name;
        if (hudById) {
            out["clientId"] = client->clientId;
        }
        out["updates"] = _mmoHudUpdates;
        return "";
    }

    if (op == "mmo_hud_batch" || op == "mmo_hud_batch_ids") {
        if (args.size() < 2) {
            return "Usage: coopsandbox mmo_hud_batch <base64_json_array>";
        }
        constexpr size_t kMaxHudBatchInputBytes = 48 * 1024;
        constexpr size_t kMaxHudBatchEntries = 32;
        if (args[1].size() > kMaxHudBatchInputBytes) {
            return "coopsandbox mmo_hud_batch: payload too large";
        }
        boost::json::value batchVal;
        try {
            batchVal = boost::json::parse(decodeBase64(args[1]));
        } catch (const std::exception &e) {
            return std::string("coopsandbox mmo_hud_batch: ") + e.what();
        }
        if (!batchVal.is_array()) {
            return "coopsandbox mmo_hud_batch: expected json array";
        }
        const auto &batchArr = batchVal.as_array();
        if (batchArr.size() > kMaxHudBatchEntries) {
            return "coopsandbox mmo_hud_batch: too many entries";
        }
        struct HudBatchEntry {
            std::string who;
            std::string b64;
            std::string jsonText;
        };
        std::vector<HudBatchEntry> entries;
        entries.reserve(batchArr.size());
        for (const auto &item : batchArr) {
            if (!item.is_array() || item.as_array().size() != 2) {
                return "coopsandbox mmo_hud_batch: each item must be [who, b64_json]";
            }
            const auto &pair = item.as_array();
            if (!pair[0].is_string() || !pair[1].is_string()) {
                return "coopsandbox mmo_hud_batch: invalid entry types";
            }
            const auto &target = pair[0].as_string();
            std::string who(target.c_str(), target.size());
            std::string b64(pair[1].as_string().c_str());
            if (who.empty() || who.size() > 64) {
                return "coopsandbox mmo_hud_batch: invalid player identifier";
            }
            if (b64.size() > kMaxStructuredNoticeBytes) {
                return "coopsandbox mmo_hud_batch: entry payload too large";
            }
            std::string jsonText;
            try {
                jsonText = decodeBase64(b64);
                auto parsedItem = boost::json::parse(jsonText);
                if (!parsedItem.is_object()) {
                    return "coopsandbox mmo_hud_batch: entry must decode to json object";
                }
            } catch (const std::exception &e) {
                return std::string("coopsandbox mmo_hud_batch: ") + e.what();
            }
            entries.push_back(HudBatchEntry {std::move(who), std::move(b64), std::move(jsonText)});
        }
        int sent = 0;
        int skipped = 0;
        for (const auto &entry : entries) {
            auto *client = hudRecipient(entry.who);
            if (!client || !client->welcomed) {
                ++skipped;
                continue;
            }
            if (!applyMmoHudJson(entry.jsonText)) {
                return "coopsandbox mmo_hud_batch: invalid json";
            }
            hostNotice(*client, NoticeKind::MmoHudState, entry.b64);
            ++sent;
        }
        out["ok"] = true;
        out["sent"] = sent;
        out["skipped"] = skipped;
        out["updates"] = _mmoHudUpdates;
        return "";
    }

    if (op == "inspect_hud") {
        out["ok"] = true;
        out["updates"] = _mmoHudUpdates;
        out["active"] = _mmoHudState.active;
        out["bossActive"] = _mmoHudState.bossActive;
        out["bossName"] = _mmoHudState.bossName;
        out["bossPhase"] = _mmoHudState.bossPhase;
        out["bossMaxPhase"] = _mmoHudState.bossMaxPhase;
        out["bossHp"] = _mmoHudState.bossHp;
        out["bossMaxHp"] = _mmoHudState.bossMaxHp;
        out["bossWardActive"] = _mmoHudState.bossWardActive;
        out["objectiveTitle"] = _mmoHudState.objectiveTitle;
        out["objectiveDetail"] = _mmoHudState.objectiveDetail;
        out["inSanctuary"] = _mmoHudState.inSanctuary;
        out["primersCount"] = _mmoHudState.primers.size();
        out["carrierHostId"] = _mmoHudState.carrierHostId;
        out["remoteMenuActive"] = _remoteModMenuActive;
        return "";
    }

    auto loadedGuest = [&](int id, int actor, int visit) -> HostClient * {
        if (!isSandboxHost() || id <= 0 || actor <= 0 || visit <= 0 || _generation != static_cast<uint32_t>(visit)) {
            return nullptr;
        }
        for (auto &[connection, client] : _clients) {
            if (client.clientId == static_cast<uint32_t>(id) && client.welcomed && hostApproved(client) &&
                client.guestId == static_cast<uint32_t>(actor) && client.moduleGeneration == _generation &&
                client.loadedGeneration == _generation) {
                return &client;
            }
        }
        return nullptr;
    };

    if (op == "set_alignment_id") {
        int cid, actor, visit, value;
        if (args.size() != 7 || !parseInt(args[1], cid) || !parseInt(args[2], actor) ||
            !parseInt(args[3], visit) || !parseInt(args[6], value) || value < 0 || value > 100) {
            return "Usage: coopsandbox set_alignment_id <client> <guest> <generation> <player64> <character64> <0..100>";
        }
        auto *client = loadedGuest(cid, actor, visit);
        if (!client || client->name.empty() || encodeBase64(client->name) != args[4]) {
            return "coopsandbox set_alignment_id: guest changed or not loaded";
        }
        auto record = _guests.find(client->name);
        auto creature = _game.getObjectById<Creature>(client->guestId);
        if (!creature || !creature->isRuntimeLive() || record == _guests.end() || record->second.name.empty() ||
            creature->name() != record->second.name || encodeBase64(record->second.name) != args[5]) {
            return "coopsandbox set_alignment_id: character unavailable or changed";
        }
        creature->setGoodEvil(value);
        hostSyncGuest(*client, true);
        client->sheetSent.clear();
        hostSendSheets();
        const int observed = creature->goodEvil();
        if (observed != value || record->second.goodEvil != observed) {
            return "coopsandbox set_alignment_id: character update unconfirmed";
        }
        out["ok"] = true;
        out["clientId"] = client->clientId;
        out["guestId"] = client->guestId;
        out["generation"] = _generation;
        out["player"] = client->name;
        out["character"] = record->second.name;
        out["good_evil"] = observed;
        return "";
    }

    if (op == "phase") {
        if (args.size() < 2) {
            return "Usage: coopsandbox phase <isolate|expect|set|set_id|set_obj|spawn_placeable|status|clear_all> ...";
        }
        auto parseUint = [](const std::string &s, uint32_t &val) -> bool {
            if (s.empty() || s[0] == '-') {
                return false;
            }
            try {
                size_t idx = 0;
                unsigned long long raw = std::stoull(s, &idx);
                if (idx != s.size() || raw > 0xffffffffULL) {
                    return false;
                }
                val = static_cast<uint32_t>(raw);
                return true;
            } catch (const std::exception &) {
                return false;
            }
        };
        std::string sub = boost::to_lower_copy(args[1]);
        if (sub == "isolate") {
            if (args.size() < 3) {
                return "Usage: coopsandbox phase isolate <0|1>";
            }
            bool on = args[2] != "0";
            _isolateNewGuests = on;
            if (on) {
                for (auto &[connection, client] : _clients) {
                    if (client.welcomed && client.phaseId == 0) {
                        uint32_t fallback = hostResolveInitialPhase(client);
                        if (fallback != 0) {
                            hostSetClientPhase(client, fallback);
                        }
                    }
                }
            }
            out["ok"] = true;
            out["isolate"] = _isolateNewGuests;
            return "";
        }
        if (sub == "expect") {
            if (args.size() < 4) {
                return "Usage: coopsandbox phase expect <player_name> <phase_id>";
            }
            uint32_t pid = 0;
            if (!parseUint(args[3], pid)) {
                return "coopsandbox phase expect: invalid phase_id";
            }
            std::string key = boost::to_lower_copy(args[2]);
            if (pid == 0) {
                _expectedPhases.erase(key);
            } else {
                _expectedPhases[key] = pid;
            }
            for (auto &[connection, client] : _clients) {
                if (boost::iequals(client.name, args[2])) {
                    hostSetClientPhase(client, pid);
                }
            }
            out["ok"] = true;
            out["player"] = args[2];
            out["phase_id"] = pid;
            return "";
        }
        if (sub == "set" || sub == "set_id") {
            const bool exact = sub == "set_id";
            int cid = 0, actor = 0, visit = 0;
            if (exact && (args.size() != 6 || !parseInt(args[2], cid) ||
                          !parseInt(args[3], actor) || !parseInt(args[4], visit))) {
                return "Usage: coopsandbox phase set_id <client> <guest> <generation> <phase_id>";
            }
            if (args.size() < 4) {
                return "Usage: coopsandbox phase set <who> <phase_id>";
            }
            auto *client = exact ? loadedGuest(cid, actor, visit) : findClient(args[2]);
            if (!client) {
                return "no such player";
            }
            uint32_t pid = 0;
            if (!parseUint(args[exact ? 5 : 3], pid)) {
                return "coopsandbox phase set: invalid phase_id";
            }
            std::string key = boost::to_lower_copy(client->name);
            if (pid == 0) {
                _expectedPhases.erase(key);
            } else {
                _expectedPhases[key] = pid;
            }
            hostSetClientPhase(*client, pid);
            out["ok"] = true;
            out["player"] = client->name;
            out["phase_id"] = client->phaseId;
            if (exact) {
                out["clientId"] = client->clientId;
                out["guestId"] = client->guestId;
                out["generation"] = _generation;
            }
            return "";
        }
        if (sub == "set_obj") {
            if (args.size() < 4) {
                return "Usage: coopsandbox phase set_obj <object_id> <phase_id>";
            }
            int oid = 0;
            uint32_t pid = 0;
            if (!parseInt(args[2], oid) || oid <= 0) {
                return "coopsandbox phase set_obj: invalid object id";
            }
            if (!parseUint(args[3], pid)) {
                return "coopsandbox phase set_obj: invalid phase_id";
            }
            auto obj = _game.getObjectById(static_cast<uint32_t>(oid));
            if (!obj || !obj->isRuntimeLive()) {
                return "no such object";
            }
            if (isPlayerControlled(obj->id()) || _game.party().isMember(*obj)) {
                return "coopsandbox phase set_obj: use phase set for player guests";
            }
            _game.services().game.reputes.setPhase(obj->id(), pid);
            out["ok"] = true;
            out["id"] = obj->id();
            out["phase_id"] = pid;
            return "";
        }
        if (sub == "spawn_placeable") {
            if (args.size() < 11) {
                return "Usage: coopsandbox phase spawn_placeable <phase_id> <appearance> <tag> <role> <x> <y> <z> <facing> <name...>";
            }
            uint32_t pid = 0;
            if (!parseUint(args[2], pid)) {
                return "coopsandbox phase spawn_placeable: invalid phase_id";
            }
            return spawnSandboxPlaceable(pid, 3u, out);
        }
        if (sub == "clear_all") {
            _isolateNewGuests = false;
            _expectedPhases.clear();
            for (auto &[connection, client] : _clients) {
                hostSetClientPhase(client, 0);
            }
            _game.services().game.reputes.clearAllPhases();
            out["ok"] = true;
            return "";
        }
        if (sub == "status") {
            boost::json::array arr;
            for (const auto &[connection, client] : _clients) {
                if (!client.welcomed) {
                    continue;
                }
                boost::json::object row;
                row["client_id"] = client.clientId;
                row["id"] = client.guestId;
                row["name"] = client.name;
                row["phase_id"] = client.phaseId;
                arr.push_back(std::move(row));
            }
            out["ok"] = true;
            out["isolate"] = _isolateNewGuests;
            out["supports_set_obj"] = true;
            out["guests"] = std::move(arr);
            return "";
        }
        return "Usage: coopsandbox phase <isolate|expect|set|set_id|set_obj|spawn_placeable|status|clear_all> ...";
    }

    if (op == "say_phase") {
        if (args.size() < 3) {
            return "Usage: coopsandbox say_phase <phase_id> <text...>";
        }
        uint32_t pid = 0;
        try {
            size_t idx = 0;
            unsigned long long raw = std::stoull(args[1], &idx);
            if (idx != args[1].size() || raw > 0xffffffffULL) {
                return "coopsandbox say_phase: invalid phase_id";
            }
            pid = static_cast<uint32_t>(raw);
        } catch (const std::exception &) {
            return "coopsandbox say_phase: invalid phase_id";
        }
        std::string rawText;
        for (size_t i = 2; i < args.size(); ++i) {
            if (i > 2) {
                rawText += ' ';
            }
            rawText += args[i];
        }
        std::string clean = validUtf8(rawText) ? stripChatControls(rawText) : std::string();
        if (clean.size() > kMaxChatBytes) {
            size_t end = kMaxChatBytes;
            while (end > 0 && (static_cast<unsigned char>(clean[end]) & 0xC0) == 0x80) {
                --end;
            }
            clean.resize(end);
        }
        ChatMessage msg;
        msg.sender = 0;
        msg.name = _config.playerName.empty() ? "Host" : _config.playerName.substr(0, 32);
        msg.colour = chatColourFor(0);
        msg.channel = ChatChannel::All;
        msg.text = clean;
        int sent = 0;
        if (!clean.empty()) {
            auto bytes = encode(msg);
            chatReceived(msg);
            for (auto &[connection, client] : _clients) {
                if (client.welcomed && (pid == 0 || client.phaseId == pid)) {
                    send(connection, bytes);
                    ++sent;
                }
            }
        }
        out["ok"] = true;
        out["phase_id"] = pid;
        out["sent"] = sent;
        return "";
    }

    if (op == "say_to") {
        if (args.size() < 3) {
            return "Usage: coopsandbox say_to <who> <text...>";
        }
        auto *client = findClient(args[1]);
        if (!client || !client->welcomed) {
            return "no such player";
        }
        std::string rawText;
        for (size_t i = 2; i < args.size(); ++i) {
            if (i > 2) {
                rawText += ' ';
            }
            rawText += args[i];
        }
        std::string clean = validUtf8(rawText) ? stripChatControls(rawText) : std::string();
        if (clean.size() > kMaxChatBytes) {
            size_t end = kMaxChatBytes;
            while (end > 0 && (static_cast<unsigned char>(clean[end]) & 0xC0) == 0x80) {
                --end;
            }
            clean.resize(end);
        }
        if (!clean.empty()) {
            ChatMessage msg;
            msg.sender = 0;
            msg.name = _config.playerName.empty() ? "Host" : _config.playerName.substr(0, 32);
            msg.colour = chatColourFor(0);
            msg.channel = ChatChannel::All;
            msg.text = clean;
            chatReceived(msg);
            send(client->connection, encode(msg));
        }
        out["ok"] = true;
        out["guest"] = client->name;
        return "";
    }

    if (op == "open_doors") {
        auto module = _game.module();
        auto area = module ? module->area() : nullptr;
        if (!area) {
            return "no active area";
        }
        int opened = 0;
        for (const auto &obj : area->getObjectsByType(ObjectType::Door)) {
            auto door = std::static_pointer_cast<Door>(obj);
            if (!door || !door->isRuntimeLive() || door->isStatic() || !door->linkedToModule().empty()) {
                continue;
            }
            door->setLocked(false);
            if (door->state() == DoorState::Closed && !door->isOpening()) {
                door->open(nullptr);
            }
            ++opened;
        }
        out["ok"] = true;
        out["opened"] = opened;
        return "";
    }

    auto reconcileCombat6Membership = [&](CreatureAttributes &attrs,
                                          std::vector<net::GuestChargePool> &storedPools,
                                          int goodEvil,
                                          const std::shared_ptr<Creature> &liveCreature,
                                          bool resetLiveState) {
        const bool wantSteady = attrs.getClassLevel(ClassType::Scoundrel) >= sw5e::kCombat6SteadyAimMinLevel;
        const bool wantChannel = tactical_abilities::guardianLineLevel(attrs) >= sw5e::kCombat6ChannelForceMinLevel;
        const bool wantSecondWind = attrs.getClassLevel(ClassType::Scout) >= sw5e::kCombat6SecondWindMinLevel;
        if (!wantSteady) {
            attrs.removeSpell(static_cast<SpellType>(tactical_abilities::kSteadyAim));
        }
        if (!wantChannel) {
            attrs.removeSpell(static_cast<SpellType>(tactical_abilities::kChannelForcePoints));
        }
        if (!wantSecondWind) {
            attrs.removeSpell(static_cast<SpellType>(tactical_abilities::kSecondWind));
        }
        if (_game.services().game.spells.get(static_cast<SpellType>(tactical_abilities::kTacticalRoll))) {
            for (int sid : tactical_abilities::abilitiesDue(attrs, goodEvil)) {
                attrs.addSpell(static_cast<SpellType>(sid));
            }
        }
        storedPools.erase(
            std::remove_if(storedPools.begin(), storedPools.end(), [&](const auto &p) {
                return (!wantChannel && p.id == sw5e::kChannelForcePoolId) ||
                       (!wantSecondWind && p.id == sw5e::kSecondWindPoolId);
            }),
            storedPools.end());
        if (liveCreature && liveCreature->isRuntimeLive() && resetLiveState) {
            liveCreature->resetCombat6State();
        }
    };

    if (op == "promote_class") {
        if (args.size() < 3) {
            return "Usage: coopsandbox promote_class <who> <class_id>";
        }
        auto *client = findClient(args[1]);
        if (!client) {
            return "no such player";
        }
        auto record = _guests.find(client->name);
        if (record == _guests.end()) {
            return "guest record not found";
        }
        int cid = -1;
        if (!parseInt(args[2], cid)) {
            return "coopsandbox promote_class: invalid class_id";
        }
        auto targetType = static_cast<ClassType>(cid);
        bool targetForce = (targetType == ClassType::JediGuardian ||
                            targetType == ClassType::JediConsular ||
                            targetType == ClassType::JediSentinel);
        bool targetNonForce = (targetType == ClassType::TechSpecialist ||
                               targetType == ClassType::BountyHunter ||
                               targetType == ClassType::Commando);
        bool targetPrestige = (targetType == ClassType::JediWeaponMaster ||
                               targetType == ClassType::JediMaster ||
                               targetType == ClassType::JediWatchman ||
                               targetType == ClassType::SithMarauder ||
                               targetType == ClassType::SithLord ||
                               targetType == ClassType::SithAssassin);
        if (!targetForce && !targetNonForce && !targetPrestige) {
            return "coopsandbox promote_class: unsupported target class";
        }

        auto &guest = record->second;
        auto creature = client->guestId ? _game.getObjectById<Creature>(client->guestId) : nullptr;
        CreatureAttributes attrs = (creature && creature->isRuntimeLive())
                                       ? creature->attributes()
                                       : guestAttributes(_game, guest);
        if (targetPrestige) {
            if (attrs.classLevels().empty() || attrs.classLevels().size() >= 3) {
                return "already prestige-classed";
            }
            for (const auto &[existingClazz, existingLvl] : attrs.classLevels()) {
                if (!existingClazz) {
                    continue;
                }
                ClassType ct = existingClazz->type();
                if (ct == ClassType::JediWeaponMaster || ct == ClassType::JediMaster ||
                    ct == ClassType::JediWatchman || ct == ClassType::SithMarauder ||
                    ct == ClassType::SithLord || ct == ClassType::SithAssassin) {
                    return "already in a prestige class";
                }
            }
        } else {
            if (attrs.classLevels().size() != 1) {
                return "already promoted or multiclassed";
            }
        }
        CreatureClass *baseClazz = attrs.classLevels().front().first;
        ClassType baseType = baseClazz ? baseClazz->type() : ClassType::Invalid;
        if (!targetPrestige && baseType != ClassType::Soldier && baseType != ClassType::Scout && baseType != ClassType::Scoundrel) {
            return "already in an advanced class";
        }

        auto targetClazz = _game.services().game.classes.get(targetType);
        if (!targetClazz) {
            return "target class did not load";
        }

        const SpeciesSpec *guestSpec = !guest.species.empty() ? findPlayableSpecies(guest.species.speciesId) : nullptr;
        if (!guestSpec && creature && !creature->speciesLook().empty()) {
            guestSpec = findPlayableSpecies(creature->speciesLook().speciesId);
        }
        const bool guestForceInsensitive =
            (guestSpec && guestSpec->nonForceOnly) ||
            (_game.speciesTraitsEnabled() &&
             ((creature && creature->isForceInsensitiveSpecies()) ||
              (!guest.species.empty() &&
               speciesTraits(guest.species.speciesId) &&
               speciesTraits(guest.species.speciesId)->forceInsensitive)));
        if ((targetForce || targetPrestige) && guestForceInsensitive) {
            return (guestSpec ? guestSpec->displayName : std::string("This species")) + " are Force-Insensitive";
        }
        const bool hasForceSpell = std::any_of(attrs.spells().begin(), attrs.spells().end(), [&](SpellType st) {
            return tactical_abilities::isForcePowerSpell(_game, static_cast<uint32_t>(st));
        });
        if (targetNonForce && (tactical_abilities::isForceCapable(attrs) || hasForceSpell)) {
            return "force users cannot take non-force advanced classes";
        }

        int curLvl = attrs.getAggregateLevel();
        if (targetPrestige) {
            if (curLvl < 15 && guest.xp < 105000) {
                return "requires level 15";
            }
        } else if (curLvl < 8 && guest.xp < 28000) {
            return "requires level 8";
        }

        int hpDelta = 0;
        int baseLvl = attrs.getClassLevel(baseType);
        if (!targetPrestige && curLvl < 8 && guest.xp >= 28000) {
            int addBase = 8 - curLvl;
            attrs.addClassLevels(baseClazz, addBase);
            baseLvl += addBase;
            baseClazz->grantFeatsUpToLevel(attrs, baseLvl);
            hpDelta += addBase * baseClazz->hitdie();
            curLvl = attrs.getAggregateLevel();
        }

        if (targetForce || targetPrestige) {
            attrs.addFeat(FeatType::ForceSensitive);
            attrs.addFeat(FeatType::WeaponProficiencyLightsaber);
            attrs.addFeat(FeatType::JediDefense);
        }

        if (curLvl >= kCoopGuestLevelCap) {
            CreatureAttributes rebuilt;
            auto existingList = attrs.classLevels();
            for (size_t i = 0; i < existingList.size(); ++i) {
                CreatureClass *ec = existingList[i].first;
                int elvl = existingList[i].second;
                if (!ec || elvl <= 0) {
                    continue;
                }
                if (i + 1 == existingList.size() && elvl > 1) {
                    --elvl;
                }
                if (i == 0) {
                    rebuilt.addClassLevels(ec, elvl);
                } else {
                    rebuilt.addMultiClass(ec);
                    rebuilt.addClassLevels(ec, elvl);
                }
            }
            if (attrs.classLevels().size() >= 2 && targetPrestige) {
                rebuilt.addPrestigeClass(targetClazz.get());
            } else {
                rebuilt.addMultiClass(targetClazz.get());
            }
            rebuilt.addClassLevels(targetClazz.get(), 1);
            for (int a = 0; a < kAbilityCount; ++a) {
                rebuilt.setAbilityScore(static_cast<Ability>(a), attrs.getAbilityScore(static_cast<Ability>(a)));
            }
            for (int s = 0; s < kSkillCount; ++s) {
                rebuilt.setSkillRank(static_cast<SkillType>(s), attrs.getSkillRank(static_cast<SkillType>(s)));
            }
            for (auto feat : attrs.feats()) {
                rebuilt.addFeat(feat);
            }
            for (auto spell : attrs.spells()) {
                rebuilt.addSpell(spell);
            }
            attrs = std::move(rebuilt);
            targetClazz->grantFeatsUpToLevel(attrs, 1);
            CreatureClass *lastExisting = existingList.back().first;
            hpDelta += std::max(0, targetClazz->hitdie() - (lastExisting ? lastExisting->hitdie() : 0));
        } else {
            if (attrs.classLevels().size() >= 2 && targetPrestige) {
                attrs.addPrestigeClass(targetClazz.get());
            } else {
                attrs.addMultiClass(targetClazz.get());
            }
            attrs.addClassLevels(targetClazz.get(), 1);
            targetClazz->grantFeatsUpToLevel(attrs, 1);
            tactical_abilities::grantNonForceClassCapstoneIfDue(attrs);
            hpDelta += targetClazz->hitdie();
        }

        int newAgg = attrs.getAggregateLevel();
        int32_t minXp = static_cast<int32_t>(newAgg * (newAgg - 1) * 500);
        int fpDelta = targetClazz->forcePointsPerLevel();

        guest.baseHp = static_cast<int16_t>(std::clamp(static_cast<int>(guest.baseHp) + hpDelta, 1, 32767));
        guest.baseFp = static_cast<int16_t>(std::clamp(static_cast<int>(guest.baseFp) + fpDelta, 0, 32767));
        guest.xp = std::max(guest.xp, minXp);
        reconcileCombat6Membership(attrs, guest.chargePools, guest.goodEvil, creature, curLvl >= kCoopGuestLevelCap);

        if (creature && creature->isRuntimeLive()) {
            creature->attributes() = attrs;
            restoreLiveGuestVitalityAfterBuildChange(*creature, guest.baseHp, guest.name);
            if (fpDelta > 0) {
                creature->addBaseForcePoints(fpDelta);
                creature->setCurrentForcePoints(creature->maxForcePoints());
            }
            creature->setXP(guest.xp);
            creature->syncSuperiorityPool();
            creature->syncSpeciesTraitsState();
        } else {
            guest.currentHp = guest.baseHp;
        }
        writeAttributes(attrs, guest);
        hostApplyDestinyToGuest(client->name, creature.get(), &guest);
        guest.currentHp = (creature && creature->isRuntimeLive())
                              ? static_cast<int16_t>(std::clamp(creature->currentHitPoints() - creature->temporaryHitPoints(), 1, 32767))
                              : guest.baseHp;

        client->sheetSent.clear();
        client->inventorySent.clear();
        client->guestSent.clear();
        hostSyncGuest(*client, true);
        hostSendSheets();
        out["ok"] = true;
        out["guest"] = client->name;
        out["class_id"] = static_cast<int>(targetType);
        out["class_name"] = targetClazz->name();
        out["aggregate_level"] = newAgg;
        out["xp"] = guest.xp;
        out["maxhp"] = creature && creature->isRuntimeLive() ? creature->maxHitPoints() : static_cast<int>(guest.baseHp);
        return "";
    }

    if (op == "set_level") {
        if (args.size() < 3) {
            return "Usage: coopsandbox set_level <who> <1.." + std::to_string(kCoopGuestLevelCap) + ">";
        }
        auto *client = findClient(args[1]);
        if (!client) {
            return "no such player";
        }
        auto record = _guests.find(client->name);
        if (record == _guests.end()) {
            return "guest record not found";
        }
        int targetLvl = 1;
        if (!parseInt(args[2], targetLvl) || targetLvl < 1 || targetLvl > kCoopGuestLevelCap) {
            return "coopsandbox set_level: level must be 1.." + std::to_string(kCoopGuestLevelCap);
        }

        auto &guest = record->second;
        auto creature = client->guestId ? _game.getObjectById<Creature>(client->guestId) : nullptr;
        CreatureAttributes attrs = (creature && creature->isRuntimeLive())
                                       ? creature->attributes()
                                       : guestAttributes(_game, guest);
        int curLvl = attrs.getAggregateLevel();
        if (curLvl < 1) {
            return "guest has no classes";
        }
        ClassType effType = attrs.getEffectiveClass();
        auto effClazz = _game.services().game.classes.get(effType);
        if (!effClazz) {
            return "effective class did not load";
        }
        int hpDelta = 0;
        int fpDelta = 0;
        if (targetLvl > curLvl) {
            int delta = targetLvl - curLvl;
            attrs.addClassLevels(effClazz.get(), delta);
            effClazz->grantFeatsUpToLevel(attrs, attrs.getClassLevel(effType));
            hpDelta = delta * effClazz->hitdie();
            fpDelta = delta * effClazz->forcePointsPerLevel();
            Ability primary = effClazz->primaryAbility().value_or(Ability::Strength);
            int capScore = 18 + targetLvl / 4 + 2;
            for (int lv = curLvl + 1; lv <= targetLvl; ++lv) {
                if (lv % 4 == 0) {
                    int curScore = attrs.getAbilityScore(primary);
                    if (curScore < capScore) {
                        attrs.setAbilityScore(primary, curScore + 1);
                    }
                }
            }
            tactical_abilities::grantNonForceClassCapstoneIfDue(attrs);
            if (_game.services().game.spells.get(static_cast<SpellType>(tactical_abilities::kTacticalRoll))) {
                for (int sid : tactical_abilities::abilitiesDue(attrs, guest.goodEvil)) {
                    attrs.addSpell(static_cast<SpellType>(sid));
                }
            }
        } else if (targetLvl < curLvl) {
            const auto &levelsList = attrs.classLevels();
            int remaining = curLvl - targetLvl;
            for (size_t idx = levelsList.size(); idx-- > 0 && remaining > 0;) {
                const auto *cls = levelsList[idx].first;
                const int minKeep = (idx == 0) ? 1 : 0;
                const int drop = std::min(remaining, std::max(0, levelsList[idx].second - minKeep));
                if (cls && drop > 0) {
                    hpDelta -= drop * cls->hitdie();
                    fpDelta -= drop * cls->forcePointsPerLevel();
                    remaining -= drop;
                }
            }
            attrs.trimClassLevelsTo(targetLvl);
            if (targetLvl < sw5e::kClassCapstoneLevel) {
                tactical_abilities::revokeNonForceClassCapstone(attrs);
            }
            Ability primary = effClazz->primaryAbility().value_or(Ability::Strength);
            for (int lv = targetLvl + 1; lv <= curLvl; ++lv) {
                if (lv % 4 == 0) {
                    attrs.setAbilityScore(primary, std::max(8, attrs.getAbilityScore(primary) - 1));
                }
            }
            const int capLimit = sw5e::abilityCapstoneFeatsLimit(targetLvl);
            int keptCapstones = 0;
            auto meetsCapstonePrereq = [&](FeatType ft) {
                for (int a = 0; a < 6; ++a) {
                    const int req = tactical_abilities::featMinAbility(ft, static_cast<Ability>(a));
                    if (req > 0 && attrs.getAbilityScore(static_cast<Ability>(a)) < req) {
                        return false;
                    }
                }
                return true;
            };
            for (int f = tactical_abilities::kFirstAbilityCapstoneFeat;
                 f <= tactical_abilities::kLastAbilityCapstoneFeat;
                 ++f) {
                auto ft = static_cast<FeatType>(f);
                if (attrs.hasFeat(ft)) {
                    if (meetsCapstonePrereq(ft) && keptCapstones < capLimit) {
                        ++keptCapstones;
                    } else {
                        attrs.removeFeat(ft);
                    }
                }
            }
            if (!attrs.hasFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneStrokeOfLuck)) ||
                !attrs.hasFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneOverwhelmingPresence))) {
                guest.chargePools.erase(
                    std::remove_if(guest.chargePools.begin(), guest.chargePools.end(), [&](const auto &p) {
                        return (!attrs.hasFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneStrokeOfLuck)) &&
                                p.id == sw5e::kStrokeOfLuckPoolId) ||
                               (!attrs.hasFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneOverwhelmingPresence)) &&
                                p.id == sw5e::kOverwhelmingPresencePoolId);
                    }),
                    guest.chargePools.end());
            }
            reconcileCombat6Membership(attrs, guest.chargePools, guest.goodEvil, creature, true);
        }
        int newAgg = attrs.getAggregateLevel();
        int32_t minXp = static_cast<int32_t>(newAgg * (newAgg - 1) * 500);
        guest.baseHp = static_cast<int16_t>(std::clamp(static_cast<int>(guest.baseHp) + hpDelta, 1, 32767));
        guest.baseFp = static_cast<int16_t>(std::clamp(static_cast<int>(guest.baseFp) + fpDelta, 0, 32767));
        guest.xp = (targetLvl < curLvl) ? minXp : std::max(guest.xp, minXp);

        if (creature && creature->isRuntimeLive()) {
            creature->attributes() = attrs;
            restoreLiveGuestVitalityAfterBuildChange(*creature, guest.baseHp, guest.name);
            if (fpDelta != 0) {
                creature->addBaseForcePoints(fpDelta);
                creature->setCurrentForcePoints(creature->maxForcePoints());
            }
            creature->setXP(guest.xp);
            creature->resetProg1State();
            creature->syncSuperiorityPool();
            creature->syncSpeciesTraitsState();
        }
        writeAttributes(attrs, guest);
        hostApplyDestinyToGuest(client->name, creature.get(), &guest);
        guest.currentHp = (creature && creature->isRuntimeLive())
                              ? static_cast<int16_t>(std::clamp(creature->currentHitPoints() - creature->temporaryHitPoints(), 1, 32767))
                              : guest.baseHp;

        client->sheetSent.clear();
        client->inventorySent.clear();
        client->guestSent.clear();
        hostSyncGuest(*client, true);
        hostSendSheets();
        out["ok"] = true;
        out["guest"] = client->name;
        out["level"] = newAgg;
        out["effective_class"] = effClazz->name();
        out["xp"] = guest.xp;
        out["maxhp"] = creature && creature->isRuntimeLive() ? creature->maxHitPoints() : static_cast<int>(guest.baseHp);
        return "";
    }

    if (op == "chat_poll") {
        out["ok"] = true;
        out["partyChatIds"] = isSandboxHost();
        out["messages"] = drainClusterChatJson();
        return "";
    }

    if (op == "party_member") {
        int cid = 0, actor = 0, visit = 0, pid = 0;
        if (args.size() != 6 || !parseInt(args[1], cid) || !parseInt(args[2], actor) ||
            !parseInt(args[3], visit) || !parseInt(args[4], pid) || pid < 0 ||
            (args[5] != "0" && args[5] != "1")) {
            return "Usage: coopsandbox party_member <client> <guest> <generation> <party> <peace>";
        }
        auto *client = loadedGuest(cid, actor, visit);
        if (!client) {
            return "party_member: guest changed";
        }
        auto &reputes = _game.services().game.reputes;
        const auto guest = client->guestId;
        const auto party = static_cast<uint32_t>(pid);
        if (party != reputes.customPartyOf(guest)) {
            if (party) {
                reputes.setPvpGuest(guest, true);
            }
            reputes.setCustomParty(guest, party);
            // A repeated request after a lost reply must preserve later hostility.
            if (!party || args[5] == "1") {
                reputes.clearPvpHostilityFor(guest);
            }
        }
        out["ok"] = true;
        out["clientId"] = client->clientId;
        out["guestId"] = guest;
        out["generation"] = _generation;
        out["party_id"] = reputes.customPartyOf(guest);
        return "";
    }

    if (op == "chat_party_to") {
        int cid = 0, actor = 0, visit = 0, party = 0, colour = 0;
        if (args.size() != 8 || !parseInt(args[1], cid) || !parseInt(args[2], actor) ||
            !parseInt(args[3], visit) || !parseInt(args[4], party) || party <= 0 ||
            !parseInt(args[5], colour) || colour < 0 || colour >= static_cast<int>(net::kChatColours)) {
            return "chat_party_to: invalid recipient or colour";
        }
        auto *client = loadedGuest(cid, actor, visit);
        if (!client || _game.services().game.reputes.customPartyOf(client->guestId) != static_cast<uint32_t>(party)) {
            return "chat_party_to: recipient changed";
        }
        try {
            if (!injectChat(MmoChatChannel::Party, decodeBase64(args[6]), static_cast<uint8_t>(colour),
                            decodeBase64(args[7]), {}, client->clientId)) {
                return "chat_party_to: no delivery";
            }
        } catch (const std::exception &) {
            return "chat_party_to: invalid message";
        }
        out["ok"] = true;
        out["clientId"] = client->clientId;
        out["guestId"] = client->guestId;
        return "";
    }

    if (op == "chat_inject") {
        if (args.size() < 5) {
            return "Usage: coopsandbox chat_inject <channel> <colour> <name_b64> <text_b64> [target_player]";
        }
        auto ch = parseMmoChannelName(args[1]);
        if (!ch) {
            return "coopsandbox chat_inject: invalid channel";
        }
        int colour = 0;
        (void)parseInt(args[2], colour);
        colour = std::clamp(colour, 0, static_cast<int>(net::kChatColours) - 1);
        std::string senderName;
        std::string textBody;
        try {
            senderName = decodeBase64(args[3]);
            textBody = decodeBase64(args[4]);
        } catch (const std::exception &e) {
            return std::string("coopsandbox chat_inject: ") + e.what();
        }
        std::string targetPlayer;
        for (size_t idx = 5; idx < args.size(); ++idx) {
            if (!targetPlayer.empty()) {
                targetPlayer.push_back(' ');
            }
            targetPlayer += args[idx];
        }
        if (!targetPlayer.empty()) {
            if (auto *targetClient = findClient(targetPlayer)) {
                targetPlayer = targetClient->name;
            }
        }
        hostInjectMmoChat(*ch, senderName, static_cast<uint8_t>(colour), textBody, targetPlayer);
        out["ok"] = true;
        out["channel"] = mmoChannelId(*ch);
        return "";
    }

    if (op == "telegraph") {
        if (args.size() < 11) {
            return "Usage: coopsandbox telegraph <id> <circle|cone|ring|soak> <x> <y> <z> <radius> <facing_deg> <arc_deg> <duration_ms> <danger|void|soak|warn> [inner_radius]";
        }
        std::string id = args[1];
        std::replace(id.begin(), id.end(), '|', '_');
        std::string shapeLow = boost::to_lower_copy(args[2]);
        int shapeInt = 0;
        if (shapeLow == "cone") {
            shapeInt = 1;
        } else if (shapeLow == "ring") {
            shapeInt = 2;
        } else if (shapeLow == "soak") {
            shapeInt = 3;
        } else if (shapeLow != "circle") {
            return "coopsandbox telegraph: invalid shape";
        }
        float x = 0.0f, y = 0.0f, z = 0.0f, radius = 3.0f, facingDeg = 0.0f, arcDeg = 360.0f, innerRadius = 0.0f;
        int durMs = 3000;
        if (!parseFloat(args[3], x) || !parseFloat(args[4], y) || !parseFloat(args[5], z) ||
            !parseFloat(args[6], radius) || !parseFloat(args[7], facingDeg) || !parseFloat(args[8], arcDeg) ||
            !parseInt(args[9], durMs)) {
            return "coopsandbox telegraph: invalid numeric parameters";
        }
        if (args.size() >= 12 && !parseFloat(args[11], innerRadius)) {
            return "coopsandbox telegraph: invalid inner_radius";
        }
        radius = std::clamp(radius, 0.4f, 40.0f);
        innerRadius = std::clamp(innerRadius, 0.0f, std::max(0.0f, radius - 0.35f));
        durMs = std::clamp(durMs, 250, 60000);
        std::string colorKind = boost::to_lower_copy(args[10]);
        std::replace(colorKind.begin(), colorKind.end(), '|', '_');
        std::string payload = "upsert|" + id + "|" + std::to_string(shapeInt) + "|" +
                              std::to_string(x) + "|" + std::to_string(y) + "|" + std::to_string(z) + "|" +
                              std::to_string(radius) + "|" + std::to_string(innerRadius) + "|" +
                              std::to_string(facingDeg) + "|" + std::to_string(arcDeg) + "|" +
                              std::to_string(durMs) + "|" + colorKind;
        clientHandleGroundTelegraph(payload);
        Notice msg {NoticeKind::GroundTelegraph, payload};
        auto bytes = encode(msg);
        for (auto &[connection, client] : _clients) {
            if (client.welcomed) {
                send(connection, bytes);
            }
        }
        out["ok"] = true;
        out["id"] = id;
        return "";
    }

    if (op == "telegraph_clear") {
        if (args.size() < 2) {
            return "Usage: coopsandbox telegraph_clear <id|all>";
        }
        std::string targetId = args[1];
        std::replace(targetId.begin(), targetId.end(), '|', '_');
        std::string payload = "clear|" + targetId;
        clientHandleGroundTelegraph(payload);
        Notice msg {NoticeKind::GroundTelegraph, payload};
        auto bytes = encode(msg);
        for (auto &[connection, client] : _clients) {
            if (client.welcomed) {
                send(connection, bytes);
            }
        }
        out["ok"] = true;
        out["cleared"] = targetId;
        return "";
    }

    if (op == "set_form") {
        if (args.size() < 3) {
            return "Usage: coopsandbox set_form <id|player> <form_name_or_id>";
        }
        std::shared_ptr<Creature> creature;
        int oid = 0;
        if (boost::iequals(args[1], "leader")) {
            creature = _game.party().getLeader();
        } else if (auto *client = findClient(args[1])) {
            if (client->guestId) {
                creature = _game.getObjectById<Creature>(client->guestId);
            } else if (boost::iequals(client->name, "host")) {
                creature = _game.party().getLeader();
            }
        }
        if (!creature && (boost::iequals(args[1], "host") || boost::iequals(args[1], "player"))) {
            creature = _game.party().getLeader();
        }
        if (!creature && parseInt(args[1], oid) && oid > 0) {
            creature = _game.getObjectById<Creature>(static_cast<uint32_t>(oid));
        }
        if (!creature || !creature->isRuntimeLive()) {
            return "coopsandbox set_form: no such creature";
        }
        const int form = forms::formFromName(args[2]);
        if (form < 0) {
            return "coopsandbox set_form: unknown form '" + args[2] + "'";
        }
        if (forms::isForm(form) && !creature->attributes().hasSpell(static_cast<SpellType>(form))) {
            creature->attributes().addSpell(static_cast<SpellType>(form));
        }
        creature->setActiveForm(form);
        hostSendSheets();
        out["ok"] = true;
        out["id"] = creature->id();
        out["active_form"] = creature->activeForm();
        out["saber_in_effect"] = creature->saberFormInEffect();
        return "";
    }

    if (op == "aoe_resolve") {
        if (args.size() < 10) {
            return "Usage: coopsandbox aoe_resolve <circle|cone|ring|soak> <x> <y> <z> <radius> <facing_deg> <arc_deg> <amount> <damage|heal|stun> [inner_radius]";
        }
        const std::string shapeLow = boost::to_lower_copy(args[1]);
        float x = 0.0f, y = 0.0f, z = 0.0f, radius = 3.0f, facingDeg = 0.0f, arcDeg = 360.0f, innerRadius = 0.0f;
        int amount = 0;
        if (!parseFloat(args[2], x) || !parseFloat(args[3], y) || !parseFloat(args[4], z) ||
            !parseFloat(args[5], radius) || !parseFloat(args[6], facingDeg) || !parseFloat(args[7], arcDeg) ||
            !parseInt(args[8], amount)) {
            return "coopsandbox aoe_resolve: invalid numeric parameters";
        }
        if (args.size() >= 11 && !parseFloat(args[10], innerRadius)) {
            return "coopsandbox aoe_resolve: invalid inner_radius";
        }
        std::string effectKind = boost::to_lower_copy(args[9]);
        // RAID-3's telegraph engine sends "push" with the metres as one more
        // argument after inner_radius.
        if ((effectKind == "push" || effectKind == "shocked") && args.size() >= 12) {
            effectKind += ":" + args[11]; // COND-1: shocked sends its seconds the same way
        }
        // Effects may be joined with '+', each with ':' parameters (EVENT-2):
        // damage, heal, stun (use amount); venom:<stacks>[:<save_dc>];
        // push:<metres>; knockdown[:<seconds>]; fear:<will_dc>[:<seconds>].
        // A single unknown word does nothing, as before.
        std::vector<AoeEffectPart> effectParts;
        if (std::string err = parseAoeEffects(effectKind, effectParts); !err.empty()) {
            return "coopsandbox aoe_resolve: " + err;
        }
        std::map<std::string, std::vector<std::string>> immuneTo; // GEARCHECK-1
        boost::json::array protectedNames;
        boost::json::array unprotectedNames;
        boost::json::array uncraftedNames;
        boost::json::object venomStacks;
        boost::json::array savedNames;
        boost::json::array frightenedNames;
        const float facingRad = glm::radians(facingDeg);
        const float halfArcRad = glm::radians(std::clamp(arcDeg, 10.0f, 360.0f)) * 0.5f;
        constexpr float kPi = 3.14159265358979323846f;

        boost::json::array hitNames;
        boost::json::array insideNames;
        boost::json::array missedNames;
        for (auto &[connection, client] : _clients) {
            if (!client.welcomed || !client.guestId) {
                continue;
            }
            auto creature = _game.getObjectById<Creature>(client.guestId);
            if (!creature || !creature->isRuntimeLive() || creature->isDead()) {
                continue;
            }
            const float dx = creature->position().x - x;
            const float dy = creature->position().y - y;
            const float dist = std::hypot(dx, dy);
            bool inside = false;
            if (shapeLow == "ring") {
                inside = (dist >= innerRadius && dist <= radius);
            } else if (shapeLow == "cone") {
                if (dist <= radius) {
                    if (dist <= 0.35f) {
                        inside = true;
                    } else {
                        float ang = std::remainder(std::atan2(dy, dx) - facingRad, 2.0f * kPi);
                        inside = (std::fabs(ang) <= halfArcRad);
                    }
                }
            } else {
                inside = (dist <= radius);
            }
            if (!inside) {
                missedNames.push_back(boost::json::value(client.name));
                continue;
            }
            insideNames.push_back(boost::json::value(client.name));
            bool hit = false;
            for (const auto &part : effectParts) {
                if (part.kind == "heal") {
                    if (amount > 0) {
                        creature->damage(-amount, nullptr);
                    }
                    hit = true;
                } else if (part.kind == "stun") {
                    // GEARCHECK-1: Stun immunity keeps the player acting; the damage still lands.
                    if (creature->hasEffectImmunity(ImmunityType::Stun)) {
                        immuneTo[client.name].push_back("stun");
                    } else {
                        creature->clearAllActions(true);
                    }
                    if (amount > 0) {
                        creature->damage(amount, nullptr);
                    }
                    hit = true;
                } else if (part.kind == "damage") {
                    if (amount > 0) {
                        creature->damage(amount, nullptr);
                    }
                    hit = true;
                } else if (part.kind == "venom") {
                    if (creature->hasEffectImmunity(ImmunityType::Poison)) {
                        immuneTo[client.name].push_back("poison"); // GEARCHECK-1
                    } else if (!creature->isDead()) {
                        venomStacks[client.name] = applyKraytVenom(
                            *creature, static_cast<int>(part.first), static_cast<int>(part.second));
                    }
                    hit = true;
                } else if (part.kind == "push") {
                    glm::vec2 away(dx, dy);
                    if (glm::length(away) < 0.05f) {
                        away = glm::vec2(std::cos(facingRad), std::sin(facingRad));
                    }
                    if (!creature->isDead()) {
                        creature->startKnockback(glm::normalize(away), part.first, /*ignoreObstacles=*/false);
                    }
                    hit = true;
                } else if (part.kind == "knockdown") {
                    if (!creature->isDead()) {
                        creature->applyEffect(_game.newEffect<KnockdownEffect>(), DurationType::Temporary, part.first);
                    }
                    hit = true;
                } else if (part.kind == "fear") {
                    if (creature->isDead()) {
                        continue;
                    }
                    constexpr int kWillSavingThrow = 3;
                    const int fearDc = static_cast<int>(part.first);
                    if (creature->hasEffectImmunity(ImmunityType::Fear)) {
                        // GEARCHECK-1: Fear immunity is a sure save.
                        immuneTo[client.name].push_back("fear");
                        savedNames.push_back(boost::json::value(client.name));
                        hit = true;
                        continue;
                    }
                    bool saved = false;
                    try {
                        saved = creature->rollSavingThrow(kWillSavingThrow, fearDc, SavingThrowType::Fear);
                    } catch (const std::logic_error &) {
                        // A class table with no saving-throw row for this level: roll a bare d20 so
                        // one odd creature cannot abort the area effect halfway through.
                        saved = randomInt(1, 20) >= fearDc;
                    }
                    if (saved) {
                        savedNames.push_back(boost::json::value(client.name));
                    } else {
                        creature->applyEffect(_game.newEffect<FrightenedEffect>(), DurationType::Temporary, part.second);
                        frightenedNames.push_back(boost::json::value(client.name));
                    }
                    hit = true;
                } else if (part.kind == "shocked") {
                    if (!creature->isDead()) {
                        creature->applyShocked(part.first); // COND-1
                    }
                    hit = true;
                } else if (part.kind == "slowed") {
                    if (!creature->isDead()) {
                        creature->applySlowedLevels(static_cast<int>(part.first), part.second); // COND-1
                    }
                    hit = true;
                } else if (part.kind == "exhaustion") {
                    if (!creature->isDead()) {
                        creature->applyExhaustionLevels(static_cast<int>(part.first)); // COND-1
                    }
                    hit = true;
                } else if (part.kind == "check") {
                    if (creature->isDead()) {
                        continue;
                    }
                    // Only crafted gear passes (GEARCHECK-1 decision 2). A player whose
                    // only protection comes from a retail item is unprotected, and named
                    // in "uncrafted" so the host can say why.
                    bool passes = false;
                    bool retailOnly = false;
                    if (part.word == "force_resistance") {
                        const int dc = static_cast<int>(part.first);
                        passes = creature->gearCheckForceResistance() >= dc;
                        retailOnly = !passes && creature->getForceResistance() >= dc;
                    } else if (part.word == "resist") {
                        const int need = static_cast<int>(part.first);
                        const DamageType type = gearCheckDamageTypes().at(part.sub);
                        passes = creature->gearCheckDamageResistance(type) >= need;
                        retailOnly = !passes && creature->gearCheckDamageResistance(type, true) >= need;
                    } else if (part.word == "save") {
                        const int dc = static_cast<int>(part.first);
                        const int save = gearCheckSaves().at(part.sub);
                        try {
                            passes = creature->gearCheckSavingThrow(save) >= dc;
                            retailOnly = !passes && creature->getSavingThrow(save) >= dc;
                        } catch (const std::logic_error &) {
                            // A class table with no saving-throw row for this level: unprotected.
                        }
                    } else {
                        auto immunity = gearCheckImmunities().at(part.word);
                        passes = creature->passesGearCheck(immunity);
                        retailOnly = !passes && creature->hasEffectImmunity(immunity);
                    }
                    if (passes) {
                        protectedNames.push_back(boost::json::value(client.name));
                    } else {
                        unprotectedNames.push_back(boost::json::value(client.name));
                        if (retailOnly) {
                            uncraftedNames.push_back(boost::json::value(client.name));
                        }
                    }
                    hit = true;
                }
            }
            if (hit) {
                hitNames.push_back(boost::json::value(client.name));
            }
        }
        out["ok"] = true;
        if (!venomStacks.empty()) {
            out["venom"] = std::move(venomStacks);
        }
        if (!immuneTo.empty()) {
            boost::json::object immune;
            for (const auto &[name, kinds] : immuneTo) {
                boost::json::array list;
                for (const auto &kind : kinds) {
                    list.push_back(boost::json::value(kind));
                }
                immune[name] = std::move(list);
            }
            out["immune"] = std::move(immune);
        }
        if (!protectedNames.empty() || !unprotectedNames.empty()) {
            out["protected"] = std::move(protectedNames);
            out["unprotected"] = std::move(unprotectedNames);
            if (!uncraftedNames.empty()) {
                out["uncrafted"] = std::move(uncraftedNames);
            }
        }
        if (!savedNames.empty() || !frightenedNames.empty()) {
            out["saved"] = std::move(savedNames);
            out["frightened"] = std::move(frightenedNames);
        }
        out["hit_count"] = static_cast<int>(hitNames.size());
        out["inside_count"] = static_cast<int>(insideNames.size());
        out["hit"] = std::move(hitNames);
        out["inside"] = std::move(insideNames);
        out["missed"] = std::move(missedNames);
        return "";
    }

    // GEARCHECK-1: what a player's gear and effects protect against, read only.
    if (op == "gear_profile") {
        if (args.size() < 2) {
            return "Usage: coopsandbox gear_profile <who_or_id>";
        }
        auto *client = findClient(args[1]);
        std::shared_ptr<Creature> creature;
        if (client) {
            creature = client->guestId ? _game.getObjectById<Creature>(client->guestId) : nullptr;
        } else {
            int objId = 0;
            if (parseInt(args[1], objId) && objId > 0) {
                creature = _game.getObjectById<Creature>(static_cast<uint32_t>(objId));
            }
        }
        if (!creature || !creature->isRuntimeLive()) {
            return "no such creature";
        }
        out["ok"] = true;
        out["id"] = creature->id();
        boost::json::object saves;
        try {
            saves["fortitude"] = creature->getSavingThrow(1);
            saves["reflex"] = creature->getSavingThrow(2);
            saves["will"] = creature->getSavingThrow(3);
        } catch (const std::logic_error &) {
            // A class table with no saving-throw row for this level: report none rather than fail.
        }
        out["saves"] = std::move(saves);
        boost::json::array immunities;
        for (const auto &[name, type] : gearCheckImmunities()) {
            if (creature->hasEffectImmunity(type)) {
                immunities.push_back(boost::json::value(name));
            }
        }
        out["immunities"] = std::move(immunities);
        // GEARCHECK-1: two crafted immunity kinds count at most; the rest are dormant.
        auto immunityName = [](ImmunityType type) -> boost::json::value {
            for (const auto &[name, known] : gearCheckImmunities()) {
                if (known == type) {
                    return boost::json::value(name);
                }
            }
            return boost::json::value(static_cast<int>(type));
        };
        std::vector<ImmunityType> dormantTypes;
        boost::json::array craftedActive;
        for (auto type : creature->craftedImmunities(&dormantTypes)) {
            craftedActive.push_back(immunityName(type));
        }
        boost::json::array craftedDormant;
        for (auto type : dormantTypes) {
            craftedDormant.push_back(immunityName(type));
        }
        out["crafted_immunities"] = std::move(craftedActive);
        out["dormant_immunities"] = std::move(craftedDormant);
        // The checks this player passes: crafted wards (within the cap) and non-item sources only.
        boost::json::array checkPasses;
        for (const auto &[name, type] : gearCheckImmunities()) {
            if (creature->passesGearCheck(type)) {
                checkPasses.push_back(boost::json::value(name));
            }
        }
        out["check_passes"] = std::move(checkPasses);
        static const std::pair<const char *, DamageType> kTypes[] {
            {"physical", DamageType::Physical}, {"acid", DamageType::Acid}, {"cold", DamageType::Cold},
            {"electrical", DamageType::Electrical}, {"fire", DamageType::Fire}, {"sonic", DamageType::Sonic},
            {"ion", DamageType::Ion}, {"blaster", DamageType::Blaster}, {"dark_side", DamageType::DarkSide},
            {"light_side", DamageType::LightSide}, {"universal", DamageType::Universal}};
        boost::json::object resistance;
        int reduction = 0;
        for (const EffectInstance *applied : creature->flatEffects()) {
            if (!applied->hasLiveRuntimeSource()) {
                continue;
            }
            if (applied->type() == EffectType::DamageResistance) {
                int flags = applied->integerParameter(0);
                int amount = applied->integerParameter(1);
                for (const auto &[name, type] : kTypes) {
                    if ((flags & static_cast<int>(type)) == 0) {
                        continue;
                    }
                    auto it = resistance.find(name);
                    int now = it == resistance.end() ? 0 : static_cast<int>(it->value().as_int64());
                    if (amount > now) {
                        resistance[name] = amount;
                    }
                }
            } else if (applied->type() == EffectType::DamageReduction) {
                reduction = std::max(reduction, applied->integerParameter(0));
            }
        }
        out["damage_resistance"] = std::move(resistance);
        out["damage_reduction"] = reduction;
        out["force_resistance"] = creature->getForceResistance();
        // GEARCHECK-1 Void check: Force resistance from crafted gear and non-item sources only.
        out["check_force_resistance"] = creature->gearCheckForceResistance();
        // GEARCHECK-1 Element and Resolve checks: resistances and save totals that
        // count crafted gear and non-item sources only.
        boost::json::object checkResistance;
        for (const auto &[name, type] : gearCheckDamageTypes()) {
            int amount = creature->gearCheckDamageResistance(type);
            if (amount > 0) {
                checkResistance[name] = amount;
            }
        }
        out["check_damage_resistance"] = std::move(checkResistance);
        boost::json::object checkSaves;
        try {
            for (const auto &[name, save] : gearCheckSaves()) {
                checkSaves[name] = creature->gearCheckSavingThrow(save);
            }
        } catch (const std::logic_error &) {
            // A class table with no saving-throw row for this level: report none rather than fail.
        }
        out["check_saves"] = std::move(checkSaves);
        out["dead"] = creature->isDead();
        return "";
    }

    if (op == "inventory") {
        if (args.size() < 2) {
            return "Usage: coopsandbox inventory <who>";
        }
        const bool vendor = args.size() == 3 && args[2] == "vendor";
        HostClient *client = nullptr;
        if (vendor) {
            // Generic name-first lookup can select a guest whose name is a number.
            for (auto &[connection, candidate] : _clients) {
                if (candidate.welcomed && candidate.guestReceived && !candidate.replaced &&
                    std::to_string(candidate.clientId) == args[1]) {
                    client = &candidate;
                    break;
                }
            }
        } else {
            client = findClient(args[1]);
        }
        if (!client) {
            return "no such player";
        }
        auto record = _guests.find(client->name);
        if (record == _guests.end()) {
            return "guest record not found";
        }
        auto creature = client->guestId ? _game.getObjectById<Creature>(client->guestId) : nullptr;
        boost::json::array itemsOut;
        if (creature && creature->isRuntimeLive()) {
            for (const auto &[slot, item] : creature->equipment()) {
                std::string resref = item ? boost::to_lower_copy(itemResRef(*item)) : std::string();
                if (resref.empty()) {
                    continue;
                }
                boost::json::object entry;
                entry["resref"] = resref;
                entry["name"] = item->localizedName();
                entry["tag"] = item->tag();
                entry["stack"] = std::max(1, item->stackSize());
                entry["equipped"] = true;
                entry["slot"] = slot;
                if (item->hasCraftMetadata()) {
                    attachCraftFieldsToInventoryJson(entry, itemCraftMetaFromItem(*item), item->isAttenuated());
                }
                itemsOut.push_back(std::move(entry));
            }
            for (const auto &item : creature->items()) {
                std::string resref = item ? boost::to_lower_copy(itemResRef(*item)) : std::string();
                if (resref.empty()) {
                    continue;
                }
                boost::json::object entry;
                entry["resref"] = resref;
                entry["name"] = item->localizedName();
                entry["tag"] = item->tag();
                entry["stack"] = std::max(1, item->stackSize());
                entry["equipped"] = false;
                entry["slot"] = static_cast<int>(kGuestInventory);
                if (item->hasCraftMetadata()) {
                    attachCraftFieldsToInventoryJson(entry, itemCraftMetaFromItem(*item), item->isAttenuated());
                }
                itemsOut.push_back(std::move(entry));
            }
        } else {
            for (const auto &stored : record->second.items) {
                std::string resref = boost::to_lower_copy(stored.resref);
                if (resref.empty()) {
                    continue;
                }
                boost::json::object entry;
                entry["resref"] = resref;
                entry["name"] = !stored.craft.customName.empty() ? stored.craft.customName : resref;
                entry["tag"] = resref;
                entry["stack"] = std::max(1, static_cast<int>(stored.stack));
                entry["equipped"] = (stored.slot != kGuestInventory);
                entry["slot"] = static_cast<int>(stored.slot);
                if (!stored.craft.empty()) {
                    attachCraftFieldsToInventoryJson(entry, stored.craft, isCraftMetaAttenuated(stored.craft));
                }
                itemsOut.push_back(std::move(entry));
            }
        }
        out["ok"] = true;
        out["guest"] = client->name;
        out["credits"] = record->second.credits;
        out["items"] = std::move(itemsOut);
        if (args.size() == 3 && args[2] == "bank") {
            out["bankItems"] = true;
            out["clientId"] = client->clientId;
        }
        if (vendor) {
            out["clientId"] = client->clientId;
            out["vendorCredits"] = client->vendorCredits;
            out["vendorItem"] = true;
        }
        return "";
    }

    if (op == "take_item" && !bankDeposit) {
        if (bank && args[4] != "-") {
            return "bank: expected a forged recipe";
        }
        if (args.size() < 3) {
            return "Usage: coopsandbox take_item <who> <resref> [count] [craft_id]";
        }
        auto *client = findClient(args[1]);
        if (!client) {
            return "no such player";
        }
        auto record = _guests.find(client->name);
        if (record == _guests.end()) {
            return "guest record not found";
        }
        std::string targetResref = boost::to_lower_copy(boost::trim_copy(args[2]));
        if (targetResref.empty() || targetResref.size() > 16) {
            return "coopsandbox take_item: invalid resref";
        }
        int count = 1;
        if (args.size() >= 4 && (!parseInt(args[3], count) || count < 1 || count > 999)) {
            return "coopsandbox take_item: count must be 1..999";
        }
        std::string targetCraftId = (args.size() >= 5 && args[4] != "-")
                                        ? boost::trim_copy(args[4])
                                        : std::string();
        if (targetCraftId.size() > kMaxCraftIdBytes) {
            return "coopsandbox take_item: invalid craft_id";
        }
        auto matchesLiveItem = [&](const Item &it) {
            if (!boost::iequals(itemResRef(it), targetResref)) {
                return false;
            }
            if (!targetCraftId.empty()) {
                return boost::iequals(it.craftId(), targetCraftId);
            }
            return !it.hasCraftMetadata();
        };
        auto matchesStoredItem = [&](const GuestItem &gi) {
            if (!boost::iequals(gi.resref, targetResref)) {
                return false;
            }
            if (!targetCraftId.empty()) {
                return boost::iequals(gi.craft.craftId, targetCraftId);
            }
            return gi.craft.empty();
        };
        auto creature = client->guestId ? _game.getObjectById<Creature>(client->guestId) : nullptr;
        int removed = 0;
        bool clearedAttuned = false;
        if (creature && creature->isRuntimeLive()) {
            int backpackTotal = 0;
            for (const auto &it : creature->items()) {
                if (it && matchesLiveItem(*it)) {
                    backpackTotal += std::max(1, it->stackSize());
                }
            }
            if (backpackTotal < count) {
                for (const auto &[slot, eq] : creature->equipment()) {
                    (void)slot;
                    if (eq && matchesLiveItem(*eq)) {
                        return "coopsandbox take_item: cannot remove equipped item '" + targetResref + "' (unequip first)";
                    }
                }
                return "coopsandbox take_item: insufficient unequipped quantity of '" + targetResref + "'";
            }
            int remaining = count;
            while (remaining > 0) {
                std::shared_ptr<Item> found;
                for (const auto &it : creature->items()) {
                    if (it && matchesLiveItem(*it)) {
                        found = it;
                        break;
                    }
                }
                if (!found) {
                    break;
                }
                if (found->isAttuned()) {
                    found->setCraftAttuned(false);
                    clearedAttuned = true;
                }
                bool last = false;
                if (!creature->removeItem(found, last)) {
                    break;
                }
                if (last) {
                    _game.destroyRuntimeObjectGraph(found);
                }
                --remaining;
                ++removed;
            }
        } else {
            int backpackTotal = 0;
            bool isEquipped = false;
            for (const auto &stored : record->second.items) {
                if (!matchesStoredItem(stored)) {
                    continue;
                }
                if (stored.slot == kGuestInventory) {
                    backpackTotal += std::max(1, static_cast<int>(stored.stack));
                } else {
                    isEquipped = true;
                }
            }
            if (backpackTotal < count) {
                if (isEquipped) {
                    return "coopsandbox take_item: cannot remove equipped item '" + targetResref + "' (unequip first)";
                }
                return "coopsandbox take_item: insufficient unequipped quantity of '" + targetResref + "'";
            }
            int remaining = count;
            for (auto it = record->second.items.begin(); it != record->second.items.end() && remaining > 0;) {
                if (it->slot == kGuestInventory && matchesStoredItem(*it)) {
                    if ((it->craft.flags & Item::kCraftFlagAttuned) != 0) {
                        it->craft.flags &= static_cast<uint8_t>(~Item::kCraftFlagAttuned);
                        clearedAttuned = true;
                    }
                    int stack = std::max(1, static_cast<int>(it->stack));
                    int take = std::min(stack, remaining);
                    remaining -= take;
                    removed += take;
                    if (take >= stack) {
                        it = record->second.items.erase(it);
                        continue;
                    }
                    it->stack = static_cast<uint16_t>(stack - take);
                }
                ++it;
            }
        }
        client->sheetSent.clear();
        client->inventorySent.clear();
        client->guestSent.clear();
        hostSyncGuest(*client, true);
        hostSendGuestInventory(*client);
        hostSendSheets();
        out["ok"] = true;
        out["guest"] = client->name;
        out["resref"] = targetResref;
        if (!targetCraftId.empty()) {
            out["craftId"] = targetCraftId;
        }
        if (clearedAttuned) {
            out["attunedCleared"] = true;
        }
        out["removed"] = removed;
        return "";
    }

    if (op == "forge_item" || bankDeposit) {
        if (args.size() < 3) {
            return "Usage: coopsandbox forge_item <who> <base64_json>";
        }
        auto *client = findClient(args[1]);
        if (!client) {
            return "no such player";
        }
        auto record = _guests.find(client->name);
        if (record == _guests.end()) {
            return "guest record not found";
        }
        const auto &recipe = bankDeposit ? args[7] : args[2];
        if (recipe.size() > 8192) {
            return "coopsandbox forge_item: payload too large";
        }
        boost::json::value parsed;
        try {
            parsed = boost::json::parse(decodeBase64(recipe));
        } catch (const std::exception &e) {
            return std::string("coopsandbox forge_item: ") + e.what();
        }
        if (!parsed.is_object()) {
            return "coopsandbox forge_item: expected json object";
        }
        const auto &spec = parsed.as_object();
        auto reqStr = [&](const char *key) -> std::string {
            return (spec.contains(key) && spec.at(key).is_string())
                       ? std::string(spec.at(key).as_string())
                       : std::string();
        };
        std::string resref = boost::to_lower_copy(boost::trim_copy(reqStr("resref")));
        std::string craftId = boost::trim_copy(reqStr("craft_id"));
        std::string customName = boost::trim_copy(reqStr("name"));
        std::string makerMark = boost::trim_copy(reqStr("maker_mark"));
        auto utiGff = (resref.empty() || resref.size() > 16)
                          ? nullptr
                          : _game.services().resource.gffs.get(resref, resource::ResType::Uti);
        if (!utiGff) {
            return "coopsandbox forge_item: invalid or unknown item blueprint '" + resref + "'";
        }
        constexpr int kCreatureNaturalSlotMask =
            (1 << InventorySlots::cWeaponL) |
            (1 << InventorySlots::cWeaponR) |
            (1 << InventorySlots::cWeaponB) |
            (1 << InventorySlots::cArmour);
        const int baseItem = utiGff->getInt("BaseItem", -1);
        int equipSlots = 0;
        std::string itemClass;
        std::string bodyVar;
        if (baseItem >= 0) {
            if (auto baseItems = _game.services().resource.twoDas.get("baseitems")) {
                equipSlots = baseItems->getInt(baseItem, "equipableslots", 0);
                itemClass = boost::to_lower_copy(boost::trim_copy(baseItems->getString(baseItem, "itemclass")));
                bodyVar = boost::to_lower_copy(boost::trim_copy(baseItems->getString(baseItem, "bodyvar")));
                if ((equipSlots & kCreatureNaturalSlotMask) != 0) {
                    return "coopsandbox forge_item: creature natural item blueprint '" + resref + "' is forbidden";
                }
            }
        }
        if (craftId.empty() || craftId.size() > kMaxCraftIdBytes ||
            customName.size() > kMaxCraftNameBytes || makerMark.size() > kMaxMakerMarkBytes) {
            return "coopsandbox forge_item: invalid craft_id, name, or maker_mark";
        }
        for (char c : craftId) {
            if (!(std::isalnum(static_cast<unsigned char>(c)) || c == '_' || c == '-')) {
                return "coopsandbox forge_item: invalid character in craft_id";
            }
        }
        auto validSingleLine = [](const std::string &s) {
            return std::all_of(s.begin(), s.end(), [](unsigned char c) { return c >= 0x20; });
        };
        if (!validSingleLine(customName) || !validSingleLine(makerMark)) {
            return "coopsandbox forge_item: control characters forbidden in name/maker_mark";
        }
        int durability = 100;
        if (spec.contains("durability") && (spec.at("durability").is_int64() || spec.at("durability").is_uint64())) {
            durability = static_cast<int>(spec.at("durability").to_number<int64_t>());
            if (durability != Item::kNoDurability && (durability < 0 || durability > 100)) {
                return "coopsandbox forge_item: durability must be 0..100 or 255";
            }
        }
        int flags = 0;
        if (spec.contains("flags") && (spec.at("flags").is_int64() || spec.at("flags").is_uint64())) {
            flags = static_cast<int>(spec.at("flags").to_number<int64_t>());
        }
        const bool rawAttunedFlag = (flags & Item::kCraftFlagAttuned) != 0;
        if (spec.contains("requires_attunement") && spec.at("requires_attunement").is_bool() &&
            spec.at("requires_attunement").as_bool()) {
            flags |= Item::kCraftFlagRequiresAttunement;
        }
        flags &= Item::kCraftFlagKnownMask;
        if ((flags & Item::kCraftFlagRequiresAttunement) == 0) {
            flags &= ~static_cast<int>(Item::kCraftFlagAttuned);
        }
        if ((bank && !bankDeposit) || (args.size() == 4 && args[3] == "vendor")) {
            flags &= ~static_cast<int>(Item::kCraftFlagAttuned);
        }
        int modelVar = -1;
        if (spec.contains("model_var") && !spec.at("model_var").is_null()) {
            if (!(spec.at("model_var").is_int64() || spec.at("model_var").is_uint64())) {
                return "coopsandbox forge_item: model_var must be an integer";
            }
            modelVar = static_cast<int>(spec.at("model_var").to_number<int64_t>());
            if (modelVar < -1 || modelVar > 1000) {
                return "coopsandbox forge_item: model_var out of range";
            }
        }
        auto hasTextureAsset = [&](const std::string &texRef, graphics::TextureUsage usage) -> bool {
            if (texRef.empty()) {
                return false;
            }
            if (_game.services().resource.textures.get(texRef, usage) != nullptr) {
                return true;
            }
            auto &res = _game.services().resource.resources;
            return res.find(resource::ResourceId(texRef, resource::ResType::Tpc)).has_value() ||
                   res.find(resource::ResourceId(texRef, resource::ResType::Tga)).has_value();
        };
        const bool isBodySlot = (equipSlots & (1 << InventorySlots::body)) != 0;
        if (modelVar >= 0) {
            if (modelVar > 255) {
                return "coopsandbox forge_item: model_var out of range";
            }
            if (isBodySlot) {
                return "coopsandbox forge_item: model_var override not valid for body armor; use texture_var";
            }
            if (!itemClass.empty()) {
                const bool uses3dModel = (equipSlots & ((1 << InventorySlots::rightWeapon) |
                                                        (1 << InventorySlots::leftWeapon) |
                                                        (1 << InventorySlots::head))) != 0;
                bool assetOk = false;
                if (uses3dModel) {
                    std::string mdl = str(boost::format("%s_%03d") % itemClass % modelVar);
                    assetOk = (_game.services().resource.models.get(mdl) != nullptr);
                } else {
                    std::string ico = str(boost::format("i%s_%03d") % itemClass % modelVar);
                    assetOk = hasTextureAsset(ico, graphics::TextureUsage::GUI);
                }
                if (!assetOk) {
                    return "coopsandbox forge_item: unverified model_var " + std::to_string(modelVar) + " for '" + resref + "'";
                }
            }
        }

        int textureVar = -1;
        if (spec.contains("texture_var") && !spec.at("texture_var").is_null()) {
            if (!(spec.at("texture_var").is_int64() || spec.at("texture_var").is_uint64())) {
                return "coopsandbox forge_item: texture_var must be an integer";
            }
            textureVar = static_cast<int>(spec.at("texture_var").to_number<int64_t>());
            if (textureVar != -1 && (textureVar < 1 || textureVar > 99)) {
                return "coopsandbox forge_item: texture_var out of range";
            }
        }
        if (textureVar >= 0) {
            if (!isBodySlot) {
                return "coopsandbox forge_item: texture_var only valid for body armor";
            }
            bool texOk = false;
            if (!bodyVar.empty()) {
                for (const char *prefix : {"pmb", "pfb"}) {
                    std::string tex = str(boost::format("%s%s%02d") % prefix % bodyVar % textureVar);
                    if (hasTextureAsset(tex, graphics::TextureUsage::MainTex)) {
                        texOk = true;
                        break;
                    }
                }
                if (!texOk) {
                    if (auto live = client->guestId ? _game.getObjectById<Creature>(client->guestId) : nullptr) {
                        if (auto app2da = _game.services().resource.twoDas.get("appearance")) {
                            int effApp = live->appearance();
                            if (effApp >= 0 && effApp < app2da->getRowCount()) {
                                std::string baseTex = boost::to_lower_copy(app2da->getString(effApp, "tex" + bodyVar));
                                if (!baseTex.empty()) {
                                    std::string tex = str(boost::format("%s%02d") % baseTex % textureVar);
                                    texOk = hasTextureAsset(tex, graphics::TextureUsage::MainTex);
                                }
                            }
                        }
                    }
                }
            } else if (!itemClass.empty()) {
                std::string ico = str(boost::format("i%s_%03d") % itemClass % textureVar);
                texOk = hasTextureAsset(ico, graphics::TextureUsage::GUI);
            }
            if (!texOk) {
                return "coopsandbox forge_item: unverified texture_var " + std::to_string(textureVar) + " for '" + resref + "'";
            }
        }

        std::string setPlanetRaw = boost::trim_copy(reqStr("set_planet"));
        uint8_t setId = 0;
        if (!setPlanetRaw.empty()) {
            setId = Item::craftedSetIdFromPlanet(setPlanetRaw);
            if (setId == 0) {
                return "coopsandbox forge_item: unknown set_planet '" + setPlanetRaw + "'";
            }
        }
        if (spec.contains("set_id") && !spec.at("set_id").is_null()) {
            if (!(spec.at("set_id").is_int64() || spec.at("set_id").is_uint64())) {
                return "coopsandbox forge_item: set_id must be an integer";
            }
            int rawSetId = static_cast<int>(spec.at("set_id").to_number<int64_t>());
            if (rawSetId < 0 || rawSetId > Item::kMaxCraftedSetId) {
                return "coopsandbox forge_item: set_id out of range";
            }
            if (setId != 0 && rawSetId != 0 && static_cast<uint8_t>(rawSetId) != setId) {
                return "coopsandbox forge_item: conflicting set_planet and set_id";
            }
            if (rawSetId > 0) {
                setId = static_cast<uint8_t>(rawSetId);
            }
        }
        bool wantEquip = spec.contains("equip") && spec.at("equip").is_bool() && spec.at("equip").as_bool();

        std::vector<Item::PropertyEntry> customProps;
        if (spec.contains("props")) {
            if (!spec.at("props").is_array()) {
                return "coopsandbox forge_item: props must be array";
            }
            const auto &parr = spec.at("props").as_array();
            if (parr.size() > Item::kMaxCustomProperties) {
                return "coopsandbox forge_item: props exceeds max " + std::to_string(Item::kMaxCustomProperties);
            }
            const bool k2Available = _game.isTSL() || _game.services().resource.k2Merge != nullptr;
            for (const auto &pv : parr) {
                if (!pv.is_object()) {
                    return "coopsandbox forge_item: each prop must be object";
                }
                Item::PropertyEntry entry;
                std::string perr;
                if (!buildAllowlistedCraftProperty(_game.services(), pv.as_object(), entry, perr, k2Available)) {
                    return "coopsandbox forge_item: " + perr;
                }
                customProps.push_back(entry);
            }
            // GEARCHECK-1: a crafted item carries two immunities at most; a third could never be active.
            int immunities = static_cast<int>(std::count_if(customProps.begin(), customProps.end(), [](const Item::PropertyEntry &p) {
                return static_cast<ItemProperty>(p.propertyName) == ItemProperty::Immunity;
            }));
            if (immunities > gearcheck::kMaxImmunitiesPerCraftedItem) {
                return "coopsandbox forge_item: a crafted item carries at most " +
                       std::to_string(gearcheck::kMaxImmunitiesPerCraftedItem) + " immunities";
            }
            int activateCount = static_cast<int>(std::count_if(customProps.begin(), customProps.end(), [](const Item::PropertyEntry &p) {
                return static_cast<ItemProperty>(p.propertyName) == ItemProperty::ActivateItem;
            }));
            if (activateCount > 1) {
                return "coopsandbox forge_item: a crafted item carries at most 1 activate_gadget property";
            }
        }

        net::ItemCraftMeta meta;
        meta.craftId = craftId;
        meta.customName = customName;
        meta.makerMark = makerMark;
        meta.flags = static_cast<uint8_t>(flags);
        meta.durability = static_cast<uint8_t>(durability);
        meta.modelVar = (modelVar >= 0) ? static_cast<int16_t>(modelVar) : -1;
        meta.textureVar = (textureVar >= 0) ? static_cast<int16_t>(textureVar) : -1;
        meta.setId = setId;
        for (const auto &p : customProps) {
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

        if (bankDeposit) {
            // The recipe is interpreted by the withdrawal parser above. Compare
            // the actual saved properties, including proc chances, before removal.
            // Bank deposits strip kCraftFlagAttuned on transfer, so normalize that
            // bit on the stored copy and reject recipes attempting to keep it set.
            const auto &items = record->second.items;
            auto sameId = [&](const GuestItem &item) { return boost::iequals(item.craft.craftId, craftId); };
            const auto it = std::find_if(items.begin(), items.end(), sameId);
            net::ItemCraftMeta storedNorm;
            if (it != items.end()) {
                storedNorm = it->craft;
                storedNorm.flags &= static_cast<uint8_t>(~Item::kCraftFlagAttuned);
            }
            if (args[2] != resref || args[3] != "1" || args[4] != craftId ||
                it == items.end() || std::count_if(items.begin(), items.end(), sameId) != 1 ||
                it->slot != kGuestInventory || it->stack != 1 || !boost::iequals(it->resref, resref) ||
                rawAttunedFlag || (meta.flags & Item::kCraftFlagAttuned) != 0 || !(storedNorm == meta)) {
                out["ok"] = true;
                out["guest"] = client->name;
                out["resref"] = resref;
                out["craftId"] = craftId;
                out["removed"] = 0;
                return "";
            }
            return hostSandboxOp({"take_item", args[1], resref, "1", craftId}, out);
        }
        if ((bank || (args.size() == 4 && args[3] == "vendor")) &&
            !vendorItemFits(record->second, GuestItem {resref, 1, kGuestInventory, 0, static_cast<int16_t>(modelVar), meta})) {
            if (bank) {
                out["ok"] = true;
                out["guest"] = client->name;
                out["resref"] = resref;
                out["craftId"] = craftId;
                out["noSpace"] = true;
                return "";
            }
            return "coopsandbox forge_item: no saved inventory space";
        }
        auto creature = client->guestId ? _game.getObjectById<Creature>(client->guestId) : nullptr;
        uint32_t itemId = 0;
        bool equippedNow = false;
        bool attenuatedNow = false;
        uint8_t finalFlags = meta.flags;
        std::string finalName = !customName.empty() ? customName : resref;
        if (creature && creature->isRuntimeLive()) {
            auto item = _game.newItemFromBlueprint(resref);
            if (!item) {
                return "coopsandbox forge_item: failed to instantiate blueprint '" + resref + "'";
            }
            if (modelVar >= 0) {
                item->setModelVariation(modelVar);
            }
            applyItemCraftMeta(*item, meta);
            itemId = item->id();
            finalName = item->localizedName();
            finalFlags = item->craftFlags();
            attenuatedNow = item->isAttenuated();
            if (wantEquip) {
                static constexpr std::array<int, 9> kEquipSlots {{
                    InventorySlots::body,
                    InventorySlots::rightWeapon,
                    InventorySlots::leftWeapon,
                    InventorySlots::head,
                    InventorySlots::hands,
                    InventorySlots::leftArm,
                    InventorySlots::rightArm,
                    InventorySlots::belt,
                    InventorySlots::implant,
                }};
                for (int slot : kEquipSlots) {
                    if (item->isEquippable(slot) &&
                        !creature->getEquippedItem(slot) &&
                        getItemUseRestriction(*creature, *item) == EquipmentCandidateReason::None) {
                        equippedNow = creature->equip(slot, item);
                        if (equippedNow) {
                            break;
                        }
                    }
                }
            }
            if (!equippedNow) {
                creature->addItem(item);
            }
            creature->refreshEquippedItems();
        } else if (record->second.items.size() < kMaxGuestItems) {
            attenuatedNow = isCraftMetaAttenuated(meta);
            record->second.items.push_back({
                resref,
                1,
                kGuestInventory,
                0,
                static_cast<int16_t>(modelVar),
                meta,
            });
        } else {
            return "coopsandbox forge_item: guest inventory full";
        }
        client->sheetSent.clear();
        client->inventorySent.clear();
        client->guestSent.clear();
        hostSyncGuest(*client, true);
        hostSendGuestInventory(*client);
        hostSendSheets();
        out["ok"] = true;
        out["guest"] = client->name;
        out["id"] = itemId;
        out["resref"] = resref;
        out["craftId"] = craftId;
        out["name"] = finalName;
        out["propCount"] = static_cast<int>(customProps.size());
        out["equipped"] = equippedNow;
        out["flags"] = static_cast<int>(finalFlags);
        out["requiresAttunement"] = (finalFlags & Item::kCraftFlagRequiresAttunement) != 0;
        out["attuned"] = (finalFlags & Item::kCraftFlagAttuned) != 0;
        out["durability"] = durability;
        out["attenuated"] = attenuatedNow;
        if (meta.modelVar >= 0) {
            out["modelVar"] = static_cast<int>(meta.modelVar);
        }
        if (meta.textureVar >= 0) {
            out["textureVar"] = static_cast<int>(meta.textureVar);
        }
        if (meta.setId != 0) {
            out["setId"] = static_cast<int>(meta.setId);
            out["setPlanet"] = Item::craftedSetPlanetName(meta.setId);
            out["setName"] = Item::craftedSetDisplayName(meta.setId);
        }
        return "";
    }

    if (op == "item_durability") {
        if (args.size() < 5) {
            return "Usage: coopsandbox item_durability <who> <craft_id|all_equipped> <delta|set> <value>";
        }
        auto *client = findClient(args[1]);
        if (!client) {
            return "no such player";
        }
        auto record = _guests.find(client->name);
        if (record == _guests.end()) {
            return "guest record not found";
        }
        std::string targetSpec = boost::trim_copy(args[2]);
        std::string mode = boost::to_lower_copy(boost::trim_copy(args[3]));
        int val = 0;
        if ((mode != "delta" && mode != "set") || !parseInt(args[4], val)) {
            return "coopsandbox item_durability: expected <delta|set> <int>";
        }
        bool allEquipped = boost::iequals(targetSpec, "all_equipped");
        auto applyNewDurability = [&](uint8_t cur) -> uint8_t {
            if (cur == Item::kNoDurability) {
                return Item::kNoDurability;
            }
            int next = (mode == "set") ? val : (static_cast<int>(cur) + val);
            return static_cast<uint8_t>(std::clamp(next, 0, 100));
        };
        boost::json::array updated;
        auto creature = client->guestId ? _game.getObjectById<Creature>(client->guestId) : nullptr;
        bool anyChanged = false;
        if (creature && creature->isRuntimeLive()) {
            auto touchItem = [&](const std::shared_ptr<Item> &it) {
                if (!it || !it->hasCraftMetadata() || it->durability() == Item::kNoDurability) {
                    return;
                }
                if (!allEquipped && !boost::iequals(it->craftId(), targetSpec)) {
                    return;
                }
                uint8_t next = applyNewDurability(it->durability());
                it->setCraftDurability(next);
                anyChanged = true;
                boost::json::object row;
                row["craftId"] = it->craftId();
                row["name"] = it->localizedName();
                row["durability"] = static_cast<int>(it->durability());
                row["attenuated"] = it->isAttenuated();
                updated.push_back(std::move(row));
            };
            for (const auto &[slot, eq] : creature->equipment()) {
                (void)slot;
                touchItem(eq);
            }
            if (!allEquipped) {
                for (const auto &it : creature->items()) {
                    touchItem(it);
                }
            }
            if (anyChanged) {
                creature->refreshEquippedItems();
            }
        } else {
            for (auto &stored : record->second.items) {
                if (stored.craft.empty() || stored.craft.durability == Item::kNoDurability) {
                    continue;
                }
                if (allEquipped) {
                    if (stored.slot == kGuestInventory) {
                        continue;
                    }
                } else if (!boost::iequals(stored.craft.craftId, targetSpec)) {
                    continue;
                }
                uint8_t next = applyNewDurability(stored.craft.durability);
                stored.craft.durability = next;
                if (next < 20) {
                    stored.craft.flags |= Item::kCraftFlagAttenuated;
                } else {
                    stored.craft.flags &= static_cast<uint8_t>(~Item::kCraftFlagAttenuated);
                }
                anyChanged = true;
                boost::json::object row;
                row["craftId"] = stored.craft.craftId;
                row["name"] = !stored.craft.customName.empty() ? stored.craft.customName : stored.resref;
                row["durability"] = static_cast<int>(next);
                row["attenuated"] = isCraftMetaAttenuated(stored.craft);
                updated.push_back(std::move(row));
            }
        }
        if (anyChanged) {
            client->sheetSent.clear();
            client->inventorySent.clear();
            client->guestSent.clear();
            hostSyncGuest(*client, true);
            hostSendGuestInventory(*client);
            hostSendSheets();
        }
        out["ok"] = true;
        out["guest"] = client->name;
        out["updated"] = std::move(updated);
        return "";
    }

    if (op == "item_attune") {
        if (args.size() != 4) {
            return "Usage: coopsandbox item_attune <who> <craft_id> <on|off>";
        }
        auto *client = findClient(args[1]);
        if (!client) {
            return "no such player";
        }
        auto record = _guests.find(client->name);
        if (record == _guests.end()) {
            return "guest record not found";
        }
        std::string targetCraftId = boost::trim_copy(args[2]);
        std::string mode = boost::to_lower_copy(boost::trim_copy(args[3]));
        if (targetCraftId.empty() || targetCraftId == "-" || targetCraftId.size() > kMaxCraftIdBytes) {
            return "coopsandbox item_attune: invalid craft_id";
        }
        if (mode != "on" && mode != "off") {
            return "coopsandbox item_attune: expected on or off";
        }
        const bool wantAttuned = (mode == "on");
        auto creature = client->guestId ? _game.getObjectById<Creature>(client->guestId) : nullptr;
        std::string itemName;
        uint8_t resultFlags = 0;
        bool resultAttenuated = false;
        if (creature && creature->isRuntimeLive()) {
            std::shared_ptr<Item> matched;
            for (const auto &[slot, eq] : creature->equipment()) {
                (void)slot;
                if (eq && eq->hasCraftMetadata() && boost::iequals(eq->craftId(), targetCraftId)) {
                    matched = eq;
                    break;
                }
            }
            if (!matched) {
                for (const auto &it : creature->items()) {
                    if (it && it->hasCraftMetadata() && boost::iequals(it->craftId(), targetCraftId)) {
                        matched = it;
                        break;
                    }
                }
            }
            if (!matched) {
                return "coopsandbox item_attune: forged item '" + targetCraftId + "' not found on " + client->name;
            }
            if (wantAttuned && !matched->requiresAttunement()) {
                return "coopsandbox item_attune: item '" + targetCraftId + "' does not require attunement";
            }
            matched->setCraftAttuned(wantAttuned);
            creature->refreshEquippedItems();
            itemName = matched->localizedName();
            resultFlags = matched->craftFlags();
            resultAttenuated = matched->isAttenuated();
        } else {
            GuestItem *matched = nullptr;
            for (auto &stored : record->second.items) {
                if (!stored.craft.empty() && boost::iequals(stored.craft.craftId, targetCraftId)) {
                    matched = &stored;
                    break;
                }
            }
            if (!matched) {
                return "coopsandbox item_attune: forged item '" + targetCraftId + "' not found on " + client->name;
            }
            if (wantAttuned && (matched->craft.flags & Item::kCraftFlagRequiresAttunement) == 0) {
                return "coopsandbox item_attune: item '" + targetCraftId + "' does not require attunement";
            }
            if (wantAttuned) {
                matched->craft.flags |= Item::kCraftFlagAttuned;
            } else {
                matched->craft.flags &= static_cast<uint8_t>(~Item::kCraftFlagAttuned);
            }
            itemName = !matched->craft.customName.empty() ? matched->craft.customName : matched->resref;
            resultFlags = matched->craft.flags;
            resultAttenuated = isCraftMetaAttenuated(matched->craft);
        }
        client->sheetSent.clear();
        client->inventorySent.clear();
        client->guestSent.clear();
        hostSyncGuest(*client, true);
        hostSendGuestInventory(*client);
        hostSendSheets();
        out["ok"] = true;
        out["guest"] = client->name;
        out["craftId"] = targetCraftId;
        out["name"] = itemName;
        out["craftFlags"] = static_cast<int>(resultFlags);
        out["requiresAttunement"] = (resultFlags & Item::kCraftFlagRequiresAttunement) != 0;
        out["attuned"] = (resultFlags & Item::kCraftFlagAttuned) != 0;
        out["attenuated"] = resultAttenuated;
        return "";
    }

    if (op == "respec") {
        if (args.size() < 2) {
            return "Usage: coopsandbox respec <who>";
        }
        auto *client = findClient(args[1]);
        if (!client) {
            return "no such player";
        }
        auto record = _guests.find(client->name);
        if (record == _guests.end()) {
            return "guest record not found";
        }
        auto &guest = record->second;
        auto creature = client->guestId ? _game.getObjectById<Creature>(client->guestId) : nullptr;
        CreatureAttributes attrs = (creature && creature->isRuntimeLive())
                                       ? creature->attributes()
                                       : guestAttributes(_game, guest);
        ClassType baseType = ClassType::Soldier;
        if (!attrs.classLevels().empty() && attrs.classLevels().front().first) {
            baseType = attrs.classLevels().front().first->type();
        }
        auto baseClazz = _game.services().game.classes.get(baseType);
        if (!baseClazz) {
            baseClazz = _game.services().game.classes.get(ClassType::Soldier);
        }
        if (!baseClazz) {
            return "coopsandbox respec: base class did not load";
        }

        CreatureAttributes fresh;
        fresh.addClassLevels(baseClazz.get(), 1);
        const auto &defAttrs = baseClazz->defaultAttributes();
        for (int a = 0; a < kAbilityCount; ++a) {
            Ability ab = static_cast<Ability>(a);
            int score = defAttrs.getAbilityScore(ab);
            fresh.setAbilityScore(ab, std::clamp(score, 8, 18));
        }
        baseClazz->grantFeatsUpToLevel(fresh, 1);
        if (_game.services().game.spells.get(static_cast<SpellType>(tactical_abilities::kTacticalRoll))) {
            for (int sid : tactical_abilities::abilitiesDue(fresh, guest.goodEvil)) {
                fresh.addSpell(static_cast<SpellType>(sid));
            }
        }

        int newBaseHp = std::clamp(baseClazz->hitdie(), 1, 32767);
        int newBaseFp = std::clamp(baseClazz->forcePointsPerLevel(), 0, 32767);
        guest.baseHp = static_cast<int16_t>(newBaseHp);
        guest.baseFp = static_cast<int16_t>(newBaseFp);

        if (creature && creature->isRuntimeLive()) {
            if (creature->temporaryHitPoints() > 0 &&
                creature->currentHitPoints() <= creature->temporaryHitPoints()) {
                creature->setCurrentHitPoints(creature->temporaryHitPoints() + 1);
            }
            creature->resetForce3State();
            creature->resetForce4State();
            creature->attributes() = fresh;
            int fpDelta = newBaseFp - creature->forcePoints();
            if (fpDelta != 0) {
                creature->addBaseForcePoints(fpDelta);
            }
            creature->recalculateForcePoints();
            creature->setCurrentForcePoints(creature->maxForcePoints());
            restoreLiveGuestVitalityAfterBuildChange(*creature, guest.baseHp, guest.name);
            creature->setXP(guest.xp);
            creature->removeChargePool(sw5e::kSuperiorityPoolId);
            creature->removeChargePool(sw5e::kLuckPoolId);
            creature->removeChargePool(sw5e::kGalvanizingPoolId);
            creature->removeChargePool(sw5e::kSnappyInterjectionPoolId);
            creature->removeChargePool(sw5e::kStrokeOfLuckPoolId);
            creature->removeChargePool(sw5e::kOverwhelmingPresencePoolId);
            creature->removeChargePool(sw5e::kChannelForcePoolId);
            creature->removeChargePool(sw5e::kSecondWindPoolId);
            creature->removeChargePool(sw5e::kTechPointsPoolId);
            creature->armManeuver(0, 0.0f);
            creature->clearReactionManeuver();
            creature->setCommanderAttackForfeit(false);
            creature->recordLandedManeuver(0, 0);
            creature->resetCombat5State();
            creature->resetCombat4State();
            creature->resetProg1State();
            creature->resetCombat6State();
            creature->endConcentration(nullptr);
            creature->clearKoltoDispenserZone();
            creature->clearTargetLock();
            creature->resetForce2State();
            creature->clearOrigin();
            creature->syncSuperiorityPool();
            creature->syncSpeciesTraitsState();
        }
        guest.chargePools.erase(
            std::remove_if(guest.chargePools.begin(), guest.chargePools.end(), [](const auto &p) {
                return p.id == sw5e::kSuperiorityPoolId ||
                       p.id == sw5e::kLuckPoolId ||
                       p.id == sw5e::kGalvanizingPoolId ||
                       p.id == sw5e::kSnappyInterjectionPoolId ||
                       p.id == sw5e::kStrokeOfLuckPoolId ||
                       p.id == sw5e::kOverwhelmingPresencePoolId ||
                       p.id == sw5e::kChannelForcePoolId ||
                       p.id == sw5e::kSecondWindPoolId ||
                       p.id == sw5e::kTechPointsPoolId ||
                       p.id == sw5e::kSpeciesSecondHeartPoolId ||
                       p.id == sw5e::kSpeciesHitDicePoolId ||
                       p.id == sw5e::kSpeciesSavingFacePoolId ||
                       p.id == sw5e::kSpeciesDefiantPoolId ||
                       p.id == sw5e::kSpeciesInkCloudPoolId ||
                       p.id == sw5e::kSpeciesFearsomeRoarPoolId ||
                       p.id == sw5e::kSpeciesVenomousClawsPoolId ||
                       p.id == sw5e::kForceBondSharePoolId;
            }),
            guest.chargePools.end());
        writeAttributes(fresh, guest);
        guest.originId.clear();
        guest.originSkillMask = 0;
        hostApplyDestinyToGuest(client->name, creature.get(), &guest);
        hostApplyAlignBoonsToGuest(client->name, creature.get(), &guest);
        guest.currentHp = (creature && creature->isRuntimeLive())
                              ? static_cast<int16_t>(std::min(32767, std::max(1, creature->currentHitPoints() - creature->temporaryHitPoints())))
                              : guest.baseHp;

        client->sheetSent.clear();
        client->inventorySent.clear();
        client->guestSent.clear();
        hostSyncGuest(*client, true);
        hostSendGuestInventory(*client);
        hostSendSheets();
        out["ok"] = true;
        out["guest"] = client->name;
        out["level"] = 1;
        out["base_class"] = baseClazz->name();
        out["xp"] = guest.xp;
        out["level_up_pending"] = (creature && creature->isRuntimeLive()) ? creature->isLevelUpPending() : (guest.xp >= 1000);
        return "";
    }

    if (op == "taunt") {
        if (args.size() < 3) {
            return "Usage: coopsandbox taunt <who> <npc_cid>";
        }
        auto *client = findClient(args[1]);
        if (!client) {
            return "no such player";
        }
        auto player = client->guestId ? _game.getObjectById<Creature>(client->guestId) : nullptr;
        if (!player || !player->isRuntimeLive() || player->isDead()) {
            return "target player not live";
        }
        int npcCid = 0;
        if (!parseInt(args[2], npcCid) || npcCid <= 0) {
            return "coopsandbox taunt: invalid npc_cid";
        }
        auto npc = _game.getObjectById<Creature>(static_cast<uint32_t>(npcCid));
        if (!npc || !npc->isRuntimeLive() || npc->isDead()) {
            return "npc not live";
        }
        npc->clearAllActions(true);
        npc->setFaction(Faction::Hostile1);
        npc->addAction(_game.newAction<AttackObjectAction>(player));
        out["ok"] = true;
        out["guest"] = client->name;
        out["npc_cid"] = npcCid;
        out["target_cid"] = static_cast<int>(player->id());
        return "";
    }

    if (op == "set_practice") {
        if (args.size() < 3) {
            return "Usage: coopsandbox set_practice <obj_id> <0|1>";
        }
        int objId = 0;
        int flag = 0;
        if (!parseInt(args[1], objId) || objId <= 0 || !parseInt(args[2], flag) || (flag != 0 && flag != 1)) {
            return "coopsandbox set_practice: invalid argument";
        }
        auto creature = _game.getObjectById<Creature>(static_cast<uint32_t>(objId));
        if (!creature || !creature->isRuntimeLive()) {
            return "no such creature";
        }
        creature->setPracticeActor(flag == 1);
        out["ok"] = true;
        out["id"] = creature->id();
        out["practice"] = creature->isPracticeActor();
        return "";
    }

    if (op == "combat_stats") {
        if (args.size() < 2) {
            return "Usage: coopsandbox combat_stats <who_or_id> [reset]";
        }
        auto *client = findClient(args[1]);
        std::shared_ptr<Creature> creature;
        if (client) {
            creature = client->guestId ? _game.getObjectById<Creature>(client->guestId) : nullptr;
        } else {
            int objId = 0;
            if (parseInt(args[1], objId) && objId > 0) {
                creature = _game.getObjectById<Creature>(static_cast<uint32_t>(objId));
            }
        }
        if (!creature) {
            return "no such creature";
        }
        const auto &cs = creature->combatStats();
        out["ok"] = true;
        out["id"] = creature->id();
        out["damage_dealt"] = cs.damageDealt;
        out["damage_taken"] = cs.damageTaken;
        out["hits_landed"] = cs.hitsLanded;
        out["crits_landed"] = cs.critsLanded;
        out["shots_deflected"] = cs.shotsDeflected;
        out["attacks_parried"] = cs.attacksParried;
        out["bolts_redirected"] = cs.boltsRedirected;
        if (args.size() >= 3 && args[2] == "reset") {
            creature->resetCombatStats();
            out["reset"] = true;
        }
        return "";
    }

    if (op == "npc_trait") {
        if (args.size() < 3) {
            return "Usage: coopsandbox npc_trait <obj_id> <base64_json>";
        }
        int objIdInt = 0;
        if (!parseInt(args[1], objIdInt) || objIdInt <= 0) {
            return "coopsandbox npc_trait: invalid object id";
        }
        auto creature = _game.getObjectById<Creature>(static_cast<uint32_t>(objIdInt));
        if (!creature || !creature->isRuntimeLive()) {
            return "coopsandbox npc_trait: no such creature";
        }
        if (isPlayerControlled(creature->id()) || isStandIn(creature->id()) || _game.party().isMember(*creature)) {
            return "coopsandbox npc_trait: cannot apply traits to a player or party member";
        }
        const auto mercIt = _sandboxInteractables.find(creature->id());
        if ((mercIt != _sandboxInteractables.end() && boost::istarts_with(mercIt->second, "merc_")) ||
            boost::istarts_with(creature->tag(), "merc_")) {
            return "coopsandbox npc_trait: cannot apply traits to a mercenary";
        }
        if (creature->faction() == Faction::Player ||
            creature->faction() == Faction::Friendly1 ||
            creature->faction() == Faction::Friendly2) {
            return "coopsandbox npc_trait: cannot apply traits to a friendly or player-faction creature";
        }
        if (creature->isDead()) {
            return "coopsandbox npc_trait: creature is dead";
        }

        auto isCreatureWeaponItem = [](const Item &it) {
            return it.isEquippable(InventorySlots::cWeaponL) ||
                   it.isEquippable(InventorySlots::cWeaponR) ||
                   it.isEquippable(InventorySlots::cWeaponB);
        };
        auto existingHide = creature->getEquippedItem(InventorySlots::cArmour);
        std::vector<std::shared_ptr<Item>> claws;
        for (int slot : {InventorySlots::cWeaponL, InventorySlots::cWeaponR, InventorySlots::cWeaponB}) {
            auto claw = creature->getEquippedItem(slot);
            if (claw && std::find(claws.begin(), claws.end(), claw) == claws.end()) {
                claws.push_back(std::move(claw));
            }
        }
        // Retail creature UTC claws (baseitems rows 81-83, equipableslots 0x1C030) are loaded by
        // Creature::deserializeEquipment into rightWeapon/leftWeapon; accept only creature-slottable weapons here.
        for (int slot : {InventorySlots::rightWeapon, InventorySlots::leftWeapon}) {
            auto w = creature->getEquippedItem(slot);
            if (w && isCreatureWeaponItem(*w) && std::find(claws.begin(), claws.end(), w) == claws.end()) {
                claws.push_back(std::move(w));
            }
        }
        if (!existingHide && claws.empty()) {
            return "coopsandbox npc_trait: creature has no hide and no claws";
        }

        if (args[2].size() > 8192) {
            return "coopsandbox npc_trait: payload too large";
        }
        boost::json::value parsed;
        try {
            parsed = boost::json::parse(decodeBase64(args[2]));
        } catch (const std::exception &e) {
            return std::string("coopsandbox npc_trait: ") + e.what();
        }
        if (!parsed.is_object()) {
            return "coopsandbox npc_trait: expected json object";
        }
        const auto &spec = parsed.as_object();
        for (const auto &kv : spec) {
            const auto k = kv.key();
            if (k != "hide" && k != "claws" && k != "pack_tactics" &&
                k != "no_heal" && k != "half_damage_when_bloodied") {
                return "coopsandbox npc_trait: unknown key '" + std::string(k) + "'";
            }
        }

        const bool k2Available = _game.isTSL() || _game.services().resource.k2Merge != nullptr;
        auto parsePropArray = [&](const char *fieldName, std::vector<Item::PropertyEntry> &dst) -> std::string {
            if (!spec.contains(fieldName)) {
                return "";
            }
            const auto &val = spec.at(fieldName);
            if (!val.is_array()) {
                return std::string("coopsandbox npc_trait: ") + fieldName + " must be array";
            }
            const auto &arr = val.as_array();
            if (arr.size() > Item::kMaxCustomProperties) {
                return std::string("coopsandbox npc_trait: ") + fieldName +
                       " exceeds max " + std::to_string(Item::kMaxCustomProperties);
            }
            for (const auto &pv : arr) {
                if (!pv.is_object()) {
                    return std::string("coopsandbox npc_trait: each ") + fieldName + " prop must be object";
                }
                Item::PropertyEntry entry;
                std::string perr;
                if (!buildAllowlistedCraftProperty(_game.services(), pv.as_object(), entry, perr, k2Available, /*npc=*/true)) {
                    return std::string("coopsandbox npc_trait: ") + perr;
                }
                dst.push_back(entry);
            }
            return "";
        };

        std::vector<Item::PropertyEntry> hideProps;
        if (std::string perr = parsePropArray("hide", hideProps); !perr.empty()) {
            return perr;
        }
        std::vector<Item::PropertyEntry> clawProps;
        if (std::string perr = parsePropArray("claws", clawProps); !perr.empty()) {
            return perr;
        }
        if (!clawProps.empty() && claws.empty()) {
            return "coopsandbox npc_trait: creature has no claws for claw properties";
        }

        auto parseBoolOpt = [&](const char *fieldName, bool &hasVal, bool &valOut) -> std::string {
            if (!spec.contains(fieldName)) {
                return "";
            }
            if (!spec.at(fieldName).is_bool()) {
                return std::string("coopsandbox npc_trait: ") + fieldName + " must be boolean";
            }
            hasVal = true;
            valOut = spec.at(fieldName).as_bool();
            return "";
        };
        bool hasPackTactics = false, packTactics = false;
        bool hasNoHeal = false, noHeal = false;
        bool hasHalfDamageBloodied = false, halfDamageBloodied = false;
        if (std::string perr = parseBoolOpt("pack_tactics", hasPackTactics, packTactics); !perr.empty()) {
            return perr;
        }
        if (std::string perr = parseBoolOpt("no_heal", hasNoHeal, noHeal); !perr.empty()) {
            return perr;
        }
        if (std::string perr = parseBoolOpt("half_damage_when_bloodied", hasHalfDamageBloodied, halfDamageBloodied); !perr.empty()) {
            return perr;
        }

        if (!hideProps.empty() && (!existingHide || existingHide->craftId() != "foe1_hide")) {
            // Always synthesize a clean zero-base-property hide from baseitems.2da so retail g_i_crhide001
            // built-in DR/immunities never contaminate FOE-1 creature trait packages.
            std::shared_ptr<Item> hide;
            if (auto baseItems = _game.services().resource.twoDas.get("baseitems")) {
                int hideBaseRow = -1;
                const int wantSlotMask = 1 << InventorySlots::cArmour;
                for (int row = 0; row < baseItems->getRowCount(); ++row) {
                    if ((baseItems->getInt(row, "equipableslots", 0) & wantSlotMask) != 0) {
                        hideBaseRow = row;
                        break;
                    }
                }
                if (hideBaseRow >= 0) {
                    auto gff = resource::Gff::Builder()
                                   .field(resource::Gff::Field::newInt("BaseItem", hideBaseRow))
                                   .field(resource::Gff::Field::newCExoString("Tag", "foe1_hide"))
                                   .build();
                    hide = _game.newItem(*gff, SerializedIdentityContext::templateResource("foe1_hide"));
                }
            }
            if (!hide || !hide->isEquippable(InventorySlots::cArmour)) {
                if (hide && hide->isRuntimeLive()) {
                    _game.destroyRuntimeObjectGraph(hide);
                }
                return "coopsandbox npc_trait: failed to equip creature hide";
            }
            std::shared_ptr<Item> retiredHide;
            if (existingHide) {
                retiredHide = creature->takeEquippedItem(existingHide);
            }
            if (!creature->equip(InventorySlots::cArmour, hide)) {
                if (hide->isRuntimeLive()) {
                    _game.destroyRuntimeObjectGraph(hide);
                }
                if (retiredHide) {
                    creature->equip(InventorySlots::cArmour, retiredHide);
                }
                return "coopsandbox npc_trait: failed to equip creature hide";
            }
            if (retiredHide && retiredHide->isRuntimeLive()) {
                _game.destroyRuntimeObjectGraph(retiredHide);
            }
            existingHide = std::move(hide);
        }

        if (!hideProps.empty() && existingHide) {
            existingHide->setCraftMetadata("foe1_hide", "", "", 0, Item::kNoDurability, hideProps);
        }
        if (!clawProps.empty()) {
            for (const auto &claw : claws) {
                claw->setCraftMetadata("foe1_claw", "", "", 0, Item::kNoDurability, clawProps);
            }
        }
        if (hasPackTactics) {
            creature->setPackTactics(packTactics);
        }
        if (hasNoHeal) {
            creature->setPermanentHealBlock(noHeal);
        }
        if (hasHalfDamageBloodied) {
            creature->setHalfDamageWhenBloodied(halfDamageBloodied);
        }
        creature->refreshEquippedItems();

        out["ok"] = true;
        out["id"] = creature->id();
        out["hide_props"] = static_cast<int>(hideProps.size());
        out["claw_props"] = static_cast<int>(clawProps.size());
        out["claw_slots"] = static_cast<int>(claws.size());
        out["pack_tactics"] = creature->hasPackTactics();
        out["no_heal"] = creature->permanentHealBlock();
        out["half_damage_when_bloodied"] = creature->halfDamageWhenBloodied();
        return "";
    }

    if (op == "align_boons") {
        if (args.size() < 2) {
            return "Usage: coopsandbox align_boons <0|1|status|set_boon> ...";
        }
        std::string sub = boost::to_lower_copy(args[1]);
        if (sub == "status") {
            out["ok"] = true;
            out["enabled"] = _game.alignmentBoonsEnabled();
            return "";
        }
        if (sub == "set_boon") {
            if (args.size() < 5) {
                return "Usage: coopsandbox align_boons set_boon <who> <light 0..3> <dark 0..5> [masterySpell]";
            }
            int lightVal = 0;
            int darkVal = 0;
            int masteryVal = 0;
            if (!parseInt(args[3], lightVal) || lightVal < 0 || lightVal > 3 ||
                !parseInt(args[4], darkVal) || darkVal < 0 || darkVal > 5) {
                return "coopsandbox align_boons set_boon: invalid boon index (light 0..3, dark 0..5)";
            }
            if (args.size() >= 6 &&
                (!parseInt(args[5], masteryVal) || masteryVal < 0 || masteryVal > 65535)) {
                return "coopsandbox align_boons set_boon: invalid masterySpell";
            }
            if (masteryVal != 0 && darkVal != static_cast<int>(sw5e::DarkTier5Boon::PowerMastery)) {
                return "coopsandbox align_boons set_boon: masterySpell requires dark boon 5 (PowerMastery)";
            }
            auto *client = findClient(args[2]);
            int cidParsed = 0;
            if (!client || (parseInt(args[2], cidParsed) && cidParsed > 0 &&
                            (client->loadedGeneration != _generation || client->moduleGeneration != _generation))) {
                return "no such player";
            }
            auto &ab = _alignBoonState[boost::to_lower_copy(client->name)];
            ab.light = static_cast<sw5e::LightTier5Boon>(lightVal);
            ab.dark = static_cast<sw5e::DarkTier5Boon>(darkVal);
            ab.masterySpell = static_cast<uint16_t>(masteryVal);
            if (auto creature = client->guestId ? _game.getObjectById<Creature>(client->guestId) : nullptr) {
                creature->setAlignmentTier5Boons(ab.light, ab.dark, ab.masterySpell);
            }
            hostSyncGuest(*client, true);
            client->sheetSent.clear();
            hostSendSheets();
            out["ok"] = true;
            out["player"] = client->name;
            out["lightBoon"] = lightVal;
            out["darkBoon"] = darkVal;
            out["masterySpell"] = masteryVal;
            return "";
        }

        bool enabled = false;
        if (sub == "1" || sub == "true" || sub == "on" || sub == "yes") {
            enabled = true;
        } else if (sub == "0" || sub == "false" || sub == "off" || sub == "no") {
            enabled = false;
        } else {
            return "Usage: coopsandbox align_boons <0|1|status|set_boon> ...";
        }
        _game.setAlignmentBoonsEnabled(enabled);
        for (auto &[conn, cl] : _clients) {
            if (cl.guestId) {
                if (auto cr = _game.getObjectById<Creature>(cl.guestId)) {
                    if (enabled) {
                        cr->ensureTier5AlignmentBoonRolled();
                    }
                    cr->syncAlignmentBoonAbilities();
                    cr->recalculateForcePoints();
                    if (cr->lightTier5Boon() != sw5e::LightTier5Boon::None ||
                        cr->darkTier5Boon() != sw5e::DarkTier5Boon::None) {
                        auto &ab = _alignBoonState[boost::to_lower_copy(cl.name)];
                        if (ab.light == sw5e::LightTier5Boon::None &&
                            cr->lightTier5Boon() != sw5e::LightTier5Boon::None) {
                            ab.light = cr->lightTier5Boon();
                        }
                        if (ab.dark == sw5e::DarkTier5Boon::None &&
                            cr->darkTier5Boon() != sw5e::DarkTier5Boon::None) {
                            ab.dark = cr->darkTier5Boon();
                        }
                        if (ab.dark == sw5e::DarkTier5Boon::PowerMastery &&
                            ab.masterySpell == 0 &&
                            cr->alignMasterySpell() != 0) {
                            ab.masterySpell = cr->alignMasterySpell();
                        }
                    }
                }
                hostSyncGuest(cl, true);
            }
            cl.sheetSent.clear();
            if (cl.welcomed) {
                hostNotice(cl, NoticeKind::SessionFlags, hostSessionFlagsPayload());
            }
        }
        for (auto &member : _game.party().members()) {
            if (member.creature) {
                if (enabled) {
                    member.creature->ensureTier5AlignmentBoonRolled();
                }
                member.creature->syncAlignmentBoonAbilities();
                member.creature->recalculateForcePoints();
            }
        }
        hostSendSheets();
        out["ok"] = true;
        out["enabled"] = enabled;
        return "";
    }

    if (op == "species_traits") {
        if (args.size() < 2) {
            return "Usage: coopsandbox species_traits <0|1|on|off|status>";
        }
        const std::string sub = boost::to_lower_copy(boost::trim_copy(args[1]));
        if (sub == "status") {
            out["ok"] = true;
            out["enabled"] = _game.speciesTraitsEnabled();
            return "";
        }
        bool enabled = false;
        if (sub == "1" || sub == "on" || sub == "true") {
            enabled = true;
        } else if (sub == "0" || sub == "off" || sub == "false") {
            enabled = false;
        } else {
            return "Usage: coopsandbox species_traits <0|1|on|off|status>";
        }
        _game.setSpeciesTraitsEnabled(enabled);
        for (auto &[conn, cl] : _clients) {
            if (cl.guestId) {
                if (auto cr = _game.getObjectById<Creature>(cl.guestId)) {
                    cr->syncSpeciesTraitsState();
                }
            }
            hostSyncGuest(cl, true);
            cl.sheetSent.clear();
            if (cl.welcomed) {
                hostNotice(cl, NoticeKind::SessionFlags, hostSessionFlagsPayload());
            }
        }
        for (auto &member : _game.party().members()) {
            if (member.creature) {
                member.creature->syncSpeciesTraitsState();
            }
        }
        hostSendSheets();
        out["ok"] = true;
        out["enabled"] = enabled;
        return "";
    }

    if (op == "bond") {
        int tier = 0;
        if (args.size() != 4 || !parseInt(args[3], tier)) {
            return "Usage: coopsandbox bond <a_ref> <b_ref> <tier_0_10>";
        }
        return hostSetForceBond(args[1], args[2], tier, out);
    }

    return "coopsandbox: unknown operation '" + op + "'";
}

// Client

std::filesystem::path CoopSession::guestPath() const {
    std::string name;
    for (char c : _config.playerName) {
        name += std::isalnum(static_cast<unsigned char>(c)) ? c : '_';
    }
    return std::filesystem::current_path() / ("coop_guest_" + (name.empty() ? std::string("player") : name) + ".bin");
}

void CoopSession::clientSaveGuest() const {
    auto bytes = encode(_guest);
    try {
        auto path = guestPath();
        auto temp = path;
        temp += ".tmp";
        {
            std::ofstream out(temp, std::ios::binary | std::ios::trunc);
            out.write(reinterpret_cast<const char *>(bytes.data()), static_cast<std::streamsize>(bytes.size()));
        }
        std::filesystem::rename(temp, path);
    } catch (const std::exception &e) {
        warn(std::string("Co-op: could not save the guest character: ") + e.what());
    }
}

void CoopSession::clientAfterWelcomeFree() {
    if (_guestSent) {
        // A reconnect: the host keeps our character; say who we are again.
        send(_hostConnection, encode(_guest));
        return;
    }
    std::vector<uint8_t> bytes;
    try {
        std::ifstream in(guestPath(), std::ios::binary);
        if (in) {
            bytes.assign(std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>());
        }
    } catch (const std::exception &) {
        bytes.clear();
    }
    GuestCharacter guest;
    if (!bytes.empty() && decode(bytes, guest)) {
        info("Co-op: bringing " + guest.name + " from " + guestPath().string());
        clientSetGuest(guest);
        return;
    }
    // First join: full character generation (design, "Created with the full
    // K1 character creation"). Headless runs use the newgame command.
    info("Co-op: no guest character yet; character generation makes one");
    if (!_game._options.graphics.headless) {
        clientOpenGuestCreation();
    }
}

void CoopSession::clientOpenGuestCreation() {
    // Character generation without starting a new game: nothing of the
    // host's world is touched, and finishing hands the character to co-op.
    if (!_game._charGen) {
        _game._charGen = _game.tryLoadGUI<CharacterGeneration>();
    }
    if (_game._charGen) {
        _game.changeScreen(Game::Screen::CharacterGeneration);
    }
}

void CoopSession::clientSetGuest(const GuestCharacter &guest) {
    _guest = guest;
    clientSaveGuest();
    ++_guestSaves;
    if (_hostConnection && _clientState == ClientState::Joined) {
        send(_hostConnection, encode(_guest));
        _guestSent = true;
    }
    info("Co-op: playing " + guest.name);
    // The held module loads on the next network poll, not from inside the
    // character generation screen that called this.
}

void CoopSession::clientHandleGuest(const GuestCharacter &guest) {
    _guest = guest;
    clientSaveGuest();
    ++_guestSaves;
}

void CoopSession::clientHandleStore(const StoreView &view) {
    _storeView = view;
    if (!view.open) {
        _storeView.open = false;
        if (_game.currentScreen() == Game::Screen::Store) {
            _game.closeStore();
        }
        return;
    }
    auto store = std::dynamic_pointer_cast<Store>(_localStore);
    if (!store || !store->isRuntimeLive()) {
        store = _game.newStore();
        store->setTag("coop_store");
        _localStore = store;
    }
    // The local shell holds the host's stock, from this install's templates.
    std::vector<std::shared_ptr<Item>> old(store->items().begin(), store->items().end());
    for (auto &item : old) {
        store->removeItemStack(item);
        _game.destroyRuntimeObjectGraph(item);
    }
    _storeLocal.clear();
    for (const auto &entry : view.stock) {
        auto item = _game.newItemFromBlueprint(entry.resref);
        if (!item) {
            continue;
        }
        item->setStackSize(entry.stack);
        store->addItem(item);
        _storeLocal[item->id()] = entry.id;
    }
    if (_game.currentScreen() != Game::Screen::Store) {
        auto leader = _game.party().getLeader();
        _game.openStore(store, leader, 0, 0);
    }
}

bool CoopSession::clientStoreBuy(uint32_t localItemId) {
    auto it = _storeLocal.find(localItemId);
    if (!clientStoreOpen() || it == _storeLocal.end()) {
        return clientStoreOpen();
    }
    submitRequest(CommandType::StoreBuy, _storeView.store, static_cast<int32_t>(it->second));
    return true;
}

bool CoopSession::clientStoreSell(uint32_t localItemId) {
    uint32_t host = clientHostItemId(localItemId);
    if (!clientStoreOpen()) {
        return false;
    }
    if (host) {
        submitRequest(CommandType::StoreSell, _storeView.store, static_cast<int32_t>(host));
    }
    return true;
}

bool CoopSession::clientStoreClosed() {
    if (!clientStoreOpen()) {
        return false;
    }
    _storeView.open = false;
    submitRequest(CommandType::StoreClose, _storeView.store, 0);
    return true;
}

} // namespace game

} // namespace reone
