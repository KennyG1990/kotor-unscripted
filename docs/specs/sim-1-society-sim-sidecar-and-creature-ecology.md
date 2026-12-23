---
id: SIM-1
title: Society Sim Sidecar Bridge, Wilderness Creature Ecology, Capacity Scrutiny & Lane Boundary
repo: kotor-unscripted
milestone: v0.10.0-living-galaxy
status: In Progress
labels: enhancement, simulation, world, ai, spec-sheet, repo:kotor-unscripted
source_ref: KennyG1990/society-sim@e65ffdd (v6/realtime-strategy-core); kotor-coop/kotor_player2/society_sim/{__init__.py,client.py,ecology.py,validator.py}; kotor-coop/kotor_player2/{mmo_server/config.py,mmo_server/daemon_core.py,sandbox_cluster.py,world_director/{world_init.py,respawns.py,combat_loop.py}}
commits: -
validation: validation/2026-12-19-sim1-society-sim-validity.json
---

# [SIM-1] Society Sim Sidecar Bridge, Wilderness Creature Ecology, Capacity Scrutiny & Lane Boundary

## Problem

KotOR Persistent Galaxy wilderness creatures currently spawn at static camp anchors and walk fixed patrol loops (`WorldDirectorMixin` / `RespawnsMixin` in `world_director/respawns.py`). Out of combat, creatures have no persistent biological or tactical needs (hunger, thirst, rest, shelter, pack cohesion), no memory of prior threats or player raids, no sustained multi-tick ecology routines, and no offscreen continuity across zone restarts.

At the same time, `KennyG1990/society-sim` provides a universal `.NET 10` JSON-lines simulation runtime (`identity`, `behavior` Autonomy v2, `sustainedActivityVersion: 1`, `handoffVersion: 1`, deterministic `br2` checkpoints, and `beginSave` async persistence), but integrating it blindly carries two major risks:

1. **Boundary erosion:** Leaking Star Wars / KotOR gameplay mechanics, d20 combat rules, walkmesh coordinates, or `cluster.db` economy state into `society-sim` would destroy its universality and create split-brain bugs.
2. **Unverified capacity & behavioral validity:** `society-sim` carries documented runtime caps and scaling risks (notably upstream issues `#269`–`#274` covering `MaxNeedDeltas = 65536`, GC churn, missing causal `PendingStep` attribution, `MaxHazards = 256`, lifetime `WorkOrder` cap `4096`, and lockless `ExportCheckpoint`). Running it inside a live Persistent Galaxy shard without adversarial longevity, latency, checkpoint-size, and behavioral-validity scrutiny would risk silent stalls, degenerate actor loops, or runaway saves.

## Scope & Target Functions

- **New server package `kotor_player2/society_sim/`:**
  - `client.py`: Managed `.NET 10` JSON-lines subprocess bridge (`SocietySimClient`), startup/health handshake, deterministic tick stepping, `beginSave` async checkpoint coordinator beside `cluster.db`, clean teardown with zero orphan child processes, and fail-safe fallback on missing runtime, timeout, or process crash.
  - `ecology.py`: KotOR wilderness site-graph and creature ecology adapter (`WildernessEcologyAdapter`) translating generic `behavior` Autonomy v2 + `sustainedActivityVersion: 1` + `handoffVersion: 1` (`mixed` mode) actor intents into KotOR creature goals (`moveto`, pack regrouping, den rest, hazard avoidance, flee/return) across pilot zones (`danm14aa` Dantooine Courtyard Plains and `tat_m18aa` Tatooine Dune Sea).
  - `validator.py`: Adversarial simulation validity and capacity probe (`run_validity_audit`) measuring multi-day accelerated tick longevity, p50/p95/p99 latency, `br2` checkpoint size growth, `beginSave` time, `mixed` handoff thrashing, and degenerate state detection (oscillation, deadlocked reservations, starvation).
- **`kotor_player2/mmo_server/config.py` (`SandboxServerConfig`):** Opt-in fields `society_sim_enabled: bool = False`, `society_sim_binary: str = ''`, and `society_sim_tick_sec: float = 2.0`.
- **`kotor_player2/mmo_server/daemon_core.py`, `kotor_player2/sandbox_cluster.py`, & `kotor_player2/world_director/{world_init.py,respawns.py,combat_loop.py}`:** Optional lifecycle wiring in `DaemonCoreMixin` & `WorldInitMixin`, shard teardown cleanup in `SandboxClusterCoordinator._close_shard`, non-combat goal projection in `RespawnsMixin`, and combat aggro/death handoff signals in `CombatLoopMixin`.
- **Immutable snapshot build helper (local harness / tooling):** Builds the `society-sim` CLI/sidecar strictly from an immutable `git archive` snapshot (baseline `0961ab0` on `v5/autonomy-depth`, or a committed `v6/realtime-strategy-core` revision) into an isolated staging directory; never mutates the upstream `society-sim` checkout.

## Design & Contracts

- **Strict Sim Lane vs. KotOR Game Lane Boundary Matrix:**
  - **Society Sim Lane (`KennyG1990/society-sim` — strictly universal, domain-agnostic):**
    - Persistent actor `identity` and abstract species-neutral profiles.
    - Generic need/resource/reservation/action planning (`behavior` Autonomy v2 + `sustainedActivityVersion: 1` + `handoffVersion: 1` in `mixed` mode).
    - Abstract site graph connectivity and capacity (`site_id`, abstract distances, generic hazards, abstract activity durations).
    - Witness-scoped memory/chronicle/social/affect modules and offscreen scheduling/flow primitives.
    - Deterministic `br2` checkpoints and `beginSave` async export.
    - **Hard prohibition:** Zero Star Wars or KotOR nouns (`kotor`, `reone`, `kath_hound`, `danm14aa`, `credits`, `lightsaber`, d20 feats, walkmesh floats) may ever appear in `society-sim` code or upstream PRs/issues. Every upstream feature request or bug report must be phrased in universal simulation primitives.
  - **KotOR Game Lane (`KennyG1990/kotor-unscripted` — game runtime & authoritative persistence):**
    - 3D walkmesh pathfinding and `moveto` steering in `reone` C++ (`RespawnsMixin` / `SandboxHost`).
    - Real-time d20 combat AI, aggro, creature trait packages (`FOE-1`), ability execution, animations, VFX, and combat barks (`SpawningMixin`, `CombatLoopMixin`, `NpcBarksMixin`).
    - Mapping KotOR module geometry and camp/water/den anchors onto abstract `site_id` nodes in `ecology.py`, plus projecting sim activity intents (`forage`, `water`, `rest`, `patrol_edge`, `avoid_hazard`) onto concrete creature positions.
    - **Single-Authority Economy & Vault Invariant:** Player wallets, Galactic Bank, Bazaar stalls, crafting ledgers, and forged gear remain owned exclusively by `cluster.db` / KotOR; never mirror or dual-write player economy state inside `society-sim`.
- **Two-Way Handoff Contract (`handoffVersion: 1`, `mixed` mode):**
  - Out of combat (`dead == False` and not `inCombat` and no `target`), `WildernessEcologyAdapter` lets Society Sim schedule sustained ecological activities (grazing/foraging, watering, resting at dens, relocating away from recent player slaughter hazards).
  - The moment a creature enters combat (`inCombat` or `target` set, or damaged in `CombatLoopMixin`), KotOR asserts immediate real-time control via `mixed` handoff suspension/override so combat responsiveness and d20 aggro are never blocked on sidecar IPC.
  - When combat ends (player leaves range/zone or creature respawns), KotOR emits normalized outcome deltas (survival/flight, casualty hazard note at site) back to the sim and resumes sim-guided ecology.
- **Paired Checkpoint Lifecycle & Graceful Degradation:**
  - Sim checkpoints (`<server_dir>/society_sim/<shard_key>/world.sim` + `pair.json`, where `danm14aa#2` maps cleanly to `danm14aa_2` beside `cluster.db`) flush cleanly via `beginSave` paired with `WildernessEcologyAdapter` periodic 30s saves and shard shutdown hooks (`SandboxClusterCoordinator._close_shard` / `DaemonCoreMixin._shutdown_managers`).
  - With `society_sim_enabled=False` (default), `SocietySimClient` is never spawned, `.NET 10` is not required for clients or default hosts, and Story Mode / Friend Co-Op / Persistent Galaxy remain 100% unchanged.
  - With `society_sim_enabled=True`, any missing `.NET 10` runtime, bad binary path, pipe error, or mid-run sidecar exit logs a structured warning and falls back to vanilla `RespawnsMixin` camp/patrol behavior within one tick without losing player state.
- **Critical Simulation Validity, Capacity Scrutiny & Upstream Reporting Protocol:**
  - `SIM-1` must critically test `society-sim` rather than assuming correctness or unbounded scalability. The validity suite (`validator.py`) must measure and report:
    1. **Longevity & State Growth:** Multi-day simulated cycles checking actor stagnation, unbounded arrays/deltas (`MaxNeedDeltas`), hazard saturation (`MaxHazards`), work-order exhaustion (`4096` cap), and checkpoint byte growth per simulated day.
    2. **Tick & Save Latency:** p50 / p95 / p99 per-tick latency and `beginSave` pause time against the KotOR 2.0 s world-director budget across realistic actor counts (e.g., 16, 48, 128 wilderness actors).
    3. **Handoff & Fault Torture:** Rapid combat enter/leave thrashing, mid-activity cancellation, corrupted `br2` recovery, and abrupt sidecar kill/restart.
    4. **Ecological Validity Audit:** Verify creatures do not oscillate trivially every tick (hysteresis/thrashing), do not permanently starve in deadlocked site reservations, and actually shift site occupancy away from active danger hazards.
  - Quantitative evidence must be written to a sanitized report under `validation/` (zero local machine paths, secrets, or binaries).
  - Any universal sim bug, `[FRICTION]`, scaling bottleneck, or missing universal primitive discovered during scrutiny must be filed directly on `KennyG1990/society-sim` after checking `#258`–`#280` (especially `#269`–`#274`) to avoid filing duplicates.

## Acceptance Criteria

- `SandboxServerConfig.society_sim_enabled` defaults to `False`; Story Mode, Friend Co-Op, and existing Persistent Galaxy suites pass unchanged without `.NET 10` installed.
- With `society_sim_enabled=True` against a real `.NET 10` Society Sim binary on `danm14aa` and `tat_m18aa`, tracked wilderness creatures cycle through >= 3 distinct generic ecological states mapped onto real walkmesh waypoints, immediately yield to KotOR combat AI upon player engagement via `handoffVersion: 1` (`mixed`), survive a shard restart via paired `br2` checkpoint restore, and pass headless hidden-game screenshot visual inspection (`1280x720`).
- Adversarial capacity & validity audit completes end-to-end, writes a sanitized JSON report to `validation/`, and files concrete universal issues/feature requests on `KennyG1990/society-sim` for every newly observed sim-lane failure or limitation.

## Negative & Edge-Case Checks

- Missing `.NET` runtime, missing sidecar binary, invalid JSON output, or forced mid-tick sidecar termination never crashes the KotOR daemon, never leaves orphan `.NET` child processes, and reverts cleanly to vanilla `RespawnsMixin`.
- Corrupted/truncated `.br2` file logs a clear recovery warning, backs up or quarantines the unreadable checkpoint, and boots the shard cleanly without modifying `cluster.db`.
- Rapid combat enter/exit handoff toggling does not leak stuck reservations or freeze creature AI in either Python or C++.
- Zero Star Wars / KotOR identifiers are introduced into `KennyG1990/society-sim` or upstream issue requests.

## Validation

- **Sanitized Report:** [`validation/2026-12-19-sim1-society-sim-validity.json`](../../validation/2026-12-19-sim1-society-sim-validity.json)
- **Python Unit, Lane-Boundary, Teardown, Resilience, Hygiene & Spec Suites (`26 passed, 0 failed` in `16.00s` with `KOTOR_REQUIRE_SOCIETY_SIM=1`):** `tests/test_society_sim.py` (`test_config_defaults_and_presets_keep_society_sim_off_by_default`, `test_missing_binary_degrades_gracefully_to_vanilla_patrols`, `test_corrupt_checkpoint_quarantined_without_touching_cluster_db`, `test_real_dotnet_ecology_lane_boundary_handoff_persistence_and_sigkill_fallback`, `test_close_shard_closes_society_sim_and_preserves_cleanup_on_error`, `test_boot_failure_and_malformed_marker_never_leak_subprocess`, `test_step_close_malformed_reply_and_host_resilience`, `test_combat_handoff_at_den_sustained_and_orphan_pair_marker_without_world_sim`, `test_overflow_shards_isolate_state_dir_and_lock_contention_skips_quarantine`), `tests/test_config_economy_crafting_hardening.py`, `tests/test_mmo_config_and_dev_harness.py`, `tests/test_repo_path_hygiene.py`, `tests/test_spec_sheets.py`.
- **Live Hidden-Game K1 `danm14aa` (`5/5` passed, `0` stray processes, `1280x720` screenshots visually inspected; `tat_m18aa` covered in unit/quarantine suite):** Live `danm14aa` creature ecology filtered out humanoid camps (`6` creature actors bound at `tick=8`, `19` moves across `>=3` states), combat handoff switched `target_mid=236` to host (`owns_during_combat=False`), casualty raised an open-ended `disturbance` hazard, shard restart cleanly closed the sidecar via `SandboxClusterCoordinator._close_shard` and restored the paired `br2` checkpoint (`tick=16 -> 17`, matching SHA prefix `d5974559e54ae0e7`), and mid-run `SIGKILL` fell back cleanly to vanilla patrols.
- **Empirical Capacity & Critical Scrutiny (`KennyG1990/society-sim@e65ffdd`):**
  - Core `advanceAutonomy` latency scaled `0.775ms` p50 (16 actors) -> `1.553ms` (48 actors) -> `3.665ms` p50 / `9.663ms` p95 (128 actors), with bounded `br2` checkpoints on `NeedDelta`/`Hazards`/`WorkOrder`.
  - Discovered 5 domain-agnostic sim defects/ceilings/requests and filed them directly on `KennyG1990/society-sim` (zero KotOR terminology):
    - `#284` (`Bug`): Multi-hop exploration starvation after sighting `Retention=100` expiration (`12/16` actors stuck at `hydration=0` at tick 500, `starvation_ratio=0.2408`; adapter sets `retention=1000` while `validator.py` keeps `100` to reproduce).
    - `#285` (`Friction`): `MaxSustainedEvents=32768` lacks runtime compaction / `BeginSave` eviction (`SustainedActivities.cs:220,788,973,1291`).
    - `#286` (`Spec`): Missing batch actor state query RPC (`autonomyStatuses` / `behaviorStatuses`), causing `14.3x` stdio IPC overhead at 128 actors (`52.400ms` p50 vs `3.665ms`).
    - `#287` (`Friction`): Atomic `mixed`-mode host preemption across active sustained occupancy (`ExecutionHandoff.cs:55`) and due host steps (`60-61`), complementary to `#273`/`#282`.
    - `#288` (`Spec`): Optional declarative passive target replenishment (`regenUnits`/`regenIntervalTicks`/`regenCap`).
- **Off-by-Default & C++ Engine Diff:** Zero C++ edits (`cpp_engine_diff: none`); `society_sim_enabled` defaults `False` across defaults and all presets.
- **Independent Challenger Audit (R1–R4):** `VERDICT: PASS` (4 rounds, 0 blocking findings remaining after R1–R3 remediations covering mid-boot/malformed-reply cleanup, tick/combat exception isolation, sustained combat-end handoff release, paired `hz_*`/orphan-marker persistence, and `shard_key` + `.lock` contention protection; minor POSIX `flock` & fast-EOF stderr notes logged in `SIM-1` AAR).
