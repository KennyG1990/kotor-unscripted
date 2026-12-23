---
id: STAB-2-IDS
title: Prevent reused market IDs from replacing another seller's stock
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: kotor_player2/vendor_storage.py
---

# [STAB-2-IDS] Prevent reused market IDs from replacing another seller's stock

## Problem

At b3c71ba a deleted or reset counter let another seller replace an existing listing or stall. The server reported success and took an item or 750 credits.

## Scope & Target Functions

Full v1 under #281 and #586. Extend the market snapshot check from #579. Cover consignments, player stock and deed purchases. Keep the game client, migration, targeted recovery and database format unchanged.

## Design & Contracts

On strict reads and proposed writes, the next number must be greater than every surviving ID the corresponding allocator can generate. Check keys, embedded IDs, queued and interrupted returns, NPC sales and payout history. Keep custom keys distinct. If allocation is uncertain, pause trading before changing inventory or a wallet. Never infer missing history or repair a world automatically.

## Acceptance Criteria

With either sequence missing, equal to or behind a retained ID, preserve the market and both players' balances and inventory. After a fixture repair the same action succeeds once under a fresh ID. Reopening shows both owners.

## Negative & Edge-Case Checks

Exercise gaps, pending returns, a fifth digit, custom IDs, ordinary empty and sparse markets, competing writers, targeted recovery and proposed invalid writes. Historical IDs with no remaining evidence cannot be reconstructed.

## Validation

Run tests/test_vendor_storage.py, coupled market, recovery, legacy ledger and cluster checks, plus a fresh-process reopen. Keep failures and results on #586. Roll back by reverting this change. Independent verification remains pending.
