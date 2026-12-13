---
id: STAB-12
title: Resume feature delivery against a tested integration candidate
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: docs/specs/cond-1*, docs/specs/house-2*, #190, #278, #151
commits: f0ec7a3
validation: Failed, concurrent arrival and legacy HUD controls. See #291.
---

# [STAB-12] Resume feature delivery against a tested integration candidate

## Problem

Features that depend on character continuity and ownership inherit unresolved failures.

## Scope & Target Functions

P3 · #279 · Codex · docs/specs/cond-1*, docs/specs/house-2*, #190, #278, #151.

## Design & Contracts

Resume the existing COND-1 slice with its owner after stabilization. Preserve separate approvals for housing and existing feature scopes. This is a readiness check, not a release authorization.

## Acceptance Criteria

Report accepted milestones separately from failed, stale and missing candidate checks. Link the safe next feature to its original issue.

## Negative & Edge-Case Checks

A failed persistence scenario blocks dependent integration. No assumed housing choices, reopened retired commands or public release.

## Validation

Review #279 evidence, existing release checks, independent verdicts and candidate hashes. Recheck any affected paths after integration.

## Branch readiness at f0ec7a3

Independently accepted milestones remain 0 of 12 under #279. The two STAB-4 sheets count once. There is no integrated candidate. Release stays blocked. The following 15 checks describe this branch only and do not replace the full release criteria.

| Evidence | Count | Checks |
| --- | ---: | --- |
| Passed locally | 7 | Windows runtime fixture, native suite, Free Mode, Story Mode, friend seat and both supported HUD delivery checks. |
| Failed | 2 | Concurrent cross-game arrival (#526) failed before the soak. Both legacy numeric HUD controls (#408) still reached the wrong guest. |
| Missing | 4 | 32-player zone, 64-player galaxy, 128-player galaxy (#290), independent acceptance |
| Stale | 2 | [Hosted CI](https://github.com/KennyG1990/kotor-unscripted/actions/runs/49047617440) at 3f4592b and [release signoff](https://github.com/KennyG1990/kotor-unscripted/issues/151) on the earlier candidate. |

Windows engine b6ea963b02 passed 4,284 native tests with 13 skips, Free 32/32, Story 24/24 and friend 9/9. The 65-file Python selection passed 1,687 checks. The skipped library check passed on a separate runtime fixture (#521). Free movement worked on the first attempt. The intermittent refusal remains unexplained (#459). Both supported HUD routes reached the right player in the presence of a numeric name (#426).

Two Ebon Hawk round trips preserved the character through reconnect. All four ship visits matched the expected passenger (#519). The three-guest relay passed all five message checks across two hosts with a bystander and a member leaving (#513). The simultaneous cross-game test (#405) failed at f0ec7a3. The K1 guest arrived, but the K2 guest received `files_mismatch_k1` and timed out. The soak and return checks could not run (#526). These local checks do not establish public connectivity or scale.

First-update alignment loss reproduced on simulated guests (#523). Its isolated prototype is outside this candidate. Lost bank replies (#460), stall returns and interrupted overflow collection (#486 and #489), and interrupted first claims (#503) still require independent recovery checks.

All 19 [COND-1](https://github.com/KennyG1990/kotor-unscripted/issues/190) checks passed. Both guests saw the combat log and overhead labels (#480). Nearby names obscured parts of the labels [in the crowded scene](https://github.com/KennyG1990/kotor-unscripted/issues/525). [HOUSE-2](https://github.com/KennyG1990/kotor-unscripted/issues/278) still needs Ken's decisions on price, collision, storage, placement and HOUSE-1. Neither feature is cleared for integration.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
