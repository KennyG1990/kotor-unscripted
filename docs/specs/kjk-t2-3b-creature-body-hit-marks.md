---
id: KJK-T2-3B
title: Creature Body Hit Scorch Marks With Cooling Fade
repo: kotor-unscripted
milestone: kjk-tier2
status: Done
labels: enhancement, graphics, combat, spec-sheet, repo:kotor-unscripted
source_ref: kjk-engine/kjk crates/game/src/body_marks.rs (MIT)
commits: gemini/kjk-t2-3b (off 1cb1393; pending commit/PR review for Issue #19)
validation: validation/2026-12-22-kjk-t2-3b-verification.json (4264/4264 C++ GTest pass + 13 pre-existing skipped; 6/6 live OpenGL PNG checks; 32/32 smoke free; 24/24 smoke story; 9/9 friend_seat)
---

# [KJK-T2-3B] Creature Body Hit Scorch Marks With Cooling Fade

## Problem

Saber and blaster hits against creatures produce only momentary sparks with no lingering seared wound glow on the target.

## Scope & Target Functions

- `engine/include/reone/scene/bodymarks.h`, `engine/src/libs/scene/bodymarks.cpp`, `engine/src/libs/scene/CMakeLists.txt`: `BodyHitMarkBuffer`, `evaluateBodyHitMarkAppearance`, `findBodyMarkBone`, `addWorldBodyHitMark`, `addProceduralBodyHitMark`, and `evaluateModelBodyHitMarks`
- `engine/include/reone/scene/node/model.h`, `engine/src/libs/scene/node/model.cpp`: per-creature `_bodyHitMarks` FIFO buffer (`kMaxBodyHitMarks = 4`, `kBodyHitMarkLifetime = 5.5f`), deterministic per-model `_bodyMarkSeq` zone cycling, frame aging via `ModelSceneNode::update(dt)`, reset in `setModel`
- `engine/include/reone/graphics/material.h`, `engine/include/reone/graphics/uniforms.h`, `engine/src/libs/scene/node/mesh.cpp`, `engine/src/libs/scene/render/pass/retro.cpp`, `engine/src/libs/scene/render/pass/pbr.cpp`: `Material::BodyMarkData`, `LocalUniformsBodyMark`, `UniformsFeatureFlags::bodymarks` (`1 << 23`), opaque creature-mesh gating
- `engine/glsl/u_locals.glsl`, `engine/glsl/i_bodymarks.glsl`, `engine/glsl/f_rtr_opaqmodel.glsl`, `engine/glsl/f_pbr_opaqmodel.glsl`: `std140` `BodyMark` uniforms, oriented capsule SDF with backface rejection and seared-edge char/emissive blend; `f_oit_model.glsl` left untouched
- `engine/include/reone/game/hitvisuals.h`, `engine/src/libs/game/hitvisuals.cpp`, `engine/src/libs/game/visualeffectpresenter.cpp`: melee `Slash` mark emission in `hitvisuals::presentAttack` on unparried/undeflected landed melee hits; ranged `Blaster` mark emission on `hitvisuals::kBlasterImpact` (`4024`) in `VisualEffectPresenter::start`
- `engine/test/scene/bodymarks.cpp`, `engine/test/graphics/shadersemantics.cpp`, `engine/test/CMakeLists.txt`: C++ unit/shader regressions

## Design & Contracts

- Record each hit's segment points and outward surface normal in the target creature's bone-local space (`torsoUpr_g`, `torso_g`, `rbicep_g`, `lbicep_g` with skeleton fallbacks, case-insensitive bone lookup) inside a fixed `4`-mark FIFO buffer (`pop_front()` on overflow; rejects `NaN`/`Inf`, zero normals, and `<= 0` lifetime).
- Evaluate molten-to-char cooling over `5.5s`: rapid molten incandescent glow cooling over the first `0.50s` (`pow(1 - coolFrac, 1.45)` blend from white-orange -> ember -> dark red) while carbonized char darkening fades in over `0.08s`, holds through `70%` lifetime, and fades smoothly to zero over the final `30%`, without altering hitboxes, damage, or network wire messages.
- Upload `uBodyMarks[4]` and `FEATURE_BODYMARKS` strictly on non-static `OpaqueModel` meshes when `!isSaberMesh && !skybox && !eyeMesh && !isForceSightEnabled && !lightingRoot.hasBumpedOutShell() && effectiveAlpha >= 0.99f && bodyOpacity >= 0.99f && fadeAlpha >= 0.99f`, ensuring OIT stealth/cloaked and Force Sight passes never stamp opaque orange blobs.

## Acceptance Criteria

- Melee lightsaber strikes and blaster impacts leave glowing seared marks anchored to the struck creature bone that follow animation transforms, cool smoothly into dark carbonized char, and expire cleanly back to the base model appearance.

## Negative & Edge-Case Checks

- `4`-mark per-creature cap rotates cleanly FIFO under rapid flurry/multi-target hits; `NaN`/`Inf` and degenerate inputs are ignored; targets remain isolated per model; stealth/transparent/Force Sight meshes never leak opaque orange blobs.

## Validation

- C++ tests: `BodyMarksTest.*` (`6/6` pass) and `KjkT23BBodyMarksShader.*` (`1/1` pass); full `tests.exe` suite `4264 passed, 13 pre-existing skipped, 0 failed` (`4277` ran across `634` suites).
- Live headless OpenGL (`danm13`, Enhanced K1+K2, `1280x720`): `6/6` checks passed (`kjk_t2_3b_baseline.png`, `kjk_t2_3b_blaster_molten.png`, `kjk_t2_3b_cooled_char.png`, `kjk_t2_3b_faded_clean.png`, `kjk_t2_3b_stealth_negative.png`, `kjk_t2_3b_saber_baseline.png`, `kjk_t2_3b_saber_molten.png`, `0` orphan processes).
- Co-op regressions against worktree build: `smoke_reone.py --mode free` (`32/32`), `smoke_reone.py --mode story` (`24/24`), and `friend_seat_bot_check.py` (`9/9`). Detailed evidence in `validation/2026-12-22-kjk-t2-3b-verification.json`.
