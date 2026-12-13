---
id: STAB-12
title: Resume feature delivery against a tested integration candidate
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: docs/specs/cond-1*, docs/specs/house-2*, #190, #278, #151
commits: 3295054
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

## Branch readiness at 3295054

Independently accepted milestones remain 0 of 12 under #279. The five STAB-4 sheets and six STAB-6 sheets count as one milestone per family. There is no integrated candidate. Release stays blocked. The following 15 checks describe this branch only and do not replace the full release criteria.

| Evidence | Count | Checks |
| --- | ---: | --- |
| Passed locally | 0 | The Python tests below cover individual fixes. The updated engine still needs a build. |
| Failed | 2 | Unresolved failures on the previous build include concurrent arrival before the soak (#526) and numeric HUD targeting through both legacy controls (#408). |
| Missing | 4 | 32-player zone, 64-player galaxy, 128-player galaxy (#290), independent acceptance |
| Stale | 9 | Windows runtime fixture, native suite, Free Mode, Story Mode, friend seat, two supported HUD delivery checks, [hosted CI](https://github.com/KennyG1990/kotor-unscripted/actions/runs/49047617440) and [release signoff](https://github.com/KennyG1990/kotor-unscripted/issues/151). |

The [earlier results](https://github.com/KennyG1990/kotor-unscripted/blob/b4dea19/docs/specs/stab-12-expansion.md) apply to f0ec7a3 and engine b6ea963b02. Repeat the two Ebon Hawk round trips, reconnect, party relay and both HUD controls after the new native alignment command builds (#524). Investigate the concurrent K2 refusal separately from the successful single-player trip. The intermittent movement refusal remains unexplained (#459).

The local Windows CI selection on ca78d37 passed 2,027 tests with one unstaged engine skip (#567). The latest hosted run covers 3f4592b. On 3295054 the refueling change passed 330 coupled checks and all 18 refueling tests after extending the outage check. Cold retries covered legacy conversion (#560, #562, #565), conflicting crafting saves (#567) and a failed automatic fuel charge (#568). These results use synthetic data. Independent checks remain open.

The controller now preserves saved alignment in simulated arrivals (#523). Local tests also cover a blocked first checkpoint and a delayed second opener (#530). Lost bank replies (#460), stall returns and interrupted overflow collection (#486 and #489), and interrupted first claims (#503) still require independent recovery checks.

On the earlier engine all 19 [COND-1](https://github.com/KennyG1990/kotor-unscripted/issues/190) checks passed. Both guests saw the combat log and overhead labels (#480). Nearby names obscured parts of the labels [in the crowded scene](https://github.com/KennyG1990/kotor-unscripted/issues/525). [HOUSE-2](https://github.com/KennyG1990/kotor-unscripted/issues/278) still needs Ken's decisions on price, collision, storage, placement and HOUSE-1. Neither feature is cleared for integration.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
