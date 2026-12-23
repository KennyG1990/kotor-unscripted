---
id: STAB-4
title: Report the actual outcome of a normal companion launch
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: launcher_app.py, engine.py
commits: a07047e, 26d6403
validation: Partial, see #285
---

# [STAB-4] Report the actual outcome of a normal companion launch

## Problem

launch_game references an undefined sandbox player name after starting the companion. Character sheet fallback also uses an undefined build.

## Scope & Target Functions

P0 · #279 · Codex · launcher_app.py, engine.py.

## Design & Contracts

Keep companion bookkeeping independent of sandbox profiles. Read the validated class from the active profile if sheet data is incomplete. No changes to friend or multiplayer launch selection.

## Acceptance Criteria

The normal launch returns one process ID, a second click reuses it and missing class labels do not discard a valid sheet.

## Negative & Edge-Case Checks

Rejected preflight, missing AI, process startup failure, existing guest, class zero and stale sandbox profile.

## Validation

tests/test_launcher_server.py and focused fake process and character sheet checks. Verify a hidden launch with an isolated install.

## Candidate evidence

Companion play clears the prior sandbox selection and uses the active profile for a missing class label. Overlapping requests now share one launch slot per launcher instance. All 36 launcher tests passed. A separate offline hidden launch on engine f2185661 passed eight checks. This covers the bridge and game without physical input or an external model. Separate launcher processes are outside this check.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
