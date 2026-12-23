---
id: KJK-T2-2A
title: Procedural Slope & Stair Foot-Planting IK
repo: kotor-unscripted
milestone: kjk-tier2
status: Done
labels: enhancement, animation, spec-sheet, repo:kotor-unscripted
source_ref: kjk-engine/kjk crates/game/src/foot_plant.rs (MIT)
commits: gemini/kjk-t2-2a (off 1cb1393; pending commit/PR review for Issue #16)
validation: validation/2026-12-22-kjk-t2-2a-verification.json (4263/4263 C++ GTest pass + 13 pre-existing skipped; 6/6 FootPlantTest; 6/6 live OpenGL PNG checks; 32/32 smoke free; 24/24 smoke story; 9/9 friend_seat)
---

# [KJK-T2-2A] Procedural Slope & Stair Foot-Planting IK

## Problem

Humanoid characters walking or idling on ramps and stairs keep both feet locked to a flat horizontal animation plane, leaving the uphill foot buried inside geometry and the downhill foot hovering in mid-air.

## Scope & Target Functions

- `engine/include/reone/scene/footplant.h`, `engine/src/libs/scene/footplant.cpp`, `engine/src/libs/scene/CMakeLists.txt`: `FootPlantConfig`, `BipedalLegRig`, `FootPlantState`, `resolveBipedalLegRig`, `isFootPlantSuppressedAnimation`, `solveTwoBoneLegIK`, `applyWorldRotationToBone`, `restoreFootPlantBasePose`, `applyFootPlanting`
- `engine/include/reone/scene/node/model.h`, `engine/src/libs/scene/node/model.cpp`: pre-IK base-pose restoration and post-animation `applyFootPlanting(*this, dt, _footPlant)` in `ModelSceneNode::update(float dt)`, cleanup in `setAnimationTime` and `setModel`
- `engine/test/scene/footplant.cpp`, `engine/test/CMakeLists.txt`: 6 unit tests covering 2-bone analytical IK math, non-biped bypass, sloped walkmesh foot planting + pelvis drop, seated/cutscene/off-walkmesh smooth decay, 120-frame drift-free unkeyed bones + `setModel` reset, and `isNoGpuMode()` skip

## Design & Contracts

- Resolve the KotOR bipedal skeleton hierarchy (`pelvis_g -> {l,r}thigh_g -> {l,r}shin_g -> {l,r}foot_g [-> {l,r}footT_g|{l,r}toes_g]`, case-insensitive, validated against static `ModelNode::absoluteTransform()` bind-pose segment lengths and downward leg span), returning `valid = false` for astromechs, turrets, Selkath/non-bipeds, and non-creature models before querying the scene graph.
- Sample root and mid-sole walkmesh heights via `SceneGraph::testElevation`, drop `pelvis_g` smoothly (`[-0.30m, 0.0f]`) to reach the lower foot contact, solve analytical two-bone leg IK with a strictly forward knee pole (`minReach..0.995*(L1+L2)`), re-sample post-thigh world joint positions before applying `shin` rotation, and counter-rotate + align ankles to the clamped terrain normal (`<= 32 deg`).
- Restore saved pre-IK local transforms before the next tick's animation evaluation (preventing unkeyed-bone drift and preserving `interp` tick-to-tick blending), skip under `isNoGpuMode()`, and smoothly decay offsets to zero (`smoothTime = 0.075s`, warp snap `> 1.5m`) during seated/kneeling/dead/cutscene clips or off-walkmesh hover without touching gameplay collision, hitboxes, or `net::` protocols.

## Acceptance Criteria

- Bipedal party members and NPCs standing on ramps and stairs (`danm13` `32.7 deg` courtyard ramp and `19.7 deg` Jedi Council stairs) bend the uphill knee forward and plant both boots on the sloped surface without ankle burying, mid-air hover, or flat-ground distortion.

## Negative & Edge-Case Checks

- Non-bipedal rigs (`c_drdastro` astromech), seated/kneeling/cutscene clips (`kneel`, `AnimationFlags::retargetRoot`), off-walkmesh vertical hover, and `isNoGpuMode()` bypass cleanly with smooth weight/offset decay toward `0` and zero leg twisting or NaNs.

## Validation

- C++ tests: `FootPlantTest.*` (`6/6` passed, `4 ms`) and focused `*FootPlant*:*SceneInitializer*:*Interp*:*Model*:*Determinism*` (`67 passed, 1 skipped, 0 failed`); full `tests.exe` suite `4263 passed, 13 pre-existing skipped, 0 failed` (`4276` ran across `633` suites, `111680 ms`).
- Live headless OpenGL (`danm13`, Enhanced K1+K2, `1280x720`, `tickgate 1`): `6/6` checks passed (`kjk_t2_2a_flat_baseline.png`, `kjk_t2_2a_ramp_sideways.png`, `kjk_t2_2a_stairs_front.png`, `kjk_t2_2a_nonbiped_droid.png`, `kjk_t2_2a_seated_bypass.png`, `0` orphan processes).
- Co-op regressions against worktree build: `smoke_reone.py --mode free` (`32/32`), `smoke_reone.py --mode story` (`24/24`), and `friend_seat_bot_check.py` (`9/9`). Detailed evidence in `validation/2026-12-22-kjk-t2-2a-verification.json`.
