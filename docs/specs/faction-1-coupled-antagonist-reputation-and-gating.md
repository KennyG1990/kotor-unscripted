---
id: FACTION-1
title: Antagonist Reputation Coupling and Faction Gating Across All 11 Galaxy Factions
repo: kotor-coop
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, factions, progression
source_ref: kotor-coop/kotor_player2/{factions.py,sandbox_server.py,mmo_comlink.py}
commits: 78e16e7 (main)
validation: validation/2026-12-06-faction-raid-group-progression-wave.json (4/4 test_factions.py + 4/4 live OpenGL progression probe + faction1-comlink-standings.png)
---

# [FACTION-1] Antagonist Reputation Coupling and Faction Gating Across All 11 Galaxy Factions

## Problem

[factions.py](./kotor_player2/factions.py) already defines `FactionSpec.rivals` across its 11 factions (`jedi_order`, `sith_academy`, `hidden_beks`, `black_vulkars`, `the_exchange`, `bounty_guild`, `czerka`, `sand_people`, `wookiee_resistance`, `genoharadan`, `republic_fleet`), but reputation mutations in `sandbox_server.py` currently only increment the target faction—allowing one character to reach Grandmaster standing in mutually hostile orders simultaneously (`jedi_order` + `sith_academy`).

## Scope & Target Functions

- `kotor-coop/kotor_player2/factions.py`: validate symmetric/declared `rivals` graph across all 11 `FACTIONS`, add helper `apply_reputation_delta(prec, faction_id, delta)` + `can_access_faction_feature(prec, faction_id, min_rep)`.
- `kotor-coop/kotor_player2/sandbox_server.py`: route quest completions (`_complete_dynamic_quest`), faction quests, and raid/boss rep rewards through `apply_reputation_delta()`, updating `reputation`, `unlocked_perks`, and revoking rival rank perks if standing drops below threshold.
- `kotor-coop/kotor_player2/mmo_comlink.py`: surface active standings & rival conflicts inside Comlink Factions view (`!rep`).

## Design & Contracts

- **Coupled Decay Rule:** Earning `+R` reputation with `faction_id` (`R > 0`) deducts `max(1, int(round(R * 0.50)))` standing from every active rival listed in `spec.rivals` (floored at `0`, persisted atomically under `shared_players_lock` via `_save_players()`).
- **Antagonist Gating:** Trainers, HQ quartermasters (`CRAFT-2` faction schematics, `RAID-1` faction attunement arc), and faction cantina mercenaries (`MERC-1`) require BOTH (1) `rep[faction_id] >= required_threshold` AND (2) no declared rival currently sitting above Rank 1 (`>= 100` standing), forcing meaningful allegiance choices.
- Players switching sides later can redeem/grind back standing legitimately because the rival deduction symmetrically brings down their former order.

## Acceptance Criteria

- All 11 factions deduct `50%` standing from their declared `rivals` whenever positive rep is awarded across quests, bounties, and raids.
- Dropping a rival faction below a rank threshold removes that rank's newly gated vendor/mercenary/trainer access cleanly without corrupting learned base character stats.
- Gaining Sith Academy standing naturally locks Jedi Order & Republic Fleet exclusives while keeping neutral switching recoverable through effort.

## Negative & Edge-Case Checks

- Negative rep penalties (`false_accuse` in murder mysteries, e.g. `-40` rep) clamp cleanly at `0` and MUST NOT invert into positive standing grants for rival factions.
- Unknown or empty `faction_id` fails closed as a no-op without mutating `prec['reputation']`.
- Concurrent rep saves across shards never lose rival updates when holding `players_lock`.

## Validation

- Verified unit & thread-concurrency tests in `tests/test_factions.py` (4/4 passed: all 12 `FACTIONS` rival deductions, rank-drop perk pruning, negative-delta clamping, rival quartermaster/hidden quest blocks, `RLock` safety, and `ModMenuModel` UI bounds).
- Verified live OpenGL engine probe (`tools/mmo_progression_live_probe.py`, `faction1-comlink-standings.png`).
