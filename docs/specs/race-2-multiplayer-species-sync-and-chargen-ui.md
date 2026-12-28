---
id: RACE-2
title: Multiplayer SpeciesLook Protocol Replication, In-Game CharGen Picker, and Zabrak/Devaronian Stage 4 Calibration
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, character, networking, ui
source_ref: engine/include/reone/net/protocol.h, engine/src/libs/game/{coopreplication.cpp,coopsession.cpp,coopfree.cpp,darksidecorrupt.cpp,species.cpp,harnesscommands.cpp,object/creature.cpp,gui/chargen.cpp,gui/chargen/portraitselect.cpp}, kotor_player2/{engine.py,sandbox_server.py}, tools/race2_multiplayer_species_probe.py
commits: 7316308 (main)
validation: validation/2026-12-06-race-2-multiplayer-species-sync-and-chargen.json
---

# [RACE-2] Multiplayer SpeciesLook Protocol Replication, In-Game CharGen Picker, and Zabrak/Devaronian Stage 4 Calibration

## Problem

`RACE-1` proved all 23 Tier 1 & Tier 2 playable species and Dark Side corruption locally via `setspecies` and `setalign`, leaving three gaps identified during live visual inspection (`AAR-2026-12-06-01`, `AAR-2026-12-06-02`):

1. `SpeciesLook` (`speciesId`, `skinVariant`, `accentVariant`, `headResRef`) is not serialized in `kFieldLook` or `GuestCharacter` inside [protocol.h](./include/reone/net/protocol.h), so connected peers render vanilla default appearances instead of each player's chosen species.
2. Players lack an interactive in-game CharGen GUI selector for species, skin/accent palette, and live Neutral-to-Dark-Side alignment preview.
3. Visual inspection of `race1-darkside-showcase.png` and `race1-remaining-16-species-darkside.png` showed `Zabrak` `skin=1` (`P_Bao_DurH`) reading warm tan due to low base chroma (`s ~ 0.06..0.10`) damped by `organicMaskWeight`, and `Devaronian` (`N_DevH01`, orange `s ~ 0.90`) keeping excessive copper saturation at Stage 4.

## Scope & Target Functions

- `kotor-coop-player2/include/reone/net/protocol.h`: extend `kFieldLook` (`ReplicaLook`) and optional `GuestCharacter` trailer with bounded `speciesId`, `skinVariant`, `accentVariant`, `headResRef`; bump `kProtocolVersion` only with backward-safe bounds checks.
- `kotor-coop-player2/src/libs/game/coopreplication.cpp` & `coopsession.cpp`: replicate `Creature::speciesLook()` host -> clients and guest arrival -> host (`GuestCharacter`).
- `kotor-coop-player2/src/libs/game/darksidecorrupt.cpp`: tune `organicMaskWeight()` low-chroma floor for `zabrak` and intensify Stage 4 chroma drain for high-saturation orange `devaronian` skin.
- `kotor-coop-player2/src/libs/game/gui/chargen/` & `kotor-coop/kotor_player2/profile.py`: add species/palette controls plus Stage 0 vs Stage 4 live preview toggle without breaking `SW_HIDE`/headless automation.

## Design & Contracts

- `ReplicaLook` validates `speciesId` against `findPlayableSpecies()`, clamps `headResRef` length `<= 32` ASCII lowercase, and falls back safely to `""` (vanilla Human) on unknown IDs so decoders reject over-long/malformed strings cleanly (`kMaxStringBytes`).
- `coopreplication.cpp` removes the temporary `speciesLook().empty()` suppression once authoritative `ReplicaLook` carries `speciesId`, applying `creature.setSpeciesLook(...)` only on diff change so per-tick snapshots stay flicker-free.
- CharGen UI reads `allPlayableSpecies()` directly so all 23 Tier 1 & Tier 2 options, legal head choices, and palette labels remain single-sourced; clicking the Dark Side Preview toggle temporarily calls `setGoodEvil(0)` / `setGoodEvil(50)` on the Chargen presentation model without altering saved alignment.

## Acceptance Criteria

- Two or more clients connected over `--single-port-mux` observe each other's exact chosen T1/T2 species, palette, and Dark Side stage after spawn, weapon swap, and cross-shard travel (`k1 <-> k2`).
- Players can pick all 23 species and palettes directly in CharGen and preview Neutral (`50`) vs Stage 4 (`0`) appearance live before entering the world.
- Re-captured showcase renders `Zabrak` `dathomirian_crimson` (`skin=1`) as vivid red at Neutral `50` and `Devaronian` Stage 4 with unmistakable pale-ash corruption and veins.

## Negative & Edge-Case Checks

- Truncated `GuestCharacter` saves written before `RACE-2` decode cleanly with default empty `SpeciesLook` (no crash or disconnect).
- Unknown `speciesId` or invalid `skinVariant` over wire packets fails decoding or safely clamps without arbitrary model paths reaching `models.get()`.
- Rapid CharGen species cycling across Tier 1 (`ModelType::Character`) and Tier 2 (`ModelType::Droid`) never leaks GL textures or leaves orphaned head attachments.

## Validation

- C++ unit & session tests (`tests.exe --gtest_filter="Species*:NetRoundTrip*:NetCoverage*:CoopDedicatedSessionTest.*:CraftForgeTest.*"`): **69/69 passed** across 7 suites (`2885 ms`), covering `EntityLook` `SpeciesLook` + `goodEvil` wire encoding/bounds, `GuestCharacter` Tag-3 backward compatibility, Zabrak crimson & Devaronian Stage 4 pixel calibration, and multi-client session species/alignment replication.
- Python suite (`pytest tests/test_sandbox_server.py tests/test_starting_build.py tests/test_alignment.py tests/test_spec_sheets.py tests/test_sync_github_projects.py`): **85/85 passed** (`20.53s`), including `create_guest` quick-creation priority protection and C++ alignment adoption across reconnects (`_sync_guest_party_and_pvp`).
- Live multi-client OpenGL probes (`tools/species_darkside_showcase.py` + `tools/race2_multiplayer_species_probe.py` over `--single-port-mux`, `ORPHAN_ENGINE_COUNT=0`):
  - CharGen UI navigation (`BTN_SPECIES`, `BTN_SKIN`, `BTN_DS_PREVIEW`) spawned Twi'lek (`skin=1`) replicated live to remote peer `Bravo`.
  - Live `coopsandbox set_species` / `set_alignment` synced `zabrak` Crimson Stage 4, `wookiee` Hanharr Black (`skin=4`), and `devaronian` Stage 4 across clients and persisted Zabrak Stage 4 cleanly across client disconnect + reconnect.
  - Visual PNG inspections confirmed vivid Darth-Maul crimson (`head_geo` fixed) in `race1-darkside-showcase.png`, aligned K2 CharGen picker controls in `race2-chargen-species-picker.png`, side-by-side multi-client species in `race2-multiplayer-species-sync.png`, and pale cracked ash Devaronian Stage 4 in `race2-devaronian-stage4.png`.
  - Sanitized summary: `validation/2026-12-06-race-2-multiplayer-species-sync-and-chargen.json`.
