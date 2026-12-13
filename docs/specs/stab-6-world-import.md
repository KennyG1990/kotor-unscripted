---
id: STAB-6-WORLD-IMPORT
title: Keep shared world records intact during first conversion
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: kotor_player2/legacy_world.py
---

# [STAB-6-WORLD-IMPORT] Keep shared world records intact during first conversion

## Problem

At 0cb8c6a a bad territory, guild or raid group could disappear during the first database conversion. A subsequent world save could make the omission permanent.

## Scope & Target Functions

Full v1 under #284, following #560 and #562. Check conquest, guilds, invitations and operations in ClusterStore during first import only. Keep existing schema, transaction and one-time markers.

## Design & Contracts

Distinguish missing files from inaccessible files. Reject conflicting records, normalized duplicates, incompatible metadata and unmarked destination rows. Preserve the supported conquest backup. Keep guild tags and group IDs consistent with their managers. Skip individual malformed raid invitation values. Fall back to a usable next group ID for invalid counters.

## Acceptance Criteria

Keep all valid records on cold reopen and after a manager save. A solo raid leader can disband an imported group. A failed import leaves source files intact, with no new records or conversion markers. Repairing the input permits a clean retry. Subsequent opens respect committed state.

## Negative & Edge-Case Checks

Include truncated and mixed documents, inaccessible primary with a readable backup, mismatched tags and IDs, oversized invitations, colliding names, existing metadata and a failure in the last domain after earlier writes.

## Validation

Run WorldImport in tests/test_cluster_store.py and the coupled world, recovery, social, crafting, travel and raid suites on disposable offline Windows data. Interrupt conversion, repair, reopen in fresh processes and compare records. Record evidence on #565. Revert the scoped change to 0cb8c6a while retaining sources. Existing omissions, nested game rules and independent acceptance remain separate.
