---
id: GUIDE-1
title: Remove the Player `!` Commands, the Host Switch and the Hint Replies
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: In Progress
labels: ux, immersion, multiplayer, cleanup, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/mmo_chat/dispatch.py, kotor-coop/kotor_player2/mmo_server/config.py, kotor-coop/kotor_player2/crafting/commands.py, kotor-coop/kotor_player2/world_director/world_events.py, kotor-coop/tests; Ken's requests, 2026-12-10 (#246)
commits: cc1f751 (dispatcher, switch, tests), stage 2 (player-facing text)
validation: Partial (pytest 2,303 passed, 3 known CRLF failures; hidden-game typed-command run pending)
---

# [GUIDE-1] Remove the Player `!` Commands, the Host Switch and the Hint Replies

## Problem

Retire player chat commands, the host switch and command hints.

Since DIEGETIC-1 (2026-12-07), players already get only the chat channels. About 85 other `!` commands still exist:
- as typed duplicates of things players do at terminals, NPCs and objects (for example `!craft`, though clicking a workbench opens the crafting screen);
- for admins (`admin_players`);
- behind the host switch `allow_player_chat_commands`, which can hand them all back to players;
- as the way 17 test files drive features.

A player who types one gets a hint reply ("use a workbench"). That reply is itself the game talking through a command.

## Scope & Target Functions

- `mmo_chat/dispatch.py`: the command branches in `_process_chat_and_clicks`, the gate, and `_diegetic_redirect_hint`.
- `mmo_server/config.py`: `allow_player_chat_commands`, plus wherever the launcher, CLI or RCON set it.
- Handlers reached only from typed commands, for example in `crafting/commands.py`, `world_director/world_events.py` and `mmo_chat/*`.
- The tests that drive features with typed commands.

## Design & Contracts

- **Kept:**
  - the chat channels: `!g`, `!gchat`, `!w`, `!tell`, `!whisper`, `!r`, `!o`, `!opschat`;
  - the replies the game's own screens send: `!_menu` and `!_startzone`.
- **Any other `!word` is ordinary speech.** No system reply, no hint.
- **Systems stay; only the typed entry goes.** Functions reached from the world (terminals, NPCs, clicks, menus) are untouched.
- **A gap is listed, not deleted.** Where a feature had only a typed command and no in-world path, its system code stays and goes on the gap list. GUIDE-2 to GUIDE-4 give each one a way in through the world.
- **Admin-only tools** (`!settime`, `!spawn`) stay, answered only for `admin_players`, until the RCON console offers them. RCON (`sandbox_cluster.execute_rcon`) has no time or spawn command yet, and that file belongs to Antigravity, so adding them is a separate task. Players never get them.
- **Tests** call the systems directly, as the world paths do, instead of typing commands.

## Acceptance Criteria

1. The dispatcher has no gameplay `!` branches. Only the chat channels, the screens' replies and the two admin tools remain.
2. `allow_player_chat_commands` is gone from the config, launcher, CLI and RCON.
3. Typing `!craft`, `!travel` or `!help` produces no system reply.
4. Every removed command has an in-world path or is on the filed gap list.
5. The full test suite passes with no test typing a gameplay command.

## Negative & Edge-Case Checks

- Menu picks (`!_menu <n> <nonce>`) still work, including after a menu expires or the player walks away.
- Whispers, replies and ops chat still route to the right players.
- A server config file that still contains `allow_player_chat_commands` loads without error, and the key is ignored.
- A player typing `!settime` or `!spawn` changes nothing and gets no reply; an admin's still works.

## Gaps found (2026-12-10)

These features had only a typed command. Their code stays, and GUIDE-2/3 give each a way in through the world (full list with file references on #263):
- guilds, player-to-player trade, player vendor deeds and deploying;
- crafting work-order posting, schematic learning, salvage, transponder keys, biochem beyond the featured recipes, survey, reverse engineering, repair, harvester deeds, deploying and status;
- ops groups, party rally, PvP peace on demand, leaving a faction, prestige classes;
- unstuck outside hubs, abandoning quests, resting with a medpac, death-recap replay, taunt outside hubs;
- free-form lieutenant talk and personality; RCON set-time and spawn.

## Validation

- `pytest` full suite.
- A hidden-game run in which a player types removed commands and sees only their own chat line.
