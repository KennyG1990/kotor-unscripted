---
id: STAB-12
title: Resume feature delivery against a tested integration candidate
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: docs/specs/cond-1*, docs/specs/house-2*, #190, #278, #151
commits: 2685811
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

## Branch readiness at 2685811

Independently accepted milestones remain 0 of 12 under #279. The two STAB-4 sheets count once. There is no integrated candidate. Release stays blocked. The following 15 checks describe this branch only and do not replace the full release criteria.

| Evidence | Count | Checks |
| --- | ---: | --- |
| Passed locally | 7 | Windows Python selection (#470) with separate library fixture, native suite (4,273 passed, 13 skipped), Free Mode (32), Story Mode (24), friend seat (9) under #466, exact HUD recipients and direct two-title batch without fallback (#426) on engine f0fe20e4c4 |
| Failed | 1 | Legacy numeric HUD targets (#408) reached the wrong guest on f0fe20e4c4 in both single and batch controls. |
| Missing | 4 | 32-player zone, 64-player galaxy, 128-player galaxy (#290), independent acceptance |
| Stale | 3 | Cross-game soak and return on engine 166be6f035, [hosted CI](https://github.com/KennyG1990/kotor-unscripted/actions/runs/49047617440) at 3f4592b and [release signoff](https://github.com/KennyG1990/kotor-unscripted/issues/151) on the earlier candidate |

Free Mode passed on this build. Two earlier failures show a busy host response on the first move. Keep #459 open until the cause is known. The separate Ebon Hawk check (#435) passed two round trips and a fresh-client reconnect on a76e0dd094 before the final bank error change. The separate native test (#439) confirmed the stored owner after disconnect and before retry. Neither check covers the multizone soak. Lost bank replies (#460) still need independent recovery checks. Check scale in a reserved environment. The designated verifier must independently replay all affected journeys on an integrated candidate.

The next combat check is the diminished and immune feedback in [COND-1](https://github.com/KennyG1990/kotor-unscripted/issues/190) using the current engine. The earlier 19 checks belong to #286. [HOUSE-2](https://github.com/KennyG1990/kotor-unscripted/issues/278) still needs Ken's decisions on price, collision, storage, placement and HOUSE-1. Neither feature is cleared for integration.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
