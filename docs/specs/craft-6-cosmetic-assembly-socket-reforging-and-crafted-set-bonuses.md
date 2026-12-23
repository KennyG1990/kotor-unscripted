---
id: CRAFT-6
title: Cosmetic Model Selection, Socket Reforging, and 2-Piece/4-Piece Crafted Set Synergies
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, crafting, ux, graphics
source_ref: kotor_player2/mmo_crafting.py, kotor_player2/crafting/rules_cosmetics.py, kotor_player2/crafting/mgr_synthesis.py, kotor_player2/crafting/mgr_reforge.py, engine/src/libs/game/coopfree.cpp, engine/src/libs/game/object/creature.cpp, engine/src/libs/game/object/item.cpp
commits: -
validation: Phase 1 VERIFIED (validation/2026-12-10-craft6-phase1-verification.json); Phase 2 C++ (ItemCraftMeta/EntityLook cosmetic wire sync, forge_item model_var/texture_var asset gates, passive 2pc/4pc planetary set recompute with durability & GEAR-3 keying gates, NetRoundTrip/CraftForgeTest, 7/7 live tar_m02aa 2-client OpenGL verification) VERIFIED (validation/2026-12-22-craft-6-phase2-verification.json)
---

# [CRAFT-6] Cosmetic Model Selection, Socket Reforging, and 2-Piece/4-Piece Crafted Set Synergies

> **SW5e additions approved by Ken, 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): keyed items (GEAR-3) in reforging and set bonuses, as drafted.

## Problem

1. `CHASSIS_FRAMES` in `mmo_crafting.py` hardcodes one `k1_resref`/`k2_resref` and `model_var` per weapon/armor family (`g_w_lghtsbr01` `model_var: 3`, `g_a_class6001`), preventing crafters from picking lightsaber blade colors, hilt variants, or armor visual styles at final assembly.
2. Forged items have no **Socket Recalibration / Corruption Purifier** (`reforge`), forcing players to discard an entire forged piece if one secondary roll misses or if they want to cleanse Corrupted Over-Tuning drawbacks using Salvage Cores + credits.
3. Wearing multiple forged items from matched planetary families gives no **2-piece / 4-piece crafted synergy bonuses**, leaving armor/weapon sets less cohesive than dedicated raid sets.

## Scope & Target Functions

- `kotor_player2/mmo_crafting.py`: add curated cosmetic chassis variants (validated against retail K1+K2 `chitin.key`), `reforge_crafted_item` (Salvage Core + Essence recalibration & Corrupted purifier), and 2pc/4pc planetary synergy set detection.
- `engine/src/libs/game/coopfree.cpp` & `object/creature.cpp`: pass curated cosmetic `model_var` / verified blade-color UTIs safely on `forge_item` and apply/recompute passive set-synergy bonuses cleanly on equip/unequip.

## Design & Contracts

- Cosmetic chassis options MUST be chosen strictly from pre-verified retail UTIs and `model_var` indices (`chitin.key` verified) with zero stat variance so visual identity never destabilizes `CRAFT-2` combat envelopes.
- Socket Reforging allows swapping 1 slotted Augment Essence or purifying `kCraftFlagCorrupted` (which simultaneously removes both the drawback and the extra Corrupted Tier-S stat so Corrupted trade-offs stay fair).
- Reforging a CRAFT-8 crystal essence swaps the crystal type (Biting, Bright, Corruption, Shocking) and nothing else. The grade comes from the item's quality tier, so a reforge never raises or lowers it.
- GEAR-2's implant side effects (`save_edge dis vs_ion`, `damage_vulnerability ion 50`) are not essence sockets. Reforging and purifying Corruption both leave them in place. Only removing modules lowers them, and that is a new forge.
- Any reforge of an attuned item (GEAR-3) clears `kCraftFlagAttuned`. The owner attunes it again at the next short rest.
- Crafted set synergies grant capped passive utility (e.g. `2pc`: `+1 All Saves`, `4pc`: `+1 Regeneration` or `+2 Defense`) tracked cleanly against active durability `>= 20`.
- When GEAR-3 is enabled, a set piece counts toward a 2-piece or 4-piece bonus only if it is attuned or needs no attunement. An unattuned piece does not count, the same as a piece below durability 20, and works at base power only (GEAR-3).

## Acceptance Criteria

- Crafters pick blade color / hilt / armor look cleanly at workbench assembly and see the chosen visual live on host and remote clients.
- Reforging swaps 1 socketed essence or purifies corruption atomically without losing Maker's Mark provenance.
- Equipping 2 or 4 worn-healthy (`>= 20/100`) forged pieces activates/deactivates set bonuses cleanly across equip/unequip/wear cycles.

## Negative & Edge-Case Checks

- Purifying Corruption strips the extra Corrupted bonus stat alongside the negative vulnerability/AC drawback (no free Corrupted stats without drawbacks).
- Unrecognized or unverified `model_var` / `resref` pairs are rejected by `coopsandbox forge_item`.
- A reforge never removes GEAR-2 ion side effects and never changes a CRAFT-8 grade.
- An unattuned set piece never counts toward a set bonus.

## Validation

- Phase 1 VERIFIED (`validation/2026-12-10-craft6-phase1-verification.json`): `tools/crafting_balance_audit.py` (`FINDINGS: []`), `tests/test_craft6_cosmetics_reforge_sets.py` (`chitin.key` UTI checks across K1+K2, zero stat variance, `reforge_crafted_item` essence/purify/rollback, `CRAFT-8` crystal-grade preservation, `GEAR-2` ion side-effect preservation, `GEAR-3` keying reset & set exclusion, `ModMenuScreen` & `!craft` coverage), and full crafting regression suites (`test_craft8_crystal_grades`, `test_gear_attunement`, `test_mmo_crafting`, `test_mmo_economy_and_comlink`, `test_sandbox_server`, `test_spec_sheets`).
- Phase 2 VERIFIED (`validation/2026-12-22-craft-6-phase2-verification.json`): `ItemCraftMeta` optional TLV tags (`SharedInventory` tag 2, `CharacterSheet` tag 5, `GuestCharacter` tag 7) + `EntityLook` weapon variation sync across stand-ins; `Item::refreshIcon` & `setTextureVariation` icon refresh + `getBodyTextureName` resource lookup fallback on `dedicatedNoGpu`; `forge_item` `model_var`/`texture_var`/`set_planet` validation against mounted game archives; `Creature::recomputeCraftedSetBonuses` passive 2pc (`+1` All Saves including `GEARCHECK-1`) and capped 4pc (`+2` Defense or `+1` Regeneration) across equip/unequip/swap/durability/GEAR-3 cycles; `65/65` crafting/bank pytest, `0` balance audit findings, `57/57` x3 (`171/171`) GTest shuffle, `4406/4406` full GTest (`13` baseline skips), `32/32` free smoke, `24/24` story smoke, `9/9` friend seat, and `7/7` live 2-client `tar_m02aa` OpenGL capture verification (`pmbe01` + `w_lghtsbr_005` violet -> `pmbe04` + `w_lghtsbr_002` crimson).
