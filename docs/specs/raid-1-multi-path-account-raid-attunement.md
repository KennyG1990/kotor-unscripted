---
id: RAID-1
title: Account-Wide Multi-Path Raid Attunement Gates Over Existing Revan Echoes
repo: kotor-coop
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, raid, progression
source_ref: kotor-coop/kotor_player2/{mmo_raids.py,sandbox_server.py,sandbox_cluster.py,mmo_crafting.py,mmo_comlink.py}
commits: 78e16e7 (main)
validation: validation/2026-12-06-faction-raid-group-progression-wave.json (test_raid_attunement.py + 4/4 live OpenGL progression probe + raid1-comlink-attunement.png)
---

# [RAID-1] Account-Wide Multi-Path Raid Attunement Gates Over Existing Revan Echoes

## Problem

Players can currently walk straight into endgame raids (`raid_leviathan`, `raid_star_forge`, `raid_ravager`, `raid_trayus`, `raid_revan`) based solely on optional level checks (`enforce_raid_level_gate`), bypassing faction progression and crafting loops while [sandbox_server.py](./kotor_player2/sandbox_server.py#L5595) only tracks passive `revan_echoes` toggles.

## Scope & Target Functions

- `kotor-coop/kotor_player2/sandbox_server.py`: extend `revan_echoes` + add `raid_attunements` state in `players.json` (`_ensure_player`), enforce entry checks inside `_travel_to_zone()` / shuttle boarding when `config.enforce_raid_level_gate` (or attunement toggle) is active, and add `!attune` progress tracker.
- `kotor-coop/kotor_player2/flashpoint.py`: award `fp_enclave` mastery attunement token on Stage 4 clear (`Archon Vaelor`).
- `kotor-coop/kotor_player2/mmo_comlink.py`: surface missing attunement steps and direct next objectives in World & Raid UI.

## Design & Contracts

- **Anti-Busywork Multi-Path Rule (3–4 Steps Max):** Each raid tier (`leviathan`, `star_forge`, `ravager`, `trayus`, `revan`) unlocks **account-wide** (persisted by player identity across zones and restarts) upon completing ANY **1** of 3 distinct paths:
  1. *Faction Path:* Reach Rank 2 (`250+` rep in `factions.py`) + finish the faction's 1-step `HiddenQuestSpec` (`hidden_quest`).
  2. *Dungeon Mastery Path:* Complete `fp_enclave` (`flashpoint.py`) Stage 4 cleanly (plus preceding raid tier echo for Apex `raid_revan`).
  3. *Crafter Key Path:* Assemble and bind a **Hyperspace Transponder Key** crafted in `CRAFT-2` using planetary nodes (`CRAFT-1`) + `1` mid-tier trophy/shard.
- **No Unwanted Locks on Casual Dev Hosts:** Server admins retain a Conan-style RCON / `SandboxServerConfig` flag (`enforce_raid_attunement`, default `True` in Standard/Hardcore presets, `False` in Relaxed/Testing presets).

## Acceptance Criteria

- Unattuned players attempting `!travel raid_star_forge` or boarding the shuttle receive a clear 1-line objective breakdown showing how many steps remain on their preferred path (`!attune`).
- Unlocking via any of the 3 paths persists in `players.json`, survives server restart and `k1 <-> k2` epoch transfers, and unlocks entry cleanly.
- Apex `raid_revan` requires prior `revan_echoes` completion OR a forged Apex Transponder Key.

## Negative & Edge-Case Checks

- Unattuned party members cannot piggyback through `!rally` onto a raid shard when attunement enforcement is enabled (rejected cleanly with `!attune` instructions).
- Crafting/using a Hyperspace Transponder Key consumes the single-use key atomically before granting persistent attunement (no infinite multi-player key sharing from one craft).

## Validation

- Verified unit & negative tests in `tests/test_raid_attunement.py` covering all 3 unlock paths, `!rally` / cluster piggyback rejection, single-use Transponder Key atomicity, and `enforce_raid_attunement=False` preset override.
- Verified live OpenGL engine probe (`tools/mmo_progression_live_probe.py`, `raid1-comlink-attunement.png`).
