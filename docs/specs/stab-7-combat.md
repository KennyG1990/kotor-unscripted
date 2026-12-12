---
id: STAB-7
title: Verify diminishing returns by measuring movement and real effects
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: engine/src/libs/game/object/creature.cpp, engine/src/libs/game/object.cpp, tools/cond1_cc_diminishing_hidden_check.py
commits: 480badc
validation: Partial, see #286 and #190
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

Repeat roots before expiry, use mixed links and resisted hits, verify ordinary enemies, story, free and friend play. Record any gameplay rule conflict for Ken.

## Validation

Engine tests, two hidden clients with inspected frame and distance measurements, free/story smoke and friend-seat checks on the same digest.

## Candidate evidence

Windows build f534486d29 at 480badc passed 4,267 engine tests with 13 skipped. The original draft failed 5 of 15 hidden checks. Two additional tests exposed combined slows and a repeated child sharing a timer. Both now pass. One application uses one tier per category. Refused control leaves retain unrelated linked effects.

The hidden two-player check passed 19 of 19. Alternating Critical Strikes landed for 6 and 3 seconds. The second expired first. An overlapping root stopped the walker at 0 m, which recovered to 2.03 m and walked the full 2.83 m during immunity. The captured first-client view shows diminished and immune combat lines. Both clients reported the correct target.

The level table in #190 still allows level 3 to stop a walker without bonuses. Only level 4 and Entangle spend root tiers. A refused root applies no lower slow. The real-time reset check samples after 18 seconds. Engine tests cover the counter and reset.

Story passed 24/24 and friend seat 9/9. Free Mode timed out during guest movement on the first run, then passed 32/32 twice unchanged. The timeout remains unexplained. Local checks do not establish physical controls, internet play or protected release acceptance.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
