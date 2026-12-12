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

The first matrix run exposed a rendering dependency during inventory test collection. The offline comparison now imports without the rendering stack. Both Python jobs in [run 48988612064](https://github.com/KennyG1990/kotor-unscripted/actions/runs/48988612064) passed at 8b51395, including all five previous failures. Each recorded 157 passes, 27 subtests and one skip for the unstaged engine. The skipped library check passed separately against the staged Windows build. [Run 49000264173](https://github.com/KennyG1990/kotor-unscripted/actions/runs/49000264173) passed both Python jobs and the Linux engine at 4273d6d.

The matrix at 58f875f adds vendor recovery, companion savepoints, operator checkpoints and world slot selection. All twenty files run on both platforms. Local runs with the original expanded selection passed 233 tests and skipped one staged-library test, which passed separately with the isolated fixture. At 9f0525e the matrix expands to 23 files, including standalone transit, party menu and Player2 attribution. See #282 for current results and separate fixture checks.

[Run 49009041910](https://github.com/KennyG1990/kotor-unscripted/actions/runs/49009041910) passed all three jobs at 4ef0e41. The 24-file matrix at 75de66a adds offline capacity report checks under #339. The local run passed 353 checks and skipped the unstaged library check. The latter passed separately against the isolated runtime libraries. Only the native test executable linked the test-only mock library.

[Run 49014466364](https://github.com/KennyG1990/kotor-unscripted/actions/runs/49014466364) passed all three jobs on ec9db41. Both Python jobs recorded 353 passes, 27 subtests and one skip. The Linux engine passed 4,285 tests. [Run 49019067219](https://github.com/KennyG1990/kotor-unscripted/actions/runs/49019067219) at 8854780 passed both Python legs with 407 passes, 27 subtests and one unstaged library skip each, plus 4,285 Linux engine tests. This covers the 25-file selection including loot and individual boss rewards.

Under #358 the 29-file selection adds SQLite storage, weekly recovery, titles and invasion caches. The local run passed 468 checks. The unstaged library check passed separately with the isolated runtime.

Under #368 the 31-file selection adds database identity, rollback and native character ownership. Its offline run passed 532 checks. The staged library check passed separately on Windows. [The owning task](https://github.com/KennyG1990/kotor-unscripted/issues/368) tracks the two Python jobs and Linux engine for this selection.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
