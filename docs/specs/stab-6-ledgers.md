---
id: STAB-6-LEDGERS
title: Preserve legacy crafting lockers and vendor listings during import
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: kotor_player2/legacy_import.py
---

# [STAB-6-LEDGERS] Preserve legacy crafting lockers and vendor listings during import

## Problem

At e869068, a bad locker or market record could disappear while the rest of the file imported. An unreadable file allowed a first save to mark that domain complete. Replacing the file later did not bring the missing records back.

## Scope & Target Functions

Full v2 under #284 and #281. Check initial conversion of crafting.json and vendors.json in ClusterStore. Share document loading with #560. Preserve existing SQLite schemas, ordinary saves and marks. Use offline disposable fixtures.

## Design & Contracts

Confirm the source is a readable object, record keys are usable by the destination and each row is an object. Match supported metadata types to the current writers. Stop on unknown fields, duplicate keys or ambiguous ownership between unmarked database rows and legacy input. Preserve both sources for review.

## Acceptance Criteria

Before import, check the next six ID counters against existing listings, stalls, crafted items, work orders, harvesters and subcomponents. Confirm the first new IDs with freshly opened managers. Keep all supported rows and metadata on cold reopen. Refuse partial import before committing any domain or flag. A genuinely new world can still open. After a successful conversion stale files cannot replace confirmed SQLite state.

## Negative & Edge-Case Checks

Exercise truncation, mixed rows, normalized locker key collision, invalid counters, existing metadata and retry after restoring a complete source. A market refusal must roll back players and crafting imported in the same transaction.

## Validation

Run LegacyLedgerImport and LegacyCharacterImport in tests/test_legacy_ledgers.py and tests/test_legacy_characters.py with the coupled vendor, crafting and world tests. Compare first save and two fresh processes after repair. Record evidence on #562. Roll back only the scoped diff to e869068. Existing omissions, nested game semantics and protected verification remain separate.
