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
#include "../support/nsscomp.h"

#include "reone/game/action/castspellatobject.h"
#include "reone/game/combat.h"
#include "reone/game/d20/attributes.h"
#include "reone/game/d20/class.h"
#include "reone/game/d20/classes.h"
#include "reone/game/d20/feats.h"
#include "reone/game/d20/spell.h"
#include "reone/game/d20/spells.h"
#include "reone/game/d20/sw5erules.h"
#include "reone/game/d20/tacticalabilities.h"
#include "reone/game/game.h"
#include "reone/game/object/area.h"
#include "reone/game/object/creature.h"
#include "reone/game/object/item.h"
#include "reone/game/object/module.h"
#include "reone/game/party.h"
#include "reone/game/reputes.h"
#include "reone/game/script/routines.h"
#include "reone/resource/2da.h"
#include "reone/resource/gff.h"
#include "reone/resource/provider/scripts.h"
#include "reone/resource/provider/textures.h"
#include "reone/resource/strings.h"

#include <algorithm>
#include <map>
#include <memory>
#include <optional>
#include <string>
#include <unordered_map>
#include <vector>

using namespace reone;
using namespace reone::game;
using namespace reone::resource;
using namespace reone::testsupport;
using namespace testing;

namespace {

constexpr int kBasePlainBelt = 7;

std::shared_ptr<Spell> makeBondTestSpell(
    int id,
    std::string label,
    std::string name,
    int fp,
    int pips,
    bool hostile,
    char rangeLetter,
    float range,
    std::string impactScript = "",
    int userType = 1,
    int category = 0x1101) {
    auto s = std::make_shared<Spell>();
    s->type = static_cast<SpellType>(id);
    s->label = std::move(label);
    s->name = std::move(name);
    s->forcePoints = fp;
    s->pips = pips;
    s->hostile = hostile;
    s->rangeLetter = rangeLetter;
    s->range = range;
    s->impactScript = std::move(impactScript);
    s->userType = userType;
    s->category = category;
    s->castTime = 0.0f;
    s->conjTime = 0.0f;
    return s;
}

struct Bond1Env {
    std::vector<std::shared_ptr<TwoDA>> keepAlive;
    std::unique_ptr<Classes> classes;
    std::unique_ptr<Textures> textures;
    std::unique_ptr<Strings> emptyStrings;
    std::unique_ptr<Feats> feats;
    std::unordered_map<int, std::shared_ptr<Spell>> spellMap;
};

class Bond1TestFixture : public Test {
protected:
    void SetUp() override {
        _engine.init();
        installTables();
        _game = std::make_unique<Game>(GameID::KotOR, std::filesystem::path {}, _engine.options(), _engine.services(), _console);
        _game->initLocalServices();
        _routines = std::make_unique<Routines>(GameID::KotOR, _game.get(), &_engine.services());
        _routines->init();

        _reputes = std::make_unique<Reputes>(_engine.services().resource.twoDas);
        auto &mockRep = _engine.gameModule().reputes();
        mockRep.pvpDelegate = _reputes.get();
        ON_CALL(mockRep, getIsEnemy(An<const Creature &>(), An<const Creature &>()))
            .WillByDefault(Invoke([](const Creature &a, const Creature &b) {
                auto isHostile = [](Faction f) {
                    return f == Faction::Hostile1 || f == Faction::Hostile2;
                };
                return isHostile(a.faction()) != isHostile(b.faction());
            }));

        ON_CALL(_engine.sceneModule().graphs(), get(_)).WillByDefault(ReturnRef(_sceneGraph));
        ON_CALL(_engine.resourceModule().scripts(), get(_))
            .WillByDefault(Return(std::shared_ptr<script::ScriptProgram>()));

        _area = _game->newArea();
        TestGameModule::setActiveModuleArea(*_game, _area);
    }

    void TearDown() override {
        _engine.gameModule().reputes().pvpDelegate = nullptr;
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
            clsRows.push_back({"1", "2", "10", "4", "10", "10", "10", "10", "10", "10",
                               "sol", "cls_st_soldier", "cls_atk_1", "sol", "sol", "",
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
        for (int i = 0; i < 160; ++i) {
            featRows.push_back(TwoDA::newRow(
                std::to_string(i),
                {"FEAT_" + std::to_string(i), std::to_string(1000 + i), std::to_string(2000 + i),
                 "", "", "1", "1", "1", "1", "1", "1", "1",
                 "-1", "-1", "-1", "****", "****", "1", "1", "1", "-1", "****",
                 "****", "****", "****", "****"}));
        }
        auto feat2da = std::make_shared<TwoDA>(featCols, std::move(featRows));
        _env.keepAlive.push_back(feat2da);

        std::vector<std::vector<std::string>> baseItemRows(kBasePlainBelt + 1,
            {"Generic", "20", "1.5", "2", "1", "4", "6", "48", "w_medswrd", "1", "1", "2", "-1", "", "2", "-1"});
        baseItemRows[kBasePlainBelt] = {"Belt", "21", "0", "0", "0", "0", "0", "0x00400", "I_Belt", "0", "0", "0", "-1", "", "1", "-1"};
        auto baseitems2da = makeTable(
            {"label", "itemtype", "maxattackrange", "crithitmult", "critthreat", "damageflags", "dietoroll",
             "equipableslots", "itemclass", "numdice", "weapontype", "weaponwield",
             "ammunitiontype", "bodyvar", "weaponsize", "reqfeat0"},
            baseItemRows);

        std::vector<std::vector<std::string>> appRows(8, {"row", "B"});
        auto appearance2da = makeTable({"label", "modeltype"}, appRows);

        ON_CALL(_engine.resourceModule().twoDas(), get(_)).WillByDefault(Invoke([=](const std::string &res) -> std::shared_ptr<TwoDA> {
            if (res == "classes") return classes2da;
            if (res == "cls_atk_1") return atk;
            if (res == "cls_st_soldier") return save;
            if (res == "acbonus") return acbonus;
            if (res == "featgain") return featgain;
            if (res == "skills") return skills;
            if (res == "feat") return feat2da;
            if (res == "baseitems") return baseitems2da;
            if (res == "appearance") return appearance2da;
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

        auto addSpell = [&](const std::shared_ptr<Spell> &sp) {
            _env.spellMap[static_cast<int>(sp->type)] = sp;
        };
        addSpell(makeBondTestSpell(18, "FORCE_POWER_AURA", "Force Aura", 10, 1, false, 'P', 0.0f, "b_self_haste", 1, 0x1101));
        addSpell(makeBondTestSpell(43, "FORCE_POWER_SHOCK", "Shock", 15, 1, true, 'M', 15.0f, "b_hostile_ac", 1, 0x1102));
        addSpell(makeBondTestSpell(61, "BOND_RANGED_BUFF", "Valor", 15, 1, false, 'S', 10.0f, "b_ranged_ac", 1, 0x1101));
        addSpell(makeBondTestSpell(tactical_abilities::kBeaconOfHope, "SW_BEACON_OF_HOPE", "Beacon of Hope", 20, 3, false, 'P', 0.0f, "b_beacon_ac", 1, 0x2301));

        ON_CALL(_engine.gameModule().spells(), get(_)).WillByDefault(Invoke([&](SpellType type) -> std::shared_ptr<Spell> {
            auto it = _env.spellMap.find(static_cast<int>(type));
            return it != _env.spellMap.end() ? it->second : nullptr;
        }));
    }

    void installScript(const std::string &resRef, const std::string &source) {
        auto program = compileNssRoundTrip(resRef, source, *_routines);
        EXPECT_CALL(_engine.resourceModule().scripts(), get(resRef))
            .Times(AnyNumber())
            .WillRepeatedly(Return(program));
    }

    std::shared_ptr<Creature> makeUnit(
        const std::string &tag,
        const glm::vec3 &pos = glm::vec3(0.0f),
        Faction faction = Faction::Player,
        ClassType cls = ClassType::JediConsular,
        int level = 5,
        int maxHp = 100,
        int wis = 10,
        int cha = 10) {
        auto c = _game->newCreature();
        c->setTag(tag);
        c->setName(tag);
        c->setPosition(pos);
        c->setFaction(faction);
        c->setMaxHitPoints(maxHp);
        c->setCurrentHitPoints(maxHp);
        auto cl = _env.classes->get(cls);
        c->attributes().addClassLevels(cl.get(), level);
        c->attributes().setAbilityScore(Ability::Wisdom, wis);
        c->attributes().setAbilityScore(Ability::Charisma, cha);
        if (cls != ClassType::Soldier && cls != ClassType::Scout && cls != ClassType::Scoundrel) {
            c->attributes().addFeat(FeatType::ForceSensitive);
            c->addBaseForcePoints(200);
            c->setCurrentForcePoints(200);
        }
        _area->add(c);
        return c;
    }

    std::shared_ptr<Item> makeItem(const std::string &tag) {
        auto item = _game->newItem();
        item->setTag(tag);
        return item;
    }

    bool castQueuedToCompletion(
        Creature &caster,
        int spellId,
        const std::shared_ptr<Object> &target,
        std::optional<std::shared_ptr<Item>> item = std::nullopt) {
        auto sp = _env.spellMap.at(spellId);
        auto act = _game->newAction<CastSpellAtObjectAction>(sp, target, item);
        act->setInstant(true);
        caster.addAction(act);
        for (int tick = 0; tick < 80 && !act->isCompleted(); ++tick) {
            _game->combat().update(0.1f);
            caster.update(0.1f);
        }
        return act->isCompleted();
    }

    void bondPair(Creature &a, Creature &b, int tier) {
        a.setForceBond(b.id(), tier);
        b.setForceBond(a.id(), tier);
        a.syncForceBondSharePool(&b);
        b.syncForceBondSharePool(&a);
    }

    void advanceSeconds(Creature &c, float seconds) {
        const int steps = std::max(1, static_cast<int>(seconds / 0.5f));
        const float dt = seconds / static_cast<float>(steps);
        for (int i = 0; i < steps; ++i) {
            c.update(dt);
        }
    }

    TestEngine _engine;
    StubConsole _console;
    NiceMock<scene::MockSceneGraph> _sceneGraph;
    Bond1Env _env;
    std::unique_ptr<Game> _game;
    std::unique_ptr<Routines> _routines;
    std::unique_ptr<Reputes> _reputes;
    std::shared_ptr<Area> _area;
};

} // namespace

TEST_F(Bond1TestFixture, unbonded_baseline_pool_sync_distance_gating_and_partner_switch) {
    auto a = makeUnit("BondA", glm::vec3(0.0f), Faction::Player, ClassType::JediConsular, 5, 100, 16, 14);
    auto b = makeUnit("BondB", glm::vec3(2.5f, 0.0f, 0.0f), Faction::Player, ClassType::JediSentinel, 5, 100, 14, 10);
    auto c = makeUnit("BondC", glm::vec3(2.0f, 0.0f, 0.0f), Faction::Player, ClassType::Soldier, 5, 100, 6, 6);

    // Unbonded baseline
    EXPECT_EQ(0u, a->forceBondPartnerId());
    EXPECT_EQ(0, a->forceBondTier());
    EXPECT_EQ(nullptr, a->activeForceBondPartner(1));
    EXPECT_EQ(nullptr, a->chargePool(sw5e::kForceBondSharePoolId));

    // Tier 1..3 range gating (3m, 9m, 90m)
    bondPair(*a, *b, 1);
    EXPECT_NE(nullptr, a->activeForceBondPartner(1));
    EXPECT_EQ(nullptr, a->chargePool(sw5e::kForceBondSharePoolId));
    b->setPosition(glm::vec3(4.0f, 0.0f, 0.0f));
    EXPECT_EQ(nullptr, a->activeForceBondPartner(1));
    bondPair(*a, *b, 2);
    EXPECT_NE(nullptr, a->activeForceBondPartner(2));
    b->setPosition(glm::vec3(12.0f, 0.0f, 0.0f));
    EXPECT_EQ(nullptr, a->activeForceBondPartner(2));
    bondPair(*a, *b, 3);
    EXPECT_NE(nullptr, a->activeForceBondPartner(3));
    b->setPosition(glm::vec3(95.0f, 0.0f, 0.0f));
    EXPECT_EQ(nullptr, a->activeForceBondPartner(3));

    // Phase conflict blocks partner resolution
    b->setPosition(glm::vec3(1.0f, 0.0f, 0.0f));
    _reputes->setPhase(a->id(), 1);
    _reputes->setPhase(b->id(), 2);
    EXPECT_EQ(nullptr, a->activeForceBondPartner(1));
    _reputes->clearAllPhases();
    EXPECT_NE(nullptr, a->activeForceBondPartner(1));

    // Tier 10 creates force_bond_share with max = max(1, bestModA(+3) + bestModB(+2)) = 5
    bondPair(*a, *b, 10);
    const auto *poolA = a->chargePool(sw5e::kForceBondSharePoolId);
    const auto *poolB = b->chargePool(sw5e::kForceBondSharePoolId);
    ASSERT_NE(nullptr, poolA);
    ASSERT_NE(nullptr, poolB);
    EXPECT_EQ(5, poolA->max);
    EXPECT_EQ(5, poolA->current);
    EXPECT_EQ(5, poolB->current);

    // Idempotent sync preserves spent charges AND preserves full refillAmount=maxUses
    ASSERT_TRUE(a->spendCharge(sw5e::kForceBondSharePoolId, 2));
    ASSERT_TRUE(b->spendCharge(sw5e::kForceBondSharePoolId, 2));
    a->syncForceBondSharePool(b.get());
    ASSERT_NE(nullptr, a->chargePool(sw5e::kForceBondSharePoolId));
    EXPECT_EQ(3, a->chargePool(sw5e::kForceBondSharePoolId)->current);
    EXPECT_EQ(5, a->chargePool(sw5e::kForceBondSharePoolId)->refillAmount);

    // (a) Initializing a missing pool from a spent partner inherits current (0 < current < maxUses and current == 0)
    a->removeChargePool(sw5e::kForceBondSharePoolId);
    ASSERT_EQ(nullptr, a->chargePool(sw5e::kForceBondSharePoolId));
    a->syncForceBondSharePool(b.get());
    ASSERT_NE(nullptr, a->chargePool(sw5e::kForceBondSharePoolId));
    EXPECT_EQ(3, a->chargePool(sw5e::kForceBondSharePoolId)->current);
    EXPECT_EQ(5, a->chargePool(sw5e::kForceBondSharePoolId)->max);
    EXPECT_EQ(5, a->chargePool(sw5e::kForceBondSharePoolId)->refillAmount);

    ASSERT_TRUE(b->spendCharge(sw5e::kForceBondSharePoolId, 3));
    EXPECT_EQ(0, b->chargePool(sw5e::kForceBondSharePoolId)->current);
    a->removeChargePool(sw5e::kForceBondSharePoolId);
    a->syncForceBondSharePool(b.get());
    ASSERT_NE(nullptr, a->chargePool(sw5e::kForceBondSharePoolId));
    EXPECT_EQ(0, a->chargePool(sw5e::kForceBondSharePoolId)->current);
    EXPECT_EQ(5, a->chargePool(sw5e::kForceBondSharePoolId)->max);
    EXPECT_EQ(5, a->chargePool(sw5e::kForceBondSharePoolId)->refillAmount);

    // (b) Re-syncing while spent and taking Long Rest recovers full maxUses (5/5) on both mates
    b->syncForceBondSharePool(a.get());
    a->onRested(sw5e::RestKind::Long);
    b->onRested(sw5e::RestKind::Long);
    EXPECT_EQ(5, a->chargePool(sw5e::kForceBondSharePoolId)->current);
    EXPECT_EQ(5, b->chargePool(sw5e::kForceBondSharePoolId)->current);

    // Switching partner resets existing pool before computing new pair's cap; negative mods clamp to min 1
    auto d = makeUnit("BondD", glm::vec3(1.0f, 0.0f, 0.0f), Faction::Player, ClassType::Soldier, 5, 100, 6, 6);
    c->attributes().setAbilityScore(Ability::Wisdom, 6);
    c->attributes().setAbilityScore(Ability::Charisma, 6);
    bondPair(*c, *d, 10);
    ASSERT_NE(nullptr, c->chargePool(sw5e::kForceBondSharePoolId));
    EXPECT_EQ(1, c->chargePool(sw5e::kForceBondSharePoolId)->max);

    a->setForceBond(c->id(), 10);
    c->setForceBond(a->id(), 10);
    a->syncForceBondSharePool(c.get());
    c->syncForceBondSharePool(a.get());
    EXPECT_EQ(1, a->chargePool(sw5e::kForceBondSharePoolId)->max);
    EXPECT_EQ(1, a->chargePool(sw5e::kForceBondSharePoolId)->current);

    // Clear removes bond & share pool
    a->setForceBond(0, 0);
    c->setForceBond(0, 0);
    EXPECT_EQ(0u, a->forceBondPartnerId());
    EXPECT_EQ(nullptr, a->chargePool(sw5e::kForceBondSharePoolId));
}

TEST_F(Bond1TestFixture, tier5_coordinated_attack_reroll_and_negatives) {
    auto a = makeUnit("AllyA", glm::vec3(0.0f));
    auto b = makeUnit("AllyB", glm::vec3(2.0f, 0.0f, 0.0f));
    auto foe = makeUnit("Foe1", glm::vec3(4.0f, 0.0f, 0.0f), Faction::Hostile1);
    auto otherFoe = makeUnit("Foe2", glm::vec3(6.0f, 0.0f, 0.0f), Faction::Hostile1);

    // Below Tier 5 does not reroll even if both target same foe
    bondPair(*a, *b, 4);
    b->recordAttackTarget(foe->id());
    auto belowTier = a->applyRollHooks(
        sw5e::RollKind::Attack, sw5e::D20Roll {2, 2, 0, sw5e::Edge::None}, foe.get(), 0, 0, 15, false, false, true);
    EXPECT_FALSE(belowTier.hookApplied);

    // Tier 5 positive: coordinated miss rerolls once per round
    bondPair(*a, *b, 5);
    b->recordAttackTarget(foe->id());
    auto rerolled = a->applyRollHooks(
        sw5e::RollKind::Attack, sw5e::D20Roll {2, 2, 0, sw5e::Edge::None}, foe.get(), 0, 0, 15, false, false, true);
    EXPECT_TRUE(rerolled.hookApplied);

    // Negative: second miss same round does NOT reroll again
    auto secondMiss = a->applyRollHooks(
        sw5e::RollKind::Attack, sw5e::D20Roll {2, 2, 0, sw5e::Edge::None}, foe.get(), 0, 0, 15, false, false, true);
    EXPECT_FALSE(secondMiss.hookApplied);

    // Negative: after round timer resets, attacking a different target does NOT reroll
    advanceSeconds(*a, 6.5f);
    advanceSeconds(*b, 6.5f);
    b->recordAttackTarget(foe->id());
    auto diffTarget = a->applyRollHooks(
        sw5e::RollKind::Attack, sw5e::D20Roll {2, 2, 0, sw5e::Edge::None}, otherFoe.get(), 0, 0, 15, false, false, true);
    EXPECT_FALSE(diffTarget.hookApplied);

    // Negative: phase conflict blocks reroll
    _reputes->setPhase(a->id(), 1);
    _reputes->setPhase(b->id(), 2);
    auto phaseBlocked = a->applyRollHooks(
        sw5e::RollKind::Attack, sw5e::D20Roll {2, 2, 0, sw5e::Edge::None}, foe.get(), 0, 0, 15, false, false, true);
    EXPECT_FALSE(phaseBlocked.hookApplied);
    _reputes->clearAllPhases();

    // Negative: dead partner blocks reroll
    b->damage(500, foe);
    ASSERT_TRUE(b->isDead());
    auto deadPartner = a->applyRollHooks(
        sw5e::RollKind::Attack, sw5e::D20Roll {2, 2, 0, sw5e::Edge::None}, foe.get(), 0, 0, 15, false, false, true);
    EXPECT_FALSE(deadPartner.hookApplied);
}

TEST_F(Bond1TestFixture, tier7_personal_self_force_power_mirroring_and_negatives) {
    installScript("b_self_haste", "void main() { ApplyEffectToObject(1, EffectHaste(), OBJECT_SELF, 30.0); }");
    installScript("b_hostile_ac", "void main() { ApplyEffectToObject(1, EffectACIncrease(2, 0, 8199), OBJECT_SELF, 30.0); }");
    installScript("b_ranged_ac", "void main() { ApplyEffectToObject(1, EffectACIncrease(2, 0, 8199), OBJECT_SELF, 30.0); }");
    installScript("b_beacon_ac", "void main() { ApplyEffectToObject(1, EffectACIncrease(2, 0, 8199), OBJECT_SELF, 30.0); }");

    auto a = makeUnit("CasterA", glm::vec3(0.0f));
    auto b = makeUnit("MercB", glm::vec3(15.0f, 0.0f, 0.0f));
    for (int sid : {18, 43, 61, tactical_abilities::kBeaconOfHope}) {
        a->attributes().addSpell(static_cast<SpellType>(sid));
    }

    // Tier 6: personal self-only Force power does NOT mirror
    bondPair(*a, *b, 6);
    ASSERT_TRUE(castQueuedToCompletion(*a, 18, a));
    EXPECT_TRUE(a->hasEffect(EffectType::Haste));
    EXPECT_FALSE(b->hasEffect(EffectType::Haste));
    a->clearAllEffects();
    b->clearAllEffects();

    // Tier 7 positive: mirrors ONCE to partner (non-reentrant) even at >9m
    bondPair(*a, *b, 7);
    ASSERT_TRUE(castQueuedToCompletion(*a, 18, a));
    EXPECT_TRUE(a->hasEffect(EffectType::Haste));
    EXPECT_TRUE(b->hasEffect(EffectType::Haste));
    EXPECT_EQ(1u, b->effects().size());
    a->clearAllEffects();
    b->clearAllEffects();

    // Negative: item-cast spell never mirrors
    auto item = makeItem("bond_belt_item");
    ASSERT_TRUE(castQueuedToCompletion(*a, 18, a, item));
    EXPECT_FALSE(b->hasEffect(EffectType::Haste));
    a->clearAllEffects();
    b->clearAllEffects();

    // Negative: hostile spell does NOT mirror
    ASSERT_TRUE(castQueuedToCompletion(*a, 43, a));
    EXPECT_FALSE(b->hasEffect(EffectType::ACIncrease));
    a->clearAllEffects();
    b->clearAllEffects();

    // Negative: non-personal rangeLetter ('S', range 10.0) spell cast on self does NOT mirror
    ASSERT_TRUE(castQueuedToCompletion(*a, 61, a));
    EXPECT_TRUE(a->hasEffect(EffectType::ACIncrease));
    EXPECT_FALSE(b->hasEffect(EffectType::ACIncrease));
    a->clearAllEffects();
    b->clearAllEffects();

    // Negative: custom tactical ability does NOT mirror
    ASSERT_TRUE(castQueuedToCompletion(*a, tactical_abilities::kBeaconOfHope, a));
    EXPECT_FALSE(b->hasEffect(EffectType::ACIncrease));
}

TEST_F(Bond1TestFixture, tier8_cheat_death_reaction_and_long_rest_mutex) {
    auto attacker = makeUnit("EnemyAttacker", glm::vec3(10.0f, 0.0f, 0.0f), Faction::Hostile1);

    // Below Tier 8 does not save from lethal damage
    auto loA = makeUnit("LoA", glm::vec3(0.0f));
    auto loB = makeUnit("LoB", glm::vec3(2.0f, 0.0f, 0.0f));
    bondPair(*loA, *loB, 7);
    loA->damage(500, attacker);
    EXPECT_TRUE(loA->isDead());

    // Tier 8 positive: partner spends reaction to save bonded mate at 1 HP once per long rest
    auto a = makeUnit("CheatA", glm::vec3(0.0f));
    auto b = makeUnit("CheatB", glm::vec3(2.0f, 0.0f, 0.0f));
    bondPair(*a, *b, 8);
    ASSERT_TRUE(b->reactionReady());
    a->damage(500, attacker);
    EXPECT_FALSE(a->isDead());
    EXPECT_EQ(1, a->currentHitPoints());
    EXPECT_FALSE(b->reactionReady());
    EXPECT_TRUE(a->cheatDeathUsedThisLongRest());
    EXPECT_TRUE(b->cheatDeathUsedThisLongRest());

    // Negative: once spent by pair, partner's lethal hit in same long rest kills cleanly even with reaction refreshed
    advanceSeconds(*a, 6.5f);
    advanceSeconds(*b, 6.5f);
    ASSERT_TRUE(a->reactionReady());
    b->damage(500, attacker);
    EXPECT_TRUE(b->isDead());

    // Negative: spent partner reaction blocks Tier 8 rescue
    auto c = makeUnit("ReactC", glm::vec3(0.0f));
    auto d = makeUnit("ReactD", glm::vec3(2.0f, 0.0f, 0.0f));
    bondPair(*c, *d, 8);
    ASSERT_TRUE(d->tryConsumeReaction(attacker.get(), false));
    c->damage(500, attacker);
    EXPECT_TRUE(c->isDead());

    // Negative: Dark Regenerate already used in same long rest blocks Tier 8; Long Rest resets both
    auto e = makeUnit("DarkE", glm::vec3(0.0f));
    auto f = makeUnit("DarkF", glm::vec3(2.0f, 0.0f, 0.0f));
    bondPair(*e, *f, 8);
    e->activateDarkRegenerate(15.0f);
    e->damage(500, attacker);
    EXPECT_FALSE(e->isDead());
    EXPECT_TRUE(e->cheatDeathUsedThisLongRest());

    e->damage(500, attacker);
    EXPECT_TRUE(e->isDead());

    // Revive/reset via fresh pair after Long Rest cycle
    auto g = makeUnit("RestG", glm::vec3(0.0f));
    auto h = makeUnit("RestH", glm::vec3(2.0f, 0.0f, 0.0f));
    bondPair(*g, *h, 8);
    g->damage(500, attacker);
    ASSERT_FALSE(g->isDead());
    ASSERT_TRUE(g->cheatDeathUsedThisLongRest());
    advanceSeconds(*h, 6.5f);
    g->onRested(sw5e::RestKind::Long);
    h->onRested(sw5e::RestKind::Long);
    EXPECT_FALSE(g->cheatDeathUsedThisLongRest());
    EXPECT_FALSE(h->cheatDeathUsedThisLongRest());
    h->setCurrentHitPoints(100);
    g->damage(500, attacker);
    EXPECT_FALSE(g->isDead());
    EXPECT_EQ(1, g->currentHitPoints());
    EXPECT_FALSE(h->reactionReady());
}

TEST_F(Bond1TestFixture, tier10_damage_share_heal_share_and_guardrails) {
    // Wis 12 (+1) + Wis 14 (+2) => force_bond_share max = 3
    auto a = makeUnit("ShareA", glm::vec3(0.0f), Faction::Player, ClassType::JediConsular, 5, 100, 12, 10);
    auto b = makeUnit("ShareB", glm::vec3(3.0f, 0.0f, 0.0f), Faction::Player, ClassType::JediSentinel, 5, 100, 14, 10);
    auto foe = makeUnit("ShareFoe", glm::vec3(5.0f, 0.0f, 0.0f), Faction::Hostile1);
    bondPair(*a, *b, 10);
    ASSERT_EQ(3, a->chargePool(sw5e::kForceBondSharePoolId)->current);
    ASSERT_EQ(3, b->chargePool(sw5e::kForceBondSharePoolId)->current);

    // 1. Damage Share positive: A at 50/100 (50%), B at 90/100 (90%), A takes 40 (>= 25% of 100)
    a->setCurrentHitPoints(50);
    b->setCurrentHitPoints(90);
    a->damage(40, foe);
    EXPECT_EQ(30, a->currentHitPoints());
    EXPECT_EQ(70, b->currentHitPoints());
    EXPECT_FALSE(b->reactionReady());
    EXPECT_EQ(2, a->chargePool(sw5e::kForceBondSharePoolId)->current);
    EXPECT_EQ(2, b->chargePool(sw5e::kForceBondSharePoolId)->current);
    EXPECT_FALSE(a->isForceBondSharingActive());
    EXPECT_FALSE(b->isForceBondSharingActive());

    advanceSeconds(*a, 6.5f);
    advanceSeconds(*b, 6.5f);

    // 2. Damage Share negative: < 25% max HP (20 < 25) does not share
    a->setCurrentHitPoints(50);
    b->setCurrentHitPoints(90);
    a->damage(20, foe);
    EXPECT_EQ(30, a->currentHitPoints());
    EXPECT_EQ(90, b->currentHitPoints());
    EXPECT_TRUE(b->reactionReady());
    EXPECT_EQ(2, a->chargePool(sw5e::kForceBondSharePoolId)->current);

    // 3. Damage Share negative: partner at lower HP share does not absorb
    a->setCurrentHitPoints(80);
    b->setCurrentHitPoints(50);
    a->damage(40, foe);
    EXPECT_EQ(40, a->currentHitPoints());
    EXPECT_EQ(50, b->currentHitPoints());
    EXPECT_EQ(2, a->chargePool(sw5e::kForceBondSharePoolId)->current);

    // 4. Damage Share negative: partner reaction already spent
    a->setCurrentHitPoints(80);
    b->setCurrentHitPoints(90);
    ASSERT_TRUE(b->tryConsumeReaction(foe.get(), false));
    a->damage(30, foe);
    EXPECT_EQ(50, a->currentHitPoints());
    EXPECT_EQ(90, b->currentHitPoints());
    EXPECT_EQ(2, a->chargePool(sw5e::kForceBondSharePoolId)->current);

    advanceSeconds(*a, 6.5f);
    advanceSeconds(*b, 6.5f);

    // 5. Heal Share positive: A at 80/100 (80%), B at 40/100 (40%), A healed 20 -> +10 each
    a->setCurrentHitPoints(80);
    b->setCurrentHitPoints(40);
    a->heal(20);
    EXPECT_EQ(90, a->currentHitPoints());
    EXPECT_EQ(50, b->currentHitPoints());
    EXPECT_FALSE(a->reactionReady());
    EXPECT_EQ(1, a->chargePool(sw5e::kForceBondSharePoolId)->current);
    EXPECT_EQ(1, b->chargePool(sw5e::kForceBondSharePoolId)->current);
    EXPECT_FALSE(a->isForceBondSharingActive());
    EXPECT_FALSE(b->isForceBondSharingActive());

    advanceSeconds(*a, 6.5f);
    advanceSeconds(*b, 6.5f);

    // 6. Heal Share negative: B heal-blocked
    a->setCurrentHitPoints(80);
    b->setCurrentHitPoints(40);
    b->applyHealBlock(10.0f);
    a->heal(10);
    EXPECT_EQ(90, a->currentHitPoints());
    EXPECT_EQ(40, b->currentHitPoints());
    EXPECT_EQ(1, a->chargePool(sw5e::kForceBondSharePoolId)->current);
    advanceSeconds(*b, 12.0f);

    // 7. Heal Share negative: B has higher HP share than A
    a->setCurrentHitPoints(50);
    b->setCurrentHitPoints(80);
    a->heal(10);
    EXPECT_EQ(60, a->currentHitPoints());
    EXPECT_EQ(80, b->currentHitPoints());
    EXPECT_EQ(1, a->chargePool(sw5e::kForceBondSharePoolId)->current);

    // 8. Exhaust final charge, then verify 0 charges blocks share, and Long Rest refills back to 3
    a->setCurrentHitPoints(50);
    b->setCurrentHitPoints(90);
    a->damage(40, foe);
    EXPECT_EQ(30, a->currentHitPoints());
    EXPECT_EQ(70, b->currentHitPoints());
    EXPECT_EQ(0, a->chargePool(sw5e::kForceBondSharePoolId)->current);
    EXPECT_EQ(0, b->chargePool(sw5e::kForceBondSharePoolId)->current);

    advanceSeconds(*a, 6.5f);
    advanceSeconds(*b, 6.5f);
    a->setCurrentHitPoints(50);
    b->setCurrentHitPoints(90);
    a->damage(40, foe);
    EXPECT_EQ(10, a->currentHitPoints());
    EXPECT_EQ(90, b->currentHitPoints());

    a->onRested(sw5e::RestKind::Long);
    b->onRested(sw5e::RestKind::Long);
    EXPECT_EQ(3, a->chargePool(sw5e::kForceBondSharePoolId)->current);
    EXPECT_EQ(3, b->chargePool(sw5e::kForceBondSharePoolId)->current);
}
