---
id: ALIGN-1
title: Light-Side Visual Stages and SW5e Force Alignment Boons (Benevolence and Corruption Tiers)
repo: kotor-unscripted
milestone: v0.9.0-physics-combat
status: In Progress
labels: enhancement, character, force-powers, graphics, d20, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{include/reone/game/companionbrain.h,include/reone/game/coopsession.h,include/reone/game/d20/forcepoints.h,include/reone/game/d20/sw5erules.h,include/reone/game/d20/tacticalabilities.h,include/reone/game/darksidecorrupt.h,include/reone/game/effect.h,include/reone/game/effect/heal.h,include/reone/game/game.h,include/reone/game/object/creature.h,include/reone/game/species.h,include/reone/net/protocol.h,include/reone/resource/k2merge.h,include/reone/scene/node/mesh.h,src/libs/game/action/castspellatobject.cpp,src/libs/game/companionbrain.cpp,src/libs/game/companionbrainrunner.cpp,src/libs/game/coopcommand.cpp,src/libs/game/coopflows.cpp,src/libs/game/coopfree.cpp,src/libs/game/coopgame.cpp,src/libs/game/coopprogress.cpp,src/libs/game/coopreplication.cpp,src/libs/game/coopsession.cpp,src/libs/game/d20/forcepoints.cpp,src/libs/game/d20/tacticalabilities.cpp,src/libs/game/darksidecorrupt.cpp,src/libs/game/effect/damage.cpp,src/libs/game/effect/heal.cpp,src/libs/game/game.cpp,src/libs/game/gui/actionbar.cpp,src/libs/game/gui/chargen.cpp,src/libs/game/gui/selectoverlay.cpp,src/libs/game/object/creature.cpp,src/libs/game/object/module.cpp,src/libs/game/species.cpp,src/libs/net/protocol.cpp,src/libs/resource/k2merge.cpp,src/libs/scene/node/mesh.cpp}; kotor-coop/kotor_player2/{mmo_chat/interactions.py,mmo_chat/party_pvp.py,mmo_server/alignment.py,mmo_server/daemon_arrivals.py,mmo_server/daemon_core.py,mmo_server/daemon_players.py,sandbox_cluster.py}; SW5e (sw5e.com), Variant Rules, Force Alignment, as inspiration
commits: Phase 1 (1c4cd20); Phase 2 (pending push on codex/galaxy-stability)
validation: "Phase 1 VERIFIED (1c4cd20, validation/2026-12-10-sw5e-host-rules-launcher-rcon-verification.json); Phase 2 VERIFIED (validation/2026-12-22-align1-phase2-verification.json): C++ GTest 213+27 passed; pytest 66 passed; smoke_reone free 32/32, story 24/24, friend_seat 9/9; live tar_m03aa 7/7 + 11x 1280x720 PNGs inspected; Challenger R2 VERDICT PASS"
---

# [ALIGN-1] Light-Side Visual Stages and SW5e Force Alignment Boons (Benevolence and Corruption Tiers)

> **Approved by Ken, 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): greenlit as drafted. Each "Flag for Ken" and Open Decision below is settled as listed in #182's ruling comment: the drafted or recommended option, or SW5e's rule as written where none was drafted.

## Problem

The dark side shows on the body (RACE-1 stages 1-4, RACE-3 eyes-only for aliens) but the light side shows nothing, and neither side gives anything beyond vanilla Force-point cost changes. SW5e's Force Alignment rule has five Benevolence and five Corruption tiers, each with a cosmetic (minor) and a mechanical (major) step. Its thresholds land exactly on RACE-1's dark stages, so the rule fits what exists.

## Reconciliation

- **Scale match:** SW5e's alignment score runs Light 100 to Dark 100. With S = (goodEvil - 50) x 2, Major Corruption I-V fall at goodEvil 40, 30, 20, 10, 0, which are RACE-1's `darkSideStageFromGoodEvil` thresholds (<=40, <=30, <=20, <=10). Major Benevolence I-V fall at 60, 70, 80, 90, 100.
- **Exists, reused:** `darkSideStageFromGoodEvil` (`species.cpp`); `transformSpeciesAndDarkSideRgba` and `CorruptionRegion::Eyeball / Skin` (`darksidecorrupt.h`); `Creature::refreshSpeciesAndDarkSideVisuals`, already called by `setGoodEvil` / `adjustGoodEvil`; `ReplicaLook.goodEvil` (`protocol.h`), so every client derives the stage with no new wire field; save types `SavingThrowType::Fear / MindAffecting / DarkSide` in `getSavingThrow`; spell alignment `Spell::goodEvil` ('G' / 'E'); `Creature::deriveMaxForcePoints`; activated rows run by `executeCustomAbility` (COMBAT-1 / FORCE-1 path) and numbered in COMBAT-2's own-row registry, which replaces the fixed `appendWave2SpellRows` table.
- **Already covered, dropped:** SW5e Major Tier IV (light powers cost 1 less, dark 1 more, and the reverse) duplicates vanilla `forceadjust.2da` goodcost / evilcost, already applied by `computeForcePowerCost` for player characters. The neutral path stays K2M_GREY (`prestige.cpp` `greySavingThrowBonus`, `waivesOppositeAlignmentSurcharge`); SW5e gives Balanced no boon. BOUNTY-1 titles (`mmo_bounties.py`: light_savior >= 90, darth <= 10, gray_sentinel 40-60) stay as they are.
- **Not duplicated:** the light stages extend the existing dark-stage function and texture pass; no second visual pipeline.

## Scope & Target Functions

- `species.cpp` / `species.h`: `lightSideStageFromGoodEvil(goodEvil)` mirroring the dark function (>= 60, 70, 80, 90; Luminous at 100).
- `darksidecorrupt.cpp`: a light branch in the same RGBA transform (eyes first; humans also skin tone); aliens eyes-only as RACE-3.
- `creature.cpp`: `refreshSpeciesAndDarkSideVisuals` picks dark or light; `edgeFor` sources from COMBAT-2 (SW5E-1, combat group) for Corruption II and III; COMBAT-2's roll hook for Benevolence II and III, under COMBAT-5's rule that only one luck-type re-roll applies to a die (Benevolence III has the same trigger as COMBAT-5's Bountiful Luck); `damage` (Protection, Invincibility, Irresistible Offense); `deriveMaxForcePoints` (Lightbringer, Deathbringer).
- `effect/heal.cpp`: halve healing from 'G' powers on Corruption III characters.
- `k2merge.cpp`: one block in COMBAT-2's own-row registry for Lay On Hands and Recovery.
- Host option `alignment_boons` (default off). Light visuals are cosmetic and always on, as today's dark visuals are.
- `kotor_player2/mmo_chat/party_pvp.py` (`_handle_align_command`): mutation refused while `alignment_boons` is on (`!align` readout allowed); Kolto Med-Station omits manual alignment rows when `alignment_boons` is on (`mmo_chat/interactions.py`).

## Design & Contracts

Conversions are COMBAT-2's: advantage and disadvantage are SW5e's two-dice rule; short rest = `RestKind::Short` (120 s out of combat); long rest = `finishRest`; limited uses are `ChargePool`s; 30 ft = 9 m; one SW5e force point = 5 KotOR FP, so SW5e's 1-point spends cost 5 FP. SW5e spends with no stated action fire automatically on the host when the character has the FP.

- **Minor tiers (visual):** SW5e rolls a save and a d4 cosmetic table. RACE-1's dark visuals are deterministic per stage, so the light side mirrors them: eyes brighten at 60, grow vivid at 70, gain a complementary colour at 80, keep it at 90, and glow faintly at 100. Voice, hair, scar and animal entries are not renderable and are dropped.

| goodEvil | SW5e major tier | KotOR form |
|---|---|---|
| 60 | Benevolence I: +1d4 to calming Persuasion for 1 FP | +2 Persuade bonus (per Open Decision 2 ruling in #182; active >= 60, drops < 60) |
| 40 | Corruption I: advantage Intimidation, disadvantage Insight | dropped: no such KotOR skills |
| 70 | Benevolence II: an ally within 9 m who fails a fear save rerolls, 1 FP | automatic reroll of a failed Fear save |
| 30 | Corruption II: advantage vs fear, disadvantage vs charm | advantage on Fear saves; disadvantage on Mind-Affecting saves that are not Fear |
| 80 | Benevolence III: an ally within 9 m who rolls a natural 1 on a save rerolls, 1 FP | automatic reroll |
| 20 | Corruption III: advantage vs dark powers; light healing halved | advantage on saves vs 'E' powers and DarkSide saves; healing from 'G' powers halved |
| 90 / 10 | Tier IV cost change | dropped (vanilla forceadjust) |
| 100 / 0 | Luminous Being / Dark Entity: one boon | rolled once by the host when first reached, kept for life, active only at 100 / 0 |

- **Tier V boons kept:** Lightbringer / Deathbringer (SW5e's +10 force points = +50 maximum FP at COMBAT-2's 1:5 ratio), Protection (an ally within 9 m: a hit of 25% or more of its maximum HP becomes 0; short-rest `ChargePool`), Invincibility (the same for yourself), Irresistible Offense (your attacks ignore damage resistance effects), Lay On Hands (action-bar row: an ally regains half its maximum HP; long-rest `ChargePool`), Recovery (the same for yourself), Power Mastery (one known first-tier dark power, chosen by the host's roll, costs 0 FP). Dropped: Immutable Defense (nothing in KotOR ignores resistance), Quick Casting (no bonus actions), Healer (no Hit Dice rests). The roll is over the kept boons only (3 light, 5 dark).
- **Who:** any creature with an alignment, including the companion (whose alignment already drifts through `profile.py`), because these are game rules. Host decides every trigger.

## Open Decisions (Ken)

1. Confirm Lightbringer / Deathbringer at +50 FP (COMBAT-2's 1:5 force-point ratio applied to SW5e's +10).
2. Benevolence I: drop, or a flat +2 Persuade.
3. Whether SW5e's minor-trait save ("you may choose to fail") should apply to the visuals of both sides instead of RACE-1's fixed stages.

## Acceptance Criteria

- Light stages render on humans (eyes and skin) and aliens (eyes only) at 60-100 and match on host and guest; dark stages are unchanged.
- With `alignment_boons` on, each kept tier works at its threshold, stops when the character drops below it, and resumes on return; the Tier V boon is the same one every time.
- With the option off, no number differs from today.

## Negative & Edge-Case Checks

- `!align` currently lets a Galaxy player set alignment to 85, 15, 50 or any value (`_handle_align_command`); with boons on it must be refused, or boons would be free.
- A creature crossing 50 never shows light and dark visuals together.
- Automatic rerolls happen once per failed roll and never spend FP the character lacks.
- Protection and Invincibility trigger on big hits, not only lethal ones, so they do not count against the one-cheat-death-per-long-rest rule.

## Validation

- **Phase 1 Delivered (Host Option & CFG-2 / CLI / RCON Plumbing, VERIFIED):** Added `SandboxServerConfig.alignment_boons` (default `False`, untouched by `SERVER_PRESETS`), Launcher Dedicated Server UI toggle `#sbxSrvAlignmentBoons`, CLI `--alignment-boons`, and RCON `set alignment_boons` / `config` reporting. Verified via `tests/test_launcher_server.py`, `tests/test_server_rcon_and_security.py`, and headless real-Chrome Playwright UI (`validation/2026-12-10-sw5e-host-rules-launcher-rcon-verification.json`).
- **Phase 2 Delivered (C++ Engine, Wire Replication & MMO `!align` / Persistence Sync, VERIFIED):** Implemented `lightSideStageFromGoodEvil` (`60..100` stages 1–5, Human skin+eyes / alien eyes-only, `setLocalMainTexture`), `alignment_boons` host flag (`SessionFlags` `alignBoons=` + `endCoopSession` reset), Benevolence I (`+2` Persuade) / II (`70` 9m Fear reroll 5 FP) / III (`80` 9m nat-1 reroll 5 FP, single-reroll-per-die), Corruption II (`30` Fear adv / non-Fear Mind-Affecting disadv) / III (`20` DarkSide/`'E'` adv + `'G'` heal halved `>= 1`), Tier V lifetime boons (`Lightbringer`/`Deathbringer` `+50 FP`, `Protection`/`Invincibility` short-rest `>=25%` big-hit block, `IrresistibleOffense`, `LayOnHands` row `346` with Action Bar & companion `allyOnly` guard, `Recovery` row `347`, `PowerMastery` tier-1 `'E'` 0 FP + level-up/awaken sync), CharacterSheet Tag 4 replication, vault stripping, `mmo_chat/party_pvp.py` `!align` guard + Kolto manual-row omission (`interactions.py`), live RCON pre-enable sync, and SQLite lifetime persistence (`alignment.py`, `daemon_players.py`).
- Verified in `validation/2026-12-22-align1-phase2-verification.json`: C++ GTests (`213` + `27` passed, `0` failed, `0` leaked mocks), `pytest` (`66` passed across `test_align1_boons.py` & integration suites), `tools/smoke_reone.py` (`free` `32/32`, `story` `24/24`), `tools/friend_seat_bot_check.py` (`9/9`), and live headless `tar_m03aa` Galaxy verification (`7/7` + 11 inspected `1280x720` PNG captures: Human & Twi'lek at `50`/`60`/`80`/`100`/`10` + Action Bar HUD slot 0).
