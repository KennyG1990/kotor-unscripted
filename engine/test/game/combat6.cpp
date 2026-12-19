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

#include "../fixtures/engine.h"
#include "../fixtures/game.h"
#include "../fixtures/gui.h"
#include "../fixtures/resource.h"

#include "reone/game/action/attackobject.h"
#include "reone/game/action/castspellatobject.h"
#include "reone/game/action/usetalentonobject.h"
#include "reone/game/attack.h"
#include "reone/game/autolevel.h"
#include "reone/game/combat.h"
#include "reone/game/companionbrain.h"
#include "reone/game/d20/attributes.h"
#include "reone/game/d20/class.h"
#include "reone/game/d20/classes.h"
#include "reone/game/d20/feats.h"
#include "reone/game/d20/spells.h"
#include "reone/game/d20/sw5erules.h"
#include "reone/game/d20/tacticalabilities.h"
#include "reone/game/effect/bonusfeat.h"
#include "reone/game/effect/temporaryhitpoints.h"
#include "reone/game/game.h"
#include "reone/game/object/area.h"
#include "reone/game/object/creature.h"
#include "reone/game/object/item.h"
#include "reone/game/reputes.h"
#include "reone/graphics/options.h"
#include "reone/resource/2da.h"
#include "reone/resource/gff.h"
#include "reone/resource/k2merge.h"
#include "reone/resource/provider/textures.h"
#include "reone/resource/strings.h"
#include "reone/scene/collision.h"

#include <algorithm>
#include <map>
#include <memory>
#include <string>
#include <vector>

using namespace reone;
using namespace reone::game;
using namespace reone::resource;
using namespace testing;

namespace {

constexpr int kBasePistol = 0;
constexpr int kBaseRifle = 1;
constexpr int kBaseHeavy = 2;
constexpr int kBaseMeleeBlade = 3;
constexpr int kBaseSimpleCrushing = 4;
constexpr int kBaseHeavyCrit3 = 5;
constexpr int kBaseCrushingCrit3 = 6;
constexpr int kBaseGrenade = 7;
constexpr int kBaseLightsaber = 8; // must stay in 8..10 so Item::isLightsaber() is true
constexpr int kBaseMeleeHeavy = 11;
constexpr int kBaseGrenadeCrit = 12;
constexpr int kBaseRifleFixed = 13;

struct Combat6Env {
    std::vector<std::shared_ptr<TwoDA>> keepAlive;
    std::vector<std::shared_ptr<Spell>> keepSpells;
    std::map<int, std::shared_ptr<Spell>> spellMap;
    std::unique_ptr<Classes> classes;
    std::unique_ptr<Textures> textures;
    std::unique_ptr<Strings> emptyStrings;
    std::unique_ptr<Feats> feats;
    std::shared_ptr<TwoDA> feat2da;
    std::shared_ptr<TwoDA> spells2da;
    std::shared_ptr<TwoDA> baseitems2da;
};

class Combat6Test : public Test {
protected:
    void SetUp() override {
        _engine.init();
        installTables();
        _game = std::make_unique<Game>(GameID::KotOR, std::filesystem::path {}, _engine.options(), _engine.services(), _console);
        _game->initLocalServices();
        ON_CALL(_engine.sceneModule().graphs(), get(_)).WillByDefault(ReturnRef(_sceneGraph));
        ON_CALL(_sceneGraph, testWalk(_, _, _, _)).WillByDefault(Return(false));
        ON_CALL(_sceneGraph, testElevation(_, _))
            .WillByDefault(Invoke([](const glm::vec3 &pos, scene::Collision &col) {
                col.intersection = glm::vec3(pos.x, pos.y, 0.0f);
                col.user = nullptr;
                return true;
            }));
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
            const std::string fc = (i == static_cast<int>(ClassType::Scoundrel)) ? "scd" : "sol";
            clsRows.push_back({"1", "2", "10", "4", "10", "10", "10", "10", "10", "10",
                               fc, "cls_st_soldier", "cls_atk_1", fc, fc, "",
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

        std::vector<std::string> spellCols {
            "label", "name", "spelldesc", "iconresref", "usertype", "category",
            "forcepoints", "pips", "prerequisites", "hostilesetting", "range", "conjtime", "casttime",
            "goodevil"};
        std::vector<TwoDA::Row> spellRows;
        for (int i = 0; i < 60; ++i) {
            spellRows.push_back(TwoDA::newRow(std::to_string(i), std::vector<std::string>(spellCols.size(), "0")));
        }
        appendOwnSpellRows(spellCols, spellRows);
        _env.spells2da = std::make_shared<TwoDA>(spellCols, std::move(spellRows));
        _env.keepAlive.push_back(_env.spells2da);

        std::vector<std::vector<std::string>> baseItemRows(kBaseRifleFixed + 1);
        baseItemRows[kBasePistol] = {"Blaster_Pistol", "20", "23", "2", "1", "8", "6", "48", "w_blstrpstl", "1", "4", "4", "-1", "", "2", "-1", "32"};
        baseItemRows[kBaseRifle] = {"Blaster_Rifle", "22", "28", "2", "1", "8", "8", "48", "w_blstrrfl", "1", "4", "5", "-1", "", "3", "-1", "33"};
        baseItemRows[kBaseHeavy] = {"Heavy_Repeater", "23", "28", "2", "1", "8", "1", "48", "w_hvywpn", "1", "4", "7", "-1", "", "4", "-1", "35"};
        baseItemRows[kBaseMeleeBlade] = {"Short_Sword", "3", "1.5", "2", "1", "4", "1", "48", "w_medswrd", "1", "1", "2", "-1", "", "3", "-1", "37"};
        baseItemRows[kBaseSimpleCrushing] = {"Stun_Baton", "1", "1.5", "2", "1", "1", "1", "48", "w_stunbtn", "1", "1", "2", "-1", "", "2", "-1", "38"};
        baseItemRows[kBaseHeavyCrit3] = {"Heavy_Crit3", "23", "28", "3", "1", "8", "1", "48", "w_hvywpn", "1", "4", "7", "-1", "", "4", "-1", "35"};
        baseItemRows[kBaseCrushingCrit3] = {"Crushing_Crit3", "1", "1.5", "3", "1", "1", "1", "48", "w_stunbtn", "1", "1", "2", "-1", "", "2", "-1", "38"};
        baseItemRows[kBaseGrenade] = {"Grenade", "32", "20", "1", "0", "16", "6", "48", "w_grenade", "1", "4", "4", "-1", "", "1", "-1", "34"};
        baseItemRows[kBaseLightsaber] = {"Lightsaber", "8", "1.5", "2", "2", "8", "8", "48", "w_lghtsbr", "1", "1", "2", "-1", "", "3", "-1", "36"};
        baseItemRows[9] = baseItemRows[kBaseLightsaber];
        baseItemRows[10] = baseItemRows[kBaseLightsaber];
        baseItemRows[kBaseMeleeHeavy] = {"Melee_Heavy", "3", "1.5", "2", "1", "4", "1", "48", "w_medswrd", "1", "1", "2", "-1", "", "4", "-1", "35"};
        baseItemRows[kBaseGrenadeCrit] = {"Grenade_Crit", "32", "20", "2", "1", "16", "6", "48", "w_grenade", "1", "4", "4", "-1", "", "1", "-1", "34"};
        baseItemRows[kBaseRifleFixed] = {"Blaster_Rifle_Fixed", "22", "28", "2", "1", "8", "1", "48", "w_blstrrfl", "1", "4", "5", "-1", "", "3", "-1", "33"};
        _env.baseitems2da = makeTable(
            {"label", "itemtype", "maxattackrange", "crithitmult", "critthreat", "damageflags", "dietoroll",
             "equipableslots", "itemclass", "numdice", "weapontype", "weaponwield",
             "ammunitiontype", "bodyvar", "weaponsize", "reqfeat0", "focfeat"},
            baseItemRows);

        auto creatureSpeed = makeTable(
            {"2daname", "walkrate", "runrate"},
            {{"DEFAULT", "2.0", "4.0"}});

        ON_CALL(_engine.resourceModule().twoDas(), get(_)).WillByDefault(Invoke([=](const std::string &res) -> std::shared_ptr<TwoDA> {
            auto classPowerGain = makeTable({"label", "jgd", "jcn", "jsn"},
                                          {{"1", "1", "2", "1"}, {"2", "1", "1", "1"}, {"3", "1", "1", "1"}, {"4", "1", "1", "1"}});
            if (res == "classes") return classes2da;
            if (res == "cls_atk_1") return atk;
            if (res == "cls_st_soldier") return save;
            if (res == "acbonus") return acbonus;
            if (res == "featgain") return featgain;
            if (res == "classpowergain") return classPowerGain;
            if (res == "skills") return skills;
            if (res == "creaturespeed") return creatureSpeed;
            if (res == "feat") return _env.feat2da;
            if (res == "spells") return _env.spells2da;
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

        auto registerAbility = [&](int sid) {
            if (sid < 0 || sid >= _env.spells2da->getRowCount()) {
                return;
            }
            auto sp = std::make_shared<Spell>();
            sp->type = static_cast<SpellType>(sid);
            sp->label = _env.spells2da->getString(sid, "label");
            sp->name = tactical_abilities::abilityName(sid);
            sp->userType = _env.spells2da->getInt(sid, "usertype", 1);
            sp->category = _env.spells2da->getHexInt(sid, "category", 0);
            sp->forcePoints = std::max(0, _env.spells2da->getInt(sid, "forcepoints", 0));
            sp->hostile = _env.spells2da->getBool(sid, "hostilesetting", false);
            sp->conjTime = _env.spells2da->getInt(sid, "conjtime", 0) / 1000.0f;
            sp->castTime = _env.spells2da->getInt(sid, "casttime", 0) / 1000.0f;
            sp->range = (_env.spells2da->getString(sid, "range") == "P") ? 0.0f : 20.0f;
            _env.keepSpells.push_back(sp);
            _env.spellMap[sid] = sp;
            ON_CALL(_engine.gameModule().spells(), get(static_cast<SpellType>(sid))).WillByDefault(Return(sp));
        };
        for (int sid = tactical_abilities::kFirstAbility; sid <= tactical_abilities::kLastAbility; ++sid) {
            registerAbility(sid);
        }
        for (int sid = tactical_abilities::kFirstCombat6Ability; sid <= tactical_abilities::kLastCombat6Ability; ++sid) {
            registerAbility(sid);
        }
    }

    std::shared_ptr<Creature> makeCreature(
        const std::string &tag,
        ClassType cls,
        int level,
        Faction faction,
        const glm::vec3 &pos = glm::vec3(0.0f),
        int hp = 500) {
        auto c = _game->newCreature();
        c->setTag(tag);
        c->setName(tag);
        c->setFaction(faction);
        c->setPosition(pos);
        auto clazz = _env.classes->get(cls);
        c->attributes().addClassLevels(clazz.get(), level);
        c->attributes().setAbilityScore(Ability::Strength, 10);
        c->attributes().setAbilityScore(Ability::Dexterity, 10);
        c->attributes().setAbilityScore(Ability::Constitution, 10);
        c->attributes().setAbilityScore(Ability::Intelligence, 10);
        c->attributes().setAbilityScore(Ability::Wisdom, 10);
        c->attributes().setAbilityScore(Ability::Charisma, 10);
        c->setMaxHitPoints(hp);
        c->setCurrentHitPoints(hp);
        c->syncSuperiorityPool();
        _area->add(c);
        return c;
    }

    std::shared_ptr<Item> makeWeapon(const std::string &tag, int baseItem) {
        auto gff = Gff::Builder()
                       .field(Gff::Field::newCExoString("Tag", tag))
                       .field(Gff::Field::newInt("BaseItem", baseItem))
                       .field(Gff::Field::newWord("StackSize", 1))
                       .build();
        auto item = _game->newItem();
        item->deserialize(*gff, SerializedIdentityContext::templateResource());
        return item;
    }

    std::shared_ptr<Item> makeNoDamageWeapon(const std::string &tag, int baseItem) {
        auto prop = Gff::Builder()
                        .field(Gff::Field::newWord("PropertyName", static_cast<uint16_t>(ItemProperty::NoDamage)))
                        .field(Gff::Field::newByte("ChanceAppear", 100))
                        .field(Gff::Field::newByte("CostTable", 0))
                        .field(Gff::Field::newWord("CostValue", 0))
                        .field(Gff::Field::newByte("Param1", 0xff))
                        .field(Gff::Field::newByte("Param1Value", 0xff))
                        .field(Gff::Field::newWord("Subtype", 0))
                        .field(Gff::Field::newByte("UpgradeType", 0xff))
                        .build();
        auto gff = Gff::Builder()
                       .field(Gff::Field::newCExoString("Tag", tag))
                       .field(Gff::Field::newInt("BaseItem", baseItem))
                       .field(Gff::Field::newWord("StackSize", 1))
                       .field(Gff::Field::newList("PropertiesList", {std::move(prop)}))
                       .build();
        auto item = _game->newItem();
        item->deserialize(*gff, SerializedIdentityContext::templateResource());
        return item;
    }

    void resolveCriticalStrike(Creature &attacker, Creature &target, const std::shared_ptr<Item> &weapon) {
        if (auto prev = attacker.getEquippedItem(InventorySlots::rightWeapon); prev && prev != weapon) {
            attacker.takeEquippedItem(prev);
        }
        ASSERT_TRUE(attacker.equip(InventorySlots::rightWeapon, weapon));
        attacker.setForcedNextD20(20);
        AttackBuffer buf;
        buf.addPhysicalAttacks(attacker, target);
        ASSERT_EQ(AttackResultType::CriticalHit, buf.result());
        buf.resolve(attacker, target);
        buf.signal(*_game, _engine.services(), attacker, target);
    }

    TestEngine _engine;
    StubConsole _console;
    NiceMock<scene::MockSceneGraph> _sceneGraph;
    Combat6Env _env;
    std::unique_ptr<Game> _game;
    std::shared_ptr<Area> _area;
};

} // namespace

TEST_F(Combat6Test, weapon_focus_crit_rider_mapping_covers_groups_and_exclusions) {
    EXPECT_EQ(sw5e::WeaponFocusCritRider::Sidearm,
              sw5e::weaponFocusCritRider(FeatType::WeaponFocusBlaster, false));
    EXPECT_EQ(sw5e::WeaponFocusCritRider::Rifle,
              sw5e::weaponFocusCritRider(FeatType::WeaponFocusBlasterRifle, false));
    EXPECT_EQ(sw5e::WeaponFocusCritRider::Heavy,
              sw5e::weaponFocusCritRider(FeatType::WeaponFocusHeavyWeapons, false));
    EXPECT_EQ(sw5e::WeaponFocusCritRider::Blade,
              sw5e::weaponFocusCritRider(FeatType::WeaponFocusMeleeWeapons, false));
    EXPECT_EQ(sw5e::WeaponFocusCritRider::Crushing,
              sw5e::weaponFocusCritRider(FeatType::WeaponFocusSimpleWeapons, false));

    EXPECT_EQ(sw5e::WeaponFocusCritRider::None,
              sw5e::weaponFocusCritRider(FeatType::WeaponFocusGrenade, false));
    EXPECT_EQ(sw5e::WeaponFocusCritRider::None,
              sw5e::weaponFocusCritRider(FeatType::WeaponFocusLightsaber, false));
    EXPECT_EQ(sw5e::WeaponFocusCritRider::None,
              sw5e::weaponFocusCritRider(FeatType::WeaponFocusLightsaber, true));
    EXPECT_EQ(sw5e::WeaponFocusCritRider::None,
              sw5e::weaponFocusCritRider(FeatType::WeaponFocusBlaster, true));
    EXPECT_EQ(sw5e::WeaponFocusCritRider::None,
              sw5e::weaponFocusCritRider(FeatType::Invalid, false));
}

TEST_F(Combat6Test, sidearm_and_blade_crit_riders_grant_six_second_one_shot_edges) {
    auto shooter = makeCreature("shooter", ClassType::Soldier, 20, Faction::Player, glm::vec3(0.0f));
    auto ally = makeCreature("ally", ClassType::Soldier, 10, Faction::Player, glm::vec3(1.0f, 0.0f, 0.0f));
    auto target = makeCreature("foe", ClassType::Soldier, 1, Faction::Hostile1, glm::vec3(3.0f, 0.0f, 0.0f), 1000);
    shooter->attributes().setAbilityScore(Ability::Dexterity, 24);
    shooter->attributes().addFeat(FeatType::ForceSensitive); // exclude PureNonForceHero variance

    auto pistol = makeWeapon("pistol", kBasePistol);
    shooter->equip(InventorySlots::rightWeapon, pistol);

    // 1. Normal hit (no crit) grants no Sidearm rider even with focus feat.
    shooter->attributes().addFeat(FeatType::WeaponFocusBlaster);
    shooter->setForcedNextD20(15);
    {
        AttackBuffer buf;
        buf.addPhysicalAttacks(*shooter, *target);
        ASSERT_EQ(AttackResultType::HitSuccessful, buf.result());
        buf.resolve(*shooter, *target);
        buf.signal(*_game, _engine.services(), *shooter, *target);
    }
    EXPECT_FALSE(target->hasNextIncomingAttackAdvantage());

    // 2. Pistol crit with WeaponFocusBlaster grants Advantage to ANYONE's next attack against target for 6s.
    resolveCriticalStrike(*shooter, *target, pistol);
    ASSERT_TRUE(target->hasNextIncomingAttackAdvantage());
    EXPECT_EQ(sw5e::Edge::Advantage, ally->edgeFor(sw5e::RollKind::Attack, target.get()));
    EXPECT_EQ(sw5e::Edge::Advantage, shooter->edgeFor(sw5e::RollKind::Attack, target.get()));

    // First qualifying attack (by ally) consumes the Sidearm Advantage; second attack sees Edge::None.
    {
        AttackBuffer buf;
        buf.addPhysicalAttacks(*ally, *target);
        buf.resolve(*ally, *target);
        buf.signal(*_game, _engine.services(), *ally, *target);
    }
    EXPECT_FALSE(target->hasNextIncomingAttackAdvantage());
    EXPECT_EQ(sw5e::Edge::None, shooter->edgeFor(sw5e::RollKind::Attack, target.get()));

    // Expiry at 6 s removes unused Sidearm Advantage.
    resolveCriticalStrike(*shooter, *target, pistol);
    ASSERT_TRUE(target->hasNextIncomingAttackAdvantage());
    target->update(6.1f);
    EXPECT_FALSE(target->hasNextIncomingAttackAdvantage());

    // 3. Melee crit with WeaponFocusMeleeWeapons (Blade) imposes Disadvantage on target's next attack for 6s.
    shooter->attributes().addFeat(FeatType::WeaponFocusMeleeWeapons);
    shooter->attributes().setAbilityScore(Ability::Strength, 24);
    auto sword = makeWeapon("sword", kBaseMeleeBlade);
    target->setPosition(glm::vec3(1.0f, 0.0f, 0.0f));
    resolveCriticalStrike(*shooter, *target, sword);
    ASSERT_TRUE(target->hasNextAttackDisadvantage());
    EXPECT_EQ(sw5e::Edge::Disadvantage, target->edgeFor(sw5e::RollKind::Attack, shooter.get()));

    {
        AttackBuffer buf;
        buf.addPhysicalAttacks(*target, *shooter);
        buf.resolve(*target, *shooter);
        buf.signal(*_game, _engine.services(), *target, *shooter);
    }
    EXPECT_FALSE(target->hasNextAttackDisadvantage());

    // Blade Disadvantage expires at 6 s if target did not attack.
    resolveCriticalStrike(*shooter, *target, sword);
    ASSERT_TRUE(target->hasNextAttackDisadvantage());
    target->update(6.1f);
    EXPECT_FALSE(target->hasNextAttackDisadvantage());
}

TEST_F(Combat6Test, rifle_heavy_crushing_imprint_and_exclusions_apply_outside_multiplier) {
    auto attacker = makeCreature("atk", ClassType::Soldier, 20, Faction::Player, glm::vec3(0.0f));
    auto target = makeCreature("dummy", ClassType::Soldier, 1, Faction::Hostile1, glm::vec3(1.5f, 0.0f, 0.0f), 5000);
    attacker->attributes().addFeat(FeatType::ForceSensitive); // remove level-based PureNonForceHero delta
    attacker->attributes().setAbilityScore(Ability::Strength, 18);  // +4 Str mod
    attacker->attributes().setAbilityScore(Ability::Dexterity, 18); // +4 Dex mod

    // 1. Heavy focus adds Dex mod (+4) ONCE outside 2x and 3x multipliers.
    auto heavy2x = makeWeapon("heavy2", kBaseHeavy);
    auto heavy3x = makeWeapon("heavy3", kBaseHeavyCrit3);
    int hpBefore = target->currentHitPoints();
    resolveCriticalStrike(*attacker, *target, heavy2x);
    const int heavyNoFocus2x = hpBefore - target->currentHitPoints();

    hpBefore = target->currentHitPoints();
    resolveCriticalStrike(*attacker, *target, heavy3x);
    const int heavyNoFocus3x = hpBefore - target->currentHitPoints();

    attacker->attributes().addFeat(FeatType::WeaponFocusHeavyWeapons);
    hpBefore = target->currentHitPoints();
    resolveCriticalStrike(*attacker, *target, heavy2x);
    const int heavyWithFocus2x = hpBefore - target->currentHitPoints();

    hpBefore = target->currentHitPoints();
    resolveCriticalStrike(*attacker, *target, heavy3x);
    const int heavyWithFocus3x = hpBefore - target->currentHitPoints();

    EXPECT_EQ(4, heavyWithFocus2x - heavyNoFocus2x);
    EXPECT_EQ(4, heavyWithFocus3x - heavyNoFocus3x);

    // 2. Crushing (Simple Weapons) adds Str mod (+4) ONCE outside 2x and 3x multipliers.
    auto club2x = makeWeapon("club2", kBaseSimpleCrushing);
    auto club3x = makeWeapon("club3", kBaseCrushingCrit3);
    hpBefore = target->currentHitPoints();
    resolveCriticalStrike(*attacker, *target, club2x);
    const int crushNoFocus2x = hpBefore - target->currentHitPoints();

    hpBefore = target->currentHitPoints();
    resolveCriticalStrike(*attacker, *target, club3x);
    const int crushNoFocus3x = hpBefore - target->currentHitPoints();

    attacker->attributes().addFeat(FeatType::WeaponFocusSimpleWeapons);
    hpBefore = target->currentHitPoints();
    resolveCriticalStrike(*attacker, *target, club2x);
    const int crushWithFocus2x = hpBefore - target->currentHitPoints();

    hpBefore = target->currentHitPoints();
    resolveCriticalStrike(*attacker, *target, club3x);
    const int crushWithFocus3x = hpBefore - target->currentHitPoints();

    EXPECT_EQ(4, crushWithFocus2x - crushNoFocus2x);
    EXPECT_EQ(4, crushWithFocus3x - crushNoFocus3x);

    // 3. Wrong-group weapon gets NO rider (attacker lacks WeaponFocusBlasterRifle right now).
    auto rifle = makeWeapon("rifle", kBaseRifle);
    auto rifleFixed = makeWeapon("rifle_fixed", kBaseRifleFixed);
    // 1d8 * 2 on crit without focus -> [2..16]; deterministic 1d1 * 2 -> exact 2.
    for (int i = 0; i < 6; ++i) {
        hpBefore = target->currentHitPoints();
        resolveCriticalStrike(*attacker, *target, rifle);
        const int dmg = hpBefore - target->currentHitPoints();
        EXPECT_GE(dmg, 2);
        EXPECT_LE(dmg, 16);
    }
    hpBefore = target->currentHitPoints();
    resolveCriticalStrike(*attacker, *target, rifleFixed);
    EXPECT_EQ(2, hpBefore - target->currentHitPoints());

    // 4. CRAFT-2 imprinted BonusFeat(WeaponFocusBlasterRifle) grants the exact Rifle +1d<die> crit rider
    // deterministically (+1 on 1d1 -> exact 3 total damage, and [3..24] on 1d8).
    auto bf = _game->newEffect<BonusFeatEffect>(FeatType::WeaponFocusBlasterRifle);
    attacker->applyEffect(std::move(bf), DurationType::Permanent, 0.0f);
    ASSERT_TRUE(attacker->hasEffectiveFeat(FeatType::WeaponFocusBlasterRifle));
    hpBefore = target->currentHitPoints();
    resolveCriticalStrike(*attacker, *target, rifleFixed);
    EXPECT_EQ(3, hpBefore - target->currentHitPoints());

    hpBefore = target->currentHitPoints();
    resolveCriticalStrike(*attacker, *target, rifle);
    const int rifleImprintCrit = hpBefore - target->currentHitPoints();
    EXPECT_GE(rifleImprintCrit, 3);
    EXPECT_LE(rifleImprintCrit, 24);

    // 5. Lightsaber with WeaponFocusLightsaber gets NO COMBAT-6 rider (no Sidearm/Blade/Damage rider).
    attacker->attributes().addFeat(FeatType::WeaponFocusLightsaber);
    auto saber = makeWeapon("saber", kBaseLightsaber);
    target->resetCombat6State();
    resolveCriticalStrike(*attacker, *target, saber);
    EXPECT_FALSE(target->hasNextIncomingAttackAdvantage());
    EXPECT_FALSE(target->hasNextAttackDisadvantage());
}

TEST_F(Combat6Test, steady_aim_movement_gate_first_attack_advantage_and_non_stacking_root) {
    auto scoundrel2 = makeCreature("scd2", ClassType::Scoundrel, 2, Faction::Player, glm::vec3(0.0f));
    auto due2 = tactical_abilities::abilitiesDue(scoundrel2->attributes(), 50);
    EXPECT_EQ(due2.end(), std::find(due2.begin(), due2.end(), tactical_abilities::kSteadyAim));

    auto scoundrel3 = makeCreature("scd3", ClassType::Scoundrel, 3, Faction::Player, glm::vec3(0.0f));
    auto foe = makeCreature("target", ClassType::Soldier, 1, Faction::Hostile1, glm::vec3(5.0f, 0.0f, 0.0f), 500);
    auto due3 = tactical_abilities::abilitiesDue(scoundrel3->attributes(), 50);
    EXPECT_NE(due3.end(), std::find(due3.begin(), due3.end(), tactical_abilities::kSteadyAim));

    auto steadySpell = _env.spellMap.at(tactical_abilities::kSteadyAim);

    // 1. Voluntary movement blocks Steady Aim for 3 s without burning cooldown.
    ASSERT_TRUE(_area->moveCreature(scoundrel3, glm::vec2(1.0f, 0.0f), true, 0.5f, 10.0f));
    ASSERT_TRUE(scoundrel3->movedRecentlyForSteadyAim());
    auto movedRes = tactical_abilities::executeCustomAbility(*_game, *scoundrel3, scoundrel3, *steadySpell, false);
    EXPECT_FALSE(movedRes.ok);
    EXPECT_EQ("moved_recently", movedRes.reason);
    EXPECT_FLOAT_EQ(0.0f, scoundrel3->abilityCooldownRemaining(tactical_abilities::kSteadyAim));

    // After 3 s standstill, Steady Aim succeeds.
    scoundrel3->update(3.1f);
    EXPECT_FALSE(scoundrel3->movedRecentlyForSteadyAim());
    auto okRes = tactical_abilities::executeCustomAbility(*_game, *scoundrel3, scoundrel3, *steadySpell, false);
    ASSERT_TRUE(okRes.ok);
    EXPECT_TRUE(scoundrel3->hasSteadyAimAdvantage());
    EXPECT_TRUE(scoundrel3->isSteadyAimRooted());
    EXPECT_FLOAT_EQ(0.0f, scoundrel3->getMovementSpeedFactor());
    EXPECT_EQ(0, scoundrel3->slowedLevel());
    EXPECT_FALSE(_area->moveCreature(scoundrel3, glm::vec2(1.0f, 0.0f), true, 0.5f, 10.0f));

    // Tactical Roll is refused while rooted by Steady Aim.
    auto rollSpell = _env.spellMap.at(tactical_abilities::kTacticalRoll);
    auto rollRes = tactical_abilities::executeCustomAbility(*_game, *scoundrel3, scoundrel3, *rollSpell, false);
    EXPECT_FALSE(rollRes.ok);
    EXPECT_EQ("steady_aim_rooted", rollRes.reason);

    // Dual-wield round: ONLY the first attack gets Advantage; off-hand gets Edge::None.
    scoundrel3->equip(InventorySlots::rightWeapon, makeWeapon("p1", kBasePistol));
    scoundrel3->equip(InventorySlots::leftWeapon, makeWeapon("p2", kBasePistol));
    AttackBuffer buf;
    buf.addPhysicalAttacks(*scoundrel3, *foe);
    buf.resolve(*scoundrel3, *foe);
    EXPECT_FALSE(scoundrel3->hasSteadyAimAdvantage());
    EXPECT_TRUE(scoundrel3->isSteadyAimRooted()); // root lasts full 3 s

    // Once per round (3 s cooldown).
    auto cdRes = tactical_abilities::executeCustomAbility(*_game, *scoundrel3, scoundrel3, *steadySpell, false);
    EXPECT_FALSE(cdRes.ok);
    EXPECT_EQ("cooldown", cdRes.reason);

    // 2. Steady Aim's root does NOT stack with COND-1 Slowed 2 into a longer root.
    // 3. Instant Steady Aim via CastSpellAtObjectAction under Shocked triggers attackRoundForfeitPending().
    scoundrel3->update(3.1f);
    ASSERT_TRUE(scoundrel3->applyShocked(12.0f));
    ASSERT_FALSE(scoundrel3->attackRoundForfeitPending());
    {
        auto steadyAct = _game->newAction<CastSpellAtObjectAction>(steadySpell, scoundrel3, std::nullopt);
        scoundrel3->addAction(steadyAct);
        for (int step = 0; step < 10 && !steadyAct->isCompleted(); ++step) {
            _game->combat().update(0.1f);
            scoundrel3->update(0.1f);
        }
        EXPECT_TRUE(steadyAct->isCompleted());
        EXPECT_TRUE(scoundrel3->attackRoundForfeitPending());
    }

    scoundrel3->update(12.5f);
    EXPECT_FALSE(scoundrel3->isSteadyAimRooted());
    EXPECT_FLOAT_EQ(1.0f, scoundrel3->getMovementSpeedFactor());
    ASSERT_TRUE(scoundrel3->applySlowedLevels(2, 6.0f));
    EXPECT_EQ(2, scoundrel3->slowedLevel());
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *scoundrel3, scoundrel3, *steadySpell, false).ok);
    EXPECT_FLOAT_EQ(0.0f, scoundrel3->getMovementSpeedFactor());
    EXPECT_EQ(2, scoundrel3->slowedLevel());
    scoundrel3->update(3.1f); // Steady Aim ends after 3 s; Slowed 2 has ~2.9 s left and movement resumes at Slowed 2!
    EXPECT_FALSE(scoundrel3->isSteadyAimRooted());
    EXPECT_EQ(2, scoundrel3->slowedLevel());
    EXPECT_NEAR(1.0f - Creature::slowedSpeedCut(2), scoundrel3->getMovementSpeedFactor(), 1e-4f);
}

TEST_F(Combat6Test, guardian_channel_force_points_pool_and_long_rest) {
    auto g2 = makeCreature("g2", ClassType::JediGuardian, 2, Faction::Player, glm::vec3(0.0f));
    auto due2 = tactical_abilities::abilitiesDue(g2->attributes(), 50);
    EXPECT_EQ(due2.end(), std::find(due2.begin(), due2.end(), tactical_abilities::kChannelForcePoints));
    EXPECT_EQ(nullptr, g2->chargePool(sw5e::kChannelForcePoolId));

    // Guardian Lv 3 -> PB +2; Guardian Lv 5 -> PB +3.
    auto g5 = makeCreature("g5", ClassType::JediGuardian, 5, Faction::Player, glm::vec3(0.0f));
    g5->addBaseForcePoints(40);
    g5->setCurrentForcePoints(40);
    ASSERT_EQ(40, g5->maxForcePoints());
    auto due5 = tactical_abilities::abilitiesDue(g5->attributes(), 50);
    EXPECT_NE(due5.end(), std::find(due5.begin(), due5.end(), tactical_abilities::kChannelForcePoints));
    const auto *pool = g5->chargePool(sw5e::kChannelForcePoolId);
    ASSERT_NE(nullptr, pool);
    EXPECT_EQ(3, pool->max);
    EXPECT_EQ(3, pool->current);

    auto channelSpell = _env.spellMap.at(tactical_abilities::kChannelForcePoints);

    // Refused at full FP, spending 0 uses (even with cheat=false or cheat=true).
    auto fullRes = tactical_abilities::executeCustomAbility(*_game, *g5, g5, *channelSpell, false);
    EXPECT_FALSE(fullRes.ok);
    EXPECT_EQ("full_fp", fullRes.reason);
    EXPECT_EQ(3, g5->chargePool(sw5e::kChannelForcePoolId)->current);
    auto fullCheat = tactical_abilities::executeCustomAbility(*_game, *g5, g5, *channelSpell, true);
    EXPECT_FALSE(fullCheat.ok);

    // Spend FP -> Channel restores 10 FP cleanly and decrements pool; Short Rest does NOT refill it; Long Rest DOES.
    g5->setCurrentForcePoints(15);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *g5, g5, *channelSpell, false).ok);
    EXPECT_EQ(25, g5->currentForce());
    EXPECT_EQ(2, g5->chargePool(sw5e::kChannelForcePoolId)->current);

    g5->setCurrentForcePoints(35); // cap at max (40) -> +5 gained
    auto res2 = tactical_abilities::executeCustomAbility(*_game, *g5, g5, *channelSpell, false);
    ASSERT_TRUE(res2.ok) << "reason=" << res2.reason
                         << " fp=" << g5->currentForce() << "/" << g5->maxForcePoints()
                         << " pool=" << (g5->chargePool(sw5e::kChannelForcePoolId) ? g5->chargePool(sw5e::kChannelForcePoolId)->current : -1);
    EXPECT_EQ(40, g5->currentForce());
    EXPECT_EQ(1, g5->chargePool(sw5e::kChannelForcePoolId)->current);

    g5->setCurrentForcePoints(10);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *g5, g5, *channelSpell, false).ok);
    EXPECT_EQ(20, g5->currentForce());
    EXPECT_EQ(0, g5->chargePool(sw5e::kChannelForcePoolId)->current);

    auto emptyRes = tactical_abilities::executeCustomAbility(*_game, *g5, g5, *channelSpell, false);
    EXPECT_FALSE(emptyRes.ok);
    EXPECT_EQ("no_charges", emptyRes.reason);

    g5->onRested(sw5e::RestKind::Short);
    EXPECT_EQ(0, g5->chargePool(sw5e::kChannelForcePoolId)->current);
    g5->onRested(sw5e::RestKind::Long);
    EXPECT_EQ(3, g5->chargePool(sw5e::kChannelForcePoolId)->current);
}

TEST_F(Combat6Test, scout_second_wind_normal_speed_removes_exhaustion_and_grants_non_stacking_temp_hp) {
    auto s2 = makeCreature("s2", ClassType::Scout, 2, Faction::Player, glm::vec3(0.0f));
    auto due2 = tactical_abilities::abilitiesDue(s2->attributes(), 50);
    EXPECT_EQ(due2.end(), std::find(due2.begin(), due2.end(), tactical_abilities::kSecondWind));
    EXPECT_EQ(nullptr, s2->chargePool(sw5e::kSecondWindPoolId));

    auto scout6 = makeCreature("s6", ClassType::Scout, 6, Faction::Player, glm::vec3(0.0f), 100);
    auto due6 = tactical_abilities::abilitiesDue(scout6->attributes(), 50);
    EXPECT_NE(due6.end(), std::find(due6.begin(), due6.end(), tactical_abilities::kSecondWind));
    ASSERT_NE(nullptr, scout6->chargePool(sw5e::kSecondWindPoolId));
    EXPECT_EQ(1, scout6->chargePool(sw5e::kSecondWindPoolId)->max);

    auto swSpell = _env.spellMap.at(tactical_abilities::kSecondWind);
    EXPECT_FLOAT_EQ(0.4f, swSpell->conjTime);
    EXPECT_FLOAT_EQ(1.0f, swSpell->castTime);

    // Normal-speed queued CastSpellAtObjectAction under Shocked: takes Cast time, removes Exhaustion 4->3,
    // restores un-halved max HP (100), grants Temp HP (1d10 + 6 = 7..16), and does NOT forfeit attack round.
    ASSERT_TRUE(scout6->applyExhaustionLevels(4));
    EXPECT_EQ(50, scout6->maxHitPoints());
    ASSERT_TRUE(scout6->applyShocked(12.0f));
    ASSERT_FALSE(scout6->attackRoundForfeitPending());

    auto act = _game->newAction<CastSpellAtObjectAction>(swSpell, scout6, std::nullopt);
    scout6->addAction(act);
    for (int step = 0; step < 60 && !act->isCompleted(); ++step) {
        _game->combat().update(0.1f);
        scout6->update(0.1f);
    }
    EXPECT_TRUE(act->isCompleted());
    EXPECT_FALSE(scout6->attackRoundForfeitPending());
    EXPECT_EQ(3, scout6->exhaustionLevel());
    EXPECT_EQ(100, scout6->maxHitPoints());
    const int tempHp1 = scout6->temporaryHitPoints();
    EXPECT_GE(tempHp1, 7);
    EXPECT_LE(tempHp1, 16);
    EXPECT_EQ(0, scout6->chargePool(sw5e::kSecondWindPoolId)->current);

    // Spent until Short/Long Rest.
    auto spentRes = tactical_abilities::executeCustomAbility(*_game, *scout6, scout6, *swSpell, false);
    EXPECT_FALSE(spentRes.ok);
    EXPECT_EQ("no_charges", spentRes.reason);

    // Short Rest refills Second Wind; Temp HP at Exhaustion 0 respects COMBAT-5 higher-pool-only no-stack rule.
    scout6->onRested(sw5e::RestKind::Short);
    EXPECT_EQ(1, scout6->chargePool(sw5e::kSecondWindPoolId)->current);
    ASSERT_TRUE(scout6->removeExhaustionLevels(3));
    EXPECT_EQ(0, scout6->exhaustionLevel());
    scout6->applyEffect(
        _game->newEffect<TemporaryHitPointsEffect>(25),
        DurationType::Temporary,
        60.0f);
    EXPECT_EQ(25, scout6->temporaryHitPoints());
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *scout6, scout6, *swSpell, false).ok);
    EXPECT_EQ(25, scout6->temporaryHitPoints()); // 1d10+6 <= 16 < 25, higher Temp HP kept
}

TEST_F(Combat6Test, lethal_sidearm_blade_nodamage_grenade_heavy_melee_and_zero_mod_edges) {
    auto attacker = makeCreature("atk_edges", ClassType::Soldier, 20, Faction::Player, glm::vec3(0.0f));
    attacker->attributes().addFeat(FeatType::ForceSensitive);
    attacker->attributes().addFeat(FeatType::WeaponFocusBlaster);
    attacker->attributes().addFeat(FeatType::WeaponFocusMeleeWeapons);
    attacker->attributes().addFeat(FeatType::WeaponFocusBlasterRifle);
    attacker->attributes().addFeat(FeatType::WeaponFocusGrenade);

    // 1. Lethal Sidearm and Blade crits kill target and skip applying 6s edge flags (raw timers remain 0).
    auto fragile1 = makeCreature("frag1", ClassType::Soldier, 1, Faction::Hostile1, glm::vec3(2.0f, 0.0f, 0.0f), 1);
    resolveCriticalStrike(*attacker, *fragile1, makeWeapon("sidearm_lethal", kBasePistol));
    EXPECT_TRUE(fragile1->isDead());
    EXPECT_FALSE(fragile1->hasNextIncomingAttackAdvantage());
    EXPECT_FLOAT_EQ(0.0f, fragile1->nextIncomingAttackAdvantageSeconds());

    auto fragile2 = makeCreature("frag2", ClassType::Soldier, 1, Faction::Hostile1, glm::vec3(1.5f, 0.0f, 0.0f), 1);
    resolveCriticalStrike(*attacker, *fragile2, makeWeapon("blade_lethal", kBaseMeleeBlade));
    EXPECT_TRUE(fragile2->isDead());
    EXPECT_FALSE(fragile2->hasNextAttackDisadvantage());
    EXPECT_FLOAT_EQ(0.0f, fragile2->nextAttackDisadvantageSeconds());

    // 2. ItemProperty::NoDamage weapons deal 0 damage and do NOT apply Sidearm/Blade/Rifle crit riders.
    auto target = makeCreature("tough_dummy", ClassType::Soldier, 1, Faction::Hostile1, glm::vec3(1.5f, 0.0f, 0.0f), 5000);
    int hpBefore = target->currentHitPoints();
    resolveCriticalStrike(*attacker, *target, makeNoDamageWeapon("nd_pistol", kBasePistol));
    EXPECT_EQ(hpBefore, target->currentHitPoints());
    EXPECT_FALSE(target->hasNextIncomingAttackAdvantage());

    resolveCriticalStrike(*attacker, *target, makeNoDamageWeapon("nd_blade", kBaseMeleeBlade));
    EXPECT_EQ(hpBefore, target->currentHitPoints());
    EXPECT_FALSE(target->hasNextAttackDisadvantage());

    resolveCriticalStrike(*attacker, *target, makeNoDamageWeapon("nd_rifle", kBaseRifle));
    EXPECT_EQ(hpBefore, target->currentHitPoints());

    target->resetCombat6State();
    // 3. WeaponFocusGrenade crits through AttackBuffer get NO COMBAT-6 damage/edge rider (1d6 * 2 <= 12).
    auto grenade = makeWeapon("frag_gren", kBaseGrenadeCrit);
    for (int i = 0; i < 6; ++i) {
        hpBefore = target->currentHitPoints();
        resolveCriticalStrike(*attacker, *target, grenade);
        const int dmg = hpBefore - target->currentHitPoints();
        EXPECT_GE(dmg, 2);
        EXPECT_LE(dmg, 12);
    }
    EXPECT_FALSE(target->hasNextIncomingAttackAdvantage());
    EXPECT_FALSE(target->hasNextAttackDisadvantage());

    // 4. Heavy + melee uses Strength mod (+4), while Dex=8 (-1) does not help melee Heavy; mod <= 0 adds 0 penalty.
    auto meleeHeavy = makeWeapon("melee_heavy", kBaseMeleeHeavy);
    attacker->attributes().setAbilityScore(Ability::Strength, 10);
    attacker->attributes().setAbilityScore(Ability::Dexterity, 10);
    hpBefore = target->currentHitPoints();
    resolveCriticalStrike(*attacker, *target, meleeHeavy);
    const int baseMeleeHeavyCrit = hpBefore - target->currentHitPoints(); // deterministic 1d1 * 2 + 0 Str

    attacker->attributes().addFeat(FeatType::WeaponFocusHeavyWeapons);
    attacker->attributes().setAbilityScore(Ability::Strength, 18); // +4 Str mod
    attacker->attributes().setAbilityScore(Ability::Dexterity, 8); // -1 Dex mod (ignored for melee Heavy)
    hpBefore = target->currentHitPoints();
    resolveCriticalStrike(*attacker, *target, meleeHeavy);
    const int strMeleeHeavyCrit = hpBefore - target->currentHitPoints();
    // Base weapon damage on melee also adds +4 Str (multiplied 2x = +8) plus +4 COMBAT-6 Str rider once = +12 over Str 10 base!
    // Check cleanly against same Str 18 without focus.
    attacker->attributes().removeFeat(FeatType::WeaponFocusHeavyWeapons);
    hpBefore = target->currentHitPoints();
    resolveCriticalStrike(*attacker, *target, meleeHeavy);
    const int noFocusStr18Crit = hpBefore - target->currentHitPoints();
    EXPECT_EQ(4, strMeleeHeavyCrit - noFocusStr18Crit);
    EXPECT_GE(baseMeleeHeavyCrit, 2);

    // Negative modifier (Dex 8 -> -1 on ranged Heavy, Str 8 -> -1 on Crushing) never subtracts damage.
    attacker->attributes().addFeat(FeatType::WeaponFocusHeavyWeapons);
    auto rangedHeavy = makeWeapon("ranged_heavy", kBaseHeavy);
    attacker->attributes().setAbilityScore(Ability::Dexterity, 8);
    hpBefore = target->currentHitPoints();
    resolveCriticalStrike(*attacker, *target, rangedHeavy);
    const int heavyWithFocusNegDex = hpBefore - target->currentHitPoints();
    attacker->attributes().removeFeat(FeatType::WeaponFocusHeavyWeapons);
    hpBefore = target->currentHitPoints();
    resolveCriticalStrike(*attacker, *target, rangedHeavy);
    const int heavyNoFocusNegDex = hpBefore - target->currentHitPoints();
    EXPECT_EQ(heavyNoFocusNegDex, heavyWithFocusNegDex);

    attacker->attributes().setAbilityScore(Ability::Strength, 8);
    auto club = makeWeapon("club_neg_str", kBaseSimpleCrushing);
    hpBefore = target->currentHitPoints();
    resolveCriticalStrike(*attacker, *target, club);
    const int crushNoFocusNegStr = hpBefore - target->currentHitPoints();
    attacker->attributes().addFeat(FeatType::WeaponFocusSimpleWeapons);
    hpBefore = target->currentHitPoints();
    resolveCriticalStrike(*attacker, *target, club);
    const int crushWithFocusNegStr = hpBefore - target->currentHitPoints();
    EXPECT_EQ(crushNoFocusNegStr, crushWithFocusNegStr);
}

TEST_F(Combat6Test, steady_aim_knockback_force_step_expiry_and_turn_cycle) {
    auto scoundrel3 = makeCreature("scd_kb", ClassType::Scoundrel, 3, Faction::Player, glm::vec3(0.0f));
    auto foe = makeCreature("foe_kb", ClassType::Soldier, 1, Faction::Hostile1, glm::vec3(5.0f, 0.0f, 0.0f), 500);
    scoundrel3->attributes().addFeat(FeatType::ForceSensitive);
    scoundrel3->addBaseForcePoints(40);
    scoundrel3->setCurrentForcePoints(40);

    // 1. Area::knockbackCreature is involuntary displacement and does NOT block Steady Aim.
    ASSERT_TRUE(_area->knockbackCreature(*scoundrel3, glm::vec2(-1.0f, 0.0f), 2.0f, true));
    EXPECT_FALSE(scoundrel3->movedRecentlyForSteadyAim());
    auto steadySpell = _env.spellMap.at(tactical_abilities::kSteadyAim);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *scoundrel3, scoundrel3, *steadySpell, false).ok);
    EXPECT_TRUE(scoundrel3->isSteadyAimRooted());
    EXPECT_TRUE(scoundrel3->hasSteadyAimAdvantage());

    // 2. kForceStep is blocked while Steady Aim rooted.
    auto stepSpell = _env.spellMap.at(tactical_abilities::kForceStep);
    auto stepRooted = tactical_abilities::executeCustomAbility(*_game, *scoundrel3, foe, *stepSpell, false);
    EXPECT_FALSE(stepRooted.ok);
    EXPECT_EQ("steady_aim_rooted", stepRooted.reason);

    // 3. Unused Steady Aim advantage and root expire after 3 s without attacking; kForceStep then succeeds and sets movedRecently.
    scoundrel3->update(3.1f);
    EXPECT_FALSE(scoundrel3->hasSteadyAimAdvantage());
    EXPECT_FALSE(scoundrel3->isSteadyAimRooted());
    auto stepAfter = tactical_abilities::executeCustomAbility(*_game, *scoundrel3, foe, *stepSpell, false);
    ASSERT_TRUE(stepAfter.ok) << stepAfter.reason;
    EXPECT_TRUE(scoundrel3->movedRecentlyForSteadyAim());
    auto movedBlocked = tactical_abilities::executeCustomAbility(*_game, *scoundrel3, scoundrel3, *steadySpell, false);
    EXPECT_FALSE(movedBlocked.ok);
    EXPECT_EQ("moved_recently", movedBlocked.reason);
}

TEST_F(Combat6Test, guardian_prestige_channel_pb_growth_and_auto_level_grants) {
    // 1. JediWeaponMaster >= 3 and SithMarauder >= 3 qualify via guardianLineLevel even with 0 JediGuardian levels.
    auto wm3 = makeCreature("wm3", ClassType::JediWeaponMaster, 3, Faction::Player, glm::vec3(0.0f));
    auto wmDue = tactical_abilities::abilitiesDue(wm3->attributes(), 50);
    EXPECT_NE(wmDue.end(), std::find(wmDue.begin(), wmDue.end(), tactical_abilities::kChannelForcePoints));
    ASSERT_NE(nullptr, wm3->chargePool(sw5e::kChannelForcePoolId));
    EXPECT_EQ(2, wm3->chargePool(sw5e::kChannelForcePoolId)->max);

    auto sm3 = makeCreature("sm3", ClassType::SithMarauder, 3, Faction::Player, glm::vec3(0.0f));
    auto smDue = tactical_abilities::abilitiesDue(sm3->attributes(), 20);
    EXPECT_NE(smDue.end(), std::find(smDue.begin(), smDue.end(), tactical_abilities::kChannelForcePoints));
    ASSERT_NE(nullptr, sm3->chargePool(sw5e::kChannelForcePoolId));
    EXPECT_EQ(2, sm3->chargePool(sw5e::kChannelForcePoolId)->max);

    // 2. PB level-up growth (4 -> 5 raises PB 2 -> 3) preserves spent charges and increases current by max delta.
    auto g4 = makeCreature("g4", ClassType::JediGuardian, 4, Faction::Player, glm::vec3(0.0f));
    g4->addBaseForcePoints(40);
    g4->setCurrentForcePoints(15);
    ASSERT_NE(nullptr, g4->chargePool(sw5e::kChannelForcePoolId));
    EXPECT_EQ(2, g4->chargePool(sw5e::kChannelForcePoolId)->max);
    EXPECT_EQ(2, g4->chargePool(sw5e::kChannelForcePoolId)->current);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *g4, g4, *_env.spellMap.at(tactical_abilities::kChannelForcePoints), false).ok);
    EXPECT_EQ(1, g4->chargePool(sw5e::kChannelForcePoolId)->current);

    g4->attributes().addClassLevels(_env.classes->get(ClassType::JediGuardian).get(), 1); // Lv 5 -> PB 3
    g4->syncSuperiorityPool();
    EXPECT_EQ(3, g4->chargePool(sw5e::kChannelForcePoolId)->max);
    EXPECT_EQ(2, g4->chargePool(sw5e::kChannelForcePoolId)->current);

    // 3. autoLevelCreature grants COMBAT-6 abilities and syncs charge pools on level 3+.
    auto scout2 = makeCreature("auto_sct2", ClassType::Scout, 2, Faction::Player, glm::vec3(0.0f));
    EXPECT_FALSE(scout2->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kSecondWind)));
    EXPECT_EQ(nullptr, scout2->chargePool(sw5e::kSecondWindPoolId));
    EXPECT_EQ(1, autoLevelCreature(*_game, *scout2, 3));
    EXPECT_TRUE(scout2->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kSecondWind)));
    ASSERT_NE(nullptr, scout2->chargePool(sw5e::kSecondWindPoolId));
    EXPECT_EQ(1, scout2->chargePool(sw5e::kSecondWindPoolId)->max);

    auto scd2 = makeCreature("auto_scd2", ClassType::Scoundrel, 2, Faction::Player, glm::vec3(0.0f));
    EXPECT_FALSE(scd2->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kSteadyAim)));
    EXPECT_EQ(1, autoLevelCreature(*_game, *scd2, 3));
    EXPECT_TRUE(scd2->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kSteadyAim)));
}

TEST_F(Combat6Test, second_wind_superseded_temp_hp_and_queued_dead_target_fallback) {
    auto scout6 = makeCreature("sct_edge", ClassType::Scout, 6, Faction::Player, glm::vec3(0.0f));
    auto swSpell = _env.spellMap.at(tactical_abilities::kSecondWind);

    // 1. At Exhaustion 1 with higher Temp HP (40), Second Wind removes Exhaustion cleanly and keeps 40 Temp HP.
    ASSERT_TRUE(scout6->applyExhaustionLevels(1));
    scout6->applyEffect(_game->newEffect<TemporaryHitPointsEffect>(40), DurationType::Temporary, 60.0f);
    ASSERT_EQ(40, scout6->temporaryHitPoints());
    auto supRes = tactical_abilities::executeCustomAbility(*_game, *scout6, scout6, *swSpell, false);
    ASSERT_TRUE(supRes.ok);
    EXPECT_EQ(0, scout6->exhaustionLevel());
    EXPECT_EQ(40, scout6->temporaryHitPoints());
    EXPECT_EQ(0, scout6->chargePool(sw5e::kSecondWindPoolId)->current);

    // 2. Normal-speed queued CastSpellAtObjectAction with a dead external target falls back to self cleanly.
    scout6->onRested(sw5e::RestKind::Short);
    scout6->update(120.0f); // expire previous Temp HP
    EXPECT_EQ(0, scout6->temporaryHitPoints());
    ASSERT_EQ(1, scout6->chargePool(sw5e::kSecondWindPoolId)->current);

    auto corpse = makeCreature("corpse", ClassType::Soldier, 1, Faction::Hostile1, glm::vec3(3.0f, 0.0f, 0.0f), 10);
    corpse->setCurrentHitPoints(0);
    ASSERT_TRUE(corpse->isDead());

    auto act = _game->newAction<CastSpellAtObjectAction>(swSpell, corpse, std::nullopt);
    scout6->addAction(act);
    for (int step = 0; step < 60 && !act->isCompleted(); ++step) {
        _game->combat().update(0.1f);
        scout6->update(0.1f);
    }
    EXPECT_TRUE(act->isCompleted());
    EXPECT_EQ(0, scout6->chargePool(sw5e::kSecondWindPoolId)->current);
    EXPECT_GT(scout6->temporaryHitPoints(), 0);
}

TEST_F(Combat6Test, companion_brain_ignores_combat6_for_enemies_and_handles_party_talents) {
    auto leader = makeCreature("leader_cb", ClassType::Soldier, 6, Faction::Player, glm::vec3(0.0f));
    _game->party().addMember(kNpcPlayer, leader);

    // 1. Enemy knowing only COMBAT-6 spells (341..343) is NOT classified as a Force caster or healer.
    auto closerSoldier = makeCreature("foe_closer", ClassType::Soldier, 4, Faction::Hostile1, glm::vec3(4.0f, 0.0f, 0.0f), 200);
    auto combat6Enemy = makeCreature("foe_combat6", ClassType::JediGuardian, 6, Faction::Hostile1, glm::vec3(6.0f, 0.0f, 0.0f), 200);
    combat6Enemy->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kSteadyAim));
    combat6Enemy->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kChannelForcePoints));
    combat6Enemy->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kSecondWind));
    leader->setObjectSeen(closerSoldier, true);
    leader->setObjectSeen(combat6Enemy, true);

    // Damaged Companion (Scout 6) with existing 25 Temp HP at Ex 0 skips Second Wind, then picks kSecondWind when Temp HP is 0.
    auto scout = makeCreature("cb_scout", ClassType::Scout, 6, Faction::Player, glm::vec3(0.0f, 1.0f, 0.0f), 200);
    scout->setCurrentHitPoints(40); // healthRatio = 0.20 < kHealThreshold
    scout->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kSecondWind));
    scout->applyEffect(_game->newEffect<TemporaryHitPointsEffect>(25), DurationType::Temporary, 60.0f);
    _game->party().addAvailableMember(0, scout);
    ASSERT_TRUE(_game->party().addMember(0, scout));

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
    auto queuedAttackTarget = [](const Creature &c) -> uint32_t {
        for (const auto &act : c.actions()) {
            if (act->type() == ActionType::AttackObject) {
                if (auto ao = std::dynamic_pointer_cast<AttackObjectAction>(act)) {
                    return ao->target() ? ao->target()->id() : 0;
                }
            }
        }
        return 0;
    };

    companion::runCompanionBrainRound(*_game, *scout);
    EXPECT_NE(tactical_abilities::kSecondWind, queuedSpellId(*scout));
    EXPECT_EQ(closerSoldier->id(), queuedAttackTarget(*scout));

    scout->clearAllActions();
    scout->update(61.0f); // Temp HP expires -> Second Wind becomes worthwhile
    ASSERT_EQ(0, scout->temporaryHitPoints());
    companion::runCompanionBrainRound(*_game, *scout);
    EXPECT_EQ(tactical_abilities::kSecondWind, queuedSpellId(*scout));
    _game->party().removeMember(0);

    // 2. Scoundrel 3 with kSteadyAim skips Buff when melee-out-of-reach or movedRecently, and picks kSteadyAim when stationary in ranged, then skips once advantage active.
    auto scd = makeCreature("cb_scd", ClassType::Scoundrel, 3, Faction::Player, glm::vec3(-1.0f, 0.0f, 0.0f), 200);
    scd->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kSteadyAim));
    _game->party().addAvailableMember(1, scd);
    ASSERT_TRUE(_game->party().addMember(1, scd));

    companion::runCompanionBrainRound(*_game, *scd);
    EXPECT_NE(tactical_abilities::kSteadyAim, queuedSpellId(*scd));

    scd->clearAllActions();
    scd->equip(InventorySlots::rightWeapon, makeWeapon("cb_pistol", kBasePistol));

    ASSERT_TRUE(_area->moveCreature(scd, glm::vec2(0.0f, 1.0f), true, 0.2f, 5.0f));
    ASSERT_TRUE(scd->movedRecentlyForSteadyAim());
    companion::runCompanionBrainRound(*_game, *scd);
    EXPECT_NE(tactical_abilities::kSteadyAim, queuedSpellId(*scd));

    scd->clearAllActions();
    scd->update(3.1f);
    ASSERT_FALSE(scd->movedRecentlyForSteadyAim());
    companion::runCompanionBrainRound(*_game, *scd);
    EXPECT_EQ(tactical_abilities::kSteadyAim, queuedSpellId(*scd));

    scd->clearAllActions();
    scd->activateSteadyAim(sw5e::kSteadyAimDurationSeconds);
    ASSERT_TRUE(scd->hasSteadyAimAdvantage());
    companion::runCompanionBrainRound(*_game, *scd);
    EXPECT_NE(tactical_abilities::kSteadyAim, queuedSpellId(*scd));
    _game->party().removeMember(1);

    // 3. Guardian 5 skips kChannelForcePoints at full FP, and picks it when missing >= 10 FP.
    auto guard = makeCreature("cb_guard", ClassType::JediGuardian, 5, Faction::Player, glm::vec3(-1.0f, 0.0f, 0.0f), 200);
    guard->addBaseForcePoints(40);
    guard->setCurrentForcePoints(40);
    guard->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kChannelForcePoints));
    _game->party().addAvailableMember(2, guard);
    ASSERT_TRUE(_game->party().addMember(2, guard));

    companion::runCompanionBrainRound(*_game, *guard);
    EXPECT_NE(tactical_abilities::kChannelForcePoints, queuedSpellId(*guard));

    guard->clearAllActions();
    guard->setCurrentForcePoints(15);
    companion::runCompanionBrainRound(*_game, *guard);
    EXPECT_EQ(tactical_abilities::kChannelForcePoints, queuedSpellId(*guard));
    _game->party().removeMember(2);
}
