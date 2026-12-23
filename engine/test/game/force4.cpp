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
#include "reone/game/d20/empower.h"
#include "reone/game/d20/feats.h"
#include "reone/game/d20/forcepoints.h"
#include "reone/game/d20/forms.h"
#include "reone/game/d20/spell.h"
#include "reone/game/d20/spells.h"
#include "reone/game/d20/sw5erules.h"
#include "reone/game/d20/tacticalabilities.h"
#include "reone/game/effect/forcebody.h"
#include "reone/game/effect/poison.h"
#include "reone/game/effect/stunned.h"
#include "reone/game/game.h"
#include "reone/game/gui/actionbar.h"
#include "reone/game/object/area.h"
#include "reone/game/object/creature.h"
#include "reone/game/object/module.h"
#include "reone/game/party.h"
#include "reone/game/reputes.h"
#include "reone/game/script/routines.h"
#include "reone/graphics/options.h"
#include "reone/gui/control/button.h"
#include "reone/gui/control/label.h"
#include "reone/resource/2da.h"
#include "reone/resource/k2merge.h"
#include "reone/resource/provider/scripts.h"
#include "reone/resource/provider/textures.h"
#include "reone/resource/strings.h"
#include "reone/scene/collision.h"
#include "reone/system/randomutil.h"

#include <algorithm>
#include <map>
#include <memory>
#include <string>
#include <vector>

using namespace reone;
using namespace reone::game;
using namespace reone::resource;
using namespace reone::testsupport;
using namespace testing;

namespace {

struct Force4Env {
    std::vector<std::shared_ptr<TwoDA>> keepAlive;
    std::unique_ptr<Classes> classes;
    std::unique_ptr<Textures> textures;
    std::unique_ptr<Strings> emptyStrings;
    std::unique_ptr<Feats> feats;
    std::map<int, std::shared_ptr<Spell>> spellMap;
};

std::shared_ptr<Spell> makeTestSpell(
    int id,
    const std::string &label,
    const std::string &name,
    int forcePoints,
    uint32_t pips,
    bool hostile,
    char rangeLetter,
    float range,
    const std::string &impactScript = "",
    int userType = 1,
    uint32_t category = 0x1102,
    float conjTime = 0.0f,
    float castTime = 0.0f,
    char goodEvil = '-') {

    auto sp = std::make_shared<Spell>();
    sp->type = static_cast<SpellType>(id);
    sp->label = label;
    sp->name = name;
    sp->forcePoints = forcePoints;
    sp->pips = pips;
    sp->hostile = hostile;
    sp->rangeLetter = rangeLetter;
    sp->range = range;
    sp->impactScript = impactScript;
    sp->userType = userType;
    sp->category = category;
    sp->conjTime = conjTime;
    sp->castTime = castTime;
    sp->goodEvil = goodEvil;
    return sp;
}

class Force4TestFixture : public Test {
protected:
    void SetUp() override {
        _engine.init();
        installTables();
        _game = std::make_unique<Game>(GameID::KotOR, std::filesystem::path {}, _engine.options(), _engine.services(), _console);
        _game->initLocalServices();
        _routines = std::make_unique<Routines>(GameID::KotOR, _game.get(), &_engine.services());
        _routines->init();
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
            bool isForce = (i >= static_cast<int>(ClassType::JediGuardian) && i <= static_cast<int>(ClassType::JediSentinel)) ||
                           (i >= static_cast<int>(ClassType::JediWeaponMaster) && i <= static_cast<int>(ClassType::SithAssassin));
            std::string fc = (i == static_cast<int>(ClassType::Scoundrel)) ? "scd" : "sol";
            clsRows.push_back({"1", "2", "10", "2", "10", "10", "10", "10", "16", "14",
                               fc, "save", "atk", fc, fc, "", isForce ? "8" : "0", isForce ? "1" : "0", "SOL"});
        }
        auto classes2da = makeTable(
            {"name", "description", "hitdie", "skillpointbase", "str", "dex", "con", "int", "wis", "cha",
             "skillstable", "savingthrowtable", "attackbonustable", "featstable", "featgain", "spellgaintable",
             "forcedie", "spellcaster", "armorclasscolumn"},
            clsRows);

        std::vector<std::vector<std::string>> atkRows, stRows, acRows, fgRows;
        for (int lv = 1; lv <= 25; ++lv) {
            atkRows.push_back({std::to_string(lv)});
            stRows.push_back({std::to_string(lv), "1", "1", "1"});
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
            "sol_list", "scd_list", "sct_list", "sol_granted", "scd_granted", "sct_granted",
            "prereqfeat1", "prereqfeat2", "mincharlevel", "toolscategories", "pips", "usetype", "spellid"};
        std::vector<TwoDA::Row> featRows;
        for (int i = 0; i < 130; ++i) {
            featRows.push_back(TwoDA::newRow(
                std::to_string(i),
                {"FEAT_" + std::to_string(i), "0", "0", "", "", "1", "1", "1", "1", "-1", "-1", "-1", "****", "****", "1", "1", "1", "-1", "****"}));
        }
        appendOwnFeatRows(featCols, featRows);
        auto feat2da = std::make_shared<TwoDA>(featCols, std::move(featRows));
        _env.keepAlive.push_back(feat2da);

        auto poison2da = makeTable(
            {"label", "dc_save", "duration", "period", "dam_hp", "dam_fp", "dam_str", "dam_dex", "dam_con", "dam_int", "dam_wis", "dam_chr", "abil_dur"},
            {
                {"POISON_NONE", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0"},
                {"POISON_ABILITY_SCORE_AVERAGE", "20", "36", "3", "0", "0", "0", "0", "2", "0", "0", "0", "60"},
            });

        ON_CALL(_engine.resourceModule().twoDas(), get(_)).WillByDefault(Invoke([=](const std::string &res) -> std::shared_ptr<TwoDA> {
            if (res == "classes") return classes2da;
            if (res == "atk") return atk;
            if (res == "save") return save;
            if (res == "acbonus") return acbonus;
            if (res == "featgain") return featgain;
            if (res == "skills") return skills;
            if (res == "feat") return feat2da;
            if (res == "poison") return poison2da;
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

        registerSpells();
    }

    void registerSpells() {
        auto add = [&](std::shared_ptr<Spell> sp) {
            const int id = static_cast<int>(sp->type);
            _env.spellMap[id] = sp;
            ON_CALL(_engine.gameModule().spells(), get(sp->type)).WillByDefault(Return(sp));
        };

        // FORCE-4 toggle spells (333..340)
        for (int i = 0; i < empower::kOptionCount; ++i) {
            const auto opt = static_cast<empower::Option>(i);
            const int sid = empower::spellForOption(opt);
            add(makeTestSpell(sid, "SW_EMPOWER_" + std::to_string(i), empower::optionName(opt),
                              0, 0, false, 'P', 0.0f, "", empower::kEmpowerUserType, 0));
        }
        // Vanilla K1 powers named in spec + Negative checks
        add(makeTestSpell(7, "FORCE_POWER_AFFLICTION", "Affliction", 15, 2, true, 'M', 15.0f, "f_afflict"));
        add(makeTestSpell(8, "FORCE_POWER_BURST_SPEED", "Burst of Speed", 10, 1, false, 'P', 0.0f, "f_speed"));
        add(makeTestSpell(9, "FORCE_POWER_CHOKE", "Force Choke", 20, 2, true, 'M', 15.0f, "f_choke"));
        add(makeTestSpell(15, "FORCE_POWER_DRAIN_LIFE", "Drain Life", 15, 2, true, 'T', 2.25f, "f_drain"));
        add(makeTestSpell(16, "FORCE_POWER_FEAR", "Fear", 10, 1, true, 'M', 15.0f, "f_fear"));
        add(makeTestSpell(18, "FORCE_POWER_AURA", "Force Aura", 10, 1, false, 'P', 0.0f, "f_aura", 1, 0x1101, 0.0f, 0.0f, 'G'));
        add(makeTestSpell(25, "FORCE_POWER_STORM", "Force Storm", 30, 3, true, 'L', 28.0f, "f_horror", 1, 0x2102));
        add(makeTestSpell(30, "FORCE_POWER_HORROR", "Horror", 15, 2, true, 'M', 15.0f, "f_horror", 1, 0x2102));
        add(makeTestSpell(43, "FORCE_POWER_SHOCK", "Shock", 15, 1, true, 'M', 15.0f, "f_shock"));
        add(makeTestSpell(45, "FORCE_POWER_SLOW", "Slow", 10, 1, true, 'M', 15.0f, "f_slow"));
        add(makeTestSpell(46, "FORCE_POWER_STUN", "Stun", 15, 2, true, 'M', 15.0f, "f_stun", 1, 0x1102, 1.0f, 1.0f));
        // Synthetic attack-roll power for Seeking & RuntimeDynamic spell (<30s test)
        auto atkSpell = makeTestSpell(60, "SW_TEST_BOLT", "Force Bolt", 15, 2, true, 'M', 15.0f, "f_stun");
        atkSpell->makesAttackRoll = true;
        add(std::move(atkSpell));
        add(makeTestSpell(61, "SW_TEST_DYN", "Dynamic Pulse", 15, 2, true, 'M', 15.0f, "f_dyn_short", 1, 0x1102, 1.0f, 1.0f));

        // FORCE-1/2 custom / concentration spells
        add(makeTestSpell(tactical_abilities::kForcePull, "SW_FORCE_PULL", "Force Pull", 15, 1, true, 'M', 18.0f, "", 1, 0x1102));
        add(makeTestSpell(tactical_abilities::kForceStep, "SW_FORCE_STEP", "Force Step", 15, 1, false, 'M', 15.0f, "", 1, 0x1101));
        add(makeTestSpell(tactical_abilities::kVoidDrain, "SW_VOID_DRAIN", "Void Drain", 55, 4, true, 'M', 15.0f, "", 1, 0x1102));
        add(makeTestSpell(tactical_abilities::kRescue, "SW_RESCUE", "Rescue", 15, 2, false, 'S', 10.0f, "", 1, 0x1101));
        add(makeTestSpell(tactical_abilities::kShareLife, "SW_SHARE_LIFE", "Share Life", 20, 3, false, 'S', 10.0f, "", 1, 0x1401));
        add(makeTestSpell(tactical_abilities::kSenseShatterpoint, "SW_SENSE_SHATTERPOINT", "Sense Shatterpoint", 15, 2, true, 'S', 10.0f, "", 1, 0x1012));
        add(makeTestSpell(tactical_abilities::kRevealShatterpoint, "SW_REVEAL_SHATTERPOINT", "Reveal Shatterpoint", 30, 5, true, 'L', 28.0f, "", 1, 0x1012));
        add(makeTestSpell(tactical_abilities::kBeaconOfHope, "SW_BEACON_OF_HOPE", "Beacon of Hope", 20, 3, false, 'P', 0.0f, "", 1, 0x2301));
    }

    void installScript(const std::string &resRef, const std::string &source) {
        auto program = compileNssRoundTrip(resRef, source, *_routines);
        EXPECT_CALL(_engine.resourceModule().scripts(), get(resRef))
            .Times(AnyNumber())
            .WillRepeatedly(Return(program));
    }

    std::shared_ptr<Creature> makeConsular(
        const std::string &tag,
        int level,
        const glm::vec3 &pos = glm::vec3(0.0f),
        Faction faction = Faction::Player,
        int fp = 200) {
        auto c = _game->newCreature();
        c->setTag(tag);
        c->setName(tag);
        c->setPosition(pos);
        c->setFaction(faction);
        c->setMaxHitPoints(200);
        c->setCurrentHitPoints(200);
        auto cls = _env.classes->get(ClassType::JediConsular);
        c->attributes().addClassLevels(cls.get(), level);
        c->attributes().addFeat(FeatType::ForceSensitive);
        c->attributes().setAbilityScore(Ability::Wisdom, 10);
        c->attributes().setAbilityScore(Ability::Charisma, 10);
        c->addBaseForcePoints(fp);
        c->setCurrentForcePoints(fp);
        _area->add(c);
        return c;
    }

    std::shared_ptr<Creature> makeEnemy(const std::string &tag, const glm::vec3 &pos, int wis = 10, int con = 10) {
        auto c = _game->newCreature();
        c->setTag(tag);
        c->setName(tag);
        c->setPosition(pos);
        c->setFaction(Faction::Hostile1);
        c->setMaxHitPoints(200);
        c->setCurrentHitPoints(200);
        auto sol = _env.classes->get(ClassType::Soldier);
        c->attributes().addClassLevels(sol.get(), 1);
        c->attributes().setAbilityScore(Ability::Wisdom, wis);
        c->attributes().setAbilityScore(Ability::Constitution, con);
        _area->add(c);
        return c;
    }

    bool castQueuedToCompletion(Creature &caster, int spellId, const std::shared_ptr<Object> &target, bool instant = false) {
        auto sp = _env.spellMap.at(spellId);
        auto act = _game->newAction<CastSpellAtObjectAction>(sp, target, std::nullopt);
        if (instant) {
            act->setInstant(true);
        }
        caster.addAction(act);
        for (int tick = 0; tick < 80 && !act->isCompleted(); ++tick) {
            _game->combat().update(0.1f);
            caster.update(0.1f);
        }
        return act->isCompleted();
    }

    TestEngine _engine;
    StubConsole _console;
    NiceMock<scene::MockSceneGraph> _sceneGraph;
    Force4Env _env;
    std::unique_ptr<Game> _game;
    std::unique_ptr<Routines> _routines;
    std::shared_ptr<Area> _area;
};

} // namespace

TEST_F(Force4TestFixture, progression_counts_consular_and_prestige_levels_at_2_9_17) {
    EXPECT_EQ(0, sw5e::forceEmpowerOptionsKnownLimit(0));
    EXPECT_EQ(0, sw5e::forceEmpowerOptionsKnownLimit(1));
    EXPECT_EQ(2, sw5e::forceEmpowerOptionsKnownLimit(2));
    EXPECT_EQ(2, sw5e::forceEmpowerOptionsKnownLimit(8));
    EXPECT_EQ(3, sw5e::forceEmpowerOptionsKnownLimit(9));
    EXPECT_EQ(3, sw5e::forceEmpowerOptionsKnownLimit(16));
    EXPECT_EQ(4, sw5e::forceEmpowerOptionsKnownLimit(17));
    EXPECT_EQ(4, sw5e::forceEmpowerOptionsKnownLimit(50));

    auto consular = _env.classes->get(ClassType::JediConsular);
    auto master = _env.classes->get(ClassType::JediMaster);
    auto sithLord = _env.classes->get(ClassType::SithLord);
    auto guardian = _env.classes->get(ClassType::JediGuardian);
    ASSERT_TRUE(consular && master && sithLord && guardian);

    CreatureAttributes attrs;
    attrs.addClassLevels(consular.get(), 2);
    EXPECT_EQ(2, empower::consularLineLevel(attrs));
    EXPECT_EQ(2, sw5e::forceEmpowerOptionsKnownLimit(empower::consularLineLevel(attrs)));

    attrs.addClassLevels(master.get(), 7);
    EXPECT_EQ(9, empower::consularLineLevel(attrs));
    EXPECT_EQ(3, sw5e::forceEmpowerOptionsKnownLimit(empower::consularLineLevel(attrs)));

    CreatureAttributes dsAttrs;
    dsAttrs.addClassLevels(consular.get(), 10);
    dsAttrs.addClassLevels(sithLord.get(), 7);
    EXPECT_EQ(17, empower::consularLineLevel(dsAttrs));
    EXPECT_EQ(4, sw5e::forceEmpowerOptionsKnownLimit(empower::consularLineLevel(dsAttrs)));

    CreatureAttributes nonConsular;
    nonConsular.addClassLevels(guardian.get(), 20);
    EXPECT_EQ(0, empower::consularLineLevel(nonConsular));
}

TEST_F(Force4TestFixture, surcharge_ordering_never_inflated_or_reduced_and_twinned_scales_with_pips) {
    auto heightenedSpell = makeTestSpell(9, "CHOKE", "Choke", 20, 2, true, 'M', 15.0f, "", 1, 0x1102, 0.0f, 0.0f, 'G');
    auto adjust = TwoDA::Builder()
                      .columns({"goodcost", "evilcost"})
                      .row({"1.75", "0.5"}) // evil=0
                      .row({"1", "1"})
                      .row({"1", "1"})
                      .row({"1", "1"})
                      .row({"1", "1"})
                      .row({"1", "1"}) // neutral=50
                      .build();

    ForcePowerPayer payer;
    payer.playerCharacter = true;
    payer.goodEvil = 0;               // evil char casting good power ('G' -> 1.75x surcharge)
    payer.charismaModifier = 10;      // trims alignment surcharge only, NEVER empowerSurcharge
    payer.waiveOppositeSurcharge = false;
    payer.formMultiplier = 1.2f;      // Force Potency (+20%) applies ONLY to power cost, BEFORE surcharge
    payer.empowerSurcharge = sw5e::kEmpowerHeightenedFp; // +15

    // Base 20 -> potency floor(20 * 1.2)=24, plus align/cha clamp -> computeForcePowerCost checks:
    ForcePowerPayer neutralPotency;
    neutralPotency.playerCharacter = true;
    neutralPotency.goodEvil = 50;
    neutralPotency.waiveOppositeSurcharge = true;
    neutralPotency.charismaModifier = 10;
    neutralPotency.formMultiplier = 1.2f;
    neutralPotency.empowerSurcharge = 15;
    // 20 * 1.2 = 24, then flat + 15 = 39 (NOT (20+15)*1.2 = 42!)
    EXPECT_EQ(39, computeForcePowerCost(*heightenedSpell, neutralPotency, adjust.get()));

    // Evil casting 'G' with Charisma 10: alignCost = max(20, 20*1.75 - 10) = 25; *1.2 = 30; +15 = 45
    EXPECT_EQ(45, computeForcePowerCost(*heightenedSpell, payer, adjust.get()));
    // waiveOppositeSurcharge reduces alignment portion to 20*1.2 = 24, never touching +15 surcharge -> 39
    payer.waiveOppositeSurcharge = true;
    EXPECT_EQ(39, computeForcePowerCost(*heightenedSpell, payer, adjust.get()));

    // 0-FP power + surcharge still pays surcharge (SW5e at-will / Twinned = 5 FP)
    auto zeroFp = makeTestSpell(329, "ZERO", "Zero", 0, 0, true, 'S', 10.0f);
    EXPECT_EQ(5, sw5e::twinnedPowerSurchargeFp(0, 0));
    EXPECT_EQ(5, sw5e::twinnedPowerSurchargeFp(15, 1));
    EXPECT_EQ(10, sw5e::twinnedPowerSurchargeFp(15, 2));
    EXPECT_EQ(15, sw5e::twinnedPowerSurchargeFp(30, 3));
    ForcePowerPayer zeroPayer;
    zeroPayer.empowerSurcharge = empower::computeSurchargeForMask(*zeroFp, empower::bit(empower::Option::Twinned));
    EXPECT_EQ(5, computeForcePowerCost(*zeroFp, zeroPayer, adjust.get()));
}

TEST_F(Force4TestFixture, toggle_mask_non_combinable_and_combinable_stacking) {
    uint8_t mask = 0;
    mask = empower::toggleMask(mask, empower::Option::Distant);
    EXPECT_EQ(empower::bit(empower::Option::Distant), mask);
    // Arming a second non-combinable option replaces Distant
    mask = empower::toggleMask(mask, empower::Option::Heightened);
    EXPECT_EQ(empower::bit(empower::Option::Heightened), mask);
    // Combinable options (Refocused, Seeking) stack alongside Heightened
    mask = empower::toggleMask(mask, empower::Option::Refocused);
    mask = empower::toggleMask(mask, empower::Option::Seeking);
    EXPECT_TRUE((mask & empower::bit(empower::Option::Heightened)) != 0);
    EXPECT_TRUE((mask & empower::bit(empower::Option::Refocused)) != 0);
    EXPECT_TRUE((mask & empower::bit(empower::Option::Seeking)) != 0);
    // Switching non-combinable preserves Refocused + Seeking
    mask = empower::toggleMask(mask, empower::Option::Extended);
    EXPECT_TRUE((mask & empower::bit(empower::Option::Extended)) != 0);
    EXPECT_FALSE((mask & empower::bit(empower::Option::Heightened)) != 0);
    EXPECT_TRUE((mask & empower::bit(empower::Option::Refocused)) != 0);
    EXPECT_TRUE((mask & empower::bit(empower::Option::Seeking)) != 0);
    // Toggling Extended again disarms it while preserving combinables
    mask = empower::toggleMask(mask, empower::Option::Extended);
    EXPECT_EQ(empower::bit(empower::Option::Refocused) | empower::bit(empower::Option::Seeking), mask);
}

TEST_F(Force4TestFixture, level_up_gates_empower_feats_to_consular_line_2_9_17) {
    auto consular = _env.classes->get(ClassType::JediConsular);
    auto master = _env.classes->get(ClassType::JediMaster);
    auto sithLord = _env.classes->get(ClassType::SithLord);
    auto guardian = _env.classes->get(ClassType::JediGuardian);
    auto sentinel = _env.classes->get(ClassType::JediSentinel);
    auto soldier = _env.classes->get(ClassType::Soldier);

    auto findAvail = [&](const CreatureAttributes &attrs, const CreatureClass &cls, FeatType f) {
        auto entries = _env.feats->getLevelUpDisplayEntries(attrs, cls);
        for (const auto &e : entries) {
            if (e.type == f) {
                return std::optional<FeatAvailability>(e.availability);
            }
        }
        return std::optional<FeatAvailability>();
    };

    const FeatType distant = empower::featForOption(empower::Option::Distant);
    const FeatType extended = empower::featForOption(empower::Option::Extended);
    const FeatType heightened = empower::featForOption(empower::Option::Heightened);
    const FeatType quickened = empower::featForOption(empower::Option::Quickened);

    // Consular going from 0 -> 1: min level 2 locks it
    CreatureAttributes con0;
    EXPECT_FALSE(_env.feats->isLevelUpCandidate(distant, con0, *consular));
    EXPECT_EQ(FeatAvailability::LockedMinLevel, findAvail(con0, *consular, distant));

    // Consular level 1 -> gaining level 2: unlocks 2 picks
    CreatureAttributes con1;
    con1.addClassLevels(consular.get(), 1);
    EXPECT_TRUE(_env.feats->isLevelUpCandidate(distant, con1, *consular));
    EXPECT_EQ(FeatAvailability::Selectable, findAvail(con1, *consular, distant));

    // After taking 2 options, 3rd stays locked until combined Consular-line level 9
    con1.addClassLevels(consular.get(), 1); // Lv2
    con1.addFeat(distant);
    con1.addFeat(extended);
    EXPECT_FALSE(_env.feats->isLevelUpCandidate(heightened, con1, *consular));
    EXPECT_EQ(FeatAvailability::LockedMissingPrerequisite, findAvail(con1, *consular, heightened));

    // Adding 6 JediMaster levels + gaining 9th combined level -> unlocks 3rd pick!
    con1.addClassLevels(master.get(), 6); // total Consular-line = 8, gaining 9
    EXPECT_TRUE(_env.feats->isLevelUpCandidate(heightened, con1, *master));
    EXPECT_EQ(FeatAvailability::Selectable, findAvail(con1, *master, heightened));

    con1.addClassLevels(master.get(), 1);
    con1.addFeat(heightened);
    con1.addClassLevels(sithLord.get(), 7); // total 16, gaining 17
    EXPECT_TRUE(_env.feats->isLevelUpCandidate(quickened, con1, *sithLord));

    // Guardian, Sentinel, Soldier never see empower feats as candidates
    for (auto *otherCls : {guardian.get(), sentinel.get(), soldier.get()}) {
        CreatureAttributes otherAttrs;
        otherAttrs.addClassLevels(otherCls, 10);
        EXPECT_FALSE(_env.feats->isLevelUpCandidate(distant, otherAttrs, *otherCls));
        EXPECT_FALSE(findAvail(otherAttrs, *otherCls, distant).has_value());
    }
}

TEST_F(Force4TestFixture, action_bar_toggles_incapacitated_and_insufficient_fp_refusal) {
    auto caster = makeConsular("pc_con", 5);
    _game->party().addMember(kNpcPlayer, caster);
    _game->party().setPlayer(caster);
    caster->attributes().addFeat(empower::featForOption(empower::Option::Heightened));
    caster->attributes().addSpell(static_cast<SpellType>(empower::spellForOption(empower::Option::Heightened)));
    caster->attributes().addFeat(empower::featForOption(empower::Option::Distant));
    caster->attributes().addSpell(static_cast<SpellType>(empower::spellForOption(empower::Option::Distant)));

    auto gui = std::make_shared<NiceMock<gui::MockGUI>>();
    auto makeBtn = [&]() {
        auto b = std::make_shared<gui::Button>(
            *gui, _engine.services().scene.graphs, _engine.services().graphics, _engine.services().resource);
        b->setBorder(gui::Control::Border {});
        b->setHilight(gui::Control::Border {});
        return b;
    };
    auto desc = std::make_shared<gui::Label>(
        *gui, _engine.services().scene.graphs, _engine.services().graphics, _engine.services().resource);
    auto btn = makeBtn();
    auto actionBtn = makeBtn();
    auto up = makeBtn();
    auto down = makeBtn();

    ActionBar bar(*_game, _engine.services());
    bar.addDescription(desc, nullptr);
    bar.addSlot(btn, actionBtn, up, down);
    btn->setSelected(true);

    // slot 0 lists Distant first (333), Heightened second (335)
    bar.update();
    EXPECT_EQ("Distant Power", desc->text().text);
    bar.activateSlot(0);
    bar.update();
    EXPECT_TRUE(caster->isEmpowerArmed(empower::Option::Distant));
    EXPECT_EQ("Distant Power *", desc->text().text);

    // Cycle down to Heightened Power, activate -> disarms Distant and arms Heightened
    down->handleClick(0, 0);
    bar.update();
    EXPECT_EQ("Heightened Power", desc->text().text);
    bar.activateSlot(0);
    bar.update();
    EXPECT_FALSE(caster->isEmpowerArmed(empower::Option::Distant));
    EXPECT_TRUE(caster->isEmpowerArmed(empower::Option::Heightened));
    EXPECT_EQ("Heightened Power *", desc->text().text);

    // Debilitated caster cannot toggle
    caster->applyEffect(std::make_shared<StunnedEffect>(), DurationType::Temporary, 2.0f);
    ASSERT_TRUE(caster->isDebilitated());
    bar.activateSlot(0);
    EXPECT_TRUE(caster->isEmpowerArmed(empower::Option::Heightened));
    EXPECT_FALSE(caster->toggleEmpowerOption(empower::Option::Distant));
    caster->update(2.1f);
    ASSERT_FALSE(caster->isDebilitated());

    // Non-qualifying cast (Personal 'P' Force Aura with Distant armed) leaves toggle armed & costs 0 surcharge
    caster->toggleEmpowerOption(empower::Option::Heightened); // disarm Heightened
    caster->toggleEmpowerOption(empower::Option::Distant);    // arm Distant
    installScript("f_aura", "void main() { ApplyEffectToObject(1, EffectHaste(), OBJECT_SELF, 20.0); }");
    const int fpBefore = caster->currentForce();
    ASSERT_TRUE(castQueuedToCompletion(*caster, 18, caster));
    EXPECT_EQ(fpBefore - 10, caster->currentForce());
    EXPECT_TRUE(caster->isEmpowerArmed(empower::Option::Distant));

    // Insufficient FP (base 15 + 15 Heightened = 30 > 20 FP) -> refused, 0 spent, toggle stays armed
    caster->toggleEmpowerOption(empower::Option::Heightened);
    caster->setCurrentForcePoints(20);
    auto foe = makeEnemy("foe_fp", glm::vec3(3.0f, 0.0f, 0.0f));
    installScript("f_stun", "void main() { ApplyEffectToObject(1, EffectStunned(), GetSpellTargetObject(), 9.0); }");
    ASSERT_TRUE(castQueuedToCompletion(*caster, 46, foe));
    EXPECT_EQ(20, caster->currentForce());
    EXPECT_FALSE(foe->hasEffect(EffectType::Stunned));
    EXPECT_TRUE(caster->isEmpowerArmed(empower::Option::Heightened));
}

TEST_F(Force4TestFixture, nwscript_proves_heightened_and_extended_across_stun_choke_drain_fear_affliction_and_aoe) {
    installScript("f_stun",
                  "void main() {"
                  "  object t = GetSpellTargetObject();"
                  "  if (!FortitudeSave(t, 15, 0, OBJECT_SELF)) {"
                  "    ApplyEffectToObject(1, EffectStunned(), t, 9.0);"
                  "  }"
                  "}");
    installScript("f_choke",
                  "void main() {"
                  "  object t = GetSpellTargetObject();"
                  "  if (!FortitudeSave(t, 15, 0, OBJECT_SELF)) {"
                  "    ApplyEffectToObject(1, EffectChoke(), t, 6.0);"
                  "  }"
                  "}");
    installScript("f_drain",
                  "void main() {"
                  "  object t = GetSpellTargetObject();"
                  "  if (!FortitudeSave(t, 15, 0, OBJECT_SELF)) {"
                  "    ApplyEffectToObject(0, EffectDamage(12, 8, 0), t, 0.0);"
                  "  }"
                  "}");
    installScript("f_fear",
                  "void main() {"
                  "  object t = GetSpellTargetObject();"
                  "  if (!WillSave(t, 15, 1, OBJECT_SELF)) {"
                  "    ApplyEffectToObject(1, EffectFrightened(), t, 6.0);"
                  "  }"
                  "}");
    installScript("f_afflict",
                  "void main() {"
                  "  object t = GetSpellTargetObject();"
                  "  effect p = EffectPoison(1);"
                  "  effect s = EffectMovementSpeedDecrease(50);"
                  "  ApplyEffectToObject(2, EffectLinkEffects(p, s), t, 0.0);"
                  "}");
    installScript("f_slow",
                  "void main() {"
                  "  object t = GetSpellTargetObject();"
                  "  ApplyEffectToObject(1, EffectVisualEffect(1, 0), t, 1.0);"
                  "  ApplyEffectToObject(1, EffectMovementSpeedDecrease(50), t, 30.0);"
                  "}");
    installScript("f_speed",
                  "void main() {"
                  "  ApplyEffectToObject(1, EffectHaste(), OBJECT_SELF, 36.0);"
                  "}");
    installScript("f_aura",
                  "void main() {"
                  "  ApplyEffectToObject(1, EffectHaste(), OBJECT_SELF, 20.0);"
                  "}");
    installScript("f_horror",
                  "void main() {"
                  "  object c = GetFirstObjectInShape(4, 15.0, GetLocation(GetSpellTargetObject()), FALSE, 1, GetPosition(GetSpellTargetObject()));"
                  "  while (GetIsObjectValid(c)) {"
                  "    if (GetIsEnemy(c, OBJECT_SELF)) {"
                  "      if (!WillSave(c, 15, 1, OBJECT_SELF)) {"
                  "        ApplyEffectToObject(1, EffectFrightened(), c, 12.0);"
                  "      }"
                  "    }"
                  "    c = GetNextObjectInShape(4, 15.0, GetLocation(GetSpellTargetObject()), FALSE, 1, GetPosition(GetSpellTargetObject()));"
                  "  }"
                  "}");

    auto caster = makeConsular("con_hs", 10);
    caster->attributes().addFeat(empower::featForOption(empower::Option::Heightened));
    caster->attributes().addFeat(empower::featForOption(empower::Option::Extended));

    // Find a deterministic RNG seed whose first roll >= 15 (passes DC 15+1 save if single roll)
    // and second roll < 10 (fails when Disadvantage keeps min(r1, r2)!).
    uint32_t splitSeed = 1;
    for (uint32_t s = 1; s < 5000; ++s) {
        setRandomSeed(s);
        int r1 = randomInt(1, 20);
        int r2 = randomInt(1, 20);
        if (r1 >= 15 && r2 <= 8) {
            splitSeed = s;
            break;
        }
    }

    // Prove Heightened draws 2 dice (Disadvantage) and flips a save on Stun (46), Choke (9), Drain Life (15), Fear (16), and Affliction (7)
    struct SaveCase {
        int spellId;
        glm::vec3 enemyPos;
        bool usePoisonSave {false};
    };
    std::vector<SaveCase> saveCases {
        {46, glm::vec3(2.0f, 0.0f, 0.0f), false},
        {9, glm::vec3(2.0f, 0.0f, 0.0f), false},
        {15, glm::vec3(1.5f, 0.0f, 0.0f), false},
        {16, glm::vec3(2.0f, 0.0f, 0.0f), false},
        {7, glm::vec3(2.0f, 0.0f, 0.0f), true},
    };
    for (const auto &sc : saveCases) {
        caster->setCurrentForcePoints(200);
        auto enemy = makeEnemy("foe_" + std::to_string(sc.spellId), sc.enemyPos);
        if (sc.usePoisonSave) {
            // poison.2da dc_save=20: Soldier Lv1 (+1) + CON 16 (+3) + Fort adj +5 = +9
            // -> single roll >=15 passes (24 >= 20), Disadvantage keeps <=8 and fails (<=17 < 20).
            enemy->attributes().setAbilityScore(Ability::Constitution, 16);
            enemy->attributes().modifyBaseSavingThrow(0 /* Fort */, 5);
        }

        // Unarmed: single d20 draw -> enemy passes save -> zero effect
        setRandomSeed(splitSeed);
        const uint64_t d0 = gameplayRandom().draws();
        ASSERT_TRUE(castQueuedToCompletion(*caster, sc.spellId, enemy));
        EXPECT_EQ(1u, gameplayRandom().draws() - d0) << "spell " << sc.spellId;
        if (sc.spellId == 15) {
            EXPECT_EQ(200, enemy->currentHitPoints());
        } else if (sc.spellId == 7) {
            // Affliction links EffectPoison + unconditional EffectMovementSpeedDecrease:
            // saving against Affliction resists only the Poison child.
            EXPECT_FALSE(enemy->hasEffect(EffectType::Poison)) << "spell 7 Poison should be resisted";
        } else {
            EXPECT_TRUE(enemy->effects().empty()) << "spell " << sc.spellId << " should be resisted";
        }

        // Heightened armed: 2 d20 draws -> keeps lower -> enemy FAILS -> effect lands and toggle disarms!
        caster->toggleEmpowerOption(empower::Option::Heightened, true);
        setRandomSeed(splitSeed);
        const uint64_t d1 = gameplayRandom().draws();
        ASSERT_TRUE(castQueuedToCompletion(*caster, sc.spellId, enemy));
        EXPECT_EQ(2u, gameplayRandom().draws() - d1) << "spell " << sc.spellId;
        EXPECT_FALSE(caster->isEmpowerArmed(empower::Option::Heightened));
        if (sc.spellId == 15) {
            EXPECT_LT(enemy->currentHitPoints(), 200);
        } else if (sc.spellId == 7) {
            EXPECT_TRUE(enemy->hasEffect(EffectType::Poison)) << "Heightened spell 7 Poison should land";
        } else {
            EXPECT_FALSE(enemy->effects().empty()) << "Heightened spell " << sc.spellId << " should land";
        }
        enemy->clearAllEffects();
        _area->destroyObject(*enemy);
        _area->update(0.0f);
    }

    // Heightened on AoE (Horror 30) gives Disadvantage to ONLY the FIRST target's save (+2 draws for 1st, +1 for 2nd -> total +3).
    auto foeA = makeEnemy("aoe_a", glm::vec3(3.0f, 0.0f, 0.0f));
    auto foeB = makeEnemy("aoe_b", glm::vec3(3.5f, 0.0f, 0.0f));
    caster->setCurrentForcePoints(200);
    caster->toggleEmpowerOption(empower::Option::Heightened, true);
    setRandomSeed(splitSeed);
    const uint64_t dAoe = gameplayRandom().draws();
    ASSERT_TRUE(castQueuedToCompletion(*caster, 30, foeA));
    EXPECT_EQ(3u, gameplayRandom().draws() - dAoe);
    _area->destroyObject(*foeA);
    _area->destroyObject(*foeB);
    _area->update(0.0f);

    // Extended: doubles Affliction (7) poison duration (36 -> 72, abil_dur 60 -> 120) and outlasts 40s tick
    caster->setCurrentForcePoints(200);
    auto fAffNormal = makeEnemy("aff_n", glm::vec3(2.0f, 0.0f, 0.0f));
    auto fAffExt = makeEnemy("aff_e", glm::vec3(2.5f, 0.0f, 0.0f));
    fAffNormal->setForcedNextD20(1);
    ASSERT_TRUE(castQueuedToCompletion(*caster, 7, fAffNormal));
    ASSERT_TRUE(fAffNormal->hasEffect(EffectType::Poison));

    caster->setCurrentForcePoints(200);
    caster->toggleEmpowerOption(empower::Option::Extended, true);
    fAffExt->setForcedNextD20(1);
    ASSERT_TRUE(castQueuedToCompletion(*caster, 7, fAffExt));
    EXPECT_FALSE(caster->isEmpowerArmed(empower::Option::Extended));
    EXPECT_EQ(200 - (15 + sw5e::kEmpowerExtendedFp), caster->currentForce());
    ASSERT_TRUE(fAffExt->hasEffect(EffectType::Poison));

    const PoisonEffect *extPoison = nullptr;
    for (const auto *inst : fAffExt->flatEffects()) {
        if (inst->type() == EffectType::Poison) {
            extPoison = dynamic_cast<const PoisonEffect *>(inst->effect.get());
        }
    }
    ASSERT_NE(nullptr, extPoison);
    ASSERT_TRUE(extPoison->profile().has_value());
    EXPECT_FLOAT_EQ(72.0f, extPoison->profile()->duration);
    EXPECT_FLOAT_EQ(120.0f, extPoison->profile()->abilityDuration);

    for (int s = 0; s < 40; ++s) {
        fAffNormal->update(1.0f);
        fAffExt->update(1.0f);
    }
    EXPECT_FALSE(fAffNormal->hasEffect(EffectType::Poison));
    EXPECT_TRUE(fAffExt->hasEffect(EffectType::Poison));

    // Extended doubles Slow (45) 30s -> 60s while leaving its 1s VFX at 1.0s
    auto fSlow = makeEnemy("f_slow_t", glm::vec3(2.0f, 0.0f, 0.0f));
    caster->toggleEmpowerOption(empower::Option::Extended, true);
    ASSERT_TRUE(castQueuedToCompletion(*caster, 45, fSlow));
    EXPECT_FALSE(caster->isEmpowerArmed(empower::Option::Extended));
    float slowDur = 0.0f;
    float vfxDur = 0.0f;
    for (const auto &inst : fSlow->effects()) {
        if (inst.type() == EffectType::MovementSpeedDecrease) slowDur = inst.duration;
        if (inst.type() == EffectType::Visual) vfxDur = inst.duration;
    }
    EXPECT_FLOAT_EQ(60.0f, slowDur);
    EXPECT_FLOAT_EQ(1.0f, vfxDur);

    // Extended doubles Speed Burst (8) 36s -> 72s
    caster->clearAllEffects();
    caster->toggleEmpowerOption(empower::Option::Extended, true);
    ASSERT_TRUE(castQueuedToCompletion(*caster, 8, caster));
    EXPECT_FALSE(caster->isEmpowerArmed(empower::Option::Extended));
    ASSERT_FALSE(caster->effects().empty());
    EXPECT_FLOAT_EQ(72.0f, caster->effects().back().duration);

    // Extended skips < 30s powers: Force Aura (20s even under Force Mastery 2x -> still 40s mastery only, NO Extended surcharge!)
    caster->clearAllEffects();
    caster->attributes().addSpell(static_cast<SpellType>(forms::kMastery));
    caster->setActiveForm(forms::kMastery);
    caster->toggleEmpowerOption(empower::Option::Extended, true);
    caster->setCurrentForcePoints(100);
    ASSERT_TRUE(castQueuedToCompletion(*caster, 18, caster));
    // Under Force Mastery (+20% cost -> floor(10 * 1.2) = 12 FP) WITHOUT Extended surcharge (+5)
    EXPECT_EQ(88, caster->currentForce());
    EXPECT_TRUE(caster->isEmpowerArmed(empower::Option::Extended));
    EXPECT_FLOAT_EQ(40.0f, caster->effects().back().duration);
    caster->setActiveForm(forms::kNoForm);

    // Extended stays armed & costs 0 on Stun (46), Choke (9), Drain Life (15), Fear (16)
    auto fShort = makeEnemy("f_short", glm::vec3(2.0f, 0.0f, 0.0f));
    for (int shortId : {46, 9, 15, 16}) {
        caster->setCurrentForcePoints(100);
        const int baseCost = _env.spellMap.at(shortId)->forcePoints;
        ASSERT_TRUE(castQueuedToCompletion(*caster, shortId, fShort));
        EXPECT_EQ(100 - baseCost, caster->currentForce()) << "spell " << shortId;
        EXPECT_TRUE(caster->isEmpowerArmed(empower::Option::Extended)) << "spell " << shortId;
        fShort->clearAllEffects();
    }
}

TEST_F(Force4TestFixture, nwscript_proves_distant_quickened_twinned_on_vanilla_casts) {
    installScript("f_choke", "void main() { ApplyEffectToObject(1, EffectChoke(), GetSpellTargetObject(), 6.0); }");
    installScript("f_stun", "void main() { ApplyEffectToObject(1, EffectStunned(), GetSpellTargetObject(), 9.0); }");
    installScript("f_speed", "void main() { ApplyEffectToObject(1, EffectHaste(), OBJECT_SELF, 36.0); }");
    installScript("f_horror", "void main() { ApplyEffectToObject(1, EffectFrightened(), GetSpellTargetObject(), 12.0); }");

    auto caster = makeConsular("con_dqt", 10);
    for (auto opt : {empower::Option::Distant, empower::Option::Quickened, empower::Option::Twinned}) {
        caster->attributes().addFeat(empower::featForOption(opt));
    }

    // 1. Distant Touch ('T' -> 9m), Medium ('M' 15m -> 30m), Personal ('P' refused)
    EXPECT_TRUE(empower::qualifiesForDistant(*_env.spellMap.at(15), 2.25f));
    EXPECT_FLOAT_EQ(9.0f, empower::distantRange(*_env.spellMap.at(15), 2.25f));
    EXPECT_FLOAT_EQ(30.0f, empower::distantRange(*_env.spellMap.at(9), 15.0f));
    EXPECT_FALSE(empower::qualifiesForDistant(*_env.spellMap.at(8), 0.0f));

    auto farEnemy = makeEnemy("far_foe", glm::vec3(22.0f, 0.0f, 0.0f));
    // Without Distant, 22m > 15m cannot reach Effect synchronously without walking
    {
        auto act = _game->newAction<CastSpellAtObjectAction>(_env.spellMap.at(9), farEnemy, std::nullopt);
        act->execute(act, *caster, 0.0f);
        EXPECT_FALSE(farEnemy->hasEffect(EffectType::Choke));
        EXPECT_FALSE(act->isCompleted());
    }
    // With Distant armed, 22m <= 30m hits from (0,0,0), pays 20 + 5 = 25 FP, disarms Distant
    caster->toggleEmpowerOption(empower::Option::Distant, true);
    caster->setCurrentForcePoints(100);
    ASSERT_TRUE(castQueuedToCompletion(*caster, 9, farEnemy));
    EXPECT_TRUE(farEnemy->hasEffect(EffectType::Choke));
    EXPECT_EQ(75, caster->currentForce());
    EXPECT_FALSE(caster->isEmpowerArmed(empower::Option::Distant));

    // Distant on Personal ('P') power stays armed and pays 0 extra
    caster->toggleEmpowerOption(empower::Option::Distant, true);
    caster->setCurrentForcePoints(100);
    ASSERT_TRUE(castQueuedToCompletion(*caster, 8, caster));
    EXPECT_EQ(90, caster->currentForce());
    EXPECT_TRUE(caster->isEmpowerArmed(empower::Option::Distant));

    // 2. Quickened: bypasses combat round & SpellSchedule (conjTime=1.0, castTime=1.0), resolves on 1st execute()
    auto closeEnemy = makeEnemy("close_foe", glm::vec3(3.0f, 0.0f, 0.0f));
    caster->toggleEmpowerOption(empower::Option::Quickened, true);
    caster->setCurrentForcePoints(100);
    {
        auto stunAct = _game->newAction<CastSpellAtObjectAction>(_env.spellMap.at(46), closeEnemy, std::nullopt);
        stunAct->execute(stunAct, *caster, 0.0f);
        EXPECT_TRUE(stunAct->isCompleted());
        EXPECT_TRUE(closeEnemy->hasEffect(EffectType::Stunned));
        EXPECT_EQ(100 - (15 + sw5e::kEmpowerQuickenedFp), caster->currentForce());
        EXPECT_FALSE(caster->isEmpowerArmed(empower::Option::Quickened));
    }
    closeEnemy->clearAllEffects();

    // Quickened refused on already-instant cast and on FORCE-2 custom power -> stays armed, costs 0
    caster->toggleEmpowerOption(empower::Option::Quickened, true);
    caster->setCurrentForcePoints(100);
    ASSERT_TRUE(castQueuedToCompletion(*caster, 46, closeEnemy, /*instant=*/true));
    EXPECT_EQ(85, caster->currentForce());
    EXPECT_TRUE(caster->isEmpowerArmed(empower::Option::Quickened));
    closeEnemy->clearAllEffects();

    // 3. Twinned: hits both primary and second enemy in range (+5 * pips=2 = +10 FP); skips if AoE/Self/No-2nd
    auto secondEnemy = makeEnemy("twin_foe", glm::vec3(4.0f, 2.0f, 0.0f));
    caster->toggleEmpowerOption(empower::Option::Twinned, true);
    caster->setCurrentForcePoints(100);
    ASSERT_TRUE(castQueuedToCompletion(*caster, 46, closeEnemy));
    EXPECT_TRUE(closeEnemy->hasEffect(EffectType::Stunned));
    EXPECT_TRUE(secondEnemy->hasEffect(EffectType::Stunned));
    EXPECT_EQ(100 - (15 + 10), caster->currentForce());
    EXPECT_FALSE(caster->isEmpowerArmed(empower::Option::Twinned));

    // Twinned on Force Storm (AoE) & Speed Burst (self): leaves armed, costs 0
    caster->toggleEmpowerOption(empower::Option::Twinned, true);
    caster->setCurrentForcePoints(100);
    ASSERT_TRUE(castQueuedToCompletion(*caster, 25, closeEnemy));
    EXPECT_EQ(70, caster->currentForce());
    EXPECT_TRUE(caster->isEmpowerArmed(empower::Option::Twinned));
    ASSERT_TRUE(castQueuedToCompletion(*caster, 8, caster));
    EXPECT_EQ(60, caster->currentForce());
    EXPECT_TRUE(caster->isEmpowerArmed(empower::Option::Twinned));

    // Twinned with no 2nd valid target in range: leaves armed, costs 0, hits only primary
    _area->destroyObject(*secondEnemy);
    _area->destroyObject(*farEnemy);
    closeEnemy->clearAllEffects();
    caster->setCurrentForcePoints(100);
    ASSERT_TRUE(castQueuedToCompletion(*caster, 46, closeEnemy));
    EXPECT_TRUE(closeEnemy->hasEffect(EffectType::Stunned));
    EXPECT_EQ(85, caster->currentForce());
    EXPECT_TRUE(caster->isEmpowerArmed(empower::Option::Twinned));
}

TEST_F(Force4TestFixture, concentrations_lingering_refocused_seeking_and_twinned_reveal_independence) {
    auto caster = makeConsular("con_conc", 12, glm::vec3(0.0f));
    caster->attributes().setAbilityScore(Ability::Wisdom, 22);
    caster->recalculateForcePoints();
    caster->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kBeaconOfHope));
    caster->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kRevealShatterpoint));
    caster->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kSenseShatterpoint));
    for (auto opt : {empower::Option::Extended, empower::Option::Lingering,
                     empower::Option::Refocused, empower::Option::Seeking,
                     empower::Option::Twinned}) {
        caster->attributes().addFeat(empower::featForOption(opt));
    }

    // 1. Extended + Refocused on Beacon of Hope: 30s -> 60s, Refocused auto-passes failed concentration save once!
    caster->toggleEmpowerOption(empower::Option::Extended, true);
    caster->toggleEmpowerOption(empower::Option::Refocused, true);
    caster->setCurrentForcePoints(200);
    ASSERT_TRUE(castQueuedToCompletion(*caster, tactical_abilities::kBeaconOfHope, caster));
    EXPECT_TRUE(caster->isConcentrating());
    EXPECT_EQ(200 - (20 + sw5e::kEmpowerExtendedFp + sw5e::kEmpowerRefocusedFp), caster->currentForce());
    EXPECT_FALSE(caster->isEmpowerArmed(empower::Option::Extended));
    EXPECT_FALSE(caster->isEmpowerArmed(empower::Option::Refocused));
    EXPECT_FLOAT_EQ(60.0f, caster->effects().back().duration);

    // Passing save naturally does NOT consume Refocused
    caster->setForcedNextD20(20);
    EXPECT_TRUE(caster->checkConcentrationOnDamage(10));
    EXPECT_TRUE(caster->reactionReady());
    EXPECT_TRUE(caster->isConcentrating());

    // Failing concentration save spends reaction & auto-passes via pre-armed Refocused charge
    caster->setForcedNextD20(1);
    EXPECT_TRUE(caster->checkConcentrationOnDamage(100));
    EXPECT_FALSE(caster->reactionReady());
    EXPECT_TRUE(caster->isConcentrating());

    // Refresh reaction & test reactive armed Refocused (costs 10 FP + reaction)
    caster->update(3.1f);
    ASSERT_TRUE(caster->reactionReady());
    caster->toggleEmpowerOption(empower::Option::Refocused, true);
    caster->setCurrentForcePoints(50);
    caster->setForcedNextD20(1);
    EXPECT_TRUE(caster->checkConcentrationOnDamage(100));
    EXPECT_EQ(40, caster->currentForce());
    EXPECT_FALSE(caster->isEmpowerArmed(empower::Option::Refocused));
    EXPECT_TRUE(caster->isConcentrating());

    // 2. Lingering clamps Beacon of Hope effect duration to 6 s on damage break, and respec (nullptr) strips immediately
    caster->toggleEmpowerOption(empower::Option::Lingering, true);
    caster->setCurrentForcePoints(200);
    ASSERT_TRUE(castQueuedToCompletion(*caster, tactical_abilities::kBeaconOfHope, caster));
    EXPECT_TRUE(caster->isConcentrating());
    caster->setForcedNextD20(1); // reaction already spent -> fails concentration save -> Lingering 6s!
    EXPECT_FALSE(caster->checkConcentrationOnDamage(100));
    EXPECT_FALSE(caster->isConcentrating());
    EXPECT_TRUE(caster->hasBeaconOfHope());
    EXPECT_LE(caster->effects().back().remainingDuration.value_or(99.0f), sw5e::kLingeringGraceSeconds + 1e-3f);

    // Passing nullptr ("respec") strips immediately even if Lingering was armed
    caster->toggleEmpowerOption(empower::Option::Lingering, true);
    ASSERT_TRUE(castQueuedToCompletion(*caster, tactical_abilities::kBeaconOfHope, caster));
    caster->endConcentration(nullptr);
    EXPECT_FALSE(caster->hasBeaconOfHope());

    // Lingering on non-concentration power stays armed and costs 0
    installScript("f_speed", "void main() { ApplyEffectToObject(1, EffectHaste(), OBJECT_SELF, 36.0); }");
    caster->toggleEmpowerOption(empower::Option::Lingering, true);
    caster->setCurrentForcePoints(100);
    ASSERT_TRUE(castQueuedToCompletion(*caster, 8, caster));
    EXPECT_EQ(90, caster->currentForce());
    EXPECT_TRUE(caster->isEmpowerArmed(empower::Option::Lingering));
    caster->toggleEmpowerOption(empower::Option::Lingering, true); // disarm cleanly

    // 3. Twinned Reveal Shatterpoint: independent per-target save states!
    // Enemy1 passes Will save (RevealSaved: 1 Attack Adv, NO RevealFull debuff on Enemy1);
    // Enemy2 fails Will save (RevealFull: unlimited Attack Adv + Enemy2 Disadv vs caster).
    auto enemy1 = makeEnemy("rev_pass", glm::vec3(5.0f, 0.0f, 0.0f), 14);
    auto enemy2 = makeEnemy("rev_fail", glm::vec3(6.0f, 0.0f, 0.0f));
    enemy1->setForcedNextD20(20);
    enemy2->setForcedNextD20(1);
    caster->toggleEmpowerOption(empower::Option::Twinned, true);
    ASSERT_TRUE(castQueuedToCompletion(*caster, tactical_abilities::kRevealShatterpoint, enemy1));
    EXPECT_TRUE(caster->isConcentrating());
    EXPECT_TRUE(caster->hasShatterpointAdvantageOn(enemy1.get()));
    EXPECT_TRUE(caster->hasShatterpointAdvantageOn(enemy2.get()));
    EXPECT_FALSE(caster->hasRevealShatterpointDebuffOn(*enemy1));
    EXPECT_TRUE(caster->hasRevealShatterpointDebuffOn(*enemy2));

    // Consuming Enemy1's 1 Advantage leaves Enemy2's RevealFull & concentration intact!
    EXPECT_TRUE(caster->consumeShatterpointAttackOn(enemy1.get()));
    EXPECT_FALSE(caster->hasShatterpointAdvantageOn(enemy1.get()));
    EXPECT_TRUE(caster->hasShatterpointAdvantageOn(enemy2.get()));
    EXPECT_TRUE(caster->hasRevealShatterpointDebuffOn(*enemy2));
    EXPECT_TRUE(caster->isConcentrating());
    caster->endConcentration(nullptr);

    // 4. Seeking: vanilla K1 save powers have makesAttackRoll=false -> stays armed & costs 0
    installScript("f_stun", "void main() { ApplyEffectToObject(1, EffectStunned(), GetSpellTargetObject(), 9.0); }");
    EXPECT_FALSE(_env.spellMap.at(46)->makesAttackRoll);
    caster->toggleEmpowerOption(empower::Option::Seeking, true);
    caster->setCurrentForcePoints(100);
    ASSERT_TRUE(castQueuedToCompletion(*caster, 46, enemy1));
    EXPECT_EQ(85, caster->currentForce());
    EXPECT_TRUE(caster->isEmpowerArmed(empower::Option::Seeking));

    // Seeking rerolls a missed attack roll once on a spell with makesAttackRoll=true
    const auto &bolt = *_env.spellMap.at(60);
    EXPECT_TRUE(empower::qualifiesForSeeking(bolt));
    const uint32_t castSerial = caster->beginEmpowerCast(60, empower::bit(empower::Option::Seeking), enemy2->id());
    uint32_t rerollSeed = 1;
    for (uint32_t s = 1; s < 5000; ++s) {
        setRandomSeed(s);
        int missDie = randomInt(1, 20);
        int hitDie = randomInt(1, 20);
        if (missDie == 2 && hitDie == 19) {
            rerollSeed = s;
            break;
        }
    }
    setRandomSeed(rerollSeed);
    EXPECT_TRUE(caster->resolveSpellAttackRoll(*enemy2, 5, castSerial, 60));
    // Single-pass reroll consumed -> second call on same serial does NOT reroll again
    setRandomSeed(rerollSeed);
    EXPECT_FALSE(caster->resolveSpellAttackRoll(*enemy2, 5, castSerial, 60));
}

TEST_F(Force4TestFixture, challenger_r1_reflex_distant_refund_lingering_and_twinned_prechecks) {
    ON_CALL(_sceneGraph, testElevation(_, _))
        .WillByDefault(Invoke([](const glm::vec3 &pos, scene::Collision &collision) {
            collision.intersection = glm::vec3(pos.x, pos.y, 0.0f);
            collision.user = nullptr;
            return true;
        }));

    auto caster = makeConsular("con_r1", 12, glm::vec3(0.0f));
    caster->attributes().setAbilityScore(Ability::Wisdom, 22);
    caster->recalculateForcePoints();
    for (int i = 0; i < empower::kOptionCount; ++i) {
        caster->attributes().addFeat(empower::featForOption(static_cast<empower::Option>(i)));
    }
    caster->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kRescue));
    caster->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kRevealShatterpoint));
    caster->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kBeaconOfHope));

    // 1. GetReflexAdjustedDamage propagates SpellCastSerial & SpellId for Heightened Disadvantage.
    installScript("f_shock",
                  "void main() {"
                  "  object t = GetSpellTargetObject();"
                  "  int d = GetReflexAdjustedDamage(20, t, 15, 0, OBJECT_SELF);"
                  "  ApplyEffectToObject(0, EffectDamage(d, 8, 0), t, 0.0);"
                  "}");
    uint32_t refSplitSeed = 1;
    for (uint32_t s = 1; s < 5000; ++s) {
        setRandomSeed(s);
        int r1 = randomInt(1, 20);
        int r2 = randomInt(1, 20);
        if (r1 >= 15 && r2 <= 8) {
            refSplitSeed = s;
            break;
        }
    }
    auto refFoe = makeEnemy("ref_foe", glm::vec3(2.0f, 0.0f, 0.0f));
    caster->setCurrentForcePoints(200);
    setRandomSeed(refSplitSeed);
    const uint64_t r0 = gameplayRandom().draws();
    ASSERT_TRUE(castQueuedToCompletion(*caster, 43, refFoe));
    EXPECT_EQ(1u, gameplayRandom().draws() - r0);
    EXPECT_EQ(190, refFoe->currentHitPoints()); // Reflex save passed -> halved (10 dmg)

    refFoe->setCurrentHitPoints(200);
    caster->toggleEmpowerOption(empower::Option::Heightened, true);
    setRandomSeed(refSplitSeed);
    const uint64_t r1 = gameplayRandom().draws();
    ASSERT_TRUE(castQueuedToCompletion(*caster, 43, refFoe));
    EXPECT_EQ(2u, gameplayRandom().draws() - r1);
    EXPECT_FALSE(caster->isEmpowerArmed(empower::Option::Heightened));
    EXPECT_EQ(180, refFoe->currentHitPoints()); // Heightened forced lower roll -> full 20 dmg!

    // 2. Distant skips kVoidDrain (311) & vanilla alreadyInstant casts, while scaling kForceStep (307) dash cap to 14m.
    installScript("f_stun", "void main() { ApplyEffectToObject(1, EffectStunned(), GetSpellTargetObject(), 9.0); }");
    caster->toggleEmpowerOption(empower::Option::Distant, true);
    caster->setCurrentForcePoints(45);
    ASSERT_TRUE(castQueuedToCompletion(*caster, 46, refFoe, /*instant=*/true));
    EXPECT_EQ(30, caster->currentForce());
    EXPECT_TRUE(caster->isEmpowerArmed(empower::Option::Distant));
    refFoe->clearAllEffects();

    auto conVoid = makeConsular("con_void", 45, glm::vec3(0.0f));
    conVoid->attributes().addFeat(empower::featForOption(empower::Option::Distant));
    conVoid->toggleEmpowerOption(empower::Option::Distant, true);
    conVoid->setCurrentForcePoints(100);
    ASSERT_TRUE(castQueuedToCompletion(*conVoid, tactical_abilities::kVoidDrain, refFoe));
    EXPECT_EQ(45, conVoid->currentForce()); // 55 base only, NO +5 Distant surcharge!
    EXPECT_TRUE(conVoid->isEmpowerArmed(empower::Option::Distant));
    _area->destroyObject(*conVoid);
    _area->update(0.0f);

    auto stepFoe = makeEnemy("step_foe", glm::vec3(11.5f, 0.0f, 0.0f));
    caster->setCurrentForcePoints(100);
    ASSERT_TRUE(castQueuedToCompletion(*caster, tactical_abilities::kForceStep, stepFoe));
    EXPECT_FALSE(caster->isEmpowerArmed(empower::Option::Distant));
    EXPECT_EQ(80, caster->currentForce()); // 15 + 5 Distant
    EXPECT_GT(caster->position().x, 9.0f);  // exceeded 7m base cap!
    caster->setPosition(glm::vec3(0.0f));

    // 3. RuntimeDynamic unused Extended refund: preserves newly armed non-combinable option AND respects Force Body share.
    installScript("f_dyn_short",
                  "void main() { ApplyEffectToObject(1, EffectMovementSpeedDecrease(50), GetSpellTargetObject(), 10.0); }");
    caster->applyEffect(std::make_shared<ForceBodyEffect>(0), DurationType::Temporary, 30.0f); // 50% FP + 50% HP share
    caster->setCurrentForcePoints(100);
    caster->setCurrentHitPoints(100);
    caster->toggleEmpowerOption(empower::Option::Extended, true);
    auto dynAct = _game->newAction<CastSpellAtObjectAction>(_env.spellMap.at(61), refFoe, std::nullopt);
    caster->addAction(dynAct);
    // Advance past payment/Conjure so Extended disarms, then arm Heightened mid-cast before Effect fires!
    for (int tick = 0; tick < 80 && !dynAct->isCompleted(); ++tick) {
        _game->combat().update(0.1f);
        caster->update(0.1f);
        if (!caster->isEmpowerArmed(empower::Option::Extended) &&
            !caster->isEmpowerArmed(empower::Option::Heightened) &&
            !dynAct->isCompleted()) {
            EXPECT_EQ(90, caster->currentForce()); // floor((15+5)*50%) = 10 FP paid
            EXPECT_EQ(90, caster->currentHitPoints());
            caster->toggleEmpowerOption(empower::Option::Heightened, true);
        }
    }
    ASSERT_TRUE(dynAct->isCompleted());
    EXPECT_EQ(empower::bit(empower::Option::Heightened), caster->armedEmpowerMask());
    // Delta between ForceBody(15+5=20 -> 10) and ForceBody(15 -> 7) is 3 FP + 3 HP (NOT flat 5 FP / 0 HP!)
    EXPECT_EQ(93, caster->currentForce());
    EXPECT_EQ(93, caster->currentHitPoints());
    caster->clearAllEffects();
    caster->toggleEmpowerOption(empower::Option::Heightened, true); // disarm cleanly

    // 4. Lingering does NOT preserve old concentration when replaced by another concentration spell ("replaced").
    caster->setCurrentForcePoints(200);
    refFoe->setForcedNextD20(1);
    caster->toggleEmpowerOption(empower::Option::Lingering, true);
    ASSERT_TRUE(castQueuedToCompletion(*caster, tactical_abilities::kRevealShatterpoint, refFoe));
    ASSERT_TRUE(caster->hasRevealShatterpointDebuffOn(*refFoe));
    ASSERT_TRUE(castQueuedToCompletion(*caster, tactical_abilities::kBeaconOfHope, caster));
    EXPECT_FALSE(caster->hasRevealShatterpointDebuffOn(*refFoe));
    EXPECT_FALSE(caster->hasShatterpointAdvantageOn(refFoe.get()));
    EXPECT_TRUE(caster->hasBeaconOfHope());
    caster->endConcentration(nullptr);

    // 5a. Twinned kRescue skips paying Twinned when 2nd ally lacks reaction.
    auto ally1 = makeConsular("ally1", 5, glm::vec3(5.0f, 0.0f, 0.0f));
    auto ally2 = makeConsular("ally2", 5, glm::vec3(6.0f, 0.0f, 0.0f));
    EXPECT_TRUE(ally2->tryConsumeReaction(caster.get(), false));
    ASSERT_FALSE(ally2->reactionReady());
    caster->toggleEmpowerOption(empower::Option::Twinned, true);
    caster->setCurrentForcePoints(100);
    ASSERT_TRUE(castQueuedToCompletion(*caster, tactical_abilities::kRescue, ally1));
    EXPECT_EQ(85, caster->currentForce()); // 15 FP base only, NO +10 Twinned charge!
    EXPECT_TRUE(caster->isEmpowerArmed(empower::Option::Twinned));
    _area->destroyObject(*ally1);
    _area->destroyObject(*ally2);
    _area->destroyObject(*stepFoe);
    _area->update(0.0f);

    // 5b. Out-of-range lone enemy with exact base FP (15 < 25 Twinned) is NOT pre-refused on tick 1.
    _area->destroyObject(*refFoe);
    _area->update(0.0f);
    auto aloneFar = makeEnemy("alone_far", glm::vec3(18.0f, 0.0f, 0.0f));
    caster->setPosition(glm::vec3(0.0f));
    caster->setCurrentForcePoints(15);
    ASSERT_TRUE(caster->isEmpowerArmed(empower::Option::Twinned));
    auto farAct = _game->newAction<CastSpellAtObjectAction>(_env.spellMap.at(46), aloneFar, std::nullopt);
    farAct->execute(farAct, *caster, 0.0f);
    EXPECT_FALSE(farAct->isCompleted());
    EXPECT_EQ(15, caster->currentForce());
    // Now enter range with still no 2nd target: Twinned drops cleanly from finalMask, base 15 FP succeeds.
    aloneFar->setPosition(glm::vec3(12.0f, 0.0f, 0.0f));
    caster->addAction(farAct);
    for (int tick = 0; tick < 80 && !farAct->isCompleted(); ++tick) {
        _game->combat().update(0.1f);
        caster->update(0.1f);
    }
    ASSERT_TRUE(farAct->isCompleted());
    EXPECT_TRUE(aloneFar->hasEffect(EffectType::Stunned));
    EXPECT_EQ(0, caster->currentForce());
    EXPECT_TRUE(caster->isEmpowerArmed(empower::Option::Twinned));
}

TEST_F(Force4TestFixture, challenger_r2_custom_twinned_afford_slot0_and_effect_guard) {
    ON_CALL(_sceneGraph, testElevation(_, _))
        .WillByDefault(Invoke([](const glm::vec3 &pos, scene::Collision &collision) {
            collision.intersection = glm::vec3(pos.x, pos.y, 0.0f);
            collision.user = nullptr;
            return true;
        }));

    auto makeReadyConsular = [&](const std::string &tag, int fp, int hp = 200) {
        auto c = makeConsular(tag, 12, glm::vec3(0.0f));
        c->setMaxHitPoints(hp);
        c->setCurrentHitPoints(hp);
        c->attributes().setAbilityScore(Ability::Wisdom, 22);
        c->recalculateForcePoints();
        c->setCurrentForcePoints(fp);
        for (int i = 0; i < empower::kOptionCount; ++i) {
            c->attributes().addFeat(empower::featForOption(static_cast<empower::Option>(i)));
        }
        c->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kRescue));
        c->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kShareLife));
        return c;
    };
    auto cleanupCreatures = [&](std::initializer_list<std::shared_ptr<Creature>> list) {
        for (const auto &cr : list) {
            if (cr) {
                _area->destroyObject(*cr);
            }
        }
        _area->update(0.0f);
    };

    // 1a. Exact base FP (15 FP) + invalid twin strips Twinned & rescues primary ally cleanly.
    {
        auto c = makeReadyConsular("c1a", 15);
        auto ally1 = makeConsular("a1a_1", 5, glm::vec3(5.0f, 0.0f, 0.0f));
        auto ally2 = makeConsular("a1a_2", 5, glm::vec3(6.0f, 0.0f, 0.0f));
        ASSERT_TRUE(ally2->tryConsumeReaction(c.get(), false));
        c->toggleEmpowerOption(empower::Option::Twinned, true);
        ASSERT_TRUE(castQueuedToCompletion(*c, tactical_abilities::kRescue, ally1));
        EXPECT_EQ(0, c->currentForce());
        EXPECT_LT(ally1->position().x, 2.0f);
        EXPECT_FLOAT_EQ(6.0f, ally2->position().x);
        EXPECT_TRUE(c->isEmpowerArmed(empower::Option::Twinned));
        cleanupCreatures({c, ally1, ally2});
    }

    // 1b. Exact base FP (15 FP) + valid twin refuses cast cleanly (no reactions spent, no cooldown, no move).
    {
        auto c = makeReadyConsular("c1b", 15);
        auto ally1 = makeConsular("a1b_1", 5, glm::vec3(5.0f, 0.0f, 0.0f));
        auto ally2 = makeConsular("a1b_2", 5, glm::vec3(6.0f, 0.0f, 0.0f));
        c->toggleEmpowerOption(empower::Option::Twinned, true);
        ASSERT_TRUE(castQueuedToCompletion(*c, tactical_abilities::kRescue, ally1));
        EXPECT_EQ(15, c->currentForce());
        EXPECT_TRUE(ally1->reactionReady());
        EXPECT_TRUE(ally2->reactionReady());
        EXPECT_FLOAT_EQ(5.0f, ally1->position().x);
        EXPECT_FLOAT_EQ(6.0f, ally2->position().x);
        EXPECT_FLOAT_EQ(0.0f, c->abilityCooldownRemaining(tactical_abilities::kRescue));
        EXPECT_TRUE(c->isEmpowerArmed(empower::Option::Twinned));
        cleanupCreatures({c, ally1, ally2});
    }

    // 1c. Ineligible closer ally (reaction spent) is skipped so eligible farther ally is picked for Twinned Rescue.
    {
        auto c = makeReadyConsular("c1c", 100);
        auto ally1 = makeConsular("a1c_1", 5, glm::vec3(5.0f, 0.0f, 0.0f));
        auto ally2 = makeConsular("a1c_bad", 5, glm::vec3(3.0f, 0.0f, 0.0f));
        auto ally3 = makeConsular("a1c_3", 5, glm::vec3(6.0f, 0.0f, 0.0f));
        ASSERT_TRUE(ally2->tryConsumeReaction(c.get(), false));
        c->toggleEmpowerOption(empower::Option::Twinned, true);
        ASSERT_TRUE(castQueuedToCompletion(*c, tactical_abilities::kRescue, ally1));
        EXPECT_EQ(75, c->currentForce());
        EXPECT_LT(ally1->position().x, 2.0f);
        EXPECT_FLOAT_EQ(3.0f, ally2->position().x);
        EXPECT_LT(ally3->position().x, 2.0f);
        EXPECT_FALSE(c->isEmpowerArmed(empower::Option::Twinned));
        cleanupCreatures({c, ally1, ally2, ally3});
    }

    // 2a. Action Bar Slot 0 / cooppower self-target (_target == caster) Twins kRescue across two distinct allies.
    {
        auto c = makeReadyConsular("c2a", 100);
        auto ally1 = makeConsular("a2a_1", 5, glm::vec3(4.0f, 0.0f, 0.0f));
        auto ally2 = makeConsular("a2a_2", 5, glm::vec3(5.0f, 0.0f, 0.0f));
        ally1->setMaxHitPoints(100);
        ally1->setCurrentHitPoints(20);
        ally2->setMaxHitPoints(100);
        ally2->setCurrentHitPoints(80);
        c->toggleEmpowerOption(empower::Option::Twinned, true);
        ASSERT_TRUE(castQueuedToCompletion(*c, tactical_abilities::kRescue, c));
        EXPECT_EQ(75, c->currentForce());
        EXPECT_LT(glm::distance(c->position(), ally1->position()), 2.0f);
        EXPECT_LT(glm::distance(c->position(), ally2->position()), 2.0f);
        EXPECT_GE(glm::distance(ally1->position(), ally2->position()), 0.44f);
        EXPECT_FALSE(c->isEmpowerArmed(empower::Option::Twinned));
        cleanupCreatures({c, ally1, ally2});
    }

    // 2b. Action Bar Slot 0 / cooppower self-target (_target == caster) Twins kShareLife across two allies.
    {
        auto c = makeReadyConsular("c2b", 100, 100);
        auto ally1 = makeConsular("a2b_1", 5, glm::vec3(4.0f, 0.0f, 0.0f));
        auto ally2 = makeConsular("a2b_2", 5, glm::vec3(5.0f, 0.0f, 0.0f));
        ally1->setMaxHitPoints(100);
        ally1->setCurrentHitPoints(20);
        ally2->setMaxHitPoints(100);
        ally2->setCurrentHitPoints(40);
        c->toggleEmpowerOption(empower::Option::Twinned, true);
        ASSERT_TRUE(castQueuedToCompletion(*c, tactical_abilities::kShareLife, c));
        EXPECT_EQ(65, c->currentForce()); // 20 base + 15 Twinned (pips=3)
        EXPECT_GT(ally1->currentHitPoints(), 20);
        EXPECT_GT(ally2->currentHitPoints(), 40);
        EXPECT_FALSE(c->isEmpowerArmed(empower::Option::Twinned));
        cleanupCreatures({c, ally1, ally2});
    }

    // 3. SpellSchedule::Effect skips _twinnedTarget if marked pending destruction mid-cast.
    {
        installScript("f_stun", "void main() { ApplyEffectToObject(1, EffectStunned(), GetSpellTargetObject(), 9.0); }");
        auto c = makeReadyConsular("c3", 100);
        auto foe1 = makeEnemy("f3_1", glm::vec3(4.0f, 0.0f, 0.0f));
        auto foe2 = makeEnemy("f3_2", glm::vec3(5.0f, 0.0f, 0.0f));
        c->toggleEmpowerOption(empower::Option::Twinned, true);
        auto stunAct = _game->newAction<CastSpellAtObjectAction>(_env.spellMap.at(46), foe1, std::nullopt);
        c->addAction(stunAct);
        bool destroyedMidCast = false;
        for (int tick = 0; tick < 80 && !stunAct->isCompleted(); ++tick) {
            _game->combat().update(0.1f);
            c->update(0.1f);
            if (!destroyedMidCast &&
                !stunAct->isCompleted() &&
                c->currentForce() == 75 &&
                !c->isEmpowerArmed(empower::Option::Twinned)) {
                _area->destroyObject(*foe2); // Deferred destruction: !isDead() while pending destruction
                destroyedMidCast = true;
            }
        }
        ASSERT_TRUE(destroyedMidCast);
        ASSERT_TRUE(stunAct->isCompleted());
        EXPECT_TRUE(foe1->hasEffect(EffectType::Stunned));
        EXPECT_FALSE(foe2->hasEffect(EffectType::Stunned));
        cleanupCreatures({c, foe1, foe2});
    }

    // 1d. Narrow walkable strip (1 landing spot around caster): kRescue strips Twinned before paying/consuming 2nd reaction.
    {
        ON_CALL(_sceneGraph, testElevation(_, _))
            .WillByDefault(Invoke([](const glm::vec3 &pos, scene::Collision &collision) {
                if (pos.x >= 0.7f && std::abs(pos.y) <= 0.35f) {
                    collision.intersection = glm::vec3(pos.x, pos.y, 0.0f);
                    collision.user = nullptr;
                    return true;
                }
                return false;
            }));
        auto c = makeReadyConsular("c1d", 100);
        auto ally1 = makeConsular("a1d_1", 5, glm::vec3(4.0f, 0.0f, 0.0f));
        auto ally2 = makeConsular("a1d_2", 5, glm::vec3(4.25f, 0.0f, 0.0f));
        c->toggleEmpowerOption(empower::Option::Twinned, true);
        ASSERT_TRUE(castQueuedToCompletion(*c, tactical_abilities::kRescue, ally1));
        EXPECT_EQ(85, c->currentForce());
        EXPECT_LT(ally1->position().x, 2.0f);
        EXPECT_FLOAT_EQ(4.25f, ally2->position().x);
        EXPECT_TRUE(ally2->reactionReady());
        EXPECT_TRUE(c->isEmpowerArmed(empower::Option::Twinned));
        cleanupCreatures({c, ally1, ally2});
    }
}
