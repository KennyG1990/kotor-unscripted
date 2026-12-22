---
id: PROG-2
title: Destiny and Destiny Points for Player Characters (SW5e Destiny, Earned Through STORY-1 Deeds)
repo: kotor-unscripted
milestone: v0.9.0-dynamic-quests
status: In Progress
labels: enhancement, story, progression, combat, quests, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/{destiny.py,story_director.py,sandbox_server.py,mmo_progression.py,mmo_chat/interactions.py,mmo_server/daemon_arrivals.py,mmo_server/daemon_core.py}; kotor-coop/engine/{include/reone/game/coopsession.h,include/reone/game/d20/sw5erules.h,include/reone/game/d20/tacticalabilities.h,include/reone/game/effect/damage.h,include/reone/game/object/creature.h,include/reone/net/protocol.h,include/reone/resource/k2merge.h,src/libs/game/action/castspellatobject.cpp,src/libs/game/attack.cpp,src/libs/game/companionbrainrunner.cpp,src/libs/game/coopcommand.cpp,src/libs/game/coopfree.cpp,src/libs/game/coopprogress.cpp,src/libs/game/coopsession.cpp,src/libs/game/d20/tacticalabilities.cpp,src/libs/game/effect/damage.cpp,src/libs/game/gui/actionbar.cpp,src/libs/game/gui/selectoverlay.cpp,src/libs/game/object/creature.cpp,src/libs/game/object/module.cpp,src/libs/net/protocol.cpp,src/libs/resource/k2merge.cpp}; SW5e (sw5e.com), Variant Rules, Destiny, as inspiration
commits: Phase 1 (2026-12-10); Phase 2 (pending push)
validation: "Phase 1 & Phase 2 VERIFIED (validation/2026-12-22-prog2-phase2-verification.json): C++ GTest 114+24+23 passed; pytest 42 passed; smoke_reone free 32/32, story 24/24, friend_seat 9/9; live tar_m03aa 9/9 (2x 1280x720 PNGs inspected); Challenger R1 VERDICT PASS"
---

# [PROG-2] Destiny and Destiny Points for Player Characters (SW5e Destiny, Earned Through STORY-1 Deeds)

> **Approved by Ken, 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): greenlit as drafted. Each "Flag for Ken" and Open Decision below is settled as listed in #182's ruling comment: the drafted or recommended option, or SW5e's rule as written where none was drafted.

## Problem

STORY-1 records what a Persistent Galaxy character does (deeds, traits, acts, nemeses), but those choices never pay off in a fight. SW5e's Destiny rule ties a character to a long goal: moving toward it earns a single Destiny Point that can turn one roll; moving away from it costs the point or hands one to the enemy; fulfilling it gives a permanent reward. The deed record that would drive this already exists.

## Reconciliation

- **Exists, reused:** deeds and traits (`story_director.record_deed`, `ensure_chronicle`, `DEFAULT_TRAITS`, nemesis states), the player record (`sandbox_server._ensure_player`), the remote menu used by the origin flow (`mmo_progression`), the engine event channel back to the server (`coopsandbox poll_events`), activated rows run by `executeCustomAbility` (COMBAT-1 / FORCE-1 path) and numbered in COMBAT-2's own-row registry, which replaces the fixed `appendWave2SpellRows` table, ability increases as PROG-1 grants them.
- **Built on COMBAT-2 (SW5E-1, combat group), not rebuilt:** advantage and disadvantage as SW5e's two-dice rule, registered through `Creature::edgeFor` and rolled by `rollD20` in `computeAttack` and `rollSavingThrow[Versus]`; the 1:5 force-point conversion; the own-row registry. COMBAT-2's roll hook is not needed: Destiny only sets an edge.
- **Overlaps to settle (Open Decision 3):** PROG-1 Stroke of Luck and COMBAT-5's luck feats (SW5E-10: Lucky, Bountiful Luck) also turn rolls. Under COMBAT-2 several advantage sources count as one, so Destiny never stacks with another advantage on the same roll.
- **Rulings honoured:** code decides when a deed moves a character toward or away from a destiny; Player2 only writes the scene ("dice decide, model writes the scene"). No new hotkey: spending is one row on the vanilla action bar.

## Scope & Target Functions

- `kotor_player2/destiny.py` (new, pure): the destiny table, `deed_effect(destiny_id, deed_kind, outcome)` returning toward / away / none, `award()`, `penalise()`, `fulfil()`.
- `story_director.record_deed`: after the deed is recorded, call `destiny.deed_effect` and update `prec['destiny']` (`id`, `point`, `enemy_point`, `final`, `fulfilled`).
- `mmo_progression.py`: a "Choose a destiny" remote-menu entry (any time after level 3; SW5e says characters need time to find one), or a secret destiny assigned by the story director if the player asks for one.
- Engine: `coopsandbox destiny <who> <point 0|1> <enemy 0|1> <final 0|1>` beside the other ops in `coopfree.cpp`; inert unless called. One own spells.2da row "Call on Destiny"; the spend is reported through `poll_events` so the server clears the point.

## Design & Contracts

- **One point, no stockpile** (SW5e): a character has a Destiny Point or not.
- **Earning:** a deed that clearly moves toward the destiny gives the point. A deed that moves away removes it; with no point to lose, the enemy gains one (the next hostile attack roll against that character, within the next fight, has advantage). Moving toward the destiny again first clears the enemy's point.
- **Spending** (no action in SW5e; one action-bar row here, target decides the effect, 6 s window):
  - on yourself: your next attack roll or saving throw has advantage;
  - on an enemy: its next attack roll or saving throw has disadvantage;
  - on an ally within 1.5 m (SW5e "within your reach"): its next hit lands on you instead.
  - SW5e's "act out of turn" is dropped (KotOR rounds are real-time). SW5e's "gain 2 of a class resource" becomes 2 SW5e force points = 10 KotOR FP for Force users (COMBAT-2 ratio; Open Decision 2 on how to offer it without a second row). Non-Force characters have no such resource in KotOR.
- **Final destiny:** when the story director marks the climactic encounter (for example the final confrontation with the character's nemesis), the point is not spent on use; once per round.
- **Destinies and rewards (SW5e names and numbers):** Champion (+2 Charisma), Corruption (+1 to two abilities), Destruction (+2 to one ability), Discovery (+1 to all saves), Education (proficiency bonus on one skill), Liberation (+1 to all saves), Redemption (+2 Wisdom), Rescue (+1 to two abilities). Creation is dropped (two actions in one round has no KotOR form). Each maps to deed kinds STORY-1 already records (`faction_inducted`, `faction_defected`, `righteous_conviction`, `bribed`, `false_verdict`, `light_cleanse`, `dark_siphon`, `spared_thief`, `executed_thief`, `peace_brokered`, `nemesis_defeated`, `meaningful_quest`); for example `peace_brokered` moves toward Champion, `dark_siphon` toward Corruption and away from Redemption, `nemesis_defeated` toward Destruction, `spared_thief` toward Redemption. Rescue, Liberation and Discovery have no matching deed kind yet; they wait for STORY-1 or quest work to record one (Open Decision 5).
- **Who:** player characters, each with their own point (friend-seat players included). Companions have no destiny (Open Decision 1).
- **Host authority:** the server owns the point; the engine only applies a spend the server allowed, and reports it.

## Open Decisions (Ken)

1. Companions: no destiny (SW5e frames it as the heroes'), or the companion may receive one from its own life; and whether companion moments may give the player a point (the survey's idea, decided by code, never by the model).
2. The 10 FP spend: a second row, or a context rule (self-target while out of combat).
3. Overlap with PROG-1 Stroke of Luck and COMBAT-5 luck feats: keep all, or limit to one roll-turning effect per round.
4. Party pool instead of one point each (the survey's first idea), or SW5e's one-per-character.
5. Destinies without a matching deed kind (Rescue, Liberation, Discovery): hold them back, or add deed kinds in STORY-1.

## Acceptance Criteria

- A Galaxy character can take a destiny, earn and lose the point through real deeds, spend it once in each of the three ways, and see the effect on host and guest.
- Fulfilling a destiny applies its permanent reward once and survives restart.
- With no destiny, nothing differs from today; without a `destiny` op call, the engine row does nothing.

## Negative & Edge-Case Checks

- A guest cannot give itself a point or spend one it lacks; the host and server reject it.
- Spending never stacks with a second spend in the same 6 s window.
- The ally-protection spend fails if the ally is farther than 1.5 m or dead; the point is kept.
- Reconnecting mid-window does not refund or double the spend.

## Validation

- pytest: `destiny.py` tables, award, penalty, enemy point, 6 s spend window, final destiny, fulfil-once, `record_deed` & Comlink/ModMenu integration (**Phase 1 VERIFIED** via `tests/test_destiny.py`, `validation/2026-12-10-prog2-phase1-destiny-verification.json`), plus Phase 2 `sync_destiny_to_engine`, `poll_events` (`destiny_spend` / `destiny_enemy_consumed`), arrival re-sync, fulfillment reward idempotence, and `netstatus` `forceUser`/`maxFp` fallback (`42 passed` across `tests/test_destiny.py`, `tests/test_story_director.py`, `tests/test_origins.py`, `tests/test_dynamic_quests_and_origins.py`, `tests/test_mmo_economy_and_comlink.py`, `tests/test_spec_sheets.py`).
- **Phase 2 (C++ `coopsandbox destiny`, `Call on Destiny` `344` & `Destiny: Channel Force` `345`, combat hooks, Tag 3 sync & server integration — VERIFIED, `validation/2026-12-22-prog2-phase2-verification.json`):**
  - GTests: `114/114` (`K2Merge.*:NetRoundTrip.*:CoopDedicatedSessionTest.*:Combat6.*:SkillRules.*:K2Prestige.*`), plus independent Challenger runs `24/24` (`*prog2*:*Prog2*:*destiny*:*Destiny*:*Combat6*:*Prog1*`) and `23/23` (`CoopCompanionCombatTest.*:K1HUD.*`), covering `k2merge` rows `344..345`, `CharacterSheet` Tag 3 bounds/round-trip, host join anti-spoof stripping, vault byte-stability (`writeAttributes` & `hostApplyDestinyToGuest` omitting Destiny spells from `GuestCharacter::spells`), `statusJson` `forceUser`/`maxFp` telemetry, Self Advantage, Enemy Disadvantage, 1.5 m Ally Hit Intercept, +10 FP Force-only gate, Enemy Point attack consumption, 6 s window + mid-window reconnect persistence, Final Destiny cooldown, and permanent fulfillment rewards.
  - Engine friend checks: `tools/smoke_reone.py --mode free` (`32 passed, 0 failed`), `tools/smoke_reone.py --mode story` (`24 passed, 0 failed`), `tools/friend_seat_bot_check.py` (`9 passed, 0 failed`).
  - Live hidden-game Galaxy (`tar_m03aa`, K1): `9/9 passed` driving real host + two headless Free-Mode clients (`CHOOSE DESTINY (1/2)` `1280x720` ModMenu capture & `Champion` pick, client `cooppower 344` Self Advantage / Enemy Disadvantage / `<=1.5 m` Ally 25-dmg Intercept with `1280x720` `"DESTINY INTERCEPT!"` HUD capture, `cooppower 345` +10 FP after Lv 8 Force promotion, `taunt` hostile attack consuming `enemy_point`, ENet `coopleave`/`coopjoin` mid-window reconnect preserving spent point & `5.43 s` window, Final Destiny retention, and `+2 CHA` Champion fulfillment across cluster reboot with `cluster.db` integrity `ok` and zero vault holds; `0` stray processes).
  - Independent Challenger R1 (`VERDICT: PASS`): `0` HIGH/MEDIUM findings (`2` non-blocking LOW observations noted in AAR).
