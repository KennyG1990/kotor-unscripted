---
id: STAB-11
title: Measure real server endurance at declared player counts
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: tools/mmo_scale32_soak.py, tools/mmo_fullscale_load_benchmark.py
commits: 023216c, e5246ca
validation: Partial, bounded diagnostic only. See #329.
---

# [STAB-11] Measure real server endurance at declared player counts

## Problem

SCALE-1 measured 20 live guests. A prior benchmark reported overall success with resource stops.

## Scope & Target Functions

P2 · #279 · Codex · tools/mmo_scale32_soak.py, tools/mmo_fullscale_load_benchmark.py.

## Design & Contracts

Extend #150 and SCALE-1 evidence. Distinguish connection-only tests from active play. Reserve resources separately. Never override resource stops.

## Acceptance Criteria

Report actual simultaneous 32-player zone and 64 then 128 galaxy outcomes separately with actions, latency, stalled shards and persistent return checks.

## Negative & Edge-Case Checks

A resource stop makes unfinished scenarios partial. Inject a slow shard and account for all processes after disconnect or cancellation.

## Validation

Isolated headless loopback runs only under approved hardware limits. Record digests, duration, headroom and zero orphan processes.

## Diagnostic evidence

The December 8 report is preserved. Its combined success flag is invalid. Two resource stops and missing guest observations make the replay partial. New reports require a fresh output path and record exact guest sessions, advancing shard ticks, resource stops and teardown. A successful small run covers only its sampled interval and requested client count.

At 023216c two hidden guests stayed connected for eight seconds across nine observations. See #329 for the report digest, regression checks and limitations. No 32, 64 or 128 player result is established. The full active-play and persistent return checks still require a separately reserved environment.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
