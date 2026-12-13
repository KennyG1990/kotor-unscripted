---
id: STAB-6-RAID-STORAGE
title: Preserve raid groups and invitations across competing saves
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: kotor_player2/raid_storage.py
---

# [STAB-6-RAID-STORAGE] Preserve raid groups and invitations across competing saves

## Problem

At b22bd00, inviting a player to a healthy group removed a damaged group from the same database. Two servers also confirmed distinct invitations while only the last writer's change survived a restart.

## Scope & Target Functions

Full v1 under #284. Move OpsGroupManager out of mmo_raids, retain its imports and isolate the SQLite contract in raid_storage. Preserve #62, including three squads of four and the existing party ID offset. Leave player commands, world import, sharding and profile data alone.

## Design & Contracts

Read groups, invitations and the next ID together. Check that exact revision in the write transaction. Stop on incomplete or conflicting state, keep unconfirmed membership out of chat and report an unavailable registry without exposing storage details. Creating a group through an invitation must commit both changes together.

## Acceptance Criteria

After a collision the losing server reports a failed save and can retry from fresh data. Reopening preserves both groups, pending invitations and the next ID. Keep existing cross-area chat, leader succession, eviction and disband behavior. Preserve exact IDs during first import.

## Negative & Edge-Case Checks

Use independent writers, an unreadable group, mismatched leader, duplicate membership, invalid invite and counter, failed save after implicit creation and a nested transaction. Confirm an unrelated area can still start.

## Validation

Run raid storage, group, cluster, legacy world, chat, party, performance and packaging checks. Repeat both cases in fresh processes. Record evidence and independent review on #577. Revert the scoped change with all three tables intact.
