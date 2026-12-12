---
id: STAB-2
title: Keep buyer, listing and seller consistent on settlement failure
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: mmo_vendors.py, cluster_store.py
commits: 33e8d34, 4aecbcb
validation: Partial, see #281 and #297
---

# [STAB-2] Keep buyer, listing and seller consistent on settlement failure

## Problem

A simulated failed save after a 400 credit purchase left the item listed, buyer charged and seller unpaid. See MARKET-1 and MARKET-2.

## Scope & Target Functions

P0 · #279 · Codex · mmo_vendors.py, vendor_purchase.py, cluster_store.py.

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

For #297, record a durable operation ID with the actual character change before permitting automatic retry. The same ID must return the original outcome without another debit, item or payout. Until that evidence exists, leave ambiguous transactions on hold. Balance alone cannot distinguish an unpaid seller from one who already spent the proceeds.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
