---
id: SIM-3
title: Society Sim Offscreen NPC Freight Routes, Workday Schedules & Shortage Signals (Single-Authority Economy)
repo: kotor-unscripted
milestone: v0.10.0-living-galaxy
status: In Progress
labels: enhancement, simulation, economy, world, spec-sheet, repo:kotor-unscripted
source_ref: KennyG1990/society-sim@e65ffdd docs/runtime-longevity.md; kotor-coop/kotor_player2/{society_sim/{caravans.py,__init__.py,validator.py},ailive_councils.py,mmo_vendors.py,sandbox_cluster.py,world_director/{world_events.py,world_cues.py,world_init.py},mmo_server/daemon_core.py}
commits: -
validation: validation/2026-12-19-sim3-caravans-shortages-validity.json (69 passed pytest, 4/4 live tar_m02aa, 28d .NET 10 soak, upstream #291/#292/#293; Challenger R1 PASS)
---

# [SIM-3] Society Sim Offscreen NPC Freight Routes, Workday Schedules & Shortage Signals (Single-Authority Economy)

## Problem

KotOR Persistent Galaxy runs cross-planet markets (`mmo_vendors.py`, `vendor_purchase.py`), strategic faction councils (`ailive_councils.py`), and scripted invasion/world-boss events (`world_events.py`), but background NPC commerce between planetary hubs (`tar_m02aa`, `danm13`, `tat_m17aa`, `manm26aa`, `korr_m33aa`) does not simulate offscreen workday shifts, freight convoys, transit disruptions, or organic local shortages.

Integrating `society-sim` (`workday`, `commerce`, `network`, `markets`) could supply authentic offscreen logistical pressure, **but** any confusion over economic authority would endanger critical `RACE-1` / `STRESS-1` invariants (`vendor_price_multiplier` buy->sell credit-printing immunity, `ClusterStore` SQLite transactions, and Galactic Bank / Bazaar escrow atomicity).

## Scope & Target Functions

- **`kotor_player2/society_sim/caravans.py`:** Adapter translating planetary hub topology and conquest/invasion states into abstract `network` routes, `workday` schedules, and `commerce` / `markets` NPC supply ticks, emitting read-only shortage/surplus pressure signals.
- **`kotor_player2/world_director/world_events.py` & `kotor_player2/ailive_councils.py`:** Optional consumption of simulated route disruption and shortage signals as world-news flavor and `compute_faction_grievances` telemetry inputs (read-only hints).
- **`kotor_player2/mmo_vendors.py`:** Optional NPC-flavor vendor stock / demand hint hooks (`NPC_BUYER_FLAVOR_NAMES`, curated hub consignment display text) strictly constrained to non-exploitable cosmetic/informational effects unless explicitly bounded below `vendor_price_multiplier` arbitrage limits.

## Design & Contracts

- **Single-Authority Economy Rule (Non-Negotiable):**
  - `cluster.db` + KotOR Python/C++ (`mmo_economy.py`, `mmo_vendors.py`, `vendor_purchase.py`, `bank_items.py`, `coopfree.cpp`) remain the **sole source of truth** for player credits, inventory, Galactic Bank vaults, Bazaar listings/escrow, crafted ledgers, and `vendor_price_multiplier` pricing.
  - Society Sim **NEVER** owns, debits, credits, escrows, or mirrors player wallets, items, or Bazaar trades.
  - Data flows strictly one-way from gameplay events (zone conquest flip, active invasion wave) to abstract sim route hazards (`network`), and one-way back as normalized NPC shortage/surplus pressure indices (`0.0..1.0`) and generic route-delay events.
- **Anti-Exploit & Round-Trip Pricing Invariant:**
  - Any optional NPC price or demand modifier derived from `SIM-3` shortages must obey the KotOR buy->sell round-trip invariant (`sell_value < buy_price // 2` across `vendor_price_multiplier` `0.25x..5.0x`) and remain completely decoupled from starter/kolto crystal pricing (`g_w_sbrcrstl01` / `u_l_crys_01`).
- **Critical Capacity, Work-Order Ceiling & Market Validity Scrutiny:**
  - Stress-test multi-week simulated `workday` + `commerce` + `network` + `markets` operation with route disruptions and shortage cascades, specifically scrutinizing lifetime `WorkOrder` accumulation (referencing upstream `#273`), cross-module `NetworkInTransit` lock behavior, oscillation/runaway inflation under supply cuts, and checkpoint bloat.
  - Document quantitative audit metrics in a sanitized `validation/` JSON report and file non-duplicate universal sim defects/requests on `KennyG1990/society-sim`.

## Acceptance Criteria

- With `society_sim_enabled=False` (default), vendor pricing, NPC buyers, councils, and world events remain 100% identical to baseline.
- With `society_sim_enabled=True`, disrupting an abstract planetary corridor produces a deterministic shortage signal across connected hubs over simulated workday ticks, surfacing cleanly in world news / council telemetry while recovering naturally once cleared.
- Dedicated exploit regression tests prove zero credit-printing arbitrage at `0.25x`, `1.0x`, and `5.0x` `vendor_price_multiplier`, and `cluster.db` state remains valid if the sim checkpoint is reset or wiped.

## Negative & Edge-Case Checks

- Infinite/NaN or extreme scarcity outputs from the sim (`NaN`, `Inf`, `< 0`, `> 1e6`) are clamped and rejected safely by `caravans.py`.
- Sidecar unavailability or `WorkOrder` cap saturation degrades cleanly to baseline `ailive_councils.py` / `mmo_vendors.py` logic with zero crash and zero blocked Bazaar transactions.
- Zero Star Wars / KotOR economy rules (`cluster.db`, KotOR resrefs, Bazaar stalls) appear inside `KennyG1990/society-sim`.

## Validation

- **Sanitized Report:** [`validation/2026-12-19-sim3-caravans-shortages-validity.json`](../../validation/2026-12-19-sim3-caravans-shortages-validity.json)
- **Python Unit, Arbitrage, Lane-Boundary, Resilience & Hygiene Suites (`69 passed, 0 failed, 0 skipped` in `30.22s` with `KOTOR_REQUIRE_SOCIETY_SIM=1`):** `tests/test_society_sim_caravans.py` (`test_off_by_default_parity_zero_subprocess_and_byte_identical`, `test_real_dotnet_wire_boundary_disruption_recovery_vendor_council_and_news`, `test_anti_arbitrage_multiplier_and_hostile_clamping`, `test_zero_idle_cost_restart_quarantine_sigkill_and_cluster_lifecycle`) plus `tests/test_society_sim_hub_memory.py`, `tests/test_society_sim.py`, `tests/test_ailive_councils.py`, `tests/test_mmo_vendors.py`, `tests/test_mmo_economy_and_comlink.py`, `tests/test_config_economy_crafting_hardening.py`, `tests/test_world_news.py`, `tests/test_repo_path_hygiene.py`, `tests/test_spec_sheets.py`.
- **Live Hidden-Game K1 `tar_m02aa` (`4/4` passed, `0` stray processes, `1280x720` OpenGL frame visually inspected):** `CaravanLogisticsAdapter` booted healthy on cluster gateway `tar_m02aa` with `0` idle steps, `0` idle saves, and `0` idle LLM calls; world-boss corridor disruption drove `shortage_index` to `0.7667` (`disrupted_routes=6`), surfaced wrapped `<= 44`-char `Freight:` hints in `open_consignment_vendor_menu` with zero opaque tokens, raised `SupplyShortages` in zero-LLM `the_exchange`/`hidden_beks` council dossiers (`0` caravan/council LLM submits), preserved exact buy/sell/NPC-bid anti-arbitrage bounds across `0.25x`/`1.0x`/`5.0x`, recovered to `normal` (`0.0`) after `phase='over'`, preserved `tick=32` across paired `br2` reboot, kept `cluster.db` intact across checkpoint deletion, and degraded gracefully after mid-run `SIGKILL`.
- **Empirical `.NET 10` Multi-Week Soak & Upstream Sim-Lane Filings (`KennyG1990/society-sim@e65ffdd`):**
  - `multi_week_soak` (`28d / 672 ticks`): verified `hub_a` depletion during Week 2 disruption (`marketStressScore=100`, `stock=0`) and full Week 3–4 recovery (`marketStressScore=0`, `stock=12`), sub-millisecond RPC p50s (`0.108..0.275 ms`), and monotonic `br2` checkpoint growth (`10,558 -> 18,325 -> 32,317 B`).
  - `work_order_ceiling_probe`: confirmed Sprint A `RetainSettledOrders` (`#273`) pruned 500 `ShortageOrder` cycles cleanly (`early_settled_pruned=True`, `latest_settled_retained=True`, `br2_bytes=1740`).
  - `network_in_transit_lock_probe`: confirmed disjoint actor pools (`Workday` rejects scheduled workers on `dispatchCaravan`), `NetworkInTransit` blocks local `reconcileNeedLevel`, and both `arriveCaravan` + `abort` release locks cleanly.
  - Filed 3 strictly domain-agnostic issues on `KennyG1990/society-sim`:
    - `#291` (`Bug`): `br2` epoch compaction folds `Economy` transfers & `Workday.Uses` (`1,538`/`1,580`) while retaining unbounded `Markets`, `SettlementNetwork`, `Commerce`, and `Workday.Bridges` journals (`10,558 -> 32,317 B`).
    - `#292` (`Bug`): `settlementSignals` omitting `asOfTick` defaults to stale `Network.Tick` (`marketStressScore=0` when `Markets` leads `Network`), and `EngineSession.AdvanceWorkday` rejects catch-up when pre-advance `Work.Tick < NetworkTick`.
    - `#293` (`Enhancement`): Opt-in signal `Units` weighting, tick mean-reversion decay, and signed/surplus site score in `MarketsBook`.
- **Independent Challenger Audit (R1):** `VERDICT: PASS` (`0` blocking CRITICAL/HIGH findings across all 13 allowlisted files, single-authority anti-arbitrage bounds across `0.25x..5.0x`, wire/prompt token separation, zero-idle cost gates, cluster vs standalone lifecycle boundaries, zero machine paths/secrets, untouched `society-sim` repo, and independent `69 passed in 29.80s` 10-suite pytest run; 2 MEDIUM / 4 LOW follow-up notes recorded in the validation report and AAR).
