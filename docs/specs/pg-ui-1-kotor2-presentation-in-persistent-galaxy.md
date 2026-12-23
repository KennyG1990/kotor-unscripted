---
id: PG-UI-1
title: Complete KotOR II Presentation Across Persistent Galaxy Overlays, Server Menus, Dialogue, and Pazaak
repo: kotor-unscripted
milestone: v0.9.0-ux-combat
status: Done
labels: enhancement, ui, ux, graphics, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{include/reone/game/{hudpresentation.h,gui/{cooppalette.h,conversation.h}},src/libs/game/CMakeLists.txt,src/libs/game/gui/{hudchat.cpp,hudcoop.cpp,modmenu.cpp,coopmenu.cpp,saveload.cpp,optionspanels.cpp,computer.cpp,computercam.cpp,pazaak.cpp},test/game/p1k2menus.cpp}
commits: Pending merge to main
validation: validation/2026-12-23-pg-ui-k2-presentation.json
---

# [PG-UI-1] Complete KotOR II Presentation Across Persistent Galaxy Overlays, Server Menus, Dialogue, and Pazaak

## Problem

Under Combined / Persistent Galaxy mode (`--hud k2` over a KotOR I host/client runtime), vanilla HUD and core in-game tabs already loaded TSL `_p` layouts, while Persistent Galaxy's custom HUD chrome (`HoloChat`, Sanctuary badge, Objective Tracker, Raid Boss Ward frame, Quick Wheel, Reconnect banner), `ModMenuScreen` / `CoopMenu` server panels, `savename` popups, options scrollbar thumbs, and `Conversation` / `Computer` / `ComputerCam` / `Pazaak` screens stayed locked to KotOR I blue palettes or `PresentationFamily::Game` layouts.

## Scope & Target Functions

- `engine/include/reone/game/gui/cooppalette.h`: add `CoopHudPalette` and `coopHudPalette(bool tsl)` supplying K2 obsidian-jade chrome when `tsl` is true and preserving exact K1 cyan/navy values when false.
- `engine/src/libs/game/gui/hudchat.cpp` (`HUD::renderCoopChat`) and `engine/src/libs/game/gui/hudcoop.cpp` (`HUD::renderCoopNameTags`, `HUD::renderMmoHudOverlays`, `HUD::renderQuickWheel`, `HUD::renderCoopReconnectOverlay`): apply `coopHudPalette(isTSL())` across custom co-op overlays.
- `engine/src/libs/game/gui/modmenu.cpp`, `engine/src/libs/game/gui/coopmenu.cpp`, `engine/src/libs/game/gui/saveload.cpp`, and `engine/src/libs/game/gui/optionspanels.cpp`: apply `fillK2SectionStrip`, `enableK2ButtonBodyFill`, `setTintBorderFill(true)`, `savename` popup tinting, and K2 `_baseColor` scroll-thumb tinting when `isTSL()` without hiding standalone titles (`LBL_TITLE`).
- `engine/include/reone/game/gui/conversation.h`, `engine/src/libs/game/gui/computer.cpp`, `engine/src/libs/game/gui/computercam.cpp`, `engine/src/libs/game/gui/pazaak.cpp`, and `engine/include/reone/game/hudpresentation.h`: route `Conversation`, `ComputerCamGUI`, and Pazaak screens through `PresentationFamily::Hud` / `PresentationFamily::Menu` and key layout/art selection off `isTSL()` while keeping `_game.isTSL()` game rules unchanged and keeping `GalaxyMap` on `PresentationFamily::Game`.
- `engine/test/game/p1k2menus.cpp`: unit tests for `coopHudPalette`, `--hud k2` `_p` presentation routing, K1-only fallback, and `GalaxyMap` isolation.

## Design & Contracts

- **Server & Rules Authority Preservation:** Presentation changes (`isTSL()`) never alter `_game.isTSL()` or gameplay/module rules (`conversation.cpp`, `dialog.cpp` ordinals, Pazaak match rules, MMO server authorities).
- **K1 Fallback Preservation:** When `--hud k1` or without `--k2game`, `coopHudPalette(false)` returns identical K1 RGBA values and all converted screens load base K1 `.gui` resRefs and textures.
- **GalaxyMap Isolation:** `GalaxyMap` remains on `PresentationFamily::Game` because its planet button tags (`guitag`) map to the running game's `planetary.2da`; Persistent Galaxy interstellar travel uses server `mmo_transit` / `ModMenuScreen`.
- **Standalone Title Integrity:** `ModMenuScreen` and `CoopMenu` render outside `InGameHost`, so `useK2ShellTitle` is never called on their `LBL_TITLE`.

## Acceptance Criteria

- In a K1 session with `--hud k2 --k2game <K2_DIR>`, HoloChat, Sanctuary/Objective overlays, Quick Wheel, Reconnect banner, `ModMenuScreen`, `CoopMenu`, `savename` popups, `DialogGUI`, `ComputerGUI`, `ComputerCamGUI`, and Pazaak screens present cohesive K2 obsidian-jade chrome and `_p` layouts.
- In a K1-only session (`--hud k1`, no `--k2game`), visual presentation and HUD palette remain unchanged from K1.
- C++ GTests, Python regressions (`pytest`, `ruff`), friend/smoke harnesses (`friend_seat_bot_check`, `smoke_reone` free & story), and 1080p live hidden-game visual captures pass with zero orphan engine processes.

## Negative & Edge-Case Checks

- `P1K2MenusProfile` verifies that converted screens fall back to K1 resRefs and `presentsTSL() == false` under both `--hud k1` and `--hud k2` without `--k2game`.
- `GalaxyMap` continues to report `presentsTSL() == false` and `"galaxymap"` in a K1 session even when `--hud k2` is active.
- `ComputerGUI::hideK1StaticBands()` keys off `isTSL()` so K1 static-band hiding never suppresses controls on K2 `computer_p.gui` layouts.

## Validation

- Targeted C++ GTests (`*P1K2Menus*:*ModMenu*:*CoopChat*:*Pazaak*:*Dialog*:*Computer*:*GalaxyMap*:*CoopNet*`): `358/358` passed (`633 ms`).
- Full C++ GTests (`tests.exe --gtest_brief=1`): `4492` ran, `4479` passed, `13` skipped, `0` failed (`154858 ms`).
- Live hidden-game `1920x1080` visual suite (`8/8` checks passed, `0` orphan engines): inspected K2 HoloChat/Sanctuary/Objective/BossWard, Quick Wheel, remote `ModMenuScreen` (`optionsmain_p`), Trask dialogue (`dialog_p`), active Pazaak board (`pazaakgame_p` with `pcards_*_p`/`pz_playerlite*`), and K1-only fallback (`--hud k1`).
- Engine & Python regressions: `friend_seat_bot_check.py` `9/9`, `smoke_reone.py --mode free` `32/32`, `smoke_reone.py --mode story` `24/24`, `ruff` (`0` errors), and targeted Python `pytest` (`81 passed in 109.52s`, including `test_spec_sheets.py` and `test_repo_path_hygiene.py`).
- Sanitized validation report: `validation/2026-12-23-pg-ui-k2-presentation.json`.
