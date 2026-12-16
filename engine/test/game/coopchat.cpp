/* Copyright (c) 2026 The reone project contributors */

#include <algorithm>
#include <gtest/gtest.h>

#include "reone/game/conditionfeedback.h"
#include "reone/game/conditionlayout.h"

#include "reone/game/coopchat.h"
#include "reone/game/coopchatui.h"

using namespace reone;
using namespace reone::game;
using namespace reone::net;

namespace {

ChatLine line(double time, const std::string &text, uint32_t sender = 1) {
    ChatLine l;
    l.time = time;
    l.sender = sender;
    l.name = "P";
    l.text = text;
    return l;
}

} // namespace

// Validation

TEST(CoopChatPolicy, accepts_a_plain_line_and_cleans_it) {
    CoopChatPolicy policy;
    std::string out;
    EXPECT_EQ(ChatVerdict::Ok, policy.checkChat(1, "  hello   there \t", 0.0, out));
    EXPECT_EQ("hello there", out);
}

TEST(CoopChatPolicy, strips_control_characters) {
    CoopChatPolicy policy;
    std::string out;
    EXPECT_EQ(ChatVerdict::Ok, policy.checkChat(1, std::string("a\x01" "b\x1B[31m\x7F" "c\r\nd\xC2\x85" "e"), 0.0, out));
    EXPECT_EQ("ab[31mcde", out);
    EXPECT_EQ("h\xC3\xA9", stripChatControls("h\xC3\xA9")) << "other two-byte characters are kept";
    EXPECT_EQ(ChatVerdict::Empty, policy.checkChat(1, "\x01\x02 \t\n", 0.0, out));
    EXPECT_TRUE(out.empty());
}

TEST(CoopChatPolicy, refuses_a_line_that_is_too_long) {
    CoopChatPolicy policy;
    std::string out;
    EXPECT_EQ(ChatVerdict::Ok, policy.checkChat(1, std::string(kMaxChatBytes, 'a'), 0.0, out));
    EXPECT_EQ(ChatVerdict::TooLong, policy.checkChat(1, std::string(kMaxChatBytes + 1, 'a'), 1.0, out));
    EXPECT_TRUE(out.empty());
    // The limit is in bytes, not characters: 101 two-byte characters are too long.
    std::string wide;
    for (int i = 0; i < 101; ++i) {
        wide += "\xC3\xA9";
    }
    EXPECT_EQ(ChatVerdict::TooLong, policy.checkChat(1, wide, 2.0, out));
}

TEST(CoopChatPolicy, refuses_invalid_utf8) {
    CoopChatPolicy policy;
    std::string out;
    double t = 0;
    for (const char *bad : {"\xFF", "a\xC3", "\xC0\x80", "\xE0\x80\x80", "\xED\xA0\x80", "\xF4\x90\x80\x80", "\x80", "\xF8\x88\x80\x80\x80"}) {
        EXPECT_EQ(ChatVerdict::InvalidUtf8, policy.checkChat(1, bad, t += 10, out)) << bad;
    }
    EXPECT_EQ(ChatVerdict::Ok, policy.checkChat(1, "\xE2\x9C\x93 \xF0\x9F\x98\x80", t += 10, out));
}

TEST(CoopChatPolicy, limits_the_rate_per_player_over_a_window) {
    CoopChatPolicy policy;
    std::string out;
    for (int i = 0; i < kChatMessagesPerWindow; ++i) {
        EXPECT_EQ(ChatVerdict::Ok, policy.checkChat(1, "hi", i * 0.1, out)) << i;
    }
    EXPECT_EQ(ChatVerdict::RateLimited, policy.checkChat(1, "flood", 1.0, out));
    EXPECT_EQ(ChatVerdict::Ok, policy.checkChat(2, "me too", 1.0, out)) << "another player has its own allowance";
    EXPECT_EQ(ChatVerdict::Ok, policy.checkChat(1, "later", kChatWindowSeconds + 0.1, out));
}

TEST(CoopChatPolicy, the_host_is_not_rate_limited_or_muted) {
    CoopChatPolicy policy;
    std::string out;
    policy.setName(0, "Host");
    policy.mute("Host");
    for (int i = 0; i < 50; ++i) {
        EXPECT_EQ(ChatVerdict::Ok, policy.checkChat(0, "hi", 0.0, out));
    }
}

TEST(CoopChatPolicy, a_muted_player_cannot_chat_or_ping_until_unmuted) {
    CoopChatPolicy policy;
    std::string out;
    policy.setName(4, "Bastila");
    EXPECT_EQ(ChatVerdict::Ok, policy.checkChat(4, "hi", 0.0, out));
    policy.mute("bastila");
    EXPECT_TRUE(policy.isMuted("BASTILA"));
    EXPECT_EQ(ChatVerdict::Muted, policy.checkChat(4, "hi", 10.0, out));
    EXPECT_EQ(PingVerdict::Muted, policy.checkPing(4, false, false, 10.0));
    EXPECT_EQ(ChatVerdict::Ok, policy.checkChat(5, "hi", 10.0, out)) << "others are not affected";
    EXPECT_TRUE(policy.unmute("Bastila"));
    EXPECT_FALSE(policy.unmute("Bastila"));
    EXPECT_EQ(ChatVerdict::Ok, policy.checkChat(4, "hi", 20.0, out));
}

TEST(CoopChatPolicy, a_mute_survives_a_reconnect_under_a_new_id) {
    CoopChatPolicy policy;
    std::string out;
    policy.setName(4, "Carth");
    policy.mute("Carth");
    policy.forget(4);
    policy.setName(9, "Carth");
    EXPECT_EQ(ChatVerdict::Muted, policy.checkChat(9, "hi", 0.0, out));
}

TEST(CoopChatPolicy, pings_name_an_object_that_exists) {
    CoopChatPolicy policy;
    EXPECT_EQ(PingVerdict::Ok, policy.checkPing(1, false, false, 0.0)) << "a bare point needs no object";
    EXPECT_EQ(PingVerdict::Ok, policy.checkPing(1, true, true, 1.0));
    EXPECT_EQ(PingVerdict::UnknownTarget, policy.checkPing(1, true, false, 2.0));
}

TEST(CoopChatPolicy, limits_the_ping_rate_and_a_refused_ping_does_not_use_the_allowance) {
    CoopChatPolicy policy;
    for (int i = 0; i < kPingsPerWindow; ++i) {
        EXPECT_EQ(PingVerdict::UnknownTarget, policy.checkPing(1, true, false, i * 0.1));
    }
    for (int i = 0; i < kPingsPerWindow; ++i) {
        EXPECT_EQ(PingVerdict::Ok, policy.checkPing(1, false, false, i * 0.1));
    }
    EXPECT_EQ(PingVerdict::RateLimited, policy.checkPing(1, false, false, 1.0));
    EXPECT_EQ(PingVerdict::Ok, policy.checkPing(1, false, false, kPingWindowSeconds + 0.1));
    EXPECT_EQ(PingVerdict::Ok, policy.checkPing(0, false, false, 0.0)) << "the host";
}

// Relay

TEST(CoopChatRelay, story_mode_sends_every_channel_to_everyone) {
    std::vector<ChatPeer> peers {{0, ChatSide::Party}, {1, ChatSide::Party}, {2, ChatSide::Party}, {3, ChatSide::Guest}};
    for (auto channel : {ChatChannel::All, ChatChannel::Team}) {
        auto to = chatRecipients(false, channel, peers[1], peers);
        EXPECT_EQ((std::vector<uint32_t> {0, 1, 2, 3}), to);
    }
}

TEST(CoopChatRelay, free_mode_all_channel_reaches_everyone_including_the_sender) {
    std::vector<ChatPeer> peers {{0, ChatSide::Party}, {1, ChatSide::Guest}, {2, ChatSide::Guest}};
    EXPECT_EQ((std::vector<uint32_t> {0, 1, 2}), chatRecipients(true, ChatChannel::All, peers[1], peers));
}

TEST(CoopChatRelay, free_mode_team_channel_stays_on_the_senders_side) {
    std::vector<ChatPeer> peers {{0, ChatSide::Party}, {1, ChatSide::Party}, {2, ChatSide::Guest}, {3, ChatSide::Guest}, {4, ChatSide::Guest}};
    EXPECT_EQ((std::vector<uint32_t> {2, 3, 4}), chatRecipients(true, ChatChannel::Team, peers[2], peers));
    EXPECT_EQ((std::vector<uint32_t> {0, 1}), chatRecipients(true, ChatChannel::Team, peers[0], peers));
    EXPECT_EQ((std::vector<uint32_t> {0, 1}), chatRecipients(true, ChatChannel::Team, peers[1], peers));
}

TEST(CoopChatRelay, colours_are_stable_in_range_and_the_host_is_distinct) {
    EXPECT_EQ(0, chatColourFor(0));
    for (uint32_t id = 1; id < 100; ++id) {
        EXPECT_GE(chatColourFor(id), 1);
        EXPECT_LT(chatColourFor(id), kChatColours);
    }
    EXPECT_NE(chatColourFor(1), chatColourFor(2));
    auto c = chatColour(250);
    EXPECT_GE(c.r, 0.0f);
    EXPECT_LE(c.r, 1.0f);
}

// Overlay

TEST(CoopChatLog, a_line_shows_then_fades_then_goes) {
    ChatLog log;
    log.add(line(10.0, "hi"));
    EXPECT_EQ(1u, log.visible(10.0).size());
    EXPECT_FLOAT_EQ(1.0f, log.visible(10.0 + ChatLog::kShowSeconds - 0.01)[0].alpha);
    auto half = log.visible(10.0 + ChatLog::kShowSeconds + ChatLog::kFadeSeconds / 2);
    ASSERT_EQ(1u, half.size());
    EXPECT_NEAR(0.5f, half[0].alpha, 1e-4);
    EXPECT_TRUE(log.visible(10.0 + ChatLog::kShowSeconds + ChatLog::kFadeSeconds).empty());
    EXPECT_EQ(1u, log.lines().size()) << "the log keeps it";
}

TEST(CoopChatLog, the_overlay_shows_only_the_newest_lines_in_order) {
    ChatLog log;
    for (int i = 0; i < 10; ++i) {
        log.add(line(0.0, std::to_string(i)));
    }
    auto shown = log.visible(1.0);
    ASSERT_EQ(ChatLog::kOverlayLines, shown.size());
    EXPECT_EQ("4", shown.front().line->text);
    EXPECT_EQ("9", shown.back().line->text);
}

TEST(CoopChatLog, an_open_log_keeps_old_lines_opaque_and_scrolls) {
    ChatLog log;
    for (int i = 0; i < 20; ++i) {
        log.add(line(0.0, std::to_string(i)));
    }
    EXPECT_TRUE(log.visible(1000.0).empty()) << "faded";
    log.setOpen(true);
    auto shown = log.visible(1000.0);
    ASSERT_EQ(ChatLog::kOverlayLines, shown.size());
    EXPECT_EQ("19", shown.back().line->text);
    EXPECT_FLOAT_EQ(1.0f, shown.back().alpha);

    EXPECT_EQ(3u, log.scroll(3));
    EXPECT_EQ("16", log.visible(1000.0).back().line->text);
    EXPECT_EQ(0u, log.scroll(-10)) << "forward past the newest stops at the newest";
    log.scroll(1000);
    EXPECT_EQ(20u - ChatLog::kOverlayLines, log.offset()) << "back past the oldest stops at the oldest";
    EXPECT_EQ("0", log.visible(1000.0).front().line->text);
}

TEST(CoopChatLog, a_scrolled_window_holds_still_while_new_lines_arrive) {
    ChatLog log;
    for (int i = 0; i < 20; ++i) {
        log.add(line(0.0, std::to_string(i)));
    }
    log.setOpen(true);
    log.scroll(4);
    auto before = log.visible(5.0).back().line->text;
    log.add(line(5.0, "new"));
    EXPECT_EQ(before, log.visible(5.0).back().line->text);
    EXPECT_EQ(5u, log.offset());
    log.scrollToEnd();
    EXPECT_EQ("new", log.visible(5.0).back().line->text);
}

TEST(CoopChatLog, closing_returns_to_the_newest_and_the_history_is_bounded) {
    ChatLog log;
    for (size_t i = 0; i < ChatLog::kHistory + 50; ++i) {
        log.add(line(0.0, std::to_string(i)));
    }
    EXPECT_EQ(ChatLog::kHistory, log.lines().size());
    EXPECT_EQ("50", log.lines().front().text);
    log.setOpen(true);
    log.scroll(30);
    log.setOpen(false);
    EXPECT_EQ(0u, log.offset());
    log.setOpen(true);
    log.scroll(30);
    for (int i = 0; i < 5; ++i) {
        log.add(line(0.0, "x"));
    }
    EXPECT_EQ(30u, log.offset()) << "a full history drops an old line for each new one, so the window stays put";
}

TEST(CoopPingBoard, a_marker_lives_its_time_then_fades_out) {
    PingBoard board;
    PingMarker m;
    m.sender = 1;
    m.name = "A";
    m.seconds = 6.0f;
    board.add(m, 100.0);
    auto now = board.active(101.0);
    ASSERT_EQ(1u, now.size());
    EXPECT_FLOAT_EQ(1.0f, now[0].alpha);
    EXPECT_EQ("A", now[0].marker->name);
    auto fading = board.active(100.0 + 6.0 - PingBoard::kFadeSeconds / 2);
    ASSERT_EQ(1u, fading.size());
    EXPECT_NEAR(0.5f, fading[0].alpha, 1e-3);
    EXPECT_TRUE(board.active(106.0).empty());
    EXPECT_EQ(0u, board.size());
}

TEST(CoopPingBoard, a_new_ping_replaces_the_senders_old_one_but_not_others) {
    PingBoard board;
    PingMarker m;
    m.name = "A";
    m.seconds = 6.0f;
    m.sender = 1;
    m.target = 5;
    board.add(m, 0.0);
    m.sender = 2;
    board.add(m, 0.0);
    m.sender = 1;
    m.target = 6;
    board.add(m, 3.0);
    auto shown = board.active(4.0);
    ASSERT_EQ(2u, shown.size());
    EXPECT_EQ(6u, shown[0].marker->target);
    EXPECT_EQ(5u, shown[1].marker->target);
    EXPECT_EQ(1u, board.active(6.5).size()) << "sender 1's second ping lasts to 9";
}

TEST(CoopChatPolicy, slash_bang_commands_have_separate_higher_rate_limit_than_plain_chat) {
    CoopChatPolicy policy;
    std::string out;
    // Plain chat caps strictly at 5 per window.
    for (int i = 0; i < kChatMessagesPerWindow; ++i) {
        EXPECT_EQ(ChatVerdict::Ok, policy.checkChat(1, "hi", 10.0 + i * 0.05, out));
    }
    EXPECT_EQ(ChatVerdict::RateLimited, policy.checkChat(1, "flood", 10.4, out));

    // Player commands prefixed with '!' use the separate kCommandMessagesPerWindow allowance.
    for (int i = 0; i < 15; ++i) {
        EXPECT_EQ(ChatVerdict::Ok, policy.checkChat(1, "!status", 10.5 + i * 0.02, out)) << i;
    }
    for (int i = 15; i < kCommandMessagesPerWindow; ++i) {
        EXPECT_EQ(ChatVerdict::Ok, policy.checkChat(1, "!where", 10.8 + i * 0.01, out));
    }
    EXPECT_EQ(ChatVerdict::RateLimited, policy.checkChat(1, "!boss", 11.2, out));
}

TEST(CoopMmoChatModel, unpack_wire_tags_and_legacy_fallback) {
    std::string clean;
    EXPECT_EQ(MmoChatChannel::Global, unpackMmoWireTag(1, ChatChannel::All, "[#G] Anyone on Tatooine?", clean));
    EXPECT_EQ("Anyone on Tatooine?", clean);

    EXPECT_EQ(MmoChatChannel::Planet, unpackMmoWireTag(2, ChatChannel::All, "[#P] Grouping for Sith Academy", clean));
    EXPECT_EQ("Grouping for Sith Academy", clean);

    EXPECT_EQ(MmoChatChannel::Local, unpackMmoWireTag(3, ChatChannel::All, "[#L] Stand behind pillar", clean));
    EXPECT_EQ("Stand behind pillar", clean);

    EXPECT_EQ(MmoChatChannel::Combat, unpackMmoWireTag(0, ChatChannel::All, "[#C] Carth hits Rakghoul (14 dmg)", clean));
    EXPECT_EQ("Carth hits Rakghoul (14 dmg)", clean);

    EXPECT_EQ(MmoChatChannel::Server, unpackMmoWireTag(0, ChatChannel::All, "[#S] World boss spawning", clean));
    EXPECT_EQ("World boss spawning", clean);

    EXPECT_EQ(MmoChatChannel::Party, unpackMmoWireTag(4, ChatChannel::Team, "[Party] Ready?", clean));
    EXPECT_EQ("Ready?", clean);

    EXPECT_EQ(MmoChatChannel::Combat, unpackMmoWireTag(0, ChatChannel::All, "[FORCE COMBO: Plasma] 80 dmg", clean));
    EXPECT_EQ("[FORCE COMBO: Plasma] 80 dmg", clean);

    EXPECT_EQ(MmoChatChannel::Server, unpackMmoWireTag(0, ChatChannel::All, "[TRAVEL] Ship arriving", clean));
    EXPECT_EQ(MmoChatChannel::Local, unpackMmoWireTag(5, ChatChannel::All, "Hello nearby", clean));
}

TEST(CoopMmoChatLog, channel_filtering_scroll_and_hide_unread_count) {
    ChatLog log;
    auto mk = [](double t, MmoChatChannel ch, const std::string &txt) {
        ChatLine l;
        l.time = t;
        l.sender = 1;
        l.name = "A";
        l.mmoChannel = ch;
        l.text = txt;
        return l;
    };
    log.add(mk(1.0, MmoChatChannel::Global, "g1"));
    log.add(mk(2.0, MmoChatChannel::Combat, "c1"));
    log.add(mk(3.0, MmoChatChannel::Planet, "p1"));
    log.add(mk(4.0, MmoChatChannel::Combat, "c2"));
    log.add(mk(5.0, MmoChatChannel::Server, "s1"));

    EXPECT_EQ(5u, log.filteredCount());
    EXPECT_TRUE(log.toggleChannel(MmoChatChannel::Combat) == false); // Combat disabled
    EXPECT_EQ(3u, log.filteredCount());
    auto vis = log.visible(6.0, 8);
    ASSERT_EQ(3u, vis.size());
    EXPECT_EQ("g1", vis[0].line->text);
    EXPECT_EQ("p1", vis[1].line->text);
    EXPECT_EQ("s1", vis[2].line->text);

    // Hiding tracks unread only for enabled channels
    log.setHidden(true);
    log.add(mk(7.0, MmoChatChannel::Combat, "c3-disabled"));
    EXPECT_EQ(0u, log.unreadWhileHidden());
    log.add(mk(8.0, MmoChatChannel::Global, "g2-enabled"));
    EXPECT_EQ(1u, log.unreadWhileHidden());
    log.setHidden(false);
    EXPECT_EQ(0u, log.unreadWhileHidden());
}

TEST(CoopMmoChatInput, cursor_editing_history_tab_and_slash_commands) {
    CoopChatInput input;
    input.open();
    EXPECT_EQ(MmoChatChannel::Planet, input.sendChannel());

    // Type "/g hello world", move Left x5, backspace ' ' and insert '-', then Enter
    auto sendKey = [&](input::KeyCode code, uint16_t mod = 0) {
        input::Event ev(input::Event::newKeyDown(input::KeyEvent(true, code, mod, false)));
        return input.handle(ev, input::KeyCode::Return);
    };
    sendKey(input::KeyCode::Slash);
    sendKey(input::KeyCode::G);
    sendKey(input::KeyCode::Space); // auto-switches to Global and clears "/g"
    EXPECT_EQ(MmoChatChannel::Global, input.sendChannel());
    EXPECT_EQ("", input.text());

    sendKey(input::KeyCode::H);
    sendKey(input::KeyCode::E);
    sendKey(input::KeyCode::L);
    sendKey(input::KeyCode::O);
    sendKey(input::KeyCode::Left);
    sendKey(input::KeyCode::L); // inserts 'l' -> "hello"
    EXPECT_EQ("hello", input.text());
    sendKey(input::KeyCode::Home);
    sendKey(input::KeyCode::H, input::KeyModifiers::shift);
    sendKey(input::KeyCode::Delete); // replaces 'h' with 'H'
    EXPECT_EQ("Hello", input.text());

    EXPECT_EQ(CoopChatInput::Result::Send, sendKey(input::KeyCode::Return));
    auto sub = input.takeSubmission();
    EXPECT_EQ(CoopChatInput::OutgoingSubmission::Action::SendChat, sub.action);
    EXPECT_EQ(MmoChatChannel::Global, sub.channel);
    EXPECT_EQ("Hello", sub.text);

    // Reopen, Up arrow recalls "Hello", Tab cycles channels
    input.open();
    sendKey(input::KeyCode::Tab);
    EXPECT_EQ(MmoChatChannel::Party, input.sendChannel());
    sendKey(input::KeyCode::Tab, input::KeyModifiers::shift);
    EXPECT_EQ(MmoChatChannel::Global, input.sendChannel());
    sendKey(input::KeyCode::Up);
    EXPECT_EQ("Hello", input.text());

    // Slash /hide and /clear
    input.openWithPrefix("/hide");
    EXPECT_EQ(CoopChatInput::Result::Send, sendKey(input::KeyCode::Return));
    EXPECT_EQ(CoopChatInput::OutgoingSubmission::Action::HideWindow, input.takeSubmission().action);

    input.openWithPrefix("/clear");
    EXPECT_EQ(CoopChatInput::Result::Send, sendKey(input::KeyCode::Return));
    EXPECT_EQ(CoopChatInput::OutgoingSubmission::Action::ClearLog, input.takeSubmission().action);
}

TEST(CoopMmoChatInput, slash_whisper_commands_force_local_channel_even_from_global) {
    CoopChatInput input;
    input.setSendChannel(MmoChatChannel::Global);

    for (const char *cmd : {"/w Delta secret", "/WHISPER Delta hi", "/tell Delta hi", "/r ack"}) {
        input.openWithPrefix(cmd);
        auto sub = input.takeSubmission();
        EXPECT_EQ(CoopChatInput::OutgoingSubmission::Action::SendChat, sub.action) << cmd;
        EXPECT_EQ(MmoChatChannel::Local, sub.channel) << cmd;
        EXPECT_EQ(cmd, sub.text);
    }

    input.openWithPrefix("/wave hello");
    auto wave = input.takeSubmission();
    EXPECT_EQ(CoopChatInput::OutgoingSubmission::Action::SendChat, wave.action);
    EXPECT_EQ(MmoChatChannel::Global, wave.channel);
    EXPECT_EQ("/wave hello", wave.text);
}

TEST(CoopChatPolicy, slash_whisper_commands_use_command_rate_limit_allowance) {
    CoopChatPolicy policy;
    std::string out;
    for (int i = 0; i < kChatMessagesPerWindow + 3; ++i) {
        EXPECT_EQ(ChatVerdict::Ok, policy.checkChat(1, "/w Delta ping", i * 0.05, out)) << i;
    }
    for (int i = 0; i < kChatMessagesPerWindow; ++i) {
        EXPECT_EQ(ChatVerdict::Ok, policy.checkChat(2, "plain hi", i * 0.05, out)) << i;
    }
    EXPECT_EQ(ChatVerdict::RateLimited, policy.checkChat(2, "plain flood", 0.5, out));
}

TEST(ConditionFeedback, labels_round_trip_only_on_the_original_visit) {
    using namespace conditionfeedback;
    for (auto label : {Label::Diminished, Label::Immune,
                       Label::Slowed1, Label::Slowed2, Label::Slowed3, Label::Slowed4,
                       Label::Shocked,
                       Label::Exhausted1, Label::Exhausted2, Label::Exhausted3,
                       Label::Exhausted4, Label::Exhausted5, Label::Exhausted6}) {
        Notice notice{NoticeKind::CreatureBark, conditionfeedback::encode(7, 4294967295u, label)};
        Notice received;
        ASSERT_TRUE(net::decode(net::encode(notice), received));
        ASSERT_EQ(NoticeKind::CreatureBark, received.kind);
        const auto cue = conditionfeedback::decode(received.text, 7);
        ASSERT_TRUE(cue);
        EXPECT_EQ(4294967295u, cue->target);
        EXPECT_EQ(label, cue->label);
        EXPECT_STRNE("", conditionfeedback::labelText(label));
        EXPECT_FALSE(conditionfeedback::decode(received.text, 8));
        EXPECT_FALSE(conditionfeedback::decode(received.text, 0));
        EXPECT_EQ(3, std::count(received.text.begin(), received.text.end(), '|'));
    }
    EXPECT_EQ(Label::Slowed4, conditionfeedback::slowedLabel(4));
    EXPECT_EQ(Label::None, conditionfeedback::slowedLabel(5));
    EXPECT_EQ(Label::Exhausted6, conditionfeedback::exhaustedLabel(6));
    EXPECT_EQ(Label::None, conditionfeedback::exhaustedLabel(7));
    EXPECT_TRUE(conditionfeedback::encode(0, 7, Label::Immune).empty());
    EXPECT_TRUE(conditionfeedback::encode(7, 0, Label::Immune).empty());
    EXPECT_TRUE(conditionfeedback::encode(7, 8, Label::None).empty());
}

TEST(ConditionFeedback, rejects_invalid_targets_text_and_speech) {
    for (const auto *payload : {"", "3|-1|2|4|Immune", "cc1|7|8|Immune", "cc1|7|8|D|I",
                                "cc1|7|8|", "cc1|7|0|I", "cc1|07|8|I", "cc1|7|08|I",
                                "cc1|7|+8|I", "cc1|7|-8|D", "cc1|7|8 |D", "cc1|7||D",
                                "cc1|7|4294967296|D", "cc1|7|8|X", "cc1|7|8"}) {
        EXPECT_FALSE(conditionfeedback::decode(payload, 7)) << payload;
    }
}

TEST(ConditionLayout, keeps_both_taris_stacks_above_crowded_names) {
    using namespace conditionlayout;
    // Approximate 1920x1080 name bounds from each of the two guest views.
    for (bool second : {false, true}) {
        std::vector<Box> names = second
            ? std::vector<Box>{{949, 297, 1080, 319}, {899, 340, 1075, 363}, {931, 359, 984, 382}}
            : std::vector<Box>{{930, 294, 1065, 316}, {869, 319, 1045, 342}, {906, 329, 966, 351}};
        const Box stack = second ? Box{825, 321, 983, 389} : Box{818, 272, 978, 340};
        ASSERT_TRUE(std::any_of(names.begin(), names.end(), [&](Box name) { return overlaps(stack, name, 0); }));
        auto placed = place(stack, names, 1080, 5);
        EXPECT_EQ(stack.left, placed.left);
        EXPECT_EQ(stack.right, placed.right);
        EXPECT_EQ(stack.bottom - stack.top, placed.bottom - placed.top);
        EXPECT_LE(placed.bottom, names.front().top - 5);
        std::reverse(names.begin(), names.end());
        EXPECT_EQ(placed.top, place(stack, names, 1080, 5).top);
        EXPECT_EQ(stack.top, place(stack, {}, 1080, 5).top);
    }
}

TEST(ConditionLayout, keeps_clear_targets_stable_and_uses_space_below_top_edge) {
    using namespace conditionlayout;
    const Box stack{100, 12, 200, 62};
    std::vector<Box> names{{300, 10, 400, 50}};
    EXPECT_EQ(stack.top, place(stack, names, 600, 4).top);
    names.push_back({140, 20, 260, 40});
    auto first = place(stack, names, 600, 4);
    EXPECT_EQ(44, first.top);
    names.push_back(first);
    auto next = place(stack, names, 600, 4);
    EXPECT_EQ(98, next.top);
    EXPECT_EQ(4, place({100, -10, 200, 40}, {}, 600, 4).top);
    EXPECT_EQ(596, place({100, 580, 200, 630}, {}, 600, 4).bottom);
}

TEST(ConditionLayout, moves_above_damage_and_speech_without_moving_either) {
    using namespace conditionlayout;
    const Box label{845, 306, 948, 340};
    const Box damage{870, 272, 925, 306};
    const Box speech{850, 221, 980, 261};
    const Box name{870, 319, 1050, 342};
    EXPECT_TRUE(overlaps(place(label, {name}, 1080, 5), damage, 0));
    auto placed = place(label, {speech, damage, name}, 1080, 5);
    EXPECT_EQ(216, placed.bottom);
    EXPECT_EQ(label.left, placed.left);
    EXPECT_EQ(label.right, placed.right);
}
