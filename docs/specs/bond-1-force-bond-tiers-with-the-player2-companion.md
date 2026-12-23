---
id: BOND-1
title: Force-Bond Tiers Between the Player and a Force-Using Player2 Companion (SW5e Force-Bond)
repo: kotor-unscripted
milestone: v0.10.0-conquest-and-ailive
status: Done
labels: enhancement, companions, ai, force-powers, co-op, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/{force_bond.py,mmo_mercenaries.py,profile.py,engine.py,player2.py,compiler.py,controller.py}; kotor-coop/engine/{include/reone/game/{coopsession.h,d20/sw5erules.h,object/creature.h},src/libs/game/{attack.cpp,coopfree.cpp,coopgame.cpp,action/castspellatobject.cpp,object/creature.cpp},test/game/{bond1.cpp,coopnet.cpp}}; SW5e (sw5e.com), Variant Rules, Force-Bond, as inspiration
commits: -
validation: Phase 1 (Tiers 1-3 single-player) VERIFIED (validation/2026-12-10-bond1-phase1-tiers-1-3-verification.json); Phase 2 (Tiers 5/7/8/10 Persistent Galaxy hired companions) VERIFIED (validation/2026-12-23-bond-1-phase2-hired-companions.json)
---

# [BOND-1] Force-Bond Tiers Between the Player and a Force-Using Player2 Companion (SW5e Force-Bond)

> **Approved by Ken, 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): greenlit as drafted. Each "Flag for Ken" and Open Decision below is settled as listed in #182's ruling comment: the drafted or recommended option, or SW5e's rule as written where none was drafted. Exception: the combat-boon tiers (5, 7, 8 and 10) wait on North Star companion principle 2, which only Ken can change; tiers 1-3 are cleared.

## Problem

When the Player2 companion turns out Force-sensitive and is trained (`jedi.py`), nothing in play reflects two Force users who have fought side by side for a long time. The companion's trust grows (`profile.py`), but the Force side of the relationship is flat. SW5e's Force-Bond rule gives such a pair ten tiers that grow with time spent together. Most tiers can be expressed with what the mod already has.

## Reconciliation

- **Exists, reused:** relationship state and its growth: `profile.BOND_START`, `move_bond`, `trust_by_time` (minutes together, `TRUST_TIME_MINUTES`), `fought_beside` / `trust_by_fight`, `FORCED_MIND_STEP`; loyalty bands `loyalty.band` (low / middle / high); Force status: `jedi.default_state`, `player_jedi_level(place)`, `companion_has_jedi_class(own_sheet)`; consent through the model's `willing` field, as `resolve_lesson` and `JEDI_LESSON_SCHEMA` already do; the host-command pattern of `coopawaken` (`coopgame.cpp`), reached through `ctrl.bridge` as `jedi.awaken_companion` does (`kotor_player2/engine.py` `awaken_force`); cheat-death interception in `Creature::damage` (Dark Regenerate).
- **Not duplicated:** `profile.py`'s trust/regard "bond" stays the relationship meter; the Force-Bond is a separate small state (tier, progress, uses) in a new `kotor_player2/force_bond.py`, saved in the companion profile like the `jedi` state. No new conversation system: the offer is one more row in the companion's existing menu, beside `LESSON_LABEL`.
- **Rulings honoured:** the companion always fights and the mod never steers its combat; bond effects are passive rules applied by the host engine to both bond-mates. Companion decisions come from the model reading intent, never keyword rules. North Star principle 2 ("no power the game would not give Carth") is in tension with any bond boon: flagged as Open Decision 1.
- **Ownership:** companion modules (`profile.py`, `jedi.py`, `loyalty.py`) are unclaimed in issue #155; Claude's lane is the Persistent Galaxy (Ken, 2026-12-10). The engine part touches Claude-lane files (`coopgame.cpp`, `creature.cpp`, `castspellatobject.cpp`).

## Scope & Target Functions

- `kotor_player2/force_bond.py` (new): `default_state()`, `clean_state()`, `can_offer_bond(profile, own_sheet, place)`, `progress(state, minutes_together, band)`, `tier_effects(tier)`; pure, unit-tested like `jedi.py`.
- `kotor_player2/controller.py`: the menu row, the model call (schema with `willing`, `reply`, `thought`), saving the state, and the bridge call after a tier change.
- Engine: host console command `coopbond <a> <b> <tier>` beside `coopawaken` (`coopgame.cpp`); with no call, nothing changes. Hooks: `Creature::damage` (tier 8, tier 10), `castspellatobject.cpp` (tier 7), COMBAT-2's roll hook (tier 5). Built on COMBAT-2 (SW5E-1, combat group): the reaction (`tryConsumeReaction`) for tiers 8 and 10, `ChargePool` for their uses, `RestKind::Long` (`finishRest`) for refills, save mapping and DC.

## Design & Contracts

- **Who:** both must be Force users, as SW5e requires: the player has a Force class (`player_jedi_level > 0`) and the companion is awakened with a Jedi class. One bond per creature.
- **Forming:** the player picks the menu row. SW5e lets the target simply accept (choose to fail the save). Here the model decides `willing` from the conversation and the companion's life. If unwilling, the player may insist once: the companion rolls a Will save (SW5e's Charisma save) against the player's DC on COMBAT-2's engine scale (10 + level/2 + Wisdom or Charisma modifier). A forced bond also costs trust (`FORCED_MIND_STEP`) and marks the bond unwilling (Open Decision 2 sets its dark-side cost).
- **Growing:** SW5e needs one week times the tier being reached (tier 2 = 2 weeks, tier 3 = 3 more). One SW5e week becomes one hour of play together within bond distance (Ken tunes the unit), counted from the same minutes `trust_by_time` already counts. Progress pauses while `loyalty.band` is low.
- **Bond distance** (SW5e 10 ft, 30 ft, 300 ft, 1 mile, then farther): 3 m, 9 m, 90 m, then the same area for tiers 4-5 and anywhere on the server from tier 6.
- **Breaking:** SW5e's Charisma save against the tier DC (13, 14, 15, 16, 17, 19, 20, 21, 22, 23) lowers the tier by one on success; here the companion can ask to break it (model `willing=false` on a later check-in) and the player can choose to.

| Tier | SW5e feature | KotOR form |
|---|---|---|
| 1 | Always know where the other is | the companion's briefing gets the player's place and direction even out of sight |
| 2, 6 | Speak at any distance; telepathy at 6 | the player's lines reach the companion within bond distance (verify the controller's current hearing rule first) |
| 3 | Sense each other's emotions | code-computed facts (player HP, recent losses, alignment drift) in the briefing; the model may voice them |
| 4 | Pass items | dropped: the party inventory is already shared |
| 5 | Reroll a die when attacking with advantage from the other's Help | KotOR has no Help action; proposed: when both attack the same target in a round, one missed attack roll may be rerolled once per round (Open Decision 1) |
| 6 | Cast powers from the other's position | dropped: needs a new targeting model |
| 7 | Self-only powers also affect the other | a self-target Force power cast by one also applies to the other within bond distance |
| 8 | Reaction: 0 HP to 1 HP, once per long rest for the pair | automatic, spends the other bond-mate's reaction; counts as the creature's one cheat-death per long rest (shared with FORCE-1 Dark Regenerate and RACE-5 Second Heart) |
| 9 | Give the other an extra turn | dropped: KotOR rounds are real-time, there are no turns to give |
| 10 | Reaction: share damage (both take the halved hit) or share healing | automatic on a hit of 25% or more of the target's maximum HP while the other has the higher HP share; spends the reaction; uses = both bond-mates' Wisdom or Charisma modifiers combined (minimum 1), a long-rest `ChargePool` |

Conversions are COMBAT-2's: one reaction per 3 s round, fired automatically by the host because KotOR has no reaction prompt; long rest = `finishRest` from either rest path.

## Open Decisions (Ken)

1. North Star principle 2: allow combat boons (tiers 5, 7, 8, 10) at all, or keep the bond to tiers 1-3 (knowledge and voice only).
2. Cost of forcing an unwilling bond: SW5e says it risks dark-side corruption but gives no number. Proposed: the player's alignment moves 10 toward dark when forced, through the existing `set_alignment` path.
3. Survey question 6: only the Player2 companion, or also two friend-seat players who are both Force users.
4. The play-time unit for one SW5e week.

## Acceptance Criteria

- An eligible pair can form a bond only through the menu row; the model's `willing` decides consent; the state survives restart and reconnect.
- Tiers rise with play time together at the configured unit and pause in the low loyalty band; each kept tier's effect works in a hidden game with Player2 answering.
- With no `coopbond` call, engine behaviour is identical to today.

## Negative & Edge-Case Checks

- A non-Force companion, or a player without a Force class, never sees the row.
- No tier effect makes the companion hold back, pick targets or retreat; the engine's combat AI is untouched.
- Tier 8 never fires if either bond-mate already used a cheat-death this long rest; tier 10 cannot loop between the two.
- Effects stop outside bond distance and resume inside it.

## Validation

- pytest for `force_bond.py` (eligibility, progress maths, band pause, breaking) and the controller flow with Player2 answering (not a scripted stand-in), on the model Ken names. **Phase 1 (cleared Tiers 1-3: location, distant voice, emotion/condition/drift sense, forced `-10` shift & Will saves) VERIFIED** via `tests/test_force_bond.py` and live-LLM probe (`validation/2026-12-10-bond1-phase1-tiers-1-3-verification.json`).
- **Phase 2 (Tiers 5, 7, 8, 10 combat boons & C++ `coopbond` / `coopsandbox bond`) VERIFIED** under Ken's 2026-12-13 ruling: single-player Player2 companions remain strictly at Phase 1 (`MAX_CLEARED_TIER = 3`, `combat_boons = ()`, zero `coopbond` calls), while Persistent Galaxy hired Force companions (`kotor_player2/mmo_mercenaries.py`) auto-bond with Force-using owners (1-bonded-merc cap), advance through Tiers 1-10 with distance gating, and activate C++ Tiers 5 (coordinated miss reroll once/round), 7 (personal self-only Force power mirroring via `k_sp1_generic`), 8 (cheat death `0 -> 1 HP` once/long rest shared across mates using partner's reaction), and 10 (damage `>= 25%` max HP split onto higher-HP% partner & healing split onto lower-HP% partner via transient `force_bond_share` long-rest pool, excluded from vault exports). Verified via `engine/test/game/bond1.cpp`, `CoopDedicatedSessionTest.sandbox_bond*`, full C++ `tests.exe`, `tests/test_force_bond.py`, `tests/test_mmo_mercenaries.py`, live 1920x1080 hidden-game checks, and `smoke_reone` (`free`/`story`) + `friend_seat_bot_check` (`validation/2026-12-23-bond-1-phase2-hired-companions.json`).
