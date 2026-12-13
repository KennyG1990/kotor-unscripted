---
id: STAB-8
title: Separate useful regressions from obsolete scripts
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: tests/, tools/, tools/package.py
commits: 2fdea66
validation: Partial, see #287
---

# [STAB-8] Separate useful regressions from obsolete scripts

## Problem

Historical probes and active tests coexist. The latest review found four faults outside passing assertions.

## Scope & Target Functions

P1 · #279 · Codex · tests/, tools/, tools/package.py.

## Design & Contracts

Inventory test callers, imports, CI, board references, package contents and supported workflows. Keep reusable tests and headless harnesses. Consolidate duplicates only with equivalent outcome coverage and a recovery commit.

The package tests keep registration and license checks in test_package.py. Run test_package_outputs.py for portable folder preservation and test_package_pair.py for installer consistency and checkout matching. Server status and contention checks live in test_status_snapshot.py. Keep test_server_checkpoint.py available to its fixture consumers (#559).

The first import checks live in test_legacy_characters.py, test_legacy_ledgers.py and test_legacy_world.py. Keep test_cluster_store.py for transactions, concurrency, vaults and cross-domain integration. All four run in CI (#571).

## Acceptance Criteria

A clean checkout runs the documented checks. The player package includes the required runtime and excludes development-only probes.

## Negative & Edge-Case Checks

Reject removal of a unique failure case, indirectly imported fixture or referenced tool. Confirm launcher, friend and server packaging still works.

## Validation

Compare collection and package manifests before and after. Run tests/test_package.py and any replacement checks.

## Candidate evidence

No whole Python scripts in the inventory were exact duplicates. Two matching helper implementations now serve five existing tools. All 2,536 previously collected test IDs remain, plus a new package boundary test. The package allowlist is unchanged. A two-client restart test passed all 17 checks using the shared helper. No unique scenario was removed. A clean release package still needs integrated verification.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
