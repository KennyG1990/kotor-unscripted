---
id: PLAYTEST-623
title: Landing-Zone Safe Hubs, Door-Connector Sectors & Hub Med-Station Placement (#623)
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: In Progress
labels: bug, world, ui, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/{sandbox.py,area_card.py,crafting/catalog.py,world_director/catalog.py,world_director/director.py,world_director/hubs.py,mmo_transit.py,mmo_directory.py,society_sim/caravans.py,world_news.py,launcher_ui.html},tools/sandbox_server.py
commits: gemini/playtest-623 (Slice 1 from 6409960); see Project #9
validation: VERIFIED (Slice 1): 222 passed, 7 skipped across 23 pytest suites + Challenger R3 closed + retail K1/K2 chitin.key & 18 RIM door-link checks on kotor-coop + Launcher Chromium UI gate (http://127.0.0.1:52354, final_step_30.png, 0 console errors); Slice 2 C++/interactions held on #183/#153
---

# [PLAYTEST-623] Landing-Zone Safe Hubs, Door-Connector Sectors & Hub Med-Station Placement (#623)

## Problem

Playtest issue `#623` surfaced two server-side world-topology blockers plus client/engine follow-ups:

1. **Wrong starting landing zones & missing door-connector sectors:** Default spawn and planet spaceports point Manaan to `manm26aa` (Ahto West plaza interior) instead of its Ebon Hawk landing bay `manm26ad` (`Manaan — Docking Bay`), Tatooine to `tat_m17aa` (Anchorhead street) instead of `tat_m17ab` (`Tatooine — Docking Bay`), and mark K2 Onderon's landing pad `501ond` (`Iziz Spaceport`) as an unsafe `wilds` warfront. Furthermore, 10 retail K1/K2 docking bays and intermediate door-connector modules (`manm26ad`, `manm26ac`, `tat_m17ab`, `kas_m22ab`, `korr_m33ab`, `tar_m02ac`, `tar_m02ab`, `202tel`, `502ond`, `602dan`) are missing from `SANDBOX_ZONES`, so walking through an unlocked door (such as Ahto West's `man26aa_door05 -> manm26ac`) fails with `"Sector '...' is sealed"`.
2. **Sanctuary Med-Station hallway protrusion:** In `world_director/hubs.py`, `_spawn_hub_terminals` uses bulky `PLC_FOOTLOCKER` at a fixed negative offset `(bx - 3.2, by + 2.2, bz)`, omits `occupied_terms` from `avoid_pts`, and `_spawn_placeable_terminal` has no clearance check against nearby doors/triggers, projecting the Med-Station into the Ahto West starting hallway.
3. **Slice 2 (deferred pending `#183 ALIGN-1`, `codex/galaxy-market` & `#153` build lock):**
   - C++ NPC nameplate wall occlusion/de-overlap, exterior plaza vs. sky brightness continuity, full-HP Med-Station feedback and doorway entry-waypoint arrival (`mmo_chat/interactions.py`), 15-20s startup black-screen telemetry, and 2-client Manaan transfer replay.
   - C++ `--coop-no-story` unlock of retail `Locked=1, Plot=1` K1 corridor doors (`korr_m33ab: k33b_dor_academy -> korr_m35aa`, `tar_m02ac: tar02_cantdoor -> tar_m02ae`, `tar_m02ab: tar02_lowdoor -> tar_m03aa` in `engine/src/libs/game/object/area.cpp:748` / `coopflows.cpp:313-320` / `coopfree.cpp:8076`).
   - Sibling-locked follow-ups once `codex/galaxy-market` and `#183` merge/release: curated hub vendor/bazaar support for `manm26ad` and `tat_m17ab` in `kotor_player2/mmo_vendors.py`, initial `ship_planet` seeding in `kotor_player2/mmo_server/daemon_players.py` (runtime migration already live in `mmo_transit.py`), and `mmo_chat/interactions.py:245` / `mmo_chat/party_pvp.py:129`.

## Scope & Target Functions

- `kotor-coop/kotor_player2/sandbox.py`: `DEFAULT_HUB_ZONE_ID`, `SANDBOX_ZONES`, `CONTESTABLE_WARFRONT_ZONES`, `PLANET_SPACEPORT`, `PLANET_HUNTING_ZONE`, `STARTING_WORLDS`, `K2_STARTING_WORLDS`, `ZONE_ALIASES`, `ZONE_LEVEL_BANDS_K1`, `ZONE_LEVEL_BANDS_COMBINED`
- `kotor-coop/kotor_player2/area_card.py`: `GREETERS`
- `kotor-coop/kotor_player2/crafting/catalog.py`: `FRONTIER_HARVEST_ZONES`
- `kotor-coop/kotor_player2/world_director/catalog.py`: `CAMP_BLUEPRINTS_BY_ZONE`, `BOSS_BY_ZONE`
- `kotor-coop/kotor_player2/world_director/director.py`: `_MANAAN_BAY_SITH_TAGS` (`g_darkjedi01`, `g_sithtroop02`, `g_sithtroop06` in `manm26ad`)
- `kotor-coop/kotor_player2/world_director/hubs.py`: `_protected_daemon_actor_ids`, `_clear_story_blockers` (faction/zone guard protecting active mercs, quests & trials), `_spawn_placeable_terminal`, `_spawn_hub_terminals`
- `kotor-coop/kotor_player2/mmo_transit.py`: `_ship_instance_for`, `_eject_guest_from_ship`, `_open_galaxy_map_menu`, `_travel_to_zone`
- `kotor-coop/kotor_player2/mmo_directory.py`: `normalize_directory_entry`, `DirectoryPublisher.build_payload`
- `kotor-coop/kotor_player2/society_sim/caravans.py`: `CARAVAN_HUB_ZONES`, `HUB_ZONE_TO_SITE`, `HUB_DISPLAY_LABELS`, `PLANET_TO_HUB_ZONE`
- `kotor-coop/kotor_player2/world_news.py`: `NEAR_ZONES` (include `'tat_m17ab'` for Tatooine Dune Sea tremor reach)
- `kotor-coop/kotor_player2/launcher_ui.html` & `tools/sandbox_server.py`: default `#sbxClientStartZone` options, `--zone` help default, and `'manm26aa'` fallbacks -> `'manm26ad'`

## Design & Contracts

- **Landing-Zone Safe Hubs (`37` K1 + `16` K2 = `53` zones):**
  - Manaan: `manm26ad` (`Manaan — Docking Bay`, `is_hub=True, is_safe_zone=True`, `DEFAULT_HUB_ZONE_ID = 'manm26ad'`), `manm26ac` (`Ahto West Central`, `city`, safe), `manm26aa` (`Ahto West`, `is_hub=True, is_safe_zone=True` secondary city hub).
  - Tatooine: `tat_m17ab` (`Tatooine — Docking Bay`, `is_hub=True, is_safe_zone=True`), `tat_m17aa` (`Anchorhead Plaza`, `is_hub=True, is_safe_zone=True` secondary city hub).
  - K1 door connectors: `kas_m22ab` (`Kashyyyk — The Great Walkway`, `wilds`), `korr_m33ab` (`Korriban — Valley Gate`, `city`, safe), `tar_m02ac` (`Taris — Upper City South`, `city`, safe), `tar_m02ab` (`Taris — Upper City North`, `city`, safe).
  - K2 docking/connector & Onderon split: `202tel` (`Citadel Station — Entertainment Module 081`, `city`, safe), `501ond` (`Onderon — Iziz Spaceport`, `city`, `is_hub=True, is_safe_zone=True`), `502ond` (`Onderon — Iziz Merchant Quarter`, `wilds`, warfront replacing `501ond` in `CONTESTABLE_WARFRONT_ZONES` and `PLANET_HUNTING_ZONE`), `602dan` (`Dantooine — Khoonda`, `city`, safe).
- **Doorway-Safe Hub Med-Station Placement:**
  - Extract `door_pts` from `nearby` (`dump.get('nearby')` passed into `_spawn_hub_terminals`) entries whose `type` contains `'door'` or `'trigger'`.
  - `_spawn_placeable_terminal(..., door_pts=())` penalizes candidates within `< 2.8m` of any door/trigger and prevents early termination near doorways.
  - `_spawn_hub_terminals` passes accumulated `occupied_terms` and `door_pts` to every hub terminal (`ebon_board`, `local_transit`, `kolto_tank`, `ops_board`, `holodeck_term`), seeds offsets with `_pick_clear_hub_spot` when `walkable_pts` are populated, and places `Sanctuary Med-Station` using compact `PLC_INFO_TERMINAL`.

## Acceptance Criteria

- Default hub and Manaan/Tatooine spaceports resolve to real ship-arrival docking bays (`manm26ad`, `tat_m17ab`) and Onderon `501ond` is a safe `is_hub=True` spaceport while `CONTESTABLE_WARFRONT_ZONES` retains 7 valid warfronts via `502ond`.
- Every walkable module transition link inside all installed retail K1 (`test-install/modules`) and K2 (`games/k2/Modules`) landing-zone graphs between Ebon Hawk arrival bays and primary city/wilds targets exists in `SANDBOX_ZONES` without any sealed connector gap.
- `Sanctuary Med-Station` placed by `_spawn_hub_terminals` stays at least `2.8m` clear of nearby doors/triggers and uses compact terminal geometry rather than protruding footlocker geometry.

## Negative & Edge-Case Checks

- Unknown/legacy client or server references (`'manm26aa'` saved `ship_planet` or `sandbox.resolve_zone('manm26aa')`) remain valid safe city zones and normalize/resolve cleanly without breaking vendor lookups or route validation.
- Placing a hub terminal candidate right next to a doorway (`< 2.8m`) is rejected/outscored in favor of a doorway-clear walkable spot even on fallback paths.
- `ModMenuScreen` galaxy map pages and `launcher_ui.html` dropdowns stay within hard row limits and render with zero console errors.

## Validation

- `NO_PROXY=127.0.0.1,localhost python -m pytest tests/test_playtest_623_landing_zones_and_transfers.py tests/test_sandbox_server.py tests/test_world_news.py tests/test_dynamic_quests.py tests/test_factions.py tests/test_hub_guides.py tests/test_hub_polish_and_auto_equip.py tests/test_mmo_bugfixes.py tests/test_mmo_social_and_combat_depth.py tests/test_all_39_zones_integrity.py tests/test_conquest.py tests/test_combined_k1_k2_galaxy.py tests/test_leads.py tests/test_mmo_crafting.py tests/test_launcher_server.py tests/test_ship_hulls.py tests/test_ship_fleet_and_crew.py tests/test_society_sim_caravans.py tests/test_server_directory.py tests/test_config_economy_crafting_hardening.py tests/test_dynamic_quests_and_origins.py tests/test_retail_item_resrefs_and_labels.py tests/test_spec_sheets.py -q` (`222 passed, 7 skipped`).
- Headless Chromium inspection of Launcher UI (`tools/launcher.py --no-browser --port 0` at `http://127.0.0.1:52354`, `final_step_30.png`, `0` console errors) via `browser` subagent.
- Note: `tests/test_zero_pause_story_off_and_raids.py:186` retains pre-existing base `6409960`/`e1fbac9` `_FakeDaemon` mock debt (`_compute_npc_damage_multiplier`) outside Slice 1 scope; line 174 (`502ond`) passes.
