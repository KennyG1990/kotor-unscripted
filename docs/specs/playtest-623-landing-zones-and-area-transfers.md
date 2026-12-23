---
id: PLAYTEST-623
title: Landing-Zone Safe Hubs, Door-Connector Sectors & Hub Med-Station Placement (#623)
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: bug, world, ui, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/{sandbox.py,area_card.py,crafting/catalog.py,world_director/catalog.py,world_director/director.py,world_director/hubs.py,world_director/world_init.py,mmo_transit.py,mmo_directory.py,mmo_vendors.py,mmo_chat/interactions.py,mmo_server/daemon_players.py,mmo_server/daemon_arrivals.py,society_sim/caravans.py,world_news.py,launcher_ui.html},tools/sandbox_server.py,tools/playtest_623_e2e_harness.py,engine/include/reone/game/gui/coopnametag.h,engine/src/libs/game/gui/hudcoop.cpp,engine/src/libs/scene/graph.cpp,engine/glsl/f_rtr_opaqmodel.glsl,engine/src/libs/game/object/area.cpp,engine/include/reone/graphics/window.h,engine/src/libs/graphics/window.cpp,engine/src/apps/engine/engine.cpp,engine/test/system/loadtelemetry.cpp,engine/include/reone/game/object/door.h,engine/src/libs/game/object/door.cpp,engine/test/game/nostory.cpp
commits: gemini/playtest-623 (Slice 1 22a487a + Slice 2A d8af14e + Slice 2B-1 d0d0c70 + Slice 2B-2 head)
validation: VERIFIED (Slices 1, 2A, 2B-1, 2B-2): Slice 1 (222 passed, 7 skipped + Launcher UI final_step_30.png + Challenger R3); Slice 2A (57 GTests passed + headless OpenGL Manaan captures + korr_m33ab k33b_dor_academy unlocked + Challenger R2 CLEAN); Slice 2B-1 (62 GTests passed + d0d0c70 deferred reveal & OnOpen strip + Challenger R2 CLEAN); Slice 2B-2 (265 passed, 2 skipped across 17 pytest suites + 5/5 live 2-client Manaan E2E with 0 orphans, Med-Station ModMenu UI verified, retail manm26ac from26a z=7.50 -> 57.50 concourse recovery verified via PNGs + Challenger PASS CLEAN)
---

# [PLAYTEST-623] Landing-Zone Safe Hubs, Door-Connector Sectors & Hub Med-Station Placement (#623)

## Problem

Playtest issue `#623` surfaced server-side world-topology blockers plus client/engine follow-ups across Manaan, Tatooine, Onderon, and corridor transitions:

1. **Wrong starting landing zones & missing door-connector sectors:** Default spawn, `ship_planet` defaults, and planet spaceports pointed Manaan to `manm26aa` (Ahto West interior) instead of its Ebon Hawk landing bay `manm26ad` (`Manaan — Docking Bay`), Tatooine to `tat_m17aa` instead of `tat_m17ab` (`Tatooine — Docking Bay`), and marked K2 Onderon's landing pad `501ond` (`Iziz Spaceport`) as an unsafe `wilds` warfront. Furthermore, 10 retail K1/K2 docking bays and intermediate door-connector modules (`manm26ad`, `manm26ac`, `tat_m17ab`, `kas_m22ab`, `korr_m33ab`, `tar_m02ac`, `tar_m02ab`, `202tel`, `502ond`, `602dan`) were missing from `SANDBOX_ZONES`, causing unlocked doorway transitions (`man26aa_door05 -> manm26ac`) to fail with `"Sector '...' is sealed"`.
2. **Sanctuary Med-Station hallway protrusion:** In `world_director/hubs.py`, `_spawn_hub_terminals` used bulky `PLC_FOOTLOCKER` at a fixed offset, omitted `occupied_terms`, and `_spawn_placeable_terminal` lacked clearance checks against nearby doors/triggers, projecting the Med-Station into the starting hallway.
3. **Client/Engine & Area-Transfer UX gaps (`Slices 2A, 2B-1, 2B-2`):**
   - **Slice 2A (C++/GLSL):** Nameplate wall LOS occlusion + `0.15m` backoff and 2D de-overlap; culled-room skybox persistence + `globals.atmosParams.w` `skyDayFactor` outdoor night continuity; `--coop-no-story` unlock of retail `Locked=1, Plot=1` corridor transition doors.
   - **Slice 2B-1 (C++):** Deferred desktop SDL window reveal until Frame 1 + `skipmovie` on join/epoch switch + granular `LOAD-1` startup stages + `Door::stripStoryScriptsForSandbox()` stripping `OnOpen` scripts on non-static linked transition doors under `--coop-no-story`.
   - **Slice 2B-2 (Python):** Full-HP/injured/combat Med-Station feedback (`npc_status`, `vfx 1011`, explicit `ModMenuScreen` & `[MED-STATION]` chat line); doorway `LinkedTo` `pending_entry_zone` / `pending_entry_waypoint` handoff (`world_init.py` `_entry_waypoints`, `mmo_transit._travel_to_zone`, `daemon_arrivals._place_arrived_guest`); **retail sub-floor waypoint Z-elevation recovery** (`_resolve_walkmesh_entry_point`, fixing retail `manm26ac` `from26a` stored at `z=7.50` so guests land on the `z=57.50` concourse instead of void); safe non-hub city HUD subtitle (`Safe city sector - PvP disabled`); curated hub vendors for `manm26ad`, `tat_m17ab`, `501ond`; and `ship_planet` default update (`DEFAULT_HUB_ZONE_ID`).

## Scope & Target Functions

- `kotor-coop/kotor_player2/sandbox.py`, `area_card.py`, `crafting/catalog.py`, `world_director/{catalog.py,director.py,hubs.py,world_init.py}`: `DEFAULT_HUB_ZONE_ID`, `SANDBOX_ZONES`, `CONTESTABLE_WARFRONT_ZONES`, `PLANET_SPACEPORT`, `PLANET_HUNTING_ZONE`, `STARTING_WORLDS`, `K2_STARTING_WORLDS`, `_MANAAN_BAY_SITH_TAGS`, `_clear_story_blockers`, `_spawn_placeable_terminal`, `_spawn_hub_terminals`, `WorldInitMixin.initialize_world` (`_entry_waypoints`)
- `kotor-coop/kotor_player2/mmo_transit.py`, `mmo_directory.py`, `mmo_vendors.py`, `mmo_chat/interactions.py`, `mmo_server/{daemon_players.py,daemon_arrivals.py}`, `society_sim/caravans.py`, `world_news.py`, `launcher_ui.html`, `tools/sandbox_server.py`: `CURATED_HUB_VENDORS` (`manm26ad`, `tat_m17ab`, `501ond` while keeping `manm26aa`/`tat_m17aa`), `_default_player_record` / `_apply_defaults` (`ship_planet` + `pending_entry_*`), `ArrivalsMixin._resolve_walkmesh_entry_point` & `_place_arrived_guest`, `_publish_mmo_hud`, `_travel_to_zone(..., entry_waypoint='')`, `kolto_tank` & `module_transition` handlers
- `engine/{include/reone/game/gui/coopnametag.h,src/libs/game/gui/hudcoop.cpp,src/libs/scene/graph.cpp,glsl/f_rtr_opaqmodel.glsl,src/libs/game/object/area.cpp,include/reone/graphics/window.h,src/libs/graphics/window.cpp,src/apps/engine/engine.cpp,include/reone/game/object/door.h,src/libs/game/object/door.cpp}`
- `engine/test/{system/loadtelemetry.cpp,game/nostory.cpp}`, `tests/test_playtest_623_landing_zones_and_transfers.py`, `tools/playtest_623_e2e_harness.py`

## Design & Contracts

- **Landing-Zone Safe Hubs (`37` K1 + `16` K2 = `53` zones):** `manm26ad`, `tat_m17ab`, and `501ond` serve as canonical `is_hub=True, is_safe_zone=True` spaceports; `502ond` replaces `501ond` in `CONTESTABLE_WARFRONT_ZONES`; all 10 K1/K2 docking/corridor connectors exist in `SANDBOX_ZONES`; safe non-hub city sectors render `Safe city sector - PvP disabled` in the sanctuary HUD rather than `HOSTILE ZONE`.
- **Doorway-Safe Hub Med-Station Placement & Feedback:** `_spawn_hub_terminals` enforces `>= 2.8m` door/trigger clearance with compact `PLC_INFO_TERMINAL`; clicking `mmo_kolto_tank` probes pre-rest `npc_status` HP/maxHP and reports exact `+X HP`, `already at full health (HP/maxHP)`, or active-combat refusal cleanly in `ModMenuScreen` + `[MED-STATION]` chat, applying `vfx 1011` on success.
- **Retail Waypoint Entry Recovery (`_resolve_walkmesh_entry_point`):** Retail KotOR modules such as `manm26ac` author inter-area entry waypoints (`from26a`, `from26d`, `from26e`) at `z = 7.50` while the concourse walkmesh sits at `z = 57.50`. Before calling `_move_guest`, `_resolve_walkmesh_entry_point` probes `safe_point` across deduplicated candidate elevations `(wz, default_z + 1.5, max(wz, default_z) + 60.0, 1024.0)` and returns the first point with `on_walkmesh=True` within `max_xy_drift=10.0m`, refusing any off-walkmesh or cross-room drop (`None`).

## Acceptance Criteria

- Default hub and Manaan/Tatooine/Onderon spaceports resolve to real ship-arrival docking bays (`manm26ad`, `tat_m17ab`, `501ond`) and `CONTESTABLE_WARFRONT_ZONES` retains 7 valid warfronts via `502ond`.
- Every walkable module transition link inside retail K1/K2 landing-zone graphs between Ebon Hawk arrival bays and primary city/wilds targets exists in `SANDBOX_ZONES` without sealed connector gaps or story `Locked=1, Plot=1` / `OnOpen` blocks under `--coop-no-story`.
- Doorway transitions (`man26aa_door05 -> manm26ac`) land at the resolved `from26a` walkmesh entry point (`entry_wp_dist <= 5.0m`, `z = 57.50` concourse) and clear `pending_entry_*` atomically.
- `Sanctuary Med-Station` stays `>= 2.8m` clear of doorways and gives explicit full-HP, healed `+X HP`, and active-combat feedback in `ModMenuScreen` and chat.

## Negative & Edge-Case Checks

- Legacy `'manm26aa'` / `'tat_m17aa'` zone references and curated vendors remain valid while `'manm26ad'`, `'tat_m17ab'`, and `'501ond'` curated vendors load cleanly.
- Non-doorway transfers clear stale `pending_entry_*`, mismatching `pending_entry_zone` or unknown waypoint tags clear without moving, and off-walkmesh or excessive XY drift (`> 10.0m`) probes refuse void drops cleanly.
- `ModMenuScreen` galaxy map/Kolto menus and `launcher_ui.html` dropdowns respect C++ limits and render with zero errors.

## Validation

- **Slice 1:** 23-suite pytest run (`222 passed, 7 skipped`), headless Chromium Launcher UI (`final_step_30.png`), Challenger R3 CLEAN.
- **Slice 2A:** `57` GTests passed (`23` suites), headless OpenGL Manaan captures + `korr_m33ab` `k33b_dor_academy` unlocked, Challenger R2 CLEAN.
- **Slice 2B-1 (`d0d0c70`):** `62` GTests passed (`21` suites) + 4/4 E2E baseline + Challenger R2 CLEAN.
- **Slice 2B-2:**
  - `python -m pytest tests/test_playtest_623_landing_zones_and_transfers.py tests/test_mmo_vendors.py tests/test_vendor_storage.py tests/test_sandbox_server.py tests/test_diegetic.py tests/test_travel_handoff.py tests/test_travel_profiles.py tests/test_transit_capacity.py tests/test_mmo_economy_and_comlink.py tests/test_mmo_bugfixes.py tests/test_mmo_social_and_combat_depth.py tests/test_hub_guides.py tests/test_hub_polish_and_auto_equip.py tests/test_ship_hulls.py tests/test_ship_fleet_and_crew.py tests/test_all_39_zones_integrity.py tests/test_spec_sheets.py -q`: `265 passed, 2 skipped` (`0` failed, `118.04s`).
  - `python tools/playtest_623_e2e_harness.py` (isolated K1 archive, `visible=False`, ephemeral UDP `!= 27015`, `REONE_COOP_LOOPBACK=1`): **`5/5 PASS | orphans=0 | all_passed=True`** (exit code `0`):
    - Check 1 (`LOAD-1`): `loaded=1625`, `errors=0`, `has_shaders=True`, `has_archive_idx=True`, `has_menu_init=True`.
    - Check 2 (`manm26ad` safety): `alive_sith=[]`, `mmo_kolto_tank` `min_med_door_dist=9.7m`.
    - Check 3 (`2-client sync & OpenGL capture`): `moved=1.8m`, `drift=0.0m`, `anim='run'`, `perf window` `26`/`21` frames (`20.69`/`26.84ms` avg), `playtest623_e2e_manm26ad_two_clients.png` `mean_rgb=[51.4, 66.0, 81.1]`.
    - Check 3B (`Kolto Med-Station UI`): `KOLTO BACTA STATION` + `BTN_BACK` visible, `[MED-STATION] ManaanOne: already at full health (12/12 HP) - Force & rested abilities refreshed.`, `playtest623_e2e_kolto_medstation.png` `mean_rgb=[13.4, 17.8, 31.1]`.
    - Check 4 (`man26aa_door05 -> manm26ac` doorway transfer): `entry_wp_dist=0.01m`, `wp_raw_z=7.5 -> c1_z_26ac=57.5`, `pending_cleared=True`, `sealed_events=[]`, `c2_module='manm26ad'`, `playtest623_e2e_manm26ac_transferred.png` `mean_rgb=[79.8, 100.0, 119.0]`.
  - Visual PNG inspection via `read_file` confirmed crisp unclipped Kolto scan UI and `ManaanOne` standing on the lit Ahto West Central concourse floor between the Selkath guards with `[SANCTUARY - SAFE ZONE] / Safe city sector - PvP disabled`.
  - Independent `research` Challenger (`PLAYTEST-623 Slice 2B-2 Challenger`): `VERDICT: PASS (CLEAN)` (`0` blockers, `265 passed, 2 skipped` independently re-verified, `mmo_vendors.py` hunks strictly disjoint from `codex/galaxy-market`).
