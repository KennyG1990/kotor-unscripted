/* Copyright (c) 2026 The reone project contributors */

// Text chat and pings. A client asks the host to relay a line or a marker; the
// host checks it (length, UTF-8, control characters, rate, mute, a real object),
// then sends it to the players its channel reaches. The rules themselves live in
// coopchat.cpp; this file connects them to the session.

#include "reone/game/coopsession.h"
#include "reone/game/conditionfeedback.h"

#include <algorithm>
#include <cctype>
#include <cmath>

#include "reone/game/game.h"
#include "reone/game/gui/hud.h"
#include "reone/game/messagelog.h"
#include "reone/game/object.h"
#include "reone/game/reputes.h"
#include "reone/system/logutil.h"

using namespace reone::net;

namespace reone {

namespace game {

namespace {

/** At most max bytes of a UTF-8 string, cut on a character boundary. */
std::string cutUtf8(const std::string &text, size_t max) {
    if (text.size() <= max) {
        return text;
    }
    size_t end = max;
    while (end > 0 && (static_cast<unsigned char>(text[end]) & 0xC0) == 0x80) {
        --end;
    }
    return text.substr(0, end);
}

/** A display name the wire accepts: valid UTF-8, no controls or ':', 1..32 bytes. */
std::string chatName(const std::string &name) {
    std::string out = validUtf8(name) ? cutUtf8(stripChatControls(name), 32) : std::string();
    out.erase(std::remove(out.begin(), out.end(), ':'), out.end());
    return out.empty() ? "Player" : out;
}

bool isSandboxCommandText(const std::string &text) {
    if (text.empty()) {
        return false;
    }
    if (text[0] == '!') {
        return true;
    }
    if (text[0] != '/' || text.size() < 2) {
        return false;
    }
    auto matchSlash = [&](const char *cmd) -> bool {
        size_t len = std::char_traits<char>::length(cmd);
        if (text.size() < 1 + len) {
            return false;
        }
        for (size_t i = 0; i < len; ++i) {
            if (std::tolower(static_cast<unsigned char>(text[1 + i])) != static_cast<unsigned char>(cmd[i])) {
                return false;
            }
        }
        return text.size() == 1 + len || text[1 + len] == ' ';
    };
    return matchSlash("w") || matchSlash("whisper") || matchSlash("tell") || matchSlash("r");
}

} // namespace

double CoopSession::chatNow() const {
    return std::chrono::duration<double>(std::chrono::steady_clock::now() - _chatEpoch).count();
}

bool CoopSession::chatSayMmo(MmoChatChannel channel, const std::string &text) {
    if (text.empty()) {
        return false;
    }
    if (!isSendableMmoChannel(channel)) {
        channel = MmoChatChannel::Local;
    }
    // Preserve leading '!' sandbox commands and slash-whispers untagged so sandbox_server parses them privately.
    if (isSandboxCommandText(text)) {
        return chatSay(text, ChatChannel::All);
    }
    net::ChatChannel wireCh = (channel == MmoChatChannel::Party) ? ChatChannel::Team : ChatChannel::All;
    std::string payload = std::string(mmoChannelTagPrefix(channel)) + text;
    if (payload.size() > kMaxChatWireBytes) {
        payload = cutUtf8(payload, kMaxChatWireBytes);
    }
    return chatSay(payload, wireCh);
}

void CoopSession::hostSendCombatLog(const Creature *attacker, const Object *target, const std::string &text) {
    hostSendCombatLog(attacker, target, text, conditionfeedback::Label::None);
}

void CoopSession::hostSendCombatLog(const Creature *attacker, const Object *target, const std::string &text,
                                    conditionfeedback::Label label) {
    if (!isHost() || !freeMode() || text.empty()) {
        return;
    }
    std::string cleaned = validUtf8(text) ? stripChatControls(text) : std::string();
    if (cleaned.empty()) {
        return;
    }
    const std::string prefix = mmoChannelTagPrefix(MmoChatChannel::Combat);
    std::string body = cutUtf8(cleaned, kMaxChatWireBytes > prefix.size() ? kMaxChatWireBytes - prefix.size() : 0);
    if (body.empty()) {
        return;
    }

    ChatMessage message;
    message.sender = 0;
    message.name = "Combat";
    message.colour = chatColourFor(0);
    message.channel = ChatChannel::All;
    message.text = prefix + body;
    auto bytes = encode(message);

    // Determine attacker/target party & phase so combat events stay inside the matching phase + nearby range.
    uint32_t subjectPhase = 0;
    uint32_t attackerParty = 0;
    uint32_t targetParty = 0;
    auto resolveCreatureMeta = [&](const Object *obj, uint32_t &partyOut) {
        if (!obj) {
            return;
        }
        uint32_t oid = obj->id();
        uint32_t p = _game.services().game.reputes.customPartyOf(oid);
        if (p != 0) {
            partyOut = p;
        }
        for (const auto &[conn, client] : _clients) {
            if (!client.welcomed) {
                continue;
            }
            if ((client.guestId != 0 && client.guestId == oid) ||
                (client.standIn != 0 && client.standIn == oid)) {
                if (client.phaseId != 0) {
                    subjectPhase = client.phaseId;
                }
                if (client.guestId != 0) {
                    uint32_t gp = _game.services().game.reputes.customPartyOf(client.guestId);
                    if (gp != 0) {
                        partyOut = gp;
                    }
                }
                break;
            }
        }
    };
    resolveCreatureMeta(attacker, attackerParty);
    resolveCreatureMeta(target, targetParty);
    if (subjectPhase == 0) {
        if (target) {
            subjectPhase = _game.services().game.reputes.phaseOf(target->id());
        }
        if (subjectPhase == 0 && attacker) {
            subjectPhase = _game.services().game.reputes.phaseOf(attacker->id());
        }
    }

    // Use only the recipients of this combat event. Never broadcast as speech.
    std::vector<uint8_t> cue;
    if (label != conditionfeedback::Label::None && freeMode() && target &&
        _game.services().game.reputes.phaseOf(target->id()) == subjectPhase) {
        auto payload = conditionfeedback::encode(_generation, target->id(), label);
        if (!payload.empty()) {
            cue = encode(Notice{NoticeKind::CreatureBark, std::move(payload)});
        }
    }

    chatReceived(message);
    constexpr float kMaxRangeSq = kLocalChatRangeMeters * kLocalChatRangeMeters;
    for (const auto &[connection, client] : _clients) {
        if (!client.welcomed || client.phaseId != subjectPhase) {
            continue;
        }
        bool deliver = false;
        uint32_t cParty = client.guestId != 0 ? _game.services().game.reputes.customPartyOf(client.guestId) : 0;
        if (cParty != 0 && (cParty == attackerParty || cParty == targetParty)) {
            deliver = true;
        }
        if (!deliver) {
            uint32_t bodyId = client.guestId != 0 ? client.guestId : client.standIn;
            auto bodyObj = bodyId != 0 ? _game.getObjectById(bodyId) : nullptr;
            if (!bodyObj) {
                deliver = true;
            } else {
                const glm::vec3 pos = bodyObj->position();
                if (attacker) {
                    glm::vec3 d = pos - attacker->position();
                    if (glm::dot(d, d) <= kMaxRangeSq) {
                        deliver = true;
                    }
                }
                if (!deliver && target) {
                    glm::vec3 d = pos - target->position();
                    if (glm::dot(d, d) <= kMaxRangeSq) {
                        deliver = true;
                    }
                }
            }
        }
        if (deliver) {
            send(connection, bytes);
            if (!cue.empty() && client.guestId && hostApproved(client) &&
                client.moduleGeneration == _generation && client.loadedGeneration == _generation) {
                send(connection, cue);
            }
        }
    }
}

std::vector<CoopSession::OutboundClusterChat> CoopSession::takeOutboundClusterChat() {
    std::vector<OutboundClusterChat> out;
    out.reserve(_outboundClusterChat.size());
    while (!_outboundClusterChat.empty()) {
        out.push_back(std::move(_outboundClusterChat.front()));
        _outboundClusterChat.pop_front();
    }
    return out;
}

void CoopSession::hostInjectMmoChat(MmoChatChannel channel, const std::string &name, uint8_t colour,
                                    const std::string &text, const std::string &targetPlayer) {
    injectChat(channel, name, colour, text, targetPlayer, 0);
}

bool CoopSession::injectChat(MmoChatChannel channel, const std::string &name, uint8_t colour,
                             const std::string &text, const std::string &targetPlayer, uint32_t exactClient) {
    if (!isHost()) {
        return false;
    }
    std::string cleaned = validUtf8(text) ? stripChatControls(text) : std::string();
    if (cleaned.empty()) {
        return false;
    }
    const char *prefix = mmoChannelTagPrefix(channel);
    std::string body = cutUtf8(cleaned, kMaxChatWireBytes > std::char_traits<char>::length(prefix)
                                            ? kMaxChatWireBytes - std::char_traits<char>::length(prefix)
                                            : 0);
    if (body.empty()) {
        return false;
    }

    ChatMessage message;
    message.sender = (channel == MmoChatChannel::Server) ? 0u : 0xFFFFFFFEu;
    message.name = chatName(name);
    message.colour = colour;
    message.channel = (channel == MmoChatChannel::Party) ? ChatChannel::Team : ChatChannel::All;
    message.text = std::string(prefix) + body;
    auto bytes = encode(message);

    auto lowerName = [](std::string s) {
        std::transform(s.begin(), s.end(), s.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        return s;
    };
    std::string targetLow = lowerName(targetPlayer);

    chatReceived(message);
    for (const auto &[connection, client] : _clients) {
        if (!client.welcomed || (exactClient && client.clientId != exactClient)) {
            continue;
        }
        if (!targetLow.empty()) {
            if (lowerName(client.name) != targetLow) {
                continue;
            }
        } else if (channel == MmoChatChannel::Planet && client.phaseId != 0) {
            continue;
        }
        send(connection, bytes);
        if (exactClient) {
            return true;
        }
    }
    return !exactClient;
}

bool CoopSession::chatSay(const std::string &text, ChatChannel channel) {
    if (isHost()) {
        std::string cleaned;
        auto verdict = _chatPolicy.checkChat(0, text, chatNow(), cleaned);
        if (verdict != ChatVerdict::Ok) {
            return false;
        }
        hostRelayChat(0, chatName(_config.playerName.empty() ? "Host" : _config.playerName), channel, cleaned);
        return true;
    }
    if (!isClient() || text.empty() || text.size() > kMaxChatWireBytes) {
        return false;
    }
    ChatSend chat;
    chat.channel = channel;
    chat.text = text;
    if (_clientState != ClientState::Joined || !_hostConnection) {
        return false;
    }
    send(_hostConnection, encode(chat));
    return true;
}

bool CoopSession::pingAt(const glm::vec3 &point, uint32_t objectId) {
    if (isHost()) {
        auto object = objectId ? _game.getObjectById(objectId) : nullptr;
        auto verdict = _chatPolicy.checkPing(0, objectId != 0, object != nullptr, chatNow());
        if (verdict != PingVerdict::Ok) {
            return false;
        }
        hostRelayPing(0, chatName(_config.playerName.empty() ? "Host" : _config.playerName), point, objectId);
        return true;
    }
    if (!isClient()) {
        return false;
    }
    PingSend ping;
    ping.position = {point.x, point.y, point.z};
    if (objectId) {
        auto host = _ids.host(objectId);
        if (!host) {
            return false; // an object the host does not know of
        }
        ping.target = *host;
    }
    if (_clientState != ClientState::Joined || !_hostConnection) {
        return false;
    }
    send(_hostConnection, encode(ping));
    return true;
}

bool CoopSession::chatMute(const std::string &name, bool muted) {
    if (!isHost()) {
        return false;
    }
    if (muted) {
        _chatPolicy.mute(name);
        info("Co-op: muted " + name);
        return true;
    }
    bool was = _chatPolicy.unmute(name);
    if (was) {
        info("Co-op: unmuted " + name);
    }
    return was;
}

// Host

void CoopSession::hostHandleChat(HostClient &client, const ChatSend &chat) {
    _chatPolicy.setName(client.clientId, client.name);
    std::string cleaned;
    auto verdict = _chatPolicy.checkChat(client.clientId, chat.text, chatNow(), cleaned);
    if (verdict != ChatVerdict::Ok) {
        ++_chatsRefused;
        hostNotice(client, NoticeKind::Refusal, chatVerdictText(verdict));
        return;
    }
    while (cleaned.rfind("[#S] ", 0) == 0 || cleaned.rfind("[#C] ", 0) == 0) {
        cleaned.erase(0, 5);
        cleaned = stripChatControls(cleaned);
    }
    if (cleaned.empty()) {
        ++_chatsRefused;
        hostNotice(client, NoticeKind::Refusal, chatVerdictText(ChatVerdict::Empty));
        return;
    }
    if (cleaned.rfind("!_menu ", 0) == 0 || cleaned.rfind("!_startzone ", 0) == 0) {
        ChatMessage internalMsg;
        internalMsg.sender = client.clientId;
        internalMsg.name = chatName(client.name);
        internalMsg.colour = chatColourFor(client.clientId);
        internalMsg.channel = ChatChannel::All;
        internalMsg.text = cleaned;
        chatReceived(internalMsg);
        ++_chatsRelayed;
        return;
    }
    hostRelayChat(client.clientId, chatName(client.name), chat.channel, cleaned);
}

void CoopSession::hostHandlePing(HostClient &client, const PingSend &ping) {
    _chatPolicy.setName(client.clientId, client.name);
    std::shared_ptr<Object> object = ping.target ? _game.getObjectById(ping.target) : nullptr;
    auto verdict = _chatPolicy.checkPing(client.clientId, ping.target != 0, object != nullptr, chatNow());
    if (verdict != PingVerdict::Ok) {
        hostNotice(client, NoticeKind::Refusal, pingVerdictText(verdict));
        return;
    }
    hostRelayPing(client.clientId, chatName(client.name), glm::vec3(ping.position.x, ping.position.y, ping.position.z), ping.target);
}

void CoopSession::hostRelayChat(uint32_t sender, const std::string &name, ChatChannel channel, const std::string &text) {
    ChatPeer from {sender, ChatSide::Party};
    std::vector<ChatPeer> peers {{0, ChatSide::Party}};
    std::map<uint32_t, ConnectionId> connections;
    for (const auto &[connection, client] : _clients) {
        if (!client.welcomed) {
            continue;
        }
        ChatSide side = freeMode() && client.slot.status == SlotStatus::Guest ? ChatSide::Guest : ChatSide::Party;
        peers.push_back({client.clientId, side});
        connections[client.clientId] = connection;
        if (client.clientId == sender) {
            from.side = side;
        }
    }
    ChatMessage message;
    message.sender = sender;
    message.name = name;
    message.colour = chatColourFor(sender);
    message.channel = channel;
    message.text = (freeMode() && channel == ChatChannel::Team && text.rfind("[#T]", 0) != 0) ? text : text;
    if (freeMode() && channel == ChatChannel::Team && text.rfind("[#T]", 0) != 0 && text.rfind("[Party] ", 0) != 0) {
        message.text = text;
    }
    std::string cleanBody;
    MmoChatChannel mmoCh = unpackMmoWireTag(sender, channel, message.text, cleanBody);
    bool isBangCmd = isSandboxCommandText(cleanBody);
    if (!isBangCmd && sender != 0) {
        for (const auto &[connection, client] : _clients) {
            if (client.clientId == sender && !client.activeTitle.empty()) {
                message.name = chatName("[" + client.activeTitle + "] " + name);
                break;
            }
        }
    }
    auto bytes = encode(message);

    if (freeMode()) {
        uint32_t senderPhase = 0;
        uint32_t senderGuestId = 0;
        uint32_t senderVisit = 0;
        std::shared_ptr<Object> senderObj;
        if (sender != 0) {
            for (const auto &[connection, client] : _clients) {
                if (client.clientId == sender) {
                    senderPhase = client.phaseId;
                    senderGuestId = client.guestId;
                    if (client.welcomed && hostApproved(client) && client.moduleGeneration == _generation &&
                        client.loadedGeneration == _generation) {
                        senderVisit = _generation;
                    }
                    uint32_t bodyId = client.guestId != 0 ? client.guestId : client.standIn;
                    if (bodyId != 0) {
                        senderObj = _game.getObjectById(bodyId);
                    }
                    break;
                }
            }
        } else if (!_config.dedicated) {
            senderObj = _game.party().getLeader();
        }

        auto queueCrossShard = [&](MmoChatChannel ch, uint32_t partyId = 0) {
            if (sender == 0 && _config.dedicated) {
                return;
            }
            if (isBangCmd) {
                return;
            }
            if (_outboundClusterChat.size() >= 256) {
                _outboundClusterChat.pop_front();
            }
            OutboundClusterChat out;
            out.seq = _nextClusterChatSeq++;
            out.sender = sender;
            out.name = message.name;
            out.colour = message.colour;
            out.channel = ch;
            out.text = cleanBody;
            out.phaseId = senderPhase;
            if (ch == MmoChatChannel::Party && isSandboxHost()) {
                out.senderGuest = senderGuestId;
                out.senderGeneration = senderVisit;
                out.senderParty = partyId;
            }
            _outboundClusterChat.push_back(std::move(out));
        };

        // Always record on host log (used by sandbox_server !commands & local display).
        chatReceived(message);

        // '!' commands and private whisper slash commands (/w, /whisper, /tell, /r) go to the host & back to the sender without leaking to other clients.
        if (isBangCmd) {
            if (sender != 0) {
                if (auto it = connections.find(sender); it != connections.end()) {
                    send(it->second, bytes);
                }
            }
            ++_chatsRelayed;
            return;
        }

        if (mmoCh == MmoChatChannel::Global) {
            for (const auto &[connection, client] : _clients) {
                if (client.welcomed) {
                    send(connection, bytes);
                }
            }
            queueCrossShard(MmoChatChannel::Global);
            ++_chatsRelayed;
            return;
        }

        if (mmoCh == MmoChatChannel::Party || channel == ChatChannel::Team) {
            uint32_t partyId = sender != 0
                ? _game.services().game.reputes.customPartyOf(senderGuestId)
                : 0;
            for (const auto &[connection, client] : _clients) {
                if (!client.welcomed) {
                    continue;
                }
                if (sender == 0) {
                    send(connection, bytes);
                    continue;
                }
                bool same = partyId != 0
                    ? (_game.services().game.reputes.customPartyOf(client.guestId) == partyId)
                    : (client.clientId == sender);
                if (same) {
                    send(connection, bytes);
                }
            }
            queueCrossShard(MmoChatChannel::Party, partyId);
            ++_chatsRelayed;
            return;
        }

        if (mmoCh == MmoChatChannel::Planet) {
            for (const auto &[connection, client] : _clients) {
                if (client.welcomed && client.phaseId == senderPhase) {
                    send(connection, bytes);
                }
            }
            if (senderPhase == 0) {
                queueCrossShard(MmoChatChannel::Planet);
            }
            ++_chatsRelayed;
            return;
        }

        if (mmoCh == MmoChatChannel::Server || mmoCh == MmoChatChannel::Combat) {
            for (const auto &[connection, client] : _clients) {
                if (client.welcomed && (senderPhase == 0 || client.phaseId == senderPhase)) {
                    send(connection, bytes);
                }
            }
            ++_chatsRelayed;
            return;
        }

        // Local proximity chat: same phase + <= kLocalChatRangeMeters (35m) when bodies exist.
        constexpr float kLocalRangeSq = kLocalChatRangeMeters * kLocalChatRangeMeters;
        for (const auto &[connection, client] : _clients) {
            if (!client.welcomed || client.phaseId != senderPhase) {
                continue;
            }
            if (sender != 0 && client.clientId != sender && senderObj) {
                uint32_t bodyId = client.guestId != 0 ? client.guestId : client.standIn;
                if (bodyId != 0) {
                    if (auto peerObj = _game.getObjectById(bodyId)) {
                        glm::vec3 d = peerObj->position() - senderObj->position();
                        if (glm::dot(d, d) > kLocalRangeSq) {
                            continue;
                        }
                    }
                }
            }
            send(connection, bytes);
        }
        ++_chatsRelayed;
        return;
    }

    for (uint32_t id : chatRecipients(freeMode(), channel, from, peers)) {
        if (id == 0) {
            chatReceived(message);
        } else if (auto it = connections.find(id); it != connections.end()) {
            send(it->second, bytes);
        }
    }
    ++_chatsRelayed;
}

void CoopSession::hostRelayPing(uint32_t sender, const std::string &name, const glm::vec3 &point, uint32_t objectId) {
    PingMarker marker;
    marker.sender = sender;
    marker.name = name;
    marker.colour = chatColourFor(sender);
    marker.position = {point.x, point.y, point.z};
    marker.seconds = kPingLifetime;
    if (objectId) {
        // The host places the marker: on the object itself, whatever point the client sent.
        if (auto object = _game.getObjectById(objectId)) {
            const auto &position = object->position();
            marker.target = objectId;
            marker.position = {position.x, position.y, position.z};
            std::string label = object->name().empty() ? object->tag() : object->name();
            marker.targetName = validUtf8(label) ? cutUtf8(stripChatControls(label), kMaxStringBytes) : std::string();
        }
    }
    auto bytes = encode(marker);
    uint32_t senderPhase = 0;
    if (freeMode() && sender != 0) {
        for (const auto &[connection, client] : _clients) {
            if (client.clientId == sender) {
                senderPhase = client.phaseId;
                break;
            }
        }
    }
    for (auto &[connection, client] : _clients) {
        if (client.welcomed && (senderPhase == 0 || client.phaseId == senderPhase)) {
            send(connection, bytes);
        }
    }
    pingReceived(marker);
    ++_pingsRelayed;
}

// Client (and the host's own view)

void CoopSession::chatReceived(const ChatMessage &message) {
    ++_chatsReceived;
    ChatLine line;
    line.time = chatNow();
    line.sender = message.sender;
    line.name = message.name;
    line.colour = message.colour;
    line.channel = message.channel;
    line.mmoChannel = unpackMmoWireTag(message.sender, message.channel, message.text, line.text);
    if (isClient() && line.mmoChannel == MmoChatChannel::Combat && !line.text.empty()) {
        _game.messageLog().add(MessageLog::kFeedbackMessageType, MessageLog::Style::Combat, line.text);
    }
    _chatLog.add(std::move(line)); // the HUD's chat overlay draws it (hudchat.cpp)
}

void CoopSession::pingReceived(const PingMarker &marker) {
    _pingBoard.add(marker, chatNow());
}

} // namespace game

} // namespace reone
