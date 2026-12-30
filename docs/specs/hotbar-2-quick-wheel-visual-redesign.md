---
id: HOTBAR-2
title: Quick Wheel Visual Redesign (Soft Rounded Slots, Small Icons, 1.5x Hover Growth)
repo: kotor-unscripted
milestone: v0.9.0-ux-combat
status: Todo
labels: enhancement, ui, ux, graphics, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{src/libs/game/gui/hudcoop.cpp,include/reone/game/quickwheel.h,src/libs/game/quickwheel.cpp,src/libs/game/gamekeys.cpp}
commits: -
validation: Pending
---

# [HOTBAR-2] Quick Wheel Visual Redesign (Soft Rounded Slots, Small Icons, 1.5x Hover Growth)

## Problem

The HOTBAR-1 quick wheel (hold `` ` ``) looks dated. It draws eight hard-edged rectangular cards (84x72 px at 1x) on a 140 px circle, with 28 px icons, a rectangular "QUICK WHEEL" hub, and a label, count and slot number on every card. Everything is drawn with `fillRect` (`hudcoop.cpp`), so the HUD has no way to draw rounded or soft shapes. Planned: a more modern wheel, with softer edges, small icons, and the icon under the cursor growing about 50%.

The final look follows a visual reference that is still to come. This spec is blocked on that reference.

## Scope & Target Functions

- **New drawing helper:** a rounded-shape primitive with anti-aliased edges (circle, pill, rounded panel, soft glow), for example a signed-distance fragment shader added to the shaderpack (`create_shaderpack`), or a texture generated at runtime. Pick one after the reference arrives.
- **`HUD::renderQuickWheelAndFormPill` (`hudcoop.cpp`):** redraw the wheel (backdrop, slots, hub, selection highlight) with the new helper. Only the wheel remains here after FORMS-2 and MOUNT-2.
- **`QuickWheelState` (`quickwheel.h` / `quickwheel.cpp`):** add a per-slot animated hover scale, updated each frame with `dt`.
- **Unchanged:** pins, saving per character, `resolve()`, auto-fill, hover/arrow/release-to-use input, depleted-slot handling.

## Design & Contracts

- Slots are soft circles (or rounded tiles, following the reference) on a translucent ring. The resting icon is small, about 20-24 px at 1x GUI scale.
- The hovered or selected slot's icon eases up to 1.5x its resting size over about 120 ms and eases back when the cursor leaves. Only one slot is enlarged at a time.
- Name and stack count show in the centre hub for the hovered slot only; resting slots show just the icon and a small count. Depleted slots are dimmed, and empty slots are faint outlines.
- Everything scales with the existing `guiScale` / `guiTextScale` maths and stays on screen at 1280x720.
- The overlay must not block movement or stall network ticks (HOTBAR-1 contract). It is skipped under Null-RHI, in conversations, loading screens and menus.

## Acceptance Criteria

- At 1280x720 and 1920x1080, the wheel matches the visual reference: rounded or soft edges, small resting icons, and a clearly visible 1.5x growth on the hovered slot.
- All HOTBAR-1 behaviour (pin, use, deplete, persistence) still works.

## Negative & Edge-Case Checks

- Opening and closing the wheel quickly, or sweeping the cursor across slots, leaves no slot stuck enlarged.
- Edges stay smooth, without jaggies or halos, at GUI scales 0.85x to 3x.
- No GPU resources are created under `--nullrhi`.

## Validation

- GTests for the hover-scale animation (eases in and out, clamps at 1.5x, only one slot enlarged).
- Hidden-game frame captures: wheel at rest, a hovered slot, a depleted slot, an empty slot, at 1280x720 and 1920x1080. Look at the frames and compare them with the visual reference before reporting.
- Friend checks after the engine change: `tools/smoke_reone.py` (free and story) and `tools/friend_seat_bot_check.py`.
