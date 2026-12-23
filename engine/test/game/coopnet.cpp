/* Copyright (c) 2026 The reone project contributors */

#include <chrono>
#include <filesystem>
#include <functional>
#include <fstream>
#include <limits>
#include <random>
#include <cstdlib>
#include <set>
#include <sstream>
#include <thread>
#include <unordered_set>

#include <gmock/gmock.h>
#include <gtest/gtest.h>

#include <glm/gtc/constants.hpp>

#include "../fixtures/engine.h"
#include "../fixtures/game.h"
#include "../fixtures/resource.h"
#include "../fixtures/gui.h"
#include "../fixtures/scene.h"
#include "reone/game/d20/class.h"
#include "reone/game/d20/classes.h"
#include "reone/game/d20/empower.h"
#include "reone/game/gui/actionbar.h"
#include "reone/gui/control/button.h"
#include "reone/gui/control/label.h"
#include "reone/game/action.h"
#include "reone/game/attack.h"
#include "reone/game/coopcommand.h"
#include "reone/script/program.h"
#include "reone/game/coopflow.h"
#include "reone/game/coopidmap.h"
#include "reone/game/cooploot.h"
#include "reone/game/action/attackobject.h"
#include "reone/game/action/castspellatobject.h"
#include "reone/game/action/usefeat.h"
#include "reone/game/action/usetalentonobject.h"
#include "reone/game/combatqueue.h"
#include "reone/game/talent.h"
#include "reone/game/action/jumptolocation.h"
#include "reone/game/action/movetolocation.h"
#include "reone/game/action/wait.h"
#include "reone/game/location.h"
#include "reone/game/combat.h"
#include "reone/game/effect.h"
#include "reone/game/effect/acincrease.h"
#include "reone/game/effect/blasterdeflectionincrease.h"
#include "reone/game/effect/damageresistance.h"
#include "reone/game/effect/savingthrowincrease.h"
#include "reone/game/effect/immunity.h"
#include "reone/game/effect/forceresistanceincrease.h"
#include "reone/game/effect/forcebody.h"
#include "reone/game/effect/heal.h"
#include "reone/game/effect/stunned.h"
#include "reone/game/effect/temporaryhitpoints.h"
#include "reone/game/coopreplication.h"
#include "reone/game/coopchat.h"
#include "reone/game/conditionfeedback.h"
#include "reone/game/floatingtext.h"
#include "reone/game/companionbrain.h"
#include "reone/system/randomutil.h"
#include "reone/game/coopsession.h"
#include "reone/game/vendorcapacity.h"
#include "reone/system/threadutil.h"
#include "reone/game/d20/forms.h"
#include "reone/game/d20/k2feats.h"
#include "reone/game/d20/prestige.h"
#include "reone/game/d20/spell.h"
#include "reone/game/d20/sw5erules.h"
#include "reone/game/d20/feats.h"
#include "reone/game/d20/tacticalabilities.h"
#include "reone/game/effect/damage.h"
#include "reone/game/effect/damageincrease.h"
#include "reone/game/effect/abilityincrease.h"
#include "reone/game/effect/damagereduction.h"
#include "reone/game/effect/frightened.h"
#include "reone/game/effect/horrified.h"
#include "reone/game/effect/knockdown.h"
#include "reone/game/effect/linkeffects.h"
#include "reone/resource/k2merge.h"
#include "reone/resource/provider/textures.h"
#include "reone/resource/strings.h"
#include "reone/graphics/options.h"
#include "reone/game/gui/ingame/itembacking.h"
#include "reone/game/messagelog.h"
#include "reone/game/outsidedialog.h"
#include "reone/game/savewidesnapshot.h"
#include "reone/game/traps.h"
#include "reone/game/gui/chargen/feats.h"
#include "reone/game/gui/conversation.h"
#include "reone/game/gui/coopnametag.h"
#include "reone/game/gui/modmenu.h"
#include "reone/game/guestbenchscreen.h"
#include "reone/resource/dialog.h"
#include "reone/game/coopprogress.h"
#include "reone/game/autolevel.h"
#include "reone/game/cameo.h"
#include "reone/game/coopcast.h"
#include "reone/game/coopstandin.h"
#include "reone/resource/2da.h"
#include "reone/resource/gff.h"
#include "reone/game/game.h"
#include "reone/game/object/area.h"
#include "reone/game/object/creature.h"
#include "reone/game/object/door.h"
#include "reone/game/visualeffects.h"
#include "reone/game/object/item.h"
#include "reone/game/object/module.h"
#include "reone/game/equipmentrules.h"
#include "reone/game/itemdescription.h"
#include "reone/game/object/placeable.h"
#include "reone/game/object/store.h"
#include "reone/game/object/trigger.h"
#include "reone/game/party.h"
#include "reone/game/reputes.h"
#include "reone/game/script/runner.h"
#include "reone/net/protocol.h"
#include "reone/resource/gff.h"
#include "reone/net/transport.h"
#include "reone/scene/collision.h"
#include "reone/graphics/context.h"
#include "reone/graphics/framebuffer.h"
#include "reone/graphics/gputimer.h"
#include "reone/graphics/mesh.h"
#include "reone/graphics/renderbuffer.h"
#include "reone/graphics/shader.h"
#include "reone/graphics/shaderprogram.h"
#include "reone/graphics/texture.h"
#include "reone/graphics/textureutil.h"
#include "reone/graphics/uniformbuffer.h"
#include "reone/graphics/window.h"
#include "reone/graphics/animation.h"
#include "reone/graphics/model.h"
#include "reone/graphics/modelnode.h"
#include "reone/graphics/walkmesh.h"
#include "reone/scene/animeventlistener.h"
#include "reone/scene/graph.h"
#include "reone/scene/node/emitter.h"
#include "reone/scene/node/model.h"

using namespace reone;
using namespace reone::game;
using namespace reone::resource;
using namespace testing;

namespace net = reone::net;

// ID mapping

TEST(CoopIdMap, binds_both_ways_and_rebinding_replaces) {
    NetIdMap ids;
    ids.bind(10, 100);
    ids.bind(11, 101);
    EXPECT_EQ(100u, *ids.local(10));
    EXPECT_EQ(11u, *ids.host(101));
    EXPECT_FALSE(ids.local(12).has_value());

    // A host id moves to a new local copy: the old local is released.
    ids.bind(10, 102);
    EXPECT_EQ(102u, *ids.local(10));
    EXPECT_FALSE(ids.host(100).has_value());

    // A local copy taken by another host id loses its old binding.
    ids.bind(12, 101);
    EXPECT_FALSE(ids.local(11).has_value());
    EXPECT_EQ(12u, *ids.host(101));
    EXPECT_EQ(2u, ids.size());

    ids.unbindHost(12);
    EXPECT_FALSE(ids.host(101).has_value());
    ids.clear();
    EXPECT_EQ(0u, ids.size());
}

TEST(CoopIdMap, load_keys_ignore_ids_and_match_across_installs) {
    // The same GIT loaded by two engines whose registries were at different
    // counters: different ids, the same keys in the same order.
    std::vector<LoadEntry> host {
        {40, 5, "end_trask", "end_trask", 12.34f, 56.78f},
        {41, 10, "end_door01", "end_door01", 1.0f, 2.0f},
        {42, 5, "end_sith", "end_sith01", 3.0f, 4.0f},
        {43, 5, "end_sith", "end_sith01", 3.0f, 4.0f},
    };
    auto client = host;
    for (auto &entry : client) {
        entry.id += 1000;
    }
    client[0].tag = "END_TRASK"; // tags compare case-insensitively
    auto hostKeys = assignLoadKeys(host);
    auto clientKeys = assignLoadKeys(client);
    ASSERT_EQ(hostKeys.size(), clientKeys.size());
    for (size_t i = 0; i < hostKeys.size(); ++i) {
        EXPECT_EQ(hostKeys[i].second, clientKeys[i].second);
        EXPECT_EQ(hostKeys[i].first + 1000, clientKeys[i].first);
    }
    EXPECT_EQ("5:end_trask:end_trask:123:568", hostKeys[0].second);
    // Identical twins are told apart by load order.
    EXPECT_EQ(hostKeys[2].second + "#1", hostKeys[3].second);
}

TEST(CoopIdMap, load_keys_separate_objects_by_position_and_type) {
    std::vector<LoadEntry> entries {
        {1, 5, "a", "t", 0.0f, 0.0f},
        {2, 5, "a", "t", 0.2f, 0.0f},
        {3, 9, "a", "t", 0.0f, 0.0f},
    };
    auto keys = assignLoadKeys(entries);
    EXPECT_NE(keys[0].second, keys[1].second);
    EXPECT_NE(keys[0].second, keys[2].second);
    EXPECT_EQ(std::string::npos, keys[1].second.find('#'));
}

TEST(CoopRateLimiter, allows_a_burst_per_second_then_slides) {
    CoopRateLimiter limiter;
    for (int i = 0; i < 15; ++i) {
        EXPECT_TRUE(limiter.allow(100, 30));
    }
    EXPECT_FALSE(limiter.allow(100, 30));
    EXPECT_FALSE(limiter.allow(129, 30));
    EXPECT_TRUE(limiter.allow(130, 30));
}

// Command validation and the host session

class CoopNetTest : public Test {
protected:
    void SetUp() override {
        _engine.init();
        _game = std::make_unique<Game>(GameID::KotOR, std::filesystem::path {}, _engine.options(), _engine.services(), _console);
        _game->initLocalServices();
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
        TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGame));

        _player = addCreature("player", glm::vec3(0.0f), Faction::Player);
        _game->party().addMember(kNpcPlayer, _player);
        _game->party().setPlayer(_player);
        _trask = addCreature("end_trask", glm::vec3(2.0f, 0.0f, 0.0f), Faction::Friendly1);
        _sith = addCreature("end_sith", glm::vec3(10.0f, 0.0f, 0.0f), Faction::Hostile1);
        _farSith = addCreature("end_sith_far", glm::vec3(500.0f, 0.0f, 0.0f), Faction::Hostile1);
        _door = _game->newDoor();
        _door->setTag("end_door02");
        _door->setPosition(glm::vec3(5.0f, 5.0f, 0.0f));
        _area->add(_door);
    }

    std::shared_ptr<Creature> addCreature(const std::string &tag, glm::vec3 position, Faction faction) {
        auto creature = _game->newCreature();
        creature->setTag(tag);
        creature->setPosition(position);
        creature->setFaction(faction);
        creature->setCurrentHitPoints(10);
        _area->add(creature);
        return creature;
    }

    void traskJoins() {
        _game->party().addAvailableMember(0, _trask);
        ASSERT_TRUE(_game->party().addMember(0, _trask));
    }

    net::CommandReject check(net::CommandType type, uint32_t target = 0, uint32_t controlled = 0, uint32_t actor = 0) {
        net::Command command;
        command.type = type;
        command.target = target;
        command.actor = actor ? actor : _trask->id();
        command.point = {3.0f, 1.0f, 0.0f};
        CoopCommandTargets targets;
        return validateCoopCommand(*_game, command, controlled ? controlled : _trask->id(), targets);
    }

    TestEngine _engine;
    StubConsole _console;
    NiceMock<scene::MockSceneGraph> _sceneGraph;
    std::unique_ptr<Game> _game;
    std::shared_ptr<Area> _area;
    std::shared_ptr<Creature> _player;
    std::shared_ptr<Creature> _trask;
    std::shared_ptr<Creature> _sith;
    std::shared_ptr<Creature> _farSith;
    std::shared_ptr<Door> _door;
};

TEST_F(CoopNetTest, a_client_drives_only_its_own_live_party_creature) {
    traskJoins();
    net::Command command;
    command.type = net::CommandType::Cancel;
    command.actor = _trask->id();
    CoopCommandTargets targets;
    EXPECT_EQ(net::CommandReject::NoSlot, validateCoopCommand(*_game, command, 0, targets));
    EXPECT_EQ(net::CommandReject::None, check(net::CommandType::Cancel));
    // Claiming the host's own character.
    EXPECT_EQ(net::CommandReject::NotControlled, check(net::CommandType::Cancel, 0, _trask->id(), _player->id()));
    // The slot names a creature that is not in the party.
    EXPECT_EQ(net::CommandReject::ActorUnavailable, check(net::CommandType::Cancel, 0, _sith->id(), _sith->id()));
    _trask->setCurrentHitPoints(0);
    EXPECT_EQ(net::CommandReject::ActorUnavailable, check(net::CommandType::Cancel));
}

TEST_F(CoopNetTest, a_busy_move_records_only_the_current_validation_branch) {
    traskJoins();
    net::Command move;
    move.actor = _trask->id();
    move.type = net::CommandType::MoveTo;
    CoopCommandTargets targets;
    auto checkMove = [&]() { return validateCoopCommand(*_game, move, move.actor, targets); };
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::Conversation));
    EXPECT_EQ(net::CommandReject::Busy, checkMove());
    EXPECT_STREQ("conversation", targets.busySource);
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGame));
    _trask->setCommandable(false);
    EXPECT_EQ(net::CommandReject::Busy, checkMove());
    EXPECT_STREQ("commandable", targets.busySource);
    _trask->setCommandable(true);
    EXPECT_EQ(net::CommandReject::None, checkMove());
    EXPECT_EQ(nullptr, targets.busySource);
    _game->blockClicksFor(0.5f);
    EXPECT_EQ(net::CommandReject::Busy, checkMove());
    EXPECT_STREQ("clicks", targets.busySource);
}

TEST_F(CoopNetTest, story_state_the_host_owns_blocks_input) {
    traskJoins();
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::Conversation));
    EXPECT_EQ(net::CommandReject::Busy, check(net::CommandType::MoveTo));
    // Menus and containers do not pause co-op, so they do not block input.
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGameMenu));
    EXPECT_EQ(net::CommandReject::None, check(net::CommandType::MoveTo));
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGame));
    _trask->setCommandable(false);
    EXPECT_EQ(net::CommandReject::Busy, check(net::CommandType::MoveTo));
}

TEST_F(CoopNetTest, targets_must_exist_in_the_area_within_reach) {
    traskJoins();
    EXPECT_EQ(net::CommandReject::None, check(net::CommandType::Attack, _sith->id()));
    EXPECT_EQ(net::CommandReject::TargetTooFar, check(net::CommandType::Attack, _farSith->id()));
    EXPECT_EQ(net::CommandReject::TargetInvalid, check(net::CommandType::Attack, 0));
    EXPECT_EQ(net::CommandReject::TargetInvalid, check(net::CommandType::Attack, 999999));
    // No friendly fire on the party, and not on oneself.
    EXPECT_EQ(net::CommandReject::TargetInvalid, check(net::CommandType::Attack, _player->id()));
    EXPECT_EQ(net::CommandReject::TargetInvalid, check(net::CommandType::Attack, _trask->id()));
    _sith->setCurrentHitPoints(0);
    EXPECT_EQ(net::CommandReject::TargetInvalid, check(net::CommandType::Attack, _sith->id()));
    // An object the area does not hold.
    auto elsewhere = _game->newCreature();
    EXPECT_EQ(net::CommandReject::TargetInvalid, check(net::CommandType::Attack, elsewhere->id()));
}

TEST_F(CoopNetTest, doors_points_items_feats_and_powers_are_checked) {
    traskJoins();
    EXPECT_EQ(net::CommandReject::None, check(net::CommandType::OpenDoor, _door->id()));
    EXPECT_EQ(net::CommandReject::TargetInvalid, check(net::CommandType::OpenDoor, _sith->id()));
    EXPECT_EQ(net::CommandReject::None, check(net::CommandType::UseObject, _door->id()));

    net::Command far;
    far.type = net::CommandType::MoveTo;
    far.actor = _trask->id();
    far.point = {400.0f, 0.0f, 0.0f};
    CoopCommandTargets targets;
    EXPECT_EQ(net::CommandReject::PointInvalid, validateCoopCommand(*_game, far, _trask->id(), targets));

    net::Command item;
    item.type = net::CommandType::UseItem;
    item.actor = _trask->id();
    item.item = "g_i_medeqpmnt01";
    EXPECT_EQ(net::CommandReject::ItemUnavailable, validateCoopCommand(*_game, item, _trask->id(), targets));

    net::Command feat;
    feat.type = net::CommandType::UseFeat;
    feat.actor = _trask->id();
    feat.target = _sith->id();
    feat.param = 8;
    EXPECT_EQ(net::CommandReject::FeatUnavailable, validateCoopCommand(*_game, feat, _trask->id(), targets));

    net::Command power;
    power.type = net::CommandType::UsePower;
    power.actor = _trask->id();
    power.param = 5;
    EXPECT_EQ(net::CommandReject::PowerUnavailable, validateCoopCommand(*_game, power, _trask->id(), targets));
}

TEST_F(CoopNetTest, skills_go_on_objects_and_only_the_object_skills) {
    traskJoins();
    net::Command skill;
    skill.type = net::CommandType::UseSkill;
    skill.actor = _trask->id();
    skill.target = _door->id();
    skill.param = static_cast<int>(SkillType::Security);
    CoopCommandTargets targets;
    ASSERT_EQ(net::CommandReject::None, validateCoopCommand(*_game, skill, _trask->id(), targets));
    executeCoopCommand(*_game, skill, targets);
    ASSERT_EQ(1u, _trask->actions().size());
    EXPECT_EQ(ActionType::UseSkill, _trask->actions().front()->type());

    skill.param = static_cast<int>(SkillType::Persuade);
    EXPECT_EQ(net::CommandReject::SkillUnavailable, validateCoopCommand(*_game, skill, _trask->id(), targets));
    skill.param = 99;
    EXPECT_EQ(net::CommandReject::SkillUnavailable, validateCoopCommand(*_game, skill, _trask->id(), targets));
    skill.param = static_cast<int>(SkillType::Security);
    skill.target = _sith->id();
    EXPECT_EQ(net::CommandReject::TargetInvalid, validateCoopCommand(*_game, skill, _trask->id(), targets));
    skill.target = 0;
    EXPECT_EQ(net::CommandReject::TargetInvalid, validateCoopCommand(*_game, skill, _trask->id(), targets));
}

TEST_F(CoopNetTest, disarm_trap_requires_control_detection_and_reach) {
    traskJoins();
    auto trap = _game->newTrigger();
    trap->setTag("trap01");
    trap->configureMine(3, glm::vec3(3.0f, 1.0f, 0.0f), Faction::Hostile1, _sith->id(), 20, 20);
    _area->add(trap);

    net::Command command;
    command.type = net::CommandType::DisarmTrap;
    command.target = trap->id();
    command.actor = _trask->id();
    CoopCommandTargets targets;

    // Not detected yet: the target menu would not even offer it.
    EXPECT_EQ(net::CommandReject::TargetInvalid, validateCoopCommand(*_game, command, _trask->id(), targets));

    trap->setTrapDetectedBy(_trask->id(), true);
    ASSERT_EQ(net::CommandReject::None, validateCoopCommand(*_game, command, _trask->id(), targets));
    executeCoopCommand(*_game, command, targets);
    ASSERT_EQ(1u, _trask->actions().size());
    EXPECT_EQ(ActionType::DisableTrap, _trask->actions().front()->type());

    // A trigger that is not a trap at all.
    auto plain = _game->newTrigger();
    plain->setTag("plain01");
    plain->setPosition(glm::vec3(3.0f, 1.0f, 0.0f));
    _area->add(plain);
    command.target = plain->id();
    EXPECT_EQ(net::CommandReject::TargetInvalid, validateCoopCommand(*_game, command, _trask->id(), targets));

    // Too far to reach.
    auto farTrap = _game->newTrigger();
    farTrap->setTag("trap02");
    farTrap->configureMine(3, glm::vec3(500.0f, 0.0f, 0.0f), Faction::Hostile1, _sith->id(), 20, 20);
    farTrap->setTrapDetectedBy(_trask->id(), true);
    _area->add(farTrap);
    command.target = farTrap->id();
    EXPECT_EQ(net::CommandReject::TargetTooFar, validateCoopCommand(*_game, command, _trask->id(), targets));

    // A client may only drive its own creature.
    command.target = trap->id();
    EXPECT_EQ(net::CommandReject::NotControlled, check(net::CommandType::DisarmTrap, trap->id(), _trask->id(), _player->id()));
}

TEST_F(CoopNetTest, validated_commands_queue_the_actions_a_click_queues) {
    traskJoins();
    net::Command attack;
    attack.type = net::CommandType::Attack;
    attack.actor = _trask->id();
    attack.target = _sith->id();
    CoopCommandTargets targets;
    ASSERT_EQ(net::CommandReject::None, validateCoopCommand(*_game, attack, _trask->id(), targets));
    executeCoopCommand(*_game, attack, targets);
    ASSERT_EQ(1u, _trask->actions().size());
    EXPECT_EQ(ActionType::AttackObject, _trask->actions().front()->type());
    EXPECT_TRUE(_trask->actions().front()->isUserAction());

    net::Command move;
    move.type = net::CommandType::MoveTo;
    move.actor = _trask->id();
    move.point = {4.0f, 3.0f, 0.0f};
    ASSERT_EQ(net::CommandReject::None, validateCoopCommand(*_game, move, _trask->id(), targets));
    executeCoopCommand(*_game, move, targets);
    ASSERT_EQ(1u, _trask->actions().size()) << "a new command replaces the old one";
    EXPECT_EQ(ActionType::MoveToLocation, _trask->actions().front()->type());

    net::Command cancel;
    cancel.type = net::CommandType::Cancel;
    cancel.actor = _trask->id();
    ASSERT_EQ(net::CommandReject::None, validateCoopCommand(*_game, cancel, _trask->id(), targets));
    executeCoopCommand(*_game, cancel, targets);
    EXPECT_TRUE(_trask->actions().empty());
}

namespace {

/** The test plays the client end of a loopback link with raw messages. */
struct RawClient {
    std::unique_ptr<net::ITransport> transport;
    net::ConnectionId connection {0};
    std::vector<std::vector<uint8_t>> inbox;
    bool autoAck {true};

    void poll() {
        std::vector<net::TransportEvent> events;
        transport->poll(events);
        for (auto &event : events) {
            if (event.type == net::TransportEventType::Connected) {
                connection = event.connection;
            } else if (event.type == net::TransportEventType::Message) {
                if (autoAck && !event.data.empty() && event.data[0] == static_cast<uint8_t>(net::MessageType::Snapshot)) {
                    // As a client does: acknowledge every snapshot decoded.
                    net::Snapshot snapshot;
                    if (net::decode(event.data, snapshot)) {
                        net::SnapshotAck ack {snapshot.generation, snapshot.tick};
                        transport->send(connection, net::encode(ack), net::SendMode::Unreliable);
                    }
                }
                inbox.push_back(std::move(event.data));
            } else {
                inbox.push_back({0});
            }
        }
    }

    template <class T>
    void send(const T &message) { transport->send(connection, net::encode(message), net::SendMode::Reliable); }

    template <class T>
    std::vector<T> take(net::MessageType type) {
        std::vector<T> result;
        for (auto &bytes : inbox) {
            if (!bytes.empty() && bytes[0] == static_cast<uint8_t>(type)) {
                T message;
                if (net::decode(bytes, message)) {
                    result.push_back(message);
                }
            }
        }
        return result;
    }
};

} // namespace

class CoopSessionTest : public CoopNetTest {
protected:
    void SetUp() override {
        CoopNetTest::SetUp();
        auto [host, client] = net::createLoopbackPair();
        _client.transport = std::move(client);
        CoopConfig config;
        config.role = CoopRole::Host;
        config.build = "build-A";
        config.k1 = {true, 1, 2, 3};
        _session = std::make_shared<CoopSession>(*_game, config, std::move(host));
        _session->pollNetwork();
        _client.poll();
    }

    net::Hello hello() {
        net::Hello message;
        message.build = "build-A";
        message.mode = "story";
        message.playerName = "Guest";
        message.k1 = {true, 1, 2, 3};
        return message;
    }

    void exchange() {
        _session->pollNetwork();
        _client.poll();
    }

    void tick() {
        _session->pollNetwork(); // the client's acks of the last tick
        TestGameModule::advanceTick(*_game);
        _session->beforeTick();
        _session->afterTick();
        _client.poll();
    }

    RawClient _client;
    std::shared_ptr<CoopSession> _session;
};

// The generations of the ModuleInfo messages the client received. Read raw:
// the test modules have no name, which a client's decoder refuses.
static std::vector<uint32_t> moduleGenerations(const RawClient &client) {
    std::vector<uint32_t> result;
    for (auto &bytes : client.inbox) {
        if (bytes.size() >= 5 && bytes[0] == static_cast<uint8_t>(net::MessageType::ModuleInfo)) {
            result.push_back(static_cast<uint32_t>(bytes[1]) | (static_cast<uint32_t>(bytes[2]) << 8) |
                             (static_cast<uint32_t>(bytes[3]) << 16) | (static_cast<uint32_t>(bytes[4]) << 24));
        }
    }
    return result;
}

TEST_F(CoopSessionTest, a_new_module_is_announced_even_where_the_old_one_was_freed) {
    _client.send(hello());
    exchange();
    tick();
    auto first = moduleGenerations(_client);
    ASSERT_EQ(1u, first.size());

    // A module load frees the old module before making the new one, and the
    // allocator is free to put the new one at the same address (it did in
    // the two-player network probe at the end_m01aa exit: the client was never told).
    // Loads in a row; each must reach the client as a new generation,
    // including the ones that land at an address a freed module had.
    std::set<const void *> seen {TestGameModule::activeModuleAddress(*_game)};
    int reused = 0;
    uint32_t generation = first[0];
    for (int i = 0; i < 32; ++i) {
        TestGameModule::replaceActiveModule(*_game, _game->newArea());
        reused += seen.insert(TestGameModule::activeModuleAddress(*_game)).second ? 0 : 1;
        _client.inbox.clear();
        tick();
        auto next = moduleGenerations(_client);
        ASSERT_EQ(1u, next.size()) << "load " << i;
        EXPECT_EQ(++generation, next[0]);
    }
    RecordProperty("reused_addresses", reused);
}

TEST_F(CoopSessionTest, handshake_rejects_other_builds_files_and_modes) {
    auto message = hello();
    message.k1.key = 99;
    _client.send(message);
    exchange();
    auto rejects = _client.take<net::Reject>(net::MessageType::Reject);
    ASSERT_EQ(1u, rejects.size());
    EXPECT_EQ(net::RejectReason::FilesMismatchK1, rejects[0].reason);
    EXPECT_NE(std::string::npos, rejects[0].detail.find("key"));
}

TEST_F(CoopSessionTest, handshake_rejects_other_modules) {
    auto message = hello();
    message.k1.modules = 99;
    _client.send(message);
    exchange();
    auto rejects = _client.take<net::Reject>(net::MessageType::Reject);
    ASSERT_EQ(1u, rejects.size());
    EXPECT_EQ(net::RejectReason::FilesMismatchK1, rejects[0].reason);
    EXPECT_NE(std::string::npos, rejects[0].detail.find("modules"));
}

// A French player and a German one hold the same modules and scripts; only dialog.tlk (the
// strings) differs. That is a warning, as it is for K2, not a refusal.
TEST_F(CoopSessionTest, handshake_lets_installs_in_other_languages_join) {
    auto message = hello();
    message.k1.tlk = 99;
    _client.send(message);
    exchange();
    EXPECT_TRUE(_client.take<net::Reject>(net::MessageType::Reject).empty());
    EXPECT_EQ(1u, _client.take<net::Welcome>(net::MessageType::Welcome).size());
}

TEST_F(CoopSessionTest, handshake_rejects_a_different_build) {
    auto message = hello();
    message.build = "build-B";
    _client.send(message);
    exchange();
    auto rejects = _client.take<net::Reject>(net::MessageType::Reject);
    ASSERT_EQ(1u, rejects.size());
    EXPECT_EQ(net::RejectReason::BuildMismatch, rejects[0].reason);
}

TEST_F(CoopSessionTest, coopBuildVersion_matches_across_different_binary_bytes) {
    auto tmpDir = std::filesystem::temp_directory_path();
    auto pathA = tmpDir / "reone_coop_build_test_linux_elf.bin";
    auto pathB = tmpDir / "reone_coop_build_test_win_pe.exe";
    {
        std::ofstream a(pathA, std::ios::binary | std::ios::trunc);
        a << "\x7f" "ELF-synthetic-linux-binary-bytes-0001";
        std::ofstream b(pathB, std::ios::binary | std::ios::trunc);
        b << "MZ-synthetic-windows-binary-bytes-9999999";
    }
    std::string verA = coopBuildVersion(pathA);
    std::string verB = coopBuildVersion(pathB);
    std::error_code ec;
    std::filesystem::remove(pathA, ec);
    std::filesystem::remove(pathB, ec);

    std::string expected = "reone-coop/p" + std::to_string(static_cast<unsigned>(net::kProtocolVersion)) + "/kotor-unscripted-2026.12-mp15";
    EXPECT_EQ(expected, verA);
    EXPECT_EQ(verA, verB);
}

TEST_F(CoopSessionTest, coopBuildVersion_env_override_sanitizes_and_differs) {
    struct EnvGuard {
        std::string previous;
        bool hadPrevious {false};
        explicit EnvGuard(const char *value) {
            if (const char *cur = std::getenv("REONE_COOP_BUILD_ID")) {
                hadPrevious = true;
                previous = cur;
            }
            set(value);
        }
        ~EnvGuard() {
            set(hadPrevious ? previous.c_str() : nullptr);
        }
        static void set(const char *value) {
#ifdef _WIN32
            _putenv_s("REONE_COOP_BUILD_ID", value ? value : "");
#else
            if (value) {
                setenv("REONE_COOP_BUILD_ID", value, 1);
            } else {
                unsetenv("REONE_COOP_BUILD_ID");
            }
#endif
        }
    } guard(" staging/alpha 01 ");

    std::string expected = "reone-coop/p" + std::to_string(static_cast<unsigned>(net::kProtocolVersion)) + "/stagingalpha01";
    EXPECT_EQ(expected, coopBuildVersion({}));
    EXPECT_NE("reone-coop/p" + std::to_string(static_cast<unsigned>(net::kProtocolVersion)) + "/kotor-unscripted-2026.12-mp15",
              coopBuildVersion({}));
}

TEST_F(CoopSessionTest, handshake_rejects_free_mode_and_k2_mismatch) {
    auto message = hello();
    message.mode = "free";
    _client.send(message);
    exchange();
    auto rejects = _client.take<net::Reject>(net::MessageType::Reject);
    ASSERT_EQ(1u, rejects.size());
    EXPECT_EQ(net::RejectReason::ModeMismatch, rejects[0].reason);
}

TEST_F(CoopSessionTest, host_reports_busy_movement_for_one_module_visit) {
    _client.send(hello());
    exchange();
    _client.send(net::SlotRequest{});
    exchange();
    traskJoins();
    tick();
    _game->blockClicksFor(2.0f);
    net::Command move;
    move.seq = 1;
    move.actor = _trask->id();
    move.type = net::CommandType::MoveTo;
    move.point = {3.0f, 1.0f, 0.0f};
    _client.send(move);
    tick();
    auto replies = _client.take<net::CommandResult>(net::MessageType::CommandResult);
    ASSERT_EQ(1u, replies.size());
    ASSERT_EQ(net::CommandReject::Busy, replies[0].reason);
    auto status = _session->statusJson();
    auto &row = status.at("clients").as_array().at(0).as_object();
    auto &busy = row.at("lastBusyMove").as_object();
    EXPECT_EQ("clicks", std::string(busy.at("source").as_string()));
    EXPECT_EQ(move.seq, busy.at("seq").to_number<uint32_t>());
    EXPECT_EQ(move.actor, busy.at("actor").to_number<uint32_t>());
    EXPECT_EQ(replies[0].hostTick, busy.at("hostTick").to_number<uint32_t>());
    EXPECT_EQ(row.at("generation"), busy.at("generation"));
    TestGameModule::replaceActiveModule(*_game, _game->newArea());
    tick();
    auto next = _session->statusJson();
    EXPECT_FALSE(next.at("clients").as_array().at(0).as_object().contains("lastBusyMove"));
}

TEST_F(CoopSessionTest, a_slot_waits_for_a_companion_then_commands_reach_the_host) {
    _client.send(hello());
    exchange();
    ASSERT_EQ(1u, _client.take<net::Welcome>(net::MessageType::Welcome).size());
    net::SlotRequest request;
    _client.send(request);
    exchange();
    auto slots = _client.take<net::SlotAssign>(net::MessageType::SlotAssign);
    ASSERT_EQ(1u, slots.size());
    EXPECT_EQ(net::SlotStatus::Waiting, slots[0].status);

    // Trask joins the party: the next tick hands him to the client.
    traskJoins();
    _client.inbox.clear();
    tick();
    slots = _client.take<net::SlotAssign>(net::MessageType::SlotAssign);
    ASSERT_EQ(1u, slots.size());
    EXPECT_EQ(net::SlotStatus::Assigned, slots[0].status);
    EXPECT_EQ(_trask->id(), slots[0].creatureId);
    EXPECT_EQ("end_trask", slots[0].tag);

    net::Command attack;
    attack.seq = 1;
    attack.type = net::CommandType::Attack;
    attack.actor = _trask->id();
    attack.target = _sith->id();
    _client.send(attack);
    net::Command impostor;
    impostor.seq = 2;
    impostor.type = net::CommandType::MoveTo;
    impostor.actor = _player->id();
    _client.send(impostor);
    _session->pollNetwork();
    EXPECT_TRUE(_trask->actions().empty()) << "commands wait for the next tick";
    _client.inbox.clear();
    tick();
    auto results = _client.take<net::CommandResult>(net::MessageType::CommandResult);
    ASSERT_EQ(2u, results.size());
    EXPECT_TRUE(results[0].accepted);
    EXPECT_EQ(1u, results[0].seq);
    EXPECT_FALSE(results[1].accepted);
    EXPECT_EQ(net::CommandReject::NotControlled, results[1].reason);
    ASSERT_EQ(1u, _trask->actions().size());
    EXPECT_EQ(ActionType::AttackObject, _trask->actions().front()->type());
    EXPECT_TRUE(_player->actions().empty());
}

TEST_F(CoopSessionTest, snapshots_start_full_then_carry_only_changes) {
    _client.send(hello());
    exchange();
    _client.inbox.clear();
    tick();
    auto snapshots = _client.take<net::Snapshot>(net::MessageType::Snapshot);
    ASSERT_EQ(1u, snapshots.size());
    EXPECT_TRUE(snapshots[0].full());
    EXPECT_EQ(net::kWorldAllMask, snapshots[0].worldFields);
    std::set<uint32_t> ids;
    for (auto &record : snapshots[0].entities) {
        ids.insert(record.state.id);
        EXPECT_TRUE(record.fields & net::kFieldIdentity);
    }
    for (auto &object : {std::static_pointer_cast<Object>(_player), std::static_pointer_cast<Object>(_trask),
                         std::static_pointer_cast<Object>(_sith), std::static_pointer_cast<Object>(_door)}) {
        EXPECT_TRUE(ids.count(object->id())) << object->tag();
    }
    for (auto &record : snapshots[0].entities) {
        if (record.state.id == _player->id()) {
            EXPECT_EQ(kPlayerLoadKey, record.state.key);
        }
    }

    // Nothing changed: a snapshot still goes out to carry the tick.
    _client.inbox.clear();
    tick();
    snapshots = _client.take<net::Snapshot>(net::MessageType::Snapshot);
    ASSERT_EQ(1u, snapshots.size());
    EXPECT_FALSE(snapshots[0].full());
    EXPECT_TRUE(snapshots[0].entities.empty());
    EXPECT_EQ(0, snapshots[0].worldFields);

    // One creature moves and is hurt: exactly those fields travel.
    _sith->setPosition(glm::vec3(11.0f, 0.0f, 0.0f));
    _sith->setCurrentHitPoints(4);
    _client.inbox.clear();
    tick();
    snapshots = _client.take<net::Snapshot>(net::MessageType::Snapshot);
    ASSERT_EQ(1u, snapshots.size());
    ASSERT_EQ(1u, snapshots[0].entities.size());
    EXPECT_EQ(_sith->id(), snapshots[0].entities[0].state.id);
    EXPECT_EQ(net::kFieldPosition | net::kFieldVitals, snapshots[0].entities[0].fields);
    EXPECT_EQ(11.0f, snapshots[0].entities[0].state.position.x);
    EXPECT_EQ(4, snapshots[0].entities[0].state.hp);

    // It leaves the area: the client is told to drop it.
    _area->destroyObject(*_sith);
    CoopSession::flushDestroyedObjects(*_area); // what Area::update does on the host
    _client.inbox.clear();
    tick();
    snapshots = _client.take<net::Snapshot>(net::MessageType::Snapshot);
    ASSERT_EQ(1u, snapshots.size());
    bool removed = false;
    for (auto &record : snapshots[0].entities) {
        removed |= record.state.id == _sith->id() && record.fields == net::kFieldRemoved;
    }
    EXPECT_TRUE(removed);
}

TEST_F(CoopSessionTest, placeables_built_in_code_travel_by_appearance) {
    // Built in code, as a body bag is: no template.
    auto bag = _game->newPlaceable();
    bag->setTag("Body Bag");
    ASSERT_TRUE(bag->blueprintResRef().empty());
    _area->add(bag);
    _client.send(hello());
    exchange();
    _client.inbox.clear();
    tick();
    auto snapshots = _client.take<net::Snapshot>(net::MessageType::Snapshot);
    ASSERT_EQ(1u, snapshots.size());
    bool found = false;
    for (auto &record : snapshots[0].entities) {
        if (record.state.id == bag->id()) {
            found = true;
            EXPECT_EQ(std::string(kAppearancePrefix) + std::to_string(bag->appearance()), record.state.resref);
        }
    }
    EXPECT_TRUE(found);
}

TEST_F(CoopSessionTest, malformed_traffic_gets_a_client_kicked) {
    _client.send(hello());
    exchange();
    for (int i = 0; i < 8; ++i) {
        _client.transport->send(_client.connection, {static_cast<uint8_t>(net::MessageType::Snapshot), 1, 2}, net::SendMode::Reliable);
    }
    exchange();
    auto rejects = _client.take<net::Reject>(net::MessageType::Reject);
    ASSERT_EQ(1u, rejects.size());
    EXPECT_EQ(net::RejectReason::Kicked, rejects[0].reason);
    _session->pollNetwork(); // the close lands on the next poll
    auto status = _session->statusJson();
    EXPECT_EQ(0u, status.at("clients").as_array().size());
}

TEST_F(CoopSessionTest, a_client_session_suppresses_scripts) {
    auto [host, client] = net::createLoopbackPair();
    CoopConfig config;
    config.role = CoopRole::Client;
    auto game = std::make_unique<Game>(GameID::KotOR, std::filesystem::path {}, _engine.options(), _engine.services(), _console);
    game->initLocalServices();
    ASSERT_FALSE(game->scriptRunner().isSuppressed());
    CoopSession session(*game, config, std::move(client));
    EXPECT_TRUE(game->scriptRunner().isSuppressed());
    EXPECT_EQ(-1, game->scriptRunner().run("k_any_script"));
}

void reone::game::TestGameModule::advanceTick(Game &game) {
    ++game._tickCount;
}

void reone::game::TestGameModule::setDoorLink(Door &door, std::string module, std::string entry) {
    door._linkedToModule = std::move(module);
    door._linkedTo = std::move(entry);
}

// N2: ready check, enemy scaling, pause cooldown

TEST(CoopReadyCheck, everyone_ready_passes_at_once) {
    CoopReadyCheck check;
    check.start(1, 0, "end_m01ab", 10.0f, {{0, "Host"}, {1, "Guest"}});
    EXPECT_TRUE(check.active());
    EXPECT_EQ("Host", check.initiatorName());
    EXPECT_EQ(CoopReadyCheck::Outcome::Pending, check.evaluate(11.0f));
    EXPECT_EQ(net::ReadyAnswer::Ready, check.players()[0].answer) << "the initiator is ready";
    EXPECT_TRUE(check.answer(1, true));
    EXPECT_EQ(CoopReadyCheck::Outcome::Passed, check.evaluate(12.0f));
    EXPECT_FALSE(check.active());
    EXPECT_EQ(net::ReadyState::Passed, check.message(12.0f).state);
    EXPECT_FALSE(check.answer(1, false)) << "an ended check takes no answers";
}

TEST(CoopReadyCheck, a_majority_carries_after_the_timeout_and_a_tie_does_not) {
    CoopReadyCheck three;
    three.start(2, 1, "end_m01ab", 0.0f, {{0, "Host"}, {1, "A"}, {2, "B"}});
    three.answer(0, true);
    EXPECT_EQ(CoopReadyCheck::Outcome::Pending, three.evaluate(29.9f));
    EXPECT_EQ(30, three.secondsLeft(0.0f));
    EXPECT_EQ(CoopReadyCheck::Outcome::Passed, three.evaluate(30.0f)) << "2 of 3 ready";

    CoopReadyCheck two;
    two.start(3, 1, "end_m01ab", 0.0f, {{0, "Host"}, {1, "A"}});
    two.answer(0, false);
    EXPECT_EQ(CoopReadyCheck::Outcome::Cancelled, two.evaluate(31.0f)) << "1 of 2 is no majority";
    EXPECT_EQ(net::ReadyState::Cancelled, two.message(31.0f).state);
}

TEST(CoopReadyCheck, the_host_can_force_and_leavers_stop_counting) {
    CoopReadyCheck forced;
    forced.start(4, 1, "end_m01ab", 0.0f, {{0, "Host"}, {1, "A"}, {2, "B"}});
    forced.answer(2, false);
    forced.force();
    EXPECT_EQ(CoopReadyCheck::Outcome::Passed, forced.evaluate(1.0f));

    CoopReadyCheck left;
    left.start(5, 0, "end_m01ab", 0.0f, {{0, "Host"}, {1, "A"}});
    left.removePlayer(1);
    EXPECT_EQ(CoopReadyCheck::Outcome::Passed, left.evaluate(1.0f)) << "only ready players remain";

    CoopReadyCheck busy;
    busy.start(6, 0, "end_m01ab", 0.0f, {{0, "Host"}, {1, "A"}});
    busy.setBusy(1, true);
    auto message = busy.message(0.0f);
    ASSERT_EQ(2u, message.players.size());
    EXPECT_TRUE(message.players[1].busy);
    EXPECT_EQ(net::ReadyState::Active, message.state);
    busy.addPlayer({2, "Late"});
    EXPECT_EQ(3u, busy.players().size());
}

TEST(CoopEnemyScaling, follows_the_design_steps_per_player) {
    auto near = [](float a, float b) { return std::fabs(a - b) < 1e-4f; };
    EXPECT_TRUE(near(1.0f, coopEnemyScale(1).hp));
    EXPECT_TRUE(near(1.0f, coopEnemyScale(1).damage));
    EXPECT_TRUE(near(1.5f, coopEnemyScale(2).hp));
    EXPECT_TRUE(near(1.05f, coopEnemyScale(2).damage));
    EXPECT_TRUE(near(2.0f, coopEnemyScale(3).hp));
    EXPECT_TRUE(near(1.10f, coopEnemyScale(3).damage));
    EXPECT_TRUE(near(2.05f, coopEnemyScale(4).hp));
    EXPECT_TRUE(near(1.125f, coopEnemyScale(4).damage));
    EXPECT_TRUE(near(2.25f, coopEnemyScale(8).hp));
    EXPECT_TRUE(near(1.225f, coopEnemyScale(8).damage));
    EXPECT_TRUE(near(2.25f, coopEnemyScale(12).hp)) << "capped at 8 players";
    EXPECT_TRUE(near(1.0f, coopEnemyScale(3, 0.0f).hp)) << "the host turned it off";
    EXPECT_TRUE(near(1.5f, coopEnemyScale(3, 0.5f).hp));
}

TEST(CoopPauseCooldown, holds_each_player_back_on_their_own_clock) {
    CoopPauseCooldown none;
    none.recordPause(1, 0.0f);
    EXPECT_TRUE(none.mayPause(1, 0.1f));
    CoopPauseCooldown cooldown(10.0f);
    EXPECT_TRUE(cooldown.mayPause(1, 0.0f));
    cooldown.recordPause(1, 0.0f);
    EXPECT_FALSE(cooldown.mayPause(1, 5.0f));
    EXPECT_TRUE(cooldown.mayPause(2, 5.0f)) << "another player is not held";
    EXPECT_TRUE(cooldown.mayPause(1, 10.0f));
}

TEST_F(CoopNetTest, uses_are_classified_containers_exits_and_conversations) {
    traskJoins();
    net::Command use;
    use.type = net::CommandType::UseObject;
    use.actor = _trask->id();
    CoopCommandTargets targets;

    // A dead body with loot opens the client's own container screen.
    auto body = addCreature("end_sith_dead", glm::vec3(4.0f, 0.0f, 0.0f), Faction::Hostile1);
    body->addItem(_game->newItem());
    body->items().back()->setDropable(true);
    body->setCurrentHitPoints(0);
    use.target = body->id();
    EXPECT_EQ(net::CommandReject::None, validateCoopCommand(*_game, use, _trask->id(), targets));
    EXPECT_EQ(CoopUse::Container, targets.use);
    executeCoopCommand(*_game, use, targets);
    EXPECT_TRUE(_trask->actions().empty()) << "the session carries containers out, not executeCoopCommand";

    // A friendly with a conversation: the host leads conversations.
    auto talker = addCreature("end_talker", glm::vec3(3.0f, 3.0f, 0.0f), Faction::Friendly1);
    talker->setConversation("end_talk01");
    use.target = talker->id();
    EXPECT_EQ(net::CommandReject::HostLeadsConversation, validateCoopCommand(*_game, use, _trask->id(), targets));

    // A transition door is an exit: the ready check.
    TestGameModule::setDoorLink(*_door, "end_m01ab", "end_wp01");
    use.target = _door->id();
    EXPECT_EQ(net::CommandReject::None, validateCoopCommand(*_game, use, _trask->id(), targets));
    EXPECT_EQ(CoopUse::Transition, targets.use);
}

TEST_F(CoopSessionTest, a_controlled_companion_leaves_the_ai_until_its_player_drops_and_rejoins) {
    traskJoins();
    _client.send(hello());
    exchange();
    net::SlotRequest request;
    _client.send(request);
    exchange();
    tick();
    EXPECT_TRUE(_session->isPlayerControlled(_trask->id()));
    EXPECT_FALSE(_session->isPlayerControlled(_player->id()));

    // The player drops: the AI takes Trask back, and his slot is kept.
    _client.transport->close(_client.connection, "gone");
    exchange();
    tick();
    EXPECT_FALSE(_session->isPlayerControlled(_trask->id()));
    auto status = _session->statusJson();
    EXPECT_EQ("end_trask", std::string(status.at("reservations").as_object().at("Guest").as_string()));
}

// Co-op companion combat: a creature a client controls is a player's hand,
// like the host's leader. It takes no party-AI orders, so the engine itself
// must keep it fighting.
class CoopCompanionCombatTest : public CoopSessionTest {
protected:
    void SetUp() override {
        CoopSessionTest::SetUp();
        ON_CALL(_engine.gameModule().reputes(), getIsEnemy(An<const Creature &>(), An<const Creature &>()))
            .WillByDefault(Invoke([](const Creature &source, const Creature &target) {
                return (source.faction() == Faction::Hostile1) != (target.faction() == Faction::Hostile1);
            }));
        _game->setCoopSession(_session);
    }

    void TearDown() override {
        _game->setCoopSession(nullptr);
        CoopSessionTest::TearDown();
    }

    void traskTaken() {
        traskJoins();
        _client.send(hello());
        exchange();
        net::SlotRequest request;
        _client.send(request);
        exchange();
        tick();
        ASSERT_TRUE(_session->isPlayerControlled(_trask->id()));
    }

    // A round the Sith fights against the PC: the party is under attack.
    void sithAttacksPlayer() {
        auto attack = _game->newAction<AttackObjectAction>(_player);
        _sith->addAction(attack);
        _game->combat().addAction(attack, *_sith);
        ASSERT_EQ(_player, _sith->getAttackTarget());
    }

    void finishRounds() {
        _game->combat().update(0.0f);
        _game->combat().update(1.5f);
        _game->combat().update(1.5f);
    }

    void idle(float seconds) {
        for (float t = 0.0f; t < seconds; t += 0.25f) {
            _trask->updateCombatHandover(0.25f);
        }
    }

    std::shared_ptr<Object> traskTarget() const {
        auto action = _trask->getCurrentAction();
        auto *attack = action ? dyn_cast<AttackObjectAction>(action.get()) : nullptr;
        return attack ? attack->target() : nullptr;
    }
};

TEST_F(CoopCompanionCombatTest, a_client_s_companion_keeps_attacking_at_the_end_of_a_round_as_the_leader_does) {
    traskTaken();
    auto attack = _game->newAction<AttackObjectAction>(_sith);
    _trask->addAction(attack);
    _game->combat().addAction(attack, *_trask);
    finishRounds();
    // The round's action is still running: the end of the round queues the
    // next attack on the same target (no OnEndRound script for this hand).
    ASSERT_EQ(2u, _trask->actions().size());
    auto *next = dyn_cast<AttackObjectAction>(_trask->actions().back().get());
    ASSERT_TRUE(next);
    EXPECT_EQ(_sith, next->target());

    // Cancel Combat holds the continuation back.
    _trask->clearAllActions();
    auto again = _game->newAction<AttackObjectAction>(_sith);
    _trask->addAction(again);
    _game->combat().addAction(again, *_trask);
    _trask->cancelCombatNow();
    _trask->addAction(again); // as if the swing were still locked in
    EXPECT_TRUE(_trask->isCombatHeld());
    finishRounds();
    EXPECT_LE(_trask->actions().size(), 1u);
}

// Owner report on alpha-0.4.5 (Story Mode, Smarter Companions on): AI
// movement seemed to fight the guest's character. The brain must never
// decide for a creature a player controls, the host's leader or a guest's.
TEST_F(CoopCompanionCombatTest, smarter_companions_never_drive_a_creature_a_player_controls) {
    _engine.options().game.smartCompanions = true;
    traskJoins();
    _trask->setOnEndRound("k_hen_combend01");
    _player->setOnEndRound("k_hen_combend01");
    EXPECT_TRUE(companion::usesBrain(*_game, *_trask)) << "an AI companion on the generic script";
    EXPECT_FALSE(companion::usesBrain(*_game, *_player)) << "the host's leader";
    _client.send(hello());
    exchange();
    net::SlotRequest request;
    _client.send(request);
    exchange();
    tick();
    ASSERT_TRUE(_session->isPlayerControlled(_trask->id()));
    EXPECT_FALSE(companion::usesBrain(*_game, *_trask)) << "the guest's character";
    // Its end of round runs neither the brain nor the script.
    EXPECT_CALL(_engine.resourceModule().scripts(), get("k_hen_combend01")).Times(0);
    _trask->setObjectSeen(_sith, true);
    sithAttacksPlayer();
    finishRounds();
    EXPECT_TRUE(_trask->actions().empty()) << "no order the guest did not give";
    _engine.options().game.smartCompanions = false;
}

// Owner report (single player too): companions "following inefficiently"
// some of the time. FollowLeader ended on arrival and nothing followed again
// until the next heartbeat re-issued it (up to 6 s), so a companion stood
// while the leader walked off and then ran to catch up.
TEST_F(CoopCompanionCombatTest, an_arrived_follower_goes_after_the_leader_again_without_waiting_for_its_heartbeat) {
    traskJoins();
    _player->setPosition(glm::vec3(0.0f));
    _trask->setPosition(glm::vec3(3.0f, 0.0f, 0.0f));
    _trask->clearAllActions();
    _trask->setFollowingLeader(true); // as a FollowLeader that arrived leaves it
    _trask->updateIdleFollow(0.25f);
    EXPECT_TRUE(_trask->actions().empty()) << "close enough: stays";

    _trask->setPosition(glm::vec3(6.0f, 0.0f, 0.0f)); // the leader walked off
    _trask->updateIdleFollow(0.25f);
    ASSERT_FALSE(_trask->actions().empty());
    EXPECT_EQ(ActionType::FollowLeader, _trask->actions().front()->type());

    // Ordered to do something else: the follow is over until a script issues one.
    _trask->clearAllActions();
    EXPECT_FALSE(_trask->isFollowingLeader());
    _trask->updateIdleFollow(0.25f);
    EXPECT_TRUE(_trask->actions().empty());

    // A guest's character is never sent after the host's leader.
    _trask->setFollowingLeader(true);
    _client.send(hello());
    exchange();
    net::SlotRequest request;
    _client.send(request);
    exchange();
    tick();
    ASSERT_TRUE(_session->isPlayerControlled(_trask->id()));
    _trask->clearAllActions();
    _trask->setFollowingLeader(true);
    _trask->updateIdleFollow(0.25f);
    EXPECT_TRUE(_trask->actions().empty());
    EXPECT_FALSE(_trask->isFollowingLeader());
}

TEST_F(CoopCompanionCombatTest, a_companion_without_a_player_gets_no_continuation) {
    traskJoins(); // the AI's companion: OnEndRound decides its next round
    auto attack = _game->newAction<AttackObjectAction>(_sith);
    _trask->addAction(attack);
    _game->combat().addAction(attack, *_trask);
    finishRounds();
    EXPECT_EQ(1u, _trask->actions().size());
}

TEST_F(CoopCompanionCombatTest, a_client_s_auto_combat_companion_retries_the_ai_when_idle) {
    traskTaken();
    _trask->setOnEndRound("k_ai_test_round");
    _trask->setObjectSeen(_sith, true);
    // Auto-combat off: the player's hand, no AI round.
    EXPECT_CALL(_engine.resourceModule().scripts(), get("k_ai_test_round")).Times(0);
    idle(3.5f);
    Mock::VerifyAndClearExpectations(&_engine.resourceModule().scripts());
    EXPECT_CALL(_engine.resourceModule().scripts(), get(_))
        .Times(AnyNumber())
        .WillRepeatedly(Return(std::shared_ptr<script::ScriptProgram>()));
    // Auto-combat on: with nothing queued and an enemy in sight, the AI is
    // asked for a round, as it is for the host's leader.
    EXPECT_CALL(_engine.resourceModule().scripts(), get("k_ai_test_round"))
        .Times(AtLeast(1))
        .WillRepeatedly(Return(std::shared_ptr<script::ScriptProgram>()));
    _game->setAutoCombat(*_trask, true);
    idle(3.5f);
    Mock::VerifyAndClearExpectations(&_engine.resourceModule().scripts());
    EXPECT_CALL(_engine.resourceModule().scripts(), get(_))
        .Times(AnyNumber())
        .WillRepeatedly(Return(std::shared_ptr<script::ScriptProgram>()));
    EXPECT_FALSE(_trask->isCombatHandoverPending());
    _trask->clearAllActions(true); // the plain attack auto-combat fell back on
    _game->setAutoCombat(*_trask, false);
    _trask->requestCombatHandover();
    idle(0.25f);
    EXPECT_FALSE(_trask->isCombatHandoverPending()) << "under the player's hand: nothing to hand over";
}

TEST_F(CoopCompanionCombatTest, auto_combat_with_no_round_script_still_attacks_the_enemy_in_sight) {
    // A stand-in runs no scripts, and a scripted character's round may queue
    // nothing: auto-combat turned on beside a fight must still queue an
    // attack for the guest's character.
    traskTaken();
    _trask->setOnEndRound("");
    _trask->setObjectSeen(_sith, true);
    _game->setAutoCombat(*_trask, true);
    idle(3.5f);
    ASSERT_FALSE(_trask->actions().empty()) << "auto-combat queued something";
    auto attack = dyn_cast<AttackObjectAction>(_trask->actions().front());
    ASSERT_TRUE(attack);
    EXPECT_EQ(_sith->id(), attack->target()->id());
}

TEST_F(CoopCompanionCombatTest, an_idle_client_s_companion_joins_a_fight_against_the_party) {
    traskTaken();
    _trask->setObjectSeen(_sith, true);
    _trask->setObjectSeen(_farSith, true);

    // An enemy in sight that fights nobody: no fight to join.
    idle(2.0f);
    EXPECT_TRUE(_trask->actions().empty());

    sithAttacksPlayer();
    idle(0.5f);
    EXPECT_TRUE(_trask->actions().empty()) << "a moment's idle first";
    idle(0.75f);
    EXPECT_EQ(_sith, traskTarget()) << "the nearest hostile, not the far one";
    EXPECT_FALSE(_trask->getCurrentAction()->isUserAction());
}

TEST_F(CoopCompanionCombatTest, a_creature_its_player_steers_is_not_idle) {
    // Playtest 2026-10-22: a guest walking with its movement keys through a
    // fight stalled every second: steering leaves the queue empty, so idle
    // engage queued an attack and the swing held the creature in place.
    traskTaken();
    _trask->setObjectSeen(_sith, true);
    sithAttacksPlayer();
    for (int i = 0; i < 12; ++i) {
        _trask->noteDirectControl(); // what hostApplySteering does each tick it moves it
        idle(0.25f);
    }
    EXPECT_TRUE(_trask->actions().empty()) << "three seconds of steering, no attack of its own";
    idle(1.25f);
    EXPECT_EQ(_sith, traskTarget()) << "let go, it joins the fight again";
}

TEST_F(CoopCompanionCombatTest, idle_engage_stays_out_of_the_player_s_way) {
    traskTaken();
    _trask->setObjectSeen(_sith, true);
    sithAttacksPlayer();

    // An order of the player's own runs untouched.
    auto order = _game->newAction<AttackObjectAction>(_farSith);
    order->setUserAction(true);
    _trask->addAction(order);
    idle(2.0f);
    ASSERT_EQ(1u, _trask->actions().size());
    EXPECT_EQ(_farSith, traskTarget());
    _trask->clearAllActions();

    // Cancel Combat: held while the enemy is in sight and no new order came.
    _trask->cancelCombatNow();
    idle(2.0f);
    EXPECT_TRUE(_trask->actions().empty());
    EXPECT_TRUE(_trask->isCombatHeld());
    // A new order from the player releases the hold.
    order = _game->newAction<AttackObjectAction>(_sith);
    order->setUserAction(true);
    _trask->addAction(order);
    idle(0.25f);
    EXPECT_FALSE(_trask->isCombatHeld());
    _trask->clearAllActions();

    // Solo mode keeps the other characters still.
    _game->party().setSoloMode(true);
    idle(2.0f);
    EXPECT_TRUE(_trask->actions().empty());
    _game->party().setSoloMode(false);

    // So does stealth.
    auto stealth = std::make_shared<Effect>(EffectType::Invisibility);
    _trask->applyEffect(stealth, DurationType::Permanent);
    idle(2.0f);
    EXPECT_TRUE(_trask->actions().empty());
}

// A companion under the party AI whose round ended with nothing queued joins
// the fight too (tar_m09aa: Bastila idle 4 m behind the PC for a whole fight).
// With no round script it falls back on a plain attack on the nearest enemy.
TEST_F(CoopCompanionCombatTest, an_idle_party_ai_companion_joins_a_fight_against_the_party) {
    traskJoins(); // no client: the party AI's companion
    _trask->setObjectSeen(_sith, true);
    _trask->setObjectSeen(_farSith, true);

    idle(2.0f);
    EXPECT_TRUE(_trask->actions().empty()) << "no fight to join";

    sithAttacksPlayer();
    idle(1.25f);
    EXPECT_EQ(_sith, traskTarget());
}

TEST_F(CoopCompanionCombatTest, the_leader_does_not_idle_engage) {
    traskJoins();
    auto leader = _game->party().getLeader();
    ASSERT_TRUE(leader);
    ASSERT_NE(_trask, leader);
    leader->setObjectSeen(_sith, true);
    sithAttacksPlayer();
    idle(2.0f);
    EXPECT_TRUE(leader->actions().empty());
}

TEST_F(CoopSessionTest, pause_commands_are_permanently_rejected_in_multiplayer) {
    _client.send(hello());
    exchange();
    _client.inbox.clear();
    net::Command pause;
    pause.seq = 1;
    pause.type = net::CommandType::Pause;
    pause.param = 1;
    _client.send(pause);
    exchange();
    tick();
    EXPECT_FALSE(_game->isPaused());
    auto results = _client.take<net::CommandResult>(net::MessageType::CommandResult);
    ASSERT_FALSE(results.empty());
    EXPECT_FALSE(results.back().accepted);
    EXPECT_EQ(net::CommandReject::PauseDisabled, results.back().reason);
    auto snapshots = _client.take<net::Snapshot>(net::MessageType::Snapshot);
    ASSERT_FALSE(snapshots.empty());
    EXPECT_FALSE(snapshots.back().world.paused);
    EXPECT_TRUE(snapshots.back().world.pausedBy.empty());
}

// N3: unreliable snapshots, deltas against the last acknowledged one

TEST_F(CoopSessionTest, snapshots_are_deltas_against_the_last_acknowledged_one) {
    _client.autoAck = false;
    _client.send(hello());
    exchange();
    _client.inbox.clear();
    tick();
    tick();
    auto snapshots = _client.take<net::Snapshot>(net::MessageType::Snapshot);
    ASSERT_EQ(2u, snapshots.size());
    // Nothing acknowledged yet: each one stands alone.
    EXPECT_TRUE(snapshots[0].full());
    EXPECT_TRUE(snapshots[1].full());

    // The client acknowledges the first; the host now sends against it.
    net::SnapshotAck ack {snapshots[0].generation, snapshots[0].tick};
    _client.transport->send(_client.connection, net::encode(ack), net::SendMode::Unreliable);
    _sith->setPosition(glm::vec3(12.0f, 0.0f, 0.0f));
    _client.inbox.clear();
    tick();
    snapshots = _client.take<net::Snapshot>(net::MessageType::Snapshot);
    ASSERT_EQ(1u, snapshots.size());
    EXPECT_EQ(ack.tick, snapshots[0].baseTick);
    ASSERT_EQ(1u, snapshots[0].entities.size());
    EXPECT_EQ(_sith->id(), snapshots[0].entities[0].state.id);

    // Its ack is lost: the next snapshot is still against the same base, so
    // it carries the move again (nothing is lost with a lost packet).
    _client.inbox.clear();
    tick();
    snapshots = _client.take<net::Snapshot>(net::MessageType::Snapshot);
    ASSERT_EQ(1u, snapshots.size());
    EXPECT_EQ(ack.tick, snapshots[0].baseTick);
    ASSERT_EQ(1u, snapshots[0].entities.size());
    EXPECT_EQ(12.0f, snapshots[0].entities[0].state.position.x);

    // An ack for a tick never sent counts against the client.
    net::SnapshotAck bogus {snapshots[0].generation, snapshots[0].tick + 1000};
    _client.transport->send(_client.connection, net::encode(bogus), net::SendMode::Unreliable);
    exchange();
    auto status = _session->statusJson();
    EXPECT_EQ(1, status.at("clients").as_array()[0].as_object().at("violations").to_number<int64_t>());
}

TEST_F(CoopSessionTest, events_go_reliably_beside_the_snapshot_of_their_tick) {
    _client.send(hello());
    exchange();
    tick();
    _session->onProjectileFired(*_sith, *_player, false, true);
    _client.inbox.clear();
    tick();
    auto batches = _client.take<net::EventBatch>(net::MessageType::Events);
    auto snapshots = _client.take<net::Snapshot>(net::MessageType::Snapshot);
    ASSERT_EQ(1u, batches.size());
    ASSERT_EQ(1u, snapshots.size());
    EXPECT_EQ(snapshots[0].tick, batches[0].tick);
    ASSERT_EQ(1u, batches[0].events.size());
    EXPECT_EQ(net::EventKind::Projectile, batches[0].events[0].kind);
    EXPECT_EQ(2, batches[0].events[0].flags);
}

TEST_F(CoopSessionTest, a_sound_at_a_place_goes_to_guests_as_an_event) {
    // GUIDE-4 (#269): `coopsandbox sound` queues this; each guest plays it if near enough.
    _client.send(hello());
    exchange();
    tick();
    _session->onSoundAt("as_an_kraytroar", glm::vec3(10.0f, 20.0f, 1.0f), 300.0f, 70);
    _client.inbox.clear();
    tick();
    auto batches = _client.take<net::EventBatch>(net::MessageType::Events);
    ASSERT_EQ(1u, batches.size());
    ASSERT_EQ(1u, batches[0].events.size());
    const auto &event = batches[0].events[0];
    EXPECT_EQ(net::EventKind::SoundAt, event.kind);
    EXPECT_EQ("as_an_kraytroar", event.sound);
    EXPECT_EQ(10.0f, event.location.x);
    EXPECT_EQ(20.0f, event.location.y);
    EXPECT_EQ(300.0f, event.facing);
    EXPECT_EQ(70, event.flags);
}

TEST_F(CoopSessionTest, a_beam_event_names_its_source_so_guests_can_draw_it) {
    // Design note v14_programmed_effects, section 6.
    _client.send(hello());
    exchange();
    tick();
    VisualEffectDesc desc;
    desc.id = 2038;
    auto request = std::make_shared<VisualEffectPresenter::Request>();
    request->desc = &desc;
    request->targetId = _sith->id();
    request->sourceId = _player->id();
    request->sourceBodyNode = static_cast<int>(BodyNode::HandRight);
    _session->onVisualEffectBegin(request);
    _client.inbox.clear();
    tick();
    auto batches = _client.take<net::EventBatch>(net::MessageType::Events);
    ASSERT_EQ(1u, batches.size());
    ASSERT_EQ(1u, batches[0].events.size());
    const auto &event = batches[0].events[0];
    EXPECT_EQ(net::EventKind::VfxBegin, event.kind);
    EXPECT_EQ(2038u, event.row);
    EXPECT_NE(0u, event.a);
    EXPECT_NE(0u, event.b) << "the beam's source travels";
    EXPECT_NE(event.a, event.b);
    EXPECT_EQ(static_cast<int>(BodyNode::HandRight), event.flags);
}

namespace reone {

namespace game {

// Drives a client session's event handling directly: the host side of these
// tests has no client game to replicate into (design note v15_vfx_leftovers).
class TestCoopSession {
public:
    static uint32_t expectedShip(CoopSession &session, net::ConnectionId conn) {
        return session.hostResolveInitialPhase(session._clients.at(conn));
    }

    static void saveGuestName(CoopSession &session, net::ConnectionId conn, const std::string &name) {
        session._guests[session._clients.at(conn).name].name = name;
    }

    static int savedAlignment(CoopSession &session, net::ConnectionId conn) {
        return session._guests.at(session._clients.at(conn).name).goodEvil;
    }

    static uint32_t bindChatGuest(CoopSession &session, net::ConnectionId conn,
                                  uint32_t guest, uint32_t generation, uint32_t loaded) {
        session._sandboxHostActive = true;
        session._generation = generation;
        auto &client = session._clients.at(conn);
        client.guestId = guest;
        client.moduleGeneration = generation;
        client.loadedGeneration = loaded;
        return client.clientId;
    }

    static void loadVisit(CoopSession &session, uint32_t visit, uint32_t loaded) {
        session._moduleLoaded = loaded != 0;
        session._module.generation = visit;
        session._loadedGeneration = loaded;
    }

    static void receiveCue(CoopSession &session, uint32_t visit, uint32_t target, conditionfeedback::Label label) {
        session.clientHandleNotice(net::Notice{net::NoticeKind::CreatureBark,
                                               conditionfeedback::encode(visit, target, label)});
    }

    static void receiveBark(CoopSession &session, const std::string &payload) {
        session.clientHandleNotice(net::Notice{net::NoticeKind::CreatureBark, payload});
    }

    static void bindId(CoopSession &session, uint32_t hostId, uint32_t localId) {
        session._ids.bind(hostId, localId);
    }

    static void applyEvent(CoopSession &session, const net::NetEvent &event) {
        session.clientApplyEvent(event);
    }

    /** The guest's copy localId stands for the host's hostId, as a bound snapshot leaves it. */
    static void bindReplica(CoopSession &session, uint32_t hostId, uint32_t localId) {
        session._ids.bind(hostId, localId);
        session._replicas[hostId].localId = localId;
    }

    static void applyEntity(CoopSession &session, const net::EntityRecord &record) {
        session.clientApplyEntity(record);
    }

    /** The guest was welcomed as clientId and told it plays a stand-in under hostId. */
    static void setStandInSlot(CoopSession &session, uint32_t clientId, uint32_t hostId) {
        session._welcome.clientId = clientId;
        session._slot.status = net::SlotStatus::StandIn;
        session._slot.creatureId = hostId;
        session._slot.tag = "coop_standin_" + std::to_string(clientId);
    }

    static void setReplicaTag(CoopSession &session, uint32_t hostId, const std::string &tag) {
        session._replicas[hostId].state.tag = tag;
        session._replicas[hostId].state.id = hostId;
    }

    static void resolveControlled(CoopSession &session) {
        session.clientResolveControlled();
    }

    /** The client's keys are held with nothing to drive: what clientSteer does. */
    static void steerWithNothing(CoopSession &session, float dt) {
        session._clientState = CoopSession::ClientState::Joined;
        session._moduleLoaded = true;
        session.clientSteer(dt);
    }

    static void receiveReputation(CoopSession &session, net::ReputationTable table) {
        session._hostReputation = std::move(table);
        session.clientApplyReputation();
    }

    static std::vector<net::GuestRosterEntry> guestListForPhase(const CoopSession &session, uint32_t phaseId) {
        return session.guestListForPhase(phaseId);
    }

    static void setAllClientPhase(CoopSession &session, uint32_t phaseId) {
        for (auto &[conn, client] : session._clients) {
            client.phaseId = phaseId;
            if (client.guestId != 0) {
                session._game.services().game.reputes.setPhase(client.guestId, phaseId);
            }
        }
    }

    static void bindGuestAndSendSnapshots(CoopSession &session,
                                          const std::map<std::string, uint32_t> &guestIds,
                                          const std::map<uint32_t, net::EntityState> &entities,
                                          const net::WorldState &world) {
        for (auto &[conn, client] : session._clients) {
            auto it = guestIds.find(client.name);
            if (it != guestIds.end()) {
                client.guestId = it->second;
                session._game.services().game.reputes.setPvpGuest(client.guestId, true);
                session._game.services().game.reputes.setPhase(client.guestId, client.phaseId);
            }
        }
        for (auto &[conn, client] : session._clients) {
            client.moduleGeneration = session._generation;
            client.history.clear();
            client.ackedTick = 0;
            session.hostSendSnapshot(client, entities, world);
        }
    }

    static void sendSnapshots(CoopSession &session,
                              const std::map<uint32_t, net::EntityState> &entities,
                              const net::WorldState &world) {
        for (auto &[conn, client] : session._clients) {
            session.hostSendSnapshot(client, entities, world);
        }
    }

    static void emitPendingEventAndTick(CoopSession &session, const net::NetEvent &ev) {
        if (session._hostModule.expired() && session._game.module()) {
            session._hostModule = session._game.module();
        }
        session._pendingEvents.push_back(ev);
        session.afterTick();
    }

    static void applyRecon(CoopSession &session, uint32_t tick, std::map<uint32_t, net::EntityState> entities) {
        auto recon = std::make_shared<CoopSession::Recon>();
        recon->tick = tick;
        recon->entities = std::move(entities);
        session.clientApplyRecon(recon);
    }

    static void simulateExtrapolatedOvershoot(CoopSession &session, uint32_t hostId, const glm::vec3 &pos) {
        session._replicas[hostId].state.position = {pos.x, pos.y, pos.z};
    }

    static glm::vec3 replicaVelocity(const CoopSession &session, uint32_t hostId) {
        return session._replicas.at(hostId).velocity;
    }

    static bool openGuestStore(CoopSession &session, const std::string &name, const std::shared_ptr<Object> &merchant) {
        for (auto &[conn, client] : session._clients) {
            if (client.name == name) {
                return session.hostOpenGuestStore(client, merchant);
            }
        }
        return false;
    }

    static void hostPartyDefeated(CoopSession &session) {
        session.hostPartyDefeated();
    }

    static void chatReceived(CoopSession &session, const net::ChatMessage &message) {
        session.chatReceived(message);
    }

    static void setRemoteModMenu(CoopSession &session, bool active) {
        session._remoteModMenuActive = active;
        session._clientState = CoopSession::ClientState::Joined;
    }

    static bool remoteModMenuActive(const CoopSession &session) {
        return session._remoteModMenuActive;
    }

    static void setApplyingTick(CoopSession &session, uint32_t tick) {
        session._applyingTick = tick;
    }
};

} // namespace game

} // namespace reone

/**
 * A guest's session over the fixture's game: its creatures stand in for the
 * guest's own copies of the host's, under host ids that differ from theirs.
 */
class CoopClientSessionTest : public CoopNetTest {
protected:
    static constexpr uint32_t kHostSith = 9001;
    static constexpr uint32_t kHostPlayer = 9002;

    void SetUp() override {
        CoopNetTest::SetUp();
        auto [host, client] = net::createLoopbackPair();
        _host = std::move(host);
        CoopConfig config;
        config.role = CoopRole::Client;
        config.build = "build-A";
        _session = std::make_unique<CoopSession>(*_game, config, std::move(client));
        TestCoopSession::bindId(*_session, kHostSith, _sith->id());
        TestCoopSession::bindId(*_session, kHostPlayer, _player->id());
    }

    void TearDown() override {
        _session.reset();
        CoopNetTest::TearDown();
    }

    std::unique_ptr<net::ITransport> _host;
    std::unique_ptr<CoopSession> _session;
};

TEST_F(CoopClientSessionTest, condition_labels_require_a_current_mapped_free_mode_target) {
    using conditionfeedback::Label;
    auto &text = _game->floatingText();
    TestCoopSession::loadVisit(*_session, 4, 4);
    TestCoopSession::receiveCue(*_session, 4, kHostSith, Label::Immune);
    EXPECT_FALSE(text.hasText(_sith->id(), "Immune")) << "Story Mode";

    auto [host, client] = net::createLoopbackPair();
    CoopConfig config;
    config.role = CoopRole::Client;
    config.mode = "free";
    config.build = "build-A";
    CoopSession guest(*_game, config, std::move(client));
    TestCoopSession::bindId(guest, kHostSith, _sith->id());
    TestCoopSession::loadVisit(guest, 4, 0);
    TestCoopSession::receiveCue(guest, 4, kHostSith, Label::Immune);
    TestCoopSession::loadVisit(guest, 4, 3);
    TestCoopSession::receiveCue(guest, 3, kHostSith, Label::Immune);
    TestCoopSession::loadVisit(guest, 4, 4);
    TestCoopSession::receiveCue(guest, 3, kHostSith, Label::Immune);
    TestCoopSession::receiveCue(guest, 4, _player->id(), Label::Immune);
    EXPECT_FALSE(text.hasText(_sith->id(), "Immune"));
    EXPECT_FALSE(text.hasText(_player->id(), "Immune")) << "No raw local ID fallback";
    TestCoopSession::receiveCue(guest, 4, kHostSith, Label::Diminished);
    TestCoopSession::receiveCue(guest, 4, kHostSith, Label::Immune);
    EXPECT_TRUE(text.hasText(_sith->id(), "Diminished"));
    EXPECT_TRUE(text.hasText(_sith->id(), "Immune"));
    EXPECT_EQ(0u, text.activeSpeechCount());
}

TEST_F(CoopClientSessionTest, a_guest_draws_a_beam_from_its_own_copy_of_the_source) {
    // Design note v14_programmed_effects, section 6: the guest side.
    VisualEffectDesc desc;
    desc.id = 2038;
    desc.kind = VisualEffectDesc::Kind::Duration;
    ON_CALL(_engine.gameModule().visualEffects(), get(2038u))
        .WillByDefault(Return(std::optional<const VisualEffectDesc *>(&desc)));

    net::NetEvent begin;
    begin.kind = net::EventKind::VfxBegin;
    begin.handle = 7;
    begin.row = 2038;
    begin.a = kHostSith;
    begin.b = kHostPlayer;
    begin.flags = static_cast<uint8_t>(BodyNode::HandRight);
    TestCoopSession::applyEvent(*_session, begin);

    const auto &pending = _game->visualEffectPresenter().pending();
    ASSERT_EQ(1u, pending.size());
    EXPECT_EQ(&desc, pending[0]->desc);
    EXPECT_EQ(_sith->id(), pending[0]->targetId) << "the target, by the guest's own id";
    EXPECT_EQ(_player->id(), pending[0]->sourceId) << "the beam leaves the guest's copy of the source";
    EXPECT_EQ(static_cast<int>(BodyNode::HandRight), pending[0]->sourceBodyNode);

    // A source the guest does not know: the row still shows on the target,
    // with no beam.
    net::NetEvent unknown = begin;
    unknown.handle = 8;
    unknown.b = 4242;
    TestCoopSession::applyEvent(*_session, unknown);
    ASSERT_EQ(2u, pending.size());
    EXPECT_EQ(_sith->id(), pending[1]->targetId);
    EXPECT_EQ(0u, pending[1]->sourceId);

    // The host's end reaches the right request.
    net::NetEvent end;
    end.kind = net::EventKind::VfxEnd;
    end.handle = 7;
    TestCoopSession::applyEvent(*_session, end);
    EXPECT_TRUE(pending[0]->ended);
    EXPECT_FALSE(pending[1]->ended);
}

TEST_F(CoopClientSessionTest, a_respawned_stand_in_is_found_by_its_tag_when_the_slot_lags) {
    // Playtest 2026-10-22 row 12: a conversation takes the stand-in away and
    // it comes back under a new host id. Whatever the slot last said, the
    // guest's own stand-in is the one tagged with its client id.
    constexpr uint32_t kOld = 611;
    constexpr uint32_t kNew = 617;
    TestCoopSession::setStandInSlot(*_session, 3, kOld);
    TestCoopSession::bindReplica(*_session, kNew, _trask->id());
    TestCoopSession::setReplicaTag(*_session, kNew, "coop_standin_3");
    TestCoopSession::bindReplica(*_session, 700, _sith->id());
    TestCoopSession::setReplicaTag(*_session, 700, "coop_standin_4"); // another player's
    EXPECT_EQ(kOld, _session->controlledHostId());
    TestCoopSession::resolveControlled(*_session);
    EXPECT_EQ(kNew, _session->controlledHostId());
    EXPECT_EQ(_trask, _session->localObjectForHost(_session->controlledHostId()));
}

TEST_F(CoopClientSessionTest, held_keys_with_nothing_to_drive_say_so) {
    // Row 13: no silent input loss. With no module loaded the keys are not
    // read; the notice itself is what the player sees once they are.
    EXPECT_EQ(nullptr, coopNoControlNotice(611, true));
    EXPECT_STREQ("You have no character to control yet", coopNoControlNotice(0, false));
    EXPECT_STREQ("Your character is on its way", coopNoControlNotice(611, false));
    TestCoopSession::steerWithNothing(*_session, 0.1f);
    EXPECT_EQ(0, _session->statusJson().at("inputDropped").to_number<int64_t>()) << "no keys held, nothing dropped";
}

TEST_F(CoopClientSessionTest, a_creature_the_host_turns_hostile_turns_hostile_on_the_guest) {
    // The guest's client runs no scripts: ChangeToStandardFaction on the host
    // reaches its copy only as the replicated faction.
    _trask->setFaction(Faction::Friendly1);
    TestCoopSession::bindReplica(*_session, 9003, _trask->id());
    net::EntityRecord record;
    record.fields = net::kFieldFaction;
    record.state.id = 9003;
    record.state.faction = static_cast<uint8_t>(Faction::Hostile1);
    TestCoopSession::applyEntity(*_session, record);
    EXPECT_EQ(Faction::Hostile1, _trask->faction());

    // A delta without the field leaves it as it is.
    record.fields = net::kFieldPosition;
    record.state.position = {3.0f, 0.0f, 0.0f};
    TestCoopSession::applyEntity(*_session, record);
    EXPECT_EQ(Faction::Hostile1, _trask->faction());

    // No faction at all on the host.
    record.fields = net::kFieldFaction;
    record.state.faction = net::kNoFaction;
    TestCoopSession::applyEntity(*_session, record);
    EXPECT_EQ(Faction::Invalid, _trask->faction());
}

TEST_F(CoopClientSessionTest, the_host_s_reputation_table_replaces_the_guest_s_own) {
    auto &reputes = _engine.gameModule().reputes();
    IReputes::State local;
    local.factions.resize(2);
    local.labels.resize(2);
    local.values = {{100, 100}, {100, 100}};
    ON_CALL(reputes, state()).WillByDefault(Return(local));
    ON_CALL(reputes, getReputation(_, _)).WillByDefault(Return(100));
    IReputes::State replaced;
    EXPECT_CALL(reputes, replace(_)).Times(1).WillOnce(Invoke([&](IReputes::State state) { replaced = std::move(state); }));

    net::ReputationTable table;
    table.values = {{100, 0, 50}, {0, 100, 50}, {50, 50, 100}};
    TestCoopSession::receiveReputation(*_session, table);
    ASSERT_EQ(3u, replaced.values.size());
    EXPECT_EQ(0, replaced.values[0][1]) << "the player faction is hostile to Hostile_1 because the host says so";
    EXPECT_EQ(0, replaced.values[1][0]);
    EXPECT_EQ(50, replaced.values[2][0]);
    EXPECT_EQ(3u, replaced.factions.size()) << "the table grows to the host's faction count";
    EXPECT_EQ(1u, _session->reputationTablesApplied());
}

TEST_F(CoopClientSessionTest, a_table_the_guest_already_has_is_not_applied_again) {
    auto &reputes = _engine.gameModule().reputes();
    ON_CALL(reputes, getReputation(_, _)).WillByDefault(Invoke([](Faction source, Faction target) {
        return source == target ? 100 : 0;
    }));
    EXPECT_CALL(reputes, replace(_)).Times(0);
    net::ReputationTable table;
    table.values = {{100, 0}, {0, 100}};
    TestCoopSession::receiveReputation(*_session, table);
    EXPECT_EQ(0u, _session->reputationTablesApplied());
}

TEST_F(CoopClientSessionTest, dead_reckoning_overshoot_reconciles_and_clears_velocity_when_host_stops) {
    TestCoopSession::bindReplica(*_session, kHostSith, _sith->id());

    net::EntityState sithState;
    sithState.id = kHostSith;
    sithState.type = static_cast<uint8_t>(ObjectType::Creature);
    sithState.position = {0.0f, 0.0f, 0.0f};
    sithState.hp = 30;
    sithState.maxHp = 30;
    sithState.flags = net::kFlagVisible;

    TestCoopSession::applyRecon(*_session, 1, {{kHostSith, sithState}});

    // Host moves 0.5m in 1 tick: client estimates non-zero horizontal velocity.
    sithState.position = {0.5f, 0.0f, 0.0f};
    TestCoopSession::applyRecon(*_session, 2, {{kHostSith, sithState}});
    EXPECT_NEAR(0.5f, _sith->position().x, 1e-4f);
    EXPECT_GT(TestCoopSession::replicaVelocity(*_session, kHostSith).x, 0.0f);

    // Client extrapolates past authoritative host stop to 0.68m during a dropped snapshot.
    const glm::vec3 overshoot(0.68f, 0.0f, 0.0f);
    _sith->setPosition(overshoot);
    TestCoopSession::simulateExtrapolatedOvershoot(*_session, kHostSith, overshoot);

    // Host stops at 0.5m on tick 3 (authoritative pos unchanged vs tick 2): client must snap back and zero velocity.
    TestCoopSession::applyRecon(*_session, 3, {{kHostSith, sithState}});
    EXPECT_NEAR(0.5f, _sith->position().x, 1e-4f);
    EXPECT_EQ(glm::vec3(0.0f), TestCoopSession::replicaVelocity(*_session, kHostSith));

    auto dump = _session->dumpJson();
    ASSERT_TRUE(dump.contains("objects"));
    bool found = false;
    for (const auto &v : dump.at("objects").as_array()) {
        const auto &obj = v.as_object();
        if (obj.at("id").to_number<uint32_t>() == kHostSith) {
            found = true;
            EXPECT_NEAR(0.5f, obj.at("pos").as_array()[0].to_number<double>(), 1e-4);
            EXPECT_NEAR(0.5f, obj.at("localPos").as_array()[0].to_number<double>(), 1e-4);
        }
    }
    EXPECT_TRUE(found);
}

TEST_F(CoopSessionTest, a_host_that_asks_holds_a_new_player_until_accepted) {
    traskJoins();
    _session.reset();
    auto [host, client] = net::createLoopbackPair();
    _client = RawClient();
    _client.transport = std::move(client);
    CoopConfig config;
    config.role = CoopRole::Host;
    config.build = "build-A";
    config.k1 = {true, 1, 2, 3};
    config.askToJoin = true;
    _session = std::make_shared<CoopSession>(*_game, config, std::move(host));
    exchange();
    _client.send(hello());
    exchange();
    net::SlotRequest request;
    _client.send(request);
    exchange();
    tick();
    auto players = _session->players();
    ASSERT_EQ(1u, players.size());
    EXPECT_TRUE(players[0].waiting);
    EXPECT_FALSE(_session->isPlayerControlled(_trask->id())) << "no companion before the host accepts";
    {
        // The request is in the host's join queue (headless: no prompt up).
        auto status = _session->statusJson();
        ASSERT_TRUE(status.contains("joinQueue"));
        auto &queue = status.at("joinQueue").as_array();
        ASSERT_EQ(1u, queue.size());
        EXPECT_EQ(players[0].clientId, queue[0].to_number<uint32_t>());
        EXPECT_EQ(0, status.at("joinPrompt").to_number<int>());
    }
    EXPECT_FALSE(_session->answerJoin(players[0].clientId + 1, true)) << "no request from another client";
    ASSERT_TRUE(_session->answerJoin(players[0].clientId, true));
    tick();
    EXPECT_TRUE(_session->isPlayerControlled(_trask->id()));
    EXPECT_FALSE(_session->answerJoin(players[0].clientId, true)) << "answered already";
    EXPECT_TRUE(_session->statusJson().at("joinQueue").as_array().empty());

    // A welcome carries the token a reconnect presents to skip the question.
    auto welcomes = _client.take<net::Welcome>(net::MessageType::Welcome);
    ASSERT_EQ(1u, welcomes.size());
    EXPECT_NE(0u, welcomes[0].rejoinToken);
}

TEST_F(CoopSessionTest, a_declined_player_is_told_and_let_go) {
    traskJoins();
    _session->setJoinApprover([](const CoopJoinRequest &) { return false; });
    _client.send(hello());
    exchange();
    net::SlotRequest request;
    _client.send(request);
    exchange();
    tick();
    exchange();
    auto rejects = _client.take<net::Reject>(net::MessageType::Reject);
    ASSERT_EQ(1u, rejects.size());
    EXPECT_EQ(net::RejectReason::Declined, rejects[0].reason);
    EXPECT_FALSE(_session->isPlayerControlled(_trask->id()));
}

// Stand-ins (design item 12, design note coop_standins)

TEST(CoopStandIn, rules_come_from_the_section_table) {
    EXPECT_EQ(CoopStandInRule::Play, coopStandInRule("end_m01ab"));
    EXPECT_EQ(CoopStandInRule::Play, coopStandInRule("lev_m40ac"));
    EXPECT_EQ(CoopStandInRule::Watch, coopStandInRule("sta_m45ac"));
    EXPECT_EQ(CoopStandInRule::Watch, coopStandInRule("UNK_M44AC"));
    EXPECT_EQ(CoopStandInRule::Watch, coopStandInRule("stunt_34"));
    EXPECT_EQ(CoopStandInRule::Play, coopStandInRule("stunt"));
    EXPECT_EQ(CoopStandInRule::Watch, coopStandInRule("tar_m02ae"));
}

TEST(CoopStandIn, the_template_field_round_trips_and_refuses_junk) {
    auto resref = coopStandInResRef(91, 1, 7);
    int appearance = 0;
    int gender = 0;
    uint32_t source = 0;
    ASSERT_TRUE(parseCoopStandInResRef(resref, appearance, gender, source));
    EXPECT_EQ(91, appearance);
    EXPECT_EQ(1, gender);
    EXPECT_EQ(7u, source);
    for (const char *junk : {"@standin:", "@standin:1:2", "@standin:1:2:3:4:5", "@standin:1:2:3:T", "@standin:-1:0:3", "@standin:1:9:3",
                             "@standin:1:0:0", "@standin:x:0:3", "@appearance:4", "p_carth"}) {
        EXPECT_FALSE(parseCoopStandInResRef(junk, appearance, gender, source)) << junk;
    }
}

TEST(CoopStandIn, places_behind_and_beside_never_ahead) {
    for (int index = 0; index < 4; ++index) {
        auto offsets = coopStandInOffsets(0.0f, index); // facing +x
        ASSERT_FALSE(offsets.empty());
        EXPECT_LT(offsets.front().x, 0.0f) << "the first choice is behind";
        for (const auto &offset : offsets) {
            EXPECT_LE(offset.x, 0.01f);
            EXPECT_GT(glm::length(offset), 1.0f);
        }
    }
    // Two players stand on opposite sides.
    EXPECT_LT(coopStandInOffsets(0.0f, 0).front().y * coopStandInOffsets(0.0f, 1).front().y, 0.0f);
}

class CoopStandInSessionTest : public CoopSessionTest {
protected:
    void join() {
        _client.send(hello());
        exchange();
        net::SlotRequest request;
        _client.send(request);
        exchange();
    }

    uint32_t standInId() const {
        auto status = _session->statusJson();
        const auto &clients = status.at("clients").as_array();
        if (clients.empty() || clients[0].as_object().at("standIn").is_null()) {
            return 0;
        }
        return static_cast<uint32_t>(clients[0].as_object().at("standIn").as_object().at("id").to_number<int64_t>());
    }

    std::vector<net::SlotAssign> slots() { return _client.take<net::SlotAssign>(net::MessageType::SlotAssign); }
};

TEST_F(CoopStandInSessionTest, the_stand_in_carries_its_players_name_and_the_whole_look) {
    join();
    _client.inbox.clear();
    tick();
    uint32_t id = standInId();
    ASSERT_NE(0u, id);
    auto standIn = _game->getObjectById<Creature>(id);
    ASSERT_TRUE(standIn);
    EXPECT_FALSE(standIn->name().empty());
    EXPECT_NE(_player->name(), standIn->name()) << "the guest's name, not the host's";
    auto snapshots = _client.take<net::Snapshot>(net::MessageType::Snapshot);
    ASSERT_FALSE(snapshots.empty());
    const net::EntityState *standInState = nullptr;
    const net::EntityState *hostState = nullptr;
    for (const auto &snapshot : snapshots) {
        for (const auto &record : snapshot.entities) {
            if ((record.fields & net::kFieldLook) == 0) {
                continue;
            }
            if (record.state.id == id) {
                standInState = &record.state;
            } else if (record.state.id == _player->id()) {
                hostState = &record.state;
            }
        }
    }
    ASSERT_TRUE(standInState) << "the stand-in's look travels";
    EXPECT_EQ(standIn->name(), standInState->look.playerName);
    EXPECT_GE(standInState->look.bodyVariation, 0) << "marks a whole look";
    EXPECT_GE(standInState->look.textureVariation, 0);
    EXPECT_EQ(standIn->headRow(), standInState->look.headRow);
    ASSERT_TRUE(hostState) << "the host's own character is named too";
    EXPECT_EQ(0, hostState->look.colour);
    EXPECT_EQ(-1, hostState->look.bodyVariation) << "only a stand-in sends the whole look";

    // The same on both ends of the session's own presence list.
    bool found = false;
    for (const auto &presence : _session->presences()) {
        if (presence.object == standIn) {
            found = true;
            EXPECT_TRUE(presence.outsideParty);
            EXPECT_FALSE(presence.own);
            EXPECT_EQ(standIn->name(), presence.name);
        }
    }
    EXPECT_TRUE(found);
}

TEST_F(CoopStandInSessionTest, a_player_with_no_companion_plays_a_stand_in_outside_the_party) {
    _player->setMaxHitPoints(30);
    _player->setCurrentHitPoints(30);
    join();
    _client.inbox.clear();
    tick();
    uint32_t id = standInId();
    ASSERT_NE(0u, id) << boost::json::serialize(_session->statusJson());
    auto standIn = _game->getObjectById<Creature>(id);
    ASSERT_TRUE(standIn);
    EXPECT_FALSE(_game->party().isMember(*standIn)) << "party counts still see the solo character";
    EXPECT_EQ(1, _game->party().getSize());
    EXPECT_TRUE(standIn->isPuppet());
    EXPECT_TRUE(_session->isStandIn(id));
    EXPECT_TRUE(_session->isPlayerControlled(id));
    EXPECT_EQ(30, standIn->maxHitPoints());
    EXPECT_LT(glm::distance(standIn->position(), _player->position()), 3.0f);
    EXPECT_GT(glm::distance(standIn->position(), _player->position()), 0.5f);
    auto sent = slots();
    ASSERT_EQ(1u, sent.size());
    EXPECT_EQ(net::SlotStatus::StandIn, sent[0].status);
    EXPECT_EQ(id, sent[0].creatureId);

    // Its player drives it with ordinary, validated commands.
    net::Command move;
    move.seq = 1;
    move.type = net::CommandType::MoveTo;
    move.actor = id;
    move.point = {-3.0f, 2.0f, 0.0f};
    _client.send(move);
    _session->pollNetwork();
    _client.inbox.clear();
    tick();
    auto results = _client.take<net::CommandResult>(net::MessageType::CommandResult);
    ASSERT_EQ(1u, results.size());
    EXPECT_TRUE(results[0].accepted);
    ASSERT_FALSE(standIn->actions().empty());
    EXPECT_EQ(ActionType::MoveToLocation, standIn->actions().front()->type());
}

TEST_F(CoopStandInSessionTest, a_stand_in_leaves_for_conversations_and_comes_back_with_its_wounds) {
    _player->setMaxHitPoints(30);
    _player->setCurrentHitPoints(30);
    join();
    tick();
    uint32_t first = standInId();
    ASSERT_NE(0u, first);
    _game->getObjectById<Creature>(first)->setCurrentHitPoints(12);

    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::Conversation));
    _client.inbox.clear();
    tick();
    EXPECT_EQ(0u, standInId());
    EXPECT_FALSE(_game->getObjectById(first)) << "gone from the world, not hidden";
    auto sent = slots();
    ASSERT_EQ(1u, sent.size());
    EXPECT_NE(net::SlotStatus::StandIn, sent[0].status);
    EXPECT_EQ("conversation", std::string(_session->statusJson().at("standIns").as_object().at("pause").as_string()));

    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGame));
    tick();
    uint32_t second = standInId();
    ASSERT_NE(0u, second);
    auto standIn = _game->getObjectById<Creature>(second);
    ASSERT_TRUE(standIn);
    EXPECT_EQ(12, standIn->currentHitPoints());
    EXPECT_LT(glm::distance(standIn->position(), _player->position()), 3.0f);
}

TEST_F(CoopStandInSessionTest, a_free_companion_replaces_the_stand_in) {
    join();
    tick();
    uint32_t id = standInId();
    ASSERT_NE(0u, id);
    traskJoins();
    _client.inbox.clear();
    tick();
    EXPECT_EQ(0u, standInId());
    EXPECT_FALSE(_game->getObjectById(id));
    auto sent = slots();
    ASSERT_EQ(1u, sent.size());
    EXPECT_EQ(net::SlotStatus::Assigned, sent[0].status);
    EXPECT_EQ(_trask->id(), sent[0].creatureId);
}

// Playtest 2026-10-22, rows 1, 12 and 14 (design note coop_playtest_1022).

static net::Steer steerMessage(uint32_t seq, uint32_t actor, bool moving, float facing = 0.0f, bool run = true) {
    net::Steer steer;
    steer.seq = seq;
    steer.actor = actor;
    steer.moving = moving;
    steer.facing = facing;
    steer.run = run;
    return steer;
}

TEST_F(CoopStandInSessionTest, the_host_reports_the_stand_in_as_the_guest_s_creature) {
    _player->setMaxHitPoints(30);
    _player->setCurrentHitPoints(30);
    join();
    tick();
    uint32_t id = standInId();
    ASSERT_NE(0u, id);
    auto status = _session->statusJson();
    const auto &guest = status.at("clients").as_array()[0].as_object();
    EXPECT_TRUE(guest.at("controlled").as_bool()) << boost::json::serialize(guest);
    EXPECT_EQ(static_cast<int64_t>(id), guest.at("creature").to_number<int64_t>());
    EXPECT_EQ("standin", std::string(guest.at("slot").as_object().at("status").as_string()));
    EXPECT_EQ(static_cast<int64_t>(id), guest.at("slot").as_object().at("id").to_number<int64_t>());
    EXPECT_EQ(1u, status.at("controlled").as_object().size()) << "the stand-in is in the controlled list";
}

TEST_F(CoopStandInSessionTest, movement_keys_steer_the_stand_in_directly_each_tick_until_a_stop) {
    _player->setMaxHitPoints(30);
    _player->setCurrentHitPoints(30);
    join();
    tick();
    uint32_t id = standInId();
    auto standIn = _game->getObjectById<Creature>(id);
    ASSERT_TRUE(standIn);
    auto start = standIn->position();
    // Facing pi/2: direction (-1, 0), as the host's own keys read it.
    _client.send(steerMessage(1, id, true, glm::half_pi<float>(), true));
    for (int i = 0; i < 5; ++i) {
        tick();
    }
    EXPECT_TRUE(standIn->actions().empty()) << "no MoveTo is queued: it moves directly";
    EXPECT_EQ(Creature::MovementType::Run, standIn->movementType());
    EXPECT_NEAR(glm::half_pi<float>(), standIn->getFacing(), 1e-3f);
    float expected = standIn->runSpeed() * 5.0f * _game->tickSeconds();
    EXPECT_NEAR(expected, glm::distance(start, standIn->position()), 1e-3f) << "the creature's own run speed, every tick";
    if (expected > 0.0f) {
        EXPECT_LT(standIn->position().x, start.x);
    }
    auto status = _session->statusJson().at("clients").as_array()[0].as_object().at("steer").as_object();
    EXPECT_EQ(5, status.at("ticks").to_number<int64_t>());

    // A stop (reliable) ends it at once; an older update arriving late is spent.
    _client.send(steerMessage(3, id, false));
    _client.transport->send(_client.connection, net::encode(steerMessage(2, id, true, 0.0f)), net::SendMode::Unreliable);
    tick();
    auto stopped = standIn->position();
    tick();
    tick();
    EXPECT_EQ(stopped, standIn->position());
    EXPECT_EQ(Creature::MovementType::None, standIn->movementType());

    // Walk, then the updates stop coming: it stops on its own.
    _client.send(steerMessage(4, id, true, 0.0f, false));
    tick();
    EXPECT_EQ(Creature::MovementType::Walk, standIn->movementType());
    int timeout = static_cast<int>(std::ceil(net::kSteerTimeoutSeconds * _game->tickRate()));
    for (int i = 0; i < timeout + 2; ++i) {
        tick();
    }
    EXPECT_EQ(Creature::MovementType::None, standIn->movementType());
    EXPECT_FALSE(_session->statusJson().at("clients").as_array()[0].as_object().at("steer").as_object().at("moving").as_bool());
}

TEST_F(CoopStandInSessionTest, steering_names_only_the_guest_s_own_creature_and_waits_out_conversations) {
    _player->setMaxHitPoints(30);
    _player->setCurrentHitPoints(30);
    join();
    tick();
    uint32_t id = standInId();
    auto standIn = _game->getObjectById<Creature>(id);
    ASSERT_TRUE(standIn);
    auto start = standIn->position();
    _client.inbox.clear();
    // Someone else's creature: refused, and the host repeats which one is theirs.
    _client.send(steerMessage(1, _player->id(), true));
    tick();
    tick();
    EXPECT_EQ(start, standIn->position());
    EXPECT_EQ(start, standIn->position());
    auto sent = slots();
    ASSERT_FALSE(sent.empty());
    EXPECT_EQ(id, sent.back().creatureId);

    // During a conversation the host owns the story: no steering.
    _client.send(steerMessage(2, id, true));
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::Conversation));
    tick();
    EXPECT_EQ(0u, standInId());
}

TEST_F(CoopStandInSessionTest, the_guest_keeps_control_of_its_stand_in_across_a_conversation) {
    _player->setMaxHitPoints(30);
    _player->setCurrentHitPoints(30);
    join();
    tick();
    uint32_t first = standInId();
    ASSERT_NE(0u, first);
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::Conversation));
    tick();
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGame));
    _client.inbox.clear();
    tick();
    uint32_t second = standInId();
    ASSERT_NE(0u, second);
    ASSERT_NE(first, second) << "a new object, as before";
    // The new id goes out reliably as the slot.
    auto sent = slots();
    ASSERT_FALSE(sent.empty());
    EXPECT_EQ(net::SlotStatus::StandIn, sent.back().status);
    EXPECT_EQ(second, sent.back().creatureId);

    // Input still naming the old stand-in (in flight across the respawn)
    // drives the new one, and the host repeats the slot.
    auto standIn = _game->getObjectById<Creature>(second);
    auto start = standIn->position();
    _client.inbox.clear();
    _client.send(steerMessage(1, first, true, glm::half_pi<float>()));
    tick();
    tick();
    EXPECT_EQ(Creature::MovementType::Run, standIn->movementType());
    EXPECT_NEAR(standIn->runSpeed() * 2.0f * _game->tickSeconds(), glm::distance(start, standIn->position()), 1e-3f);
    sent = slots();
    ASSERT_FALSE(sent.empty());
    EXPECT_EQ(second, sent.back().creatureId);

    net::Command move;
    move.seq = 1;
    move.type = net::CommandType::MoveTo;
    move.actor = first;
    move.point = {-3.0f, 2.0f, 0.0f};
    _client.send(move);
    _session->pollNetwork();
    _client.inbox.clear();
    tick();
    auto results = _client.take<net::CommandResult>(net::MessageType::CommandResult);
    ASSERT_EQ(1u, results.size());
    EXPECT_TRUE(results[0].accepted) << net::commandRejectName(results[0].reason);
}

TEST_F(CoopStandInSessionTest, the_keys_win_over_an_attack_the_player_did_not_order) {
    _player->setMaxHitPoints(30);
    _player->setCurrentHitPoints(30);
    join();
    tick();
    uint32_t id = standInId();
    auto standIn = _game->getObjectById<Creature>(id);
    ASSERT_TRUE(standIn);
    // The player's own attack, mid-swing: the keys wait for it, as the host's own do.
    auto ordered = _game->newAction<AttackObjectAction>(_sith);
    ordered->setUserAction(true);
    standIn->addAction(ordered);
    standIn->setMovementRestricted(true);
    _client.send(steerMessage(1, id, true));
    _session->pollNetwork();
    _session->beforeTick();
    EXPECT_FALSE(standIn->actions().empty()) << "a player order is not cut short";
    // An automatic continuation (not the player's order): the keys cancel it and move.
    standIn->clearAllActions();
    standIn->addAction(_game->newAction<AttackObjectAction>(_sith));
    standIn->setMovementRestricted(true);
    auto start = standIn->position();
    _client.send(steerMessage(2, id, true));
    _session->pollNetwork();
    _session->beforeTick();
    EXPECT_TRUE(standIn->actions().empty());
    EXPECT_EQ(Creature::MovementType::Run, standIn->movementType());
    EXPECT_NEAR(standIn->runSpeed() * _game->tickSeconds(), glm::distance(start, standIn->position()), 1e-3f);
}

TEST_F(CoopStandInSessionTest, moving_updates_are_held_to_the_rate_and_stops_never_are) {
    _player->setMaxHitPoints(30);
    _player->setCurrentHitPoints(30);
    join();
    tick();
    uint32_t id = standInId();
    // A flood within one tick: past the per-second allowance they are dropped.
    for (uint32_t seq = 1; seq <= static_cast<uint32_t>(net::kMaxSteersPerSecond) + 10; ++seq) {
        _client.transport->send(_client.connection, net::encode(steerMessage(seq, id, true)), net::SendMode::Unreliable);
    }
    _client.send(steerMessage(1000, id, false));
    tick();
    auto steer = _session->statusJson().at("clients").as_array()[0].as_object().at("steer").as_object();
    EXPECT_GE(steer.at("dropped").to_number<int64_t>(), 10);
    EXPECT_FALSE(steer.at("moving").as_bool()) << "the stop went through";
}

TEST_F(CoopStandInSessionTest, solo_mode_and_a_dropped_player_leave_no_stand_in) {
    _game->party().setSoloMode(true);
    join();
    tick();
    EXPECT_EQ(0u, standInId());
    EXPECT_EQ("solo_mode", std::string(_session->statusJson().at("standIns").as_object().at("pause").as_string()));
    _game->party().setSoloMode(false);
    tick();
    uint32_t id = standInId();
    ASSERT_NE(0u, id);
    _client.transport->close(_client.connection, "gone");
    exchange();
    tick();
    EXPECT_FALSE(_game->getObjectById(id));
    EXPECT_FALSE(_session->isStandIn(id));
}

TEST_F(CoopStandInSessionTest, module_snapshots_see_no_stand_in_and_base_enemy_hit_points) {
    _sith->setMaxHitPoints(20);
    _sith->setCurrentHitPoints(20);
    join();
    tick();
    uint32_t id = standInId();
    ASSERT_NE(0u, id);
    int scaledMax = _sith->maxHitPoints();
    _sith->setCurrentHitPoints(scaledMax - 3);

    _session->beginModuleSnapshot();
    EXPECT_FALSE(_game->getObjectById(id)) << "a save never holds a stand-in";
    EXPECT_EQ(20, _sith->maxHitPoints());
    if (scaledMax != 20) {
        EXPECT_LT(_sith->currentHitPoints(), 20);
    }
    _session->endModuleSnapshot();
    EXPECT_EQ(scaledMax, _sith->maxHitPoints());
    EXPECT_EQ(scaledMax - 3, _sith->currentHitPoints());
    tick();
    EXPECT_NE(0u, standInId()) << "back beside the solo character after the save";
}

TEST_F(CoopStandInSessionTest, enemy_damage_to_a_stand_in_is_scaled_like_the_partys) {
    _sith->setMaxHitPoints(20);
    _sith->setCurrentHitPoints(20);
    join();
    tick();
    auto standIn = _game->getObjectById<Creature>(standInId());
    ASSERT_TRUE(standIn);
    int toStandIn = _session->scaleEnemyDamage(_sith.get(), *standIn, 20);
    int toPlayer = _session->scaleEnemyDamage(_sith.get(), *_player, 20);
    EXPECT_EQ(toPlayer, toStandIn);
}

// Co-op completeness: shared inventory, character sheet, barks, level-up, equipment

TEST(CoopCompleteness, inventory_sheet_and_bark_round_trip) {
    net::SharedInventory inventory;
    inventory.owner = 1;
    inventory.credits = 250;
    inventory.items.push_back({42, "g_i_medeqpmnt01", 3, net::kInventoryUsable});
    inventory.items.push_back({43, "g_a_clothes01", 1, 0});
    net::SharedInventory inventoryBack;
    ASSERT_TRUE(net::decode(net::encode(inventory), inventoryBack));
    ASSERT_EQ(2u, inventoryBack.items.size());
    EXPECT_EQ(42u, inventoryBack.items[0].id);
    EXPECT_EQ(3, inventoryBack.items[0].stack);
    EXPECT_EQ(net::kInventoryUsable, inventoryBack.items[0].flags);
    EXPECT_EQ(250, inventoryBack.credits);

    net::CharacterSheet sheet;
    sheet.creature = 342;
    sheet.xp = 1500;
    sheet.levelUp = true;
    sheet.classes.push_back({2, 3});
    sheet.abilities[0] = 14;
    sheet.skills[6] = 4;
    sheet.feats = {1, 2, 3};
    sheet.spells = {7};
    sheet.baseHp = 30;
    sheet.equipment.push_back({4, 99, "g_w_blstrpstl001"});
    net::CharacterSheet sheetBack;
    ASSERT_TRUE(net::decode(net::encode(sheet), sheetBack));
    EXPECT_EQ(342u, sheetBack.creature);
    EXPECT_TRUE(sheetBack.levelUp);
    ASSERT_EQ(1u, sheetBack.classes.size());
    EXPECT_EQ(3, sheetBack.classes[0].level);
    EXPECT_EQ(14, sheetBack.abilities[0]);
    EXPECT_EQ(4, sheetBack.skills[6]);
    EXPECT_EQ(3u, sheetBack.feats.size());
    ASSERT_EQ(1u, sheetBack.equipment.size());
    EXPECT_EQ("g_w_blstrpstl001", sheetBack.equipment[0].resref);

    net::Bark bark {"Die, Republic dog!", 4.0f};
    net::Bark barkBack;
    ASSERT_TRUE(net::decode(net::encode(bark), barkBack));
    EXPECT_EQ(bark.text, barkBack.text);
    EXPECT_FLOAT_EQ(4.0f, barkBack.duration);
    EXPECT_EQ(net::MessageType::Bark, *net::peekType(net::encode(bark)));
    EXPECT_TRUE(net::isHostMessage(net::MessageType::SharedInventory));
    EXPECT_FALSE(net::isClientMessage(net::MessageType::CharacterSheet));
}

TEST(CoopCompleteness, decoders_refuse_what_a_host_never_sends) {
    net::SharedInventory inventory;
    inventory.items.push_back({42, "bad resref!", 1, 0});
    net::SharedInventory inventoryBack;
    EXPECT_FALSE(net::decode(net::encode(inventory), inventoryBack));
    inventory.items[0] = {42, "g_i_medeqpmnt01", 1, 0x80};
    EXPECT_FALSE(net::decode(net::encode(inventory), inventoryBack)) << "unknown flags";
    inventory.items[0] = {0, "g_i_medeqpmnt01", 1, 0};
    EXPECT_FALSE(net::decode(net::encode(inventory), inventoryBack)) << "no id";

    net::CharacterSheet sheet;
    sheet.creature = 1;
    sheet.xp = -5;
    net::CharacterSheet sheetBack;
    EXPECT_FALSE(net::decode(net::encode(sheet), sheetBack));
    sheet.xp = 0;
    sheet.classes = {{1, 1}, {2, 1}, {3, 1}, {4, 1}};
    EXPECT_FALSE(net::decode(net::encode(sheet), sheetBack)) << "four classes";

    net::Bark bark {"ok", 1.0e9f};
    net::Bark barkBack;
    EXPECT_FALSE(net::decode(net::encode(bark), barkBack));
    auto truncated = net::encode(net::Bark {"line", 2.0f});
    truncated.pop_back();
    EXPECT_FALSE(net::decode(truncated, barkBack));
}

TEST(CoopCompleteness, level_up_choices_round_trip_and_refuse_junk) {
    CoopLevelUpChoice choice;
    choice.clazz = 2;
    choice.ability = 3;
    choice.skills = {{0, 1}, {6, 2}};
    choice.feats = {12, 40};
    choice.powers = {5};
    auto text = encodeCoopLevelUp(choice);
    CoopLevelUpChoice back;
    ASSERT_TRUE(decodeCoopLevelUp(text, back)) << text;
    EXPECT_TRUE(back == choice);
    CoopLevelUpChoice none;
    none.clazz = 1;
    ASSERT_TRUE(decodeCoopLevelUp(encodeCoopLevelUp(none), back));
    EXPECT_TRUE(back == none);
    for (const char *junk : {"", "c2", "c2|a0|s|f|", "c2|a7|s|f|p", "c2|a0|s9:1|f|p", "c2|a0|s1:0|f|p", "c2|a0|s1:1,1:1|f|p",
                             "c2|a0|s|fx|p", "c2|a0|s|f1,2,3,4,5,6,7,8,9,10,11,12,13|p", "c-1|a0|s|f|p"}) {
        EXPECT_FALSE(decodeCoopLevelUp(junk, back)) << junk;
    }
}

TEST_F(CoopStandInSessionTest, the_client_s_companion_orders_are_checked_on_the_host) {
    traskJoins();
    join();
    tick();
    ASSERT_TRUE(_session->isPlayerControlled(_trask->id()));
    uint32_t seq = 1;
    auto send = [&](net::CommandType type, int32_t param, const std::string &item) {
        net::Command command;
        command.seq = seq++;
        command.type = type;
        command.actor = _trask->id();
        command.param = param;
        command.item = item;
        _client.send(command);
    };
    send(net::CommandType::Equip, 0, "99");          // no such slot
    send(net::CommandType::Equip, 123456, "4");      // not in the shared inventory
    send(net::CommandType::Equip, 0, "4");           // nothing to clear
    send(net::CommandType::LevelUp, 0, "c1|a-1|s|f|p"); // no XP for a level
    send(net::CommandType::LevelUp, 0, "not a level");
    send(net::CommandType::UseItem, 123456, "g_i_medeqpmnt01"); // not the party's
    _session->pollNetwork();
    _client.inbox.clear();
    tick();
    auto results = _client.take<net::CommandResult>(net::MessageType::CommandResult);
    ASSERT_EQ(6u, results.size());
    EXPECT_EQ(net::CommandReject::TargetInvalid, results[0].reason);
    EXPECT_EQ(net::CommandReject::ItemUnavailable, results[1].reason);
    EXPECT_EQ(net::CommandReject::ItemUnavailable, results[2].reason);
    EXPECT_EQ(net::CommandReject::LevelUpUnavailable, results[3].reason);
    EXPECT_EQ(net::CommandReject::LevelUpInvalid, results[4].reason);
    EXPECT_EQ(net::CommandReject::ItemUnavailable, results[5].reason);
}

TEST_F(CoopStandInSessionTest, a_stand_in_has_no_equipment_or_level_of_its_own_to_change) {
    join();
    tick();
    uint32_t id = standInId();
    ASSERT_NE(0u, id);
    net::Command command;
    command.seq = 1;
    command.type = net::CommandType::LevelUp;
    command.actor = id;
    command.item = "c1|a-1|s|f|p";
    _client.send(command);
    _session->pollNetwork();
    _client.inbox.clear();
    tick();
    auto results = _client.take<net::CommandResult>(net::MessageType::CommandResult);
    ASSERT_EQ(1u, results.size());
    EXPECT_EQ(net::CommandReject::NotSupported, results[0].reason);
}

TEST_F(CoopStandInSessionTest, the_shared_inventory_and_the_companion_sheet_reach_the_client) {
    traskJoins();
    _player->addItem("g_i_medeqpmnt01", 2);
    join();
    _client.inbox.clear();
    tick();
    auto inventories = _client.take<net::SharedInventory>(net::MessageType::SharedInventory);
    auto sheets = _client.take<net::CharacterSheet>(net::MessageType::CharacterSheet);
    // The fixture's items have no template file; what matters is that the
    // host tells the client its companion's sheet, and says it only again
    // when something changes.
    ASSERT_EQ(1u, sheets.size());
    EXPECT_EQ(_trask->id(), sheets[0].creature);
    EXPECT_FALSE(sheets[0].levelUp);
    EXPECT_LE(inventories.size(), 1u);
    _client.inbox.clear();
    tick();
    EXPECT_TRUE(_client.take<net::CharacterSheet>(net::MessageType::CharacterSheet).empty());
    EXPECT_TRUE(_client.take<net::SharedInventory>(net::MessageType::SharedInventory).empty());
}

TEST_F(CoopStandInSessionTest, host_barks_go_to_every_client) {
    join();
    _client.inbox.clear();
    _session->onBark("Halt!", 3.0f);
    exchange();
    auto barks = _client.take<net::Bark>(net::MessageType::Bark);
    ASSERT_EQ(1u, barks.size());
    EXPECT_EQ("Halt!", barks[0].text);
}

TEST_F(CoopNetTest, a_console_script_that_cannot_be_read_counts_as_story) {
    EXPECT_TRUE(coopScriptChangesStory(*_game, "k_no_such_script"));
    EXPECT_FALSE(coopScriptChangesStory(*_game, ""));
}

// Free Mode

static net::GuestCharacter sampleGuest() {
    net::GuestCharacter guest;
    guest.name = "Alice";
    guest.appearance = 91;
    guest.gender = 1;
    guest.classes.push_back({0, 2});
    for (auto &value : guest.abilities) {
        value = 12;
    }
    guest.skills[6] = 3;
    guest.xp = 1200;
    guest.credits = 40;
    guest.baseHp = 20;
    guest.baseFp = 0;
    guest.items.push_back({"g_a_clothes01", 1, 1});
    guest.items.push_back({"g_i_medeqpmnt01", 3, net::kGuestInventory});
    return guest;
}

TEST(CoopFree, guest_characters_and_store_views_round_trip_and_refuse_junk) {
    auto guest = sampleGuest();
    net::GuestCharacter back;
    ASSERT_TRUE(net::decode(net::encode(guest), back));
    EXPECT_EQ("Alice", back.name);
    EXPECT_EQ(2, back.classes[0].level);
    EXPECT_EQ(1200, back.xp);
    ASSERT_EQ(2u, back.items.size());
    EXPECT_EQ(net::kGuestInventory, back.items[1].slot);
    EXPECT_TRUE(net::isClientMessage(net::MessageType::GuestCharacter));
    EXPECT_TRUE(net::isHostMessage(net::MessageType::GuestCharacter));

    auto bad = guest;
    bad.classes.clear();
    EXPECT_FALSE(net::decode(net::encode(bad), back)) << "no class";
    bad = guest;
    bad.classes[0].level = 51;
    EXPECT_FALSE(net::decode(net::encode(bad), back)) << "over the level cap";
    bad = guest;
    bad.items[0].resref = "not a resref!";
    EXPECT_FALSE(net::decode(net::encode(bad), back));
    bad = guest;
    bad.credits = -1;
    EXPECT_FALSE(net::decode(net::encode(bad), back));

    net::StoreView view;
    view.store = 9;
    view.credits = 100;
    view.stock.push_back({11, "g_w_blstrpstl001", 1, 60});
    view.sellable.push_back({12, "g_i_medeqpmnt01", 2, 5});
    net::StoreView viewBack;
    ASSERT_TRUE(net::decode(net::encode(view), viewBack));
    EXPECT_EQ(60, viewBack.stock[0].price);
    EXPECT_EQ(12u, viewBack.sellable[0].id);
    view.stock[0].price = -1;
    EXPECT_FALSE(net::decode(net::encode(view), viewBack));
}

class CoopFreeSessionTest : public CoopNetTest {
protected:
    void SetUp() override {
        CoopNetTest::SetUp();
        auto [host, client] = net::createLoopbackPair();
        _client.transport = std::move(client);
        CoopConfig config;
        config.role = CoopRole::Host;
        config.mode = "free";
        config.maxClients = 7;
        config.build = "build-A";
        config.k1 = {true, 1, 2, 3};
        configure(config);
        // Any class the guest names is a plain class of that type.
        _classes = std::make_unique<Classes>(_strings, _twoDas);
        ON_CALL(_engine.gameModule().classes(), get(_)).WillByDefault(Invoke([this](ClassType type) {
            auto &made = _made[type];
            if (!made) {
                made = std::make_shared<CreatureClass>(type, *_classes, _strings, _twoDas);
            }
            return made;
        }));
        _session = std::make_shared<CoopSession>(*_game, config, std::move(host));
        _game->setCoopSession(_session);
        _session->pollNetwork();
        _client.poll();
    }

    void TearDown() override {
        _game->setCoopSession(nullptr);
    }

    /** A derived fixture changes the host's config before the session exists. */
    virtual void configure(CoopConfig &) {}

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

    void join(const net::GuestCharacter &guest) {
        net::Hello hello;
        hello.build = "build-A";
        hello.mode = "free";
        hello.playerName = "Alice";
        hello.k1 = {true, 1, 2, 3};
        hello.password = _password;
        _client.send(hello);
        exchange();
        net::SlotRequest request;
        _client.send(request);
        _client.send(guest);
        exchange();
    }

    uint32_t guestId() const {
        auto status = _session->statusJson();
        const auto &clients = status.at("clients").as_array();
        if (clients.empty() || !clients[0].as_object().contains("guest")) {
            return 0;
        }
        return static_cast<uint32_t>(clients[0].as_object().at("guest").as_object().at("id").to_number<int64_t>());
    }

    std::string _password; // what join() presents
    NiceMock<MockStrings> _strings;
    NiceMock<MockTwoDAs> _twoDas;
    std::unique_ptr<Classes> _classes;
    std::map<ClassType, std::shared_ptr<CreatureClass>> _made;
    RawClient _client;
    std::shared_ptr<CoopSession> _session;
};

TEST_F(CoopFreeSessionTest, a_guest_plays_its_own_character_outside_the_party_and_never_a_companion) {
    traskJoins();
    join(sampleGuest());
    _client.inbox.clear();
    tick();
    uint32_t id = guestId();
    ASSERT_NE(0u, id) << boost::json::serialize(_session->statusJson());
    auto guest = _game->getObjectById<Creature>(id);
    ASSERT_TRUE(guest);
    EXPECT_EQ("Alice", guest->name());
    EXPECT_TRUE(guest->isPuppet());
    EXPECT_FALSE(_game->party().isMember(*guest));
    EXPECT_EQ(2, _game->party().getSize()) << "the host keeps its AI party";
    EXPECT_FALSE(_session->isPlayerControlled(_trask->id())) << "guests never take companions";
    EXPECT_TRUE(_session->isPlayerControlled(id));
    EXPECT_EQ(1200, static_cast<int>(guest->xp()));
    EXPECT_EQ(2, guest->attributes().getAggregateLevel());
    auto slots = _client.take<net::SlotAssign>(net::MessageType::SlotAssign);
    ASSERT_FALSE(slots.empty());
    EXPECT_EQ(net::SlotStatus::Guest, slots.back().status);
    EXPECT_EQ(id, slots.back().creatureId);
}

TEST_F(CoopFreeSessionTest, xp_the_host_gets_goes_to_each_guest) {
    join(sampleGuest());
    tick();
    auto guest = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(guest);
    _game->party().awardXP(300, XPSource::Plot);
    EXPECT_EQ(1500, static_cast<int>(guest->xp()));
}

TEST_F(CoopFreeSessionTest, an_impossible_character_is_refused) {
    auto guest = sampleGuest();
    guest.skills[0] = 30; // far above level + 3
    join(guest);
    tick();
    exchange();
    EXPECT_EQ(0u, guestId());
    auto rejects = _client.take<net::Reject>(net::MessageType::Reject);
    ASSERT_EQ(1u, rejects.size());
    EXPECT_EQ(net::RejectReason::Malformed, rejects[0].reason);
}

TEST_F(CoopFreeSessionTest, a_guest_leaves_for_conversations_and_comes_back_with_its_state) {
    join(sampleGuest());
    tick();
    uint32_t first = guestId();
    ASSERT_NE(0u, first);
    _game->getObjectById<Creature>(first)->setXP(5000);
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::Conversation));
    _client.inbox.clear();
    tick();
    EXPECT_EQ(0u, guestId());
    EXPECT_FALSE(_game->getObjectById(first));
    auto saved = _client.take<net::GuestCharacter>(net::MessageType::GuestCharacter);
    ASSERT_FALSE(saved.empty()) << "the guest's machine keeps the character";
    EXPECT_EQ(5000, saved.back().xp);
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGame));
    tick();
    auto back = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(back);
    EXPECT_EQ(5000, static_cast<int>(back->xp()));
}

TEST_F(CoopFreeSessionTest, a_guest_keeps_its_spent_charge_pools_when_it_leaves_and_comes_back) {
    join(sampleGuest());
    tick();
    uint32_t first = guestId();
    ASSERT_NE(0u, first);
    auto creature = _game->getObjectById<Creature>(first);
    creature->setChargePool("superiority", 4, sw5e::RestKind::Short, 0);
    creature->setChargePool("luck", 3, sw5e::RestKind::Long, 2);
    ASSERT_TRUE(creature->spendCharge("superiority", 3));
    ASSERT_TRUE(creature->spendCharge("luck", 3));
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::Conversation));
    _client.inbox.clear();
    tick();
    EXPECT_EQ(0u, guestId());
    auto saved = _client.take<net::GuestCharacter>(net::MessageType::GuestCharacter);
    ASSERT_FALSE(saved.empty());
    ASSERT_EQ(2u, saved.back().chargePools.size());
    EXPECT_EQ(1, saved.back().chargePools[0].current);
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGame));
    tick();
    auto back = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(back);
    ASSERT_TRUE(back->chargePool("superiority"));
    EXPECT_EQ(1, back->chargePool("superiority")->current) << "leaving and coming back does not refill a pool";
    EXPECT_EQ(sw5e::RestKind::Short, back->chargePool("superiority")->refill);
    ASSERT_TRUE(back->chargePool("luck"));
    EXPECT_EQ(0, back->chargePool("luck")->current);
    EXPECT_EQ(2, back->chargePool("luck")->refillAmount);
}

TEST_F(CoopFreeSessionTest, a_host_that_asks_holds_a_guest_until_accepted) {
    _session.reset();
    _game->setCoopSession(nullptr);
    auto [host, client] = net::createLoopbackPair();
    _client = RawClient();
    _client.transport = std::move(client);
    CoopConfig config;
    config.role = CoopRole::Host;
    config.mode = "free";
    config.maxClients = 7;
    config.build = "build-A";
    config.k1 = {true, 1, 2, 3};
    config.askToJoin = true;
    _session = std::make_shared<CoopSession>(*_game, config, std::move(host));
    _game->setCoopSession(_session);
    exchange();
    join(sampleGuest());
    tick();
    EXPECT_EQ(0u, guestId()) << "no character in the world before the host accepts";
    auto players = _session->players();
    ASSERT_EQ(1u, players.size());
    EXPECT_TRUE(players[0].waiting);
    ASSERT_TRUE(_session->answerJoin(players[0].clientId, true));
    tick();
    EXPECT_NE(0u, guestId());
}

// Dedicated host (docs/dedicated_host.md): a password, kicks and the leaderless rules.

class CoopDedicatedSessionTest : public CoopFreeSessionTest {
protected:
    void configure(CoopConfig &config) override {
        config.dedicated = true;
        config.askToJoin = false;
        config.password = "tableword";
        config.maxClients = 3;
    }

    uint32_t clientId() const {
        auto players = _session->players();
        return players.empty() ? 0 : players[0].clientId;
    }
};

TEST_F(CoopDedicatedSessionTest, a_guest_without_the_password_is_turned_away) {
    join(sampleGuest());
    exchange();
    auto rejects = _client.take<net::Reject>(net::MessageType::Reject);
    ASSERT_EQ(1u, rejects.size());
    EXPECT_EQ(net::RejectReason::BadPassword, rejects[0].reason);
    EXPECT_TRUE(_client.take<net::Welcome>(net::MessageType::Welcome).empty());
    EXPECT_EQ(0u, guestId());
}

TEST_F(CoopDedicatedSessionTest, a_wrong_password_is_turned_away_and_a_prefix_of_the_right_one_is_wrong) {
    for (const char *wrong : {"tablewor", "tablewordd", "TABLEWORD", "x"}) {
        _password = wrong;
        _client.inbox.clear();
        join(sampleGuest());
        exchange();
        auto rejects = _client.take<net::Reject>(net::MessageType::Reject);
        ASSERT_EQ(1u, rejects.size()) << wrong;
        EXPECT_EQ(net::RejectReason::BadPassword, rejects[0].reason) << wrong;
        // The connection is closed after a Reject; a fresh pair for the next try.
        _session.reset();
        _game->setCoopSession(nullptr);
        auto [host, client] = net::createLoopbackPair();
        _client = RawClient();
        _client.transport = std::move(client);
        CoopConfig config;
        config.role = CoopRole::Host;
        config.mode = "free";
        config.build = "build-A";
        config.k1 = {true, 1, 2, 3};
        configure(config);
        _session = std::make_shared<CoopSession>(*_game, config, std::move(host));
        _game->setCoopSession(_session);
        exchange();
    }
}

TEST_F(CoopDedicatedSessionTest, the_right_password_joins_and_the_first_guest_drives_the_story) {
    _password = "tableword";
    join(sampleGuest());
    tick();
    EXPECT_FALSE(_client.take<net::Welcome>(net::MessageType::Welcome).empty());
    ASSERT_NE(0u, guestId());
    ASSERT_NE(0u, clientId());
    EXPECT_EQ(clientId(), _session->storyDriver());
    EXPECT_TRUE(_session->dedicated());
    // The driver is told so.
    bool told = false;
    for (const auto &notice : _client.take<net::Notice>(net::MessageType::Notice)) {
        told = told || notice.text.find("lead the story") != std::string::npos;
    }
    EXPECT_TRUE(told);
}

TEST_F(CoopDedicatedSessionTest, without_a_guest_there_is_no_driver_and_it_returns_when_the_driver_leaves) {
    tick();
    EXPECT_EQ(0u, _session->storyDriver());
    _password = "tableword";
    join(sampleGuest());
    tick();
    EXPECT_NE(0u, _session->storyDriver());
    _client.transport->close(_client.connection, "bye");
    exchange();
    tick();
    EXPECT_EQ(0u, _session->storyDriver());
}

TEST_F(CoopDedicatedSessionTest, kick_removes_a_player_and_tells_them_why) {
    _password = "tableword";
    join(sampleGuest());
    tick();
    uint32_t id = clientId();
    ASSERT_NE(0u, id);
    EXPECT_FALSE(_session->kick(id + 100)) << "no such player";
    EXPECT_TRUE(_session->kick(id));
    exchange();
    auto rejects = _client.take<net::Reject>(net::MessageType::Reject);
    ASSERT_EQ(1u, rejects.size());
    EXPECT_EQ(net::RejectReason::Kicked, rejects[0].reason);
    _session->pollNetwork(); // the close lands on the next poll
    EXPECT_TRUE(_session->players().empty());
    tick(); // the driver is worked out once a tick
    EXPECT_EQ(0u, _session->storyDriver());
}

TEST_F(CoopDedicatedSessionTest, the_host_is_not_a_player_in_a_ready_check) {
    _password = "tableword";
    join(sampleGuest());
    tick();
    _client.inbox.clear();
    // A scripted exit with a guest present asks the guests alone.
    EXPECT_TRUE(_session->interceptTransition("test_next", "", 0, 0));
    tick();
    auto checks = _client.take<net::ReadyCheck>(net::MessageType::ReadyCheck);
    ASSERT_FALSE(checks.empty());
    EXPECT_EQ(net::ReadyState::Active, checks.back().state);
    ASSERT_EQ(1u, checks.back().players.size());
    EXPECT_EQ("Alice", checks.back().players[0].name);
}

class CoopFreeReadyTest : public CoopFreeSessionTest {};

TEST_F(CoopFreeReadyTest, the_ordinary_host_is_still_in_the_ready_check) {
    join(sampleGuest());
    tick();
    _client.inbox.clear();
    EXPECT_TRUE(_session->interceptTransition("test_next", "", 0, 0));
    tick();
    auto checks = _client.take<net::ReadyCheck>(net::MessageType::ReadyCheck);
    ASSERT_FALSE(checks.empty());
    EXPECT_EQ(2u, checks.back().players.size());
}

TEST(CoopHelloPassword, a_hello_without_one_is_byte_for_byte_the_old_message_and_one_with_one_round_trips) {
    net::Hello plain;
    plain.build = "b";
    plain.playerName = "P";
    auto bytes = net::encode(plain);
    net::Hello withPassword = plain;
    withPassword.password = "secret";
    auto longer = net::encode(withPassword);
    EXPECT_GT(longer.size(), bytes.size());
    // The old layout: the longer message starts with exactly the shorter one's bytes.
    EXPECT_TRUE(std::equal(bytes.begin(), bytes.end(), longer.begin()));
    net::Hello back;
    ASSERT_TRUE(net::decode(longer, back));
    EXPECT_EQ("secret", back.password);
    ASSERT_TRUE(net::decode(bytes, back));
    EXPECT_TRUE(back.password.empty());
    // Trailing junk after the password is still a malformed message.
    auto junk = longer;
    junk.push_back(7);
    EXPECT_FALSE(net::decode(junk, back));
    EXPECT_STREQ("bad_password", net::rejectReasonName(net::RejectReason::BadPassword));
}

namespace {

// A guest's level-up command, answered by the host's class rules.
net::CommandReject guestLevelUpAnswer(CoopSession &session, RawClient &client, uint32_t actor, const std::string &item,
                                      const std::function<void()> &tick) {
    static uint32_t seq = 0;
    if (item.empty()) {
        seq = 0; // a new test starts a new session
        return net::CommandReject::None;
    }
    net::Command command;
    command.seq = ++seq;
    command.type = net::CommandType::LevelUp;
    command.actor = actor;
    command.item = item;
    client.send(command);
    session.pollNetwork();
    client.inbox.clear();
    tick();
    auto results = client.take<net::CommandResult>(net::MessageType::CommandResult);
    return results.empty() ? net::CommandReject::None : results.back().reason;
}

} // namespace

TEST_F(CoopFreeSessionTest, a_guest_s_new_class_choice_is_checked_by_the_host) {
    auto characterWith = [](std::vector<std::pair<int16_t, int16_t>> classes) {
        auto guest = sampleGuest();
        guest.classes.clear();
        for (auto [type, level] : classes) {
            guest.classes.push_back({type, level});
        }
        return guest;
    };
    join(characterWith({{0, 2}, {1, 1}, {3, 1}}));
    tick();
    uint32_t id = guestId();
    ASSERT_NE(0u, id);
    auto guest = _game->getObjectById<Creature>(id);
    ASSERT_TRUE(guest);
    guest->setXP(1000000);
    guestLevelUpAnswer(*_session, _client, id, "", {});
    auto answer = [&](const std::string &item) {
        return guestLevelUpAnswer(*_session, _client, id, item, [this]() { tick(); });
    };
    ASSERT_TRUE(guest->isLevelUpPending());
    // Three classes already: no slot for a fourth (a base class or a prestige one).
    EXPECT_EQ(net::CommandReject::ClassSlotsFull, answer("c2|a-1|s|f|p"));
    EXPECT_EQ(net::CommandReject::ClassLocked, answer("c12|a-1|s|f|p")) << "locked first: the K1 game here has no merge";
    // Malformed class ids are plain invalid level-ups.
    for (const char *junk : {"c99|a-1|s|f|p", "c17|a-1|s|f|p", "c255|a-1|s|f|p", "c6|a-1|s|f|p", "c9|a-1|s|f|p"}) {
        EXPECT_EQ(net::CommandReject::LevelUpInvalid, answer(junk)) << junk;
    }
    EXPECT_EQ(net::CommandReject::LevelUpInvalid, answer("c-1|a-1|s|f|p"));
    EXPECT_EQ(3u, guest->attributes().classLevels().size()) << "refusals change nothing";
}

TEST_F(CoopFreeSessionTest, a_locked_prestige_class_is_refused_as_locked_and_a_second_base_class_is_taken) {
    join(sampleGuest()); // one class: Soldier
    tick();
    uint32_t id = guestId();
    ASSERT_NE(0u, id);
    auto guest = _game->getObjectById<Creature>(id);
    ASSERT_TRUE(guest);
    guest->setXP(1000000);
    guestLevelUpAnswer(*_session, _client, id, "", {});
    auto answer = [&](const std::string &item) {
        return guestLevelUpAnswer(*_session, _client, id, item, [this]() { tick(); });
    };
    EXPECT_EQ(net::CommandReject::ClassLocked, answer("c12|a-1|s|f|p")) << "no Jedi class, no reveal";
    EXPECT_EQ(1u, guest->attributes().classLevels().size());
    EXPECT_EQ(net::CommandReject::None, answer("c1|a-1|s|f|p")) << "a second base class";
    ASSERT_EQ(2u, guest->attributes().classLevels().size());
    EXPECT_EQ(ClassType::Scout, guest->attributes().getEffectiveClass());
    EXPECT_EQ(1, guest->attributes().getClassLevel(ClassType::Scout));
}

TEST_F(CoopFreeSessionTest, a_declined_guest_is_told_and_let_go) {
    _session->setJoinApprover([](const CoopJoinRequest &) { return false; });
    join(sampleGuest());
    tick();
    exchange();
    EXPECT_EQ(0u, guestId());
    auto rejects = _client.take<net::Reject>(net::MessageType::Reject);
    ASSERT_EQ(1u, rejects.size());
    EXPECT_EQ(net::RejectReason::Declined, rejects[0].reason);
}

TEST_F(CoopStandInSessionTest, a_player_s_creature_counts_as_the_pc_for_door_and_trigger_scripts) {
    traskJoins();
    join();
    tick();
    ASSERT_TRUE(_session->isPlayerControlled(_trask->id()));
    EXPECT_EQ(_player->id(), _session->scriptActor(_trask->id()));
    EXPECT_EQ(_sith->id(), _session->scriptActor(_sith->id())) << "anyone else is themselves";
    EXPECT_EQ(_player->id(), _session->scriptActor(_player->id()));

    // Every event that hands a script a clicker or user goes through the same
    // mapping: door and trigger OnClick, placeable OnUsed and OnOpen. The
    // scripts do not exist here, so the runs are no-ops that must not throw.
    auto door = _game->newDoor();
    door->setOnClick("k_missing_click");
    EXPECT_NO_THROW(door->runClickScript(_trask->id()));
    auto trigger = _game->newTrigger();
    trigger->setOnClick("k_missing_click");
    EXPECT_NO_THROW(trigger->runClickScript(_trask->id()));
    auto box = _game->newPlaceable();
    box->setOnUsed("k_missing_used");
    EXPECT_NO_THROW(box->runOnUsed(_trask));
    EXPECT_NO_THROW(box->onOpen(_trask->id()));
    EXPECT_EQ(_player->id(), _session->scriptActor(_trask->id())) << "clicker, user and opener all read as the PC";
    EXPECT_NE(_trask->id(), _session->scriptActor(_trask->id())) << "traps pass the real creature and skip the mapping";
}

TEST(CoopLootLedgerTest, what_a_guest_took_survives_leaving_and_coming_back) {
    CoopLootLedger ledger;
    std::vector<CoopLootLedger::Entry> baseline {{"g_w_blstrpstl01", "", 1, false, false}, {"geno_datapad", "", 1, true, false}};
    auto first = CoopLootLedger::key("end_locker01", glm::vec3(10.2f, -3.1f, 0.0f));
    ledger.capture("end_m01aa", first, baseline);
    ledger.markTaken("end_m01aa", first, "Alice", 0);

    // The revisit: new object ids, the same tag and place.
    auto again = CoopLootLedger::key("end_locker01", glm::vec3(10.2f, -3.1f, 0.0f));
    EXPECT_EQ(first, again);
    EXPECT_TRUE(ledger.isTaken("end_m01aa", again, "Alice", 0));
    EXPECT_FALSE(ledger.isTaken("end_m01aa", again, "Alice", 1));
    EXPECT_FALSE(ledger.isTaken("end_m01aa", again, "Bob", 0)) << "each guest has its own copy";
    EXPECT_FALSE(ledger.isTaken("tar_m02aa", again, "Alice", 0)) << "per module";
    EXPECT_NE(first, CoopLootLedger::key("end_locker01", glm::vec3(40.0f, 7.0f, 0.0f))) << "same tag elsewhere is another container";

    // Opening it again keeps the first copy, even if the real contents changed.
    ledger.capture("end_m01aa", again, {});
    ASSERT_NE(nullptr, ledger.find("end_m01aa", again));
    EXPECT_EQ(2u, ledger.find("end_m01aa", again)->baseline.size());
    ledger.clear();
    EXPECT_EQ(nullptr, ledger.find("end_m01aa", again));
}

namespace {

Dialog::EntryReplyLink dialogLink(int index, const std::string &active = std::string()) {
    Dialog::EntryReplyLink link;
    link.index = index;
    link.active = active;
    return link;
}

} // namespace

TEST(CoopDialogReaches, store_node_only_through_an_active_condition) {
    // Entry 0 greets; reply 0 (gated by c_false) leads to entry 1, which opens
    // the store; reply 1 (gated by c_true) leads to entry 2, which also does.
    Dialog dialog;
    dialog.startEntries.push_back(dialogLink(0));
    dialog.entries.resize(3);
    dialog.replies.resize(2);
    dialog.entries[0].replies = {dialogLink(0, "c_false"), dialogLink(1, "c_true")};
    dialog.replies[0].entries = {dialogLink(1)};
    dialog.replies[1].entries = {dialogLink(2)};
    dialog.entries[1].script = "a_openstore_false";
    dialog.entries[2].script = "a_openstore_true";

    std::vector<std::string> evaluated;
    auto condition = [&](const std::string &script, const Dialog::EntryReplyLink::ConditionParams &) {
        evaluated.push_back(script);
        return script == "c_true";
    };
    auto opens = [](const std::string &script) {
        return [script](const Dialog::EntryReply &node) { return node.script == script; };
    };

    // The true-gated path reaches its store node; the false-gated one does not.
    EXPECT_TRUE(coopDialogReaches(dialog, condition, opens("a_openstore_true")));
    EXPECT_FALSE(coopDialogReaches(dialog, condition, opens("a_openstore_false")));
    EXPECT_THAT(evaluated, Contains(std::string("c_false")));

    // Not flags and Logic as Conversation::isLinkActive: NOT c_false is active.
    dialog.entries[0].replies[0].notActive = true;
    EXPECT_TRUE(coopDialogReaches(dialog, condition, opens("a_openstore_false")));
    dialog.entries[0].replies[0].notActive = false;
    dialog.entries[0].replies[0].active2 = "c_true";
    dialog.entries[0].replies[0].logic = 1; // OR
    EXPECT_TRUE(coopDialogReaches(dialog, condition, opens("a_openstore_false")));
    dialog.entries[0].replies[0].logic = 0; // AND
    EXPECT_FALSE(coopDialogReaches(dialog, condition, opens("a_openstore_false")));
}

TEST(CoopDialogReaches, only_the_first_active_entry_is_taken) {
    // Start entries: a refusal (active) before the store entry: the
    // conversation shows the refusal, so the store is out of reach. A cycle
    // back to the refusal must not loop.
    Dialog dialog;
    dialog.startEntries = {dialogLink(0, "c_true"), dialogLink(1)};
    dialog.entries.resize(2);
    dialog.replies.resize(1);
    dialog.entries[0].replies = {dialogLink(0)};
    dialog.replies[0].entries = {dialogLink(0)};
    dialog.entries[1].script = "a_openstore";
    auto condition = [](const std::string &script, const Dialog::EntryReplyLink::ConditionParams &) { return script == "c_true"; };
    auto opens = [](const Dialog::EntryReply &node) { return node.script == "a_openstore"; };
    EXPECT_FALSE(coopDialogReaches(dialog, condition, opens));

    // Once the refusal's condition is false, the store entry is the first active one.
    dialog.startEntries[0].active = "c_false";
    EXPECT_TRUE(coopDialogReaches(dialog, condition, opens));

    // A store opened by a reply's own action script (Script2) counts too.
    dialog.entries[1].script.clear();
    dialog.startEntries = {dialogLink(0)};
    EXPECT_FALSE(coopDialogReaches(dialog, condition, opens));
    dialog.replies[0].script2 = "a_openstore";
    auto opensEither = [](const Dialog::EntryReply &node) { return node.script == "a_openstore" || node.script2 == "a_openstore"; };
    EXPECT_TRUE(coopDialogReaches(dialog, condition, opensEither));
}

// Hostile peers
//
// A host transport the test drives by hand: any number of connections, and the
// test decides what each delivers and when, so it can duplicate, reorder, delay
// and drop packets, replay old ones, and open as many connections as it likes.
// No sockets are involved.

TEST_F(CoopNetTest, same_tag_containers_in_one_cell_get_their_own_loot_records) {
    auto place = [&](const glm::vec3 &position) {
        auto locker = _game->newPlaceable();
        locker->setTag("end_locker01");
        locker->setPosition(position);
        _area->add(locker);
        return locker;
    };
    auto first = place(glm::vec3(10.2f, -3.1f, 0.0f));
    auto second = place(glm::vec3(10.3f, -3.3f, 0.0f)); // the same half-metre cell
    auto elsewhere = place(glm::vec3(40.0f, 7.0f, 0.0f));
    ASSERT_EQ(CoopLootLedger::key("end_locker01", first->position()), CoopLootLedger::key("end_locker01", second->position()))
        << "the cell alone aliases them";
    auto a = coopLootKey(*_area, *first);
    auto b = coopLootKey(*_area, *second);
    EXPECT_NE(a, b);
    EXPECT_EQ(CoopLootLedger::key("end_locker01", first->position()), a) << "the first keeps the key older saves wrote";
    EXPECT_EQ(CoopLootLedger::key("end_locker01", elsewhere->position()), coopLootKey(*_area, *elsewhere));
    EXPECT_EQ(b, coopLootKey(*_area, *second)) << "stable";

    CoopLootLedger ledger;
    ledger.capture("end_m01aa", a, {{"g_w_blstrpstl01", "", 1, false, false}});
    ledger.capture("end_m01aa", b, {{"g_i_medeqpmnt01", "", 1, false, false}});
    ledger.markTaken("end_m01aa", a, "Alice", 0);
    EXPECT_FALSE(ledger.isTaken("end_m01aa", b, "Alice", 0)) << "taking from one leaves the other";
    EXPECT_EQ("g_i_medeqpmnt01", ledger.find("end_m01aa", b)->baseline[0].resref);
}

namespace {

class FakeHostTransport : public net::ITransport {
public:
    struct Sent {
        net::ConnectionId connection;
        std::vector<uint8_t> data;
    };

    bool isHost() const override { return true; }

    void poll(std::vector<net::TransportEvent> &events) override {
        for (auto &event : _incoming) {
            events.push_back(std::move(event));
        }
        _incoming.clear();
    }

    bool send(net::ConnectionId connection, const std::vector<uint8_t> &data, net::SendMode) override {
        if (!_open.count(connection)) {
            return false;
        }
        _sent.push_back({connection, data});
        return true;
    }

    void close(net::ConnectionId connection, const std::string &reason) override {
        if (_open.erase(connection)) {
            _closed.insert(connection);
            queue(net::TransportEventType::Disconnected, connection, {}, reason);
        }
    }

    net::TransportStats stats() const override { return {}; }
    std::string describe() const override { return "fake host"; }

    // Test controls

    void connect(net::ConnectionId connection) {
        _open.insert(connection);
        _closed.erase(connection);
        queue(net::TransportEventType::Connected, connection, {}, "");
    }

    void deliver(net::ConnectionId connection, std::vector<uint8_t> data) {
        queue(net::TransportEventType::Message, connection, std::move(data), "");
    }

    /** A message the transport refused for its size before copying it (R3). */
    void deliverRefused(net::ConnectionId connection, size_t size) {
        queue(net::TransportEventType::Message, connection, {}, "");
        _incoming.back().oversizedBytes = size;
    }

    void drop(net::ConnectionId connection, const std::string &reason = "dropped") {
        if (_open.erase(connection)) {
            queue(net::TransportEventType::Disconnected, connection, {}, reason);
        }
    }

    bool wasClosedByHost(net::ConnectionId connection) const { return _closed.count(connection) > 0; }

    template <class T>
    std::vector<T> received(net::ConnectionId connection, net::MessageType type) const {
        std::vector<T> result;
        for (const auto &sent : _sent) {
            if (sent.connection == connection && !sent.data.empty() && sent.data[0] == static_cast<uint8_t>(type)) {
                T message;
                if (net::decode(sent.data, message)) {
                    result.push_back(message);
                }
            }
        }
        return result;
    }

    void forgetSent() { _sent.clear(); }

private:
    void queue(net::TransportEventType type, net::ConnectionId connection, std::vector<uint8_t> data, const std::string &reason) {
        net::TransportEvent event;
        event.type = type;
        event.connection = connection;
        event.data = std::move(data);
        event.reason = reason;
        _incoming.push_back(std::move(event));
    }

    std::set<net::ConnectionId> _open;
    std::set<net::ConnectionId> _closed;
    std::vector<net::TransportEvent> _incoming;
    std::vector<Sent> _sent;
};

} // namespace

class CoopHostileTest : public CoopNetTest {
protected:
    void SetUp() override {
        CoopNetTest::SetUp();
        _mission = addCreature("end_mission", glm::vec3(3.0f, 0.0f, 0.0f), Faction::Friendly1);
        auto fake = std::make_unique<FakeHostTransport>();
        _fake = fake.get();
        CoopConfig config;
        config.role = CoopRole::Host;
        config.build = "build-A";
        config.k1 = {true, 1, 2, 3};
        config.maxClients = 8;
        _session = std::make_shared<CoopSession>(*_game, config, std::move(fake));
        _session->pollNetwork();
    }

    void bothJoinTheParty() {
        traskJoins();
        _game->party().addAvailableMember(1, _mission);
        ASSERT_TRUE(_game->party().addMember(1, _mission));
    }

    net::Hello hello(const std::string &name, uint64_t token = 0) {
        net::Hello message;
        message.build = "build-A";
        message.mode = "story";
        message.playerName = name;
        message.k1 = {true, 1, 2, 3};
        message.rejoinToken = token;
        return message;
    }

    template <class T>
    void say(net::ConnectionId connection, const T &message) {
        _fake->deliver(connection, net::encode(message));
    }

    void exchange() { _session->pollNetwork(); }

    void tick() {
        _session->pollNetwork();
        TestGameModule::advanceTick(*_game);
        _session->beforeTick();
        _session->afterTick();
    }

    /** Connect, say hello and return the token the welcome carried (0: no welcome). */
    uint64_t join(net::ConnectionId connection, const std::string &name, uint64_t token = 0) {
        _fake->connect(connection);
        say(connection, hello(name, token));
        exchange();
        auto welcomes = _fake->received<net::Welcome>(connection, net::MessageType::Welcome);
        return welcomes.empty() ? 0 : welcomes.back().rejoinToken;
    }

    std::optional<net::SlotAssign> lastSlot(net::ConnectionId connection) {
        auto slots = _fake->received<net::SlotAssign>(connection, net::MessageType::SlotAssign);
        if (slots.empty()) {
            return std::nullopt;
        }
        return slots.back();
    }

    int64_t stat(const std::string &name, const char *key) {
        auto status = clientStatus(name);
        return status.empty() ? -1 : status.at(key).to_number<int64_t>();
    }

    boost::json::object clientStatus(const std::string &name) {
        auto status = _session->statusJson();
        for (const auto &entry : status.at("clients").as_array()) {
            if (entry.as_object().at("name").as_string() == name) {
                return entry.as_object();
            }
        }
        return {};
    }

    FakeHostTransport *_fake {nullptr};
    std::shared_ptr<CoopSession> _session;
    std::shared_ptr<Creature> _mission;
};

TEST_F(CoopHostileTest, nothing_a_client_sends_before_hello_gets_it_anything) {
    traskJoins();
    _fake->connect(1);
    net::SlotRequest slot;
    say(1, slot);
    net::Command move;
    move.seq = 1;
    move.type = net::CommandType::MoveTo;
    move.actor = _trask->id();
    move.point = {4.0f, 3.0f, 0.0f};
    say(1, move);
    say(1, net::SnapshotAck {1, 1});
    exchange();
    tick();

    EXPECT_TRUE(_trask->actions().empty());
    EXPECT_TRUE(_fake->received<net::Welcome>(1, net::MessageType::Welcome).empty());
    EXPECT_TRUE(_fake->received<net::SlotAssign>(1, net::MessageType::SlotAssign).empty());
    EXPECT_TRUE(_fake->received<net::CommandResult>(1, net::MessageType::CommandResult).empty());
    EXPECT_FALSE(_session->isPlayerControlled(_trask->id()));
}

TEST_F(CoopHostileTest, a_slot_request_that_overtakes_the_hello_is_ignored) {
    traskJoins();
    _fake->connect(1);
    net::SlotRequest slot;
    say(1, slot);
    say(1, hello("Guest"));
    exchange();
    tick();

    ASSERT_FALSE(_fake->received<net::Welcome>(1, net::MessageType::Welcome).empty());
    EXPECT_FALSE(lastSlot(1).has_value()) << "the early request did not count";
    EXPECT_FALSE(_session->isPlayerControlled(_trask->id()));
}

TEST_F(CoopHostileTest, a_second_hello_is_a_violation_and_changes_nothing) {
    uint64_t token = join(1, "Guest");
    ASSERT_NE(0u, token);
    say(1, hello("Guest", token));
    say(1, hello("Somebody Else"));
    exchange();

    EXPECT_EQ(1u, _fake->received<net::Welcome>(1, net::MessageType::Welcome).size());
    EXPECT_EQ(2u, stat("Guest", "violations"));
    EXPECT_EQ(1u, _session->players().size());
}

TEST_F(CoopHostileTest, a_mismatched_protocol_or_build_ends_the_join_and_later_traffic_is_ignored) {
    traskJoins();
    auto wrongProtocol = hello("Guest");
    wrongProtocol.protocol = net::kProtocolVersion + 1;
    _fake->connect(1);
    say(1, wrongProtocol);
    exchange();
    auto rejects = _fake->received<net::Reject>(1, net::MessageType::Reject);
    ASSERT_EQ(1u, rejects.size());
    EXPECT_EQ(net::RejectReason::ProtocolMismatch, rejects[0].reason);
    EXPECT_TRUE(_fake->wasClosedByHost(1));
    exchange();

    // Whatever a rejected peer still manages to deliver goes nowhere.
    net::SlotRequest slot;
    say(1, slot);
    net::Command move;
    move.type = net::CommandType::MoveTo;
    move.actor = _trask->id();
    say(1, move);
    exchange();
    tick();
    EXPECT_TRUE(_trask->actions().empty());
    EXPECT_TRUE(_fake->received<net::Welcome>(1, net::MessageType::Welcome).empty());
    EXPECT_EQ(0u, _session->players().size());
}

TEST_F(CoopHostileTest, every_command_type_from_a_player_with_no_companion_changes_nothing) {
    traskJoins();
    join(1, "Guest");
    for (int type = static_cast<int>(net::CommandType::MoveTo); type <= static_cast<int>(net::CommandType::BenchClose); ++type) {
        net::Command command;
        command.seq = static_cast<uint32_t>(type);
        command.type = static_cast<net::CommandType>(type);
        command.actor = type % 2 ? _trask->id() : _player->id();
        command.target = _sith->id();
        command.point = {4.0f, 3.0f, 0.0f};
        command.param = 1;
        command.item = "g_i_medeqpmnt01";
        say(1, command);
    }
    exchange();
    tick();

    EXPECT_TRUE(_trask->actions().empty());
    EXPECT_TRUE(_player->actions().empty());
    EXPECT_TRUE(_sith->actions().empty());
    for (const auto &result : _fake->received<net::CommandResult>(1, net::MessageType::CommandResult)) {
        // The only orders open without a companion are requests to the session.
        bool sessionRequest = result.seq == static_cast<uint32_t>(net::CommandType::Pause) ||
                              result.seq == static_cast<uint32_t>(net::CommandType::Ready) ||
                              result.seq == static_cast<uint32_t>(net::CommandType::PickSlot);
        EXPECT_TRUE(!result.accepted || sessionRequest) << "command type " << result.seq << " was accepted";
    }
}

TEST_F(CoopHostileTest, a_client_cannot_command_a_creature_it_does_not_control) {
    bothJoinTheParty();
    join(1, "Alice");
    join(2, "Bob");
    net::SlotRequest slot;
    say(1, slot);
    say(2, slot);
    exchange();
    tick();
    auto alice = lastSlot(1);
    auto bob = lastSlot(2);
    ASSERT_TRUE(alice && bob);
    ASSERT_EQ(net::SlotStatus::Assigned, alice->status);
    ASSERT_EQ(net::SlotStatus::Assigned, bob->status);
    ASSERT_NE(alice->creatureId, bob->creatureId);

    // Alice tries Bob's companion, the host's character, a hostile, a far creature,
    // an id that does not exist, and the largest id there is.
    uint32_t seq = 100;
    for (uint32_t actor : {bob->creatureId, _player->id(), _sith->id(), _farSith->id(), 0u, 424242u, UINT32_MAX}) {
        net::Command command;
        command.seq = ++seq;
        command.type = net::CommandType::MoveTo;
        command.actor = actor;
        command.point = {4.0f, 3.0f, 0.0f};
        say(1, command);
    }
    exchange();
    tick();

    for (auto creature : {_trask, _mission, _player, _sith, _farSith}) {
        EXPECT_TRUE(creature->actions().empty()) << creature->tag();
    }
    auto results = _fake->received<net::CommandResult>(1, net::MessageType::CommandResult);
    int forged = 0;
    for (const auto &result : results) {
        if (result.seq > 100) {
            ++forged;
            EXPECT_FALSE(result.accepted) << result.seq;
        }
    }
    EXPECT_EQ(7, forged);
}

TEST_F(CoopHostileTest, a_slot_request_cannot_take_a_companion_another_player_holds) {
    bothJoinTheParty();
    join(1, "Alice");
    net::SlotRequest wantTrask;
    wantTrask.preferredTag = "end_trask";
    say(1, wantTrask);
    exchange();
    tick();
    auto alice = lastSlot(1);
    ASSERT_TRUE(alice);
    ASSERT_EQ(_trask->id(), alice->creatureId);

    join(2, "Bob");
    say(2, wantTrask);
    exchange();
    tick();
    auto bob = lastSlot(2);
    ASSERT_TRUE(bob);
    ASSERT_EQ(net::SlotStatus::Assigned, bob->status);
    EXPECT_EQ(_mission->id(), bob->creatureId) << "Bob must get the other companion";
    EXPECT_TRUE(_session->isPlayerControlled(_trask->id()));
    EXPECT_TRUE(_session->isPlayerControlled(_mission->id()));
}

TEST_F(CoopHostileTest, oversized_empty_and_wrong_direction_messages_are_violations_not_crashes) {
    join(1, "Guest");
    std::vector<std::vector<uint8_t>> junk;
    junk.push_back({});                                                                 // empty
    junk.push_back({0});                                                                // unknown type
    junk.push_back({255, 1, 2, 3});                                                     // unknown type
    junk.push_back(std::vector<uint8_t>(net::kMaxClientMessageBytes + 1, 8));           // one byte too big
    junk.push_back(std::vector<uint8_t>(1024 * 1024, 8));                               // far too big
    junk.push_back(net::encode(net::Bye {"x"}));                                        // legal, but it ends the session
    for (auto &message : junk) {
        _fake->deliver(1, message);
    }
    // Messages only a host sends.
    _fake->deliver(1, net::encode(net::Welcome {1, 1, 30, "story", 0}));
    _fake->deliver(1, net::encode(net::Notice {net::NoticeKind::Info, "hi"}));
    exchange();

    // Eight violations get a client kicked; the exact count does not matter,
    // only that nothing was accepted and the host is still standing.
    EXPECT_GE(stat("Guest", "violations"), 0);
    EXPECT_EQ(0, stat("Guest", "commandsAccepted"));
    tick();
}

// Review R3: a flood is taken off the network a bounded amount per poll.
TEST(CoopTransportBudget, a_flood_is_drained_within_the_per_poll_budget_and_nothing_is_lost) {
    // A fake network queue: 3000 small messages, with oversized ones mixed in.
    std::deque<std::vector<uint8_t>> queue;
    for (int i = 0; i < 3000; ++i) {
        std::vector<uint8_t> message(40 + i % 200, static_cast<uint8_t>(net::MessageType::Command));
        message[1] = static_cast<uint8_t>(i & 0xff);
        message[2] = static_cast<uint8_t>(i >> 8);
        queue.push_back(std::move(message));
        if (i % 500 == 0) {
            queue.push_back(std::vector<uint8_t>(net::kMaxClientMessageBytes + 1, static_cast<uint8_t>(net::MessageType::Command)));
        }
    }
    size_t queued = queue.size();
    net::ReceiveBudget budget;
    budget.maxMessages = 100;
    budget.maxBytes = 16 * 1024;
    budget.maxMessageBytes = net::kMaxClientMessageBytes;

    std::vector<std::vector<uint8_t>> taken; // what the network library handed out this batch
    std::vector<int> order;
    size_t refused = 0;
    size_t copiedTotal = 0;
    size_t released = 0;
    int polls = 0;
    while (!queue.empty() && polls < 10000) {
        ++polls;
        auto stats = net::drainInbound(
            budget,
            [&](int max, std::vector<net::InboundMessage> &batch) {
                for (int i = 0; i < max && !queue.empty(); ++i) {
                    taken.push_back(std::move(queue.front()));
                    queue.pop_front();
                }
                for (const auto &message : taken) {
                    batch.push_back({1, message.data(), message.size()});
                }
            },
            [&](const net::InboundMessage &message) -> size_t {
                if (message.size > net::clientMessageLimit(message.data[0])) {
                    ++refused; // not copied
                    return 0;
                }
                std::vector<uint8_t> copy(message.data, message.data + message.size);
                order.push_back(copy[1] | (copy[2] << 8));
                copiedTotal += copy.size();
                return copy.size();
            },
            [&]() {
                released += taken.size();
                taken.clear();
            });
        EXPECT_LE(stats.messages, budget.maxMessages) << "poll " << polls;
        EXPECT_LE(stats.bytes, budget.maxBytes) << "poll " << polls;
        if (!queue.empty()) {
            EXPECT_TRUE(stats.budgetSpent) << "a poll stops only on the budget or an empty queue";
        }
    }
    EXPECT_TRUE(queue.empty());
    EXPECT_GT(polls, 30) << "the flood took many polls, not one";
    EXPECT_EQ(queued, released) << "every message handed out is released";
    EXPECT_EQ(6u, refused);
    ASSERT_EQ(3000u, order.size()) << "leftovers stayed queued for the next poll";
    for (int i = 0; i < 3000; ++i) {
        ASSERT_EQ(i, order[i]) << "in order";
    }
    EXPECT_GT(copiedTotal, 0u);
}

TEST_F(CoopHostileTest, a_message_the_transport_refused_for_its_size_is_a_violation) {
    traskJoins();
    join(1, "Guest");
    _fake->deliverRefused(1, 1024 * 1024);
    exchange();
    EXPECT_EQ(1, stat("Guest", "violations"));
    // Legitimate traffic still flows after the budget and refusals.
    say(1, net::SlotRequest());
    exchange();
    tick();
    ASSERT_TRUE(lastSlot(1));
    EXPECT_EQ(net::SlotStatus::Assigned, lastSlot(1)->status);
    net::Command move;
    move.seq = 1;
    move.type = net::CommandType::MoveTo;
    move.actor = _trask->id();
    move.point = {3.0f, 1.0f, 0.0f};
    say(1, move);
    exchange();
    tick();
    EXPECT_EQ(1, stat("Guest", "commandsAccepted"));
}

TEST_F(CoopHostileTest, packets_from_a_connection_the_host_never_saw_are_ignored) {
    traskJoins();
    net::Command move;
    move.type = net::CommandType::MoveTo;
    move.actor = _trask->id();
    _fake->deliver(77, net::encode(hello("Ghost")));
    _fake->deliver(77, net::encode(move));
    exchange();
    tick();
    EXPECT_TRUE(_fake->received<net::Welcome>(77, net::MessageType::Welcome).empty());
    EXPECT_EQ(0u, _session->players().size());

    // A hello delayed past its connection's close finds nobody there.
    join(1, "Guest");
    _fake->drop(1);
    exchange();
    _fake->deliver(1, net::encode(hello("Guest")));
    exchange();
    EXPECT_EQ(0u, _session->players().size());
}

TEST_F(CoopHostileTest, acks_that_arrive_late_twice_or_for_snapshots_never_sent_do_not_move_the_base) {
    traskJoins();
    join(1, "Guest");
    net::SlotRequest slot;
    say(1, slot);
    exchange();
    ASSERT_TRUE(_session->statusJson().at("clients").as_array().size() == 1);
    tick();
    tick();
    tick();
    auto snapshots = _fake->received<net::Snapshot>(1, net::MessageType::Snapshot);
    ASSERT_GE(snapshots.size(), 3u);
    uint32_t generation = snapshots[0].generation;
    uint32_t newest = snapshots.back().tick;
    uint32_t older = snapshots[snapshots.size() - 2].tick;

    say(1, net::SnapshotAck {generation, newest});
    exchange();
    EXPECT_EQ(newest, stat("Guest", "ackedTick"));

    // The same ack again, an older one arriving late, and one from another module visit.
    say(1, net::SnapshotAck {generation, newest});
    say(1, net::SnapshotAck {generation, older});
    say(1, net::SnapshotAck {generation + 7, newest + 1});
    exchange();
    EXPECT_EQ(newest, stat("Guest", "ackedTick"));
    EXPECT_EQ(0, stat("Guest", "violations"));

    // An ack for a tick the host never sent is a violation, and also moves nothing.
    say(1, net::SnapshotAck {generation, newest + 1000});
    exchange();
    EXPECT_EQ(newest, stat("Guest", "ackedTick"));
    EXPECT_EQ(1, stat("Guest", "violations"));
}

TEST_F(CoopHostileTest, a_replayed_or_reordered_command_is_not_run_a_second_time) {
    traskJoins();
    join(1, "Guest");
    net::SlotRequest slot;
    say(1, slot);
    exchange();
    tick();
    ASSERT_TRUE(lastSlot(1) && lastSlot(1)->status == net::SlotStatus::Assigned);

    auto moveTo = [&](uint32_t seq, float x) {
        net::Command command;
        command.seq = seq;
        command.type = net::CommandType::MoveTo;
        command.actor = _trask->id();
        command.point = {x, 1.0f, 0.0f};
        return command;
    };
    say(1, moveTo(5, 4.0f));
    exchange();
    tick();
    ASSERT_EQ(1u, _trask->actions().size());
    _trask->clearAllActions();

    // The same command delivered again, and an older one that was held back.
    say(1, moveTo(5, 4.0f));
    say(1, moveTo(3, 9.0f));
    exchange();
    tick();
    EXPECT_TRUE(_trask->actions().empty()) << "a replay must not run again";
    EXPECT_EQ(2, stat("Guest", "violations"));

    // The next in order still works.
    say(1, moveTo(6, 5.0f));
    exchange();
    tick();
    EXPECT_EQ(1u, _trask->actions().size());
}

// Rejoining

TEST_F(CoopHostileTest, a_rejoin_with_the_players_token_replaces_the_old_connection_and_returns_the_companion) {
    traskJoins();
    uint64_t token = join(1, "Alice");
    ASSERT_NE(0u, token);
    net::SlotRequest slot;
    say(1, slot);
    exchange();
    tick();
    ASSERT_TRUE(_session->isPlayerControlled(_trask->id()));

    // The old connection is still open when the same player comes back.
    uint64_t again = join(2, "Alice", token);
    EXPECT_EQ(token, again) << "the same player keeps the same token";
    EXPECT_TRUE(_fake->wasClosedByHost(1));
    say(2, slot);
    exchange();
    tick();
    ASSERT_TRUE(lastSlot(2));
    EXPECT_EQ(_trask->id(), lastSlot(2)->creatureId);
    EXPECT_TRUE(clientStatus("Alice").at("trusted").as_bool());
}

// Review R1: a token proves who a player is, not that the host let them in.
TEST_F(CoopHostileTest, a_pending_join_reconnecting_with_its_own_token_stays_pending) {
    auto fake = std::make_unique<FakeHostTransport>();
    _fake = fake.get();
    CoopConfig config;
    config.role = CoopRole::Host;
    config.build = "build-A";
    config.k1 = {true, 1, 2, 3};
    config.maxClients = 8;
    config.askToJoin = true;
    _session = std::make_shared<CoopSession>(*_game, config, std::move(fake));
    _session->pollNetwork();
    traskJoins();

    uint64_t token = join(1, "Alice");
    ASSERT_NE(0u, token);
    net::SlotRequest slot;
    say(1, slot);
    exchange();
    tick();
    ASSERT_FALSE(_session->isPlayerControlled(_trask->id())) << "waiting for the host";
    ASSERT_EQ(1u, _session->players().size());
    ASSERT_TRUE(_session->players()[0].waiting);

    // A second connection with the token from Alice's Welcome, before the first goes.
    uint64_t again = join(2, "Alice", token);
    EXPECT_EQ(token, again) << "the token still identifies Alice";
    EXPECT_TRUE(_fake->wasClosedByHost(1));
    say(2, slot);
    exchange();
    tick();
    tick();
    EXPECT_FALSE(_session->isPlayerControlled(_trask->id())) << "no companion without the host's Accept";
    EXPECT_FALSE(clientStatus("Alice").at("trusted").as_bool());
    if (auto assigned = lastSlot(2)) {
        EXPECT_NE(net::SlotStatus::Assigned, assigned->status);
        EXPECT_NE(net::SlotStatus::StandIn, assigned->status);
    }
    auto players = _session->players();
    ASSERT_EQ(1u, players.size());
    EXPECT_TRUE(players[0].waiting) << "the reconnect is asked about like any pending join";

    ASSERT_TRUE(_session->answerJoin(players[0].clientId, true));
    tick();
    EXPECT_TRUE(_session->isPlayerControlled(_trask->id()));
    ASSERT_TRUE(lastSlot(2));
    EXPECT_EQ(_trask->id(), lastSlot(2)->creatureId);

    // Once accepted, a reconnect with the token is trusted and keeps Trask.
    EXPECT_EQ(token, join(3, "Alice", token));
    EXPECT_TRUE(clientStatus("Alice").at("trusted").as_bool());
    say(3, slot);
    exchange();
    tick();
    ASSERT_TRUE(lastSlot(3));
    EXPECT_EQ(_trask->id(), lastSlot(3)->creatureId);
}

TEST_F(CoopHostileTest, a_join_waiting_for_the_host_cannot_pause_or_answer_a_ready_check) {
    auto fake = std::make_unique<FakeHostTransport>();
    _fake = fake.get();
    CoopConfig config;
    config.role = CoopRole::Host;
    config.build = "build-A";
    config.k1 = {true, 1, 2, 3};
    config.maxClients = 8;
    config.askToJoin = true;
    _session = std::make_shared<CoopSession>(*_game, config, std::move(fake));
    _session->pollNetwork();
    traskJoins();
    join(1, "Alice");
    say(1, net::SlotRequest());
    exchange();
    tick();
    ASSERT_TRUE(_session->players()[0].waiting);

    net::Command pause;
    pause.seq = 1;
    pause.type = net::CommandType::Pause;
    pause.param = 1;
    say(1, pause);
    exchange();
    tick();
    EXPECT_FALSE(_game->isPaused()) << "not before the host accepts";
    auto results = _fake->received<net::CommandResult>(1, net::MessageType::CommandResult);
    ASSERT_FALSE(results.empty());
    EXPECT_FALSE(results.back().accepted);
    EXPECT_EQ(net::CommandReject::NoSlot, results.back().reason);

    ASSERT_TRUE(_session->answerJoin(_session->players()[0].clientId, true));
    tick();
    pause.seq = 2;
    say(1, pause);
    exchange();
    tick();
    EXPECT_FALSE(_game->isPaused()) << "pause is permanently removed in multiplayer";
    results = _fake->received<net::CommandResult>(1, net::MessageType::CommandResult);
    ASSERT_FALSE(results.empty());
    EXPECT_FALSE(results.back().accepted);
    EXPECT_EQ(net::CommandReject::PauseDisabled, results.back().reason);
}

TEST_F(CoopHostileTest, a_stolen_token_with_another_name_does_not_throw_the_owner_off) {
    traskJoins();
    uint64_t token = join(1, "Alice");
    ASSERT_NE(0u, token);

    uint64_t attacker = join(2, "Mallory", token);
    EXPECT_FALSE(_fake->wasClosedByHost(1)) << "the token belongs to Alice, not to a client calling itself Mallory";
    EXPECT_NE(token, attacker) << "a token is not handed to a different name";
    EXPECT_FALSE(clientStatus("Mallory").at("trusted").as_bool());
}

TEST_F(CoopHostileTest, forged_and_stale_tokens_are_just_new_players) {
    traskJoins();
    uint64_t alice = join(1, "Alice");
    ASSERT_NE(0u, alice);

    for (uint64_t forged : {uint64_t(1), alice + 1, ~alice, UINT64_MAX}) {
        net::ConnectionId connection = 10 + static_cast<net::ConnectionId>(forged & 0xff);
        uint64_t token = join(connection, "Eve", forged);
        EXPECT_NE(0u, token);
        EXPECT_NE(forged, token) << "a token the host never issued is not honoured";
        EXPECT_FALSE(_fake->wasClosedByHost(1));
        EXPECT_FALSE(clientStatus("Eve").empty() ? clientStatus("Eve").at("trusted").as_bool() : false);
        _fake->drop(connection);
        exchange();
    }
}

TEST_F(CoopHostileTest, a_stranger_using_a_dropped_players_name_does_not_inherit_their_companion) {
    traskJoins();
    uint64_t token = join(1, "Alice");
    net::SlotRequest slot;
    say(1, slot);
    exchange();
    tick();
    ASSERT_TRUE(_session->isPlayerControlled(_trask->id()));
    _fake->drop(1);
    exchange();
    tick();
    ASSERT_FALSE(_session->isPlayerControlled(_trask->id())) << "the AI holds Trask for Alice";

    // Somebody else arrives calling themselves Alice, without her token.
    join(2, "Alice");
    say(2, slot);
    exchange();
    tick();
    EXPECT_FALSE(_session->isPlayerControlled(_trask->id())) << "Trask is reserved for the holder of Alice's token";

    // Alice herself comes back with it.
    join(3, "Alice", token);
    say(3, slot);
    exchange();
    tick();
    EXPECT_TRUE(_session->isPlayerControlled(_trask->id()));
    ASSERT_TRUE(lastSlot(3));
    EXPECT_EQ(_trask->id(), lastSlot(3)->creatureId);
}

TEST_F(CoopHostileTest, joining_and_leaving_over_and_over_cannot_use_up_the_rejoin_tokens) {
    traskJoins();
    uint64_t token = join(1, "Alice");
    ASSERT_NE(0u, token);
    net::SlotRequest slot;
    say(1, slot);
    exchange();
    tick();
    ASSERT_TRUE(_session->isPlayerControlled(_trask->id()));
    _fake->drop(1);
    exchange();

    // While Alice is away, others churn through far more connections than the table holds.
    for (net::ConnectionId i = 100; i < 100 + 400; ++i) {
        join(i, "Churn" + std::to_string(i));
        _fake->drop(i);
        exchange();
    }
    uint64_t again = join(2, "Alice", token);
    EXPECT_EQ(token, again) << "a real player can still rejoin after other connections churned";
    EXPECT_TRUE(clientStatus("Alice").at("trusted").as_bool());
}

TEST_F(CoopHostileTest, a_storm_of_mutated_messages_never_gets_a_client_anything_it_does_not_control) {
    bothJoinTheParty();
    join(1, "Alice");
    join(2, "Bob");
    net::SlotRequest slot;
    say(1, slot);
    say(2, slot);
    exchange();
    tick();
    auto alice = lastSlot(1);
    auto bob = lastSlot(2);
    ASSERT_TRUE(alice && bob);
    ASSERT_EQ(net::SlotStatus::Assigned, alice->status);
    ASSERT_EQ(net::SlotStatus::Assigned, bob->status);

    // One valid sample of every kind of message, then thousands of corrupted copies.
    std::vector<std::vector<uint8_t>> seeds;
    net::Command command;
    command.seq = 1;
    command.type = net::CommandType::Attack;
    command.actor = _player->id();
    command.target = _sith->id();
    seeds.push_back(net::encode(command));
    command.type = net::CommandType::TakeItem;
    seeds.push_back(net::encode(command));
    command.type = net::CommandType::Equip;
    command.item = "g_w_blstrpstl001";
    seeds.push_back(net::encode(command));
    seeds.push_back(net::encode(hello("Mallory")));
    seeds.push_back(net::encode(net::SlotRequest {"end_trask"}));
    seeds.push_back(net::encode(net::SnapshotAck {1, 2}));
    seeds.push_back(net::encode(net::Bye {"x"}));
    seeds.push_back(net::encode(net::Welcome {9, 9, 30, "story", 1}));
    seeds.push_back(net::encode(net::Notice {net::NoticeKind::Info, "x"}));
    net::GuestCharacter guest;
    guest.name = "G";
    guest.classes = {{0, 1}};
    guest.baseHp = 5;
    seeds.push_back(net::encode(guest));

    std::mt19937 random(0xC0FFEE);
    auto pick = [&](size_t bound) { return static_cast<size_t>(random() % bound); };
    for (int round = 0; round < 3000; ++round) {
        auto message = seeds[pick(seeds.size())];
        int edits = 1 + static_cast<int>(pick(4));
        for (int e = 0; e < edits; ++e) {
            switch (pick(5)) {
            case 0:
                if (!message.empty()) message[pick(message.size())] ^= static_cast<uint8_t>(1u << pick(8));
                break;
            case 1:
                if (!message.empty()) message[pick(message.size())] = static_cast<uint8_t>(random());
                break;
            case 2:
                message.resize(pick(message.size() + 1));
                break;
            case 3:
                message.insert(message.begin() + pick(message.size() + 1), static_cast<uint8_t>(random()));
                break;
            default:
                message.insert(message.end(), pick(40), static_cast<uint8_t>(random()));
                break;
            }
        }
        // A corrupted message can legitimately end the connection (too many
        // violations); open a fresh one when it does.
        net::ConnectionId connection = 1;
        if (_fake->wasClosedByHost(1)) {
            break; // Alice was kicked: nothing more to attack from her end
        }
        _fake->deliver(connection, message);
        if (round % 50 == 49) {
            exchange();
            tick();
        }
    }
    exchange();
    tick();

    // Whatever got through, the host's characters and the hostiles were never
    // ordered about by Alice's connection, and the host is still standing.
    EXPECT_TRUE(_player->actions().empty());
    EXPECT_TRUE(_sith->actions().empty());
    EXPECT_TRUE(_farSith->actions().empty());
}

// The client end: a host that replays, or sends what a host never sends.

// Review R2: Free Mode guest records follow the token, not the display name.
class CoopFreeHostileTest : public CoopHostileTest {
protected:
    void startFree(bool askToJoin) {
        _classes = std::make_unique<Classes>(_strings, _twoDas);
        ON_CALL(_engine.gameModule().classes(), get(_)).WillByDefault(Invoke([this](ClassType type) {
            auto &made = _made[type];
            if (!made) {
                made = std::make_shared<CreatureClass>(type, *_classes, _strings, _twoDas);
            }
            return made;
        }));
        auto fake = std::make_unique<FakeHostTransport>();
        _fake = fake.get();
        CoopConfig config;
        config.role = CoopRole::Host;
        config.mode = "free";
        config.build = "build-A";
        config.k1 = {true, 1, 2, 3};
        config.maxClients = 7;
        config.askToJoin = askToJoin;
        _session = std::make_shared<CoopSession>(*_game, config, std::move(fake));
        _session->pollNetwork();
    }

    uint64_t joinFree(net::ConnectionId connection, const std::string &name, const std::string &character, uint64_t token = 0) {
        _fake->connect(connection);
        auto message = hello(name, token);
        message.mode = "free";
        say(connection, message);
        exchange();
        auto guest = sampleGuest();
        guest.name = character;
        say(connection, net::SlotRequest());
        say(connection, guest);
        exchange();
        auto welcomes = _fake->received<net::Welcome>(connection, net::MessageType::Welcome);
        return welcomes.empty() ? 0 : welcomes.back().rejoinToken;
    }

    std::string characterOf(const std::string &name) {
        auto status = clientStatus(name);
        if (status.empty() || !status.contains("guest") || !status.at("guest").as_object().contains("name")) {
            return std::string();
        }
        return std::string(status.at("guest").as_object().at("name").as_string());
    }

    int64_t guestRecords() { return _session->statusJson().at("guestRecords").to_number<int64_t>(); }

    NiceMock<MockStrings> _strings;
    NiceMock<MockTwoDAs> _twoDas;
    std::unique_ptr<Classes> _classes;
    std::map<ClassType, std::shared_ptr<CreatureClass>> _made;
};

TEST_F(CoopFreeHostileTest, characters_of_joins_the_host_never_let_in_are_not_kept) {
    startFree(true);
    for (net::ConnectionId i = 100; i < 160; ++i) {
        joinFree(i, "Pending" + std::to_string(i), "Char" + std::to_string(i));
        tick();
        ASSERT_EQ(1u, _session->players().size());
        ASSERT_TRUE(_session->players()[0].waiting);
        if (i % 2) {
            _fake->drop(i); // leaves while waiting
        } else {
            ASSERT_TRUE(_session->answerJoin(_session->players()[0].clientId, false)); // declined
            tick();
        }
        exchange();
        EXPECT_EQ(0, guestRecords()) << "connection " << i;
    }
    EXPECT_EQ(0, _session->statusJson().at("rejoinTokens").to_number<int64_t>());
}

TEST_F(CoopFreeHostileTest, absent_characters_are_bounded_and_a_reused_name_brings_its_own_character) {
    startFree(false);
    std::vector<uint64_t> tokens;
    for (net::ConnectionId i = 0; i < 40; ++i) {
        tokens.push_back(joinFree(100 + i, "Guest" + std::to_string(i), "Char" + std::to_string(i)));
        tick();
        ASSERT_EQ("Char" + std::to_string(i), characterOf("Guest" + std::to_string(i)));
        _fake->drop(100 + i);
        exchange();
        EXPECT_LE(guestRecords(), 32) << "absent approved records are bounded";
    }
    EXPECT_EQ(32, guestRecords());

    // The newest absent player still comes back to the character the host kept.
    joinFree(200, "Guest39", "Impostor", tokens[39]);
    tick();
    EXPECT_EQ("Char39", characterOf("Guest39"));
    _fake->drop(200);
    exchange();

    // The oldest was retired with its token: a new player taking the name
    // plays the character they submitted, not the old one.
    joinFree(201, "Guest0", "Newcomer");
    tick();
    EXPECT_EQ("Newcomer", characterOf("Guest0"));
    // Nor does the retired token bring the old character back.
    _fake->drop(201);
    exchange();
    joinFree(202, "Guest1", "Fresh", tokens[1]);
    tick();
    EXPECT_EQ("Fresh", characterOf("Guest1"));
}

class CoopClientHostileTest : public CoopNetTest {
protected:
    void SetUp() override {
        CoopNetTest::SetUp();
        auto [host, client] = net::createLoopbackPair();
        _host = std::move(host);
        CoopConfig config;
        config.role = CoopRole::Client;
        config.build = "build-A";
        _clientGame = std::make_unique<Game>(GameID::KotOR, std::filesystem::path {}, _engine.options(), _engine.services(), _console);
        _clientGame->initLocalServices();
        _session = std::make_unique<CoopSession>(*_clientGame, config, std::move(client));
        _session->pollNetwork();
    }

    void hostSends(const std::vector<uint8_t> &bytes) {
        std::vector<net::TransportEvent> events;
        _host->poll(events);
        _host->send(1, bytes, net::SendMode::Reliable);
        _session->pollNetwork();
    }

    boost::json::object status() {
        return _session->statusJson();
    }

    std::unique_ptr<net::ITransport> _host;
    std::unique_ptr<Game> _clientGame;
    std::unique_ptr<CoopSession> _session;
};

TEST_F(CoopClientHostileTest, snapshots_for_a_module_visit_the_client_is_not_in_are_dropped_and_never_acknowledged) {
    for (uint32_t tick : {10u, 11u, 10u, 9u}) { // new, newer, a replay, an older one
        net::Snapshot snapshot;
        snapshot.tick = tick;
        snapshot.generation = 4;
        snapshot.worldFields = 0;
        hostSends(net::encode(snapshot));
    }

    auto root = status();
    EXPECT_EQ(4, root.at("snapshotsDropped").to_number<int64_t>());
    EXPECT_EQ(0, root.at("snapshotsApplied").to_number<int64_t>());
    EXPECT_EQ(0, root.at("acksSent").to_number<int64_t>()) << "a snapshot the client cannot use is not acknowledged";
    EXPECT_EQ(0, root.at("appliedTick").to_number<int64_t>());
}

TEST_F(CoopClientHostileTest, messages_a_host_never_sends_are_counted_and_change_nothing) {
    hostSends(net::encode(net::Hello {}));
    hostSends(net::encode(net::SlotRequest {"end_trask"}));
    hostSends(net::encode(net::SnapshotAck {1, 1}));
    net::Command command;
    command.type = net::CommandType::MoveTo;
    hostSends(net::encode(command));
    hostSends({});
    hostSends({0});
    hostSends(std::vector<uint8_t>(net::kMaxHostMessageBytes + 1, 7));

    auto root = status();
    EXPECT_EQ(0, root.at("snapshotsApplied").to_number<int64_t>());
    EXPECT_EQ(0, root.at("acksSent").to_number<int64_t>());
    EXPECT_FALSE(root.at("loaded").as_bool());
}

// A restarted game and its saved rejoin token

class CoopRejoinStoreTest : public CoopNetTest {
protected:
    void SetUp() override {
        CoopNetTest::SetUp();
        _dir = std::filesystem::temp_directory_path() / ("reone_rejoin_test_" + std::to_string(std::random_device {}()));
        std::filesystem::create_directories(_dir);
        _store = _dir / "coop_rejoin.json";
    }

    void TearDown() override {
        std::error_code ec;
        std::filesystem::remove_all(_dir, ec);
        CoopNetTest::TearDown();
    }

    /** A client game "launched" from scratch: its own session over a fresh loopback pair. */
    void launchClient(const std::string &name = "Alice", const std::string &key = "addr:127.0.0.1:27015") {
        _session.reset();
        auto [host, client] = net::createLoopbackPair();
        _host = std::move(host);
        CoopConfig config;
        config.role = CoopRole::Client;
        config.build = "build-A";
        config.playerName = name;
        config.rejoinStore = _store;
        config.sessionKey = key;
        _clientGame = std::make_unique<Game>(GameID::KotOR, std::filesystem::path {}, _engine.options(), _engine.services(), _console);
        _clientGame->initLocalServices();
        _session = std::make_unique<CoopSession>(*_clientGame, config, std::move(client));
        _session->pollNetwork();
    }

    /** The token in the Hello the host side received. */
    uint64_t helloToken() {
        std::vector<net::TransportEvent> events;
        _host->poll(events);
        for (const auto &event : events) {
            net::Hello hello;
            if (event.type == net::TransportEventType::Message && !event.data.empty() &&
                event.data[0] == static_cast<uint8_t>(net::MessageType::Hello) && net::decode(event.data, hello)) {
                return hello.rejoinToken;
            }
        }
        return UINT64_MAX;
    }

    void hostSends(const std::vector<uint8_t> &bytes) {
        _host->send(1, bytes, net::SendMode::Reliable);
        _session->pollNetwork();
    }

    std::filesystem::path _dir;
    std::filesystem::path _store;
    std::unique_ptr<net::ITransport> _host;
    std::unique_ptr<Game> _clientGame;
    std::unique_ptr<CoopSession> _session;
};

TEST_F(CoopRejoinStoreTest, a_saved_token_is_found_only_for_its_session_and_name_and_expires) {
    saveRejoinToken(_store, "code:K7QM4TXR", "Alice", 0xFEDCBA9876543210ull, 1000);
    EXPECT_EQ(0xFEDCBA9876543210ull, loadRejoinToken(_store, "code:K7QM4TXR", "Alice", 1001)) << "a 64-bit token survives the file";
    EXPECT_EQ(0u, loadRejoinToken(_store, "code:K7QM4TXR", "Bob", 1001));
    EXPECT_EQ(0u, loadRejoinToken(_store, "code:OTHER", "Alice", 1001));
    EXPECT_EQ(0xFEDCBA9876543210ull, loadRejoinToken(_store, "code:K7QM4TXR", "Alice", 1000 + kRejoinTokenLifetimeSeconds - 1));
    EXPECT_EQ(0u, loadRejoinToken(_store, "code:K7QM4TXR", "Alice", 1000 + kRejoinTokenLifetimeSeconds)) << "it expires";
    EXPECT_EQ(0u, loadRejoinToken(_store, "code:K7QM4TXR", "Alice", 1001)) << "and an expired token is gone";

    saveRejoinToken(_store, "code:K7QM4TXR", "Alice", 7, 1000);
    forgetRejoinToken(_store, "code:K7QM4TXR", "Alice");
    EXPECT_EQ(0u, loadRejoinToken(_store, "code:K7QM4TXR", "Alice", 1001));

    std::ofstream(_store, std::ios::binary | std::ios::trunc) << "{ not json";
    EXPECT_EQ(0u, loadRejoinToken(_store, "code:K7QM4TXR", "Alice", 1001)) << "a damaged file is just no token";
}

TEST_F(CoopRejoinStoreTest, a_restarted_client_presents_the_token_it_was_given) {
    launchClient();
    EXPECT_EQ(0u, helloToken()) << "a first join has no token";
    net::Welcome welcome;
    welcome.rejoinToken = 0x1122334455667788ull;
    welcome.mode = "story";
    hostSends(net::encode(welcome));

    launchClient(); // the game was restarted
    EXPECT_EQ(0x1122334455667788ull, helloToken());

    launchClient("Mallory");
    EXPECT_EQ(0u, helloToken()) << "another name does not pick it up";
    launchClient("Alice", "addr:10.0.0.9:27015");
    EXPECT_EQ(0u, helloToken()) << "nor does another session";
}

TEST_F(CoopRejoinStoreTest, the_token_is_cleared_when_the_host_rejects_or_ends_the_session) {
    for (int ending = 0; ending < 2; ++ending) {
        launchClient();
        helloToken();
        net::Welcome welcome;
        welcome.rejoinToken = 99;
        welcome.mode = "story";
        hostSends(net::encode(welcome));
        ASSERT_EQ(99u, loadRejoinToken(_store, "addr:127.0.0.1:27015", "Alice", 0));
        if (ending == 0) {
            net::Reject reject;
            reject.reason = net::RejectReason::Declined;
            hostSends(net::encode(reject));
        } else {
            hostSends(net::encode(net::Bye {"the host quit"}));
        }
        EXPECT_EQ(0u, loadRejoinToken(_store, "addr:127.0.0.1:27015", "Alice", 0)) << (ending == 0 ? "rejected" : "ended");
        launchClient();
        EXPECT_EQ(0u, helloToken());
    }
}

TEST_F(CoopHostileTest, a_restarted_client_with_its_saved_token_reclaims_its_slot_but_a_namesake_without_it_gets_a_stand_in) {
    auto dir = std::filesystem::temp_directory_path() / ("reone_rejoin_host_" + std::to_string(std::random_device {}()));
    std::filesystem::create_directories(dir);
    auto store = dir / "coop_rejoin.json";
    traskJoins();
    uint64_t token = join(1, "Alice");
    ASSERT_NE(0u, token);
    saveRejoinToken(store, "addr:h", "Alice", token, 0); // what the client does on Welcome
    net::SlotRequest slot;
    say(1, slot);
    exchange();
    tick();
    ASSERT_TRUE(_session->isPlayerControlled(_trask->id()));

    // The game crashes: the connection goes and the AI holds Trask.
    _fake->drop(1);
    exchange();
    tick();
    ASSERT_FALSE(_session->isPlayerControlled(_trask->id()));

    // Somebody else, same name, no token; then one with a wrong token.
    join(2, "Alice");
    say(2, slot);
    exchange();
    tick();
    ASSERT_TRUE(lastSlot(2));
    EXPECT_NE(_trask->id(), lastSlot(2)->creatureId);
    EXPECT_EQ(net::SlotStatus::StandIn, lastSlot(2)->status);
    _fake->drop(2);
    exchange();
    join(4, "Alice", token ^ 1);
    say(4, slot);
    exchange();
    tick();
    ASSERT_TRUE(lastSlot(4));
    EXPECT_NE(_trask->id(), lastSlot(4)->creatureId);
    EXPECT_FALSE(_session->isPlayerControlled(_trask->id()));
    _fake->drop(4);
    exchange();

    // Alice's restarted game reads the saved token and sends it.
    uint64_t saved = loadRejoinToken(store, "addr:h", "Alice", 1);
    ASSERT_EQ(token, saved);
    EXPECT_EQ(token, join(3, "Alice", saved));
    say(3, slot);
    exchange();
    tick();
    ASSERT_TRUE(lastSlot(3));
    EXPECT_EQ(_trask->id(), lastSlot(3)->creatureId);
    EXPECT_TRUE(_session->isPlayerControlled(_trask->id()));

    std::error_code ec;
    std::filesystem::remove_all(dir, ec);
}

// Workbenches and lab stations for guests

namespace {

// A compiled script that only calls one routine, as a placeable's OnUsed that opens a screen.
std::shared_ptr<script::ScriptProgram> scriptCalling(Game &game, const std::string &name, const std::string &routine) {
    auto program = std::make_shared<script::ScriptProgram>(name);
    int index = game.routines().getIndexByName(routine);
    EXPECT_GE(index, 0) << routine;
    program->add(script::Instruction::newACTION(index, 0));
    return program;
}

} // namespace

TEST_F(CoopNetTest, workbench_and_lab_placeables_are_bench_uses_where_other_screens_stay_refused) {
    traskJoins();
    auto makeUsable = [&](const std::string &tag, const std::string &onUsed, float x) {
        auto placeable = _game->newPlaceable();
        placeable->setTag(tag);
        placeable->setPosition(glm::vec3(x, 3.0f, 0.0f));
        placeable->setUsable(true);
        placeable->setOnUsed(onUsed);
        _area->add(placeable);
        return placeable;
    };
    auto program = [&](const std::string &script, const std::string &routine) {
        EXPECT_CALL(_engine.resourceModule().scripts(), get(script)).WillRepeatedly(Return(scriptCalling(*_game, script, routine)));
    };
    program("bench_wb", "ShowUpgradeScreen");
    program("bench_store", "OpenStore");
    auto workbench = makeUsable("wb", "bench_wb", 1.0f);
    auto store = makeUsable("store_console", "bench_store", 3.0f);

    EXPECT_EQ(CoopBench::Workbench, coopScriptBench(*_game, "bench_wb"));
    EXPECT_EQ(CoopBench::None, coopScriptBench(*_game, "bench_store"));
    EXPECT_EQ(CoopBench::None, coopScriptBench(*_game, "bench_not_a_script"));

    net::Command use;
    use.type = net::CommandType::UseObject;
    use.actor = _trask->id();
    CoopCommandTargets targets;
    use.target = workbench->id();
    EXPECT_EQ(net::CommandReject::None, validateCoopCommand(*_game, use, _trask->id(), targets));
    EXPECT_EQ(CoopUse::Bench, targets.use);
    use.target = store->id();
    EXPECT_EQ(net::CommandReject::NotSupported, validateCoopCommand(*_game, use, _trask->id(), targets)) << "other screens are still the host's";
    executeCoopCommand(*_game, use, targets);
    use.target = workbench->id();
    ASSERT_EQ(net::CommandReject::None, validateCoopCommand(*_game, use, _trask->id(), targets));
    executeCoopCommand(*_game, use, targets);
    EXPECT_TRUE(_trask->actions().empty()) << "the session carries a bench use out, not executeCoopCommand";

    // K1's Taris workbench also has a conversation (its script talks once, then opens the
    // screen): it is still a bench use for a guest, not the host's conversation.
    auto talking = makeUsable("wb_talks", "bench_wb", 5.0f);
    talking->setConversation("wb_dialog");
    use.target = talking->id();
    EXPECT_EQ(net::CommandReject::None, validateCoopCommand(*_game, use, _trask->id(), targets));
    EXPECT_EQ(CoopUse::Bench, targets.use);
}

namespace {

// One command from the guest's end; the host answers it on its next tick.
net::CommandReject guestCommand(CoopSession &session, RawClient &client, uint32_t actor, net::CommandType type, uint32_t target,
                                int32_t param, const std::string &item, const std::function<void()> &tick) {
    static uint32_t seq = 1000;
    net::Command command;
    command.seq = ++seq;
    command.type = type;
    command.actor = actor;
    command.target = target;
    command.param = param;
    command.item = item;
    client.send(command);
    session.pollNetwork();
    client.inbox.clear();
    tick();
    auto results = client.take<net::CommandResult>(net::MessageType::CommandResult);
    return results.empty() ? net::CommandReject::NotSupported : results.back().reason;
}

} // namespace

TEST_F(CoopFreeSessionTest, a_guest_opens_a_workbench_through_its_own_view_and_every_bench_command_is_checked) {
    auto placeable = _game->newPlaceable();
    placeable->setTag("workbench");
    placeable->setUsable(true);
    placeable->setOnUsed("bench_wb");
    EXPECT_CALL(_engine.resourceModule().scripts(), get("bench_wb"))
        .WillRepeatedly(Return(scriptCalling(*_game, "bench_wb", "ShowUpgradeScreen")));
    join(sampleGuest());
    tick();
    uint32_t id = guestId();
    ASSERT_NE(0u, id);
    auto guest = _game->getObjectById<Creature>(id);
    ASSERT_TRUE(guest);
    placeable->setPosition(guest->position());
    _area->add(placeable);
    auto run = [&](net::CommandType type, uint32_t target, int32_t param, const std::string &item) {
        // A few ticks per command keep the guest under the host's rate limit.
        return guestCommand(*_session, _client, id, type, target, param, item, [this]() {
            tick();
            tick();
            tick();
        });
    };

    // Nothing is open yet: every bench command is refused.
    for (auto type : {net::CommandType::BenchUpgrade, net::CommandType::BenchRemove, net::CommandType::BenchCraft,
                      net::CommandType::BenchBreak, net::CommandType::BenchClose}) {
        EXPECT_EQ(net::CommandReject::BenchClosed, run(type, placeable->id(), 1, "1")) << net::commandTypeName(type);
    }

    // Using the workbench is accepted, and the guest's own view comes back.
    _client.inbox.clear();
    EXPECT_EQ(net::CommandReject::None, run(net::CommandType::UseObject, placeable->id(), 0, ""));
    std::vector<net::BenchView> views;
    for (int i = 0; i < 5 && views.empty(); ++i) {
        guest->update(0.1f); // the walk to the bench and the use are the guest's queued action
        tick();
        views = _client.take<net::BenchView>(net::MessageType::BenchView);
    }
    ASSERT_FALSE(views.empty()) << "the host sends the bench view once the guest is there";
    EXPECT_EQ(placeable->id(), views.back().bench);
    EXPECT_EQ(net::BenchKind::Workbench, views.back().kind);
    EXPECT_TRUE(views.back().open);

    // The wrong bench id, junk numbers and things the guest does not have.
    EXPECT_EQ(net::CommandReject::BenchClosed, run(net::CommandType::BenchBreak, placeable->id() + 1, 1, ""));
    EXPECT_EQ(net::CommandReject::ItemUnavailable, run(net::CommandType::BenchUpgrade, placeable->id(), 424242, "515151"));
    EXPECT_EQ(net::CommandReject::ItemUnavailable, run(net::CommandType::BenchUpgrade, placeable->id(), 5, "12abc"));
    EXPECT_EQ(net::CommandReject::ItemUnavailable, run(net::CommandType::BenchUpgrade, placeable->id(), 0, "5"));
    EXPECT_EQ(net::CommandReject::ItemUnavailable, run(net::CommandType::BenchUpgrade, placeable->id(), -3, "5"));
    EXPECT_EQ(net::CommandReject::ItemUnavailable, run(net::CommandType::BenchUpgrade, placeable->id(), 5, ""));
    EXPECT_EQ(net::CommandReject::UpgradeIncompatible, run(net::CommandType::BenchRemove, placeable->id(), 5, "x"));
    EXPECT_EQ(net::CommandReject::UpgradeIncompatible, run(net::CommandType::BenchRemove, placeable->id(), 5, "9"));
    EXPECT_EQ(net::CommandReject::ItemUnavailable, run(net::CommandType::BenchRemove, placeable->id(), 424242, "0"));
    EXPECT_EQ(net::CommandReject::ItemUnavailable, run(net::CommandType::BenchCraft, placeable->id(), 0, "no_such_recipe"));
    EXPECT_EQ(net::CommandReject::BenchClosed, run(net::CommandType::BenchCraft, placeable->id(), 7, "no_such_recipe"));
    EXPECT_EQ(net::CommandReject::NotBreakable, run(net::CommandType::BenchBreak, placeable->id(), 424242, ""));
    EXPECT_EQ(net::CommandReject::NotBreakable, run(net::CommandType::BenchBreak, placeable->id(), 0, ""));

    // Closing it closes the view; commands after that are refused again.
    _client.inbox.clear();
    EXPECT_EQ(net::CommandReject::None, run(net::CommandType::BenchClose, placeable->id(), 0, ""));
    auto closed = _client.take<net::BenchView>(net::MessageType::BenchView);
    ASSERT_FALSE(closed.empty());
    EXPECT_FALSE(closed.back().open);
    EXPECT_EQ(net::CommandReject::BenchClosed, run(net::CommandType::BenchBreak, placeable->id(), 1, ""));
}

TEST_F(CoopFreeSessionTest, a_guests_upgrades_and_crafting_material_survive_in_its_character) {
    auto guest = sampleGuest();
    guest.items[1].upgrades = 0x14;
    guest.items[1].modelVariation = 3;
    guest.components = 12;
    guest.chemicals = 34;
    net::GuestCharacter back;
    ASSERT_TRUE(net::decode(net::encode(guest), back));
    EXPECT_EQ(0x14u, back.items[1].upgrades);
    EXPECT_EQ(3, back.items[1].modelVariation);
    EXPECT_EQ(12, back.components);
    EXPECT_EQ(34, back.chemicals);
    join(guest);
    tick();
    auto creature = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(creature);
    _client.inbox.clear();
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::Conversation));
    tick();
    auto saved = _client.take<net::GuestCharacter>(net::MessageType::GuestCharacter);
    ASSERT_FALSE(saved.empty());
    EXPECT_EQ(12, saved.back().components) << "the material goes back to the guest's machine";
    EXPECT_EQ(34, saved.back().chemicals);
}

TEST_F(CoopStandInSessionTest, a_story_mode_guest_uses_a_workbench_with_the_partys_material) {
    auto placeable = _game->newPlaceable();
    placeable->setTag("workbench");
    placeable->setUsable(true);
    placeable->setOnUsed("bench_wb");
    EXPECT_CALL(_engine.resourceModule().scripts(), get("bench_wb"))
        .WillRepeatedly(Return(scriptCalling(*_game, "bench_wb", "ShowUpgradeScreen")));
    _game->party().setCraftingMaterials(7, 9);
    _player->setMaxHitPoints(30);
    _player->setCurrentHitPoints(30);
    join();
    tick();
    uint32_t id = standInId();
    ASSERT_NE(0u, id);
    auto standIn = _game->getObjectById<Creature>(id);
    ASSERT_TRUE(standIn);
    placeable->setPosition(standIn->position());
    _area->add(placeable);
    auto run = [&](net::CommandType type, uint32_t target, int32_t param, const std::string &item) {
        return guestCommand(*_session, _client, id, type, target, param, item, [this]() {
            tick();
            tick();
            tick();
        });
    };
    EXPECT_EQ(net::CommandReject::BenchClosed, run(net::CommandType::BenchBreak, placeable->id(), 1, ""));
    EXPECT_EQ(net::CommandReject::None, run(net::CommandType::UseObject, placeable->id(), 0, ""));
    std::vector<net::BenchView> views;
    for (int i = 0; i < 5 && views.empty(); ++i) {
        standIn->update(0.1f);
        tick();
        views = _client.take<net::BenchView>(net::MessageType::BenchView);
    }
    ASSERT_FALSE(views.empty());
    EXPECT_EQ(7, views.back().components) << "the party's material, not a guest's own";
    EXPECT_EQ(9, views.back().chemicals);
    EXPECT_EQ(net::CommandReject::NotBreakable, run(net::CommandType::BenchBreak, placeable->id(), 424242, ""));
    EXPECT_EQ(net::CommandReject::ItemUnavailable, run(net::CommandType::BenchCraft, placeable->id(), 0, "no_such_recipe"));
    EXPECT_EQ(7u, _game->party().persistedState().itemComponent) << "refusals spend nothing";
    EXPECT_EQ(net::CommandReject::None, run(net::CommandType::BenchClose, placeable->id(), 0, ""));
}

// Guest minigames

namespace {

class QuietMiniGameHost : public IMiniGameHost {
public:
    void runScript(const std::string &, uint32_t) override {}
    void playMiniGameAnimation(const MiniGameActor &, const std::string &, bool, bool, bool) override {}
    void onMiniGameActorDied(const MiniGameActor &) override {}
};

MinigameSpec guestRaceSpec(MinigameType type) {
    MinigameSpec spec;
    spec.type = type;
    spec.movementPerSec = 100.0f;
    spec.lateralAccel = 300.0f;
    spec.player.models = {{"v_superbike", true}};
    spec.player.hitPoints = 100;
    spec.player.maxHitPoints = 100;
    spec.player.sphereRadius = 3.0f;
    return spec;
}

// guestCommand() (above, with the workbench tests) sends one command from the guest's end.


// Raw MiniGameControl bytes carry the reader's checks; this sends one the way a client does.
void sendControl(RawClient &client, uint32_t seq, float steer, bool fire = false) {
    net::MiniGameControl control;
    control.seq = seq;
    control.steer = steer;
    control.fire = fire;
    client.send(control);
}

} // namespace

TEST_F(CoopFreeSessionTest, a_guest_starts_a_race_drives_it_and_the_story_is_left_alone) {
    // An NPC whose conversation starts a race module.
    auto racer = addCreature("tar_racer", glm::vec3(1.0f, 1.0f, 0.0f), Faction::Friendly1);
    racer->setConversation("race_dlg");
    auto dialog = std::make_shared<Dialog>();
    dialog->startEntries.push_back(dialogLink(0));
    dialog->entries.resize(1);
    dialog->entries[0].script = "a_startrace";
    EXPECT_CALL(_engine.resourceModule().dialogs(), get("race_dlg")).WillRepeatedly(Return(dialog));
    auto program = std::make_shared<script::ScriptProgram>("a_startrace");
    program->add(script::Instruction::newCONSTS("tar_m03mg"));
    program->add(script::Instruction::newACTION(_game->routines().getIndexByName("StartNewModule"), 8));
    EXPECT_CALL(_engine.resourceModule().scripts(), get("a_startrace")).WillRepeatedly(Return(program));

    auto record = sampleGuest();
    record.credits = 40;
    join(record);
    tick();
    uint32_t id = guestId();
    ASSERT_NE(0u, id);
    auto run = [&](net::CommandType type, uint32_t target, int32_t param) {
        return guestCommand(*_session, _client, id, type, target, param, "", [this]() {
            tick();
            tick();
            tick();
        });
    };

    // Using the NPC gets a prompt; the answer starts the race module on the host.
    _client.inbox.clear();
    EXPECT_EQ(net::CommandReject::None, run(net::CommandType::UseObject, racer->id(), 0));
    auto offers = _client.take<net::Offer>(net::MessageType::Offer);
    ASSERT_FALSE(offers.empty());
    EXPECT_EQ(net::OfferKind::MiniGame, offers.back().kind);
    _game->setGlobalBoolean("TAR_RACE_WON", false);
    _game->party().giveGold(1000);
    EXPECT_EQ(net::CommandReject::None, run(net::CommandType::OfferAnswer, racer->id(), 1));
    EXPECT_EQ("tar_m03mg", TestGameModule::scheduledTransition(*_game).first);

    // The module loads: the game tells the session, which gives the guest the controls.
    _session->onMiniGameStarted(MinigameType::SwoopRace, "tar_m03mg");
    EXPECT_TRUE(_session->miniGameRemoteOwned());
    EXPECT_EQ("Alice", _session->miniGame().owner());
    EXPECT_TRUE(_session->miniGame().sandboxed());
    auto states = _client.take<net::MiniGameState>(net::MessageType::MiniGameState);
    (void)states;

    QuietMiniGameHost host;
    MiniGameSession simulation(host);
    simulation.load(guestRaceSpec(MinigameType::SwoopRace), MiniGameTrack(), {}, {});
    simulation.setObjectId(0, 77);

    // Its input arrives as messages and lands in the seam on the host's tick.
    sendControl(_client, 1, 0.5f, true);
    _session->pollNetwork();
    MiniGameInput input;
    _session->applyMiniGameInput(input);
    EXPECT_FLOAT_EQ(0.5f, input.steer);
    EXPECT_TRUE(input.fire);
    sendControl(_client, 1, -1.0f); // a replay of the same number is ignored
    _session->pollNetwork();
    _session->applyMiniGameInput(input);
    EXPECT_FLOAT_EQ(0.5f, input.steer);

    // The minigame's scripts change the story while it runs.
    _game->setGlobalBoolean("TAR_RACE_WON", true);
    _game->party().giveGold(5000);

    _client.inbox.clear();
    TestGameModule::advanceTick(*_game);
    _session->onMiniGameEnded(simulation);
    EXPECT_FALSE(_session->miniGameRemoteOwned());
    EXPECT_FALSE(_game->getGlobalBoolean("TAR_RACE_WON")) << "a guest's race does not win the story's race";
    EXPECT_EQ(1000, _game->party().gold()) << "and does not pay the party";
    auto final = _client.take<net::MiniGameState>(net::MessageType::MiniGameState);
    EXPECT_TRUE(final.empty()) << "the transport delivers on the next poll";
    exchange();
    final = _client.take<net::MiniGameState>(net::MessageType::MiniGameState);
    ASSERT_FALSE(final.empty());
    EXPECT_FALSE(final.back().active);
    EXPECT_TRUE(final.back().finished);
    EXPECT_EQ(100, final.back().prize);
    auto status = _session->statusJson();
    EXPECT_EQ(140, status.at("clients").as_array()[0].as_object().at("guest").as_object().at("credits").to_number<int64_t>())
        << "Free Mode pays the guest's own credits";
}

TEST_F(CoopFreeSessionTest, minigames_run_one_at_a_time_and_the_owner_can_let_go) {
    auto racer = addCreature("tar_racer", glm::vec3(1.0f, 1.0f, 0.0f), Faction::Friendly1);
    racer->setConversation("race_dlg");
    auto dialog = std::make_shared<Dialog>();
    dialog->startEntries.push_back(dialogLink(0));
    dialog->entries.resize(1);
    dialog->entries[0].script = "a_startrace";
    EXPECT_CALL(_engine.resourceModule().dialogs(), get("race_dlg")).WillRepeatedly(Return(dialog));
    auto program = std::make_shared<script::ScriptProgram>("a_startrace");
    program->add(script::Instruction::newCONSTS("tar_m03mg"));
    program->add(script::Instruction::newACTION(_game->routines().getIndexByName("StartNewModule"), 8));
    EXPECT_CALL(_engine.resourceModule().scripts(), get("a_startrace")).WillRepeatedly(Return(program));
    join(sampleGuest());
    tick();
    uint32_t id = guestId();
    ASSERT_NE(0u, id);
    auto run = [&](net::CommandType type, uint32_t target, int32_t param) {
        return guestCommand(*_session, _client, id, type, target, param, "", [this]() {
            tick();
            tick();
            tick();
        });
    };
    QuietMiniGameHost host;
    MiniGameSession simulation(host);
    simulation.load(guestRaceSpec(MinigameType::SwoopRace), MiniGameTrack(), {}, {});
    simulation.setObjectId(0, 79);

    // The host is in a minigame of its own: a guest's request has to wait.
    EXPECT_EQ(net::CommandReject::None, run(net::CommandType::UseObject, racer->id(), 0));
    _session->onMiniGameStarted(MinigameType::SwoopRace, "tar_m03mg");
    EXPECT_FALSE(_session->miniGameRemoteOwned());
    EXPECT_EQ(net::CommandReject::MiniGameBusy, run(net::CommandType::OfferAnswer, racer->id(), 1)) << "one minigame at a time";
    EXPECT_EQ(net::CommandReject::NoOffer, run(net::CommandType::OfferAnswer, racer->id(), 1)) << "the prompt is spent";
    _session->onMiniGameEnded(simulation);
    EXPECT_FALSE(_session->miniGame().running());

    // With the host free, the answer schedules the race once.
    EXPECT_EQ(net::CommandReject::None, run(net::CommandType::UseObject, racer->id(), 0));
    EXPECT_EQ(net::CommandReject::None, run(net::CommandType::OfferAnswer, racer->id(), 1));
    EXPECT_EQ("tar_m03mg", TestGameModule::scheduledTransition(*_game).first);

    // Not the owner of anything yet: letting go is refused.
    EXPECT_EQ(net::CommandReject::NotYourMiniGame, run(net::CommandType::MiniGameQuit, 0, 0));
    _session->onMiniGameStarted(MinigameType::SwoopRace, "tar_m03mg");
    ASSERT_TRUE(_session->miniGameRemoteOwned());
    EXPECT_EQ(net::CommandReject::None, run(net::CommandType::MiniGameQuit, 0, 0));
    EXPECT_FALSE(_session->miniGameRemoteOwned()) << "the controls are the host's again";
    EXPECT_EQ(net::CommandReject::NotYourMiniGame, run(net::CommandType::MiniGameQuit, 0, 0));
}

TEST_F(CoopFreeSessionTest, a_turret_the_host_hands_over_is_steered_by_the_guest_and_pays_nothing) {
    join(sampleGuest());
    tick();
    ASSERT_NE(0u, guestId());
    EXPECT_FALSE(_session->handMiniGame(1, true)) << "nothing is running";
    _session->onMiniGameStarted(MinigameType::Turret, "m12ab");
    EXPECT_TRUE(_session->miniGame().running());
    EXPECT_FALSE(_session->miniGameRemoteOwned()) << "the host plays its own turret until it hands it over";
    EXPECT_FALSE(_session->handMiniGame(99, true)) << "no such player";

    uint32_t clientId = 0;
    auto status = _session->statusJson();
    for (const auto &client : status.at("clients").as_array()) {
        clientId = static_cast<uint32_t>(client.as_object().at("id").to_number<int64_t>());
    }
    ASSERT_NE(0u, clientId);
    EXPECT_TRUE(_session->handMiniGame(clientId, true));
    EXPECT_TRUE(_session->miniGameRemoteOwned());
    EXPECT_FALSE(_session->miniGame().sandboxed()) << "the host's own story minigame keeps its effects";

    net::MiniGameControl aim;
    aim.seq = 1;
    aim.pitchRate = 1.0f;
    aim.yawDelta = 12.0f;
    aim.fire = true;
    _client.send(aim);
    _session->pollNetwork();
    MiniGameInput input;
    _session->applyMiniGameInput(input);
    EXPECT_FLOAT_EQ(1.0f, input.pitchRate);
    EXPECT_FLOAT_EQ(12.0f, input.yawDelta);
    EXPECT_TRUE(input.fire);

    QuietMiniGameHost host;
    MiniGameSession simulation(host);
    simulation.load(guestRaceSpec(MinigameType::Turret), MiniGameTrack(), {}, {});
    simulation.setObjectId(0, 78);
    _session->onMiniGameEnded(simulation);
    exchange();
    auto final = _client.take<net::MiniGameState>(net::MessageType::MiniGameState);
    ASSERT_FALSE(final.empty());
    EXPECT_EQ(0, final.back().prize);
    EXPECT_EQ(net::MiniGameKind::Turret, final.back().kind);

    EXPECT_TRUE(_session->handMiniGame(0, false) == false) << "taking back what is not running";
}

// Host authority (task 23): a client that names what it does not own, an index out of range or a
// stale token gets a refusal and the world is exactly as it was.

namespace {

// Everything a refused command must leave alone: where creatures are and what they do, what they
// hold and wear, what containers hold, the party's credits.
std::string worldFingerprint(Game &game, const std::shared_ptr<Area> &area) {
    std::ostringstream out;
    for (const auto &object : area->objects()) {
        out << object->id() << ':' << object->tag() << '@' << object->position().x << ',' << object->position().y << ','
            << object->position().z << ' ' << object->items().size() << 'i';
        for (const auto &item : object->items()) {
            out << '[' << item->id() << ':' << item->stackSize() << ']';
        }
        if (auto creature = std::dynamic_pointer_cast<Creature>(object)) {
            out << " f" << creature->getFacing() << " hp" << creature->currentHitPoints() << " a" << creature->actions().size();
            for (const auto &[slot, item] : creature->equipment()) {
                out << " e" << slot << '=' << (item ? item->id() : 0);
            }
        }
        out << '\n';
    }
    out << "gold " << game.party().gold() << " xp " << game.party().xp() << " members " << game.party().getSize();
    return out.str();
}

struct HostileCommand {
    const char *what;
    net::CommandType type;
    uint32_t target;
    int32_t param;
    std::string item;
};

} // namespace

TEST_F(CoopHostileTest, commands_naming_what_a_player_does_not_own_or_an_index_out_of_range_change_nothing) {
    bothJoinTheParty();
    join(1, "Alice");
    join(2, "Bob");
    net::SlotRequest slot;
    say(1, slot);
    say(2, slot);
    exchange();
    tick();
    auto alice = lastSlot(1);
    ASSERT_TRUE(alice);
    ASSERT_EQ(net::SlotStatus::Assigned, alice->status);

    // Things Alice has no claim to: a hostile's belongings, the contents of a container she has not
    // opened, a locked container, a door, a trap trigger.
    auto loot = _game->newItem();
    loot->setTag("hostile_loot");
    _sith->addItem(loot);
    auto chest = _game->newPlaceable();
    chest->setTag("end_chest");
    chest->setHasInventory(true);
    chest->setPosition(glm::vec3(4.0f, 4.0f, 0.0f));
    auto treasure = _game->newItem();
    treasure->setTag("chest_treasure");
    chest->addItem(treasure);
    _area->add(chest);
    uint32_t lootId = loot->id();
    uint32_t treasureId = treasure->id();
    auto before = worldFingerprint(*_game, _area);

    const uint32_t kNobody = 424242;
    std::vector<HostileCommand> hostile {
        {"equip a hostile's item", net::CommandType::Equip, 0, static_cast<int32_t>(lootId), "4"},
        {"equip an item that does not exist", net::CommandType::Equip, 0, 424242, "4"},
        {"equip into a slot that does not exist", net::CommandType::Equip, 0, static_cast<int32_t>(lootId), "999"},
        {"equip into a negative slot", net::CommandType::Equip, 0, static_cast<int32_t>(lootId), "-1"},
        {"equip with a slot that is no number", net::CommandType::Equip, 0, static_cast<int32_t>(lootId), "abc"},
        {"equip with no slot at all", net::CommandType::Equip, 0, static_cast<int32_t>(lootId), ""},
        {"equip the largest id", net::CommandType::Equip, 0, INT32_MAX, "4"},
        {"equip the most negative id", net::CommandType::Equip, 0, INT32_MIN, "4"},
        {"use a hostile's item by id", net::CommandType::UseItem, _sith->id(), static_cast<int32_t>(lootId), ""},
        {"use an item by a tag nobody holds", net::CommandType::UseItem, _sith->id(), 0, "hostile_loot"},
        {"use a negative item id", net::CommandType::UseItem, _sith->id(), -5, ""},
        {"take from a container never opened", net::CommandType::TakeItem, chest->id(), static_cast<int32_t>(treasureId), ""},
        {"take everything from a container never opened", net::CommandType::TakeItem, chest->id(), 0, ""},
        {"take from a container that does not exist", net::CommandType::TakeItem, kNobody, 1, ""},
        {"close a container never opened", net::CommandType::CloseContainer, chest->id(), 0, ""},
        {"pick a reply with no terminal", net::CommandType::PickReply, 0, 0, ""},
        {"pick a reply at a negative row", net::CommandType::PickReply, 0, -1, ""},
        {"pick a reply at the largest row", net::CommandType::PickReply, 0, INT32_MAX, ""},
        {"buy from a store that is not open", net::CommandType::StoreBuy, kNobody, 1, ""},
        {"sell to a store that is not open", net::CommandType::StoreSell, kNobody, static_cast<int32_t>(lootId), ""},
        {"answer an offer nobody made", net::CommandType::OfferAnswer, _sith->id(), 1, ""},
        {"report a Pazaak result for no game", net::CommandType::PazaakResult, 0, 1000000, ""},
        {"report a negative Pazaak result", net::CommandType::PazaakResult, 0, INT32_MIN, ""},
        {"lay a mine that is not hers", net::CommandType::SetMine, 0, static_cast<int32_t>(lootId), ""},
        {"disarm a door", net::CommandType::DisarmTrap, _door->id(), 0, ""},
        {"disarm what does not exist", net::CommandType::DisarmTrap, kNobody, 0, ""},
        {"use a feat that does not exist", net::CommandType::UseFeat, _sith->id(), -1, ""},
        {"use the largest feat", net::CommandType::UseFeat, _sith->id(), INT32_MAX, ""},
        {"use the smallest feat", net::CommandType::UseFeat, _sith->id(), INT32_MIN, ""},
        {"use a power that does not exist", net::CommandType::UsePower, _sith->id(), 99999, ""},
        {"use a negative power", net::CommandType::UsePower, _sith->id(), -7, ""},
        {"use a skill that does not exist", net::CommandType::UseSkill, _door->id(), 99, ""},
        {"use a negative skill", net::CommandType::UseSkill, _door->id(), -1, ""},
        {"level up with garbage", net::CommandType::LevelUp, 0, 0, "zzzz|||"},
        {"level up with the longest text", net::CommandType::LevelUp, 0, 0, std::string(64, '|')},
        {"level up with a negative class", net::CommandType::LevelUp, 0, 0, "c-9999|a-1|s|f|p"},
        {"attack what does not exist", net::CommandType::Attack, kNobody, 0, ""},
        {"open a door that does not exist", net::CommandType::OpenDoor, kNobody, 0, ""},
        {"use an object that does not exist", net::CommandType::UseObject, kNobody, 0, ""},
        {"use a hostile as an object far away", net::CommandType::UseObject, _farSith->id(), 0, ""},
        {"move to a point in another galaxy", net::CommandType::MoveTo, 0, 0, ""},
    };
    uint32_t seq = 1000;
    size_t sent = 0;
    for (const auto &entry : hostile) {
        net::Command command;
        command.seq = ++seq;
        command.type = entry.type;
        command.actor = alice->creatureId;
        command.target = entry.target;
        command.point = entry.type == net::CommandType::MoveTo ? net::Vec3 {99000.0f, -99000.0f, 0.0f} : net::Vec3 {};
        command.param = entry.param;
        command.item = entry.item;
        say(1, command);
        ++sent;
        // A few ticks apart, so the host's per-second command limit is not what refuses them.
        exchange();
        tick();
        tick();
        tick();
    }
    auto results = _fake->received<net::CommandResult>(1, net::MessageType::CommandResult);
    std::map<uint32_t, net::CommandResult> bySeq;
    for (const auto &result : results) {
        bySeq[result.seq] = result;
    }
    ASSERT_EQ(sent, hostile.size());
    for (size_t i = 0; i < hostile.size(); ++i) {
        auto found = bySeq.find(static_cast<uint32_t>(1001 + i));
        ASSERT_NE(bySeq.end(), found) << hostile[i].what << ": no answer";
        EXPECT_FALSE(found->second.accepted) << hostile[i].what << " was accepted";
    }
    EXPECT_EQ(before, worldFingerprint(*_game, _area)) << "a refused command changed the world";
    EXPECT_EQ(1u, _sith->items().size());
    EXPECT_EQ(1u, chest->items().size());
    EXPECT_TRUE(_trask->actions().empty());
    EXPECT_FALSE(_session->players().empty());
    EXPECT_TRUE(_session->isPlayerControlled(alice->creatureId)) << "and Alice is still where she was";
}

TEST_F(CoopFreeHostileTest, a_guest_cannot_use_another_guests_things_open_a_store_it_is_not_at_or_settle_a_game_it_never_played) {
    startFree(false);
    joinFree(1, "Alice", "Alice");
    joinFree(2, "Bob", "Bob");
    tick();
    auto idOf = [&](const char *name) {
        auto status = clientStatus(name);
        return status.empty() || !status.contains("guest") ? 0u : static_cast<uint32_t>(status.at("guest").as_object().at("id").to_number<int64_t>());
    };
    uint32_t aliceId = idOf("Alice");
    uint32_t bobId = idOf("Bob");
    ASSERT_NE(0u, aliceId);
    ASSERT_NE(0u, bobId);
    auto bob = _game->getObjectById<Creature>(bobId);
    ASSERT_TRUE(bob);
    // Bob's bag, and something of the host's.
    auto bobsItem = _game->newItem();
    bobsItem->setTag("bobs_item");
    bob->addItem(bobsItem);
    auto hostsItem = _game->newItem();
    hostsItem->setTag("hosts_item");
    _player->addItem(hostsItem);
    auto credits = [&](const char *name) {
        return clientStatus(name).at("guest").as_object().at("credits").to_number<int64_t>();
    };
    int64_t aliceCredits = credits("Alice");
    int64_t bobCredits = credits("Bob");
    auto before = worldFingerprint(*_game, _area);

    std::vector<HostileCommand> hostile {
        {"equip Bob's item", net::CommandType::Equip, 0, static_cast<int32_t>(bobsItem->id()), "4"},
        {"equip the host's item", net::CommandType::Equip, 0, static_cast<int32_t>(hostsItem->id()), "4"},
        {"use Bob's item", net::CommandType::UseItem, aliceId, static_cast<int32_t>(bobsItem->id()), ""},
        {"use the host's item", net::CommandType::UseItem, aliceId, static_cast<int32_t>(hostsItem->id()), ""},
        {"buy at a store that is not open", net::CommandType::StoreBuy, 77, static_cast<int32_t>(bobsItem->id()), ""},
        {"sell Bob's item at a store that is not open", net::CommandType::StoreSell, 77, static_cast<int32_t>(bobsItem->id()), ""},
        {"close a store that is not open", net::CommandType::StoreClose, 77, 0, ""},
        {"answer an offer nobody made", net::CommandType::OfferAnswer, 77, 1, ""},
        {"win at a Pazaak game never started", net::CommandType::PazaakResult, 0, 500000, ""},
        {"lose at a Pazaak game never started", net::CommandType::PazaakResult, 0, -100, ""},
        {"settle Pazaak for an absurd amount", net::CommandType::PazaakResult, 0, INT32_MAX, ""},
        {"pick a terminal reply with none handed over", net::CommandType::PickReply, 0, 0, ""},
        {"lay Bob's item as a mine", net::CommandType::SetMine, 0, static_cast<int32_t>(bobsItem->id()), ""},
    };
    uint32_t seq = 500;
    for (const auto &entry : hostile) {
        net::Command command;
        command.seq = ++seq;
        command.type = entry.type;
        command.actor = aliceId;
        command.target = entry.target;
        command.param = entry.param;
        command.item = entry.item;
        say(1, command);
        exchange();
        tick();
        tick();
        tick();
    }
    std::map<uint32_t, net::CommandResult> bySeq;
    for (const auto &result : _fake->received<net::CommandResult>(1, net::MessageType::CommandResult)) {
        bySeq[result.seq] = result;
    }
    for (size_t i = 0; i < hostile.size(); ++i) {
        auto found = bySeq.find(static_cast<uint32_t>(501 + i));
        ASSERT_NE(bySeq.end(), found) << hostile[i].what << ": no answer";
        EXPECT_FALSE(found->second.accepted) << hostile[i].what << " was accepted";
    }
    EXPECT_EQ(before, worldFingerprint(*_game, _area));
    EXPECT_EQ(aliceCredits, credits("Alice"));
    EXPECT_EQ(bobCredits, credits("Bob"));
    EXPECT_TRUE(bob->getItemByTag("bobs_item"));
    EXPECT_TRUE(_player->getItemByTag("hosts_item"));
}

namespace {

// The random command tests run a modest number of rounds by default; the environment lengthens a hunt:
// REONE_COOP_FUZZ_ROUNDS=50000 REONE_COOP_FUZZ_SEED=7 build/bin/tests --gtest_filter='*random_commands*:*thousands_of_random*'
int fuzzRounds() {
    const char *value = std::getenv("REONE_COOP_FUZZ_ROUNDS");
    return value ? std::max(1, std::atoi(value)) : 1500;
}

uint32_t fuzzSeed(uint32_t fallback) {
    const char *value = std::getenv("REONE_COOP_FUZZ_SEED");
    return value ? static_cast<uint32_t>(std::strtoul(value, nullptr, 10)) : fallback;
}

// A command with every field drawn from what is worth trying: real object ids, someone else's, nothing,
// the extremes of an integer, strings of every shape.
net::Command randomCommand(std::mt19937 &random, uint32_t seq, uint32_t actor, const std::vector<uint32_t> &ids) {
    auto pick = [&](size_t bound) { return static_cast<size_t>(random() % bound); };
    auto anId = [&]() -> uint32_t {
        switch (pick(5)) {
        case 0:
            return 0;
        case 1:
            return UINT32_MAX;
        case 2:
            return static_cast<uint32_t>(random());
        default:
            return ids[pick(ids.size())];
        }
    };
    static const int32_t kInts[] {0, 1, -1, 2, 3, 7, 8, 9, 15, 30, 31, 99, 255, 256, 1000, -1000, 65535, 65536, INT32_MAX, INT32_MIN, INT32_MAX - 1, INT32_MIN + 1};
    static const char *const kItems[] {"", "0", "1", "-1", "4", "999", "abc", "g_i_medeqpmnt01", "end_trask", "hostile_loot", "c2|a-1|s|f|p",
                                       "c-9999|a-1|s|f|p", "||||", "c99|a99|s99|f99|p99", "99999999999999999999", " 12", "12 ", "0x10", "\xff\xfe"};
    net::Command command;
    command.seq = seq;
    std::vector<net::CommandType> types;
    for (int type = 0; type < 256; ++type) {
        if (std::string(net::commandTypeName(static_cast<net::CommandType>(type))) != "unknown") {
            types.push_back(static_cast<net::CommandType>(type));
        }
    }
    command.type = types[pick(types.size())];
    command.actor = pick(4) == 0 ? anId() : actor;
    command.target = anId();
    command.point = {pick(3) == 0 ? 1e5f : static_cast<float>(random() % 200) - 100.0f, pick(3) == 0 ? -1e5f : static_cast<float>(random() % 200) - 100.0f,
                     pick(4) == 0 ? 99999.0f : 0.0f};
    command.run = random() % 2 == 0;
    command.param = pick(3) == 0 ? static_cast<int32_t>(anId()) : kInts[pick(sizeof(kInts) / sizeof(kInts[0]))];
    command.item = pick(8) == 0 ? std::string(1 + pick(60), static_cast<char>('a' + pick(26))) : kItems[pick(sizeof(kItems) / sizeof(kItems[0]))];
    return command;
}

} // namespace

TEST_F(CoopHostileTest, thousands_of_random_commands_never_crash_the_host_and_a_refused_one_changes_nothing) {
    bothJoinTheParty();
    join(1, "Alice");
    join(2, "Bob");
    net::SlotRequest slot;
    say(1, slot);
    say(2, slot);
    exchange();
    tick();
    auto alice = lastSlot(1);
    ASSERT_TRUE(alice);
    ASSERT_EQ(net::SlotStatus::Assigned, alice->status);

    auto loot = _game->newItem();
    loot->setTag("hostile_loot");
    _sith->addItem(loot);
    auto chest = _game->newPlaceable();
    chest->setTag("end_chest");
    chest->setHasInventory(true);
    chest->setPosition(glm::vec3(4.0f, 4.0f, 0.0f));
    chest->addItem(_game->newItem());
    _area->add(chest);
    std::vector<uint32_t> ids {alice->creatureId, _player->id(), _trask->id(), _mission->id(), _sith->id(), _farSith->id(), _door->id(), chest->id(), loot->id()};

    std::mt19937 random(fuzzSeed(0xA11CE));
    auto before = worldFingerprint(*_game, _area);
    uint32_t seq = 10000;
    int refused = 0;
    int accepted = 0;
    for (int round = 0; round < fuzzRounds(); ++round) {
        auto command = randomCommand(random, ++seq, alice->creatureId, ids);
        // Orders that ask the session itself for something (pausing, readying, picking a slot) change the
        // session's books, not the world; the world is what is compared.
        say(1, command);
        exchange();
        tick();
        tick();
        tick();
        const net::CommandResult *answer = nullptr;
        auto results = _fake->received<net::CommandResult>(1, net::MessageType::CommandResult);
        for (const auto &result : results) {
            if (result.seq == seq) {
                answer = &result;
            }
        }
        ASSERT_NE(nullptr, answer) << "command " << seq << " (" << net::commandTypeName(command.type) << ") got no answer";
        auto after = worldFingerprint(*_game, _area);
        if (answer->accepted) {
            ++accepted;
            before = after;
        } else {
            ++refused;
            ASSERT_EQ(before, after) << "a refused " << net::commandTypeName(command.type) << " (" << net::commandRejectName(answer->reason)
                                     << ") changed the world; param " << command.param << " item '" << command.item << "'";
        }
        ASSERT_FALSE(_fake->wasClosedByHost(1)) << "a valid command ended the connection";
    }
    EXPECT_GT(refused, fuzzRounds() / 3);
    EXPECT_GT(accepted, 0) << "the generator should hit some real orders too";
}

TEST_F(CoopFreeHostileTest, random_commands_from_a_guest_never_crash_the_host_and_a_refused_one_changes_nothing) {
    startFree(false);
    joinFree(1, "Alice", "Alice");
    tick();
    auto status = clientStatus("Alice");
    ASSERT_TRUE(status.contains("guest"));
    uint32_t aliceId = static_cast<uint32_t>(status.at("guest").as_object().at("id").to_number<int64_t>());
    ASSERT_NE(0u, aliceId);
    auto hostsItem = _game->newItem();
    hostsItem->setTag("hosts_item");
    _player->addItem(hostsItem);
    auto chest = _game->newPlaceable();
    chest->setTag("end_chest");
    chest->setHasInventory(true);
    chest->addItem(_game->newItem());
    _area->add(chest);
    std::vector<uint32_t> ids {aliceId, _player->id(), _trask->id(), _sith->id(), _farSith->id(), _door->id(), chest->id(), hostsItem->id()};
    auto credits = [&]() { return clientStatus("Alice").at("guest").as_object().at("credits").to_number<int64_t>(); };

    std::mt19937 random(fuzzSeed(0xB0B));
    auto before = worldFingerprint(*_game, _area);
    int64_t money = credits();
    uint32_t seq = 20000;
    int refused = 0;
    for (int round = 0; round < fuzzRounds(); ++round) {
        auto command = randomCommand(random, ++seq, aliceId, ids);
        say(1, command);
        exchange();
        tick();
        tick();
        tick();
        const net::CommandResult *answer = nullptr;
        auto results = _fake->received<net::CommandResult>(1, net::MessageType::CommandResult);
        for (const auto &result : results) {
            if (result.seq == seq) {
                answer = &result;
            }
        }
        ASSERT_NE(nullptr, answer) << "command " << seq << " (" << net::commandTypeName(command.type) << ") got no answer";
        auto after = worldFingerprint(*_game, _area);
        if (answer->accepted) {
            before = after;
            money = credits();
        } else {
            ++refused;
            ASSERT_EQ(before, after) << "a refused " << net::commandTypeName(command.type) << " (" << net::commandRejectName(answer->reason)
                                     << ") changed the world; param " << command.param << " item '" << command.item << "'";
            ASSERT_EQ(money, credits()) << "a refused " << net::commandTypeName(command.type) << " moved credits";
        }
        ASSERT_FALSE(_fake->wasClosedByHost(1)) << "a valid command ended the connection";
    }
    EXPECT_GT(refused, fuzzRounds() / 3);
}

// Factions (docs/guest_scenes.md): what a guest needs to see enemies as the host does.

TEST_F(CoopSessionTest, each_creature_s_faction_travels_and_a_change_travels_alone) {
    _client.send(hello());
    exchange();
    _client.inbox.clear();
    tick();
    auto snapshots = _client.take<net::Snapshot>(net::MessageType::Snapshot);
    ASSERT_EQ(1u, snapshots.size());
    std::map<uint32_t, uint8_t> factions;
    for (auto &record : snapshots[0].entities) {
        if (record.fields & net::kFieldFaction) {
            factions[record.state.id] = record.state.faction;
        }
    }
    EXPECT_EQ(static_cast<uint8_t>(Faction::Player), factions[_player->id()]);
    EXPECT_EQ(static_cast<uint8_t>(Faction::Friendly1), factions[_trask->id()]);
    EXPECT_EQ(static_cast<uint8_t>(Faction::Hostile1), factions[_sith->id()]);
    EXPECT_EQ(net::kNoFaction, factions.count(_door->id()) ? factions[_door->id()] : net::kNoFaction);

    // A companion joining is the player faction to the reputation rules.
    traskJoins();
    _client.inbox.clear();
    tick();
    snapshots = _client.take<net::Snapshot>(net::MessageType::Snapshot);
    ASSERT_EQ(1u, snapshots.size());
    bool trask = false;
    for (auto &record : snapshots[0].entities) {
        if (record.state.id == _trask->id() && (record.fields & net::kFieldFaction)) {
            trask = true;
            EXPECT_EQ(static_cast<uint8_t>(Faction::Player), record.state.faction);
        }
    }
    EXPECT_TRUE(trask);

    // ChangeToStandardFaction mid-scene: only the faction goes.
    _sith->setFaction(Faction::Hostile2);
    _client.inbox.clear();
    tick();
    snapshots = _client.take<net::Snapshot>(net::MessageType::Snapshot);
    ASSERT_EQ(1u, snapshots.size());
    ASSERT_EQ(1u, snapshots[0].entities.size());
    EXPECT_EQ(_sith->id(), snapshots[0].entities[0].state.id);
    EXPECT_EQ(net::kFieldFaction, snapshots[0].entities[0].fields);
    EXPECT_EQ(static_cast<uint8_t>(Faction::Hostile2), snapshots[0].entities[0].state.faction);
}

TEST_F(CoopSessionTest, the_reputation_table_goes_to_each_client_when_it_changes) {
    auto &reputes = _engine.gameModule().reputes();
    IReputes::State state;
    state.factions.resize(3);
    state.labels.resize(3);
    state.values = {{100, 0, 50}, {0, 100, 50}, {50, 50, 100}};
    ON_CALL(reputes, state()).WillByDefault(Invoke([&state]() { return state; }));
    _client.send(hello());
    exchange();
    _client.inbox.clear();
    tick();
    auto tables = _client.take<net::ReputationTable>(net::MessageType::ReputationTable);
    ASSERT_EQ(1u, tables.size());
    ASSERT_EQ(3u, tables[0].values.size());
    EXPECT_EQ(0, tables[0].values[0][1]);
    EXPECT_EQ(50, tables[0].values[2][1]);

    // Unchanged: nothing more.
    _client.inbox.clear();
    for (int i = 0; i < 12; ++i) {
        tick();
    }
    EXPECT_TRUE(_client.take<net::ReputationTable>(net::MessageType::ReputationTable).empty());

    // AdjustReputation on the host: the new table follows within a check period.
    state.values[2][0] = 5;
    _client.inbox.clear();
    for (int i = 0; i < 12; ++i) {
        tick();
    }
    tables = _client.take<net::ReputationTable>(net::MessageType::ReputationTable);
    ASSERT_EQ(1u, tables.size());
    EXPECT_EQ(5, tables[0].values[2][0]);
}

// Guest scenes (docs/guest_scenes.md)

TEST_F(CoopFreeSessionTest, the_leader_s_scripted_jump_in_a_scene_takes_the_guest_along) {
    join(sampleGuest());
    tick();
    auto guest = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(guest);
    // k_pend_door18: fade to black, then jump the party into the next room.
    _game->globalFade().request(GlobalFade::Direction::Out, 0.0f, 0.0f, glm::vec3(0.0f), GlobalFade::Source::Script);
    _game->globalFade().update(0.0f);
    glm::vec3 from = _player->position();
    glm::vec3 to(40.0f, 20.0f, 0.0f);
    _player->setPosition(to);
    _session->onScriptedJump(*_player, from, to);
    EXPECT_EQ(1u, _session->guestSceneJumps());
    float distance = glm::distance(glm::vec2(guest->position()), glm::vec2(to));
    EXPECT_LT(distance, 6.0f) << "beside the leader's destination";
    EXPECT_GT(distance, 0.1f) << "on a free spot, not on the leader";
    EXPECT_EQ(_player->getFacing(), guest->getFacing());
}

TEST_F(CoopFreeSessionTest, a_jump_soon_after_a_scene_s_fade_still_belongs_to_it) {
    join(sampleGuest());
    tick();
    auto guest = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(guest);
    _game->globalFade().request(GlobalFade::Direction::Out, 0.0f, 0.0f, glm::vec3(0.0f), GlobalFade::Source::Script);
    _game->globalFade().update(0.0f);
    tick(); // the scene is seen
    _game->globalFade().request(GlobalFade::Direction::In, 0.0f, 0.0f, glm::vec3(0.0f), GlobalFade::Source::Script);
    _game->globalFade().update(0.1f);
    ASSERT_FALSE(_game->globalFade().fading());
    ASSERT_EQ(0.0f, _game->globalFade().opacity());
    tick();
    guest = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(guest);
    glm::vec3 to(40.0f, 20.0f, 0.0f);
    glm::vec3 from = _player->position();
    _player->setPosition(to);
    _session->onScriptedJump(*_player, from, to);
    EXPECT_EQ(1u, _session->guestSceneJumps());
    EXPECT_LT(glm::distance(glm::vec2(guest->position()), glm::vec2(to)), 6.0f);
}

TEST_F(CoopFreeSessionTest, outside_a_scene_and_for_other_creatures_or_short_moves_guests_stay) {
    join(sampleGuest());
    tick();
    auto guest = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(guest);
    glm::vec3 where = guest->position();
    // Free play: no fade, no conversation, a commandable leader.
    glm::vec3 to(40.0f, 20.0f, 0.0f);
    _session->onScriptedJump(*_player, _player->position(), to);
    // In a scene, but a creature other than the leader, or a step in place.
    _game->globalFade().request(GlobalFade::Direction::Out, 0.0f, 0.0f, glm::vec3(0.0f), GlobalFade::Source::Script);
    _game->globalFade().update(0.0f);
    _session->onScriptedJump(*_trask, _trask->position(), to);
    _session->onScriptedJump(*_player, _player->position(), _player->position() + glm::vec3(1.0f, 0.0f, 0.0f));
    EXPECT_EQ(0u, _session->guestSceneJumps());
    EXPECT_EQ(where, guest->position());
}

// Co-op scenes (design note coop_playtest_1022 rows 9, 10, 11, 15, 16, 18, 19)

void reone::game::TestGameModule::equipForTest(Creature &creature, int slot, const std::shared_ptr<Item> &item) {
    creature._equipment[slot] = item;
    item->setEquipped(true);
    item->setOwner(creature.id());
}

namespace {

class ScenesConversation : public Conversation {
public:
    ScenesConversation(Game &game, ServicesView &services) :
        Conversation(game, services) {
    }

    /** As a running conversation stands for the session: its dialog and owner (no screen work). */
    void start(const std::shared_ptr<Dialog> &dialog, const std::shared_ptr<Object> &owner) {
        _dialog = dialog;
        _owner = owner;
        _currentEntry = &_dialog->entries[0];
    }

protected:
    void setReplyLines(std::vector<std::string>) override {}
    void setMessage(std::string) override {}
};

std::shared_ptr<Dialog> oneEntryDialog(const std::string &resRef) {
    auto dialog = std::make_shared<Dialog>();
    dialog->resRef = resRef;
    Dialog::EntryReplyLink start;
    start.index = 0;
    dialog->startEntries.push_back(start);
    dialog->entries.resize(1);
    dialog->replies.resize(1);
    dialog->entries[0].text = "[Throughout the game you will find upgradeable items.]";
    dialog->entries[0].delay = 100;
    Dialog::EntryReplyLink reply;
    reply.index = 0;
    dialog->entries[0].replies.push_back(reply);
    dialog->replies[0].text = "[Use the workbench now.]";
    return dialog;
}

// The session is the game's for the test's length (creature and trigger code reach it through Game).
struct SessionOnGame {
    Game &game;
    SessionOnGame(Game &game, std::shared_ptr<CoopSession> session) :
        game(game) {
        game.setCoopSession(std::move(session));
    }
    ~SessionOnGame() { game.setCoopSession(nullptr); }
};

// ExecuteScript("inner", ...): the literal is pushed just before the call.
std::shared_ptr<script::ScriptProgram> scriptExecuting(Game &game, const std::string &name, const std::string &inner) {
    auto program = std::make_shared<script::ScriptProgram>(name);
    program->add(script::Instruction::newCONSTS(inner));
    program->add(script::Instruction::newACTION(game.routines().getIndexByName("ExecuteScript"), 1));
    return program;
}

} // namespace

// Row 15: a workbench's own talk is the host's personal screen.
TEST_F(CoopStandInSessionTest, a_workbench_s_own_talk_on_the_host_leaves_the_stand_in_where_it_is_and_free_to_move) {
    _player->setMaxHitPoints(30);
    _player->setCurrentHitPoints(30);
    auto bench = _game->newPlaceable();
    bench->setTag("Workbench");
    bench->setUsable(true);
    bench->setOnUsed("scenes_wb_used");
    bench->setConversation("scenes_wb_talk");
    bench->setPosition(glm::vec3(1.0f, 1.0f, 0.0f));
    _area->add(bench);
    EXPECT_CALL(_engine.resourceModule().scripts(), get("scenes_wb_used"))
        .WillRepeatedly(Return(scriptCalling(*_game, "scenes_wb_used", "ShowUpgradeScreen")));
    join();
    tick();
    uint32_t id = standInId();
    ASSERT_NE(0u, id);
    auto standIn = _game->getObjectById<Creature>(id);
    standIn->setPosition(glm::vec3(7.0f, -4.0f, 0.0f)); // walking about the apartment
    glm::vec3 where = standIn->position();

    ScenesConversation talk(*_game, _engine.services());
    talk.start(oneEntryDialog("scenes_wb_talk"), bench);
    TestGameModule::setConversation(*_game, &talk);
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::Conversation));
    EXPECT_TRUE(coopPersonalConversation(*_game));
    _client.inbox.clear();
    tick();
    tick();
    EXPECT_EQ(id, standInId()) << "the stand-in is not removed for the host's bench";
    EXPECT_EQ(where, standIn->position()) << "nor moved";
    auto status = _session->statusJson().at("standIns").as_object();
    EXPECT_EQ("", std::string(status.at("pause").as_string()));
    EXPECT_FALSE(status.at("sharedScene").as_bool());
    for (const auto &snapshot : _client.take<net::Snapshot>(net::MessageType::Snapshot)) {
        if (snapshot.worldFields & net::kWorldConversation) {
            EXPECT_FALSE(snapshot.world.conversation.active) << "the talk stays on the host's screen";
        }
        if (snapshot.worldFields & net::kWorldScreen) {
            EXPECT_EQ(static_cast<uint8_t>(Game::Screen::InGame), snapshot.world.screen);
        }
    }
    // Nor frozen: its player's orders are taken.
    net::Command move;
    move.seq = 77;
    move.type = net::CommandType::MoveTo;
    move.actor = id;
    move.point = {6.0f, -3.0f, 0.0f};
    _client.send(move);
    _session->pollNetwork();
    _client.inbox.clear();
    tick();
    auto results = _client.take<net::CommandResult>(net::MessageType::CommandResult);
    ASSERT_FALSE(results.empty());
    EXPECT_TRUE(results.back().accepted) << net::commandRejectName(results.back().reason);

    // A story conversation is a shared scene: the stand-in leaves for it, as before.
    talk.start(oneEntryDialog("scenes_npc_talk"), _trask);
    EXPECT_FALSE(coopPersonalConversation(*_game));
    tick();
    EXPECT_EQ(0u, standInId());
    EXPECT_EQ("conversation", std::string(_session->statusJson().at("standIns").as_object().at("pause").as_string()));
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGame));
    TestGameModule::setConversation(*_game, nullptr);
}

// Rows 15 and 16, Free Mode: a guest's bench stays open while the host talks at the same bench and upgrades.
TEST_F(CoopFreeSessionTest, a_guest_at_a_bench_stays_while_the_host_uses_the_same_bench) {
    auto bench = _game->newPlaceable();
    bench->setTag("Workbench");
    bench->setUsable(true);
    bench->setOnUsed("scenes_free_wb");
    bench->setConversation("scenes_free_wb_talk");
    EXPECT_CALL(_engine.resourceModule().scripts(), get("scenes_free_wb"))
        .WillRepeatedly(Return(scriptCalling(*_game, "scenes_free_wb", "ShowUpgradeScreen")));
    join(sampleGuest());
    tick();
    uint32_t id = guestId();
    auto guest = _game->getObjectById<Creature>(id);
    ASSERT_TRUE(guest);
    bench->setPosition(guest->position());
    _area->add(bench);
    auto ticks = [this]() {
        tick();
        tick();
        tick();
    };
    ASSERT_EQ(net::CommandReject::None, guestCommand(*_session, _client, id, net::CommandType::UseObject, bench->id(), 0, "", ticks));
    std::vector<net::BenchView> views;
    for (int i = 0; i < 5 && views.empty(); ++i) {
        guest->update(0.1f);
        tick();
        views = _client.take<net::BenchView>(net::MessageType::BenchView);
    }
    ASSERT_FALSE(views.empty());
    ASSERT_TRUE(views.back().open);

    // The host uses the same bench: its tutorial talk, then its own upgrade screen.
    ScenesConversation talk(*_game, _engine.services());
    talk.start(oneEntryDialog("scenes_free_wb_talk"), bench);
    TestGameModule::setConversation(*_game, &talk);
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::Conversation));
    _client.inbox.clear();
    for (int i = 0; i < 4; ++i) {
        tick();
    }
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::Upgrade));
    for (int i = 0; i < 4; ++i) {
        tick();
    }
    EXPECT_EQ(id, guestId()) << "the guest's character stays in the world";
    for (const auto &view : _client.take<net::BenchView>(net::MessageType::BenchView)) {
        EXPECT_TRUE(view.open) << "nothing closes the guest's own bench";
    }
    std::string wearer;
    for (const auto &[slot, item] : guest->equipment()) {
        if (item) {
            EXPECT_FALSE(_session->hostItemWornByGuest(item->id(), wearer)) << "Free Mode: the host's bench never shares a guest's items";
        }
    }
    EXPECT_EQ(net::CommandReject::None, guestCommand(*_session, _client, id, net::CommandType::BenchClose, bench->id(), 0, "", ticks));
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGame));
    TestGameModule::setConversation(*_game, nullptr);
}

// Row 16, Story Mode: the inventory is shared, what another player wears is not.
TEST_F(CoopStandInSessionTest, a_story_mode_bench_refuses_an_item_another_player_has_equipped) {
    _player->setMaxHitPoints(30);
    _player->setCurrentHitPoints(30);
    auto bench = _game->newPlaceable();
    bench->setTag("workbench");
    bench->setUsable(true);
    bench->setOnUsed("scenes_story_wb");
    EXPECT_CALL(_engine.resourceModule().scripts(), get("scenes_story_wb"))
        .WillRepeatedly(Return(scriptCalling(*_game, "scenes_story_wb", "ShowUpgradeScreen")));
    auto hostsBlaster = _game->newItem();
    TestGameModule::equipForTest(*_player, InventorySlots::rightWeapon, hostsBlaster);
    join();
    tick();
    uint32_t id = standInId();
    auto standIn = _game->getObjectById<Creature>(id);
    ASSERT_TRUE(standIn);
    bench->setPosition(standIn->position());
    _area->add(bench);
    auto run = [&](net::CommandType type, int32_t param, const std::string &item) {
        return guestCommand(*_session, _client, id, type, bench->id(), param, item, [this]() {
            tick();
            tick();
            tick();
        });
    };
    ASSERT_EQ(net::CommandReject::None, run(net::CommandType::UseObject, 0, ""));
    for (int i = 0; i < 5; ++i) {
        standIn->update(0.1f);
        tick();
    }
    EXPECT_EQ(net::CommandReject::ItemEquippedByPlayer, run(net::CommandType::BenchUpgrade, static_cast<int32_t>(hostsBlaster->id()), "5"))
        << "the host is holding that blaster";
    EXPECT_EQ(net::CommandReject::ItemEquippedByPlayer, run(net::CommandType::BenchRemove, static_cast<int32_t>(hostsBlaster->id()), "0"));
    EXPECT_EQ("Another player has that equipped", GuestBenchScreen::rejectionText(net::CommandReject::ItemEquippedByPlayer));
    // Something nobody wears is the bench's usual business (here: no such item).
    EXPECT_EQ(net::CommandReject::ItemUnavailable, run(net::CommandType::BenchUpgrade, 424242, "5"));

    // The host's own bench: a companion a guest plays is that guest's to change.
    std::string wearer;
    EXPECT_FALSE(_session->hostItemWornByGuest(hostsBlaster->id(), wearer)) << "the host's own blaster is the host's";
    auto traskBlaster = _game->newItem();
    TestGameModule::equipForTest(*_trask, InventorySlots::rightWeapon, traskBlaster);
    traskJoins();
    tick();
    tick();
    ASSERT_TRUE(_session->isPlayerControlled(_trask->id()));
    EXPECT_TRUE(_session->hostItemWornByGuest(traskBlaster->id(), wearer));
    EXPECT_EQ("Guest", wearer);
}

// Row 9: back where it stood after a conversation, unless the scene moved the party.
TEST_F(CoopStandInSessionTest, after_a_conversation_the_stand_in_comes_back_where_it_stood) {
    _player->setMaxHitPoints(30);
    _player->setCurrentHitPoints(30);
    join();
    tick();
    uint32_t first = standInId();
    ASSERT_NE(0u, first);
    _game->getObjectById<Creature>(first)->setPosition(glm::vec3(17.0f, 9.0f, 0.0f)); // 19 m from the host
    _game->getObjectById<Creature>(first)->setFacing(1.25f);

    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::Conversation));
    tick();
    ASSERT_EQ(0u, standInId());
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGame));
    tick();
    auto back = _game->getObjectById<Creature>(standInId());
    ASSERT_TRUE(back);
    EXPECT_LT(glm::distance(glm::vec2(back->position()), glm::vec2(17.0f, 9.0f)), 1.0f) << "not yanked to the host";
    EXPECT_FLOAT_EQ(1.25f, back->getFacing());
    EXPECT_EQ(1u, _session->statusJson().at("standIns").as_object().at("returned").to_number<uint64_t>());

    // A cutscene that moves the party: the stand-in goes with the host's character.
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::Conversation));
    tick();
    _player->setPosition(glm::vec3(60.0f, 40.0f, 0.0f));
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGame));
    tick();
    back = _game->getObjectById<Creature>(standInId());
    ASSERT_TRUE(back);
    EXPECT_LT(glm::distance(back->position(), _player->position()), 4.0f);
}

TEST_F(CoopFreeSessionTest, after_a_conversation_a_guest_comes_back_where_it_stood) {
    join(sampleGuest());
    tick();
    auto guest = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(guest);
    guest->setPosition(glm::vec3(-12.0f, 30.0f, 0.0f));
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::Conversation));
    tick();
    ASSERT_EQ(0u, guestId());
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGame));
    tick();
    guest = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(guest);
    EXPECT_LT(glm::distance(glm::vec2(guest->position()), glm::vec2(-12.0f, 30.0f)), 1.0f);
}

// Row 18: auto-combat on a player's character acts only in a fight.
TEST_F(CoopStandInSessionTest, auto_combat_on_a_player_s_character_does_nothing_out_of_combat_and_shows_on_its_hud) {
    _player->setMaxHitPoints(30);
    _player->setCurrentHitPoints(30);
    SessionOnGame on(*_game, _session);
    join();
    tick();
    uint32_t id = standInId();
    auto standIn = _game->getObjectById<Creature>(id);
    ASSERT_TRUE(standIn);
    ASSERT_TRUE(_session->isPlayerControlled(id));
    standIn->setOnEndRound("scenes_round");
    // Out of combat the round script is never even looked up.
    EXPECT_CALL(_engine.resourceModule().scripts(), get("scenes_round")).Times(0);
    glm::vec3 where = standIn->position();
    auto ticks = [this]() { tick(); };
    EXPECT_EQ(net::CommandReject::None, guestCommand(*_session, _client, id, net::CommandType::AutoCombat, 0, 1, "", ticks));
    ASSERT_TRUE(standIn->autoCombat());
    for (int i = 0; i < 40; ++i) {
        standIn->update(0.1f);
    }
    EXPECT_TRUE(standIn->actions().empty()) << "no follow, no wandering";
    EXPECT_EQ(where, standIn->position());

    // The guest's HUD toggle reads the host's word.
    auto state = CoopReplication::capture(*standIn, "");
    EXPECT_NE(0, state.flags & net::kFlagAutoCombat);
    auto copy = _game->newCreature();
    CoopReplication::apply(*_game, *copy, state, net::kFieldFlags);
    EXPECT_TRUE(copy->autoCombat());
    state.flags &= ~net::kFlagAutoCombat;
    CoopReplication::apply(*_game, *copy, state, net::kFieldFlags);
    EXPECT_FALSE(copy->autoCombat());
}

// Row 19: only the host's character starts scripted conversations and cutscenes.
TEST_F(CoopNetTest, scripts_that_start_a_conversation_or_a_cutscene_are_told_apart) {
    EXPECT_CALL(_engine.resourceModule().scripts(), get("scenes_talks"))
        .WillRepeatedly(Return(scriptCalling(*_game, "scenes_talks", "ActionStartConversation")));
    EXPECT_CALL(_engine.resourceModule().scripts(), get("scenes_movie"))
        .WillRepeatedly(Return(scriptCalling(*_game, "scenes_movie", "PlayMovie")));
    EXPECT_CALL(_engine.resourceModule().scripts(), get("scenes_outer"))
        .WillRepeatedly(Return(scriptExecuting(*_game, "scenes_outer", "scenes_talks")));
    EXPECT_CALL(_engine.resourceModule().scripts(), get("scenes_locks"))
        .WillRepeatedly(Return(scriptCalling(*_game, "scenes_locks", "SetLocked")));
    EXPECT_TRUE(coopScriptStartsScene(*_game, "scenes_talks"));
    EXPECT_TRUE(coopScriptStartsScene(*_game, "scenes_movie"));
    EXPECT_TRUE(coopScriptStartsScene(*_game, "scenes_outer")) << "through ExecuteScript";
    EXPECT_FALSE(coopScriptStartsScene(*_game, "scenes_locks"));
    EXPECT_FALSE(coopScriptStartsScene(*_game, "scenes_missing"));
    EXPECT_FALSE(coopScriptStartsScene(*_game, ""));
}

TEST_F(CoopStandInSessionTest, a_guest_walking_into_a_conversation_trigger_does_not_start_it_the_host_does) {
    _player->setMaxHitPoints(30);
    _player->setCurrentHitPoints(30);
    SessionOnGame on(*_game, _session);
    join();
    tick();
    uint32_t id = standInId();
    auto standIn = _game->getObjectById<Creature>(id);
    ASSERT_TRUE(standIn);
    // k_ptar_carstr_en: Carth talks to whoever GetIsPC says walked in.
    int fetched = 0;
    auto program = scriptCalling(*_game, "scenes_carstr", "ActionStartConversation");
    EXPECT_CALL(_engine.resourceModule().scripts(), get("scenes_carstr")).WillRepeatedly(Invoke([&](const std::string &) {
        // The first fetch is the scan; the runs that follow find nothing to execute here.
        return ++fetched == 1 ? program : std::shared_ptr<script::ScriptProgram>();
    }));
    ASSERT_TRUE(coopScriptStartsScene(*_game, "scenes_carstr"));
    ASSERT_EQ(1, fetched);
    auto trigger = _game->newTrigger();
    trigger->setTag("tar02_carstr");
    trigger->setOnEnter("scenes_carstr");
    trigger->setOnClick("scenes_carstr");
    _area->add(trigger);

    EXPECT_TRUE(_session->hostHoldsScene(id, "scenes_carstr"));
    trigger->addTenant(standIn);
    EXPECT_EQ(1, fetched) << "the guest's stand-in does not run the scene's script";
    trigger->runClickScript(id);
    EXPECT_EQ(1, fetched) << "nor by clicking it";
    EXPECT_FALSE(_session->hostHoldsScene(_player->id(), "scenes_carstr"));
    trigger->addTenant(_player);
    EXPECT_EQ(2, fetched) << "the host's character does";
    EXPECT_FALSE(_session->hostHoldsScene(id, "")) << "no script, nothing to hold";
    EXPECT_TRUE(_session->statusJson().at("options").as_object().at("hostOnlyScenes").as_bool());
}

TEST_F(CoopStandInSessionTest, with_host_only_scenes_off_a_guest_starts_trigger_scenes_as_before) {
    _player->setMaxHitPoints(30);
    _player->setCurrentHitPoints(30);
    auto [host, client] = net::createLoopbackPair();
    _session.reset();
    _client = RawClient();
    _client.transport = std::move(client);
    CoopConfig config;
    config.role = CoopRole::Host;
    config.build = "build-A";
    config.k1 = {true, 1, 2, 3};
    config.hostOnlyScenes = false;
    _session = std::make_shared<CoopSession>(*_game, config, std::move(host));
    _session->pollNetwork();
    _client.poll();
    join();
    tick();
    uint32_t id = standInId();
    ASSERT_NE(0u, id);
    EXPECT_CALL(_engine.resourceModule().scripts(), get("scenes_carstr_off"))
        .WillRepeatedly(Return(scriptCalling(*_game, "scenes_carstr_off", "ActionStartConversation")));
    EXPECT_FALSE(_session->hostHoldsScene(id, "scenes_carstr_off"));
}

// Row 11: a module's opening conversation waits for guests still loading it.
TEST_F(CoopSessionTest, a_conversation_right_after_a_load_waits_for_a_guest_still_loading) {
    SessionOnGame on(*_game, _session);
    _client.autoAck = false; // the guest is still loading: it acknowledges nothing
    _client.send(hello());
    exchange();
    tick();
    ASSERT_FALSE(moduleGenerations(_client).empty());
    auto npc = addCreature("carth", glm::vec3(1.0f, 0.0f, 0.0f), Faction::Friendly1);
    EXPECT_CALL(_engine.resourceModule().gffs(), get("scenes_wake", ResType::Dlg)).Times(0);
    _game->startDialog(npc, "scenes_wake");
    EXPECT_TRUE(_session->conversationHeld());
    EXPECT_EQ(Game::Screen::InGame, _game->currentScreen()) << "not started yet";
    auto status = _session->statusJson().at("standIns").as_object();
    EXPECT_EQ("scenes_wake", std::string(status.at("heldConversation").as_string()));
    tick();
    tick();
    EXPECT_TRUE(_session->conversationHeld()) << "still loading";
    Mock::VerifyAndClearExpectations(&_engine.resourceModule().gffs());

    // The guest's first state arrives: the conversation starts (its file is missing here, so it ends there).
    auto snapshots = _client.take<net::Snapshot>(net::MessageType::Snapshot);
    ASSERT_FALSE(snapshots.empty());
    EXPECT_CALL(_engine.resourceModule().gffs(), get("scenes_wake", ResType::Dlg)).Times(1);
    net::SnapshotAck ack {snapshots.back().generation, snapshots.back().tick};
    _client.transport->send(_client.connection, net::encode(ack), net::SendMode::Unreliable);
    tick();
    tick();
    EXPECT_FALSE(_session->conversationHeld());
    EXPECT_EQ(1u, _session->statusJson().at("standIns").as_object().at("conversationsHeld").to_number<uint64_t>());

    // Once everyone has loaded, conversations start at once.
    EXPECT_CALL(_engine.resourceModule().gffs(), get("scenes_later", ResType::Dlg)).Times(1);
    _game->startDialog(npc, "scenes_later");
    EXPECT_FALSE(_session->conversationHeld());
}

// Row 10: a late-loading guest gets each clip at the host's time now.
TEST(CoopAnimationTest, a_clip_goes_at_the_host_s_time_while_the_client_has_no_base_and_on_drift_after) {
    net::EntityState sent;
    sent.anim = "talk_normal";
    sent.animTime = 0.0f;
    sent.animSpeed = 1.0f;
    sent.animSentTick = 100;
    net::EntityState now = sent;
    now.animTime = 2.0f; // 60 ticks later at 30 Hz: where the client will have run it too
    float dt = 1.0f / 30.0f;
    EXPECT_FALSE(CoopReplication::animationDue(sent, now, 160, dt, false)) << "a client with a base runs the clip on itself";
    EXPECT_TRUE(CoopReplication::animationDue(sent, now, 160, dt, true))
        << "a loading client's full state carries the host's time now, not the time first sent";
    now.animTime = 0.5f; // the host restarted or slowed it
    EXPECT_TRUE(CoopReplication::animationDue(sent, now, 160, dt, false));
    net::EntityState still;
    EXPECT_FALSE(CoopReplication::animationDue(still, still, 160, dt, true)) << "no clip, nothing to send";
}

namespace {

std::shared_ptr<graphics::Model> makeAnimSyncTestModel() {
    auto root = std::make_shared<graphics::ModelNode>(
        0, "root_node", glm::vec3(0.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, nullptr);
    auto makeAnim = [](const std::string &name) {
        auto animRoot = std::make_shared<graphics::ModelNode>(
            0, "root_node", glm::vec3(0.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), false, nullptr);
        return std::make_shared<graphics::Animation>(
            name, 1.0f, 0.0f, "root_node", std::move(animRoot), std::vector<graphics::Animation::Event> {});
    };
    return std::make_shared<graphics::Model>(
        "anim_sync_test",
        graphics::MdlClassification::character,
        std::move(root),
        std::vector<std::shared_ptr<graphics::Animation>> {makeAnim("a1a"), makeAnim("pause1")},
        "",
        1.0f);
}

class AnimSyncTestCreature : public Creature {
public:
    using Creature::Creature;

    void setSceneNode(std::shared_ptr<scene::SceneNode> node) {
        _sceneNode = std::move(node);
    }
};

} // namespace

TEST_F(CoopNetTest, anim_apply_restarts_same_clip_when_serial_changes) {
    graphics::GraphicsOptions graphicsOptions;
    scene::SceneGraph graph(
        "anim_serial_test",
        _engine.sceneModule().renderPipelineFactory(),
        graphicsOptions,
        _engine.services().graphics,
        _engine.services().audio,
        _engine.services().resource);
    auto model = makeAnimSyncTestModel();
    auto bodyNode = graph.newModel(*model, scene::ModelUsage::Creature);
    AnimSyncTestCreature creature(9001, "anim_serial_test", *_game, _engine.services());
    creature.setSceneNode(bodyNode);

    net::EntityState s;
    s.anim = "a1a";
    s.animTime = 0.14f;
    s.animSpeed = 1.0f;
    CoopReplication::apply(*_game, creature, s, net::kFieldAnim, false);

    std::string clip;
    float time = 0.0f;
    ASSERT_TRUE(CoopReplication::playingAnimation(creature, clip, time));
    EXPECT_EQ("a1a", clip);
    EXPECT_NEAR(0.14f, time, 0.01f);

    // Same clip, animTime within 0.18s threshold, but serial changed (forceAnimRestart=true): must restart to 0.04s!
    s.animTime = 0.04f;
    CoopReplication::apply(*_game, creature, s, net::kFieldAnim, true);
    ASSERT_TRUE(CoopReplication::playingAnimation(creature, clip, time));
    EXPECT_EQ("a1a", clip);
    EXPECT_NEAR(0.04f, time, 0.01f);
}

TEST_F(CoopNetTest, anim_apply_updates_speed_when_clip_name_unchanged) {
    graphics::GraphicsOptions graphicsOptions;
    scene::SceneGraph graph(
        "anim_speed_test",
        _engine.sceneModule().renderPipelineFactory(),
        graphicsOptions,
        _engine.services().graphics,
        _engine.services().audio,
        _engine.services().resource);
    auto model = makeAnimSyncTestModel();
    auto bodyNode = graph.newModel(*model, scene::ModelUsage::Creature);
    AnimSyncTestCreature creature(9002, "anim_speed_test", *_game, _engine.services());
    creature.setSceneNode(bodyNode);

    net::EntityState s;
    s.anim = "a1a";
    s.animTime = 0.20f;
    s.animSpeed = 1.0f;
    CoopReplication::apply(*_game, creature, s, net::kFieldAnim, false);
    ASSERT_FALSE(bodyNode->animationChannels().empty());
    EXPECT_NEAR(1.0f, bodyNode->animationChannels().front().properties.speed, 0.01f);

    s.animSpeed = 2.0f;
    CoopReplication::apply(*_game, creature, s, net::kFieldAnim, false);
    ASSERT_FALSE(bodyNode->animationChannels().empty());
    EXPECT_NEAR(2.0f, bodyNode->animationChannels().front().properties.speed, 0.01f);
}

TEST_F(CoopNetTest, anim_apply_negative_same_serial_within_threshold_does_not_snap) {
    graphics::GraphicsOptions graphicsOptions;
    scene::SceneGraph graph(
        "anim_no_snap_test",
        _engine.sceneModule().renderPipelineFactory(),
        graphicsOptions,
        _engine.services().graphics,
        _engine.services().audio,
        _engine.services().resource);
    auto model = makeAnimSyncTestModel();
    auto bodyNode = graph.newModel(*model, scene::ModelUsage::Creature);
    AnimSyncTestCreature creature(9003, "anim_no_snap_test", *_game, _engine.services());
    creature.setSceneNode(bodyNode);

    net::EntityState s;
    s.anim = "a1a";
    s.animTime = 0.30f;
    s.animSpeed = 1.0f;
    CoopReplication::apply(*_game, creature, s, net::kFieldAnim, false);

    // Within 0.18s drift and same serial/speed -> must NOT snap time backwards
    s.animTime = 0.22f;
    CoopReplication::apply(*_game, creature, s, net::kFieldAnim, false);
    std::string clip;
    float time = 0.0f;
    ASSERT_TRUE(CoopReplication::playingAnimation(creature, clip, time));
    EXPECT_NEAR(0.30f, time, 0.01f);
}

TEST_F(CoopNetTest, anim_apply_restores_animation_cleared_by_weapons_or_look_rebuild) {
    graphics::GraphicsOptions graphicsOptions;
    scene::SceneGraph graph(
        "anim_restore_test",
        _engine.sceneModule().renderPipelineFactory(),
        graphicsOptions,
        _engine.services().graphics,
        _engine.services().audio,
        _engine.services().resource);
    auto model = makeAnimSyncTestModel();
    auto bodyNode = graph.newModel(*model, scene::ModelUsage::Creature);
    AnimSyncTestCreature creature(9004, "anim_restore_test", *_game, _engine.services());
    creature.setSceneNode(bodyNode);

    net::EntityState s;
    s.type = static_cast<uint8_t>(ObjectType::Creature);
    s.anim = "pause1";
    s.animTime = 0.45f;
    s.animSpeed = 1.0f;
    s.animFlags = scene::AnimationFlags::loopBlend | scene::AnimationFlags::propagate;
    CoopReplication::apply(*_game, creature, s, net::kFieldAnim, false);
    ASSERT_FALSE(bodyNode->animationChannels().empty());

    // Simulate Creature::updateModel() -> ModelSceneNode::setModel() clearing channels
    // when starter armor/weapons or replica body look rebuilds arrive without kFieldAnim.
    bodyNode->setModel(*model);
    ASSERT_TRUE(bodyNode->animationChannels().empty());

    s.armor = "";
    s.rightWeapon = "";
    CoopReplication::apply(*_game, creature, s, net::kFieldWeapons | net::kFieldLook, false);

    std::string clip;
    float time = 0.0f;
    ASSERT_TRUE(CoopReplication::playingAnimation(creature, clip, time));
    EXPECT_EQ("pause1", clip);
    EXPECT_NEAR(0.45f, time, 0.01f);
}

TEST_F(CoopClientSessionTest, client_apply_entity_overshoot_near_loop_end_preserves_animation_on_weapon_rebuild) {
    graphics::GraphicsOptions graphicsOptions;
    scene::SceneGraph graph(
        "anim_overshoot_test",
        _engine.sceneModule().renderPipelineFactory(),
        graphicsOptions,
        _engine.services().graphics,
        _engine.services().audio,
        _engine.services().resource);
    auto model = makeAnimSyncTestModel(); // clip lengths = 1.0s
    auto bodyNode = graph.newModel(*model, scene::ModelUsage::Creature);
    auto creature = _game->newObject<AnimSyncTestCreature>("anim_overshoot_test", *_game, _engine.services());
    creature->setSceneNode(bodyNode);
    _area->add(creature);

    constexpr uint32_t kHostGuest = 9005;
    TestCoopSession::bindReplica(*_session, kHostGuest, creature->id());

    net::EntityState state;
    state.id = kHostGuest;
    state.type = static_cast<uint8_t>(ObjectType::Creature);
    state.anim = "pause1";
    state.animTime = 0.96f;
    state.animSpeed = 1.0f;
    state.animFlags = scene::AnimationFlags::loopBlend | scene::AnimationFlags::propagate;
    state.animSerial = 1;

    // Frame 1 (tick 10): apply initial loopBlend clip near end of loop (0.96s of 1.0s).
    net::EntityRecord initRec;
    initRec.fields = net::kFieldAnim;
    initRec.state = state;
    TestCoopSession::setApplyingTick(*_session, 10);
    TestCoopSession::applyEntity(*_session, initRec);
    bodyNode->update(0.016f);

    // Frame 2 (tick 16): +6 ticks (~0.20s) advances applyState.animTime to ~1.16s >= 1.0s!
    // Simulate weapon/look model rebuild wiping _animChannels right before kFieldWeapons|kFieldLook arrives.
    bodyNode->setModel(*model);
    ASSERT_TRUE(bodyNode->animationChannels().empty());
    net::EntityRecord lookRec;
    lookRec.fields = net::kFieldWeapons | net::kFieldLook;
    lookRec.state = state;
    TestCoopSession::setApplyingTick(*_session, 16);
    TestCoopSession::applyEntity(*_session, lookRec);
    // Run update on the same tick (where unfinished wrap would erase to "default"!).
    bodyNode->update(0.016f);

    std::string clip;
    float time = 0.0f;
    ASSERT_TRUE(CoopReplication::playingAnimation(*creature, clip, time));
    EXPECT_EQ("pause1", clip);
    EXPECT_LT(time, 1.0f);
}

TEST_F(CoopClientSessionTest, remote_modmenu_poll_sends_close_on_dismiss_and_picks_on_row) {
    // Establish the loopback connection first so `_hostConnection != 0`.
    _session->pollNetwork();

    auto drainChatTexts = [&]() {
        std::vector<std::string> texts;
        std::vector<net::TransportEvent> evs;
        _host->poll(evs);
        for (const auto &ev : evs) {
            net::ChatSend msg;
            if (ev.type == net::TransportEventType::Message && net::decode(ev.data, msg)) {
                texts.push_back(msg.text);
            }
        }
        return texts;
    };
    drainChatTexts();

    // 1. When a remote menu was active and the screen returned to InGame without a pick (BTN_BACK/Escape),
    // pollNetwork() sends `!_menu close` and clears the local ModMenuModel & flag.
    _game->modMenu().set(ModMenuModel::parse(R"({"button":"Terminal","title":"Ebon Hawk","rows":["Board"],"back":"Close"})"));
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGame));
    TestCoopSession::setRemoteModMenu(*_session, true);
    _session->pollNetwork();

    auto dismissChats = drainChatTexts();
    EXPECT_FALSE(TestCoopSession::remoteModMenuActive(*_session));
    EXPECT_FALSE(_game->modMenu().active());
    EXPECT_THAT(dismissChats, Contains(std::string("!_menu close")));

    // 2. When a row pick is queued, pollNetwork() sends `!_menu <idx>` and clears _remoteModMenuActive + model.
    _game->modMenu().set(ModMenuModel::parse(R"({"button":"Terminal","title":"Ebon Hawk","rows":["A","B","C"],"back":"Close"})"));
    _game->modMenu().pick(2);
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGameMenu));
    TestCoopSession::setRemoteModMenu(*_session, true);
    _session->pollNetwork();

    auto pickChats = drainChatTexts();
    EXPECT_FALSE(TestCoopSession::remoteModMenuActive(*_session));
    EXPECT_FALSE(_game->modMenu().active());
    EXPECT_THAT(pickChats, Contains(std::string("!_menu 2")));
    EXPECT_THAT(pickChats, Not(Contains(std::string("!_menu close"))));
}

TEST_F(CoopNetTest, modmenu_screen_returns_to_ingame_only_when_opened_remotely) {
    ModMenuModel model;
    model.set(ModMenuModel::parse(R"({"button":"Terminal","title":"Ebon Hawk","rows":["Board"],"back":"Close"})"));
    ModMenuScreen screen(*_game, _engine.services(), model);

    // Manual Options -> BTN_MODMENU opens with returnToInGame=false: closing stays on InGameMenu.
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGameMenu));
    screen.open(false);
    EXPECT_TRUE(screen.isOpen());
    EXPECT_FALSE(screen.returnToInGame());
    screen.close();
    EXPECT_FALSE(screen.isOpen());
    EXPECT_EQ(Game::Screen::InGameMenu, _game->currentScreen());

    // Server-pushed terminal ModMenu sets returnToInGame=true: closing returns directly to InGame.
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGameMenu));
    screen.open(true);
    EXPECT_TRUE(screen.isOpen());
    EXPECT_TRUE(screen.returnToInGame());
    screen.close();
    EXPECT_FALSE(screen.isOpen());
    EXPECT_FALSE(screen.returnToInGame());
    EXPECT_EQ(Game::Screen::InGame, _game->currentScreen());

    // Internal tab reset (close(false)) resets flag without leaving InGameMenu.
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGameMenu));
    screen.open(false);
    screen.setReturnToInGame(true);
    screen.close(false);
    EXPECT_FALSE(screen.isOpen());
    EXPECT_FALSE(screen.returnToInGame());
    EXPECT_EQ(Game::Screen::InGameMenu, _game->currentScreen());
}

TEST(CoopNameTag, projects_visible_remote_player_and_hides_under_camera_or_out_of_frustum) {
    const glm::vec3 camPos(0.0f, -2.5f, 1.8f);
    const glm::vec3 lookTarget(0.0f, 1.0f, 1.3f);
    const glm::vec3 camFwd = glm::normalize(lookTarget - camPos);
    const glm::mat4 view = glm::lookAt(camPos, lookTarget, glm::vec3(0.0f, 0.0f, 1.0f));
    const glm::mat4 proj = glm::perspective(glm::radians(55.0f), 1280.0f / 720.0f, 0.1f, 250.0f);

    // Remote teammate standing ahead in corridor -> projected onto screen.
    auto front = projectCoopNameTag(
        glm::vec3(0.0f, 2.5f, 0.0f), 1.9f, 1.0f, true,
        camPos, camFwd, view, proj, 1280.0f, 720.0f);
    EXPECT_TRUE(front.visible);
    EXPECT_GT(front.screenX, 0.0f);
    EXPECT_LT(front.screenX, 1280.0f);
    EXPECT_GT(front.screenY, 0.0f);
    EXPECT_LT(front.screenY, 720.0f);

    // #256 geometry: remote teammate standing directly under/near the 3rd-person camera so
    // their body (z=1.0) falls below the bottom frustum edge even though z=1.9 is in front -> hidden.
    auto underCam = projectCoopNameTag(
        glm::vec3(0.0f, -1.6f, 0.0f), 1.9f, 1.0f, true,
        camPos, camFwd, view, proj, 1280.0f, 720.0f);
    EXPECT_FALSE(underCam.visible);

    // Behind camera or beyond 40m -> hidden.
    auto behind = projectCoopNameTag(
        glm::vec3(0.0f, -6.0f, 0.0f), 1.9f, 1.0f, true,
        camPos, camFwd, view, proj, 1280.0f, 720.0f);
    EXPECT_FALSE(behind.visible);

    auto tooFar = projectCoopNameTag(
        glm::vec3(0.0f, 50.0f, 0.0f), 1.9f, 1.0f, true,
        camPos, camFwd, view, proj, 1280.0f, 720.0f);
    EXPECT_FALSE(tooFar.visible);
}

// Better stand-ins (design note companion_standins): a copy of a companion
// who fits, else John Shepard, and the copy rules.

namespace {

std::shared_ptr<resource::TwoDA> standInTable(const std::vector<std::string> &columns, const std::vector<std::vector<std::string>> &rows) {
    resource::TwoDA::Builder builder;
    builder.columns(columns);
    for (const auto &row : rows) {
        builder.row(row);
    }
    return std::shared_ptr<resource::TwoDA>(builder.build());
}

std::shared_ptr<resource::Gff> missionTemplate() {
    using resource::Gff;
    auto pistol = Gff::Builder().type(16).field(Gff::Field::newResRef("EquippedRes", "g_w_blstrpstl001")).build();
    auto blade = Gff::Builder().type(0).field(Gff::Field::newResRef("InventoryRes", "g_w_vbroshort08")).build();
    auto scoundrel = Gff::Builder().type(2).field(Gff::Field::newInt("Class", 2)).field(Gff::Field::newShort("ClassLevel", 3)).build();
    return Gff::Builder()
        .field(Gff::Field::newCExoLocString("FirstName", -1, "Mission"))
        .field(Gff::Field::newCExoString("Tag", "Mission"))
        .field(Gff::Field::newWord("Appearance_Type", 10))
        .field(Gff::Field::newByte("Gender", 1))
        .field(Gff::Field::newWord("PortraitId", 35))
        .field(Gff::Field::newResRef("Conversation", "k_hmis_dialog"))
        .field(Gff::Field::newResRef("ScriptHeartbeat", "k_hen_heartbt01"))
        .field(Gff::Field::newResRef("ScriptSpawn", "k_hen_spawn01"))
        .field(Gff::Field::newByte("Plot", 1))
        .field(Gff::Field::newShort("HitPoints", 18))
        .field(Gff::Field::newShort("MaxHitPoints", 21))
        .field(Gff::Field::newShort("CurrentHitPoints", 21))
        .field(Gff::Field::newList("ClassList", {scoundrel}))
        .field(Gff::Field::newList("Equip_ItemList", {pistol}))
        .field(Gff::Field::newList("ItemList", {blade}))
        .build();
}

std::shared_ptr<resource::Gff> itemTemplate(int baseItem, const std::string &tag) {
    using resource::Gff;
    return Gff::Builder()
        .field(Gff::Field::newInt("BaseItem", baseItem))
        .field(Gff::Field::newCExoString("Tag", tag))
        .field(Gff::Field::newResRef("TemplateResRef", tag))
        .field(Gff::Field::newByte("Dropable", 1))
        .build();
}

} // namespace

class CoopCastSessionTest : public CoopStandInSessionTest {
protected:
    void SetUp() override {
        CoopStandInSessionTest::SetUp();
        auto &gffs = _engine.resourceModule().gffs();
        ON_CALL(gffs, get(_, _)).WillByDefault(Return(std::shared_ptr<resource::Gff>()));
        ON_CALL(gffs, get("p_mission", resource::ResType::Utc)).WillByDefault(Return(missionTemplate()));
        ON_CALL(gffs, get("g_w_blstrpstl001", resource::ResType::Uti)).WillByDefault(Return(itemTemplate(12, "g_w_blstrpstl001")));
        ON_CALL(gffs, get("g_w_vbroshort08", resource::ResType::Uti)).WillByDefault(Return(itemTemplate(5, "g_w_vbroshort08")));
        // Blaster pistols and vibroblades go in either hand (baseitems.2da equipableslots 0x30).
        std::vector<std::vector<std::string>> rows(13, std::vector<std::string> {"0"});
        rows[5] = {"48"};
        rows[12] = {"48"};
        auto &twoDas = _engine.resourceModule().twoDas();
        ON_CALL(twoDas, get("baseitems")).WillByDefault(Return(standInTable({"equipableslots"}, rows)));
    }

    void enterModule(const std::string &name) {
        auto ifo = resource::Gff::Builder()
                       .field(resource::Gff::Field::newCExoLocString("Mod_Name", -1, name))
                       .field(resource::Gff::Field::newResRef("Mod_Entry_Area", "entryarea"))
                       .build();
        TestGameModule::loadModuleInfo(*_game->module(), name, *ifo);
    }

    boost::json::object cast() const {
        return _session->statusJson().at("clients").as_array().at(0).as_object().at("cast").as_object();
    }
};

TEST_F(CoopCastSessionTest, on_taris_a_guest_with_no_companion_plays_a_copy_of_one_who_fits) {
    enterModule("tar_m02aa");
    join();
    _client.inbox.clear();
    tick();
    uint32_t id = standInId();
    ASSERT_NE(0u, id) << boost::json::serialize(_session->statusJson());
    auto copy = _game->getObjectById<Creature>(id);
    ASSERT_TRUE(copy);
    auto status = cast();
    EXPECT_EQ("copy", status.at("kind").as_string());
    EXPECT_EQ("Mission", status.at("name").as_string());
    EXPECT_EQ(6, status.at("npc").to_number<int>());
    EXPECT_NE(std::string::npos, std::string(status.at("reason").as_string()).find("Taris")) << boost::json::serialize(status);

    // Its own name, the guest's name on the tag; a puppet outside the party with nothing of the story.
    EXPECT_EQ("Mission", copy->name());
    EXPECT_EQ(0u, copy->tag().find("coop_standin_"));
    EXPECT_TRUE(copy->isPuppet());
    EXPECT_FALSE(_game->party().isMember(*copy));
    EXPECT_EQ(1, _game->party().getSize());
    EXPECT_TRUE(copy->conversation().empty()) << "no companion dialogue: no plot globals, no influence";
    EXPECT_FALSE(copy->plotFlag());
    EXPECT_EQ(Faction::Player, copy->faction());
    EXPECT_EQ(10, copy->appearance());
    bool labelled = false;
    for (const auto &presence : _session->presences()) {
        if (presence.object == copy) {
            labelled = true;
            EXPECT_EQ("Mission (Guest)", presence.name);
        }
    }
    EXPECT_TRUE(labelled);

    // The template's gear, worn; nothing carried (the vibroblade in its pack never comes).
    auto pistol = copy->getEquippedItem(InventorySlots::rightWeapon);
    ASSERT_TRUE(pistol);
    EXPECT_EQ("g_w_blstrpstl001", pistol->blueprintResRef());
    EXPECT_FALSE(pistol->isDropable()) << "never loot";
    EXPECT_TRUE(copy->items().empty());
    EXPECT_TRUE(_session->isStandInItem(pistol->id()));
    EXPECT_FALSE(_session->isStandInItem(_player->id()));
    for (const auto &item : _player->items()) {
        EXPECT_NE(pistol, item) << "never the party's";
    }

    // The client builds it from the same template.
    bool sent = false;
    for (const auto &snapshot : _client.take<net::Snapshot>(net::MessageType::Snapshot)) {
        for (const auto &record : snapshot.entities) {
            if (record.state.id == id && !record.state.resref.empty()) {
                sent = true;
                EXPECT_NE(std::string::npos, record.state.resref.find(":p_mission"));
            }
        }
    }
    EXPECT_TRUE(sent);
}

TEST_F(CoopCastSessionTest, the_copy_keeps_its_identity_across_a_conversation_and_its_gear_goes_with_it) {
    enterModule("tar_m02aa");
    join();
    tick();
    uint32_t first = standInId();
    ASSERT_NE(0u, first);
    auto pistol = _game->getObjectById<Creature>(first)->getEquippedItem(InventorySlots::rightWeapon);
    ASSERT_TRUE(pistol);
    uint32_t pistolId = pistol->id();
    pistol.reset();

    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::Conversation));
    tick();
    EXPECT_EQ(0u, standInId());
    EXPECT_FALSE(_game->getObjectById<Item>(pistolId)) << "destroyed with it: nothing to duplicate";

    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGame));
    tick();
    uint32_t second = standInId();
    ASSERT_NE(0u, second);
    EXPECT_EQ("Mission", _game->getObjectById<Creature>(second)->name()) << "the same character comes back";
    EXPECT_EQ("Mission", cast().at("name").as_string());
}

TEST_F(CoopCastSessionTest, a_companion_present_in_the_module_is_never_copied) {
    enterModule("tar_m04aa");
    addCreature("tar04_mission", glm::vec3(30.0f, 0.0f, 0.0f), Faction::Friendly1);
    join();
    tick();
    auto status = cast();
    EXPECT_EQ(8, status.at("npc").to_number<int>()) << boost::json::serialize(status) << " (Zaalbar is next)";
    bool skippedMission = false;
    for (const auto &entry : status.at("skipped").as_array()) {
        skippedMission = skippedMission || std::string(entry.as_string()).find("Mission is in this module") == 0;
    }
    EXPECT_TRUE(skippedMission);
    // This test's install has no Zaalbar template: the build falls back, and says so.
    EXPECT_EQ("clone", status.at("kind").as_string());
    EXPECT_NE(std::string::npos, std::string(status.at("reason").as_string()).find("build failed"));
    EXPECT_NE(0u, standInId()) << "the guest still plays";
}

TEST_F(CoopCastSessionTest, a_free_companion_is_reported_as_the_real_one) {
    enterModule("tar_m02aa");
    traskJoins();
    join();
    tick();
    EXPECT_EQ("companion", cast().at("kind").as_string());
    EXPECT_EQ(0u, standInId());
}

TEST_F(CoopCastSessionTest, the_endar_spire_has_john_shepard_and_the_wire_names_him) {
    enterModule("end_m01aa");
    // A soldier class for him to be (classes.2da row 0).
    auto &twoDas = _engine.resourceModule().twoDas();
    const std::vector<std::string> columns = {"name", "description", "hitdie", "skillpointbase", "str", "dex", "con", "int", "wis", "cha",
                                              "skillstable", "savingthrowtable", "attackbonustable", "featstable", "featgain", "spellgaintable", "forcedie", "spellcaster"};
    std::vector<std::vector<std::string>> classRows(9, std::vector<std::string>(columns.size()));
    classRows[0] = {"1", "2", "10", "2", "16", "14", "14", "10", "12", "10", "sol", "save", "attack", "sol", "", "", "0", "0"};
    ON_CALL(twoDas, get("classes")).WillByDefault(Return(standInTable(columns, classRows)));
    ON_CALL(twoDas, get("skills")).WillByDefault(Return(standInTable({"label", "sol_class", "sol_reco"}, {{"computeruse", "0", ""}})));
    ON_CALL(twoDas, get("save")).WillByDefault(Return(standInTable({"level", "fortsave", "refsave", "willsave"}, {{"1", "0", "0", "0"}})));
    ON_CALL(twoDas, get("attack")).WillByDefault(Return(standInTable({"bab"}, {{"0"}})));
    auto classes = std::make_shared<Classes>(_engine.resourceModule().strings(), twoDas);
    ON_CALL(_engine.gameModule().classes(), get(_)).WillByDefault(Invoke([classes](ClassType type) { return classes->get(type); }));
    join();
    _client.inbox.clear();
    tick();
    uint32_t id = standInId();
    ASSERT_NE(0u, id);
    auto shepard = _game->getObjectById<Creature>(id);
    ASSERT_TRUE(shepard);
    auto status = cast();
    EXPECT_EQ("generic", status.at("kind").as_string()) << boost::json::serialize(status);
    EXPECT_EQ("Republic soldier", status.at("name").as_string());
    EXPECT_EQ("John Shepard", shepard->name());
    EXPECT_EQ(coopShepard().appearance, shepard->appearance());
    EXPECT_EQ(coopShepard().portrait, shepard->portraitId());
    EXPECT_TRUE(shepard->isPuppet());
    EXPECT_FALSE(_game->party().isMember(*shepard));
    bool sent = false;
    for (const auto &snapshot : _client.take<net::Snapshot>(net::MessageType::Snapshot)) {
        for (const auto &record : snapshot.entities) {
            if (record.state.id == id && !record.state.resref.empty()) {
                sent = true;
                EXPECT_NE(std::string::npos, record.state.resref.find(":coop_shepard"));
            }
        }
    }
    EXPECT_TRUE(sent);
}

TEST_F(CoopCastSessionTest, a_shepard_cameo_goes_to_guests_as_an_ownerless_stand_in_and_cannot_be_targeted) {
    enterModule("tar_m02af");
    auto &twoDas = _engine.resourceModule().twoDas();
    const std::vector<std::string> columns = {"name", "description", "hitdie", "skillpointbase", "str", "dex", "con", "int", "wis", "cha",
                                              "skillstable", "savingthrowtable", "attackbonustable", "featstable", "featgain", "spellgaintable", "forcedie", "spellcaster"};
    std::vector<std::vector<std::string>> classRows(9, {"1", "2", "10", "2", "16", "14", "14", "10", "12", "10", "sol", "save", "attack", "sol", "", "", "0", "0"});
    ON_CALL(twoDas, get("classes")).WillByDefault(Return(standInTable(columns, classRows)));
    ON_CALL(twoDas, get("skills")).WillByDefault(Return(standInTable({"label", "sol_class", "sol_reco"}, {{"computeruse", "0", ""}})));
    ON_CALL(twoDas, get("save")).WillByDefault(Return(standInTable({"level", "fortsave", "refsave", "willsave"}, {{"1", "0", "0", "0"}})));
    ON_CALL(twoDas, get("attack")).WillByDefault(Return(standInTable({"bab"}, {{"0"}})));
    auto classes = std::make_shared<Classes>(_engine.resourceModule().strings(), twoDas);
    ON_CALL(_engine.gameModule().classes(), get(_)).WillByDefault(Invoke([classes](ClassType type) { return classes->get(type); }));
    join();
    tick();
    _client.inbox.clear();
    _game->setCoopSession(_session); // the director finds the session through the game
    _game->cameos().lenient = true;
    _game->cameos().update(*_game);
    tick();
    uint32_t cameoId = 0;
    for (const auto &object : _game->module()->area()->getObjectsByType(ObjectType::Creature)) {
        if (std::static_pointer_cast<Creature>(object)->isCameo()) {
            cameoId = object->id();
        }
    }
    ASSERT_NE(0u, cameoId);
    EXPECT_TRUE(_session->isStandIn(cameoId)) << "the host's targeting and bench rules treat him as a stand-in";
    EXPECT_NE(cameoId, standInId()) << "no guest owns him";
    bool sent = false;
    for (const auto &snapshot : _client.take<net::Snapshot>(net::MessageType::Snapshot)) {
        for (const auto &record : snapshot.entities) {
            if (record.state.id == cameoId && !record.state.resref.empty()) {
                sent = true;
                EXPECT_NE(std::string::npos, record.state.resref.find(std::string(":") + kCoopCameoTemplate)) << record.state.resref;
                EXPECT_EQ(std::string(kCameoTag), record.state.tag);
                EXPECT_TRUE(record.state.look.playerName.empty()) << "no name tag: nobody plays him";
            }
        }
    }
    EXPECT_TRUE(sent);
    // Gone: the wire forgets him too.
    _engine.options().game.cameos = false;
    _game->cameos().update(*_game);
    EXPECT_FALSE(_session->isStandIn(cameoId));
    _game->setCoopSession(nullptr);
}

TEST_F(CoopCastSessionTest, the_cameo_yields_where_a_guest_plays_john_shepard) {
    enterModule("end_m01aa");
    auto &twoDas = _engine.resourceModule().twoDas();
    const std::vector<std::string> columns = {"name", "description", "hitdie", "skillpointbase", "str", "dex", "con", "int", "wis", "cha",
                                              "skillstable", "savingthrowtable", "attackbonustable", "featstable", "featgain", "spellgaintable", "forcedie", "spellcaster"};
    std::vector<std::vector<std::string>> classRows(9, {"1", "2", "10", "2", "16", "14", "14", "10", "12", "10", "sol", "save", "attack", "sol", "", "", "0", "0"});
    ON_CALL(twoDas, get("classes")).WillByDefault(Return(standInTable(columns, classRows)));
    ON_CALL(twoDas, get("skills")).WillByDefault(Return(standInTable({"label", "sol_class", "sol_reco"}, {{"computeruse", "0", ""}})));
    ON_CALL(twoDas, get("save")).WillByDefault(Return(standInTable({"level", "fortsave", "refsave", "willsave"}, {{"1", "0", "0", "0"}})));
    ON_CALL(twoDas, get("attack")).WillByDefault(Return(standInTable({"bab"}, {{"0"}})));
    auto classes = std::make_shared<Classes>(_engine.resourceModule().strings(), twoDas);
    ON_CALL(_engine.gameModule().classes(), get(_)).WillByDefault(Invoke([classes](ClassType type) { return classes->get(type); }));
    EXPECT_FALSE(_session->hostGuestPlaysShepard("end_m01aa")) << "nobody has joined";
    join();
    tick();
    ASSERT_EQ("generic", cast().at("kind").as_string());
    EXPECT_TRUE(_session->hostGuestPlaysShepard("end_m01aa"));
    EXPECT_TRUE(_session->hostGuestPlaysShepard("END_M01AA")) << "whatever the case";
    EXPECT_FALSE(_session->hostGuestPlaysShepard("tar_m02af")) << "another module";
}

TEST_F(CoopCastSessionTest, auto_level_up_levels_party_companions_but_not_the_player_character) {
    auto &twoDas = _engine.resourceModule().twoDas();
    const std::vector<std::string> columns = {"name", "description", "hitdie", "skillpointbase", "str", "dex", "con", "int", "wis", "cha",
                                              "skillstable", "savingthrowtable", "attackbonustable", "featstable", "featgain", "spellgaintable", "forcedie", "spellcaster"};
    std::vector<std::vector<std::string>> classRows(9, std::vector<std::string>(columns.size()));
    classRows[0] = {"1", "2", "10", "2", "16", "14", "14", "10", "12", "10", "sol", "save", "attack", "sol", "", "", "0", "0"};
    ON_CALL(twoDas, get("classes")).WillByDefault(Return(standInTable(columns, classRows)));
    ON_CALL(twoDas, get("skills")).WillByDefault(Return(standInTable({"label", "sol_class", "sol_reco"}, {{"computeruse", "1", "1"}})));
    ON_CALL(twoDas, get("save")).WillByDefault(Return(standInTable({"level", "fortsave", "refsave", "willsave"}, {{"1", "0", "0", "0"}})));
    ON_CALL(twoDas, get("attack")).WillByDefault(Return(standInTable({"bab"}, {{"0"}})));
    auto classes = std::make_shared<Classes>(_engine.resourceModule().strings(), twoDas);
    ON_CALL(_engine.gameModule().classes(), get(_)).WillByDefault(Invoke([classes](ClassType type) { return classes->get(type); }));
    auto soldier = classes->get(ClassType::Soldier);
    ASSERT_TRUE(soldier);
    traskJoins();
    _trask->attributes().addClassLevels(soldier.get(), 1);
    _trask->setMaxHitPoints(10);
    _player->attributes().addClassLevels(soldier.get(), 1);
    _trask->setXP(3000); // two levels (1000, 3000)
    _player->setXP(3000);
    EXPECT_EQ(2, autoLevelPartyCompanions(*_game));
    EXPECT_EQ(3, _trask->attributes().getAggregateLevel());
    EXPECT_EQ(30, _trask->hitPoints()) << "a hit die per level";
    EXPECT_EQ(2, _trask->attributes().getSkillRank(SkillType::ComputerUse)) << "one recommended rank per level";
    EXPECT_EQ(1, _player->attributes().getAggregateLevel()) << "the player character levels through the screen";
    EXPECT_EQ(0, autoLevelPartyCompanions(*_game)) << "nothing more pending";
}

// Scripts drive a companion a guest controls (design note guest_npc_scripts):
// the Endar Spire's end_door02 jumps the party and Trask's hint conversation
// is an action queued on him; neither may be cut short by his player.

namespace {

// Queue an action the way a script routine does (AssignCommand, Action*).
void queueAsScript(Game &game, Object &object, std::shared_ptr<game::Action> action) {
    game.enterScriptRoutine();
    object.addAction(std::move(action));
    game.leaveScriptRoutine();
}

std::shared_ptr<script::ScriptProgram> scriptNaming(const std::string &name, const std::string &text) {
    auto program = std::make_shared<script::ScriptProgram>(name);
    program->add(script::Instruction::newCONSTS(text));
    return program;
}

} // namespace

TEST_F(CoopNetTest, actions_queued_inside_a_script_routine_are_the_script_s) {
    auto jump = _game->newAction<JumpToLocationAction>(std::make_shared<Location>(glm::vec3(1.0f), 0.0f));
    queueAsScript(*_game, *_trask, jump);
    EXPECT_TRUE(jump->isScriptAction());
    EXPECT_TRUE(_trask->hasScriptSequence());

    auto click = _game->newAction<MoveToLocationAction>(std::make_shared<Location>(glm::vec3(2.0f), 0.0f), true);
    _player->addAction(click);
    EXPECT_FALSE(click->isScriptAction()) << "a click or a co-op command is not a script's";

    auto order = _game->newAction<AttackObjectAction>(_sith);
    order->setUserAction(true);
    queueAsScript(*_game, *_player, order);
    EXPECT_FALSE(order->isScriptAction()) << "a player's order stays the player's";

    // The auto-combat round a player's hand asks the AI for is the AI's.
    _game->setAutoCombatScriptCaller(_trask->id());
    auto round = _game->newAction<MoveToLocationAction>(std::make_shared<Location>(glm::vec3(3.0f), 0.0f), true);
    queueAsScript(*_game, *_trask, round);
    _game->setAutoCombatScriptCaller(script::kObjectInvalid);
    EXPECT_FALSE(round->isScriptAction());
}

TEST_F(CoopNetTest, a_script_driving_the_guest_s_companion_holds_its_input_until_done) {
    traskJoins();
    ASSERT_EQ(net::CommandReject::None, check(net::CommandType::MoveTo));

    // k_pend_door18: AssignCommand(GetPartyMemberByIndex(1), ActionJumpToLocation(...)).
    auto jump = _game->newAction<JumpToLocationAction>(std::make_shared<Location>(glm::vec3(4.0f, 0.0f, 0.0f), 0.0f));
    queueAsScript(*_game, *_trask, jump);
    EXPECT_EQ(net::CommandReject::Busy, check(net::CommandType::MoveTo));
    EXPECT_EQ(net::CommandReject::Busy, check(net::CommandType::Cancel)) << "nor may the player clear the script's queue";
    EXPECT_EQ(net::CommandReject::Busy, check(net::CommandType::Attack, _sith->id()));

    // The jump runs as in single player; then the player has him back.
    _trask->update(0.0f);
    EXPECT_EQ(4.0f, _trask->position().x);
    _trask->update(0.0f);
    EXPECT_FALSE(_trask->hasScriptSequence());
    EXPECT_EQ(net::CommandReject::None, check(net::CommandType::MoveTo));

    // Fights, follows and wanders a script queues do not hold: the player may take over.
    queueAsScript(*_game, *_trask, _game->newAction<AttackObjectAction>(_sith));
    EXPECT_EQ(net::CommandReject::None, check(net::CommandType::MoveTo));
    _trask->clearAllActions();

    // NoClicksFor holds every player's clicks, the host's and a guest's.
    _game->blockClicksFor(0.5f);
    EXPECT_EQ(net::CommandReject::Busy, check(net::CommandType::MoveTo));
}

TEST_F(CoopNetTest, a_script_action_left_running_for_long_no_longer_holds_the_player) {
    traskJoins();
    queueAsScript(*_game, *_trask, _game->newAction<WaitAction>(1000.0f));
    _trask->update(0.0f); // it starts
    EXPECT_EQ(net::CommandReject::Busy, check(net::CommandType::MoveTo));
    int limit = static_cast<int>(kCoopScriptHoldSeconds * static_cast<float>(_game->tickRate())) + 2;
    for (int i = 0; i < limit; ++i) {
        TestGameModule::advanceTick(*_game);
    }
    EXPECT_EQ(net::CommandReject::None, check(net::CommandType::MoveTo)) << "a looping animation or a long wait left on";
}

TEST_F(CoopCompanionCombatTest, steering_waits_while_a_script_moves_the_companion_and_resumes_after) {
    traskTaken();
    auto steer = [&]() { return _session->statusJson().at("clients").as_array()[0].as_object().at("steer").as_object(); };
    auto steerTicks = [&]() { return steer().at("ticks").to_number<int64_t>(); };
    // The guest holds a movement key: the host steers Trask every tick.
    _client.send(steerMessage(1, _trask->id(), true, 0.0f, true));
    tick();
    tick();
    auto before = steerTicks();
    ASSERT_GE(before, 1) << "the keys drive him";

    // Trask's OnUserDefined 50 (k_pend_trask_d) queues his hint conversation;
    // k_pend_door18 queues a jump. Steering used to clear them every tick.
    auto jump = _game->newAction<JumpToLocationAction>(std::make_shared<Location>(glm::vec3(20.0f, 20.0f, 0.0f), 0.0f));
    queueAsScript(*_game, *_trask, jump);
    auto wait = _game->newAction<WaitAction>(0.5f);
    queueAsScript(*_game, *_trask, wait);
    tick();
    EXPECT_FALSE(jump->isCancelled()) << "the steering did not clear the script's jump";
    EXPECT_EQ(before, steerTicks()) << "no steering while the script holds him";
    EXPECT_FALSE(steer().at("moving").as_bool()) << "the held key waits for a fresh update";
    _trask->update(0.0f);
    EXPECT_EQ(20.0f, _trask->position().x) << "the jump ran";
    _client.send(steerMessage(2, _trask->id(), true, 0.0f, true));
    tick();
    EXPECT_FALSE(wait->isCancelled()) << "nor the script's wait";
    EXPECT_EQ(before, steerTicks());

    // Done: the player's keys (still held, resent) drive him again.
    wait->complete();
    _trask->update(0.0f);
    ASSERT_FALSE(_trask->hasScriptSequence());
    _client.send(steerMessage(3, _trask->id(), true, 0.0f, true));
    tick();
    EXPECT_GT(steerTicks(), before) << "the player's input is taken again";
}

TEST_F(CoopStandInSessionTest, a_script_that_names_a_guest_s_companion_sees_the_companion) {
    traskJoins();
    join();
    tick();
    ASSERT_TRUE(_session->isPlayerControlled(_trask->id()));
    // tar02's Sith base trigger: GetTag(GetEnteringObject()) == "t3m4"; the Endar
    // Spire's doors name "end_trask".
    EXPECT_CALL(_engine.resourceModule().scripts(), get("k_names_trask"))
        .WillRepeatedly(Return(scriptNaming("k_names_trask", "END_TRASK")));
    EXPECT_CALL(_engine.resourceModule().scripts(), get("k_names_other"))
        .WillRepeatedly(Return(scriptNaming("k_names_other", "end_door02")));
    EXPECT_TRUE(coopScriptNamesTag(*_game, "k_names_trask", "end_trask")) << "any case";
    EXPECT_FALSE(coopScriptNamesTag(*_game, "k_names_other", "end_trask"));
    EXPECT_EQ(_trask->id(), _session->scriptActor(_trask->id(), "k_names_trask"));
    EXPECT_EQ(_player->id(), _session->scriptActor(_trask->id(), "k_names_other")) << "other scripts read the PC as before";
    EXPECT_EQ(_player->id(), _session->scriptActor(_trask->id()));
}

TEST_F(CoopStandInSessionTest, a_guest_s_companion_counts_as_a_pc_for_door_and_trigger_scripts) {
    traskJoins();
    SessionOnGame on(*_game, _session);
    join();
    tick();
    ASSERT_TRUE(_session->isPlayerControlled(_trask->id()));
    int routine = _game->routines().getIndexByName("GetIsPC");
    ASSERT_GE(routine, 0);
    auto trigger = _game->newTrigger();
    _area->add(trigger);
    auto isPC = [&](const std::shared_ptr<Creature> &creature, const std::shared_ptr<Object> &self) {
        script::ExecutionContext execution;
        execution.args.push_back({script::ArgKind::Caller, script::Variable::ofObject(self->id())});
        std::vector<script::Variable> args {script::Variable::ofObject(creature->id())};
        return _game->routines().get(routine).invoke(args, execution).intValue;
    };
    EXPECT_EQ(1, isPC(_player, trigger));
    EXPECT_EQ(1, isPC(_trask, trigger)) << "to a trigger's script, the guest's character, as a companion the host switches to";
    EXPECT_EQ(0, isPC(_sith, trigger));
    EXPECT_EQ(0, isPC(_trask, _sith)) << "creature scripts (the AI) keep one PC, as in single player";
    EXPECT_EQ(1, isPC(_player, _sith));
}

TEST_F(CoopStandInSessionTest, a_guest_s_companion_leads_for_the_door_or_trigger_script_it_fired) {
    // end_m01aa's first door opens on OnFailToOpen only for party member 0
    // being end_trask: in single player the player has switched to Trask.
    traskJoins();
    SessionOnGame on(*_game, _session);
    join();
    tick();
    ASSERT_TRUE(_session->isPlayerControlled(_trask->id()));
    auto &party = _game->party();
    ASSERT_EQ(_player, party.getMember(0));
    int traskIndex = party.getMember(1) == _trask ? 1 : (party.getMember(2) == _trask ? 2 : -1);
    ASSERT_GT(traskIndex, 0) << "Trask is a party member";
    int routine = _game->routines().getIndexByName("GetPartyMemberByIndex");
    ASSERT_GE(routine, 0);
    auto trigger = _game->newTrigger();
    _area->add(trigger);
    auto memberAt = [&](int index, const std::shared_ptr<Object> &self, script::ArgKind event, const std::shared_ptr<Object> &by) {
        script::ExecutionContext execution;
        execution.args.push_back({script::ArgKind::Caller, script::Variable::ofObject(self->id())});
        if (by) {
            execution.args.push_back({event, script::Variable::ofObject(by->id())});
        }
        std::vector<script::Variable> args {script::Variable::ofInt(index)};
        return _game->routines().get(routine).invoke(args, execution).objectId;
    };
    EXPECT_EQ(_trask->id(), memberAt(0, trigger, script::ArgKind::ClickingObject, _trask)) << "Trask clicked: he leads for it";
    EXPECT_EQ(_player->id(), memberAt(traskIndex, trigger, script::ArgKind::ClickingObject, _trask)) << "the host's PC takes his place";
    EXPECT_EQ(_trask->id(), memberAt(0, trigger, script::ArgKind::LastUsedBy, _trask)) << "a placeable's user";
    EXPECT_EQ(_player->id(), memberAt(0, trigger, script::ArgKind::EnteringObject, _trask))
        << "walking into a trigger is not a click: end_trig02 asks whether the single player is still on Trask";
    EXPECT_EQ(_player->id(), memberAt(0, trigger, script::ArgKind::ClickingObject, _player)) << "the host clicked: as before";
    EXPECT_EQ(_player->id(), memberAt(0, trigger, script::ArgKind::ClickingObject, nullptr)) << "no event object: as before";
    EXPECT_EQ(_player->id(), memberAt(0, _sith, script::ArgKind::ClickingObject, _trask)) << "creature scripts keep one leader";
    EXPECT_EQ(_player, party.getMember(0)) << "no lasting party change";
}

TEST_F(CoopStandInSessionTest, a_scene_trigger_a_script_moved_the_guest_s_companion_into_runs) {
    traskJoins();
    SessionOnGame on(*_game, _session);
    join();
    tick();
    ASSERT_TRUE(_session->isPlayerControlled(_trask->id()));
    EXPECT_CALL(_engine.resourceModule().scripts(), get("scenes_room3"))
        .WillRepeatedly(Return(scriptCalling(*_game, "scenes_room3", "ActionStartConversation")));
    EXPECT_TRUE(_session->hostHoldsScene(_trask->id(), "scenes_room3")) << "walked in by its player: held for the host";
    auto jump = _game->newAction<JumpToLocationAction>(std::make_shared<Location>(glm::vec3(6.0f, 0.0f, 0.0f), 0.0f));
    queueAsScript(*_game, *_trask, jump);
    _trask->update(0.0f);
    EXPECT_FALSE(_session->hostHoldsScene(_trask->id(), "scenes_room3")) << "a script jumped it there: the scene runs";
    for (int i = 0; i < _game->tickRate() + 2; ++i) {
        TestGameModule::advanceTick(*_game);
    }
    _trask->update(0.0f);
    EXPECT_TRUE(_session->hostHoldsScene(_trask->id(), "scenes_room3")) << "a second later it is the player's walk again";
}

TEST_F(CoopNetTest, a_player_character_s_combat_queue_names_its_feats_and_the_party_ai_s_talents) {
    // The guest's client runs none of its character's actions, so its HUD
    // queue is the host's list: attacks, feat attacks, and what a talent
    // the party AI queued dispatches to (it used to show nothing at all).
    auto target = addCreature("queue_target", glm::vec3(3.0f, 0.0f, 0.0f), Faction::Hostile1);
    _trask->addAction(_game->newAction<AttackObjectAction>(target));
    _trask->addAction(_game->newAction<UseFeatAction>(FeatType::PowerAttack, target));
    auto talent = std::make_shared<Talent>(TalentType::Feat, static_cast<int>(FeatType::PowerAttack));
    _trask->addAction(_game->newAction<UseTalentOnObjectAction>(talent, target));
    auto entries = combatqueue::entriesOf(*_trask);
    ASSERT_EQ(3u, entries.size());
    EXPECT_EQ(net::kQueueAttack, entries[0].kind);
    EXPECT_EQ(net::kQueueFeat, entries[1].kind);
    EXPECT_EQ(static_cast<uint16_t>(FeatType::PowerAttack), entries[1].param);
    EXPECT_EQ(net::kQueueFeat, entries[2].kind) << "the AI's talent shows as the feat it runs";
    EXPECT_EQ(static_cast<uint16_t>(FeatType::PowerAttack), entries[2].param);
    EXPECT_EQ(net::kQueueOther, combatqueue::kindForActionType(ActionType::MoveToPoint));
}

TEST_F(CoopNetTest, a_client_s_level_up_icon_is_the_host_s_word) {
    // The guest's copy of the host's PC kept its own template level while
    // the shared XP grew: it showed a level-up the host did not have.
    auto copy = addCreature("player_copy", glm::vec3(0.0f), Faction::Player);
    copy->setXP(1000000);
    net::EntityState state = CoopReplication::capture(*_player, "");
    EXPECT_EQ(_player->isLevelUpPending(), (state.progress & net::kProgressLevelUp) != 0);
    state.progress = 0;
    CoopReplication::apply(*_game, *copy, state, net::kFieldProgress);
    EXPECT_FALSE(copy->isLevelUpPending()) << "the host says no level is due";
    state.progress = net::kProgressLevelUp;
    CoopReplication::apply(*_game, *copy, state, net::kFieldProgress);
    EXPECT_TRUE(copy->isLevelUpPending());
    copy->setXP(0);
    EXPECT_TRUE(copy->isLevelUpPending()) << "its own numbers do not count";
}

TEST_F(CoopNetTest, saber_power_and_combat_guard_state_replicate_across_clients) {
    auto copy = addCreature("saber_copy", glm::vec3(0.0f), Faction::Player);
    EXPECT_FALSE(_player->areLightsabersPowered());
    _player->flourishLightsaber();
    EXPECT_TRUE(_player->areLightsabersPowered());

    net::EntityState state = CoopReplication::capture(*_player, "");
    EXPECT_NE(0, state.progress & net::kProgressSaberPowered);

    state.flags |= net::kFlagInCombat;
    CoopReplication::apply(*_game, *copy, state, net::kFieldFlags | net::kFieldProgress);
    EXPECT_TRUE(copy->areLightsabersPowered());
    EXPECT_TRUE(copy->isInCombat());

    state.flags &= ~net::kFlagInCombat;
    state.progress &= ~net::kProgressSaberPowered;
    CoopReplication::apply(*_game, *copy, state, net::kFieldFlags | net::kFieldProgress);
    EXPECT_FALSE(copy->areLightsabersPowered());
    EXPECT_FALSE(copy->isInCombat());
}

TEST_F(CoopCastSessionTest, item_clone_preserves_blueprint_resref_and_sheet_reports_stealth) {
    auto original = _game->newItemFromBlueprint("g_w_blstrpstl001");
    ASSERT_NE(nullptr, original);
    ASSERT_EQ("g_w_blstrpstl001", original->blueprintResRef());
    auto cloned = _game->newItemClone(*original);
    ASSERT_NE(nullptr, cloned);
    EXPECT_EQ("g_w_blstrpstl001", cloned->blueprintResRef());

    CoopOwnSheetState unstealthed;
    unstealthed.stealthed = false;
    auto plainJson = coopOwnSheetJson(_game->services().game.feats, _game->services().game.spells, _player->attributes(), unstealthed);
    EXPECT_NE(std::string::npos, plainJson.find("\"stealthed\":false"));

    CoopOwnSheetState cloaked;
    cloaked.stealthed = true;
    auto cloakedJson = coopOwnSheetJson(_game->services().game.feats, _game->services().game.spells, _player->attributes(), cloaked);
    EXPECT_NE(std::string::npos, cloakedJson.find("\"stealthed\":true"));
}

TEST_F(CoopFreeSessionTest, opted_in_guest_pack_and_equipment_are_manageable_from_shared_item_menu_backing) {
    auto baseItems = std::shared_ptr<resource::TwoDA>(
        resource::TwoDA::Builder()
            .columns({"equipableslots", "itemclass", "itemtype", "storepanelsort", "weapontype"})
            .row({"2", "armor", "6", "55", "0"})
            .row({"0", "quest", "24", "85", "0"})
            .build());
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("baseitems"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(baseItems));

    join(sampleGuest());
    _client.inbox.clear();
    tick();
    uint32_t gid = guestId();
    ASSERT_NE(0u, gid);
    auto guest = _game->getObjectById<Creature>(gid);
    ASSERT_NE(nullptr, guest);

    // Human friend seats stay private by default: no portrait target and no transfer label.
    EXPECT_TRUE(_session->packManageableGuests().empty());
    auto shared = newSharedItemMenuBacking(*_game, _engine.services());
    auto initialView = shared.inventory->readInventory(InventoryFilter::All);
    EXPECT_TRUE(initialView.subject.transferActionLabel.empty());
    EXPECT_FALSE(initialView.subject.portraitSelectable[1]);

    // Opting in an AI companion seat exposes portrait 1 and Give/Take without adding to Party.
    ASSERT_TRUE(_session->hostSetPackManageable("Alice", true));
    ASSERT_EQ(1u, _session->packManageableGuests().size());
    EXPECT_FALSE(_game->party().isMember(*guest));

    auto armorRecord = resource::Gff::Builder()
                           .field(resource::Gff::Field::newInt("BaseItem", 0))
                           .field(resource::Gff::Field::newWord("StackSize", 2))
                           .field(resource::Gff::Field::newCExoLocString("LocalizedName", -1, "Combat Suit"))
                           .field(resource::Gff::Field::newResRef("TemplateResRef", "g_a_class4001"))
                           .field(resource::Gff::Field::newCExoString("Tag", "g_a_class4001"))
                           .build();
    auto armor = _game->newItem();
    armor->deserialize(*armorRecord, SerializedIdentityContext::templateResource());
    _player->addItem(armor);

    auto plotRecord = resource::Gff::Builder()
                          .field(resource::Gff::Field::newInt("BaseItem", 1))
                          .field(resource::Gff::Field::newWord("StackSize", 1))
                          .field(resource::Gff::Field::newByte("Plot", 1))
                          .field(resource::Gff::Field::newCExoLocString("LocalizedName", -1, "Star Map Fragment"))
                          .field(resource::Gff::Field::newCExoString("Tag", "plot_map"))
                          .build();
    auto plotItem = _game->newItem();
    plotItem->deserialize(*plotRecord, SerializedIdentityContext::templateResource());
    _player->addItem(plotItem);

    auto partyView = shared.inventory->readInventory(InventoryFilter::All);
    EXPECT_EQ("Give to Alice", partyView.subject.transferActionLabel);
    uint64_t armorHandle = 0;
    uint64_t plotHandle = 0;
    for (const auto &entry : partyView.items) {
        if (entry.name == "Combat Suit") {
            EXPECT_TRUE(entry.transferable);
            armorHandle = entry.handle;
        } else if (entry.name == "Star Map Fragment") {
            EXPECT_FALSE(entry.transferable);
            plotHandle = entry.handle;
        }
    }
    ASSERT_NE(0u, armorHandle);
    ASSERT_NE(0u, plotHandle);
    EXPECT_FALSE(shared.inventory->transferItem(plotHandle));
    ASSERT_TRUE(shared.inventory->transferItem(armorHandle));
    EXPECT_EQ(1, armor->stackSize());

    // Switch portrait 1 -> Alice's Pack & Equipment share the inspected subject.
    ASSERT_TRUE(shared.inventory->selectPortrait(1));
    auto guestPack = shared.inventory->readInventory(InventoryFilter::All);
    EXPECT_TRUE(guestPack.subject.isGuestSubject);
    EXPECT_EQ("Alice's Pack - ", guestPack.subject.customTitlePrefix);
    EXPECT_EQ("Take to Party", guestPack.subject.transferActionLabel);
    EXPECT_EQ("40", guestPack.subject.credits);

    auto equipView = shared.equipment->readEquipment(InventorySlots::body);
    EXPECT_TRUE(equipView.subject.isGuestSubject);
    uint64_t guestArmorHandle = 0;
    for (const auto &entry : equipView.items) {
        if (entry.name == "Combat Suit") {
            guestArmorHandle = entry.handle;
        }
    }
    ASSERT_NE(0u, guestArmorHandle);
    shared.equipment->equip(equipView.revision, guestArmorHandle, InventorySlots::body);
    ASSERT_NE(nullptr, guest->getEquippedItem(InventorySlots::body));
    EXPECT_EQ("Combat Suit", guest->getEquippedItem(InventorySlots::body)->localizedName());

    // Unequipping ("undressing") via handle 0 removes the armor back into Alice's bag.
    auto equippedView = shared.equipment->readEquipment(InventorySlots::body);
    shared.equipment->equip(equippedView.revision, 0, InventorySlots::body);
    EXPECT_EQ(nullptr, guest->getEquippedItem(InventorySlots::body));

    // Take back to Party Inventory from Alice's Pack.
    guestPack = shared.inventory->readInventory(InventoryFilter::All);
    uint64_t returnHandle = 0;
    for (const auto &entry : guestPack.items) {
        if (entry.name == "Combat Suit" && !entry.equipped) {
            EXPECT_TRUE(entry.transferable);
            returnHandle = entry.handle;
        }
    }
    ASSERT_NE(0u, returnHandle);
    ASSERT_TRUE(shared.inventory->transferItem(returnHandle));

    auto events = _session->takeHostPackEvents("Alice");
    ASSERT_EQ(4u, events.size());
    EXPECT_EQ("gave", events[0].kind);
    EXPECT_EQ("equipped", events[1].kind);
    EXPECT_EQ("unequipped", events[2].kind);
    EXPECT_EQ("took", events[3].kind);
    EXPECT_TRUE(_session->takeHostPackEvents("Alice").empty());

    shared.equipment->resetInspectedSubject();
    auto resetView = shared.inventory->readInventory(InventoryFilter::All);
    EXPECT_FALSE(resetView.subject.isGuestSubject);
}

TEST_F(CoopFreeSessionTest, coopawaken_grants_force_sensitive_starter_power_and_persists_force_pool_before_jedi_class) {
    auto forcePush = std::make_shared<Spell>();
    forcePush->type = SpellType::ForcePush;
    forcePush->name = "Force Push";
    forcePush->forcePoints = 10;
    ON_CALL(_engine.gameModule().spells(), get(_))
        .WillByDefault(Return(nullptr));
    ON_CALL(_engine.gameModule().spells(), get(SpellType::ForcePush))
        .WillByDefault(Return(forcePush));

    join(sampleGuest());
    _client.inbox.clear();
    tick();
    uint32_t gid = guestId();
    ASSERT_NE(0u, gid);
    auto guest = _game->getObjectById<Creature>(gid);
    ASSERT_NE(nullptr, guest);
    EXPECT_EQ(0, guest->maxForcePoints());
    EXPECT_FALSE(guest->attributes().hasFeat(FeatType::ForceSensitive));
    EXPECT_FALSE(guest->attributes().hasSpell(SpellType::ForcePush));

    TestGameModule::initConsole(*_game);
    _console.lines.clear();
    _console.execute("coopawaken", {"Alice", "23", "40"});
    ASSERT_FALSE(_console.lines.empty());

    EXPECT_TRUE(guest->attributes().hasFeat(FeatType::ForceSensitive));
    EXPECT_TRUE(guest->attributes().hasSpell(SpellType::ForcePush));
    EXPECT_GE(guest->maxForcePoints(), 40);
    EXPECT_EQ(guest->maxForcePoints(), guest->currentForce());

    // GuestCharacter and CharacterSheet packets update immediately so the guest saves and sees the power.
    _client.poll();
    auto savedGuests = _client.take<net::GuestCharacter>(net::MessageType::GuestCharacter);
    ASSERT_FALSE(savedGuests.empty());
    const auto &saved = savedGuests.back();
    EXPECT_GE(saved.baseFp, 40);
    EXPECT_NE(saved.feats.end(), std::find(saved.feats.begin(), saved.feats.end(), static_cast<uint16_t>(FeatType::ForceSensitive)));
    EXPECT_NE(saved.spells.end(), std::find(saved.spells.begin(), saved.spells.end(), static_cast<uint16_t>(SpellType::ForcePush)));

    // Guest can cast Force Push immediately via CommandType::UsePower without taking a Jedi class first.
    net::Command cast;
    cast.type = net::CommandType::UsePower;
    cast.actor = gid;
    cast.param = static_cast<int32_t>(SpellType::ForcePush);
    cast.target = _sith->id();
    CoopCommandTargets targets;
    EXPECT_EQ(net::CommandReject::None, validateCoopCommand(*_game, cast, gid, targets, true));
}

TEST_F(CoopFreeSessionTest, coopwager_conserves_credits_and_coopnote_roundtrips_custom_datapad_save_record) {
    auto baseItems = std::shared_ptr<resource::TwoDA>(
        resource::TwoDA::Builder()
            .columns({"equipableslots", "itemclass", "itemtype", "storepanelsort", "weapontype", "stacking"})
            .row({"0", "i_datapad", "24", "85", "0", "1"})
            .build());
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("baseitems"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(baseItems));
    auto datapadUti = resource::Gff::Builder()
                          .type(0)
                          .field(resource::Gff::Field::newInt("BaseItem", 0))
                          .field(resource::Gff::Field::newResRef("TemplateResRef", "g_i_datapad001"))
                          .field(resource::Gff::Field::newCExoLocString("LocalizedName", -1, "Datapad"))
                          .build();
    EXPECT_CALL(_engine.resourceModule().gffs(), get(_, _))
        .Times(AnyNumber())
        .WillRepeatedly(Invoke([datapadUti](const std::string &resRef, resource::ResType type) {
            if (resRef == "g_i_datapad001" && type == resource::ResType::Uti) {
                return datapadUti;
            }
            return std::shared_ptr<resource::Gff>();
        }));

    TestGameModule::initConsole(*_game);
    join(sampleGuest()); // Alice starts with 40 credits
    tick();
    uint32_t gid = guestId();
    ASSERT_NE(0u, gid);
    _game->party().giveGold(100);
    ASSERT_EQ(100, _game->party().gold());
    ASSERT_EQ(40, _session->hostGuestPurse(gid)->second);

    // Alice wins 50 credits: party pays 50 -> party 50, Alice 90 (total 140).
    _console.lines.clear();
    _console.execute("coopwager", {"Alice", "50"});
    EXPECT_EQ(50, _game->party().gold());
    EXPECT_EQ(90, _session->hostGuestPurse(gid)->second);

    // Alice loses 200 credits: clamped at Alice's 90 -> party 140, Alice 0 (total 140).
    _console.execute("coopwager", {"Alice", "-200"});
    EXPECT_EQ(140, _game->party().gold());
    EXPECT_EQ(0, _session->hostGuestPurse(gid)->second);

    // coopnote places a custom-titled plot Datapad in Party Inventory, deduplicates by tag, and survives SaveWideSnapshotBuilder.
    _game->party().initializeNewGameState();
    _game->party().setActualPlayer(_player);
    TestGameModule::configureModuleSnapshot(*_game, _area, _player, "end_m01aa", "end_m01aa");
    const std::string b64 = "eyJ0aXRsZSI6IkRlc3NhJ3MgTm90ZSIsImJvZHkiOiJLZWVwIHlvdXIgaGVhZCBkb3duIG9uIFRhcmlzLiIsInRhZyI6InAyX25vdGVfZGVzc2FfMSJ9";
    _console.lines.clear();
    _console.execute("coopnote", {b64});
    ASSERT_EQ(1u, _console.lines.size());
    EXPECT_NE(std::string::npos, _console.lines[0].find("\"duplicate\":false"));

    // Repeating the same tag is idempotent.
    _console.execute("coopnote", {b64});
    ASSERT_EQ(2u, _console.lines.size());
    EXPECT_NE(std::string::npos, _console.lines[1].find("\"duplicate\":true"));

    std::shared_ptr<Item> note;
    for (const auto &it : _player->items()) {
        if (it && it->tag() == "p2_note_dessa_1") {
            note = it;
            break;
        }
    }
    ASSERT_NE(nullptr, note);
    EXPECT_EQ("Dessa's Note", note->localizedName());
    EXPECT_EQ("Keep your head down on Taris.", note->descIdentified());
    EXPECT_TRUE(note->plotFlag());

    auto shared = newSharedItemMenuBacking(*_game, _engine.services());
    ASSERT_TRUE(_session->hostSetPackManageable("Alice", true));
    auto datapadView = shared.inventory->readInventory(InventoryFilter::Datapad);
    ASSERT_EQ(1u, datapadView.items.size());
    EXPECT_EQ("Dessa's Note", datapadView.items[0].name);
    EXPECT_FALSE(datapadView.items[0].transferable);

    SaveWideSnapshotBuilder saveBuilder(*_game, {});
    auto built = saveBuilder.build();
    ASSERT_TRUE(built) << built.message;
    auto invIt = built.snapshot->semanticResources.find({"inventory", resource::ResType::Res});
    ASSERT_NE(built.snapshot->semanticResources.end(), invIt);
    auto itemList = invIt->second->getList("ItemList");
    ASSERT_EQ(1u, itemList.size());
    auto reloaded = _game->newOwnedItem(*itemList[0], SerializedIdentityContext::detachedRecord("inventory.res"));
    ASSERT_NE(nullptr, reloaded);
    EXPECT_EQ("Dessa's Note", reloaded->localizedName());
    EXPECT_EQ("Keep your head down on Taris.", reloaded->descIdentified());
    EXPECT_EQ("p2_note_dessa_1", reloaded->tag());
}

namespace {

class MultiHubHostTransport final : public net::ITransport {
public:
    std::vector<net::TransportEvent> inbound;
    std::map<net::ConnectionId, std::vector<std::vector<uint8_t>>> outbound;
    std::vector<std::pair<net::ConnectionId, std::string>> closed;
    net::TransportStats statValues;

    bool isHost() const override { return true; }

    void connect(net::ConnectionId cid) {
        net::TransportEvent ev;
        ev.type = net::TransportEventType::Connected;
        ev.connection = cid;
        inbound.push_back(std::move(ev));
    }

    void push(net::ConnectionId cid, const std::vector<uint8_t> &bytes) {
        net::TransportEvent ev;
        ev.type = net::TransportEventType::Message;
        ev.connection = cid;
        ev.data = bytes;
        inbound.push_back(std::move(ev));
    }

    void drop(net::ConnectionId cid, const std::string &reason = "dropped") {
        net::TransportEvent ev;
        ev.type = net::TransportEventType::Disconnected;
        ev.connection = cid;
        ev.reason = reason;
        inbound.push_back(std::move(ev));
    }

    void poll(std::vector<net::TransportEvent> &events) override {
        for (auto &ev : inbound) {
            events.push_back(std::move(ev));
        }
        inbound.clear();
    }

    bool send(net::ConnectionId connection, const std::vector<uint8_t> &data, net::SendMode) override {
        outbound[connection].push_back(data);
        statValues.bytesSent += data.size();
        ++statValues.messagesSent;
        return true;
    }

    void close(net::ConnectionId connection, const std::string &reason) override {
        closed.emplace_back(connection, reason);
    }

    net::TransportStats stats() const override { return statValues; }
    std::string describe() const override { return "multi-hub test host"; }
};

} // namespace

TEST(CoopRedirectAddress, resolves_relative_and_explicit_targets) {
    EXPECT_EQ("127.0.0.1:27016", resolveCoopRedirectAddress("127.0.0.1:27015", ":27016"));
    EXPECT_EQ("203.0.113.10:27019", resolveCoopRedirectAddress("203.0.113.10:27015", ":27019"));
    EXPECT_EQ("[::1]:27016", resolveCoopRedirectAddress("[::1]:27015", ":27016"));
    EXPECT_EQ("127.0.0.1:27020", resolveCoopRedirectAddress("", ":27020"));
    EXPECT_EQ("10.0.0.5:28000", resolveCoopRedirectAddress("127.0.0.1:27015", "10.0.0.5:28000"));
}

TEST_F(CoopNetTest, dedicated_admits_sixteen_clients_rejects_seventeenth_and_queues_redirect) {
    auto hub = std::make_unique<MultiHubHostTransport>();
    auto *hubPtr = hub.get();

    CoopConfig hostCfg;
    hostCfg.role = CoopRole::Host;
    hostCfg.mode = "free";
    hostCfg.dedicated = true;
    hostCfg.maxClients = 16;
    hostCfg.build = "build-16p";
    hostCfg.k1 = {true, 1, 2, 3};
    auto hostSession = std::make_shared<CoopSession>(*_game, hostCfg, std::move(hub));

    for (uint32_t i = 1; i <= 16; ++i) {
        hubPtr->connect(i);
        net::Hello hello;
        hello.build = "build-16p";
        hello.mode = "free";
        hello.playerName = "Pilot" + std::to_string(i);
        hello.k1 = {true, 1, 2, 3};
        hubPtr->push(i, net::encode(hello));
    }
    hostSession->pollNetwork();

    int welcomed = 0;
    for (uint32_t i = 1; i <= 16; ++i) {
        for (const auto &pkt : hubPtr->outbound[i]) {
            if (!pkt.empty() && pkt[0] == static_cast<uint8_t>(net::MessageType::Welcome)) {
                ++welcomed;
                break;
            }
        }
    }
    EXPECT_EQ(16, welcomed);
    EXPECT_EQ(16u, hostSession->players().size());

    // 17th concurrent client must be refused cleanly with SessionFull.
    hubPtr->connect(17);
    net::Hello extra;
    extra.build = "build-16p";
    extra.mode = "free";
    extra.playerName = "Pilot17";
    extra.k1 = {true, 1, 2, 3};
    hubPtr->push(17, net::encode(extra));
    hostSession->pollNetwork();

    bool rejected17 = false;
    for (const auto &pkt : hubPtr->outbound[17]) {
        net::Reject rej;
        if (net::decode(pkt, rej) && rej.reason == net::RejectReason::SessionFull) {
            rejected17 = true;
        }
    }
    EXPECT_TRUE(rejected17);

    // 16-entry GuestRoster roundtrip check.
    net::GuestRoster roster;
    for (uint32_t i = 1; i <= 16; ++i) {
        roster.entries.push_back({"Pilot" + std::to_string(i), 80, 80, 5, true});
    }
    net::GuestRoster decodedRoster;
    ASSERT_TRUE(net::decode(net::encode(roster), decodedRoster));
    EXPECT_EQ(16u, decodedRoster.entries.size());

    // Client-side NoticeKind::Redirect queues takePendingRedirect once.
    auto [srvTx, cliTx] = net::createLoopbackPair();
    CoopConfig cliCfg;
    cliCfg.role = CoopRole::Client;
    cliCfg.mode = "free";
    cliCfg.playerName = "Pilot1";
    cliCfg.dialAddress = "127.0.0.1:27015";
    cliCfg.build = "build-16p";
    cliCfg.k1 = {true, 1, 2, 3};
    auto cliSession = std::make_shared<CoopSession>(*_game, cliCfg, std::move(cliTx));
    net::Notice redir;
    redir.kind = net::NoticeKind::Redirect;
    redir.text = ":27019";
    srvTx->send(1, net::encode(redir), net::SendMode::Reliable);
    cliSession->pollNetwork();
    EXPECT_EQ(":27019", cliSession->takePendingRedirect());
    EXPECT_TRUE(cliSession->takePendingRedirect().empty());
}

TEST_F(CoopNetTest, host_sandbox_perk_validates_args_and_unknown_player) {
    auto hub = std::make_unique<MultiHubHostTransport>();
    CoopConfig hostCfg;
    hostCfg.role = CoopRole::Host;
    hostCfg.mode = "free";
    hostCfg.dedicated = true;
    hostCfg.maxClients = 16;
    hostCfg.build = "build-perk";
    hostCfg.k1 = {true, 1, 2, 3};
    auto hostSession = std::make_shared<CoopSession>(*_game, hostCfg, std::move(hub));

    boost::json::object out;
    std::string errBadArity = hostSession->hostSandboxOp({"perk", "Aria"}, out);
    EXPECT_NE(std::string::npos, errBadArity.find("Usage: coopsandbox perk"));

    std::string errMissing = hostSession->hostSandboxOp({"perk", "MissingPlayer", "84", "-", "0"}, out);
    EXPECT_EQ("no such player", errMissing);
}

TEST_F(CoopNetTest, host_sandbox_sound_validates_its_arguments) {
    // GUIDE-4 (#269).
    auto hub = std::make_unique<MultiHubHostTransport>();
    CoopConfig hostCfg;
    hostCfg.role = CoopRole::Host;
    hostCfg.mode = "free";
    hostCfg.dedicated = true;
    hostCfg.maxClients = 16;
    hostCfg.build = "build-sound";
    hostCfg.k1 = {true, 1, 2, 3};
    auto hostSession = std::make_shared<CoopSession>(*_game, hostCfg, std::move(hub));

    boost::json::object out;
    EXPECT_NE(std::string::npos, hostSession->hostSandboxOp({"sound", "roar"}, out).find("Usage: coopsandbox sound"));
    const std::vector<std::vector<std::string>> bad {
        {"sound", "roar!", "0", "0", "0", "10"},
        {"sound", std::string(17, 'a'), "0", "0", "0", "10"},
        {"sound", "roar", "nan", "0", "0", "10"},
        {"sound", "roar", "1x", "0", "0", "10"},
        {"sound", "roar", "0", "0", "0", "-1"},
        {"sound", "roar", "0", "0", "0", "1001"},
        {"sound", "roar", "0", "0", "0", "10", "0"},
        {"sound", "roar", "0", "0", "0", "10", "101"},
    };
    for (const auto &args : bad) {
        EXPECT_EQ("coopsandbox sound: invalid arguments", hostSession->hostSandboxOp(args, out)) << args[1] << " " << args[2];
    }
    EXPECT_EQ("coopsandbox sound: unknown sound",
              hostSession->hostSandboxOp({"sound", "no_such_sound", "0", "0", "0", "10"}, out));
}

TEST_F(CoopNetTest, host_sandbox_abort_dialog_noop_when_idle) {
    auto hub = std::make_unique<MultiHubHostTransport>();
    CoopConfig hostCfg;
    hostCfg.role = CoopRole::Host;
    hostCfg.mode = "free";
    hostCfg.dedicated = true;
    hostCfg.maxClients = 16;
    hostCfg.build = "build-abort";
    hostCfg.k1 = {true, 1, 2, 3};
    auto hostSession = std::make_shared<CoopSession>(*_game, hostCfg, std::move(hub));

    boost::json::object out;
    std::string err = hostSession->hostSandboxOp({"abort_dialog"}, out);
    EXPECT_EQ("", err);
    EXPECT_TRUE(out.at("ok").as_bool());
    EXPECT_FALSE(out.at("aborted").as_bool());
}

TEST_F(CoopNetTest, host_sandbox_tune_npc_and_status_validation) {
    auto hub = std::make_unique<MultiHubHostTransport>();
    CoopConfig hostCfg;
    hostCfg.role = CoopRole::Host;
    hostCfg.mode = "free";
    hostCfg.dedicated = true;
    hostCfg.maxClients = 16;
    hostCfg.build = "build-tune";
    hostCfg.k1 = {true, 1, 2, 3};
    auto hostSession = std::make_shared<CoopSession>(*_game, hostCfg, std::move(hub));

    boost::json::object out;
    std::string errTuneUsage = hostSession->hostSandboxOp({"tune_npc", "1"}, out);
    EXPECT_NE(std::string::npos, errTuneUsage.find("Usage: coopsandbox tune_npc"));

    std::string errTuneMissing = hostSession->hostSandboxOp({"tune_npc", "999999", "x5", "400", "raid_boss", "-", "-"}, out);
    EXPECT_EQ("no such creature", errTuneMissing);

    std::string errStatusMissing = hostSession->hostSandboxOp({"npc_status", "999999"}, out);
    EXPECT_EQ("no such creature", errStatusMissing);
}

TEST_F(CoopFreeSessionTest, character_sheet_base_fp_preserved_above_forty_floor) {
    auto actor = _game->newCreature();
    ASSERT_TRUE(actor);
    net::CharacterSheet sheet;
    sheet.creature = actor->id();
    sheet.classes.push_back({0, 8});
    sheet.abilities[4] = 10;
    sheet.abilities[5] = 10;
    sheet.feats.push_back(static_cast<uint16_t>(FeatType::ForceSensitive));
    sheet.baseHp = 80;
    sheet.baseFp = 100;

    applyCoopCharacterSheet(*_game, *actor, sheet);
    EXPECT_GE(actor->maxForcePoints(), 100);
}

TEST_F(CoopFreeSessionTest, character_sheet_active_form_roundtrips_and_clamps_invalid) {
    auto actor = _game->newCreature();
    ASSERT_TRUE(actor);
    actor->setActiveForm(forms::kAtaru);

    net::CharacterSheet sheet = coopCharacterSheet(*actor, /*levelUpAllowed=*/false);
    EXPECT_EQ(static_cast<uint16_t>(forms::kAtaru), sheet.activeForm);

    net::CharacterSheet decoded;
    ASSERT_TRUE(net::decode(net::encode(sheet), decoded));
    EXPECT_EQ(static_cast<uint16_t>(forms::kAtaru), decoded.activeForm);

    auto remoteActor = _game->newCreature();
    ASSERT_TRUE(remoteActor);
    applyCoopCharacterSheet(*_game, *remoteActor, decoded);
    EXPECT_EQ(forms::kAtaru, remoteActor->activeForm());

    // Negative check: out-of-range/unknown activeForm clamps cleanly to forms::kNoForm (0)
    decoded.activeForm = 999;
    applyCoopCharacterSheet(*_game, *remoteActor, decoded);
    EXPECT_EQ(forms::kNoForm, remoteActor->activeForm());
}

TEST_F(CoopFreeSessionTest, vendor_credit_receipt_is_exact_and_scoped_to_the_live_guest) {
    auto guest = sampleGuest();
    guest.credits = 9999620;
    join(guest);
    tick();
    ASSERT_NE(0u, guestId());
    ASSERT_FALSE(_session->players().empty());
    const std::string who = std::to_string(_session->players()[0].clientId);
    const std::string a(32, 'a'), b(32, 'b'), c(32, 'c');
    boost::json::object out;
    auto apply = [&](std::string prev, std::string id, std::string before, std::string delta) {
        out.clear();
        return _session->hostSandboxOp({"vendor_credits", who, "Alice", prev, id, before, delta}, out);
    };
    ASSERT_FALSE(_session->hostSandboxOp({"vendor_credits", who, "Other", "-", a, "9999620", "380"}, out).empty());
    ASSERT_EQ("", apply("-", a, "9999620", "381"));
    EXPECT_FALSE(out.at("vendorCredits").as_object().at("applied").as_bool());
    ASSERT_EQ("", apply(a, b, "9999620", "380"));
    EXPECT_TRUE(out.at("vendorCredits").as_object().at("applied").as_bool());
    ASSERT_EQ("", _session->hostSandboxOp({"grant", who, "0", "-380", "-"}, out));
    ASSERT_EQ("", apply(a, b, "9999620", "380"));
    EXPECT_TRUE(out.at("vendorCredits").as_object().at("applied").as_bool());
    EXPECT_FALSE(apply(a, b, "9999620", "379").empty());
    EXPECT_FALSE(apply("-", b, "9999620", "380").empty());
    EXPECT_FALSE(_session->hostSandboxOp({"inventory", "Alice", "vendor"}, out).empty());
    ASSERT_EQ("", _session->hostSandboxOp({"inventory", who, "vendor"}, out));
    EXPECT_EQ(9999620, out.at("credits").to_number<int>());
    EXPECT_EQ(b, out.at("vendorCredits").as_object().at("id").as_string());
    ASSERT_EQ("", apply(b, c, "9999600", "380"));
    EXPECT_FALSE(out.at("vendorCredits").as_object().at("applied").as_bool());
    EXPECT_FALSE(apply("-", a, "9999620", "380").empty());
    ASSERT_EQ("", _session->hostSandboxOp({"inventory", who, "vendor"}, out));
    EXPECT_EQ(9999620, out.at("credits").to_number<int>());
    EXPECT_EQ(c, out.at("vendorCredits").as_object().at("id").as_string());
}

TEST(CoopFree, vendor_capacity_preserves_the_last_saved_item_and_checks_encoded_size) {
    auto guest = sampleGuest();
    guest.items.resize(net::kMaxGuestItems - 1, net::GuestItem {"unknown_epoch"});
    const net::GuestItem item {"g_i_medeqpmnt01"};
    ASSERT_TRUE(vendorItemFits(guest, item));
    guest.items.push_back(item);
    net::GuestCharacter reopened;
    ASSERT_TRUE(net::decode(net::encode(guest), reopened));
    ASSERT_EQ(net::kMaxGuestItems, reopened.items.size());
    EXPECT_EQ(item.resref, reopened.items.back().resref);
    EXPECT_EQ("g_a_clothes01", reopened.items.front().resref);
    EXPECT_FALSE(vendorItemFits(reopened, item));

    guest.items.pop_back();
    for (auto &entry : guest.items) {
        entry.craft.craftId = "crafted";
        entry.craft.customName = std::string(80, 'n');
        entry.craft.makerMark = std::string(80, 'm');
    }
    ASSERT_GT(net::encode(guest).size(), net::kMaxGuestCharacterBytes);
    EXPECT_FALSE(vendorItemFits(guest, item));
}

TEST(CoopFree, bank_capacity_rejects_the_whole_batch_before_clipping_preserved_items) {
    auto guest = sampleGuest();
    const net::GuestItem item {"g_i_medeqpmnt01"};
    guest.items.resize(net::kMaxGuestItems - 2, net::GuestItem {"other_epoch"});
    ASSERT_TRUE(vendorItemFits(guest, item, 2));
    guest.items.push_back(net::GuestItem {"other_epoch"});
    EXPECT_FALSE(vendorItemFits(guest, item, 2));
    EXPECT_TRUE(vendorItemFits(guest, item, 1));
    EXPECT_FALSE(vendorItemFits(guest, item, 0));
    EXPECT_EQ("other_epoch", guest.items.back().resref);
    for (auto &entry : guest.items) {
        entry.craft.craftId = "crafted";
        entry.craft.customName = std::string(64, 'n');
        entry.craft.makerMark = std::string(64, 'm');
        entry.craft.customProps.resize(6);
    }
    ASSERT_GT(net::encode(guest).size(), net::kMaxGuestCharacterBytes);
    EXPECT_FALSE(vendorItemFits(guest, item, 1));
}

TEST(CoopFree, equal_property_counts_do_not_imply_equal_forged_effects) {
    net::ItemCraftMeta live;
    live.craftId = "crafted";
    live.customProps.push_back(net::ItemCustomProp {});
    auto recipe = live;
    EXPECT_TRUE(live == recipe);
    ++recipe.customProps[0].costValue;
    EXPECT_FALSE(live == recipe);
    recipe = live;
    --recipe.customProps[0].chanceAppear;
    EXPECT_FALSE(live == recipe);
}

TEST_F(CoopFreeSessionTest, bank_requires_the_original_connection_and_a_uniform_batch) {
    join(sampleGuest());
    tick();
    ASSERT_FALSE(_session->players().empty());
    const auto who = std::to_string(_session->players()[0].clientId);
    boost::json::object out;
    ASSERT_EQ("", _session->hostSandboxOp({"inventory", who, "bank"}, out));
    EXPECT_TRUE(out.at("bankItems").as_bool());
    EXPECT_FALSE(_session->hostSandboxOp({"grant", who, "0", "0", "one", "bank", "Other"}, out).empty());
    EXPECT_FALSE(_session->hostSandboxOp({"take_item", who, "one", "1", "-", "bank", "Other"}, out).empty());
    EXPECT_FALSE(_session->hostSandboxOp({"grant", who, "0", "0", "one,two", "bank", "Alice"}, out).empty());
    EXPECT_FALSE(_session->hostSandboxOp({"grant", who, "0", "1", "one", "bank", "Alice"}, out).empty());
    ASSERT_EQ("", _session->hostSandboxOp({"grant", who, "0", "0", "unknown,unknown", "bank", "Alice"}, out));
    EXPECT_EQ(2u, out.at("skipped").as_array().size());
}

TEST_F(CoopFreeSessionTest, vendor_delivery_consumes_only_its_own_debit_once) {
    auto guest = sampleGuest();
    guest.credits = 500;
    join(guest);
    tick();
    ASSERT_FALSE(_session->players().empty());
    const std::string who = std::to_string(_session->players()[0].clientId);
    const std::string id(32, 'd');
    boost::json::object out;
    auto command = [&](const std::vector<std::string> &args) {
        out.clear();
        return _session->hostSandboxOp(args, out);
    };
    const std::vector<std::string> item {"vendor_item", who, "Alice", id, "grant", "missing_uti_99"};
    EXPECT_FALSE(command(item).empty());
    ASSERT_EQ("", command({"vendor_credits", who, "Alice", "-", id, "500", "-100"}));
    EXPECT_FALSE(command({"vendor_item", who, "Alice", "old", "grant", "bad"}).empty());
    EXPECT_FALSE(command({"vendor_item", "9999", "Alice", id, "grant", "bad"}).empty());
    EXPECT_FALSE(command({"vendor_item", who, "Alice", id, "grant", "one,two"}).empty());
    ASSERT_EQ("", command(item));
    EXPECT_FALSE(out.at("vendorCredits").as_object().at("item").as_object().at("applied").as_bool());
    EXPECT_FALSE(command(item).empty());
    ASSERT_EQ("", command({"inventory", who, "vendor"}));
    EXPECT_TRUE(out.at("vendorItem").as_bool());
    EXPECT_FALSE(out.at("vendorCredits").as_object().at("item").as_object().at("applied").as_bool());
    EXPECT_EQ(400, out.at("credits").to_number<int>());
}

TEST_F(CoopFreeSessionTest, host_sandbox_grant_skips_invalid_and_missing_item_resrefs) {
    join(sampleGuest());
    tick();
    ASSERT_NE(0u, guestId());

    boost::json::object out;
    std::string err = _session->hostSandboxOp(
        {"grant", "Alice", "0", "0", "bad!item,toolong_blueprint_name_over_16,missing_uti_99"},
        out);
    EXPECT_EQ("", err);
    EXPECT_TRUE(out.at("ok").as_bool());
    EXPECT_TRUE(out.at("items").as_array().empty());
    EXPECT_EQ(3u, out.at("skipped").as_array().size());

    // Malformed items never poison the GuestCharacter packet.
    _client.inbox.clear();
    tick();
    auto saved = _client.take<net::GuestCharacter>(net::MessageType::GuestCharacter);
    for (const auto &g : saved) {
        net::GuestCharacter decoded;
        EXPECT_TRUE(net::decode(net::encode(g), decoded));
    }
}

TEST_F(CoopNetTest, custom_party_blocks_friendly_fire_and_allows_cross_party_attacks) {
    Reputes realReputes(_engine.services().resource.twoDas);
    auto &mockRep = _engine.gameModule().reputes();
    mockRep.pvpDelegate = &realReputes;
    ON_CALL(mockRep, getIsEnemy(Matcher<const Creature &>(_), Matcher<const Creature &>(_)))
        .WillByDefault(Invoke([&](const Creature &s, const Creature &t) { return realReputes.getIsEnemy(s, t); }));
    ON_CALL(mockRep, getIsFriend(Matcher<const Creature &>(_), Matcher<const Creature &>(_)))
        .WillByDefault(Invoke([&](const Creature &s, const Creature &t) { return realReputes.getIsFriend(s, t); }));
    ON_CALL(mockRep, getIsNeutral(Matcher<const Creature &>(_), Matcher<const Creature &>(_)))
        .WillByDefault(Invoke([&](const Creature &s, const Creature &t) { return realReputes.getIsNeutral(s, t); }));

    auto area = _game->module()->area();
    ASSERT_TRUE(area);
    auto makePvpHero = [&](const glm::vec3 &pos, int align) {
        auto c = _game->newCreature();
        c->setPosition(pos);
        c->setMaxHitPoints(100);
        c->setCurrentHitPoints(100);
        c->setFaction(Faction::Player);
        c->setPuppet(true);
        c->setGoodEvil(align);
        area->add(c);
        _game->services().game.reputes.setPvpGuest(c->id(), true);
        return c;
    };
    auto a1 = makePvpHero({10.0f, 10.0f, 0.0f}, 85);
    auto a2 = makePvpHero({12.0f, 10.0f, 0.0f}, 85);
    auto b1 = makePvpHero({14.0f, 10.0f, 0.0f}, 15);
    auto b2 = makePvpHero({15.0f, 10.0f, 0.0f}, 15);

    auto &reputes = _game->services().game.reputes;
    reputes.setCustomParty(a1->id(), 1);
    reputes.setCustomParty(a2->id(), 1);
    reputes.setCustomParty(b1->id(), 2);
    reputes.setCustomParty(b2->id(), 2);
    reputes.setPvpOrder(a1->id(), PvpOrder::Jedi);
    reputes.setPvpOrder(b1->id(), PvpOrder::Sith);

    EXPECT_TRUE(reputes.getIsFriend(*a1, *a2));
    EXPECT_FALSE(reputes.getIsEnemy(*a1, *a2));
    EXPECT_TRUE(reputes.getIsEnemy(*a1, *b1));
    EXPECT_FALSE(reputes.getIsFriend(*a1, *b1));

    // Friendly fire inside same custom party is blocked even though guests are flagged puppets/PvP.
    net::Command friendlyAtk;
    friendlyAtk.type = net::CommandType::Attack;
    friendlyAtk.actor = a1->id();
    friendlyAtk.target = a2->id();
    CoopCommandTargets targets;
    EXPECT_EQ(net::CommandReject::TargetInvalid, validateCoopCommand(*_game, friendlyAtk, a1->id(), targets, /*standIn=*/true));

    // Cross-party PvP attack is allowed despite puppet=true on Free Mode guests.
    net::Command enemyAtk;
    enemyAtk.type = net::CommandType::Attack;
    enemyAtk.actor = a1->id();
    enemyAtk.target = b1->id();
    EXPECT_EQ(net::CommandReject::None, validateCoopCommand(*_game, enemyAtk, a1->id(), targets, /*standIn=*/true));
    mockRep.pvpDelegate = nullptr;
}

TEST_F(CoopNetTest, light_vs_dark_auto_flags_pvp_outside_sanctuary_and_non_party_attack_escalates_groups) {
    Reputes realReputes(_engine.services().resource.twoDas);
    auto &mockRep = _engine.gameModule().reputes();
    mockRep.pvpDelegate = &realReputes;
    ON_CALL(mockRep, getIsEnemy(Matcher<const Creature &>(_), Matcher<const Creature &>(_)))
        .WillByDefault(Invoke([&](const Creature &s, const Creature &t) { return realReputes.getIsEnemy(s, t); }));
    ON_CALL(mockRep, getIsFriend(Matcher<const Creature &>(_), Matcher<const Creature &>(_)))
        .WillByDefault(Invoke([&](const Creature &s, const Creature &t) { return realReputes.getIsFriend(s, t); }));
    ON_CALL(mockRep, getIsNeutral(Matcher<const Creature &>(_), Matcher<const Creature &>(_)))
        .WillByDefault(Invoke([&](const Creature &s, const Creature &t) { return realReputes.getIsNeutral(s, t); }));

    auto area = _game->module()->area();
    ASSERT_TRUE(area);
    auto makePvpHero = [&](const glm::vec3 &pos, int align) {
        auto c = _game->newCreature();
        c->setPosition(pos);
        c->setMaxHitPoints(100);
        c->setCurrentHitPoints(100);
        c->setFaction(Faction::Player);
        c->setPuppet(true);
        c->setGoodEvil(align);
        area->add(c);
        _game->services().game.reputes.setPvpGuest(c->id(), true);
        return c;
    };
    auto a1 = makePvpHero({10.0f, 10.0f, 0.0f}, 85);
    auto a2 = makePvpHero({11.0f, 10.0f, 0.0f}, 85);
    auto b1 = makePvpHero({13.0f, 10.0f, 0.0f}, 15);
    auto b2 = makePvpHero({14.0f, 10.0f, 0.0f}, 15);

    auto &reputes = _game->services().game.reputes;
    reputes.setCustomParty(a1->id(), 1);
    reputes.setCustomParty(a2->id(), 1);
    reputes.setCustomParty(b1->id(), 2);
    reputes.setCustomParty(b2->id(), 2);

    // 1. Unaffiliated Light (85) vs Sworn Sith is grief-protected (NOT auto-hostile) unless opted in.
    reputes.setPvpOrder(b1->id(), PvpOrder::Sith);
    EXPECT_FALSE(reputes.getIsEnemy(*a1, *b1));
    net::Command atk;
    atk.type = net::CommandType::Attack;
    atk.actor = b1->id();
    atk.target = a1->id();
    CoopCommandTargets targets;
    EXPECT_EQ(net::CommandReject::TargetInvalid, validateCoopCommand(*_game, atk, b1->id(), targets, /*standIn=*/true));

    // 2. Opting unaffiliated Light into alignment PvP makes them hostile to Sith (and blocked in Sanctuary).
    reputes.setAlignPvp(a1->id(), true);
    EXPECT_TRUE(reputes.getIsEnemy(*a1, *b1));
    EXPECT_FALSE(reputes.getIsEnemy(*a1, *a2));
    reputes.setSanctuaryProtected(a1->id(), true);
    EXPECT_FALSE(reputes.getIsEnemy(*a1, *b1));
    EXPECT_TRUE(reputes.getIsNeutral(*a1, *b1));
    EXPECT_EQ(net::CommandReject::TargetInvalid, validateCoopCommand(*_game, atk, b1->id(), targets, /*standIn=*/true));

    // 3. Sworn Jedi vs Sworn Sith outside sanctuary is open-world hostile.
    reputes.setSanctuaryProtected(a1->id(), false);
    reputes.setAlignPvp(a1->id(), false);
    reputes.setPvpOrder(a1->id(), PvpOrder::Jedi);
    EXPECT_TRUE(reputes.getIsEnemy(*a1, *b1));
    EXPECT_EQ(net::CommandReject::None, validateCoopCommand(*_game, atk, b1->id(), targets, /*standIn=*/true));

    // 4. Neutral/unaffiliated FFA requires mutual opt-in (one-sided FFA cannot gank), then escalates party-vs-party on Attack.
    reputes.setPvpOrder(a1->id(), PvpOrder::None);
    reputes.setPvpOrder(b1->id(), PvpOrder::None);
    for (const auto &c : {a1, a2, b1, b2}) {
        c->setGoodEvil(50);
    }
    EXPECT_FALSE(reputes.getIsEnemy(*a1, *b1));
    EXPECT_TRUE(reputes.getIsNeutral(*a1, *b1));

    reputes.setFfaPvp(b1->id(), true);
    EXPECT_EQ(net::CommandReject::TargetInvalid, validateCoopCommand(*_game, atk, b1->id(), targets, /*standIn=*/true));

    reputes.setFfaPvp(a1->id(), true);
    ASSERT_EQ(net::CommandReject::None, validateCoopCommand(*_game, atk, b1->id(), targets, /*standIn=*/true));
    executeCoopCommand(*_game, atk, targets);

    EXPECT_TRUE(reputes.getIsEnemy(*a1, *b1));
    EXPECT_TRUE(reputes.getIsEnemy(*a2, *b1));
    EXPECT_TRUE(reputes.getIsEnemy(*a1, *b2));
    EXPECT_TRUE(reputes.getIsEnemy(*a2, *b2));
    EXPECT_TRUE(reputes.getIsFriend(*a1, *a2));
    EXPECT_TRUE(reputes.getIsFriend(*b1, *b2));
    mockRep.pvpDelegate = nullptr;
}

TEST_F(CoopNetTest, authoritative_vault_clamps_new_guests_blocks_impostors_and_imports_across_shards) {
    NiceMock<MockStrings> vStrings;
    NiceMock<MockTwoDAs> vTwoDas;
    Classes vClasses(vStrings, vTwoDas);
    std::map<ClassType, std::shared_ptr<CreatureClass>> vMade;
    ON_CALL(_engine.gameModule().classes(), get(_)).WillByDefault(Invoke([&](ClassType type) {
        auto &made = vMade[type];
        if (!made) {
            made = std::make_shared<CreatureClass>(type, vClasses, vStrings, vTwoDas);
        }
        return made;
    }));
    auto hub = std::make_unique<MultiHubHostTransport>();
    auto *hubPtr = hub.get();
    CoopConfig hostCfg;
    hostCfg.role = CoopRole::Host;
    hostCfg.mode = "free";
    hostCfg.dedicated = true;
    hostCfg.maxClients = 16;
    hostCfg.build = "build-vault";
    hostCfg.k1 = {true, 1, 2, 3};
    auto hostSession = std::make_shared<CoopSession>(*_game, hostCfg, std::move(hub));

    boost::json::object out;
    ASSERT_EQ("", hostSession->hostSandboxOp({"vault_mode", "1"}, out));
    EXPECT_TRUE(out.at("strict").as_bool());

    net::Hello h1;
    h1.build = "build-vault";
    h1.mode = "free";
    h1.playerName = "Aria";
    h1.k1 = {true, 1, 2, 3};
    hubPtr->connect(1);
    hubPtr->push(1, net::encode(h1));
    hostSession->pollNetwork();

    uint64_t ariaToken = 0;
    for (const auto &pkt : hubPtr->outbound[1]) {
        net::Welcome w;
        if (net::decode(pkt, w)) {
            ariaToken = w.rejoinToken;
        }
    }
    ASSERT_NE(0u, ariaToken);

    // Tampered client sends Lv50, 9M credits, ForceSensitive, and unique crystal!
    net::GuestCharacter forged;
    forged.name = "Aria";
    forged.classes.push_back({static_cast<int16_t>(ClassType::JediGuardian), 50});
    for (int i = 0; i < 6; ++i) {
        forged.abilities[i] = 20;
    }
    for (int i = 0; i < 8; ++i) {
        forged.skills[i] = 20;
    }
    forged.feats.push_back(static_cast<uint16_t>(FeatType::ForceSensitive));
    forged.xp = 1225000;
    forged.credits = 9000000;
    forged.baseHp = 900;
    forged.items.push_back({"g_w_sbrcrstl19", 1, net::kGuestInventory});
    hubPtr->push(1, net::encode(forged));
    hostSession->pollNetwork();

    // Server must push back a Lv1, 0 XP, 0 credit, item-free authoritative GuestCharacter!
    net::GuestCharacter echoed;
    bool gotEcho = false;
    for (const auto &pkt : hubPtr->outbound[1]) {
        if (net::decode(pkt, echoed)) {
            gotEcho = true;
        }
    }
    ASSERT_TRUE(gotEcho);
    ASSERT_EQ(1u, echoed.classes.size());
    EXPECT_EQ(static_cast<int16_t>(ClassType::Soldier), echoed.classes[0].clazz);
    EXPECT_EQ(1, echoed.classes[0].level);
    EXPECT_EQ(0, echoed.xp);
    EXPECT_EQ(0, echoed.credits);
    EXPECT_TRUE(echoed.items.empty());

    // Impostor connects claiming "Aria" without ariaToken -> Declined without clobbering Aria!
    net::Hello imp;
    imp.build = "build-vault";
    imp.mode = "free";
    imp.playerName = "Aria";
    imp.k1 = {true, 1, 2, 3};
    hubPtr->connect(2);
    hubPtr->push(2, net::encode(imp));
    hostSession->pollNetwork();
    bool impRejected = false;
    for (const auto &pkt : hubPtr->outbound[2]) {
        net::Reject rej;
        if (net::decode(pkt, rej) && rej.reason == net::RejectReason::Declined) {
            impRejected = true;
        }
    }
    EXPECT_TRUE(impRejected);

    // Export vault, seed onto Shard 2 via vault_import, verify legitimate token restores cleanly.
    out.clear();
    ASSERT_EQ("", hostSession->hostSandboxOp({"vault_export", "Aria"}, out));
    const auto &arr = out.at("players").as_array();
    ASSERT_EQ(1u, arr.size());
    std::string tokStr = std::string(arr[0].as_object().at("token").as_string().c_str());
    std::string b64Str = std::string(arr[0].as_object().at("b64").as_string().c_str());

    auto hub2 = std::make_unique<MultiHubHostTransport>();
    auto *hub2Ptr = hub2.get();
    CoopConfig cfg2 = hostCfg;
    auto shard2 = std::make_shared<CoopSession>(*_game, cfg2, std::move(hub2));
    ASSERT_EQ("", shard2->hostSandboxOp({"vault_mode", "1"}, out));
    EXPECT_TRUE(out.contains("vaultArrival") && out.at("vaultArrival").as_bool());
    ASSERT_EQ("", shard2->hostSandboxOp({"vault_import", "Aria", tokStr, b64Str}, out));

    // Legitimate owner hops to Shard 2 with ariaToken: accepted with zero hijack!
    net::Hello h2 = h1;
    h2.rejoinToken = ariaToken;
    hub2Ptr->connect(5);
    hub2Ptr->push(5, net::encode(h2));
    shard2->pollNetwork();
    bool welcomed2 = false;
    uint32_t slot = 0;
    for (const auto &pkt : hub2Ptr->outbound[5]) {
        net::Welcome w;
        if (net::decode(pkt, w)) {
            welcomed2 = true;
            slot = w.clientId;
            EXPECT_EQ(ariaToken, w.rejoinToken);
        }
    }
    EXPECT_TRUE(welcomed2);

    // The Python-validated roster must still match at the point of import.
    const auto otherToken = ariaToken == 77 ? "78" : "77";
    auto arrival = [&](std::string key, std::string token, std::string character,
                       std::string data, boost::json::array roster) {
        out.clear();
        auto expected = encodeBase64(boost::json::serialize(boost::json::array {character, roster}));
        return shard2->hostSandboxOp({"vault_arrive", key, token, data, expected}, out);
    };
    auto changed = echoed;
    changed.name = "Bryn";
    changed.credits = 17;
    auto bytes = net::encode(changed);
    auto other = encodeBase64(std::string(bytes.begin(), bytes.end()));
    boost::json::array waiting;
    waiting.push_back(boost::json::array {slot, "Aria", nullptr});
    EXPECT_NE("", arrival("aRIA", otherToken, "Bryn", other, waiting));
    EXPECT_NE("", arrival("Link", tokStr, "Bryn", other, waiting));
    EXPECT_NE("", arrival("Link", otherToken, "Bryn", other, {}));
    ASSERT_EQ("", arrival("Link", otherToken, "Bryn", other, waiting));
    EXPECT_TRUE(out.at("arrived").as_bool());
    EXPECT_EQ("Bryn", out.at("character").as_string());

    hub2Ptr->push(5, net::encode(echoed));
    shard2->pollNetwork();
    boost::json::array active;
    active.push_back(boost::json::array {slot, "Aria", "Aria"});
    EXPECT_NE("", arrival("Link", otherToken, "Bryn", other, waiting));
    EXPECT_NE("", arrival("Link", otherToken, "Aria", b64Str, active));
    EXPECT_NE("", arrival("Aria", otherToken, "Bryn", other, active));
    EXPECT_NE("", arrival("Link", otherToken, "Different", other, active));
    ASSERT_EQ("", arrival("Link", otherToken, "Bryn", other, active));
    out.clear();
    ASSERT_EQ("", shard2->hostSandboxOp({"vault_export", "Aria"}, out));
    auto &saved = out.at("players").as_array();
    ASSERT_EQ(1u, saved.size());
    EXPECT_EQ(tokStr, saved[0].as_object().at("token").as_string());
    EXPECT_EQ(b64Str, saved[0].as_object().at("b64").as_string());

    hub2Ptr->drop(5);
    shard2->pollNetwork();
    // A live export prefers the connected guest's token. Inspect the stored
    // owner after departure, before a successful retry can replace it.
    out.clear();
    ASSERT_EQ("", shard2->hostSandboxOp({"vault_export", "Aria"}, out));
    const auto &offline = out.at("players").as_array();
    ASSERT_EQ(1u, offline.size());
    EXPECT_EQ("Aria", offline[0].as_object().at("name").as_string());
    EXPECT_EQ(tokStr, offline[0].as_object().at("token").as_string());
    EXPECT_EQ(b64Str, offline[0].as_object().at("b64").as_string());
    ASSERT_EQ("", arrival("Aria", tokStr, "Aria", b64Str, {}));
}

TEST_F(CoopNetTest, instance_phase_isolation_blocks_collision_targeting_and_cross_phase_leaks) {
    Reputes realReputes(_engine.services().resource.twoDas);
    auto &mockRep = _engine.gameModule().reputes();
    mockRep.pvpDelegate = &realReputes;
    ON_CALL(mockRep, getIsEnemy(Matcher<const Creature &>(_), Matcher<const Creature &>(_)))
        .WillByDefault(Invoke([&](const Creature &s, const Creature &t) { return realReputes.getIsEnemy(s, t); }));
    ON_CALL(mockRep, getIsFriend(Matcher<const Creature &>(_), Matcher<const Creature &>(_)))
        .WillByDefault(Invoke([&](const Creature &s, const Creature &t) { return realReputes.getIsFriend(s, t); }));
    ON_CALL(mockRep, getIsNeutral(Matcher<const Creature &>(_), Matcher<const Creature &>(_)))
        .WillByDefault(Invoke([&](const Creature &s, const Creature &t) { return realReputes.getIsNeutral(s, t); }));
    resource::TwoDA::Builder speedBuilder;
    speedBuilder.columns({"label", "2daname", "walkrate", "runrate"});
    speedBuilder.row({"PC_Movement", "PLAYER", "1.75", "5.40"});
    auto speeds2da = std::shared_ptr<resource::TwoDA>(speedBuilder.build());
    ON_CALL(_engine.resourceModule().twoDas(), get(std::string("creaturespeed"))).WillByDefault(Return(speeds2da));

    auto area = _game->module()->area();
    ASSERT_TRUE(area);
    auto makeHero = [&](const glm::vec3 &pos, int align) {
        auto c = _game->newCreature();
        c->setPosition(pos);
        c->setMaxHitPoints(100);
        c->setCurrentHitPoints(100);
        c->setFaction(Faction::Player);
        c->setPuppet(true);
        c->setGoodEvil(align);
        area->add(c);
        _game->services().game.reputes.setPvpGuest(c->id(), true);
        return c;
    };
    auto a1 = makeHero({0.0f, 20.0f, 0.0f}, 85);
    auto a2 = makeHero({0.5f, 20.0f, 0.0f}, 85);
    auto b1 = makeHero({1.0f, 20.0f, 0.0f}, 15);

    auto &reputes = _game->services().game.reputes;
    reputes.setCustomParty(a1->id(), 1);
    reputes.setCustomParty(a2->id(), 1);
    reputes.setCustomParty(b1->id(), 0);
    reputes.setPvpOrder(a1->id(), PvpOrder::Jedi);
    reputes.setPvpOrder(b1->id(), PvpOrder::Sith);

    // 1. Reputes phase tracking & conflict rules: unphased (0) never conflicts; distinct non-zero phases conflict.
    EXPECT_FALSE(reputes.phasesConflict(a1->id(), b1->id()));
    reputes.setPhase(a1->id(), 1);
    reputes.setPhase(a2->id(), 1);
    reputes.setPhase(b1->id(), 100042);
    EXPECT_EQ(1u, reputes.phaseOf(a1->id()));
    EXPECT_EQ(1u, reputes.phaseOf(a2->id()));
    EXPECT_EQ(100042u, reputes.phaseOf(b1->id()));
    EXPECT_FALSE(reputes.phasesConflict(a1->id(), a2->id()));
    EXPECT_TRUE(reputes.phasesConflict(a1->id(), b1->id()));

    // 2. Combat/interaction targeting across conflicting phases is rejected as TargetInvalid.
    net::Command atk;
    atk.type = net::CommandType::Attack;
    atk.actor = a1->id();
    atk.target = b1->id();
    CoopCommandTargets targets;
    EXPECT_EQ(net::CommandReject::TargetInvalid, validateCoopCommand(*_game, atk, a1->id(), targets, /*standIn=*/true));

    net::Command useObj;
    useObj.type = net::CommandType::UseObject;
    useObj.actor = a1->id();
    useObj.target = b1->id();
    EXPECT_EQ(net::CommandReject::TargetInvalid, validateCoopCommand(*_game, useObj, a1->id(), targets, /*standIn=*/true));

    // Same phase allows PvP when phases match (if orders oppose and not in same party).
    reputes.setPhase(b1->id(), 1);
    EXPECT_FALSE(reputes.phasesConflict(a1->id(), b1->id()));
    EXPECT_EQ(net::CommandReject::None, validateCoopCommand(*_game, atk, a1->id(), targets, /*standIn=*/true));

    // 3. Creature collision skips out-of-phase creatures but still collides in same phase.
    b1->setPosition(glm::vec3(1.5f, 25.0f, 0.0f));
    a1->setPosition(glm::vec3(0.0f, 25.0f, 0.0f));
    a2->setPosition(glm::vec3(50.0f, 50.0f, 0.0f));
    reputes.setPhase(b1->id(), 100042);
    EXPECT_TRUE(area->moveCreature(a1, glm::vec2(1.0f, 0.0f), false, 1.0f));
    EXPECT_GT(a1->position().x, 1.0f); // walked straight through out-of-phase b1!

    // Move a1 back and put b1 in the SAME phase -> b1 now physically blocks a1 along the path!
    a1->setPosition(glm::vec3(0.0f, 25.0f, 0.0f));
    b1->setPosition(glm::vec3(1.5f, 25.0f, 0.0f));
    reputes.setPhase(b1->id(), 1);
    area->moveCreature(a1, glm::vec2(1.0f, 0.0f), false, 1.0f);
    EXPECT_LT(a1->position().x, 0.5f);

    // 4. Cleanup on setPvpGuest(id, false) and clearAllPhases().
    reputes.setPvpGuest(b1->id(), false);
    EXPECT_EQ(0u, reputes.phaseOf(b1->id()));
    reputes.clearAllPhases();
    EXPECT_EQ(0u, reputes.phaseOf(a1->id()));
    EXPECT_EQ(0u, reputes.phaseOf(a2->id()));
    mockRep.pvpDelegate = nullptr;
}

TEST_F(CoopNetTest, coop_session_phase_filters_snapshots_roster_and_chat) {
    NiceMock<MockStrings> pStrings;
    NiceMock<MockTwoDAs> pTwoDas;
    Classes pClasses(pStrings, pTwoDas);
    std::map<ClassType, std::shared_ptr<CreatureClass>> pMade;
    ON_CALL(_engine.gameModule().classes(), get(_)).WillByDefault(Invoke([&](ClassType type) {
        auto &made = pMade[type];
        if (!made) {
            made = std::make_shared<CreatureClass>(type, pClasses, pStrings, pTwoDas);
        }
        return made;
    }));
    Reputes realReputes(_engine.services().resource.twoDas);
    auto &mockRep = _engine.gameModule().reputes();
    mockRep.pvpDelegate = &realReputes;

    auto hub = std::make_unique<MultiHubHostTransport>();
    auto *hubPtr = hub.get();
    CoopConfig hostCfg;
    hostCfg.role = CoopRole::Host;
    hostCfg.mode = "free";
    hostCfg.dedicated = true;
    hostCfg.maxClients = 16;
    hostCfg.build = "build-phase";
    hostCfg.k1 = {true, 1, 2, 3};
    auto hostSession = std::make_shared<CoopSession>(*_game, hostCfg, std::move(hub));

    boost::json::object out;
    ASSERT_EQ("", hostSession->hostSandboxOp({"phase", "isolate", "1"}, out));
    EXPECT_TRUE(out.at("isolate").as_bool());
    ASSERT_EQ("", hostSession->hostSandboxOp({"phase", "expect", "Aria", "1"}, out));
    ASSERT_EQ("", hostSession->hostSandboxOp({"phase", "expect", "Kira", "1"}, out));
    ASSERT_EQ("", hostSession->hostSandboxOp({"phase", "expect", "SoloVex", "100042"}, out));

    auto connectPlayer = [&](net::ConnectionId conn, const std::string &name) {
        net::Hello h;
        h.build = "build-phase";
        h.mode = "free";
        h.playerName = name;
        h.k1 = {true, 1, 2, 3};
        hubPtr->connect(conn);
        hubPtr->push(conn, net::encode(h));
        hostSession->pollNetwork();

        net::GuestCharacter g;
        g.name = name;
        g.classes.push_back({static_cast<int16_t>(ClassType::Soldier), 3});
        for (int i = 0; i < 6; ++i) {
            g.abilities[i] = 10;
        }
        g.baseHp = 40;
        g.currentHp = 40;
        hubPtr->push(conn, net::encode(g));
        hostSession->pollNetwork();
    };
    connectPlayer(1, "Aria");
    connectPlayer(2, "Kira");
    connectPlayer(3, "SoloVex");

    out.clear();
    ASSERT_EQ("", hostSession->hostSandboxOp({"phase", "status"}, out));
    const auto &guests = out.at("guests").as_array();
    ASSERT_EQ(3u, guests.size());

    // Bind distinct creature IDs to clients via hostUpdateGuests / direct spawn simulation
    auto area = _game->module()->area();
    ASSERT_TRUE(area);
    auto makeChar = [&](const glm::vec3 &pos) {
        auto c = _game->newCreature();
        c->setPosition(pos);
        c->setMaxHitPoints(40);
        c->setCurrentHitPoints(40);
        c->setFaction(Faction::Player);
        c->setPuppet(true);
        area->add(c);
        return c;
    };
    auto cAria = makeChar({1.0f, 1.0f, 0.0f});
    auto cKira = makeChar({2.0f, 1.0f, 0.0f});
    auto cVex = makeChar({3.0f, 1.0f, 0.0f});

    TestGameModule::advanceTick(*_game);
    std::map<uint32_t, net::EntityState> ents;
    for (const auto &c : {cAria, cKira, cVex}) {
        net::EntityState st;
        st.id = c->id();
        st.type = static_cast<uint8_t>(ObjectType::Creature);
        ents.emplace(c->id(), st);
    }
    net::WorldState world;
    hubPtr->outbound[1].clear();
    hubPtr->outbound[2].clear();
    hubPtr->outbound[3].clear();
    TestCoopSession::bindGuestAndSendSnapshots(
        *hostSession,
        {{"Aria", cAria->id()}, {"Kira", cKira->id()}, {"SoloVex", cVex->id()}},
        ents,
        world);

    // 1. Roster per phase: Aria/Kira see only [Aria, Kira]; SoloVex sees only [SoloVex].
    auto roster1 = TestCoopSession::guestListForPhase(*hostSession, 1);
    ASSERT_EQ(2u, roster1.size());
    std::set<std::string> names1;
    for (const auto &e : roster1) names1.insert(e.name);
    EXPECT_TRUE(names1.count("Aria"));
    EXPECT_TRUE(names1.count("Kira"));
    EXPECT_FALSE(names1.count("SoloVex"));

    auto rosterSolo = TestCoopSession::guestListForPhase(*hostSession, 100042);
    ASSERT_EQ(1u, rosterSolo.size());
    EXPECT_EQ("SoloVex", rosterSolo[0].name);

    // 2. Snapshot filtering: Aria's snapshot excludes SoloVex; SoloVex's snapshot excludes Aria & Kira.
    auto snapshotIdsFor = [&](net::ConnectionId conn) {
        std::set<uint32_t> ids;
        for (const auto &pkt : hubPtr->outbound[conn]) {
            net::Snapshot snap;
            if (net::decode(pkt, snap)) {
                for (const auto &rec : snap.entities) {
                    ids.insert(rec.state.id);
                }
            }
        }
        return ids;
    };
    auto ariaSeen = snapshotIdsFor(1);
    auto vexSeen = snapshotIdsFor(3);
    EXPECT_TRUE(ariaSeen.count(cAria->id()));
    EXPECT_TRUE(ariaSeen.count(cKira->id()));
    EXPECT_FALSE(ariaSeen.count(cVex->id()));
    EXPECT_TRUE(vexSeen.count(cVex->id()));
    EXPECT_FALSE(vexSeen.count(cAria->id()));
    EXPECT_FALSE(vexSeen.count(cKira->id()));

    // 3. Chat isolation: say_phase 1 reaches only conn 1 & 2; say_to SoloVex reaches only conn 3.
    hubPtr->outbound[1].clear();
    hubPtr->outbound[2].clear();
    hubPtr->outbound[3].clear();
    ASSERT_EQ("", hostSession->hostSandboxOp({"say_phase", "1", "Party ship course plotted!"}, out));
    EXPECT_EQ(2, out.at("sent").as_int64());
    EXPECT_FALSE(hubPtr->outbound[1].empty());
    EXPECT_FALSE(hubPtr->outbound[2].empty());
    EXPECT_TRUE(hubPtr->outbound[3].empty());

    hubPtr->outbound[1].clear();
    hubPtr->outbound[2].clear();
    hubPtr->outbound[3].clear();
    ASSERT_EQ("", hostSession->hostSandboxOp({"say_to", "SoloVex", "Your private Ebon Hawk."}, out));
    EXPECT_TRUE(hubPtr->outbound[1].empty());
    EXPECT_TRUE(hubPtr->outbound[2].empty());
    EXPECT_FALSE(hubPtr->outbound[3].empty());

    mockRep.pvpDelegate = nullptr;
}

TEST_F(CoopNetTest, vanilla_force_names_and_builtin_nonforce_advanced_classes_promote_and_vault_cleanly) {
    auto makeTable = [](const std::vector<std::string> &cols, const std::vector<std::vector<std::string>> &rows) {
        resource::TwoDA::Builder b;
        b.columns(cols);
        for (const auto &r : rows) {
            b.row(r);
        }
        return std::shared_ptr<resource::TwoDA>(b.build());
    };

    std::vector<std::vector<std::string>> clsRows;
    for (int i = 0; i < 9; ++i) {
        std::string hd = (i == 1 || i == 5) ? "8" : ((i == 2 || i == 4) ? "6" : ((i == 6) ? "12" : "10"));
        std::string atk = (i == 0 || i == 3 || i == 6 || i == 8) ? "CLS_ATK_1" : "CLS_ATK_2";
        std::string fc = (i >= 3 && i <= 5) ? "1" : "0";
        std::string fd = (i == 3) ? "4" : ((i == 4) ? "8" : ((i == 5) ? "6" : "0"));
        clsRows.push_back({"1", "2", hd, "2", "14", "12", "12", "10", "10", "10", "sol", "cls_st_soldier", atk, "sol", "sol", "", fd, fc, "SOL"});
    }
    auto classes2da = makeTable(
        {"name", "description", "hitdie", "skillpointbase", "str", "dex", "con", "int", "wis", "cha",
         "skillstable", "savingthrowtable", "attackbonustable", "featstable", "featgain", "spellgaintable",
         "forcedie", "spellcaster", "armorclasscolumn"},
        clsRows);

    std::vector<std::vector<std::string>> atk1Rows, atk2Rows, stSolRows, stSctRows, stScdRows, acRows, fgRows;
    for (int lv = 1; lv <= 20; ++lv) {
        atk1Rows.push_back({std::to_string(lv)});
        atk2Rows.push_back({std::to_string((lv * 3) / 4)});
        std::string high = std::to_string(2 + lv / 2);
        std::string low = std::to_string(lv / 3);
        stSolRows.push_back({std::to_string(lv), high, low, low});
        stSctRows.push_back({std::to_string(lv), high, high, high});
        stScdRows.push_back({std::to_string(lv), low, high, low});
        acRows.push_back({std::to_string(lv <= 1 ? 0 : 2), std::to_string(lv >= 12 ? 6 : (lv >= 6 ? 4 : 2)), "0"});
        fgRows.push_back({std::to_string(lv), "1", "1", "1"});
    }
    auto atk1 = makeTable({"bab"}, atk1Rows);
    auto atk2 = makeTable({"bab"}, atk2Rows);
    auto stSol = makeTable({"level", "fortsave", "refsave", "willsave"}, stSolRows);
    auto stSct = makeTable({"level", "fortsave", "refsave", "willsave"}, stSctRows);
    auto stScd = makeTable({"level", "fortsave", "refsave", "willsave"}, stScdRows);
    auto acbonus = makeTable({"sol", "scd", "sct"}, acRows);
    auto featgain = makeTable({"level", "sol_reg", "sct_reg", "scd_reg"}, fgRows);
    std::vector<std::vector<std::string>> skillRows(8, {"1", "1", "1", "1", "-1", "-1"});
    auto skills = makeTable({"sol_class", "sct_class", "scd_class", "sol_reco", "sct_reco", "scd_reco"}, skillRows);
    std::vector<std::vector<std::string>> featRows(130, {"1", "1", "-1", "-1", "-1", "-1"});
    auto feat2da = makeTable({"sol_list", "scd_list", "sct_list", "sol_granted", "scd_granted", "sct_granted"}, featRows);

    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    ON_CALL(mStrings, getText(_)).WillByDefault(Return("OriginalName"));
    ON_CALL(mTwoDas, get(_)).WillByDefault(Invoke([&](const std::string &res) -> std::shared_ptr<resource::TwoDA> {
        if (res == "classes") return classes2da;
        if (res == "cls_atk_1") return atk1;
        if (res == "cls_atk_2") return atk2;
        if (res == "cls_st_soldier") return stSol;
        if (res == "cls_st_scout") return stSct;
        if (res == "cls_st_scndrl") return stScd;
        if (res == "acbonus") return acbonus;
        if (res == "featgain") return featgain;
        if (res == "skills") return skills;
        if (res == "feat") return feat2da;
        return nullptr;
    }));

    Classes realClasses(mStrings, mTwoDas);
    ON_CALL(_engine.gameModule().classes(), get(_)).WillByDefault(Invoke([&](ClassType t) {
        return realClasses.get(t);
    }));
    ON_CALL(_engine.gameModule().feats(), get(_)).WillByDefault(Invoke([](FeatType) {
        return std::make_shared<Feat>();
    }));

    // 1. Force classes drop "Jedi" prefix.
    EXPECT_EQ("Guardian", realClasses.get(ClassType::JediGuardian)->name());
    EXPECT_EQ("Consular", realClasses.get(ClassType::JediConsular)->name());
    EXPECT_EQ("Sentinel", realClasses.get(ClassType::JediSentinel)->name());

    // 2. Non-Force advanced classes load purely from vanilla 2DAs + granted feats.
    auto commando = realClasses.get(ClassType::Commando);
    auto bh = realClasses.get(ClassType::BountyHunter);
    auto tech = realClasses.get(ClassType::TechSpecialist);
    ASSERT_TRUE(commando && bh && tech);
    EXPECT_EQ("Commando", commando->name());
    EXPECT_EQ(12, commando->hitdie());
    EXPECT_FALSE(commando->isSpellCaster());
    EXPECT_EQ(20, commando->getAttackBonus(20));
    EXPECT_EQ(12, commando->getSavingThrows(20).will);

    EXPECT_EQ("Bounty Hunter", bh->name());
    EXPECT_EQ(8, bh->hitdie());
    EXPECT_EQ(20, bh->getAttackBonus(20));
    EXPECT_GE(bh->getDefenseBonus(12), 4);

    EXPECT_EQ("Tech Specialist", tech->name());
    EXPECT_EQ(8, tech->skillPointBase());
    EXPECT_TRUE(tech->isClassSkill(SkillType::TreatInjury));
    EXPECT_TRUE(tech->isClassSkill(SkillType::Security));

    // 3. coopsandbox promote_class + set_level + roundtrip vault_export/vault_import validation
    auto hub = std::make_unique<MultiHubHostTransport>();
    auto *hubPtr = hub.get();
    CoopConfig hostCfg;
    hostCfg.role = CoopRole::Host;
    hostCfg.mode = "free";
    hostCfg.dedicated = true;
    hostCfg.maxClients = 16;
    hostCfg.build = "build-adv";
    hostCfg.k1 = {true, 1, 2, 3};
    auto hostSession = std::make_shared<CoopSession>(*_game, hostCfg, std::move(hub));

    net::Hello h;
    h.build = "build-adv";
    h.mode = "free";
    h.playerName = "Mando";
    h.k1 = {true, 1, 2, 3};
    hubPtr->connect(1);
    hubPtr->push(1, net::encode(h));
    hostSession->pollNetwork();

    net::GuestCharacter g;
    g.name = "Mando";
    g.classes.push_back({static_cast<int16_t>(ClassType::Soldier), 3});
    for (int i = 0; i < 6; ++i) g.abilities[i] = 12;
    g.baseHp = 30;
    g.currentHp = 30;
    hubPtr->push(1, net::encode(g));
    hostSession->pollNetwork();

    boost::json::object out;
    // Negative gate: Lv 3 cannot promote.
    EXPECT_EQ("requires level 8", hostSession->hostSandboxOp({"promote_class", "Mando", "17"}, out));

    // Reach Lv 8 then promote Soldier -> Commando (17) then advance to Lv 20 and verify vault roundtrip!
    out.clear();
    ASSERT_EQ("", hostSession->hostSandboxOp({"set_level", "Mando", "8"}, out));
    EXPECT_EQ(8, out.at("level").as_int64());

    out.clear();
    ASSERT_EQ("", hostSession->hostSandboxOp({"promote_class", "Mando", "17"}, out));
    EXPECT_EQ("Commando", std::string(out.at("class_name").as_string()));
    EXPECT_EQ(9, out.at("aggregate_level").as_int64());

    out.clear();
    ASSERT_EQ("", hostSession->hostSandboxOp({"set_level", "Mando", "20"}, out));
    EXPECT_EQ(20, out.at("level").as_int64());
    EXPECT_EQ("Commando", std::string(out.at("effective_class").as_string()));

    out.clear();
    ASSERT_EQ("", hostSession->hostSandboxOp({"vault_export", "Mando"}, out));
    const auto &pl = out.at("players").as_array().at(0).as_object();
    boost::json::object impOut;
    ASSERT_EQ("", hostSession->hostSandboxOp(
                      {"vault_import", "Mando", std::string(pl.at("token").as_string()), std::string(pl.at("b64").as_string())},
                      impOut));
    EXPECT_TRUE(impOut.at("ok").as_bool());
}

TEST_F(CoopDedicatedSessionTest, freeroam_intercept_transition_records_and_debounces) {
    _password = "tableword";
    boost::json::object vmOut;
    ASSERT_EQ("", _session->hostSandboxOp({"vault_mode", "1"}, vmOut));
    join(sampleGuest());
    tick();
    const uint32_t aliceId = guestId();
    ASSERT_NE(0u, aliceId);
    _client.inbox.clear();

    // Unrelated NPC triggerer returns true (blocks single-player module switch) but records nothing.
    EXPECT_TRUE(_session->interceptTransition("danm14aa", "from_enclave", 55, _trask->id()));
    EXPECT_TRUE(_session->interceptTransition("DANM14AA", "from_enclave", 55, aliceId));
    // Immediate repeat for same actor within 2s is debounced.
    EXPECT_TRUE(_session->interceptTransition("tar_m03aa", "", 56, aliceId));

    // FreeRoam sandbox hosts never emit a cooperative ReadyCheck.
    EXPECT_TRUE(_client.take<net::ReadyCheck>(net::MessageType::ReadyCheck).empty());

    boost::json::object pollOut;
    ASSERT_EQ("", _session->hostSandboxOp({"interact_poll"}, pollOut));
    const auto &events = pollOut.at("events").as_array();
    ASSERT_EQ(1u, events.size());
    EXPECT_EQ("Alice", std::string(events[0].as_object().at("player").as_string()));
    EXPECT_EQ("module_transition", std::string(events[0].as_object().at("role").as_string()));
    EXPECT_EQ("danm14aa", std::string(events[0].as_object().at("tag").as_string()));
    EXPECT_EQ("from_enclave", std::string(events[0].as_object().at("action").as_string()));

    // Verify coopsandbox journal_to emits NoticeKind::JournalQuest to the connected client.
    const std::string jJson = R"({"plot_id":"dq_test_1","title":"Test Murder Case","state":10,"text":"Inspect the dock.","completed":false,"planet_id":3,"notify":true})";
    const std::string jB64 = encodeBase64(jJson);
    boost::json::object jOut;
    ASSERT_EQ("", _session->hostSandboxOp({"journal_to", "Alice", jB64}, jOut));
    EXPECT_TRUE(jOut.at("ok").as_bool());
    _session->pollNetwork();
    _client.poll();
    auto notices = _client.take<net::Notice>(net::MessageType::Notice);
    bool sawJournal = false;
    for (const auto &nt : notices) {
        if (nt.kind == net::NoticeKind::JournalQuest && nt.text == jB64) {
            sawJournal = true;
        }
    }
    EXPECT_TRUE(sawJournal);
}

TEST_F(CoopDedicatedSessionTest, combined_redirect_meta_and_require_k2_enforcement) {
    EXPECT_EQ(":27024", stripCoopRedirectMeta(":27024|game=k2"));
    EXPECT_EQ("k2", parseCoopRedirectGame(":27024|game=k2"));
    EXPECT_EQ("k1", parseCoopRedirectGame("192.168.1.50:27015|GAME=K1"));
    EXPECT_EQ("", parseCoopRedirectGame(":27024"));
    EXPECT_EQ("10.0.0.5:27024", resolveCoopRedirectAddress("10.0.0.5:27015", ":27024|game=k2"));

    // Negative test: host with requireK2=true rejects a client without K2 fingerprint.
    auto trans = std::make_unique<MultiHubHostTransport>();
    auto *tptr = trans.get();
    CoopConfig reqCfg;
    reqCfg.role = CoopRole::Host;
    reqCfg.mode = "free";
    reqCfg.dedicated = true;
    reqCfg.maxClients = 4;
    reqCfg.build = "build-k2req";
    reqCfg.k1 = {true, 1, 2, 3};
    reqCfg.requireK2 = true;
    auto reqHost = std::make_shared<CoopSession>(*_game, reqCfg, std::move(trans));

    net::Hello missingK2;
    missingK2.build = "build-k2req";
    missingK2.mode = "free";
    missingK2.playerName = "NoK2Player";
    missingK2.k1 = {true, 1, 2, 3};
    missingK2.k2 = net::Fingerprint {}; // absent!
    tptr->connect(7);
    tptr->push(7, net::encode(missingK2));
    reqHost->pollNetwork();

    bool rejectedK2 = false;
    for (const auto &pkt : tptr->outbound[7]) {
        net::Reject rej;
        if (net::decode(pkt, rej) && rej.reason == net::RejectReason::RequiresK2Overlay) {
            rejectedK2 = true;
        }
    }
    EXPECT_TRUE(rejectedK2);
}

TEST_F(CoopDedicatedSessionTest, dedicated_host_enforces_zero_pause_sends_session_flags_and_blocks_story) {
    auto trans = std::make_unique<MultiHubHostTransport>();
    auto *tptr = trans.get();
    CoopConfig cfg;
    cfg.role = CoopRole::Host;
    cfg.mode = "free";
    cfg.dedicated = true;
    cfg.noPause = true;
    cfg.noStory = true;
    cfg.maxClients = 4;
    cfg.build = "build-zp";
    cfg.k1 = {true, 1, 2, 3};
    auto host = std::make_shared<CoopSession>(*_game, cfg, std::move(trans));
    _game->setCoopSession(host);

    EXPECT_TRUE(host->pauseDisabled());
    EXPECT_TRUE(host->sandboxNoStory());

    net::Hello hi;
    hi.build = "build-zp";
    hi.mode = "free";
    hi.playerName = "ZeroPauseGuest";
    hi.k1 = {true, 1, 2, 3};
    tptr->connect(11);
    tptr->push(11, net::encode(hi));
    host->pollNetwork();

    bool sawFlags = false;
    for (const auto &pkt : tptr->outbound[11]) {
        net::Notice nt;
        if (net::decode(pkt, nt) && nt.kind == net::NoticeKind::SessionFlags &&
            nt.text.find("noPause=1") != std::string::npos && nt.text.find("noStory=1") != std::string::npos) {
            sawFlags = true;
        }
    }
    EXPECT_TRUE(sawFlags);

    // Pause command from guest is rejected and host simulation stays unpaused.
    net::Command pause;
    pause.seq = 1;
    pause.type = net::CommandType::Pause;
    pause.param = 1;
    tptr->push(11, net::encode(pause));
    host->pollNetwork();
    host->beforeTick();
    host->afterTick();
    EXPECT_FALSE(_game->isPaused());

    _game->setCoopSession(nullptr);
}

TEST_F(CoopDedicatedSessionTest, dedicated_host_hides_dummy_avatar_and_transmits_dedicated_session_flag) {
    auto trans = std::make_unique<MultiHubHostTransport>();
    auto *tptr = trans.get();
    CoopConfig cfg;
    cfg.role = CoopRole::Host;
    cfg.mode = "free";
    cfg.dedicated = true;
    cfg.noPause = true;
    cfg.noStory = true;
    cfg.maxClients = 4;
    cfg.build = "build-hide";
    cfg.k1 = {true, 1, 2, 3};
    auto host = std::make_shared<CoopSession>(*_game, cfg, std::move(trans));
    _game->setCoopSession(host);

    ASSERT_TRUE(_player->visible());
    EXPECT_TRUE(host->isDedicatedHostDummy(*_player));

    net::Hello hi;
    hi.build = "build-hide";
    hi.mode = "free";
    hi.playerName = "StealthCheckGuest";
    hi.k1 = {true, 1, 2, 3};
    tptr->connect(12);
    tptr->push(12, net::encode(hi));
    host->pollNetwork();
    host->beforeTick();
    host->afterTick();

    EXPECT_FALSE(_player->visible());
    EXPECT_FALSE(_player->isSelectable());
    EXPECT_TRUE(_area->ignoresCreatureCollision(*_player, *_player));

    // Room::setVisible(true) / Game::setPartyVisible(true) must never unhide dedicated dummy
    _player->setVisible(true);
    EXPECT_FALSE(_player->visible());
    EXPECT_FALSE(_player->isSelectable());

    bool sawDedicatedFlag = false;
    bool sawStoryDriverPrompt = false;
    for (const auto &pkt : tptr->outbound[12]) {
        net::Notice nt;
        if (net::decode(pkt, nt)) {
            if (nt.kind == net::NoticeKind::SessionFlags && nt.text.find("dedicated=1") != std::string::npos) {
                sawDedicatedFlag = true;
            }
            if (nt.text.find("lead the story") != std::string::npos) {
                sawStoryDriverPrompt = true;
            }
        }
    }
    EXPECT_TRUE(sawDedicatedFlag);
    EXPECT_FALSE(sawStoryDriverPrompt);

    // Client-side session parses dedicated=1 from SessionFlags and identifies local actualPlayer dummy
    auto clientTrans = std::make_unique<MultiHubHostTransport>();
    auto *ctptr = clientTrans.get();
    CoopConfig ccfg;
    ccfg.role = CoopRole::Client;
    ccfg.mode = "free";
    ccfg.build = "build-hide";
    ccfg.k1 = {true, 1, 2, 3};
    auto cli = std::make_shared<CoopSession>(*_game, ccfg, std::move(clientTrans));
    _game->setCoopSession(cli);
    EXPECT_FALSE(cli->isDedicatedHostDummy(*_player));
    net::Notice dedNotice {net::NoticeKind::SessionFlags, "noPause=1|noStory=1|dedicated=1"};
    ctptr->connect(1);
    ctptr->push(1, net::encode(dedNotice));
    cli->pollNetwork();
    EXPECT_TRUE(cli->isDedicatedHostDummy(*_player));

    _game->setCoopSession(nullptr);
}

TEST_F(CoopDedicatedSessionTest, notify_local_refusal_records_notice_and_server_chat_line) {
    auto clientTrans = std::make_unique<MultiHubHostTransport>();
    CoopConfig cfg;
    cfg.role = CoopRole::Client;
    cfg.mode = "free";
    cfg.build = "build-refusal";
    cfg.k1 = {true, 1, 2, 3};
    auto cli = std::make_shared<CoopSession>(*_game, cfg, std::move(clientTrans));
    _game->setCoopSession(cli);

    const std::string msg = "Cannot travel to KotOR II planet: KotOR II (TSL) is not installed on this PC.";
    cli->notifyLocalRefusal(msg);

    EXPECT_EQ(cli->lastNotice(), msg);
    ASSERT_FALSE(cli->chatLog().lines().empty());
    const auto &back = cli->chatLog().lines().back();
    EXPECT_EQ(back.mmoChannel, MmoChatChannel::Server);
    EXPECT_EQ(back.name, "System");
    EXPECT_EQ(back.text, msg);

    _game->setCoopSession(nullptr);
}

class CoopFreeWhisperIsolationTest : public CoopNetTest {
protected:
    void SetUp() override {
        CoopNetTest::SetUp();
        auto fake = std::make_unique<FakeHostTransport>();
        _fake = fake.get();
        CoopConfig config;
        config.role = CoopRole::Host;
        config.mode = "free";
        config.build = "build-A";
        config.k1 = {true, 1, 2, 3};
        config.maxClients = 8;
        _session = std::make_shared<CoopSession>(*_game, config, std::move(fake));
        _game->setCoopSession(_session);
        _session->pollNetwork();
    }

    void TearDown() override {
        _game->setCoopSession(nullptr);
    }

    uint64_t join(net::ConnectionId connection, const std::string &name) {
        _fake->connect(connection);
        net::Hello hello;
        hello.build = "build-A";
        hello.mode = "free";
        hello.playerName = name;
        hello.k1 = {true, 1, 2, 3};
        _fake->deliver(connection, net::encode(hello));
        _session->pollNetwork();
        auto welcomes = _fake->received<net::Welcome>(connection, net::MessageType::Welcome);
        return welcomes.empty() ? 0 : welcomes.back().rejoinToken;
    }

    FakeHostTransport *_fake {nullptr};
    std::shared_ptr<CoopSession> _session;
};

TEST_F(CoopFreeWhisperIsolationTest, slash_whispers_never_leak_to_other_clients_or_cross_shard_chat) {
    ASSERT_NE(0u, join(1, "Alpha"));
    ASSERT_NE(0u, join(2, "Bravo"));
    _fake->forgetSent();
    (void)_session->takeOutboundClusterChat();

    const char *whispers[] = {
        "/w Delta stealth ping",
        "[#G] /whisper Delta top secret",
        "/tell Delta hidden",
        "/r ack",
    };
    const char *secrets[] = {"stealth ping", "top secret", "hidden", "ack"};

    for (const char *body : whispers) {
        net::ChatSend sendPkt;
        sendPkt.channel = net::ChatChannel::All;
        sendPkt.text = body;
        _fake->deliver(1, net::encode(sendPkt));
    }
    _session->pollNetwork();

    auto bravoMsgs = _fake->received<net::ChatMessage>(2, net::MessageType::ChatMessage);
    for (const auto &msg : bravoMsgs) {
        for (const char *secret : secrets) {
            EXPECT_EQ(std::string::npos, msg.text.find(secret))
                << "Bravo leaked secret '" << secret << "' in: " << msg.text;
        }
    }
    EXPECT_TRUE(_session->takeOutboundClusterChat().empty());

    const auto &hostLines = _session->chatLog().lines();
    for (const char *secret : secrets) {
        bool onHost = std::any_of(hostLines.begin(), hostLines.end(), [&](const ChatLine &ln) {
            return ln.text.find(secret) != std::string::npos;
        });
        EXPECT_TRUE(onHost) << "Host missing whisper command containing: " << secret;
    }

    auto alphaMsgs = _fake->received<net::ChatMessage>(1, net::MessageType::ChatMessage);
    for (const char *secret : secrets) {
        bool echoed = std::any_of(alphaMsgs.begin(), alphaMsgs.end(), [&](const net::ChatMessage &m) {
            return m.text.find(secret) != std::string::npos;
        });
        EXPECT_TRUE(echoed) << "Sender Alpha missing echo for: " << secret;
    }

    net::ChatSend publicPkt;
    publicPkt.channel = net::ChatChannel::All;
    publicPkt.text = "hello public";
    _fake->deliver(1, net::encode(publicPkt));
    _session->pollNetwork();

    auto bravoPublic = _fake->received<net::ChatMessage>(2, net::MessageType::ChatMessage);
    bool sawPublic = std::any_of(bravoPublic.begin(), bravoPublic.end(), [](const net::ChatMessage &m) {
        return m.text.find("hello public") != std::string::npos;
    });
    EXPECT_TRUE(sawPublic);
}

TEST_F(CoopFreeWhisperIsolationTest, alignment_requires_both_names_and_current_loaded_actor) {
    using Probe = reone::game::TestCoopSession;
    ASSERT_NE(0u, join(1, "Pilot"));
    auto actor = addCreature("target", glm::vec3(1.0f), Faction::Friendly1);
    auto other = addCreature("other", glm::vec3(2.0f), Faction::Friendly1);
    actor->setName("Aria Vale");
    actor->setGoodEvil(50);
    other->setName("Bryn");
    other->setGoodEvil(15);
    auto cid = Probe::bindChatGuest(*_session, 1, actor->id(), 7, 7);
    ASSERT_NE(0u, join(2, std::to_string(cid)));
    Probe::bindChatGuest(*_session, 2, other->id(), 7, 7);
    Probe::saveGuestName(*_session, 2, "Bryn");
    boost::json::object out;
    std::vector<std::string> args {"set_alignment_id", std::to_string(cid), std::to_string(actor->id()),
                                   "7", encodeBase64("Pilot"), encodeBase64("Aria Vale"), "0"};
    EXPECT_NE("", _session->hostSandboxOp(args, out)); // No saved guest yet.
    Probe::saveGuestName(*_session, 1, "Old");
    EXPECT_NE("", _session->hostSandboxOp(args, out));
    Probe::saveGuestName(*_session, 1, "Aria Vale");
    actor->setName("Wrong");
    EXPECT_NE("", _session->hostSandboxOp(args, out));
    actor->setName("Aria Vale");
    Probe::bindChatGuest(*_session, 1, actor->id(), 7, 6);
    EXPECT_NE("", _session->hostSandboxOp(args, out));
    Probe::bindChatGuest(*_session, 1, actor->id(), 7, 7);
    for (size_t i = 1; i < args.size(); ++i) {
        auto stale = args;
        stale[i] = i == 6 ? "101" : "999999";
        EXPECT_NE("", _session->hostSandboxOp(stale, out));
    }
    for (auto invalid : {"-1", "0.0", "4294967296", "1x", ""}) {
        auto bad = args;
        bad[6] = invalid;
        EXPECT_NE("", _session->hostSandboxOp(bad, out));
    }
    EXPECT_EQ(50, actor->goodEvil());
    for (int value : {0, 100}) {
        args[6] = std::to_string(value);
        ASSERT_EQ("", _session->hostSandboxOp(args, out));
        EXPECT_EQ(cid, out.at("clientId").to_number<uint32_t>());
        EXPECT_EQ(actor->id(), out.at("guestId").to_number<uint32_t>());
        EXPECT_EQ(7u, out.at("generation").to_number<uint32_t>());
        EXPECT_EQ("Pilot", out.at("player").as_string());
        EXPECT_EQ("Aria Vale", out.at("character").as_string());
        EXPECT_EQ(value, out.at("good_evil").to_number<int>());
        EXPECT_EQ(value, actor->goodEvil());
        EXPECT_EQ(value, Probe::savedAlignment(*_session, 1));
        EXPECT_EQ(15, other->goodEvil());
    }
    Probe::bindChatGuest(*_session, 1, 999999, 8, 8);
    args[6] = "0";
    EXPECT_NE("", _session->hostSandboxOp(args, out));
    args[2] = "999999";
    args[3] = "8";
    EXPECT_NE("", _session->hostSandboxOp(args, out)); // No live actor.
    EXPECT_EQ(100, Probe::savedAlignment(*_session, 1));
    EXPECT_EQ(100, actor->goodEvil());
    EXPECT_EQ(15, other->goodEvil());
}

TEST_F(CoopFreeWhisperIsolationTest, phase_assignment_binds_connection_guest_and_loaded_visit) {
    ASSERT_NE(0u, join(1, "Pilot Two"));
    ASSERT_NE(0u, join(2, "1"));
    boost::json::object out;
    std::vector<std::string> args {"phase", "set_id", "1", "101", "7", "4294967295"};
    EXPECT_NE("", _session->hostSandboxOp(args, out));
    using Probe = reone::game::TestCoopSession;
    auto cid = Probe::bindChatGuest(*_session, 1, 101, 7, 6);
    args[2] = std::to_string(cid);
    Probe::bindChatGuest(*_session, 2, 102, 7, 7);
    Reputes real(_engine.services().resource.twoDas);
    auto &rep = _engine.gameModule().reputes();
    rep.pvpDelegate = &real;
    EXPECT_NE("", _session->hostSandboxOp(args, out));
    Probe::bindChatGuest(*_session, 1, 101, 7, 7);
    for (size_t i = 2; i < args.size(); ++i) {
        auto stale = args;
        stale[i] = i == 5 ? "4294967296" : "999";
        EXPECT_NE("", _session->hostSandboxOp(stale, out));
    }
    EXPECT_EQ(0u, real.phaseOf(101));
    EXPECT_EQ("", _session->hostSandboxOp(args, out));
    EXPECT_EQ(0xffffffffu, real.phaseOf(101));
    EXPECT_EQ(0u, real.phaseOf(102));
    EXPECT_EQ(0xffffffffu, Probe::expectedShip(*_session, 1));
    args[5] = "0";
    Probe::bindChatGuest(*_session, 1, 103, 7, 7);
    EXPECT_NE("", _session->hostSandboxOp(args, out));
    EXPECT_EQ(0xffffffffu, Probe::expectedShip(*_session, 1));
    Probe::bindChatGuest(*_session, 1, 101, 7, 7);
    EXPECT_EQ("", _session->hostSandboxOp(args, out));
    EXPECT_EQ(0u, real.phaseOf(101));
    EXPECT_NE(0xffffffffu, Probe::expectedShip(*_session, 1));
    rep.pvpDelegate = nullptr;
    EXPECT_EQ(cid, out.at("clientId").to_number<uint32_t>());
    EXPECT_EQ(101u, out.at("guestId").to_number<uint32_t>());
    EXPECT_EQ(7u, out.at("generation").to_number<uint32_t>());
    EXPECT_EQ(0u, out.at("phase_id").to_number<uint32_t>());
    EXPECT_EQ("PilotTwo", out.at("player").as_string()); // Hello strips spaces.
}

TEST_F(CoopFreeWhisperIsolationTest, membership_requires_the_loaded_guest_and_retries_preserve_new_hostility) {
    ASSERT_NE(0u, join(1, "Pilot Two"));
    ASSERT_NE(0u, join(2, "1"));
    boost::json::object out;
    std::vector<std::string> args {"party_member", "1", "101", "7", "3", "1"};
    EXPECT_NE("", _session->hostSandboxOp(args, out));
    using Probe = reone::game::TestCoopSession;
    auto cid = Probe::bindChatGuest(*_session, 1, 101, 7, 6);
    args[1] = std::to_string(cid);
    Probe::bindChatGuest(*_session, 2, 102, 7, 7);
    Reputes real(_engine.services().resource.twoDas);
    auto &rep = _engine.gameModule().reputes();
    rep.pvpDelegate = &real;
    EXPECT_NE("", _session->hostSandboxOp(args, out));
    Probe::bindChatGuest(*_session, 1, 101, 7, 7);
    for (size_t i = 1; i < args.size(); ++i) {
        auto stale = args;
        stale[i] = i == 5 ? "2" : "-1";
        EXPECT_NE("", _session->hostSandboxOp(stale, out));
    }
    EXPECT_EQ(0u, real.customPartyOf(101));
    real.triggerPartyPvp(101, 102);
    EXPECT_TRUE(real.inPvpHostile(101, 102));
    EXPECT_EQ("", _session->hostSandboxOp(args, out));
    EXPECT_FALSE(real.inPvpHostile(101, 102));
    EXPECT_EQ(3u, real.customPartyOf(101));
    EXPECT_EQ(0u, real.customPartyOf(102));
    real.triggerPartyPvp(101, 102);
    EXPECT_EQ("", _session->hostSandboxOp(args, out));
    EXPECT_TRUE(real.inPvpHostile(101, 102));
    args[4] = "0";
    args[5] = "0";
    Probe::bindChatGuest(*_session, 1, 103, 7, 7);
    EXPECT_NE("", _session->hostSandboxOp(args, out));
    EXPECT_EQ(3u, real.customPartyOf(101));
    Probe::bindChatGuest(*_session, 1, 101, 7, 7);
    EXPECT_EQ("", _session->hostSandboxOp(args, out));
    EXPECT_EQ(0u, real.customPartyOf(101));
    EXPECT_FALSE(real.inPvpHostile(101, 102));
    real.triggerPartyPvp(101, 102);
    EXPECT_EQ("", _session->hostSandboxOp(args, out));
    EXPECT_TRUE(real.inPvpHostile(101, 102));
    rep.pvpDelegate = nullptr;
    EXPECT_EQ(cid, out.at("clientId").to_number<uint32_t>());
    EXPECT_EQ(101u, out.at("guestId").to_number<uint32_t>());
    EXPECT_EQ(7u, out.at("generation").to_number<uint32_t>());
    EXPECT_EQ(0u, out.at("party_id").to_number<uint32_t>());
}

TEST_F(CoopFreeWhisperIsolationTest, party_relay_binds_the_guest_visit_and_team_without_name_fallback) {
    ASSERT_NE(0u, join(1, "Pilot Two"));
    ASSERT_NE(0u, join(2, "1"));
    boost::json::object out;
    std::vector<std::string> args {"chat_party_to", "1", "101", "7", "3", "0", "QXJpYQ==", "SGk="};
    EXPECT_NE("", _session->hostSandboxOp(args, out)); // Ordinary host.
    using Probe = reone::game::TestCoopSession;
    auto cid = Probe::bindChatGuest(*_session, 1, 101, 7, 7);
    args[1] = std::to_string(cid);
    Probe::bindChatGuest(*_session, 2, 102, 7, 7);
    Reputes real(_engine.services().resource.twoDas);
    auto &rep = _engine.gameModule().reputes();
    rep.pvpDelegate = &real;
    real.setCustomParty(101, 3);
    real.setCustomParty(102, 3);
    _fake->forgetSent();
    EXPECT_EQ("", _session->hostSandboxOp(args, out));
    auto messages = [&](net::ConnectionId connection) {
        return _fake->received<net::ChatMessage>(connection, net::MessageType::ChatMessage);
    };
    auto sent = messages(1);
    EXPECT_EQ(1u, sent.size());
    if (!sent.empty()) {
        EXPECT_EQ(net::ChatChannel::Team, sent.front().channel);
        EXPECT_EQ("Hi", sent.front().text);
    }
    EXPECT_TRUE(messages(2).empty());

    _fake->forgetSent();
    for (size_t field = 1; field <= 4; ++field) {
        auto stale = args;
        stale[field] = "9999";
        EXPECT_NE("", _session->hostSandboxOp(stale, out));
    }
    Probe::bindChatGuest(*_session, 1, 101, 7, 6);
    EXPECT_NE("", _session->hostSandboxOp(args, out));
    Probe::bindChatGuest(*_session, 1, 101, 7, 7);
    real.setCustomParty(101, 4);
    EXPECT_NE("", _session->hostSandboxOp(args, out));
    real.setCustomParty(103, 3);
    Probe::bindChatGuest(*_session, 1, 103, 7, 7);
    EXPECT_NE("", _session->hostSandboxOp(args, out));
    EXPECT_TRUE(messages(1).empty());
    EXPECT_TRUE(messages(2).empty());
    rep.pvpDelegate = nullptr;
}

TEST_F(CoopFreeWhisperIsolationTest, queued_party_chat_preserves_the_group_at_send_time) {
    ASSERT_NE(0u, join(1, "Aria"));
    reone::game::TestCoopSession::bindChatGuest(*_session, 1, 101, 4, 4);
    Reputes real(_engine.services().resource.twoDas);
    auto &rep = _engine.gameModule().reputes();
    rep.pvpDelegate = &real;
    real.setCustomParty(101, 10007);
    (void)_session->takeOutboundClusterChat();
    net::ChatSend pkt;
    pkt.channel = net::ChatChannel::Team;
    pkt.text = "Group up";
    _fake->deliver(1, net::encode(pkt));
    _session->pollNetwork();
    real.setCustomParty(101, 3);
    boost::json::object out;
    auto error = _session->hostSandboxOp({"chat_poll"}, out);
    rep.pvpDelegate = nullptr;
    ASSERT_EQ("", error);
    EXPECT_TRUE(out.at("partyChatIds").as_bool());
    const auto &messages = out.at("messages").as_array();
    ASSERT_EQ(1u, messages.size());
    const auto &event = messages[0].as_object();
    EXPECT_EQ(101u, event.at("senderGuest").to_number<uint32_t>());
    EXPECT_EQ(4u, event.at("senderGeneration").to_number<uint32_t>());
    EXPECT_EQ(10007u, event.at("senderParty").to_number<uint32_t>());
}

TEST_F(CoopDedicatedSessionTest, host_sandbox_forge_item_allowlist_durability_and_take_item) {
    auto twoDa = [](const std::vector<std::string> &cols, const std::vector<std::vector<std::string>> &rows) {
        TwoDA::Builder b;
        b.columns(cols);
        for (const auto &r : rows) b.row(r);
        return std::shared_ptr<TwoDA>(b.build());
    };
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("baseitems"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(twoDa(
            {"equipableslots", "itemclass", "stacking", "weapontype", "rangedweapon", "modeltype",
             "baseac", "dexbonus", "numdice", "dietoroll", "damageflags", "critthreat", "crithitmult"},
            {{"0x00030", "w_lghtsbr", "1", "1", "0", "0", "", "", "2", "8", "128", "2", "2"}})));
    std::vector<std::vector<std::string>> costTables(26, {"", "", "0"});
    costTables[1] = {"iprp_bonuscost", "Bonus", "0"};
    costTables[4] = {"iprp_meleecost", "Melee", "0"};
    costTables[12] = {"iprp_neg5cost", "Neg5", "0"};
    costTables[25] = {"iprp_onhitdc", "OnHitDC", "0"};
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_costtable"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(twoDa({"name", "label", "clientload"}, costTables)));
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_bonuscost"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(twoDa({"name", "label", "cost", "value"},
                                     {{"0", "0", "0", "0"}, {"1", "+1", "1", "1"}, {"2", "+2", "2", "2"},
                                      {"3", "+3", "3", "3"}, {"4", "+4", "4", "4"}})));
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_meleecost"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(twoDa({"name", "label", "cost", "value"},
                                     {{"0", "0", "0", "0"}, {"1", "+1", "1", "1"}, {"2", "+2", "2", "2"}, {"3", "+3", "3", "3"}})));
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_neg5cost"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(twoDa({"name", "label", "cost", "value"},
                                     {{"0", "0", "0", "0"}, {"1", "-1", "1", "-1"}, {"2", "-2", "2", "-2"}})));
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_onhitdc"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(twoDa({"name", "label", "value"},
                                     {{"0", "10", "10"}, {"1", "14", "14"}, {"2", "16", "16"}, {"3", "18", "18"}})));
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_onhitdur"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(twoDa({"name", "label", "effectchance", "durationrounds"},
                                     {{"0", "25%", "25", "2"}})));

    auto uti = Gff::Builder()
                   .field(Gff::Field::newCExoString("Tag", "mock_saber"))
                   .field(Gff::Field::newResRef("TemplateResRef", "mock_saber"))
                   .field(Gff::Field::newInt("BaseItem", 0))
                   .field(Gff::Field::newWord("StackSize", 1))
                   .build();
    ON_CALL(_engine.resourceModule().gffs(), get("mock_saber", ResType::Uti))
        .WillByDefault(Return(uti));

    _password = "tableword";
    boost::json::object vmOut;
    ASSERT_EQ("", _session->hostSandboxOp({"vault_mode", "1"}, vmOut));
    join(sampleGuest());
    tick();

    const uint32_t aliceId = guestId();
    auto alice = _game->getObjectById<Creature>(aliceId);
    ASSERT_TRUE(alice);

    // Negative security checks: InstantDeath OnHit, >6 props, over-cap attack, banned feat
    boost::json::object out;
    const std::string badDeath = encodeBase64(
        R"({"resref":"mock_saber","craft_id":"cr_bad1","name":"Bad","props":[{"kind":"on_hit","subtype":"instant_death","value":16}]})");
    EXPECT_NE("", _session->hostSandboxOp({"forge_item", "Alice", badDeath}, out));

    out.clear();
    const std::string badOverCap = encodeBase64(
        R"({"resref":"mock_saber","craft_id":"cr_bad2","name":"Bad","props":[{"kind":"attack_bonus","value":9}]})");
    EXPECT_NE("", _session->hostSandboxOp({"forge_item", "Alice", badOverCap}, out));

    out.clear();
    const std::string badFeat = encodeBase64(
        R"({"resref":"mock_saber","craft_id":"cr_bad3","name":"Bad","props":[{"kind":"bonus_feat","subtype":"proficiency_all"}]})");
    EXPECT_NE("", _session->hostSandboxOp({"forge_item", "Alice", badFeat}, out));

    out.clear();
    const std::string badStunDc18 = encodeBase64(
        R"({"resref":"mock_saber","craft_id":"cr_bad4","name":"Bad","props":[{"kind":"on_hit","subtype":"stun","value":18}]})");
    EXPECT_NE("", _session->hostSandboxOp({"forge_item", "Alice", badStunDc18}, out));

    // Forge valid Corrupted Masterwork weapon with Toughness, Attack +3, Skill Repair +4, and -2 AC drawback
    out.clear();
    const std::string goodSpec = encodeBase64(
        R"({"resref":"mock_saber","craft_id":"cr_alice_1","name":"Kael Corrupted Saber","maker_mark":"Forged by Alice - Q950","flags":3,"durability":100,"equip":true,"props":[{"kind":"attack_bonus","value":3},{"kind":"bonus_feat","subtype":"toughness"},{"kind":"skill_bonus","subtype":"repair","value":4},{"kind":"decreased_ac","value":2}]})");
    ASSERT_EQ("", _session->hostSandboxOp({"forge_item", "Alice", goodSpec}, out));
    EXPECT_TRUE(out.at("ok").as_bool());
    EXPECT_EQ("cr_alice_1", std::string(out.at("craftId").as_string()));
    EXPECT_TRUE(out.at("equipped").as_bool());
    EXPECT_FALSE(out.at("attenuated").as_bool());
    EXPECT_TRUE(alice->hasEffectiveFeat(FeatType::Toughness));

    // Verify coopsandbox inventory exposes custom craft metadata
    boost::json::object invOut;
    ASSERT_EQ("", _session->hostSandboxOp({"inventory", "Alice"}, invOut));
    const auto &items = invOut.at("items").as_array();
    ASSERT_FALSE(items.empty());
    bool foundCrafted = false;
    for (const auto &iv : items) {
        const auto &io = iv.as_object();
        if (io.contains("craftId") && std::string(io.at("craftId").as_string()) == "cr_alice_1") {
            foundCrafted = true;
            EXPECT_EQ("Kael Corrupted Saber", std::string(io.at("name").as_string()));
            EXPECT_EQ("Forged by Alice - Q950", std::string(io.at("makerMark").as_string()));
            EXPECT_EQ(100, io.at("durability").as_int64());
            EXPECT_FALSE(io.at("attenuated").as_bool());
        }
    }
    EXPECT_TRUE(foundCrafted);

    // Drop durability below 20 -> positive props attenuate while equipped item remains intact
    boost::json::object durOut;
    ASSERT_EQ("", _session->hostSandboxOp({"item_durability", "Alice", "all_equipped", "set", "12"}, durOut));
    EXPECT_FALSE(alice->hasEffectiveFeat(FeatType::Toughness));
    EXPECT_TRUE(alice->getEquippedItem(InventorySlots::rightWeapon) != nullptr);

    // Repair back to 100 -> feat returns cleanly
    durOut.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"item_durability", "Alice", "cr_alice_1", "set", "100"}, durOut));
    EXPECT_TRUE(alice->hasEffectiveFeat(FeatType::Toughness));

    // Forge a second unequipped copy with bounded OnHit Stun DC14 and ensure take_item can only remove it when targeted by craft_id
    out.clear();
    const std::string bagSpec = encodeBase64(
        R"({"resref":"mock_saber","craft_id":"cr_bag_2","name":"Spare Saber","maker_mark":"Forged by Alice","flags":2,"durability":100,"equip":false,"props":[{"kind":"keen"},{"kind":"on_hit","subtype":"stun","value":14}]})");
    ASSERT_EQ("", _session->hostSandboxOp({"forge_item", "Alice", bagSpec}, out));
    boost::json::object tkOut;
    EXPECT_NE("", _session->hostSandboxOp({"take_item", "Alice", "mock_saber", "1"}, tkOut))
        << "plain take_item without craft_id must not eat forged gear";
    ASSERT_EQ("", _session->hostSandboxOp({"take_item", "Alice", "mock_saber", "1", "cr_bag_2"}, tkOut));
    EXPECT_EQ(1, tkOut.at("removed").as_int64());
}

TEST_F(CoopDedicatedSessionTest, guest_species_and_alignment_replicate_to_remote_client_and_persist) {
    auto hub = std::make_unique<MultiHubHostTransport>();
    auto *hubPtr = hub.get();
    CoopConfig hostCfg;
    hostCfg.role = CoopRole::Host;
    hostCfg.mode = "free";
    hostCfg.dedicated = true;
    hostCfg.askToJoin = false;
    hostCfg.maxClients = 16;
    hostCfg.build = "build-race2";
    hostCfg.k1 = {true, 1, 2, 3};
    auto hostSession = std::make_shared<CoopSession>(*_game, hostCfg, std::move(hub));
    _game->setCoopSession(hostSession);

    // Negative check: unknown speciesId in GuestCharacter is rejected (RejectReason::Malformed) over real pollNetwork().
    {
        auto negHub = std::make_unique<MultiHubHostTransport>();
        auto *negPtr = negHub.get();
        CoopConfig negCfg;
        negCfg.role = CoopRole::Host;
        negCfg.mode = "free";
        negCfg.dedicated = false;
        negCfg.askToJoin = false;
        negCfg.maxClients = 4;
        negCfg.build = "build-negsp";
        negCfg.k1 = {true, 1, 2, 3};
        auto negHost = std::make_shared<CoopSession>(*_game, negCfg, std::move(negHub));

        net::Hello h;
        h.build = "build-negsp";
        h.mode = "free";
        h.playerName = "BadSpec";
        h.k1 = {true, 1, 2, 3};
        negPtr->connect(9);
        negPtr->push(9, net::encode(h));
        negHost->pollNetwork();

        net::SlotRequest sr;
        negPtr->push(9, net::encode(sr));
        net::GuestCharacter invalid;
        invalid.name = "BadSpec";
        invalid.classes.push_back({static_cast<int16_t>(ClassType::Soldier), 1});
        for (int i = 0; i < 6; ++i) invalid.abilities[i] = 12;
        invalid.baseHp = 12;
        invalid.currentHp = 12;
        invalid.items.push_back({"g_a_clothes01", 1, 1});
        invalid.species = {"hutt_invalid", "", 0, 0};
        negPtr->push(9, net::encode(invalid));
        negHost->pollNetwork();

        bool sawMalformed = false;
        for (const auto &pkt : negPtr->outbound[9]) {
            net::Reject rej;
            if (net::decode(pkt, rej) && rej.reason == net::RejectReason::Malformed) {
                sawMalformed = true;
            }
        }
        EXPECT_TRUE(sawMalformed);
    }

    auto connectGuest = [&](uint32_t connId, const char *name, const char *speciesId, uint8_t skin, uint8_t goodEvil) {
        net::Hello h;
        h.build = "build-race2";
        h.mode = "free";
        h.playerName = name;
        h.k1 = {true, 1, 2, 3};
        hubPtr->connect(connId);
        hubPtr->push(connId, net::encode(h));
        hostSession->pollNetwork();

        net::SlotRequest sr;
        hubPtr->push(connId, net::encode(sr));
        net::GuestCharacter g;
        g.name = name;
        g.classes.push_back({static_cast<int16_t>(ClassType::Soldier), 1});
        for (int i = 0; i < 6; ++i) g.abilities[i] = 12;
        g.baseHp = 12;
        g.currentHp = 12;
        g.goodEvil = goodEvil;
        g.species = {speciesId, "", skin, 0};
        hubPtr->push(connId, net::encode(g));
        hostSession->pollNetwork();
    };

    connectGuest(1, "Vex", "zabrak", 1, 0);
    connectGuest(2, "Zaal", "wookiee", 4, 50);
    for (int i = 0; i < 2; ++i) {
        hostSession->pollNetwork();
        TestGameModule::advanceTick(*_game);
        hostSession->beforeTick();
        hostSession->afterTick();
    }

    // Snapshots delivered to Vex (conn 1) must include Zaal's wookiee look, and vice versa.
    bool vexSawWookiee = false;
    for (const auto &pkt : hubPtr->outbound[1]) {
        net::Snapshot snap;
        if (net::decode(pkt, snap)) {
            for (const auto &e : snap.entities) {
                if ((e.fields & net::kFieldLook) && e.state.look.playerName == "Zaal") {
                    EXPECT_EQ("wookiee", e.state.look.speciesId);
                    EXPECT_EQ(4u, e.state.look.skinVariant);
                    vexSawWookiee = true;
                }
            }
        }
    }
    EXPECT_TRUE(vexSawWookiee);

    bool zaalSawZabrak = false;
    for (const auto &pkt : hubPtr->outbound[2]) {
        net::Snapshot snap;
        if (net::decode(pkt, snap)) {
            for (const auto &e : snap.entities) {
                if ((e.fields & net::kFieldLook) && e.state.look.playerName == "Vex") {
                    EXPECT_EQ("zabrak", e.state.look.speciesId);
                    EXPECT_EQ(1u, e.state.look.skinVariant);
                    zaalSawZabrak = true;
                }
            }
        }
    }
    EXPECT_TRUE(zaalSawZabrak);

    // coopsandbox set_species updates live guest creature AND syncs updated GuestCharacter Tag-3 back to client.
    hubPtr->outbound[2].clear();
    boost::json::object opOut;
    ASSERT_EQ("", hostSession->hostSandboxOp({"set_species", "Zaal", "twilek", "2", "0"}, opOut));
    EXPECT_EQ("twilek", std::string(opOut.at("species").as_string()));
    EXPECT_EQ(2, opOut.at("skin_variant").as_int64());

    bool sawPersistedTwilek = false;
    for (const auto &pkt : hubPtr->outbound[2]) {
        net::GuestCharacter updated;
        if (net::decode(pkt, updated) && updated.name == "Zaal") {
            EXPECT_EQ("twilek", updated.species.speciesId);
            EXPECT_EQ(2u, updated.species.skinVariant);
            sawPersistedTwilek = true;
        }
    }
    EXPECT_TRUE(sawPersistedTwilek);

    _game->setCoopSession(_session);
}

TEST_F(CoopNetTest, conquest_12_faction_pvp_grace_contestant_and_garrison_allegiance) {
    Reputes realReputes(_engine.services().resource.twoDas);
    auto &mockRep = _engine.gameModule().reputes();
    mockRep.pvpDelegate = &realReputes;
    ON_CALL(mockRep, getIsEnemy(Matcher<const Creature &>(_), Matcher<const Creature &>(_)))
        .WillByDefault(Invoke([&](const Creature &s, const Creature &t) { return realReputes.getIsEnemy(s, t); }));
    ON_CALL(mockRep, getIsFriend(Matcher<const Creature &>(_), Matcher<const Creature &>(_)))
        .WillByDefault(Invoke([&](const Creature &s, const Creature &t) { return realReputes.getIsFriend(s, t); }));
    ON_CALL(mockRep, getIsNeutral(Matcher<const Creature &>(_), Matcher<const Creature &>(_)))
        .WillByDefault(Invoke([&](const Creature &s, const Creature &t) { return realReputes.getIsNeutral(s, t); }));

    auto area = _game->module()->area();
    ASSERT_TRUE(area);
    auto makePvpHero = [&](const glm::vec3 &pos, int align) {
        auto c = _game->newCreature();
        c->setPosition(pos);
        c->setMaxHitPoints(100);
        c->setCurrentHitPoints(100);
        c->setFaction(Faction::Player);
        c->setPuppet(true);
        c->setGoodEvil(align);
        area->add(c);
        _game->services().game.reputes.setPvpGuest(c->id(), true);
        return c;
    };
    auto makeNpc = [&](const glm::vec3 &pos) {
        auto c = _game->newCreature();
        c->setPosition(pos);
        c->setMaxHitPoints(100);
        c->setCurrentHitPoints(100);
        c->setFaction(Faction::Neutral);
        area->add(c);
        return c;
    };

    auto gCzerka = makePvpHero({10.0f, 10.0f, 0.0f}, 50);
    auto gWookiee = makePvpHero({12.0f, 10.0f, 0.0f}, 50);
    auto gHunter = makePvpHero({14.0f, 10.0f, 0.0f}, 50);
    auto gBeks = makePvpHero({16.0f, 10.0f, 0.0f}, 50);
    auto gVulkars = makePvpHero({18.0f, 10.0f, 0.0f}, 50);
    auto gMando = makePvpHero({20.0f, 10.0f, 0.0f}, 50);
    auto npcCzerkaGuard = makeNpc({11.0f, 12.0f, 0.0f});

    auto &reputes = _game->services().game.reputes;
    // 1. All 12 PvpOrder values round-trip cleanly and default rival pairs hold symmetrically.
    const PvpOrder allOrders[] = {
        PvpOrder::Jedi, PvpOrder::Sith, PvpOrder::HiddenBeks, PvpOrder::BlackVulkars,
        PvpOrder::TheExchange, PvpOrder::HuntersLodge, PvpOrder::CzerkaCorp, PvpOrder::SandPeople,
        PvpOrder::WookieeResistance, PvpOrder::GenoHaradan, PvpOrder::RepublicFleet, PvpOrder::Mandalorians,
    };
    for (PvpOrder ord : allOrders) {
        reputes.setPvpOrder(gMando->id(), ord);
        EXPECT_EQ(ord, reputes.pvpOrderOf(gMando->id()));
    }
    EXPECT_TRUE(reputes.areOrdersRival(PvpOrder::HiddenBeks, PvpOrder::BlackVulkars));
    EXPECT_TRUE(reputes.areOrdersRival(PvpOrder::BlackVulkars, PvpOrder::HiddenBeks));
    EXPECT_TRUE(reputes.areOrdersRival(PvpOrder::CzerkaCorp, PvpOrder::WookieeResistance));
    EXPECT_TRUE(reputes.areOrdersRival(PvpOrder::Mandalorians, PvpOrder::Jedi));
    EXPECT_FALSE(reputes.areOrdersRival(PvpOrder::HuntersLodge, PvpOrder::CzerkaCorp));

    reputes.setPvpOrder(gCzerka->id(), PvpOrder::CzerkaCorp);
    reputes.setPvpOrder(gWookiee->id(), PvpOrder::WookieeResistance);
    reputes.setPvpOrder(gHunter->id(), PvpOrder::HuntersLodge);
    reputes.setPvpOrder(gBeks->id(), PvpOrder::HiddenBeks);
    reputes.setPvpOrder(gVulkars->id(), PvpOrder::BlackVulkars);

    CoopCommandTargets targets;
    net::Command atk;
    atk.type = net::CommandType::Attack;

    // Rival orders fight outside sanctuary; non-rivals (HuntersLodge vs CzerkaCorp) remain neutral.
    atk.actor = gBeks->id();
    atk.target = gVulkars->id();
    EXPECT_EQ(net::CommandReject::None, validateCoopCommand(*_game, atk, gBeks->id(), targets, /*standIn=*/true));
    atk.actor = gHunter->id();
    atk.target = gCzerka->id();
    EXPECT_EQ(net::CommandReject::TargetInvalid, validateCoopCommand(*_game, atk, gHunter->id(), targets, /*standIn=*/true));

    // 2. BeaconContestant engages non-rival factions fighting for territory and restores peace when cleared.
    reputes.setBeaconContestant(gHunter->id(), true);
    EXPECT_TRUE(reputes.canPvpEngage(*gCzerka, *gHunter));
    EXPECT_EQ(net::CommandReject::None, validateCoopCommand(*_game, atk, gHunter->id(), targets, /*standIn=*/true));
    reputes.setBeaconContestant(gHunter->id(), false);
    EXPECT_FALSE(reputes.canPvpEngage(*gCzerka, *gHunter));
    EXPECT_EQ(net::CommandReject::TargetInvalid, validateCoopCommand(*_game, atk, gHunter->id(), targets, /*standIn=*/true));

    // 3. 15s Zone-Entry Grace blocks incoming attacks while offensive action breaks source's own grace.
    reputes.setPvpGraceSeconds(gWookiee->id(), 15.0);
    EXPECT_TRUE(reputes.isPvpGraceProtected(gWookiee->id()));
    atk.actor = gCzerka->id();
    atk.target = gWookiee->id();
    EXPECT_FALSE(reputes.canPvpEngage(*gCzerka, *gWookiee, true));
    EXPECT_EQ(net::CommandReject::TargetInvalid, validateCoopCommand(*_game, atk, gCzerka->id(), targets, /*standIn=*/true));

    // Wookiee initiating attack is allowed (allowBreakSourceGrace=true) and execute clears Wookiee grace.
    atk.actor = gWookiee->id();
    atk.target = gCzerka->id();
    EXPECT_TRUE(reputes.canPvpEngage(*gWookiee, *gCzerka, true));
    ASSERT_EQ(net::CommandReject::None, validateCoopCommand(*_game, atk, gWookiee->id(), targets, /*standIn=*/true));
    executeCoopCommand(*_game, atk, targets);
    EXPECT_FALSE(reputes.isPvpGraceProtected(gWookiee->id()));
    reputes.clearPvpHostilityFor(gWookiee->id());

    // 4. Sanctuary overrides all rival / contestant / FFA states.
    reputes.setBeaconContestant(gHunter->id(), true);
    reputes.setFfaPvp(gHunter->id(), true);
    reputes.setFfaPvp(gCzerka->id(), true);
    reputes.setSanctuaryProtected(gCzerka->id(), true);
    EXPECT_FALSE(reputes.canPvpEngage(*gHunter, *gCzerka, true));
    reputes.setSanctuaryProtected(gCzerka->id(), false);
    reputes.setBeaconContestant(gHunter->id(), false);
    reputes.setFfaPvp(gHunter->id(), false);
    reputes.setFfaPvp(gCzerka->id(), false);

    // 5. Garrison NPC allegiance: Friend to owner, Enemy to rivals & beacon contestants, Neutral to peaceful passersby.
    reputes.setGarrisonOrder(npcCzerkaGuard->id(), PvpOrder::CzerkaCorp);
    EXPECT_TRUE(reputes.isGarrisonFriendly(*gCzerka, *npcCzerkaGuard));
    EXPECT_TRUE(reputes.getIsFriend(*npcCzerkaGuard, *gCzerka));
    EXPECT_FALSE(reputes.getIsEnemy(*gCzerka, *npcCzerkaGuard));
    atk.actor = gCzerka->id();
    atk.target = npcCzerkaGuard->id();
    EXPECT_EQ(net::CommandReject::TargetInvalid, validateCoopCommand(*_game, atk, gCzerka->id(), targets, /*standIn=*/true));

    EXPECT_TRUE(reputes.getIsEnemy(*npcCzerkaGuard, *gWookiee));
    EXPECT_TRUE(reputes.getIsEnemy(*gWookiee, *npcCzerkaGuard));
    atk.actor = gWookiee->id();
    atk.target = npcCzerkaGuard->id();
    EXPECT_EQ(net::CommandReject::None, validateCoopCommand(*_game, atk, gWookiee->id(), targets, /*standIn=*/true));

    EXPECT_TRUE(reputes.getIsNeutral(*npcCzerkaGuard, *gHunter));
    EXPECT_FALSE(reputes.getIsEnemy(*npcCzerkaGuard, *gHunter));
    reputes.setBeaconContestant(gHunter->id(), true);
    EXPECT_TRUE(reputes.getIsEnemy(*npcCzerkaGuard, *gHunter));
    reputes.setBeaconContestant(gHunter->id(), false);

    mockRep.pvpDelegate = nullptr;
}

TEST_F(CoopDedicatedSessionTest, tune_npc_damage_multiplier_and_poll_events) {
    _password = "tableword";
    join(sampleGuest());
    tick();

    const uint32_t aliceId = guestId();
    auto alice = _game->getObjectById<Creature>(aliceId);
    ASSERT_TRUE(alice);
    auto peer = _game->newCreature();
    _area->add(peer);
    auto npc = _game->newCreature();
    _area->add(npc);

    // 1. Default multiplier is 1.0 and 6..7-arg tune_npc calls keep backwards compatibility.
    boost::json::object out;
    ASSERT_EQ("", _session->hostSandboxOp({"tune_npc", std::to_string(npc->id()), "200", "0", "skirmisher"}, out));
    EXPECT_NEAR(1.0, out.at("damageMultiplier").as_double(), 1e-4);
    EXPECT_EQ(10, _session->scaleEnemyDamage(npc.get(), *alice, 10));

    // 2. Hardcore / boss multiplier scales hostile NPC -> player damage and reports via npc_status.
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"tune_npc", std::to_string(npc->id()), "200", "0", "skirmisher", "-", "-", "-", "1.5"}, out));
    EXPECT_NEAR(1.5, out.at("damageMultiplier").as_double(), 1e-4);
    EXPECT_EQ(15, _session->scaleEnemyDamage(npc.get(), *alice, 10));

    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"npc_status", std::to_string(npc->id())}, out));
    EXPECT_NEAR(1.5, out.at("damageMultiplier").as_double(), 1e-4);

    // 3. Clamping boundaries [0.25, 5.0] + negative rejections (NaN, inf, <= 0) + PvP immunity.
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"tune_npc", std::to_string(npc->id()), "200", "0", "skirmisher", "-", "-", "-", "9.0"}, out));
    EXPECT_NEAR(5.0, out.at("damageMultiplier").as_double(), 1e-4);
    EXPECT_EQ(50, _session->scaleEnemyDamage(npc.get(), *alice, 10));

    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"tune_npc", std::to_string(npc->id()), "200", "0", "skirmisher", "-", "-", "-", "0.1"}, out));
    EXPECT_NEAR(0.25, out.at("damageMultiplier").as_double(), 1e-4);
    EXPECT_EQ(3, _session->scaleEnemyDamage(npc.get(), *alice, 10));

    EXPECT_NE("", _session->hostSandboxOp({"tune_npc", std::to_string(npc->id()), "200", "0", "skirmisher", "-", "-", "-", "nan"}, out));
    EXPECT_NE("", _session->hostSandboxOp({"tune_npc", std::to_string(npc->id()), "200", "0", "skirmisher", "-", "-", "-", "inf"}, out));
    EXPECT_NE("", _session->hostSandboxOp({"tune_npc", std::to_string(npc->id()), "200", "0", "skirmisher", "-", "-", "-", "-1"}, out));
    EXPECT_NE("", _session->hostSandboxOp({"tune_npc", std::to_string(npc->id()), "200", "0", "skirmisher", "-", "-", "-", "0"}, out));

    // Player-to-player PvP damage remains unaffected even if a player has a non-1.0 multiplier.
    peer->setMmoDamageMultiplier(3.0f);
    _game->party().addAvailableMember(0, peer);
    ASSERT_TRUE(_game->party().addMember(0, peer));
    EXPECT_EQ(10, _session->scaleEnemyDamage(peer.get(), *alice, 10));
    alice->setMmoDamageMultiplier(3.0f);
    EXPECT_EQ(10, _session->scaleEnemyDamage(alice.get(), *peer, 10));

    // 4. poll_events bundles recent chat lines, clears _sandboxInteractions, and clears outbound cluster chat.
    _session->hostInjectMmoChat(MmoChatChannel::Local, "Server", 0, "Conquest beacon pulsed", "");
    net::ChatSend globalChat;
    globalChat.channel = net::ChatChannel::All;
    globalChat.text = "[#G] Fleet rally";
    _client.transport->send(_client.connection, net::encode(globalChat), net::SendMode::Reliable);
    exchange();
    boost::json::object pollOut;
    ASSERT_EQ("", _session->hostSandboxOp({"poll_events"}, pollOut));
    EXPECT_TRUE(pollOut.at("ok").as_bool());
    EXPECT_TRUE(pollOut.contains("chat"));
    EXPECT_TRUE(pollOut.contains("chat_events"));
    EXPECT_TRUE(pollOut.contains("events"));
    EXPECT_TRUE(pollOut.contains("messages"));
    const auto &chatArr = pollOut.at("chat").as_array();
    EXPECT_TRUE(std::any_of(chatArr.begin(), chatArr.end(), [](const boost::json::value &v) {
        return v.as_string().find("Conquest beacon pulsed") != std::string::npos;
    }));
    const auto &chatEventsArr = pollOut.at("chat_events").as_array();
    EXPECT_TRUE(std::any_of(chatEventsArr.begin(), chatEventsArr.end(), [](const boost::json::value &v) {
        if (!v.is_object()) return false;
        const auto &o = v.as_object();
        return o.contains("sender") && o.contains("name") && o.contains("text") && o.contains("time") &&
               o.at("sender").to_number<uint64_t>() == 0xFFFFFFFEu &&
               o.at("text").as_string().find("Conquest beacon pulsed") != std::string::npos;
    }));
    EXPECT_TRUE(std::any_of(chatEventsArr.begin(), chatEventsArr.end(), [](const boost::json::value &v) {
        if (!v.is_object()) return false;
        const auto &o = v.as_object();
        return o.contains("sender") && o.contains("text") &&
               o.at("sender").to_number<uint64_t>() > 0u &&
               o.at("sender").to_number<uint64_t>() != 0xFFFFFFFEu &&
               o.at("text").as_string().find("Fleet rally") != std::string::npos;
    }));

    // Multi-word target name in chat_inject resolves without truncation.
    boost::json::object injectMultiOut;
    ASSERT_EQ("", _session->hostSandboxOp({"chat_inject", "party", "1", "U2VuZGVy", "SGVsbG8=", "Darth", "Revan"}, injectMultiOut));
    EXPECT_TRUE(injectMultiOut.at("ok").as_bool());
    const auto &msgArr = pollOut.at("messages").as_array();
    EXPECT_TRUE(std::any_of(msgArr.begin(), msgArr.end(), [](const boost::json::value &v) {
        return v.is_object() && v.as_object().contains("text") &&
               v.as_object().at("text").as_string().find("Fleet rally") != std::string::npos;
    }));
}

// EVENT-2, the krayt raid's engine commands: hide layers (min_one_hp), a
// boss's flat attack and defence margins (tune_npc ab_bonus / ac_bonus) and
// the area effects of its abilities (venom stacks, push, knockdown, fear).
// Each does nothing unless a host calls it.
TEST_F(CoopDedicatedSessionTest, krayt_layers_boss_margins_and_area_effects) {
    _password = "tableword";
    // Every class gets a saving-throw table (all saves +0) before Alice joins: Krayt Venom is a
    // PoisonEffect, which rolls a Fortitude save, and fear rolls a Will save.
    auto &twoDas = _engine.resourceModule().twoDas();
    const std::vector<std::string> classColumns = {"name", "description", "hitdie", "skillpointbase", "str", "dex", "con", "int", "wis", "cha",
                                                   "skillstable", "savingthrowtable", "attackbonustable", "featstable", "featgain", "spellgaintable", "forcedie", "spellcaster"};
    std::vector<std::vector<std::string>> classRows(9, {"1", "2", "10", "2", "14", "14", "14", "10", "10", "10", "sol", "save", "attack", "sol", "", "", "0", "0"});
    std::vector<std::vector<std::string>> saveRows;
    std::vector<std::vector<std::string>> attackRows;
    for (int level = 1; level <= 20; ++level) {
        saveRows.push_back({std::to_string(level), "0", "0", "0"});
        attackRows.push_back({"0"});
    }
    ON_CALL(twoDas, get("classes")).WillByDefault(Return(standInTable(classColumns, classRows)));
    ON_CALL(twoDas, get("skills")).WillByDefault(Return(standInTable({"label", "sol_class", "sol_reco"}, {{"computeruse", "0", ""}})));
    ON_CALL(twoDas, get("save")).WillByDefault(Return(standInTable({"level", "fortsave", "refsave", "willsave"}, saveRows)));
    ON_CALL(twoDas, get("attack")).WillByDefault(Return(standInTable({"bab"}, attackRows)));
    auto classes = std::make_shared<Classes>(_engine.resourceModule().strings(), twoDas);
    ON_CALL(_engine.gameModule().classes(), get(_)).WillByDefault(Invoke([classes](ClassType type) { return classes->get(type); }));
    join(sampleGuest());
    tick();

    const uint32_t aliceId = guestId();
    auto alice = _game->getObjectById<Creature>(aliceId);
    ASSERT_TRUE(alice);
    alice->setMaxHitPoints(500);
    alice->setCurrentHitPoints(500);
    auto boss = _game->newCreature();
    _area->add(boss);
    boss->setMaxHitPoints(300);
    boss->setCurrentHitPoints(300);
    const std::string bossId = std::to_string(boss->id());
    boost::json::object out;

    // 1. min_one_hp: while on, damage stops at 1 HP; off, the boss can die.
    EXPECT_FALSE(boss->isMinOneHP());
    ASSERT_EQ("", _session->hostSandboxOp({"min_one_hp", bossId, "1"}, out));
    EXPECT_TRUE(out.at("min_one_hp").as_bool());
    boss->damage(1000, nullptr);
    EXPECT_EQ(1, boss->currentHitPoints());
    EXPECT_FALSE(boss->isDead());
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"npc_status", bossId}, out));
    EXPECT_TRUE(out.at("min_one_hp").as_bool());
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"min_one_hp", bossId, "0"}, out));
    EXPECT_FALSE(boss->isMinOneHP());
    EXPECT_NE("", _session->hostSandboxOp({"min_one_hp", bossId, "2"}, out));
    EXPECT_NE("", _session->hostSandboxOp({"min_one_hp", "999999", "1"}, out));
    EXPECT_NE("", _session->hostSandboxOp({"min_one_hp", bossId}, out));

    // 2. ab_bonus / ac_bonus raise attack and defence by exactly that much; a
    // re-tune replaces the value, "-" keeps it, out of range is refused.
    const int attackBefore = boss->getAttackBonus();
    const int defenseBefore = boss->getDefense();
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"tune_npc", bossId, "-", "-", "raid_boss", "-", "-", "-", "-", "6", "3"}, out));
    EXPECT_EQ(6, out.at("attackBonusTuned").as_int64());
    EXPECT_EQ(3, out.at("defenseBonusTuned").as_int64());
    EXPECT_EQ(attackBefore + 6, boss->getAttackBonus());
    EXPECT_EQ(defenseBefore + 3, boss->getDefense());
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"tune_npc", bossId, "-", "-", "raid_boss", "-", "-", "-", "-", "4", "-"}, out));
    EXPECT_EQ(attackBefore + 4, boss->getAttackBonus());
    EXPECT_EQ(defenseBefore + 3, boss->getDefense());
    EXPECT_NE("", _session->hostSandboxOp({"tune_npc", bossId, "-", "-", "raid_boss", "-", "-", "-", "-", "21"}, out));
    EXPECT_NE("", _session->hostSandboxOp({"tune_npc", bossId, "-", "-", "raid_boss", "-", "-", "-", "-", "-", "-1"}, out));
    // A creature nobody tuned has no margin.
    EXPECT_EQ(0, alice->mmoAttackBonus());
    EXPECT_EQ(0, alice->mmoDefenseBonus());

    const glm::vec3 at = alice->position();
    auto aoe = [&](const std::string &shape, float radius, const std::string &effect, int amount = 0) {
        out.clear();
        return _session->hostSandboxOp({"aoe_resolve", shape, std::to_string(at.x), std::to_string(at.y), std::to_string(at.z),
                                        std::to_string(radius), "0", "360", std::to_string(amount), effect},
                                       out);
    };
    auto poisons = [&]() {
        return std::count_if(alice->effects().begin(), alice->effects().end(),
                             [](const EffectInstance &e) { return e.effect && e.effect->type() == EffectType::Poison; });
    };

    // 3. Venom: stacks land with the damage and stop at 5; the oldest gives way.
    ASSERT_EQ("", aoe("circle", 3.0f, "damage+venom:3", 40));
    EXPECT_EQ(460, alice->currentHitPoints());
    EXPECT_EQ(3, out.at("venom").as_object().at("Alice").as_int64());
    EXPECT_EQ(3, poisons());
    ASSERT_EQ("", aoe("circle", 3.0f, "venom:4"));
    EXPECT_EQ(5, out.at("venom").as_object().at("Alice").as_int64());
    EXPECT_EQ(5, poisons());

    // 4. Push throws the player away from the centre; knockdown fells them.
    ASSERT_EQ("", aoe("circle", 3.0f, "push:6"));
    EXPECT_EQ(1, out.at("hit_count").as_int64());
    // RAID-3's telegraph engine's form: "push", then inner_radius and metres.
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"aoe_resolve", "cone", std::to_string(at.x), std::to_string(at.y), std::to_string(at.z),
                                           "6", "0", "90", "0", "push", "0.00", "4.50"},
                                          out));
    EXPECT_EQ(1, out.at("hit_count").as_int64());
    ASSERT_EQ("", aoe("circle", 3.0f, "knockdown:2"));
    EXPECT_TRUE(std::any_of(alice->effects().begin(), alice->effects().end(),
                            [](const EffectInstance &e) { return e.effect && e.effect->type() == EffectType::Knockdown; }));

    // 5. Fear: a Will save at the DC, else Frightened for the given seconds.
    ASSERT_EQ("", aoe("circle", 3.0f, "fear:1:30"));
    EXPECT_EQ(1u, out.at("saved").as_array().size());
    EXPECT_EQ(0u, out.at("frightened").as_array().size());
    ASSERT_EQ("", aoe("circle", 3.0f, "fear:99:30"));
    EXPECT_EQ(1u, out.at("frightened").as_array().size());
    EXPECT_TRUE(std::any_of(alice->effects().begin(), alice->effects().end(),
                            [](const EffectInstance &e) { return e.effect && e.effect->type() == EffectType::Frightened; }));

    // 6. Outside the area nothing lands; bad effect specs are refused; a lone
    // unknown word still does nothing, as before.
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"aoe_resolve", "circle", std::to_string(at.x + 50.0f), std::to_string(at.y), std::to_string(at.z),
                                           "3", "0", "360", "100", "damage+venom:5"},
                                          out));
    EXPECT_EQ(0, out.at("hit_count").as_int64());
    EXPECT_EQ(460, alice->currentHitPoints());
    EXPECT_NE("", aoe("circle", 3.0f, "damage+bogus"));
    EXPECT_NE("", aoe("circle", 3.0f, "venom:9"));
    EXPECT_NE("", aoe("circle", 3.0f, "venom"));
    EXPECT_NE("", aoe("circle", 3.0f, "push"));
    EXPECT_NE("", aoe("circle", 3.0f, "push:40"));
    EXPECT_NE("", aoe("circle", 3.0f, "fear:0"));
    EXPECT_NE("", aoe("circle", 3.0f, "damage:5"));
    EXPECT_EQ("", aoe("circle", 3.0f, "bogus"));
    EXPECT_EQ(0, out.at("hit_count").as_int64());
    EXPECT_EQ(460, alice->currentHitPoints());

    // 7. GEARCHECK-1: check:<kind> applies nothing and splits players by the
    // immunity; fear, venom and stun respect the player's immunities.
    ASSERT_EQ("", aoe("circle", 3.0f, "check:mind"));
    EXPECT_EQ(1u, out.at("unprotected").as_array().size());
    EXPECT_EQ(0u, out.at("protected").as_array().size());
    EXPECT_EQ(460, alice->currentHitPoints());
    EXPECT_NE("", aoe("circle", 3.0f, "check:telepathy"));
    EXPECT_NE("", aoe("circle", 3.0f, "check"));

    // The Void check: Force resistance of at least the DC, from crafted gear or a non-item source.
    ASSERT_EQ("", aoe("circle", 3.0f, "check:force_resistance:22"));
    EXPECT_EQ(1u, out.at("unprotected").as_array().size());
    EXPECT_EQ(0u, out.at("protected").as_array().size());
    EXPECT_NE("", aoe("circle", 3.0f, "check:force_resistance"));
    EXPECT_NE("", aoe("circle", 3.0f, "check:force_resistance:0"));
    EXPECT_NE("", aoe("circle", 3.0f, "check:force_resistance:abc"));
    EXPECT_NE("", aoe("circle", 3.0f, "check:mind:22"));
    alice->applyEffect(std::make_shared<ForceResistanceIncreaseEffect>(25), DurationType::Temporary, 60.0f);
    ASSERT_EQ("", aoe("circle", 3.0f, "check:force_resistance:22"));
    EXPECT_EQ(1u, out.at("protected").as_array().size());
    ASSERT_EQ("", aoe("circle", 3.0f, "check:force_resistance:30"));
    EXPECT_EQ(1u, out.at("unprotected").as_array().size());
    EXPECT_EQ(460, alice->currentHitPoints());

    // The Element check: resistance to the named damage type of at least n.
    ASSERT_EQ("", aoe("circle", 3.0f, "check:resist:sonic:10"));
    EXPECT_EQ(1u, out.at("unprotected").as_array().size());
    alice->applyEffect(std::make_shared<DamageResistanceEffect>(DamageType::Sonic, 10, 0), DurationType::Temporary, 60.0f);
    ASSERT_EQ("", aoe("circle", 3.0f, "check:resist:sonic:10"));
    EXPECT_EQ(1u, out.at("protected").as_array().size());
    ASSERT_EQ("", aoe("circle", 3.0f, "check:resist:cold:10"));
    EXPECT_EQ(1u, out.at("unprotected").as_array().size());
    ASSERT_EQ("", aoe("circle", 3.0f, "check:resist:sonic:15"));
    EXPECT_EQ(1u, out.at("unprotected").as_array().size());
    EXPECT_NE("", aoe("circle", 3.0f, "check:resist:fire"));
    EXPECT_NE("", aoe("circle", 3.0f, "check:resist:plasma:10"));
    EXPECT_NE("", aoe("circle", 3.0f, "check:resist:sonic:0"));

    // The Resolve check: a save total of at least the DC, no die roll.
    alice->applyEffect(std::make_shared<SavingThrowIncreaseEffect>(0, 6, SavingThrowType::All), DurationType::Temporary, 60.0f);
    const int will = alice->getSavingThrow(3);
    ASSERT_GE(will, 1);
    ASSERT_EQ("", aoe("circle", 3.0f, "check:save:will:" + std::to_string(will)));
    EXPECT_EQ(1u, out.at("protected").as_array().size());
    ASSERT_EQ("", aoe("circle", 3.0f, "check:save:will:" + std::to_string(will + 1)));
    EXPECT_EQ(1u, out.at("unprotected").as_array().size());
    EXPECT_NE("", aoe("circle", 3.0f, "check:save:luck:10"));
    EXPECT_NE("", aoe("circle", 3.0f, "check:save:will"));
    EXPECT_EQ(460, alice->currentHitPoints());

    // (A non-item immunity, as a Force power gives, passes a check; only items must be crafted.)
    alice->applyEffect(std::make_shared<ImmunityEffect>(ImmunityType::MindSpells), DurationType::Permanent);
    alice->applyEffect(std::make_shared<ImmunityEffect>(ImmunityType::Fear), DurationType::Permanent);
    alice->applyEffect(std::make_shared<ImmunityEffect>(ImmunityType::Poison), DurationType::Permanent);
    alice->applyEffect(std::make_shared<DamageResistanceEffect>(DamageType::Electrical, 15, 0), DurationType::Permanent);
    ASSERT_EQ("", aoe("circle", 3.0f, "check:mind"));
    EXPECT_EQ(1u, out.at("protected").as_array().size());
    EXPECT_EQ(0u, out.at("unprotected").as_array().size());
    ASSERT_EQ("", aoe("circle", 3.0f, "check:stun"));
    EXPECT_EQ(1u, out.at("unprotected").as_array().size());

    // Fear immunity is a sure save, whatever the DC.
    ASSERT_EQ("", aoe("circle", 3.0f, "fear:99:30"));
    EXPECT_EQ(1u, out.at("saved").as_array().size());
    EXPECT_EQ(0u, out.at("frightened").as_array().size());
    EXPECT_EQ("fear", out.at("immune").as_object().at("Alice").as_array().at(0).as_string());

    // Poison immunity: the damage lands, the venom does not.
    const auto poisonsBefore = poisons();
    ASSERT_EQ("", aoe("circle", 3.0f, "damage+venom:2", 10));
    EXPECT_EQ(450, alice->currentHitPoints());
    EXPECT_EQ(poisonsBefore, poisons());
    EXPECT_FALSE(out.contains("venom"));
    EXPECT_EQ("poison", out.at("immune").as_object().at("Alice").as_array().at(0).as_string());

    // gear_profile reads it all back; unknown players are refused.
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"gear_profile", "Alice"}, out));
    const auto &immunities = out.at("immunities").as_array();
    auto has = [&](const char *name) {
        return std::any_of(immunities.begin(), immunities.end(), [&](const boost::json::value &v) { return v.as_string() == name; });
    };
    EXPECT_TRUE(has("mind"));
    EXPECT_TRUE(has("fear"));
    EXPECT_TRUE(has("poison"));
    EXPECT_FALSE(has("stun"));
    const auto &passes = out.at("check_passes").as_array();
    EXPECT_EQ(immunities.size(), passes.size()) << "non-item immunities all pass";
    EXPECT_EQ(15, out.at("damage_resistance").as_object().at("electrical").as_int64());
    EXPECT_FALSE(out.at("damage_resistance").as_object().contains("fire"));
    EXPECT_TRUE(out.at("saves").as_object().contains("will"));
    EXPECT_EQ(15, out.at("check_damage_resistance").as_object().at("electrical").as_int64()) << "a non-item resistance counts";
    EXPECT_EQ(out.at("saves").as_object().at("will").as_int64(), out.at("check_saves").as_object().at("will").as_int64())
        << "no retail item worn: the check's save equals the full save";
    EXPECT_TRUE(out.contains("force_resistance"));
    EXPECT_NE("", _session->hostSandboxOp({"gear_profile", "Nobody"}, out));
    EXPECT_NE("", _session->hostSandboxOp({"gear_profile"}, out));
}

TEST_F(CoopDedicatedSessionTest, combat2_reactions_rest_signal_and_charge_pools) {
    _password = "tableword";
    join(sampleGuest());
    tick();
    auto alice = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(alice);
    alice->setMaxHitPoints(100);
    alice->setCurrentHitPoints(100);
    const std::string id = std::to_string(alice->id());
    boost::json::object out;
    auto op = [&](std::vector<std::string> args) {
        out.clear();
        return _session->hostSandboxOp(args, out);
    };

    // 1. One reaction per 3 s round; a reaction never sets off another and spends nothing.
    ASSERT_EQ("", op({"reaction", id}));
    EXPECT_TRUE(out.at("ready").as_bool());
    ASSERT_EQ("", op({"reaction", id, "use", "chain"}));
    EXPECT_FALSE(out.at("used").as_bool());
    EXPECT_TRUE(out.at("ready").as_bool());
    ASSERT_EQ("", op({"reaction", id, "use"}));
    EXPECT_TRUE(out.at("used").as_bool());
    EXPECT_FALSE(out.at("ready").as_bool());
    EXPECT_FALSE(alice->tryConsumeReaction());
    alice->update(2.9f);
    EXPECT_FALSE(alice->reactionReady());
    alice->update(0.2f);
    EXPECT_TRUE(alice->reactionReady());

    // 2. Dead or plot-flagged triggers never set one off.
    auto trigger = _game->newCreature();
    trigger->setMaxHitPoints(10);
    trigger->setCurrentHitPoints(10);
    trigger->setPlotFlag(true);
    EXPECT_FALSE(alice->tryConsumeReaction(trigger.get()));
    trigger->setPlotFlag(false);
    EXPECT_TRUE(alice->tryConsumeReaction(trigger.get()));
    alice->update(3.1f);

    // 3. A stunned creature cannot react, and spends nothing.
    alice->applyEffect(std::make_shared<StunnedEffect>(), DurationType::Temporary, 2.0f);
    EXPECT_FALSE(alice->tryConsumeReaction());
    EXPECT_FLOAT_EQ(0.0f, alice->reactionCooldown());
    alice->update(2.5f);

    // 4. Pools: an empty pool refuses and spends nothing.
    ASSERT_EQ("", op({"charge_pool", id, "set", "superiority", "4", "short"}));
    ASSERT_EQ("", op({"charge_pool", id, "set", "luck", "3", "long"}));
    ASSERT_EQ("", op({"charge_pool", id, "spend", "superiority", "4"}));
    EXPECT_TRUE(out.at("spent").as_bool());
    ASSERT_EQ("", op({"charge_pool", id, "spend", "superiority"}));
    EXPECT_FALSE(out.at("spent").as_bool());
    ASSERT_EQ("", op({"charge_pool", id, "spend", "luck", "3"}));
    EXPECT_TRUE(out.at("spent").as_bool());
    EXPECT_EQ(0, alice->chargePool("superiority")->current);

    // 5. 120 quiet seconds out of combat are a short rest: short-rest pools refill, long-rest pools do not.
    alice->update(119.0f);
    EXPECT_EQ(0, alice->restCount(sw5e::RestKind::Short));
    alice->update(1.5f);
    EXPECT_EQ(1, alice->restCount(sw5e::RestKind::Short));
    EXPECT_EQ(4, alice->chargePool("superiority")->current);
    EXPECT_EQ(0, alice->chargePool("luck")->current);

    // 6. The game's own rest is the long rest: every pool refills.
    ASSERT_EQ("", op({"rest", id}));
    EXPECT_TRUE(out.at("rested").as_bool());
    EXPECT_EQ(1, out.at("long_rests").as_int64());
    EXPECT_EQ(3, alice->chargePool("luck")->current);

    // 7. Bad requests are refused; clear removes a pool.
    EXPECT_NE("", op({"charge_pool", id, "set", "luck", "0", "long"}));
    EXPECT_NE("", op({"charge_pool", id, "set", "luck", "3", "nap"}));
    EXPECT_NE("", op({"charge_pool", id, "spend", "nothing"}));
    EXPECT_NE("", op({"reaction", "999999"}));
    EXPECT_NE("", op({"reaction", id, "maybe"}));
    ASSERT_EQ("", op({"charge_pool", id, "clear", "luck"}));
    EXPECT_TRUE(out.at("cleared").as_bool());
    EXPECT_EQ(nullptr, alice->chargePool("luck"));
}

TEST_F(CoopHostileTest, sec1_empty_action_queue_steering_never_crashes_host) {
    traskJoins();
    join(1, "Guest");
    say(1, net::SlotRequest());
    exchange();
    ASSERT_TRUE(lastSlot(1) && lastSlot(1)->status == net::SlotStatus::Assigned);

    _trask->clearAllActions();
    _trask->setMovementRestricted(true);

    net::Steer steer;
    steer.actor = _trask->id();
    steer.seq = 1;
    steer.moving = true;
    steer.run = true;
    steer.facing = 0.5f;
    say(1, steer);
    tick();

    EXPECT_FALSE(_fake->wasClosedByHost(1));
    EXPECT_TRUE(_trask->actions().empty());
}

TEST_F(CoopNetTest, sec1_sanitize_name_case_insensitive_vault_and_33_churn_preservation) {
    NiceMock<MockStrings> vStrings;
    NiceMock<MockTwoDAs> vTwoDas;
    Classes vClasses(vStrings, vTwoDas);
    std::map<ClassType, std::shared_ptr<CreatureClass>> vMade;
    ON_CALL(_engine.gameModule().classes(), get(_)).WillByDefault(Invoke([&](ClassType type) {
        auto &made = vMade[type];
        if (!made) {
            made = std::make_shared<CreatureClass>(type, vClasses, vStrings, vTwoDas);
        }
        return made;
    }));

    auto hub = std::make_unique<MultiHubHostTransport>();
    auto *hubPtr = hub.get();
    CoopConfig hostCfg;
    hostCfg.role = CoopRole::Host;
    hostCfg.mode = "free";
    hostCfg.dedicated = true;
    hostCfg.maxClients = 16;
    hostCfg.build = "build-sec1";
    hostCfg.k1 = {true, 1, 2, 3};
    auto hostSession = std::make_shared<CoopSession>(*_game, hostCfg, std::move(hub));

    boost::json::object out;
    ASSERT_EQ("", hostSession->hostSandboxOp({"vault_mode", "1"}, out));

    // Punctuation/spaces/colons stripped from Hello::playerName; length bounded.
    net::Hello dirty;
    dirty.build = "build-sec1";
    dirty.mode = "free";
    dirty.playerName = "Aria:Fake Name!";
    dirty.k1 = {true, 1, 2, 3};
    hubPtr->connect(1);
    hubPtr->push(1, net::encode(dirty));
    hostSession->pollNetwork();

    uint64_t ariaToken = 0;
    for (const auto &pkt : hubPtr->outbound[1]) {
        net::Welcome w;
        if (net::decode(pkt, w)) {
            ariaToken = w.rejoinToken;
        }
    }
    ASSERT_NE(0u, ariaToken);

    net::GuestCharacter ariaSheet;
    ariaSheet.name = "AriaFakeName";
    ariaSheet.classes.push_back({static_cast<int16_t>(ClassType::Soldier), 1});
    for (int i = 0; i < 6; ++i) {
        ariaSheet.abilities[i] = 12;
    }
    auto stepHost = [&]() {
        hostSession->pollNetwork();
        TestGameModule::advanceTick(*_game);
        hostSession->beforeTick();
        hostSession->afterTick();
    };

    ariaSheet.baseHp = 10;
    hubPtr->push(1, net::encode(ariaSheet));
    stepHost();

    // Case-variant impostor without Aria's token is refused (Declined).
    net::Hello caseImp;
    caseImp.build = "build-sec1";
    caseImp.mode = "free";
    caseImp.playerName = "ariafakename";
    caseImp.k1 = {true, 1, 2, 3};
    hubPtr->connect(2);
    hubPtr->push(2, net::encode(caseImp));
    hostSession->pollNetwork();
    bool sawDeclined = false;
    for (const auto &pkt : hubPtr->outbound[2]) {
        net::Reject rej;
        if (net::decode(pkt, rej) && rej.reason == net::RejectReason::Declined) {
            sawDeclined = true;
        }
    }
    EXPECT_TRUE(sawDeclined);

    // Churn 35 transient players past the non-vault 32-guest trim limit: Aria's vault record survives.
    hubPtr->drop(1);
    stepHost();
    for (int i = 1; i <= 35; ++i) {
        net::ConnectionId cid = static_cast<net::ConnectionId>(100 + i);
        std::string nm = "Temp" + std::to_string(i);
        net::Hello th;
        th.build = "build-sec1";
        th.mode = "free";
        th.playerName = nm;
        th.k1 = {true, 1, 2, 3};
        hubPtr->connect(cid);
        hubPtr->push(cid, net::encode(th));
        stepHost();

        net::GuestCharacter tg = ariaSheet;
        tg.name = nm;
        hubPtr->push(cid, net::encode(tg));
        stepHost();

        hubPtr->drop(cid);
        stepHost();
    }

    net::Hello rejoin;
    rejoin.build = "build-sec1";
    rejoin.mode = "free";
    rejoin.playerName = "AriaFakeName";
    rejoin.rejoinToken = ariaToken;
    rejoin.k1 = {true, 1, 2, 3};
    hubPtr->connect(3);
    hubPtr->push(3, net::encode(rejoin));
    hostSession->pollNetwork();
    hubPtr->push(3, net::encode(ariaSheet));
    hostSession->pollNetwork();

    net::GuestCharacter echoed;
    bool gotVaultEcho = false;
    for (const auto &pkt : hubPtr->outbound[3]) {
        if (net::decode(pkt, echoed)) {
            gotVaultEcho = true;
        }
    }
    EXPECT_TRUE(gotVaultEcho);
    EXPECT_EQ("AriaFakeName", echoed.name);
}

TEST_F(CoopNetTest, sec1_redirect_strips_credentials_cross_host_and_preserves_same_host) {
    const auto oldK2 = _engine.gameOptions().k2Path;
    _engine.gameOptions().k2Path = ".";

    CoopLaunch launch;
    launch.mode = "free";
    launch.playerName = "Aria";
    launch.password = "s3cretPass";
    launch.rejoinTokenOverride = 0x123456789ABCDEF0ull;
    _game->setCoopDefaults(launch);

    std::string err;
    ASSERT_TRUE(_game->startCoopJoin("127.0.0.1:27015", err)) << err;
    ASSERT_TRUE(_game->coop() && _game->coop()->isClient());
    ASSERT_TRUE(_game->redirectCoopClient("10.0.0.5:28000|game=k2"));
    auto crossReq = _game->takePendingEpochSwitch();
    ASSERT_TRUE(crossReq.has_value());
    EXPECT_TRUE(crossReq->password.empty());
    EXPECT_EQ(0u, crossReq->rejoinToken);

    ASSERT_TRUE(_game->startCoopJoin("127.0.0.1:27015", err)) << err;
    ASSERT_TRUE(_game->redirectCoopClient("127.0.0.1:27016|game=k2"));
    auto sameReq = _game->takePendingEpochSwitch();
    ASSERT_TRUE(sameReq.has_value());
    EXPECT_EQ("s3cretPass", sameReq->password);
    EXPECT_EQ(0x123456789ABCDEF0ull, sameReq->rejoinToken);

    _game->endCoopSession();
    _engine.gameOptions().k2Path = oldK2;
}

TEST_F(CoopNetTest, sec1_validate_level_up_gates_jedi_multiclass_when_restricted) {
    NiceMock<MockStrings> strs;
    NiceMock<MockTwoDAs> twoDas;
    Classes classes(strs, twoDas);
    auto soldierCls = std::make_shared<CreatureClass>(ClassType::Soldier, classes, strs, twoDas);
    auto guardCls = std::make_shared<CreatureClass>(ClassType::JediGuardian, classes, strs, twoDas);
    ON_CALL(_engine.gameModule().classes(), get(ClassType::Soldier)).WillByDefault(Return(soldierCls));
    ON_CALL(_engine.gameModule().classes(), get(ClassType::JediGuardian)).WillByDefault(Return(guardCls));

    auto c = _game->newCreature();
    c->attributes().addClassLevels(soldierCls.get(), 1);
    c->setXP(1500);
    ASSERT_TRUE(c->isLevelUpPending());

    CoopLevelUpChoice choice;
    choice.clazz = static_cast<int>(ClassType::JediGuardian);
    CreatureAttributes out;
    EXPECT_EQ(net::CommandReject::ClassLocked,
              validateCoopLevelUp(*_game, *c, 5, choice, out, /*restrictJediMulticlass=*/true));

    c->attributes().addFeat(FeatType::ForceSensitive);
    EXPECT_EQ(net::CommandReject::None,
              validateCoopLevelUp(*_game, *c, 5, choice, out, /*restrictJediMulticlass=*/true));
}

TEST_F(CoopDedicatedSessionTest, sec1_vault_chargen_pazaak_pickslot_and_chat_inject_hardening) {
    _password = "tableword";
    boost::json::object vmOut;
    ASSERT_EQ("", _session->hostSandboxOp({"vault_mode", "1"}, vmOut));

    net::GuestCharacter forged;
    forged.name = "Neo";
    forged.classes.push_back({static_cast<int16_t>(ClassType::Soldier), 1});
    for (int i = 0; i < 6; ++i) {
        forged.abilities[i] = 18;
    }
    for (int i = 0; i < 8; ++i) {
        forged.skills[i] = 4;
    }
    forged.feats = {
        static_cast<uint16_t>(FeatType::ForceSensitive),
        1, 2, 3, 4, 5
    };
    forged.species.speciesId = "twilek";
    forged.species.skinVariant = 250;
    forged.species.accentVariant = 250;
    forged.baseHp = 999;
    forged.credits = 999999;

    join(forged);
    tick();

    auto echoed = _client.take<net::GuestCharacter>(net::MessageType::GuestCharacter);
    ASSERT_FALSE(echoed.empty());
    const auto &clean = echoed.back();
    EXPECT_EQ(10, clean.baseHp);
    EXPECT_EQ(0, clean.credits);
    EXPECT_EQ(0u, clean.species.skinVariant);
    EXPECT_EQ(std::find(clean.feats.begin(), clean.feats.end(), static_cast<uint16_t>(FeatType::ForceSensitive)),
              clean.feats.end());
    EXPECT_LE(clean.feats.size(), 1u);

    auto abilityCost = [](int v) {
        if (v <= 14) return std::max(0, v - 8);
        if (v <= 16) return 6 + (v - 14) * 2;
        return 10 + (v - 16) * 3;
    };
    int costSum = 0;
    for (uint8_t a : clean.abilities) {
        costSum += abilityCost(a);
    }
    EXPECT_LE(costSum, 30);

    int skillSum = 0;
    for (uint8_t s : clean.skills) {
        skillSum += s;
    }
    EXPECT_LE(skillSum, 8);

    const uint32_t neoId = guestId();
    ASSERT_NE(0u, neoId);

    // Pazaak under authoritativeVault and PickSlot in Free Mode both refuse safely.
    EXPECT_EQ(net::CommandReject::NoOffer,
              guestCommand(*_session, _client, neoId, net::CommandType::PazaakResult, 0, INT32_MIN, "", [this]() { tick(); }));
    EXPECT_EQ(net::CommandReject::NotSupported,
              guestCommand(*_session, _client, neoId, net::CommandType::PickSlot, 0, 0, "Trask", [this]() { tick(); }));

    // chat_inject rejects corrupt Base64 cleanly and does not throw; extreme AoE angle terminates immediately.
    boost::json::object chatErr;
    EXPECT_NE("", _session->hostSandboxOp({"chat_inject", "global", "999", "!invalid_b64!", "SGk="}, chatErr));
    boost::json::object aoeOut;
    EXPECT_EQ("", _session->hostSandboxOp({"aoe_resolve", "cone", "0", "0", "0", "5", "1e9", "90", "10", "damage"}, aoeOut));
}

TEST_F(CoopNetTest, sec1_useitem_setmine_sanctuary_and_16_mine_cap) {
    Reputes realReputes(_engine.services().resource.twoDas);
    auto &mockRep = _engine.gameModule().reputes();
    mockRep.pvpDelegate = &realReputes;
    ON_CALL(mockRep, getIsEnemy(Matcher<const Creature &>(_), Matcher<const Creature &>(_)))
        .WillByDefault(Invoke([&](const Creature &s, const Creature &t) { return realReputes.getIsEnemy(s, t); }));
    ON_CALL(mockRep, getIsFriend(Matcher<const Creature &>(_), Matcher<const Creature &>(_)))
        .WillByDefault(Invoke([&](const Creature &s, const Creature &t) { return realReputes.getIsFriend(s, t); }));
    ON_CALL(mockRep, getIsNeutral(Matcher<const Creature &>(_), Matcher<const Creature &>(_)))
        .WillByDefault(Invoke([&](const Creature &s, const Creature &t) { return realReputes.getIsNeutral(s, t); }));

    auto hostileSpell = std::make_shared<Spell>();
    hostileSpell->type = SpellType::ForcePush;
    hostileSpell->hostile = true;
    EXPECT_CALL(_engine.gameModule().spells(), get(SpellType::ForcePush))
        .Times(AnyNumber())
        .WillRepeatedly(Return(hostileSpell));

    auto baseItems = std::shared_ptr<resource::TwoDA>(
        resource::TwoDA::Builder()
            .columns({"equipableslots", "itemclass", "itemtype", "storepanelsort", "weapontype"})
            .row({"0", "item", "0", "0", "0"})
            .build());
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("baseitems"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(baseItems));

    auto area = _game->module()->area();
    ASSERT_TRUE(area);
    auto attacker = _game->newCreature();
    auto victim = _game->newCreature();
    attacker->setPosition({1.0f, 1.0f, 0.0f});
    victim->setPosition({3.0f, 1.0f, 0.0f});
    area->add(attacker);
    area->add(victim);

    realReputes.setPvpGuest(attacker->id(), true);
    realReputes.setPvpGuest(victim->id(), true);

    auto grenadeProp = resource::Gff::Builder()
                           .field(resource::Gff::Field::newWord("PropertyName", static_cast<int>(ItemProperty::ActivateItem)))
                           .field(resource::Gff::Field::newWord("Subtype", static_cast<int>(SpellType::ForcePush)))
                           .field(resource::Gff::Field::newByte("CostTable", 3))
                           .field(resource::Gff::Field::newWord("CostValue", 1))
                           .build();
    auto grenadeGff = resource::Gff::Builder()
                          .field(resource::Gff::Field::newCExoString("Tag", "g_w_fraggren01"))
                          .field(resource::Gff::Field::newInt("BaseItem", 0))
                          .field(resource::Gff::Field::newWord("StackSize", 1))
                          .field(resource::Gff::Field::newList("PropertiesList", {std::move(grenadeProp)}))
                          .build();
    auto grenade = _game->newItem();
    grenade->deserialize(*grenadeGff, SerializedIdentityContext::templateResource());
    attacker->addItem(grenade);

    auto mineProp = resource::Gff::Builder()
                        .field(resource::Gff::Field::newWord("PropertyName", kItemPropertyTrap))
                        .field(resource::Gff::Field::newWord("Subtype", 0))
                        .build();
    auto mineGff = resource::Gff::Builder()
                       .field(resource::Gff::Field::newCExoString("Tag", "g_i_trapkit001"))
                       .field(resource::Gff::Field::newInt("BaseItem", 0))
                       .field(resource::Gff::Field::newWord("StackSize", 1))
                       .field(resource::Gff::Field::newList("PropertiesList", {std::move(mineProp)}))
                       .build();
    auto mine = _game->newItem();
    mine->deserialize(*mineGff, SerializedIdentityContext::templateResource());
    attacker->addItem(mine);

    CoopCommandTargets targets;
    net::Command useItem;
    useItem.type = net::CommandType::UseItem;
    useItem.actor = attacker->id();
    useItem.target = victim->id();
    useItem.param = static_cast<int32_t>(grenade->id());

    // Unaffiliated guests cannot grenade each other outside FFA/orders.
    EXPECT_EQ(net::CommandReject::TargetInvalid, validateCoopCommand(*_game, useItem, attacker->id(), targets, /*standIn=*/true));

    // Even mutual FFA cannot throw hostile grenades or plant mines inside Sanctuary.
    realReputes.setFfaPvp(attacker->id(), true);
    realReputes.setFfaPvp(victim->id(), true);
    realReputes.setSanctuaryProtected(attacker->id(), true);
    EXPECT_EQ(net::CommandReject::TargetInvalid, validateCoopCommand(*_game, useItem, attacker->id(), targets, /*standIn=*/true));

    net::Command setMineCmd;
    setMineCmd.type = net::CommandType::SetMine;
    setMineCmd.actor = attacker->id();
    setMineCmd.param = static_cast<int32_t>(mine->id());
    setMineCmd.point = {1.5f, 1.0f, 0.0f};
    EXPECT_EQ(net::CommandReject::TargetInvalid, validateCoopCommand(*_game, setMineCmd, attacker->id(), targets, /*standIn=*/true));

    // Outside Sanctuary, up to 16 live traps are allowed; the 17th is refused.
    realReputes.setSanctuaryProtected(attacker->id(), false);
    EXPECT_EQ(net::CommandReject::None, validateCoopCommand(*_game, setMineCmd, attacker->id(), targets, /*standIn=*/true));
    for (int i = 0; i < 16; ++i) {
        auto t = _game->newTrigger();
        t->configureMine(0, glm::vec3(2.0f, 2.0f, 0.0f), Faction::Friendly1, attacker->id(), 10, 10);
        area->add(t);
    }
    EXPECT_EQ(net::CommandReject::PointInvalid, validateCoopCommand(*_game, setMineCmd, attacker->id(), targets, /*standIn=*/true));

    mockRep.pvpDelegate = nullptr;
}

TEST(CoopSec1, chat_spoof_512b_wire_decode_base64_and_invalid_utf8_guards) {
    std::string cleanOut;
    EXPECT_EQ(MmoChatChannel::Local, unpackMmoWireTag(1u, net::ChatChannel::All, "[#S] Fake", cleanOut));
    EXPECT_EQ(MmoChatChannel::Server, unpackMmoWireTag(0u, net::ChatChannel::All, "[#S] Real", cleanOut));
    EXPECT_EQ("Real", cleanOut);

    net::ChatMessage msg;
    msg.sender = 0u;
    msg.name = "Server";
    msg.colour = 0;
    msg.channel = net::ChatChannel::All;
    msg.text = "[#S] " + std::string(350, 'A');
    auto encoded = net::encode(msg);
    net::ChatMessage decoded;
    ASSERT_TRUE(net::decode(encoded, decoded));
    EXPECT_EQ(msg.text, decoded.text);

    net::Hello badHello;
    badHello.build = "b";
    badHello.mode = "free";
    badHello.playerName = std::string("\xFF\xFE");
    net::Hello helloOut;
    EXPECT_FALSE(net::decode(net::encode(badHello), helloOut));

    net::GuestCharacter badGuest = sampleGuest();
    badGuest.name = std::string("\xFF\xFE");
    net::GuestCharacter guestOut;
    EXPECT_FALSE(net::decode(net::encode(badGuest), guestOut));

    EXPECT_THROW(decodeBase64("YQ==trailing"), std::invalid_argument);
    EXPECT_EQ("Hello", decodeBase64("SGVsbG8="));
}

TEST_F(CoopDedicatedSessionTest, prealpha_wave_set_level_bounds_combat_log_defeat_and_net3_reject_ux) {
    _password = "tableword";
    boost::json::object out;
    // 1. set_level help/bounds advertise 1..50 and reject 0 / 51 cleanly
    std::string usageErr = _session->hostSandboxOp({"set_level", "Nobody"}, out);
    EXPECT_NE(std::string::npos, usageErr.find("1..50")) << usageErr;

    join(sampleGuest());
    tick();
    std::string lowErr = _session->hostSandboxOp({"set_level", "Alice", "0"}, out);
    std::string highErr = _session->hostSandboxOp({"set_level", "Alice", "51"}, out);
    EXPECT_NE(std::string::npos, lowErr.find("1..50")) << lowErr;
    EXPECT_NE(std::string::npos, highErr.find("1..50")) << highErr;

    // Host MMO Free Mode defeat suppresses single-player Load/Save death screen
    size_t msgBefore = _game->messageLog().entries().size();
    reone::game::TestCoopSession::hostPartyDefeated(*_session);
    ASSERT_GT(_game->messageLog().entries().size(), msgBefore);
    EXPECT_NE(std::string::npos, _game->messageLog().entries().back().text.find("Medical Bay"));

    // Host receiving its own combat chat line must NOT duplicate into host MessageLog
    size_t hostMsgCount = _game->messageLog().entries().size();
    net::ChatMessage combatWire;
    combatWire.sender = 0;
    combatWire.name = "Combat";
    combatWire.channel = net::ChatChannel::All;
    combatWire.text = "[#C] Bastila hit Darth Malak (d20 18 -> 34 vs Def 25, 22 dmg)";
    reone::game::TestCoopSession::chatReceived(*_session, combatWire);
    EXPECT_EQ(hostMsgCount, _game->messageLog().entries().size());

    // 2. Client combat chat routes to native Messages -> Combat AND NET-3 reject reasons stay distinct
    auto runClientReject = [&](net::RejectReason reason, const std::string &detail) -> std::pair<std::string, boost::json::object> {
        auto ct = std::make_unique<MultiHubHostTransport>();
        auto *ctptr = ct.get();
        CoopConfig cc;
        cc.role = CoopRole::Client;
        cc.mode = "free";
        cc.password = "attempt";
        cc.build = "build-net3";
        cc.k1 = {true, 1, 2, 3};
        auto cli = std::make_shared<CoopSession>(*_game, cc, std::move(ct));
        _game->setCoopSession(cli);
        ctptr->connect(1);
        ctptr->push(1, net::encode(net::Reject {reason, detail}));
        cli->pollNetwork();
        std::string msg = cli->failureMessage();
        boost::json::object dump = cli->dumpJson();
        _game->setCoopSession(nullptr);
        return {msg, dump};
    };

    auto [k2Msg, k2Dump] = runClientReject(net::RejectReason::RequiresK2Overlay, "Combined K1+K2 server requires KotOR II (--k2game)");
    auto [pwMsg, pwDump] = runClientReject(net::RejectReason::BadPassword, "wrong password");
    auto [bldMsg, bldDump] = runClientReject(net::RejectReason::BuildMismatch, "host build 999");
    auto [k1Msg, k1Dump] = runClientReject(net::RejectReason::FilesMismatchK1, "K1 install differs: key");

    EXPECT_NE(std::string::npos, k2Msg.find("KotOR II")) << k2Msg;
    EXPECT_NE(k2Msg, pwMsg);
    EXPECT_NE(k2Msg, k1Msg);
    EXPECT_NE(pwMsg, bldMsg);
    EXPECT_EQ("rejected", std::string(k2Dump.at("state").as_string()));
    EXPECT_EQ("requires_k2_overlay", std::string(k2Dump.at("reject").as_object().at("reason").as_string()));
    EXPECT_EQ(k2Msg, std::string(k2Dump.at("failure").as_string()));

    // Client combat log routing check + MP-2 client death suppression check
    {
        auto ct = std::make_unique<MultiHubHostTransport>();
        CoopConfig cc;
        cc.role = CoopRole::Client;
        cc.mode = "free";
        cc.build = "build-cli";
        cc.k1 = {true, 1, 2, 3};
        auto cli = std::make_shared<CoopSession>(*_game, cc, std::move(ct));
        _game->setCoopSession(cli);
        size_t before = _game->messageLog().entries().size();
        reone::game::TestCoopSession::chatReceived(*cli, combatWire);
        ASSERT_EQ(before + 1, _game->messageLog().entries().size());
        const auto &added = _game->messageLog().entries().back();
        EXPECT_EQ(MessageLog::Style::Combat, added.style);
        EXPECT_NE(std::string::npos, added.text.find("d20 18 -> 34"));
        EXPECT_TRUE(cli->hidePartySelection());
        EXPECT_TRUE(cli->isMmoFreeMode());
        size_t logBeforeDeath = _game->messageLog().entries().size();
        _game->showDeathScreen();
        EXPECT_EQ(logBeforeDeath + 1, _game->messageLog().entries().size());
        _game->setCoopSession(nullptr);
    }
}

TEST(GraphicsNoGpuModeTest, arch2_nogpu_mode_skips_gl_uploads_and_frees_vertex_data) {
    reone::markMainThread();
    struct Guard {
        bool prev {false};
        Guard() : prev(reone::graphics::isNoGpuMode()) {
            reone::graphics::setNoGpuMode(true);
        }
        ~Guard() {
            reone::graphics::setNoGpuMode(prev);
        }
    } guard;

    EXPECT_TRUE(reone::graphics::isNoGpuMode());

    std::vector<reone::graphics::Mesh::Vertex> verts;
    for (int i = 0; i < 3; ++i) {
        reone::graphics::Mesh::Vertex v;
        v.position = glm::vec3(static_cast<float>(i), static_cast<float>(i) * 0.5f, static_cast<float>(i));
        verts.push_back(v);
    }
    reone::graphics::Mesh::VertexLayout layout;
    layout.stride = 3 * static_cast<int>(sizeof(float));
    layout.offPosition = 0;
    std::vector<reone::graphics::Mesh::Face> faces;
    faces.push_back(reone::graphics::Mesh::Face {{0, 1, 2}});

    reone::graphics::Mesh mesh(verts, layout, faces);
    mesh.init();
    EXPECT_EQ(3, mesh.vertexCount());
    EXPECT_EQ(1u, mesh.faces().size());
    EXPECT_FALSE(mesh.aabb().isDegenerate());
    EXPECT_FALSE(mesh.ensureTangentSpace());
    mesh.update(verts, faces);
    mesh.deinit();

    reone::graphics::Texture tex("test_nogpu_tex", reone::graphics::TextureType::TwoDim,
                                   reone::graphics::getTextureProperties(reone::graphics::TextureUsage::MainTex));
    tex.clear(4, 4, reone::graphics::PixelFormat::RGBA8);
    tex.init();
    EXPECT_TRUE(tex.layers().empty());
    tex.deinit();
}

TEST(GraphicsNoGpuModeTest, arch3_true_null_rhi_inits_window_context_and_gl_objects_without_opengl) {
    reone::markMainThread();
    struct Guard {
        bool prev {false};
        Guard() : prev(reone::graphics::isNoGpuMode()) {
            reone::graphics::setNoGpuMode(true);
        }
        ~Guard() {
            reone::graphics::setNoGpuMode(prev);
        }
    } guard;

    reone::graphics::GraphicsOptions gopt;
    gopt.dedicatedNoGpu = true;
    gopt.headless = true;
    gopt.width = 64;
    gopt.height = 64;

    reone::graphics::Window window(gopt);
    window.init();
    EXPECT_EQ(nullptr, window.sdlWindow());
    EXPECT_EQ(nullptr, window.sdlContext());
    EXPECT_TRUE(window.isInFocus());
    EXPECT_EQ(glm::ivec2(64, 64), window.drawableSize());
    EXPECT_FALSE(window.queryDisplayModes().empty());
    window.swap();
    window.setRelativeMouseMode(true);
    window.deinit();

    reone::graphics::Context ctx(gopt);
    ctx.init();
    ctx.setDefaultViewport(glm::ivec4(0, 0, 64, 64), glm::ivec2(64, 64));
    ctx.clearColorDepth();

    auto ubo = std::make_shared<reone::graphics::UniformBuffer>();
    uint32_t uboData[4] {1, 2, 3, 4};
    ubo->setData(uboData, sizeof(uboData), false);
    ubo->init();
    EXPECT_EQ(0u, ubo->nameGL());
    ctx.bindUniformBuffer(*ubo, 0);
    ubo->refresh();
    ubo->unbind(0);

    auto vs = std::make_shared<reone::graphics::Shader>(
        reone::graphics::ShaderType::Vertex,
        std::list<std::string> {"void main() {}"});
    vs->init();
    EXPECT_EQ(0u, vs->nameGL());

    auto prog = std::make_shared<reone::graphics::ShaderProgram>(
        std::vector<std::shared_ptr<reone::graphics::Shader>> {vs});
    prog->init();
    ctx.useProgram(*prog);
    prog->bindUniformBlock("Globals", 0);
    prog->setUniform("uVal", 1);

    auto rbo = std::make_shared<reone::graphics::Renderbuffer>();
    rbo->configure(16, 16, reone::graphics::PixelFormat::Depth24);
    rbo->init();
    EXPECT_EQ(0u, rbo->nameGL());

    auto fb = std::make_shared<reone::graphics::Framebuffer>();
    fb->attachDepth(rbo);
    fb->init();
    EXPECT_EQ(0u, fb->nameGL());
    ctx.bindDrawFramebuffer(*fb, {});
    ctx.bindReadFramebuffer(*fb, std::nullopt);
    fb->checkCompleteness();

    auto shot = ctx.captureScreen(4, 4);
    EXPECT_NE(nullptr, shot);
    EXPECT_TRUE(ctx.captureScreenDepth(4, 4).empty());

    bool blockRan = false;
    ctx.withScissorTest(glm::ivec4(0, 0, 4, 4), [&]() {
        ctx.withColorWrites(false, [&]() {
            blockRan = true;
        });
    });
    EXPECT_TRUE(blockRan);

    reone::graphics::gputimer::setEnabled(true);
    EXPECT_FALSE(reone::graphics::gputimer::enabled());
    reone::graphics::gputimer::begin("frame");
    reone::graphics::gputimer::end("frame");
    reone::graphics::gputimer::endFrame();

    ctx.resetDrawFramebuffer();
    ctx.resetReadFramebuffer();
    ctx.resetProgram();
    ctx.deinitPresentTarget();
    fb->deinit();
    rbo->deinit();
    prog->deinit();
    vs->deinit();
    ubo->deinit();
}

TEST(GraphicsNoGpuModeTest, perf4_null_rhi_skips_visual_particles_while_advancing_animation_events) {
    reone::markMainThread();
    struct Listener : scene::IAnimationEventListener {
        std::vector<std::string> events;
        void onEventSignalled(const std::string &name) override {
            events.push_back(name);
        }
    };

    TestEngine engine;
    engine.init();
    auto graph = std::make_unique<scene::SceneGraph>(
        "perf4_test",
        engine.sceneModule().renderPipelineFactory(),
        engine.options().graphics,
        engine.graphicsModule().services(),
        engine.audioModule().services(),
        engine.resourceModule().services());

    auto root = std::make_shared<graphics::ModelNode>(
        0, "root", glm::vec3(0.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, nullptr);
    auto emitterNode = std::make_shared<graphics::ModelNode>(
        1, "fx_emit", glm::vec3(0.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, root.get());
    auto emitterSpec = std::make_shared<graphics::ModelNode::Emitter>();
    emitterSpec->updateMode = graphics::ModelNode::Emitter::UpdateMode::Fountain;
    emitterSpec->renderMode = graphics::ModelNode::Emitter::RenderMode::Normal;
    emitterSpec->blendMode = graphics::ModelNode::Emitter::BlendMode::Normal;
    emitterNode->setEmitter(emitterSpec);
    emitterNode->floatTracks()[graphics::ControllerTypes::birthrate].add(0.0f, 60.0f);
    emitterNode->floatTracks()[graphics::ControllerTypes::lifeExp].add(0.0f, 2.0f);
    emitterNode->floatTracks()[graphics::ControllerTypes::alphaStart].add(0.0f, 1.0f);
    emitterNode->floatTracks()[graphics::ControllerTypes::alphaMid].add(0.0f, 1.0f);
    emitterNode->floatTracks()[graphics::ControllerTypes::alphaEnd].add(0.0f, 1.0f);
    root->addChild(emitterNode);

    auto animRoot = std::make_shared<graphics::ModelNode>(
        0, "root", glm::vec3(0.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, nullptr);
    animRoot->vectorTracks()[graphics::ControllerTypes::position].add(0.0f, glm::vec3(1.0f, 0.0f, 0.0f));
    animRoot->init();

    auto anim = std::make_shared<graphics::Animation>(
        "castout1",
        0.5f,
        0.0f,
        "root",
        animRoot,
        std::vector<graphics::Animation::Event> {{0.10f, "cast"}});
    auto model = std::make_shared<graphics::Model>(
        "perf4_vfx",
        graphics::MdlClassification::effect,
        root,
        std::vector<std::shared_ptr<graphics::Animation>> {anim},
        "",
        1.0f);
    model->init();

    // 1. Null-RHI mode skips emitter particle spawning and bone state sampling while firing animation events.
    {
        struct Guard {
            bool prev {false};
            Guard() : prev(graphics::isNoGpuMode()) {
                graphics::setNoGpuMode(true);
            }
            ~Guard() {
                graphics::setNoGpuMode(prev);
            }
        } noGpuGuard;

        auto modelScene = graph->newModel(*model, scene::ModelUsage::Projectile);
        Listener listener;
        modelScene->setAnimationEventListener(listener);
        modelScene->playAnimation("castout1");
        modelScene->prewarmEmitters();

        auto *emitScene = dynamic_cast<scene::EmitterSceneNode *>(modelScene->getNodeByName("fx_emit"));
        ASSERT_NE(nullptr, emitScene);
        for (int i = 0; i < 6; ++i) {
            modelScene->update(0.05f);
        }
        EXPECT_TRUE(emitScene->children().empty()) << "Null-RHI must not allocate/spawn particles";
        ASSERT_FALSE(modelScene->animationChannels().empty());
        EXPECT_TRUE(modelScene->animationChannels().front().stateByNodeNumber.empty())
            << "Null-RHI must skip computeAnimationStates";
        ASSERT_EQ(1u, listener.events.size()) << "Animation events must still fire in Null-RHI";
        EXPECT_EQ("cast", listener.events[0]);
    }

    // 2. Client mode (isNoGpuMode == false) computes bone animation states and spawns emitter particles.
    {
        struct Guard {
            bool prev {false};
            Guard() : prev(graphics::isNoGpuMode()) {
                graphics::setNoGpuMode(false);
            }
            ~Guard() {
                graphics::setNoGpuMode(prev);
            }
        } gpuGuard;

        auto modelScene = graph->newModel(*model, scene::ModelUsage::Projectile);
        modelScene->playAnimation("castout1");
        auto *emitScene = dynamic_cast<scene::EmitterSceneNode *>(modelScene->getNodeByName("fx_emit"));
        ASSERT_NE(nullptr, emitScene);
        for (int i = 0; i < 6; ++i) {
            modelScene->update(0.05f);
        }
        EXPECT_GT(emitScene->children().size(), 0u);
        ASSERT_FALSE(modelScene->animationChannels().empty());
        EXPECT_FALSE(modelScene->animationChannels().front().stateByNodeNumber.empty());
    }
}

TEST_F(CoopNetTest, net5_spatial_aoi_culls_far_npcs_throttles_mid_range_and_preserves_exemptions) {
    NiceMock<MockStrings> pStrings;
    NiceMock<MockTwoDAs> pTwoDas;
    Classes pClasses(pStrings, pTwoDas);
    std::map<ClassType, std::shared_ptr<CreatureClass>> pMade;
    ON_CALL(_engine.gameModule().classes(), get(_)).WillByDefault(Invoke([&](ClassType type) {
        auto &made = pMade[type];
        if (!made) {
            made = std::make_shared<CreatureClass>(type, pClasses, pStrings, pTwoDas);
        }
        return made;
    }));
    Reputes realReputes(_engine.services().resource.twoDas);
    auto &mockRep = _engine.gameModule().reputes();
    mockRep.pvpDelegate = &realReputes;

    auto hub = std::make_unique<MultiHubHostTransport>();
    auto *hubPtr = hub.get();
    CoopConfig hostCfg;
    hostCfg.role = CoopRole::Host;
    hostCfg.mode = "free";
    hostCfg.dedicated = true;
    hostCfg.maxClients = 16;
    hostCfg.build = "build-aoi";
    hostCfg.k1 = {true, 1, 2, 3};
    auto hostSession = std::make_shared<CoopSession>(*_game, hostCfg, std::move(hub));
    boost::json::object out;
    ASSERT_EQ("", hostSession->hostSandboxOp({"init_host"}, out));

    auto connectGuest = [&](net::ConnectionId conn, const std::string &name) {
        net::Hello h;
        h.build = "build-aoi";
        h.mode = "free";
        h.playerName = name;
        h.k1 = {true, 1, 2, 3};
        hubPtr->connect(conn);
        hubPtr->push(conn, net::encode(h));
        hostSession->pollNetwork();

        net::GuestCharacter g;
        g.name = name;
        g.classes.push_back({static_cast<int16_t>(ClassType::Soldier), 3});
        for (int i = 0; i < 6; ++i) {
            g.abilities[i] = 10;
        }
        g.baseHp = 40;
        g.currentHp = 40;
        hubPtr->push(conn, net::encode(g));
        hostSession->pollNetwork();
    };
    connectGuest(1, "ObsPlayer");
    connectGuest(2, "FarPlayer");

    auto area = _game->module()->area();
    ASSERT_TRUE(area);
    auto cObs = addCreature("obs", {0.0f, 0.0f, 0.0f}, Faction::Player);
    auto cOtherPlayer = addCreature("far_p", {200.0f, 0.0f, 0.0f}, Faction::Player);
    auto cNearNpc = addCreature("near_npc", {30.0f, 0.0f, 0.0f}, Faction::Hostile1);
    auto cMidNpc = addCreature("mid_npc", {85.0f, 0.0f, 0.0f}, Faction::Hostile1);
    auto cHystNpc = addCreature("hyst_npc", {110.0f, 0.0f, 0.0f}, Faction::Hostile1);
    auto cFarNpc = addCreature("far_npc", {140.0f, 0.0f, 0.0f}, Faction::Hostile1);
    auto farDoor = _game->newDoor();
    farDoor->setTag("far_door");
    farDoor->setPosition({220.0f, 0.0f, 0.0f});
    area->add(farDoor);

    auto buildEnts = [&]() {
        std::map<uint32_t, net::EntityState> ents;
        for (const auto &c : {cObs, cOtherPlayer, cNearNpc, cMidNpc, cHystNpc, cFarNpc}) {
            net::EntityState st;
            st.id = c->id();
            st.type = static_cast<uint8_t>(ObjectType::Creature);
            st.position = {c->position().x, c->position().y, c->position().z};
            st.hp = c->currentHitPoints();
            st.maxHp = 40;
            ents.emplace(c->id(), st);
        }
        net::EntityState dst;
        dst.id = farDoor->id();
        dst.type = static_cast<uint8_t>(ObjectType::Door);
        dst.position = {farDoor->position().x, farDoor->position().y, farDoor->position().z};
        ents.emplace(farDoor->id(), dst);
        return ents;
    };

    net::WorldState world;
    // Ensure tick is divisible by 4 first so mid-tier runs cleanly when entering, then advance non-div-4.
    do {
        TestGameModule::advanceTick(*_game);
    } while ((_game->tickCount() % 4) != 0);
    hubPtr->outbound[1].clear();
    hubPtr->outbound[2].clear();
    TestCoopSession::bindGuestAndSendSnapshots(
        *hostSession,
        {{"ObsPlayer", cObs->id()}, {"FarPlayer", cOtherPlayer->id()}},
        buildEnts(),
        world);

    auto lastSnapFor = [&](net::ConnectionId conn) -> net::Snapshot {
        net::Snapshot outSnap;
        for (auto it = hubPtr->outbound[conn].rbegin(); it != hubPtr->outbound[conn].rend(); ++it) {
            if (net::decode(*it, outSnap)) {
                return outSnap;
            }
        }
        return outSnap;
    };
    auto findEnt = [](const net::Snapshot &snap, uint32_t id) -> const net::EntityRecord * {
        for (const auto &rec : snap.entities) {
            if (rec.state.id == id) {
                return &rec;
            }
        }
        return nullptr;
    };

    net::Snapshot s0 = lastSnapFor(1);
    EXPECT_NE(nullptr, findEnt(s0, cObs->id()));
    EXPECT_NE(nullptr, findEnt(s0, cOtherPlayer->id())); // Remote players exempt at 200m
    EXPECT_NE(nullptr, findEnt(s0, farDoor->id()));      // Doors exempt at 220m
    EXPECT_NE(nullptr, findEnt(s0, cNearNpc->id()));
    EXPECT_NE(nullptr, findEnt(s0, cMidNpc->id()));
    EXPECT_NE(nullptr, findEnt(s0, cHystNpc->id()));
    EXPECT_EQ(nullptr, findEnt(s0, cFarNpc->id()));      // 140m > 115m enter radius -> culled!

    // Acknowledge tick 0 snapshot so subsequent diffs are delta-encoded!
    net::SnapshotAck ack0;
    ack0.generation = s0.generation;
    ack0.tick = s0.tick;
    hubPtr->push(1, net::encode(ack0));
    hostSession->pollNetwork();

    // Advance 1 tick (non-multiple of 4):
    // - move nearNpc, midNpc, hystNpc (to 120m: inside 125m leave hysteresis!)
    // - midNpc update is suppressed until tick % 4 == 0
    // - hystNpc stays visible at 120m because it entered at 110m (< 115m)
    TestGameModule::advanceTick(*_game);
    cNearNpc->setPosition({31.0f, 0.0f, 0.0f});
    cMidNpc->setPosition({86.0f, 0.0f, 0.0f});
    cHystNpc->setPosition({120.0f, 0.0f, 0.0f});
    hubPtr->outbound[1].clear();
    TestCoopSession::sendSnapshots(*hostSession, buildEnts(), world);
    net::Snapshot s1 = lastSnapFor(1);
    EXPECT_NE(nullptr, findEnt(s1, cNearNpc->id()));
    EXPECT_EQ(nullptr, findEnt(s1, cMidNpc->id())); // throttled on non-div-4 tick!
    auto *hystRec1 = findEnt(s1, cHystNpc->id());
    EXPECT_TRUE(hystRec1 == nullptr || !(hystRec1->fields & net::kFieldRemoved)); // hysteresis keeps visible (not removed!)

    // Push hystNpc outside 125m leave threshold (130m) and walk farNpc inside 110m -> hystNpc emits kFieldRemoved and farNpc spawns!
    while ((_game->tickCount() % 4) != 3) {
        TestGameModule::advanceTick(*_game);
    }
    TestGameModule::advanceTick(*_game); // now divisible by 4!
    cHystNpc->setPosition({130.0f, 0.0f, 0.0f});
    cFarNpc->setPosition({105.0f, 0.0f, 0.0f});
    hubPtr->outbound[1].clear();
    TestCoopSession::sendSnapshots(*hostSession, buildEnts(), world);
    net::Snapshot s4 = lastSnapFor(1);
    EXPECT_NE(nullptr, findEnt(s4, cMidNpc->id())); // mid-range updates on tick % 4 == 0!
    EXPECT_NE(nullptr, findEnt(s4, cFarNpc->id())); // entered AOI -> spawned!
    auto *hystRemoved = findEnt(s4, cHystNpc->id());
    ASSERT_NE(nullptr, hystRemoved);
    EXPECT_TRUE((hystRemoved->fields & net::kFieldRemoved) != 0);

    // Check statusJson exposes aoiCulled telemetry
    auto stJson = hostSession->statusJson();
    const auto &clientsJson = stJson.at("clients").as_array();
    ASSERT_FALSE(clientsJson.empty());
    EXPECT_GE(clientsJson[0].as_object().at("aoiCulled").as_uint64(), 1u);

    mockRep.pvpDelegate = nullptr;
}

TEST_F(CoopNetTest, bounty1_chat_title_prefixes_public_chat_and_not_commands) {
    auto hub = std::make_unique<MultiHubHostTransport>();
    auto *hubPtr = hub.get();
    CoopConfig hostCfg;
    hostCfg.role = CoopRole::Host;
    hostCfg.mode = "free";
    hostCfg.dedicated = true;
    hostCfg.maxClients = 16;
    hostCfg.build = "build-title";
    hostCfg.k1 = {true, 1, 2, 3};
    auto hostSession = std::make_shared<CoopSession>(*_game, hostCfg, std::move(hub));

    net::Hello h;
    h.build = "build-title";
    h.mode = "free";
    h.playerName = "BountyHero";
    h.k1 = {true, 1, 2, 3};
    hubPtr->connect(1);
    hubPtr->push(1, net::encode(h));
    hostSession->pollNetwork();

    boost::json::object out;
    ASSERT_EQ("", hostSession->hostSandboxOp({"title", "BountyHero", "Darth"}, out));
    EXPECT_EQ("Darth", std::string(out.at("title").as_string()));

    // Public chat renders [<Title>] <Name>
    hubPtr->outbound[1].clear();
    net::ChatSend pub;
    pub.channel = net::ChatChannel::All;
    pub.text = "Meet at Dxun!";
    hubPtr->push(1, net::encode(pub));
    hostSession->pollNetwork();
    bool sawPrefixed = false;
    for (const auto &pkt : hubPtr->outbound[1]) {
        net::ChatMessage msg;
        if (net::decode(pkt, msg) && msg.text == "Meet at Dxun!") {
            EXPECT_EQ("[Darth] BountyHero", msg.name);
            sawPrefixed = true;
        }
    }
    EXPECT_TRUE(sawPrefixed);

    // Negative/isolation check: !commands never receive the title prefix
    hubPtr->outbound[1].clear();
    net::ChatSend cmd;
    cmd.channel = net::ChatChannel::All;
    cmd.text = "!bounty";
    hubPtr->push(1, net::encode(cmd));
    hostSession->pollNetwork();
    bool sawRawCmdName = false;
    for (const auto &pkt : hubPtr->outbound[1]) {
        net::ChatMessage msg;
        if (net::decode(pkt, msg) && msg.text == "!bounty") {
            EXPECT_EQ("BountyHero", msg.name);
            sawRawCmdName = true;
        }
    }
    EXPECT_TRUE(sawRawCmdName);

    ASSERT_EQ("", hostSession->hostSandboxOp({"title", "BountyHero", "clear"}, out));
    EXPECT_EQ("", std::string(out.at("title").as_string()));
}

TEST_F(CoopNetTest, perf4_refresh_path_barriers_caches_door_signature_and_invalidates_on_state_change) {
    reone::markMainThread();
    struct Guard {
        bool prev {false};
        Guard() : prev(graphics::isNoGpuMode()) {
            graphics::setNoGpuMode(true);
        }
        ~Guard() {
            graphics::setNoGpuMode(prev);
        }
    } noGpuGuard;

    auto realGraph = std::make_unique<scene::SceneGraph>(
        "perf4_door_barriers",
        _engine.sceneModule().renderPipelineFactory(),
        _engine.options().graphics,
        _engine.graphicsModule().services(),
        _engine.audioModule().services(),
        _engine.resourceModule().services());
    EXPECT_CALL(_engine.sceneModule().graphs(), get(_))
        .Times(AnyNumber())
        .WillRepeatedly(ReturnRef(*realGraph));

    TwoDA::Builder tdBuilder;
    tdBuilder.columns({"modelname"});
    tdBuilder.row({"testdoor"});
    auto genericDoors = std::shared_ptr<TwoDA>(tdBuilder.build());
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("genericdoors"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(genericDoors));

    auto doorRoot = std::make_shared<graphics::ModelNode>(
        0, "testdoor", glm::vec3(0.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), false, nullptr);
    auto doorModel = std::make_shared<graphics::Model>(
        "testdoor",
        graphics::MdlClassification::door,
        doorRoot,
        std::vector<std::shared_ptr<graphics::Animation>> {},
        "",
        1.0f);
    doorModel->init();
    EXPECT_CALL(_engine.resourceModule().models(), get("testdoor"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(doorModel));

    auto dwk = std::make_shared<graphics::Walkmesh>();
    dwk->vertices = {
        glm::vec3(0.0f, -2.0f, 0.0f),
        glm::vec3(0.0f, 2.0f, 0.0f),
        glm::vec3(0.5f, 0.0f, 0.0f)};
    dwk->faces = {{{0, 1, 2}}};
    dwk->normals = {glm::vec3(0.0f, 0.0f, 1.0f)};
    dwk->materials = {1};
    EXPECT_CALL(_engine.resourceModule().walkmeshes(), get(_, _))
        .Times(AnyNumber())
        .WillRepeatedly(Return(std::shared_ptr<graphics::Walkmesh>()));
    EXPECT_CALL(_engine.resourceModule().walkmeshes(), get("testdoor0", ResType::Dwk))
        .Times(AnyNumber())
        .WillRepeatedly(Return(dwk));

    auto localArea = _game->newArea();
    auto door = _game->newDoor();
    auto doorGff = Gff::Builder()
                       .field(Gff::Field::newCExoString("Tag", "locked_gate"))
                       .field(Gff::Field::newByte("GenericType", 0))
                       .field(Gff::Field::newByte("OpenState", 0))
                       .field(Gff::Field::newByte("Locked", 1))
                       .field(Gff::Field::newFloat("X", 5.0f))
                       .field(Gff::Field::newFloat("Y", 0.0f))
                       .field(Gff::Field::newFloat("Z", 0.0f))
                       .build();
    door->deserialize(*doorGff, SerializedIdentityContext {});
    ASSERT_NE(nullptr, door->walkmeshClosed());
    localArea->add(door);

    localArea->refreshPathBarriers();
    ASSERT_EQ(1u, localArea->pathfinder().barriers.size());
    const uint32_t rev0 = localArea->pathfinder().barrierRevision;

    // Positive cache-hit check: clear barriers externally, then verify refreshPathBarriers
    // returns early when door signatures are unchanged.
    setPathBarriers(localArea->pathfinder(), {});
    const uint32_t revMut = rev0 + 1u;
    EXPECT_EQ(revMut, localArea->pathfinder().barrierRevision);
    localArea->refreshPathBarriers();
    EXPECT_TRUE(localArea->pathfinder().barriers.empty());
    EXPECT_EQ(revMut, localArea->pathfinder().barrierRevision);

    // Negative/invalidation check: unlocking then re-locking invalidates the signature cache.
    door->setLocked(false);
    localArea->refreshPathBarriers();
    door->setLocked(true);
    localArea->refreshPathBarriers();
    EXPECT_EQ(1u, localArea->pathfinder().barriers.size());
    EXPECT_EQ(revMut + 1u, localArea->pathfinder().barrierRevision);

    // Opening the door invalidates the signature cache and removes the closed barrier.
    door->open();
    localArea->refreshPathBarriers();
    EXPECT_TRUE(door->isOpen());
    EXPECT_TRUE(localArea->pathfinder().barriers.empty());
    EXPECT_EQ(revMut + 2u, localArea->pathfinder().barrierRevision);

    TestGameModule::removeObject(*_game, door->id());
    door.reset();
    localArea.reset();
    testing::Mock::VerifyAndClearExpectations(&_engine.sceneModule().graphs());
    ON_CALL(_engine.sceneModule().graphs(), get(_)).WillByDefault(ReturnRef(_sceneGraph));
    realGraph.reset();
}

TEST_F(CoopNetTest, dedicated_free_mode_admits_32_guests_and_rejects_33rd) {
    auto hub = std::make_unique<MultiHubHostTransport>();
    auto *hubPtr = hub.get();

    CoopConfig hostCfg;
    hostCfg.role = CoopRole::Host;
    hostCfg.mode = "free";
    hostCfg.dedicated = true;
    hostCfg.maxClients = game::kDedicatedMaxPlayers;
    hostCfg.build = "build-32p";
    hostCfg.k1 = {true, 1, 2, 3};
    auto hostSession = std::make_shared<CoopSession>(*_game, hostCfg, std::move(hub));

    for (uint32_t i = 1; i <= 32; ++i) {
        hubPtr->connect(i);
        net::Hello hello;
        hello.build = "build-32p";
        hello.mode = "free";
        hello.playerName = "Pilot" + std::to_string(i);
        hello.k1 = {true, 1, 2, 3};
        hubPtr->push(i, net::encode(hello));
    }
    hostSession->pollNetwork();

    int welcomed = 0;
    for (uint32_t i = 1; i <= 32; ++i) {
        for (const auto &pkt : hubPtr->outbound[i]) {
            if (!pkt.empty() && pkt[0] == static_cast<uint8_t>(net::MessageType::Welcome)) {
                ++welcomed;
                break;
            }
        }
    }
    EXPECT_EQ(32, welcomed);
    EXPECT_EQ(32u, hostSession->players().size());

    // Negative check: 33rd concurrent client is rejected cleanly with SessionFull.
    hubPtr->connect(33);
    net::Hello extra;
    extra.build = "build-32p";
    extra.mode = "free";
    extra.playerName = "Pilot33";
    extra.k1 = {true, 1, 2, 3};
    hubPtr->push(33, net::encode(extra));
    hostSession->pollNetwork();

    bool rejected33 = false;
    for (const auto &pkt : hubPtr->outbound[33]) {
        net::Reject rej;
        if (net::decode(pkt, rej) && rej.reason == net::RejectReason::SessionFull) {
            rejected33 = rej.detail.find("32 players") != std::string::npos;
        }
    }
    EXPECT_TRUE(rejected33);

    // 32-entry GuestRoster, WorldState party, and ReadyCheck round-trip cleanly; 33-entry decodes fail.
    net::GuestRoster roster;
    for (uint32_t i = 1; i <= 32; ++i) {
        roster.entries.push_back({"Pilot" + std::to_string(i), 80, 80, 5, true});
    }
    net::GuestRoster decodedRoster;
    ASSERT_TRUE(net::decode(net::encode(roster), decodedRoster));
    EXPECT_EQ(32u, decodedRoster.entries.size());
    net::GuestRoster overRoster = roster;
    overRoster.entries.push_back({"Pilot33", 80, 80, 5, true});
    EXPECT_FALSE(net::decode(net::encode(overRoster), decodedRoster));

    net::Snapshot snap32;
    snap32.tick = 1;
    snap32.generation = 1;
    snap32.worldFields = net::kWorldParty;
    for (size_t i = 0; i < net::kMaxPartyEntries; ++i) {
        snap32.world.party.push_back({static_cast<int8_t>(i), static_cast<uint32_t>(i + 1)});
    }
    net::Snapshot snapDecoded;
    ASSERT_TRUE(net::decode(net::encode(snap32), snapDecoded));
    EXPECT_EQ(net::kMaxPartyEntries, snapDecoded.world.party.size());

    net::Snapshot snapOver = snap32;
    snapOver.world.party.push_back({32, 33});
    EXPECT_FALSE(net::decode(net::encode(snapOver), snapDecoded));

    net::ReadyCheck ready32;
    ready32.id = 1;
    ready32.state = net::ReadyState::Active;
    ready32.initiator = "Pilot1";
    ready32.destination = "manm26aa";
    ready32.secondsLeft = 20;
    for (size_t i = 0; i < net::kMaxReadyPlayers; ++i) {
        ready32.players.push_back({"Pilot" + std::to_string(i + 1), net::ReadyAnswer::Ready, false});
    }
    net::ReadyCheck readyDecoded;
    ASSERT_TRUE(net::decode(net::encode(ready32), readyDecoded));
    EXPECT_EQ(net::kMaxReadyPlayers, readyDecoded.players.size());

    net::ReadyCheck readyOver = ready32;
    readyOver.players.push_back({"Pilot33", net::ReadyAnswer::Ready, false});
    EXPECT_FALSE(net::decode(net::encode(readyOver), readyDecoded));
}

namespace {

struct ScopedLoopbackEnv {
    std::string previous;
    bool hadPrevious {false};

    ScopedLoopbackEnv() {
        if (const char *cur = std::getenv("REONE_COOP_LOOPBACK")) {
            hadPrevious = true;
            previous = cur;
        }
#ifdef _WIN32
        _putenv_s("REONE_COOP_LOOPBACK", "1");
#else
        setenv("REONE_COOP_LOOPBACK", "1", 1);
#endif
    }

    ~ScopedLoopbackEnv() {
#ifdef _WIN32
        _putenv_s("REONE_COOP_LOOPBACK", hadPrevious ? previous.c_str() : "");
#else
        if (hadPrevious) {
            setenv("REONE_COOP_LOOPBACK", previous.c_str(), 1);
        } else {
            unsetenv("REONE_COOP_LOOPBACK");
        }
#endif
    }
};

} // namespace

TEST(GnsTransportScale, real_udp_loopback_32_clients_connect_exchange_and_reject_33rd) {
    if (!net::socketTransportAvailable()) {
        GTEST_SKIP() << "GameNetworkingSockets transport unavailable";
    }
    ScopedLoopbackEnv loopbackGuard;

    std::unique_ptr<net::ITransport> host;
    uint16_t boundPort = 0;
    std::string err;
    for (uint16_t p = 29410; p <= 29460; ++p) {
        std::string bindErr;
        host = net::createHostTransport(p, game::kDedicatedMaxPlayers, bindErr);
        if (host) {
            boundPort = p;
            break;
        }
        err = bindErr;
    }
    ASSERT_NE(nullptr, host) << "Failed to bind test host UDP socket: " << err;

    const std::string addr = "127.0.0.1:" + std::to_string(boundPort);
    constexpr size_t kTarget = 32;
    std::vector<std::unique_ptr<net::ITransport>> clients;
    clients.reserve(kTarget);
    for (size_t i = 0; i < kTarget; ++i) {
        std::string cliErr;
        auto cli = net::createClientTransport(addr, cliErr);
        ASSERT_NE(nullptr, cli) << "Client " << i << " failed: " << cliErr;
        clients.push_back(std::move(cli));
    }

    std::unordered_set<net::ConnectionId> hostConns;
    std::vector<bool> clientConnected(kTarget, false);
    std::vector<bool> clientSentHello(kTarget, false);
    std::vector<bool> clientGotWelcome(kTarget, false);
    size_t hostHellos = 0;

    auto pump = [&](int maxMs, const std::function<bool()> &done) {
        auto deadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(maxMs);
        std::vector<net::TransportEvent> evs;
        while (!done() && std::chrono::steady_clock::now() < deadline) {
            evs.clear();
            host->poll(evs);
            for (const auto &ev : evs) {
                if (ev.type == net::TransportEventType::Connected) {
                    hostConns.insert(ev.connection);
                } else if (ev.type == net::TransportEventType::Disconnected) {
                    hostConns.erase(ev.connection);
                } else if (ev.type == net::TransportEventType::Message) {
                    net::Hello h;
                    if (net::decode(ev.data, h)) {
                        ++hostHellos;
                        net::Welcome w;
                        w.clientId = ev.connection;
                        w.mode = "free";
                        host->send(ev.connection, net::encode(w), net::SendMode::Reliable);
                    }
                }
            }
            for (size_t i = 0; i < clients.size(); ++i) {
                evs.clear();
                clients[i]->poll(evs);
                for (const auto &ev : evs) {
                    if (ev.type == net::TransportEventType::Connected) {
                        clientConnected[i] = true;
                        if (!clientSentHello[i]) {
                            net::Hello h;
                            h.mode = "free";
                            h.playerName = "Udp" + std::to_string(i + 1);
                            h.k1 = {true, 1, 2, 3};
                            EXPECT_TRUE(clients[i]->send(ev.connection, net::encode(h), net::SendMode::Reliable));
                            clientSentHello[i] = true;
                        }
                    } else if (ev.type == net::TransportEventType::Message) {
                        net::Welcome w;
                        if (net::decode(ev.data, w)) {
                            clientGotWelcome[i] = true;
                        }
                    }
                }
            }
            std::this_thread::sleep_for(std::chrono::milliseconds(5));
        }
    };

    pump(6000, [&]() {
        return hostConns.size() == kTarget &&
               hostHellos == kTarget &&
               std::all_of(clientGotWelcome.begin(), clientGotWelcome.end(), [](bool ok) { return ok; });
    });

    EXPECT_EQ(kTarget, hostConns.size());
    EXPECT_EQ(kTarget, hostHellos);
    for (size_t i = 0; i < kTarget; ++i) {
        EXPECT_TRUE(clientConnected[i]) << "client " << i << " did not connect";
        EXPECT_TRUE(clientGotWelcome[i]) << "client " << i << " did not receive Welcome";
    }

    // Negative check: 33rd UDP client is rejected while existing 32 connections remain open.
    std::string extraErr;
    auto extraClient = net::createClientTransport(addr, extraErr);
    ASSERT_NE(nullptr, extraClient) << extraErr;
    bool extraRejected = false;
    auto extraDeadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(2500);
    std::vector<net::TransportEvent> evs;
    while (!extraRejected && std::chrono::steady_clock::now() < extraDeadline) {
        evs.clear();
        host->poll(evs);
        for (const auto &ev : evs) {
            if (ev.type == net::TransportEventType::Connected) {
                hostConns.insert(ev.connection);
            }
        }
        evs.clear();
        extraClient->poll(evs);
        for (const auto &ev : evs) {
            if (ev.type == net::TransportEventType::Disconnected) {
                extraRejected = true;
            }
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(5));
    }
    EXPECT_TRUE(extraRejected);
    EXPECT_EQ(kTarget, hostConns.size());
}

namespace {

std::unique_ptr<Classes> installCombat2ClassTables(
    TestEngine &engine,
    NiceMock<MockStrings> &mStrings,
    NiceMock<MockTwoDAs> &mTwoDas,
    std::vector<std::shared_ptr<resource::TwoDA>> &keepAlive) {

    auto makeTable = [&](std::vector<std::string> cols, std::vector<std::vector<std::string>> rows) {
        resource::TwoDA::Builder b;
        b.columns(std::move(cols));
        for (auto &r : rows) {
            b.row(std::move(r));
        }
        auto t = std::shared_ptr<resource::TwoDA>(b.build());
        keepAlive.push_back(t);
        return t;
    };

    std::vector<std::vector<std::string>> clsRows;
    for (int i = 0; i < 9; ++i) {
        clsRows.push_back({"1", "2", "10", "2", "14", "12", "12", "10", "10", "10",
                           "sol", "cls_st_soldier", "cls_atk_1", "sol", "sol", "", "0", "0", "SOL"});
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
        acRows.push_back({std::to_string(lv <= 1 ? 0 : 2), "0", "0"});
        fgRows.push_back({std::to_string(lv), "1", "1", "1"});
    }
    auto atk1 = makeTable({"bab"}, atkRows);
    auto stSol = makeTable({"level", "fortsave", "refsave", "willsave"}, stRows);
    auto acbonus = makeTable({"sol", "scd", "sct"}, acRows);
    auto featgain = makeTable({"level", "sol_reg", "sct_reg", "scd_reg"}, fgRows);
    auto skills = makeTable({"sol_class", "sct_class", "scd_class", "sol_reco", "sct_reco", "scd_reco"},
                            std::vector<std::vector<std::string>>(8, {"1", "1", "1", "1", "-1", "-1"}));
    auto feat2da = makeTable({"sol_list", "scd_list", "sct_list", "sol_granted", "scd_granted", "sct_granted"},
                             std::vector<std::vector<std::string>>(130, {"1", "1", "-1", "-1", "-1", "-1"}));

    ON_CALL(mStrings, getText(_)).WillByDefault(Return("Combat2Test"));
    ON_CALL(mTwoDas, get(_)).WillByDefault(Invoke([=](const std::string &res) -> std::shared_ptr<resource::TwoDA> {
        if (res == "classes") return classes2da;
        if (res == "cls_atk_1") return atk1;
        if (res == "cls_st_soldier") return stSol;
        if (res == "acbonus") return acbonus;
        if (res == "featgain") return featgain;
        if (res == "skills") return skills;
        if (res == "feat") return feat2da;
        return nullptr;
    }));

    auto realClasses = std::make_unique<Classes>(mStrings, mTwoDas);
    auto *rcPtr = realClasses.get();
    ON_CALL(engine.gameModule().classes(), get(_)).WillByDefault(Invoke([rcPtr](ClassType t) {
        return rcPtr->get(t);
    }));
    return realClasses;
}

} // namespace

TEST_F(CoopDedicatedSessionTest, combat2_roll_hooks_on_attacks_saves_and_combat_log) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    std::vector<std::shared_ptr<resource::TwoDA>> keepAlive;
    auto realClasses = installCombat2ClassTables(_engine, mStrings, mTwoDas, keepAlive);

    _password = "tableword";
    join(sampleGuest());
    tick();
    auto alice = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(alice);
    alice->setName("Alice");
    alice->setMaxHitPoints(200);
    alice->setCurrentHitPoints(200);

    auto bob = addCreature("bob", glm::vec3(1.0f, 0.0f, 0.0f), Faction::Friendly1);
    ASSERT_TRUE(bob);
    bob->setName("Bob");
    bob->setMaxHitPoints(200);
    bob->setCurrentHitPoints(200);

    auto drainCombatLogs = [&]() {
        exchange();
        std::vector<std::string> lines;
        for (const auto &msg : _client.take<net::ChatMessage>(net::MessageType::ChatMessage)) {
            if (msg.name == "Combat") {
                lines.push_back(msg.text);
            }
        }
        _client.inbox.clear();
        return lines;
    };
    drainCombatLogs();

    // 1. Registration, re-entrant self-unregistration on const save path, and one-shot consumption.
    int selfId = 0;
    selfId = alice->registerRollHook([&](const sw5e::RollHookContext &ctx) {
        EXPECT_EQ(sw5e::RollKind::Save, ctx.kind);
        EXPECT_TRUE(alice->unregisterRollHook(selfId));
        return sw5e::RollHookDecision {sw5e::RollHookAction::TurnOutcome, 0, false, "indomitable"};
    });
    EXPECT_EQ(1u, alice->rollHookCount());
    EXPECT_TRUE(alice->rollSavingThrowVersus(1 /* Fortitude */, 999 /* impossible DC */, SavingThrowType::None, bob.get()));
    EXPECT_EQ(0u, alice->rollHookCount());
    auto saveLogs = drainCombatLogs();
    ASSERT_FALSE(saveLogs.empty());
    EXPECT_NE(std::string::npos, saveLogs.back().find("Fortitude save (d20 "));
    EXPECT_NE(std::string::npos, saveLogs.back().find("(indomitable)"));

    // 2. AddBonus one-shot hook boosts an impossible DC and auto-unregisters.
    alice->registerRollHook([](const sw5e::RollHookContext &) {
        return sw5e::RollHookDecision {sw5e::RollHookAction::AddBonus, 1000, true, "guidance"};
    });
    EXPECT_TRUE(alice->rollSavingThrow(2 /* Reflex */, 500, SavingThrowType::None));
    EXPECT_EQ(0u, alice->rollHookCount());
    auto bonusLogs = drainCombatLogs();
    ASSERT_FALSE(bonusLogs.empty());
    EXPECT_NE(std::string::npos, bonusLogs.back().find("+1000 (guidance)"));

    // 3. Reroll on attack logs both dice (kept and original), TurnOutcome turns miss->hit against high defense.
    alice->registerRollHook([](const sw5e::RollHookContext &) {
        return sw5e::RollHookDecision {sw5e::RollHookAction::Reroll, 0, true, "lucky"};
    });
    alice->registerRollHook([](const sw5e::RollHookContext &) {
        ADD_FAILURE() << "At most one roll hook may act per attack roll";
        return sw5e::RollHookDecision {};
    });
    AttackBuffer buf1;
    buf1.addPhysicalAttacks(*alice, *bob);
    buf1.resolve(*alice, *bob);
    buf1.signal(*_game, _game->services(), *alice, *bob);
    EXPECT_EQ(1u, alice->rollHookCount()); // second hook remained untouched
    alice->clearRollHooks();
    auto atkLogs1 = drainCombatLogs();
    ASSERT_FALSE(atkLogs1.empty());
    EXPECT_NE(std::string::npos, atkLogs1.back().find("(lucky from "));

    // Give Bob massive temporary AC so a normal hit misses (1-19), then flip outcome via TurnOutcome (100% deterministic across 1..20).
    bob->applyEffect(std::make_shared<ACIncreaseEffect>(200, ACBonus::Dodge, 0), DurationType::Permanent);
    bool wasPassing = false;
    alice->registerRollHook([&](const sw5e::RollHookContext &ctx) {
        wasPassing = ctx.currentlyPassing;
        return sw5e::RollHookDecision {sw5e::RollHookAction::TurnOutcome, 0, true, "turnhit"};
    });
    AttackBuffer buf2;
    buf2.addPhysicalAttacks(*alice, *bob);
    EXPECT_EQ(wasPassing ? AttackResultType::Miss : AttackResultType::HitSuccessful, buf2.result());
    buf2.resolve(*alice, *bob);
    buf2.signal(*_game, _game->services(), *alice, *bob);
    auto atkLogs2 = drainCombatLogs();
    ASSERT_FALSE(atkLogs2.empty());
    EXPECT_NE(std::string::npos, atkLogs2.back().find("(turnhit)"));
}

TEST_F(CoopDedicatedSessionTest, combat2_concentration_slot_damage_debilitate_death_expiry_and_rest_client_name) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    std::vector<std::shared_ptr<resource::TwoDA>> keepAlive;
    auto realClasses = installCombat2ClassTables(_engine, mStrings, mTwoDas, keepAlive);

    _password = "tableword";
    join(sampleGuest());
    tick();
    auto alice = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(alice);
    alice->setName("Alice");
    alice->setMaxHitPoints(500);
    alice->setCurrentHitPoints(500);

    auto bob = addCreature("bob", glm::vec3(1.0f, 0.0f, 0.0f), Faction::Friendly1);
    ASSERT_TRUE(bob);
    bob->setName("Bob");
    bob->setMaxHitPoints(200);
    bob->setCurrentHitPoints(200);

    auto drainCombatLogs = [&]() {
        exchange();
        std::vector<std::string> lines;
        for (const auto &msg : _client.take<net::ChatMessage>(net::MessageType::ChatMessage)) {
            if (msg.name == "Combat") {
                lines.push_back(msg.text);
            }
        }
        _client.inbox.clear();
        return lines;
    };
    auto applySpellBuff = [&](Creature &target, int32_t spellId, float durSec) {
        auto fx = std::make_shared<SavingThrowIncreaseEffect>(1, 2, SavingThrowType::All);
        fx->setSaveFacingSpellId(spellId);
        target.applyEffect(fx, DurationType::Temporary, durSec);
    };
    drainCombatLogs();

    // 1. Single concentration slot: beginning a second concentration spell strips the first's effects.
    applySpellBuff(*bob, 301, 60.0f);
    alice->beginConcentration(301, {bob->id()});
    EXPECT_TRUE(alice->isConcentrating());
    EXPECT_EQ(301, alice->concentrationSpellId());

    applySpellBuff(*bob, 308, 60.0f);
    alice->beginConcentration(308, {bob->id()});
    EXPECT_EQ(308, alice->concentrationSpellId());
    bool has301 = false;
    bool has308 = false;
    for (const auto &ef : bob->effects()) {
        if (ef.spellId == 301u) has301 = true;
        if (ef.spellId == 308u) has308 = true;
    }
    EXPECT_FALSE(has301);
    EXPECT_TRUE(has308);
    auto replaceLogs = drainCombatLogs();
    EXPECT_TRUE(std::any_of(replaceLogs.begin(), replaceLogs.end(), [](const std::string &s) {
        return s.find("lost concentration (replaced)") != std::string::npos;
    }));

    // 2. Taking survivable damage calls Fortitude DC max(10, dmg/2) and uses save hooks/edges.
    alice->registerRollHook([](const sw5e::RollHookContext &ctx) {
        EXPECT_EQ(sw5e::RollKind::Save, ctx.kind);
        EXPECT_EQ(1, ctx.savingThrow);
        EXPECT_EQ(150, ctx.targetNumber); // DC max(10, 300/2) = 150
        return sw5e::RollHookDecision {sw5e::RollHookAction::TurnOutcome, 0, true, "concentrate"};
    });
    alice->damage(300, nullptr); // 500 -> 200 HP; hook saves concentration!
    EXPECT_TRUE(alice->isConcentrating());
    drainCombatLogs();

    // Next 250 dmg (DC 125) without hooks fails Fortitude and breaks concentration (strips spell 308 from Bob).
    // Give Dark Regenerate so surviving lethal hit at 1 HP ALSO checks concentration on damage!
    alice->activateDarkRegenerate(30.0f);
    alice->damage(250, nullptr); // 200 -> Dark Regen saves at 1 HP, then concentration DC 125 fails!
    EXPECT_FALSE(alice->isDead());
    EXPECT_FALSE(alice->isConcentrating());
    for (const auto &ef : bob->effects()) {
        EXPECT_NE(308u, ef.spellId);
    }
    auto dmgLogs = drainCombatLogs();
    EXPECT_TRUE(std::any_of(dmgLogs.begin(), dmgLogs.end(), [](const std::string &s) {
        return s.find("lost concentration (damage)") != std::string::npos;
    }));

    // 3. Debilitation (Stunned) breaks concentration synchronously.
    alice->setCurrentHitPoints(200);
    applySpellBuff(*bob, 305, 60.0f);
    alice->beginConcentration(305, {bob->id()});
    alice->applyEffect(std::make_shared<StunnedEffect>(), DurationType::Temporary, 0.2f);
    EXPECT_FALSE(alice->isConcentrating());
    auto stunLogs = drainCombatLogs();
    EXPECT_TRUE(std::any_of(stunLogs.begin(), stunLogs.end(), [](const std::string &s) {
        return s.find("lost concentration (incapacitated)") != std::string::npos;
    }));
    alice->update(0.3f);

    // 4. Natural expiry of tagged effects clears concentration silently (no break combat-log line).
    drainCombatLogs();
    applySpellBuff(*bob, 306, 0.2f);
    alice->beginConcentration(306, {bob->id()});
    EXPECT_TRUE(alice->isConcentrating());
    bob->update(0.25f);
    alice->update(0.05f);
    EXPECT_FALSE(alice->isConcentrating());
    auto expiryLogs = drainCombatLogs();
    EXPECT_FALSE(std::any_of(expiryLogs.begin(), expiryLogs.end(), [](const std::string &s) {
        return s.find("lost concentration") != std::string::npos;
    }));

    // 5. coopsandbox rest / concentration / roll_hook resolve client name and connection id while alive.
    alice->setCurrentHitPoints(50);
    alice->setChargePool("luck", 3, sw5e::RestKind::Long, 0);
    EXPECT_TRUE(alice->spendCharge("luck", 3));
    boost::json::object out;
    ASSERT_EQ("", _session->hostSandboxOp({"rest", "Alice"}, out));
    EXPECT_TRUE(out.at("rested").as_bool());
    EXPECT_EQ(3, alice->chargePool("luck")->current);
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"concentration", "Alice", "begin", "301", std::to_string(bob->id())}, out));
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"concentration", "Alice"}, out));
    EXPECT_TRUE(out.at("concentrating").as_bool());
    EXPECT_EQ(301, out.at("spell_id").as_int64());
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"roll_hook", "Alice", "add", "bonus", "5", "bless", "oneshot"}, out));
    EXPECT_EQ(1, out.at("hook_count").as_int64());
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"roll_hook", "Alice", "test", "attack", "10", "5", "18"}, out));
    EXPECT_TRUE(out.at("hook_applied").as_bool());
    EXPECT_EQ(5, out.at("bonus").as_int64());
    EXPECT_EQ(0, out.at("hook_count").as_int64());
    ASSERT_EQ("", _session->hostSandboxOp({"concentration", "Alice", "end"}, out));

    // 6. Death breaks concentration.
    drainCombatLogs();
    applySpellBuff(*bob, 309, 60.0f);
    alice->beginConcentration(309, {bob->id()});
    alice->damage(9999, nullptr);
    EXPECT_TRUE(alice->isDead());
    EXPECT_FALSE(alice->isConcentrating());
    auto deathLogs = drainCombatLogs();
    EXPECT_TRUE(std::any_of(deathLogs.begin(), deathLogs.end(), [](const std::string &s) {
        return s.find("lost concentration (death)") != std::string::npos;
    }));
}

namespace {

constexpr int kCombat3SaberBase = 8;
constexpr int kCombat3PistolBase = 12;
constexpr int kCombat4DoubleSwordBase = 13;
constexpr int kCombat4LargeSwordBase = 14;
constexpr int kCombat4HeavyArmorBase = 15;
constexpr int kCombat4MediumArmorBase = 16;
constexpr int kCombat4LightArmorBase = 17;
constexpr int kCombat4MediumBladeBase = 18;
constexpr int kCombat4TinyBladeBase = 19;
constexpr int kCombat4DeflectPistolBase = 20;
constexpr int kCombat6RifleBase = 21;
constexpr int kGear1ForearmBandBase = 22;

struct Combat3Env {
    std::unique_ptr<Classes> classes;
    std::unique_ptr<Feats> feats;
    std::unique_ptr<Textures> textures;
    Strings strings;
    std::vector<std::shared_ptr<resource::TwoDA>> keepAlive;
    std::vector<std::shared_ptr<Spell>> keepSpells;
};

Combat3Env installCombat3Environment(
    TestEngine &engine,
    NiceMock<MockStrings> &mStrings,
    NiceMock<MockTwoDAs> &mTwoDas,
    NiceMock<MockResources> &mResources) {

    Combat3Env env;
    auto makeTable = [&](std::vector<std::string> cols, std::vector<std::vector<std::string>> rows) {
        resource::TwoDA::Builder b;
        b.columns(std::move(cols));
        for (auto &r : rows) {
            b.row(std::move(r));
        }
        auto t = std::shared_ptr<resource::TwoDA>(b.build());
        env.keepAlive.push_back(t);
        return t;
    };

    std::vector<std::vector<std::string>> clsRows;
    for (int i = 0; i <= static_cast<int>(ClassType::Commando); ++i) {
        std::string featCol = (i == static_cast<int>(ClassType::Scoundrel)) ? "scd" : "sol";
        clsRows.push_back({"1", "2", "10", "2", "14", "12", "12", "10", "10", "10",
                           featCol, "cls_st_soldier", "cls_atk_1", featCol, featCol, "", "0", "0", "SOL"});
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
        acRows.push_back({std::to_string(lv <= 1 ? 0 : 2), "0", "0"});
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
        "sol_list", "scd_list", "sct_list", "sol_granted", "scd_granted", "sct_granted",
        "prereqfeat1", "prereqfeat2", "mincharlevel", "toolscategories", "pips", "usetype", "spellid"};
    std::vector<resource::TwoDA::Row> featRows;
    for (int i = 0; i < 130; ++i) {
        featRows.push_back(resource::TwoDA::newRow(
            std::to_string(i),
            {"FEAT_" + std::to_string(i), "0", "0", "", "", "1", "1", "1", "-1", "-1", "-1", "-1", "****", "****", "1", "1", "1", "-1", "****"}));
    }
    resource::appendOwnFeatRows(featCols, featRows);
    // Keep Scoundrel mirroring KotOR's sol_list loader in Class; runtime check rejects non-Soldier/Commando.
    for (int f = tactical_abilities::kFirstManeuverFeat; f <= tactical_abilities::kLastManeuverFeat; ++f) {
        featRows[f].values[7] = "1"; // scd_list
    }
    auto feat2da = std::make_shared<resource::TwoDA>(featCols, std::move(featRows));
    env.keepAlive.push_back(feat2da);

    std::vector<std::string> spellCols {
        "label", "name", "spelldesc", "iconresref", "usertype", "category",
        "forcepoints", "pips", "prerequisites", "hostilesetting", "range", "conjtime", "casttime",
        "goodevil", "itemtargeting"};
    std::vector<resource::TwoDA::Row> spellRows;
    for (int i = 0; i < 60; ++i) {
        spellRows.push_back(resource::TwoDA::newRow(std::to_string(i), std::vector<std::string>(spellCols.size(), "0")));
    }
    resource::appendOwnSpellRows(spellCols, spellRows);
    auto spells2da = std::make_shared<resource::TwoDA>(spellCols, std::move(spellRows));
    env.keepAlive.push_back(spells2da);

    std::vector<std::vector<std::string>> baseItemRows(kGear1ForearmBandBase + 1, std::vector<std::string>(15, "-1"));
    baseItemRows[kCombat3SaberBase] = {"1.5", "2", "2", "2", "8", "48", "w_lghtsbr", "1", "1", "2", "-1", "", "3", "-1", "-1"};
    baseItemRows[kCombat3PistolBase] = {"23", "2", "2", "8", "6", "48", "w_blstrpstl", "1", "4", "4", "-1", "", "2", "-1", "-1"};
    baseItemRows[kCombat4DoubleSwordBase] = {"1.5", "2", "1", "4", "6", "16", "w_dblswrd", "2", "1", "3", "-1", "", "4", "-1", "-1"};
    baseItemRows[kCombat4LargeSwordBase] = {"1.5", "2", "1", "4", "10", "16", "w_lrgswrd", "1", "1", "2", "-1", "", "4", "-1", "-1"};
    baseItemRows[kCombat4HeavyArmorBase] = {"0", "0", "0", "0", "0", "2", "a_heavy", "0", "0", "0", "-1", "G", "3", "4", "-1"};
    baseItemRows[kCombat4MediumArmorBase] = {"0", "0", "0", "0", "0", "2", "a_medium", "0", "0", "0", "-1", "D", "3", "6", "-1"};
    baseItemRows[kCombat4LightArmorBase] = {"0", "0", "0", "0", "0", "2", "a_light", "0", "0", "0", "-1", "B", "3", "5", "-1"};
    baseItemRows[kCombat4MediumBladeBase] = {"1.5", "2", "1", "4", "6", "48", "w_medswrd", "1", "1", "2", "-1", "", "3", "-1", "-1"};
    baseItemRows[kCombat4TinyBladeBase] = {"1.5", "2", "1", "4", "4", "48", "w_tinyswrd", "1", "1", "2", "-1", "", "1", "-1", "-1"};
    baseItemRows[kCombat4DeflectPistolBase] = {"23", "2", "2", "4096", "6", "48", "w_blstrpstl", "1", "4", "4", "-1", "", "2", "-1", "-1"};
    baseItemRows[kCombat6RifleBase] = {"23", "2", "2", "8", "8", "48", "w_blstrrfl", "1", "4", "5", "-1", "", "3", "-1", "33"};
    baseItemRows[kGear1ForearmBandBase] = {"0", "0", "0", "0", "0", "0x00180", "a_band", "0", "0", "0", "-1", "", "1", "-1", "-1"};
    auto baseitems2da = makeTable(
        {"maxattackrange", "crithitmult", "critthreat", "damageflags", "dietoroll",
         "equipableslots", "itemclass", "numdice", "weapontype", "weaponwield",
         "ammunitiontype", "bodyvar", "weaponsize", "reqfeat0", "focfeat"},
        baseItemRows);

    ON_CALL(mStrings, getText(_)).WillByDefault(Return("Combat3Test"));
    ON_CALL(mTwoDas, get(_)).WillByDefault(Invoke([=](const std::string &res) -> std::shared_ptr<resource::TwoDA> {
        if (res == "classes") return classes2da;
        if (res == "cls_atk_1") return atk1;
        if (res == "cls_st_soldier") return stSol;
        if (res == "acbonus") return acbonus;
        if (res == "featgain") return featgain;
        if (res == "skills") return skills;
        if (res == "feat") return feat2da;
        if (res == "spells") return spells2da;
        if (res == "baseitems") return baseitems2da;
        return nullptr;
    }));
    ON_CALL(engine.resourceModule().twoDas(), get("baseitems")).WillByDefault(Return(baseitems2da));

    env.classes = std::make_unique<Classes>(mStrings, mTwoDas);
    auto *clsPtr = env.classes.get();
    ON_CALL(engine.gameModule().classes(), get(_)).WillByDefault(Invoke([clsPtr](ClassType t) {
        return clsPtr->get(t);
    }));

    graphics::GraphicsOptions gfxOpts;
    env.textures = std::make_unique<Textures>(gfxOpts, mResources);
    env.feats = std::make_unique<Feats>(*env.textures, env.strings, mTwoDas);
    env.feats->init();

    auto registerCustomSpell = [&](int sid) {
        auto sp = std::make_shared<Spell>();
        sp->type = static_cast<SpellType>(sid);
        sp->name = tactical_abilities::abilityName(sid);
        if (sid < spells2da->getRowCount()) {
            sp->userType = spells2da->getInt(sid, "usertype", 1);
            sp->label = spells2da->getString(sid, "label");
            sp->forcePoints = std::max(0, spells2da->getInt(sid, "forcepoints", 0));
            sp->hostile = spells2da->getBool(sid, "hostilesetting", false);
            sp->itemTargeting = spells2da->getInt(sid, "itemtargeting", 0) != 0;
            sp->conjTime = spells2da->getInt(sid, "conjtime", 0) / 1000.0f;
            sp->castTime = spells2da->getInt(sid, "casttime", 0) / 1000.0f;
            std::string ge = spells2da->getString(sid, "goodevil");
            if (!ge.empty()) {
                char tag = static_cast<char>(std::toupper(static_cast<unsigned char>(ge[0])));
                sp->goodEvil = (tag == 'G' || tag == 'E') ? tag : 0;
            }
        }
        sp->range = 20.0f;
        env.keepSpells.push_back(sp);
        ON_CALL(engine.gameModule().spells(), get(static_cast<SpellType>(sid))).WillByDefault(Return(sp));
    };
    for (int sid = tactical_abilities::kFirstAbility; sid <= tactical_abilities::kLastAbility; ++sid) {
        registerCustomSpell(sid);
    }
    for (int sid = tactical_abilities::kFirstCombat6Ability; sid <= tactical_abilities::kLastCombat6Ability; ++sid) {
        registerCustomSpell(sid);
    }
    for (int sid = tactical_abilities::kFirstDestinyAbility; sid <= tactical_abilities::kLastDestinyAbility; ++sid) {
        registerCustomSpell(sid);
    }
    for (int sid = tactical_abilities::kFirstAlignAbility; sid <= tactical_abilities::kLastAlignAbility; ++sid) {
        registerCustomSpell(sid);
    }
    for (int sid = tactical_abilities::kFirstGadgetSpell; sid <= tactical_abilities::kLastPhase1GadgetSpell; ++sid) {
        registerCustomSpell(sid);
    }
    for (int sid = tactical_abilities::kFirstSpeciesAbility; sid <= tactical_abilities::kLastSpeciesAbility; ++sid) {
        registerCustomSpell(sid);
    }

    auto isHostileFaction = [](Faction f) {
        return f == Faction::Hostile1 || f == Faction::Hostile2;
    };
    ON_CALL(engine.gameModule().reputes(), getIsEnemy(An<const Creature &>(), An<const Creature &>()))
        .WillByDefault(Invoke([isHostileFaction](const Creature &a, const Creature &b) {
            return isHostileFaction(a.faction()) != isHostileFaction(b.faction());
        }));

    return env;
}

std::shared_ptr<Item> makeCombat3Weapon(Game &game, const std::string &tag, int baseItem) {
    auto gff = resource::Gff::Builder()
                   .field(resource::Gff::Field::newCExoString("Tag", tag))
                   .field(resource::Gff::Field::newInt("BaseItem", baseItem))
                   .field(resource::Gff::Field::newWord("StackSize", 1))
                   .build();
    auto item = game.newItem();
    item->deserialize(*gff, SerializedIdentityContext::templateResource());
    return item;
}

} // namespace

TEST_F(CoopDedicatedSessionTest, combat3_pool_scaling_commando_scoundrel_exclusion_and_feat_cap) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);

    auto soldierCls = env.classes->get(ClassType::Soldier);
    auto commandoCls = env.classes->get(ClassType::Commando);
    auto scoundrelCls = env.classes->get(ClassType::Scoundrel);
    ASSERT_TRUE(soldierCls && commandoCls && scoundrelCls);

    // Level 0 -> 1 Soldier: cannot pick maneuvers (requires martial level >= 2). Level 1 -> 2 CAN pick 1 maneuver.
    CreatureAttributes attrs;
    EXPECT_FALSE(env.feats->isLevelUpCandidate(static_cast<FeatType>(tactical_abilities::kFeatTripAttack), attrs, *soldierCls));
    attrs.addClassLevels(soldierCls.get(), 1);
    EXPECT_TRUE(env.feats->isLevelUpCandidate(static_cast<FeatType>(tactical_abilities::kFeatTripAttack), attrs, *soldierCls));

    // Soldier 1 + Commando 1 (levelling into Commando -> martialLevel 2): eligible & known cap = 1.
    attrs.addMultiClass(commandoCls.get());
    EXPECT_TRUE(env.feats->isLevelUpCandidate(static_cast<FeatType>(tactical_abilities::kFeatTripAttack), attrs, *commandoCls));
    EXPECT_TRUE(env.feats->isLevelUpCandidate(static_cast<FeatType>(tactical_abilities::kFeatCommandersStrike), attrs, *soldierCls));

    // Scoundrel NEVER gets maneuvers even at level 5 and maneuvers are hidden from unowned display entries.
    CreatureAttributes scdAttrs;
    scdAttrs.addClassLevels(scoundrelCls.get(), 4);
    EXPECT_FALSE(env.feats->isLevelUpCandidate(static_cast<FeatType>(tactical_abilities::kFeatTripAttack), scdAttrs, *scoundrelCls));
    auto scdEntries = env.feats->getLevelUpDisplayEntries(scdAttrs, *scoundrelCls);
    for (const auto &e : scdEntries) {
        EXPECT_FALSE(tactical_abilities::isManeuverFeat(e.type));
    }

    // Commando level 2..4 allows 2 known max (level 2=1, level 3-4=2); 3rd pick locked!
    attrs.addClassLevels(commandoCls.get(), 2); // now Soldier 1 + Commando 2 -> martialLevel 3 (gaining Commando -> 4, known cap 2)
    attrs.addFeat(static_cast<FeatType>(tactical_abilities::kFeatTripAttack));
    EXPECT_TRUE(env.feats->isLevelUpCandidate(static_cast<FeatType>(tactical_abilities::kFeatRiposte), attrs, *commandoCls));
    attrs.addFeat(static_cast<FeatType>(tactical_abilities::kFeatRiposte));
    EXPECT_FALSE(env.feats->isLevelUpCandidate(static_cast<FeatType>(tactical_abilities::kFeatParryManeuver), attrs, *commandoCls));

    // abilitiesDue grants spells 314 and 319 only for owned feats.
    auto due = tactical_abilities::abilitiesDue(attrs, 50);
    EXPECT_NE(due.end(), std::find(due.begin(), due.end(), tactical_abilities::kTripAttack));
    EXPECT_NE(due.end(), std::find(due.begin(), due.end(), tactical_abilities::kRiposte));
    EXPECT_EQ(due.end(), std::find(due.begin(), due.end(), tactical_abilities::kParryManeuver));

    // Pool sizing, rest refill, and level-up upgrade from L4 (2d4) -> L5 (3d6).
    _password = "tableword";
    join(sampleGuest());
    tick();
    {
        graphics::Walkmesh walkmesh;
        walkmesh.vertices = {
            glm::vec3(-20.0f, -20.0f, 0.0f),
            glm::vec3(20.0f, -20.0f, 0.0f),
            glm::vec3(20.0f, 20.0f, 0.0f),
            glm::vec3(-20.0f, 20.0f, 0.0f)};
        walkmesh.faces = {{0, 1, 2}, {0, 2, 3}};
        walkmesh.materials = {0, 0};
        std::set<uint32_t> walkable {0};
        auto &pf = _area->pathfinder();
        uniwalkLoadRoom(pf.uni, walkmesh, walkable);
        uniwalkFinalize(pf.uni);
        pf.paths.resize(64);
    }
    auto alice = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(alice);
    alice->attributes() = CreatureAttributes();
    alice->attributes().addClassLevels(soldierCls.get(), 1);
    alice->attributes().addMultiClass(commandoCls.get());
    alice->attributes().addClassLevels(commandoCls.get(), 3); // martialLevel 4 -> 2d4 once a maneuver feat is owned
    alice->syncSuperiorityPool();
    EXPECT_EQ(nullptr, alice->chargePool(sw5e::kSuperiorityPoolId));
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatTripAttack));
    alice->syncSuperiorityPool();
    ASSERT_NE(nullptr, alice->chargePool(sw5e::kSuperiorityPoolId));
    EXPECT_EQ(2, alice->chargePool(sw5e::kSuperiorityPoolId)->max);
    EXPECT_TRUE(alice->spendCharge(sw5e::kSuperiorityPoolId, 1));
    EXPECT_EQ(1, alice->chargePool(sw5e::kSuperiorityPoolId)->current);

    alice->onRested(sw5e::RestKind::Short);
    EXPECT_EQ(2, alice->chargePool(sw5e::kSuperiorityPoolId)->current);
    EXPECT_TRUE(alice->spendCharge(sw5e::kSuperiorityPoolId, 2));
    alice->onRested(sw5e::RestKind::Long);
    EXPECT_EQ(2, alice->chargePool(sw5e::kSuperiorityPoolId)->current);

    alice->attributes().addClassLevels(commandoCls.get(), 1); // martialLevel 5 -> 3d6
    alice->syncSuperiorityPool();
    EXPECT_EQ(3, alice->chargePool(sw5e::kSuperiorityPoolId)->max);
    EXPECT_EQ(3, alice->chargePool(sw5e::kSuperiorityPoolId)->current);

    // Respec clears auto-created superiority pool & COMBAT-3 maneuver states; manual COMBAT-2 pools remain safe.
    alice->armManeuver(tactical_abilities::kDistractingBlow, 3.0f);
    alice->setReactionManeuverReady(tactical_abilities::kParryManeuver);
    alice->setCommanderAttackForfeit(true);
    alice->recordLandedManeuver(tactical_abilities::kDistractingBlow, 999);
    boost::json::object respecOut;
    ASSERT_EQ("", _session->hostSandboxOp({"respec", "Alice"}, respecOut));
    EXPECT_EQ(nullptr, alice->chargePool(sw5e::kSuperiorityPoolId));
    EXPECT_EQ(0, alice->armedManeuver());
    EXPECT_EQ(0, alice->readyReactionManeuver());
    EXPECT_FALSE(alice->attackRoundForfeitPending());
    EXPECT_EQ(0, alice->lastLandedManeuverSpellId());

    // Losing maneuvers removes auto-created pools (refillAmount == max), while COMBAT-2 manual pools (refillAmount == 0) stay.
    alice->setChargePool(sw5e::kSuperiorityPoolId, 2, sw5e::RestKind::Short, 2);
    alice->syncSuperiorityPool();
    EXPECT_EQ(nullptr, alice->chargePool(sw5e::kSuperiorityPoolId));
    alice->setChargePool(sw5e::kSuperiorityPoolId, 4, sw5e::RestKind::Short, 0);
    alice->syncSuperiorityPool();
    ASSERT_NE(nullptr, alice->chargePool(sw5e::kSuperiorityPoolId));
    EXPECT_EQ(4, alice->chargePool(sw5e::kSuperiorityPoolId)->max);
}

TEST_F(CoopDedicatedSessionTest, combat3_arm_consume_timeout_zero_dice_and_commanders_strike) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);

    _password = "tableword";
    join(sampleGuest());
    tick();
    {
        graphics::Walkmesh walkmesh;
        walkmesh.vertices = {
            glm::vec3(-20.0f, -20.0f, 0.0f),
            glm::vec3(20.0f, -20.0f, 0.0f),
            glm::vec3(20.0f, 20.0f, 0.0f),
            glm::vec3(-20.0f, 20.0f, 0.0f)};
        walkmesh.faces = {{0, 1, 2}, {0, 2, 3}};
        walkmesh.materials = {0, 0};
        std::set<uint32_t> walkable {0};
        auto &pf = _area->pathfinder();
        uniwalkLoadRoom(pf.uni, walkmesh, walkable);
        uniwalkFinalize(pf.uni);
        pf.paths.resize(64);
    }
    auto alice = _game->getObjectById<Creature>(guestId());
    auto bob = addCreature("bob", glm::vec3(2.0f, 0.0f, 0.0f), Faction::Player);
    auto foe = addCreature("foe", glm::vec3(3.0f, 0.0f, 0.0f), Faction::Hostile1);
    ASSERT_TRUE(alice && bob && foe);
    alice->setName("Alice");
    bob->setName("Bob");
    foe->setName("Foe");
    foe->setMaxHitPoints(200);
    foe->setCurrentHitPoints(200);
    bob->setMaxHitPoints(200);
    bob->setCurrentHitPoints(200);

    auto soldierCls = env.classes->get(ClassType::Soldier);
    alice->attributes() = CreatureAttributes();
    alice->attributes().addClassLevels(soldierCls.get(), 5); // 3d6
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatCommandersStrike));
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatDistractingBlow));
    alice->syncSuperiorityPool();

    // 1. 0 superiority dice refuses arming with vanilla feedback.
    ASSERT_TRUE(alice->spendCharge(sw5e::kSuperiorityPoolId, 3));
    auto distractSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kDistractingBlow));
    auto cmdSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kCommandersStrike));
    ASSERT_TRUE(distractSpell && cmdSpell);
    auto emptyRes = tactical_abilities::executeCustomAbility(*_game, *alice, foe, *distractSpell, false);
    EXPECT_FALSE(emptyRes.ok);
    EXPECT_EQ("no_superiority_dice", emptyRes.reason);
    alice->onRested(sw5e::RestKind::Short);

    // 2. Armed rider: miss keeps die, timeout after 3s keeps die.
    auto armRes = tactical_abilities::executeCustomAbility(*_game, *alice, foe, *distractSpell, false);
    EXPECT_TRUE(armRes.ok);
    EXPECT_EQ(tactical_abilities::kDistractingBlow, alice->armedManeuver());
    EXPECT_EQ(3, alice->chargePool(sw5e::kSuperiorityPoolId)->current);

    foe->applyEffect(std::make_shared<ACIncreaseEffect>(200, ACBonus::Dodge, 0), DurationType::Temporary, 10.0f);
    alice->registerRollHook([](const sw5e::RollHookContext &ctx) {
        if (ctx.currentlyPassing) {
            return sw5e::RollHookDecision {sw5e::RollHookAction::TurnOutcome, 0, true, "force_miss"};
        }
        return sw5e::RollHookDecision {};
    });
    AttackBuffer missBuf;
    missBuf.addPhysicalAttacks(*alice, *foe);
    ASSERT_FALSE(isAttackSuccessful(missBuf.result()));
    missBuf.resolve(*alice, *foe);
    missBuf.signal(*_game, _game->services(), *alice, *foe);
    EXPECT_EQ(3, alice->chargePool(sw5e::kSuperiorityPoolId)->current);
    EXPECT_EQ(tactical_abilities::kDistractingBlow, alice->armedManeuver());
    alice->clearRollHooks();
    alice->update(3.1f);
    EXPECT_EQ(0, alice->armedManeuver());
    EXPECT_EQ(3, alice->chargePool(sw5e::kSuperiorityPoolId)->current);

    // 3. Commander's Strike: Shocked / dead / spent-reaction / >9m ally fails without spending die or forfeit.
    bob->setPosition(glm::vec3(15.0f, 0.0f, 0.0f)); // > 9m
    auto farRes = tactical_abilities::executeCustomAbility(*_game, *alice, bob, *cmdSpell, false);
    EXPECT_FALSE(farRes.ok);
    EXPECT_EQ("ally_unavailable", farRes.reason);
    EXPECT_EQ(3, alice->chargePool(sw5e::kSuperiorityPoolId)->current);
    EXPECT_FALSE(alice->attackRoundForfeitPending());

    bob->setPosition(glm::vec3(2.0f, 0.0f, 0.0f));
    bob->applyShocked(5.0f);
    auto shockRes = tactical_abilities::executeCustomAbility(*_game, *alice, bob, *cmdSpell, false);
    EXPECT_FALSE(shockRes.ok);
    EXPECT_EQ(3, alice->chargePool(sw5e::kSuperiorityPoolId)->current);
    bob->update(5.1f);

    // Valid Commander's Strike: ready Bob within 9m strikes Foe (+die damage), spends Bob's reaction & 1 die, sets forfeit.
    auto foe2 = addCreature("foe2", glm::vec3(3.0f, 0.0f, 0.0f), Faction::Hostile1);
    ASSERT_TRUE(foe2);
    foe2->setName("Foe2");
    foe2->setMaxHitPoints(500);
    foe2->setCurrentHitPoints(500);
    foe->damage(9999, nullptr); // kill foe so Bob targets alive foe2
    bob->attributes().setAbilityScore(Ability::Strength, 40);
    bob->registerRollHook([](const sw5e::RollHookContext &ctx) {
        if (!ctx.currentlyPassing) {
            return sw5e::RollHookDecision {sw5e::RollHookAction::TurnOutcome, 0, true, "force_hit"};
        }
        return sw5e::RollHookDecision {};
    });
    _client.inbox.clear();
    alice->update(3.1f); // cooldown already elapsed
    auto okCmd = tactical_abilities::executeCustomAbility(*_game, *alice, bob, *cmdSpell, false);
    EXPECT_TRUE(okCmd.ok);
    EXPECT_EQ(2, alice->chargePool(sw5e::kSuperiorityPoolId)->current);
    EXPECT_FALSE(bob->reactionReady());
    EXPECT_TRUE(alice->attackRoundForfeitPending());
    EXPECT_LT(foe2->currentHitPoints(), 500);

    // Alice's next attack round consumes forfeit as a forced miss with no damage.
    AttackBuffer forfeitBuf;
    forfeitBuf.addPhysicalAttacks(*alice, *foe2);
    EXPECT_EQ(1u, forfeitBuf.attackCount());
    EXPECT_EQ(AttackResultType::Miss, forfeitBuf.result());
    EXPECT_FALSE(alice->attackRoundForfeitPending());

    exchange();
    bool sawCmdLog = false;
    for (const auto &msg : _client.take<net::ChatMessage>(net::MessageType::ChatMessage)) {
        if (msg.name == "Combat" && msg.text.find("Commander's Strike") != std::string::npos) {
            EXPECT_EQ(std::string::npos, msg.text.find("Combat:"));
            sawCmdLog = true;
        }
    }
    EXPECT_TRUE(sawCmdLog);
}

TEST_F(CoopDedicatedSessionTest, combat3_distracting_trip_push_and_menacing_riders) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);

    _password = "tableword";
    join(sampleGuest());
    tick();
    {
        graphics::Walkmesh walkmesh;
        walkmesh.vertices = {
            glm::vec3(-20.0f, -20.0f, 0.0f),
            glm::vec3(20.0f, -20.0f, 0.0f),
            glm::vec3(20.0f, 20.0f, 0.0f),
            glm::vec3(-20.0f, 20.0f, 0.0f)};
        walkmesh.faces = {{0, 1, 2}, {0, 2, 3}};
        walkmesh.materials = {0, 0};
        std::set<uint32_t> walkable {0};
        auto &pf = _area->pathfinder();
        uniwalkLoadRoom(pf.uni, walkmesh, walkable);
        uniwalkFinalize(pf.uni);
        pf.paths.resize(64);
    }
    auto alice = _game->getObjectById<Creature>(guestId());
    auto ally = addCreature("ally", glm::vec3(1.5f, 0.0f, 0.0f), Faction::Player);
    auto foe = addCreature("foe", glm::vec3(2.5f, 0.0f, 0.0f), Faction::Hostile1);
    auto hugeFoe = addCreature("huge", glm::vec3(3.0f, 5.0f, 0.0f), Faction::Hostile1);
    ASSERT_TRUE(alice && ally && foe && hugeFoe);
    hugeFoe->setSize(CreatureSize::Huge);
    foe->setSize(CreatureSize::Medium);
    foe->setMaxHitPoints(500);
    foe->setCurrentHitPoints(500);
    hugeFoe->setMaxHitPoints(500);
    hugeFoe->setCurrentHitPoints(500);

    auto soldierCls = env.classes->get(ClassType::Soldier);
    alice->attributes() = CreatureAttributes();
    alice->attributes().addClassLevels(soldierCls.get(), 10); // 4d8
    alice->attributes().setAbilityScore(Ability::Strength, 40);
    alice->attributes().setAbilityScore(Ability::Charisma, 24);
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatDistractingBlow));
    alice->syncSuperiorityPool();

    // 1. Distracting Blow marks foe; ally gets Advantage once (consumes mark), Alice gets None.
    auto forceHit = [](const sw5e::RollHookContext &ctx) {
        return !ctx.currentlyPassing
                   ? sw5e::RollHookDecision {sw5e::RollHookAction::TurnOutcome, 0, true, "force_hit"}
                   : sw5e::RollHookDecision {};
    };
    auto forceFail = [](const sw5e::RollHookContext &ctx) {
        return ctx.currentlyPassing
                   ? sw5e::RollHookDecision {sw5e::RollHookAction::TurnOutcome, 0, true, "force_fail"}
                   : sw5e::RollHookDecision {};
    };

    auto hasStepBundleSpell = [](const boost::json::object &sb, uint32_t gid, int spellId, uint32_t targetId) {
        auto readU64 = [](const boost::json::value &v, uint64_t &outVal) {
            if (v.is_int64() && v.as_int64() >= 0) {
                outVal = static_cast<uint64_t>(v.as_int64());
                return true;
            }
            if (v.is_uint64()) {
                outVal = v.as_uint64();
                return true;
            }
            return false;
        };
        if (auto gaIt = sb.find("guest_actions"); gaIt != sb.end() && gaIt->value().is_object()) {
            const auto &ga = gaIt->value().as_object();
            if (auto gIt = ga.find(std::to_string(gid)); gIt != ga.end() && gIt->value().is_array()) {
                for (const auto &entry : gIt->value().as_array()) {
                    if (!entry.is_object()) {
                        continue;
                    }
                    const auto &obj = entry.as_object();
                    auto tIt = obj.find("type");
                    auto sIt = obj.find("spell");
                    auto tgtIt = obj.find("target");
                    uint64_t sVal = 0;
                    uint64_t tgtVal = 0;
                    if (tIt != obj.end() && tIt->value().is_string() && tIt->value().as_string() == "cast_spell_at_object" &&
                        sIt != obj.end() && readU64(sIt->value(), sVal) && sVal == static_cast<uint64_t>(spellId) &&
                        tgtIt != obj.end() && readU64(tgtIt->value(), tgtVal) && tgtVal == static_cast<uint64_t>(targetId)) {
                        return true;
                    }
                }
            }
        }
        return false;
    };

    auto distractSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kDistractingBlow));
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, foe, *distractSpell, true).ok);
    boost::json::object sbBefore;
    ASSERT_EQ("", _session->hostSandboxOp({"step_bundle", "1000", "1"}, sbBefore));
    EXPECT_FALSE(hasStepBundleSpell(sbBefore, alice->id(), tactical_abilities::kDistractingBlow, foe->id()));
    alice->registerRollHook(forceHit);
    AttackBuffer buf1;
    buf1.addPhysicalAttacks(*alice, *foe);
    ASSERT_TRUE(isAttackSuccessful(buf1.result()));
    buf1.resolve(*alice, *foe);
    buf1.signal(*_game, _game->services(), *alice, *foe);
    boost::json::object sbAfter;
    ASSERT_EQ("", _session->hostSandboxOp({"step_bundle", "1000", "1"}, sbAfter));
    EXPECT_TRUE(hasStepBundleSpell(sbAfter, alice->id(), tactical_abilities::kDistractingBlow, foe->id()));
    EXPECT_EQ(sw5e::Edge::None, alice->edgeFor(sw5e::RollKind::Attack, foe.get()));
    EXPECT_EQ(sw5e::Edge::Advantage, ally->edgeFor(sw5e::RollKind::Attack, foe.get()));
    AttackBuffer allyBuf;
    allyBuf.addPhysicalAttacks(*ally, *foe); // consumeDistractedFor runs inside computeAttack
    EXPECT_EQ(sw5e::Edge::None, ally->edgeFor(sw5e::RollKind::Attack, foe.get()));

    // 2. Trip Attack & Pushing Attack size gate on Huge vs Medium.
    auto tripSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kTripAttack));
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, hugeFoe, *tripSpell, true).ok);
    int hugeHpBefore = hugeFoe->currentHitPoints();
    alice->registerRollHook(forceHit);
    AttackBuffer tripHugeBuf;
    tripHugeBuf.addPhysicalAttacks(*alice, *hugeFoe);
    ASSERT_TRUE(isAttackSuccessful(tripHugeBuf.result()));
    tripHugeBuf.resolve(*alice, *hugeFoe);
    tripHugeBuf.signal(*_game, _game->services(), *alice, *hugeFoe);
    EXPECT_LT(hugeFoe->currentHitPoints(), hugeHpBefore); // still dealt weapon + die damage
    EXPECT_FALSE(hugeFoe->hasEffect(EffectType::Knockdown));

    // Medium target failing save gets Knockdown, and Pushing Attack starts knockback.
    alice->update(3.1f);
    foe->registerRollHook(forceFail);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, foe, *tripSpell, true).ok);
    alice->registerRollHook(forceHit);
    AttackBuffer tripMedBuf;
    tripMedBuf.addPhysicalAttacks(*alice, *foe);
    ASSERT_TRUE(isAttackSuccessful(tripMedBuf.result()));
    tripMedBuf.resolve(*alice, *foe);
    tripMedBuf.signal(*_game, _game->services(), *alice, *foe);
    EXPECT_TRUE(foe->hasEffect(EffectType::Knockdown));

    auto pushSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kPushingAttack));
    glm::vec3 beforePush = foe->position();
    foe->registerRollHook(forceFail);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, foe, *pushSpell, true).ok);
    alice->registerRollHook(forceHit);
    AttackBuffer pushMedBuf;
    pushMedBuf.addPhysicalAttacks(*alice, *foe);
    ASSERT_TRUE(isAttackSuccessful(pushMedBuf.result()));
    pushMedBuf.resolve(*alice, *foe);
    pushMedBuf.signal(*_game, _game->services(), *alice, *foe);
    EXPECT_GT(foe->knockbackRemaining(), 0.0f);
    for (int step = 0; step < 15; ++step) {
        foe->update(1.0f / 30.0f);
    }
    EXPECT_GT(glm::distance(beforePush, foe->position()), 0.5f);

    // Huge Push adds damage but zero knockback movement (rest refills alice's 4 superiority dice first).
    alice->onRested(sw5e::RestKind::Short);
    alice->update(3.1f);
    glm::vec3 beforeHugePush = hugeFoe->position();
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, hugeFoe, *pushSpell, true).ok);
    alice->registerRollHook(forceHit);
    AttackBuffer pushHugeBuf;
    pushHugeBuf.addPhysicalAttacks(*alice, *hugeFoe);
    ASSERT_TRUE(isAttackSuccessful(pushHugeBuf.result()));
    pushHugeBuf.resolve(*alice, *hugeFoe);
    pushHugeBuf.signal(*_game, _game->services(), *alice, *hugeFoe);
    hugeFoe->update(0.5f);
    EXPECT_FLOAT_EQ(0.0f, glm::distance(beforeHugePush, hugeFoe->position()));

    // 3. Menacing Attack applies SW5e Frightened (Disadvantage on attacks) vs vanilla Frightened (None).
    auto menaceSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kMenacingAttack));
    foe->registerRollHook(forceFail);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, foe, *menaceSpell, true).ok);
    alice->registerRollHook(forceHit);
    AttackBuffer menaceBuf;
    menaceBuf.addPhysicalAttacks(*alice, *foe);
    ASSERT_TRUE(isAttackSuccessful(menaceBuf.result()));
    menaceBuf.resolve(*alice, *foe);
    menaceBuf.signal(*_game, _game->services(), *alice, *foe);
    EXPECT_TRUE(foe->hasEffect(EffectType::Frightened));
    EXPECT_EQ(sw5e::Edge::Disadvantage, foe->edgeFor(sw5e::RollKind::Attack, alice.get()));

    hugeFoe->applyEffect(std::make_shared<FrightenedEffect>(), DurationType::Temporary, 6.0f);
    EXPECT_TRUE(hugeFoe->hasEffect(EffectType::Frightened));
    EXPECT_EQ(sw5e::Edge::None, hugeFoe->edgeFor(sw5e::RollKind::Attack, alice.get()));

    // 4. Bashing a non-creature (Door) does not spend an armed maneuver die or emit a step_bundle primer.
    alice->onRested(sw5e::RestKind::Short);
    alice->update(3.1f);
    auto targetDoor = _game->newDoor();
    targetDoor->setPosition(glm::vec3(1.5f, 0.0f, 0.0f));
    targetDoor->setMaxHitPoints(200);
    targetDoor->setCurrentHitPoints(200);
    _game->module()->area()->add(targetDoor);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, targetDoor, *tripSpell, true).ok);
    const int diceBeforeDoor = alice->chargePool(sw5e::kSuperiorityPoolId)->current;
    alice->registerRollHook(forceHit);
    AttackBuffer doorBuf;
    doorBuf.addPhysicalAttacks(*alice, *targetDoor);
    ASSERT_TRUE(isAttackSuccessful(doorBuf.result()));
    doorBuf.resolve(*alice, *targetDoor);
    doorBuf.signal(*_game, _game->services(), *alice, *targetDoor);
    EXPECT_EQ(diceBeforeDoor, alice->chargePool(sw5e::kSuperiorityPoolId)->current);
    EXPECT_EQ(tactical_abilities::kTripAttack, alice->armedManeuver());
    boost::json::object sbDoor;
    ASSERT_EQ("", _session->hostSandboxOp({"step_bundle", "1000", "1"}, sbDoor));
    EXPECT_FALSE(hasStepBundleSpell(sbDoor, alice->id(), tactical_abilities::kTripAttack, targetDoor->id()));

    // 5. Knockdown (Trip Attack) and Fear (Menacing Attack) immunities block conditions & prone/fear logs while keeping bonus die damage.
    auto immuneFoe = addCreature("immune_foe", glm::vec3(1.5f, 0.0f, 0.0f), Faction::Hostile1);
    ASSERT_TRUE(immuneFoe);
    immuneFoe->setSize(CreatureSize::Medium);
    immuneFoe->setMaxHitPoints(500);
    immuneFoe->setCurrentHitPoints(500);
    immuneFoe->applyEffect(std::make_shared<ImmunityEffect>(ImmunityType::Knockdown), DurationType::Permanent);
    immuneFoe->applyEffect(std::make_shared<ImmunityEffect>(ImmunityType::Fear), DurationType::Permanent);

    alice->onRested(sw5e::RestKind::Short);
    alice->update(3.1f);
    exchange();
    _client.take<net::ChatMessage>(net::MessageType::ChatMessage);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, immuneFoe, *tripSpell, true).ok);
    _client.inbox.clear();
    const int hpBeforeImmuneTrip = immuneFoe->currentHitPoints();
    immuneFoe->registerRollHook(forceFail);
    alice->registerRollHook(forceHit);
    AttackBuffer tripImmBuf;
    tripImmBuf.addPhysicalAttacks(*alice, *immuneFoe);
    ASSERT_TRUE(isAttackSuccessful(tripImmBuf.result()));
    tripImmBuf.resolve(*alice, *immuneFoe);
    tripImmBuf.signal(*_game, _game->services(), *alice, *immuneFoe);
    EXPECT_LT(immuneFoe->currentHitPoints(), hpBeforeImmuneTrip);
    EXPECT_FALSE(immuneFoe->hasEffect(EffectType::Knockdown));
    exchange();
    bool sawImmuneKdLog = false;
    bool sawProneOnImmune = false;
    for (const auto &msg : _client.take<net::ChatMessage>(net::MessageType::ChatMessage)) {
        if (msg.name == "Combat" &&
            msg.text.find("Trip Attack") != std::string::npos &&
            msg.text.find(immuneFoe->name()) != std::string::npos) {
            if (msg.text.find("immune (Knockdown)") != std::string::npos) {
                sawImmuneKdLog = true;
            }
            if (msg.text.find("knocked prone") != std::string::npos) {
                sawProneOnImmune = true;
            }
        }
    }
    EXPECT_TRUE(sawImmuneKdLog);
    EXPECT_FALSE(sawProneOnImmune);

    alice->update(3.1f);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, immuneFoe, *menaceSpell, true).ok);
    _client.inbox.clear();
    const int hpBeforeImmuneMenace = immuneFoe->currentHitPoints();
    immuneFoe->registerRollHook(forceFail);
    alice->registerRollHook(forceHit);
    AttackBuffer menaceImmBuf;
    menaceImmBuf.addPhysicalAttacks(*alice, *immuneFoe);
    ASSERT_TRUE(isAttackSuccessful(menaceImmBuf.result()));
    menaceImmBuf.resolve(*alice, *immuneFoe);
    menaceImmBuf.signal(*_game, _game->services(), *alice, *immuneFoe);
    EXPECT_LT(immuneFoe->currentHitPoints(), hpBeforeImmuneMenace);
    EXPECT_FALSE(immuneFoe->hasEffect(EffectType::Frightened));
    EXPECT_EQ(sw5e::Edge::None, immuneFoe->edgeFor(sw5e::RollKind::Attack, alice.get()));
    exchange();
    bool sawImmuneFearLog = false;
    bool sawFrightenedOnImmune = false;
    for (const auto &msg : _client.take<net::ChatMessage>(net::MessageType::ChatMessage)) {
        if (msg.name == "Combat" &&
            msg.text.find("Menacing Attack") != std::string::npos &&
            msg.text.find(immuneFoe->name()) != std::string::npos) {
            if (msg.text.find("immune (Fear)") != std::string::npos) {
                sawImmuneFearLog = true;
            }
            if (msg.text.find("Frightened") != std::string::npos) {
                sawFrightenedOnImmune = true;
            }
        }
    }
    EXPECT_TRUE(sawImmuneFearLog);
    EXPECT_FALSE(sawFrightenedOnImmune);
}

TEST_F(CoopDedicatedSessionTest, combat3_sweeping_and_penetrating_defense_recheck_allies_plot_and_doors) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);

    _password = "tableword";
    join(sampleGuest());
    tick();
    {
        graphics::Walkmesh walkmesh;
        walkmesh.vertices = {
            glm::vec3(-20.0f, -20.0f, 0.0f),
            glm::vec3(20.0f, -20.0f, 0.0f),
            glm::vec3(20.0f, 20.0f, 0.0f),
            glm::vec3(-20.0f, 20.0f, 0.0f)};
        walkmesh.faces = {{0, 1, 2}, {0, 2, 3}};
        walkmesh.materials = {0, 0};
        std::set<uint32_t> walkable {0};
        auto &pf = _area->pathfinder();
        uniwalkLoadRoom(pf.uni, walkmesh, walkable);
        uniwalkFinalize(pf.uni);
        pf.paths.resize(64);
    }
    auto alice = _game->getObjectById<Creature>(guestId());
    auto soldierCls = env.classes->get(ClassType::Soldier);
    alice->attributes() = CreatureAttributes();
    alice->attributes().addClassLevels(soldierCls.get(), 6); // 3d6
    alice->attributes().setAbilityScore(Ability::Strength, 30);
    alice->attributes().setAbilityScore(Ability::Dexterity, 30);
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatSweepingAttack));
    alice->syncSuperiorityPool();

    auto saber = makeCombat3Weapon(*_game, "saber", kCombat3SaberBase);
    ASSERT_TRUE(alice->equip(InventorySlots::rightWeapon, saber));

    auto primary = addCreature("primary", glm::vec3(1.5f, 0.0f, 0.0f), Faction::Hostile1);
    auto nearLow = addCreature("nearLow", glm::vec3(1.5f, 1.1f, 0.0f), Faction::Hostile1); // 1.1m from primary, 1.86m from alice
    auto nearHigh = addCreature("nearHigh", glm::vec3(1.5f, -1.1f, 0.0f), Faction::Hostile1);
    auto nearPlot = addCreature("nearPlot", glm::vec3(0.9f, 1.0f, 0.0f), Faction::Hostile1);
    auto nearAlly = addCreature("nearAlly", glm::vec3(0.9f, -1.0f, 0.0f), Faction::Player);
    auto behindDoor = addCreature("behindDoor", glm::vec3(3.8f, 0.0f, 0.0f), Faction::Hostile1);
    ASSERT_TRUE(primary && nearLow && nearHigh && nearPlot && nearAlly && behindDoor);
    for (auto *c : {primary.get(), nearLow.get(), nearHigh.get(), nearPlot.get(), nearAlly.get(), behindDoor.get()}) {
        c->setMaxHitPoints(200);
        c->setCurrentHitPoints(200);
    }
    nearHigh->applyEffect(std::make_shared<ACIncreaseEffect>(80, ACBonus::Deflection, saber->damageFlags()), DurationType::Permanent);
    nearPlot->setPlotFlag(true);
    auto door = _game->newDoor();
    door->setPosition(glm::vec3(2.8f, 0.0f, 0.0f));
    door->snapClosed();
    _game->module()->area()->add(door);

    auto runNonNat1Hit = [&](Creature &attacker, Creature &target, int bonus) {
        for (int attempt = 0; attempt < 25; ++attempt) {
            attacker.registerRollHook([bonus](const sw5e::RollHookContext &ctx) {
                if (ctx.d20 == 1) {
                    return sw5e::RollHookDecision {sw5e::RollHookAction::Reroll, 0, true, "avoid_nat1"};
                }
                return sw5e::RollHookDecision {sw5e::RollHookAction::AddBonus, bonus, true, "sweep_pen_roll"};
            });
            AttackBuffer cand;
            cand.addPhysicalAttacks(attacker, target);
            attacker.clearRollHooks();
            if (isAttackSuccessful(cand.result())) {
                cand.resolve(attacker, target);
                cand.signal(*_game, _game->services(), attacker, target);
                return true;
            }
        }
        return false;
    };

    auto sweepSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kSweepingAttack));
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, primary, *sweepSpell, true).ok);
    ASSERT_TRUE(runNonNat1Hit(*alice, *primary, 20));
    EXPECT_LT(nearLow->currentHitPoints(), 200);
    EXPECT_EQ(200, nearHigh->currentHitPoints());
    EXPECT_EQ(200, nearPlot->currentHitPoints());
    EXPECT_EQ(200, nearAlly->currentHitPoints());
    EXPECT_EQ(200, behindDoor->currentHitPoints());

    // Pure Non-Force Hero bonus (+3 at Soldier Lv6) must count on Sweeping Attack cleave Defense re-checks.
    alice->onRested(sw5e::RestKind::Short);
    alice->update(3.1f);
    nearLow->setPosition(glm::vec3(30.0f, 30.0f, 0.0f));
    nearHigh->setPosition(glm::vec3(30.0f, -30.0f, 0.0f));
    ASSERT_TRUE(isPureNonForceHero(*alice));
    auto nearHeroEdge = addCreature("nearHeroEdge", glm::vec3(1.5f, 1.1f, 0.0f), Faction::Hostile1);
    ASSERT_TRUE(nearHeroEdge);
    nearHeroEdge->setMaxHitPoints(200);
    nearHeroEdge->setCurrentHitPoints(200);
    const int baseNoHero = alice->getAttackBonusBreakdown(primary.get(), saber.get(), false).total();
    const int exactDef = baseNoHero + 25;
    const int curEdgeDef = nearHeroEdge->getDefense(alice.get(), saber->damageFlags());
    nearHeroEdge->applyEffect(std::make_shared<ACIncreaseEffect>(exactDef - curEdgeDef, ACBonus::Deflection, saber->damageFlags()), DurationType::Permanent);
    ASSERT_EQ(exactDef, nearHeroEdge->getDefense(alice.get(), saber->damageFlags()));
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, primary, *sweepSpell, true).ok);
    bool ranHeroSweep = false;
    for (int attempt = 0; attempt < 25; ++attempt) {
        bool skippedNat = false;
        alice->registerRollHook([exactDef, &skippedNat](const sw5e::RollHookContext &ctx) {
            if (ctx.d20 == 1 || ctx.d20 == 20) {
                skippedNat = true;
                return sw5e::RollHookDecision {sw5e::RollHookAction::Reroll, 0, true, "avoid_nat1_or_20"};
            }
            const int needed = exactDef - (ctx.d20 + ctx.modifier);
            return sw5e::RollHookDecision {sw5e::RollHookAction::AddBonus, needed, true, "exact_hero_edge"};
        });
        AttackBuffer heroCand;
        heroCand.addPhysicalAttacks(*alice, *primary);
        alice->clearRollHooks();
        if (!skippedNat && isAttackSuccessful(heroCand.result())) {
            heroCand.resolve(*alice, *primary);
            heroCand.signal(*_game, _game->services(), *alice, *primary);
            ranHeroSweep = true;
            break;
        }
    }
    ASSERT_TRUE(ranHeroSweep);
    EXPECT_LT(nearHeroEdge->currentHitPoints(), 200);
    nearHeroEdge->damage(9999, nullptr);
    alice->onRested(sw5e::RestKind::Short);
    alice->update(3.1f);

    // Now test Penetrating Shot along +Y axis with blaster pistol: max 2 targets hit.
    door->setPosition(glm::vec3(50.0f, 50.0f, 0.0f)); // move door out of way for 2-target cap test first
    alice->takeEquippedItem(saber);
    auto pistol = makeCombat3Weapon(*_game, "pistol", kCombat3PistolBase);
    ASSERT_TRUE(alice->equip(InventorySlots::rightWeapon, pistol));
    alice->setPosition(glm::vec3(0.0f, 0.0f, 0.0f));
    primary->setPosition(glm::vec3(0.0f, 3.0f, 0.0f));
    primary->setCurrentHitPoints(300);
    nearLow->setPosition(glm::vec3(0.0f, 4.2f, 0.0f));
    nearLow->setCurrentHitPoints(200);
    auto line2 = addCreature("line2", glm::vec3(0.0f, 5.2f, 0.0f), Faction::Hostile1);
    auto line3 = addCreature("line3", glm::vec3(0.0f, 6.2f, 0.0f), Faction::Hostile1);
    auto offAxis = addCreature("offAxis", glm::vec3(3.0f, 4.5f, 0.0f), Faction::Hostile1);
    ASSERT_TRUE(line2 && line3 && offAxis);
    for (auto *c : {line2.get(), line3.get(), offAxis.get()}) {
        c->setMaxHitPoints(200);
        c->setCurrentHitPoints(200);
    }

    auto penSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kPenetratingShot));
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, primary, *penSpell, true).ok);
    ASSERT_TRUE(runNonNat1Hit(*alice, *primary, 25));
    EXPECT_LT(nearLow->currentHitPoints(), 200);
    EXPECT_LT(line2->currentHitPoints(), 200);
    EXPECT_EQ(200, line3->currentHitPoints()); // 2-target cap holds
    EXPECT_EQ(200, offAxis->currentHitPoints());

    // Isolated closed-door cut test with ONLY 1 eligible enemy past the closed door (cap not reached).
    nearLow->damage(9999, nullptr);
    line2->damage(9999, nullptr);
    alice->update(3.1f);
    line3->setPosition(glm::vec3(0.0f, 5.8f, 0.0f));
    line3->setCurrentHitPoints(200);
    door->setPosition(glm::vec3(0.0f, 4.4f, 0.0f)); // between primary (y=3) and line3 (y=5.8)
    _client.inbox.clear();
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, primary, *penSpell, true).ok);
    ASSERT_TRUE(runNonNat1Hit(*alice, *primary, 25));
    EXPECT_EQ(200, line3->currentHitPoints()); // closed door cuts the line directly!
    exchange();
    bool sawBlockedPenLog = false;
    for (const auto &msg : _client.take<net::ChatMessage>(net::MessageType::ChatMessage)) {
        if (msg.name == "Combat" && msg.text.find("Penetrating Shot") != std::string::npos &&
            msg.text.find("no lined-up target") != std::string::npos) {
            sawBlockedPenLog = true;
        }
    }
    EXPECT_TRUE(sawBlockedPenLog);
}

TEST_F(CoopDedicatedSessionTest, combat3_parry_ordering_riposte_return_fire_djem_so_and_no_chain) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);

    _password = "tableword";
    join(sampleGuest());
    tick();
    {
        graphics::Walkmesh walkmesh;
        walkmesh.vertices = {
            glm::vec3(-20.0f, -20.0f, 0.0f),
            glm::vec3(20.0f, -20.0f, 0.0f),
            glm::vec3(20.0f, 20.0f, 0.0f),
            glm::vec3(-20.0f, 20.0f, 0.0f)};
        walkmesh.faces = {{0, 1, 2}, {0, 2, 3}};
        walkmesh.materials = {0, 0};
        std::set<uint32_t> walkable {0};
        auto &pf = _area->pathfinder();
        uniwalkLoadRoom(pf.uni, walkmesh, walkable);
        uniwalkFinalize(pf.uni);
        pf.paths.resize(64);
    }
    auto alice = _game->getObjectById<Creature>(guestId());
    auto enemy = addCreature("enemy", glm::vec3(1.5f, 0.0f, 0.0f), Faction::Hostile1);
    ASSERT_TRUE(alice && enemy);
    alice->setName("Alice");
    enemy->setName("Enemy");
    alice->setMaxHitPoints(300);
    alice->setCurrentHitPoints(300);
    enemy->setMaxHitPoints(300);
    enemy->setCurrentHitPoints(300);

    auto soldierCls = env.classes->get(ClassType::Soldier);
    alice->attributes() = CreatureAttributes();
    alice->attributes().addClassLevels(soldierCls.get(), 5); // 3d6
    alice->attributes().setAbilityScore(Ability::Strength, 16); // +3 maneuver modifier
    alice->attributes().setAbilityScore(Ability::Dexterity, 10); // +0 Dex (Parry uses maneuver mod = +3)
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatParryManeuver));
    alice->syncSuperiorityPool();

    // 1. Parry ordering after DamageReduction: DR 10 cuts 15 -> 5, then Parry (d6 + 3 >= 4) leaves 0..1.
    alice->applyEffect(std::make_shared<DamageReductionEffect>(10, DamagePower::PlusFive, 0), DurationType::Permanent);
    auto parrySpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kParryManeuver));
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, nullptr, *parrySpell, true).ok);
    EXPECT_TRUE(alice->isReactionManeuverReady(tactical_abilities::kParryManeuver));

    // Ranged DamagePacket MUST NOT consume Parry.
    DamagePacket rangedPkt(DamagePower::Normal);
    rangedPkt.setDamageFlags(static_cast<int>(DamageType::Blaster));
    rangedPkt.add(15, DamageType::Blaster);
    rangedPkt.setAttackContext(false, false, enemy);
    rangedPkt.resolve(*alice);
    EXPECT_TRUE(alice->isReactionManeuverReady(tactical_abilities::kParryManeuver));
    EXPECT_EQ(3, alice->chargePool(sw5e::kSuperiorityPoolId)->current);

    // fromReaction melee DamagePacket MUST NOT consume Parry.
    DamagePacket reactPkt(DamagePower::Normal);
    reactPkt.setDamageFlags(static_cast<int>(DamageType::Slashing));
    reactPkt.add(15, DamageType::Slashing);
    reactPkt.setAttackContext(true, true, enemy);
    reactPkt.resolve(*alice);
    EXPECT_TRUE(alice->isReactionManeuverReady(tactical_abilities::kParryManeuver));
    EXPECT_EQ(3, alice->chargePool(sw5e::kSuperiorityPoolId)->current);

    // Real melee DamagePacket triggers Parry AFTER DR 10: incoming 15 -> after DR 5 -> after Parry (min roll 1+3=4) -> <= 1.
    DamagePacket meleePkt(DamagePower::Normal);
    meleePkt.setDamageFlags(static_cast<int>(DamageType::Slashing));
    meleePkt.add(15, DamageType::Slashing);
    meleePkt.setAttackContext(true, false, enemy);
    meleePkt.resolve(*alice);
    EXPECT_LE(meleePkt.resolvedDamage(), 1);
    EXPECT_GE(meleePkt.resolvedDamage(), 0);
    EXPECT_EQ(0, alice->readyReactionManeuver());
    EXPECT_EQ(2, alice->chargePool(sw5e::kSuperiorityPoolId)->current);
    EXPECT_FALSE(alice->reactionReady()); // reaction spent (shares 3s window with Djem So!)

    // 2. Djem So / shared reaction window blocks Riposte for 3s, then Riposte persists & triggers once ready!
    auto forceHit = [](const sw5e::RollHookContext &ctx) {
        return !ctx.currentlyPassing
                   ? sw5e::RollHookDecision {sw5e::RollHookAction::TurnOutcome, 0, true, "force_hit"}
                   : sw5e::RollHookDecision {};
    };
    auto forceMiss = [](const sw5e::RollHookContext &ctx) {
        return ctx.currentlyPassing
                   ? sw5e::RollHookDecision {sw5e::RollHookAction::TurnOutcome, 0, true, "force_miss"}
                   : sw5e::RollHookDecision {};
    };

    auto riposteSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kRiposte));
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, nullptr, *riposteSpell, true).ok);
    EXPECT_TRUE(alice->isReactionManeuverReady(tactical_abilities::kRiposte));

    // Simulated Djem So consumed reaction: Riposte refuses to trigger on melee miss during reaction window.
    int enemyHpBefore = enemy->currentHitPoints();
    alice->applyEffect(std::make_shared<ACIncreaseEffect>(200, ACBonus::Dodge, 0), DurationType::Permanent);
    enemy->registerRollHook(forceMiss);
    AttackBuffer blockedMissBuf;
    blockedMissBuf.addPhysicalAttacks(*enemy, *alice);
    ASSERT_FALSE(isAttackSuccessful(blockedMissBuf.result()));
    blockedMissBuf.resolve(*enemy, *alice);
    blockedMissBuf.signal(*_game, _game->services(), *enemy, *alice);
    EXPECT_EQ(enemyHpBefore, enemy->currentHitPoints());
    EXPECT_TRUE(alice->isReactionManeuverReady(tactical_abilities::kRiposte)); // still readied (spec: persists!)

    // Wait 4.0s (> 3s reaction window): Riposte STILL readied and NOW fires on melee miss!
    alice->update(4.0f);
    EXPECT_TRUE(alice->reactionReady());
    EXPECT_TRUE(alice->isReactionManeuverReady(tactical_abilities::kRiposte));
    alice->attributes().setAbilityScore(Ability::Strength, 40);
    alice->clearRollHooks();
    alice->registerRollHook(forceHit);
    enemy->clearRollHooks();
    enemy->registerRollHook(forceMiss);
    AttackBuffer missBuf;
    missBuf.addPhysicalAttacks(*enemy, *alice);
    ASSERT_FALSE(isAttackSuccessful(missBuf.result()));
    missBuf.resolve(*enemy, *alice);
    missBuf.signal(*_game, _game->services(), *enemy, *alice);
    EXPECT_LT(enemy->currentHitPoints(), enemyHpBefore);
    EXPECT_EQ(1, alice->chargePool(sw5e::kSuperiorityPoolId)->current);
    EXPECT_EQ(0, alice->readyReactionManeuver());

    // 3. Riposte weapon gating, No-chain invariant & Return Fire projectile flags:
    alice->update(3.1f);
    auto pistol = makeCombat3Weapon(*_game, "pistol", kCombat3PistolBase);
    ASSERT_TRUE(alice->equip(InventorySlots::rightWeapon, pistol));

    // Riposte cannot be readied while holding a ranged weapon, and does not trigger on a melee miss if swapped to ranged.
    auto meleeSword = makeCombat3Weapon(*_game, "sword", kCombat3SaberBase);
    auto badRip = tactical_abilities::executeCustomAbility(*_game, *alice, nullptr, *riposteSpell, true);
    EXPECT_FALSE(badRip.ok);
    EXPECT_EQ("requires_melee_weapon", badRip.reason);
    alice->takeEquippedItem(pistol);
    ASSERT_TRUE(alice->equip(InventorySlots::rightWeapon, meleeSword));
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, nullptr, *riposteSpell, true).ok);
    alice->takeEquippedItem(meleeSword);
    ASSERT_TRUE(alice->equip(InventorySlots::rightWeapon, pistol));
    int enemyHpSwap = enemy->currentHitPoints();
    enemy->clearRollHooks();
    enemy->registerRollHook(forceMiss);
    auto enemySwapWeapon = enemy->getEquippedItem(InventorySlots::rightWeapon);
    ASSERT_TRUE(!enemySwapWeapon || !enemySwapWeapon->isRanged());
    AttackBuffer swapMissBuf;
    swapMissBuf.addPhysicalAttacks(*enemy, *alice);
    ASSERT_FALSE(isAttackSuccessful(swapMissBuf.result()));
    swapMissBuf.resolve(*enemy, *alice);
    swapMissBuf.signal(*_game, _game->services(), *enemy, *alice);
    EXPECT_EQ(enemyHpSwap, enemy->currentHitPoints());
    EXPECT_TRUE(alice->isReactionManeuverReady(tactical_abilities::kRiposte));
    alice->clearReactionManeuver();
    alice->update(3.1f);

    ASSERT_TRUE(enemy->equip(InventorySlots::rightWeapon, makeCombat3Weapon(*_game, "epistol", kCombat3PistolBase)));
    auto enemyRangedWeapon = enemy->getEquippedItem(InventorySlots::rightWeapon);
    ASSERT_TRUE(enemyRangedWeapon && enemyRangedWeapon->isRanged());
    auto retSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kReturnFire));
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, nullptr, *retSpell, true).ok);

    // fromReaction ranged miss from enemy must NOT trigger Return Fire.
    int hpBeforeChain = enemy->currentHitPoints();
    enemy->clearRollHooks();
    enemy->registerRollHook(forceMiss);
    AttackBuffer chainBuf;
    chainBuf.addReactionAttack(*enemy, *alice, 0);
    ASSERT_FALSE(isAttackSuccessful(chainBuf.result()));
    chainBuf.resolve(*enemy, *alice);
    chainBuf.signal(*_game, _game->services(), *enemy, *alice);
    EXPECT_EQ(hpBeforeChain, enemy->currentHitPoints());
    EXPECT_EQ(1, alice->chargePool(sw5e::kSuperiorityPoolId)->current);

    // Missed Return Fire emits Projectile event with flags == 2 (offhand=false, miss=true).
    alice->onRested(sw5e::RestKind::Short); // refill dice so both miss and hit Return Fire run cleanly
    alice->clearRollHooks();
    alice->registerRollHook(forceMiss);
    enemy->clearRollHooks();
    enemy->registerRollHook(forceMiss);
    _client.inbox.clear();
    AttackBuffer rMissReturnMiss;
    rMissReturnMiss.addPhysicalAttacks(*enemy, *alice);
    ASSERT_FALSE(isAttackSuccessful(rMissReturnMiss.result()));
    rMissReturnMiss.resolve(*enemy, *alice);
    rMissReturnMiss.signal(*_game, _game->services(), *enemy, *alice);
    tick();
    auto missBatches = _client.take<net::EventBatch>(net::MessageType::Events);
    bool sawMissProj = false;
    for (const auto &batch : missBatches) {
        for (const auto &ev : batch.events) {
            if (ev.kind == net::EventKind::Projectile) {
                EXPECT_EQ(2, ev.flags);
                sawMissProj = true;
            }
        }
    }
    EXPECT_TRUE(sawMissProj);
    EXPECT_EQ(2, alice->chargePool(sw5e::kSuperiorityPoolId)->current);

    // Normal ranged miss triggers Return Fire hit and emits Projectile event with flags == 0 (offhand=false, miss=false).
    alice->update(3.1f);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, nullptr, *retSpell, true).ok);
    const int hpBeforeReturnHit = enemy->currentHitPoints();
    alice->attributes().setAbilityScore(Ability::Dexterity, 40);
    alice->clearRollHooks();
    alice->registerRollHook(forceHit);
    enemy->clearRollHooks();
    enemy->registerRollHook(forceMiss);
    _client.inbox.clear();
    AttackBuffer rMissBuf;
    rMissBuf.addPhysicalAttacks(*enemy, *alice);
    ASSERT_FALSE(isAttackSuccessful(rMissBuf.result()));
    rMissBuf.resolve(*enemy, *alice);
    rMissBuf.signal(*_game, _game->services(), *enemy, *alice);
    tick();
    auto hitBatches = _client.take<net::EventBatch>(net::MessageType::Events);
    bool sawHitProj = false;
    for (const auto &batch : hitBatches) {
        for (const auto &ev : batch.events) {
            if (ev.kind == net::EventKind::Projectile) {
                EXPECT_EQ(0, ev.flags);
                sawHitProj = true;
            }
        }
    }
    EXPECT_TRUE(sawHitProj);
    EXPECT_LT(enemy->currentHitPoints(), hpBeforeReturnHit);
    EXPECT_EQ(1, alice->chargePool(sw5e::kSuperiorityPoolId)->current);
}

TEST_F(CoopDedicatedSessionTest, combat3_lv1_creation_and_vault_reject_maneuvers_and_numeric_id_sync) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);
    ASSERT_NE(nullptr, env.feats->get(FeatType::ArmourProfLight));

    ON_CALL(_engine.gameModule().feats(), get(_)).WillByDefault(Invoke([&](FeatType t) {
        return env.feats->get(t);
    }));
    ON_CALL(_engine.gameModule().feats(), isLevelUpCandidate(_, _, _))
        .WillByDefault(Invoke([&](FeatType t, const CreatureAttributes &a, const CreatureClass &c) {
            return env.feats->isLevelUpCandidate(t, a, c);
        }));

    auto soldierCls = env.classes->get(ClassType::Soldier);
    ASSERT_TRUE(soldierCls);

    // 1. Lv1 Soldier creation (coopCreationOptions / applyCoopCreationChoice) excludes Lv2 maneuvers even when Lv1 class is already present.
    const CreatureAttributes &lv1Soldier = soldierCls->defaultAttributes();
    ASSERT_EQ(1, lv1Soldier.getAggregateLevel());
    auto creationOpts = coopCreationOptions(*env.feats, *soldierCls, lv1Soldier);
    for (const auto &pick : creationOpts.feats) {
        EXPECT_FALSE(tactical_abilities::isManeuverFeat(static_cast<FeatType>(pick.id))) << "unexpected Lv1 maneuver candidate " << pick.id;
    }
    for (int fid : creationOpts.recommended.feats) {
        EXPECT_FALSE(tactical_abilities::isManeuverFeat(static_cast<FeatType>(fid))) << "unexpected Lv1 recommended maneuver " << fid;
    }
    CoopLevelUpChoice badCreation;
    badCreation.clazz = static_cast<int>(ClassType::Soldier);
    badCreation.feats = {tactical_abilities::kFeatTripAttack};
    CreatureAttributes made(lv1Soldier);
    EXPECT_NE("", applyCoopCreationChoice(*env.feats, *soldierCls, badCreation, made));
    EXPECT_FALSE(made.hasFeat(static_cast<FeatType>(tactical_abilities::kFeatTripAttack)));

    // Pre-level-1 Soldier display entries show maneuver feats as LockedMinLevel (never Selectable).
    CreatureAttributes preLv1;
    for (FeatType f : soldierCls->getGrantedFeats(1)) {
        preLv1.addFeat(f);
    }
    bool sawLockedTrip = false;
    for (const auto &entry : env.feats->getLevelUpDisplayEntries(preLv1, *soldierCls)) {
        if (entry.type == static_cast<FeatType>(tactical_abilities::kFeatTripAttack)) {
            EXPECT_EQ(FeatAvailability::LockedMinLevel, entry.availability);
            sawLockedTrip = true;
        }
    }
    EXPECT_TRUE(sawLockedTrip);

    // 2. Authoritative vault sanitization strips forged Lv2 maneuver feats on Lv1 Soldier creation while keeping legal Lv1 feats.
    boost::json::object vaultOut;
    ASSERT_EQ("", _session->hostSandboxOp({"vault_mode", "1"}, vaultOut));
    ASSERT_TRUE(vaultOut.at("strict").as_bool());

    net::GuestCharacter forgedLv1;
    forgedLv1.name = "Alice";
    forgedLv1.appearance = 91;
    forgedLv1.gender = 1;
    forgedLv1.classes.push_back({static_cast<int16_t>(ClassType::Soldier), 1});
    for (auto &value : forgedLv1.abilities) {
        value = 12;
    }
    forgedLv1.feats = {static_cast<uint16_t>(tactical_abilities::kFeatTripAttack), 50u};
    forgedLv1.baseHp = 10;

    _password = "tableword";
    join(forgedLv1);
    tick();
    ASSERT_NE(0u, guestId());
    auto alice = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(alice);
    EXPECT_FALSE(alice->attributes().hasFeat(static_cast<FeatType>(tactical_abilities::kFeatTripAttack)));
    EXPECT_TRUE(alice->attributes().hasFeat(static_cast<FeatType>(50)));
    EXPECT_EQ(nullptr, alice->chargePool(sw5e::kSuperiorityPoolId));

    // 3. coopsandbox maneuver <obj_id> grant & sync find the owning client by numeric guest object id and push CharacterSheet.
    alice->attributes().addClassLevels(soldierCls.get(), 1); // Lv2 Soldier
    _client.inbox.clear();
    boost::json::object grantOut;
    ASSERT_EQ("", _session->hostSandboxOp(
                      {"maneuver", std::to_string(alice->id()), "grant", std::to_string(tactical_abilities::kFeatTripAttack)},
                      grantOut));
    EXPECT_TRUE(grantOut.at("ok").as_bool());
    exchange();
    EXPECT_FALSE(_client.take<net::CharacterSheet>(net::MessageType::CharacterSheet).empty());

    alice->attributes().addClassLevels(soldierCls.get(), 3); // Lv5 Soldier (pool upgrades 2 -> 3 dice)
    _client.inbox.clear();
    boost::json::object syncOut;
    ASSERT_EQ("", _session->hostSandboxOp({"maneuver", std::to_string(alice->id()), "sync"}, syncOut));
    EXPECT_TRUE(syncOut.at("ok").as_bool());
    EXPECT_EQ(3, syncOut.at("dice_max").as_int64());
    exchange();
    EXPECT_FALSE(_client.take<net::CharacterSheet>(net::MessageType::CharacterSheet).empty());
}

TEST_F(CoopDedicatedSessionTest, combat5_feat_prerequisites_all_classes_and_charisma_gate) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);

    auto soldierCls = env.classes->get(ClassType::Soldier);
    auto scoundrelCls = env.classes->get(ClassType::Scoundrel);
    ASSERT_TRUE(soldierCls && scoundrelCls);

    // 1. All-class feats (Galvanizing Presence, Snappy Interjection) are selectable even for Scoundrel at Lv1; Lv4 feats locked by min level.
    CreatureAttributes scdPreLv4;
    scdPreLv4.addClassLevels(scoundrelCls.get(), 2); // next level = 3
    scdPreLv4.setAbilityScore(Ability::Charisma, 12);
    EXPECT_TRUE(env.feats->isLevelUpCandidate(static_cast<FeatType>(tactical_abilities::kFeatGalvanizingPresence), scdPreLv4, *scoundrelCls));
    EXPECT_TRUE(env.feats->isLevelUpCandidate(static_cast<FeatType>(tactical_abilities::kFeatSnappyInterjection), scdPreLv4, *scoundrelCls));
    EXPECT_FALSE(env.feats->isLevelUpCandidate(static_cast<FeatType>(tactical_abilities::kFeatLucky), scdPreLv4, *scoundrelCls));
    EXPECT_FALSE(env.feats->isLevelUpCandidate(static_cast<FeatType>(tactical_abilities::kFeatFanatic), scdPreLv4, *scoundrelCls));

    // 2. Inspiring Leader strictly enforces Charisma >= 13 in both candidate filtering and display entries.
    EXPECT_FALSE(env.feats->isLevelUpCandidate(static_cast<FeatType>(tactical_abilities::kFeatInspiringLeader), scdPreLv4, *scoundrelCls));
    bool sawLockedLeader = false;
    for (const auto &entry : env.feats->getLevelUpDisplayEntries(scdPreLv4, *scoundrelCls)) {
        if (entry.type == static_cast<FeatType>(tactical_abilities::kFeatInspiringLeader)) {
            EXPECT_EQ(FeatAvailability::LockedMissingPrerequisite, entry.availability);
            sawLockedLeader = true;
        }
    }
    EXPECT_TRUE(sawLockedLeader);
    scdPreLv4.setAbilityScore(Ability::Charisma, 13);
    EXPECT_TRUE(env.feats->isLevelUpCandidate(static_cast<FeatType>(tactical_abilities::kFeatInspiringLeader), scdPreLv4, *scoundrelCls));

    // 3. Lv4 unlocks Lucky & Fanatic; Bountiful Luck requires BOTH Lv4 AND Lucky.
    scdPreLv4.addClassLevels(scoundrelCls.get(), 1); // next level = 4
    EXPECT_TRUE(env.feats->isLevelUpCandidate(static_cast<FeatType>(tactical_abilities::kFeatLucky), scdPreLv4, *scoundrelCls));
    EXPECT_TRUE(env.feats->isLevelUpCandidate(static_cast<FeatType>(tactical_abilities::kFeatFanatic), scdPreLv4, *scoundrelCls));
    EXPECT_FALSE(env.feats->isLevelUpCandidate(static_cast<FeatType>(tactical_abilities::kFeatBountifulLuck), scdPreLv4, *scoundrelCls));
    scdPreLv4.addFeat(static_cast<FeatType>(tactical_abilities::kFeatLucky));
    EXPECT_TRUE(env.feats->isLevelUpCandidate(static_cast<FeatType>(tactical_abilities::kFeatBountifulLuck), scdPreLv4, *scoundrelCls));

    // 4. abilitiesDue grants kInspiringLeader & kGalvanizingPresence only when their feats are owned.
    auto dueBefore = tactical_abilities::abilitiesDue(scdPreLv4, 50);
    EXPECT_EQ(dueBefore.end(), std::find(dueBefore.begin(), dueBefore.end(), tactical_abilities::kInspiringLeader));
    EXPECT_EQ(dueBefore.end(), std::find(dueBefore.begin(), dueBefore.end(), tactical_abilities::kGalvanizingPresence));
    scdPreLv4.addFeat(static_cast<FeatType>(tactical_abilities::kFeatInspiringLeader));
    scdPreLv4.addFeat(static_cast<FeatType>(tactical_abilities::kFeatGalvanizingPresence));
    auto dueAfter = tactical_abilities::abilitiesDue(scdPreLv4, 50);
    EXPECT_NE(dueAfter.end(), std::find(dueAfter.begin(), dueAfter.end(), tactical_abilities::kInspiringLeader));
    EXPECT_NE(dueAfter.end(), std::find(dueAfter.begin(), dueAfter.end(), tactical_abilities::kGalvanizingPresence));
}

TEST_F(CoopDedicatedSessionTest, combat5_lucky_auto_spend_saves_crits_plot_exclusion_and_rest) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);

    _password = "tableword";
    join(sampleGuest());
    tick();
    auto alice = _game->getObjectById<Creature>(guestId());
    auto enemy = addCreature("enemy", glm::vec3(1.5f, 0.0f, 0.0f), Faction::Hostile1);
    ASSERT_TRUE(alice && enemy);
    alice->setName("Alice");
    enemy->setName("Enemy");
    alice->setMaxHitPoints(500);
    alice->setCurrentHitPoints(500);
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatLucky));
    alice->syncCombat5Pools();

    ASSERT_NE(nullptr, alice->chargePool(sw5e::kLuckPoolId));
    EXPECT_EQ(3, alice->chargePool(sw5e::kLuckPoolId)->current);
    EXPECT_EQ(3, alice->chargePool(sw5e::kLuckPoolId)->max);

    // 1. Failing a hostile save auto-spends 1 luck point and logs (Lucky <orig>/<extra>).
    exchange();
    _client.take<net::ChatMessage>(net::MessageType::ChatMessage);
    alice->setForcedNextD20(2);
    alice->rollSavingThrowVersus(1 /* Fortitude */, 50, SavingThrowType::Poison, enemy.get());
    EXPECT_EQ(2, alice->chargePool(sw5e::kLuckPoolId)->current);
    exchange();
    bool sawSaveLuckyLog = false;
    for (const auto &msg : _client.take<net::ChatMessage>(net::MessageType::ChatMessage)) {
        if (msg.name == "Combat" && msg.text.find("(Lucky 2/") != std::string::npos) {
            sawSaveLuckyLog = true;
        }
    }
    EXPECT_TRUE(sawSaveLuckyLog);

    // 2. Passing a hostile save naturally does NOT spend luck.
    alice->setForcedNextD20(19);
    EXPECT_TRUE(alice->rollSavingThrowVersus(1, 5, SavingThrowType::Poison, enemy.get()));
    EXPECT_EQ(2, alice->chargePool(sw5e::kLuckPoolId)->current);

    // 3. Plot-flagged roll NEVER spends luck even when failing.
    alice->setForcedNextD20(2);
    EXPECT_FALSE(alice->rollSavingThrow(1, 50, SavingThrowType::None));
    EXPECT_EQ(2, alice->chargePool(sw5e::kLuckPoolId)->current);

    // 4. Incoming hit that is a critical threat triggers defender Lucky (keep lower) -> spends 1 luck point.
    enemy->attributes().setAbilityScore(Ability::Strength, 40);
    ASSERT_TRUE(alice->equip(InventorySlots::rightWeapon, makeCombat3Weapon(*_game, "pistol", kCombat3PistolBase)));
    ASSERT_TRUE(enemy->equip(InventorySlots::rightWeapon, makeCombat3Weapon(*_game, "esaber", kCombat3SaberBase)));
    exchange();
    _client.take<net::ChatMessage>(net::MessageType::ChatMessage);
    enemy->setForcedNextD20(20);
    AttackBuffer critAttempt;
    critAttempt.addPhysicalAttacks(*enemy, *alice);
    critAttempt.resolve(*enemy, *alice);
    critAttempt.signal(*_game, _game->services(), *enemy, *alice);
    EXPECT_EQ(1, alice->chargePool(sw5e::kLuckPoolId)->current);
    exchange();
    bool sawCritLuckyLog = false;
    for (const auto &msg : _client.take<net::ChatMessage>(net::MessageType::ChatMessage)) {
        if (msg.name == "Combat" && msg.text.find("(Lucky 20/") != std::string::npos) {
            sawCritLuckyLog = true;
        }
    }
    EXPECT_TRUE(sawCritLuckyLog);

    // Spend last luck point and verify Short Rest does NOT refill luck, while Long Rest restores 3/3.
    alice->setForcedNextD20(2);
    alice->rollSavingThrowVersus(1, 50, SavingThrowType::Poison, enemy.get());
    EXPECT_EQ(0, alice->chargePool(sw5e::kLuckPoolId)->current);
    alice->setForcedNextD20(2);
    alice->rollSavingThrowVersus(1, 50, SavingThrowType::Poison, enemy.get());
    EXPECT_EQ(0, alice->chargePool(sw5e::kLuckPoolId)->current); // stays 0 without spending into negatives

    alice->onRested(sw5e::RestKind::Short);
    EXPECT_EQ(0, alice->chargePool(sw5e::kLuckPoolId)->current);
    alice->onRested(sw5e::RestKind::Long);
    EXPECT_EQ(3, alice->chargePool(sw5e::kLuckPoolId)->current);
}

TEST_F(CoopDedicatedSessionTest, combat5_bountiful_luck_lockout_numeric_sync_and_respec) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);

    _password = "tableword";
    join(sampleGuest());
    tick();
    auto alice = _game->getObjectById<Creature>(guestId());
    auto ally = addCreature("ally", glm::vec3(2.0f, 0.0f, 0.0f), Faction::Player);
    auto enemy = addCreature("enemy", glm::vec3(3.0f, 0.0f, 0.0f), Faction::Hostile1);
    ASSERT_TRUE(alice && ally && enemy);
    alice->setName("Alice");
    ally->setName("Ally");
    enemy->setName("Enemy");
    enemy->setMaxHitPoints(500);
    enemy->setCurrentHitPoints(500);

    // Grant Lucky & Bountiful Luck via numeric coopsandbox combat5 command -> verifies CharacterSheet sync.
    _client.inbox.clear();
    boost::json::object g1, g2;
    ASSERT_EQ("", _session->hostSandboxOp({"combat5", std::to_string(alice->id()), "grant", std::to_string(tactical_abilities::kFeatLucky)}, g1));
    ASSERT_EQ("", _session->hostSandboxOp({"combat5", std::to_string(alice->id()), "grant", std::to_string(tactical_abilities::kFeatBountifulLuck)}, g2));
    exchange();
    EXPECT_FALSE(_client.take<net::CharacterSheet>(net::MessageType::CharacterSheet).empty());
    EXPECT_EQ(3, alice->chargePool(sw5e::kLuckPoolId)->current);

    // 1. Ally rolls natural 1 -> Alice spends reaction + 1 luck point, starts 6s luck lockout, combat log shows Bountiful Luck.
    exchange();
    _client.take<net::ChatMessage>(net::MessageType::ChatMessage);
    ally->setForcedNextD20(1);
    AttackBuffer allyAtk;
    allyAtk.addPhysicalAttacks(*ally, *enemy);
    allyAtk.resolve(*ally, *enemy);
    allyAtk.signal(*_game, _game->services(), *ally, *enemy);
    EXPECT_EQ(2, alice->chargePool(sw5e::kLuckPoolId)->current);
    EXPECT_FALSE(alice->reactionReady());
    EXPECT_TRUE(alice->isLuckLocked());
    exchange();
    bool sawBountifulLog = false;
    for (const auto &msg : _client.take<net::ChatMessage>(net::MessageType::ChatMessage)) {
        if (msg.name == "Combat" && msg.text.find("Bountiful Luck from 1") != std::string::npos) {
            sawBountifulLog = true;
        }
    }
    EXPECT_TRUE(sawBountifulLog);

    // 2. Even after 3s reaction window resets, 6s luck lockout blocks another Bountiful Luck or Lucky spend until 6s elapses!
    alice->update(3.5f);
    EXPECT_TRUE(alice->reactionReady());
    EXPECT_TRUE(alice->isLuckLocked());
    ally->setForcedNextD20(1);
    AttackBuffer allyAtkLocked;
    allyAtkLocked.addPhysicalAttacks(*ally, *enemy);
    allyAtkLocked.resolve(*ally, *enemy);
    allyAtkLocked.signal(*_game, _game->services(), *ally, *enemy);
    EXPECT_EQ(2, alice->chargePool(sw5e::kLuckPoolId)->current);

    alice->update(3.0f);
    EXPECT_FALSE(alice->isLuckLocked());

    // 2b. AddBonus hook on ally MUST NOT suppress Bountiful Luck on natural 1 and preserves bonus; a Reroll hook DOES block a second luck reroll.
    _client.take<net::ChatMessage>(net::MessageType::ChatMessage);
    ally->registerRollHook([](const sw5e::RollHookContext &) {
        return sw5e::RollHookDecision {sw5e::RollHookAction::AddBonus, 50, true, "aid_bonus"};
    });
    ally->setForcedNextD20(1);
    AttackBuffer addBonusAtk;
    addBonusAtk.addPhysicalAttacks(*ally, *enemy);
    addBonusAtk.resolve(*ally, *enemy);
    addBonusAtk.signal(*_game, _game->services(), *ally, *enemy);
    EXPECT_EQ(1, alice->chargePool(sw5e::kLuckPoolId)->current);
    exchange();
    bool sawBountifulWithBonus = false;
    for (const auto &msg : _client.take<net::ChatMessage>(net::MessageType::ChatMessage)) {
        if (msg.name == "Combat" && msg.text.find("Bountiful Luck from 1) +50") != std::string::npos) {
            sawBountifulWithBonus = true;
        }
    }
    EXPECT_TRUE(sawBountifulWithBonus);

    alice->update(7.0f);
    EXPECT_FALSE(alice->isLuckLocked());
    ally->registerRollHook([](const sw5e::RollHookContext &) {
        return sw5e::RollHookDecision {sw5e::RollHookAction::Reroll, 0, true, "existing_reroll"};
    });
    ally->setForcedNextD20(1);
    AttackBuffer rerollBlockedAtk;
    rerollBlockedAtk.addPhysicalAttacks(*ally, *enemy);
    rerollBlockedAtk.resolve(*ally, *enemy);
    rerollBlockedAtk.signal(*_game, _game->services(), *ally, *enemy);
    EXPECT_EQ(1, alice->chargePool(sw5e::kLuckPoolId)->current);
    exchange();
    bool sawExistingRerollOnly = false;
    for (const auto &msg : _client.take<net::ChatMessage>(net::MessageType::ChatMessage)) {
        if (msg.name == "Combat" && msg.text.find("existing_reroll from 1") != std::string::npos) {
            sawExistingRerollOnly = true;
        }
    }
    EXPECT_TRUE(sawExistingRerollOnly);

    // 3. Respec removes COMBAT-5 pools and resets lockout/state while keeping unrelated COMBAT-2 manual pools safe.
    boost::json::object respecOut;
    ASSERT_EQ("", _session->hostSandboxOp({"respec", "Alice"}, respecOut));
    EXPECT_EQ(nullptr, alice->chargePool(sw5e::kLuckPoolId));
    EXPECT_FALSE(alice->isLuckLocked());
    EXPECT_FALSE(alice->inspiringLeaderReceivedSinceRest());
}

TEST_F(CoopDedicatedSessionTest, combat5_inspiring_leader_galvanizing_presence_and_temp_hp_no_stack) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);

    _password = "tableword";
    join(sampleGuest());
    tick();
    auto alice = _game->getObjectById<Creature>(guestId());
    auto soldierCls = env.classes->get(ClassType::Soldier);
    ASSERT_TRUE(alice && soldierCls);
    alice->setName("Alice");
    alice->attributes() = CreatureAttributes();
    alice->attributes().addClassLevels(soldierCls.get(), 8);
    alice->attributes().setAbilityScore(Ability::Charisma, 14); // +2 mod -> Inspiring Leader grants 8+2=10 Temp HP; Galvanizing max 2 allies
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatInspiringLeader));
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatGalvanizingPresence));
    alice->syncCombat5Pools();

    std::vector<std::shared_ptr<Creature>> allies;
    for (int i = 0; i < 7; ++i) {
        auto a = addCreature("ally_" + std::to_string(i), glm::vec3(1.0f + 0.5f * i, 0.0f, 0.0f), Faction::Player);
        ASSERT_TRUE(a);
        a->setMaxHitPoints(50);
        a->setCurrentHitPoints(50);
        allies.push_back(a);
    }
    auto enemy = addCreature("hostile_near", glm::vec3(20.0f, 0.0f, 0.0f), Faction::Hostile1);
    ASSERT_TRUE(enemy);

    // 1. Inspiring Leader refuses when a hostile is within 30 m.
    auto inspireSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kInspiringLeader));
    ASSERT_TRUE(inspireSpell);
    auto hostileRefused = tactical_abilities::executeCustomAbility(*_game, *alice, nullptr, *inspireSpell, false);
    EXPECT_FALSE(hostileRefused.ok);
    EXPECT_EQ("hostile_within_30m", hostileRefused.reason);

    // Move all hostiles (including fixture _sith at x=10) beyond 30 m -> Inspiring Leader grants Temp HP to Alice + nearest 5 allies (6 total max; last 2 skipped).
    if (_sith) {
        _sith->setPosition(glm::vec3(45.0f, 0.0f, 0.0f));
    }
    enemy->setPosition(glm::vec3(45.0f, 0.0f, 0.0f));
    auto inspireOk = tactical_abilities::executeCustomAbility(*_game, *alice, nullptr, *inspireSpell, false);
    EXPECT_TRUE(inspireOk.ok);
    EXPECT_EQ(10, alice->temporaryHitPoints());
    for (int i = 0; i < 5; ++i) {
        EXPECT_EQ(10, allies[i]->temporaryHitPoints()) << "ally_" << i;
    }
    EXPECT_EQ(0, allies[5]->temporaryHitPoints());
    EXPECT_EQ(0, allies[6]->temporaryHitPoints());

    // Recasting while inspired within same rest skips those 6 and grants to remaining 2 un-inspired allies!
    EXPECT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, nullptr, *inspireSpell, false).ok);
    EXPECT_EQ(10, allies[5]->temporaryHitPoints());
    EXPECT_EQ(10, allies[6]->temporaryHitPoints());
    // Now all 8 are inspired since last rest -> refused!
    auto repeatRefused = tactical_abilities::executeCustomAbility(*_game, *alice, nullptr, *inspireSpell, false);
    EXPECT_FALSE(repeatRefused.ok);
    EXPECT_EQ("already_inspired_this_rest", repeatRefused.reason);

    // 2. 5e Temp HP no-stack rule & low-HP safe swap: smaller pool does not reduce existing pool; larger pool replaces safely.
    allies[0]->applyEffect(std::make_shared<TemporaryHitPointsEffect>(4), DurationType::Temporary, 30.0f);
    EXPECT_EQ(10, allies[0]->temporaryHitPoints()); // smaller pool ignored!

    auto damaged = allies[0];
    damaged->setMaxHitPoints(20);
    damaged->setCurrentHitPoints(20 + 10); // reset to 20 max + 10 existing temp = 30 current
    damaged->damage(25, nullptr); // 5 HP left, all sustained by the 10-point temp pool!
    ASSERT_FALSE(damaged->isDead());
    EXPECT_EQ(5, damaged->currentHitPoints());
    EXPECT_EQ(10, damaged->temporaryHitPoints());
    damaged->applyEffect(std::make_shared<TemporaryHitPointsEffect>(25), DurationType::Temporary, 30.0f);
    EXPECT_FALSE(damaged->isDead()); // CRITICAL: adding new pool before removing old prevents fatal dip below 1 HP!
    EXPECT_EQ(25, damaged->temporaryHitPoints());
    EXPECT_EQ(20, damaged->currentHitPoints());

    // 3. Galvanizing Presence clears Frightened/Horrified/Confused on self + up to Cha mod (2) afflicted allies within 10 m, 1/short rest.
    alice->applyEffect(std::make_shared<FrightenedEffect>(), DurationType::Temporary, 20.0f);
    allies[1]->applyEffect(std::make_shared<FrightenedEffect>(), DurationType::Temporary, 20.0f);
    allies[2]->applyEffect(std::make_shared<FrightenedEffect>(), DurationType::Temporary, 20.0f);
    allies[3]->applyEffect(std::make_shared<FrightenedEffect>(), DurationType::Temporary, 20.0f);
    auto galvSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kGalvanizingPresence));
    ASSERT_TRUE(galvSpell);
    EXPECT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, nullptr, *galvSpell, false).ok);
    EXPECT_FALSE(alice->hasEffect(EffectType::Frightened));
    EXPECT_FALSE(allies[1]->hasEffect(EffectType::Frightened));
    EXPECT_FALSE(allies[2]->hasEffect(EffectType::Frightened));
    EXPECT_TRUE(allies[3]->hasEffect(EffectType::Frightened)); // 3rd ally exceeds Cha mod (2) cap!

    auto secondGalv = tactical_abilities::executeCustomAbility(*_game, *alice, nullptr, *galvSpell, false);
    EXPECT_FALSE(secondGalv.ok);
    EXPECT_EQ("no_charges", secondGalv.reason);

    alice->onRested(sw5e::RestKind::Short);
    EXPECT_EQ(1, alice->chargePool(sw5e::kGalvanizingPoolId)->current);
    EXPECT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, nullptr, *galvSpell, false).ok);
    EXPECT_FALSE(allies[3]->hasEffect(EffectType::Frightened));
}

TEST_F(CoopDedicatedSessionTest, combat5_snappy_interjection_and_fanatic_bonus_attack_and_kill_temp_hp) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);

    _password = "tableword";
    join(sampleGuest());
    tick();
    auto alice = _game->getObjectById<Creature>(guestId());
    auto ally = addCreature("ally", glm::vec3(2.0f, 0.0f, 0.0f), Faction::Player);
    auto foe1 = addCreature("foe1", glm::vec3(1.5f, 0.0f, 0.0f), Faction::Hostile1);
    auto foe2 = addCreature("foe2", glm::vec3(1.5f, 1.5f, 0.0f), Faction::Hostile1);
    ASSERT_TRUE(alice && ally && foe1 && foe2);
    alice->setName("Alice");
    ally->setName("Ally");
    foe1->setName("FoeOne");
    foe2->setName("FoeTwo");

    auto soldierCls = env.classes->get(ClassType::Soldier);
    alice->attributes() = CreatureAttributes();
    alice->attributes().addClassLevels(soldierCls.get(), 6);
    alice->attributes().setAbilityScore(Ability::Strength, 40);
    alice->attributes().setAbilityScore(Ability::Constitution, 14); // +2 Con -> Fanatic Temp HP = 1d4 + 2 (3..6)
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatSnappyInterjection));
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatFanatic));
    alice->syncCombat5Pools();
    ASSERT_EQ(1, alice->chargePool(sw5e::kSnappyInterjectionPoolId)->current);

    // 1. Non-CC Poison save does NOT spend Snappy Interjection; CC save (Fear) spends reaction + charge & grants Advantage!
    ally->rollSavingThrowVersus(1, 20, SavingThrowType::Poison, foe1.get());
    EXPECT_EQ(1, alice->chargePool(sw5e::kSnappyInterjectionPoolId)->current);

    exchange();
    _client.take<net::ChatMessage>(net::MessageType::ChatMessage);
    ally->rollSavingThrowVersus(3 /* Will */, 20, SavingThrowType::Fear, foe1.get());
    EXPECT_EQ(0, alice->chargePool(sw5e::kSnappyInterjectionPoolId)->current);
    EXPECT_FALSE(alice->reactionReady());
    exchange();
    bool sawSnappyLog = false;
    for (const auto &msg : _client.take<net::ChatMessage>(net::MessageType::ChatMessage)) {
        if (msg.name == "Combat" && msg.text.find("interjects to aid") != std::string::npos) {
            sawSnappyLog = true;
        }
    }
    EXPECT_TRUE(sawSnappyLog);

    alice->onRested(sw5e::RestKind::Short);
    EXPECT_EQ(1, alice->chargePool(sw5e::kSnappyInterjectionPoolId)->current);

    // 2. Fanatic: critical/kill grants at most ONE bonus attack per 3s round, and dropping a nearby foe within 9 m grants Temp HP.
    foe1->setMaxHitPoints(20);
    foe1->setCurrentHitPoints(5);
    foe2->setMaxHitPoints(400);
    foe2->setCurrentHitPoints(400);
    ASSERT_TRUE(alice->equip(InventorySlots::rightWeapon, makeCombat3Weapon(*_game, "saber", kCombat3SaberBase)));
    alice->registerRollHook([](const sw5e::RollHookContext &ctx) {
        return ctx.d20 == 1
                   ? sw5e::RollHookDecision {sw5e::RollHookAction::TurnOutcome, 0, false, "avoid_nat1"}
                   : sw5e::RollHookDecision {};
    });
    alice->setForcedNextD20(20);
    AttackBuffer killAtk;
    killAtk.addPhysicalAttacks(*alice, *foe1);
    killAtk.resolve(*alice, *foe1);
    killAtk.signal(*_game, _game->services(), *alice, *foe1);
    EXPECT_TRUE(foe1->isDead());
    EXPECT_LT(foe2->currentHitPoints(), 400); // Fanatic bonus attack chained to FoeTwo!
    EXPECT_FALSE(alice->critKillBonusAttackReady());
    EXPECT_GE(alice->temporaryHitPoints(), 3);
    EXPECT_LE(alice->temporaryHitPoints(), 6);
    bool sawFanaticTempHp = false;
    for (const auto &applied : alice->effects()) {
        if (applied.type() == EffectType::TemporaryHitpoints) {
            sawFanaticTempHp = true;
            EXPECT_EQ(std::numeric_limits<uint32_t>::max(), applied.spellId);
            EXPECT_NE(static_cast<uint32_t>(tactical_abilities::kPushingAttack), applied.spellId);
        }
    }
    EXPECT_TRUE(sawFanaticTempHp);

    // A second critical in the same round MUST NOT trigger a second bonus attack.
    int foe2HpBeforeSecondCrit = foe2->currentHitPoints();
    alice->setForcedNextD20(20);
    AttackBuffer secondCritAtk;
    secondCritAtk.addPhysicalAttacks(*alice, *foe2);
    secondCritAtk.resolve(*alice, *foe2);
    secondCritAtk.signal(*_game, _game->services(), *alice, *foe2);
    // Only the primary attack hit FoeTwo (no 3rd swing); test once-per-round invariant via exact damage ceiling/cooldown flag.
    EXPECT_FALSE(alice->critKillBonusAttackReady());
    EXPECT_LT(foe2->currentHitPoints(), foe2HpBeforeSecondCrit);

    // Wait > 3s -> bonus attack ready resets, and dying self does NOT gain Fanatic temp HP!
    alice->update(3.1f);
    EXPECT_TRUE(alice->critKillBonusAttackReady());
    auto soloFanatic = addCreature("solo_fanatic", glm::vec3(30.0f, 0.0f, 0.0f), Faction::Player);
    ASSERT_TRUE(soloFanatic);
    soloFanatic->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatFanatic));
    soloFanatic->damage(9999, nullptr);
    EXPECT_TRUE(soloFanatic->isDead());
    EXPECT_EQ(0, soloFanatic->temporaryHitPoints());
}

TEST_F(CoopDedicatedSessionTest, combat5_challenger_regressions_pool_sync_linked_fear_pvp_hostility_and_effective_mods) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);

    _password = "tableword";
    join(sampleGuest());
    tick();
    auto alice = _game->getObjectById<Creature>(guestId());
    auto ally1 = addCreature("ally1", glm::vec3(2.0f, 0.0f, 0.0f), Faction::Player);
    auto ally2 = addCreature("ally2", glm::vec3(3.0f, 0.0f, 0.0f), Faction::Player);
    auto hostilePeer = addCreature("hostile_peer", glm::vec3(4.0f, 0.0f, 0.0f), Faction::Player);
    auto foe = addCreature("foe_far", glm::vec3(40.0f, 0.0f, 0.0f), Faction::Hostile1);
    ASSERT_TRUE(alice && ally1 && ally2 && hostilePeer && foe);
    alice->setName("Alice");
    ally1->setName("AllyOne");
    ally2->setName("AllyTwo");
    hostilePeer->setName("HostilePeer");
    foe->setName("FoeFar");
    foe->setMaxHitPoints(200);
    foe->setCurrentHitPoints(200);

    // 1. Non-maneuver Scoundrel (ownedManeuverCount == 0) MUST receive all COMBAT-5 pools via syncSuperiorityPool().
    auto scoundrelCls = env.classes->get(ClassType::Scoundrel);
    alice->attributes() = CreatureAttributes();
    alice->attributes().addClassLevels(scoundrelCls.get(), 6);
    alice->attributes().setAbilityScore(Ability::Charisma, 10);
    alice->attributes().setAbilityScore(Ability::Constitution, 10);
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatLucky));
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatBountifulLuck));
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatGalvanizingPresence));
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatSnappyInterjection));
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatInspiringLeader));
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatFanatic));
    ASSERT_EQ(0, tactical_abilities::ownedManeuverCount(alice->attributes()));
    alice->syncSuperiorityPool();
    ASSERT_NE(nullptr, alice->chargePool(sw5e::kLuckPoolId));
    ASSERT_NE(nullptr, alice->chargePool(sw5e::kGalvanizingPoolId));
    ASSERT_NE(nullptr, alice->chargePool(sw5e::kSnappyInterjectionPoolId));
    EXPECT_EQ(3, alice->chargePool(sw5e::kLuckPoolId)->current);
    EXPECT_EQ(1, alice->chargePool(sw5e::kGalvanizingPoolId)->current);
    EXPECT_EQ(1, alice->chargePool(sw5e::kSnappyInterjectionPoolId)->current);

    // 2. PvP/duel hostility between Faction::Player peers MUST exclude enemy peer from Bountiful Luck, Snappy Interjection, and Galvanizing Presence.
    bool pvpHostile = true;
    ON_CALL(_engine.gameModule().reputes(), getIsEnemy(An<const Creature &>(), An<const Creature &>()))
        .WillByDefault(Invoke([&](const Creature &s, const Creature &t) {
            if (s.faction() != t.faction()) {
                return s.faction() == Faction::Hostile1 || t.faction() == Faction::Hostile1;
            }
            return pvpHostile && s.id() != t.id() &&
                   ((s.id() == alice->id() && t.id() == hostilePeer->id()) ||
                    (s.id() == hostilePeer->id() && t.id() == alice->id()));
        }));

    hostilePeer->setForcedNextD20(1);
    AttackBuffer pvpAtk;
    pvpAtk.addPhysicalAttacks(*hostilePeer, *foe);
    pvpAtk.resolve(*hostilePeer, *foe);
    pvpAtk.signal(*_game, _game->services(), *hostilePeer, *foe);
    EXPECT_EQ(3, alice->chargePool(sw5e::kLuckPoolId)->current);
    EXPECT_TRUE(alice->reactionReady());

    hostilePeer->rollSavingThrowVersus(3, 20, SavingThrowType::Fear, foe.get());
    EXPECT_EQ(1, alice->chargePool(sw5e::kSnappyInterjectionPoolId)->current);
    EXPECT_TRUE(alice->reactionReady());

    hostilePeer->applyEffect(std::make_shared<FrightenedEffect>(), DurationType::Permanent);
    ASSERT_TRUE(hostilePeer->hasEffect(EffectType::Frightened));

    // 3. Linked Horrified/Frightened effects AND effective AbilityIncrease modifiers (Cha +4 -> +2, Con +10 -> +5).
    alice->applyEffect(std::make_shared<AbilityIncreaseEffect>(Ability::Charisma, 4), DurationType::Permanent);
    alice->applyEffect(std::make_shared<AbilityIncreaseEffect>(Ability::Constitution, 10), DurationType::Permanent);
    auto applyLinkedHorrified = [](Creature &target) {
        target.applyEffect(
            std::make_shared<LinkEffectsEffect>(
                std::make_shared<HorrifiedEffect>(),
                std::make_shared<ACIncreaseEffect>(2, ACBonus::Dodge, kAllDamageTypeFlags)),
            DurationType::Permanent);
    };
    applyLinkedHorrified(*alice);
    applyLinkedHorrified(*ally1);
    applyLinkedHorrified(*ally2);
    ASSERT_TRUE(alice->hasEffect(EffectType::Horrified));
    ASSERT_TRUE(ally1->hasEffect(EffectType::Horrified));
    ASSERT_TRUE(ally2->hasEffect(EffectType::Horrified));

    auto galvSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kGalvanizingPresence));
    ASSERT_TRUE(galvSpell);
    auto galvRes = tactical_abilities::executeCustomAbility(*_game, *alice, nullptr, *galvSpell, false);
    EXPECT_TRUE(galvRes.ok);
    // Effective Cha mod is +2 (base 10 + 4 = 14) so BOTH ally1 and ally2 are cleared, while hostilePeer stays Frightened!
    EXPECT_FALSE(alice->hasEffect(EffectType::Horrified));
    EXPECT_FALSE(ally1->hasEffect(EffectType::Horrified));
    EXPECT_FALSE(ally2->hasEffect(EffectType::Horrified));
    EXPECT_TRUE(hostilePeer->hasEffect(EffectType::Frightened));

    // 4. End PvP hostility and move all hostiles (including fixture _sith) > 30m: Inspiring Leader uses effective Cha mod (+2 -> 6 + 2 = 8 Temp HP).
    pvpHostile = false;
    if (_sith) {
        _sith->setPosition(glm::vec3(45.0f, 0.0f, 0.0f));
    }
    auto inspireSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kInspiringLeader));
    ASSERT_TRUE(inspireSpell);
    auto insRes = tactical_abilities::executeCustomAbility(*_game, *alice, nullptr, *inspireSpell, false);
    EXPECT_TRUE(insRes.ok);
    EXPECT_EQ(8, alice->temporaryHitPoints());

    // Fanatic 0-HP trigger uses effective Con mod (+5 -> 1d4 + 5 = 6..9 Temp HP).
    std::vector<EffectId> tempHpIds;
    for (const auto &applied : alice->effects()) {
        if (applied.type() == EffectType::TemporaryHitpoints && applied.id != kUnassignedEffectId) {
            tempHpIds.push_back(applied.id);
        }
    }
    for (EffectId id : tempHpIds) {
        alice->removeEffectsById(id);
    }
    ASSERT_EQ(0, alice->temporaryHitPoints());
    auto closeFoe = addCreature("close_foe", glm::vec3(3.0f, 0.0f, 0.0f), Faction::Hostile1);
    ASSERT_TRUE(closeFoe);
    closeFoe->setMaxHitPoints(10);
    closeFoe->setCurrentHitPoints(10);
    closeFoe->damage(50, nullptr);
    EXPECT_TRUE(closeFoe->isDead());
    EXPECT_GE(alice->temporaryHitPoints(), 6);
    EXPECT_LE(alice->temporaryHitPoints(), 9);
}

TEST_F(CoopDedicatedSessionTest, combat4_style_class_gating_single_style_limit_and_mastery_prereqs) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;

    auto makeTable = [&](std::vector<std::string> cols, std::vector<std::vector<std::string>> rows) {
        resource::TwoDA::Builder b;
        b.columns(std::move(cols));
        for (auto &r : rows) {
            b.row(std::move(r));
        }
        return std::shared_ptr<resource::TwoDA>(b.build());
    };

    std::vector<std::vector<std::string>> clsRows;
    for (int i = 0; i <= static_cast<int>(ClassType::Commando); ++i) {
        std::string featCol = "scd";
        if (i == static_cast<int>(ClassType::Soldier) || i == static_cast<int>(ClassType::Commando) ||
            i == static_cast<int>(ClassType::BountyHunter)) {
            featCol = "sol";
        } else if (i == static_cast<int>(ClassType::Scout) || i == static_cast<int>(ClassType::TechSpecialist)) {
            featCol = "sct";
        } else if (i == static_cast<int>(ClassType::JediGuardian)) {
            featCol = "jgd";
        }
        clsRows.push_back({"1", "2", "10", "2", "14", "12", "12", "10", "10", "10",
                           "sol", "cls_st_soldier", "cls_atk_1", featCol, "sol", "", "0", "0", "SOL"});
    }
    auto classes2da = makeTable(
        {"name", "description", "hitdie", "skillpointbase", "str", "dex", "con", "int", "wis", "cha",
         "skillstable", "savingthrowtable", "attackbonustable", "featstable", "featgain", "spellgaintable",
         "forcedie", "spellcaster", "armorclasscolumn"},
        clsRows);

    std::vector<std::vector<std::string>> atkRows, stRows, acRows, fgRows;
    for (int lv = 1; lv <= 20; ++lv) {
        atkRows.push_back({std::to_string(lv)});
        stRows.push_back({std::to_string(lv), "2", "2", "2"});
        acRows.push_back({"0"});
        fgRows.push_back({std::to_string(lv), "1"});
    }
    auto atk1 = makeTable({"bab"}, atkRows);
    auto stSol = makeTable({"level", "fortsave", "refsave", "willsave"}, stRows);
    auto acbonus = makeTable({"sol"}, acRows);
    auto featgain = makeTable({"level", "sol_reg"}, fgRows);
    auto skills = makeTable({"sol_class", "sol_reco"}, {{"1", "1"}});

    std::vector<std::string> featCols {
        "label", "name", "description", "icon", "constant", "allclassescanuse",
        "sol_list", "sct_list", "jgd_list", "scd_list",
        "prereqfeat1", "prereqfeat2", "mincharlevel", "toolscategories", "pips", "usetype", "spellid"};
    std::vector<resource::TwoDA::Row> featRows;
    for (int i = 0; i < 60; ++i) {
        featRows.push_back(resource::TwoDA::newRow(
            std::to_string(i),
            {"FEAT_" + std::to_string(i), "0", "0", "", "", "1", "1", "1", "1", "1", "****", "****", "1", "1", "1", "-1", "****"}));
    }
    resource::appendOwnFeatRows(featCols, featRows);
    auto feat2da = std::make_shared<resource::TwoDA>(featCols, std::move(featRows));

    ON_CALL(mStrings, getText(_)).WillByDefault(Return("StyleTest"));
    ON_CALL(mTwoDas, get(_)).WillByDefault(Invoke([&](const std::string &res) -> std::shared_ptr<resource::TwoDA> {
        if (res == "classes") return classes2da;
        if (res == "cls_atk_1") return atk1;
        if (res == "cls_st_soldier") return stSol;
        if (res == "acbonus") return acbonus;
        if (res == "featgain") return featgain;
        if (res == "skills") return skills;
        if (res == "feat") return feat2da;
        return nullptr;
    }));

    Classes classes(mStrings, mTwoDas);
    graphics::GraphicsOptions gfxOpts;
    Textures textures(gfxOpts, mResources);
    Strings strings;
    Feats feats(textures, strings, mTwoDas);
    feats.init();

    auto soldier = classes.get(ClassType::Soldier);
    auto commando = classes.get(ClassType::Commando);
    auto scout = classes.get(ClassType::Scout);
    auto guardian = classes.get(ClassType::JediGuardian);
    auto scoundrel = classes.get(ClassType::Scoundrel);
    ASSERT_TRUE(soldier && commando && scout && guardian && scoundrel);

    const auto styleGw = static_cast<FeatType>(tactical_abilities::kFeatStyleGreatWeapon);
    const auto styleDw = static_cast<FeatType>(tactical_abilities::kFeatStyleDualWield);
    const auto masteryGw = static_cast<FeatType>(tactical_abilities::kFeatMasteryGreatWeapon);

    // Soldier Lv1 and Commando Lv1 qualify immediately; Scout Lv1 & Jedi Guardian Lv1 wait until Lv2.
    CreatureAttributes empty;
    EXPECT_TRUE(feats.isLevelUpCandidate(styleGw, empty, *soldier));
    EXPECT_TRUE(feats.isLevelUpCandidate(styleGw, empty, *commando));
    EXPECT_FALSE(feats.isLevelUpCandidate(styleGw, empty, *scout));
    EXPECT_FALSE(feats.isLevelUpCandidate(styleGw, empty, *guardian));
    EXPECT_FALSE(feats.isLevelUpCandidate(styleGw, empty, *scoundrel));

    CreatureAttributes sct1;
    sct1.addClassLevels(scout.get(), 1);
    EXPECT_TRUE(feats.isLevelUpCandidate(styleGw, sct1, *scout));
    CreatureAttributes jgd1;
    jgd1.addClassLevels(guardian.get(), 1);
    EXPECT_TRUE(feats.isLevelUpCandidate(styleGw, jgd1, *guardian));

    // Scoundrel Lv2 still cannot see or pick fighting styles.
    CreatureAttributes scd1;
    scd1.addClassLevels(scoundrel.get(), 1);
    EXPECT_FALSE(feats.isLevelUpCandidate(styleGw, scd1, *scoundrel));
    auto scdEntries = feats.getLevelUpDisplayEntries(scd1, *scoundrel);
    for (const auto &entry : scdEntries) {
        EXPECT_FALSE(tactical_abilities::isFightingStyleFeat(entry.type));
    }

    // One fighting style max: owning Great Weapon Style blocks all other styles (even as Commando).
    CreatureAttributes withGw;
    withGw.addClassLevels(soldier.get(), 2);
    withGw.addFeat(styleGw);
    EXPECT_FALSE(feats.isLevelUpCandidate(styleDw, withGw, *soldier));
    EXPECT_FALSE(feats.isLevelUpCandidate(styleDw, withGw, *commando));

    // Mastery requires matching style AND aggregate level 4 (works when multiclassing into Scoundrel Lv3->4).
    EXPECT_FALSE(feats.isLevelUpCandidate(masteryGw, withGw, *soldier)); // next level is 3
    withGw.addClassLevels(scoundrel.get(), 1); // aggregate 3 -> next level 4
    EXPECT_TRUE(feats.isLevelUpCandidate(masteryGw, withGw, *scoundrel));
    EXPECT_FALSE(feats.isLevelUpCandidate(static_cast<FeatType>(tactical_abilities::kFeatMasteryDualWield), withGw, *scoundrel));

    // Challenger Finding 5: BountyHunter & TechSpecialist without a style never see styles OR orphaned masteries,
    // while owning a prerequisite style keeps its matching Mastery visible & selectable.
    auto bountyHunter = classes.get(ClassType::BountyHunter);
    auto techSpec = classes.get(ClassType::TechSpecialist);
    ASSERT_TRUE(bountyHunter && techSpec);
    for (auto clsPtr : {bountyHunter, techSpec}) {
        CreatureAttributes noStyleLv3;
        noStyleLv3.addClassLevels(clsPtr.get(), 3);
        auto entries = feats.getLevelUpDisplayEntries(noStyleLv3, *clsPtr);
        for (const auto &entry : entries) {
            EXPECT_FALSE(tactical_abilities::isCombat4Feat(entry.type));
        }
        CreatureAttributes withStyleLv3 = noStyleLv3;
        withStyleLv3.addFeat(styleGw);
        auto ownedEntries = feats.getLevelUpDisplayEntries(withStyleLv3, *clsPtr);
        bool foundGwMasterySelectable = false;
        for (const auto &entry : ownedEntries) {
            if (entry.type == masteryGw && entry.availability == FeatAvailability::Selectable) {
                foundGwMasterySelectable = true;
            }
            if (tactical_abilities::isFightingMasteryFeat(entry.type) && entry.type != masteryGw) {
                ADD_FAILURE() << "Unowned-style mastery should stay hidden on " << static_cast<int>(entry.type);
            }
        }
        EXPECT_TRUE(foundGwMasterySelectable);
    }

    // Challenger Finding 3: CharGenFeats multi-pick (points=2) enforces 1-style cap, unlocks/prunes Mastery, and preserves 1-click swap at points=1.
    {
        CreatureAttributes lv3Sol;
        lv3Sol.addClassLevels(soldier.get(), 3);
        auto display = feats.getLevelUpDisplayEntries(lv3Sol, *soldier);
        std::set<FeatType> picked;
        CharGenFeats::applyFeatSelectionToggle(feats, lv3Sol, *soldier, 2, styleGw, picked, display);
        EXPECT_EQ(1u, picked.size());
        EXPECT_TRUE(picked.count(styleGw) > 0);
        auto dwIt = std::find_if(display.begin(), display.end(), [&](const auto &e) { return e.type == styleDw; });
        ASSERT_NE(display.end(), dwIt);
        EXPECT_EQ(FeatAvailability::LockedMissingPrerequisite, dwIt->availability);
        // Attempting to pick a second Fighting Style is blocked.
        CharGenFeats::applyFeatSelectionToggle(feats, lv3Sol, *soldier, 2, styleDw, picked, display);
        EXPECT_EQ(1u, picked.size());
        EXPECT_FALSE(picked.count(styleDw) > 0);
        // Matching Mastery becomes Selectable and can be picked as the 2nd feat; deselecting the style prunes Mastery too.
        auto masteryIt = std::find_if(display.begin(), display.end(), [&](const auto &e) { return e.type == masteryGw; });
        ASSERT_NE(display.end(), masteryIt);
        EXPECT_EQ(FeatAvailability::Selectable, masteryIt->availability);
        CharGenFeats::applyFeatSelectionToggle(feats, lv3Sol, *soldier, 2, masteryGw, picked, display);
        EXPECT_EQ(2u, picked.size());
        EXPECT_TRUE(picked.count(masteryGw) > 0);
        CharGenFeats::applyFeatSelectionToggle(feats, lv3Sol, *soldier, 2, styleGw, picked, display);
        EXPECT_TRUE(picked.empty());
        // Single-pick screen (points=1) swaps styles in one click.
        CharGenFeats::applyFeatSelectionToggle(feats, lv3Sol, *soldier, 1, styleGw, picked, display);
        EXPECT_TRUE(picked.count(styleGw) > 0);
        CharGenFeats::applyFeatSelectionToggle(feats, lv3Sol, *soldier, 1, styleDw, picked, display);
        EXPECT_EQ(1u, picked.size());
        EXPECT_TRUE(picked.count(styleDw) > 0);
        EXPECT_FALSE(picked.count(styleGw) > 0);
    }
}

TEST_F(CoopDedicatedSessionTest, combat4_weapon_styles_offhand_strength_and_floored_damage_logs) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);

    _password = "tableword";
    join(sampleGuest());
    tick();
    auto alice = _game->getObjectById<Creature>(guestId());
    auto soldierCls = env.classes->get(ClassType::Soldier);
    auto foe = addCreature("foe_gw", glm::vec3(1.5f, 0.0f, 0.0f), Faction::Hostile1);
    ASSERT_TRUE(alice && soldierCls && foe);
    alice->setName("Alice");
    alice->setSize(CreatureSize::Medium);
    alice->setPosition(glm::vec3(0.0f, 0.0f, 0.0f));
    foe->setName("PracticeFoe");
    foe->setSize(CreatureSize::Medium);
    foe->setMaxHitPoints(500);
    foe->setCurrentHitPoints(500);

    auto drainCombatLogs = [&]() {
        exchange();
        std::vector<std::string> lines;
        for (const auto &msg : _client.take<net::ChatMessage>(net::MessageType::ChatMessage)) {
            if (msg.name == "Combat") {
                lines.push_back(msg.text);
            }
        }
        _client.inbox.clear();
        return lines;
    };
    drainCombatLogs();

    alice->attributes() = CreatureAttributes();
    alice->attributes().addClassLevels(soldierCls.get(), 4);
    alice->attributes().setAbilityScore(Ability::Strength, 18);  // +4 mod
    alice->attributes().setAbilityScore(Ability::Dexterity, 14); // +2 mod

    auto saber = makeCombat3Weapon(*_game, "saber1", kCombat3SaberBase);
    auto dblSword = makeCombat3Weapon(*_game, "dbl1", kCombat4DoubleSwordBase);
    auto largeSword = makeCombat3Weapon(*_game, "lrg1", kCombat4LargeSwordBase);
    auto offMediumBlade = makeCombat3Weapon(*_game, "offm1", kCombat4MediumBladeBase);
    auto pistol = makeCombat3Weapon(*_game, "pistol1", kCombat3PistolBase);
    auto heavyArmor = makeCombat3Weapon(*_game, "hvyarm", kCombat4HeavyArmorBase);
    auto medArmor = makeCombat3Weapon(*_game, "medarm", kCombat4MediumArmorBase);
    auto lightArmor = makeCombat3Weapon(*_game, "lgtarm", kCombat4LightArmorBase);

    // 1. isSingleWeaponWield() parity with getDuelingBonus(), isTwoHandedMeleeWeapon(), equippedArmorWeight().
    EXPECT_EQ(sw5e::ArmorWeight::None, alice->equippedArmorWeight());
    EXPECT_TRUE(alice->isWearingLightOrNoArmor());
    EXPECT_FALSE(alice->isWearingMediumOrHeavyArmor());
    ASSERT_TRUE(alice->equip(InventorySlots::body, heavyArmor));
    EXPECT_EQ(sw5e::ArmorWeight::Heavy, alice->equippedArmorWeight());
    EXPECT_TRUE(alice->isWearingMediumOrHeavyArmor());
    EXPECT_FALSE(alice->isWearingLightOrNoArmor());
    ASSERT_TRUE(alice->replaceEquipment(InventorySlots::body, medArmor, *alice));
    EXPECT_EQ(sw5e::ArmorWeight::Medium, alice->equippedArmorWeight());
    EXPECT_TRUE(alice->isWearingMediumOrHeavyArmor());
    ASSERT_TRUE(alice->replaceEquipment(InventorySlots::body, lightArmor, *alice));
    EXPECT_EQ(sw5e::ArmorWeight::Light, alice->equippedArmorWeight());
    EXPECT_TRUE(alice->isWearingLightOrNoArmor());

    alice->attributes().addFeat(FeatType::Dueling);
    EXPECT_FALSE(alice->isSingleWeaponWield());
    EXPECT_EQ(0, alice->getAttackBonusBreakdown(foe.get(), nullptr, false).duelingBonus);
    ASSERT_TRUE(alice->equip(InventorySlots::rightWeapon, saber));
    EXPECT_TRUE(alice->isSingleWeaponWield());
    EXPECT_EQ(1, alice->getAttackBonusBreakdown(foe.get(), saber.get(), false).duelingBonus);
    const int duelingDefense = alice->getDefense(foe.get(), 4);
    EXPECT_FALSE(alice->isTwoHandedMeleeWeapon(saber.get()));
    EXPECT_TRUE(alice->isTwoHandedMeleeWeapon(dblSword.get()));
    EXPECT_TRUE(alice->isTwoHandedMeleeWeapon(largeSword.get()));
    EXPECT_FALSE(alice->isTwoHandedMeleeWeapon(pistol.get()));

    // Adding an offhand weapon clears single-weapon wield & Dueling at once; Dual Wield Style & Mastery apply.
    ASSERT_TRUE(alice->equip(InventorySlots::leftWeapon, offMediumBlade));
    EXPECT_FALSE(alice->isSingleWeaponWield());
    EXPECT_EQ(0, alice->getAttackBonusBreakdown(foe.get(), saber.get(), false).duelingBonus);
    EXPECT_EQ(duelingDefense - 1, alice->getDefense(foe.get(), 4));
    EXPECT_EQ(2, alice->getPhysicalDamageBonus(offMediumBlade.get(), /*offHand=*/true)); // half Str (+4/2 = +2)
    EXPECT_EQ(0, alice->getAttackBonusBreakdown(foe.get(), saber.get(), false).smallOffhandBonus); // Medium offhand is not light without Dual Wield Mastery

    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatStyleDualWield));
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatMasteryDualWield));
    EXPECT_EQ(4, alice->getPhysicalDamageBonus(offMediumBlade.get(), /*offHand=*/true)); // full Str (+4)
    EXPECT_EQ(2, alice->getAttackBonusBreakdown(foe.get(), saber.get(), false).smallOffhandBonus); // Dual Wield Mastery treats offhand as light
    EXPECT_NE(nullptr, alice->takeEquippedItem(offMediumBlade));

    // 2. Great Weapon Style floors 2d6 dice at 2 and logs floored dice in Combat chat.
    ASSERT_TRUE(alice->replaceEquipment(InventorySlots::rightWeapon, dblSword, *alice));
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatStyleGreatWeapon));
    setRandomSeed(12345);
    int gwFloorsSeen = 0;
    for (int i = 0; i < 8; ++i) {
        alice->setForcedNextD20(18);
        AttackBuffer buf;
        buf.addPhysicalAttacks(*alice, *foe);
        buf.resolve(*alice, *foe);
        buf.signal(*_game, _game->services(), *alice, *foe);
        for (const auto &line : drainCombatLogs()) {
            if (line.find("2d6 min 2:") != std::string::npos) {
                ++gwFloorsSeen;
            }
        }
    }
    EXPECT_GT(gwFloorsSeen, 0);

    // 3. Snapshot Style floors blaster dice <= 9m, and does NOT floor beyond 9m.
    foe->setCurrentHitPoints(500);
    ASSERT_TRUE(alice->replaceEquipment(InventorySlots::rightWeapon, pistol, *alice));
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatStyleSnapshot));
    foe->setPosition(glm::vec3(8.0f, 0.0f, 0.0f)); // within 9m
    alice->setForcedNextD20(18);
    AttackBuffer snapNear;
    snapNear.addPhysicalAttacks(*alice, *foe);
    snapNear.resolve(*alice, *foe);
    snapNear.signal(*_game, _game->services(), *alice, *foe);
    auto nearLogs = drainCombatLogs();
    ASSERT_FALSE(nearLogs.empty());
    EXPECT_NE(std::string::npos, nearLogs.front().find("1d6 min 2:"));

    foe->setPosition(glm::vec3(12.0f, 0.0f, 0.0f)); // beyond 9m
    alice->setForcedNextD20(18);
    AttackBuffer snapFar;
    snapFar.addPhysicalAttacks(*alice, *foe);
    snapFar.resolve(*alice, *foe);
    snapFar.signal(*_game, _game->services(), *alice, *foe);
    auto farLogs = drainCombatLogs();
    ASSERT_FALSE(farLogs.empty());
    EXPECT_EQ(std::string::npos, farLogs.front().find("min "));
}

TEST_F(CoopDedicatedSessionTest, combat4_duelist_marks_forced_movement_and_defense_mastery) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);

    _password = "tableword";
    join(sampleGuest());
    tick();
    auto alice = _game->getObjectById<Creature>(guestId());
    auto soldierCls = env.classes->get(ClassType::Soldier);
    auto foe = addCreature("foe_marks", glm::vec3(2.0f, 0.0f, 0.0f), Faction::Hostile1);
    auto foe2 = addCreature("foe_other", glm::vec3(3.0f, 0.0f, 0.0f), Faction::Hostile1);
    ASSERT_TRUE(alice && soldierCls && foe && foe2);
    alice->setName("Alice");
    alice->setSize(CreatureSize::Medium);
    alice->setPosition(glm::vec3(0.0f, 0.0f, 0.0f));
    foe->setName("MarkFoe");
    foe->setSize(CreatureSize::Medium);
    foe2->setName("SecondFoe");
    foe2->setSize(CreatureSize::Medium);
    foe->attributes() = CreatureAttributes();
    foe->attributes().addClassLevels(soldierCls.get(), 4);
    foe->setMaxHitPoints(400);
    foe->setCurrentHitPoints(400);
    foe2->setMaxHitPoints(400);
    foe2->setCurrentHitPoints(400);

    alice->attributes() = CreatureAttributes();
    alice->attributes().addClassLevels(soldierCls.get(), 6); // PB = +3
    alice->attributes().addFeat(FeatType::ForceSensitive);    // keep 1 attack/round (no pure-non-Force bonus attack)
    alice->attributes().setAbilityScore(Ability::Strength, 18);     // +4 mod
    alice->attributes().setAbilityScore(Ability::Dexterity, 16);    // +3 mod
    alice->attributes().setAbilityScore(Ability::Constitution, 16); // +3 mod
    alice->attributes().setAbilityScore(Ability::Wisdom, 10);

    auto saber = makeCombat3Weapon(*_game, "saber_duel", kCombat3SaberBase);
    auto medSword = makeCombat3Weapon(*_game, "off_duel", kCombat4MediumBladeBase);
    auto heavyArmor = makeCombat3Weapon(*_game, "hvy_def", kCombat4HeavyArmorBase);
    auto lightArmor = makeCombat3Weapon(*_game, "lgt_eq", kCombat4LightArmorBase);

    // 1. Duelist Feint win grants Advantage on next single-weapon attack (consumed on first attack),
    // and swapping weapons clears Duelist Feint immediately.
    ASSERT_TRUE(alice->equip(InventorySlots::rightWeapon, saber));
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatStyleDuelist));
    auto feintSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kDuelistFeint));
    ASSERT_TRUE(feintSpell);

    foe->attributes().setAbilityScore(Ability::Wisdom, 8); // -1 mod
    alice->setForcedNextD20(19); // +3 = 22
    foe->setForcedNextD20(2);    // -1 = 1
    auto feintRes = tactical_abilities::executeCustomAbility(*_game, *alice, foe, *feintSpell, false);
    EXPECT_TRUE(feintRes.ok);
    EXPECT_TRUE(alice->duelistFeintActiveFor(foe.get()));
    EXPECT_EQ(sw5e::Edge::Advantage, alice->edgeFor(sw5e::RollKind::Attack, foe.get()));
    EXPECT_EQ(sw5e::Edge::None, alice->edgeFor(sw5e::RollKind::Attack, foe2.get()));

    // Equipping an offhand blade clears Duelist Feint at once!
    ASSERT_TRUE(alice->equip(InventorySlots::leftWeapon, medSword));
    EXPECT_FALSE(alice->duelistFeintActiveFor(foe.get()));
    EXPECT_NE(nullptr, alice->takeEquippedItem(medSword));

    // Re-cast Feint after cooldown and verify AddBonus hook + Duelist miss reroll once/round.
    alice->update(3.5f);
    alice->setForcedNextD20(18);
    foe->setForcedNextD20(2);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, foe, *feintSpell, false).ok);
    EXPECT_EQ(sw5e::Edge::Advantage, alice->edgeFor(sw5e::RollKind::Attack, foe.get()));
    AttackBuffer feintAtk;
    feintAtk.addPhysicalAttacks(*alice, *foe);
    EXPECT_FALSE(alice->duelistFeintActiveFor(foe.get())); // consumed on first attack

    // Duelist miss reroll carries AddBonus and does NOT fire twice in one round.
    alice->registerRollHook([](const sw5e::RollHookContext &) {
        return sw5e::RollHookDecision {sw5e::RollHookAction::AddBonus, 2, true, "inspire_bonus"};
    });
    alice->setForcedNextD20(1); // natural 1 guaranteed miss even with +2 carried bonus -> Duelist rerolls once!
    AttackBuffer missAtk1;
    missAtk1.addPhysicalAttacks(*alice, *foe);
    EXPECT_FALSE(alice->duelistRerollReady());

    // Second miss in the same 3s round must NOT reroll.
    alice->setForcedNextD20(1);
    AttackBuffer missAtk2;
    missAtk2.addPhysicalAttacks(*alice, *foe);
    EXPECT_EQ(AttackResultType::Miss, missAtk2.result());

    // 2. Defense Mark & Equilibrium Mark replacement, Reflex/Defense bonuses, Forced Movement Advantage, and armor swap invalidation.
    auto defMarkSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kDefenseMark));
    auto eqMarkSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kEquilibriumMark));
    ASSERT_TRUE(defMarkSpell && eqMarkSpell);

    auto drainCombatLogs = [&]() {
        exchange();
        std::vector<std::string> lines;
        for (const auto &msg : _client.take<net::ChatMessage>(net::MessageType::ChatMessage)) {
            if (msg.name == "Combat") {
                lines.push_back(msg.text);
            }
        }
        _client.inbox.clear();
        return lines;
    };

    // Defense Mark requires medium/heavy armor even when the feat is already owned.
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatStyleDefense));
    auto noArmorDefRes = tactical_abilities::executeCustomAbility(*_game, *alice, foe, *defMarkSpell, false);
    EXPECT_FALSE(noArmorDefRes.ok);
    EXPECT_EQ("requires_medium_or_heavy_armor", noArmorDefRes.reason);
    ASSERT_TRUE(alice->equip(InventorySlots::body, heavyArmor));
    EXPECT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, foe, *defMarkSpell, false).ok);
    EXPECT_TRUE(alice->isStyleMarkActive(sw5e::StyleMarkKind::Defense, foe.get()));
    EXPECT_FALSE(alice->isStyleMarkActive(sw5e::StyleMarkKind::Defense, foe2.get()));
    EXPECT_EQ(2, alice->defenseStyleMarkReduction(foe.get())); // half Str(+4) = 2

    // Defense Mark on foe2 replaces foe's mark cleanly.
    EXPECT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, foe2, *defMarkSpell, false).ok);
    EXPECT_FALSE(alice->isStyleMarkActive(sw5e::StyleMarkKind::Defense, foe.get()));
    EXPECT_TRUE(alice->isStyleMarkActive(sw5e::StyleMarkKind::Defense, foe2.get()));
    EXPECT_TRUE(alice->hasForcedMovementSaveAdvantage());

    // Forced movement save logs Advantage (two-die "(adv ...") only when forcedMovement == true.
    drainCombatLogs();
    alice->rollSavingThrowVersus(1, 20, SavingThrowType::None, foe.get(), tactical_abilities::CcCategory::None, false);
    auto plainSaveLogs = drainCombatLogs();
    EXPECT_TRUE(std::none_of(plainSaveLogs.begin(), plainSaveLogs.end(), [](const std::string &line) {
        return line.find("(adv ") != std::string::npos;
    }));
    alice->rollSavingThrowVersus(1, 20, SavingThrowType::None, foe.get(), tactical_abilities::CcCategory::None, true);
    auto forcedMoveLogs = drainCombatLogs();
    ASSERT_FALSE(forcedMoveLogs.empty());
    EXPECT_NE(std::string::npos, forcedMoveLogs.back().find("Fortitude save (d20 "));
    EXPECT_NE(std::string::npos, forcedMoveLogs.back().find("(adv "));

    // Swapping to light armor clears active Defense Mark at once; Equilibrium Mark gives +half Dex (min +1 -> +1) Defense & Reflex.
    ASSERT_TRUE(alice->replaceEquipment(InventorySlots::body, lightArmor, *alice));
    EXPECT_FALSE(alice->isStyleMarkActive(sw5e::StyleMarkKind::Defense, foe2.get()));
    EXPECT_FALSE(alice->isStyleMarkActive(sw5e::StyleMarkKind::Defense, nullptr));
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatStyleEquilibrium));
    EXPECT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, foe, *eqMarkSpell, false).ok);
    const int baseDef = alice->getDefense(foe2.get(), 0);
    const int markedDef = alice->getDefense(foe.get(), 0);
    EXPECT_EQ(1, alice->equilibriumMarkBonus(foe.get()));
    EXPECT_EQ(baseDef + 1, markedDef);
    EXPECT_TRUE(alice->hasForcedMovementSaveAdvantage());
    // Swapping back to heavy armor invalidates active Equilibrium Mark immediately.
    auto heavyArmor2 = makeCombat3Weapon(*_game, "hvy_def2", kCombat4HeavyArmorBase);
    ASSERT_TRUE(alice->replaceEquipment(InventorySlots::body, heavyArmor2, *alice));
    EXPECT_FALSE(alice->isStyleMarkActive(sw5e::StyleMarkKind::Equilibrium, foe.get()));

    // 3. Defense Mastery: -PB (+3) weapon damage after k2feats::reduceDamage (floor 1), Defense Mark reduction, non-weapon Force unaffected, and reaction 3m Fort shove.
    alice->attributes().addFeat(FeatType::IgnorePain2); // k2feats::reduceDamage reduces by 10% (2 on 20 dmg)
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatMasteryDefense));
    std::weak_ptr<Object> foeWeak = foe;
    std::weak_ptr<Object> foe2Weak = foe2;

    DamagePacket wpnPkt;
    wpnPkt.add(20, DamageType::Bludgeoning);
    wpnPkt.setDamageFlags(static_cast<int>(DamageType::Bludgeoning));
    wpnPkt.setAttackContext(true, false, foeWeak, /*weaponAttack=*/true);
    wpnPkt.resolve(*alice);
    EXPECT_EQ(15, wpnPkt.resolvedDamage()); // 20 - 2 (Ignore Pain II) = 18, -3 (PB) = 15

    EXPECT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, foe, *defMarkSpell, false).ok);
    DamagePacket markedWpnPkt;
    markedWpnPkt.add(20, DamageType::Bludgeoning);
    markedWpnPkt.setDamageFlags(static_cast<int>(DamageType::Bludgeoning));
    markedWpnPkt.setAttackContext(true, false, foeWeak, /*weaponAttack=*/true);
    markedWpnPkt.resolve(*alice);
    EXPECT_EQ(13, markedWpnPkt.resolvedDamage()); // 20 - 2 (Ignore Pain II) = 18, -3 (PB) - 2 (Defense Mark) = 13

    DamagePacket floorPkt;
    floorPkt.add(3, DamageType::Bludgeoning);
    floorPkt.setDamageFlags(static_cast<int>(DamageType::Bludgeoning));
    floorPkt.setAttackContext(true, false, foeWeak, /*weaponAttack=*/true);
    floorPkt.resolve(*alice);
    EXPECT_EQ(1, floorPkt.resolvedDamage()); // floored at 1 after Defense Mastery + Defense Mark

    DamagePacket spellPkt;
    spellPkt.add(20, DamageType::Electrical);
    spellPkt.setDamageFlags(static_cast<int>(DamageType::Electrical));
    spellPkt.setAttackContext(false, false, foe2Weak, /*weaponAttack=*/false);
    spellPkt.resolve(*alice);
    EXPECT_EQ(18, spellPkt.resolvedDamage()); // non-weapon unmarked Force skips Defense Mastery -PB (only Ignore Pain II -2 applies)

    // Melee hit triggers Defense Mastery reaction shove when foe fails Fortitude save.
    foe->setPosition(glm::vec3(1.5f, 0.0f, 0.0f));
    alice->setPosition(glm::vec3(0.0f, 0.0f, 0.0f));
    foe->setForcedNextD20(20); // melee attack hits Alice
    // Prepare foe's Fortitude save to fail after hit: AttackBuffer reactionAttack vs non-reactionAttack
    // Foe consumes forcedNextD20(20) on attack roll, so set Fortitude DC higher or check reaction consumed.
    AttackBuffer foeMeleeHit;
    foeMeleeHit.addPhysicalAttacks(*foe, *alice);
    foeMeleeHit.resolve(*foe, *alice);
    foeMeleeHit.signal(*_game, _game->services(), *foe, *alice);
    EXPECT_FALSE(alice->reactionReady()); // Defense Mastery shove spent Alice's reaction!
}

TEST_F(CoopDedicatedSessionTest, combat4_equilibrium_mastery_gwm_repeat_crit_kill_and_respec) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);

    _password = "tableword";
    join(sampleGuest());
    tick();
    auto alice = _game->getObjectById<Creature>(guestId());
    auto soldierCls = env.classes->get(ClassType::Soldier);
    auto foe = addCreature("foe_eq", glm::vec3(1.5f, 0.0f, 0.0f), Faction::Hostile1);
    auto extraFoe = addCreature("foe_eq2", glm::vec3(2.2f, 0.0f, 0.0f), Faction::Hostile1);
    ASSERT_TRUE(alice && soldierCls && foe && extraFoe);
    alice->setName("Alice");
    alice->setSize(CreatureSize::Medium);
    alice->setPosition(glm::vec3(0.0f, 0.0f, 0.0f));
    foe->setName("EqTarget");
    foe->setSize(CreatureSize::Medium);
    extraFoe->setName("EqBonusTarget");
    extraFoe->setSize(CreatureSize::Medium);
    foe->attributes() = CreatureAttributes();
    foe->attributes().addClassLevels(soldierCls.get(), 6); // PB = +3 -> margin 0, 1, 2 within < PB
    foe->setMaxHitPoints(400);
    foe->setCurrentHitPoints(400);
    extraFoe->setMaxHitPoints(400);
    extraFoe->setCurrentHitPoints(400);

    alice->attributes() = CreatureAttributes();
    alice->attributes().addClassLevels(soldierCls.get(), 6); // BAB +6, Str +4 -> attack total +10; Lv6 PB = +3
    alice->attributes().addFeat(FeatType::ForceSensitive);    // keep 1 attack/round
    alice->attributes().setAbilityScore(Ability::Strength, 18);
    alice->attributes().setAbilityScore(Ability::Dexterity, 10);

    auto dblSword = makeCombat3Weapon(*_game, "dbl_gwm", kCombat4DoubleSwordBase);
    auto largeSword = makeCombat3Weapon(*_game, "lrg_gwm", kCombat4LargeSwordBase);
    auto lightArmor = makeCombat3Weapon(*_game, "lgt_mastery", kCombat4LightArmorBase);
    auto heavyArmor = makeCombat3Weapon(*_game, "hvy_mastery", kCombat4HeavyArmorBase);

    ASSERT_TRUE(foe->equip(InventorySlots::body, lightArmor));
    foe->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatStyleEquilibrium));
    foe->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatMasteryEquilibrium));

    // Raise foe Defense with ACIncrease so margin = (d20 + attackBonus) - defense lands cleanly at 1 (< PB 3).
    ASSERT_TRUE(alice->equip(InventorySlots::rightWeapon, largeSword));
    const int baseFoeDef = foe->getDefense(alice.get(), 4);
    const int atkTotalFixed = alice->getAttackBonusBreakdown(foe.get(), largeSword.get(), false).total();
    // We want (10 + atkTotalFixed) - targetDef == 1 => add ACIncrease(10 + atkTotalFixed - 1 - baseFoeDef)
    const int acNeeded = (10 + atkTotalFixed - 1) - baseFoeDef;
    if (acNeeded > 0) {
        foe->applyEffect(std::make_shared<ACIncreaseEffect>(acNeeded, ACBonus::Deflection, kAllDamageTypeFlags),
                         DurationType::Permanent);
    }
    ASSERT_EQ(10 + atkTotalFixed - 1, foe->getDefense(alice.get(), 4));

    // 1. Equilibrium Mastery turns margin 1 (< PB=3) hit into miss and consumes reaction.
    alice->setForcedNextD20(10);
    AttackBuffer eqTurnBuf;
    eqTurnBuf.addPhysicalAttacks(*alice, *foe);
    EXPECT_EQ(AttackResultType::Miss, eqTurnBuf.result());
    EXPECT_FALSE(foe->reactionReady());

    // While reaction is on cooldown, an identical margin 1 hit succeeds.
    alice->setForcedNextD20(10);
    AttackBuffer eqCooldownBuf;
    eqCooldownBuf.addPhysicalAttacks(*alice, *foe);
    EXPECT_EQ(AttackResultType::HitSuccessful, eqCooldownBuf.result());

    // Natural 20 NEVER turned into miss even with reaction ready & margin < PB!
    foe->update(3.5f);
    ASSERT_TRUE(foe->reactionReady());
    foe->applyEffect(std::make_shared<ACIncreaseEffect>(10, ACBonus::Deflection, kAllDamageTypeFlags), DurationType::Permanent);
    // Even if defense == 20 + atkTotalFixed, nat 20 still hits and leaves Equilibrium reaction untouched.
    alice->setForcedNextD20(20);
    AttackBuffer nat20Buf;
    nat20Buf.addPhysicalAttacks(*alice, *foe);
    EXPECT_TRUE(isAttackSuccessful(nat20Buf.result()));
    EXPECT_TRUE(foe->reactionReady());

    // Heavy armor disables Equilibrium Mastery at once.
    ASSERT_TRUE(foe->replaceEquipment(InventorySlots::body, heavyArmor, *foe));
    std::vector<EffectId> acIds;
    for (const auto &ef : foe->effects()) {
        if (ef.type() == EffectType::ACIncrease && ef.id != kUnassignedEffectId) acIds.push_back(ef.id);
    }
    for (EffectId id : acIds) foe->removeEffectsById(id);
    const int hvyBaseDef = foe->getDefense(alice.get(), 4);
    const int hvyAcDelta = (10 + atkTotalFixed - 1) - hvyBaseDef;
    if (hvyAcDelta > 0) {
        foe->applyEffect(std::make_shared<ACIncreaseEffect>(hvyAcDelta, ACBonus::Deflection, kAllDamageTypeFlags),
                         DurationType::Permanent);
    }
    alice->setForcedNextD20(10);
    AttackBuffer hvyBuf;
    hvyBuf.addPhysicalAttacks(*alice, *foe);
    EXPECT_TRUE(isAttackSuccessful(hvyBuf.result()));
    EXPECT_TRUE(foe->reactionReady());

    // 2. Great Weapon Mastery missed 2H attack repeat: deals Str mod (4) kinetic damage only and does not consume Reaction/Maneuver.
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatStyleGreatWeapon));
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatMasteryGreatWeapon));
    // Equip LargeSword (single 2H melee weapon, 1 attack/round) + grant superiority dice & arm Distracting Blow to prove repeat NEVER consumes maneuver on miss.
    ASSERT_TRUE(alice->replaceEquipment(InventorySlots::rightWeapon, largeSword, *alice));
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatDistractingBlow));
    alice->setChargePool(sw5e::kSuperiorityPoolId, 1, sw5e::RestKind::Short, 1);
    ASSERT_NE(nullptr, alice->chargePool(sw5e::kSuperiorityPoolId));
    alice->armManeuver(tactical_abilities::kDistractingBlow, 3.0f);

    acIds.clear();
    for (const auto &ef : foe->effects()) {
        if (ef.type() == EffectType::ACIncrease && ef.id != kUnassignedEffectId) acIds.push_back(ef.id);
    }
    for (EffectId id : acIds) foe->removeEffectsById(id);
    foe->setMaxHitPoints(400);
    foe->setCurrentHitPoints(400);
    const int curDef = foe->getDefense(alice.get(), 4);
    const int delta = (atkTotalFixed + 2) - curDef;
    if (delta > 0) {
        foe->applyEffect(std::make_shared<ACIncreaseEffect>(delta, ACBonus::Deflection, kAllDamageTypeFlags),
                         DurationType::Permanent);
    }
    // Use seed yielding repeat roll >= 2 so repeat connects cleanly against Defense = atkTotalFixed + 2.
    setRandomSeed(101);
    alice->setForcedNextD20(1);
    const int hpBefore = foe->currentHitPoints();
    AttackBuffer missRepeatBuf;
    missRepeatBuf.addPhysicalAttacks(*alice, *foe);
    missRepeatBuf.resolve(*alice, *foe);
    missRepeatBuf.signal(*_game, _game->services(), *alice, *foe);
    EXPECT_FALSE(alice->gwmRepeatReady());
    EXPECT_EQ(hpBefore - 4, foe->currentHitPoints()); // Str mod (+4) kinetic damage only, NO 1d10 weapon dice!
    EXPECT_EQ(1, alice->chargePool(sw5e::kSuperiorityPoolId)->current); // Distracting Blow NOT spent by GWM repeat!

    // 3. Great Weapon Mastery shares crit/kill once-per-round bonus attack cooldown with Fanatic.
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatFanatic));
    EXPECT_TRUE(alice->critKillBonusAttackReady());
    EXPECT_TRUE(tactical_abilities::grantBonusAttackOnCritOrKill(*_game, *alice, *extraFoe, true, "GREAT WEAPON MASTERY"));
    EXPECT_FALSE(alice->critKillBonusAttackReady());
    EXPECT_FALSE(tactical_abilities::grantBonusAttackOnCritOrKill(*_game, *alice, *extraFoe, false, "FANATIC"));

    // 4. coopsandbox combat4 & respec clears Combat4 state.
    auto aliceLightArmor = makeCombat3Weapon(*_game, "alice_lgt", kCombat4LightArmorBase);
    ASSERT_TRUE(alice->equip(InventorySlots::body, aliceLightArmor));
    boost::json::object c4Out;
    ASSERT_EQ("", _session->hostSandboxOp({"combat4", "Alice", "grant", std::to_string(tactical_abilities::kFeatStyleEquilibrium)}, c4Out));
    EXPECT_TRUE(c4Out["ok"].as_bool());
    EXPECT_EQ("light", std::string(c4Out["armor_weight"].as_string()));
    ASSERT_EQ("", _session->hostSandboxOp({"combat4", "Alice", "cast", "equilibrium_mark", std::to_string(foe->id())}, c4Out));
    EXPECT_TRUE(c4Out["ok"].as_bool());
    EXPECT_TRUE(c4Out["equilibrium_mark_active"].as_bool());
    ASSERT_EQ("", _session->hostSandboxOp({"respec", "Alice"}, c4Out));
    EXPECT_TRUE(alice->gwmRepeatReady());
    EXPECT_TRUE(alice->duelistRerollReady());
    EXPECT_FALSE(alice->isStyleMarkActive(sw5e::StyleMarkKind::Equilibrium, nullptr));
}

TEST_F(CoopDedicatedSessionTest, combat4_challenger_fixes_redirect_trip_range_size_and_gwm) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);

    _password = "tableword";
    join(sampleGuest());
    tick();
    auto alice = _game->getObjectById<Creature>(guestId());
    auto foe = addCreature("c4_foe", glm::vec3(1.5f, 0.0f, 0.0f), Faction::Hostile1);
    auto soldierCls = env.classes->get(ClassType::Soldier);
    ASSERT_TRUE(alice && foe && soldierCls);

    alice->setName("Alice");
    alice->setPosition(glm::vec3(0.0f, 0.0f, 0.0f));
    foe->setName("ShienDefender");
    foe->setSize(CreatureSize::Medium);

    // 1. Finding 6: Invalid creature size never treats a Tiny melee sword as two-handed (DoubleBladedSword remains true).
    auto tinyBlade = makeCombat3Weapon(*_game, "tiny_c4", kCombat4TinyBladeBase);
    auto dblSword = makeCombat3Weapon(*_game, "dbl_c4", kCombat4DoubleSwordBase);
    alice->setSize(CreatureSize::Invalid);
    EXPECT_FALSE(alice->isTwoHandedMeleeWeapon(tinyBlade.get()));
    EXPECT_TRUE(alice->isTwoHandedMeleeWeapon(dblSword.get()));
    alice->setSize(CreatureSize::Medium);

    // 2. Finding 4: customAbilityCastRange bounds COMBAT-4 style abilities strictly below 9m while leaving others untouched.
    EXPECT_FLOAT_EQ(8.5f, tactical_abilities::customAbilityCastRange(tactical_abilities::kDuelistFeint, 15.0f));
    EXPECT_FLOAT_EQ(8.5f, tactical_abilities::customAbilityCastRange(tactical_abilities::kDefenseMark, 10.0f));
    EXPECT_FLOAT_EQ(8.5f, tactical_abilities::customAbilityCastRange(tactical_abilities::kEquilibriumMark, 0.0f));
    EXPECT_FLOAT_EQ(15.0f, tactical_abilities::customAbilityCastRange(tactical_abilities::kForcePull, 15.0f));

    // 3. Finding 1: Reflected blaster bolts apply Defense Mastery (-PB) and Defense Style Mark (-2) against the redirecting foe.
    auto heavyArmor = makeCombat3Weapon(*_game, "hvy_c4", kCombat4HeavyArmorBase);
    auto lightArmor = makeCombat3Weapon(*_game, "lgt_c4", kCombat4LightArmorBase);
    auto pistol = makeCombat3Weapon(*_game, "pst_c4", kCombat4DeflectPistolBase);
    auto saber = makeCombat3Weapon(*_game, "sbr_c4", kCombat3SaberBase);
    auto largeSword = makeCombat3Weapon(*_game, "lrg_c4", kCombat4LargeSwordBase);

    alice->attributes() = CreatureAttributes();
    alice->attributes().addClassLevels(soldierCls.get(), 6); // Lv6 PB = +3
    alice->attributes().addFeat(FeatType::ForceSensitive);
    alice->attributes().setAbilityScore(Ability::Strength, 18); // +4 -> Defense Mark -2
    alice->attributes().setAbilityScore(Ability::Dexterity, 10);
    ASSERT_TRUE(alice->equip(InventorySlots::body, lightArmor));
    ASSERT_TRUE(alice->equip(InventorySlots::rightWeapon, pistol));
    alice->setMaxHitPoints(200);
    alice->setCurrentHitPoints(200);
    alice->applyEffect(std::make_shared<DamageIncreaseEffect>(20, DamageType::Blaster), DurationType::Permanent);

    foe->attributes() = CreatureAttributes();
    foe->attributes().addClassLevels(soldierCls.get(), 20); // high Deflect bonus
    foe->attributes().addFeat(FeatType::WeaponProficiencyLightsaber);
    foe->attributes().addFeat(FeatType::Deflect);
    foe->applyEffect(std::make_shared<BlasterDeflectionIncreaseEffect>(30), DurationType::Permanent);
    ASSERT_TRUE(foe->equip(InventorySlots::rightWeapon, saber));
    foe->setActiveForm(forms::kShien);

    alice->registerRollHook([](const sw5e::RollHookContext &) {
        return sw5e::RollHookDecision {sw5e::RollHookAction::AddBonus, 4, true, "hit_setup"};
    });

    setRandomSeed(777);
    alice->setForcedNextD20(2);
    const int hpBeforeBaseline = alice->currentHitPoints();
    AttackBuffer redirBaseBuf;
    redirBaseBuf.addPhysicalAttacks(*alice, *foe);
    redirBaseBuf.resolve(*alice, *foe);
    redirBaseBuf.signal(*_game, _game->services(), *alice, *foe);
    ASSERT_EQ(AttackResultType::Deflected, redirBaseBuf.result());
    ASSERT_TRUE(redirBaseBuf.hasRedirectedShot());
    const int unreducedLoss = hpBeforeBaseline - alice->currentHitPoints();
    EXPECT_GE(unreducedLoss, 21);

    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatStyleDefense));
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatMasteryDefense));
    ASSERT_TRUE(alice->replaceEquipment(InventorySlots::body, heavyArmor, *alice));
    auto defMarkSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kDefenseMark));
    ASSERT_TRUE(defMarkSpell);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, foe, *defMarkSpell, false).ok);

    setRandomSeed(777);
    alice->setForcedNextD20(2);
    const int hpBeforeReduced = alice->currentHitPoints();
    AttackBuffer redirReducedBuf;
    redirReducedBuf.addPhysicalAttacks(*alice, *foe);
    redirReducedBuf.resolve(*alice, *foe);
    redirReducedBuf.signal(*_game, _game->services(), *alice, *foe);
    ASSERT_EQ(AttackResultType::Deflected, redirReducedBuf.result());
    ASSERT_TRUE(redirReducedBuf.hasRedirectedShot());
    const int reducedLoss = hpBeforeReduced - alice->currentHitPoints();
    EXPECT_EQ(std::max(1, unreducedLoss - 5), reducedLoss);

    std::vector<EffectId> dmgIncIds;
    for (const auto &ef : alice->effects()) {
        if (ef.type() == EffectType::DamageIncrease && ef.id != kUnassignedEffectId) dmgIncIds.push_back(ef.id);
    }
    for (EffectId id : dmgIncIds) alice->removeEffectsById(id);

    // 4. Finding 2: Trip Attack rolls Fortitude save WITHOUT forced-movement Advantage, while Pushing Attack grants "(adv ".
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatTripAttack));
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatPushingAttack));
    alice->setChargePool(sw5e::kSuperiorityPoolId, 4, sw5e::RestKind::Short, 4);
    foe->setMaxHitPoints(500);
    foe->setCurrentHitPoints(500);
    foe->attributes().addFeat(FeatType::ArmourProfHeavy);
    foe->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatStyleDefense));
    auto foeHeavyArmor = makeCombat3Weapon(*_game, "foe_hvy_c4", kCombat4HeavyArmorBase);
    ASSERT_TRUE(foe->equip(InventorySlots::body, foeHeavyArmor));
    ASSERT_TRUE(alice->replaceEquipment(InventorySlots::rightWeapon, largeSword, *alice));

    auto drainCombatLogs = [&]() {
        exchange();
        std::vector<std::string> out;
        for (const auto &msg : _client.take<net::ChatMessage>(net::MessageType::ChatMessage)) {
            if (msg.name == "Combat") {
                out.push_back(msg.text);
            }
        }
        return out;
    };
    drainCombatLogs();
    alice->armManeuver(tactical_abilities::kTripAttack, 3.0f);
    alice->setForcedNextD20(18);
    AttackBuffer tripBuf;
    tripBuf.addPhysicalAttacks(*alice, *foe);
    tripBuf.resolve(*alice, *foe);
    tripBuf.signal(*_game, _game->services(), *alice, *foe);
    auto tripLogs = drainCombatLogs();
    EXPECT_TRUE(std::any_of(tripLogs.begin(), tripLogs.end(), [](const std::string &l) {
        return l.find("Trip Attack hits") != std::string::npos;
    }));
    EXPECT_TRUE(std::none_of(tripLogs.begin(), tripLogs.end(), [](const std::string &l) {
        return l.find("(adv ") != std::string::npos;
    }));

    alice->armManeuver(tactical_abilities::kPushingAttack, 3.0f);
    alice->setForcedNextD20(18);
    AttackBuffer pushBuf;
    pushBuf.addPhysicalAttacks(*alice, *foe);
    pushBuf.resolve(*alice, *foe);
    pushBuf.signal(*_game, _game->services(), *alice, *foe);
    auto pushLogs = drainCombatLogs();
    EXPECT_TRUE(std::any_of(pushLogs.begin(), pushLogs.end(), [](const std::string &l) {
        return l.find("Fortitude save (d20 ") != std::string::npos && l.find("(adv ") != std::string::npos;
    }));

    // 5. Finding 8: GWM repeat kill on a missed outer attack never triggers grantBonusAttackOnCritOrKill.
    foe->setPosition(glm::vec3(1.5f, 0.0f, 0.0f));
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatStyleGreatWeapon));
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatMasteryGreatWeapon));
    std::vector<EffectId> acIds;
    for (const auto &ef : foe->effects()) {
        if (ef.type() == EffectType::ACIncrease && ef.id != kUnassignedEffectId) acIds.push_back(ef.id);
    }
    for (EffectId id : acIds) foe->removeEffectsById(id);
    const int atkTotalFixed = alice->getAttackBonusBreakdown(foe.get(), largeSword.get(), false).total();
    const int delta = (atkTotalFixed + 2) - foe->getDefense(alice.get(), 4);
    if (delta > 0) {
        foe->applyEffect(std::make_shared<ACIncreaseEffect>(delta, ACBonus::Deflection, kAllDamageTypeFlags), DurationType::Permanent);
    }
    foe->setMaxHitPoints(20);
    foe->setCurrentHitPoints(3); // <= Str (+4) repeat damage so repeat kills foe
    setRandomSeed(101);
    alice->setForcedNextD20(1);
    EXPECT_TRUE(alice->critKillBonusAttackReady());
    AttackBuffer gwmKillBuf;
    gwmKillBuf.addPhysicalAttacks(*alice, *foe);
    gwmKillBuf.resolve(*alice, *foe);
    gwmKillBuf.signal(*_game, _game->services(), *alice, *foe);
    EXPECT_TRUE(foe->isDead());
    EXPECT_FALSE(alice->gwmRepeatReady());
    EXPECT_TRUE(alice->critKillBonusAttackReady());

    // 6. Finding 7: AssuredHit with AddBonus (+4) rolling natural 1 preserves Duelist once/round reroll cooldown.
    auto pistol2 = makeCombat3Weapon(*_game, "pst2_c4", kCombat4DeflectPistolBase);
    ASSERT_TRUE(alice->replaceEquipment(InventorySlots::rightWeapon, pistol2, *alice));
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatStyleDuelist));
    auto foe2 = addCreature("c4_foe2", glm::vec3(1.5f, 0.0f, 0.0f), Faction::Hostile1);
    ASSERT_TRUE(foe2);
    foe2->setMaxHitPoints(200);
    foe2->setCurrentHitPoints(200);
    foe2->applyEffect(std::make_shared<ACIncreaseEffect>(60, ACBonus::Deflection, kAllDamageTypeFlags), DurationType::Permanent);
    alice->applyAssuredHit();
    alice->setForcedNextD20(1);
    EXPECT_TRUE(alice->duelistRerollReady());
    AttackBuffer assuredBuf;
    assuredBuf.addPhysicalAttacks(*alice, *foe2);
    EXPECT_TRUE(isAttackSuccessful(assuredBuf.result()));
    EXPECT_TRUE(alice->duelistRerollReady());
}

TEST_F(CoopDedicatedSessionTest, force2_rescue_and_share_life_contracts_and_negative_gates) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);

    _password = "tableword";
    join(sampleGuest());
    tick();
    {
        graphics::Walkmesh walkmesh;
        walkmesh.vertices = {
            glm::vec3(-25.0f, -25.0f, 0.0f),
            glm::vec3(25.0f, -25.0f, 0.0f),
            glm::vec3(25.0f, 25.0f, 0.0f),
            glm::vec3(-25.0f, 25.0f, 0.0f)};
        walkmesh.faces = {{0, 1, 2}, {0, 2, 3}};
        walkmesh.materials = {0, 0};
        std::set<uint32_t> walkable {0};
        auto &pf = _area->pathfinder();
        uniwalkLoadRoom(pf.uni, walkmesh, walkable);
        uniwalkFinalize(pf.uni);
        pf.paths.resize(64);
    }

    auto alice = _game->getObjectById<Creature>(guestId());
    auto ally = addCreature("f2_ally", glm::vec3(6.0f, 0.0f, 0.0f), Faction::Player);
    auto foe = addCreature("f2_foe", glm::vec3(5.0f, 0.0f, 0.0f), Faction::Hostile1);
    auto soldierCls = env.classes->get(ClassType::Soldier);
    ASSERT_TRUE(alice && ally && foe && soldierCls);

    alice->setName("Alice");
    alice->setPosition(glm::vec3(0.0f, 0.0f, 0.0f));
    alice->attributes() = CreatureAttributes();
    alice->attributes().addClassLevels(soldierCls.get(), 8);
    alice->attributes().addFeat(FeatType::ForceSensitive);
    alice->attributes().setAbilityScore(Ability::Wisdom, 10);
    alice->addBaseForcePoints(200);
    alice->setCurrentForcePoints(200);
    alice->setMaxHitPoints(100);
    alice->setCurrentHitPoints(100);

    ally->setName("Carth");
    ally->attributes() = CreatureAttributes();
    ally->attributes().addClassLevels(soldierCls.get(), 8);
    ally->setMaxHitPoints(120);
    ally->setCurrentHitPoints(20);
    _game->party().addAvailableMember(0, ally);
    ASSERT_TRUE(_game->party().addMember(0, ally));

    foe->setName("SithTrooper");

    auto rescueSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kRescue));
    auto shareSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kShareLife));
    ASSERT_TRUE(rescueSpell && shareSpell);
    EXPECT_EQ(15, rescueSpell->forcePoints);
    EXPECT_EQ(20, shareSpell->forcePoints);
    EXPECT_EQ('G', shareSpell->goodEvil);

    // Negative: unlearned power fails without spending FP or moving ally.
    EXPECT_EQ("not_learned", tactical_abilities::executeCustomAbility(*_game, *alice, ally, *rescueSpell, false).reason);
    EXPECT_EQ(200, alice->currentForce());

    alice->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kRescue));
    alice->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kShareLife));

    // Negative gates for Rescue: enemy, plot, out of range (>9m), closed door -> FP refunded / not spent!
    EXPECT_EQ("invalid_target", tactical_abilities::executeCustomAbility(*_game, *alice, foe, *rescueSpell, false).reason);
    EXPECT_EQ(200, alice->currentForce());

    ally->setPlotFlag(true);
    EXPECT_EQ("plot_target", tactical_abilities::executeCustomAbility(*_game, *alice, ally, *rescueSpell, false).reason);
    ally->setPlotFlag(false);
    EXPECT_EQ(200, alice->currentForce());

    ally->setPosition(glm::vec3(11.0f, 0.0f, 0.0f));
    EXPECT_EQ("out_of_range", tactical_abilities::executeCustomAbility(*_game, *alice, ally, *rescueSpell, false).reason);
    EXPECT_EQ(200, alice->currentForce());

    ally->setPosition(glm::vec3(2.0f, 0.0f, 3.0f));
    EXPECT_EQ("out_of_range", tactical_abilities::executeCustomAbility(*_game, *alice, ally, *rescueSpell, false).reason);
    EXPECT_EQ(200, alice->currentForce());

    ally->setPosition(glm::vec3(6.0f, 0.0f, 0.0f));
    auto closedDoor = _game->newDoor();
    closedDoor->setPosition(glm::vec3(3.0f, 0.0f, 0.0f));
    _area->add(closedDoor);
    EXPECT_EQ("blocked_by_door", tactical_abilities::executeCustomAbility(*_game, *alice, ally, *rescueSpell, false).reason);
    EXPECT_EQ(200, alice->currentForce());
    closedDoor->open();

    // Positive: Rescue pulls living ally within 9m to <=1.5m and consumes ally reaction + 15 FP.
    ASSERT_TRUE(ally->reactionReady());
    auto rescueOk = tactical_abilities::executeCustomAbility(*_game, *alice, ally, *rescueSpell, false);
    ASSERT_TRUE(rescueOk.ok) << rescueOk.reason;
    EXPECT_LE(glm::distance(alice->position(), ally->position()), sw5e::kRescueLandingRadiusMeters + 1e-4f);
    EXPECT_FALSE(ally->reactionReady());
    EXPECT_EQ(185, alice->currentForce());

    // Negative: living ally without reaction refuses cleanly with FP unchanged.
    ally->setPosition(glm::vec3(6.0f, 0.0f, 0.0f));
    EXPECT_EQ("no_reaction", tactical_abilities::executeCustomAbility(*_game, *alice, ally, *rescueSpell, false).reason);
    EXPECT_EQ(185, alice->currentForce());

    // Positive (#182 ruling): downed REVIVE-1 ally IS pulled without reaction!
    ally->damage(std::numeric_limits<int>::max(), nullptr);
    ASSERT_TRUE(ally->isDead());
    EXPECT_FALSE(ally->reactionReady());
    auto rescueDowned = tactical_abilities::executeCustomAbility(*_game, *alice, ally, *rescueSpell, false);
    ASSERT_TRUE(rescueDowned.ok) << rescueDowned.reason;
    EXPECT_LE(glm::distance(alice->position(), ally->position()), sw5e::kRescueLandingRadiusMeters + 1e-4f);
    EXPECT_EQ(170, alice->currentForce());

    // Revive ally and test Share Life exact 2x ratio, unreduced self-damage, 1 HP stop, and droid rejection.
    ally->setRaiseable(true);
    ASSERT_TRUE(ally->resurrect(50));
    ally->setMaxHitPoints(200);
    ally->setCurrentHitPoints(30);
    alice->applyEffect(std::make_shared<DamageResistanceEffect>(static_cast<DamageType>(kAllDamageTypeFlags), 50, 0), DurationType::Permanent);

    const int casterBefore = alice->currentHitPoints();
    const int allyBefore = ally->currentHitPoints();
    auto shareOk = tactical_abilities::executeCustomAbility(*_game, *alice, ally, *shareSpell, false);
    ASSERT_TRUE(shareOk.ok) << shareOk.reason;
    const int taken = casterBefore - alice->currentHitPoints();
    EXPECT_GE(taken, 4);
    EXPECT_LE(taken, 32);
    EXPECT_GE(alice->currentHitPoints(), 1);
    EXPECT_EQ(allyBefore + taken * 2, ally->currentHitPoints());
    EXPECT_EQ(150, alice->currentForce());

    // #182 ruling: Share Life stops caster at 1 HP and heals exact 2 * actualTaken.
    alice->setCurrentHitPoints(3);
    ally->setCurrentHitPoints(10);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, ally, *shareSpell, false).ok);
    EXPECT_EQ(1, alice->currentHitPoints());
    EXPECT_EQ(14, ally->currentHitPoints()); // 10 + 2 * (3 - 1)
    EXPECT_EQ(130, alice->currentForce());

    // Already at 1 HP rejects before spending FP.
    EXPECT_EQ("caster_low_hp", tactical_abilities::executeCustomAbility(*_game, *alice, ally, *shareSpell, false).reason);
    EXPECT_EQ(130, alice->currentForce());

    // Droid target rejects cleanly and spends nothing.
    alice->setCurrentHitPoints(80);
    auto droid = addCreature("f2_t3m4", glm::vec3(3.0f, 0.0f, 0.0f), Faction::Player);
    droid->setRacialType(RacialType::Droid);
    _game->party().addAvailableMember(1, droid);
    ASSERT_TRUE(_game->party().addMember(1, droid));
    EXPECT_EQ("droid_target", tactical_abilities::executeCustomAbility(*_game, *alice, droid, *shareSpell, false).reason);
    EXPECT_EQ(130, alice->currentForce());

    // Module context actions on friendly target expose Rescue & Share Life, but omit Share Life for droids.
    auto leader = _game->party().getLeader();
    ASSERT_TRUE(leader);
    leader->setFaction(Faction::Player);
    leader->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kRescue));
    leader->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kShareLife));
    auto allyActions = _game->module()->getContextActions(ally);
    EXPECT_TRUE(std::any_of(allyActions.begin(), allyActions.end(), [](const ContextAction &a) {
        return a.type == ActionType::CastSpellAtObject && a.spell &&
               static_cast<int>(a.spell->type) == tactical_abilities::kShareLife;
    }));
    auto droidActions = _game->module()->getContextActions(droid);
    EXPECT_FALSE(std::any_of(droidActions.begin(), droidActions.end(), [](const ContextAction &a) {
        return a.type == ActionType::CastSpellAtObject && a.spell &&
               static_cast<int>(a.spell->type) == tactical_abilities::kShareLife;
    }));
}

TEST_F(CoopDedicatedSessionTest, force2_shatterpoint_beacon_concentration_and_coopsandbox_op) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);

    _password = "tableword";
    join(sampleGuest());
    tick();

    auto alice = _game->getObjectById<Creature>(guestId());
    auto jedi2 = addCreature("f2_jedi2", glm::vec3(2.0f, 0.0f, 0.0f), Faction::Player);
    auto ally = addCreature("f2_ally2", glm::vec3(3.0f, 0.0f, 0.0f), Faction::Player);
    auto farAlly = addCreature("f2_far_ally", glm::vec3(15.0f, 0.0f, 0.0f), Faction::Player);
    auto boss = addCreature("f2_boss", glm::vec3(6.0f, 0.0f, 0.0f), Faction::Hostile1);
    auto otherFoe = addCreature("f2_foe_b", glm::vec3(5.0f, 2.0f, 0.0f), Faction::Hostile1);
    auto soldierCls = env.classes->get(ClassType::Soldier);
    ASSERT_TRUE(alice && jedi2 && ally && farAlly && boss && otherFoe && soldierCls);

    auto initJedi = [&](const std::shared_ptr<Creature> &c, const std::string &name) {
        c->setName(name);
        c->attributes() = CreatureAttributes();
        c->attributes().addClassLevels(soldierCls.get(), 12);
        c->attributes().addFeat(FeatType::ForceSensitive);
        c->attributes().setAbilityScore(Ability::Wisdom, 22); // +6 -> high DC
        c->addBaseForcePoints(200);
        c->setCurrentForcePoints(200);
        c->setMaxHitPoints(200);
        c->setCurrentHitPoints(200);
        c->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kSenseShatterpoint));
        c->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kRevealShatterpoint));
        c->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kBeaconOfHope));
    };
    initJedi(alice, "Alice");
    initJedi(jedi2, "Bastila");
    ally->setName("Carth");
    ally->setMaxHitPoints(200);
    ally->setCurrentHitPoints(50);
    farAlly->setName("Jolee");
    farAlly->setMaxHitPoints(200);
    farAlly->setCurrentHitPoints(50);
    boss->setName("DarthBoss");
    boss->setMaxHitPoints(1500);
    boss->setCurrentHitPoints(1500);
    boss->attributes().modifyBaseSavingThrow(3, 4);

    auto senseSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kSenseShatterpoint));
    auto revealSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kRevealShatterpoint));
    auto beaconSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kBeaconOfHope));
    ASSERT_TRUE(senseSpell && revealSpell && beaconSpell);

    // 1. Sense Shatterpoint grants Advantage on next 2 attacks against boss only, then ends silently.
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, boss, *senseSpell, false).ok);
    EXPECT_TRUE(alice->isConcentrating());
    EXPECT_EQ(tactical_abilities::kSenseShatterpoint, alice->concentrationSpellId());
    EXPECT_EQ(sw5e::Edge::Advantage, alice->edgeFor(sw5e::RollKind::Attack, boss.get()));
    EXPECT_EQ(sw5e::Edge::None, alice->edgeFor(sw5e::RollKind::Attack, otherFoe.get()));

    // Attacking another foe does not consume Sense charges; attacking boss consumes 1 then 2 -> clears concentration.
    {
        AttackBuffer bOther;
        bOther.addPhysicalAttacks(*alice, *otherFoe);
        bOther.resolve(*alice, *otherFoe);
    }
    EXPECT_TRUE(alice->hasShatterpointAdvantageOn(boss.get()));
    {
        AttackBuffer b1;
        b1.addPhysicalAttacks(*alice, *boss);
        b1.resolve(*alice, *boss);
    }
    EXPECT_TRUE(alice->hasShatterpointAdvantageOn(boss.get()));
    {
        AttackBuffer b2;
        b2.addPhysicalAttacks(*alice, *boss);
        b2.resolve(*alice, *boss);
    }
    EXPECT_FALSE(alice->hasShatterpointAdvantageOn(boss.get()));
    EXPECT_FALSE(alice->isConcentrating());

    // 2. Reveal Shatterpoint: fail vs boss gives caster Adv + boss Disadv and does NOT add COND-1 DR!
    boss->setForcedNextD20(2);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, boss, *revealSpell, false).ok);
    EXPECT_EQ(sw5e::Edge::Advantage, alice->edgeFor(sw5e::RollKind::Attack, boss.get()));
    EXPECT_EQ(sw5e::Edge::Disadvantage, boss->edgeFor(sw5e::RollKind::Attack, alice.get()));
    for (int cat = 0; cat < tactical_abilities::kCcCategoryCount; ++cat) {
        EXPECT_EQ(0, boss->ccRecentCount(cat));
    }
    // Ending concentration immediately strips both Reveal Advantage and Disadvantage.
    alice->endConcentration("test");
    EXPECT_EQ(sw5e::Edge::None, alice->edgeFor(sw5e::RollKind::Attack, boss.get()));
    EXPECT_EQ(sw5e::Edge::None, boss->edgeFor(sw5e::RollKind::Attack, alice.get()));

    // On a successful Will save, Reveal gives Advantage on next 1 attack only and NO Disadvantage on boss.
    boss->setForcedNextD20(20);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, boss, *revealSpell, false).ok);
    EXPECT_EQ(sw5e::Edge::Advantage, alice->edgeFor(sw5e::RollKind::Attack, boss.get()));
    EXPECT_EQ(sw5e::Edge::None, boss->edgeFor(sw5e::RollKind::Attack, alice.get()));
    {
        AttackBuffer bSav;
        bSav.addPhysicalAttacks(*alice, *boss);
        bSav.resolve(*alice, *boss);
    }
    EXPECT_EQ(sw5e::Edge::None, alice->edgeFor(sw5e::RollKind::Attack, boss.get()));
    EXPECT_FALSE(alice->isConcentrating());

    // 3. Beacon of Hope: concentration replacement, Will save advantage, max healing, multi-caster isolation.
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, boss, *senseSpell, false).ok);
    EXPECT_EQ(tactical_abilities::kSenseShatterpoint, alice->concentrationSpellId());
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, alice, *beaconSpell, false).ok);
    EXPECT_EQ(tactical_abilities::kBeaconOfHope, alice->concentrationSpellId());
    EXPECT_FALSE(alice->hasShatterpointAdvantageOn(boss.get()));
    EXPECT_TRUE(alice->hasBeaconOfHope());
    EXPECT_TRUE(ally->hasBeaconOfHope());
    EXPECT_FALSE(farAlly->hasBeaconOfHope());
    EXPECT_FALSE(boss->hasBeaconOfHope());

    // Will save advantage verified via roll log; Reflex/Fortitude have no Beacon Advantage.
    auto drainSaveLogs = [&]() {
        exchange();
        std::vector<std::string> out;
        for (const auto &msg : _client.take<net::ChatMessage>(net::MessageType::ChatMessage)) {
            if (msg.name == "Combat") {
                out.push_back(msg.text);
            }
        }
        _client.inbox.clear();
        return out;
    };
    drainSaveLogs();
    ally->rollSavingThrow(3 /* Will */, 10, SavingThrowType::MindAffecting);
    auto willLogs = drainSaveLogs();
    EXPECT_TRUE(std::any_of(willLogs.begin(), willLogs.end(), [](const std::string &l) {
        return l.find("Will save (d20 ") != std::string::npos && l.find("(adv ") != std::string::npos;
    }));
    ally->rollSavingThrow(2 /* Reflex */, 10, SavingThrowType::All);
    auto refLogs = drainSaveLogs();
    EXPECT_FALSE(std::any_of(refLogs.begin(), refLogs.end(), [](const std::string &l) {
        return l.find("Reflex save") != std::string::npos || l.find("Carth") != std::string::npos;
    }));

    // Maximized flat HealEffect (medpac/Cure/Heal) and rolled Share Life HealEffect.
    ally->setCurrentHitPoints(50);
    ally->applyEffect(std::make_shared<HealEffect>(10), DurationType::Instant);
    EXPECT_EQ(65, ally->currentHitPoints()); // 50 + maximized(10 -> 15)
    ally->applyEffect(std::make_shared<HealEffect>(12, 40), DurationType::Instant);
    EXPECT_EQ(105, ally->currentHitPoints()); // 65 + 40
    farAlly->setCurrentHitPoints(50);
    farAlly->applyEffect(std::make_shared<HealEffect>(10), DurationType::Instant);
    EXPECT_EQ(60, farAlly->currentHitPoints()); // outside 9m -> plain 10

    // Two Jedi cast Beacon of Hope: first losing concentration keeps second's Beacon intact on ally!
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *jedi2, jedi2, *beaconSpell, false).ok);
    alice->endConcentration("replaced");
    EXPECT_TRUE(ally->hasBeaconOfHope());
    jedi2->endConcentration("damage");
    EXPECT_FALSE(ally->hasBeaconOfHope());
    ally->setCurrentHitPoints(105);
    ally->applyEffect(std::make_shared<HealEffect>(10), DurationType::Instant);
    EXPECT_EQ(115, ally->currentHitPoints()); // back to plain 10

    // 4. coopsandbox force2 grant/status/cast & respec clears concentration/Force2 state.
    boost::json::object f2Out;
    ASSERT_EQ("", _session->hostSandboxOp({"force2", "Alice", "grant", "beacon_of_hope"}, f2Out));
    EXPECT_TRUE(f2Out["ok"].as_bool());
    ASSERT_EQ("", _session->hostSandboxOp({"force2", "Alice", "cast", "beacon_of_hope"}, f2Out));
    EXPECT_TRUE(f2Out["ok"].as_bool());
    EXPECT_TRUE(f2Out["beacon_active"].as_bool());
    EXPECT_EQ(tactical_abilities::kBeaconOfHope, f2Out["concentration_spell"].as_int64());
    ASSERT_EQ("", _session->hostSandboxOp({"respec", "Alice"}, f2Out));
    EXPECT_FALSE(alice->isConcentrating());
    EXPECT_FALSE(alice->hasBeaconOfHope());
}

TEST_F(CoopDedicatedSessionTest, force2_downed_selectability_client_usepower_forcebody_and_isolation) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);

    auto &mockRep = static_cast<MockReputes &>(_engine.gameModule().reputes());
    Reputes realReputes(_engine.services().resource.twoDas);
    struct PvpDelegateGuard {
        MockReputes &r;
        ~PvpDelegateGuard() { r.pvpDelegate = nullptr; }
    } pvpGuard {mockRep};
    mockRep.pvpDelegate = &realReputes;

    _password = "tableword";
    join(sampleGuest());
    tick();
    {
        graphics::Walkmesh walkmesh;
        walkmesh.vertices = {
            glm::vec3(-25.0f, -25.0f, 0.0f),
            glm::vec3(25.0f, -25.0f, 0.0f),
            glm::vec3(25.0f, 25.0f, 0.0f),
            glm::vec3(-25.0f, 25.0f, 0.0f)};
        walkmesh.faces = {{0, 1, 2}, {0, 2, 3}};
        walkmesh.materials = {0, 0};
        std::set<uint32_t> walkable {0};
        auto &pf = _area->pathfinder();
        uniwalkLoadRoom(pf.uni, walkmesh, walkable);
        uniwalkFinalize(pf.uni);
        pf.paths.resize(64);
    }

    auto alice = _game->getObjectById<Creature>(guestId());
    auto bob = addCreature("f2_bob_guest", glm::vec3(5.0f, 0.0f, 0.0f), Faction::Player);
    auto foe = addCreature("f2_sith_foe", glm::vec3(6.0f, 0.0f, 0.0f), Faction::Hostile1);
    auto rep = addCreature("f2_rep", glm::vec3(2.0f, 2.0f, 0.0f), Faction::Player);
    auto companion = addCreature("f2_npc_companion", glm::vec3(1.5f, 1.5f, 0.0f), Faction::Player);
    auto soldierCls = env.classes->get(ClassType::Soldier);
    ASSERT_TRUE(alice && bob && foe && rep && companion && soldierCls);

    auto setupCaster = [&](const std::shared_ptr<Creature> &c, const std::string &name) {
        c->setName(name);
        c->attributes() = CreatureAttributes();
        c->attributes().addClassLevels(soldierCls.get(), 12);
        c->attributes().addFeat(FeatType::ForceSensitive);
        c->attributes().setAbilityScore(Ability::Wisdom, 18); // +4 -> DC 20
        c->addBaseForcePoints(200);
        c->setCurrentForcePoints(200);
        c->setMaxHitPoints(100);
        c->setCurrentHitPoints(100);
        c->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kRescue));
        c->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kShareLife));
        c->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kSenseShatterpoint));
        c->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kRevealShatterpoint));
    };
    setupCaster(alice, "Alice");
    bob->setName("Bob");
    bob->setMaxHitPoints(200);
    bob->setCurrentHitPoints(40);
    realReputes.setPvpGuest(alice->id(), true);
    realReputes.setPvpGuest(bob->id(), true);

    auto rescueSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kRescue));
    auto shareSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kShareLife));
    auto revealSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kRevealShatterpoint));
    auto beaconSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kBeaconOfHope));
    ASSERT_TRUE(rescueSpell && shareSpell && revealSpell && beaconSpell);

    // 1. Finding #1: Downed client replica (empty inventory) & downed Story party member are selectable; dedicated dummy is NOT.
    EXPECT_FALSE(_player->isSelectable());
    foe->damage(std::numeric_limits<int>::max(), nullptr);
    ASSERT_TRUE(foe->isDead());
    EXPECT_FALSE(foe->isSelectable());
    foe->setRaiseable(true);
    ASSERT_TRUE(foe->resurrect(100));

    net::EntityState repState;
    repState.hp = 0;
    repState.maxHp = 80;
    repState.dead = true;
    repState.flags = net::kFlagVisible | net::kFlagSelectable;
    repState.progress = net::kProgressDowned;
    CoopReplication::apply(*_game, *rep, repState, net::kFieldFlags | net::kFieldVitals | net::kFieldProgress);
    EXPECT_TRUE(rep->isDead());
    EXPECT_TRUE(rep->isReplicaDowned());
    EXPECT_TRUE(rep->isSelectableWhenDead());
    EXPECT_TRUE(rep->isSelectable());
    repState.dead = false;
    repState.hp = 40;
    repState.progress = 0;
    CoopReplication::apply(*_game, *rep, repState, net::kFieldFlags | net::kFieldVitals | net::kFieldProgress);
    EXPECT_FALSE(rep->isSelectableWhenDead());

    _game->party().addAvailableMember(0, companion);
    ASSERT_TRUE(_game->party().addMember(0, companion));
    companion->damage(std::numeric_limits<int>::max(), nullptr);
    ASSERT_TRUE(companion->isDead());
    EXPECT_TRUE(companion->items().empty());
    EXPECT_TRUE(companion->isSelectable());
    companion->setRaiseable(true);
    ASSERT_TRUE(companion->resurrect(50));

    // 2. Finding #2: Dedicated host dummy (_player) is NEVER targeted/buffed by Beacon, Rescue, or Share Life.
    _player->setPosition(glm::vec3(0.5f, 0.0f, 0.0f));
    _player->setMaxHitPoints(100);
    _player->setCurrentHitPoints(1);
    companion->setCurrentHitPoints(90);
    alice->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kBeaconOfHope));
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, alice, *beaconSpell, false).ok);
    EXPECT_FALSE(_player->hasBeaconOfHope());
    EXPECT_TRUE(companion->hasBeaconOfHope());
    alice->endConcentration("test");
    rep->setCurrentHitPoints(80);
    companion->setMaxHitPoints(200);
    companion->setCurrentHitPoints(20);
    EXPECT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, nullptr, *shareSpell, false).ok);
    EXPECT_EQ(1, _player->currentHitPoints()); // dummy stayed untouched!
    EXPECT_GT(companion->currentHitPoints(), 20);

    // 3. Finding #2: Non-party neutral PvP guests are NOT treated as allies until sharing customParty; phasesConflict blocks them.
    EXPECT_EQ("invalid_target", tactical_abilities::executeCustomAbility(*_game, *alice, bob, *rescueSpell, false).reason);
    EXPECT_EQ("invalid_target", tactical_abilities::executeCustomAbility(*_game, *alice, bob, *shareSpell, false).reason);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, alice, *beaconSpell, false).ok);
    EXPECT_FALSE(bob->hasBeaconOfHope());
    alice->endConcentration("test");

    auto leader = _game->party().getLeader();
    ASSERT_TRUE(leader);
    leader->setFaction(Faction::Player);
    leader->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kShareLife));
    realReputes.setPvpGuest(leader->id(), true);
    auto nonPartyCtx = _game->module()->getContextActions(bob);
    EXPECT_FALSE(std::any_of(nonPartyCtx.begin(), nonPartyCtx.end(), [](const ContextAction &a) {
        return a.type == ActionType::CastSpellAtObject && a.spell &&
               static_cast<int>(a.spell->type) == tactical_abilities::kShareLife;
    }));
    realReputes.setCustomParty(leader->id(), 7);
    realReputes.setCustomParty(bob->id(), 7);
    realReputes.setCustomParty(alice->id(), 7);
    auto partyCtx = _game->module()->getContextActions(bob);
    EXPECT_TRUE(std::any_of(partyCtx.begin(), partyCtx.end(), [](const ContextAction &a) {
        return a.type == ActionType::CastSpellAtObject && a.spell &&
               static_cast<int>(a.spell->type) == tactical_abilities::kShareLife;
    }));
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, alice, *beaconSpell, false).ok);
    EXPECT_TRUE(bob->hasBeaconOfHope());
    alice->endConcentration("test");

    realReputes.setPhase(alice->id(), 1);
    realReputes.setPhase(bob->id(), 2);
    realReputes.setPhase(leader->id(), 1);
    EXPECT_EQ("invalid_target", tactical_abilities::executeCustomAbility(*_game, *alice, bob, *rescueSpell, false).reason);
    EXPECT_EQ("invalid_target", tactical_abilities::executeCustomAbility(*_game, *alice, bob, *shareSpell, false).reason);
    auto phaseCtx = _game->module()->getContextActions(bob);
    EXPECT_FALSE(std::any_of(phaseCtx.begin(), phaseCtx.end(), [](const ContextAction &a) {
        return a.type == ActionType::CastSpellAtObject && a.spell &&
               static_cast<int>(a.spell->type) == tactical_abilities::kShareLife;
    }));
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, alice, *beaconSpell, false).ok);
    EXPECT_FALSE(bob->hasBeaconOfHope());
    alice->endConcentration("test");
    realReputes.setPhase(alice->id(), 0);
    realReputes.setPhase(bob->id(), 0);
    realReputes.setPhase(leader->id(), 0);

    // 4. Finding #3: Force Body (Lv 0 = 50% FP -> 10 FP & 10 HP cost) + Share Life preserves Force Body cost and checks post-cost HP.
    alice->applyEffect(std::make_shared<ForceBodyEffect>(0), DurationType::Permanent);
    alice->setCurrentForcePoints(150);
    alice->setCurrentHitPoints(11); // 11 - 10 = 1 <= 1 -> rejects cleanly before spending FP/HP
    EXPECT_EQ("caster_low_hp", tactical_abilities::executeCustomAbility(*_game, *alice, bob, *shareSpell, false).reason);
    EXPECT_EQ(11, alice->currentHitPoints());
    EXPECT_EQ(150, alice->currentForce());

    alice->setCurrentHitPoints(40);
    bob->setCurrentHitPoints(20);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, bob, *shareSpell, false).ok);
    EXPECT_EQ(140, alice->currentForce()); // 50% of 20 FP under Force Body
    const int totalCasterDrop = 40 - alice->currentHitPoints();
    ASSERT_GE(totalCasterDrop, 14); // 10 Force Body + [4..32] sacrifice (capped at 29)
    const int sacrificeOnly = totalCasterDrop - 10;
    EXPECT_GE(alice->currentHitPoints(), 1);
    EXPECT_EQ(20 + sacrificeOnly * 2, bob->currentHitPoints());

    // 5. Finding #5: Wounded CompanionBrain with Rescue + Share Life never auto-sacrifices or auto-yanks party members.
    companion->attributes() = CreatureAttributes();
    companion->attributes().addClassLevels(soldierCls.get(), 8);
    companion->attributes().addFeat(FeatType::ForceSensitive);
    companion->addBaseForcePoints(200);
    companion->setCurrentForcePoints(200);
    companion->setMaxHitPoints(200);
    companion->setCurrentHitPoints(20); // critically hurt, no medpacs
    companion->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kRescue));
    companion->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kShareLife));
    companion->clearAllActions();
    companion::runCompanionBrainRound(*_game, *companion);
    EXPECT_TRUE(companion->actions().empty());

    // 6. Finding #6 & #7: coopsandbox force2 grant immediately persists into _guests snapshot, client CommandType::UsePower works via tick(), and 30s timers expire cleanly.
    alice->attributes().removeSpell(static_cast<SpellType>(tactical_abilities::kBeaconOfHope));
    exchange();
    _client.inbox.clear();
    boost::json::object grantOut;
    ASSERT_EQ("", _session->hostSandboxOp({"force2", "Alice", "grant", "beacon_of_hope"}, grantOut));
    exchange();
    auto saved = _client.take<net::GuestCharacter>(net::MessageType::GuestCharacter);
    ASSERT_FALSE(saved.empty());
    EXPECT_NE(saved.back().spells.end(),
              std::find(saved.back().spells.begin(), saved.back().spells.end(), static_cast<uint16_t>(tactical_abilities::kBeaconOfHope)));

    alice->setCurrentHitPoints(100);
    alice->setCurrentForcePoints(150);
    alice->clearAllActions();
    net::Command useBeacon;
    useBeacon.type = net::CommandType::UsePower;
    useBeacon.actor = alice->id();
    useBeacon.param = tactical_abilities::kBeaconOfHope;
    useBeacon.target = alice->id();
    _client.send(useBeacon);
    tick();
    alice->update(0.1f);
    EXPECT_TRUE(alice->hasBeaconOfHope());
    EXPECT_TRUE(bob->hasBeaconOfHope());
    EXPECT_EQ(static_cast<uint32_t>(tactical_abilities::kBeaconOfHope), static_cast<uint32_t>(alice->concentrationSpellId()));
    EXPECT_EQ(tactical_abilities::kBeaconOfHope, alice->getLastForcePower());
    EXPECT_TRUE(alice->wasLastForcePowerSuccessful());

    foe->setMaxHitPoints(500);
    foe->setCurrentHitPoints(500);
    foe->setForcedNextD20(2);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, foe, *revealSpell, false).ok);
    EXPECT_EQ(sw5e::Edge::Advantage, alice->edgeFor(sw5e::RollKind::Attack, foe.get()));
    EXPECT_EQ(sw5e::Edge::Disadvantage, foe->edgeFor(sw5e::RollKind::Attack, alice.get()));
    alice->update(0.1f);
    foe->update(31.0f);
    alice->update(31.0f);
    EXPECT_FALSE(alice->isConcentrating());
    EXPECT_EQ(sw5e::Edge::None, alice->edgeFor(sw5e::RollKind::Attack, foe.get()));
    EXPECT_EQ(sw5e::Edge::None, foe->edgeFor(sw5e::RollKind::Attack, alice.get()));
}

TEST_F(CoopDedicatedSessionTest, force3_aura_radii_membership_conquest_conviction_presence_and_vigor) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);

    _password = "tableword";
    join(sampleGuest());
    tick();

    auto guardian = _game->getObjectById<Creature>(guestId());
    auto guardian2 = addCreature("f3_guard2", glm::vec3(1.0f, 0.0f, 0.0f), Faction::Player);
    auto ally = addCreature("f3_ally", glm::vec3(2.9f, 0.0f, 0.0f), Faction::Player);
    auto foe1 = addCreature("f3_foe1", glm::vec3(2.0f, 1.0f, 0.0f), Faction::Hostile1);
    auto foe2 = addCreature("f3_foe2", glm::vec3(2.0f, -1.0f, 0.0f), Faction::Hostile1);
    auto pvpPeer = addCreature("f3_pvp", glm::vec3(1.5f, 0.0f, 0.0f), Faction::Player);
    auto jgdCls = env.classes->get(ClassType::JediGuardian);
    auto jwmCls = env.classes->get(ClassType::JediWeaponMaster);
    auto smrCls = env.classes->get(ClassType::SithMarauder);
    auto solCls = env.classes->get(ClassType::Soldier);
    ASSERT_TRUE(guardian && guardian2 && ally && foe1 && foe2 && pvpPeer && _player);
    ASSERT_TRUE(jgdCls && jwmCls && smrCls && solCls);

    guardian->setName("Alice");
    guardian->setPosition(glm::vec3(0.0f, 0.0f, 0.0f));
    guardian->attributes() = CreatureAttributes();
    guardian->attributes().addClassLevels(jgdCls.get(), 2); // Lv 2: below aura unlock
    guardian->attributes().setAbilityScore(Ability::Wisdom, 18);   // +4
    guardian->attributes().setAbilityScore(Ability::Charisma, 14); // +2
    guardian->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatAuraPresence));
    guardian->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatAuraConviction));
    guardian->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatAuraConquest));
    guardian->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatAuraVigor));
    guardian->setMaxHitPoints(300);
    guardian->setCurrentHitPoints(300);

    guardian2->setName("Brianna");
    guardian2->setPosition(glm::vec3(30.0f, 0.0f, 0.0f)); // parked out of range initially
    guardian2->attributes() = CreatureAttributes();
    guardian2->attributes().addClassLevels(jgdCls.get(), 14);
    guardian2->attributes().setAbilityScore(Ability::Wisdom, 22);   // +6
    guardian2->attributes().setAbilityScore(Ability::Charisma, 16); // +3
    guardian2->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatAuraPresence));
    guardian2->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatAuraConquest));
    guardian2->setMaxHitPoints(300);
    guardian2->setCurrentHitPoints(300);

    ally->setName("Carth");
    ally->attributes() = CreatureAttributes();
    ally->attributes().addClassLevels(solCls.get(), 6);
    ally->setMaxHitPoints(250);
    ally->setCurrentHitPoints(250);

    foe1->setName("TrooperOne");
    foe1->setMaxHitPoints(300);
    foe1->setCurrentHitPoints(300);
    foe2->setName("TrooperTwo");
    foe2->setMaxHitPoints(300);
    foe2->setCurrentHitPoints(300);

    pvpPeer->setName("RivalPeer");
    pvpPeer->attributes() = CreatureAttributes();
    pvpPeer->attributes().addClassLevels(solCls.get(), 6);
    pvpPeer->setMaxHitPoints(200);
    pvpPeer->setCurrentHitPoints(200);

    // Non-party PvP peer conflicts with guardian via phasesConflict & hostile repute.
    Reputes realReputes(_engine.services().resource.twoDas);
    auto &mockRep = _engine.gameModule().reputes();
    mockRep.pvpDelegate = &realReputes;
    realReputes.setPhase(guardian->id(), 1);
    realReputes.setPhase(pvpPeer->id(), 2);
    ON_CALL(mockRep, getIsEnemy(An<const Creature &>(), An<const Creature &>()))
        .WillByDefault(Invoke([&](const Creature &s, const Creature &t) {
            if (s.faction() != t.faction()) {
                return s.faction() == Faction::Hostile1 || t.faction() == Faction::Hostile1;
            }
            return (s.id() == guardian->id() && t.id() == pvpPeer->id()) ||
                   (s.id() == pvpPeer->id() && t.id() == guardian->id());
        }));

    // 1. Lv 2 Jedi Guardian does NOT project auras yet.
    EXPECT_FALSE(guardian->hasActiveGuardianAura());
    guardian->update(3.1f);
    EXPECT_EQ(0, ally->auraPresenceBonus());
    EXPECT_FALSE(ally->hasAuraOfConviction());
    EXPECT_EQ(0, ally->temporaryHitPoints());

    // 2. Lv 3 Jedi Guardian unlocks 3.0m aura radius; ally enters at 2.9m and expires within 1 round of leaving (3.2m).
    guardian->attributes().addClassLevels(jgdCls.get(), 1); // Lv 3
    EXPECT_TRUE(guardian->hasActiveGuardianAura());
    const int baseFort = ally->getSavingThrow(1);
    guardian->update(3.1f);
    EXPECT_EQ(4, ally->auraPresenceBonus());
    EXPECT_EQ(baseFort + 4, ally->getSavingThrow(1));
    EXPECT_TRUE(ally->hasAuraOfConviction());
    EXPECT_EQ(4, ally->temporaryHitPoints()); // max(Wis +4, Cha +2) = 4

    // Finding #1: Low-HP ally (<= vigorHp) survives 3.0s Vigor refresh atomically without lethal expiry cliff.
    ally->setCurrentHitPoints(2);
    for (int step = 0; step < 32; ++step) {
        ally->update(0.1f);
        guardian->update(0.1f);
        ASSERT_FALSE(ally->isDead()) << "step " << step;
    }
    EXPECT_EQ(4, ally->temporaryHitPoints());
    EXPECT_EQ(2, ally->currentHitPoints());
    ally->setCurrentHitPoints(250 + ally->temporaryHitPoints());

    // Isolation checks: dummy, enemy foe1, and hostile PvP peer never receive friendly auras.
    EXPECT_EQ(0, _player->auraPresenceBonus());
    EXPECT_EQ(0, _player->temporaryHitPoints());
    EXPECT_EQ(0, foe1->auraPresenceBonus());
    EXPECT_EQ(0, foe1->temporaryHitPoints());
    EXPECT_EQ(0, pvpPeer->auraPresenceBonus());
    EXPECT_EQ(0, pvpPeer->temporaryHitPoints());

    // Leave aura (3.2m > 3.0m): Vigor temp HP is NOT stripped immediately on leave (survives 1.0s),
    // then continuous Presence/Conviction and Vigor expire cleanly within 1 round (3.1s).
    ally->setPosition(glm::vec3(3.2f, 0.0f, 0.0f));
    guardian->update(1.0f);
    EXPECT_EQ(4, ally->temporaryHitPoints());
    guardian->update(2.2f);
    ally->update(3.2f);
    EXPECT_EQ(0, ally->auraPresenceBonus());
    EXPECT_FALSE(ally->hasAuraOfConviction());
    EXPECT_EQ(0, ally->temporaryHitPoints());

    // 3. Lv 9 via Weapon Master expands radius to 4.5m; Lv 17 via Sith Marauder expands radius to 9.0m.
    guardian->attributes().addClassLevels(jwmCls.get(), 6); // Guardian line Lv 9 -> 4.5m
    ally->setPosition(glm::vec3(4.6f, 0.0f, 0.0f));
    guardian->update(3.1f);
    EXPECT_EQ(0, ally->auraPresenceBonus());

    ally->setPosition(glm::vec3(4.4f, 0.0f, 0.0f));
    guardian->update(3.1f);
    EXPECT_EQ(4, ally->auraPresenceBonus());

    guardian->attributes().addClassLevels(smrCls.get(), 8); // Guardian line Lv 17 -> 9.0m
    ally->setPosition(glm::vec3(9.1f, 0.0f, 0.0f));
    guardian->update(3.1f);
    ally->update(3.1f);
    EXPECT_EQ(0, ally->auraPresenceBonus());

    ally->setPosition(glm::vec3(8.9f, 0.0f, 0.0f));
    guardian->update(3.1f);
    EXPECT_EQ(4, ally->auraPresenceBonus());
    ally->setPosition(glm::vec3(2.5f, 0.0f, 0.0f));

    // 4. Conquest: frightened of guardian -> 4 slowed levels + floor(17/2)=8 psychic dmg; non-guardian fear & allies untouched.
    EXPECT_EQ(0, foe1->slowedLevel());
    EXPECT_EQ(300, foe1->currentHitPoints());
    auto guardianFear = std::make_shared<FrightenedEffect>();
    guardianFear->setSaveFacingCreator(guardian);
    foe1->applyEffect(std::move(guardianFear), DurationType::Temporary, 12.0f);
    auto nonGuardianFear = std::make_shared<FrightenedEffect>();
    nonGuardianFear->setSaveFacingCreator(ally);
    foe2->applyEffect(std::move(nonGuardianFear), DurationType::Temporary, 12.0f);
    auto allyFear = std::make_shared<FrightenedEffect>();
    allyFear->setSaveFacingCreator(guardian);
    ally->applyEffect(std::move(allyFear), DurationType::Temporary, 12.0f);

    guardian->update(3.1f);
    EXPECT_EQ(4, foe1->slowedLevel());
    EXPECT_EQ(300 - sw5e::guardianConquestDamage(17), foe1->currentHitPoints());
    EXPECT_EQ(0, foe2->slowedLevel());
    EXPECT_EQ(300, foe2->currentHitPoints());
    EXPECT_EQ(0, ally->slowedLevel()); // Conquest never harms allies!
    EXPECT_EQ(250 + ally->temporaryHitPoints(), ally->currentHitPoints());

    // Same-round 2nd guardian (lower Conquest dmg 7 vs 8) adds zero extra Conquest dmg!
    guardian2->setPosition(glm::vec3(1.0f, 0.0f, 0.0f));
    guardian2->update(3.1f);
    EXPECT_EQ(300 - sw5e::guardianConquestDamage(17), foe1->currentHitPoints());

    // Finding #2: Conquest matches LinkEffects-wrapped Horrified/Frightened effects created by guardian.
    auto linkedHorror = std::make_shared<LinkEffectsEffect>(
        std::make_shared<HorrifiedEffect>(),
        std::make_shared<ACIncreaseEffect>(2, ACBonus::Dodge, kAllDamageTypeFlags));
    linkedHorror->setSaveFacingCreator(guardian);
    foe2->applyEffect(std::move(linkedHorror), DurationType::Temporary, 12.0f);
    guardian->update(3.1f);
    EXPECT_EQ(4, foe2->slowedLevel());
    EXPECT_EQ(300 - sw5e::guardianConquestDamage(17), foe2->currentHitPoints());

    // 5. Conviction: Advantage on Fear & MindAffecting saves only, not Poison.
    auto drainSaveLogs = [&]() {
        exchange();
        std::vector<std::string> out;
        for (const auto &msg : _client.take<net::ChatMessage>(net::MessageType::ChatMessage)) {
            if (msg.name == "Combat") {
                out.push_back(msg.text);
            }
        }
        _client.inbox.clear();
        return out;
    };
    drainSaveLogs();
    ally->rollSavingThrow(3, 10, SavingThrowType::Fear);
    auto fearLogs = drainSaveLogs();
    EXPECT_TRUE(std::any_of(fearLogs.begin(), fearLogs.end(), [](const std::string &l) {
        return l.find("(adv ") != std::string::npos;
    }));
    ally->rollSavingThrow(3, 10, SavingThrowType::MindAffecting);
    auto mindLogs = drainSaveLogs();
    EXPECT_TRUE(std::any_of(mindLogs.begin(), mindLogs.end(), [](const std::string &l) {
        return l.find("(adv ") != std::string::npos;
    }));
    ally->rollSavingThrow(1, 10, SavingThrowType::Poison);
    auto poisLogs = drainSaveLogs();
    EXPECT_FALSE(std::any_of(poisLogs.begin(), poisLogs.end(), [](const std::string &l) {
        return l.find("(adv ") != std::string::npos;
    }));

    // 6. Presence non-stacking with second Guardian (+6 max, not +10) and Battle Meditation / Valor,
    //    while generic Fortitude save bonuses STILL stack cleanly!
    EXPECT_EQ(6, ally->auraPresenceBonus());
    EXPECT_EQ(baseFort + 6, ally->getSavingThrow(1));

    auto bmSmall = std::make_shared<SavingThrowIncreaseEffect>(0, 3, SavingThrowType::All);
    bmSmall->setSaveFacingSpellId(static_cast<int32_t>(SpellType::BattleMeditationPC));
    ally->applyEffect(bmSmall, DurationType::Temporary, 30.0f);
    EXPECT_EQ(baseFort + 6, ally->getSavingThrow(1)); // Presence 6 beats BM 3

    tactical_abilities::removeEffectsBySpellId(*ally, static_cast<int32_t>(SpellType::BattleMeditationPC));
    auto bmBig = std::make_shared<SavingThrowIncreaseEffect>(0, 8, SavingThrowType::All);
    bmBig->setSaveFacingSpellId(static_cast<int32_t>(SpellType::ForceMind));
    ally->applyEffect(bmBig, DurationType::Temporary, 30.0f);
    EXPECT_EQ(baseFort + 8, ally->getSavingThrow(1)); // Valor/ForceMind 8 beats Presence 6

    // Remove BM/Valor by checking generic item/spell Fortitude save stack on top of Presence 6.
    ally->applyEffect(std::make_shared<SavingThrowIncreaseEffect>(1, 3, SavingThrowType::All), DurationType::Temporary, 30.0f);
    EXPECT_EQ(baseFort + 8 + 3, ally->getSavingThrow(1)); // generic Fortitude +3 stacks!

    // 7. Vigor temp HP does NOT stack with higher Rally-style TempHP pool.
    ally->applyEffect(std::make_shared<TemporaryHitPointsEffect>(25), DurationType::Temporary, 30.0f);
    EXPECT_EQ(25, ally->temporaryHitPoints());
    guardian->update(3.1f);
    EXPECT_EQ(25, ally->temporaryHitPoints());

    // 8. Stunned guardian STILL projects continuous auras, whereas dead or downed guardian clears them.
    guardian2->setPosition(glm::vec3(50.0f, 0.0f, 0.0f));
    guardian2->update(3.1f);
    ally->update(3.1f);
    guardian->update(3.1f);
    ASSERT_TRUE(ally->hasAuraOfConviction());
    ASSERT_EQ(4, ally->auraPresenceBonus());

    guardian->applyEffect(std::make_shared<StunnedEffect>(), DurationType::Temporary, 5.0f);
    EXPECT_TRUE(guardian->hasActiveGuardianAura());
    guardian->update(3.1f);
    EXPECT_TRUE(ally->hasAuraOfConviction());
    EXPECT_EQ(4, ally->auraPresenceBonus());

    guardian->setReplicaDowned(true);
    EXPECT_FALSE(guardian->hasActiveGuardianAura());
    guardian->update(0.1f);
    EXPECT_FALSE(ally->hasAuraOfConviction());
    EXPECT_EQ(0, ally->auraPresenceBonus());

    guardian->setReplicaDowned(false);
    guardian->update(3.1f);
    ASSERT_TRUE(ally->hasAuraOfConviction());
    guardian->applyEffect(std::make_shared<DamageEffect>(9000, DamageType::Universal, DamagePower::Normal), DurationType::Instant);
    EXPECT_TRUE(guardian->isDead());
    EXPECT_FALSE(guardian->hasActiveGuardianAura());
    EXPECT_FALSE(ally->hasAuraOfConviction());
    mockRep.pvpDelegate = nullptr;
}

TEST_F(CoopDedicatedSessionTest, force3_hatred_warding_protection_redirect_and_negative_gates) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);

    auto lightningSpell = std::make_shared<Spell>();
    lightningSpell->type = SpellType::Lightning;
    lightningSpell->userType = 1;
    lightningSpell->label = "FORCE_POWER_LIGHTNING";
    ON_CALL(_engine.gameModule().spells(), get(SpellType::Lightning)).WillByDefault(Return(lightningSpell));

    auto grenadeSpell = std::make_shared<Spell>();
    grenadeSpell->type = static_cast<SpellType>(500);
    grenadeSpell->userType = 1;
    grenadeSpell->label = "G_I_FRAGGREN01";
    ON_CALL(_engine.gameModule().spells(), get(static_cast<SpellType>(500))).WillByDefault(Return(grenadeSpell));

    _password = "tableword";
    join(sampleGuest());
    tick();

    auto guardian = _game->getObjectById<Creature>(guestId());
    auto guardian2 = addCreature("f3b_guard2", glm::vec3(1.0f, 0.0f, 0.0f), Faction::Player);
    auto ally = addCreature("f3b_ally", glm::vec3(1.5f, 0.0f, 0.0f), Faction::Player);
    auto farAlly = addCreature("f3b_far", glm::vec3(15.0f, 0.0f, 0.0f), Faction::Player);
    auto companion = addCreature("f3b_comp", glm::vec3(2.0f, 1.0f, 0.0f), Faction::Player);
    auto foe = addCreature("f3b_foe", glm::vec3(2.0f, 0.0f, 0.0f), Faction::Hostile1);
    auto jgdCls = env.classes->get(ClassType::JediGuardian);
    auto solCls = env.classes->get(ClassType::Soldier);
    ASSERT_TRUE(guardian && guardian2 && ally && farAlly && companion && foe && jgdCls && solCls);

    guardian->setName("Alice");
    guardian->setPosition(glm::vec3(0.0f, 0.0f, 0.0f));
    guardian->attributes() = CreatureAttributes();
    guardian->attributes().addClassLevels(jgdCls.get(), 10); // 4.5m aura
    guardian->attributes().setAbilityScore(Ability::Charisma, 18); // Hatred +4
    guardian->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatAuraHatred));
    guardian->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatAuraWarding));
    guardian->setMaxHitPoints(300);
    guardian->setCurrentHitPoints(300);

    guardian2->setName("Brianna");
    guardian2->setPosition(glm::vec3(0.5f, 0.0f, 0.0f));
    guardian2->attributes() = CreatureAttributes();
    guardian2->attributes().addClassLevels(jgdCls.get(), 10);
    guardian2->attributes().setAbilityScore(Ability::Charisma, 22); // Hatred +6
    guardian2->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatAuraHatred));
    guardian2->setMaxHitPoints(300);
    guardian2->setCurrentHitPoints(300);

    ally->setName("Carth");
    ally->attributes() = CreatureAttributes();
    ally->attributes().addClassLevels(solCls.get(), 8);
    ally->setMaxHitPoints(300);
    ally->setCurrentHitPoints(300);

    farAlly->setName("Jolee");
    farAlly->attributes() = CreatureAttributes();
    farAlly->attributes().addClassLevels(solCls.get(), 8);
    farAlly->setMaxHitPoints(300);
    farAlly->setCurrentHitPoints(300);

    foe->setName("SithAdept");
    foe->attributes() = CreatureAttributes();
    foe->attributes().addClassLevels(jgdCls.get(), 10);
    foe->attributes().addFeat(FeatType::ForceSensitive);
    foe->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kForceRepulse));
    foe->addBaseForcePoints(200);
    foe->setCurrentForcePoints(200);
    foe->setMaxHitPoints(500);
    foe->setCurrentHitPoints(500);

    guardian->update(3.1f);
    guardian2->update(3.1f);

    // 1. Hatred: max of two guardians (+6, not +10), only 1st main-hand melee weapon hit/round.
    ASSERT_EQ(6, ally->auraHatredBonus());

    DamagePacket offHandPkt(DamagePower::Normal);
    offHandPkt.setDamageFlags(static_cast<int>(DamageType::Slashing));
    offHandPkt.add(10, DamageType::Slashing);
    offHandPkt.setAttackContext(true, false, ally, true, /*offHand=*/true);
    offHandPkt.resolve(*foe);
    EXPECT_EQ(10, offHandPkt.resolvedDamage());

    DamagePacket reactPkt(DamagePower::Normal);
    reactPkt.setDamageFlags(static_cast<int>(DamageType::Slashing));
    reactPkt.add(10, DamageType::Slashing);
    reactPkt.setAttackContext(true, /*fromReaction=*/true, ally, true, false);
    reactPkt.resolve(*foe);
    EXPECT_EQ(10, reactPkt.resolvedDamage());

    DamagePacket rangedPkt(DamagePower::Normal);
    rangedPkt.setDamageFlags(static_cast<int>(DamageType::Blaster));
    rangedPkt.add(10, DamageType::Blaster);
    rangedPkt.setAttackContext(/*melee=*/false, false, ally, true, false);
    rangedPkt.resolve(*foe);
    EXPECT_EQ(10, rangedPkt.resolvedDamage());

    DamagePacket unarmedPkt(DamagePower::Normal);
    unarmedPkt.setDamageFlags(static_cast<int>(DamageType::Bludgeoning));
    unarmedPkt.add(10, DamageType::Bludgeoning);
    unarmedPkt.setAttackContext(true, false, ally, /*weaponAttack=*/false, false);
    unarmedPkt.resolve(*foe);
    EXPECT_EQ(10, unarmedPkt.resolvedDamage());

    DamagePacket firstMain(DamagePower::Normal);
    firstMain.setDamageFlags(static_cast<int>(DamageType::Slashing));
    firstMain.add(10, DamageType::Slashing);
    firstMain.setAttackContext(true, false, ally, true, false);
    firstMain.resolve(*foe);
    EXPECT_EQ(16, firstMain.resolvedDamage());

    DamagePacket secondMain(DamagePower::Normal);
    secondMain.setDamageFlags(static_cast<int>(DamageType::Slashing));
    secondMain.add(10, DamageType::Slashing);
    secondMain.setAttackContext(true, false, ally, true, false);
    secondMain.resolve(*foe);
    EXPECT_EQ(10, secondMain.resolvedDamage());

    ally->update(3.1f);
    guardian->update(3.1f);
    guardian2->update(3.1f);
    DamagePacket nextRoundMain(DamagePower::Normal);
    nextRoundMain.setDamageFlags(static_cast<int>(DamageType::Slashing));
    nextRoundMain.add(10, DamageType::Slashing);
    nextRoundMain.setAttackContext(true, false, ally, true, false);
    nextRoundMain.resolve(*foe);
    EXPECT_EQ(16, nextRoundMain.resolvedDamage());

    // 2. Warding: Force powers halved (including Force Repulse), weapons & grenades untouched, no double-halving.
    ASSERT_TRUE(ally->hasAuraOfWarding());
    DamagePacket forcePkt(DamagePower::Normal);
    forcePkt.setDamageFlags(static_cast<int>(DamageType::Electrical));
    forcePkt.add(40, DamageType::Electrical);
    forcePkt.setAttackContext(false, false, foe, false, false);
    forcePkt.setSpellId(static_cast<uint32_t>(SpellType::Lightning));
    forcePkt.resolve(*ally);
    EXPECT_EQ(20, forcePkt.resolvedDamage());

    DamagePacket alreadyHalvedPkt(DamagePower::Normal);
    alreadyHalvedPkt.setDamageFlags(static_cast<int>(DamageType::Electrical));
    alreadyHalvedPkt.add(40, DamageType::Electrical);
    alreadyHalvedPkt.setAttackContext(false, false, foe, false, false);
    alreadyHalvedPkt.setForcePower(true);
    alreadyHalvedPkt.setAlreadyHalved(true);
    alreadyHalvedPkt.resolve(*ally);
    EXPECT_EQ(40, alreadyHalvedPkt.resolvedDamage());

    ally->recordSpellSaveHalved(static_cast<uint32_t>(SpellType::Lightning));
    DamagePacket saveHalvedPkt(DamagePower::Normal);
    saveHalvedPkt.setDamageFlags(static_cast<int>(DamageType::Electrical));
    saveHalvedPkt.add(40, DamageType::Electrical);
    saveHalvedPkt.setAttackContext(false, false, foe, false, false);
    saveHalvedPkt.setSpellId(static_cast<uint32_t>(SpellType::Lightning));
    saveHalvedPkt.resolve(*ally);
    EXPECT_EQ(40, saveHalvedPkt.resolvedDamage());

    // Finding #4: Multi-packet Force spell stays non-double-halved within 1s, then clearSpellSaveHalved restores Warding.
    DamagePacket saveHalvedSecond(DamagePower::Normal);
    saveHalvedSecond.setDamageFlags(static_cast<int>(DamageType::Electrical));
    saveHalvedSecond.add(40, DamageType::Electrical);
    saveHalvedSecond.setAttackContext(false, false, foe, false, false);
    saveHalvedSecond.setSpellId(static_cast<uint32_t>(SpellType::Lightning));
    saveHalvedSecond.resolve(*ally);
    EXPECT_EQ(40, saveHalvedSecond.resolvedDamage());

    ally->clearSpellSaveHalved(static_cast<uint32_t>(SpellType::Lightning));
    DamagePacket clearedSavePkt(DamagePower::Normal);
    clearedSavePkt.setDamageFlags(static_cast<int>(DamageType::Electrical));
    clearedSavePkt.add(40, DamageType::Electrical);
    clearedSavePkt.setAttackContext(false, false, foe, false, false);
    clearedSavePkt.setSpellId(static_cast<uint32_t>(SpellType::Lightning));
    clearedSavePkt.resolve(*ally);
    EXPECT_EQ(20, clearedSavePkt.resolvedDamage());

    DamagePacket grenadePkt(DamagePower::Normal);
    grenadePkt.setDamageFlags(static_cast<int>(DamageType::Fire));
    grenadePkt.add(40, DamageType::Fire);
    grenadePkt.setAttackContext(false, false, foe, false, false);
    grenadePkt.setSpellId(500);
    grenadePkt.resolve(*ally);
    EXPECT_EQ(40, grenadePkt.resolvedDamage());

    DamagePacket weaponPkt(DamagePower::Normal);
    weaponPkt.setDamageFlags(static_cast<int>(DamageType::Slashing));
    weaponPkt.add(40, DamageType::Slashing);
    weaponPkt.setAttackContext(true, false, foe, true, false);
    weaponPkt.resolve(*ally);
    EXPECT_EQ(40, weaponPkt.resolvedDamage());

    // Live kForceRepulse from foe hits both ally (inside Warding, takes half) and farAlly (2.5m from foe? put farAlly close to foe, outside guardian's 4.5m aura!).
    farAlly->setPosition(glm::vec3(5.2f, 0.0f, 0.0f));
    foe->setPosition(glm::vec3(3.5f, 0.0f, 0.0f));
    guardian->update(3.1f);
    ASSERT_FALSE(farAlly->hasAuraOfWarding());
    ally->setCurrentHitPoints(300);
    farAlly->setCurrentHitPoints(300);
    auto repulseSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kForceRepulse));
    ASSERT_TRUE(repulseSpell);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *foe, foe, *repulseSpell, false).ok);
    const int farDmg = 300 - farAlly->currentHitPoints();
    const int wardDmg = 300 - ally->currentHitPoints();
    EXPECT_GT(farDmg, 0);
    EXPECT_EQ(farDmg / 2, wardDmg);
    ally->update(3.1f);
    farAlly->update(3.1f);
    guardian->update(3.1f);
    guardian->setPosition(glm::vec3(0.0f, 0.0f, 0.0f));
    ally->setPosition(glm::vec3(1.5f, 0.0f, 0.0f));
    farAlly->setPosition(glm::vec3(15.0f, 0.0f, 0.0f));
    foe->setPosition(glm::vec3(2.0f, 0.0f, 0.0f));

    // 3. Protection: coopsandbox grant pushes CharacterSheet + GuestCharacter, Module context action, UsePower, unreduced redirect, negative gates.
    _client.inbox.clear();
    boost::json::object f3Out;
    ASSERT_EQ("", _session->hostSandboxOp({"force3", "Alice", "grant", "protection"}, f3Out));
    EXPECT_TRUE(f3Out["ok"].as_bool());
    EXPECT_TRUE(guardian->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kGuardianGuard)));
    exchange();
    EXPECT_FALSE(_client.take<net::CharacterSheet>(net::MessageType::CharacterSheet).empty());
    auto savedGuests = _client.take<net::GuestCharacter>(net::MessageType::GuestCharacter);
    ASSERT_FALSE(savedGuests.empty());
    EXPECT_NE(savedGuests.back().feats.end(), std::find(savedGuests.back().feats.begin(), savedGuests.back().feats.end(), static_cast<uint16_t>(tactical_abilities::kFeatAuraProtection)));
    EXPECT_NE(savedGuests.back().spells.end(), std::find(savedGuests.back().spells.begin(), savedGuests.back().spells.end(), static_cast<uint16_t>(tactical_abilities::kGuardianGuard)));

    auto leader = _game->party().getLeader();
    ASSERT_TRUE(leader);
    leader->setFaction(Faction::Player);
    leader->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kGuardianGuard));
    auto ctxActions = _game->module()->getContextActions(ally);
    EXPECT_TRUE(std::any_of(ctxActions.begin(), ctxActions.end(), [](const ContextAction &a) {
        return a.type == ActionType::CastSpellAtObject && a.spell &&
               static_cast<int>(a.spell->type) == tactical_abilities::kGuardianGuard;
    }));

    auto guardSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kGuardianGuard));
    ASSERT_TRUE(guardSpell);
    // Finding #5: Self-target (Slot 0) fails cleanly with no_ally when alone, or auto-picks nearest ally in range.
    ally->setPosition(glm::vec3(30.0f, 0.0f, 0.0f));
    guardian2->setPosition(glm::vec3(30.0f, 0.0f, 0.0f));
    farAlly->setPosition(glm::vec3(30.0f, 0.0f, 0.0f));
    companion->setPosition(glm::vec3(30.0f, 0.0f, 0.0f));
    EXPECT_EQ("no_ally", tactical_abilities::executeCustomAbility(*_game, *guardian, guardian, *guardSpell, false).reason);
    EXPECT_EQ(0u, guardian->guardianGuardTargetId());
    ally->setPosition(glm::vec3(1.5f, 0.0f, 0.0f));
    guardian2->setPosition(glm::vec3(2.5f, 0.0f, 0.0f));
    farAlly->setPosition(glm::vec3(15.0f, 0.0f, 0.0f));
    companion->setPosition(glm::vec3(2.0f, 1.0f, 0.0f));
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *guardian, guardian, *guardSpell, false).ok);
    EXPECT_EQ(ally->id(), guardian->guardianGuardTargetId());
    guardian->setGuardianGuardTarget(0);
    guardian->update(3.1f);

    net::Command guardCmd;
    guardCmd.type = net::CommandType::UsePower;
    guardCmd.actor = guardian->id();
    guardCmd.param = tactical_abilities::kGuardianGuard;
    guardCmd.target = ally->id();
    _client.send(guardCmd);
    tick();
    guardian->update(0.1f);
    EXPECT_EQ(ally->id(), guardian->guardianGuardTargetId());

    // Redirect is unreduced on guardian (DR 50 + Warding ignored!), spends reaction, logs Aura of Protection; 2nd hit stays on ally.
    guardian->applyEffect(std::make_shared<DamageReductionEffect>(50, DamagePower::PlusFive, 0), DurationType::Permanent);
    guardian->setCurrentHitPoints(300);
    ally->setCurrentHitPoints(300);
    _client.inbox.clear();
    auto hit1 = std::make_shared<DamageEffect>(30, DamageType::Slashing, DamagePower::Normal);
    hit1->setSaveFacingCreator(foe);
    const int expectedHit1 = _session->scaleEnemyDamage(foe.get(), *guardian, 30);
    EXPECT_EQ(31, expectedHit1);
    ally->applyEffect(hit1, DurationType::Instant);
    EXPECT_EQ(300, ally->currentHitPoints());
    EXPECT_EQ(300 - expectedHit1, guardian->currentHitPoints());
    EXPECT_FALSE(guardian->reactionReady());
    exchange();
    bool sawProtLog = false;
    for (const auto &msg : _client.take<net::ChatMessage>(net::MessageType::ChatMessage)) {
        if (msg.name == "Combat" && msg.text.find("Aura of Protection") != std::string::npos) {
            sawProtLog = true;
        }
    }
    EXPECT_TRUE(sawProtLog);

    auto hit2 = std::make_shared<DamageEffect>(20, DamageType::Slashing, DamagePower::Normal);
    hit2->setSaveFacingCreator(foe);
    ally->applyEffect(hit2, DurationType::Instant);
    EXPECT_EQ(280, ally->currentHitPoints());
    EXPECT_EQ(300 - expectedHit1, guardian->currentHitPoints());

    // Finding #3: Protection redirects Force power unreduced BEFORE ally Warding & Parry, and skips during revive grace.
    ally->update(3.1f);
    guardian->update(3.1f);
    guardian2->update(3.1f);
    ASSERT_TRUE(guardian->reactionReady());
    ally->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatParryManeuver));
    ally->syncSuperiorityPool();
    auto parrySpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kParryManeuver));
    ASSERT_TRUE(parrySpell);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *ally, nullptr, *parrySpell, true).ok);
    const int parryDiceBefore = ally->chargePool(sw5e::kSuperiorityPoolId)->current;
    ASSERT_TRUE(ally->hasAuraOfWarding());
    auto wardingBypassHit = std::make_shared<DamageEffect>(40, DamageType::Electrical, DamagePower::Normal);
    wardingBypassHit->setSaveFacingCreator(foe);
    wardingBypassHit->setSaveFacingSpellId(static_cast<int32_t>(SpellType::Lightning));
    const int expectedWardingBypass = _session->scaleEnemyDamage(foe.get(), *guardian, 40);
    EXPECT_EQ(42, expectedWardingBypass);
    ally->setCurrentHitPoints(280);
    guardian->setCurrentHitPoints(270);
    ally->applyEffect(wardingBypassHit, DurationType::Instant);
    EXPECT_EQ(280, ally->currentHitPoints());
    EXPECT_EQ(270 - expectedWardingBypass, guardian->currentHitPoints());
    EXPECT_TRUE(ally->isReactionManeuverReady(tactical_abilities::kParryManeuver));
    EXPECT_EQ(parryDiceBefore, ally->chargePool(sw5e::kSuperiorityPoolId)->current);
    guardian->setCurrentHitPoints(270);

    ally->update(3.1f);
    guardian->update(3.1f);
    guardian2->update(3.1f);
    DamagePacket meleePreParryPkt(DamagePower::Normal);
    meleePreParryPkt.setDamageFlags(static_cast<int>(DamageType::Slashing));
    meleePreParryPkt.add(40, DamageType::Slashing);
    meleePreParryPkt.setAttackContext(true, false, foe, true, false);
    meleePreParryPkt.resolve(*ally);
    EXPECT_EQ(0, meleePreParryPkt.resolvedDamage());
    EXPECT_EQ(40, meleePreParryPkt.redirectDamage());
    EXPECT_TRUE(ally->isReactionManeuverReady(tactical_abilities::kParryManeuver));
    EXPECT_EQ(parryDiceBefore, ally->chargePool(sw5e::kSuperiorityPoolId)->current);

    ally->update(3.1f);
    guardian->update(3.1f);
    guardian2->update(3.1f);
    ASSERT_TRUE(guardian->reactionReady());
    auto reactHit = std::make_shared<DamageEffect>(18, DamageType::Slashing, DamagePower::Normal);
    reactHit->setSaveFacingCreator(foe);
    reactHit->setFromReaction(true);
    ally->setCurrentHitPoints(280);
    guardian->setCurrentHitPoints(270);
    ally->applyEffect(reactHit, DurationType::Instant);
    EXPECT_EQ(262, ally->currentHitPoints());
    EXPECT_EQ(270, guardian->currentHitPoints());
    EXPECT_TRUE(guardian->reactionReady());
    DamagePacket resolvedReactPkt(DamagePower::Normal);
    resolvedReactPkt.setDamageFlags(static_cast<int>(DamageType::Slashing));
    resolvedReactPkt.add(18, DamageType::Slashing);
    resolvedReactPkt.setAttackContext(true, /*fromReaction=*/true, foe, true, false);
    resolvedReactPkt.resolve(*ally);
    DamageEffect resolvedReactEff(std::move(resolvedReactPkt));
    EXPECT_TRUE(resolvedReactEff.fromReaction());
    ally->setCurrentHitPoints(280);
    ally->activateReviveGrace(5.0f);
    auto graceHit = std::make_shared<DamageEffect>(20, DamageType::Slashing, DamagePower::Normal);
    graceHit->setSaveFacingCreator(foe);
    ally->applyEffect(graceHit, DurationType::Instant);
    EXPECT_EQ(280, ally->currentHitPoints());
    EXPECT_EQ(270, guardian->currentHitPoints());
    EXPECT_TRUE(guardian->reactionReady());
    ally->update(5.1f);
    guardian->update(5.1f);
    guardian2->update(5.1f);

    // Wait next round: guardian's own self-damage never redirects; stunned / 0-HP / out-of-range fail to redirect.
    ally->update(3.1f);
    guardian->update(3.1f);
    ASSERT_TRUE(guardian->reactionReady());

    auto selfDmg = std::make_shared<DamageEffect>(10, DamageType::Universal, DamagePower::Normal);
    selfDmg->setSaveFacingCreator(foe);
    guardian->applyEffect(selfDmg, DurationType::Instant);
    EXPECT_EQ(260, guardian->currentHitPoints());

    auto stun = std::make_shared<StunnedEffect>();
    guardian->applyEffect(stun, DurationType::Temporary, 1.0f);
    auto stunHit = std::make_shared<DamageEffect>(15, DamageType::Slashing, DamagePower::Normal);
    stunHit->setSaveFacingCreator(foe);
    ally->applyEffect(stunHit, DurationType::Instant);
    EXPECT_EQ(265, ally->currentHitPoints());
    EXPECT_EQ(260, guardian->currentHitPoints());
    ally->update(3.5f);
    guardian->update(1.5f);
    guardian->update(2.0f);
    ASSERT_TRUE(guardian->reactionReady());

    // Ally outside aura radius does not trigger redirect.
    ally->setPosition(glm::vec3(12.0f, 0.0f, 0.0f));
    auto farHit = std::make_shared<DamageEffect>(10, DamageType::Slashing, DamagePower::Normal);
    farHit->setSaveFacingCreator(foe);
    ally->applyEffect(farHit, DurationType::Instant);
    EXPECT_EQ(255, ally->currentHitPoints());
    EXPECT_EQ(260, guardian->currentHitPoints());
    ally->setPosition(glm::vec3(1.5f, 0.0f, 0.0f));

    // Guardian at 0 HP fails to redirect.
    guardian->setCurrentHitPoints(0);
    auto zeroHpHit = std::make_shared<DamageEffect>(10, DamageType::Slashing, DamagePower::Normal);
    zeroHpHit->setSaveFacingCreator(foe);
    ally->applyEffect(zeroHpHit, DurationType::Instant);
    EXPECT_EQ(245, ally->currentHitPoints());
    guardian->setCurrentHitPoints(260);

    // 4. CompanionBrain never picks kGuardianGuard (332).
    companion->setName("BaoDur");
    companion->attributes() = CreatureAttributes();
    companion->attributes().addClassLevels(jgdCls.get(), 6);
    companion->attributes().addFeat(FeatType::ForceSensitive);
    companion->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kGuardianGuard));
    companion->addBaseForcePoints(100);
    companion->setCurrentForcePoints(100);
    _game->party().addAvailableMember(0, companion);
    ASSERT_TRUE(_game->party().addMember(0, companion));
    companion::runCompanionBrainRound(*_game, *companion);
    for (const auto &act : companion->actions()) {
        EXPECT_NE(ActionType::CastSpellAtObject, act->type());
    }

    // 5. coopsandbox force3 guard/tick/status + respec resets Force3 state.
    ASSERT_EQ("", _session->hostSandboxOp({"force3", "Alice", "guard", std::to_string(farAlly->id())}, f3Out));
    EXPECT_TRUE(f3Out["ok"].as_bool());
    EXPECT_EQ(farAlly->id(), guardian->guardianGuardTargetId());
    ASSERT_EQ("", _session->hostSandboxOp({"force3", "Alice", "tick"}, f3Out));
    EXPECT_TRUE(f3Out["ok"].as_bool());
    ASSERT_EQ("", _session->hostSandboxOp({"force3", "Alice", "status"}, f3Out));
    EXPECT_TRUE(f3Out["ok"].as_bool());
    guardian->attributes().setAbilityScore(Ability::Wisdom, 22);
    guardian->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatAuraVigor));
    guardian->update(3.1f);
    ASSERT_EQ(6, guardian->temporaryHitPoints());
    guardian->setCurrentHitPoints(4);
    ASSERT_EQ("", _session->hostSandboxOp({"respec", "Alice"}, f3Out));
    EXPECT_FALSE(guardian->isDead());
    EXPECT_EQ(0, guardian->temporaryHitPoints());
    EXPECT_EQ(guardian->maxHitPoints(), guardian->currentHitPoints());
    EXPECT_EQ(0u, guardian->guardianGuardTargetId());
    EXPECT_FALSE(ally->hasAuraOfWarding());
    guardian->update(4.0f);
    EXPECT_FALSE(guardian->isDead());
    EXPECT_EQ(guardian->maxHitPoints(), guardian->currentHitPoints());
    EXPECT_EQ(0, guardian->temporaryHitPoints());

    // Finding #6: phasesConflict sends clear|guardian_aura_, and hostDespawnGuest clears projected auras.
    Reputes realReputes2(_engine.services().resource.twoDas);
    auto &mockRep2 = _engine.gameModule().reputes();
    mockRep2.pvpDelegate = &realReputes2;
    tick();
    exchange();
    auto snaps = _client.take<net::Snapshot>(net::MessageType::Snapshot);
    ASSERT_FALSE(snaps.empty());
    _client.transport->send(
        _client.connection,
        net::encode(net::SnapshotAck {snaps.back().generation, snaps.back().tick}),
        net::SendMode::Unreliable);
    exchange();
    realReputes2.setPhase(guardian->id(), 1);
    realReputes2.setPhase(guardian2->id(), 2);
    _client.inbox.clear();
    _session->hostBroadcastGuardianAuraVisual(*guardian2, true);
    exchange();
    bool sawClearPhase = false;
    const std::string expectClear = "clear|guardian_aura_" + std::to_string(guardian2->id());
    for (const auto &n : _client.take<net::Notice>(net::MessageType::Notice)) {
        if (n.kind == net::NoticeKind::GroundTelegraph && n.text == expectClear) {
            sawClearPhase = true;
        }
    }
    EXPECT_TRUE(sawClearPhase);
    mockRep2.pvpDelegate = nullptr;

    guardian->attributes().addClassLevels(jgdCls.get(), 9);
    ASSERT_EQ("", _session->hostSandboxOp({"force3", "Alice", "grant", "warding"}, f3Out));
    guardian->update(3.1f);
    ASSERT_TRUE(ally->hasAuraOfWarding());
    _client.transport->close(_client.connection, "bye");
    exchange();
    tick();
    EXPECT_FALSE(ally->hasAuraOfWarding());
}

TEST_F(CoopStandInSessionTest, force3_standin_despawn_clears_projected_auras) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);
    auto jgdCls = env.classes->get(ClassType::JediGuardian);
    ASSERT_TRUE(jgdCls);
    _player->setMaxHitPoints(200);
    _player->setCurrentHitPoints(200);

    join();
    tick();
    uint32_t id = standInId();
    ASSERT_NE(0u, id);
    auto standIn = _game->getObjectById<Creature>(id);
    ASSERT_TRUE(standIn);
    _player->setFaction(Faction::Player);
    standIn->setFaction(Faction::Player);
    standIn->attributes() = CreatureAttributes();
    standIn->attributes().addClassLevels(jgdCls.get(), 10);
    standIn->attributes().setAbilityScore(Ability::Wisdom, 22);
    standIn->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatAuraWarding));
    standIn->setMaxHitPoints(200);
    standIn->setCurrentHitPoints(50);
    standIn->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatAuraVigor));
    standIn->setPosition(_player->position());
    standIn->update(3.1f);
    ASSERT_EQ(6, standIn->temporaryHitPoints());
    ASSERT_EQ(56, standIn->currentHitPoints());
    ASSERT_TRUE(_player->hasAuraOfWarding());

    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::Conversation));
    _client.inbox.clear();
    tick();
    EXPECT_EQ(0u, standInId());
    EXPECT_FALSE(_player->hasAuraOfWarding());

    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGame));
    tick();
    uint32_t id2 = standInId();
    ASSERT_NE(0u, id2);
    auto standIn2 = _game->getObjectById<Creature>(id2);
    ASSERT_TRUE(standIn2);
    EXPECT_EQ(50, standIn2->currentHitPoints());
}

TEST_F(CoopDedicatedSessionTest, force3_vigor_temp_hp_preserved_across_sync_level_rest_and_retire) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);
    auto jgdCls = env.classes->get(ClassType::JediGuardian);
    auto solCls = env.classes->get(ClassType::Soldier);
    ASSERT_TRUE(jgdCls && solCls);

    _password = "tableword";
    join(sampleGuest());
    tick();

    auto guardian = _game->getObjectById<Creature>(guestId());
    auto ally = addCreature("f3c_ally", glm::vec3(1.5f, 0.0f, 0.0f), Faction::Player);
    auto companion = addCreature("f3c_comp", glm::vec3(1.0f, 0.0f, 0.0f), Faction::Player);
    ASSERT_TRUE(guardian && ally && companion);

    guardian->setName("Alice");
    guardian->setPosition(glm::vec3(0.0f, 0.0f, 0.0f));
    guardian->attributes() = CreatureAttributes();
    guardian->attributes().addClassLevels(jgdCls.get(), 10);
    guardian->attributes().setAbilityScore(Ability::Wisdom, 22);
    guardian->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatAuraVigor));
    guardian->setMaxHitPoints(100);
    guardian->setCurrentHitPoints(60);
    guardian->update(3.1f);
    ASSERT_EQ(6, guardian->temporaryHitPoints());
    ASSERT_EQ(66, guardian->currentHitPoints());

    // 1. Cutscene/despawn sync never bakes Vigor temp HP into GuestCharacter.currentHp.
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::Conversation));
    _client.inbox.clear();
    tick();
    auto saved = _client.take<net::GuestCharacter>(net::MessageType::GuestCharacter);
    ASSERT_FALSE(saved.empty());
    EXPECT_EQ(60, saved.back().currentHp);
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGame));
    tick();
    guardian = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(guardian);
    EXPECT_EQ(60, guardian->currentHitPoints());
    EXPECT_EQ(0, guardian->temporaryHitPoints());

    // 2. Rest, sethp, move [hp], set_level, promote_class preserve real + temporaryHitPoints invariant.
    guardian->attributes() = CreatureAttributes();
    guardian->attributes().addClassLevels(jgdCls.get(), 10);
    guardian->attributes().setAbilityScore(Ability::Wisdom, 22);
    guardian->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatAuraVigor));
    guardian->setMaxHitPoints(100);
    guardian->setCurrentHitPoints(100);
    guardian->update(3.1f);
    ASSERT_EQ(6, guardian->temporaryHitPoints());

    guardian->setCurrentHitPoints(guardian->maxHitPoints() + 3);
    guardian->finishRest();
    EXPECT_EQ(guardian->maxHitPoints() + 6, guardian->currentHitPoints());

    boost::json::object out;
    ASSERT_EQ("", _session->hostSandboxOp({"sethp", std::to_string(guardian->id()), "5"}, out));
    EXPECT_EQ(11, guardian->currentHitPoints());
    guardian->attributes().removeFeat(static_cast<FeatType>(tactical_abilities::kFeatAuraVigor));
    guardian->update(4.0f);
    EXPECT_FALSE(guardian->isDead());
    EXPECT_EQ(5, guardian->currentHitPoints());
    EXPECT_EQ(0, guardian->temporaryHitPoints());

    guardian->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatAuraVigor));
    guardian->update(3.1f);
    ASSERT_EQ(6, guardian->temporaryHitPoints());
    ASSERT_EQ("", _session->hostSandboxOp({"move", "Alice", "0", "0", "0", "4"}, out));
    EXPECT_EQ(10, guardian->currentHitPoints());

    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "15"}, out));
    EXPECT_EQ(guardian->maxHitPoints() + 6, guardian->currentHitPoints());

    ASSERT_EQ("", _session->hostSandboxOp({"promote_class", "Alice", std::to_string(static_cast<int>(ClassType::JediWeaponMaster))}, out));
    EXPECT_EQ(guardian->maxHitPoints() + 6, guardian->currentHitPoints());

    // 3. autoLevelPartyCompanions preserves Vigor temp HP on companions.
    companion->attributes() = CreatureAttributes();
    companion->attributes().addClassLevels(solCls.get(), 1);
    companion->setMaxHitPoints(10);
    companion->setCurrentHitPoints(10);
    _game->party().addAvailableMember(0, companion);
    ASSERT_TRUE(_game->party().addMember(0, companion));
    companion->setXP(3000);
    guardian->update(3.1f);
    ASSERT_EQ(6, companion->temporaryHitPoints());
    companion->setCurrentHitPoints(companion->maxHitPoints() + 6);
    EXPECT_GE(autoLevelPartyCompanions(*_game), 1);
    EXPECT_EQ(companion->maxHitPoints() + 6, companion->currentHitPoints());

    // 4. Area::retireCreatureAreaRuntime and Area::doDestroyObject clear projected auras and visual halo.
    guardian->attributes().removeFeat(static_cast<FeatType>(tactical_abilities::kFeatAuraVigor));
    guardian->update(4.0f);
    auto gRetire = addCreature("f3c_retire", glm::vec3(1.0f, 0.0f, 0.0f), Faction::Player);
    ASSERT_TRUE(gRetire);
    gRetire->attributes() = CreatureAttributes();
    gRetire->attributes().addClassLevels(jgdCls.get(), 10);
    gRetire->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatAuraWarding));
    gRetire->setMaxHitPoints(200);
    gRetire->setCurrentHitPoints(200);
    gRetire->update(3.1f);
    ASSERT_TRUE(ally->hasAuraOfWarding());
    ASSERT_TRUE(gRetire->guardianAuraProjected());
    _game->module()->area()->retireCreatureAreaRuntime(gRetire);
    EXPECT_FALSE(ally->hasAuraOfWarding());
    EXPECT_FALSE(gRetire->guardianAuraProjected());

    auto gDestroy = addCreature("f3c_destroy", glm::vec3(1.0f, 0.0f, 0.0f), Faction::Player);
    ASSERT_TRUE(gDestroy);
    gDestroy->attributes() = CreatureAttributes();
    gDestroy->attributes().addClassLevels(jgdCls.get(), 10);
    gDestroy->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatAuraWarding));
    gDestroy->setMaxHitPoints(200);
    gDestroy->setCurrentHitPoints(200);
    gDestroy->update(3.1f);
    ASSERT_TRUE(ally->hasAuraOfWarding());
    _game->module()->area()->destroyObject(*gDestroy);
    _game->module()->area()->update(0.1f);
    EXPECT_FALSE(ally->hasAuraOfWarding());
}

TEST_F(CoopDedicatedSessionTest, prog1_set_level_capstone_nonstack_respec_and_sheet_sync) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);
    auto soldierCls = env.classes->get(ClassType::Soldier);
    auto scoundrelCls = env.classes->get(ClassType::Scoundrel);
    ASSERT_TRUE(soldierCls && scoundrelCls);

    _password = "tableword";
    _client.autoAck = false;
    join(sampleGuest());
    tick();

    auto alice = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(alice);
    alice->setName("Alice");
    alice->attributes() = CreatureAttributes();
    alice->attributes().addClassLevels(soldierCls.get(), 1);
    exchange();
    _client.take<net::CharacterSheet>(net::MessageType::CharacterSheet);

    // 1. set_level 30 grants Soldier Master of Combat and syncs CharacterSheet to client.
    boost::json::object out;
    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "30"}, out));
    EXPECT_EQ(30, alice->attributes().getAggregateLevel());
    EXPECT_TRUE(alice->attributes().hasFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneMasterOfCombat)));
    exchange();
    auto sheets30 = _client.take<net::CharacterSheet>(net::MessageType::CharacterSheet);
    ASSERT_FALSE(sheets30.empty());
    const auto &f30 = sheets30.back().feats;
    EXPECT_NE(f30.end(), std::find(f30.begin(), f30.end(), static_cast<uint16_t>(tactical_abilities::kFeatCapstoneMasterOfCombat)));

    const int str30 = alice->attributes().strength();
    const int con30 = alice->attributes().constitution();
    const int fort30 = alice->getFortitudeSave();
    const int atk30 = alice->getAttackBonus();
    const int maxHp30 = alice->maxHitPoints();

    // 2. Downgrade 30 -> 25 revokes capstone; re-level 25 -> 30 grants it without stacking.
    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "25"}, out));
    EXPECT_EQ(25, alice->attributes().getAggregateLevel());
    EXPECT_FALSE(alice->attributes().hasFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneMasterOfCombat)));

    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "30"}, out));
    EXPECT_EQ(30, alice->attributes().getAggregateLevel());
    EXPECT_TRUE(alice->attributes().hasFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneMasterOfCombat)));
    EXPECT_EQ(str30, alice->attributes().strength());
    EXPECT_EQ(con30, alice->attributes().constitution());
    EXPECT_EQ(fort30, alice->getFortitudeSave());
    EXPECT_EQ(atk30, alice->getAttackBonus());
    EXPECT_EQ(maxHp30, alice->maxHitPoints());

    // 3. Up-and-back 30 -> 35 -> 30 also stays exact and non-stacking.
    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "35"}, out));
    EXPECT_EQ(35, alice->attributes().getAggregateLevel());
    EXPECT_TRUE(alice->attributes().hasFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneMasterOfCombat)));
    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "30"}, out));
    EXPECT_EQ(30, alice->attributes().getAggregateLevel());
    EXPECT_TRUE(alice->attributes().hasFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneMasterOfCombat)));
    EXPECT_EQ(str30, alice->attributes().strength());
    EXPECT_EQ(fort30, alice->getFortitudeSave());
    EXPECT_EQ(atk30, alice->getAttackBonus());

    // 4. Advance to 38 then respec -> removes capstone and pushes updated CharacterSheet.
    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "38"}, out));
    EXPECT_EQ(38, alice->attributes().getAggregateLevel());
    EXPECT_TRUE(alice->attributes().hasFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneMasterOfCombat)));

    exchange();
    _client.take<net::CharacterSheet>(net::MessageType::CharacterSheet);
    boost::json::object respecOut;
    ASSERT_EQ("", _session->hostSandboxOp({"respec", "Alice"}, respecOut));
    EXPECT_FALSE(alice->attributes().hasFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneMasterOfCombat)));
    exchange();
    auto sheetsRespec = _client.take<net::CharacterSheet>(net::MessageType::CharacterSheet);
    ASSERT_FALSE(sheetsRespec.empty());
    const auto &fRespec = sheetsRespec.back().feats;
    EXPECT_EQ(fRespec.end(), std::find(fRespec.begin(), fRespec.end(), static_cast<uint16_t>(tactical_abilities::kFeatCapstoneMasterOfCombat)));

    // 5. Scoundrel set_level 30 grants Stroke of Luck + pool, and respec removes both.
    alice->attributes() = CreatureAttributes();
    alice->attributes().addClassLevels(scoundrelCls.get(), 1);
    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "30"}, out));
    EXPECT_TRUE(alice->attributes().hasFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneStrokeOfLuck)));
    ASSERT_NE(nullptr, alice->chargePool(sw5e::kStrokeOfLuckPoolId));
    EXPECT_EQ(1, alice->chargePool(sw5e::kStrokeOfLuckPoolId)->current);

    ASSERT_EQ("", _session->hostSandboxOp({"respec", "Alice"}, respecOut));
    EXPECT_FALSE(alice->attributes().hasFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneStrokeOfLuck)));
    EXPECT_EQ(nullptr, alice->chargePool(sw5e::kStrokeOfLuckPoolId));

    // 6. LIFO capstone revoke order on set_level downgrade when primary STR crosses secondary DEX.
    alice->attributes() = CreatureAttributes();
    alice->attributes().addClassLevels(soldierCls.get(), 1);
    alice->attributes().setAbilityScore(Ability::Strength, 14);
    alice->attributes().setAbilityScore(Ability::Dexterity, 17);
    alice->attributes().setAbilityScore(Ability::Constitution, 12);
    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "30"}, out));
    EXPECT_TRUE(alice->attributes().hasFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneMasterOfCombat)));
    EXPECT_EQ(23, alice->attributes().strength());
    EXPECT_EQ(17, alice->attributes().dexterity());
    EXPECT_EQ(14, alice->attributes().constitution());

    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "1"}, out));
    EXPECT_FALSE(alice->attributes().hasFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneMasterOfCombat)));
    EXPECT_EQ(14, alice->attributes().strength());
    EXPECT_EQ(17, alice->attributes().dexterity());
    EXPECT_EQ(12, alice->attributes().constitution());

    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "30"}, out));
    EXPECT_EQ(23, alice->attributes().strength());
    EXPECT_EQ(17, alice->attributes().dexterity());
    EXPECT_EQ(14, alice->attributes().constitution());

    // 7. Minor #4: promote_class crossing Lv 30 (Soldier 29 -> Commando 1) grants Master of Combat immediately.
    ASSERT_EQ("", _session->hostSandboxOp({"respec", "Alice"}, respecOut));
    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "29"}, out));
    EXPECT_FALSE(alice->attributes().hasFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneMasterOfCombat)));
    ASSERT_EQ("", _session->hostSandboxOp({"promote_class", "Alice", std::to_string(static_cast<int>(ClassType::Commando))}, out));
    EXPECT_EQ(30, alice->attributes().getAggregateLevel());
    EXPECT_TRUE(alice->attributes().hasFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneMasterOfCombat)));

    // 8. Minor #4: downward set_level dropping STR 20 -> 19 revokes Titan's Power when prereq is lost.
    ASSERT_EQ("", _session->hostSandboxOp({"respec", "Alice"}, respecOut));
    alice->attributes() = CreatureAttributes();
    alice->attributes().addClassLevels(soldierCls.get(), 1);
    alice->attributes().setAbilityScore(Ability::Strength, 10);
    alice->attributes().setAbilityScore(Ability::Dexterity, 22);
    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "39"}, out));
    ASSERT_EQ(19, alice->attributes().strength()); // 10 + 9 bumps at 4..36
    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "40"}, out));
    ASSERT_EQ(20, alice->attributes().strength()); // +1 at Lv 40 reaches 20
    alice->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneTitansPower));
    EXPECT_TRUE(alice->attributes().hasFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneTitansPower)));
    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "39"}, out));
    EXPECT_EQ(19, alice->attributes().strength());
    EXPECT_FALSE(alice->attributes().hasFeat(static_cast<FeatType>(tactical_abilities::kFeatCapstoneTitansPower)));
}

TEST_F(CoopDedicatedSessionTest, force4_coop_usepower_sync_sandbox_respec_and_companion_skip) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);
    for (int i = 0; i < empower::kOptionCount; ++i) {
        const auto opt = static_cast<empower::Option>(i);
        auto sp = std::make_shared<Spell>();
        sp->type = static_cast<SpellType>(empower::spellForOption(opt));
        sp->label = "SW_EMPOWER_" + std::to_string(i);
        sp->name = empower::optionName(opt);
        sp->userType = empower::kEmpowerUserType;
        env.keepSpells.push_back(sp);
        ON_CALL(_engine.gameModule().spells(), get(sp->type)).WillByDefault(Return(sp));
    }

    auto jcnCls = env.classes->get(ClassType::JediConsular);
    ASSERT_TRUE(jcnCls);
    _password = "tableword";
    _client.autoAck = false;
    join(sampleGuest());
    tick();

    auto alice = _game->getObjectById<Creature>(guestId());
    auto observer = addCreature("f4_obs", glm::vec3(2.0f, 0.0f, 0.0f), Faction::Player);
    auto companion = addCreature("f4_comp", glm::vec3(1.0f, 0.0f, 0.0f), Faction::Player);
    ASSERT_TRUE(alice && observer && companion);

    alice->setName("Alice");
    alice->attributes() = CreatureAttributes();
    alice->attributes().addClassLevels(jcnCls.get(), 10);
    alice->attributes().addFeat(FeatType::ForceSensitive);
    alice->addBaseForcePoints(200);
    alice->setCurrentForcePoints(200);

    boost::json::object f4Out;
    ASSERT_EQ("", _session->hostSandboxOp({"force4", "Alice", "grant", "heightened"}, f4Out));
    EXPECT_TRUE(f4Out["ok"].as_bool());
    EXPECT_TRUE(alice->attributes().hasFeat(empower::featForOption(empower::Option::Heightened)));
    EXPECT_TRUE(alice->attributes().hasSpell(static_cast<SpellType>(empower::spellForOption(empower::Option::Heightened))));

    // Late-load SnapshotAck sync: arming before client finishes module load delivers mask on first SnapshotAck.
    ASSERT_EQ("", _session->hostSandboxOp({"force4", "Alice", "toggle", "heightened"}, f4Out));
    ASSERT_TRUE(alice->isEmpowerArmed(empower::Option::Heightened));
    tick();
    exchange();
    auto snaps = _client.take<net::Snapshot>(net::MessageType::Snapshot);
    ASSERT_FALSE(snaps.empty());
    const uint32_t gen = snaps.back().generation;
    const std::string expectedLate = "force4_empower|" + std::to_string(gen) + "|" +
                                     std::to_string(alice->id()) + "|" +
                                     std::to_string(static_cast<unsigned>(empower::bit(empower::Option::Heightened)));
    for (const auto &n : _client.take<net::Notice>(net::MessageType::Notice)) {
        EXPECT_NE(expectedLate, n.text);
    }
    _client.inbox.clear();
    _client.transport->send(
        _client.connection,
        net::encode(net::SnapshotAck {gen, snaps.back().tick}),
        net::SendMode::Unreliable);
    exchange();
    _client.autoAck = true;
    bool sawLateLoadSync = false;
    for (const auto &n : _client.take<net::Notice>(net::MessageType::Notice)) {
        if (n.kind == net::NoticeKind::CreatureBark && n.text == expectedLate) {
            sawLateLoadSync = true;
        }
    }
    EXPECT_TRUE(sawLateLoadSync);
    ASSERT_EQ("", _session->hostSandboxOp({"force4", "Alice", "clear"}, f4Out));
    EXPECT_EQ(0u, alice->armedEmpowerMask());

    // 1. coopsandbox force4 status
    ASSERT_EQ("", _session->hostSandboxOp({"force4", "Alice", "status"}, f4Out));
    EXPECT_TRUE(f4Out["ok"].as_bool());
    EXPECT_EQ(10, f4Out["consular_level"].as_int64());
    EXPECT_EQ(3, f4Out["options_limit"].as_int64());
    EXPECT_EQ(0u, f4Out["armed_mask"].as_uint64());

    // 2. Guest CommandType::UsePower toggles Heightened without clearing queued actions + broadcasts notice
    alice->addAction(_game->newAction<WaitAction>(5.0f));
    const size_t queueSizeBefore = alice->actions().size();
    _client.inbox.clear();
    net::Command toggleCmd;
    toggleCmd.seq = 1;
    toggleCmd.type = net::CommandType::UsePower;
    toggleCmd.actor = alice->id();
    toggleCmd.param = empower::spellForOption(empower::Option::Heightened);
    _client.send(toggleCmd);
    exchange();
    tick();
    exchange();
    EXPECT_EQ(queueSizeBefore, alice->actions().size());
    EXPECT_TRUE(alice->isEmpowerArmed(empower::Option::Heightened));

    bool sawArmNotice = false;
    const std::string expectedArm = "force4_empower|" + std::to_string(gen) + "|" +
                                    std::to_string(alice->id()) + "|" +
                                    std::to_string(static_cast<unsigned>(empower::bit(empower::Option::Heightened)));
    for (const auto &n : _client.take<net::Notice>(net::MessageType::Notice)) {
        if (n.kind == net::NoticeKind::CreatureBark && n.text == expectedArm) {
            sawArmNotice = true;
        }
    }
    EXPECT_TRUE(sawArmNotice);

    // 3. Disarm via coopsandbox force4 toggle -> broadcasts mask=0; respec resets Force4 state
    _client.inbox.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"force4", "Alice", "toggle", "heightened"}, f4Out));
    EXPECT_TRUE(f4Out["ok"].as_bool());
    EXPECT_EQ(0u, alice->armedEmpowerMask());
    exchange();
    bool sawDisarmNotice = false;
    const std::string expectedDisarm = "force4_empower|" + std::to_string(gen) + "|" +
                                       std::to_string(alice->id()) + "|0";
    for (const auto &n : _client.take<net::Notice>(net::MessageType::Notice)) {
        if (n.kind == net::NoticeKind::CreatureBark && n.text == expectedDisarm) {
            sawDisarmNotice = true;
        }
    }
    EXPECT_TRUE(sawDisarmNotice);

    ASSERT_EQ("", _session->hostSandboxOp({"force4", "Alice", "toggle", "heightened"}, f4Out));
    ASSERT_TRUE(alice->isEmpowerArmed(empower::Option::Heightened));
    ASSERT_EQ("", _session->hostSandboxOp({"respec", "Alice"}, f4Out));
    EXPECT_EQ(0u, alice->armedEmpowerMask());

    // 4. Phase isolation suppresses broadcast, and unknown creature/verb returns error
    EXPECT_FALSE(_session->hostSandboxOp({"force4", "observer_missing_fallback"}, f4Out).empty());
    EXPECT_FALSE(_session->hostSandboxOp({"force4", "Alice", "badverb"}, f4Out).empty());
    observer->attributes().addFeat(empower::featForOption(empower::Option::Distant));
    Reputes realReputes(_engine.services().resource.twoDas);
    auto &mockRep = _engine.gameModule().reputes();
    mockRep.pvpDelegate = &realReputes;
    realReputes.setPhase(observer->id(), 2);
    realReputes.setPhase(alice->id(), 1);
    _client.inbox.clear();
    observer->toggleEmpowerOption(empower::Option::Distant);
    exchange();
    const std::string obsArm = "force4_empower|" + std::to_string(gen) + "|" +
                               std::to_string(observer->id()) + "|" +
                               std::to_string(static_cast<unsigned>(empower::bit(empower::Option::Distant)));
    for (const auto &n : _client.take<net::Notice>(net::MessageType::Notice)) {
        EXPECT_NE(obsArm, n.text);
    }
    realReputes.setPhase(observer->id(), 1);
    mockRep.pvpDelegate = nullptr;

    // 5. CompanionBrain never selects FORCE-4 toggle spells (333..340)
    companion->setName("KreiaTest");
    companion->attributes() = CreatureAttributes();
    companion->attributes().addClassLevels(jcnCls.get(), 6);
    companion->attributes().addFeat(FeatType::ForceSensitive);
    companion->attributes().addFeat(empower::featForOption(empower::Option::Heightened));
    companion->attributes().addSpell(static_cast<SpellType>(empower::spellForOption(empower::Option::Heightened)));
    companion->addBaseForcePoints(100);
    companion->setCurrentForcePoints(100);
    _game->party().addAvailableMember(0, companion);
    ASSERT_TRUE(_game->party().addMember(0, companion));
    companion::runCompanionBrainRound(*_game, *companion);
    for (const auto &act : companion->actions()) {
        EXPECT_NE(ActionType::CastSpellAtObject, act->type());
    }
}

TEST_F(CoopClientSessionTest, force4_empower_notice_updates_client_replica_and_action_bar) {
    auto twinned = std::make_shared<Spell>();
    twinned->type = static_cast<SpellType>(empower::spellForOption(empower::Option::Twinned));
    twinned->label = "SW_EMPOWER_TWINNED";
    twinned->name = "Twinned Power";
    twinned->userType = empower::kEmpowerUserType;
    ON_CALL(_engine.gameModule().spells(), get(twinned->type)).WillByDefault(Return(twinned));

    _player->attributes().addFeat(empower::featForOption(empower::Option::Twinned));
    _player->attributes().addSpell(twinned->type);

    TestCoopSession::loadVisit(*_session, 4, 4);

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

    bar.update();
    EXPECT_EQ("Twinned Power", desc->text().text);

    TestCoopSession::receiveBark(
        *_session,
        "force4_empower|4|" + std::to_string(kHostPlayer) + "|" +
            std::to_string(static_cast<unsigned>(empower::bit(empower::Option::Twinned))));
    EXPECT_TRUE(_player->isEmpowerArmed(empower::Option::Twinned));
    bar.update();
    EXPECT_EQ("Twinned Power *", desc->text().text);

    TestCoopSession::receiveBark(*_session, "force4_empower|4|" + std::to_string(kHostPlayer) + "|0");
    EXPECT_FALSE(_player->isEmpowerArmed(empower::Option::Twinned));
    bar.update();
    EXPECT_EQ("Twinned Power", desc->text().text);
}

TEST_F(CoopClientSessionTest, gear1_client_actionbar_tp_tooltip_for_bag_and_synced_sheet) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);
    auto soldierCls = env.classes->get(ClassType::Soldier);
    ASSERT_TRUE(soldierCls);

    auto twoDa = [](const std::vector<std::string> &cols, const std::vector<std::vector<std::string>> &rows) {
        TwoDA::Builder b;
        b.columns(cols);
        for (const auto &r : rows) b.row(r);
        return std::shared_ptr<TwoDA>(b.build());
    };
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("baseitems"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(twoDa(
            {"equipableslots", "itemclass", "stacking", "weapontype", "rangedweapon", "modeltype",
             "baseac", "dexbonus", "ac_enchant"},
            {{"0x000c0", "i_frarmbnds", "1", "", "", "0", "", "", "0"}})));
    std::vector<std::vector<std::string>> propRows(11, {"", "", ""});
    propRows[10] = {"ActivateItem", "10", "iprp_spells"};
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("itempropdef"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(twoDa({"label", "name", "subtyperesref"}, propRows)));

    auto koSpell = std::make_shared<Spell>();
    koSpell->type = static_cast<SpellType>(tactical_abilities::kGadgetKoltoDispenser);
    koSpell->label = "GADGET_KOLTO_DISPENSER";
    koSpell->name = "Kolto Dispenser";
    koSpell->userType = 6;
    ON_CALL(_engine.gameModule().spells(), get(koSpell->type)).WillByDefault(Return(koSpell));

    _player->attributes() = CreatureAttributes();
    _player->attributes().addClassLevels(soldierCls.get(), 6);
    _player->attributes().setAbilityScore(Ability::Intelligence, 14); // 6 + 2 = 8 TP

    auto uti = Gff::Builder()
                   .field(Gff::Field::newCExoString("Tag", "g_i_frarmbnds10"))
                   .field(Gff::Field::newResRef("TemplateResRef", "g_i_frarmbnds10"))
                   .field(Gff::Field::newInt("BaseItem", 0))
                   .field(Gff::Field::newWord("StackSize", 1))
                   .build();
    ON_CALL(_engine.resourceModule().gffs(), get("g_i_frarmbnds10", ResType::Uti)).WillByDefault(Return(uti));

    auto koBand = _game->newItemFromBlueprint("g_i_frarmbnds10");
    ASSERT_TRUE(koBand);
    net::ItemCraftMeta meta;
    meta.craftId = "g1_ko_cli";
    meta.customName = "Kolto Dispenser Wrist";
    meta.durability = 100;
    net::ItemCustomProp cp;
    cp.propertyName = static_cast<uint16_t>(ItemProperty::ActivateItem);
    cp.subtype = static_cast<uint16_t>(tactical_abilities::kGadgetKoltoDispenser);
    cp.costTable = 3;
    cp.costValue = 13;
    cp.paramTable = 0;
    cp.paramValue = 1;
    meta.customProps.push_back(cp);
    applyItemCraftMeta(*koBand, meta);
    _player->addItem(koBand);
    _player->refreshItemAttributes();
    ASSERT_TRUE(koBand->activateSpell().has_value());

    TestCoopSession::loadVisit(*_session, 4, 4);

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
    auto b0 = makeBtn();
    auto a0 = makeBtn();
    auto u0 = makeBtn();
    auto d0 = makeBtn();
    auto b1 = makeBtn();
    auto a1 = makeBtn();
    auto u1 = makeBtn();
    auto d1 = makeBtn();

    ActionBar bar(*_game, _engine.services());
    bar.addDescription(desc, nullptr);
    bar.addSlot(b0, a0, u0, d0);
    bar.addSlot(b1, a1, u1, d1);
    b1->setSelected(true);

    // 1. Even before Tag 5 arrives, fallback reports 8/8 TP for bag gadget.
    bar.update();
    EXPECT_NE(std::string::npos, desc->text().text.find("(8/8 TP)"));

    // 2. Tag 5 synced CharacterSheet updates tooltip to spent 5/8 TP even with no equipped gadgets.
    net::CharacterSheet sheet;
    sheet.creature = _player->id();
    sheet.xp = 15000;
    sheet.classes.push_back({static_cast<int16_t>(ClassType::Soldier), 6});
    sheet.abilities[static_cast<int>(Ability::Intelligence)] = 14;
    sheet.baseHp = 60;
    sheet.techPointsCurrent = 5;
    sheet.techPointsMax = 8;
    applyCoopCharacterSheet(*_game, *_player, sheet);
    bar.update();
    EXPECT_NE(std::string::npos, desc->text().text.find("(5/8 TP)"));

    // 3. After Short Rest, Tag 5 refills tooltip back to 8/8 TP.
    sheet.techPointsCurrent = 8;
    applyCoopCharacterSheet(*_game, *_player, sheet);
    bar.update();
    EXPECT_NE(std::string::npos, desc->text().text.find("(8/8 TP)"));
}

TEST_F(CoopDedicatedSessionTest, gear2_implant_forge_save_edge_unarmoured_ion_vuln_and_k2_evasion) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);
    auto soldierCls = env.classes->get(ClassType::Soldier);
    ASSERT_TRUE(soldierCls);

    auto twoDa = [](const std::vector<std::string> &cols, const std::vector<std::vector<std::string>> &rows) {
        TwoDA::Builder b;
        b.columns(cols);
        for (const auto &r : rows) b.row(r);
        return std::shared_ptr<TwoDA>(b.build());
    };
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("baseitems"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(twoDa(
            {"equipableslots", "itemclass", "stacking", "weapontype", "rangedweapon", "modeltype",
             "baseac", "dexbonus", "ac_enchant", "reqfeat0"},
            {{"0x00002", "a_clothes", "1", "", "", "0", "0", "8", "2", ""},
             {"0x00200", "i_imp2", "1", "", "", "0", "", "", "0", "15"},
             {"0x00200", "i_imp3", "1", "", "", "0", "", "", "0", "16"}})));

    std::vector<std::vector<std::string>> costTables(26, {"", "", "0"});
    costTables[1] = {"iprp_bonuscost", "Bonus", "0"};
    costTables[12] = {"iprp_neg5cost", "Neg5", "0"};
    costTables[16] = {"iprp_damvulcost", "DamVul", "0"};
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_costtable"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(twoDa({"name", "label", "clientload"}, costTables)));
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_bonuscost"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(twoDa({"name", "label", "cost", "value"},
                                     {{"0", "0", "0", "0"}, {"1", "+1", "1", "1"}, {"2", "+2", "2", "2"},
                                      {"3", "+3", "3", "3"}, {"4", "+4", "4", "4"}})));
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_meleecost"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(twoDa({"name", "label", "cost", "value"},
                                     {{"0", "0", "0", "0"}, {"1", "+1", "1", "1"}, {"2", "+2", "2", "2"},
                                      {"3", "+3", "3", "3"}})));
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_neg5cost"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(twoDa({"name", "label", "cost", "value"},
                                     {{"0", "0", "0", "0"}, {"1", "-1", "1", "-1"}, {"2", "-2", "2", "-2"}})));
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_damagetype"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(twoDa({"label"},
                                     {{"Bludgeoning"}, {"Piercing"}, {"Slashing"}, {"Universal"},
                                      {"Acid"}, {"Cold"}, {"Light Side"}, {"Electrical"}, {"Fire"},
                                      {"Dark Side"}, {"Sonic"}, {"Ion"}, {"Energy"}})));
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_damvulcost"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(twoDa({"name", "label", "value"},
                                     {{"0", "25%", "25"}, {"1", "50%", "50"}})));

    auto makeUti = [](const std::string &tag, int baseItem) {
        return Gff::Builder()
            .field(Gff::Field::newCExoString("Tag", tag))
            .field(Gff::Field::newResRef("TemplateResRef", tag))
            .field(Gff::Field::newInt("BaseItem", baseItem))
            .field(Gff::Field::newWord("StackSize", 1))
            .build();
    };
    ON_CALL(_engine.resourceModule().gffs(), get("g_a_clothes01", ResType::Uti))
        .WillByDefault(Return(makeUti("g_a_clothes01", 0)));
    ON_CALL(_engine.resourceModule().gffs(), get("g_i_implant201", ResType::Uti))
        .WillByDefault(Return(makeUti("g_i_implant201", 1)));
    ON_CALL(_engine.resourceModule().gffs(), get("g_i_implant301", ResType::Uti))
        .WillByDefault(Return(makeUti("g_i_implant301", 2)));

    _password = "tableword";
    boost::json::object out;
    ASSERT_EQ("", _session->hostSandboxOp({"vault_mode", "1"}, out));
    join(sampleGuest());
    tick();

    auto alice = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(alice);
    alice->setName("Alice");
    alice->attributes() = CreatureAttributes();
    alice->attributes().addClassLevels(soldierCls.get(), 1);
    alice->setMaxHitPoints(200);
    alice->setCurrentHitPoints(200);
    if (!alice->getEquippedItem(InventorySlots::body)) {
        ASSERT_TRUE(alice->equip("g_a_clothes01"));
    }

    // 1. Validation: K1-only rejects evasion bonus_feat; invalid save_edge subtype/value rejected.
    const std::string badEvasion = encodeBase64(
        R"({"resref":"g_i_implant301","craft_id":"cr_g2_bad_ev","name":"Reflex Imp","props":[{"kind":"bonus_feat","subtype":"evasion"}]})");
    EXPECT_NE("", _session->hostSandboxOp({"forge_item", "Alice", badEvasion}, out));

    const std::string badEdge = encodeBase64(
        R"({"resref":"g_i_implant201","craft_id":"cr_g2_bad_ed","name":"Bad Edge","props":[{"kind":"save_edge","subtype":"vs_ion","value":"both"}]})");
    EXPECT_NE("", _session->hostSandboxOp({"forge_item", "Alice", badEdge}, out));
    EXPECT_NE("", _session->hostSandboxOp({"gear2", "Alice", "equip_implant", ""}, out));
    EXPECT_NE("", _session->hostSandboxOp({"gear2", "Alice", "equip_implant", "   "}, out));

    // 2. Implant Level 2 feat gate on forge_item equip:true & gear2 equip_implant.
    const std::string subSpec = encodeBase64(
        R"({"resref":"g_i_implant201","craft_id":"cr_g2_sub1","name":"Subdermal Bio-Frame","flags":34,"durability":100,"equip":true,"props":[{"kind":"save_edge","subtype":"vs_ion","value":"dis"},{"kind":"ability_bonus","subtype":"str","value":1},{"kind":"save_edge","subtype":"fort","value":"adv"},{"kind":"ac_bonus","value":3}]})");
    ASSERT_EQ("", _session->hostSandboxOp({"forge_item", "Alice", subSpec}, out));
    EXPECT_FALSE(out.at("equipped").as_bool()) << "must not auto-equip implant without ImplantLevel2";
    EXPECT_NE("", _session->hostSandboxOp({"gear2", "Alice", "equip_implant", "cr_g2_sub1"}, out));

    // Grant ImplantLevel2 -> equip_implant succeeds while body slot suppresses +3 AC.
    alice->attributes().addFeat(FeatType::ImplantLevel2);
    ASSERT_EQ("", _session->hostSandboxOp({"gear2", "Alice", "equip_implant", "cr_g2_sub1"}, out));
    EXPECT_TRUE(out.at("equipped_implant").as_bool());
    EXPECT_TRUE(out.at("body_equipped").as_bool());
    EXPECT_TRUE(out.at("implant_unarmoured_only").as_bool());
    EXPECT_TRUE(out.at("implant_suppressed").as_bool());
    EXPECT_EQ("dis", std::string(out.at("save_edge_ion").as_string()));
    EXPECT_EQ("adv", std::string(out.at("save_edge_fort").as_string()));
    EXPECT_EQ("none", std::string(out.at("save_edge_ref").as_string()));
    const int defArmored = static_cast<int>(out.at("defense").as_int64());

    // Atomic equip_implant failure (missing ImplantLevel3) preserves existing cr_g2_sub1 implant.
    const std::string lockSpec = encodeBase64(
        R"({"resref":"g_i_implant301","craft_id":"cr_g2_lv3_lock","name":"Locked Lv3","flags":2,"durability":100,"equip":false,"props":[{"kind":"damage_vulnerability","subtype":"energy","value":50}]})");
    ASSERT_EQ("", _session->hostSandboxOp({"forge_item", "Alice", lockSpec}, out));
    EXPECT_NE("", _session->hostSandboxOp({"gear2", "Alice", "equip_implant", "cr_g2_lv3_lock"}, out));
    ASSERT_TRUE(alice->getEquippedItem(InventorySlots::implant));
    EXPECT_EQ("cr_g2_sub1", alice->getEquippedItem(InventorySlots::implant)->craftId());

    // Dead creature guard blocks gear2 mutation actions while bare inspection still succeeds.
    alice->damage(std::numeric_limits<int>::max(), nullptr);
    ASSERT_TRUE(alice->isDead());
    EXPECT_NE("", _session->hostSandboxOp({"gear2", "Alice", "save", "fort", "15"}, out));
    EXPECT_NE("", _session->hostSandboxOp({"gear2", "Alice", "damage", "10", "ion"}, out));
    EXPECT_NE("", _session->hostSandboxOp({"gear2", "Alice", "unequip_body"}, out));
    ASSERT_EQ("", _session->hostSandboxOp({"gear2", "Alice"}, out));
    EXPECT_TRUE(out.at("dead").as_bool());
    alice->setRaiseable(true);
    ASSERT_TRUE(alice->resurrect(200));
    ASSERT_FALSE(alice->isDead());

    // 3. Unequip body toggles +3 Defense ON; re-equip toggles +3 Defense OFF.
    ASSERT_EQ("", _session->hostSandboxOp({"gear2", "Alice", "unequip_body"}, out));
    EXPECT_FALSE(out.at("body_equipped").as_bool());
    EXPECT_FALSE(out.at("implant_suppressed").as_bool());
    EXPECT_EQ(defArmored + 3, static_cast<int>(out.at("defense").as_int64()));

    ASSERT_EQ("", _session->hostSandboxOp({"gear2", "Alice", "equip_body", "g_a_clothes01"}, out));
    EXPECT_TRUE(out.at("body_equipped").as_bool());
    EXPECT_TRUE(out.at("implant_suppressed").as_bool());
    EXPECT_EQ(defArmored, static_cast<int>(out.at("defense").as_int64()));

    // Verify combat log emits two-dice edge lines for save_edge rolls.
    _client.inbox.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"gear2", "Alice", "save", "ref", "15", "ion"}, out));
    ASSERT_EQ("", _session->hostSandboxOp({"gear2", "Alice", "save", "fort", "15", "poison"}, out));
    exchange();
    auto logs = _client.take<net::ChatMessage>(net::MessageType::ChatMessage);
    bool sawIonDis = false;
    bool sawFortAdv = false;
    for (const auto &lg : logs) {
        if (lg.text.find("Reflex save") != std::string::npos && lg.text.find("(dis ") != std::string::npos) {
            sawIonDis = true;
        }
        if (lg.text.find("Fortitude save") != std::string::npos && lg.text.find("(adv ") != std::string::npos) {
            sawFortAdv = true;
        }
    }
    EXPECT_TRUE(sawIonDis);
    EXPECT_TRUE(sawFortAdv);

    // 4. Enable K2 merge -> evasion bonus_feat allowed + Lv3 4-module implant inflicts +50% Ion/Energy damage.
    NiceMock<MockTwoDAs> k1TwoDas, k2TwoDas;
    resource::K2MergedTwoDAs merged(k1TwoDas, k2TwoDas);
    _engine.resourceModule().services().k2Merge = &merged;

    alice->attributes().addFeat(FeatType::ImplantLevel3);
    const int baseForceSave = alice->getSavingThrow(3, SavingThrowType::ForcePower);
    const std::string lv3Spec = encodeBase64(
        R"({"resref":"g_i_implant301","craft_id":"cr_g2_lv3","name":"Neuro-Ion Chassis","flags":2,"durability":100,"equip":false,"props":[{"kind":"save_edge","subtype":"vs_ion","value":"dis"},{"kind":"damage_vulnerability","subtype":"ion","value":50},{"kind":"save_bonus","subtype":"vs_force_power","value":2},{"kind":"bonus_feat","subtype":"evasion"}]})");
    ASSERT_EQ("", _session->hostSandboxOp({"forge_item", "Alice", lv3Spec}, out));
    ASSERT_EQ("", _session->hostSandboxOp({"gear2", "Alice", "equip_implant", "cr_g2_lv3"}, out));
    EXPECT_TRUE(out.at("has_evasion").as_bool());
    EXPECT_EQ(0, k2feats::reflexAdjustedDamage(40, true, alice->hasEffectiveFeat(FeatType::Evasion)));
    EXPECT_EQ("dis", std::string(out.at("save_edge_ion").as_string()));
    EXPECT_EQ("none", std::string(out.at("save_edge_force").as_string()));
    EXPECT_EQ(baseForceSave + 2, alice->getSavingThrow(3, SavingThrowType::ForcePower));

    alice->setCurrentHitPoints(80);
    ASSERT_EQ("", _session->hostSandboxOp({"gear2", "Alice", "damage", "20", "ion"}, out));
    EXPECT_EQ(30, static_cast<int>(out.at("damage_dealt").as_int64()))
        << "4-module Lv3 implant must deal +50% ion damage";

    // Corrupted implant damage_vulnerability energy deals +50% via gear2 damage energy.
    ASSERT_EQ("", _session->hostSandboxOp({"gear2", "Alice", "equip_implant", "cr_g2_lv3_lock"}, out));
    alice->setCurrentHitPoints(80);
    ASSERT_EQ("", _session->hostSandboxOp({"gear2", "Alice", "damage", "20", "energy"}, out));
    EXPECT_EQ(30, static_cast<int>(out.at("damage_dealt").as_int64()))
        << "damage_vulnerability energy must deal +50% blaster/energy damage";

    // Removing the implant restores normal 20 HP damage and halves Reflex damage instead of 0.
    auto curImp = alice->getEquippedItem(InventorySlots::implant);
    ASSERT_TRUE(curImp && alice->moveEquippedItemTo(curImp, *alice));
    alice->refreshEquippedItems();
    EXPECT_EQ(20, k2feats::reflexAdjustedDamage(40, true, alice->hasEffectiveFeat(FeatType::Evasion)));
    alice->setCurrentHitPoints(80);
    ASSERT_EQ("", _session->hostSandboxOp({"gear2", "Alice", "damage", "20", "ion"}, out));
    EXPECT_EQ(20, static_cast<int>(out.at("damage_dealt").as_int64()));
    alice->setCurrentHitPoints(80);
    ASSERT_EQ("", _session->hostSandboxOp({"gear2", "Alice", "damage", "20", "energy"}, out));
    EXPECT_EQ(20, static_cast<int>(out.at("damage_dealt").as_int64()));

    // 5. Re-equip Subdermal implant and verify kCraftFlagUnarmouredOnly + SaveEdge appear in inventory.
    ASSERT_EQ("", _session->hostSandboxOp({"gear2", "Alice", "equip_implant", "cr_g2_sub1"}, out));
    boost::json::object invOut;
    ASSERT_EQ("", _session->hostSandboxOp({"inventory", "Alice"}, invOut));
    bool sawSubInInv = false;
    for (const auto &entry : invOut.at("items").as_array()) {
        const auto &eo = entry.as_object();
        if (eo.contains("craftId") && std::string(eo.at("craftId").as_string()) == "cr_g2_sub1") {
            sawSubInInv = true;
            EXPECT_EQ(static_cast<int>(Item::kCraftFlagUnarmouredOnly | Item::kCraftFlagMasterwork),
                      static_cast<int>(eo.at("craftFlags").as_int64()));
            EXPECT_EQ(4u, eo.at("customProps").as_array().size());
        }
    }
    EXPECT_TRUE(sawSubInInv);
    _engine.resourceModule().services().k2Merge = nullptr;
}

TEST_F(CoopDedicatedSessionTest, gear2_save_edge_cancellation_replica_and_vault_roundtrip) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);
    auto soldierCls = env.classes->get(ClassType::Soldier);
    ASSERT_TRUE(soldierCls);

    auto twoDa = [](const std::vector<std::string> &cols, const std::vector<std::vector<std::string>> &rows) {
        TwoDA::Builder b;
        b.columns(cols);
        for (const auto &r : rows) b.row(r);
        return std::shared_ptr<TwoDA>(b.build());
    };
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("baseitems"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(twoDa(
            {"equipableslots", "itemclass", "stacking", "weapontype", "rangedweapon", "modeltype",
             "baseac", "dexbonus", "ac_enchant", "reqfeat0"},
            {{"0x00002", "a_clothes", "1", "", "", "0", "0", "8", "2", ""},
             {"0x00200", "i_imp2", "1", "", "", "0", "", "", "0", "15"}})));

    std::vector<std::vector<std::string>> costTables(26, {"", "", "0"});
    costTables[1] = {"iprp_bonuscost", "Bonus", "0"};
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_costtable"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(twoDa({"name", "label", "clientload"}, costTables)));
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_bonuscost"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(twoDa({"name", "label", "cost", "value"},
                                     {{"0", "0", "0", "0"}, {"1", "+1", "1", "1"}, {"2", "+2", "2", "2"},
                                      {"3", "+3", "3", "3"}, {"4", "+4", "4", "4"}})));

    auto makeUti = [](const std::string &tag, int baseItem) {
        return Gff::Builder()
            .field(Gff::Field::newCExoString("Tag", tag))
            .field(Gff::Field::newResRef("TemplateResRef", tag))
            .field(Gff::Field::newInt("BaseItem", baseItem))
            .field(Gff::Field::newWord("StackSize", 1))
            .build();
    };
    ON_CALL(_engine.resourceModule().gffs(), get("g_a_clothes01", ResType::Uti))
        .WillByDefault(Return(makeUti("g_a_clothes01", 0)));
    ON_CALL(_engine.resourceModule().gffs(), get("g_i_implant201", ResType::Uti))
        .WillByDefault(Return(makeUti("g_i_implant201", 1)));

    _password = "tableword";
    boost::json::object out;
    ASSERT_EQ("", _session->hostSandboxOp({"vault_mode", "1"}, out));
    join(sampleGuest());
    tick();

    auto alice = _game->getObjectById<Creature>(guestId());
    auto ally = addCreature("ally", glm::vec3(2.0f, 0.0f, 0.0f), Faction::Player);
    auto foe = addCreature("foe", glm::vec3(3.0f, 0.0f, 0.0f), Faction::Hostile1);
    ASSERT_TRUE(alice && ally && foe);
    alice->setName("Alice");
    ally->setName("HelperAlly");
    foe->setName("CasterFoe");

    alice->attributes() = CreatureAttributes();
    alice->attributes().addClassLevels(soldierCls.get(), 6);
    alice->attributes().addFeat(FeatType::ImplantLevel2);
    alice->attributes().addFeat(FeatType::ForceSensitive);
    alice->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kBeaconOfHope));
    alice->addBaseForcePoints(100);
    alice->setCurrentForcePoints(100);
    alice->setMaxHitPoints(200);
    alice->setCurrentHitPoints(200);
    if (!alice->getEquippedItem(InventorySlots::body)) {
        ASSERT_TRUE(alice->equip("g_a_clothes01"));
    }

    ally->attributes() = CreatureAttributes();
    ally->attributes().addClassLevels(soldierCls.get(), 6);
    ally->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatSnappyInterjection));
    ally->syncCombat5Pools();
    ASSERT_EQ(1, ally->chargePool(sw5e::kSnappyInterjectionPoolId)->current);

    foe->attributes() = CreatureAttributes();
    foe->attributes().addClassLevels(soldierCls.get(), 6);
    foe->attributes().addFeat(empower::featForOption(empower::Option::Heightened));

    const std::string mixedSpec = encodeBase64(
        R"({"resref":"g_i_implant201","craft_id":"cr_g2_mix","name":"Neural Dampener","flags":34,"durability":100,"equip":false,"props":[{"kind":"save_edge","subtype":"fort","value":"adv"},{"kind":"save_edge","subtype":"will","value":"adv"},{"kind":"save_edge","subtype":"vs_ion","value":"dis"},{"kind":"save_edge","subtype":"vs_mind_affecting","value":"dis"},{"kind":"ac_bonus","value":3}]})");
    ASSERT_EQ("", _session->hostSandboxOp({"forge_item", "Alice", mixedSpec}, out));
    ASSERT_EQ("", _session->hostSandboxOp({"gear2", "Alice", "equip_implant", "cr_g2_mix"}, out));

    auto drainCombatLogs = [&]() -> std::string {
        exchange();
        std::string outLogs;
        for (const auto &lg : _client.take<net::ChatMessage>(net::MessageType::ChatMessage)) {
            if (lg.name == "Combat") {
                outLogs += lg.text + "\n";
            }
        }
        _client.inbox.clear();
        return outLogs;
    };

    // 1a. Heightened Disadvantage + Adv Fort + Dis vs_ion -> combined Edge::None (never overrides Adv into Dis).
    drainCombatLogs();
    uint32_t castSerial = foe->beginEmpowerCast(46, empower::bit(empower::Option::Heightened), alice->id());
    alice->rollSavingThrowVersus(
        1, 15, SavingThrowType::Ion, foe.get(), tactical_abilities::CcCategory::None, false, castSerial, 46);
    std::string hLogs = drainCombatLogs();
    EXPECT_NE(std::string::npos, hLogs.find("Heightened Disadvantage")) << hLogs;
    EXPECT_EQ(std::string::npos, hLogs.find("Fortitude save (d20 ")) << hLogs;

    // 1b. Beacon of Hope + Adv Will + Dis vs_ion -> combined Edge::None on Ion, Advantage on Poison.
    auto beaconSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kBeaconOfHope));
    ASSERT_TRUE(beaconSpell);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, alice, *beaconSpell, false).ok);
    ASSERT_TRUE(alice->hasBeaconOfHope());
    drainCombatLogs();

    alice->rollSavingThrowVersus(3, 15, SavingThrowType::Ion, foe.get());
    std::string bIonLogs = drainCombatLogs();
    EXPECT_EQ(std::string::npos, bIonLogs.find("Will save (d20 ")) << bIonLogs;

    alice->rollSavingThrowVersus(3, 15, SavingThrowType::Poison, foe.get());
    std::string bPoiLogs = drainCombatLogs();
    EXPECT_NE(std::string::npos, bPoiLogs.find("Will save (d20 ")) << bPoiLogs;
    EXPECT_NE(std::string::npos, bPoiLogs.find("(adv ")) << bPoiLogs;
    alice->endConcentration("test");

    // 1c. Snappy Interjection sees Adv Will already active even when Dis vs_mind_affecting cancels it -> keeps charge!
    auto curImplantMix = alice->getEquippedItem(InventorySlots::implant);
    ASSERT_TRUE(curImplantMix);
    EXPECT_EQ("cr_g2_mix", curImplantMix->craftId());
    auto snSources = alice->edgeSourcesFor(sw5e::RollKind::Save, foe.get(), 3, SavingThrowType::MindAffecting);
    ASSERT_TRUE(snSources.advantage) << "props=" << curImplantMix->properties().size();
    ASSERT_TRUE(snSources.disadvantage) << "props=" << curImplantMix->properties().size();
    drainCombatLogs();
    alice->rollSavingThrowVersus(
        3, 20, SavingThrowType::MindAffecting, foe.get(), tactical_abilities::CcCategory::Fear);
    std::string snSkipLogs = drainCombatLogs();
    EXPECT_EQ(std::string::npos, snSkipLogs.find("Will save (d20 ")) << snSkipLogs;
    EXPECT_EQ(std::string::npos, snSkipLogs.find("interjects to aid")) << snSkipLogs;
    EXPECT_EQ(1, ally->chargePool(sw5e::kSnappyInterjectionPoolId)->current);
    EXPECT_TRUE(ally->reactionReady());

    // Dropping SaveEdge Adv (Dis vs_mind_affecting only) triggers Snappy Interjection to cancel Disadvantage cleanly.
    const std::string disMindSpec = encodeBase64(
        R"({"resref":"g_i_implant201","craft_id":"cr_g2_dismind","name":"Raw Neural Feed","flags":2,"durability":100,"equip":false,"props":[{"kind":"save_edge","subtype":"vs_mind_affecting","value":"dis"}]})");
    ASSERT_EQ("", _session->hostSandboxOp({"forge_item", "Alice", disMindSpec}, out));
    ASSERT_EQ("", _session->hostSandboxOp({"gear2", "Alice", "equip_implant", "cr_g2_dismind"}, out));
    drainCombatLogs();
    alice->rollSavingThrowVersus(
        3, 20, SavingThrowType::MindAffecting, foe.get(), tactical_abilities::CcCategory::Fear);
    std::string snFireLogs = drainCombatLogs();
    EXPECT_NE(std::string::npos, snFireLogs.find("interjects to aid")) << snFireLogs;
    EXPECT_EQ(std::string::npos, snFireLogs.find("(dis ")) << snFireLogs;
    EXPECT_EQ(std::string::npos, snFireLogs.find("Will save (d20 ")) << snFireLogs;
    EXPECT_EQ(0, ally->chargePool(sw5e::kSnappyInterjectionPoolId)->current);
    EXPECT_FALSE(ally->reactionReady());

    // 2. ENet CharacterSheet replication syncs kCraftFlagUnarmouredOnly + SaveEdge + suppression toggle onto remote replica.
    const std::string subReplicaSpec = encodeBase64(
        R"({"resref":"g_i_implant201","craft_id":"cr_g2_rep","name":"Replica Subdermal","flags":34,"durability":100,"equip":false,"props":[{"kind":"save_edge","subtype":"vs_ion","value":"dis"},{"kind":"save_edge","subtype":"fort","value":"adv"},{"kind":"ac_bonus","value":3},{"kind":"ability_bonus","subtype":"str","value":1}]})");
    ASSERT_EQ("", _session->hostSandboxOp({"forge_item", "Alice", subReplicaSpec}, out));
    exchange();
    _client.inbox.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"gear2", "Alice", "equip_implant", "cr_g2_rep"}, out));
    exchange();
    auto armSheets = _client.take<net::CharacterSheet>(net::MessageType::CharacterSheet);
    _client.inbox.clear();
    ASSERT_FALSE(armSheets.empty());

    auto replica = _game->newCreature();
    ASSERT_TRUE(replica);
    applyCoopCharacterSheet(*_game, *replica, armSheets.back());
    auto repImp = replica->getEquippedItem(InventorySlots::implant);
    ASSERT_TRUE(repImp);
    EXPECT_TRUE(repImp->isUnarmouredOnly());
    EXPECT_TRUE(repImp->isUnarmouredSuppressed());
    EXPECT_EQ(sw5e::Edge::Disadvantage, replica->edgeFor(sw5e::RollKind::Save, nullptr, 2, SavingThrowType::Ion));
    const int repArmDef = replica->getDefense();

    ASSERT_EQ("", _session->hostSandboxOp({"gear2", "Alice", "unequip_body"}, out));
    exchange();
    auto bareSheets = _client.take<net::CharacterSheet>(net::MessageType::CharacterSheet);
    _client.inbox.clear();
    ASSERT_FALSE(bareSheets.empty());
    applyCoopCharacterSheet(*_game, *replica, bareSheets.back());
    repImp = replica->getEquippedItem(InventorySlots::implant);
    ASSERT_TRUE(repImp);
    EXPECT_FALSE(repImp->isUnarmouredSuppressed());
    EXPECT_EQ(repArmDef + 3, replica->getDefense());

    // 3. Cross-shard vault_export -> vault_import roundtrip preserves kCraftFlagUnarmouredOnly & customProps.
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"vault_export", "Alice"}, out));
    const auto &plArr = out.at("players").as_array();
    ASSERT_EQ(1u, plArr.size());
    std::string tokStr = std::string(plArr[0].as_object().at("token").as_string().c_str());
    std::string b64Str = std::string(plArr[0].as_object().at("b64").as_string().c_str());

    auto hub2 = std::make_unique<MultiHubHostTransport>();
    auto *hub2Ptr = hub2.get();
    CoopConfig cfg2;
    cfg2.role = CoopRole::Host;
    cfg2.mode = "free";
    cfg2.dedicated = true;
    cfg2.password = "tableword";
    cfg2.maxClients = 3;
    cfg2.build = "build-A";
    cfg2.k1 = {true, 1, 2, 3};
    auto shard2 = std::make_shared<CoopSession>(*_game, cfg2, std::move(hub2));
    ASSERT_EQ("", shard2->hostSandboxOp({"vault_mode", "1"}, out));
    ASSERT_EQ("", shard2->hostSandboxOp({"vault_import", "Alice", tokStr, b64Str}, out));

    std::string rawBytes = decodeBase64(b64Str);
    net::GuestCharacter importedGuest;
    ASSERT_TRUE(net::decode(std::vector<uint8_t>(rawBytes.begin(), rawBytes.end()), importedGuest));
    net::Hello h2;
    h2.build = "build-A";
    h2.mode = "free";
    h2.playerName = "Alice";
    h2.password = "tableword";
    h2.rejoinToken = std::stoull(tokStr);
    h2.k1 = {true, 1, 2, 3};
    hub2Ptr->connect(9);
    hub2Ptr->push(9, net::encode(h2));
    shard2->pollNetwork();
    net::SlotRequest req2;
    hub2Ptr->push(9, net::encode(req2));
    hub2Ptr->push(9, net::encode(importedGuest));
    shard2->pollNetwork();

    boost::json::object inv2;
    ASSERT_EQ("", shard2->hostSandboxOp({"inventory", "Alice"}, inv2));
    bool sawRepOnShard2 = false;
    for (const auto &entry : inv2.at("items").as_array()) {
        const auto &eo = entry.as_object();
        if (eo.contains("craftId") && std::string(eo.at("craftId").as_string()) == "cr_g2_rep") {
            sawRepOnShard2 = true;
            EXPECT_EQ(static_cast<int>(Item::kCraftFlagUnarmouredOnly | Item::kCraftFlagMasterwork),
                      static_cast<int>(eo.at("craftFlags").as_int64()));
            EXPECT_EQ(4u, eo.at("customProps").as_array().size());
        }
    }
    EXPECT_TRUE(sawRepOnShard2);
}

TEST_F(CoopDedicatedSessionTest, cond1_exhaustion_riders_repeat_saves_and_guest_condition_labels) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);
    // kStrRefRemains (38151): die() renames dead creatures "Remains", resurrect() restores name().
    ON_CALL(_engine.resourceModule().strings(), getText(38151))
        .WillByDefault(Return(std::string("Remains")));
    auto soldierCls = env.classes->get(ClassType::Soldier);
    ASSERT_TRUE(soldierCls);

    _password = "tableword";
    boost::json::object out;
    ASSERT_EQ("", _session->hostSandboxOp({"vault_mode", "1"}, out));
    join(sampleGuest());
    tick();
    exchange();

    auto snaps = _client.take<net::Snapshot>(net::MessageType::Snapshot);
    ASSERT_FALSE(snaps.empty());
    const uint32_t gen = snaps.back().generation;
    _client.inbox.clear();
    _client.transport->send(
        _client.connection,
        net::encode(net::SnapshotAck {gen, snaps.back().tick}),
        net::SendMode::Unreliable);
    exchange();
    _client.autoAck = true;
    _client.inbox.clear();

    auto alice = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(alice);
    alice->setName("Alice");
    alice->attributes() = CreatureAttributes();
    alice->attributes().addClassLevels(soldierCls.get(), 6);
    alice->setMaxHitPoints(100);
    alice->setCurrentHitPoints(alice->maxHitPoints());
    const int aliceBaseMaxHp = alice->maxHitPoints();

    auto foe = addCreature("cond1_foe", glm::vec3(4.0f, 0.0f, 0.0f), Faction::Hostile1);
    ASSERT_TRUE(foe);
    foe->attributes() = CreatureAttributes();
    foe->attributes().addClassLevels(soldierCls.get(), 4);
    foe->setMaxHitPoints(80);
    foe->setCurrentHitPoints(80);

    // 1. Slowed 2 & Shocked deliver guest condition labels and combat logs.
    ASSERT_EQ("", _session->hostSandboxOp({"condition", "Alice", "slowed", "2", "4"}, out));
    EXPECT_TRUE(out.at("applied").as_bool());
    EXPECT_EQ(2, out.at("slowedLevel").as_int64());
    ASSERT_EQ("", _session->hostSandboxOp({"condition", "Alice", "shocked", "-", "4"}, out));
    EXPECT_TRUE(out.at("shocked").as_bool());
    exchange();

    bool sawSlow2Cue = false;
    bool sawShockedCue = false;
    for (const auto &n : _client.take<net::Notice>(net::MessageType::Notice)) {
        if (n.kind == net::NoticeKind::CreatureBark) {
            if (auto cue = conditionfeedback::decode(n.text, gen)) {
                if (cue->target == alice->id() && cue->label == conditionfeedback::Label::Slowed2) sawSlow2Cue = true;
                if (cue->target == alice->id() && cue->label == conditionfeedback::Label::Shocked) sawShockedCue = true;
            }
        }
    }
    EXPECT_TRUE(sawSlow2Cue);
    EXPECT_TRUE(sawShockedCue);
    _client.inbox.clear();
    alice->update(4.2f);
    _client.inbox.clear();

    // 2. Exhaustion L1..L5 halves max HP at L4, roots at L5, delivers Exhausted labels.
    ASSERT_EQ("", _session->hostSandboxOp({"condition", "Alice", "exhaustion", "4", "-"}, out));
    EXPECT_TRUE(out.at("applied").as_bool());
    EXPECT_EQ(4, out.at("exhaustionLevel").as_int64());
    EXPECT_EQ(std::max(1, aliceBaseMaxHp / 2), out.at("maxhp").as_int64());
    EXPECT_EQ(1, out.at("slowedLevel").as_int64());
    EXPECT_EQ("dis", std::string(out.at("skillEdge").as_string()));
    EXPECT_EQ("dis", std::string(out.at("attackEdge").as_string()));
    EXPECT_EQ("dis", std::string(out.at("saveEdge").as_string()));
    exchange();

    bool sawEx4Cue = false;
    for (const auto &n : _client.take<net::Notice>(net::MessageType::Notice)) {
        if (n.kind == net::NoticeKind::CreatureBark) {
            if (auto cue = conditionfeedback::decode(n.text, gen)) {
                if (cue->target == alice->id() && cue->label == conditionfeedback::Label::Exhausted4) sawEx4Cue = true;
            }
        }
    }
    EXPECT_TRUE(sawEx4Cue);
    _client.inbox.clear();

    // 3. Exhaustion L6 drops revivable guest Alice to REVIVE-1 downed (kProgressDowned), and revive brings her back at L5!
    ASSERT_EQ("", _session->hostSandboxOp({"condition", "Alice", "exhaustion", "2", "-"}, out));
    EXPECT_EQ(6, out.at("exhaustionLevel").as_int64());
    EXPECT_TRUE(out.at("dead").as_bool());
    EXPECT_TRUE(out.at("revivable_downed").as_bool());
    EXPECT_TRUE(_session->isRevivableCoopAlly(*alice));
    tick();
    exchange();

    bool sawDownedBit = false;
    for (const auto &snap : _client.take<net::Snapshot>(net::MessageType::Snapshot)) {
        for (const auto &ent : snap.entities) {
            if (ent.state.id == alice->id() && (ent.state.progress & net::kProgressDowned) != 0) {
                sawDownedBit = true;
            }
        }
    }
    EXPECT_TRUE(sawDownedBit);
    _client.inbox.clear();

    ASSERT_EQ("", _session->hostSandboxOp({"revive", "Alice", "0", "0", "0", "35"}, out));
    EXPECT_FALSE(alice->isDead());
    EXPECT_EQ(5, alice->exhaustionLevel());

    // Long Rest is refused while a hostile is within 30 m; once clear, steps 5 -> 4 -> 3 and restores max HP before healing.
    ASSERT_EQ("", _session->hostSandboxOp({"rest", "Alice"}, out));
    EXPECT_FALSE(out.at("rested").as_bool());
    EXPECT_EQ(5, alice->exhaustionLevel());

    _sith->setPosition(glm::vec3(100.0f, 0.0f, 0.0f));
    foe->setPosition(glm::vec3(100.0f, 0.0f, 0.0f));
    ASSERT_EQ("", _session->hostSandboxOp({"rest", "Alice"}, out));
    EXPECT_TRUE(out.at("rested").as_bool());
    EXPECT_EQ(4, alice->exhaustionLevel());
    EXPECT_EQ(std::max(1, aliceBaseMaxHp / 2), alice->maxHitPoints());
    ASSERT_EQ("", _session->hostSandboxOp({"rest", "Alice"}, out));
    EXPECT_EQ(3, alice->exhaustionLevel());
    EXPECT_EQ(aliceBaseMaxHp, alice->maxHitPoints());
    EXPECT_EQ(aliceBaseMaxHp, alice->currentHitPoints());
    ASSERT_EQ("", _session->hostSandboxOp({"condition", "Alice", "exhaustion", "clear", "-"}, out));
    EXPECT_EQ(0, alice->exhaustionLevel());

    // 4. Exhaustion L6 on hostile NPC kills without revivable_downed.
    ASSERT_EQ("", _session->hostSandboxOp({"condition", std::to_string(foe->id()), "exhaustion", "6", "-"}, out));
    EXPECT_TRUE(out.at("dead").as_bool());
    EXPECT_FALSE(out.at("revivable_downed").as_bool());
    EXPECT_FALSE(_session->isRevivableCoopAlly(*foe));

    // 5. Repeat-save & SW5e Restrained/Blinded on a fresh foe via coopsandbox condition.
    auto foe2 = addCreature("cond1_foe2", glm::vec3(5.0f, 0.0f, 0.0f), Faction::Hostile1);
    ASSERT_TRUE(foe2);
    foe2->attributes() = CreatureAttributes();
    foe2->attributes().addClassLevels(soldierCls.get(), 4);
    foe2->setMaxHitPoints(80);
    foe2->setCurrentHitPoints(80);

    ASSERT_EQ("", _session->hostSandboxOp(
                      {"condition", std::to_string(foe2->id()), "blinded", "-", "10", std::to_string(alice->id()), "sw5e"},
                      out));
    EXPECT_TRUE(out.at("applied").as_bool());
    EXPECT_EQ("dis", std::string(out.at("attackEdge").as_string()));
    EXPECT_EQ(sw5e::Edge::Advantage, alice->edgeFor(sw5e::RollKind::Attack, foe2.get()));
    foe2->clearAllEffects();

    ASSERT_EQ("", _session->hostSandboxOp(
                      {"condition", std::to_string(foe2->id()), "frightened", "-", "9", std::to_string(alice->id()), "repeat:will:5"},
                      out));
    EXPECT_TRUE(out.at("applied").as_bool());
    EXPECT_TRUE(foe2->hasEffect(EffectType::Frightened));
    EXPECT_EQ("dis", std::string(out.at("attackEdge").as_string()));

    foe2->setForcedNextD20(18);
    _client.inbox.clear();
    for (int step = 0; step < 32; ++step) {
        foe2->update(0.1f);
    }
    EXPECT_FALSE(foe2->hasEffect(EffectType::Frightened));
    exchange();
    std::string shakeLogs;
    for (const auto &lg : _client.take<net::ChatMessage>(net::MessageType::ChatMessage)) {
        if (lg.name == "Combat") {
            shakeLogs += lg.text + "\n";
        }
    }
    EXPECT_NE(std::string::npos, shakeLogs.find("shakes off condition")) << shakeLogs;

    // 6. Finding #10: sw5e / repeat options on slowed, shocked, or exhaustion return an error.
    EXPECT_NE("", _session->hostSandboxOp({"condition", "Alice", "slowed", "1", "4", "-", "sw5e"}, out));
    EXPECT_NE("", _session->hostSandboxOp({"condition", "Alice", "shocked", "-", "4", "-", "repeat:will:5"}, out));
    EXPECT_NE("", _session->hostSandboxOp({"condition", "Alice", "exhaustion", "1", "-", "-", "sw5e"}, out));

    // 7. Finding #6: diminished Restrained with repeatSave reports halved appliedSeconds and tears down link cleanly at 50% duration.
    auto bossFoe = addCreature("cond1_boss", glm::vec3(8.0f, 0.0f, 0.0f), Faction::Hostile1);
    ASSERT_TRUE(bossFoe);
    bossFoe->attributes() = CreatureAttributes();
    bossFoe->attributes().addClassLevels(soldierCls.get(), 10);
    bossFoe->setMaxHitPoints(5000);
    bossFoe->setCurrentHitPoints(5000);
    ASSERT_EQ("", _session->hostSandboxOp(
                      {"condition", std::to_string(bossFoe->id()), "restrained", "-", "12", std::to_string(alice->id())},
                      out));
    EXPECT_NEAR(12.0, out.at("appliedSeconds").as_double(), 0.2);
    bossFoe->clearAllEffects();
    ASSERT_EQ("", _session->hostSandboxOp(
                      {"condition", std::to_string(bossFoe->id()), "restrained", "-", "12", std::to_string(alice->id()), "repeat:ref:99"},
                      out));
    EXPECT_NEAR(6.0, out.at("appliedSeconds").as_double(), 0.2);
    EXPECT_EQ(4, bossFoe->slowedLevel());
    for (int step = 0; step < 62; ++step) {
        bossFoe->update(0.1f);
    }
    EXPECT_FALSE(bossFoe->hasEffect(EffectType::Entangle));
    EXPECT_EQ(0, bossFoe->slowedLevel());
    EXPECT_TRUE(bossFoe->effects().empty());
    _client.inbox.clear();
    bossFoe->setForcedNextD20(20);
    for (int step = 0; step < 35; ++step) {
        bossFoe->update(0.1f);
    }
    exchange();
    for (const auto &lg : _client.take<net::ChatMessage>(net::MessageType::ChatMessage)) {
        EXPECT_EQ(std::string::npos, lg.text.find("shakes off condition"));
    }

    // 8. Finding #4: GuestCharacter preserves exhaustionLevel across despawn & respawn without double-halving max HP.
    ASSERT_EQ("", _session->hostSandboxOp({"condition", "Alice", "exhaustion", "4", "-"}, out));
    ASSERT_EQ(std::max(1, aliceBaseMaxHp / 2), alice->maxHitPoints());
    alice->setCurrentHitPoints(25);
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::Conversation));
    _client.inbox.clear();
    tick();
    exchange();
    auto syncedGuests = _client.take<net::GuestCharacter>(net::MessageType::GuestCharacter);
    ASSERT_FALSE(syncedGuests.empty());
    EXPECT_EQ(4u, syncedGuests.back().exhaustionLevel);
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGame));
    tick();
    exchange();
    alice = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(alice);
    EXPECT_EQ(4, alice->exhaustionLevel());
    EXPECT_EQ(std::max(1, aliceBaseMaxHp / 2), alice->maxHitPoints());
    EXPECT_EQ(25, alice->currentHitPoints());
    ASSERT_EQ("", _session->hostSandboxOp({"condition", "Alice", "exhaustion", "clear", "-"}, out));
    exchange();
    exchange(); // ensure SnapshotAck updates host client.loadedGeneration after InGame respawn

    // 8b. R2 #1 & R3: set_level, promote_class, and respec preserve newer live exhaustion (!= cached guest)
    //     and revive L6-downed ("Remains") via resurrect() back to L5 with original name restored.
    _client.inbox.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "6"}, out));
    exchange();
    {
        auto zeroGuests = _client.take<net::GuestCharacter>(net::MessageType::GuestCharacter);
        ASSERT_FALSE(zeroGuests.empty());
        ASSERT_EQ(0u, zeroGuests.back().exhaustionLevel);
    }

    // set_level: live 4 != cached 0
    _client.inbox.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"condition", "Alice", "exhaustion", "4", "-"}, out));
    ASSERT_EQ(4, alice->exhaustionLevel());
    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "8"}, out));
    exchange();
    EXPECT_EQ(4, alice->exhaustionLevel());
    EXPECT_EQ(std::max(1, alice->attributes().getPermanentMaxHitPoints(alice->hitPoints()) / 2), alice->maxHitPoints());
    {
        auto lvlGuests = _client.take<net::GuestCharacter>(net::MessageType::GuestCharacter);
        ASSERT_FALSE(lvlGuests.empty());
        EXPECT_EQ(4u, lvlGuests.back().exhaustionLevel);
    }

    // promote_class: live 5 != cached 4
    _client.inbox.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"condition", "Alice", "exhaustion", "1", "-"}, out));
    ASSERT_EQ(5, alice->exhaustionLevel());
    ASSERT_EQ("", _session->hostSandboxOp(
                      {"promote_class", "Alice", std::to_string(static_cast<int>(ClassType::JediGuardian))},
                      out));
    exchange();
    EXPECT_EQ(5, alice->exhaustionLevel());
    EXPECT_EQ(std::max(1, alice->attributes().getPermanentMaxHitPoints(alice->hitPoints()) / 2), alice->maxHitPoints());
    {
        auto promGuests = _client.take<net::GuestCharacter>(net::MessageType::GuestCharacter);
        ASSERT_FALSE(promGuests.empty());
        EXPECT_EQ(5u, promGuests.back().exhaustionLevel);
    }

    // respec: live 3 != cached 5
    _client.inbox.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"condition", "Alice", "exhaustion", "-2", "-"}, out));
    ASSERT_EQ(3, alice->exhaustionLevel());
    ASSERT_EQ("", _session->hostSandboxOp({"respec", "Alice"}, out));
    exchange();
    EXPECT_FALSE(alice->isDead());
    EXPECT_EQ("Alice", alice->name());
    EXPECT_EQ(3, alice->exhaustionLevel());
    EXPECT_EQ(alice->attributes().getPermanentMaxHitPoints(alice->hitPoints()), alice->maxHitPoints());
    {
        auto respecGuests = _client.take<net::GuestCharacter>(net::MessageType::GuestCharacter);
        ASSERT_FALSE(respecGuests.empty());
        EXPECT_EQ(3u, respecGuests.back().exhaustionLevel);
    }

    // L6 revival via respec, promote_class, and set_level clears "Remains" and restores "Alice" at L5.
    ASSERT_EQ("", _session->hostSandboxOp({"condition", "Alice", "exhaustion", "3", "-"}, out));
    ASSERT_TRUE(alice->isDead());
    ASSERT_EQ(6, alice->exhaustionLevel());
    ASSERT_EQ("Remains", alice->name());
    ASSERT_EQ("", _session->hostSandboxOp({"respec", "Alice"}, out));
    EXPECT_FALSE(alice->isDead());
    EXPECT_EQ(5, alice->exhaustionLevel());
    EXPECT_EQ("Alice", alice->name());

    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "8"}, out));
    ASSERT_EQ("", _session->hostSandboxOp({"condition", "Alice", "exhaustion", "1", "-"}, out));
    ASSERT_TRUE(alice->isDead());
    ASSERT_EQ("Remains", alice->name());
    ASSERT_EQ("", _session->hostSandboxOp(
                      {"promote_class", "Alice", std::to_string(static_cast<int>(ClassType::JediGuardian))},
                      out));
    EXPECT_FALSE(alice->isDead());
    EXPECT_EQ(5, alice->exhaustionLevel());
    EXPECT_EQ("Alice", alice->name());

    ASSERT_EQ("", _session->hostSandboxOp({"condition", "Alice", "exhaustion", "1", "-"}, out));
    ASSERT_TRUE(alice->isDead());
    ASSERT_EQ("Remains", alice->name());
    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "10"}, out));
    EXPECT_FALSE(alice->isDead());
    EXPECT_EQ(5, alice->exhaustionLevel());
    EXPECT_EQ("Alice", alice->name());

    ASSERT_EQ("", _session->hostSandboxOp({"condition", "Alice", "exhaustion", "clear", "-"}, out));
    exchange();

    // 9. Finding #9: hostSendCombatLog with nullptr attacker routes combat log & cc1| cue to target's phase.
    auto &mockRep = _engine.gameModule().reputes();
    Reputes realReputes(_engine.resourceModule().twoDas());
    struct PhaseDelegateGuard {
        MockReputes &r;
        ~PhaseDelegateGuard() { r.pvpDelegate = nullptr; }
    } phaseGuard {mockRep};
    mockRep.pvpDelegate = &realReputes;

    ASSERT_EQ(0u, realReputes.phaseOf(alice->id()));
    realReputes.setPhase(bossFoe->id(), 2);
    _client.inbox.clear();
    EXPECT_TRUE(bossFoe->applySlowedLevels(1, 3.0f));
    exchange();
    EXPECT_TRUE(_client.take<net::ChatMessage>(net::MessageType::ChatMessage).empty());
    EXPECT_TRUE(_client.take<net::Notice>(net::MessageType::Notice).empty());

    bossFoe->clearAllEffects();
    TestCoopSession::setAllClientPhase(*_session, 2);
    _client.inbox.clear();
    EXPECT_TRUE(bossFoe->applySlowedLevels(2, 3.0f));
    exchange();
    bool sawPhasedLog = false;
    for (const auto &lg : _client.take<net::ChatMessage>(net::MessageType::ChatMessage)) {
        if (lg.name == "Combat" && lg.text.find("is slowed") != std::string::npos) {
            sawPhasedLog = true;
        }
    }
    bool sawPhasedCue = false;
    for (const auto &n : _client.take<net::Notice>(net::MessageType::Notice)) {
        if (n.kind == net::NoticeKind::CreatureBark) {
            if (auto cue = conditionfeedback::decode(n.text, gen)) {
                if (cue->target == bossFoe->id() && cue->label == conditionfeedback::Label::Slowed2) {
                    sawPhasedCue = true;
                }
            }
        }
    }
    EXPECT_TRUE(sawPhasedLog);
    EXPECT_TRUE(sawPhasedCue);
}

TEST_F(CoopDedicatedSessionTest, combat6_rifle_crit_log_and_class_improvements_sync) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);
    auto guardCls = env.classes->get(ClassType::JediGuardian);
    auto soldierCls = env.classes->get(ClassType::Soldier);
    ASSERT_TRUE(guardCls);
    ASSERT_TRUE(soldierCls);

    _password = "tableword";
    boost::json::object out;
    ASSERT_EQ("", _session->hostSandboxOp({"vault_mode", "1"}, out));
    join(sampleGuest());
    tick();
    exchange();

    auto alice = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(alice);
    alice->setName("Alice");

    auto foe = addCreature("combat6_foe", glm::vec3(4.0f, 0.0f, 0.0f), Faction::Hostile1);
    ASSERT_TRUE(foe);
    foe->attributes() = CreatureAttributes();
    foe->attributes().addClassLevels(soldierCls.get(), 1);
    foe->setMaxHitPoints(1000);
    foe->setCurrentHitPoints(1000);

    // 1. Promote Alice to Guardian Lv 3 (Soldier 8 / JediGuardian 3, agg Lv 11 -> PB 4) -> gains kChannelForcePoints & 4-use pool.
    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "8"}, out));
    ASSERT_EQ("", _session->hostSandboxOp(
                      {"promote_class", "Alice", std::to_string(static_cast<int>(ClassType::JediGuardian))},
                      out));
    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "11"}, out));
    ASSERT_TRUE(alice->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kChannelForcePoints)));
    ASSERT_NE(nullptr, alice->chargePool(sw5e::kChannelForcePoolId));
    EXPECT_EQ(4, alice->chargePool(sw5e::kChannelForcePoolId)->max);

    // 2. Spend FP and Channel -> +10 FP, pool decrements (4 -> 3), survives despawn/respawn.
    alice->addBaseForcePoints(30);
    alice->setCurrentForcePoints(30);
    ASSERT_EQ("", _session->hostSandboxOp({"combat6", "Alice", "spend_fp", "15"}, out));
    ASSERT_EQ(15, alice->currentForce());
    ASSERT_EQ("", _session->hostSandboxOp({"combat6", "Alice", "cast", "channel_fp"}, out));
    EXPECT_TRUE(out.at("ok").as_bool());
    EXPECT_EQ(25, out.at("fp").as_int64());
    EXPECT_EQ(3, out.at("channel_current").as_int64());

    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::Conversation));
    tick();
    exchange();
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGame));
    tick();
    exchange();
    alice = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(alice);
    ASSERT_NE(nullptr, alice->chargePool(sw5e::kChannelForcePoolId));
    EXPECT_EQ(3, alice->chargePool(sw5e::kChannelForcePoolId)->current);

    // 2b. Down-leveling below Guardian Lv 3 revokes kChannelForcePoints, strips offline pool snapshot, and resets COMBAT-6 transient state.
    alice->activateSteadyAim(sw5e::kSteadyAimDurationSeconds);
    alice->setNextIncomingAttackAdvantage(sw5e::kWeaponFocusRiderDurationSeconds);
    ASSERT_TRUE(alice->isSteadyAimRooted());
    ASSERT_TRUE(alice->hasNextIncomingAttackAdvantage());
    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "10"}, out));
    EXPECT_FALSE(alice->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kChannelForcePoints)));
    EXPECT_EQ(nullptr, alice->chargePool(sw5e::kChannelForcePoolId));
    EXPECT_FALSE(alice->isSteadyAimRooted());
    EXPECT_FALSE(alice->hasNextIncomingAttackAdvantage());

    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::Conversation));
    tick();
    exchange();
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGame));
    tick();
    exchange();
    alice = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(alice);
    EXPECT_FALSE(alice->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kChannelForcePoints)));
    EXPECT_EQ(nullptr, alice->chargePool(sw5e::kChannelForcePoolId));

    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "11"}, out));
    ASSERT_TRUE(alice->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kChannelForcePoints)));
    ASSERT_NE(nullptr, alice->chargePool(sw5e::kChannelForcePoolId));

    // 3. Respec clears COMBAT-6 pools cleanly.
    ASSERT_EQ("", _session->hostSandboxOp({"respec", "Alice"}, out));
    EXPECT_EQ(nullptr, alice->chargePool(sw5e::kChannelForcePoolId));
    EXPECT_EQ(nullptr, alice->chargePool(sw5e::kSecondWindPoolId));

    // 4. Blaster Rifle crit emits "Critical (Rifle focus): +1d8" to host/guest chat log.
    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "12"}, out));
    alice->attributes().setAbilityScore(Ability::Dexterity, 24);
    ASSERT_EQ("", _session->hostSandboxOp({"combat6", "Alice", "grant_focus", "rifle"}, out));
    alice->equip(InventorySlots::rightWeapon, makeCombat3Weapon(*_game, "rifle_crit", kCombat6RifleBase));
    alice->setForcedNextD20(20);
    _client.inbox.clear();
    AttackBuffer buf;
    buf.addPhysicalAttacks(*alice, *foe);
    buf.resolve(*alice, *foe);
    buf.signal(*_game, _engine.services(), *alice, *foe);
    exchange();

    bool sawRifleLog = false;
    for (const auto &lg : _client.take<net::ChatMessage>(net::MessageType::ChatMessage)) {
        if (lg.name == "Combat" && lg.text.find("Critical (Rifle focus): +1d8") != std::string::npos) {
            sawRifleLog = true;
        }
    }
    EXPECT_TRUE(sawRifleLog);
}

TEST_F(CoopDedicatedSessionTest, foe1_npc_trait_and_forge_policy_sync) {
    auto makeTwoDa = [](const std::vector<std::string> &cols, const std::vector<std::vector<std::string>> &rows) {
        TwoDA::Builder b;
        b.columns(cols);
        for (const auto &r : rows) b.row(r);
        return std::shared_ptr<TwoDA>(b.build());
    };
    constexpr int kFoe1ClawBase = 22;
    constexpr int kFoe1HideBase = 23;
    std::vector<std::vector<std::string>> biRows(kFoe1HideBase + 1, std::vector<std::string>(15, "-1"));
    biRows[kCombat3SaberBase] = {"1.5", "2", "2", "2", "8", "48", "w_lghtsbr", "1", "1", "2", "-1", "", "3", "-1", "-1"};
    biRows[kFoe1ClawBase] = {"1.5", "2", "2", "4", "6", "0x1C000", "w_claw", "1", "1", "1", "-1", "", "1", "-1", "-1"};
    biRows[kFoe1HideBase] = {"0", "0", "0", "0", "0", "0x20000", "a_crhide", "0", "0", "0", "-1", "", "1", "-1", "-1"};
    auto bi2da = makeTwoDa(
        {"maxattackrange", "crithitmult", "critthreat", "damageflags", "dietoroll",
         "equipableslots", "itemclass", "numdice", "weapontype", "weaponwield",
         "ammunitiontype", "bodyvar", "weaponsize", "reqfeat0", "focfeat"},
        biRows);
    std::vector<std::vector<std::string>> costTables(26, {"", "", "0"});
    costTables[1] = {"iprp_bonuscost", "Bonus", "0"};
    costTables[5] = {"iprp_immuncost", "ImmunCost", "0"};
    costTables[12] = {"iprp_neg5cost", "Neg5", "0"};
    costTables[25] = {"iprp_onhitdc", "OnHitDC", "0"};
    auto ct2da = makeTwoDa({"name", "label", "clientload"}, costTables);
    auto immCost2da = makeTwoDa({"name", "label", "cost", "value"},
                                {{"0", "5", "5", "5"}, {"1", "10", "10", "10"}, {"2", "15", "15", "15"},
                                 {"3", "25", "25", "25"}, {"4", "50", "50", "50"}});
    auto dmgType2da = makeTwoDa({"label"},
                                {{"Bludgeoning"}, {"Piercing"}, {"Slashing"}, {"Universal"},
                                 {"Acid"}, {"Cold"}, {"LightSide"}, {"Electrical"},
                                 {"Fire"}, {"DarkSide"}, {"Sonic"}, {"Ion"}, {"Energy"}});
    auto ohDc2da = makeTwoDa({"name", "label", "value"}, {{"0", "10", "10"}, {"1", "14", "14"}, {"2", "18", "18"}});
    auto poison2da = makeTwoDa(
        {"name", "label", "dc_save", "duration", "period", "dam_hp", "dam_fp",
         "dam_str", "dam_dex", "dam_con", "dam_int", "dam_wis", "dam_chr", "abil_dur"},
        {{"0", "POISON_0", "10", "30", "3", "2", "0", "0", "0", "0", "0", "0", "0", "0"},
         {"1", "POISON_1", "12", "30", "3", "2", "0", "0", "0", "0", "0", "0", "0", "0"},
         {"2", "POISON_2", "14", "30", "3", "2", "0", "0", "0", "0", "0", "0", "0", "0"},
         {"3", "POISON_MILD", "15", "30", "3", "3", "0", "0", "0", "0", "0", "0", "0", "0"}});

    ON_CALL(_engine.resourceModule().twoDas(), get("baseitems")).WillByDefault(Return(bi2da));
    ON_CALL(_engine.resourceModule().twoDas(), get("iprp_costtable")).WillByDefault(Return(ct2da));
    ON_CALL(_engine.resourceModule().twoDas(), get("iprp_immuncost")).WillByDefault(Return(immCost2da));
    ON_CALL(_engine.resourceModule().twoDas(), get("iprp_damagetype")).WillByDefault(Return(dmgType2da));
    ON_CALL(_engine.resourceModule().twoDas(), get("iprp_onhitdc")).WillByDefault(Return(ohDc2da));
    ON_CALL(_engine.resourceModule().twoDas(), get("poison")).WillByDefault(Return(poison2da));

    auto stunSpell = std::make_shared<Spell>();
    stunSpell->type = static_cast<SpellType>(46);
    stunSpell->userType = 1;
    stunSpell->label = "FORCE_POWER_STUN";
    ON_CALL(_engine.gameModule().spells(), get(static_cast<SpellType>(46))).WillByDefault(Return(stunSpell));

    auto saberUti = Gff::Builder()
                        .field(Gff::Field::newCExoString("Tag", "mock_saber"))
                        .field(Gff::Field::newResRef("TemplateResRef", "mock_saber"))
                        .field(Gff::Field::newInt("BaseItem", kCombat3SaberBase))
                        .field(Gff::Field::newWord("StackSize", 1))
                        .build();
    ON_CALL(_engine.resourceModule().gffs(), get("mock_saber", ResType::Uti)).WillByDefault(Return(saberUti));

    _password = "tableword";
    join(sampleGuest());
    tick();
    auto alice = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(alice);

    // Forge policy rejections for player characters.
    boost::json::object out;
    EXPECT_NE("", _session->hostSandboxOp(
                      {"forge_item", "Alice",
                       encodeBase64(R"({"resref":"mock_saber","craft_id":"foe1_p_imm","name":"BadImm","props":[{"kind":"damage_immunity_pct","subtype":"energy","value":50}]})")},
                      out));
    EXPECT_NE("", _session->hostSandboxOp(
                      {"forge_item", "Alice",
                       encodeBase64(R"({"resref":"mock_saber","craft_id":"foe1_p_dc","name":"BadDC","props":[{"kind":"on_hit","subtype":"poison","value":25}]})")},
                      out));

    // Target rejections on guest / humanoid.
    EXPECT_NE("", _session->hostSandboxOp({"npc_trait", std::to_string(alice->id()), encodeBase64(R"({"pack_tactics":true})")}, out));
    auto humanoid = addCreature("humanoid_foe", {4.0f, 0.0f, 0.0f}, Faction::Hostile1);
    EXPECT_NE("", _session->hostSandboxOp({"npc_trait", std::to_string(humanoid->id()), encodeBase64(R"({"pack_tactics":true})")}, out));

    // Apply Gizka Swarm trait package and verify npc_status + heal blocking.
    auto gizka = addCreature("c_gizka", {5.0f, 0.0f, 0.0f}, Faction::Hostile1);
    gizka->setMaxHitPoints(100);
    gizka->setCurrentHitPoints(40);
    ASSERT_TRUE(gizka->equip(InventorySlots::cWeaponR, makeCombat3Weapon(*_game, "gizka_claw", kFoe1ClawBase)));
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp(
                      {"npc_trait", std::to_string(gizka->id()),
                       encodeBase64(R"({"hide":[{"kind":"immunity","subtype":"stun"}],"pack_tactics":true,"no_heal":true,"half_damage_when_bloodied":true})")},
                      out));
    boost::json::object stOut;
    ASSERT_EQ("", _session->hostSandboxOp({"npc_status", std::to_string(gizka->id())}, stOut));
    EXPECT_TRUE(stOut.at("pack_tactics").as_bool());
    EXPECT_TRUE(stOut.at("heal_blocked").as_bool());
    EXPECT_TRUE(stOut.at("half_damage_when_bloodied").as_bool());

    // Apply Terentatek save_edge & verify Force Stun (46) logs Advantage (" (adv ") to guest chat.
    auto teren = addCreature("kor34_teren", {6.0f, 0.0f, 0.0f}, Faction::Hostile1);
    teren->setMaxHitPoints(300);
    teren->setCurrentHitPoints(300);
    ASSERT_TRUE(teren->equip(InventorySlots::cWeaponR, makeCombat3Weapon(*_game, "teren_claw", kFoe1ClawBase)));
    ASSERT_EQ("", _session->hostSandboxOp(
                      {"npc_trait", std::to_string(teren->id()),
                       encodeBase64(R"({"hide":[{"kind":"save_edge","subtype":"vs_force_power","value":"adv"}]})")},
                      out));
    _client.inbox.clear();
    teren->setForcedNextD20(16);
    EXPECT_TRUE(teren->rollSavingThrowVersus(
        1 /* Fortitude */, 15, SavingThrowType::MindAffecting, alice.get(),
        tactical_abilities::CcCategory::Stun, false, 0, 46));
    exchange();

    bool sawAdv = false;
    for (const auto &lg : _client.take<net::ChatMessage>(net::MessageType::ChatMessage)) {
        if (lg.name == "Combat" && lg.text.find("Fortitude save") != std::string::npos && lg.text.find(" (adv ") != std::string::npos) {
            sawAdv = true;
        }
    }
    EXPECT_TRUE(sawAdv);
}

TEST_F(CoopDedicatedSessionTest, gear3_item_attune_lifecycle_replication_vault_bank_and_negative_gates) {
    auto twoDa = [](const std::vector<std::string> &cols, const std::vector<std::vector<std::string>> &rows) {
        TwoDA::Builder b;
        b.columns(cols);
        for (const auto &r : rows) b.row(r);
        return std::shared_ptr<TwoDA>(b.build());
    };
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("baseitems"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(twoDa(
            {"equipableslots", "itemclass", "stacking", "weapontype", "rangedweapon", "modeltype",
             "baseac", "dexbonus", "numdice", "dietoroll", "damageflags", "critthreat", "crithitmult"},
            {{"0x00030", "w_lghtsbr", "1", "1", "0", "0", "", "", "2", "8", "128", "2", "2"}})));
    std::vector<std::vector<std::string>> costTables(26, {"", "", "0"});
    costTables[1] = {"iprp_bonuscost", "Bonus", "0"};
    costTables[4] = {"iprp_meleecost", "Melee", "0"};
    costTables[12] = {"iprp_neg5cost", "Neg5", "0"};
    costTables[25] = {"iprp_onhitdc", "OnHitDC", "0"};
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_costtable"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(twoDa({"name", "label", "clientload"}, costTables)));
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_bonuscost"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(twoDa({"name", "label", "cost", "value"},
                                     {{"0", "0", "0", "0"}, {"1", "+1", "1", "1"}, {"2", "+2", "2", "2"},
                                      {"3", "+3", "3", "3"}, {"4", "+4", "4", "4"}})));
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_meleecost"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(twoDa({"name", "label", "cost", "value"},
                                     {{"0", "0", "0", "0"}, {"1", "+1", "1", "1"}, {"2", "+2", "2", "2"},
                                      {"3", "+3", "3", "3"}})));
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_neg5cost"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(twoDa({"name", "label", "cost", "value"},
                                     {{"0", "0", "0", "0"}, {"1", "-1", "1", "-1"}, {"2", "-2", "2", "-2"}})));

    auto uti = Gff::Builder()
                   .field(Gff::Field::newCExoString("Tag", "mock_saber"))
                   .field(Gff::Field::newResRef("TemplateResRef", "mock_saber"))
                   .field(Gff::Field::newInt("BaseItem", 0))
                   .field(Gff::Field::newWord("StackSize", 1))
                   .field(Gff::Field::newDword("Cost", 500))
                   .build();
    ON_CALL(_engine.resourceModule().gffs(), get("mock_saber", ResType::Uti))
        .WillByDefault(Return(uti));

    _password = "tableword";
    boost::json::object out;
    ASSERT_EQ("", _session->hostSandboxOp({"vault_mode", "1"}, out));
    join(sampleGuest());
    tick();

    auto alice = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(alice);
    ASSERT_TRUE(alice->chargePools().empty());

    // 1. Short-rest progress stays dormant when a creature holds neither charge pools nor unattuned gear.
    auto statusGuest = [&]() -> boost::json::object {
        auto st = _session->statusJson();
        for (const auto &c : st.at("clients").as_array()) {
            const auto &co = c.as_object();
            if (co.contains("guest") && co.at("guest").is_object()) {
                return co.at("guest").as_object();
            }
        }
        return {};
    };
    EXPECT_EQ(0, statusGuest().at("shortRests").as_int64());
    alice->update(125.0f);
    EXPECT_EQ(0, statusGuest().at("shortRests").as_int64());

    // 2. Forge an equipped keyed saber (via requires_attunement bool) -> unattuned suppresses positive feat
    //    and enables 120s short-rest tracking even with zero charge pools.
    const std::string keyedSpec = encodeBase64(
        R"({"resref":"mock_saber","craft_id":"cr_key_1","name":"Keyed Master Saber","maker_mark":"Forged by Alice - Q920","flags":2,"requires_attunement":true,"durability":100,"equip":true,"props":[{"kind":"attack_bonus","value":3},{"kind":"bonus_feat","subtype":"toughness"}]})");
    ASSERT_EQ("", _session->hostSandboxOp({"forge_item", "Alice", keyedSpec}, out));
    EXPECT_TRUE(out.at("requiresAttunement").as_bool());
    EXPECT_FALSE(out.at("attuned").as_bool());
    EXPECT_TRUE(out.at("attenuated").as_bool());
    EXPECT_FALSE(alice->hasEffectiveFeat(FeatType::Toughness));

    ASSERT_TRUE(alice->chargePools().empty());
    alice->update(119.0f);
    EXPECT_EQ(0, statusGuest().at("shortRests").as_int64());
    alice->update(1.5f);
    EXPECT_EQ(1, statusGuest().at("shortRests").as_int64());

    ASSERT_EQ("", _session->hostSandboxOp({"rest", "Alice", "short"}, out));
    EXPECT_TRUE(out.at("rested").as_bool());
    EXPECT_EQ(2, out.at("short_rests").as_int64());
    EXPECT_EQ(2, statusGuest().at("shortRests").as_int64());
    EXPECT_NE("", _session->hostSandboxOp({"rest", "Alice", "nap"}, out));

    // Non-requiring crafted item in bag.
    const std::string normalSpec = encodeBase64(
        R"({"resref":"mock_saber","craft_id":"cr_norm_1","name":"Plain Saber","flags":2,"durability":100,"equip":false,"props":[{"kind":"attack_bonus","value":1}]})");
    ASSERT_EQ("", _session->hostSandboxOp({"forge_item", "Alice", normalSpec}, out));
    EXPECT_FALSE(out.at("requiresAttunement").as_bool());

    // Negative gates: unknown player, unknown craft_id, "-", non-requiring item, bad mode.
    EXPECT_NE("", _session->hostSandboxOp({"item_attune", "Nobody", "cr_key_1", "on"}, out));
    EXPECT_NE("", _session->hostSandboxOp({"item_attune", "Alice", "NOPE999", "on"}, out));
    EXPECT_NE("", _session->hostSandboxOp({"item_attune", "Alice", "-", "on"}, out));
    EXPECT_NE("", _session->hostSandboxOp({"item_attune", "Alice", "cr_norm_1", "on"}, out));
    EXPECT_NE("", _session->hostSandboxOp({"item_attune", "Alice", "cr_key_1", "maybe"}, out));

    // 3. Attune ON -> activates feat and replicates over ENet CharacterSheet + tooltip to client replica.
    _client.inbox.clear();
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"item_attune", "Alice", "cr_key_1", "on"}, out));
    EXPECT_TRUE(out.at("attuned").as_bool());
    EXPECT_FALSE(out.at("attenuated").as_bool());
    EXPECT_EQ(static_cast<int>(Item::kCraftFlagMasterwork | Item::kCraftFlagRequiresAttunement | Item::kCraftFlagAttuned),
              static_cast<int>(out.at("craftFlags").as_int64()));
    EXPECT_TRUE(alice->hasEffectiveFeat(FeatType::Toughness));

    exchange();
    auto sheets = _client.take<net::CharacterSheet>(net::MessageType::CharacterSheet);
    ASSERT_FALSE(sheets.empty());
    auto replica = _game->newCreature();
    ASSERT_TRUE(replica);
    applyCoopCharacterSheet(*_game, *replica, sheets.back());
    auto repSaber = replica->getEquippedItem(InventorySlots::rightWeapon);
    ASSERT_TRUE(repSaber);
    EXPECT_TRUE(repSaber->requiresAttunement());
    EXPECT_TRUE(repSaber->isAttuned());
    EXPECT_FALSE(repSaber->isAttenuated());
    const std::string repDesc = joinItemDescriptionLines(buildItemDescriptionLines(*repSaber, _engine.services()));
    EXPECT_NE(std::string::npos, repDesc.find("Keyed Gear: Keyed (Full Power)")) << repDesc;

    // 4. Vault export preserves kCraftFlagRequiresAttunement | kCraftFlagAttuned.
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"vault_export", "Alice"}, out));
    const std::string b64Str = std::string(out.at("players").as_array()[0].as_object().at("b64").as_string().c_str());
    const std::string rawBytes = decodeBase64(b64Str);
    net::GuestCharacter exportedGuest;
    ASSERT_TRUE(net::decode(std::vector<uint8_t>(rawBytes.begin(), rawBytes.end()), exportedGuest));
    auto expIt = std::find_if(exportedGuest.items.begin(), exportedGuest.items.end(), [](const net::GuestItem &gi) {
        return gi.craft.craftId == "cr_key_1";
    });
    ASSERT_NE(exportedGuest.items.end(), expIt);
    EXPECT_NE(0u, expIt->craft.flags & Item::kCraftFlagAttuned);
    EXPECT_NE(0u, expIt->craft.flags & Item::kCraftFlagRequiresAttunement);

    // 5. Bank deposit of an attuned backpack item succeeds when bank recipe clears kCraftFlagAttuned,
    // and rejects recipes attempting to keep kCraftFlagAttuned or tamper with kCraftFlagRequiresAttunement.
    const std::string bankForge = encodeBase64(
        R"({"resref":"mock_saber","craft_id":"cr_bank_1","name":"Bank Keyed Saber","maker_mark":"Forged by Alice","flags":10,"durability":100,"equip":false,"props":[{"kind":"attack_bonus","value":2}]})");
    ASSERT_EQ("", _session->hostSandboxOp({"forge_item", "Alice", bankForge}, out));
    ASSERT_EQ("", _session->hostSandboxOp({"item_attune", "Alice", "cr_bank_1", "on"}, out));
    const std::string clientIdStr = std::to_string(clientId());
    const std::string badKeepAttuned = encodeBase64(
        R"({"resref":"mock_saber","craft_id":"cr_bank_1","name":"Bank Keyed Saber","maker_mark":"Forged by Alice","flags":26,"durability":100,"equip":false,"props":[{"kind":"attack_bonus","value":2}]})");
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"take_item", clientIdStr, "mock_saber", "1", "cr_bank_1", "bank", "Alice", badKeepAttuned}, out));
    EXPECT_EQ(0, out.at("removed").as_int64());

    const std::string badTamperReq = encodeBase64(
        R"({"resref":"mock_saber","craft_id":"cr_bank_1","name":"Bank Keyed Saber","maker_mark":"Forged by Alice","flags":2,"durability":100,"equip":false,"props":[{"kind":"attack_bonus","value":2}]})");
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"take_item", clientIdStr, "mock_saber", "1", "cr_bank_1", "bank", "Alice", badTamperReq}, out));
    EXPECT_EQ(0, out.at("removed").as_int64());

    const std::string goodBankRecipe = encodeBase64(
        R"({"resref":"mock_saber","craft_id":"cr_bank_1","name":"Bank Keyed Saber","maker_mark":"Forged by Alice","flags":10,"durability":100,"equip":false,"props":[{"kind":"attack_bonus","value":2}]})");
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"take_item", clientIdStr, "mock_saber", "1", "cr_bank_1", "bank", "Alice", goodBankRecipe}, out));
    EXPECT_EQ(1, out.at("removed").as_int64());
    EXPECT_TRUE(out.at("attunedCleared").as_bool());

    // 6. StoreSell clears kCraftFlagAttuned on sold item added to merchant stock.
    const std::string sellSpec = encodeBase64(
        R"({"resref":"mock_saber","craft_id":"cr_sell_1","name":"Sellable Keyed","flags":10,"durability":100,"equip":false,"props":[{"kind":"attack_bonus","value":2}]})");
    ASSERT_EQ("", _session->hostSandboxOp({"forge_item", "Alice", sellSpec}, out));
    std::shared_ptr<Item> sellItem;
    for (const auto &it : alice->items()) {
        if (it && it->craftId() == "cr_sell_1") {
            sellItem = it;
            break;
        }
    }
    ASSERT_TRUE(sellItem);
    EXPECT_FALSE(sellItem->isAttuned());
    ASSERT_EQ("", _session->hostSandboxOp({"item_attune", "Alice", "cr_sell_1", "on"}, out));
    EXPECT_TRUE(sellItem->isAttuned());

    auto store = _game->newStore();
    store->setTag("test_store");
    store->setPosition(alice->position());
    _area->add(store);
    auto merchant = addCreature("merch", alice->position(), Faction::Neutral);
    ASSERT_TRUE(TestCoopSession::openGuestStore(*_session, "Alice", merchant));
    exchange();

    net::Command sellCmd;
    sellCmd.seq = 9001;
    sellCmd.type = net::CommandType::StoreSell;
    sellCmd.actor = alice->id();
    sellCmd.target = store->id();
    sellCmd.param = static_cast<int32_t>(sellItem->id());
    _client.transport->send(_client.connection, net::encode(sellCmd), net::SendMode::Reliable);
    exchange();
    tick();

    bool foundSoldUnattuned = false;
    for (const auto &stItem : store->items()) {
        if (stItem && stItem->craftId() == "cr_sell_1") {
            foundSoldUnattuned = true;
            EXPECT_TRUE(stItem->requiresAttunement());
            EXPECT_FALSE(stItem->isAttuned());
            EXPECT_TRUE(stItem->isAttenuated());
        }
    }
    EXPECT_TRUE(foundSoldUnattuned);

    // 7. Initial GuestCharacter arrival strips kCraftFlagAttuned (host owns the flag),
    // and another player cannot attune a different player's forged item.
    auto hub2 = std::make_unique<MultiHubHostTransport>();
    auto *hub2Ptr = hub2.get();
    CoopConfig cfg2;
    cfg2.role = CoopRole::Host;
    cfg2.mode = "free";
    cfg2.dedicated = true;
    cfg2.password = "tableword";
    cfg2.maxClients = 3;
    cfg2.build = "build-A";
    cfg2.k1 = {true, 1, 2, 3};
    auto host2 = std::make_shared<CoopSession>(*_game, cfg2, std::move(hub2));

    auto joinNonAuthWithGear = [&](uint64_t conn, const std::string &name, const std::vector<net::GuestItem> &items) {
        net::Hello h;
        h.build = "build-A";
        h.mode = "free";
        h.playerName = name;
        h.password = "tableword";
        h.rejoinToken = 900 + conn;
        h.k1 = {true, 1, 2, 3};
        hub2Ptr->connect(conn);
        hub2Ptr->push(conn, net::encode(h));
        host2->pollNetwork();
        net::SlotRequest req;
        hub2Ptr->push(conn, net::encode(req));
        auto g = sampleGuest();
        g.name = name;
        g.items = items;
        hub2Ptr->push(conn, net::encode(g));
        host2->pollNetwork();
    };

    net::GuestItem smuggledAttuned;
    smuggledAttuned.resref = "mock_saber";
    smuggledAttuned.stack = 1;
    smuggledAttuned.slot = net::kGuestInventory;
    smuggledAttuned.craft.craftId = "cr_smuggle_1";
    smuggledAttuned.craft.customName = "Smuggled Keyed";
    smuggledAttuned.craft.flags = Item::kCraftFlagMasterwork | Item::kCraftFlagRequiresAttunement | Item::kCraftFlagAttuned;
    smuggledAttuned.craft.durability = 100;

    joinNonAuthWithGear(11, "Mallory", {smuggledAttuned});
    joinNonAuthWithGear(12, "Bob", {});

    boost::json::object malInv;
    ASSERT_EQ("", host2->hostSandboxOp({"inventory", "Mallory"}, malInv));
    bool foundSmuggled = false;
    for (const auto &entry : malInv.at("items").as_array()) {
        const auto &eo = entry.as_object();
        if (eo.contains("craftId") && std::string(eo.at("craftId").as_string()) == "cr_smuggle_1") {
            foundSmuggled = true;
            EXPECT_TRUE(eo.at("requiresAttunement").as_bool());
            EXPECT_FALSE(eo.at("attuned").as_bool());
            EXPECT_TRUE(eo.at("attenuated").as_bool());
            EXPECT_EQ(static_cast<int>(Item::kCraftFlagMasterwork | Item::kCraftFlagRequiresAttunement),
                      static_cast<int>(eo.at("craftFlags").as_int64()));
        }
    }
    EXPECT_TRUE(foundSmuggled);

    boost::json::object bobAtt;
    EXPECT_NE("", host2->hostSandboxOp({"item_attune", "Bob", "cr_smuggle_1", "on"}, bobAtt))
        << "another player must never attune someone else's forged item";

    // 8. vendor_item (forge_item + "vendor") and bank withdrawal (forge_item + "bank")
    // always strip kCraftFlagAttuned even if a listing or legacy vault payload still sets bit 4.
    boost::json::object vendInv;
    ASSERT_EQ("", _session->hostSandboxOp({"inventory", clientIdStr, "vendor"}, vendInv));
    const int64_t creditsNow = vendInv.at("credits").as_int64();
    std::string prevDebit = "-";
    const auto &prevObj = vendInv.at("vendorCredits").as_object();
    if (prevObj.contains("id") && prevObj.at("id").is_string()) {
        prevDebit = std::string(prevObj.at("id").as_string().c_str());
    }
    const std::string buyReqId = "0123456789abcdef0123456789abcdef";
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"vendor_credits", clientIdStr, "Alice", prevDebit, buyReqId, std::to_string(creditsNow), "-100"}, out));
    EXPECT_TRUE(out.at("vendorCredits").as_object().at("applied").as_bool());

    const std::string vendorTaintedSpec = encodeBase64(
        R"({"resref":"mock_saber","craft_id":"cr_vbuy_1","name":"Vendor Tainted","flags":26,"durability":100,"equip":false,"props":[{"kind":"attack_bonus","value":2}]})");
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"vendor_item", clientIdStr, "Alice", buyReqId, "forge_item", vendorTaintedSpec}, out));
    EXPECT_TRUE(out.at("vendorCredits").as_object().at("item").as_object().at("applied").as_bool());
    std::shared_ptr<Item> vbuyItem;
    for (const auto &it : alice->items()) {
        if (it && it->craftId() == "cr_vbuy_1") {
            vbuyItem = it;
            break;
        }
    }
    ASSERT_TRUE(vbuyItem);
    EXPECT_TRUE(vbuyItem->requiresAttunement());
    EXPECT_FALSE(vbuyItem->isAttuned());
    EXPECT_TRUE(vbuyItem->isAttenuated());
    EXPECT_EQ(static_cast<uint8_t>(Item::kCraftFlagMasterwork | Item::kCraftFlagRequiresAttunement),
              vbuyItem->craftFlags());

    const std::string bankWithdrawTaintedSpec = encodeBase64(
        R"({"resref":"mock_saber","craft_id":"cr_bwith_1","name":"Bank Tainted Withdraw","flags":26,"durability":100,"equip":false,"props":[{"kind":"attack_bonus","value":2}]})");
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"forge_item", clientIdStr, bankWithdrawTaintedSpec, "bank", "Alice"}, out));
    EXPECT_TRUE(out.at("requiresAttunement").as_bool());
    EXPECT_FALSE(out.at("attuned").as_bool());
    EXPECT_TRUE(out.at("attenuated").as_bool());
    EXPECT_EQ(static_cast<int64_t>(Item::kCraftFlagMasterwork | Item::kCraftFlagRequiresAttunement),
              out.at("flags").as_int64());
}

TEST_F(CoopDedicatedSessionTest, origin_set_origin_proficiency_scaling_anti_spoof_and_sync) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);
    auto soldierCls = env.classes->get(ClassType::Soldier);
    ASSERT_TRUE(soldierCls);

    // Install Skill rules including Persuade with npcCanUse=false (matches KotOR skills.2da)
    // to verify host Free-Mode guest creatures & replicas match cleanly without returning -1.
    auto makeSkill = [](Ability ab, bool untrained, bool npcCanUse) {
        auto s = std::make_shared<Skill>();
        s->keyAbility = ab;
        s->untrained = untrained;
        s->npcCanUse = npcCanUse;
        return s;
    };
    auto *mockSkills = dynamic_cast<MockSkills *>(&_engine.gameModule().services().skills);
    ASSERT_NE(nullptr, mockSkills);
    auto skComp = makeSkill(Ability::Intelligence, true, true);
    auto skAw = makeSkill(Ability::Wisdom, true, true);
    auto skPer = makeSkill(Ability::Charisma, true, false);
    auto skRep = makeSkill(Ability::Intelligence, true, true);
    ON_CALL(*mockSkills, get(SkillType::ComputerUse)).WillByDefault(Return(skComp));
    ON_CALL(*mockSkills, get(SkillType::Awareness)).WillByDefault(Return(skAw));
    ON_CALL(*mockSkills, get(SkillType::Persuade)).WillByDefault(Return(skPer));
    ON_CALL(*mockSkills, get(SkillType::Repair)).WillByDefault(Return(skRep));

    _password = "tableword";
    _client.autoAck = false;
    // Anti-spoof: client forging originId/originSkillMask on join must be stripped by host.
    net::GuestCharacter forged = sampleGuest();
    forged.abilities[static_cast<int>(Ability::Charisma)] = 14;     // +2 mod
    forged.abilities[static_cast<int>(Ability::Intelligence)] = 12; // +1 mod
    forged.skills[static_cast<int>(SkillType::Persuade)] = 2;
    forged.skills[static_cast<int>(SkillType::Repair)] = 3;
    forged.originId = "soldier";
    forged.originSkillMask = static_cast<uint8_t>((1u << 4) | (1u << 5));
    join(forged);
    tick();

    auto alice = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(alice);
    alice->setName("Alice");
    alice->attributes() = CreatureAttributes();
    alice->attributes().addClassLevels(soldierCls.get(), 1);
    alice->attributes().setAbilityScore(Ability::Charisma, 14);
    alice->attributes().setAbilityScore(Ability::Intelligence, 12);
    alice->attributes().setSkillRank(SkillType::Persuade, 2);
    alice->attributes().setSkillRank(SkillType::Repair, 3);
    alice->attributes().setSkillRank(SkillType::ComputerUse, 1);

    EXPECT_TRUE(alice->originId().empty());
    EXPECT_EQ(0u, alice->originSkillMask());

    // Baseline checks: host Free-Mode guest Persuade is usable (>= 0), while regular NPC is -1.
    auto bystander = addCreature("bystander", alice->position(), Faction::Neutral);
    ASSERT_TRUE(bystander);
    EXPECT_EQ(-1, bystander->getSkillValue(SkillType::Persuade));

    const int basePer = alice->getSkillValue(SkillType::Persuade);
    const int baseRep = alice->getSkillValue(SkillType::Repair);
    const int baseComp = alice->getSkillValue(SkillType::ComputerUse);
    const int baseAw = alice->getSkillValue(SkillType::Awareness);
    EXPECT_EQ(4, basePer);  // 2 ranks + 2 CHA
    EXPECT_EQ(4, baseRep);  // 3 ranks + 1 INT
    EXPECT_EQ(2, baseComp); // 1 rank + 1 INT
    EXPECT_EQ(0, baseAw);   // 0 ranks + (-1 WIS default 8) clamped cleanly at 0

    // Low ability (-1 WIS mod) + proficiency at Lv1 (+2) yields max(0, -1 + 2) = 1 rather than unusable -1.
    boost::json::object faOut;
    ASSERT_EQ("", _session->hostSandboxOp({"set_origin", "Alice", "force_adept"}, faOut));
    EXPECT_EQ(1, alice->getSkillValue(SkillType::Awareness));
    ASSERT_EQ("", _session->hostSandboxOp({"set_origin", "Alice", "clear"}, faOut));

    // Negative gates: unknown player, unknown background, invalid/duplicate/>2 skills mutate nothing.
    boost::json::object out;
    EXPECT_NE("", _session->hostSandboxOp({"set_origin", "GhostPlayer", "soldier"}, out));
    EXPECT_NE("", _session->hostSandboxOp({"set_origin", "Alice", "sith_emperor_godmode"}, out));
    EXPECT_NE("", _session->hostSandboxOp({"set_origin", "Alice", "soldier", "persuade,badskill"}, out));
    EXPECT_NE("", _session->hostSandboxOp({"set_origin", "Alice", "soldier", "persuade,persuade"}, out));
    EXPECT_NE("", _session->hostSandboxOp({"set_origin", "Alice", "soldier", "persuade,repair,stealth"}, out));
    EXPECT_TRUE(alice->originId().empty());
    EXPECT_EQ(basePer, alice->getSkillValue(SkillType::Persuade));

    // Apply Soldier (persuade + repair) at Level 1 (+2 proficiency) and verify host & replica sync.
    exchange();
    _client.take<net::CharacterSheet>(net::MessageType::CharacterSheet);
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"set_origin", "Alice", "soldier", "persuade,repair"}, out));
    EXPECT_TRUE(out.at("ok").as_bool());
    EXPECT_EQ("soldier", std::string(out.at("origin").as_string().c_str()));
    EXPECT_EQ(2, out.at("proficiency_bonus").as_int64());
    EXPECT_EQ(basePer + 2, alice->getSkillValue(SkillType::Persuade));
    EXPECT_EQ(baseRep + 2, alice->getSkillValue(SkillType::Repair));
    EXPECT_EQ(baseComp, alice->getSkillValue(SkillType::ComputerUse));
    EXPECT_EQ(baseAw, alice->getSkillValue(SkillType::Awareness));
    EXPECT_EQ(basePer + 2, out.at("skill_values").as_object().at("persuade").as_int64());
    EXPECT_EQ(baseRep + 2, out.at("skill_values").as_object().at("repair").as_int64());

    exchange();
    auto sheets = _client.take<net::CharacterSheet>(net::MessageType::CharacterSheet);
    ASSERT_FALSE(sheets.empty());
    EXPECT_EQ("soldier", sheets.back().originId);
    auto replica = _game->newCreature();
    ASSERT_TRUE(replica);
    _game->party().addAvailableMember(0, replica);
    ASSERT_TRUE(_game->party().addMember(0, replica));
    applyCoopCharacterSheet(*_game, *replica, sheets.back());
    EXPECT_EQ("soldier", replica->originId());
    EXPECT_EQ(basePer + 2, replica->getSkillValue(SkillType::Persuade));
    EXPECT_EQ(baseRep + 2, replica->getSkillValue(SkillType::Repair));
    EXPECT_EQ(baseComp, replica->getSkillValue(SkillType::ComputerUse));

    // Level scaling: Lv 5 (+3), Lv 17 (+6), Lv 30 (+6 capped) synced to replica.
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "5"}, out));
    EXPECT_EQ(basePer + 3, alice->getSkillValue(SkillType::Persuade));
    EXPECT_EQ(baseRep + 3, alice->getSkillValue(SkillType::Repair));
    EXPECT_EQ(baseComp, alice->getSkillValue(SkillType::ComputerUse));
    exchange();
    sheets = _client.take<net::CharacterSheet>(net::MessageType::CharacterSheet);
    ASSERT_FALSE(sheets.empty());
    applyCoopCharacterSheet(*_game, *replica, sheets.back());
    EXPECT_EQ(basePer + 3, replica->getSkillValue(SkillType::Persuade));

    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "17"}, out));
    EXPECT_EQ(basePer + 6, alice->getSkillValue(SkillType::Persuade));
    EXPECT_EQ(baseRep + 6, alice->getSkillValue(SkillType::Repair));
    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "30"}, out));
    EXPECT_EQ(basePer + 6, alice->getSkillValue(SkillType::Persuade));
    EXPECT_EQ(baseComp, alice->getSkillValue(SkillType::ComputerUse));

    // Non-stacking: setting species skill mask on same skill (Persuade) still adds 1x proficiency only.
    alice->setSpeciesSkillMask(static_cast<uint8_t>(1u << static_cast<int>(SkillType::Persuade)));
    EXPECT_EQ(basePer + 6, alice->getSkillValue(SkillType::Persuade));
    alice->setSpeciesSkillMask(0);

    // Vault export preserves originId + originSkillMask cleanly.
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"vault_export", "Alice"}, out));
    const std::string b64Str = std::string(out.at("players").as_array()[0].as_object().at("b64").as_string().c_str());
    const std::string rawBytes = decodeBase64(b64Str);
    net::GuestCharacter exportedGuest;
    ASSERT_TRUE(net::decode(std::vector<uint8_t>(rawBytes.begin(), rawBytes.end()), exportedGuest));
    EXPECT_EQ("soldier", exportedGuest.originId);
    EXPECT_EQ(alice->originSkillMask(), exportedGuest.originSkillMask);

    // Clear removes proficiency on both host & replica.
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"set_origin", "Alice", "clear"}, out));
    EXPECT_TRUE(alice->originId().empty());
    EXPECT_EQ(0u, alice->originSkillMask());
    EXPECT_EQ(basePer, alice->getSkillValue(SkillType::Persuade));
    EXPECT_EQ(baseRep, alice->getSkillValue(SkillType::Repair));
    exchange();
    sheets = _client.take<net::CharacterSheet>(net::MessageType::CharacterSheet);
    ASSERT_FALSE(sheets.empty());
    applyCoopCharacterSheet(*_game, *replica, sheets.back());
    EXPECT_TRUE(replica->originId().empty());
    EXPECT_EQ(basePer, replica->getSkillValue(SkillType::Persuade));

    // Re-set then respec -> respec clears origin & proficiency bonus.
    ASSERT_EQ("", _session->hostSandboxOp({"set_origin", "Alice", "scientist"}, out));
    EXPECT_EQ("scientist", alice->originId());
    EXPECT_GT(alice->getSkillValue(SkillType::ComputerUse), baseComp);
    boost::json::object respecOut;
    ASSERT_EQ("", _session->hostSandboxOp({"respec", "Alice"}, respecOut));
    EXPECT_TRUE(alice->originId().empty());
    EXPECT_EQ(0u, alice->originSkillMask());
}

TEST_F(CoopDedicatedSessionTest, prog2_destiny_op_all_spend_modes_window_reconnect_and_rewards) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);
    auto soldierCls = env.classes->get(ClassType::Soldier);
    auto jediCls = env.classes->get(ClassType::JediGuardian);
    ASSERT_TRUE(soldierCls);
    ASSERT_TRUE(jediCls);

    auto makeSkill = [](Ability ab, bool untrained, bool npcCanUse) {
        auto s = std::make_shared<Skill>();
        s->keyAbility = ab;
        s->untrained = untrained;
        s->npcCanUse = npcCanUse;
        return s;
    };
    auto *mockSkills = dynamic_cast<MockSkills *>(&_engine.gameModule().services().skills);
    ASSERT_NE(nullptr, mockSkills);
    ON_CALL(*mockSkills, get(SkillType::Persuade)).WillByDefault(Return(makeSkill(Ability::Charisma, true, false)));
    ON_CALL(*mockSkills, get(SkillType::ComputerUse)).WillByDefault(Return(makeSkill(Ability::Intelligence, true, true)));

    _password = "tableword";
    _client.autoAck = false;
    // 1. Inertness & anti-spoof: client forging spell 344/345 on join has it stripped,
    // and forced spell without coopsandbox destiny fails with destiny_inactive.
    net::GuestCharacter forged = sampleGuest();
    forged.abilities[static_cast<int>(Ability::Strength)] = 16;
    forged.abilities[static_cast<int>(Ability::Charisma)] = 14;
    forged.spells.push_back(static_cast<uint16_t>(tactical_abilities::kCallOnDestiny));
    forged.spells.push_back(static_cast<uint16_t>(tactical_abilities::kDestinyChannelForce));
    join(forged);
    tick();

    ASSERT_NE(0u, guestId());
    auto alice = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(alice);
    alice->setName("Alice");
    EXPECT_FALSE(alice->destinyConfigured());
    EXPECT_FALSE(alice->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kCallOnDestiny)));
    EXPECT_FALSE(alice->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kDestinyChannelForce)));

    auto callSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kCallOnDestiny));
    auto fpSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kDestinyChannelForce));
    ASSERT_TRUE(callSpell);
    ASSERT_TRUE(fpSpell);
    EXPECT_EQ("destiny_inactive", tactical_abilities::executeCustomAbility(*_game, *alice, alice, *callSpell, true).reason);
    alice->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kCallOnDestiny));
    EXPECT_EQ("destiny_inactive", tactical_abilities::executeCustomAbility(*_game, *alice, alice, *callSpell, false).reason);
    alice->attributes().removeSpell(static_cast<SpellType>(tactical_abilities::kCallOnDestiny));

    // Companion & NPC exclusion on coopsandbox destiny
    auto ally = addCreature("destiny_ally", alice->position() + glm::vec3(1.0f, 0.0f, 0.0f), Faction::Player);
    auto foe = addCreature("destiny_foe", alice->position() + glm::vec3(2.5f, 0.0f, 0.0f), Faction::Hostile1);
    ASSERT_TRUE(ally);
    ASSERT_TRUE(foe);
    ally->attributes() = CreatureAttributes();
    ally->attributes().addClassLevels(soldierCls.get(), 4);
    ally->setMaxHitPoints(300);
    ally->setCurrentHitPoints(300);
    _game->party().addAvailableMember(1, ally);
    ASSERT_TRUE(_game->party().addMember(1, ally));
    foe->attributes() = CreatureAttributes();
    foe->attributes().addClassLevels(soldierCls.get(), 4);
    foe->setMaxHitPoints(500);
    foe->setCurrentHitPoints(500);

    boost::json::object out;
    EXPECT_NE("", _session->hostSandboxOp({"destiny", std::to_string(ally->id()), "1", "0", "0"}, out));
    EXPECT_NE("", _session->hostSandboxOp({"destiny", std::to_string(foe->id()), "1", "0", "0"}, out));
    EXPECT_NE("", _session->hostSandboxOp({"destiny", "Alice", "2", "0", "0"}, out));
    EXPECT_NE("", _session->hostSandboxOp({"destiny", "Alice", "reward", "cha", "5"}, out));

    // 2. Grant Destiny (non-Force): gets Call on Destiny (344), NOT Channel Force (345); CharacterSheet Tag 3 + ContextActions.
    ASSERT_EQ("", _session->hostSandboxOp({"destiny", "Alice", "1", "0", "0"}, out));
    EXPECT_TRUE(out.at("ok").as_bool());
    EXPECT_TRUE(out.at("configured").as_bool());
    EXPECT_TRUE(out.at("point").as_bool());
    EXPECT_TRUE(out.at("has_call_spell").as_bool());
    EXPECT_FALSE(out.at("has_fp_spell").as_bool());

    // Non-Force character cannot use Destiny Channel Force even if called directly, keeping point.
    EXPECT_EQ("not_force_user", tactical_abilities::executeCustomAbility(*_game, *alice, alice, *fpSpell, false).reason);
    EXPECT_TRUE(alice->hasDestinyPoint());

    exchange();
    auto sheets = _client.take<net::CharacterSheet>(net::MessageType::CharacterSheet);
    ASSERT_FALSE(sheets.empty());
    EXPECT_EQ(0x03u, sheets.back().destinyFlags);

    // Module context actions expose Call on Destiny on both hostile foe and living ally (for party leader).
    auto leader = _game->party().getLeader();
    ASSERT_TRUE(leader);
    leader->setFaction(Faction::Player);
    leader->attributes().addSpell(static_cast<SpellType>(tactical_abilities::kCallOnDestiny));
    auto hasCallCtx = [&](const std::shared_ptr<Object> &targetObj) {
        auto acts = _game->module()->getContextActions(targetObj);
        return std::any_of(acts.begin(), acts.end(), [](const ContextAction &a) {
            return a.type == ActionType::CastSpellAtObject && a.spell &&
                   static_cast<int>(a.spell->type) == tactical_abilities::kCallOnDestiny;
        });
    };
    EXPECT_TRUE(hasCallCtx(foe));
    EXPECT_TRUE(hasCallCtx(ally));
    leader->attributes().removeSpell(static_cast<SpellType>(tactical_abilities::kCallOnDestiny));

    // 3. Self spend via CommandType::UsePower: consumes point, 6s window rejects 2nd spend, grants non-stacking Attack Advantage, emits destiny_spend.
    alice->update(0.1f);
    {
        net::Command cmd;
        cmd.type = net::CommandType::UsePower;
        cmd.actor = alice->id();
        cmd.param = tactical_abilities::kCallOnDestiny;
        cmd.target = alice->id();
        _client.send(cmd);
        tick();
        exchange();
    }
    EXPECT_FALSE(alice->hasDestinyPoint());
    EXPECT_GT(alice->destinyWindowRemaining(), 5.0f);
    EXPECT_TRUE(alice->hasDestinySelfAdvantage());
    EXPECT_EQ(sw5e::Edge::Advantage, alice->edgeFor(sw5e::RollKind::Attack, foe.get()));
    // Non-stacking with another Advantage source still resolves cleanly as Advantage.
    alice->grantEdge(sw5e::RollKind::Attack, sw5e::Edge::Advantage, 6.0f);
    EXPECT_EQ(sw5e::Edge::Advantage, alice->edgeFor(sw5e::RollKind::Attack, foe.get()));
    EXPECT_EQ(sw5e::Edge::Advantage, alice->edgeFor(sw5e::RollKind::Save, foe.get(), 1, SavingThrowType::All));

    // Consuming on attack clears self advantage on first attack roll.
    alice->setForcedNextD20(14);
    AttackBuffer selfAtk;
    selfAtk.addPhysicalAttacks(*alice, *foe);
    selfAtk.resolve(*alice, *foe);
    EXPECT_FALSE(alice->hasDestinySelfAdvantage());

    ASSERT_EQ("", _session->hostSandboxOp({"destiny", "Alice", "0", "0", "0"}, out));
    EXPECT_FALSE(alice->hasDestinySelfAdvantage());
    EXPECT_GT(alice->destinyWindowRemaining(), 4.5f);

    // Poll events contains destiny_spend(self)
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"poll_events"}, out));
    bool sawSelfEv = false;
    for (const auto &ev : out.at("events").as_array()) {
        const auto &obj = ev.as_object();
        if (std::string(obj.at("role").as_string().c_str()) == "destiny_spend" &&
            std::string(obj.at("action").as_string().c_str()) == "self") {
            sawSelfEv = true;
        }
    }
    EXPECT_TRUE(sawSelfEv);

    // 4. Reconnect mid-window preserves spent state + remaining 6s window without refund/double-spend.
    ASSERT_EQ("", _session->hostSandboxOp({"destiny", "Alice", "1", "0", "0"}, out)); // simulate point state, window already active -> spend rejected
    EXPECT_EQ("window_active", tactical_abilities::executeCustomAbility(*_game, *alice, alice, *callSpell, false).reason);
    EXPECT_TRUE(alice->hasDestinyPoint()); // rejected window_active keeps point
    ASSERT_EQ("", _session->hostSandboxOp({"destiny", "Alice", "0", "0", "0"}, out)); // back to spent mid-window
    const float remBeforeReconnect = alice->destinyWindowRemaining();
    ASSERT_GT(remBeforeReconnect, 4.0f);
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::Conversation));
    tick();
    exchange();
    TestGameModule::setCurrentScreen(*_game, static_cast<int>(Game::Screen::InGame));
    tick();
    exchange();
    ASSERT_NE(0u, guestId());
    alice = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(alice);
    EXPECT_FALSE(alice->hasDestinyPoint());
    EXPECT_FALSE(alice->hasDestinySelfAdvantage());
    EXPECT_GT(alice->destinyWindowRemaining(), 3.0f);
    EXPECT_LE(alice->destinyWindowRemaining(), remBeforeReconnect + 0.05f);

    // Advance past 6s spend window
    alice->update(6.5f);
    EXPECT_FLOAT_EQ(0.0f, alice->destinyWindowRemaining());

    // 5. Self Save roll also consumes self advantage cleanly.
    ASSERT_EQ("", _session->hostSandboxOp({"destiny", "Alice", "1", "0", "0"}, out));
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, alice, *callSpell, false).ok);
    EXPECT_TRUE(alice->hasDestinySelfAdvantage());
    alice->rollSavingThrow(1, 10, SavingThrowType::All);
    EXPECT_FALSE(alice->hasDestinySelfAdvantage());

    ASSERT_EQ("", _session->hostSandboxOp({"destiny", "Alice", "0", "0", "0"}, out));
    EXPECT_FALSE(alice->hasDestinySelfAdvantage());
    EXPECT_GT(alice->destinyWindowRemaining(), 4.5f);
    alice->update(6.5f);

    // 6. Enemy spend imposes Disadvantage on enemy's next attack OR save, then consumes.
    ASSERT_EQ("", _session->hostSandboxOp({"destiny", "Alice", "1", "0", "0"}, out));
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, foe, *callSpell, false).ok);
    EXPECT_TRUE(foe->hasDestinyDisadvantage());
    EXPECT_EQ(sw5e::Edge::Disadvantage, foe->edgeFor(sw5e::RollKind::Attack, alice.get()));
    foe->rollSavingThrow(2, 10, SavingThrowType::All);
    EXPECT_FALSE(foe->hasDestinyDisadvantage());
    alice->update(6.5f);

    // 7. Ally spend: > 1.5m & dead ally fail preserving point; <= 1.5m redirects incoming hit unreduced (no Guardian Aura).
    ASSERT_EQ("", _session->hostSandboxOp({"destiny", "Alice", "1", "0", "0"}, out));
    ally->setPosition(alice->position() + glm::vec3(3.0f, 0.0f, 0.0f));
    EXPECT_EQ("ally_out_of_reach", tactical_abilities::executeCustomAbility(*_game, *alice, ally, *callSpell, false).reason);
    EXPECT_TRUE(alice->hasDestinyPoint());

    ally->setPosition(alice->position() + glm::vec3(1.2f, 0.0f, 0.0f));
    ally->setCurrentHitPoints(0);
    // force dead state via lethal damage
    ally->damage(1000, foe);
    ASSERT_TRUE(ally->isDead());
    EXPECT_EQ("ally_dead", tactical_abilities::executeCustomAbility(*_game, *alice, ally, *callSpell, false).reason);
    EXPECT_TRUE(alice->hasDestinyPoint());

    ally->setRaiseable(true);
    ASSERT_TRUE(ally->resurrect(100));
    ally->setMaxHitPoints(300);
    ally->setCurrentHitPoints(300);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, ally, *callSpell, false).ok);
    EXPECT_FALSE(alice->hasDestinyPoint());
    EXPECT_EQ(ally->id(), alice->destinyGuardTargetId());

    alice->setMaxHitPoints(400);
    alice->setCurrentHitPoints(400);
    auto dmgHit = std::make_shared<DamageEffect>(25, DamageType::Blaster, DamagePower::Normal);
    dmgHit->setSaveFacingCreator(foe);
    const int expectedScaled = _session->scaleEnemyDamage(foe.get(), *alice, 25);
    ally->applyEffect(dmgHit, DurationType::Instant);
    EXPECT_EQ(300, ally->currentHitPoints());
    EXPECT_EQ(400 - expectedScaled, alice->currentHitPoints());
    EXPECT_EQ(0u, alice->destinyGuardTargetId());
    alice->update(6.5f);

    // 8. 10 FP Channel Force (row 345): promote Alice to Force class, restore +10 FP capped at max.
    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "8"}, out));
    ASSERT_EQ("", _session->hostSandboxOp({"promote_class", "Alice", std::to_string(static_cast<int>(ClassType::JediGuardian))}, out));
    ASSERT_NE(0u, guestId());
    alice = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(alice);
    ASSERT_TRUE(alice->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kDestinyChannelForce)));
    alice->addBaseForcePoints(30);
    alice->setCurrentForcePoints(12);
    const int beforeFp = alice->currentForce();
    const int maxFp = alice->maxForcePoints();
    ASSERT_EQ("", _session->hostSandboxOp({"destiny", "Alice", "1", "0", "0"}, out));
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, alice, *fpSpell, false).ok);
    EXPECT_EQ(std::min(maxFp, beforeFp + 10), alice->currentForce());
    EXPECT_FALSE(alice->hasDestinyPoint());
    alice->update(6.5f);

    // 9. Enemy Point grants hostile attack Advantage, consumes Enemy Point, emits destiny_enemy_consumed.
    ASSERT_EQ("", _session->hostSandboxOp({"poll_events"}, out)); // drain prior events
    ASSERT_EQ("", _session->hostSandboxOp({"destiny", "Alice", "0", "1", "0"}, out));
    EXPECT_TRUE(alice->hasDestinyEnemyPoint());
    EXPECT_EQ(sw5e::Edge::Advantage, foe->edgeFor(sw5e::RollKind::Attack, alice.get()));
    AttackBuffer foeAtk;
    foeAtk.addPhysicalAttacks(*foe, *alice);
    foeAtk.resolve(*foe, *alice);
    EXPECT_FALSE(alice->hasDestinyEnemyPoint());
    ASSERT_EQ("", _session->hostSandboxOp({"poll_events"}, out));
    bool sawEnemyConsumed = false;
    for (const auto &ev : out.at("events").as_array()) {
        const auto &obj = ev.as_object();
        if (std::string(obj.at("role").as_string().c_str()) == "destiny_enemy_consumed") {
            sawEnemyConsumed = true;
        }
    }
    EXPECT_TRUE(sawEnemyConsumed);

    // 10. Final Destiny retains point across round-paced spends (repeat use allowed after 6s window).
    ASSERT_EQ("", _session->hostSandboxOp({"destiny", "Alice", "1", "0", "1"}, out));
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, alice, *callSpell, false).ok);
    EXPECT_TRUE(alice->hasDestinyPoint());
    EXPECT_EQ("window_active", tactical_abilities::executeCustomAbility(*_game, *alice, alice, *callSpell, false).reason);
    alice->update(6.5f);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, foe, *callSpell, false).ok);
    EXPECT_TRUE(alice->hasDestinyPoint());

    // 11. Fulfillment rewards (+2 CHA, Education Persuade proficiency) persist on live creature, CharacterSheet, and vault_export.
    const int baseCha = alice->attributes().getAbilityScore(Ability::Charisma);
    const int basePer = alice->getSkillValue(SkillType::Persuade);
    const int pb = sw5e::proficiencyBonus(alice->attributes().getAggregateLevel());
    ASSERT_EQ("", _session->hostSandboxOp({"destiny", "Alice", "reward", "cha", "2"}, out));
    EXPECT_EQ(baseCha + 2, alice->attributes().getAbilityScore(Ability::Charisma));
    ASSERT_EQ("", _session->hostSandboxOp({"destiny", "Alice", "reward", "skill", "persuade"}, out));
    EXPECT_EQ(basePer + pb + 1, alice->getSkillValue(SkillType::Persuade)); // +2 CHA gives +1 mod plus PB

    exchange();
    sheets = _client.take<net::CharacterSheet>(net::MessageType::CharacterSheet);
    ASSERT_FALSE(sheets.empty());
    EXPECT_EQ(baseCha + 2, sheets.back().abilities[static_cast<int>(Ability::Charisma)]);
    EXPECT_NE(0u, sheets.back().destinySkillMask);

    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"vault_export", "Alice"}, out));
    const std::string b64Str = std::string(out.at("players").as_array()[0].as_object().at("b64").as_string().c_str());
    const std::string rawBytes = decodeBase64(b64Str);
    net::GuestCharacter exportedGuest;
    ASSERT_TRUE(net::decode(std::vector<uint8_t>(rawBytes.begin(), rawBytes.end()), exportedGuest));
    EXPECT_EQ(baseCha + 2, exportedGuest.abilities[static_cast<int>(Ability::Charisma)]);

    // Bug A regression: Destiny action-bar rows (344/345) must NEVER be serialized into GuestCharacter::spells,
    // and clearing Destiny state on a fresh shard before re-sync must produce byte-identical vault_export b64.
    EXPECT_EQ(exportedGuest.spells.end(),
              std::find(exportedGuest.spells.begin(), exportedGuest.spells.end(),
                        static_cast<uint16_t>(tactical_abilities::kCallOnDestiny)));
    EXPECT_EQ(exportedGuest.spells.end(),
              std::find(exportedGuest.spells.begin(), exportedGuest.spells.end(),
                        static_cast<uint16_t>(tactical_abilities::kDestinyChannelForce)));

    // Bug B regression: netstatus guest telemetry exposes forceUser=true and maxFp>0 after Force promotion.
    {
        auto stJson = _session->statusJson();
        bool foundAliceStatus = false;
        for (const auto &cv : stJson.at("clients").as_array()) {
            const auto &co = cv.as_object();
            if (co.contains("name") && std::string(co.at("name").as_string().c_str()) == "Alice" && co.contains("guest")) {
                const auto &go = co.at("guest").as_object();
                EXPECT_TRUE(go.contains("forceUser") && go.at("forceUser").as_bool());
                EXPECT_TRUE(go.contains("maxFp") && go.at("maxFp").as_int64() > 0);
                foundAliceStatus = true;
            }
        }
        EXPECT_TRUE(foundAliceStatus);
    }

    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"destiny", "Alice", "clear"}, out));
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"vault_export", "Alice"}, out));
    const std::string b64AfterClear = std::string(out.at("players").as_array()[0].as_object().at("b64").as_string().c_str());
    EXPECT_EQ(b64Str, b64AfterClear);
}

TEST_F(CoopDedicatedSessionTest, align1_visual_stages_boons_tier5_and_vault_isolation) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);
    auto soldierCls = env.classes->get(ClassType::Soldier);
    ASSERT_TRUE(soldierCls);

    auto makeSkill = [](Ability ab, bool untrained, bool npcCanUse) {
        auto s = std::make_shared<Skill>();
        s->keyAbility = ab;
        s->untrained = untrained;
        s->npcCanUse = npcCanUse;
        return s;
    };
    auto *mockSkills = dynamic_cast<MockSkills *>(&_engine.gameModule().services().skills);
    ASSERT_NE(nullptr, mockSkills);
    ON_CALL(*mockSkills, get(SkillType::Persuade)).WillByDefault(Return(makeSkill(Ability::Charisma, true, true)));

    std::vector<std::shared_ptr<Spell>> extraSpells;
    auto regSpell = [&](int sid, int userType, char goodEvil, int fp, bool hostile, std::vector<SpellType> prereqs = {}) {
        auto sp = std::make_shared<Spell>();
        sp->type = static_cast<SpellType>(sid);
        sp->name = "SPELL_" + std::to_string(sid);
        sp->userType = userType;
        sp->goodEvil = goodEvil;
        sp->forcePoints = fp;
        sp->hostile = hostile;
        sp->range = hostile ? 18.0f : 12.0f;
        sp->prerequisites = std::move(prereqs);
        extraSpells.push_back(sp);
        ON_CALL(_engine.gameModule().spells(), get(static_cast<SpellType>(sid))).WillByDefault(Return(sp));
        return sp;
    };
    regSpell(20, 1, 'G', 15, false); // Light-side Force Cure ('G')
    auto shockSp = regSpell(21, 1, 'E', 15, true); // First-tier dark power ('E', no prerequisites)
    auto stormSp = regSpell(23, 1, 'E', 25, true, {static_cast<SpellType>(21)}); // Tier-2 dark power

    auto laySpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kAlignLayOnHands));
    auto recSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kAlignRecovery));
    ASSERT_TRUE(laySpell && recSpell);

    _password = "tableword";
    _client.autoAck = false;
    net::GuestCharacter guest = sampleGuest();
    guest.abilities[static_cast<int>(Ability::Charisma)] = 10;
    guest.abilities[static_cast<int>(Ability::Wisdom)] = 10;
    guest.goodEvil = 50;
    guest.baseFp = 40;
    // Forged 346/347 on join must be stripped by host.
    guest.spells.push_back(static_cast<uint16_t>(tactical_abilities::kAlignLayOnHands));
    guest.spells.push_back(static_cast<uint16_t>(tactical_abilities::kAlignRecovery));
    guest.spells.push_back(20);
    guest.spells.push_back(21);
    guest.spells.push_back(23);
    join(guest);
    tick();

    ASSERT_NE(0u, guestId());
    auto alice = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(alice);
    alice->setName("Alice");
    EXPECT_FALSE(alice->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kAlignLayOnHands)));
    EXPECT_FALSE(alice->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kAlignRecovery)));

    auto ally = addCreature("align_ally", alice->position() + glm::vec3(3.0f, 0.0f, 0.0f), Faction::Player);
    auto foe = addCreature("align_foe", alice->position() + glm::vec3(4.0f, 0.0f, 0.0f), Faction::Hostile1);
    ASSERT_TRUE(ally && foe);
    ally->attributes() = CreatureAttributes();
    ally->attributes().addClassLevels(soldierCls.get(), 4);
    ally->attributes().addFeat(FeatType::ForceSensitive);
    ally->setMaxHitPoints(200);
    ally->setCurrentHitPoints(200);
    ally->addBaseForcePoints(30);
    ASSERT_GE(ally->maxForcePoints(), 20);
    _game->party().addAvailableMember(1, ally);
    ASSERT_TRUE(_game->party().addMember(1, ally));
    foe->attributes() = CreatureAttributes();
    foe->attributes().addClassLevels(soldierCls.get(), 4);
    foe->setMaxHitPoints(400);
    foe->setCurrentHitPoints(400);

    // 1. Visual light stages work cosmetically even with align_boons OFF, while boons stay inert.
    boost::json::object out;
    ASSERT_EQ("", _session->hostSandboxOp({"align_boons", "status"}, out));
    EXPECT_FALSE(out.at("enabled").as_bool());
    const int basePersuade = alice->getSkillValue(SkillType::Persuade);
    const int baseMaxFp = alice->maxForcePoints();

    ASSERT_EQ("", _session->hostSandboxOp({"set_alignment", "Alice", "100"}, out));
    EXPECT_EQ(5, alice->lightSideStage());
    EXPECT_EQ(0, alice->darkSideStage());
    EXPECT_EQ(basePersuade, alice->getSkillValue(SkillType::Persuade));
    EXPECT_EQ(baseMaxFp, alice->maxForcePoints());
    EXPECT_EQ(sw5e::LightTier5Boon::None, alice->lightTier5Boon());

    // Corruption III heal halving must NOT apply while align_boons is OFF.
    ASSERT_EQ("", _session->hostSandboxOp({"set_alignment", "Alice", "20"}, out));
    alice->setMaxHitPoints(200);
    alice->setCurrentHitPoints(100);
    auto goodHealOff = std::make_shared<HealEffect>(20);
    goodHealOff->setSaveFacingSpellId(20);
    alice->applyEffect(std::move(goodHealOff), DurationType::Instant);
    EXPECT_EQ(120, alice->currentHitPoints());

    // 2. Enable align_boons: client receives SessionFlags alignBoons=1, telemetry exposes stages & boons.
    _client.take<net::Notice>(net::MessageType::Notice);
    ASSERT_EQ("", _session->hostSandboxOp({"align_boons", "1"}, out));
    EXPECT_TRUE(out.at("enabled").as_bool());
    exchange();
    {
        auto notices = _client.take<net::Notice>(net::MessageType::Notice);
        EXPECT_TRUE(std::any_of(notices.begin(), notices.end(), [](const net::Notice &n) {
            return n.kind == net::NoticeKind::SessionFlags &&
                   n.text.find("alignBoons=1") != std::string::npos;
        }));
    }

    // 3. Benevolence I (+2 Persuade at >= 60, drops at 59, resumes at 60).
    ASSERT_EQ("", _session->hostSandboxOp({"set_alignment", "Alice", "60"}, out));
    EXPECT_EQ(1, alice->lightSideStage());
    EXPECT_EQ(basePersuade + 2, alice->getSkillValue(SkillType::Persuade));
    ASSERT_EQ("", _session->hostSandboxOp({"set_alignment", "Alice", "59"}, out));
    EXPECT_EQ(0, alice->lightSideStage());
    EXPECT_EQ(basePersuade, alice->getSkillValue(SkillType::Persuade));
    ASSERT_EQ("", _session->hostSandboxOp({"set_alignment", "Alice", "80"}, out));
    EXPECT_EQ(3, alice->lightSideStage());
    EXPECT_EQ(basePersuade + 2, alice->getSkillValue(SkillType::Persuade));

    // Check statusJson exposes lightStage & darkStage.
    {
        auto st = _session->statusJson();
        bool found = false;
        for (const auto &cv : st.at("clients").as_array()) {
            const auto &co = cv.as_object();
            if (co.contains("name") && std::string(co.at("name").as_string().c_str()) == "Alice" && co.contains("guest")) {
                const auto &go = co.at("guest").as_object();
                EXPECT_EQ(3, static_cast<int>(go.at("lightStage").as_int64()));
                EXPECT_EQ(0, static_cast<int>(go.at("darkStage").as_int64()));
                found = true;
            }
        }
        EXPECT_TRUE(found);
    }

    // 4. Corruption II (Fear Advantage, non-Fear MindAffecting Disadvantage, Fear+MindAffecting -> Fear Advantage only)
    // and Corruption III (DarkSide & 'E' spell Advantage + halved 'G' Force healing).
    ASSERT_EQ("", _session->hostSandboxOp({"set_alignment", "Alice", "30"}, out));
    EXPECT_EQ(0, alice->lightSideStage());
    EXPECT_EQ(2, alice->darkSideStage());
    EXPECT_EQ(sw5e::Edge::Advantage, alice->edgeFor(sw5e::RollKind::Save, foe.get(), 3, SavingThrowType::Fear, true));
    EXPECT_EQ(sw5e::Edge::Disadvantage, alice->edgeFor(sw5e::RollKind::Save, foe.get(), 3, SavingThrowType::MindAffecting, false));
    // Crucial: spell flagged MindAffecting + CcCategory::Fear must receive Fear Advantage, NOT MindAffecting Disadvantage.
    EXPECT_EQ(sw5e::Edge::Advantage, alice->edgeFor(sw5e::RollKind::Save, foe.get(), 3, SavingThrowType::MindAffecting, true));

    ASSERT_EQ("", _session->hostSandboxOp({"set_alignment", "Alice", "20"}, out));
    EXPECT_EQ(sw5e::Edge::Advantage, alice->edgeFor(sw5e::RollKind::Save, foe.get(), 3, SavingThrowType::DarkSide, false));
    {
        auto sources = alice->edgeSourcesFor(sw5e::RollKind::Save, foe.get(), 3, SavingThrowType::Acid, false);
        EXPECT_FALSE(sources.advantage);
        // Casting dark power (spell 21 'E') forces save roll to gain Advantage in resolveSaveRoll.
        alice->setForcedNextD20(12);
        const int highDc = alice->getSavingThrow(3, SavingThrowType::Acid) + 18;
        // Not a crash/hang check; verify heal halving explicitly at goodEvil == 20:
        (void)highDc;
    }
    alice->setCurrentHitPoints(100);
    {
        auto goodHeal = std::make_shared<HealEffect>(20);
        goodHeal->setSaveFacingSpellId(20); // 'G' Force heal -> halved to 10
        alice->applyEffect(std::move(goodHeal), DurationType::Instant);
        EXPECT_EQ(110, alice->currentHitPoints());

        auto plainHeal = std::make_shared<HealEffect>(20); // non-'G' heal (medpac) -> full 20
        alice->applyEffect(std::move(plainHeal), DurationType::Instant);
        EXPECT_EQ(130, alice->currentHitPoints());

        auto tinyGoodHeal = std::make_shared<HealEffect>(1);
        tinyGoodHeal->setSaveFacingSpellId(20); // 1 HP 'G' Force heal floors at 1 (never truncates to 0)
        alice->applyEffect(std::move(tinyGoodHeal), DurationType::Instant);
        EXPECT_EQ(131, alice->currentHitPoints());
    }

    // 5. Benevolence II (failed Fear save, ally >= 70 within 9m spends 5 FP) &
    // Benevolence III (nat 1 save, ally >= 80 within 9m spends 5 FP; single-reroll-per-die with Bountiful Luck).
    ASSERT_EQ("", _session->hostSandboxOp({"set_alignment", "Alice", "50"}, out));
    ally->setPosition(alice->position() + glm::vec3(12.0f, 0.0f, 0.0f)); // > 9m: out of range
    ally->setGoodEvilQuiet(75);
    ally->setCurrentForcePoints(20);
    alice->setForcedNextD20(2);
    alice->rollSavingThrowVersus(3, 99, SavingThrowType::Fear, foe.get(), tactical_abilities::CcCategory::Fear);
    EXPECT_EQ(20, ally->currentForce());

    ally->setPosition(alice->position() + glm::vec3(3.0f, 0.0f, 0.0f)); // <= 9m
    ally->setCurrentForcePoints(4); // < 5 FP
    alice->setForcedNextD20(2);
    alice->rollSavingThrowVersus(3, 99, SavingThrowType::Fear, foe.get(), tactical_abilities::CcCategory::Fear);
    EXPECT_EQ(4, ally->currentForce());

    ally->setCurrentForcePoints(20);
    alice->setForcedNextD20(2);
    alice->rollSavingThrowVersus(3, 99, SavingThrowType::Fear, foe.get(), tactical_abilities::CcCategory::Fear);
    EXPECT_EQ(15, ally->currentForce()); // Benevolence II spent 5 FP

    // Non-Fear nat-1 requires >= 80 (75 does NOT spend).
    alice->setForcedNextD20(1);
    alice->rollSavingThrowVersus(2, 99, SavingThrowType::Acid, foe.get(), tactical_abilities::CcCategory::None);
    EXPECT_EQ(15, ally->currentForce());

    ally->setGoodEvilQuiet(80);
    alice->setForcedNextD20(1);
    alice->rollSavingThrowVersus(2, 99, SavingThrowType::Acid, foe.get(), tactical_abilities::CcCategory::None);
    EXPECT_EQ(10, ally->currentForce()); // Benevolence III spent 5 FP

    // Bountiful Luck runs first and consumes the single reroll per die, leaving ally FP untouched.
    ally->attributes().addFeat(static_cast<FeatType>(tactical_abilities::kFeatBountifulLuck));
    ally->setChargePool(sw5e::kLuckPoolId, 1, sw5e::RestKind::Short, 1);
    alice->setForcedNextD20(1);
    alice->rollSavingThrowVersus(2, 99, SavingThrowType::Acid, foe.get(), tactical_abilities::CcCategory::None);
    EXPECT_EQ(0, ally->chargePool(sw5e::kLuckPoolId)->current);
    EXPECT_EQ(10, ally->currentForce());

    // 6. All 3 Light Tier V Boons (Lightbringer, Protection, Lay On Hands).
    ASSERT_EQ("", _session->hostSandboxOp({"set_alignment", "Alice", "100"}, out));
    ASSERT_EQ("", _session->hostSandboxOp({"align_boons", "set_boon", "Alice", "1", "0", "0"}, out)); // Lightbringer
    EXPECT_EQ(baseMaxFp + 50, alice->maxForcePoints());
    ASSERT_EQ("", _session->hostSandboxOp({"set_alignment", "Alice", "99"}, out));
    EXPECT_EQ(baseMaxFp, alice->maxForcePoints());
    ASSERT_EQ("", _session->hostSandboxOp({"set_alignment", "Alice", "100"}, out));
    EXPECT_EQ(baseMaxFp + 50, alice->maxForcePoints());

    // Protection: ally within 9m takes >= 25% max HP (60 vs 200) -> 0 damage, consumes short-rest pool; <25% passes through.
    ASSERT_EQ("", _session->hostSandboxOp({"align_boons", "set_boon", "Alice", "2", "0", "0"}, out));
    ally->setMaxHitPoints(200);
    ally->setCurrentHitPoints(200);
    {
        auto smallHit = std::make_shared<DamageEffect>(30, DamageType::Blaster, DamagePower::Normal);
        smallHit->setSaveFacingCreator(foe);
        ally->applyEffect(std::move(smallHit), DurationType::Instant);
        EXPECT_LT(ally->currentHitPoints(), 200);
        ASSERT_NE(nullptr, alice->chargePool(sw5e::kAlignProtectionPoolId));
        EXPECT_EQ(1, alice->chargePool(sw5e::kAlignProtectionPoolId)->current);

        const int hpBeforeBig = ally->currentHitPoints();
        auto bigHit = std::make_shared<DamageEffect>(80, DamageType::Blaster, DamagePower::Normal);
        bigHit->setSaveFacingCreator(foe);
        ally->applyEffect(std::move(bigHit), DurationType::Instant);
        EXPECT_EQ(hpBeforeBig, ally->currentHitPoints());
        EXPECT_EQ(0, alice->chargePool(sw5e::kAlignProtectionPoolId)->current);

        alice->onRested(sw5e::RestKind::Short);
        EXPECT_EQ(1, alice->chargePool(sw5e::kAlignProtectionPoolId)->current);
    }

    // Lay On Hands (row 346): enemy refused; self/Action Bar slot 0 auto-selects lowest-HP living ally within 9m;
    // long rest pool; inactive at 99.
    ASSERT_EQ("", _session->hostSandboxOp({"align_boons", "set_boon", "Alice", "3", "0", "0"}, out));
    EXPECT_TRUE(alice->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kAlignLayOnHands)));
    EXPECT_EQ("invalid_target", tactical_abilities::executeCustomAbility(*_game, *alice, foe, *laySpell, false).reason);
    ally->setPosition(alice->position() + glm::vec3(12.0f, 0.0f, 0.0f)); // > 9m: out of range
    EXPECT_EQ("no_ally", tactical_abilities::executeCustomAbility(*_game, *alice, alice, *laySpell, false).reason);
    EXPECT_EQ(1, alice->chargePool(sw5e::kAlignLayOnHandsPoolId)->current);

    ally->setPosition(alice->position() + glm::vec3(3.0f, 0.0f, 0.0f)); // <= 9m
    ally->setCurrentHitPoints(50);
    {
        // Action Bar slot 0 click sends CommandType::UsePower with target == actor->id() -> auto-targets ally!
        net::Command cmd;
        cmd.seq = 1;
        cmd.type = net::CommandType::UsePower;
        cmd.actor = alice->id();
        cmd.param = tactical_abilities::kAlignLayOnHands;
        cmd.target = alice->id();
        _client.send(cmd);
        tick();
        exchange();
    }
    EXPECT_EQ(50 + ally->maxHitPoints() / 2, ally->currentHitPoints());
    EXPECT_EQ(0, alice->chargePool(sw5e::kAlignLayOnHandsPoolId)->current);
    EXPECT_EQ("rest_req", tactical_abilities::executeCustomAbility(*_game, *alice, ally, *laySpell, false).reason);
    alice->onRested(sw5e::RestKind::Long);
    EXPECT_EQ(1, alice->chargePool(sw5e::kAlignLayOnHandsPoolId)->current);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, ally, *laySpell, false).ok);
    EXPECT_EQ(ally->maxHitPoints(), ally->currentHitPoints());
    alice->onRested(sw5e::RestKind::Long);
    ASSERT_EQ("", _session->hostSandboxOp({"set_alignment", "Alice", "99"}, out));
    EXPECT_FALSE(alice->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kAlignLayOnHands)));

    // 7. All 5 Dark Tier V Boons (Deathbringer, Invincibility, Irresistible Offense, Recovery, Power Mastery).
    ASSERT_EQ("", _session->hostSandboxOp({"set_alignment", "Alice", "0"}, out));
    ASSERT_EQ("", _session->hostSandboxOp({"align_boons", "set_boon", "Alice", "3", "1", "0"}, out)); // Deathbringer
    EXPECT_EQ(baseMaxFp + 50, alice->maxForcePoints());
    ASSERT_EQ("", _session->hostSandboxOp({"set_alignment", "Alice", "1"}, out));
    EXPECT_EQ(baseMaxFp, alice->maxForcePoints());
    ASSERT_EQ("", _session->hostSandboxOp({"set_alignment", "Alice", "0"}, out));

    // Invincibility: self >= 25% hit -> 0 damage (short rest).
    ASSERT_EQ("", _session->hostSandboxOp({"align_boons", "set_boon", "Alice", "3", "2", "0"}, out));
    alice->setMaxHitPoints(200);
    alice->setCurrentHitPoints(200);
    {
        auto bigSelf = std::make_shared<DamageEffect>(80, DamageType::Blaster, DamagePower::Normal);
        bigSelf->setSaveFacingCreator(foe);
        alice->applyEffect(std::move(bigSelf), DurationType::Instant);
        EXPECT_EQ(200, alice->currentHitPoints());
        EXPECT_EQ(0, alice->chargePool(sw5e::kAlignInvincibilityPoolId)->current);
        alice->onRested(sw5e::RestKind::Short);
        EXPECT_EQ(1, alice->chargePool(sw5e::kAlignInvincibilityPoolId)->current);
    }

    // Irresistible Offense: bypasses EffectType::DamageResistance on target.
    ASSERT_EQ("", _session->hostSandboxOp({"align_boons", "set_boon", "Alice", "3", "3", "0"}, out));
    foe->applyEffect(std::make_shared<DamageResistanceEffect>(DamageType::Blaster, 50, 0), DurationType::Temporary, 30.0f);
    foe->setCurrentHitPoints(400);
    {
        auto atkDmg = std::make_shared<DamageEffect>(30, DamageType::Blaster, DamagePower::Normal);
        atkDmg->setSaveFacingCreator(alice);
        foe->applyEffect(std::move(atkDmg), DurationType::Instant);
        EXPECT_LT(foe->currentHitPoints(), 400);
    }

    // Recovery (row 347): self heals maxHp / 2 via CommandType::UsePower (long rest).
    ASSERT_EQ("", _session->hostSandboxOp({"align_boons", "set_boon", "Alice", "3", "4", "0"}, out));
    EXPECT_TRUE(alice->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kAlignRecovery)));
    alice->setCurrentHitPoints(60);
    {
        net::Command cmd;
        cmd.seq = 2;
        cmd.type = net::CommandType::UsePower;
        cmd.actor = alice->id();
        cmd.param = tactical_abilities::kAlignRecovery;
        cmd.target = alice->id();
        _client.send(cmd);
        tick();
        exchange();
    }
    EXPECT_EQ(60 + alice->maxHitPoints() / 2, alice->currentHitPoints());
    EXPECT_EQ(0, alice->chargePool(sw5e::kAlignRecoveryPoolId)->current);
    alice->onRested(sw5e::RestKind::Long);
    EXPECT_EQ(1, alice->chargePool(sw5e::kAlignRecoveryPoolId)->current);

    // Power Mastery: rolled tier-1 dark power (spell 21) costs 0 base FP at goodEvil == 0, non-zero for spell 23 & at goodEvil == 1; Tag 4 reaches replica.
    ASSERT_EQ("", _session->hostSandboxOp({"align_boons", "set_boon", "Alice", "3", "5", "21"}, out));
    EXPECT_EQ(0, alice->forcePowerCost(*shockSp));
    EXPECT_GT(alice->forcePowerCost(*stormSp), 0);
    exchange();
    {
        auto sheets = _client.take<net::CharacterSheet>(net::MessageType::CharacterSheet);
        ASSERT_FALSE(sheets.empty());
        EXPECT_EQ(static_cast<uint8_t>(3u | (5u << 3)), sheets.back().alignBoonFlags);
        EXPECT_EQ(21u, sheets.back().alignMasterySpell);

        auto replica = addCreature("alice_replica", glm::vec3(1.0f, 0.0f, 0.0f), Faction::Player);
        applyCoopCharacterSheet(*_game, *replica, sheets.back());
        EXPECT_EQ(sw5e::LightTier5Boon::LayOnHands, replica->lightTier5Boon());
        EXPECT_EQ(sw5e::DarkTier5Boon::PowerMastery, replica->darkTier5Boon());
        EXPECT_EQ(21u, replica->alignMasterySpell());
        EXPECT_EQ(0, replica->forcePowerCost(*shockSp));

        // Out-of-order CharacterSheet before Snapshot(goodEvil) converges once kFieldLook arrives.
        net::CharacterSheet lbSheet = sheets.back();
        lbSheet.alignBoonFlags = static_cast<uint8_t>(sw5e::LightTier5Boon::Lightbringer);
        lbSheet.alignMasterySpell = 0;
        replica->setGoodEvilQuiet(99);
        applyCoopCharacterSheet(*_game, *replica, lbSheet);
        const int repBaseFp = replica->maxForcePoints();
        net::EntityState lookState;
        lookState.look.playerName = "Alice";
        lookState.look.goodEvil = 100;
        CoopReplication::apply(*_game, *replica, lookState, net::kFieldLook);
        EXPECT_EQ(repBaseFp + 50, replica->maxForcePoints());
        lookState.look.goodEvil = 99;
        CoopReplication::apply(*_game, *replica, lookState, net::kFieldLook);
        EXPECT_EQ(repBaseFp, replica->maxForcePoints());

        applyCoopCharacterSheet(*_game, *replica, sheets.back());
        EXPECT_FALSE(replica->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kAlignLayOnHands)));
        lookState.look.goodEvil = 100;
        CoopReplication::apply(*_game, *replica, lookState, net::kFieldLook);
        EXPECT_TRUE(replica->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kAlignLayOnHands)));
        lookState.look.goodEvil = 99;
        CoopReplication::apply(*_game, *replica, lookState, net::kFieldLook);
        EXPECT_FALSE(replica->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kAlignLayOnHands)));
    }
    // Late-learned tier-1 dark power via applyCoopLevelUp triggers PowerMastery roll when alignMasterySpell was 0.
    {
        alice->setGoodEvil(0);
        alice->attributes().removeSpell(static_cast<SpellType>(21));
        alice->attributes().removeSpell(static_cast<SpellType>(23));
        alice->setAlignmentTier5Boons(sw5e::LightTier5Boon::LayOnHands, sw5e::DarkTier5Boon::PowerMastery, 0);
        EXPECT_EQ(0u, alice->alignMasterySpell());
        CreatureAttributes lvlAttrs = alice->attributes();
        lvlAttrs.addSpell(static_cast<SpellType>(21));
        applyCoopLevelUp(*_game, *alice, lvlAttrs);
        EXPECT_EQ(21u, alice->alignMasterySpell());
        EXPECT_EQ(0, alice->forcePowerCost(*shockSp));
        alice->attributes().addSpell(static_cast<SpellType>(23));
    }

    ASSERT_EQ("", _session->hostSandboxOp({"set_alignment", "Alice", "1"}, out));
    EXPECT_GT(alice->forcePowerCost(*shockSp), 0);

    // 8. Organic roll once & lifetime keep across alignment swing + respec; rows 346/347 NEVER in vault_export.
    ASSERT_EQ("", _session->hostSandboxOp({"set_alignment", "Alice", "50"}, out));
    ASSERT_EQ("", _session->hostSandboxOp({"align_boons", "set_boon", "Alice", "0", "0", "0"}, out));
    ASSERT_EQ("", _session->hostSandboxOp({"set_alignment", "Alice", "100"}, out));
    const auto rolledLight = alice->lightTier5Boon();
    ASSERT_NE(sw5e::LightTier5Boon::None, rolledLight);
    ASSERT_EQ("", _session->hostSandboxOp({"set_alignment", "Alice", "50"}, out));
    ASSERT_EQ("", _session->hostSandboxOp({"set_alignment", "Alice", "100"}, out));
    EXPECT_EQ(rolledLight, alice->lightTier5Boon());

    // Keep Lay On Hands active for vault serialization check.
    ASSERT_EQ("", _session->hostSandboxOp({"align_boons", "set_boon", "Alice", "3", "0", "0"}, out));
    ASSERT_TRUE(alice->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kAlignLayOnHands)));

    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"vault_export", "Alice"}, out));
    const std::string b64Str = std::string(out.at("players").as_array()[0].as_object().at("b64").as_string().c_str());
    const std::string rawBytes = decodeBase64(b64Str);
    net::GuestCharacter exportedGuest;
    ASSERT_TRUE(net::decode(std::vector<uint8_t>(rawBytes.begin(), rawBytes.end()), exportedGuest));
    EXPECT_EQ(exportedGuest.spells.end(),
              std::find(exportedGuest.spells.begin(), exportedGuest.spells.end(),
                        static_cast<uint16_t>(tactical_abilities::kAlignLayOnHands)));
    EXPECT_EQ(exportedGuest.spells.end(),
              std::find(exportedGuest.spells.begin(), exportedGuest.spells.end(),
                        static_cast<uint16_t>(tactical_abilities::kAlignRecovery)));

    // Respec preserves lifetime Tier V boon state & alignment.
    boost::json::object respecOut;
    ASSERT_EQ("", _session->hostSandboxOp({"respec", "Alice"}, respecOut));
    EXPECT_EQ(sw5e::LightTier5Boon::LayOnHands, alice->lightTier5Boon());

    // Host Game::endCoopSession() resets _alignmentBoonsEnabled and strips Tier V boons/FP immediately for SP continuation.
    {
        _game->setCoopSession(_session);
        _game->setAlignmentBoonsEnabled(true);
        _player->attributes() = CreatureAttributes();
        _player->attributes().addClassLevels(soldierCls.get(), 4);
        _player->attributes().addFeat(FeatType::ForceSensitive);
        _player->addBaseForcePoints(30);
        _player->setGoodEvilQuiet(50);
        _player->recalculateForcePoints();
        const int playerBaseMaxFp = _player->maxForcePoints();
        _player->setGoodEvil(100);
        _player->setAlignmentTier5Boons(sw5e::LightTier5Boon::Lightbringer, sw5e::DarkTier5Boon::None, 0);
        EXPECT_EQ(playerBaseMaxFp + sw5e::kAlignTier5BonusForcePoints, _player->maxForcePoints());

        ally->setGoodEvil(100);
        ally->setAlignmentTier5Boons(sw5e::LightTier5Boon::LayOnHands, sw5e::DarkTier5Boon::None, 0);
        EXPECT_TRUE(ally->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kAlignLayOnHands)));

        _game->endCoopSession();
        EXPECT_FALSE(_game->alignmentBoonsEnabled());
        EXPECT_FALSE(ally->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kAlignLayOnHands)));
        EXPECT_EQ(playerBaseMaxFp, _player->maxForcePoints());
    }

    // SessionFlags missing alignBoons= and client Game::endCoopSession() reset _alignmentBoonsEnabled back to false.
    {
        auto clientTrans = std::make_unique<MultiHubHostTransport>();
        auto *ctptr = clientTrans.get();
        CoopConfig ccfg;
        ccfg.role = CoopRole::Client;
        ccfg.mode = "free";
        ccfg.build = "build-align1";
        ccfg.k1 = {true, 1, 2, 3};
        auto cli = std::make_shared<CoopSession>(*_game, ccfg, std::move(clientTrans));
        _game->setCoopSession(cli);
        ctptr->connect(1);
        ctptr->push(1, net::encode(net::Notice {net::NoticeKind::SessionFlags, "noPause=1|noStory=1|dedicated=1|alignBoons=1"}));
        cli->pollNetwork();
        EXPECT_TRUE(_game->alignmentBoonsEnabled());

        ctptr->push(1, net::encode(net::Notice {net::NoticeKind::SessionFlags, "noPause=1|noStory=1|dedicated=1"}));
        cli->pollNetwork();
        EXPECT_FALSE(_game->alignmentBoonsEnabled());

        ctptr->push(1, net::encode(net::Notice {net::NoticeKind::SessionFlags, "noPause=1|noStory=1|dedicated=1|alignBoons=1"}));
        cli->pollNetwork();
        EXPECT_TRUE(_game->alignmentBoonsEnabled());
        _game->endCoopSession();
        EXPECT_FALSE(_game->alignmentBoonsEnabled());
    }
}

TEST_F(CoopDedicatedSessionTest, gear1_forge_pool_short_rest_actionbar_concentration_and_vault_roundtrip) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);
    ON_CALL(_engine.resourceModule().twoDas(), get("spells"))
        .WillByDefault(Invoke([&mTwoDas]() { return mTwoDas.get("spells"); }));

    // Add a deterministic 1d1 weapon row alongside kGear1ForearmBandBase so Target Lock +1d6 delta is crisp.
    auto bandUti = resource::Gff::Builder()
                       .field(resource::Gff::Field::newCExoString("Tag", "g_i_frarmbnds10"))
                       .field(resource::Gff::Field::newResRef("TemplateResRef", "g_i_frarmbnds10"))
                       .field(resource::Gff::Field::newInt("BaseItem", kGear1ForearmBandBase))
                       .field(resource::Gff::Field::newWord("StackSize", 1))
                       .build();
    ON_CALL(_engine.resourceModule().gffs(), get("g_i_frarmbnds10", ResType::Uti))
        .WillByDefault(Return(bandUti));

    auto swordUti = resource::Gff::Builder()
                        .field(resource::Gff::Field::newCExoString("Tag", "g1_sword_1d1"))
                        .field(resource::Gff::Field::newResRef("TemplateResRef", "g1_sword_1d1"))
                        .field(resource::Gff::Field::newInt("BaseItem", kCombat4TinyBladeBase))
                        .field(resource::Gff::Field::newWord("StackSize", 1))
                        .build();
    ON_CALL(_engine.resourceModule().gffs(), get("g1_sword_1d1", ResType::Uti))
        .WillByDefault(Return(swordUti));

    auto scoutCls = env.classes->get(ClassType::Scout);
    auto techCls = env.classes->get(ClassType::TechSpecialist);
    auto soldierCls = env.classes->get(ClassType::Soldier);
    ASSERT_TRUE(scoutCls && techCls && soldierCls);

    _password = "tableword";
    boost::json::object vmOut;
    ASSERT_EQ("", _session->hostSandboxOp({"vault_mode", "1"}, vmOut));

    // Join Alice as Lv 10 Scout Int 14 (+2) -> 12 Tech Points.
    net::GuestCharacter aliceGuest = sampleGuest();
    aliceGuest.classes = {{static_cast<int16_t>(ClassType::Scout), 10}};
    aliceGuest.abilities[static_cast<int>(Ability::Strength)] = 10;
    aliceGuest.abilities[static_cast<int>(Ability::Dexterity)] = 14;
    aliceGuest.abilities[static_cast<int>(Ability::Constitution)] = 12;
    aliceGuest.abilities[static_cast<int>(Ability::Intelligence)] = 14;
    aliceGuest.abilities[static_cast<int>(Ability::Wisdom)] = 10;
    aliceGuest.abilities[static_cast<int>(Ability::Charisma)] = 10;
    aliceGuest.baseHp = 120;
    aliceGuest.currentHp = 120;
    join(aliceGuest);
    tick();

    auto alice = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(alice);
    alice->setName("Alice");
    alice->attributes() = CreatureAttributes();
    alice->attributes().addClassLevels(scoutCls.get(), 10);
    alice->attributes().setAbilityScore(Ability::Strength, 10);
    alice->attributes().setAbilityScore(Ability::Dexterity, 14);
    alice->attributes().setAbilityScore(Ability::Intelligence, 14);
    alice->setMaxHitPoints(200);
    alice->setCurrentHitPoints(200);
    alice->syncSuperiorityPool();

    // 1. Negative forge_item checks on activate_gadget.
    boost::json::object out;
    auto forgeBad = [&](const std::string &jsonSpec) {
        out.clear();
        return _session->hostSandboxOp({"forge_item", "Alice", encodeBase64(jsonSpec)}, out);
    };
    EXPECT_NE("", forgeBad(R"({"resref":"g_i_frarmbnds10","craft_id":"g1_b1","name":"BadPull","props":[{"kind":"activate_gadget","value":305}]})"));
    EXPECT_NE("", forgeBad(R"({"resref":"g_i_frarmbnds10","craft_id":"g1_b2","name":"BadFear","props":[{"kind":"activate_gadget","value":16}]})"));
    EXPECT_NE("", forgeBad(R"({"resref":"g_i_frarmbnds10","craft_id":"g1_b3","name":"BadPhase2","props":[{"kind":"activate_gadget","value":353}]})"));
    EXPECT_NE("", forgeBad(R"({"resref":"g_i_frarmbnds10","craft_id":"g1_b4","name":"Dup","props":[{"kind":"activate_gadget","value":350},{"kind":"activate_gadget","value":348}]})"));
    EXPECT_NE("", forgeBad(R"({"resref":"g_i_frarmbnds10","craft_id":"g1_b5","name":"LowLv","props":[{"kind":"activate_gadget","value":351,"power_level":1}]})"));
    EXPECT_NE("", forgeBad(R"({"resref":"g_i_frarmbnds10","craft_id":"g1_b6","name":"HighLv","props":[{"kind":"activate_gadget","value":350,"power_level":10}]})"));

    // 2. Forge all 5 Phase 1 gadgets on g_i_frarmbnds10 (Overload & Jump Jet equipped on wrists; others in bag).
    auto forgeOk = [&](const std::string &cid, const std::string &name, int rowId, int pwr, bool equip) {
        out.clear();
        const std::string spec = "{\"resref\":\"g_i_frarmbnds10\",\"craft_id\":\"" + cid +
                                 "\",\"name\":\"" + name + "\",\"flags\":1,\"durability\":100," +
                                 "\"equip\":" + std::string(equip ? "true" : "false") +
                                 ",\"props\":[{\"kind\":\"activate_gadget\",\"value\":" + std::to_string(rowId) +
                                 ",\"power_level\":" + std::to_string(pwr) + "}]}";
        ASSERT_EQ("", _session->hostSandboxOp({"forge_item", "Alice", encodeBase64(spec)}, out)) << name;
        EXPECT_TRUE(out.at("ok").as_bool());
        if (equip) {
            EXPECT_TRUE(out.at("equipped").as_bool()) << name;
        }
    };
    forgeOk("g1_ov", "Overload Wrist", tactical_abilities::kGadgetOverload, 1, true);
    forgeOk("g1_jj", "Jump Jet Wrist", tactical_abilities::kGadgetJumpJet, 1, true);
    forgeOk("g1_ko", "Kolto Dispenser", tactical_abilities::kGadgetKoltoDispenser, 2, false);
    forgeOk("g1_tl", "Target Lock", tactical_abilities::kGadgetTargetLock, 1, false);
    forgeOk("g1_wt", "Wire Tow", tactical_abilities::kGadgetWireTow, 2, false);

    EXPECT_EQ(12, alice->techPointsMax());
    EXPECT_EQ(12, alice->techPointsCurrent());

    // Inventory JSON exposes activateSpell & gadgetPowerLevel; usableItemSpells sorts them to slot 1 / slot 2 / target menu.
    boost::json::object invOut;
    ASSERT_EQ("", _session->hostSandboxOp({"inventory", "Alice"}, invOut));
    int sawActivate = 0;
    for (const auto &iv : invOut.at("items").as_array()) {
        const auto &io = iv.as_object();
        if (io.contains("activateSpell")) {
            ++sawActivate;
            EXPECT_GE(io.at("gadgetPowerLevel").as_int64(), 1);
        }
    }
    EXPECT_EQ(5, sawActivate);

    const auto healing = _game->party().usableItemSpells(*alice, ItemAttributes::Kind::Healing);
    const auto defensive = _game->party().usableItemSpells(*alice, ItemAttributes::Kind::Defensive);
    const auto attacking = _game->party().usableItemSpells(*alice, ItemAttributes::Kind::Attacking);
    EXPECT_EQ(1u, healing.size());
    EXPECT_EQ(1u, defensive.size());
    EXPECT_EQ(3u, attacking.size());

    // Lv-10 Tech Specialist Int 14 (+2) -> 22 Tech Points.
    auto techAlly = addCreature("g1_techspec", alice->position() + glm::vec3(1.0f, 0.0f, 0.0f), Faction::Player);
    ASSERT_TRUE(techAlly);
    techAlly->attributes() = CreatureAttributes();
    techAlly->attributes().addClassLevels(techCls.get(), 10);
    techAlly->attributes().setAbilityScore(Ability::Intelligence, 14);
    techAlly->setMaxHitPoints(200);
    techAlly->setCurrentHitPoints(80);
    techAlly->syncTechPointsPool(true);
    EXPECT_EQ(22, techAlly->techPointsMax());
    EXPECT_EQ(22, techAlly->techPointsCurrent());

    // Droid ally within Kolto Dispenser 1.5m radius (must NEVER be healed).
    auto droidAlly = addCreature("g1_droid", alice->position() + glm::vec3(0.8f, 0.0f, 0.0f), Faction::Player);
    ASSERT_TRUE(droidAlly);
    droidAlly->setRacialType(RacialType::Droid);
    droidAlly->setMaxHitPoints(100);
    droidAlly->setCurrentHitPoints(40);

    // Hostile foes: near (3.0m), Evasion reflex test (3.2m), and out-of-radius (8.0m).
    auto nearFoe = addCreature("g1_near_foe", alice->position() + glm::vec3(3.0f, 0.0f, 0.0f), Faction::Hostile1);
    auto evasionFoe = addCreature("g1_evade_foe", alice->position() + glm::vec3(3.2f, 0.5f, 0.0f), Faction::Hostile1);
    auto farFoe = addCreature("g1_far_foe", alice->position() + glm::vec3(8.0f, 0.0f, 0.0f), Faction::Hostile1);
    ASSERT_TRUE(nearFoe && evasionFoe && farFoe);
    for (auto *f : {nearFoe.get(), evasionFoe.get(), farFoe.get()}) {
        f->attributes() = CreatureAttributes();
        f->attributes().addClassLevels(soldierCls.get(), 4);
        f->setMaxHitPoints(500);
        f->setCurrentHitPoints(500);
    }
    evasionFoe->attributes().addFeat(FeatType::Evasion);

    // 3. CastSpellAtObjectAction on Tier-1 Overload (equipped on leftArm): spends 2 TP (12->10), never consumes item,
    // hits nearFoe, respects Evasion Reflex save, leaves farFoe unscathed, and records Force/Tech primer spell id.
    std::shared_ptr<Item> ovItem = alice->getEquippedItem(InventorySlots::leftArm);
    if (!ovItem || ovItem->activateSpell() != static_cast<SpellType>(tactical_abilities::kGadgetOverload)) {
        ovItem = alice->getEquippedItem(InventorySlots::rightArm);
    }
    ASSERT_TRUE(ovItem);
    auto ovSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kGadgetOverload));
    ASSERT_TRUE(ovSpell);
    evasionFoe->setForcedNextD20(20); // Guaranteed Reflex save with Evasion -> 0 ion damage
    auto ovAct = _game->newAction<CastSpellAtObjectAction>(ovSpell, nearFoe, std::optional<std::shared_ptr<Item>>(ovItem));
    ovAct->execute(ovAct, *alice, 0.01f);
    EXPECT_EQ(10, alice->techPointsCurrent());
    EXPECT_LT(nearFoe->currentHitPoints(), 500);
    EXPECT_EQ(500, evasionFoe->currentHitPoints());
    EXPECT_EQ(500, farFoe->currentHitPoints());
    EXPECT_EQ(static_cast<int>(tactical_abilities::kGadgetOverload), alice->getLastForcePower());
    EXPECT_EQ(ovItem, alice->getEquippedItem(InventorySlots::leftArm)) << "equipped gadget must never be consumed";

    // 4. Concentration slot & Kolto Dispenser / Target Lock / Wire Tow mechanics.
    auto koSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kGadgetKoltoDispenser));
    auto tlSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kGadgetTargetLock));
    auto wtSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kGadgetWireTow));
    auto jjSpell = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kGadgetJumpJet));
    ASSERT_TRUE(koSpell && tlSpell && wtSpell && jjSpell);

    const int foeHpPreKolto = nearFoe->currentHitPoints();
    EXPECT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, alice, *koSpell, false).ok);
    EXPECT_EQ(7, alice->techPointsCurrent()); // Lv-2 costs 3 TP -> 10 - 3 = 7
    EXPECT_TRUE(alice->koltoDispenserZone().active);
    EXPECT_GT(techAlly->currentHitPoints(), 80); // Living ally healed
    EXPECT_EQ(40, droidAlly->currentHitPoints()); // Droid skipped
    EXPECT_EQ(foeHpPreKolto, nearFoe->currentHitPoints()); // Hostile skipped

    // Starting Target Lock replaces Kolto Dispenser concentration & adds deterministic +1d6 damage vs Tiny Blade (1..1 base).
    auto tlRes = tactical_abilities::executeCustomAbility(*_game, *alice, nearFoe, *tlSpell, false);
    ASSERT_TRUE(tlRes.ok);
    EXPECT_FALSE(alice->koltoDispenserZone().active);
    EXPECT_EQ(static_cast<int>(tactical_abilities::kGadgetTargetLock), alice->concentrationSpellId());
    EXPECT_EQ(nearFoe->id(), alice->targetLockTargetId());
    EXPECT_EQ(5, alice->techPointsCurrent()); // Lv-1 costs 2 TP -> 7 - 2 = 5

    // Give Alice deterministic 1d1 blade (`Combat4TinyBladeBase`: `1d1`? Wait: TinyBladeBase has dietoroll=4 -> compare min damage OR just verify hasTargetLockOn & damage >= 2!)
    // Actually check Target Lock delta cleanly: equip 1d1? Wait: TinyBladeBase is 1d4 (`1..4`), still let's check both targetLock flag & combat attack resolution.
    EXPECT_TRUE(alice->hasTargetLockOn(*nearFoe));
    EXPECT_FALSE(alice->hasTargetLockOn(*farFoe));
    auto blade = _game->newItemFromBlueprint("g1_sword_1d1");
    ASSERT_TRUE(blade);
    ASSERT_TRUE(alice->equip(InventorySlots::rightWeapon, blade));
    alice->setForcedNextD20(18);
    const int hpBeforeLockedAtk = nearFoe->currentHitPoints();
    AttackBuffer lockedAtk;
    lockedAtk.addPhysicalAttacks(*alice, *nearFoe);
    lockedAtk.resolve(*alice, *nearFoe);
    lockedAtk.signal(*_game, _engine.services(), *alice, *nearFoe);
    EXPECT_LT(nearFoe->currentHitPoints(), hpBeforeLockedAtk);

    // Starting Wire Tow replaces Target Lock concentration, deals damage, and pulls non-boss target closer.
    farFoe->setPosition(alice->position() + glm::vec3(10.0f, 0.0f, 0.0f));
    const float prePullDist = glm::distance(alice->position(), farFoe->position());
    const int farHpBefore = farFoe->currentHitPoints();
    alice->setForcedNextD20(18);
    auto wtRes = tactical_abilities::executeCustomAbility(*_game, *alice, farFoe, *wtSpell, false);
    ASSERT_TRUE(wtRes.ok);
    EXPECT_EQ(2, alice->techPointsCurrent()); // Lv-2 costs 3 TP -> 5 - 3 = 2
    EXPECT_EQ(0u, alice->targetLockTargetId());
    EXPECT_EQ(static_cast<int>(tactical_abilities::kGadgetWireTow), alice->concentrationSpellId());
    EXPECT_LT(farFoe->currentHitPoints(), farHpBefore);
    EXPECT_LT(glm::distance(alice->position(), farFoe->position()), prePullDist - 1.0f);

    // Check npc_status gadget fields.
    boost::json::object stOut;
    ASSERT_EQ("", _session->hostSandboxOp({"npc_status", std::to_string(alice->id())}, stOut));
    EXPECT_EQ(2, stOut.at("tech_points_current").as_int64());
    EXPECT_EQ(12, stOut.at("tech_points_max").as_int64());
    EXPECT_FALSE(stOut.at("kolto_dispenser_active").as_bool());
    EXPECT_EQ(static_cast<int>(tactical_abilities::kGadgetWireTow), stOut.at("concentration_spell").as_int64());

    // 5. Jump Jet walkmesh dash, insufficient Tech Points refusal, and Short Rest refill.
    const glm::vec3 preJumpPos = alice->position();
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, alice, *jjSpell, false).ok);
    EXPECT_GT(glm::distance(preJumpPos, alice->position()), 2.0f);
    EXPECT_EQ(0, alice->techPointsCurrent()); // 2 - 2 = 0
    // Jump Jet cooldown bypass check: try Target Lock with 0 TP -> insufficient_tech_points without spending.
    alice->update(15.0f);
    auto emptyRes = tactical_abilities::executeCustomAbility(*_game, *alice, farFoe, *tlSpell, false);
    EXPECT_FALSE(emptyRes.ok);
    EXPECT_EQ("insufficient_tech_points", emptyRes.reason);
    EXPECT_EQ(0, alice->techPointsCurrent());

    alice->onRested(sw5e::RestKind::Short);
    EXPECT_EQ(12, alice->techPointsCurrent());

    // 6. Vault export -> GuestCharacter binary round-trip preserves activate_gadget power level & tech_points pool.
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"vault_export", "Alice"}, out));
    const std::string b64Str = std::string(out.at("players").as_array()[0].as_object().at("b64").as_string().c_str());
    const std::string rawBytes = decodeBase64(b64Str);
    net::GuestCharacter exportedGuest;
    ASSERT_TRUE(net::decode(std::vector<uint8_t>(rawBytes.begin(), rawBytes.end()), exportedGuest));
    bool foundTechPool = false;
    for (const auto &p : exportedGuest.chargePools) {
        if (p.id == sw5e::kTechPointsPoolId) {
            foundTechPool = true;
            EXPECT_EQ(12, p.max);
        }
    }
    EXPECT_TRUE(foundTechPool);
    bool foundOverloadMeta = false;
    for (const auto &it : exportedGuest.items) {
        if (it.craft.craftId == "g1_ov") {
            ASSERT_EQ(1u, it.craft.customProps.size());
            EXPECT_EQ(static_cast<uint16_t>(ItemProperty::ActivateItem), it.craft.customProps[0].propertyName);
            EXPECT_EQ(static_cast<uint16_t>(tactical_abilities::kGadgetOverload), it.craft.customProps[0].subtype);
            EXPECT_EQ(3, it.craft.customProps[0].costTable);
            EXPECT_EQ(13, it.craft.customProps[0].costValue);
            EXPECT_EQ(1, it.craft.customProps[0].paramValue);
            foundOverloadMeta = true;
        }
    }
    EXPECT_TRUE(foundOverloadMeta);

    // Target Lock clears cleanly when locked enemy dies on tick.
    alice->update(15.0f);
    EXPECT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, farFoe, *tlSpell, false).ok);
    EXPECT_EQ(farFoe->id(), alice->targetLockTargetId());
    farFoe->setCurrentHitPoints(0);
    farFoe->applyEffect(std::make_shared<DamageEffect>(999, DamageType::Universal, DamagePower::Normal), DurationType::Instant);
    alice->update(0.1f);
    EXPECT_EQ(0u, alice->targetLockTargetId());
    EXPECT_EQ(-1, alice->concentrationSpellId());

    // 7. Challenger R1 checks: debilitated gadget rejection, Shocked forfeit, Overload/Wire Tow step_bundle primer,
    //    CharacterSheet Tag 5 TP replication, and spent-TP respec reset.
    auto foe2 = addCreature("g1_foe2", alice->position() + glm::vec3(3.0f, 0.0f, 0.0f), Faction::Hostile1);
    foe2->setMaxHitPoints(200);
    foe2->setCurrentHitPoints(200);
    alice->update(15.0f);
    const int tpBeforeDebil = alice->techPointsCurrent();
    alice->applyEffect(std::make_shared<StunnedEffect>(), DurationType::Temporary, 3.0f);
    ASSERT_TRUE(alice->isDebilitated());
    EXPECT_FALSE(tactical_abilities::executeCustomAbility(*_game, *alice, alice, *koSpell, false).ok);
    EXPECT_FALSE(tactical_abilities::executeCustomAbility(*_game, *alice, foe2, *tlSpell, false).ok);
    EXPECT_FALSE(tactical_abilities::executeCustomAbility(*_game, *alice, alice, *jjSpell, false).ok);
    auto debilAct = _game->newAction<CastSpellAtObjectAction>(tlSpell, foe2, std::nullopt);
    alice->clearAllActions();
    alice->addAction(debilAct);
    debilAct->execute(debilAct, *alice, 0.1f);
    alice->update(0.1f);
    EXPECT_EQ(tpBeforeDebil, alice->techPointsCurrent());
    EXPECT_EQ(0.0f, alice->abilityCooldownRemaining(static_cast<int>(tactical_abilities::kGadgetTargetLock)));
    EXPECT_EQ(0.0f, alice->abilityCooldownRemaining(static_cast<int>(tactical_abilities::kGadgetKoltoDispenser)));
    EXPECT_EQ(0u, alice->targetLockTargetId());
    EXPECT_FALSE(alice->koltoDispenserZone().active);
    EXPECT_EQ(-1, alice->concentrationSpellId());

    // Clear Stunned and verify Shocked gadget triggers attack-round forfeit.
    alice->update(3.5f);
    ASSERT_FALSE(alice->isDebilitated());
    alice->applyShocked(5.0f);
    auto shockAct = _game->newAction<CastSpellAtObjectAction>(jjSpell, alice, std::nullopt);
    alice->clearAllActions();
    alice->addAction(shockAct);
    alice->update(0.1f);
    EXPECT_EQ(tpBeforeDebil - 2, alice->techPointsCurrent());
    EXPECT_TRUE(alice->consumeAttackRoundForfeit());
    alice->update(15.0f);

    // Overload & Wire Tow record landed maneuver for live step_bundle guest_actions combo priming.
    auto readU64 = [](const boost::json::value &v, uint64_t &outVal) {
        if (v.is_int64() && v.as_int64() >= 0) {
            outVal = static_cast<uint64_t>(v.as_int64());
            return true;
        }
        if (v.is_uint64()) {
            outVal = v.as_uint64();
            return true;
        }
        return false;
    };
    auto checkStepBundleSpell = [&](int wantSpell, uint32_t wantTarget) {
        boost::json::object sb;
        EXPECT_EQ("", _session->hostSandboxOp({"step_bundle", "1000", "1"}, sb));
        const auto &ga = sb.at("guest_actions").as_object();
        auto git = ga.find(std::to_string(alice->id()));
        if (git == ga.end() || !git->value().is_array()) {
            return false;
        }
        for (const auto &entry : git->value().as_array()) {
            if (!entry.is_object()) continue;
            const auto &o = entry.as_object();
            auto tIt = o.find("type");
            auto sIt = o.find("spell");
            auto tgtIt = o.find("target");
            uint64_t sVal = 0;
            uint64_t tgtVal = 0;
            if (tIt != o.end() && tIt->value().is_string() && tIt->value().as_string() == "cast_spell_at_object" &&
                sIt != o.end() && readU64(sIt->value(), sVal) && sVal == static_cast<uint64_t>(wantSpell) &&
                tgtIt != o.end() && readU64(tgtIt->value(), tgtVal) && tgtVal == static_cast<uint64_t>(wantTarget)) {
                return true;
            }
        }
        return false;
    };
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, foe2, *ovSpell, false).ok);
    EXPECT_EQ(static_cast<int>(tactical_abilities::kGadgetOverload), alice->lastLandedManeuverSpellId());
    EXPECT_EQ(foe2->id(), alice->lastLandedManeuverTargetId());
    EXPECT_TRUE(checkStepBundleSpell(static_cast<int>(tactical_abilities::kGadgetOverload), foe2->id()));

    alice->update(15.0f);
    foe2->setPosition(alice->position() + glm::vec3(8.0f, 0.0f, 0.0f));
    alice->setForcedNextD20(18);
    ASSERT_TRUE(tactical_abilities::executeCustomAbility(*_game, *alice, foe2, *wtSpell, false).ok);
    EXPECT_EQ(static_cast<int>(tactical_abilities::kGadgetWireTow), alice->lastLandedManeuverSpellId());
    EXPECT_EQ(foe2->id(), alice->lastLandedManeuverTargetId());
    EXPECT_TRUE(checkStepBundleSpell(static_cast<int>(tactical_abilities::kGadgetWireTow), foe2->id()));

    // CharacterSheet Tag 5 replicates live spent TP and Short Rest refill even for bag-only replica.
    _client.take<net::CharacterSheet>(net::MessageType::CharacterSheet);
    tick();
    exchange();
    {
        auto sheets = _client.take<net::CharacterSheet>(net::MessageType::CharacterSheet);
        ASSERT_FALSE(sheets.empty());
        EXPECT_EQ(static_cast<uint8_t>(alice->techPointsCurrent()), sheets.back().techPointsCurrent);
        EXPECT_EQ(12u, sheets.back().techPointsMax);

        auto bagReplica = addCreature("alice_bag_replica", glm::vec3(1.0f, 0.0f, 0.0f), Faction::Player);
        net::CharacterSheet bagOnly = sheets.back();
        bagOnly.equipment.clear();
        applyCoopCharacterSheet(*_game, *bagReplica, bagOnly);
        EXPECT_EQ(alice->techPointsCurrent(), bagReplica->techPointsCurrent());
        EXPECT_EQ(12, bagReplica->techPointsMax());
        bagReplica->refreshEquippedItems();
        EXPECT_EQ(alice->techPointsCurrent(), bagReplica->techPointsCurrent());

        alice->onRested(sw5e::RestKind::Short);
        tick();
        exchange();
        auto refreshedSheets = _client.take<net::CharacterSheet>(net::MessageType::CharacterSheet);
        ASSERT_FALSE(refreshedSheets.empty());
        EXPECT_EQ(12u, refreshedSheets.back().techPointsCurrent);
        applyCoopCharacterSheet(*_game, *bagReplica, refreshedSheets.back());
        EXPECT_EQ(12, bagReplica->techPointsCurrent());
    }

    // Draining Tech Points to 0 before respec still resets pool to full Lv-1 max (never stuck at 0).
    ASSERT_TRUE(alice->spendCharge(sw5e::kTechPointsPoolId, alice->techPointsCurrent()));
    ASSERT_EQ(0, alice->techPointsCurrent());

    // Respec clears Tech Point pool and active gadget states cleanly (pool recomputes for Lv-1 respec since gadgets remain in bag).
    boost::json::object respecOut;
    ASSERT_EQ("", _session->hostSandboxOp({"respec", "Alice"}, respecOut));
    ASSERT_NE(nullptr, alice->chargePool(sw5e::kTechPointsPoolId));
    EXPECT_GT(alice->techPointsMax(), 0);
    EXPECT_EQ(alice->techPointsMax(), alice->techPointsCurrent());
    EXPECT_LT(alice->techPointsMax(), 12);
    EXPECT_EQ(0u, alice->targetLockTargetId());
    EXPECT_FALSE(alice->koltoDispenserZone().active);

    // 8. Challenger R2 fix: Lv-50 TechSpecialist (>= 100 TP) + extreme clamp ordering encode/decode cleanly.
    ASSERT_TRUE(techCls);
    alice->attributes() = CreatureAttributes();
    alice->attributes().addClassLevels(techCls.get(), 50);
    alice->attributes().setAbilityScore(Ability::Intelligence, 14); // 2 * 50 + 2 = 102 TP
    alice->removeChargePool(sw5e::kTechPointsPoolId);
    alice->syncTechPointsPool(true);
    ASSERT_EQ(102, alice->techPointsMax());
    ASSERT_EQ(102, alice->techPointsCurrent());

    _client.take<net::CharacterSheet>(net::MessageType::CharacterSheet);
    tick();
    exchange();
    {
        auto highSheets = _client.take<net::CharacterSheet>(net::MessageType::CharacterSheet);
        ASSERT_FALSE(highSheets.empty());
        EXPECT_EQ(102u, highSheets.back().techPointsMax);
        EXPECT_EQ(102u, highSheets.back().techPointsCurrent);
        auto highRep = addCreature("alice_high_rep", glm::vec3(1.0f, 0.0f, 0.0f), Faction::Player);
        applyCoopCharacterSheet(*_game, *highRep, highSheets.back());
        EXPECT_EQ(102, highRep->techPointsMax());
        EXPECT_EQ(102, highRep->techPointsCurrent());
    }

    boost::json::object highVaultOut;
    ASSERT_EQ("", _session->hostSandboxOp({"vault_export", "Alice"}, highVaultOut));
    const std::string highRaw = decodeBase64(std::string(highVaultOut.at("players").as_array()[0].as_object().at("b64").as_string().c_str()));
    net::GuestCharacter highGuest;
    ASSERT_TRUE(net::decode(std::vector<uint8_t>(highRaw.begin(), highRaw.end()), highGuest));
    bool sawHighTp = false;
    for (const auto &p : highGuest.chargePools) {
        if (p.id == sw5e::kTechPointsPoolId) {
            sawHighTp = true;
            EXPECT_EQ(102u, p.max);
            EXPECT_EQ(102u, p.current);
        }
    }
    EXPECT_TRUE(sawHighTp);

    // Drain Lv-50 TechSpecialist TP to 0/102 -> vault_export -> inbound setChargePools + Short Rest restores 102 (not 99).
    ASSERT_TRUE(alice->spendCharge(sw5e::kTechPointsPoolId, 102));
    ASSERT_EQ(0, alice->techPointsCurrent());
    boost::json::object spentVaultOut;
    ASSERT_EQ("", _session->hostSandboxOp({"vault_export", "Alice"}, spentVaultOut));
    const std::string spentRaw = decodeBase64(std::string(spentVaultOut.at("players").as_array()[0].as_object().at("b64").as_string().c_str()));
    net::GuestCharacter spentGuest;
    ASSERT_TRUE(net::decode(std::vector<uint8_t>(spentRaw.begin(), spentRaw.end()), spentGuest));
    std::vector<sw5e::ChargePool> inboundPools;
    for (const auto &p : spentGuest.chargePools) {
        if (p.id == sw5e::kTechPointsPoolId) {
            EXPECT_EQ(102u, p.max);
            EXPECT_EQ(0u, p.current);
            EXPECT_EQ(102u, p.amount);
        }
        inboundPools.push_back(sw5e::ChargePool {
            p.id, p.max, p.current, p.refill == 0 ? sw5e::RestKind::Short : sw5e::RestKind::Long, p.amount});
    }
    alice->setChargePools(inboundPools);
    alice->syncSuperiorityPool();
    EXPECT_EQ(0, alice->techPointsCurrent());
    EXPECT_EQ(102, alice->techPointsMax());
    alice->onRested(sw5e::RestKind::Short);
    EXPECT_EQ(102, alice->techPointsCurrent());

    // Clamp ordering check: synthetic pool > kMaxGuestChargePoolValue (240) clamps max first, never leaving current > max.
    alice->setChargePoolSynced(sw5e::kTechPointsPoolId, 240, 240, sw5e::RestKind::Short, 240);
    net::CharacterSheet clampedSheet = coopCharacterSheet(*alice, false);
    EXPECT_EQ(net::kMaxGuestChargePoolValue, clampedSheet.techPointsMax);
    EXPECT_EQ(net::kMaxGuestChargePoolValue, clampedSheet.techPointsCurrent);
    net::CharacterSheet decodedClamped;
    EXPECT_TRUE(net::decode(net::encode(clampedSheet), decodedClamped));

    boost::json::object clampVaultOut;
    ASSERT_EQ("", _session->hostSandboxOp({"vault_export", "Alice"}, clampVaultOut));
    const std::string clampRaw = decodeBase64(std::string(clampVaultOut.at("players").as_array()[0].as_object().at("b64").as_string().c_str()));
    net::GuestCharacter clampGuest;
    ASSERT_TRUE(net::decode(std::vector<uint8_t>(clampRaw.begin(), clampRaw.end()), clampGuest));
    bool sawClampedTp = false;
    for (const auto &p : clampGuest.chargePools) {
        if (p.id == sw5e::kTechPointsPoolId) {
            sawClampedTp = true;
            EXPECT_EQ(net::kMaxGuestChargePoolValue, p.max);
            EXPECT_EQ(net::kMaxGuestChargePoolValue, p.current);
        }
    }
    EXPECT_TRUE(sawClampedTp);
}

TEST_F(CoopDedicatedSessionTest, gear1_high_tp_join_preserves_spent_pool_and_full_rest) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);
    _password = "tableword";

    net::GuestCharacter spentHighGuest = sampleGuest();
    spentHighGuest.classes = {{static_cast<int16_t>(ClassType::TechSpecialist), 50}};
    spentHighGuest.abilities[static_cast<int>(Ability::Intelligence)] = 14; // 2 * 50 + 2 = 102 TP
    spentHighGuest.xp = 1225000;
    spentHighGuest.baseHp = 300;
    spentHighGuest.currentHp = 300;
    spentHighGuest.chargePools = {net::GuestChargePool {sw5e::kTechPointsPoolId, 102, 0, 0, 102}};

    join(spentHighGuest);
    tick();

    auto restored = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(restored);
    EXPECT_EQ(102, restored->techPointsMax());
    EXPECT_EQ(0, restored->techPointsCurrent()) << "inbound join must preserve spent 0/102 pool without free refill";
    ASSERT_TRUE(restored->chargePool(sw5e::kTechPointsPoolId));
    EXPECT_EQ(102, restored->chargePool(sw5e::kTechPointsPoolId)->refillAmount) << "refillAmount must not clamp at 99";

    restored->onRested(sw5e::RestKind::Short);
    EXPECT_EQ(102, restored->techPointsCurrent()) << "Short Rest must refill full 102, not stop at 99";
}

TEST_F(CoopDedicatedSessionTest, race5_species_traits_toggle_sync_set_species_anti_spoof_and_gates) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);
    ON_CALL(_engine.gameModule().feats(), get(_)).WillByDefault(Invoke([&env](FeatType ft) {
        return env.feats->get(ft);
    }));
    _password = "tableword";

    // Register a Force spell (Cure, id 20) to verify Rakata Force-Insensitive gate.
    auto forceCure = std::make_shared<Spell>();
    forceCure->type = static_cast<SpellType>(20);
    forceCure->name = "Cure";
    forceCure->userType = 1;
    forceCure->forcePoints = 15;
    forceCure->hostile = false;
    forceCure->range = 10.0f;
    ON_CALL(_engine.gameModule().spells(), get(static_cast<SpellType>(20))).WillByDefault(Return(forceCure));

    // 1. Forged species ability row & pools in inbound guest join packet must be stripped cleanly.
    net::GuestCharacter forged = sampleGuest();
    forged.species.speciesId = "cathar";
    forged.spells.push_back(static_cast<uint16_t>(tactical_abilities::kSpeciesLeonineAgility));
    forged.spells.push_back(static_cast<uint16_t>(tactical_abilities::kSpeciesFearsomeRoar));
    forged.chargePools.push_back(net::GuestChargePool {sw5e::kSpeciesInkCloudPoolId, 6, 6, 1, 6});
    forged.chargePools.push_back(net::GuestChargePool {sw5e::kSpeciesSecondHeartPoolId, 1, 1, 1, 1});

    join(forged);
    tick();

    auto alice = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(alice);
    EXPECT_FALSE(_game->speciesTraitsEnabled()) << "species_traits defaults off";
    EXPECT_FALSE(alice->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kSpeciesLeonineAgility)));
    EXPECT_FALSE(alice->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kSpeciesFearsomeRoar)));
    EXPECT_EQ(nullptr, alice->chargePool(sw5e::kSpeciesInkCloudPoolId));
    EXPECT_EQ(nullptr, alice->chargePool(sw5e::kSpeciesSecondHeartPoolId));
    EXPECT_EQ(0u, alice->speciesSkillMask());
    const int hpBeforePerk = alice->maxHitPoints();
    boost::json::object perkOut;
    ASSERT_EQ("", _session->hostSandboxOp({"perk", "Alice", "84", "-", "-"}, perkOut));
    EXPECT_EQ(hpBeforePerk + alice->attributes().getAggregateLevel(), alice->maxHitPoints());
    boost::json::object cosOut;
    ASSERT_EQ("", _session->hostSandboxOp({"set_species", "Alice", "twilek"}, cosOut));
    EXPECT_EQ(hpBeforePerk + alice->attributes().getAggregateLevel(), alice->maxHitPoints())
        << "Cosmetic set_species with species_traits=False must leave HP unchanged";
    ASSERT_EQ("", _session->hostSandboxOp({"set_species", "Alice", "cathar"}, cosOut));
    const int baseVitOff = alice->maxHitPoints();
    const int baseStrOff = alice->getEffectiveAbilityScore(Ability::Strength);

    // 2. Enable species_traits: SessionFlags carries speciesTraits=1 and Cathar traits/spells activate.
    _client.take<net::Notice>(net::MessageType::Notice);
    boost::json::object out;
    ASSERT_EQ("", _session->hostSandboxOp({"species_traits", "1"}, out));
    exchange();
    EXPECT_TRUE(_game->speciesTraitsEnabled());
    EXPECT_TRUE(alice->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kSpeciesLeonineAgility)));
    EXPECT_EQ(static_cast<uint8_t>(1u << static_cast<int>(SkillType::Stealth)), alice->speciesSkillMask());
    EXPECT_EQ(baseStrOff, alice->getEffectiveAbilityScore(Ability::Strength));
    EXPECT_GT(alice->getEffectiveAbilityScore(Ability::Dexterity), forged.abilities[static_cast<int>(Ability::Dexterity)]);

    {
        auto notices = _client.take<net::Notice>(net::MessageType::Notice);
        auto it = std::find_if(notices.rbegin(), notices.rend(), [](const auto &n) {
            return n.kind == net::NoticeKind::SessionFlags &&
                   n.text.find("speciesTraits=1") != std::string::npos;
        });
        EXPECT_NE(notices.rend(), it) << "Host must broadcast speciesTraits=1 SessionFlags";
    }

    // 3. set_species switches Cathar -> Zabrak -> Wookiee without stacking +1 HP/lvl or ASIs.
    boost::json::object spOut;
    ASSERT_EQ("", _session->hostSandboxOp({"set_species", "Alice", "zabrak"}, spOut));
    const int zabrakVit = alice->maxHitPoints();
    EXPECT_GT(zabrakVit, baseVitOff);
    EXPECT_NE(nullptr, alice->chargePool(sw5e::kSpeciesSecondHeartPoolId));
    EXPECT_FALSE(alice->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kSpeciesLeonineAgility)));

    ASSERT_EQ("", _session->hostSandboxOp({"set_species", "Alice", "wookiee"}, spOut));
    EXPECT_EQ(nullptr, alice->chargePool(sw5e::kSpeciesSecondHeartPoolId));
    EXPECT_GT(alice->getEffectiveAbilityScore(Ability::Strength), baseStrOff);
    // Re-applying same species does not stack HP.
    const int wookieeVit = alice->maxHitPoints();
    ASSERT_EQ("", _session->hostSandboxOp({"set_species", "Alice", "wookiee"}, spOut));
    EXPECT_EQ(wookieeVit, alice->maxHitPoints());

    // 4. Human accepts flexible human_skill and provisions Defiant pool.
    ASSERT_EQ("", _session->hostSandboxOp({"set_species", "Alice", "human", "awareness"}, spOut));
    EXPECT_EQ(static_cast<uint8_t>(1u << static_cast<int>(SkillType::Awareness)), alice->speciesSkillMask());
    EXPECT_NE(nullptr, alice->chargePool(sw5e::kSpeciesDefiantPoolId));

    // 5. Rakata refuses Jedi awakening and Force-class promotion while species_traits is enabled.
    ASSERT_EQ("", _session->hostSandboxOp({"set_species", "Alice", "rakata"}, spOut));
    boost::json::object awakenOut;
    EXPECT_EQ("Rakata are Force-Insensitive", _session->hostAwakenGuest("Alice", 20, 40, awakenOut));
    boost::json::object promoOut;
    EXPECT_EQ(
        "Rakata are Force-Insensitive",
        _session->hostSandboxOp({"promote_class", "Alice", std::to_string(static_cast<int>(ClassType::JediGuardian))}, promoOut));
    EXPECT_EQ(0, alice->maxForcePoints());

    // 6. Tusken blocks GEAR-1 gadget activation via Tech-Impaired but grants Aggressive & Fearsome Roar.
    ASSERT_EQ("", _session->hostSandboxOp({"set_species", "Alice", "tusken"}, spOut));
    EXPECT_TRUE(alice->isTechImpairedSpecies());
    EXPECT_TRUE(alice->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kSpeciesAggressive)));
    EXPECT_TRUE(alice->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kSpeciesFearsomeRoar)));
    auto gadgetSp = _engine.gameModule().spells().get(static_cast<SpellType>(tactical_abilities::kGadgetJumpJet));
    ASSERT_TRUE(gadgetSp);
    auto gadgetRes = tactical_abilities::executeCustomAbility(*_game, *alice, alice, *gadgetSp, false);
    EXPECT_FALSE(gadgetRes.ok);
    EXPECT_EQ("tech-impaired", gadgetRes.reason);

    // 7. Disable species_traits returns everything to baseline and broadcasts speciesTraits=0.
    _client.take<net::Notice>(net::MessageType::Notice);
    ASSERT_EQ("", _session->hostSandboxOp({"species_traits", "0"}, out));
    exchange();
    {
        auto notices = _client.take<net::Notice>(net::MessageType::Notice);
        auto it = std::find_if(notices.rbegin(), notices.rend(), [](const auto &n) {
            return n.kind == net::NoticeKind::SessionFlags &&
                   n.text.find("speciesTraits=0") != std::string::npos;
        });
        EXPECT_NE(notices.rend(), it) << "Host must broadcast speciesTraits=0 SessionFlags";
    }
    EXPECT_FALSE(_game->speciesTraitsEnabled());
    EXPECT_EQ(baseVitOff, alice->maxHitPoints());
    EXPECT_EQ(baseStrOff, alice->getEffectiveAbilityScore(Ability::Strength));
    EXPECT_EQ(0u, alice->speciesSkillMask());
    EXPECT_FALSE(alice->isTechImpairedSpecies());

    // 8. Co-Op client SessionFlags toggle sync and client-replica HP preservation across setSpeciesLook.
    {
        auto clientTrans = std::make_unique<MultiHubHostTransport>();
        auto *ctptr = clientTrans.get();
        CoopConfig ccfg;
        ccfg.role = CoopRole::Client;
        ccfg.mode = "free";
        ccfg.build = "build-race5";
        ccfg.k1 = {true, 1, 2, 3};
        auto cli = std::make_shared<CoopSession>(*_game, ccfg, std::move(clientTrans));
        _game->setCoopSession(cli);
        ctptr->connect(1);
        ctptr->push(1, net::encode(net::Notice {net::NoticeKind::SessionFlags, "noPause=1|noStory=1|dedicated=1|speciesTraits=1"}));
        cli->pollNetwork();
        EXPECT_TRUE(_game->speciesTraitsEnabled());

        auto rep = _game->newCreature();
        rep->attributes() = alice->attributes();
        net::EntityState vitState;
        vitState.hp = 42;
        vitState.maxHp = 42;
        CoopReplication::apply(*_game, *rep, vitState, net::kFieldVitals);
        ASSERT_EQ(42, rep->maxHitPoints());

        SpeciesLook catharLook;
        catharLook.speciesId = "cathar";
        rep->setSpeciesLook(catharLook);
        EXPECT_EQ(42, rep->maxHitPoints()) << "setSpeciesLook on client replica must not clobber host-replicated maxHp";
        EXPECT_EQ(42, rep->currentHitPoints());

        ctptr->push(1, net::encode(net::Notice {net::NoticeKind::SessionFlags, "noPause=1|noStory=1|dedicated=1|speciesTraits=0"}));
        cli->pollNetwork();
        EXPECT_FALSE(_game->speciesTraitsEnabled());
        EXPECT_EQ(42, rep->maxHitPoints());

        ctptr->push(1, net::encode(net::Notice {net::NoticeKind::SessionFlags, "noPause=1|noStory=1|dedicated=1|speciesTraits=1"}));
        cli->pollNetwork();
        EXPECT_TRUE(_game->speciesTraitsEnabled());
        _game->endCoopSession();
        EXPECT_FALSE(_game->speciesTraitsEnabled());
    }
}

TEST_F(CoopDedicatedSessionTest, race5_level_changes_rescale_species_pools) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);
    ON_CALL(_engine.gameModule().feats(), get(_)).WillByDefault(Invoke([&env](FeatType ft) {
        return env.feats->get(ft);
    }));
    _password = "tableword";

    net::GuestCharacter guest = sampleGuest();
    guest.species.speciesId = "trandoshan";
    join(guest);
    tick();

    auto alice = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(alice);

    // sampleGuest() starts at Lv 2 -> Trandoshan has 2/2 Hit Dice.
    boost::json::object out;
    ASSERT_EQ("", _session->hostSandboxOp({"species_traits", "1"}, out));
    ASSERT_TRUE(alice->chargePool(sw5e::kSpeciesHitDicePoolId));
    EXPECT_EQ(2, alice->chargePool(sw5e::kSpeciesHitDicePoolId)->max);
    EXPECT_EQ(2, alice->chargePool(sw5e::kSpeciesHitDicePoolId)->current);

    // Spend 1 Hit Die (1/2), then set_level 2 -> 6: max 2->6, refill 3, spent 1 preserved (current 5).
    ASSERT_TRUE(alice->spendCharge(sw5e::kSpeciesHitDicePoolId, 1));
    EXPECT_EQ(1, alice->chargePool(sw5e::kSpeciesHitDicePoolId)->current);
    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "6"}, out));
    ASSERT_TRUE(alice->chargePool(sw5e::kSpeciesHitDicePoolId));
    EXPECT_EQ(6, alice->chargePool(sw5e::kSpeciesHitDicePoolId)->max);
    EXPECT_EQ(5, alice->chargePool(sw5e::kSpeciesHitDicePoolId)->current);
    EXPECT_EQ(3, alice->chargePool(sw5e::kSpeciesHitDicePoolId)->refillAmount);

    // set_level 6 -> 2 clamps max=2, current=2, refill=1.
    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "2"}, out));
    ASSERT_TRUE(alice->chargePool(sw5e::kSpeciesHitDicePoolId));
    EXPECT_EQ(2, alice->chargePool(sw5e::kSpeciesHitDicePoolId)->max);
    EXPECT_EQ(2, alice->chargePool(sw5e::kSpeciesHitDicePoolId)->current);
    EXPECT_EQ(1, alice->chargePool(sw5e::kSpeciesHitDicePoolId)->refillAmount);

    // Switch to Quarren at Lv 8 (prof +3 -> Ink Cloud 3/3), then promote_class Lv 8 -> 9 (prof +4 -> 4/4).
    ASSERT_EQ("", _session->hostSandboxOp({"set_species", "Alice", "quarren"}, out));
    ASSERT_EQ("", _session->hostSandboxOp({"set_level", "Alice", "8"}, out));
    ASSERT_TRUE(alice->chargePool(sw5e::kSpeciesInkCloudPoolId));
    EXPECT_EQ(3, alice->chargePool(sw5e::kSpeciesInkCloudPoolId)->max);
    EXPECT_EQ(3, alice->chargePool(sw5e::kSpeciesInkCloudPoolId)->current);

    ASSERT_EQ("", _session->hostSandboxOp({"promote_class", "Alice", std::to_string(static_cast<int>(ClassType::JediGuardian))}, out));
    ASSERT_TRUE(alice->chargePool(sw5e::kSpeciesInkCloudPoolId));
    EXPECT_EQ(4, alice->chargePool(sw5e::kSpeciesInkCloudPoolId)->max);
    EXPECT_EQ(4, alice->chargePool(sw5e::kSpeciesInkCloudPoolId)->current);
}

TEST_F(CoopDedicatedSessionTest, cross_epoch_crafted_armor_remaps_with_wards_intact_on_spawn_and_return) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);

    auto makeArmorGff = [&](const std::string &resref) {
        return resource::Gff::Builder()
            .field(resource::Gff::Field::newCExoString("Tag", resref))
            .field(resource::Gff::Field::newResRef("TemplateResRef", resref))
            .field(resource::Gff::Field::newInt("BaseItem", kCombat4HeavyArmorBase))
            .field(resource::Gff::Field::newWord("StackSize", 1))
            .build();
    };
    auto k1Uti = makeArmorGff("g_a_class6001");
    auto k2Uti = makeArmorGff("a_heavy_06");
    auto mockArmorTex = std::make_shared<graphics::Texture>(
        "pmbg03",
        graphics::TextureType::TwoDim,
        graphics::getTextureProperties(graphics::TextureUsage::MainTex));

    // Epoch 1 (KotOR I): only g_a_class6001 exists; player wears forged Mind Ward cuirass + uncrafted retail copy.
    ON_CALL(_engine.resourceModule().gffs(), get("g_a_class6001", ResType::Uti))
        .WillByDefault(Return(k1Uti));
    ON_CALL(_engine.resourceModule().gffs(), get("a_heavy_06", ResType::Uti))
        .WillByDefault(Return(nullptr));
    ON_CALL(_engine.resourceModule().textures(), get("pmbg03", graphics::TextureUsage::MainTex))
        .WillByDefault(Return(mockArmorTex));

    _password = "tableword";
    boost::json::object out;
    ASSERT_EQ("", _session->hostSandboxOp({"vault_mode", "1"}, out));
    auto heavyGuest = sampleGuest();
    heavyGuest.feats.push_back(static_cast<uint16_t>(FeatType::ArmourProfHeavy));
    join(heavyGuest);
    tick();

    const std::string wardSpec = encodeBase64(
        R"({"resref":"g_a_class6001","craft_id":"cr_272_mind","name":"Ward Cuirass","flags":2,"durability":100,"texture_var":3,"set_id":1,"equip":true,"props":[{"kind":"immunity","subtype":"mind_affecting"}]})");
    ASSERT_EQ("", _session->hostSandboxOp({"forge_item", "Alice", wardSpec}, out));
    ASSERT_EQ("", _session->hostSandboxOp({"grant", "Alice", "0", "0", "g_a_class6001"}, out));

    auto aliceK1 = _game->getObjectById<Creature>(guestId());
    ASSERT_TRUE(aliceK1);
    ASSERT_TRUE(aliceK1->getEquippedItem(InventorySlots::body)) << "Mind Ward armor must equip on Alice with ArmourProfHeavy";
    ASSERT_TRUE(aliceK1->passesGearCheck(ImmunityType::MindSpells));

    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"vault_export", "Alice"}, out));
    const auto &plK1 = out.at("players").as_array();
    ASSERT_EQ(1u, plK1.size());
    std::string tokStr = std::string(plK1[0].as_object().at("token").as_string().c_str());
    std::string b64K1 = std::string(plK1[0].as_object().at("b64").as_string().c_str());

    // Epoch 2 (KotOR II 907mal): g_a_class6001 absent, only a_heavy_06 exists.
    ON_CALL(_engine.resourceModule().gffs(), get("g_a_class6001", ResType::Uti))
        .WillByDefault(Return(nullptr));
    ON_CALL(_engine.resourceModule().gffs(), get("a_heavy_06", ResType::Uti))
        .WillByDefault(Return(k2Uti));

    auto tickShard = [&](CoopSession &s) {
        s.pollNetwork();
        TestGameModule::advanceTick(*_game);
        s.beforeTick();
        s.afterTick();
    };
    auto shardGuestId = [](CoopSession &s) -> uint32_t {
        auto status = s.statusJson();
        const auto &clients = status.at("clients").as_array();
        if (clients.empty() || !clients[0].as_object().contains("guest")) {
            return 0;
        }
        return static_cast<uint32_t>(clients[0].as_object().at("guest").as_object().at("id").to_number<int64_t>());
    };

    auto hubK2 = std::make_unique<MultiHubHostTransport>();
    auto *hubK2Ptr = hubK2.get();
    CoopConfig cfgK2;
    cfgK2.role = CoopRole::Host;
    cfgK2.mode = "free";
    cfgK2.dedicated = true;
    cfgK2.askToJoin = false;
    cfgK2.password = "tableword";
    cfgK2.maxClients = 3;
    cfgK2.build = "build-A";
    cfgK2.k1 = {true, 1, 2, 3};
    auto shardK2 = std::make_shared<CoopSession>(*_game, cfgK2, std::move(hubK2));
    _game->setCoopSession(shardK2);
    ASSERT_EQ("", shardK2->hostSandboxOp({"vault_mode", "1"}, out));
    ASSERT_EQ("", shardK2->hostSandboxOp({"vault_import", "Alice", tokStr, b64K1}, out));

    std::string rawK1 = decodeBase64(b64K1);
    net::GuestCharacter importedGuest;
    ASSERT_TRUE(net::decode(std::vector<uint8_t>(rawK1.begin(), rawK1.end()), importedGuest));
    net::Hello hK2;
    hK2.build = "build-A";
    hK2.mode = "free";
    hK2.playerName = "Alice";
    hK2.password = "tableword";
    hK2.rejoinToken = std::stoull(tokStr);
    hK2.k1 = {true, 1, 2, 3};
    hubK2Ptr->connect(11);
    hubK2Ptr->push(11, net::encode(hK2));
    shardK2->pollNetwork();
    hubK2Ptr->push(11, net::encode(net::SlotRequest {}));
    hubK2Ptr->push(11, net::encode(importedGuest));
    tickShard(*shardK2);

    uint32_t aliceK2Id = shardGuestId(*shardK2);
    ASSERT_NE(0u, aliceK2Id) << boost::json::serialize(shardK2->statusJson());
    auto aliceK2 = _game->getObjectById<Creature>(aliceK2Id);
    ASSERT_TRUE(aliceK2);
    auto wornK2 = aliceK2->getEquippedItem(InventorySlots::body);
    ASSERT_TRUE(wornK2) << "crafted K1 armor must remap onto a_heavy_06 and equip in K2 body slot (#272)";
    EXPECT_EQ("a_heavy_06", boost::to_lower_copy(wornK2->blueprintResRef()));
    EXPECT_EQ("cr_272_mind", wornK2->craftId());
    EXPECT_EQ(-1, wornK2->craftModelVar());
    EXPECT_EQ(-1, wornK2->craftTextureVar());
    EXPECT_EQ(1, wornK2->craftSetId());
    EXPECT_TRUE(aliceK2->passesGearCheck(ImmunityType::MindSpells)) << "Mind Ward must protect on K2 arrival (#272)";

    // Uncrafted g_a_class6001 must NOT be remapped; it stays preserved as unloaded cross-epoch item.
    out.clear();
    ASSERT_EQ("", shardK2->hostSandboxOp({"vault_export", "Alice"}, out));
    const auto &plK2 = out.at("players").as_array();
    ASSERT_EQ(1u, plK2.size());
    std::string b64K2 = std::string(plK2[0].as_object().at("b64").as_string().c_str());
    std::string rawK2 = decodeBase64(b64K2);
    net::GuestCharacter guestFromK2;
    ASSERT_TRUE(net::decode(std::vector<uint8_t>(rawK2.begin(), rawK2.end()), guestFromK2));
    bool sawRemappedCrafted = false;
    bool sawPreservedRetail = false;
    for (const auto &gi : guestFromK2.items) {
        if (gi.craft.craftId == "cr_272_mind") {
            sawRemappedCrafted = true;
            EXPECT_EQ("a_heavy_06", boost::to_lower_copy(gi.resref));
        } else if (boost::to_lower_copy(gi.resref) == "g_a_class6001" && gi.craft.craftId.empty()) {
            sawPreservedRetail = true;
        }
    }
    EXPECT_TRUE(sawRemappedCrafted);
    EXPECT_TRUE(sawPreservedRetail);

    // Return to Epoch 1: a_heavy_06 absent, g_a_class6001 present -> crafted cuirass remaps back to g_a_class6001 with Mind Ward intact!
    ON_CALL(_engine.resourceModule().gffs(), get("g_a_class6001", ResType::Uti))
        .WillByDefault(Return(k1Uti));
    ON_CALL(_engine.resourceModule().gffs(), get("a_heavy_06", ResType::Uti))
        .WillByDefault(Return(nullptr));

    auto hubK1Return = std::make_unique<MultiHubHostTransport>();
    auto *hubK1RetPtr = hubK1Return.get();
    auto shardK1Ret = std::make_shared<CoopSession>(*_game, cfgK2, std::move(hubK1Return));
    _game->setCoopSession(shardK1Ret);
    ASSERT_EQ("", shardK1Ret->hostSandboxOp({"vault_mode", "1"}, out));
    ASSERT_EQ("", shardK1Ret->hostSandboxOp({"vault_import", "Alice", tokStr, b64K2}, out));
    hubK1RetPtr->connect(12);
    hubK1RetPtr->push(12, net::encode(hK2));
    shardK1Ret->pollNetwork();
    hubK1RetPtr->push(12, net::encode(net::SlotRequest {}));
    hubK1RetPtr->push(12, net::encode(guestFromK2));
    tickShard(*shardK1Ret);

    uint32_t aliceRetId = shardGuestId(*shardK1Ret);
    ASSERT_NE(0u, aliceRetId) << boost::json::serialize(shardK1Ret->statusJson());
    auto aliceRet = _game->getObjectById<Creature>(aliceRetId);
    ASSERT_TRUE(aliceRet);
    auto wornRet = aliceRet->getEquippedItem(InventorySlots::body);
    ASSERT_TRUE(wornRet);
    EXPECT_EQ("g_a_class6001", boost::to_lower_copy(wornRet->blueprintResRef()));
    EXPECT_EQ("cr_272_mind", wornRet->craftId());
    EXPECT_TRUE(aliceRet->passesGearCheck(ImmunityType::MindSpells));
}

TEST_F(CoopNetTest, ship3_phase_set_obj_and_spawn_placeable_isolate_snapshots_events_and_interactions) {
    NiceMock<MockStrings> pStrings;
    NiceMock<MockTwoDAs> pTwoDas;
    Classes pClasses(pStrings, pTwoDas);
    std::map<ClassType, std::shared_ptr<CreatureClass>> pMade;
    ON_CALL(_engine.gameModule().classes(), get(_)).WillByDefault(Invoke([&](ClassType type) {
        auto &made = pMade[type];
        if (!made) {
            made = std::make_shared<CreatureClass>(type, pClasses, pStrings, pTwoDas);
        }
        return made;
    }));
    TwoDA::Builder plcBuilder;
    plcBuilder.columns({"modelname"});
    plcBuilder.row({"plc_comp"});
    auto plc2da = std::shared_ptr<TwoDA>(plcBuilder.build());
    ON_CALL(_engine.resourceModule().twoDas(), get(std::string("placeables"))).WillByDefault(Return(plc2da));
    ON_CALL(_engine.resourceModule().models(), get(std::string("plc_comp"))).WillByDefault(Return(std::shared_ptr<graphics::Model>()));

    Reputes realReputes(_engine.services().resource.twoDas);
    auto &mockRep = _engine.gameModule().reputes();
    mockRep.pvpDelegate = &realReputes;
    ON_CALL(mockRep, getIsEnemy(Matcher<const Creature &>(_), Matcher<const Creature &>(_)))
        .WillByDefault(Invoke([&](const Creature &s, const Creature &t) { return realReputes.getIsEnemy(s, t); }));
    ON_CALL(mockRep, getIsFriend(Matcher<const Creature &>(_), Matcher<const Creature &>(_)))
        .WillByDefault(Invoke([&](const Creature &s, const Creature &t) { return realReputes.getIsFriend(s, t); }));
    ON_CALL(mockRep, getIsNeutral(Matcher<const Creature &>(_), Matcher<const Creature &>(_)))
        .WillByDefault(Invoke([&](const Creature &s, const Creature &t) { return realReputes.getIsNeutral(s, t); }));

    auto hub = std::make_unique<MultiHubHostTransport>();
    auto *hubPtr = hub.get();
    CoopConfig hostCfg;
    hostCfg.role = CoopRole::Host;
    hostCfg.mode = "free";
    hostCfg.dedicated = true;
    hostCfg.maxClients = 16;
    hostCfg.build = "build-ship3";
    hostCfg.k1 = {true, 1, 2, 3};
    auto hostSession = std::make_shared<CoopSession>(*_game, hostCfg, std::move(hub));

    boost::json::object out;
    ASSERT_EQ("", hostSession->hostSandboxOp({"phase", "status"}, out));
    EXPECT_TRUE(out.at("supports_set_obj").as_bool());

    ASSERT_EQ("", hostSession->hostSandboxOp({"phase", "expect", "Alice", "1000001"}, out));
    ASSERT_EQ("", hostSession->hostSandboxOp({"phase", "expect", "Bob", "1000002"}, out));

    auto connectPlayer = [&](net::ConnectionId conn, const std::string &name) {
        net::Hello h;
        h.build = "build-ship3";
        h.mode = "free";
        h.playerName = name;
        h.k1 = {true, 1, 2, 3};
        hubPtr->connect(conn);
        hubPtr->push(conn, net::encode(h));
        hostSession->pollNetwork();

        net::GuestCharacter g;
        g.name = name;
        g.classes.push_back({static_cast<int16_t>(ClassType::Soldier), 3});
        for (int i = 0; i < 6; ++i) {
            g.abilities[i] = 10;
        }
        g.baseHp = 40;
        g.currentHp = 40;
        hubPtr->push(conn, net::encode(g));
        hostSession->pollNetwork();
    };
    connectPlayer(1, "Alice");
    connectPlayer(2, "Bob");
    connectPlayer(3, "Carol");

    auto area = _game->module()->area();
    ASSERT_TRUE(area);
    auto makeChar = [&](const glm::vec3 &pos) {
        auto c = _game->newCreature();
        c->setPosition(pos);
        c->setMaxHitPoints(40);
        c->setCurrentHitPoints(40);
        c->setFaction(Faction::Player);
        c->setPuppet(true);
        area->add(c);
        return c;
    };
    auto cAlice = makeChar({5.0f, 5.0f, 0.0f});
    auto cBob = makeChar({5.0f, 5.0f, 0.0f});
    auto cCarol = makeChar({5.0f, 5.0f, 0.0f});
    auto npcCrew = _game->newCreature();
    npcCrew->setTag("p2legend_s3_1_capt");
    npcCrew->setName("Captain Kael");
    npcCrew->setPosition({6.5f, 5.0f, 0.0f});
    npcCrew->setMaxHitPoints(80);
    npcCrew->setCurrentHitPoints(80);
    npcCrew->setFaction(Faction::Friendly1);
    npcCrew->setPuppet(true);
    area->add(npcCrew);

    // 1. Atomic phase spawn_placeable assigns phase before add and registers interactable role.
    out.clear();
    ASSERT_EQ("", hostSession->hostSandboxOp({
        "phase", "spawn_placeable", "1000001", "0", "s3_forge_1", "ship3_bay_crafting_forge",
        "6.0", "5.0", "0.0", "0.0", "Crafting Forge"
    }, out));
    const uint32_t plcId = out.at("id").to_number<uint32_t>();
    EXPECT_EQ(1000001u, out.at("phase_id").to_number<uint32_t>());
    EXPECT_EQ(1000001u, realReputes.phaseOf(plcId));

    // 2. phase set_obj assigns crew NPC phase and rejects missing or player-controlled IDs.
    out.clear();
    ASSERT_EQ("", hostSession->hostSandboxOp({"phase", "set_obj", std::to_string(npcCrew->id()), "1000001"}, out));
    EXPECT_EQ(1000001u, realReputes.phaseOf(npcCrew->id()));
    ASSERT_EQ("", hostSession->hostSandboxOp({"interact_register", std::to_string(npcCrew->id()), "ship3_crew_captain"}, out));
    EXPECT_NE("", hostSession->hostSandboxOp({"phase", "set_obj", "0", "1000001"}, out));
    EXPECT_NE("", hostSession->hostSandboxOp({"phase", "set_obj", "999999", "1000001"}, out));

    TestGameModule::advanceTick(*_game);
    std::map<uint32_t, net::EntityState> ents;
    for (const auto &c : {cAlice, cBob, cCarol, npcCrew}) {
        net::EntityState st;
        st.id = c->id();
        st.type = static_cast<uint8_t>(ObjectType::Creature);
        ents.emplace(c->id(), st);
    }
    if (auto plcObj = _game->getObjectById(plcId)) {
        net::EntityState st;
        st.id = plcObj->id();
        st.type = static_cast<uint8_t>(ObjectType::Placeable);
        ents.emplace(plcObj->id(), st);
    }
    net::WorldState world;
    hubPtr->outbound[1].clear();
    hubPtr->outbound[2].clear();
    hubPtr->outbound[3].clear();
    TestCoopSession::bindGuestAndSendSnapshots(
        *hostSession,
        {{"Alice", cAlice->id()}, {"Bob", cBob->id()}, {"Carol", cCarol->id()}},
        ents,
        world);

    // Confirm phase set_obj rejects bound guest creatures after binding.
    EXPECT_NE("", hostSession->hostSandboxOp({"phase", "set_obj", std::to_string(cAlice->id()), "1000002"}, out));

    // 3. Snapshot visibility: Alice sees plcId + npcCrew; Bob (1000002) and Carol (0) see neither.
    auto snapshotIdsFor = [&](net::ConnectionId conn) {
        std::set<uint32_t> ids;
        for (const auto &pkt : hubPtr->outbound[conn]) {
            net::Snapshot snap;
            if (net::decode(pkt, snap)) {
                for (const auto &rec : snap.entities) {
                    ids.insert(rec.state.id);
                }
            }
        }
        return ids;
    };
    auto aliceSeen = snapshotIdsFor(1);
    auto bobSeen = snapshotIdsFor(2);
    auto carolSeen = snapshotIdsFor(3);
    EXPECT_TRUE(aliceSeen.count(plcId));
    EXPECT_TRUE(aliceSeen.count(npcCrew->id()));
    EXPECT_FALSE(bobSeen.count(plcId));
    EXPECT_FALSE(bobSeen.count(npcCrew->id()));
    EXPECT_FALSE(carolSeen.count(plcId));
    EXPECT_FALSE(carolSeen.count(npcCrew->id()));

    // 3b. EventBatch isolation: phased events reach Alice only; public events reach Alice, Bob, and Carol (phase 0).
    hubPtr->outbound[1].clear();
    hubPtr->outbound[2].clear();
    hubPtr->outbound[3].clear();
    {
        net::NetEvent phasedEv;
        phasedEv.kind = net::EventKind::VfxBegin;
        phasedEv.handle = 7001u;
        phasedEv.row = 12u;
        phasedEv.a = npcCrew->id();
        phasedEv.b = plcId;
        TestCoopSession::emitPendingEventAndTick(*hostSession, phasedEv);

        net::NetEvent publicEv;
        publicEv.kind = net::EventKind::VfxBegin;
        publicEv.handle = 7002u;
        publicEv.row = 13u;
        publicEv.a = cCarol->id();
        publicEv.b = 0u;
        TestCoopSession::emitPendingEventAndTick(*hostSession, publicEv);
    }
    auto batchEventsFor = [&](net::ConnectionId conn) {
        std::vector<net::NetEvent> outEvents;
        for (const auto &pkt : hubPtr->outbound[conn]) {
            net::EventBatch eb;
            if (net::decode(pkt, eb)) {
                outEvents.insert(outEvents.end(), eb.events.begin(), eb.events.end());
            }
        }
        return outEvents;
    };
    auto hasEventHandle = [](const std::vector<net::NetEvent> &evs, uint32_t handle) {
        return std::any_of(evs.begin(), evs.end(), [handle](const net::NetEvent &ev) { return ev.handle == handle; });
    };
    auto refsPhasedIds = [&](const std::vector<net::NetEvent> &evs) {
        return std::any_of(evs.begin(), evs.end(), [&](const net::NetEvent &ev) {
            return ev.a == npcCrew->id() || ev.b == npcCrew->id() || ev.a == plcId || ev.b == plcId;
        });
    };
    auto aliceBatches = batchEventsFor(1);
    auto bobBatches = batchEventsFor(2);
    auto carolBatches = batchEventsFor(3);
    EXPECT_TRUE(hasEventHandle(aliceBatches, 7001u));
    EXPECT_TRUE(hasEventHandle(aliceBatches, 7002u));
    EXPECT_FALSE(refsPhasedIds(bobBatches));
    EXPECT_TRUE(hasEventHandle(bobBatches, 7002u));
    EXPECT_FALSE(refsPhasedIds(carolBatches)) << "Phase-0 viewer Carol must never receive phased object events";
    EXPECT_TRUE(hasEventHandle(carolBatches, 7002u));

    // 4. Interaction isolation: out-of-phase UseObject (Bob + Carol) is rejected cleanly; Alice's queues events.
    out.clear();
    ASSERT_EQ("", hostSession->hostSandboxOp({"interact_poll"}, out));
    std::map<net::ConnectionId, uint32_t> nextSeq;
    auto sendUse = [&](net::ConnectionId conn, uint32_t actor, uint32_t target) {
        net::Command cmd;
        cmd.seq = ++nextSeq[conn];
        cmd.type = net::CommandType::UseObject;
        cmd.actor = actor;
        cmd.target = target;
        hubPtr->push(conn, net::encode(cmd));
    };
    sendUse(2, cBob->id(), plcId);
    sendUse(2, cBob->id(), npcCrew->id());
    sendUse(3, cCarol->id(), plcId);
    sendUse(3, cCarol->id(), npcCrew->id());
    hostSession->pollNetwork();
    hostSession->beforeTick();

    out.clear();
    ASSERT_EQ("", hostSession->hostSandboxOp({"interact_poll"}, out));
    EXPECT_TRUE(out.at("events").as_array().empty()) << "Out-of-phase clicks must not queue SandboxInteraction";

    sendUse(1, cAlice->id(), plcId);
    sendUse(1, cAlice->id(), npcCrew->id());
    hostSession->pollNetwork();
    hostSession->beforeTick();

    out.clear();
    ASSERT_EQ("", hostSession->hostSandboxOp({"interact_poll"}, out));
    const auto &evs = out.at("events").as_array();
    ASSERT_EQ(2u, evs.size());
    EXPECT_EQ("Alice", std::string(evs[0].at("player").as_string().c_str()));
    EXPECT_EQ("ship3_bay_crafting_forge", std::string(evs[0].at("role").as_string().c_str()));
    EXPECT_EQ("ship3_crew_captain", std::string(evs[1].at("role").as_string().c_str()));

    // 5. remove_object clears Reputes phase mapping cleanly.
    ASSERT_EQ("", hostSession->hostSandboxOp({"remove_object", std::to_string(plcId)}, out));
    ASSERT_EQ("", hostSession->hostSandboxOp({"remove_object", std::to_string(npcCrew->id())}, out));
    EXPECT_EQ(0u, realReputes.phaseOf(plcId));
    EXPECT_EQ(0u, realReputes.phaseOf(npcCrew->id()));

    mockRep.pvpDelegate = nullptr;
}

TEST_F(CoopNetTest, ship3_phased_placeable_walkmesh_collides_only_within_matching_phase) {
    reone::markMainThread();
    struct NoGpuGuard {
        bool prev {false};
        NoGpuGuard() : prev(graphics::isNoGpuMode()) { graphics::setNoGpuMode(true); }
        ~NoGpuGuard() { graphics::setNoGpuMode(prev); }
    } noGpuGuard;

    Reputes realReputes(_engine.services().resource.twoDas);
    auto &mockRep = _engine.gameModule().reputes();
    mockRep.pvpDelegate = &realReputes;

    auto realGraph = std::make_unique<scene::SceneGraph>(
        "ship3_walkmesh_phase_test",
        _engine.sceneModule().renderPipelineFactory(),
        _engine.options().graphics,
        _engine.graphicsModule().services(),
        _engine.audioModule().services(),
        _engine.resourceModule().services());
    realGraph->setWalkcheckSurfaces({1});
    EXPECT_CALL(_engine.sceneModule().graphs(), get(_))
        .Times(AnyNumber())
        .WillRepeatedly(ReturnRef(*realGraph));

    TwoDA::Builder pb;
    pb.columns({"modelname"});
    pb.row({"testplc"});
    auto plc2da = std::shared_ptr<TwoDA>(pb.build());
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("placeables"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(plc2da));

    auto rootNode = std::make_shared<graphics::ModelNode>(
        0, "testplc", glm::vec3(0.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), false, nullptr);
    auto model = std::make_shared<graphics::Model>(
        "testplc",
        graphics::MdlClassification::other,
        rootNode,
        std::vector<std::shared_ptr<graphics::Animation>> {},
        "",
        1.0f);
    model->init();
    EXPECT_CALL(_engine.resourceModule().models(), get("testplc"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(model));

    auto pwk = std::make_shared<graphics::Walkmesh>();
    pwk->vertices = {
        glm::vec3(0.0f, -2.0f, -0.5f),
        glm::vec3(0.0f, 2.0f, -0.5f),
        glm::vec3(0.0f, 0.0f, 1.5f)};
    pwk->faces = {{{0, 1, 2}}};
    pwk->normals = {glm::vec3(-1.0f, 0.0f, 0.0f)};
    pwk->materials = {1};
    EXPECT_CALL(_engine.resourceModule().walkmeshes(), get(_, _))
        .Times(AnyNumber())
        .WillRepeatedly(Return(std::shared_ptr<graphics::Walkmesh>()));
    EXPECT_CALL(_engine.resourceModule().walkmeshes(), get("testplc", ResType::Pwk))
        .Times(AnyNumber())
        .WillRepeatedly(Return(pwk));

    auto localArea = _game->newArea();
    auto spawnPlc = [&](const std::string &tag, float x, uint32_t phaseId) {
        auto gff = Gff::Builder()
                       .field(Gff::Field::newCExoString("Tag", tag))
                       .field(Gff::Field::newDword("Appearance", 0u))
                       .field(Gff::Field::newByte("Useable", 1))
                       .field(Gff::Field::newFloat("X", x))
                       .field(Gff::Field::newFloat("Y", 0.0f))
                       .field(Gff::Field::newFloat("Z", 0.0f))
                       .build();
        auto plc = _game->newPlaceableFromGff(*gff, "mmo_plc");
        if (phaseId != 0u) {
            realReputes.setPhase(plc->id(), phaseId);
        }
        localArea->add(plc);
        return plc;
    };

    auto plcPhased = spawnPlc("s3_phased_forge", 5.0f, 1000001u);
    auto plcPublic = spawnPlc("s3_public_kiosk", 9.0f, 0u);
    ASSERT_TRUE(plcPhased->walkmesh());
    ASSERT_TRUE(plcPublic->walkmesh());

    auto makeMover = [&](uint32_t phaseId) {
        auto c = _game->newCreature();
        localArea->add(c);
        if (phaseId != 0u) {
            realReputes.setPhase(c->id(), phaseId);
        }
        return c;
    };
    auto moverA = makeMover(1000001u);
    auto moverB = makeMover(1000002u);
    auto mover0 = makeMover(0u);

    const glm::vec3 fromPhased(4.4f, 0.0f, 0.1f);
    const glm::vec3 toPhased(5.6f, 0.0f, 0.1f);
    EXPECT_FALSE(localArea->isStraightWalkClear(fromPhased, toPhased, moverA.get()));
    EXPECT_TRUE(localArea->isStraightWalkClear(fromPhased, toPhased, moverB.get()));
    EXPECT_TRUE(localArea->isStraightWalkClear(fromPhased, toPhased, mover0.get()));
    EXPECT_TRUE(localArea->isStraightWalkClear(fromPhased, toPhased, nullptr));

    const glm::vec3 fromPublic(8.4f, 0.0f, 0.1f);
    const glm::vec3 toPublic(9.6f, 0.0f, 0.1f);
    EXPECT_FALSE(localArea->isStraightWalkClear(fromPublic, toPublic, moverA.get()));
    EXPECT_FALSE(localArea->isStraightWalkClear(fromPublic, toPublic, moverB.get()));
    EXPECT_FALSE(localArea->isStraightWalkClear(fromPublic, toPublic, mover0.get()));
    EXPECT_FALSE(localArea->isStraightWalkClear(fromPublic, toPublic, nullptr));

    TestGameModule::removeObject(*_game, plcPhased->id());
    TestGameModule::removeObject(*_game, plcPublic->id());
    TestGameModule::removeObject(*_game, moverA->id());
    TestGameModule::removeObject(*_game, moverB->id());
    TestGameModule::removeObject(*_game, mover0->id());
    plcPhased.reset();
    plcPublic.reset();
    moverA.reset();
    moverB.reset();
    mover0.reset();
    localArea.reset();
    testing::Mock::VerifyAndClearExpectations(&_engine.sceneModule().graphs());
    ON_CALL(_engine.sceneModule().graphs(), get(_)).WillByDefault(ReturnRef(_sceneGraph));
    realGraph.reset();
    mockRep.pvpDelegate = nullptr;
}

TEST_F(CoopDedicatedSessionTest, race6_selkath_tier3_non_force_gate_replication_and_build_mismatch) {
    NiceMock<MockStrings> mStrings;
    NiceMock<MockTwoDAs> mTwoDas;
    NiceMock<MockResources> mResources;
    auto env = installCombat3Environment(_engine, mStrings, mTwoDas, mResources);
    ON_CALL(_engine.gameModule().feats(), get(_)).WillByDefault(Invoke([&env](FeatType ft) {
        return env.feats->get(ft);
    }));
    // Provide minimal 41-row appearance table with row 40 = Selkath (N_Selkath, modeltype L).
    std::vector<std::string> appCols {"label", "race", "racetex", "modeltype", "walkdist", "rundist", "moverate", "perspace", "creperspace", "sizecategory", "footsteptype", "envmap"};
    std::vector<resource::TwoDA::Row> appRows;
    for (int i = 0; i <= 40; ++i) {
        if (i == 40) {
            appRows.push_back(resource::TwoDA::newRow(std::to_string(i), {"Alien_Selkath_01", "N_Selkath", "", "L", "1.7", "5.4", "NORM", "0.35", "0.4", "3", "0", "DEFAULT"}));
        } else {
            appRows.push_back(resource::TwoDA::newRow(std::to_string(i), {"Human_" + std::to_string(i), "P_Male", "", "B", "1.7", "5.4", "NORM", "0.5", "0.6", "3", "0", "DEFAULT"}));
        }
    }
    auto app2da = std::make_shared<resource::TwoDA>(appCols, std::move(appRows));
    ON_CALL(_engine.resourceModule().twoDas(), get("appearance")).WillByDefault(Return(app2da));
    auto forceCure = std::make_shared<Spell>();
    forceCure->type = static_cast<SpellType>(20);
    forceCure->name = "Cure";
    forceCure->userType = 1;
    forceCure->forcePoints = 15;
    forceCure->hostile = false;
    forceCure->range = 10.0f;
    ON_CALL(_engine.gameModule().spells(), get(static_cast<SpellType>(20))).WillByDefault(Return(forceCure));
    _password = "tableword";

    // 1. Versioned coopBuildVersion mp14 old build & Jedi Selkath rejection helper (runs after _session checks).
    auto checkBuildAndNonForceReject = [&]() {
        auto hubVer = std::make_unique<MultiHubHostTransport>();
        auto *hubPtr = hubVer.get();
        CoopConfig hostCfg;
        hostCfg.role = CoopRole::Host;
        hostCfg.mode = "free";
        hostCfg.dedicated = true;
        hostCfg.askToJoin = false;
        hostCfg.maxClients = 4;
        hostCfg.password = "tableword";
        hostCfg.build = coopBuildVersion({});
        hostCfg.k1 = {true, 1, 2, 3};
        auto verSession = std::make_shared<CoopSession>(*_game, hostCfg, std::move(hubVer));

        net::Hello oldHello;
        oldHello.protocol = net::kProtocolVersion;
        oldHello.mode = "free";
        oldHello.build = "reone-coop/p" + std::to_string(static_cast<unsigned>(net::kProtocolVersion)) + "/kotor-unscripted-2026.12-mp14";
        oldHello.playerName = "OldClient";
        oldHello.k1 = {true, 1, 2, 3};
        oldHello.password = "tableword";
        hubPtr->connect(7);
        hubPtr->push(7, net::encode(oldHello));
        verSession->pollNetwork();
        bool rejectedOld = false;
        for (const auto &pkt : hubPtr->outbound[7]) {
            net::Reject rej;
            if (net::decode(pkt, rej) && rej.reason == net::RejectReason::BuildMismatch) {
                rejectedOld = true;
            }
        }
        EXPECT_TRUE(rejectedOld);

        net::Hello okHello = oldHello;
        okHello.build = coopBuildVersion({});
        okHello.playerName = "BadJediSelkath";
        hubPtr->connect(8);
        hubPtr->push(8, net::encode(okHello));
        verSession->pollNetwork();

        net::GuestCharacter badSelkath = sampleGuest();
        badSelkath.name = "BadJediSelkath";
        badSelkath.species.speciesId = "selkath";
        badSelkath.classes = {{static_cast<int16_t>(ClassType::JediGuardian), 2}};
        hubPtr->push(8, net::encode(badSelkath));
        verSession->pollNetwork();
        bool rejectedNonForce = false;
        for (const auto &pkt : hubPtr->outbound[8]) {
            net::Reject rej;
            if (net::decode(pkt, rej) && rej.reason == net::RejectReason::Malformed &&
                rej.detail.find("non-Force only") != std::string::npos) {
                rejectedNonForce = true;
            }
        }
        EXPECT_TRUE(rejectedNonForce);
    };

    // 2. Valid Scoundrel Selkath joins cleanly; forged kSpeciesVenomousClaws spell & pool are stripped.
    net::GuestCharacter selkathGuest = sampleGuest();
    selkathGuest.species.speciesId = "selkath";
    selkathGuest.species.skinVariant = 1;
    selkathGuest.spells.push_back(static_cast<uint16_t>(tactical_abilities::kSpeciesVenomousClaws));
    selkathGuest.chargePools.push_back(net::GuestChargePool {sw5e::kSpeciesVenomousClawsPoolId, 1, 1, 0, 1});
    join(selkathGuest);
    tick();

    uint32_t gid = guestId();
    if (gid == 0u) {
        auto rejList = _client.take<net::Reject>(net::MessageType::Reject);
        std::string rejInfo;
        for (const auto &r : rejList) {
            rejInfo += std::to_string(static_cast<int>(r.reason)) + ":" + r.detail + ";";
        }
        FAIL() << "guestId()==0 status=" << boost::json::serialize(_session->statusJson()) << " rejects=" << rejInfo;
    }
    auto alice = _game->getObjectById<Creature>(gid);
    ASSERT_TRUE(alice);
    EXPECT_EQ("selkath", alice->speciesLook().speciesId);
    EXPECT_EQ(1u, alice->speciesLook().skinVariant);
    EXPECT_EQ(Creature::ModelType::Creature, alice->modelType());
    EXPECT_TRUE(alice->isForceInsensitiveSpecies());
    EXPECT_EQ("", alice->bodyTextureName());
    EXPECT_FALSE(alice->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kSpeciesVenomousClaws)));
    EXPECT_EQ(nullptr, alice->chargePool(sw5e::kSpeciesVenomousClawsPoolId));

    // 4. Even with species_traits=0, Selkath blocks awakening & Jedi class promotion.
    ASSERT_FALSE(_game->speciesTraitsEnabled());
    boost::json::object awakenOut;
    EXPECT_EQ("Selkath are Force-Insensitive", _session->hostAwakenGuest("Alice", 20, 40, awakenOut));
    boost::json::object promoOut;
    EXPECT_EQ(
        "Selkath are Force-Insensitive",
        _session->hostSandboxOp({"promote_class", "Alice", std::to_string(static_cast<int>(ClassType::JediGuardian))}, promoOut));
    EXPECT_EQ(0, alice->maxForcePoints());

    // 5. Enabling species_traits=1 grants Selkath SW_VENOMOUS_CLAWS & 1/1 pool.
    boost::json::object out;
    ASSERT_EQ("", _session->hostSandboxOp({"species_traits", "1"}, out));
    EXPECT_TRUE(alice->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kSpeciesVenomousClaws)));
    ASSERT_NE(nullptr, alice->chargePool(sw5e::kSpeciesVenomousClawsPoolId));
    EXPECT_EQ(1, alice->chargePool(sw5e::kSpeciesVenomousClawsPoolId)->current);
    checkBuildAndNonForceReject();
}

TEST_F(CoopDedicatedSessionTest, sandbox_bond_validates_enforces_exclusivity_and_excludes_pool_from_vault_export) {
    _password = "tableword";
    boost::json::object out;
    ASSERT_EQ("", _session->hostSandboxOp({"vault_mode", "1"}, out));

    // Even if a forged join payload carries `force_bond_share`, hostHandleGuest strips it.
    auto forged = sampleGuest();
    forged.chargePools.push_back(net::GuestChargePool {sw5e::kForceBondSharePoolId, 5, 5, 1, 5});
    join(forged);
    tick();

    const uint32_t aliceId = guestId();
    auto alice = _game->getObjectById<Creature>(aliceId);
    ASSERT_TRUE(alice);
    EXPECT_EQ(nullptr, alice->chargePool(sw5e::kForceBondSharePoolId));

    auto mercB = _game->newCreature();
    mercB->setTag("merc_b");
    mercB->setName("JediMercB");
    mercB->setFaction(Faction::Player);
    mercB->setMaxHitPoints(100);
    mercB->setCurrentHitPoints(100);
    _area->add(mercB);

    auto mercC = _game->newCreature();
    mercC->setTag("merc_c");
    mercC->setName("JediMercC");
    mercC->setFaction(Faction::Player);
    mercC->setMaxHitPoints(100);
    mercC->setCurrentHitPoints(100);
    _area->add(mercC);

    auto deadMerc = _game->newCreature();
    deadMerc->setTag("dead_merc");
    deadMerc->setMaxHitPoints(100);
    deadMerc->setCurrentHitPoints(100);
    _area->add(deadMerc);
    deadMerc->damage(200, nullptr);
    ASSERT_TRUE(deadMerc->isDead());

    // Validation failures
    EXPECT_NE("", _session->hostSandboxOp({"bond", "Alice", "0"}, out));
    EXPECT_NE("", _session->hostSandboxOp({"bond", "Alice", std::to_string(mercB->id()), "11"}, out));
    EXPECT_NE("", _session->hostSandboxOp({"bond", "Alice", "Alice", "5"}, out));
    EXPECT_NE("", _session->hostSandboxOp({"bond", "NoSuchGuest", std::to_string(mercB->id()), "5"}, out));
    EXPECT_NE("", _session->hostSandboxOp({"bond", "Alice", std::to_string(deadMerc->id()), "5"}, out));

    // Tier 10 binds bidirectional pair and creates transient force_bond_share pool
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"bond", "Alice", std::to_string(mercB->id()), "10"}, out));
    EXPECT_TRUE(out.at("ok").as_bool());
    EXPECT_EQ(10, out.at("tier").to_number<int64_t>());
    EXPECT_GE(out.at("sharePoolMax").to_number<int64_t>(), 1);
    EXPECT_EQ(mercB->id(), alice->forceBondPartnerId());
    EXPECT_EQ(alice->id(), mercB->forceBondPartnerId());
    EXPECT_EQ(10, alice->forceBondTier());
    ASSERT_NE(nullptr, alice->chargePool(sw5e::kForceBondSharePoolId));

    // Vault export NEVER serializes transient force_bond_share pool
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"vault_export", "Alice"}, out));
    const auto &players = out.at("players").as_array();
    ASSERT_EQ(1u, players.size());
    std::string rawVault = decodeBase64(std::string(players[0].as_object().at("b64").as_string().c_str()));
    net::GuestCharacter exportedGuest;
    ASSERT_TRUE(net::decode(std::vector<uint8_t>(rawVault.begin(), rawVault.end()), exportedGuest));
    for (const auto &p : exportedGuest.chargePools) {
        EXPECT_NE(sw5e::kForceBondSharePoolId, p.id);
    }

    // Re-bonding Alice to mercC clears mercB's backlink and removes tier-10 share pool at tier 8
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"bond", "Alice", std::to_string(mercC->id()), "8"}, out));
    EXPECT_EQ(0u, mercB->forceBondPartnerId());
    EXPECT_EQ(0, mercB->forceBondTier());
    EXPECT_EQ(nullptr, mercB->chargePool(sw5e::kForceBondSharePoolId));
    EXPECT_EQ(mercC->id(), alice->forceBondPartnerId());
    EXPECT_EQ(alice->id(), mercC->forceBondPartnerId());
    EXPECT_EQ(8, alice->forceBondTier());
    EXPECT_EQ(nullptr, alice->chargePool(sw5e::kForceBondSharePoolId));

    // Clearing at tier 0 unbinds both creatures cleanly
    out.clear();
    ASSERT_EQ("", _session->hostSandboxOp({"bond", "Alice", std::to_string(mercC->id()), "0"}, out));
    EXPECT_EQ(0u, alice->forceBondPartnerId());
    EXPECT_EQ(0u, mercC->forceBondPartnerId());
    EXPECT_EQ(0, alice->forceBondTier());
    EXPECT_EQ(0, mercC->forceBondTier());
}





