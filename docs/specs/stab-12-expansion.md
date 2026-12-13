---
id: STAB-12
title: Resume feature delivery against a tested integration candidate
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: docs/specs/cond-1*, docs/specs/house-2*, #190, #278, #151
commits: b5c7f5e
validation: Partial, candidate review only. See #291.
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

## Branch readiness at b5c7f5e

Independently accepted milestones remain 0 of 12 under #279. The two STAB-4 sheets count once. There is no integrated candidate. Release stays blocked. The following 15 checks describe this branch only and do not replace the full release criteria.

| Evidence | Count | Checks |
| --- | ---: | --- |
| Passed locally | 7 | Windows Python selection with separate fixture (#429), Windows native suite with 13 skips, Free Mode, Story Mode, friend seat, corrected HUD recipient (#426), two-client cross-game soak and return (#405) |
| Failed | 1 | Direct legacy HUD commands still address a conflicting numeric name (#408). Old hosts can only guard conflicts visible in their roster. |
| Missing | 5 | Direct two-title batch without fallback (#426), 32-player zone, 64-player galaxy, 128-player galaxy (#290), independently controlled acceptance |
| Stale | 2 | [Hosted CI](https://github.com/KennyG1990/kotor-unscripted/actions/runs/49047617440) on 3f4592b and [release signoff](https://github.com/KennyG1990/kotor-unscripted/issues/151) on the earlier release candidate |

Codex owns the direct batch replay on a quiet machine. Scale checks need reserved capacity. The designated verifier must repeat the affected journeys and release checks on the integrated build, including ship travel, save recovery, settlement and launcher behavior. Keep failed and stopped attempts.

The next combat check is the diminished and immune feedback in [COND-1](https://github.com/KennyG1990/kotor-unscripted/issues/190) using the current engine. The earlier 19 checks belong to #286. [HOUSE-2](https://github.com/KennyG1990/kotor-unscripted/issues/278) still needs Ken's decisions on price, collision, storage, placement and HOUSE-1. Neither feature is cleared for integration.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
