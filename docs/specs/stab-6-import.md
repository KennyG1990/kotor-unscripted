---
id: STAB-6-IMPORT
title: Refuse an empty world when legacy character import fails
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: kotor_player2/legacy_players.py
---

# [STAB-6-IMPORT] Refuse an empty world when legacy character import fails

## Problem

At 2a50238 a broken players.json could open an empty world. Saving one new visitor marked the import complete, so restoring the source no longer brought back the previous characters. A valid document with an invalid row also lost that character during conversion.

## Scope & Target Functions

Full v3 under #284. Only the first legacy player import into ClusterStore. Keep the database schema, other domains, existing migration markers and established worlds unchanged. Existing historical omissions still need operator recovery.

## Design & Contracts

Read the complete source before inserting a player. A missing or broken document permits a complete backup. A readable empty object is authoritative. A storage error, incomplete row, duplicate field or unusable character binding stops the import. A world with neither file can start normally. Preserve the old opaque token format.

## Acceptance Criteria

Import every profile, its vault and the player migration marker together. Otherwise leave the marker unset, preserve the originals and support a cold retry after repair. If unmarked database records coexist with legacy input, preserve both for operator review.

## Negative & Edge-Case Checks

Check a damaged primary, bad backup, inaccessible file, mixed rows, duplicate keys, padded character names, malformed bindings, occupied vaults and a database interruption on the second player. Keep a complete backup usable when the primary is truncated.

## Validation

Run LegacyCharacterImport in tests/test_legacy_characters.py and the travel, vault and world identity checks. Use isolated processes to verify first refusal, repaired import and reopen. See #560 for evidence. Restore only the isolated code diff on regression. Never remove databases, journals or markers to force another import. Independent verification remains pending.
