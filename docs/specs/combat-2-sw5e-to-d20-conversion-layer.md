---
id: COMBAT-2
title: Shared SW5e-to-d20 Conversion Layer (Advantage, Reactions, Rest Signal, Charge Pools, Concentration, Own-Row Registry)
repo: kotor-unscripted
milestone: v0.9.0-physics-combat
status: In Progress
labels: enhancement, combat, d20, networking, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{include/reone/game/{attack.h,d20/tacticalabilities.h,d20/forcepoints.h,object/creature.h},src/libs/{game/{attack.cpp,onhit.cpp,d20/tacticalabilities.cpp,action/rest.cpp,action/castspellatobject.cpp,object/creature.cpp},resource/k2merge.cpp}}, kotor-coop/kotor_player2/mmo_chat_commands.py; SW5e (sw5e.com), Player's Handbook: Using Ability Scores (advantage and disadvantage), Combat (reactions), Resting, Force- and Tech-casting (concentration, casting at a higher level), as inspiration
commits: -
validation: Local verified (4299 GTests, 61 pytest, 2-client live 7/7, smoke free 32/32 & story 24/24, friend_seat 9/9); awaiting Ken review on #185
---

# [COMBAT-2] Shared SW5e-to-d20 Conversion Layer

> **Approved by Ken, 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): greenlit as drafted. Each "Flag for Ken" and Open Decision below is settled as listed in #182's ruling comment: the drafted or recommended option, or SW5e's rule as written where none was drafted.

## Problem

Every SW5e-inspired spec (COND-1, COMBAT-3 to COMBAT-6, FORCE-2 to FORCE-4, FORMS-4 Phase 2) needs the same few 5e rules that KotOR's engine lacks: advantage and disadvantage, a once-per-round reaction, "per short rest" and "per long rest" uses, limited-use pools, concentration, a 5e-style save DC, and new spells.2da and feat.2da rows. If each spec builds its own, the mod gets several advantage rolls, several cooldown stores and several row appenders. This spec builds each primitive once, on top of the existing functions. The other specs only use it.

## Reconciliation

SW5E-1 verdict: **PARTIAL**. This spec covers the gaps only. Already in the engine and reused, not rebuilt:

- Instant abilities (COMBAT-1, FORCE-1): spells.2da rows 300-311, `CastSpellAtObject` → `tactical_abilities::executeCustomAbility`, per-creature cooldowns (`Creature::abilityCooldownRemaining` / `startAbilityCooldown`), grants through `abilitiesDue`.
- Timed effects: `applyTaggedTempEffect`, `removeEffectsBySpellId`, the per-frame tick `Creature::updateTacticalAbilityTimers`.
- Rest: `RestAction::execute` → `Creature::finishRest()` refills HP and FP. The Persistent Galaxy safe-zone rest in `kotor_player2/mmo_chat_commands.py` (30 s cooldown, refused near hostiles) does not call `finishRest`.
- Diminishing returns: only boss taunts (`computeBossTauntDuration`, `_bossTauntCount`). COND-1 generalises this.
- Force cost: `computeForcePowerCost` with `ForcePowerPayer`. FORCE-4 extends it.

Missing: advantage/disadvantage, a reaction limiter, one rest signal for both rest paths, charge pools, concentration, and an own-row registry past row 311.

## Scope & Target Functions

- New pure-rules module `d20/sw5erules.h/.cpp`, alongside `forms.h` and `k2feats.h`: `Edge`, `combineEdge`, `rollD20`, the roll hooks (below), save mapping, DC, proficiency table, unit conversions.
- `attack.cpp` `computeAttack`, `creature.cpp` `Creature::rollSavingThrow` / `rollSavingThrowVersus`, and the on-hit save in `onhit.cpp`: each d20 roll goes through `rollD20(edge)`.
- `creature.h/.cpp`: reaction timestamp and `tryConsumeReaction`, a `ChargePool` map, one concentration slot, and `onRested(RestKind)`. All of these tick in `updateTacticalAbilityTimers`.
- `attack.cpp` `AttackBuffer::applyEffects`: attacks and effects made as reactions carry a `fromReaction` flag. The FORMS-1 Redirect Shot sets it.
- `action/rest.cpp` / `Creature::finishRest`: raise `onRested(RestKind::Long)`.
- `kotor_player2/mmo_chat_commands.py` safe-zone rest: reach `finishRest` through a sandbox op so long-rest pools refill. Which op does this is unverified; today it uses a `move` op.
- `k2merge.cpp`: `appendWave2SpellRows` becomes the registry (see below). `k2MergeOwnRows` and a feat counterpart of `StandaloneFormsTwoDAs` carry the own feat rows.

## Design & Contracts

**Advantage and disadvantage (SW5e's rule as is).** Roll two d20s and keep the higher (advantage) or the lower (disadvantage). Several sources of the same kind count as one. If a roll has any advantage and any disadvantage, they cancel, whatever the count. Natural 20, natural 1 and the threat range are read from the kept die. API: `enum class Edge { None, Advantage, Disadvantage }`, `Edge combineEdge(bool anyAdv, bool anyDis)`, `int rollD20(Edge)`. Consuming specs register sources through one query, `Creature::edgeFor(rollKind, opponent)`. The host combat log (`emitHostLog` / `hostSendCombatLog`) shows both dice, for example "adv 14/7". The survey's open question 3 offered a flat +4/-4 instead. Under Ken's 2026-12-10 rule, SW5e's two-dice rule is used unchanged. **Flag for Ken:** confirm.

**Roll hooks (the one re-roll path).** After `rollD20(edge)` keeps a die and before `computeAttack`, `rollSavingThrow[Versus]` or the on-hit save uses it, registered hooks may act once on that die: re-roll it, add a die to it, or turn the outcome (a miss into a hit). Rules: at most one hook acts on a die, whatever the source; a re-roll stands, even if worse; a re-rolled natural 1 cannot set off another hook; the host combat log shows both dice. Every feature that re-rolls or turns a roll registers here, and no spec adds its own path: COMBAT-5 (Lucky, Bountiful Luck, Snappy Interjection), RACE-5 species traits, BOND-1 tier 5, ALIGN-1 Benevolence II and III, FORMS-4 Sokan and PROG-1 Stroke of Luck. PROG-2 Destiny only sets an edge, so it goes through `edgeFor`. Whether these features should also share one currency is for Ken to decide; until then each keeps its own pool.

**Reactions.** One reaction per creature per round. A KotOR round is 3 s (`onhit.cpp`, `kRoundSeconds`) and is one turn, so the window is 3 s. `bool Creature::tryConsumeReaction()` returns false while the reaction is spent, while the creature is Shocked (COND-1) or `isDebilitated()`, and for dead creatures. An attack or effect made as a reaction carries `fromReaction`, and no proc or reaction check fires on it, so reactions never chain. Users: FORMS-4 Djem So, COMBAT-3 Riposte/Return Fire/Parry, COMBAT-5 Bountiful Luck/Snappy Interjection, FORCE-3 Aura of Protection. Redirect Shot keeps its own trigger odds but its bolts are `fromReaction`. **Flag for Ken:** should Redirect Shot also spend the reaction? That would slow Shien.

**Rest signal.** `enum class RestKind { Short, Long }`. A long rest is `finishRest()`, from either rest path. KotOR has no short rest, so the survey's conversion (open question 9) is used: 120 s in a row with `!isInCombat()` and no hostile inside `RestAction`'s 30 m refusal radius counts as a short rest. A long rest also counts as a short rest. Combat resets the timer. `onRested` refills each pool by its own rule.

**Charge pools.** `struct ChargePool { id; max; current; RestKind refill; refillAmount; }` per creature, saved with the character (save game and the Persistent Galaxy character record), so reconnecting or reloading does not refill it. The host is authoritative; guests see only results and the pool count in the vanilla tooltip. Users: superiority dice (COMBAT-3), luck points (COMBAT-5), Channel the Force uses (COMBAT-6), once-per-rest feats (COMBAT-5). An empty pool refuses the ability with vanilla "cannot use" feedback. Nothing is spent.

**Concentration (SW5e's rule).** A caster keeps one concentration effect at a time. Starting another ends the first (`removeEffectsBySpellId`). Taking damage calls for a Fortitude save at DC max(10, half the damage), SW5e's numbers. Failing the save, `isDebilitated()` or death ends the effect. Only powers SW5e marks as concentration use it.

**Saves, DC and proficiency.** Str/Con map to Fortitude, Dex to Reflex, and Int/Wis/Cha to Will. SW5e's DC is 8 + proficiency + ability modifier. KotOR's base saves grow to +12 at level 20, faster than 5e proficiency, so the engine-scale conversion is **DC = 10 + level/2 + ability modifier** (Saga Edition's form of the same d20 rule). Where SW5e scales uses or riders by proficiency bonus, use SW5e's table by character level: +2 (1-4), +3 (5-8), +4 (9-12), +5 (13-16), +6 (17-20). Never add it to attack rolls, because KotOR's base attack bonus already covers that. Levels above 20 stay at +6. **Flag for Ken:** extend past 20?

**Units.** 5 ft = 1.5 m. 1 round = 3 s. "1 minute" (10 rounds) = 30 s. "Until the end of your next turn" = 6 s. SW5e powers cost level + 1 force points. One SW5e point = 5 KotOR FP, anchored on FORCE-1 (Force Pull and Force Step cost 15, which is a 2nd-level power's 3 points). A vanilla power's level is its spells.2da `pips`.

**Own-row registry.** One table replaces the fixed 12-entry `kWave2Spells`. It holds spells.2da rows from 312 up and own string indices from 48 up (FORCE-1 uses `kOwnStrRefFlag | (24 + i*2)`, indices 0-47). The `rows.size() > 300` and `getRowCount() > 311` guards use the table's size, not literals. Feat rows are added through `k2MergeOwnRows` (merged) and the standalone path (plain KotOR). Each consuming spec appends a block in its own change. FORMS-4's new forms (user type 6) use the same table. Row numbers must match between host and guest, so every block bumps `coopBuildVersion`. Sharing the FORMS-4 bump is allowed.

**Companion and friend path.** The companion reads new rows by spells.2da category, as `companionbrain.cpp` does for the Wave2 rows. There is no new companion code. The companion always fights, and the mod never steers its combat. The friend co-op path gets no new commands; reactions and pools run on the host.

## Acceptance Criteria

- One function decides every attack and save roll's edge, and the combat log shows both dice when an edge applies.
- No creature takes two reactions inside one 3 s round, and no reaction triggers another.
- Both rest paths refill long-rest pools. 120 s out of combat refills short-rest pools.
- Pools survive save/load and a guest reconnect.
- Registry rows appear with identical numbers in merged K1+K2 and in plain KotOR, on host and guest.

## Negative & Edge-Case Checks

- Two advantage sources and one disadvantage source give a normal single roll.
- A Shocked or stunned creature cannot react, and spends nothing.
- The short-rest timer does not run while any hostile is within 30 m, or during combat.
- An unknown registry row from an old client is refused by the version check before play.
- Plot-flagged and dead targets never trigger reactions.

## Validation

- GTests: the edge combination table, seeded `rollD20` keep-high and keep-low, the reaction window and `fromReaction` no-chain rule, the short-rest timer, the pool save round-trip, registry numbering in merged and standalone modes, save mapping and DC.
- Hidden-game 2-client check: one ability per primitive, with the combat logs matching on both clients. Look at the captured frames before reporting.
- Friend checks after engine changes: `tools/smoke_reone.py` (free and story) and `tools/friend_seat_bot_check.py`.
