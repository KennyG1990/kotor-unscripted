---
id: SIM-2
title: Society Sim Hub NPC Witnessed Memory, Affect & Chronicle Grounding for Player2 Dialogue
repo: kotor-unscripted
milestone: v0.10.0-living-galaxy
status: Todo
labels: enhancement, simulation, ai, world, spec-sheet, repo:kotor-unscripted
source_ref: KennyG1990/society-sim@0961ab0 docs/{character-context.md,module-api.md,runtime-behavior.md}; kotor-coop/kotor_player2/{ailive_cards.py,ailive_gossip.py,world_director/npc_barks.py,world_director/guides.py,world_director/world_events.py}
commits: -
validation: Pending SIM-1 baseline
---

# [SIM-2] Society Sim Hub NPC Witnessed Memory, Affect & Chronicle Grounding for Player2 Dialogue

## Problem

In KotOR Persistent Galaxy hubs (`tar_m02aa`, `danm13`, `tat_m17aa`), `ailive_cards.py` (`NpcCardStore`) and `ailive_gossip.py` store per-NPC cards and propagate manual secrets/gossip, while `HubGuidesMixin` (`world_director/guides.py`) and `NpcBarksMixin` (`world_director/npc_barks.py`) trigger greeting and combat barks. However, hub locals and merchants lack a shared simulation-wide causal chronicle of nearby public events, multi-hop witness plausibility, structured inter-NPC social affinity graphs, and affect decay over time.

Conversely, Player2 prompt budgets (`ailive_compiler.py`), lazy-minted NPC Card caps (`MAX_CARD_BYTES = 12288` in `ailive_cards.py`), and Joule limits (`0` idle LLM calls/hour) remain essential guardrails that cannot be handed over to an external simulation process.

## Scope & Target Functions

- **`kotor_player2/society_sim/hub_memory.py`:** Adapter translating normalized public hub events (world-boss defeats/spawns from `WorldEventsMixin`, territory flips, bazaar disruptions, public player deeds within witness radius) into Society Sim `memory` / `social` / `affect` / `chronicle` queries and updates via `SocietySimClient` (from `SIM-1`).
- **`kotor_player2/ailive_cards.py` & `kotor_player2/ailive_gossip.py`:** Opt-in read-only context provider injecting bounded witness-scoped chronicle snippets and social affinity hints into on-demand NPC prompt compilation when `society_sim_enabled=True`, without bloating `NpcCardStore` past `MAX_CARD_BYTES` (`12288`) or breaking OPSEC rules (`is_loose_lips`, `SECRET_TIERS`).
- **`kotor_player2/world_director/{guides.py,npc_barks.py}`:** Witness-event hooks when players converse near hub locals or defeat nearby threats, keeping `$0` LLM cost when shards/NPCs are idle.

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

- Depends on `SIM-1`; pending implementation (unit tests covering witness isolation, card byte caps, idle zero-LLM invariant, `.NET 10` retrieval/affect soak benchmark JSON under `validation/`, upstream `society-sim` issue filing if gaps appear, and Independent Challenger review).
