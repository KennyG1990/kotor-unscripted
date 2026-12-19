---
id: SIM-2
title: Society Sim Hub NPC Witnessed Memory, Affect & Chronicle Grounding for Player2 Dialogue
repo: kotor-unscripted
milestone: v0.10.0-living-galaxy
status: In Progress
labels: enhancement, simulation, ai, world, spec-sheet, repo:kotor-unscripted
source_ref: KennyG1990/society-sim@e65ffdd (v6/realtime-strategy-core); kotor-coop/kotor_player2/society_sim/{__init__.py,client.py,ecology.py,hub_memory.py,validator.py}; kotor-coop/kotor_player2/{ailive_compiler.py,story_director.py,mmo_server/daemon_core.py,sandbox_cluster.py,world_director/{world_init.py,world_cues.py}}
commits: -
validation: validation/2026-12-19-sim2-hub-memory-validity.json
---

# [SIM-2] Society Sim Hub NPC Witnessed Memory, Affect & Chronicle Grounding for Player2 Dialogue

## Problem

In KotOR Persistent Galaxy hubs (`tar_m02aa`, `danm13`, `tat_m17aa`), `ailive_cards.py` (`NpcCardStore`) and `ailive_gossip.py` store per-NPC cards and propagate manual secrets/gossip, while `HubGuidesMixin` (`world_director/guides.py`) and `NpcBarksMixin` (`world_director/npc_barks.py`) trigger greeting and combat barks. However, hub locals and merchants lack a shared simulation-wide causal chronicle of nearby public events, multi-hop witness plausibility, structured inter-NPC social affinity graphs, and affect decay over time.

Conversely, Player2 prompt budgets (`ailive_compiler.py`), lazy-minted NPC Card caps (`MAX_CARD_BYTES = 12288` in `ailive_cards.py`), and Joule limits (`0` idle LLM calls/hour) remain essential guardrails that cannot be handed over to an external simulation process.

## Scope & Target Functions

- **`kotor_player2/society_sim/hub_memory.py`:** `HubMemoryAdapter`, `HUB_PILOT_ZONES` (`tar_m02aa`, `danm13`, `tat_m17aa`), `OPSEC_BLOCKED_TIERS`, and `build_hub_memory_manifest` mapping KotOR hub NPCs (`local_NNNN`), visitors (`visitor_NNNN`), and districts (`site_plaza`, `site_market`, `site_cantina`, `site_dock`) strictly to domain-neutral `identity` / `memory` / `retrieval` / `social` / `affect` / `chronicle` RPCs with paired `br2` checkpoints (`maybe_save` idle no-op + periodic flush).
- **`kotor_player2/society_sim/validator.py`:** `run_hub_memory_validity_audit` probing `discloseTo` witness isolation, `untilTick` expiration, `affect` decay curve & unregistered `otherActorId` rejection, `100/500/1000` event churn (`br2` bytes, `beginSave`/`exportCheckpoint`, RPC latencies, `epoch.foldedObservations`), corrupt checkpoint quarantine, and `SIGKILL` recovery against `.NET 10`.
- **`kotor_player2/ailive_compiler.py` & `kotor_player2/story_director.py`:** On-demand `sim_witness_context` prompt block (`priority=78`, `<= 220` chars prefixed `WITNESSED CHRONICLE:`) queried in `build_npc_ground_truth_dossier` without bloating `NpcCardStore` (`MAX_CARD_BYTES = 12288`) and updated cleanly in `validate_and_apply_pdva` excluding `role == 'secret'`.
- **`kotor_player2/world_director/{world_init.py,world_cues.py}`, `kotor_player2/mmo_server/daemon_core.py`, & `kotor_player2/sandbox_cluster.py`:** Hub lifecycle initialization (not gated on `not suppress_wild_spawns` so HQ hubs such as `danm13` enable), world-event witness capture (`on_world_event`), idle-clean `maybe_save`, and shard/daemon teardown.

## Design & Contracts

- **Strict Lane Separation:**
  - **Society Sim Lane:** Causal chronicle indexing, witness propagation (`memory` / `retrieval`), normalized `affect` decay, and generic entity-to-entity `social` relationship weights over abstract actor/event IDs. Zero LLM prompts, Player2 API keys, KotOR dialogue formatting, or Star Wars lore lives in `society-sim`.
  - **KotOR Game Lane:** Player2 LLM orchestration (`ailive_compiler.py`), Joule budgets, lazy NPC card persistence (`<= 12 KB`), OPSEC secret classification (`SECRET_TIERS`), dialogue UI / `p2talk`, and deterministic offline fallbacks.
- **Zero-Idle Cost & Prompt Budget Invariants:**
  - Reading `retrieval` / `chronicle` / `affect` context occurs ONLY when a player actively triggers an NPC interaction or bounded bark window (`0` background polling calls when idle).
  - Injected chronicle/affect snippets obey strict byte/character caps so compiled Player2 prompts remain well within budget and never crowd out mandatory grounding or active task instructions.
- **Critical Validity & Anti-Hallucination Scrutiny:**
  - Benchmark `retrieval` precision/recall (unwitnessed NPCs must not leak private events outside witness/propagation graph), `affect` decay stability over multi-day simulated time (detecting clamp/saturation bugs or negative-affinity lock-in), and `ExportCheckpoint` byte growth under high NPC conversation churn (referencing upstream `#272` on external/human actor events without duplicating it).
  - Any universal defect in `memory`, `retrieval`, `social`, `affect`, or `chronicle` (e.g., unwitnessed leakage, ranking collapse, or external-actor serialization gaps) is filed upstream on `KennyG1990/society-sim` strictly in universal sim terms.

## Acceptance Criteria

- With `society_sim_enabled=False`, `NpcCardStore`, `ailive_gossip.py`, and `HubGuidesMixin` behave identically to baseline (`0` extra subprocess/file overhead).
- With `society_sim_enabled=True`, a public hub event witnessed by NPC A (e.g., a world-boss alert or plaza skirmish) surfaces accurately via `retrieval` / `chronicle` when a player talks to NPC A (and propagates along simulated `social` ties to NPC B with degraded certainty), while an isolated uninvolved NPC C remains demonstrably ignorant.
- All modified/injected `NpcCardStore` JSON cards remain strictly `<= 12288` bytes across multi-player stress, and `0` background LLM calls happen while idle.

## Negative & Edge-Case Checks

- `society-sim` process crash, timeout, or empty `retrieval` result falls back silently to existing `ailive_cards.py` / `ailive_gossip.py` data without aborting player dialogue.
- Covert/OPSEC secrets (`operational` / `strategic` / `crown` in `SECRET_TIERS`) managed by `ailive_gossip.py` are never replicated into generic public `chronicle` feeds.
- Unknown or transient guest player IDs cleanly handle external-actor representation without throwing serialization/schema errors.

## Validation

- **Sanitized Report:** [`validation/2026-12-19-sim2-hub-memory-validity.json`](../../validation/2026-12-19-sim2-hub-memory-validity.json)
- **Python Unit, OPSEC, Lane-Boundary, Card-Cap, Resilience, Hygiene & Spec Suites (`83 passed, 0 failed` in `22.30s` with `KOTOR_REQUIRE_SOCIETY_SIM=1`):** `tests/test_society_sim_hub_memory.py` (`test_hub_defaults_and_compiler_off_by_default_parity`, `test_opsec_blocking_and_secret_role_isolation`, `test_real_dotnet_wire_boundary_witness_isolation_and_npc_card_cap`, `test_paired_restart_quarantine_multi_shard_and_sigkill_fallback`, `test_close_shard_closes_both_society_sim_and_hub_memory_sim`, `test_remediation_hardening_endwords_sync_nonfaction_persona_and_daemon_lifecycle`) plus `tests/test_society_sim.py`, `tests/test_ailive_mmo.py`, `tests/test_ailive_decisions.py`, `tests/test_story_director.py`, `tests/test_hub_guides.py`, `tests/test_world_news.py`, `tests/test_spending_ailive_and_social_hardening.py`, `tests/test_repo_path_hygiene.py`, `tests/test_spec_sheets.py`.
- **Live Hidden-Game K1 `danm13` (`4/4` passed, `0` stray processes, `1280x720` frame visually inspected; `tar_m02aa` / `tat_m17aa` covered across `HUB_PILOT_ZONES`):** `HubMemoryAdapter` initialized healthy (`degraded=False`) on `danm13` HQ with `0` idle LLM calls and `0` idle saves; witness A (`p2legend_hq_jedi_leader`) surfaced `[witnessed]` across both `site_plaza` and `site_dock` inside `compiled_prompt` (`WITNESSED CHRONICLE:`), peer B (`p2legend_hq_jedi_qm`) surfaced `[reported]` (`witnessed_count=0`, `reported_count=1`), isolated C (`p2legend_hq_jedi_secret`) stayed empty, `0` opaque tokens leaked, `NpcCardStore` JSONs remained `<= 321` B (`0` sim/dossier LLM calls), paired `br2` restart restored `tick=4` (`d948a87b4718cdfe`), and mid-run `SIGKILL` degraded cleanly without crashing or touching cluster state.
- **Empirical Audit & Upstream Sim-Lane Filings (`KennyG1990/society-sim@e65ffdd`):**
  - Confirmed `discloseTo` security gating, `untilTick` expiration, `affect` monotonic decay (`distressed -> grieving -> steady`, `saw_non_steady_mood=True`, `recovered_to_steady=True`), unregistered `otherActorId` rejection, corrupt checkpoint quarantine without touching `cluster.db`, and sub-2ms p50 query latencies through 1,000 events.
  - Filed 2 strictly domain-agnostic issues on `KennyG1990/society-sim`:
    - `#289` (`Bug`): `br2` epoch compaction omits `Chronicle`/`Social`/`Affect`/expired `ContextKnowledge` and cascade-pins `PersonalMemory` observations via `ChronicleBook.ReferencedEvidenceIds()` (`foldedObservations=0` across 1,000 events despite `retainObservations=32`; `br2` bytes `7,981->34,906->68,565 B`).
    - `#290` (`Enhancement`): Optional domain filter (`excludeDomains`/`domains`) or structured fields for `Social.Visible` (`domain == 'intelligence'`) in `compileContext` so opaque-ID hosts avoid synthetic raw-ID sentences cleanly.
- **Independent Challenger Audit (R1–R2):** `VERDICT: PASS` (`0` blocking CRITICAL/HIGH findings remaining after R1 remediations were verified across all 14 allowlisted files, `.NET 10` runtime invariants, OPSEC isolation, idle cost gates, and an independent Challenger R2 `83 passed in 20.70s` 10-suite pytest run; 3 non-blocking LOW follow-up notes recorded in the validation report).
