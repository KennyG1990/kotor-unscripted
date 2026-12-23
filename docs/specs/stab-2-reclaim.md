---
id: STAB-2-RECLAIM
title: Keep an unsold item off the market until its return is confirmed
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: kotor_player2/vendor_reclaim.py
---

# [STAB-2-RECLAIM] Keep an unsold item off the market until its return is confirmed

## Problem

At 544e6cc the owner ledger could put a delivered item back on sale after losing the host reply. A second reclaim gave the seller another copy. Success also lacked a saved inventory checkpoint.

## Scope & Target Functions

Full v1 under #281 and #588. Cover VendorManager.reclaim_unsold, the ledger callback, shared stall returns and offline market comparison. Keep existing client commands, engine, database schema and recovery permissions unchanged.

## Design & Contracts

Pin the selected listing and session. Reserve a physical item before contacting the host to deliver it. Share the stall return checks for item identity, count, owner and character snapshots. Finish the return and save the inventory together. Restore the original offer only on a confirmed refusal. Credit crafting stock and retire its listing in one local transaction.

## Acceptance Criteria

One confirmed return survives reopen with the saved character. A lost grant reply, changed session, abrupt exit or failed final save leaves a visible hold. Neither the seller nor a buyer may take that item again. Show held returns in the owner ledger and private offline report without retrying them.

## Negative & Edge-Case Checks

Cover stale menu selection, competing writes, wrong owner, duplicate queue references, forged gear, invalid counts, locker rollback, recipe credit, confirmed refusal, terminal cleanup and restart. Decline physical returns without saved inventory support. Reject contradictory reservation and sale or terminal states before trading or cleanup. Never infer delivery from a timeout.

## Validation

Use temporary worlds, headless test hosts and separate processes. Exercise vendor, bank, comparison, cluster and spec tests. Evidence and independent verdict belong on #588. Roll back the code together and preserve unresolved rows for review. No automatic repair or deployment.
