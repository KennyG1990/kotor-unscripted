---
id: RACE-5
title: Gameplay Traits for the 23 Playable Species (SW5e Species Traits, Host Option)
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, character, combat, d20, co-op, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{include/reone/game/species.h,src/libs/game/species.cpp,src/libs/game/attack.cpp,src/libs/game/object/creature.cpp,src/libs/game/d20/attributes.cpp,src/libs/game/d20/tacticalabilities.cpp,src/libs/game/effect/poison.cpp,src/libs/resource/k2merge.cpp}; SW5e (sw5e.com), Species (Player's Handbook and Expanded Content species traits), as inspiration
commits: -
validation: Phase 1 host option + Phase 2 C++ speciesTraits, 4 ownSpells rows (358-361), 4,418 C++ tests (37x3 shuffle), 42 Python tests, live 2-client OpenGL 1080p combat probe, smoke_reone free/story, and friend_seat_bot_check VERIFIED (validation/2026-12-22-race-5-phase2-verification.json)
---

# [RACE-5] Gameplay Traits for the 23 Playable Species (SW5e Species Traits, Host Option)

> **Approved by Ken, 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): greenlit as drafted. Each "Flag for Ken" and Open Decision below is settled as listed in #182's ruling comment: the drafted or recommended option, or SW5e's rule as written where none was drafted.

## Problem

RACE-1 to RACE-4 made 23 species playable, synced and portrayed, but they are cosmetic only: `SpeciesSpec` (`species.h`) has no gameplay fields, so a Wookiee and a Bith fight the same. SW5e gives every one of these species a small set of traits. Using them (with SW5e's numbers, converted only where KotOR's scale differs) makes species a real choice without new UI.

## Reconciliation

- **Exists, reused:** species identity is `Creature::speciesLook().speciesId` (RACE-1), already replicated in `ReplicaLook` / `GuestCharacter` (RACE-2) and set by `coopsandbox set_species` (`coopfree.cpp`). Hit points: `CreatureAttributes::getPermanentMaxHitPoints` (already adds Toughness and K2 Wookiee Endurance per level). Defense: `Creature::getDefense`. Saves: `Creature::getSavingThrow` (typed by `SavingThrowType::Poison / Disease / Sonic`). Unarmed: `computeUnarmedDamage` / `getUnarmedDamageDie` (`attack.cpp`). Poison: `PoisonEffect::onApply` (Fortitude vs poison) and `PoisonEffect::dose`. Skills: `Creature::getSkillValue`. Activated rows run through `executeCustomAbility` (`tacticalabilities.cpp`), the COMBAT-1 / FORCE-1 path. Proficiency feats are vanilla feat.2da rows granted through `coopsandbox perk`.
- **Built on COMBAT-2 (SW5E-1, drafted by the combat group), not rebuilt:** advantage and disadvantage (`Creature::edgeFor`, `rollD20`), the reaction (`tryConsumeReaction`, `fromReaction`), the rest signal (`RestKind::Short` = 120 s out of combat, `RestKind::Long` = `finishRest`), limited uses (`ChargePool`), save mapping, DC (10 + level/2 + ability modifier), the proficiency table, units, and the own-row registry (spells.2da rows from 312). Adding a die to a roll before its outcome (Defiant, Saving Face) uses COMBAT-2's roll hook.
- **Cheat-death:** Zabrak Second Heart uses the same interception as Dark Regenerate in `Creature::damage` (`creature.cpp`, `_darkRegenCheatUsed`), under one rule: at most one cheat-death per creature per long rest across all sources (FORCE-1 Dark Regenerate, this trait, BOND-1 tier 8).
- **Not duplicated:** no second species registry (traits are a pure lookup keyed by `speciesId`); no new wire field (traits derive from the synced species and are computed on the host); K2's Wookiee feats (`k2feats::reduceDamage`, Wookiee Endurance) stay class feats and stack with the species trait, as SW5e species traits stack with feats.

## Scope & Target Functions

- New pure module `engine/include/reone/game/d20/speciestraits.h` / `src/libs/game/d20/speciestraits.cpp` in the `k2feats` style: `speciesTraits(speciesId)` returns a plain struct (unarmed die, finesse, natural Defense floor, HP per level, save edges by `SavingThrowType`, skill proficiencies, proficiency feats, activated rows). No game state.
- `attributes.cpp` `getPermanentMaxHitPoints`; `creature.cpp` `getDefense`, `edgeFor` sources, `getSkillValue`, `damage` (Second Heart); `attack.cpp` `getUnarmedDamageDie`, the critical-damage path (Savage Attacks), the first-hit path (Surprise Attack); `effect/poison.cpp` `dose` (halved poison damage).
- `k2merge.cpp`: one block in COMBAT-2's own-row registry for the activated rows.
- `tacticalabilities.cpp`: sibling `speciesAbilitiesDue(speciesId)` called where `abilitiesDue` is called (`coopfree.cpp`, `coopprogress.cpp`, `gui/chargen.cpp`), and `executeCustomAbility` cases for the new rows.
- Host option `species_traits` (default off) in the co-op/server rules (CFG-2 rules UI). Off means species stay cosmetic exactly as today.

## Design & Contracts

Conversions are COMBAT-2's: advantage and disadvantage are SW5e's two-dice rule; one turn = one 3 s round; "until the end of its next turn" = 6 s; 5/10/15/30 ft = 1.5/3/4.5/9 m. Skill proficiency adds COMBAT-2's proficiency bonus (+2 at level 1 to +6 at 17 and above) to a mapped KotOR skill: Perception to Awareness, Stealth to Stealth, Persuasion / Deception / Intimidation to Persuade, Medicine to Treat Injury, Technology to Computer Use. Hit Dice pools are capped at 20 (SW5e's top level).

| Trait (SW5e value) | Species | KotOR form |
|---|---|---|
| Unarmed 1d4, finesse | Twi'lek, Mirialan, Rattataki, Zabrak | replaces `getUnarmedDamageDie`; Dex for unarmed attack and damage if higher; Unarmed Specialist dice still add |
| Unarmed 1d6 (finesse for Echani, Cathar) | Echani, Cathar, Rakata | as above |
| Claws 1d4 | Wookiee, Trandoshan | as above, no finesse |
| Natural armour 13 + Dex | Wookiee, Weequay | Defense floor while unarmoured or in light armour; the higher value applies, no stacking |
| Natural armour 12 + Dex | Trandoshan, Gand | as above |
| +1 HP per level | Zabrak, Gran | in `getPermanentMaxHitPoints`; stacks with Toughness |
| Advantage vs poison (and disease), resist poison | Twi'lek (both), Devaronian, Gand | advantage on Poison (Disease) saves; poison HP damage halved |
| Second Heart: 0 HP to 1 HP, once per long rest | Zabrak | long-rest `ChargePool`; cheat-death rule above |
| Surprise Attack +2d6, once per combat | Mirialan, Rattataki | first hit on a creature not yet in combat (`!isInCombat()`) |
| Savage Attacks | Weequay | melee critical rolls one weapon die once more |
| Regenerative (reaction, spend a Hit Die) | Trandoshan, Gand | the reaction, when damaged but not dropped: heal one class hit die + Con modifier; pool = level (max 20), half back per long rest |
| Saving Face (+allies seen within 9 m, max +5) | Trandoshan | after a missed attack or failed save, if the bonus turns it into a success; short rest |
| Defiant (+1d4 to own or ally roll) | Human | the first failed attack or save within 9 m that 1d4 could turn; short rest |
| Leonine Agility (double speed for the turn) | Cathar | action-bar row: double move speed for 3 s; usable again after standing still for one 3 s round |
| Aggressive (bonus action: move toward a foe) | Tusken, Aqualish | action-bar row: double move speed toward the current target for 3 s; once per round |
| Fearsome Roar (fear, once per day) | Tusken | vanilla Fear (K1 spells.2da row 16) once per long rest |
| Ink Cloud (3 m cone, Con save, blinded) | Quarren | action-bar row: Fortitude save at COMBAT-2's DC or blinded 6 s; uses = proficiency bonus per long rest |
| Martial proficiencies | Chiss, Echani, Tusken, Weequay | vanilla Armor / Weapon Proficiency feats (KotOR proficiencies are weapon classes, not single weapons) |
| Skill proficiencies | per species (Persuade, Stealth, Computer Use; Human one of choice) | proficiency bonus on the mapped skill |
| Sonic Sensitivity | Bith | disadvantage on Sonic saves (Open Decision 2) |

Dropped, with reason: darkvision, climb, swim, amphibious, breath, terrain (KotOR has no such rules); languages, tools, Lore, Insight, Piloting, Survival, Performance (no KotOR skill); Echani Art and other information-only traits; Powerful Build (no encumbrance); Rakata Cannibalize; Miraluka Force-Sensitive and Force Sight (the Force comes through play: North Star; `jedi.py`); conditional senses KotOR cannot tell apart (hearing or smell only).

Co-op: the host decides every proc and holds the pools; guests see results through existing replication. Companions: traits are game rules and apply to any creature with a species, including a companion that has one ("Companions are mostly human", Ken 2026-12-10). The engine's own combat AI decides whether a companion uses an activated row, as it does for COMBAT-1 rows; `kotor_player2/` never steers it.

## Open Decisions (Ken)

1. Ability score increases (SW5e +2/+1 per species): apply at character creation, or leave out.
2. Drawbacks: Rakata Force-Insensitive and Tusken Tech-Impaired (survey question 2), and Bith Sonic Sensitivity.
3. Tech Resistance (Chiss, Devaronian, Duros) and Rakata Adaptive Resilience: dropped while KotOR has no tech powers; if GEAR-1 (tech gadgets) lands, they give advantage on saves against gadget rows, and Tusken Tech-Impaired blocks gadget rows.
4. Whether the option is per server or per character slot.

## Acceptance Criteria

- With the option on, each table row works for its species in solo, host and guest; with it off, no number differs from today.
- Activated rows show in the vanilla action bar only for the right species, with icons and names, in merged and plain-KotOR modes.
- Second Heart never fires in the same long rest as another cheat-death source on that creature.

## Negative & Edge-Case Checks

- Unknown or empty `speciesId` gives no traits; changing species with `set_species` or RACE-2 chargen recomputes HP and Defense without stacking.
- Natural armour gives nothing in medium or heavy armour; it never adds to armour Defense.
- A guest cannot trigger or refill a trait use itself; the host rejects it.
- Old builds are refused by `coopBuildVersion` once the registry block ships.
- Fixed-attire species (RACE-1 `Tier2FixedAttire`): confirm what "unarmoured" means for them before natural armour ships.

## Validation

- **Phase 1 Delivered (Host Option & CFG-2 / CLI / RCON Plumbing, VERIFIED):** Added `SandboxServerConfig.species_traits` (default `False`, untouched by `SERVER_PRESETS`), Launcher Dedicated Server UI toggle `#sbxSrvSpeciesTraits`, CLI `--species-traits`, and RCON `set species_traits` / `config` reporting. Verified via `tests/test_launcher_server.py`, `tests/test_server_rcon_and_security.py`, and headless real-Chrome Playwright UI (`validation/2026-12-10-sw5e-host-rules-launcher-rcon-verification.json`).
- **Phase 2 Delivered (C++ Engine, 23 Playable Species Traits, 4 OwnSpells Rows 358–361, & Daemon Sync, VERIFIED):** Implemented `engine/include/reone/game/d20/speciestraits.h` & `engine/src/libs/game/d20/speciestraits.cpp` covering all 23 playable species (`Tier1BodySwap` + `Tier2FixedAttire`), `+2/+1` ASIs (including Human highest-two), Zabrak/Gran `+1 HP/lvl`, Natural Armor `12/13+Dex` floor without stacking, unarmed dice & finesse, proficiency feats, Poison/Disease/Sonic/Tech-gadget save edges, halved Poison HP damage, Weequay `Savage Attacks`, Mirialan/Rattataki `Surprise Attack`, Trandoshan/Gand `Regenerative`, `Saving Face`, `Defiant`, `Second Heart` mutual exclusion with `Dark Regenerate`, Rakata `Force-Insensitive` (including Story Mode level-up guard), Tusken `Tech-Impaired`, Human flexible skill proficiency (`set_species ... [human_skill]`), `CompanionBrain` AI availability/cooldown/charge/range guards for `358..361`, level-change species charge pool rescaling (`syncSpeciesPools` across `applyCoopLevelUp`/`promote_class`/`set_level`), `coopsandbox species_traits` / `SessionFlags` `speciesTraits=1|0` sync, `daemon_core._sync_species_traits_config`, and `coopBuildVersion` bump (`mp14`). Verified via `tests.exe` (`4,418` passed, `13` skipped, `0` failed; `37` targeted tests `3x` shuffled), `42` Python pytest tests (`tests/test_race5_species_traits.py` & regression suites), live 2-client hidden OpenGL combat probe (`7/7` checks + visually inspected 1080p frames), `tools/smoke_reone.py` (`free`: `32/32`, `story`: `24/24`), and `tools/friend_seat_bot_check.py` (`9/9`) in `validation/2026-12-22-race-5-phase2-verification.json`.
