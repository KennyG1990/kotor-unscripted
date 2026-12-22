---
id: PLAYTEST-623
title: Landing-Zone Safe Hubs, Door-Connector Sectors & Hub Med-Station Placement (#623)
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: In Progress
labels: bug, world, ui, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/{sandbox.py,area_card.py,crafting/catalog.py,world_director/catalog.py,world_director/director.py,world_director/hubs.py,mmo_transit.py,mmo_directory.py,society_sim/caravans.py,world_news.py,launcher_ui.html},tools/sandbox_server.py,tools/playtest_623_e2e_harness.py,engine/include/reone/game/gui/coopnametag.h,engine/src/libs/game/gui/hudcoop.cpp,engine/src/libs/scene/graph.cpp,engine/glsl/f_rtr_opaqmodel.glsl,engine/src/libs/game/object/area.cpp,engine/include/reone/graphics/window.h,engine/src/libs/graphics/window.cpp,engine/src/apps/engine/engine.cpp,engine/test/system/loadtelemetry.cpp,engine/include/reone/game/object/door.h,engine/src/libs/game/object/door.cpp,engine/test/game/nostory.cpp
commits: gemini/playtest-623 (Slice 1 22a487a + Slice 2A d8af14e + Slice 2B-1 deferred reveal, linked OnOpen strip & 2-client Manaan E2E); see Project #9
validation: VERIFIED (Slice 1): 222 passed, 7 skipped across 23 pytest suites + Challenger R3 + retail K1/K2 checks + Launcher UI gate (final_step_30.png, 0 errors); VERIFIED (Slice 2A): 57 GTests passed (0 failed, 23 suites) + headless OpenGL Manaan captures (manm26aa noon luma 109.95 -> midnight 26.92, manm26ad bay 94.24, 0 shader errors) + korr_m33ab k33b_dor_academy unlocked + Challenger R2 CLEAN; VERIFIED (Slice 2B-1): 62 GTests passed (0 failed, 21 suites) + 4/4 live 2-client Manaan E2E checks (LOAD-1 1626 resources / 0 errors, manm26ad mmo_kolto_tank 9.7m, coopmove drift 0.0m, man26aa_door05 -> manm26ac transfer without bounce, 0 orphans, inspected PNGs) + Challenger R2 CLEAN; Slice 2B-2 interactions/vendors held on #183/codex/galaxy-market
---

# [PLAYTEST-623] Landing-Zone Safe Hubs, Door-Connector Sectors & Hub Med-Station Placement (#623)

## Problem

Playtest issue `#623` surfaced two server-side world-topology blockers plus client/engine follow-ups:

1. **Wrong starting landing zones & missing door-connector sectors:** Default spawn and planet spaceports point Manaan to `manm26aa` (Ahto West plaza interior) instead of its Ebon Hawk landing bay `manm26ad` (`Manaan — Docking Bay`), Tatooine to `tat_m17aa` (Anchorhead street) instead of `tat_m17ab` (`Tatooine — Docking Bay`), and mark K2 Onderon's landing pad `501ond` (`Iziz Spaceport`) as an unsafe `wilds` warfront. Furthermore, 10 retail K1/K2 docking bays and intermediate door-connector modules (`manm26ad`, `manm26ac`, `tat_m17ab`, `kas_m22ab`, `korr_m33ab`, `tar_m02ac`, `tar_m02ab`, `202tel`, `502ond`, `602dan`) are missing from `SANDBOX_ZONES`, so walking through an unlocked door (such as Ahto West's `man26aa_door05 -> manm26ac`) fails with `"Sector '...' is sealed"`.
2. **Sanctuary Med-Station hallway protrusion:** In `world_director/hubs.py`, `_spawn_hub_terminals` uses bulky `PLC_FOOTLOCKER` at a fixed negative offset `(bx - 3.2, by + 2.2, bz)`, omits `occupied_terms` from `avoid_pts`, and `_spawn_placeable_terminal` has no clearance check against nearby doors/triggers, projecting the Med-Station into the Ahto West starting hallway.
3. **Slice 2:**
   - **Slice 2A (DONE in C++/GLSL):** NPC nameplate wall LOS occlusion with `0.15m` camera-wall backoff (`advanceCoopNameTagLosOrigin`, `2.38m` Force Combo Primer LOS + viewport clamping) and priority/distance 2D de-overlap (`resolveCoopNameTagOverlaps` with `1e-3f` ULP lift clearance); culled-room skybox persistence (`sceneRootsHaveSkyboxMesh(_modelRoots)`) and explicit outdoor day factor (`globals.atmosParams.w -> skyDayFactor`) in `f_rtr_opaqmodel.glsl` for plaza-to-sky night continuity; `--coop-no-story` unlock of retail `Locked=1, Plot=1` corridor transition doors (`Area::loadDoors` & `Area::purgeSandboxStoryObjects`).
   - **Slice 2B-1 (DONE in C++/E2E):** Deferred SDL window reveal (`SDL_WINDOW_HIDDEN` -> `Window::reveal()` on `Engine::run()` Frame 1 + `_game->applyDisplayModeChange()`), `skipmovie` on `--join` & `performEpochSwitch`, granular `LOAD-1` startup stages (`init/shaders`, `mount_k1` indexing & menus), `Door::stripStoryScriptsForSandbox()` stripping story `OnOpen` scripts on non-static linked transition doors under `--coop-no-story` (`man26aa_door05 -> manm26ac` and 8 sibling retail K1/K2 linked doors), and live 2-client Manaan E2E verification (`tools/playtest_623_e2e_harness.py`).
   - **Slice 2B-2 (deferred pending `#183 ALIGN-1` & `codex/galaxy-market`):** full-HP Med-Station feedback & doorway entry-waypoint arrival (`mmo_chat/interactions.py`), curated hub vendor/bazaar support for `manm26ad` & `tat_m17ab` (`kotor_player2/mmo_vendors.py`), and initial `ship_planet` seeding (`kotor_player2/mmo_server/daemon_players.py`).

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
- `engine/include/reone/game/gui/coopnametag.h` & `engine/src/libs/game/gui/hudcoop.cpp`: `CoopNameTagLayoutItem`, `advanceCoopNameTagLosOrigin`, `resolveCoopNameTagOverlaps`, `isNameTagOccludedByWall`, `HUD::renderCoopNameTags` (priority/overlap/wall LOS + Force Combo Primer clamping)
- `engine/src/libs/scene/graph.cpp` & `engine/glsl/f_rtr_opaqmodel.glsl`: `nodeHasSkyboxMesh`, `sceneRootsHaveSkyboxMesh`, `SceneGraph::updatePresentation`, `SceneGraph::render` (`globals.atmosParams.w` `skyDayFactor`), and `skyDayFactor` outdoor lightmap/rim attenuation
- `engine/src/libs/game/object/area.cpp`: `Area::loadDoors`, `Area::purgeSandboxStoryObjects` (unsealing non-static linked plot/key transition doors and stripping story `OnOpen` scripts on non-static linked transition doors under `--coop-no-story`)
- `engine/include/reone/game/object/door.h` & `engine/src/libs/game/object/door.cpp`: `Door::stripStoryScriptsForSandbox`, `Door::unsealPlotLockForSandbox`
- `engine/include/reone/graphics/window.h` & `engine/src/libs/graphics/window.cpp`: `Window::init` (`SDL_WINDOW_HIDDEN`), `Window::reveal`, `Window::isRevealed`, `Window::applyDisplayMode`, `Window::deinit`
- `engine/src/apps/engine/engine.cpp`: `Engine::init`, `Engine::initGameSession`, `Engine::performEpochSwitch`, `Engine::run` (deferred desktop reveal + `skipmovie` on join/epoch switch + granular `loadtelemetry::emitStage` milestones)
- `engine/test/system/loadtelemetry.cpp` & `engine/test/game/nostory.cpp` & `tools/playtest_623_e2e_harness.py`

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
- **Slice 2A C++/GLSL:**
  - `engine/build/bin/tests.exe --gtest_filter="*NoStory*:*CoopNameTag*:*StepF*:*Shader*:*Mesh*:*RoomOcclusion*:*DeterministicWeather*:*SceneGraph*"`: `57 passed` (`23` suites, `0` failed), covering `CoopNameTagLayout.*` (nearest/priority ordering, crowd suppression, ULP lift & negative `maxLiftSteps`, `advanceCoopNameTagLosOrigin`), `NoStoryTest.linked_plot_transition_door_unseals_under_nostory_and_stays_locked_in_story`, `StepF7GraphicsPolishAndPerf.night_outdoor_lightmap_and_rim_scale_by_sky_day_factor`, and `SceneGraph.outdoor_skybox_persists_in_render_when_containing_room_is_culled` (including `atmosParams.w` storm & night checks).
  - Headless OpenGL `engine.exe` captures (`1280x720`, `REONE_COOP_LOOPBACK=1`, `--coop-no-story`, retail K1 archive): `manm26aa` noon `luma 109.95` vs midnight `luma 26.92` (`slice2a_manm26aa_noon.png`, `slice2a_manm26aa_midnight.png`), `manm26aa` night doorway `luma 26.85` (`slice2a_manm26aa_doorway_midnight.png`), `manm26ad` Docking Bay `luma 94.24` (`slice2a_manm26ad_bay.png`), `0` shader errors, `0` orphan `engine.exe`, and `korr_m33ab: k33b_dor_academy` verified `locked: false`.
  - Independent `research` Challenger R2 (`VERDICT: CLEAN`).
- **Slice 2B-1 C++ & 2-Client Manaan E2E:**
  - `engine/build/bin/tests.exe --gtest_filter="*LoadTelemetry*:*Window*:*NoStory*:*Transitions*:*LinkedDoorTransition*:*CoopNameTag*:*SceneGraph*:*Shader*"`: `62 passed` (`21` suites, `0` failed), including `LoadTelemetryTest.DedicatedWindowStartsHiddenRevealIsSafeNoOpAndStartupStagesStream` and `NoStoryTest.linked_transition_door_with_onopen_becomes_area_exit_under_nostory`.
  - `python tools/playtest_623_e2e_harness.py` (isolated K1 archive, `visible=False`, ephemeral UDP `!= 27015`, `REONE_COOP_LOOPBACK=1`): `4/4 PASS | orphans=0 | all_passed=True` (`LOAD-1` 1626 resources / 0 errors with `shaders` + `indexing` + `menus` + `ready`; `manm26ad` 0 Sith ambushers & `mmo_kolto_tank` `9.7m` clear; 2-client `coopmove` displacement `1.26m`, `drift=0.0m`, `anim='run'`, `perf window` `40`/`38` frames `5.84`/`6.22ms` avg, `playtest623_e2e_manm26ad_two_clients.png` `mean_rgb=[58.9, 75.2, 94.5]`; organic `mmo_ebon_board` -> `manm26aa` + `man26aa_door05` -> `manm26ac` doorway transfer without bounce or `"is sealed"` while `ManaanTwo` stays in `manm26ad`, `playtest623_e2e_manm26ac_transferred.png` `mean_rgb=[85.3, 104.6, 123.6]`), both PNGs visually inspected via `read_file`.
  - Independent `research` Challenger R2 (`VERDICT: CLEAN`, `0` file overlap with sibling worktrees).
- Note: `tests/test_zero_pause_story_off_and_raids.py:186` retains pre-existing base `6409960`/`e1fbac9` `_FakeDaemon` mock debt (`_compute_npc_damage_multiplier`) outside Slice 1 scope; line 174 (`502ond`) passes.
