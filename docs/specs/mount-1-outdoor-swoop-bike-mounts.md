---
id: MOUNT-1
title: Peer-Synced Rideable Swoop Bike Mounts in Open Outdoor Zones
repo: kotor-unscripted
milestone: v0.9.0-ux-traversal
status: Done
labels: enhancement, traversal, replication, mounts, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{include/reone/net/protocol.h,src/libs/game/{coopreplication.cpp,coopsession.cpp,coopfree.cpp,coopgame.cpp,gui/hudcoop.cpp,object/{area,creature}.cpp}}
commits: Verified in main (MOUNT-1 peer-synced swoop mounts, toggle T & calibrated plc_swpbike2)
validation: validation/2026-12-09-wave4-arena1-mount1.json
---

# [MOUNT-1] Peer-Synced Rideable Swoop Bike Mounts in Open Outdoor Zones

> **Being removed (2026-12-10):** Outdoor swoop mounts are to be taken out; tracked in MOUNT-2. Vanilla swoop races and the ARENA-1 Combat Holodeck stay.

## Problem

Traversing large persistent outdoor hubs and contested war zones (`danm14aa`, `tat_m18aa`, `korr_m36aa`, `601dan`, `401dxn`) on foot feels slow between beacons and world bosses, while full free-flight starships remain out of scope for multiplayer scaling.

## Scope & Target Functions

- `engine/include/reone/net/protocol.h`: use `kProgressMounted` (`1 << 3`) replication bit
- `engine/src/libs/game/object/creature.cpp` & `coopreplication.cpp`: toggleable out-of-combat mount state attaching existing game swoop bike `.mdl` beneath the rider, raising outdoor travel speed (`~1.8x` run speed) strictly constrained to walkmesh bounds, and auto-dismounting on combat/interior entry

## Design & Contracts

- Mounting works strictly in non-interior outdoor areas (`!area->isInterior()`) while out of combat and while not downed/stealthed.
- Taking damage, attacking, casting a hostile power, or entering an interior door auto-dismounts cleanly across host and all ENet clients.

## Acceptance Criteria

- Players summon a rideable swoop bike in outdoor zones, cruise along terrain smoothly with attached swoop model visible to nearby co-op peers, and auto-dismount seamlessly on combat or doorway transition.

## Negative & Edge-Case Checks

- Interior zones and combat state reject mount activation cleanly with a feedback message.
- Mounted movement respects door barriers and walkmesh boundaries (`no cliff/wall clipping`).

## Validation

- Pending Wave 4 C++ unit tests + live 2-client outdoor mount OpenGL screenshot verification.
