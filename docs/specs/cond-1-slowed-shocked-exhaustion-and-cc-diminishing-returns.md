---
id: COND-1
title: SW5e Conditions on KotOR Effects (Slowed Levels, Shocked, Exhaustion) and General Crowd-Control Diminishing Returns
repo: kotor-unscripted
milestone: v0.9.0-physics-combat
status: In Progress
labels: enhancement, combat, d20, pvp, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{include/reone/game/{effect/{movementspeeddecrease.h,frightened.h,stunned.h,paralyze.h,knockdown.h,entangle.h,blind.h,sleep.h,poison.h},d20/tacticalabilities.h,object/creature.h},src/libs/game/{d20/tacticalabilities.cpp,onhit.cpp,attack.cpp,object/creature.cpp}}; SW5e (sw5e.com), Player's Handbook: Conditions (Shocked, Slowed, Exhaustion) and the standard condition list, as inspiration
commits: 885d70f, 480badc
validation: Partial, see #286 and #190
---

# [COND-1] SW5e Conditions on KotOR Effects and General Crowd-Control Diminishing Returns

> **Approved by Ken, 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): greenlit as drafted. Each "Flag for Ken" and Open Decision below is settled as listed in #182's ruling comment: the drafted or recommended option, or SW5e's rule as written where none was drafted.

## Problem

SW5e's condition list mostly matches effects KotOR already has. It adds three that KotOR lacks: **slowed** (four stacking levels), **shocked** (no reactions, and a limit on actions) and **exhaustion** (six stacking levels). The SW5e-inspired specs and the enemies group (creature upgrades, hazards) need them. Separately, crowd control has no general diminishing returns. Only boss taunts have it, so PvP (CONQUEST-3) and bosses can be stun-locked. SW5e avoids stun-locks by letting the target save again every turn, but KotOR effects run for a fixed time.

## Reconciliation

SW5E-14 verdict: **PARTIAL**. Already in the engine, reused as the carriers:

- Effect types: `FrightenedEffect`, `StunnedEffect`, `ParalyzeEffect`, `KnockdownEffect` (prone), `EntangleEffect`, `BlindEffect`, `SleepEffect`, `PoisonEffect`, `ConfusedEffect`, `HorrifiedEffect` and `MovementSpeedDecreaseEffect` (all in `include/reone/game/effect/`). `stateScriptRow` handles Confused, Frightened and PsychicStatic. `Creature::isDebilitated()` = `_combatState.debilitated || Stunned`.
- Existing slows: on-hit Slow halves movement (`onhit.cpp`). COMBAT-1 Suppressing Fire applies -50% movement and -3 attack for 6 s.
- Diminishing returns: `Creature::applyTaunt` with `_bossTauntCount` and `computeBossTauntDuration` (4 s, then 2 s, then 0, inside the 18 s `kBossTauntWindowSec`). CONQUEST-3 has none.

Missing: slowed levels, Shocked, Exhaustion, the SW5e-to-effect translation table, a repeat save for SW5e-derived conditions, and diminishing returns for every crowd-control kind.

## Scope & Target Functions

- `creature.h/.cpp`: `slowedLevel()`, `exhaustionLevel()`, `isShocked()`. One managed `MovementSpeedDecreaseEffect`, recomputed when the slowed level changes. `_bossTauntCount` is generalised into a per-category counter map, reset in `updateTacticalAbilityTimers` as today.
- `d20/tacticalabilities.cpp`: `computeBossTauntDuration` becomes a case of `ccDuration(category, recentCount, isBoss, isPvp)`. Suppressing Fire's slow becomes 1 slowed level.
- `onhit.cpp`: `OnHitKind::Slow` applies 1 slowed level.
- `attack.cpp` / save paths: the condition edge riders are registered through COMBAT-2's `edgeFor`.
- COMBAT-2 supplies the reaction limiter (Shocked blocks it), the rest signal (Exhaustion recovery) and the save mapping.

## Design & Contracts

**Translation table (SW5e → KotOR carrier).** Blinded → `BlindEffect`. Frightened → `FrightenedEffect`. Paralyzed → `ParalyzeEffect`. Stunned → `StunnedEffect`. Prone → `KnockdownEffect`. Poisoned → `PoisonEffect`. Unconscious → `SleepEffect`. Restrained → `EntangleEffect` plus 4 slowed levels. Charmed has no KotOR carrier. SW5e features that resist or end "charmed or frightened" apply to Frightened, Horrified and Confused (KotOR's Will-save mind effects). This is a conversion. SW5e's advantage and disadvantage riders (Frightened: disadvantage on attacks while the source is in sight; Restrained and Prone: advantage for attackers; Blinded: disadvantage) attach **only** to conditions from SW5e-derived sources, meaning rows in COMBAT-2's registry. Vanilla effects keep vanilla behaviour.

**Slowed (SW5e's levels).** Level 1: speed -15 ft. Level 2: -25 ft. Level 3: -30 ft. Level 4: speed 0 and no speed bonuses. Levels from different sources add, up to 4. KotOR speeds are rates, not feet, so the reduction is taken as a share of SW5e's 30 ft base: 0.5, 0.833 and 1.0 of base speed, subtracted after speed bonuses. Level 4 roots, ignoring bonuses. Example: a creature at +50% (45 ft equivalent) at level 1 moves at 30/45 of its boosted speed. Each source keeps its own duration. When one ends, the level drops by that source's amount. Suppressing Fire and on-hit Slow both become 1 slowed level, which is the same -50% at base speed. **Flag for Ken:** they now add together as levels instead of applying separately.

**Shocked (current SW5e Player's Handbook).** The creature cannot take reactions (`tryConsumeReaction` returns false). It can take an action or a bonus action in a turn, but not both. KotOR has no bonus actions, so in the conversion the instant rows (COMBAT-1/FORCE-1 style, which fill that role) cost a Shocked creature its next attack round. The older SW5e condition list instead halves speed and blocks reactions. This spec follows the current Player's Handbook. No vanilla power applies Shocked. Sources come from the specs that name it.

**Exhaustion (current SW5e Player's Handbook).** There are six cumulative levels:

1. Disadvantage on ability checks. These become skill checks the engine rolls with a d20. That those rolls exist is unverified.
2. 1 slowed level.
3. Disadvantage on attacks and saves.
4. Maximum HP halved. Max HP is derived in `Creature::derivePermanentMaxHitPoints`, which has no temporary modifier today. This spec adds one there.
5. 4 slowed levels.
6. Death.

A long rest (COMBAT-2) removes 1 level, as in SW5e. **Flag for Ken:** level 6 could be death, or a drop to 0 HP into REVIVE-1's downed state in co-op and the Persistent Galaxy. Exhaustion sources come from other groups: enemy diseases and hazards, and COMBAT-6's Scout improvement, which removes a level.

**Repeat saves.** SW5e-derived conditions whose source says "repeat the save at the end of each turn" get that save every 3 s round, at the source's DC (COMBAT-2 formula).

**Crowd-control diminishing returns.** Categories: Stun (Stunned, Paralyzed, Sleep), Knockdown, Fear (Frightened, Horrified, Confused), Root (slowed level 4, Entangle) and Taunt (existing). The curve is COMBAT-1's taunt curve, generalised: full duration, then half, then immune for the rest of an 18 s window per category per target. This is not an SW5e rule. It replaces SW5e's repeat save where KotOR durations are fixed. It applies to player-versus-player (CONQUEST-3) everywhere, and to `isBossLike` targets in the Persistent Galaxy. Story-mode bosses keep vanilla behaviour unless Ken says otherwise. Vanilla powers count toward it too. The floating text "Diminished" or "Immune" and the host combat log show it.

**Network and UI.** The host decides every condition. Guests see the existing effects, plus floating text such as "Slowed 2", "Shocked" or "Exhausted 3". There are no new HUD widgets or hotkeys. The companion is not steered: the game AI handles its conditions.

## Progress

- **Slice 1: slowed levels and Shocked (VERIFIED, 885d70f).**
  - **Slowed:** each source is a `MovementSpeedDecreaseEffect` carrying 1-4 levels, with its own duration.
    - `Creature::slowedLevel()` adds them, up to 4.
    - The speed factor takes SW5e's flat cut (0.5, 0.833 or 1.0 of base) off the boosted speed. A vanilla percentage
      slow then scales what is left, so a vanilla 50% slow plus level 1 gives a quarter speed rather than a stop.
    - Level 4 roots: `Area::moveCreature` refuses a factor of 0.
    - On-hit Slow and Suppressing Fire are 1 level each.
  - **Shocked:** a timed host-side condition.
    - `reactionReady()` is false while it lasts.
    - An instant ability (`executeCustomAbility` succeeding) sets an attack-round debt. The next round's
      `addPhysicalAttacks` plays it as one forced miss with no damage and no procs.
    - The debt ends with the condition.
  - **Applying them:** plot-flagged and dead creatures take neither.
    - `coopsandbox condition <who|id> <slowed|shocked> <levels|-> <seconds>` applies them.
    - `npc_status` reports `slowedLevel`, `shocked` and `speedFactor`.
    - `aoe_resolve` takes `shocked[:sec]` (or the seconds as the trailing argument, like push) and
      `slowed:<levels>[:sec]`. RAID-3 telegraphs send a shocked action's seconds.
    - The combat log says "<name> is slowed (n)" and "<name> is shocked".
  - **Evidence:**
    - 5 engine tests in `test/game/c08effects.cpp`.
    - Hidden check `tools/cond1_slowed_shocked_hidden_check.py`
      (`validation/2026-12-11-cond1-slowed-shocked-hidden.json`, 9/9):
      - A thug walking 2.5 s covered 3.5 m unslowed, 1.82 m at level 1 and 0 m at level 4. It was back at level 1
        when the 3-level source ran out.
      - `aoe_resolve ... shocked 5` refused the player's reaction for 5 s.
      - `slowed:2:4` gave the player 2 levels for 4 s.
    - Friend-seat 9/9, smoke free 32/32, story 24/24.
- **Slice 2 candidate, 480badc.** See [STAB-7](stab-7-combat.md) and #286 for the checked build, failures and movement measurements.
  - The host checks the effect creator and applies the per-target curve to each accepted category.
  - Linked effects retain their other children when control expires or is refused.
  - Both clients reported diminished and immune effects. The capture shows the combat log. Floating text still needs visual verification.
- **Next** are exhaustion and repeat saves. Independent acceptance remains pending.

## Acceptance Criteria

- Slowed levels stack to 4, root at 4, and drop as each source expires. A boosted creature is slowed by SW5e's flat amounts.
- A Shocked creature never reacts, and its instant ability costs its next attack round.
- Exhaustion levels apply cumulatively, and a long rest removes one.
- A third stun on the same PvP target or Persistent Galaxy boss within 18 s does nothing and says "Immune". Normal story enemies are unchanged.

## Negative & Edge-Case Checks

- A fifth slowed level and a seventh exhaustion level do nothing extra.
- Vanilla Fear or Stun from a story script gets no SW5e edge rider.
- Slowed and Haste together: the bonus applies first, then the flat cut. Level 4 ignores Haste.
- A plot-flagged creature takes no conditions from these sources.
- A condition on a disconnected guest is cleared by the host's normal effect expiry, not by the guest.

## Validation

- GTests: the slowed-level speed table with and without bonuses, level add and expiry, Shocked blocking reactions, exhaustion cumulation and rest recovery, the `ccDuration` curve per category with the window reset, and vanilla effects keeping vanilla riders.
- Hidden-game 2-client check: slowed levels and a stun cut short by diminishing returns on a Persistent Galaxy boss, matching on both clients. Look at the captured frames before reporting.
- Friend checks after engine changes: `tools/smoke_reone.py` (free and story) and `tools/friend_seat_bot_check.py`.
