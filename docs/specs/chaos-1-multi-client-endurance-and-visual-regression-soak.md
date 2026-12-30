---
id: CHAOS-1
title: Multi-Client Endurance, Concurrency Chaos & Visual Regression Soak Harness
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: In Progress
labels: testing, reliability, multiplayer, graphics, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/tools/chaos_soak_probe.py, kotor-coop/tools/mmo_multi_client_sync_probe.py, kotor-coop/tools/playthrough_harness.py, kotor-coop/tests/test_chaos_soak.py
commits: See validation/2026-12-10-chaos-1-phase-a-soak.json & Project #9
validation: Phase A VERIFIED (validation/2026-12-10-chaos-1-phase-a-soak.json: 8/8 clients, 10/10 checks, 0.29% RSS growth, 0 drops, 0 orphans); Phase B awaiting Claude MOUNT-2/FORMS-2..4/HOTBAR-2 merge
---

# [CHAOS-1] Multi-Client Endurance, Concurrency Chaos & Visual Regression Soak Harness

## Problem

Point-in-time feature tests verify individual systems in short bursts, but multi-player sessions surface ordering races, state-desync drift, Null-RHI memory growth, reconnect edge cases, economy concurrency bugs, and visual HUD/portrait regressions only under sustained multi-client pressure. Because manual multi-player testing before advertising does not scale, the mod needs a repeatable automated 8-client chaos, concurrency, and visual-regression harness that stresses every active gameplay loop end-to-end.

## Scope & Target Functions

- `kotor-coop/tools/chaos_soak_probe.py`: multi-shard & 8-client headless (`visible=False`) endurance orchestrator, randomized zone/combat/economy/reconnect workload generator, RSS monitor, and sanitized JSON + contact-sheet emitter
- `kotor-coop/tools/mmo_multi_client_sync_probe.py` & `kotor-coop/tools/playthrough_harness.py`: reused shard/client launch & console helpers (extend cleanly rather than duplicating launcher scaffolding)
- `kotor-coop/tests/test_chaos_soak.py`: unit & schema tests for harness workload planning, chaos seed determinism, RSS growth threshold checks, and sanitized validation report generation
- `kotor-coop/validation/YYYY-MM-DD-chaos-1-soak.json`: share-safe benchmark and soak report artifact (zero machine paths, tokens, or binaries)

## Design & Contracts

- **Lane:** Antigravity (zero overlap with Claude's C++ engine/combat files; purely Python test & harness code consuming the staged `play/fork/engine.exe` binary).
- **Host Isolation Contract:** Every spawned shard and client MUST run with `visible=False`, ephemeral UDP ports (`!= 27015`), `REONE_COOP_LOOPBACK=1`, isolated `ProfileStore`/`SettingsPage` run directories, and guarantee `ORPHAN_ENGINE_COUNT == 0` in `finally` teardown.
- **Phase A (Baseline Endurance — runs in parallel with Claude, zero mount/form-UI dependencies):**
  - Spin up a multi-zone Null-RHI dedicated cluster (`tar_m02aa`, `tat_m17aa`, `ebo_m12aa`, and `ARENA-1` Combat Holodeck) with up to 8 concurrent clients.
  - Drive sustained combat ticks, `REVIVE-1` hold-E channeled revives under boss ground telegraphs, rapid cross-shard zone warps, concurrent bank/crafting/vendor economy transactions (`RACE-1`/`STRESS-1` invariants), and intentional ENet disconnect/reconnect storms (`rejoinToken`).
  - Sample Null-RHI server host RSS periodically across the soak window and assert post-warmup RSS growth plateaus within `< 15%`.
  - Capture OpenGL FBO frames (`visible=False` -> PNG -> contact sheet inspected via `read_file`) verifying `RACE-4` species portraits, HUD portraits, and multi-peer combat animations show zero broken textures or stray geometry.
- **Phase B (Post-Claude Integration Gate — runs after `MOUNT-2`, `FORMS-2..4`, and `HOTBAR-2` merge to `main`):**
  - Verify legacy `CommandType::ToggleMount = 35` sent by a simulated stale peer is ignored cleanly by the host without crash or disconnect, and mismatched `coopBuildVersion` peers are rejected cleanly.
  - Verify `FORMS-2` action-bar slot 0 form selection + `*` active badge syncs across host/guest and `F2`/`F3` no longer trigger form switching.
  - Verify `FORMS-3` form unlocks, rank (`Initiate`/`Adept`/`Master`), and training-point persistence survive save/load and reconnect, and host rejects guest rank/point tampering.
  - Verify `FORMS-4` widened active-form wire byte round-trips all Saga forms (`Djem So`, `Vaapad`, `Jar'Kai`, `Sokan`) across connected peers.
  - Verify `HOTBAR-2` Quick Wheel renders cleanly with smooth hover growth at both `1280x720` and `1920x1080` via captured PNG inspection.

## Acceptance Criteria

- Phase A completes deterministically with zero server crashes, zero desyncs on bank/crafting/revive state, `< 15%` post-warmup Null-RHI RSS growth, clean `RACE-4` contact-sheet frames, and `ORPHAN_ENGINE_COUNT == 0`.
- Phase B verifies all post-Claude combat/forms/wheel/mount-retirement integrations on `main` and writes a clean, path-scrubbed `validation/YYYY-MM-DD-chaos-1-soak.json` report.

## Negative & Edge-Case Checks

- Host under simultaneous 8-client zone transitions + reconnect storm never deadlocks (`PlayersLock`/`_bank_lock`) or duplicates credits/items.
- Aborting mid-soak or failing a sub-check still tears down every child process cleanly (`ORPHAN_ENGINE_COUNT == 0`) and marks the report `FAILED` rather than `PARTIAL`/`VERIFIED`.
- Out-of-range/unknown form ID bytes and retired `CommandType::ToggleMount = 35` packets from malformed/legacy clients never crash the host or corrupt peer state.

## Validation

- `NO_PROXY=127.0.0.1,localhost python -m pytest tests/test_chaos_soak.py` -> `4 passed` (deterministic schedule, retired mount/hotkey exclusion, RSS plateau threshold + negative leak test, report sanitization + contact sheet stitching, mid-soak abort cleanup).
- Phase A Baseline Soak (`VERIFIED` in `validation/2026-12-10-chaos-1-phase-a-soak.json`): `python tools/chaos_soak_probe.py --target-clients 8 --min-free-ram-mb 1200 --seed 20261210 --soak-sec 12` -> `status: VERIFIED`, `8/8` concurrent isolated clients, `10/10` live checks (`RACE-4` Twi'lek/Chiss FBO portraits, `ARENA-1` Holodeck + `FORMS-1` + `FORCE-1` Force Lightsabers/Repulse with zero credit leak, `REVIVE-1` channeled hold-E revive under crimson telegraph, multi-shard `ebo_m12aa` warp, `ChaosZabrak` abrupt kill + duplicate-impostor rejection + `rejoinToken` seat reclaim, 3-thread bank/shop/craft credit & vault conservation, Null-RHI host RSS growth `0.29%` [`343.1 -> 344.1 MB`, `0` packet drops], `12/12` `LOAD-1` NDJSON streams clean, `4`-tile `1280x776` OpenGL FBO contact sheet visually inspected via `read_file`, `ORPHAN_ENGINE_COUNT=0`).
- Pending Phase B integration soak after Claude merges `MOUNT-2`, `FORMS-2..4`, and `HOTBAR-2` (`tools/smoke_reone.py` `free`/`story` + `tools/friend_seat_bot_check.py` + `CHAOS-1` Phase B checks).
