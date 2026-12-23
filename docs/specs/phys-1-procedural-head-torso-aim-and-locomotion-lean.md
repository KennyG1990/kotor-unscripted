---
id: PHYS-1
title: Continuous Procedural Head/Torso Gaze Tracking, Turn Banking & Stance Sway
repo: kotor-unscripted
milestone: v0.9.0-physics-combat
status: Done
labels: enhancement, animation, physics, spec-sheet, repo:kotor-unscripted
source_ref: engine/src/libs/scene/node/model.cpp (`beginLookAt`, `applyLookAt`), engine/src/libs/scene/proceduralbody.cpp, engine/src/libs/game/proceduralbody.cpp
commits: Branch gemini/phys-1 (tracked on Project #9 #82)
validation: validation/2026-12-22-phys-1-verification.json
---

# [PHYS-1] Continuous Procedural Head/Torso Gaze Tracking, Turn Banking & Stance Sway

## Problem

`ModelSceneNode::beginLookAt/applyLookAt` existed, yet nothing continuously drove head/torso gaze or locomotion momentum during free roam and combat. Characters ran, turned, idled, and fought with rigid canned playback that ignored turn inertia, combat/dialogue targets, and nearby speakers.

## Scope & Target Functions

- `engine/include/reone/scene/proceduralbody.h` & `engine/src/libs/scene/proceduralbody.cpp`: `ProceduralBodyPose`, hard angle clamps (`clampProceduralBodyPose`), quaternion Euler composition (`proceduralEulerToQuat`), safe bone lookup (`findProceduralBone`), and model-space bone offset solver (`applyModelSpaceRotationToBone`)
- `engine/src/libs/scene/node/model.cpp` (`engine/include/reone/scene/node/model.h`): non-drifting bone backup/restore (`restoreProceduralBodyPose`, `applyProceduralHeadOffset`, `applyProceduralBodyPose`) integrated into `update`, `updateAnimations`, `detach`, `setAnimationTime`, and `setModel` (restoring `headhook` too) with exact `qTotal * conjugate(qTorso)` head split and hitstop compatibility
- `engine/include/reone/game/proceduralbody.h` & `engine/src/libs/game/proceduralbody.cpp`: `isProceduralSuppressedModel` (checking all animation channels beneath `"talk"` layers/overlays), `selectProceduralGazeTarget`, `stepProceduralBodyKinematics` (with finite vector sanitization), and `ProceduralBodyController::update` / `debugStatusJson`
- `engine/include/reone/game/game.h`, `engine/src/libs/game/game.cpp`, `engine/src/libs/game/coopgame.cpp`: `_proceduralBody.update(*this, dt)` prior to `sceneGraph.updateModelRoots(dt)` on host and co-op client, plus `sceneeffect procbody on|off|status <id|tag>`
- `engine/test/scene/model.cpp` & `engine/test/game/proceduralbody.cpp`: scene and game unit tests

## Design & Contracts

- Keep 100% view-side with ZERO extra network bandwidth and zero simulation-tick side effects.
- Drive three subtle, responsive procedural layers on humanoid rigs:
  1. Split-weight gaze tracking (`30% torso_g`, `70% head_g`) smoothly orienting toward active combat target, current conversation speaker, or nearest moving player/NPC within `10m` (`10.5m` hysteresis / `105 deg` half-FOV).
  2. Angular-velocity banking (`<= 8 deg` lean into turns) + spring-damped start/stop pitch impulse (`<= 6 deg`) when sprinting/halting.
  3. Subtle combat/idle stance breathing cadence.
- Automatically blend weight to `0.0` during cutscenes, stun/knockdown/choke/dead/kneel/sit/sleep poses so scripted keyframes are never overridden.

## Acceptance Criteria

- Humanoid party members, players, and NPCs visibly lean naturally into sprint turns and track their combat foes / dialogue speakers smoothly without stiffening up or snapping.

## Negative & Edge-Case Checks

- Non-humanoid skeletons lacking `head_g` or `torso_g` (droids, gizka, tuk'ata, rancors) safely skip missing bones with zero NaN matrices or crashes.
- Hard angular clamps (`|yaw| <= 65 deg`, `|pitch| <= 35 deg`, `|bankRoll| <= 8 deg`, `|impulsePitch| <= 6 deg`) guarantee heads and torsos never twist backwards.

## Validation

- C++ unit tests (`engine/test/scene/model.cpp`, `engine/test/game/proceduralbody.cpp`): targeted `--gtest_filter="*ProceduralBody*:*ModelSceneNode*:*RenderInterp*" --gtest_shuffle --gtest_repeat=3` (`56` x 3 = `168/168` passed); full `tests.exe` (`4270 passed, 13 pre-existing skipped, 0 failed`).
- Live headless OpenGL probe (`7/7` checks passed, `0` orphans): astromech skip (`weight=0.0`), 30/70 gaze split (`torsoYawDeg=13.91, headYawDeg=32.39, totalYawDeg=46.30`, upper-body ROI `21533` px changed vs disabled baseline), curved sprint bank (`bankRollDeg=-3.15, impulsePitchDeg=-2.30`, ROI `4998` px changed), and `kneel` suppression (`suppressed=true, weight=0.0`); visual PNG inspection confirmed directionality and clean neck seams.
- Co-op regressions against worktree binary: smoke free `32/32`, smoke story `24/24`, friend-seat `9/9`, `0` orphan processes.
