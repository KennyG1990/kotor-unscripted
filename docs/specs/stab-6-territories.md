---
id: STAB-6-TERRITORIES
title: Preserve territory control when a world save is incomplete
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: kotor_player2/conquest.py
---

# [STAB-6-TERRITORIES] Preserve territory control when a world save is incomplete

## Problem

At b22bd00 an unrelated beacon action silently replaced an unreadable territory with a neutral one. Two servers could both save capture number two and lose one of the captures.

## Scope & Target Functions

Full v1 under #284. Cover ConquestManager and full territory saves in ClusterStore. Keep existing faction rules, cooldowns, history limits, upkeep and mixed-game territory behavior. Preserve #114 and #115. No live world changes or automatic repair.

## Design & Contracts

Read and validate territories and metadata as one snapshot. Compare the original inside the transaction before replacing it. Only confirm a capture after commit. Invalidate any uncertain working copy and reload before retrying. Log a concise warning when updates pause.

## Acceptance Criteria

A failed save preserves both tables. Other areas can continue running. After repair or a competing save, another attempt uses current ownership, pressure and cooldowns. Reopening shows both captures with separate sequence numbers.

## Negative & Edge-Case Checks

Exercise damaged territory and metadata, missing or stale sequence, duplicate fields, interrupted writes, different managers and nested rollback. Check beacon, upkeep and rally outcomes. Keep first conversion and valid mixed-game saves readable.

## Validation

Use offline conquest, cluster, faction, legacy and coupled tests. Repeat capture and recovery from fresh processes. Record evidence on #578. Restore via scoped revert with both tables retained. Independent verification remains open.
