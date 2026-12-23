/* Copyright (c) 2026 The reone project contributors */

// Co-op N2 flows (design note coop_net): containers and loot, the area-exit
// ready check, pause, and enemy scaling. The host decides every one of them;
// a client only shows what the host sends and asks.

#include "reone/game/coopsession.h"
#include "reone/game/conditionfeedback.h"

#include <algorithm>
#include <cmath>
#include <utility>

#include <boost/algorithm/string.hpp>

#include "action/commonactions.h"
#include "reone/game/action/opendoor.h"
#include "reone/game/action/opencontainer.h"
#include "reone/game/coopreplication.h"
#include "reone/game/di/services.h"
#include "reone/game/game.h"
#include "reone/game/floatingtext.h"
#include "reone/game/modmenu.h"
#include "reone/game/outsidedialog.h"
#include "reone/game/gui/hud.h"
#include "reone/game/gui/confirmpopup.h"
#include "reone/game/gui/container.h"
#include "reone/game/location.h"
#include "reone/game/types.h"
#include "reone/scene/graph.h"
#include "reone/scene/graphs.h"
#include "reone/game/object/area.h"
#include "reone/game/object/creature.h"
#include "reone/game/object/door.h"
#include "reone/game/object/item.h"
#include "reone/game/object/module.h"
#include "reone/game/object/placeable.h"
#include "reone/game/object/trigger.h"
#include "reone/game/party.h"
#include "reone/game/reputes.h"
#include "reone/game/stealth.h"
#include "reone/resource/di/services.h"
#include "reone/resource/strings.h"
#include "reone/script/types.h"
#include "reone/system/logutil.h"

using namespace reone::net;

namespace reone {

namespace game {

namespace {

/** How near a creature must stay to a container it has open. */
constexpr float kContainerReach = 6.0f;

std::vector<ContainerItem> containerItems(const Object &container) {
    std::vector<ContainerItem> result;
    for (const auto &item : container.items()) {
        if (!item || !item->isDropable() || result.size() >= kMaxContainerItems) {
            continue;
        }
        ContainerItem entry;
        entry.id = item->id();
        entry.resref = boost::to_lower_copy(item->blueprintResRef());
        entry.tag = item->tag().substr(0, kMaxStringBytes);
        entry.stack = static_cast<uint16_t>(std::clamp(item->stackSize(), 1, 65535));
        if (entry.resref.empty() || entry.resref.size() > 16) {
            continue; // nothing a client could build from its own install
        }
        result.push_back(std::move(entry));
    }
    return result;
}

bool sameItems(const std::vector<ContainerItem> &a, const std::vector<ContainerItem> &b) {
    if (a.size() != b.size()) {
        return false;
    }
    for (size_t i = 0; i < a.size(); ++i) {
        if (a[i].id != b[i].id || a[i].stack != b[i].stack || a[i].resref != b[i].resref) {
            return false;
        }
    }
    return true;
}

bool isContainer(const Object &object) {
    if (auto placeable = dynamic_cast<const Placeable *>(&object)) {
        return placeable->hasInventory();
    }
    if (auto creature = dynamic_cast<const Creature *>(&object)) {
        return creature->isDead();
    }
    return false;
}

} // namespace

int CoopSession::hostPlayerCount() const {
    int players = 1;
    for (const auto &[connection, client] : _clients) {
        if (client.welcomed) {
            ++players;
        }
    }
    return players;
}

bool CoopSession::showsPrompts() const {
    // Headless harness runs answer prompts through the control channel,
    // unless a screenshot run asks to see them (coopprompts 1).
    return !_game._options.graphics.headless || _forcePrompts;
}

void CoopSession::bark(const std::string &text, float duration) {
    // The HUD owns the bubble; there is none before the first module loads.
    // Straight to it: a session notice is this player's own, never a bark
    // for the others.
    if (_game._hud) {
        _game._hud->barkBubble().setBarkText(text, duration);
    }
}

float CoopSession::hostNow() const {
    return static_cast<float>(_game.tickCount()) * _game.tickSeconds();
}

void CoopSession::hostNotice(HostClient &client, NoticeKind kind, const std::string &text) {
    Notice notice;
    notice.kind = kind;
    size_t cap = static_cast<uint8_t>(kind) >= static_cast<uint8_t>(NoticeKind::CreatureBark)
                     ? kMaxStructuredNoticeBytes
                     : kMaxStringBytes;
    notice.text = text.substr(0, cap);
    send(client.connection, encode(notice));
}

// Session commands: requests that are not orders for the creature

CommandReject CoopSession::hostSessionCommand(HostClient &client, const Command &command, bool &handled) {
    handled = true;
    if ((command.type == CommandType::Ready || command.type == CommandType::Pause) && !hostApproved(client)) {
        // A join still waiting for the host (or declined) has no say in the
        // session yet: no pausing everyone, no vote on the exit.
        return CommandReject::NoSlot;
    }
    switch (command.type) {
    case CommandType::Ready:
        if (!_ready.active()) {
            return CommandReject::NoReadyCheck;
        }
        if (command.param != 0 && command.param != 1) {
            return CommandReject::PointInvalid;
        }
        _ready.answer(client.clientId, command.param == 1);
        info("Co-op: " + client.name + " is " + (command.param == 1 ? "ready" : "not ready") + " for " + _ready.destination());
        return CommandReject::None;

    case CommandType::Pause:
        // World pause is permanently deleted for multiplayer; reject every pause command.
        (void)client;
        (void)command;
        return CommandReject::PauseDisabled;

    case CommandType::TakeItem: {
        if (!client.viewing || command.target != client.viewing) {
            return CommandReject::ContainerNotOpen;
        }
        auto container = _game.getObjectById(client.viewing);
        auto actor = hostControlledId(client) ? _game.getObjectById<Creature>(hostControlledId(client)) : nullptr;
        // Story Mode: loot goes to the shared inventory. Free Mode: a guest
        // keeps its own (plot items still to come: the host's, per design).
        std::shared_ptr<Object> player = freeMode() && actor && client.guestId == actor->id()
                                             ? std::static_pointer_cast<Object>(actor)
                                             : std::static_pointer_cast<Object>(_game.party().player());
        if (!container || !container->isRuntimeLive() || !player) {
            return CommandReject::TargetInvalid;
        }
        if (!actor || actor->isDead()) {
            return CommandReject::ActorUnavailable;
        }
        if (freeMode() && client.guestId == actor->id()) {
            return hostGuestTake(client, *container, *actor, command.param);
        }
        // The loot goes into the shared party inventory (design item 4). The
        // host owns the contents: whoever's request arrives first gets the
        // item, a later request for it finds it gone.
        std::vector<uint32_t> ids;
        if (command.param == 0) {
            for (const auto &item : containerItems(*container)) {
                ids.push_back(item.id);
            }
        } else {
            ids.push_back(static_cast<uint32_t>(command.param));
        }
        int taken = 0;
        auto creature = std::dynamic_pointer_cast<Creature>(container);
        auto placeable = std::dynamic_pointer_cast<Placeable>(container);
        for (uint32_t id : ids) {
            bool credits = false;
            if (auto item = _game.getObjectById<Item>(id)) {
                credits = item->isCredits();
            }
            if (!container->moveDropableItemTo(id, *player)) {
                continue;
            }
            ++taken;
            if (creature) {
                creature->signalInventoryDisturbed(InventoryDisturbType::Removed, actor->id(), credits ? script::kObjectInvalid : id);
            }
        }
        if (taken == 0) {
            return CommandReject::ItemUnavailable;
        }
        if (placeable) {
            placeable->runOnInvDisturbed(actor->id(), InventoryDisturbType::Removed, script::kObjectInvalid);
        }
        info("Co-op: " + client.name + " took " + std::to_string(taken) + " item(s) from " + container->tag());
        return CommandReject::None;
    }

    case CommandType::CloseContainer: {
        if (!client.viewing || command.target != client.viewing) {
            return CommandReject::ContainerNotOpen;
        }
        auto container = _game.getObjectById(client.viewing);
        if (auto placeable = std::dynamic_pointer_cast<Placeable>(container)) {
            if (uint32_t actor = hostControlledId(client)) {
                placeable->signalClosed(actor);
            }
        }
        client.viewing = 0;
        client.viewSent.clear();
        return CommandReject::None;
    }

    case CommandType::PickSlot: {
        if (freeMode()) {
            return CommandReject::NotSupported;
        }
        // Pick again (design, "Lost companion"): a free companion by tag.
        auto &party = _game.party();
        for (const auto &member : party.members()) {
            if (member.npc == kNpcPlayer || !member.creature || !boost::iequals(member.creature->tag(), command.item)) {
                continue;
            }
            if (isPlayerControlled(member.creature->id()) || isReservedForOther(member.creature->tag(), client)) {
                return CommandReject::TargetInvalid;
            }
            client.preferredTag = member.creature->tag();
            client.slot = SlotAssign();
            client.slot.status = SlotStatus::Released;
            client.slotRequested = true;
            hostUpdateSlots();
            return CommandReject::None;
        }
        return CommandReject::TargetInvalid;
    }

    default:
        handled = false;
        return CommandReject::None;
    }
}

void CoopSession::hostCarryOutUse(HostClient &client, const Command &command, const CoopCommandTargets &targets) {
    auto &actor = targets.actor;
    auto &target = targets.target;
    if (!actor || !target) {
        return;
    }
    switch (targets.use) {
    case CoopUse::Container: {
        // Walk there as a click does; on arrival this client opens its own
        // container screen. The host's screen stays as it is.
        actor->clearAllActions();
        auto action = _game.newAction<OpenContainerAction>(target);
        uint32_t clientId = client.clientId;
        uint32_t actorId = actor->id();
        action->setOnReached([this, clientId, actorId](const std::shared_ptr<Object> &container) {
            hostOpenContainer(clientId, container, actorId);
        });
        actor->addAction(std::move(action));
        break;
    }
    case CoopUse::Placeable:
        hostUsePlaceable(client, actor, target);
        break;
    case CoopUse::Bench:
        hostUseBench(client, actor, target);
        break;
    case CoopUse::Transition: {
        auto door = std::dynamic_pointer_cast<Door>(target);
        if (!door) {
            break;
        }
        if (auto module = _game.module(); module && module->area() && module->area()->refuseTransitionWhilePartyIsDown(*actor)) {
            break;
        }
        // The host's own click path: walk to the exit, then use it. On
        // arrival a shut, locked door runs its fail-to-open; otherwise this
        // client's ready check starts.
        uint32_t clientId = client.clientId;
        auto arrive = [this, clientId](const std::shared_ptr<Door> &door, Creature &creature) {
            if (!door->isRuntimeLive() || !door->isAreaExit()) {
                return;
            }
            if (auto module = _game.module(); module && module->area() && module->area()->refuseTransitionWhilePartyIsDown(creature)) {
                return;
            }
            bool shut = !door->isOpen() || door->isOpening();
            if (shut && door->isLocked()) {
                tryUnlockDoorWithKey(_game, *door, creature, _game.party());
            }
            if (shut && door->isLocked()) {
                door->onFailToOpen(creature);
                return;
            }
            if (isSandboxHost()) {
                interceptTransition(door->linkedToModule(), door->linkedTo(), 0, creature.id());
                return;
            }
            PendingExit exit;
            exit.module = door->linkedToModule();
            exit.entry = door->linkedTo();
            hostStartReadyCheck(clientId, exit);
        };
        if (_game.instantDoorTransitions()) {
            arrive(door, *actor);
            break;
        }
        actor->clearAllActions();
        auto action = _game.newAction<OpenDoorAction>(door);
        action->setUserAction(true);
        action->setUseTransition(true);
        action->setOnArrival(std::move(arrive));
        actor->addAction(std::move(action));
        break;
    }
    default:
        break;
    }
}

// Containers (design items 14-15)

void CoopSession::hostOpenContainer(uint32_t clientId, const std::shared_ptr<Object> &container, uint32_t actor) {
    auto it = std::find_if(_clients.begin(), _clients.end(), [clientId](const auto &entry) {
        return entry.second.clientId == clientId;
    });
    if (it == _clients.end() || !container || !container->isRuntimeLive()) {
        return;
    }
    auto &client = it->second;
    if (auto placeable = std::dynamic_pointer_cast<Placeable>(container)) {
        // What the container screen does on the host: OnOpen generates loot.
        placeable->openContainer(actor);
    }
    client.viewing = container->id();
    client.viewSent.clear();
    hostSendContainer(client, true);
    info("Co-op: client " + std::to_string(clientId) + " opened " + container->tag());
}

void CoopSession::hostSendContainer(HostClient &client, bool open) {
    ContainerView view;
    view.container = client.viewing;
    view.open = open;
    if (open) {
        if (auto container = _game.getObjectById(client.viewing)) {
            view.items = hostContainerView(client, *container);
        }
        client.viewSent = view.items;
    }
    if (view.container) {
        send(client.connection, encode(view));
    }
    if (!open) {
        client.viewing = 0;
        client.viewSent.clear();
    }
}

void CoopSession::hostUpdateContainers() {
    for (auto &[connection, client] : _clients) {
        if (!client.viewing) {
            continue;
        }
        auto container = _game.getObjectById(client.viewing);
        auto actor = hostControlledId(client) ? _game.getObjectById<Creature>(hostControlledId(client)) : nullptr;
        auto module = _game.module();
        bool gone = !container || !container->isRuntimeLive() || !isContainer(*container) || !actor || actor->isDead() ||
                    !module || !module->area() || glm::distance(glm::vec2(actor->position()), glm::vec2(container->position())) > kContainerReach;
        if (gone) {
            // The body decayed, the creature was moved off by a scene, or the
            // companion is no longer this client's: close its screen.
            hostSendContainer(client, false);
            continue;
        }
        // Live: an item another player took disappears from every list.
        if (!sameItems(hostContainerView(client, *container), client.viewSent)) {
            hostSendContainer(client, true);
        }
    }
}

// Free Mode loot: every guest loots its own copy of a container (design,
// "Containers and bodies are instanced per player"). Plot items are real and
// shared, and always go to the host (story scripts check the PC's
// inventory). The host's own looting takes the real contents.

namespace {

constexpr uint32_t kVirtualLoot = 0x40000000;

} // namespace

void CoopSession::onContainerOpened(const Object &container) {
    if (isHost() && freeMode()) {
        hostCaptureLoot(container);
    }
}

std::string CoopSession::lootKey(const Object &container) const {
    auto module = _game.module();
    if (!module || !module->area()) {
        return CoopLootLedger::key(container.tag(), container.position());
    }
    return coopLootKey(*module->area(), container);
}

std::string CoopSession::lootModule() const {
    auto module = _game.module();
    return module ? boost::to_lower_copy(module->name()) : std::string();
}

void CoopSession::hostCaptureLoot(const Object &container) {
    if (_lootBaseline.count(container.id())) {
        return;
    }
    auto &entries = _lootBaseline[container.id()];
    auto module = lootModule();
    auto key = lootKey(container);
    if (auto saved = _lootLedger.find(module, key)) {
        // A revisit: the copy taken on the first opening, with the shared
        // plot items pointed at this visit's objects.
        std::set<uint32_t> used;
        for (const auto &stored : saved->baseline) {
            LootEntry entry;
            entry.resref = stored.resref;
            entry.tag = stored.tag;
            entry.stack = stored.stack;
            entry.plot = stored.plot;
            entry.credits = stored.credits;
            if (entry.plot) {
                for (const auto &item : container.items()) {
                    if (item && !used.count(item->id()) && boost::to_lower_copy(item->blueprintResRef()) == entry.resref) {
                        entry.item = item->id();
                        used.insert(entry.item);
                        break;
                    }
                }
            }
            entries.push_back(std::move(entry));
        }
        return;
    }
    for (const auto &item : container.items()) {
        if (!item || !item->isDropable()) {
            continue;
        }
        LootEntry entry;
        entry.item = item->id();
        entry.resref = boost::to_lower_copy(item->blueprintResRef());
        entry.tag = item->tag().substr(0, kMaxStringBytes);
        entry.stack = static_cast<uint16_t>(std::clamp(item->stackSize(), 1, 65535));
        entry.plot = item->plotFlag();
        entry.credits = item->isCredits();
        entries.push_back(std::move(entry));
    }
    std::vector<CoopLootLedger::Entry> lite;
    for (const auto &entry : entries) {
        lite.push_back({entry.resref, entry.tag, entry.stack, entry.plot, entry.credits});
    }
    _lootLedger.capture(module, key, lite);
}

std::vector<std::string> CoopSession::hostClearGuestLoot(const Object &container, const std::string &guest) {
    std::vector<std::string> cleared;
    if (!isHost() || !freeMode()) {
        return cleared;
    }
    hostCaptureLoot(container);
    const auto &entries = _lootBaseline[container.id()];
    const auto module = lootModule();
    const auto key = lootKey(container);
    auto clear = [&](const std::string &name) {
        if (std::find(cleared.begin(), cleared.end(), name) != cleared.end()) {
            return;
        }
        for (size_t i = 0; i < entries.size(); ++i) {
            _lootLedger.markTaken(module, key, name, i);
        }
        cleared.push_back(name);
    };
    if (!guest.empty()) {
        // By name: whether or not their screen of it is still open.
        if (_guests.count(guest)) {
            clear(guest);
        }
        return cleared;
    }
    for (auto &[connection, client] : _clients) {
        if (client.guestId && client.viewing == container.id()) {
            clear(client.name);
        }
    }
    return cleared;
}

std::vector<ContainerItem> CoopSession::hostContainerView(HostClient &client, const Object &container) {
    if (!freeMode() || !client.guestId) {
        return containerItems(container);
    }
    hostCaptureLoot(container);
    std::vector<ContainerItem> result;
    const auto &entries = _lootBaseline[container.id()];
    const auto module = lootModule();
    const auto key = lootKey(container);
    for (size_t i = 0; i < entries.size() && result.size() < kMaxContainerItems; ++i) {
        const auto &entry = entries[i];
        if (entry.resref.empty() || entry.resref.size() > 16 || _lootLedger.isTaken(module, key, client.name, i)) {
            continue;
        }
        if (entry.plot) {
            // Shared: listed while the real item is still there.
            bool there = std::any_of(container.items().begin(), container.items().end(), [&entry](const auto &item) {
                return item && item->id() == entry.item;
            });
            if (there) {
                result.push_back({entry.item, entry.resref, entry.tag, entry.stack});
            }
            continue;
        }
        result.push_back({kVirtualLoot + static_cast<uint32_t>(i), entry.resref, entry.tag, entry.stack});
    }
    return result;
}

CommandReject CoopSession::hostGuestTake(HostClient &client, Object &container, Creature &actor, int32_t param) {
    std::vector<uint32_t> ids;
    if (param == 0) {
        for (const auto &item : hostContainerView(client, container)) {
            ids.push_back(item.id);
        }
    } else {
        ids.push_back(static_cast<uint32_t>(param));
    }
    auto &entries = _lootBaseline[container.id()];
    const auto module = lootModule();
    const auto key = lootKey(container);
    auto taken = [&](size_t index) { return _lootLedger.isTaken(module, key, client.name, index); };
    auto record = _guests.find(client.name);
    auto host = _game.party().player();
    int count = 0;
    for (uint32_t id : ids) {
        if (id >= kVirtualLoot) {
            size_t index = id - kVirtualLoot;
            if (index >= entries.size() || taken(index) || entries[index].plot) {
                continue;
            }
            const auto &entry = entries[index];
            if (entry.credits) {
                if (record != _guests.end()) {
                    record->second.credits = std::min<int32_t>(record->second.credits + entry.stack, 10000000);
                }
            } else if (auto item = _game.newItemFromBlueprint(entry.resref)) {
                item->setStackSize(entry.stack);
                actor.addItem(item);
            } else {
                continue;
            }
            _lootLedger.markTaken(module, key, client.name, index);
            ++count;
            continue;
        }
        // A plot item: the real one, to the host (design, "Plot items always go to the host").
        auto live = std::find_if(entries.begin(), entries.end(), [id](const LootEntry &entry) { return entry.item == id && entry.plot; });
        if (live == entries.end() || !host || !container.moveDropableItemTo(id, *host)) {
            continue;
        }
        _lootLedger.markTaken(module, key, client.name, static_cast<size_t>(live - entries.begin()));
        ++count;
        if (auto creature = dynamic_cast<Creature *>(&container)) {
            creature->signalInventoryDisturbed(InventoryDisturbType::Removed, actor.id(), id);
        }
        if (auto placeable = dynamic_cast<Placeable *>(&container)) {
            placeable->runOnInvDisturbed(actor.id(), InventoryDisturbType::Removed, script::kObjectInvalid);
        }
        info("Co-op: " + client.name + " found a plot item in " + container.tag() + "; it goes to the host");
    }
    if (count == 0) {
        return CommandReject::ItemUnavailable;
    }
    info("Co-op: " + client.name + " took " + std::to_string(count) + " item(s) from their copy of " + container.tag());
    return CommandReject::None;
}

// Ready check (design item 8)

std::vector<CoopReadyCheck::Player> CoopSession::hostReadyPlayers() const {
    std::vector<CoopReadyCheck::Player> players;
    CoopReadyCheck::Player host;
    host.key = 0;
    host.name = _config.playerName;
    host.busy = _game.currentScreen() != Game::Screen::InGame;
    if (!_config.dedicated) {
        // A dedicated host has no player to ask: the guests alone decide.
        players.push_back(host);
    }
    for (const auto &[connection, client] : _clients) {
        if (client.welcomed) {
            CoopReadyCheck::Player player;
            player.key = client.clientId;
            player.name = client.name;
            players.push_back(player);
        }
    }
    return players;
}

bool CoopSession::interceptTransition(const std::string &module, const std::string &entry, uint32_t clickTrigger, uint32_t triggerer) {
    if (!isHost() || module.empty()) {
        return false;
    }
    if (isSandboxHost()) {
        const std::string modLower = boost::to_lower_copy(module);
        for (const auto &[connection, client] : _clients) {
            if (!client.welcomed || client.guestId == 0 || client.guestId != triggerer) {
                continue;
            }
            const double now = hostNow();
            auto it = _lastFreeRoamTransitionTime.find(triggerer);
            if (it == _lastFreeRoamTransitionTime.end() || (now - it->second) >= 2.0) {
                _lastFreeRoamTransitionTime[triggerer] = now;
                if (_sandboxInteractions.size() >= 64) {
                    _sandboxInteractions.pop_front();
                }
                _sandboxInteractions.push_back(SandboxInteraction {
                    client.clientId,
                    client.name,
                    triggerer,
                    clickTrigger,
                    modLower,
                    (modLower == "ebon_exit") ? std::string("ebon_ramp") : std::string("module_transition"),
                    entry,
                    -1,
                    0.0f,
                });
            }
            break;
        }
        return true;
    }
    if (_config.hostOnlyTransitions) {
        return false;
    }
    bool anyClient = std::any_of(_clients.begin(), _clients.end(), [](const auto &entry) {
        return entry.second.welcomed;
    });
    if (!anyClient) {
        return false;
    }
    if (_ready.active()) {
        // Using an exit again answers the running check.
        _ready.answer(0, true);
        return true;
    }
    PendingExit exit;
    exit.module = module;
    exit.entry = entry;
    exit.clickTrigger = clickTrigger;
    exit.triggerer = triggerer;
    hostStartReadyCheck(0, exit);
    return true;
}

void CoopSession::hostStartReadyCheck(uint32_t initiator, const PendingExit &exit) {
    if (isSandboxHost()) {
        if (exit.triggerer != 0 && !exit.module.empty()) {
            interceptTransition(exit.module, exit.entry, exit.clickTrigger, exit.triggerer);
        }
        return;
    }
    if (_ready.active()) {
        _ready.answer(initiator, true);
        return;
    }
    _pendingExit = exit;
    _ready.start(_nextReadyId++, initiator, exit.module, hostNow(), hostReadyPlayers());
    _hostReadyPrompted = false;
    info("Co-op: ready check " + std::to_string(_ready.id()) + ": " + _ready.initiatorName() + " wants to leave for " + exit.module);
    for (auto &[connection, client] : _clients) {
        if (client.welcomed) {
            hostSendReady(client, true);
        }
    }
}

void CoopSession::hostSendReady(HostClient &client, bool force) {
    auto message = _ready.message(hostNow());
    if (!force && client.readySent == message.id && client.readyStateSent == message.state &&
        client.readySecondsSent == message.secondsLeft) {
        return;
    }
    client.readySent = message.id;
    client.readyStateSent = message.state;
    client.readySecondsSent = message.secondsLeft;
    send(client.connection, encode(message));
}

void CoopSession::hostPromptReady() {
    // The host's own prompt, when a client started the check. A host in a
    // menu or conversation gets it on returning to the game.
    if (_hostReadyPrompted || !_ready.active()) {
        return;
    }
    auto self = std::find_if(_ready.players().begin(), _ready.players().end(), [](const auto &player) {
        return player.key == 0;
    });
    if (self == _ready.players().end() || self->answer != ReadyAnswer::Pending) {
        return;
    }
    if (_game.currentScreen() != Game::Screen::InGame || !showsPrompts()) {
        return;
    }
    if (!_game._confirmPopup) {
        _game._confirmPopup = _game.tryLoadGUI<ConfirmPopup>();
    }
    if (!_game._confirmPopup || _game._confirmPopup->isVisible()) {
        return;
    }
    _hostReadyPrompted = true;
    uint32_t id = _ready.id();
    _game._confirmPopup->showChoices(
        _ready.initiatorName() + " wants to leave for " + _ready.destination() + ". Ready?",
        {{"Ready", [this, id]() { if (_ready.active() && _ready.id() == id) { _ready.answer(0, true); } }},
         {"Not ready", [this, id]() { if (_ready.active() && _ready.id() == id) { _ready.answer(0, false); } }},
         {"Go now", [this, id]() { if (_ready.active() && _ready.id() == id) { _ready.force(); } }}});
}

void CoopSession::hostUpdateReadyCheck() {
    if (!_ready.active() && _readyOutcomeSent == _ready.id()) {
        return;
    }
    if (_ready.active()) {
        _ready.setBusy(0, _game.currentScreen() != Game::Screen::InGame);
        hostPromptReady();
        auto outcome = _ready.evaluate(hostNow());
        if (outcome == CoopReadyCheck::Outcome::Pending) {
            for (auto &[connection, client] : _clients) {
                if (client.welcomed) {
                    hostSendReady(client, false);
                }
            }
            return;
        }
    }
    _readyOutcomeSent = _ready.id();
    bool passed = _ready.message(hostNow()).state == ReadyState::Passed;
    for (auto &[connection, client] : _clients) {
        if (client.welcomed) {
            hostSendReady(client, true);
        }
    }
    if (_game._confirmPopup && _game._confirmPopup->isVisible() && _hostReadyPrompted) {
        _game._confirmPopup->hide();
    }
    if (!passed) {
        info("Co-op: ready check " + std::to_string(_ready.id()) + " cancelled: not enough players ready");
        bark("Not everyone is ready to leave", 4.0f);
        return;
    }
    info("Co-op: ready check " + std::to_string(_ready.id()) + " passed; the party moves to " + _pendingExit.module);
    auto exit = _pendingExit;
    _pendingExit = PendingExit();
    if (exit.clickTrigger) {
        if (auto trigger = _game.getObjectById<Trigger>(exit.clickTrigger)) {
            trigger->runClickScript(exit.triggerer);
            return;
        }
    }
    _game.scheduleModuleTransition(exit.module, exit.entry);
}

void CoopSession::hostCheckClientExits() {
    // A client's creature walking into a transition trigger uses the exit,
    // as the leader does on the host (Area::checkTriggersIntersection).
    auto module = _game.module();
    if (!module || !module->area()) {
        return;
    }
    auto &area = *module->area();
    for (auto &[connection, client] : _clients) {
        if (!client.welcomed || !hostControlledId(client)) {
            client.insideExit = 0;
            continue;
        }
        auto actor = _game.getObjectById<Creature>(hostControlledId(client));
        if (!actor || actor->isDead()) {
            client.insideExit = 0;
            continue;
        }
        const glm::vec3 &position = actor->position();
        uint32_t inside = 0;
        std::shared_ptr<Trigger> exitTrigger;
        for (auto &object : area.getObjectsByType(ObjectType::Trigger)) {
            auto trigger = std::static_pointer_cast<Trigger>(object);
            if (trigger->linkedToModule().empty() || !trigger->isActive() || !trigger->isIn(position)) {
                continue;
            }
            inside = trigger->id();
            exitTrigger = trigger;
            break;
        }
        if (inside && inside != client.insideExit && exitTrigger) {
            if (isSandboxHost()) {
                interceptTransition(
                    exitTrigger->linkedToModule(),
                    exitTrigger->linkedTo(),
                    exitTrigger->hasClickScript() ? exitTrigger->id() : 0,
                    actor->id());
            } else if (_config.hostOnlyTransitions) {
                hostNotice(client, NoticeKind::Refusal, "Only the host can use exits in this session");
            } else if (area.refuseTransitionWhilePartyIsDown(*actor)) {
                // As on the host: nobody leaves while a party member is down.
            } else {
                PendingExit exit;
                exit.module = exitTrigger->linkedToModule();
                exit.entry = exitTrigger->linkedTo();
                exit.clickTrigger = exitTrigger->hasClickScript() ? exitTrigger->id() : 0;
                exit.triggerer = actor->id();
                hostStartReadyCheck(client.clientId, exit);
            }
        }
        client.insideExit = inside;
    }
}

bool CoopSession::answerReady(bool ready) {
    if (isHost()) {
        if (!_ready.active()) {
            return false;
        }
        return _ready.answer(0, ready);
    }
    if (_clientReady.state != ReadyState::Active) {
        return false;
    }
    _clientReadyAnswered = true;
    return submitRequest(CommandType::Ready, 0, ready ? 1 : 0) != 0;
}

bool CoopSession::forceTransition() {
    if (!isHost() || !_ready.active()) {
        return false;
    }
    _ready.force();
    return true;
}

// Pause (design, "Pause")

bool CoopSession::handlePauseKey() {
    // Pause is permanently disabled for real-time multiplayer.
    return true;
}

void CoopSession::hostUpdatePause() {
    if (_shownPause || !_shownPausedBy.empty()) {
        _shownPause = false;
        _shownPausedBy.clear();
        bark(std::string(), 0.0f);
    }
    _lastPaused = false;
    _pausedBy.clear();
}

// Enemy scaling (design, "Enemy scaling per extra player")

void CoopSession::hostUpdateScaling() {
    auto module = _game.module();
    auto player = _game.party().player();
    if (!module || !module->area() || !player) {
        return;
    }
    int players = hostPlayerCount();
    if (players != _scalePlayers) {
        _scalePlayers = players;
        _scale = coopEnemyScale(players, _config.enemyScaling);
        info("Co-op: " + std::to_string(players) + " players: enemies at x" + std::to_string(_scale.hp) + " hit points, x" +
             std::to_string(_scale.damage) + " damage");
    }
    auto &reputes = _game.services().game.reputes;
    for (auto &object : module->area()->getObjectsByType(ObjectType::Creature)) {
        auto creature = std::static_pointer_cast<Creature>(object);
        if (creature->isDead() || !creature->isRuntimeLive() || _game.party().isMember(*creature) || isStandIn(creature->id())) {
            continue;
        }
        auto it = _scaled.find(creature->id());
        float want = _scale.hp;
        if (it == _scaled.end()) {
            if (want == 1.0f || !reputes.getIsEnemy(*creature, *player)) {
                continue;
            }
            it = _scaled.emplace(creature->id(), Scaled {creature->hitPoints(), 1.0f}).first;
        }
        auto &scaled = it->second;
        if (scaled.factor == want) {
            continue;
        }
        // A new base pool: the maximum moves by the difference and the current
        // hit points with it, so a wounded enemy keeps its wounds. A player
        // leaving never kills an enemy outright.
        int oldBase = creature->hitPoints();
        int newBase = std::max(1, static_cast<int>(std::lround(scaled.base * want)));
        int current = creature->currentHitPoints();
        if (current + (newBase - oldBase) < 1) {
            creature->setCurrentHitPoints(1 - (newBase - oldBase));
        }
        creature->setMaxHitPoints(newBase);
        scaled.factor = want;
    }
}

int CoopSession::scaleEnemyDamage(const Object *attacker, const Object &target, int amount) const {
    if (!isHost() || amount <= 0 || !attacker ||
        !(_game.party().isMember(target) || isStandIn(target.id()))) {
        return amount;
    }
    // Player-to-player PvP damage and healing remain strictly unaffected by NPC damage scaling.
    if (_game.party().isMember(*attacker) || isStandIn(attacker->id())) {
        return amount;
    }
    float totalMult = 1.0f;
    if (_scale.damage != 1.0f && _scaled.count(attacker->id())) {
        totalMult *= _scale.damage;
    }
    if (auto *attackerCreature = dynamic_cast<const Creature *>(attacker)) {
        float npcMult = attackerCreature->mmoDamageMultiplier();
        if (std::isfinite(npcMult) && npcMult != 1.0f) {
            totalMult *= std::clamp(npcMult, 0.25f, 5.0f);
        }
    }
    if (std::abs(totalMult - 1.0f) < 1e-5f) {
        return amount;
    }
    return std::max(1, static_cast<int>(std::lround(static_cast<double>(amount) * totalMult)));
}

// Client

uint32_t CoopSession::submitRequest(CommandType type, uint32_t target, int32_t param, const std::string &item) {
    Command command;
    command.type = type;
    command.target = target;
    command.param = param;
    command.item = item.substr(0, 32);
    command.actor = controlledHostId();
    return submitCommand(command);
}

uint32_t CoopSession::hostItemId(uint32_t localItemId) const {
    auto it = _clientItems.find(localItemId);
    return it != _clientItems.end() ? it->second : 0;
}

void CoopSession::clientHandleContainer(const ContainerView &view) {
    auto local = localObjectForHost(view.container);
    if (!view.open) {
        if (_clientViewing == view.container) {
            _clientViewing = 0;
            clientCloseContainerScreen(true);
        }
        return;
    }
    if (!local) {
        warn("Co-op: the host opened container " + std::to_string(view.container) + ", which this client has no copy of");
        submitRequest(CommandType::CloseContainer, view.container, 0);
        return;
    }
    // The host owns the contents: the local copy holds exactly its list,
    // built from the client's own install.
    std::vector<std::shared_ptr<Item>> old(local->items().begin(), local->items().end());
    for (auto &item : old) {
        _clientItems.erase(item->id());
        if (local->removeItemStack(item)) {
            _game.destroyRuntimeObjectGraph(item);
        }
    }
    for (const auto &entry : view.items) {
        std::shared_ptr<Item> item;
        try {
            item = local->addItem(entry.resref, entry.stack, true);
        } catch (const std::exception &e) {
            warn("Co-op: cannot build item " + entry.resref + ": " + e.what());
        }
        if (item) {
            _clientItems[item->id()] = entry.id;
        }
    }
    bool wasViewing = _clientViewing == view.container;
    _clientViewing = view.container;
    if (!wasViewing && _game._screen != Game::Screen::Conversation && !_game._movie && _game._container) {
        _game.openContainer(local);
    }
}

void CoopSession::clientCloseContainerScreen(bool silent) {
    if (!silent && _clientViewing) {
        submitRequest(CommandType::CloseContainer, _clientViewing, 0);
    }
    _clientViewing = 0;
    if (_game._screen == Game::Screen::Container) {
        _game.openInGame();
    }
}

bool CoopSession::clientContainerTakeAll() {
    if (!isClient()) {
        return false;
    }
    if (_clientViewing) {
        // First request wins on the host; the list updates from its answer.
        submitRequest(CommandType::TakeItem, _clientViewing, 0);
    }
    clientCloseContainerScreen(false);
    return true;
}

bool CoopSession::clientContainerClose() {
    if (!isClient()) {
        return false;
    }
    clientCloseContainerScreen(false);
    return true;
}

void CoopSession::clientHandleReady(const ReadyCheck &check) {
    bool fresh = check.id != _clientReady.id;
    _clientReady = check;
    if (fresh) {
        _clientReadyAnswered = false;
    }
    switch (check.state) {
    case ReadyState::Active:
        if (fresh) {
            showNotice(NoticeKind::Info, check.initiator + " wants to leave for " + check.destination);
        }
        clientPromptReady();
        break;
    case ReadyState::Passed:
        if (_game._confirmPopup && _game._confirmPopup->isVisible()) {
            _game._confirmPopup->hide();
        }
        showNotice(NoticeKind::Info, "The party moves to " + check.destination);
        break;
    case ReadyState::Cancelled:
        if (_game._confirmPopup && _game._confirmPopup->isVisible()) {
            _game._confirmPopup->hide();
        }
        showNotice(NoticeKind::Info, "Not everyone is ready to leave");
        break;
    default:
        break;
    }
}

void CoopSession::clientPromptReady() {
    // A player in a menu or a conversation gets the prompt on returning.
    if (_clientReady.state != ReadyState::Active || _clientReadyAnswered || _clientReadyPrompted == _clientReady.id) {
        return;
    }
    if (_game.currentScreen() != Game::Screen::InGame || !showsPrompts()) {
        return;
    }
    if (!_game._confirmPopup) {
        _game._confirmPopup = _game.tryLoadGUI<ConfirmPopup>();
    }
    if (!_game._confirmPopup || _game._confirmPopup->isVisible()) {
        return;
    }
    _clientReadyPrompted = _clientReady.id;
    uint32_t id = _clientReady.id;
    _game._confirmPopup->showConfirm(
        _clientReady.initiator + " wants to leave for " + _clientReady.destination + ". Ready?",
        [this, id]() { if (_clientReady.id == id) { answerReady(true); } },
        [this, id]() { if (_clientReady.id == id) { answerReady(false); } });
}

std::string stripCoopRedirectMeta(const std::string &raw) {
    auto pipe = raw.find('|');
    return pipe == std::string::npos ? raw : raw.substr(0, pipe);
}

std::string parseCoopRedirectGame(const std::string &raw) {
    auto pipe = raw.find('|');
    if (pipe == std::string::npos) {
        return std::string();
    }
    std::string meta = boost::to_lower_copy(raw.substr(pipe + 1));
    size_t pos = 0;
    while (pos < meta.size()) {
        size_t amp = meta.find('&', pos);
        std::string part = amp == std::string::npos ? meta.substr(pos) : meta.substr(pos, amp - pos);
        if (boost::starts_with(part, "game=")) {
            std::string val = boost::trim_copy(part.substr(5));
            if (val == "k1" || val == "k2") {
                return val;
            }
        }
        if (amp == std::string::npos) {
            break;
        }
        pos = amp + 1;
    }
    return std::string();
}

std::string resolveCoopRedirectAddress(const std::string &dialAddress, const std::string &redirectTarget) {
    std::string target = stripCoopRedirectMeta(redirectTarget);
    if (target.empty() || target[0] != ':') {
        return target;
    }
    std::string host;
    if (!dialAddress.empty() && dialAddress[0] == '[') {
        auto endBracket = dialAddress.find(']');
        if (endBracket != std::string::npos) {
            host = dialAddress.substr(0, endBracket + 1);
        }
    } else if (!dialAddress.empty()) {
        auto colon = dialAddress.rfind(':');
        host = (colon != std::string::npos && colon > 0) ? dialAddress.substr(0, colon) : dialAddress;
    }
    if (host.empty()) {
        host = "127.0.0.1";
    }
    return host + target;
}

std::string CoopSession::takePendingRedirect() {
    return std::exchange(_pendingRedirect, std::string());
}

void CoopSession::flushClientGuestSave() const {
    if (isClient() && freeMode() && !_guest.name.empty()) {
        clientSaveGuest();
    }
}

void CoopSession::clientHandleNotice(const Notice &notice) {
    if (notice.kind == NoticeKind::Redirect) {
        if (!notice.text.empty()) {
            _pendingRedirect = notice.text;
            info("Co-op: server redirect queued to " + notice.text);
        }
        return;
    }
    if (notice.kind == NoticeKind::TerminalRead || notice.kind == NoticeKind::TerminalControl) {
        clientHandleTerminalNotice(notice);
        return;
    }
    if (notice.kind == NoticeKind::CreatureBark) {
        clientHandleCreatureBark(notice.text);
        return;
    }
    if (notice.kind == NoticeKind::WorldClock) {
        clientHandleWorldClock(notice.text);
        return;
    }
    if (notice.kind == NoticeKind::ServerRestarting) {
        clientHandleRestartNotice(notice.text);
        return;
    }
    if (notice.kind == NoticeKind::RemoteModMenu) {
        clientHandleRemoteModMenu(notice.text);
        return;
    }
    if (notice.kind == NoticeKind::MmoHudState) {
        clientHandleMmoHud(notice.text);
        return;
    }
    if (notice.kind == NoticeKind::JournalQuest) {
        clientHandleJournalQuest(notice.text);
        return;
    }
    if (notice.kind == NoticeKind::GroundTelegraph) {
        clientHandleGroundTelegraph(notice.text);
        return;
    }
    if (notice.kind == NoticeKind::SessionFlags) {
        clientHandleSessionFlags(notice.text);
        return;
    }
    showNotice(notice.kind, notice.text);
}

std::string CoopSession::hostSessionFlagsPayload() const {
    return std::string("noPause=") + (pauseDisabled() ? "1" : "0") +
           "|noStory=" + (sandboxNoStory() ? "1" : "0") +
           "|dedicated=" + (_config.dedicated ? "1" : "0") +
           "|alignBoons=" + (_game.alignmentBoonsEnabled() ? "1" : "0") +
           "|speciesTraits=" + (_game.speciesTraitsEnabled() ? "1" : "0");
}

void CoopSession::clientHandleSessionFlags(const std::string &payload) {
    _clientNoPause = true;
    _clientNoStory = payload.find("noStory=1") != std::string::npos;
    _clientHostDedicated = payload.find("dedicated=1") != std::string::npos;
    const bool nextAlignBoons = payload.find("alignBoons=1") != std::string::npos;
    if (_game.alignmentBoonsEnabled() != nextAlignBoons) {
        _game.setAlignmentBoonsEnabled(nextAlignBoons);
        auto leader = _game.party().getLeader();
        if (leader) {
            leader->syncAlignmentBoonAbilities();
            leader->recalculateForcePoints();
        }
        if (uint32_t ctrlHost = controlledHostId()) {
            if (auto controlled = std::dynamic_pointer_cast<Creature>(localObjectForHost(ctrlHost));
                controlled && controlled.get() != leader.get()) {
                controlled->syncAlignmentBoonAbilities();
                controlled->recalculateForcePoints();
            }
        }
    }
    const bool nextSpeciesTraits = payload.find("speciesTraits=1") != std::string::npos;
    if (_game.speciesTraitsEnabled() != nextSpeciesTraits) {
        _game.setSpeciesTraitsEnabled(nextSpeciesTraits);
        auto leader = _game.party().getLeader();
        if (leader) {
            leader->syncSpeciesTraitsState();
        }
        if (uint32_t ctrlHost = controlledHostId()) {
            if (auto controlled = std::dynamic_pointer_cast<Creature>(localObjectForHost(ctrlHost));
                controlled && controlled.get() != leader.get()) {
                controlled->syncSpeciesTraitsState();
            }
        }
    }
    // Check boot identity only on the flag record accompanying Welcome.
    // Ordinary session updates and cancellation notices omit the marker.
    const auto boot = payload.find("|boot=");
    if (_compareBootOnRejoin || (_clientHostDedicated && boot != std::string::npos)) {
        std::string marker;
        if (boot != std::string::npos) {
            const auto first = boot + 6;
            marker = payload.substr(first, payload.find('|', first) - first);
            if (marker.size() > 20 || marker.find_first_not_of("0123456789") != std::string::npos) {
                marker.clear();
            }
        }
        if (_compareBootOnRejoin) {
            // A downgrade to an older dedicated server also replaces the host.
            const bool changed = marker != _dedicatedBoot;
            if (changed && !_hostRestartedPendingModule) {
                _hostRestartedPendingModule = true;
                ++_hostRestartRejoins;
            }
            _compareBootOnRejoin = false;
            showNotice(NoticeKind::Info, changed ? "Server restarted - back in the galaxy" : "Reconnected to the host");
        }
        _dedicatedBoot = std::move(marker);
    }
    // Older clients ignore additional flags. Only a committed shutdown sends
    // them a restart Bye. A cancelled warning must never arm reconnect.
    if (_clientHostDedicated && !_reconnecting) {
        const auto stage = payload.find("|stage=");
        if (stage != std::string::npos && payload.size() == stage + 7 + 32) {
            clientHandleRestartNotice("180|Server restarting - holding your session...");
            _pendingRestartId = payload.substr(stage + 7);
        } else if (!_pendingRestartId.empty() && boost::ends_with(payload, "|cancel=" + _pendingRestartId)) {
            _pendingRestartId.clear();
            _serverRestarting = false;
            _serverRestartMessage.clear();
            _reconnectDeadline = {};
        }
    }
    syncNoStoryState();
    if (_clientHostDedicated) {
        auto controlled = localObjectForHost(controlledHostId());
        if (auto dummy = _game.party().actualPlayer(); dummy && dummy != controlled) {
            dummy->setVisible(false);
        }
    }
}

void CoopSession::hostBroadcastGuardianAuraVisual(const Creature &creature, bool active) {
    if (!isHost() || _clients.empty()) {
        return;
    }
    const std::string tgId = "guardian_aura_" + std::to_string(creature.id());
    std::string payload;
    if (!active) {
        payload = "clear|" + tgId;
    } else {
        const glm::vec3 pos = creature.position();
        payload = "upsert|" + tgId + "|4|" +
                  std::to_string(pos.x) + "|" + std::to_string(pos.y) + "|" + std::to_string(pos.z) +
                  "|1.18|0.88|0|72|350|aura";
    }
    net::Notice msg {net::NoticeKind::GroundTelegraph, std::move(payload)};
    auto bytes = net::encode(msg);
    std::vector<uint8_t> clearBytes;
    if (active) {
        clearBytes = net::encode(net::Notice {net::NoticeKind::GroundTelegraph, "clear|" + tgId});
    }
    for (auto &[connection, client] : _clients) {
        if (!client.welcomed || client.moduleGeneration != _generation || client.loadedGeneration != _generation) {
            continue;
        }
        if (active) {
            uint32_t bodyId = client.guestId != 0 ? client.guestId : hostControlledId(client);
            if (bodyId != 0 && _game.services().game.reputes.phasesConflict(creature.id(), bodyId)) {
                send(connection, clearBytes);
                continue;
            }
        }
        send(connection, bytes);
    }
}

void CoopSession::hostBroadcastAuraFloatingText(const Creature &creature, const std::string &label) {
    if (!isHost() || _clients.empty() || label.empty()) {
        return;
    }
    std::string payload = "force3_aura|" + std::to_string(_generation) + "|" +
                          std::to_string(creature.id()) + "|" + label;
    net::Notice msg {net::NoticeKind::CreatureBark, std::move(payload)};
    auto bytes = net::encode(msg);
    for (auto &[connection, client] : _clients) {
        if (!client.welcomed || client.moduleGeneration != _generation || client.loadedGeneration != _generation) {
            continue;
        }
        uint32_t bodyId = client.guestId != 0 ? client.guestId : hostControlledId(client);
        if (bodyId != 0 && _game.services().game.reputes.phasesConflict(creature.id(), bodyId)) {
            continue;
        }
        send(connection, bytes);
    }
}

void CoopSession::hostBroadcastEmpowerMask(const Creature &creature) {
    if (!isHost() || _clients.empty()) {
        return;
    }
    std::string payload = "force4_empower|" + std::to_string(_generation) + "|" +
                          std::to_string(creature.id()) + "|" +
                          std::to_string(static_cast<unsigned>(creature.armedEmpowerMask()));
    net::Notice msg {net::NoticeKind::CreatureBark, std::move(payload)};
    auto bytes = net::encode(msg);
    for (auto &[connection, client] : _clients) {
        if (!client.welcomed || client.moduleGeneration != _generation || client.loadedGeneration != _generation) {
            continue;
        }
        uint32_t bodyId = client.guestId != 0 ? client.guestId : hostControlledId(client);
        if (bodyId != 0 && _game.services().game.reputes.phasesConflict(creature.id(), bodyId)) {
            continue;
        }
        send(connection, bytes);
    }
}

void CoopSession::clientHandleGroundTelegraph(const std::string &payload) {
    std::vector<std::string> parts;
    boost::split(parts, payload, boost::is_any_of("|"));
    if (parts.empty()) {
        return;
    }
    auto parseGuardianAuraHostId = [](const std::string &idStr) -> std::optional<uint32_t> {
        constexpr const char *kPrefix = "guardian_aura_";
        if (idStr.rfind(kPrefix, 0) != 0) {
            return std::nullopt;
        }
        try {
            return static_cast<uint32_t>(std::stoul(idStr.substr(14)));
        } catch (...) {
            return std::nullopt;
        }
    };
    try {
        auto &sceneGraph = _game._services.scene.graphs.get(kSceneMain);
        if (parts[0] == "clear" && parts.size() >= 2) {
            if (parts[1] == "all" || parts[1].empty()) {
                sceneGraph.clearGroundTelegraphs();
                _clientGuardianAuras.clear();
            } else {
                sceneGraph.removeGroundTelegraph(parts[1]);
                if (auto hid = parseGuardianAuraHostId(parts[1])) {
                    _clientGuardianAuras.erase(*hid);
                }
            }
            return;
        }
        if (parts[0] == "upsert" && parts.size() >= 12) {
            scene::GroundTelegraph t;
            t.id = parts[1];
            t.shape = std::clamp(std::stoi(parts[2]), 0, 4);
            t.center = glm::vec3(std::stof(parts[3]), std::stof(parts[4]), std::stof(parts[5]));
            t.radius = std::clamp(std::stof(parts[6]), 0.4f, 40.0f);
            t.innerRadius = std::clamp(std::stof(parts[7]), 0.0f, std::max(0.0f, t.radius - 0.35f));
            t.facingRad = glm::radians(std::stof(parts[8]));
            t.arcRad = glm::radians(std::clamp(std::stof(parts[9]), 10.0f, 360.0f));
            t.duration = std::clamp(std::stof(parts[10]) * 0.001f, 0.25f, 60.0f);
            const std::string colorKind = boost::to_lower_copy(parts[11]);
            if (colorKind == "soak") {
                t.color = glm::vec3(0.16f, 0.92f, 0.42f);
            } else if (colorKind == "void") {
                t.color = glm::vec3(0.68f, 0.20f, 0.96f);
            } else if (colorKind == "warn") {
                t.color = glm::vec3(1.00f, 0.56f, 0.12f);
            } else if (colorKind == "aura") {
                t.color = glm::vec3(0.95f, 0.84f, 0.34f);
            } else {
                t.color = glm::vec3(1.00f, 0.14f, 0.10f);
            }
            if (auto hid = parseGuardianAuraHostId(t.id)) {
                _clientGuardianAuras.insert(*hid);
                if (auto local = localObjectForHost(*hid)) {
                    t.center = local->position();
                }
            }
            sceneGraph.upsertGroundTelegraph(std::move(t));
        }
    } catch (...) {
    }
}

void CoopSession::hostBroadcastWorldClock(float hour, float cycleSeconds, bool enabled) {
    float wrapped = hour >= 0.0f ? std::fmod(hour, 24.0f) : -1.0f;
    if (wrapped < 0.0f && hour >= 0.0f) {
        wrapped += 24.0f;
    }
    float cycle = std::clamp(cycleSeconds, 10.0f, 86400.0f);
    auto &gfx = _game.options().graphics;
    gfx.dayNightCycle = enabled;
    gfx.dayNightCycleSeconds = cycle;
    gfx.dayNightHour = wrapped;
    if (!isHost()) {
        return;
    }
    std::string payload = std::to_string(wrapped) + "|" + std::to_string(cycle) + "|" + (enabled ? "1" : "0");
    Notice msg {NoticeKind::WorldClock, std::move(payload)};
    auto bytes = encode(msg);
    for (auto &[connection, client] : _clients) {
        if (client.welcomed) {
            send(connection, bytes);
        }
    }
}

void CoopSession::clientHandleWorldClock(const std::string &payload) {
    auto p1 = payload.find('|');
    if (p1 == std::string::npos) {
        return;
    }
    auto p2 = payload.find('|', p1 + 1);
    if (p2 == std::string::npos) {
        return;
    }
    try {
        float hr = std::stof(payload.substr(0, p1));
        float cycle = std::stof(payload.substr(p1 + 1, p2 - p1 - 1));
        bool enabled = (payload.substr(p2 + 1) != "0");
        auto &gfx = _game.options().graphics;
        gfx.dayNightCycle = enabled;
        gfx.dayNightCycleSeconds = std::clamp(cycle, 10.0f, 86400.0f);
        if (hr >= 0.0f) {
            hr = std::fmod(hr, 24.0f);
            if (hr < 0.0f) {
                hr += 24.0f;
            }
        }
        gfx.dayNightHour = hr;
    } catch (...) {
    }
}

void CoopSession::prepareForServerRestart(int etaSeconds, const std::string &reason) {
    int eta = std::clamp(etaSeconds, 5, 600);
    std::string clean = reason.empty() ? std::string("Applying update from GitHub and restarting...") : reason.substr(0, 140);
    std::replace(clean.begin(), clean.end(), '|', '/');
    _pendingRestartId.clear();
    _restartingServer = true;
    _restartByePayload = "server_restarting:" + std::to_string(eta) + "|" + clean;
    if (!isHost()) {
        return;
    }
    std::string payload = std::to_string(eta) + "|" + clean;
    Notice msg {NoticeKind::ServerRestarting, std::move(payload)};
    auto bytes = encode(msg);
    for (auto &[connection, client] : _clients) {
        if (client.welcomed) {
            send(connection, bytes);
        }
    }
}

void CoopSession::clientHandleRestartNotice(const std::string &payload) {
    int eta = 180;
    std::string msg = payload;
    auto sep = payload.find('|');
    if (sep != std::string::npos) {
        try {
            eta = std::clamp(std::stoi(payload.substr(0, sep)), 10, 600);
        } catch (...) {
            eta = 180;
        }
        msg = payload.substr(sep + 1);
    }
    _pendingRestartId.clear();
    _serverRestarting = true;
    _serverRestartMessage = msg.empty() ? std::string("Server updating and restarting — holding your session...") : msg;
    auto targetDeadline = std::chrono::steady_clock::now() + std::chrono::seconds(eta);
    if (_reconnectDeadline < targetDeadline) {
        _reconnectDeadline = targetDeadline;
    }
    // Rendered cleanly by HUD::renderCoopReconnectOverlay() without a duplicate BarkBubble.
}

void CoopSession::hostBroadcastCreatureBark(uint32_t hostObjectId, int soundEntry, int styleCode,
                                              float duration, const std::string &text) {
    if (!isHost() || hostObjectId == 0) {
        return;
    }
    std::string cleanText;
    cleanText.reserve(std::min<size_t>(text.size(), 140));
    for (char c : text) {
        if (cleanText.size() >= 140) {
            break;
        }
        if (static_cast<unsigned char>(c) >= 0x20) {
            cleanText.push_back(c == '|' ? '/' : c);
        }
    }
    if (cleanText.empty() && soundEntry < 0) {
        return;
    }
    if (auto obj = _game.getObjectById(hostObjectId)) {
        if (auto *creature = dynamic_cast<Creature *>(obj.get())) {
            creature->playSituationalBark(soundEntry, cleanText, styleCode, duration);
        }
    }
    std::string payload = std::to_string(hostObjectId) + "|" + std::to_string(soundEntry) + "|" +
                          std::to_string(styleCode) + "|" + std::to_string(std::clamp(duration, 1.0f, 12.0f)) +
                          "|" + cleanText;
    Notice msg {NoticeKind::CreatureBark, std::move(payload)};
    auto bytes = encode(msg);
    for (auto &[connection, client] : _clients) {
        if (client.welcomed) {
            send(connection, bytes);
        }
    }
}

void CoopSession::hostNotifyAutoCombatBark(const Creature &creature, resource::SoundSetEntry entry) {
    if (!isHost() || creature.isDead()) {
        return;
    }
    if (creature.faction() != Faction::Hostile1 && creature.faction() != Faction::Hostile2) {
        auto leader = _game.party().getLeader();
        if (!leader || !_game.services().game.reputes.getIsEnemy(*leader, creature)) {
            return;
        }
    }
    using Entry = resource::SoundSetEntry;
    if (entry != Entry::BattleCry1 && entry != Entry::BattleCry2 && entry != Entry::BattleCry3 &&
        entry != Entry::BattleCry4 && entry != Entry::BattleCry5 && entry != Entry::BattleCry6 &&
        entry != Entry::CriticalHit && entry != Entry::LowHealth) {
        return;
    }
    auto now = std::chrono::steady_clock::now();
    if (_lastGlobalAutoBark.time_since_epoch().count() > 0 &&
        std::chrono::duration<double>(now - _lastGlobalAutoBark).count() < 3.5) {
        return;
    }
    auto it = _lastAutoBarkByCreature.find(creature.id());
    if (it != _lastAutoBarkByCreature.end() &&
        std::chrono::duration<double>(now - it->second).count() < 9.0) {
        return;
    }
    _lastGlobalAutoBark = now;
    _lastAutoBarkByCreature[creature.id()] = now;
    if (_lastAutoBarkByCreature.size() > 256) {
        _lastAutoBarkByCreature.clear();
    }

    auto lower = boost::to_lower_copy(creature.tag() + " " + creature.name());
    int style = (creature.maxHitPoints() >= 600 || lower.find("boss") != std::string::npos ||
                 lower.find("master") != std::string::npos || lower.find("champion") != std::string::npos)
                    ? 2
                    : 0;
    std::string line;
    if (entry == Entry::LowHealth) {
        line = style == 2 ? "You dare push me this far?!" : "I won't go down easily!";
    } else if (entry == Entry::CriticalHit) {
        line = style == 2 ? "Feel the true weight of the Force!" : "Right through your guard!";
    } else if (lower.find("sith") != std::string::npos || lower.find("dark") != std::string::npos) {
        line = "The dark side demands your fall!";
    } else if (lower.find("droid") != std::string::npos || lower.find("sentinel") != std::string::npos) {
        line = "Hostile target locked. Engaging.";
    } else if (lower.find("mand") != std::string::npos) {
        line = "Stand and fight, warrior!";
    } else {
        line = style == 2 ? "None of you leave here standing!" : "For the order — take them down!";
    }
    hostBroadcastCreatureBark(creature.id(), -1, style, 3.6f, line);
}

uint32_t CoopSession::resolveLocalEntityId(uint32_t hostObjectId) const {
    if (hostObjectId == 0 || isHost()) {
        return hostObjectId;
    }
    return _ids.local(hostObjectId).value_or(hostObjectId);
}

uint32_t CoopSession::resolveHostEntityId(uint32_t localObjectId) const {
    if (localObjectId == 0 || isHost()) {
        return localObjectId;
    }
    return _ids.host(localObjectId).value_or(0u);
}

void CoopSession::clientHandleRemoteModMenu(const std::string &payload) {
    if (payload == "close") {
        _remoteModMenuActive = false;
        _game.modMenu().clear();
        if (_game._inGame && _game._inGame->optionsMenu()) {
            _game._inGame->optionsMenu()->closeModMenu(true);
        }
        if (_game.currentScreen() == Game::Screen::InGameMenu) {
            _game.openInGame();
        }
        return;
    }
    try {
        auto spec = ModMenuModel::parse(decodeBase64(payload));
        _game.modMenu().takePicks();
        _game.modMenu().set(std::move(spec));
        if (_game.openModMenuScreen()) {
            if (_game._inGame && _game._inGame->optionsMenu()) {
                _game._inGame->optionsMenu()->setModMenuReturnToInGame(true);
            }
            _remoteModMenuActive = true;
        } else {
            _remoteModMenuActive = false;
        }
    } catch (const std::exception &e) {
        warn(std::string("Co-op: invalid remote menu payload: ") + e.what());
    }
}

bool CoopSession::applyMmoHudJson(const std::string &jsonText) {
    boost::json::value parsed;
    try {
        parsed = boost::json::parse(jsonText);
    } catch (const std::exception &) {
        return false;
    }
    if (!parsed.is_object()) {
        return false;
    }
    const auto &obj = parsed.as_object();
    CoopMmoHudState next;
    next.active = true;
    auto readBool = [&](const char *k, bool defVal = false) -> bool {
        if (auto it = obj.find(k); it != obj.end() && it->value().is_bool()) {
            return it->value().as_bool();
        }
        return defVal;
    };
    auto readInt = [&](const char *k, int defVal = 0) -> int {
        if (auto it = obj.find(k); it != obj.end() && it->value().is_int64()) {
            return static_cast<int>(it->value().as_int64());
        }
        return defVal;
    };
    auto readU32 = [&](const char *k, uint32_t defVal = 0) -> uint32_t {
        if (auto it = obj.find(k); it != obj.end() && it->value().is_int64()) {
            return static_cast<uint32_t>(std::max<int64_t>(0, it->value().as_int64()));
        }
        return defVal;
    };
    auto readStr = [&](const char *k) -> std::string {
        if (auto it = obj.find(k); it != obj.end() && it->value().is_string()) {
            return std::string(it->value().as_string().c_str());
        }
        return std::string();
    };
    next.bossActive = readBool("ba", false);
    next.bossName = readStr("bn").substr(0, 64);
    next.bossPhase = std::clamp(readInt("bp", 1), 1, 10);
    next.bossMaxPhase = std::clamp(readInt("bm", 4), 1, 10);
    next.bossHp = std::max(0, readInt("bh", 0));
    next.bossMaxHp = std::max(1, readInt("bx", 1));
    next.bossWardActive = readBool("bw", false);
    next.objectiveTitle = readStr("ot").substr(0, 48);
    next.objectiveDetail = readStr("od").substr(0, 96);
    next.inSanctuary = readBool("sn", false);
    next.carrierHostId = readU32("cr", 0);
    if (auto it = obj.find("pt"); it != obj.end() && it->value().is_array()) {
        for (const auto &v : it->value().as_array()) {
            if (v.is_int64() && v.as_int64() > 0) {
                next.partyHostIds.insert(static_cast<uint32_t>(v.as_int64()));
            }
        }
    }
    if (auto it = obj.find("pv"); it != obj.end() && it->value().is_array()) {
        for (const auto &v : it->value().as_array()) {
            if (v.is_int64() && v.as_int64() > 0) {
                next.pvpHostileHostIds.insert(static_cast<uint32_t>(v.as_int64()));
            }
        }
    }
    if (auto it = obj.find("fp"); it != obj.end() && it->value().is_array()) {
        for (const auto &v : it->value().as_array()) {
            if (!v.is_array() || v.as_array().size() < 3) {
                continue;
            }
            const auto &arr = v.as_array();
            if (arr[0].is_int64() && arr[1].is_int64() && arr[2].is_int64() && arr[0].as_int64() > 0) {
                next.fpByHostId[static_cast<uint32_t>(arr[0].as_int64())] = {
                    std::max(0, static_cast<int>(arr[1].as_int64())),
                    std::max(1, static_cast<int>(arr[2].as_int64())),
                };
            }
        }
    }
    if (auto it = obj.find("pr"); it != obj.end() && it->value().is_array()) {
        for (const auto &v : it->value().as_array()) {
            if (!v.is_array() || v.as_array().size() < 3) {
                continue;
            }
            const auto &arr = v.as_array();
            if (arr[0].is_int64() && arr[1].is_string() && (arr[2].is_double() || arr[2].is_int64())) {
                double sec = arr[2].is_double() ? arr[2].as_double() : static_cast<double>(arr[2].as_int64());
                next.primers.push_back(CoopMmoPrimer {
                    static_cast<uint32_t>(std::max<int64_t>(0, arr[0].as_int64())),
                    std::string(arr[1].as_string().c_str()).substr(0, 24),
                    static_cast<float>(std::clamp(sec, 0.0, 15.0)),
                });
            }
        }
    }
    _mmoHudState = std::move(next);
    ++_mmoHudUpdates;
    return true;
}

void CoopSession::clientHandleMmoHud(const std::string &payload) {
    try {
        applyMmoHudJson(decodeBase64(payload));
    } catch (const std::exception &) {
    }
}

void CoopSession::clientHandleJournalQuest(const std::string &payload) {
    try {
        auto parsed = boost::json::parse(decodeBase64(payload));
        if (!parsed.is_object()) {
            return;
        }
        const auto &obj = parsed.as_object();
        auto readStr = [&](const char *k) -> std::string {
            if (auto it = obj.find(k); it != obj.end() && it->value().is_string()) {
                return std::string(it->value().as_string().c_str());
            }
            return std::string();
        };
        auto readInt = [&](const char *k, int defVal) -> int {
            if (auto it = obj.find(k); it != obj.end() && it->value().is_int64()) {
                return static_cast<int>(it->value().as_int64());
            }
            return defVal;
        };
        auto readBool = [&](const char *k, bool defVal) -> bool {
            if (auto it = obj.find(k); it != obj.end() && it->value().is_bool()) {
                return it->value().as_bool();
            }
            return defVal;
        };
        std::string plotId = readStr("plot_id");
        std::string title = readStr("title");
        std::string text = readStr("text");
        if (plotId.empty() || title.empty() || text.empty()) {
            return;
        }
        if (plotId.size() > 32) {
            plotId.resize(32);
        }
        if (title.size() > 100) {
            title.resize(100);
        }
        if (text.size() > 3600) {
            text.resize(3600);
        }
        int state = std::max(1, readInt("state", 10));
        int planetId = readInt("planet_id", -1);
        bool completed = readBool("completed", false);
        bool notify = readBool("notify", true);
        _game.journal().upsertCustomQuest(plotId, title, state, text, completed, planetId, notify);
        if (_game._inGame && _game._screen == Game::Screen::InGameMenu &&
            _game._inGame->activeTab() == InGameMenuTab::Journal) {
            _game._inGame->openJournal();
        }
    } catch (const std::exception &) {
    }
}

void CoopSession::clientHandleCreatureBark(const std::string &payload) {
    if (payload.rfind(conditionfeedback::prefix, 0) == 0) {
        if (!freeMode() || !_moduleLoaded || _loadedGeneration != _module.generation) {
            return;
        }
        auto cue = conditionfeedback::decode(payload, _loadedGeneration);
        if (cue) {
            auto target = std::dynamic_pointer_cast<Creature>(localObjectForHost(cue->target));
            if (target && target->isRuntimeLive()) {
                const char *text = conditionfeedback::labelText(cue->label);
                if (text && *text) {
                    _game.floatingText().addCondition(*target, text);
                }
            }
        }
        return;
    }
    if (payload.rfind("force3_aura|", 0) == 0) {
        if (!_moduleLoaded || _loadedGeneration != _module.generation) {
            return;
        }
        std::vector<std::string> parts;
        boost::split(parts, payload, boost::is_any_of("|"));
        if (parts.size() >= 4 && !parts[3].empty()) {
            try {
                uint32_t gen = static_cast<uint32_t>(std::stoul(parts[1]));
                uint32_t hostId = static_cast<uint32_t>(std::stoul(parts[2]));
                if (gen == _loadedGeneration) {
                    auto target = std::dynamic_pointer_cast<Creature>(localObjectForHost(hostId));
                    if (target && target->isRuntimeLive()) {
                        _game.floatingText().addMessage(*target, parts[3]);
                    }
                }
            } catch (...) {
            }
        }
        return;
    }
    if (payload.rfind("force4_empower|", 0) == 0) {
        if (!_moduleLoaded || _loadedGeneration != _module.generation) {
            return;
        }
        std::vector<std::string> parts;
        boost::split(parts, payload, boost::is_any_of("|"));
        if (parts.size() >= 4) {
            try {
                uint32_t gen = static_cast<uint32_t>(std::stoul(parts[1]));
                uint32_t hostId = static_cast<uint32_t>(std::stoul(parts[2]));
                unsigned long maskVal = std::stoul(parts[3]);
                if (gen == _loadedGeneration && maskVal <= 0xfful) {
                    auto target = std::dynamic_pointer_cast<Creature>(localObjectForHost(hostId));
                    if (target && target->isRuntimeLive()) {
                        target->setArmedEmpowerMask(static_cast<uint8_t>(maskVal), false);
                    }
                }
            } catch (...) {
            }
        }
        return;
    }
    std::vector<std::string> parts;
    parts.reserve(5);
    size_t start = 0;
    for (int i = 0; i < 4; ++i) {
        size_t pos = payload.find('|', start);
        if (pos == std::string::npos) {
            return;
        }
        parts.push_back(payload.substr(start, pos - start));
        start = pos + 1;
    }
    parts.push_back(payload.substr(start));
    uint32_t hostId = 0;
    int soundEntry = -1;
    int style = 0;
    float duration = 4.0f;
    try {
        hostId = static_cast<uint32_t>(std::stoul(parts[0]));
        soundEntry = std::stoi(parts[1]);
        style = std::stoi(parts[2]);
        duration = std::stof(parts[3]);
    } catch (...) {
        return;
    }
    uint32_t localId = _ids.local(hostId).value_or(0);
    auto obj = localId ? _game.getObjectById(localId) : _game.getObjectById(hostId);
    if (auto *creature = obj ? dynamic_cast<Creature *>(obj.get()) : nullptr) {
        creature->playSituationalBark(soundEntry, parts[4], style, duration);
        ++_creatureBarksReceived;
    }
}

void CoopSession::clientShowRejection(const CommandResult &result) {
    if (_benchScreen.tracks(result.seq)) {
        // A bench request: the reason goes on the bench screen and into the feedback log.
        _benchScreen.reject(result.seq, result.reason);
        auto text = GuestBenchScreen::rejectionText(result.reason);
        _game.messageLog().add(MessageLog::kFeedbackMessageType, MessageLog::Style::Normal, text);
        showNotice(NoticeKind::Refusal, text);
        if (_game.currentScreen() == Game::Screen::Upgrade) {
            _game.showGuestBench();
        }
        return;
    }
    switch (result.reason) {
    case CommandReject::HostLeadsConversation:
        showNotice(NoticeKind::Refusal, "Only the host can start this conversation");
        break;
    case CommandReject::StealthUnavailable:
        showNotice(NoticeKind::Refusal, _game.services().resource.strings.getText(stealth::kStrRefRequirements));
        break;
    case CommandReject::StealthInCombat:
        showNotice(NoticeKind::Refusal, _game.services().resource.strings.getText(stealth::kStrRefInCombat));
        break;
    case CommandReject::StoreUnavailable:
        showNotice(NoticeKind::Refusal,
                   freeMode() ? "Guests cannot trade here yet: ask the host to open the store"
                              : "Only the host may trade here");
        break;
    case CommandReject::PauseDisabled:
        showNotice(NoticeKind::Refusal, "Pause is off in this session");
        break;
    case CommandReject::PauseCooldown:
        showNotice(NoticeKind::Refusal, "Wait a moment before pausing again");
        break;
    case CommandReject::HostOnlyTransitions:
        showNotice(NoticeKind::Refusal, "Only the host can use exits in this session");
        break;
    case CommandReject::ItemUnavailable:
        showNotice(NoticeKind::Refusal, "Someone else took it first");
        break;
    case CommandReject::NotHandedOver:
        showNotice(NoticeKind::Refusal, "The host operates this: ask the host to hand it over");
        break;
    case CommandReject::EquipRejected:
        showNotice(NoticeKind::Refusal, "That does not go there");
        break;
    case CommandReject::LevelUpUnavailable:
        showNotice(NoticeKind::Refusal, "No level-up now: a companion never out-levels the host");
        break;
    case CommandReject::LevelUpInvalid:
        showNotice(NoticeKind::Refusal, "The host could not apply that level-up");
        break;
    case CommandReject::ClassLocked:
        showNotice(NoticeKind::Refusal, "That class is not unlocked yet");
        break;
    case CommandReject::ClassAlignment:
        showNotice(NoticeKind::Refusal, "That class does not fit your alignment");
        break;
    case CommandReject::ClassSlotsFull:
        showNotice(NoticeKind::Refusal, "No class slot is free for that class");
        break;
    default:
        break;
    }
}

} // namespace game

} // namespace reone
