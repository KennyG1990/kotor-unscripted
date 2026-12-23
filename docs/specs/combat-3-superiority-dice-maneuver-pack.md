---
id: COMBAT-3
title: Superiority Dice and an SW5e Maneuver Pack on the COMBAT-1 Framework (Armed Riders and Reaction Maneuvers)
repo: kotor-unscripted
milestone: v0.9.0-physics-combat
status: In Progress
labels: enhancement, combat, d20, co-op, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{include/reone/game/{attack.h,d20/tacticalabilities.h,object/creature.h},src/libs/{game/{attack.cpp,effect/damage.cpp,d20/tacticalabilities.cpp,action/castspellatobject.cpp,object/creature.cpp},resource/k2merge.cpp}}, kotor-coop/kotor_player2/{mmo_director.py,build.py}; SW5e (sw5e.com), Player's Handbook: Fighter class (Combat Superiority) and Maneuvers, as inspiration
commits: -
validation: Local verified (4306 GTests passed / 13 skipped, 0 failed; 72 focused; 60 10x-repeat; 83 pytest passed / 1 skipped; 2-client live 8/8; smoke free 32/32 & story 24/24; friend_seat 9/9); awaiting Ken review on #186
---

# [COMBAT-3] Superiority Dice and an SW5e Maneuver Pack

> **Approved by Ken, 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): greenlit as drafted. Each "Flag for Ken" and Open Decision below is settled as listed in #182's ruling comment: the drafted or recommended option, or SW5e's rule as written where none was drafted.

## Problem

SW5e's fighter spends a small pool of superiority dice on maneuvers: riders on a hit (trip, push, frighten, cleave), reactions (riposte, parry) and team moves (an ally strikes). KotOR's martial classes have Power Attack, Flurry and Critical Strike, and COMBAT-1 added instant tactical abilities. Nothing spends a pool for a chosen rider on the next hit, and the engine has no co-op "you hit, the ally strikes" move.

## Reconciliation

SW5E-7 verdict: **PARTIAL**. Already built, and not duplicated:

- **COMBAT-1** is the maneuver framework: registry rows, `executeCustomAbility`, cooldowns, `abilitiesDue`, `emitHostLog`. Its Taunt & Rallying Cry already covers SW5e's **Goading Attack** and **Rally** (and V080-1's `!taunt`). Its Suppressing Fire slow (COND-1 slowed level) covers **Crippling Blow**. Those three are dropped.
- **Administer Aid** overlaps Treat Injury, medpacs and the items group's kolto gadget. Dropped. **Disarming Blow** has no engine effect. Dropped.
- The Python **Force/Tech primer-detonator combo** in `kotor_player2/mmo_director.py` (`record_force_cast`, `_poll_force_combos`, `TECH_PRIMER_SPELLS`) is the existing co-op set-up and cash-in. It is reused, not copied.
- **K2 Dual Strike** (`k2feats::dualStrikeAttackBonus`, +2 when a party member attacks the same target) is passive and stays as is.
- **FORMS-4 Phase 2 Vonil** (after you hit, an ally strikes) is the same move as Commander's Strike. Both use one function built here.

New: the superiority-dice pool, an "armed rider" consumed by the next landed hit, and ten maneuvers.

## Scope & Target Functions

- COMBAT-2 supplies the `ChargePool` "superiority" (short-rest refill), `tryConsumeReaction`, the edge, the DC and the registry rows.
- `tacticalabilities.h/.cpp`: maneuver ids from the registry, plus `armManeuver` and `grantAllyFreeAttack(ally, target, bonusDamage, source)`. FORMS-4 Vonil reuses the latter.
- `attack.cpp` `AttackBuffer::applyEffects`: on a landed hit, consume the armed rider. Sweeping and Penetrating re-check the same roll against a second target's Defense. The extra attacks go through `addPhysicalAttack`.
- `effect/damage.cpp` `DamagePacket::resolve`: Parry subtracts after resistance and reduction (SW5e: active reductions come last).
- `creature.cpp`: `startKnockback` (PHYS-3) for Pushing, `size()` for the Large-or-smaller test.
- `kotor_player2/mmo_director.py`: add the Distracting Blow and Trip Attack row ids to `TECH_PRIMER_SPELLS` (see flag).

## Design & Contracts

**Superiority dice (SW5e Fighter table, as is).** Count by Soldier level: 2 dice at levels 2-4, 3 at 5-8, 4 at 9-12, 5 at 13-16 and 6 at 17-20. The die is d4 at 2-4, d6 at 5-8, d8 at 9-12, d10 at 13-16 and d12 at 17-20. Maneuvers known: 1 at level 2, 2 at 3-4, 4 at 5-6, 5 at 7-8, 6 at 9-10, 7 at 11-12, 9 at 13-14, 10 at 15-16, 11 at 17-18 and 12 at 19-20. All dice refill on a short or long rest (COMBAT-2). Above level 20 the values stay at the level-20 row. **Flag for Ken:** does Commando (ClassType 17) count with Soldier?

**Save DC.** SW5e uses 8 + proficiency + maneuver ability. Converted by COMBAT-2 to 10 + level/2 + the best of Str/Dex/Con for physical maneuvers, or of Int/Wis/Cha for mental ones. A Strength save becomes Fortitude, and a Wisdom save becomes Will.

**Use in the vanilla action bar (no hotkeys).** Each known maneuver is an instant registry row.
- **Hit riders** arm the maneuver. The next landed weapon hit within one round (3 s) spends one die and applies it. A miss or a timeout spends nothing, because SW5e spends the die only on a hit.
- **Reaction maneuvers** are readied the same way and stay readied until they trigger. Triggering spends the die and the COMBAT-2 reaction.
- SW5e's limits hold: one maneuver per attack, and each maneuver once per round.

**The maneuvers (SW5e mechanics; text paraphrased):**

- **Commander's Strike** (team): the user gives up its next attack round. An ally within 9 m spends its reaction on one immediate weapon attack, adding the die to damage, through `grantAllyFreeAttack`.
- **Distracting Blow** (rider): the die is added to damage. The next attack on the target by someone else within 6 s has advantage.
- **Trip Attack** (rider): the die is added to damage. A Large-or-smaller target saves (Fortitude) or is knocked down (`KnockdownEffect`).
- **Pushing Attack** (rider): the die is added to damage. A Large-or-smaller target saves (Fortitude) or is pushed up to 4.5 m (15 ft) by `startKnockback`. Doors and walls stop it.
- **Menacing Attack** (rider): the die is added to damage. The target saves (Will) or is Frightened of the user for 6 s, with COND-1's SW5e rider.
- **Sweeping Attack** (melee rider): another enemy within 1.5 m of the target takes the die as damage of the same type, if the original roll beats its Defense.
- **Penetrating Shot** (ranged rider): up to two enemies within 4.5 m directly behind the target take the die as damage if the roll beats their Defense. `closedDoorBlocksSegment` cuts the line.
- **Riposte** (reaction): when an enemy misses the user in melee, the user makes one melee attack, adding the die to damage on a hit.
- **Return Fire** (reaction, ranged weapon equipped): the same for a ranged miss.
- **Parry** (reaction): when a melee hit damages the user, the damage drops by the die plus the maneuver ability modifier.

**Co-op cash-in.** **Flag for Ken:** should Distracting Blow and Trip Attack also count as Tech primers in the Persistent Galaxy (`TECH_PRIMER_SPELLS`)? Then a same-alignment partner's detonator can cash them in under the existing rules: 8 s, no self-detonation, no Light/Dark pairs. That reuses the combo instead of adding a new mark. It is off unless Ken agrees, because detonations deal 260 or 350 damage.

**Learning (survey open question 4).** The recommendation is to make each maneuver a feat row picked in the vanilla level-up feat screen, capped at SW5e's Maneuvers Known. Owning the feat grants its spell row through `abilitiesDue`. The companion picks through `build.py` (`legal_level_choice`), with no new UI. The alternative is a FORMS-3 trainer. **Flag for Ken.**

**Companion.** The game AI uses the rows by spells.2da category, as it does COMBAT-1's. The mod does not steer the companion's combat.

## Acceptance Criteria

- Soldiers get SW5e's die count, die size and known count by level. The dice refill on short and long rests.
- An armed rider is spent only by a landed hit within 3 s. A miss keeps the die.
- Riposte, Return Fire, Parry and Djem So share one reaction per round.
- Commander's Strike gives exactly one ally attack, which spends the ally's reaction.
- Every use logs the die roll, the DC and the result in the host combat log.

## Negative & Edge-Case Checks

- Trip and Push do nothing to Huge targets. They still add damage.
- With no dice left, the action bar refuses arming with vanilla feedback.
- A reaction attack (Riposte or Commander's Strike) never triggers another reaction or rider.
- Sweeping and Penetrating never hit allies, plot-flagged creatures or targets through a closed door.
- An ally who is dead, Shocked or out of reactions makes Commander's Strike fail without spending the die.

## Validation

- GTests: the dice tables, arm/consume/timeout, the Defense re-check for Sweeping and Penetrating, Parry ordering after resistance, the reaction sharing with Djem So, and the size gate.
- Hidden-game 2-client check: a host Soldier's Commander's Strike makes the guest's character attack, and the logs and floating text match. Look at the captured frames before reporting.
- Friend checks after engine changes: `tools/smoke_reone.py` (free and story) and `tools/friend_seat_bot_check.py`. Python tests for `mmo_director` if the primer flag is accepted.
