# KotOR: Unscripted — Ebon Hawk Interplanetary Travel & Top-Right HUD Clearance

**Date:** 2026-12-02  
**Lane:** FULL (`Status: VERIFIED`)  
**Repos:** `kotor-coop-player2` (`self-directed-levelup` @ `7e6f6ca`), `kotor-coop` (`self-directed-build` @ `d752591`)

---

## Required Task Record

```text
Task: Ebon Hawk Interplanetary Travel & Top-Right MMO HUD Clearance
Lane: FULL | Status: SPECIFIED -> VERIFIED

BASELINE:
- `kotor-coop-player2` (`self-directed-levelup` @ `7e6f6ca`), `kotor-coop` (`self-directed-build` @ `d752591`).
- `ENGINE_PROCS=0`, `test-install/Override=0`, pre-existing launcher & PvP/Non-Force files preserved.

RECONCILE:
- Top-right MMO HUD (`src/libs/game/gui/hudcoop.cpp`, `include/reone/game/gui/hud.h`): `renderMmoHudOverlays()` placed `[SANCTUARY - SAFE ZONE]` and the Objective card at fixed `curY = 14.0f * scale`, overlapping the top-right vanilla HUD toolbar (`LBL_MENUBG`, `BTN_EQU`, `BTN_INV`, `BTN_CHAR`, `BTN_ABI`, `BTN_MSG`, `BTN_JOU`, `BTN_MAP`, `BTN_OPT`).
- Travel flow (`kotor_player2/sandbox.py`, `kotor_player2/sandbox_server.py`): Cross-planet teleports were exposed from city hubs, wild extraction shuttles, `!travel`, and `!flashpoint` without boarding the Ebon Hawk (`ebo_m12aa`).
- Cross-shard party state discovered during live harness: `_evict_player` called `_leave_party_by_name(gname)` and `players.json` lacked `party_id`/`party_leader`, causing multi-member parties transferring together via Ebon Hawk to split on subsequent jumps.

PLAN:
- C++ HUD Clearance: Implement `HUD::mmoSidePanelTopY` to compute the bottom extent of any top-band vanilla control horizontally overlapping `[panelX - 8*scale, panelX + panelW + 8*scale]` and offset the MMO Sanctuary/Objective stack below `ctrlBottom + 10.0f * scale`, plus K1HUD GTest and updated `FORCE WARD` text (`2P COMBO OR !TECH!`).
- Ebon Hawk Travel Rules: Register `ebo_m12aa` (`ship`), `PLANET_SPACEPORT`, `same_planet_zones`, and `validate_travel_route` in `sandbox.py`; block direct cross-planet `!travel`/`!flashpoint` with `[EBON HAWK REQUIRED]`; replace cross-planet `shuttle_term` with `ebon_board` (at Spaceports/Flashpoint) and `local_transit` (non-spaceport zones); register retail `GalaxyMap` + spawn `ebon_ramp` + `kolto_tank` inside `ebo_m12aa`; persist `ship_planet`, `party_id`, and `party_leader` across shards.
- Negative checks: cross-planet `!travel` refused from both hub (`manm26aa`) and wilderness (`danm14aa`), cross-planet `!travel` from `danm13` refused prior to boarding, `!flashpoint` refused off-ship, and un-boardable routes from non-spaceport zones redirected to the planet's Spaceport.

IMPLEMENT:
- C++ (`kotor-coop-player2`):
  - `include/reone/game/gui/hud.h`, `src/libs/game/gui/hudcoop.cpp`: Added `HUD::mmoSidePanelTopY`, wired into `renderMmoHudOverlays()`, updated `FORCE WARD` label to `FORCE WARD (80% DR) - 2P COMBO OR !TECH!`.
  - `test/game/k1hud.cpp`: Added `K1HUD.mmo_side_panel_top_y_clears_top_right_menu_strip` and `K1HUDTestAccess::mmoTopY`.
- Python (`kotor-coop`):
  - `kotor_player2/sandbox.py`: Added `EBON_HAWK_ZONE_ID`, `PLANET_SPACEPORT`, `ebo_m12aa` in `SANDBOX_ZONES`, Ebon Hawk `ZONE_ALIASES`, `same_planet_zones`, and `validate_travel_route`.
  - `kotor_player2/sandbox_server.py`: Added `ship_planet`, `party_id`, `party_leader` in `_ensure_player`; cross-shard party persistence & reconstruction in `_handle_party_command`, `_leave_party_by_name(..., evicting=...)`, `_evict_player`, and `_provision_new_guests`; `ship` wild spawn suppression and `ebo_m12aa` terminal setup (`galaxy_map` native `GalaxyMap` registration + corridor `kolto_tank` + `ebon_ramp`); `ebon_board`/`local_transit` spawning; `_chart_ebon_hawk_course`, `_open_galaxy_map_menu`, `_travel_to_zone` enforcement, `!board`/`!flashpoint` gating, and `_publish_mmo_hud` Ebon Hawk card.
  - `tests/test_sandbox_server.py`, `tools/mmo_systematic_overhaul_harness.py`: Updated travel/terminal tests and extended live harness to verify `manm26aa -> ebo_m12aa -> fp_enclave -> ebo_m12aa -> danm13 -> danm14aa` + negative teleport blocks + 4 PNG captures.
- Staged binaries into `kotor-coop/play/fork/` (`sha256: 3b14629f1ad51e1dfe81ecd5fe47a06db8fba7b66310df89369da409f7215930`).

VALIDATE:
- C++ Release Build (`build_cpp.cmd`): PASSED (`251/251`, exit `0`).
- C++ Filtered GTests (`*K1HUD*:*Dedicated*:*Coop*:*Protocol*:*Roundtrip*:*NetCoverage*:*Chat*:*StepF*:*Tactical*:*Shader*:*Graphics*:*BlasterDeflection*`): PASSED (`434/434` across `77` suites, `7971 ms`, exit `0`).
- Fork Staging & Preflight (`stage_engine.py` + `preflight.check_engine_integrity`): PASSED (`status: "pass"`).
- Python PyTests (`NO_PROXY=127.0.0.1,localhost pytest` across 6 test files): PASSED (`38/38` in `26.72s`, exit `0`).
- Live Multi-Shard Harness (`NO_PROXY=127.0.0.1,localhost python kotor-coop/tools/mmo_systematic_overhaul_harness.py`): PASSED (`ALL_PASSED=True (29/29)`, exit `0`), including live `cross_planet_teleport_rejected_in_hub`, `ebon_hawk_shard_booted`, `both_party_boarded_ebon_hawk`, `shot_ebon_hawk_captured`, `galaxy_map_menu_opened`, `ebon_hawk_course_charted_fp`, `boarding_ramp_menu_opened`, `fp_2p_force_combo_shattered_ward`, `fp_nonforce_tech_shattered_ward`, `open_world_danm14aa_not_safe_zone`, `cross_planet_teleport_rejected_in_wild`, and `open_world_pvp_order_and_optin_verified`.
- Visual Inspection (`1920x1080` PNGs): `mmo-hub-terminals-and-hud.png`, `mmo-remote-modmenu-shuttle.png`, `mmo-ebon-hawk-cockpit.png`, and `mmo-raid-hud-primer-and-custom-boss.png` verified cleanly rendered with all 7 vanilla top-right toolbar icons completely uncovered above the MMO HUD panels and `[PARTY]` badges preserved across shards.
- Runtime Hygiene: `ENGINE_PROCS=0`, `OVERRIDE_FILES=0`.

REVIEW:
- Top-right vanilla toolbar icons completely uncovered -> done (evidenced via `mmoSidePanelTopY` GTest + live `1920x1080` PNG captures).
- Interplanetary & Flashpoint travel requires boarding Ebon Hawk, plotting Galaxy Map, and taking Boarding Ramp -> done (evidenced in pytest + live 4-shard loop).
- Same-planet travel allowed via local surface transit / spaceport hatch without cross-planet teleporting -> done (evidenced).

CLOSE:
- All checks passed (`29/29` live, `434/434` GTests, `38/38` pytest). Remaining work is the Git commit/push.
- Suggested commit title: `feat(mmo): require Ebon Hawk for interplanetary travel and clear top-right HUD toolbar`

AAR:
- Triggers: Live multi-shard harness exposed cross-shard party loss (`AriaVanguard` disembarking `ebo_m12aa` without `KiraSentinel`) because `_evict_player` cleared `self.parties` without `players.json` party persistence; first cockpit shot placed `kolto_tank` beside `GalaxyMap`.
- Sustain: Testing real multi-hop shard transfers in a live dedicated engine cluster immediately caught real multi-shard state sync issues that single-shard unit tests masked.
- Improve approach: Persist any multi-shard social grouping (`party_id`, `party_leader`, `ship_planet`) in shared `players.json` and only clear persistent membership on explicit leave/kick (`evicting=False`).
- Improve tools: No changes needed; `_wait_clients_ready` pumping `cluster.step_all()` kept multi-shard transitions deterministic.
- Highest-risk evidenced weakness: None open (`ALL_PASSED=True (29/29)`, `ENGINE_PROCS=0`, `OVERRIDE_FILES=0`).
```
