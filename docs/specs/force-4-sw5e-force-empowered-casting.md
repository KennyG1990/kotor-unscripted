---
id: FORCE-4
title: SW5e Force-Empowered Casting for Consulars (Paid Power Modifiers on computeForcePowerCost, Toggled in the Vanilla Action Bar)
repo: kotor-unscripted
milestone: v0.9.0-physics-combat
status: In Progress
labels: enhancement, combat, force-powers, d20, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{include/reone/game/{d20/forcepoints.h,d20/forms.h,d20/spell.h,object/creature.h},src/libs/{game/{d20/forcepoints.cpp,d20/tacticalabilities.cpp,action/castspellatobject.cpp,gui/actionbar.cpp,object/creature.cpp},resource/k2merge.cpp}}, kotor-coop/kotor_player2/build.py; SW5e (sw5e.com), Consular class (Force-Empowered Casting and Force-Empowered Castings), as inspiration
commits: -
validation: VERIFIED on codex/galaxy-stability (GTest 4343 passed / 13 skipped / 0 failed; Force4/Empower 12/12 x10; K2Merge/K2Forms 26/26; pytest 82/82; live 2-client 4/4 + 3 PNGs; SMOKE_FREE 32/32; SMOKE_STORY 24/24; FRIEND_SEAT 9/9; Challenger R3 VERDICT CLEAN)
---

# [FORCE-4] SW5e Force-Empowered Casting for Consulars

> **Approved by Ken, 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): greenlit as drafted. Each "Flag for Ken" and Open Decision below is settled as listed in #182's ruling comment: the drafted or recommended option, or SW5e's rule as written where none was drafted.

## Problem

KotOR's Consular differs from other Jedi mainly by having more FP. SW5e's consular can pay extra Force points to bend a power: longer range, longer duration, a harder save, a faster cast, or a second target. This gives the caster class a choice on each cast, using the cost system KotOR already has.

## Reconciliation

SW5E-17 verdict: **NEW**, built into the existing cost path:

- `Creature::forcePowerCost` → `computeForcePowerCost(spell, ForcePowerPayer, forceAdjust)`, with `canAffordForcePower` and `spendForcePoints`. FORMS-1's Force Potency and Mastery already add +20% through `ForcePowerPayer::formMultiplier`. This spec adds one flat surcharge field next to it. There is no second cost function.
- FORMS-2's action-bar toggle handling (`actionbar.cpp`, the `userType` check used for forms) is reused for the option toggles, so there are no hotkeys.
- `CastSpellAtObject` already has an instant-cast path (`_instant`) and resolves `Spell::range` before casting.
- COMBAT-2 supplies the SW5e-point → FP conversion, power level (`pips` for vanilla rows), edge on saves and concentration.

## Scope & Target Functions

- `forcepoints.h/.cpp`: `ForcePowerPayer::empowerSurcharge` (flat FP added after `formMultiplier`, so Potency does not inflate it).
- `castspellatobject.cpp`: apply the armed option. Distant scales range, Quickened takes the `_instant` path, Twinned queues a second target, Heightened sets a one-save disadvantage.
- `creature.cpp` save path: Heightened's disadvantage on the first save against that cast (COMBAT-2 edge).
- Effect application: Extended doubles durations of effects created by that cast. The cast is tagged by spell id plus cast serial, as `applyTaggedTempEffect` does.
- `gui/actionbar.cpp`: option toggle rows with their own user type, using the FORMS-2 toggle path.
- Registry rows (COMBAT-2): one feat per option, plus one toggle spell row per option.

## Design & Contracts

**Who (SW5e Consular table).** Jedi Consular: 2 options known at level 2, 3 at 9, 4 at 17. **Flag for Ken:** do Jedi Master / Sith Lord prestige levels count? Options are feat picks in the vanilla level-up screen.

**Use.** Each known option is a toggle row in the vanilla action bar. While it is armed, the next Force power that qualifies pays the surcharge and gets the option, and the toggle then disarms. One option per cast (SW5e), except Seeking and Refocused, which SW5e lets combine with another. Not enough FP for power plus surcharge: the vanilla "not enough Force points" refusal, and nothing is spent.

**Options kept (SW5e costs; 1 SW5e point = 5 FP by COMBAT-2):**

- **Distant** (+5 FP). Doubles the power's range. Touch-range powers reach 9 m (30 ft).
- **Extended** (+5 FP). Doubles the duration of a power lasting 30 s or more (SW5e: 1 minute or more, converted by COMBAT-2).
- **Heightened** (+15 FP). One target makes its first save against this cast with disadvantage.
- **Quickened** (+10 FP). The power casts instantly without using the caster's round (SW5e: action → bonus action), the way FORCE-1 instant rows do.
- **Twinned** (+5 FP × power level; +5 for a 0-FP power, SW5e's at-will case). A single-target power that is not self-only hits a second target in range, with its own save.
- **Lingering** (+15 FP, concentration powers only, COMBAT-2). After concentration breaks, the effect lasts 6 s more.
- **Refocused** (+10 FP, combinable). Spends the reaction to pass one concentration save automatically.
- **Seeking** (+10 FP, combinable). Re-rolls a missed attack roll for a power that makes one. Which vanilla powers roll attacks is unverified.

**Dropped.** Careful: KotOR's hostile area powers already skip allies. Pinpoint would require rewriting each area power's script into an attack. Improved re-rolls individual damage dice, which vanilla powers roll inside their NWScript impact scripts, where the engine cannot pick out single dice. It stays dropped unless a hook is found.

**Vanilla powers.** Their effects come from NWScript impact scripts. Range, the instant path and second-target queuing are engine-side and safe. Extended and Heightened depend on tagging the cast's effects and saves, and must be proved on the vanilla powers Stun, Choke, Drain Life, Fear and Affliction before release.

**Companion and co-op.** Host-authoritative. The guest's toggles are commands to the host, like other action-bar uses. The companion's build skips these feats by default, because arming toggles would mean the mod steering its combat. **Flag for Ken.** The friend co-op path gets no new commands beyond the ordinary spell use.

## Acceptance Criteria

- A Consular gets 2/3/4 option picks at 2/9/17. Each option charges exactly its surcharge on top of the existing cost, including Potency.
- Distant, Quickened and Twinned work on vanilla single-target powers. Heightened gives exactly one disadvantaged save.
- Extended doubles the durations of qualifying powers and no others.
- An armed toggle disarms after use or when toggled off, and shows its state in the action bar like a form toggle.

## Negative & Edge-Case Checks

- Twinned on an area or self power does nothing and costs nothing.
- Two non-combinable options cannot be armed together. Arming the second disarms the first.
- Quickened cannot be used on a power that is already instant.
- An option that cannot apply to the power being cast leaves the toggle armed and costs nothing.
- The surcharge is never reduced by `waiveOppositeSurcharge` or `charismaModifier` rules.

## Validation

- GTests: surcharge ordering with `formMultiplier`, each option's qualification test, Twinned's level cost from `pips`, Extended tagging, Heightened single-save edge, toggle arm and disarm.
- Hidden-game check: a host Consular casts Twinned Stun and Distant Choke. The guest sees both targets affected. Look at the captured frames before reporting.
- Friend checks after engine changes: `tools/smoke_reone.py` (free and story) and `tools/friend_seat_bot_check.py`.
