---
id: SIM-3
title: Society Sim Offscreen NPC Freight Routes, Workday Schedules & Shortage Signals (Single-Authority Economy)
repo: kotor-unscripted
milestone: v0.10.0-living-galaxy
status: Todo
labels: enhancement, simulation, economy, world, spec-sheet, repo:kotor-unscripted
source_ref: KennyG1990/society-sim@0961ab0 docs/{module-api.md,autonomy.md,runtime-behavior.md}; kotor-coop/kotor_player2/{ailive_councils.py,mmo_vendors.py,world_director/world_events.py}
commits: -
validation: Pending SIM-1 baseline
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

- Depends on `SIM-1`; pending implementation (Python economy arbitrage & clamp tests, `.NET 10` multi-week logistics soak benchmark JSON under `validation/`, upstream `society-sim` issue filing if gaps appear, and Independent Challenger review).
