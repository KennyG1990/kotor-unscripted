---
id: FORCE-2
title: SW5e Co-op Force Powers on the FORCE-1 Framework (Rescue, Share Life, Sense and Reveal Shatterpoint, Beacon of Hope)
repo: kotor-unscripted
milestone: v0.9.0-coop-combat
status: In Progress
labels: enhancement, combat, force-powers, co-op, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{include/reone/game/{d20/tacticalabilities.h,d20/forcepoints.h,d20/spell.h,object/creature.h},src/libs/{game/{d20/tacticalabilities.cpp,action/castspellatobject.cpp,effect/heal.cpp,object/creature.cpp},resource/k2merge.cpp}}, kotor-coop/kotor_player2/{mmo_director.py,build.py}; SW5e (sw5e.com), Force Powers (Rescue, Give Life, Share Life, Sense Shatterpoint, Reveal Shatterpoint, Beacon of Hope, Force Meld), as inspiration
commits: -
validation: "PASS - GTest focused 99/99, 10x FORCE-2 repeat 50/50, full tests.exe 4325 passed / 13 skipped / 0 failed; pytest 63 passed / 1 skipped; live 2-client 4/4 (3 PNG frames inspected); friend checks smoke_reone free 32/32, story 24/24, friend_seat 9/9; Challenger R2 VERDICT CLEAN"
---

# [FORCE-2] SW5e Co-op Force Powers on the FORCE-1 Framework

> **Approved by Ken, 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): greenlit as drafted. Each "Flag for Ken" and Open Decision below is settled as listed in #182's ruling comment: the drafted or recommended option, or SW5e's rule as written where none was drafted.

## Problem

KotOR's Force powers barely act between two allies. Heal and Cure heal the party. Battle Meditation and Valor buff it. Nothing pulls an ally out of danger, trades the caster's health for a friend's, or reads a weak point that the whole party can exploit. SW5e has small powers for each of these, which suit two-player co-op and the Persistent Galaxy.

## Reconciliation

SW5E-9 verdict: **PARTIAL**. Existing, reused, and not rebuilt:

- **FORCE-1** framework: registry rows, `executeCustomAbility`, FP cost through `computeForcePowerCost`, `emitHostLog`. Its Force Pull (18 m, walkmesh path, `closedDoorBlocksSegment`, boss resist) supplies Rescue's movement and door checks.
- **Heal / Cure**, medpacs and **REVIVE-1** (channeled ally revive) cover plain healing. SW5e's **Give Life** (single-target heal fed by a hit-dice pool KotOR does not have) is therefore dropped.
- **Force Meld** in SW5e is only telepathic speech, which co-op voice and chat already cover. Dropped. The survey's "shares marks" description does not match the SW5e data.
- The Persistent Galaxy **primer-detonator combo** (`kotor_player2/mmo_director.py`: `FORCE_PRIMER_SPELLS`, `SABER_DETONATOR_SPELLS` with the "SHATTERPOINT!" call-out, `_poll_force_combos`) is the existing "mark, then cash in". Sense and Reveal Shatterpoint join it instead of adding a second mark.
- `forceBodyShare` (K2 Force Body, HP and FP) is a different trade and is untouched.

New: five power rows and their effects.

## Scope & Target Functions

- `k2merge.cpp` via COMBAT-2's registry: five spells.2da rows with icon, string, `forcepoints`, `goodevil`, range, `hostile`, and per-class level columns (`Spell::classLevelRequirements`).
- `tacticalabilities.cpp` `executeCustomAbility`: five cases. Rescue reuses the Force Pull movement helper (`stepWalkmeshPath`, `closedDoorBlocksSegment`).
- `effect/heal.cpp` or the healing path: Beacon of Hope's "maximum healing" hook.
- COMBAT-2: edge (advantage and disadvantage), reaction, concentration, the DC, and SW5e level → FP.
- `kotor_player2/mmo_director.py`: add Sense and Reveal Shatterpoint's row ids to `FORCE_PRIMER_SPELLS` (see flag).

## Design & Contracts

**Costs and levels (SW5e level, converted by COMBAT-2: (level + 1) × 5 FP).** Rescue (2nd, universal) 15. Sense Shatterpoint (2nd, universal) 15. Share Life (3rd, light) 20. Beacon of Hope (3rd, light) 20. Reveal Shatterpoint (5th, universal) 30. Light-side rows carry `goodevil = G`, so the existing opposite-alignment surcharge applies. A class may learn a row from the level at which its SW5e counterpart reaches that power level: Jedi Consular 2nd at 3, 3rd at 5, 5th at 9. Jedi Guardian 2nd at 5, 3rd at 9, 5th at 17. Jedi Sentinel 2nd at 3, 3rd at 6, 5th at 11. The rows show up in the vanilla level-up power screen, with no new UI or hotkeys. The companion picks through `build.py`.

**Powers (SW5e mechanics, paraphrased; 30 ft = 9 m, 60 ft = 18 m, 1 minute = 30 s):**

- **Rescue.** Pull one ally within 9 m to a free spot within 1.5 m of the caster. The ally must spend its reaction (COMBAT-2) to accept. Party members and co-op players accept automatically if they have a reaction, so there is no prompt. With no reaction available, or a closed door in the way, the cast fails and FP is refunded. **Flag for Ken:** may Rescue pull a REVIVE-1 downed ally, who cannot react under SW5e's rule, into revive range?
- **Share Life.** The caster takes 4d8 damage that nothing reduces, and one ally within 9 m heals twice the damage taken. No effect on droids. SW5e's higher-slot bonus (+1d8 per slot level) has no KotOR equivalent and is dropped. **Flag for Ken:** may the cost drop the caster to 0 HP as in SW5e, or stop at 1?
- **Sense Shatterpoint** (concentration, up to 6 s). The caster's next two attacks on one target within 9 m have advantage.
- **Reveal Shatterpoint** (concentration, up to 30 s, target within 18 m). The target makes a Will save (SW5e Charisma) against the COMBAT-2 DC. On a failure, the caster has advantage on attacks against it and it has disadvantage on attacks against the caster for the duration. On a success, the caster has advantage on its next attack only. The rest of SW5e's success clause was truncated in the data and is unverified.
- **Beacon of Hope** (light, concentration, up to 30 s). Any number of allies within 9 m get advantage on Will saves (SW5e Wisdom), and every healing they receive heals its maximum. SW5e's death-save clause has no KotOR equivalent and is dropped.

**Co-op cash-in.** **Flag for Ken:** recommend that Sense and Reveal Shatterpoint count as Force primers in the Persistent Galaxy (`FORCE_PRIMER_SPELLS`). A same-alignment partner's saber detonator then triggers the existing "SHATTERPOINT!" combo under the existing rules (8 s, no self-detonation, no Light/Dark pairs). The power names match the combo's call-out. They must not be confused with the raid's 33% Shatterpoint phase, which they do not trigger.

**Network and companion.** Host-authoritative. Guests see effects, floating text and the host combat log. The companion's game AI uses the rows by spells.2da category. The mod does not steer its combat.

## Acceptance Criteria

- All five rows appear in the vanilla power screen at the stated class levels, cost the stated FP, and work for host and guest.
- Rescue moves an ally only along a walkable path with no closed door, and spends that ally's reaction.
- Share Life heals exactly twice the damage the caster took.
- Sense and Reveal Shatterpoint's advantage is used up or ends with concentration.
- Beacon of Hope makes medpacs, Heal and Cure heal their maximum on its targets.

## Negative & Edge-Case Checks

- Rescue on an enemy, a plot-flagged creature or an ally without a reaction fails cleanly, and FP is refunded.
- Share Life on a droid does nothing and costs nothing.
- Casting a second concentration power ends the first.
- A Light/Dark pair in the Persistent Galaxy cannot cash in a Shatterpoint primer.
- Bosses still save against Reveal Shatterpoint, and COND-1's diminishing returns do not apply to it (it is not crowd control).

## Validation

- GTests: costs and the class-level table, Rescue's path and door rejection, Share Life arithmetic, edge from both Shatterpoints, concentration replacement, the Beacon healing hook.
- Python tests: `mmo_director` primer registration and the alignment rule, if the flag is accepted.
- Hidden-game 2-client check: the host Rescues the guest's character across a room and Share Life heals it. Look at the captured frames before reporting.
- Friend checks after engine changes: `tools/smoke_reone.py` (free and story) and `tools/friend_seat_bot_check.py`.
