---
id: STAB-12
title: Resume feature delivery against a tested integration candidate
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: docs/specs/cond-1*, docs/specs/house-2*, #190, #278, #151
commits: 1b7d8e9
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

## Branch readiness at 1b7d8e9

Independently accepted milestones remain 0 of 12 under #279. The two STAB-4 sheets count once. There is no integrated candidate. Release stays blocked. The following 15 checks describe this branch only and do not replace the full release criteria.

| Evidence | Count | Checks |
| --- | ---: | --- |
| Passed locally | 0 | The Windows selection (#515) passed 1,633 checks. Its separate runtime fixture is still pending for this engine. |
| Failed | 1 | Legacy numeric HUD targets (#408) reached the wrong guest in both controls on f0fe20e4c4. No routing fix since that run. |
| Missing | 4 | 32-player zone, 64-player galaxy, 128-player galaxy (#290), independent acceptance |
| Stale | 10 | Windows package fixture, native suite, Free Mode, Story Mode, friend seat and both supported HUD checks on f0fe20e4c4. Cross-game soak on 166be6f035, [hosted CI](https://github.com/KennyG1990/kotor-unscripted/actions/runs/49047617440) at 3f4592b and [release signoff](https://github.com/KennyG1990/kotor-unscripted/issues/151) on the earlier candidate. |

The previous engine passed 4,273 native tests with 13 skips, Free 32/32, Story 24/24, friend 9/9 and both exact HUD checks. Rebuild with #480, #481 and #508 under the memory reserve before replay. Both historical busy responses occurred near a tutorial conversation ending. That timing alone cannot identify the rejection branch (#459). The separate Ebon Hawk check (#435) passed two round trips and a fresh-client reconnect on a76e0dd094 before the final bank error change. The separate native test (#439) confirmed the stored owner after disconnect and before retry. Neither check covers the multizone soak. Stall returns and interrupted overflow collection (#486 and #489) have local database and simulated host evidence only. First-claim interruption (#503) preserved a private 85 XP review copy and prevented a repeat grant with a simulated host. Party identity, restoration and chat (#497, #498, #505 and #508) have simulated host coverage. The #513 diagnostic requires five messages on two hosts with three guests. Native delivery remains unconfirmed. Lost bank replies (#460) still need independent recovery checks. Check scale in a reserved environment. The designated verifier must independently replay all affected journeys on an integrated candidate.

All 19 [COND-1](https://github.com/KennyG1990/kotor-unscripted/issues/190) checks passed on f0fe20e4c4. The captured guest view showed both log lines and no overhead labels. Check both screens again for [#480](https://github.com/KennyG1990/kotor-unscripted/issues/480). [HOUSE-2](https://github.com/KennyG1990/kotor-unscripted/issues/278) still needs Ken's decisions on price, collision, storage, placement and HOUSE-1. Neither feature is cleared for integration.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
