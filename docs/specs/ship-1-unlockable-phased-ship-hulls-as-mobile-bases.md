---
id: SHIP-1
title: Unlockable Phased Starship Hulls as Mobile Guild & Player Bases (Non-Flight)
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, strongholds, world
source_ref: kotor_player2/{sandbox.py,sandbox_server.py,sandbox_cluster.py,mmo_director.py,mmo_crafting.py,mmo_transit.py,mmo_comlink.py,mmo_chat_commands.py}, tests/test_ship_hulls.py
commits: pending-push
validation: pytest (55 passed: tests/test_ship_hulls.py + tests/test_all_39_zones_integrity.py + tests/test_diegetic.py + tests/test_mmo_economy_and_comlink.py + tests/test_sandbox_server.py + tests/test_mmo_crafting.py + tests/test_spec_sheets.py) + live 2-client headless OpenGL ship_corvette (end_m01aa) verification (validation/2026-12-10-ship1-phased-hulls-verification.json)
---

# [SHIP-1] Unlockable Phased Starship Hulls as Mobile Guild & Player Bases (Non-Flight)

## Problem

Players want multiple unlockable starships (`"fly different ships"`), yet attempting full 6-DoF 3D space dogfighting inside `reone` (an indoor RPG walkmesh engine without space physics, octree asteroid collision, or starfighter netcode) is a multi-month trap. Meanwhile, [mmo_instanced_ebon_hawk_harness.py](./tools/mmo_instanced_ebon_hawk_harness.py) already proves `phaseId >= 1_000_000` instancing, collision passthrough, and dynamic guest separation on `ebo_m12aa`.

## Scope & Target Functions

- `kotor_player2/sandbox.py`: register verified K1/K2 ship/command interior modules (`SHIP_HULLS`, `EXTRA_SHIP_ZONES`, `is_ship_zone`, `resolve_ship_hull`, `available_ship_hulls`) covering `ship_ebon_hawk` (`ebo_m12aa`), `ship_corvette` (`end_m01aa`), `ship_sith_cruiser` (`lev_m40aa`), and `ship_exile_yacht` (`003ebo`) while keeping `len(SANDBOX_ZONES) == 43` untouched.
- `kotor_player2/mmo_transit.py`, `kotor_player2/mmo_chat_commands.py`, `kotor_player2/mmo_comlink.py`, `kotor_player2/sandbox_server.py`, `kotor_player2/sandbox_cluster.py`: implement `_ship_instance_for()`, `_unlock_ship_hull()`, `_select_ship_hull()`, `_invite_to_ship()`, `_kick_from_ship()`, `_enforce_ship_access_on_membership_change()`, `_board_ship()`, `!ship` commands, Docking/Ramp Hangar actions, and `open_ship_hangar_menu()` with credit + Faction Rep / Master Crafter discounts, party/guild/invite access, and revocation ejection.
- `kotor_player2/mmo_director.py` & `kotor_player2/mmo_crafting.py`: generalized all-hull ship detection (`is_ship_zone`), expose all 6 ship stations (`galaxy_map`, `ebon_ramp`, `kolto_tank`, `ship_vault`, `craft_bench`, `holodeck_term`), strip vanilla hostiles on non-Ebon repurposed hulls, and guarantee `>= 1.8m` terminal clearance from player spawn via `_spawn_placeable_terminal` + `walkable_pts`.
- **Explicit Out-of-Scope Non-Goal:** 6-DoF manual space flight and multiplayer dogfighting combat remain excluded from `SHIP-1`.

## Design & Contracts

- **Reuses Proven Phase Isolation:** Each unlocked Ship Hull reuses `phaseId >= 1_000_000` + `coopsandbox phase` isolation so 100 players can occupy their own Ebon Hawk, Republic Corvette, or Sith Shuttle concurrently on a single `ebo_m12aa` / hull shard without spawning separate heavy server processes (`MAX_BANK_SLOTS` & RAM friendly).
- Hull unlocks tie cleanly to credits, Faction Rank (`FACTION-1`), or `CRAFT-2` Hyperspace Chassis crafting and persist in `players.json` (`unlocked_ships`, `active_ship_hull`).

## Acceptance Criteria

- Players can unlock multiple verified KotOR I+II ship interiors, switch active flagship via `!ship select <hull>` / Comlink, and board their phased ship seamlessly from any spaceport shuttle or `!ship`.
- Invited `!party` or `!guild` members enter the owner's `phaseId` cleanly while uninvited strangers in adjacent phases stay invisible and non-colliding.
- Ship interiors expose working Galaxy Map travel, Galactic Vault access, Workbench upgrades (`CRAFT-2`), and active companion spawns.

## Negative & Edge-Case Checks

- Boarding an unowned hull fails cleanly with unlock requirement details without granting unauthorized entry.
- Inviting someone who leaves `!party` or `!guild` revokes active phase access cleanly (`phaseId = 0` redirect to spaceport) without leaving trapped guests.
- Missing K2 content (K1-only server mode) filters out K2-only ship hulls automatically via `games_mod` checks (`sandbox.py`).

## Validation

- Verified via `pytest tests/test_ship_hulls.py tests/test_all_39_zones_integrity.py tests/test_diegetic.py tests/test_mmo_economy_and_comlink.py tests/test_sandbox_server.py tests/test_mmo_crafting.py tests/test_spec_sheets.py -q` (**55 passed, 0 failed** in `29.59s`), covering K1/K2 hull filtering, Faction Rep & Master Crafter discounts, credit debit/rollback, unowned selection/stranger boarding refusal, `!ship invite`/`!ship kick`/`!party kick`/`!guild leave` revocation ejection, vanilla Endar Spire NPC cleanup, wall-clamped spawn clearance (`>= 1.8m`), all 6 interior stations, and `ModMenu` `_validate_spec` bounds across all 4 hulls.
- Verified live on 2 isolated headless OpenGL/Null-RHI clients (`CaptainAria` `1280x720` FBO + `SoloVex` `800x600`) in `ship_corvette` (`end_m01aa`, `validation/2026-12-10-ship1-phased-hulls-verification.json`): single shared `ship_corvette` shard (`phases`: `981422579` vs `431707536`), mutual 3D snapshot invisibility, zero vanilla hostiles, all 6 stations spawned (`min_terminal_dist = 2.873m >= 1.8m`), `1280x720` OpenGL frame captured and visually inspected clear of corridor clipping, clean solo disembark to `danm13`, and `orphan_engine_count=0`.
