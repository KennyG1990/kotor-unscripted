---
id: STAB-6-CRAFTING-STORAGE
title: Preserve saved lockers across full crafting updates
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: kotor_player2/crafting_storage.py
---

# [STAB-6-CRAFTING-STORAGE] Preserve saved lockers across full crafting updates

## Problem

At 0b5e153 a grant to one player erased an unrelated unreadable locker. A stale manager also overwrote a delivery from another process. These worlds had already completed legacy conversion.

## Scope & Target Functions

Full v1 under #284. Cover ClusterStore full crafting reads and replacements, the crafting manager, automatic collector updates and cancellation of idle orders. Use synthetic SQLite only. Keep targeted bank and vendor deliveries available. No schema change, automatic repair or replay of charges.

## Design & Contracts

Read both crafting tables in one statement. Compare the loaded snapshot with committed data inside the write transaction. Refuse malformed rows, invalid metadata, incomplete replacements and stale writers. Defaults apply to missing fields. Do not silently replace stock of the wrong type. Keep the retry record for a claimed order until its reopening succeeds.

## Acceptance Criteria

A normal grant persists through reopen. Concurrent deliveries and damaged records survive byte for byte. Repair permits a fresh grant. Report a bounded diagnostic, pause affected background work and do not repeat a spawn after a conflict.

## Negative & Edge-Case Checks

Include a separate process, both lock arrangements, field and table shape errors, numeric overflow, metadata collisions, cold retry, rollback, conflicting background saves, repeated cleanup and healthy bank withdrawals next to unreadable data.

## Validation

Run tests/test_crafting_storage.py, coupled crafting, vendor and bank tests, then the Windows CI selection. See #567 for local receipts. Revert this scoped diff to 0b5e153 while retaining all records. Nested game rules, cross-system costs, historical omissions and independent acceptance remain separate.
