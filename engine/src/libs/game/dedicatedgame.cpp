/* Copyright (c) 2026 The reone project contributors */

#include "reone/game/dedicatedgame.h"

#include "reone/game/coopsession.h"
#include "reone/game/game.h"
#include "reone/game/object/module.h"
#include "reone/game/savedgame.h"
#include "reone/game/savegame.h"
#include "reone/system/loadtelemetry.h"
#include "reone/system/logutil.h"

#include <algorithm>
#include <boost/algorithm/string.hpp>
#include <cctype>

namespace reone {

namespace game {

bool DedicatedGameBackend::startHost(const DedicatedSettings &settings, std::string &error) {
    if (_game.coop()) {
        error = "a co-op session is already running";
        return false;
    }
    CoopLaunch launch = _game.coopDefaults();
    launch.role = CoopRole::Host;
    launch.mode = "free";
    launch.port = settings.port;
    launch.service = settings.server;
    launch.dedicated = true;
    launch.maxPlayers = settings.maxPlayers;
    launch.password = settings.password;
    launch.askToJoin = 0; // nobody at the host to press Accept
    if (launch.playerName.empty()) {
        launch.playerName = "Server";
    }
    return startCoopSession(_game, launch, error) != nullptr;
}

bool DedicatedGameBackend::saveExists(uint32_t slot) {
    for (const auto &save : _game.savedGames()) {
        if (save.slot == slot) {
            return true;
        }
    }
    return false;
}

bool DedicatedGameBackend::loadSave(uint32_t slot, std::string &error) {
    for (const auto &save : _game.savedGames()) {
        if (save.slot == slot) {
            if (!_game.loadGame(save.descriptor)) {
                error = "the save could not be restored (see the log)";
                return false;
            }
            return true;
        }
    }
    error = "no such save";
    return false;
}

bool DedicatedGameBackend::startNewGame(const std::string &module, std::string &error) {
    if (!module.empty()) {
        bool valid = module.size() <= 32 &&
                     std::all_of(module.begin(), module.end(), [](unsigned char c) {
                         return std::isalnum(c) || c == '_' || c == '-';
                     });
        if (!valid) {
            error = "invalid dedicated start module: " + module;
            loadtelemetry::emitFatal("load_module", module, error);
            return false;
        }
        std::string lowerModule = boost::to_lower_copy(module);
        const auto &installed = _game.moduleNames();
        if (!installed.empty() && installed.count(lowerModule) == 0) {
            error = "Module not found: " + module;
            loadtelemetry::emitFatal("load_module", module, error);
            return false;
        }
    }
    try {
        // The same quick start a harness uses: class slot 2, no character screens.
        std::string cmd = module.empty() ? std::string("newgame 2 Server") : ("newgame 2 Server --module " + module);
        if (!_runCommand(cmd)) {
            error = "the newgame command failed (see the log)";
            return false;
        }
    } catch (const std::exception &ex) {
        error = ex.what();
        return false;
    }
    _pendingWarp = module;
    return true;
}

bool DedicatedGameBackend::worldReady() {
    if (_game.saveEligibility(false) != SaveEligibilityReason::None || _game.currentScreen() != Game::Screen::InGame) {
        return false;
    }
    if (!_pendingWarp.empty()) {
        auto module = _pendingWarp;
        _pendingWarp.clear();
        if (boost::iequals(currentModule(), module)) {
            return true;
        }
        info("Dedicated host: warping to " + module);
        _runCommand("warp " + module);
        return false; // the warp loads over the next frames
    }
    return true;
}

SaveOutcome DedicatedGameBackend::requestSave(uint32_t slot, const std::string &name) {
    auto result = _game.requestManualSave(slot, name);
    switch (result.status) {
    case SaveStatus::Accepted:
        _saveId = result.requestId;
        _saveSlot = slot;
        return SaveOutcome::Accepted;
    case SaveStatus::Busy:
        return SaveOutcome::Busy;
    default:
        return SaveOutcome::NotAllowed;
    }
}

bool DedicatedGameBackend::saveBusy() {
    return _game.isSaveBusy();
}

bool DedicatedGameBackend::lastSaveSucceeded() {
    const auto &result = _game.lastSaveResult();
    return result && result->durable && _saveId != 0 &&
           result->requestId == _saveId && result->slot == _saveSlot &&
           (result->status == SaveStatus::DurableSuccess ||
            result->status == SaveStatus::DurableSuccessCleanupPending);
}

std::vector<DedicatedPlayer> DedicatedGameBackend::players() {
    std::vector<DedicatedPlayer> list;
    if (auto *coop = _game.coop()) {
        for (const auto &summary : coop->players()) {
            DedicatedPlayer player;
            player.id = summary.clientId;
            player.name = summary.name;
            player.companion = summary.companion;
            player.waiting = summary.waiting;
            list.push_back(std::move(player));
        }
    }
    return list;
}

bool DedicatedGameBackend::kick(uint32_t id) {
    auto *coop = _game.coop();
    return coop && coop->kick(id);
}

uint32_t DedicatedGameBackend::storyDriver() {
    auto *coop = _game.coop();
    return coop ? coop->storyDriver() : 0;
}

std::string DedicatedGameBackend::currentModule() {
    auto module = _game.module();
    return module ? module->name() : std::string();
}

void DedicatedGameBackend::stopHost() {
    _game.endCoopSession();
}

} // namespace game

} // namespace reone
