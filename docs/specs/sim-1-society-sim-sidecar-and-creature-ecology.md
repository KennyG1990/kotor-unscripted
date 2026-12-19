---
id: SIM-1
title: Society Sim Sidecar Bridge, Wilderness Creature Ecology, Capacity Scrutiny & Lane Boundary
repo: kotor-unscripted
milestone: v0.10.0-living-galaxy
status: Todo
labels: enhancement, simulation, world, ai, spec-sheet, repo:kotor-unscripted
source_ref: KennyG1990/society-sim@0961ab0 (v5/autonomy-depth) & docs/{integrator-howto.md,module-api.md,autonomy.md,sustained-activities.md,handoff.md,runtime-behavior.md}; kotor-coop/kotor_player2/{mmo_server/config.py,mmo_server/daemon_core.py,world_director/{director.py,spawning.py,respawns.py,combat_loop.py},sandbox.py}
commits: -
validation: Pending implementation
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
- **`kotor_player2/mmo_server/daemon_core.py` & `kotor_player2/world_director/{director.py,respawns.py,combat_loop.py}`:** Optional lifecycle wiring in `DaemonCoreMixin`, non-combat goal projection in `RespawnsMixin`, and combat aggro/death handoff signals in `CombatLoopMixin`.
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
  - Sim checkpoints (`society_sim.<shard>.br2`) sit alongside `cluster.db` in the shard save directory and flush cleanly via `beginSave` paired with shard save/shutdown hooks.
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

- Pending implementation: Python unit & fault-injection tests, real `.NET 10` sidecar integration tests, adversarial capacity/longevity/validity audit JSON under `validation/`, hidden-game live K1 `danm14aa` verification with rendered `1280x720` screenshots inspected, friend checks (`SMOKE_FREE`/`SMOKE_STORY`/`FRIEND_SEAT`), upstream `KennyG1990/society-sim` issue audit links, and Independent Challenger review.
