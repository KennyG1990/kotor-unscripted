---
id: STAB-2
title: Keep buyer, listing and seller consistent on settlement failure
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: mmo_vendors.py, cluster_store.py
commits: 33e8d34, 4aecbcb, 314d115, debb7c0, b6a0b68, a90f85b, 4faa2d7, c9035cc, d865c96, 3800825
validation: Partial, see #281, #297, #316, #318 and #319
---

# [STAB-2] Keep buyer, listing and seller consistent on settlement failure

## Problem

A simulated failed save after a 400 credit purchase left the item listed, buyer charged and seller unpaid. See MARKET-1 and MARKET-2.

## Scope & Target Functions

P0 · #279 · Codex · Vendor modules, cluster storage, gateway restore and the opt-in native vendor commands.

## Design & Contracts

Track a unique purchase and its outcome durably. Reconcile engine effects and the ledger on retry or restart. Never report a refund until confirmed.

## Acceptance Criteria

Exactly one item changes hands, the buyer pays once and the seller receives the net amount once, or everyone returns to their original state.

## Negative & Edge-Case Checks

Inject faults before and after debit, delivery and ledger save. Retry after reopening, race two buyers and include a crafted item.

## Validation

Run tests/test_vendor_purchase.py, tests/test_mmo_vendors.py, crafting, raid loot and cluster store checks. Exercise tools/vendor_purchase_hidden_check.py with isolated clients and storage.

## Candidate evidence

Commit 33e8d34 reserves the listing before debit, checks actual balances and item identities, stores the delivered receipt with the buyer snapshot and settles the seller once. Consignment saves the seller snapshot. Unconfirmed payments remain on hold for reconciliation under #297.

Hidden run 20261212T145022Z passed 17 of 17 on f2185661. A database backup made after delivery but before final settlement restored both clients on a new server. The buyer paid 400 once, the seller received 380 once and the fee was 20. Earlier run 20261212T144717Z lost its temporary client profiles during test cleanup. See #281 for the preserved failure and recovery. Independent acceptance is pending.

At 4aecbcb the same check also accepts `--interrupt` with `reserve`, `debit`, `grant` or `collect`. Four interrupted operations and the confirmed-delivery case passed 75 checks on two hidden clients. Each new server used a database backup made before disconnect. Read-only comparisons found matching purchase and pending payout records in the original and recovered databases. This simulates a stopped operation. It does not prove recovery after a hard crash or intervening saves.

## Expired stalls

Under #486, after the grace period the market must stop selling the stock. Pack the stall, close listings, credit the owner and preserve overflow for collection in a single transaction. A conflicting owner, pending settlement or unreadable market must keep the affected return on hold. Use tests/test_vendor_expiry.py and stop a disposable process before commit. After two restarts the owner must receive exactly one return.

Under #489, reserve one overflow item before sending it to the pack. A confirmed refusal restores the queue. An uncertain reply or failed final save leaves that item on hold. Keep its linked listing until resolution. Crafting goods and the locker change share one database commit. Run tests/test_vendor_claims.py and stop a disposable child after the grant. Reopening must never grant the same item again.

## Recovery contract

- #297 releases a reservation only after the coordinator observes its dedicated child exit during that operation and a fresh authoritative gateway confirms the same saved character. Any intervening vault write invalidates the proof. Coordinator loss, legacy receipts and separate crafting lockers stay on hold.
- #316 and #318 check the live connection, previous operation, expected balance and exact change in the engine. A dropped reply permits a receipt read only. Refuse collection if an ordinary payment would exceed 10 million credits. Larger accumulated balances can be collected in recorded portions.
- #319 allows one native item delivery per confirmed debit. Check save capacity, item identity and receipt agreement. A contradictory item count or missing result leaves the transaction held. Crafting lockers share the SQLite receipt transaction.

Run both halves from the same revision. Older hosts cannot confirm these commands, so new purchases and collections are refused. Existing holds need reconciliation before any rollback. The general grant command and friend launcher stay unchanged.

For the real process exit cases use `--engine-exit` with each interruption. Add `--wallet-limit` to collection. The earlier 58f875f matrix passed 176 checks across nine cold starts. The Windows engine 0147c1caa1 and coordinator c2d3017 passed 181 checks across nine fresh paired runs, including four process exits, four ambiguous database copies and a normal cold restart. See #319 for exact identities. At a90f85b, 87 coupled Python tests passed and the Windows engine passed 4,270 tests with 13 skips. See the owning tasks for current runtime and independent review status.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
