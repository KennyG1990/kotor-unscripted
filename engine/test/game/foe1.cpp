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

#include <algorithm>
#include <array>
#include <map>
#include <memory>
#include <string>
#include <vector>

#include <gmock/gmock.h>
#include <gtest/gtest.h>

#include "../fixtures/engine.h"
#include "../fixtures/game.h"
#include "../fixtures/resource.h"
#include "../fixtures/scene.h"

#include "reone/game/attack.h"
#include "reone/game/coopchat.h"
#include "reone/game/coopsession.h"
#include "reone/game/d20/class.h"
#include "reone/game/d20/classes.h"
#include "reone/game/d20/gearcheck.h"
#include "reone/game/d20/spell.h"
#include "reone/game/d20/sw5erules.h"
#include "reone/game/d20/tacticalabilities.h"
#include "reone/game/effect/abilitydecrease.h"
#include "reone/game/effect/confused.h"
#include "reone/game/effect/crush.h"
#include "reone/game/effect/damage.h"
#include "reone/game/effect/heal.h"
#include "reone/game/effect/knockdown.h"
#include "reone/game/effect/paralyze.h"
#include "reone/game/effect/poison.h"
#include "reone/game/effect/regenerate.h"
#include "reone/game/effect/stunned.h"
#include "reone/game/effect/whirlwind.h"
#include "reone/game/game.h"
#include "reone/game/object/area.h"
#include "reone/game/object/creature.h"
#include "reone/game/object/item.h"
#include "reone/game/onhit.h"
#include "reone/game/outsidedialog.h"
#include "reone/game/party.h"
#include "reone/game/regeneration.h"
#include "reone/game/reputes.h"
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

constexpr int kNpcPlayer = -1;
constexpr int kBaseSaber = 0;
constexpr int kBaseClaw = 1;
constexpr int kBaseHide = 2;
constexpr int kBaseRetailClaw = 3;

struct Foe1Client {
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

    template <class T>
    std::vector<T> take(net::MessageType type) {
        std::vector<T> result;
        for (const auto &bytes : inbox) {
            if (!bytes.empty() && bytes[0] == static_cast<uint8_t>(type)) {
                T msg;
                if (net::decode(bytes, msg)) {
                    result.push_back(std::move(msg));
                }
            }
        }
        return result;
    }
};

std::shared_ptr<TwoDA> makeTwoDa(
    const std::vector<std::string> &cols,
    const std::vector<std::vector<std::string>> &rows) {
    TwoDA::Builder builder;
    builder.columns(cols);
    for (const auto &row : rows) {
        builder.row(row);
    }
    return std::shared_ptr<TwoDA>(builder.build());
}

net::GuestCharacter sampleGuestAlice() {
    net::GuestCharacter guest;
    guest.name = "Alice";
    guest.appearance = 91;
    guest.gender = 1;
    guest.classes.push_back({0, 4});
    for (auto &value : guest.abilities) {
        value = 10;
    }
    guest.abilities[static_cast<size_t>(Ability::Constitution)] = 10;
    guest.xp = 6000;
    guest.credits = 100;
    guest.baseHp = 40;
    guest.baseFp = 20;
    return guest;
}

class Foe1Test : public Test {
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

        auto stunSpell = std::make_shared<Spell>();
        stunSpell->type = static_cast<SpellType>(46);
        stunSpell->userType = 1;
        stunSpell->label = "FORCE_POWER_STUN";
        _keepSpells.push_back(stunSpell);
        ON_CALL(_engine.gameModule().spells(), get(static_cast<SpellType>(46)))
            .WillByDefault(Return(stunSpell));

        auto grenadeSpell = std::make_shared<Spell>();
        grenadeSpell->type = static_cast<SpellType>(47);
        grenadeSpell->userType = 1;
        grenadeSpell->label = "g_grenade_concussion";
        _keepSpells.push_back(grenadeSpell);
        ON_CALL(_engine.gameModule().spells(), get(static_cast<SpellType>(47)))
            .WillByDefault(Return(grenadeSpell));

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

        _player = addCreature("player", {0.0f, 0.0f, 0.0f}, Faction::Player, 100);
        _game->party().addMember(kNpcPlayer, _player);
        _game->party().setPlayer(_player);

        auto [host, client] = net::createLoopbackPair();
        _client.transport = std::move(client);
        CoopConfig config;
        config.role = CoopRole::Host;
        config.mode = "free";
        config.maxClients = 3;
        config.build = "build-A";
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
    }

    void installTables() {
        auto add2da = [this](const std::string &name,
                             const std::vector<std::string> &cols,
                             const std::vector<std::vector<std::string>> &rows) {
            _tables[name] = makeTwoDa(cols, rows);
        };
        add2da(
            "baseitems",
            {"equipableslots", "itemclass", "stacking", "weapontype", "rangedweapon", "modeltype",
             "baseac", "dexbonus", "ac_enchant", "numdice", "dietoroll", "damageflags", "critthreat",
             "crithitmult", "reqfeat0", "maxattackrange", "prefattackdist", "weaponwield", "weaponsize"},
            {{"0x00030", "w_lghtsbr", "1", "1", "0", "0", "", "", "-1", "2", "8", "128", "2", "2", "", "1.5", "1.5", "2", "2"},
             {"0x1C000", "w_claw", "1", "1", "0", "0", "", "", "-1", "1", "6", "4", "2", "2", "", "1.5", "1.5", "1", "1"},
             {"0x20000", "a_crhide", "1", "", "", "0", "2", "-1", "-1", "", "", "", "", "", "", "", "", "", ""},
             {"0x1C030", "w_crslash", "1", "1", "0", "0", "", "", "-1", "1", "6", "4", "2", "2", "", "1.5", "1.5", "1", "1"}});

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
            stRows.push_back({std::to_string(lv), std::to_string(2 + lv / 2), std::to_string(lv / 3), std::to_string(lv / 3)});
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
        costTables[5] = {"iprp_immuncost", "ImmunCost", "0"};
        costTables[7] = {"iprp_resistcost", "Resist", "0"};
        costTables[10] = {"iprp_srcost", "SR", "0"};
        costTables[12] = {"iprp_neg5cost", "Neg5", "0"};
        costTables[16] = {"iprp_damvulcost", "DamVul", "0"};
        costTables[21] = {"iprp_neg10cost", "Neg10", "0"};
        costTables[25] = {"iprp_onhitdc", "OnHitDC", "0"};
        add2da("iprp_costtable", {"name", "label", "clientload"}, costTables);

        add2da(
            "iprp_resistcost",
            {"name", "label", "amount"},
            {{"0", "5", "5"}, {"1", "10", "10"}, {"2", "15", "15"}});

        add2da(
            "iprp_immuncost",
            {"name", "label", "cost", "value"},
            {{"0", "5", "5", "5"},
             {"1", "10", "10", "10"},
             {"2", "15", "15", "15"},
             {"3", "25", "25", "25"},
             {"4", "50", "50", "50"}});

        add2da(
            "iprp_damagetype",
            {"label"},
            {{"Bludgeoning"}, {"Piercing"}, {"Slashing"}, {"Universal"},
             {"Acid"}, {"Cold"}, {"LightSide"}, {"Electrical"},
             {"Fire"}, {"DarkSide"}, {"Sonic"}, {"Ion"}, {"Energy"}});

        add2da(
            "iprp_onhitdc",
            {"name", "label", "value"},
            {{"0", "10", "10"}, {"1", "14", "14"}, {"2", "18", "18"}, {"3", "22", "22"}, {"4", "100", "100"}});
        add2da(
            "iprp_onhitdur",
            {"name", "label", "effectchance", "durationrounds"},
            {{"0", "25%", "25", "2"}, {"1", "50%", "50", "2"}});
        add2da(
            "iprp_onhit",
            {"name", "label", "cost", "param1resref"},
            {{"885", "Sleep", "2", "1"}, {"886", "Stun", "1", "1"}, {"887", "Paralyze", "2", "1"},
             {"888", "Confusion", "1", "1"}, {"891", "Fear", "1", "1"}, {"893", "Slow", "1", "1"},
             {"902", "AbilityDrain", "2.5", "2"}, {"903", "ItemPoison", "2", "10"}});
        add2da(
            "poison",
            {"name", "label", "dc_save", "duration", "period", "dam_hp", "dam_fp",
             "dam_str", "dam_dex", "dam_con", "dam_int", "dam_wis", "dam_chr", "abil_dur"},
            {{"0", "POISON_0", "10", "30", "3", "2", "0", "0", "0", "0", "0", "0", "0", "0"},
             {"1", "POISON_1", "12", "30", "3", "2", "0", "0", "0", "0", "0", "0", "0", "0"},
             {"2", "POISON_2", "14", "30", "3", "2", "0", "0", "0", "0", "0", "0", "0", "0"},
             {"3", "POISON_DAMAGE_MILD", "10", "30", "3", "3", "0", "0", "0", "0", "0", "0", "0", "0"}});
        add2da(
            "iprp_bonuscost",
            {"name", "label", "cost", "value"},
            {{"0", "0", "0", "0"}, {"1", "+1", "1", "1"}, {"2", "+2", "2", "2"}});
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
                            .field(Gff::Field::newCExoString("Tag", "mock_saber"))
                            .field(Gff::Field::newResRef("TemplateResRef", "mock_saber"))
                            .field(Gff::Field::newInt("BaseItem", kBaseSaber))
                            .field(Gff::Field::newWord("StackSize", 1))
                            .build();
        ON_CALL(_engine.resourceModule().gffs(), get("mock_saber", ResType::Uti))
            .WillByDefault(Return(saberUti));
        auto retailClawUti = Gff::Builder()
                                 .field(Gff::Field::newCExoString("Tag", "mock_retail_claw"))
                                 .field(Gff::Field::newResRef("TemplateResRef", "mock_retail_claw"))
                                 .field(Gff::Field::newInt("BaseItem", kBaseRetailClaw))
                                 .field(Gff::Field::newWord("StackSize", 1))
                                 .build();
        ON_CALL(_engine.resourceModule().gffs(), get("mock_retail_claw", ResType::Uti))
            .WillByDefault(Return(retailClawUti));
        auto retailHideUti = Gff::Builder()
                                 .field(Gff::Field::newCExoString("Tag", "mock_retail_hide"))
                                 .field(Gff::Field::newResRef("TemplateResRef", "mock_retail_hide"))
                                 .field(Gff::Field::newInt("BaseItem", kBaseHide))
                                 .field(Gff::Field::newWord("StackSize", 1))
                                 .build();
        ON_CALL(_engine.resourceModule().gffs(), get("mock_retail_hide", ResType::Uti))
            .WillByDefault(Return(retailHideUti));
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
        hello.build = "build-A";
        hello.mode = "free";
        hello.playerName = "Alice";
        hello.k1 = {true, 1, 2, 3};
        _client.send(hello);
        exchange();
        _client.send(net::SlotRequest {});
        _client.send(sampleGuestAlice());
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

    std::shared_ptr<Creature> addCreature(
        const std::string &tag,
        glm::vec3 pos,
        Faction faction,
        int hp = 120) {
        auto c = _game->newCreature();
        c->setTag(tag);
        c->setName(tag);
        c->setPosition(pos);
        c->setFaction(faction);
        c->setMaxHitPoints(hp);
        c->setCurrentHitPoints(hp);
        _area->add(c);
        return c;
    }

    std::shared_ptr<Item> makeNaturalItem(const std::string &tag, int baseItem) {
        auto gff = Gff::Builder()
                       .field(Gff::Field::newCExoString("Tag", tag))
                       .field(Gff::Field::newInt("BaseItem", baseItem))
                       .field(Gff::Field::newWord("StackSize", 1))
                       .build();
        return _game->newItem(*gff, SerializedIdentityContext::templateResource());
    }

    std::shared_ptr<Creature> addClawedBeast(
        const std::string &tag,
        glm::vec3 pos = {4.0f, 0.0f, 0.0f},
        Faction faction = Faction::Hostile1,
        int hp = 200,
        bool bothClaws = false) {
        auto beast = addCreature(tag, pos, faction, hp);
        auto clawR = makeNaturalItem(tag + "_claw_r", kBaseClaw);
        EXPECT_TRUE(beast->equip(InventorySlots::cWeaponR, clawR));
        if (bothClaws) {
            auto clawL = makeNaturalItem(tag + "_claw_l", kBaseClaw);
            EXPECT_TRUE(beast->equip(InventorySlots::cWeaponL, clawL));
        }
        return beast;
    }

    std::string applyNpcTrait(const Creature &target, const std::string &jsonSpec, boost::json::object &out) {
        out.clear();
        return _session->hostSandboxOp({"npc_trait", std::to_string(target.id()), encodeBase64(jsonSpec)}, out);
    }

    int applyTypedDamage(Creature &target, DamageType type, int amount) {
        const int before = target.currentHitPoints();
        target.applyEffect(_game->newEffect<DamageEffect>(amount, type, DamagePower::Normal), DurationType::Instant);
        return before - target.currentHitPoints();
    }

    TestEngine _engine;
    StubConsole _console;
    NiceMock<scene::MockSceneGraph> _sceneGraph;
    NiceMock<MockStrings> _strings;
    std::map<std::string, std::shared_ptr<TwoDA>> _tables;
    std::unique_ptr<Classes> _classes;
    std::map<ClassType, std::shared_ptr<CreatureClass>> _madeClasses;
    std::vector<std::shared_ptr<Spell>> _keepSpells;
    std::unique_ptr<Game> _game;
    std::shared_ptr<Area> _area;
    std::shared_ptr<Creature> _player;
    Foe1Client _client;
    std::shared_ptr<CoopSession> _session;
};

} // namespace

TEST_F(Foe1Test, NpcTraitValidationAndAtomicFailure) {
    auto alice = _game->getObjectById<Creature>(aliceId());
    ASSERT_TRUE(alice);

    // 1. Refuse player, party member, mercenary (interact_register merc_* and tag merc_*), friendly, dead, humanoid.
    boost::json::object out;
    const std::string kathB64 = encodeBase64(R"({"pack_tactics":true})");
    EXPECT_NE("", _session->hostSandboxOp({"npc_trait", std::to_string(_player->id()), kathB64}, out));
    EXPECT_NE("", _session->hostSandboxOp({"npc_trait", std::to_string(alice->id()), kathB64}, out));

    auto companion = addClawedBeast("comp", {1.0f, 0.0f, 0.0f}, Faction::Player, 100);
    _game->party().addAvailableMember(0, companion);
    ASSERT_TRUE(_game->party().addMember(0, companion));
    EXPECT_NE("", _session->hostSandboxOp({"npc_trait", std::to_string(companion->id()), kathB64}, out));

    auto friendly = addClawedBeast("friendly", {2.0f, 0.0f, 0.0f}, Faction::Friendly1, 100);
    EXPECT_NE("", _session->hostSandboxOp({"npc_trait", std::to_string(friendly->id()), kathB64}, out));

    auto mercTagged = addClawedBeast("merc_t3m4", {2.5f, 0.0f, 0.0f}, Faction::Neutral, 100);
    EXPECT_NE("", _session->hostSandboxOp({"npc_trait", std::to_string(mercTagged->id()), kathB64}, out));

    auto mercReg = addClawedBeast("hired_bot", {3.0f, 0.0f, 0.0f}, Faction::Neutral, 100);
    boost::json::object regOut;
    ASSERT_EQ("", _session->hostSandboxOp({"interact_register", std::to_string(mercReg->id()), "merc_1_99"}, regOut));
    EXPECT_NE("", _session->hostSandboxOp({"npc_trait", std::to_string(mercReg->id()), kathB64}, out));

    auto humanoid = addCreature("sith_trooper", {3.5f, 0.0f, 0.0f}, Faction::Hostile1, 100);
    EXPECT_NE("", _session->hostSandboxOp({"npc_trait", std::to_string(humanoid->id()), kathB64}, out));

    auto hideOnly = addCreature("hide_only", {3.8f, 0.0f, 0.0f}, Faction::Hostile1, 100);
    ASSERT_TRUE(hideOnly->equip(InventorySlots::cArmour, makeNaturalItem("hide_only_item", kBaseHide)));
    EXPECT_NE("", applyNpcTrait(*hideOnly, R"({"claws":[{"kind":"on_hit","subtype":"poison","value":13,"param":3}]})", out));
    EXPECT_EQ(nullptr, hideOnly->getEquippedItem(InventorySlots::cArmour)->customProperties().empty()
                           ? nullptr
                           : hideOnly->getEquippedItem(InventorySlots::cArmour).get());

    auto deadBeast = addClawedBeast("dead_kath", {4.0f, 0.0f, 0.0f}, Faction::Hostile1, 100);
    deadBeast->setCurrentHitPoints(0);
    EXPECT_NE("", _session->hostSandboxOp({"npc_trait", std::to_string(deadBeast->id()), kathB64}, out));

    // 2. Atomic rejection on bad payload (>6 props or bad prop inside hide/claws): zero mutation.
    auto beast = addClawedBeast("kath_atomic", {5.0f, 0.0f, 0.0f}, Faction::Hostile1, 100);
    const std::string badAtomic = R"({"pack_tactics":true,"hide":[)"
                                  R"({"kind":"immunity","subtype":"stun"},)"
                                  R"({"kind":"not_a_real_prop","subtype":"stun"}]})";
    EXPECT_NE("", applyNpcTrait(*beast, badAtomic, out));
    EXPECT_FALSE(beast->hasPackTactics());
    EXPECT_EQ(nullptr, beast->getEquippedItem(InventorySlots::cArmour));

    const std::string over6 = R"({"hide":[)"
                              R"({"kind":"immunity","subtype":"stun"},)"
                              R"({"kind":"immunity","subtype":"fear"},)"
                              R"({"kind":"immunity","subtype":"poison"},)"
                              R"({"kind":"immunity","subtype":"slow"},)"
                              R"({"kind":"immunity","subtype":"paralysis"},)"
                              R"({"kind":"immunity","subtype":"mind_affecting"},)"
                              R"({"kind":"damage_immunity_pct","subtype":"energy","value":50}]})";
    EXPECT_NE("", applyNpcTrait(*beast, over6, out));
    EXPECT_EQ(nullptr, beast->getEquippedItem(InventorySlots::cArmour));

    // 3. Player forge_item strictly refuses damage_immunity_pct, on_hit DC > 18, and creature natural blueprints.
    out.clear();
    EXPECT_NE("", _session->hostSandboxOp(
                      {"forge_item", "Alice",
                       encodeBase64(R"({"resref":"mock_saber","craft_id":"bad_imm","name":"Bad","props":[{"kind":"damage_immunity_pct","subtype":"energy","value":50}]})")},
                      out));
    out.clear();
    EXPECT_NE("", _session->hostSandboxOp(
                      {"forge_item", "Alice",
                       encodeBase64(R"({"resref":"mock_saber","craft_id":"bad_dc","name":"BadDC","props":[{"kind":"on_hit","subtype":"poison","value":25}]})")},
                      out));
    out.clear();
    EXPECT_NE("", _session->hostSandboxOp(
                      {"forge_item", "Alice",
                       encodeBase64(R"({"resref":"mock_retail_claw","craft_id":"bad_claw","name":"BadClaw","equip":true,"props":[{"kind":"immunity","subtype":"stun"}]})")},
                      out));
    out.clear();
    EXPECT_NE("", _session->hostSandboxOp(
                      {"forge_item", "Alice",
                       encodeBase64(R"({"resref":"mock_retail_hide","craft_id":"bad_hide","name":"BadHide","props":[{"kind":"immunity","subtype":"stun"}]})")},
                      out));

    // Even if a player directly holds a 0x1C030 weapon with 3 crafted Immunity properties,
    // GEARCHECK-1 still strictly caps active crafted immunities at 2 in both checks.
    auto smuggledClaw = makeNaturalItem("smuggled_0x1c030", kBaseRetailClaw);
    auto makeImmProp = [](ImmunityType imm) {
        Item::PropertyEntry prop;
        prop.propertyName = static_cast<uint16_t>(ItemProperty::Immunity);
        prop.subtype = static_cast<uint16_t>(imm);
        prop.chanceAppear = 100;
        return prop;
    };
    smuggledClaw->setCraftMetadata(
        "smuggle_test",
        "",
        "",
        0,
        Item::kNoDurability,
        {makeImmProp(ImmunityType::MindSpells),
         makeImmProp(ImmunityType::Fear),
         makeImmProp(ImmunityType::Stun)});
    ASSERT_TRUE(alice->equip(InventorySlots::rightWeapon, smuggledClaw));
    alice->refreshEquippedItems();
    EXPECT_EQ(static_cast<size_t>(gearcheck::kMaxCraftedImmunities), alice->craftedImmunities().size());
    EXPECT_TRUE(alice->hasEffectImmunity(ImmunityType::MindSpells));
    EXPECT_TRUE(alice->passesGearCheck(ImmunityType::MindSpells));
    EXPECT_TRUE(alice->hasEffectImmunity(ImmunityType::Fear));
    EXPECT_TRUE(alice->passesGearCheck(ImmunityType::Fear));
    EXPECT_FALSE(alice->hasEffectImmunity(ImmunityType::Stun));
    EXPECT_FALSE(alice->passesGearCheck(ImmunityType::Stun));
    ASSERT_TRUE(alice->takeEquippedItem(smuggledClaw));
    if (smuggledClaw->isRuntimeLive()) {
        _game->destroyRuntimeObjectGraph(smuggledClaw);
    }
}

TEST_F(Foe1Test, TerentatekDamageImmunitiesAndForceStunAdvantage) {
    auto alice = _game->getObjectById<Creature>(aliceId());
    ASSERT_TRUE(alice);
    auto teren = addClawedBeast("kor34_teren", {4.0f, 0.0f, 0.0f}, Faction::Hostile1, 500);

    const std::string terenJson =
        R"({"hide":[)"
        R"({"kind":"damage_immunity_pct","subtype":"bludgeoning","value":50},)"
        R"({"kind":"damage_immunity_pct","subtype":"piercing","value":50},)"
        R"({"kind":"damage_immunity_pct","subtype":"slashing","value":50},)"
        R"({"kind":"damage_immunity_pct","subtype":"energy","value":50},)"
        R"({"kind":"damage_immunity_pct","subtype":"ion","value":50},)"
        R"({"kind":"save_edge","subtype":"vs_force_power","value":"adv"}],)"
        R"("claws":[{"kind":"on_hit","subtype":"poison","value":15,"param":3}]})";
    boost::json::object out;
    ASSERT_EQ("", applyNpcTrait(*teren, terenJson, out));
    EXPECT_EQ(6, out.at("hide_props").as_int64());
    EXPECT_EQ(1, out.at("claw_props").as_int64());

    // Vibroblade (Slashing), physical types, Blaster (Energy), Ion -> halved; Fire -> full damage.
    EXPECT_EQ(10, applyTypedDamage(*teren, DamageType::Slashing, 20));
    EXPECT_EQ(10, applyTypedDamage(*teren, DamageType::Bludgeoning, 20));
    EXPECT_EQ(10, applyTypedDamage(*teren, DamageType::Piercing, 20));
    EXPECT_EQ(10, applyTypedDamage(*teren, DamageType::Blaster, 20));
    EXPECT_EQ(10, applyTypedDamage(*teren, DamageType::Ion, 20));
    EXPECT_EQ(20, applyTypedDamage(*teren, DamageType::Fire, 20));

    // Force Stun (spell 46) carries SavingThrowType::MindAffecting in retail k_inc_force,
    // yet resolveSaveRoll merges SavingThrowType::ForcePower -> Advantage + both dice logged!
    _client.inbox.clear();
    EXPECT_EQ(sw5e::Edge::Advantage,
              teren->edgeFor(sw5e::RollKind::Save, alice.get(), static_cast<int>(sw5e::SaveKind::Fortitude), SavingThrowType::ForcePower));
    EXPECT_EQ(sw5e::Edge::None,
              teren->edgeFor(sw5e::RollKind::Save, alice.get(), static_cast<int>(sw5e::SaveKind::Fortitude), SavingThrowType::Poison));

    teren->setForcedNextD20(18);
    EXPECT_TRUE(teren->rollSavingThrowVersus(
        static_cast<int>(sw5e::SaveKind::Fortitude),
        15,
        SavingThrowType::MindAffecting,
        alice.get(),
        tactical_abilities::CcCategory::Stun,
        false,
        0,
        46));
    exchange();

    bool sawAdvLog = false;
    for (const auto &msg : _client.take<net::ChatMessage>(net::MessageType::ChatMessage)) {
        if (msg.name == "Combat" &&
            msg.text.find("Fortitude save") != std::string::npos &&
            msg.text.find(" (adv ") != std::string::npos &&
            msg.text.find('/') != std::string::npos) {
            sawAdvLog = true;
        }
    }
    EXPECT_TRUE(sawAdvLog);

    // Non-Force saves (no spell id, or non-Force grenade/item spell id 47) receive NO ForcePower Advantage.
    _client.inbox.clear();
    teren->setForcedNextD20(12);
    EXPECT_FALSE(teren->rollSavingThrowVersus(
        static_cast<int>(sw5e::SaveKind::Fortitude),
        15,
        SavingThrowType::MindAffecting,
        alice.get(),
        tactical_abilities::CcCategory::None,
        false,
        0,
        -1));
    teren->setForcedNextD20(12);
    EXPECT_FALSE(teren->rollSavingThrowVersus(
        static_cast<int>(sw5e::SaveKind::Fortitude),
        15,
        SavingThrowType::MindAffecting,
        alice.get(),
        tactical_abilities::CcCategory::None,
        false,
        0,
        47));
    exchange();
    for (const auto &msg : _client.take<net::ChatMessage>(net::MessageType::ChatMessage)) {
        if (msg.name == "Combat" && msg.text.find(" (adv ") != std::string::npos) {
            ADD_FAILURE() << "Unexpected advantage on non-Force save: " << msg.text;
        }
    }

    // Real AttackBuffer execution of Terentatek DC 15 poison claw beats lower mock poison.2da DC 10:
    // Alice Fortitude bonus = 4; rolled d20=10 -> total 14 (< direct DC 15, >= table DC 10) -> Poisoned.
    alice->setPosition({4.5f, 0.0f, 0.0f});
    teren->setForcedNextD20(20);
    alice->setForcedNextD20(10);
    {
        AttackBuffer buf;
        buf.addPhysicalAttacks(*teren, *alice);
        buf.resolve(*teren, *alice);
        buf.signal(*_game, _engine.services(), *teren, *alice);
    }
    EXPECT_TRUE(alice->hasEffect(EffectType::Poison));

    // With Constitution 10 (Fortitude +0), roll d20=15 -> total 15 (>= direct DC 15) saves cleanly without Poison.
    auto freshVictim = addCreature("poison_saver", {5.0f, 0.0f, 0.0f}, Faction::Player, 100);
    freshVictim->attributes().setAbilityScore(Ability::Constitution, 10);
    teren->setForcedNextD20(20);
    freshVictim->setForcedNextD20(15);
    {
        AttackBuffer buf;
        buf.addPhysicalAttacks(*teren, *freshVictim);
        buf.resolve(*teren, *freshVictim);
        buf.signal(*_game, _engine.services(), *teren, *freshVictim);
    }
    EXPECT_FALSE(freshVictim->hasEffect(EffectType::Poison));

    // Out-of-range poison param falls back cleanly to row 0 while preserving direct DC override.
    auto fallbackClaw = makeNaturalItem("fallback_poison_claw", kBaseClaw);
    Item::PropertyEntry fallbackPoisonProp;
    fallbackPoisonProp.propertyName = static_cast<uint16_t>(ItemProperty::OnHitProperties);
    fallbackPoisonProp.subtype = static_cast<uint16_t>(OnHitKind::ItemPoison);
    fallbackPoisonProp.costTable = Item::kDirectOnHitDCCostTable;
    fallbackPoisonProp.costValue = 15;
    fallbackPoisonProp.paramValue = 99;
    fallbackPoisonProp.chanceAppear = 100;
    fallbackClaw->setCraftMetadata(
        "foe1_claw",
        "",
        "",
        0,
        Item::kNoDurability,
        {fallbackPoisonProp});
    auto rowFallbackVictim = addCreature("poison_row0", {5.2f, 0.0f, 0.0f}, Faction::Player, 100);
    rowFallbackVictim->attributes().setAbilityScore(Ability::Constitution, 10);
    rowFallbackVictim->setForcedNextD20(12); // total 12 < DC 15
    applyOnHitProperties(*_game, _engine.services(), *teren, *fallbackClaw, *rowFallbackVictim, /*customOnly=*/true);
    EXPECT_TRUE(rowFallbackVictim->hasEffect(EffectType::Poison));
}

TEST_F(Foe1Test, RakghoulCustomNaturalOnHitAndNonStackingRefresh) {
    auto alice = _game->getObjectById<Creature>(aliceId());
    ASSERT_TRUE(alice);
    auto rak = addClawedBeast("c_rakghoul", {2.0f, 0.0f, 0.0f}, Faction::Hostile1, 120);

    boost::json::object out;
    ASSERT_EQ("", applyNpcTrait(*rak, R"({"claws":[{"kind":"on_hit","subtype":"ability_drain","value":12,"param":"con"}]})", out));
    auto claw = rak->getEquippedItem(InventorySlots::cWeaponR);
    ASSERT_TRUE(claw);
    ASSERT_EQ(1u, claw->customProperties().size());

    // Alice has 10 Con (0 Fort bonus): roll 1 -> 1 < 12 fails Fortitude -> -1 Con drain applied.
    const int baseCon = alice->attributes().getAbilityScore(Ability::Constitution);
    alice->setForcedNextD20(1);
    applyOnHitProperties(*_game, _engine.services(), *rak, *claw, *alice, /*customOnly=*/true);
    EXPECT_EQ(baseCon - 1, alice->getEffectiveAbilityScore(Ability::Constitution));
    int conDrainCount = 0;
    for (const auto *eff : alice->flatEffects()) {
        if (eff && eff->hasLiveRuntimeSource() && eff->type() == EffectType::AbilityDecrease) {
            ++conDrainCount;
        }
    }
    EXPECT_EQ(1, conDrainCount);

    // Second failed save refreshes cleanly instead of stacking to -2.
    alice->setForcedNextD20(2);
    applyOnHitProperties(*_game, _engine.services(), *rak, *claw, *alice, /*customOnly=*/true);
    EXPECT_EQ(baseCon - 1, alice->getEffectiveAbilityScore(Ability::Constitution));
    conDrainCount = 0;
    for (const auto *eff : alice->flatEffects()) {
        if (eff && eff->hasLiveRuntimeSource() && eff->type() == EffectType::AbilityDecrease) {
            ++conDrainCount;
        }
    }
    EXPECT_EQ(1, conDrainCount);
}

TEST_F(Foe1Test, VanillaCreatureWeaponOnHitIgnored) {
    auto alice = _game->getObjectById<Creature>(aliceId());
    ASSERT_TRUE(alice);

    // Construct a creature weapon with a vanilla (UTI base, non-custom) OnHit AbilityDrain property.
    auto propGff = Gff::Builder()
                       .field(Gff::Field::newWord("PropertyName", static_cast<uint16_t>(ItemProperty::OnHitProperties)))
                       .field(Gff::Field::newWord("Subtype", static_cast<uint16_t>(OnHitKind::AbilityDrain)))
                       .field(Gff::Field::newByte("CostTable", 25))
                       .field(Gff::Field::newWord("CostValue", 4)) // DC 100
                       .field(Gff::Field::newByte("Param1", 0))
                       .field(Gff::Field::newByte("Param1Value", static_cast<uint8_t>(Ability::Constitution)))
                       .field(Gff::Field::newByte("ChanceAppear", 100))
                       .build();
    auto gff = Gff::Builder()
                   .field(Gff::Field::newCExoString("Tag", "vanilla_claw"))
                   .field(Gff::Field::newInt("BaseItem", kBaseClaw))
                   .field(Gff::Field::newWord("StackSize", 1))
                   .field(Gff::Field::newList("PropertiesList", {propGff}))
                   .build();
    auto vanillaClaw = _game->newItem(*gff, SerializedIdentityContext::templateResource());
    ASSERT_EQ(1u, vanillaClaw->properties().size());
    ASSERT_TRUE(vanillaClaw->customProperties().empty());

    auto beast = addCreature("vanilla_beast", {1.0f, 0.0f, 0.0f}, Faction::Hostile1, 100);
    ASSERT_TRUE(beast->equip(InventorySlots::cWeaponR, vanillaClaw));

    beast->setForcedNextD20(20);
    alice->setForcedNextD20(1);
    AttackBuffer buf;
    buf.addPhysicalAttacks(*beast, *alice);
    buf.resolve(*beast, *alice);
    buf.signal(*_game, _engine.services(), *beast, *alice);

    EXPECT_FALSE(alice->hasEffect(EffectType::AbilityDecrease));

    // Also test a retail 0x1C030 claw loaded in rightWeapon (as UTC deserializeEquipment does) without npc_trait:
    // retail base UTI OnHit properties on creature natural weapons remain ignored.
    auto gffRight = Gff::Builder()
                        .field(Gff::Field::newCExoString("Tag", "vanilla_retail_claw"))
                        .field(Gff::Field::newInt("BaseItem", kBaseRetailClaw))
                        .field(Gff::Field::newWord("StackSize", 1))
                        .field(Gff::Field::newList("PropertiesList", {propGff}))
                        .build();
    auto vanillaRetailClaw = _game->newItem(*gffRight, SerializedIdentityContext::templateResource());
    ASSERT_TRUE(vanillaRetailClaw->customProperties().empty());
    auto retailBeast = addCreature("vanilla_retail_beast", {1.2f, 0.0f, 0.0f}, Faction::Hostile1, 100);
    ASSERT_TRUE(retailBeast->equip(InventorySlots::rightWeapon, vanillaRetailClaw));

    retailBeast->setForcedNextD20(20);
    alice->setForcedNextD20(1);
    AttackBuffer retailBuf;
    retailBuf.addPhysicalAttacks(*retailBeast, *alice);
    retailBuf.resolve(*retailBeast, *alice);
    retailBuf.signal(*_game, _engine.services(), *retailBeast, *alice);

    EXPECT_FALSE(alice->hasEffect(EffectType::AbilityDecrease));
}

TEST_F(Foe1Test, KathHoundPackTactics) {
    auto target = addCreature("target_hero", {0.0f, 0.0f, 0.0f}, Faction::Player, 150);
    auto kath1 = addClawedBeast("g_kathhound01", {1.5f, 0.0f, 0.0f}, Faction::Hostile1, 100);
    boost::json::object out;
    ASSERT_EQ("", applyNpcTrait(*kath1, R"({"pack_tactics":true})", out));

    // Alone -> no Advantage.
    EXPECT_EQ(sw5e::Edge::None, kath1->edgeFor(sw5e::RollKind::Attack, target.get()));

    // Ally within 2.5 m -> Advantage.
    auto kath2 = addClawedBeast("g_kathhound02", {2.0f, 0.0f, 0.0f}, Faction::Hostile1, 100);
    EXPECT_EQ(sw5e::Edge::Advantage, kath1->edgeFor(sw5e::RollKind::Attack, target.get()));

    // Beyond 2.5 m -> no Advantage.
    kath2->setPosition({3.5f, 0.0f, 0.0f});
    EXPECT_EQ(sw5e::Edge::None, kath1->edgeFor(sw5e::RollKind::Attack, target.get()));

    // Back within 2.5 m, but stunned -> no Advantage.
    kath2->setPosition({1.8f, 0.0f, 0.0f});
    auto stunEff = _game->newEffect<StunnedEffect>();
    kath2->applyEffect(stunEff, DurationType::Temporary, 10.0f);
    EXPECT_EQ(sw5e::Edge::None, kath1->edgeFor(sw5e::RollKind::Attack, target.get()));
    kath2->removeEffect(stunEff);
    EXPECT_EQ(sw5e::Edge::Advantage, kath1->edgeFor(sw5e::RollKind::Attack, target.get()));

    // Paralyzed -> no Advantage.
    auto paraEff = _game->newEffect<ParalyzeEffect>();
    kath2->applyEffect(paraEff, DurationType::Temporary, 10.0f);
    EXPECT_EQ(sw5e::Edge::None, kath1->edgeFor(sw5e::RollKind::Attack, target.get()));
    kath2->removeEffect(paraEff);
    EXPECT_EQ(sw5e::Edge::Advantage, kath1->edgeFor(sw5e::RollKind::Attack, target.get()));

    // WhirlWind, Crush, Confused -> no Advantage.
    for (const std::shared_ptr<Effect> &eff : std::vector<std::shared_ptr<Effect>> {
             _game->newEffect<WhirlWindEffect>(),
             _game->newEffect<CrushEffect>(),
             _game->newEffect<ConfusedEffect>()}) {
        kath2->applyEffect(eff, DurationType::Temporary, 10.0f);
        EXPECT_EQ(sw5e::Edge::None, kath1->edgeFor(sw5e::RollKind::Attack, target.get()));
        kath2->removeEffect(eff);
        EXPECT_EQ(sw5e::Edge::Advantage, kath1->edgeFor(sw5e::RollKind::Attack, target.get()));
    }

    // Knockdown -> no Advantage; KnockdownEffect has no onRemove so advancing update(dt) completes get-up.
    auto kdEff = _game->newEffect<KnockdownEffect>();
    kath2->applyEffect(kdEff, DurationType::Temporary, 10.0f);
    EXPECT_EQ(sw5e::Edge::None, kath1->edgeFor(sw5e::RollKind::Attack, target.get()));
    kath2->removeEffect(kdEff);
    for (int i = 0; i < 6; ++i) {
        kath2->update(0.5f);
    }
    EXPECT_FALSE(kath2->isKnockedDown());
    EXPECT_EQ(sw5e::Edge::Advantage, kath1->edgeFor(sw5e::RollKind::Attack, target.get()));

    // Dead -> no Advantage.
    kath2->setCurrentHitPoints(0);
    EXPECT_EQ(sw5e::Edge::None, kath1->edgeFor(sw5e::RollKind::Attack, target.get()));
    kath2->setCurrentHitPoints(100);

    // Different faction -> no Advantage.
    kath2->setFaction(Faction::Hostile2);
    EXPECT_EQ(sw5e::Edge::None, kath1->edgeFor(sw5e::RollKind::Attack, target.get()));
    kath2->setFaction(Faction::Hostile1);

    // Conflicting phase -> no Advantage.
    Reputes realReputes(_engine.services().resource.twoDas);
    _engine.gameModule().reputes().pvpDelegate = &realReputes;
    realReputes.setPhase(kath1->id(), 1);
    realReputes.setPhase(kath2->id(), 2);
    EXPECT_EQ(sw5e::Edge::None, kath1->edgeFor(sw5e::RollKind::Attack, target.get()));
    realReputes.setPhase(kath2->id(), 1);
    EXPECT_EQ(sw5e::Edge::Advantage, kath1->edgeFor(sw5e::RollKind::Attack, target.get()));
    _engine.gameModule().reputes().pvpDelegate = nullptr;
}

TEST_F(Foe1Test, GizkaSwarmImmunitiesNoHealAndBloodiedFlag) {
    auto gizka = addClawedBeast("c_gizka", {4.0f, 0.0f, 0.0f}, Faction::Hostile1, 100);
    const std::string gizkaJson =
        R"({"hide":[)"
        R"({"kind":"immunity","subtype":"mind_affecting"},)"
        R"({"kind":"immunity","subtype":"fear"},)"
        R"({"kind":"immunity","subtype":"paralysis"},)"
        R"({"kind":"immunity","subtype":"stun"}],)"
        R"("no_heal":true,"half_damage_when_bloodied":true})";
    boost::json::object out;
    ASSERT_EQ("", applyNpcTrait(*gizka, gizkaJson, out));
    EXPECT_TRUE(out.at("no_heal").as_bool());
    EXPECT_TRUE(out.at("half_damage_when_bloodied").as_bool());

    // All 4 condition immunities active simultaneously despite player GEARCHECK-1 2-ward cap.
    EXPECT_TRUE(gizka->hasEffectImmunity(ImmunityType::MindSpells));
    EXPECT_TRUE(gizka->hasEffectImmunity(ImmunityType::Fear));
    EXPECT_TRUE(gizka->hasEffectImmunity(ImmunityType::Paralysis));
    EXPECT_TRUE(gizka->hasEffectImmunity(ImmunityType::Stun));

    // HealEffect, RegenerateEffect, Creature::heal(), and tune_npc +<heal> are all blocked.
    gizka->setCurrentHitPoints(40);
    gizka->heal(30);
    EXPECT_EQ(40, gizka->currentHitPoints());

    gizka->applyEffect(_game->newEffect<HealEffect>(30), DurationType::Instant);
    EXPECT_EQ(40, gizka->currentHitPoints());

    gizka->applyEffect(_game->newEffect<RegenerateEffect>(20, 1.0f), DurationType::Temporary, 10.0f);
    gizka->update(2.5f);
    EXPECT_EQ(40, gizka->currentHitPoints());

    // Item-based regeneration (Regeneration::updateCreature) uses a real iprp_bonuscost row (CostTable=1, CostValue=2 -> +2 / 6s):
    // 1) Positive control: an unblocked creature with Regen claw gains HP across Regeneration::updateCreature.
    auto makeRegenProp = [](ItemProperty propKind) {
        return Gff::Builder()
            .field(Gff::Field::newWord("PropertyName", static_cast<uint16_t>(propKind)))
            .field(Gff::Field::newWord("Subtype", 0))
            .field(Gff::Field::newByte("CostTable", 1)) // iprp_bonuscost
            .field(Gff::Field::newWord("CostValue", 2)) // +2 per 6s
            .field(Gff::Field::newByte("Param1", 255))
            .field(Gff::Field::newByte("Param1Value", 0))
            .field(Gff::Field::newByte("ChanceAppear", 100))
            .build();
    };
    _game->regeneration().setRules(RegenerationRules::k1Defaults());

    auto unblockedCtrl = addCreature("regen_control", {4.5f, 0.0f, 0.0f}, Faction::Hostile1, 100);
    unblockedCtrl->setCurrentHitPoints(40);
    auto ctrlClawGff = Gff::Builder()
                           .field(Gff::Field::newCExoString("Tag", "ctrl_regen_claw"))
                           .field(Gff::Field::newInt("BaseItem", kBaseClaw))
                           .field(Gff::Field::newWord("StackSize", 1))
                           .field(Gff::Field::newList("PropertiesList", {makeRegenProp(ItemProperty::Regeneration)}))
                           .build();
    auto ctrlClaw = _game->newItem(*ctrlClawGff, SerializedIdentityContext::templateResource());
    ASSERT_TRUE(unblockedCtrl->equip(InventorySlots::cWeaponR, ctrlClaw));
    _game->regeneration().updateCreature(*unblockedCtrl, 18.0f, false);
    EXPECT_GT(unblockedCtrl->currentHitPoints(), 40);

    // 2) Blocked gizka (no_heal=true) skips item HP regeneration while Force Point regeneration still advances (regeneration.cpp:251-273).
    gizka->addTemporaryForcePoints(40);
    gizka->setCurrentForcePoints(10);
    ASSERT_EQ(10, gizka->currentForce());
    auto regenClawGff = Gff::Builder()
                            .field(Gff::Field::newCExoString("Tag", "gizka_regen_claw"))
                            .field(Gff::Field::newInt("BaseItem", kBaseClaw))
                            .field(Gff::Field::newWord("StackSize", 1))
                            .field(Gff::Field::newList("PropertiesList",
                                                       {makeRegenProp(ItemProperty::Regeneration),
                                                        makeRegenProp(ItemProperty::RegenerationForcePoints)}))
                            .build();
    auto regenClaw = _game->newItem(*regenClawGff, SerializedIdentityContext::templateResource());
    ASSERT_TRUE(gizka->takeEquippedItem(gizka->getEquippedItem(InventorySlots::cWeaponR)));
    ASSERT_TRUE(gizka->equip(InventorySlots::cWeaponR, regenClaw));
    _game->regeneration().updateCreature(*gizka, 18.0f, false);
    EXPECT_EQ(40, gizka->currentHitPoints());
    EXPECT_GT(gizka->currentForce(), 10);

    // 3) Natural partyMember=true regen path blocks HP & resets accumulator while Force Points still regenerate.
    auto alice = _game->getObjectById<Creature>(aliceId());
    ASSERT_TRUE(alice);
    alice->setCurrentHitPoints(20);
    alice->addTemporaryForcePoints(30);
    alice->setCurrentForcePoints(5);
    auto regenSaberGff = Gff::Builder()
                             .field(Gff::Field::newCExoString("Tag", "alice_regen_saber"))
                             .field(Gff::Field::newInt("BaseItem", kBaseSaber))
                             .field(Gff::Field::newWord("StackSize", 1))
                             .field(Gff::Field::newList("PropertiesList",
                                                        {makeRegenProp(ItemProperty::Regeneration),
                                                         makeRegenProp(ItemProperty::RegenerationForcePoints)}))
                             .build();
    auto regenSaber = _game->newItem(*regenSaberGff, SerializedIdentityContext::templateResource());
    ASSERT_TRUE(alice->equip(InventorySlots::rightWeapon, regenSaber));
    alice->applyHealBlock(25.0f);
    _game->regeneration().updateCreature(*alice, 18.0f, true);
    EXPECT_EQ(20, alice->currentHitPoints());
    EXPECT_GT(alice->currentForce(), 5);

    boost::json::object tuneOut;
    ASSERT_EQ("", _session->hostSandboxOp({"tune_npc", std::to_string(gizka->id()), "+50", "0", "-"}, tuneOut));
    EXPECT_TRUE(tuneOut.at("healBlocked").as_bool());
    EXPECT_EQ(40, gizka->currentHitPoints());

    boost::json::object stOut;
    ASSERT_EQ("", _session->hostSandboxOp({"npc_status", std::to_string(gizka->id())}, stOut));
    EXPECT_TRUE(stOut.at("heal_blocked").as_bool());
    EXPECT_TRUE(stOut.at("half_damage_when_bloodied").as_bool());
}

TEST_F(Foe1Test, MynockSwarmSplitImmunitiesNoStacking) {
    // Mynock has BOTH cWeaponR and cWeaponL; % damage immunities sit strictly on cArmour hide so they stay 50%, not 100%.
    auto mynock = addClawedBeast("c_mynock01", {4.0f, 0.0f, 0.0f}, Faction::Hostile1, 300, /*bothClaws=*/true);
    const std::string mynockJson =
        R"({"hide":[)"
        R"({"kind":"damage_immunity_pct","subtype":"bludgeoning","value":50},)"
        R"({"kind":"damage_immunity_pct","subtype":"piercing","value":50},)"
        R"({"kind":"damage_immunity_pct","subtype":"slashing","value":50},)"
        R"({"kind":"damage_immunity_pct","subtype":"energy","value":50},)"
        R"({"kind":"immunity","subtype":"mind_affecting"},)"
        R"({"kind":"immunity","subtype":"fear"}],)"
        R"("claws":[)"
        R"({"kind":"immunity","subtype":"paralysis"},)"
        R"({"kind":"immunity","subtype":"stun"}],)"
        R"("pack_tactics":true,"no_heal":true,"half_damage_when_bloodied":true})";
    boost::json::object out;
    ASSERT_EQ("", applyNpcTrait(*mynock, mynockJson, out));
    EXPECT_EQ(6, out.at("hide_props").as_int64());
    EXPECT_EQ(2, out.at("claw_props").as_int64());
    EXPECT_EQ(2, out.at("claw_slots").as_int64());
    EXPECT_TRUE(out.at("pack_tactics").as_bool());
    EXPECT_TRUE(out.at("no_heal").as_bool());
    EXPECT_TRUE(out.at("half_damage_when_bloodied").as_bool());

    EXPECT_EQ(10, applyTypedDamage(*mynock, DamageType::Bludgeoning, 20));
    EXPECT_EQ(10, applyTypedDamage(*mynock, DamageType::Piercing, 20));
    EXPECT_EQ(10, applyTypedDamage(*mynock, DamageType::Slashing, 20));
    EXPECT_EQ(10, applyTypedDamage(*mynock, DamageType::Blaster, 20));
    EXPECT_TRUE(mynock->hasEffectImmunity(ImmunityType::MindSpells));
    EXPECT_TRUE(mynock->hasEffectImmunity(ImmunityType::Fear));
    EXPECT_TRUE(mynock->hasEffectImmunity(ImmunityType::Paralysis));
    EXPECT_TRUE(mynock->hasEffectImmunity(ImmunityType::Stun));
}

TEST_F(Foe1Test, RetailRightWeaponClawAcceptedAndCleanHideSynthesized) {
    auto alice = _game->getObjectById<Creature>(aliceId());
    ASSERT_TRUE(alice);

    // Humanoid holding a non-creature saber (0x00030) in rightWeapon is STILL refused.
    auto trooper = addCreature("sith_duelist", {3.0f, 0.0f, 0.0f}, Faction::Hostile1, 100);
    ASSERT_TRUE(trooper->equip(InventorySlots::rightWeapon, makeNaturalItem("duelist_saber", kBaseSaber)));
    boost::json::object errOut;
    EXPECT_NE("", applyNpcTrait(*trooper, R"({"pack_tactics":true})", errOut));

    // Retail beast holding 0x1C030 claw in rightWeapon (as Creature::deserializeEquipment loads UTC claws)
    // plus a contaminated retail cArmour hide (15/- slashing DR + Poison immunity):
    // npc_trait retires the retail hide, equips clean foe1_hide with zero base properties, and fires custom Con drain.
    auto rak = addCreature("c_rakghoul_retail", {1.5f, 0.0f, 0.0f}, Faction::Hostile1, 200);
    auto retailHideDrProp = Gff::Builder()
                                .field(Gff::Field::newWord("PropertyName", static_cast<uint16_t>(ItemProperty::DamageResistance)))
                                .field(Gff::Field::newWord("Subtype", 2)) // Slashing
                                .field(Gff::Field::newByte("CostTable", 7))
                                .field(Gff::Field::newWord("CostValue", 2)) // 15/-
                                .field(Gff::Field::newByte("Param1", 255))
                                .field(Gff::Field::newByte("Param1Value", 0))
                                .field(Gff::Field::newByte("ChanceAppear", 100))
                                .build();
    auto retailHideImmProp = Gff::Builder()
                                 .field(Gff::Field::newWord("PropertyName", static_cast<uint16_t>(ItemProperty::Immunity)))
                                 .field(Gff::Field::newWord("Subtype", static_cast<uint16_t>(ImmunityType::Poison)))
                                 .field(Gff::Field::newByte("CostTable", 0))
                                 .field(Gff::Field::newWord("CostValue", 0))
                                 .field(Gff::Field::newByte("Param1", 255))
                                 .field(Gff::Field::newByte("Param1Value", 0))
                                 .field(Gff::Field::newByte("ChanceAppear", 100))
                                 .build();
    auto dirtyRetailHideGff = Gff::Builder()
                                  .field(Gff::Field::newCExoString("Tag", "g_i_crhide001"))
                                  .field(Gff::Field::newInt("BaseItem", kBaseHide))
                                  .field(Gff::Field::newWord("StackSize", 1))
                                  .field(Gff::Field::newList("PropertiesList", {retailHideDrProp, retailHideImmProp}))
                                  .build();
    auto dirtyRetailHide = _game->newItem(*dirtyRetailHideGff, SerializedIdentityContext::templateResource());
    ASSERT_TRUE(rak->equip(InventorySlots::cArmour, dirtyRetailHide));
    ASSERT_TRUE(rak->hasEffectImmunity(ImmunityType::Poison));
    ASSERT_TRUE(rak->equip(InventorySlots::rightWeapon, makeNaturalItem("g_w_crslash001", kBaseRetailClaw)));
    boost::json::object out;
    const std::string payload =
        R"({"hide":[{"kind":"damage_immunity_pct","subtype":"slashing","value":50}],)"
        R"("claws":[{"kind":"on_hit","subtype":"ability_drain","value":20,"param":"con"}]})";
    ASSERT_EQ("", applyNpcTrait(*rak, payload, out));
    EXPECT_EQ(1, out.at("hide_props").as_int64());
    EXPECT_EQ(1, out.at("claw_props").as_int64());
    EXPECT_EQ(1, out.at("claw_slots").as_int64());
    auto hide = rak->getEquippedItem(InventorySlots::cArmour);
    ASSERT_TRUE(hide);
    EXPECT_EQ("foe1_hide", hide->tag());
    EXPECT_NE(dirtyRetailHide.get(), hide.get());
    EXPECT_EQ(1u, hide->properties().size());
    EXPECT_FALSE(rak->hasEffectImmunity(ImmunityType::Poison));
    EXPECT_EQ(10, applyTypedDamage(*rak, DamageType::Slashing, 20));

    const int baseCon = alice->attributes().getAbilityScore(Ability::Constitution);
    rak->setForcedNextD20(20);
    alice->setForcedNextD20(1);
    AttackBuffer buf;
    buf.addPhysicalAttacks(*rak, *alice);
    buf.resolve(*rak, *alice);
    buf.signal(*_game, _engine.services(), *rak, *alice);
    EXPECT_EQ(baseCon - 1, alice->getEffectiveAbilityScore(Ability::Constitution));
}
