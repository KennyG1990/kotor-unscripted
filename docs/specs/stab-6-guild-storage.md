---
id: STAB-6-GUILD-STORAGE
title: Keep guilds and invitations intact on conflicting saves
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: kotor_player2/guild_storage.py
---

# [STAB-6-GUILD-STORAGE] Keep guilds and invitations intact on conflicting saves

## Problem

At 7c8202c an ordinary invitation could remove a damaged guild and its pending requests from an existing SQLite world. Two processes could both report success while only one invitation survived.

## Scope & Target Functions

Full v1 under #284. Cover GuildManager and full guild reads and replacements in ClusterStore. Preserve the cross-area behavior in #72. Use disposable offline worlds, without retroactive repair or changes to profile and travel rules.

## Design & Contracts

Read guilds and ordered invitations in one snapshot. Check the registry and its revision in the write transaction. Refuse damaged, incomplete or competing updates. Keep storage details out of notices. A paused manager cannot publish a new membership, use stale membership or report a failed save as successful.

## Acceptance Criteria

Preserve both tables on rejection. A retry after repair or refresh works across areas. Keep the oldest-invitation rule, member limit, leadership transfer, disband and normal guild chat. One failed registry must not prevent unrelated startup work.

## Negative & Edge-Case Checks

Include an unreadable row, invalid keys or membership, failed profile lookup after create or accept, ambiguous invitations, independent writers, a nested call on a shared lock, and a simulated storage failure while transferring leadership.

## Validation

Run tests/test_guild_storage.py and coupled social, ship, profile, chat and legacy tests. Repeat the damaged and conflicting invitation cases in fresh processes. Record results on #572. Revert scoped source to 7c8202c with both tables retained. Independent verification remains open.
