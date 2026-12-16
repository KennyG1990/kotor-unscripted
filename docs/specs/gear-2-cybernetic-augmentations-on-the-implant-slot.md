---
id: GEAR-2
title: Cybernetic Augmentations on the Implant Slot (Forged Implants, Augmentation Modules, Ion Side Effects, Treat Injury Install)
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: In Progress
labels: enhancement, crafting, d20, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{src/libs/game/coopfree.cpp,src/libs/game/equipmentrules.cpp,src/libs/game/object/creature.cpp,src/libs/game/object/item.cpp,include/reone/game/types.h}; kotor-coop/kotor_player2/{mmo_crafting.py,mmo_economy.py}; SW5e (sw5e.com), Cybernetic Augmentations and Enhanced Items, as inspiration
commits: -
validation: Phase 1 (pure-Python implant chassis/tiers mk1..mk3 verified in K1+K2 chitin.key, AUGMENT_MODULES + K2 gate, build_implant_properties ordered ion side effects + 6-prop/4-mod caps, Treat Injury workbench install + 10m cooldown, ModMenuScreen & GEAR-3/CRAFT-6 links) VERIFIED (validation/2026-12-10-gear2-phase1-implants-verification.json); Phase 2 C++ (SaveEdge=200/vs_ion & single-collapse EdgeSources/resolveSaveRoll, kCraftFlagUnarmouredOnly=32 Subdermal suppression + ACBonus::Dodge fallback + tooltip, K2-gated Evasion=125 & ImplantLevel gate, coopsandbox gear2, mp9->mp10) VERIFIED (focused GTest 12/12, 10x repeat *gear2* 40/40, full GTest 4359 passed/13 skipped/0 failed across 638 suites, pytest 11/11, verify_gear2_live.py 6/6 with 1280x720 screenshots visually inspected, SMOKE_FREE 32/32, SMOKE_STORY 24/24, FRIEND_SEAT 9/9, Challenger R3 VERDICT: CLEAN)
---

# [GEAR-2] Cybernetic Augmentations on the Implant Slot

> **Approved by Ken, 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): greenlit as drafted. Each "Flag for Ken" and Open Decision below is settled as listed in #182's ruling comment: the drafted or recommended option, or SW5e's rule as written where none was drafted.

## Problem

KotOR's implant slot holds only retail implants, sold through the V070-1 vendor catalog (`g_i_implant101/201/301`, `e_imp1_01/2_01/3_01`). Crafters cannot make implants. SW5e's cybernetics trade raw stat gains for a growing weakness to ion as more augmentations are installed, which suits a Persistent Galaxy economy and needs no new art.

## Reconciliation

Verdict PARTIAL (SW5E-19). Uses COMBAT-2 (edge, proficiency). Already built and reused:

- Implant slot 9 (`InventorySlots::implant`).
- Implant Level 1-3 feats (`FeatType::ImplantLevel1..3` = 14-16) enforced through `requiredFeats` in `getItemUseRestriction` (`equipmentrules.cpp`).
- CRAFT-0 per-instance properties (at most `kMaxCustomProperties` = 6) and kinds: `ability_bonus`, `decreased_ability`, `skill_bonus`, `save_bonus`, `ac_bonus`, `bonus_feat`, `damage_vulnerability`.
- `savingThrowPropertyApplies` (`creature.cpp`) already matches save properties against a specific `SavingThrowType`, including Ion (16) and ForcePower (15). `save_edge` reuses that matcher.

The gaps:

- An `implant` chassis.
- Augmentation modules as curated presets.
- A save-versus-type subtype in the forge.
- Module-count side effects.
- An install check.

## Scope & Target Functions

- `mmo_crafting.py`:
  - `CHASSIS_FRAMES` gains `implant`, whose K1/K2 bases are the retail implant UTIs, so the Implant Level gate stays the template's own `requiredFeats`.
  - New `AUGMENT_MODULES` presets.
  - `derive_forged_properties` builds modules and side effects in the order given under Contracts.
  - The workbench gets an install step in the existing ModMenu (DIEGETIC-1); there are no chat commands.
- `coopfree.cpp`:
  - New kind `save_edge <adv|dis> <fort|ref|will|vs_TYPE>`.
  - `parseSaveSubtype` learns `vs_ion`, `vs_force_power` and the other `SavingThrowType` names.
  - `allowlistedBonusFeat` adds Evasion (125), only when KotOR II content is merged.
- `creature.cpp`: COMBAT-2's `Creature::edgeFor` reads equipped `save_edge` properties as edge sources on saving throws. FOE-1 reuses this.
- `item.cpp` `rebuildActiveProperties`: an `unarmoured_only` craft flag suppresses the module's `ac_bonus` while the body slot is filled.

## Design & Contracts

- **Module cap.** SW5e caps augmentations at the proficiency bonus. Here the cap is the lower of two values:
  - COMBAT-2's proficiency by level (+2 at levels 1-4, up to +6 from level 17).
  - The implant base: Level 1 allows 2 modules, Level 2 allows 3, Level 3 allows 4.

  The overall maximum is 4. SW5e's 6-augmentation tier ("counts as a droid") is dropped, because the forge allows 6 properties and the side effects need 2 of them.
- **Side effects** use SW5e's thresholds. They are added before the modules and cannot be removed:
  - **2 or more modules:** `save_edge dis vs_ion`, which is SW5e's disadvantage on saves against ion, through COMBAT-2's edge.
  - **4 modules:** `damage_vulnerability ion 50`. SW5e's vulnerability doubles damage, but the forge caps vulnerability at 50%. This is a conversion.
- **Modules** use SW5e's values wherever KotOR has the stat:
  - **Ability Enhancement (Basic):** `ability_bonus +1` to one ability and `decreased_ability 1` to another (crafter's choice). It takes 2 properties.
  - **Ability Package (legendary):** `ability_bonus +1`, plus `save_edge adv` on the matching save: Str/Con → Fortitude, Dex → Reflex, Int/Wis/Cha → Will. This is SW5e's advantage. SW5e's "+1 to maximum" is dropped, because KotOR has no ability maximum.
  - **Skills Enhancement Package:** `skill_bonus +2` to two skills chosen from the 8, as 2 properties. KotOR's 8 skills replace SW5e's skill list.
  - **Integrated Subdermal Armor:** `ac_bonus 3` (Mk I) or `4` (Mk II), active only with no body armour. SW5e's AC 13/14 + Dex unarmoured becomes +3/+4 over KotOR's base 10, with Dex already counted.
  - **Reflex Enhancer:** `bonus_feat` Evasion (125). KotOR II content only; in a KotOR I–only install the module is hidden.
  - SW5e's Fortitude and Will enhancers are dropped: KotOR has no half-damage Fortitude or Will effects for them to act on.
- **Install check.** SW5e's install DC by rarity is 10 / 14 / 18 / 22 / 26 / 30. It maps onto quality tiers Standard / Fine / Superior / Masterwork / top band / catalyst.
  - The installer (the wearer or another player at the same workbench) rolls d20 + Treat Injury against it.
  - SW5e's Medicine check becomes Treat Injury.
  - On a failure, the implant is not equipped and is kept; retry after 10 minutes (our rule, stated).
- **Attunement.** When GEAR-3 is enabled, implants with 3 or more modules require attunement.
- **Rarity tiers** follow CRAFT-8's quality tiers, so implants and sabers share one ladder.

## Acceptance Criteria

- A Level 2 implant forges with up to 3 modules. The second module adds `save_edge dis vs_ion`, and a save against an ion effect shows both dice in the host combat log (COMBAT-2).
- A 4-module Level 3 implant takes 50% more ion damage from an ion grenade than the same character without it.
- Subdermal Armor gives +3 Defense with robes removed and nothing while body armour is worn.
- The install roll appears in the combat log with Treat Injury, the DC and the result. A failed install keeps the item.

## Negative & Edge-Case Checks

- A 5th module, or a module that would push the item past 6 properties, is refused at the forge with a reason.
- Side effects cannot be reforged away (the CRAFT-6 amendment). Purifying Corruption does not remove them.
- Without Implant Level 2, a character cannot equip a Level 2-base implant. The existing `getItemUseRestriction` gate does this; the spec adds no new check.
- The `vs_ion` subtype never applies to Fortitude saves against non-ion effects.
- Friend co-op and campaign implants are untouched: only forged implants carry modules.

## Validation

- Phase 1 VERIFIED (`validation/2026-12-10-gear2-phase1-implants-verification.json`): `tools/crafting_balance_audit.py` (`FINDINGS: []`), `tests/test_gear2_cybernetic_implants.py` (`chitin.key` UTI checks for `g_i_implant101/201/301` & `e_imp1_01/2_01/3_01`, module cap matrix, ordered ion side effects before modules, all presets + K1-only Evasion filter, 5th-module & 6-prop overflow refusal, Treat Injury install DC ladder `10..30` + 10m cooldown + cross-player install, `CRAFT-6` purify preservation, `DIEGETIC-1` ModMenuScreen checks), and full crafting/economy/spec regression suites.
- Phase 2 (Pending C++ `COMBAT-2` / `#155` lane): `save_edge` & `vs_ion` in `coopfree.cpp` / `creature.cpp` (`edgeFor`), `CRAFT_FLAG_UNARMOURED_ONLY` suppression in `item.cpp` (`rebuildActiveProperties`), `allowlistedBonusFeat` Evasion (`125` in K2 mode), and hidden-game ion-grenade probe.
