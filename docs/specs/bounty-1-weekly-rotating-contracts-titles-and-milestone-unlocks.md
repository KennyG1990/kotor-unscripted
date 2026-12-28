---
id: BOUNTY-1
title: Weekly Rotating Galaxy Bounties, Streak Multipliers, and Alignment/Faction Titles
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, quests, progression, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/{mmo_bounties.py,mmo_progression.py,mmo_chat_commands.py,mmo_comlink.py,sandbox_server.py}, kotor-coop/engine/include/reone/game/coopsession.h, kotor-coop/engine/src/libs/game/{coopfree.cpp,coopchatsession.cpp}, kotor-coop/tests/test_weekly_bounties_and_titles.py
commits: main (Wave 2: ARCH-2, NET-5, MERC-1, EVENT-1, BOUNTY-1 & AAR Bug Sweep)
validation: validation/2026-12-08-arch2-net5-merc1-event1-bounty1-e2e.json (all_passed=True, orphans=0; live E2E bounty1_live forged_title_rejected=True, equipped_darth=True, cpp_chat_prefix_seen=True), C++ GTest (474/474 passed, bounty1_chat_title_prefixes_public_chat_and_not_commands), full pytest (2161 passed, 0 warnings)
---

# [BOUNTY-1] Weekly Rotating Galaxy Bounties, Streak Multipliers, and Alignment/Faction Titles

## Problem

[dynamic_quests.py](./kotor_player2/dynamic_quests.py) tracks `quests_completed` and `dynamic_quests_completed` as raw integers in `players.json`, offering neither a shared weekly objective across the server nor visible prestige titles and cosmetic unlocks tied to Dark/Light alignment milestones (`RACE-1`/`RACE-2`) and faction mastery.

## Scope & Target Functions

- `kotor-coop/kotor_player2/dynamic_quests.py`: add `generate_weekly_bounties(year, iso_week, *, server_seed=...)` building 3 shared galaxy-wide curated contracts per ISO week (`1` Elite Fugitive Hunt, `1` Cross-Sector Sabotage/Salvage, `1` High-Court Murder Arbitration).
- `kotor-coop/kotor_player2/sandbox_server.py` & `mmo_comlink.py`: persist `weekly_progress`, `bounty_streak`, `unlocked_titles`, and `active_title` in `players.json` (`_save_players`); add `!bounty`, `!title [set <id>|list]`, chat prefix rendering (`[<Title>] Speaker: ...`), and Light/Dark milestone checks (`goodEvil <= 10` / `goodEvil >= 90`).

## Design & Contracts

- **Deterministic ISO-Week Rotation:** All shards across one cluster compute identical weekly targets from `(iso_year, iso_week, server_seed)` so guildmates on different planets work toward the same 3 Weekly Bounties simultaneously.
- **Streak & Prestige Rewards (Zero Inflation):** Clearing all `3/3` in an ISO week increments `bounty_streak` (`+10%` Salvage Core/token bonus capped cleanly at `3` weeks, without breaking `STRESS-1` credit sinks) and unlocks milestone rewards:
  - Collectible chat/profile titles (`[Ahto Arbiter]`, `[Dread Slayer]`, `[Mandalorian Hunter]`, Dark Stage 4 `[Sith Ascendant]`, Light `[Paragon Sentinel]`).
  - Cosmetic saber color crystals & special `RACE-2` skin/palette tokens stored in `players.json` without inflating combat DPS ceiling.

## Acceptance Criteria

- Every player on a cluster sees identical 3 weekly contracts (`!bounty`), completes them cleanly through existing `dynamic_quests.py` interactions, persists progress across shards/restarts, and toggles earned titles (`!title`) in chat and rosters.
- Reaching full Dark Side (`0..10`) or Light Side (`90..100`) awards the corresponding alignment title once per character.

## Negative & Edge-Case Checks

- Completing the same weekly contract slot twice in the same ISO week is rejected (`already claimed this week`), preventing streak or reward farming.
- Arbitrary user-typed strings passed to `!title set <name>` are rejected against `prec['unlocked_titles']` whitelist (no forged admin/NPC prefixes or chat injection).
- Week rollover resets `weekly_progress` cleanly while expiring streak only if an entire week was missed.

## Validation

- **C++ & Python Unit Tests:** Covered in `CoopNetTest.bounty1_chat_title_prefixes_public_chat_and_not_commands` (`474/474` C++ GTests passed) and `tests/test_weekly_bounties_and_titles.py` (full suite `2161 passed, 0 failed, 0 warnings`).
- **Live Hidden-Engine E2E (`validation/2026-12-08-arch2-net5-merc1-event1-bounty1-e2e.json`):** `bounty1_live` verified `!bounty`, rejected spoofed `!title set ADMIN_FAKE` against server whitelist, unlocked `Darth` at alignment `<= 10`, equipped `[Darth]` via `!title set Darth`, and observed `[Darth] WaveHero: ...` emitted verbatim through C++ `coopchat` while commands remained unprefixed (`orphan_engine_count = 0`).
