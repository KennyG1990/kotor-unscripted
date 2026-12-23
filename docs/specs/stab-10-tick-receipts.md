---
id: STAB-10-TICK-RECEIPTS
title: Recover steady server performance checks after guest synchronization changes
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: tests/test_perf_and_hardening.py
---

# [STAB-10-TICK-RECEIPTS] Recover steady server performance checks after guest synchronization changes

## Problem

On 7c8202c and 0529bd5 the simulated host supplied no acknowledgement for party and alignment writes. The server retried on every update. Three performance checks reported 7, 10 and 11 calls against limits of 3, 2 and 3.

## Scope & Target Functions

Full v1 under #289, following #120 and #126. Update only the counting test host and additive regression coverage. Preserve all existing assertions, real senders, native commands, fallback behavior and protected verdicts.

## Design & Contracts

Model the legacy set_alignment and party clear and set replies from engine/src/libs/game/coopfree.cpp. Resolve names before IDs. Echo the actual connection, applied alignment or party and membership. Unknown players cannot confirm a successful update.

## Acceptance Criteria

Recover every existing call limit after confirmation. Missing replies and wrong recipients must trigger another attempt. A successful retry must end repeat work for that guest. Keep unrelated confirmed operations quiet.

## Negative & Edge-Case Checks

Include a numeric connection name, absent client, waiting client, out-of-range value and missing or wrong reply. Compare test source to 0529bd5 to ensure existing measurements and ceilings are unchanged.

## Validation

Run tests/test_perf_and_hardening.py and tests/test_tick_receipts.py with party, alignment and guild cases on offline Windows fixtures. Retain baseline failure, diff and candidate results on #574. Roll back only the scoped diff to 0529bd5. Independent adjudication and actual native performance remain pending.
