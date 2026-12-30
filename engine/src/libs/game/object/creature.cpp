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

#include "reone/system/portablemath.h"
#include "reone/game/creaturestates.h"
#include "reone/game/object/creature.h"

#include "reone/game/d20/class.h"
#include "reone/game/d20/forms.h"
#include "reone/game/d20/gearcheck.h"
#include "reone/game/d20/k2feats.h"
#include "reone/game/d20/prestige.h"
#include "reone/game/d20/speciestraits.h"
#include "reone/game/d20/tacticalabilities.h"
#include "reone/game/effect/damage.h"
#include "reone/resource/k2merge.h"
#include "reone/resource/resources.h"
#include "reone/game/hitvisuals.h"
#include "reone/game/saberclash.h"
#include "reone/system/randomutil.h"

#include "reone/game/companionbrain.h"
#include "reone/game/tacticalbrain.h"
#include "reone/game/coopcontrol_policy.h"
#include "reone/game/coopsession.h"
#include "reone/game/conditionfeedback.h"

#include "reone/game/d20/skills.h"
#include "reone/game/darksidecorrupt.h"
#include "reone/game/stealth.h"
#include "reone/game/visualeffects.h"
#include "reone/graphics/context.h"
#include "reone/scene/collision.h"
#include "reone/scene/hiltstow.h"
#include "reone/scene/node/mesh.h"

#include <algorithm>
#include <array>
#include <cctype>
#include <cstring>
#include <limits>
#include <set>

#include "reone/audio/di/services.h"
#include "reone/audio/mixer.h"
#include "reone/game/action.h"
#include "reone/game/action/followleader.h"
#include "reone/game/action/castspellatobject.h"
#include "reone/game/action/attackobject.h"
#include "reone/game/action/usefeat.h"
#include "reone/game/animationutil.h"
#include "reone/game/attack.h"
#include "reone/game/d20/classes.h"
#include "reone/game/debug.h"
#include "reone/game/di/services.h"
#include "reone/game/equipmentrules.h"
#include "reone/game/experience.h"
#include "reone/game/effect/acdecrease.h"
#include "reone/game/effect/blasterdeflectiondecrease.h"
#include "reone/game/effect/blasterdeflectionincrease.h"
#include "reone/game/effect/factionmodifier.h"
#include "reone/game/effect/forcebody.h"
#include "reone/game/effect/forceresistancedecrease.h"
#include "reone/game/effect/forceresistanceincrease.h"
#include "reone/game/effect/fpregenmodifier.h"
#include "reone/game/effect/vpregenmodifier.h"
#include "reone/game/effect/acincrease.h"
#include "reone/game/effect/abilitydecrease.h"
#include "reone/game/effect/abilityincrease.h"
#include "reone/game/effect/attackdecrease.h"
#include "reone/game/effect/attackincrease.h"
#include "reone/game/effect/bonusfeat.h"
#include "reone/game/effect/damage.h"
#include "reone/game/effect/damagedecrease.h"
#include "reone/game/effect/damageimmunitydecrease.h"
#include "reone/game/effect/damageimmunityincrease.h"
#include "reone/game/effect/damageincrease.h"
#include "reone/game/effect/damagereduction.h"
#include "reone/game/effect/damageresistance.h"
#include "reone/game/effect/immunity.h"
#include "reone/game/effect/invisibility.h"
#include "reone/game/effect/savingthrowdecrease.h"
#include "reone/game/effect/savingthrowincrease.h"
#include "reone/game/effect/disguise.h"
#include "reone/game/effect/entangle.h"
#include "reone/game/effect/linkeffects.h"
#include "reone/game/effect/movementspeeddecrease.h"
#include "reone/game/effect/movementspeedincrease.h"
#include "reone/game/effect/skilldecrease.h"
#include "reone/game/effect/skillincrease.h"
#include "reone/game/effect/source.h"
#include "reone/game/effect/temporaryforcepoints.h"
#include "reone/game/effect/trueseeing.h"
#include "reone/game/d20/forcepoints.h"
#include "reone/game/d20/spell.h"
#include "reone/game/d20/classes.h"
#include "reone/game/combatsounds.h"
#include "reone/game/floatingtext.h"
#include "reone/game/footstepsounds.h"
#include "reone/game/game.h"
#include "reone/game/object/area.h"
#include "reone/game/object/encounter.h"
#include "reone/game/object/module.h"
#include "reone/game/party.h"
#include "reone/game/reputes.h"
#include "reone/game/portraits.h"
#include "reone/game/script/runner.h"
#include "reone/game/surfaces.h"
#include "reone/game/twodautil.h"
#include "reone/graphics/animation.h"
#include "reone/graphics/context.h"
#include "reone/graphics/di/services.h"
#include "reone/graphics/textureregistry.h"
#include "reone/resource/2da.h"
#include "reone/resource/di/services.h"
#include "reone/resource/exception/notfound.h"
#include "reone/resource/gff.h"
#include "reone/resource/provider/2das.h"
#include "reone/resource/provider/gffs.h"
#include "reone/resource/provider/models.h"
#include "reone/resource/provider/soundsets.h"
#include "reone/resource/provider/textures.h"
#include "reone/resource/resources.h"
#include "reone/resource/strings.h"
#include "reone/scene/di/services.h"
#include "reone/scene/drawdebug.h"
#include "reone/scene/graph.h"
#include "reone/scene/graphs.h"
#include "reone/scene/node/camera.h"
#include "reone/scene/node/model.h"
#include "reone/scene/types.h"
#include "reone/script/types.h"
#include "reone/system/clock.h"
#include "reone/system/di/services.h"
#include "reone/system/exception/validation.h"
#include "reone/system/logutil.h"
#include "reone/system/randomutil.h"
#include "reone/system/timer.h"

using namespace reone::audio;
using namespace reone::graphics;
using namespace reone::resource;
using namespace reone::scene;
using namespace reone::script;

namespace reone {

namespace game {

/**
 * Who drives this creature, as the co-op control policy sees it
 * (coopcontrol_policy.h). Without a co-op host session no creature is a
 * guest's and every answer is the single-player one.
 */
static coopcontrol::CreatureFacts controlFacts(const Creature &creature) {
    return coopcontrol::observe(creature.game(), creature);
}

static std::shared_ptr<Animation> resolveCreatureAnimation(
    Creature::ModelType modelType,
    const Model &model,
    const std::string &name) {
    if (name.empty()) {
        return nullptr;
    }
    if (auto anim = model.getAnimation(name)) {
        return anim;
    }
    if (modelType == Creature::ModelType::Creature &&
        name.size() > 1 &&
        (name[0] == 'c' || name[0] == 'C')) {
        return model.getAnimation(name.substr(1));
    }
    return nullptr;
}

static std::shared_ptr<Texture> resolveCreaturePortrait(
    const IPortraits &portraits,
    int portraitId,
    int effectiveApp,
    int dsStage) {
    if (portraitId > 0) {
        auto portrait = dsStage > 0
                            ? portraits.getTextureByIndex(portraitId, dsStage)
                            : portraits.getTextureByIndex(portraitId);
        if (!portrait) {
            if (const auto *realPortraits = dynamic_cast<const Portraits *>(&portraits)) {
                const auto &allPortraits = realPortraits->portraits();
                if (!allPortraits.empty() &&
                    (portraitId >= static_cast<int>(allPortraits.size()) ||
                     allPortraits[portraitId].resRef != "po_no")) {
                    portrait = dsStage > 0
                                   ? portraits.getTextureByAppearance(effectiveApp, dsStage)
                                   : portraits.getTextureByAppearance(effectiveApp);
                }
            }
        }
        return portrait;
    }
    return dsStage > 0
               ? portraits.getTextureByAppearance(effectiveApp, dsStage)
               : portraits.getTextureByAppearance(effectiveApp);
}

// ClassList/KnownList0 SpellFlags: the power is ready for use.
static constexpr uint8_t kKnownSpellReady = 0x1;

static constexpr int kStrRefRemains = 38151;
static constexpr int kMaximumDodgeBonus = 10;
static constexpr int kMaximumSavingThrowModifier = 20;
static constexpr int kMaximumDamageEffectModifier = 36;
static constexpr int kAllSavingThrows = 0;
static constexpr int kFortitudeSavingThrow = 1;
static constexpr int kReflexSavingThrow = 2;
static constexpr int kWillSavingThrow = 3;
static constexpr int kSituationalAttackBonus = 10;
// Auto-combat asks the AI again after this long with nothing queued.
static constexpr float kAutoCombatRetry = 3.0f;
static constexpr float kCloseRangeAttackDistance2 = 25.0f;
static constexpr size_t kACBonusTypeCount = static_cast<size_t>(ACBonus::Deflection) + 1;
static constexpr float kKeepPathDuration = 1000.0f;
static constexpr float kPathPointTolerance = 0.5f;

static constexpr char kItemPropertyCostTable[] = "iprp_costtable";
static constexpr char kBonusCostTable[] = "iprp_bonuscost";
static constexpr char kMeleeCostTable[] = "iprp_meleecost";
static constexpr char kDecreaseCostTable[] = "iprp_neg5cost";
static constexpr char kDamageCostTable[] = "iprp_damagecost";
static constexpr char kResistanceCostTable[] = "iprp_resistcost";
static constexpr char kReductionCostTable[] = "iprp_soakcost";
static constexpr char kVulnerabilityCostTable[] = "iprp_damvulcost";
static constexpr char kDamageTypeTable[] = "iprp_damagetype";
static constexpr char kProtectionTable[] = "iprp_protection";

static std::string g_talkDummyNode("talkdummy");

static const std::string g_headHookNode("headhook");
static const std::string g_maskHookNode("gogglehook");
static const std::string g_rightHandNode("rhand");
static const std::string g_leftHandNode("lhand");

static int getEquipabilitySlot(int slot) {
    switch (slot) {
    case InventorySlots::rightWeapon2:
        return InventorySlots::rightWeapon;
    case InventorySlots::leftWeapon2:
        return InventorySlots::leftWeapon;
    default:
        return slot;
    }
}

static bool attackModifierApplies(
    AttackBonus modifierType,
    const Item *weapon,
    bool offHand) {

    switch (modifierType) {
    case AttackBonus::Misc:
        return true;
    case AttackBonus::Onhand:
        return weapon && !offHand;
    case AttackBonus::Offhand:
        return weapon && offHand;
    default:
        return false;
    }
}

static bool racialTypeMatches(uint16_t racialType, const Creature &target) {
    auto type = static_cast<RacialType>(racialType);
    return type == RacialType::All || type == target.racialType();
}

static bool attackAlignmentGroupMatches(uint16_t alignment, const Creature &target) {
    auto group = static_cast<Alignment>(alignment);
    // The native attack-property handler stores Neutral in the unused
    // law/chaos qualifier, so it applies to every target.
    return group == Alignment::All ||
           group == Alignment::Neutral ||
           group == target.alignment();
}

static bool defenseAlignmentGroupMatches(uint16_t alignment, const Creature &attacker) {
    auto group = static_cast<Alignment>(alignment);
    return group == Alignment::All || group == attacker.alignment();
}

static DamageType getItemPropertyDamageType(
    ServicesView &services,
    uint16_t subtype) {

    auto table = getRequiredTwoDA(
        services.resource.twoDas,
        kDamageTypeTable);
    validateTwoDARow(*table, kDamageTypeTable, subtype);
    return static_cast<DamageType>(1 << subtype);
}

static DamagePower getDamageReductionPower(
    ServicesView &services,
    uint16_t subtype) {

    auto table = getRequiredTwoDA(
        services.resource.twoDas,
        kProtectionTable);
    validateTwoDARow(*table, kProtectionTable, subtype);
    return static_cast<DamagePower>(subtype + 1);
}

static bool acDamageTypePropertyApplies(uint16_t subtype, int damageFlags) {
    // KOTOR 1 stores the raw IPRP_COMBATDAM row in the effect qualifier, then
    // compares it directly with runtime damage flags. Preserve that mismatch.
    switch (subtype) {
    case 1:
        return damageFlags == 0;
    case 2:
        return damageFlags == static_cast<int>(DamageType::Bludgeoning);
    case 4:
        return damageFlags == static_cast<int>(DamageType::Piercing);
    default:
        return false;
    }
}

static bool attackPropertyApplies(
    ItemProperty property,
    uint16_t subtype,
    const Creature *target) {

    switch (property) {
    case ItemProperty::EnhancementBonus:
    case ItemProperty::AttackBonus:
        return true;
    case ItemProperty::EnhancementBonusVsAlignmentGroup:
    case ItemProperty::AttackBonusVsAlignmentGroup:
        return target && attackAlignmentGroupMatches(subtype, *target);
    case ItemProperty::EnhancementBonusVsRacialGroup:
    case ItemProperty::AttackBonusVsRacialGroup:
        return target && racialTypeMatches(subtype, *target);
    default:
        return false;
    }
}

static bool defensePropertyApplies(
    ItemProperty property,
    uint16_t subtype,
    const Creature *attacker,
    int damageFlags) {

    switch (property) {
    case ItemProperty::AcBonus:
        return true;
    case ItemProperty::AcBonusVsAlignmentGroup:
        return attacker && defenseAlignmentGroupMatches(subtype, *attacker);
    case ItemProperty::AcBonusVsDamageType:
        return acDamageTypePropertyApplies(subtype, damageFlags);
    case ItemProperty::AcBonusVsRacialGroup:
        return attacker && racialTypeMatches(subtype, *attacker);
    default:
        return false;
    }
}

static void getSituationalAttackBonuses(
    const Creature &attacker,
    const Creature &target,
    const Item *weapon,
    int &closeProximityRangedBonus,
    int &meleeOnRangedBonus) {

    closeProximityRangedBonus = 0;
    meleeOnRangedBonus = 0;

    if (weapon && weapon->isRanged()) {
        if (attacker.getSquareDistanceTo(target) <= kCloseRangeAttackDistance2) {
            closeProximityRangedBonus = kSituationalAttackBonus;
        }
        return;
    }

    auto targetWeapon = target.getEquippedItem(InventorySlots::rightWeapon);
    if (targetWeapon && targetWeapon->isRanged()) {
        meleeOnRangedBonus = k2feats::meleeOnRangedAttackBonus(
            [&attacker](FeatType feat) { return attacker.hasEffectiveFeat(feat); });
    }
}

static bool equippedItemAppliesToAttack(
    int slot,
    const Item &item,
    const Item *weapon,
    bool offHand) {

    switch (slot) {
    case InventorySlots::rightWeapon:
        return weapon == &item &&
               (!offHand || item.weaponWield() == WeaponWield::DoubleBladedSword);
    case InventorySlots::leftWeapon:
        return weapon == &item && offHand;
    case InventorySlots::hands:
        return !weapon && !offHand;
    case InventorySlots::cWeaponL:
    case InventorySlots::cWeaponR:
    case InventorySlots::cWeaponB:
    case InventorySlots::rightWeapon2:
    case InventorySlots::leftWeapon2:
        return false;
    default:
        return true;
    }
}

static bool isCreatureNaturalSlot(int slot) {
    return slot == InventorySlots::cWeaponL ||
           slot == InventorySlots::cWeaponR ||
           slot == InventorySlots::cWeaponB ||
           slot == InventorySlots::cArmour;
}

static bool isCreatureNaturalItem(const Creature &creature, const Item *item) {
    if (!item) {
        return false;
    }
    if (creature.game().party().isMember(creature)) {
        return false;
    }
    if (auto *coop = creature.game().coop()) {
        if (coop->isPlayerControlled(creature.id()) || coop->isStandIn(creature.id())) {
            return false;
        }
    }
    if (item->craftId() == "foe1_hide" || item->craftId() == "foe1_claw") {
        return true;
    }
    for (int slot : {InventorySlots::cWeaponL,
                     InventorySlots::cWeaponR,
                     InventorySlots::cWeaponB,
                     InventorySlots::cArmour}) {
        if (creature.getEquippedItem(slot).get() == item) {
            return true;
        }
    }
    return false;
}

static bool isHandSpecificAttackModifierSlot(int slot) {
    switch (slot) {
    case InventorySlots::rightWeapon:
    case InventorySlots::leftWeapon:
    case InventorySlots::hands:
        return true;
    default:
        return false;
    }
}

static void addAttackModifier(int modifier, int &bonus, int &penalty) {
    if (modifier > 0) {
        bonus += modifier;
    } else if (modifier < 0) {
        penalty -= modifier;
    }
}

static int getCostTableValue(
    ServicesView &services,
    const std::string &resRef,
    int row,
    const std::string &column,
    int blankValue) {

    auto table = getRequiredTwoDA(services.resource.twoDas, resRef);
    return table->getInt(row, column, blankValue);
}

struct NamedTwoDA {
    std::string resRef;
    std::shared_ptr<TwoDA> table;
};

static NamedTwoDA getItemPropertyCostTable(
    ServicesView &services,
    int index) {

    auto costTables = getRequiredTwoDA(
        services.resource.twoDas,
        kItemPropertyCostTable);
    std::string resRef = boost::to_lower_copy(
        costTables->getString(index, "name"));
    return {resRef, getRequiredTwoDA(services.resource.twoDas, resRef)};
}

static int getItemPropertyValue(
    ServicesView &services,
    const Item::PropertyEntry &property,
    const std::string &column,
    int blankValue) {

    auto costTable = getItemPropertyCostTable(
        services,
        property.costTable);
    return costTable.table->getInt(
        property.costValue,
        column,
        blankValue);
}

static bool savingThrowModifierApplies(
    int save,
    SavingThrowType modifierType,
    int requestedSave,
    SavingThrowType requestedType) {

    return (save == kAllSavingThrows || save == requestedSave) &&
           (modifierType == SavingThrowType::All ||
            modifierType == requestedType);
}

static bool savingThrowPropertyApplies(
    ItemProperty property,
    uint16_t subtype,
    int requestedSave,
    SavingThrowType requestedType) {

    switch (property) {
    case ItemProperty::ImprovedSavingThrow:
    case ItemProperty::DecreasedSavingThrows:
        return subtype == static_cast<uint16_t>(SavingThrowType::All) ||
               subtype == static_cast<uint16_t>(requestedType);
    case ItemProperty::ImprovedSavingThrowSpecific:
    case ItemProperty::DecreasedSavingThrowsSpecific:
        return subtype == kAllSavingThrows || subtype == requestedSave;
    default:
        return false;
    }
}

static bool saveEdgePropertyApplies(
    const Item::PropertyEntry &prop,
    int requestedSave,
    SavingThrowType requestedType) {

    return savingThrowPropertyApplies(
        prop.paramTable == 1
            ? ItemProperty::ImprovedSavingThrow
            : ItemProperty::ImprovedSavingThrowSpecific,
        prop.subtype,
        requestedSave,
        requestedType);
}

struct DamageModifier {
    int costValue;
    int numDice;
    int die;
    int flat;
    DamageType type;
};

static std::optional<DamageModifier> getDamageModifier(
    ServicesView &services,
    uint16_t costValue,
    DamageType type) {

    auto table = getRequiredTwoDA(services.resource.twoDas, kDamageCostTable);

    DamageModifier result {costValue, 0, 0, 0, type};

    auto numDice = table->getIntOpt(costValue, "numdice");
    if (!numDice) {
        result.flat = costValue;
    } else {
        auto die = table->getIntOpt(costValue, "die");
        if (!die) {
            throw ValidationException(
                "Missing die in iprp_damagecost row " +
                std::to_string(costValue));
        }
        result.numDice = *numDice;
        result.die = *die;
    }

    if (result.numDice <= 0 && result.flat <= 0) {
        return std::nullopt;
    }
    return result;
}

static std::optional<DamageModifier> getFlatDamageModifier(
    ServicesView &services,
    const std::string &resRef,
    uint16_t costValue,
    DamageType type) {

    int value = getCostTableValue(
        services,
        resRef,
        costValue,
        "value",
        0);
    if (value == 0) {
        return std::nullopt;
    }

    return DamageModifier {costValue, 0, 0, value, type};
}

static int rollDamageModifier(
    const DamageModifier &modifier,
    int multiplier) {

    if (modifier.numDice <= 0 || modifier.die <= 0) {
        return multiplier * modifier.flat;
    }

    int result = 0;
    for (int multiple = 0; multiple < multiplier; ++multiple) {
        for (int die = 0; die < modifier.numDice; ++die) {
            result += randomInt(1, modifier.die);
        }
    }
    return result;
}

static void selectDamageModifier(
    std::map<int, DamageModifier> &modifiers,
    DamageModifier modifier) {

    int type = static_cast<int>(modifier.type);
    auto it = modifiers.find(type);
    if (it == modifiers.end() ||
        modifier.costValue > it->second.costValue) {
        modifiers.insert_or_assign(type, std::move(modifier));
    }
}

static bool damagePropertyApplies(
    ItemProperty property,
    uint16_t subtype,
    const Creature *target) {

    switch (property) {
    case ItemProperty::EnhancementBonus:
    case ItemProperty::DamageBonus:
    case ItemProperty::DecreasedDamage:
        return true;
    case ItemProperty::EnhancementBonusVsAlignmentGroup:
    case ItemProperty::DamageBonusVsAlignmentGroup:
        return target && attackAlignmentGroupMatches(subtype, *target);
    case ItemProperty::EnhancementBonusVsRacialGroup:
    case ItemProperty::DamageBonusVsRacialGroup:
        return target && racialTypeMatches(subtype, *target);
    default:
        return false;
    }
}

static bool equippedItemPropertiesAreActive(int slot) {
    return slot != InventorySlots::rightWeapon2 &&
           slot != InventorySlots::leftWeapon2;
}

static void addDefenseModifier(
    int value,
    ACBonus modifierType,
    std::array<int, kACBonusTypeCount> &modifiers) {

    int index = static_cast<int>(modifierType);
    if (value <= 0 || index < 0 || index >= static_cast<int>(modifiers.size())) {
        return;
    }

    if (modifierType == ACBonus::Dodge) {
        modifiers[index] += value;
    } else {
        modifiers[index] = std::max(modifiers[index], value);
    }
}

static int getDefenseModifier(
    const std::array<int, kACBonusTypeCount> &bonuses,
    const std::array<int, kACBonusTypeCount> &penalties) {

    int result = std::min(
        bonuses[static_cast<int>(ACBonus::Dodge)] -
            penalties[static_cast<int>(ACBonus::Dodge)],
        kMaximumDodgeBonus);

    for (int i = static_cast<int>(ACBonus::Natural);
         i <= static_cast<int>(ACBonus::Deflection);
         ++i) {
        result += bonuses[i] - penalties[i];
    }
    return result;
}

Creature::Creature(
    uint32_t id,
    std::string sceneName,
    Game &game,
    ServicesView &services) :
    Object(id, ObjectType::Creature, std::move(sceneName), game, services) {

    // Workaround: the original engine does not retain perception range in
    // savegames. Set default ranges to match PercepRngDefault from ranges.2da.
    _perception.sightRange = 20.0f;
    _perception.hearingRange = 20.0f;
}

void Creature::retireAreaRuntime(
    Pathfinder &pathfinder,
    const std::set<const Object *> &retainedObjects) {
    retireAreaRuntimeState(retainedObjects);

    if (_path) {
        releasePath(pathfinder, *_path);
        _path.reset();
    }
    _pathVelocity = glm::vec3(0.0f);
    _previousPosition = _position;
    _stuckForce = glm::vec3(0.0f);
    _sideStepTime = 0.0f;
    _sideStepCount = 0;
    _replanPending = false;
    _steeringStarted = false;
    setMovementType(MovementType::None);
    clearFormAuraVisual();
    clearForceBlades();
    clearGuardianAuraVisual();
    _blockingDoorId = script::kObjectInvalid;
    _blockedEventDoorId = script::kObjectInvalid;

    deactivateCombat(0.0f);
    _combatState.attackTarget.reset();
    _combatState.attemptedAttackTarget.reset();
    _combatState.attemptedSpellTarget.reset();
    _combatState.attackAction = ActionType::QueueEmpty;
    _combatState.combatFeat = FeatType::Invalid;
    _combatState.deactivationTimer.reset(0.0f);
    _lastHostileTarget.reset();
    _lastAttackAction = ActionType::QueueEmpty;
    _lastCombatFeat = FeatType::Invalid;
    _lastForcePower = -1;
    _lastForcePowerSuccess = false;
    _blockingCreature.reset();
    _foundEnemyCreature.reset();
    _lastAttackResult = AttackResultType::Invalid;
    _activeEmpowerCasts.clear();

    _perception.seen.clear();
    _perception.heard.clear();
    stopTalking();
    stopStuntMode();
    if (_audioSourceVoice) _audioSourceVoice->stop();
    if (_audioSourceFootstep) _audioSourceFootstep->stop();
    _audioSourceVoice.reset();
    _audioSourceFootstep.reset();
}

void Creature::loadFromBlueprint(const std::string &resRef) {
    auto utc = _services.resource.gffs.get(resRef, ResType::Utc);
    if (!utc) {
        return;
    }
    // A blueprint is a single source, so deserialize it once. Routing through
    // deserialize() would re-read the self-referential TemplateResRef and
    // deserialize the same data twice, doubling accumulated class levels.
    deserializeAll(*utc, SerializedIdentityContext::templateResource(resRef));
    restoreSerializedVitality();
    updateTransform();
    loadAppearance();
}

void Creature::resolveMovementSpeeds() const {
    if (_resolvedForRate == _walkRate && _resolvedForAppearance == static_cast<int>(_appearance)) {
        return;
    }
    _resolvedForRate = _walkRate;
    _resolvedForAppearance = static_cast<int>(_appearance);
    // Fallback: the clip loop distances, which is what reone used before.
    _resolvedWalkSpeed = _walkSpeed;
    _resolvedRunSpeed = _runSpeed;

    std::shared_ptr<TwoDA> speeds(_services.resource.twoDas.get("creaturespeed"));
    if (!speeds) {
        return;
    }
    static constexpr int kDefaultMovementRate = 7;
    int row = _walkRate;
    if (row == kDefaultMovementRate) {
        // "Default": the creaturespeed row named by the appearance's moverate.
        row = 0;
        for (int i = 0; i < speeds->getRowCount(); ++i) {
            if (boost::iequals(speeds->getString(i, "2daname"), _appearanceMoveRate)) {
                row = i;
                break;
            }
        }
    }
    if (row < 0 || row >= speeds->getRowCount()) {
        return;
    }
    _resolvedWalkSpeed = speeds->getFloat(row, "walkrate", _walkSpeed);
    _resolvedRunSpeed = speeds->getFloat(row, "runrate", _runSpeed);
}

namespace {

/** Visit an applied effect's payload and, through links, every payload in it. */
template <class F>
void forEachPayload(const std::shared_ptr<Effect> &effect, EffectId instanceId, F &&fn) {
    if (!effect) {
        return;
    }
    if (auto link = std::dynamic_pointer_cast<LinkEffectsEffect>(effect)) {
        // A child the target refused at apply contributes nothing.
        for (const auto &child : {link->childEffect(), link->parentEffect()}) {
            if (child && link->accepts(instanceId, *child)) {
                forEachPayload(child, instanceId, fn);
            }
        }
        return;
    }
    fn(*effect);
}

template <class T, class F>
void forEachLiveEffect(const std::deque<EffectInstance> &effects, F &&fn) {
    for (const EffectInstance &applied : effects) {
        if (!applied.hasLiveRuntimeSource()) {
            continue;
        }
        forEachPayload(applied.effect, applied.id, [&fn](Effect &payload) {
            if (auto *typed = dynamic_cast<T *>(&payload)) {
                fn(*typed);
            }
        });
    }
}

} // namespace

float Creature::getMovementSpeedFactor() const {
    if (!_dead && _steadyAimRootSeconds > 0.0f) {
        return 0.0f; // COMBAT-6 Steady Aim roots without stacking slowed levels
    }
    // The largest increase and the largest decrease apply (nwscript notes:
    // an increase under 100 adds to 100 %; a decrease of 100 or more does
    // nothing, a negative one is an increase).
    int increase = 100;
    int decrease = 0;
    forEachLiveEffect<MovementSpeedIncreaseEffect>(effects(), [&](const MovementSpeedIncreaseEffect &effect) {
        int percent = effect.newSpeedPercent();
        percent = percent < 100 ? 100 + percent : percent;
        increase = std::max(increase, percent);
    });
    int slowed = exhaustionSlowedLevels();
    forEachLiveEffect<MovementSpeedDecreaseEffect>(effects(), [&](const MovementSpeedDecreaseEffect &effect) {
        if (effect.slowedLevels() > 0) {
            slowed += effect.slowedLevels();
            return;
        }
        int change = effect.percentChange();
        if (change < 0) {
            increase = std::max(increase, 100 - change);
        } else if (change < 100) {
            decrease = std::max(decrease, change);
        }
    });
    // COND-1: SW5e's flat cut comes off the boosted speed; a vanilla
    // percentage slow then scales what is left, so the two never stack into
    // a stop below level 4.
    slowed = std::min(slowed, 4);
    if (slowed >= 4) {
        return 0.0f; // level 4 roots, whatever the bonuses
    }
    const float boosted = std::max(0.0f, increase / 100.0f - slowedSpeedCut(slowed));
    return boosted * ((100 - decrease) / 100.0f);
}

float Creature::slowedSpeedCut(int level) {
    // SW5e: -15, -25 and -30 ft, as shares of a 30 ft base speed.
    switch (std::clamp(level, 0, 4)) {
    case 1:
        return 0.5f;
    case 2:
        return 25.0f / 30.0f;
    case 3:
        return 1.0f;
    case 4:
        return 1.0f;
    default:
        return 0.0f;
    }
}

int Creature::exhaustionSlowedLevels() const {
    if (_exhaustionLevel >= 5) {
        return 4;
    }
    if (_exhaustionLevel >= 2) {
        return 1;
    }
    return 0;
}

int Creature::slowedLevel() const {
    int slowed = exhaustionSlowedLevels();
    forEachLiveEffect<MovementSpeedDecreaseEffect>(effects(), [&](const MovementSpeedDecreaseEffect &effect) {
        slowed += effect.slowedLevels();
    });
    return std::min(slowed, 4);
}

bool Creature::applySlowedLevels(int levels, float seconds, const std::shared_ptr<Object> &source) {
    if (levels <= 0 || !(seconds > 0.0f) || isDead() || plotFlag()) {
        return false;
    }
    const int before = slowedLevel();
    auto slow = _game.newEffect<MovementSpeedDecreaseEffect>(0, std::clamp(levels, 1, 4));
    if (source) {
        slow->setSaveFacingCreator(source);
    }
    applyEffect(slow, DurationType::Temporary, seconds);
    if (!findEffectInstance(*slow)) {
        return false;
    }
    const int after = slowedLevel();
    if (after != before) {
        const std::string line = name() + " is slowed (" + std::to_string(after) + ")";
        _game.floatingText().addCondition(*this, "Slowed " + std::to_string(after));
        if (auto *coop = _game.coop(); coop && coop->isHost() && coop->freeMode()) {
            coop->hostSendCombatLog(nullptr, this, line, conditionfeedback::slowedLabel(after));
        }
    }
    return true;
}

bool Creature::applyShocked(float seconds) {
    if (!(seconds > 0.0f) || isDead() || plotFlag()) {
        return false;
    }
    const bool was = isShocked();
    _shockedSeconds = std::max(_shockedSeconds, std::min(seconds, 60.0f));
    if (!was) {
        _game.floatingText().addCondition(*this, "Shocked");
        if (auto *coop = _game.coop(); coop && coop->isHost() && coop->freeMode()) {
            coop->hostSendCombatLog(nullptr, this, name() + " is shocked", conditionfeedback::Label::Shocked);
        }
    }
    return true;
}

bool Creature::applyExhaustionLevels(int levels) {
    if (levels <= 0 || isDead() || plotFlag()) {
        return false;
    }
    const int before = _exhaustionLevel;
    const int maxAllowed = (_immortal || _minOneHP) ? (kMaxExhaustionLevel - 1) : kMaxExhaustionLevel;
    const int after = std::clamp(before + levels, 0, maxAllowed);
    if (after == before) {
        return false;
    }
    const std::string displayName = name();
    _exhaustionLevel = after;
    if (before < 4 && after >= 4) {
        _maxHitPoints = derivePermanentMaxHitPoints();
        const int cap = static_cast<int>(_maxHitPoints) + _temporaryHitPoints;
        _currentHitPoints = static_cast<int16_t>(std::min<int>(_currentHitPoints, cap));
    }
    if (after >= 5) {
        clearPath();
        setMovementType(MovementType::None);
    }
    _game.floatingText().addCondition(*this, "Exhausted " + std::to_string(after));
    if (auto *coop = _game.coop(); coop && coop->isHost() && coop->freeMode()) {
        coop->hostSendCombatLog(
            nullptr,
            this,
            displayName + " is exhausted (" + std::to_string(after) + ")",
            conditionfeedback::exhaustedLabel(after));
    }
    if (after >= kMaxExhaustionLevel) {
        auto *coop = _game.coop();
        const bool downedCapable = coop && coop->isRevivableCoopAlly(*this);
        if (downedCapable) {
            setRaiseable(true);
        }
        damage(std::numeric_limits<int>::max(), nullptr);
        if (!isDead()) {
            _exhaustionLevel = kMaxExhaustionLevel - 1;
        } else if (coop && coop->isHost() && coop->freeMode()) {
            coop->hostSendCombatLog(
                nullptr,
                this,
                displayName + (downedCapable ? " collapses from exhaustion (downed)" : " dies from exhaustion"));
        }
    }
    return true;
}

bool Creature::removeExhaustionLevels(int levels) {
    if (levels <= 0 || _exhaustionLevel <= 0) {
        return false;
    }
    const int before = _exhaustionLevel;
    const int after = std::max(0, before - levels);
    _exhaustionLevel = after;
    if (before >= 4 && after < 4) {
        _maxHitPoints = derivePermanentMaxHitPoints();
    }
    if (after > 0) {
        _game.floatingText().addCondition(*this, "Exhausted " + std::to_string(after));
        if (auto *coop = _game.coop(); coop && coop->isHost() && coop->freeMode()) {
            coop->hostSendCombatLog(
                nullptr,
                this,
                name() + " is exhausted (" + std::to_string(after) + ")",
                conditionfeedback::exhaustedLabel(after));
        }
    } else if (auto *coop = _game.coop(); coop && coop->isHost() && coop->freeMode()) {
        coop->hostSendCombatLog(nullptr, this, name() + " is no longer exhausted");
    }
    return true;
}

void Creature::clearExhaustion() {
    removeExhaustionLevels(_exhaustionLevel);
}

void Creature::restoreExhaustionLevel(int level) {
    _exhaustionLevel = std::clamp(level, 0, kMaxExhaustionLevel);
}

bool Creature::applyRestrained(
    float seconds,
    const std::shared_ptr<Object> &source,
    int32_t spellId,
    const RepeatSaveSpec *repeatSave) {
    if (!(seconds > 0.0f) || isDead() || plotFlag() ||
        hasEffectImmunity(ImmunityType::Entangle, source ? dyn_cast<Creature>(source.get()) : nullptr)) {
        return false;
    }
    auto entangle = _game.newEffect<EntangleEffect>();
    const Effect *entangleRaw = entangle.get();
    auto slow = _game.newEffect<MovementSpeedDecreaseEffect>(0, 4);
    entangle->setSw5eDerived(true);
    slow->setSw5eDerived(true);
    if (source) {
        entangle->setSaveFacingCreator(source);
        slow->setSaveFacingCreator(source);
    }
    if (spellId >= 0) {
        entangle->setSaveFacingSpellId(spellId);
        slow->setSaveFacingSpellId(spellId);
    }
    auto link = _game.newEffect<LinkEffectsEffect>(std::move(slow), std::move(entangle));
    link->setSw5eDerived(true);
    if (source) {
        link->setSaveFacingCreator(source);
    }
    if (spellId >= 0) {
        link->setSaveFacingSpellId(spellId);
    }
    if (repeatSave && repeatSave->savingThrow >= 1 && repeatSave->savingThrow <= 3) {
        link->setRepeatSave(
            repeatSave->savingThrow,
            repeatSave->dc,
            repeatSave->saveType,
            repeatSave->intervalSeconds);
    }
    applyEffect(link, DurationType::Temporary, seconds);
    const EffectInstance *inst = findEffectInstance(*link);
    if (!inst) {
        return false;
    }
    if (!link->accepts(inst->id, *entangleRaw)) {
        removeEffectsById(inst->id);
        return false;
    }
    return true;
}

bool Creature::crowdControlDiminishes(uint32_t sourceId) const {
    auto *coop = _game.coop();
    if (!coop || !coop->isSandboxHost() || isDead()) {
        return false;
    }
    if (tactical_abilities::isBossLike(*this)) {
        return true;
    }
    const auto &reputes = _game.services().game.reputes;
    return sourceId != 0 && sourceId != id() && reputes.isPvpGuest(id()) && reputes.isPvpGuest(sourceId);
}

float Creature::diminishCrowdControl(int category, float baseSec) {
    if (category < 0 || category >= tactical_abilities::kCcCategoryCount || !(baseSec > 0.0f)) {
        return baseSec;
    }
    const int recent = _ccRecentCount[category];
    const float seconds = tactical_abilities::ccDuration(baseSec, recent);
    const std::string what = tactical_abilities::ccCategoryName(static_cast<tactical_abilities::CcCategory>(category));
    auto *coop = _game.coop();
    const bool log = coop && coop->isHost() && coop->freeMode();
    if (!(seconds > 0.0f)) {
        _game.floatingText().addCondition(*this, "Immune");
        if (log) {
            coop->hostSendCombatLog(nullptr, this, name() + " is immune to " + what + " for now", conditionfeedback::Label::Immune);
        }
        return 0.0f;
    }
    if (recent > 0) {
        _game.floatingText().addCondition(*this, "Diminished");
        if (log) {
            coop->hostSendCombatLog(nullptr, this, name() + "'s " + what + " is diminished", conditionfeedback::Label::Diminished);
        }
    }
    ++_ccRecentCount[category];
    _ccWindowTimer[category] = tactical_abilities::kCcWindowSec;
    return seconds;
}

int Creature::ccRecentCount(int category) const {
    return category >= 0 && category < tactical_abilities::kCcCategoryCount ? _ccRecentCount[category] : 0;
}

float Creature::ccWindowLeft(int category) const {
    return category >= 0 && category < tactical_abilities::kCcCategoryCount ? _ccWindowTimer[category] : 0.0f;
}

void Creature::onInstantAbilityUsed() {
    if (isShocked()) {
        _attackRoundForfeit = true;
    }
}

bool Creature::consumeAttackRoundForfeit() const {
    if (_commanderAttackForfeit) {
        _commanderAttackForfeit = false;
        return true;
    }
    if (!_attackRoundForfeit) {
        return false;
    }
    _attackRoundForfeit = false;
    return true;
}

void Creature::surrender(bool retainOwnEffects) {
    // K2 behaviour, design decision (design note c08_effects): the caller and
    // every creature it is hostile to within 250 m stop fighting.
    static constexpr float kSurrenderRadius = 250.0f;
    if (_isPC || _dead) {
        return;
    }
    // Hostility is judged before the caller's faction changes.
    std::vector<Creature *> affected {this};
    if (auto module = _game.module(); module && module->area()) {
        for (const auto &object : module->area()->getObjectsByType(ObjectType::Creature)) {
            auto *other = static_cast<Creature *>(object.get());
            if (other == this || other->isDead() ||
                glm::distance2(other->position(), _position) > kSurrenderRadius * kSurrenderRadius ||
                !_services.game.reputes.getIsEnemy(*this, *other)) {
                continue;
            }
            affected.push_back(other);
        }
    }
    for (Creature *creature : affected) {
        creature->clearAllActions();
        creature->cancelCombat();
        if (creature != this) {
            creature->clearHostileActionsAgainst(*this);
        }
        // Strip temporary and permanent effects; item and innate ones stay.
        // The retain form keeps what each creature made on itself.
        std::vector<EffectId> stripped;
        for (const EffectInstance &applied : creature->effects()) {
            if (applied.durationType() == DurationType::Equipped ||
                applied.durationType() == DurationType::Innate) {
                continue;
            }
            if (retainOwnEffects && applied.boundCreator().get() == creature) {
                continue;
            }
            stripped.push_back(applied.id);
        }
        for (EffectId id : stripped) {
            creature->removeEffectsById(id);
        }
    }
    // Invalid faction is neutral to every faction, whatever reputes.2da says.
    setFaction(Faction::Invalid);
}

bool Creature::isEntangled() const {
    return hasEffect(EffectType::Entangle);
}

bool Creature::isBlind() const {
    return hasEffect(EffectType::Blindness);
}

bool Creature::isDistracted() const {
    return hasEffect(EffectType::MindTrick) || hasEffect(EffectType::DroidScramble);
}

bool Creature::isConfused() const {
    return hasEffect(EffectType::PsychicStatic);
}

bool Creature::hasBodyFuel() const {
    return hasEffect(EffectType::BodyFuel);
}

bool Creature::isInFury() const {
    return hasEffect(EffectType::Fury);
}

void Creature::addFuryKill() {
    if (isInFury()) {
        _furyDamageBonus = std::min(_furyDamageBonus + 1, kMaximumFuryDamageBonus);
    }
}

void Creature::refreshFactionModifier() {
    std::optional<Faction> modified;
    forEachLiveEffect<FactionModifierEffect>(effects(), [&](const FactionModifierEffect &effect) {
        modified = static_cast<Faction>(effect.newFaction()); // the latest applied wins
    });
    if (modified) {
        if (!_factionBeforeModifier) {
            _factionBeforeModifier = _faction;
        }
        _faction = *modified;
    } else if (_factionBeforeModifier) {
        _faction = *_factionBeforeModifier;
        _factionBeforeModifier.reset();
    }
}

Faction Creature::serializedFaction() const {
    return _factionBeforeModifier.value_or(_faction);
}

int Creature::getForceResistance() const {
    // Resistances do not stack: the best increase counts, every decrease
    // lowers it.
    int best = 0;
    int decrease = 0;
    forEachLiveEffect<ForceResistanceIncreaseEffect>(effects(), [&](const ForceResistanceIncreaseEffect &effect) {
        best = std::max(best, effect.value());
    });
    forEachLiveEffect<ForceResistanceDecreaseEffect>(effects(), [&](const ForceResistanceDecreaseEffect &effect) {
        decrease += std::max(0, effect.value());
    });
    return std::max(0, best - decrease);
}

int Creature::getBlasterDeflectionModifier() const {
    int result = 0;
    forEachLiveEffect<BlasterDeflectionIncreaseEffect>(effects(), [&](const BlasterDeflectionIncreaseEffect &effect) {
        result += effect.change();
    });
    forEachLiveEffect<BlasterDeflectionDecreaseEffect>(effects(), [&](const BlasterDeflectionDecreaseEffect &effect) {
        result -= effect.change();
    });
    result += forms::blasterDeflectionModifier(saberFormInEffect());
    return result;
}

int Creature::getVitalityRegenPercent() const {
    int result = 0;
    forEachLiveEffect<VPRegenModifierEffect>(effects(), [&](const VPRegenModifierEffect &effect) {
        result += effect.percent();
    });
    return result;
}

int Creature::getForcePointRegenPercent() const {
    int result = 0;
    forEachLiveEffect<FPRegenModifierEffect>(effects(), [&](const FPRegenModifierEffect &effect) {
        result += effect.percent();
    });
    return result;
}

int Creature::getVitalityRegenModifierCount() const {
    int result = 0;
    forEachLiveEffect<VPRegenModifierEffect>(effects(), [&](const VPRegenModifierEffect &) {
        ++result;
    });
    return result;
}

int Creature::getItemRegeneration(bool forcePoints) const {
    const auto wanted = forcePoints ? ItemProperty::RegenerationForcePoints : ItemProperty::Regeneration;
    int result = 0;
    for (const auto &[slot, item] : _equipment) {
        if (!item || !equippedItemPropertiesAreActive(slot)) {
            continue;
        }
        for (const auto &property : item->properties()) {
            if (static_cast<ItemProperty>(property.propertyName) != wanted || !item->isPropertyActive(property)) {
                continue;
            }
            result += std::max(0, getItemPropertyValue(_services, property, "value", property.costValue));
        }
    }
    if (!forcePoints) {
        result += _craftedSetRegenBonus;
    }
    return result;
}

int Creature::getForceBodyLevel() const {
    int level = -1;
    forEachLiveEffect<ForceBodyEffect>(effects(), [&](const ForceBodyEffect &effect) {
        if (effect.level() >= 0 && effect.level() <= 2) {
            level = std::max(level, effect.level());
        }
    });
    return level;
}

float gaitPlaybackRate(float groundSpeed, float clipLength, float clipDistance) {
    if (groundSpeed <= 0.0f || clipLength <= 0.0f || clipDistance <= 0.0f) {
        return 1.0f;
    }
    return groundSpeed * clipLength / clipDistance;
}

float Creature::walkSpeed() const {
    resolveMovementSpeeds();
    return _resolvedWalkSpeed * getMovementSpeedFactor();
}

float Creature::runSpeed() const {
    resolveMovementSpeeds();
    return _resolvedRunSpeed * getMovementSpeedFactor();
}

static bool resolveSpeciesFemaleBody(Gender gender, const SpeciesSpec &spec, const SpeciesLook &look) {
    if (!spec.supportsFemale) {
        return false;
    }
    if (spec.defaultMaleHead.empty() && !spec.defaultFemaleHead.empty()) {
        return true;
    }
    std::string h = boost::to_lower_copy(look.headResRef);
    if (!h.empty()) {
        if (h == "p_baodurh" || h == "n_devh" || h.rfind("pmh", 0) == 0 ||
            (h.size() >= 2 && h.compare(h.size() - 2, 2, "_m") == 0)) {
            return false;
        }
        if (h == "p_juhanih" || h == "p_visash" || h == "p_handmaidenh" || h.rfind("pfh", 0) == 0 ||
            (h.size() >= 2 && h.compare(h.size() - 2, 2, "_f") == 0)) {
            return true;
        }
    }
    if (spec.id == "zabrak" && h.empty() && spec.defaultFemaleHead == spec.defaultMaleHead) {
        return false;
    }
    return gender == Gender::Female;
}

static constexpr char kSceneSpeciesPortrait[] = "__species_portrait";

static bool endsWithLower(const std::string &s, const char *suffix) {
    size_t slen = std::char_traits<char>::length(suffix);
    return s.size() >= slen && s.compare(s.size() - slen, slen, suffix) == 0;
}

static std::shared_ptr<Texture> resolveNativePcHumanOverride(
    const resource::ResourceServices &resources,
    const SpeciesSpec &spec,
    bool female,
    uint8_t skinVariant,
    uint8_t accentVariant,
    int dsStage,
    int lightStage = 0) {
    std::string head = boost::to_lower_copy(female ? spec.defaultFemaleHead : spec.defaultMaleHead);
    std::string stem;
    std::string k2Stem;
    if (head == "pmhc01") {
        stem = "po_pmhc1";
        k2Stem = "po_pmhc01";
    } else if (head == "pfhc01") {
        stem = "po_pfhc1";
        k2Stem = "po_pfhc01";
    } else {
        return nullptr;
    }

    std::vector<std::string> cands;
    if (dsStage >= 4) {
        cands.push_back(stem + "d");
        cands.push_back(k2Stem + "d2");
    }
    if (dsStage >= 3) {
        cands.push_back(stem + "d3");
        cands.push_back(k2Stem + "d2");
    }
    if (dsStage >= 2) {
        cands.push_back(stem + "d2");
        cands.push_back(k2Stem + "d1");
    }
    if (dsStage >= 1) {
        cands.push_back(stem + "d1");
        cands.push_back(k2Stem + "d1");
    }
    cands.push_back(stem);
    cands.push_back(k2Stem);

    std::shared_ptr<Texture> basePort;
    std::string chosen;
    for (const auto &c : cands) {
        if (auto tex = resources.textures.get(c, TextureUsage::GUI)) {
            basePort = std::move(tex);
            chosen = c;
            break;
        }
    }
    if (!basePort) {
        return nullptr;
    }

    bool heavyPalette = !spec.palettes.empty() &&
                        spec.palettes[skinVariant % spec.palettes.size()].hueBlend > 0.35f;
    const int effLightStage = (dsStage > 0) ? 0 : lightStage;
    if (heavyPalette || skinVariant > 0 || dsStage > 0 || effLightStage > 0) {
        bool darkBase = dsStage > 0 && spec.authoredDarkBase && chosen != stem && chosen != k2Stem;
        std::string synName = "__species_pc_port:" + spec.id + ":" + (female ? "f" : "m") + ":" +
                              std::to_string(skinVariant) + ":" + std::to_string(dsStage) + ":" +
                              std::to_string(effLightStage);
        if (auto syn = synthesizeSpeciesTexture(
                *basePort, synName, spec, skinVariant, accentVariant,
                dsStage, CorruptionRegion::Portrait, darkBase, effLightStage)) {
            return syn;
        }
    }
    return basePort;
}

static std::shared_ptr<Texture> renderSpeciesModelPortrait(
    Game &game,
    ServicesView &services,
    Gender gender,
    int effectiveApp,
    const SpeciesSpec &spec,
    const SpeciesLook &look,
    int dsStage,
    int lightStage = 0) {
    static thread_local bool sInPortraitStudio = false;
    if (sInPortraitStudio || graphics::isNoGpuMode()) {
        return nullptr;
    }

    auto *realGraphs = dynamic_cast<scene::SceneGraphs *>(&services.scene.graphs);
    auto *realCtx = dynamic_cast<graphics::Context *>(&services.graphics.context);
    if (!realGraphs || !realCtx) {
        return nullptr;
    }

    const int effLightStage = (dsStage > 0) ? 0 : lightStage;
    const bool isFemale = resolveSpeciesFemaleBody(gender, spec, look);
    const std::string cacheKey =
        std::to_string(reinterpret_cast<uintptr_t>(realCtx)) + "|" +
        spec.id + "|" + (isFemale ? "f" : "m") + "|" +
        std::to_string(look.skinVariant) + "|" +
        std::to_string(look.accentVariant) + "|" +
        std::to_string(dsStage) + "|" +
        std::to_string(effLightStage) + "|" +
        boost::to_lower_copy(look.headResRef);

    static std::unordered_map<std::string, std::weak_ptr<Texture>> sPortraitCache;
    if (auto it = sPortraitCache.find(cacheKey); it != sPortraitCache.end()) {
        if (auto cached = it->second.lock()) {
            return cached;
        }
    }

    auto cgHeadLightModel = services.resource.models.get("cghead_light");
    if (!cgHeadLightModel) {
        return nullptr;
    }

    struct StudioGuard {
        bool &flag;
        explicit StudioGuard(bool &f) :
            flag(f) { flag = true; }
        ~StudioGuard() { flag = false; }
    } guard(sInPortraitStudio);

    realGraphs->reserve(kSceneSpeciesPortrait);
    auto &sg = realGraphs->get(kSceneSpeciesPortrait);

    try {
        sg.clear();

        auto studio = game.newPresentationCreature(kSceneSpeciesPortrait);
        studio->setFacing(-glm::half_pi<float>());
        studio->setGender(gender);
        studio->setAppearance(effectiveApp);
        if (spec.tier == SpeciesTier::Tier1FullArmor) {
            studio->equip("g_a_clothes01");
        }
        studio->loadAppearance();
        int previewGE = dsStage > 0
                            ? std::max(0, 40 - (dsStage - 1) * 10)
                            : (effLightStage > 0 ? std::min(100, 50 + effLightStage * 10) : 50);
        studio->setGoodEvilQuiet(previewGE);
        studio->setSpeciesLook(look);
        studio->updateModelAnimation();

        auto creatureModel = std::dynamic_pointer_cast<ModelSceneNode>(studio->sceneNode());
        if (!creatureModel) {
            sg.clear();
            return nullptr;
        }

        studio->setPosition(glm::vec3(0.0f));

        auto root = sg.newModel(*cgHeadLightModel, ModelUsage::GUI);
        root->setCullingEnabled(false);
        root->attach("cghead_light", *creatureModel);
        sg.addRoot(root);
        sg.setAmbientLightColor(glm::vec3(0.14f, 0.14f, 0.14f));

        // Measure posed head_g height & XY before aiming camera (never use camerahookm's
        // wide-bezel yaw, which shifts the bust off-center in a 1:1 square frame).
        sg.update(0.0f);
        creatureModel->computeAABB();

        const float baseZ = creatureModel->origin().z;
        float headRelZ = 1.62f;
        bool hasHeadZ = false;
        if (auto *headAtt = dynamic_cast<ModelSceneNode *>(creatureModel->getAttachment(g_headHookNode))) {
            headAtt->computeAABB();
            if (auto *hg = headAtt->getNodeByName("head_g")) {
                headRelZ = hg->origin().z - baseZ;
                hasHeadZ = true;
            } else {
                headRelZ = (headAtt->origin().z - baseZ) + 0.08f;
                hasHeadZ = true;
            }
        }
        if (!hasHeadZ) {
            if (auto *hg = creatureModel->getNodeByName("head_g")) {
                headRelZ = hg->origin().z - baseZ;
            } else if (auto *ch = creatureModel->getNodeByName("camerahook")) {
                headRelZ = ch->origin().z - baseZ;
            }
        }

        const char *hookName = isFemale ? "camerahookf" : "camerahookm";
        auto *hookNode = root->getNodeByName(hookName);
        if (!hookNode) {
            hookNode = root->getNodeByName("camerahookm");
        }
        const glm::vec3 eyePos = hookNode ? hookNode->origin() : glm::vec3(1.01f, -0.443f, 0.097f);

        const float topRelZ = creatureModel->aabb().max().z;
        const float worldBottom = headRelZ - 0.185f;
        const float worldTop = std::max(headRelZ + 0.18f, topRelZ + 0.040f);
        const float scale = std::clamp(0.5f * (worldTop - worldBottom), 0.175f, 0.295f);
        const float anchorZ = 0.5f * (worldTop + worldBottom) - eyePos.z;

        studio->setPosition(glm::vec3(0.0f, 0.0f, -anchorZ));
        sg.update(0.0f);

        const glm::vec3 baseXY = creatureModel->origin();
        glm::vec3 headXY = baseXY;
        if (auto *headAtt = dynamic_cast<ModelSceneNode *>(creatureModel->getAttachment(g_headHookNode))) {
            if (auto *hg = headAtt->getNodeByName("head_g")) {
                headXY = hg->origin();
            } else {
                headXY = headAtt->origin();
            }
        } else if (auto *hg = creatureModel->getNodeByName("head_g")) {
            headXY = hg->origin();
        }
        // Blend lightly toward posed head_g XY so long-snouted or forward-leaning skulls
        // (e.g. Rakata cranium crests) keep clean horizontal margins on both sides.
        const glm::vec2 targetXY = glm::mix(glm::vec2(baseXY.x, baseXY.y), glm::vec2(headXY.x, headXY.y), 0.35f);
        const glm::vec3 targetPos(targetXY.x, targetXY.y, eyePos.z);

        auto cam = sg.newCamera();
        cam->setOrthographicProjection(-scale, scale, -scale, scale, 0.1f, 10.0f);
        cam->setLocalTransform(glm::inverse(glm::lookAt(eyePos, targetPos, glm::vec3(0.0f, 0.0f, 1.0f))));
        sg.setActiveCamera(cam.get());
        // Pass 1 activates cghead_light's studio lights; pass 2 fades them to full strength (1.0f).
        sg.update(0.5f);
        sg.update(0.5f);

        std::optional<std::reference_wrapper<Texture>> out;
        realCtx->withBlendMode(BlendMode::None, [&]() {
            out = sg.render(glm::ivec2(256, 256));
        });

        std::shared_ptr<Texture> portrait;
        if (out && out->get().nameGL() != 0) {
            realCtx->bindTexture(out->get());
            out->get().flushGPUToCPU();
            std::string synName = "__species_model_port:" + spec.id + ":" + (isFemale ? "f" : "m") + ":" +
                                  std::to_string(look.skinVariant) + ":" + std::to_string(dsStage);
            portrait = compositeRenderedPortraitToTexture(synName, out->get(), 128);
        }

        sg.clear();
        realCtx->resetDrawFramebuffer();
        realCtx->resetReadFramebuffer();

        if (portrait) {
            sPortraitCache[cacheKey] = portrait;
        }
        return portrait;
    } catch (const std::exception &) {
        sg.clear();
        realCtx->resetDrawFramebuffer();
        realCtx->resetReadFramebuffer();
        return nullptr;
    }
}

static std::shared_ptr<Texture> resolveAndSynthesizeSpeciesPortrait(
    Game &game,
    ServicesView &services,
    const std::string &sceneName,
    int portraitId,
    Gender gender,
    int effectiveApp,
    const SpeciesSpec *speciesSpec,
    const SpeciesLook &look,
    int dsStage,
    int lightStage = 0) {
    if (!speciesSpec) {
        return resolveCreaturePortrait(services.game.portraits, portraitId, effectiveApp, dsStage);
    }
    if (sceneName == kSceneSpeciesPortrait) {
        return nullptr;
    }

    const int effLightStage = (dsStage > 0) ? 0 : lightStage;
    const bool isFemale = resolveSpeciesFemaleBody(gender, *speciesSpec, look);
    auto policy = resolveSpeciesPortraitPolicy(*speciesSpec, isFemale, look.skinVariant, dsStage);
    bool heavyPalette = !speciesSpec->palettes.empty() &&
                        speciesSpec->palettes[look.skinVariant % speciesSpec->palettes.size()].hueBlend > 0.35f;

    if (policy.mode == SpeciesPortraitMode::NativePcHuman) {
        if (auto ovr = resolveNativePcHumanOverride(
                services.resource, *speciesSpec, isFemale,
                look.skinVariant, look.accentVariant, dsStage, effLightStage)) {
            return ovr;
        }
        auto port = resolveCreaturePortrait(services.game.portraits, portraitId, effectiveApp, dsStage);
        if (port && (heavyPalette || look.skinVariant > 0 || (effLightStage > 0 && speciesSpec->id == "human"))) {
            std::string synName = "__species_port:" + speciesSpec->id + ":" +
                                  std::to_string(look.skinVariant) + ":" + std::to_string(dsStage) + ":" +
                                  std::to_string(effLightStage);
            if (auto synPort = synthesizeSpeciesTexture(
                    *port, synName, *speciesSpec,
                    look.skinVariant, look.accentVariant,
                    dsStage, CorruptionRegion::Portrait, dsStage > 0 && speciesSpec->authoredDarkBase, effLightStage)) {
                return synPort;
            }
        }
        return port;
    }

    if (policy.mode == SpeciesPortraitMode::NativeCompanion) {
        std::shared_ptr<Texture> compTex;
        std::string chosen;
        for (const auto &cand : policy.nativeCandidates) {
            if (auto tex = services.resource.textures.get(cand, TextureUsage::GUI)) {
                compTex = std::move(tex);
                chosen = cand;
                break;
            }
        }
        if (compTex) {
            const bool skipHanharrTint = (chosen == "po_phanharr");
            const bool darkBase = dsStage > 0 && (endsWithLower(chosen, "d1") || endsWithLower(chosen, "d2"));
            if (policy.tintNative && !skipHanharrTint && (heavyPalette || look.skinVariant > 0)) {
                std::string synName = "__species_comp_port:" + speciesSpec->id + ":" +
                                      std::to_string(look.skinVariant) + ":" + std::to_string(dsStage) + ":" +
                                      std::to_string(effLightStage);
                if (auto syn = synthesizeSpeciesTexture(
                        *compTex, synName, *speciesSpec,
                        look.skinVariant, look.accentVariant,
                        dsStage, CorruptionRegion::Portrait, darkBase, effLightStage)) {
                    return syn;
                }
            }
            return compTex;
        }
    }

    if (auto rendered = renderSpeciesModelPortrait(
            game, services, gender, effectiveApp, *speciesSpec, look, dsStage, effLightStage)) {
        return rendered;
    }
    return resolveCreaturePortrait(services.game.portraits, portraitId, effectiveApp, dsStage);
}

void Creature::loadAppearanceProperties() {
    std::shared_ptr<TwoDA> appearances(_services.resource.twoDas.get("appearance"));
    if (!appearances) {
        throw ResourceNotFoundException("appearance 2DA not found");
    }

    int effectiveApp = _appearance;
    const SpeciesSpec *speciesSpec = !_speciesLook.empty() ? findPlayableSpecies(_speciesLook.speciesId) : nullptr;
    if (speciesSpec) {
        if (speciesSpec->tier == SpeciesTier::Tier2FixedAttire ||
            speciesSpec->tier == SpeciesTier::Tier3CreatureModel) {
            const bool isTier3 = (speciesSpec->tier == SpeciesTier::Tier3CreatureModel);
            effectiveApp = _appearance;
            if (isTier3) {
                int app = resolveSpeciesFemaleBody(_gender, *speciesSpec, _speciesLook)
                              ? speciesSpec->k1k2FemaleBodyApp
                              : speciesSpec->k1k2MaleBodyApp;
                if (app >= 0 && app < appearances->getRowCount()) {
                    effectiveApp = app;
                }
            }
            _modelType = isTier3 ? ModelType::Creature : ModelType::Droid;
            _walkSpeed = appearances->getFloat(effectiveApp, "walkdist", 1.0f);
            _runSpeed = appearances->getFloat(effectiveApp, "rundist", 1.0f);
            _appearanceMoveRate = boost::to_lower_copy(appearances->getString(effectiveApp, "moverate"));
            _resolvedForAppearance = -1;
            float personalSpace = appearances->getFloat(effectiveApp, "perspace", 0.6f);
            _creaturePersonalSpace = appearances->getFloat(effectiveApp, "creperspace", personalSpace);
            _size = static_cast<CreatureSize>(appearances->getInt(
                effectiveApp,
                "sizecategory",
                static_cast<int>(CreatureSize::Invalid)));
            _footstepType = appearances->getInt(effectiveApp, "footsteptype", -1);
            if (isTier3) {
                _envmap = boost::to_lower_copy(appearances->getString(effectiveApp, "envmap"));
            } else {
                _envmap.clear();
            }
        } else {
            effectiveApp = resolveSpeciesFemaleBody(_gender, *speciesSpec, _speciesLook)
                               ? speciesSpec->k1k2FemaleBodyApp
                               : speciesSpec->k1k2MaleBodyApp;
            if (effectiveApp < 0 || effectiveApp >= appearances->getRowCount()) {
                effectiveApp = _appearance;
            }
            _modelType = ModelType::Character;
            _walkSpeed = appearances->getFloat(effectiveApp, "walkdist", 1.0f);
            _runSpeed = appearances->getFloat(effectiveApp, "rundist", 1.0f);
            _appearanceMoveRate = boost::to_lower_copy(appearances->getString(effectiveApp, "moverate"));
            _resolvedForAppearance = -1;
            float personalSpace = appearances->getFloat(effectiveApp, "perspace", 0.6f);
            _creaturePersonalSpace = appearances->getFloat(effectiveApp, "creperspace", personalSpace);
            _size = static_cast<CreatureSize>(appearances->getInt(
                effectiveApp,
                "sizecategory",
                static_cast<int>(CreatureSize::Invalid)));
            _footstepType = appearances->getInt(effectiveApp, "footsteptype", -1);
            _envmap = boost::to_lower_copy(appearances->getString(effectiveApp, "envmap"));
        }
    } else {
        _modelType = parseModelType(appearances->getString(_appearance, "modeltype"));
        // walkdist/rundist are the ground one loop of the walk/run clip covers
        // (design note p2_timing). The driveanim* columns belong to direct
        // (keyboard) driving and are not the clip distances.
        _walkSpeed = appearances->getFloat(_appearance, "walkdist", 1.0f);
        _runSpeed = appearances->getFloat(_appearance, "rundist", 1.0f);
        _appearanceMoveRate = boost::to_lower_copy(appearances->getString(_appearance, "moverate"));
        _resolvedForAppearance = -1;
        float personalSpace = appearances->getFloat(_appearance, "perspace", 0.6f);
        _creaturePersonalSpace = appearances->getFloat(_appearance, "creperspace", personalSpace);
        _size = static_cast<CreatureSize>(appearances->getInt(
            _appearance,
            "sizecategory",
            static_cast<int>(CreatureSize::Invalid)));
        _footstepType = appearances->getInt(_appearance, "footsteptype", -1);
        _envmap = boost::to_lower_copy(appearances->getString(_appearance, "envmap"));
    }

    int dsStage = darkSideStage();
    int lsStage = (dsStage > 0) ? 0 : lightSideStage();
    _portrait = resolveAndSynthesizeSpeciesPortrait(
        _game, _services, _sceneName, _portraitId, _gender,
        effectiveApp, speciesSpec, _speciesLook, dsStage, lsStage);
}

void Creature::loadAppearance() {
    loadAppearanceProperties();

    auto modelSceneNode = buildModel();
    if (modelSceneNode) {
        _sceneNode = modelSceneNode;
        finalizeModel(*modelSceneNode);
        _sceneNode->setUser(*this);
        _sceneNode->setLocalTransform(_transform);
        _sceneNode->setEnabled(_visible);
    }

    _animDirty = true;
}

Creature::ModelType Creature::parseModelType(const std::string &s) const {
    if (s == "S" || s == "L") {
        return ModelType::Creature;
    } else if (s == "F") {
        return ModelType::Droid;
    } else if (s == "B") {
        return ModelType::Character;
    }

    throw std::invalid_argument(str(boost::format("Model type '%s' is not supported") % s));
}

void Creature::updateModel() {
    if (!_sceneNode) {
        return;
    }
    auto bodyModelName = getBodyModelName();
    if (bodyModelName.empty()) {
        return;
    }
    auto replacement = _services.resource.models.get(bodyModelName);
    if (!replacement) {
        return;
    }
    auto model = std::static_pointer_cast<ModelSceneNode>(_sceneNode);
    model->setModel(*replacement);
    finalizeModel(*model);
    if (!_stunt) {
        model->setLocalTransform(_transform);
    }
    _animDirty = true;
}

void Creature::loadTransformFromGIT(const resource::generated::GIT_Creature_List &git) {
    _position[0] = git.XPosition;
    _position[1] = git.YPosition;
    _position[2] = git.ZPosition;

    float cosine = git.XOrientation;
    float sine = git.YOrientation;
    _orientation = yawQuat(-portable::atan2f(cosine, sine));

    updateTransform();
}

bool Creature::isDebilitated() const {
    return _combatState.debilitated || hasEffect(EffectType::Stunned);
}

bool Creature::isTemporarilyDead() const {
    return _game.party().isMember(*this) && currentHitPoints() <= 0;
}

bool Creature::isInvisibleTo(const Creature &observer) const {
    for (const EffectInstance *appliedPtr : flatEffects()) {
        const EffectInstance &applied = *appliedPtr;
        if (!applied.hasLiveRuntimeSource() ||
            applied.type() != EffectType::Invisibility ||
            !applied.appliesVersus(&observer)) {
            continue;
        }

        auto type = static_cast<InvisibilityType>(
            applied.integerParameter(0));
        switch (type) {
        case InvisibilityType::Normal:
        case InvisibilityType::Improved:
            if (observer.hasVisibilityCounter(
                    kSeeInvisibleCounter | kTrueSeeingCounter)) {
                continue;
            }
            return true;
        case InvisibilityType::Darkness:
            if (observer.hasVisibilityCounter(
                    kUltravisionCounter | kTrueSeeingCounter)) {
                continue;
            }
            return true;
        }
    }
    return false;
}

void Creature::setVisibilityCounter(uint8_t bit) {
    _visibilityCounterBits |= bit;
}

bool Creature::hasVisibilityCounter(uint8_t bits) const {
    uint8_t effective = _visibilityCounterBits;
    if (!hasEffect(EffectType::SeeInvisible)) {
        effective &= ~kSeeInvisibleCounter;
    }
    if (!hasEffect(EffectType::TrueSeeing)) {
        effective &= ~kTrueSeeingCounter;
    }
    if (!hasEffect(EffectType::Ultravision) &&
        !_trueSeeingUltravisionQuirk) {
        effective &= ~kUltravisionCounter;
    }
    return (effective & bits) != 0;
}

void Creature::restoreVisibilityCounter(
    EffectType type,
    uint8_t bit,
    EffectId removedEffect,
    bool trueSeeingRemovalQuirk) {

    _visibilityCounterBits &= ~bit;
    if (bit == kUltravisionCounter) {
        _trueSeeingUltravisionQuirk = false;
    }
    bool another = std::any_of(
        effects().begin(),
        effects().end(),
        [type, removedEffect](const EffectInstance &applied) {
            return applied.id != removedEffect &&
                   applied.hasLiveRuntimeSource() &&
                   applied.type() == type;
        });
    if (another) {
        if (trueSeeingRemovalQuirk) {
            _visibilityCounterBits |= kUltravisionCounter;
            _trueSeeingUltravisionQuirk = true;
        } else {
            _visibilityCounterBits |= bit;
        }
    }
}

void Creature::refreshVisibilityPerception() {
    auto module = _game.module();
    auto area = module ? module->area() : nullptr;
    if (area && area->isObjectResident(*this)) {
        area->refreshPerceptionFor(*this);
    }
}

void Creature::clearHostileActionsAgainst(const Object &object) {
    auto attackTarget = _combatState.attackTarget.resolve();
    if (attackTarget.get() == &object) {
        _combatState.attackTarget.reset();
        _combatState.shouldDeactivate = true;
    }

    for (auto it = _actions.begin(); it != _actions.end();) {
        const std::shared_ptr<Action> &action = *it;
        std::shared_ptr<Object> target;
        if (action && action->type() == ActionType::AttackObject) {
            target = static_cast<AttackObjectAction &>(*action).target();
        } else if (action && action->type() == ActionType::UseFeat) {
            auto &featAction = static_cast<UseFeatAction &>(*action);
            if (isPhysicalAttackFeat(featAction.feat())) {
                target = featAction.target();
            }
        } else if (action && action->type() == ActionType::CastSpellAtObject && action != getCurrentAction()) {
            // A queued cast or item use at it; one already under way plays out.
            target = static_cast<CastSpellAtObjectAction &>(*action).target();
        }

        if (target.get() != &object) {
            ++it;
            continue;
        }
        action->cancel(action, *this);
        action->markCancelled();
        it = _actions.erase(it);
    }
}

bool Creature::canExecuteActions() const {
    return !hasEffect(EffectType::Stunned) &&
           !hasEffect(EffectType::CutSceneStunned) &&
           !isChoked() &&
           !isHeldInPose();
}

bool Creature::isChoked() const {
    return hasEffect(EffectType::Choke);
}

std::string Creature::getHeldPoseAnimation() const {
    if (hasEffect(EffectType::Crush)) {
        return "forcecrush";
    }
    if (hasEffect(EffectType::WhirlWind)) {
        return "whirlwind";
    }
    if (hasEffect(EffectType::Paralyze) || hasEffect(EffectType::CutSceneParalyze)) {
        return "paralyzed";
    }
    if (hasEffect(EffectType::Sleep)) {
        return "sleep";
    }
    if (hasEffect(EffectType::Horrified) || hasEffect(EffectType::CutSceneHorrified)) {
        return "horror";
    }
    if (hasEffect(EffectType::DroidStun)) {
        // Droids shut down; a droid model without the clip twitches instead.
        auto model = std::static_pointer_cast<ModelSceneNode>(_sceneNode);
        if (model && !model->model().getAnimation("disabled")) {
            return getFirstIfCreatureModel("cspasm", "spasm");
        }
        return "disabled";
    }
    if (hasEffect(EffectType::LightsaberThrow)) {
        // The saber is out: the thrower waits, hand raised, for it to return.
        return "throwsablp";
    }
    return "";
}

bool Creature::isHeldInPose() const {
    return isKnockedDown() || !getHeldPoseAnimation().empty();
}

void Creature::enterHeldPose() {
    setMovementType(MovementType::None);
    if (!isKnockedDown()) {
        resumeStateDrivenAnimation();
    }
}

void Creature::leaveHeldPose() {
    if (!isKnockedDown()) {
        resumeStateDrivenAnimation();
    }
}

bool Creature::isKnockdownHeld() const {
    return hasEffect(EffectType::Knockdown) ||
           hasEffect(EffectType::ForcePushed) ||
           hasEffect(EffectType::ForcePushTargeted);
}

void Creature::knockDown() {
    if (_dead || isKnockedDown()) {
        return;
    }
    static constexpr float kDefaultFallLength = 1.0f;
    static constexpr float kDefaultGetUpLength = 1.5f;

    // Humanoid supermodels fall with g1y1 and get up with g1z1, holding the
    // last frame of the fall while down. Creature and droid models have a
    // fall, a lying loop and a get-up of their own.
    auto model = std::static_pointer_cast<ModelSceneNode>(_sceneNode);
    bool humanoid = _modelType == ModelType::Character;
    if (model) {
        if (model->model().getAnimation("g1y1")) {
            humanoid = true;
        } else if (model->model().getAnimation("ckdbck")) {
            humanoid = false;
        }
    }
    if (humanoid) {
        _knockdown.fallAnim = "g1y1";
        _knockdown.downAnim.clear();
        _knockdown.getUpAnim = "g1z1";
    } else {
        _knockdown.fallAnim = "ckdbck";
        _knockdown.downAnim = "ckdbcklp";
        _knockdown.getUpAnim = "cgustandb";
    }
    auto clipLength = [&model](const std::string &name, float fallback) {
        auto anim = model ? model->model().getAnimation(name) : nullptr;
        return anim && anim->length() > 0.0f ? anim->length() : fallback;
    };
    _knockdown.fallLength = clipLength(_knockdown.fallAnim, kDefaultFallLength);
    _knockdown.getUpLength = clipLength(_knockdown.getUpAnim, kDefaultGetUpLength);

    setMovementType(MovementType::None);
    setKnockdownPhase(KnockdownPhase::Falling);
    updateModelAnimation();
}

void Creature::startKnockback(const glm::vec2 &direction, float distance, bool ignoreObstacles) {
    if (_dead || distance <= 0.0f || glm::length(direction) < 1e-4f) {
        return;
    }
    hitphysics::initKnockback(_knockback, direction, distance, ignoreObstacles);
    snapPresentation();
}

void Creature::setKnockdownPhase(KnockdownPhase phase) {
    _knockdown.phase = phase;
    _knockdown.phaseTime = 0.0f;
    _knockdown.clipStarted = false;
    _animFireForget = false;
    _animDirty = true;
}

void Creature::updateKnockdown(float dt) {
    if (_dead) {
        _knockback = hitphysics::KnockbackState {};
        _knockdown.phase = KnockdownPhase::None;
        return;
    }

    if (_knockback.remaining > 0.0f) {
        const float step = hitphysics::stepKnockback(_knockback, dt);
        const float impactSpeed = _knockback.velocity;
        bool moved = true;
        auto module = _game.module();
        auto area = module ? module->area() : nullptr;
        if (step > 0.0f) {
            if (area) {
                moved = area->knockbackCreature(*this, _knockback.direction, step, _knockback.ignoreObstacles);
            } else {
                setPosition(_position + glm::vec3(_knockback.direction * step, 0.0f));
            }
        }
        if (moved) {
            _knockback.remaining = std::max(0.0f, _knockback.remaining - step);
        } else {
            if (hitphysics::isWallSlamImpact(_knockback)) {
                _knockback.wallSlammed = true;
                const int slamDmg = hitphysics::wallSlamDamage(impactSpeed);
                auto dmgEffect = _game.newEffect<DamageEffect>(slamDmg, DamageType::Bludgeoning, DamagePower::Normal);
                applyEffect(std::move(dmgEffect), DurationType::Instant);
                incrementWallSlamCount();
                _game.floatingText().addMessage(*this, "WALL SLAM! -" + std::to_string(slamDmg));
                bark(SoundSetEntry::PainGrunt1, 100);
                if (!graphics::isNoGpuMode() && !_sceneName.empty()) {
                    const glm::vec3 impactPos = _position + glm::vec3(_knockback.direction * 0.35f, 0.9f);
                    hitvisuals::presentAt(_game, _services, hitvisuals::kSparksParry, impactPos, getFacing());
                    _services.scene.graphs.get(_sceneName).addTransientPointLight(
                        impactPos, glm::vec3(1.0f, 0.55f, 0.2f), 4.2f, 2.0f, 0.18f);
                    if (auto model = std::dynamic_pointer_cast<scene::ModelSceneNode>(_sceneNode)) {
                        model->triggerHitRecoil(-glm::vec3(_knockback.direction, 0.0f), 1.75f);
                    }
                }
                if (auto *coop = _game.coop(); coop && coop->isHost() && coop->freeMode()) {
                    coop->hostSendCombatLog(nullptr, this, name() + " slams into obstacle (" + std::to_string(slamDmg) + " dmg)");
                }
            }
            _knockback.remaining = 0.0f;
            _knockback.velocity = 0.0f;
        }
    }

    if (_knockdown.phase == KnockdownPhase::None) {
        return;
    }
    _knockdown.phaseTime += dt;
    switch (_knockdown.phase) {
    case KnockdownPhase::Falling:
        if (_knockdown.phaseTime >= _knockdown.fallLength) {
            setKnockdownPhase(isKnockdownHeld() ? KnockdownPhase::Down : KnockdownPhase::GettingUp);
        }
        break;
    case KnockdownPhase::Down:
        if (!isKnockdownHeld()) {
            setKnockdownPhase(KnockdownPhase::GettingUp);
        }
        break;
    case KnockdownPhase::GettingUp:
        if (_knockdown.phaseTime >= _knockdown.getUpLength) {
            setKnockdownPhase(KnockdownPhase::None);
        }
        break;
    default:
        break;
    }
}

void Creature::setDestroyable(bool destroyable, bool raiseable, bool selectableWhenDead) {
    _destroyable = destroyable;
    _raiseable = raiseable;
    _selectableWhenDead = selectableWhenDead;
}

bool Creature::resurrect(int hpPercent) {
    if (!_dead || !_raiseable) {
        return false;
    }
    int hitPoints = 1;
    if (hpPercent > 0) {
        hitPoints = std::max(1, static_cast<int>(
                                    (static_cast<int64_t>(maxHitPoints()) * hpPercent) / 100));
    }
    setCurrentHitPoints(hitPoints);
    if (_dead) {
        // Min-HP rules or a TSL PC threshold kept it down.
        return false;
    }
    // Death renamed the creature "Remains".
    std::string restored = _firstName.str();
    const std::string &lastName = _lastName.str();
    if (!restored.empty() && !lastName.empty()) {
        restored += ' ';
    }
    restored += lastName;
    if (restored.empty() && !_preDeathName.empty()) {
        restored = _preDeathName;
    }
    if (!restored.empty()) {
        _name = std::move(restored);
    } else if (!_name.empty() && _name == _services.resource.strings.getText(kStrRefRemains)) {
        _name.clear();
    }
    _replicaDowned = false;
    if (_exhaustionLevel >= kMaxExhaustionLevel) {
        _exhaustionLevel = kMaxExhaustionLevel - 1;
    }
    _animFireForget = false;
    _animDirty = true;
    playAnimation("getupdead", AnimationProperties::fromFlags(AnimationFlags::blend));
    return true;
}

bool Creature::isSelectable() const {
    if (!_visible || (_game.coop() && _game.coop()->isDedicatedHostDummy(*this))) {
        return false;
    }
    if (_replicaDowned || (_dead && _game.party().isMember(*this))) {
        return true;
    }
    bool hasDropableItems = false;
    for (auto &item : _items) {
        if (item->isDropable()) {
            hasDropableItems = true;
            break;
        }
    }
    return !_dead || hasDropableItems || _selectableWhenDead;
}

void Creature::update(float dt) {
    Object::update(dt);
    runPendingScriptEvents();
    // Movement restriction belongs to an action in progress. With no action
    // left nothing can release it, so never let it outlive the queue.
    if (_movementRestricted && actions().empty()) {
        _movementRestricted = false;
    }
    _recentRangedHitTimer = std::max(0.0f, _recentRangedHitTimer - std::max(0.0f, dt));
    updateKnockdown(dt);
    updateModelAnimation();
    updateCombat(dt);
    updateEnemyFormAI(dt);
    updateTacticalAbilityTimers(dt);
    updateForceBlades(dt);
    updateCombatHandover(dt);
    updateIdleFollow(dt);
    if (!graphics::isNoGpuMode()) {
        updateLightsaberSoundPositions();
        updateLightsaberPresentationEffects(dt);
        updateFormAuraVisual(dt);
        updateGuardianAuraVisual(dt);
    }
    updateLightsaberStow(false);
    updateDecay(dt);
    updateStealth();
}

// Body decay and body bags (engine design notes "Loot on death and body bags").
static constexpr float kDefaultDestroyObjectDelay = 3.0f;
static constexpr int kBodyBagFallbackAppearance = 3; // placeables.2da Backpack
static constexpr char kBodyBagTag[] = "Body Bag";
static constexpr char kCreditsTemplate[] = "g_i_credits001";

void Creature::updateDecay(float dt) {
    if (!_dead) {
        _decayTimer.reset();
        return;
    }
    if (_decayed || !_destroyable || _plot || _game.party().isMember(*this)) {
        return;
    }
    if (!_decayTimer) {
        // Removal waits appearance.2da DestroyObjectDelay; blank means 3 s.
        float delay = kDefaultDestroyObjectDelay;
        if (auto appearances = _services.resource.twoDas.get("appearance")) {
            if (auto value = appearances->getFloatOpt(static_cast<int>(_appearance), "destroyobjectdelay")) {
                delay = *value;
            }
        }
        _decayTimer = delay;
    }
    *_decayTimer -= dt;
    if (*_decayTimer > 0.0f) {
        return;
    }
    auto module = _game.module();
    if (!module || !module->area()) {
        return;
    }
    _decayed = true;
    if (!_practiceActor) {
        spawnBodyBag();
    }
    module->area()->destroyObject(*this);
}

void Creature::spawnBodyBag() {
    auto bodyBags = _services.resource.twoDas.get("bodybag");
    if (!bodyBags) {
        return;
    }
    // The creature's BodyBag row, else its appearance's.
    int row = _bodyBagId == 0xFF ? 0 : _bodyBagId;
    if (row == 0) {
        if (auto appearances = _services.resource.twoDas.get("appearance")) {
            row = appearances->getInt(static_cast<int>(_appearance), "body_bag", 0);
        }
    }
    if (row < 0 || row >= bodyBags->getRowCount()) {
        row = 0;
    }
    bool corpse = bodyBags->getBool(row, "corpse");
    bool loot = _gold > 0 || std::any_of(_items.begin(), _items.end(), [](const auto &item) { return item->isDropable(); });
    if (!corpse && !loot) {
        return;
    }
    int appearance = bodyBags->getInt(row, "appearance", -1);
    if (appearance < 0) {
        appearance = kBodyBagFallbackAppearance;
    }
    int nameStrRef = bodyBags->getInt(row, "name", kStrRefRemains);
    auto gff = Gff::Builder()
                   .field(Gff::Field::newCExoString("Tag", kBodyBagTag))
                   .field(Gff::Field::newCExoLocString("LocName", nameStrRef, ""))
                   .field(Gff::Field::newDword("Appearance", static_cast<uint32_t>(appearance)))
                   .field(Gff::Field::newByte("Useable", 1))
                   .field(Gff::Field::newByte("HasInventory", 1))
                   .field(Gff::Field::newByte("PartyInteract", 1))
                   .field(Gff::Field::newByte("IsBodyBag", 1))
                   .field(Gff::Field::newByte("IsCorpse", corpse ? 1 : 0))
                   .field(Gff::Field::newByte("DieWhenEmpty", corpse ? 0 : 1))
                   .field(Gff::Field::newByte("Plot", corpse ? 0 : 1))
                   .field(Gff::Field::newByte("Faction", 1))
                   .field(Gff::Field::newShort("HP", 15))
                   .field(Gff::Field::newByte("Hardness", 5))
                   .field(Gff::Field::newByte("Fort", 16))
                   .field(Gff::Field::newFloat("Bearing", getFacing()))
                   .field(Gff::Field::newFloat("X", _position.x))
                   .field(Gff::Field::newFloat("Y", _position.y))
                   .field(Gff::Field::newFloat("Z", _position.z))
                   .build();
    auto bag = _game.newPlaceableFromGff(*gff, "bodybag", _sceneName);
    if (!bag) {
        return;
    }
    // The loot moves now: droppable items, then the gold as one credits item.
    moveDropableItemsTo(*bag);
    if (_gold > 0) {
        bag->addItem(kCreditsTemplate, _gold, true);
        _gold = 0;
    }
    _game.module()->area()->add(bag);
    debug("Creature " + _tag + " left a body bag");
}

void Creature::syncTalkLayer(ModelSceneNode &model) {
    // The state-driven path below plays the talk overlay along with the body
    // clip. It does not run while an explicitly played clip (a dialogue
    // gesture, a stunt) owns the body, and playing that clip drops the overlay
    // too: the speaker's mouth then stays shut. A layer sits on top of any
    // body clip and so covers that gap.
    const bool statePathRuns = _animFireForget ? model.isAnimationFinished() : _animDirty;
    auto talkAnim = model.model().getAnimation(getHeadTalkAnimation());
    if (!talkAnim) {
        _talkLayerOn = false;
        return;
    }
    if (_talking && !_dead && !statePathRuns) {
        if (!_talkLayerOn || _talkLayerLip != _lipAnimation) {
            if (_talkLayerOn) {
                model.fadeOutLayer(talkAnim->name(), true);
            }
            auto talkProperties = AnimationProperties::fromFlags(AnimationFlags::loopOverlay | AnimationFlags::layer | AnimationFlags::propagate);
            talkProperties.speed = _lipAnimation ? 1.0f : _silentTalkSpeed;
            model.playAnimation(*talkAnim, _lipAnimation, std::move(talkProperties));
            _talkLayerOn = true;
            _talkLayerLip = _lipAnimation;
        }
    } else if (_talkLayerOn) {
        model.fadeOutLayer(talkAnim->name(), true);
        _talkLayerOn = false;
        _talkLayerLip.reset();
    }
}

void Creature::updateModelAnimation() {
    auto model = std::static_pointer_cast<ModelSceneNode>(_sceneNode);
    if (!model)
        return;

    // While a stunt or gesture clip owns the body, the mouth still moves.
    syncTalkLayer(*model);

    if (_animFireForget) {
        if (!model->isAnimationFinished())
            return;

        _animFireForget = false;
        _animDirty = true;
    }
    if (!_animDirty)
        return;

    std::shared_ptr<Animation> anim;
    std::shared_ptr<Animation> talkAnim;
    // Knockdown fall and get-up play once and hold their last frame.
    bool playOnce = false;

    switch (_movementType) {
    case MovementType::Run:
        anim = resolveCreatureAnimation(_modelType, model->model(), getRunAnimation());
        if (_talking && !_dead) {
            // The mouth moves while the speaker walks or runs (a soldier
            // delivering a line as he storms in).
            talkAnim = model->model().getAnimation(getHeadTalkAnimation());
        }
        break;
    case MovementType::Walk:
        anim = resolveCreatureAnimation(_modelType, model->model(), getWalkAnimation());
        if (_talking && !_dead) {
            talkAnim = model->model().getAnimation(getHeadTalkAnimation());
        }
        break;
    default:
        if (_dead) {
            anim = resolveCreatureAnimation(_modelType, model->model(), getDeadAnimation());
        } else if (isKnockedDown() && _knockdown.clipStarted) {
            // Other state changes (combat, equipment) must not restart the
            // fall or get-up clip part way through.
        } else if (isKnockedDown()) {
            _knockdown.clipStarted = true;
            switch (_knockdown.phase) {
            case KnockdownPhase::Falling:
                anim = model->model().getAnimation(_knockdown.fallAnim);
                playOnce = true;
                break;
            case KnockdownPhase::Down:
                // With no lying loop, the last frame of the fall still holds.
                if (!_knockdown.downAnim.empty()) {
                    anim = model->model().getAnimation(_knockdown.downAnim);
                }
                break;
            default:
                anim = model->model().getAnimation(_knockdown.getUpAnim);
                playOnce = true;
                break;
            }
        } else if (isChoked()) {
            anim = model->model().getAnimation("choke");
        } else if (auto held = getHeldPoseAnimation(); !held.empty()) {
            anim = model->model().getAnimation(held);
        } else if (_talking) {
            anim = model->model().getAnimation(getTalkNormalAnimation());
            talkAnim = model->model().getAnimation(getHeadTalkAnimation());
        } else {
            anim = resolveCreatureAnimation(_modelType, model->model(), getPauseAnimation());
        }
        break;
    }

    if (_talking) {
        debug(str(boost::format("Lip: %s talking lip=%d body=%s talk=%d move=%d held=%d") % _tag % (_lipAnimation ? 1 : 0) %
                  (anim ? anim->name() : std::string("-")) % (talkAnim ? 1 : 0) % static_cast<int>(_movementType) %
                  (getHeldPoseAnimation().empty() ? 0 : 1)));
    }
    if (talkAnim && anim) {
        // The body clip starts a new overlay set: the clips of the last one
        // (a run the speaker has since stopped, the last line's talk) go.
        AnimationProperties bodyProperties = AnimationProperties::fromFlags(AnimationFlags::loopOverlay | AnimationFlags::newOverlaySet | AnimationFlags::propagate);
        // The gait still matches the ground speed under the talking overlay.
        if (_movementType == MovementType::Run) {
            bodyProperties.speed = gaitPlaybackRate(runSpeed(), anim->length(), _runSpeed);
        } else if (_movementType == MovementType::Walk) {
            bodyProperties.speed = gaitPlaybackRate(walkSpeed(), anim->length(), _walkSpeed);
        }
        model->playAnimation(*anim, nullptr, std::move(bodyProperties));
        auto talkProperties = AnimationProperties::fromFlags(AnimationFlags::loopOverlay | AnimationFlags::propagate);
        talkProperties.speed = _lipAnimation ? 1.0f : _silentTalkSpeed;
        model->playAnimation(*talkAnim, _lipAnimation, std::move(talkProperties));
    } else {
        if (anim) {
            // The corpse pose is a short clip; looping/blending it makes the
            // model jerk and never settle, so play it once and hold the final
            // frame. Living poses keep looping and blending.
            int animFlags = (_dead || playOnce)
                                ? AnimationFlags::propagate
                                : (AnimationFlags::loopBlend | AnimationFlags::propagate);
            AnimationProperties properties = AnimationProperties::fromFlags(animFlags);
            // One loop of the walk/run clip covers walkdist/rundist metres;
            // scale playback to the creature's actual speed so the feet match
            // the ground.
            if (_movementType == MovementType::Run) {
                properties.speed = gaitPlaybackRate(runSpeed(), anim->length(), _runSpeed);
            } else if (_movementType == MovementType::Walk) {
                properties.speed = gaitPlaybackRate(walkSpeed(), anim->length(), _walkSpeed);
            }
            model->playAnimation(*anim, nullptr, properties);
        }

        if (talkAnim) {
            auto talkProperties = AnimationProperties::fromFlags(AnimationFlags::loopBlend | AnimationFlags::propagate);
            talkProperties.speed = _lipAnimation ? 1.0f : _silentTalkSpeed;
            model->playAnimation(*talkAnim, _lipAnimation, std::move(talkProperties));
        }
    }

    _animDirty = false;
}

int Creature::derivePermanentMaxHitPoints() const {
    int bonusCon = 0;
    int bonusHpPerLevel = 0;
    if (const auto *traits = activeSpeciesTraits()) {
        std::array<int, 6> baseScores {};
        for (int i = 0; i < 6; ++i) {
            baseScores[static_cast<size_t>(i)] = _attributes.getAbilityScore(static_cast<Ability>(i));
        }
        bonusCon = speciesAbilityBonusFor(*traits, baseScores, Ability::Constitution);
        bonusHpPerLevel = traits->bonusHpPerLevel;
    }
    int result = _attributes.getPermanentMaxHitPoints(_hitPoints, bonusCon, bonusHpPerLevel);
    if (_exhaustionLevel >= 4 && result > 0) {
        result = std::max(1, result / 2);
    }
    return std::clamp<int>(
        result,
        0,
        std::numeric_limits<int16_t>::max());
}

void Creature::updateDeathFromCurrentHitPoints() {
    if (_minOneHP && _currentHitPoints < 1) {
        _currentHitPoints = 1;
    }
    _dead = _currentHitPoints <= (_game.isTSL() && _isPC ? -10 : 0);
}

void Creature::restoreSerializedVitality() {
    // MaxHitPoints is a retail cache. HitPoints and CurrentHitPoints are both
    // serialized on the base-vitality axis, so reconstruct the runtime value
    // only after permanent attributes, levels and feats have been read.
    if (_hitPoints <= 0 && _maxHitPoints > 0) {
        // Preserve the long-standing tolerance for malformed/mod records that
        // omit HitPoints but provide the cached maximum.
        _hitPoints = _maxHitPoints;
    }

    // CurrentForce, like CurrentHitPoints, is stored on the base axis.
    _maxForcePoints = static_cast<int16_t>(deriveMaxForcePoints());
    _currentForce = static_cast<int16_t>(std::clamp(
        _currentForce + _maxForcePoints - _forcePoints,
        0,
        static_cast<int>(_maxForcePoints)));

    const int serializedCurrent = _currentHitPoints;
    _maxHitPoints = derivePermanentMaxHitPoints();
    if (serializedCurrent > 0) {
        const int damage = static_cast<int>(_hitPoints) - serializedCurrent;
        _currentHitPoints = static_cast<int16_t>(std::clamp(
            static_cast<int>(_maxHitPoints) - damage,
            static_cast<int>(std::numeric_limits<int16_t>::min()),
            static_cast<int>(std::numeric_limits<int16_t>::max())));
    }
    updateDeathFromCurrentHitPoints();
}

int Creature::serializedCurrentHitPoints() const {
    // The temporary pool is not saved; the effect restores it on load.
    const int current = _currentHitPoints - _temporaryHitPoints;
    if (current <= 0) {
        return current;
    }
    const int damage = static_cast<int>(_maxHitPoints) - current;
    return std::clamp(
        static_cast<int>(_hitPoints) - damage,
        static_cast<int>(std::numeric_limits<int16_t>::min()),
        static_cast<int>(std::numeric_limits<int16_t>::max()));
}

void Creature::recalculatePermanentVitality() {
    recalculateForcePoints();
    const int oldMaximum = _maxHitPoints;
    const int oldCurrent = _currentHitPoints;
    _maxHitPoints = derivePermanentMaxHitPoints();
    if (oldCurrent > 0) {
        _currentHitPoints = static_cast<int16_t>(std::clamp(
            oldCurrent + static_cast<int>(_maxHitPoints) - oldMaximum,
            static_cast<int>(std::numeric_limits<int16_t>::min()),
            static_cast<int>(std::numeric_limits<int16_t>::max())));
    }
    updateDeathFromCurrentHitPoints();
}

void Creature::setMaxHitPoints(int baseHitPoints) {
    const int oldMaximum = _maxHitPoints;
    const int oldCurrent = _currentHitPoints;
    _hitPoints = static_cast<int16_t>(std::clamp(
        baseHitPoints,
        0,
        static_cast<int>(std::numeric_limits<int16_t>::max())));
    _maxHitPoints = derivePermanentMaxHitPoints();
    if (oldCurrent > 0) {
        _currentHitPoints = static_cast<int16_t>(std::clamp(
            oldCurrent + static_cast<int>(_maxHitPoints) - oldMaximum,
            static_cast<int>(std::numeric_limits<int16_t>::min()),
            static_cast<int>(std::numeric_limits<int16_t>::max())));
    }
    updateDeathFromCurrentHitPoints();
}

void Creature::setCurrentHitPoints(int hitPoints) {
    _currentHitPoints = static_cast<int16_t>(std::clamp(
        hitPoints,
        static_cast<int>(std::numeric_limits<int16_t>::min()),
        static_cast<int>(std::numeric_limits<int16_t>::max())));
    updateDeathFromCurrentHitPoints();
}

void Creature::initializeGeneratedVitality() {
    _hitPoints = static_cast<int16_t>(std::clamp(
        _attributes.getAggregateHitDie(),
        0,
        static_cast<int>(std::numeric_limits<int16_t>::max())));
    _maxHitPoints = derivePermanentMaxHitPoints();
    _currentHitPoints = _maxHitPoints;
    updateDeathFromCurrentHitPoints();
    _forcePoints = static_cast<int16_t>(std::clamp(
        _attributes.getAggregateForceDie(),
        0,
        static_cast<int>(std::numeric_limits<int16_t>::max())));
    _maxForcePoints = static_cast<int16_t>(deriveMaxForcePoints());
    _currentForce = _maxForcePoints;
}

int Creature::getSkillValue(SkillType skill) const {
    SkillUser user;
    user.ranks = _attributes.getSkillRank(skill);
    user.droid = _race == RacialType::Droid;
    const auto *coop = _game.coop();
    user.partyMember = _game.party().isMember(*this) ||
                       (coop && (coop->isPlayerControlled(_id) || coop->isStandIn(_id)));
    if (auto armor = getEquippedItem(InventorySlots::body)) {
        user.armorCheckPenalty = armor->armorCheckPenalty();
    }
    std::shared_ptr<Skill> info(_services.game.skills.get(skill));
    int value = user.ranks;
    if (info) {
        if ((user.droid && !info->droidCanUse) || (!user.partyMember && !info->npcCanUse)) {
            return -1; // unusable by this creature: effects and proficiency do not make it usable
        }
        user.keyAbilityModifier = getEffectiveAbilityModifier(info->keyAbility);
        value = computeSkillValue(*info, user);
    }
    // One spell's effects do not add up with themselves; different sources do.
    EffectModifierReducer reducer;
    for (const EffectInstance *appliedPtr : flatEffects()) {
        const EffectInstance &applied = *appliedPtr;
        if (!applied.hasLiveRuntimeSource() ||
            applied.integerParameter(0, -1) != static_cast<int>(skill)) {
            continue;
        }
        if (applied.type() == EffectType::SkillIncrease) {
            reducer.addIncrease(getEffectSourceKey(applied), 0, applied.integerParameter(1));
        } else if (applied.type() == EffectType::SkillDecrease) {
            reducer.addDecrease(getEffectSourceKey(applied), 0, applied.integerParameter(1));
        }
    }
    constexpr int kUncapped = std::numeric_limits<int>::max() / 2;
    int modifier = reducer.totalIncrease(kUncapped) - reducer.totalDecrease(kUncapped);
    int bonus = 0;
    if (hasEffectiveFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneCunningIntellect)) &&
        (skill == SkillType::ComputerUse ||
         skill == SkillType::Demolitions ||
         skill == SkillType::Repair ||
         skill == SkillType::Security)) {
        bonus += sw5e::proficiencyBonus(_attributes.getAggregateLevel()) / 2;
    }
    if (hasSkillProficiency(skill)) {
        bonus += sw5e::proficiencyBonus(_attributes.getAggregateLevel());
    }
    if (skill == SkillType::Persuade &&
        _game.alignmentBoonsEnabled() &&
        static_cast<int>(_goodEvil) >= 60) {
        bonus += sw5e::kAlignBenevolence1PersuadeBonus;
    }
    return std::max(0, value + modifier + bonus);
}

void Creature::drainForcePoints(int amount) {
    _currentForce = static_cast<int16_t>(std::max(0, _currentForce - std::max(0, amount)));
}

static int16_t clampForceShort(int value) {
    return static_cast<int16_t>(std::clamp(
        value,
        0,
        static_cast<int>(std::numeric_limits<int16_t>::max())));
}

int Creature::deriveMaxForcePoints() const {
    if (isForceInsensitiveSpecies()) {
        return 0;
    }
    ForcePointSubject subject;
    subject.basePoints = _forcePoints;
    subject.droid = _race == RacialType::Droid;
    subject.playerProgression = _isPC;
    int maxFp = computeMaxForcePoints(_attributes, subject);
    if (_race != RacialType::Droid &&
        (hasActiveLightTier5Boon(sw5e::LightTier5Boon::Lightbringer) ||
         hasActiveDarkTier5Boon(sw5e::DarkTier5Boon::Deathbringer))) {
        maxFp += sw5e::kAlignTier5BonusForcePoints;
    }
    // Temporary force points are a separate pool, not part of the maximum.
    return std::min(maxFp, static_cast<int>(std::numeric_limits<int16_t>::max()));
}

void Creature::addBaseForcePoints(int amount) {
    _forcePoints = clampForceShort(_forcePoints + amount);
    recalculateForcePoints();
}

void Creature::recalculateForcePoints() {
    const int oldMaximum = _maxForcePoints;
    const int newMaximum = deriveMaxForcePoints();
    _maxForcePoints = static_cast<int16_t>(newMaximum);
    _currentForce = static_cast<int16_t>(std::clamp(
        _currentForce + newMaximum - oldMaximum,
        0,
        static_cast<int>(clampForceShort(newMaximum + _temporaryForce))));
}

void Creature::setCurrentForcePoints(int value) {
    _currentForce = static_cast<int16_t>(std::clamp(
        value, 0, static_cast<int>(clampForceShort(_maxForcePoints + _temporaryForce))));
}

void Creature::addTemporaryForcePoints(int amount) {
    if (amount <= 0) {
        return;
    }
    _temporaryForce += amount;
    _currentForce = clampForceShort(_currentForce + amount);
}

void Creature::removeTemporaryForcePoints(int amount) {
    amount = std::min(std::max(0, amount), _temporaryForce);
    _temporaryForce -= amount;
    _currentForce = clampForceShort(_currentForce - amount);
}

void Creature::addTemporaryHitPoints(int amount) {
    if (amount <= 0 || _dead) {
        return;
    }
    _temporaryHitPoints += amount;
    _currentHitPoints = static_cast<int16_t>(std::min(
        _currentHitPoints + amount,
        static_cast<int>(std::numeric_limits<int16_t>::max())));
}

void Creature::removeTemporaryHitPoints(int amount) {
    amount = std::min(std::max(0, amount), _temporaryHitPoints);
    _temporaryHitPoints -= amount;
    if (_dead || amount == 0) {
        return;
    }
    int remaining = _currentHitPoints - amount;
    if (remaining >= 1 || _minOneHP || _immortal) {
        _currentHitPoints = static_cast<int16_t>(std::max(1, remaining));
        return;
    }
    // Damage taken while the pool held the creature up is real: losing the
    // pool kills it.
    damage(std::numeric_limits<int>::max(), nullptr);
}

int Creature::serializedCurrentForce() const {
    // The temporary pool is not saved; the effect restores it on load.
    return std::clamp(
        _currentForce - _temporaryForce - (_maxForcePoints - _forcePoints),
        static_cast<int>(std::numeric_limits<int16_t>::min()),
        static_cast<int>(std::numeric_limits<int16_t>::max()));
}

void Creature::setIsPC(bool isPC) {
    _isPC = isPC;
    recalculateForcePoints();
}

int Creature::forcePowerCost(const Spell &spell) const {
    const int spellId = static_cast<int>(spell.type);
    const float baseRange = tactical_abilities::isCustomAbility(spellId)
                                ? tactical_abilities::customAbilityCastRange(spellId, spell.range)
                                : spell.range;
    const uint8_t mask = empower::filterQualifyingMask(
        _armedEmpowerMask, spell, baseRange, /*alreadyInstant=*/false, /*targetingSelf=*/false);
    return forcePowerCostForMask(spell, mask);
}

int Creature::forcePowerCostForMask(const Spell &spell, uint8_t appliedMask) const {
    ForcePowerPayer payer;
    payer.playerCharacter = _isPC;
    payer.goodEvil = _goodEvil;
    payer.charismaModifier = _attributes.getAbilityModifier(Ability::Charisma);
    payer.waiveOppositeSurcharge = prestige::waivesOppositeAlignmentSurcharge(
        _services.resource.k2Merge != nullptr, _goodEvil);
    payer.formMultiplier = forms::forcePointCostMultiplier(_activeForm);
    payer.empowerSurcharge = empower::computeSurchargeForMask(spell, appliedMask);
    payer.zeroBaseCost = hasActiveDarkTier5Boon(sw5e::DarkTier5Boon::PowerMastery) &&
                         _alignMasterySpell != 0 &&
                         static_cast<uint16_t>(spell.type) == _alignMasterySpell;
    std::shared_ptr<TwoDA> forceAdjust;
    if (spell.forcePoints > 0 && _isPC && (spell.goodEvil == 'G' || spell.goodEvil == 'E')) {
        forceAdjust = _services.resource.twoDas.get("forceadjust");
    }
    int cost = computeForcePowerCost(spell, payer, forceAdjust.get());
    // Force Body (K2): the force point part of the cost; the same part is
    // paid in hit points (forceBodyHitPointCost).
    return forceBodyShare(cost);
}

int Creature::forceBodyShare(int cost) const {
    static constexpr int kForceBodyPercent[] {50, 40, 30};
    int level = getForceBodyLevel();
    return level < 0 ? cost : cost * kForceBodyPercent[level] / 100;
}

bool Creature::canAffordForcePower(const Spell &spell) const {
    return forcePowerCost(spell) <= _currentForce;
}

bool Creature::canAffordForcePowerForMask(const Spell &spell, uint8_t appliedMask) const {
    return forcePowerCostForMask(spell, appliedMask) <= _currentForce;
}

void Creature::spendForcePoints(const Spell &spell) {
    const int spellId = static_cast<int>(spell.type);
    const float baseRange = tactical_abilities::isCustomAbility(spellId)
                                ? tactical_abilities::customAbilityCastRange(spellId, spell.range)
                                : spell.range;
    const uint8_t mask = empower::filterQualifyingMask(
        _armedEmpowerMask, spell, baseRange, /*alreadyInstant=*/false, /*targetingSelf=*/false);
    spendForcePointsForMask(spell, mask);
}

void Creature::spendForcePointsForMask(const Spell &spell, uint8_t appliedMask) {
    int cost = forcePowerCostForMask(spell, appliedMask);
    drainForcePoints(cost);
    // Force Body pays the same share in hit points; Body Fuel costs hit
    // points equal to the force points paid. Neither kills: the creature
    // keeps at least 1 hit point.
    int hitPointCost = getForceBodyLevel() >= 0 ? cost : 0;
    if (hasBodyFuel()) {
        hitPointCost += cost;
    }
    if (hitPointCost > 0 && !_dead) {
        _currentHitPoints = static_cast<int16_t>(std::max(1, _currentHitPoints - hitPointCost));
    }
}

void Creature::recordSpellForcePointCost(const Spell &spell) {
    _recordedSpellCost = std::make_pair(spell.type, forcePowerCost(spell));
}

void Creature::recordSpellForcePointCostForMask(const Spell &spell, uint8_t appliedMask) {
    _recordedSpellCost = std::make_pair(spell.type, forcePowerCostForMask(spell, appliedMask));
}

std::optional<int> Creature::recordedSpellForcePointCost(SpellType spell) const {
    if (!_recordedSpellCost || _recordedSpellCost->first != spell) {
        return std::nullopt;
    }
    return _recordedSpellCost->second;
}

bool Creature::addMultiClass(ClassType classType) {
    std::shared_ptr<CreatureClass> clazz;
    try {
        clazz = _services.game.classes.get(classType);
    } catch (const std::exception &) {
        // A row classes.2da does not define.
        return false;
    }
    if (!clazz || !_attributes.addMultiClass(clazz.get())) {
        return false;
    }
    // The class arrives at level 0: nothing is gained until the level-up,
    // which always takes the latest class slot.
    recalculateForcePoints();
    int threshold = getNeededXP();
    if (_xp < threshold) {
        setXP(threshold);
    }
    return true;
}

void Creature::setGoodEvilQuiet(int value) {
    int prevDark = darkSideStage();
    int prevLight = lightSideStage();
    _alignmentVisualsEnabled = true;
    _goodEvil = static_cast<uint8_t>(std::clamp(value, 0, 100));
    if (_sceneNode && (darkSideStage() != prevDark || lightSideStage() != prevLight)) {
        refreshSpeciesAndDarkSideVisuals();
    }
}

void Creature::adjustGoodEvil(int delta) {
    int prevDark = darkSideStage();
    int prevLight = lightSideStage();
    _alignmentVisualsEnabled = true;
    _goodEvil = static_cast<uint8_t>(std::clamp(static_cast<int>(_goodEvil) + delta, 0, 100));
    if (_sceneNode && (darkSideStage() != prevDark || lightSideStage() != prevLight)) {
        refreshSpeciesAndDarkSideVisuals();
    }
    if (_game.alignmentBoonsEnabled()) {
        ensureTier5AlignmentBoonRolled();
        syncAlignmentBoonAbilities();
        recalculateForcePoints();
    }
}

void Creature::setGoodEvil(int value) {
    int prevDark = darkSideStage();
    int prevLight = lightSideStage();
    _alignmentVisualsEnabled = true;
    _goodEvil = static_cast<uint8_t>(std::clamp(value, 0, 100));
    if (_sceneNode && (darkSideStage() != prevDark || lightSideStage() != prevLight)) {
        refreshSpeciesAndDarkSideVisuals();
    }
    if (_game.alignmentBoonsEnabled()) {
        ensureTier5AlignmentBoonRolled();
        syncAlignmentBoonAbilities();
        recalculateForcePoints();
    }
}

int Creature::darkSideStage() const {
    return _alignmentVisualsEnabled ? darkSideStageFromGoodEvil(_goodEvil) : 0;
}

int Creature::lightSideStage() const {
    return _alignmentVisualsEnabled ? lightSideStageFromGoodEvil(_goodEvil) : 0;
}

void Creature::setAlignmentTier5Boons(
    sw5e::LightTier5Boon lightBoon,
    sw5e::DarkTier5Boon darkBoon,
    uint16_t masterySpell) {
    _lightTier5Boon = lightBoon;
    _darkTier5Boon = darkBoon;
    _alignMasterySpell = (darkBoon == sw5e::DarkTier5Boon::PowerMastery) ? masterySpell : 0;
    syncAlignmentBoonAbilities();
    recalculateForcePoints();
}

bool Creature::hasActiveLightTier5Boon(sw5e::LightTier5Boon boon) const {
    return _game.alignmentBoonsEnabled() &&
           static_cast<int>(_goodEvil) >= 100 &&
           boon != sw5e::LightTier5Boon::None &&
           _lightTier5Boon == boon;
}

bool Creature::hasActiveDarkTier5Boon(sw5e::DarkTier5Boon boon) const {
    return _game.alignmentBoonsEnabled() &&
           static_cast<int>(_goodEvil) <= 0 &&
           boon != sw5e::DarkTier5Boon::None &&
           _darkTier5Boon == boon;
}

bool Creature::ensureTier5AlignmentBoonRolled() {
    if (!_game.alignmentBoonsEnabled()) {
        return false;
    }
    bool changed = false;
    if (static_cast<int>(_goodEvil) >= 100 && _lightTier5Boon == sw5e::LightTier5Boon::None) {
        _lightTier5Boon = static_cast<sw5e::LightTier5Boon>(randomInt(1, 3));
        changed = true;
    }
    if (static_cast<int>(_goodEvil) <= 0 && _darkTier5Boon == sw5e::DarkTier5Boon::None) {
        _darkTier5Boon = static_cast<sw5e::DarkTier5Boon>(randomInt(1, 5));
        changed = true;
    }
    if (static_cast<int>(_goodEvil) <= 0 &&
        _darkTier5Boon == sw5e::DarkTier5Boon::PowerMastery &&
        _alignMasterySpell == 0) {
        std::vector<uint16_t> candidates;
        for (SpellType st : _attributes.spells()) {
            const int sid = static_cast<int>(st);
            if (sid <= 0 || sid > 65535 || tactical_abilities::isAlignmentBoonAbility(sid)) {
                continue;
            }
            if (auto sp = _services.game.spells.get(st);
                sp && sp->userType == 1 && sp->goodEvil == 'E' &&
                sp->prerequisites.empty() && sp->forcePoints > 0) {
                candidates.push_back(static_cast<uint16_t>(sid));
            }
        }
        if (!candidates.empty()) {
            const int pick = randomInt(0, static_cast<int>(candidates.size()) - 1);
            _alignMasterySpell = candidates[static_cast<size_t>(pick)];
            changed = true;
        }
    }
    return changed;
}

void Creature::syncAlignmentBoonAbilities() {
    if (!_game.alignmentBoonsEnabled()) {
        removeChargePool(sw5e::kAlignProtectionPoolId);
        removeChargePool(sw5e::kAlignInvincibilityPoolId);
        removeChargePool(sw5e::kAlignLayOnHandsPoolId);
        removeChargePool(sw5e::kAlignRecoveryPoolId);
        _attributes.removeSpell(static_cast<SpellType>(tactical_abilities::kAlignLayOnHands));
        _attributes.removeSpell(static_cast<SpellType>(tactical_abilities::kAlignRecovery));
        return;
    }
    if (static_cast<int>(_goodEvil) <= 0 &&
        _darkTier5Boon == sw5e::DarkTier5Boon::PowerMastery &&
        _alignMasterySpell == 0) {
        ensureTier5AlignmentBoonRolled();
    }
    auto ensureBinaryPool = [&](const char *poolId, bool owned, sw5e::RestKind refill) {
        if (!owned) {
            return;
        }
        if (!chargePool(poolId)) {
            setChargePool(poolId, 1, refill, 1);
        }
    };
    ensureBinaryPool(
        sw5e::kAlignProtectionPoolId,
        _lightTier5Boon == sw5e::LightTier5Boon::Protection,
        sw5e::RestKind::Short);
    ensureBinaryPool(
        sw5e::kAlignInvincibilityPoolId,
        _darkTier5Boon == sw5e::DarkTier5Boon::Invincibility,
        sw5e::RestKind::Short);
    ensureBinaryPool(
        sw5e::kAlignLayOnHandsPoolId,
        _lightTier5Boon == sw5e::LightTier5Boon::LayOnHands,
        sw5e::RestKind::Long);
    ensureBinaryPool(
        sw5e::kAlignRecoveryPoolId,
        _darkTier5Boon == sw5e::DarkTier5Boon::Recovery,
        sw5e::RestKind::Long);

    if (hasActiveLightTier5Boon(sw5e::LightTier5Boon::LayOnHands)) {
        _attributes.addSpell(static_cast<SpellType>(tactical_abilities::kAlignLayOnHands));
    } else {
        _attributes.removeSpell(static_cast<SpellType>(tactical_abilities::kAlignLayOnHands));
    }
    if (hasActiveDarkTier5Boon(sw5e::DarkTier5Boon::Recovery)) {
        _attributes.addSpell(static_cast<SpellType>(tactical_abilities::kAlignRecovery));
    } else {
        _attributes.removeSpell(static_cast<SpellType>(tactical_abilities::kAlignRecovery));
    }
}

const SpeciesTraitsSpec *Creature::activeSpeciesTraits() const {
    if (!_game.speciesTraitsEnabled() || _speciesLook.empty()) {
        return nullptr;
    }
    return speciesTraits(_speciesLook.speciesId);
}

bool Creature::isForceInsensitiveSpecies() const {
    if (!_speciesLook.empty()) {
        if (const auto *spec = findPlayableSpecies(_speciesLook.speciesId); spec && spec->nonForceOnly) {
            return true;
        }
    }
    const auto *traits = activeSpeciesTraits();
    return traits && traits->forceInsensitive;
}

bool Creature::isTechImpairedSpecies() const {
    const auto *traits = activeSpeciesTraits();
    return traits && traits->techImpaired;
}

void Creature::setSpeciesHumanSkillMask(uint8_t skillMask) {
    if (sw5e::countSkillMaskBits(skillMask) == 1) {
        _speciesHumanSkillMask = skillMask;
    } else {
        _speciesHumanSkillMask = 0;
    }
}

void Creature::consumeLeonineAgility() {
    _leonineReady = false;
    _leonineStillSeconds = 0.0f;
    _leoninePosInit = true;
    _leonineLastPos = _position;
}

bool Creature::surpriseAttackAvailable() const {
    const auto *traits = activeSpeciesTraits();
    return traits && traits->hasSurpriseAttack && !_surpriseAttackUsedThisCombat;
}

bool Creature::consumeSurpriseAttack() const {
    if (!surpriseAttackAvailable()) {
        return false;
    }
    _surpriseAttackUsedThisCombat = true;
    return true;
}

void Creature::syncSpeciesPools() {
    const auto *traits = activeSpeciesTraits();
    auto ensurePool = [&](const char *poolId, bool owned, int maxUses, sw5e::RestKind refill, int refillAmount) {
        if (!owned || maxUses <= 0) {
            removeChargePool(poolId);
            return;
        }
        const auto *existing = chargePool(poolId);
        const bool hadPool = existing != nullptr;
        const int oldMax = existing ? existing->max : 0;
        const int oldCurrent = existing ? existing->current : maxUses;
        setChargePool(poolId, maxUses, refill, refillAmount);
        if (hadPool && maxUses > oldMax) {
            for (auto &pool : _chargePools) {
                if (pool.id == poolId) {
                    pool.current = std::min(maxUses, oldCurrent + (maxUses - oldMax));
                    break;
                }
            }
        }
    };
    const int level = std::max(1, _attributes.getAggregateLevel());
    const int hitDiceMax = std::clamp(level, 1, sw5e::kSpeciesMaxHitDice);
    const int hitDiceRefill = std::max(1, hitDiceMax / 2);
    const int inkMax = std::max(1, sw5e::proficiencyBonus(level));

    ensurePool(sw5e::kSpeciesSecondHeartPoolId, traits && traits->hasSecondHeart, 1, sw5e::RestKind::Long, 1);
    ensurePool(sw5e::kSpeciesHitDicePoolId, traits && traits->hasRegenerative, hitDiceMax, sw5e::RestKind::Long, hitDiceRefill);
    ensurePool(sw5e::kSpeciesSavingFacePoolId, traits && traits->hasSavingFace, 1, sw5e::RestKind::Short, 1);
    ensurePool(sw5e::kSpeciesDefiantPoolId, traits && traits->hasDefiant, 1, sw5e::RestKind::Short, 1);
    ensurePool(sw5e::kSpeciesInkCloudPoolId, traits && traits->hasInkCloud, inkMax, sw5e::RestKind::Long, inkMax);
    ensurePool(sw5e::kSpeciesFearsomeRoarPoolId, traits && traits->hasFearsomeRoar, 1, sw5e::RestKind::Long, 1);
    ensurePool(sw5e::kSpeciesVenomousClawsPoolId, traits && traits->hasVenomousClaws, 1, sw5e::RestKind::Short, 1);
}

void Creature::syncSpeciesTraitsState() {
    const auto *traits = activeSpeciesTraits();
    const std::vector<int> due = traits
                                     ? tactical_abilities::speciesAbilitiesDue(traits->speciesId)
                                     : std::vector<int> {};

    std::vector<SpellType> toRemove;
    for (SpellType spell : _attributes.spells()) {
        const int sid = static_cast<int>(spell);
        if (!tactical_abilities::isSpeciesAbility(sid)) {
            continue;
        }
        if (std::find(due.begin(), due.end(), sid) == due.end()) {
            toRemove.push_back(spell);
        }
    }
    for (SpellType spell : toRemove) {
        _attributes.removeSpell(spell);
    }
    for (int sid : due) {
        _attributes.addSpell(static_cast<SpellType>(sid));
    }

    if (!traits) {
        _speciesSkillMask = 0;
        _leonineGranted = false;
        _leonineReady = false;
        _leonineStillSeconds = 0.0f;
    } else {
        if (traits->humanFlexibleSkill) {
            if (sw5e::countSkillMaskBits(_speciesHumanSkillMask) == 1) {
                _speciesSkillMask = _speciesHumanSkillMask;
            } else {
                _speciesHumanSkillMask = traits->skillMask;
                _speciesSkillMask = traits->skillMask;
            }
        } else {
            _speciesSkillMask = traits->skillMask;
        }

        if (traits->hasLeonineAgility) {
            if (!_leonineGranted) {
                _leonineGranted = true;
                _leonineReady = true;
                _leonineStillSeconds = 0.0f;
                _leoninePosInit = true;
                _leonineLastPos = _position;
            }
        } else {
            _leonineGranted = false;
            _leonineReady = false;
            _leonineStillSeconds = 0.0f;
        }
    }

    syncSpeciesPools();
    if (!_game.coop() || !_game.coop()->isClient()) {
        recalculatePermanentVitality();
    }
    recalculateForcePoints();
}

void Creature::setSpeciesLook(const SpeciesLook &look) {
    const SpeciesSpec *spec = !look.empty() ? findPlayableSpecies(look.speciesId) : nullptr;
    if (!look.empty() && !spec) {
        return;
    }
    const std::string prevId = _speciesLook.speciesId;
    _speciesLook = look;
    _alignmentVisualsEnabled = true;
    if (prevId != _speciesLook.speciesId) {
        _leonineGranted = false;
    }
    try {
        loadAppearanceProperties();
        if (_sceneNode) {
            updateModel();
        }
        refreshSpeciesAndDarkSideVisuals();
    } catch (const std::exception &) {
    }
    syncSpeciesTraitsState();
}

void Creature::clearSpeciesLook() {
    if (_speciesLook.empty()) {
        return;
    }
    _speciesLook = SpeciesLook {};
    _leonineGranted = false;
    try {
        loadAppearanceProperties();
        if (_sceneNode) {
            updateModel();
        }
        refreshSpeciesAndDarkSideVisuals();
    } catch (const std::exception &) {
    }
    syncSpeciesTraitsState();
}

void Creature::setOrigin(const std::string &originId, uint8_t skillMask) {
    std::string norm = originId;
    std::transform(norm.begin(), norm.end(), norm.begin(), [](unsigned char c) {
        return static_cast<char>(std::tolower(c));
    });
    const int bits = sw5e::countSkillMaskBits(skillMask);
    if (norm.empty() || !sw5e::isKnownOriginBackground(norm) || bits <= 0 || bits > sw5e::kMaxOriginSkills) {
        clearOrigin();
        return;
    }
    _originId = std::move(norm);
    _originSkillMask = skillMask;
}

void Creature::clearOrigin() {
    _originId.clear();
    _originSkillMask = 0;
}

bool Creature::hasSkillProficiency(SkillType skill) const {
    const int idx = static_cast<int>(skill);
    if (idx < 0 || idx >= 8) {
        return false;
    }
    return (effectiveSkillProficiencyMask() & static_cast<uint8_t>(1u << idx)) != 0;
}

void Creature::refreshSpeciesAndDarkSideVisuals() {
    int dsStage = darkSideStage();
    int lsStage = (dsStage > 0) ? 0 : lightSideStage();
    const SpeciesSpec *speciesSpec = !_speciesLook.empty() ? findPlayableSpecies(_speciesLook.speciesId) : nullptr;
    int effectiveApp = _appearance;
    if (speciesSpec &&
        (speciesSpec->tier == SpeciesTier::Tier1FullArmor || speciesSpec->tier == SpeciesTier::Tier3CreatureModel)) {
        int app = resolveSpeciesFemaleBody(_gender, *speciesSpec, _speciesLook)
                      ? speciesSpec->k1k2FemaleBodyApp
                      : speciesSpec->k1k2MaleBodyApp;
        if (auto apps = _services.resource.twoDas.get("appearance"); apps && app >= 0 && app < apps->getRowCount()) {
            effectiveApp = app;
        }
    }
    _portrait = resolveAndSynthesizeSpeciesPortrait(
        _game, _services, _sceneName, _portraitId, _gender,
        effectiveApp, speciesSpec, _speciesLook, dsStage, lsStage);
    if (_sceneNode) {
        applySpeciesAndDarkSideTextures();
    }
}

static int damageTypeIndex(int damageTypeBit) {
    for (int i = 0; i < 15; ++i) {
        if ((1 << i) == damageTypeBit) {
            return i;
        }
    }
    return -1;
}

int Creature::lastDamageOfType(int damageTypeBit) const {
    int index = damageTypeIndex(damageTypeBit);
    return index >= 0 ? _lastDamageByType[static_cast<size_t>(index)] : 0;
}

void Creature::recordTypedDamage(int amount, int damageFlags, const std::shared_ptr<Object> &damager) {
    uint64_t tick = _game.tickCount();
    uint32_t damagerId = damager ? damager->id() : script::kObjectInvalid;
    if (!_lastDamageEventOpen || tick != _lastDamageEventTick || damagerId != _lastDamageEventDamager) {
        _lastDamageByType.fill(0);
        _lastDamageEventOpen = true;
        _lastDamageEventTick = tick;
        _lastDamageEventDamager = damagerId;
    }
    int index = damageTypeIndex(damageFlags);
    if (index >= 0 && amount > 0) {
        _lastDamageByType[static_cast<size_t>(index)] += amount;
    }
}

uint32_t Creature::lastKiller() const {
    auto killer = _lastKiller.resolve();
    return killer ? killer->id() : script::kObjectInvalid;
}

void Creature::damage(
    int amount,
    const std::shared_ptr<Object> &damager) {
    if (_dead) {
        return;
    }

    struct BondShareGuard {
        Creature &self;
        Creature &partner;
        BondShareGuard(Creature &s, Creature &p) : self(s), partner(p) {
            self.setForceBondSharingActive(true);
            partner.setForceBondSharingActive(true);
        }
        ~BondShareGuard() {
            self.setForceBondSharingActive(false);
            partner.setForceBondSharingActive(false);
        }
    };

    if (amount < 0) {
        if (isHealBlocked()) {
            _game.floatingText().addMessage(*this, "HEAL BLOCKED");
            return;
        }
        const int requestedHeal = -amount;
        if (requestedHeal >= 2 && !_forceBondSharingActive) {
            if (auto partner = activeForceBondPartner(10);
                partner &&
                !partner->isForceBondSharingActive() &&
                !partner->isHealBlocked() &&
                partner->currentHitPoints() < partner->maxHitPoints()) {
                const int64_t partnerShareNum =
                    static_cast<int64_t>(partner->currentHitPoints()) * std::max(1, maxHitPoints());
                const int64_t selfShareNum =
                    static_cast<int64_t>(_currentHitPoints) * std::max(1, partner->maxHitPoints());
                const auto *selfPool = chargePool(sw5e::kForceBondSharePoolId);
                const auto *partnerPool = partner->chargePool(sw5e::kForceBondSharePoolId);
                if (partnerShareNum < selfShareNum &&
                    selfPool && selfPool->current >= 1 &&
                    partnerPool && partnerPool->current >= 1 &&
                    tryConsumeReaction(nullptr, false) &&
                    spendCharge(sw5e::kForceBondSharePoolId, 1) &&
                    partner->spendCharge(sw5e::kForceBondSharePoolId, 1)) {
                    const int partnerHeal = requestedHeal / 2;
                    const int selfHeal = requestedHeal - partnerHeal;
                    int previousHitPoints = _currentHitPoints;
                    _currentHitPoints = static_cast<int16_t>(std::max(
                        static_cast<int>(_currentHitPoints),
                        std::min(maxHitPoints() + _temporaryHitPoints, _currentHitPoints + selfHeal)));
                    _game.floatingText().addHeal(*this, _currentHitPoints - previousHitPoints);
                    {
                        BondShareGuard guard(*this, *partner);
                        partner->damage(-partnerHeal, nullptr);
                    }
                    _game.floatingText().addMessage(*this, "BOND HEAL SHARE!");
                    _game.floatingText().addMessage(*partner, "BOND HEAL SHARE!");
                    if (auto *coop = _game.coop(); coop && coop->isHost()) {
                        coop->hostSendCombatLog(
                            this,
                            partner.get(),
                            "Combat: " + _name + " shares " + std::to_string(partnerHeal) +
                                " healing with " + partner->name() + " via Force-Bond!");
                    }
                    return;
                }
            }
        }
        // Heal instead of damage.
        int previousHitPoints = _currentHitPoints;
        // Healing restores real hit points only: up to the maximum plus the
        // temporary pool, and never lowers the current value.
        _currentHitPoints = static_cast<int16_t>(std::max(
            static_cast<int>(_currentHitPoints),
            std::min(maxHitPoints() + _temporaryHitPoints, _currentHitPoints - amount)));
        _game.floatingText().addHeal(*this, _currentHitPoints - previousHitPoints);
        return;
    }

    bool deathEffect = amount == std::numeric_limits<int>::max();
    if (!deathEffect && amount > 0 && _reviveGraceTimer > 0.0f) {
        _game.floatingText().addMessage(*this, "REVIVE GRACE");
        return;
    }
    if (!deathEffect && amount >= 2 && !_forceBondSharingActive && _currentHitPoints > 0) {
        const int targetMax = std::max(1, maxHitPoints());
        if (static_cast<int64_t>(amount) * 4 >= static_cast<int64_t>(targetMax)) {
            if (auto partner = activeForceBondPartner(10); partner && !partner->isForceBondSharingActive()) {
                const int64_t partnerShareNum =
                    static_cast<int64_t>(partner->currentHitPoints()) * targetMax;
                const int64_t selfShareNum =
                    static_cast<int64_t>(_currentHitPoints) * std::max(1, partner->maxHitPoints());
                const auto *selfPool = chargePool(sw5e::kForceBondSharePoolId);
                const auto *partnerPool = partner->chargePool(sw5e::kForceBondSharePoolId);
                if (partnerShareNum > selfShareNum &&
                    selfPool && selfPool->current >= 1 &&
                    partnerPool && partnerPool->current >= 1 &&
                    partner->tryConsumeReaction(damager.get(), false) &&
                    spendCharge(sw5e::kForceBondSharePoolId, 1) &&
                    partner->spendCharge(sw5e::kForceBondSharePoolId, 1)) {
                    const int partnerShare = amount / 2;
                    amount -= partnerShare;
                    {
                        BondShareGuard guard(*this, *partner);
                        partner->damage(partnerShare, damager);
                    }
                    _game.floatingText().addMessage(*this, "BOND SHARE!");
                    _game.floatingText().addMessage(*partner, "BOND SHARE!");
                    if (auto *coop = _game.coop(); coop && coop->isHost()) {
                        coop->hostSendCombatLog(
                            partner.get(),
                            this,
                            "Combat: " + partner->name() + " shares " + std::to_string(partnerShare) +
                                " damage with " + _name + " via Force-Bond!");
                    }
                }
            }
        }
    }
    int previousHitPoints = _currentHitPoints;
    setLastDamager(damager);
    uint32_t damagerId = getLastDamager();
    _lastDamageTotal = deathEffect ? previousHitPoints : amount;
    int recordedDamage = 0;
    if (deathEffect) {
        _currentHitPoints = 0; // special case for Death effect
        recordedDamage = std::max(0, previousHitPoints);
    } else {
        int adjustedAmount = applyDamageToHitPoints(amount, _currentHitPoints);
        recordedDamage = std::max(0, adjustedAmount);
        if (amount > 0) {
            _game.floatingText().addDamage(
                *this, amount, adjustedAmount, damagerId);
        }
    }
    if (recordedDamage > 0) {
        _combatStats.damageTaken += recordedDamage;
        if (auto *attacker = damager ? dyn_cast<Creature>(damager.get()) : nullptr; attacker && attacker != this) {
            attacker->mutableCombatStats().damageDealt += recordedDamage;
        }
    }

    // Taking damage excites the party: battle music (excitedduration.2da
    // row 1). Area::exciteCombat keeps only party members near an enemy.
    if (auto module = _game.module(); module && module->area()) {
        auto &area = *module->area();
        area.exciteCombat(*this, 1);
        if (auto attacker = damager ? dyn_cast<Creature>(damager) : nullptr) {
            area.exciteCombat(*attacker, 1);
        }
    }

    runDamagedScript();

    if (_immortal || _currentHitPoints > 0) {
        if (amount > 0 && !deathEffect && !_dead && !_replicaDowned &&
            _currentHitPoints > 0 && _currentHitPoints < maxHitPoints()) {
            if (const auto *traits = activeSpeciesTraits();
                traits && traits->hasRegenerative &&
                chargePool(sw5e::kSpeciesHitDicePoolId) &&
                tryConsumeReaction(damager.get(), false) &&
                spendCharge(sw5e::kSpeciesHitDicePoolId, 1)) {
                auto clazz = _services.game.classes.get(_attributes.getEffectiveClass());
                const int hitDie = (clazz && clazz->hitdie() > 0) ? clazz->hitdie() : 8;
                const int healAmt = std::max(1, randomInt(1, hitDie) + getEffectiveAbilityModifier(Ability::Constitution));
                const int newHp = std::min<int>(maxHitPoints(), _currentHitPoints + healAmt);
                const int gained = std::max(0, newHp - _currentHitPoints);
                _currentHitPoints = static_cast<int16_t>(newHp);
                if (gained > 0) {
                    _game.floatingText().addMessage(*this, "REGENERATIVE +" + std::to_string(gained));
                    if (auto *coop = _game.coop(); coop && coop->isHost()) {
                        coop->hostSendCombatLog(
                            this,
                            nullptr,
                            "Combat: " + _name + " heals " + std::to_string(gained) + " HP via Regenerative (Hit Die)");
                    }
                }
            }
        }
        if (amount > 0 && !deathEffect && damager && dyn_cast<Creature>(damager) && _currentHitPoints > 0) {
            bark(cosmeticRandomInt(0, 1) == 0 ? SoundSetEntry::PainGrunt1 : SoundSetEntry::PainGrunt2, 20);
        }
        if (amount > 0 && !_dead) {
            if (isDebilitated()) {
                endConcentration("incapacitated");
            } else {
                checkConcentrationOnDamage(amount);
            }
        }
        return;
    }

    if (!deathEffect && _darkRegenTimer > 0.0f && !_darkRegenCheatUsed && !_cheatDeathUsedThisLongRest) {
        if (amount > 0) {
            if (isDebilitated()) {
                endConcentration("incapacitated");
            } else {
                checkConcentrationOnDamage(amount);
            }
        }
        _darkRegenCheatUsed = true;
        _cheatDeathUsedThisLongRest = true;
        _darkRegenTimer = 0.0f;
        int reviveHp = std::max(1, static_cast<int>(maxHitPoints()) * 25 / 100);
        _currentHitPoints = static_cast<int16_t>(std::min(reviveHp, static_cast<int>(std::numeric_limits<int16_t>::max())));
        if (!graphics::isNoGpuMode() && _sceneNode != nullptr && !_sceneName.empty()) {
            _services.scene.graphs.get(_sceneName).addTransientPointLight(
                _position + glm::vec3(0.0f, 0.0f, 1.0f), glm::vec3(0.95f, 0.12f, 0.15f), 4.0f, 1.8f, 0.45f);
        }
        _game.floatingText().addMessage(*this, "UNDYING RAGE!");
        if (auto *coop = _game.coop(); coop && coop->isHost()) {
            coop->hostSendCombatLog(this, nullptr, "Combat: " + _name + " cheats death via Dark Regenerate!");
        }
        return;
    }

    if (!deathEffect && !_cheatDeathUsedThisLongRest) {
        if (const auto *traits = activeSpeciesTraits();
            traits && traits->hasSecondHeart &&
            spendCharge(sw5e::kSpeciesSecondHeartPoolId, 1)) {
            if (amount > 0) {
                if (isDebilitated()) {
                    endConcentration("incapacitated");
                } else {
                    checkConcentrationOnDamage(amount);
                }
            }
            _darkRegenCheatUsed = true;
            _cheatDeathUsedThisLongRest = true;
            _currentHitPoints = 1;
            _game.floatingText().addMessage(*this, "SECOND HEART!");
            if (auto *coop = _game.coop(); coop && coop->isHost()) {
                coop->hostSendCombatLog(this, nullptr, "Combat: " + _name + " cheats death via Second Heart (1 HP)!");
            }
            return;
        }
        if (auto partner = activeForceBondPartner(8);
            partner &&
            !partner->cheatDeathUsedThisLongRest() &&
            partner->tryConsumeReaction(damager.get(), false)) {
            if (amount > 0) {
                if (isDebilitated()) {
                    endConcentration("incapacitated");
                } else {
                    checkConcentrationOnDamage(amount);
                }
            }
            _darkRegenCheatUsed = true;
            _cheatDeathUsedThisLongRest = true;
            partner->markCheatDeathUsedThisLongRest();
            _currentHitPoints = 1;
            _game.floatingText().addMessage(*this, "FORCE-BOND!");
            _game.floatingText().addMessage(*partner, "BOND SAVED!");
            if (auto *coop = _game.coop(); coop && coop->isHost()) {
                coop->hostSendCombatLog(
                    partner.get(),
                    this,
                    "Combat: " + partner->name() + " anchors " + _name + " at 1 HP via Force-Bond!");
            }
            return;
        }
    }

    _dead = true;
    // Blades retract on death, as in retail, whatever held them lit: combat
    // stays active until the round ends, and a script override no longer
    // applies to a corpse.
    _lightsaberIdlePowerDownPending = false;
    _lightsaberPowerOverride.reset();
    setLightsabersPowered(false, true);
    clearFormAuraVisual();
    clearGuardianAuraVisual();
    tactical_abilities::clearProjectedGuardianAuras(_game, *this);
    endConcentration("death");
    clearForceBlades();
    // Death takes every effect but the equipped, innate and removefxondeath ones.
    removeEffectsOnDeath(_services.resource.twoDas, *this);
    // GetLastKiller: recorded with the death, kept after the death script.
    _lastKiller = damager;
    if (!_practiceActor) {
        if (auto *killer = damager ? dyn_cast<Creature>(damager.get()) : nullptr) {
            killer->addFuryKill();
        }
        tactical_abilities::onCreatureDroppedToZeroHp(_game, *this);
    }
    awardKillExperience();
    {
        const std::string &remains = _services.resource.strings.getText(kStrRefRemains);
        if (!_name.empty() && _name != remains) {
            _preDeathName = _name;
        }
        _name = remains;
    }
    // A creature that dies mid-walk would otherwise hold its path slot.
    clearPath();
    setMovementType(MovementType::None);

    debug(str(boost::format("Creature %s is dead") % _tag));

    playSound(SoundSetEntry::Dead);
    playAnimation(getDieAnimation());
    runDeathScript();
    notifyEncounterGone(true);

    // A party member's death is also the module's player-death event.
    if (!_practiceActor && _game.party().isMember(*this)) {
        if (auto module = _game.module()) {
            module->raisePlayerDeath(*this);
        }
    }
}

uint32_t Creature::encounterId() const {
    if (_encounterId != script::kObjectInvalid) {
        return _encounterId;
    }
    // Loaded from a save: the encounter link travels in ReoneEncounter.
    auto saved = savedReference("ReoneEncounter");
    return saved && saved->type() == ObjectType::Encounter ? saved->id() : script::kObjectInvalid;
}

void Creature::notifyEncounterGone(bool died) {
    uint32_t encounterObject = encounterId();
    if (_encounterNotified || encounterObject == script::kObjectInvalid) {
        return;
    }
    _encounterNotified = true;
    if (auto encounter = _game.getObjectById<Encounter>(encounterObject)) {
        encounter->onSpawnedCreatureGone(died);
    }
}

void Creature::updateCombat(float dt) {
    _combatState.deactivationTimer.update(dt);
    _lightsaberIdlePowerDownTimer.update(dt);
    if (_lightsaberIdlePowerDownPending &&
        !_combatState.active &&
        _lightsaberIdlePowerDownTimer.elapsed()) {
        _lightsaberIdlePowerDownPending = false;
        setLightsabersPowered(false, true);
    clearFormAuraVisual();
    }
    if (_combatState.shouldDeactivate && _combatState.deactivationTimer.elapsed()) {
        _combatState.active = false;
        _combatState.shouldDeactivate = false;
        _combatState.debilitated = false;
        _combatState.attackTarget.reset();
        _combatState.attemptedAttackTarget.reset();
        _combatState.attemptedSpellTarget.reset();
        _combatState.attackAction = ActionType::QueueEmpty;
        _combatState.combatFeat = FeatType::Invalid;
        _lastHostileTarget.reset();
        _lastAttackAction = ActionType::QueueEmpty;
        _lastCombatFeat = FeatType::Invalid;
        _lastForcePower = -1;
        _lastForcePowerSuccess = false;
        setLastHostileActor(script::kObjectInvalid);

        _animDirty = true;
        setLightsabersPowered(false, true);
    clearFormAuraVisual();
    }
}

void Creature::clearAllActions(bool force) {
    Object::clearAllActions(force);
    _followingLeader = false;
    setMovementType(MovementType::None);
    // The area's path pool is fixed-size; a path abandoned here would never
    // be released and would eventually starve every creature of paths.
    clearPath();
}

void Creature::playAnimation(AnimationType type, AnimationProperties properties) {
    // If animation is looping by type and duration is -1.0, set flags accordingly
    bool looping = isAnimationLooping(type) && properties.duration == -1.0f;
    if (looping) {
        properties.flags |= AnimationFlags::loop;
    }

    std::string animName(getAnimationName(type));
    if (animName.empty())
        return;

    playAnimation(animName, std::move(properties));
}

void Creature::playAnimation(const std::string &name, AnimationProperties properties) {
    // A knocked-down or held creature keeps its pose: no combat reactions or
    // other clips over it. Dying still plays.
    if (!_dead && isHeldInPose()) {
        return;
    }
    auto model = std::static_pointer_cast<ModelSceneNode>(_sceneNode);
    auto animation = model ? resolveCreatureAnimation(_modelType, model->model(), name) : nullptr;
    if (animation) {
        playAnimation(animation, std::move(properties));
    } else if (model) {
        // Unknown clip: only the scene node's missing-animation report runs,
        // so a pending state refresh and the current pose stay intact.
        model->playAnimation(name, nullptr, properties);
    }
}

bool Creature::doPlayAnimation(bool fireForget, const std::function<void()> &callback) {
    if (!_sceneNode || _movementType != MovementType::None) {
        return false;
    }

    callback();

    // An accepted explicit request owns the channel until a later state
    // change or its own fire-and-forget completion. Do not let an older
    // pending idle refresh (or an older clip's completion) replace it.
    _animDirty = false;
    _animFireForget = fireForget;
    return true;
}

bool Creature::playAnimation(const std::shared_ptr<Animation> &anim, AnimationProperties properties) {
    if (!anim) {
        return false;
    }
    if (!_dead && isHeldInPose()) {
        return false;
    }
    bool fireForget = !(properties.flags & AnimationFlags::loop);

    return doPlayAnimation(fireForget, [&]() {
        auto model = std::static_pointer_cast<ModelSceneNode>(_sceneNode);
        if (model) {
            model->playAnimation(*anim, nullptr, properties);
        }
    });
}

bool Creature::playExternalAnimation(const std::shared_ptr<Animation> &anim, AnimationProperties properties) {
    properties.flags |= AnimationFlags::retargetRoot;
    bool started = doPlayAnimation(false, [&]() {
        auto model = std::static_pointer_cast<ModelSceneNode>(_sceneNode);
        if (model) {
            model->playAnimation(*anim, nullptr, properties);
        }
    });
    if (started) {
        // Dialogue owns the external clip until it explicitly releases the
        // participant. A pending state-driven refresh must not install an idle
        // or locomotion channel before the first stunt render update.
        _animDirty = false;
    }
    return started;
}

void Creature::playOverlayAnimation(AnimationType type) {
    std::string animName(getAnimationName(type));
    if (animName.empty()) {
        return;
    }
    auto model = std::static_pointer_cast<ModelSceneNode>(_sceneNode);
    if (!model) {
        return;
    }
    if (auto resolved = resolveCreatureAnimation(_modelType, model->model(), animName)) {
        animName = resolved->name();
    }
    // Deliberately not routed through doPlayAnimation: that refuses to play
    // anything while the creature is moving, which is the one case an overlay
    // exists to cover. _animFireForget is left alone too, so
    // updateModelAnimation goes on driving locomotion underneath the layer,
    // and the layer erases itself once it has finished.
    model->playAnimation(
        animName,
        nullptr,
        AnimationProperties::fromFlags(
            AnimationFlags::overlay |
            AnimationFlags::layer |
            AnimationFlags::fireForget |
            AnimationFlags::propagate));
}

void Creature::resumeStateDrivenAnimation() {
    _animFireForget = false;
    _animDirty = true;
    updateModelAnimation();
}

void Creature::playAnimation(CombatAnimation anim, CreatureWieldType wield, int variant) {
    std::string animName(getAnimationName(anim, wield, variant));
    if (!animName.empty()) {
        playAnimation(animName, AnimationProperties::fromFlags(AnimationFlags::blend));
    }
}

bool Creature::equip(const std::string &resRef) {
    std::shared_ptr<Item> item;
    if (isPresentationOnly()) {
        item = _game.newPresentationItem();
        item->loadFromBlueprint(resRef);
    } else {
        item = _game.newItemFromBlueprint(resRef);
    }

    bool equipped = false;

    if (item->isEquippable(InventorySlots::body)) {
        equipped = equip(InventorySlots::body, item);
    } else if (item->isEquippable(InventorySlots::rightWeapon)) {
        equipped = equip(InventorySlots::rightWeapon, item);
    }

    if (!equipped && item->isRuntimeLive()) {
        _game.destroyRuntimeObjectGraph(item);
    }

    return equipped;
}

void Creature::updateDisguise() {
    int disguiseAppearance = -1;
    // A Disguise effect (the last applied) wins over a disguise item.
    forEachLiveEffect<DisguiseEffect>(effects(), [&](const DisguiseEffect &effect) {
        disguiseAppearance = effect.appearance();
    });
    for (auto &[slot, item] : _equipment) {
        if (disguiseAppearance >= 0) {
            break;
        }
        if (item->hasDisguise()) {
            disguiseAppearance = item->disguiseAppearance();
            break;
        }
    }
    if (disguiseAppearance >= 0) {
        if (!_disguised) {
            _appearanceBeforeDisguise = _appearance;
            _disguised = true;
        }
        _appearance = static_cast<uint32_t>(disguiseAppearance);
    } else if (_disguised) {
        _appearance = _appearanceBeforeDisguise;
        _disguised = false;
    }
}

bool Creature::canEquip(
    int slot,
    const std::shared_ptr<Item> &item) const {
    if (!item || (!item->isRuntimeLive() && !item->isPresentationOnly()) ||
        !item->isEquippable(getEquipabilitySlot(slot))) {
        return false;
    }
    if (std::find(_items.begin(), _items.end(), item) != _items.end()) {
        // Inventory -> equipment is a transfer. Callers must first remove or
        // split the candidate so one object never has two ownership edges.
        return false;
    }
    for (const auto &[equippedSlot, equipped] : _equipment) {
        if (equipped == item && equippedSlot != slot) {
            return false;
        }
    }
    auto previous = getEquippedItem(slot);
    // SetItemNonEquippable leaves a worn item on, but it cannot go back on.
    if (previous != item && item->isNonEquippable()) {
        return false;
    }
    if (previous != item && item->owner() != 0 &&
        item->owner() != script::kObjectInvalid) {
        return false;
    }
    if (previous && previous != item) return false;
    return true;
}

bool Creature::equip(int slot, const std::shared_ptr<Item> &item) {
    if (!canEquip(slot, item) || isActiveAreaOwnedItem(_game, item)) {
        return false;
    }
    if (getEquippedItem(slot) == item) {
        return true;
    }
    auto replacementEffects = effectsWithoutEquippedSource(nullptr);
    appendEquippedItemEffects(replacementEffects, slot, item);

    _equipment[slot] = item;
    item->setEquipped(true);
    item->setOwner(_id);
    syncUnarmouredImplantProperties();
    recomputeCraftedSetBonuses();
    replaceEffectState(std::move(replacementEffects));
    refreshItemAttributes();
    if (auto module = _game.module()) {
        module->setLastItemEquipped(item->id());
    }

    updateEquipmentPresentation();
    if (_sceneNode && _combatState.active &&
        (slot == InventorySlots::rightWeapon ||
         slot == InventorySlots::leftWeapon)) {
        setLightsabersPowered(true, true);
    } else if (_sceneNode && _lightsaberPowerOverride &&
               (slot == InventorySlots::rightWeapon ||
                slot == InventorySlots::leftWeapon)) {
        // SetLightsaberPowered can run before the saber reaches the hand
        // (k_pend_cut23 queues the equip and powers it at once).
        setLightsabersPowered(*_lightsaberPowerOverride, false);
    }

    validateStyleStateForEquipment();
    return true;
}

bool Creature::canReplaceEquipment(
    int slot,
    const std::shared_ptr<Item> &item,
    const Object &displacedReceiver) const {
    auto previous = getEquippedItem(slot);
    if (!previous || previous == item) return canEquip(slot, item);
    if (!item || (!item->isRuntimeLive() && !item->isPresentationOnly()) ||
        !item->isEquippable(getEquipabilitySlot(slot)) ||
        std::find(_items.begin(), _items.end(), item) != _items.end() ||
        (item->owner() != 0 && item->owner() != script::kObjectInvalid)) {
        return false;
    }
    for (const auto &[equippedSlot, equipped] : _equipment) {
        if (equipped == item && equippedSlot != slot) return false;
    }
    if ((!previous->isRuntimeLive() && !previous->isPresentationOnly()) ||
        (!displacedReceiver.isRuntimeLive() &&
         !displacedReceiver.isPresentationOnly()) ||
        (isPresentationOnly() != displacedReceiver.isPresentationOnly())) {
        return false;
    }
    return true;
}

bool Creature::replaceEquipment(
    int slot,
    const std::shared_ptr<Item> &item,
    Object &displacedReceiver) {
    auto previous = getEquippedItem(slot);
    if (!previous || previous == item) return equip(slot, item);
    if (!canReplaceEquipment(slot, item, displacedReceiver) ||
        isActiveAreaOwnedItem(_game, item)) {
        return false;
    }
    auto replacementEffects = effectsWithoutEquippedSource(previous.get());
    appendEquippedItemEffects(replacementEffects, slot, item);

    // All ordinary recoverable validation is complete. The remainder is one
    // synchronous ownership move; only exceptional allocation failure remains.
    previous->powerDown(_position);
    previous->setEquipped(false);
    previous->setOwner(0);
    previous->setUnarmouredSuppressed(false);
    _equipment[slot] = item;
    item->setEquipped(true);
    item->setOwner(_id);
    syncUnarmouredImplantProperties();
    recomputeCraftedSetBonuses();
    if (&displacedReceiver != this && previous->isAttuned()) {
        previous->setCraftAttuned(false);
    }
    displacedReceiver.addItem(previous);
    replaceEffectState(std::move(replacementEffects));
    refreshItemAttributes();
    updateEquipmentPresentation();
    validateStyleStateForEquipment();
    return true;
}

std::shared_ptr<Item> Creature::takeEquippedItem(
    const std::shared_ptr<Item> &item) {
    auto equipped = std::find_if(
        _equipment.begin(), _equipment.end(),
        [&item](const auto &entry) { return entry.second == item; });
    if (equipped == _equipment.end()) return nullptr;

    auto result = equipped->second;
    auto replacementEffects = effectsWithoutEquippedSource(result.get());
    result->powerDown(_position);
    result->setEquipped(false);
    result->setOwner(0);
    result->setUnarmouredSuppressed(false);
    _equipment.erase(equipped);
    syncUnarmouredImplantProperties();
    recomputeCraftedSetBonuses();
    replaceEffectState(std::move(replacementEffects));
    refreshItemAttributes();
    updateEquipmentPresentation();
    validateStyleStateForEquipment();
    return result;
}

bool Creature::moveEquippedItemTo(
    const std::shared_ptr<Item> &item,
    Object &receiver) {
    if (!item ||
        (!receiver.isRuntimeLive() && !receiver.isPresentationOnly()) ||
        (isPresentationOnly() != receiver.isPresentationOnly())) {
        return false;
    }
    auto taken = takeEquippedItem(item);
    if (!taken) return false;
    if (&receiver != this && taken->isAttuned()) {
        taken->setCraftAttuned(false);
    }
    receiver.addItem(taken);
    return true;
}

void Creature::updateEquipmentPresentation() {
    uint32_t prevAppearance = _appearance;
    updateDisguise();
    if (_appearance != prevAppearance) {
        // Refresh appearance-derived state so the in-place model swap below picks
        // up the disguise (or restored) model; rebuilding the scene node here would
        // orphan it from the area scene graph.
        loadAppearanceProperties();
    }
    if (_sceneNode) updateModel();
    if (_lightsabersPowered || _combatState.active) {
        setLightsabersPowered(true, false);
    }
}

std::shared_ptr<Item> Creature::getEquippedItem(int slot) const {
    auto equipped = _equipment.find(slot);
    return equipped != _equipment.end() ? equipped->second : nullptr;
}

bool Creature::swapWeaponSets() {
    static constexpr std::array<std::pair<int, int>, 2> kPairs {{
        {InventorySlots::rightWeapon, InventorySlots::rightWeapon2},
        {InventorySlots::leftWeapon, InventorySlots::leftWeapon2},
    }};
    std::set<const Object *> moved;
    auto replacementEquipment = _equipment;
    for (auto [active, stowed] : kPairs) {
        auto activeItem = getEquippedItem(active);
        auto stowedItem = getEquippedItem(stowed);
        replacementEquipment.erase(active);
        replacementEquipment.erase(stowed);
        if (activeItem) {
            moved.insert(activeItem.get());
            replacementEquipment[stowed] = activeItem;
        }
        if (stowedItem) {
            moved.insert(stowedItem.get());
            replacementEquipment[active] = stowedItem;
        }
    }
    if (moved.empty()) {
        return false;
    }

    // Item properties are live only in the active set, so every moved item's
    // equipped effects are rebuilt from its new slot.
    std::deque<EffectInstance> replacementEffects;
    for (const EffectInstance &effect : effects()) {
        auto creator = effect.boundCreator();
        if (effect.durationType() == DurationType::Equipped && creator &&
            moved.count(creator.get()) != 0) {
            continue;
        }
        replacementEffects.push_back(effect);
    }
    for (auto [active, stowed] : kPairs) {
        if (auto item = replacementEquipment.count(active) ? replacementEquipment.at(active) : nullptr) {
            appendEquippedItemEffects(replacementEffects, active, item);
        }
    }

    for (auto [active, stowed] : kPairs) {
        if (auto stowedNow = replacementEquipment.count(stowed) ? replacementEquipment.at(stowed) : nullptr) {
            stowedNow->powerDown(_position);
        }
    }
    _equipment = std::move(replacementEquipment);
    recomputeCraftedSetBonuses();
    replaceEffectState(std::move(replacementEffects));
    refreshItemAttributes();
    updateEquipmentPresentation();
    if (_sceneNode && _combatState.active) {
        setLightsabersPowered(true, true);
    }
    validateStyleStateForEquipment();
    return true;
}

bool Creature::isSlotEquipped(int slot) const {
    return _equipment.find(slot) != _equipment.end();
}

void Creature::setMovementType(MovementType type) {
    if (type == MovementType::Run && stealthWalkOnly()) {
        type = MovementType::Walk; // Stealth Mode: run disabled (TLK 1464)
    }
    if (_movementType == type)
        return;

    _movementType = type;
    _animDirty = true;
    _animFireForget = false;
}

glm::vec3 Creature::getSelectablePosition() const {
    auto model = std::static_pointer_cast<ModelSceneNode>(_sceneNode);
    if (!model) {
        return _position;
    }
    if (_dead) {
        return model->getWorldCenterOfAABB();
    }
    auto headModel = static_cast<ModelSceneNode *>(model->getAttachment(g_headHookNode));
    if (headModel) {
        auto talkDummy = headModel->getNodeByName(g_talkDummyNode);
        return talkDummy ? talkDummy->origin() : headModel->getWorldCenterOfAABB();
    } else {
        auto talkDummy = model->getNodeByName(g_talkDummyNode);
        return talkDummy ? talkDummy->origin() : model->getWorldCenterOfAABB();
    }
}

float Creature::getAttackRange() const {
    float result = kDefaultAttackRange;

    std::shared_ptr<Item> item(getEquippedItem(InventorySlots::rightWeapon));
    if (item && item->attackRange() > kDefaultAttackRange) {
        result = item->attackRange();
    }

    return result;
}

bool Creature::isLevelUpPending() const {
    if (_replicaLevelUp) {
        return *_replicaLevelUp;
    }
    return _xp >= getNeededXP();
}

int Creature::getNeededXP() const {
    // exptable.2da, sized from the data (design note c11_data).
    return experienceForNextLevel(_services.resource.twoDas, _attributes.getAggregateLevel());
}

static bool skipCreatureStoryScript(Game &game) {
    auto *coop = game.coop();
    return coop && coop->sandboxNoStory();
}

void Creature::runSpawnScript() {
    // Retail gates the creation script on CreatnScrptFird, so it fires at most
    // once per creature rather than once per area attachment. A party member
    // carried through an ordinary module transition is the same creature
    // object: the destination area takes it in without recreating it, and its
    // OnSpawn must not run a second time. Retail also latches the flag
    // regardless of whether a script was authored.
    if (_spawnScriptFired) {
        return;
    }
    _spawnScriptFired = true;
    if (!_onSpawn.empty() && !skipCreatureStoryScript(_game)) {
        _game.scriptRunner().run(_onSpawn, _id);
    }
}

void Creature::runBlockedScript(uint32_t blockingDoorId) {
    if (_onBlocked.empty() || skipCreatureStoryScript(_game)) {
        return;
    }
    // The obstructing door travels with the run as an argument, so every
    // continuation and delayed action started from it goes on seeing the door
    // this event was raised for, whatever the creature has run into since.
    _game.scriptRunner().run(
        _onBlocked,
        {{script::ArgKind::Caller, Variable::ofObject(_id)},
         {script::ArgKind::BlockingDoor, Variable::ofObject(blockingDoorId)}});
}

void Creature::cancelCombatNow() {
    // A swing already under way is locked and finishes (its rolls are made);
    // the cancel then holds until the queue is empty, see updateCombatHandover.
    clearAllActions();
    _cancelledActions.clear();
    for (const auto &action : _actions) {
        _cancelledActions.push_back(action);
    }
    _cancelCombatPending = !_actions.empty();
    _combatHeld = true;
    _engageIdle = 0.0f;
    _combatHandoverPending = false;
    deactivateCombat(0.0f);
    _combatState.attackTarget.reset();
    _combatState.attemptedAttackTarget.reset();
    _combatState.attemptedSpellTarget.reset();
    _combatState.attackAction = ActionType::QueueEmpty;
    _combatState.combatFeat = FeatType::Invalid;
    _combatState.deactivationTimer.reset(0.0f);
}

bool Creature::seesLiveEnemy() const {
    for (const auto &[id, reference] : _perception.seen) {
        auto object = reference.resolve();
        auto *other = object ? dyn_cast<Creature>(object.get()) : nullptr;
        if (other && !other->isDead() && _services.game.reputes.getIsEnemy(*this, *other)) {
            return true;
        }
    }
    return false;
}

void Creature::updateCombatHandover(float dt) {
    if (_cancelCombatPending) {
        // Drop what was queued at the cancel once its swing unlocks; actions
        // the player queued since are kept.
        bool waiting = false;
        for (const auto &weak : _cancelledActions) {
            auto action = weak.lock();
            auto it = action ? std::find(_actions.begin(), _actions.end(), action) : _actions.end();
            if (it == _actions.end()) {
                continue;
            }
            if (action->locked()) {
                waiting = true;
                continue;
            }
            action->cancel(action, *this);
            action->markCancelled();
            _actions.erase(it);
        }
        if (waiting) {
            return;
        }
        _cancelledActions.clear();
        _cancelCombatPending = false;
        deactivateCombat(0.0f);
        _combatState.attackTarget.reset();
        _combatState.attemptedAttackTarget.reset();
        _combatState.attackAction = ActionType::QueueEmpty;
    }
    // Cancel Combat's hold lasts until the player orders something again or
    // the fight is out of sight.
    if (_combatHeld && (hasUserActionsPending() || _dead || !seesLiveEnemy())) {
        _combatHeld = false;
    }
    // A player's hand: the host's leader, or a creature a co-op client
    // controls. Neither takes the party AI's orders.
    auto control = controlFacts(*this);
    bool playerHand = coopcontrol::isPlayerHand(control);
    // Auto-combat on a player's hand: with its queue empty and a fight on,
    // ask the AI for a round, at most once per round length.
    if (_autoCombat) {
        _autoCombatIdle += dt;
    }
    // Stealth Mode: party members do not enter combat on their own (TLK 248).
    if (_autoCombat && !_combatHandoverPending && !_dead && _actions.empty() &&
        _autoCombatIdle >= kAutoCombatRetry && playerHand && !_stealthMode &&
        (isInCombat() || seesLiveEnemy())) {
        _combatHandoverPending = true;
    }
    // An AI companion idles the same way when its round ended with nothing
    // queued (tar_m09aa: Bastila stood 4 m behind the PC for a whole fight
    // after her first target died; her end-of-round script never ran again
    // and the heartbeat branch of k_ai_master does not start a round).
    if (coopcontrol::mayIdleEngage(control)) {
        updateIdleEngage(dt);
    }
    if (!_combatHandoverPending) {
        return;
    }
    if (_dead) {
        _combatHandoverPending = false;
        return;
    }
    if (!_actions.empty()) {
        return;
    }
    if (playerHand && !_autoCombat) {
        // Under the player's hand: nothing to hand over.
        _combatHandoverPending = false;
        return;
    }
    _combatHandoverPending = false;
    _autoCombatIdle = 0.0f;
    if (playerHand) {
        runAutoCombatRound();
    } else {
        runEndRoundScript();
    }
}

// The party follow between heartbeats (see setFollowingLeader).
static constexpr float kIdleFollowCheckInterval = 0.2f;

void Creature::updateIdleFollow(float dt) {
    if (!_followingLeader) {
        return;
    }
    if (!_actions.empty()) {
        // Following again, or ordered to do something else.
        if (_actions.front()->type() != ActionType::FollowLeader) {
            _followingLeader = false;
        }
        return;
    }
    _followCheck += dt;
    if (_followCheck < kIdleFollowCheckInterval) {
        return;
    }
    _followCheck = 0.0f;
    auto leader = _game.party().getLeader();
    if (!leader || isTemporarilyDead() || !coopcontrol::mayFollowLeader(controlFacts(*this))) {
        _followingLeader = false;
        return;
    }
    // A fight, a conversation, solo mode or a held creature: the scripts and
    // the combat AI decide; the follow resumes when the heartbeat issues one.
    if (!_commandable || isInCombat() || leader->isInCombat() || leader->isDead() || _game.isConversationActive() ||
        _game.party().isSoloMode()) {
        _followingLeader = false;
        return;
    }
    glm::vec2 toLeader(glm::vec2(leader->position()) - glm::vec2(_position));
    if (glm::dot(toLeader, toLeader) <= FollowLeaderAction::kResumeDistance * FollowLeaderAction::kResumeDistance) {
        return;
    }
    addAction(_game.newAction<FollowLeaderAction>());
}

// Co-op idle engage: a client's character joins a fight it stands in.
static constexpr float kIdleEngageDelay = 1.0f;
static constexpr float kIdleEngageRange = 15.0f;

void Creature::updateIdleEngage(float dt) {
    // Only a character with nothing to do: any order of its own (a walk, an
    // attack, a skill, a following step) is left to run.
    if (!_actions.empty() || _dead || isTemporarilyDead()) {
        _engageIdle = 0.0f;
        return;
    }
    _engageIdle += dt;
    if (_engageIdle < kIdleEngageDelay) {
        return;
    }
    _engageIdle = 0.0f;
    // Auto-combat decides its rounds itself; Cancel Combat holds it back;
    // solo mode and stealth keep the party's other characters still.
    if (_autoCombat || isCombatHeld() || _combatHandoverPending || _game.party().isSoloMode() ||
        _stealthMode || hasEffect(EffectType::Invisibility) || hasEffect(EffectType::ImprovedInvisibility) ||
        _game.isConversationActive()) {
        return;
    }
    auto module = _game.module();
    auto area = module ? module->area() : nullptr;
    if (!area) {
        return;
    }
    auto *coop = _game.coop();
    auto ownSide = [&](const Object *object) {
        auto *creature = object ? dyn_cast<Creature>(object) : nullptr;
        return creature && !creature->isDead() &&
               (creature == this || _game.party().isMember(*creature) ||
                (coop && coop->isPlayerControlled(creature->id())));
    };
    // The party is fighting nearby: an enemy in sight is attacking one of
    // the players' characters, or one of the party is attacking it.
    std::set<uint32_t> partyTargets;
    for (const auto &member : _game.party().members()) {
        if (member.creature && !member.creature->isDead()) {
            if (auto target = member.creature->getAttackTarget()) {
                partyTargets.insert(target->id());
            }
        }
    }
    std::shared_ptr<Creature> nearest;
    float nearestDistance = kIdleEngageRange;
    bool fighting = false;
    for (const auto &[id, reference] : _perception.seen) {
        auto object = reference.resolve();
        auto enemy = object ? std::dynamic_pointer_cast<Creature>(object) : nullptr;
        if (!enemy || enemy->isDead() || enemy->isTemporarilyDead() ||
            !_services.game.reputes.getIsEnemy(*this, *enemy)) {
            continue;
        }
        float distance = getDistanceTo(*enemy);
        if (distance > kIdleEngageRange) {
            continue;
        }
        if (ownSide(enemy->getAttackTarget().get()) || partyTargets.count(enemy->id()) > 0) {
            fighting = true;
        }
        if (distance < nearestDistance) {
            nearest = enemy;
            nearestDistance = distance;
        }
    }
    if (!fighting || !nearest) {
        return;
    }
    debug("Idle " + tag() + " engages " + nearest->tag(), LogChannel::Combat);
    if (coopcontrol::idleEngageAsksRoundScript(controlFacts(*this)) ||
        _tacticalAIProfile != tactical::TacticalAIProfile::Default) {
        // A companion under the party AI or a tuned tactical NPC: let its round handler choose
        // (talents/Force combos, preferred target) and fall back on a plain attack.
        runEndRoundScript();
        if (!_actions.empty()) {
            return;
        }
    }
    addAction(_game.newAction<AttackObjectAction>(std::move(nearest)));
}

void Creature::runAutoCombatRound() {
    if (auto *coop = _game.coop()) {
        for (const auto &ch : coop->activeReviveChannels()) {
            if (ch.rescuerHostId == _id) {
                return;
            }
        }
    }
    // A player's hand (the host's leader, a co-op player's character) on
    // auto-combat fights only while there is a fight: out of combat it stays
    // under its player's control, with no follow and no wandering.
    auto control = controlFacts(*this);
    if (!coopcontrol::mayAutoCombatAct(control, isInCombat() || seesLiveEnemy())) {
        return;
    }
    std::vector<std::shared_ptr<Action>> before(_actions.begin(), _actions.end());
    if (companion::usesBrain(_game, *this)) {
        companion::runCompanionBrainRound(_game, *this);
    } else {
        uint32_t previous = _game.autoCombatScriptCaller();
        _game.setAutoCombatScriptCaller(_id);
        runEndRoundScript();
        _game.setAutoCombatScriptCaller(previous);
    }
    if (coopcontrol::autoRoundDropsFollow(control)) {
        // The generic round script walks a companion after its leader when it
        // has no target; a co-op player's character goes where its player
        // sends it.
        for (auto it = _actions.begin(); it != _actions.end();) {
            auto action = *it;
            auto type = action->type();
            bool follow = type == ActionType::FollowLeader || type == ActionType::Follow || type == ActionType::FollowOwner ||
                          type == ActionType::ForceFollowObject || type == ActionType::RandomWalk;
            if (!follow || action->locked() || std::find(before.begin(), before.end(), action) != before.end()) {
                ++it;
                continue;
            }
            action->cancel(action, *this);
            action->markCancelled();
            it = _actions.erase(it);
        }
    }
    // A round script that queued nothing (a stand-in runs none, a scripted
    // character's may hold back) must not leave auto-combat standing in a
    // fight: fall back on a plain attack on the nearest enemy in sight.
    if (_actions.empty() && !_dead) {
        std::shared_ptr<Creature> nearest;
        float nearestDistance = kIdleEngageRange;
        for (const auto &[id, reference] : _perception.seen) {
            auto object = reference.resolve();
            auto enemy = object ? std::dynamic_pointer_cast<Creature>(object) : nullptr;
            if (!enemy || enemy->isDead() || enemy->isTemporarilyDead() ||
                !_services.game.reputes.getIsEnemy(*this, *enemy)) {
                continue;
            }
            float distance = getDistanceTo(*enemy);
            if (distance < nearestDistance) {
                nearest = enemy;
                nearestDistance = distance;
            }
        }
        if (nearest) {
            debug("Auto-combat " + tag() + " attacks " + nearest->tag(), LogChannel::Combat);
            addAction(_game.newAction<AttackObjectAction>(std::move(nearest)));
        }
    }
}

void Creature::runEndRoundScript() {
    // Smarter companions (C13, opt-in): the brain decides the round instead
    // of the generic script, for AI-controlled party members only.
    if (companion::usesBrain(_game, *this)) {
        companion::runCompanionBrainRound(_game, *this);
        return;
    }
    if (_tacticalAIProfile != tactical::TacticalAIProfile::Default) {
        tactical::runTacticalCombatRound(_game, *this);
        return;
    }
    if (!_onEndRound.empty() && !skipCreatureStoryScript(_game)) {
        _game.scriptRunner().run(_onEndRound, _id);
    }
}

void Creature::runDialogueScript(uint32_t speakerId, int32_t listenNumber) {
    if (_onDialogue.empty() || skipCreatureStoryScript(_game)) {
        return;
    }
    _game.scriptRunner().run(
        _onDialogue,
        {{script::ArgKind::Caller, Variable::ofObject(_id)},
         {script::ArgKind::LastSpeaker, Variable::ofObject(speakerId)},
         {script::ArgKind::ListenPatternNumber, Variable::ofInt(listenNumber)}});
}

void Creature::signalInventoryDisturbed(InventoryDisturbType type, uint32_t disturberId, uint32_t itemId) {
    PendingScriptEvent event;
    event.kind = PendingScriptEvent::Kind::Disturbed;
    event.disturbType = type;
    event.disturberId = disturberId;
    event.itemId = itemId;
    _pendingScriptEvents.push_back(event);
}

void Creature::signalEndDialogue() {
    PendingScriptEvent event;
    event.kind = PendingScriptEvent::Kind::EndDialogue;
    _pendingScriptEvents.push_back(event);
}

void Creature::runPendingScriptEvents() {
    if (!isRuntimeLive()) {
        _pendingScriptEvents.clear();
        return;
    }
    // A script run below may raise further events on this creature; those
    // wait for the next update, so one update never loops on its own events.
    auto events = std::move(_pendingScriptEvents);
    _pendingScriptEvents.clear();
    for (const auto &event : events) {
        switch (event.kind) {
        case PendingScriptEvent::Kind::Disturbed:
            runDisturbedScript(event.disturbType, event.disturberId, event.itemId);
            break;
        case PendingScriptEvent::Kind::EndDialogue:
            runEndDialogueScript();
            break;
        }
        if (!isRuntimeLive()) {
            return;
        }
    }
}

void Creature::runDisturbedScript(InventoryDisturbType type, uint32_t disturberId, uint32_t itemId) {
    if (_onDisturbed.empty() || skipCreatureStoryScript(_game)) {
        return;
    }
    _game.scriptRunner().run(
        _onDisturbed,
        {{script::ArgKind::Caller, Variable::ofObject(_id)},
         {script::ArgKind::LastDisturbed, Variable::ofObject(disturberId)},
         {script::ArgKind::InventoryDisturbItem, Variable::ofObject(itemId)},
         {script::ArgKind::InventoryDisturbType, Variable::ofInt(static_cast<int>(type))}});
}

void Creature::finishRest() {
    onRested(sw5e::RestKind::Long); // COMBAT-2: the long-rest signal (before healing so L4->L3 restores max HP)
    const int fullHitPoints = maxHitPoints() + _temporaryHitPoints;
    if (_currentHitPoints < fullHitPoints) {
        setCurrentHitPoints(fullHitPoints);
    }
    const int fullForcePoints = _maxForcePoints + _temporaryForce;
    if (_currentForce < fullForcePoints) {
        _currentForce = static_cast<int16_t>(std::min(
            fullForcePoints,
            static_cast<int>(std::numeric_limits<int16_t>::max())));
    }
    runRestedScript();
}

void Creature::runRestedScript() {
    if (_onRested.empty() || skipCreatureStoryScript(_game)) {
        return;
    }
    _game.scriptRunner().run(_onRested, _id);
}

void Creature::runEndDialogueScript() {
    if (_onEndDialogue.empty() || skipCreatureStoryScript(_game)) {
        return;
    }
    _game.scriptRunner().run(_onEndDialogue, _id);
}

void Creature::setReplicaLevelUp(bool due) {
    // The level-up sound as the host's own XP change plays it, once a first state is in.
    bool rising = _replicaLevelUp && !*_replicaLevelUp && due;
    _replicaLevelUp = due;
    if (rising) {
        _game.notifyLevelUpPending(*this);
    }
}

void Creature::setReplicaCombatActive(bool active) {
    if (_combatState.active == active) {
        return;
    }
    _combatState.active = active;
    _combatState.shouldDeactivate = false;
    _animDirty = true;
    setLightsabersPowered(active, true);
}

void Creature::giveXP(int amount) {
    setXP(_xp + amount);
}

void Creature::setXP(int xp) {
    bool wasLevelUpPending = isLevelUpPending();
    _xp = xp;

    if (!wasLevelUpPending && isLevelUpPending()) {
        _game.notifyLevelUpPending(*this);
    }
}

void Creature::presentBladeContact() {
    auto targetObj = _combatState.attackTarget.resolve();
    if (!targetObj) {
        targetObj = _lastHostileTarget.resolve();
    }
    presentSaberClashWith(dynamic_cast<Creature *>(targetObj.get()));
}

void Creature::presentSaberClashWith(Creature *opponent, const glm::vec3 *forcedPoint) {
    auto model = std::dynamic_pointer_cast<scene::ModelSceneNode>(_sceneNode);
    if (!model) {
        return;
    }
    auto segsA = extractCreatureSaberSegments(*this);
    auto segsB = (opponent && opponent != this) ? extractCreatureSaberSegments(*opponent) : std::vector<SaberBladeSegment> {};

    if (segsA.empty()) {
        if (auto hook = model->getNodeByName("lightsaberhook")) {
            hitvisuals::presentAt(_game, _services, hitvisuals::kSparksParry, hook->origin(), getFacing());
        }
        return;
    }

    glm::vec3 clashPos = forcedPoint ? *forcedPoint : glm::mix(segsA.front().hilt, segsA.front().tip, 0.55f);
    glm::vec3 clashNormal(0.0f, 0.0f, 1.0f);
    glm::vec3 clashColor = blendClashColors(segsA.front().color, segsA.front().color);
    bool haveBladeVsBlade = false;

    if (!segsB.empty()) {
        float bestDist = std::numeric_limits<float>::max();
        SegmentClosestResult bestResult;
        glm::vec3 bestColorA = segsA.front().color;
        glm::vec3 bestColorB = segsB.front().color;
        for (const auto &sa : segsA) {
            for (const auto &sb : segsB) {
                SegmentClosestResult r = closestSegmentPoints(sa.hilt, sa.tip, sb.hilt, sb.tip);
                if (r.distance < bestDist) {
                    bestDist = r.distance;
                    bestResult = r;
                    bestColorA = sa.color;
                    bestColorB = sb.color;
                }
            }
        }
        clashPos = bestResult.midpoint;
        clashNormal = bestResult.clashNormal;
        clashColor = blendClashColors(bestColorA, bestColorB);
        haveBladeVsBlade = true;
    } else if (opponent) {
        const glm::vec3 oppCenter = opponent->position() + glm::vec3(0.0f, 0.0f, 1.0f);
        SegmentClosestResult r = closestSegmentPoints(segsA.front().hilt, segsA.front().tip, oppCenter, oppCenter);
        clashPos = forcedPoint ? *forcedPoint : r.pointA;
    }

    float facing = getFacing();
    if (std::abs(clashNormal.x) > 1e-4f || std::abs(clashNormal.y) > 1e-4f) {
        facing = std::atan2(clashNormal.y, clashNormal.x);
    }

    hitvisuals::presentAt(_game, _services, hitvisuals::kSparksParry, clashPos, facing);
    hitvisuals::presentAt(_game, _services, hitvisuals::kSparksMelee, clashPos, facing);

    auto &sceneGraph = _services.scene.graphs.get(_sceneName);
    sceneGraph.addTransientPointLight(clashPos, clashColor, 5.5f, 2.4f, 0.12f);

    if (haveBladeVsBlade && opponent && opponent != this) {
        glm::vec3 recoilDirA = _position - opponent->position();
        recoilDirA.z = 0.0f;
        const glm::vec3 facingFwd = glm::vec3(_orientation * glm::vec3(0.0f, 1.0f, 0.0f));
        if (glm::length(recoilDirA) < 1e-4f) {
            recoilDirA = -facingFwd;
        } else {
            recoilDirA = glm::normalize(recoilDirA);
        }
        model->triggerHitstop(0.045f, recoilDirA);
        if (auto oppModel = std::dynamic_pointer_cast<scene::ModelSceneNode>(opponent->sceneNode())) {
            oppModel->triggerHitstop(0.045f, -recoilDirA);
        }
    } else {
        const glm::vec3 facingFwd = glm::vec3(_orientation * glm::vec3(0.0f, 1.0f, 0.0f));
        model->triggerHitstop(0.035f, -facingFwd);
    }

    incrementSaberClashCount();
}

void Creature::onSaberParryClash(Creature &opponent) {
    if (_saberClashCooldown > 0.0f) {
        return;
    }
    presentSaberClashWith(&opponent);
    _saberClashCooldown = 0.25f;
    opponent._saberClashCooldown = 0.25f;
}

bool Creature::playFoleyEvent(const std::string &name) {
    // Presentation: swing, clash and parry events on the attack animations
    // pick a weaponsounds.2da cell; the body-fall event picks the
    // appearance's fall sound for the surface underfoot.
    auto &twoDas = _services.resource.twoDas;
    int variants = 0;
    std::string family(combatsounds::eventFamily(name, variants));
    if (!family.empty()) {
        int row = combatsounds::weaponSoundRow(twoDas, *this);
        std::string sound(combatsounds::weaponSound(twoDas, row, family, cosmeticRandomInt(0, variants - 1)));
        _game.playSoundCue(family, sound, _position + glm::vec3(0.0f, 0.0f, 1.0f));
        return true;
    }
    if (!boost::iequals(name, "snd_hitground")) {
        return false;
    }
    auto appearance = twoDas.get("appearance");
    auto sets = twoDas.get("appearancesndset");
    if (!appearance || !sets || _appearance < 0 || _appearance >= appearance->getRowCount()) {
        return true;
    }
    int soundSet = appearance->getInt(_appearance, "soundapptype", -1);
    if (soundSet < 0 || soundSet >= sets->getRowCount()) {
        return true;
    }
    std::string surfaceSound;
    if (_walkmeshMaterial != -1) {
        surfaceSound = _services.game.surfaces.getSurface(_walkmeshMaterial).sound;
    }
    _game.playSoundCue("fall", sets->getString(soundSet, combatsounds::fallColumn(surfaceSound)), _position);
    return true;
}

bool Creature::bark(SoundSetEntry entry, int othersPercent) {
    // Sound-set barks (K2 behaviour): the controlled leader always barks,
    // anyone else by chance; only within 30 m of the leader.
    auto leader = _game.party().getLeader();
    if (!leader) {
        return false;
    }
    if (leader.get() != this) {
        if (getSquareDistanceTo(*leader) > 900.0f) {
            return false;
        }
        if (othersPercent < 100 && cosmeticRandomInt(0, 99) >= othersPercent) {
            return false;
        }
    }
    if (!_soundSet) {
        ensureFallbackSoundSet();
    }
    playSound(entry);
    if (auto *coop = _game.coop(); coop && coop->isHost() &&
        !_game.party().isMember(*this)) {
        coop->hostNotifyAutoCombatBark(*this, entry);
    }
    return true;
}

void Creature::ensureFallbackSoundSet() {
    if (_soundSet) {
        return;
    }
    auto soundSetTable = _services.resource.twoDas.get("soundset");
    if (!soundSetTable || soundSetTable->getRowCount() <= 0) {
        return;
    }
    auto lowerTag = boost::to_lower_copy(_tag + " " + blueprintResRef() + " " + _name);
    bool isDroid = (_race == RacialType::Droid) ||
                   lowerTag.find("droid") != std::string::npos ||
                   lowerTag.find("drd") != std::string::npos ||
                   lowerTag.find("sentinel") != std::string::npos;
    bool isFemale = (_gender == Gender::Female);
    bool isSith = lowerTag.find("sith") != std::string::npos ||
                  lowerTag.find("dark") != std::string::npos ||
                  lowerTag.find("malgus") != std::string::npos ||
                  lowerTag.find("exiled") != std::string::npos;
    bool isMand = lowerTag.find("mand") != std::string::npos;
    bool isTusken = lowerTag.find("sand") != std::string::npos ||
                    lowerTag.find("tusken") != std::string::npos;

    auto findResRef = [&](const std::vector<const char *> &needles) -> std::string {
        for (int row = 0; row < soundSetTable->getRowCount(); ++row) {
            std::string resref = soundSetTable->getString(row, "resref");
            if (resref.empty()) {
                continue;
            }
            std::string combined = boost::to_lower_copy(soundSetTable->getString(row, "label") + " " + resref);
            for (const char *needle : needles) {
                if (combined.find(needle) != std::string::npos) {
                    if (_services.resource.soundSets.get(resref)) {
                        return resref;
                    }
                    break;
                }
            }
        }
        return std::string();
    };

    std::string chosen;
    if (isDroid) {
        chosen = findResRef({"war_droid", "wardroid", "combat_droid", "assassin", "droid", "hk"});
    } else if (isTusken) {
        chosen = findResRef({"sand", "tusken", "raider"});
    } else if (isMand) {
        chosen = findResRef({"mand"});
    } else if (isSith && !isFemale) {
        chosen = findResRef({"sith", "dark_jedi", "marauder"});
    } else if (isFemale) {
        chosen = findResRef({"female", "fem"});
    }
    if (chosen.empty()) {
        chosen = findResRef({"sith", "soldier", "thug", "guard", "merc", "male"});
    }
    if (!chosen.empty()) {
        _soundSet = _services.resource.soundSets.get(chosen);
    }
}

void Creature::playSituationalBark(int soundEntry, const std::string &overheadText, int styleCode, float duration) {
    ensureFallbackSoundSet();
    if (soundEntry >= 0 && soundEntry <= static_cast<int>(SoundSetEntry::Poisoned)) {
        playSound(static_cast<SoundSetEntry>(soundEntry), true);
    }
    if (!overheadText.empty()) {
        _game.floatingText().addSpeech(*this, overheadText, styleCode, duration);
    }
}

void Creature::playSound(SoundSetEntry entry, bool positional) {
    if (!_soundSet) {
        return;
    }
    auto maybeSound = _soundSet->find(entry);
    if (maybeSound == _soundSet->end()) {
        return;
    }
    // One bark per creature: a new one cuts off the last.
    if (_audioSourceVoice) {
        _audioSourceVoice->stop();
    }
    _game.recordSoundCue("bark", str(boost::format("%s:%d") % _tag % static_cast<int>(entry)));
    std::optional<glm::vec3> position;
    if (positional) {
        position = _position + glm::vec3 {0.0f, 0.0f, 1.7f};
    }
    _audioSourceVoice = _services.audio.mixer.play(
        maybeSound->second,
        AudioType::Sound,
        1.0f,
        false,
        std::move(position));
}

void Creature::runAttackedScript(uint32_t attackerId) {
    if (_onAttacked.empty() || skipCreatureStoryScript(_game) || !coopcontrol::mayRunReactionScripts(controlFacts(*this))) {
        return;
    }
    _game.scriptRunner().run(
        _onAttacked,
        {{script::ArgKind::Caller, Variable::ofObject(_id)},
         {script::ArgKind::LastAttacker, Variable::ofObject(attackerId)}});
}

void Creature::runDamagedScript() {
    if (_onDamaged.empty() || skipCreatureStoryScript(_game) || !coopcontrol::mayRunReactionScripts(controlFacts(*this))) {
        return;
    }
    _game.scriptRunner().run(
        _onDamaged,
        {{script::ArgKind::Caller, Variable::ofObject(_id)},
         {script::ArgKind::LastAttacker, Variable::ofObject(getLastDamager())},
         {script::ArgKind::LastDamager, Variable::ofObject(getLastDamager())}});
}

Faction Creature::reputationFaction() const {
    return _game.party().isMember(*this) ? Faction::Player : _faction;
}

void Creature::awardKillExperience() {
    if (_practiceActor) {
        return;
    }
    // K2 behaviour (design note c11_data): a death outside the party that the player
    // faction is hostile to (reputation 10 or less) gives the party the
    // xptable award, read at the level of the party's experience.
    if (_game.party().isMember(*this)) {
        return;
    }
    int reputation = _services.game.reputes.getReputation(Faction::Player, _faction);
    if (reputation > 10) {
        return;
    }
    auto &twoDas = _services.resource.twoDas;
    int level = levelForExperience(twoDas, _game.party().xp());
    int amount = killExperience(twoDas, level, _challengeRating);
    if (amount > 0) {
        int awarded = _game.party().awardXP(amount, XPSource::Combat);
        // Floated over the body for the player to see (design note p2_ui).
        _game.floatingText().addExperience(*this, awarded);
    }
}

void Creature::runDeathScript() {
    if (_onDeath.empty() || skipCreatureStoryScript(_game)) {
        return;
    }
    _game.scriptRunner().run(
        _onDeath,
        {{script::ArgKind::Caller, Variable::ofObject(_id)},
         {script::ArgKind::LastAttacker, Variable::ofObject(getLastDamager())},
         {script::ArgKind::LastDamager, Variable::ofObject(getLastDamager())}});
}

CreatureWieldType Creature::getWieldType() const {
    auto rightWeapon = getEquippedItem(InventorySlots::rightWeapon);
    auto leftWeapon = getEquippedItem(InventorySlots::leftWeapon);

    if (rightWeapon && leftWeapon) {
        return (rightWeapon->weaponWield() == WeaponWield::BlasterPistol) ? CreatureWieldType::DualPistols : CreatureWieldType::DualSwords;
    } else if (rightWeapon) {
        switch (rightWeapon->weaponWield()) {
        case WeaponWield::SingleSword:
            return CreatureWieldType::SingleSword;
        case WeaponWield::DoubleBladedSword:
            return CreatureWieldType::DoubleBladedSword;
        case WeaponWield::BlasterPistol:
            return CreatureWieldType::BlasterPistol;
        case WeaponWield::BlasterRifle:
            return CreatureWieldType::BlasterRifle;
        case WeaponWield::HeavyWeapon:
            return CreatureWieldType::HeavyWeapon;
        case WeaponWield::StunBaton:
        default:
            return CreatureWieldType::StunBaton;
        }
    }

    if (hasEffectiveFeat(FeatType::ComplexUnarmedAnims)) {
        return CreatureWieldType::HandToHandComplex;
    }

    return CreatureWieldType::HandToHand;
}

void Creature::startTalking(const std::shared_ptr<LipAnimation> &animation) {
    if (!_talking || _lipAnimation != animation) {
        _lipAnimation = animation;
        _talking = true;
        _animDirty = true;
    }
}

void Creature::stopTalking() {
    if (_talking || _lipAnimation) {
        _lipAnimation.reset();
        _talking = false;
        _animDirty = true;
    }
}

void Creature::setObjectSeen(const std::shared_ptr<Object> &object, bool seen) {
    if (seen) {
        _perception.seen[object->id()] = object;
    } else {
        _perception.seen.erase(object->id());
    }
}

void Creature::setObjectHeard(const std::shared_ptr<Object> &object, bool heard) {
    if (heard) {
        _perception.heard[object->id()] = object;
    } else {
        _perception.heard.erase(object->id());
    }
}

void Creature::runOnNotice(const Object &object, bool heard, bool seen) {
    // Execute onNotice once to handle both "heard" and "seen" perception
    // checks. k_ai_master script checks them in sequence, and performs
    // differently when an object is just "heard" assuming that it is not
    // "seen".

    if (_onNotice.empty() || skipCreatureStoryScript(_game) || !coopcontrol::mayRunReactionScripts(controlFacts(*this))) {
        return;
    }

    _game.scriptRunner().run(
        _onNotice,
        {{script::ArgKind::Caller, Variable::ofObject(_id)},
         {script::ArgKind::LastPerceived, Variable::ofObject(object.id())},
         {script::ArgKind::LastPerceptionHeard, Variable::ofInt(heard)},
         {script::ArgKind::LastPerceptionInaudible, Variable::ofInt(!heard)},
         {script::ArgKind::LastPerceptionSeen, Variable::ofInt(seen)},
         {script::ArgKind::LastPerceptionVanished, Variable::ofInt(!seen)}});
}

void Creature::activateCombat() {
    _lightsaberIdlePowerDownPending = false;
    if (_combatState.active) {
        _combatState.shouldDeactivate = false;
        return;
    }
    _combatState.active = true;
    _combatState.shouldDeactivate = false;
    _animDirty = true;
    setLightsabersPowered(true, true);
    // Battle cry: party members 75%, others 30%; one of BattleCry1-5.
    if (!_dead) {
        int chance = _game.party().isMember(*this) ? 75 : 30;
        if (cosmeticRandomInt(0, 99) < chance) {
            auto cry = static_cast<SoundSetEntry>(static_cast<int>(SoundSetEntry::BattleCry1) + cosmeticRandomInt(0, 4));
            bark(cry, 100);
        }
    }
}

void Creature::setLightsaberPowerOverride(bool override, bool powered, bool showTransition) {
    if (!override) {
        _lightsaberPowerOverride.reset();
        return;
    }
    _lightsaberPowerOverride = powered;
    _lightsaberIdlePowerDownPending = false;
    setLightsabersPowered(powered, showTransition);
}

void Creature::setLightsabersPowered(bool powered, bool animate) {
    // A script override holds the blades in its state against every
    // game-driven change (combat start/end, drawing, idle power-down).
    if (_lightsaberPowerOverride) {
        powered = *_lightsaberPowerOverride;
    }
    // A dead creature's blades stay off (a corpse can still be the target of
    // a round that is starting, which would otherwise light them again).
    if (_dead) {
        powered = false;
    }
    _lightsabersPowered = powered;
    auto model = std::static_pointer_cast<ModelSceneNode>(_sceneNode);
    if (!model) {
        return;
    }

    if (powered) {
        updateLightsaberStow(*model, true);
    }

    const std::array<std::pair<int, std::string>, 2> weaponSlots {{
        {InventorySlots::rightWeapon, g_rightHandNode},
        {InventorySlots::leftWeapon, g_leftHandNode},
    }};
    for (auto [slot, attachment] : weaponSlots) {
        auto weapon = static_cast<ModelSceneNode *>(model->getAttachment(attachment));
        if (!weapon || weapon->model().classification() != MdlClassification::lightsaber) {
            continue;
        }

        const auto activeAnimation = weapon->activeAnimationName();
        if ((powered && (activeAnimation == "powerup" || activeAnimation == "powered")) ||
            (!powered && (activeAnimation == "powerdown" || activeAnimation == "off"))) {
            continue;
        }
        weapon->playAnimation(animate ? (powered ? "powerup" : "powerdown") : (powered ? "powered" : "off"));
        if (!animate) {
            continue;
        }
        auto item = getEquippedItem(slot);
        if (item) {
            powered ? item->powerUp(_position) : item->powerDown(_position);
        }
    }

    if (!powered && !animate) {
        updateLightsaberStow(*model, true);
    }
}

void Creature::updateLightsaberStow(bool immediate) {
    auto body = std::dynamic_pointer_cast<ModelSceneNode>(_sceneNode);
    if (!body) {
        _saberStowedRight = false;
        _saberStowedLeft = false;
        return;
    }
    updateLightsaberStow(*body, immediate);
}

void Creature::updateLightsaberStow(scene::ModelSceneNode &body, bool immediate) {
    const bool wantStow = (_modelType == ModelType::Character) &&
                          !_dead &&
                          !_sceneHideWeapons &&
                          !_lightsabersPowered &&
                          !_combatState.active &&
                          !_lightsaberIdlePowerDownPending;

    struct SlotEntry {
        int slot;
        const std::string &handBone;
        bool isLeft;
        bool &stowedFlag;
    };
    const std::array<SlotEntry, 2> entries {{
        {InventorySlots::rightWeapon, g_rightHandNode, false, _saberStowedRight},
        {InventorySlots::leftWeapon, g_leftHandNode, true, _saberStowedLeft},
    }};

    for (const auto &entry : entries) {
        auto *weapon = dynamic_cast<ModelSceneNode *>(body.getAttachment(entry.handBone));
        if (!weapon || weapon->model().classification() != MdlClassification::lightsaber) {
            entry.stowedFlag = false;
            continue;
        }
        if (!wantStow) {
            if (entry.stowedFlag || !body.isAttachmentOnBone(entry.handBone, entry.handBone)) {
                body.reparentAttachment(entry.handBone, entry.handBone, glm::mat4(1.0f));
            }
            entry.stowedFlag = false;
            continue;
        }
        const std::string anim = weapon->activeAnimationName();
        if (!immediate && anim == "powerdown" && !weapon->isAnimationFinished()) {
            continue;
        }
        if (anim != "off") {
            weapon->playAnimation("off");
        }
        auto item = getEquippedItem(entry.slot);
        const bool isDouble = item && item->weaponWield() == WeaponWield::DoubleBladedSword;
        const auto stow = scene::computeHipStowTransform(body, entry.isLeft, isDouble);
        if (stow.valid && body.reparentAttachment(entry.handBone, stow.boneName, stow.localTransform)) {
            entry.stowedFlag = true;
            _saberHipOffsetX = stow.lateralOffset;
        } else {
            entry.stowedFlag = false;
        }
    }
}

void Creature::updateLightsaberPresentationEffects(float dt) {
    const float safeDt = std::max(0.0f, dt);
    _saberClashCooldown = std::max(0.0f, _saberClashCooldown - safeDt);
    _saberScorchCooldown = std::max(0.0f, _saberScorchCooldown - safeDt);

    if (!_lightsabersPowered || _dead || _sceneHideWeapons) {
        _hasPrevSaberTip = {false, false};
        return;
    }

    const auto segs = extractCreatureSaberSegments(*this);
    if (segs.empty()) {
        _hasPrevSaberTip = {false, false};
        return;
    }

    auto &sceneGraph = _services.scene.graphs.get(_sceneName);

    // KJK-T2-3A: Intersect ignited saber blades against nearby static walls/placeables.
    for (size_t i = 0; i < segs.size() && i < 2; ++i) {
        const auto &seg = segs[i];
        const glm::vec3 tipDelta = _hasPrevSaberTip[i] ? (seg.tip - _prevSaberTip[i]) : glm::vec3(0.0f);
        const float tipMove = glm::length(tipDelta);
        _prevSaberTip[i] = seg.tip;
        _hasPrevSaberTip[i] = true;

        if (_saberScorchCooldown > 0.0f) {
            continue;
        }

        scene::Collision hit;
        bool hitWall = sceneGraph.testStaticGeometrySegment(seg.hilt, seg.tip, hit);
        if (!hitWall && tipMove >= 0.01f && tipMove < 1.5f) {
            hitWall = sceneGraph.testStaticGeometrySegment(seg.tip - tipDelta, seg.tip, hit);
        }
        if (hitWall) {
            const glm::vec3 slashDir = (tipMove >= 0.02f) ? tipDelta : (seg.tip - seg.hilt);
            sceneGraph.addSaberScorch(hit.intersection, hit.normal, slashDir, 0.24f, 0.048f);
            _saberScorchCooldown = 0.08f;
        }
    }
    if (segs.size() < 2) {
        _hasPrevSaberTip[1] = false;
    }

    // PHYS-2: Proximity clash between dueling saber combatants during active combat swings.
    if (_combatState.active && _saberClashCooldown <= 0.0f) {
        if (auto *opp = dynamic_cast<Creature *>(_combatState.attackTarget.resolve().get())) {
            if (opp->id() > id() && !opp->isDead() && opp->isInCombat() && opp->areLightsabersPowered() &&
                opp->_saberClashCooldown <= 0.0f) {
                const auto oppSegs = extractCreatureSaberSegments(*opp);
                if (!oppSegs.empty()) {
                    float minDist = std::numeric_limits<float>::max();
                    for (const auto &sa : segs) {
                        for (const auto &sb : oppSegs) {
                            minDist = std::min(minDist, closestSegmentPoints(sa.hilt, sa.tip, sb.hilt, sb.tip).distance);
                        }
                    }
                    if (minDist < 0.35f) {
                        presentSaberClashWith(opp);
                        _saberClashCooldown = 0.28f;
                        opp->_saberClashCooldown = 0.28f;
                    }
                }
            }
        }
    }
}

void Creature::updateLightsaberSoundPositions() {
    for (int slot : {InventorySlots::rightWeapon, InventorySlots::leftWeapon}) {
        auto item = getEquippedItem(slot);
        if (item) {
            item->updatePoweredSoundPosition(_position);
        }
    }
}

void Creature::flourishLightsaber() {
    setLightsabersPowered(true, true);
    if (!_combatState.active) {
        _lightsaberIdlePowerDownPending = true;
        _lightsaberIdlePowerDownTimer.reset(8.0f);
    }
    playAnimation(CombatAnimation::Draw, getWieldType());
}

void Creature::deactivateCombat(float delay) {
    if (delay <= 0.0f) {
        _lightsaberIdlePowerDownPending = false;
        _combatState.active = false;
        _combatState.shouldDeactivate = false;
        _combatState.debilitated = false;
        _animDirty = true;
        setLightsabersPowered(false, true);
    clearFormAuraVisual();
        return;
    }
    if (!_combatState.active) {
        return;
    }
    _combatState.shouldDeactivate = true;
    _combatState.deactivationTimer.reset(delay);
}

bool Creature::isTwoWeaponFighting() const {
    return static_cast<bool>(getOffhandAttackWeapon());
}

std::shared_ptr<Item> Creature::getOffhandAttackWeapon() const {
    auto main = getEquippedItem(InventorySlots::rightWeapon);
    if (!main) {
        return nullptr;
    }

    int relativeSize = static_cast<int>(main->weaponSize()) -
                       static_cast<int>(_size);
    if (relativeSize > 0) {
        return main->weaponWield() == WeaponWield::DoubleBladedSword
                   ? main
                   : nullptr;
    }

    auto offhand = getEquippedItem(InventorySlots::leftWeapon);
    if (!offhand ||
        offhand->weaponType() == WeaponType::None ||
        offhand->weaponWield() == WeaponWield::None) {
        return nullptr;
    }
    return offhand;
}

void Creature::beginCombatAttack(std::shared_ptr<Object> target, FeatType feat) {
    _combatState.attackTarget = target;
    _combatState.attackAction = ActionType::AttackObject;
    _combatState.combatFeat = feat;
}

void Creature::setAttemptedAttackTarget(uint32_t target) {
    _combatState.attemptedAttackTarget = _game.getObjectById(target);
}

void Creature::setAttemptedSpellTarget(const std::shared_ptr<Object> &target) {
    _combatState.attemptedSpellTarget = target;
}

void Creature::recordForcePowerUsed(SpellType spell) {
    _lastForcePower = static_cast<int>(spell);
    _lastForcePowerSuccess = true;
    _lastAttackAction = ActionType::CastSpell;
}

void Creature::cancelCombat() {
    _combatState.active = false;
    _combatState.shouldDeactivate = false;
    _combatState.debilitated = false;
    _combatState.attackTarget.reset();
    _combatState.attemptedAttackTarget.reset();
    _combatState.attemptedSpellTarget.reset();
    _combatState.attackAction = ActionType::QueueEmpty;
    _combatState.combatFeat = FeatType::Invalid;
    _combatState.deactivationTimer.reset(0.0f);
    _lastHostileTarget.reset();
    _lastAttackAction = ActionType::QueueEmpty;
    _lastCombatFeat = FeatType::Invalid;
    _lastForcePower = -1;
    _lastForcePowerSuccess = false;
    _surpriseAttackUsedThisCombat = false;
    _animDirty = true;
    setLightsabersPowered(false, true);
    clearFormAuraVisual();
}

void Creature::finishCombatRound() {
    if (auto target = _combatState.attackTarget.resolve()) {
        _lastHostileTarget = target;
    } else {
        _lastHostileTarget.reset();
    }
    _lastAttackAction = _combatState.attackAction;
    if (_combatState.combatFeat != FeatType::Invalid) {
        _lastCombatFeat = _combatState.combatFeat;
    }
}

void Creature::adjustModifiedAttacks(int amount) {
    _modifiedAttacks = std::clamp(_modifiedAttacks + amount, 0, 2);
}

void Creature::onEffectsCleared() {
    _modifiedAttacks = 0;
    _assuredHit = false;
}

bool Creature::applyAssuredHit() {
    if (_assuredHit) {
        return false;
    }
    _assuredHit = true;
    return true;
}

Alignment Creature::alignment() const {
    if (_goodEvil <= 40) {
        return Alignment::DarkSide;
    }
    if (_goodEvil >= 60) {
        return Alignment::LightSide;
    }
    return Alignment::Neutral;
}

bool Creature::hasEffectImmunity(
    ImmunityType immunityType, const Creature *creator) const {
    std::optional<bool> craftedCounts; // worked out only when a crafted ward is met
    for (const EffectInstance *appliedPtr : flatEffects()) {
        const EffectInstance &applied = *appliedPtr;
        if (!applied.hasLiveRuntimeSource()) {
            continue;
        }
        if (applied.type() == EffectType::Immunity &&
            applied.integerParameter(0) == static_cast<int>(immunityType) &&
            applied.appliesVersus(creator)) {
            // GEARCHECK-1: a crafted item's immunity counts only if it is one
            // of the two crafted kinds that are active.
            if (applied.durationType() == DurationType::Equipped) {
                auto item = std::dynamic_pointer_cast<Item>(applied.boundCreator());
                if (item && item->hasCraftMetadata() && !isCreatureNaturalItem(*this, item.get())) {
                    if (!craftedCounts) {
                        auto active = craftedImmunities();
                        craftedCounts = std::find(active.begin(), active.end(), immunityType) != active.end();
                    }
                    if (!*craftedCounts) {
                        continue;
                    }
                }
            }
            return true;
        }
    }
    return false;
}

int Creature::gearCheckForceResistance() const {
    int best = 0;
    int decrease = 0;
    for (const EffectInstance &applied : effects()) {
        if (!applied.hasLiveRuntimeSource()) {
            continue;
        }
        bool retail = false;
        if (applied.durationType() == DurationType::Equipped) {
            auto item = std::dynamic_pointer_cast<Item>(applied.boundCreator());
            retail = item && !item->hasCraftMetadata();
        }
        forEachPayload(applied.effect, applied.id, [&](Effect &payload) {
            if (auto *increase = dynamic_cast<ForceResistanceIncreaseEffect *>(&payload)) {
                if (!retail) {
                    best = std::max(best, increase->value());
                }
            } else if (auto *lower = dynamic_cast<ForceResistanceDecreaseEffect *>(&payload)) {
                decrease += std::max(0, lower->value());
            }
        });
    }
    return std::max(0, best - decrease);
}

int Creature::gearCheckDamageResistance(DamageType damageType, bool retail) const {
    int best = 0;
    for (const EffectInstance *appliedPtr : flatEffects()) {
        const EffectInstance &applied = *appliedPtr;
        if (!applied.hasLiveRuntimeSource() || applied.type() != EffectType::DamageResistance ||
            !damageTypeMatches(applied.integerParameter(0), static_cast<int>(damageType))) {
            continue;
        }
        if (!retail && applied.durationType() == DurationType::Equipped) {
            auto item = std::dynamic_pointer_cast<Item>(applied.boundCreator());
            if (item && !item->hasCraftMetadata()) {
                continue;
            }
        }
        best = std::max(best, applied.integerParameter(1));
    }
    return best;
}

bool Creature::passesGearCheck(ImmunityType immunityType) const {
    std::optional<bool> craftedCounts;
    for (const EffectInstance *appliedPtr : flatEffects()) {
        const EffectInstance &applied = *appliedPtr;
        if (!applied.hasLiveRuntimeSource() || applied.type() != EffectType::Immunity ||
            applied.integerParameter(0) != static_cast<int>(immunityType) || !applied.appliesVersus(nullptr)) {
            continue;
        }
        if (applied.durationType() == DurationType::Equipped) {
            if (auto item = std::dynamic_pointer_cast<Item>(applied.boundCreator())) {
                if (!item->hasCraftMetadata()) {
                    continue; // a retail, vendor or dropped item never passes
                }
                if (!craftedCounts) {
                    auto active = craftedImmunities();
                    craftedCounts = std::find(active.begin(), active.end(), immunityType) != active.end();
                }
                if (!*craftedCounts) {
                    continue; // a dormant crafted ward (past the two-kind cap)
                }
            }
        }
        return true;
    }
    return false;
}

std::vector<ImmunityType> Creature::craftedImmunities(std::vector<ImmunityType> *dormant) const {
    std::vector<std::vector<int>> perItem;
    std::set<const Item *> seen;
    for (const auto &[slot, item] : _equipment) {
        if (!item || isCreatureNaturalSlot(slot) || isCreatureNaturalItem(*this, item.get()) ||
            !seen.insert(item.get()).second || !item->hasCraftMetadata() ||
            !equippedItemPropertiesAreActive(slot)) {
            continue;
        }
        std::vector<int> kinds;
        for (const Item::PropertyEntry &property : item->properties()) {
            if (item->isPropertyActive(property) &&
                static_cast<ItemProperty>(property.propertyName) == ItemProperty::Immunity) {
                kinds.push_back(static_cast<int>(property.subtype));
            }
        }
        if (!kinds.empty()) {
            perItem.push_back(std::move(kinds));
        }
    }
    std::vector<int> dormantKinds;
    auto activeKinds = gearcheck::selectCraftedImmunities(perItem, gearcheck::kMaxCraftedImmunities,
                                                          dormant ? &dormantKinds : nullptr);
    std::vector<ImmunityType> active;
    for (int kind : activeKinds) {
        active.push_back(static_cast<ImmunityType>(kind));
    }
    if (dormant) {
        for (int kind : dormantKinds) {
            dormant->push_back(static_cast<ImmunityType>(kind));
        }
    }
    return active;
}

int Creature::getAbilityEffectModifier(Ability ability) const {
    static constexpr int kMaximumAbilityEffectModifier = 30;
    EffectModifierReducer reducer;
    int subtype = static_cast<int>(ability);

    for (const EffectInstance *appliedPtr : flatEffects()) {
        const EffectInstance &applied = *appliedPtr;
        if (!applied.hasLiveRuntimeSource()) {
            continue;
        }
        if (applied.integerParameter(0, -1) != subtype) {
            continue;
        }
        int amount = applied.integerParameter(1);
        switch (applied.type()) {
        case EffectType::AbilityIncrease:
            reducer.addIncrease(getEffectSourceKey(applied), subtype, amount);
            break;
        case EffectType::AbilityDecrease:
            reducer.addDecrease(getEffectSourceKey(applied), subtype, amount);
            break;
        default:
            break;
        }
    }
    return reducer.totalIncrease(kMaximumAbilityEffectModifier) -
           reducer.totalDecrease(kMaximumAbilityEffectModifier);
}

int Creature::getEffectiveAbilityScore(Ability ability) const {
    int speciesBonus = 0;
    if (const auto *traits = activeSpeciesTraits()) {
        std::array<int, 6> baseScores {};
        for (int i = 0; i < 6; ++i) {
            baseScores[static_cast<size_t>(i)] = _attributes.getAbilityScore(static_cast<Ability>(i));
        }
        speciesBonus = speciesAbilityBonusFor(*traits, baseScores, ability);
    }
    return std::max(
        3,
        _attributes.getAbilityScore(ability) +
            speciesBonus +
            getAbilityEffectModifier(ability));
}

int Creature::getEffectiveAbilityModifier(Ability ability) const {
    int score = getEffectiveAbilityScore(ability);
    return score >= 10 ? (score - 10) / 2 : (score - 11) / 2;
}

bool Creature::hasEffectiveFeat(FeatType feat) const {
    if (_attributes.hasFeat(feat)) {
        return true;
    }
    if (const auto *traits = activeSpeciesTraits();
        traits && speciesHasProficiencyFeat(*traits, feat)) {
        return true;
    }
    return std::any_of(
        effects().begin(), effects().end(),
        [feat](const EffectInstance &effect) {
            return effect.hasLiveRuntimeSource() &&
                   effect.type() == EffectType::BonusFeat &&
                   effect.integerParameter(0, static_cast<int>(FeatType::Invalid)) ==
                       static_cast<int>(feat);
        });
}

void Creature::appendEquippedItemEffects(
    std::deque<EffectInstance> &effects,
    int slot,
    const std::shared_ptr<Item> &item) const {
    if (!item || !equippedItemPropertiesAreActive(slot)) {
        return;
    }

    auto append = [&](std::shared_ptr<Effect> effect) {
        if (!effect) {
            return;
        }
        effect->setSaveFacingCreator(item);
        EffectInstance instance = effect->saveFacingInstance();
        instance.effect = std::move(effect);
        instance.id = _game.allocateEffectId();
        instance.subType = static_cast<uint16_t>(
            (instance.subType & ~static_cast<uint16_t>(0x7)) |
            static_cast<uint16_t>(DurationType::Equipped));
        instance.creatorId = item->id();
        instance.exposed = 1;
        effects.push_back(std::move(instance));
    };

    for (const Item::PropertyEntry &property : item->properties()) {
        if (!item->isPropertyActive(property)) {
            continue;
        }
        switch (static_cast<ItemProperty>(property.propertyName)) {
        case ItemProperty::AbilityBonus: {
            int amount = getItemPropertyValue(
                _services, property, "value", 0);
            if (amount > 0) {
                append(_game.newEffect<AbilityIncreaseEffect>(
                    static_cast<Ability>(property.subtype), amount));
            }
            break;
        }
        case ItemProperty::DecreasedAbilityScore: {
            // The cost table (iprp_neg10cost) holds the decrease as a negative value.
            int amount = std::abs(getItemPropertyValue(
                _services, property, "value", 0));
            if (amount > 0) {
                append(_game.newEffect<AbilityDecreaseEffect>(
                    static_cast<Ability>(property.subtype), amount));
            }
            break;
        }
        case ItemProperty::BonusFeat:
            append(_game.newEffect<BonusFeatEffect>(
                static_cast<FeatType>(property.subtype)));
            break;
        case ItemProperty::SkillBonus: {
            int amount = property.costTable > 0
                             ? getItemPropertyValue(_services, property, "value", 0)
                             : static_cast<int>(property.costValue);
            if (amount > 0) {
                append(_game.newEffect<SkillIncreaseEffect>(
                    static_cast<SkillType>(property.subtype), amount));
            }
            break;
        }
        case ItemProperty::DecreasedSkillModifier: {
            int amount = std::abs(property.costTable > 0
                                      ? getItemPropertyValue(_services, property, "value", 0)
                                      : static_cast<int>(property.costValue));
            if (amount > 0) {
                append(_game.newEffect<SkillDecreaseEffect>(
                    static_cast<SkillType>(property.subtype), amount));
            }
            break;
        }
        case ItemProperty::BlasterBoltDeflectIncrease: {
            int amount = property.costTable > 0
                             ? getItemPropertyValue(_services, property, "value", 0)
                             : static_cast<int>(property.costValue);
            if (amount > 0) {
                append(_game.newEffect<BlasterDeflectionIncreaseEffect>(amount));
            }
            break;
        }
        case ItemProperty::BlasterBoltDeflectDecrease: {
            int amount = std::abs(property.costTable > 0
                                      ? getItemPropertyValue(_services, property, "value", 0)
                                      : static_cast<int>(property.costValue));
            if (amount > 0) {
                append(_game.newEffect<BlasterDeflectionDecreaseEffect>(amount));
            }
            break;
        }
        case ItemProperty::ImprovedForceResistance: {
            int amount = property.costTable > 0
                             ? getItemPropertyValue(_services, property, "value", 0)
                             : static_cast<int>(property.costValue);
            if (amount > 0) {
                append(_game.newEffect<ForceResistanceIncreaseEffect>(amount));
            }
            break;
        }
        case ItemProperty::Immunity:
            append(_game.newEffect<ImmunityEffect>(
                static_cast<ImmunityType>(property.subtype)));
            break;
        case ItemProperty::ImmunityDamageType: {
            int amount = getItemPropertyValue(
                _services, property, "value", 0);
            if (amount > 0) {
                append(_game.newEffect<DamageImmunityIncreaseEffect>(
                    getItemPropertyDamageType(_services, property.subtype),
                    amount));
            }
            break;
        }
        case ItemProperty::DamageVulnerability: {
            if (plotFlag()) {
                break;
            }
            int amount = getCostTableValue(
                _services,
                kVulnerabilityCostTable,
                property.costValue,
                "value",
                0);
            if (amount > 0) {
                append(_game.newEffect<DamageImmunityDecreaseEffect>(
                    getItemPropertyDamageType(_services, property.subtype),
                    amount));
            }
            break;
        }
        case ItemProperty::DamageResistance: {
            int amount = getCostTableValue(
                _services,
                kResistanceCostTable,
                property.costValue,
                "amount",
                0);
            if (amount > 0) {
                append(_game.newEffect<DamageResistanceEffect>(
                    getItemPropertyDamageType(_services, property.subtype),
                    amount,
                    0));
            }
            break;
        }
        case ItemProperty::DamageReduction: {
            int amount = getCostTableValue(
                _services,
                kReductionCostTable,
                property.costValue,
                "amount",
                0);
            if (amount > 0) {
                append(_game.newEffect<DamageReductionEffect>(
                    amount,
                    getDamageReductionPower(_services, property.subtype),
                    0));
            }
            break;
        }
        case ItemProperty::TrueSeeing:
            append(_game.newEffect<TrueSeeingEffect>());
            break;
        default:
            break;
        }
    }
}

std::deque<EffectInstance> Creature::effectsWithoutEquippedSource(
    const Item *source) const {
    std::deque<EffectInstance> result;
    for (const EffectInstance &effect : effects()) {
        auto creator = effect.boundCreator();
        if (source && effect.durationType() == DurationType::Equipped &&
            creator.get() == source) {
            continue;
        }
        result.push_back(effect);
    }
    return result;
}

void Creature::syncUnarmouredImplantProperties() {
    const bool bodyFilled = getEquippedItem(InventorySlots::body) != nullptr;
    for (const auto &[slot, item] : _equipment) {
        (void)slot;
        if (item) {
            item->setUnarmouredSuppressed(item->isUnarmouredOnly() && bodyFilled);
        }
    }
}

void Creature::recomputeCraftedSetBonuses() {
    _craftedSetSaveBonus = 0;
    _craftedSetDefenseBonus = 0;
    _craftedSetRegenBonus = 0;
    _craftedSet2pcId = 0;
    _craftedSet4pcId = 0;

    std::array<int, Item::kMaxCraftedSetId + 1> counts {};
    std::set<const Item *> seenPtrs;
    std::set<std::string> seenCraftIds;

    for (const auto &[slot, item] : _equipment) {
        if (!item || !equippedItemPropertiesAreActive(slot)) {
            continue;
        }
        if (!seenPtrs.insert(item.get()).second) {
            continue;
        }
        const uint8_t setId = item->craftSetId();
        if (setId == 0 || setId > Item::kMaxCraftedSetId) {
            continue;
        }
        if (item->isAttenuated()) {
            continue;
        }
        std::string cid = boost::to_lower_copy(boost::trim_copy(item->craftId()));
        if (!cid.empty() && !seenCraftIds.insert(std::move(cid)).second) {
            continue;
        }
        ++counts[setId];
    }

    for (uint8_t setId = 1; setId <= Item::kMaxCraftedSetId; ++setId) {
        const int cnt = counts[setId];
        if (cnt >= 2) {
            _craftedSetSaveBonus = std::max(_craftedSetSaveBonus, 1);
            if (_craftedSet2pcId == 0) {
                _craftedSet2pcId = setId;
            }
        }
        if (cnt >= 4) {
            if (_craftedSet4pcId == 0) {
                _craftedSet4pcId = setId;
            }
            if (Item::craftedSetGrantsDefense4pc(setId)) {
                _craftedSetDefenseBonus = std::max(_craftedSetDefenseBonus, 2);
            }
            if (Item::craftedSetGrantsRegen4pc(setId)) {
                _craftedSetRegenBonus = std::max(_craftedSetRegenBonus, 1);
            }
        }
    }
}

void Creature::refreshEquippedItems() {
    syncUnarmouredImplantProperties();
    recomputeCraftedSetBonuses();
    replaceEffectState(rebuildEquippedItemEffects(_equipment));
    refreshItemAttributes();
    updateEquipmentPresentation();
}

std::deque<EffectInstance> Creature::rebuildEquippedItemEffects(
    const std::map<int, std::shared_ptr<Item>> &equipment) const {
    std::deque<EffectInstance> result;
    for (const EffectInstance &effect : effects()) {
        if (effect.durationType() != DurationType::Equipped) {
            result.push_back(effect);
        }
    }
    std::set<const Item *> seen;
    for (const auto &[slot, item] : equipment) {
        if (item && seen.insert(item.get()).second) {
            appendEquippedItemEffects(result, slot, item);
        }
    }
    return result;
}

bool Creature::usesFinesseForWeapon(const Item *weapon) const {
    if (!weapon || weapon->isRanged()) {
        return false;
    }
    int strengthModifier = getEffectiveAbilityModifier(Ability::Strength);
    int dexterityModifier = getEffectiveAbilityModifier(Ability::Dexterity);
    if (dexterityModifier <= strengthModifier) {
        return false;
    }
    bool finesse = !_game.isTSL() && weapon->isLightsaber();
    if (weapon->isLightsaber() &&
        hasEffectiveFeat(FeatType::FinesseLightsabers)) {
        finesse = true;
    }
    switch (weapon->weaponWield()) {
    case WeaponWield::StunBaton:
    case WeaponWield::SingleSword:
        finesse = finesse ||
                  hasEffectiveFeat(FeatType::FinesseMeleeWeapons) ||
                  (hasEffectiveFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneBlindingAgility)) &&
                   !isTwoHandedMeleeWeapon(weapon));
        break;
    case WeaponWield::DoubleBladedSword:
        finesse = finesse ||
                  hasEffectiveFeat(FeatType::FinesseMeleeWeapons);
        break;
    default:
        break;
    }
    return finesse;
}

AttackBonusBreakdown Creature::getAttackBonusBreakdown(
    const Creature *target,
    const Item *weapon,
    bool offHand) const {

    AttackBonusBreakdown result;

    int strengthModifier = getEffectiveAbilityModifier(Ability::Strength);
    int dexterityModifier = getEffectiveAbilityModifier(Ability::Dexterity);

    if ((weapon && weapon->isRanged()) || usesFinesseForWeapon(weapon)) {
        result.dexterityModifier = dexterityModifier;
    } else if (!weapon) {
        const auto *traits = activeSpeciesTraits();
        if (traits && traits->unarmedFinesse && dexterityModifier > strengthModifier) {
            result.dexterityModifier = dexterityModifier;
        } else {
            result.strengthModifier = strengthModifier;
        }
    } else {
        result.strengthModifier = strengthModifier;
    }

    int modifierBonus = 0;
    int modifierPenalty = 0;
    EffectModifierReducer miscModifierReducer;

    for (const EffectInstance *appliedPtr : flatEffects()) {
        const EffectInstance &applied = *appliedPtr;
        if (!applied.hasLiveRuntimeSource()) {
            continue;
        }
        if (!applied.appliesVersus(target)) {
            continue;
        }
        auto modifierType = static_cast<AttackBonus>(
            applied.integerParameter(1));
        switch (applied.type()) {
        case EffectType::AttackIncrease: {
            int bonus = applied.integerParameter(0);
            if (bonus > 0 &&
                attackModifierApplies(modifierType, weapon, offHand)) {
                if (modifierType == AttackBonus::Misc) {
                    miscModifierReducer.addIncrease(
                        getEffectSourceKey(applied),
                        static_cast<int>(AttackBonus::Misc),
                        bonus);
                } else {
                    modifierBonus += bonus;
                }
            }
            break;
        }
        case EffectType::AttackDecrease: {
            int penalty = applied.integerParameter(0);
            if (penalty > 0 &&
                attackModifierApplies(modifierType, weapon, offHand)) {
                if (modifierType == AttackBonus::Misc) {
                    miscModifierReducer.addDecrease(
                        getEffectSourceKey(applied),
                        static_cast<int>(AttackBonus::Misc),
                        penalty);
                } else {
                    modifierPenalty += penalty;
                }
            }
            break;
        }
        default:
            break;
        }
    }

    modifierBonus += miscModifierReducer.totalIncrease(20);
    modifierPenalty += miscModifierReducer.totalDecrease(20);
    if (isEntangled()) {
        modifierPenalty += 2; // EffectEntangle: -2 to all attacks
    }

    for (const auto &[slot, item] : _equipment) {
        if (!item || !equippedItemAppliesToAttack(slot, *item, weapon, offHand)) {
            continue;
        }

        int itemBonus = 0;
        int itemPenalty = 0;
        for (const auto &property : item->properties()) {
            if (!item->isPropertyActive(property)) {
                continue;
            }

            int modifier = 0;
            auto propertyType = static_cast<ItemProperty>(property.propertyName);
            switch (propertyType) {
            case ItemProperty::EnhancementBonus:
            case ItemProperty::EnhancementBonusVsAlignmentGroup:
            case ItemProperty::EnhancementBonusVsRacialGroup:
            case ItemProperty::AttackBonus:
            case ItemProperty::AttackBonusVsAlignmentGroup:
            case ItemProperty::AttackBonusVsRacialGroup: {
                if (!attackPropertyApplies(
                        propertyType,
                        property.subtype,
                        target)) {
                    continue;
                }
                int value = getCostTableValue(
                    _services,
                    kMeleeCostTable,
                    property.costValue,
                    "value",
                    0);
                if (value <= 0) {
                    continue;
                }
                modifier = value;
                break;
            }
            case ItemProperty::AttackPenalty:
            case ItemProperty::DecreasedAttackModifier: {
                int value = getCostTableValue(
                    _services,
                    kDecreaseCostTable,
                    property.costValue,
                    "value",
                    0);
                if (value >= 0) {
                    continue;
                }
                modifier = value;
                break;
            }
            default:
                continue;
            }

            if (isHandSpecificAttackModifierSlot(slot)) {
                addAttackModifier(modifier, modifierBonus, modifierPenalty);
            } else if (modifier > 0) {
                itemBonus = std::max(itemBonus, modifier);
            } else {
                itemPenalty = std::max(itemPenalty, -modifier);
            }
        }
        modifierBonus += itemBonus;
        modifierPenalty += itemPenalty;
    }

    result.effectBonus = std::min(modifierBonus, 20) -
                         std::min(modifierPenalty, 20) +
                         _mmoAttackBonus;

    if (weapon &&
        weapon->weaponFocusFeat() != FeatType::Invalid &&
        hasEffectiveFeat(weapon->weaponFocusFeat())) {
        result.weaponFocusBonus = 1;
    }

    if (target) {
        getSituationalAttackBonuses(
            *this,
            *target,
            weapon,
            result.closeProximityRangedBonus,
            result.meleeOnRangedBonus);
    }

    int twoWeaponPenalty = getTwoWeaponAttackPenalty(
        weapon,
        offHand,
        &result.smallOffhandBonus);
    result.dualWieldPenalty = -twoWeaponPenalty - result.smallOffhandBonus;

    if (!offHand) {
        result.duelingBonus = getDuelingBonus();
        switch (result.duelingBonus) {
        case 3:
            result.duelingFeat = FeatType::MasterDueling;
            break;
        case 2:
            result.duelingFeat = FeatType::ImprovedDueling;
            break;
        case 1:
            result.duelingFeat = FeatType::Dueling;
            break;
        default:
            break;
        }
    }

    result.k2FeatBonus = getK2FeatAttackBonus(target, weapon, offHand);

    result.baseAttackBonus = _attributes.getAggregateAttackBonus();
    return result;
}

// K2 feats merged into K1's feat table (design note k2_merge, "Feat
// effects"): only creatures that own them get anything.
int Creature::getK2FeatAttackBonus(const Creature *target, const Item *weapon, bool offHand) const {
    auto hasFeat = [this](FeatType feat) { return hasEffectiveFeat(feat); };
    int result = 0;
    if (weapon && weapon->isRanged()) {
        result += k2feats::targetingAttackBonus(hasFeat);
        if (target && getSquareDistanceTo(*target) <= k2feats::kCloseCombatRange * k2feats::kCloseCombatRange) {
            result += k2feats::closeCombatAttackBonus(hasFeat);
        }
    }
    if (weapon && weapon->isLightsaber()) {
        result += k2feats::superiorLightsaberFocusBonus(hasFeat);
        // K2 lightsaber forms.
        bool targetSaber = target && target->wieldsLightsaber();
        result += forms::attackModifier(saberFormInEffect(), targetSaber);
    }
    if (weapon && isTwoWeaponFighting()) {
        result += k2feats::superiorTwoWeaponBonus(hasFeat, offHand);
    }
    if (target) {
        int dualStrike = k2feats::dualStrikeAttackBonus(hasFeat);
        if (dualStrike > 0 && _game.party().isMember(*this)) {
            for (const auto &member : _game.party().members()) {
                if (!member.creature || member.creature.get() == this) {
                    continue;
                }
                auto memberTarget = member.creature->getAttackTarget();
                if (memberTarget && memberTarget.get() == target) {
                    result += dualStrike;
                    break;
                }
            }
        }
    }
    return result;
}

int Creature::getAttackBonus(bool offHand) const {
    auto weapon = offHand
                      ? getOffhandAttackWeapon()
                      : getEquippedItem(InventorySlots::rightWeapon);
    return getAttackBonusBreakdown(nullptr, weapon.get(), offHand).total();
}

int Creature::getDefense(const Creature *attacker, int damageFlags) const {
    int dexterityModifier = getEffectiveAbilityModifier(Ability::Dexterity);
    const int uncappedDexModifier = dexterityModifier;
    int naturalDexModifier = dexterityModifier;
    auto armor = getEquippedItem(InventorySlots::body);
    int armorDefense = armor ? armor->baseDefense() : 0;

    if (isDebilitated()) {
        dexterityModifier = std::min(dexterityModifier, 0);
        naturalDexModifier = std::min(uncappedDexModifier, 0);
    } else if (armorDefense > 0 && armor->isBodyModel() && armor->maxDexterityBonus() >= 0) {
        // Only armour drawn as the body model with an armour class limits Dexterity.
        dexterityModifier = std::min(
            dexterityModifier,
            armor->maxDexterityBonus());
    }

    std::array<int, kACBonusTypeCount> modifierBonuses {};
    std::array<int, kACBonusTypeCount> modifierPenalties {};
    EffectModifierReducer dodgeEffects;

    for (const EffectInstance *appliedPtr : flatEffects()) {
        const EffectInstance &applied = *appliedPtr;
        if (!applied.hasLiveRuntimeSource()) {
            continue;
        }
        if (!applied.appliesVersus(attacker)) {
            continue;
        }
        switch (applied.type()) {
        case EffectType::ACIncrease: {
            int effectDamageType = applied.integerParameter(5, kAllDamageTypeFlags);
            if (damageTypeMatches(effectDamageType, damageFlags)) {
                auto bonusType = static_cast<ACBonus>(applied.integerParameter(0));
                if (bonusType == ACBonus::Dodge) {
                    // The one AC type that adds up: but not one spell with itself.
                    dodgeEffects.addIncrease(getEffectSourceKey(applied), 0, applied.integerParameter(1));
                } else {
                    addDefenseModifier(applied.integerParameter(1), bonusType, modifierBonuses);
                }
            }
            break;
        }
        case EffectType::ACDecrease: {
            int effectDamageType = applied.integerParameter(5, kAllDamageTypeFlags);
            if (damageTypeMatches(effectDamageType, damageFlags)) {
                auto bonusType = static_cast<ACBonus>(applied.integerParameter(0));
                if (bonusType == ACBonus::Dodge) {
                    dodgeEffects.addDecrease(getEffectSourceKey(applied), 0, applied.integerParameter(1));
                } else {
                    addDefenseModifier(applied.integerParameter(1), bonusType, modifierPenalties);
                }
            }
            break;
        }
        default:
            break;
        }
    }
    {
        constexpr int kUncapped = std::numeric_limits<int>::max() / 2;
        auto dodge = static_cast<int>(ACBonus::Dodge);
        modifierBonuses[dodge] += dodgeEffects.totalIncrease(kUncapped);
        modifierPenalties[dodge] += dodgeEffects.totalDecrease(kUncapped);
    }
    if (isEntangled()) {
        // EffectEntangle: -4 AC.
        addDefenseModifier(4, ACBonus::Dodge, modifierPenalties);
    }

    for (const auto &[slot, item] : _equipment) {
        if (!item || !equippedItemPropertiesAreActive(slot)) {
            continue;
        }

        for (const auto &property : item->properties()) {
            if (!item->isPropertyActive(property)) {
                continue;
            }

            auto propertyType = static_cast<ItemProperty>(property.propertyName);
            switch (propertyType) {
            case ItemProperty::AcBonus:
                if (item->isUnarmouredOnly() && getEquippedItem(InventorySlots::body) != nullptr) {
                    continue;
                }
                [[fallthrough]];
            case ItemProperty::AcBonusVsAlignmentGroup:
            case ItemProperty::AcBonusVsDamageType:
            case ItemProperty::AcBonusVsRacialGroup: {
                if (!defensePropertyApplies(
                        propertyType,
                        property.subtype,
                        attacker,
                        damageFlags)) {
                    continue;
                }
                int value = getCostTableValue(
                    _services,
                    kBonusCostTable,
                    property.costValue,
                    "value",
                    0);
                ACBonus bonusType = item->acBonusType();
                if (bonusType == ACBonus::Invalid && item->hasCraftMetadata()) {
                    bonusType = ACBonus::Dodge;
                }
                addDefenseModifier(
                    value,
                    bonusType,
                    modifierBonuses);
                break;
            }
            case ItemProperty::DecreasedAc: {
                int value = getCostTableValue(
                    _services,
                    kDecreaseCostTable,
                    property.costValue,
                    "value",
                    0);
                addDefenseModifier(
                    -value,
                    static_cast<ACBonus>(property.subtype),
                    modifierPenalties);
                break;
            }
            default:
                break;
            }
        }
    }

    int defenseModifier = getDefenseModifier(
        modifierBonuses,
        modifierPenalties);
    if (attacker) {
        int dodgeModifier = std::min(
            modifierBonuses[static_cast<int>(ACBonus::Dodge)] -
                modifierPenalties[static_cast<int>(ACBonus::Dodge)],
            kMaximumDodgeBonus);
        bool invisible = attacker->isInvisibleTo(*this);
        bool seen = _perception.sees(attacker->id());
        if (invisible) {
            defenseModifier -= dodgeModifier;
            dexterityModifier = std::min(dexterityModifier, 0);
            naturalDexModifier = std::min(naturalDexModifier, 0);
        } else if (!seen) {
            defenseModifier -= dodgeModifier;
            dexterityModifier = 0;
            naturalDexModifier = 0;
        }
    }

    int naturalArmorDelta = 0;
    if (const auto *traits = activeSpeciesTraits();
        traits && traits->naturalArmorBase > 0 && isWearingLightOrNoArmor()) {
        const int armoredBaseline = 10 + armorDefense + dexterityModifier;
        const int naturalBaseline = traits->naturalArmorBase + naturalDexModifier;
        if (naturalBaseline > armoredBaseline) {
            naturalArmorDelta = naturalBaseline - armoredBaseline;
        }
    }

    int defense = 10 +
                  _attributes.getAggregateDefenseBonus() +
                  armorDefense +
                  _naturalAC +
                  dexterityModifier +
                  naturalArmorDelta +
                  defenseModifier +
                  getDuelingBonus() +
                  _mmoDefenseBonus +
                  _craftedSetDefenseBonus +
                  equilibriumMarkBonus(attacker) +
                  reactiveArmorBonus(attacker);

    // K2 lightsaber forms: the "current target" is the creature this one is
    // attacking (or trying to).
    if (int form = saberFormInEffect(); form != 0) {
        bool currentTarget = false;
        if (attacker) {
            auto target = getAttackTarget();
            currentTarget = (target && target.get() == attacker) ||
                            getAttemptedAttackTarget() == attacker->id();
        }
        defense += forms::defenseModifier(form, currentTarget);
    }

    return defense - (isDebilitated() ? 4 : 0) - _sunderPenalty;
}

int Creature::getDefense() const {
    return getDefense(nullptr, 0);
}

int Creature::getSavingThrow(int savingThrow, SavingThrowType savingThrowType) const {
    return savingThrowTotal(savingThrow, savingThrowType, false);
}

int Creature::gearCheckSavingThrow(int savingThrow) const {
    return savingThrowTotal(savingThrow, SavingThrowType::All, true);
}

int Creature::savingThrowTotal(int savingThrow, SavingThrowType savingThrowType, bool craftedItemsOnly) const {
    // Effects from one spell cast on this creature again do not add up; those
    // of different spells, items and scripts do.
    auto isBmOrValorSpellId = [&](uint32_t spellId) -> bool {
        if (spellId == static_cast<uint32_t>(SpellType::BattleMeditation) ||
            spellId == static_cast<uint32_t>(SpellType::BattleMeditationPC) ||
            spellId == static_cast<uint32_t>(SpellType::ImprovedBattleMeditationPC) ||
            spellId == static_cast<uint32_t>(SpellType::MasterBattleMeditationPC) ||
            spellId == static_cast<uint32_t>(SpellType::ForceMind) ||
            spellId == static_cast<uint32_t>(SpellType::KnightMind) ||
            spellId == static_cast<uint32_t>(SpellType::MindMastery)) {
            return true;
        }
        if (auto *merge = _services.resource.k2Merge) {
            for (int k2Row : {138, 139, 140}) {
                int mapped = merge->mapK2Row("spells", k2Row);
                if (mapped >= 0 && spellId == static_cast<uint32_t>(mapped)) {
                    return true;
                }
            }
        }
        return false;
    };
    EffectModifierReducer effectModifiers;
    EffectModifierReducer bmValorModifiers;
    for (const EffectInstance *appliedPtr : flatEffects()) {
        const EffectInstance &applied = *appliedPtr;
        if (!applied.hasLiveRuntimeSource()) {
            continue;
        }
        if (craftedItemsOnly && applied.durationType() == DurationType::Equipped) {
            auto item = std::dynamic_pointer_cast<Item>(applied.boundCreator());
            if (item && !item->hasCraftMetadata()) {
                continue; // GEARCHECK-1: a retail item's save effect does not count
            }
        }
        switch (applied.type()) {
        case EffectType::SavingThrowIncrease: {
            if (savingThrowModifierApplies(
                    applied.integerParameter(1),
                    static_cast<SavingThrowType>(applied.integerParameter(2)),
                    savingThrow,
                    savingThrowType)) {
                auto &targetReducer = isBmOrValorSpellId(applied.spellId) ? bmValorModifiers : effectModifiers;
                targetReducer.addIncrease(
                    getEffectSourceKey(applied), applied.integerParameter(1), applied.integerParameter(0));
            }
            break;
        }
        case EffectType::SavingThrowDecrease: {
            if (savingThrowModifierApplies(
                    applied.integerParameter(1),
                    static_cast<SavingThrowType>(applied.integerParameter(2)),
                    savingThrow,
                    savingThrowType)) {
                effectModifiers.addDecrease(
                    getEffectSourceKey(applied), applied.integerParameter(1), applied.integerParameter(0));
            }
            break;
        }
        default:
            break;
        }
    }
    constexpr int kUncapped = std::numeric_limits<int>::max() / 2;
    const int bmOrPresenceBonus = std::max(bmValorModifiers.totalIncrease(kUncapped), auraPresenceBonus());
    int modifier = effectModifiers.totalIncrease(kUncapped) + bmOrPresenceBonus - effectModifiers.totalDecrease(kUncapped);

    for (const auto &[slot, item] : _equipment) {
        if (!item || !equippedItemPropertiesAreActive(slot)) {
            continue;
        }
        if (craftedItemsOnly && !item->hasCraftMetadata()) {
            continue; // GEARCHECK-1: a retail item's save properties do not count
        }

        int itemBonus = 0;
        int itemPenalty = 0;
        for (const auto &property : item->properties()) {
            if (!item->isPropertyActive(property)) {
                continue;
            }

            auto propertyType = static_cast<ItemProperty>(property.propertyName);
            if (!savingThrowPropertyApplies(
                    propertyType,
                    property.subtype,
                    savingThrow,
                    savingThrowType)) {
                continue;
            }

            switch (propertyType) {
            case ItemProperty::ImprovedSavingThrow:
            case ItemProperty::ImprovedSavingThrowSpecific: {
                int value = getCostTableValue(
                    _services,
                    kBonusCostTable,
                    property.costValue,
                    "value",
                    0);
                itemBonus = std::max(itemBonus, value);
                break;
            }
            case ItemProperty::DecreasedSavingThrows:
            case ItemProperty::DecreasedSavingThrowsSpecific: {
                int value = getCostTableValue(
                    _services,
                    kDecreaseCostTable,
                    property.costValue,
                    "value",
                    0);
                itemPenalty = std::max(itemPenalty, -value);
                break;
            }
            default:
                break;
            }
        }
        modifier += itemBonus - itemPenalty;
    }
    modifier = std::min(modifier, kMaximumSavingThrowModifier);

    int conditioningBonus = 0;
    if (hasEffectiveFeat(FeatType::LightningReflexes)) {
        conditioningBonus = 3;
    } else if (hasEffectiveFeat(FeatType::IronWill)) {
        conditioningBonus = 2;
    } else if (hasEffectiveFeat(FeatType::GreatFortitude)) {
        conditioningBonus = 1;
    }

    // Conditioning feats apply to every save; each save adds its class base,
    // its governing ability modifier and the creature's own bonus.
    const SavingThrows &base = _attributes.getAggregateSavingThrows();
    int save = 0;
    switch (savingThrow) {
    case kReflexSavingThrow:
        save = base.reflex + getEffectiveAbilityModifier(Ability::Dexterity) + _refBonus;
        break;
    case kWillSavingThrow:
        save = base.will + getEffectiveAbilityModifier(Ability::Wisdom) + _willBonus;
        break;
    default:
        save = base.fortitude + getEffectiveAbilityModifier(Ability::Constitution) + _fortBonus;
        break;
    }
    // K2 systems merge: Force forms against Force powers, and our Grey feat.
    int k2Bonus = 0;
    if (savingThrowType == SavingThrowType::ForcePower) {
        k2Bonus += forms::forceSaveModifier(_activeForm, wieldsLightsaber());
    }
    if (auto *merge = _services.resource.k2Merge) {
        int grey = merge->ownRowIndex("feat", prestige::kGreyFeatLabel);
        k2Bonus += prestige::greySavingThrowBonus(grey >= 0 && hasEffectiveFeat(static_cast<FeatType>(grey)), _goodEvil);
    }
    k2Bonus += tactical_abilities::abilityCapstoneSaveBonus(*this, savingThrow);
    k2Bonus += _destinyAllSavesBonus;
    k2Bonus += _craftedSetSaveBonus;
    return save + conditioningBonus + modifier + k2Bonus;
}

// COMBAT-2: a save's d20 goes through the creature's edge. With no edge it
// draws one die exactly as randomInt(1, 20) did; with one, the host combat
// log shows both dice.
static bool isHostileCombatSave(
    const Creature &creature,
    SavingThrowType type,
    const Creature *versus,
    tactical_abilities::CcCategory ccCategory = tactical_abilities::CcCategory::None) {
    if (creature.plotFlag() || (versus && versus->plotFlag())) {
        return false;
    }
    if (versus && versus != &creature && creature.game().services().game.reputes.getIsEnemy(*versus, creature)) {
        return true;
    }
    if (!versus) {
        if (ccCategory == tactical_abilities::CcCategory::Fear) {
            return true;
        }
        switch (type) {
        case SavingThrowType::Poison:
        case SavingThrowType::Fear:
        case SavingThrowType::Disease:
        case SavingThrowType::MindAffecting:
        case SavingThrowType::Paralysis:
        case SavingThrowType::Trap:
        case SavingThrowType::ForcePower:
        case SavingThrowType::Death:
            return true;
        default:
            break;
        }
    }
    return false;
}

static bool isCrowdControlSave(
    SavingThrowType type,
    tactical_abilities::CcCategory explicitCategory) {
    if (explicitCategory != tactical_abilities::CcCategory::None) {
        return true;
    }
    return type == SavingThrowType::Fear ||
           type == SavingThrowType::MindAffecting ||
           type == SavingThrowType::Paralysis;
}

static bool resolveSaveRoll(
    const Creature &creature,
    int savingThrow,
    int totalModifier,
    int difficultyClass,
    SavingThrowType savingThrowType,
    const Creature *versus,
    tactical_abilities::CcCategory ccCategory,
    bool forcedMovement,
    uint32_t castSerial = 0,
    int32_t castSpellId = -1) {

    const bool hostileSave = isHostileCombatSave(creature, savingThrowType, versus, ccCategory);
    const bool isFearSave = (savingThrowType == SavingThrowType::Fear ||
                             ccCategory == tactical_abilities::CcCategory::Fear);
    auto sources = creature.edgeSourcesFor(
        sw5e::RollKind::Save, versus, savingThrow, savingThrowType, isFearSave);
    if (savingThrowType != SavingThrowType::ForcePower &&
        castSpellId >= 0 &&
        tactical_abilities::isForcePowerSpell(creature.game(), static_cast<uint32_t>(castSpellId))) {
        auto forceSources = creature.edgeSourcesFor(
            sw5e::RollKind::Save, versus, savingThrow, SavingThrowType::ForcePower, isFearSave);
        sources.advantage = sources.advantage || forceSources.advantage;
        sources.disadvantage = sources.disadvantage || forceSources.disadvantage;
    }
    // ALIGN-1 Corruption III: Advantage on saves vs Dark-Side ('E') Force powers at goodEvil <= 20.
    if (creature.game().alignmentBoonsEnabled() &&
        static_cast<int>(creature.goodEvil()) <= 20 &&
        castSpellId >= 0) {
        if (auto sp = creature.game().services().game.spells.get(static_cast<SpellType>(castSpellId));
            sp && sp->goodEvil == 'E') {
            sources.advantage = true;
        }
    }
    if (castSpellId >= 0 && tactical_abilities::isGadgetSpell(castSpellId)) {
        if (const auto *traits = creature.activeSpeciesTraits();
            traits && (traits->techResistance || traits->adaptiveResilience)) {
            sources.advantage = true;
        }
    }
    if (versus && castSerial != 0 &&
        versus->tryConsumeHeightenedDisadvantage(castSerial, castSpellId, creature.id())) {
        sources.disadvantage = true;
        creature.game().floatingText().addMessage(creature, "HEIGHTENED!");
        if (auto *coop = creature.game().coop(); coop && coop->isHost() && coop->freeMode()) {
            coop->hostSendCombatLog(&creature, versus,
                                    creature.name() + " suffers Heightened Disadvantage on save");
        }
    }
    if (forcedMovement && creature.hasForcedMovementSaveAdvantage()) {
        sources.advantage = true;
    }
    if (savingThrow == kWillSavingThrow && creature.hasBeaconOfHope()) {
        sources.advantage = true;
    }
    if (creature.hasAuraOfConviction() &&
        (savingThrowType == SavingThrowType::Fear ||
         savingThrowType == SavingThrowType::MindAffecting ||
         ccCategory == tactical_abilities::CcCategory::Fear)) {
        sources.advantage = true;
    }
    if (hostileSave &&
        isCrowdControlSave(savingThrowType, ccCategory) &&
        !sources.advantage &&
        !creature.isDead()) {
        auto module = creature.game().module();
        auto area = module ? module->area() : nullptr;
        if (area) {
            std::shared_ptr<Creature> helper;
            uint32_t bestId = std::numeric_limits<uint32_t>::max();
            const float maxDist2 = sw5e::kSnappyInterjectionRangeMeters * sw5e::kSnappyInterjectionRangeMeters;
            for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
                auto ally = std::static_pointer_cast<Creature>(obj);
                if (!ally || ally.get() == &creature || ally->isDead() ||
                    ally->faction() != creature.faction() ||
                    creature.game().services().game.reputes.getIsEnemy(*ally, creature)) {
                    continue;
                }
                if (creature.getSquareDistanceTo(*ally) > maxDist2) {
                    continue;
                }
                if (!ally->hasEffectiveFeat(static_cast<FeatType>(tactical_abilities::kFeatSnappyInterjection)) ||
                    !ally->reactionReady()) {
                    continue;
                }
                const auto *pool = ally->chargePool(sw5e::kSnappyInterjectionPoolId);
                if (!pool || pool->current < 1) {
                    continue;
                }
                if (ally->id() < bestId) {
                    bestId = ally->id();
                    helper = std::move(ally);
                }
            }
            if (helper && helper->tryConsumeReaction(&creature, false) &&
                helper->spendCharge(sw5e::kSnappyInterjectionPoolId, 1)) {
                sources.advantage = true;
                creature.game().floatingText().addMessage(*helper, "SNAPPY INTERJECTION!");
                if (auto *coop = creature.game().coop(); coop && coop->isHost() && coop->freeMode()) {
                    coop->hostSendCombatLog(&*helper, &creature,
                                            helper->name() + " interjects to aid " + creature.name() + "'s save (Advantage)");
                }
            }
        }
    }
    const sw5e::Edge edge = sw5e::combineEdge(sources.advantage, sources.disadvantage);
    creature.consumeDestinySelfAdvantage();
    creature.consumeDestinyDisadvantage();
    auto d20 = creature.rollD20ForCombat(edge);
    bool initialPassing = (d20.kept + totalModifier) >= difficultyClass;
    auto hooked = creature.applyRollHooks(
        sw5e::RollKind::Save,
        d20,
        versus,
        savingThrow,
        totalModifier,
        difficultyClass,
        initialPassing,
        false,
        hostileSave,
        false,
        savingThrowType,
        isFearSave);
    bool passing = (hooked.roll.kept + totalModifier + hooked.bonus) >= difficultyClass;
    if (hooked.turnedOutcome) {
        passing = !passing;
    }
    if (savingThrow == kWillSavingThrow &&
        hostileSave &&
        !passing &&
        !creature.isDead()) {
        auto module = creature.game().module();
        auto area = module ? module->area() : nullptr;
        if (area) {
            std::shared_ptr<Creature> helper;
            int bestChaMod = 0;
            uint32_t bestId = std::numeric_limits<uint32_t>::max();
            const float maxDist2 = sw5e::kOverwhelmingPresenceRangeMeters * sw5e::kOverwhelmingPresenceRangeMeters;
            const auto &reputes = creature.game().services().game.reputes;
            for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
                auto ally = std::static_pointer_cast<Creature>(obj);
                if (!ally || ally.get() == &creature || ally->isDead() || ally->isDebilitated() ||
                    reputes.phasesConflict(creature.id(), ally->id())) {
                    continue;
                }
                const bool friendly =
                    creature.game().coop()
                        ? tactical_abilities::isCoopAllyOf(creature.game(), *ally, creature)
                        : (ally->faction() == creature.faction() && !reputes.getIsEnemy(*ally, creature));
                if (!friendly || creature.getSquareDistanceTo(*ally) > maxDist2) {
                    continue;
                }
                if (!ally->hasEffectiveFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneOverwhelmingPresence))) {
                    continue;
                }
                const auto *pool = ally->chargePool(sw5e::kOverwhelmingPresencePoolId);
                if (!pool || pool->current < 1) {
                    continue;
                }
                const int chaMod = ally->getEffectiveAbilityModifier(Ability::Charisma);
                if (chaMod <= 0 ||
                    (hooked.roll.kept + totalModifier + hooked.bonus + chaMod) < difficultyClass) {
                    continue;
                }
                if (chaMod > bestChaMod || (chaMod == bestChaMod && ally->id() < bestId)) {
                    bestChaMod = chaMod;
                    bestId = ally->id();
                    helper = std::move(ally);
                }
            }
            if (helper && helper->spendCharge(sw5e::kOverwhelmingPresencePoolId, 1)) {
                passing = true;
                creature.game().floatingText().addMessage(
                    *helper,
                    "OVERWHELMING PRESENCE (+" + std::to_string(bestChaMod) + ")!");
                if (auto *coop = creature.game().coop(); coop && coop->isHost() && coop->freeMode()) {
                    coop->hostSendCombatLog(
                        &*helper,
                        &creature,
                        helper->name() + " grants Overwhelming Presence (+" + std::to_string(bestChaMod) +
                            ") to turn " + creature.name() + "'s Will save");
                }
            }
        }
    }
    if (hooked.roll.twoDice() || hooked.hookApplied) {
        if (auto *coop = creature.game().coop(); coop && coop->isHost() && coop->freeMode()) {
            const char *kind = savingThrow == 1 ? "Fortitude" : savingThrow == 2 ? "Reflex" : "Will";
            coop->hostSendCombatLog(&creature, versus,
                                    creature.name() + " " + kind + " save (d20 " +
                                        sw5e::describeD20WithHook(hooked) + ")");
        }
    }
    return passing;
}

int Creature::getFortitudeSave(SavingThrowType savingThrowType) const {
    return getSavingThrow(kFortitudeSavingThrow, savingThrowType);
}

bool Creature::rollFortitudeSave(
    int difficultyClass,
    SavingThrowType savingThrowType) const {

    return rollSavingThrow(kFortitudeSavingThrow, difficultyClass, savingThrowType);
}

bool Creature::rollSavingThrow(
    int savingThrow,
    int difficultyClass,
    SavingThrowType savingThrowType,
    tactical_abilities::CcCategory ccCategory,
    bool forcedMovement) const {

    return resolveSaveRoll(*this, savingThrow, getSavingThrow(savingThrow, savingThrowType), difficultyClass, savingThrowType, nullptr, ccCategory, forcedMovement);
}

bool Creature::rollSavingThrowVersus(
    int savingThrow,
    int difficultyClass,
    SavingThrowType savingThrowType,
    const Creature *versus,
    tactical_abilities::CcCategory ccCategory,
    bool forcedMovement,
    uint32_t castSerial,
    int32_t castSpellId) const {

    int modifier = 0;
    if (versus && savingThrowType == SavingThrowType::ForcePower) {
        modifier = forms::opponentForceSaveModifier(versus->activeForm());
    }
    if (savingThrow == static_cast<int>(sw5e::SaveKind::Reflex) && versus) {
        modifier += equilibriumMarkBonus(versus);
    }
    if (savingThrowType == SavingThrowType::ForcePower &&
        !hasEffectiveFeat(FeatType::ForceSensitive) &&
        (_faction == Faction::Player || _puppet)) {
        modifier += 4 + (_attributes.getAggregateLevel() / 4);
    }
    if (resolveSaveRoll(*this, savingThrow, getSavingThrow(savingThrow, savingThrowType) + modifier, difficultyClass, savingThrowType, versus, ccCategory, forcedMovement, castSerial, castSpellId)) {
        return true;
    }
    return spendLegendaryResistance(savingThrow, versus);
}

bool Creature::spendLegendaryResistance(int savingThrow, const Creature *versus) const {
    if (_legendaryResistLeft <= 0 || !versus || versus == this ||
        !_services.game.reputes.getIsEnemy(*versus, *this)) {
        return false;
    }
    --_legendaryResistLeft;
    ++_legendaryResistUsed;
    const char *kind = savingThrow == 1 ? "Fortitude" : savingThrow == 2 ? "Reflex" : "Will";
    const std::string line = name() + " resists (legendary, " + std::to_string(_legendaryResistLeft) + " left)";
    info(line + ": a failed " + kind + " save");
    if (auto *coop = _game.coop(); coop && coop->isHost() && coop->freeMode()) {
        coop->hostSendCombatLog(this, nullptr, line);
    }
    return true;
}

bool Creature::wieldsLightsaber() const {
    auto weapon = getEquippedItem(InventorySlots::rightWeapon);
    return weapon && weapon->isLightsaber();
}

int Creature::saberFormInEffect() const {
    return forms::saberFormInEffect(_activeForm, wieldsLightsaber());
}

void Creature::setActiveForm(int form) {
    const int normalized = (form == forms::kNoForm || forms::isForm(form)) ? form : forms::kNoForm;
    if (normalized == _activeForm) {
        return;
    }
    _activeForm = normalized;
    if (_activeForm == forms::kNoForm) {
        clearFormAuraVisual();
        return;
    }
    if (!graphics::isNoGpuMode() && _sceneNode != nullptr && !_sceneName.empty() && visible() && !_dead) {
        const auto vis = forms::formVisualSpec(_activeForm);
        _services.scene.graphs.get(_sceneName).addTransientPointLight(
            _position + glm::vec3(0.0f, 0.0f, 0.9f), vis.color, 3.2f, 1.5f, 0.28f);
        _game.floatingText().addMessage(*this, vis.name);
        updateFormAuraVisual(0.0f);
    }
}

void Creature::markUnderRangedFire(float durationSec) {
    if (durationSec > 0.0f && std::isfinite(durationSec)) {
        _recentRangedHitTimer = std::max(_recentRangedHitTimer, durationSec);
    }
}

void Creature::clearFormAuraVisual() {
    if (!_formAuraActive) {
        return;
    }
    _formAuraActive = false;
    if (!graphics::isNoGpuMode() && !_sceneName.empty()) {
        _services.scene.graphs.get(_sceneName).removeGroundTelegraph("form_aura_" + std::to_string(_id));
    }
}

void Creature::updateFormAuraVisual(float dt) {
    if (graphics::isNoGpuMode() || _sceneName.empty()) {
        return;
    }
    const bool show = !_dead && visible() && _sceneNode != nullptr &&
                      forms::isForm(_activeForm) &&
                      (forms::isForceForm(_activeForm) || wieldsLightsaber());
    if (!show) {
        clearFormAuraVisual();
        return;
    }
    constexpr float kTwoPi = 6.28318530718f;
    const auto vis = forms::formVisualSpec(_activeForm);
    const float speed = vis.forceForm ? 1.4f : 1.9f;
    _formAuraPhase = std::fmod(_formAuraPhase + std::max(0.0f, dt) * speed, kTwoPi);

    scene::GroundTelegraph aura;
    aura.id = "form_aura_" + std::to_string(_id);
    aura.shape = 4;
    aura.center = _position;
    aura.radius = vis.forceForm ? 0.95f : 0.85f;
    aura.innerRadius = 0.56f;
    aura.facingRad = _formAuraPhase;
    aura.arcRad = vis.forceForm ? 1.45f : 1.05f;
    aura.elapsed = 0.0f;
    aura.duration = 0.35f;
    aura.color = vis.color;
    _services.scene.graphs.get(_sceneName).upsertGroundTelegraph(std::move(aura));
    _formAuraActive = true;
}

void Creature::clearGuardianAuraVisual() {
    if (!_guardianAuraVisualActive) {
        return;
    }
    _guardianAuraVisualActive = false;
    if (!graphics::isNoGpuMode() && !_sceneName.empty()) {
        _services.scene.graphs.get(_sceneName).removeGroundTelegraph("guardian_aura_" + std::to_string(_id));
    }
}

void Creature::updateGuardianAuraVisual(float dt) {
    if (graphics::isNoGpuMode() || _sceneName.empty()) {
        return;
    }
    const bool show = hasActiveGuardianAura() && visible() && _sceneNode != nullptr;
    if (!show) {
        clearGuardianAuraVisual();
        return;
    }
    constexpr float kTwoPi = 6.28318530718f;
    _guardianAuraPhase = std::fmod(_guardianAuraPhase + std::max(0.0f, dt) * 1.15f, kTwoPi);
    if (_guardianAuraPhase < 0.0f) {
        _guardianAuraPhase += kTwoPi;
    }
    scene::GroundTelegraph aura;
    aura.id = "guardian_aura_" + std::to_string(_id);
    aura.shape = 4;
    aura.center = _position;
    aura.radius = 1.18f;
    aura.innerRadius = 0.88f;
    aura.facingRad = kTwoPi - _guardianAuraPhase;
    aura.arcRad = 1.25f;
    aura.elapsed = 0.0f;
    aura.duration = 0.35f;
    aura.color = glm::vec3(0.95f, 0.84f, 0.34f);
    _services.scene.graphs.get(_sceneName).upsertGroundTelegraph(std::move(aura));
    _guardianAuraVisualActive = true;
}

void Creature::updateEnemyFormAI(float dt) {
    if (_dead || _puppet || _faction == Faction::Player || _game.party().isMember(*this) || !isInCombat()) {
        return;
    }
    if (auto *coop = _game.coop(); coop && !coop->isHost()) {
        return;
    }
    const bool forceOrSaber =
        wieldsLightsaber() ||
        hasEffectiveFeat(FeatType::ForceSensitive) ||
        _attributes.getClassLevel(ClassType::JediGuardian) > 0 ||
        _attributes.getClassLevel(ClassType::JediConsular) > 0 ||
        _attributes.getClassLevel(ClassType::JediSentinel) > 0 ||
        _attributes.hasSpell(static_cast<SpellType>(forms::kShiiCho));
    if (!forceOrSaber) {
        return;
    }

    _enemyFormAiTimer -= std::max(0.0f, dt);
    if (_enemyFormAiTimer > 0.0f) {
        return;
    }
    _enemyFormAiTimer = 1.75f;

    forms::EnemyFormContext ctx;
    ctx.hpFrac = _maxHitPoints > 0
                     ? std::clamp(static_cast<float>(_currentHitPoints) / static_cast<float>(_maxHitPoints), 0.0f, 1.0f)
                     : 1.0f;
    ctx.wieldsLightsaber = wieldsLightsaber();
    if (auto target = std::dynamic_pointer_cast<Creature>(_combatState.attackTarget.resolve())) {
        ctx.targetWieldsLightsaber = target->wieldsLightsaber();
    }
    ctx.underRangedFire = (_recentRangedHitTimer > 0.0f);
    ctx.isDarkSide = (_goodEvil < 40);

    if (auto module = _game.module(); module && module->area()) {
        int enemies = 0;
        for (const auto &obj : module->area()->getObjectsByType(ObjectType::Creature)) {
            auto *other = dyn_cast<Creature>(obj.get());
            if (!other || other == this || other->isDead()) {
                continue;
            }
            if (_services.game.reputes.getIsEnemy(*this, *other) &&
                glm::distance(_position, other->position()) <= 5.0f) {
                ++enemies;
            }
        }
        ctx.nearbyEnemies = std::max(1, enemies);
    }

    if (auto current = getCurrentAction()) {
        if (auto *castAct = dynamic_cast<CastSpellAtObjectAction *>(current.get())) {
            if (castAct->spell() && castAct->spell()->userType == 1 && castAct->spell()->hostile) {
                ctx.castingOffensiveForce = true;
            }
        }
    }

    uint16_t mask = 0;
    for (int f = forms::kShiiCho; f <= forms::kMastery; ++f) {
        if (_attributes.hasSpell(static_cast<SpellType>(f))) {
            mask |= static_cast<uint16_t>(1u << (f - forms::kShiiCho));
        }
    }
    ctx.knownMask = mask;

    const int chosen = forms::chooseEnemyForm(ctx);
    if (chosen != forms::kNoForm && chosen != _activeForm) {
        setActiveForm(chosen);
    }
}

int Creature::getPhysicalDamageBonus(
    const Item *weapon,
    bool offHand) const {

    int strengthModifier = getEffectiveAbilityModifier(Ability::Strength);
    int abilityModifier = strengthModifier;

    if (!weapon) {
        if (const auto *traits = activeSpeciesTraits(); traits && traits->unarmedFinesse) {
            const int dexMod = getEffectiveAbilityModifier(Ability::Dexterity);
            if (dexMod > strengthModifier) {
                abilityModifier = dexMod;
            }
        }
    } else if (weapon && weapon->isRanged()) {
        if (strengthModifier > 0) {
            int mighty = 0;
            for (const auto &property : weapon->properties()) {
                if (!weapon->isPropertyActive(property) ||
                    property.propertyName != static_cast<uint16_t>(ItemProperty::Mighty)) {
                    continue;
                }
                mighty = property.costValue;
                break;
            }
            abilityModifier = std::min(strengthModifier, mighty);
        }
    } else if (strengthModifier > 0) {
        if (offHand) {
            abilityModifier = hasEffectiveFeat(static_cast<FeatType>(tactical_abilities::kFeatStyleDualWield))
                                  ? strengthModifier
                                  : strengthModifier / 2;
        } else if (weapon &&
                   weapon->weaponWield() != WeaponWield::DoubleBladedSword &&
                   static_cast<int>(weapon->weaponSize()) ==
                       static_cast<int>(_size) + 1) {
            abilityModifier = 3 * strengthModifier / 2;
        }
    }

    int specialization = 0;
    if (weapon &&
        weapon->weaponSpecializationFeat() != FeatType::Invalid &&
        hasEffectiveFeat(weapon->weaponSpecializationFeat())) {
        specialization = 2;
    }

    // K2 feats (Increase Combat/Melee Damage, Precise Shot).
    auto hasFeat = [this](FeatType feat) { return hasEffectiveFeat(feat); };
    bool ranged = weapon && weapon->isRanged();
    int k2Feats = k2feats::combatDamageBonus(hasFeat, ranged);
    if (ranged) {
        k2Feats += k2feats::preciseShotDamageBonus(hasFeat);
    }
    if (weapon && weapon->isLightsaber()) {
        k2Feats += forms::damageModifier(saberFormInEffect());
    }

    return abilityModifier + specialization + k2Feats;
}

int Creature::getMassiveCriticalDamage(
    const Item *weapon,
    bool criticalHit) const {

    if (!criticalHit) {
        return 0;
    }

    auto handItem = weapon
                        ? std::shared_ptr<Item>()
                        : getEquippedItem(InventorySlots::hands);
    const Item *sourceItem = weapon ? weapon : handItem.get();
    if (!sourceItem) {
        return 0;
    }

    for (const auto &property : sourceItem->properties()) {
        if (!sourceItem->isPropertyActive(property) ||
            property.propertyName != static_cast<uint16_t>(ItemProperty::MassiveCriticals)) {
            continue;
        }

        auto modifier = getDamageModifier(
            _services,
            property.costValue,
            weapon
                ? getPrimaryDamageType(sourceItem->damageFlags())
                : DamageType::Bludgeoning);
        return modifier
                   ? rollDamageModifier(*modifier, 1)
                   : 0;
    }

    return 0;
}

int Creature::getDamageResistanceFeatBonus() const {
    int result = 0;
    if (hasEffectiveFeat(FeatType::ImprovedToughness)) {
        result += 2;
    }
    if (hasEffectiveFeat(FeatType::WookieEndurance)) {
        result += 2;
    }
    return result;
}

void Creature::addPhysicalDamageModifiers(
    DamagePacket &damage,
    const Creature *target,
    const Item *weapon,
    bool offHand,
    int criticalMultiplier) const {

    std::vector<DamageModifier> itemBonuses;
    std::vector<DamageModifier> itemPenalties;

    auto handItem = weapon
                        ? std::shared_ptr<Item>()
                        : getEquippedItem(InventorySlots::hands);
    const Item *sourceItem = weapon ? weapon : handItem.get();

    for (const auto &[slot, item] : _equipment) {
        if (!item || !equippedItemAppliesToAttack(slot, *item, weapon, offHand)) {
            continue;
        }

        std::map<int, DamageModifier> bonuses;
        std::map<int, DamageModifier> penalties;

        for (const auto &property : item->properties()) {
            if (!item->isPropertyActive(property)) {
                continue;
            }

            auto propertyType = static_cast<ItemProperty>(property.propertyName);
            if (!damagePropertyApplies(
                    propertyType,
                    property.subtype,
                    target)) {
                continue;
            }

            switch (propertyType) {
            case ItemProperty::EnhancementBonus:
            case ItemProperty::EnhancementBonusVsAlignmentGroup:
            case ItemProperty::EnhancementBonusVsRacialGroup: {
                auto modifier = getFlatDamageModifier(
                    _services,
                    kMeleeCostTable,
                    property.costValue,
                    !weapon && item.get() == sourceItem
                        ? DamageType::Bludgeoning
                        : getPrimaryDamageType(item->damageFlags()));
                if (!modifier || modifier->flat <= 0) {
                    break;
                }
                // Damage bonuses of a type add up across an item's properties.
                itemBonuses.push_back(*modifier);
                damage.setPower(static_cast<DamagePower>(modifier->flat));
                break;
            }
            case ItemProperty::DamageBonus: {
                DamageType type = getItemPropertyDamageType(
                    _services,
                    property.subtype);
                auto modifier = getDamageModifier(
                    _services,
                    property.costValue,
                    type);
                if (modifier) {
                    // Damage bonuses of a type add up across an item's properties.
                itemBonuses.push_back(*modifier);
                }
                break;
            }
            case ItemProperty::DamageBonusVsAlignmentGroup:
            case ItemProperty::DamageBonusVsRacialGroup: {
                DamageType type = getItemPropertyDamageType(
                    _services,
                    property.paramValue);
                auto modifier = getDamageModifier(
                    _services,
                    property.costValue,
                    type);
                if (modifier) {
                    // Damage bonuses of a type add up across an item's properties.
                itemBonuses.push_back(*modifier);
                }
                break;
            }
            case ItemProperty::DecreasedDamage: {
                auto modifier = getFlatDamageModifier(
                    _services,
                    kDecreaseCostTable,
                    property.costValue,
                    !weapon && item.get() == sourceItem
                        ? DamageType::Bludgeoning
                        : getPrimaryDamageType(item->damageFlags()));
                if (!modifier) {
                    break;
                }
                selectDamageModifier(penalties, *modifier);
                break;
            }
            default:
                break;
            }
        }

        for (const auto &entry : bonuses) {
            itemBonuses.push_back(entry.second);
        }
        for (const auto &entry : penalties) {
            itemPenalties.push_back(entry.second);
        }
    }

    EffectModifierReducer effectModifierReducer;
    for (const EffectInstance *appliedPtr : flatEffects()) {
        const EffectInstance &applied = *appliedPtr;
        if (!applied.hasLiveRuntimeSource()) {
            continue;
        }
        if (!applied.appliesVersus(target)) {
            continue;
        }
        switch (applied.type()) {
        case EffectType::DamageIncrease: {
            int bonus = applied.integerParameter(0);
            if (bonus > 0) {
                int type = static_cast<int>(getPrimaryDamageType(
                    applied.integerParameter(1)));
                effectModifierReducer.addIncrease(
                    getEffectSourceKey(applied),
                    type,
                    criticalMultiplier * bonus);
            }
            break;
        }
        case EffectType::DamageDecrease: {
            int penalty = applied.integerParameter(0);
            if (penalty > 0) {
                int type = static_cast<int>(getPrimaryDamageType(
                    applied.integerParameter(1)));
                effectModifierReducer.addDecrease(
                    getEffectSourceKey(applied),
                    type,
                    criticalMultiplier * penalty);
            }
            break;
        }
        default:
            break;
        }
    }

    for (const auto &[type, amount] :
         effectModifierReducer.increasesBySubtype(kMaximumDamageEffectModifier)) {
        damage.add(amount, static_cast<DamageType>(type));
    }
    if (int fury = furyDamageBonus(); fury > 0) {
        damage.add(criticalMultiplier * fury, DamageType::Universal);
    }
    for (const DamageModifier &modifier : itemBonuses) {
        damage.add(
            rollDamageModifier(modifier, criticalMultiplier),
            modifier.type);
    }
    for (const auto &[type, amount] :
         effectModifierReducer.decreasesBySubtype(kMaximumDamageEffectModifier)) {
        damage.add(-amount, static_cast<DamageType>(type));
    }
    for (const DamageModifier &modifier : itemPenalties) {
        damage.add(
            rollDamageModifier(modifier, criticalMultiplier),
            modifier.type);
    }
}

void Creature::getMainHandDamage(int &min, int &max) const {
    auto weapon = getEquippedItem(InventorySlots::rightWeapon);
    getWeaponDamage(weapon.get(), min, max);
}

void Creature::getWeaponDamage(const Item *weapon, int &min, int &max) const {
    if (!weapon) {
        min = 1;
        max = 1;
    } else {
        min = weapon->numDice();
        max = weapon->numDice() * weapon->dieToRoll();
    }

    int modifier;
    if (weapon && weapon->isRanged()) {
        modifier = getEffectiveAbilityModifier(Ability::Dexterity);
    } else {
        modifier = getEffectiveAbilityModifier(Ability::Strength);
    }
    min += modifier;
    max += modifier;
}

void Creature::getOffhandDamage(int &min, int &max) const {
    auto weapon = getOffhandAttackWeapon();
    getWeaponDamage(weapon.get(), min, max);
}

void Creature::onEventSignalled(const std::string &name) {
    if (name == "draw_weapon") {
        setLightsabersPowered(true, true);
        if (!_combatState.active) {
            _lightsaberIdlePowerDownPending = true;
            _lightsaberIdlePowerDownTimer.reset(8.0f);
        }
        return;
    }
    if (boost::iequals(name, "contact")) {
        // Blades meet: parry sparks at the saber hook (P2 item 4).
        presentBladeContact();
        return;
    }
    if (playFoleyEvent(name)) {
        return;
    }
    if (_footstepType == -1 || _walkmeshMaterial == -1 || name != "snd_footstep") {
        return;
    }
    std::shared_ptr<FootstepTypeSounds> sounds(_services.game.footstepSounds.get(_footstepType));
    if (!sounds) {
        return;
    }
    const Surface &surface = _services.game.surfaces.getSurface(_walkmeshMaterial);
    std::vector<std::shared_ptr<AudioClip>> materialSounds;
    if (surface.sound == "DT") {
        materialSounds = sounds->dirt;
    } else if (surface.sound == "GR") {
        materialSounds = sounds->grass;
    } else if (surface.sound == "ST") {
        materialSounds = sounds->stone;
    } else if (surface.sound == "WD") {
        materialSounds = sounds->wood;
    } else if (surface.sound == "WT") {
        materialSounds = sounds->water;
    } else if (surface.sound == "CP") {
        materialSounds = sounds->carpet;
    } else if (surface.sound == "MT") {
        materialSounds = sounds->metal;
    } else if (surface.sound == "LV") {
        materialSounds = sounds->leaves;
    }
    int index = cosmeticRandomInt(0, 3);
    if (index >= static_cast<int>(materialSounds.size())) {
        return;
    }
    auto clip = materialSounds[index];
    if (clip) {
        _audioSourceFootstep = _services.audio.mixer.play(
            std::move(clip),
            AudioType::Sound,
            1.0f,
            false,
            _position);
    }
}

void Creature::giveGold(int amount) {
    _gold += amount;
}

void Creature::takeGold(int amount) {
    _gold -= amount;
}

// Steering progress below this per tick counts as no progress (1 cm).
static constexpr float kSteeringMinProgress2 = 0.0001f;
// How long a side-step lasts before the path is replanned.
static constexpr float kSideStepSeconds = 0.5f;
// Probe distances for picking the free side of a side-step.
static constexpr float kSideStepProbeNear = 0.75f;
static constexpr float kSideStepProbeFar = 1.5f;

glm::vec3 Creature::chooseSideStep(const Uniwalk &uni, const glm::vec3 &desired, const glm::vec3 &keepout) const {
    glm::vec2 forward(desired);
    if (glm::length2(forward) < 1e-8f) {
        // No direction to go around: use the facing.
        forward = glm::vec2(-portable::sinf(getFacing()), portable::cosf(getFacing()));
    }
    forward = glm::normalize(forward);
    const glm::vec2 left(-forward.y, forward.x);
    const glm::vec2 right(forward.y, -forward.x);

    auto area = _game.module() ? _game.module()->area() : nullptr;
    auto scoreSide = [&](const glm::vec2 &side) {
        float score = 0.0f;
        for (float probe : {kSideStepProbeNear, kSideStepProbeFar}) {
            glm::vec3 point(glm::vec2(_position) + side * probe, _position.z);
            if (uni.faces.empty() || isOnWalkmesh(uni, point)) {
                score += 2.0f;
            }
            if (area && !area->isPointClearOfCreatures(*this, point)) {
                score -= 1.5f;
            }
        }
        // Prefer the side the walls push towards.
        score += 0.25f * glm::clamp(glm::dot(glm::vec2(keepout), side), -1.0f, 1.0f);
        return score;
    };
    float leftScore = scoreSide(left);
    float rightScore = scoreSide(right);
    // K2 behaviour: the higher score wins, and a tie goes to the side this
    // creature remembers.
    bool goRight = rightScore == leftScore ? !_passLeft : rightScore > leftScore;
    glm::vec2 side = goRight ? right : left;
    return glm::vec3(side, 0.0f);
}

// Local avoidance looks this far ahead for creatures in the way.
static constexpr float kAvoidLookahead = 2.5f;
// Clearance kept around another creature, on top of both personal spaces.
static constexpr float kAvoidMargin = 0.2f;
static constexpr float kAvoidGain = 1.5f;

glm::vec3 Creature::computeCreatureAvoidance(const glm::vec3 &forward3) const {
    auto module = _game.module();
    if (!module || !module->area()) {
        return glm::vec3(0.0f);
    }
    glm::vec2 forward(forward3);
    if (glm::length2(forward) < 1e-8f) {
        return glm::vec3(0.0f);
    }
    forward = glm::normalize(forward);
    const glm::vec2 right(forward.y, -forward.x);
    const glm::vec2 origin(_position);
    const glm::vec2 destination(_pathDestination);
    auto &area = *module->area();

    std::vector<const Creature *> blockers;
    for (const auto &object : area.getObjectsByType(ObjectType::Creature)) {
        const auto *other = static_cast<const Creature *>(object.get());
        if (other == this || other->isDead() || area.ignoresCreatureCollision(*this, *other)) {
            continue;
        }
        float reach = kAvoidLookahead + _creaturePersonalSpace + other->creaturePersonalSpace() + kAvoidMargin;
        if (glm::distance2(origin, glm::vec2(other->position())) > reach * reach) {
            continue;
        }
        blockers.push_back(other);
    }
    std::sort(blockers.begin(), blockers.end(), [](const Creature *a, const Creature *b) {
        return a->id() < b->id();
    });

    glm::vec2 force(0.0f);
    for (const Creature *other : blockers) {
        glm::vec2 rel = glm::vec2(other->position()) - origin;
        float along = glm::dot(rel, forward);
        float combined = _creaturePersonalSpace + other->creaturePersonalSpace() + kAvoidMargin;
        if (along <= 0.0f || along > kAvoidLookahead + combined) {
            continue; // behind us or too far ahead
        }
        float lateral = glm::dot(rel, right); // positive: the other is on our right
        if (glm::abs(lateral) >= combined) {
            continue; // not in the way
        }
        if (glm::distance2(destination, glm::vec2(other->position())) < combined * combined) {
            continue; // standing at the destination, e.g. the creature we go to
        }
        if (other->movementType() != MovementType::None) {
            // Moving the same way: it is not an obstacle.
            float facing = other->getFacing();
            glm::vec2 heading(-portable::sinf(facing), portable::cosf(facing));
            if (glm::dot(heading, forward) > 0.5f) {
                continue;
            }
        }
        // Pass on the side away from it; straight ahead, keep right.
        glm::vec2 side = lateral > 1e-3f ? -right : right;
        float closeness = 1.0f - along / (kAvoidLookahead + combined);
        float overlap = 1.0f - glm::abs(lateral) / combined;
        force += side * (kAvoidGain * closeness * overlap);
    }
    return glm::vec3(force, 0.0f);
}

void Creature::registerBump() {
    // K2 behaviour: count a tick whose step something blocked.
    if (_stepBlockCreature == script::kObjectInvalid && !_stepBlockStatic) {
        return;
    }
    ++_bumpCount;
    if (_bumpCount > kMaxBumps) {
        _bumpGiveUp = true;
        return;
    }
    if (_stepBlockCreature == script::kObjectInvalid) {
        return;
    }
    auto blocker = _game.getObjectById(_stepBlockCreature);
    if (!blocker) {
        return;
    }
    // The same creature again, still where it was: no way round.
    constexpr float kSameSpot2 = 0.00001f;
    if (_stepBlockCreature == _lastBumpCreature &&
        glm::distance2(blocker->position(), _lastBumpCreaturePosition) <= kSameSpot2) {
        _bumpGiveUp = true;
        return;
    }
    _lastBumpCreature = _stepBlockCreature;
    _lastBumpCreaturePosition = blocker->position();
}

void Creature::rememberPassSide() {
    // K2 behaviour: after a detour the walker remembers the opposite of the
    // side it started from. The creature it bumped takes the walker's new
    // side when the two face each other, and the opposite side when they
    // face the same way.
    _passLeft = !_passLeft;
    if (_stepBlockCreature == script::kObjectInvalid) {
        return;
    }
    auto blocker = _game.getObjectById<Creature>(_stepBlockCreature);
    if (!blocker) {
        return;
    }
    float mine = getFacing();
    float theirs = blocker->getFacing();
    glm::vec2 myHeading(-portable::sinf(mine), portable::cosf(mine));
    glm::vec2 theirHeading(-portable::sinf(theirs), portable::cosf(theirs));
    bool sameWay = glm::dot(myHeading, theirHeading) >= 0.0f;
    blocker->setPassesOnLeft(sameWay ? !_passLeft : _passLeft);
}

glm::vec3 Creature::computeSteeringForce(const Uniwalk &uni, const glm::vec3 &next, float dt) {
    glm::vec3 desiredForce(glm::vec2(next - _position), 0.0f);
    if (glm::length2(desiredForce) > 1e-8f) {
        desiredForce = glm::normalize(desiredForce);
    } else {
        desiredForce = glm::vec3(0.0f);
    }
    glm::vec3 keepoutForce = computeKeepoutForce(uni, _position);
    keepoutForce.z = 0.0f;

    // No progress: side-step along the walkmesh towards the free side for a
    // moment, then replan from wherever that leaves us. Progress is measured
    // between consecutive steering ticks of the same path.
    bool noProgress = _steeringStarted &&
                      glm::distance2(glm::vec2(_position), glm::vec2(_previousPosition)) < kSteeringMinProgress2;
    if (_sideStepTime > 0.0f) {
        _sideStepTime -= dt;
        if (_sideStepTime <= 0.0f) {
            _sideStepTime = 0.0f;
            _replanPending = true;
        }
        desiredForce = glm::vec3(0.0f);
    } else if (noProgress) {
        registerBump();
        _stuckForce = chooseSideStep(uni, desiredForce, keepoutForce);
        rememberPassSide();
        _sideStepTime = kSideStepSeconds;
        ++_sideStepCount;
        // Turn at once: the smoothing below would otherwise spend most of the
        // side-step turning.
        _pathVelocity = _stuckForce * 0.3f;
        desiredForce = glm::vec3(0.0f);
    } else {
        _stuckForce = glm::vec3(0.0f);
    }
    _previousPosition = _position;
    _steeringStarted = true;

    glm::vec3 avoidForce = _sideStepTime > 0.0f ? glm::vec3(0.0f) : computeCreatureAvoidance(desiredForce);
    glm::vec3 combinedForce = desiredForce + 0.1f * keepoutForce + avoidForce + _stuckForce;

    drawdebug::pushId("computeSteeringForce");
    drawdebug::pushId(_id);
    drawdebug::clear();

    if (isShowPathEnabled()) {
        drawdebug::line(_position, _position + desiredForce, 0x00BFFFFF, 0.02);
        drawdebug::line(_position, _position + keepoutForce, 0xDDA0DDFF, 0.02);
        drawdebug::line(_position, _position + _stuckForce, 0xF08080FF, 0.02);
        drawdebug::line(_position, _position + combinedForce, 0xADFF2FFF, 0.02);
    }

    drawdebug::popId();
    drawdebug::popId();

    return combinedForce;
}

bool Creature::navigateTo(const glm::vec3 &dest, bool run, float distance, float dt) {
    if (_movementRestricted)
        return false;

    auto module = _game.module();
    if (!module || !module->area()) {
        // Navigation without a module does not make sense. This is only useful
        // for unit tests.
        return true;
    }

    Pathfinder &pf = module->area()->pathfinder();

    // A new destination starts a fresh count of failed path requests.
    constexpr float kDestinationChange2 = 1.0f;
    if (glm::distance2(glm::vec2(dest), glm::vec2(_pathRequestDestination)) > kDestinationChange2) {
        _pathRequestDestination = dest;
        _pathRequestFailures = 0;
        _sideStepCount = 0;
        _navBestDistance = FLT_MAX;
        _navNoProgressTime = 0.0f;
    }
    // K2 behaviour: the bump count starts again when the destination moves
    // 0.1 m or more (K2 replans then).
    constexpr float kBumpDestinationChange2 = 0.01f;
    if (glm::distance2(dest, _bumpDestination) >= kBumpDestinationChange2) {
        _bumpDestination = dest;
        _bumpCount = 0;
        _lastBumpCreature = script::kObjectInvalid;
        _bumpGiveUp = false;
    }
    if (_bumpGiveUp) {
        // Give up the walk, reported like repeated path failures.
        _bumpGiveUp = false;
        _bumpCount = 0;
        _lastBumpCreature = script::kObjectInvalid;
        _navNoProgressTime = 0.0f;
        _navBestDistance = FLT_MAX;
        setMovementType(Creature::MovementType::None);
        clearPath();
        _pathRequestFailures = kMaxPathRequestFailures;
        return false;
    }

    // Stop if we reached the destination.
    float distToDest2 = getSquareDistanceTo(glm::vec2(dest));
    if (distToDest2 <= distance * distance) {
        setMovementType(Creature::MovementType::None);
        clearPath();
        _pathRequestFailures = 0;
        _navBestDistance = FLT_MAX;
        _navNoProgressTime = 0.0f;
        return true;
    }

    // Give up after a while without progress: a route blocked by creatures
    // or by a door the mover cannot open, or steering that keeps failing.
    // Progress is getting 0.5 m shorter on the remaining route than it has
    // been so far, so a detour along the path counts and shuffling at a
    // blockage does not. This reports like repeated path failures, so actions
    // finish instead of waiting forever. The window then starts again, so a
    // caller that keeps trying (a forced move) gets another attempt.
    constexpr float kProgressStep = 0.5f;
    if (_path) {
        float remaining = getRemainingPathLength(pf, *_path, _position);
        if (remaining < _navBestDistance - kProgressStep) {
            _navBestDistance = remaining;
            _navNoProgressTime = 0.0f;
        }
    }
    _navNoProgressTime += dt;
    if (_navNoProgressTime >= kNavigationGiveUpSeconds) {
        _navNoProgressTime = 0.0f;
        _navBestDistance = FLT_MAX;
        setMovementType(Creature::MovementType::None);
        clearPath();
        _pathRequestFailures = kMaxPathRequestFailures;
        return false;
    }

    // A path planned for an earlier destination leads somewhere else, e.g.
    // after the action that requested it was cleared. Replan.
    if (_path && glm::distance2(glm::vec2(dest), glm::vec2(_pathDestination)) > kDestinationChange2) {
        clearPath();
    }

    float eps2 = std::min(0.5f * 0.5f, distance * distance);
    if (_path && getSquareDistanceTo(getLastPathPoint(pf, *_path)) < eps2) {
        // Reached the last point, but not reached the destination. Find another
        // path.
        releasePath(pf, *_path);
        _path = std::nullopt;
    }

    if (_path && _pathBarrierRevision != pf.barrierRevision) {
        // A door on the level opened, closed, locked or unlocked: the path
        // may cross a doorway that is now shut, or miss one that opened.
        _replanPending = true;
    }
    if (_path && _replanPending) {
        // A side-step has ended: plan again from where it left us.
        releasePath(pf, *_path);
        _path = std::nullopt;
    }
    _replanPending = false;

    if (_path && !updatePath(pf, *_path, position())) {
        // Lost the path and cannot recalculate.
        releasePath(pf, *_path);
        _path = std::nullopt;
        return false;
    }

    // Advance on path.
    if (_path) {
        glm::vec3 steeringForce = computeSteeringForce(pf.uni, getNextPathPoint(pf, *_path), dt);
        _pathVelocity += steeringForce * dt;

        float maxSpeed = 0.3f;
        float speed = glm::min(glm::length(_pathVelocity), maxSpeed);
        _pathVelocity = glm::normalize(_pathVelocity) * speed;

        glm::vec3 dir = glm::normalize(_pathVelocity);
        advanceOnPath(dest, dir, run, distance, dt);
        return false;
    }

    // Find a path and start following it.
    _path = createPath(pf, position(), dest);
    if (!_path) {
        // Either end is off the walkmesh, no route exists, or every path slot
        // is in use. Count it so callers can give up via navigationFailed().
        if (_pathRequestFailures < kMaxPathRequestFailures) {
            ++_pathRequestFailures;
        }
        return false;
    }
    _pathDestination = dest;
    _pathBarrierRevision = pf.barrierRevision;
    _pathRequestFailures = 0;
    if (_sideStepTime <= 0.0f) {
        _pathVelocity = {0.0f, 0.0f, 0.0f};
    }
    _steeringStarted = false;

    return navigateTo(dest, run, distance, dt);
}

void Creature::advanceOnPath(const glm::vec3 &dest, const glm::vec3 &dir, bool run, float distance, float dt) {
    setMovementType(run ? Creature::MovementType::Run : Creature::MovementType::Walk);
    _game.module()->area()->moveCreature(
        _game.getObjectById<Creature>(_id), dir, run, dt, getDistanceTo(dest));

    // Report a door that obstructed this step. A door can stop the creature
    // from making progress while the slide in moveCreature still produces
    // some sideways motion, so this is keyed on the recorded obstruction
    // rather than on whether the step moved the creature at all.
    dispatchBlockedEvent();
}

void Creature::clearPath() {
    _sideStepTime = 0.0f;
    _stuckForce = glm::vec3(0.0f);
    _replanPending = false;
    if (!_path) {
        return;
    }

    auto module = _game.module();
    if (module && module->area()) {
        releasePath(module->area()->pathfinder(), *_path);
    }
    _path = std::nullopt;
}

void Creature::dispatchBlockedEvent() {
    if (_blockingDoorId == script::kObjectInvalid) {
        // Nothing obstructed this step. Re-arm, so meeting the same door again
        // later reports again.
        _blockedEventDoorId = script::kObjectInvalid;
        return;
    }
    if (_blockedEventDoorId == _blockingDoorId) {
        // Still the same obstruction that was already reported.
        return;
    }
    _blockedEventDoorId = _blockingDoorId;
    runBlockedScript(_blockingDoorId);
}

std::string Creature::getAnimationName(AnimationType anim) const {
    std::string result;
    switch (anim) {
    case AnimationType::LoopingPause:
        return getPauseAnimation();
    case AnimationType::LoopingPause2:
        return getFirstIfCreatureModel("cpause2", "pause2");
    case AnimationType::LoopingListen:
        return "listen";
    case AnimationType::LoopingMeditate:
        return "meditate";
    case AnimationType::LoopingTalkNormal:
        return "tlknorm";
    case AnimationType::LoopingTalkPleading:
        return "tlkplead";
    case AnimationType::LoopingTalkForceful:
        return "tlkforce";
    case AnimationType::LoopingTalkLaughing:
        return getFirstIfCreatureModel("", "tlklaugh");
    case AnimationType::LoopingTalkSad:
        return "tlksad";
    case AnimationType::LoopingPauseTired:
        return "pausetrd";
    case AnimationType::LoopingFlirt:
        return "flirt";
    case AnimationType::LoopingUseComputer:
        return "usecomplp";
    case AnimationType::LoopingDance:
        return "dance";
    case AnimationType::LoopingDance1:
        return "dance1";
    case AnimationType::LoopingHorror:
        return "horror";
    case AnimationType::LoopingDeactivate:
        return getFirstIfCreatureModel("", "deactivate");
    case AnimationType::LoopingSpasm:
        return getFirstIfCreatureModel("cspasm", "spasm");
    case AnimationType::LoopingSleep:
        return "sleep";
    case AnimationType::LoopingProne:
        return "prone";
    case AnimationType::LoopingPause3:
        return getFirstIfCreatureModel("", "pause3");
    case AnimationType::LoopingWeld:
        return "weld";
    case AnimationType::LoopingDead:
        return getDeadAnimation();
    case AnimationType::LoopingDeadProne:
        return getFirstIfCreatureModel("cdead", "dead3");
    case AnimationType::LoopingTalkInjured:
        return "talkinj";
    case AnimationType::LoopingListenInjured:
        return "listeninj";
    case AnimationType::LoopingTreatInjured:
        return "treatinjlp";
    case AnimationType::LoopingUnlockDoor:
        return "unlockdr";
    case AnimationType::LoopingClosed:
        return "closed";
    case AnimationType::LoopingStealth:
        return "stealth";
    case AnimationType::FireForgetHeadTurnLeft:
        return getFirstIfCreatureModel("chturnl", "hturnl");
    case AnimationType::FireForgetHeadTurnRight:
        return getFirstIfCreatureModel("chturnr", "hturnr");
    case AnimationType::FireForgetSalute:
        return "salute";
    case AnimationType::FireForgetBow:
        return "bow";
    case AnimationType::FireForgetGreeting:
        return "greeting";
    case AnimationType::FireForgetTaunt:
        return getFirstIfCreatureModel("ctaunt", "taunt");
    case AnimationType::FireForgetDiveRoll:
        // Row 567 of K2 animations.2da, the one animation the shipped scripts
        // ever ask PlayOverlayAnimation for. K1 has neither the clip nor the
        // constant.
        return getFirstIfCreatureModel("cdiveroll", "diveroll");
    case AnimationType::FireForgetVictory1:
        return getFirstIfCreatureModel("cvictory", "victory");
    case AnimationType::FireForgetInject:
        return "inject";
    case AnimationType::FireForgetUseComputer:
        return "usecomp";
    case AnimationType::FireForgetPersuade:
        return "persuade";
    case AnimationType::FireForgetActivate:
        return "activate";
    case AnimationType::LoopingChoke:
        return "choke";
    case AnimationType::FireForgetTreatInjured:
        return "treatinj";
    case AnimationType::FireForgetOpen:
        return "open";
    case AnimationType::LoopingReady:
        return getAnimationName(CombatAnimation::Ready, getWieldType(), 0);

    case AnimationType::LoopingWorship:
    case AnimationType::LoopingGetLow:
    case AnimationType::LoopingGetMid:
    case AnimationType::LoopingPauseDrunk:
    case AnimationType::LoopingKneelTalkAngry:
    case AnimationType::LoopingKneelTalkSad:
    case AnimationType::LoopingCheckBody:
    case AnimationType::LoopingSitAndMeditate:
    case AnimationType::LoopingSitChair:
    case AnimationType::LoopingSitChairDrink:
    case AnimationType::LoopingSitChairPazak:
    case AnimationType::LoopingSitChairComp1:
    case AnimationType::LoopingSitChairComp2:
    case AnimationType::LoopingRage:
    case AnimationType::LoopingChokeWorking:
    case AnimationType::LoopingMeditateStand:
    case AnimationType::FireForgetPauseScratchHead:
    case AnimationType::FireForgetPauseBored:
    case AnimationType::FireForgetVictory2:
    case AnimationType::FireForgetVictory3:
    case AnimationType::FireForgetThrowHigh:
    case AnimationType::FireForgetThrowLow:
    case AnimationType::FireForgetCustom01:
    case AnimationType::FireForgetForceCast:
    case AnimationType::FireForgetScream:
    default:
        debug("CreatureAnimationResolver: unsupported animation type: " + std::to_string(static_cast<int>(anim)));
        return "";
    }
}

std::string Creature::getDieAnimation() const {
    return getFirstIfCreatureModel("cdie", "die");
}

std::string Creature::getFirstIfCreatureModel(std::string creatureAnim, std::string elseAnim) const {
    return _modelType == Creature::ModelType::Creature ? std::move(creatureAnim) : std::move(elseAnim);
}

std::string Creature::getDeadAnimation() const {
    return getFirstIfCreatureModel("cdead", "dead");
}

std::string Creature::getPauseAnimation() const {
    if (_modelType == Creature::ModelType::Creature)
        return "cpause1";

    // TODO: if (_lowHP) return "pauseinj"

    if (_combatState.active) {
        WeaponType type = WeaponType::None;
        WeaponWield wield = WeaponWield::None;
        getWeaponInfo(type, wield);

        int wieldNumber = getWeaponWieldNumber(wield);
        return str(boost::format("g%dr1") % wieldNumber);
    }

    return "pause1";
}

bool Creature::getWeaponInfo(WeaponType &type, WeaponWield &wield) const {
    std::shared_ptr<Item> item(getEquippedItem(InventorySlots::rightWeapon));
    if (item) {
        type = item->weaponType();
        wield = item->weaponWield();
        return true;
    }

    return false;
}

int Creature::getWeaponWieldNumber(WeaponWield wield) const {
    switch (wield) {
    case WeaponWield::StunBaton:
        return 1;
    case WeaponWield::SingleSword:
        return getOffhandAttackWeapon() ? 4 : 2;
    case WeaponWield::DoubleBladedSword:
        return 3;
    case WeaponWield::BlasterPistol:
        return getOffhandAttackWeapon() ? 6 : 5;
    case WeaponWield::BlasterRifle:
        return 7;
    case WeaponWield::HeavyWeapon:
        return 9;
    default:
        return 8;
    }
}

int Creature::getRelativeWeaponSize(const Item &weapon) const {
    if (_size == CreatureSize::Invalid ||
        weapon.weaponSize() == CreatureSize::Invalid) {
        return -10;
    }

    int relativeSize = static_cast<int>(weapon.weaponSize()) -
                       static_cast<int>(_size);
    return relativeSize >= -2 && relativeSize <= 1 ? relativeSize : -10;
}

int Creature::getTwoWeaponAttackPenalty(
    const Item *weapon,
    bool offHand,
    int *smallOffhandBonus) const {

    if (smallOffhandBonus) {
        *smallOffhandBonus = 0;
    }

    auto mainHand = getEquippedItem(InventorySlots::rightWeapon);
    if (!mainHand || mainHand->weaponType() == WeaponType::None) {
        return 0;
    }

    auto offHandWeapon = getOffhandAttackWeapon();
    bool doubleBladed = offHandWeapon == mainHand &&
                        mainHand->weaponWield() == WeaponWield::DoubleBladedSword;
    if (!offHandWeapon || offHandWeapon->weaponType() == WeaponType::None) {
        return 0;
    }

    if (offHand) {
        if (weapon != offHandWeapon.get()) {
            return 0;
        }
        if (hasEffectiveFeat(FeatType::AdvancedDoubleWeaponFighting)) {
            return 2;
        }
        if (hasEffectiveFeat(FeatType::DoubleWeaponFighting)) {
            return 4;
        }
        if (hasEffectiveFeat(FeatType::Ambidexterity)) {
            return 6;
        }
        return 10;
    }

    if (weapon != mainHand.get()) {
        return 0;
    }

    bool balanced = doubleBladed;
    if (!balanced) {
        if (hasEffectiveFeat(static_cast<FeatType>(tactical_abilities::kFeatMasteryDualWield))) {
            balanced = true;
        } else {
            int relativeSize = getRelativeWeaponSize(
                mainHand->isRanged() ? *mainHand : *offHandWeapon);
            balanced = mainHand->isRanged() ? relativeSize <= -1 : relativeSize == -1;
        }
    }

    if (balanced && smallOffhandBonus) {
        *smallOffhandBonus = 2;
    }

    int penalty = balanced ? 4 : 6;
    if (hasEffectiveFeat(FeatType::AdvancedDoubleWeaponFighting)) {
        penalty -= 4;
    } else if (hasEffectiveFeat(FeatType::DoubleWeaponFighting)) {
        penalty -= 2;
    }
    return penalty;
}

int Creature::getDuelingBonus() const {
    if (!isSingleWeaponWield()) {
        return 0;
    }

    if (hasEffectiveFeat(FeatType::MasterDueling)) {
        return 3;
    }
    if (hasEffectiveFeat(FeatType::ImprovedDueling)) {
        return 2;
    }
    return hasEffectiveFeat(FeatType::Dueling) ? 1 : 0;
}

std::string Creature::getWalkAnimation() const {
    return getFirstIfCreatureModel("cwalk", "walk");
}

std::string Creature::getRunAnimation() const {
    if (_modelType == Creature::ModelType::Creature)
        return "crun";

    // TODO: if (_lowHP) return "runinj"

    if (_combatState.active) {
        WeaponType type = WeaponType::None;
        WeaponWield wield = WeaponWield::None;
        getWeaponInfo(type, wield);

        switch (wield) {
        case WeaponWield::SingleSword:
            return isSlotEquipped(InventorySlots::leftWeapon) ? "runds" : "runss";
        case WeaponWield::DoubleBladedSword:
            return "runst";
        case WeaponWield::BlasterRifle:
        case WeaponWield::HeavyWeapon:
            return "runrf";
        default:
            break;
        }
    }

    return "run";
}

std::string Creature::getTalkNormalAnimation() const {
    return "tlknorm";
}

std::string Creature::getHeadTalkAnimation() const {
    return "talk";
}

static std::string formatCombatAnimation(const std::string &format, CreatureWieldType wield, int variant) {
    return str(boost::format(format) % static_cast<int>(wield) % variant);
}

std::string Creature::getAnimationName(CombatAnimation anim, CreatureWieldType wield, int variant) const {
    switch (anim) {
    case CombatAnimation::Draw:
        return getFirstIfCreatureModel("", formatCombatAnimation("g%dw%d", wield, 1));
    case CombatAnimation::Ready:
        return getFirstIfCreatureModel("creadyr", formatCombatAnimation("g%dr%d", wield, 1));
    case CombatAnimation::Attack:
        return getFirstIfCreatureModel("g0a1", formatCombatAnimation("g%da%d", wield, variant));
    case CombatAnimation::Damage:
        return getFirstIfCreatureModel("cdamages", formatCombatAnimation("g%dd%d", wield, variant));
    case CombatAnimation::Dodge:
        return getFirstIfCreatureModel("cdodgeg", formatCombatAnimation("g%dg%d", wield, variant));
    case CombatAnimation::MeleeAttack:
        return getFirstIfCreatureModel("m0a1", formatCombatAnimation("m%da%d", wield, variant));
    case CombatAnimation::MeleeDamage:
        return getFirstIfCreatureModel("cdamages", formatCombatAnimation("m%dd%d", wield, variant));
    case CombatAnimation::MeleeDodge:
        return getFirstIfCreatureModel("cdodgeg", formatCombatAnimation("m%dg%d", wield, variant));
    case CombatAnimation::CinematicMeleeAttack:
        return formatCombatAnimation("c%da%d", wield, variant);
    case CombatAnimation::CinematicMeleeDamage:
        return formatCombatAnimation("c%dd%d", wield, variant);
    case CombatAnimation::CinematicMeleeParry:
        return formatCombatAnimation("c%dp%d", wield, variant);
    case CombatAnimation::BlasterAttack:
        return getFirstIfCreatureModel("b0a1", formatCombatAnimation("b%da%d", wield, variant));
    default:
        return "";
    }
}

std::string Creature::getActiveAnimationName() const {
    auto model = std::dynamic_pointer_cast<ModelSceneNode>(_sceneNode);
    if (!model)
        return "";

    return model->activeAnimationName();
}

std::shared_ptr<ModelSceneNode> Creature::buildModel() {
    std::string modelName(getBodyModelName());
    if (modelName.empty()) {
        return nullptr;
    }
    std::shared_ptr<Model> model(_services.resource.models.get(modelName));
    if (!model) {
        return nullptr;
    }
    auto &sceneGraph = _services.scene.graphs.get(_sceneName);
    auto sceneNode = sceneGraph.newModel(*model, ModelUsage::Creature);
    sceneNode->setDrawDistance(_game.options().graphics.drawDistance);
    sceneNode->setAnimationEventListener(*this);

    return sceneNode;
}

void Creature::finalizeModel(ModelSceneNode &body) {
    auto &sceneGraph = _services.scene.graphs.get(_sceneName);

    // Body texture

    if (!_envmap.empty()) {
        if (_envmap == "default") {
            body.setEnvironmentMap(&_services.graphics.textureRegistry.get(TextureName::defaultCubemapRgb));
        } else {
            body.setEnvironmentMap(_services.resource.textures.get(_envmap, TextureUsage::EnvironmentMap).get());
        }
    }
    std::string bodyTextureName(getBodyTextureName());
    if (!bodyTextureName.empty()) {
        std::shared_ptr<Texture> texture(_services.resource.textures.get(bodyTextureName, TextureUsage::MainTex));
        if (texture) {
            body.setMainTexture(texture.get());
        }
    }

    // Mask

    std::shared_ptr<Model> maskModel;
    std::string maskModelName(getMaskModelName());
    if (!maskModelName.empty()) {
        maskModel = _services.resource.models.get(maskModelName);
    }

    // Head

    std::string headModelName(getHeadModelName());
    if (!headModelName.empty()) {
        std::shared_ptr<Model> headModel(_services.resource.models.get(headModelName));
        if (headModel) {
            std::shared_ptr<ModelSceneNode> headSceneNode(sceneGraph.newModel(*headModel, ModelUsage::Creature));
            body.attach(g_headHookNode, *headSceneNode);
            if (maskModel) {
                auto maskSceneNode = sceneGraph.newModel(*maskModel, ModelUsage::Equipment);
                headSceneNode->attach(g_maskHookNode, *maskSceneNode);
            }
        }
    }

    // Right weapon

    std::string rightWeaponModelName(getWeaponModelName(InventorySlots::rightWeapon));
    if (!rightWeaponModelName.empty()) {
        std::shared_ptr<Model> weaponModel(_services.resource.models.get(rightWeaponModelName));
        if (weaponModel) {
            std::shared_ptr<ModelSceneNode> weaponSceneNode(sceneGraph.newModel(*weaponModel, ModelUsage::Equipment));
            body.attach(g_rightHandNode, *weaponSceneNode);
            if (weaponModel->classification() == MdlClassification::lightsaber) {
                weaponSceneNode->playAnimation((_lightsabersPowered || _combatState.active) && !_dead ? "powered" : "off");
            }
        }
    }

    // Left weapon

    std::string leftWeaponModelName(getWeaponModelName(InventorySlots::leftWeapon));
    if (!leftWeaponModelName.empty()) {
        std::shared_ptr<Model> weaponModel(_services.resource.models.get(leftWeaponModelName));
        if (weaponModel) {
            std::shared_ptr<ModelSceneNode> weaponSceneNode(sceneGraph.newModel(*weaponModel, ModelUsage::Equipment));
            body.attach(g_leftHandNode, *weaponSceneNode);
            if (weaponModel->classification() == MdlClassification::lightsaber) {
                weaponSceneNode->playAnimation((_lightsabersPowered || _combatState.active) && !_dead ? "powered" : "off");
            }
        }
    }

    _saberStowedRight = false;
    _saberStowedLeft = false;
    updateLightsaberStow(body, true);

    // Record pristine pre-order mesh textures (excluding attached weapons/masks)
    // and apply vanilla Dark Side head textures or procedural species corruption.
    _originalMeshTextures.clear();
    _speciesVisualTextures.clear();
    auto collectMeshes = [&](auto &self, scene::SceneNode &node) -> void {
        if (&node != &body && node.type() == SceneNodeType::Model) {
            auto &subModel = static_cast<ModelSceneNode &>(node);
            if (subModel.usage() == ModelUsage::Equipment) {
                return;
            }
        }
        if (node.type() == SceneNodeType::Mesh) {
            auto &meshNode = static_cast<MeshSceneNode &>(node);
            if (meshNode.model().usage() != ModelUsage::Equipment) {
                _originalMeshTextures.emplace_back(&meshNode, const_cast<Texture *>(meshNode.diffuseTexture()));
            }
        }
        for (auto *child : node.children()) {
            if (child) {
                self(self, *child);
            }
        }
    };
    collectMeshes(collectMeshes, body);
    applySpeciesAndDarkSideTextures();
}

void Creature::applySpeciesAndDarkSideTextures() {
    if (_originalMeshTextures.empty()) {
        return;
    }
    int stage = darkSideStage();
    int lightStage = (stage > 0) ? 0 : lightSideStage();
    const SpeciesSpec *speciesSpec = !_speciesLook.empty() ? findPlayableSpecies(_speciesLook.speciesId) : nullptr;
    if (stage == 0 && lightStage == 0 && (!speciesSpec || (speciesSpec->id == "human" && _speciesLook.skinVariant == 0))) {
        for (const auto &[meshNode, origTex] : _originalMeshTextures) {
            if (origTex) {
                meshNode->setLocalMainTexture(origTex);
            }
        }
        _speciesVisualTextures.clear();
        return;
    }

    const SpeciesSpec *effectiveSpec = speciesSpec ? speciesSpec : findPlayableSpecies("human");
    if (!effectiveSpec) {
        return;
    }
    uint8_t skinVar = speciesSpec ? _speciesLook.skinVariant : 0;
    uint8_t accentVar = speciesSpec ? _speciesLook.accentVariant : 0;
    bool heavyPalette = !effectiveSpec->palettes.empty() &&
                        effectiveSpec->palettes[skinVar % effectiveSpec->palettes.size()].hueBlend > 0.35f;

    // Resolve vanilla BioWare / Obsidian authored Dark Side head texture when stage > 0.
    std::shared_ptr<Texture> authoredDarkHeadTex;
    if (stage > 0 && effectiveSpec->authoredDarkBase && _modelType == ModelType::Character) {
        std::string headModel = getHeadModelName();
        std::vector<std::string> candidates;
        if (auto heads = _services.resource.twoDas.get("heads"); heads && !headModel.empty()) {
            int resolvedRow = _speciesLook.empty() ? headRow() : -1;
            if (resolvedRow < 0 || resolvedRow >= heads->getRowCount()) {
                for (int r = 0; r < heads->getRowCount(); ++r) {
                    if (boost::iequals(heads->getString(r, "head"), headModel)) {
                        resolvedRow = r;
                        break;
                    }
                }
            }
            if (resolvedRow >= 0 && resolvedRow < heads->getRowCount()) {
                auto addCol = [&](const char *col) {
                    std::string v = boost::to_lower_copy(heads->getString(resolvedRow, col));
                    if (!v.empty()) {
                        candidates.push_back(std::move(v));
                    }
                };
                if (stage >= 4) addCol("headtexvvve");
                if (stage >= 3) addCol("headtexvve");
                if (stage >= 2) addCol("headtexve");
                if (stage >= 1) addCol("headtexe");
            }
        }
        for (auto &c : resolveAuthoredHeadDarkCandidates(headModel, stage)) {
            candidates.push_back(std::move(c));
        }
        for (const auto &cand : candidates) {
            if (auto tex = _services.resource.textures.get(cand, TextureUsage::MainTex)) {
                authoredDarkHeadTex = std::move(tex);
                break;
            }
        }
    }

    auto classifyMesh = [&](const MeshSceneNode &meshNode) -> std::optional<CorruptionRegion> {
        std::string n = boost::to_lower_copy(meshNode.modelNode().name());
        bool isSubHeadModel = (_sceneNode != nullptr && &meshNode.model() != _sceneNode.get());
        const bool isEyeballMesh =
            meshNode.model().usage() == ModelUsage::Creature &&
            !meshNode.modelNode().isSkinMesh() &&
            n.find("eye") != std::string::npos &&
            n.find("lid") == std::string::npos &&
            n.find("brow") == std::string::npos &&
            n.find("lash") == std::string::npos &&
            n.find("socket") == std::string::npos &&
            n.find("_g") == std::string::npos;
        if (isEyeballMesh) {
            return (isSubHeadModel || effectiveSpec->tier != SpeciesTier::Tier1FullArmor)
                       ? std::optional<CorruptionRegion>(CorruptionRegion::Eyeball)
                       : std::nullopt;
        }
        if ((n.size() >= 2 && n.compare(n.size() - 2, 2, "_g") == 0) ||
            (n.find("hair") != std::string::npos &&
             effectiveSpec->darkSideMode != DarkSideMode::FurredDarkPelt &&
             effectiveSpec->id != "twilek" &&
             effectiveSpec->id != "rodian") ||
            n.find("teeth") != std::string::npos ||
            n.find("tth") != std::string::npos ||
            n.find("tongue") != std::string::npos ||
            n.find("neckwear") != std::string::npos ||
            n.find("helmet") != std::string::npos ||
            n.find("mask") != std::string::npos ||
            n.find("visor") != std::string::npos ||
            n.find("goggle") != std::string::npos ||
            n.find("airtank") != std::string::npos ||
            n.find("cape") != std::string::npos) {
            return std::nullopt;
        }
        if (n.find("lid") != std::string::npos &&
            (n.find("eye") != std::string::npos || n == "l_lid" || n == "r_lid")) {
            return (isSubHeadModel || effectiveSpec->tier != SpeciesTier::Tier1FullArmor)
                       ? std::optional<CorruptionRegion>(CorruptionRegion::Eyelid)
                       : std::nullopt;
        }
        if (n.rfind("head", 0) == 0 || n.rfind("face", 0) == 0 ||
            n.rfind("tent", 0) == 0 || n.find("_ear_") != std::string::npos ||
            (effectiveSpec->id == "selkath" && (n == "selkath" || n == "larm" || n == "rarm")) ||
            (n == "hair" &&
             (effectiveSpec->id == "twilek" ||
              effectiveSpec->id == "rodian" ||
              effectiveSpec->darkSideMode == DarkSideMode::FurredDarkPelt))) {
            return CorruptionRegion::Skin;
        }
        if (effectiveSpec->tier == SpeciesTier::Tier2FixedAttire &&
            (effectiveSpec->darkSideMode == DarkSideMode::FurredDarkPelt ||
             effectiveSpec->darkSideMode == DarkSideMode::MaskedWeathering)) {
            return CorruptionRegion::Skin;
        }
        return std::nullopt;
    };

    std::vector<std::shared_ptr<Texture>> nextVisualTextures;
    if (authoredDarkHeadTex) {
        nextVisualTextures.push_back(authoredDarkHeadTex);
    }

    std::unordered_map<std::string, std::shared_ptr<Texture>> cacheByKey;
    for (const auto &[meshNode, origTex] : _originalMeshTextures) {
        if (!origTex) {
            continue;
        }
        bool isSubHeadModel = (_sceneNode != nullptr && &meshNode->model() != _sceneNode.get());

        // Vanilla human (or un-tinted Zabrak/Echani/Miraluka with default palette) at Dark Side stage > 0:
        // apply BioWare/Obsidian authored head texture verbatim across the entire head model.
        if (isSubHeadModel && authoredDarkHeadTex && skinVar == 0 && !heavyPalette) {
            meshNode->setLocalMainTexture(authoredDarkHeadTex);
            continue;
        }

        auto region = classifyMesh(*meshNode);
        if (!region) {
            meshNode->setLocalMainTexture(origTex);
            continue;
        }

        bool useAuthoredBase = (isSubHeadModel && static_cast<bool>(authoredDarkHeadTex));
        Texture *sourceTex = useAuthoredBase ? authoredDarkHeadTex.get() : origTex;
        int texLightStage = (*region == CorruptionRegion::Eyeball || effectiveSpec->id == "human") ? lightStage : 0;
        std::string key = sourceTex->name() + "|" + effectiveSpec->id + "|" +
                          std::to_string(skinVar) + "|" + std::to_string(accentVar) + "|" +
                          std::to_string(stage) + "|" + std::to_string(texLightStage) + "|" +
                          std::to_string(static_cast<int>(*region)) +
                          (useAuthoredBase ? "|A" : "|P");
        auto it = cacheByKey.find(key);
        if (it == cacheByKey.end()) {
            std::string synName = "__species:" + key;
            auto syn = synthesizeSpeciesTexture(
                *sourceTex, synName, *effectiveSpec, skinVar, accentVar,
                stage, *region, useAuthoredBase, texLightStage);
            it = cacheByKey.emplace(key, std::move(syn)).first;
            if (it->second) {
                nextVisualTextures.push_back(it->second);
            }
        }
        if (it->second) {
            meshNode->setLocalMainTexture(it->second);
        } else {
            meshNode->setLocalMainTexture(origTex);
        }
    }
    _speciesVisualTextures = std::move(nextVisualTextures);
}

CreaturePresentation Creature::presentation() const {
    if (_presentation) return *_presentation;
    CreaturePresentation result;
    result.gender = static_cast<int>(_gender);
    result.appearance = _appearance;
    auto body = getEquippedItem(InventorySlots::body);
    if (body && !body->baseBodyVariation().empty()) {
        auto variation = boost::to_lower_copy(body->baseBodyVariation());
        result.bodyVariation = variation.front() - 'a';
        result.textureVariation = body->textureVariation();
    }
    return result;
}

void Creature::setPresentation(const CreaturePresentation &presentation) {
    if (!isPresentationOnly()) {
        throw std::logic_error("Visual tuples require a presentation-only creature");
    }
    if (presentation.appearance < 0 || presentation.appearance > 65535 ||
        presentation.gender < 0 || presentation.gender > static_cast<int>(Gender::None) ||
        presentation.bodyVariation < 0 || presentation.bodyVariation >= 26 ||
        presentation.textureVariation < 0 || presentation.textureVariation > 255) {
        throw std::invalid_argument("Invalid creature presentation");
    }
    _presentation = presentation;
    _appearance = presentation.appearance;
    _gender = static_cast<Gender>(presentation.gender);
}

std::string Creature::getBodyModelName() const {
    const SpeciesSpec *speciesSpec = !_speciesLook.empty() ? findPlayableSpecies(_speciesLook.speciesId) : nullptr;
    if (speciesSpec && (speciesSpec->tier == SpeciesTier::Tier2FixedAttire || speciesSpec->tier == SpeciesTier::Tier3CreatureModel)) {
        if (_gender == Gender::Female && !speciesSpec->fixedFemaleBodyModel.empty()) {
            return speciesSpec->fixedFemaleBodyModel;
        }
        return speciesSpec->fixedMaleBodyModel;
    }

    std::string column;
    int effectiveApp = _appearance;
    if (speciesSpec &&
        (speciesSpec->tier == SpeciesTier::Tier1FullArmor || speciesSpec->tier == SpeciesTier::Tier3CreatureModel)) {
        effectiveApp = resolveSpeciesFemaleBody(_gender, *speciesSpec, _speciesLook)
                           ? speciesSpec->k1k2FemaleBodyApp
                           : speciesSpec->k1k2MaleBodyApp;
    }

    if (_modelType == Creature::ModelType::Character) {
        column = "model";

        std::shared_ptr<Item> bodyItem(getEquippedItem(InventorySlots::body));
        if (_replicaBodyVariation >= 0) {
            column += static_cast<char>('a' + _replicaBodyVariation);
        } else if (_presentation) {
            column += static_cast<char>('a' + _presentation->bodyVariation);
        } else if (bodyItem) {
            std::string baseBodyVar(bodyItem->baseBodyVariation());
            column += baseBodyVar;
        } else {
            column += "a";
        }

    } else {
        column = "race";
    }

    std::shared_ptr<TwoDA> appearance(_services.resource.twoDas.get("appearance"));
    if (!appearance) {
        throw ResourceNotFoundException("appearance 2DA not found");
    }
    if (effectiveApp < 0 || effectiveApp >= appearance->getRowCount()) {
        effectiveApp = _appearance;
    }

    std::string modelName(appearance->getString(effectiveApp, column));
    boost::to_lower(modelName);

    return modelName;
}

std::string Creature::getBodyTextureName() const {
    const SpeciesSpec *speciesSpec = !_speciesLook.empty() ? findPlayableSpecies(_speciesLook.speciesId) : nullptr;
    if (speciesSpec && (speciesSpec->tier == SpeciesTier::Tier2FixedAttire || speciesSpec->tier == SpeciesTier::Tier3CreatureModel)) {
        if (_gender == Gender::Female && !speciesSpec->fixedFemaleBodyTex.empty()) {
            return speciesSpec->fixedFemaleBodyTex;
        }
        return speciesSpec->fixedMaleBodyTex;
    }

    std::string column;
    std::shared_ptr<Item> bodyItem(getEquippedItem(InventorySlots::body));
    int effectiveApp = _appearance;
    if (speciesSpec &&
        (speciesSpec->tier == SpeciesTier::Tier1FullArmor || speciesSpec->tier == SpeciesTier::Tier3CreatureModel)) {
        effectiveApp = resolveSpeciesFemaleBody(_gender, *speciesSpec, _speciesLook)
                           ? speciesSpec->k1k2FemaleBodyApp
                           : speciesSpec->k1k2MaleBodyApp;
    }

    if (_modelType == Creature::ModelType::Character) {
        column = "tex";

        if (_replicaBodyVariation >= 0) {
            column += static_cast<char>('a' + _replicaBodyVariation);
        } else if (_presentation) {
            column += static_cast<char>('a' + _presentation->bodyVariation);
        } else if (bodyItem) {
            std::string baseBodyVar(bodyItem->baseBodyVariation());
            column += baseBodyVar;
        } else {
            column += "a";
        }
    } else {
        column = "racetex";
    }

    std::shared_ptr<TwoDA> appearance(_services.resource.twoDas.get("appearance"));
    if (!appearance) {
        throw ResourceNotFoundException("appearance 2DA not found");
    }
    if (effectiveApp < 0 || effectiveApp >= appearance->getRowCount()) {
        effectiveApp = _appearance;
    }

    std::string texName(boost::to_lower_copy(appearance->getString(effectiveApp, column)));
    if (texName.empty())
        return "";

    if (_modelType == Creature::ModelType::Character) {
        bool texFound = false;
        if (_replicaTextureVariation >= 0 || _presentation || bodyItem) {
            auto variation = _replicaTextureVariation >= 0 ? _replicaTextureVariation
                             : _presentation               ? _presentation->textureVariation
                                                           : bodyItem->textureVariation();
            std::string tmp(str(boost::format("%s%02d") % texName % variation));
            std::shared_ptr<Texture> texture(_services.resource.textures.get(tmp, TextureUsage::MainTex));
            if (texture ||
                _services.resource.resources.find(ResourceId(tmp, ResType::Tpc)).has_value() ||
                _services.resource.resources.find(ResourceId(tmp, ResType::Tga)).has_value()) {
                texName = std::move(tmp);
                texFound = true;
            }
        }
        if (!texFound) {
            texName += "01";
        }
    }

    return texName;
}

std::string Creature::getHeadModelName() const {
    if (_modelType != Creature::ModelType::Character) {
        return "";
    }
    if (!_speciesLook.empty()) {
        if (const SpeciesSpec *speciesSpec = findPlayableSpecies(_speciesLook.speciesId)) {
            if (speciesSpec->tier == SpeciesTier::Tier2FixedAttire ||
                speciesSpec->tier == SpeciesTier::Tier3CreatureModel) {
                return "";
            }
            if (!_speciesLook.headResRef.empty()) {
                return boost::to_lower_copy(_speciesLook.headResRef);
            }
            return (_gender == Gender::Female && !speciesSpec->defaultFemaleHead.empty())
                       ? speciesSpec->defaultFemaleHead
                       : speciesSpec->defaultMaleHead;
        }
    }
    std::shared_ptr<TwoDA> appearance(_services.resource.twoDas.get("appearance"));
    if (!appearance) {
        throw ResourceNotFoundException("appearance 2DA not found");
    }
    int headIdx = _headOverride ? *_headOverride : appearance->getInt(_appearance, "normalhead", -1);
    if (headIdx == -1) {
        return "";
    }
    std::shared_ptr<TwoDA> heads(_services.resource.twoDas.get("heads"));
    if (!heads) {
        throw ResourceNotFoundException("heads 2DA not found");
    }

    std::string modelName(heads->getString(headIdx, "head"));
    boost::to_lower(modelName);

    return modelName;
}

int Creature::headRow() const {
    if (_headOverride) {
        return *_headOverride;
    }
    std::shared_ptr<TwoDA> appearance(_services.resource.twoDas.get("appearance"));
    return appearance ? appearance->getInt(_appearance, "normalhead", -1) : -1;
}

void Creature::setHeadOverride(int headRow) {
    if (_headOverride && *_headOverride == headRow) {
        return;
    }
    _headOverride = headRow;
    if (_sceneNode) {
        updateModel();
    }
}

void Creature::setReplicaBodyLook(int bodyVariation, int textureVariation) {
    if (_replicaBodyVariation == bodyVariation && _replicaTextureVariation == textureVariation) {
        return;
    }
    _replicaBodyVariation = bodyVariation;
    _replicaTextureVariation = textureVariation;
    if (_sceneNode) {
        updateModel();
    }
}

void Creature::setSceneHiddenEquipment(bool weapons, bool headItem) {
    if (_sceneHideWeapons == weapons && _sceneHideHeadItem == headItem) {
        return;
    }
    _sceneHideWeapons = weapons;
    _sceneHideHeadItem = headItem;
    updateModel();
}

std::string Creature::getMaskModelName() const {
    if (_sceneHideHeadItem) {
        return "";
    }
    std::shared_ptr<Item> headItem(getEquippedItem(InventorySlots::head));
    if (!headItem)
        return "";

    std::string modelName(boost::to_lower_copy(headItem->itemClass()));
    modelName += str(boost::format("_%03d") % headItem->modelVariation());

    return modelName;
}

std::string Creature::getWeaponModelName(int slot) const {
    if (_sceneHideWeapons) {
        return "";
    }
    std::shared_ptr<Item> bodyItem(getEquippedItem(slot));
    if (!bodyItem)
        return "";

    std::string modelName(bodyItem->itemClass());
    boost::to_lower(modelName);

    modelName += str(boost::format("_%03d") % bodyItem->modelVariation());

    return modelName;
}

void Creature::deserialize(
    const resource::Gff &gff,
    const SerializedIdentityContext &identityContext) {
    std::string templateRes;
    if (!identityContext.isSerializedState() &&
        gff.readResRef(templateRes, "TemplateResRef")) {
        if (auto utc = _services.resource.gffs.get(templateRes, ResType::Utc)) {
            deserializeAll(
                *utc,
                SerializedIdentityContext::templateResource(templateRes));
        }
    }
    deserializeAll(gff, identityContext);

    restoreSerializedVitality();

    updateTransform();
    loadAppearance();
}

void Creature::deserializeAll(
    const resource::Gff &gff,
    const SerializedIdentityContext &identityContext) {
    Object::deserialize(gff, identityContext);

    // Retail reads IsPC before post-processing hit points. A player character
    // remains an incapacitated, resumable runtime object through 0..-9 HP and
    // becomes truly dead only at -10 HP.
    gff.readBool(_isPC, "IsPC");
    gff.readInt(_assignedPuppet, "AssignedPup");
    gff.readBool(_stealthMode, "StealthMode");

    // index into racialtypes.2da
    gff.readEnum(_race, "Race");

    // index into subrace.2da
    gff.readEnum(_subrace, "SubraceIndex");

    // index into appearance.2da
    gff.readEnum(_appearance, "Appearance_Type");

    // Savegames keep the visible disguise appearance in Appearance_Type and
    // the normal appearance separately. Restore this before equipped items
    // are loaded, so equipping a saved disguise does not overwrite it.
    _disguised = false;
    _appearanceBeforeDisguise = 0;
    bool disguised;
    uint16_t appearanceBeforeDisguise;
    if (gff.readBool(disguised, "PM_IsDisguised") &&
        disguised &&
        gff.readWord(appearanceBeforeDisguise, "PM_Appearance")) {
        _disguised = true;
        _appearanceBeforeDisguise = appearanceBeforeDisguise;
    }

    // in dex into gender.2da
    gff.readEnum(_gender, "Gender");

    // index into portrait.2da
    gff.readWord(_portraitId, "PortraitId");

    // index into repute.2da
    gff.readEnum(_faction, "FactionID");

    gff.readBool(_disarmable, "Disarmable");
    gff.readBool(_noPermDeath, "NoPermDeath");
    gff.readBool(_notReorienting, "NotReorienting");
    gff.readByte(_bodyVariation, "BodyVariation");
    gff.readByte(_textureVar, "TextureVar");
    gff.readBool(_partyInteract, "PartyInteract");

    // index into creaturespeed.2da
    gff.readInt(_walkRate, "WalkRate");
    uint8_t movementRate;
    if (gff.readByte(movementRate, "MovementRate")) {
        _walkRate = movementRate;
    }
    gff.readBool(_isListening, "Listening");

    gff.readByte(_naturalAC, "NaturalAC");
    gff.readShort(_forcePoints, "ForcePoints");
    if (!gff.readShort(_currentForce, "CurrentForce")) {
        // Missing: full, i.e. the base on the serialized axis.
        _currentForce = _forcePoints;
    }
    gff.readShort(_refBonus, "refbonus");
    gff.readShort(_willBonus, "willbonus");
    gff.readShort(_fortBonus, "fortbonus");
    if (gff.readByte(_goodEvil, "GoodEvil") && (_isPC || _tag.rfind("coop_guest_", 0) == 0)) {
        _alignmentVisualsEnabled = true;
    }
    gff.readInt(_activeForm, "CurrentForm");
    gff.readFloat(_challengeRating, "ChallengeRating");
    gff.readDword(_xp, "Experience");
    // COMBAT-2: charge pools a save carries (absent from blueprints and retail saves).
    setChargePools(chargePoolsFromSave(gff));
    // COND-1: exhaustion level stored alongside save record (must load before restoreSerializedVitality).
    uint8_t exhaustion = 0;
    _exhaustionLevel = gff.readByte(exhaustion, "COOPExhaustion")
                           ? std::clamp<int>(exhaustion, 0, kMaxExhaustionLevel)
                           : 0;

    gff.readResRef(_onNotice, "ScriptOnNotice");
    gff.readResRef(_onSpellAt, "ScriptSpellAt");
    gff.readResRef(_onAttacked, "ScriptAttacked");
    gff.readResRef(_onDamaged, "ScriptDamaged");
    gff.readResRef(_onDisturbed, "ScriptDisturbed");
    gff.readResRef(_onEndRound, "ScriptEndRound");
    gff.readResRef(_onEndDialogue, "ScriptEndDialogu");
    gff.readResRef(_onRested, "ScriptRested");
    gff.readResRef(_onDialogue, "ScriptDialogue");
    gff.readResRef(_onSpawn, "ScriptSpawn");
    gff.readResRef(_onDeath, "ScriptDeath");
    gff.readResRef(_onBlocked, "ScriptOnBlocked");

    // Only a saved creature record carries CreatnScrptFird; a blueprint leaves
    // the flag clear so a freshly materialized creature still spawns once.
    uint8_t spawnScriptFired = 0;
    if (gff.readByte(spawnScriptFired, "CreatnScrptFird")) {
        _spawnScriptFired = spawnScriptFired != 0;
    }

    deserializeName(gff);
    deserializeSoundSet(gff);
    deserializeBodyBag(gff);
    deserializeAttributes(gff);
    deserializePerception(gff);
    deserializeOwnedItemsAndEquipment(gff, identityContext);
    syncSuperiorityPool();
}

void Creature::deserializeName(const resource::Gff &gff) {
    gff.readLocString(_firstName, "FirstName", _services.resource.strings);
    gff.readLocString(_lastName, "LastName", _services.resource.strings);

    _name = _firstName.str();
    const std::string &last = _lastName.str();
    if (!_name.empty() && !last.empty()) {
        _name += ' ';
    }
    _name += last;
}

void Creature::deserializeSoundSet(const resource::Gff &gff) {
    gff.readWord(_soundSetId, "SoundSetFile");
    if (_soundSetId == 0xffff) {
        return;
    }

    std::shared_ptr<TwoDA> soundSetTable(_services.resource.twoDas.get("soundset"));
    if (!soundSetTable) {
        return;
    }
    std::string soundSetResRef(soundSetTable->getString(_soundSetId, "resref"));
    if (!soundSetResRef.empty()) {
        _soundSet = _services.resource.soundSets.get(soundSetResRef);
    }
}

void Creature::deserializeBodyBag(const resource::Gff &gff) {
    gff.readByte(_bodyBagId, "BodyBag");
    if (_bodyBagId == 0xFF) {
        return;
    }

    std::shared_ptr<TwoDA> bodyBags(_services.resource.twoDas.get("bodybag"));
    if (!bodyBags) {
        return;
    }
    _bodyBag.name = _services.resource.strings.getText(bodyBags->getInt(_bodyBagId, "name"));
    _bodyBag.appearance = bodyBags->getInt(_bodyBagId, "appearance");
    _bodyBag.corpse = bodyBags->getBool(_bodyBagId, "corpse");
    return;
}

void Creature::deserializeAttributes(const resource::Gff &gff) {
    CreatureAttributes &attributes = _attributes;
    {
        uint8_t value;
        if (gff.readByte(value, "Str")) {
            attributes.setAbilityScore(Ability::Strength, value);
        }
        if (gff.readByte(value, "Dex")) {
            attributes.setAbilityScore(Ability::Dexterity, value);
        }
        if (gff.readByte(value, "Con")) {
            attributes.setAbilityScore(Ability::Constitution, value);
        }
        if (gff.readByte(value, "Int")) {
            attributes.setAbilityScore(Ability::Intelligence, value);
        }
        if (gff.readByte(value, "Wis")) {
            attributes.setAbilityScore(Ability::Wisdom, value);
        }
        if (gff.readByte(value, "Cha")) {
            attributes.setAbilityScore(Ability::Charisma, value);
        }
    }

    for (const auto &clazz : gff.getList("ClassList")) {
        deserializeClass(*clazz);
    }

    int skillType = 0;
    for (const auto &skill : gff.getList("SkillList")) {
        attributes.setSkillRank(
            static_cast<SkillType>(skillType++), skill->getUint("Rank"));
    }

    for (const auto &feat : gff.getList("FeatList")) {
        auto featType = static_cast<FeatType>(feat->getUint("Feat"));
        _attributes.addFeat(featType);
    }
}

void Creature::deserializeClass(const resource::Gff &gff) {
    auto clazz = _services.game.classes.get(
        static_cast<ClassType>(gff.getInt("Class")));
    if (!clazz) {
        return;
    }

    int16_t level;
    if (gff.readShort(level, "ClassLevel")) {
        _attributes.addClassLevels(clazz.get(), level);
    }

    for (const auto &spell : gff.getList("KnownList0")) {
        auto spellType = static_cast<SpellType>(spell->getUint("Spell"));
        // Bit 0x1 of SpellFlags marks the power ready for use. K1 sets it on
        // every entry; a missing field counts as ready.
        uint8_t spellFlags = kKnownSpellReady;
        spell->readByte(spellFlags, "SpellFlags");
        if ((spellFlags & kKnownSpellReady) == 0) {
            continue;
        }
        _attributes.addSpell(spellType);
    }
}

void Creature::deserializePerception(const resource::Gff &gff) {
    gff.readByte(_perceptionId, "PerceptionRange");
    if (_perceptionId == 0xFF) {
        return;
    }

    std::shared_ptr<TwoDA> ranges(_services.resource.twoDas.get("ranges"));
    if (!ranges) {
        return;
    }

    _perception.sightRange = ranges->getFloat(_perceptionId, "primaryrange");
    _perception.hearingRange = ranges->getFloat(_perceptionId, "secondaryrange");
}

std::vector<std::shared_ptr<Object>> Creature::ownedRuntimeObjects() const {
    auto result = Object::ownedRuntimeObjects();
    std::set<const Object *> seen;
    for (const auto &object : result) {
        if (object) {
            seen.insert(object.get());
        }
    }
    for (const auto &[_, item] : _equipment) {
        if (item && seen.insert(item.get()).second) {
            result.push_back(item);
        }
    }
    return result;
}

void Creature::deserializeOwnedItemsAndEquipment(
    const resource::Gff &gff,
    const SerializedIdentityContext &identityContext) {
    const bool replaceItems = gff.has("ItemList");
    const bool replaceEquipment = gff.has("Equip_ItemList");
    if (!replaceItems && !replaceEquipment) return;

    if (!identityContext.isSerializedState()) {
        std::vector<std::shared_ptr<Object>> obsolete;
        if (replaceItems) {
            obsolete.insert(obsolete.end(), _items.begin(), _items.end());
        }
        if (replaceEquipment) {
            for (const auto &[_, item] : _equipment) {
                obsolete.push_back(item);
            }
        }
        std::vector<std::shared_ptr<Item>> replacementItems =
            replaceItems ? std::vector<std::shared_ptr<Item>> {} : _items;
        std::map<int, std::shared_ptr<Item>> replacementEquipment =
            replaceEquipment
                ? std::map<int, std::shared_ptr<Item>> {}
                : _equipment;
        ItemAttributes replacementAttributes;
        std::deque<EffectInstance> replacementEffects;
        _game.replaceRuntimeObjectGraph(
            obsolete,
            [&]() {
                if (replaceItems) {
                    for (const auto &itemGff : gff.getList("ItemList")) {
                        auto item = _game.newOwnedItem(*itemGff, identityContext);
                        item->setOwner(_id);
                        appendOwnedItemCandidate(
                            replacementItems, item, true);
                    }
                }
                if (replaceEquipment) {
                    for (const auto &itemGff : gff.getList("Equip_ItemList")) {
                        auto item = _game.newOwnedItem(*itemGff, identityContext);
                        int slot = item->isEquippable(InventorySlots::body)
                                       ? InventorySlots::body
                                       : InventorySlots::rightWeapon;
                        // SetItemNonEquippable: a flagged item loads into
                        // the backpack (K2 behaviour, design note c11_data).
                        if (!item->isEquippable(getEquipabilitySlot(slot)) ||
                            item->isNonEquippable() ||
                            replacementEquipment.count(slot) != 0) {
                            item->setOwner(_id);
                            appendOwnedItemCandidate(
                                replacementItems, item, true);
                            continue;
                        }
                        item->setOwner(_id);
                        item->setEquipped(true);
                        replacementEquipment.emplace(slot, std::move(item));
                    }
                }
                for (const auto &item : replacementItems) {
                    replacementAttributes.addItem(item, _services.game);
                }
                for (const auto &[slot, item] : replacementEquipment) {
                    if (equippedItemPropertiesAreActive(slot) &&
                        item && item->activateSpell() &&
                        tactical_abilities::isGadgetSpell(static_cast<int>(*item->activateSpell()))) {
                        replacementAttributes.addItem(item, _services.game);
                    }
                }
                if (replaceEquipment) {
                    replacementEffects =
                        rebuildEquippedItemEffects(replacementEquipment);
                }
            },
            [&]() noexcept {
                _items = std::move(replacementItems);
                _equipment = std::move(replacementEquipment);
                _itemAttributes = std::move(replacementAttributes);
                if (replaceEquipment) {
                    replaceEffectState(std::move(replacementEffects));
                }
            });
        syncTechPointsPool(false);
        return;
    }

    std::vector<std::shared_ptr<Object>> obsolete;
    if (replaceItems) {
        obsolete.insert(obsolete.end(), _items.begin(), _items.end());
    }
    if (replaceEquipment) {
        for (const auto &[_, item] : _equipment) {
            obsolete.push_back(item);
        }
    }
    std::vector<std::shared_ptr<Item>> replacementItems =
        replaceItems ? std::vector<std::shared_ptr<Item>> {} : _items;
    std::map<int, std::shared_ptr<Item>> replacementEquipment =
        replaceEquipment
            ? std::map<int, std::shared_ptr<Item>> {}
            : _equipment;
    ItemAttributes replacementAttributes;
    std::deque<EffectInstance> replacementEffects;
    _game.replaceRuntimeObjectGraph(
        obsolete,
        [&]() {
            if (replaceItems) {
                for (const auto &itemGff : gff.getList("ItemList")) {
                    auto item = _game.newOwnedItem(*itemGff, identityContext);
                    item->captureSaveRecord(
                        *itemGff,
                        identityContext,
                        {SaveRecordOriginKind::ContainedItem, std::to_string(_id)});
                    item->setOwner(_id);
                    appendOwnedItemCandidate(
                        replacementItems, item, true);
                }
            }

            if (replaceEquipment) {
                for (const auto &itemGff : gff.getList("Equip_ItemList")) {
                    auto item = _game.newOwnedItem(*itemGff, identityContext);
                    item->captureSaveRecord(
                        *itemGff,
                        identityContext,
                        {SaveRecordOriginKind::EquippedItem, std::to_string(_id)});

                    std::optional<int> slot;
                    uint32_t slotMask = itemGff->type();
                    if (slotMask != 0 && (slotMask & (slotMask - 1)) == 0) {
                        int value = 0;
                        while ((slotMask >>= 1) != 0) {
                            ++value;
                        }
                        if (item->isEquippable(getEquipabilitySlot(value))) {
                            slot = value;
                        }
                    }
                    if (!slot && item->isEquippable(InventorySlots::body)) {
                        slot = InventorySlots::body;
                    } else if (!slot &&
                               item->isEquippable(InventorySlots::rightWeapon)) {
                        slot = InventorySlots::rightWeapon;
                    }

                    if (!slot) {
                        item->setOwner(_id);
                        appendOwnedItemCandidate(
                            replacementItems, item, true);
                        warn(str(boost::format("item is not equippable: %s") %
                                 replacementItems.back()->tag()));
                        continue;
                    }
                    if (replacementEquipment.count(*slot) != 0) {
                        throw ValidationException(
                            "Multiple saved items occupy equipment slot " +
                            std::to_string(*slot));
                    }
                    item->setOwner(_id);
                    item->setEquipped(true);
                    replacementEquipment.emplace(*slot, std::move(item));
                }
            }
            for (const auto &item : replacementItems) {
                replacementAttributes.addItem(item, _services.game);
            }
            for (const auto &[slot, item] : replacementEquipment) {
                if (equippedItemPropertiesAreActive(slot) &&
                    item && item->activateSpell() &&
                    tactical_abilities::isGadgetSpell(static_cast<int>(*item->activateSpell()))) {
                    replacementAttributes.addItem(item, _services.game);
                }
            }
            if (replaceEquipment) {
                replacementEffects =
                    rebuildEquippedItemEffects(replacementEquipment);
            }
        },
        [&]() noexcept {
            if (replaceEquipment) {
                for (auto &[_, item] : _equipment) {
                    if (item) {
                        item->setEquipped(false);
                        item->setOwner(0);
                    }
                }
            }
            if (replaceItems) {
                for (auto &item : _items) {
                    if (item) {
                        item->setOwner(0);
                    }
                }
            }
            _items = std::move(replacementItems);
            _equipment = std::move(replacementEquipment);
            _itemAttributes = std::move(replacementAttributes);
            if (replaceEquipment) {
                replaceEffectState(std::move(replacementEffects));
            }
        });
    syncTechPointsPool(false);
    uint32_t previousAppearance = _appearance;
    updateDisguise();
    if (_appearance != previousAppearance) {
        loadAppearanceProperties();
    }
}

// Stealth Mode (design note stealth)

bool Creature::hasStealthUnitEquipped() const {
    auto baseItems = _services.resource.twoDas.get("baseitems");
    for (int slot : {InventorySlots::belt, InventorySlots::cArmour}) {
        auto item = getEquippedItem(slot);
        if (!item) {
            continue;
        }
        int row = item->baseItemType();
        std::string label = baseItems ? baseItems->getString(row, "label") : std::string();
        int itemType = baseItems ? baseItems->getInt(row, "itemtype", -1) : -1;
        if (stealth::isStealthUnitBaseItem(label, itemType)) {
            return true;
        }
    }
    return false;
}

bool Creature::stealthWalkOnly() const {
    if (!_stealthMode) {
        return false;
    }
    return !stealth::mayRun(true, k2feats::hasStealthRun([this](FeatType feat) { return hasEffectiveFeat(feat); }));
}

void Creature::setStealthMode(bool on) {
    if (_stealthMode == on) {
        return;
    }
    _stealthMode = on;
    if (on && _movementType == MovementType::Run && stealthWalkOnly()) {
        setMovementType(MovementType::Walk);
    }
    auto module = _game.module();
    if (auto area = module ? module->area() : nullptr) {
        area->forgetStealthChecks(_id);
    }
    updateStealth();
    refreshVisibilityPerception();
}

void Creature::updateStealth() {
    auto *coop = _game.coop();
    bool client = coop && coop->isClient();
    if (_stealthMode && !client && (_dead || !hasStealthUnitEquipped())) {
        // The field needs its unit, and ends with the one wearing it.
        _game.endStealth(*this);
        return;
    }
    // The stealth field visual. A co-op client draws the host's (VfxBegin).
    auto &presenter = _game.visualEffectPresenter();
    bool want = _stealthMode && !client;
    if (_stealthVisual && (!want || _stealthVisual->ended || _stealthVisualGeneration != presenter.clearCount())) {
        _stealthVisual->ended = true;
        _stealthVisual.reset();
    }
    if (!want || _stealthVisual) {
        return;
    }
    auto desc = _services.game.visualEffects.get(stealth::kStealthFieldVisual).value_or(nullptr);
    if (!desc) {
        return;
    }
    auto request = std::make_shared<VisualEffectPresenter::Request>();
    request->desc = desc;
    request->targetId = _id;
    request->location = _position;
    request->facing = getFacing();
    _stealthVisual = request;
    _stealthVisualGeneration = presenter.clearCount();
    if (coop) {
        coop->onVisualEffectBegin(request);
    }
    presenter.begin(std::move(request));
}

float Creature::abilityCooldownRemaining(int spellId) const {
    auto it = _abilityCooldowns.find(spellId);
    return it != _abilityCooldowns.end() ? std::max(0.0f, it->second) : 0.0f;
}

void Creature::startAbilityCooldown(int spellId, float seconds) {
    if (seconds > 0.0f && std::isfinite(seconds)) {
        _abilityCooldowns[spellId] = std::max(_abilityCooldowns[spellId], seconds);
    }
}

void Creature::applySunder(float durationSec, int penalty) {
    int clamped = std::clamp(penalty, 0, tactical_abilities::kMaxSunderPenalty);
    if (clamped <= 0 || durationSec <= 0.0f) {
        return;
    }
    _sunderPenalty = std::min(tactical_abilities::kMaxSunderPenalty, std::max(_sunderPenalty, clamped));
    _sunderTimer = std::max(_sunderTimer, durationSec);
}

float Creature::applyTaunt(uint32_t taunterId, float durationSec, bool isBoss) {
    if (taunterId == 0 || _dead) {
        return 0.0f;
    }
    float effectiveDur = isBoss ? tactical_abilities::computeBossTauntDuration(true, _bossTauntCount) : durationSec;
    if (isBoss) {
        _bossTauntWindowTimer = tactical_abilities::kBossTauntWindowSec;
        if (effectiveDur <= 0.0f) {
            return 0.0f;
        }
        ++_bossTauntCount;
    } else if (effectiveDur <= 0.0f) {
        return 0.0f;
    }
    _tauntTargetId = taunterId;
    _tauntTimer = std::max(_tauntTimer, effectiveDur);
    return effectiveDur;
}

void Creature::activateTutaminis(float durationSec, int fpBudget) {
    if (durationSec <= 0.0f) {
        return;
    }
    _tutaminisTimer = std::max(_tutaminisTimer, durationSec);
    _tutaminisFpBudget = std::max(0, fpBudget);
}

int Creature::absorbTutaminisDamage(int damageFlags, int incomingDamage) {
    if (_dead || _tutaminisTimer <= 0.0f || incomingDamage <= 0 ||
        !tactical_abilities::isTutaminisDamageFlags(damageFlags)) {
        return 0;
    }
    auto [prevented, fpRestored] = tactical_abilities::computeTutaminisAbsorption(
        incomingDamage, _tutaminisFpBudget, _currentForce, _maxForcePoints);
    if (fpRestored > 0) {
        _tutaminisFpBudget = std::max(0, _tutaminisFpBudget - fpRestored);
        setCurrentForcePoints(std::min<int>(_maxForcePoints, static_cast<int>(_currentForce) + fpRestored));
    }
    if (prevented > 0) {
        _game.floatingText().addMessage(*this, "TUTAMINIS -" + std::to_string(prevented));
    }
    return prevented;
}

void Creature::activateDarkRegenerate(float durationSec) {
    if (durationSec <= 0.0f || _dead) {
        return;
    }
    _darkRegenTimer = std::max(_darkRegenTimer, durationSec);
    _darkRegenCheatUsed = _cheatDeathUsedThisLongRest;
}

void Creature::activateForceBlades(int bladeCount, float durationSec) {
    int count = std::clamp(bladeCount, 1, tactical_abilities::kMaxForceBlades);
    if (_dead || durationSec <= 0.0f || isDebilitated() || !canExecuteActions() ||
        hasEffect(EffectType::Paralyze) || hasEffect(EffectType::CutSceneParalyze) ||
        hasEffect(EffectType::Sleep)) {
        return;
    }
    _forceBladesCount = count;
    _forceBladesTimer = std::max(_forceBladesTimer, durationSec);
    _forceBladesStrikeTimer = std::min(_forceBladesStrikeTimer, 0.35f);
    if (_forceBladesStrikeTimer <= 0.0f) {
        _forceBladesStrikeTimer = 0.45f;
    }

    if (!graphics::isNoGpuMode() && !_sceneName.empty() && static_cast<int>(_forceBladeNodes.size()) != count) {
        auto &sceneGraph = _services.scene.graphs.get(_sceneName);
        for (auto &n : _forceBladeNodes) {
            if (n) {
                sceneGraph.removeRoot(*n);
            }
        }
        _forceBladeNodes.clear();
        std::string modelName = tactical_abilities::resolveForceBladeModelName(*this);
        if (auto saberModel = _services.resource.models.get(modelName)) {
            for (int i = 0; i < count; ++i) {
                if (auto node = sceneGraph.newModel(*saberModel, scene::ModelUsage::Equipment)) {
                    node->playAnimation("powered");
                    sceneGraph.addRoot(node);
                    _forceBladeNodes.push_back(std::move(node));
                }
            }
        }
    }
    if (auto *coop = _game.coop(); coop && coop->isHost()) {
        coop->onForceBlades(*this, static_cast<uint8_t>(_forceBladesCount), _forceBladesTimer);
    }
    updateForceBlades(0.0f);
}

void Creature::clearForceBlades() {
    bool hadActive = (_forceBladesTimer > 0.0f || _forceBladesCount > 0 || !_forceBladeNodes.empty());
    if (!_forceBladeNodes.empty() && !_sceneName.empty()) {
        auto &sceneGraph = _services.scene.graphs.get(_sceneName);
        for (auto &n : _forceBladeNodes) {
            if (n) {
                sceneGraph.removeRoot(*n);
            }
        }
    }
    _forceBladeNodes.clear();
    _forceBladesTimer = 0.0f;
    _forceBladesCount = 0;
    _forceBladesStrikeTimer = 0.0f;
    if (hadActive) {
        if (auto *coop = _game.coop(); coop && coop->isHost()) {
            coop->onForceBlades(*this, 0, 0.0f);
        }
    }
}

static bool hasActiveSpellEffect(const Object &object, int32_t spellId, uint32_t creatorId = 0) {
    if (spellId < 0) {
        return false;
    }
    const uint32_t targetId = static_cast<uint32_t>(spellId);
    for (const auto &applied : object.effects()) {
        if (applied.spellId != targetId || applied.id == kUnassignedEffectId) {
            continue;
        }
        if (creatorId == 0 || creatorId == kSavedEffectInvalidObjectId) {
            return true;
        }
        auto bound = applied.boundCreator();
        uint32_t effCreator = bound ? bound->id() : applied.creatorId;
        if (effCreator == 0 || effCreator == kSavedEffectInvalidObjectId || effCreator == creatorId) {
            return true;
        }
    }
    return false;
}

int Creature::registerRollHook(sw5e::RollHookFn hook) {
    if (!hook) {
        return 0;
    }
    int id = _nextRollHookId++;
    _rollHooks.push_back(sw5e::RegisteredRollHook {id, std::move(hook)});
    return id;
}

bool Creature::unregisterRollHook(int hookId) {
    auto it = std::remove_if(
        _rollHooks.begin(),
        _rollHooks.end(),
        [hookId](const sw5e::RegisteredRollHook &entry) { return entry.id == hookId; });
    bool removed = (it != _rollHooks.end());
    _rollHooks.erase(it, _rollHooks.end());
    return removed;
}

void Creature::clearRollHooks() {
    _rollHooks.clear();
}

sw5e::D20Roll Creature::rollD20ForCombat(sw5e::Edge edge) const {
    if (_forcedNextD20 >= 1 && _forcedNextD20 <= 20) {
        int val = _forcedNextD20;
        _forcedNextD20 = 0;
        return sw5e::D20Roll {val, val, edge == sw5e::Edge::None ? 0 : val, edge};
    }
    return sw5e::rollD20(edge);
}

sw5e::RollHookResult Creature::applyRollHooks(
    sw5e::RollKind kind,
    const sw5e::D20Roll &initialRoll,
    const Object *opponent,
    int savingThrow,
    int modifier,
    int targetNumber,
    bool currentlyPassing,
    bool criticalThreat,
    bool hostileRoll,
    bool suppressStyleReroll,
    SavingThrowType savingThrowType,
    bool isFearSave) const {

    sw5e::RollHookContext ctx;
    ctx.kind = kind;
    ctx.roller = this;
    ctx.opponent = opponent;
    ctx.savingThrow = savingThrow;
    ctx.d20 = initialRoll.kept;
    ctx.modifier = modifier;
    ctx.targetNumber = targetNumber;
    ctx.currentlyPassing = currentlyPassing;
    ctx.rerollCount = 0;
    ctx.criticalThreat = criticalThreat;
    ctx.hostileRoll = hostileRoll;
    ctx.savingThrowType = static_cast<int>(savingThrowType);
    ctx.isFearSave = isFearSave;

    sw5e::RollHookResult registeredResult;
    if (!_rollHooks.empty()) {
        // Snapshot first so a hook may safely unregister itself inside its callback.
        auto snapshot = _rollHooks;
        registeredResult = sw5e::applyRollHooks(snapshot, initialRoll, ctx);
        if (registeredResult.hookApplied) {
            if (registeredResult.consumed && registeredResult.appliedHookId > 0) {
                int removeId = registeredResult.appliedHookId;
                _rollHooks.erase(
                    std::remove_if(_rollHooks.begin(), _rollHooks.end(),
                                   [removeId](const sw5e::RegisteredRollHook &entry) { return entry.id == removeId; }),
                    _rollHooks.end());
            }
            if (registeredResult.action != sw5e::RollHookAction::AddBonus) {
                return registeredResult;
            }
        }
    }

    const int carriedBonus =
        (registeredResult.hookApplied && registeredResult.action == sw5e::RollHookAction::AddBonus)
            ? registeredResult.bonus
            : 0;

    // COMBAT-5: passive automatic Luck & Bountiful Luck (at most one die hook per roll, never on plot rolls).
    if (hostileRoll && !isDead()) {
        const bool saveCurrentlyPassing = (carriedBonus != 0)
                                              ? ((initialRoll.kept + modifier + carriedBonus) >= targetNumber)
                                              : currentlyPassing;
        if (kind == sw5e::RollKind::Save &&
            !saveCurrentlyPassing &&
            !isLuckLocked() &&
            hasEffectiveFeat(static_cast<FeatType>(tactical_abilities::kFeatLucky)) &&
            spendCharge(sw5e::kLuckPoolId, 1)) {
            std::vector<sw5e::RegisteredRollHook> luckyHook {
                sw5e::RegisteredRollHook {0, [](const sw5e::RollHookContext &) {
                    return sw5e::RollHookDecision {sw5e::RollHookAction::ExtraDieKeepHigher, 0, false, "Lucky"};
                }}};
            auto luckyRes = sw5e::applyRollHooks(luckyHook, initialRoll, ctx);
            luckyRes.bonus += carriedBonus;
            _game.floatingText().addMessage(*this, "Lucky!");
            return luckyRes;
        }

        // COMBAT-4: Duelist Style once-per-round miss reroll with a single-weapon wield.
        if (kind == sw5e::RollKind::Attack && !suppressStyleReroll) {
            const bool attackPassing =
                currentlyPassing ||
                ((carriedBonus != 0) &&
                 (initialRoll.kept == 20 ||
                  (initialRoll.kept != 1 &&
                   (initialRoll.kept + modifier + carriedBonus) >= targetNumber)));
            if (!attackPassing &&
                isSingleWeaponWield() &&
                hasEffectiveFeat(static_cast<FeatType>(tactical_abilities::kFeatStyleDuelist)) &&
                tryConsumeDuelistReroll()) {
                std::vector<sw5e::RegisteredRollHook> duelistHook {
                    sw5e::RegisteredRollHook {0, [](const sw5e::RollHookContext &) {
                        return sw5e::RollHookDecision {sw5e::RollHookAction::Reroll, 0, false, "Duelist"};
                    }}};
                auto duelistRes = sw5e::applyRollHooks(duelistHook, initialRoll, ctx);
                duelistRes.bonus += carriedBonus;
                _game.floatingText().addMessage(*this, "DUELIST!");
                return duelistRes;
            }
        }

        // BOND-1 Phase 2 Tier 5: coordinated Force-Bond attack reroll once per round when both target the same foe.
        if (kind == sw5e::RollKind::Attack && opponent != nullptr) {
            const bool attackPassing =
                currentlyPassing ||
                ((carriedBonus != 0) &&
                 (initialRoll.kept == 20 ||
                  (initialRoll.kept != 1 &&
                   (initialRoll.kept + modifier + carriedBonus) >= targetNumber)));
            if (!attackPassing) {
                if (auto partner = activeForceBondPartner(5);
                    partner &&
                    (partner->getAttackTarget().get() == opponent || partner->recentlyAttackedTarget(opponent->id())) &&
                    tryConsumeForceBondReroll()) {
                    std::vector<sw5e::RegisteredRollHook> bondHook {
                        sw5e::RegisteredRollHook {0, [](const sw5e::RollHookContext &) {
                            return sw5e::RollHookDecision {sw5e::RollHookAction::Reroll, 0, false, "Force-Bond"};
                        }}};
                    auto bondRes = sw5e::applyRollHooks(bondHook, initialRoll, ctx);
                    bondRes.bonus += carriedBonus;
                    _game.floatingText().addMessage(*this, "FORCE-BOND!");
                    if (auto *coop = _game.coop(); coop && coop->isHost()) {
                        coop->hostSendCombatLog(
                            this,
                            partner.get(),
                            "Combat: " + _name + " rerolls a missed attack via Force-Bond with " + partner->name() + "!");
                    }
                    return bondRes;
                }
            }
        }

        if (initialRoll.kept == 1) {
            auto module = _game.module();
            auto area = module ? module->area() : nullptr;
            if (area) {
                std::shared_ptr<Creature> helper;
                uint32_t bestId = std::numeric_limits<uint32_t>::max();
                const float maxDist2 = sw5e::kBountifulLuckRangeMeters * sw5e::kBountifulLuckRangeMeters;
                for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
                    auto ally = std::static_pointer_cast<Creature>(obj);
                    if (!ally || ally.get() == this || ally->isDead() ||
                        ally->faction() != _faction ||
                        _services.game.reputes.getIsEnemy(*ally, *this)) {
                        continue;
                    }
                    if (getSquareDistanceTo(*ally) > maxDist2) {
                        continue;
                    }
                    if (!ally->hasEffectiveFeat(static_cast<FeatType>(tactical_abilities::kFeatBountifulLuck)) ||
                        ally->isLuckLocked() ||
                        !ally->reactionReady()) {
                        continue;
                    }
                    const auto *pool = ally->chargePool(sw5e::kLuckPoolId);
                    if (!pool || pool->current < 1) {
                        continue;
                    }
                    if (ally->id() < bestId) {
                        bestId = ally->id();
                        helper = std::move(ally);
                    }
                }
                if (helper &&
                    helper->tryConsumeReaction(this, false) &&
                    helper->spendCharge(sw5e::kLuckPoolId, 1)) {
                    helper->startLuckLockout(sw5e::kBountifulLuckLockoutSeconds);
                    std::vector<sw5e::RegisteredRollHook> bHook {
                        sw5e::RegisteredRollHook {0, [](const sw5e::RollHookContext &) {
                            return sw5e::RollHookDecision {sw5e::RollHookAction::Reroll, 0, false, "Bountiful Luck"};
                        }}};
                    auto bRes = sw5e::applyRollHooks(bHook, initialRoll, ctx);
                    bRes.bonus += carriedBonus;
                    _game.floatingText().addMessage(*helper, "Lucky!");
                    _game.floatingText().addMessage(*this, "Lucky!");
                    return bRes;
                }
            }
        }

        // ALIGN-1: Benevolence II (failed Fear save, ally >= 70 within 9 m, 5 FP) &
        // Benevolence III (natural 1 save, ally >= 80 within 9 m, 5 FP).
        if (kind == sw5e::RollKind::Save && _game.alignmentBoonsEnabled()) {
            const bool ben2Eligible =
                !saveCurrentlyPassing &&
                (isFearSave || savingThrowType == SavingThrowType::Fear);
            const bool ben3Eligible = initialRoll.natural1();
            if (ben2Eligible || ben3Eligible) {
                auto module = _game.module();
                auto area = module ? module->area() : nullptr;
                auto findHelper = [&](int minGoodEvil) -> std::shared_ptr<Creature> {
                    if (!area) {
                        return nullptr;
                    }
                    std::shared_ptr<Creature> best;
                    uint32_t bestId = std::numeric_limits<uint32_t>::max();
                    const float maxDist2 = sw5e::kAlignBoonRangeMeters * sw5e::kAlignBoonRangeMeters;
                    for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
                        auto ally = std::static_pointer_cast<Creature>(obj);
                        if (!ally || ally.get() == this || ally->isDead() ||
                            ally->isReplicaDowned() || ally->isDebilitated() || !ally->isRuntimeLive()) {
                            continue;
                        }
                        if (!tactical_abilities::isCoopAllyOf(_game, *ally, *this)) {
                            continue;
                        }
                        if (getSquareDistanceTo(*ally) > maxDist2) {
                            continue;
                        }
                        if (static_cast<int>(ally->goodEvil()) < minGoodEvil ||
                            ally->currentForce() < sw5e::kAlignRerollForcePoints) {
                            continue;
                        }
                        if (ally->id() < bestId) {
                            bestId = ally->id();
                            best = std::move(ally);
                        }
                    }
                    return best;
                };
                std::shared_ptr<Creature> helper;
                const char *reason = nullptr;
                if (ben2Eligible) {
                    helper = findHelper(70);
                    if (helper) {
                        reason = "Benevolence II";
                    }
                }
                if (!helper && ben3Eligible) {
                    helper = findHelper(80);
                    if (helper) {
                        reason = "Benevolence III";
                    }
                }
                if (helper && reason) {
                    helper->setCurrentForcePoints(
                        helper->currentForce() - sw5e::kAlignRerollForcePoints);
                    std::vector<sw5e::RegisteredRollHook> alignHook {
                        sw5e::RegisteredRollHook {0, [reason](const sw5e::RollHookContext &) {
                            return sw5e::RollHookDecision {sw5e::RollHookAction::Reroll, 0, false, reason};
                        }}};
                    auto aRes = sw5e::applyRollHooks(alignHook, initialRoll, ctx);
                    aRes.bonus += carriedBonus;
                    _game.floatingText().addMessage(*helper, "BENEVOLENCE!");
                    _game.floatingText().addMessage(*this, "BENEVOLENCE!");
                    return aRes;
                }
            }
        }

        if (kind == sw5e::RollKind::Attack) {
            const bool attackPassing =
                currentlyPassing ||
                ((carriedBonus != 0) &&
                 (initialRoll.kept == 20 ||
                  (initialRoll.kept != 1 &&
                   (initialRoll.kept + modifier + carriedBonus) >= targetNumber)));
            if (!attackPassing &&
                hasEffectiveFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneStrokeOfLuck)) &&
                spendCharge(sw5e::kStrokeOfLuckPoolId, 1)) {
                std::vector<sw5e::RegisteredRollHook> strokeHook {
                    sw5e::RegisteredRollHook {0, [](const sw5e::RollHookContext &) {
                        return sw5e::RollHookDecision {sw5e::RollHookAction::TurnOutcome, 0, false, "Stroke of Luck"};
                    }}};
                auto strokeRes = sw5e::applyRollHooks(strokeHook, initialRoll, ctx);
                strokeRes.bonus += carriedBonus;
                _game.floatingText().addMessage(*this, "STROKE OF LUCK!");
                return strokeRes;
            }
        }

        if (kind == sw5e::RollKind::Attack && criticalThreat) {
            if (const auto *defender = dynamic_cast<const Creature *>(opponent);
                defender && !defender->isDead() && !defender->plotFlag() &&
                !defender->isLuckLocked() &&
                defender->hasEffectiveFeat(static_cast<FeatType>(tactical_abilities::kFeatLucky)) &&
                defender->spendCharge(sw5e::kLuckPoolId, 1)) {
                std::vector<sw5e::RegisteredRollHook> defHook {
                    sw5e::RegisteredRollHook {0, [](const sw5e::RollHookContext &) {
                        return sw5e::RollHookDecision {sw5e::RollHookAction::ExtraDieKeepLower, 0, false, "Lucky"};
                    }}};
                auto defRes = sw5e::applyRollHooks(defHook, initialRoll, ctx);
                defRes.bonus += carriedBonus;
                _game.floatingText().addMessage(*defender, "Lucky!");
                return defRes;
            }
        }

        // RACE-5: Trandoshan Saving Face & Human Defiant (one hook per die rule respected).
        if (kind == sw5e::RollKind::Attack || kind == sw5e::RollKind::Save) {
            const int effectiveTotal = initialRoll.kept + modifier + carriedBonus;
            const bool nat1Attack = (kind == sw5e::RollKind::Attack && initialRoll.natural1());
            const bool nat20Attack = (kind == sw5e::RollKind::Attack && initialRoll.kept == 20);
            const bool failing = !nat20Attack && (nat1Attack || effectiveTotal < targetNumber);
            if (failing && !nat1Attack) {
                auto module = _game.module();
                auto area = module ? module->area() : nullptr;
                const float maxDist2 = sw5e::kSpeciesRangeMeters * sw5e::kSpeciesRangeMeters;
                const auto *traits = activeSpeciesTraits();

                if (traits && traits->hasSavingFace &&
                    chargePool(sw5e::kSpeciesSavingFacePoolId) &&
                    chargePool(sw5e::kSpeciesSavingFacePoolId)->current >= 1) {
                    int allyCount = 0;
                    if (area) {
                        for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
                            auto ally = std::static_pointer_cast<Creature>(obj);
                            if (!ally || ally.get() == this || ally->isDead() ||
                                ally->isReplicaDowned() || ally->isTemporarilyDead() ||
                                !ally->isRuntimeLive()) {
                                continue;
                            }
                            if (!tactical_abilities::isCoopAllyOf(_game, *ally, *this)) {
                                continue;
                            }
                            if (getSquareDistanceTo(*ally) > maxDist2) {
                                continue;
                            }
                            ++allyCount;
                        }
                    }
                    const int savingFaceBonus = std::min(allyCount, sw5e::kSpeciesSavingFaceCap);
                    if (savingFaceBonus > 0 &&
                        (effectiveTotal + savingFaceBonus) >= targetNumber &&
                        spendCharge(sw5e::kSpeciesSavingFacePoolId, 1)) {
                        sw5e::RollHookResult sfRes;
                        sfRes.roll = initialRoll;
                        sfRes.originalKept = initialRoll.kept;
                        sfRes.hookApplied = true;
                        sfRes.action = sw5e::RollHookAction::AddBonus;
                        sfRes.bonus = carriedBonus + savingFaceBonus;
                        sfRes.consumed = true;
                        sfRes.tag = "Saving Face";
                        _game.floatingText().addMessage(*this, "SAVING FACE +" + std::to_string(savingFaceBonus) + "!");
                        if (auto *coop = _game.coop(); coop && coop->isHost() && coop->freeMode()) {
                            coop->hostSendCombatLog(
                                this,
                                nullptr,
                                _name + " uses Saving Face (+" + std::to_string(savingFaceBonus) + ")");
                        }
                        return sfRes;
                    }
                }

                const int missing = targetNumber - effectiveTotal;
                if (missing >= 1 && missing <= 4) {
                    const Creature *defiantOwner = nullptr;
                    if (traits && traits->hasDefiant &&
                        chargePool(sw5e::kSpeciesDefiantPoolId) &&
                        chargePool(sw5e::kSpeciesDefiantPoolId)->current >= 1 &&
                        spendCharge(sw5e::kSpeciesDefiantPoolId, 1)) {
                        defiantOwner = this;
                    } else if (area) {
                        std::shared_ptr<Creature> bestAlly;
                        uint32_t bestId = std::numeric_limits<uint32_t>::max();
                        for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
                            auto ally = std::static_pointer_cast<Creature>(obj);
                            if (!ally || ally.get() == this || ally->isDead() ||
                                ally->isReplicaDowned() || ally->isTemporarilyDead() ||
                                !ally->isRuntimeLive()) {
                                continue;
                            }
                            if (!tactical_abilities::isCoopAllyOf(_game, *ally, *this)) {
                                continue;
                            }
                            if (getSquareDistanceTo(*ally) > maxDist2) {
                                continue;
                            }
                            const auto *allyTraits = ally->activeSpeciesTraits();
                            if (!allyTraits || !allyTraits->hasDefiant ||
                                !ally->chargePool(sw5e::kSpeciesDefiantPoolId) ||
                                ally->chargePool(sw5e::kSpeciesDefiantPoolId)->current < 1) {
                                continue;
                            }
                            if (ally->id() < bestId) {
                                bestId = ally->id();
                                bestAlly = std::move(ally);
                            }
                        }
                        if (bestAlly && bestAlly->spendCharge(sw5e::kSpeciesDefiantPoolId, 1)) {
                            defiantOwner = bestAlly.get();
                        }
                    }
                    if (defiantOwner) {
                        const int roll1d4 = randomInt(1, 4);
                        sw5e::RollHookResult defRes;
                        defRes.roll = initialRoll;
                        defRes.originalKept = initialRoll.kept;
                        defRes.hookApplied = true;
                        defRes.action = sw5e::RollHookAction::AddBonus;
                        defRes.bonus = carriedBonus + roll1d4;
                        defRes.consumed = true;
                        defRes.tag = "Defiant";
                        _game.floatingText().addMessage(*this, "DEFIANT +" + std::to_string(roll1d4) + "!");
                        if (defiantOwner != this) {
                            _game.floatingText().addMessage(*defiantOwner, "DEFIANT!");
                        }
                        if (auto *coop = _game.coop(); coop && coop->isHost() && coop->freeMode()) {
                            coop->hostSendCombatLog(
                                defiantOwner,
                                this,
                                defiantOwner->name() + " lends Defiant (+1d4 = +" + std::to_string(roll1d4) + ") to " + _name);
                        }
                        return defRes;
                    }
                }
            }
        }
    }

    if (registeredResult.hookApplied) {
        return registeredResult;
    }
    sw5e::RollHookResult plain;
    plain.roll = initialRoll;
    plain.originalKept = initialRoll.kept;
    return plain;
}

void Creature::beginConcentration(
    int32_t spellId,
    std::vector<uint32_t> targetIds,
    bool lingering,
    bool refocusedAvailable) {
    if (_concentration.spellId >= 0) {
        endConcentration("replaced");
    }
    if (spellId < 0 || _dead || isDebilitated()) {
        return;
    }
    _concentration.spellId = spellId;
    _concentration.targetIds.clear();
    _concentration.observedActiveEffect = false;
    _concentration.lingering = lingering;
    _concentration.refocusedAvailable = refocusedAvailable;
    for (uint32_t targetId : targetIds) {
        if (targetId == 0) {
            continue;
        }
        if (std::find(_concentration.targetIds.begin(), _concentration.targetIds.end(), targetId) == _concentration.targetIds.end()) {
            _concentration.targetIds.push_back(targetId);
        }
    }
    if (_concentration.targetIds.empty()) {
        if (hasActiveSpellEffect(*this, spellId, _id)) {
            _concentration.observedActiveEffect = true;
        }
    } else {
        for (uint32_t targetId : _concentration.targetIds) {
            if (auto target = _game.getObjectById(targetId)) {
                if (hasActiveSpellEffect(*target, spellId, _id)) {
                    _concentration.observedActiveEffect = true;
                    break;
                }
            }
        }
    }
}

void Creature::addConcentrationTarget(uint32_t targetId) {
    if (_concentration.spellId < 0 || targetId == 0) {
        return;
    }
    if (std::find(_concentration.targetIds.begin(), _concentration.targetIds.end(), targetId) == _concentration.targetIds.end()) {
        _concentration.targetIds.push_back(targetId);
    }
    if (!_concentration.observedActiveEffect) {
        if (auto target = _game.getObjectById(targetId)) {
            if (hasActiveSpellEffect(*target, _concentration.spellId, _id)) {
                _concentration.observedActiveEffect = true;
            }
        }
    }
}

void Creature::endConcentration(const char *reason) {
    if (_concentration.spellId < 0) {
        return;
    }
    const int32_t spellId = _concentration.spellId;
    const bool isReplaced = (reason != nullptr && std::strcmp(reason, "replaced") == 0);
    const bool keepLingering = (reason != nullptr && *reason != '\0' && !isReplaced && _concentration.lingering);
    auto targets = std::move(_concentration.targetIds);
    // Reset before effect removal so re-entrant removals cannot recurse.
    _concentration = {};
    if (keepLingering) {
        if ((spellId == tactical_abilities::kSenseShatterpoint ||
             spellId == tactical_abilities::kRevealShatterpoint) &&
            _shatterpoint.kind != sw5e::ShatterpointKind::None) {
            _shatterpoint.lingering = true;
            _shatterpoint.seconds = std::min(_shatterpoint.seconds, sw5e::kLingeringGraceSeconds);
        }
        bool clampedSelf = false;
        for (uint32_t targetId : targets) {
            if (targetId == _id) {
                clampedSelf = true;
            }
            if (auto target = _game.getObjectById(targetId)) {
                target->clampEffectsDurationBySpellFromCreator(spellId, _id, sw5e::kLingeringGraceSeconds);
            }
        }
        if (!clampedSelf) {
            clampEffectsDurationBySpellFromCreator(spellId, _id, sw5e::kLingeringGraceSeconds);
        }
        _game.floatingText().addMessage(*this, "LINGERING (6s)");
        if (auto *coop = _game.coop(); coop && coop->isHost() && coop->freeMode()) {
            coop->hostSendCombatLog(this, nullptr,
                                    name() + " lost concentration (" + std::string(reason) + "; Lingering: 6s remaining)");
        }
        return;
    }
    if (spellId == tactical_abilities::kSenseShatterpoint ||
        spellId == tactical_abilities::kRevealShatterpoint) {
        clearShatterpoint();
    } else if (spellId == tactical_abilities::kGadgetKoltoDispenser) {
        clearKoltoDispenserZone();
    } else if (spellId == tactical_abilities::kGadgetTargetLock) {
        clearTargetLock();
    }

    bool strippedSelf = false;
    for (uint32_t targetId : targets) {
        if (targetId == _id) {
            strippedSelf = true;
        }
        if (auto target = _game.getObjectById(targetId)) {
            tactical_abilities::removeEffectsBySpellIdFromCreator(*target, spellId, _id);
        }
    }
    if (!strippedSelf) {
        tactical_abilities::removeEffectsBySpellIdFromCreator(*this, spellId, _id);
    }
    if (reason && *reason) {
        if (auto *coop = _game.coop(); coop && coop->isHost() && coop->freeMode()) {
            coop->hostSendCombatLog(this, nullptr, name() + " lost concentration (" + std::string(reason) + ")");
        }
    }
}

bool Creature::checkConcentrationOnDamage(int damage) {
    if (_concentration.spellId < 0 || damage <= 0) {
        return true;
    }
    int dc = sw5e::concentrationDC(damage);
    if (!rollSavingThrow(1 /* Fortitude */, dc, SavingThrowType::None)) {
        if (reactionReady()) {
            if (_concentration.refocusedAvailable && tryConsumeReaction(nullptr, false)) {
                _concentration.refocusedAvailable = false;
                _game.floatingText().addMessage(*this, "REFOCUSED!");
                if (auto *coop = _game.coop(); coop && coop->isHost() && coop->freeMode()) {
                    coop->hostSendCombatLog(this, nullptr, name() + " spends reaction via Refocused to hold concentration");
                }
                return true;
            }
            if (isEmpowerArmed(empower::Option::Refocused) &&
                _currentForce >= sw5e::kEmpowerRefocusedFp &&
                tryConsumeReaction(nullptr, false)) {
                drainForcePoints(sw5e::kEmpowerRefocusedFp);
                disarmEmpowerMask(empower::bit(empower::Option::Refocused));
                _game.floatingText().addMessage(*this, "REFOCUSED!");
                if (auto *coop = _game.coop(); coop && coop->isHost() && coop->freeMode()) {
                    coop->hostSendCombatLog(this, nullptr, name() + " spends reaction & 10 FP via Refocused to hold concentration");
                }
                return true;
            }
        }
        endConcentration("damage");
        return false;
    }
    return true;
}

void Creature::updateConcentrationState() {
    if (_concentration.spellId < 0) {
        return;
    }
    if (_dead) {
        endConcentration("death");
        return;
    }
    if (isDebilitated()) {
        endConcentration("incapacitated");
        return;
    }
    bool anyActive = false;
    if (_concentration.targetIds.empty()) {
        anyActive = hasActiveSpellEffect(*this, _concentration.spellId, _id);
    } else {
        for (uint32_t targetId : _concentration.targetIds) {
            if (auto target = _game.getObjectById(targetId)) {
                if (hasActiveSpellEffect(*target, _concentration.spellId, _id)) {
                    anyActive = true;
                    break;
                }
            }
        }
    }
    if (anyActive) {
        _concentration.observedActiveEffect = true;
    } else if (_concentration.observedActiveEffect) {
        // Natural effect expiry: clear silently with no break combat-log line.
        const int32_t prevSpellId = _concentration.spellId;
        _concentration = {};
        if (prevSpellId == tactical_abilities::kSenseShatterpoint ||
            prevSpellId == tactical_abilities::kRevealShatterpoint) {
            clearShatterpoint();
        }
    }
}

Creature::EdgeSources Creature::edgeSourcesFor(
    sw5e::RollKind kind,
    const Object *opponent,
    int savingThrow,
    SavingThrowType savingThrowType,
    bool isFearSave) const {
    EdgeSources sources;
    if (kind == sw5e::RollKind::Skill && _exhaustionLevel >= 1) {
        sources.disadvantage = true;
    }
    if ((kind == sw5e::RollKind::Attack || kind == sw5e::RollKind::Save) && _exhaustionLevel >= 3) {
        sources.disadvantage = true;
    }
    for (const auto &grant : _edgeGrants) {
        if (grant.kind != kind || grant.remaining <= 0.0f) {
            continue;
        }
        if (grant.edge == sw5e::Edge::Advantage) {
            sources.advantage = true;
        } else if (grant.edge == sw5e::Edge::Disadvantage) {
            sources.disadvantage = true;
        }
    }
    if (kind == sw5e::RollKind::Save) {
        if (const auto *traits = activeSpeciesTraits()) {
            if (savingThrowType == SavingThrowType::Poison && traits->advantagePoisonSave) {
                sources.advantage = true;
            }
            if (savingThrowType == SavingThrowType::Disease && traits->advantageDiseaseSave) {
                sources.advantage = true;
            }
            if (savingThrowType == SavingThrowType::Sonic && traits->disadvantageSonicSave) {
                sources.disadvantage = true;
            }
        }
        if (_game.alignmentBoonsEnabled()) {
            const int ge = static_cast<int>(_goodEvil);
            if (ge <= 30) {
                if (isFearSave || savingThrowType == SavingThrowType::Fear) {
                    sources.advantage = true;
                } else if (savingThrowType == SavingThrowType::MindAffecting) {
                    sources.disadvantage = true;
                }
            }
            if (ge <= 20 && savingThrowType == SavingThrowType::DarkSide) {
                sources.advantage = true;
            }
        }
        for (const auto &[slot, item] : _equipment) {
            if (!item || !equippedItemPropertiesAreActive(slot)) {
                continue;
            }
            for (const auto &property : item->properties()) {
                if (!item->isPropertyActive(property) ||
                    static_cast<ItemProperty>(property.propertyName) != ItemProperty::SaveEdge) {
                    continue;
                }
                if (!saveEdgePropertyApplies(property, savingThrow, savingThrowType)) {
                    continue;
                }
                if (property.costValue == Item::kSaveEdgeAdvantage) {
                    sources.advantage = true;
                } else if (property.costValue == Item::kSaveEdgeDisadvantage) {
                    sources.disadvantage = true;
                }
            }
        }
    }
    if (kind == sw5e::RollKind::Attack || kind == sw5e::RollKind::Save) {
        if (hasDestinySelfAdvantage()) {
            sources.advantage = true;
        }
        if (hasDestinyDisadvantage()) {
            sources.disadvantage = true;
        }
    }
    if (kind == sw5e::RollKind::Attack) {
        if (hasSteadyAimAdvantage()) {
            sources.advantage = true;
        }
        if (hasNextAttackDisadvantage()) {
            sources.disadvantage = true;
        }
    }
    if (kind == sw5e::RollKind::Attack && opponent) {
        if (_packTactics) {
            const auto &reputes = _game.services().game.reputes;
            if (!reputes.phasesConflict(id(), opponent->id())) {
                if (auto module = _game.module(); module && module->area()) {
                    for (const auto &obj : module->area()->getObjectsByType(ObjectType::Creature)) {
                        auto ally = std::static_pointer_cast<const Creature>(obj);
                        if (!ally || ally.get() == this || ally.get() == opponent ||
                            !ally->isRuntimeLive() ||
                            ally->faction() != _faction || ally->isDead() ||
                            ally->isTemporarilyDead() ||
                            reputes.phasesConflict(id(), ally->id()) ||
                            ally->isDebilitated() ||
                            ally->isKnockedDown() ||
                            ally->isChoked() ||
                            ally->hasEffect(EffectType::Stunned) ||
                            ally->hasEffect(EffectType::CutSceneStunned) ||
                            ally->hasEffect(EffectType::Paralyze) ||
                            ally->hasEffect(EffectType::CutSceneParalyze) ||
                            ally->hasEffect(EffectType::DroidStun) ||
                            ally->hasEffect(EffectType::Sleep) ||
                            ally->hasEffect(EffectType::Horrified) ||
                            ally->hasEffect(EffectType::CutSceneHorrified) ||
                            ally->hasEffect(EffectType::WhirlWind) ||
                            ally->hasEffect(EffectType::Crush) ||
                            ally->hasEffect(EffectType::Dazed) ||
                            ally->hasEffect(EffectType::Confused) ||
                            ally->hasEffect(EffectType::DroidConfused) ||
                            ally->hasEffect(EffectType::Charmed) ||
                            ally->hasEffect(EffectType::Dominated)) {
                            continue;
                        }
                        if (ally->getSquareDistanceTo(*opponent) <= 2.5f * 2.5f) {
                            sources.advantage = true;
                            break;
                        }
                    }
                }
            }
        }
        if (isSingleWeaponWield() && duelistFeintActiveFor(opponent)) {
            sources.advantage = true;
        }
        if (hasShatterpointAdvantageOn(opponent)) {
            sources.advantage = true;
        }
        if (const auto *tgt = dynamic_cast<const Creature *>(opponent)) {
            if (tgt->hasDestinyEnemyPoint() &&
                _game.services().game.reputes.getIsEnemy(*this, *tgt)) {
                sources.advantage = true;
            }
            if (tgt->hasNextIncomingAttackAdvantage()) {
                sources.advantage = true;
            }
            if (tgt->isDistractedFor(*this)) {
                sources.advantage = true;
            }
            if (tgt->hasRevealShatterpointDebuffOn(*this)) {
                sources.disadvantage = true;
            }
            const auto weapon = getEquippedItem(InventorySlots::rightWeapon);
            const bool ranged = weapon && weapon->isRanged();
            const float closeLimit = ranged ? sw5e::kMetersPerFiveFeet
                                            : std::max(sw5e::kMetersPerFiveFeet, kDefaultAttackRange);
            for (const EffectInstance *applied : tgt->flatEffects()) {
                if (!applied || !applied->hasLiveRuntimeSource() ||
                    !tactical_abilities::isSw5eDerivedEffect(*applied)) {
                    continue;
                }
                const EffectType et = applied->type();
                if (et == EffectType::Blindness || et == EffectType::Entangle) {
                    sources.advantage = true;
                } else if (et == EffectType::Knockdown) {
                    if (getDistanceTo(*tgt) <= closeLimit) {
                        sources.advantage = true;
                    } else {
                        sources.disadvantage = true;
                    }
                }
            }
        }
    }
    for (const EffectInstance *applied : flatEffects()) {
        if (!applied || !applied->hasLiveRuntimeSource() ||
            !tactical_abilities::isSw5eDerivedEffect(*applied)) {
            continue;
        }
        const EffectType et = applied->type();
        if (et == EffectType::Frightened &&
            (kind == sw5e::RollKind::Attack || kind == sw5e::RollKind::Skill)) {
            auto creator = applied->boundCreator();
            if (!creator && applied->creatorId != 0 && applied->creatorId != kSavedEffectInvalidObjectId) {
                creator = _game.getObjectById(applied->creatorId);
            }
            bool seen = false;
            if (creator) {
                if (!creator->isDead()) {
                    if (auto module = _game.module(); module && module->area()) {
                        seen = module->area()->isObjectSeen(*this, *creator);
                        if (seen) {
                            if (const auto *creatorCreature = dyn_cast<Creature>(creator.get());
                                creatorCreature && creatorCreature->isStealthed() &&
                                _game.services().game.reputes.getIsEnemy(*this, *creatorCreature) &&
                                !module->area()->hasDetectedStealthed(id(), creatorCreature->id())) {
                                seen = false;
                            }
                        }
                    } else {
                        seen = true;
                    }
                }
            } else if (applied->creatorId == 0) {
                seen = true;
            }
            if (seen) {
                sources.disadvantage = true;
            }
        } else if (et == EffectType::Knockdown && kind == sw5e::RollKind::Attack) {
            sources.disadvantage = true;
        } else if (et == EffectType::Blindness && kind == sw5e::RollKind::Attack) {
            sources.disadvantage = true;
        } else if (et == EffectType::Entangle) {
            if (kind == sw5e::RollKind::Attack) {
                sources.disadvantage = true;
            } else if (kind == sw5e::RollKind::Save && savingThrow == kReflexSavingThrow) {
                sources.disadvantage = true;
            }
        }
    }
    return sources;
}

sw5e::Edge Creature::edgeFor(
    sw5e::RollKind kind,
    const Object *opponent,
    int savingThrow,
    SavingThrowType savingThrowType,
    bool isFearSave) const {
    auto sources = edgeSourcesFor(kind, opponent, savingThrow, savingThrowType, isFearSave);
    return sw5e::combineEdge(sources.advantage, sources.disadvantage);
}

void Creature::grantEdge(sw5e::RollKind kind, sw5e::Edge edge, float seconds) {
    sw5e::addEdgeGrant(_edgeGrants, kind, edge, seconds);
}

bool Creature::reactionReady() const {
    return _reactionCooldown <= 0.0f && !isDead() && !isDebilitated() && !isShocked();
}

bool Creature::tryConsumeReaction(const Object *trigger, bool triggerFromReaction) const {
    if (triggerFromReaction || !reactionReady()) {
        return false;
    }
    if (trigger) {
        if (trigger->plotFlag()) {
            return false;
        }
        if (const auto *creature = dynamic_cast<const Creature *>(trigger); creature && creature->isDead()) {
            return false;
        }
    }
    _reactionCooldown = sw5e::kReactionWindowSeconds;
    return true;
}

void Creature::onRested(sw5e::RestKind kind) {
    if (kind == sw5e::RestKind::Long) {
        ++_longRests;
        _cheatDeathUsedThisLongRest = false;
        _darkRegenCheatUsed = false;
        removeExhaustionLevels(1);
    } else {
        ++_shortRests;
    }
    _shortRestSeconds = 0.0f;
    _commanderAttackForfeit = false;
    _inspiringLeaderReceivedSinceRest = false;
    _critKillBonusAttackCooldown = 0.0f;
    clearStyleMark();
    _duelistFeintTargetId = 0;
    _duelistFeintSeconds = 0.0f;
    _duelistRerollCooldown = 0.0f;
    _forceBondRerollCooldown = 0.0f;
    _gwmRepeatCooldown = 0.0f;
    _foeSlayerCooldown = 0.0f;
    _brightBurnSeconds = 0.0f;
    _brightBurnDamage = 0;
    _brightBurnSource.reset();
    _reactiveArmorAttackerId = 0;
    _reactiveArmorBonus = 0;
    _reactiveArmorSeconds = 0.0f;
    resetCombat6State();
    syncTechPointsPool(false);
    sw5e::refillChargePools(_chargePools, kind);
}

void Creature::applyBrightBurn(int fireDamage, float delaySeconds, std::shared_ptr<Object> source) {
    if (fireDamage <= 0 || !(delaySeconds > 0.0f) || isDead() || plotFlag()) {
        return;
    }
    // Non-stacking: refresh duration and keep highest single-hit modifier.
    _brightBurnDamage = std::max(_brightBurnDamage, fireDamage);
    _brightBurnSeconds = std::max(_brightBurnSeconds, std::min(delaySeconds, 30.0f));
    if (source) {
        _brightBurnSource.bind(source);
    }
}

int Creature::equippedReactiveArmorBonus() const {
    int best = 0;
    for (const auto &[slot, item] : _equipment) {
        if (!item || !equippedItemPropertiesAreActive(slot)) {
            continue;
        }
        for (const auto &property : item->properties()) {
            if (!item->isPropertyActive(property) ||
                static_cast<ItemProperty>(property.propertyName) != ItemProperty::ReactiveArmor) {
                continue;
            }
            best = std::max(best, std::clamp(static_cast<int>(property.costValue), 0, 3));
        }
    }
    return best;
}

bool Creature::tryTriggerReactiveArmor(const Object &attacker) {
    if (isDead() || plotFlag() || attacker.id() == id()) {
        return false;
    }
    const int bonus = equippedReactiveArmorBonus();
    if (bonus <= 0 || !tryConsumeReaction(&attacker, false)) {
        return false;
    }
    _reactiveArmorAttackerId = attacker.id();
    _reactiveArmorBonus = bonus;
    _reactiveArmorSeconds = sw5e::kRoundSeconds;
    _game.floatingText().addMessage(*this, "Reactive +" + std::to_string(bonus) + " Def");
    if (auto *coop = _game.coop(); coop && coop->isHost() && coop->freeMode()) {
        coop->hostSendCombatLog(nullptr, this, name() + " raises reactive barrier (+" + std::to_string(bonus) + " Def)");
    }
    return true;
}

int Creature::reactiveArmorBonus(const Object *attacker) const {
    if (!attacker || isDead() || _reactiveArmorSeconds <= 0.0f || attacker->id() != _reactiveArmorAttackerId) {
        return 0;
    }
    return _reactiveArmorBonus;
}

bool Creature::hostileWithin(float meters) const {
    auto module = _game.module();
    if (!module || !module->area()) {
        return false;
    }
    const float range2 = meters * meters;
    for (const auto &object : module->area()->getObjectsByType(ObjectType::Creature)) {
        auto other = std::static_pointer_cast<Creature>(object);
        if (other.get() == this || other->isDead()) {
            continue;
        }
        if (getSquareDistanceTo(*other) <= range2 && _services.game.reputes.getIsEnemy(*other, *this)) {
            return true;
        }
    }
    return false;
}

void Creature::setChargePool(const std::string &id, int max, sw5e::RestKind refill, int refillAmount) {
    for (auto &pool : _chargePools) {
        if (pool.id == id) {
            pool.max = max;
            pool.current = std::min(pool.current, max);
            pool.refill = refill;
            pool.refillAmount = refillAmount;
            return;
        }
    }
    _chargePools.push_back(sw5e::ChargePool {id, max, max, refill, refillAmount});
}

void Creature::setChargePoolSynced(const std::string &id, int current, int max, sw5e::RestKind refill, int refillAmount) {
    if (max <= 0) {
        removeChargePool(id);
        return;
    }
    const int clampedCurrent = std::clamp(current, 0, max);
    for (auto &pool : _chargePools) {
        if (pool.id == id) {
            pool.max = max;
            pool.current = clampedCurrent;
            pool.refill = refill;
            pool.refillAmount = refillAmount;
            return;
        }
    }
    _chargePools.push_back(sw5e::ChargePool {id, max, clampedCurrent, refill, refillAmount});
}

bool Creature::spendCharge(const std::string &id, int count) const {
    for (auto &pool : _chargePools) {
        if (pool.id == id) {
            return sw5e::spendCharges(pool, count);
        }
    }
    return false;
}

bool Creature::removeChargePool(const std::string &id) {
    auto it = std::find_if(_chargePools.begin(), _chargePools.end(), [&](const sw5e::ChargePool &p) { return p.id == id; });
    if (it == _chargePools.end()) {
        return false;
    }
    _chargePools.erase(it);
    return true;
}

void Creature::syncSuperiorityPool() {
    syncCombat5Pools();
    syncProg1Pools();
    syncCombat6Pools();
    syncTechPointsPool(false);
    syncSpeciesPools();
    if (tactical_abilities::ownedManeuverCount(_attributes) <= 0) {
        const auto *existing = chargePool(sw5e::kSuperiorityPoolId);
        if (existing && existing->refill == sw5e::RestKind::Short &&
            existing->refillAmount > 0 && existing->refillAmount == existing->max) {
            removeChargePool(sw5e::kSuperiorityPoolId);
        }
        return;
    }
    int martial = superiorityMartialLevel();
    int dice = sw5e::superiorityDieCount(martial);
    if (dice <= 0) {
        removeChargePool(sw5e::kSuperiorityPoolId);
        return;
    }
    const auto *existing = chargePool(sw5e::kSuperiorityPoolId);
    bool hadPool = existing != nullptr;
    int oldMax = existing ? existing->max : 0;
    int oldCurrent = existing ? existing->current : dice;
    setChargePool(sw5e::kSuperiorityPoolId, dice, sw5e::RestKind::Short, dice);
    if (hadPool && dice > oldMax) {
        for (auto &pool : _chargePools) {
            if (pool.id == sw5e::kSuperiorityPoolId) {
                pool.current = std::min(dice, oldCurrent + (dice - oldMax));
                break;
            }
        }
    }
}

void Creature::syncCombat5Pools() {
    auto syncPool = [&](FeatType feat, const char *id, int maxVal, sw5e::RestKind refill) {
        if (hasEffectiveFeat(feat)) {
            setChargePool(id, maxVal, refill, maxVal);
        } else {
            const auto *existing = chargePool(id);
            if (existing && existing->refill == refill && existing->refillAmount == maxVal) {
                removeChargePool(id);
            }
        }
    };
    syncPool(static_cast<FeatType>(tactical_abilities::kFeatLucky), sw5e::kLuckPoolId, sw5e::kLuckyMaxPoints, sw5e::RestKind::Long);
    syncPool(static_cast<FeatType>(tactical_abilities::kFeatGalvanizingPresence), sw5e::kGalvanizingPoolId, 1, sw5e::RestKind::Short);
    syncPool(static_cast<FeatType>(tactical_abilities::kFeatSnappyInterjection), sw5e::kSnappyInterjectionPoolId, 1, sw5e::RestKind::Short);
}

void Creature::syncProg1Pools() {
    auto syncPool = [&](int featId, const char *id) {
        auto feat = static_cast<FeatType>(featId);
        if (hasEffectiveFeat(feat)) {
            setChargePool(id, 1, sw5e::RestKind::Short, 1);
        } else {
            const auto *existing = chargePool(id);
            if (existing && existing->refill == sw5e::RestKind::Short && existing->refillAmount == 1) {
                removeChargePool(id);
            }
        }
    };
    syncPool(tactical_abilities::kFeatCapstoneStrokeOfLuck, sw5e::kStrokeOfLuckPoolId);
    syncPool(tactical_abilities::kFeatCapstoneOverwhelmingPresence, sw5e::kOverwhelmingPresencePoolId);
}

void Creature::resetProg1State() {
    _foeSlayerCooldown = 0.0f;
}

void Creature::syncCombat6Pools() {
    if (tactical_abilities::guardianLineLevel(_attributes) >= sw5e::kCombat6ChannelForceMinLevel) {
        const int uses = sw5e::proficiencyBonus(_attributes.getAggregateLevel());
        const auto *existing = chargePool(sw5e::kChannelForcePoolId);
        const bool hadPool = existing != nullptr;
        const int oldMax = existing ? existing->max : 0;
        const int oldCurrent = existing ? existing->current : uses;
        setChargePool(sw5e::kChannelForcePoolId, uses, sw5e::RestKind::Long, uses);
        if (hadPool && uses > oldMax) {
            for (auto &pool : _chargePools) {
                if (pool.id == sw5e::kChannelForcePoolId) {
                    pool.current = std::min(uses, oldCurrent + (uses - oldMax));
                    break;
                }
            }
        }
    } else {
        const auto *existing = chargePool(sw5e::kChannelForcePoolId);
        if (existing && existing->refill == sw5e::RestKind::Long) {
            removeChargePool(sw5e::kChannelForcePoolId);
        }
    }
    if (_attributes.getClassLevel(ClassType::Scout) >= sw5e::kCombat6SecondWindMinLevel) {
        setChargePool(sw5e::kSecondWindPoolId, 1, sw5e::RestKind::Short, 1);
    } else {
        const auto *existing = chargePool(sw5e::kSecondWindPoolId);
        if (existing && existing->refill == sw5e::RestKind::Short && existing->refillAmount == 1) {
            removeChargePool(sw5e::kSecondWindPoolId);
        }
    }
}

void Creature::refreshItemAttributes() {
    ItemAttributes replacement;
    for (const auto &item : _items) {
        if (item) {
            replacement.addItem(item, _services.game);
        }
    }
    for (const auto &[slot, item] : _equipment) {
        if (equippedItemPropertiesAreActive(slot) &&
            item && item->activateSpell() &&
            tactical_abilities::isGadgetSpell(static_cast<int>(*item->activateSpell()))) {
            replacement.addItem(item, _services.game);
        }
    }
    _itemAttributes = std::move(replacement);
    syncTechPointsPool(false);
}

bool Creature::hasAnyGadgetItem() const {
    for (const auto &item : _items) {
        if (item && item->activateSpell() &&
            tactical_abilities::isGadgetSpell(static_cast<int>(*item->activateSpell()))) {
            return true;
        }
    }
    for (const auto &[slot, item] : _equipment) {
        if (equippedItemPropertiesAreActive(slot) &&
            item && item->activateSpell() &&
            tactical_abilities::isGadgetSpell(static_cast<int>(*item->activateSpell()))) {
            return true;
        }
    }
    return false;
}

void Creature::syncTechPointsPool(bool createIfMissing) {
    if (auto *coop = _game.coop(); coop && coop->isClient()) {
        return;
    }
    const auto *existing = chargePool(sw5e::kTechPointsPoolId);
    if (!existing && !createIfMissing && !hasAnyGadgetItem()) {
        return;
    }
    const int level = std::max(1, _attributes.getAggregateLevel());
    const int intMod = getEffectiveAbilityModifier(Ability::Intelligence);
    const bool isTechSpec = _attributes.getClassLevel(ClassType::TechSpecialist) > 0;
    const int maxPts = sw5e::techPointPoolMax(level, intMod, isTechSpec);
    const bool hadPool = existing != nullptr;
    const int oldMax = existing ? existing->max : 0;
    const int oldCurrent = existing ? existing->current : maxPts;
    setChargePool(sw5e::kTechPointsPoolId, maxPts, sw5e::RestKind::Short, maxPts);
    if (hadPool && maxPts > oldMax) {
        for (auto &pool : _chargePools) {
            if (pool.id == sw5e::kTechPointsPoolId) {
                pool.current = std::min(maxPts, oldCurrent + (maxPts - oldMax));
                break;
            }
        }
    }
}

int Creature::techPointsCurrent() const {
    if (const auto *pool = chargePool(sw5e::kTechPointsPoolId)) {
        return pool->current;
    }
    return techPointsMax();
}

int Creature::techPointsMax() const {
    if (const auto *pool = chargePool(sw5e::kTechPointsPoolId)) {
        return pool->max;
    }
    if (!hasAnyGadgetItem()) {
        return 0;
    }
    const int level = std::max(1, _attributes.getAggregateLevel());
    const int intMod = getEffectiveAbilityModifier(Ability::Intelligence);
    const bool isTechSpec = _attributes.getClassLevel(ClassType::TechSpecialist) > 0;
    return sw5e::techPointPoolMax(level, intMod, isTechSpec);
}

void Creature::startKoltoDispenserZone(const glm::vec3 &center, float durationSec, int maxHeals, int diceCount) {
    const bool valid = durationSec > 0.0f && maxHeals > 0 && diceCount > 0;
    _koltoDispenser.active = valid;
    _koltoDispenser.center = center;
    _koltoDispenser.remainingSeconds = valid ? durationSec : 0.0f;
    _koltoDispenser.pulseTimer = 0.0f;
    _koltoDispenser.healsRemaining = valid ? maxHeals : 0;
    _koltoDispenser.diceCount = std::max(1, diceCount);
}

void Creature::clearKoltoDispenserZone() {
    _koltoDispenser = {};
}

void Creature::setTargetLock(uint32_t targetId, float durationSec) {
    if (targetId == 0 || durationSec <= 0.0f || isDead()) {
        clearTargetLock();
        return;
    }
    _targetLockTargetId = targetId;
    _targetLockSeconds = durationSec;
}

void Creature::clearTargetLock() {
    _targetLockTargetId = 0;
    _targetLockSeconds = 0.0f;
}

bool Creature::hasTargetLockOn(const Object &target) const {
    return !isDead() &&
           _targetLockSeconds > 0.0f &&
           _targetLockTargetId != 0 &&
           _targetLockTargetId == target.id();
}

void Creature::resetCombat6State() {
    _nextIncomingAttackAdvantageSeconds = 0.0f;
    _nextAttackDisadvantageSeconds = 0.0f;
    _steadyAimAdvSeconds = 0.0f;
    _steadyAimRootSeconds = 0.0f;
    _recentMoveBlockSeconds = 0.0f;
}

void Creature::setNextIncomingAttackAdvantage(float seconds) {
    if (seconds <= 0.0f || isDead()) {
        _nextIncomingAttackAdvantageSeconds = 0.0f;
        return;
    }
    _nextIncomingAttackAdvantageSeconds = std::max(_nextIncomingAttackAdvantageSeconds, seconds);
}

bool Creature::consumeNextIncomingAttackAdvantage() const {
    if (!hasNextIncomingAttackAdvantage()) {
        return false;
    }
    _nextIncomingAttackAdvantageSeconds = 0.0f;
    return true;
}

void Creature::setNextAttackDisadvantage(float seconds) {
    if (seconds <= 0.0f || isDead()) {
        _nextAttackDisadvantageSeconds = 0.0f;
        return;
    }
    _nextAttackDisadvantageSeconds = std::max(_nextAttackDisadvantageSeconds, seconds);
}

bool Creature::consumeNextAttackDisadvantage() const {
    if (!hasNextAttackDisadvantage()) {
        return false;
    }
    _nextAttackDisadvantageSeconds = 0.0f;
    return true;
}

void Creature::recordVoluntaryMovement() {
    if (!isDead()) {
        _recentMoveBlockSeconds = sw5e::kSteadyAimMoveWindowSeconds;
    }
}

void Creature::activateSteadyAim(float seconds) {
    if (seconds <= 0.0f || isDead()) {
        _steadyAimAdvSeconds = 0.0f;
        _steadyAimRootSeconds = 0.0f;
        return;
    }
    _steadyAimAdvSeconds = seconds;
    _steadyAimRootSeconds = seconds;
    clearPath();
    setMovementType(MovementType::None);
}

bool Creature::consumeSteadyAimAdvantage() const {
    if (!hasSteadyAimAdvantage()) {
        return false;
    }
    _steadyAimAdvSeconds = 0.0f;
    return true;
}

void Creature::setDestinyState(bool configured, bool point, bool enemyPoint, bool finalActive) {
    _destinyConfigured = configured;
    if (!configured) {
        clearDestinyState();
        return;
    }
    _destinyPoint = point;
    _destinyEnemyPoint = enemyPoint;
    _destinyFinal = finalActive;
}

void Creature::restoreDestinyTransientState(
    float windowSec,
    float finalCooldownSec,
    float selfAdvSec,
    uint32_t guardTargetId,
    float guardSec) {
    _destinyWindowSeconds = std::max(0.0f, windowSec);
    _destinyFinalCooldownSeconds = std::max(0.0f, finalCooldownSec);
    _destinySelfAdvantageSeconds = (!isDead() && selfAdvSec > 0.0f) ? selfAdvSec : 0.0f;
    if (!isDead() && guardTargetId != 0 && guardSec > 0.0f) {
        _destinyGuardTargetId = guardTargetId;
        _destinyGuardSeconds = guardSec;
    } else {
        _destinyGuardTargetId = 0;
        _destinyGuardSeconds = 0.0f;
    }
}

void Creature::clearDestinyState() {
    _destinyConfigured = false;
    _destinyPoint = false;
    _destinyEnemyPoint = false;
    _destinyFinal = false;
    _destinyWindowSeconds = 0.0f;
    _destinyFinalCooldownSeconds = 0.0f;
    _destinySelfAdvantageSeconds = 0.0f;
    _destinyDisadvantageSeconds = 0.0f;
    _destinyGuardTargetId = 0;
    _destinyGuardSeconds = 0.0f;
    _destinySkillMask = 0;
    _destinyAllSavesBonus = 0;
}

void Creature::commitDestinySpend(float windowSec, float finalCooldownSec) {
    _destinyWindowSeconds = std::max(_destinyWindowSeconds, std::max(0.0f, windowSec));
    if (_destinyFinal) {
        _destinyFinalCooldownSeconds = std::max(_destinyFinalCooldownSeconds, std::max(0.0f, finalCooldownSec));
    } else {
        _destinyPoint = false;
    }
}

void Creature::activateDestinySelfAdvantage(float seconds) {
    if (seconds <= 0.0f || isDead()) {
        _destinySelfAdvantageSeconds = 0.0f;
        return;
    }
    _destinySelfAdvantageSeconds = std::max(_destinySelfAdvantageSeconds, seconds);
}

bool Creature::consumeDestinySelfAdvantage() const {
    if (!hasDestinySelfAdvantage()) {
        return false;
    }
    _destinySelfAdvantageSeconds = 0.0f;
    return true;
}

void Creature::activateDestinyDisadvantage(float seconds) {
    if (seconds <= 0.0f || isDead()) {
        _destinyDisadvantageSeconds = 0.0f;
        return;
    }
    _destinyDisadvantageSeconds = std::max(_destinyDisadvantageSeconds, seconds);
}

bool Creature::consumeDestinyDisadvantage() const {
    if (!hasDestinyDisadvantage()) {
        return false;
    }
    _destinyDisadvantageSeconds = 0.0f;
    return true;
}

bool Creature::consumeDestinyEnemyPoint() const {
    if (!hasDestinyEnemyPoint()) {
        return false;
    }
    _destinyEnemyPoint = false;
    return true;
}

void Creature::activateDestinyGuard(uint32_t targetId, float seconds) {
    if (targetId == 0 || seconds <= 0.0f || isDead()) {
        _destinyGuardTargetId = 0;
        _destinyGuardSeconds = 0.0f;
        return;
    }
    _destinyGuardTargetId = targetId;
    _destinyGuardSeconds = std::max(_destinyGuardSeconds, seconds);
}

void Creature::consumeDestinyGuard() {
    _destinyGuardTargetId = 0;
    _destinyGuardSeconds = 0.0f;
}

void Creature::addDestinySkillProficiency(uint8_t skillMask) {
    _destinySkillMask = static_cast<uint8_t>(_destinySkillMask | skillMask);
}

void Creature::setDestinyAllSavesBonus(int bonus) {
    _destinyAllSavesBonus = std::clamp(bonus, 0, 5);
}

bool Creature::canUseFoeSlayer() const {
    return !isDead() &&
           !isDebilitated() &&
           _foeSlayerCooldown <= 0.0f &&
           hasEffectiveFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneFoeSlayer)) &&
           getEffectiveAbilityModifier(Ability::Intelligence) > 0;
}

int Creature::tryConsumeFoeSlayerBonus() const {
    if (!canUseFoeSlayer()) {
        return 0;
    }
    int bonus = getEffectiveAbilityModifier(Ability::Intelligence);
    _foeSlayerCooldown = sw5e::kRoundSeconds;
    return bonus;
}

void Creature::resetCombat5State() {
    _luckLockoutSeconds = 0.0f;
    _inspiringLeaderReceivedSinceRest = false;
    _critKillBonusAttackCooldown = 0.0f;
    _forcedNextD20 = 0;
}

bool Creature::tryConsumeCritKillBonusAttack() {
    if (isDead() || isDebilitated() || _critKillBonusAttackCooldown > 0.0f) {
        return false;
    }
    _critKillBonusAttackCooldown = sw5e::kRoundSeconds;
    return true;
}

bool Creature::isSingleWeaponWield() const {
    auto mainHand = getEquippedItem(InventorySlots::rightWeapon);
    if (!mainHand || getEquippedItem(InventorySlots::leftWeapon)) {
        return false;
    }
    return mainHand->weaponWield() == WeaponWield::SingleSword ||
           mainHand->weaponWield() == WeaponWield::BlasterPistol;
}

bool Creature::isTwoHandedMeleeWeapon(const Item *weapon) const {
    if (!weapon || weapon->isRanged() || weapon->weaponType() == WeaponType::None) {
        return false;
    }
    if (weapon->weaponWield() == WeaponWield::DoubleBladedSword) {
        return true;
    }
    if (_size == CreatureSize::Invalid || weapon->weaponSize() == CreatureSize::Invalid) {
        return false;
    }
    return !getEquippedItem(InventorySlots::leftWeapon) &&
           static_cast<int>(weapon->weaponSize()) == static_cast<int>(_size) + 1;
}

sw5e::ArmorWeight Creature::equippedArmorWeight() const {
    auto body = getEquippedItem(InventorySlots::body);
    if (!body) {
        return sw5e::ArmorWeight::None;
    }
    const auto &req = body->requiredFeats();
    auto hasReq = [&req](FeatType feat) {
        return std::find(req.begin(), req.end(), feat) != req.end();
    };
    if (hasReq(FeatType::ArmourProfHeavy)) {
        return sw5e::ArmorWeight::Heavy;
    }
    if (hasReq(FeatType::ArmourProfMedium)) {
        return sw5e::ArmorWeight::Medium;
    }
    if (hasReq(FeatType::ArmourProfLight)) {
        return sw5e::ArmorWeight::Light;
    }
    return sw5e::ArmorWeight::None;
}

bool Creature::isWearingMediumOrHeavyArmor() const {
    auto weight = equippedArmorWeight();
    return weight == sw5e::ArmorWeight::Medium || weight == sw5e::ArmorWeight::Heavy;
}

bool Creature::isWearingLightOrNoArmor() const {
    auto weight = equippedArmorWeight();
    return weight == sw5e::ArmorWeight::None || weight == sw5e::ArmorWeight::Light;
}

void Creature::setStyleMark(sw5e::StyleMarkKind kind, uint32_t targetId, float seconds) {
    if (kind == sw5e::StyleMarkKind::None || targetId == 0 || seconds <= 0.0f) {
        clearStyleMark();
        return;
    }
    if (kind == sw5e::StyleMarkKind::Defense && !isWearingMediumOrHeavyArmor()) {
        clearStyleMark();
        return;
    }
    if (kind == sw5e::StyleMarkKind::Equilibrium && !isWearingLightOrNoArmor()) {
        clearStyleMark();
        return;
    }
    _styleMarkKind = kind;
    _styleMarkTargetId = targetId;
    _styleMarkSeconds = seconds;
}

void Creature::clearStyleMark() {
    _styleMarkKind = sw5e::StyleMarkKind::None;
    _styleMarkTargetId = 0;
    _styleMarkSeconds = 0.0f;
}

bool Creature::isStyleMarkActive(sw5e::StyleMarkKind kind, const Object *opponent) const {
    if (kind == sw5e::StyleMarkKind::None ||
        _styleMarkKind != kind ||
        _styleMarkTargetId == 0 ||
        _styleMarkSeconds <= 0.0f ||
        isDead()) {
        return false;
    }
    if (kind == sw5e::StyleMarkKind::Defense) {
        if (!hasEffectiveFeat(static_cast<FeatType>(tactical_abilities::kFeatStyleDefense)) ||
            !isWearingMediumOrHeavyArmor()) {
            return false;
        }
    } else if (kind == sw5e::StyleMarkKind::Equilibrium) {
        if (!hasEffectiveFeat(static_cast<FeatType>(tactical_abilities::kFeatStyleEquilibrium)) ||
            !isWearingLightOrNoArmor()) {
            return false;
        }
    }
    if (opponent && opponent->id() != _styleMarkTargetId) {
        return false;
    }
    return true;
}

int Creature::defenseStyleMarkReduction(const Object *attacker) const {
    if (!attacker || !isStyleMarkActive(sw5e::StyleMarkKind::Defense, attacker)) {
        return 0;
    }
    int bestMod = std::max(getEffectiveAbilityModifier(Ability::Strength),
                           getEffectiveAbilityModifier(Ability::Constitution));
    return std::max(1, bestMod / 2);
}

int Creature::equilibriumMarkBonus(const Object *opponent) const {
    if (!opponent || !isStyleMarkActive(sw5e::StyleMarkKind::Equilibrium, opponent)) {
        return 0;
    }
    int dexMod = getEffectiveAbilityModifier(Ability::Dexterity);
    return std::max(1, dexMod / 2);
}

bool Creature::hasForcedMovementSaveAdvantage() const {
    if (hasEffectiveFeat(static_cast<FeatType>(tactical_abilities::kFeatStyleDefense)) &&
        isWearingMediumOrHeavyArmor()) {
        return true;
    }
    if (hasEffectiveFeat(static_cast<FeatType>(tactical_abilities::kFeatStyleEquilibrium)) &&
        isWearingLightOrNoArmor()) {
        return true;
    }
    return false;
}

void Creature::setDuelistFeint(uint32_t targetId, float seconds) {
    if (!isSingleWeaponWield() || targetId == 0 || seconds <= 0.0f) {
        _duelistFeintTargetId = 0;
        _duelistFeintSeconds = 0.0f;
        return;
    }
    _duelistFeintTargetId = targetId;
    _duelistFeintSeconds = seconds;
}

bool Creature::duelistFeintActiveFor(const Object *opponent) const {
    return opponent &&
           !isDead() &&
           _duelistFeintTargetId == opponent->id() &&
           _duelistFeintSeconds > 0.0f &&
           isSingleWeaponWield() &&
           hasEffectiveFeat(static_cast<FeatType>(tactical_abilities::kFeatStyleDuelist));
}

bool Creature::consumeDuelistFeintFor(const Object *opponent) const {
    if (!duelistFeintActiveFor(opponent)) {
        return false;
    }
    _duelistFeintTargetId = 0;
    _duelistFeintSeconds = 0.0f;
    return true;
}

bool Creature::tryConsumeDuelistReroll() const {
    if (isDead() || isDebilitated() || _duelistRerollCooldown > 0.0f) {
        return false;
    }
    _duelistRerollCooldown = sw5e::kRoundSeconds;
    return true;
}

void Creature::setForceBond(uint32_t partnerId, int tier) {
    int clamped = std::clamp(tier, 0, sw5e::kForceBondMaxTier);
    if (clamped <= 0 || partnerId == 0 || partnerId == _id) {
        _forceBondPartnerId = 0;
        _forceBondTier = 0;
        _forceBondRerollCooldown = 0.0f;
        removeChargePool(sw5e::kForceBondSharePoolId);
        return;
    }
    if (partnerId != _forceBondPartnerId) {
        removeChargePool(sw5e::kForceBondSharePoolId);
    }
    _forceBondPartnerId = partnerId;
    _forceBondTier = clamped;
    if (_forceBondTier < 10) {
        removeChargePool(sw5e::kForceBondSharePoolId);
    }
}

void Creature::syncForceBondSharePool(const Creature *partner) {
    if (_forceBondTier < 10 || partner == nullptr || _forceBondPartnerId != partner->id()) {
        removeChargePool(sw5e::kForceBondSharePoolId);
        return;
    }
    auto bestForceMod = [](const Creature &c) {
        return std::max(
            c.getEffectiveAbilityModifier(Ability::Wisdom),
            c.getEffectiveAbilityModifier(Ability::Charisma));
    };
    const int maxUses = std::max(1, bestForceMod(*this) + bestForceMod(*partner));
    const auto *existing = chargePool(sw5e::kForceBondSharePoolId);
    const auto *partnerExisting = partner->chargePool(sw5e::kForceBondSharePoolId);
    const int current = existing
                            ? std::min(existing->current, maxUses)
                            : (partnerExisting ? std::min(partnerExisting->current, maxUses) : maxUses);
    setChargePoolSynced(sw5e::kForceBondSharePoolId, current, maxUses, sw5e::RestKind::Long, maxUses);
}

std::shared_ptr<Creature> Creature::activeForceBondPartner(int minTier) const {
    if (_forceBondTier < minTier || _forceBondPartnerId == 0) {
        return nullptr;
    }
    auto module = _game.module();
    auto area = module ? module->area() : nullptr;
    if (!area) {
        return nullptr;
    }
    auto partner = _game.getObjectById<Creature>(_forceBondPartnerId);
    if (!partner || partner.get() == this || !partner->isRuntimeLive() ||
        partner->isDead() || partner->isReplicaDowned() ||
        area->isObjectPendingDestruction(*partner)) {
        return nullptr;
    }
    const auto &creatures = area->getObjectsByType(ObjectType::Creature);
    if (std::find(creatures.begin(), creatures.end(), partner) == creatures.end()) {
        return nullptr;
    }
    if (partner->forceBondPartnerId() != _id || partner->forceBondTier() < minTier) {
        return nullptr;
    }
    if (_services.game.reputes.phasesConflict(_id, partner->id())) {
        return nullptr;
    }
    if (_forceBondTier <= 3) {
        const float maxRange = (_forceBondTier == 1)
                                   ? sw5e::kForceBondTier1RangeMeters
                                   : (_forceBondTier == 2 ? sw5e::kForceBondTier2RangeMeters
                                                          : sw5e::kForceBondTier3RangeMeters);
        const float dx = _position.x - partner->position().x;
        const float dy = _position.y - partner->position().y;
        if ((dx * dx + dy * dy) > (maxRange * maxRange + 1e-3f)) {
            return nullptr;
        }
    }
    return partner;
}

void Creature::recordAttackTarget(uint32_t targetId) const {
    if (targetId == 0) {
        return;
    }
    _lastAttackedTargetId = targetId;
    _lastAttackedTargetTimer = sw5e::kRoundSeconds;
}

bool Creature::recentlyAttackedTarget(uint32_t targetId) const {
    return targetId != 0 && _lastAttackedTargetId == targetId && _lastAttackedTargetTimer > 0.0f;
}

bool Creature::tryConsumeForceBondReroll() const {
    if (isDead() || isDebilitated() || _forceBondRerollCooldown > 0.0f) {
        return false;
    }
    _forceBondRerollCooldown = sw5e::kRoundSeconds;
    return true;
}

bool Creature::tryConsumeGwmRepeat() {
    if (isDead() || isDebilitated() || _gwmRepeatCooldown > 0.0f) {
        return false;
    }
    _gwmRepeatCooldown = sw5e::kRoundSeconds;
    return true;
}

void Creature::validateStyleStateForEquipment() {
    if (!isSingleWeaponWield()) {
        _duelistFeintTargetId = 0;
        _duelistFeintSeconds = 0.0f;
    }
    if (_styleMarkKind == sw5e::StyleMarkKind::Defense && !isWearingMediumOrHeavyArmor()) {
        clearStyleMark();
    } else if (_styleMarkKind == sw5e::StyleMarkKind::Equilibrium && !isWearingLightOrNoArmor()) {
        clearStyleMark();
    }
}

void Creature::resetCombat4State() {
    clearStyleMark();
    _duelistFeintTargetId = 0;
    _duelistFeintSeconds = 0.0f;
    _duelistRerollCooldown = 0.0f;
    _forceBondRerollCooldown = 0.0f;
    _gwmRepeatCooldown = 0.0f;
}

void Creature::setShatterpoint(sw5e::ShatterpointKind kind, uint32_t targetId, int remainingAttacks, float seconds) {
    if (kind == sw5e::ShatterpointKind::None || targetId == 0 || seconds <= 0.0f) {
        clearShatterpoint();
        return;
    }
    _shatterpoint.kind = kind;
    _shatterpoint.targetId = targetId;
    _shatterpoint.targets = {ShatterpointTarget {targetId, kind, remainingAttacks}};
    _shatterpoint.remainingAttacks = remainingAttacks;
    _shatterpoint.seconds = seconds;
    _shatterpoint.lingering = false;
}

void Creature::addShatterpointTarget(uint32_t targetId, sw5e::ShatterpointKind kind, int remainingAttacks) {
    if (_shatterpoint.kind == sw5e::ShatterpointKind::None || targetId == 0 || kind == sw5e::ShatterpointKind::None) {
        return;
    }
    auto it = std::find_if(_shatterpoint.targets.begin(), _shatterpoint.targets.end(), [targetId](const ShatterpointTarget &t) {
        return t.id == targetId;
    });
    if (it != _shatterpoint.targets.end()) {
        it->kind = kind;
        it->remainingAttacks = remainingAttacks;
    } else {
        _shatterpoint.targets.push_back(ShatterpointTarget {targetId, kind, remainingAttacks});
    }
    if (_shatterpoint.targetId == 0 || _shatterpoint.targetId == targetId) {
        _shatterpoint.targetId = targetId;
        _shatterpoint.kind = kind;
        _shatterpoint.remainingAttacks = remainingAttacks;
    }
}

void Creature::clearShatterpoint() {
    _shatterpoint = {};
}

bool Creature::hasShatterpointAdvantageOn(const Object *opponent) const {
    if (!opponent || isDead() || _shatterpoint.kind == sw5e::ShatterpointKind::None ||
        _shatterpoint.seconds <= 0.0f) {
        return false;
    }
    const uint32_t oid = opponent->id();
    auto it = std::find_if(_shatterpoint.targets.begin(), _shatterpoint.targets.end(), [oid](const ShatterpointTarget &t) {
        return t.id == oid;
    });
    if (it == _shatterpoint.targets.end()) {
        return false;
    }
    if (it->kind == sw5e::ShatterpointKind::Sense) {
        const bool active = _shatterpoint.lingering ||
                            (isConcentrating() && _concentration.spellId == tactical_abilities::kSenseShatterpoint);
        return active && it->remainingAttacks > 0;
    }
    if (it->kind == sw5e::ShatterpointKind::RevealFull) {
        return _shatterpoint.lingering ||
               (isConcentrating() && _concentration.spellId == tactical_abilities::kRevealShatterpoint);
    }
    if (it->kind == sw5e::ShatterpointKind::RevealSaved) {
        const bool active = _shatterpoint.lingering ||
                            (isConcentrating() && _concentration.spellId == tactical_abilities::kRevealShatterpoint);
        return active && it->remainingAttacks > 0;
    }
    return false;
}

bool Creature::hasRevealShatterpointDebuffOn(const Creature &attacker) const {
    if (isDead() || _shatterpoint.kind == sw5e::ShatterpointKind::None ||
        _shatterpoint.seconds <= 0.0f) {
        return false;
    }
    const uint32_t aid = attacker.id();
    auto it = std::find_if(_shatterpoint.targets.begin(), _shatterpoint.targets.end(), [aid](const ShatterpointTarget &t) {
        return t.id == aid;
    });
    if (it == _shatterpoint.targets.end() || it->kind != sw5e::ShatterpointKind::RevealFull) {
        return false;
    }
    return _shatterpoint.lingering ||
           (isConcentrating() && _concentration.spellId == tactical_abilities::kRevealShatterpoint);
}

bool Creature::consumeShatterpointAttackOn(const Object *opponent) const {
    if (!hasShatterpointAdvantageOn(opponent)) {
        return false;
    }
    const uint32_t oid = opponent->id();
    auto it = std::find_if(_shatterpoint.targets.begin(), _shatterpoint.targets.end(), [oid](const ShatterpointTarget &t) {
        return t.id == oid;
    });
    if (it == _shatterpoint.targets.end()) {
        return false;
    }
    if (it->kind == sw5e::ShatterpointKind::Sense ||
        it->kind == sw5e::ShatterpointKind::RevealSaved) {
        --it->remainingAttacks;
        const bool erased = (it->remainingAttacks <= 0);
        if (_shatterpoint.targetId == oid) {
            _shatterpoint.remainingAttacks = it->remainingAttacks;
        }
        if (erased) {
            _shatterpoint.targets.erase(it);
        }
        const bool anyRemaining = !_shatterpoint.targets.empty();
        if (!anyRemaining) {
            const bool wasLingering = _shatterpoint.lingering;
            _shatterpoint = {};
            if (!wasLingering) {
                const_cast<Creature *>(this)->endConcentration(nullptr);
            }
        } else if (_shatterpoint.targetId == oid && erased) {
            const auto &front = _shatterpoint.targets.front();
            _shatterpoint.targetId = front.id;
            _shatterpoint.kind = front.kind;
            _shatterpoint.remainingAttacks = front.remainingAttacks;
        }
        return true;
    }
    return false;
}

bool Creature::hasBeaconOfHope() const {
    return !isDead() && hasActiveSpellEffect(*this, tactical_abilities::kBeaconOfHope);
}

void Creature::resetForce2State() {
    clearShatterpoint();
    if (_concentration.spellId == tactical_abilities::kSenseShatterpoint ||
        _concentration.spellId == tactical_abilities::kRevealShatterpoint ||
        _concentration.spellId == tactical_abilities::kBeaconOfHope) {
        endConcentration(nullptr);
    }
    tactical_abilities::removeEffectsBySpellId(*this, tactical_abilities::kBeaconOfHope);
}

void Creature::setArmedEmpowerMask(uint8_t mask, bool broadcast) {
    if (mask == _armedEmpowerMask) {
        return;
    }
    _armedEmpowerMask = mask;
    if (broadcast) {
        if (auto *coop = _game.coop(); coop && coop->isHost()) {
            coop->hostBroadcastEmpowerMask(*this);
        }
    }
}

bool Creature::toggleEmpowerOption(empower::Option opt, bool bypassOwnership) {
    if (_dead || isDebilitated()) {
        return false;
    }
    if (!bypassOwnership && !_attributes.hasFeat(empower::featForOption(opt))) {
        return false;
    }
    const uint8_t next = empower::toggleMask(_armedEmpowerMask, opt);
    const bool armedNow = (next & empower::bit(opt)) != 0;
    setArmedEmpowerMask(next, true);
    _game.floatingText().addMessage(
        *this,
        std::string(empower::optionName(opt)) + (armedNow ? " ARMED" : " OFF"));
    return true;
}

void Creature::disarmEmpowerMask(uint8_t mask) {
    if (mask == 0) {
        return;
    }
    setArmedEmpowerMask(static_cast<uint8_t>(_armedEmpowerMask & ~mask), true);
}

uint32_t Creature::beginEmpowerCast(int32_t spellId, uint8_t appliedMask, uint32_t primaryTargetId) {
    if (_nextEmpowerCastSerial == 0 || _nextEmpowerCastSerial > 1000000000u) {
        _nextEmpowerCastSerial = 1;
    }
    const uint32_t serial = _nextEmpowerCastSerial++;
    if (_nextEmpowerCastSerial > 1000000000u) {
        _nextEmpowerCastSerial = 1;
    }
    ActiveEmpowerCast rec;
    rec.serial = serial;
    rec.spellId = spellId;
    rec.appliedMask = appliedMask;
    rec.primaryTargetId = primaryTargetId;
    if (_activeEmpowerCasts.size() >= 16) {
        _activeEmpowerCasts.erase(_activeEmpowerCasts.begin());
    }
    _activeEmpowerCasts.push_back(rec);
    return serial;
}

bool Creature::isEmpowerExtendedCast(uint32_t castSerial, int32_t spellId) const {
    if (castSerial == 0) {
        return false;
    }
    for (auto it = _activeEmpowerCasts.rbegin(); it != _activeEmpowerCasts.rend(); ++it) {
        if (it->serial == castSerial && (spellId < 0 || it->spellId == spellId)) {
            return (it->appliedMask & empower::bit(empower::Option::Extended)) != 0;
        }
    }
    return false;
}

void Creature::markEmpowerExtendedApplied(uint32_t castSerial) {
    if (castSerial == 0) {
        return;
    }
    for (auto it = _activeEmpowerCasts.rbegin(); it != _activeEmpowerCasts.rend(); ++it) {
        if (it->serial == castSerial) {
            it->extendedApplied = true;
            return;
        }
    }
}

bool Creature::wasEmpowerExtendedApplied(uint32_t castSerial) const {
    if (castSerial == 0) {
        return false;
    }
    for (auto it = _activeEmpowerCasts.rbegin(); it != _activeEmpowerCasts.rend(); ++it) {
        if (it->serial == castSerial) {
            return it->extendedApplied;
        }
    }
    return false;
}

bool Creature::tryConsumeHeightenedDisadvantage(uint32_t castSerial, int32_t spellId, uint32_t) const {
    if (castSerial == 0) {
        return false;
    }
    for (auto it = _activeEmpowerCasts.rbegin(); it != _activeEmpowerCasts.rend(); ++it) {
        if (it->serial == castSerial && (spellId < 0 || it->spellId == spellId)) {
            if ((it->appliedMask & empower::bit(empower::Option::Heightened)) != 0 &&
                !it->heightenedConsumed) {
                it->heightenedConsumed = true;
                return true;
            }
            return false;
        }
    }
    return false;
}

bool Creature::tryConsumeSeekingReroll(uint32_t castSerial, int32_t spellId) const {
    if (castSerial == 0) {
        return false;
    }
    for (auto it = _activeEmpowerCasts.rbegin(); it != _activeEmpowerCasts.rend(); ++it) {
        if (it->serial == castSerial && (spellId < 0 || it->spellId == spellId)) {
            if ((it->appliedMask & empower::bit(empower::Option::Seeking)) != 0 &&
                !it->seekingConsumed) {
                it->seekingConsumed = true;
                return true;
            }
            return false;
        }
    }
    return false;
}

bool Creature::resolveSpellAttackRoll(
    const Creature &target,
    int attackBonus,
    uint32_t castSerial,
    int32_t spellId) const {
    const int defense = target.getDefense(this, 0);
    const sw5e::Edge edge = edgeFor(sw5e::RollKind::Attack, &target);
    const auto d20 = rollD20ForCombat(edge);
    const bool initialHit = (d20.kept == 20) || (d20.kept != 1 && (d20.kept + attackBonus) >= defense);
    const bool hostileAttack = !plotFlag() && !target.plotFlag();
    auto hooked = applyRollHooks(
        sw5e::RollKind::Attack,
        d20,
        &target,
        0,
        attackBonus,
        defense,
        initialHit,
        false,
        hostileAttack,
        true);
    int effectiveBonus = attackBonus + hooked.bonus;
    bool hits = (hooked.roll.kept == 20) || (hooked.roll.kept != 1 && (hooked.roll.kept + effectiveBonus) >= defense);
    if (hooked.turnedOutcome) {
        hits = !hits;
    }
    if (!hits &&
        (!hooked.hookApplied || hooked.action == sw5e::RollHookAction::AddBonus) &&
        castSerial != 0 &&
        tryConsumeSeekingReroll(castSerial, spellId)) {
        sw5e::RollHookContext ctx;
        ctx.kind = sw5e::RollKind::Attack;
        ctx.roller = this;
        ctx.opponent = &target;
        ctx.d20 = hooked.roll.kept;
        ctx.modifier = effectiveBonus;
        ctx.targetNumber = defense;
        ctx.currentlyPassing = false;
        ctx.hostileRoll = hostileAttack;
        std::vector<sw5e::RegisteredRollHook> seekingHook {
            sw5e::RegisteredRollHook {0, [](const sw5e::RollHookContext &) {
                return sw5e::RollHookDecision {sw5e::RollHookAction::Reroll, 0, false, "Seeking"};
            }}};
        auto seekingRes = sw5e::applyRollHooks(seekingHook, hooked.roll, ctx);
        seekingRes.bonus += hooked.bonus;
        hits = (seekingRes.roll.kept == 20) ||
               (seekingRes.roll.kept != 1 && (seekingRes.roll.kept + effectiveBonus) >= defense);
        _game.floatingText().addMessage(*this, "SEEKING!");
        if (auto *coop = _game.coop(); coop && coop->isHost() && coop->freeMode()) {
            coop->hostSendCombatLog(
                this,
                &target,
                name() + " re-rolls missed Force attack via Seeking (" +
                    sw5e::describeD20WithHook(seekingRes) + (hits ? " -> HIT)" : " -> MISS)"));
        }
    }
    return hits;
}

void Creature::resetForce4State() {
    setArmedEmpowerMask(0, true);
    _activeEmpowerCasts.clear();
}

bool Creature::hasAuraOfConviction() const {
    return !isDead() && hasActiveSpellEffect(*this, tactical_abilities::kAuraConvictionTag);
}

int Creature::auraHatredBonus() const {
    if (isDead()) {
        return 0;
    }
    int best = 0;
    for (const auto &applied : _effects) {
        if (applied.spellId == static_cast<uint32_t>(tactical_abilities::kAuraHatredTag) &&
            applied.id != kUnassignedEffectId &&
            applied.hasLiveRuntimeSource()) {
            best = std::max(best, applied.integerParameter(1));
        }
    }
    return best;
}

int Creature::auraPresenceBonus() const {
    if (isDead()) {
        return 0;
    }
    int best = 0;
    for (const auto &applied : _effects) {
        if (applied.spellId == static_cast<uint32_t>(tactical_abilities::kAuraPresenceTag) &&
            applied.id != kUnassignedEffectId &&
            applied.hasLiveRuntimeSource()) {
            best = std::max(best, applied.integerParameter(1));
        }
    }
    return best;
}

bool Creature::hasAuraOfWarding() const {
    return !isDead() && hasActiveSpellEffect(*this, tactical_abilities::kAuraWardingTag);
}

bool Creature::hasActiveGuardianAura() const {
    if (isDead() || _replicaDowned) {
        return false;
    }
    if (auto *coop = _game.coop(); coop && coop->isDedicatedHostDummy(*this)) {
        return false;
    }
    return tactical_abilities::guardianLineLevel(_attributes) >= 3 &&
           tactical_abilities::hasAnyGuardianAura(_attributes);
}

int Creature::tryConsumeAuraHatredBonus() const {
    if (_hatredAuraCooldown > 0.0f) {
        return 0;
    }
    int bonus = auraHatredBonus();
    if (bonus <= 0) {
        return 0;
    }
    _hatredAuraCooldown = sw5e::kRoundSeconds;
    return bonus;
}

int Creature::consumeConquestAuraDelta(int rawDamage) const {
    if (rawDamage <= 0) {
        return 0;
    }
    if (_conquestAuraCooldown <= 0.0f) {
        _conquestAuraCooldown = sw5e::kRoundSeconds;
        _conquestAuraMaxDmgThisRound = rawDamage;
        return rawDamage;
    }
    if (rawDamage <= _conquestAuraMaxDmgThisRound) {
        return 0;
    }
    int delta = rawDamage - _conquestAuraMaxDmgThisRound;
    _conquestAuraMaxDmgThisRound = rawDamage;
    return delta;
}

void Creature::recordSpellSaveHalved(uint32_t spellId) const {
    if (spellId == std::numeric_limits<uint32_t>::max()) {
        return;
    }
    _lastSpellSaveHalvedId = spellId;
    _lastSpellSaveHalvedTick = _game.tickCount();
}

bool Creature::consumeSpellSaveHalved(uint32_t spellId) const {
    if (spellId == std::numeric_limits<uint32_t>::max() || _lastSpellSaveHalvedId != spellId) {
        return false;
    }
    const uint64_t nowTick = _game.tickCount();
    const uint64_t maxAgeTicks = static_cast<uint64_t>(std::max(1, _game.tickRate()));
    if (nowTick < _lastSpellSaveHalvedTick || (nowTick - _lastSpellSaveHalvedTick) > maxAgeTicks) {
        return false;
    }
    return true;
}

void Creature::clearSpellSaveHalved(uint32_t spellId) const {
    if (_lastSpellSaveHalvedId == spellId) {
        _lastSpellSaveHalvedId = std::numeric_limits<uint32_t>::max();
        _lastSpellSaveHalvedTick = 0;
    }
}

void Creature::forceGuardianAuraPulse() {
    _guardianAuraTimer = sw5e::kRoundSeconds;
    tactical_abilities::updateGuardianAurasForCreature(_game, *this);
}

void Creature::resetForce3State() {
    _guardianGuardTargetId = 0;
    _guardianAuraTimer = 0.0f;
    _hatredAuraCooldown = 0.0f;
    _protectionRedirectCooldown = 0.0f;
    _conquestAuraCooldown = 0.0f;
    _conquestAuraMaxDmgThisRound = 0;
    _lastSpellSaveHalvedId = std::numeric_limits<uint32_t>::max();
    _lastSpellSaveHalvedTick = 0;
    tactical_abilities::clearProjectedGuardianAuras(_game, *this);
    for (int32_t tag : {tactical_abilities::kAuraConvictionTag,
                        tactical_abilities::kAuraHatredTag,
                        tactical_abilities::kAuraPresenceTag,
                        tactical_abilities::kAuraVigorTag,
                        tactical_abilities::kAuraWardingTag}) {
        tactical_abilities::removeEffectsBySpellId(*this, tag);
    }
}

int Creature::superiorityMartialLevel() const {
    return tactical_abilities::martialClassLevel(_attributes);
}

int Creature::maneuverAbilityModifier(bool physical) const {
    if (physical) {
        return std::max({getEffectiveAbilityModifier(Ability::Strength),
                         getEffectiveAbilityModifier(Ability::Dexterity),
                         getEffectiveAbilityModifier(Ability::Constitution)});
    }
    return std::max({getEffectiveAbilityModifier(Ability::Intelligence),
                     getEffectiveAbilityModifier(Ability::Wisdom),
                     getEffectiveAbilityModifier(Ability::Charisma)});
}

int Creature::maneuverSaveDC(bool physical) const {
    return 10 + _attributes.getAggregateLevel() / 2 + maneuverAbilityModifier(physical);
}

void Creature::armManeuver(int spellId, float seconds) {
    if (spellId <= 0 || seconds <= 0.0f) {
        _armedManeuverSpellId = 0;
        _armedManeuverSeconds = 0.0f;
        return;
    }
    _armedManeuverSpellId = spellId;
    _armedManeuverSeconds = seconds;
}

int Creature::consumeArmedManeuver() {
    if (_armedManeuverSeconds <= 0.0f || _armedManeuverSpellId <= 0) {
        _armedManeuverSpellId = 0;
        _armedManeuverSeconds = 0.0f;
        return 0;
    }
    int id = _armedManeuverSpellId;
    _armedManeuverSpellId = 0;
    _armedManeuverSeconds = 0.0f;
    return id;
}

void Creature::setReactionManeuverReady(int spellId) {
    if (spellId <= 0) {
        clearReactionManeuver();
        return;
    }
    _reactionManeuverSpellId = spellId;
}

void Creature::clearReactionManeuver() {
    _reactionManeuverSpellId = 0;
}

void Creature::markDistracted(uint32_t byCreatureId, float seconds) {
    if (byCreatureId == 0 || seconds <= 0.0f) {
        return;
    }
    _distractedById = byCreatureId;
    _distractedSeconds = std::max(_distractedSeconds, seconds);
}

bool Creature::isDistractedFor(const Creature &attacker) const {
    if (_distractedSeconds <= 0.0f || _distractedById == 0) {
        return false;
    }
    if (attacker.id() == _id || attacker.id() == _distractedById) {
        return false;
    }
    if (auto distractor = _game.getObjectById<Creature>(_distractedById)) {
        if (_services.game.reputes.getIsEnemy(attacker, *distractor)) {
            return false;
        }
    }
    return true;
}

bool Creature::consumeDistractedFor(const Creature &attacker) const {
    if (!isDistractedFor(attacker)) {
        return false;
    }
    _distractedById = 0;
    _distractedSeconds = 0.0f;
    return true;
}

void Creature::recordLandedManeuver(int spellId, uint32_t targetId) {
    if (spellId <= 0 || targetId == 0) {
        _lastLandedManeuverSpellId = 0;
        _lastLandedManeuverTargetId = 0;
        _lastLandedManeuverTtl = 0.0f;
        return;
    }
    _lastLandedManeuverSpellId = spellId;
    _lastLandedManeuverTargetId = targetId;
    _lastLandedManeuverTtl = 2.0f;
}

int Creature::tryApplyParryReaction(int incomingDamage, const Object *attacker) {
    if (incomingDamage <= 0 || !isReactionManeuverReady(tactical_abilities::kParryManeuver)) {
        return incomingDamage;
    }
    if (attacker && (attacker->id() == _id || attacker->plotFlag())) {
        return incomingDamage;
    }
    if (!reactionReady()) {
        return incomingDamage;
    }
    const auto *pool = chargePool(sw5e::kSuperiorityPoolId);
    if (!pool || pool->current < 1) {
        return incomingDamage;
    }
    int martial = superiorityMartialLevel();
    if (sw5e::superiorityDieCount(martial) <= 0) {
        return incomingDamage;
    }
    if (!tryConsumeReaction(attacker, false)) {
        return incomingDamage;
    }
    spendCharge(sw5e::kSuperiorityPoolId, 1);
    clearReactionManeuver();

    int dieRoll = sw5e::rollSuperiorityDie(martial);
    int abilityMod = maneuverAbilityModifier(true);
    int rawReduction = std::max(0, dieRoll + abilityMod);
    int reduced = std::min(incomingDamage, rawReduction);
    int remaining = std::max(0, incomingDamage - reduced);

    _game.floatingText().addMessage(*this, "PARRY -" + std::to_string(reduced));
    if (auto *coop = _game.coop(); coop && coop->isHost()) {
        const auto *updated = chargePool(sw5e::kSuperiorityPoolId);
        int left = updated ? updated->current : 0;
        int cap = updated ? updated->max : 0;
        coop->hostSendCombatLog(
            this,
            attacker,
            name() + " Parries (-" + std::to_string(reduced) + " dmg, roll " +
                std::to_string(dieRoll) + "/d" + std::to_string(sw5e::superiorityDieSides(martial)) +
                (abilityMod >= 0 ? "+" : "") + std::to_string(abilityMod) +
                " [" + std::to_string(left) + "/" + std::to_string(cap) + " dice])");
    }
    return remaining;
}

std::vector<sw5e::ChargePool> Creature::chargePoolsFromSave(const resource::Gff &gff) {
    std::vector<sw5e::ChargePool> pools;
    for (const auto &entry : gff.getList("COOPChargePools")) {
        if (!entry) {
            continue;
        }
        sw5e::ChargePool pool;
        pool.id = entry->getString("Id");
        pool.max = static_cast<int>(entry->getUint("Max"));
        pool.current = static_cast<int>(entry->getUint("Current"));
        pool.refill = entry->getUint("Refill") == 0 ? sw5e::RestKind::Short : sw5e::RestKind::Long;
        pool.refillAmount = static_cast<int>(entry->getUint("Amount"));
        pools.push_back(std::move(pool));
    }
    return pools;
}

void Creature::setChargePools(const std::vector<sw5e::ChargePool> &pools) {
    constexpr int kMaxPoolVal = static_cast<int>(net::kMaxGuestChargePoolValue);
    _chargePools.clear();
    for (const auto &pool : pools) {
        if (pool.id.empty() || pool.id.size() > 32 || pool.max < 1 || pool.max > kMaxPoolVal || chargePool(pool.id)) {
            continue;
        }
        sw5e::ChargePool kept = pool;
        kept.current = std::clamp(pool.current, 0, pool.max);
        kept.refillAmount = std::clamp(pool.refillAmount, 0, kMaxPoolVal);
        _chargePools.push_back(std::move(kept));
    }
}

const sw5e::ChargePool *Creature::chargePool(const std::string &id) const {
    for (const auto &pool : _chargePools) {
        if (pool.id == id) {
            return &pool;
        }
    }
    return nullptr;
}

void Creature::updateTacticalAbilityTimers(float dt) {
    updateConcentrationState();
    float step = std::max(0.0f, dt);
    if (step <= 0.0f) {
        return;
    }
    if (_leonineGranted && !_leonineReady) {
        if (!_leoninePosInit) {
            _leonineLastPos = _position;
            _leoninePosInit = true;
            _leonineStillSeconds = 0.0f;
        } else if (glm::distance(_position, _leonineLastPos) <= 0.05f) {
            _leonineStillSeconds += step;
            if (_leonineStillSeconds >= sw5e::kRoundSeconds) {
                _leonineReady = true;
                _leonineStillSeconds = 0.0f;
            }
        } else {
            _leonineLastPos = _position;
            _leonineStillSeconds = 0.0f;
        }
    }
    if (!_edgeGrants.empty()) {
        sw5e::tickEdgeGrants(_edgeGrants, step);
    }
    if (_reactionCooldown > 0.0f) {
        _reactionCooldown = std::max(0.0f, _reactionCooldown - step);
    }
    if (_luckLockoutSeconds > 0.0f) {
        _luckLockoutSeconds = std::max(0.0f, _luckLockoutSeconds - step);
    }
    if (_critKillBonusAttackCooldown > 0.0f) {
        _critKillBonusAttackCooldown = std::max(0.0f, _critKillBonusAttackCooldown - step);
    }
    if (_hatredAuraCooldown > 0.0f) {
        _hatredAuraCooldown = std::max(0.0f, _hatredAuraCooldown - step);
    }
    if (_protectionRedirectCooldown > 0.0f) {
        _protectionRedirectCooldown = std::max(0.0f, _protectionRedirectCooldown - step);
    }
    if (_conquestAuraCooldown > 0.0f) {
        _conquestAuraCooldown = std::max(0.0f, _conquestAuraCooldown - step);
        if (_conquestAuraCooldown <= 0.0f) {
            _conquestAuraMaxDmgThisRound = 0;
        }
    }
    if (_duelistRerollCooldown > 0.0f) {
        _duelistRerollCooldown = std::max(0.0f, _duelistRerollCooldown - step);
    }
    if (_forceBondRerollCooldown > 0.0f) {
        _forceBondRerollCooldown = std::max(0.0f, _forceBondRerollCooldown - step);
    }
    if (_lastAttackedTargetTimer > 0.0f) {
        _lastAttackedTargetTimer = std::max(0.0f, _lastAttackedTargetTimer - step);
        if (_lastAttackedTargetTimer <= 0.0f) {
            _lastAttackedTargetId = 0;
        }
    }
    if (_gwmRepeatCooldown > 0.0f) {
        _gwmRepeatCooldown = std::max(0.0f, _gwmRepeatCooldown - step);
    }
    if (_foeSlayerCooldown > 0.0f) {
        _foeSlayerCooldown = std::max(0.0f, _foeSlayerCooldown - step);
    }
    if (_shockedSeconds > 0.0f) {
        _shockedSeconds = std::max(0.0f, _shockedSeconds - step);
        if (_shockedSeconds <= 0.0f) {
            _attackRoundForfeit = false; // a debt does not outlive the condition
        }
    }
    if (_recentMoveBlockSeconds > 0.0f) {
        _recentMoveBlockSeconds = std::max(0.0f, _recentMoveBlockSeconds - step);
    }
    if (_healBlockSeconds > 0.0f) {
        _healBlockSeconds = std::max(0.0f, _healBlockSeconds - step);
    }
    if (_brightBurnSeconds > 0.0f) {
        _brightBurnSeconds = std::max(0.0f, _brightBurnSeconds - step);
        if (_brightBurnSeconds <= 0.0f && _brightBurnDamage > 0 && !isDead()) {
            const int burnDmg = _brightBurnDamage;
            auto burnSrc = _brightBurnSource.resolve();
            _brightBurnDamage = 0;
            _brightBurnSource.reset();
            auto eff = _game.newEffect<DamageEffect>(burnDmg, DamageType::Fire, DamagePower::Normal);
            eff->setFromReaction(false);
            if (burnSrc) {
                eff->setSaveFacingCreator(std::move(burnSrc));
            }
            applyEffect(std::move(eff), DurationType::Instant);
            if (auto *coop = _game.coop(); coop && coop->isHost() && coop->freeMode()) {
                coop->hostSendCombatLog(nullptr, this, name() + " takes Bright burn (" + std::to_string(burnDmg) + " fire)");
            }
        }
    }
    if (_reactiveArmorSeconds > 0.0f) {
        _reactiveArmorSeconds = std::max(0.0f, _reactiveArmorSeconds - step);
        if (_reactiveArmorSeconds <= 0.0f) {
            _reactiveArmorAttackerId = 0;
            _reactiveArmorBonus = 0;
        }
    }
    if (_destinyWindowSeconds > 0.0f) {
        _destinyWindowSeconds = std::max(0.0f, _destinyWindowSeconds - step);
    }
    if (_destinyFinalCooldownSeconds > 0.0f) {
        _destinyFinalCooldownSeconds = std::max(0.0f, _destinyFinalCooldownSeconds - step);
    }
    if (isDead()) {
        _commanderAttackForfeit = false;
        clearStyleMark();
        clearShatterpoint();
        resetCombat6State();
        clearKoltoDispenserZone();
        clearTargetLock();
        _brightBurnSeconds = 0.0f;
        _brightBurnDamage = 0;
        _brightBurnSource.reset();
        _reactiveArmorAttackerId = 0;
        _reactiveArmorBonus = 0;
        _reactiveArmorSeconds = 0.0f;
        _destinySelfAdvantageSeconds = 0.0f;
        _destinyDisadvantageSeconds = 0.0f;
        _destinyGuardTargetId = 0;
        _destinyGuardSeconds = 0.0f;
        _duelistFeintTargetId = 0;
        _duelistFeintSeconds = 0.0f;
        _armedManeuverSpellId = 0;
        _armedManeuverSeconds = 0.0f;
        _reactionManeuverSpellId = 0;
        _distractedById = 0;
        _distractedSeconds = 0.0f;
        _lastLandedManeuverSpellId = 0;
        _lastLandedManeuverTargetId = 0;
        _lastLandedManeuverTtl = 0.0f;
        if (_guardianAuraProjected) {
            tactical_abilities::clearProjectedGuardianAuras(_game, *this);
        }
    } else {
        if (_guardianAuraProjected && !hasActiveGuardianAura()) {
            tactical_abilities::clearProjectedGuardianAuras(_game, *this);
            _guardianAuraTimer = 0.0f;
        } else {
            _guardianAuraTimer -= step;
            if (_guardianAuraTimer <= 0.0f) {
                _guardianAuraTimer = sw5e::kRoundSeconds;
                if (hasActiveGuardianAura()) {
                    tactical_abilities::updateGuardianAurasForCreature(_game, *this);
                }
            }
        }
        if (_armedManeuverSeconds > 0.0f) {
            _armedManeuverSeconds = std::max(0.0f, _armedManeuverSeconds - step);
            if (_armedManeuverSeconds <= 0.0f) {
                _armedManeuverSpellId = 0;
            }
        }
        if (_distractedSeconds > 0.0f) {
            _distractedSeconds = std::max(0.0f, _distractedSeconds - step);
            if (_distractedSeconds <= 0.0f) {
                _distractedById = 0;
            }
        }
        if (_lastLandedManeuverTtl > 0.0f) {
            _lastLandedManeuverTtl = std::max(0.0f, _lastLandedManeuverTtl - step);
            if (_lastLandedManeuverTtl <= 0.0f) {
                _lastLandedManeuverSpellId = 0;
                _lastLandedManeuverTargetId = 0;
            }
        }
        if (_styleMarkSeconds > 0.0f) {
            _styleMarkSeconds = std::max(0.0f, _styleMarkSeconds - step);
            if (_styleMarkSeconds <= 0.0f) {
                clearStyleMark();
            }
        }
        if (_duelistFeintSeconds > 0.0f) {
            _duelistFeintSeconds = std::max(0.0f, _duelistFeintSeconds - step);
            if (_duelistFeintSeconds <= 0.0f) {
                _duelistFeintTargetId = 0;
            }
        }
        if (_shatterpoint.kind != sw5e::ShatterpointKind::None) {
            _shatterpoint.seconds = std::max(0.0f, _shatterpoint.seconds - step);
            if (_shatterpoint.seconds <= 0.0f || (!isConcentrating() && !_shatterpoint.lingering)) {
                clearShatterpoint();
            }
        }
        if (_nextIncomingAttackAdvantageSeconds > 0.0f) {
            _nextIncomingAttackAdvantageSeconds = std::max(0.0f, _nextIncomingAttackAdvantageSeconds - step);
        }
        if (_nextAttackDisadvantageSeconds > 0.0f) {
            _nextAttackDisadvantageSeconds = std::max(0.0f, _nextAttackDisadvantageSeconds - step);
        }
        if (_steadyAimAdvSeconds > 0.0f) {
            _steadyAimAdvSeconds = std::max(0.0f, _steadyAimAdvSeconds - step);
        }
        if (_steadyAimRootSeconds > 0.0f) {
            _steadyAimRootSeconds = std::max(0.0f, _steadyAimRootSeconds - step);
        }
        if (_destinySelfAdvantageSeconds > 0.0f) {
            _destinySelfAdvantageSeconds = std::max(0.0f, _destinySelfAdvantageSeconds - step);
        }
        if (_destinyDisadvantageSeconds > 0.0f) {
            _destinyDisadvantageSeconds = std::max(0.0f, _destinyDisadvantageSeconds - step);
        }
        if (_destinyGuardSeconds > 0.0f) {
            _destinyGuardSeconds = std::max(0.0f, _destinyGuardSeconds - step);
            if (_destinyGuardSeconds <= 0.0f) {
                _destinyGuardTargetId = 0;
            }
        }
        if (_koltoDispenser.active) {
            tactical_abilities::tickKoltoDispenserZone(_game, *this, step);
        }
        if (_targetLockSeconds > 0.0f) {
            _targetLockSeconds = std::max(0.0f, _targetLockSeconds - step);
            auto locked = _targetLockTargetId ? _game.getObjectById<Creature>(_targetLockTargetId) : nullptr;
            if (_targetLockSeconds <= 0.0f || !locked || locked->isDead()) {
                clearTargetLock();
                if (_concentration.spellId == tactical_abilities::kGadgetTargetLock) {
                    endConcentration(nullptr);
                }
            }
        }
    }
    // COMBAT-2 / GEAR-3 short rest: track creatures with a charge pool or any
    // unattuned crafted item; the hostile scan runs once a second.
    bool trackShortRest = !_chargePools.empty();
    if (!trackShortRest) {
        for (const auto &[slot, eq] : _equipment) {
            (void)slot;
            if (eq && eq->isUnattuned()) {
                trackShortRest = true;
                break;
            }
        }
        if (!trackShortRest) {
            for (const auto &it : _items) {
                if (it && it->isUnattuned()) {
                    trackShortRest = true;
                    break;
                }
            }
        }
    }
    if (trackShortRest && !isDead()) {
        _shortRestScan -= step;
        if (_shortRestScan <= 0.0f) {
            _shortRestScan = 1.0f;
            _shortRestQuiet = !hostileWithin(sw5e::kRestHostileRangeMeters);
        }
        if (sw5e::advanceShortRest(_shortRestSeconds, step, _shortRestQuiet && !isInCombat())) {
            onRested(sw5e::RestKind::Short);
        }
    } else if (!trackShortRest && _shortRestSeconds > 0.0f) {
        _shortRestSeconds = 0.0f;
    }
    for (auto it = _abilityCooldowns.begin(); it != _abilityCooldowns.end();) {
        it->second -= step;
        if (it->second <= 0.0f) {
            it = _abilityCooldowns.erase(it);
        } else {
            ++it;
        }
    }
    if (_sunderTimer > 0.0f) {
        _sunderTimer -= step;
        if (_sunderTimer <= 0.0f) {
            _sunderTimer = 0.0f;
            _sunderPenalty = 0;
        }
    }
    if (_tauntTimer > 0.0f) {
        _tauntTimer -= step;
        if (_tauntTimer <= 0.0f) {
            _tauntTimer = 0.0f;
            _tauntTargetId = 0;
        }
    }
    if (_bossTauntWindowTimer > 0.0f) {
        _bossTauntWindowTimer -= step;
        if (_bossTauntWindowTimer <= 0.0f) {
            _bossTauntWindowTimer = 0.0f;
            _bossTauntCount = 0;
        }
    }
    for (size_t i = 0; i < _ccWindowTimer.size(); ++i) {
        if (_ccWindowTimer[i] > 0.0f) {
            _ccWindowTimer[i] -= step;
            if (_ccWindowTimer[i] <= 0.0f) {
                _ccWindowTimer[i] = 0.0f;
                _ccRecentCount[i] = 0;
            }
        }
    }
    if (_tutaminisTimer > 0.0f) {
        _tutaminisTimer -= step;
        if (_tutaminisTimer <= 0.0f) {
            _tutaminisTimer = 0.0f;
            _tutaminisFpBudget = 0;
        }
    }
    if (_darkRegenTimer > 0.0f) {
        _darkRegenTimer -= step;
        if (_darkRegenTimer <= 0.0f) {
            _darkRegenTimer = 0.0f;
            _darkRegenCheatUsed = false;
        }
    }
    if (_reviveGraceTimer > 0.0f) {
        _reviveGraceTimer = std::max(0.0f, _reviveGraceTimer - step);
    }
}

void Creature::activateReviveGrace(float durationSec) {
    if (durationSec > 0.0f && !_dead) {
        _reviveGraceTimer = std::max(_reviveGraceTimer, durationSec);
    }
}

void Creature::updateForceBlades(float dt) {
    if (_forceBladesTimer <= 0.0f || _forceBladesCount <= 0) {
        return;
    }
    if (_dead || isDebilitated() || !canExecuteActions() ||
        hasEffect(EffectType::Paralyze) || hasEffect(EffectType::CutSceneParalyze) ||
        hasEffect(EffectType::Sleep)) {
        clearForceBlades();
        return;
    }
    float step = std::max(0.0f, dt);
    _forceBladesTimer -= step;
    if (_forceBladesTimer <= 0.0f) {
        clearForceBlades();
        return;
    }
    constexpr float kTwoPi = 6.28318530718f;
    _forceBladesPhase = std::fmod(_forceBladesPhase + step * 3.2f, kTwoPi);
    const int n = static_cast<int>(_forceBladeNodes.size());
    for (int i = 0; i < n; ++i) {
        if (!_forceBladeNodes[i]) {
            continue;
        }
        float ang = _forceBladesPhase + (kTwoPi * static_cast<float>(i)) / static_cast<float>(std::max(1, n));
        glm::vec3 bladePos = _position + glm::vec3(1.35f * std::cos(ang), 1.35f * std::sin(ang), 1.15f);
        glm::mat4 tr = glm::translate(glm::mat4(1.0f), bladePos);
        tr = glm::rotate(tr, ang + glm::half_pi<float>(), glm::vec3(0.0f, 0.0f, 1.0f));
        tr = glm::rotate(tr, glm::radians(65.0f), glm::vec3(1.0f, 0.0f, 0.0f));
        _forceBladeNodes[i]->setLocalTransform(tr);
    }

    // Host/single-player periodic autonomous saber strikes within 4.5m.
    if (auto *coop = _game.coop(); coop && coop->isClient()) {
        return;
    }
    _forceBladesStrikeTimer -= step;
    if (_forceBladesStrikeTimer > 0.0f) {
        return;
    }
    _forceBladesStrikeTimer = 1.5f;

    auto module = _game.module();
    auto area = module ? module->area() : nullptr;
    if (!area) {
        return;
    }
    auto casterPtr = _game.getObjectById(_id);
    int struck = 0;
    const int bladeDmg = std::max(10, 12 + _attributes.getAggregateLevel() / 2);
    const auto areaCreatures = area->getObjectsByType(ObjectType::Creature);
    for (const auto &obj : areaCreatures) {
        auto foe = std::static_pointer_cast<Creature>(obj);
        if (!foe || foe.get() == this || foe->isDead() || !_services.game.reputes.getIsEnemy(*this, *foe)) {
            continue;
        }
        if (glm::distance(_position, foe->position()) > 4.5f) {
            continue;
        }
        auto dmg = std::make_shared<DamageEffect>(bladeDmg, DamageType::Blaster, DamagePower::Normal);
        dmg->setSaveFacingCreator(casterPtr);
        dmg->setSaveFacingSpellId(tactical_abilities::kForceLightsabers);
        foe->applyEffect(dmg, DurationType::Instant);
        hitvisuals::presentOn(_game, _services, hitvisuals::kSparksMelee, *foe);
        if (++struck >= _forceBladesCount) {
            break;
        }
    }
}

} // namespace game

} // namespace reone
