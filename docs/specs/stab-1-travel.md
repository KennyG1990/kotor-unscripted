---
id: STAB-1
title: Require the destination to accept the travelling character
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: sandbox_cluster.py, mmo_server/daemon_players.py, mmo_transit.py
commits: db96c28, d3c1a57, 55a02b3, b9122ee, 1a8c9ec, 56915fa, d586013, 86782fa, 7fe07ad, 11dd14c, afb3fb8, 36b56f2
validation: Partial, see #280
---

# [STAB-1] Require the destination to accept the travelling character

## Problem

At a12e5ea the Ebon Hawk boarding and exit menus reach _complete_player_transfer. A refused import still redirects in a coordinator fixture. Live loss has not been established.

## Scope & Target Functions

P0 · #279 · Codex · sandbox_cluster.py, mmo_server/daemon_players.py, mmo_transit.py.

## Design & Contracts

Require a fresh named export and explicit acceptance of that snapshot before redirect in authoritative mode. Preserve standalone and non-authoritative travel. Cancel failed reservations, explain refusal privately and allow retry. Do not restore chat commands.

## Acceptance Criteria

A traveller can board, chart, disembark and return with the same level, inventory and credits. No redirect or source eviction on failed handoff.

## Negative & Edge-Case Checks

Exercise missing, stale and refused records, exceptions, delayed boot, ship phase, shared port, failed redirect and successful retry. Check per traveller, including party members.

## Validation

tests/test_travel_identity.py, tests/test_combined_k1_k2_galaxy.py, tests/test_vault_import_refusal.py and dedicated transfer fixtures. Inspect a hidden Ebon Hawk round trip, reconnect and compare persisted character fields.

For #434, refuse a live or held character or connection at the destination, including during loading. Recheck both ends around save, import, ship phase and redirect. Check quest rollback and retry. Optional travel may skip a failed save but must never seed from an earlier connection or reset another player's autosave clock.

For #442, reserve both the character and the connection across areas until confirmed arrival or timeout. Check overlapping requests, party travel, rejected clicks and retry. The ramp needs the native actor ID (#444). For #443, a menu or payroll read must preserve pending progress and follow newer storage when the local profile is clean. Refuse conflicting saves through export, phase assignment, departure and recovery. A passive ship display must leave later guests active.

Apply the same read checks to the raid tracker (#447) and seven other Comlink screens (#448). Exercise a fresh process reopening the quest and earned unlock. On a weekly reward read error, retry only while the local profile remains unchanged and retain the review marker.

For #449, check five-second autosave, targeted export, and the first sync after rejoining. A newer save for the captain must survive while uncontested guests can still save. Keep automatic saves separate from manual checkpoint evidence (#450).

## Candidate evidence

The #434 coordinator checks passed on disposable hosts. In #435 a host advertising vaultArrival checks the destination roster, connection, character and active owner token inside vault_arrive. Both travel modes require a matching receipt for this operation. A roster change cancels the trip for retry. The optional path can still travel without a snapshot. Legacy hosts retain the interval between roster check and import. A join after import remains outside this guarantee.

The #435 native fixture checked waiting and active guests, unchanged live export and retry. Verify stored ownership after disconnect separately under #439. The older hidden runs below predate the new engine. Repeat Free Mode, Story Mode, friend seat and the Ebon Hawk round trip before accepting it.

The active Ebon Hawk menu path redirected after a refused import in the baseline fixture. No loss of a real player save was established. The new handoff requires a fresh named character and destination confirmation. The hidden test passed nine checks across two round trips and a client reconnect. The initial inventory comparison remains recorded in #292. Multi-client interruption and independent acceptance remain open.

Under #363, the boarding bay, ramp and Galaxy Map bind selections to the original traveller. The coordinator checks again after export, before import and after the final departure save. The engine keys its vault and expected phase by connection name. The profile follows the character name. Tests with distinct names and a stale record check the actual menu callbacks and selected transfer. The hidden run on the #366 candidate passed all nine checks across eight handoffs and a fresh client. The level 50 traveller retained 600 HP and 500 credits. This exercises the ship methods directly. It does not establish physical menu input.

Under #366, a checkpoint, autosave or handoff binds the native connection name, owner token and character bytes in one transaction. Existing vaults default to the character name. Reopening a split-name save in a separate process, rejecting ownership conflicts and preserving unrelated imports were tested on temporary stores. A split-name live client and independent recovery check remain open. Do not downgrade a database containing split bindings to a server that ignores them.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
