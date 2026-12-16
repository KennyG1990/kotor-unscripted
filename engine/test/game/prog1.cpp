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
#include "../fixtures/game.h"
#include "../fixtures/gui.h"
#include "../fixtures/resource.h"

#include "reone/game/attack.h"
#include "reone/game/autolevel.h"
#include "reone/game/combat.h"
#include "reone/game/coopprogress.h"
#include "reone/game/d20/attributes.h"
#include "reone/game/d20/class.h"
#include "reone/game/d20/classes.h"
#include "reone/game/d20/feats.h"
#include "reone/game/d20/spells.h"
#include "reone/game/d20/sw5erules.h"
#include "reone/game/d20/tacticalabilities.h"
#include "reone/game/effect/abilityincrease.h"
#include "reone/game/effect/acincrease.h"
#include "reone/game/effect/bonusfeat.h"
#include "reone/game/effect/heal.h"
#include "reone/game/effect/knockdown.h"
#include "reone/game/effect/visual.h"
#include "reone/game/game.h"
#include "reone/game/gui/chargen/abilities.h"
#include "reone/game/gui/chargen/feats.h"
#include "reone/game/object/area.h"
#include "reone/game/object/creature.h"
#include "reone/game/object/item.h"
#include "reone/game/object/module.h"
#include "reone/game/party.h"
#include "reone/game/reputes.h"
#include "reone/graphics/options.h"
#include "reone/resource/2da.h"
#include "reone/resource/gff.h"
#include "reone/resource/k2merge.h"
#include "reone/resource/provider/textures.h"
#include "reone/resource/strings.h"
#include "reone/scene/collision.h"
#include "reone/system/randomutil.h"

#include <algorithm>
#include <map>
#include <memory>
#include <set>
#include <string>
#include <vector>

using namespace reone;
using namespace reone::game;
using namespace reone::resource;
using namespace testing;

namespace {

constexpr int kBaseStealthUnit = 0;
constexpr int kBaseOneHandSword = 1;
constexpr int kBaseTinySword = 2;
constexpr int kBaseStunBaton = 3;
constexpr int kBaseLargeSword = 4;
constexpr int kBaseDoubleSword = 5;
constexpr int kBaseBlasterPistol = 6;
constexpr int kBasePlainBelt = 7;

constexpr int kRegularFeat = 10;

struct Prog1Env {
    std::vector<std::shared_ptr<TwoDA>> keepAlive;
    std::unique_ptr<Classes> classes;
    std::unique_ptr<Textures> textures;
    std::unique_ptr<Strings> emptyStrings;
    std::unique_ptr<Feats> feats;
    std::shared_ptr<TwoDA> feat2da;
    std::shared_ptr<TwoDA> baseitems2da;
};

class Prog1TestFixture : public Test {
protected:
    void SetUp() override {
        _engine.init();
        installTables();
        _game = std::make_unique<Game>(GameID::KotOR, std::filesystem::path {}, _engine.options(), _engine.services(), _console);
        _game->initLocalServices();
        ON_CALL(_engine.sceneModule().graphs(), get(_)).WillByDefault(ReturnRef(_sceneGraph));
        _area = _game->newArea();
        TestGameModule::setActiveModuleArea(*_game, _area);

        auto isHostile = [](Faction f) {
            return f == Faction::Hostile1 || f == Faction::Hostile2;
        };
        ON_CALL(_engine.gameModule().reputes(), getIsEnemy(An<const Creature &>(), An<const Creature &>()))
            .WillByDefault(Invoke([isHostile](const Creature &a, const Creature &b) {
                return isHostile(a.faction()) != isHostile(b.faction());
            }));
    }

    void installTables() {
        auto makeTable = [&](std::vector<std::string> cols, std::vector<std::vector<std::string>> rows) {
            TwoDA::Builder b;
            b.columns(std::move(cols));
            for (auto &r : rows) {
                b.row(std::move(r));
            }
            auto t = std::shared_ptr<TwoDA>(b.build());
            _env.keepAlive.push_back(t);
            return t;
        };

        std::vector<std::vector<std::string>> clsRows;
        for (int i = 0; i <= static_cast<int>(ClassType::Commando); ++i) {
            const bool isForce =
                (i >= static_cast<int>(ClassType::JediGuardian) && i <= static_cast<int>(ClassType::JediSentinel)) ||
                (i >= static_cast<int>(ClassType::JediWeaponMaster) && i <= static_cast<int>(ClassType::SithAssassin));
            const std::string fc = "sol";
            clsRows.push_back({"1", "2", "10", "4", "10", "10", "10", "10", "10", "10",
                               fc, "cls_st_soldier", "cls_atk_1", fc, fc, "",
                               isForce ? "8" : "0", isForce ? "1" : "0", "SOL"});
        }
        auto classes2da = makeTable(
            {"name", "description", "hitdie", "skillpointbase", "str", "dex", "con", "int", "wis", "cha",
             "skillstable", "savingthrowtable", "attackbonustable", "featstable", "featgain", "spellgaintable",
             "forcedie", "spellcaster", "armorclasscolumn"},
            clsRows);

        // Retail K1-length (20-row) tables to also verify Lv 21..50 clamping.
        std::vector<std::vector<std::string>> atkRows, stRows, acRows, fgRows;
        for (int lv = 1; lv <= 20; ++lv) {
            atkRows.push_back({std::to_string(lv)});
            stRows.push_back({std::to_string(lv), std::to_string(2 + lv / 2), std::to_string(lv / 3), std::to_string(lv / 3)});
            acRows.push_back({"0", "0", "0"});
            fgRows.push_back({std::to_string(lv), lv == 18 || lv == 20 ? "0" : "1", "1", "1"});
        }
        auto atk = makeTable({"bab"}, atkRows);
        auto save = makeTable({"level", "fortsave", "refsave", "willsave"}, stRows);
        auto acbonus = makeTable({"sol", "scd", "sct"}, acRows);
        auto featgain = makeTable({"level", "sol_reg", "sct_reg", "scd_reg"}, fgRows);
        auto skills = makeTable({"sol_class", "sct_class", "scd_class", "sol_reco", "sct_reco", "scd_reco"},
                                std::vector<std::vector<std::string>>(8, {"1", "1", "1", "1", "-1", "-1"}));

        std::vector<std::string> featCols {
            "label", "name", "description", "icon", "constant", "allclassescanuse",
            "sol_list", "scd_list", "sct_list", "jgd_list", "jcn_list", "jsn_list",
            "sol_granted", "scd_granted", "sct_granted",
            "prereqfeat1", "prereqfeat2", "mincharlevel", "toolscategories", "pips", "usetype", "spellid",
            "minstr", "mindex", "minint", "minwis"};
        std::vector<TwoDA::Row> featRows;
        for (int i = 0; i < 130; ++i) {
            featRows.push_back(TwoDA::newRow(
                std::to_string(i),
                {"FEAT_" + std::to_string(i), std::to_string(1000 + i), std::to_string(2000 + i),
                 "", "", "1", "1", "1", "1", "1", "1", "1",
                 "-1", "-1", "-1", "****", "****", "1", "1", "1", "-1", "****",
                 "****", "****", "****", "****"}));
        }
        appendOwnFeatRows(featCols, featRows);
        _env.feat2da = std::make_shared<TwoDA>(featCols, std::move(featRows));
        _env.keepAlive.push_back(_env.feat2da);

        std::vector<std::vector<std::string>> baseItemRows(kBasePlainBelt + 1);
        baseItemRows[kBaseStealthUnit] = {"Stealth_Unit", "44", "0", "0", "0", "0", "0", "0x20400", "I_Belt", "0", "0", "0", "-1", "", "1", "-1"};
        baseItemRows[kBaseOneHandSword] = {"Short_Sword", "3", "1.5", "2", "1", "4", "1", "48", "w_medswrd", "1", "1", "2", "-1", "", "3", "-1"};
        baseItemRows[kBaseTinySword] = {"Dagger", "3", "1.5", "2", "1", "4", "1", "48", "w_tinyswrd", "1", "1", "2", "-1", "", "1", "-1"};
        baseItemRows[kBaseStunBaton] = {"Stun_Baton", "1", "1.5", "2", "1", "4", "1", "48", "w_stunbtn", "1", "1", "1", "-1", "", "2", "-1"};
        baseItemRows[kBaseLargeSword] = {"Long_Sword_2H", "3", "1.5", "2", "1", "4", "1", "16", "w_lrgswrd", "1", "1", "2", "-1", "", "4", "-1"};
        baseItemRows[kBaseDoubleSword] = {"Double_Sword", "3", "1.5", "2", "1", "4", "1", "16", "w_dblswrd", "1", "1", "3", "-1", "", "4", "-1"};
        baseItemRows[kBaseBlasterPistol] = {"Blaster_Pistol", "20", "23", "2", "1", "8", "1", "48", "w_blstrpstl", "1", "4", "4", "-1", "", "2", "-1"};
        baseItemRows[kBasePlainBelt] = {"Belt", "21", "0", "0", "0", "0", "0", "0x00400", "I_Belt", "0", "0", "0", "-1", "", "1", "-1"};
        _env.baseitems2da = makeTable(
            {"label", "itemtype", "maxattackrange", "crithitmult", "critthreat", "damageflags", "dietoroll",
             "equipableslots", "itemclass", "numdice", "weapontype", "weaponwield",
             "ammunitiontype", "bodyvar", "weaponsize", "reqfeat0"},
            baseItemRows);

        ON_CALL(_engine.resourceModule().twoDas(), get(_)).WillByDefault(Invoke([=](const std::string &res) -> std::shared_ptr<TwoDA> {
            if (res == "classes") return classes2da;
            if (res == "cls_atk_1") return atk;
            if (res == "cls_st_soldier") return save;
            if (res == "acbonus") return acbonus;
            if (res == "featgain") return featgain;
            if (res == "skills") return skills;
            if (res == "feat") return _env.feat2da;
            if (res == "baseitems") return _env.baseitems2da;
            return nullptr;
        }));
        ON_CALL(_engine.resourceModule().strings(), getText(_)).WillByDefault(Invoke([](int s) {
            return s >= 0 ? ("str_" + std::to_string(s)) : std::string();
        }));

        _env.classes = std::make_unique<Classes>(_engine.resourceModule().strings(), _engine.resourceModule().twoDas());
        auto *clsPtr = _env.classes.get();
        ON_CALL(_engine.gameModule().classes(), get(_)).WillByDefault(Invoke([clsPtr](ClassType t) {
            return clsPtr->get(t);
        }));

        _env.textures = std::make_unique<Textures>(_engine.options().graphics, _engine.resourceModule().services().resources);
        _env.emptyStrings = std::make_unique<Strings>();
        _env.feats = std::make_unique<Feats>(*_env.textures, *_env.emptyStrings, _engine.resourceModule().twoDas());
        _env.feats->init();

        auto *featsPtr = _env.feats.get();
        ON_CALL(_engine.gameModule().feats(), get(_)).WillByDefault(Invoke([featsPtr](FeatType ft) {
            return featsPtr->get(ft);
        }));
        ON_CALL(_engine.gameModule().feats(), getLevelUpChoiceCount(_, _))
            .WillByDefault(Invoke([featsPtr](const CreatureAttributes &a, const CreatureClass &c) {
                return featsPtr->getLevelUpChoiceCount(a, c);
            }));
        ON_CALL(_engine.gameModule().feats(), isLevelUpCandidate(_, _, _))
            .WillByDefault(Invoke([featsPtr](FeatType ft, const CreatureAttributes &a, const CreatureClass &c) {
                return featsPtr->isLevelUpCandidate(ft, a, c);
            }));
        ON_CALL(_engine.gameModule().feats(), getLevelUpCandidates(_, _))
            .WillByDefault(Invoke([featsPtr](const CreatureAttributes &a, const CreatureClass &c) {
                return featsPtr->getLevelUpCandidates(a, c);
            }));
        ON_CALL(_engine.gameModule().feats(), getLevelUpDisplayEntries(_, _))
            .WillByDefault(Invoke([featsPtr](const CreatureAttributes &a, const CreatureClass &c) {
                return featsPtr->getLevelUpDisplayEntries(a, c);
            }));
    }

    std::shared_ptr<Item> makeItem(const std::string &tag, int baseItem) {
        auto gff = Gff::Builder()
                       .field(Gff::Field::newCExoString("Tag", tag))
                       .field(Gff::Field::newInt("BaseItem", baseItem))
                       .field(Gff::Field::newWord("StackSize", 1))
                       .build();
        auto item = _game->newItem();
        item->deserialize(*gff, SerializedIdentityContext::templateResource());
        return item;
    }

    std::shared_ptr<Creature> makeCreature(
        const std::string &tag,
        ClassType cls,
        int level,
        const glm::vec3 &pos = glm::vec3(0.0f),
        Faction faction = Faction::Player) {
        auto c = _game->newCreature();
        c->setTag(tag);
        c->setName(tag);
        c->setSize(CreatureSize::Medium);
        c->setPosition(pos);
        c->setFaction(faction);
        c->setMaxHitPoints(500);
        c->setCurrentHitPoints(500);
        auto clazz = _env.classes->get(cls);
        c->attributes().addClassLevels(clazz.get(), level);
        c->attributes().setAbilityScore(Ability::Strength, 10);
        c->attributes().setAbilityScore(Ability::Dexterity, 10);
        c->attributes().setAbilityScore(Ability::Constitution, 10);
        c->attributes().setAbilityScore(Ability::Intelligence, 10);
        c->attributes().setAbilityScore(Ability::Wisdom, 10);
        c->attributes().setAbilityScore(Ability::Charisma, 10);
        _area->add(c);
        return c;
    }

    TestEngine _engine;
    StubConsole _console;
    NiceMock<scene::MockSceneGraph> _sceneGraph;
    Prog1Env _env;
    std::unique_ptr<Game> _game;
    std::shared_ptr<Area> _area;
};

} // namespace

TEST_F(Prog1TestFixture, k2merge_prog1_rows_and_plain_k1_standalone_mode) {
    // Plain K1 table (without K2 merge) wrapped via StandaloneFormsTwoDAs gets rows 341..349 identically.
    struct StubTwoDAs : public ITwoDAs {
        void clear() override {}
        std::shared_ptr<TwoDA> get(const std::string &key) override {
            return key == "feat" ? base : nullptr;
        }
        std::shared_ptr<TwoDA> base;
    } k1Only;

    std::vector<std::string> cols {
        "label", "name", "description", "icon", "constant", "allclassescanuse",
        "sol_list", "scd_list", "sct_list", "prereqfeat1", "prereqfeat2", "mincharlevel",
        "toolscategories", "pips", "minstr", "mindex", "minint", "minwis"};
    TwoDA::Builder b;
    b.columns(cols);
    for (int i = 0; i < 125; ++i) {
        b.row({"K1_FEAT_" + std::to_string(i), "10", "11", "", "", "1", "1", "1", "1", "****", "****", "1", "1", "1", "****", "****", "****", "****"});
    }
    k1Only.base = b.build();

    StandaloneFormsTwoDAs standalone(k1Only);
    auto plainFeat = standalone.get("feat");
    ASSERT_NE(nullptr, plainFeat);
    ASSERT_EQ(_env.feat2da->getRowCount(), plainFeat->getRowCount());
    for (int row = kOwnFeatProg1StartRow; row < kOwnFeatProg1StartRow + 9; ++row) {
        EXPECT_EQ(_env.feat2da->getString(row, "label"), plainFeat->getString(row, "label"));
        EXPECT_EQ(_env.feat2da->getInt(row, "mincharlevel", 0), plainFeat->getInt(row, "mincharlevel", 0));
        EXPECT_EQ(_env.feat2da->getString(row, "allclassescanuse"), plainFeat->getString(row, "allclassescanuse"));
        EXPECT_EQ(_env.feat2da->getString(row, "minstr"), plainFeat->getString(row, "minstr"));
        EXPECT_EQ(_env.feat2da->getString(row, "mindex"), plainFeat->getString(row, "mindex"));
        EXPECT_EQ(_env.feat2da->getString(row, "minint"), plainFeat->getString(row, "minint"));
        EXPECT_EQ(_env.feat2da->getString(row, "minwis"), plainFeat->getString(row, "minwis"));
        EXPECT_TRUE(isOwnStrRef(plainFeat->getInt(row, "name", -1)));
        EXPECT_TRUE(isOwnStrRef(plainFeat->getInt(row, "description", -1)));
    }

    EXPECT_EQ("SW_CAPSTONE_MASTER_OF_COMBAT", plainFeat->getString(tactical_abilities::kFeatCapstoneMasterOfCombat, "label"));
    EXPECT_EQ("SW_CAPSTONE_FOE_SLAYER", plainFeat->getString(tactical_abilities::kFeatCapstoneFoeSlayer, "label"));
    EXPECT_EQ("SW_CAPSTONE_STROKE_OF_LUCK", plainFeat->getString(tactical_abilities::kFeatCapstoneStrokeOfLuck, "label"));
    EXPECT_EQ("20", plainFeat->getString(tactical_abilities::kFeatCapstoneTitansPower, "minstr"));
    EXPECT_EQ("20", plainFeat->getString(tactical_abilities::kFeatCapstoneBlindingAgility, "mindex"));
    EXPECT_EQ("20", plainFeat->getString(tactical_abilities::kFeatCapstoneCunningIntellect, "minint"));
    EXPECT_EQ("20", plainFeat->getString(tactical_abilities::kFeatCapstoneExaltedAwareness, "minwis"));
}

TEST_F(Prog1TestFixture, lv21_to_50_single_class_table_clamping_never_throws) {
    auto soldier = _env.classes->get(ClassType::Soldier);
    ASSERT_TRUE(soldier);
    EXPECT_NO_THROW({
        const auto &st20 = soldier->getSavingThrows(20);
        const auto &st30 = soldier->getSavingThrows(30);
        const auto &st50 = soldier->getSavingThrows(50);
        EXPECT_EQ(st20.fortitude, st30.fortitude);
        EXPECT_EQ(st20.fortitude, st50.fortitude);
        EXPECT_EQ(soldier->getAttackBonus(20), soldier->getAttackBonus(30));
        EXPECT_EQ(soldier->getAttackBonus(20), soldier->getAttackBonus(50));
    });
}

TEST_F(Prog1TestFixture, class_capstone_dominant_class_ties_prestige_force_and_awakening) {
    auto soldier = _env.classes->get(ClassType::Soldier);
    auto scout = _env.classes->get(ClassType::Scout);
    auto scoundrel = _env.classes->get(ClassType::Scoundrel);
    auto commando = _env.classes->get(ClassType::Commando);
    auto guardian = _env.classes->get(ClassType::JediGuardian);
    ASSERT_TRUE(soldier && scout && scoundrel && commando && guardian);

    // 1. Dominant base class ignores prestige class (Commando 15 + Scout 10 + Scoundrel 5 -> Scout).
    {
        CreatureAttributes a;
        a.addClassLevels(scoundrel.get(), 5);
        a.addClassLevels(scout.get(), 10);
        a.addClassLevels(commando.get(), 15);
        EXPECT_EQ(ClassType::Scout, tactical_abilities::dominantNonForceBaseClass(a));
        EXPECT_EQ(static_cast<FeatType>(tactical_abilities::kFeatCapstoneFoeSlayer),
                  tactical_abilities::nonForceClassCapstoneDue(a));
    }

    // 2. Ties pick lower ClassType (Soldier < Scout < Scoundrel).
    {
        CreatureAttributes tieSolSct;
        tieSolSct.addClassLevels(scout.get(), 15);
        tieSolSct.addClassLevels(soldier.get(), 15);
        EXPECT_EQ(static_cast<FeatType>(tactical_abilities::kFeatCapstoneMasterOfCombat),
                  tactical_abilities::nonForceClassCapstoneDue(tieSolSct));

        CreatureAttributes tieSctScd;
        tieSctScd.addClassLevels(scoundrel.get(), 15);
        tieSctScd.addClassLevels(scout.get(), 15);
        EXPECT_EQ(static_cast<FeatType>(tactical_abilities::kFeatCapstoneFoeSlayer),
                  tactical_abilities::nonForceClassCapstoneDue(tieSctScd));
    }

    // 3. Force-capable characters never receive non-Force class capstones; ForceSensitive or Jedi class excludes.
    {
        CreatureAttributes fsSol;
        fsSol.addClassLevels(soldier.get(), 30);
        fsSol.addFeat(FeatType::ForceSensitive);
        EXPECT_TRUE(tactical_abilities::isForceCapable(fsSol));
        EXPECT_EQ(FeatType::Invalid, tactical_abilities::nonForceClassCapstoneDue(fsSol));
        EXPECT_FALSE(tactical_abilities::grantNonForceClassCapstoneIfDue(fsSol));

        CreatureAttributes jediMulti;
        jediMulti.addClassLevels(soldier.get(), 29);
        jediMulti.addClassLevels(guardian.get(), 1);
        EXPECT_TRUE(tactical_abilities::isForceCapable(jediMulti));
        EXPECT_EQ(FeatType::Invalid, tactical_abilities::nonForceClassCapstoneDue(jediMulti));
    }

    // 4. Soldier Master of Combat picks tie-break STR >= DEX + CON and is idempotent; awakening keeps it (#182 #3).
    {
        CreatureAttributes a;
        a.addClassLevels(soldier.get(), 30);
        a.setAbilityScore(Ability::Strength, 16);
        a.setAbilityScore(Ability::Dexterity, 16);
        a.setAbilityScore(Ability::Constitution, 14);
        EXPECT_TRUE(tactical_abilities::grantNonForceClassCapstoneIfDue(a));
        EXPECT_TRUE(a.hasFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneMasterOfCombat)));
        EXPECT_EQ(18, a.strength());
        EXPECT_EQ(16, a.dexterity());
        EXPECT_EQ(16, a.constitution());

        EXPECT_FALSE(tactical_abilities::grantNonForceClassCapstoneIfDue(a));
        EXPECT_EQ(18, a.strength());
        EXPECT_EQ(16, a.constitution());

        // Awaken to the Force after Lv 30: class capstone remains.
        a.addFeat(FeatType::ForceSensitive);
        a.addClassLevels(guardian.get(), 1);
        EXPECT_TRUE(a.hasFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneMasterOfCombat)));
        EXPECT_TRUE(tactical_abilities::hasAnyNonForceClassCapstone(a));
    }

    // 5. Scout Foe Slayer prefers higher DEX > STR and adds +2 INT; Scoundrel adds +2 DEX +2 INT.
    {
        CreatureAttributes sct;
        sct.addClassLevels(scout.get(), 29);
        sct.setAbilityScore(Ability::Strength, 12);
        sct.setAbilityScore(Ability::Dexterity, 18);
        sct.setAbilityScore(Ability::Intelligence, 14);
        AutoLevelPicks picks;
        auto post = applyAutoLevelPicks(*scout, sct, picks);
        EXPECT_TRUE(post.hasFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneFoeSlayer)));
        EXPECT_EQ(20, post.dexterity());
        EXPECT_EQ(16, post.intelligence());
        EXPECT_EQ(12, post.strength());

        CreatureAttributes scd;
        scd.addClassLevels(scoundrel.get(), 30);
        scd.setAbilityScore(Ability::Strength, 18);
        scd.setAbilityScore(Ability::Dexterity, 14);
        scd.setAbilityScore(Ability::Intelligence, 14);
        EXPECT_TRUE(tactical_abilities::grantNonForceClassCapstoneIfDue(scd));
        EXPECT_TRUE(scd.hasFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneStrokeOfLuck)));
        EXPECT_EQ(18, scd.strength());
        EXPECT_EQ(16, scd.dexterity());
        EXPECT_EQ(16, scd.intelligence());
    }
}

TEST_F(Prog1TestFixture, foe_slayer_miss_to_hit_hit_damage_hopeless_miss_and_round_cooldown) {
    auto scout = makeCreature("scout", ClassType::Scout, 1, glm::vec3(0.0f));
    auto foe = makeCreature("foe", ClassType::Soldier, 1, glm::vec3(1.0f, 0.0f, 0.0f), Faction::Hostile1);
    TestGameModule::setPerceptionRanges(*scout, 20.0f, 20.0f);
    TestGameModule::setPerceptionRanges(*foe, 20.0f, 20.0f);
    TestGameModule::updatePerception(*_area);
    auto sword = makeItem("sword", kBaseOneHandSword);
    ASSERT_TRUE(scout->equip(InventorySlots::rightWeapon, sword));

    scout->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneFoeSlayer));
    scout->attributes().setAbilityScore(Ability::Strength, 12);     // +1
    scout->attributes().setAbilityScore(Ability::Intelligence, 18); // +4 Foe Slayer bonus

    // Base defense on foe + exact DEX so target defense = 10 + effectiveAtk + 2.
    // With Scout Lv1 BAB=1, STR +1, pureNonForceHeroBonus +2 => effectiveAtk = 4.
    const int heroAtkBonus = isPureNonForceHero(*scout) ? (2 + std::min(4, scout->attributes().getAggregateLevel() / 5)) : 0;
    const int heroDmgBonus = isPureNonForceHero(*scout) ? (3 + scout->attributes().getAggregateLevel() / 2) : 0;
    const int atkBonus = scout->getAttackBonusBreakdown(foe.get(), sword.get(), false).total() + heroAtkBonus;
    // Target defense = 10 + atkBonus + 2 -> raw roll 10 misses (10 + atk < def), +4 INT turns to hit!
    const int wantDef = 10 + atkBonus + 2;
    foe->attributes().setAbilityScore(Ability::Dexterity, 10 + 2 * (wantDef - 10));
    ASSERT_EQ(wantDef, foe->getDefense(scout.get(), sword->damageFlags()));

    // 1. Hopeless miss spares Foe Slayer cooldown (roll 2 + atkBonus + 4 INT < wantDef).
    scout->setForcedNextD20(2);
    AttackBuffer hopelessBuf;
    hopelessBuf.addPhysicalAttacks(*scout, *foe);
    hopelessBuf.resolve(*scout, *foe);
    EXPECT_EQ(AttackResultType::Miss, hopelessBuf.result());
    EXPECT_TRUE(scout->canUseFoeSlayer());

    // 2. Natural 1 also spares Foe Slayer cooldown.
    scout->setForcedNextD20(1);
    AttackBuffer nat1Buf;
    nat1Buf.addPhysicalAttacks(*scout, *foe);
    nat1Buf.resolve(*scout, *foe);
    EXPECT_EQ(AttackResultType::Miss, nat1Buf.result());
    EXPECT_TRUE(scout->canUseFoeSlayer());

    // 3. Miss turned into hit by +4 INT (roll 10 + atkBonus = wantDef - 2; +4 INT => wantDef + 2 >= wantDef);
    //    does NOT double-dip +INT damage when spent on the attack roll!
    foe->setCurrentHitPoints(500);
    scout->setForcedNextD20(10);
    AttackBuffer turnHitBuf;
    turnHitBuf.addPhysicalAttacks(*scout, *foe);
    turnHitBuf.resolve(*scout, *foe);
    turnHitBuf.signal(*_game, _game->services(), *scout, *foe);
    EXPECT_TRUE(isAttackSuccessful(turnHitBuf.result()));
    EXPECT_EQ(500 - (1 + 1 + heroDmgBonus), foe->currentHitPoints());
    EXPECT_FALSE(scout->canUseFoeSlayer());

    // 4. Second swing within the same 3s round cannot use Foe Slayer again.
    scout->update(1.0f);
    EXPECT_FALSE(scout->canUseFoeSlayer());
    scout->setForcedNextD20(10);
    AttackBuffer sameRoundMiss;
    sameRoundMiss.addPhysicalAttacks(*scout, *foe);
    sameRoundMiss.resolve(*scout, *foe);
    EXPECT_EQ(AttackResultType::Miss, sameRoundMiss.result());

    // 5. After 3.0s round cooldown expires, a normal hit gets +4 INT extra damage (and consumes cooldown).
    scout->update(2.5f);
    EXPECT_TRUE(scout->canUseFoeSlayer());
    foe->setCurrentHitPoints(500);
    // Roll 15 + atkBonus >= wantDef -> already hits! Base dmg = 1 (1d1) + 1 STR + heroDmgBonus + 4 INT.
    scout->setForcedNextD20(15);
    AttackBuffer normalHit;
    normalHit.addPhysicalAttacks(*scout, *foe);
    normalHit.resolve(*scout, *foe);
    normalHit.signal(*_game, _game->services(), *scout, *foe);
    EXPECT_TRUE(isAttackSuccessful(normalHit.result()));
    EXPECT_EQ(500 - (1 + 1 + heroDmgBonus + 4), foe->currentHitPoints());
    EXPECT_FALSE(scout->canUseFoeSlayer());

    // 6. Short rest clears cooldown immediately.
    scout->onRested(sw5e::RestKind::Short);
    EXPECT_TRUE(scout->canUseFoeSlayer());
}

TEST_F(Prog1TestFixture, stroke_of_luck_turns_miss_short_rest_and_one_hook_per_die_with_destiny) {
    auto scd = makeCreature("scd", ClassType::Scoundrel, 1, glm::vec3(0.0f));
    auto foe = makeCreature("foe", ClassType::Soldier, 1, glm::vec3(1.0f, 0.0f, 0.0f), Faction::Hostile1);
    auto sword = makeItem("sword", kBaseOneHandSword);
    ASSERT_TRUE(scd->equip(InventorySlots::rightWeapon, sword));

    scd->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneStrokeOfLuck));
    scd->syncProg1Pools();
    ASSERT_NE(nullptr, scd->chargePool(sw5e::kStrokeOfLuckPoolId));
    EXPECT_EQ(1, scd->chargePool(sw5e::kStrokeOfLuckPoolId)->current);

    foe->applyEffect(std::make_shared<ACIncreaseEffect>(60, ACBonus::Deflection, 0), DurationType::Permanent);

    // 1. Missed attack automatically turns into hit and spends the single Stroke of Luck charge.
    scd->setForcedNextD20(2);
    AttackBuffer atk1;
    atk1.addPhysicalAttacks(*scd, *foe);
    atk1.resolve(*scd, *foe);
    EXPECT_TRUE(isAttackSuccessful(atk1.result()));
    EXPECT_EQ(0, scd->chargePool(sw5e::kStrokeOfLuckPoolId)->current);

    // 2. Second miss before short rest stays a miss.
    scd->setForcedNextD20(2);
    AttackBuffer atk2;
    atk2.addPhysicalAttacks(*scd, *foe);
    atk2.resolve(*scd, *foe);
    EXPECT_EQ(AttackResultType::Miss, atk2.result());
    EXPECT_EQ(0, scd->chargePool(sw5e::kStrokeOfLuckPoolId)->current);

    // 3. Short rest refills Stroke of Luck to 1.
    scd->onRested(sw5e::RestKind::Short);
    EXPECT_EQ(1, scd->chargePool(sw5e::kStrokeOfLuckPoolId)->current);

    // 4. COMBAT-2 one-hook-per-die (#182 #2): registered Destiny hook consumes the roll hook; Stroke of Luck stays unused.
    scd->registerRollHook([](const sw5e::RollHookContext &) {
        return sw5e::RollHookDecision {sw5e::RollHookAction::Reroll, 0, true, "Destiny"};
    });
    scd->setForcedNextD20(2);
    AttackBuffer atkDestiny;
    atkDestiny.addPhysicalAttacks(*scd, *foe);
    atkDestiny.resolve(*scd, *foe);
    EXPECT_EQ(1, scd->chargePool(sw5e::kStrokeOfLuckPoolId)->current);

    // 5. After registered hook is consumed, natural 1 triggers Stroke of Luck cleanly.
    scd->setForcedNextD20(1);
    AttackBuffer atkNat1;
    atkNat1.addPhysicalAttacks(*scd, *foe);
    atkNat1.resolve(*scd, *foe);
    EXPECT_TRUE(isAttackSuccessful(atkNat1.result()));
    EXPECT_EQ(0, scd->chargePool(sw5e::kStrokeOfLuckPoolId)->current);
}

TEST_F(Prog1TestFixture, ability_capstone_prereqs_unlocks_force_users_and_slot_rules) {
    auto soldier = _env.classes->get(ClassType::Soldier);
    auto scout = _env.classes->get(ClassType::Scout);
    auto guardian = _env.classes->get(ClassType::JediGuardian);
    ASSERT_TRUE(soldier && scout && guardian);

    // 1. Lv 38 with no base ability >= 20: zero capstone bonus, nothing granted silently, item buffs don't bypass!
    auto noQual = makeCreature("noqual", ClassType::Soldier, 37);
    noQual->setXP(50 * 49 * 500);
    for (int a = 0; a < 6; ++a) {
        noQual->attributes().setAbilityScore(static_cast<Ability>(a), 18);
    }
    noQual->applyEffect(std::make_shared<AbilityIncreaseEffect>(Ability::Constitution, 4), DurationType::Permanent);
    EXPECT_EQ(22, noQual->getEffectiveAbilityScore(Ability::Constitution));
    // Base gain at Soldier 38 (>20 table) = 0, and no eligible ability capstone -> choices = 0.
    EXPECT_EQ(0, _env.feats->getLevelUpChoiceCount(noQual->attributes(), *soldier));
    for (int f = tactical_abilities::kFirstAbilityCapstoneFeat; f <= tactical_abilities::kLastAbilityCapstoneFeat; ++f) {
        EXPECT_FALSE(_env.feats->isLevelUpCandidate(static_cast<FeatType>(f), noQual->attributes(), *soldier));
    }

    // 2. Lv 39 -> 40 with base CON 19: +1 CON at Lv 40 unlocks Unnatural Resilience in the same level-up!
    auto lv39 = makeCreature("lv39", ClassType::Soldier, 39);
    lv39->setXP(50 * 49 * 500);
    lv39->attributes().setAbilityScore(Ability::Constitution, 19);
    EXPECT_EQ(0, _env.feats->getLevelUpChoiceCount(lv39->attributes(), *soldier));
    {
        CoopLevelUpChoice ch;
        ch.clazz = static_cast<int>(ClassType::Soldier);
        ch.ability = static_cast<int>(Ability::Constitution);
        ch.feats = {tactical_abilities::kFeatCapstoneUnnaturalResilience};
        CreatureAttributes outAttrs;
        EXPECT_EQ(net::CommandReject::None, validateCoopLevelUp(*_game, *lv39, 50, ch, outAttrs));
        EXPECT_TRUE(outAttrs.hasFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneUnnaturalResilience)));
        EXPECT_EQ(20, outAttrs.constitution());
    }

    // 3. Base 20 CHA also works (even without feat.2da mincha column) and Force users are eligible (#182 #1).
    {
        CreatureAttributes chaHero;
        chaHero.addClassLevels(guardian.get(), 37);
        chaHero.addFeat(FeatType::ForceSensitive);
        chaHero.setAbilityScore(Ability::Charisma, 20);
        EXPECT_TRUE(_env.feats->isLevelUpCandidate(
            static_cast<FeatType>(tactical_abilities::kFeatCapstoneOverwhelmingPresence), chaHero, *guardian));
        EXPECT_EQ(1, _env.feats->getLevelUpChoiceCount(chaHero, *guardian));
    }

    // 4. Bonus-only Lv 38 slot (baseGain == 0, choices == 1) blocks regular feats in validate & CharGenFeats;
    //    pickRecommendedFeats picks the eligible capstone.
    {
        auto c = makeCreature("bonusOnly", ClassType::Soldier, 37);
        c->setXP(50 * 49 * 500);
        c->attributes().setAbilityScore(Ability::Strength, 20);
        ASSERT_EQ(1, _env.feats->getLevelUpChoiceCount(c->attributes(), *soldier));

        CoopLevelUpChoice bad;
        bad.clazz = static_cast<int>(ClassType::Soldier);
        bad.feats = {kRegularFeat};
        CreatureAttributes badOut;
        EXPECT_EQ(net::CommandReject::LevelUpInvalid, validateCoopLevelUp(*_game, *c, 50, bad, badOut));

        auto display = _env.feats->getLevelUpDisplayEntries(c->attributes(), *soldier);
        std::set<FeatType> picked;
        CharGenFeats::syncFeatSelectionAvailability(*_env.feats, c->attributes(), *soldier, 1, picked, display);
        auto regIt = std::find_if(display.begin(), display.end(), [](const auto &e) {
            return e.type == static_cast<FeatType>(kRegularFeat);
        });
        ASSERT_NE(display.end(), regIt);
        EXPECT_EQ(FeatAvailability::LockedMissingPrerequisite, regIt->availability);

        auto capIt = std::find_if(display.begin(), display.end(), [](const auto &e) {
            return e.type == static_cast<FeatType>(tactical_abilities::kFeatCapstoneTitansPower);
        });
        ASSERT_NE(display.end(), capIt);
        EXPECT_EQ(FeatAvailability::Selectable, capIt->availability);

        auto rec = pickRecommendedFeats(*_env.feats, c->attributes(), *soldier, 1);
        ASSERT_EQ(1u, rec.size());
        EXPECT_EQ(static_cast<FeatType>(tactical_abilities::kFeatCapstoneTitansPower), rec[0]);
    }

    // 5. Mixed level (Soldier 18 + Scout 19 -> Soldier 19 where featgain row 19 = 1 -> baseGain = 1, points = 2):
    //    picking 1 non-capstone locks other non-capstones while keeping ability capstones Selectable;
    //    and non-capstone Lv 3 still allows ordinary multi-pick cleanly!
    {
        CreatureAttributes mixed;
        mixed.addClassLevels(soldier.get(), 18);
        mixed.addClassLevels(scout.get(), 19);
        mixed.setAbilityScore(Ability::Strength, 20);
        ASSERT_EQ(2, _env.feats->getLevelUpChoiceCount(mixed, *soldier));

        auto display = _env.feats->getLevelUpDisplayEntries(mixed, *soldier);
        std::set<FeatType> picked;
        CharGenFeats::applyFeatSelectionToggle(
            *_env.feats, mixed, *soldier, 2, static_cast<FeatType>(kRegularFeat), picked, display);
        EXPECT_EQ(1u, picked.size());

        auto reg2It = std::find_if(display.begin(), display.end(), [](const auto &e) {
            return e.type == static_cast<FeatType>(kRegularFeat + 1);
        });
        ASSERT_NE(display.end(), reg2It);
        EXPECT_EQ(FeatAvailability::LockedMissingPrerequisite, reg2It->availability);

        auto capIt = std::find_if(display.begin(), display.end(), [](const auto &e) {
            return e.type == static_cast<FeatType>(tactical_abilities::kFeatCapstoneTitansPower);
        });
        ASSERT_NE(display.end(), capIt);
        EXPECT_EQ(FeatAvailability::Selectable, capIt->availability);

        CharGenFeats::applyFeatSelectionToggle(
            *_env.feats, mixed, *soldier, 2, static_cast<FeatType>(tactical_abilities::kFeatCapstoneTitansPower), picked, display);
        EXPECT_EQ(2u, picked.size());

        // Regression check: Lv 3 Soldier with synthetic 2-pick must NOT be treated as a capstone-bonus level!
        CreatureAttributes lv3;
        lv3.addClassLevels(soldier.get(), 3);
        auto disp3 = _env.feats->getLevelUpDisplayEntries(lv3, *soldier);
        std::set<FeatType> picked3;
        CharGenFeats::applyFeatSelectionToggle(*_env.feats, lv3, *soldier, 2, static_cast<FeatType>(kRegularFeat), picked3, disp3);
        CharGenFeats::applyFeatSelectionToggle(*_env.feats, lv3, *soldier, 2, static_cast<FeatType>(kRegularFeat + 1), picked3, disp3);
        EXPECT_EQ(2u, picked3.size());
    }

    // 6. Capstones limit: 1 at Lv 38..44, 2 at Lv 45..50.
    {
        CreatureAttributes a;
        a.addClassLevels(soldier.get(), 37);
        for (int s = 0; s < 6; ++s) {
            a.setAbilityScore(static_cast<Ability>(s), 20);
        }
        a.addFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneTitansPower));
        EXPECT_EQ(0, _env.feats->getLevelUpChoiceCount(a, *soldier));
        EXPECT_FALSE(_env.feats->isLevelUpCandidate(
            static_cast<FeatType>(tactical_abilities::kFeatCapstoneBlindingAgility), a, *soldier));

        a.addClassLevels(soldier.get(), 7); // now 44 -> next level is 45!
        EXPECT_EQ(1, _env.feats->getLevelUpChoiceCount(a, *soldier));
        EXPECT_TRUE(_env.feats->isLevelUpCandidate(
            static_cast<FeatType>(tactical_abilities::kFeatCapstoneBlindingAgility), a, *soldier));
        a.addFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneBlindingAgility));
        a.addClassLevels(soldier.get(), 1); // 45 -> next 46
        EXPECT_EQ(0, _env.feats->getLevelUpChoiceCount(a, *soldier));
    }
}

TEST_F(Prog1TestFixture, saves_titans_power_blinding_agility_unnatural_resilience_cunning_intellect) {
    // 1. Mapped save bonuses (+6 each at Lv 38+, stacking on Fort / Will when both taken).
    {
        auto c = makeCreature("saves", ClassType::Soldier, 38);
        const int baseFort = c->getFortitudeSave();
        const int baseRef = c->getSavingThrow(2);
        const int baseWill = c->getSavingThrow(3);

        c->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneTitansPower));
        EXPECT_EQ(baseFort + 6, c->getFortitudeSave());
        EXPECT_EQ(baseRef, c->getSavingThrow(2));
        EXPECT_EQ(baseWill, c->getSavingThrow(3));

        c->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneUnnaturalResilience));
        EXPECT_EQ(baseFort + 12, c->getFortitudeSave());

        c->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneBlindingAgility));
        EXPECT_EQ(baseRef + 6, c->getSavingThrow(2));

        c->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneCunningIntellect));
        c->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneExaltedAwareness));
        c->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneOverwhelmingPresence));
        EXPECT_EQ(baseWill + 18, c->getSavingThrow(3));
    }

    // 2. Titan's Power: missed melee attack deals STR mod damage; ranged miss deals 0.
    {
        auto warrior = makeCreature("titan", ClassType::Soldier, 1);
        auto foe = makeCreature("foe", ClassType::Soldier, 1, glm::vec3(1.0f, 0.0f, 0.0f), Faction::Hostile1);
        TestGameModule::setPerceptionRanges(*warrior, 20.0f, 20.0f);
        TestGameModule::setPerceptionRanges(*foe, 20.0f, 20.0f);
        TestGameModule::updatePerception(*_area);
        foe->attributes().setAbilityScore(Ability::Dexterity, 100); // defense = 55 -> roll 2 always misses

        warrior->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneTitansPower));
        warrior->attributes().setAbilityScore(Ability::Strength, 22); // +6 mod

        auto sword = makeItem("sword", kBaseOneHandSword);
        ASSERT_TRUE(warrior->equip(InventorySlots::rightWeapon, sword));
        warrior->setForcedNextD20(2);
        AttackBuffer meleeMiss;
        meleeMiss.addPhysicalAttacks(*warrior, *foe);
        meleeMiss.resolve(*warrior, *foe);
        meleeMiss.signal(*_game, _game->services(), *warrior, *foe);
        EXPECT_EQ(500 - 6, foe->currentHitPoints());

        warrior->takeEquippedItem(sword);
        auto pistol = makeItem("pistol", kBaseBlasterPistol);
        ASSERT_TRUE(warrior->equip(InventorySlots::rightWeapon, pistol));
        warrior->setForcedNextD20(2);
        AttackBuffer rangedMiss;
        rangedMiss.addPhysicalAttacks(*warrior, *foe);
        rangedMiss.resolve(*warrior, *foe);
        rangedMiss.signal(*_game, _game->services(), *warrior, *foe);
        EXPECT_EQ(500 - 6, foe->currentHitPoints());
    }

    // 3. Blinding Agility: DEX to melee for 1-handed weapons only (excludes 2H LargeSword & DoubleBladedSword).
    {
        auto rogue = makeCreature("agile", ClassType::Scoundrel, 38);
        rogue->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneBlindingAgility));
        rogue->attributes().setAbilityScore(Ability::Strength, 10);  // +0
        rogue->attributes().setAbilityScore(Ability::Dexterity, 22); // +6

        auto med1h = makeItem("med1h", kBaseOneHandSword);
        auto tiny1h = makeItem("tiny1h", kBaseTinySword);
        auto baton = makeItem("baton", kBaseStunBaton);
        auto large2h = makeItem("large2h", kBaseLargeSword);
        auto dblSword = makeItem("dbl", kBaseDoubleSword);

        EXPECT_EQ(6, rogue->getAttackBonusBreakdown(nullptr, med1h.get(), false).dexterityModifier);
        EXPECT_EQ(6, rogue->getAttackBonusBreakdown(nullptr, tiny1h.get(), false).dexterityModifier);
        EXPECT_EQ(6, rogue->getAttackBonusBreakdown(nullptr, baton.get(), false).dexterityModifier);

        EXPECT_EQ(0, rogue->getAttackBonusBreakdown(nullptr, large2h.get(), false).dexterityModifier);
        EXPECT_EQ(0, rogue->getAttackBonusBreakdown(nullptr, dblSword.get(), false).dexterityModifier);
    }

    // 4. Unnatural Resilience: heal floor = level / 2 + Con mod, composes cleanly with Beacon of Hope.
    {
        auto tank = makeCreature("tank", ClassType::Soldier, 40);
        tank->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneUnnaturalResilience));
        tank->attributes().setAbilityScore(Ability::Constitution, 20); // +5 -> floor = 40/2 + 5 = 25
        tank->setCurrentHitPoints(100);

        HealEffect tinyHeal(1);
        tinyHeal.applyTo(*tank);
        EXPECT_EQ(125, tank->currentHitPoints());

        auto beaconMarker = std::make_shared<VisualEffect>(-1, false, _game->services());
        beaconMarker->setSaveFacingCreator(tank);
        beaconMarker->setSaveFacingSpellId(tactical_abilities::kBeaconOfHope);
        tank->applyEffect(beaconMarker, DurationType::Temporary, 30.0f);
        ASSERT_TRUE(tank->hasBeaconOfHope());

        HealEffect beaconHigh(10, 40);
        beaconHigh.applyTo(*tank);
        EXPECT_EQ(165, tank->currentHitPoints());

        HealEffect beaconLowMax(5, 15);
        beaconLowMax.applyTo(*tank);
        EXPECT_EQ(190, tank->currentHitPoints());
    }

    // 5. Cunning Intellect: +half proficiency (+3 at Lv 38+) to Computer Use, Demolitions, Repair, Security only.
    {
        auto tech = makeCreature("tech", ClassType::Scout, 38);
        const int baseComp = tech->getSkillValue(SkillType::ComputerUse);
        const int baseDemo = tech->getSkillValue(SkillType::Demolitions);
        const int baseRep = tech->getSkillValue(SkillType::Repair);
        const int baseSec = tech->getSkillValue(SkillType::Security);
        const int baseAware = tech->getSkillValue(SkillType::Awareness);
        const int baseStealth = tech->getSkillValue(SkillType::Stealth);
        const int basePers = tech->getSkillValue(SkillType::Persuade);
        const int baseTreat = tech->getSkillValue(SkillType::TreatInjury);

        tech->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneCunningIntellect));
        EXPECT_EQ(baseComp + 3, tech->getSkillValue(SkillType::ComputerUse));
        EXPECT_EQ(baseDemo + 3, tech->getSkillValue(SkillType::Demolitions));
        EXPECT_EQ(baseRep + 3, tech->getSkillValue(SkillType::Repair));
        EXPECT_EQ(baseSec + 3, tech->getSkillValue(SkillType::Security));
        EXPECT_EQ(baseAware, tech->getSkillValue(SkillType::Awareness));
        EXPECT_EQ(baseStealth, tech->getSkillValue(SkillType::Stealth));
        EXPECT_EQ(basePers, tech->getSkillValue(SkillType::Persuade));
        EXPECT_EQ(baseTreat, tech->getSkillValue(SkillType::TreatInjury));
    }
}

TEST_F(Prog1TestFixture, exalted_awareness_disadvantage_within_18m_without_mutating_cache) {
    // Each trial uses its own fresh Area so previous creatures/watches do not linger in _area->_objects.
    auto resetTrialArea = [&]() {
        _area = _game->newArea();
        TestGameModule::setActiveModuleArea(*_game, _area);
    };

    // 1. Beyond 18m (22m), Exalted Awareness must behave identically bit-for-bit across all seeds 1..30.
    std::vector<bool> withoutFeatFar;
    std::vector<bool> withFeatFar;
    for (int withFeat = 0; withFeat < 2; ++withFeat) {
        for (uint32_t seed = 1; seed <= 30; ++seed) {
            resetTrialArea();
            setRandomSeed(seed);
            auto obs = makeCreature("farObs", ClassType::Soldier,
                                    38, glm::vec3(22.0f, 0.0f, 0.0f), Faction::Hostile1);
            auto target = makeCreature("target", ClassType::Scoundrel, 10, glm::vec3(0.0f), Faction::Player);
            obs->face(*target);
            TestGameModule::setPerceptionRanges(*obs, 30.0f, 30.0f);
            TestGameModule::setPerceptionRanges(*target, 30.0f, 30.0f);
            obs->attributes().setSkillRank(SkillType::Awareness, 16);
            target->attributes().setSkillRank(SkillType::Stealth, 10);
            if (withFeat) {
                obs->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneExaltedAwareness));
            }
            auto belt = makeItem("stealthBelt", kBaseStealthUnit);
            ASSERT_TRUE(target->equip(InventorySlots::belt, belt));
            ASSERT_TRUE(_game->requestStealth(*target, true, Game::StealthAsk::NoPrompt));
            const bool detected = _area->hasDetectedStealthed(obs->id(), target->id());
            if (withFeat) {
                withFeatFar.push_back(detected);
            } else {
                withoutFeatFar.push_back(detected);
            }
        }
    }
    EXPECT_EQ(withoutFeatFar, withFeatFar);

    // 2. Within <= 18m: witness seed proves obsExalted detects via Disadvantage WITHOUT mutating cached stealth roll
    //    (obsBystander with higher net Awareness misses against the untouched high cached roll).
    bool foundNonMutatingWitness = false;
    for (uint32_t seed = 1; seed <= 250; ++seed) {
        resetTrialArea();
        setRandomSeed(seed);
        // Add obsExalted before obsBystander so obsExalted executes runStealthCheck FIRST on the shared cached stealth roll!
        auto obsExalted = makeCreature("exObs", ClassType::Soldier, 38, glm::vec3(3.0f, 0.0f, 0.0f), Faction::Hostile1);
        auto obsBystander = makeCreature("byObs", ClassType::Soldier, 38, glm::vec3(0.0f, 2.0f, 0.0f), Faction::Hostile1);
        auto target = makeCreature("sneak", ClassType::Scoundrel, 10, glm::vec3(0.0f), Faction::Player);
        obsExalted->face(*target);
        obsBystander->face(*target);
        TestGameModule::setPerceptionRanges(*obsExalted, 20.0f, 20.0f);
        TestGameModule::setPerceptionRanges(*obsBystander, 20.0f, 20.0f);
        TestGameModule::setPerceptionRanges(*target, 20.0f, 20.0f);
        obsExalted->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneExaltedAwareness));
        obsExalted->attributes().setSkillRank(SkillType::Awareness, 10);
        obsBystander->attributes().setSkillRank(SkillType::Awareness, 14);
        target->attributes().setSkillRank(SkillType::Stealth, 15);
        auto belt = makeItem("stealthBelt2", kBaseStealthUnit);
        ASSERT_TRUE(target->equip(InventorySlots::belt, belt));
        ASSERT_TRUE(_game->requestStealth(*target, true, Game::StealthAsk::NoPrompt));

        const bool exDet = _area->hasDetectedStealthed(obsExalted->id(), target->id());
        const bool byDet = _area->hasDetectedStealthed(obsBystander->id(), target->id());
        if (exDet && !byDet) {
            foundNonMutatingWitness = true;
            break;
        }
    }
    EXPECT_TRUE(foundNonMutatingWitness);

    // 3. Equal-skill detection rate comparison at 5m <= 18m across 120 trials: Exalted detects strictly more often.
    int equalExalted = 0;
    int equalPlain = 0;
    for (int withFeat = 0; withFeat < 2; ++withFeat) {
        for (uint32_t seed = 1001; seed <= 1120; ++seed) {
            resetTrialArea();
            setRandomSeed(seed);
            auto obs = makeCreature("eqObs", ClassType::Soldier, 38, glm::vec3(5.0f, 0.0f, 0.0f), Faction::Hostile1);
            auto target = makeCreature("eqSneak", ClassType::Scoundrel, 10, glm::vec3(0.0f), Faction::Player);
            obs->face(*target);
            TestGameModule::setPerceptionRanges(*obs, 20.0f, 20.0f);
            TestGameModule::setPerceptionRanges(*target, 20.0f, 20.0f);
            if (withFeat) {
                obs->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneExaltedAwareness));
            }
            obs->attributes().setSkillRank(SkillType::Awareness, 10);
            target->attributes().setSkillRank(SkillType::Stealth, 10);
            auto belt = makeItem("stealthBelt3", kBaseStealthUnit);
            ASSERT_TRUE(target->equip(InventorySlots::belt, belt));
            ASSERT_TRUE(_game->requestStealth(*target, true, Game::StealthAsk::NoPrompt));
            if (_area->hasDetectedStealthed(obs->id(), target->id())) {
                if (withFeat) {
                    ++equalExalted;
                } else {
                    ++equalPlain;
                }
            }
        }
    }
    EXPECT_GT(equalExalted, equalPlain);
}

TEST_F(Prog1TestFixture, overwhelming_presence_ally_will_save_bounds_and_short_rest) {
    auto helper = makeCreature("helper", ClassType::Scoundrel, 38, glm::vec3(0.0f), Faction::Player);
    auto allyNear = makeCreature("nearAlly", ClassType::Soldier, 1, glm::vec3(5.0f, 0.0f, 0.0f), Faction::Player);
    auto allyFar = makeCreature("farAlly", ClassType::Soldier, 1, glm::vec3(10.0f, 0.0f, 0.0f), Faction::Player);
    auto enemy = makeCreature("enemy", ClassType::Soldier, 10, glm::vec3(6.0f, 0.0f, 0.0f), Faction::Hostile1);

    helper->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneOverwhelmingPresence));
    helper->attributes().setAbilityScore(Ability::Charisma, 20); // +5 CHA mod
    helper->syncProg1Pools();
    ASSERT_NE(nullptr, helper->chargePool(sw5e::kOverwhelmingPresencePoolId));
    EXPECT_EQ(1, helper->chargePool(sw5e::kOverwhelmingPresencePoolId)->current);

    const int willBonus = allyNear->getSavingThrow(3);
    const int helperWillBonus = helper->getSavingThrow(3);

    // 1. Helper cannot use Overwhelming Presence on its OWN failing Will save.
    helper->setForcedNextD20(2);
    EXPECT_FALSE(helper->rollSavingThrowVersus(3, helperWillBonus + 6, SavingThrowType::Fear, enemy.get()));
    EXPECT_EQ(1, helper->chargePool(sw5e::kOverwhelmingPresencePoolId)->current);

    // 2. Non-Will saves (Fortitude / Reflex) do NOT trigger Overwhelming Presence.
    allyNear->setForcedNextD20(2);
    EXPECT_FALSE(allyNear->rollSavingThrowVersus(1, 50, SavingThrowType::Poison, enemy.get()));
    EXPECT_EQ(1, helper->chargePool(sw5e::kOverwhelmingPresencePoolId)->current);

    // 3. Ally beyond 9m (at 10m) does NOT get help.
    allyFar->setForcedNextD20(10);
    EXPECT_FALSE(allyFar->rollSavingThrowVersus(3, allyFar->getSavingThrow(3) + 12, SavingThrowType::Fear, enemy.get()));
    EXPECT_EQ(1, helper->chargePool(sw5e::kOverwhelmingPresencePoolId)->current);

    // 4. Hopeless Will failure (even +5 CHA cannot reach DC) does NOT spend charge.
    allyNear->setForcedNextD20(2);
    EXPECT_FALSE(allyNear->rollSavingThrowVersus(3, willBonus + 20, SavingThrowType::Fear, enemy.get()));
    EXPECT_EQ(1, helper->chargePool(sw5e::kOverwhelmingPresencePoolId)->current);

    // 5. Already passing Will save does NOT spend charge.
    allyNear->setForcedNextD20(18);
    EXPECT_TRUE(allyNear->rollSavingThrowVersus(3, willBonus + 10, SavingThrowType::Fear, enemy.get()));
    EXPECT_EQ(1, helper->chargePool(sw5e::kOverwhelmingPresencePoolId)->current);

    // 6. Ally within 9m fails hostile Will save by <= +5 CHA (roll 10 + bonus vs DC bonus + 14 -> diff 4 <= 5):
    //    Overwhelming Presence turns it into a pass and spends 1 charge.
    allyNear->setForcedNextD20(10);
    EXPECT_TRUE(allyNear->rollSavingThrowVersus(3, willBonus + 14, SavingThrowType::Fear, enemy.get()));
    EXPECT_EQ(0, helper->chargePool(sw5e::kOverwhelmingPresencePoolId)->current);

    // 7. Second failing Will save before short rest cannot use pool again.
    allyNear->setForcedNextD20(10);
    EXPECT_FALSE(allyNear->rollSavingThrowVersus(3, willBonus + 14, SavingThrowType::Fear, enemy.get()));
    EXPECT_EQ(0, helper->chargePool(sw5e::kOverwhelmingPresencePoolId)->current);

    // 8. Short rest refills Overwhelming Presence to 1.
    helper->onRested(sw5e::RestKind::Short);
    EXPECT_EQ(1, helper->chargePool(sw5e::kOverwhelmingPresencePoolId)->current);
}

TEST_F(Prog1TestFixture, challenger_r1_coop_options_chargen_abilities_gwm_and_effective_feat_saves) {
    auto soldier = _env.classes->get(ClassType::Soldier);
    ASSERT_TRUE(soldier);

    // 1. Blocking #1: coopLevelUpOptions at Lv 39 -> 40 surfaces abilityUnlocksFeats & abilityFeatChoices
    //    matching validateCoopLevelUp and options.recommended when CON/STR 19 -> 20 unlocks a capstone.
    {
        auto c39 = makeCreature("lv39_opts", ClassType::Soldier, 39);
        c39->setXP(50 * 49 * 500);
        for (int a = 0; a < 6; ++a) {
            c39->attributes().setAbilityScore(static_cast<Ability>(a), 18);
        }
        c39->attributes().setAbilityScore(Ability::Strength, 19);
        c39->attributes().setAbilityScore(Ability::Constitution, 19);

        auto opts = coopLevelUpOptions(*_env.feats, _engine.gameModule().spells(), *soldier, c39->attributes(), false);
        EXPECT_TRUE(opts.abilityDue);
        EXPECT_EQ(0, opts.baseFeatChoices);
        EXPECT_EQ(0, opts.featChoices);
        ASSERT_TRUE(opts.abilityFeatChoices.count(static_cast<int>(Ability::Strength)) > 0);
        ASSERT_TRUE(opts.abilityFeatChoices.count(static_cast<int>(Ability::Constitution)) > 0);
        EXPECT_EQ(1, opts.abilityFeatChoices.at(static_cast<int>(Ability::Strength)));
        EXPECT_EQ(1, opts.abilityFeatChoices.at(static_cast<int>(Ability::Constitution)));
        EXPECT_EQ(0u, opts.abilityFeatChoices.count(static_cast<int>(Ability::Dexterity)));

        const auto &strUnlocked = opts.abilityUnlocksFeats.at(static_cast<int>(Ability::Strength));
        const auto &conUnlocked = opts.abilityUnlocksFeats.at(static_cast<int>(Ability::Constitution));
        EXPECT_NE(strUnlocked.end(), std::find_if(strUnlocked.begin(), strUnlocked.end(), [](const auto &p) {
            return p.id == tactical_abilities::kFeatCapstoneTitansPower;
        }));
        EXPECT_NE(conUnlocked.end(), std::find_if(conUnlocked.begin(), conUnlocked.end(), [](const auto &p) {
            return p.id == tactical_abilities::kFeatCapstoneUnnaturalResilience;
        }));

        std::string jsonStr = coopLevelUpOptionsJson(opts);
        EXPECT_NE(std::string::npos, jsonStr.find("\"baseChoices\":0"));
        EXPECT_NE(std::string::npos, jsonStr.find("\"featChoices\":{"));
        EXPECT_NE(std::string::npos, jsonStr.find("\"unlocksFeats\":{"));

        EXPECT_EQ(static_cast<int>(Ability::Strength), opts.recommended.ability);
        ASSERT_EQ(1u, opts.recommended.feats.size());
        EXPECT_EQ(tactical_abilities::kFeatCapstoneTitansPower, opts.recommended.feats[0]);

        CreatureAttributes post;
        EXPECT_EQ(net::CommandReject::None, validateCoopLevelUp(*_game, *c39, 50, opts.recommended, post));
        EXPECT_TRUE(post.hasFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneTitansPower)));
    }

    // 2. Minor #3: CharGenAbilities level-up costs 1 point even at 19->20 (no 18 cap), while creation preserves point-buy.
    {
        CreatureAttributes base;
        base.setAbilityScore(Ability::Constitution, 19);
        base.setAbilityScore(Ability::Strength, 16);
        EXPECT_EQ(1, CharGenAbilities::pointCostFor(true, base, Ability::Constitution));
        EXPECT_TRUE(CharGenAbilities::canIncreaseAbility(true, 1, base, Ability::Constitution));
        EXPECT_FALSE(CharGenAbilities::canDecreaseAbility(true, base, base, Ability::Constitution));

        CreatureAttributes raised(base);
        raised.setAbilityScore(Ability::Constitution, 20);
        EXPECT_TRUE(CharGenAbilities::canDecreaseAbility(true, base, raised, Ability::Constitution));

        EXPECT_EQ(3, CharGenAbilities::pointCostFor(false, base, Ability::Strength));
        base.setAbilityScore(Ability::Strength, 18);
        EXPECT_FALSE(CharGenAbilities::canIncreaseAbility(false, 10, base, Ability::Strength));
    }

    // 3. Minor #5: addGwmRepeatAttack respects Foe Slayer miss-to-hit and hit damage.
    {
        auto scout = makeCreature("gwm_scout", ClassType::Scout, 1);
        auto foe = makeCreature("gwm_foe", ClassType::Soldier, 1, glm::vec3(1.0f, 0.0f, 0.0f), Faction::Hostile1);
        TestGameModule::setPerceptionRanges(*scout, 20.0f, 20.0f);
        TestGameModule::setPerceptionRanges(*foe, 20.0f, 20.0f);
        TestGameModule::updatePerception(*_area);

        auto sword2h = makeItem("gwm_2h", kBaseLargeSword);
        scout->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneFoeSlayer));
        scout->attributes().setAbilityScore(Ability::Intelligence, 18); // +4 Foe Slayer
        const int heroAtk = isPureNonForceHero(*scout) ? 2 : 0;
        const int atk = scout->getAttackBonusBreakdown(foe.get(), sword2h.get(), false).total() + heroAtk;
        const int wantDef = 10 + atk + 2;
        foe->attributes().setAbilityScore(Ability::Dexterity, 10 + 2 * (wantDef - 10));

        scout->setForcedNextD20(10); // 10 + atk misses by 2; +4 INT turns to hit
        AttackBuffer b1;
        b1.addGwmRepeatAttack(*scout, *foe, sword2h.get());
        b1.resolve(*scout, *foe);
        EXPECT_TRUE(isAttackSuccessful(b1.result()));
        EXPECT_FALSE(scout->canUseFoeSlayer());

        scout->update(3.5f);
        ASSERT_TRUE(scout->canUseFoeSlayer());
        foe->setCurrentHitPoints(500);
        scout->setForcedNextD20(18); // already hits -> adds +4 INT to 0 STR = 4 dmg
        AttackBuffer b2;
        b2.addGwmRepeatAttack(*scout, *foe, sword2h.get());
        b2.resolve(*scout, *foe);
        b2.signal(*_game, _game->services(), *scout, *foe);
        EXPECT_TRUE(isAttackSuccessful(b2.result()));
        EXPECT_EQ(500 - 4, foe->currentHitPoints());
        EXPECT_FALSE(scout->canUseFoeSlayer());
    }

    // 4. Minor #6: abilityCapstoneSaveBonus(creature) honors BonusFeatEffect via hasEffectiveFeat.
    {
        auto effFort = makeCreature("effSave", ClassType::Soldier, 38);
        const int baseFort = effFort->getFortitudeSave();
        effFort->applyEffect(
            std::make_shared<BonusFeatEffect>(static_cast<FeatType>(tactical_abilities::kFeatCapstoneTitansPower)),
            DurationType::Permanent);
        EXPECT_EQ(baseFort + 6, effFort->getFortitudeSave());
    }
}

TEST_F(Prog1TestFixture, challenger_r2_coop_options_capstone_limit_and_empty_zero_choice_feats) {
    auto soldier = _env.classes->get(ClassType::Soldier);
    auto scout = _env.classes->get(ClassType::Scout);
    ASSERT_TRUE(soldier);
    ASSERT_TRUE(scout);

    // 1. Minor #3: when baseFeatChoices == 0 and no ability capstone is unlocked pre-bump (Lv 39 -> 40),
    //    options.feats must be empty and abilityUnlocksFeats must omit abilities where postChoices == 0.
    {
        auto c39 = makeCreature("lv39_empty_feats", ClassType::Soldier, 39);
        c39->setXP(50 * 49 * 500);
        for (int a = 0; a < 6; ++a) {
            c39->attributes().setAbilityScore(static_cast<Ability>(a), 18);
        }
        c39->attributes().setAbilityScore(Ability::Strength, 19);
        c39->attributes().setAbilityScore(Ability::Constitution, 19);

        auto opts = coopLevelUpOptions(*_env.feats, _engine.gameModule().spells(), *soldier, c39->attributes(), false);
        EXPECT_EQ(0, opts.baseFeatChoices);
        EXPECT_EQ(0, opts.featChoices);
        EXPECT_EQ(1, opts.abilityCapstoneLimit);
        EXPECT_TRUE(opts.feats.empty());
        EXPECT_EQ(0u, opts.abilityUnlocksFeats.count(static_cast<int>(Ability::Dexterity)));
        EXPECT_GT(opts.abilityUnlocksFeats.count(static_cast<int>(Ability::Strength)), 0u);

        std::string jsonStr = coopLevelUpOptionsJson(opts);
        EXPECT_NE(std::string::npos, jsonStr.find("\"abilityCapstoneLimit\":1"));
        EXPECT_NE(std::string::npos, jsonStr.find("\"candidates\":[]"));
    }

    // 2. Minor #2: at Lv 44 -> 45, abilityCapstoneLimit reflects 2 - owned, and validateCoopLevelUp
    //    rejects picking 2 capstones when 1 capstone is already owned alongside a regular feat slot.
    {
        auto c44zero = makeCreature("lv44_zero_cap", ClassType::Soldier, 44);
        auto optsZero = coopLevelUpOptions(*_env.feats, _engine.gameModule().spells(), *soldier, c44zero->attributes(), false);
        EXPECT_EQ(2, optsZero.abilityCapstoneLimit);

        auto c44 = makeCreature("lv44_one_cap", ClassType::Scout, 43);
        c44->attributes().addClassLevels(soldier.get(), 1); // Scout 43 + Soldier 1 = Lv 44; next Soldier lvl 2 gives baseFeatChoices == 1
        c44->setXP(50 * 49 * 500);
        c44->attributes().setAbilityScore(Ability::Strength, 20);
        c44->attributes().setAbilityScore(Ability::Dexterity, 20);
        c44->attributes().setAbilityScore(Ability::Constitution, 20);
        c44->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneTitansPower));

        auto opts = coopLevelUpOptions(*_env.feats, _engine.gameModule().spells(), *soldier, c44->attributes(), false);
        EXPECT_EQ(1, opts.baseFeatChoices);
        EXPECT_EQ(2, opts.featChoices);
        EXPECT_EQ(1, opts.abilityCapstoneLimit);
        EXPECT_NE(std::string::npos, coopLevelUpOptionsJson(opts).find("\"abilityCapstoneLimit\":1"));

        int regularFeat = -1;
        for (const auto &cand : opts.feats) {
            if (!tactical_abilities::isAbilityCapstoneFeat(static_cast<FeatType>(cand.id))) {
                regularFeat = cand.id;
                break;
            }
        }
        ASSERT_GE(regularFeat, 0);

        CoopLevelUpChoice twoCapstones;
        twoCapstones.clazz = static_cast<int>(ClassType::Soldier);
        twoCapstones.feats = {
            tactical_abilities::kFeatCapstoneBlindingAgility,
            tactical_abilities::kFeatCapstoneUnnaturalResilience,
        };
        CreatureAttributes post;
        EXPECT_EQ(net::CommandReject::LevelUpInvalid, validateCoopLevelUp(*_game, *c44, 50, twoCapstones, post));

        CoopLevelUpChoice validMixed;
        validMixed.clazz = static_cast<int>(ClassType::Soldier);
        validMixed.feats = {
            tactical_abilities::kFeatCapstoneBlindingAgility,
            regularFeat,
        };
        EXPECT_EQ(net::CommandReject::None, validateCoopLevelUp(*_game, *c44, 50, validMixed, post));
        EXPECT_TRUE(post.hasFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneBlindingAgility)));
        EXPECT_TRUE(post.hasFeat(static_cast<FeatType>(regularFeat)));
    }
}

TEST_F(Prog1TestFixture, stealth_awareness_checks_use_skill_edge_and_ranged_prone_uses_five_feet) {
    auto resetTrialArea = [&]() {
        _area = _game->newArea();
        TestGameModule::setActiveModuleArea(*_game, _area);
    };

    // 1. Exhaustion L1 gives Disadvantage on observer Awareness and target Stealth; Skill Advantage cancels Exalted Awareness.
    int plainDetections = 0;
    int obsExhaustedDetections = 0;
    int targetExhaustedDetections = 0;
    int targetAdvExaltedDetections = 0;
    int plainExaltedDetections = 0;
    for (uint32_t seed = 2001; seed <= 2120; ++seed) {
        for (int mode = 0; mode < 5; ++mode) {
            resetTrialArea();
            setRandomSeed(seed);
            auto obs = makeCreature("obs", ClassType::Soldier, 38, glm::vec3(5.0f, 0.0f, 0.0f), Faction::Hostile1);
            auto target = makeCreature("sneak", ClassType::Scoundrel, 10, glm::vec3(0.0f), Faction::Player);
            obs->face(*target);
            TestGameModule::setPerceptionRanges(*obs, 20.0f, 20.0f);
            TestGameModule::setPerceptionRanges(*target, 20.0f, 20.0f);
            obs->attributes().setSkillRank(SkillType::Awareness, 10);
            target->attributes().setSkillRank(SkillType::Stealth, 10);
            if (mode == 1) {
                ASSERT_TRUE(obs->applyExhaustionLevels(1));
            } else if (mode == 2) {
                ASSERT_TRUE(target->applyExhaustionLevels(1));
            } else if (mode == 3) {
                obs->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneExaltedAwareness));
            } else if (mode == 4) {
                obs->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneExaltedAwareness));
                target->grantEdge(sw5e::RollKind::Skill, sw5e::Edge::Advantage, 10.0f);
            }
            auto belt = makeItem("stealthBeltEdge", kBaseStealthUnit);
            ASSERT_TRUE(target->equip(InventorySlots::belt, belt));
            ASSERT_TRUE(_game->requestStealth(*target, true, Game::StealthAsk::NoPrompt));
            const bool detected = _area->hasDetectedStealthed(obs->id(), target->id());
            if (detected) {
                if (mode == 0) ++plainDetections;
                else if (mode == 1) ++obsExhaustedDetections;
                else if (mode == 2) ++targetExhaustedDetections;
                else if (mode == 3) ++plainExaltedDetections;
                else ++targetAdvExaltedDetections;
            }
        }
    }
    EXPECT_LT(obsExhaustedDetections, plainDetections);
    EXPECT_GT(targetExhaustedDetections, plainDetections);
    EXPECT_LT(targetAdvExaltedDetections, plainExaltedDetections);

    // 2. Ranged attacker vs SW5e Prone: <= 1.5 m (5 ft) gets Advantage; 1.8 m (> 5 ft) gets Disadvantage.
    resetTrialArea();
    auto sniper = makeCreature("sniper", ClassType::Scoundrel, 10, glm::vec3(1.8f, 0.0f, 0.0f), Faction::Player);
    auto proneTarget = makeCreature("prone", ClassType::Soldier, 10, glm::vec3(0.0f), Faction::Hostile1);
    ASSERT_TRUE(sniper->equip(InventorySlots::rightWeapon, makeItem("blaster", kBaseBlasterPistol)));
    auto swProne = std::make_shared<KnockdownEffect>();
    swProne->setSw5eDerived(true);
    proneTarget->applyEffect(swProne, DurationType::Temporary, 10.0f);
    EXPECT_EQ(sw5e::Edge::Disadvantage, sniper->edgeFor(sw5e::RollKind::Attack, proneTarget.get()));
    sniper->setPosition(glm::vec3(1.2f, 0.0f, 0.0f));
    EXPECT_EQ(sw5e::Edge::Advantage, sniper->edgeFor(sw5e::RollKind::Attack, proneTarget.get()));
}
