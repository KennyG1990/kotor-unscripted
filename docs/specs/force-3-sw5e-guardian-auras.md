---
id: FORCE-3
title: SW5e Guardian Auras for the Jedi Guardian Line (Conquest, Conviction, Hatred, Presence, Protection, Vigor, Warding)
repo: kotor-unscripted
milestone: v0.9.0-coop-combat
status: In Progress
labels: enhancement, combat, force-powers, co-op, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{include/reone/game/{d20/tacticalabilities.h,d20/forms.h,object/creature.h},src/libs/{game/{d20/tacticalabilities.cpp,d20/forms.cpp,effect/damage.cpp,object/creature.cpp},resource/k2merge.cpp}}, kotor-coop/kotor_player2/build.py; SW5e (sw5e.com), Guardian class (Guardian Aura, Guardian Auras), as inspiration
commits: -
validation: Passed (4331/4331 non-skipped full GTest, 13 skipped; 98/98 focused GTests; 10/10x6 Force3 repeats; 65/65 non-skipped pytest, 1 skipped; live 2-client 6/6 + 3 inspected PNGs; SMOKE_FREE 32/32, SMOKE_STORY 24/24, FRIEND_SEAT 9/9; Challenger R4 VERDICT CLEAN)
---

# [FORCE-3] SW5e Guardian Auras for the Jedi Guardian Line

> **Approved by Ken, 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): greenlit as drafted. Each "Flag for Ken" and Open Decision below is settled as listed in #182's ruling comment: the drafted or recommended option, or SW5e's rule as written where none was drafted.

## Problem

SW5e's guardian projects passive auras that protect or empower allies standing near them. KotOR's Jedi Guardian has no passive "stand with me" effect. Battle Meditation is a cast buff, and COMBAT-1's Rally is a burst. In co-op, auras reward two players staying together without adding buttons.

## Reconciliation

SW5E-8 verdict: **NEW**, built on existing parts:

- Area scanning and host logging as in COMBAT-1's Taunt & Rally (`area->getObjectsByType`, `emitHostLog`). Ticking in `Creature::updateTacticalAbilityTimers`.
- **Battle Meditation** and **Force Valor** already raise party saves. **COMBAT-1 Rally** already grants temp HP. Aura of Presence and Aura of Vigor must not stack with them (rule below).
- **FORCE-1 Tutaminis**, Force Resistance and Force Immunity already defend against Force powers. Aura of Warding is a separate damage halving and does not stack with other halving.
- **FORMS-1/3** stance auras supply the visual (reuse that aura rendering; no new VFX system).
- COMBAT-2 supplies the reaction (Protection), edge (Conviction) and save mapping. COND-1 supplies slowed levels and the Frightened link (Conquest).

## Scope & Target Functions

- `creature.cpp` `updateTacticalAbilityTimers`: once per 3 s round, the host scans allies within each active aura's radius and applies or refreshes the effect, tagged by the aura's registry spell id (`applyTaggedTempEffect`, `removeEffectsBySpellId`).
- `effect/damage.cpp` `DamagePacket::resolve`: Warding halving, Hatred bonus (first melee damage each round), and Protection redirect (the guardian takes the damage, which cannot be reduced).
- Feat rows (one per aura) from COMBAT-2's registry. These are passive feats, not action-bar rows.
- `build.py`: the companion picks auras like other feats.

## Design & Contracts

**Who and when (SW5e Guardian table).** Jedi Guardian levels: 1 aura known at level 3, 2 at level 10, 3 at level 18. All known auras are always active (passive). SW5e sets no one-at-a-time limit; the survey's "one active aura" does not match the data. Auras are inactive while the guardian is dead or REVIVE-1-downed (SW5e: the guardian must be conscious, so a stunned guardian still projects them). **Flag for Ken:** do Weapon Master / Sith Marauder levels (the K2 Guardian prestige lines) count? Picks are feat rows in the vanilla level-up feat screen. The bonus-pick mechanism is shared with COMBAT-3's open question 4.

**Radius (SW5e: 5 ft at 3-8, 15 ft at 9-16, 30 ft at 17+).** 15 ft = 4.5 m and 30 ft = 9 m, as is. SW5e's 5 ft means "adjacent", but KotOR allies beside each other usually stand 2-3 m apart. The conversion is 5 ft → 3 m, KotOR melee adjacency. **Flag for Ken.**

**The auras (SW5e mechanics, paraphrased; "allies" includes the guardian unless stated):**

- **Conquest.** An enemy frightened of the guardian (any Frightened/Horrified effect whose creator is the guardian, including vanilla Fear powers) that starts a round inside the aura gains 4 slowed levels (COND-1) for that round. It also takes psychic damage equal to half the guardian's level.
- **Conviction.** Allies have advantage on saves against Frightened, Horrified and Confused (COND-1's "charmed or frightened" mapping).
- **Hatred.** Each ally's first melee weapon damage roll each round gets + the guardian's Cha modifier (minimum +1).
- **Presence.** Allies add the guardian's Wis modifier to every save.
- **Protection.** When an ally in the aura takes damage, the guardian's reaction makes the guardian take that damage instead, unreduced. KotOR is real time, so the guardian picks one ally with an instant **Guard** row. The first damage to that ally each round transfers automatically while the guardian has a reaction. **Flag for Ken:** confirm auto-transfer.
- **Vigor.** Each ally starting a round in the aura gains temp HP equal to the guardian's Wis or Cha modifier, whichever is higher (minimum 1).
- **Warding.** Allies take half damage from Force powers.

**Stacking.** SW5e: a creature benefits from the same aura only once, even from several guardians. The conversion uses the higher guardian's value. Temp HP never stack (5e): Vigor and Rally keep the higher pool. Presence and the Battle Meditation / Valor save bonus: only the higher applies. Warding and any other halving apply once. SW5e puts no alignment requirement on auras, so none is added.

**Network and UI.** The host computes membership and effects. Guests see the effects, the reused stance-aura visual around the guardian and floating text on the first entry ("Aura of Vigor"). There are no hotkeys or HUD widgets. Within the Persistent Galaxy, only creatures within the guardian's NET-5 near tier (<= 65 m, far beyond any aura) are considered, so culling never hides an aura member. The companion fights normally, and an aura it owns works by position only. The mod does not move it.

## Acceptance Criteria

- A Jedi Guardian gets 1/2/3 aura picks at 3/10/18, and the auras work at the stated radii.
- Each aura's effect appears on allies inside the radius within one round, and ends within one round of leaving it.
- Protection moves exactly one hit per round to the guardian, unreduced, and spends the reaction.
- Two guardians with the same aura give one effect. Vigor never stacks with Rally's temp HP.

## Negative & Edge-Case Checks

- A downed or dead guardian projects nothing. A stunned guardian still does, but cannot use Protection's reaction.
- Enemies never benefit from ally auras. Conquest never affects allies.
- Hatred applies only to the first melee damage roll per round per ally, not to off-hand or reaction attacks in the same round.
- Protection does not trigger on the guardian's own damage, or when the transfer would kill a guardian already at 0 HP.
- Warding halves Force power damage only, not weapons or grenades.

## Validation

- GTests: the radius by level, membership enter and leave timing, each aura's arithmetic, the stacking rules (two guardians, Vigor and Rally, Presence and Battle Meditation), the Protection redirect and reaction.
- Hidden-game 2-client check: the host's guardian with Vigor and Protection beside the guest's character, with temp HP and transfers matching on both. Look at the captured frames before reporting.
- Friend checks after engine changes: `tools/smoke_reone.py` (free and story) and `tools/friend_seat_bot_check.py`.
