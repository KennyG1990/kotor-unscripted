/* Copyright (c) 2026 The reone project contributors */

// Game's co-op seams (design note coop_net): the client tick, the harness
// commands, and starting a session from the command line.

#include <algorithm>
#include "reone/game/game.h"

#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <map>

#include <boost/algorithm/string.hpp>
#include <boost/json.hpp>

#include "reone/game/coopprogress.h"
#include "reone/game/cooprevive.h"
#include "reone/game/d20/class.h"
#include "reone/game/d20/classes.h"
#include "reone/game/d20/feats.h"
#include "reone/game/d20/forms.h"
#include "reone/game/d20/prestige.h"
#include "reone/game/d20/skills.h"
#include "reone/game/d20/spells.h"
#include "reone/game/coopsession.h"
#include "reone/game/equipmentrules.h"
#include "reone/game/outsidedialog.h"
#include "reone/game/quickwheel.h"
#include "reone/game/saberclash.h"
#include "reone/game/location.h"
#include "reone/game/action/jumptolocation.h"
#include "reone/resource/2da.h"
#include "reone/resource/director.h"
#include "reone/resource/gff.h"
#include "reone/resource/provider/2das.h"
#include "reone/resource/provider/gffs.h"
#include "reone/game/saveprovenance.h"
#include "reone/game/gui/chargen.h"
#include "reone/game/gui/ingame.h"
#include "reone/game/gui/ingame/options.h"
#include "reone/game/gui/mainmenu.h"
#include "reone/game/gui/upgrade.h"
#include "reone/game/object/area.h"
#include "reone/game/object/creature.h"
#include "reone/game/object/item.h"
#include "reone/game/object/module.h"
#include "reone/game/party.h"
#include "reone/graphics/context.h"
#include "reone/scene/node/model.h"
#include "reone/game/partyseats.h"
#include "reone/game/reputes.h"
#include "reone/game/species.h"
#include "reone/game/script/runner.h"
#include "reone/net/bytes.h"
#include "reone/net/fingerprint.h"
#include "reone/net/joincode.h"
#include "reone/scene/graph.h"
#include "reone/scene/graphs.h"
#include "reone/system/logutil.h"
#include "reone/system/randomutil.h"

namespace reone {

namespace game {

void Game::setCoopSession(std::shared_ptr<CoopSession> session) {
    _coop = std::move(session);
    if (_coop) {
        syncChatSettings(*_coop);
    }
    restoreCoopLootFromSave();
}

void Game::restoreCoopLootFromSave() {
    if (!_coop || !_coop->isHost()) {
        return;
    }
    auto source = _services.resource.director.saveSlotDescriptor();
    if (!source) {
        return;
    }
    // A save from before the ledger existed has no such file: an empty ledger.
    auto path = source->directory / CoopLootLedger::kSaveFileName;
    std::error_code ec;
    if (!std::filesystem::is_regular_file(path, ec)) {
        return;
    }
    std::string text;
    try {
        std::ifstream file(path, std::ios::binary);
        text.assign(std::istreambuf_iterator<char>(file), std::istreambuf_iterator<char>());
    } catch (const std::exception &e) {
        warn("Co-op: cannot read the saved loot ledger: " + std::string(e.what()));
        return;
    }
    std::string error;
    if (!_coop->lootLedger().deserialize(text, error)) {
        warn("Co-op: ignoring the saved loot ledger: " + error);
    }
}

void Game::setCoopRecordPath(const std::filesystem::path &path) {
    std::error_code ec;
    if (path.has_parent_path()) {
        std::filesystem::create_directories(path.parent_path(), ec);
    }
    auto file = std::make_shared<std::ofstream>(path, std::ios::app);
    if (!*file) {
        warn("Co-op: cannot write the recorder file " + path.string());
        return;
    }
    _coopRecord = std::move(file);
    info("Co-op: recording state to " + path.string());
}

void Game::recordCoopState(float frameTime) {
    _coopRecordClock += frameTime;
    if (_coopRecordClock < _coopRecordNext) {
        return;
    }
    _coopRecordNext = _coopRecordClock + 1.0;
    boost::json::object line;
    line["t"] = std::round(_coopRecordClock * 10.0) / 10.0;
    line["frame"] = _frameCount;
    line["tick"] = _tickCount;
    line["screen"] = static_cast<int>(_screen);
    line["paused"] = false;
    line["module"] = _module ? boost::json::value(_module->name()) : boost::json::value(nullptr);
    boost::json::array party;
    for (const auto &member : _party.members()) {
        if (!member.creature) {
            continue;
        }
        const auto &p = member.creature->position();
        party.push_back(boost::json::object {{"tag", member.creature->tag()},
                                             {"pos", boost::json::array {std::round(p.x * 100) / 100, std::round(p.y * 100) / 100, std::round(p.z * 100) / 100}},
                                             {"hp", member.creature->currentHitPoints()},
                                             {"leader", member.creature == _party.getLeader()}});
    }
    line["party"] = std::move(party);
    if (_coop) {
        auto status = _coop->statusJson();
        status.erase("route");
        if (auto clients = status.if_contains("clients"); clients && clients->is_array()) {
            for (auto &client : clients->as_array()) {
                if (client.is_object()) {
                    client.as_object().erase("route");
                }
            }
        }
        line["coop"] = std::move(status);
    }
    *_coopRecord << boost::json::serialize(line) << '\n';
    _coopRecord->flush();
}

void Game::setCoopDefaults(const CoopLaunch &launch) {
    _coopDefaults = std::make_shared<CoopLaunch>(launch);
    _coopDefaults->role = CoopRole::None;
}

const CoopLaunch &Game::coopDefaults() const {
    static const CoopLaunch none;
    return _coopDefaults ? *_coopDefaults : none;
}

bool Game::startCoopHost(std::string &error, const std::string &mode) {
    if (_coop) {
        error = "a co-op session is already running";
        return false;
    }
    CoopLaunch launch = coopDefaults();
    launch.role = CoopRole::Host;
    if (!mode.empty()) {
        launch.mode = mode; // the Co-op screen's choice: Story Mode or Free Mode
    }
    if (launch.service.empty() && launch.port == 0) {
        launch.port = 27015; // no join-code service configured: direct ip:port only
    }
    return startCoopSession(*this, launch, error) != nullptr;
}

bool Game::startCoopJoin(const std::string &codeOrAddress, std::string &error) {
    if (_coop) {
        error = "a co-op session is already running";
        return false;
    }
    CoopLaunch launch = coopDefaults();
    launch.role = CoopRole::Client;
    launch.port = 0;
    launch.mode.clear(); // a joiner from the Co-op screen plays the host's mode
    if (net::looksLikeAddress(codeOrAddress)) {
        launch.address = codeOrAddress;
    } else {
        launch.code = net::normalizeJoinCode(codeOrAddress);
        if (launch.code.empty()) {
            error = "That is not a join code. Codes have 8 letters and digits, like K7QM-4TXR.";
            return false;
        }
        if (launch.service.empty()) {
            error = "No co-op service is set up (coop-server in reone.cfg), so join codes cannot be used.";
            return false;
        }
    }
    return startCoopSession(*this, launch, error) != nullptr;
}

std::optional<Game::EpochSwitchRequest> Game::takePendingEpochSwitch() {
    auto req = std::move(_pendingEpochSwitch);
    _pendingEpochSwitch.reset();
    return req;
}

bool Game::redirectCoopClient(const std::string &targetAddress) {
    if (!_coop || !_coop->isClient()) {
        return false;
    }
    std::string savedName = _coop->playerName();
    std::string savedPass = _coop->password();
    uint64_t savedToken = _coop->clientRejoinToken();
    std::string resolved = resolveCoopRedirectAddress(_coop->dialAddress(), targetAddress);
    if (resolved.empty()) {
        return false;
    }
    auto extractCoopHost = [](std::string addr) -> std::string {
        auto asciiLower = [](std::string s) {
            for (char &c : s) {
                if (c >= 'A' && c <= 'Z') {
                    c = static_cast<char>(c - 'A' + 'a');
                }
            }
            return s;
        };
        std::string low = asciiLower(addr);
        if (low.rfind("k1:", 0) == 0 || low.rfind("k2:", 0) == 0) {
            addr.erase(0, 3);
        }
        while (!addr.empty() && (addr.front() == ' ' || addr.front() == '\t')) {
            addr.erase(addr.begin());
        }
        if (!addr.empty() && addr.front() == '[') {
            auto close = addr.find(']');
            if (close != std::string::npos) {
                return asciiLower(addr.substr(1, close - 1));
            }
        }
        auto colon = addr.rfind(':');
        if (colon != std::string::npos && addr.find(':') == colon) {
            addr = addr.substr(0, colon);
        }
        return asciiLower(addr);
    };
    const std::string sourceHost = extractCoopHost(_coop->dialAddress());
    const std::string targetHost = extractCoopHost(resolved);
    if (!sourceHost.empty() && !targetHost.empty() && sourceHost != targetHost) {
        savedPass.clear();
        savedToken = 0;
        warn("Co-op: cross-host redirect to " + resolved + " — stripped saved password and rejoin token");
    }
    std::string wantedGame = parseCoopRedirectGame(targetAddress);
    std::string currentGame = isTSL() ? "k2" : "k1";
    if (!wantedGame.empty() && wantedGame != currentGame) {
        const auto &d = coopDefaults();
        std::filesystem::path targetPath = (wantedGame == "k2")
                                               ? (_options.game.k2Path.empty() ? d.k2Path : _options.game.k2Path)
                                               : (_options.game.k1Path.empty() ? d.k1Path : _options.game.k1Path);
        if (targetPath.empty()) {
            warn("Co-op: cannot epoch-switch to " + wantedGame + " (" + resolved + "): install path not configured");
            _coop->notifyLocalRefusal(
                wantedGame == "k2"
                    ? "Cannot travel to KotOR II planet: KotOR II (TSL) is not installed on this PC."
                    : "Cannot travel to KotOR I planet: KotOR I is not installed on this PC.");
            return false;
        }
        std::vector<ChatLine> chatHistory(
            _coop->chatLog().lines().begin(),
            _coop->chatLog().lines().end());
        _coop->flushClientGuestSave();
        endCoopSession();
        EpochSwitchRequest req;
        req.targetGame = (wantedGame == "k2") ? resource::GameID::TSL : resource::GameID::KotOR;
        req.targetGamePath = std::move(targetPath);
        req.targetAddress = resolved;
        req.playerName = std::move(savedName);
        req.password = std::move(savedPass);
        req.rejoinToken = savedToken;
        req.chatHistory = std::move(chatHistory);
        _pendingEpochSwitch = std::move(req);
        info("Co-op: queued in-window epoch switch to " + wantedGame + " shard " + resolved);
        return true;
    }
    _coop->flushClientGuestSave();
    endCoopSession();
    CoopLaunch launch = coopDefaults();
    launch.role = CoopRole::Client;
    launch.port = 0;
    launch.mode.clear();
    launch.playerName = std::move(savedName);
    launch.password = std::move(savedPass);
    launch.address = resolved;
    launch.rejoinTokenOverride = savedToken;
    std::string error;
    if (!startCoopSession(*this, launch, error)) {
        warn("Co-op: shard redirect to " + resolved + " failed: " + error);
        return false;
    }
    info("Co-op: redirected client to shard " + resolved);
    return true;
}

void Game::endCoopSession() {
    if (!_coop) {
        return;
    }
    const bool client = _coop->isClient();
    const bool hadAlignBoons = _alignmentBoonsEnabled;
    const bool hadSpeciesTraits = _speciesTraitsEnabled;
    _coop.reset();
    _alignmentBoonsEnabled = false;
    _speciesTraitsEnabled = false;
    if ((hadAlignBoons || hadSpeciesTraits) && !client) {
        for (const auto &member : _party.members()) {
            if (member.creature) {
                if (hadAlignBoons) {
                    member.creature->syncAlignmentBoonAbilities();
                    member.creature->recalculateForcePoints();
                }
                if (hadSpeciesTraits) {
                    member.creature->syncSpeciesTraitsState();
                }
            }
        }
    }
    info("Co-op: session closed");
    if (client && _module) {
        // The world was the host's: nothing of it is ours to keep playing.
        openMainMenu();
    }
}

void Game::tickCoopClient(float dt) {
    // No scripts, no actions, no combat, no dice: the host decides. What is
    // left is what a viewer needs: screens, module loads the host started,
    // the replicated state for this tick, and model animation.
    updateCameraType();
    processPendingScreens();
    if (!_nextModule.empty()) {
        loadNextModule();
    }
    {
        // Presentation layers the client runs itself: the conversation's own
        // fade layer (the host's global fade arrives in the snapshots).
        GameplayRandomForbidden fade;
        _dialogFade.update(dt);
    }
    _coop->clientTick(dt);
    if (_miniGame && _miniGameReplica && !_movie) {
        tickMiniGameReplica(dt);
    }
    if (!_movie && getActiveCamera()) {
        if (!graphics::isNoGpuMode()) {
            GameplayRandomForbidden presentation;
            _proceduralBody.update(*this, dt);
        }
        auto &sceneGraph = _services.scene.graphs.get(kSceneMain);
        sceneGraph.setUpdateRoots(true);
        sceneGraph.updateModelRoots(dt);
    }
}

namespace {

std::string compact(const boost::json::value &value) {
    return boost::json::serialize(value);
}

float parseFloat(const ConsoleArgs &args, size_t index, const char *name) {
    auto value = args.get<float>(index);
    if (!value) {
        throw std::runtime_error(std::string("expected a number for ") + name);
    }
    return *value;
}

} // namespace

void Game::initCoopConsole() {
    _console.registerCommand("netstatus", "print the co-op session state as one line of JSON", [this](const ConsoleArgs &) {
        if (!_coop) {
            _console.printLine("{\"role\":\"none\"}");
            return;
        }
        _console.printLine(compact(_coop->statusJson()));
    });
    // The Co-op screen's buttons, for the harness (a headless engine has no screen to click).
    _console.registerCommand("coophost", "co-op: host from the menus, as the Co-op screen's Host does (a join code with coop-server)", [this](const ConsoleArgs &) {
        std::string error;
        if (!startCoopHost(error)) {
            throw std::runtime_error(error);
        }
        _console.printLine("coop hosting");
    });
    _console.registerCommand("coopjoin", "co-op: join by code or ip:port, as the Co-op screen's Connect does: coopjoin <code|ip:port>", [this](const ConsoleArgs &args) {
        auto target = args[1];
        if (!target) {
            throw std::runtime_error("Usage: coopjoin <code|ip:port>");
        }
        std::string error;
        if (!startCoopJoin(std::string(*target), error)) {
            throw std::runtime_error(error);
        }
        _console.printLine("coop joining");
    });
    _console.registerCommand("coopleave", "co-op: leave the session", [this](const ConsoleArgs &) {
        endCoopSession();
        _console.printLine("coop left");
    });
    _console.registerCommand("coopdrop", "co-op client test: cut the connection without a goodbye, as a network drop does", [this](const ConsoleArgs &) {
        if (!_coop || !_coop->isClient()) {
            throw std::runtime_error("not a co-op client");
        }
        _coop->simulateDrop();
        _console.printLine("coop dropped");
    });
    _console.registerCommand("coopscreen", "co-op: what the Co-op screen shows, as one line of JSON", [this](const ConsoleArgs &) {
        CoopMenu *menu = _mainMenu ? _mainMenu->coopMenu() : nullptr;
        if ((!menu || !menu->isOpen()) && _inGame && _inGame->optionsMenu()) {
            menu = _inGame->optionsMenu()->coopMenu();
        }
        boost::json::object screen;
        screen["open"] = menu && menu->isOpen();
        screen["text"] = menu ? menu->statusText() : std::string();
        _console.printLine(compact(screen));
    });
    _console.registerCommand("checkpoint", "write the area checkpoint now (area entry does this)", [this](const ConsoleArgs &) {
        requestAreaCheckpoint();
        _console.printLine("checkpoint requested");
    });
    _console.registerCommand("defeatchoice", "party wipe: pick a death-screen choice: defeatchoice <retry|last|load|menu>", [this](const ConsoleArgs &args) {
        auto choice = args[1];
        if (!choice) {
            throw std::runtime_error("Usage: defeatchoice <retry|last|load|menu>");
        }
        std::string name(*choice);
        if (name != "retry" && name != "last" && name != "load" && name != "menu") {
            throw std::runtime_error("defeatchoice: retry, last, load or menu");
        }
        bool done = chooseDefeatOption(name);
        _console.printLine("defeatchoice " + name + (done ? " ok" : " unavailable") +
                           (canRetryArea() ? " checkpoint=1" : " checkpoint=0"));
    });
    _console.registerCommand("coopcode", "co-op host: print the join code as one line of JSON", [this](const ConsoleArgs &) {
        if (!_coop) {
            throw std::runtime_error("no co-op session");
        }
        auto online = _coop->onlineStatus();
        boost::json::object code;
        code["online"] = online.online;
        code["state"] = online.state;
        code["code"] = online.code.empty() ? std::string() : net::displayJoinCode(online.code);
        code["error"] = online.error;
        _console.printLine(compact(code));
    });
    _console.registerCommand("coopforgetguest", "co-op host: let go of the record kept for a guest who is not connected, so the next join under that name brings its own character: coopforgetguest <name>", [this](const ConsoleArgs &args) {
        if (!_coop || !_coop->isHost()) {
            throw std::runtime_error("not a co-op host");
        }
        if (args.size() != 2) {
            throw std::runtime_error("Usage: coopforgetguest <name>");
        }
        _console.printLine(_coop->hostForgetAbsentGuest(std::string(args[1].value())) ? "coop guest record forgotten"
                                                                                       : "coop guest record not forgotten: connected, or none kept");
    });
    _console.registerCommand("coopreissue", "co-op host: a new join code (the old one stops working)", [this](const ConsoleArgs &) {
        if (!_coop || !_coop->isHost()) {
            throw std::runtime_error("not a co-op host");
        }
        _coop->reissueCode();
        _console.printLine("coop reissue requested");
    });
    _console.registerCommand("coopscenejump", "co-op host (harness): fade out and jump the leader as a scene script does: coopscenejump x y [fade=1]", [this](const ConsoleArgs &args) {
        if (!_coop || !_coop->isHost()) {
            throw std::runtime_error("not a co-op host");
        }
        if (args.size() < 3 || args.size() > 4) {
            throw std::runtime_error("Usage: coopscenejump x y [fade=1]");
        }
        auto leader = _party.getLeader();
        if (!leader) {
            throw std::runtime_error("no leader");
        }
        float x = args.get<float>(1).value();
        float y = args.get<float>(2).value();
        if (args.size() < 4 || args.get<int>(3).value_or(1) != 0) {
            // SetGlobalFadeOut(0, 0) then SetGlobalFadeIn(0, 0.5), as k_pend_door18 starts.
            _globalFade.request(GlobalFade::Direction::Out, 0.0f, 0.0f, glm::vec3(0.0f), GlobalFade::Source::Script);
            _globalFade.request(GlobalFade::Direction::In, 0.0f, 0.5f, glm::vec3(0.0f), GlobalFade::Source::Script);
        }
        // The script's own action (ActionJumpToLocation on the leader), on top of its queue.
        auto location = std::make_shared<Location>(glm::vec3(x, y, leader->position().z), leader->getFacing());
        leader->addActionOnTop(newAction<JumpToLocationAction>(std::move(location)));
        _console.printLine("coop scene jump queued for " + leader->tag());
    });
    _console.registerCommand("coopapprove", "co-op host: answer a join request: coopapprove <client id> [1|0]", [this](const ConsoleArgs &args) {
        if (!_coop || !_coop->isHost()) {
            throw std::runtime_error("not a co-op host");
        }
        auto id = args.get<int>(1);
        if (!id) {
            throw std::runtime_error("Usage: coopapprove <client id> [1|0]");
        }
        bool accept = args.size() < 3 || args.get<int>(2).value_or(1) != 0;
        if (!_coop->answerJoin(static_cast<uint32_t>(*id), accept)) {
            throw std::runtime_error("no pending join request from client " + std::to_string(*id));
        }
        _console.printLine(std::string("coop join ") + (accept ? "accepted" : "declined"));
    });
    _console.registerCommand("coopdump", "co-op client: print the replicated objects as one line of JSON", [this](const ConsoleArgs &) {
        if (!_coop) {
            throw std::runtime_error("no co-op session");
        }
        _console.printLine(compact(_coop->dumpJson()));
    });

    auto clientSession = [this]() -> CoopSession & {
        if (!_coop || !_coop->isClient()) {
            throw std::runtime_error("not a co-op client");
        }
        return *_coop;
    };
    auto submit = [this, clientSession](net::Command command, const std::string &what) {
        auto &session = clientSession();
        if (!session.controlledHostId()) {
            throw std::runtime_error("no companion is assigned yet");
        }
        uint32_t seq = session.submitCommand(command);
        if (!seq) {
            throw std::runtime_error("not connected to a host");
        }
        _console.printLine("coop " + what + " seq=" + std::to_string(seq) + " actor=" + std::to_string(session.controlledHostId()) +
                           " target=" + std::to_string(command.target));
    };
    auto target = [clientSession](const ConsoleArgs &args, size_t index) -> uint32_t {
        auto arg = args[index];
        if (!arg) {
            throw std::runtime_error("expected a target: a host id or a tag");
        }
        uint32_t id = clientSession().resolveHostId(std::string(*arg));
        if (!id) {
            throw std::runtime_error("no replicated object " + std::string(*arg));
        }
        return id;
    };

    _console.registerCommand("coopmove", "co-op client: walk the controlled creature to a point: coopmove x y [run=1]", [=](const ConsoleArgs &args) {
        if (args.size() < 3 || args.size() > 4) {
            throw std::runtime_error("Usage: coopmove x y [run=1]");
        }
        net::Command command;
        command.type = net::CommandType::MoveTo;
        command.point = {parseFloat(args, 1, "x"), parseFloat(args, 2, "y"), 0.0f};
        command.run = args.size() < 4 || args[3].value() != "0";
        if (auto actor = clientSession().localObjectForHost(clientSession().controlledHostId())) {
            command.point.z = actor->position().z;
        }
        submit(command, "move_to");
    });
    _console.registerCommand("coopattack", "co-op client: attack a creature: coopattack <host id|tag>", [=](const ConsoleArgs &args) {
        net::Command command;
        command.type = net::CommandType::Attack;
        command.target = target(args, 1);
        submit(command, "attack");
    });
    _console.registerCommand("coopuse", "co-op client: use an object as a click does: coopuse <host id|tag>", [=](const ConsoleArgs &args) {
        net::Command command;
        command.type = net::CommandType::UseObject;
        command.target = target(args, 1);
        submit(command, "use_object");
    });
    _console.registerCommand("coopdoor", "co-op client: open a door: coopdoor <host id|tag>", [=](const ConsoleArgs &args) {
        net::Command command;
        command.type = net::CommandType::OpenDoor;
        command.target = target(args, 1);
        submit(command, "open_door");
    });
    _console.registerCommand("coopcancel", "co-op client: clear the controlled creature's actions", [=](const ConsoleArgs &) {
        net::Command command;
        command.type = net::CommandType::Cancel;
        submit(command, "cancel");
    });
    _console.registerCommand("coopitem", "co-op client: use an item: coopitem <item tag|template> [host id|tag]", [=](const ConsoleArgs &args) {
        if (args.size() < 2) {
            throw std::runtime_error("Usage: coopitem <item> [target]");
        }
        net::Command command;
        command.type = net::CommandType::UseItem;
        command.item = std::string(*args[1]).substr(0, 32);
        command.target = args.size() > 2 ? target(args, 2) : 0;
        submit(command, "use_item");
    });
    _console.registerCommand("coopfeat", "co-op client: use a feat: coopfeat <feat id> <host id|tag>", [=](const ConsoleArgs &args) {
        auto feat = args.get<int>(1);
        if (!feat || args.size() != 3) {
            throw std::runtime_error("Usage: coopfeat <feat id> <target>");
        }
        net::Command command;
        command.type = net::CommandType::UseFeat;
        command.param = *feat;
        command.target = target(args, 2);
        submit(command, "use_feat");
    });
    _console.registerCommand("cooppower", "co-op client: use a Force power: cooppower <spell id> [host id|tag]", [=](const ConsoleArgs &args) {
        auto spell = args.get<int>(1);
        if (!spell) {
            throw std::runtime_error("Usage: cooppower <spell id> [target]");
        }
        net::Command command;
        command.type = net::CommandType::UsePower;
        command.param = *spell;
        command.target = args.size() > 2 ? target(args, 2) : 0;
        submit(command, "use_power");
    });
    _console.registerCommand("coopskill", "co-op client: use a skill on an object: coopskill <security|computeruse|repair|demolitions> <host id|tag>", [=](const ConsoleArgs &args) {
        static const std::map<std::string, int> kSkills {
            {"computeruse", 0}, {"demolitions", 1}, {"repair", 5}, {"security", 6}};
        auto name = args[1];
        auto skill = name ? kSkills.find(boost::to_lower_copy(std::string(*name))) : kSkills.end();
        if (skill == kSkills.end() || args.size() != 3) {
            throw std::runtime_error("Usage: coopskill <security|computeruse|repair|demolitions> <target>");
        }
        net::Command command;
        command.type = net::CommandType::UseSkill;
        command.param = skill->second;
        std::string rawTarget(*args[2]);
        uint32_t resolved = clientSession().resolveHostId(rawTarget);
        if (!resolved && !rawTarget.empty() && rawTarget.size() <= 9 &&
            std::all_of(rawTarget.begin(), rawTarget.end(), [](unsigned char c) { return std::isdigit(c) != 0; })) {
            // Detected floor-mine Triggers are host-validated (coopcommand.cpp:407) without being in _replicas.
            resolved = static_cast<uint32_t>(std::stoul(rawTarget));
        }
        command.target = resolved ? resolved : target(args, 2);
        submit(command, "use_skill");
    });
    _console.registerCommand("coopstealth", "co-op client: enter or leave stealth mode: coopstealth [1|0]", [=](const ConsoleArgs &args) {
        if (args.size() > 2) {
            throw std::runtime_error("Usage: coopstealth [1|0]");
        }
        auto &session = clientSession();
        auto member = std::dynamic_pointer_cast<Creature>(session.localObjectForHost(session.controlledHostId()));
        bool on = args.size() < 2 ? !(member && member->isStealthed()) : args[1].value() != "0";
        net::Command command;
        command.type = net::CommandType::Stealth;
        command.param = on ? 1 : 0;
        submit(command, "stealth");
    });
    auto anySession = [this]() -> CoopSession & {
        if (!_coop) {
            throw std::runtime_error("no co-op session");
        }
        return *_coop;
    };
    _console.registerCommand("coopready", "co-op: answer the area-exit ready check: coopready [1|0]", [=](const ConsoleArgs &args) {
        bool ready = args.size() < 2 || args[1].value() != "0";
        if (!anySession().answerReady(ready)) {
            throw std::runtime_error("no ready check is running");
        }
        _console.printLine(std::string("coop ready=") + (ready ? "1" : "0"));
    });
    // Text chat and pings (coopchatsession.cpp)
    auto sayLine = [=](const ConsoleArgs &args, net::ChatChannel channel, const char *usage) {
        std::string text;
        for (size_t i = 1; i < args.size(); ++i) {
            text += (i > 1 ? " " : "") + std::string(*args[i]);
        }
        if (text.empty()) {
            throw std::runtime_error(usage);
        }
        if (!anySession().chatSay(text, channel)) {
            throw std::runtime_error("the line was not sent");
        }
        _console.printLine("coop said");
    };
    _console.registerCommand("coopsay", "co-op: say a line to everyone: coopsay <text>", [=](const ConsoleArgs &args) {
        sayLine(args, net::ChatChannel::All, "Usage: coopsay <text>");
    });
    _console.registerCommand("coopteam", "co-op: say a line to your team (Free Mode): coopteam <text>", [=](const ConsoleArgs &args) {
        sayLine(args, net::ChatChannel::Team, "Usage: coopteam <text>");
    });
    _console.registerCommand("cooppingat", "co-op: ping for everyone: cooppingat [<object tag>|<x> <y> <z>] (default: where you stand)", [=](const ConsoleArgs &args) {
        auto &session = anySession();
        glm::vec3 point(0.0f);
        uint32_t objectId = 0;
        if (auto player = _party.player()) {
            point = player->position();
        }
        if (args.size() == 4) {
            point = glm::vec3(parseFloat(args, 1, "x"), parseFloat(args, 2, "y"), parseFloat(args, 3, "z"));
        } else if (args.size() == 2) {
            std::shared_ptr<Object> object = _module && _module->area() ? _module->area()->getObjectByTag(std::string(*args[1])) : nullptr;
            if (!object) {
                throw std::runtime_error("no object with that tag");
            }
            objectId = object->id();
            point = object->position();
        } else if (args.size() != 1) {
            throw std::runtime_error("Usage: cooppingat [<object tag>|<x> <y> <z>]");
        }
        if (!session.pingAt(point, objectId)) {
            throw std::runtime_error("the ping was not sent");
        }
        _console.printLine("coop pinged");
    });
    _console.registerCommand("coopmute", "co-op host: stop a player chatting and pinging: coopmute <player name>", [=](const ConsoleArgs &args) {
        if (args.size() < 2 || !anySession().chatMute(std::string(*args[1]), true)) {
            throw std::runtime_error("Usage (host only): coopmute <player name>");
        }
        _console.printLine("coop muted " + std::string(*args[1]));
    });
    _console.registerCommand("coopunmute", "co-op host: let a muted player chat again: coopunmute <player name>", [=](const ConsoleArgs &args) {
        if (args.size() < 2 || !anySession().chatMute(std::string(*args[1]), false)) {
            throw std::runtime_error("that player is not muted (host only): coopunmute <player name>");
        }
        _console.printLine("coop unmuted " + std::string(*args[1]));
    });
    _console.registerCommand("coopchat", "co-op: print the last chat lines: coopchat [<lines>]", [=](const ConsoleArgs &args) {
        const auto &lines = anySession().chatLog().lines();
        size_t count = std::min<size_t>(lines.size(), args.size() > 1 ? args.get<int>(1).value_or(10) : 10);
        for (size_t i = lines.size() - count; i < lines.size(); ++i) {
            _console.printLine(lines[i].name + ": " + lines[i].text);
        }
    });
    _console.registerCommand("coopchatsay", "co-op: say on a Persistent Galaxy channel: coopchatsay <global|planet|local|party> <text...>", [=](const ConsoleArgs &args) {
        auto &session = anySession();
        auto ch = args.size() > 1 ? parseMmoChannelName(std::string(*args[1])) : std::nullopt;
        if (args.size() < 3 || !ch || !isSendableMmoChannel(*ch)) {
            throw std::runtime_error("Usage: coopchatsay <global|planet|local|party> <text...>");
        }
        std::string text;
        for (size_t i = 2; i < args.size(); ++i) {
            if (i > 2) {
                text += ' ';
            }
            text += std::string(*args[i]);
        }
        if (!session.chatSayMmo(*ch, text)) {
            throw std::runtime_error("the line was not sent");
        }
        _console.printLine(std::string("coopchatsay ") + mmoChannelId(*ch));
    });
    _console.registerCommand("coopchatui", "co-op: inspect or control Persistent Galaxy chat HUD", [=](const ConsoleArgs &args) {
        namespace json = boost::json;
        auto &session = anySession();
        auto &log = session.chatLog();
        std::string op = args.size() > 1 ? std::string(*args[1]) : "status";
        if (op == "hide") {
            bool on = args.size() < 3 || args[2].value() != "0";
            log.setHidden(on);
            if (on) {
                closeChatInput();
                log.setOpen(false);
            }
            saveChatSettings();
        } else if (op == "pin") {
            bool on = args.size() < 3 || args[2].value() != "0";
            log.setPinned(on);
            saveChatSettings();
        } else if (op == "channel") {
            auto ch = args.size() > 2 ? parseMmoChannelName(std::string(*args[2])) : std::nullopt;
            if (!ch || !isSendableMmoChannel(*ch)) {
                throw std::runtime_error("Usage: coopchatui channel <global|planet|local|party>");
            }
            _chatInput.setSendChannel(*ch);
            saveChatSettings();
        } else if (op == "filter") {
            if (args.size() < 3) {
                throw std::runtime_error("Usage: coopchatui filter <global|planet|local|party|combat|server|all|nocombat> [1|0]");
            }
            std::string target = std::string(*args[2]);
            if (target == "all") {
                log.setChannelMask(kAllMmoChannelsMask);
            } else if (target == "nocombat") {
                log.setChannelMask(static_cast<uint8_t>(kAllMmoChannelsMask & ~mmoChannelBit(MmoChatChannel::Combat)));
            } else if (auto ch = parseMmoChannelName(target)) {
                if (args.size() > 3) {
                    log.setChannelEnabled(*ch, args[3].value() != "0");
                } else {
                    log.toggleChannel(*ch);
                }
            } else {
                throw std::runtime_error("unknown chat channel filter: " + target);
            }
            saveChatSettings();
        } else if (op == "open") {
            log.setHidden(false);
            if (args.size() > 2) {
                _chatInput.openWithPrefix(std::string(*args[2]));
            } else {
                _chatInput.open();
            }
            log.setOpen(true);
        } else if (op == "close") {
            closeChatInput();
            log.setOpen(false);
        } else if (op == "scroll") {
            int delta = args.size() > 2 ? args.get<int>(2).value_or(0) : 0;
            log.scroll(delta, 8);
        } else if (op == "clear") {
            log.clear();
        } else if (op != "status") {
            throw std::runtime_error("Usage: coopchatui [status|hide|pin|channel|filter|open|close|scroll|clear]");
        }
        json::object root;
        root["open"] = _chatInput.isOpen();
        root["hidden"] = log.hidden();
        root["pinned"] = log.pinned();
        root["unread"] = static_cast<int>(log.unreadWhileHidden());
        root["mask"] = static_cast<int>(log.channelMask());
        root["sendChannel"] = mmoChannelId(_chatInput.sendChannel());
        root["text"] = _chatInput.text();
        root["cursor"] = static_cast<int>(_chatInput.cursor());
        root["offset"] = static_cast<int>(log.offset());
        root["totalLines"] = static_cast<int>(log.lines().size());
        root["filteredLines"] = static_cast<int>(log.filteredCount());
        json::array enabled;
        for (uint8_t i = 0; i < static_cast<uint8_t>(MmoChatChannel::Count); ++i) {
            auto ch = static_cast<MmoChatChannel>(i);
            if (log.isChannelEnabled(ch)) {
                enabled.push_back(mmoChannelId(ch));
            }
        }
        root["enabled"] = std::move(enabled);
        json::array visible;
        for (const auto &entry : log.visible(session.chatNow(), 8)) {
            if (!entry.line) {
                continue;
            }
            json::object lineObj;
            lineObj["channel"] = mmoChannelId(entry.line->mmoChannel);
            lineObj["name"] = entry.line->name;
            lineObj["text"] = entry.line->text;
            visible.push_back(std::move(lineObj));
        }
        root["visible"] = std::move(visible);
        _console.printLine(json::serialize(root));
    });
    _console.registerCommand("coopforce","co-op host: move the party now, whoever is ready", [=](const ConsoleArgs &) {
        if (!anySession().forceTransition()) {
            throw std::runtime_error("no ready check is running");
        }
        _console.printLine("coop forced");
    });
    _console.registerCommand("cooppause", "co-op: world pause is permanently disabled for real-time multiplayer", [=](const ConsoleArgs &) {
        _console.printLine("coop paused=0 (pause permanently disabled for multiplayer)");
    });
    _console.registerCommand("cooptake", "co-op client: take from the open container: cooptake [all|<host item id>]", [=](const ConsoleArgs &args) {
        auto &session = clientSession();
        auto container = session.statusJson().at("viewing").as_uint64();
        if (!container) {
            throw std::runtime_error("no container is open");
        }
        int32_t item = 0;
        if (args.size() > 1 && args[1].value() != "all") {
            auto id = args.get<int>(1);
            if (!id) {
                throw std::runtime_error("Usage: cooptake [all|<host item id>]");
            }
            item = *id;
        }
        uint32_t seq = session.submitRequest(net::CommandType::TakeItem, static_cast<uint32_t>(container), item);
        _console.printLine("coop take seq=" + std::to_string(seq) + " container=" + std::to_string(container));
    });
    _console.registerCommand("coopclose", "co-op client: close the open container screen", [=](const ConsoleArgs &) {
        if (!clientSession().clientContainerClose()) {
            throw std::runtime_error("not a co-op client");
        }
        _console.printLine("coop closed");
    });
    _console.registerCommand("cooppick", "co-op client: pick a free companion: cooppick <tag>", [=](const ConsoleArgs &args) {
        if (args.size() != 2) {
            throw std::runtime_error("Usage: cooppick <tag>");
        }
        uint32_t seq = clientSession().submitRequest(net::CommandType::PickSlot, 0, 0, std::string(*args[1]));
        _console.printLine("coop pick seq=" + std::to_string(seq));
    });
    // Co-op completeness: the client's own inventory, equipment and level-up,
    // through the same calls its action bar, equipment and level-up screens make.
    auto sharedItem = [this](const std::string &which) -> std::shared_ptr<Item> {
        auto player = _party.player();
        if (!player) {
            return nullptr;
        }
        for (const auto &item : player->items()) {
            if (item && (boost::iequals(item->blueprintResRef(), which) || boost::iequals(item->tag(), which))) {
                return item;
            }
        }
        return nullptr;
    };
    _console.registerCommand("coopuseitem", "co-op client: use a shared inventory item as the action bar does: coopuseitem <template|tag> [host id|tag]", [=](const ConsoleArgs &args) {
        if (args.size() < 2) {
            throw std::runtime_error("Usage: coopuseitem <item> [target]");
        }
        auto &session = clientSession();
        auto item = sharedItem(std::string(*args[1]));
        if (!item) {
            throw std::runtime_error("no shared inventory item " + std::string(*args[1]));
        }
        uint32_t targetId = args.size() > 2 ? target(args, 2) : 0;
        session.clientUseItem(item, targetId);
        _console.printLine("coop use_item host_item=" + std::to_string(session.clientHostItemId(item->id())));
    });
    _console.registerCommand("coopequip", "co-op client: equip a shared inventory item on the companion as the equipment screen does: coopequip <template|tag|none> <slot>", [=](const ConsoleArgs &args) {
        auto slot = args.get<int>(2);
        if (args.size() != 3 || !slot) {
            throw std::runtime_error("Usage: coopequip <item|none> <slot>");
        }
        auto &session = clientSession();
        std::shared_ptr<Item> item;
        if (!boost::iequals(std::string(*args[1]), "none")) {
            item = sharedItem(std::string(*args[1]));
            if (!item) {
                throw std::runtime_error("no shared inventory item " + std::string(*args[1]));
            }
        }
        session.clientEquip(item, *slot);
        _console.printLine("coop equip slot=" + std::to_string(*slot) + " host_item=" + std::to_string(item ? session.clientHostItemId(item->id()) : 0));
    });
    // Self-directed equipment (fork addition): what the controlled character wears, what it
    // carries, and where each carried item may go by the game's own rules. The host still
    // judges every coopequip it is sent.
    _console.registerCommand("coopgear", "co-op client: the controlled character's equipment and the items it carries, as one line of JSON", [=](const ConsoleArgs &) {
        namespace json = boost::json;
        auto &session = clientSession();
        auto member = std::dynamic_pointer_cast<Creature>(session.localObjectForHost(session.controlledHostId()));
        if (!member) {
            throw std::runtime_error("no companion");
        }
        static const std::pair<int, const char *> kSlots[] = {
            {InventorySlots::head, "head"}, {InventorySlots::body, "body"}, {InventorySlots::hands, "hands"},
            {InventorySlots::rightWeapon, "main hand"}, {InventorySlots::leftWeapon, "off hand"},
            {InventorySlots::leftArm, "left arm"}, {InventorySlots::rightArm, "right arm"},
            {InventorySlots::implant, "implant"}, {InventorySlots::belt, "belt"}};
        auto describe = [this](const Item &item) {
            json::object entry;
            // What using it does, as the game's own companions sort what they carry (ItemAttributes::addItem).
            if (auto type = item.activateSpell()) {
                if (auto spell = _services.game.spells.get(*type)) {
                    entry["use"] = spell->hostile ? "attack" : (spell->itemTargeting ? "guard" : "heal");
                }
            }
            entry["tpl"] = item.blueprintResRef();
            entry["tag"] = item.tag();
            entry["name"] = item.localizedName();
            entry["description"] = coopCutText(item.descIdentified().empty() ? item.description() : item.descIdentified(), 300);
            entry["baseItem"] = item.baseItemType();
            entry["stack"] = item.stackSize();
            return entry;
        };
        json::object root;
        json::array worn;
        for (const auto &[slot, name] : kSlots) {
            json::object entry;
            entry["slot"] = slot;
            entry["name"] = name;
            if (auto item = member->getEquippedItem(slot)) {
                entry["item"] = describe(*item);
            }
            worn.push_back(std::move(entry));
        }
        root["slots"] = std::move(worn);
        json::array bag;
        if (auto player = _party.player()) {
            for (const auto &item : player->items()) {
                if (!item || !session.clientHostItemId(item->id())) {
                    continue;
                }
                auto entry = describe(*item);
                json::array fits;
                const char *cannot = nullptr;
                for (const auto &[slot, name] : kSlots) {
                    auto decision = evaluateEquipmentCandidate(*member, slot, item.get());
                    if (decision.valid) {
                        fits.push_back(slot);
                        continue;
                    }
                    switch (decision.reason) {
                    case EquipmentCandidateReason::MissingRequiredFeat:
                        cannot = "needs training this character does not have";
                        break;
                    case EquipmentCandidateReason::WrongBodyType:
                    case EquipmentCandidateReason::SubraceDenied:
                        cannot = "not made for this kind of character";
                        break;
                    default:
                        break;
                    }
                }
                if (fits.empty() && cannot) {
                    entry["cannot"] = cannot;
                }
                entry["slots"] = std::move(fits);
                bag.push_back(std::move(entry));
            }
        }
        root["bag"] = std::move(bag);
        _console.printLine(json::serialize(root));
    });
    _console.registerCommand("coopgive", "co-op Free Mode host: hand a guest an item from your inventory: coopgive <player name|client id> <template|tag>", [this](const ConsoleArgs &args) {
        if (args.size() != 3) {
            throw std::runtime_error("Usage: coopgive <player name|client id> <template|tag>");
        }
        if (!_coop || !_coop->isHost()) {
            throw std::runtime_error("only the host can give");
        }
        auto why = _coop->hostGiveToGuest(std::string(*args[1]), std::string(*args[2]));
        if (!why.empty()) {
            throw std::runtime_error(why);
        }
        _console.printLine("coop gave " + std::string(*args[2]) + " to " + std::string(*args[1]));
    });
    _console.registerCommand("cooptakeback", "co-op Free Mode host: a guest's character hands you an item it carries (the item itself, with what was done to it): cooptakeback <player name|client id> <template|tag>", [this](const ConsoleArgs &args) {
        if (args.size() != 3) {
            throw std::runtime_error("Usage: cooptakeback <player name|client id> <template|tag>");
        }
        if (!_coop || !_coop->isHost()) {
            throw std::runtime_error("only the host can take back");
        }
        auto why = _coop->hostTakeFromGuest(std::string(*args[1]), std::string(*args[2]));
        if (!why.empty()) {
            throw std::runtime_error(why);
        }
        _console.printLine("coop took " + std::string(*args[2]) + " back from " + std::string(*args[1]));
    });
    _console.registerCommand("cooppackui", "co-op Free Mode host: opt a guest seat into native Inventory / Equipment portrait & transfer UI: cooppackui <player name|client id> [0|1]", [this](const ConsoleArgs &args) {
        if (args.size() < 2 || args.size() > 3) {
            throw std::runtime_error("Usage: cooppackui <player name|client id> [0|1]");
        }
        if (!_coop || !_coop->isHost()) {
            throw std::runtime_error("only the host can configure companion pack UI");
        }
        bool on = args.size() < 3 || std::string(*args[2]) != "0";
        if (!_coop->hostSetPackManageable(std::string(*args[1]), on)) {
            throw std::runtime_error("no such player");
        }
        _console.printLine(std::string("cooppackui ") + std::string(*args[1]) + (on ? " 1" : " 0"));
    });
    _console.registerCommand("cooppackevents", "co-op Free Mode host: drain host Inventory / Equipment transfers and outfit edits for a guest as JSON: cooppackevents [player name]", [this](const ConsoleArgs &args) {
        namespace json = boost::json;
        if (!_coop || !_coop->isHost()) {
            throw std::runtime_error("only the host records pack UI events");
        }
        std::string who = args.size() >= 2 ? std::string(*args[1]) : std::string();
        auto events = _coop->takeHostPackEvents(who);
        json::array arr;
        for (const auto &ev : events) {
            json::object obj;
            obj["guest"] = ev.guest;
            obj["kind"] = ev.kind;
            obj["tpl"] = ev.tpl;
            obj["name"] = ev.name;
            obj["slot"] = ev.slot;
            arr.push_back(std::move(obj));
        }
        json::object root;
        root["events"] = std::move(arr);
        _console.printLine(json::serialize(root));
    });
    // A conversation driven from outside, on the game's own conversation screen (outsidedialog.h).
    _console.registerCommand("talkopen", "open or continue a conversation driven from outside: talkopen <object id of the one spoken to> <base64 of the JSON exchange>", [this](const ConsoleArgs &args) {
        auto id = args.get<uint32_t>(1);
        if (args.size() != 3 || !id) {
            throw std::runtime_error("Usage: talkopen <object id> <base64 JSON>");
        }
        auto owner = getObjectById<Creature>(*id);
        if (!owner || !owner->isRuntimeLive() || owner->isDead()) {
            throw std::runtime_error("there is nobody with that id to talk to");
        }
        OutsideDialog built;
        try {
            built = buildOutsideDialog(parseOutsideDialog(decodeBase64(std::string(*args[2]))), "p2talk");
        } catch (const std::invalid_argument &e) {
            throw std::runtime_error(e.what());
        }
        float mouth = built.mouthSpeed;
        auto why = startOutsideDialog(owner, std::move(built));
        if (!why.empty()) {
            throw std::runtime_error(why);
        }
        owner->setSilentTalkSpeed(mouth); // only what the outside program asked; 1 otherwise
        _console.printLine(outsideDialogStateJson());
    });
    // How long a chat line stays on this screen. Nothing changes until it is called.
    _console.registerCommand("coopchattime", "co-op: how long a chat line shows on this screen: coopchattime <seconds> [more seconds per character]", [this](const ConsoleArgs &args) {
        auto seconds = args.get<float>(1);
        auto each = args.size() > 2 ? args.get<float>(2) : std::optional<float>(0.0f);
        if (!_coop || args.size() < 2 || args.size() > 3 || !seconds || !each) {
            throw std::runtime_error("Usage: coopchattime <seconds> [more seconds per character] (in a co-op session)");
        }
        _coop->chatLog().setTiming(*seconds, *each);
        _console.printLine("coopchattime show=" + std::to_string(_coop->chatLog().showSeconds()) + " perCharacter=" + std::to_string(_coop->chatLog().secondsPerCharacter()));
    });
    _console.registerCommand("coopchatsize", "co-op: how large the chat is drawn on this screen, as a multiple of its usual size: coopchatsize <1 to 4>", [this](const ConsoleArgs &args) {
        auto scale = args.get<float>(1);
        if (!_coop || args.size() != 2 || !scale) {
            throw std::runtime_error("Usage: coopchatsize <1 to 4> (in a co-op session)");
        }
        _coop->chatLog().setTextScale(*scale);
        _console.printLine("coopchatsize " + std::to_string(_coop->chatLog().textScale()));
    });
    _console.registerCommand("talkstate", "where the conversation driven from outside is, or where the last one ended, as one line of JSON", [this](const ConsoleArgs &) {
        _console.printLine(outsideDialogStateJson());
    });
    _console.registerCommand("talkclose", "end the conversation driven from outside", [this](const ConsoleArgs &) {
        closeOutsideDialog();
        _console.printLine(outsideDialogStateJson());
    });
    _console.registerCommand("conversationstats", "what the game's conversation checks read from the player's character, as one line of JSON", [this](const ConsoleArgs &) {
        namespace json = boost::json;
        auto player = _party.player();
        if (!player) {
            throw std::runtime_error("there is no player character");
        }
        json::object root;
        root["tag"] = player->tag();
        root["name"] = player->name();
        // The same values the game's scripts read: GetSkillRank, GetHitDice, GetHasSpell.
        root["persuade"] = player->getSkillValue(SkillType::Persuade);
        root["level"] = player->attributes().getAggregateLevel();
        root["charisma"] = player->attributes().getAbilityScore(Ability::Charisma);
        root["affectMind"] = player->attributes().hasSpell(SpellType::AffectMind);
        root["dominateMind"] = player->attributes().hasSpell(SpellType::DominateMind);
        root["alignment"] = player->goodEvil();
        _console.printLine(json::serialize(root));
    });
    _console.registerCommand("cooptalkable", "co-op host: let a guest be talked to by clicking their character: cooptalkable <player name|client id> <1|0>", [this](const ConsoleArgs &args) {
        auto on = args.get<int>(2);
        if (args.size() != 3 || !on) {
            throw std::runtime_error("Usage: cooptalkable <player name|client id> <1|0>");
        }
        if (!_coop || !_coop->isHost() || !_coop->hostSetTalkable(std::string(*args[1]), *on != 0)) {
            throw std::runtime_error("no such player on this host");
        }
        _console.printLine(std::string("coop talkable ") + (*on != 0 ? "on" : "off"));
    });
    _console.registerCommand("coopbag", "co-op host: the items in your inventory that coopgive can hand to a guest, as one line of JSON", [this](const ConsoleArgs &) {
        namespace json = boost::json;
        if (!_coop || !_coop->isHost()) {
            throw std::runtime_error("only the host has a bag to give from");
        }
        json::array list;
        if (auto giver = _party.actualPlayer()) {
            for (const auto &item : giver->items()) {
                if (!item || item->isEquipped() || item->plotFlag() || item->blueprintResRef().empty() || list.size() >= 200) {
                    continue;
                }
                json::object entry;
                entry["tpl"] = item->blueprintResRef();
                entry["name"] = item->localizedName();
                entry["stack"] = item->stackSize();
                list.push_back(std::move(entry));
            }
        }
        _console.printLine(json::serialize(list));
    });
    _console.registerCommand("coopawaken", "co-op Free Mode host: awaken a guest's Force sensitivity, grant a starting power and Force pool: coopawaken <player name|client id> <spell id> [base fp=40]", [this](const ConsoleArgs &args) {
        namespace json = boost::json;
        auto spellId = args.get<int>(2);
        if (args.size() < 3 || args.size() > 4 || !spellId) {
            throw std::runtime_error("Usage: coopawaken <player name|client id> <spell id> [base fp=40]");
        }
        int baseFp = 40;
        if (args.size() == 4) {
            auto parsedFp = args.get<int>(3);
            if (!parsedFp) {
                throw std::runtime_error("Usage: coopawaken <player name|client id> <spell id> [base fp=40]");
            }
            baseFp = *parsedFp;
        }
        if (!_coop || !_coop->isHost()) {
            throw std::runtime_error("only the host can awaken a guest");
        }
        json::object out;
        auto why = _coop->hostAwakenGuest(std::string(*args[1]), *spellId, baseFp, out);
        if (!why.empty()) {
            throw std::runtime_error(why);
        }
        _console.printLine(json::serialize(out));
    });
    _console.registerCommand("coopbond", "co-op Free Mode host: set or clear Persistent Galaxy hired-companion Force-Bond (0..10): coopbond <a_ref> <b_ref> <tier>", [this](const ConsoleArgs &args) {
        namespace json = boost::json;
        auto tier = args.get<int>(3);
        if (args.size() != 4 || !tier) {
            throw std::runtime_error("Usage: coopbond <a_ref> <b_ref> <tier_0_10>");
        }
        if (!_coop || !_coop->isHost()) {
            throw std::runtime_error("only the host can set a Force-Bond");
        }
        json::object out;
        auto why = _coop->hostSetForceBond(std::string(*args[1]), std::string(*args[2]), *tier, out);
        if (!why.empty()) {
            throw std::runtime_error(why);
        }
        _console.printLine(json::serialize(out));
    });
    _console.registerCommand("coopwager", "co-op Free Mode host: settle a credit wager between party gold and a guest's purse: coopwager <player name|client id> <delta to guest>", [this](const ConsoleArgs &args) {
        namespace json = boost::json;
        auto delta = args.get<int>(2);
        if (args.size() != 3 || !delta) {
            throw std::runtime_error("Usage: coopwager <player name|client id> <delta to guest>");
        }
        if (!_coop || !_coop->isHost()) {
            throw std::runtime_error("only the host can settle a wager");
        }
        json::object out;
        auto why = _coop->hostSettleWager(std::string(*args[1]), *delta, out);
        if (!why.empty()) {
            throw std::runtime_error(why);
        }
        _console.printLine(json::serialize(out));
    });
    _console.registerCommand("coopsandbox", "co-op Free Mode host: atomic dedicated sandbox API (init_host|spawn|grant|perk|abort_dialog|tune_npc|npc_status|move|revive|redirect|set_faction|kill|inspect_barks|inspect_hud|vault_mode|vault_export|vault_import|spawn_placeable|remove_object|interact_register|interact_poll|send_menu|mmo_hud|mmo_hud_to|phase|say_phase|say_to|open_doors|telegraph|telegraph_clear|aoe_resolve|bond)", [this](const ConsoleArgs &args) {
        bool clientInspect = (args.size() >= 2 && args[1] && (*args[1] == "inspect_barks" || *args[1] == "inspect_hud"));
        if (!_coop || (!clientInspect && !_coop->isHost())) {
            throw std::runtime_error("coopsandbox: not a co-op host");
        }
        std::vector<std::string> argv;
        argv.reserve(args.size());
        for (size_t i = 1; i < args.size(); ++i) {
            if (args[i]) {
                argv.emplace_back(*args[i]);
            }
        }
        boost::json::object out;
        auto why = _coop->hostSandboxOp(argv, out);
        if (!why.empty()) {
            throw std::runtime_error(why);
        }
        _console.printLine(boost::json::serialize(out));
    });
    _console.registerCommand("coopnote", "co-op Free Mode host: place a custom-titled personal datapad note in Party Inventory: coopnote <base64 JSON>", [this](const ConsoleArgs &args) {
        namespace json = boost::json;
        if (args.size() != 2) {
            throw std::runtime_error("Usage: coopnote <base64 JSON>");
        }
        if (!_coop || !_coop->isHost() || !_coop->freeMode()) {
            throw std::runtime_error("coopnote: host, Free Mode only");
        }
        auto owner = _party.actualPlayer() ? _party.actualPlayer() : _party.player();
        if (!owner || !owner->isRuntimeLive()) {
            throw std::runtime_error("no player inventory owner");
        }
        json::value parsed;
        try {
            parsed = json::parse(decodeBase64(std::string(*args[1])));
        } catch (const std::exception &e) {
            throw std::runtime_error(std::string("coopnote invalid JSON: ") + e.what());
        }
        if (!parsed.is_object()) {
            throw std::runtime_error("coopnote expected a JSON object");
        }
        const auto &obj = parsed.as_object();
        auto strField = [&](const char *key) -> std::string {
            auto it = obj.find(key);
            return (it != obj.end() && it->value().is_string())
                       ? std::string(it->value().as_string().c_str())
                       : std::string();
        };
        std::string title = boost::trim_copy(strField("title"));
        std::string body = boost::trim_copy(strField("body"));
        std::string rawTag = boost::trim_copy(strField("tag"));
        if (title.empty() || body.empty()) {
            throw std::runtime_error("coopnote requires non-empty title and body");
        }
        if (title.size() > 120) {
            title.resize(120);
        }
        if (body.size() > 4000) {
            body.resize(4000);
        }
        std::string tag;
        for (char c : rawTag) {
            if (std::isalnum(static_cast<unsigned char>(c)) || c == '_') {
                tag.push_back(static_cast<char>(std::tolower(static_cast<unsigned char>(c))));
            }
            if (tag.size() >= 32) {
                break;
            }
        }
        if (tag.empty()) {
            tag = "p2_note_" + std::to_string(_tickCount);
        }
        for (const auto &existing : owner->items()) {
            if (existing && existing->isRuntimeLive() && boost::iequals(existing->tag(), tag)) {
                json::object dup;
                dup["id"] = existing->id();
                dup["tag"] = existing->tag();
                dup["title"] = existing->localizedName();
                dup["duplicate"] = true;
                _console.printLine(json::serialize(dup));
                return;
            }
        }
        auto tpl = _services.resource.gffs.get("g_i_datapad001", resource::ResType::Uti);
        auto gff = tpl ? tpl->deepCopy()
                       : resource::Gff::Builder()
                             .type(0)
                             .field(resource::Gff::Field::newInt("BaseItem", 63))
                             .build();
        replaceSaveField(*gff, resource::Gff::Field::newResRef("TemplateResRef", "g_i_datapad001"));
        replaceSaveField(*gff, resource::Gff::Field::newCExoString("Tag", tag));
        replaceSaveField(*gff, resource::Gff::Field::newCExoLocString("LocalizedName", -1, title));
        replaceSaveField(*gff, resource::Gff::Field::newCExoLocString("Description", -1, body));
        replaceSaveField(*gff, resource::Gff::Field::newCExoLocString("DescIdentified", -1, body));
        replaceSaveField(*gff, resource::Gff::Field::newByte("Identified", 1));
        replaceSaveField(*gff, resource::Gff::Field::newWord("StackSize", 1));
        replaceSaveField(*gff, resource::Gff::Field::newByte("Plot", 1));
        replaceSaveField(*gff, resource::Gff::Field::newByte("Dropable", 1));
        replaceSaveField(*gff, resource::Gff::Field::newByte("Stolen", 0));
        replaceSaveField(*gff, resource::Gff::Field::newDword("Cost", 0));
        replaceSaveField(*gff, resource::Gff::Field::newDword("AddCost", 0));

        auto ctx = SerializedIdentityContext::templateResource("g_i_datapad001");
        auto item = newOwnedItem(*gff, ctx);
        if (!item) {
            throw std::runtime_error("coopnote could not instantiate datapad item");
        }
        item->captureSaveRecord(*gff, ctx, {SaveRecordOriginKind::PartyInventoryItem, "inventory"});
        owner->addItem(item);

        json::object res;
        res["id"] = item->id();
        res["tag"] = item->tag();
        res["title"] = item->localizedName();
        res["duplicate"] = false;
        _console.printLine(json::serialize(res));
    });
    _console.registerCommand("coopjournal", "co-op Free Mode host: add/update or query custom companion quests in the native Journal: coopjournal <base64 JSON>", [this](const ConsoleArgs &args) {
        namespace json = boost::json;
        if (args.size() != 2) {
            throw std::runtime_error("Usage: coopjournal <base64 JSON>");
        }
        if (!_coop || !_coop->isHost() || !_coop->freeMode()) {
            throw std::runtime_error("coopjournal: host, Free Mode only");
        }
        json::value parsed;
        try {
            parsed = json::parse(decodeBase64(std::string(*args[1])));
        } catch (const std::exception &e) {
            throw std::runtime_error(std::string("coopjournal invalid JSON: ") + e.what());
        }
        if (!parsed.is_object()) {
            throw std::runtime_error("coopjournal expected a JSON object");
        }
        const auto &obj = parsed.as_object();
        if (auto qIt = obj.find("query"); qIt != obj.end() && qIt->value().is_bool() && qIt->value().as_bool()) {
            json::array questsOut;
            for (const auto &q : _journal.quests()) {
                json::object row;
                row["plot_id"] = q.plotId;
                row["state"] = q.state;
                row["title"] = _journal.getQuestName(q.plotId);
                row["text"] = _journal.getEntryText(q.plotId, q.state);
                row["completed"] = _journal.isCompleted(q.plotId);
                row["custom"] = (_journal.customQuestMeta(q.plotId) != nullptr);
                questsOut.push_back(std::move(row));
            }
            _console.printLine(json::serialize(json::object {{"quests", std::move(questsOut)}}));
            return;
        }
        auto strField = [&](const char *key) -> std::string {
            auto it = obj.find(key);
            return (it != obj.end() && it->value().is_string()) ? std::string(it->value().as_string().c_str()) : std::string();
        };
        auto intField = [&](const char *key, int defVal) -> int {
            auto it = obj.find(key);
            return (it != obj.end() && it->value().is_int64()) ? static_cast<int>(it->value().as_int64()) : defVal;
        };
        auto boolField = [&](const char *key, bool defVal) -> bool {
            auto it = obj.find(key);
            return (it != obj.end() && it->value().is_bool()) ? it->value().as_bool() : defVal;
        };
        std::string rawPlot = boost::trim_copy(strField("plot_id"));
        std::string title = boost::trim_copy(strField("title"));
        std::string text = boost::trim_copy(strField("text"));
        int state = std::max(1, intField("state", 10));
        int planetId = intField("planet_id", -1);
        bool completed = boolField("completed", false);
        bool notify = boolField("notify", true);
        std::string plotId;
        for (char c : rawPlot) {
            if (std::isalnum(static_cast<unsigned char>(c)) || c == '_') {
                plotId.push_back(static_cast<char>(std::tolower(static_cast<unsigned char>(c))));
            }
            if (plotId.size() >= 32) break;
        }
        if (plotId.rfind("p2q_", 0) != 0) {
            plotId = "p2q_" + (plotId.empty() ? "quest" : plotId.substr(0, 27));
        }
        if (title.empty() || text.empty()) {
            throw std::runtime_error("coopjournal requires non-empty title and text");
        }
        if (title.size() > 100) title.resize(100);
        if (text.size() > 3600) text.resize(3600);
        bool changed = _journal.upsertCustomQuest(plotId, title, state, text, completed, planetId, notify);
        if (_inGame && _screen == Screen::InGameMenu && _inGame->activeTab() == InGameMenuTab::Journal) {
            _inGame->openJournal();
        }
        _console.printLine(json::serialize(json::object {
            {"plot_id", plotId},
            {"state", state},
            {"completed", completed},
            {"changed", changed},
        }));
    });
    _console.registerCommand("coopepilogue", "co-op Free Mode host: stage or read personalized companion epilogue lines for End Credits: coopepilogue <base64 JSON>", [this](const ConsoleArgs &args) {
        namespace json = boost::json;
        if (args.size() != 2) {
            throw std::runtime_error("Usage: coopepilogue <base64 JSON>");
        }
        if (!_coop || !_coop->isHost() || !_coop->freeMode()) {
            throw std::runtime_error("coopepilogue: host, Free Mode only");
        }
        json::value parsed = json::parse(decodeBase64(std::string(*args[1])));
        if (!parsed.is_object()) {
            throw std::runtime_error("coopepilogue expected a JSON object");
        }
        const auto &obj = parsed.as_object();
        if (auto it = obj.find("lines"); it != obj.end() && it->value().is_array()) {
            std::vector<std::string> staged;
            for (const auto &v : it->value().as_array()) {
                if (v.is_string() && staged.size() < 80) {
                    std::string s(v.as_string().c_str());
                    if (s.size() > 120) s.resize(120);
                    staged.push_back(std::move(s));
                }
            }
            _epilogueLines = std::move(staged);
            if (_credits) {
                _credits->setExtraLines(_epilogueLines);
            }
        }
        json::array current;
        for (const auto &l : _epilogueLines) {
            current.push_back(json::value(l));
        }
        _console.printLine(json::serialize(json::object {
            {"count", _epilogueLines.size()},
            {"running", isCreditSequenceInProgress()},
            {"lines", std::move(current)},
        }));
    });
    _console.registerCommand("cooplegend", "co-op Free Mode host: spawn a returning past-campaign companion NPC in the current safe hub: cooplegend <base64 JSON>", [this](const ConsoleArgs &args) {
        namespace json = boost::json;
        if (args.size() != 2) {
            throw std::runtime_error("Usage: cooplegend <base64 JSON>");
        }
        if (!_coop || !_coop->isHost() || !_coop->freeMode()) {
            throw std::runtime_error("cooplegend: host, Free Mode only");
        }
        auto area = (_module && _module->area()) ? _module->area() : nullptr;
        auto leader = _party.getLeader();
        if (!area || !leader || !leader->isRuntimeLive()) {
            throw std::runtime_error("cooplegend: no active area or party leader");
        }
        json::value parsed = json::parse(decodeBase64(std::string(*args[1])));
        if (!parsed.is_object()) {
            throw std::runtime_error("cooplegend expected a JSON object");
        }
        const auto &obj = parsed.as_object();
        auto strField = [&](const char *key) -> std::string {
            auto it = obj.find(key);
            return (it != obj.end() && it->value().is_string()) ? std::string(it->value().as_string().c_str()) : std::string();
        };
        auto intField = [&](const char *key, int defVal) -> int {
            auto it = obj.find(key);
            return (it != obj.end() && it->value().is_int64()) ? static_cast<int>(it->value().as_int64()) : defVal;
        };
        uint32_t phaseId = 0;
        if (auto itPhase = obj.find("phase_id"); itPhase != obj.end()) {
            if (itPhase->value().is_uint64() && itPhase->value().as_uint64() <= std::numeric_limits<uint32_t>::max()) {
                phaseId = static_cast<uint32_t>(itPhase->value().as_uint64());
            } else if (itPhase->value().is_int64() && itPhase->value().as_int64() >= 0 &&
                       static_cast<uint64_t>(itPhase->value().as_int64()) <= std::numeric_limits<uint32_t>::max()) {
                phaseId = static_cast<uint32_t>(itPhase->value().as_int64());
            }
        }
        std::string name = boost::trim_copy(strField("name"));
        if (name.empty()) {
            throw std::runtime_error("cooplegend requires a non-empty name");
        }
        if (name.size() > 48) name.resize(48);
        std::string rawTag = boost::trim_copy(strField("tag"));
        std::string tag;
        for (char c : rawTag) {
            if (std::isalnum(static_cast<unsigned char>(c)) || c == '_') {
                tag.push_back(static_cast<char>(std::tolower(static_cast<unsigned char>(c))));
            }
            if (tag.size() >= 28) break;
        }
        if (tag.rfind("p2legend_", 0) != 0) {
            tag = "p2legend_" + (tag.empty() ? "vet" : tag.substr(0, 18));
        }
        if (auto existing = area->getObjectByTag(tag)) {
            if (auto liveCr = std::dynamic_pointer_cast<Creature>(existing);
                liveCr && liveCr->isRuntimeLive() && !liveCr->isDead() && !area->isObjectPendingDestruction(*liveCr)) {
                if (phaseId != 0) {
                    _services.game.reputes.setPhase(liveCr->id(), phaseId);
                }
                _coop->hostRegisterLegend(liveCr->id(), tag, name, _module->name());
                _console.printLine(json::serialize(json::object {
                    {"id", liveCr->id()},
                    {"tag", tag},
                    {"name", liveCr->name()},
                    {"duplicate", true},
                }));
                return;
            }
        }
        int slot = std::clamp(intField("class_slot", 1), 0, 5);
        int goodEvil = std::clamp(intField("alignment", 50), 0, 100);
        if (!_charGen) {
            _charGen = tryLoadGUI<CharacterGeneration>();
        }
        auto quick = _charGen ? _charGen->quickCharacterForAutomation(slot) : nullptr;
        auto creature = newCreature();
        creature->setTag(tag);
        creature->setName(name);
        creature->setGender(quick ? quick->gender : ((slot >= 3) ? Gender::Female : Gender::Male));
        creature->setAppearance(intField("appearance", quick ? quick->appearance : 6));
        try {
            creature->loadAppearance();
        } catch (const std::exception &) {
        }
        if (quick) {
            creature->attributes() = quick->attributes;
        }
        creature->setFaction(Faction::Friendly1);
        creature->setGoodEvil(goodEvil);
        creature->setPuppet(true);
        creature->setImmortal(true);
        creature->setMaxHitPoints(120);
        creature->setCurrentHitPoints(120);

        std::string armorTpl = boost::trim_copy(strField("armor_tpl"));
        if (!armorTpl.empty()) {
            if (auto arm = newItemFromBlueprint(armorTpl)) {
                creature->equip(InventorySlots::body, arm);
            }
        }
        std::string weaponTpl = boost::trim_copy(strField("weapon_tpl"));
        if (!weaponTpl.empty()) {
            if (auto weap = newItemFromBlueprint(weaponTpl)) {
                creature->equip(InventorySlots::rightWeapon, weap);
            }
        }

        bool hasCustomPos = false;
        glm::vec3 customPos {0.0f};
        if (auto itPos = obj.find("pos"); itPos != obj.end() && itPos->value().is_array() && itPos->value().as_array().size() >= 3) {
            const auto &arr = itPos->value().as_array();
            auto readNum = [](const json::value &v, float &outVal) -> bool {
                if (v.is_double()) {
                    outVal = static_cast<float>(v.as_double());
                } else if (v.is_int64()) {
                    outVal = static_cast<float>(v.as_int64());
                } else if (v.is_uint64()) {
                    outVal = static_cast<float>(v.as_uint64());
                } else {
                    return false;
                }
                return std::isfinite(outVal);
            };
            if (readNum(arr[0], customPos.x) && readNum(arr[1], customPos.y) && readNum(arr[2], customPos.z)) {
                hasCustomPos = true;
            }
        }

        if (phaseId != 0) {
            _services.game.reputes.setPhase(creature->id(), phaseId);
        }
        if (hasCustomPos) {
            creature->setPosition(customPos);
            if (!area->snapObjectToWalkmeshSafe(*creature, 0.45f, 4.0f)) {
                area->landObject(*creature);
            }
        } else {
            float facing = leader->getFacing();
            const std::array<glm::vec2, 6> candidates {{
                {std::cos(facing) * 3.0f - std::sin(facing) * 1.4f, std::sin(facing) * 3.0f + std::cos(facing) * 1.4f},
                {std::cos(facing) * 3.0f + std::sin(facing) * 1.4f, std::sin(facing) * 3.0f - std::cos(facing) * 1.4f},
                {2.8f, 1.5f},
                {-2.8f, 1.5f},
                {2.2f, -2.2f},
                {1.5f, 0.8f},
            }};
            bool placed = false;
            for (const auto &off : candidates) {
                creature->setPosition(leader->position() + glm::vec3(off.x, off.y, 0.0f));
                if (area->landObject(*creature)) {
                    placed = true;
                    break;
                }
            }
            if (!placed) {
                creature->setPosition(leader->position() + glm::vec3(1.2f, 0.8f, 0.0f));
                area->landObject(*creature);
            }
        }
        glm::vec2 toLeader = glm::vec2(leader->position()) - glm::vec2(creature->position());
        if (glm::length(toLeader) > 0.05f) {
            creature->setFacing(std::atan2(toLeader.y, toLeader.x) - glm::half_pi<float>());
        }
        area->add(creature);
        creature->updateModelAnimation();
        _coop->hostRegisterLegend(creature->id(), tag, name, _module->name());

        json::object outObj {
            {"id", creature->id()},
            {"tag", tag},
            {"name", name},
            {"duplicate", false},
            {"position", json::array {creature->position().x, creature->position().y, creature->position().z}},
        };
        if (phaseId != 0) {
            outObj["phase_id"] = phaseId;
        }
        _console.printLine(json::serialize(outObj));
    });
    _console.registerCommand("cooplevelup", "co-op client: level up the companion through the level-up screens (Recommended): cooplevelup", [=](const ConsoleArgs &) {
        auto &session = clientSession();
        auto member = std::dynamic_pointer_cast<Creature>(session.localObjectForHost(session.controlledHostId()));
        if (!member) {
            throw std::runtime_error("no companion");
        }
        if (!session.clientMayLevelUp()) {
            throw std::runtime_error("no level-up allowed now");
        }
        auto outcome = levelUpThroughScreen(member, true);
        _console.printLine("coop levelup " + (outcome.empty() ? std::string("(screens did not run)") : outcome));
    });
    // Self-directed level-ups (fork addition): a guest seat driven from outside reads what it
    // may take and sends its own choice. The host judges it exactly as it judges the screens'.
    _console.registerCommand("cooplevelupoptions", "co-op client: what the controlled character may choose at its next level, as one line of JSON: cooplevelupoptions [class id]", [=](const ConsoleArgs &args) {
        if (args.size() > 2) {
            throw std::runtime_error("Usage: cooplevelupoptions [class id]");
        }
        auto &session = clientSession();
        auto member = std::dynamic_pointer_cast<Creature>(session.localObjectForHost(session.controlledHostId()));
        if (!member) {
            throw std::runtime_error("no companion");
        }
        if (!session.clientMayLevelUp()) {
            throw std::runtime_error("no level-up allowed now");
        }
        ClassType targetClass = member->attributes().getEffectiveClass();
        if (args.size() == 2) {
            auto wanted = args.get<int>(1);
            if (!wanted || *wanted < 0 || *wanted > static_cast<int>(ClassType::Commando)) {
                throw std::runtime_error("invalid class id");
            }
            targetClass = static_cast<ClassType>(*wanted);
        }
        std::shared_ptr<CreatureClass> clazz;
        try {
            clazz = _services.game.classes.get(targetClass);
        } catch (const std::exception &) {
            clazz.reset();
        }
        if (!clazz) {
            throw std::runtime_error("the character's class did not load");
        }
        CreatureAttributes attrs(member->attributes());
        if (clazz->type() != attrs.getEffectiveClass()) {
            bool added = prestige::isPrestigeClass(clazz->type())
                             ? attrs.addPrestigeClass(clazz.get())
                             : (attrs.classLevels().size() < 2 && attrs.addMultiClass(clazz.get()));
            if (!added) {
                throw std::runtime_error("cannot take that class now");
            }
        }
        auto options = coopLevelUpOptions(_services.game.feats, _services.game.spells, *clazz, attrs, member->goodEvil() < 50);
        _console.printLine(coopLevelUpOptionsJson(options));
    });
    // The game's own tables behind a fighter's choices (fork addition), for a seat driven from outside: which
    // feats are ways of striking in close or of shooting, which feat each one follows, and for each kind of
    // weapon its focus, specialisation and required feats. Read-only; the same on host and client.
    _console.registerCommand("coopfightfacts", "the game's tables behind a fighter's choices, as one line of JSON: feats (close or ranged, and what each follows) and weapon kinds (focus, specialisation and required feats)", [this](const ConsoleArgs &) {
        namespace json = boost::json;
        json::array feats;
        for (int i = 1; i < 512; ++i) {
            auto feat = _services.game.feats.get(static_cast<FeatType>(i));
            if (!feat || feat->name.empty()) {
                continue;
            }
            json::object entry;
            entry["id"] = i;
            entry["name"] = feat->name;
            if (feat->useType == 0) {
                entry["use"] = "melee";
            } else if (feat->useType == 1) {
                entry["use"] = "ranged";
            }
            json::array after;
            for (FeatType before : {feat->preReqFeat1, feat->preReqFeat2}) {
                if (static_cast<int>(before) > 0 && _services.game.feats.get(before)) {
                    after.push_back(static_cast<int>(before));
                }
            }
            if (!after.empty()) {
                entry["after"] = std::move(after);
            }
            feats.push_back(std::move(entry));
        }
        json::array kinds;
        if (auto table = _services.resource.twoDas.get("baseitems")) {
            for (int row = 0; row < table->getRowCount(); ++row) {
                int focus = table->getInt(row, "focfeat", 0);
                int spec = table->getInt(row, "specfeat", 0);
                json::array needs;
                for (const char *column : {"reqfeat0", "reqfeat1", "reqfeat2"}) {
                    int feat = table->getInt(row, column, 0);
                    if (feat > 0) {
                        needs.push_back(feat);
                    }
                }
                if (focus <= 0 && spec <= 0 && needs.empty()) {
                    continue;
                }
                json::object entry;
                entry["base"] = row;
                entry["label"] = table->getString(row, "label");
                entry["weapon"] = table->getInt(row, "weapontype", 0) != 0;
                entry["ranged"] = table->getInt(row, "rangedweapon", 0) != 0;
                entry["wield"] = table->getInt(row, "weaponwield", 0);
                if (focus > 0) {
                    entry["focus"] = focus;
                }
                if (spec > 0) {
                    entry["spec"] = spec;
                }
                entry["needs"] = std::move(needs);
                kinds.push_back(std::move(entry));
            }
        }
        json::array powers;
        for (int i = 0; i < 512; ++i) {
            auto spell = _services.game.spells.get(static_cast<SpellType>(i));
            if (!spell || spell->name.empty() || !boost::istarts_with(spell->label, "FORCE_POWER")) {
                continue;
            }
            json::object entry;
            entry["id"] = i;
            entry["name"] = spell->name;
            entry["side"] = spell->goodEvil == 'G' ? "light" : spell->goodEvil == 'E' ? "dark" : "";
            entry["hostile"] = spell->hostile;
            powers.push_back(std::move(entry));
        }
        json::object root;
        root["feats"] = std::move(feats);
        root["kinds"] = std::move(kinds);
        root["powers"] = std::move(powers);
        // The rules' own names: the feat line that is for a weapon in each hand, the one that is for a single
        // weapon with the other hand empty, and how a weapon is held (a double blade counts as two; a rifle or
        // a heavy weapon takes both hands).
        root["twoWeaponFeat"] = static_cast<int>(FeatType::Ambidexterity);
        root["duelFeat"] = static_cast<int>(FeatType::Dueling);
        root["doubleWield"] = static_cast<int>(WeaponWield::DoubleBladedSword);
        json::array bothHands;
        bothHands.push_back(static_cast<int>(WeaponWield::BlasterRifle));
        bothHands.push_back(static_cast<int>(WeaponWield::HeavyWeapon));
        root["bothHandsWield"] = std::move(bothHands);
        _console.printLine(json::serialize(root));
    });
    // Self-knowledge (fork addition): what the controlled character is and can do, read by a
    // seat driven from outside so that it speaks and chooses by its own sheet. Read-only.
    _console.registerCommand("coopsheet", "co-op client: the controlled character's classes, abilities, skills, feats and powers, as one line of JSON", [=](const ConsoleArgs &) {
        auto &session = clientSession();
        auto member = std::dynamic_pointer_cast<Creature>(session.localObjectForHost(session.controlledHostId()));
        if (!member) {
            throw std::runtime_error("no companion");
        }
        CoopOwnSheetState state;
        for (int i = 0; i < 8; ++i) {
            state.skillValues[i] = member->getSkillValue(static_cast<SkillType>(i));
            if (auto skill = _services.game.skills.get(static_cast<SkillType>(i))) {
                state.skillUntrained[i] = skill->untrained;
            }
        }
        state.hitPoints = member->currentHitPoints();
        state.maxHitPoints = member->maxHitPoints();
        state.force = member->currentForce();
        state.maxForce = member->maxForcePoints();
        state.xp = member->xp();
        state.stealthed = member->isStealthed();
        state.origin = member->originId();
        state.originSkillMask = member->originSkillMask();
        _console.printLine(coopOwnSheetJson(_services.game.feats, _services.game.spells, member->attributes(), state));
    });
    _console.registerCommand("cooplevelupchoose", "co-op client: ask the host for the next level with these choices, checked by the host against the game's rules: cooplevelupchoose c<class>|a<ability>|s<skill>:<ranks>,...|f<feat>,...|p<power>,...", [=](const ConsoleArgs &args) {
        if (args.size() != 2) {
            throw std::runtime_error("Usage: cooplevelupchoose c<class>|a<ability>|s<skill>:<ranks>,...|f<feat>,...|p<power>,...");
        }
        if (!clientSession().clientMayLevelUp()) {
            throw std::runtime_error("no level-up allowed now");
        }
        CoopLevelUpChoice choice;
        if (!decodeCoopLevelUp(std::string(*args[1]), choice)) {
            throw std::runtime_error("that is not a level-up choice");
        }
        net::Command command;
        command.type = net::CommandType::LevelUp;
        command.item = encodeCoopLevelUp(choice);
        submit(command, "level_up");
    });
    _console.registerCommand("coophandover", "co-op host: hand a terminal or console to a player: coophandover <client id> <object id|tag> [1|0]", [this](const ConsoleArgs &args) {
        if (!_coop || !_coop->isHost()) {
            throw std::runtime_error("not a co-op host");
        }
        auto client = args.get<int>(1);
        if (!client || args.size() < 3) {
            throw std::runtime_error("Usage: coophandover <client id> <object id|tag> [1|0]");
        }
        std::string which(*args[2]);
        std::shared_ptr<Object> object;
        if (std::all_of(which.begin(), which.end(), [](unsigned char c) { return std::isdigit(c) != 0; })) {
            object = getObjectById(static_cast<uint32_t>(std::stoul(which)));
        } else if (_module && _module->area()) {
            object = _module->area()->getObjectByTag(which);
        }
        if (!object) {
            throw std::runtime_error("no object " + which);
        }
        bool on = args.size() < 4 || args.get<int>(3).value_or(1) != 0;
        if (!_coop->handOver(static_cast<uint32_t>(*client), object->id(), on)) {
            throw std::runtime_error("no client " + std::to_string(*client));
        }
        _console.printLine("coop handover " + std::string(on ? "on " : "off ") + std::to_string(object->id()));
    });
    // Minigames
    _console.registerCommand("mganim", "swoop race: what an animation of the player's models drives, and the animations played lately: mganim [name]", [this](const ConsoleArgs &args) {
        std::string recent;
        for (const auto &name : _swoopRace.recentAnimations()) {
            recent += (recent.empty() ? "\"" : ",\"") + name + "\"";
        }
        std::string described = _swoopRace.describeAnimation(args.size() > 1 ? std::string(*args[1]) : std::string());
        _console.printLine("{\"recent\":[" + recent + "],\"engineSound\":\"" + _swoopRace.engineSound() + "\",\"animation\":" + described + "}");
    });
    _console.registerCommand("coopmg", "co-op: the running minigame's co-op side (owner, inputs, the client's playback) as JSON", [this](const ConsoleArgs &) {
        if (!_coop) {
            _console.printLine("{\"role\":\"none\"}");
            return;
        }
        _console.printLine(boost::json::serialize(_coop->miniGameJson()));
    });
    _console.registerCommand("coophandmg", "co-op host: hand the running minigame to a player, or take it back: coophandmg <client id> [1|0]", [this](const ConsoleArgs &args) {
        if (!_coop || !_coop->isHost()) {
            throw std::runtime_error("not a co-op host");
        }
        auto client = args.get<int>(1);
        if (!client) {
            throw std::runtime_error("Usage: coophandmg <client id> [1|0]");
        }
        bool on = args.size() < 3 || args.get<int>(2).value_or(1) != 0;
        if (!_coop->handMiniGame(static_cast<uint32_t>(*client), on)) {
            throw std::runtime_error("no minigame running, or no such player");
        }
        _console.printLine(std::string("coop minigame ") + (on ? "handed to " : "taken back from ") + std::to_string(*client));
    });
    _console.registerCommand("coopmgquit", "co-op client: let go of the minigame this player drives (the host plays it out)", [this](const ConsoleArgs &) {
        if (!_coop || !_coop->clientQuitMiniGame()) {
            throw std::runtime_error("not driving a minigame");
        }
        _console.printLine("coop minigame quit");
    });
    // Free Mode
    // Self-directed creation (fork addition): what a new guest character of a class may choose.
    // The same shape as cooplevelupoptions; coopnewguest takes a choice made from it.
    _console.registerCommand("coopguestoptions", "co-op Free Mode client: what a new guest character of a class slot may choose, as one line of JSON: coopguestoptions [class slot 0-5]", [=](const ConsoleArgs &args) {
        clientSession();
        int slot = args.size() > 1 ? args.get<int>(1).value_or(2) : 2;
        if (!_charGen) {
            _charGen = tryLoadGUI<CharacterGeneration>();
        }
        if (!_charGen) {
            throw std::runtime_error("Character generation GUI is unavailable");
        }
        auto character = _charGen->quickCharacterForAutomation(slot);
        if (!character) {
            throw std::runtime_error("no class slot " + std::to_string(slot));
        }
        std::shared_ptr<CreatureClass> clazz;
        try {
            clazz = _services.game.classes.get(character->attributes.getEffectiveClass());
        } catch (const std::exception &) {
            clazz.reset();
        }
        if (!clazz) {
            throw std::runtime_error("the character's class did not load");
        }
        _console.printLine(coopLevelUpOptionsJson(coopCreationOptions(_services.game.feats, *clazz, character->attributes)));
    });
    _console.registerCommand("coopnewguest", "co-op Free Mode client: make the guest character with quick character generation: coopnewguest [class slot 0-5] [name] [choice, as cooplevelupchoose takes it] [alignment 0-100]", [=](const ConsoleArgs &args) {
        auto &session = clientSession();
        if (!session.clientNeedsGuest()) {
            throw std::runtime_error("no guest character is needed");
        }
        int slot = args.size() > 1 ? args.get<int>(1).value_or(2) : 2;
        std::string name = args.size() > 2 ? std::string(*args[2]) : std::string();
        if (!_charGen) {
            _charGen = tryLoadGUI<CharacterGeneration>();
        }
        if (!_charGen) {
            throw std::runtime_error("Character generation GUI is unavailable");
        }
        if (args.size() > 3) {
            // A chosen set of skills and first feat, held to the creation screens' rules (fork addition).
            CoopLevelUpChoice choice;
            if (!decodeCoopLevelUp(std::string(*args[3]), choice)) {
                throw std::runtime_error("that is not a creation choice");
            }
            auto character = _charGen->quickCharacterForAutomation(slot);
            if (!character) {
                throw std::runtime_error("no class slot " + std::to_string(slot));
            }
            std::shared_ptr<CreatureClass> clazz;
            try {
                clazz = _services.game.classes.get(character->attributes.getEffectiveClass());
            } catch (const std::exception &) {
                clazz.reset();
            }
            if (!clazz) {
                throw std::runtime_error("the character's class did not load");
            }
            CreatureAttributes attributes(character->attributes);
            auto why = applyCoopCreationChoice(_services.game.feats, *clazz, choice, attributes);
            if (!why.empty()) {
                throw std::runtime_error(why);
            }
            // Where the new character starts between dark (0) and light (100); the game's own 50 when not given.
            int goodEvil = args.size() > 4 ? args.get<int>(4).value_or(-1) : -1;
            if (args.size() > 4 && (goodEvil < 0 || goodEvil > 100)) {
                throw std::runtime_error("alignment is a whole number from 0 to 100");
            }
            _charGen->finishQuickForAutomation(slot, name, &attributes, goodEvil);
        } else {
            _charGen->finishQuickForAutomation(slot, name);
        }
        _console.printLine("coop guest " + session.guestPath().string());
    });
    auto storeItem = [this](bool buying, const std::string &which) -> std::shared_ptr<Item> {
        auto items = buying ? _storeSession.stock() : _storeSession.sellable();
        for (const auto &item : items) {
            if (item && (boost::iequals(item->blueprintResRef(), which) || boost::iequals(item->tag(), which))) {
                return item;
            }
        }
        return nullptr;
    };
    _console.registerCommand("coopbuy", "co-op client: buy from the open store as its Buy button does: coopbuy <template|tag>", [=](const ConsoleArgs &args) {
        if (args.size() != 2) {
            throw std::runtime_error("Usage: coopbuy <item>");
        }
        clientSession();
        auto item = storeItem(true, std::string(*args[1]));
        if (!item) {
            throw std::runtime_error("the store has no " + std::string(*args[1]));
        }
        auto result = _storeSession.buy(item);
        _console.printLine(std::string("coop buy ") + StoreSession::describe(result));
    });
    _console.registerCommand("coopsell", "co-op client: sell to the open store as its Sell button does: coopsell <template|tag>", [=](const ConsoleArgs &args) {
        if (args.size() != 2) {
            throw std::runtime_error("Usage: coopsell <item>");
        }
        clientSession();
        auto item = storeItem(false, std::string(*args[1]));
        if (!item) {
            throw std::runtime_error("nothing to sell called " + std::string(*args[1]));
        }
        auto result = _storeSession.sell(item);
        _console.printLine(std::string("coop sell ") + StoreSession::describe(result));
    });
    _console.registerCommand("coopstore", "co-op client: read-only JSON of the open store's credits, localized stock and sellable bag", [=](const ConsoleArgs &) {
        namespace json = boost::json;
        auto &session = clientSession();
        json::object root;
        bool open = session.clientStoreOpen();
        root["open"] = open;
        root["credits"] = open ? session.storeView().credits : 0;
        auto describeStoreItem = [this](const Item &item, int price) {
            json::object entry;
            entry["tpl"] = item.blueprintResRef();
            entry["tag"] = item.tag();
            entry["name"] = item.localizedName();
            entry["description"] = coopCutText(item.descIdentified().empty() ? item.description() : item.descIdentified(), 200);
            entry["price"] = price;
            entry["stack"] = item.stackSize();
            if (auto type = item.activateSpell()) {
                if (auto spell = _services.game.spells.get(*type)) {
                    entry["use"] = spell->hostile ? "attack" : (spell->itemTargeting ? "guard" : "heal");
                }
            }
            return entry;
        };
        json::array stock;
        json::array sellable;
        if (open) {
            for (const auto &item : _storeSession.stock()) {
                if (item && stock.size() < 60) {
                    stock.push_back(describeStoreItem(*item, _storeSession.buyPrice(*item)));
                }
            }
            for (const auto &item : _storeSession.sellable()) {
                if (!item || sellable.size() >= 60) {
                    continue;
                }
                if (session.freeMode() && !session.clientHostItemId(item->id())) {
                    continue;
                }
                sellable.push_back(describeStoreItem(*item, _storeSession.sellPrice(*item)));
            }
        }
        root["stock"] = std::move(stock);
        root["sellable"] = std::move(sellable);
        _console.printLine(json::serialize(root));
    });
    _console.registerCommand("coopbench", "co-op client: drive the workbench or lab screen as its buttons do: coopbench [state|item <template>|slot <n>|install <part template>|remove <slot>|assemble|craft <template>|break <template>|close|send remove|upgrade <item> <n>]", [=](const ConsoleArgs &args) {
        auto &session = clientSession();
        auto &screen = session.benchScreen();
        std::string verb = args.size() > 1 ? boost::to_lower_copy(std::string(*args[1])) : std::string("state");
        std::string what = args.size() > 2 ? std::string(*args[2]) : std::string();
        UpgradeGUI *gui = _screen == Screen::Upgrade ? _upgrade.get() : nullptr;
        if (verb == "state") {
            boost::json::object root;
            root["screen"] = gui && gui->guest();
            root["open"] = screen.open();
            root["kind"] = screen.lab() ? "lab" : "workbench";
            root["page"] = gui ? static_cast<int>(gui->page()) : -1;
            root["rejection"] = screen.rejection();
            boost::json::array items;
            for (const auto &entry : screen.view().items) {
                boost::json::array slots;
                for (const auto &slot : entry.slots) {
                    slots.push_back(boost::json::value(slot.installedRow));
                }
                items.push_back(boost::json::object {{"id", entry.id}, {"resref", entry.resref}, {"upgrades", entry.upgrades},
                                              {"local", screen.localId(entry.id)}, {"slots", std::move(slots)}});
            }
            root["items"] = std::move(items);
            boost::json::array parts;
            for (const auto &entry : screen.view().parts) {
                parts.push_back(boost::json::value(entry.resref + "@" + std::to_string(entry.id)));
            }
            root["parts"] = std::move(parts);
            root["recipes"] = screen.recipes().size();
            root["breakdown"] = screen.breakdowns().size();
            if (gui && gui->bench().isEditing()) {
                boost::json::array staged;
                for (const auto &slot : gui->bench().slots()) {
                    staged.push_back(boost::json::value(slot.installedRow));
                }
                root["staged"] = std::move(staged);
            }
            _console.printLine(boost::json::serialize(root));
            return;
        }
        if (verb == "send") {
            // Test seam: a request as a stale screen would send it: send remove <item> <slot> | send upgrade <item> <part>.
            auto item = args.get<uint32_t>(3).value_or(0);
            auto value = args.get<int>(4).value_or(-1);
            bool sent = what == "remove"    ? session.clientBenchRemove(item, value)
                        : what == "upgrade" ? session.clientBenchUpgrade(item, static_cast<uint32_t>(std::max(0, value)))
                                            : false;
            _console.printLine(std::string("coop bench send ") + (sent ? "sent" : "refused"));
            return;
        }
        if (!gui || !gui->guest()) {
            throw std::runtime_error("no guest bench screen is open");
        }
        auto byTemplate = [](const std::vector<std::shared_ptr<Item>> &items, const std::string &which) -> std::shared_ptr<Item> {
            for (const auto &item : items) {
                if (item && (boost::iequals(item->blueprintResRef(), which) || boost::iequals(item->tag(), which))) {
                    return item;
                }
            }
            return nullptr;
        };
        if (verb == "item") {
            auto item = byTemplate(gui->bench().partyItems(UpgradeCategory::None), what);
            if (!item) {
                throw std::runtime_error("the bench has no " + what);
            }
            gui->openItem(item);
            _console.printLine("coop bench item " + what);
        } else if (verb == "install" || verb == "remove") {
            if (gui->page() != UpgradeGUI::Page::Slots) {
                throw std::runtime_error("no item is open on the bench");
            }
            bool done = false;
            if (verb == "install") {
                // As double-clicking the part in the first slot that lists it.
                for (int i = 0; i < static_cast<int>(gui->bench().slots().size()) && !done; ++i) {
                    if (auto part = byTemplate(gui->bench().candidates(i), what)) {
                        gui->slotsPanel().selectSlot(i);
                        done = gui->bench().install(i, part);
                    }
                }
            } else {
                auto slot = args.get<int>(2).value_or(-1);
                gui->slotsPanel().selectSlot(std::max(0, slot));
                done = gui->bench().remove(slot);
            }
            gui->slotsPanel().refresh();
            _console.printLine(std::string("coop bench ") + verb + (done ? " staged" : " refused"));
        } else if (verb == "slot") {
            // A slot button on the slots page.
            if (gui->page() != UpgradeGUI::Page::Slots) {
                throw std::runtime_error("no item is open on the bench");
            }
            gui->slotsPanel().selectSlot(std::max(0, args.get<int>(2).value_or(0)));
            _console.printLine("coop bench slot " + std::to_string(gui->slotsPanel().selectedSlot()));
        } else if (verb == "assemble") {
            if (gui->page() != UpgradeGUI::Page::Slots) {
                throw std::runtime_error("no item is open on the bench");
            }
            bool sent = gui->assemble();
            _console.printLine(std::string("coop bench assemble ") + (sent ? "sent" : "nothing"));
        } else if (verb == "craft" || verb == "break") {
            auto mode = verb == "craft" ? CraftingPanel::Mode::Create : CraftingPanel::Mode::BreakDown;
            if (gui->page() != UpgradeGUI::Page::Crafting || gui->craftingPanel().mode() != mode) {
                gui->openCrafting(mode);
            }
            int row = gui->craftingPanel().rowOf(what);
            if (row < 0) {
                throw std::runtime_error("the bench lists no " + what);
            }
            bool sent = gui->craftingPanel().activate(row);
            _console.printLine(std::string("coop bench ") + verb + (sent ? " sent" : " refused"));
        } else if (verb == "close") {
            gui->close();
            _console.printLine("coop bench closed");
        } else {
            throw std::runtime_error("Usage: coopbench [state|item|install|remove|assemble|craft|break|close]");
        }
    });
    _console.registerCommand("coopoffer", "co-op Free Mode client: answer the store or minigame prompt: coopoffer [1|0]", [=](const ConsoleArgs &args) {
        bool yes = args.size() < 2 || args.get<int>(1).value_or(1) != 0;
        if (!clientSession().clientAnswerOffer(yes)) {
            throw std::runtime_error("no prompt is open");
        }
        _console.printLine(std::string("coop offer ") + (yes ? "yes" : "no"));
    });
    _console.registerCommand("coopprompts", "co-op: show prompts in a headless run (screenshots): coopprompts [1|0]", [this](const ConsoleArgs &args) {
        if (!_coop) {
            throw std::runtime_error("no co-op session");
        }
        _coop->setForcePrompts(args.size() < 2 || args.get<int>(1).value_or(1) != 0);
        _console.printLine("coop prompts set");
    });
    _console.registerCommand("coopguestscreen", "co-op Free Mode client: open character generation for the guest character", [=](const ConsoleArgs &) {
        clientSession().clientOpenGuestCreation();
        _console.printLine("coop guest creation open");
    });
    _console.registerCommand("coopcredits", "co-op Free Mode host test seam: set a guest's credits: coopcredits <client id> <amount>", [this](const ConsoleArgs &args) {
        auto id = args.get<int>(1);
        auto amount = args.get<int>(2);
        if (!_coop || !_coop->isHost() || !id || !amount) {
            throw std::runtime_error("Usage (host): coopcredits <client id> <amount>");
        }
        if (!_coop->setGuestCredits(static_cast<uint32_t>(*id), *amount)) {
            throw std::runtime_error("no guest for client " + std::to_string(*id));
        }
        _console.printLine("coop credits " + std::to_string(*amount));
    });
    _console.registerCommand("coopduel", "co-op Free Mode host: two creatures fight each other alone and neither can die: coopduel start <id> <id> | status | end [<id> <id>]", [this](const ConsoleArgs &args) {
        if (!_coop || !_coop->isHost() || !_coop->freeMode()) {
            throw std::runtime_error("coopduel: host, Free Mode only");
        }
        auto &reputes = _services.game.reputes;
        std::string verb = args[1] ? std::string(*args[1]) : std::string("status");
        auto pairOf = [&](int at) {
            auto first = args.get<uint32_t>(at);
            auto second = args.get<uint32_t>(at + 1);
            if (!first || !second || *first == *second) {
                throw std::runtime_error("Usage (host): coopduel start <id> <id> | status | end [<id> <id>]");
            }
            return std::minmax(*first, *second);
        };
        auto isStillInAnyDuel = [&](uint32_t id) {
            return std::any_of(_coopDuels.begin(), _coopDuels.end(), [id](const auto &kv) {
                return kv.first.first == id || kv.first.second == id;
            });
        };
        auto originalMinOneHP = [&](uint32_t id, bool currentVal) {
            for (const auto &[p, b] : _coopDuels) {
                if (p.first == id) {
                    return b.first;
                }
                if (p.second == id) {
                    return b.second;
                }
            }
            return currentVal;
        };
        auto finish = [&](std::pair<uint32_t, uint32_t> pair, std::pair<bool, bool> before) {
            reputes.setDuel(pair.first, pair.second, false);
            for (auto [id, minOne] : {std::make_pair(pair.first, before.first), std::make_pair(pair.second, before.second)}) {
                if (isStillInAnyDuel(id)) {
                    continue;
                }
                if (auto creature = getObjectById<Creature>(id)) {
                    creature->setMinOneHP(minOne);
                    creature->clearAllActions(true); // stop swinging at each other
                }
            }
        };
        if (verb == "start") {
            auto pair = pairOf(2);
            auto first = getObjectById<Creature>(pair.first);
            auto second = getObjectById<Creature>(pair.second);
            if (!first || !second || first->isDead() || second->isDead()) {
                throw std::runtime_error("coopduel: both must be living creatures");
            }
            if (!_coopDuels.count(pair)) {
                _coopDuels[pair] = {
                    originalMinOneHP(pair.first, first->isMinOneHP()),
                    originalMinOneHP(pair.second, second->isMinOneHP())};
            }
            first->setMinOneHP(true);
            second->setMinOneHP(true);
            reputes.setDuel(pair.first, pair.second, true);
            _console.printLine("{\"duel\":\"started\",\"a\":" + std::to_string(pair.first) + ",\"b\":" + std::to_string(pair.second) + "}");
            return;
        }
        if (verb == "end") {
            if (args.size() > 2) {
                auto pair = pairOf(2);
                auto found = _coopDuels.find(pair);
                if (found != _coopDuels.end()) {
                    auto before = found->second;
                    _coopDuels.erase(found);
                    finish(pair, before);
                }
            } else {
                auto saved = std::move(_coopDuels);
                _coopDuels.clear();
                for (const auto &[pair, before] : saved) {
                    finish(pair, before);
                }
                reputes.clearDuels();
            }
            _console.printLine("{\"duel\":\"ended\",\"left\":" + std::to_string(_coopDuels.size()) + "}");
            return;
        }
        if (verb != "status") {
            throw std::runtime_error("Usage (host): coopduel start <id> <id> | status | end [<id> <id>]");
        }
        // Who stands how, and who has yielded: at one hit point, the floor a duel keeps them on.
        std::string out = "{\"duels\":[";
        bool firstOut = true;
        for (const auto &[pair, before] : _coopDuels) {
            auto one = getObjectById<Creature>(pair.first);
            auto two = getObjectById<Creature>(pair.second);
            auto side = [](const std::shared_ptr<Creature> &c) {
                return c ? "{\"hp\":" + std::to_string(c->currentHitPoints()) + ",\"max\":" + std::to_string(c->maxHitPoints()) +
                               ",\"yielded\":" + (c->currentHitPoints() <= 1 ? "true" : "false") + "}"
                         : std::string("null");
            };
            out += std::string(firstOut ? "" : ",") + "{\"a\":" + std::to_string(pair.first) + ",\"b\":" + std::to_string(pair.second) +
                   ",\"first\":" + side(one) + ",\"second\":" + side(two) + "}";
            firstOut = false;
        }
        _console.printLine(out + "]}");
    });
    _console.registerCommand("coopresult", "co-op client: the host's answer to a command: coopresult <seq>", [=](const ConsoleArgs &args) {
        auto seq = args.get<uint32_t>(1);
        if (!seq) {
            throw std::runtime_error("Usage: coopresult <seq>");
        }
        auto *result = clientSession().commandResult(*seq);
        if (!result) {
            _console.printLine("{\"seq\":" + std::to_string(*seq) + ",\"pending\":true}");
            return;
        }
        _console.printLine("{\"seq\":" + std::to_string(result->seq) + ",\"accepted\":" + (result->accepted ? "true" : "false") +
                           ",\"reason\":\"" + net::commandRejectName(result->reason) + "\",\"hostTick\":" + std::to_string(result->hostTick) + "}");
    });
    _console.registerCommand("coopnetstat", "print co-op netcode telemetry JSON", [=](const ConsoleArgs &) {
        if (!_coop) {
            _console.printLine("{\"active\":false}");
            return;
        }
        _console.printLine(boost::json::serialize(_coop->statusJson()));
    });
    _console.registerCommand("coopsaberstat", "print creature saber animation & walkmesh wall-clearance JSON", [=](const ConsoleArgs &) {
        auto area = _module ? _module->area() : nullptr;
        if (!area) {
            throw std::runtime_error("coopsaberstat: no active area");
        }
        boost::json::array arr;
        for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
            auto *creature = dynamic_cast<Creature *>(obj.get());
            if (!creature || creature->isDead()) {
                continue;
            }
            std::string bladeAnim = "none";
            if (auto body = std::dynamic_pointer_cast<scene::ModelSceneNode>(creature->sceneNode())) {
                for (const char *hook : {"rhand", "lhand"}) {
                    if (auto *w = dynamic_cast<scene::ModelSceneNode *>(body->getAttachment(hook))) {
                        if (w->model().classification() == graphics::MdlClassification::lightsaber) {
                            bladeAnim = w->activeAnimationName();
                            break;
                        }
                    }
                }
            }
            boost::json::object item;
            item["id"] = creature->id();
            item["tag"] = creature->tag();
            item["name"] = creature->name();
            item["saber_powered"] = creature->areLightsabersPowered();
            item["in_combat"] = creature->isInCombat();
            item["stowed_right"] = creature->isRightSaberStowed();
            item["stowed_left"] = creature->isLeftSaberStowed();
            item["hip_offset_x"] = creature->saberHipOffsetX();
            item["blade_anim"] = bladeAnim;
            item["active_form"] = creature->activeForm();
            int activeBlades = creature->activeForceBladeCount();
            if (_coop && _coop->isClient()) {
                activeBlades = std::max(activeBlades, _coop->clientForceBladeCount(creature->id()));
            }
            item["active_blades"] = activeBlades;
            item["on_walkmesh"] = static_cast<bool>(area->walkablePointAt(creature->position()));
            item["wall_clearance"] = area->measureWallClearance(creature->position(), 2.0f, creature);
            item["x"] = creature->position().x;
            item["y"] = creature->position().y;
            item["z"] = creature->position().z;
            item["facing"] = creature->getFacing();
            arr.push_back(std::move(item));
        }
        auto &sceneGraph = _services.scene.graphs.get(kSceneMain);
        boost::json::object out;
        out["ok"] = true;
        out["saber_marks"] = static_cast<uint64_t>(sceneGraph.saberScorchCount());
        out["transient_lights"] = static_cast<uint64_t>(sceneGraph.transientPointLightCount());
        out["clash_count"] = totalSaberClashCount();
        out["ricochet_count"] = totalBoltRicochetCount();
        out["redirect_count"] = totalRedirectShotCount();
        out["wall_slam_count"] = totalWallSlamCount();
        out["creatures"] = std::move(arr);
        _console.printLine(boost::json::serialize(out));
    });
    _console.registerCommand("specieslist", "list playable Tier 1, Tier 2 and Tier 3 species JSON", [=](const ConsoleArgs &) {
        boost::json::array arr;
        for (const auto &spec : allPlayableSpecies()) {
            boost::json::object item;
            item["id"] = spec.id;
            item["name"] = spec.displayName;
            item["tier"] = static_cast<int>(spec.tier);
            item["dark_mode"] = static_cast<int>(spec.darkSideMode);
            item["supports_female"] = spec.supportsFemale;
            item["non_force_only"] = spec.nonForceOnly;
            boost::json::array pals;
            for (const auto &p : spec.palettes) {
                pals.push_back(boost::json::value(p.id));
            }
            item["palettes"] = std::move(pals);
            arr.push_back(std::move(item));
        }
        boost::json::object out;
        out["ok"] = true;
        out["species"] = std::move(arr);
        _console.printLine(boost::json::serialize(out));
    });
    _console.registerCommand("setspecies", "set playable species & skin variant: setspecies <speciesId> [skinVariant] [accentVariant] [headResRef|-] [@id|tag]", [=](const ConsoleArgs &args) {
        if (args.size() < 2) {
            throw std::runtime_error("Usage: setspecies <speciesId> [skinVariant] [accentVariant] [headResRef|-] [@id|tag]");
        }
        std::string sid = boost::to_lower_copy(std::string(*args[1]));
        const SpeciesSpec *spec = findPlayableSpecies(sid);
        if (!spec) {
            throw std::runtime_error("unknown species: " + sid);
        }
        SpeciesLook look;
        look.speciesId = spec->id;
        if (args.size() >= 3) {
            auto sv = args.get<int>(2);
            if (!sv || *sv < 0 || *sv > 255) {
                throw std::runtime_error("skinVariant must be 0..255");
            }
            look.skinVariant = static_cast<uint8_t>(*sv);
        }
        if (args.size() >= 4) {
            auto av = args.get<int>(3);
            if (!av || *av < 0 || *av > 255) {
                throw std::runtime_error("accentVariant must be 0..255");
            }
            look.accentVariant = static_cast<uint8_t>(*av);
        }
        if (args.size() >= 5 && std::string(*args[4]) != "-") {
            look.headResRef = boost::to_lower_copy(std::string(*args[4]));
        }
        std::shared_ptr<Creature> actor = _party.getLeader() ? _party.getLeader() : _party.player();
        if (args.size() >= 6) {
            std::string targetArg = std::string(*args[5]);
            if (targetArg.size() > 1 && targetArg[0] == '@') {
                uint32_t oid = static_cast<uint32_t>(std::stoul(targetArg.substr(1)));
                actor = std::dynamic_pointer_cast<Creature>(getObjectById(oid));
            } else if (_module && _module->area()) {
                actor = std::dynamic_pointer_cast<Creature>(_module->area()->getObjectByTag(targetArg));
            }
        }
        if (!actor) {
            throw std::runtime_error("setspecies: target creature not found");
        }
        actor->setSpeciesLook(look);
        boost::json::object out;
        out["ok"] = true;
        out["id"] = actor->id();
        out["tag"] = actor->tag();
        out["species"] = spec->id;
        out["tier"] = static_cast<int>(spec->tier);
        out["dark_side_mode"] = static_cast<int>(spec->darkSideMode);
        out["skin_variant"] = look.skinVariant;
        out["dark_side_stage"] = actor->darkSideStage();
        out["light_side_stage"] = actor->lightSideStage();
        out["good_evil"] = actor->goodEvil();
        _console.printLine(boost::json::serialize(out));
    });
    _console.registerCommand("quickwheel", "manage 8-slot Quick-Pin Radial Wheel: quickwheel <open|close|select <0..7>|pin <0..7> <resref>|unpin <0..7>|use <0..7>|status>", [=](const ConsoleArgs &args) {
        auto leader = _party.getLeader();
        std::string verb = args.size() >= 2 ? boost::to_lower_copy(std::string(*args[1])) : "status";
        ensureQuickWheelLoaded();
        std::string charName = (leader && !leader->name().empty()) ? leader->name() : "default";
        bool activated = false;
        if (verb == "open") {
            openQuickWheel();
        } else if (verb == "close") {
            closeQuickWheel(false);
        } else if (verb == "select") {
            auto idx = args.get<int>(2);
            if (!idx || *idx < 0 || *idx >= static_cast<int>(kQuickWheelSlots)) {
                throw std::runtime_error("Usage: quickwheel select <0..7>");
            }
            if (!_quickWheel.isOpen()) {
                openQuickWheel();
            }
            _quickWheel.setSelectedSlot(*idx);
        } else if (verb == "pin") {
            auto idx = args.get<int>(2);
            if (!idx || *idx < 0 || *idx >= static_cast<int>(kQuickWheelSlots) || args.size() < 4) {
                throw std::runtime_error("Usage: quickwheel pin <0..7> <resref>");
            }
            _quickWheel.pinSlot(static_cast<size_t>(*idx), std::string(*args[3]));
            _quickWheel.saveForCharacter(_userSettings, charName);
            _userSettings.save();
        } else if (verb == "unpin") {
            auto idx = args.get<int>(2);
            if (!idx || *idx < 0 || *idx >= static_cast<int>(kQuickWheelSlots)) {
                throw std::runtime_error("Usage: quickwheel unpin <0..7>");
            }
            _quickWheel.unpinSlot(static_cast<size_t>(*idx));
            _quickWheel.saveForCharacter(_userSettings, charName);
            _userSettings.save();
        } else if (verb == "use") {
            auto idx = args.get<int>(2);
            if (!idx || *idx < 0 || *idx >= static_cast<int>(kQuickWheelSlots)) {
                throw std::runtime_error("Usage: quickwheel use <0..7>");
            }
            if (_quickWheel.isOpen()) {
                _quickWheel.close();
            }
            activated = activateQuickWheelSlot(*idx);
        } else if (verb != "status") {
            throw std::runtime_error("Usage: quickwheel <open|close|select <0..7>|pin <0..7> <resref>|unpin <0..7>|use <0..7>|status>");
        }

        boost::json::array slotsJson;
        if (leader) {
            auto resolved = _quickWheel.resolve(*this, *leader);
            for (size_t i = 0; i < kQuickWheelSlots; ++i) {
                boost::json::object s;
                s["index"] = static_cast<int>(i);
                s["resref"] = resolved[i].resref;
                s["label"] = resolved[i].label;
                s["stack"] = resolved[i].stackCount;
                s["available"] = resolved[i].available;
                s["hostile"] = resolved[i].hostile;
                s["category"] = static_cast<int>(resolved[i].category);
                slotsJson.push_back(std::move(s));
            }
        }
        boost::json::object out;
        out["ok"] = true;
        out["activated"] = activated;
        out["open"] = _quickWheel.isOpen();
        out["selected"] = _quickWheel.selectedSlot();
        out["loaded_character"] = _quickWheel.loadedCharacter();
        out["slots"] = std::move(slotsJson);
        _console.printLine(boost::json::serialize(out));
    });
    _console.registerCommand("cooprevive", "trigger/cancel/inspect co-op ally revive: cooprevive <start <host_id|tag>|cancel|status>", [=](const ConsoleArgs &args) {
        std::string verb = args.size() >= 2 ? boost::to_lower_copy(std::string(*args[1])) : "status";
        boost::json::object out;
        out["ok"] = true;
        if (verb == "start") {
            if (!_coop) {
                throw std::runtime_error("cooprevive: no co-op session");
            }
            uint32_t targetId = 0;
            if (args.size() >= 3) {
                if (_coop->isClient()) {
                    targetId = _coop->resolveHostId(std::string(*args[2]));
                } else if (auto obj = findConsoleObject(std::string_view(*args[2]))) {
                    targetId = obj->id();
                }
            }
            if (targetId == 0) {
                if (auto nearby = findNearbyDownedAlly(CoopReviveManager::kMaxDistance)) {
                    targetId = _coop->isClient() ? _coop->resolveHostEntityId(nearby->id()) : nearby->id();
                }
            }
            if (_coop->isClient()) {
                bool sent = (targetId != 0) && _coop->clientRequestRevive(targetId, true);
                if (sent) {
                    _reviveHoldActive = true;
                }
                out["ok"] = sent;
                out["reason"] = sent ? "sent" : "no_target";
                out["target_host_id"] = targetId;
            } else {
                auto leader = _party.getLeader();
                auto targetObj = targetId ? getObjectById<Creature>(targetId) : nullptr;
                if (!leader || !targetObj) {
                    out["ok"] = false;
                    out["reason"] = "TargetInvalid";
                } else {
                    auto reject = _coop->hostStartRevive(*leader, *targetObj);
                    if (reject == net::CommandReject::None) {
                        _reviveHoldActive = true;
                    }
                    out["ok"] = (reject == net::CommandReject::None);
                    out["reason"] = net::commandRejectName(reject);
                    out["target_id"] = targetId;
                }
            }
        } else if (verb == "cancel") {
            cancelHoldRevive();
            out["cancelled"] = true;
        } else if (verb != "status") {
            throw std::runtime_error("Usage: cooprevive <start <host_id|tag>|cancel|status>");
        }
        boost::json::array chans;
        if (_coop) {
            for (const auto &ch : _coop->activeReviveChannels()) {
                boost::json::object c;
                c["rescuer_id"] = ch.rescuerHostId;
                c["target_id"] = ch.targetHostId;
                c["progress"] = ch.progress;
                chans.push_back(std::move(c));
            }
        }
        out["hold_active"] = _reviveHoldActive;
        out["active_revives"] = std::move(chans);
        _console.printLine(boost::json::serialize(out));
    });
    _console.registerCommand("cooprevivestat", "print Wave 3 form, quick-wheel & revive diagnostics JSON", [=](const ConsoleArgs &) {
        auto leader = _party.getLeader();
        boost::json::object out;
        out["ok"] = true;
        int af = leader ? leader->activeForm() : forms::kNoForm;
        out["active_form"] = af;
        out["form_name"] = af != forms::kNoForm ? forms::shortFormName(af) : "";
        out["wields_lightsaber"] = leader ? leader->wieldsLightsaber() : false;
        out["revive_hold_active"] = _reviveHoldActive;
        out["quick_wheel_open"] = _quickWheel.isOpen();
        out["quick_wheel_selected"] = _quickWheel.selectedSlot();
        boost::json::array chans;
        if (_coop) {
            for (const auto &ch : _coop->activeReviveChannels()) {
                boost::json::object c;
                c["rescuer_id"] = ch.rescuerHostId;
                c["target_id"] = ch.targetHostId;
                c["progress"] = ch.progress;
                chans.push_back(std::move(c));
            }
        }
        out["active_revives"] = std::move(chans);
        _console.printLine(boost::json::serialize(out));
    });
}

std::string coopBuildVersion(const std::filesystem::path &executable) {
    (void)executable;
    constexpr const char *kDefaultCoopBuildTag = "kotor-unscripted-2026.12-mp15";
    std::string cleanTag;
    if (const char *envTag = std::getenv("REONE_COOP_BUILD_ID")) {
        for (const unsigned char *p = reinterpret_cast<const unsigned char *>(envTag); *p && cleanTag.size() < 40; ++p) {
            if (*p >= 0x21 && *p <= 0x7e && *p != '/') {
                cleanTag.push_back(static_cast<char>(*p));
            }
        }
    }
    if (cleanTag.empty()) {
        cleanTag = kDefaultCoopBuildTag;
    }
    return "reone-coop/p" + std::to_string(static_cast<unsigned>(net::kProtocolVersion)) + "/" + cleanTag;
}

std::shared_ptr<CoopSession> startCoopSession(Game &game, const CoopLaunch &launch, std::string &error) {
    if (launch.role == CoopRole::None) {
        return nullptr;
    }
    if (launch.mode != "story" && launch.mode != "free" && !(launch.role == CoopRole::Client && launch.mode.empty())) {
        error = "--coop-mode must be story or free";
        return nullptr;
    }
    CoopConfig config;
    config.role = launch.role;
    config.mode = launch.mode;
    // Story Mode: the host plus two companions. Free Mode: up to 8 players.
    config.maxClients = launch.mode == "free" ? 7 : 2;
    if (launch.dedicated && launch.role == CoopRole::Host) {
        // No host player takes a seat: up to 16 guests on direct IP, 7 via join-code service.
        config.dedicated = true;
        config.maxClients = std::clamp(launch.maxPlayers, 1, launch.service.empty() ? kDedicatedMaxPlayers : 7);
    }
    config.password = launch.password;
    config.startZone = launch.startZone;
    config.playerName = launch.playerName.empty() ? std::string(launch.role == CoopRole::Host ? "Host" : "Player") : launch.playerName;
    config.preferredTag = launch.preferredTag;
    config.hostOnlyTransitions = launch.hostOnlyTransitions;
    // Party seats are a Free Mode host's: a Story Mode guest already plays a party member.
    config.partySeats = launch.mode == "free" && launch.role == CoopRole::Host ? clampPartySeats(launch.partySeats) : 0;
    config.guestBrain = launch.mode == "free" && launch.role == CoopRole::Host && launch.guestBrain;
    config.hostOnlyTrading = launch.hostOnlyTrading;
    config.hostOnlyScenes = launch.hostOnlyScenes;
    config.noPause = launch.noPause;
    config.noStory = launch.noStory;
    if (config.dedicated) {
        config.noPause = true;
        config.noStory = true;
    }
    config.pauseCooldown = launch.pauseCooldown;
    config.enemyScaling = launch.enemyScaling;
    config.build = coopBuildVersion(launch.executablePath);
    // Bring your own files: only fingerprints cross the wire.
    config.k1 = net::fingerprintInstall(launch.gamePath);
    if (!launch.k2Path.empty()) {
        config.k2 = net::fingerprintInstall(launch.k2Path);
    }
    info("Co-op: build " + config.build + "; K1 " + net::describeFingerprint(config.k1) +
         (config.k2.present ? "; K2 " + net::describeFingerprint(config.k2) : std::string()));

    if (launch.role == CoopRole::Client && !game.options().game.configurationPath.empty()) {
        config.rejoinStore = game.options().game.configurationPath.parent_path() / "coop_rejoin.json";
        config.sessionKey = !launch.code.empty() ? "code:" + launch.code : "addr:" + launch.address;
    }
    config.dialAddress = launch.address;
    config.rejoinTokenOverride = launch.rejoinTokenOverride;
    config.askToJoin = launch.askToJoin < 0 ? !game.options().graphics.headless : launch.askToJoin == 1;
    config.requireK2 = launch.requireK2;
    if (config.dedicated) {
        config.askToJoin = false; // nobody at the host to press Accept
    }

    net::OnlineConfig online;
    online.service = launch.service;
    online.relayOnly = launch.relayOnly;
    // The same way in again after a drop (reconnect): a code is resolved anew.
    CoopTransportFactory open;
    if (launch.role == CoopRole::Host) {
        open = [launch, online, max = config.maxClients](std::string &error) {
            return launch.service.empty() ? net::createHostTransport(launch.port, max, error)
                                          : net::createOnlineHostTransport(launch.port, max, online, error);
        };
    } else if (!launch.code.empty()) {
        if (launch.service.empty()) {
            error = "joining by code needs a join-code service (--coop-server)";
            return nullptr;
        }
        open = [code = launch.code, online](std::string &error) { return net::createCodeClientTransport(code, online, error); };
    } else {
        open = [address = launch.address](std::string &error) { return net::createClientTransport(address, error); };
    }
    auto transport = open(error);
    if (!transport) {
        return nullptr;
    }
    auto session = std::make_shared<CoopSession>(game, std::move(config), std::move(transport));
    if (launch.role == CoopRole::Client) {
        session->setReconnect(open);
    }
    game.setCoopSession(session);
    return session;
}

} // namespace game

} // namespace reone
