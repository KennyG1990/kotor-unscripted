---
id: STAB-3
title: Restore companion state precisely across historical cleanup
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: timeline.py, controller.py, profile.py
commits: 062aecd, e2bbfe5, 11dd3ae
validation: Partial, see #283, #296 and #298
---

# [STAB-3] Restore companion state precisely across historical cleanup

## Problem

After 201 later changes a controller fixture restored trust 25 instead of 31 at the same save time. Cleanup drops intermediate states.

## Scope & Target Functions

P0 · #279 · Codex · timeline.py, controller.py, profile.py.

## Design & Contracts

Preserve the state visible at each save. Keep branch boundaries and independent player settings. Retain old stores and document which previously discarded data cannot be recovered.

## Acceptance Criteria

An older save restores the same trust, goal, identity, promises and history before and after cleanup, process restart and branching.

## Negative & Edge-Case Checks

Two changes in a minute, same-second saves, crash, old tag and two companions. No future memory or accidental new character.

## Validation

Run tests/test_timeline.py, tests/test_timeline_retention.py and tests/test_memory.py. Check the 200-change threshold, a reopened fixture and a hidden campaign reload.

## Candidate evidence

Commit 062aecd retains each distinct changed second as a compressed state. Clock-only changes still deduplicate. Older stores open without migration. Already discarded states cannot be reconstructed. Storage now grows with distinct changed seconds.

Three new checks failed on db96c28 and passed after the change. Controller trust restored to 31. The isolated campaign at 20261212T143647Z passed 18 of 18 checks including a crash and reload. See #296 for the old sampling expectation and #298 for two saves with the same branch and second. Independent acceptance is pending.

The #298 candidate e2bbfe5 adds compact save marks referencing the synchronized profile, character and last visible journal entry. Reload identity detects reloading the same mark. Guarded writes reject stale session or companion state. Existing branch marks remain readable. New snapshots require a compatible host and matching local stores. Saving between synchronization polls retains the last synchronized state.

On Windows build f534486d29 the hidden same-second probe loaded two slots five times including an overwrite. Trust, journal cutoffs and stale writes matched expectations. The separate campaign passed 18/18 including a crash, character recovery and an earlier save. See #298 for the first frozen-host test and the retained failures. The baseline campaign used direct sheet setup. The normal creation path lost the pre-meeting save when it rotated the empty record.

The #309 change keeps the record on first creation, archives both stores when replacing an existing person, and exercises the creation completion handler with a scripted reply. Both regression cases passed. On the same build the expanded probe restored three slots seven times at played second 5. The pre-meeting slot returned the same person at trust 25 with no later journal entry. The later slot restored trust 41 and one later entry.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
