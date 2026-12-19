---
id: ORIGIN-1
title: Character Backgrounds at the Persistent Galaxy Origin Step (SW5e Backgrounds)
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: In Progress
labels: enhancement, character, progression, factions, story, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/{origins.py,mmo_progression.py,mmo_server/daemon_arrivals.py,mmo_economy.py,story_director.py}; kotor-coop/engine/{include/reone/game/d20/sw5erules.h,src/libs/game/d20/sw5erules.cpp,include/reone/net/protocol.h,src/libs/net/protocol.cpp,include/reone/game/object/creature.h,src/libs/game/object/creature.cpp,include/reone/game/coopprogress.h,src/libs/game/coopprogress.cpp,src/libs/game/coopfree.cpp,src/libs/game/coopsession.cpp,src/libs/game/coopgame.cpp}; SW5e (sw5e.com), Backgrounds, as inspiration
commits: Phase 1 (2026-12-10); Phase 2 (pending push)
validation: "Phase 1 & Phase 2 VERIFIED (validation/2026-12-19-origin1-phase2-verification.json): C++ GTest 92+20 passed; pytest 33 passed; smoke_reone free 32/32, story 24/24, friend_seat 9/9; live tar_m02aa 5/5 (1280x720 ModMenu PNG inspected); Challenger R1 VERDICT PASS"
---

# [ORIGIN-1] Character Backgrounds at the Persistent Galaxy Origin Step (SW5e Backgrounds)

> **Approved by Ken, 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): greenlit as drafted. Each "Flag for Ken" and Open Decision below is settled as listed in #182's ruling comment: the drafted or recommended option, or SW5e's rule as written where none was drafted.

## Problem

A new Persistent Galaxy character picks a class (vanilla chargen), a species (RACE-2) and a starting world (CFG-2), but not who they were before the story starts. Factions, story traits and skills all begin at zero for everyone. SW5e backgrounds (Soldier, Smuggler, Noble and so on) give each character two skill proficiencies and a social standing. The mod already has the systems to express that; it only lacks the choice.

## Reconciliation

- **Companion side exists, not repeated:** the Player2 companion already gets a background from `persona.BACKGROUNDS` (soldier, scout, scoundrel, ten each) through `roll_sparks` with `UNREPEATED`, plus `HOMEWORLDS`. ORIGIN-1 is for player characters only.
- **Exists, reused:** the origin step of CFG-2 (`mmo_progression._open_starting_world_menu`, `_apply_starting_world`, the `origin_chosen` flag set in `sandbox_server._ensure_player`); faction standing through `factions.apply_reputation_delta` (rivals lose half of any gain automatically) and the Rank 1 threshold of 100 used by `can_access_faction_feature`; story traits in `story_director.DEFAULT_TRAITS` via `ensure_chronicle`; the remote menu (`send_remote_menu`) already used for the world pick; the per-character engine op pattern of `coopsandbox set_species`; skill values in `Creature::getSkillValue`.
- **Not duplicated:** no new faction, trait or menu system; no new equipment kits (starter kits stay by class); the proficiency table is COMBAT-2's (`d20/sw5erules`), shared with RACE-5.

## Scope & Target Functions

- `kotor_player2/origins.py` (new, pure): the background table and `apply_background(prec, background_id)` that calls `apply_reputation_delta` and adds the trait seed to the chronicle.
- `mmo_progression.py`: a background page after the world pick in the same origin flow, before `origin_chosen` is set; `sandbox_server._ensure_player`: default `background=''` for old records.
- Engine: `coopsandbox set_origin <who> <background_id>` beside `set_species` (`coopfree.cpp`); the id is stored on the creature, sent in `coopCharacterSheet` (`coopprogress.cpp`), and read by `Creature::getSkillValue` for the two proficiencies. With no call, nothing changes.

## Design & Contracts

- **Skill proficiency:** COMBAT-2's proficiency bonus (SW5e's +2 at level 1 to +6 at 17, kept at +6 above 20) on two KotOR skills. Mapping as RACE-5: Perception to Awareness, Stealth to Stealth, Persuasion / Deception / Intimidation to Persuade, Medicine to Treat Injury, Technology to Computer Use. When fewer than two of a background's SW5e skills map, the missing one is any KotOR skill the player picks (conversion: KotOR has eight skills, SW5e eighteen). A proficiency from species (RACE-5) and background on the same skill does not stack; the second becomes a free pick.
- **Standing:** +25 with one faction, a quarter of Rank 1, so no FACTION-2 induction or faction feature is skipped. Rivals react through `apply_reputation_delta` as usual.
- **Story seed:** +1 in one `DEFAULT_TRAITS` trait, which STORY-1 storylets already read.
- **Feature:** SW5e's background feature name is the label; its social effect becomes the standing above. SW5e's background feats and equipment are left out (skills already cover the feats; kits stay by class).

| Background | KotOR skills | Faction +25 | Trait |
|---|---|---|---|
| Soldier (Military Rank) | Persuade + pick | republic_fleet | honorable |
| Mandalorian (Child of Mandalore) | Persuade + pick | mandalorians | hunter |
| Bounty Hunter (Ear to the Ground) | Stealth, Persuade | hunters_lodge | hunter |
| Criminal (Criminal Contact) | Stealth, Persuade | black_vulkars | corrupt |
| Urchin (City of Secrets) | Stealth, Persuade | hidden_beks | ruthless |
| Smuggler (Careful Selection) | Stealth, Persuade | the_exchange | corrupt |
| Noble (Position of Privilege) | Persuade + pick | none (extra starting credits, Open Decision 2) | diplomat |
| Scientist (Scientific Method) | Treat Injury, Computer Use | czerka_corp | scholar |
| Spacer (Well-Traveled) | Computer Use + pick | none | diplomat |
| Insurgent (Rebel Kinship) | two of Persuade, Stealth, Computer Use | wookiee_resistance | defector |
| Force Adept (Guided by the Force) | Awareness, Persuade | none | merciful |
| Jedi (Shelter of the Faithful) | Persuade + pick | jedi_order | merciful |
| Sith (Feared) | Persuade + pick | sith_academy | ruthless |

- **Force backgrounds are flavour only:** Jedi, Sith and Force Adept grant no Force power, no Force sensitivity and no induction step. The Force still comes through play (North Star; `jedi.py` for the companion, faction inductions for players).
- **Galaxy mode only:** server modes K1, K2 and combined all offer the page; the background is chosen once, like the world, and is shown in `!story`.

## Open Decisions (Ken)

1. Local co-op and single-player story mode: no background (vanilla chargen has no page for it), or a remote-menu step there too.
2. Noble's head start: extra credits (how many), or nothing beyond skills.
3. Whether a respec (`!respec`, V070-3) may change the background.

## Acceptance Criteria

- A new Galaxy character picks a background once after the world; old characters without one keep playing and are offered the page once.
- The two proficiencies show in skill values on host and guest; standing and trait seed appear in the faction and chronicle records.
- No background skips an induction, grants a Force power, or changes companion backgrounds.

## Negative & Edge-Case Checks

- A guest cannot set or change its own background; the server and host reject it.
- Unknown background ids are refused; `set_origin` on an unknown player does nothing.
- Picking the page twice (reconnect mid-menu) applies standing and trait only once.
- Species plus background on the same skill never gives more than one proficiency bonus.

## Validation

- pytest: `origins.py` table, `apply_background` idempotence, rival deductions, menu flow, old-record migration (**Phase 1 VERIFIED** via `tests/test_origins.py`, `validation/2026-12-10-origin1-phase1-backgrounds-verification.json`), plus Phase 2 `sync_origin_to_engine`, skill-pick ModMenu pagination, `!respec confirm` clear, and arrival re-sync (`33 passed` across `tests/test_origins.py`, `tests/test_story_director.py`, `tests/test_mmo_economy_and_comlink.py`, `tests/test_dynamic_quests_and_origins.py`, `tests/test_spec_sheets.py`).
- **Phase 2 (C++ `coopsandbox set_origin`, wire sync & `Creature::getSkillValue` proficiency — VERIFIED, `validation/2026-12-19-origin1-phase2-verification.json`):**
  - GTests: `92/92` (`CoopDedicatedSessionTest.*:NetRoundTrip.*:SkillRules.*:*CunningIntellect*`) + `20/20` (`*Skill*:*origin*:*Origin*:*prog1*`), covering `CharacterSheet` Tag 2 and `GuestCharacter` Tag 6 backwards-compatible serialization, host join anti-spoof stripping, `coopsandbox set_origin` + `clear`, unknown player/background/skill rejections, SW5e proficiency scaling (`+2` Lv 1, `+3` Lv 5, `+6` Lv 17 & Lv 30 cap), non-stacking species/origin masks, negative ability modifier clamping (`WIS 8 -> -1` + prof), Free-Mode Persuade parity, vault export/import, and `respec` clearing.
  - Engine friend checks: `tools/smoke_reone.py --mode free` (`32 passed, 0 failed`), `tools/smoke_reone.py --mode story` (`24 passed, 0 failed`), `tools/friend_seat_bot_check.py` (`9 passed, 0 failed`).
  - Live hidden-game Galaxy (`tar_m02aa`, K1): `5/5 passed` driving real host + Free-Mode client (`persuade`/`repair` `+2` at Lv 1 & `+3` at Lv 5 matching on host `npc_status` and guest `coopsheet`, `!respec confirm` clearing, `bounty_hunter` re-pick without double-seeding, `1280x720` `SOLDIER: PICK SKILL (2/2)` ModMenu OpenGL capture inspected, `0` stray processes).
  - Independent Challenger R1 (`VERDICT: PASS`): `0` HIGH/MEDIUM findings (`42 passed` core GTests + `5` + `52` regression GTests; `33 passed` pytest).
