/*
 * Copyright (c) 2026 The reone project contributors
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 */

#include <algorithm>
#include <array>
#include <map>
#include <memory>
#include <string>
#include <vector>

#include <boost/json.hpp>
#include <gmock/gmock.h>
#include <gtest/gtest.h>

#include "../fixtures/engine.h"
#include "../fixtures/game.h"
#include "../fixtures/resource.h"
#include "../fixtures/scene.h"

#include "reone/game/action/castspellatobject.h"
#include "reone/game/action/equipitem.h"
#include "reone/game/attack.h"
#include "reone/game/companionbrain.h"
#include "reone/game/coopprogress.h"
#include "reone/game/coopsession.h"
#include "reone/game/d20/class.h"
#include "reone/game/d20/classes.h"
#include "reone/game/d20/k2feats.h"
#include "reone/game/d20/skill.h"
#include "reone/game/d20/spell.h"
#include "reone/game/d20/sw5erules.h"
#include "reone/game/d20/tacticalabilities.h"
#include "reone/game/effect/damage.h"
#include "reone/game/effect/damageresistance.h"
#include "reone/game/effect/forceresistanceincrease.h"
#include "reone/game/effect/heal.h"
#include "reone/game/effect/immunity.h"
#include "reone/game/equipmentoperation.h"
#include "reone/game/equipmentrules.h"
#include "reone/game/game.h"
#include "reone/game/itemdescription.h"
#include "reone/game/object/area.h"
#include "reone/game/object/creature.h"
#include "reone/game/object/item.h"
#include "reone/game/object/placeable.h"
#include "reone/game/object/store.h"
#include "reone/game/onhit.h"
#include "reone/game/outsidedialog.h"
#include "reone/game/party.h"
#include "reone/game/reputes.h"
#include "reone/game/storesession.h"
#include "reone/net/protocol.h"
#include "reone/net/transport.h"
#include "reone/resource/2da.h"
#include "reone/resource/gff.h"
#include "reone/resource/k2merge.h"
#include "reone/scene/collision.h"
#include "reone/script/program.h"

using namespace reone;
using namespace reone::game;
using namespace reone::resource;
using namespace testing;

namespace {

constexpr int kArmour = 1;
constexpr int kImplant = 2;
constexpr int kRobes = 3;
constexpr int kImplantNoAcEnchant = 4;
constexpr int kLightsaber = 8;
constexpr int kHead = 9;
constexpr int kHands = 10;
constexpr int kLeftArm = 11;
constexpr int kRightArm = 12;
constexpr int kBelt = 13;

std::shared_ptr<TwoDA> makeCraftTable(
    const std::vector<std::string> &columns,
    const std::vector<std::vector<std::string>> &rows) {
    TwoDA::Builder builder;
    builder.columns(columns);
    for (const auto &row : rows) {
        builder.row(row);
    }
    return std::shared_ptr<TwoDA>(builder.build());
}

class CraftForgeTest : public Test {
protected:
    void SetUp() override {
        _engine.init();
        _game = std::make_unique<Game>(
            GameID::KotOR, std::filesystem::path {}, _engine.options(), _engine.services(), _console);
        _game->initLocalServices();
        ON_CALL(_engine.sceneModule().graphs(), get(_)).WillByDefault(ReturnRef(_sceneGraph));

        EXPECT_CALL(_engine.resourceModule().twoDas(), get("baseitems"))
            .Times(AnyNumber())
            .WillRepeatedly(Return(makeCraftTable(
                {"equipableslots", "itemclass", "stacking", "weapontype", "rangedweapon", "modeltype",
                 "baseac", "dexbonus", "ac_enchant", "numdice", "dietoroll", "damageflags", "critthreat", "crithitmult", "reqfeat0"},
                {{"0x00010", "w_vbro", "1", "1", "0", "0", "", "", "-1", "1", "10", "8", "2", "2", ""},
                 {"0x00002", "a_class6", "1", "", "", "1", "6", "2", "2", "", "", "", "", "", ""},
                 {"0x00200", "i_implant", "1", "", "", "0", "", "", "0", "", "", "", "", "", "15"},
                 {"0x00002", "a_robes", "1", "", "", "0", "1", "8", "2", "", "", "", "", "", ""},
                 {"0x00200", "i_imp_noac", "1", "", "", "0", "", "", "", "", "", "", "", "", "15"},
                 {"0", "", "1", "", "", "0", "", "", "-1", "", "", "", "", "", ""},
                 {"0", "", "1", "", "", "0", "", "", "-1", "", "", "", "", "", ""},
                 {"0", "", "1", "", "", "0", "", "", "-1", "", "", "", "", "", ""},
                 {"0x00030", "w_lghtsbr", "1", "1", "0", "0", "", "", "-1", "2", "8", "128", "2", "2", ""},
                 {"0x00001", "a_head", "1", "", "", "0", "", "", "-1", "", "", "", "", "", ""},
                 {"0x00008", "a_gloves", "1", "", "", "0", "", "", "-1", "", "", "", "", "", ""},
                 {"0x00080", "i_larm", "1", "", "", "0", "", "", "-1", "", "", "", "", "", ""},
                 {"0x00100", "i_rarm", "1", "", "", "0", "", "", "-1", "", "", "", "", "", ""},
                 {"0x00400", "i_belt", "1", "", "", "0", "", "", "-1", "", "", "", "", "", ""}})));

        std::vector<std::vector<std::string>> costTables(26, {"", "", "0"});
        costTables[1] = {"iprp_bonuscost", "Bonus", "0"};
        costTables[4] = {"iprp_meleecost", "Melee", "0"};
        costTables[10] = {"iprp_srcost", "SR", "0"};
        costTables[12] = {"iprp_neg5cost", "Neg5", "0"};
        costTables[16] = {"iprp_damvulcost", "DamVul", "0"};
        costTables[21] = {"iprp_neg10cost", "Neg10", "0"};
        costTables[25] = {"iprp_onhitdc", "OnHitDC", "0"};
        EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_costtable"))
            .Times(AnyNumber())
            .WillRepeatedly(Return(makeCraftTable({"name", "label", "clientload"}, costTables)));

        EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_bonuscost"))
            .Times(AnyNumber())
            .WillRepeatedly(Return(makeCraftTable(
                {"name", "label", "cost", "value"},
                {{"0", "0", "0", "0"}, {"1", "+1", "1", "1"}, {"2", "+2", "2", "2"},
                 {"3", "+3", "3", "3"}, {"4", "+4", "4", "4"}, {"5", "+5", "5", "5"}})));

        EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_srcost"))
            .Times(AnyNumber())
            .WillRepeatedly(Return(makeCraftTable(
                {"name", "label", "cost", "value"},
                {{"0", "12", "1", "12"}, {"1", "18", "2", "18"}, {"2", "24", "3", "24"}})));

        EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_neg5cost"))
            .Times(AnyNumber())
            .WillRepeatedly(Return(makeCraftTable(
                {"name", "label", "cost", "value"},
                {{"0", "0", "0", "0"}, {"1", "-1", "1", "-1"}, {"2", "-2", "2", "-2"}, {"3", "-3", "3", "-3"}})));

        EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_damagetype"))
            .Times(AnyNumber())
            .WillRepeatedly(Return(makeCraftTable(
                {"label"},
                {{"Bludgeoning"}, {"Piercing"}, {"Slashing"}, {"Universal"},
                 {"Acid"}, {"Cold"}, {"Light Side"}, {"Electrical"}, {"Fire"},
                 {"Dark Side"}, {"Sonic"}, {"Ion"}, {"Energy"}})));

        EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_damvulcost"))
            .Times(AnyNumber())
            .WillRepeatedly(Return(makeCraftTable(
                {"name", "label", "value"},
                {{"0", "25%", "25"}, {"1", "50%", "50"}})));

        _area = _game->newArea();
        TestGameModule::setActiveModuleArea(*_game, _area);
    }

    void TearDown() override {
        Mock::VerifyAndClearExpectations(&_engine.resourceModule().twoDas());
        _engine.resourceModule().twoDas().allowAnyLookup();
    }

    std::shared_ptr<Item> makeBaseItem(int baseIdx, const std::string &tag = "test_saber") {
        auto gff = Gff::Builder()
                       .field(Gff::Field::newCExoString("Tag", tag))
                       .field(Gff::Field::newInt("BaseItem", baseIdx))
                       .field(Gff::Field::newWord("StackSize", 1))
                       .build();
        auto item = _game->newItem();
        item->deserialize(*gff, SerializedIdentityContext::templateResource());
        return item;
    }

    std::shared_ptr<Creature> addCreature() {
        auto creature = _game->newCreature();
        creature->setMaxHitPoints(80);
        creature->setCurrentHitPoints(80);
        _area->add(creature);
        return creature;
    }

    TestEngine _engine;
    StubConsole _console;
    NiceMock<scene::MockSceneGraph> _sceneGraph;
    std::unique_ptr<Game> _game;
    std::shared_ptr<Area> _area;
};

} // namespace

TEST_F(CraftForgeTest, skill_deflect_and_force_resistance_properties_drive_live_stats) {
    auto wearer = addCreature();
    wearer->attributes().setSkillRank(SkillType::Repair, 5);
    wearer->attributes().addFeat(FeatType::WeaponProficiencyLightsaber);
    wearer->attributes().addFeat(FeatType::Deflect);

    const int baseRepair = wearer->getSkillValue(SkillType::Repair);
    const int baseFr = wearer->getForceResistance();
    const int baseDeflect = wearer->getBlasterDeflectionModifier();

    auto saber = makeBaseItem(kLightsaber);
    std::vector<Item::PropertyEntry> props;

    Item::PropertyEntry skillBonus;
    skillBonus.chanceAppear = 100;
    skillBonus.propertyName = static_cast<uint16_t>(ItemProperty::SkillBonus);
    skillBonus.subtype = static_cast<uint16_t>(SkillType::Repair);
    skillBonus.costTable = 1;
    skillBonus.costValue = 4; // +4 Repair
    props.push_back(skillBonus);

    Item::PropertyEntry deflectBonus;
    deflectBonus.chanceAppear = 100;
    deflectBonus.propertyName = static_cast<uint16_t>(ItemProperty::BlasterBoltDeflectIncrease);
    deflectBonus.costTable = 1;
    deflectBonus.costValue = 3; // +3 Deflection
    props.push_back(deflectBonus);

    Item::PropertyEntry frBonus;
    frBonus.chanceAppear = 100;
    frBonus.propertyName = static_cast<uint16_t>(ItemProperty::ImprovedForceResistance);
    frBonus.costTable = 10;
    frBonus.costValue = 1; // Force Resistance 18
    props.push_back(frBonus);

    saber->setCraftMetadata(
        "cr_saber_1",
        "Harmonic Jedi Saber",
        "Forged by Kael - Q920",
        Item::kCraftFlagMasterwork,
        100,
        std::move(props));

    ASSERT_TRUE(wearer->equip(InventorySlots::rightWeapon, saber));
    EXPECT_EQ(baseRepair + 4, wearer->getSkillValue(SkillType::Repair));
    EXPECT_EQ(baseDeflect + 3, wearer->getBlasterDeflectionModifier());
    EXPECT_EQ(std::max(baseFr, 18), wearer->getForceResistance());

    EXPECT_TRUE(canAttemptBlasterDeflection(*wearer));
    const int deflectFeat = blasterDeflectionFeatBonus(*wearer);
    EXPECT_FALSE(resolveBlasterDeflection(10, deflectFeat, 10 + deflectFeat + 2));
    EXPECT_TRUE(resolveBlasterDeflection(10, deflectFeat + wearer->getBlasterDeflectionModifier(), 10 + deflectFeat + 2));
}

TEST_F(CraftForgeTest, soft_floor_durability_attenuates_bonuses_below_twenty_but_preserves_drawbacks_and_description) {
    auto wearer = addCreature();
    auto armour = makeBaseItem(kArmour, "crafted_plate");
    auto vanillaArmour = makeBaseItem(kArmour, "crafted_plate");
    vanillaArmour->setStackSize(1);

    std::vector<Item::PropertyEntry> props;
    Item::PropertyEntry tough;
    tough.chanceAppear = 100;
    tough.propertyName = static_cast<uint16_t>(ItemProperty::BonusFeat);
    tough.subtype = static_cast<uint16_t>(FeatType::Toughness);
    props.push_back(tough);

    Item::PropertyEntry acDown;
    acDown.chanceAppear = 100;
    acDown.propertyName = static_cast<uint16_t>(ItemProperty::DecreasedAc);
    acDown.subtype = 0;
    acDown.costTable = 12;
    acDown.costValue = 2; // -2 AC drawback
    props.push_back(acDown);

    armour->setCraftMetadata(
        "cr_plate_7",
        "Corrupted Beskar Cuirass",
        "Forged by Lyra - Q880",
        Item::kCraftFlagMasterwork | Item::kCraftFlagCorrupted,
        100,
        std::move(props));

    EXPECT_FALSE(armour->isStackCompatibleWith(*vanillaArmour)) << "crafted items must never stack with vanilla";
    EXPECT_EQ("Corrupted Beskar Cuirass", armour->localizedName());

    ASSERT_TRUE(wearer->equip(InventorySlots::body, armour));
    EXPECT_TRUE(wearer->hasEffectiveFeat(FeatType::Toughness));
    const int fullDef = wearer->getDefense();

    armour->setCraftDurability(15);
    wearer->refreshEquippedItems();
    EXPECT_TRUE(armour->isAttenuated());
    EXPECT_FALSE(wearer->hasEffectiveFeat(FeatType::Toughness)) << "positive craft feat attenuates below 20 durability";
    EXPECT_EQ(armour->properties().size(), 1u) << "Corrupted drawback property remains active while worn";
    EXPECT_EQ(fullDef, wearer->getDefense());

    auto linesLow = joinItemDescriptionLines(buildItemDescriptionLines(*armour, _engine.services()));
    EXPECT_NE(std::string::npos, linesLow.find("Forged by Lyra - Q880"));
    EXPECT_NE(std::string::npos, linesLow.find("Corrupted Over-Tuned"));
    EXPECT_NE(std::string::npos, linesLow.find("Condition: 15/100 (Worn - Craft Bonuses Attenuated)"));

    armour->setCraftDurability(100);
    wearer->refreshEquippedItems();
    EXPECT_FALSE(armour->isAttenuated());
    EXPECT_TRUE(wearer->hasEffectiveFeat(FeatType::Toughness)) << "repair to 100 restores positive craft feat";
}

TEST_F(CraftForgeTest, only_crafted_wards_and_non_item_immunity_pass_a_gear_check) {
    auto wearer = addCreature();

    // A crafted armour carrying three immunity kinds: the first two are active, the third is dormant.
    auto armour = makeBaseItem(kArmour, "cr_ward_plate");
    std::vector<Item::PropertyEntry> props;
    for (auto type : {ImmunityType::Poison, ImmunityType::Paralysis, ImmunityType::Stun}) {
        Item::PropertyEntry ward;
        ward.chanceAppear = 100;
        ward.propertyName = static_cast<uint16_t>(ItemProperty::Immunity);
        ward.subtype = static_cast<uint16_t>(type);
        props.push_back(ward);
    }
    armour->setCraftMetadata("cr_ward_1", "Warded Plate", "Forged by Lyra", 0, 100, std::move(props));
    ASSERT_TRUE(wearer->equip(InventorySlots::body, armour));

    // A retail weapon with the same property kind as a ward: Fear immunity.
    auto retailGff = Gff::Builder()
                         .field(Gff::Field::newCExoString("Tag", "retail_fear_blade"))
                         .field(Gff::Field::newInt("BaseItem", 0))
                         .field(Gff::Field::newWord("StackSize", 1))
                         .field(Gff::Field::newList(
                             "PropertiesList",
                             {Gff::Builder()
                                  .field(Gff::Field::newWord("PropertyName", static_cast<uint16_t>(ItemProperty::Immunity)))
                                  .field(Gff::Field::newWord("Subtype", static_cast<uint16_t>(ImmunityType::Fear)))
                                  .field(Gff::Field::newByte("CostTable", 0))
                                  .field(Gff::Field::newWord("CostValue", 0))
                                  .field(Gff::Field::newByte("UpgradeType", 255))
                                  .build()}))
                         .build();
    auto retail = _game->newItem();
    retail->deserialize(*retailGff, SerializedIdentityContext::templateResource());
    ASSERT_FALSE(retail->hasCraftMetadata());
    ASSERT_TRUE(wearer->equip(InventorySlots::rightWeapon, retail));

    EXPECT_TRUE(wearer->passesGearCheck(ImmunityType::Poison));
    EXPECT_TRUE(wearer->passesGearCheck(ImmunityType::Paralysis));
    EXPECT_FALSE(wearer->passesGearCheck(ImmunityType::Stun)) << "a dormant crafted ward does not pass";
    EXPECT_FALSE(wearer->hasEffectImmunity(ImmunityType::Stun));
    EXPECT_TRUE(wearer->hasEffectImmunity(ImmunityType::Fear)) << "the retail item still grants its immunity";
    EXPECT_FALSE(wearer->passesGearCheck(ImmunityType::Fear)) << "but a retail item never passes a check";

    // A non-item source (a Force power's effect) passes.
    EXPECT_FALSE(wearer->passesGearCheck(ImmunityType::MindSpells));
    wearer->applyEffect(std::make_shared<ImmunityEffect>(ImmunityType::MindSpells), DurationType::Temporary, 30.0f);
    EXPECT_TRUE(wearer->passesGearCheck(ImmunityType::MindSpells));

    // Taking the armour off removes its wards.
    ASSERT_TRUE(wearer->takeEquippedItem(armour));
    EXPECT_FALSE(wearer->passesGearCheck(ImmunityType::Poison));
}

TEST_F(CraftForgeTest, a_void_check_reads_force_resistance_from_crafted_gear_and_non_item_sources_only) {
    auto wearer = addCreature();
    ASSERT_EQ(0, wearer->gearCheckForceResistance());

    // A retail robe with Force resistance 18: it protects, but a check does not count it.
    auto retailGff = Gff::Builder()
                         .field(Gff::Field::newCExoString("Tag", "retail_fr_robe"))
                         .field(Gff::Field::newInt("BaseItem", 0))
                         .field(Gff::Field::newWord("StackSize", 1))
                         .field(Gff::Field::newList(
                             "PropertiesList",
                             {Gff::Builder()
                                  .field(Gff::Field::newWord("PropertyName",
                                                             static_cast<uint16_t>(ItemProperty::ImprovedForceResistance)))
                                  .field(Gff::Field::newWord("Subtype", 0))
                                  .field(Gff::Field::newByte("CostTable", 10))
                                  .field(Gff::Field::newWord("CostValue", 1))
                                  .field(Gff::Field::newByte("UpgradeType", 255))
                                  .build()}))
                         .build();
    auto retail = _game->newItem();
    retail->deserialize(*retailGff, SerializedIdentityContext::templateResource());
    ASSERT_FALSE(retail->hasCraftMetadata());
    ASSERT_TRUE(wearer->equip(InventorySlots::rightWeapon, retail));
    const int retailFr = wearer->getForceResistance();
    EXPECT_GT(retailFr, 0) << "the retail item still grants its Force resistance";
    EXPECT_EQ(0, wearer->gearCheckForceResistance()) << "but a retail item never passes a check";

    // A crafted saber with Force resistance 18 counts.
    auto saber = makeBaseItem(kLightsaber);
    std::vector<Item::PropertyEntry> props;
    Item::PropertyEntry frBonus;
    frBonus.chanceAppear = 100;
    frBonus.propertyName = static_cast<uint16_t>(ItemProperty::ImprovedForceResistance);
    frBonus.costTable = 10;
    frBonus.costValue = 1; // Force Resistance 18
    props.push_back(frBonus);
    saber->setCraftMetadata("cr_void_1", "Void Saber", "Forged by Kael", Item::kCraftFlagMasterwork, 100,
                            std::move(props));
    ASSERT_TRUE(wearer->takeEquippedItem(retail));
    ASSERT_TRUE(wearer->equip(InventorySlots::rightWeapon, saber));
    EXPECT_EQ(18, wearer->gearCheckForceResistance());
    EXPECT_EQ(18, wearer->getForceResistance());

    // A non-item source counts, and the best one wins (resistances do not stack).
    wearer->applyEffect(std::make_shared<ForceResistanceIncreaseEffect>(25), DurationType::Temporary, 30.0f);
    EXPECT_EQ(25, wearer->gearCheckForceResistance());

    // Taking the saber off leaves the Force power.
    ASSERT_TRUE(wearer->takeEquippedItem(saber));
    EXPECT_EQ(25, wearer->gearCheckForceResistance());
}

TEST_F(CraftForgeTest, element_and_resolve_checks_read_crafted_gear_and_non_item_sources_only) {
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_resistcost"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(makeCraftTable({"name", "label", "amount"}, {{"0", "5", "5"}, {"1", "10", "10"}})));
    auto wearer = addCreature();
    const int will = wearer->getSavingThrow(3);
    EXPECT_EQ(will, wearer->gearCheckSavingThrow(3));
    EXPECT_EQ(0, wearer->gearCheckDamageResistance(DamageType::Electrical));

    auto saveProp = [] {
        Item::PropertyEntry p;
        p.chanceAppear = 100;
        p.propertyName = static_cast<uint16_t>(ItemProperty::ImprovedSavingThrow);
        p.subtype = static_cast<uint16_t>(SavingThrowType::All);
        p.costTable = 1;
        p.costValue = 4; // +4 to every save
        return p;
    };
    auto resistProp = [] {
        Item::PropertyEntry p;
        p.chanceAppear = 100;
        p.propertyName = static_cast<uint16_t>(ItemProperty::DamageResistance);
        p.subtype = 7; // Electrical
        p.costTable = 7;
        p.costValue = 1; // resist 10
        return p;
    };
    auto gffProp = [](const Item::PropertyEntry &p) {
        return Gff::Builder()
            .field(Gff::Field::newWord("PropertyName", p.propertyName))
            .field(Gff::Field::newWord("Subtype", p.subtype))
            .field(Gff::Field::newByte("CostTable", p.costTable))
            .field(Gff::Field::newWord("CostValue", p.costValue))
            .field(Gff::Field::newByte("UpgradeType", 255))
            .build();
    };

    // Retail armour with +4 saves and electrical resistance 10: it protects, but a check counts neither.
    auto retailGff = Gff::Builder()
                         .field(Gff::Field::newCExoString("Tag", "retail_ward_plate"))
                         .field(Gff::Field::newInt("BaseItem", kArmour))
                         .field(Gff::Field::newWord("StackSize", 1))
                         .field(Gff::Field::newList("PropertiesList", {gffProp(saveProp()), gffProp(resistProp())}))
                         .build();
    auto retail = _game->newItem();
    retail->deserialize(*retailGff, SerializedIdentityContext::templateResource());
    ASSERT_FALSE(retail->hasCraftMetadata());
    ASSERT_TRUE(wearer->equip(InventorySlots::body, retail));
    EXPECT_EQ(will + 4, wearer->getSavingThrow(3)) << "the retail item still grants its saves";
    EXPECT_EQ(will, wearer->gearCheckSavingThrow(3)) << "but a retail item never passes a check";
    EXPECT_EQ(10, wearer->gearCheckDamageResistance(DamageType::Electrical, true));
    EXPECT_EQ(0, wearer->gearCheckDamageResistance(DamageType::Electrical));

    // The same properties on crafted armour count.
    auto plate = makeBaseItem(kArmour, "cr_ward_plate");
    std::vector<Item::PropertyEntry> props {saveProp(), resistProp()};
    plate->setCraftMetadata("cr_ward_1", "Insulated Plate", "Forged by Kael", Item::kCraftFlagMasterwork, 100,
                            std::move(props));
    ASSERT_TRUE(wearer->takeEquippedItem(retail));
    ASSERT_TRUE(wearer->equip(InventorySlots::body, plate));
    EXPECT_EQ(will + 4, wearer->gearCheckSavingThrow(3));
    EXPECT_EQ(will + 4, wearer->getSavingThrow(3));
    EXPECT_EQ(10, wearer->gearCheckDamageResistance(DamageType::Electrical));
    EXPECT_EQ(0, wearer->gearCheckDamageResistance(DamageType::Fire)) << "resistance answers only its own type";

    // A non-item source counts, and the best resistance wins.
    ASSERT_TRUE(wearer->takeEquippedItem(plate));
    wearer->applyEffect(std::make_shared<DamageResistanceEffect>(DamageType::Fire, 15, 0), DurationType::Temporary, 30.0f);
    EXPECT_EQ(15, wearer->gearCheckDamageResistance(DamageType::Fire));
    EXPECT_EQ(0, wearer->gearCheckDamageResistance(DamageType::Electrical));
    EXPECT_EQ(will, wearer->gearCheckSavingThrow(3));
}

TEST_F(CraftForgeTest, damage_vulnerability_tooltip_formats_percentage_instead_of_raw_row) {
    auto blaster = makeBaseItem(kArmour, "cr_vul_plate");

    std::vector<Item::PropertyEntry> props;
    Item::PropertyEntry vul;
    vul.chanceAppear = 100;
    vul.propertyName = static_cast<uint16_t>(ItemProperty::DamageVulnerability);
    vul.subtype = 12; // Energy
    vul.costTable = 16; // iprp_damvulcost
    vul.costValue = 1; // 50% in CraftForgeTest table
    props.push_back(vul);

    blaster->setCraftMetadata(
        "cr_vul_1",
        "Corrupted Repeater",
        "Forged by Vex - Q950",
        Item::kCraftFlagCorrupted,
        100,
        std::move(props));

    auto lines = joinItemDescriptionLines(buildItemDescriptionLines(*blaster, _engine.services()));
    EXPECT_NE(std::string::npos, lines.find("Damage Vulnerability: Energy 50%")) << lines;
    EXPECT_EQ(std::string::npos, lines.find("Damage Vulnerability: Energy 4")) << lines;
    EXPECT_EQ(std::string::npos, lines.find("Damage Vulnerability: Energy 1\n")) << lines;
}

TEST_F(CraftForgeTest, gear2_save_edge_matching_cancellation_and_attenuation) {
    auto wearer = addCreature();
    auto implant = makeBaseItem(kImplant, "gear2_save_edge_imp");

    Item::PropertyEntry disIon;
    disIon.chanceAppear = 100;
    disIon.propertyName = static_cast<uint16_t>(ItemProperty::SaveEdge);
    disIon.paramTable = 1;
    disIon.subtype = static_cast<uint16_t>(SavingThrowType::Ion);
    disIon.costValue = Item::kSaveEdgeDisadvantage;

    Item::PropertyEntry advFort;
    advFort.chanceAppear = 100;
    advFort.propertyName = static_cast<uint16_t>(ItemProperty::SaveEdge);
    advFort.paramTable = 0;
    advFort.subtype = 1; // Fortitude
    advFort.costValue = Item::kSaveEdgeAdvantage;

    Item::PropertyEntry advForce;
    advForce.chanceAppear = 100;
    advForce.propertyName = static_cast<uint16_t>(ItemProperty::SaveEdge);
    advForce.paramTable = 1;
    advForce.subtype = static_cast<uint16_t>(SavingThrowType::ForcePower);
    advForce.costValue = Item::kSaveEdgeAdvantage;

    implant->setCraftMetadata(
        "cr_gear2_1",
        "Bio-Optic Neural Implant",
        "Forged by T3",
        Item::kCraftFlagMasterwork,
        100,
        {disIon, advFort, advForce});
    ASSERT_TRUE(wearer->equip(InventorySlots::implant, implant));

    EXPECT_EQ(sw5e::Edge::Disadvantage, wearer->edgeFor(sw5e::RollKind::Save, nullptr, 2, SavingThrowType::Ion));
    EXPECT_EQ(sw5e::Edge::Advantage, wearer->edgeFor(sw5e::RollKind::Save, nullptr, 1, SavingThrowType::Poison))
        << "vs_ion must not bleed into non-ion Fortitude saves";
    EXPECT_EQ(sw5e::Edge::None, wearer->edgeFor(sw5e::RollKind::Save, nullptr, 2, SavingThrowType::Fire));
    auto mixedSources = wearer->edgeSourcesFor(sw5e::RollKind::Save, nullptr, 1, SavingThrowType::Ion);
    EXPECT_TRUE(mixedSources.advantage);
    EXPECT_TRUE(mixedSources.disadvantage);
    EXPECT_EQ(sw5e::Edge::None, wearer->edgeFor(sw5e::RollKind::Save, nullptr, 1, SavingThrowType::Ion))
        << "advantage on Fortitude and disadvantage vs Ion cancel";
    EXPECT_EQ(sw5e::Edge::Advantage, wearer->edgeFor(sw5e::RollKind::Save, nullptr, 3, SavingThrowType::ForcePower));

    // Dual _edgeGrants on RollKind::Save preserve separate adv/dis sources until final collapse.
    wearer->grantEdge(sw5e::RollKind::Save, sw5e::Edge::Advantage, 10.0f);
    wearer->grantEdge(sw5e::RollKind::Save, sw5e::Edge::Disadvantage, 10.0f);
    auto grantSources = wearer->edgeSourcesFor(sw5e::RollKind::Save, nullptr, 2, SavingThrowType::Fire);
    EXPECT_TRUE(grantSources.advantage);
    EXPECT_TRUE(grantSources.disadvantage);
    EXPECT_EQ(sw5e::Edge::None, wearer->edgeFor(sw5e::RollKind::Save, nullptr, 2, SavingThrowType::Fire));
    wearer->clearEdgeGrants();

    // Attenuation (< 20 durability) preserves dis vs_ion while attenuating adv perks.
    implant->setCraftDurability(10);
    wearer->refreshEquippedItems();
    EXPECT_EQ(sw5e::Edge::Disadvantage, wearer->edgeFor(sw5e::RollKind::Save, nullptr, 2, SavingThrowType::Ion));
    EXPECT_EQ(sw5e::Edge::None, wearer->edgeFor(sw5e::RollKind::Save, nullptr, 1, SavingThrowType::Poison));
    EXPECT_EQ(sw5e::Edge::None, wearer->edgeFor(sw5e::RollKind::Save, nullptr, 3, SavingThrowType::ForcePower));
}

TEST_F(CraftForgeTest, gear2_unarmoured_subdermal_suppression_tooltip_evasion_and_feat_gate) {
    auto wearer = addCreature();
    auto implant = makeBaseItem(kImplant, "gear2_sub_imp");
    auto robes = makeBaseItem(kRobes, "gear2_robes");

    EXPECT_EQ(EquipmentCandidateReason::MissingRequiredFeat, getItemUseRestriction(*wearer, *implant));
    wearer->attributes().addFeat(FeatType::ImplantLevel2);
    EXPECT_EQ(EquipmentCandidateReason::None, getItemUseRestriction(*wearer, *implant));

    Item::PropertyEntry disIon;
    disIon.chanceAppear = 100;
    disIon.propertyName = static_cast<uint16_t>(ItemProperty::SaveEdge);
    disIon.paramTable = 1;
    disIon.subtype = static_cast<uint16_t>(SavingThrowType::Ion);
    disIon.costValue = Item::kSaveEdgeDisadvantage;

    Item::PropertyEntry advFort;
    advFort.chanceAppear = 100;
    advFort.propertyName = static_cast<uint16_t>(ItemProperty::SaveEdge);
    advFort.paramTable = 0;
    advFort.subtype = 1;
    advFort.costValue = Item::kSaveEdgeAdvantage;

    Item::PropertyEntry ac3;
    ac3.chanceAppear = 100;
    ac3.propertyName = static_cast<uint16_t>(ItemProperty::AcBonus);
    ac3.costTable = 1;
    ac3.costValue = 3;

    Item::PropertyEntry str1;
    str1.chanceAppear = 100;
    str1.propertyName = static_cast<uint16_t>(ItemProperty::AbilityBonus);
    str1.subtype = static_cast<uint16_t>(Ability::Strength);
    str1.costTable = 1;
    str1.costValue = 1;

    Item::PropertyEntry evasion;
    evasion.chanceAppear = 100;
    evasion.propertyName = static_cast<uint16_t>(ItemProperty::BonusFeat);
    evasion.subtype = static_cast<uint16_t>(FeatType::Evasion);

    implant->setCraftMetadata(
        "cr_gear2_sub",
        "Subdermal Reflex Lattice",
        "Forged by Vex",
        Item::kCraftFlagUnarmouredOnly | Item::kCraftFlagMasterwork,
        100,
        {disIon, advFort, ac3, str1, evasion});

    const int baseDefense = wearer->getDefense();
    const int baseStr = wearer->attributes().strength();
    ASSERT_TRUE(wearer->equip(InventorySlots::implant, implant));
    EXPECT_FALSE(implant->isUnarmouredSuppressed());
    EXPECT_EQ(baseDefense + 3, wearer->getDefense());
    EXPECT_EQ(baseStr + 1, wearer->getEffectiveAbilityScore(Ability::Strength));
    EXPECT_TRUE(wearer->hasEffectiveFeat(FeatType::Evasion));
    EXPECT_TRUE(k2feats::hasEvasion([&](FeatType f) { return wearer->hasEffectiveFeat(f); }));
    EXPECT_EQ(0, k2feats::reflexAdjustedDamage(40, true, true));

    std::string unarmouredDesc = joinItemDescriptionLines(buildItemDescriptionLines(*implant, _engine.services()));
    EXPECT_NE(std::string::npos, unarmouredDesc.find("Subdermal Armor: Active only without body armor")) << unarmouredDesc;
    EXPECT_EQ(std::string::npos, unarmouredDesc.find("Suppressed while body slot filled")) << unarmouredDesc;
    EXPECT_NE(std::string::npos, unarmouredDesc.find("Disadvantage on Saves vs. Ion")) << unarmouredDesc;
    EXPECT_NE(std::string::npos, unarmouredDesc.find("Advantage on Fortitude Saves")) << unarmouredDesc;

    // Equipping even 1-AC robes fills InventorySlots::body and suppresses subdermal AC while keeping STR/SaveEdge/Evasion.
    ASSERT_TRUE(wearer->equip(InventorySlots::body, robes));
    EXPECT_TRUE(implant->isUnarmouredSuppressed());
    EXPECT_EQ(baseDefense + 1, wearer->getDefense());
    EXPECT_EQ(baseStr + 1, wearer->getEffectiveAbilityScore(Ability::Strength));
    EXPECT_TRUE(wearer->hasEffectiveFeat(FeatType::Evasion));
    EXPECT_EQ(sw5e::Edge::Disadvantage, wearer->edgeFor(sw5e::RollKind::Save, nullptr, 2, SavingThrowType::Ion));

    std::string armouredDesc = joinItemDescriptionLines(buildItemDescriptionLines(*implant, _engine.services()));
    EXPECT_NE(std::string::npos, armouredDesc.find("Suppressed while body slot filled: +3 Defense")) << armouredDesc;

    // Invalid SaveEdge costValue renders neither Advantage nor Disadvantage.
    Item::PropertyEntry badSaveEdge;
    badSaveEdge.chanceAppear = 100;
    badSaveEdge.propertyName = static_cast<uint16_t>(ItemProperty::SaveEdge);
    badSaveEdge.paramTable = 0;
    badSaveEdge.subtype = 0;
    badSaveEdge.costValue = 99;
    auto badEdgeItem = makeBaseItem(kImplant, "gear2_bad_save_edge");
    badEdgeItem->setCraftMetadata("cr_bad_se", "Bad Edge", "", 0, 100, {badSaveEdge});
    std::string badEdgeDesc = joinItemDescriptionLines(buildItemDescriptionLines(*badEdgeItem, _engine.services()));
    EXPECT_EQ(std::string::npos, badEdgeDesc.find("Advantage on")) << badEdgeDesc;
    EXPECT_EQ(std::string::npos, badEdgeDesc.find("Disadvantage on")) << badEdgeDesc;

    // replaceEquipment on body keeps suppression active; replaceEquipment on implant swaps suppression cleanly.
    auto robes2 = makeBaseItem(kRobes, "gear2_robes2");
    ASSERT_TRUE(wearer->replaceEquipment(InventorySlots::body, robes2, *wearer));
    EXPECT_TRUE(implant->isUnarmouredSuppressed());
    EXPECT_EQ(baseDefense + 1, wearer->getDefense());

    auto implant2 = makeBaseItem(kImplantNoAcEnchant, "gear2_sub_imp2");
    implant2->setCraftMetadata(
        "cr_gear2_sub2",
        "Fallback AC Implant",
        "",
        Item::kCraftFlagUnarmouredOnly,
        100,
        {disIon, advFort, ac3});
    ASSERT_TRUE(wearer->replaceEquipment(InventorySlots::implant, implant2, *wearer));
    EXPECT_FALSE(implant->isUnarmouredSuppressed());
    EXPECT_TRUE(implant2->isUnarmouredSuppressed());
    EXPECT_EQ(baseDefense + 1, wearer->getDefense());

    // Taking off robes enables ACBonus::Invalid -> ACBonus::Dodge fallback (+3 Defense).
    ASSERT_TRUE(wearer->takeEquippedItem(robes2));
    EXPECT_FALSE(implant2->isUnarmouredSuppressed());
    EXPECT_EQ(baseDefense + 3, wearer->getDefense());

    // Attenuation (< 20 durability) on unarmoured-only implant disables +3 Defense & advFort, preserves disIon.
    implant2->setCraftDurability(10);
    wearer->refreshEquippedItems();
    EXPECT_EQ(baseDefense, wearer->getDefense());
    EXPECT_EQ(sw5e::Edge::None, wearer->edgeFor(sw5e::RollKind::Save, nullptr, 1, SavingThrowType::Poison));
    EXPECT_EQ(sw5e::Edge::Disadvantage, wearer->edgeFor(sw5e::RollKind::Save, nullptr, 2, SavingThrowType::Ion));
    EXPECT_NE(std::string::npos,
              joinItemDescriptionLines(buildItemDescriptionLines(*implant2, _engine.services())).find("(Worn"));

    // Clearing kCraftFlagUnarmouredOnly via setCraftMetadata resets _unarmouredSuppressed immediately.
    bool removedBagItem = false;
    ASSERT_TRUE(wearer->removeItem(robes, removedBagItem));
    ASSERT_TRUE(wearer->equip(InventorySlots::body, robes));
    EXPECT_TRUE(implant2->isUnarmouredSuppressed());
    implant2->setCraftMetadata("cr_gear2_sub2", "No Longer Unarmoured", "", 0, 100, {ac3});
    wearer->refreshEquippedItems();
    EXPECT_FALSE(implant2->isUnarmouredOnly());
    EXPECT_FALSE(implant2->isUnarmouredSuppressed());
    EXPECT_EQ(baseDefense + 1 + 3, wearer->getDefense());

    // Cloning a suppressed implant clears suppression cleanly.
    ASSERT_TRUE(wearer->removeItem(implant, removedBagItem));
    ASSERT_TRUE(wearer->replaceEquipment(InventorySlots::implant, implant, *wearer));
    EXPECT_TRUE(implant->isUnarmouredSuppressed());
    auto cloned = _game->newItem();
    cloned->clone(*implant);
    EXPECT_FALSE(cloned->isUnarmouredSuppressed());

    // Taking off robes restores subdermal +3 immediately.
    ASSERT_TRUE(wearer->takeEquippedItem(robes));
    EXPECT_FALSE(implant->isUnarmouredSuppressed());
    EXPECT_EQ(baseDefense + 3, wearer->getDefense());
}

TEST_F(CraftForgeTest, gear3_unattuned_item_suppresses_positive_props_preserves_base_and_drawbacks_and_tooltip) {
    auto wearer = addCreature();
    wearer->attributes().addFeat(FeatType::WeaponProficiencyLightsaber);

    auto saber = makeBaseItem(kLightsaber, "gear3_keyed_saber");
    std::vector<Item::PropertyEntry> props;

    Item::PropertyEntry tough;
    tough.chanceAppear = 100;
    tough.propertyName = static_cast<uint16_t>(ItemProperty::BonusFeat);
    tough.subtype = static_cast<uint16_t>(FeatType::Toughness);
    props.push_back(tough);

    Item::PropertyEntry atk;
    atk.chanceAppear = 100;
    atk.propertyName = static_cast<uint16_t>(ItemProperty::AttackBonus);
    atk.costTable = 1;
    atk.costValue = 3;
    props.push_back(atk);

    Item::PropertyEntry acDown;
    acDown.chanceAppear = 100;
    acDown.propertyName = static_cast<uint16_t>(ItemProperty::DecreasedAc);
    acDown.costTable = 12;
    acDown.costValue = 2;
    props.push_back(acDown);

    saber->setCraftMetadata(
        "cr_gear3_1",
        "Keyed Corrupted Saber",
        "Forged by Vex - Q900",
        Item::kCraftFlagMasterwork | Item::kCraftFlagCorrupted | Item::kCraftFlagRequiresAttunement,
        100,
        std::move(props));

    ASSERT_TRUE(wearer->equip(InventorySlots::rightWeapon, saber));
    EXPECT_TRUE(saber->requiresAttunement());
    EXPECT_FALSE(saber->isAttuned());
    EXPECT_TRUE(saber->isUnattuned());
    EXPECT_FALSE(saber->isDurabilityAttenuated());
    EXPECT_TRUE(saber->isAttenuated());
    EXPECT_FALSE(wearer->hasEffectiveFeat(FeatType::Toughness)) << "unkeyed item suppresses positive feat";
    EXPECT_EQ(2, saber->numDice()) << "base weapon dice stay active";
    EXPECT_EQ(8, saber->dieToRoll());
    ASSERT_EQ(1u, saber->properties().size()) << "drawback property stays active while unkeyed";
    EXPECT_EQ(static_cast<uint16_t>(ItemProperty::DecreasedAc), saber->properties()[0].propertyName);

    const std::string unkeyedDesc = joinItemDescriptionLines(buildItemDescriptionLines(*saber, _engine.services()));
    EXPECT_NE(std::string::npos, unkeyedDesc.find("Keyed Gear: Unkeyed (Craft Bonuses Suppressed)")) << unkeyedDesc;
    EXPECT_NE(std::string::npos, unkeyedDesc.find("Condition: 100/100")) << unkeyedDesc;
    EXPECT_EQ(std::string::npos, unkeyedDesc.find("Worn")) << unkeyedDesc;

    saber->setCraftAttuned(true);
    wearer->refreshEquippedItems();
    EXPECT_TRUE(saber->isAttuned());
    EXPECT_FALSE(saber->isUnattuned());
    EXPECT_FALSE(saber->isAttenuated());
    EXPECT_TRUE(wearer->hasEffectiveFeat(FeatType::Toughness));
    const std::string keyedDesc = joinItemDescriptionLines(buildItemDescriptionLines(*saber, _engine.services()));
    EXPECT_NE(std::string::npos, keyedDesc.find("Keyed Gear: Keyed (Full Power)")) << keyedDesc;

    // Durability < 20 still attenuates a keyed item without clearing its keyed bit.
    saber->setCraftDurability(15);
    wearer->refreshEquippedItems();
    EXPECT_TRUE(saber->isAttuned());
    EXPECT_TRUE(saber->isDurabilityAttenuated());
    EXPECT_TRUE(saber->isAttenuated());
    EXPECT_FALSE(wearer->hasEffectiveFeat(FeatType::Toughness));
    const std::string wornKeyedDesc = joinItemDescriptionLines(buildItemDescriptionLines(*saber, _engine.services()));
    EXPECT_NE(std::string::npos, wornKeyedDesc.find("Keyed Gear: Keyed (Craft Bonuses Attenuated - Repair Required)")) << wornKeyedDesc;
    EXPECT_NE(std::string::npos, wornKeyedDesc.find("Condition: 15/100 (Worn - Craft Bonuses Attenuated)")) << wornKeyedDesc;

    // Repairing restores power while keyed, and unkeying suppresses again.
    saber->setCraftDurability(100);
    wearer->refreshEquippedItems();
    EXPECT_FALSE(saber->isAttenuated());
    EXPECT_TRUE(wearer->hasEffectiveFeat(FeatType::Toughness));

    saber->setCraftAttuned(false);
    wearer->refreshEquippedItems();
    EXPECT_FALSE(saber->isAttuned());
    EXPECT_TRUE(saber->isAttenuated());
    EXPECT_FALSE(wearer->hasEffectiveFeat(FeatType::Toughness));

    // Normal forged item without kCraftFlagRequiresAttunement ignores setCraftAttuned(true).
    auto normalSaber = makeBaseItem(kLightsaber, "gear3_normal_saber");
    normalSaber->setCraftMetadata("cr_gear3_norm", "Plain Saber", "Forged by Vex", Item::kCraftFlagMasterwork, 100, {});
    normalSaber->setCraftAttuned(true);
    EXPECT_FALSE(normalSaber->isAttuned());
    EXPECT_FALSE(normalSaber->isAttenuated());
}

TEST_F(CraftForgeTest, gear3_transfer_to_other_owner_clears_attunement_but_same_owner_keeps_it) {
    auto giver = addCreature();
    auto receiver = addCreature();
    auto chest = _game->newPlaceable();
    _area->add(chest);
    giver->attributes().addFeat(FeatType::WeaponProficiencyLightsaber);

    auto saber = makeBaseItem(kLightsaber, "gear3_xfer_saber");
    saber->setCraftMetadata(
        "cr_gear3_xfer",
        "Transfer Saber",
        "Forged by Vex",
        Item::kCraftFlagMasterwork | Item::kCraftFlagRequiresAttunement | Item::kCraftFlagAttuned,
        100,
        {});
    ASSERT_TRUE(giver->equip(InventorySlots::rightWeapon, saber));
    EXPECT_TRUE(saber->isAttuned());

    // Moving equipped item to same owner's backpack preserves attunement.
    EXPECT_TRUE(transferItemTo(*_game, saber, *giver));
    EXPECT_TRUE(saber->isAttuned());
    EXPECT_FALSE(saber->isEquipped());

    // Transferring to another creature clears kCraftFlagAttuned while keeping kCraftFlagRequiresAttunement.
    EXPECT_TRUE(transferItemTo(*_game, saber, *receiver));
    EXPECT_FALSE(saber->isAttuned());
    EXPECT_TRUE(saber->requiresAttunement());

    // Moving a keyed item into a placeable container also clears attunement.
    saber->setCraftAttuned(true);
    EXPECT_TRUE(saber->isAttuned());
    EXPECT_TRUE(transferItemTo(*_game, saber, *chest));
    EXPECT_FALSE(saber->isAttuned());
    EXPECT_TRUE(saber->requiresAttunement());
}

TEST_F(CraftForgeTest, gear3_remaining_ownership_transfers_clear_attunement_while_self_swap_keeps_it) {
    auto giver = addCreature();
    auto receiver = addCreature();
    auto chest = _game->newPlaceable();
    _area->add(chest);
    giver->attributes().addFeat(FeatType::WeaponProficiencyLightsaber);
    receiver->attributes().addFeat(FeatType::WeaponProficiencyLightsaber);

    auto makeKeyedSaber = [&](const std::string &cid, const std::string &tag, bool attuned = true) {
        auto it = makeBaseItem(kLightsaber, tag);
        it->setDropable(true);
        Item::PropertyEntry tough;
        tough.chanceAppear = 100;
        tough.propertyName = static_cast<uint16_t>(ItemProperty::BonusFeat);
        tough.subtype = static_cast<uint16_t>(FeatType::Toughness);
        const uint8_t flags = Item::kCraftFlagMasterwork | Item::kCraftFlagRequiresAttunement |
                              (attuned ? Item::kCraftFlagAttuned : 0);
        it->setCraftMetadata(cid, "Keyed " + cid, "Forged by Vex", flags, 100, {tough});
        return it;
    };

    // 1. giveItemToContainer preserves on same owner, clears on different container.
    auto s1 = makeKeyedSaber("cr_cont_1", "gear3_cont_1");
    giver->addItem(s1);
    const uint32_t selfId = giveItemToContainer(*_game, *giver, s1, *giver);
    auto selfClone = _game->getObjectById<Item>(selfId);
    ASSERT_TRUE(selfClone);
    EXPECT_TRUE(selfClone->isAttuned());
    const uint32_t chestId = giveItemToContainer(*_game, *giver, selfClone, *chest);
    auto chestClone = _game->getObjectById<Item>(chestId);
    ASSERT_TRUE(chestClone);
    EXPECT_TRUE(chestClone->requiresAttunement());
    EXPECT_FALSE(chestClone->isAttuned());
    EXPECT_TRUE(chestClone->isAttenuated());

    // 2. Object::moveDropableItemTo & moveDropableItemsTo preserve on self, clear on other.
    auto dropSelf = makeKeyedSaber("cr_drop_self", "gear3_drop_self");
    auto dropOther = makeKeyedSaber("cr_drop_other", "gear3_drop_other");
    auto dropBulk = makeKeyedSaber("cr_drop_bulk", "gear3_drop_bulk");
    giver->addItem(dropSelf);
    giver->addItem(dropOther);
    giver->addItem(dropBulk);
    ASSERT_TRUE(giver->moveDropableItemTo(dropSelf->id(), *giver));
    EXPECT_TRUE(dropSelf->isAttuned());
    ASSERT_TRUE(giver->moveDropableItemTo(dropOther->id(), *receiver));
    EXPECT_FALSE(dropOther->isAttuned());
    EXPECT_TRUE(dropOther->isAttenuated());
    giver->moveDropableItemsTo(*receiver);
    EXPECT_FALSE(dropSelf->isAttuned());
    EXPECT_FALSE(dropBulk->isAttuned());
    EXPECT_TRUE(dropBulk->isAttenuated());

    // 3. Creature::moveEquippedItemTo & Creature::replaceEquipment.
    auto eqSelf = makeKeyedSaber("cr_eq_self", "gear3_eq_self");
    ASSERT_TRUE(giver->equip(InventorySlots::rightWeapon, eqSelf));
    ASSERT_TRUE(giver->moveEquippedItemTo(eqSelf, *giver));
    EXPECT_TRUE(eqSelf->isAttuned());

    auto replIn = makeKeyedSaber("cr_repl_in", "gear3_repl_in");
    giver->addItem(replIn);
    ASSERT_EQ(EquipmentOperationOutcome::Applied,
              applyEquipmentOperation(*_game, *giver, *giver, replIn, InventorySlots::rightWeapon));
    EXPECT_TRUE(replIn->isAttuned());
    EXPECT_TRUE(giver->hasEffectiveFeat(FeatType::Toughness));

    // Self-replace leaves displaced previous item attuned in giver's pack.
    auto replSwap = makeKeyedSaber("cr_repl_swap", "gear3_repl_swap", false);
    ASSERT_TRUE(giver->replaceEquipment(InventorySlots::rightWeapon, replSwap, *giver));
    EXPECT_TRUE(replIn->isAttuned());

    // Cross-creature replace clears attunement on displaced item moving to receiver.
    replSwap->setCraftAttuned(true);
    auto replNext = makeKeyedSaber("cr_repl_next", "gear3_repl_next", false);
    ASSERT_TRUE(giver->replaceEquipment(InventorySlots::rightWeapon, replNext, *receiver));
    EXPECT_FALSE(replSwap->isAttuned());
    EXPECT_TRUE(replSwap->isAttenuated());

    // moveEquippedItemTo another creature clears attunement.
    replNext->setCraftAttuned(true);
    ASSERT_TRUE(giver->moveEquippedItemTo(replNext, *receiver));
    EXPECT_FALSE(replNext->isAttuned());
    EXPECT_TRUE(replNext->isAttenuated());

    // 4. applyEquipmentOperation & EquipItemAction across owners clear attunement before effect grant.
    auto crossOpItem = makeKeyedSaber("cr_op_cross", "gear3_op_cross");
    chest->addItem(crossOpItem);
    // Clear giver's equipped hand first.
    if (auto cur = giver->getEquippedItem(InventorySlots::rightWeapon)) {
        giver->moveEquippedItemTo(cur, *chest);
    }
    ASSERT_EQ(EquipmentOperationOutcome::Applied,
              applyEquipmentOperation(*_game, *giver, *chest, crossOpItem, InventorySlots::rightWeapon));
    EXPECT_FALSE(crossOpItem->isAttuned());
    EXPECT_TRUE(crossOpItem->isAttenuated());
    EXPECT_FALSE(giver->hasEffectiveFeat(FeatType::Toughness));
    ASSERT_TRUE(giver->moveEquippedItemTo(crossOpItem, *chest));

    // EquipItemAction cross-owner vs self-owner.
    auto actionCross = makeKeyedSaber("cr_act_cross", "gear3_act_cross");
    chest->addItem(actionCross);
    auto actCross = std::make_shared<EquipItemAction>(*_game, _engine.services(), actionCross, InventorySlots::rightWeapon, true);
    actCross->execute(actCross, *receiver, 0.0f);
    EXPECT_EQ(actionCross, receiver->getEquippedItem(InventorySlots::rightWeapon));
    EXPECT_FALSE(actionCross->isAttuned());
    EXPECT_FALSE(receiver->hasEffectiveFeat(FeatType::Toughness));

    auto actionSelf = makeKeyedSaber("cr_act_self", "gear3_act_self");
    giver->addItem(actionSelf);
    auto actSelf = std::make_shared<EquipItemAction>(*_game, _engine.services(), actionSelf, InventorySlots::rightWeapon, true);
    actSelf->execute(actSelf, *giver, 0.0f);
    EXPECT_EQ(actionSelf, giver->getEquippedItem(InventorySlots::rightWeapon));
    EXPECT_TRUE(actionSelf->isAttuned());
    EXPECT_TRUE(giver->hasEffectiveFeat(FeatType::Toughness));

    // 5. StoreSession::buy & StoreSession::sell clear kCraftFlagAttuned on both directions.
    _game->party().addMember(kNpcPlayer, giver);
    _game->party().setPlayer(giver);
    _game->party().giveGold(1000);
    auto store = _game->newStore();
    store->setTag("gear3_session_store");
    store->setPosition(giver->position());
    store->setBuySellFlag(Store::kSellsToPlayer | Store::kBuysFromPlayer);
    store->setMarkUp(100);
    store->setMarkDown(50);
    _area->add(store);

    auto storeStock = makeKeyedSaber("cr_store_buy", "gear3_store_buy");
    store->addItem(storeStock);
    _game->storeSession().open(store, giver, 0, 0);
    ASSERT_EQ(StoreSession::Result::Ok, _game->storeSession().buy(storeStock, giver.get()));
    auto bought = giver->getItemByTag("gear3_store_buy");
    ASSERT_TRUE(bought);
    EXPECT_TRUE(bought->requiresAttunement());
    EXPECT_FALSE(bought->isAttuned());
    EXPECT_TRUE(bought->isAttenuated());

    auto mineSell = makeKeyedSaber("cr_store_sell", "gear3_store_sell");
    giver->addItem(mineSell);
    ASSERT_EQ(StoreSession::Result::Ok, _game->storeSession().sell(mineSell, giver.get()));
    auto sold = store->getItemByTag("gear3_store_sell");
    ASSERT_TRUE(sold);
    EXPECT_TRUE(sold->requiresAttunement());
    EXPECT_FALSE(sold->isAttuned());
    EXPECT_TRUE(sold->isAttenuated());
}

TEST_F(CraftForgeTest, gear1_item_properties_attenuation_clone_description_attributes_and_companionbrain) {
    // 1. Register standalone own spells + forearm-band baseitem (row 9 -> 0x00180 leftArm|rightArm).
    std::vector<std::string> spellCols {
        "label", "name", "spelldesc", "iconresref", "usertype", "category",
        "forcepoints", "pips", "prerequisites", "hostilesetting", "range", "conjtime", "casttime",
        "goodevil", "itemtargeting"};
    std::vector<TwoDA::Row> spellRows;
    for (int i = 0; i < 60; ++i) {
        spellRows.push_back(TwoDA::newRow(std::to_string(i), std::vector<std::string>(spellCols.size(), "0")));
    }
    appendOwnSpellRows(spellCols, spellRows);
    auto spells2da = std::make_shared<TwoDA>(spellCols, std::move(spellRows));
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("spells"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(spells2da));

    EXPECT_CALL(_engine.resourceModule().twoDas(), get("baseitems"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(makeCraftTable(
            {"equipableslots", "itemclass", "stacking", "weapontype", "rangedweapon", "modeltype",
             "baseac", "dexbonus", "ac_enchant", "numdice", "dietoroll", "damageflags", "critthreat", "crithitmult", "reqfeat0"},
            {{"0x00010", "w_vbro", "1", "1", "0", "0", "", "", "-1", "1", "10", "8", "2", "2", ""},
             {"0x00002", "a_class6", "1", "", "", "1", "6", "2", "2", "", "", "", "", "", ""},
             {"0x00200", "i_implant", "1", "", "", "0", "", "", "0", "", "", "", "", "", "15"},
             {"0x00002", "a_robes", "1", "", "", "0", "1", "8", "2", "", "", "", "", "", ""},
             {"0x00200", "i_imp_noac", "1", "", "", "0", "", "", "", "", "", "", "", "", "15"},
             {"0", "", "1", "", "", "0", "", "", "-1", "", "", "", "", "", ""},
             {"0", "", "1", "", "", "0", "", "", "-1", "", "", "", "", "", ""},
             {"0", "", "1", "", "", "0", "", "", "-1", "", "", "", "", "", ""},
             {"0x00030", "w_lghtsbr", "1", "1", "0", "0", "", "", "-1", "2", "8", "128", "2", "2", ""},
             {"0x00180", "a_band", "1", "", "", "0", "", "", "-1", "", "", "", "", "", ""}})));

    std::map<int, std::shared_ptr<Spell>> spellObjs;
    for (int sid = tactical_abilities::kFirstGadgetSpell; sid <= tactical_abilities::kLastPhase1GadgetSpell; ++sid) {
        ASSERT_LT(sid, spells2da->getRowCount());
        const uint32_t cat = static_cast<uint32_t>(std::strtoul(spells2da->getString(sid, "category").c_str(), nullptr, 0));
        const bool hostile = spells2da->getInt(sid, "hostilesetting", 0) != 0;
        const std::string label = spells2da->getString(sid, "label");
        const uint32_t itemTgt = static_cast<uint32_t>(spells2da->getInt(sid, "itemtargeting", 0));

        // Companion brain classifier must completely ignore every Phase 1 gadget row without touching companionbrain.cpp.
        EXPECT_FALSE(companion::classifySpell(cat, hostile, true).has_value()) << "row=" << sid << " label=" << label;
        EXPECT_FALSE(companion::describeSpell(cat, hostile, true, label, itemTgt, 1).role.has_value())
            << "row=" << sid << " label=" << label;

        auto sp = std::make_shared<Spell>();
        sp->type = static_cast<SpellType>(sid);
        sp->name = tactical_abilities::abilityName(sid);
        sp->label = label;
        sp->userType = spells2da->getInt(sid, "usertype", 6);
        sp->category = cat;
        sp->hostile = hostile;
        sp->itemTargeting = itemTgt;
        sp->range = 20.0f;
        spellObjs[sid] = sp;
        ON_CALL(_engine.gameModule().spells(), get(static_cast<SpellType>(sid))).WillByDefault(Return(sp));
    }

    auto makeGadget = [&](const std::string &cid, const std::string &name, int rowId, int powerLvl, uint8_t flags = Item::kCraftFlagMasterwork, uint8_t dur = 100) {
        auto item = makeBaseItem(9, cid);
        Item::PropertyEntry act;
        act.chanceAppear = 100;
        act.propertyName = static_cast<uint16_t>(ItemProperty::ActivateItem);
        act.subtype = static_cast<uint16_t>(rowId);
        act.costTable = 3;
        act.costValue = 13; // Unlimited_Use -> _activateSpellCost == 0
        act.paramTable = 0;
        act.paramValue = static_cast<uint8_t>(powerLvl);
        item->setCraftMetadata(cid, name, "Forged by Vex", flags, dur, {act});
        return item;
    };

    // 2. RebuildActiveProperties clamping, Unlimited_Use cost=0, description text, clone(), attenuation & meta round-trip.
    auto kolto = makeGadget("g1_kolto", "Kolto Injector", tactical_abilities::kGadgetKoltoDispenser, 5);
    ASSERT_TRUE(kolto->activateSpell().has_value());
    EXPECT_EQ(static_cast<SpellType>(tactical_abilities::kGadgetKoltoDispenser), *kolto->activateSpell());
    EXPECT_EQ(0, kolto->activateSpellCost());
    EXPECT_EQ(5, kolto->activateGadgetPowerLevel());

    const std::string desc = joinItemDescriptionLines(buildItemDescriptionLines(*kolto, _engine.services()));
    EXPECT_NE(std::string::npos, desc.find("Kolto Dispenser (Lv 5, 6 Tech Pts)")) << desc;

    // Clamping lower bound (< base level 2) & upper bound (> 9).
    auto lowWire = makeGadget("g1_wire_low", "Wire Low", tactical_abilities::kGadgetWireTow, 1);
    EXPECT_EQ(2, lowWire->activateGadgetPowerLevel());
    auto highOverload = makeGadget("g1_ov_high", "Overload Max", tactical_abilities::kGadgetOverload, 15);
    EXPECT_EQ(9, highOverload->activateGadgetPowerLevel());

    auto cloned = _game->newItem();
    cloned->clone(*kolto);
    EXPECT_EQ(kolto->activateSpell(), cloned->activateSpell());
    EXPECT_EQ(0, cloned->activateSpellCost());
    EXPECT_EQ(5, cloned->activateGadgetPowerLevel());

    const auto meta = itemCraftMetaFromItem(*kolto);
    auto reconstructed = makeBaseItem(9, "g1_reconstructed");
    applyItemCraftMeta(*reconstructed, meta);
    EXPECT_EQ(kolto->activateSpell(), reconstructed->activateSpell());
    EXPECT_EQ(5, reconstructed->activateGadgetPowerLevel());

    // Attenuation (< 20 durability OR unkeyed RequiresAttunement) disables activation, repair/attune restores it.
    auto keyedJump = makeGadget(
        "g1_jump_key",
        "Keyed Jump Jet",
        tactical_abilities::kGadgetJumpJet,
        4,
        Item::kCraftFlagMasterwork | Item::kCraftFlagRequiresAttunement,
        100);
    EXPECT_FALSE(keyedJump->activateSpell().has_value());
    EXPECT_EQ(0, keyedJump->activateGadgetPowerLevel());
    keyedJump->setCraftAttuned(true);
    EXPECT_TRUE(keyedJump->activateSpell().has_value());
    EXPECT_EQ(4, keyedJump->activateGadgetPowerLevel());
    keyedJump->setCraftDurability(12);
    EXPECT_FALSE(keyedJump->activateSpell().has_value());
    keyedJump->setCraftDurability(100);
    EXPECT_TRUE(keyedJump->activateSpell().has_value());
    EXPECT_EQ(4, keyedJump->activateGadgetPowerLevel());

    // 3. ItemAttributes classification: Kolto -> Healing (slot 1), Jump Jet -> Defensive (slot 2), Hostiles -> Attacking (target menu)
    // across both bag items AND equipped leftArm/rightArm wrist gadgets.
    auto wearer = addCreature();
    auto jump = makeGadget("g1_jump", "Jump Jet Wrist", tactical_abilities::kGadgetJumpJet, 3);
    auto overload = makeGadget("g1_ov", "Overload Wrist", tactical_abilities::kGadgetOverload, 2);

    wearer->addItem(kolto);
    EXPECT_EQ(1u, wearer->itemAttributes().healingSpells().size());
    EXPECT_TRUE(wearer->itemAttributes().defensiveSpells().empty());

    ASSERT_TRUE(wearer->equip(InventorySlots::leftArm, jump));
    ASSERT_TRUE(wearer->equip(InventorySlots::rightArm, overload));
    EXPECT_EQ(1u, wearer->itemAttributes().healingSpells().size());
    EXPECT_EQ(1u, wearer->itemAttributes().defensiveSpells().size());
    EXPECT_EQ(1u, wearer->itemAttributes().attackingSpells().size());
    EXPECT_TRUE(wearer->hasAnyGadgetItem());

    auto removedJump = wearer->takeEquippedItem(jump);
    ASSERT_TRUE(removedJump);
    EXPECT_TRUE(wearer->itemAttributes().defensiveSpells().empty());
    wearer->refreshEquippedItems();
    EXPECT_EQ(1u, wearer->itemAttributes().attackingSpells().size());
}

namespace {

constexpr int kC8Blaster = 5;
constexpr int kC8Claw = 6;
constexpr int kC8Saber = 8;

struct Craft8LoopbackClient {
    std::unique_ptr<net::ITransport> transport;
    net::ConnectionId connection {0};
    std::vector<std::vector<uint8_t>> inbox;

    void poll() {
        std::vector<net::TransportEvent> events;
        transport->poll(events);
        for (auto &event : events) {
            if (event.type == net::TransportEventType::Connected) {
                connection = event.connection;
            } else if (event.type == net::TransportEventType::Message) {
                if (!event.data.empty() && event.data[0] == static_cast<uint8_t>(net::MessageType::Snapshot)) {
                    net::Snapshot snapshot;
                    if (net::decode(event.data, snapshot)) {
                        net::SnapshotAck ack {snapshot.generation, snapshot.tick};
                        transport->send(connection, net::encode(ack), net::SendMode::Unreliable);
                    }
                }
                inbox.push_back(std::move(event.data));
            }
        }
    }

    template <class T>
    void send(const T &msg) {
        transport->send(connection, net::encode(msg), net::SendMode::Reliable);
    }
};

class Craft8Phase2Test : public Test {
protected:
    void SetUp() override {
        _engine.init();
        installTables();
        _game = std::make_unique<Game>(
            GameID::KotOR, std::filesystem::path {}, _engine.options(), _engine.services(), _console);
        _game->initLocalServices();
        ON_CALL(_engine.sceneModule().graphs(), get(_)).WillByDefault(ReturnRef(_sceneGraph));
        ON_CALL(_sceneGraph, testElevation(_, _))
            .WillByDefault(Invoke([](const glm::vec3 &pos, scene::Collision &col) {
                col.intersection = glm::vec3(pos.x, pos.y, 0.0f);
                col.user = nullptr;
                return true;
            }));
        EXPECT_CALL(_engine.resourceModule().scripts(), get(_))
            .Times(AnyNumber())
            .WillRepeatedly(Return(std::shared_ptr<script::ScriptProgram>()));

        _classes = std::make_unique<Classes>(_strings, _engine.resourceModule().twoDas());
        ON_CALL(_engine.gameModule().classes(), get(_)).WillByDefault(Invoke([this](ClassType t) {
            return _classes->get(t);
        }));
        ON_CALL(_engine.gameModule().reputes(), getIsEnemy(An<const Creature &>(), An<const Creature &>()))
            .WillByDefault(Invoke([](const Creature &a, const Creature &b) {
                auto isHostile = [](Faction f) {
                    return f == Faction::Hostile1 || f == Faction::Hostile2;
                };
                return isHostile(a.faction()) != isHostile(b.faction());
            }));

        _area = _game->newArea();
        TestGameModule::setActiveModuleArea(*_game, _area);
        TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGame));

        _player = makeCreature("c8_player", {0.0f, 0.0f, 0.0f}, Faction::Player, 100);
        _game->party().addMember(-1, _player);
        _game->party().setPlayer(_player);

        auto [host, client] = net::createLoopbackPair();
        _client.transport = std::move(client);
        CoopConfig config;
        config.role = CoopRole::Host;
        config.mode = "free";
        config.maxClients = 3;
        config.build = "build-c8";
        config.k1 = {true, 1, 2, 3};
        _session = std::make_shared<CoopSession>(*_game, config, std::move(host));
        _game->setCoopSession(_session);
        exchange();

        joinAlice();
        tick();
    }

    void TearDown() override {
        _engine.gameModule().reputes().pvpDelegate = nullptr;
        _game->setCoopSession(nullptr);
        _session.reset();
        Mock::VerifyAndClearExpectations(&_engine.resourceModule().twoDas());
        _engine.resourceModule().twoDas().allowAnyLookup();
    }

    void installTables() {
        auto add2da = [this](const std::string &name,
                             const std::vector<std::string> &cols,
                             const std::vector<std::vector<std::string>> &rows) {
            _tables[name] = makeCraftTable(cols, rows);
        };
        add2da(
            "baseitems",
            {"equipableslots", "itemclass", "stacking", "weapontype", "rangedweapon", "modeltype",
             "baseac", "dexbonus", "ac_enchant", "numdice", "dietoroll", "damageflags", "critthreat",
             "crithitmult", "reqfeat0", "maxattackrange", "prefattackdist", "weaponwield", "weaponsize"},
            {{"0x00010", "w_vbro", "1", "1", "0", "0", "", "", "-1", "1", "10", "8", "2", "2", "", "1.5", "1.5", "1", "1"},
             {"0x00002", "a_class6", "1", "", "", "1", "6", "2", "2", "", "", "", "", "", "", "", "", "", ""},
             {"0x00002", "a_robes", "1", "", "", "0", "1", "8", "2", "", "", "", "", "", "", "", "", "", ""},
             {"0", "", "1", "", "", "0", "", "", "-1", "", "", "", "", "", "", "", "", "", ""},
             {"0", "", "1", "", "", "0", "", "", "-1", "", "", "", "", "", "", "", "", "", ""},
             {"0x00010", "w_blstrpstl", "1", "4", "1", "0", "", "", "-1", "1", "6", "128", "1", "2", "", "15.0", "10.0", "5", "1"},
             {"0x1C000", "w_claw", "1", "1", "0", "0", "", "", "-1", "1", "6", "4", "2", "2", "", "1.5", "1.5", "1", "1"},
             {"0", "", "1", "", "", "0", "", "", "-1", "", "", "", "", "", "", "", "", "", ""},
             {"0x00030", "w_lghtsbr", "1", "1", "0", "0", "", "", "-1", "2", "8", "128", "2", "2", "", "1.5", "1.5", "2", "2"}});

        std::vector<std::vector<std::string>> clsRows;
        for (int i = 0; i <= static_cast<int>(ClassType::Commando); ++i) {
            clsRows.push_back({"1", "2", "10", "2", "14", "12", "12", "10", "10", "10",
                               "sol", "cls_st_soldier", "cls_atk_1", "sol", "sol", "", "0", "0", "SOL"});
        }
        add2da(
            "classes",
            {"name", "description", "hitdie", "skillpointbase", "str", "dex", "con", "int", "wis", "cha",
             "skillstable", "savingthrowtable", "attackbonustable", "featstable", "featgain", "spellgaintable",
             "forcedie", "spellcaster", "armorclasscolumn"},
            clsRows);
        std::vector<std::vector<std::string>> atkRows, stRows, acRows, fgRows;
        for (int lv = 1; lv <= 20; ++lv) {
            atkRows.push_back({std::to_string(lv)});
            stRows.push_back({std::to_string(lv), "2", "2", "2"});
            acRows.push_back({std::to_string(lv <= 1 ? 0 : 2), "0", "0"});
            fgRows.push_back({std::to_string(lv), "1", "1", "1"});
        }
        add2da("cls_atk_1", {"bab"}, atkRows);
        add2da("cls_st_soldier", {"level", "fortsave", "refsave", "willsave"}, stRows);
        add2da("acbonus", {"sol", "scd", "sct"}, acRows);
        add2da("featgain", {"level", "sol_reg", "sct_reg", "scd_reg"}, fgRows);
        add2da("skills", {"sol_class", "sct_class", "scd_class", "sol_reco", "sct_reco", "scd_reco"},
               std::vector<std::vector<std::string>>(8, {"1", "1", "1", "1", "-1", "-1"}));
        {
            std::vector<std::string> featCols {
                "label", "name", "description", "icon", "constant", "allclassescanuse",
                "sol_list", "scd_list", "sct_list", "sol_granted", "scd_granted", "sct_granted",
                "prereqfeat1", "prereqfeat2", "mincharlevel", "toolscategories", "pips", "usetype", "spellid"};
            std::vector<TwoDA::Row> featRows;
            for (int i = 0; i < 130; ++i) {
                featRows.push_back(TwoDA::newRow(
                    std::to_string(i),
                    {"FEAT_" + std::to_string(i), "0", "0", "", "", "1", "1", "1", "-1", "-1", "-1", "-1", "****", "****", "1", "1", "1", "-1", "****"}));
            }
            resource::appendOwnFeatRows(featCols, featRows);
            _tables["feat"] = std::make_shared<TwoDA>(featCols, std::move(featRows));
        }
        {
            std::vector<std::string> spellCols {
                "label", "name", "spelldesc", "iconresref", "usertype", "category",
                "forcepoints", "pips", "prerequisites", "hostilesetting", "range", "conjtime", "casttime",
                "goodevil"};
            std::vector<TwoDA::Row> spellRows;
            for (int i = 0; i < 60; ++i) {
                spellRows.push_back(TwoDA::newRow(std::to_string(i), std::vector<std::string>(spellCols.size(), "0")));
            }
            resource::appendOwnSpellRows(spellCols, spellRows);
            _tables["spells"] = std::make_shared<TwoDA>(spellCols, std::move(spellRows));
        }

        std::vector<std::vector<std::string>> costTables(26, {"", "", "0"});
        costTables[1] = {"iprp_bonuscost", "Bonus", "0"};
        costTables[4] = {"iprp_meleecost", "Melee", "0"};
        costTables[10] = {"iprp_srcost", "SR", "0"};
        costTables[12] = {"iprp_neg5cost", "Neg5", "0"};
        costTables[25] = {"iprp_onhitdc", "OnHitDC", "0"};
        add2da("iprp_costtable", {"name", "label", "clientload"}, costTables);

        add2da(
            "iprp_damagetype",
            {"label"},
            {{"Bludgeoning"}, {"Piercing"}, {"Slashing"}, {"Universal"},
             {"Acid"}, {"Cold"}, {"Light Side"}, {"Electrical"},
             {"Fire"}, {"Dark Side"}, {"Sonic"}, {"Ion"}, {"Energy"}});

        add2da(
            "iprp_onhitdc",
            {"name", "label", "value"},
            {{"0", "10", "10"}, {"1", "14", "14"}, {"2", "18", "18"}});
        add2da(
            "iprp_onhitdur",
            {"name", "label", "effectchance", "durationrounds"},
            {{"0", "25%", "25", "2"}, {"1", "50%", "50", "2"}});
        add2da(
            "iprp_onhit",
            {"name", "label", "cost", "param1resref"},
            {{"885", "Sleep", "2", "1"}, {"886", "Stun", "1", "1"}, {"887", "Paralyze", "2", "1"},
             {"888", "Confusion", "1", "1"}, {"891", "Fear", "1", "1"}, {"893", "Slow", "1", "1"}});
        add2da(
            "iprp_bonuscost",
            {"name", "label", "cost", "value"},
            {{"0", "0", "0", "0"}, {"1", "+1", "1", "1"}, {"2", "+2", "2", "2"}, {"3", "+3", "3", "3"}});
        add2da(
            "iprp_meleecost",
            {"name", "label", "value"},
            {{"0", "0", "0"}, {"1", "+1", "1"}, {"2", "+2", "2"}});

        ON_CALL(_engine.resourceModule().twoDas(), get(_))
            .WillByDefault(Invoke([this](const std::string &res) -> std::shared_ptr<TwoDA> {
                auto it = _tables.find(res);
                return it != _tables.end() ? it->second : nullptr;
            }));

        auto saberUti = Gff::Builder()
                            .field(Gff::Field::newCExoString("Tag", "mock_c8_saber"))
                            .field(Gff::Field::newResRef("TemplateResRef", "mock_c8_saber"))
                            .field(Gff::Field::newInt("BaseItem", kC8Saber))
                            .field(Gff::Field::newWord("StackSize", 1))
                            .build();
        ON_CALL(_engine.resourceModule().gffs(), get("mock_c8_saber", ResType::Uti))
            .WillByDefault(Return(saberUti));

        auto armorUti = Gff::Builder()
                            .field(Gff::Field::newCExoString("Tag", "mock_c8_armor"))
                            .field(Gff::Field::newResRef("TemplateResRef", "mock_c8_armor"))
                            .field(Gff::Field::newInt("BaseItem", kArmour))
                            .field(Gff::Field::newWord("StackSize", 1))
                            .build();
        ON_CALL(_engine.resourceModule().gffs(), get("mock_c8_armor", ResType::Uti))
            .WillByDefault(Return(armorUti));
    }

    void exchange() {
        _session->pollNetwork();
        _client.poll();
    }

    void tick() {
        _session->pollNetwork();
        TestGameModule::advanceTick(*_game);
        _session->beforeTick();
        _session->afterTick();
        _client.poll();
    }

    void joinAlice() {
        net::Hello hello;
        hello.build = "build-c8";
        hello.mode = "free";
        hello.playerName = "Alice";
        hello.k1 = {true, 1, 2, 3};
        _client.send(hello);
        exchange();
        _client.send(net::SlotRequest {});
        net::GuestCharacter guest;
        guest.name = "Alice";
        guest.appearance = 91;
        guest.gender = 1;
        guest.classes.push_back({0, 4});
        for (auto &value : guest.abilities) {
            value = 10;
        }
        guest.xp = 6000;
        guest.credits = 100;
        guest.baseHp = 40;
        guest.baseFp = 20;
        _client.send(guest);
        exchange();
    }

    uint32_t aliceId() const {
        auto status = _session->statusJson();
        const auto &clients = status.at("clients").as_array();
        if (clients.empty() || !clients[0].as_object().contains("guest")) {
            return 0;
        }
        return static_cast<uint32_t>(
            clients[0].as_object().at("guest").as_object().at("id").to_number<int64_t>());
    }

    std::shared_ptr<Creature> makeCreature(
        const std::string &tag,
        glm::vec3 pos,
        Faction faction,
        int hp = 120) {
        auto c = _game->newCreature();
        c->setTag(tag);
        c->setName(tag);
        c->setPosition(pos);
        c->setFaction(faction);
        c->attributes().addClassLevels(_classes->get(ClassType::Soldier).get(), 4);
        c->attributes().setAbilityScore(Ability::Strength, 10);
        c->attributes().setAbilityScore(Ability::Dexterity, 10);
        c->attributes().setAbilityScore(Ability::Constitution, 10);
        c->attributes().setAbilityScore(Ability::Wisdom, 10);
        c->setMaxHitPoints(hp);
        c->setCurrentHitPoints(hp);
        _area->add(c);
        return c;
    }

    std::shared_ptr<Item> makeCraftItem(
        int baseIdx,
        const std::string &craftId,
        const std::string &name,
        uint8_t flags,
        uint8_t durability,
        std::vector<Item::PropertyEntry> customProps) {
        auto gff = Gff::Builder()
                       .field(Gff::Field::newCExoString("Tag", craftId))
                       .field(Gff::Field::newInt("BaseItem", baseIdx))
                       .field(Gff::Field::newWord("StackSize", 1))
                       .build();
        auto item = _game->newItem();
        item->deserialize(*gff, SerializedIdentityContext::templateResource());
        item->setCraftMetadata(craftId, name, "Forged by Vex - Q880", flags, durability, std::move(customProps));
        return item;
    }

    static Item::PropertyEntry makeDirectOnHitProp(OnHitKind kind, int dc = 16, uint8_t chance = 100) {
        Item::PropertyEntry prop;
        prop.chanceAppear = 100;
        prop.propertyName = static_cast<uint16_t>(ItemProperty::OnHitProperties);
        prop.subtype = static_cast<uint16_t>(kind);
        prop.costTable = Item::kDirectOnHitDCCostTable;
        prop.costValue = static_cast<uint16_t>(dc);
        prop.paramTable = Item::kDirectOnHitChanceParamTable;
        prop.paramValue = chance;
        return prop;
    }

    static Item::PropertyEntry makeReactiveArmorProp(uint16_t bonus) {
        Item::PropertyEntry prop;
        prop.chanceAppear = 100;
        prop.propertyName = static_cast<uint16_t>(ItemProperty::ReactiveArmor);
        prop.subtype = 0;
        prop.costTable = 0;
        prop.costValue = bonus;
        return prop;
    }

    TestEngine _engine;
    StubConsole _console;
    NiceMock<scene::MockSceneGraph> _sceneGraph;
    NiceMock<MockStrings> _strings;
    std::map<std::string, std::shared_ptr<TwoDA>> _tables;
    std::unique_ptr<Classes> _classes;
    std::unique_ptr<Game> _game;
    std::shared_ptr<Area> _area;
    std::shared_ptr<Creature> _player;
    Craft8LoopbackClient _client;
    std::shared_ptr<CoopSession> _session;
};

} // namespace

TEST_F(Craft8Phase2Test, craft8_resolve_on_hit_roll_direct_dc_and_chance_tables) {
    auto &twoDas = _engine.resourceModule().twoDas();
    for (OnHitKind kind : {OnHitKind::AttackDisadvantage, OnHitKind::Burn, OnHitKind::HealBlock, OnHitKind::Shocked}) {
        auto rule = onHitRule(static_cast<int>(kind));
        ASSERT_TRUE(rule.has_value());
        EXPECT_FALSE(rule->timed);
        EXPECT_EQ(50, rule->chance);
        auto roll = resolveOnHitRoll(
            twoDas,
            static_cast<int>(kind),
            35,
            17,
            *rule,
            Item::kDirectOnHitDCCostTable,
            Item::kDirectOnHitChanceParamTable);
        EXPECT_EQ(35, roll.chance);
        EXPECT_EQ(17, roll.saveDC);

        auto clamped = resolveOnHitRoll(
            twoDas,
            static_cast<int>(kind),
            200,
            5,
            *rule,
            Item::kDirectOnHitDCCostTable,
            Item::kDirectOnHitChanceParamTable);
        EXPECT_EQ(100, clamped.chance);
        EXPECT_EQ(10, clamped.saveDC);
    }
    EXPECT_FALSE(onHitRule(199).has_value());
}

TEST_F(Craft8Phase2Test, craft8_biting_attack_disadvantage_refresh_and_save) {
    auto attacker = makeCreature("biting_attacker", {0.0f, 0.0f, 0.0f}, Faction::Player, 100);
    auto target = makeCreature("biting_target", {1.0f, 0.0f, 0.0f}, Faction::Hostile1, 100);
    auto saber = makeCraftItem(
        kC8Saber,
        "cr_biting_1",
        "Adept Biting Lightsaber",
        Item::kCraftFlagMasterwork,
        100,
        {makeDirectOnHitProp(OnHitKind::AttackDisadvantage, 16, 100)});

    // Saved Fort roll (natural 20) resists Biting.
    target->setForcedNextD20(20);
    applyOnHitProperties(*_game, _engine.services(), *attacker, *saber, *target);
    EXPECT_FALSE(target->hasNextAttackDisadvantage());

    // Failed Fort roll (natural 1) inflicts next-attack disadvantage for 6 s.
    target->setForcedNextD20(1);
    applyOnHitProperties(*_game, _engine.services(), *attacker, *saber, *target);
    EXPECT_TRUE(target->hasNextAttackDisadvantage());
    EXPECT_NEAR(6.0f, target->nextAttackDisadvantageSeconds(), 0.05f);
    EXPECT_EQ(sw5e::Edge::Disadvantage, target->edgeFor(sw5e::RollKind::Attack, attacker.get()));

    // Advance 2 s, re-apply: refreshes timer back up to 6 s without stacking.
    target->update(2.0f);
    EXPECT_NEAR(4.0f, target->nextAttackDisadvantageSeconds(), 0.05f);
    target->setForcedNextD20(1);
    applyOnHitProperties(*_game, _engine.services(), *attacker, *saber, *target);
    EXPECT_NEAR(6.0f, target->nextAttackDisadvantageSeconds(), 0.05f);

    EXPECT_TRUE(target->consumeNextAttackDisadvantage());
    EXPECT_FALSE(target->hasNextAttackDisadvantage());
}

TEST_F(Craft8Phase2Test, craft8_bright_burn_str_vs_finesse_dex_delayed_fire_nonstacking_and_death_cleanup) {
    auto strAttacker = makeCreature("bright_str", {0.0f, 0.0f, 0.0f}, Faction::Player, 100);
    strAttacker->attributes().setAbilityScore(Ability::Strength, 18); // +4
    strAttacker->attributes().setAbilityScore(Ability::Dexterity, 10);

    auto target = makeCreature("bright_target", {1.0f, 0.0f, 0.0f}, Faction::Hostile1, 80);
    auto saber = makeCraftItem(
        kC8Saber,
        "cr_bright_1",
        "Adept Bright Lightsaber",
        Item::kCraftFlagMasterwork,
        100,
        {makeDirectOnHitProp(OnHitKind::Burn, 16, 100)});

    target->setForcedNextD20(1);
    applyOnHitProperties(*_game, _engine.services(), *strAttacker, *saber, *target);
    EXPECT_TRUE(target->hasBrightBurn());
    EXPECT_EQ(4, target->brightBurnDamage());
    EXPECT_NEAR(3.0f, target->brightBurnSecondsLeft(), 0.05f);

    // Mid-round: no fire damage yet; second hit refreshes duration without doubling damage.
    target->update(1.5f);
    EXPECT_EQ(80, target->currentHitPoints());
    target->setForcedNextD20(1);
    applyOnHitProperties(*_game, _engine.services(), *strAttacker, *saber, *target);
    EXPECT_EQ(4, target->brightBurnDamage());
    EXPECT_NEAR(3.0f, target->brightBurnSecondsLeft(), 0.05f);

    // After 3 s delay elapses, 4 Fire damage fires once and burn clears.
    target->update(1.6f);
    EXPECT_EQ(80, target->currentHitPoints());
    target->update(1.6f);
    EXPECT_FALSE(target->hasBrightBurn());
    EXPECT_EQ(76, target->currentHitPoints());

    // Finesse Dex lightsaber wielder (Str 10, Dex 18 -> +4) uses Dex; blaster does not use melee finesse.
    auto finAttacker = makeCreature("bright_fin", {0.0f, 0.0f, 0.0f}, Faction::Player, 100);
    finAttacker->attributes().setAbilityScore(Ability::Strength, 10);
    finAttacker->attributes().setAbilityScore(Ability::Dexterity, 18); // +4
    auto blaster = makeCraftItem(kC8Blaster, "c8_blstr", "Blaster", 0, 100, {});
    EXPECT_TRUE(finAttacker->usesFinesseForWeapon(saber.get()));
    EXPECT_FALSE(finAttacker->usesFinesseForWeapon(blaster.get()));

    target->setForcedNextD20(1);
    applyOnHitProperties(*_game, _engine.services(), *finAttacker, *saber, *target);
    EXPECT_TRUE(target->hasBrightBurn());
    EXPECT_EQ(4, target->brightBurnDamage());
    target->update(3.2f);
    EXPECT_EQ(72, target->currentHitPoints());

    // Low Str & Dex (-1) clamps delayed Burn damage to minimum 1.
    auto weakAttacker = makeCreature("bright_weak", {0.0f, 0.0f, 0.0f}, Faction::Player, 100);
    weakAttacker->attributes().setAbilityScore(Ability::Strength, 8);
    weakAttacker->attributes().setAbilityScore(Ability::Dexterity, 8);
    target->setForcedNextD20(1);
    applyOnHitProperties(*_game, _engine.services(), *weakAttacker, *saber, *target);
    EXPECT_EQ(1, target->brightBurnDamage());
    target->update(3.2f);
    EXPECT_EQ(71, target->currentHitPoints());

    // Target dying before expiry clears burn cleanly with no lingering damage state.
    target->setForcedNextD20(1);
    applyOnHitProperties(*_game, _engine.services(), *strAttacker, *saber, *target);
    EXPECT_TRUE(target->hasBrightBurn());
    target->damage(500, strAttacker);
    target->update(3.5f);
    EXPECT_TRUE(target->isDead());
    EXPECT_FALSE(target->hasBrightBurn());
    EXPECT_EQ(0, target->brightBurnDamage());
}

TEST_F(Craft8Phase2Test, craft8_corruption_heal_block_blocks_heal_effect_then_unblocks_after_3s) {
    auto attacker = makeCreature("corr_attacker", {0.0f, 0.0f, 0.0f}, Faction::Player, 100);
    auto target = makeCreature("corr_target", {1.0f, 0.0f, 0.0f}, Faction::Hostile1, 100);
    target->damage(40, attacker);
    ASSERT_EQ(60, target->currentHitPoints());

    auto saber = makeCraftItem(
        kC8Saber,
        "cr_corr_1",
        "Journeyman Corruption Lightsaber",
        Item::kCraftFlagMasterwork,
        100,
        {makeDirectOnHitProp(OnHitKind::HealBlock, 15, 100)});

    target->setForcedNextD20(1);
    applyOnHitProperties(*_game, _engine.services(), *attacker, *saber, *target);
    EXPECT_TRUE(target->isHealBlocked());

    // HealEffect and Creature::heal are both blocked while active.
    target->applyEffect(_game->newEffect<HealEffect>(25), DurationType::Instant);
    EXPECT_EQ(60, target->currentHitPoints());
    target->heal(25);
    EXPECT_EQ(60, target->currentHitPoints());

    // Expiry restores healing cleanly.
    target->update(3.2f);
    EXPECT_FALSE(target->isHealBlocked());
    target->applyEffect(_game->newEffect<HealEffect>(25), DurationType::Instant);
    EXPECT_EQ(85, target->currentHitPoints());
}

TEST_F(Craft8Phase2Test, craft8_shocked_rider_blocks_reactions_for_6s) {
    auto attacker = makeCreature("shock_attacker", {0.0f, 0.0f, 0.0f}, Faction::Player, 100);
    auto target = makeCreature("shock_target", {1.0f, 0.0f, 0.0f}, Faction::Hostile1, 100);
    auto saber = makeCraftItem(
        kC8Saber,
        "cr_shock_1",
        "Masterwork Shocking Lightsaber",
        Item::kCraftFlagMasterwork,
        100,
        {makeDirectOnHitProp(OnHitKind::Shocked, 17, 100)});

    ASSERT_TRUE(target->reactionReady());
    target->setForcedNextD20(1);
    applyOnHitProperties(*_game, _engine.services(), *attacker, *saber, *target);
    EXPECT_TRUE(target->isShocked());
    EXPECT_NEAR(6.0f, target->shockedSecondsLeft(), 0.05f);
    EXPECT_FALSE(target->reactionReady());
    EXPECT_FALSE(target->tryConsumeReaction(attacker.get(), false));

    target->update(6.1f);
    EXPECT_FALSE(target->isShocked());
    EXPECT_TRUE(target->reactionReady());
}

TEST_F(Craft8Phase2Test, craft8_attenuation_unknown_rider_inert_vault_roundtrip_and_tooltips) {
    auto attacker = makeCreature("att_attacker", {0.0f, 0.0f, 0.0f}, Faction::Player, 100);
    attacker->attributes().setAbilityScore(Ability::Strength, 16);
    auto target = makeCreature("att_target", {1.0f, 0.0f, 0.0f}, Faction::Hostile1, 100);

    // Durability < 20 and unkeyed GEAR-3 both attenuate riders on standard and natural items, plus ReactiveArmor.
    auto saber = makeCraftItem(
        kC8Saber,
        "cr_att_saber",
        "Master Bright Lightsaber",
        Item::kCraftFlagMasterwork | Item::kCraftFlagRequiresAttunement | Item::kCraftFlagAttuned,
        100,
        {makeDirectOnHitProp(OnHitKind::Burn, 17, 50)});

    const std::string saberDesc = joinItemDescriptionLines(buildItemDescriptionLines(*saber, _engine.services()));
    EXPECT_NE(std::string::npos, saberDesc.find("On Hit: Burn (DC 17, 50%)")) << saberDesc;

    saber->setCraftDurability(15);
    EXPECT_TRUE(saber->properties().empty());
    target->setForcedNextD20(1);
    applyOnHitProperties(*_game, _engine.services(), *attacker, *saber, *target, false);
    applyOnHitProperties(*_game, _engine.services(), *attacker, *saber, *target, true);
    EXPECT_FALSE(target->hasBrightBurn());

    saber->setCraftDurability(100);
    saber->setCraftAttuned(false);
    EXPECT_TRUE(saber->properties().empty());
    target->setForcedNextD20(1);
    applyOnHitProperties(*_game, _engine.services(), *attacker, *saber, *target, false);
    applyOnHitProperties(*_game, _engine.services(), *attacker, *saber, *target, true);
    EXPECT_FALSE(target->hasBrightBurn());
    saber->setCraftAttuned(true);
    EXPECT_EQ(1u, saber->properties().size());

    // Armor ReactiveArmor also respects durability attenuation & GEAR-3 keying, plus tooltip text.
    auto armor = makeCraftItem(
        kArmour,
        "cr_att_armor",
        "Masterwork Reactive Armor",
        Item::kCraftFlagMasterwork | Item::kCraftFlagRequiresAttunement | Item::kCraftFlagAttuned,
        100,
        {makeReactiveArmorProp(2)});
    ASSERT_TRUE(target->equip(InventorySlots::body, armor));
    EXPECT_EQ(2, target->equippedReactiveArmorBonus());
    const std::string armorDesc = joinItemDescriptionLines(buildItemDescriptionLines(*armor, _engine.services()));
    EXPECT_NE(std::string::npos, armorDesc.find("Reactive Armor: +2 Defense vs. attacker (reaction)")) << armorDesc;

    armor->setCraftDurability(15);
    target->refreshEquippedItems();
    EXPECT_EQ(0, target->equippedReactiveArmorBonus());
    armor->setCraftDurability(100);
    armor->setCraftAttuned(false);
    target->refreshEquippedItems();
    EXPECT_EQ(0, target->equippedReactiveArmorBonus());

    // Unknown OnHitKind (199) is inert cleanly and crashes neither combat nor item descriptions.
    auto unknownSaber = makeCraftItem(
        kC8Saber,
        "cr_unknown_oh",
        "Legacy Relic",
        Item::kCraftFlagMasterwork,
        100,
        {makeDirectOnHitProp(static_cast<OnHitKind>(199), 16, 100)});
    target->setForcedNextD20(1);
    applyOnHitProperties(*_game, _engine.services(), *attacker, *unknownSaber, *target);
    const std::string unkDesc = joinItemDescriptionLines(buildItemDescriptionLines(*unknownSaber, _engine.services()));
    EXPECT_FALSE(unkDesc.empty());

    // Remaining tooltip lines + SharedInventory binary net round-trip preserve direct DC/chance/ReactiveArmor.
    auto comboSaber = makeCraftItem(
        kC8Saber,
        "cr_combo_rt",
        "Ancient Multi Rider",
        Item::kCraftFlagMasterwork,
        100,
        {makeDirectOnHitProp(OnHitKind::AttackDisadvantage, 18, 50),
         makeDirectOnHitProp(OnHitKind::HealBlock, 15, 50),
         makeDirectOnHitProp(OnHitKind::Shocked, 17, 50),
         makeReactiveArmorProp(3)});
    const std::string comboDesc = joinItemDescriptionLines(buildItemDescriptionLines(*comboSaber, _engine.services()));
    EXPECT_NE(std::string::npos, comboDesc.find("On Hit: Attack Disadvantage (DC 18, 50%)")) << comboDesc;
    EXPECT_NE(std::string::npos, comboDesc.find("On Hit: Heal Block (DC 15, 50%)")) << comboDesc;
    EXPECT_NE(std::string::npos, comboDesc.find("On Hit: Shocked (DC 17, 50%)")) << comboDesc;
    EXPECT_NE(std::string::npos, comboDesc.find("Reactive Armor: +3 Defense vs. attacker (reaction)")) << comboDesc;

    net::SharedInventory inv;
    inv.owner = 42;
    inv.credits = 100;
    inv.items.push_back({101, "mock_c8_saber", 1, 0, itemCraftMetaFromItem(*comboSaber)});
    net::SharedInventory invBack;
    ASSERT_TRUE(net::decode(net::encode(inv), invBack));
    ASSERT_EQ(1u, invBack.items.size());
    auto restored = makeCraftItem(kC8Saber, "tmp", "Tmp", 0, 100, {});
    applyItemCraftMeta(*restored, invBack.items[0].craft);
    ASSERT_EQ(4u, restored->properties().size());
    EXPECT_EQ(Item::kDirectOnHitDCCostTable, restored->properties()[0].costTable);
    EXPECT_EQ(18, restored->properties()[0].costValue);
    EXPECT_EQ(Item::kDirectOnHitChanceParamTable, restored->properties()[0].paramTable);
    EXPECT_EQ(50, restored->properties()[0].paramValue);
    EXPECT_EQ(static_cast<uint16_t>(ItemProperty::ReactiveArmor), restored->properties()[3].propertyName);
    EXPECT_EQ(3, restored->properties()[3].costValue);
}

TEST_F(Craft8Phase2Test, craft8_reactive_armor_trigger_reaction_spend_attacker_only_and_expiry) {
    auto attacker1 = makeCreature("ra_att1", {0.0f, 0.0f, 0.0f}, Faction::Hostile1, 100);
    auto attacker2 = makeCreature("ra_att2", {2.0f, 0.0f, 0.0f}, Faction::Hostile1, 100);
    auto defender = makeCreature("ra_def", {1.0f, 0.0f, 0.0f}, Faction::Player, 120);
    defender->attributes().addFeat(FeatType::ArmourProfHeavy);
    defender->attributes().addFeat(FeatType::ArmourProfMedium);
    defender->attributes().addFeat(FeatType::ArmourProfLight);

    auto armor = makeCraftItem(
        kArmour,
        "cr_ra_plate",
        "Masterwork Reactive Plating",
        Item::kCraftFlagMasterwork,
        100,
        {makeReactiveArmorProp(3)});
    ASSERT_TRUE(defender->equip(InventorySlots::body, armor));
    const int baseDef1 = defender->getDefense(attacker1.get(), 0);
    const int baseDef2 = defender->getDefense(attacker2.get(), 0);

    // A landed non-reaction attack triggers Reactive Armor, spends defender's reaction, and raises Defense only vs attacker1.
    attacker1->setForcedNextD20(20);
    AttackBuffer buf;
    buf.addPhysicalAttacks(*attacker1, *defender);
    buf.resolve(*attacker1, *defender);
    buf.signal(*_game, _engine.services(), *attacker1, *defender);

    EXPECT_FALSE(defender->reactionReady());
    EXPECT_EQ(3, defender->reactiveArmorBonus(attacker1.get()));
    EXPECT_EQ(0, defender->reactiveArmorBonus(attacker2.get()));
    EXPECT_EQ(baseDef1 + 3, defender->getDefense(attacker1.get(), 0));
    EXPECT_EQ(baseDef2, defender->getDefense(attacker2.get(), 0));

    // Spent reaction refuses second trigger from attacker2 until cooldown resets.
    EXPECT_FALSE(defender->tryTriggerReactiveArmor(*attacker2));
    EXPECT_EQ(attacker1->id(), defender->reactiveArmorAttackerId());

    // Timer expiry restores baseline Defense and frees reaction.
    defender->update(3.1f);
    EXPECT_EQ(0, defender->reactiveArmorBonus(attacker1.get()));
    EXPECT_EQ(baseDef1, defender->getDefense(attacker1.get(), 0));
    EXPECT_TRUE(defender->reactionReady());

    // Shocked suppresses reactions so Reactive Armor cannot trigger while Shocked.
    EXPECT_TRUE(defender->applyShocked(6.0f));
    EXPECT_FALSE(defender->tryTriggerReactiveArmor(*attacker2));
    defender->onRested(sw5e::RestKind::Short);

    // Trigger again and confirm onRested clears active Reactive Armor.
    defender->update(6.2f);
    ASSERT_TRUE(defender->tryTriggerReactiveArmor(*attacker1));
    EXPECT_EQ(3, defender->reactiveArmorBonus(attacker1.get()));
    defender->onRested(sw5e::RestKind::Short);
    EXPECT_EQ(0, defender->reactiveArmorBonus(attacker1.get()));
    EXPECT_EQ(0u, defender->reactiveArmorAttackerId());
}

TEST_F(Craft8Phase2Test, craft8_sandbox_forge_item_allowlist_and_telemetry) {
    boost::json::object out;
    const std::string goodArmor = encodeBase64(
        R"({"resref":"mock_c8_armor","craft_id":"c8_sbx_arm","name":"Reactive Test","equip":true,"props":[{"kind":"reactive_armor","value":2}]})");
    ASSERT_EQ("", _session->hostSandboxOp({"forge_item", "Alice", goodArmor}, out));
    EXPECT_EQ("c8_sbx_arm", out.at("craftId").as_string());
    EXPECT_TRUE(out.at("equipped").as_bool());

    const std::string goodSaber = encodeBase64(
        R"({"resref":"mock_c8_saber","craft_id":"c8_sbx_sab","name":"Crystal Test","equip":true,"props":[)"
        R"({"kind":"on_hit","subtype":"attack_disadvantage","value":18,"chance":50},)"
        R"({"kind":"on_hit","subtype":"burn","value":16,"chance":50},)"
        R"({"kind":"on_hit","subtype":"heal_block","value":15,"chance":50},)"
        R"({"kind":"on_hit","subtype":"shocked","value":17,"chance":50}]})");
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"forge_item", "Alice", goodSaber}, out));
    EXPECT_EQ("c8_sbx_sab", out.at("craftId").as_string());
    EXPECT_TRUE(out.at("equipped").as_bool());

    auto alice = _game->getObjectById<Creature>(aliceId());
    ASSERT_TRUE(alice);
    auto equippedSaber = alice->getEquippedItem(InventorySlots::rightWeapon);
    ASSERT_TRUE(equippedSaber);
    ASSERT_EQ(4u, equippedSaber->properties().size());
    EXPECT_EQ(Item::kDirectOnHitDCCostTable, equippedSaber->properties()[1].costTable);
    EXPECT_EQ(16, equippedSaber->properties()[1].costValue);
    EXPECT_EQ(Item::kDirectOnHitChanceParamTable, equippedSaber->properties()[1].paramTable);
    EXPECT_EQ(50, equippedSaber->properties()[1].paramValue);

    auto equippedArmor = alice->getEquippedItem(InventorySlots::body);
    ASSERT_TRUE(equippedArmor);
    ASSERT_EQ(1u, equippedArmor->properties().size());
    EXPECT_EQ(static_cast<uint16_t>(ItemProperty::ReactiveArmor), equippedArmor->properties()[0].propertyName);
    EXPECT_EQ(2, equippedArmor->properties()[0].costValue);

    // Rejections across all negative CRAFT-8 boundary inputs.
    const char *badPayloads[] = {
        R"({"resref":"mock_c8_saber","craft_id":"bad1","name":"Bad","props":[{"kind":"on_hit","subtype":"burn","value":9,"chance":50}]})",
        R"({"resref":"mock_c8_saber","craft_id":"bad2","name":"Bad","props":[{"kind":"on_hit","subtype":"burn","value":19,"chance":50}]})",
        R"({"resref":"mock_c8_saber","craft_id":"bad3","name":"Bad","props":[{"kind":"on_hit","subtype":"burn","value":16,"chance":0}]})",
        R"({"resref":"mock_c8_saber","craft_id":"bad4","name":"Bad","props":[{"kind":"on_hit","subtype":"burn","value":16,"chance":51}]})",
        R"({"resref":"mock_c8_saber","craft_id":"bad5","name":"Bad","props":[{"kind":"on_hit","subtype":"burn","value":16,"chance":"50"}]})",
        R"({"resref":"mock_c8_saber","craft_id":"bad6","name":"Bad","props":[{"kind":"on_hit","subtype":"disintegrate","value":14,"chance":25}]})",
        R"({"resref":"mock_c8_saber","craft_id":"bad7","name":"Bad","props":[{"kind":"on_hit","subtype":"stun","value":15,"chance":25}]})",
        R"({"resref":"mock_c8_saber","craft_id":"bad8","name":"Bad","props":[{"kind":"on_hit","subtype":"stun","value":14,"chance":26}]})",
        R"({"resref":"mock_c8_armor","craft_id":"bad9","name":"Bad","props":[{"kind":"reactive_armor","value":0}]})",
        R"({"resref":"mock_c8_armor","craft_id":"bad10","name":"Bad","props":[{"kind":"reactive_armor","value":4}]})",
    };
    for (const char *badJson : badPayloads) {
        out.clear();
        EXPECT_NE("", _session->hostSandboxOp({"forge_item", "Alice", encodeBase64(badJson)}, out)) << badJson;
    }

    // Exercise live conditions & telemetry on both condition and npc_status.
    auto foe = makeCreature("c8_foe", {3.0f, 0.0f, 0.0f}, Faction::Hostile1, 100);
    alice->setNextAttackDisadvantage(6.0f);
    alice->applyBrightBurn(3, 3.0f, foe);
    alice->applyHealBlock(3.0f);
    ASSERT_TRUE(alice->tryTriggerReactiveArmor(*foe));

    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"condition", "Alice", "shocked", "-", "2.0", std::to_string(foe->id())}, out));
    EXPECT_TRUE(out.at("heal_blocked").as_bool());
    EXPECT_TRUE(out.at("next_attack_disadvantage").as_bool());
    EXPECT_TRUE(out.at("bright_burn").as_bool());
    EXPECT_EQ(3, out.at("bright_burn_damage").as_int64());
    EXPECT_EQ(2, out.at("equipped_reactive_armor_bonus").as_int64());
    EXPECT_EQ(2, out.at("reactive_armor_bonus").as_int64());
    EXPECT_EQ(foe->id(), out.at("reactive_armor_attacker").to_number<uint32_t>());

    boost::json::object npcOut;
    ASSERT_EQ("", _session->hostSandboxOp({"npc_status", std::to_string(alice->id()), std::to_string(foe->id())}, npcOut));
    EXPECT_TRUE(npcOut.at("heal_blocked").as_bool());
    EXPECT_TRUE(npcOut.at("next_attack_disadvantage").as_bool());
    EXPECT_TRUE(npcOut.at("bright_burn").as_bool());
    EXPECT_EQ(3, npcOut.at("bright_burn_damage").as_int64());
    EXPECT_EQ(2, npcOut.at("equipped_reactive_armor_bonus").as_int64());
    EXPECT_EQ(2, npcOut.at("reactive_armor_bonus").as_int64());
    EXPECT_EQ(alice->getDefense(foe.get(), 0), npcOut.at("defense_versus").as_int64());
}

TEST_F(CraftForgeTest, craft6_set_planet_mapping_icon_refresh_and_clone) {
    EXPECT_EQ(1, Item::craftedSetIdFromPlanet("Korriban"));
    EXPECT_EQ(1, Item::craftedSetIdFromPlanet("  korriban  "));
    EXPECT_EQ(2, Item::craftedSetIdFromPlanet("Onderon"));
    EXPECT_EQ(3, Item::craftedSetIdFromPlanet("Manaan"));
    EXPECT_EQ(4, Item::craftedSetIdFromPlanet("Tatooine"));
    EXPECT_EQ(5, Item::craftedSetIdFromPlanet("Kashyyyk"));
    EXPECT_EQ(6, Item::craftedSetIdFromPlanet("Nar Shaddaa"));
    EXPECT_EQ(6, Item::craftedSetIdFromPlanet("nar_shaddaa"));
    EXPECT_EQ(7, Item::craftedSetIdFromPlanet("Dantooine"));
    EXPECT_EQ(8, Item::craftedSetIdFromPlanet("Taris"));
    EXPECT_EQ(9, Item::craftedSetIdFromPlanet("Telos"));
    EXPECT_EQ(0, Item::craftedSetIdFromPlanet("Hoth"));
    EXPECT_EQ(0, Item::craftedSetIdFromPlanet(""));

    EXPECT_STREQ("Korriban", Item::craftedSetPlanetName(1));
    EXPECT_STREQ("Sith Warplate Mastery", Item::craftedSetDisplayName(1));
    EXPECT_TRUE(Item::craftedSetGrantsDefense4pc(1));
    EXPECT_FALSE(Item::craftedSetGrantsRegen4pc(1));

    EXPECT_STREQ("Manaan", Item::craftedSetPlanetName(3));
    EXPECT_STREQ("Kolto Resonance Suit", Item::craftedSetDisplayName(3));
    EXPECT_FALSE(Item::craftedSetGrantsDefense4pc(3));
    EXPECT_TRUE(Item::craftedSetGrantsRegen4pc(3));

    EXPECT_STREQ("", Item::craftedSetPlanetName(0));
    EXPECT_STREQ("", Item::craftedSetDisplayName(10));
    EXPECT_FALSE(Item::craftedSetGrantsDefense4pc(0));
    EXPECT_FALSE(Item::craftedSetGrantsRegen4pc(10));

    EXPECT_CALL(_engine.resourceModule().textures(), get(_, _)).Times(AnyNumber());
    EXPECT_CALL(_engine.resourceModule().textures(), get("iw_lghtsbr_005", graphics::TextureUsage::GUI)).Times(AtLeast(1));
    EXPECT_CALL(_engine.resourceModule().textures(), get("ia_class6_003", graphics::TextureUsage::GUI)).Times(AtLeast(1));

    auto saber = makeBaseItem(kLightsaber, "craft6_saber");
    auto armor = makeBaseItem(kArmour, "craft6_armor");
    saber->setCraftMetadata("cr_c6_s", "Violet Saber", "Vex", Item::kCraftFlagMasterwork, 100, {}, 5, -1, 1);
    armor->setCraftMetadata("cr_c6_a", "Sith Armor", "Vex", Item::kCraftFlagMasterwork, 100, {}, -1, 3, 1);

    EXPECT_EQ(5, saber->modelVariation());
    EXPECT_EQ(5, saber->craftModelVar());
    EXPECT_EQ(-1, saber->craftTextureVar());
    EXPECT_EQ(1, saber->craftSetId());

    EXPECT_EQ(3, armor->textureVariation());
    EXPECT_EQ(3, armor->craftTextureVar());
    EXPECT_EQ(-1, armor->craftModelVar());
    EXPECT_EQ(1, armor->craftSetId());

    auto armorClone = _game->newItem();
    armorClone->clone(*armor);
    EXPECT_EQ(3, armorClone->textureVariation());
    EXPECT_EQ(3, armorClone->craftTextureVar());
    EXPECT_EQ(1, armorClone->craftSetId());
    EXPECT_TRUE(armorClone->hasCraftMetadata());

    Mock::VerifyAndClearExpectations(&_engine.resourceModule().textures());
}

TEST_F(CraftForgeTest, craft6_planetary_set_bonuses_save_defense_regen_caps_dedup_attenuation_and_tooltips) {
    auto wearer = addCreature();
    wearer->attributes().addFeat(FeatType::WeaponProficiencyLightsaber);
    wearer->attributes().addFeat(FeatType::ArmourProfHeavy);
    wearer->attributes().addFeat(FeatType::ImplantLevel3);

    const int baseDef = wearer->getDefense();
    const int baseFort = wearer->getSavingThrow(1);
    const int baseRef = wearer->getSavingThrow(2);
    const int baseWill = wearer->getSavingThrow(3);
    const int baseGearFort = wearer->gearCheckSavingThrow(1);
    const int baseRegenHp = wearer->getItemRegeneration(false);
    const int baseRegenFp = wearer->getItemRegeneration(true);

    auto makeSetPiece = [&](int baseIdx, const std::string &cid, const std::string &name, uint8_t setId, uint8_t flags = 0, uint8_t dur = 100) {
        auto it = makeBaseItem(baseIdx, cid);
        it->setCraftMetadata(cid, name, "Forged by Vex", flags, dur, {}, -1, -1, setId);
        return it;
    };

    auto k1 = makeSetPiece(kLightsaber, "cr_k1", "Korriban Saber I", 1);
    auto k2 = makeSetPiece(kLightsaber, "cr_k2", "Korriban Saber II", 1);
    auto k3 = makeSetPiece(kArmour, "cr_k3", "Korriban Armor", 1);
    auto k4 = makeSetPiece(kImplant, "cr_k4", "Korriban Implant", 1, Item::kCraftFlagRequiresAttunement | Item::kCraftFlagAttuned, 100);

    // 1 piece: no 2pc bonus yet
    ASSERT_TRUE(wearer->equip(InventorySlots::rightWeapon, k1));
    EXPECT_EQ(0, wearer->craftedSetSaveBonus());
    EXPECT_EQ(0, wearer->craftedSet2pcId());
    EXPECT_EQ(0, wearer->craftedSet4pcId());
    EXPECT_EQ(baseFort, wearer->getSavingThrow(1));

    // 2 pieces: +1 All Saves (also visible to GEARCHECK Resolve check!) and tooltip description
    ASSERT_TRUE(wearer->equip(InventorySlots::leftWeapon, k2));
    EXPECT_EQ(1, wearer->craftedSetSaveBonus());
    EXPECT_EQ(1, wearer->craftedSet2pcId());
    EXPECT_EQ(0, wearer->craftedSet4pcId());
    EXPECT_EQ(baseFort + 1, wearer->getSavingThrow(1));
    EXPECT_EQ(baseRef + 1, wearer->getSavingThrow(2));
    EXPECT_EQ(baseWill + 1, wearer->getSavingThrow(3));
    EXPECT_EQ(baseGearFort + 1, wearer->gearCheckSavingThrow(1));

    const std::string k3Desc = joinItemDescriptionLines(buildItemDescriptionLines(*k3, _engine.services()));
    EXPECT_NE(std::string::npos, k3Desc.find("Crafted Set: Sith Warplate Mastery (Korriban)"));
    EXPECT_NE(std::string::npos, k3Desc.find("Set Bonus (2pc): +1 All Saves"));
    EXPECT_NE(std::string::npos, k3Desc.find("Set Bonus (4pc): +2 Defense"));

    // Duplicate craftId across slots deduplicates cleanly
    k2->setCraftMetadata("CR_K1", "Korriban Saber Dup", "Forged by Vex", 0, 100, {}, -1, -1, 1);
    wearer->refreshEquippedItems();
    EXPECT_EQ(0, wearer->craftedSetSaveBonus());
    EXPECT_EQ(0, wearer->craftedSet2pcId());
    k2->setCraftMetadata("cr_k2", "Korriban Saber II", "Forged by Vex", 0, 100, {}, -1, -1, 1);
    wearer->refreshEquippedItems();
    EXPECT_EQ(1, wearer->craftedSetSaveBonus());

    // Stowed weapon set slot (rightWeapon2) does NOT count until swapWeaponSets() makes it active
    ASSERT_TRUE(wearer->takeEquippedItem(k2));
    auto offNonSet = makeBaseItem(kLightsaber, "nonset_main");
    ASSERT_TRUE(wearer->equip(InventorySlots::rightWeapon2, k2));
    ASSERT_TRUE(wearer->equip(InventorySlots::body, k3));
    EXPECT_EQ(1, wearer->craftedSetSaveBonus()); // k1 + k3 = 2 active; stowed k2 excluded -> count is 2, not 3
    EXPECT_TRUE(wearer->replaceEquipment(InventorySlots::rightWeapon, offNonSet, *wearer));
    // Now active Korriban pieces = k3 only; stowed = k2 (leftover non-set in rightWeapon, Korriban k2 in rightWeapon2)
    EXPECT_EQ(0, wearer->craftedSetSaveBonus());
    ASSERT_TRUE(wearer->swapWeaponSets());
    EXPECT_EQ(1, wearer->craftedSetSaveBonus()); // k2 + k3 = 2 active!
    ASSERT_TRUE(wearer->takeEquippedItem(k2));
    ASSERT_TRUE(wearer->equip(InventorySlots::leftWeapon, k2));
    bool removedK1 = false;
    ASSERT_TRUE(wearer->removeItem(k1, removedK1));
    ASSERT_TRUE(removedK1);
    ASSERT_TRUE(wearer->equip(InventorySlots::rightWeapon, k1));
    if (auto stowed = wearer->getEquippedItem(InventorySlots::rightWeapon2)) {
        ASSERT_TRUE(wearer->takeEquippedItem(stowed));
    }

    // 4 pieces Korriban: +1 All Saves and +2 Defense
    ASSERT_TRUE(wearer->equip(InventorySlots::implant, k4));
    EXPECT_EQ(1, wearer->craftedSet2pcId());
    EXPECT_EQ(1, wearer->craftedSet4pcId());
    EXPECT_EQ(1, wearer->craftedSetSaveBonus());
    EXPECT_EQ(2, wearer->craftedSetDefenseBonus());
    EXPECT_EQ(0, wearer->craftedSetRegenBonus());
    EXPECT_EQ(baseDef + k3->baseDefense() + 2, wearer->getDefense());

    // Durability < 20 excludes piece -> 4pc drops, 2pc remains
    k4->setCraftDurability(19);
    wearer->refreshEquippedItems();
    EXPECT_EQ(0, wearer->craftedSetDefenseBonus());
    EXPECT_EQ(1, wearer->craftedSetSaveBonus());
    EXPECT_EQ(baseDef + k3->baseDefense(), wearer->getDefense());
    k4->setCraftDurability(80);
    wearer->refreshEquippedItems();
    EXPECT_EQ(2, wearer->craftedSetDefenseBonus());

    // GEAR-3 unattuned piece does NOT count until attuned
    k4->setCraftAttuned(false);
    wearer->refreshEquippedItems();
    EXPECT_EQ(0, wearer->craftedSetDefenseBonus());
    EXPECT_EQ(1, wearer->craftedSetSaveBonus());
    k4->setCraftAttuned(true);
    wearer->refreshEquippedItems();
    EXPECT_EQ(2, wearer->craftedSetDefenseBonus());

    // Non-stacking Defense 4pc + 4pc cap (Korriban 4pc + Onderon 4pc across 8 slots -> max +1 saves, +2 defense)
    auto o1 = makeSetPiece(kHead, "cr_o1", "Onderon Helm", 2);
    auto o2 = makeSetPiece(kHands, "cr_o2", "Onderon Gloves", 2);
    auto o3 = makeSetPiece(kLeftArm, "cr_o3", "Onderon Left", 2);
    auto o4 = makeSetPiece(kRightArm, "cr_o4", "Onderon Right", 2);
    ASSERT_TRUE(wearer->equip(InventorySlots::head, o1));
    ASSERT_TRUE(wearer->equip(InventorySlots::hands, o2));
    ASSERT_TRUE(wearer->equip(InventorySlots::leftArm, o3));
    ASSERT_TRUE(wearer->equip(InventorySlots::rightArm, o4));
    EXPECT_EQ(1, wearer->craftedSetSaveBonus());
    EXPECT_EQ(2, wearer->craftedSetDefenseBonus());

    // Clear and verify 4pc Regen sets (Manaan + Kashyyyk capped at +1 HP regen, FP regen unaffected)
    for (int slot : {InventorySlots::head, InventorySlots::hands, InventorySlots::leftArm, InventorySlots::rightArm,
                     InventorySlots::body, InventorySlots::implant, InventorySlots::rightWeapon, InventorySlots::leftWeapon}) {
        if (auto eq = wearer->getEquippedItem(slot)) {
            ASSERT_TRUE(wearer->takeEquippedItem(eq));
        }
    }
    EXPECT_EQ(0, wearer->craftedSetSaveBonus());
    EXPECT_EQ(0, wearer->craftedSetDefenseBonus());
    EXPECT_EQ(0, wearer->craftedSetRegenBonus());

    auto m1 = makeSetPiece(kLightsaber, "cr_m1", "Manaan 1", 3);
    auto m2 = makeSetPiece(kLightsaber, "cr_m2", "Manaan 2", 3);
    auto m3 = makeSetPiece(kRobes, "cr_m3", "Manaan 3", 3);
    auto m4 = makeSetPiece(kBelt, "cr_m4", "Manaan 4", 3);
    const std::string m3Desc = joinItemDescriptionLines(buildItemDescriptionLines(*m3, _engine.services()));
    EXPECT_NE(std::string::npos, m3Desc.find("Crafted Set: Kolto Resonance Suit (Manaan)"));
    EXPECT_NE(std::string::npos, m3Desc.find("Set Bonus (4pc): +1 Regeneration"));

    ASSERT_TRUE(wearer->equip(InventorySlots::rightWeapon, m1));
    ASSERT_TRUE(wearer->equip(InventorySlots::leftWeapon, m2));
    ASSERT_TRUE(wearer->equip(InventorySlots::body, m3));
    ASSERT_TRUE(wearer->equip(InventorySlots::belt, m4));
    EXPECT_EQ(3, wearer->craftedSet4pcId());
    EXPECT_EQ(1, wearer->craftedSetSaveBonus());
    EXPECT_EQ(0, wearer->craftedSetDefenseBonus());
    EXPECT_EQ(1, wearer->craftedSetRegenBonus());
    EXPECT_EQ(baseRegenHp + 1, wearer->getItemRegeneration(false));
    EXPECT_EQ(baseRegenFp, wearer->getItemRegeneration(true));

    auto ks1 = makeSetPiece(kHead, "cr_ks1", "Kashyyyk 1", 5);
    auto ks2 = makeSetPiece(kHands, "cr_ks2", "Kashyyyk 2", 5);
    auto ks3 = makeSetPiece(kLeftArm, "cr_ks3", "Kashyyyk 3", 5);
    auto ks4 = makeSetPiece(kRightArm, "cr_ks4", "Kashyyyk 4", 5);
    ASSERT_TRUE(wearer->equip(InventorySlots::head, ks1));
    ASSERT_TRUE(wearer->equip(InventorySlots::hands, ks2));
    ASSERT_TRUE(wearer->equip(InventorySlots::leftArm, ks3));
    ASSERT_TRUE(wearer->equip(InventorySlots::rightArm, ks4));
    EXPECT_EQ(1, wearer->craftedSetSaveBonus());
    EXPECT_EQ(1, wearer->craftedSetRegenBonus());
    EXPECT_EQ(baseRegenHp + 1, wearer->getItemRegeneration(false));
}

TEST_F(CraftForgeTest, forged_item_strips_base_negative_properties_and_keeps_custom_and_positive) {
    auto wearer = addCreature();
    const int baseWill = wearer->getSavingThrow(3);
    const int baseFort = wearer->getSavingThrow(1);

    auto makeBandGff = [&]() {
        auto baseNegSave = Gff::Builder()
                               .field(Gff::Field::newByte("ChanceAppear", 100))
                               .field(Gff::Field::newByte("CostTable", 12)) // iprp_neg5cost
                               .field(Gff::Field::newWord("CostValue", 2))   // -2
                               .field(Gff::Field::newWord("PropertyName", static_cast<uint16_t>(ItemProperty::DecreasedSavingThrowsSpecific)))
                               .field(Gff::Field::newWord("Subtype", 0)) // All saving throws
                               .build();
        auto basePosFort = Gff::Builder()
                               .field(Gff::Field::newByte("ChanceAppear", 100))
                               .field(Gff::Field::newByte("CostTable", 1))  // iprp_bonuscost
                               .field(Gff::Field::newWord("CostValue", 1))   // +1
                               .field(Gff::Field::newWord("PropertyName", static_cast<uint16_t>(ItemProperty::ImprovedSavingThrowSpecific)))
                               .field(Gff::Field::newWord("Subtype", 1)) // Fortitude
                               .build();
        auto gff = Gff::Builder()
                       .field(Gff::Field::newCExoString("Tag", "g_i_frarmbnds10"))
                       .field(Gff::Field::newInt("BaseItem", kLeftArm))
                       .field(Gff::Field::newWord("StackSize", 1))
                       .field(Gff::Field::newList("PropertiesList", {std::move(baseNegSave), std::move(basePosFort)}))
                       .build();
        auto item = _game->newItem();
        item->deserialize(*gff, SerializedIdentityContext::templateResource());
        return item;
    };

    // Uncrafted item preserves both base properties: +1 Fortitude, -2 All Saves -> Fort -1, Will -2.
    auto uncrafted = makeBandGff();
    ASSERT_TRUE(wearer->equip(InventorySlots::leftArm, uncrafted));
    EXPECT_EQ(baseFort - 1, wearer->getSavingThrow(1));
    EXPECT_EQ(baseWill - 2, wearer->getSavingThrow(3));
    ASSERT_TRUE(wearer->takeEquippedItem(uncrafted));

    // Forged item strips base negative property while keeping base +1 Fortitude and +4 custom All Saves.
    auto forged = makeBandGff();
    Item::PropertyEntry savePlus4;
    savePlus4.chanceAppear = 100;
    savePlus4.propertyName = static_cast<uint16_t>(ItemProperty::ImprovedSavingThrowSpecific);
    savePlus4.subtype = 0; // All saving throws
    savePlus4.costTable = 1;
    savePlus4.costValue = 4; // +4
    Item::PropertyEntry customNegDamage;
    customNegDamage.chanceAppear = 100;
    customNegDamage.propertyName = static_cast<uint16_t>(ItemProperty::DecreasedSavingThrowsSpecific);
    customNegDamage.subtype = 2; // Reflex-only custom trade-off
    customNegDamage.costTable = 12;
    customNegDamage.costValue = 1; // -1
    forged->setCraftMetadata(
        "cr_274_band",
        "Resolves Wrist Band",
        "Forged by Aria - Q950",
        Item::kCraftFlagMasterwork,
        100,
        {savePlus4, customNegDamage});

    ASSERT_TRUE(wearer->equip(InventorySlots::leftArm, forged));
    EXPECT_EQ(baseFort + 4, wearer->getSavingThrow(1)) << "forged gadget must not carry -2 template penalty (#274)";
    EXPECT_EQ(baseWill + 4, wearer->getSavingThrow(3)) << "forged gadget must grant full +4 Will (#274)";

    // Cloning forged item keeps stripped base negative properties and custom trade-offs intact.
    auto cloned = _game->newItem();
    ASSERT_TRUE(cloned);
    cloned->clone(*forged);
    EXPECT_EQ(forged->properties().size(), cloned->properties().size());
    for (const auto &prop : cloned->properties()) {
        const bool isBaseNegAll =
            prop.propertyName == static_cast<uint16_t>(ItemProperty::DecreasedSavingThrowsSpecific) &&
            prop.subtype == 0;
        EXPECT_FALSE(isBaseNegAll);
    }

    // Clearing craft metadata restores original base properties cleanly.
    ASSERT_TRUE(wearer->takeEquippedItem(forged));
    forged->setCraftMetadata("", "", "", 0, Item::kNoDurability, {});
    EXPECT_FALSE(forged->hasCraftMetadata());
    ASSERT_TRUE(wearer->equip(InventorySlots::leftArm, forged));
    EXPECT_EQ(baseWill - 2, wearer->getSavingThrow(3));
}

TEST_F(CraftForgeTest, cross_epoch_craft_chassis_resref_lookup_is_bidirectional_and_selective) {
    EXPECT_EQ("w_melee_10", crossEpochCraftChassisResRef("g_w_vbroswrd01"));
    EXPECT_EQ("g_w_vbroswrd01", crossEpochCraftChassisResRef("W_MELEE_10"));
    EXPECT_EQ("a_heavy_06", crossEpochCraftChassisResRef("g_a_class6001"));
    EXPECT_EQ("g_a_class6001", crossEpochCraftChassisResRef("a_heavy_06"));
    EXPECT_EQ("a_robe_05", crossEpochCraftChassisResRef("g_a_jedirobe01"));
    EXPECT_EQ("g_a_jedirobe01", crossEpochCraftChassisResRef("a_robe_05"));
    EXPECT_EQ("a_robe_02", crossEpochCraftChassisResRef("g_a_jedirobe02"));
    EXPECT_EQ("g_a_jedirobe02", crossEpochCraftChassisResRef("a_robe_02"));
    EXPECT_EQ("a_robe_03", crossEpochCraftChassisResRef("g_a_jedirobe03"));
    EXPECT_EQ("g_a_jedirobe03", crossEpochCraftChassisResRef("a_robe_03"));
    EXPECT_EQ("a_robe_03", crossEpochCraftChassisResRef("g_a_jedirobe04"));
    EXPECT_EQ("w_blaste_10", crossEpochCraftChassisResRef("g_w_blstrrfl001"));
    EXPECT_EQ("g_w_blstrrfl001", crossEpochCraftChassisResRef("w_blaste_10"));
    EXPECT_EQ("w_blaste_05", crossEpochCraftChassisResRef("g_w_blstrpstl001"));
    EXPECT_EQ("g_w_blstrpstl001", crossEpochCraftChassisResRef("w_blaste_05"));
    EXPECT_EQ("e_imp1_01", crossEpochCraftChassisResRef("g_i_implant101"));
    EXPECT_EQ("g_i_implant101", crossEpochCraftChassisResRef("e_imp1_01"));
    EXPECT_EQ("e_imp2_01", crossEpochCraftChassisResRef("g_i_implant201"));
    EXPECT_EQ("g_i_implant201", crossEpochCraftChassisResRef("e_imp2_01"));
    EXPECT_EQ("e_imp3_01", crossEpochCraftChassisResRef("g_i_implant301"));
    EXPECT_EQ("g_i_implant301", crossEpochCraftChassisResRef("e_imp3_01"));
    EXPECT_EQ("a_band_c01", crossEpochCraftChassisResRef("g_i_frarmbnds10"));
    EXPECT_EQ("g_i_frarmbnds10", crossEpochCraftChassisResRef("a_band_c01"));
    EXPECT_EQ("", crossEpochCraftChassisResRef("g_w_lghtsbr01"));
    EXPECT_EQ("", crossEpochCraftChassisResRef("g_w_lghtsbr04"));
    EXPECT_EQ("", crossEpochCraftChassisResRef("g_a_clothes01"));
    EXPECT_EQ("", crossEpochCraftChassisResRef("n_unknown_item"));
}
