---
id: P2-ID
title: Attribute KotOR heartbeats and prompts to the registered Player2 game
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: kotor_player2/registration.py
commits: e26ee13, fad8f5b
validation: Partial, see #321 and #324
---

# [P2-ID] Attribute KotOR heartbeats and prompts to the registered Player2 game

## Problem

The source server could send the placeholder ID even when the lab profile held the correct registration. Old companion settings could override an installed game.

## Scope & Target Functions

Full v1 under #279. Ken supplied the KotOR registration. Cover registration, companion, server, preflight and packaging. See #324 for balance and optional solo dialogue. Keep the registration outside source control.

## Design & Contracts

Read the package registration first and the legacy lab profile second. A build can supply an explicit validated ID. The companion uses the effective ID in memory. Preserve saved identity on unrelated settings writes. Use the [local API contract](https://github.com/KennyG1990/kotor-unscripted/wiki/Player2-API) for request headers, discovery and timing.

## Acceptance Criteria

The companion and server send the same game header on health and prompt requests. Active Player2 server guests share one nonblocking heartbeat per minute. Keep other providers isolated and the regular offline dialogue free of model calls.

The original solo Chat row stays offline. Only the labelled Player2 option can start a model call. Apply the shared daily budget, refuse when no slot is available, cap output at 100 tokens and allow one attempt. Never reopen an abandoned conversation when an answer arrives.

## Negative & Edge-Case Checks

Exercise old profiles, invalid registration, absent guest, pending heartbeat, changed provider, shutdown, limited budget and malformed dialogue. Keep credentials, registration values and transcripts out of public evidence.

## Validation

Run tests/test_player2_attribution.py plus companion, package, sandbox and launcher checks. Compare one real local health response with intercepted requests using the registered ID. Do not bill a model. A response from health alone cannot verify playtime or prompt credit. Revert scoped changes on regression. Independent verification remains pending.
