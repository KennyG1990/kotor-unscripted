---
id: STAB-2-FEES
title: Confirm market charges and refunds before reporting success
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: kotor_player2/vendor_fees.py
---

# [STAB-2-FEES] Confirm market charges and refunds before reporting success

## Problem

At 50610f0 a seller could pay 100 credits for a shelf or 750 for a deed and get nothing after a lost reply. Even a rejected refund produced a success message.

## Scope & Target Functions

Full v1 under #281 and #592. Shelf rent, deeds, charged stall deployment and renewal use one payment path. Preserve free placement, other sales, the native protocol and existing saves.

## Design & Contracts

Record a fee and starting inventory before a single receipt-backed debit. Save the service and resulting wallet together. Only refund a confirmed debit after proving that the service did not commit. Keep uncertain operations in an additive vendor_fees table for read-only offline review. Never send a second payment during recovery.

## Acceptance Criteria

A successful fee buys one service at its advertised price. A lost reply with matching native proof succeeds once. Confirmed refusal leaves no charge. A failed save can only report a refund after confirmation. Otherwise block further fees for that owner through restart.

## Negative & Edge-Case Checks

Cover disconnect, changed session, competing services, lost refund, storage errors, stale inventory, service cap and reusing the same leased pad. Verify that sibling owners remain functional. A pending fee needs operator review.

## Validation

Use headless Windows market, bank, storage, offline report and spec tests. Reopen a disposable world in separate processes. Keep failure history and independent review on #592. Revert together only after preserving outstanding fee records and pausing affected trading.
