---
id: COMBAT-4
title: SW5e Fighting Styles and Masteries as Feats, Built on KotOR's Dueling, Two-Weapon and Damage Code
repo: kotor-unscripted
milestone: v0.9.0-physics-combat
status: In Progress
labels: enhancement, combat, d20, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{include/reone/game/{attack.h,d20/k2feats.h,object/creature.h},src/libs/{game/{attack.cpp,effect/damage.cpp,d20/k2feats.cpp,d20/tacticalabilities.cpp,object/creature.cpp},resource/k2merge.cpp}}, kotor-coop/kotor_player2/{discipline.py,build.py,mmo_crafting.py}; SW5e (sw5e.com), Player's Handbook: Customization Options (Fighting Styles, Fighting Masteries) and Using Ability Scores (Minimum Roll Threshold), as inspiration
commits: -
validation: Local verified (4320 GTests passed / 13 skipped, 0 failed; 61 focused; 10x7 repeated; 112 pytest passed / 1 skipped; 2-client live 4/4 + 3 1280x720 PNG frames; smoke free 32/32 & story 24/24; friend_seat 9/9; Challenger R2 VERDICT: CLEAN); awaiting Ken review on #187
---

# [COMBAT-4] SW5e Fighting Styles and Masteries

> **Approved by Ken, 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): greenlit as drafted. Each "Flag for Ken" and Open Decision below is settled as listed in #182's ruling comment: the drafted or recommended option, or SW5e's rule as written where none was drafted.

## Problem

SW5e gives the fighter (level 1), guardian (2) and scout (2) a fighting style, and lets characters from level 4 take matching masteries. KotOR already has weapon-path feats (Dueling, Two-Weapon Fighting, K2 Close Combat). The SW5e styles add effects KotOR lacks: a damage floor for big weapons, full off-hand damage, a feint, and armour-based marks. Ken wants only the genuinely new parts, built into the existing attack and damage code.

## Reconciliation

SW5E-6 verdict: **PARTIAL**. Existing, reused, and not duplicated:

- **Dueling / Improved / Master Dueling** (feats 113-115, `Creature::getDuelingBonus`: +1/+2/+3 with one one-handed weapon or pistol and an empty off hand). Its wield test is reused by Duelist Style.
- **Two-Weapon Fighting** chain and **K2 Superior Two-Weapon Fighting** (`getAttackBonusBreakdown`, `dualWieldPenalty`, `smallOffhandBonus`). Off-hand damage gets half Strength in `getPhysicalDamageBonus`.
- **K2 Close Combat** (`k2feats::closeCombatAttackBonus`, `closeProximityRangedBonus`) already removes the shooting-in-melee problem that Snapshot Style's first part solves. That part is dropped.
- **Flurry / Rapid Shot** already give an extra attack at an attack penalty. Duelist Mastery's extra attack duplicates them and is dropped.
- **COMBAT-3 Riposte** covers Equilibrium Mastery's counter-attack, which is dropped. **COMBAT-3** superiority dice cover Superiority Style.
- `kotor_player2/discipline.py` `ARMS` and `fits()` / `hands()` already classify weapon setups for the companion.

Dropped as unfit:

- Sharpshooter (cover and long range).
- Formation and Assisting (Help and Guard actions; Formation overlaps FORCE-3's Aura of Protection).
- Twin-Blade (KotOR's double-bladed weapons already use the two-weapon rules).
- Formfighting (lightsaber forms, FORMS-1 to FORMS-4).
- Mounted (mounts removed by MOUNT-2).
- Shield (no 5e shields).

The other 20 styles were not reconciled in this pass.

## Scope & Target Functions

- `attack.cpp` `rollDamageDice` / `rollDamageDiceForDifficulty`: an optional per-die floor (SW5e minimum roll threshold).
- `creature.cpp` `getPhysicalDamageBonus` (off-hand Strength), `getDuelingBonus` (its wield test becomes `isSingleWeaponWield()` and is shared), and `getAttackBonusBreakdown` (`smallOffhandBonus`).
- `effect/damage.cpp` `applyDamageResistance`: the Defense Mastery reduction joins the `k2feats::reduceDamage` step, which SW5e also applies as a passive reduction before resistance.
- `attack.cpp` `computeAttack`: Equilibrium Mastery's hit-to-miss reaction, and the Great Weapon Mastery repeat.
- Feat rows from COMBAT-2's registry. Marks and the feint are instant rows on the COMBAT-1 path.
- COMBAT-2: proficiency table, edge, reaction, DC.

## Design & Contracts

**Who gets a style (SW5e's levels):** Soldier at level 1, Jedi Guardian at 2, Scout at 2. One style per character. A mastery needs its style and character level 4 (the SW5e Fighting Master feat's prerequisite) and costs a normal feat pick. Styles and masteries are feat rows in the vanilla level-up feat screen and class feat lists, with no new UI or hotkeys. The companion picks through `build.py` (`legal_level_choice`, `can_do`), using `discipline.py` to match its weapons.

**Styles (SW5e mechanics, paraphrased):**

- **Great Weapon Style.** With a two-handed melee weapon (`DoubleBladedSword` wield, or a weapon one size larger than the wielder, as `getPhysicalDamageBonus` already tests), weapon damage dice never roll below SW5e's threshold: d4 2, d6 2, d8 3, d10 4, d12 5.
- **Dual Wield Style.** Off-hand damage gets the full Strength modifier instead of half.
- **Duelist Style** (single weapon, per `isSingleWeaponWield()`). An instant **Feint** row: the user rolls d20 + the better of Dex and Cha against the target's d20 + Wis (SW5e's contest). On a win, the user's first attack on that target within 6 s has advantage. Also, once per round, a missed attack is re-rolled once.
- **Snapshot Style.** Blaster damage dice against targets within 9 m (30 ft) use the threshold.
- **Defense Style** (medium or heavy armour). An instant **Mark** row on one enemy within 9 m for 6 s. Damage from that enemy drops by half the better of Str and Con modifier (minimum 1), never below 1. Saves against being moved (Force Push, Pushing Attack, PHYS-3 knockback) have advantage.
- **Equilibrium Style** (light or no armour). An instant **Mark** row on one enemy within 9 m for 6 s. Against that enemy, +half Dex modifier (minimum +1) to Defense and to Reflex saves against its effects. Saves against being moved have advantage.

Only one mark is held at a time, and a new mark replaces the old one. The armour class comes from the armour's required proficiency feat. That accessor is unverified.

**Masteries (SW5e values; PB = proficiency bonus from the COMBAT-2 table):**

- **Great Weapon Mastery.** A critical hit or a kill with a melee weapon grants one extra melee attack that round, once per round, through the `grantBonusAttackOnCritOrKill` hook it shares with COMBAT-5's Fanatic. A missed two-handed melee attack is repeated once per round, and on a hit deals kinetic damage equal to the Strength modifier only.
- **Dual Wield Mastery.** The off-hand weapon counts as light for `smallOffhandBonus`.
- **Defense Mastery** (medium or heavy armour). Weapon damage taken drops by PB, never below 1. A reaction shoves a melee attacker 3 m (10 ft) away on a failed Fortitude save (`startKnockback`).
- **Equilibrium Mastery** (light or no armour). When a weapon attack would hit by less than PB, the defender's reaction turns it into a miss (SW5e: a PB penalty to the roll).

**Conversions stated:** 5e's bonus actions become instant rows or "once per round". PB never touches attack rolls. Shove contests become a Fortitude save at the COMBAT-2 DC. Styles and masteries are not added to CRAFT-2's `IMPRINTABLE_FEATS` unless Ken says so.

## Acceptance Criteria

- Each kept style and mastery works only with its weapon or armour condition, and shows in the vanilla feat screen and character sheet.
- The damage floor shows in the combat-log dice. Off-hand damage with Dual Wield Style uses full Strength.
- Defense Mastery's reduction runs in the same step as K2 Ignore Pain and keeps at least 1 damage.
- The companion can pick a style that fits its weapons, and `build.py` refuses one that does not.

## Negative & Edge-Case Checks

- Changing weapons or armour switches the benefit off at once. A mark from Defense Style ends if the user puts on light armour.
- A second style can never be picked.
- The Duelist re-roll and the Great Weapon Mastery repeat cannot trigger each other or COMBAT-3 riders twice.
- Equilibrium Mastery never turns a natural 20 into a miss.

## Validation

- GTests: the threshold table per die, off-hand Strength, `isSingleWeaponWield()` against existing Dueling cases, mark replacement, reduction ordering in `applyDamageResistance`, and the Equilibrium Mastery margin.
- Python tests: `build.py` style legality with `discipline.fits()`.
- Hidden-game check with host and guest each holding a style; the logs match. Look at the captured frames before reporting.
- Friend checks after engine changes: `tools/smoke_reone.py` (free and story) and `tools/friend_seat_bot_check.py`.
