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

/**
 * The K2 systems merge (design note k2_merge): prestige classes, Force
 * forms and the level-50 table.
 */

#include <gmock/gmock.h>
#include <gtest/gtest.h>

#include "../fixtures/resource.h"

#include "reone/game/crafting.h"
#include "reone/game/d20/attributes.h"
#include "reone/game/d20/classes.h"
#include "reone/game/d20/feats.h"
#include "reone/game/d20/forcepoints.h"
#include "reone/game/d20/forms.h"
#include "reone/game/d20/prestige.h"
#include "reone/game/d20/spell.h"
#include "reone/game/d20/spells.h"
#include "reone/game/d20/tacticalabilities.h"
#include "reone/game/experience.h"
#include "reone/game/keymap.h"
#include "reone/game/quickwheel.h"
#include "reone/game/usersettings.h"
#include "reone/graphics/options.h"
#include "reone/resource/provider/textures.h"
#include "reone/resource/2da.h"
#include "reone/resource/k2merge.h"
#include "reone/resource/strings.h"

#include <algorithm>
#include <limits>
#include <memory>

using namespace reone;
using namespace reone::game;

// --- Prestige classes ---------------------------------------------------

TEST(K2Prestige, alignment_bands_follow_the_k2_engine) {
    using prestige::AlignmentBand;
    EXPECT_EQ(AlignmentBand::Dark, prestige::alignmentBand(0));
    EXPECT_EQ(AlignmentBand::Dark, prestige::alignmentBand(40));
    EXPECT_EQ(AlignmentBand::Neutral, prestige::alignmentBand(41));
    EXPECT_EQ(AlignmentBand::Neutral, prestige::alignmentBand(50));
    EXPECT_EQ(AlignmentBand::Neutral, prestige::alignmentBand(59));
    EXPECT_EQ(AlignmentBand::Light, prestige::alignmentBand(60));
    EXPECT_EQ(AlignmentBand::Light, prestige::alignmentBand(100));
    // ALIGNMENT_NEUTRAL 1, ALIGNMENT_LIGHT_SIDE 2, ALIGNMENT_DARK_SIDE 3.
    EXPECT_EQ(3, prestige::alignmentConstant(AlignmentBand::Dark));
    EXPECT_EQ(1, prestige::alignmentConstant(AlignmentBand::Neutral));
    EXPECT_EQ(2, prestige::alignmentConstant(AlignmentBand::Light));
}

namespace {

prestige::Facts revealedJedi(int goodEvil) {
    prestige::Facts facts;
    facts.k2Merged = true;
    facts.playerCharacter = true;
    facts.revealed = true;
    facts.goodEvil = goodEvil;
    facts.classes = {ClassType::Scout, ClassType::JediSentinel};
    return facts;
}

} // namespace

TEST(K2Prestige, light_dark_and_neutral_offers) {
    auto light = prestige::offeredClasses(revealedJedi(80));
    EXPECT_EQ((std::vector<ClassType> {ClassType::JediWeaponMaster, ClassType::JediMaster, ClassType::JediWatchman}), light);
    auto dark = prestige::offeredClasses(revealedJedi(10));
    EXPECT_EQ((std::vector<ClassType> {ClassType::SithMarauder, ClassType::SithLord, ClassType::SithAssassin}), dark);
    EXPECT_EQ(6u, prestige::offeredClasses(revealedJedi(50)).size());
}

TEST(K2Prestige, the_alignment_at_the_reveal_decides_the_offer) {
    auto facts = revealedJedi(90); // light now
    facts.revealGoodEvil = 20;      // dark at the reveal
    auto offer = prestige::offeredClasses(facts);
    ASSERT_EQ(3u, offer.size());
    EXPECT_EQ(ClassType::SithMarauder, offer.front());
}

TEST(K2Prestige, nothing_is_offered_before_the_reveal_or_without_the_merge) {
    auto facts = revealedJedi(50);
    facts.revealed = false;
    EXPECT_TRUE(prestige::offeredClasses(facts).empty());
    facts = revealedJedi(50);
    facts.k2Merged = false;
    EXPECT_TRUE(prestige::offeredClasses(facts).empty());
    facts = revealedJedi(50);
    facts.playerCharacter = false;
    EXPECT_TRUE(prestige::offeredClasses(facts).empty());
    facts = revealedJedi(50);
    facts.classes = {ClassType::Scout};
    EXPECT_TRUE(prestige::offeredClasses(facts).empty()); // not a Jedi
    facts = revealedJedi(50);
    facts.classes.push_back(ClassType::JediWatchman);
    EXPECT_TRUE(prestige::offeredClasses(facts).empty()); // already prestige
}

TEST(K2Prestige, grey_feat_and_neutral_surcharge) {
    EXPECT_TRUE(prestige::grantsGreyFeat(50));
    EXPECT_FALSE(prestige::grantsGreyFeat(60));
    EXPECT_FALSE(prestige::grantsGreyFeat(40));
    EXPECT_EQ(1, prestige::greySavingThrowBonus(true, 45));
    EXPECT_EQ(0, prestige::greySavingThrowBonus(true, 70));
    EXPECT_EQ(0, prestige::greySavingThrowBonus(false, 45));
    EXPECT_TRUE(prestige::waivesOppositeAlignmentSurcharge(true, 45));
    EXPECT_FALSE(prestige::waivesOppositeAlignmentSurcharge(false, 45));
    EXPECT_FALSE(prestige::waivesOppositeAlignmentSurcharge(true, 30));
}

TEST(K2Prestige, the_force_point_surcharge_is_waived_for_a_neutral_pc) {
    auto forceAdjust = resource::TwoDA::Builder()
                           .columns({"goodcost", "evilcost"})
                           .row({"1.75", "0.5"})
                           .row({"1.5", "0.7"})
                           .row({"1.5", "0.8"})
                           .row({"1.25", "0.85"})
                           .row({"1.25", "0.9"})
                           .row({"1", "1"})
                           .row({"0.9", "1.25"})
                           .row({"0.85", "1.25"})
                           .row({"0.8", "1.5"})
                           .row({"0.7", "1.5"})
                           .row({"0.5", "1.75"})
                           .build();
    Spell heal;
    heal.forcePoints = 20;
    heal.goodEvil = 'G';
    ForcePowerPayer payer;
    payer.playerCharacter = true;
    payer.goodEvil = 45; // row 4: light powers cost 1.25x
    EXPECT_EQ(25, computeForcePowerCost(heal, payer, forceAdjust.get()));
    payer.waiveOppositeSurcharge = true;
    EXPECT_EQ(20, computeForcePowerCost(heal, payer, forceAdjust.get()));
    // A discount is kept.
    Spell drain;
    drain.forcePoints = 20;
    drain.goodEvil = 'E';
    EXPECT_EQ(18, computeForcePowerCost(drain, payer, forceAdjust.get()));
    // Force Potency / Mastery: +20% on top.
    payer.formMultiplier = forms::forcePointCostMultiplier(forms::kPotency);
    EXPECT_EQ(24, computeForcePowerCost(heal, payer, forceAdjust.get()));
}

TEST(K2Prestige, a_third_class_slot_takes_the_prestige_class) {
    CreatureAttributes attributes;
    // The slot model only compares class pointers; stand-ins do.
    auto *soldier = reinterpret_cast<CreatureClass *>(0x10);
    auto *sentinel = reinterpret_cast<CreatureClass *>(0x20);
    auto *watchman = reinterpret_cast<CreatureClass *>(0x30);
    auto *lord = reinterpret_cast<CreatureClass *>(0x40);
    attributes.addMultiClass(soldier);
    attributes.addMultiClass(sentinel);
    EXPECT_TRUE(attributes.addPrestigeClass(watchman));
    ASSERT_EQ(3u, attributes.classLevels().size());
    EXPECT_EQ(watchman, attributes.classLevels().back().first);
    EXPECT_EQ(0, attributes.classLevels().back().second);
    // Base and Jedi keep positions 1 and 2, which K1's scripts read.
    EXPECT_EQ(sentinel, attributes.classLevels()[1].first);
    // Only one prestige slot, and never a class twice.
    EXPECT_FALSE(attributes.addPrestigeClass(lord));
    EXPECT_FALSE(attributes.addPrestigeClass(watchman));
    // AddMultiClass keeps K2's two-slot rule for scripts: it replaces the last.
    attributes.addMultiClass(lord);
    EXPECT_EQ(3u, attributes.classLevels().size());
    EXPECT_EQ(lord, attributes.classLevels().back().first);
}

// --- Force forms -------------------------------------------------------------

TEST(K2Forms, lightsaber_forms_need_a_lightsaber) {
    EXPECT_TRUE(forms::isInEffect(forms::kShien, forms::kShien, true));
    EXPECT_FALSE(forms::isInEffect(forms::kShien, forms::kShien, false));
    EXPECT_TRUE(forms::isInEffect(forms::kPotency, forms::kPotency, false));
    EXPECT_FALSE(forms::isInEffect(forms::kShien, forms::kAtaru, true));
    EXPECT_EQ(forms::kNoForm, forms::saberFormInEffect(forms::kJuyo, false));
    EXPECT_EQ(forms::kNoForm, forms::saberFormInEffect(forms::kChannel, true));
}

TEST(K2Forms, attack_damage_and_defense) {
    EXPECT_EQ(1, forms::attackModifier(forms::kShiiCho, false));
    EXPECT_EQ(0, forms::attackModifier(forms::kMakashi, false));
    EXPECT_EQ(3, forms::attackModifier(forms::kMakashi, true));
    EXPECT_EQ(2, forms::attackModifier(forms::kShien, false));
    EXPECT_EQ(3, forms::damageModifier(forms::kMakashi));
    EXPECT_EQ(3, forms::defenseModifier(forms::kShiiCho, false));
    EXPECT_EQ(0, forms::defenseModifier(forms::kShiiCho, true));
    EXPECT_EQ(2, forms::defenseModifier(forms::kSoresu, true));
    EXPECT_EQ(-2, forms::defenseModifier(forms::kAtaru, false));
    EXPECT_EQ(3, forms::defenseModifier(forms::kAtaru, true));
    EXPECT_EQ(-5, forms::defenseModifier(forms::kShien, true));
    EXPECT_EQ(1, forms::defenseModifier(forms::kNiman, true));
    EXPECT_EQ(-2, forms::defenseModifier(forms::kJuyo, true));
    EXPECT_EQ(-4, forms::defenseModifier(forms::kJuyo, false));
    EXPECT_EQ(-1, forms::threatRangeModifier(forms::kSoresu));
    EXPECT_EQ(1, forms::threatRangeModifier(forms::kAtaru));
    EXPECT_EQ(1, forms::criticalMultiplierModifier(forms::kShien));
    EXPECT_EQ(4, forms::criticalConfirmationBonus(forms::kJuyo));
    EXPECT_EQ(1, forms::extraAttacks(forms::kJuyo));
}

TEST(K2Forms, saves_costs_and_regeneration) {
    EXPECT_EQ(2, forms::forceSaveModifier(forms::kMakashi, true));
    EXPECT_EQ(0, forms::forceSaveModifier(forms::kMakashi, false));
    EXPECT_EQ(2, forms::forceSaveModifier(forms::kChannel, false));
    EXPECT_EQ(-4, forms::forceSaveModifier(forms::kMastery, false));
    EXPECT_EQ(-2, forms::opponentForceSaveModifier(forms::kMastery));
    EXPECT_FLOAT_EQ(1.2f, forms::forcePointCostMultiplier(forms::kPotency));
    EXPECT_FLOAT_EQ(1.0f, forms::forcePointCostMultiplier(forms::kChannel));
    EXPECT_FLOAT_EQ(0.1f, forms::inCombatForceRegenBase(forms::kNoForm, true, 0.1f, 1.0f));
    EXPECT_FLOAT_EQ(0.3f, forms::inCombatForceRegenBase(forms::kNiman, true, 0.1f, 1.0f));
    EXPECT_FLOAT_EQ(0.1f, forms::inCombatForceRegenBase(forms::kNiman, false, 0.1f, 1.0f));
    EXPECT_FLOAT_EQ(0.6f, forms::inCombatForceRegenBase(forms::kAffinity, false, 0.1f, 1.0f));
    EXPECT_FLOAT_EQ(0.5f, forms::forceRegenBonus(forms::kChannel));
}

TEST(K2Forms, the_form_schedule_follows_k2s_teachers) {
    EXPECT_TRUE(forms::formsDue(ClassType::Scout, 20, 50).empty());
    EXPECT_EQ((std::vector<int> {forms::kShiiCho, forms::kChannel}), forms::formsDue(ClassType::JediGuardian, 1, 50));
    EXPECT_EQ((std::vector<int> {forms::kShiiCho, forms::kChannel, forms::kSoresu, forms::kAtaru, forms::kMakashi,
                                 forms::kShien, forms::kNiman, forms::kJuyo}),
              forms::formsDue(ClassType::JediWeaponMaster, 12, 50));
    // The Consular line learns the dark-side Potency first below 50.
    auto dark = forms::formsDue(ClassType::SithLord, 8, 20);
    auto light = forms::formsDue(ClassType::JediMaster, 8, 80);
    ASSERT_GE(dark.size(), 4u);
    ASSERT_GE(light.size(), 4u);
    EXPECT_EQ(forms::kPotency, dark[3]);
    EXPECT_EQ(forms::kAffinity, light[3]);
    // The Sentinel line ends with Niman, already due at 10.
    auto sentinel = forms::formsDue(ClassType::JediSentinel, 12, 50);
    EXPECT_EQ(forms::kShien, sentinel[3]);
    EXPECT_EQ(7u, sentinel.size());
}

// --- The level-50 table ----------------------------------------------------

namespace {

class TableSet : public resource::ITwoDAs {
public:
    void clear() override {}
    std::shared_ptr<resource::TwoDA> get(const std::string &key) override {
        auto it = tables.find(key);
        return it != tables.end() ? it->second : nullptr;
    }
    std::map<std::string, std::shared_ptr<resource::TwoDA>> tables;
};

// Levels 1..levels at level * (level - 1) * 500 XP, then the unreachable cap.
std::shared_ptr<resource::TwoDA> expTable(int levels) {
    resource::TwoDA::Builder builder;
    builder.columns({"level", "xp"});
    for (int level = 1; level <= levels; ++level) {
        builder.row({std::to_string(level), std::to_string(level * (level - 1) * 500)});
    }
    builder.row({std::to_string(levels + 1), "0xFFFFFFFF"});
    return builder.build();
}

} // namespace

TEST(K2LevelCap, the_merged_exptable_runs_to_level_50) {
    TableSet k1;
    TableSet k2;
    k1.tables["exptable"] = expTable(20);
    k2.tables["exptable"] = expTable(50);
    resource::K2MergedTwoDAs merged(k1, k2);

    // K1 alone: level 20 is the cap.
    EXPECT_EQ(20, levelForExperience(k1, 10000000));
    EXPECT_EQ(std::numeric_limits<int>::max(), experienceForNextLevel(k1, 20));
    // Merged: level 21 at 210,000 XP, and a cap of 50.
    EXPECT_EQ(210000, experienceForNextLevel(merged, 20));
    EXPECT_EQ(21, levelForExperience(merged, 210000));
    EXPECT_EQ(50, levelForExperience(merged, 100000000));
    EXPECT_EQ(std::numeric_limits<int>::max(), experienceForNextLevel(merged, 50));
}

TEST(K2LevelCap, per_level_tables_run_to_level_50) {
    TableSet k1;
    TableSet k2;
    resource::TwoDA::Builder k1Attack;
    k1Attack.columns({"bab"});
    resource::TwoDA::Builder k2Attack;
    k2Attack.columns({"bab"});
    for (int level = 1; level <= 50; ++level) {
        if (level <= 20) {
            k1Attack.row({std::to_string(level)});
        }
        k2Attack.row({std::to_string(level)});
    }
    k1.tables["cls_atk_1"] = k1Attack.build();
    k2.tables["cls_atk_1"] = k2Attack.build();
    resource::K2MergedTwoDAs merged(k1, k2);
    auto table = merged.get("cls_atk_1");
    ASSERT_NE(nullptr, table);
    EXPECT_EQ(50, table->getRowCount());
    EXPECT_EQ(20, table->getInt(19, "bab"));
    EXPECT_EQ(50, table->getInt(49, "bab"));
}

TEST(K2Merge, our_grey_row_follows_the_merged_feats) {
    TableSet k1;
    TableSet k2;
    k1.tables["feat"] = resource::TwoDA::Builder().columns({"label", "name", "icon"}).row({"A", "1", "i_a"}).build();
    k2.tables["feat"] = resource::TwoDA::Builder()
                            .columns({"label", "name", "icon"})
                            .row({"A", "1", "i_a"})
                            .row({"B", "2", "i_b"})
                            .build();
    resource::K2MergedTwoDAs merged(k1, k2);
    auto feats = merged.get("feat");
    ASSERT_EQ(3, feats->getRowCount());
    int grey = merged.ownRowIndex("feat", prestige::kGreyFeatLabel);
    EXPECT_EQ(2, grey);
    EXPECT_EQ(prestige::kGreyFeatLabel, feats->getString(grey, "label"));
    EXPECT_TRUE(resource::isOwnStrRef(feats->getInt(grey, "name")));
    EXPECT_EQ(-1, merged.ownRowIndex("spells", prestige::kGreyFeatLabel));
}

// --- Crafting ------------------------------------------------------------------

TEST(K2Crafting, material_value_and_breakdown_yield) {
    EXPECT_EQ(1, crafting::materialValue(0));
    EXPECT_EQ(1, crafting::materialValue(39));
    EXPECT_EQ(25, crafting::materialValue(500));
    // Repair (or Treat Injury) rank / 20, capped at 1, truncated, at least 1.
    EXPECT_EQ(1, crafting::breakdownYield(25, 0));
    EXPECT_EQ(12, crafting::breakdownYield(25, 10));
    EXPECT_EQ(25, crafting::breakdownYield(25, 20));
    EXPECT_EQ(25, crafting::breakdownYield(25, 40));
}

TEST(K2Crafting, chemical_items_and_unbreakable_items) {
    using crafting::Material;
    EXPECT_EQ(Material::Chemicals, crafting::materialOfBaseItem(55)); // medical equipment
    EXPECT_EQ(Material::Chemicals, crafting::materialOfBaseItem(25)); // fragmentation grenade
    EXPECT_EQ(Material::Chemicals, crafting::materialOfBaseItem(54)); // combat shots
    EXPECT_EQ(Material::Components, crafting::materialOfBaseItem(12)); // blaster pistol
    EXPECT_EQ(Material::Components, crafting::materialOfBaseItem(8)); // lightsaber
    EXPECT_EQ(SkillType::Repair, crafting::breakdownSkill(Material::Components));
    EXPECT_EQ(SkillType::TreatInjury, crafting::breakdownSkill(Material::Chemicals));
    EXPECT_FALSE(crafting::isBreakableBaseItem(57)); // credits
    EXPECT_FALSE(crafting::isBreakableBaseItem(52)); // datapad
    EXPECT_TRUE(crafting::isBreakableBaseItem(12));
}

TEST(K2Crafting, recipes_come_from_k2s_tables) {
    TableSet tables;
    tables.tables["itemcreate"] = resource::TwoDA::Builder()
                                      .columns({"label", "skill", "group", "level", "align", "base_skill", "dunno", "overridetag"})
                                      .row({"u_r_targ_01", "4", "1", "0", "0", "3", "0", ""})
                                      .row({"w_blaste_05", "10", "4", "0", "0", "5", "0", ""})
                                      .build();
    tables.tables["chemicalcreate"] = resource::TwoDA::Builder()
                                          .columns({"label", "skilllevel", "group", "base_skill"})
                                          .row({"g_i_medeqpmnt01", "1", "0", "7"})
                                          .row({"hkpart01", "0", "5", "7"})
                                          .build();
    auto recipes = crafting::loadRecipes(tables);
    // The upgrade part (group 1) and the quest item (group 5) are not offered.
    ASSERT_EQ(2u, recipes.size());
    EXPECT_EQ("w_blaste_05", recipes[0].templateResRef);
    EXPECT_EQ(SkillType::Repair, recipes[0].skill);
    EXPECT_EQ(10, recipes[0].skillRank);
    EXPECT_EQ(crafting::Material::Components, recipes[0].material);
    EXPECT_EQ("g_i_medeqpmnt01", recipes[1].templateResRef);
    EXPECT_EQ(SkillType::TreatInjury, recipes[1].skill);
    EXPECT_EQ(crafting::Material::Chemicals, recipes[1].material);
}

// --- New classes at a level-up (co-op guests) ---------------------------

TEST(K2PrestigeNewClass, an_unlocked_prestige_class_of_the_right_band_is_allowed) {
    using V = prestige::NewClassVerdict;
    EXPECT_EQ(V::Allowed, prestige::checkNewClass(revealedJedi(80), ClassType::JediMaster));
    EXPECT_EQ(V::Allowed, prestige::checkNewClass(revealedJedi(10), ClassType::SithLord));
    EXPECT_EQ(V::Allowed, prestige::checkNewClass(revealedJedi(50), ClassType::JediWatchman));
    EXPECT_EQ(V::Allowed, prestige::checkNewClass(revealedJedi(50), ClassType::SithAssassin)) << "neutral gets all six";
}

TEST(K2PrestigeNewClass, a_locked_prestige_class_is_refused_as_locked) {
    using V = prestige::NewClassVerdict;
    auto notRevealed = revealedJedi(80);
    notRevealed.revealed = false;
    EXPECT_EQ(V::Locked, prestige::checkNewClass(notRevealed, ClassType::JediMaster));
    auto notMerged = revealedJedi(80);
    notMerged.k2Merged = false;
    EXPECT_EQ(V::Locked, prestige::checkNewClass(notMerged, ClassType::JediMaster));
    auto noJedi = revealedJedi(80);
    noJedi.classes = {ClassType::Soldier};
    EXPECT_EQ(V::Locked, prestige::checkNewClass(noJedi, ClassType::JediMaster));
    auto notPc = revealedJedi(80);
    notPc.playerCharacter = false;
    EXPECT_EQ(V::Locked, prestige::checkNewClass(notPc, ClassType::JediMaster));
}

TEST(K2PrestigeNewClass, the_wrong_alignment_band_is_refused_as_alignment) {
    using V = prestige::NewClassVerdict;
    EXPECT_EQ(V::Alignment, prestige::checkNewClass(revealedJedi(80), ClassType::SithLord));
    EXPECT_EQ(V::Alignment, prestige::checkNewClass(revealedJedi(10), ClassType::JediWeaponMaster));
    EXPECT_EQ(V::Alignment, prestige::checkNewClass(revealedJedi(60), ClassType::SithMarauder)) << "60 is light";
    EXPECT_EQ(V::Alignment, prestige::checkNewClass(revealedJedi(40), ClassType::JediMaster)) << "40 is dark";
    // The band at the reveal decides, not the alignment now.
    auto drifted = revealedJedi(10);
    drifted.revealGoodEvil = 80;
    EXPECT_EQ(V::Allowed, prestige::checkNewClass(drifted, ClassType::JediMaster));
    EXPECT_EQ(V::Alignment, prestige::checkNewClass(drifted, ClassType::SithLord));
}

TEST(K2PrestigeNewClass, a_fourth_class_or_a_second_prestige_class_has_no_slot) {
    using V = prestige::NewClassVerdict;
    auto full = revealedJedi(80);
    full.classes = {ClassType::Soldier, ClassType::JediGuardian, ClassType::JediMaster};
    EXPECT_EQ(V::SlotsFull, prestige::checkNewClass(full, ClassType::JediWatchman));
    EXPECT_EQ(V::SlotsFull, prestige::checkNewClass(full, ClassType::Scout));
    auto twoBase = revealedJedi(80);
    twoBase.classes = {ClassType::Soldier, ClassType::Scout};
    EXPECT_EQ(V::SlotsFull, prestige::checkNewClass(twoBase, ClassType::Scoundrel));
    auto prestiged = revealedJedi(80);
    prestiged.classes = {ClassType::JediGuardian, ClassType::JediMaster};
    EXPECT_EQ(V::SlotsFull, prestige::checkNewClass(prestiged, ClassType::Scout)) << "no base class after a prestige class";
}

TEST(K2PrestigeNewClass, a_second_base_class_needs_no_unlock) {
    using V = prestige::NewClassVerdict;
    prestige::Facts plain;
    plain.classes = {ClassType::Soldier};
    EXPECT_EQ(V::Allowed, prestige::checkNewClass(plain, ClassType::Scout));
    EXPECT_EQ(V::Allowed, prestige::checkNewClass(plain, ClassType::JediConsular));
    EXPECT_EQ(V::Invalid, prestige::checkNewClass(plain, ClassType::Soldier)) << "already held";
}

TEST(K2PrestigeNewClass, classes_a_level_up_cannot_take_are_invalid) {
    using V = prestige::NewClassVerdict;
    prestige::Facts plain;
    plain.classes = {ClassType::Soldier};
    for (auto type : {ClassType::CombatDroid, ClassType::ExpertDroid, ClassType::Minion, ClassType::TechSpecialist,
                      ClassType::BountyHunter, ClassType::Invalid, static_cast<ClassType>(99), static_cast<ClassType>(-1)}) {
        EXPECT_EQ(V::Invalid, prestige::checkNewClass(plain, type)) << static_cast<int>(type);
    }
}

TEST(K2Forms, blaster_deflection_and_redirect_shot_follow_k2_rules) {
    EXPECT_EQ(0, forms::blasterDeflectionModifier(forms::kNoForm));
    EXPECT_EQ(0, forms::blasterDeflectionModifier(forms::kShiiCho));
    EXPECT_EQ(0, forms::blasterDeflectionModifier(forms::kNiman));
    EXPECT_EQ(2, forms::blasterDeflectionModifier(forms::kSoresu));
    EXPECT_EQ(2, forms::blasterDeflectionModifier(forms::kShien));
    EXPECT_EQ(-2, forms::blasterDeflectionModifier(forms::kMakashi));
    EXPECT_EQ(-2, forms::blasterDeflectionModifier(forms::kAtaru));
    EXPECT_EQ(-2, forms::blasterDeflectionModifier(forms::kJuyo));
    EXPECT_EQ(0, forms::blasterDeflectionModifier(forms::kPotency));

    // Shien always redirects deflected blaster bolts regardless of margin.
    EXPECT_TRUE(forms::redirectsBlasterBolts(forms::kShien, 0));
    EXPECT_TRUE(forms::redirectsBlasterBolts(forms::kShien, -3));
    // Soresu redirects with margin >= 3; other saber forms require margin >= 6.
    EXPECT_FALSE(forms::redirectsBlasterBolts(forms::kSoresu, 2));
    EXPECT_TRUE(forms::redirectsBlasterBolts(forms::kSoresu, 3));
    EXPECT_FALSE(forms::redirectsBlasterBolts(forms::kShiiCho, 5));
    EXPECT_TRUE(forms::redirectsBlasterBolts(forms::kShiiCho, 6));
    // Non-saber Force forms or no form never passively redirect blaster bolts.
    EXPECT_FALSE(forms::redirectsBlasterBolts(forms::kNoForm, 20));
    EXPECT_FALSE(forms::redirectsBlasterBolts(forms::kPotency, 20));
}

TEST(K2Forms, force_potency_and_mastery_k1_scaling_and_negative_bounds) {
    EXPECT_FLOAT_EQ(1.0f, forms::forcePowerDamageMultiplier(forms::kNoForm));
    EXPECT_FLOAT_EQ(1.0f, forms::forcePowerDamageMultiplier(forms::kChannel));
    EXPECT_FLOAT_EQ(1.0f, forms::forcePowerDamageMultiplier(forms::kAffinity));
    EXPECT_FLOAT_EQ(1.30f, forms::forcePowerDamageMultiplier(forms::kPotency));
    EXPECT_FLOAT_EQ(1.30f, forms::forcePowerDamageMultiplier(forms::kMastery));

    EXPECT_FLOAT_EQ(1.0f, forms::forceBuffDurationMultiplier(forms::kNoForm));
    EXPECT_FLOAT_EQ(1.0f, forms::forceBuffDurationMultiplier(forms::kPotency));
    EXPECT_FLOAT_EQ(2.0f, forms::forceBuffDurationMultiplier(forms::kMastery));

    EXPECT_TRUE(resource::isK2ScriptName("k2:k_sp1_generic"));
    EXPECT_FALSE(resource::isK2ScriptName("k_sp1_generic"));
}

TEST(K2Forms, progress_nibble_form_names_and_enemy_ai_selection) {
    EXPECT_EQ(0, forms::encodeProgressForm(forms::kNoForm));
    EXPECT_EQ(forms::kNoForm, forms::decodeProgressForm(0));
    for (int f = forms::kShiiCho; f <= forms::kMastery; ++f) {
        const int enc = forms::encodeProgressForm(f);
        EXPECT_GE(enc, 1);
        EXPECT_LE(enc, 11);
        EXPECT_EQ(f, forms::decodeProgressForm(static_cast<uint8_t>(enc)));
    }
    // Invalid / out-of-range nibbles must decode safely to kNoForm.
    EXPECT_EQ(forms::kNoForm, forms::decodeProgressForm(12));
    EXPECT_EQ(forms::kNoForm, forms::decodeProgressForm(15));

    EXPECT_EQ(forms::kNoForm, forms::formFromName("none"));
    EXPECT_EQ(forms::kNoForm, forms::formFromName("0"));
    EXPECT_EQ(forms::kShien, forms::formFromName("SHIEN"));
    EXPECT_EQ(forms::kShiiCho, forms::formFromName("shii-cho"));
    EXPECT_EQ(forms::kMastery, forms::formFromName("force_mastery"));
    EXPECT_EQ(forms::kJuyo, forms::formFromName("264"));
    EXPECT_EQ(-1, forms::formFromName("invalid_form"));
    EXPECT_EQ(-1, forms::formFromName("999"));

    forms::EnemyFormContext ranged;
    ranged.wieldsLightsaber = true;
    ranged.underRangedFire = true;
    EXPECT_EQ(forms::kShien, forms::chooseEnemyForm(ranged));

    forms::EnemyFormContext duel;
    duel.wieldsLightsaber = true;
    duel.targetWieldsLightsaber = true;
    EXPECT_EQ(forms::kMakashi, forms::chooseEnemyForm(duel));

    forms::EnemyFormContext lowHp;
    lowHp.wieldsLightsaber = true;
    lowHp.hpFrac = 0.30f;
    EXPECT_EQ(forms::kJuyo, forms::chooseEnemyForm(lowHp));

    forms::EnemyFormContext casterOnly;
    casterOnly.wieldsLightsaber = false;
    casterOnly.castingOffensiveForce = true;
    EXPECT_EQ(forms::kMastery, forms::chooseEnemyForm(casterOnly));

    forms::EnemyFormContext restricted;
    restricted.wieldsLightsaber = true;
    restricted.underRangedFire = true;
    restricted.knownMask = static_cast<uint16_t>(1u << (forms::kSoresu - forms::kShiiCho));
    EXPECT_EQ(forms::kSoresu, forms::chooseEnemyForm(restricted));
}

TEST(K2Forms, standalone_forms_injects_258_to_268_without_k2_merge) {
    struct StubTwoDAs : public resource::ITwoDAs {
        void clear() override {}
        std::shared_ptr<resource::TwoDA> get(const std::string &key) override {
            return key == "spells" ? base : nullptr;
        }
        std::shared_ptr<resource::TwoDA> base;
    } k1;

    resource::TwoDA::Builder b;
    b.columns({"label", "name", "spelldesc", "iconresref", "usertype", "forcepoints", "pips", "prerequisites", "hostilesetting", "conjtime", "casttime"});
    for (int i = 0; i < 140; ++i) {
        b.row({"SPELL_" + std::to_string(i), std::to_string(i), std::to_string(i), "", "1", "10", "1", "****", "0", "0", "0"});
    }
    k1.base = b.build();

    resource::StandaloneFormsTwoDAs standalone(k1);
    auto spells = standalone.get("spells");
    ASSERT_NE(nullptr, spells);
    EXPECT_EQ(resource::ownSpellEndRow(), spells->getRowCount());
    EXPECT_EQ("FORCE_FORM_I_SHII_CHO", spells->getString(forms::kShiiCho, "label"));
    EXPECT_EQ("FORCE_FORM_MASTERY", spells->getString(forms::kMastery, "label"));
    for (int f = forms::kShiiCho; f <= forms::kMastery; ++f) {
        EXPECT_EQ(forms::kFormUserType, spells->getInt(f, "usertype"));
        EXPECT_TRUE(resource::isOwnStrRef(spells->getInt(f, "name", -1)));
        EXPECT_TRUE(resource::isOwnStrRef(spells->getInt(f, "spelldesc", -1)));
    }
    EXPECT_EQ("SW_TACTICAL_ROLL", spells->getString(tactical_abilities::kTacticalRoll, "label"));
    EXPECT_EQ("SW_VOID_DRAIN", spells->getString(tactical_abilities::kVoidDrain, "label"));
    for (int a = tactical_abilities::kFirstAbility; a <= tactical_abilities::kLastAbility; ++a) {
        EXPECT_EQ(1, spells->getInt(a, "usertype"));
        EXPECT_TRUE(resource::isOwnStrRef(spells->getInt(a, "name", -1)));
        EXPECT_TRUE(resource::isOwnStrRef(spells->getInt(a, "spelldesc", -1)));
    }
    for (int a = tactical_abilities::kFirstCombat6Ability; a <= tactical_abilities::kLastCombat6Ability; ++a) {
        EXPECT_EQ(1, spells->getInt(a, "usertype"));
        EXPECT_TRUE(resource::isOwnStrRef(spells->getInt(a, "name", -1)));
        EXPECT_TRUE(resource::isOwnStrRef(spells->getInt(a, "spelldesc", -1)));
    }
}

TEST(K2Forms, kotor2_table_gets_wave2_rows_and_keeps_its_own_forms) {
    // #275: a KotOR II world must know powers 300..311, or it refuses a
    // character who learned one. Its own rows, forms included, stay as they are.
    struct StubTwoDAs : public resource::ITwoDAs {
        void clear() override {}
        std::shared_ptr<resource::TwoDA> get(const std::string &key) override {
            return key == "spells" ? base : nullptr;
        }
        std::shared_ptr<resource::TwoDA> base;
    } k2;

    resource::TwoDA::Builder b;
    b.columns({"label", "name", "spelldesc", "iconresref", "usertype", "forcepoints", "pips", "prerequisites", "hostilesetting", "conjtime", "casttime"});
    for (int i = 0; i < 282; ++i) {
        b.row({"K2_SPELL_" + std::to_string(i), std::to_string(i), std::to_string(i), "", "1", "10", "1", "****", "0", "0", "0"});
    }
    k2.base = b.build();

    resource::StandaloneFormsTwoDAs wrapped(k2);
    auto spells = wrapped.get("spells");
    ASSERT_NE(nullptr, spells);
    EXPECT_EQ(resource::ownSpellEndRow(), spells->getRowCount());
    for (int row : {0, forms::kShiiCho, forms::kMastery, 281}) {
        EXPECT_EQ("K2_SPELL_" + std::to_string(row), spells->getString(row, "label"));
        EXPECT_EQ(row, spells->getInt(row, "name", -1));
    }
    EXPECT_EQ("SW_TACTICAL_ROLL", spells->getString(tactical_abilities::kTacticalRoll, "label"));
    EXPECT_EQ("SW_VOID_DRAIN", spells->getString(tactical_abilities::kVoidDrain, "label"));
    for (int a = tactical_abilities::kFirstAbility; a <= tactical_abilities::kLastAbility; ++a) {
        EXPECT_TRUE(resource::isOwnStrRef(spells->getInt(a, "name", -1)));
    }
    for (int a = tactical_abilities::kFirstCombat6Ability; a <= tactical_abilities::kLastCombat6Ability; ++a) {
        EXPECT_TRUE(resource::isOwnStrRef(spells->getInt(a, "name", -1)));
    }
}

TEST(K2Forms, merged_k1_and_k2_tables_share_exact_own_spell_row_indices) {
    struct MapTwoDAs : public resource::ITwoDAs {
        void clear() override {}
        std::shared_ptr<resource::TwoDA> get(const std::string &key) override {
            auto it = tables.find(key);
            return it != tables.end() ? it->second : nullptr;
        }
        std::map<std::string, std::shared_ptr<resource::TwoDA>> tables;
    } k1Only, k2Only;

    std::vector<std::string> cols {
        "label", "name", "spelldesc", "iconresref", "usertype", "category",
        "forcepoints", "pips", "prerequisites", "hostilesetting", "conjtime", "casttime"};
    resource::TwoDA::Builder b1;
    b1.columns(cols);
    for (int i = 0; i < 140; ++i) {
        b1.row({"SPELL_" + std::to_string(i), std::to_string(i), std::to_string(i), "", "1", "0x1101", "10", "1", "****", "0", "0", "0"});
    }
    k1Only.tables["spells"] = b1.build();

    resource::TwoDA::Builder b2;
    b2.columns(cols);
    for (int i = 0; i < 282; ++i) {
        std::string pfx = i < 140 ? "SPELL_" : "K2_SPELL_";
        b2.row({pfx + std::to_string(i), std::to_string(i), std::to_string(i), "", "1", "0x1101", "10", "1", "****", "0", "0", "0"});
    }
    k2Only.tables["spells"] = b2.build();

    resource::K2MergedTwoDAs merged(k1Only, k2Only);
    resource::StandaloneFormsTwoDAs standaloneK1(k1Only);
    resource::StandaloneFormsTwoDAs standaloneK2(k2Only);

    auto mSpells = merged.get("spells");
    auto s1Spells = standaloneK1.get("spells");
    auto s2Spells = standaloneK2.get("spells");
    ASSERT_NE(nullptr, mSpells);
    ASSERT_NE(nullptr, s1Spells);
    ASSERT_NE(nullptr, s2Spells);
    EXPECT_EQ(resource::ownSpellEndRow(), mSpells->getRowCount());
    EXPECT_EQ(resource::ownSpellEndRow(), s1Spells->getRowCount());
    EXPECT_EQ(resource::ownSpellEndRow(), s2Spells->getRowCount());

    for (const auto &def : resource::ownSpellRegistry()) {
        EXPECT_EQ(def.rowId, merged.ownRowIndex("spells", def.label));
        EXPECT_EQ(def.label, mSpells->getString(def.rowId, "label"));
        EXPECT_EQ(def.label, s1Spells->getString(def.rowId, "label"));
        EXPECT_EQ(def.label, s2Spells->getString(def.rowId, "label"));
    }

    // COMBAT-6 class improvement spell rows 341..343 stay aligned across merged/K1/K2 tables.
    for (int row : {341, 342, 343}) {
        EXPECT_EQ(1, mSpells->getInt(row, "usertype"));
        EXPECT_EQ(1, s1Spells->getInt(row, "usertype"));
        EXPECT_EQ(1, s2Spells->getInt(row, "usertype"));
        EXPECT_TRUE(resource::isOwnStrRef(mSpells->getInt(row, "name", -1)));
        EXPECT_TRUE(resource::isOwnStrRef(mSpells->getInt(row, "spelldesc", -1)));
    }
    EXPECT_EQ("SW_STEADY_AIM", mSpells->getString(341, "label"));
    EXPECT_EQ("SW_CHANNEL_FORCE_POINTS", mSpells->getString(342, "label"));
    EXPECT_EQ("SW_SECOND_WIND", mSpells->getString(343, "label"));
    EXPECT_EQ("0x1801", mSpells->getString(341, "category"));
    EXPECT_EQ("0x1801", mSpells->getString(342, "category"));
    EXPECT_EQ("0x1401", mSpells->getString(343, "category"));
    EXPECT_EQ("0x1801", s1Spells->getString(341, "category"));
    EXPECT_EQ("0x1801", s1Spells->getString(342, "category"));
    EXPECT_EQ("0x1401", s1Spells->getString(343, "category"));
    EXPECT_EQ("0x1801", s2Spells->getString(341, "category"));
    EXPECT_EQ("0x1801", s2Spells->getString(342, "category"));
    EXPECT_EQ("0x1401", s2Spells->getString(343, "category"));
    EXPECT_EQ(0, mSpells->getInt(341, "conjtime"));
    EXPECT_EQ(0, mSpells->getInt(341, "casttime"));
    EXPECT_EQ(0, mSpells->getInt(342, "conjtime"));
    EXPECT_EQ(0, mSpells->getInt(342, "casttime"));
    EXPECT_EQ(400, mSpells->getInt(343, "conjtime"));
    EXPECT_EQ(1000, mSpells->getInt(343, "casttime"));

    // COMBAT-3 maneuver feats 300..309 sync identically across merged/K1/K2 tables while keeping K2M_GREY intact.
    std::vector<std::string> featCols {
        "label", "name", "description", "icon", "constant", "allclassescanuse",
        "sol_list", "jgd_list", "jcn_list", "prereqfeat1", "prereqfeat2", "mincharlevel", "toolscategories", "pips"};
    {
        resource::TwoDA::Builder f1;
        f1.columns(featCols);
        for (int i = 0; i < 95; ++i) {
            f1.row({"FEAT_" + std::to_string(i), "0", "0", "", "FEAT_" + std::to_string(i), "1", "-1", "-1", "-1", "****", "****", "1", "1", "1"});
        }
        k1Only.tables["feat"] = f1.build();
        resource::TwoDA::Builder f2;
        f2.columns(featCols);
        for (int i = 0; i < 140; ++i) {
            f2.row({"FEAT_" + std::to_string(i), "0", "0", "", "FEAT_" + std::to_string(i), "1", "-1", "-1", "-1", "****", "****", "1", "1", "1"});
        }
        k2Only.tables["feat"] = f2.build();
    }
    auto mFeats = merged.get("feat");
    auto s1Feats = standaloneK1.get("feat");
    auto s2Feats = standaloneK2.get("feat");
    ASSERT_NE(nullptr, mFeats);
    ASSERT_NE(nullptr, s1Feats);
    ASSERT_NE(nullptr, s2Feats);
    EXPECT_EQ(resource::ownFeatEndRow(), mFeats->getRowCount());
    EXPECT_EQ(resource::ownFeatEndRow(), s1Feats->getRowCount());
    EXPECT_EQ(resource::ownFeatEndRow(), s2Feats->getRowCount());
    int greyRow = merged.ownRowIndex("feat", "K2M_GREY");
    EXPECT_GE(greyRow, 0);
    EXPECT_LT(greyRow, resource::kOwnFeatStartRow);
    for (const auto &def : resource::ownFeatRegistry()) {
        EXPECT_EQ(def.rowId, merged.ownRowIndex("feat", def.label));
        EXPECT_EQ(def.label, mFeats->getString(def.rowId, "label"));
        EXPECT_EQ(def.label, s1Feats->getString(def.rowId, "label"));
        EXPECT_EQ(def.label, s2Feats->getString(def.rowId, "label"));
        if (def.rowId >= resource::kOwnFeatForce3StartRow &&
            def.rowId < resource::kOwnFeatForce3StartRow + 7) {
            EXPECT_EQ("", mFeats->getString(def.rowId, "sol_list"));
            EXPECT_EQ("1", mFeats->getString(def.rowId, "jgd_list"));
        } else if (def.rowId >= resource::kOwnFeatForce4StartRow &&
                   def.rowId < resource::kOwnFeatForce4StartRow + 8) {
            EXPECT_EQ("", mFeats->getString(def.rowId, "sol_list"));
            EXPECT_EQ("1", mFeats->getString(def.rowId, "jcn_list"));
        } else if (def.rowId >= resource::kOwnFeatProg1StartRow &&
                   def.rowId < resource::kOwnFeatProg1StartRow + 3) {
            EXPECT_EQ("", mFeats->getString(def.rowId, "sol_list"));
        } else {
            EXPECT_EQ("1", mFeats->getString(def.rowId, "sol_list"));
        }
        EXPECT_EQ(def.allClassesCanUse, mFeats->getString(def.rowId, "allclassescanuse"));
    }
}

// --- Wave 2 tactical combat & Force abilities (COMBAT-1 / FORCE-1) ----------

namespace {

bool hasAbility(const std::vector<int> &list, int id) {
    return std::find(list.begin(), list.end(), id) != list.end();
}

} // namespace

TEST(Wave2Abilities, unlocks_by_archetype_level_and_alignment_gate) {
    struct StubStrings : public resource::IStrings {
        std::string getText(int) override { return ""; }
        std::string getSound(int) override { return ""; }
    } strings;

    struct StubTwoDAs : public resource::ITwoDAs {
        void clear() override {}
        std::shared_ptr<resource::TwoDA> get(const std::string &key) override {
            if (key == "classes") {
                return classes;
            }
            if (key == "skills") {
                return skills;
            }
            if (key == "save") {
                return save;
            }
            if (key == "attack") {
                return attack;
            }
            if (key == "feat") {
                return feat;
            }
            return nullptr;
        }
        std::shared_ptr<resource::TwoDA> classes;
        std::shared_ptr<resource::TwoDA> skills;
        std::shared_ptr<resource::TwoDA> save;
        std::shared_ptr<resource::TwoDA> attack;
        std::shared_ptr<resource::TwoDA> feat;
    } twoDas;

    {
        resource::TwoDA::Builder b;
        b.columns({"name", "description", "hitdie", "skillpointbase", "str", "dex", "con", "int", "wis", "cha",
                   "primaryabil", "skillstable", "savingthrowtable", "attackbonustable", "featstable", "featgain",
                   "spellgaintable", "forcedie", "spellcaster"});
        b.row({"1", "2", "10", "2", "16", "14", "14", "10", "12", "10", "STR", "sol", "save", "attack", "sol", "", "", "0", "0"});
        b.row({"1", "2", "8", "4", "12", "14", "12", "12", "12", "12", "DEX", "sol", "save", "attack", "sol", "", "", "0", "0"});
        b.row({"1", "2", "6", "6", "10", "16", "10", "14", "12", "14", "DEX", "sol", "save", "attack", "sol", "", "", "0", "0"});
        b.row({"1", "2", "10", "2", "14", "14", "14", "10", "14", "12", "STR", "sol", "save", "attack", "sol", "", "", "4", "1"});
        twoDas.classes = b.build();
    }
    {
        resource::TwoDA::Builder b;
        b.columns({"label"});
        twoDas.skills = b.build();
        twoDas.feat = b.build();
    }
    {
        resource::TwoDA::Builder b;
        b.columns({"level", "fortsave", "refsave", "willsave"});
        b.row({"1", "0", "0", "0"});
        twoDas.save = b.build();
    }
    {
        resource::TwoDA::Builder b;
        b.columns({"bab"});
        b.row({"0"});
        twoDas.attack = b.build();
    }

    Classes classes(strings, twoDas);
    auto soldier = classes.get(ClassType::Soldier);
    auto guardian = classes.get(ClassType::JediGuardian);
    ASSERT_NE(nullptr, soldier);
    ASSERT_NE(nullptr, guardian);

    {
        CreatureAttributes lv1Soldier;
        lv1Soldier.addClassLevels(soldier.get(), 1);
        auto due = tactical_abilities::abilitiesDue(lv1Soldier, 50);
        EXPECT_TRUE(hasAbility(due, tactical_abilities::kTacticalRoll));
        EXPECT_FALSE(hasAbility(due, tactical_abilities::kSuppressingFire));
        EXPECT_FALSE(hasAbility(due, tactical_abilities::kForcePull));
    }
    {
        CreatureAttributes lv4Soldier;
        lv4Soldier.addClassLevels(soldier.get(), 4);
        auto due = tactical_abilities::abilitiesDue(lv4Soldier, 50);
        EXPECT_TRUE(hasAbility(due, tactical_abilities::kTacticalRoll));
        EXPECT_TRUE(hasAbility(due, tactical_abilities::kSuppressingFire));
        EXPECT_TRUE(hasAbility(due, tactical_abilities::kSunderingStrike));
        EXPECT_TRUE(hasAbility(due, tactical_abilities::kTauntRally));
        EXPECT_FALSE(hasAbility(due, tactical_abilities::kForcePull));
        EXPECT_FALSE(hasAbility(due, tactical_abilities::kForceLightsabers));
    }
    {
        CreatureAttributes lv20Guardian;
        lv20Guardian.addClassLevels(guardian.get(), 20);
        auto due = tactical_abilities::abilitiesDue(lv20Guardian, 20);
        EXPECT_TRUE(hasAbility(due, tactical_abilities::kForcePull));
        EXPECT_TRUE(hasAbility(due, tactical_abilities::kBattleStrike));
        EXPECT_TRUE(hasAbility(due, tactical_abilities::kTutaminis));
        EXPECT_TRUE(hasAbility(due, tactical_abilities::kForceStep));
        EXPECT_TRUE(hasAbility(due, tactical_abilities::kForceRepulse));
        EXPECT_FALSE(hasAbility(due, tactical_abilities::kForceLightsabers));
        EXPECT_FALSE(hasAbility(due, tactical_abilities::kDarkRegenerate));
        EXPECT_FALSE(hasAbility(due, tactical_abilities::kVoidDrain));
    }
    {
        CreatureAttributes lv38Guardian;
        lv38Guardian.addClassLevels(guardian.get(), 38);
        auto lightDue = tactical_abilities::abilitiesDue(lv38Guardian, 75);
        EXPECT_TRUE(hasAbility(lightDue, tactical_abilities::kForceLightsabers));
        EXPECT_FALSE(hasAbility(lightDue, tactical_abilities::kDarkRegenerate));
        EXPECT_FALSE(hasAbility(lightDue, tactical_abilities::kVoidDrain));

        auto darkDue = tactical_abilities::abilitiesDue(lv38Guardian, 30);
        EXPECT_TRUE(hasAbility(darkDue, tactical_abilities::kDarkRegenerate));
    }
    {
        CreatureAttributes lv45Dark;
        lv45Dark.addClassLevels(guardian.get(), 45);
        auto due = tactical_abilities::abilitiesDue(lv45Dark, 25);
        EXPECT_TRUE(hasAbility(due, tactical_abilities::kForceLightsabers));
        EXPECT_TRUE(hasAbility(due, tactical_abilities::kDarkRegenerate));
        EXPECT_TRUE(hasAbility(due, tactical_abilities::kVoidDrain));
    }
}

TEST(Wave2Abilities, tutaminis_absorption_refund_and_physical_rejection) {
    EXPECT_TRUE(tactical_abilities::isTutaminisDamageFlags(static_cast<int>(DamageType::Blaster)));
    EXPECT_TRUE(tactical_abilities::isTutaminisDamageFlags(static_cast<int>(DamageType::Electrical)));
    EXPECT_TRUE(tactical_abilities::isTutaminisDamageFlags(static_cast<int>(DamageType::DarkSide)));
    EXPECT_TRUE(tactical_abilities::isTutaminisDamageFlags(static_cast<int>(DamageType::Universal)));
    EXPECT_FALSE(tactical_abilities::isTutaminisDamageFlags(static_cast<int>(DamageType::Slashing)));
    EXPECT_FALSE(tactical_abilities::isTutaminisDamageFlags(static_cast<int>(DamageType::Piercing)));
    EXPECT_FALSE(tactical_abilities::isTutaminisDamageFlags(static_cast<int>(DamageType::Bludgeoning)));

    auto [prevented, fp] = tactical_abilities::computeTutaminisAbsorption(100, 50, 80, 100);
    EXPECT_EQ(65, prevented);
    EXPECT_EQ(20, fp); // min(round(65 * 0.5) = 33, budget = 50, headroom = 20)

    auto [prev2, fp2] = tactical_abilities::computeTutaminisAbsorption(100, 7, 10, 100);
    EXPECT_EQ(65, prev2);
    EXPECT_EQ(7, fp2); // budget caps FP refund strictly
}

TEST(Wave2Abilities, boss_taunt_diminishing_returns_and_non_boss) {
    EXPECT_FLOAT_EQ(6.0f, tactical_abilities::computeBossTauntDuration(false, 0));
    EXPECT_FLOAT_EQ(6.0f, tactical_abilities::computeBossTauntDuration(false, 2));
    EXPECT_FLOAT_EQ(4.0f, tactical_abilities::computeBossTauntDuration(true, 0));
    EXPECT_FLOAT_EQ(2.0f, tactical_abilities::computeBossTauntDuration(true, 1));
    EXPECT_FLOAT_EQ(0.0f, tactical_abilities::computeBossTauntDuration(true, 2));
}

TEST(Wave2Abilities, tactical_roll_keymap_default_and_remap) {
    Keymap keymap;
    EXPECT_EQ(input::KeyCode::LeftAlt, keymap.keyFor(KeyAction::TacticalRoll));
    EXPECT_TRUE(keyActionInfo(KeyAction::TacticalRoll).remappable);
    auto trans = keymap.translate(input::KeyCode::LeftAlt);
    ASSERT_TRUE(trans.dispatch.has_value());
    EXPECT_EQ(KeyAction::TacticalRoll, *trans.dispatch);

    keymap.bind(KeyAction::TacticalRoll, input::KeyCode::V);
    EXPECT_EQ(input::KeyCode::V, keymap.keyFor(KeyAction::TacticalRoll));
    EXPECT_EQ(KeyAction::TacticalRoll, *keymap.translate(input::KeyCode::V).dispatch);
}

TEST(Forms2ActionBar, known_forms_lists_every_known_form_in_spells_order) {
    // FORMS-2: action-bar slot 0 lists these after the personal Force powers.
    CreatureAttributes attrs;
    EXPECT_TRUE(forms::knownForms(attrs).empty()); // no forms known: nothing extra in slot 0

    attrs.addSpell(static_cast<SpellType>(forms::kAffinity));
    attrs.addSpell(static_cast<SpellType>(forms::kShiiCho));
    attrs.addSpell(static_cast<SpellType>(forms::kChannel));
    attrs.addSpell(static_cast<SpellType>(forms::kSoresu));
    attrs.addSpell(static_cast<SpellType>(23)); // a plain Force power is not a form
    // Saber forms are listed whether or not a lightsaber is equipped.
    EXPECT_EQ((std::vector<int> {forms::kShiiCho, forms::kSoresu, forms::kChannel, forms::kAffinity}),
              forms::knownForms(attrs));
    EXPECT_FALSE(forms::shortFormName(forms::kMakashi).empty());
}

TEST(Forms2ActionBar, retired_form_hotkeys_saved_in_settings_are_ignored) {
    // FORMS-2 retired FormPrev/FormNext (F2/F3). A settings file saved before
    // then still loads, other bindings in it apply, and F2/F3 stay unbound.
    UserSettings settings;
    settings.set("key.FormPrev", "F2");
    settings.set("key.FormNext", "F3");
    settings.set("key.Quests", "F7");
    Keymap loaded;
    loaded.applySettings(settings);
    EXPECT_EQ(input::KeyCode::F7, loaded.keyFor(KeyAction::Quests));
    EXPECT_FALSE(loaded.actionFor(input::KeyCode::F2).has_value());
    EXPECT_FALSE(loaded.actionFor(input::KeyCode::F3).has_value());
}

TEST(Wave3Hotbar, hotbar_keymap_defaults_and_settings_round_trip) {
    Keymap keymap;
    // FORMS-2: forms are chosen from the action bar; F2/F3 do nothing by default.
    EXPECT_FALSE(keymap.actionFor(input::KeyCode::F2).has_value());
    EXPECT_FALSE(keymap.actionFor(input::KeyCode::F3).has_value());
    EXPECT_EQ(input::KeyCode::Backquote, keymap.keyFor(KeyAction::QuickWheel));
    EXPECT_EQ(KeyAction::QuickWheel, *keymap.translate(input::KeyCode::Backquote).dispatch);

    UserSettings settings;
    keymap.bind(KeyAction::QuickWheel, input::KeyCode::G);
    keymap.storeSettings(settings);
    Keymap reloaded;
    reloaded.applySettings(settings);
    EXPECT_EQ(input::KeyCode::G, reloaded.keyFor(KeyAction::QuickWheel));
}

TEST(Wave3Hotbar, quick_wheel_pins_persist_per_character_and_octant_math_works) {
    QuickWheelState wheel;
    wheel.pinSlot(0, "g_i_medeqpmnt01");
    wheel.pinSlot(3, "g_i_adrnaline001");
    wheel.pinSlot(7, "g_w_fraggren01");

    UserSettings settings;
    wheel.saveForCharacter(settings, "Aria Vance");
    EXPECT_EQ("g_i_medeqpmnt01", settings.get(QuickWheelState::characterSettingsKeyPrefix("Aria Vance") + "0").value_or(""));

    QuickWheelState other;
    other.loadForCharacter(settings, "Kael Sol");
    EXPECT_TRUE(other.isLoadedFor("Kael Sol"));
    EXPECT_TRUE(other.pins()[0].empty());

    QuickWheelState restored;
    restored.loadForCharacter(settings, "Aria Vance");
    EXPECT_TRUE(restored.isLoadedFor("Aria Vance"));
    EXPECT_EQ("g_i_medeqpmnt01", restored.pins()[0]);
    EXPECT_EQ("g_i_adrnaline001", restored.pins()[3]);
    EXPECT_EQ("g_w_fraggren01", restored.pins()[7]);

    restored.open({640.0f, 360.0f});
    EXPECT_EQ(-1, restored.updateSelectionFromCursor({645.0f, 365.0f})); // within 28px deadzone
    EXPECT_EQ(0, restored.updateSelectionFromCursor({640.0f, 260.0f}));  // 12 o'clock (-Y)
    EXPECT_EQ(2, restored.updateSelectionFromCursor({760.0f, 360.0f}));  // 3 o'clock (+X)
    EXPECT_EQ(4, restored.updateSelectionFromCursor({640.0f, 480.0f}));  // 6 o'clock (+Y)
    EXPECT_EQ(6, restored.updateSelectionFromCursor({520.0f, 360.0f}));  // 9 o'clock (-X)

    restored.setSelectedSlot(7);
    EXPECT_EQ(0, restored.stepSelection(+1));
    EXPECT_EQ(7, restored.stepSelection(-1));
    restored.close();
    EXPECT_FALSE(restored.isOpen());
}

TEST(Wave3Combat4, abilities_due_and_style_class_level_helpers) {
    struct StubStrings : public resource::IStrings {
        std::string getText(int) override { return ""; }
        std::string getSound(int) override { return ""; }
    } strings;

    struct StubTwoDAs : public resource::ITwoDAs {
        void clear() override {}
        std::shared_ptr<resource::TwoDA> get(const std::string &key) override {
            if (key == "classes") return classes;
            if (key == "skills") return empty;
            if (key == "save") return save;
            if (key == "attack") return attack;
            if (key == "feat") return empty;
            return nullptr;
        }
        std::shared_ptr<resource::TwoDA> classes;
        std::shared_ptr<resource::TwoDA> empty;
        std::shared_ptr<resource::TwoDA> save;
        std::shared_ptr<resource::TwoDA> attack;
    } twoDas;

    {
        resource::TwoDA::Builder b;
        b.columns({"name", "description", "hitdie", "skillpointbase", "str", "dex", "con", "int", "wis", "cha",
                   "primaryabil", "skillstable", "savingthrowtable", "attackbonustable", "featstable", "featgain",
                   "spellgaintable", "forcedie", "spellcaster"});
        for (int i = 0; i <= static_cast<int>(ClassType::Commando); ++i) {
            b.row({"1", "2", "10", "2", "14", "14", "12", "10", "10", "10", "STR", "sol", "save", "attack", "sol", "", "", "0", "0"});
        }
        twoDas.classes = b.build();
    }
    {
        resource::TwoDA::Builder b;
        b.columns({"label"});
        twoDas.empty = b.build();
    }
    {
        resource::TwoDA::Builder b;
        b.columns({"level", "fortsave", "refsave", "willsave"});
        b.row({"1", "0", "0", "0"});
        twoDas.save = b.build();
    }
    {
        resource::TwoDA::Builder b;
        b.columns({"bab"});
        b.row({"0"});
        twoDas.attack = b.build();
    }

    Classes classes(strings, twoDas);
    auto soldier = classes.get(ClassType::Soldier);
    auto scout = classes.get(ClassType::Scout);
    auto scoundrel = classes.get(ClassType::Scoundrel);
    auto guardian = classes.get(ClassType::JediGuardian);
    auto commando = classes.get(ClassType::Commando);
    ASSERT_TRUE(soldier && scout && scoundrel && guardian && commando);

    EXPECT_EQ(1, tactical_abilities::fightingStyleMinClassLevel(ClassType::Soldier));
    EXPECT_EQ(1, tactical_abilities::fightingStyleMinClassLevel(ClassType::Commando));
    EXPECT_EQ(2, tactical_abilities::fightingStyleMinClassLevel(ClassType::Scout));
    EXPECT_EQ(2, tactical_abilities::fightingStyleMinClassLevel(ClassType::JediGuardian));
    EXPECT_EQ(0, tactical_abilities::fightingStyleMinClassLevel(ClassType::Scoundrel));
    EXPECT_EQ(0, tactical_abilities::fightingStyleMinClassLevel(ClassType::JediConsular));

    EXPECT_EQ(tactical_abilities::kDuelistFeint, tactical_abilities::abilityFromName("duelist_feint"));
    EXPECT_EQ(tactical_abilities::kDuelistFeint, tactical_abilities::abilityFromName("feint"));
    EXPECT_EQ(tactical_abilities::kDefenseMark, tactical_abilities::abilityFromName("defense_mark"));
    EXPECT_EQ(tactical_abilities::kEquilibriumMark, tactical_abilities::abilityFromName("equilibrium_mark"));
    EXPECT_STREQ("Duelist Feint", tactical_abilities::abilityName(tactical_abilities::kDuelistFeint));
    EXPECT_STREQ("Defense Mark", tactical_abilities::abilityName(tactical_abilities::kDefenseMark));
    EXPECT_STREQ("Equilibrium Mark", tactical_abilities::abilityName(tactical_abilities::kEquilibriumMark));
    EXPECT_FLOAT_EQ(3.0f, tactical_abilities::cooldownSeconds(tactical_abilities::kDuelistFeint));
    EXPECT_FLOAT_EQ(0.0f, tactical_abilities::cooldownSeconds(tactical_abilities::kDefenseMark));
    EXPECT_FLOAT_EQ(0.0f, tactical_abilities::cooldownSeconds(tactical_abilities::kEquilibriumMark));

    CreatureAttributes attrs;
    attrs.addClassLevels(soldier.get(), 1);
    EXPECT_FALSE(tactical_abilities::hasAnyFightingStyle(attrs));
    EXPECT_EQ(2, tactical_abilities::fightingStyleClassLevel(attrs, ClassType::Soldier));
    EXPECT_EQ(2, tactical_abilities::fightingStyleClassLevel(attrs, ClassType::Commando));
    EXPECT_EQ(1, tactical_abilities::fightingStyleClassLevel(attrs, ClassType::Scout));
    EXPECT_EQ(1, tactical_abilities::fightingStyleClassLevel(attrs, ClassType::JediGuardian));
    EXPECT_EQ(0, tactical_abilities::fightingStyleClassLevel(attrs, ClassType::Scoundrel));

    auto dueNone = tactical_abilities::abilitiesDue(attrs, 50);
    EXPECT_FALSE(hasAbility(dueNone, tactical_abilities::kDuelistFeint));
    EXPECT_FALSE(hasAbility(dueNone, tactical_abilities::kDefenseMark));
    EXPECT_FALSE(hasAbility(dueNone, tactical_abilities::kEquilibriumMark));

    attrs.addFeat(static_cast<FeatType>(tactical_abilities::kFeatStyleDuelist));
    EXPECT_TRUE(tactical_abilities::hasAnyFightingStyle(attrs));
    EXPECT_TRUE(hasAbility(tactical_abilities::abilitiesDue(attrs, 50), tactical_abilities::kDuelistFeint));
    attrs.addFeat(static_cast<FeatType>(tactical_abilities::kFeatStyleDefense));
    EXPECT_TRUE(hasAbility(tactical_abilities::abilitiesDue(attrs, 50), tactical_abilities::kDefenseMark));
    attrs.addFeat(static_cast<FeatType>(tactical_abilities::kFeatStyleEquilibrium));
    EXPECT_TRUE(hasAbility(tactical_abilities::abilitiesDue(attrs, 50), tactical_abilities::kEquilibriumMark));
}

TEST(K2Forms, force2_powers_class_level_gates_and_costs) {
    EXPECT_EQ(tactical_abilities::kRescue, tactical_abilities::abilityFromName("rescue"));
    EXPECT_EQ(tactical_abilities::kShareLife, tactical_abilities::abilityFromName("share_life"));
    EXPECT_EQ(tactical_abilities::kSenseShatterpoint, tactical_abilities::abilityFromName("sense_shatterpoint"));
    EXPECT_EQ(tactical_abilities::kRevealShatterpoint, tactical_abilities::abilityFromName("reveal_shatterpoint"));
    EXPECT_EQ(tactical_abilities::kBeaconOfHope, tactical_abilities::abilityFromName("beacon_of_hope"));
    EXPECT_STREQ("Rescue", tactical_abilities::abilityName(tactical_abilities::kRescue));
    EXPECT_STREQ("Share Life", tactical_abilities::abilityName(tactical_abilities::kShareLife));
    EXPECT_STREQ("Sense Shatterpoint", tactical_abilities::abilityName(tactical_abilities::kSenseShatterpoint));
    EXPECT_STREQ("Reveal Shatterpoint", tactical_abilities::abilityName(tactical_abilities::kRevealShatterpoint));
    EXPECT_STREQ("Beacon of Hope", tactical_abilities::abilityName(tactical_abilities::kBeaconOfHope));
    EXPECT_TRUE(tactical_abilities::isForceAbility(tactical_abilities::kRescue));
    EXPECT_TRUE(tactical_abilities::isForceAbility(tactical_abilities::kBeaconOfHope));
    EXPECT_TRUE(tactical_abilities::isForce2Spell(tactical_abilities::kShareLife));
    EXPECT_FALSE(tactical_abilities::isForce2Spell(tactical_abilities::kEquilibriumMark));
    EXPECT_FLOAT_EQ(8.5f, tactical_abilities::customAbilityCastRange(tactical_abilities::kRescue, 10.0f));
    EXPECT_FLOAT_EQ(8.5f, tactical_abilities::customAbilityCastRange(tactical_abilities::kShareLife, 10.0f));
    EXPECT_FLOAT_EQ(8.5f, tactical_abilities::customAbilityCastRange(tactical_abilities::kSenseShatterpoint, 10.0f));
    EXPECT_FLOAT_EQ(17.5f, tactical_abilities::customAbilityCastRange(tactical_abilities::kRevealShatterpoint, 28.0f));
    EXPECT_FLOAT_EQ(0.0f, tactical_abilities::customAbilityCastRange(tactical_abilities::kBeaconOfHope, 0.0f));

    // Verify vanilla power picker gates across Consular (3/5/9), Sentinel (3/6/11), Guardian (5/9/17).
    testing::NiceMock<resource::MockStrings> strings;
    ON_CALL(strings, getText(testing::_)).WillByDefault(testing::Invoke([](int s) { return std::to_string(s); }));
    struct MapTwoDAs : public resource::ITwoDAs {
        void clear() override {}
        std::shared_ptr<resource::TwoDA> get(const std::string &key) override {
            auto it = tables.find(key);
            return it != tables.end() ? it->second : nullptr;
        }
        std::map<std::string, std::shared_ptr<resource::TwoDA>> tables;
    } twoDas;
    {
        resource::TwoDA::Builder b;
        b.columns({"name", "description", "hitdie", "skillpointbase", "str", "dex", "con", "int", "wis", "cha",
                   "primaryabil", "skillstable", "savingthrowtable", "attackbonustable", "featstable", "featgain",
                   "spellgaintable", "forcedie", "spellcaster", "armorclasscolumn"});
        for (int i = 0; i <= static_cast<int>(ClassType::Commando); ++i) {
            bool isForce = (i >= static_cast<int>(ClassType::JediGuardian) && i <= static_cast<int>(ClassType::JediSentinel)) ||
                           (i >= static_cast<int>(ClassType::JediWeaponMaster) && i <= static_cast<int>(ClassType::SithAssassin));
            std::string caster = isForce ? "1" : "0";
            b.row({"1", "2", "10", "2", "12", "12", "12", "12", "12", "12", "WIS", "sol", "save", "attack", "sol", "", "", "8", caster, "SOL"});
        }
        twoDas.tables["classes"] = b.build();
    }
    {
        resource::TwoDA::Builder b;
        b.columns({"level", "fortsave", "refsave", "willsave"});
        b.row({"1", "0", "0", "0"});
        twoDas.tables["save"] = b.build();
    }
    {
        resource::TwoDA::Builder b;
        b.columns({"bab"});
        b.row({"0"});
        twoDas.tables["attack"] = b.build();
    }
    {
        resource::TwoDA::Builder b;
        b.columns({"SOL"});
        b.row({"0"});
        twoDas.tables["acbonus"] = b.build();
    }
    {
        resource::TwoDA::Builder b;
        b.columns({"label"});
        std::shared_ptr<resource::TwoDA> empty = b.build();
        twoDas.tables["skills"] = empty;
        twoDas.tables["feat"] = empty;
    }
    {
        resource::TwoDA::Builder b;
        b.columns({"label", "name", "spelldesc", "iconresref", "usertype", "category", "forcepoints", "pips",
                   "prerequisites", "hostilesetting", "range", "conjtime", "casttime",
                   "goodevil", "guardian", "consular", "sentinel", "weapmstr", "jedimaster", "watchman", "marauder", "sithlord", "assassin"});
        for (int i = 0; i < 140; ++i) {
            b.row({"VAN_" + std::to_string(i), "0", "0", "", "-1", "0", "0", "1", "****", "0", "P", "0", "0",
                   "-", "-1", "-1", "-1", "-1", "-1", "-1", "-1", "-1", "-1"});
        }
        twoDas.tables["spells"] = b.build();
    }
    resource::StandaloneFormsTwoDAs standalone(twoDas);
    Classes classes(strings, twoDas);
    testing::NiceMock<resource::MockTextures> textures;
    testing::NiceMock<resource::MockAudioClips> audioClips;
    testing::NiceMock<resource::MockModels> models;
    Spells spells(textures, audioClips, models, strings, standalone);
    spells.init();

    auto guardian = classes.get(ClassType::JediGuardian);
    auto consular = classes.get(ClassType::JediConsular);
    auto sentinel = classes.get(ClassType::JediSentinel);
    auto master = classes.get(ClassType::JediMaster);
    ASSERT_TRUE(guardian && consular && sentinel && master);

    CreatureAttributes conAttrs;
    conAttrs.addClassLevels(consular.get(), 1); // levelling to 2: locked for Rescue (needs 3)
    EXPECT_FALSE(spells.isLevelUpCandidate(static_cast<SpellType>(tactical_abilities::kRescue), conAttrs, *consular, {}));
    conAttrs.addClassLevels(consular.get(), 1); // levelling to 3: Rescue & Sense unlocked
    EXPECT_TRUE(spells.isLevelUpCandidate(static_cast<SpellType>(tactical_abilities::kRescue), conAttrs, *consular, {}));
    EXPECT_TRUE(spells.isLevelUpCandidate(static_cast<SpellType>(tactical_abilities::kSenseShatterpoint), conAttrs, *consular, {}));
    EXPECT_FALSE(spells.isLevelUpCandidate(static_cast<SpellType>(tactical_abilities::kShareLife), conAttrs, *consular, {}));
    conAttrs.addClassLevels(consular.get(), 2); // levelling to 5: Share Life & Beacon unlocked
    EXPECT_TRUE(spells.isLevelUpCandidate(static_cast<SpellType>(tactical_abilities::kShareLife), conAttrs, *consular, {}));
    EXPECT_TRUE(spells.isLevelUpCandidate(static_cast<SpellType>(tactical_abilities::kBeaconOfHope), conAttrs, *consular, {}));
    EXPECT_FALSE(spells.isLevelUpCandidate(static_cast<SpellType>(tactical_abilities::kRevealShatterpoint), conAttrs, *consular, {}));
    conAttrs.addClassLevels(consular.get(), 4); // levelling to 9: Reveal Shatterpoint unlocked
    EXPECT_TRUE(spells.isLevelUpCandidate(static_cast<SpellType>(tactical_abilities::kRevealShatterpoint), conAttrs, *consular, {}));
    // Auto-abilities (300..326) must remain absent from power picker and FORCE-2 excluded from abilitiesDue.
    EXPECT_FALSE(spells.isLevelUpCandidate(static_cast<SpellType>(tactical_abilities::kForcePull), conAttrs, *consular, {}));
    EXPECT_FALSE(hasAbility(tactical_abilities::abilitiesDue(conAttrs, 50), tactical_abilities::kRescue));

    CreatureAttributes senAttrs;
    senAttrs.addClassLevels(sentinel.get(), 4); // levelling to 5: Rescue OK, Share Life needs 6
    EXPECT_TRUE(spells.isLevelUpCandidate(static_cast<SpellType>(tactical_abilities::kRescue), senAttrs, *sentinel, {}));
    EXPECT_FALSE(spells.isLevelUpCandidate(static_cast<SpellType>(tactical_abilities::kShareLife), senAttrs, *sentinel, {}));
    senAttrs.addClassLevels(sentinel.get(), 1); // levelling to 6: Share Life OK
    EXPECT_TRUE(spells.isLevelUpCandidate(static_cast<SpellType>(tactical_abilities::kShareLife), senAttrs, *sentinel, {}));
    senAttrs.addClassLevels(sentinel.get(), 5); // levelling to 11: Reveal Shatterpoint OK
    EXPECT_TRUE(spells.isLevelUpCandidate(static_cast<SpellType>(tactical_abilities::kRevealShatterpoint), senAttrs, *sentinel, {}));

    CreatureAttributes grdAttrs;
    grdAttrs.addClassLevels(guardian.get(), 4); // levelling to 5: Rescue OK
    EXPECT_TRUE(spells.isLevelUpCandidate(static_cast<SpellType>(tactical_abilities::kRescue), grdAttrs, *guardian, {}));
    EXPECT_FALSE(spells.isLevelUpCandidate(static_cast<SpellType>(tactical_abilities::kShareLife), grdAttrs, *guardian, {}));
    grdAttrs.addClassLevels(guardian.get(), 11); // levelling to 16: Reveal needs 17
    EXPECT_FALSE(spells.isLevelUpCandidate(static_cast<SpellType>(tactical_abilities::kRevealShatterpoint), grdAttrs, *guardian, {}));
    grdAttrs.addClassLevels(guardian.get(), 1); // levelling to 17: Reveal OK
    EXPECT_TRUE(spells.isLevelUpCandidate(static_cast<SpellType>(tactical_abilities::kRevealShatterpoint), grdAttrs, *guardian, {}));

    CreatureAttributes mstAttrs;
    mstAttrs.addClassLevels(master.get(), 8); // Jedi Master inherits Consular requirement (9)
    EXPECT_TRUE(spells.isLevelUpCandidate(static_cast<SpellType>(tactical_abilities::kRevealShatterpoint), mstAttrs, *master, {}));

    // Check Force point costs & opposite-alignment surcharge (Share Life & Beacon are Light 'G').
    resource::TwoDA::Builder fa;
    fa.columns({"goodcost", "evilcost"});
    for (int r = 0; r <= 10; ++r) {
        fa.row({r <= 3 ? "2.0" : "1.0", r >= 7 ? "2.0" : "1.0"});
    }
    auto forceAdjust = fa.build();
    ForcePowerPayer darkPayer {true, 10, 0, false, 1.0f};
    ForcePowerPayer lightPayer {true, 90, 0, false, 1.0f};
    EXPECT_EQ(15, computeForcePowerCost(*spells.get(static_cast<SpellType>(tactical_abilities::kRescue)), darkPayer, forceAdjust.get()));
    EXPECT_EQ(15, computeForcePowerCost(*spells.get(static_cast<SpellType>(tactical_abilities::kSenseShatterpoint)), darkPayer, forceAdjust.get()));
    EXPECT_EQ(30, computeForcePowerCost(*spells.get(static_cast<SpellType>(tactical_abilities::kRevealShatterpoint)), darkPayer, forceAdjust.get()));
    EXPECT_EQ(20, computeForcePowerCost(*spells.get(static_cast<SpellType>(tactical_abilities::kShareLife)), lightPayer, forceAdjust.get()));
    EXPECT_EQ(40, computeForcePowerCost(*spells.get(static_cast<SpellType>(tactical_abilities::kShareLife)), darkPayer, forceAdjust.get()));
    EXPECT_EQ(40, computeForcePowerCost(*spells.get(static_cast<SpellType>(tactical_abilities::kBeaconOfHope)), darkPayer, forceAdjust.get()));
}

TEST(K2Forms, force3_guardian_aura_feat_gates_and_guard_grant) {
    testing::NiceMock<resource::MockStrings> strings;
    testing::NiceMock<resource::MockTwoDAs> twoDas;
    testing::NiceMock<resource::MockResources> resources;
    std::vector<std::shared_ptr<resource::TwoDA>> keep;
    auto makeTable = [&](std::vector<std::string> cols, std::vector<std::vector<std::string>> rows) {
        resource::TwoDA::Builder b;
        b.columns(std::move(cols));
        for (auto &r : rows) {
            b.row(std::move(r));
        }
        auto t = std::shared_ptr<resource::TwoDA>(b.build());
        keep.push_back(t);
        return t;
    };

    std::vector<std::vector<std::string>> clsRows;
    for (int i = 0; i <= static_cast<int>(ClassType::Commando); ++i) {
        clsRows.push_back({"1", "2", "10", "2", "14", "12", "12", "10", "10", "10",
                           "STR", "sol", "save", "attack", "jgd", "jgd", "", "4", "0", "SOL"});
    }
    auto classes2da = makeTable(
        {"name", "description", "hitdie", "skillpointbase", "str", "dex", "con", "int", "wis", "cha",
         "primaryabil", "skillstable", "savingthrowtable", "attackbonustable", "featstable", "featgain",
         "spellgaintable", "forcedie", "spellcaster", "armorclasscolumn"},
        clsRows);
    auto skills = makeTable({"sol_class", "sol_reco"}, {{"1", "1"}});
    auto save = makeTable({"level", "fortsave", "refsave", "willsave"}, {{"1", "2", "2", "2"}});
    auto attack = makeTable({"bab"}, {{"1"}});
    auto acbonus = makeTable({"sol"}, {{"0"}});
    auto featgain = makeTable({"level", "sol_reg", "jgd_reg"}, {{"1", "1", "1"}});

    std::vector<std::string> featCols {
        "label", "name", "description", "icon", "constant", "allclassescanuse",
        "sol_list", "sct_list", "scd_list", "jgd_list", "prereqfeat1", "prereqfeat2",
        "mincharlevel", "toolscategories", "pips", "usetype", "spellid"};
    std::vector<resource::TwoDA::Row> featRows;
    for (int i = 0; i < 60; ++i) {
        featRows.push_back(resource::TwoDA::newRow(
            std::to_string(i),
            {"FEAT_" + std::to_string(i), "0", "0", "", "", "1", "1", "1", "1", "1", "****", "****", "1", "1", "1", "-1", "****"}));
    }
    resource::appendOwnFeatRows(featCols, featRows);
    auto feat2da = std::make_shared<resource::TwoDA>(featCols, std::move(featRows));
    keep.push_back(feat2da);

    ON_CALL(strings, getText(testing::_)).WillByDefault(testing::Return("Force3Test"));
    ON_CALL(twoDas, get(testing::_)).WillByDefault(testing::Invoke([&](const std::string &res) -> std::shared_ptr<resource::TwoDA> {
        if (res == "classes") return classes2da;
        if (res == "skills") return skills;
        if (res == "save") return save;
        if (res == "attack") return attack;
        if (res == "acbonus") return acbonus;
        if (res == "featgain") return featgain;
        if (res == "feat") return feat2da;
        return nullptr;
    }));

    Classes classes(strings, twoDas);
    graphics::GraphicsOptions gfxOpts;
    resource::Textures textures(gfxOpts, resources);
    resource::Strings emptyStrings;
    Feats feats(textures, emptyStrings, twoDas);
    feats.init();

    auto guardian = classes.get(ClassType::JediGuardian);
    auto weapMstr = classes.get(ClassType::JediWeaponMaster);
    auto marauder = classes.get(ClassType::SithMarauder);
    auto consular = classes.get(ClassType::JediConsular);
    auto soldier = classes.get(ClassType::Soldier);
    ASSERT_TRUE(guardian && weapMstr && marauder && consular && soldier);

    const FeatType vigor = static_cast<FeatType>(tactical_abilities::kFeatAuraVigor);
    const FeatType prot = static_cast<FeatType>(tactical_abilities::kFeatAuraProtection);
    const FeatType warding = static_cast<FeatType>(tactical_abilities::kFeatAuraWarding);
    const FeatType pres = static_cast<FeatType>(tactical_abilities::kFeatAuraPresence);

    // Non-Guardian classes never unlock Guardian Auras even at high level.
    CreatureAttributes conAttrs;
    conAttrs.addClassLevels(consular.get(), 10);
    EXPECT_FALSE(feats.isLevelUpCandidate(vigor, conAttrs, *consular));
    CreatureAttributes solAttrs;
    solAttrs.addClassLevels(soldier.get(), 10);
    EXPECT_FALSE(feats.isLevelUpCandidate(vigor, solAttrs, *soldier));

    // Guardian line unlocks 1 aura at 3, 2 at 10, 3 at 18, including Weapon Master & Sith Marauder.
    CreatureAttributes grd;
    grd.addClassLevels(guardian.get(), 1); // levelling to Guardian 2 -> still locked
    EXPECT_FALSE(feats.isLevelUpCandidate(vigor, grd, *guardian));
    grd.addClassLevels(guardian.get(), 1); // levelling to Guardian 3 -> 1st aura unlocked
    EXPECT_TRUE(feats.isLevelUpCandidate(vigor, grd, *guardian));
    grd.addClassLevels(guardian.get(), 1);
    grd.addFeat(vigor); // owns 1 at Guardian 3..9 -> 2nd locked until 10
    EXPECT_FALSE(feats.isLevelUpCandidate(prot, grd, *guardian));

    // Add 6 Sith Marauder levels (3 Guardian + 6 Marauder = 9, levelling Marauder -> 10!)
    grd.addClassLevels(marauder.get(), 6);
    EXPECT_TRUE(feats.isLevelUpCandidate(prot, grd, *marauder));
    grd.addFeat(prot);
    // Owns 2; levelling Weapon Master 7 -> total Guardian-line 17 (still max 2), then 8 -> 18 (unlocks 3rd!)
    grd.addClassLevels(weapMstr.get(), 7);
    EXPECT_FALSE(feats.isLevelUpCandidate(warding, grd, *weapMstr));
    grd.addClassLevels(weapMstr.get(), 1); // levelling to 18th Guardian-line level -> 3rd unlocked
    EXPECT_TRUE(feats.isLevelUpCandidate(warding, grd, *weapMstr));
    grd.addFeat(warding);
    EXPECT_FALSE(feats.isLevelUpCandidate(pres, grd, *weapMstr));

    // Only Aura of Protection grants instant Guardian Guard (332) in abilitiesDue.
    CreatureAttributes noProt;
    noProt.addClassLevels(guardian.get(), 4);
    noProt.addFeat(vigor);
    EXPECT_FALSE(hasAbility(tactical_abilities::abilitiesDue(noProt, 50), tactical_abilities::kGuardianGuard));
    EXPECT_TRUE(hasAbility(tactical_abilities::abilitiesDue(grd, 50), tactical_abilities::kGuardianGuard));
}
