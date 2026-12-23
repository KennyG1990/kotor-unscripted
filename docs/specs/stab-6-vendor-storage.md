---
id: STAB-6-VENDOR-STORAGE
title: Preserve vendor listings, shelves and stalls across competing saves
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: kotor_player2/vendor_storage.py
---

# [STAB-6-VENDOR-STORAGE] Preserve vendor listings, shelves and stalls across competing saves

## Problem

Under `cluster_store.py` (`load_vendors` / `save_vendors`), non-strict vendor reads skipped corrupt rows, while `VendorManager` lacked single-snapshot optimistic revision tracking across full saves (`rent_shelf`, `consign_item`, `stock_vendor_item`, `tick_npc_buyers`, stall leases). Competing saves could silently overwrite shelves/listings, raw SQLite errors leaked into user messages, and `consign_item`/`stock_vendor_item` checked only `lid in self.data['listings']` instead of matching the seller's listing on rollback.

## Scope & Target Functions

Full v1 under `#284` (`#579`). Add `kotor_player2/vendor_storage.py` and wire `ClusterStore` (`load_vendors*`, `save_vendors*`) plus `VendorManager` (`mmo_vendors.py`). Preserve targeted crash-recovery behavior (`vendor_recovery`, `vendor_purchase`, `vendor_claims`, `vendor_expiry`) and `test_vendor_recovery.py`.

## Design & Contracts

Read `vendor_listings` and `vendor_meta` in one `UNION ALL` SQLite snapshot (`read(conn, strict=True)`), rejecting malformed JSON, duplicate keys, non-finite numbers, invalid metadata schemas/types, and invalid or regressed `next_listing_id`/`next_vendor_id`. Compare canonical SHA-256 revisions (`check_write`) inside `BEGIN IMMEDIATE`, check nested transactions before acquiring `VendorManager.lock`, pause without leaking raw errors on damaged storage or failed commits, and verify full listing ownership/identity before withholding returned items on rollback.

## Acceptance Criteria

Damaged listings or metadata halt vendor mutations without modifying SQLite or exposing internal storage text, and recover cleanly once storage is repaired. Competing shelf/listing writers fail cleanly, preserve earlier writes, refund/return losing items when another seller claimed `L00xx`, and succeed on retry. Reopening confirms all committed listings, shelves, stalls, and monotonic IDs.

## Negative & Edge-Case Checks

Test corrupt listings, duplicate JSON keys, `NaN` values, invalid metadata types (`None`, lists, bool/float/zero sequence IDs), meta key `'listings'`, SQLite `BEFORE INSERT ON vendor_meta` failure triggers, competing `L00xx` consignment allocation, `tick_npc_buyers` failure rollback, and nested transactions under non-reentrant `threading.Lock()`.

## Validation

Run offline vendor, cluster store, legacy ledger, and coupled storage/hardening/spec suites (`pytest` + `ruff`), plus separate-process cold damage/repair and race/retry checks (`local/vendor579-cold.py`). Record evidence on `#579`; independent/protected verification remains open.
