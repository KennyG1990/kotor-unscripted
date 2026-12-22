/* Copyright (c) 2026 The reone project contributors */

#include <map>
#include <memory>
#include <string>
#include <vector>

#include <gmock/gmock.h>
#include <gtest/gtest.h>

#include "../fixtures/engine.h"
#include "../fixtures/game.h"
#include "../fixtures/scene.h"
#include "../support/nsscomp.h"
#include "reone/game/action/docommand.h"
#include "reone/game/coopsession.h"
#include "reone/game/d20/class.h"
#include "reone/game/d20/classes.h"
#include "reone/game/event.h"
#include "reone/game/game.h"
#include "reone/game/object/area.h"
#include "reone/game/object/creature.h"
#include "reone/game/object/door.h"
#include "reone/game/object/encounter.h"
#include "reone/game/object/module.h"
#include "reone/game/object/trigger.h"
#include "reone/game/party.h"
#include "reone/game/saveprovenance.h"
#include "reone/game/script/routines.h"
#include "reone/game/script/runner.h"
#include "reone/game/script/savedsituation.h"
#include "reone/game/scripteventqueue.h"
#include "reone/net/protocol.h"
#include "reone/net/transport.h"
#include "reone/resource/2da.h"
#include "reone/resource/gff.h"
#include "reone/resource/layout.h"
#include "reone/resource/provider/2das.h"
#include "reone/resource/provider/layouts.h"
#include "reone/resource/provider/scripts.h"
#include "reone/scene/collision.h"
#include "reone/scene/node/trigger.h"
#include "reone/script/executionstate.h"
#include "reone/script/program.h"

using namespace reone;
using namespace reone::game;
using namespace reone::resource;
using namespace reone::testsupport;
using namespace testing;

namespace net = reone::net;

namespace {

struct LoopbackRawPeer {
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
        std::vector<T> out;
        for (const auto &bytes : inbox) {
            if (!bytes.empty() && bytes[0] == static_cast<uint8_t>(type)) {
                T msg;
                if (net::decode(bytes, msg)) {
                    out.push_back(std::move(msg));
                }
            }
        }
        return out;
    }
};

std::shared_ptr<Gff> buildSandboxTestGit(const std::string &storyTriggerTag = "story_tr") {
    auto storyTrigger = Gff::Builder()
                            .type(1)
                            .field(Gff::Field::newCExoString("Tag", storyTriggerTag))
                            .field(Gff::Field::newResRef("ScriptOnEnter", "tar_cutscene"))
                            .field(Gff::Field::newInt("Type", 0))
                            .build();
    auto transitionTrigger = Gff::Builder()
                                 .type(1)
                                 .field(Gff::Field::newCExoString("Tag", "trg_exit"))
                                 .field(Gff::Field::newResRef("LinkedToModule", "tar_m02ab"))
                                 .field(Gff::Field::newResRef("OnClick", "story_click"))
                                 .field(Gff::Field::newResRef("ScriptOnEnter", "story_enter"))
                                 .field(Gff::Field::newInt("Type", 2))
                                 .field(Gff::Field::newByte("TrapFlag", 1))
                                 .build();
    auto ebonExitTrigger = Gff::Builder()
                               .type(1)
                               .field(Gff::Field::newCExoString("Tag", "ebn12_ebonexit"))
                               .field(Gff::Field::newResRef("OnClick", "ebo_exit"))
                               .field(Gff::Field::newInt("Type", 0))
                               .build();
    auto storyEncounter = Gff::Builder()
                              .type(7)
                              .field(Gff::Field::newCExoString("Tag", "story_enc"))
                              .field(Gff::Field::newByte("Active", 1))
                              .field(Gff::Field::newResRef("OnEntered", "enc_enter"))
                              .build();
    auto plotDoor = Gff::Builder()
                        .type(8)
                        .field(Gff::Field::newCExoString("Tag", "plot_door"))
                        .field(Gff::Field::newByte("OpenState", 0))
                        .field(Gff::Field::newByte("Locked", 1))
                        .field(Gff::Field::newByte("Plot", 1))
                        .field(Gff::Field::newByte("Static", 0))
                        .build();
    auto staticDoor = Gff::Builder()
                          .type(8)
                          .field(Gff::Field::newCExoString("Tag", "static_door"))
                          .field(Gff::Field::newByte("OpenState", 0))
                          .field(Gff::Field::newByte("Locked", 1))
                          .field(Gff::Field::newByte("Plot", 1))
                          .field(Gff::Field::newByte("Static", 1))
                          .build();

    return Gff::Builder()
        .type(0xffffffff)
        .field(Gff::Field::newList("Creature List", {}))
        .field(Gff::Field::newList("Door List", {plotDoor, staticDoor}))
        .field(Gff::Field::newList("Placeable List", {}))
        .field(Gff::Field::newList("TriggerList", {storyTrigger, transitionTrigger, ebonExitTrigger}))
        .field(Gff::Field::newList("Encounter List", {storyEncounter}))
        .field(Gff::Field::newList("StoreList", {}))
        .field(Gff::Field::newList("WaypointList", {}))
        .field(Gff::Field::newList("SoundList", {}))
        .field(Gff::Field::newList("List", {}))
        .build();
}

class NoStoryTest : public Test {
protected:
    void SetUp() override {
        _engine.init();
        _game = std::make_unique<Game>(
            GameID::KotOR,
            std::filesystem::path {},
            _engine.options(),
            _engine.services(),
            _console);
        _game->initLocalServices();
        _routines = std::make_unique<Routines>(GameID::KotOR, _game.get(), &_engine.services());
        _routines->init();
        _game->scriptRunner().setK2Routines(_routines.get());
        _classes = std::make_unique<Classes>(_engine.resourceModule().strings(), _engine.resourceModule().twoDas());
        ON_CALL(_engine.gameModule().classes(), get(_)).WillByDefault(Invoke([this](ClassType type) {
            auto &made = _madeClasses[type];
            if (!made) {
                made = std::make_shared<CreatureClass>(
                    type,
                    *_classes,
                    _engine.resourceModule().strings(),
                    _engine.resourceModule().twoDas());
            }
            return made;
        }));
        _layout = std::make_shared<Layout>();
        ON_CALL(_engine.resourceModule().layouts(), get(_)).WillByDefault(Return(_layout));
        TwoDA::Builder doorsBuilder;
        doorsBuilder.columns({"modelname"});
        doorsBuilder.row({""});
        _genericDoors = std::shared_ptr<TwoDA>(doorsBuilder.build());
        ON_CALL(_engine.resourceModule().twoDas(), get("genericdoors")).WillByDefault(Return(_genericDoors));
        ON_CALL(_engine.sceneModule().graphs(), get(_)).WillByDefault(ReturnRef(_sceneGraph));
        ON_CALL(_sceneGraph, testElevation(_, _))
            .WillByDefault(Invoke([](const glm::vec3 &position, scene::Collision &collision) {
                collision.intersection = glm::vec3(position.x, position.y, 0.0f);
                collision.user = nullptr;
                return true;
            }));
        EXPECT_CALL(_engine.resourceModule().scripts(), get(_))
            .Times(AnyNumber())
            .WillRepeatedly(Return(std::shared_ptr<script::ScriptProgram>()));
        _area = _game->newArea();
        TestGameModule::setActiveModuleArea(*_game, _area);
    }

    std::shared_ptr<script::ScriptProgram> script(const std::string &resRef, const std::string &source) {
        auto program = compileNssRoundTrip(resRef, source, *_routines);
        EXPECT_CALL(_engine.resourceModule().scripts(), get(resRef))
            .Times(AnyNumber())
            .WillRepeatedly(Return(program));
        return program;
    }

    std::shared_ptr<Creature> addCreature(const std::string &tag) {
        auto creature = _game->newCreature();
        creature->setTag(tag);
        creature->setCurrentHitPoints(10);
        _area->add(creature);
        return creature;
    }

    TestEngine _engine;
    StubConsole _console;
    NiceMock<scene::MockSceneGraph> _sceneGraph;
    std::unique_ptr<Game> _game;
    std::unique_ptr<Routines> _routines;
    std::unique_ptr<Classes> _classes;
    std::map<ClassType, std::shared_ptr<CreatureClass>> _madeClasses;
    std::shared_ptr<Layout> _layout;
    std::shared_ptr<TwoDA> _genericDoors;
    std::shared_ptr<Area> _area;
};

} // namespace

TEST_F(NoStoryTest, script_runner_blocks_story_scripts_and_allows_mechanics_and_nested_combat_scripts) {
    auto actor = addCreature("tester");
    script("story_sc",
           "void main() {\n"
           "    SetGlobalNumber(\"story_ran\", GetGlobalNumber(\"story_ran\") + 1);\n"
           "}\n");
    script("k_sp1_child",
           "void main() {\n"
           "    SetGlobalNumber(\"child_ran\", 1);\n"
           "}\n");
    script("tar_quest_cutscene",
           "void main() {\n"
           "    SetGlobalNumber(\"quest_leaked\", 99);\n"
           "}\n");
    script("k_sp1_mech",
           "void main() {\n"
           "    SetGlobalNumber(\"mech_ran\", 1);\n"
           "    ExecuteScript(\"k_sp1_child\", OBJECT_SELF, 0);\n"
           "    ExecuteScript(\"tar_quest_cutscene\", OBJECT_SELF, 0);\n"
           "}\n");
    script("k2:k_inc_helper",
           "void main() {\n"
           "    SetGlobalNumber(\"k2_helper_ran\", 1);\n"
           "}\n");

    // Allowlist unit checks (including K2 prefix normalization).
    EXPECT_TRUE(ScriptRunner::isAllowedNestedMechanicsScript("k_sp1_force"));
    EXPECT_TRUE(ScriptRunner::isAllowedNestedMechanicsScript("k2:k_inc_helper"));
    EXPECT_TRUE(ScriptRunner::isAllowedNestedMechanicsScript("k_sup_power"));
    EXPECT_TRUE(ScriptRunner::isAllowedNestedMechanicsScript("k_ai_master"));
    EXPECT_TRUE(ScriptRunner::isAllowedNestedMechanicsScript("k_def_attack01"));
    EXPECT_TRUE(ScriptRunner::isAllowedNestedMechanicsScript("k_act_use"));
    EXPECT_FALSE(ScriptRunner::isAllowedNestedMechanicsScript("tar_quest01"));
    EXPECT_FALSE(ScriptRunner::isAllowedNestedMechanicsScript("k2:a_cutscene"));
    EXPECT_FALSE(ScriptRunner::isAllowedNestedMechanicsScript(""));

    // Negative control: normal mode (noStory = false) runs story script cleanly.
    auto &runner = _game->scriptRunner();
    runner.setNoStoryMode(false);
    runner.resetSuppressedStoryEvents();
    runner.run("story_sc", actor->id());
    EXPECT_EQ(1, _game->getGlobalNumber("story_ran"));
    EXPECT_EQ(0u, runner.suppressedStoryEvents());

    // Positive control: noStory = true blocks story script, runs mechanics + nested mechanics,
    // and blocks nested story script inside ExecuteScript.
    runner.setNoStoryMode(true);
    EXPECT_EQ(-1, runner.run("story_sc", actor->id()));
    EXPECT_EQ(1, _game->getGlobalNumber("story_ran"));
    EXPECT_EQ(1u, runner.suppressedStoryEvents());

    runner.run("k_sp1_mech", actor->id(), ScriptRunPolicy::Mechanics);
    EXPECT_EQ(1, _game->getGlobalNumber("mech_ran"));
    EXPECT_EQ(1, _game->getGlobalNumber("child_ran"));
    EXPECT_EQ(0, _game->getGlobalNumber("quest_leaked"));
    EXPECT_EQ(2u, runner.suppressedStoryEvents());

    runner.run("k2:k_inc_helper", actor->id(), ScriptRunPolicy::Mechanics);
    EXPECT_EQ(1, _game->getGlobalNumber("k2_helper_ran"));
    EXPECT_EQ(2u, runner.suppressedStoryEvents());
}

TEST_F(NoStoryTest, deferred_docommand_and_saved_continuation_honor_mechanics_origin) {
    _game->openInGame();
    auto actor = addCreature("caster");
    script("do_story",
           "void main() {\n"
           "    ActionDoCommand(SetGlobalNumber(\"do_story_ran\", 1));\n"
           "}\n");
    script("do_mech",
           "void main() {\n"
           "    ActionDoCommand(SetGlobalNumber(\"do_mech_ran\", 1));\n"
           "}\n");
    auto contProg = script("cont_prog",
                           "int StartingConditional() {\n"
                           "    SetGlobalNumber(\"cont_ran\", GetGlobalNumber(\"cont_ran\") + 1);\n"
                           "    return 7;\n"
                           "}\n");

    auto &runner = _game->scriptRunner();
    runner.setNoStoryMode(false);
    runner.resetSuppressedStoryEvents();
    runner.run("do_story", actor->id(), ScriptRunPolicy::Story);
    ASSERT_EQ(1u, actor->actions().size());
    auto storyAction = actor->actions().front();

    runner.setNoStoryMode(true);
    runner.run("do_mech", actor->id(), ScriptRunPolicy::Mechanics);
    ASSERT_EQ(2u, actor->actions().size());
    auto mechAction = actor->actions().back();

    // Deferred story DoCommandAction must be suppressed under noStory; mechanics one must run.
    storyAction->execute(storyAction, *actor, 0.0f);
    EXPECT_EQ(0, _game->getGlobalNumber("do_story_ran"));
    EXPECT_EQ(1u, runner.suppressedStoryEvents());

    mechAction->execute(mechAction, *actor, 0.0f);
    EXPECT_EQ(1, _game->getGlobalNumber("do_mech_ran"));
    EXPECT_EQ(1u, runner.suppressedStoryEvents());

    // SavedScriptContinuation::fromRuntime honors MechanicsScope.
    auto storyState = std::make_shared<script::ExecutionState>();
    storyState->program = contProg;
    storyState->insOffset = contProg->instructions().front().offset;
    auto storyCont = SavedScriptContinuation::fromRuntime(storyState, "cont_story", *_game);
    EXPECT_FALSE(storyCont->isMechanicsOrigin());
    EXPECT_EQ(-1, runner.run(*storyCont, *_game, uint32_t {0}));
    EXPECT_EQ(0, _game->getGlobalNumber("cont_ran"));
    EXPECT_EQ(2u, runner.suppressedStoryEvents());

    std::shared_ptr<SavedScriptContinuation> mechCont;
    {
        ScriptRunner::MechanicsScope scope(runner);
        auto mechState = std::make_shared<script::ExecutionState>();
        mechState->program = contProg;
        mechState->insOffset = contProg->instructions().front().offset;
        mechCont = SavedScriptContinuation::fromRuntime(mechState, "cont_mech", *_game);
    }
    ASSERT_TRUE(mechCont->isMechanicsOrigin());
    EXPECT_EQ(7, runner.run(*mechCont, *_game, uint32_t {0}));
    EXPECT_EQ(1, _game->getGlobalNumber("cont_ran"));
    EXPECT_EQ(2u, runner.suppressedStoryEvents());
}

TEST_F(NoStoryTest, area_load_git_filters_story_triggers_encounters_and_unseals_plot_doors) {
    auto are = Gff::Builder().type(0xffffffff).build();
    auto git = buildSandboxTestGit();

    // 1. Positive control: host CoopSession with noStory=true filters during Area::load.
    auto [hostTr, clientTr] = net::createLoopbackPair();
    CoopConfig cfg;
    cfg.role = CoopRole::Host;
    cfg.mode = "free";
    cfg.noStory = true;
    cfg.build = "build-ns-area";
    cfg.k1 = {true, 1, 2, 3};
    auto host = std::make_shared<CoopSession>(*_game, cfg, std::move(hostTr));
    _game->setCoopSession(host);

    auto areaNoStory = _game->newArea();
    TestGameModule::setActiveModuleArea(*_game, areaNoStory);
    areaNoStory->load("test_nostory", *are, *git, SerializedIdentityContext::templateResource("test_nostory"));

    EXPECT_EQ(1u, areaNoStory->sandboxFilteredTriggers());
    EXPECT_EQ(1u, areaNoStory->sandboxFilteredEncounters());
    EXPECT_EQ(1u, areaNoStory->sandboxUnsealedDoors());

    EXPECT_TRUE(areaNoStory->getObjectsByType(ObjectType::Encounter).empty());
    EXPECT_EQ(nullptr, areaNoStory->getObjectByTag("story_tr"));

    const auto &keptTriggers = areaNoStory->getObjectsByType(ObjectType::Trigger);
    EXPECT_EQ(2u, keptTriggers.size());
    auto exitTr = std::dynamic_pointer_cast<Trigger>(areaNoStory->getObjectByTag("trg_exit"));
    auto ebonTr = std::dynamic_pointer_cast<Trigger>(areaNoStory->getObjectByTag("ebn12_ebonexit"));
    ASSERT_NE(nullptr, exitTr);
    ASSERT_NE(nullptr, ebonTr);
    EXPECT_FALSE(exitTr->hasClickScript());
    EXPECT_FALSE(exitTr->isTrap());
    EXPECT_FALSE(ebonTr->hasClickScript());

    auto plotDoor = std::dynamic_pointer_cast<Door>(areaNoStory->getObjectByTag("plot_door"));
    auto staticDoor = std::dynamic_pointer_cast<Door>(areaNoStory->getObjectByTag("static_door"));
    ASSERT_NE(nullptr, plotDoor);
    ASSERT_NE(nullptr, staticDoor);
    EXPECT_FALSE(plotDoor->isLocked()) << "plot non-static door must unseal in noStory";
    EXPECT_TRUE(staticDoor->isLocked()) << "static locked door must stay locked";

    // 2. Negative control: normal mode (noStory=false) keeps triggers, encounters, and locks untouched.
    _game->setCoopSession(nullptr);
    CoopConfig normalCfg;
    normalCfg.role = CoopRole::Host;
    normalCfg.mode = "story";
    normalCfg.noStory = false;
    normalCfg.dedicated = false;
    normalCfg.build = "build-story-area";
    normalCfg.k1 = {true, 1, 2, 3};
    auto [hostTr2, clientTr2] = net::createLoopbackPair();
    auto normalHost = std::make_shared<CoopSession>(*_game, normalCfg, std::move(hostTr2));
    _game->setCoopSession(normalHost);

    auto areaStory = _game->newArea();
    TestGameModule::setActiveModuleArea(*_game, areaStory);
    areaStory->load("test_story", *are, *git, SerializedIdentityContext::templateResource("test_story"));

    EXPECT_EQ(0u, areaStory->sandboxFilteredTriggers());
    EXPECT_EQ(0u, areaStory->sandboxFilteredEncounters());
    EXPECT_EQ(0u, areaStory->sandboxUnsealedDoors());
    EXPECT_EQ(3u, areaStory->getObjectsByType(ObjectType::Trigger).size());
    EXPECT_EQ(1u, areaStory->getObjectsByType(ObjectType::Encounter).size());
    auto normalPlotDoor = std::dynamic_pointer_cast<Door>(areaStory->getObjectByTag("plot_door"));
    ASSERT_NE(nullptr, normalPlotDoor);
    EXPECT_TRUE(normalPlotDoor->isLocked());
    auto normalExitTr = std::dynamic_pointer_cast<Trigger>(areaStory->getObjectByTag("trg_exit"));
    ASSERT_NE(nullptr, normalExitTr);
    EXPECT_TRUE(normalExitTr->hasClickScript());
    EXPECT_TRUE(normalExitTr->isTrap());

    // 3. Retroactive purgeSandboxStoryObjects() cleans pre-loaded areas and is idempotent.
    areaStory->purgeSandboxStoryObjects();
    EXPECT_EQ(1u, areaStory->sandboxFilteredTriggers());
    EXPECT_EQ(1u, areaStory->sandboxFilteredEncounters());
    EXPECT_EQ(1u, areaStory->sandboxUnsealedDoors());
    EXPECT_EQ(2u, areaStory->getObjectsByType(ObjectType::Trigger).size());
    EXPECT_TRUE(areaStory->getObjectsByType(ObjectType::Encounter).empty());
    EXPECT_FALSE(normalPlotDoor->isLocked());
    EXPECT_FALSE(normalExitTr->hasClickScript());
    EXPECT_FALSE(normalExitTr->isTrap());

    areaStory->purgeSandboxStoryObjects();
    EXPECT_EQ(1u, areaStory->sandboxFilteredTriggers());
    EXPECT_EQ(1u, areaStory->sandboxFilteredEncounters());
    EXPECT_EQ(1u, areaStory->sandboxUnsealedDoors());

    _game->setCoopSession(nullptr);
}

TEST_F(NoStoryTest, linked_plot_transition_door_unseals_under_nostory_and_stays_locked_in_story) {
    auto linkedPlotDoor = Gff::Builder()
                              .type(8)
                              .field(Gff::Field::newCExoString("Tag", "k33b_dor_academy"))
                              .field(Gff::Field::newByte("OpenState", 0))
                              .field(Gff::Field::newByte("Locked", 1))
                              .field(Gff::Field::newByte("Plot", 1))
                              .field(Gff::Field::newByte("Static", 0))
                              .field(Gff::Field::newByte("KeyRequired", 1))
                              .field(Gff::Field::newByte("LinkedToFlags", 1))
                              .field(Gff::Field::newCExoString("LinkedTo", "from_academy"))
                              .field(Gff::Field::newResRef("LinkedToModule", "korr_m33ab"))
                              .build();
    auto linkedStaticDoor = Gff::Builder()
                                .type(8)
                                .field(Gff::Field::newCExoString("Tag", "linked_static"))
                                .field(Gff::Field::newByte("OpenState", 0))
                                .field(Gff::Field::newByte("Locked", 1))
                                .field(Gff::Field::newByte("Plot", 1))
                                .field(Gff::Field::newByte("Static", 1))
                                .field(Gff::Field::newByte("LinkedToFlags", 1))
                                .field(Gff::Field::newCExoString("LinkedTo", "from_static"))
                                .field(Gff::Field::newResRef("LinkedToModule", "korr_m33ab"))
                                .build();
    auto are = Gff::Builder().type(0xffffffff).build();
    auto git = Gff::Builder()
                   .type(0xffffffff)
                   .field(Gff::Field::newList("Creature List", {}))
                   .field(Gff::Field::newList("Door List", {linkedPlotDoor, linkedStaticDoor}))
                   .field(Gff::Field::newList("Placeable List", {}))
                   .field(Gff::Field::newList("TriggerList", {}))
                   .field(Gff::Field::newList("Encounter List", {}))
                   .field(Gff::Field::newList("StoreList", {}))
                   .field(Gff::Field::newList("WaypointList", {}))
                   .field(Gff::Field::newList("SoundList", {}))
                   .field(Gff::Field::newList("List", {}))
                   .build();

    // 1. Positive control: host CoopSession with noStory=true unseals non-static linked transition doors.
    auto [hostTr, clientTr] = net::createLoopbackPair();
    CoopConfig cfg;
    cfg.role = CoopRole::Host;
    cfg.mode = "free";
    cfg.noStory = true;
    cfg.build = "build-ns-linked-door";
    cfg.k1 = {true, 1, 2, 3};
    auto host = std::make_shared<CoopSession>(*_game, cfg, std::move(hostTr));
    _game->setCoopSession(host);

    auto areaNoStory = _game->newArea();
    TestGameModule::setActiveModuleArea(*_game, areaNoStory);
    areaNoStory->load("test_linked_ns", *are, *git, SerializedIdentityContext::templateResource("test_linked_ns"));

    EXPECT_EQ(1u, areaNoStory->sandboxUnsealedDoors());
    auto acadDoor = std::dynamic_pointer_cast<Door>(areaNoStory->getObjectByTag("k33b_dor_academy"));
    auto staticDoor = std::dynamic_pointer_cast<Door>(areaNoStory->getObjectByTag("linked_static"));
    ASSERT_NE(nullptr, acadDoor);
    ASSERT_NE(nullptr, staticDoor);
    EXPECT_EQ("korr_m33ab", acadDoor->linkedToModule());
    EXPECT_FALSE(acadDoor->isLocked()) << "non-static linked plot transition door must unseal under --coop-no-story";
    EXPECT_TRUE(staticDoor->isLocked()) << "static linked door must remain locked";

    // 2. Negative control: normal mode (noStory=false) keeps linked transition door locked until retroactive purge.
    _game->setCoopSession(nullptr);
    CoopConfig storyCfg;
    storyCfg.role = CoopRole::Host;
    storyCfg.mode = "story";
    storyCfg.noStory = false;
    storyCfg.build = "build-story-linked-door";
    storyCfg.k1 = {true, 1, 2, 3};
    auto [hostTr2, clientTr2] = net::createLoopbackPair();
    auto storyHost = std::make_shared<CoopSession>(*_game, storyCfg, std::move(hostTr2));
    _game->setCoopSession(storyHost);

    auto areaStory = _game->newArea();
    TestGameModule::setActiveModuleArea(*_game, areaStory);
    areaStory->load("test_linked_story", *are, *git, SerializedIdentityContext::templateResource("test_linked_story"));
    auto storyDoor = std::dynamic_pointer_cast<Door>(areaStory->getObjectByTag("k33b_dor_academy"));
    ASSERT_NE(nullptr, storyDoor);
    EXPECT_TRUE(storyDoor->isLocked());
    EXPECT_EQ(0u, areaStory->sandboxUnsealedDoors());

    areaStory->purgeSandboxStoryObjects();
    EXPECT_EQ(1u, areaStory->sandboxUnsealedDoors());
    EXPECT_FALSE(storyDoor->isLocked());

    _game->setCoopSession(nullptr);
}

TEST_F(NoStoryTest, linked_transition_door_with_onopen_becomes_area_exit_under_nostory) {
    auto linkedOnOpenDoor = Gff::Builder()
                                .type(8)
                                .field(Gff::Field::newCExoString("Tag", "man26aa_door05"))
                                .field(Gff::Field::newByte("OpenState", 0))
                                .field(Gff::Field::newByte("Locked", 0))
                                .field(Gff::Field::newByte("Static", 0))
                                .field(Gff::Field::newByte("LinkedToFlags", 2))
                                .field(Gff::Field::newCExoString("LinkedTo", "from26a"))
                                .field(Gff::Field::newResRef("LinkedToModule", "manm26ac"))
                                .field(Gff::Field::newResRef("OnOpen", "k_pman_door04"))
                                .build();
    auto staticLinkedOnOpenDoor = Gff::Builder()
                                      .type(8)
                                      .field(Gff::Field::newCExoString("Tag", "static_onopen"))
                                      .field(Gff::Field::newByte("OpenState", 0))
                                      .field(Gff::Field::newByte("Locked", 0))
                                      .field(Gff::Field::newByte("Static", 1))
                                      .field(Gff::Field::newByte("LinkedToFlags", 2))
                                      .field(Gff::Field::newCExoString("LinkedTo", "from_static"))
                                      .field(Gff::Field::newResRef("LinkedToModule", "manm26ac"))
                                      .field(Gff::Field::newResRef("OnOpen", "k_pman_door04"))
                                      .build();
    auto are = Gff::Builder().type(0xffffffff).build();
    auto git = Gff::Builder()
                   .type(0xffffffff)
                   .field(Gff::Field::newList("Creature List", {}))
                   .field(Gff::Field::newList("Door List", {linkedOnOpenDoor, staticLinkedOnOpenDoor}))
                   .field(Gff::Field::newList("Placeable List", {}))
                   .field(Gff::Field::newList("TriggerList", {}))
                   .field(Gff::Field::newList("Encounter List", {}))
                   .field(Gff::Field::newList("StoreList", {}))
                   .field(Gff::Field::newList("WaypointList", {}))
                   .field(Gff::Field::newList("SoundList", {}))
                   .field(Gff::Field::newList("List", {}))
                   .build();

    // 1. Positive control: noStory=true strips OnOpen on non-static linked door so it becomes an AreaExit.
    auto [hostTr, clientTr] = net::createLoopbackPair();
    CoopConfig cfg;
    cfg.role = CoopRole::Host;
    cfg.mode = "free";
    cfg.noStory = true;
    cfg.build = "build-ns-onopen-door";
    cfg.k1 = {true, 1, 2, 3};
    auto host = std::make_shared<CoopSession>(*_game, cfg, std::move(hostTr));
    _game->setCoopSession(host);

    auto areaNoStory = _game->newArea();
    TestGameModule::setActiveModuleArea(*_game, areaNoStory);
    areaNoStory->load("test_linked_onopen_ns", *are, *git, SerializedIdentityContext::templateResource("test_linked_onopen_ns"));

    EXPECT_EQ(0u, areaNoStory->sandboxUnsealedDoors());
    auto manaanDoor = std::dynamic_pointer_cast<Door>(areaNoStory->getObjectByTag("man26aa_door05"));
    auto staticDoor = std::dynamic_pointer_cast<Door>(areaNoStory->getObjectByTag("static_onopen"));
    ASSERT_NE(nullptr, manaanDoor);
    ASSERT_NE(nullptr, staticDoor);
    EXPECT_EQ("manm26ac", manaanDoor->linkedToModule());
    EXPECT_TRUE(manaanDoor->getOnOpen().empty());
    EXPECT_TRUE(manaanDoor->isAreaExit()) << "non-static linked door with OnOpen must become an area exit under --coop-no-story";
    EXPECT_EQ("k_pman_door04", staticDoor->getOnOpen());
    EXPECT_FALSE(staticDoor->isAreaExit());

    // 2. Negative control: normal mode (noStory=false) keeps OnOpen intact until retroactive purge.
    _game->setCoopSession(nullptr);
    CoopConfig storyCfg;
    storyCfg.role = CoopRole::Host;
    storyCfg.mode = "story";
    storyCfg.noStory = false;
    storyCfg.build = "build-story-onopen-door";
    storyCfg.k1 = {true, 1, 2, 3};
    auto [hostTr2, clientTr2] = net::createLoopbackPair();
    auto storyHost = std::make_shared<CoopSession>(*_game, storyCfg, std::move(hostTr2));
    _game->setCoopSession(storyHost);

    auto areaStory = _game->newArea();
    TestGameModule::setActiveModuleArea(*_game, areaStory);
    areaStory->load("test_linked_onopen_story", *are, *git, SerializedIdentityContext::templateResource("test_linked_onopen_story"));
    auto storyDoor = std::dynamic_pointer_cast<Door>(areaStory->getObjectByTag("man26aa_door05"));
    ASSERT_NE(nullptr, storyDoor);
    EXPECT_EQ("k_pman_door04", storyDoor->getOnOpen());
    EXPECT_FALSE(storyDoor->isAreaExit());

    areaStory->purgeSandboxStoryObjects();
    EXPECT_EQ(0u, areaStory->sandboxUnsealedDoors());
    EXPECT_TRUE(storyDoor->getOnOpen().empty());
    EXPECT_TRUE(storyDoor->isAreaExit());

    areaStory->purgeSandboxStoryObjects();
    EXPECT_EQ(0u, areaStory->sandboxUnsealedDoors());
    EXPECT_TRUE(storyDoor->isAreaExit());

    _game->setCoopSession(nullptr);
}

TEST_F(NoStoryTest, runtime_seals_suppress_spell_cast_at_sync_client_flags_and_avoid_terminal_wedge) {
    // 1. ScriptEventQueue::dispatch SpellCastAt seal + negative check.
    auto victim = addCreature("victim");
    script("spell_cb",
           "void main() {\n"
           "    SetGlobalNumber(\"spell_cb_ran\", GetGlobalNumber(\"spell_cb_ran\") + 1);\n"
           "}\n");
    victim->setOnSpellAt("spell_cb");
    Event spellEv(0);
    spellEv.setKind(EventKind::SpellCastAt);

    // Without noStory session: SpellCastAt runs the script.
    ScriptEventQueue::dispatch(*_game, *victim, 0, spellEv);
    EXPECT_EQ(1, _game->getGlobalNumber("spell_cb_ran"));

    // With noStory host: SpellCastAt is blocked before dispatch and counted.
    auto [hostTr, clientTr] = net::createLoopbackPair();
    CoopConfig hostCfg;
    hostCfg.role = CoopRole::Host;
    hostCfg.mode = "free";
    hostCfg.dedicated = true;
    hostCfg.noPause = true;
    hostCfg.noStory = true;
    hostCfg.askToJoin = false;
    hostCfg.maxClients = 4;
    hostCfg.build = "build-ns-net";
    hostCfg.k1 = {true, 1, 2, 3};

    auto dummy = addCreature("dummy_host");
    _game->party().addMember(kNpcPlayer, dummy);
    _game->party().setPlayer(dummy);
    auto npc = addCreature("vanilla_npc");
    npc->setConversation("vanilla_dlg");
    npc->setPosition(glm::vec3(1.0f, 0.0f, 0.0f));
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGame));

    auto host = std::make_shared<CoopSession>(*_game, hostCfg, std::move(hostTr));
    _game->setCoopSession(host);
    _game->scriptRunner().resetSuppressedStoryEvents();

    ScriptEventQueue::dispatch(*_game, *victim, 0, spellEv);
    EXPECT_EQ(1, _game->getGlobalNumber("spell_cb_ran"));
    EXPECT_EQ(1u, _game->scriptRunner().suppressedStoryEvents());

    // 2. Client CoopSession honors NoticeKind::SessionFlags (noStory=1) and exposes telemetry.
    StubConsole clientConsole;
    auto clientGame = std::make_unique<Game>(
        GameID::KotOR,
        std::filesystem::path {},
        _engine.options(),
        _engine.services(),
        clientConsole);
    clientGame->initLocalServices();
    CoopConfig cliCfg;
    cliCfg.role = CoopRole::Client;
    cliCfg.mode = "free";
    cliCfg.noStory = false;
    cliCfg.build = "build-ns-net";
    cliCfg.playerName = "SandboxClient";
    cliCfg.k1 = {true, 1, 2, 3};
    auto clientSession = std::make_shared<CoopSession>(*clientGame, cliCfg, std::move(clientTr));
    clientGame->setCoopSession(clientSession);
    ASSERT_FALSE(clientSession->sandboxNoStory());

    for (int i = 0; i < 4; ++i) {
        clientSession->pollNetwork();
        host->pollNetwork();
    }
    EXPECT_TRUE(clientSession->sandboxNoStory());
    EXPECT_TRUE(clientGame->scriptRunner().isNoStoryMode());

    auto hostStatus = host->statusJson();
    auto hostDump = host->dumpJson();
    auto clientDump = clientSession->dumpJson();
    EXPECT_TRUE(hostStatus.at("noStoryMode").as_bool());
    EXPECT_TRUE(hostDump.at("noStoryMode").as_bool());
    EXPECT_TRUE(clientDump.at("noStoryMode").as_bool());
    EXPECT_GE(hostStatus.at("suppressedStoryEvents").as_uint64(), 1u);
    EXPECT_TRUE(hostDump.contains("sandboxFilteredTriggers"));
    EXPECT_TRUE(hostDump.contains("sandboxFilteredEncounters"));
    EXPECT_TRUE(hostDump.contains("sandboxUnsealedDoors"));
    EXPECT_TRUE(clientDump.contains("suppressedStoryEvents"));

    clientGame->setCoopSession(nullptr);
    _game->setCoopSession(nullptr);

    // 3. Dedicated host hostDriverConversation suppression avoids wedging terminalControl across 5 clicks.
    auto [hostTr2, rawTr] = net::createLoopbackPair();
    auto host2 = std::make_shared<CoopSession>(*_game, hostCfg, std::move(hostTr2));
    _game->setCoopSession(host2);
    LoopbackRawPeer peer;
    peer.transport = std::move(rawTr);

    host2->pollNetwork();
    peer.poll();

    net::Hello hello;
    hello.build = "build-ns-net";
    hello.mode = "free";
    hello.playerName = "Clicker";
    hello.k1 = {true, 1, 2, 3};
    peer.send(hello);
    host2->pollNetwork();
    peer.poll();

    net::SlotRequest req;
    peer.send(req);
    net::GuestCharacter guest;
    guest.name = "Clicker";
    guest.classes.push_back({static_cast<int16_t>(ClassType::Soldier), 1});
    for (auto &ability : guest.abilities) {
        ability = 12;
    }
    guest.baseHp = 12;
    guest.currentHp = 12;
    guest.items.push_back({"g_a_clothes01", 1, 1});
    peer.send(guest);
    host2->pollNetwork();
    TestGameModule::advanceTick(*_game);
    host2->beforeTick();
    host2->afterTick();
    peer.poll();

    uint32_t guestCreatureId = 0;
    for (const auto &obj : _area->getObjectsByType(ObjectType::Creature)) {
        if (obj && obj->id() != dummy->id() && obj->id() != victim->id() && obj->id() != npc->id()) {
            guestCreatureId = obj->id();
            break;
        }
    }
    ASSERT_NE(0u, guestCreatureId);
    peer.inbox.clear();
    _game->scriptRunner().resetSuppressedStoryEvents();

    for (uint32_t seq = 1; seq <= 5; ++seq) {
        net::Command talk;
        talk.seq = seq;
        talk.type = net::CommandType::UseObject;
        talk.actor = guestCreatureId;
        talk.target = npc->id();
        peer.send(talk);
        host2->pollNetwork();
        TestGameModule::advanceTick(*_game);
        host2->beforeTick();
        host2->afterTick();
        peer.poll();
    }

    auto results = peer.take<net::CommandResult>(net::MessageType::CommandResult);
    ASSERT_EQ(5u, results.size());
    for (const auto &res : results) {
        EXPECT_TRUE(res.accepted);
        EXPECT_EQ(net::CommandReject::None, res.reason);
    }
    for (const auto &nt : peer.take<net::Notice>(net::MessageType::Notice)) {
        EXPECT_NE(net::NoticeKind::TerminalControl, nt.kind);
    }
    EXPECT_GE(_game->scriptRunner().suppressedStoryEvents(), 5u);

    _game->setCoopSession(nullptr);
}

TEST_F(NoStoryTest, sandbox_host_exit_trigger_and_door_never_hijack_shard) {
    ON_CALL(_sceneGraph, newTrigger(_)).WillByDefault(Invoke([this](std::vector<glm::vec3> geometry) {
        return std::make_shared<scene::TriggerSceneNode>(
            std::move(geometry),
            _sceneGraph,
            _engine.services().graphics,
            _engine.services().audio,
            _engine.services().resource);
    }));
    ON_CALL(_sceneGraph, walkableElevationsAt(_)).WillByDefault(Return(std::vector<float> {0.0f}));

    auto [hostTr, rawTr] = net::createLoopbackPair();
    CoopConfig hostCfg;
    hostCfg.role = CoopRole::Host;
    hostCfg.mode = "free";
    hostCfg.dedicated = true;
    hostCfg.noPause = true;
    hostCfg.noStory = true;
    hostCfg.askToJoin = false;
    hostCfg.maxClients = 4;
    hostCfg.build = "build-ns-exit";
    hostCfg.k1 = {true, 1, 2, 3};

    auto dummy = addCreature("dummy_host");
    _game->party().addMember(kNpcPlayer, dummy);
    _game->party().setPlayer(dummy);
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGame));

    auto host = std::make_shared<CoopSession>(*_game, hostCfg, std::move(hostTr));
    _game->setCoopSession(host);
    boost::json::object initOut;
    ASSERT_EQ("", host->hostSandboxOp({"init_host"}, initOut));

    LoopbackRawPeer peer;
    peer.transport = std::move(rawTr);
    host->pollNetwork();
    peer.poll();

    net::Hello hello;
    hello.build = "build-ns-exit";
    hello.mode = "free";
    hello.playerName = "Traveler";
    hello.k1 = {true, 1, 2, 3};
    peer.send(hello);
    host->pollNetwork();
    peer.poll();

    net::SlotRequest req;
    peer.send(req);
    net::GuestCharacter guest;
    guest.name = "Traveler";
    guest.classes.push_back({static_cast<int16_t>(ClassType::Soldier), 1});
    for (auto &ability : guest.abilities) {
        ability = 12;
    }
    guest.baseHp = 12;
    guest.currentHp = 12;
    guest.items.push_back({"g_a_clothes01", 1, 1});
    peer.send(guest);
    host->pollNetwork();
    TestGameModule::advanceTick(*_game);
    host->beforeTick();
    host->afterTick();
    peer.poll();

    std::shared_ptr<Creature> guestCreature;
    for (const auto &obj : _area->getObjectsByType(ObjectType::Creature)) {
        if (obj && obj->id() != dummy->id()) {
            guestCreature = std::dynamic_pointer_cast<Creature>(obj);
            break;
        }
    }
    ASSERT_NE(nullptr, guestCreature);
    guestCreature->setPosition(glm::vec3(2.0f, 2.0f, 0.0f));
    peer.inbox.clear();

    // 1. Transition trigger stripped of story OnClick (dan13_tom12aa -> ebo_m12aa) covering the guest:
    // hostCheckClientExits() must queue module_transition and never start a ReadyCheck or schedule module load.
    auto p1 = Gff::Builder().field(Gff::Field::newFloat("PointX", 0.0f)).field(Gff::Field::newFloat("PointY", 0.0f)).field(Gff::Field::newFloat("PointZ", 0.0f)).build();
    auto p2 = Gff::Builder().field(Gff::Field::newFloat("PointX", 4.0f)).field(Gff::Field::newFloat("PointY", 0.0f)).field(Gff::Field::newFloat("PointZ", 0.0f)).build();
    auto p3 = Gff::Builder().field(Gff::Field::newFloat("PointX", 4.0f)).field(Gff::Field::newFloat("PointY", 4.0f)).field(Gff::Field::newFloat("PointZ", 0.0f)).build();
    auto p4 = Gff::Builder().field(Gff::Field::newFloat("PointX", 0.0f)).field(Gff::Field::newFloat("PointY", 4.0f)).field(Gff::Field::newFloat("PointZ", 0.0f)).build();
    auto triggerGff = Gff::Builder()
                          .type(1)
                          .field(Gff::Field::newCExoString("Tag", "dan13_tom12aa"))
                          .field(Gff::Field::newResRef("LinkedToModule", "ebo_m12aa"))
                          .field(Gff::Field::newResRef("OnClick", "k_pdan_ebonhawk"))
                          .field(Gff::Field::newInt("Type", 2))
                          .field(Gff::Field::newFloat("XPosition", 0.0f))
                          .field(Gff::Field::newFloat("YPosition", 0.0f))
                          .field(Gff::Field::newFloat("ZPosition", 0.0f))
                          .field(Gff::Field::newList("Geometry", {p1, p2, p3, p4}))
                          .build();
    auto ebonTrig = _game->newTrigger();
    ebonTrig->deserialize(*triggerGff, SerializedIdentityContext {});
    ebonTrig->stripStoryScriptsForSandbox();
    _area->add(ebonTrig);
    ASSERT_FALSE(ebonTrig->hasClickScript());
    ASSERT_TRUE(ebonTrig->isIn(guestCreature->position()));

    for (int i = 0; i < 3; ++i) {
        host->pollNetwork();
        TestGameModule::advanceTick(*_game);
        host->beforeTick();
        host->afterTick();
        peer.poll();
    }

    EXPECT_TRUE(peer.take<net::ReadyCheck>(net::MessageType::ReadyCheck).empty());
    EXPECT_TRUE(TestGameModule::scheduledTransition(*_game).first.empty());
    EXPECT_TRUE(guestCreature->isRuntimeLive());
    EXPECT_NE(nullptr, _game->getObjectById<Creature>(guestCreature->id()));

    boost::json::object pollOut;
    ASSERT_EQ("", host->hostSandboxOp({"interact_poll"}, pollOut));
    const auto &trigEvents = pollOut.at("events").as_array();
    ASSERT_EQ(1u, trigEvents.size());
    EXPECT_EQ("Traveler", std::string(trigEvents[0].as_object().at("player").as_string()));
    EXPECT_EQ("module_transition", std::string(trigEvents[0].as_object().at("role").as_string()));
    EXPECT_EQ("ebo_m12aa", std::string(trigEvents[0].as_object().at("tag").as_string()));

    _game->setCoopSession(nullptr);

    // 2. Separate dedicated sandbox host session: guest opening a linked transition door
    // (CommandType::OpenDoor -> CoopUse::Transition) must enqueue module_transition
    // and never start a ReadyCheck or schedule module load.
    auto [hostTr2, rawTr2] = net::createLoopbackPair();
    auto host2 = std::make_shared<CoopSession>(*_game, hostCfg, std::move(hostTr2));
    _game->setCoopSession(host2);
    boost::json::object initOut2;
    ASSERT_EQ("", host2->hostSandboxOp({"init_host"}, initOut2));

    LoopbackRawPeer peer2;
    peer2.transport = std::move(rawTr2);
    host2->pollNetwork();
    peer2.poll();

    net::Hello hello2;
    hello2.build = "build-ns-exit";
    hello2.mode = "free";
    hello2.playerName = "DoorOpener";
    hello2.k1 = {true, 1, 2, 3};
    peer2.send(hello2);
    host2->pollNetwork();
    peer2.poll();

    net::SlotRequest req2;
    peer2.send(req2);
    net::GuestCharacter guest2;
    guest2.name = "DoorOpener";
    guest2.classes.push_back({static_cast<int16_t>(ClassType::Soldier), 1});
    for (auto &ability : guest2.abilities) {
        ability = 12;
    }
    guest2.baseHp = 12;
    guest2.currentHp = 12;
    guest2.items.push_back({"g_a_clothes01", 1, 1});
    peer2.send(guest2);
    host2->pollNetwork();
    TestGameModule::advanceTick(*_game);
    host2->beforeTick();
    host2->afterTick();
    peer2.poll();

    std::shared_ptr<Creature> doorGuest;
    for (const auto &obj : _area->getObjectsByType(ObjectType::Creature)) {
        if (obj && obj->id() != dummy->id() && obj->id() != guestCreature->id()) {
            doorGuest = std::dynamic_pointer_cast<Creature>(obj);
            break;
        }
    }
    ASSERT_NE(nullptr, doorGuest);
    doorGuest->setPosition(glm::vec3(-4.0f, -4.0f, 0.0f));
    peer2.inbox.clear();

    auto door = _game->newDoor();
    door->setPosition(doorGuest->position());
    TestGameModule::setDoorLink(*door, "tar_m03aa", "from_dock");
    _area->add(door);
    _game->setInstantDoorTransitions(true);

    net::Command openDoor;
    openDoor.seq = 1;
    openDoor.type = net::CommandType::OpenDoor;
    openDoor.actor = doorGuest->id();
    openDoor.target = door->id();
    peer2.send(openDoor);

    host2->pollNetwork();
    TestGameModule::advanceTick(*_game);
    host2->beforeTick();
    host2->afterTick();
    peer2.poll();

    EXPECT_TRUE(peer2.take<net::ReadyCheck>(net::MessageType::ReadyCheck).empty());
    EXPECT_TRUE(TestGameModule::scheduledTransition(*_game).first.empty());
    EXPECT_TRUE(doorGuest->isRuntimeLive());

    boost::json::object pollOut2;
    ASSERT_EQ("", host2->hostSandboxOp({"interact_poll"}, pollOut2));
    const auto &doorEvents = pollOut2.at("events").as_array();
    ASSERT_EQ(1u, doorEvents.size());
    EXPECT_EQ("DoorOpener", std::string(doorEvents[0].as_object().at("player").as_string()));
    EXPECT_EQ("module_transition", std::string(doorEvents[0].as_object().at("role").as_string()));
    EXPECT_EQ("tar_m03aa", std::string(doorEvents[0].as_object().at("tag").as_string()));
    EXPECT_EQ("from_dock", std::string(doorEvents[0].as_object().at("action").as_string()));

    _game->setCoopSession(nullptr);
}
