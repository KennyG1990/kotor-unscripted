---
id: FOE-1
title: KotOR-Native Creature Trait Packages (Terentatek, Rakghoul, Tuk'ata, Kath Hound, Swarms) via an NPC Trait Op
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: In Progress
labels: enhancement, combat, d20, world, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{src/libs/game/coopfree.cpp,src/libs/game/attack.cpp,src/libs/game/onhit.cpp,src/libs/game/object/creature.cpp,include/reone/game/types.h}; kotor-coop/kotor_player2/{mmo_director.py}; SW5e (sw5e.com), Monster Manual: Terentatek, Rakghoul, Hulking Rakghoul, Tuk'ata, Kath Hound, Gizka Swarm and Mynock Swarm, as inspiration
commits: -
validation: Passed (2026-12-19): build_force2.bat exit 0; focused GTests 41/41 (5 suites); full tests.exe 4389 passed / 13 skipped / 0 failed (640 suites); pytest 24/24; verify_foe1_live.py 4/4 passed + 4 captured 1280x720 PNGs inspected; run_friend_checks.py SMOKE_FREE 32/32, SMOKE_STORY 24/24, FRIEND_SEAT 9/9, CLEANUP_JUNC_EXISTS=False, STRAY_ENGINE=0; Independent Challenger R3 VERDICT: PASS
---

# [FOE-1] KotOR-Native Creature Trait Packages

> **Approved by Ken, 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): greenlit as drafted. Each "Flag for Ken" and Open Decision below is settled as listed in #182's ruling comment: the drafted or recommended option, or SW5e's rule as written where none was drafted.

## Problem

Persistent Galaxy creatures differ only in template, HP and AI tier (`_tune_npc_combat_ai`, `mmo_director.py`). A terentatek has no Force resistance, rakghouls carry no plague, and kath hounds don't hunt as a pack. SW5e gives these same KotOR creatures signature traits. A small trait table, applied at spawn, makes worlds feel distinct without new models.

## Reconciliation

Verdict NEW (SW5E-22). Uses COMBAT-2 (edge, DC) and GEAR-2's `save_edge`. Nothing applies creature traits today:

- `_spawn_hostile_creature` and `_tune_npc_combat_ai` set HP, FP, AI profile, feats, spells and damage multiplier only (`tune_npc`, `coopfree.cpp`).
- `attack.cpp` applies on-hit properties only from the right and left weapon slots. Creature natural weapons (`InventorySlots::cWeaponL/R/B`) never trigger them, and `equippedItemAppliesToAttack` (`creature.cpp`) ignores those slots.

Builds on existing code:

- CRAFT-0 `buildAllowlistedCraftProperty`, used as the one validator.
- Existing kinds `on_hit poison / ability_drain`, `immunity` (mind_affecting, fear, paralysis, stun), `force_resistance` and `save_bonus`.
- `SavingThrowType::ForcePower` (15) and `ItemProperty::ImmunityDamageType` (14), which already exist in `types.h`.
- CRAFT-8's `heal_block` (permanent variant).
- COMBAT-2's `Creature::edgeFor` for Pack Tactics and save advantage, and GEAR-2's `save_edge` kind with `vs_force_power`.

Survey corrections:

- In SW5e, Tuk'ata do not have Pack Tactics; Kath Hounds and Mynock Swarms do.
- Both "Terentatek" world bosses in `BOSS_BY_ZONE` (`tar_m05aa` and `kas_m24aa`) actually spawn `g_rancor01`.

## Scope & Target Functions

- `coopfree.cpp`: a new op `npc_trait <obj_id> <base64_json>`.
  - The JSON object has `hide` (property list for the creature hide, `cArmour` slot 17), `claws` (property list for each creature weapon), and the flags `pack_tactics`, `no_heal` and `half_damage_when_bloodied`.
  - Every property goes through `buildAllowlistedCraftProperty` with a new `npc` flag. The flag allows `damage_immunity_pct` and on-hit DCs up to 40.
  - A new NPC-only kind, `damage_immunity_pct <type> 25|50` (`ImmunityDamageType`), is refused on the player forge path.
  - At most 6 properties per item.
- `attack.cpp`: when the attacker has no right or left weapon, apply on-hit properties from the creature weapon that made the attack. Only custom (CRAFT-0) properties count, so vanilla campaign creatures behave exactly as today.
- `creature.cpp`:
  - Pack Tactics is a COMBAT-2 edge source. It gives advantage on attack rolls when another living creature of the attacker's faction, not stunned, is within 2.5 m of the target.
  - `no_heal` reuses CRAFT-8's heal-block check permanently.
- `mmo_director.py`: a `CREATURE_TRAITS` table keyed by template token (as `_BEAST_TOKENS` is). `_spawn_hostile_creature` sends `npc_trait` right after `_tune_npc_combat_ai`. `_update_combat_and_spawns` halves `dmg_mult` once (by re-sending `tune_npc`) when a `half_damage_when_bloodied` creature drops under 50% HP.

## Design & Contracts

- **Conversions:**
  - SW5e resistance is half damage, so `damage_immunity_pct 50`: the exact SW5e value.
  - Advantage is COMBAT-2's two-dice edge.
  - DCs: SW5e's listed DC is a floor. The DC used is the higher of that floor and COMBAT-2's 10 + level/2 + Con modifier at the spawn's target level, because KotOR saves scale with level. NPC traits may go up to DC 40; the player forge keeps its cap of 18.
  - Con saves become Fortitude.
  - Kinetic damage becomes bludgeoning, piercing and slashing.
  - 5 ft adjacency becomes 2.5 m, KotOR's melee reach.
  - "Each turn" becomes each 3 s round.
- **Packages:**

| Creature | Traits | SW5e source and conversion |
|---|---|---|
| Terentatek | Hide: `damage_immunity_pct` 50 vs bludgeoning, piercing, slashing, energy and ion; `save_edge adv vs_force_power`. Claws: `on_hit poison` DC 15. | SW5e: resists kinetic, energy and ion; Force Resistance gives advantage on saves against Force powers and resistance to Force damage; DC 15 poison. Force-damage resistance is left out: KotOR Force damage has no single damage type, and the hide is at 6 properties. |
| Rakghoul / Hulking Rakghoul (`c_rakghoul`) | Claws: `on_hit ability_drain con` DC 12 / 13, refreshing on each failed save. | SW5e rakghoul plague is a slow transformation; converted to a 30 s Con drain (`kAbilityDrainSeconds`), because nothing persists between sessions. Savage Leap is dropped: creatures have no leap action. |
| Tuk'ata (`g_tukata01/02`) | Claws: `on_hit poison` DC 13. | SW5e stingers, DC 13 poison. No Pack Tactics. |
| Kath Hound (`g_kathhound01/02`) | `pack_tactics`. | SW5e Pack Tactics (advantage). |
| Gizka Swarm, Mynock Swarm | One entity per swarm. Hide: `immunity` mind_affecting, fear, paralysis, stun. Flags `no_heal` and `half_damage_when_bloodied`. Mynock also gets `damage_immunity_pct` 50 vs energy and the three kinetic types, plus `pack_tactics`. | SW5e swarm condition immunities, no healing, damage halves at half HP. A swarm is one entity, which suits NET-5 budgets. Spawned only if a retail gizka or mynock template exists (unverified). |

- **Dropped:**
  - Orbalisk: KotOR has no orbalisk model, and Ken's rule bars new models without a plan.
  - Mynock attach and Energy Drain: they need a second creature per attach.
  - Detect Dark Side: there is no stealth-detection gameplay hook for it.
- **Boss fix.** `tar_m05aa` and `kas_m24aa` get either a real terentatek template or a rancor name; the trait package follows the template. Checked 2026-12-10: `chitin.key` has no terentatek template. K1's is `kor34_terenwyrm`, stored only in the `korr_m34aa` module archive, so it can be used outside Korriban only once the engine can load a template from another module's archive (from the player's own install). Ruling (#182, #206): rename both bosses to rancors now, and switch to `kor34_terenwyrm` when that loading exists.

## Acceptance Criteria

- A spawned terentatek takes half damage from a vibroblade and from a blaster, and full damage from fire. A Force Stun against it rolls its Fortitude save with advantage, and the host log shows both dice.
- A rakghoul hit that lands and is failed against DC 12 applies a 30 s Con drain to the player. A second failed save refreshes the drain instead of stacking.
- A kath hound attacks with advantage while another kath stands within 2.5 m of the same player, and without it when alone.
- A gizka swarm cannot be healed, ignores stun, and deals half damage below 50% HP.

## Negative & Edge-Case Checks

- `npc_trait` on a player, a party member, a merc, or a creature that has no hide and no claws is refused with a reason. `damage_immunity_pct` through `forge_item` is refused.
- Vanilla creature-weapon properties in the campaign are still not applied. The friend co-op path is unchanged; run the friend-seat checks anyway, because `attack.cpp` changes.
- Pack Tactics never counts allies that are dead, stunned or paralysed, nor creatures of another faction.
- Swarm and pack spawns keep the existing camp sizes (`DEFAULT_CAMPS`), and spawns stay within NET-5 entity budgets on 16+ player shards.
- The host applies every trait; clients only see the results.

## Validation

- Pending: C++ tests for `npc_trait` validation, natural-weapon on-hit (custom properties only) and Pack Tactics; a test of `CREATURE_TRAITS` wiring in `mmo_director.py`; a hidden-game probe of a kath pack and a terentatek against a test character, with log screenshots.

## Progress

- **2026-12-19 (`codex/galaxy-stability`, pre-review candidate):**
  - Implemented `coopsandbox npc_trait <obj_id> <base64_json>` in `coopfree.cpp` with atomic target/schema validation (refusing players, party members, stand-ins, mercenaries, friendly/player-faction NPCs, dead targets, and creatures lacking hides/claws; supporting retail `0x1C030` claws in `rightWeapon`/`leftWeapon` and unconditionally retiring contaminated retail hides in `cArmour` for clean synthesized `foe1_hide`), added NPC-only `damage_immunity_pct` (`25|50`) + direct on-hit DC `10..40` (`Item::kDirectOnHitDCCostTable`), and blocked creature natural blueprints (`cWeaponL/R/B/cArmour`) in player `forge_item`.
  - Updated `onhit.cpp`, `attack.cpp`, `creature.cpp`, and `regeneration.cpp` so custom-only on-hit properties trigger on natural claws (both `cWeapon*` and `0x1C030` hand claws) while vanilla claws remain ignored, Con ability drain refreshes non-stackingly (`kOnHitAbilityDrainSpellId`, Fortitude save facing creator), `ItemPoison` honors direct DC override and row-0 fallback, `ForcePower` `save_edge` applies when `isForcePowerSpell` matches, Pack Tactics checks same-faction non-incapacitated allies within 2.5 m of target, `no_heal` permanently blocks healing across `Creature::damage(<0)`, `tune_npc`, and `Regeneration::updateCreature` (while preserving Force regen), and non-party creature natural slots/items exempt from player GEARCHECK-1's 2-ward cap.
  - Added `kotor_player2/world_director/creature_traits.py` (`CREATURE_TRAITS`, `compute_trait_dc`, `build_creature_trait_payload`) and wired `_apply_creature_traits` + `_tick_bloodied_traits` (`spawning.py`, `combat_loop.py`, re-exported via `catalog.py` & `mmo_director.py`), preserving out-of-range bloodied tracking (`missing_polls` + 30-tick `npc_status` probe).
  - **Verification:** `build_force2.bat` exit `0`; focused GTests (`Foe1Test.*:C11bOnHit.*:CraftForgeTest.*:CoopDedicatedSessionTest.foe1_*:RegenerationTest.*`) `41/41` passed; full `tests.exe` `4,389` passed, `13` skipped, `0` failed (`640` suites); Python `pytest` (`test_foe1_creature_traits.py`, `test_gearcheck_immunity_cap.py`, `test_raid3_world_boss_legendary.py`, `test_spec_sheets.py`) `24/24` passed; live hidden-game `verify_foe1_live.py` `4/4` passed (`CLEANUP_JUNC_EXISTS: False`) with all 4 `1280x720` PNG screenshots visually inspected; `run_friend_checks.py` passed (`SMOKE_FREE 32/32`, `SMOKE_STORY 24/24`, `FRIEND_SEAT 9/9`, `CLEANUP_JUNC_EXISTS=False`, `STRAY_ENGINE=0`); Independent Challenger R1 -> R2 -> R3 concluded `VERDICT: PASS`.
  - Ready on `codex/galaxy-stability` awaiting Ken's review before closing `FOE-1` -> `Done` and merging to `main`.
