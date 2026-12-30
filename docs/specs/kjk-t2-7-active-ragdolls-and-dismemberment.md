---
id: KJK-T2-7
title: Client-Side View-Only Active Ragdolls & Seeded Saber Dismemberment
repo: kotor-coop-player2
milestone: kjk-tier2
status: Deferred
labels: enhancement, graphics, low-priority, spec-sheet, repo:kotor-coop-player2
source_ref: kjk-engine/kjk docs/RAGDOLLS.md, crates/ragdoll (MIT)
commits: Deferred (no C++ JoltPhysics dependency integrated)
validation: Deferred until a physics-library dependency is decided
---

# [KJK-T2-7] Client-Side View-Only Active Ragdolls & Seeded Saber Dismemberment

## Problem

Defeated humanoid enemies currently play fixed canned death animations and remain intact regardless of fatal lightsaber strike.

## Scope & Target Functions

- `kotor-coop-player2`: view-only physics ragdoll bridge (requires `JoltPhysics` or similar) + deterministic `(entity_id, kill_tick)` severing limb cap generator

## Design & Contracts

- Keep simulation/combat authority untouched; drive ragdoll poses strictly on local view side after lethal hit.
- Seed optional severing deterministically from `(entity_id, kill_tick)` and render cooling seared limb caps.

## Acceptance Criteria

- Fatal saber blows optionally trigger client-side ragdolls and limb caps with zero desync or lootable-corpse loss.

## Negative & Edge-Case Checks

- Zero coupling to server combat state, quest triggers, or corpse loot containers.
- Explicit `EnableGore=false` opt-out disables severing completely.

## Validation

- Deferred until a C++ rigid-body physics dependency (`JoltPhysics`) is justified and prioritized.
