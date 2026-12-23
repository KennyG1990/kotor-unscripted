---
id: P2-ID
title: Attribute KotOR heartbeats and prompts to the registered Player2 game
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: kotor_player2/registration.py
commits: e26ee13, fad8f5b, bdb6f4a, b3d82a3, 3785ebf, 64469c4
validation: Partial, see #321, #324, #348, #374, #379, #382 and #394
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

Preflight uses the selected installation for health, balance, voices and the optional model prompt. All five voice operations reject missing, nil and placeholder game registrations before sending. See #379.

Installation, repair, provider selection and Re-Verify check connectivity without a model prompt. Only an explicit live test may request an AI reply through launcher verification. Label potential credit use. Require JSON boolean true for the deep check. Report a reply only when the model returned one. See #382.

A launcher reply test permits one outgoing model request with at most 200 requested output tokens. Do not retry a malformed reply, switch models on failure or replay a click against newer settings. An already sent request may still cost credits. A delayed reply or status poll cannot replace a newer check. See #394 and `tests/test_launcher_prompt_consent.py`.

The companion startup check counts as the first minute. Companions in the same session share one Player2 request per registration and report a failure only once to their shared outage tracker. A cancelled worker permits a retry. A queued worker whose provider or registration changed must never send to the new destination using the old slot. Discard late results and keep provider recovery separate. See #374.

The original solo Chat row stays offline. Only the labelled Player2 option can start a model call. Apply the shared daily budget, refuse when no slot is available, cap output at 100 tokens and allow one attempt. Never reopen an abandoned conversation when an answer arrives.

## Negative & Edge-Case Checks

Exercise old profiles, invalid registration, absent guest, pending heartbeat, changed provider, shutdown, limited budget and malformed dialogue. Keep credentials, registration values and transcripts out of public evidence.

## Validation

Run tests/test_player2_attribution.py plus companion, company, outage, package, sandbox and launcher checks. Include startup failure, a second companion resuming after recovery, and a provider switch during a queued check. Compare one real local health response with intercepted requests using the registered ID. Do not bill a model. A response from health alone cannot verify playtime or prompt credit. Revert scoped changes on regression. Independent verification remains pending.
