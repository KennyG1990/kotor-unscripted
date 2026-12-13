---
id: STAB-5
title: Make automated checks representative on Windows and Linux
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: .github/workflows/ci.yml, tests/test_diagnostics_and_crash_reporter.py
commits: c9018cd, 8b51395, 58f875f, 9f0525e, 75de66a, 3a37e17, 1de7cc9, 3d3286e, 3f4592b, fd972e8, ef4f15e, 00b20c3, 362ac98, fcbc87b, 5d11f92, feca530, 40375ee, bd99f45, 6196b10, 6232b1c, f5dccb1, 1b7d8e9, f0ec7a3, cb2808f, c62eb36, ef579c9, 9aa7ec6
validation: Partial, see #282
---

# [STAB-5] Make automated checks representative on Windows and Linux

## Problem

Run 48958105687 passed engine checks but failed five Python tests on Linux. Nine selected files omit important player journeys.

## Scope & Target Functions

P1 · #279 · Codex · .github/workflows/ci.yml, tests/test_diagnostics_and_crash_reporter.py.

## Design & Contracts

Distinguish platform-specific fixtures from common rules. Run common checks on both supported platforms, including undefined names and critical handoffs. Preserve diagnostic privacy assertions.

The shared Windows and Ubuntu selection includes all three extracted groups in #559. Removing a file from an explicit pytest list can silently drop tests even when local discovery still finds them. Compare selected test identities before and after each split.

## Acceptance Criteria

Both platforms exercise relevant paths and publish individual results. A broken launch, bad transfer or synthetic redaction regression fails the corresponding check.

## Negative & Edge-Case Checks

Use disposable fixtures without credentials, live APIs, local game data or network services. Document each justified platform exclusion.

## Validation

Compare the original five failures with fresh GitHub Actions results on the candidate. Include tests/test_spec_sheets.py.

## Candidate evidence

The first expanded matrix exposed a rendering dependency during inventory test collection. The offline comparison now imports without the rendering stack. Both Python jobs in [run 48988612064](https://github.com/KennyG1990/kotor-unscripted/actions/runs/48988612064) passed at 8b51395, including the five original failures.

The 73-file selection (#540, #546) covers loading, NPC snapshots, build plans, companion shutdown, hints and service outages. At 9aa7ec6 the local Windows run passed 1,925 checks. The staged-library check skipped in the checkout. Keep the new engine fixture and hosted checks open.

The 67-file selection (#529) adds tests/test_alignment_delivery.py and tests/test_alignment_native.py. Windows and Linux use the same Python selection. The first run caught two failures in chat polling (#524) and one at simultaneous world startup (#530). At c62eb36 Windows passed 1,786 checks. The skipped library check passed separately on the prior distribution fixture. The updated engine and hosted jobs still need verification.

The 65-file selection (#521) retains all 63 files from #515 and adds tests/test_party_delivery.py and tests/test_ship_delivery.py. The relay diagnostic requires both native party capabilities on both hosts. At f0ec7a3 Windows passed 1,687 checks. The unstaged checkout skipped the library test. That test passed separately on the b6ea963b02 runtime fixture. Both isolated seats matched the 15 required local binaries. Hosted results remain pending.

The 56-file selection (#482) adds offline first-movement diagnosis on both platforms. Windows passed 1,247 checks. The separate library test skipped in this checkout. The f0fe20e4c4 development folder was rejected for its test-only DLL. The runtime fixture passed the library test and matched all 15 required binaries from either seat.

The 55-file selection (#470) adds ordinary profile writes, credits, physical items, crafting lockers and stale bank selections on both platforms. The exact Windows list passed 1,186 checks. The package check passed separately against f0fe20e4c4 with 15 matching binaries per seat. The Windows native suite passed 4,273 checks with 13 skips. Hosted results for this selection remain pending.

The 50-file selection (#455) adds ship profile continuity, Comlink and raid tracker reads, automatic saves and manual checkpoints. Run all five on Windows and Ubuntu. The local Windows run passed 1,035 checks. The library check passed separately against the isolated a76e0dd094 runtime. Hosted results remain pending.

The 45-file selection (#436) includes tests/test_travel_identity.py for occupied destinations, stale snapshots, rollback and retry. Keep tests/test_level_checkpoint.py (#429) for immediate disconnect and shutdown. Local Windows Python 3.12 passed 871 checks. The staged-library check skipped in the checkout and passed against the isolated fixture for 166be6f035. Both seats matched the engine and 14 libraries. Hosted runs on this revision remain pending.

The 43-file selection (#421) includes the 58 shutdown and offline comparison checks in tests/test_held_recovery.py and tests/test_held_comparison.py. Require separate paused progress, no replay, visible refusal and unchanged offline worlds. Local fixture runs cannot establish the hosted Windows or Linux verdict.

The 41-file selection adds tests/test_hud_delivery.py (#414) to check acknowledgements, chunk membership, fallback and retry. A simulated duplicate replacing guest 33 must fail at the original roster comparison (#416). Native HUD delivery is separate under #408.

The previous 40-file selection includes launcher shutdown, installation choice, Player2 prompt consent, voice, cold database identity and transit capacity. [Run 49047617440](https://github.com/KennyG1990/kotor-unscripted/actions/runs/49047617440) at 3f4592b recorded 651 passes, 54 subtests and one missing staged-library fixture on each Python host. See #390 for the separate engine job. The earlier complete run at 76a3829 is recorded on #368.

For #392 compare each Windows development seat with the distribution fixture using `python tools/check_runtime_fixture.py BUILD_DIRECTORY FIXTURE_DIRECTORY ENGINE_SHA256`. The diagnostic uses pefile to compare local normal and delay-loaded imports. At 5efb3bd01c both seats matched the same engine and 14 local libraries. The development-only test library is absent from the distribution fixture. This check does not cover missing dependencies absent from both folders, dynamic loading or a packaged launch.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
