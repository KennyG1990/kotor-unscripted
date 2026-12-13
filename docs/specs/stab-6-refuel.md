---
id: STAB-6-REFUEL
title: Commit orbital refueling and its charge together
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: kotor_player2/crafting/orbital_refuel.py
---

# [STAB-6-REFUEL] Commit orbital refueling and its charge together

## Problem

At ca78d37, a failed crafting save left an automatic refueling charge on the player. A fresh process could charge the same rig again before delivering any fuel.

## Scope & Target Functions

Full v1 under #284. Cover the automatic engineer path from step_harvesters through fleet pricing and persistence. Preserve manual purchases, current game rules and the friend path. Use disposable offline worlds.

## Design & Contracts

Quote without spending. Track remaining escrow per owner through the tick. Recheck participating profiles and the full crafting snapshot inside one SQLite transaction. Publish balances, updated cycles and messages only on success. Reject a nested transaction and never charge a held profile.

## Acceptance Criteria

A single eligible rig receives three cycles for one charge at rank one. Reopening and retrying after a failed save cannot double charge. Preserve quest progress and independent deliveries. Multiple rigs cannot spend more than the available balance.

## Negative & Edge-Case Checks

Interrupt profile or rig writes, change a profile before commit, try insufficient escrow, inactive engineer, absent hull and wrong planet. Cover a held profile alongside an eligible owner and test shared and separate locks.

## Validation

Run tests/test_orbital_refuel.py with crafting, fleet, storage and profile suites. Repeat the failure and retry in separate processes. Retain evidence on #568. Roll back this scoped change to ca78d37 with databases preserved. No historical refunds, live migration or independent acceptance.
