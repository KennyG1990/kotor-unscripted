---
id: SIM-4
title: Society Sim Launcher/CLI Opt-In, SIM-3 Hardening & Integrated 3-Adapter Verification
repo: kotor-unscripted
milestone: v0.10.0-living-galaxy
status: In Progress
labels: enhancement, simulation, launcher, ux, hardening, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/{society_sim/{__init__.py,client.py,caravans.py,validator.py},ailive_councils.py,world_director/world_cues.py,sandbox_cluster.py,launcher_app.py,launcher_ui.html}; kotor-coop/tools/sandbox_server.py; kotor-coop/tests/{test_launcher_server.py,test_society_sim_integrated.py}
commits: -
validation: validation/2026-12-19-sim4-integrated-hardening-validity.json (80 passed pytest, 3/3 live tar_m02aa, Chromium Launcher UI verified; Challenger R1 PASS)
---

# [SIM-4] Society Sim Launcher/CLI Opt-In, SIM-3 Hardening & Integrated 3-Adapter Verification

## Problem

`SIM-1` (`WildernessEcologyAdapter`), `SIM-2` (`HubMemoryAdapter`), and `SIM-3` (`CaravanLogisticsAdapter`) all landed behind `SandboxServerConfig.society_sim_enabled` (`False` by default), **but** operators and playtesters still have no UI toggle in `launcher_ui.html`, no CLI flags (`--society-sim` / `--society-sim-binary`) in `tools/sandbox_server.py`, no live availability status (`ready` / `has_binary` / `has_dotnet`) in `LauncherState`, and no cluster telemetry/RCON visibility (`write_cluster_status` / `config`) for active sidecar adapters.

In addition, `SIM-3` Challenger R1 identified 5 concrete non-blocking hardening items (`CaravanLogisticsAdapter.step()` holding `self._lock` across `sync_conquest_state()`, duplicate `freight:{zid}:{tick}` keys on recovery, mixed `time.monotonic()` save timestamps in `save_checkpoint`/`maybe_save`, `compute_faction_grievances` reading `spec.hq_zone` instead of `hq_zone_for_mode`, `WorldCuesMixin._send_event_call` lacking a `freight:` `$0` LLM bypass, and `validator._probe_network_in_transit_locks` reusing `beh_blocked`), and all three adapters have not yet been stress-tested running simultaneously under a live `SandboxClusterCoordinator`.

## Scope & Target Functions

- **`kotor_player2/society_sim/client.py` & `__init__.py`:** Parameterize `resolve_cli_dll(..., root=None)` cleanly and add zero-subprocess `society_sim_availability(configured_path='', *, root=None)` returning boolean-only `{ready, has_binary, has_dotnet}`.
- **`kotor_player2/society_sim/caravans.py`:** Fix lock-order inversion in `step()` (`sync_conquest_state()` outside `self._lock`, re-checking idle/cooldown after lock re-entry), reuse `self._active_alert_keys` on `phase='over'` in `_maybe_queue_alert_locked`, unify monotonic `now` clock between `save_checkpoint` and `maybe_save`, and persist `activeAlertKeys` across paired `br2` restarts.
- **`kotor_player2/ailive_councils.py`, `kotor_player2/world_director/world_cues.py`, `kotor_player2/society_sim/validator.py`:** Pass `galaxy_mode` to `hq_zone_for_mode` in `compute_faction_grievances`/`run_zero_llm_census`, keep `freight:` comlink calls `$0` deterministic fallback in `_send_event_call`, and track explicit `post_arrive_ok`/`post_abort_ok` booleans in `_probe_network_in_transit_locks`.
- **`tools/sandbox_server.py`, `kotor_player2/sandbox_cluster.py`, `kotor_player2/launcher_app.py`, `kotor_player2/launcher_ui.html`:** Expose `--society-sim` / `--society-sim-binary`, cluster `society_sim` status + RCON `config` line (staying startup-only, never exposed via RCON `set`), `LauncherState` availability + CLI preview + payload persistence, and `#sbxSocietySimBox` (`#sbxSrvSocietySim` + `#sbxSrvSocietySimStatus`) in Launcher UI.

## Design & Contracts

- **Lane Boundary & Security Hygiene:**
  - `society_sim_availability()` exposes **only** booleans (`ready`, `has_binary`, `has_dotnet`) — zero filesystem paths leave `LauncherState` over HTTP or appear in UI status badges.
  - All `SIM-1..3` domain-agnostic boundaries remain strict: zero KotOR/Star Wars identifiers on sim wire/manifests, `$0` background LLM calls for `freight:*` alerts, and `society_sim_enabled=False` off-by-default across `SandboxServerConfig`, presets, Launcher UI, and CLI.
  - `KennyG1990/society-sim` remains completely untouched.
- **Lock-Order & Atomicity Invariant:**
  - `CaravanLogisticsAdapter.step()` MUST never hold `self._lock` while acquiring `conquest_mgr`'s `players_lock` (`sync_conquest_state()`), preventing AB-BA lock inversion with concurrent cluster threads.
  - Recovery alerts (`phase='over'`) reuse the active `freight:{zid}:{tick}` key stored on shortage onset (including after paired `br2` checkpoint restart) so `WorldNews` updates the existing alert item in place without creating duplicate entries.
- **Startup-Only Rule Integrity:**
  - `society_sim_enabled` is surfaced read-only in `write_cluster_status()['society_sim']` and RCON `config`, while RCON `set` rejects runtime mutation of `society_sim_enabled`.

## Acceptance Criteria

- With `society_sim_enabled=False` (default and all presets), Launcher UI, CLI preview, `tools/sandbox_server.py`, and cluster runtime keep zero sidecars and identical baseline behavior.
- Enabling `#sbxSrvSocietySim` in the Launcher UI updates `#sandboxVpsCmd` with `--society-sim`, persists `society_sim_enabled=True` across `start_sandbox_server`, and displays accurate runtime availability (`Sidecar Ready (.NET 10)` vs clean fallback text when runtime or binary is missing).
- Simultaneous `.NET 10` soak across `WildernessEcologyAdapter` + `HubMemoryAdapter` + `CaravanLogisticsAdapter` under `SandboxClusterCoordinator` passes with zero lock inversion, isolated per-adapter `SIGKILL` degradation, clean `write_cluster_status` + `RCON config` telemetry, in-place `WorldNews` shortage/recovery transition, clean browser UI verification, live hidden K1 `tar_m02aa` rendering verification, and independent Challenger PASS.

## Negative & Edge-Case Checks

- Missing `dotnet` runtime or missing `SocietySim.Cli.dll` causes `society_sim_availability()` to report `ready=False` cleanly with zero subprocess launch and zero UI crash.
- Calling `rcon set society_sim_enabled false` is rejected cleanly without mutating running sidecar state.
- Sub-interval `CaravanLogisticsAdapter.step()` polls skip `conquest_mgr.galaxy_overview()` completely; `SIGKILL` of one sidecar leaves sibling adapters and `cluster.db` intact.

## Validation

- **Sanitized Report:** [`validation/2026-12-19-sim4-integrated-hardening-validity.json`](../../validation/2026-12-19-sim4-integrated-hardening-validity.json)
- **Python Integrated, Hardening, Launcher & Hygiene Suites (`80 passed, 0 failed, 0 skipped` in `61.79s` with `KOTOR_REQUIRE_SOCIETY_SIM=1`):** `tests/test_society_sim_integrated.py` (`test_sim3_hardening_lock_order_alert_key_clock_domain_k2_hq_and_zero_llm_call`, `test_all_three_adapters_simultaneous_real_dotnet_soak_and_cluster_telemetry`) and `tests/test_launcher_server.py` (`test_society_sim_opt_in_launcher_cli_and_availability`) plus `tests/test_society_sim_caravans.py`, `tests/test_society_sim_hub_memory.py`, `tests/test_society_sim.py`, `tests/test_ailive_councils.py`, `tests/test_world_news.py`, `tests/test_mmo_vendors.py`, `tests/test_mmo_economy_and_comlink.py`, `tests/test_repo_path_hygiene.py`, `tests/test_spec_sheets.py`.
- **Chromium Launcher UI Verification (`http://127.0.0.1:57072/?modal=sandbox&tab=server`, `1280x800`):** Verified `#sbxSrvSocietySim` unchecked by default, `#sbxSrvSocietySimStatus` rendering `Sidecar Ready (.NET 10)`, toggling `#sbxSrvSocietySim` immediately updating `#sandboxVpsCmd` with `--society-sim`, and zero clipping/overlap in captured screenshot.
- **Live Hidden-Game K1 `tar_m02aa` Verification (`3/3 passed`, `0` stray `engine`/`dotnet` processes, `1280x720` OpenGL frame visually inspected):** Verified `write_cluster_status()['society_sim']` (`enabled=True`, `caravans_active=True`, `shards['tar_m02aa']['hub_memory_active']=True`), RCON `config` (`society_sim=True`) + RCON `set society_sim_enabled false` rejection, in-place `WorldNews` transition (`freight:tar_m02aa:8` -> `phase='over'`) with zero caravan/council LLM calls, clean `HubMemoryAdapter` state, and `cluster.db` `PRAGMA integrity_check == 'ok'`.
- **Independent Challenger Review (R1):** `VERDICT: PASS` (`0` blocking CRITICAL/HIGH findings; independent `80 passed in 65.60s` across all 11 suites; 1 MEDIUM doc-path hygiene finding resolved in `docs/specs/sim-4-society-sim-launcher-opt-in-and-integrated-hardening.md` before commit).
