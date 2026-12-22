---
id: CRAFT-8
title: SW5e Forge Affixes and Lightsaber Crystal Grades (Composite Essences, Biting/Bright/Corruption Crystals, Novice-to-Ancient Grades)
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, crafting, combat, d20, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{src/libs/game/coopfree.cpp,src/libs/game/onhit.cpp,include/reone/game/onhit.h,src/libs/game/object/creature.cpp,src/libs/game/upgradebench.cpp}; kotor-coop/kotor_player2/{mmo_crafting.py,mmo_economy.py,mmo_raids.py}; SW5e (sw5e.com), Weapon Properties, Armor Properties and Lightsaber Crystals (enhanced items), as inspiration
commits: -
validation: Phase 1 (pure-Python crystal grades Novice..Ancient, composite AUGMENT_ESSENCES props + 5-prop cap, Biting/Bright/Corruption/Shocking essences, graded saber names & GEAR-3 link) VERIFIED (validation/2026-12-10-craft8-phase1-affixes-grades-verification.json); Phase 2 (C++ onhit riders attack_disadvantage/burn/heal_block/shocked, ItemProperty::ReactiveArmor reaction, coopfree.cpp allowlist & telemetry, catalog unlock) VERIFIED (validation/2026-12-22-craft-8-phase2-verification.json)
---

# [CRAFT-8] SW5e Forge Affixes and Lightsaber Crystal Grades

> **Approved by Ken, 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): greenlit as drafted. Each "Flag for Ken" and Open Decision below is settled as listed in #182's ruling comment: the drafted or recommended option, or SW5e's rule as written where none was drafted.

## Problem

SW5e's weapon and armour properties (SW5E-16) and its graded lightsaber crystals (SW5E-18) would give forged gear more identity. Most of those properties already exist as CRAFT-0 forge kinds. The gaps are: essences that grant more than one property, four on-hit riders the engine cannot express (three crystal riders and Shocked), and a visible grade ladder for forged sabers.

## Reconciliation

Verdict MERGE (SW5E-16 + SW5E-18), PARTIAL against CRAFT-0/2/4. Uses COMBAT-2 (edge, units), COMBAT-6 (timed target edge) and COND-1 (Shocked). Already built, so not re-specified here:

| SW5e property | Existing forge kind (`buildAllowlistedCraftProperty`, `coopfree.cpp`) |
|---|---|
| Keen | `keen` (`attack.cpp` doubles the threat range) |
| Brutal, Vicious | `massive_criticals` 1d6 to 2d6 |
| Defensive | `ac_bonus` 1-4 |
| Absorptive | `damage_resistance` / `damage_reduction` |
| Powered | `ability_bonus str` |
| Shocking (damage part) | `damage_bonus electrical` |
| Neuralizing | `on_hit fear` (hard crowd control, DC capped at 14, chance capped at 25) |

Dropped:

- Piercing, Dire, Burst and Rapid overlap KotOR's attack-mode feats (Power Attack, Critical Strike, Rapid Shot, Power Blast). Penetrating belongs to COMBAT-3 (Penetrating Shot).
- Disintegrate, Responsive and Reinforced have no KotOR use.
- Silent is dropped: KotOR has no noise model, and letting attacks keep stealth (`combat.cpp`) would chain Sneak Attack in PvP.
- Named crystals (Damind, Adegan) are already vanilla upgrade-bench crystals.

The vanilla bench (`UpgradeBench::assemble`) destroys upgrade items and keeps only a row bitmask, so a per-instance crafted crystal cannot survive it. Grades therefore live on the forged saber itself. Blade colour stays CRAFT-6's job.

## Scope & Target Functions

- `mmo_crafting.py`:
  - `AUGMENT_ESSENCES` accepts an optional `props` list beside `prop`. `derive_forged_properties` adds every entry when `len(props) + len(ess_props) <= 5`, keeping the existing no-double-stack rule.
  - New crystal essences for the lightsaber and shortsaber families carry an `element` override, which replaces the axis-picked element.
  - New `derive_crystal_grade(quality, tier, catalyst)`.
- `onhit.h` / `onhit.cpp` `applyOnHitProperties`: four mod-owned on-hit kinds, all going through the existing `saveDC` path:
  - `attack_disadvantage` reuses COMBAT-6's timed target edge (the Blade critical rider: "the target's next attack within 6 s has disadvantage"), so there is one store, not two.
  - `burn`.
  - `heal_block`.
  - `shocked`, which applies COND-1's Shocked.
- `coopfree.cpp`: the `on_hit` branch of `buildAllowlistedCraftProperty` accepts the four kinds as soft riders (DC 10-18, chance up to 50).
- `creature.cpp`: a heal-block check where a creature regains HP. FOE-1 reuses it for swarms.

## Design & Contracts

- **Crystal grades** use SW5e's grade names and DCs, mapped onto the existing quality tiers from `derive_quality_tier` and the top band in `derive_forged_properties`:

| Grade | DC | Forged tier |
|---|---|---|
| Novice | 13 | Standard |
| Apprentice | 14 | Fine |
| Journeyman | 15 | Superior |
| Adept | 16 | Masterwork |
| Master | 17 | Top band (quality 910 or higher) |
| Ancient | 18 | Top band reached with a RAID-2 bind-on-pickup catalyst |

  Degraded and Corrupted sabers have no grade. Ancient needs a catalyst, so there is no new drop table (RAID-2 stays the only source). SW5e caps stacked crystal DCs at 18, and so does the forge's soft-rider DC cap.
- **Crystal essences.** The element follows SW5e; the rider DC is the grade.
  - **Biting** (acid): on a failed Fortitude save, the target's first attack roll within 6 s has disadvantage.
  - **Bright** (fire): on a failed Reflex save, the target takes fire damage 3 s later. The damage equals the wielder's Strength modifier (Dexterity with Weapon Finesse), minimum 1.
  - **Corruption** (dark side): on a failed Will save, the target regains no HP for 3 s, until the start of the wielder's next turn.
- **Conversions** use the COMBAT-2 units and edge:
  - Disadvantage is COMBAT-2's two-dice edge. If Ken chooses the flat ±4 there, this rider follows that choice.
  - "Until the end of its next turn" is 6 s; "until the start of your next turn" is 3 s.
  - Con saves map to Fortitude, Dex saves to Reflex, Wis saves to Will.
  - Necrotic damage becomes dark-side damage.
  - SW5e applies the rider on every hit; here it has a 50% chance. KotOR makes more attacks per round at high level, and 50% is the forge's existing cap for soft riders.
  - Grade DCs stay fixed, as SW5e's item DCs are, and they sit within CRAFT-0's soft-rider cap of 18. Like every existing forge rider, they bite hardest at low and mid levels. COMBAT-2's level-scaled DC is for powers, not items.
- **Composite essence: Shocking.** `damage_bonus electrical 1d4` plus `on_hit shocked` (COND-1's Shocked for 6 s), with DC equal to the grade.
- **Phase 2: Reactive armour.** After the wearer is hit, they get +1 to +3 Defense against that attacker until their next turn. This spends the wearer's COMBAT-2 reaction.
- **Names and tooltips.** The forged name carries the grade ("Adept Bright Lightsaber"). The grade is stored in craft metadata so CRAFT-6 reforging and GEAR-3 attunement can read it.
- **GEAR-3 link.** Master and Ancient sabers require attunement when GEAR-3 is enabled.

## Acceptance Criteria

- A Masterwork Bright saber forges as "Adept", with `damage_bonus fire` and an `on_hit burn` rider at DC 16. A target that fails a Reflex save takes fire damage equal to the wielder's modifier one round later.
- A Corruption hit that lands blocks a medpac or Force heal for 3 s; after 3 s healing works again.
- A Shocking essence adds both of its properties in one essence slot. A composite essence that would take the item above 5 properties is refused with a crafter-facing reason.
- Ancient grade appears only when a catalyst was used, and never from a plain forge.

## Negative & Edge-Case Checks

- An `on_hit` rider above DC 18 or above 50% chance, or an unknown rider kind, is refused by `buildAllowlistedCraftProperty`.
- Riders do not stack from two hits: a second Biting or Bright refreshes the duration instead of adding.
- Attenuated items (durability under 20) lose their rider like any other positive custom property (`rebuildActiveProperties`).
- The vault round trip keeps the grade, element and rider. Unknown rider kinds from an older build load as inert.
- Boss-like targets take Bright and Corruption normally. Shocked counts toward COND-1's diminishing returns wherever COND-1 places it.

## Validation

- pytest: `tests/test_craft8_crystal_grades.py` (grade mapping Novice..Ancient, Biting/Bright/Corruption/Shocking composite essences, 5-property cap atomic refusal, rider DC/chance validation, GEAR-3 attunement link, live RE safety — **Phase 1 VERIFIED**, `validation/2026-12-10-craft8-phase1-affixes-grades-verification.json`).
- **Phase 2 (`#191`, C++ `onhit.h`/`onhit.cpp` `attack_disadvantage`/`burn`/`heal_block`/`shocked` riders, `ItemProperty::ReactiveArmor` reaction, `coopfree.cpp` `buildAllowlistedCraftProperty` & telemetry, `catalog.py` Phase 2 unlock) — VERIFIED** (`validation/2026-12-22-craft-8-phase2-verification.json`):
  - C++ Release build (`engine`, `tests`, `shaders.erf`): `244/244` targets compiled.
  - GTest full `tests.exe`: `4410` passed, `13` skipped (pre-existing K2/FS skips), `0` failed; targeted GTest shuffle x3 (`*CraftForge*:*Craft8*:*OnHit*:*Foe1*:*Combat6*:*Cond1*`): `42 x 3 = 126/126` passed.
  - Python: `pytest tests/test_craft8_crystal_grades.py tests/test_craft6_cosmetics_reforge_sets.py tests/test_gear_attunement.py tests/test_mmo_crafting.py` (`26 passed`); `tools/crafting_balance_audit.py` (`0` findings).
  - Live hidden-game OpenGL probe (`tar_m02aa` `coopduel`, `8/8` passed, `0` orphan processes): `forge_item` rejects DC 19 / chance 51 / unknown rider / `reactive_armor` 4; Masterwork Reactive Plating equips (`eq_bonus=3`); Bright Burn deals delayed `5` Fire damage (`hp 19890 -> 19885`) with combat log `TargetC8 takes Bright burn (5 fire)`; Corruption Heal Block blocks `+50` healing for 3 s then restores HP after expiry (`19857 -> 19889`); Biting procs Attack Disadvantage (`5.93 s`); Shocking procs Shocked (`5.93 s`); Reactive Armor raises `+3 Def` vs attacker (`18 -> 21`), spends COMBAT-2 reaction, logs `KaelC8 raises reactive barrier (+3 Def)`, and expires after ~3 s; 1920x1080 PNG visually verified.
  - Friend & story regressions: `smoke_reone.py --mode free` (`32/32`), `smoke_reone.py --mode story` (`24/24`), `friend_seat_bot_check.py` (`9/9`).
