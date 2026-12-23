---
id: COMBAT-5
title: SW5e Luck and Leadership Feats (Lucky, Bountiful Luck, Inspiring Leader, Galvanizing Presence, Snappy Interjection, Fanatic)
repo: kotor-unscripted
milestone: v0.9.0-coop-combat
status: In Progress
labels: enhancement, combat, d20, co-op, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{include/reone/game/{attack.h,d20/tacticalabilities.h,object/creature.h},src/libs/{game/{attack.cpp,d20/tacticalabilities.cpp,object/creature.cpp},resource/k2merge.cpp}}, kotor-coop/kotor_player2/build.py; SW5e (sw5e.com), Player's Handbook: Customization Options, Feats (Lucky, Bountiful Luck, Inspiring Leader, Galvanizing Presence, Snappy Interjection, Fanatic, Promising Commander, Battle Scarred), as inspiration
commits: -
validation: Local verified (4313 GTests passed / 13 skipped, 0 failed; 92 focused; 60 10x-repeat; 83 pytest passed / 1 skipped; 2-client live 6/6 + 3 PNG frames; smoke free 32/32 & story 24/24; friend_seat 9/9); awaiting Ken review on #188
---

# [COMBAT-5] SW5e Luck and Leadership Feats

> **Approved by Ken, 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): greenlit as drafted. Each "Flag for Ken" and Open Decision below is settled as listed in #182's ruling comment: the drafted or recommended option, or SW5e's rule as written where none was drafted.

## Problem

KotOR's feats are almost all personal: attack, damage, defence. SW5e has feats that bend the dice for the user (Lucky) or for allies (Bountiful Luck, Snappy Interjection), steady the group before or during a fight (Inspiring Leader, Galvanizing Presence), or feed on momentum (Fanatic). In co-op these give non-Force characters a support role without new buttons.

## Reconciliation

SW5E-10 verdict: **PARTIAL**. Existing, reused or kept apart:

- **COMBAT-1 Taunt & Rallying Cry** gives temp HP and +2 saves to allies within 10 m. Inspiring Leader adds a pre-fight temp-HP grant on the same targeting, and the two never stack (rule below).
- **Battle Meditation** already gives a party bonus to attacks and saves. SW5e's **Promising Commander** (+d4 to allies' attacks and saves) duplicates it and is dropped.
- **Battle Scarred** (cheat death once per long rest) conflicts with FORCE-1's Dark Regenerate and the species group's Zabrak Second Heart, and its death-save part has no KotOR equivalent. Dropped.
- **COMBAT-4 Great Weapon Mastery** has the same "extra attack on a crit or kill" as Fanatic. Both use one shared hook, built here and limited to once per round in total.
- COMBAT-2 supplies the luck pool (`ChargePool`), reactions, the rest signal, edge and once-per-rest use counters. COND-1 supplies the Frightened/Horrified/Confused mapping.

## Scope & Target Functions

- Feat rows from COMBAT-2's registry. Inspiring Leader and Galvanizing Presence also get instant rows on the COMBAT-1 path, granted by owning the feat through `abilitiesDue`.
- Luck and interjection register on COMBAT-2's roll hooks (`d20/sw5erules`), which run in `computeAttack` and `rollSavingThrow[Versus]` and re-roll or add a die before the outcome is used. This spec adds no roll path of its own.
- `attack.cpp` `AttackBuffer::applyEffects`: the shared `grantBonusAttackOnCritOrKill` (Fanatic, COMBAT-4 Great Weapon Mastery). A kill nearby triggers Fanatic's temp HP.
- `build.py`: the companion picks these feats like any other. Prerequisite columns (level 4, Cha 13, Lucky) go in the feat rows. Whether the engine's feat filter enforces them is unverified.

## Design & Contracts

**Feats (SW5e mechanics, paraphrased; 30 ft = 9 m):**

- **Lucky** (level 4). 3 luck points, all regained on a long rest. One point adds an extra d20 to the user's attack or save, and the better die is kept. One point also adds a d20 to an attack against the user, and the attacker keeps the worse die. KotOR is real time and the player cannot choose mid-roll, so the conversion spends automatically: on a failed save against a hostile effect, and on an incoming hit that is a critical threat. **Flag for Ken:** confirm this auto-spend policy.
- **Bountiful Luck** (level 4, needs Lucky). When an ally within 9 m rolls a natural 1 on an attack or save, the user's reaction and 1 luck point make the ally re-roll and use the new roll. The user then cannot spend luck until 6 s have passed. Triggers automatically while a point and a reaction are free.
- **Inspiring Leader** (Cha 13). SW5e's 10-minute speech becomes an instant row usable only out of combat (no hostile within 30 m, the COMBAT-2 short-rest test). Up to six allies within 9 m, the user included, gain temp HP equal to the user's level + Cha modifier. Each ally can gain it again only after a short or long rest.
- **Galvanizing Presence.** An instant row, once per short or long rest. It ends Frightened, Horrified and Confused on the user and on as many allies within 10 m (COMBAT-1 Rally's radius) as the user's Cha modifier (minimum 1).
- **Snappy Interjection.** Once per short or long rest, the user's reaction gives an ally within 10 m advantage on one roll. Converted to trigger automatically on the first save that ally makes against a COND-1 crowd-control effect. **Flag for Ken.**
- **Fanatic** (level 4). A critical hit or a kill grants one extra weapon attack that round, through the shared hook. Whenever a creature within 9 m drops to 0 HP, the user gains temp HP of 1d4 + Con modifier.

**SW5e's half-feat +1 ability increases** (Galvanizing Presence, Snappy Interjection) are dropped, because KotOR feats never raise ability scores. **Flag for Ken.**

**Stacking.** Temp HP never stack (5e). Inspiring Leader, COMBAT-1 Rally, FORCE-3 Vigor and Fanatic keep the highest single pool. Only one luck-type re-roll applies to any one die. The shared crit/kill extra attack fires at most once per round, even with both Fanatic and Great Weapon Mastery.

**Network, UI and companion.** Host-authoritative. Luck spends and re-rolls show both dice in the host combat log and as floating text ("Lucky!"). No hotkeys: the two instant rows sit in the vanilla action bar. The companion can own these feats, and the auto rules apply to it unchanged. The mod does not steer its combat.

## Acceptance Criteria

- Lucky spends exactly three points per long rest, only under the auto rules, and logs both dice.
- Bountiful Luck re-rolls an ally's natural 1 and then locks the user's luck for 6 s.
- Inspiring Leader works only out of combat, and gives each ally its temp HP once per rest.
- Galvanizing Presence clears fear-type effects from the right number of allies.
- Fanatic and Great Weapon Mastery together never give two extra attacks in one round.

## Negative & Edge-Case Checks

- With no luck points or no reaction, nothing triggers and nothing is spent.
- Inspiring Leader is refused with a hostile within 30 m.
- Re-rolling a natural 1 into another natural 1 does not trigger Bountiful Luck again.
- Fanatic's temp HP do not trigger on the user's own death, and do not replace a larger existing pool.
- Luck never applies to rolls the engine makes for scripted plot outcomes.

## Validation

- GTests: luck pool refill and auto-spend triggers, keep-better and keep-worse, the Bountiful Luck lockout, the Inspiring Leader per-ally rest gate, the temp-HP no-stack rule, and the once-per-round shared extra attack.
- Hidden-game 2-client check: the host has Bountiful Luck and the guest's character rolls a natural 1. The re-roll shows on both. Look at the captured frames before reporting.
- Friend checks after engine changes: `tools/smoke_reone.py` (free and story) and `tools/friend_seat_bot_check.py`.
