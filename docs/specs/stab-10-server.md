---
id: STAB-10
title: Isolate server responsibilities behind small interfaces
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: mmo_server/daemon.py, sandbox_cluster.py
commits: db96c28, c3905aa, c2d3017, 1d7b595, a7d3887, 4b8be49, 20d9e3b, a3dde8d, 0021694, d7de592, e0a2e7c, 11e15c4, 45815c9, 8178f54, bd20e0c, 83189d3, f0ec7a3, f7b572e, bdbc359
validation: Partial, see #289
---

# [STAB-10] Isolate server responsibilities behind small interfaces

## Problem

The daemon exposes 241 methods across 27 classes. Shared state makes changes hard to isolate.

## Scope & Target Functions

P2 · #279 · Codex · mmo_server/daemon.py, sandbox_cluster.py.

## Design & Contracts

Give each extracted responsibility an explicit input, result and owner. Keep the public daemon and coordinator interfaces stable.

The launcher, client and server read LOAD-1 events through sandbox_cluster.read_load_telemetry. The reader in load_telemetry.py owns paging and startup status. Ignore unfinished lines, preserve fatal errors despite bad counters and clear the failure on a fresh log. See #533 and tests/test_load_telemetry.py.

Only the coordinator publishes galaxy status. Managed area startup must leave it intact, including during a raid (#556). Both server modes use mmo_server/status_file.py to publish server-status.json (#555). Readers can keep the last complete snapshot until replacement succeeds. On Windows the launcher, diagnostics and publishers coordinate per path for up to 50 ms. A busy status file delays background refresh until the next interval. Explicit writes still raise. Report unavailable reads as empty and leave missing storage alone. This diagnostic file is separate from the character store.

## Acceptance Criteria

A transfer can be tested without constructing a full galaxy. All remaining server and travel callers work.

The coordinator owns the status cache. The NPC list in mmo_server/npc_status.py combines nearby creatures, legends, bosses, camps and patrols by ID. Exclude player characters from every source and copy positions before returning them (#535).

Server status may display a connected client before a character loads. Reading the roster must never enroll a character or update progression. During play, record the effective level when processing an active guest. A payroll refresh must retain that level and use the latest escrow balance. Withhold HUD and payroll selection for ambiguous character names.

## Negative & Edge-Case Checks

Delayed callbacks, shutdown, failed remote calls and interleaved requests must preserve unrelated sessions. Compare all area rosters before provisioning. Hold ambiguous characters, retain unrelated saves and require a complete game update before confirming arrival. Reconcile held progress against the saved version and owner before payroll, eviction or idle shutdown.

## Validation

Run transfer, cluster store, sandbox server and multizone suites before and after each extraction.

## Candidate evidence

Character handoff and operator checkpoints now live in mmo_server/handoff.py and mmo_server/checkpoint.py. The coordinator retains orchestration. See #280 for travel and #284 for checkpoint rejection and recovery. Transit now owns destination startup, waiting sessions and arrival expiry. An in-flight arrival defers both a rolling restart and destination hibernation. The coupled run at c2d3017 passed 128 checks. The daemon still owns other operations.

The first hidden run failed when a player tried to leave via retired chat. Use the ship vault, Comlink Hub, Party, Jobs & Factions, View Strike Party and Leave Strike Party. The new three-client check at 1d7b595 passed all 12 scenarios including separate destinations and the live split. See #317 and #322 for the rerun with model calls explicitly blocked.

Destination selection (#369) counts occupied seats and incoming travellers during startup, deferral, redirection and arrival. The coordinator reserves a seat while choosing the instance. The server checks the destination roster again before importing the character and before redirecting. A different connection with the same character name cannot take over an expected arrival. Concurrency and full-shard checks use simulated hosts. The hidden run covered one real guest over eight transfers and a fresh client. A native join after the final check can still race the redirect.

The cluster and standalone writers share detached profile reads in mmo_server/roster.py (#397, #404). Check status, health, ordinary game ticks, payroll and save/reopen in tests/test_server_checkpoint.py (#406). HUD delivery now lives in mmo_server/hud_delivery.py (#413). A partial batch receipt leaves the whole affected chunk eligible for retry. Check tests/test_hud_delivery.py for lost updates, legacy hosts, packet limits and returning to a previous objective. Two hidden clients confirmed that legacy ID targets can reach a different player with a numeric name (#408).

On hosts advertising hudClientIds (#426), both single and batch HUD commands address welcomed connection IDs exclusively. Two hidden clients on 166be6f035 confirmed the original misdelivery and correct recipients through the new sender, including rejection of missing and malformed targets. The first two-title check stopped on low memory. On a76e0dd094 the legacy controls again reached the wrong guest. The original sender test passed with connection IDs, and one direct batch produced two distinct titles with exactly one update per client and no fallback. Invalid IDs left both counters unchanged. Older hosts use the last roster to avoid observed name collisions and cannot guarantee identity during a roster change.

Party chat (#495) must check membership without changing either character. Exercise both ends in tests/test_comlink_party.py, including an unsaved departure, another area's save, an unavailable record and the next checkpoint. The active group has priority. Without one, conflicting progress or a missing saved profile prevents relay. New parties (#497) reserve a number and save the founder together before posting invitations or changing native membership. All areas share the sequence, including after a restart. Skip saved numbers and never recycle a disbanded number. Pause creation at 10,000 to keep raid groups separate. See tests/test_party_identity.py for two areas, overlapping requests and failed writes. For older saves (#505), conflicting leaders or more than four members pause the affected number. Keep each character on a separate ship and withhold group relay. Preserve the records. Stop all areas and compare memberships before an operator reconciles the group and restarts the world. A leader can leave once everyone is in the same area. Recheck saved membership and commit every affected profile together before changing the live roster. See tests/test_party_restore.py.

For party and Ops chat (#498), match a sender ID to a connected character. Treat titles as display text. Resolve membership by character, then address the exact connection checked against the current host roster. Skip ambiguous or changed guests and targets the command cannot represent. See tests/test_group_chat.py. For #508 a sandbox host advertises partyChatIds in its poll. Record the guest, area visit and native party with each Team message. Compare the original group with current membership. Both hosts must support the same path. On updated hosts the receiving area checks its own client, guest, visit and party before forwarding. A failed or missing reply must never cause a second attempt. See engine/test/game/coopnet.cpp. Native build and hidden replay are required. Run tools/party_relay_hidden_check.py (#513) on an isolated matching build after the engine suite, Free, Story and friend checks. Check both directions, an unrelated guest, departure and two global controls. On f0ec7a3 with b6ea963b02, all five messages reached the expected recipients exactly once in two host histories and three local guest views. The fixture created the party through the server handler.

Confirm each committed party change with the native host (#517). Send the effective strike or raid group to the current guest and visit. Only cache the returned identity and group after an exact receipt. Retry membership after a lost reply without repeating a transition that ends hostility. Never clear a replacement on eviction. On older hosts, withhold updates on a conflicting numeric name or changed session. The legacy check cannot prevent a connection change between roster read and command. See tests/test_party_delivery.py and engine/test/game/coopnet.cpp.

For Ebon Hawk passengers (#519), confirm the current connection, guest and visit when assigning the ship. Cache the phase only after a matching receipt. An expected arrival can also change a live passenger, so invalidate the old receipt first. After a refusal, compute the current assignment again on the next game update. Never replay an old ejection against a replacement. Check tests/test_ship_delivery.py, the native phase test and the isolated Ebon Hawk journey. On b6ea963b02, four ship visits matched the native assignment. Both round trips and a new client reconnect passed all nine travel checks (#519).

The admission module (#407) separates connected clients from guests eligible for gameplay. Simulated hosts cover duplicate names, explicit vault ownership, partial area reports, stale saves, disconnect and return in tests/test_vault_names.py. Legacy unbound saves keep their previous compatibility rules. Native multizone recovery and independent verification remain open.

Explicit shutdown (#419) keeps held active or dirty progress in separate local files under the original world's held-progress folder. Nothing replays automatically. Review the copies alongside the current save before deciding how to reconcile them. The CLI reports exit 3 for a separate copy, 4 for unconfirmed preservation and 5 for a crash with unconfirmed preservation. An ordinary crash remains exit 1. The extra wait for a tick and recovery writer is limited to two seconds. Forced termination and failed storage can still lose progress. See tests/test_held_recovery.py and #420.

With all hosts stopped, run `python tools/compare_held_progress.py "STATE_DIRECTORY"` (#420). For redirected launcher storage add `--install "INSTALL_DIRECTORY"`. Use `--names` only for a private local review. Each copy lists a record ID, capture time, changed field count, current and paused level and bank credits. A missing number is unknown. A matching base revision only identifies the starting point. The tool refuses mixed worlds, ambiguous names, unfinished writes and live markers. It never applies a copy. Do not remove journal files to bypass a refusal.

Continuing guests with a bound vault (#425) now checkpoint a changed effective level with the native character before other gameplay writes. An incomplete roster, an export mismatch or a newer conflicting save pauses that player. Retry while connected. A failed export cannot guarantee recovery after departure. See tests/test_level_checkpoint.py for stop, disconnect, concurrent writes and retry.

The hidden benchmark requires a fresh world observation after menu dismissal (#400). The simultaneous cross-game test (#405) failed at f0ec7a3. The K1 guest arrived, but the K2 guest received `files_mismatch_k1` and timed out. The soak and return checks could not run (#526). Independent replay remains open.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
