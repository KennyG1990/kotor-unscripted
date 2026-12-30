---
id: LOAD-1
title: Engine Progressive Per-File Load Telemetry (NDJSON) & Live Loading Screen Errors
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: enhancement, diagnostics, ux, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/sandbox_cluster.py:321, kotor-coop/engine/src/libs/system/loadtelemetry.cpp, kotor-coop/engine/src/libs/game/gui/loadscreen.cpp
commits: See validation/2026-12-10-load1-load2-launcher-ui-signoff.json & Project #9
validation: VERIFIED (validation/2026-12-10-load1-load2-launcher-ui-signoff.json): C++ GTest 4216 passed (13 pre-existing skipped, 0 failed), hidden --nullrhi boot + negative checks, LoadingScreen FBO PNG, smoke_reone free/story + friend_seat_bot_check, ORPHAN_ENGINE_COUNT=0
---

# [LOAD-1] Engine Progressive Per-File Load Telemetry (NDJSON) & Live Loading Screen Errors

## Problem

`[REPRODUCED]` Dedicated shards and sandbox clients launch with `--logsev 3` (Error-only) (`sandbox_cluster.py:321`, `tools/sandbox_client.py:51`), while `engine/src/libs/resource/resources.cpp` and `2das.cpp` emit zero progressive file-load events. When archives fail to mount, K2 merges miss rows, modules fail to load, or handshakes reject, players and server admins sit on a blank screen until a 90-150s timeout dumps a wall-of-text error.

## Scope & Target Functions

- `engine/include/reone/system/loadtelemetry.h`, `engine/src/libs/system/loadtelemetry.cpp`, and `engine/src/libs/system/CMakeLists.txt`: new thread-safe NDJSON stream writer
- `engine/src/apps/engine/options.h` & `engine/src/apps/engine/optionsparser.cpp`: `--load-telemetry <path>` flag
- `engine/src/apps/engine/engine.cpp`: boot lifecycle stages (`init`, `mount_k1`, `mount_k2`, `merge_2da`, `load_module`, `net_listen`, `net_connect`, `ready`, `fatal`)
- `engine/src/libs/resource/resources.cpp`, `provider/2das.cpp`, `provider/models.cpp`, `provider/textures.cpp`, `provider/audio.cpp`
- `engine/src/libs/game/object/module.cpp`, `engine/src/libs/game/gui/loadscreen.cpp`
- `engine/test/system/loadtelemetry.cpp`: C++ unit test coverage

## Design & Contracts

- **Lane:** Antigravity.
- **Zero-Overlap Boundary with Claude:** `engine/src/libs/game/coopsession.{h,cpp}` is reserved for Claude (`MOUNT-2`, `FORMS-3`, `FORMS-4`) and is intentionally excluded from `LOAD-1`. Network-stage boundaries (`net_listen`, `net_connect`, `ready`, `fatal`) emit cleanly from `engine.cpp` lifecycle call sites until Claude releases `coopsession.cpp`.
- Emit flushed NDJSON records `{ts_ms, kind, stage, resource, source, loaded_count, missing_count, error_count, ms, fatal, detail}` where `kind` is one of `stage | file_loaded | file_missing | file_error | net_stage | ready | fatal`.
- Emit progressive stage updates and missing/failed asset events in real time without changing existing `--logsev` defaults for stdout.
- Update `LoadingScreen` (`LBL_HINT` or non-destructive status line) during active load so human players visually see current stage, loaded/missing counters, and any fatal error message instead of an unresponsive black screen.
- Scrub user home directories and absolute OS profile prefixes from emitted `source`/`detail` fields so telemetry remains share-safe.

## Acceptance Criteria

- Both dedicated hosts and clients with `--load-telemetry <file>` emit live line-by-line stage progression, archive/2DA/module file load counts, missing resource names, and immediate `fatal` diagnostics upon load failure.
- Visible `LoadingScreen` shows live load stage text and surfaces errors on screen rather than staying silent/blank.

## Negative & Edge-Case Checks

- Missing `chitin.key`, invalid `--k2game`, or nonexistent module `.rim` emits `kind="fatal"` with exact filename and terminates cleanly within `< 2s` instead of hanging.
- High-volume module loads throttle verbose `file_loaded` batching (or stream lock-free/line-buffered) so normal startup latency increases by `< 5%`.
- Unwritable `--load-telemetry` path logs a single non-fatal warning and never crashes the engine.
- Under `--nullrhi`, `LoadingScreen` UI updates are cleanly skipped with zero GPU allocations while NDJSON telemetry still streams full boot progress.

## Validation

- C++ unit tests (`VERIFIED`): Full `engine/build/bin/tests.exe --gmock_verbose=error` -> `4229` ran, `4216 PASSED`, `13` pre-existing `SKIPPED`, `0 FAILED` (including `LoadTelemetryTest` `5/5`).
- Runtime, Negative Paths, FBO Capture & Friend Co-Op Gates (`VERIFIED`): `--nullrhi` `tar_m02aa` (`events=171`, `loaded=934`, `missing=0`, `errors=0`, user paths scrubbed); empty `--k2game` (`rc=3`, `0.14s`, `fatal=true`) and missing module `zzz_no_such_mod` (`rc=4`, `2.74s`, `fatal=true`); `LoadingScreen` FBO PNG inspected (`Ready (1022 files)`); `smoke_reone.py --mode free` (`32/32`) & `--mode story` (`24/24`); `friend_seat_bot_check.py --engine-dir play/fork/host` (`9/9`); `ORPHAN_ENGINE_COUNT=0`; recorded in `validation/2026-12-10-load1-load2-launcher-ui-signoff.json`.
