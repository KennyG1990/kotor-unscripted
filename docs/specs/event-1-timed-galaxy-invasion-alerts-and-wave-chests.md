---
id: EVENT-1
title: Timed Galaxy Invasion Alerts, Multi-Wave Defense Events, and Shared Reward Chests
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, world, multiplayer, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/{mmo_events.py,mmo_chat_commands.py,mmo_director.py,sandbox_server.py,sandbox_cluster.py,mmo_crafting.py}, kotor-coop/tests/test_galaxy_invasions.py
commits: main (Wave 2: ARCH-2, NET-5, MERC-1, EVENT-1, BOUNTY-1 & AAR Bug Sweep)
validation: validation/2026-12-08-arch2-net5-merc1-event1-bounty1-e2e.json (all_passed=True, orphans=0; live E2E event1_live non_participant_rejected=True, duplicate_claim_rejected=True, salvage_cores=2), pytest tests/test_galaxy_invasions.py + full pytest (2161 passed, 0 warnings)
---

# [EVENT-1] Timed Galaxy Invasion Alerts, Multi-Wave Defense Events, and Shared Reward Chests

## Problem

Wilds and frontier camps (`CAMP_BLUEPRINTS_BY_ZONE` in [sandbox_server.py](./kotor_player2/sandbox_server.py#L211)) sit passively until players walk into tether radius. Without scheduled realm-wide public events, casual solo grinders rarely cross paths or experience spontaneous co-op group defense moments outside scheduled raids.

## Scope & Target Functions

- `kotor-coop/kotor_player2/sandbox_cluster.py`: schedule periodic `[ALERT]` invasions every `event_interval_sec` (default `2700s` / `45m`, configurable in `SandboxServerConfig` + RCON `trigger_event [zone]`) across active populated shards (`manm26aa` -> `manm27aa` / `danm14aa` / `tat_m18aa` / `korr_m36aa` / `303nar` / `401dxn`).
- `kotor-coop/kotor_player2/sandbox_server.py`: implement `InvasionEventState` driving `2m` countdown announcement -> `2–3` lieutenant waves scaled to active shard player count (up to cap) -> Event Commander + shared timed reward cache (`PLC_METAL_CASE`, dropping `CRAFT-1` Salvage Cores, credits, and faction standing).

## Design & Contracts

- **Safe-Zone & Story-Off Isolation:** Invasions spawn **only** inside non-sanctuary outdoor frontier/contested coordinates (never inside spaceport interior spawn pads or player strongholds/ships), keeping newly arriving or AFK guests safe (`hero` arrival clearance `>= 25m` from spawn point).
- **Participation Eligibility Without Kill-Stealing:** Any player dealing damage, healing an engaged ally, or soaking boss/commander abilities inside the event radius during waves unlocks the shared timed victory cache (`180s` claim window) and XP/rep reward—eliminating ninja-looting and encouraging pickup teamwork.
- RCON exposes `event status` and `event start <zone>` so server admins/harnesses can trigger events deterministically during testing.

## Acceptance Criteria

- Scheduled or RCON-triggered Galaxy Invasion broadcasts cross-shard countdown `[ALERT]`, spawns multi-wave hostiles at verified frontier walkmesh coordinates, scales wave HP by `enemy_hp_multiplier`, and awards shared Salvage Cores + rep on Commander defeat.
- Unresolved invasions expire cleanly after `600s` and despawn leftover event mobs/props so shards never accumulate orphaned NPCs.

## Negative & Edge-Case Checks

- Multiple invasion timers never stack overlapping waves on the same shard simultaneously (`active_event` lock).
- Players standing AFK in a distant cantina or hub spawn never draw event aggro or loot rewards without participation.
- Server restart or zero-player shard idle cleanup clears event props cleanly.

## Validation

- **Unit & State-Machine Tests:** Covered in `tests/test_galaxy_invasions.py` and full suite (`2161 passed, 0 failed, 0 warnings`).
- **Live Hidden-Engine E2E (`validation/2026-12-08-arch2-net5-merc1-event1-bounty1-e2e.json`):** `event1_live` executed RCON `event start tar_m03aa` (`>= 25m` frontier anchor clearance), cleared Wave 1 -> Wave 2 -> Commander -> shared `PLC_METAL_CASE` chest spawn, rejected non-participant claim (`WingMate`), granted `2` Salvage Cores on first participant claim (`WaveHero`), rejected duplicate claim, and verified clean RCON stop/teardown with `orphan_engine_count = 0`.
