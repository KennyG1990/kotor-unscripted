---
id: STAB-7
title: Verify diminishing returns by measuring movement and real effects
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: Done
labels: spec-sheet, repo:kotor-unscripted
source_ref: engine/src/libs/game/object/creature.cpp, engine/src/libs/game/object.cpp, tools/cond1_cc_diminishing_hidden_check.py, tools/smoke_reone.py, tools/smoke_movement.py
commits: 480badc, 5524084, 690de68
validation: Verified (see #286, #190, #459, and validation/2026-12-23-stab-7-free-mode-busy-move.json)
---

# [STAB-7] Verify diminishing returns by measuring movement and real effects

## Problem

The local #190 slice 2 draft uses the last hostile actor, groups linked effects together and checks root immunity by level. At base speed Slowed 3 still stops movement.

## Scope & Target Functions

P1 · #279 · Codex · engine/src/libs/game/object/creature.cpp, engine/src/libs/game/object.cpp, tools/cond1_cc_diminishing_hidden_check.py.

## Design & Contracts

Coordinate with #190 before touching its draft. Keep independent categories, attribute the real source, preserve unrelated linked effects and reconcile the level-three rule with actual movement.

## Acceptance Criteria

Measure position and duration in real combat with alternating attackers. Full, half and immune reset 18 seconds after a landed effect. Both clients see accurate feedback.

## Negative & Edge-Case Checks

Repeat roots before expiry, use mixed links and resisted hits, verify ordinary enemies, story, free and friend play. Record any gameplay rule conflict as an open question.

## Validation

Engine tests, two hidden clients with inspected frame and distance measurements, free/story smoke and friend-seat checks on the same digest.

## Candidate evidence

Windows build f534486d29 at 480badc passed 4,267 engine tests with 13 skipped. The original draft failed 5 of 15 hidden checks. Two additional tests exposed combined slows and a repeated child sharing a timer. Both now pass. One application uses one tier per category. Refused control leaves retain unrelated linked effects.

The hidden two-player check passed 19 of 19. Alternating Critical Strikes landed for 6 and 3 seconds. The second expired first. An overlapping root stopped the walker at 0 m, which recovered to 2.03 m and walked the full 2.83 m during immunity. The captured first-client view shows diminished and immune combat lines. Both clients reported the correct target.

The level table in #190 still allows level 3 to stop a walker without bonuses. Only level 4 and Entangle spend root tiers. A refused root applies no lower slow. The real-time reset check samples after 18 seconds. Engine tests cover the counter and reset.

Story passed 24/24 and friend seat 9/9. Regarding the intermittent Free Mode first-movement timeout (#459): disassembly of retail `end_m01aa_s.rim` (`k_pend_time01.ncs` -> `k_pend_trask_d.ncs`) plus live two-client headless reproduction on engine `368dfa1ad65d31e244d6271b536c08bd8270c576a4099f59396c8fa9afa7116c` established the exact root cause. Twenty seconds (600 ticks at 30 Hz) after `end_trask01` entry 73 finishes (`T_73`), `k_pend_trask_d` executes `NoClicksFor(0.5f)` at `T0 = T_73 + 600` (creating a 15-tick `[T0, T0 + 15)` block where `areClicksBlocked() == true` and `validateCoopCommand` returns `CommandReject::Busy` with `busySource = "clicks"`) and schedules `end_trask01` entry 45 0.1 s (3 ticks) later at `T0 + 3` (`busySource = "conversation"`), ending at `T0 + 4` under auto-skip (observed at exact `T_73 + 604` ticks in 27 of 30 audited historical local runs, with 3 earlier November pause-era runs at `+1767..+1787`, and at exact `T_73 + 604` in live Probes A/B/C). This produces a 15-tick `Busy` window `tutorial_end_minus_receipt_ticks in [-10, +4]`, explaining both pre-dialog (`+2` ticks, `busy_source="clicks"`, matching Codex's `f534486d29` failure) and post-dialog `in_game` (`-3` ticks, `conversation=null`, `busy_source="clicks"`, matching Codex's `a76e0dd094` failure at `-10`), while post-expiry controls move cleanly (`-31` ticks, `1.17 m`). Because blocking player movement during `NoClicksFor` is intentional retail-script protection (`coopcontrol_policy.cpp:122-127`), no C++ engine change was made; `tools/smoke_reone.py` now narrows its single tutorial retry strictly to Free Mode `end_m01aa` when `lastBusyMove.source` is `"clicks"` or `"conversation"` (tested in `tests/test_smoke_movement.py`). Five consecutive Free Mode smoke runs (32/32 each), Story Mode (24/24), and Friend Seat (9/9) all pass with zero orphan processes (`validation/2026-12-23-stab-7-free-mode-busy-move.json`). Local checks do not establish physical controls, internet play or protected release acceptance.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
