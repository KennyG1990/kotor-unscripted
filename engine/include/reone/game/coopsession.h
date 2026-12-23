/* Copyright (c) 2026 The reone project contributors */

#pragma once

#include <chrono>
#include <cstdint>
#include <deque>
#include <filesystem>
#include <functional>
#include <map>
#include <memory>
#include <optional>
#include <set>
#include <string>
#include <vector>

#include <boost/json.hpp>
#include <glm/vec3.hpp>
#include <glm/vec2.hpp>

#include "reone/net/protocol.h"
#include "reone/net/transport.h"
#include "reone/resource/types.h"

#include "coopcommand.h"
#include "cooploot.h"
#include "coopflow.h"
#include "coopminigame.h"
#include "cooprevive.h"
#include "dedicated.h"
#include "globalfade.h"
#include "coopidmap.h"
#include "coopjoinqueue.h"
#include "guestbenchscreen.h"
#include "visualeffectpresenter.h"

#include "reone/game/coopcast.h"
#include "reone/game/coopchat.h"

namespace reone {

namespace scene {
class ModelSceneNode;
}

namespace game {

namespace conditionfeedback {
enum class Label;
}

class Area;
struct Character;
struct ContextAction;
class Creature;
class CreatureAttributes;
class Item;
class Game;
class Module;
class Object;
class Projectile;

/** Free Mode: guests level up to the game's cap, independently of the host. */
constexpr int kCoopGuestLevelCap = 50;

enum class CoopRole {
    None,
    Host,
    Client
};

const char *coopRoleName(CoopRole role);

struct CoopConfig {
    CoopRole role {CoopRole::None};
    std::string mode {"story"};
    std::string playerName;
    std::string preferredTag; // client: companion wanted; empty for any
    std::string build;        // must match the peer's exactly
    net::Fingerprint k1;
    net::Fingerprint k2;
    int maxClients {2}; // Story Mode: the host plus two companions
    // Host options (co-op design notes)
    bool hostOnlyTransitions {false}; // only the host's exit moves the party
    int partySeats {0};               // Free Mode host: guests shown as party members (partyseats.h); 0 off
    bool guestBrain {false};          // Free Mode host: a guest's character on auto-combat is fought for by the companion brain; off by default
    bool hostOnlyTrading {false};     // Story Mode: only the host may open stores
    bool hostOnlyScenes {true};       // only the host's character starts scripted conversations and cutscenes (both modes)
    bool noPause {false};             // "No pause in co-op"
    bool noStory {false};             // Suppress vanilla story scripts & cutscenes
    float pauseCooldown {0.0f};       // seconds between one player's pauses
    float enemyScaling {1.0f};        // strength of the per-player enemy curve; 0 off
    // Guest minigames (swoop races a guest starts, turrets the host hands over)
    bool guestMinigames {true};            // Free Mode: a guest may start a minigame from an NPC's prompt
    int guestRacePrize {100};              // credits a swoop race a guest finishes pays that guest
    bool guestMinigamesAffectStory {false}; // keep the story changes a guest's minigame scripts make (off: undone)
    // Host: every new player waits for the host's Accept / Decline (design,
    // "Handshake" step 4). Off in headless runs unless asked for; a player
    // rejoining with their rejoin token is let back in without asking.
    bool askToJoin {false};
    // Dedicated host (docs/dedicated_host.md): no local player. The host is not
    // a participant in ready checks, and the story driver (the guest longest
    // in the session) makes the choices in conversations and terminals.
    bool dedicated {false};
    bool requireK2 {false};
    // The session password. Host: guests must present it (empty: open).
    // Client: what is sent with the Hello.
    std::string password;
    // Client: optional preferred starting world zone ID (sent once on initial login).
    std::string startZone;
    // Client: where the rejoin token is kept so a restarted game can reclaim
    // its companion (coop_rejoin.json next to reone.cfg), and what names the
    // session it belongs to (the join code, or the host address). Either empty
    // keeps the token in memory only.
    std::filesystem::path rejoinStore;
    std::string sessionKey;
    std::string dialAddress;
    uint64_t rejoinTokenOverride {0};
};

/** How long a saved rejoin token stays good. */
constexpr int64_t kRejoinTokenLifetimeSeconds = 365LL * 24 * 60 * 60;

/**
 * The client's saved rejoin tokens, one per session and player name. The host
 * keeps the matching table in memory, so a token only works for the host
 * process that issued it; a stranger who reuses the name does not have it.
 * Expired entries are dropped when read. `now` is Unix seconds.
 */
uint64_t loadRejoinToken(const std::filesystem::path &store, const std::string &sessionKey, const std::string &playerName, int64_t now);
void saveRejoinToken(const std::filesystem::path &store, const std::string &sessionKey, const std::string &playerName, uint64_t token, int64_t now);
void forgetRejoinToken(const std::filesystem::path &store, const std::string &sessionKey, const std::string &playerName);

/** What the command line asks for: --host, --join, --coop-mode and friends. */
struct CoopLaunch {
    CoopRole role {CoopRole::None};
    uint16_t port {0};    // host: UDP port to listen on (0 with a join code: P2P only)
    std::string address;  // client: host "ip:port"
    std::string code;     // client: a join code instead of an address
    std::string service;  // the join-code service (--coop-server); a host with one gets a code
    bool relayOnly {false}; // ICE relay candidates only (TURN-forced tests)
    int askToJoin {-1};   // host: -1 follows the display (ask unless headless), 0 never, 1 always
    std::string mode {"story"};
    std::string playerName;
    std::string preferredTag;
    std::filesystem::path gamePath;
    std::filesystem::path k1Path; // empty unless --k1game
    std::filesystem::path k2Path; // empty unless --k2game
    std::filesystem::path executablePath;
    bool hostOnlyTransitions {false};
    int partySeats {0}; // --coop-party-seats
    bool guestBrain {false}; // --coop-guest-brain
    bool hostOnlyTrading {false};
    bool hostOnlyScenes {true};
    bool noPause {false};
    bool noStory {false};
    float pauseCooldown {0.0f};
    float enemyScaling {1.0f};
    // Dedicated host (docs/dedicated_host.md): Free Mode with no local player.
    bool dedicated {false};
    bool requireK2 {false};
    int maxPlayers {7};      // guests a dedicated host takes; its host seat is not a player
    std::string password;    // host: required of guests; client: sent with the Hello
    std::string startZone;   // client: --coop-start-zone preferred starting zone
    uint64_t rejoinTokenOverride {0};
};

/** A join request as the host's Accept/Decline prompt would show it. */
struct CoopJoinRequest {
    uint32_t clientId {0};
    std::string playerName;
    std::string companionTag;
};

/** Returns true to accept. The MVP default accepts everyone. */
using CoopJoinApprover = std::function<bool(const CoopJoinRequest &)>;

/** Opens a new client transport for a reconnect after a drop, or null with error set. */
using CoopTransportFactory = std::function<std::unique_ptr<net::ITransport>(std::string &error)>;

/**
 * A co-op session in Story Mode (design note coop_net).
 *
 * Host: runs the full single-player simulation untouched. Between ticks it
 * applies the input commands its clients sent, after validating each
 * against that client's creature; after each tick it sends every client a
 * delta snapshot of the replicated state.
 *
 * Client: a thin viewer. It loads the host's module from its own install,
 * runs no scripts and no simulation, binds its copy of each object to the
 * host's id, applies snapshots on its own ticks and interpolates between
 * them through Game::tickAlpha(). Its player sends commands.
 *
 * With no session, Game behaves exactly as single-player.
 */
class TestCoopSession;

class CoopSession {
public:
    CoopSession(Game &game, CoopConfig config, std::unique_ptr<net::ITransport> transport);
    ~CoopSession();

    CoopRole role() const { return _config.role; }
    bool isHost() const { return _config.role == CoopRole::Host; }
    bool isSandboxHost() const { return isHost() && _sandboxHostActive; }
    constexpr bool pauseDisabled() const { return true; }
    bool sandboxNoStory() const {
        return isHost() ? (_config.noStory || _config.dedicated || _sandboxHostActive)
                        : (isClient() && (_config.noStory || _clientNoStory));
    }

    /** Free Mode loot taken by each guest; persisted in the host's saves (CoopLootLedger::kSaveFileName). */
    CoopLootLedger &lootLedger() { return _lootLedger; }
    const CoopLootLedger &lootLedger() const { return _lootLedger; }
    bool isClient() const { return _config.role == CoopRole::Client; }
    uint32_t appliedTick() const { return _appliedTick; }

    // Game hooks

    /** Once per frame: transport events and messages. */
    void pollNetwork();
    /** Host, before each simulation tick: apply queued client commands. */
    void beforeTick();
    /** Host, after each simulation tick: slots, then snapshots. */
    void afterTick();
    /** Client, on each of its own ticks: apply received snapshots. */
    void clientTick(float dt);
    /** Client, per frame: interpolate replicated transforms. */
    void present(float alpha);
    /** Both: the area's GIT objects exist and no script has run yet. */
    void onModuleStructureLoaded();
    /** Client: a world click turns into a command. True when consumed. */
    bool interceptClick(const std::shared_ptr<Object> &object);
    /** Host: a visual effect started; replicated with its target. */
    void onVisualEffectBegin(const std::shared_ptr<VisualEffectPresenter::Request> &request);
    /** Host: every guest within `radius` metres of `position` (0: the whole area) hears `resRef` (GUIDE-4). */
    void onSoundAt(const std::string &resRef, const glm::vec3 &position, float radius, int gainPercent);
    /** Host: a projectile left a weapon. */
    void onProjectileFired(const Creature &attacker, const Object &target, bool offhand, bool miss);
    /** Host: a combat attack or deflection landed (for client 3D audio sync). */
    void onCombatHit(const Creature &attacker, const Object &target, const glm::vec3 &hitPos,
                     bool ranged, bool landed, bool deflected, bool parried, bool crit);
    /** Host: Throw Lightsaber was activated (for client boomerang blade sync). */
    void onSaberThrow(const Creature &thrower, const std::vector<std::shared_ptr<Object>> &targets);
    /** Host: Force Lightsabers activated/cleared (for client orbiting blade sync). */
    void onForceBlades(const Creature &caster, uint8_t bladeCount, float durationSec);
    int clientForceBladeCount(uint32_t localCreatureId) const;
    /** Host: replicate an NPC positional .ssf voice cue + styled overhead combat line to all clients. */
    void hostBroadcastCreatureBark(uint32_t hostObjectId, int soundEntry, int styleCode,
                                   float duration, const std::string &text);
    /** Host: throttled situational bark hook fired from native Creature::bark in combat. */
    void hostNotifyAutoCombatBark(const Creature &creature, resource::SoundSetEntry entry);
    /** FORCE-3: Host -> client sync for Guardian Aura ground ring visual & first-entry floating text. */
    void hostBroadcastGuardianAuraVisual(const Creature &creature, bool active);
    void hostBroadcastAuraFloatingText(const Creature &creature, const std::string &label);
    /** FORCE-4: Host -> client sync for armed Force-Empowered Casting mask. */
    void hostBroadcastEmpowerMask(const Creature &creature);
    /** PROG-2: Host callbacks when a player spends a Destiny Point or an Enemy Point is consumed. */
    void onDestinySpend(Creature &caster, const std::string &mode, uint32_t targetId, float distance, bool targetAlive);
    void onDestinyEnemyPointConsumed(const Creature &victim, const Creature &attacker);
    /** Host: replicate synchronized world time (hour 0..24, cycleSec, enabled) to clients. */
    void hostBroadcastWorldClock(float hour, float cycleSeconds, bool enabled);
    /** Host: warn clients of an impending update restart so they hold connection instead of disconnecting. */
    void prepareForServerRestart(int etaSeconds, const std::string &reason);
    bool isReconnectingToHost() const { return isClient() && _reconnecting; }
    bool isServerRestarting() const { return _serverRestarting && _reconnecting; }
    const std::string &serverRestartMessage() const { return _serverRestartMessage; }
    /**
     * Host: a conversation is starting (Game::startDialog). Right after a module load, while a
     * guest is still loading that module, it waits (true: not started now) until every guest
     * has its first state or kConversationHoldSeconds pass, so nobody misses its first line.
     */
    bool holdConversation(const std::shared_ptr<Object> &owner, const std::string &resRef, const GlobalFade::DialogTicket &admission);
    /** Host: a conversation waits for guests to load (statusJson "heldConversation"). */
    bool conversationHeld() const { return _heldConversation.active; }
    /** Host: a movie started; clients play the same one from their install. */
    void onMovieStarted(const std::string &name);
    /**
     * Host: a script jumped actor (JumpToLocation, JumpToObject and their
     * Action forms) from `from` to its new position. In Free Mode, a jump of
     * the host's leader in a shared scene takes the guests in the area along
     * (docs/guest_scenes.md).
     */
    void onScriptedJump(const Object &actor, const glm::vec3 &from, const glm::vec3 &to);
    /** Host: guests moved by scene jumps, and guests pulled out of sealed spots, this session. */
    uint64_t guestSceneJumps() const { return _guestSceneJumps; }
    uint64_t guestsPulledAlong() const { return _guestsPulledAlong; }
    /** Client: reputation tables received from the host and applied. */
    uint64_t reputationTablesApplied() const { return _reputationTablesApplied; }

    /**
     * The pause key (design, "Pause"): any player pauses for everyone and any
     * player resumes. A client asks the host. True when co-op handled it.
     */
    bool handlePauseKey();

    /**
     * Host: a player-initiated area exit (a transition trigger the leader
     * walked into, a transition door clicked). With clients present it
     * starts or joins the ready check instead, and returns true; the party
     * moves when the check passes. False: go ahead as single-player does.
     */
    bool interceptTransition(const std::string &module, const std::string &entry, uint32_t clickTrigger, uint32_t triggerer);

    /** Host: damage an enemy deals, scaled for the number of players. */
    int scaleEnemyDamage(const Object *attacker, const Object &target, int amount) const;

    /** Client: the container screen's buttons. True when the client handled them. */
    bool clientContainerTakeAll();
    bool clientContainerClose();
    bool clientContainerView() const { return isClient() && _clientViewing != 0; }

    void setJoinApprover(CoopJoinApprover approver) { _approver = std::move(approver); }

    /** Client: how to reach the host again after a drop (the AI keeps the companion meanwhile). */
    void setReconnect(CoopTransportFactory factory) { _reconnect = std::move(factory); }

    /** Party wipe: host, the party is down and not yet reloaded; client, the host is choosing. */
    bool partyDefeated() const { return isHost() ? _hostDefeated : _defeatShown; }

    /** Client test seam: close the connection with no Bye, as a lost network would. */
    void simulateDrop();

    /** Host: answer a pending join request (the Accept / Decline prompt, or the harness). */
    bool answerJoin(uint32_t clientId, bool accept);

    // Join codes and the Co-op screens

    /** The transport's join-code state; online false for a direct ip:port session. */
    net::OnlineStatus onlineStatus() const;
    /** Host: a new join code; the old one stops working. */
    void reissueCode();
    // Fork addition (coopforgetguest): let go of the record kept for a guest
    // who is not connected. True when there was one.
    bool hostForgetAbsentGuest(const std::string &name);

    /** Client: where joining stands, for the Connecting... screen. */
    enum class JoinProgress {
        Connecting,   // resolving the code, opening the connection, handshaking
        Waiting,      // welcomed; waiting for the host to accept or a companion to free up
        Joined,       // playing
        Reconnecting, // the connection dropped; trying to get back in
        Failed        // for good: failureMessage() says why
    };
    JoinProgress joinProgress() const;

    /** Host: the connected players, for the Co-op screen. */
    struct PlayerSummary {
        uint32_t clientId {0};
        std::string name;
        std::string companion; // tag of the companion they control; empty while waiting
        bool waiting {false};  // waiting for the host's Accept / Decline
    };
    std::vector<PlayerSummary> players() const;

    // Dedicated host (coopdedicated.cpp)

    bool dedicated() const { return _config.dedicated; }
    bool isDedicatedHostDummy(const Object &object) const;
    bool guestBrain() const { return _config.guestBrain; }
    /** Host: remove a player (the admin interface). False when no such client. */
    bool kick(uint32_t clientId);
    /** Host, dedicated: the client who makes story choices (see StoryDriverTracker); 0 for none. */
    uint32_t storyDriver() const { return _storyDrivers.driver(); }
    /** A sentence for the player: bad code, version mismatch, files mismatch naming the file, host full, timed out... */
    std::string failureMessage() const;

    /**
     * Host: a connected client controls this creature, so the party AI must
     * leave it alone (no follow, no combat orders). False once the client
     * drops: the AI takes the companion over until the player rejoins.
     */
    bool isPlayerControlled(uint32_t creatureId) const;

    /** Host: a player's stand-in (design item 12): outside the party, driven by its player. */
    bool isStandIn(uint32_t creatureId) const;

    /**
     * Host: a Shepard cameo (cameo.h) goes out to guests as a stand-in-like
     * entity (the same look, no owner). Forget it when it is removed.
     */
    void hostRegisterCameo(uint32_t creatureId);
    void hostForgetCameo(uint32_t creatureId);
    /** Host: a guest plays John Shepard in this module (the cameo yields to them). */
    bool hostGuestPlaysShepard(const std::string &module) const;
    /** An item a Story Mode stand-in carries or wears: never the party's, it goes with the stand-in. */
    bool isStandInItem(uint32_t itemId) const;

    /**
     * Host: a module snapshot (a save, or leaving the module) is about to be
     * taken, and has been. In between, stand-ins are gone and scaled enemies
     * carry their base hit points, so neither reaches the saved state.
     */
    void beginModuleSnapshot();
    void endModuleSnapshot();

    // Co-op completeness (coopinventory.cpp)

    /** Host: a one-line bark on the host's HUD; clients show it too. */
    void onBark(const std::string &text, float duration);
    // Text chat and pings (coopchatsession.cpp). The host validates and relays; a client shows what it is sent.

    /** Say a line to everyone, or to the team (Free Mode). The host's own line and a client's request. False: not connected or nothing to send. */
    bool chatSay(const std::string &text, net::ChatChannel channel = net::ChatChannel::All);
    /** Say a line on a specific MMO channel (Global, Planet, Local, Party). */
    bool chatSayMmo(MmoChatChannel channel, const std::string &text);
    /** Host: route a real combat log event into MmoChatChannel::Combat for nearby / party players. */
    void hostSendCombatLog(const Creature *attacker, const Object *target, const std::string &text);
    void hostSendCombatLog(const Creature *attacker, const Object *target, const std::string &text,
                           conditionfeedback::Label label);
    struct OutboundClusterChat {
        uint64_t seq {0};
        uint32_t sender {0};
        std::string name;
        uint8_t colour {0};
        MmoChatChannel channel {MmoChatChannel::Global};
        std::string text;
        uint32_t phaseId {0};
        uint32_t senderGuest {0};
        uint32_t senderGeneration {0};
        uint32_t senderParty {0};
    };
    /** Host/sandbox: drain cross-shard outbound chat lines (Global, Planet, Party) for cluster relay. */
    std::vector<OutboundClusterChat> takeOutboundClusterChat();
    /** Host/sandbox: inject a cross-shard relayed MMO message locally and to matching clients on this shard. */
    void hostInjectMmoChat(MmoChatChannel channel, const std::string &name, uint8_t colour,
                           const std::string &text, const std::string &targetPlayer = {});
    /** Mark a point, or an object (a local object id on a client; the host then uses the object's own position), for everyone to see. */
    bool pingAt(const glm::vec3 &point, uint32_t objectId = 0);
    /** Host: stop or allow a player (by name) to chat and ping. */
    bool chatMute(const std::string &name, bool muted);
    ChatLog &chatLog() { return _chatLog; }
    /** Client/local: display a local refusal notice + [Server] chat line without server roundtrip. */
    void notifyLocalRefusal(const std::string &text);
    const std::string &lastNotice() const { return _lastNotice; }
    PingBoard &pingBoard() { return _pingBoard; }
    CoopChatPolicy &chatPolicy() { return _chatPolicy; }
    /** Seconds on the clock the chat log and ping board run on. */
    double chatNow() const;

    /** Host: hand a story terminal or console to a player, or take it back ("Hand over terminal"). */
    bool handOver(uint32_t clientId, uint32_t objectId, bool on);

    // Minigames (swoop races, turrets). The host simulates; a guest who owns the running
    // minigame steers it with MiniGameControl messages.

    /** Host: give the running minigame (a turret, usually) to a guest, or take it back with on false. */
    bool handMiniGame(uint32_t clientId, bool on);
    /** Host: the game started / ended a minigame; the session decides who drives it and what its end means. */
    void onMiniGameStarted(MinigameType type, const std::string &module);
    void onMiniGameEnded(const MiniGameSession &session);
    /** Host: a guest drives the running minigame, so the host's own keys are ignored. */
    bool miniGameRemoteOwned() const { return isHost() && _miniGame.remoteOwned(); }
    /** Host: once per minigame tick, before the simulation reads its input. */
    void applyMiniGameInput(MiniGameInput &input);
    const CoopMiniGame &miniGame() const { return _miniGame; }
    /** Client: the newest state of the running minigame the host sent (active false once it ended). */
    const net::MiniGameState &miniGameState() const { return _miniGameState; }
    /** Client: send the owner's input; false unless this player drives the running minigame. */
    bool clientSendMiniGameControl(net::MiniGameControl control);
    bool clientQuitMiniGame();
    /** Client: the host's states, for drawing the running minigame. */
    MiniGameReplay &miniGameReplay() { return _miniGameReplay; }
    /** Client: the result line drawn over a minigame that has just ended, while it is held on screen. */
    const std::string &clientMiniGameBanner() const {
        static const std::string none;
        return isClient() && (_miniGameResultHold > 0.0f || _moduleHeldForResult) ? _miniGameResult : none;
    }
    /** Client: this player drives the running minigame. */
    bool clientOwnsMiniGame() const;
    /**
     * Client, once a tick: the owner's local input goes to the host as MiniGameControl (one-shot
     * aim deltas are then spent); nothing is sent for a minigame this player only watches.
     */
    void clientMiniGameInput(MiniGameInput &input, glm::vec2 rateStep = glm::vec2(0.0f));
    /** Host: a sound the running minigame played; it goes out with the next state. */
    void onMiniGameSound(const std::string &resRef);
    /** Client: the host's minigame sounds received since the last call. */
    std::vector<std::string> takeMiniGameSounds();
    /** Client: the owner's turret aim drawn ahead of the sampled state by the aim not yet used on the host. */
    void clientPredictMiniGame(net::MiniGameState &sample);
    /** Host: the running minigame's scripts animated an actor; it goes out with the next state. */
    void onMiniGameAnimation(size_t actor, const std::string &name, uint8_t flags);
    /** Client: the host's animations received since the last call, in order. */
    std::vector<net::MiniGameAnimation> takeMiniGameAnimations();
    /** The co-op side of the running minigame, for the harness (coopmg). */
    boost::json::object miniGameJson() const;

    /** Client: the action bar used an item from the shared inventory. True when co-op handled it. */
    bool clientUseItem(const std::shared_ptr<Item> &localItem, uint32_t targetHostId);
    /** Client: the equipment screen put an item in a slot of the companion (null clears it). */
    bool clientEquip(const std::shared_ptr<Item> &localItem, int slot);
    /** Client: the host's sheet allows a level-up now (a level is due, within the host's level). */
    bool clientMayLevelUp() const;
    /** Client: the level-up screens finished: the host checks and applies the choices. */
    bool clientLevelUp(const CreatureAttributes &before, const CreatureAttributes &after, int clazz);
    /** Client: the host id of a local copy of a shared inventory item, 0 for none. */
    uint32_t clientHostItemId(uint32_t localItemId) const;

    // Free Mode (coopfree.cpp)

    bool freeMode() const { return _config.mode == "free"; }
    bool isMmoFreeMode() const { return freeMode() || sandboxNoStory() || _config.dedicated; }
    bool hidePartySelection() const { return isClient() || (isMmoFreeMode() && _config.partySeats == 0); }
    /** Host: a container screen opened on the host (Free Mode keeps a copy of what it held for the guests). */
    void onContainerOpened(const Object &container);
    /** Host, Free Mode: the named guest (or, with no name, every guest now viewing this container) has its own
     *  copy of it marked taken, so what the host takes from it for the player is not also there for them. Returns
     *  those guests' names. Called only by the takefrom console command, before it moves anything. */
    std::vector<std::string> hostClearGuestLoot(const Object &container, const std::string &guest = std::string());
    /** The guests the HUD lists (Free Mode): the host sees all, a guest the others. */
    std::vector<net::GuestRosterEntry> guestList() const;
    /**
     * Host, Free Mode: the guest characters that hold a party seat (the
     * partySeats option, partyseats.h), in the order their players joined.
     * Only characters standing in the world now; one away for a scene keeps
     * its seat but is not in this list.
     */
    std::vector<std::shared_ptr<Creature>> partySeatGuests() const;
    /** Host, Free Mode: party seats taken by a connected guest, present or away. */
    int partySeatsTaken() const;
    /** Client: answer the store or minigame prompt the host offered. */
    bool clientAnswerOffer(bool yes);
    /** Client: its own Pazaak game (a prompt's) ended; the credits won or lost go to the host. */
    void clientPazaakFinished(bool won, int wager);
    /** Host: the creature a handed-over terminal session speaks as (GetPCSpeaker), 0 for the host's own. */
    uint32_t pcSpeaker() const { return _pcSpeaker; }
    /** Client: a reply row in the host's terminal session this player operates. True when co-op handled it. */
    bool clientPickReply(int row);
    /** Harness: show the prompts (Accept / Decline, store) in a headless run, for screenshots. */
    void setForcePrompts(bool force) { _forcePrompts = force; }
    /** Client: the target menu's action on the selected object, as a command. True when co-op handled it. */
    bool clientContextAction(const ContextAction &action, const std::shared_ptr<Object> &target);
    /**
     * Host: the object a door or trigger script sees as the one entering or
     * opening. A player-controlled creature (a companion, stand-in or guest)
     * counts as the PC, as the party leader does in KotOR 2, so scripts that
     * test GetFirstPC fire for it. A script that names the creature's tag
     * (GetTag(GetEnteringObject()) == "t3m4") sees the creature itself.
     */
    uint32_t scriptActor(uint32_t objectId, const std::string &script = std::string()) const;
    /**
     * Host, option hostOnlyScenes: a player's creature (not the host's own) entering or
     * clicking a trigger whose script starts a conversation or a cutscene does not run it;
     * the scene starts when the host's character arrives.
     */
    bool hostHoldsScene(uint32_t objectId, const std::string &script) const;
    /** Client: the host says this local creature is in combat. */
    bool clientInCombat(uint32_t localId) const;
    /** The host's combat queue for a creature this client sees (net::QueueEntry slots), empty when none. */
    std::vector<net::QueueEntry> clientQueue(uint32_t localId) const;
    /**
     * Host, Free Mode (fork addition): hand a guest one item (the whole stack) from the
     * host's own inventory. who is the player's name or client id; which is an item
     * template or tag. Returns an empty string, or why nothing was given.
     */
    std::string hostGiveToGuest(const std::string &who, const std::string &which);
    std::string hostTakeFromGuest(const std::string &who, const std::string &which);
    struct HostPackEvent {
        std::string guest;
        std::string kind;
        std::string tpl;
        std::string name;
        int slot {-1};
    };
    /** Host (fork addition): opt a guest seat into the host's native Inventory / Equipment portrait & transfer UI. */
    bool hostSetPackManageable(const std::string &who, bool on);
    std::vector<std::shared_ptr<Creature>> packManageableGuests() const;
    bool isPackManageableGuest(uint32_t creatureId, std::string *guestPlayerName = nullptr) const;
    bool hostTransferMenuItem(uint32_t guestCreatureId, const std::shared_ptr<Item> &item, bool toGuest);
    bool hostRecordGuestEquipChange(uint32_t guestCreatureId, int slot,
                                    const std::shared_ptr<Item> &beforeItem,
                                    const std::shared_ptr<Item> &afterItem);
    std::vector<HostPackEvent> takeHostPackEvents(const std::string &who = std::string());
    /**
     * Host (fork addition): mark a guest as one the host talks to by clicking their
     * character, as with a party member. Off for every guest unless set; a program
     * that drives a seat from outside sets it for its own seat. Returns false when
     * there is no such player.
     */
    bool hostSetTalkable(const std::string &who, bool on);
    /** Host: the host clicked `creature`. True when it was a talkable guest or registered cantina legend, whose request to talk is then counted. */
    bool hostTalkClick(const Creature &creature);
    struct LegendNpc {
        uint32_t creatureId {0};
        std::string tag;
        std::string name;
        std::string module;
        uint32_t talkRequests {0};
    };
    void hostRegisterLegend(uint32_t creatureId, std::string tag, std::string name, std::string module);
    const std::vector<LegendNpc> &hostLegends() const { return _legends; }
    /** Host test seam: a guest's credits. */
    bool setGuestCredits(uint32_t clientId, int credits);
    /** Host, Free Mode: the player whose seated character is `guestId`, and that character's own credits. */
    std::optional<std::pair<std::string, int>> hostGuestPurse(uint32_t guestId) const;
    /**
     * Host, Free Mode: add `delta` to a guest character's own credits (named by
     * its player). A loss takes no more than it holds. Returns what was moved.
     */
    int hostMoveGuestCredits(const std::string &player, int delta);
    /**
     * Host, Free Mode (fork addition): awaken a guest character's Force sensitivity (`FeatType::ForceSensitive` = 116),
     * grant a starting Force power (`spellId`), ensure at least `baseFp` base Force Points, refill their Force pool,
     * and persist the updated `GuestCharacter` + `CharacterSheet` immediately. Returns empty string on success.
     */
    std::string hostAwakenGuest(const std::string &who, int spellId, int baseFp, boost::json::object &out);
    /**
     * Host, Free Mode (fork addition): establish or clear a Persistent Galaxy hired-companion Force-Bond (Tiers 0..10)
     * between creatures `aRef` and `bRef` without altering single-player companion behavior.
     */
    std::string hostSetForceBond(const std::string &aRef, const std::string &bRef, int tier, boost::json::object &out);
    /**
     * Host, Free Mode (fork addition): atomically transfer credits between the party purse and a guest's purse
     * (`deltaToGuest > 0` pays the guest from party gold; `< 0` pays the party from the guest's credits), clamped
     * strictly by what the paying side holds so total credits are conserved without touching cheat flags.
     */
    std::string hostSettleWager(const std::string &who, int deltaToGuest, boost::json::object &out);
    /**
     * Host, Free Mode (fork addition): atomic selection-free dedicated sandbox operations
     * (`init_host`, `spawn`, `grant`, `move`, `revive`, `redirect`, `set_faction`, `kill`).
     */
    std::string hostSandboxOp(const std::vector<std::string> &args, boost::json::object &out);
    /** Structured MMO Raid/Ward/Primer/Party/PvP HUD overlay state (pushed from dedicated host). */
    struct CoopMmoPrimer {
        uint32_t hostTargetId {0};
        std::string label;
        float secondsLeft {0.0f};
    };
    struct CoopMmoHudState {
        bool active {false};
        bool bossActive {false};
        std::string bossName;
        int bossPhase {1};
        int bossMaxPhase {4};
        int bossHp {0};
        int bossMaxHp {1};
        bool bossWardActive {false};
        std::string objectiveTitle;
        std::string objectiveDetail;
        bool inSanctuary {false};
        uint32_t carrierHostId {0};
        std::set<uint32_t> partyHostIds;
        std::set<uint32_t> pvpHostileHostIds;
        std::map<uint32_t, std::pair<int, int>> fpByHostId;
        std::vector<CoopMmoPrimer> primers;
    };
    const CoopMmoHudState &mmoHudState() const { return _mmoHudState; }
    uint32_t resolveLocalEntityId(uint32_t hostObjectId) const;
    uint32_t resolveHostEntityId(uint32_t localObjectId) const;
    bool isRevivableCoopAlly(const Creature &creature) const;
    struct ClientReviveChannel {
        uint32_t rescuerHostId {0};
        uint32_t targetHostId {0};
        float progress {0.0f};
    };
    std::vector<ClientReviveChannel> activeReviveChannels() const;
    bool isTargetBeingRevived(uint32_t hostOrLocalTargetId) const;
    net::CommandReject hostStartRevive(Creature &rescuer, Creature &target);
    bool hostCancelReviveByRescuer(uint32_t rescuerId);
    bool clientRequestRevive(uint32_t targetHostId, bool active);
    void setAuthoritativeVault(bool enabled) { _authoritativeVault = enabled; }
    bool authoritativeVault() const { return _authoritativeVault; }
    /** Host: every XP award the party gets goes to each guest too (design, "XP: mirrors the host"). */
    void onPartyXP(int amount);
    /** Client identity / shard redirect helpers. */
    const std::string &playerName() const { return _config.playerName; }
    const std::string &password() const { return _config.password; }
    const std::string &dialAddress() const { return _config.dialAddress; }
    uint64_t clientRejoinToken() const { return _rejoinToken; }
    std::string takePendingRedirect();
    void flushClientGuestSave() const;
    /** Client: the character this player brings (made with character generation, or loaded). Saved locally and sent. */
    void clientSetGuest(const net::GuestCharacter &guest);
    /** Client: a guest character is needed and none is loaded yet. */
    bool clientNeedsGuest() const { return isClient() && freeMode() && !_guestSent; }
    /** Client: the store screen's buttons for a guest's store. True when co-op handled them. */
    bool clientStoreBuy(uint32_t localItemId);
    bool clientStoreSell(uint32_t localItemId);
    bool clientStoreClosed();
    bool clientStoreOpen() const { return isClient() && _storeView.store != 0 && _storeView.open; }
    const net::StoreView &storeView() const { return _storeView; }
    /** Client: the workbench or lab screen's buttons for a guest's bench. True when a request went out. */
    bool clientBenchOpen() const { return isClient() && _benchView.bench != 0 && _benchView.open; }
    const net::BenchView &benchView() const { return _benchView; }
    bool clientBenchUpgrade(uint32_t itemId, uint32_t partId);
    bool clientBenchRemove(uint32_t itemId, int slotIndex);
    bool clientBenchCraft(const std::string &resref, int material);
    bool clientBenchBreak(uint32_t itemId);
    bool clientBenchClose();
    /** Client: the bench screen's model (the view, its stand-in items, the last rejection). */
    GuestBenchScreen &benchScreen() { return _benchScreen; }
    /** Client: the local holder of the bench's stand-in items, or null. */
    std::shared_ptr<Object> benchHolder() const;
    /** Client: send one of the bench screen's requests. False when no bench is open. */
    bool clientBenchRequest(const BenchRequest &request);
    /**
     * Host, Story Mode: a guest's character has this item equipped now, so the host's own
     * bench leaves it alone (wearer: that player's name). Free Mode benches never share items.
     */
    bool hostItemWornByGuest(uint32_t itemId, std::string &wearer) const;
    /** Where this player's guest character file lives. */
    std::filesystem::path guestPath() const;

    /**
     * Carry out the area's pending object removals now. Area::update does it
     * on the host; a client never updates its area, so it flushes them.
     */
    static void flushDestroyedObjects(Area &area);

    // Client input

    /** Send a command for the controlled creature. Returns its sequence number. */
    uint32_t submitCommand(net::Command command);
    uint32_t controlledHostId() const {
        return _slot.status == net::SlotStatus::Assigned || _slot.status == net::SlotStatus::StandIn ||
                       _slot.status == net::SlotStatus::Guest
                   ? _slot.creatureId
                   : 0;
    }
    /** Client: a host id from a host id or a tag of a replicated object. */
    uint32_t resolveHostId(const std::string &idOrTag) const;
    std::shared_ptr<Object> localObjectForHost(uint32_t hostId) const;

    // Harness

    /** A character the map marks beyond the local party (design note p2_ui). */
    struct MapMarker {
        std::shared_ptr<Object> object;
        bool player {false}; // a player's character; else a party member
        uint8_t colour {0};  // the player's chat colour index (players only)
    };
    /**
     * Host: the characters connected clients control. Client: the host's
     * party and the players' characters, less the one this client controls.
     */
    std::vector<MapMarker> mapMarkers() const;

    /** A creature a player plays, for name tags and the HUD portraits of guest characters. */
    struct Presence {
        std::shared_ptr<Object> object;
        std::string name;
        uint8_t colour {0};    // the player's chat colour index
        bool own {false};      // the creature this screen's player controls
        bool outsideParty {false}; // a stand-in or guest character: gets a HUD portrait
    };
    /** Every player's character in the loaded area, on this screen's own objects. */
    std::vector<Presence> presences() const;
    /** Fill a creature's look for the wire: the player (if any), and a stand-in's whole look. */
    void hostFillLook(const Creature &creature, net::EntityLook &look) const;

    boost::json::object statusJson() const;
    /** Client: every replicated object as its host state and local binding. */
    boost::json::object dumpJson() const;
    /** Last command result the host sent for a sequence number. */
    const net::CommandResult *commandResult(uint32_t seq) const;

    /** Answer the running ready check (host or client). False when none runs. */
    bool answerReady(bool ready);
    /** Host: move the party now. */
    bool forceTransition();
    /** Client: a session request (Ready, Pause, TakeItem, CloseContainer, PickSlot). */
    uint32_t submitRequest(net::CommandType type, uint32_t target, int32_t param, const std::string &item = std::string());
    /** Client: host id of the local copy of an item in the open container. */
    uint32_t hostItemId(uint32_t localItemId) const;

private:
    struct HostClient {
        net::ConnectionId connection {0};
        uint32_t clientId {0};
        std::string name;
        std::string address;
        bool welcomed {false};
        bool slotRequested {false};
        bool slotAnswered {false};
        std::string preferredTag;
        net::SlotAssign slot;
        uint32_t moduleGeneration {0};
        uint32_t loadedGeneration {0}; // the module visit this client acknowledged a state of: it has loaded it
        CoopRateLimiter limiter;
        std::deque<net::Command> pending;
        uint32_t violations {0};
        bool sawCommand {false};
        uint32_t lastCommandSeq {0}; // commands arrive in order, so a seq at or below this is a replay
        uint64_t commandsAccepted {0};
        uint64_t commandsRejected {0};
        std::map<uint8_t, uint64_t> rejectCounts;
        struct BusyMove {
            uint32_t seq;
            uint32_t actor;
            uint32_t hostTick;
            const char *source;
        };
        std::optional<BusyMove> lastBusyMove;
        uint64_t snapshotsSent {0};
        uint64_t snapshotBytes {0};
        uint64_t maxSnapshotBytes {0};
        uint64_t fullSnapshotBytes {0};
        uint32_t viewing {0}; // container this client has open
        std::vector<net::ContainerItem> viewSent;
        uint32_t insideExit {0}; // transition trigger the client's creature stands in
        uint32_t readySent {0};  // ready check id + state last sent
        net::ReadyState readyStateSent {net::ReadyState::Idle};
        uint16_t readySecondsSent {0};
        // N3: the snapshots sent since the last one the client acknowledged,
        // each as the client will hold it once decoded (the delta base).
        struct Sent {
            uint32_t tick {0};
            std::map<uint32_t, net::EntityState> entities;
            net::WorldState world;
        };
        std::deque<Sent> history;
        uint32_t ackedTick {0};
        uint32_t lastFullSnapshotTick {0};
        std::chrono::steady_clock::time_point connectedAt {std::chrono::steady_clock::now()};
        std::map<uint32_t, uint8_t> animSerials;
        std::chrono::steady_clock::time_point lastSnapshotSent;
        uint64_t acks {0};
        uint64_t resends {0};
        uint64_t rejoinToken {0};
        bool trusted {false};  // came back with the token of a join the host approved: no prompt
        bool replaced {false}; // dropped because the same player reconnected: its token stays
        bool approved {false}; // the host let this player in (see hostMarkApproved)
        uint64_t requestOrder {0}; // when its join request's message arrived (slot request, Free Mode character)
        enum class Approval {
            None,
            Pending,
            Accepted,
            Declined
        };
        Approval approval {Approval::None};
        std::string approvalTag;  // the companion the prompt names
        std::string approvalName; // and its display name
        // Stand-in (design item 12): the host id of this player's stand-in, 0
        // while there is none, and its hit points when it last went away in
        // this module visit (a conversation, a save), so a respawn keeps wounds.
        uint32_t standIn {0};
        int standInHp {0};
        // Where this player's character (stand-in or guest) stood when it last went away for
        // a scene or a save in this module visit, and where the leader stood then: it comes
        // back there while that spot still joins the leader (docs/guest_scenes.md).
        struct AwaySpot {
            bool valid {false};
            glm::vec3 position {0.0f};
            float facing {0.0f};
            glm::vec3 leader {0.0f};
        };
        AwaySpot away;
        net::SlotAssign slotSent; // the slot as this client was last told it
        bool slotSentValid {false};
        // Completeness: the inventory and sheet this client was last sent,
        // and the story terminals the host handed it.
        std::vector<uint8_t> inventorySent;
        std::vector<uint8_t> sheetSent;
        std::set<uint32_t> handedOver;
        // Free Mode: the guest's own character, its creature in this module
        // (0 while away), the store it trades with, and what it was last sent.
        bool guestReceived {false};
        uint32_t guestId {0};
        // Fork addition: the host talks to this guest by clicking their character; how often they have.
        bool talkable {false};
        bool packManageable {false};
        uint32_t talkRequests {0};
        uint32_t storeOpen {0};
        uint32_t storeMerchant {0};
        std::vector<uint8_t> storeSent;
        // The workbench or lab this player has open (either mode), and what it was last sent.
        uint32_t benchOpen {0};
        net::BenchKind benchKind {net::BenchKind::Workbench};
        std::vector<uint8_t> benchSent;
        uint64_t miniGameIgnored {0}; // minigame inputs from this player that nobody was listening for
        std::vector<uint8_t> guestSent;
        // Last opt-in vendor operation, scoped to this live connection.
        boost::json::object vendorCredits;
        uint64_t guestSyncTick {0};
        bool levelFloorChecked {false};
        net::Offer offer;          // the prompt this guest has open, or answered with yes (Pazaak)
        bool pazaakPlaying {false};
        uint32_t terminalControl {0}; // the handed-over terminal whose session this guest runs now
        uint64_t terminalStartTick {0};
        std::vector<uint8_t> reputationSent; // the reputation table this client was last sent
        std::vector<uint8_t> mapSent;        // the shared-map message this client was last sent
        uint32_t phaseId {0};                // instance phase (0 = global/shared; >0 = private/party ship phase)
        std::vector<uint8_t> rosterSent;     // per-client phased guest roster last sent
        // Direct steering (net::Steer): the movement keys as last received,
        // applied each tick until a stop or until they stop coming.
        net::Steer steer;
        bool steerSeen {false};
        uint64_t steerTick {0};     // host tick the last moving update arrived
        bool steerApplied {false};  // the creature moved under steering last tick
        CoopRateLimiter steerLimiter;
        uint64_t steersReceived {0};
        uint64_t steersDropped {0};  // over the rate, stale or for a creature that is not theirs
        uint64_t steersStale {0};
        uint64_t steersRateLimited {0};
        uint64_t steersForeign {0};
        std::map<std::string, uint64_t> steerRefused; // ticks a steer could not move the creature, by reason
        uint64_t steerTicks {0};     // ticks a creature moved under steering
        uint64_t slotResendTick {0}; // the last time a stale actor id made the host repeat the slot
        // Stand-ins this player had earlier in this module visit: a steer or
        // command still naming one (in flight across a respawn) is for the new one.
        std::vector<uint32_t> pastStandIns;
        // Who this player's stand-in is (coopcast.h), decided once per module
        // visit, and the template it was built from (empty for a clone).
        CoopCastChoice cast;
        std::string castModule;
        std::string castTemplate;
        int castLevel {0};
        std::set<std::string> shepardPlanets; // planets the generic character has greeted this player on
        uint64_t aoiCulled {0};
        uint32_t lastAoiCulled {0};
        std::set<uint32_t> aoiVisibleIds;
        std::string activeTitle;
    };

    struct Replica {
        net::EntityState state;
        uint32_t localId {0};
        net::Vec3 previousPosition;
        float previousFacing {0.0f};
        bool interpolate {false};
        bool spawned {false}; // created by the client from its template
        // The clip: the host tick its time was sent for, whether the local model plays it, and
        // the tick a late start was last tried (a model that was not ready when it came).
        uint32_t animTick {0};
        bool animShown {false};
        uint32_t animTried {0};
        glm::vec3 velocity {0.0f};
        uint32_t velocityTick {0};
    };

    struct ClientProjectile {
        std::unique_ptr<Projectile> projectile;
        float age {0.0f};
    };

    struct ClientFlyingSaber {
        std::shared_ptr<scene::ModelSceneNode> node;
        uint32_t throwerHostId {0};
        std::vector<uint32_t> targetHostIds;
        std::vector<glm::vec3> fallbackPoints;
        float elapsed {0.0f};
        float duration {1.94f};
    };

    struct ClientForceBlades {
        std::vector<std::shared_ptr<scene::ModelSceneNode>> nodes;
        uint8_t count {0};
        float remaining {0.0f};
        float phase {0.0f};
    };

    Game &_game;
    CoopConfig _config;
    std::unique_ptr<net::ITransport> _transport;
    CoopJoinApprover _approver;
    CoopTransportFactory _reconnect;

    // Host
    std::map<net::ConnectionId, HostClient> _clients;
    uint32_t _nextClientId {1};
    uint32_t _generation {0};
    // The module the clients were last told about. Held weakly, not by
    // address: a new module can be allocated where the old one was freed,
    // and an address compare then misses the change.
    std::weak_ptr<Module> _hostModule;
    bool hasHostModule() const { return !_hostModule.expired(); }
    std::map<uint32_t, std::string> _hostKeys; // host id -> load key
    /** Players who dropped: name -> the companion tag they get back on rejoin. */
    std::map<std::string, std::string> _reservations;
    /**
     * A rejoin token handed out this session. Holding one proves who a player
     * is; it does not make them a member. Only a join the host actually let
     * in (approved) comes back trusted; a pending one comes back pending.
     */
    struct RejoinToken {
        std::string name;
        bool approved {false};
    };
    std::map<uint64_t, RejoinToken> _rejoinTokens;
    /** The order tokens were issued in, oldest first, for evicting when the table is full. */
    std::deque<uint64_t> _rejoinTokenOrder;
    // Join requests waiting for the host's Accept / Decline, oldest first, and
    // the one prompt up for them; prompts something else took down unanswered
    // (a screen change, a message box) are counted and asked again first.
    CoopJoinQueue _joinQueue;
    uint64_t _nextRequestOrder {1};
    std::chrono::steady_clock::time_point _joinClockStart {std::chrono::steady_clock::now()};
    double joinClock() const;
    /** Queue a client's pending join request (once), oldest first. */
    void hostQueueJoin(const HostClient &client);
    // Ready check (area exits)
    CoopReadyCheck _ready;
    uint32_t _nextReadyId {1};
    struct PendingExit {
        std::string module;
        std::string entry;
        uint32_t clickTrigger {0};
        uint32_t triggerer {0};
    };
    PendingExit _pendingExit;
    bool _hostReadyPrompted {false};
    uint32_t _readyOutcomeSent {0};
    // Pause
    std::string _pausedBy;
    bool _lastPaused {false};
    bool _shownPause {false};
    std::string _shownPausedBy;
    CoopPauseCooldown _pauseCooldown;
    // Enemy scaling: creature id -> base hit points before scaling, and the factor applied
    struct Scaled {
        int base {0};
        float factor {1.0f};
    };
    std::map<uint32_t, Scaled> _scaled;
    int _scalePlayers {1};
    CoopEnemyScale _scale;
    std::vector<net::NetEvent> _pendingEvents;
    struct HostVfx {
        uint32_t handle {0};
        std::shared_ptr<VisualEffectPresenter::Request> request;
    };
    std::vector<HostVfx> _hostVfx;
    uint32_t _nextVfxHandle {1};
    // A conversation held at a module load until guests have loaded (holdConversation).
    struct HeldConversation {
        bool active {false};
        bool hadOwner {false};
        std::weak_ptr<Object> owner;
        std::string resRef;
        GlobalFade::DialogTicket admission;
        std::chrono::steady_clock::time_point since;
    };
    HeldConversation _heldConversation;
    std::deque<HostPackEvent> _hostPackEvents;
    bool _releasingConversation {false};
    uint64_t _conversationsHeld {0};
    std::chrono::steady_clock::time_point _moduleChangedAt;
    bool hostGuestsLoading() const;
    void hostUpdateHeldConversation();
    // Stand-ins: stand-in id -> the solo character it copies
    std::map<uint32_t, uint32_t> _standInSource;
    // Stand-ins built from a template (a companion copy, a character of the
    // place): stand-in id -> the template, which the client builds it from too.
    std::map<uint32_t, std::string> _standInTemplate;
    std::set<std::string> _clientShepardPlanets; // client: planets the generic character has greeted on here
    std::string _standInPause; // why stand-ins are away now (status); empty when they may be out
    // Guest scenes (coopscene.cpp): the last host tick a shared scene was
    // running, whether one ran on the previous tick, and the counters.
    uint64_t _sceneTick {0};
    bool _sceneWasOn {false};
    uint64_t _guestSceneJumps {0};
    uint64_t _guestsPulledAlong {0};
    // Factions (coopscene.cpp): host, the table as last encoded and when it
    // was checked; client, the host's table, applied again after each load.
    std::vector<uint8_t> _reputationBytes;
    uint64_t _reputationCheckTick {0};
    std::optional<net::ReputationTable> _hostReputation;
    // Shared map (coopmap.cpp): host, the message as last encoded and when it
    // was checked; client, the host's latest, applied whenever its area is loaded.
    std::vector<uint8_t> _mapBytes;
    uint64_t _mapCheckTick {0};
    std::optional<net::MapState> _hostMap;
    uint64_t _mapsApplied {0};
    uint64_t _reputationTablesApplied {0};
    struct SnapshotHp {
        int base {0};
        int current {0};
    };
    std::map<uint32_t, SnapshotHp> _snapshotHp;
    bool _inModuleSnapshot {false};
    // Free Mode: each container's contents when a player first opened it,
    // the copy every guest loots from.
    struct LootEntry {
        uint32_t item {0};
        std::string resref;
        std::string tag;
        uint16_t stack {1};
        bool plot {false};
        bool credits {false};
    };
    std::map<uint32_t, std::vector<LootEntry>> _lootBaseline;
    // What each guest took, per module and container, for the session: a
    // revisit restores it (object ids change, the ledger keys by tag and place).
    CoopLootLedger _lootLedger;
    std::string lootModule() const;
    std::string lootKey(const Object &container) const;
    // Free Mode, host: each guest's character by player name, kept current
    // from its creature, so it survives transitions, drops and rejoins.
    std::map<std::string, net::GuestCharacter> _guests;
    // Cross-epoch items (e.g. K1-only resrefs on a K2 shard) preserved across hostSyncGuest.
    std::map<std::string, std::vector<net::GuestItem>> _unloadedGuestItems;
    // The rejoin token each record belongs to. A name is only a label: the
    // record goes back to whoever holds that token, and retires with it.
    std::map<std::string, uint64_t> _guestOwners;
    /** Forget a guest's record (and, with \p loot, what it took). */
    void hostRetireGuest(const std::string &name, bool loot);
    /** Keep at most kMaxAbsentGuests records of players who are away. */
    void hostTrimAbsentGuests();
    /** Forget a token with everything tied to it: reservation, guest record, loot. */
    void hostRetireToken(uint64_t token);
    // Free Mode, client
    bool _guestSent {false};
    bool _moduleHeld {false}; // a ModuleInfo waiting for the guest character
    net::GuestCharacter _guest;
    net::StoreView _storeView;
    net::BenchView _benchView;
    // Minigames: who drives the running one, a request a guest made that has not started yet, and (client) the state sent.
    CoopMiniGame _miniGame;
    struct PendingMiniGame {
        uint32_t client {0};
        std::string module;
        StoryState story;
    };
    PendingMiniGame _pendingMiniGame;
    net::MiniGameState _miniGameState;
    uint32_t _miniGameControlSeq {0};
    MiniGameReplay _miniGameReplay;
    uint64_t _miniGameControlsSent {0};
    uint64_t _miniGameControlsAccepted {0}; // host: owner inputs used
    std::string _miniGameResult;            // client: the line shown when the last one ended
    std::vector<net::MiniGameAnimation> _miniGameAnimations; // host: for the next state; client: to play
    uint64_t _miniGameAnimationsDropped {0};
    MiniGameAimPrediction _miniGameAim;
    std::vector<std::string> _miniGameSounds; // host: for the next state; client: to play
    uint64_t _miniGameSoundsHeard {0};
    // Client: the finished minigame (and its result line) stays up this long before the
    // module the host moved on to is loaded.
    float _miniGameResultHold {0.0f};
    bool _moduleHeldForResult {false};
    std::shared_ptr<Object> _localStore;
    GuestBenchScreen _benchScreen;
    std::shared_ptr<Object> _benchHolder; // a local store shell holding the bench's stand-ins
    std::map<uint32_t, uint32_t> _storeLocal; // local store item id -> host item id
    // Dedicated host (coopdedicated.cpp)
    StoryDriverTracker _storyDrivers;
    ConversationFallback _conversationFallback;
    uint32_t _driverNoticed {0};
    uint64_t _guestSaves {0};
    std::vector<net::GuestRosterEntry> _roster;  // client: from the host
    std::vector<uint8_t> _rosterSent;            // host: the last list sent
    net::Offer _offer;                           // client: the prompt the host offered
    bool _offerPrompted {false};
    bool _guestPazaak {false};                   // client: its own Pazaak game from a prompt is on
    uint32_t _pcSpeaker {0};                     // host: a guest's creature running a handed-over terminal
    bool _clientTerminal {false};
    bool _forcePrompts {false};
    bool _steering {false};     // client: movement keys held, Steer updates going out
    float _steerTimer {0.0f};   // client: seconds since the last Steer went out
    float _steerFacing {0.0f};  // client: the direction last sent
    bool _steerRun {true};
    float _steerHeld {0.0f};    // client: seconds the keys have been held
    uint32_t _steerSeq {0};
    uint64_t _steerCommands {0}; // client: Steer messages sent
    uint64_t _inputDropped {0};  // client: ticks the keys were held with nothing to drive
    std::string _inputDroppedWhy;
    float _noControlNoticeTimer {0.0f};
    // Client: the creature this player controls is drawn from the newest
    // state received (not the jitter-delayed one), plus a short prediction
    // while the keys are held. Presentation only; the host stays authoritative.
    uint32_t _ownTick {0};
    uint32_t _ownId {0};
    net::Vec3 _ownPrevious;
    float _ownPreviousFacing {0.0f};
    bool _ownInterpolate {false};
    glm::vec2 _predictOffset {0.0f};
    bool _predictShown {false};
    float _ownSpeed {0.0f}; // measured from the host's states, m/s
    net::Vec3 _ownSpeedFrom;
    uint32_t _ownSpeedTick {0};
    uint64_t _ownEarly {0}; // states of the own creature shown ahead of the jitter buffer
    std::string _terminalRead;                   // client: the info-only terminal last opened here

    // Client
    enum class ClientState {
        Connecting,
        Handshaking,
        Joined,
        Rejected,
        Disconnected,
        Reconnecting
    };
    ClientState _clientState {ClientState::Connecting};
    net::ConnectionId _hostConnection {0};
    net::Welcome _welcome;
    net::Reject _reject;
    std::string _disconnectReason;
    net::SlotAssign _slot;
    net::ModuleInfo _module;
    uint32_t _loadedGeneration {0};
    bool _moduleLoaded {false};
    std::map<std::string, uint32_t> _localKeys; // load key -> local id
    std::map<uint32_t, std::string> _localKeyById;
    std::map<uint32_t, uint32_t> _carried; // host id -> local party creature from the previous module
    friend class TestCoopSession; // test/game/coopnet.cpp: drives the client side without a host

    NetIdMap _ids;
    std::map<uint32_t, Replica> _replicas; // host id -> replica
    // N3 snapshots: decoded states by host tick. _recon keeps recent ones as
    // delta bases; _buffer is the jitter buffer of states not yet applied;
    // _applied is the state the world shows now.
    struct Recon {
        uint32_t tick {0};
        std::map<uint32_t, net::EntityState> entities;
        net::WorldState world;
    };
    std::map<uint32_t, std::shared_ptr<const Recon>> _recon;
    std::map<uint32_t, std::shared_ptr<const Recon>> _buffer;
    std::shared_ptr<const Recon> _applied;
    std::deque<net::EventBatch> _eventQueue;
    uint32_t _playTick {0};
    int _delayTicks {2};
    float _jitter {0.0f};
    uint64_t _clientTicks {0};
    uint64_t _lastArrivalClientTick {0};
    uint32_t _lastArrivalTick {0};
    uint64_t _baseMissing {0};
    uint64_t _acksSent {0};
    // Reconnect after a drop
    uint64_t _rejoinToken {0};
    bool _everJoined {false};
    bool _reconnecting {false}; // from a drop until the host welcomes us back
    bool _lostShown {false};    // the "connection lost" popup went up
    bool _defeatShown {false};  // client: "Party defeated: the host is choosing..." is up
    bool _hostDefeated {false}; // host: the party is down and the host has not chosen yet
    bool _hostEnded {false};
    std::chrono::steady_clock::time_point _reconnectDeadline;
    std::chrono::steady_clock::time_point _nextReconnect;
    int _reconnects {0};
    net::WorldState _world;
    uint32_t _appliedTick {0};
    uint64_t _snapshotsApplied {0};
    uint64_t _snapshotsDropped {0};
    uint64_t _extrapolatedTicks {0};
    uint64_t _bytesReceived {0};
    uint32_t _nextSeq {1};
    std::deque<net::CommandResult> _results;
    std::map<uint32_t, std::shared_ptr<VisualEffectPresenter::Request>> _clientVfx; // by host handle
    std::vector<ClientProjectile> _projectiles;
    std::vector<ClientFlyingSaber> _flyingSabers;
    std::map<uint32_t, ClientForceBlades> _clientForceBlades; // by host entity id
    std::set<uint32_t> _clientGuardianAuras;                  // host entity ids showing golden Guardian Aura ring
    CoopReviveManager _reviveManager;
    std::vector<ClientReviveChannel> _clientRevives;
    void hostPushReviveEvents(const std::vector<ReviveEventOut> &events);
    uint32_t _unmatchedSpawns {0};
    uint32_t _spawnFailures {0};
    uint32_t _idsEqual {0};
    uint32_t _idsBoundByKey {0};
    uint32_t _hostMessageViolations {0};
    std::string _replicaDialog;
    net::ReadyCheck _clientReady;
    bool _clientReadyAnswered {false};
    uint32_t _clientReadyPrompted {0};
    uint32_t _clientViewing {0}; // host id of the container this client has open
    std::map<uint32_t, uint32_t> _clientItems; // local item id -> host item id
    net::SlotStatus _lastSlotStatus {net::SlotStatus::Waiting};
    uint32_t _lastSlotCreature {0};
    uint32_t _standInSpawns {0};
    // Completeness (client)
    std::map<uint32_t, uint32_t> _invLocal; // local item id -> host item id
    std::map<uint32_t, uint32_t> _invHost;  // host item id -> local item id
    int32_t _inventoryCredits {0};
    uint64_t _inventoryUpdates {0};
    net::CharacterSheet _sheet;
    bool _sheetValid {false};
    uint64_t _sheetUpdates {0};
    std::map<int, uint32_t> _equipHostIds; // slot -> host item id
    uint64_t _barksReceived {0};
    std::string _lastBark;
    uint64_t _barksSent {0}; // host
    CoopChatPolicy _chatPolicy; // host
    ChatLog _chatLog;
    PingBoard _pingBoard;
    uint64_t _chatsRelayed {0};  // host
    uint64_t _chatsRefused {0};  // host
    uint64_t _pingsRelayed {0};  // host
    uint64_t _chatsReceived {0}; // client
    uint64_t _nextClusterChatSeq {1};
    std::deque<OutboundClusterChat> _outboundClusterChat;
    std::chrono::steady_clock::time_point _chatEpoch {std::chrono::steady_clock::now()};
    std::string _hostMovieName;
    std::string _lastNotice;
    std::deque<std::string> _notices;
    uint64_t _creatureBarksReceived {0};
    std::chrono::steady_clock::time_point _lastGlobalAutoBark {};
    std::map<uint32_t, std::chrono::steady_clock::time_point> _lastAutoBarkByCreature;
    bool _restartingServer {false};
    std::string _restartByePayload;
    std::string _pendingRestartId;
    bool _serverRestarting {false};
    std::string _serverRestartMessage;
    // Dedicated hosts advertise a fresh, non-secret instance marker at Welcome.
    // Unlike a guest token, it never follows a character into a restored world.
    std::string _dedicatedBoot;
    bool _compareBootOnRejoin {false};
    bool _hostRestartedPendingModule {false};
    uint32_t _hostRestartRejoins {0};
    bool _authoritativeVault {false};
    bool _sandboxHostActive {false};
    bool _clientNoPause {false};
    bool _clientNoStory {false};
    bool _clientHostDedicated {false};
    bool _remoteModMenuActive {false};
    bool _startZoneSent {false};
    struct SandboxInteraction {
        uint32_t clientId {0};
        std::string player;
        uint32_t actorId {0};
        uint32_t targetId {0};
        std::string tag;
        std::string role;
        std::string action;
        int skill {-1};
        float distance {0.0f};
    };
    struct HostDestinyState {
        bool configured {false};
        bool point {false};
        bool enemyPoint {false};
        bool finalActive {false};
        double windowUntilSec {0.0};
        double finalCooldownUntilSec {0.0};
        double selfAdvantageUntilSec {0.0};
        uint32_t guardTargetId {0};
        double guardUntilSec {0.0};
        uint8_t skillMask {0};
        int allSavesBonus {0};
    };
    std::map<std::string, HostDestinyState> _destinyState; // lowercase player name -> Destiny state across reconnects
    double _destinyClockSec {0.0};
    struct HostAlignBoonState {
        sw5e::LightTier5Boon light {sw5e::LightTier5Boon::None};
        sw5e::DarkTier5Boon dark {sw5e::DarkTier5Boon::None};
        uint16_t masterySpell {0};
    };
    std::map<std::string, HostAlignBoonState> _alignBoonState; // lowercase player name -> lifetime Tier V boons
    std::map<uint32_t, std::string> _sandboxInteractables;
    std::deque<SandboxInteraction> _sandboxInteractions;
    std::map<uint32_t, double> _lastFreeRoamTransitionTime;
    CoopMmoHudState _mmoHudState;
    uint64_t _mmoHudUpdates {0};
    bool _isolateNewGuests {false};
    std::map<std::string, uint32_t> _expectedPhases; // lowercase player name -> instance phaseId
    void syncNoStoryState();
    std::string hostVendorCredits(const std::vector<std::string> &args, boost::json::object &out);
    void appendNoStoryTelemetry(boost::json::object &root) const;

    // Host
    void hostHandleConnected(const net::TransportEvent &event);
    void hostHandleDisconnected(const net::TransportEvent &event);
    void hostHandleMessage(HostClient &client, const std::vector<uint8_t> &data);
    void hostHandleHello(HostClient &client, const net::Hello &hello);
    void hostReject(HostClient &client, net::RejectReason reason, const std::string &detail);
    void hostViolation(HostClient &client, const std::string &what);
    void hostUpdateSlots();
    /** A companion held for a player who dropped: only that player, proving it with their rejoin token, may take it. */
    bool isReservedForOther(const std::string &tag, const HostClient &client) const;
    void hostIssueRejoinToken(HostClient &client);
    void hostForgetRejoinToken(const HostClient &client);
    /** The host let this client in (a companion, a stand-in, a guest character, or an Accept). */
    void hostMarkApproved(HostClient &client);
    /** May this client act in the session yet (Pause, Ready)? */
    bool hostApproved(const HostClient &client) const;
    void hostTakeControl(Creature &creature);
    int hostPlayerCount() const;
    bool showsPrompts() const;
    void bark(const std::string &text, float duration);
    float hostNow() const;

    // N2 flows (coopflows.cpp)
    net::CommandReject hostSessionCommand(HostClient &client, const net::Command &command, bool &handled);
    void hostCarryOutUse(HostClient &client, const net::Command &command, const CoopCommandTargets &targets);
    void hostOpenContainer(uint32_t clientId, const std::shared_ptr<Object> &container, uint32_t actor);
    void hostUpdateContainers();
    void hostSendContainer(HostClient &client, bool open);
    void hostStartReadyCheck(uint32_t initiator, const PendingExit &exit);
    void hostUpdateReadyCheck();
    void hostSendReady(HostClient &client, bool force);
    void hostPromptReady();
    void hostCheckClientExits();
    void hostUpdatePause();
    void hostUpdateScaling();
    // Stand-ins (coopstandin.cpp)
    uint32_t hostControlledId(const HostClient &client) const;
    net::SlotAssign hostEffectiveSlot(const HostClient &client) const;
    void hostSendSlot(HostClient &client, bool force);
    void hostUpdateStandIns();
    std::string hostStandInPause() const;
    std::shared_ptr<Creature> hostSpawnStandIn(HostClient &client, const Creature &source, int index);
    void hostDespawnStandIn(HostClient &client, bool remember);
    std::shared_ptr<Object> clientSpawnStandIn(Replica &replica);
    // Who a stand-in is (coopcast.h): the decision, what it rests on, the build.
    CoopCastInput hostCastInput(const HostClient &client) const;
    const CoopCastChoice &hostDecideCast(HostClient &client);
    std::shared_ptr<Creature> hostBuildCastStandIn(HostClient &client, const CoopCastChoice &cast, std::string &templ);
    int hostPartyLevel() const;
    void hostReleaseStandInIds(uint32_t id);
    // Completeness (coopinventory.cpp)
    net::CommandReject hostCompanionCommand(HostClient &client, const net::Command &command, bool &handled);
    void hostSendInventories();
    void hostSendSheets();
    void hostUsePlaceable(HostClient &client, const std::shared_ptr<Creature> &actor, const std::shared_ptr<Object> &target);
    void hostPromptHandOver(HostClient &client, const Object &object);
    // Minigames
    net::CommandReject hostMiniGameCommand(HostClient &client, const net::Command &command, bool &handled);
    net::CommandReject hostRequestGuestMiniGame(HostClient &client);
    void hostHandleMiniGameControl(HostClient &client, const net::MiniGameControl &control);
    void hostSendMiniGame(const net::MiniGameState &state);
    void hostBroadcastMiniGame();
    void hostPromptMiniGameHandOver();
    void clientHandleMiniGameState(const net::MiniGameState &state);
    void clientHandleInventory(const net::SharedInventory &inventory);
    void clientHandleSheet(const net::CharacterSheet &sheet);
    void clientHandleBark(const net::Bark &bark);
    void hostHandleChat(HostClient &client, const net::ChatSend &chat);
    void hostHandlePing(HostClient &client, const net::PingSend &ping);
    bool injectChat(MmoChatChannel channel, const std::string &name, uint8_t colour,
                    const std::string &text, const std::string &targetPlayer, uint32_t exactClient);
    void hostRelayChat(uint32_t sender, const std::string &name, net::ChatChannel channel, const std::string &text);
    void hostRelayPing(uint32_t sender, const std::string &name, const glm::vec3 &point, uint32_t objectId);
    void chatReceived(const net::ChatMessage &message);
    void pingReceived(const net::PingMarker &marker);
    // Free Mode (coopfree.cpp)
    std::string hostCheckGuest(const net::GuestCharacter &guest, bool trustedVault = false) const;
    void hostApplyDestinyToGuest(const std::string &playerKey, Creature *creature, net::GuestCharacter *guest);
    void hostApplyAlignBoonsToGuest(const std::string &playerKey, Creature *creature, net::GuestCharacter *guest);
    void hostHandleGuest(HostClient &client, const net::GuestCharacter &guest);
    void hostUpdateGuests();
    std::shared_ptr<Creature> hostSpawnGuest(HostClient &client, const Creature &leader, int index);
    void hostSyncGuest(HostClient &client, bool send);
    void hostDespawnGuest(HostClient &client);
    // Stores: opening one is mode-agnostic (an area lookup); hostSendStore and
    // hostStoreCommand trade against the guest's own wallet/items in Free
    // Mode, or the shared party pool/inventory in Story Mode.
    bool hostOpenGuestStore(HostClient &client, const std::shared_ptr<Object> &merchant);
    void hostSendStore(HostClient &client, bool open);
    net::CommandReject hostStoreCommand(HostClient &client, const net::Command &command, bool &handled);
    // Workbenches and lab stations: a guest uses one through its own view (GuestBench).
    void hostUseBench(HostClient &client, const std::shared_ptr<Creature> &actor, const std::shared_ptr<Object> &bench);
    bool hostOpenGuestBench(HostClient &client, const std::shared_ptr<Object> &bench);
    void hostSendBench(HostClient &client, bool open);
    net::CommandReject hostBenchCommand(HostClient &client, const net::Command &command, bool &handled);
    void clientHandleBench(const net::BenchView &view);
    /** Story Mode benches: a player other than client (null: the host) wears this item now. */
    bool hostOtherPlayerWears(const HostClient *client, uint32_t itemId, std::string &wearer) const;
    void hostSendGuestInventory(HostClient &client);
    void hostSendRoster();
    uint32_t hostResolveInitialPhase(const HostClient &client) const;
    void hostSetClientPhase(HostClient &client, uint32_t phaseId);
    std::vector<net::GuestRosterEntry> guestListForPhase(uint32_t phaseId) const;
    // Guest scenes and factions (coopscene.cpp)
    bool hostSharedScene() const;
    void hostUpdateScenes();
    void hostMoveGuestsWith(const Creature &leader, const glm::vec3 &destination);
    void hostPullAlongSealedGuests(const Creature &leader);
    /** A player's character goes away for a scene or a save: remember its spot. */
    void hostRememberAwaySpot(HostClient &client, const Creature &creature);
    /** Coming back: the remembered spot when still valid and joined to the leader (true), else nothing changes. */
    bool hostPlaceAtAwaySpot(HostClient &client, Creature &creature, const Creature &leader);
    /** Players' characters that came back where they stood after a scene or a save, this session. */
    uint64_t _guestsReturned {0};
    void hostSendReputation();
    // Shared map (coopmap.cpp)
    void hostSendMap();
    void clientApplyMap();
    void clientApplyReputation();
    bool hostOfferGuest(HostClient &client, const std::shared_ptr<Object> &npc);
    // Would npc's conversation, as things stand, reach its store (or Pazaak)
    // node? Its Active conditions run with the client's creature as the PC
    // speaker; its action scripts never run.
    bool hostDialogReaches(HostClient &client, const Object &npc, net::OfferKind kind);
    // Story Mode: a merchant whose conversation would not open its store now
    // refuses with a notice (true) instead of opening it.
    bool hostRefusesTrade(HostClient &client, const Object &merchant);
    net::CommandReject hostOfferCommand(HostClient &client, const net::Command &command, bool &handled);
    void clientHandleOffer(const net::Offer &offer);
    // Terminals (design, "Computer terminals")
    net::CommandReject hostGuestTerminal(HostClient &client, const std::shared_ptr<Object> &terminal);
    void hostUpdateTerminals();
    void hostUpdateDedicated();
    net::CommandReject hostDriverConversation(HostClient &client, const std::shared_ptr<Object> &target);
    void clientHandleTerminalNotice(const net::Notice &notice);
    void clientHandleJournalQuest(const std::string &payload);
    void hostCaptureLoot(const Object &container);
    std::vector<net::ContainerItem> hostContainerView(HostClient &client, const Object &container);
    net::CommandReject hostGuestTake(HostClient &client, Object &container, Creature &actor, int32_t param);
    void clientHandleGuest(const net::GuestCharacter &guest);
    void clientHandleStore(const net::StoreView &view);
    void clientSaveGuest() const;
    void clientSteer(float dt);
    void clientSendSteer(bool moving, float facing, bool run, bool reliable);
    void clientResolveControlled();
    void clientApplyOwnState();
    void clientUpdatePrediction(float dt);
    void hostHandleSteer(HostClient &client, const net::Steer &steer);
    void hostApplySteering();
    void clientAfterWelcomeFree();
public:
    /** Client: open character generation for this player's guest character. */
    void clientOpenGuestCreation();

private:
    void hostNotice(HostClient &client, net::NoticeKind kind, const std::string &text);
    std::vector<CoopReadyCheck::Player> hostReadyPlayers() const;
    void clientHandleContainer(const net::ContainerView &view);
    void clientHandleReady(const net::ReadyCheck &check);
    void clientPromptReady();
    void clientHandleNotice(const net::Notice &notice);
    void clientHandleCreatureBark(const std::string &payload);
    void clientHandleWorldClock(const std::string &payload);
    void clientHandleRestartNotice(const std::string &payload);
    void clientHandleRemoteModMenu(const std::string &payload);
    void clientHandleMmoHud(const std::string &payload);
    bool applyMmoHudJson(const std::string &jsonText);
    void clientShowRejection(const net::CommandResult &result);
    void hostSendModuleInfo(HostClient &client);
    void hostDetectModuleChange();
    std::map<uint32_t, net::EntityState> hostCaptureEntities() const;
    net::WorldState hostCaptureWorld() const;
    void hostSendSnapshot(HostClient &client, const std::map<uint32_t, net::EntityState> &entities,
                          const net::WorldState &world);
    std::vector<uint8_t> hostEncodeSnapshot(const HostClient &client, const HostClient::Sent &target) const;
    void hostHandleAck(HostClient &client, const net::SnapshotAck &ack);
    void hostResendSnapshots();
    void hostDropClient(net::ConnectionId connection, const std::string &reason);
    void hostPromptJoin();
    /** How often a player whose join request waits hears that it still does. */
    static constexpr double kJoinReminderSeconds = 60.0;
    void hostUpdateServiceLock();
    void hostPartyDefeated();
    void hostCollectVfxEnds();
    void send(net::ConnectionId connection, const std::vector<uint8_t> &data);

    // Client
    void clientHandleMessage(const std::vector<uint8_t> &data);
    void clientEnterModule();
    void clientReceiveSnapshot(const net::Snapshot &snapshot);
    void clientApplyRecon(const std::shared_ptr<const Recon> &recon);
    void clientApplyDueEvents();
    void clientHandleDisconnect(const std::string &reason);
    void clientUpdateReconnect();
    void clientSendHello();
    void clientApplyEntity(const net::EntityRecord &record);
    /** A replica whose clip never reached its model (bound, or loaded, late): start it at the host's time now. */
    void clientStartMissedAnimations(uint32_t tick);
    uint32_t _applyingTick {0};
    uint64_t _lateAnimations {0};
    std::shared_ptr<Object> clientBind(Replica &replica);
    void clientApplyWorld(uint16_t fields, const net::WorldState &world);
    void clientApplyEvent(const net::NetEvent &event);
    void clientRetireUnbound();
    void clientMirrorParty();
    void clientUpdateProjectiles(float dt);
    void clientUpdateForceBlades(float dt);
    void clearClientForceBlades(uint32_t hostId = 0);
    void clientShowConversation(const net::ConversationState &conversation);
    void clientShowMovie();
    void clientShowPause();
    void clientHandleGroundTelegraph(const std::string &payload);
    void clientHandleSessionFlags(const std::string &payload);
    std::string hostSessionFlagsPayload() const;
    void clientCloseContainerScreen(bool silent);
    void showNotice(net::NoticeKind kind, const std::string &text);
    std::vector<LegendNpc> _legends;
    std::string _pendingRedirect;
};

/**
 * The build identity compared in the handshake: the protocol version and a
 * hash of the engine executable, so only identical builds play together.
 */
std::string coopBuildVersion(const std::filesystem::path &executable);

/**
 * Client: what the player is told when its movement keys or a click have
 * nothing to drive (playtest 2026-10-22 row 13), or null when they do.
 * controlled is the host id the slot names, hasActor whether it is here.
 */
const char *coopNoControlNotice(uint32_t controlled, bool hasActor);

/** Free Mode: a new guest character from what character generation made. */
net::GuestCharacter coopGuestFromCharacter(Game &game, const Character &character);

/**
 * Fingerprint the installs, open the transport and start a session on game.
 * Returns null with error set when the launch is invalid or the transport
 * cannot start. Nothing is created for CoopRole::None.
 */
std::shared_ptr<CoopSession> startCoopSession(Game &game, const CoopLaunch &launch, std::string &error);

/** Free Mode: resolve a relative shard redirect target (":27016") against the dialed host address. */
std::string resolveCoopRedirectAddress(const std::string &dialAddress, const std::string &redirectTarget);
std::string stripCoopRedirectMeta(const std::string &raw);
std::string parseCoopRedirectGame(const std::string &raw);

/** The shared area map as the host sends it (coopmap.cpp): the explored grid and the enabled map notes. */
net::MapState coopMapState(Area &area);
/** A client applies the host's map to its own copy of the same area; false if the area or grid size differs. */
bool coopApplyMapState(Area &area, const net::MapState &state);

} // namespace game

} // namespace reone
