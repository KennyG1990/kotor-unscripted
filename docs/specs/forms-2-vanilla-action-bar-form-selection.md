---
id: FORMS-2
title: Restore Vanilla Action-Bar Form Selection and Retire the F2/F3 Form Hotkeys
repo: kotor-unscripted
milestone: v0.9.0-ux-combat
status: Done
labels: enhancement, ui, ux, combat, engine, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{src/libs/game/{gui/actionbar.cpp,gui/hud.cpp,gui/hudcoop.cpp,gamekeys.cpp,keymap.cpp,d20/forms.cpp,action/castspellatobject.cpp},include/reone/{game/{game.h,keymap.h,d20/forms.h,gui/hud.h},resource/di/module.h},test/game/{k2prestige.cpp,c03stats.cpp}}
commits: 0dad9ca
validation: validation/2026-12-10-forms2-action-bar-form-selection.json
---

# [FORMS-2] Restore Vanilla Action-Bar Form Selection and Retire the F2/F3 Form Hotkeys

## Problem

Goal: lightsaber and Force forms are picked the normal way, not with F2/F3. Until Wave 3 (`fcf6dfb`, HOTBAR-1) the forms a character knew were listed in the action-bar slot that holds personal Force powers (`ActionBar::update`, slot 0), and the active form carried a `*` badge (`actionbar.cpp:201`, from MMO-BUG-5). This was upstream kotor-coop's behaviour, and FORMS-1 (`65d63fe`) kept it. HOTBAR-1 deleted that loop and moved form selection to F2/F3 hotkeys with a `[F2/F3] <form>` label drawn above the action bar.

## Scope & Target Functions

What F2/F3 added, and what this spec does with each piece:

- **Restore:** `engine/src/libs/game/gui/actionbar.cpp` slot 0, the loop over `forms::kShiiCho..kMastery` that HOTBAR-1 deleted. Keep FORMS-1's guard `_services.game.spells.get(static_cast<SpellType>(forms::kShiiCho))` so forms still work in plain KotOR (no `--k2game`). Remove the HOTBAR-1 comment there.
- **Remove:** `Game::cycleActiveForm` (`gamekeys.cpp`), its declaration in `game.h`, and its dispatch from the key handler.
- **Remove:** `KeyAction::FormPrev` / `KeyAction::FormNext` and their F2/F3 entries (`keymap.h`, `keymap.cpp:74-75`).
- **Remove:** the form label block in `HUD::renderQuickWheelAndFormPill` (`hudcoop.cpp`, the `"[F2/F3] " + fName` label). Rename the function once only the quick wheel is left (the mount label goes in MOUNT-2).
- **Remove:** `forms::cycleKnownForm` (`forms.h` / `forms.cpp`). Its only caller is the F2/F3 path.
- **Replace:** the F2/F3 tests in `engine/test/game/k2prestige.cpp` (around lines 762-796: `cycleKnownForm` and the keymap's F2/F3 checks).
- **Keep, untouched:** the `*` badge (`actionbar.cpp:201`); choosing the active form again to drop it (`castspellatobject.cpp:98`); `activeForm` in `coopCharacterSheet` and in the 4-bit progress field; stance auras; enemy form AI; Shien's bolt redirect; `forms::shortFormName` (still used by floating text and `coopgame.cpp` harness output).
- **Docs:** HOTBAR-1 keeps its quick-wheel half (redesign tracked in HOTBAR-2); its F2/F3 half is withdrawn here.

## Design & Contracts

- Known forms appear after the personal Force powers in action-bar slot 0, in spells.2da order, and only forms the leader knows are listed. Lightsaber forms are listed even without a lightsaber equipped, as before Wave 3 (`saberFormInEffect` already ignores them without a saber).
- Choosing a form casts it through the same `CastSpellAtObjectAction` path the action bar uses for powers. On a co-op guest, the action-bar path must reach the host as `CommandType::UsePower`, the same command F2/F3 sent.
- Saved key bindings are stored by action name. A settings file that still lists `FormPrev` / `FormNext` must load without errors and without rebinding F2/F3 to anything.
- Before closing, compare against unmodded KotOR II. Run a hidden TSL session (or `--k2game` merge), capture the HUD with forms known, and record whether forms share the Force-power quick slot. The pre-Wave-3 layout is the expected answer, but no web source could confirm it.

## Acceptance Criteria

- No F2/F3 form hotkeys and no `[F2/F3]` label remain anywhere in the engine or HUD.
- Forms are chosen from the action bar on both host and guest. The `*` badge marks the active form on both, and the stance aura matches across clients.

## Negative & Edge-Case Checks

- With no forms known, slot 0 shows only Force powers, with no empty entries.
- A user settings file that still holds `FormPrev=F2` / `FormNext=F3` loads cleanly.
- A debilitated or dead leader cannot change form from the action bar.
- Plain KotOR without `--k2game` still lists the standalone-injected forms (FORMS-1 `StandaloneFormsTwoDAs`).

## Validation

- Build `engine` and `tests` with `cmake --build ... --parallel 10`; run the full GTest suite and the replaced form/action-bar tests.
- Run the friend checks: `tools/smoke_reone.py` (free and story) and `tools/friend_seat_bot_check.py`.
- Hidden-game captures: action-bar slot 0 open with forms listed and the `*` on the active form, on host and on a guest client. Look at the frames before reporting.
- 2-client check: a guest picks a form from the action bar, and the host shows the same `activeForm` and aura.

## Results (2026-12-10)

Build string `reone-coop/p15/kotor-unscripted-2026.12-mp2`, unchanged, because the wire is unchanged. Record: `validation/2026-12-10-forms2-action-bar-form-selection.json`.

- GTest: 4,229 run, 4,216 passed, 13 skipped (the usual skips), 0 failed. The F2/F3 cycle test is gone. New checks: known forms are listed in spells.2da order; a saved `FormPrev=F2` / `FormNext=F3` loads without binding F2 or F3; a form cast sets the active form and a second cast drops it; a stunned or dead caster is refused; an unknown form is never set.
- Python: 45 passed across the holodeck, sandbox, sandbox-server, minigame-store, chaos-soak and spec-sheet suites.
- Hidden game (headless, loopback, disposable copies): 20 of 20. Plain KotOR, host and guest: slot 0 has no form entries until a form is known, then lists Shii-Cho, Soresu and Force Channel; F2 changes nothing; the host picks Soresu from slot 0 and its label reads "Form III: Soresu *"; the guest picks Shii-Cho from its own slot 0, the request reaches the host as `UsePower`, and host and guest both show Shii-Cho active, with the `*` on the guest's label. KotOR II merge (`--k2game`, KotOR II interface): slot 0 lists "Determination (Shii-Cho Lightsaber Form)", "Resilience (Soresu Lightsaber Form)" and "Force Channel", and clicking one sets it. The frames were looked at before this was written.
- KotOR II comparison: the spec allowed the `--k2game` merge as the comparison. It shows our layout (forms share the personal Force-power slot, the active one starred) under the KotOR II interface. It does not show what unmodded KotOR II does, and no source confirmed that, so that question stays open.
- Friend checks: `friend_seat_bot_check.py` 9 of 9, `smoke_reone.py` free 32 of 32 and story 24 of 24.
- Found on the way: without `--k2game` the forms never reached the game. `ResourceModule::twoDas()` gave the game's services (Spells among them) the base tables and skipped FORMS-1's `StandaloneFormsTwoDAs`, while `ResourceServices` already got the right set. Fixed in `0dad9ca`. A unit test cannot build `ResourceModule` (it needs a game install), so the hidden check covers it.
- Harness note: after a new game the HUD's status summary ("Journal Entry Added") is modal and takes every click and key. Hidden checks that drive the HUD must OK it first (`closescreen`).
