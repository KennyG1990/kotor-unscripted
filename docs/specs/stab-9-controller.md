---
id: STAB-9
title: Separate companion memory, personality and conversation code
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: controller.py, timeline.py, persona.py, talk.py
commits: 78d6c1e, 05fb3dd, b230ee7
validation: Partial, see #288
---

# [STAB-9] Separate companion memory, personality and conversation code

## Problem

The 5998-line controller mixes orchestration, decisions, character history and conversations.

## Scope & Target Functions

P2 · #279 · Codex · controller.py, timeline.py, persona.py, talk.py.

## Design & Contracts

Move cohesive functions into focused modules. Keep one owner for runtime state, explicit dependencies and the existing Controller API. No changes to prompt wording or timing.

## Acceptance Criteria

Save, reload, personality and dialogue tests retain behaviour. The controller owns scheduling. Each extracted area can be tested in isolation.

## Negative & Edge-Case Checks

Check two companions, late responses after reload, a failed recall and no live AI. Avoid circular imports and hidden duplicate state.

On stop, cancel each companion's own queues, preserve borrowed health work and keep a completed reading from starting another prompt. Stop confirmed voice activity once under its original registration. Test a stalled game update and slow or failed disconnect. A running service call may finish after the 12-second join budget. See #542 and tests/test_companion_shutdown.py for offline proof and the outstanding independent check.

## Validation

Compare controller method signatures and run tests/test_timeline.py, tests/test_memory.py, tests/test_character_sheet.py and offline conversation and intent tests.

## Candidate evidence

At 05fb3dd the controller spans 920 lines. Fourteen behavior modules share one controller per companion. The notices module handles the talk hint, relationship changes, response delays and service outages. All 206 method signatures matched the previous controller. See #541 for the 489 offline checks. A source scan in the quest test now includes extracted modules. See #294 for the failed iteration and #283 for the subsequent save and reload checks. Further isolation of shared state remains open.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
