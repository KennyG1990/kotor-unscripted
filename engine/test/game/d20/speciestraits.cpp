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

#include <gmock/gmock.h>
#include <gtest/gtest.h>

#include "../../fixtures/engine.h"
#include "../../fixtures/game.h"
#include "../../fixtures/gui.h"
#include "../../fixtures/resource.h"
#include "../../fixtures/scene.h"

#include "reone/game/action/castspellatobject.h"
#include "reone/game/action/usetalentonobject.h"
#include "reone/game/attack.h"
#include "reone/game/companionbrain.h"
#include "reone/game/coopprogress.h"
#include "reone/game/d20/attributes.h"
#include "reone/game/d20/class.h"
#include "reone/game/d20/classes.h"
#include "reone/game/d20/feats.h"
#include "reone/game/d20/skills.h"
#include "reone/game/d20/speciestraits.h"
#include "reone/game/d20/spells.h"
#include "reone/game/d20/sw5erules.h"
#include "reone/game/d20/tacticalabilities.h"
#include "reone/game/effect/damage.h"
#include "reone/game/effect/damageincrease.h"
#include "reone/game/effect/immunity.h"
#include "reone/game/effect/poison.h"
#include "reone/game/game.h"
#include "reone/game/object/area.h"
#include "reone/game/object/creature.h"
#include "reone/game/object/item.h"
#include "reone/game/party.h"
#include "reone/game/reputes.h"
#include "reone/game/species.h"
#include "reone/game/types.h"
#include "reone/graphics/options.h"
#include "reone/graphics/walkmesh.h"
#include "reone/resource/2da.h"
#include "reone/resource/gff.h"
#include "reone/resource/k2merge.h"
#include "reone/resource/provider/textures.h"
#include "reone/resource/strings.h"
#include "reone/scene/collision.h"

#include <numeric>
#include <set>

using namespace reone;
using namespace reone::game;
using namespace reone::graphics;
using namespace reone::resource;
using namespace testing;

namespace {

constexpr int kBaseMeleeSword = 0;
constexpr int kBasePistol = 1;
constexpr int kBaseLightArmorLow = 2;  // baseac 2, dexbonus 5 -> 12+Dex (below Wookiee 13+Dex)
constexpr int kBaseLightArmorHigh = 3; // baseac 5, dexbonus 5 -> 15+Dex (beats Wookiee 13+Dex)
constexpr int kBaseMedArmor = 4;       // baseac 5, dexbonus 2, req ArmourProfMedium
constexpr int kBaseHeavyArmor = 5;     // baseac 8, dexbonus 0, req ArmourProfHeavy
constexpr int kTestForceSpellId = 20;

std::shared_ptr<TwoDA> makeSpeedsTable() {
    TwoDA::Builder b;
    b.columns({"label", "2daname", "walkrate", "runrate"});
    b.row({"PC_Movement", "PLAYER", "2.0", "5.0"});
    return std::shared_ptr<TwoDA>(b.build());
}

void loadFlatWalkmesh(Pathfinder &pf) {
    Walkmesh wm;
    wm.vertices = {
        glm::vec3(-25.0f, -25.0f, 0.0f),
        glm::vec3(25.0f, -25.0f, 0.0f),
        glm::vec3(25.0f, 25.0f, 0.0f),
        glm::vec3(-25.0f, 25.0f, 0.0f)};
    wm.faces = {{0, 1, 2}, {0, 2, 3}};
    wm.materials = {0, 0};
    std::set<uint32_t> walkable {0};
    uniwalkLoadRoom(pf.uni, wm, walkable);
    uniwalkFinalize(pf.uni);
    pf.paths.resize(64);
}

struct SpeciesHarness {
    TestEngine engine;
    NiceMock<scene::MockSceneGraph> sceneGraph;
    StubConsole console;
    std::unique_ptr<Strings> emptyStrings;
    std::unique_ptr<resource::Textures> textures;
    std::unique_ptr<Classes> classes;
    std::unique_ptr<Feats> feats;
    std::vector<std::shared_ptr<TwoDA>> keepAlive;
    std::vector<std::shared_ptr<Spell>> keepSpells;
    std::unique_ptr<Game> game;
    std::shared_ptr<Area> area;

    SpeciesHarness() {
        engine.init();

        auto makeTable = [&](std::vector<std::string> cols, std::vector<std::vector<std::string>> rows) {
            TwoDA::Builder b;
            b.columns(std::move(cols));
            for (auto &r : rows) {
                b.row(std::move(r));
            }
            auto t = std::shared_ptr<TwoDA>(b.build());
            keepAlive.push_back(t);
            return t;
        };

        std::vector<std::vector<std::string>> clsRows;
        for (int i = 0; i <= static_cast<int>(ClassType::Commando); ++i) {
            std::string featCol = (i == static_cast<int>(ClassType::Scoundrel)) ? "scd" : "sol";
            std::string hitDie = (i == static_cast<int>(ClassType::Scoundrel)) ? "6" : (i == static_cast<int>(ClassType::Scout) ? "8" : "10");
            const bool isForce =
                (i >= static_cast<int>(ClassType::JediGuardian) && i <= static_cast<int>(ClassType::JediSentinel)) ||
                (i >= static_cast<int>(ClassType::JediWeaponMaster) && i <= static_cast<int>(ClassType::SithAssassin));
            clsRows.push_back({"1", "2", hitDie, "2", "14", "12", "12", "10", "10", "10",
                               featCol, "cls_st_soldier", "cls_atk_1", featCol, featCol, "",
                               isForce ? "8" : "0", isForce ? "1" : "0", "SOL"});
        }
        auto classes2da = makeTable(
            {"name", "description", "hitdie", "skillpointbase", "str", "dex", "con", "int", "wis", "cha",
             "skillstable", "savingthrowtable", "attackbonustable", "featstable", "featgain", "spellgaintable",
             "forcedie", "spellcaster", "armorclasscolumn"},
            clsRows);
        std::vector<std::vector<std::string>> atkRows, stRows, acRows, fgRows;
        for (int lv = 1; lv <= 20; ++lv) {
            atkRows.push_back({std::to_string(lv)});
            stRows.push_back({std::to_string(lv), std::to_string(2 + lv / 2), std::to_string(lv / 3), std::to_string(lv / 3)});
            acRows.push_back({"0", "0", "0"});
            fgRows.push_back({std::to_string(lv), "1", "1", "1"});
        }
        auto atk1 = makeTable({"bab"}, atkRows);
        auto stSol = makeTable({"level", "fortsave", "refsave", "willsave"}, stRows);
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
                {"FEAT_" + std::to_string(i), "0", "0", "", "", "1", "1", "1", "1", "1", "1", "1",
                 "-1", "-1", "-1", "****", "****", "1", "1", "1", "-1", "****", "****", "****", "****", "****"}));
        }
        appendOwnFeatRows(featCols, featRows);
        auto feat2da = std::make_shared<TwoDA>(featCols, std::move(featRows));
        keepAlive.push_back(feat2da);

        auto baseitems2da = makeTable(
            {"maxattackrange", "crithitmult", "critthreat", "damageflags", "dietoroll",
             "equipableslots", "itemclass", "numdice", "weapontype", "weaponwield",
             "ammunitiontype", "bodyvar", "weaponsize", "reqfeat0", "baseac", "dexbonus"},
            {
                {"1.5", "2", "1", "4", "8", "16", "w_medswrd", "1", "1", "2", "-1", "", "3", "-1", "0", "-1"},
                {"23", "2", "2", "8", "6", "48", "w_blstrpstl", "1", "4", "4", "-1", "", "2", "-1", "0", "-1"},
                {"0", "0", "0", "0", "0", "2", "a_light", "0", "0", "0", "-1", "B", "3", "5", "2", "5"},
                {"0", "0", "0", "0", "0", "2", "a_light", "0", "0", "0", "-1", "B", "3", "5", "5", "5"},
                {"0", "0", "0", "0", "0", "2", "a_medium", "0", "0", "0", "-1", "D", "3", "6", "5", "2"},
                {"0", "0", "0", "0", "0", "2", "a_heavy", "0", "0", "0", "-1", "G", "3", "4", "8", "0"},
            });
        auto speeds2da = makeSpeedsTable();
        keepAlive.push_back(speeds2da);

        ON_CALL(engine.resourceModule().strings(), getText(_)).WillByDefault(Return("SpeciesTest"));
        ON_CALL(engine.resourceModule().twoDas(), get(_)).WillByDefault(Invoke([=](const std::string &res) -> std::shared_ptr<TwoDA> {
            if (res == "classes") return classes2da;
            if (res == "cls_atk_1") return atk1;
            if (res == "cls_st_soldier") return stSol;
            if (res == "acbonus") return acbonus;
            if (res == "featgain") return featgain;
            if (res == "skills") return skills;
            if (res == "feat") return feat2da;
            if (res == "baseitems") return baseitems2da;
            if (res == "creaturespeed") return speeds2da;
            return nullptr;
        }));

        classes = std::make_unique<Classes>(engine.resourceModule().strings(), engine.resourceModule().twoDas());
        auto *clsPtr = classes.get();
        ON_CALL(engine.gameModule().classes(), get(_)).WillByDefault(Invoke([clsPtr](ClassType t) {
            return clsPtr->get(t);
        }));

        textures = std::make_unique<resource::Textures>(engine.options().graphics, engine.resourceModule().services().resources);
        emptyStrings = std::make_unique<Strings>();
        feats = std::make_unique<Feats>(*textures, *emptyStrings, engine.resourceModule().twoDas());
        feats->init();
        auto *featsPtr = feats.get();
        ON_CALL(engine.gameModule().feats(), get(_)).WillByDefault(Invoke([featsPtr](FeatType ft) {
            return featsPtr->get(ft);
        }));

        ON_CALL(engine.sceneModule().graphs(), get(_)).WillByDefault(ReturnRef(sceneGraph));
        ON_CALL(sceneGraph, testWalk(_, _, _, _)).WillByDefault(Return(false));
        ON_CALL(sceneGraph, testElevation(_, _))
            .WillByDefault(Invoke([](const glm::vec3 &pos, scene::Collision &col) {
                col.intersection = pos;
                col.intersection.z = 0.0f;
                col.material = 0;
                col.user = nullptr;
                return true;
            }));

        auto isHostileFaction = [](Faction f) {
            return f == Faction::Hostile1 || f == Faction::Hostile2;
        };
        ON_CALL(engine.gameModule().reputes(), getIsEnemy(An<const Creature &>(), An<const Creature &>()))
            .WillByDefault(Invoke([isHostileFaction](const Creature &a, const Creature &b) {
                return isHostileFaction(a.faction()) != isHostileFaction(b.faction());
            }));

        auto regSpell = [&](int sid, int userType, int fp, bool hostile, float range, uint32_t category = 0) {
            auto sp = std::make_shared<Spell>();
            sp->type = static_cast<SpellType>(sid);
            sp->name = tactical_abilities::isCustomAbility(sid) ? tactical_abilities::abilityName(sid) : "Cure";
            sp->userType = userType;
            sp->forcePoints = fp;
            sp->hostile = hostile;
            sp->range = range;
            sp->category = category;
            keepSpells.push_back(sp);
            ON_CALL(engine.gameModule().spells(), get(static_cast<SpellType>(sid))).WillByDefault(Return(sp));
        };
        regSpell(kTestForceSpellId, 1, 10, false, 10.0f);
        for (int sid = tactical_abilities::kFirstAbility; sid <= tactical_abilities::kLastAbility; ++sid) {
            regSpell(sid, 1, 0, false, 12.0f);
        }
        for (int sid = tactical_abilities::kFirstGadgetSpell; sid <= tactical_abilities::kLastPhase1GadgetSpell; ++sid) {
            regSpell(sid, 6, 0, sid != tactical_abilities::kGadgetJumpJet && sid != tactical_abilities::kGadgetKoltoDispenser, 18.0f);
        }
        regSpell(tactical_abilities::kSpeciesLeonineAgility, 1, 0, false, 0.0f, 0x1801u);
        regSpell(tactical_abilities::kSpeciesAggressive, 1, 0, true, 28.0f, 0x1102u);
        regSpell(tactical_abilities::kSpeciesInkCloud, 1, 0, true, 10.0f, 0x1102u);
        regSpell(tactical_abilities::kSpeciesFearsomeRoar, 1, 0, true, 10.0f, 0x1102u);
        regSpell(tactical_abilities::kSpeciesVenomousClaws, 1, 0, true, 3.0f, 0x1102u);

        game = std::make_unique<Game>(GameID::KotOR, "", engine.options(), engine.services(), console);
        game->initLocalServices();
        area = game->newArea();
        TestGameModule::setActiveModuleArea(*game, area);
        loadFlatWalkmesh(area->pathfinder());
    }

    std::shared_ptr<Creature> spawnActor(
        const std::string &tag,
        const glm::vec3 &pos,
        Faction faction,
        ClassType clsType = ClassType::Soldier,
        int level = 1,
        std::string speciesId = "") {
        auto cr = game->newCreature();
        cr->setTag(tag);
        cr->setName(tag);
        cr->setFaction(faction);
        cr->setWalkRate(0);
        cr->setPosition(pos);
        cr->attributes().addClassLevels(classes->get(clsType).get(), level);
        for (int a = 0; a < 6; ++a) {
            cr->attributes().setAbilityScore(static_cast<Ability>(a), 10);
        }
        cr->setMaxHitPoints(level * 10);
        cr->setCurrentHitPoints(level * 10);
        area->add(cr);
        if (!speciesId.empty()) {
            SpeciesLook look;
            look.speciesId = speciesId;
            cr->setSpeciesLook(look);
        }
        return cr;
    }

    std::shared_ptr<Item> makeItem(const std::string &tag, int baseItem) {
        auto gff = Gff::Builder()
                       .field(Gff::Field::newCExoString("Tag", tag))
                       .field(Gff::Field::newInt("BaseItem", baseItem))
                       .field(Gff::Field::newWord("StackSize", 1))
                       .build();
        auto item = game->newItem();
        item->deserialize(*gff, SerializedIdentityContext::templateResource());
        return item;
    }
};

} // namespace

TEST(SpeciesTraitsTest, all_23_playable_species_covered_with_valid_asi_and_unknown_null) {
    EXPECT_EQ(nullptr, speciesTraits(""));
    EXPECT_EQ(nullptr, speciesTraits("ewok_unknown"));

    const auto &playable = allPlayableSpecies();
    const auto &specs = allSpeciesTraits();
    EXPECT_EQ(playable.size(), specs.size());
    EXPECT_EQ(24u, specs.size());

    for (const auto &sp : playable) {
        const SpeciesTraitsSpec *tr = speciesTraits(sp.id);
        ASSERT_NE(nullptr, tr) << "Missing traits for playable species: " << sp.id;
        EXPECT_EQ(sp.id, tr->speciesId);
        if (!tr->versatileAbilityBonus) {
            int sum = 0;
            for (int v : tr->abilityBonus) {
                EXPECT_TRUE(v == 0 || v == 1 || v == 2);
                sum += v;
            }
            EXPECT_EQ(3, sum) << sp.id;
        }
    }

    // Case-insensitive lookup and Human versatile +2/+1 selection.
    const auto *wookiee = speciesTraits("  WOOKIEE ");
    ASSERT_NE(nullptr, wookiee);
    EXPECT_EQ(13, wookiee->naturalArmorBase);
    EXPECT_EQ(4, wookiee->unarmedDieSides);
    EXPECT_FALSE(wookiee->unarmedFinesse);

    const auto *human = speciesTraits("Human");
    ASSERT_NE(nullptr, human);
    EXPECT_TRUE(human->hasDefiant);
    EXPECT_TRUE(human->humanFlexibleSkill);
    std::array<int, 6> scoundrelBase {10, 16, 12, 10, 8, 14};
    EXPECT_EQ(2, speciesAbilityBonusFor(*human, scoundrelBase, Ability::Dexterity));
    EXPECT_EQ(1, speciesAbilityBonusFor(*human, scoundrelBase, Ability::Charisma));
    EXPECT_EQ(0, speciesAbilityBonusFor(*human, scoundrelBase, Ability::Strength));
}

TEST(SpeciesTraitsTest, proficiency_bonus_scales_across_levels) {
    EXPECT_EQ(2, speciesProficiencyBonus(1));
    EXPECT_EQ(2, speciesProficiencyBonus(4));
    EXPECT_EQ(3, speciesProficiencyBonus(5));
    EXPECT_EQ(4, speciesProficiencyBonus(9));
    EXPECT_EQ(5, speciesProficiencyBonus(13));
    EXPECT_EQ(6, speciesProficiencyBonus(17));
    EXPECT_EQ(6, speciesProficiencyBonus(30));
}

TEST(SpeciesTraitsEngineTest, disabled_toggle_keeps_baseline_cosmetic_parity) {
    SpeciesHarness h;
    EXPECT_FALSE(h.game->speciesTraitsEnabled());
    auto wookiee = h.spawnActor("WookieePC", glm::vec3(0.0f), Faction::Player, ClassType::Soldier, 1, "wookiee");
    auto rakata = h.spawnActor("RakataPC", glm::vec3(2.0f, 0.0f, 0.0f), Faction::Player, ClassType::Soldier, 1, "rakata");
    auto cathar = h.spawnActor("CatharPC", glm::vec3(4.0f, 0.0f, 0.0f), Faction::Player, ClassType::Soldier, 1, "cathar");

    EXPECT_EQ(nullptr, wookiee->activeSpeciesTraits());
    EXPECT_EQ(10, wookiee->getEffectiveAbilityScore(Ability::Strength));
    EXPECT_EQ(10, wookiee->maxHitPoints());
    EXPECT_EQ(10, wookiee->getDefense());
    EXPECT_EQ(0u, wookiee->speciesSkillMask());
    EXPECT_FALSE(cathar->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kSpeciesLeonineAgility)));
    EXPECT_FALSE(rakata->isForceInsensitiveSpecies());
}

TEST(SpeciesTraitsEngineTest, natural_armor_hp_proficiencies_and_finesse_follow_rules_without_stacking) {
    SpeciesHarness h;
    h.game->setSpeciesTraitsEnabled(true);

    // Wookiee: Str+2 Con+1 (Con 11 -> +0), Claws 1d4 no finesse, Natural Armor 13+Dex, Persuade.
    auto wookiee = h.spawnActor("Wook", glm::vec3(0.0f), Faction::Player, ClassType::Soldier, 4, "wookiee");
    wookiee->attributes().setAbilityScore(Ability::Dexterity, 16); // +3
    wookiee->attributes().addFeat(FeatType::ArmourProfLight);
    wookiee->attributes().addFeat(FeatType::ArmourProfMedium);
    wookiee->attributes().addFeat(FeatType::ArmourProfHeavy);

    EXPECT_EQ(12, wookiee->getEffectiveAbilityScore(Ability::Strength));
    EXPECT_EQ(11, wookiee->getEffectiveAbilityScore(Ability::Constitution));
    // Tier 2 fixed-attire Wookiee unarmored -> 13 + 3 = 16.
    EXPECT_EQ(16, wookiee->getDefense());
    EXPECT_EQ(0u, wookiee->originSkillMask());
    EXPECT_TRUE(wookiee->hasSkillProficiency(SkillType::Persuade));

    // Weak light armor (2 + 3 = 15): Natural Armor floor 16 wins without stacking.
    auto lowLight = h.makeItem("low_lgt", kBaseLightArmorLow);
    ASSERT_TRUE(wookiee->equip(InventorySlots::body, lowLight));
    EXPECT_EQ(16, wookiee->getDefense());

    // Strong light armor (5 + 3 = 18): Armor wins cleanly, zero stacking.
    auto highLight = h.makeItem("hi_lgt", kBaseLightArmorHigh);
    ASSERT_TRUE(wookiee->replaceEquipment(InventorySlots::body, highLight, *wookiee));
    EXPECT_EQ(18, wookiee->getDefense());

    // Medium/Heavy armor: natural armor gives 0 bonus (Med 5 + min(Dex 3, cap 2) = 17).
    auto medArm = h.makeItem("med_arm", kBaseMedArmor);
    ASSERT_TRUE(wookiee->replaceEquipment(InventorySlots::body, medArm, *wookiee));
    EXPECT_EQ(17, wookiee->getDefense());

    // Heavy armor: 8 + 0 = 18, zero natural armor.
    auto heavyArm = h.makeItem("hvy_arm", kBaseHeavyArmor);
    ASSERT_TRUE(wookiee->replaceEquipment(InventorySlots::body, heavyArm, *wookiee));
    EXPECT_EQ(18, wookiee->getDefense());

    // Switch to Trandoshan (Natural Armor 12+Dex) and check unarmored floor without stacking.
    wookiee->takeEquippedItem(heavyArm);
    SpeciesLook trandLook;
    trandLook.speciesId = "trandoshan";
    wookiee->setSpeciesLook(trandLook);
    EXPECT_EQ(15, wookiee->getDefense()); // 12 + 3

    // Zabrak & Gran +1 HP/lvl stacks with Toughness; switching species does not accumulate.
    auto hpTest = h.spawnActor("HpGuy", glm::vec3(2.0f, 0.0f, 0.0f), Faction::Player, ClassType::Soldier, 5, "zabrak");
    hpTest->attributes().addFeat(FeatType::Toughness);
    hpTest->syncSpeciesTraitsState();
    // Zabrak: Con 10+2=12 (+1/lvl*5 = +5), Toughness (+1*5 = +5), Zabrak (+1*5 = +5), base 50 -> 65.
    EXPECT_EQ(65, hpTest->maxHitPoints());
    SpeciesLook humanLook;
    humanLook.speciesId = "human";
    hpTest->setSpeciesLook(humanLook);
    // Human (Con 10 -> +0): base 50 + Toughness 5 = 55 (no leftover Zabrak HP).
    EXPECT_EQ(55, hpTest->maxHitPoints());

    // Unarmed finesse: Cathar uses Dex when higher than Str, Wookiee keeps Str.
    auto cathar = h.spawnActor("Cathar", glm::vec3(4.0f, 0.0f, 0.0f), Faction::Player, ClassType::Soldier, 1, "cathar");
    cathar->attributes().setAbilityScore(Ability::Strength, 10);
    cathar->attributes().setAbilityScore(Ability::Dexterity, 16); // +2 = 18 -> +4 mod
    EXPECT_EQ(4, cathar->getAttackBonusBreakdown(nullptr, nullptr, false).dexterityModifier);
    EXPECT_EQ(4, cathar->getPhysicalDamageBonus(nullptr, false));

    // Martial/Armor proficiency feats: Chiss has Light/Medium/Blaster/Rifle; Echani has Light/Melee.
    auto chiss = h.spawnActor("Chiss", glm::vec3(6.0f, 0.0f, 0.0f), Faction::Player, ClassType::Scoundrel, 1, "chiss");
    EXPECT_TRUE(chiss->hasEffectiveFeat(FeatType::ArmourProfLight));
    EXPECT_TRUE(chiss->hasEffectiveFeat(FeatType::ArmourProfMedium));
    EXPECT_TRUE(chiss->hasEffectiveFeat(FeatType::WeaponProficiencyBlaster));
    EXPECT_TRUE(chiss->hasEffectiveFeat(FeatType::WeaponProficiencyBlasterRifle));
    EXPECT_FALSE(chiss->hasEffectiveFeat(FeatType::ArmourProfHeavy));
}

TEST(SpeciesTraitsEngineTest, poison_disease_sonic_and_gadget_save_edges_plus_halved_poison_dmg) {
    SpeciesHarness h;
    h.game->setSpeciesTraitsEnabled(true);

    auto twilek = h.spawnActor("Twi", glm::vec3(0.0f), Faction::Player, ClassType::Soldier, 1, "twilek");
    EXPECT_EQ(sw5e::Edge::Advantage, twilek->edgeFor(sw5e::RollKind::Save, nullptr, 1, SavingThrowType::Poison));
    EXPECT_EQ(sw5e::Edge::Advantage, twilek->edgeFor(sw5e::RollKind::Save, nullptr, 1, SavingThrowType::Disease));

    PoisonProfile profile;
    profile.saveDC = 99; // fail Fortitude save deterministically to verify halved poison dose damage
    profile.duration = 10.0f;
    profile.period = 3.0f;
    profile.hitPointDamage = 8;
    auto poison = std::make_shared<PoisonEffect>(Poison::DamageMild, profile);
    const int hpBefore = twilek->currentHitPoints();
    twilek->setForcedNextD20(1);
    twilek->applyEffect(poison, DurationType::Temporary, 10.0f);
    twilek->update(3.1f);
    EXPECT_EQ(hpBefore - 4, twilek->currentHitPoints());

    auto bith = h.spawnActor("Bith", glm::vec3(2.0f, 0.0f, 0.0f), Faction::Player, ClassType::Soldier, 1, "bith");
    EXPECT_EQ(sw5e::Edge::Disadvantage, bith->edgeFor(sw5e::RollKind::Save, nullptr, 1, SavingThrowType::Sonic));

    // Chiss & Rakata gain Advantage against GEAR-1 gadget Overload saves.
    auto chiss = h.spawnActor("Chiss", glm::vec3(4.0f, 0.0f, 0.0f), Faction::Hostile1, ClassType::Soldier, 1, "chiss");
    chiss->setForcedNextD20(20);
    EXPECT_TRUE(chiss->rollSavingThrowVersus(
        2, 5, SavingThrowType::None, twilek.get(),
        tactical_abilities::CcCategory::None, false, 0, tactical_abilities::kGadgetOverload));
}

TEST(SpeciesTraitsEngineTest, savage_attacks_surprise_attack_regenerative_saving_face_defiant_and_second_heart) {
    SpeciesHarness h;
    h.game->setSpeciesTraitsEnabled(true);

    // 1. Weequay Savage Attacks: melee crit deals more than base crit via extra weapon die.
    auto weequay = h.spawnActor("Wee", glm::vec3(0.0f), Faction::Player, ClassType::Soldier, 10, "weequay");
    auto foe = h.spawnActor("Target", glm::vec3(1.5f, 0.0f, 0.0f), Faction::Hostile1, ClassType::Soldier, 5);
    foe->setMaxHitPoints(200);
    foe->setCurrentHitPoints(200);
    auto sword = h.makeItem("sword1", kBaseMeleeSword); // 1d8, x2 crit
    ASSERT_TRUE(weequay->equip(InventorySlots::rightWeapon, sword));
    weequay->setForcedNextD20(20);
    {
        AttackBuffer buf;
        buf.addPhysicalAttacks(*weequay, *foe);
        ASSERT_EQ(AttackResultType::CriticalHit, buf.result());
        buf.resolve(*weequay, *foe);
        buf.signal(*h.game, h.engine.services(), *weequay, *foe);
        // 2x 1d8 (min 2) + Savage 1d8 (min 1) = min 3 damage dice even at 0 Str.
        EXPECT_GE(200 - foe->currentHitPoints(), 3);
    }

    // 2. Mirialan Surprise Attack +2d6 on target !isInCombat() once per combat.
    auto miri = h.spawnActor("Miri", glm::vec3(5.0f, 0.0f, 0.0f), Faction::Player, ClassType::Soldier, 5, "mirialan");
    auto sleepFoe = h.spawnActor("SleepFoe", glm::vec3(6.5f, 0.0f, 0.0f), Faction::Hostile1, ClassType::Soldier, 1);
    sleepFoe->setMaxHitPoints(100);
    sleepFoe->setCurrentHitPoints(100);
    miri->setForcedNextD20(19);
    EXPECT_TRUE(miri->surpriseAttackAvailable());
    {
        AttackBuffer buf;
        buf.addPhysicalAttacks(*miri, *sleepFoe);
        ASSERT_TRUE(isAttackSuccessful(buf.result()));
        buf.resolve(*miri, *sleepFoe);
        buf.signal(*h.game, h.engine.services(), *miri, *sleepFoe);
        EXPECT_FALSE(miri->surpriseAttackAvailable());
        EXPECT_LE(sleepFoe->currentHitPoints(), 97); // 1d4+2d6 >= 3 dmg
    }
    miri->cancelCombat();
    EXPECT_TRUE(miri->surpriseAttackAvailable());

    // 3. Trandoshan Regenerative reaction + Half Hit-Dice refill on Long Rest.
    auto trand = h.spawnActor("Trand", glm::vec3(-4.0f, 0.0f, 0.0f), Faction::Player, ClassType::Soldier, 6, "trandoshan");
    auto *hdPool = trand->chargePool(sw5e::kSpeciesHitDicePoolId);
    ASSERT_TRUE(hdPool);
    EXPECT_EQ(6, hdPool->max);
    EXPECT_EQ(6, hdPool->current);
    trand->damage(8, nullptr);
    EXPECT_EQ(5, trand->chargePool(sw5e::kSpeciesHitDicePoolId)->current);
    // Spend remaining down to 1/6 and test Long Rest half refill (+3 -> 4/6).
    EXPECT_TRUE(trand->spendCharge(sw5e::kSpeciesHitDicePoolId, 4));
    EXPECT_EQ(1, trand->chargePool(sw5e::kSpeciesHitDicePoolId)->current);
    trand->onRested(sw5e::RestKind::Long);
    EXPECT_EQ(4, trand->chargePool(sw5e::kSpeciesHitDicePoolId)->current);

    // 4. Saving Face (+allies within 9m, max 5) turns missed roll into hit and preserves charge if hopeless.
    auto ally1 = h.spawnActor("Ally1", glm::vec3(-3.0f, 0.0f, 0.0f), Faction::Player);
    auto ally2 = h.spawnActor("Ally2", glm::vec3(-2.0f, 0.0f, 0.0f), Faction::Player);
    EXPECT_NE(nullptr, trand->chargePool(sw5e::kSpeciesSavingFacePoolId));
    // Miss by 10 when max +5 cannot save it -> charge preserved.
    auto noTurn = trand->applyRollHooks(sw5e::RollKind::Save, sw5e::D20Roll {5, 5, 0, sw5e::Edge::None}, nullptr, 1, 0, 15, false, false, true);
    EXPECT_EQ(0, noTurn.bonus);
    EXPECT_EQ(1, trand->chargePool(sw5e::kSpeciesSavingFacePoolId)->current);
    // Miss by 2 with 2+ allies within 9m -> Saving Face turns it and consumes charge.
    auto turned = trand->applyRollHooks(sw5e::RollKind::Save, sw5e::D20Roll {10, 10, 0, sw5e::Edge::None}, nullptr, 1, 0, 12, false, false, true);
    EXPECT_TRUE(turned.hookApplied);
    EXPECT_GE(turned.bonus, 2);
    EXPECT_EQ(0, trand->chargePool(sw5e::kSpeciesSavingFacePoolId)->current);

    // 5. Defiant (Human): lends +1d4 on failed roll within gap 1..4; refills on Short Rest.
    auto human = h.spawnActor("Hum", glm::vec3(-1.0f, 0.0f, 0.0f), Faction::Player, ClassType::Soldier, 1, "human");
    auto defRes = ally1->applyRollHooks(sw5e::RollKind::Attack, sw5e::D20Roll {11, 11, 0, sw5e::Edge::None}, foe.get(), 0, 0, 14, false, false, true);
    EXPECT_TRUE(defRes.hookApplied);
    EXPECT_GE(defRes.bonus, 1);
    EXPECT_LE(defRes.bonus, 4);
    EXPECT_EQ(0, human->chargePool(sw5e::kSpeciesDefiantPoolId)->current);
    human->onRested(sw5e::RestKind::Short);
    EXPECT_EQ(1, human->chargePool(sw5e::kSpeciesDefiantPoolId)->current);

    // 6. Zabrak Second Heart + Dark Regenerate one-cheat-death-per-long-rest mutex (both orders).
    auto zab = h.spawnActor("Zab", glm::vec3(10.0f, 0.0f, 0.0f), Faction::Player, ClassType::Soldier, 3, "zabrak");
    zab->damage(500, nullptr); // Second Heart rescues at 1 HP
    EXPECT_FALSE(zab->isDead());
    EXPECT_EQ(1, zab->currentHitPoints());
    EXPECT_TRUE(zab->darkRegenCheatUsed());
    // Casting Dark Regenerate without a Long Rest cannot grant another cheat-death.
    zab->activateDarkRegenerate(15.0f);
    zab->damage(500, nullptr);
    EXPECT_TRUE(zab->isDead());

    // Reverse order: active Dark Regenerate triggers first (25% HP) and locks Second Heart until Long Rest.
    auto zab2 = h.spawnActor("Zab2", glm::vec3(12.0f, 0.0f, 0.0f), Faction::Player, ClassType::Soldier, 3, "zabrak");
    zab2->activateDarkRegenerate(15.0f);
    zab2->damage(500, nullptr);
    EXPECT_FALSE(zab2->isDead());
    EXPECT_GT(zab2->currentHitPoints(), 1);
    zab2->damage(500, nullptr);
    EXPECT_TRUE(zab2->isDead()); // Second Heart blocked in same long rest
}

TEST(SpeciesTraitsEngineTest, activated_abilities_cooldowns_gates_and_effect_delivery) {
    SpeciesHarness h;
    h.game->setSpeciesTraitsEnabled(true);

    // 1. Cathar Leonine Agility: doubles run speed for 3s, requires 3s stand still to recharge.
    auto cathar = h.spawnActor("Cat", glm::vec3(0.0f), Faction::Player, ClassType::Soldier, 1, "cathar");
    const float baseSpeed = cathar->runSpeed();
    auto leoSpell = h.engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kSpeciesLeonineAgility));
    ASSERT_TRUE(leoSpell);
    auto rLeo = tactical_abilities::executeCustomAbility(*h.game, *cathar, cathar, *leoSpell, false);
    ASSERT_TRUE(rLeo.ok);
    EXPECT_NEAR(baseSpeed * 2.0f, cathar->runSpeed(), 0.05f);
    EXPECT_FALSE(cathar->leonineAgilityReady());
    EXPECT_FALSE(tactical_abilities::executeCustomAbility(*h.game, *cathar, cathar, *leoSpell, false).ok);
    // Moving resets standstill timer.
    cathar->update(0.016f);
    cathar->update(2.0f);
    cathar->setPosition(glm::vec3(2.0f, 0.0f, 0.0f));
    cathar->update(1.0f);
    EXPECT_FALSE(cathar->leonineAgilityReady());
    // Standing still 3.0s recharges.
    cathar->update(3.1f);
    EXPECT_TRUE(cathar->leonineAgilityReady());

    // 2. Quarren Ink Cloud: 3m cone Fortitude save -> BlindEffect; consumes prof bonus per Long Rest.
    auto quarren = h.spawnActor("Quar", glm::vec3(0.0f, 5.0f, 0.0f), Faction::Player, ClassType::Soldier, 1, "quarren");
    auto foeNear = h.spawnActor("FoeNear", glm::vec3(0.0f, 7.0f, 0.0f), Faction::Hostile1, ClassType::Soldier, 1);
    foeNear->setForcedNextD20(1);
    quarren->face(*foeNear);
    auto inkSpell = h.engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kSpeciesInkCloud));
    ASSERT_TRUE(inkSpell);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*h.game, *quarren, foeNear, *inkSpell, false).ok);
    EXPECT_TRUE(foeNear->isBlind());
    EXPECT_EQ(1, quarren->chargePool(sw5e::kSpeciesInkCloudPoolId)->current);

    // 3. Tusken Aggressive (2x speed toward target, 3s CD) + Fearsome Roar (1/Long Rest) + Tech-Impaired.
    auto tusken = h.spawnActor("Tusk", glm::vec3(10.0f, 0.0f, 0.0f), Faction::Player, ClassType::Soldier, 1, "tusken");
    auto foeFar = h.spawnActor("FoeFar", glm::vec3(14.0f, 0.0f, 0.0f), Faction::Hostile1, ClassType::Soldier, 1);
    foeFar->setForcedNextD20(1);
    auto aggSpell = h.engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kSpeciesAggressive));
    auto roarSpell = h.engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kSpeciesFearsomeRoar));
    auto jumpGadget = h.engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kGadgetJumpJet));
    ASSERT_TRUE(aggSpell && roarSpell && jumpGadget);
    EXPECT_EQ("tech-impaired", tactical_abilities::executeCustomAbility(*h.game, *tusken, tusken, *jumpGadget, false).reason);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*h.game, *tusken, foeFar, *aggSpell, false).ok);
    EXPECT_NEAR(baseSpeed * 2.0f, tusken->runSpeed(), 0.05f);
    EXPECT_GT(tusken->abilityCooldownRemaining(tactical_abilities::kSpeciesAggressive), 0.0f);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*h.game, *tusken, foeFar, *roarSpell, false).ok);
    EXPECT_TRUE(foeFar->hasEffect(EffectType::Horrified));
    EXPECT_FALSE(tactical_abilities::executeCustomAbility(*h.game, *tusken, foeFar, *roarSpell, false).ok);

    // 4. Rakata Force-Insensitive blocks Force spells & 0 FP while allowing non-Force custom abilities.
    auto rakata = h.spawnActor("Rak", glm::vec3(-10.0f, 0.0f, 0.0f), Faction::Player, ClassType::JediGuardian, 3, "rakata");
    rakata->addBaseForcePoints(50);
    EXPECT_EQ(0, rakata->maxForcePoints());
    auto cure = h.engine.gameModule().spells().get(static_cast<SpellType>(kTestForceSpellId));
    auto tutaminis = h.engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kTutaminis));
    ASSERT_TRUE(cure && tutaminis);
    EXPECT_FALSE(tactical_abilities::executeCustomAbility(*h.game, *rakata, rakata, *tutaminis, false).ok);
    auto action = h.game->newAction<CastSpellAtObjectAction>(cure, rakata, std::nullopt);
    rakata->addAction(action);
    rakata->update(0.016f);
    EXPECT_TRUE(action->isCompleted());
    EXPECT_EQ(0, rakata->maxForcePoints());
}

TEST(SpeciesTraitsEngineTest, companion_brain_guards_species_abilities_and_story_levelup) {
    SpeciesHarness h;
    h.game->setSpeciesTraitsEnabled(true);

    auto queuedSpellId = [](const Creature &c) -> int {
        for (const auto &act : c.actions()) {
            if (act->type() == ActionType::CastSpellAtObject) {
                if (auto cs = std::dynamic_pointer_cast<CastSpellAtObjectAction>(act)) {
                    if (cs->spell()) {
                        return static_cast<int>(cs->spell()->type);
                    }
                }
            } else if (act->type() == ActionType::UseTalentOnObject) {
                if (auto ut = std::dynamic_pointer_cast<UseTalentOnObjectAction>(act)) {
                    if (auto cs = std::dynamic_pointer_cast<CastSpellAtObjectAction>(ut->subAction())) {
                        if (cs->spell()) {
                            return static_cast<int>(cs->spell()->type);
                        }
                    }
                }
            }
        }
        return -1;
    };

    auto leader = h.spawnActor("Leader", glm::vec3(0.0f), Faction::Player, ClassType::Soldier, 4);
    h.game->party().addMember(kNpcPlayer, leader);

    auto foe = h.spawnActor("FoeA", glm::vec3(8.0f, 0.0f, 0.0f), Faction::Hostile1, ClassType::Soldier, 5);
    foe->setMaxHitPoints(200);
    foe->setCurrentHitPoints(200);
    leader->setObjectSeen(foe, true);

    // 1. Cathar Leonine Agility: picks at 8m when ready, skips when not ready, skips when foe in melee reach.
    auto cathar = h.spawnActor("CbCat", glm::vec3(0.0f, 1.0f, 0.0f), Faction::Player, ClassType::Soldier, 2, "cathar");
    h.game->party().addAvailableMember(0, cathar);
    ASSERT_TRUE(h.game->party().addMember(0, cathar));
    companion::runCompanionBrainRound(*h.game, *cathar);
    EXPECT_EQ(tactical_abilities::kSpeciesLeonineAgility, queuedSpellId(*cathar));

    cathar->clearAllActions();
    cathar->consumeLeonineAgility();
    companion::runCompanionBrainRound(*h.game, *cathar);
    EXPECT_NE(tactical_abilities::kSpeciesLeonineAgility, queuedSpellId(*cathar));

    cathar->clearAllActions();
    cathar->update(3.1f); // recharge standstill without walking
    ASSERT_TRUE(cathar->leonineAgilityReady());
    cathar->setPosition(glm::vec3(7.0f, 0.0f, 0.0f)); // within melee reach
    cathar->clearAllActions();
    companion::runCompanionBrainRound(*h.game, *cathar);
    EXPECT_NE(tactical_abilities::kSpeciesLeonineAgility, queuedSpellId(*cathar));
    h.game->party().removeMember(0);

    // 2. Quarren Ink Cloud: skips beyond 3m (0/16), picks within 3m (within 64 rounds), skips at 0 charges, refills on Long Rest.
    auto quarren = h.spawnActor("CbQuar", glm::vec3(0.0f, 0.0f, 0.0f), Faction::Player, ClassType::Soldier, 2, "quarren");
    h.game->party().addAvailableMember(1, quarren);
    ASSERT_TRUE(h.game->party().addMember(1, quarren));
    for (int i = 0; i < 16; ++i) {
        quarren->clearAllActions();
        companion::runCompanionBrainRound(*h.game, *quarren);
        EXPECT_NE(tactical_abilities::kSpeciesInkCloud, queuedSpellId(*quarren));
    }
    quarren->setPosition(glm::vec3(6.2f, 0.0f, 0.0f)); // 1.8m <= 3.0m
    bool pickedInk = false;
    for (int i = 0; i < 64 && !pickedInk; ++i) {
        quarren->clearAllActions();
        companion::runCompanionBrainRound(*h.game, *quarren);
        pickedInk = (queuedSpellId(*quarren) == tactical_abilities::kSpeciesInkCloud);
    }
    EXPECT_TRUE(pickedInk);
    ASSERT_TRUE(quarren->spendCharge(sw5e::kSpeciesInkCloudPoolId, quarren->chargePool(sw5e::kSpeciesInkCloudPoolId)->current));
    for (int i = 0; i < 16; ++i) {
        quarren->clearAllActions();
        companion::runCompanionBrainRound(*h.game, *quarren);
        EXPECT_NE(tactical_abilities::kSpeciesInkCloud, queuedSpellId(*quarren));
    }
    quarren->onRested(sw5e::RestKind::Long);
    bool pickedInkAfterRest = false;
    for (int i = 0; i < 64 && !pickedInkAfterRest; ++i) {
        quarren->clearAllActions();
        companion::runCompanionBrainRound(*h.game, *quarren);
        pickedInkAfterRest = (queuedSpellId(*quarren) == tactical_abilities::kSpeciesInkCloud);
    }
    EXPECT_TRUE(pickedInkAfterRest);
    h.game->party().removeMember(1);

    // 3. Tusken Aggressive & Fearsome Roar: picks when eligible, skips on cooldown / out-of-reach / 0 charges.
    auto tusken = h.spawnActor("CbTusk", glm::vec3(2.0f, 0.0f, 0.0f), Faction::Player, ClassType::Soldier, 2, "tusken");
    h.game->party().addAvailableMember(2, tusken);
    ASSERT_TRUE(h.game->party().addMember(2, tusken));
    ASSERT_TRUE(tusken->spendCharge(sw5e::kSpeciesFearsomeRoarPoolId, 1)); // isolate Aggressive
    bool pickedAgg = false;
    for (int i = 0; i < 64 && !pickedAgg; ++i) {
        tusken->clearAllActions();
        companion::runCompanionBrainRound(*h.game, *tusken);
        pickedAgg = (queuedSpellId(*tusken) == tactical_abilities::kSpeciesAggressive);
    }
    EXPECT_TRUE(pickedAgg);
    tusken->startAbilityCooldown(tactical_abilities::kSpeciesAggressive, 3.0f);
    for (int i = 0; i < 16; ++i) {
        tusken->clearAllActions();
        companion::runCompanionBrainRound(*h.game, *tusken);
        EXPECT_NE(tactical_abilities::kSpeciesAggressive, queuedSpellId(*tusken));
    }
    tusken->update(3.5f);
    tusken->setPosition(glm::vec3(6.8f, 0.0f, 0.0f)); // already in melee reach -> skip Aggressive
    for (int i = 0; i < 16; ++i) {
        tusken->clearAllActions();
        companion::runCompanionBrainRound(*h.game, *tusken);
        EXPECT_NE(tactical_abilities::kSpeciesAggressive, queuedSpellId(*tusken));
    }
    tusken->startAbilityCooldown(tactical_abilities::kSpeciesAggressive, 3.0f);
    tusken->onRested(sw5e::RestKind::Long);
    tusken->startAbilityCooldown(tactical_abilities::kSpeciesAggressive, 3.0f);
    bool pickedRoar = false;
    for (int i = 0; i < 64 && !pickedRoar; ++i) {
        tusken->clearAllActions();
        companion::runCompanionBrainRound(*h.game, *tusken);
        pickedRoar = (queuedSpellId(*tusken) == tactical_abilities::kSpeciesFearsomeRoar);
    }
    EXPECT_TRUE(pickedRoar);
    ASSERT_TRUE(tusken->spendCharge(sw5e::kSpeciesFearsomeRoarPoolId, 1));
    for (int i = 0; i < 16; ++i) {
        tusken->clearAllActions();
        companion::runCompanionBrainRound(*h.game, *tusken);
        EXPECT_NE(tactical_abilities::kSpeciesFearsomeRoar, queuedSpellId(*tusken));
    }
    h.game->party().removeMember(2);

    // 4. Story Mode validateCoopLevelUp blocks Rakata Jedi multiclass when species_traits=true, allows when false.
    auto rakStory = h.spawnActor("RakStory", glm::vec3(0.0f), Faction::Player, ClassType::Soldier, 1, "rakata");
    rakStory->setXP(1000);
    CoopLevelUpChoice jediPick;
    jediPick.clazz = static_cast<int>(ClassType::JediGuardian);
    CreatureAttributes validated;
    EXPECT_EQ(
        net::CommandReject::ClassLocked,
        validateCoopLevelUp(*h.game, *rakStory, 2, jediPick, validated, /*restrictJediMulticlass=*/false));

    h.game->setSpeciesTraitsEnabled(false);
    EXPECT_EQ(
        net::CommandReject::None,
        validateCoopLevelUp(*h.game, *rakStory, 2, jediPick, validated, /*restrictJediMulticlass=*/false));
    h.game->setSpeciesTraitsEnabled(true);

    // 5. applyCoopLevelUp rescales Trandoshan Hit Dice (4->5) and Quarren Ink Cloud (prof +2->+3 at Lv5) preserving spent charges.
    auto trand4 = h.spawnActor("Trand4", glm::vec3(0.0f), Faction::Player, ClassType::Soldier, 4, "trandoshan");
    ASSERT_TRUE(trand4->spendCharge(sw5e::kSpeciesHitDicePoolId, 1)); // 3/4
    trand4->setXP(4 * 5 * 500);
    CoopLevelUpChoice solPick;
    solPick.clazz = static_cast<int>(ClassType::Soldier);
    CreatureAttributes trandRes;
    ASSERT_EQ(net::CommandReject::None, validateCoopLevelUp(*h.game, *trand4, 5, solPick, trandRes, false));
    applyCoopLevelUp(*h.game, *trand4, trandRes);
    ASSERT_NE(nullptr, trand4->chargePool(sw5e::kSpeciesHitDicePoolId));
    EXPECT_EQ(5, trand4->chargePool(sw5e::kSpeciesHitDicePoolId)->max);
    EXPECT_EQ(4, trand4->chargePool(sw5e::kSpeciesHitDicePoolId)->current);

    auto quar4 = h.spawnActor("Quar4", glm::vec3(0.0f), Faction::Player, ClassType::Soldier, 4, "quarren");
    ASSERT_TRUE(quar4->spendCharge(sw5e::kSpeciesInkCloudPoolId, 1)); // 1/2
    quar4->setXP(4 * 5 * 500);
    CreatureAttributes quarRes;
    ASSERT_EQ(net::CommandReject::None, validateCoopLevelUp(*h.game, *quar4, 5, solPick, quarRes, false));
    applyCoopLevelUp(*h.game, *quar4, quarRes);
    ASSERT_NE(nullptr, quar4->chargePool(sw5e::kSpeciesInkCloudPoolId));
    EXPECT_EQ(3, quar4->chargePool(sw5e::kSpeciesInkCloudPoolId)->max);
    EXPECT_EQ(2, quar4->chargePool(sw5e::kSpeciesInkCloudPoolId)->current);
}

TEST(SpeciesTraitsEngineTest, selkath_claws_non_force_gate_venomous_claws_and_short_rest_refill) {
    SpeciesHarness h;
    EXPECT_FALSE(h.game->speciesTraitsEnabled());

    // Selkath is non-Force-only even when species_traits=false (Rakata stays false until enabled).
    auto selOff = h.spawnActor("SelOff", glm::vec3(0.0f), Faction::Player, ClassType::Scoundrel, 1, "selkath");
    auto rakOff = h.spawnActor("RakOff", glm::vec3(2.0f, 0.0f, 0.0f), Faction::Player, ClassType::Soldier, 1, "rakata");
    EXPECT_TRUE(selOff->isForceInsensitiveSpecies());
    EXPECT_EQ(0, selOff->maxForcePoints());
    EXPECT_FALSE(rakOff->isForceInsensitiveSpecies());

    CoopLevelUpChoice jediPick;
    jediPick.clazz = static_cast<int>(ClassType::JediGuardian);
    CreatureAttributes validated;
    selOff->setXP(1000);
    EXPECT_EQ(
        net::CommandReject::ClassLocked,
        validateCoopLevelUp(*h.game, *selOff, 2, jediPick, validated, /*restrictJediMulticlass=*/false));

    // Enabling species_traits activates Int+2/Cha+1, 1d4 finesse claws, and 1/Short Rest SW_VENOMOUS_CLAWS.
    h.game->setSpeciesTraitsEnabled(true);
    auto selkath = h.spawnActor("SelkathPC", glm::vec3(0.0f, 5.0f, 0.0f), Faction::Player, ClassType::Scoundrel, 1, "selkath");
    selkath->attributes().setAbilityScore(Ability::Dexterity, 16); // +3 > Str +0
    EXPECT_EQ(12, selkath->getEffectiveAbilityScore(Ability::Intelligence));
    EXPECT_EQ(11, selkath->getEffectiveAbilityScore(Ability::Charisma));
    EXPECT_TRUE(selkath->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kSpeciesVenomousClaws)));
    ASSERT_NE(nullptr, selkath->chargePool(sw5e::kSpeciesVenomousClawsPoolId));
    EXPECT_EQ(1, selkath->chargePool(sw5e::kSpeciesVenomousClawsPoolId)->max);
    EXPECT_EQ(1, selkath->chargePool(sw5e::kSpeciesVenomousClawsPoolId)->current);

    auto bonus = selkath->getAttackBonusBreakdown(nullptr, nullptr, false);
    EXPECT_EQ(3, bonus.dexterityModifier);
    EXPECT_EQ(3, selkath->getPhysicalDamageBonus(nullptr, false));

    auto foe = h.spawnActor("SelFoe", glm::vec3(0.0f, 6.8f, 0.0f), Faction::Hostile1, ClassType::Soldier, 2);
    foe->setForcedNextD20(1);
    auto clawSpell = h.engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kSpeciesVenomousClaws));
    ASSERT_TRUE(clawSpell);

    const int hpBefore = foe->currentHitPoints();
    auto res1 = tactical_abilities::executeCustomAbility(*h.game, *selkath, foe, *clawSpell, false);
    ASSERT_TRUE(res1.ok) << res1.reason;
    EXPECT_LT(foe->currentHitPoints(), hpBefore);
    EXPECT_TRUE(foe->hasEffect(EffectType::Poison));
    EXPECT_EQ(0, selkath->chargePool(sw5e::kSpeciesVenomousClawsPoolId)->current);

    // Exhausted until Short Rest.
    auto res2 = tactical_abilities::executeCustomAbility(*h.game, *selkath, foe, *clawSpell, false);
    EXPECT_FALSE(res2.ok);
    EXPECT_EQ("no_charges", res2.reason);

    selkath->onRested(sw5e::RestKind::Short);
    EXPECT_EQ(1, selkath->chargePool(sw5e::kSpeciesVenomousClawsPoolId)->current);
}
