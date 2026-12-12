---
id: STAB-5
title: Make automated checks representative on Windows and Linux
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: .github/workflows/ci.yml, tests/test_diagnostics_and_crash_reporter.py
commits: c9018cd, 8b51395, 58f875f, 9f0525e, 75de66a, 3a37e17, 1de7cc9, 3d3286e
validation: Partial, see #282
---

# [STAB-5] Make automated checks representative on Windows and Linux

## Problem

Run 48958105687 passed engine checks but failed five Python tests on Linux. Nine selected files omit important player journeys.

## Scope & Target Functions

P1 · #279 · Codex · .github/workflows/ci.yml, tests/test_diagnostics_and_crash_reporter.py.

## Design & Contracts

Distinguish platform-specific fixtures from common rules. Run common checks on both supported platforms, including undefined names and critical handoffs. Preserve diagnostic privacy assertions.

## Acceptance Criteria

Both platforms exercise relevant paths and publish individual results. A broken launch, bad transfer or synthetic redaction regression fails the corresponding check.

## Negative & Edge-Case Checks

Use disposable fixtures without credentials, live APIs, local game data or network services. Document each justified platform exclusion.

## Validation

Compare the original five failures with fresh GitHub Actions results on the candidate. Include tests/test_spec_sheets.py.

## Candidate evidence

The first expanded matrix exposed a rendering dependency during inventory test collection. The offline comparison now imports without the rendering stack. Both Python jobs in [run 48988612064](https://github.com/KennyG1990/kotor-unscripted/actions/runs/48988612064) passed at 8b51395, including the five original failures.

The 31-file selection includes launch, companion, travel, economy, storage and recovery checks. [Run 49027774049](https://github.com/KennyG1990/kotor-unscripted/actions/runs/49027774049) passed at 76a3829. Windows and Ubuntu each recorded 532 passes, 27 subtests and one skipped staged-library check. The Linux engine passed 4,285 tests. The skipped check passed separately with isolated Windows runtime libraries. See #368 for the fixture and review, and #282 for previous selections. This evidence covers the named revision only.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
