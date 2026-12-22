/*
 * Copyright (c) 2026 The reone project contributors
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 */

#include <gmock/gmock.h>
#include <gtest/gtest.h>

#include "../fixtures/engine.h"

#include "reone/game/action/equipitem.h"
#include "reone/game/attack.h"
#include "reone/game/coopprogress.h"
#include "reone/game/d20/k2feats.h"
#include "reone/game/d20/skill.h"
#include "reone/game/d20/sw5erules.h"
#include "reone/game/effect/damageresistance.h"
#include "reone/game/effect/forceresistanceincrease.h"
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
#include "reone/game/storesession.h"
#include "reone/resource/2da.h"
#include "reone/resource/gff.h"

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
