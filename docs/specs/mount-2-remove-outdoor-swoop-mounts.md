---
id: MOUNT-2
title: Remove Outdoor Swoop Mounts (Retire MOUNT-1), Keeping Vanilla Swoop Races and the Combat Holodeck
repo: kotor-unscripted
milestone: v0.9.0-ux-combat
status: Done
labels: engine, networking, ux, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{src/libs/game/{object/creature.cpp,coopsession.cpp,coopgame.cpp,coopfree.cpp,coopcommand.cpp,coopreplication.cpp,gamekeys.cpp,keymap.cpp,gui/hudcoop.cpp,attack.cpp,combat.cpp,cooprevive.cpp,action/castspellatobject.cpp,object/area.cpp},src/libs/net/protocol.cpp,include/reone/{game/{object/creature.h,coopsession.h,game.h,keymap.h,object/area.h},net/protocol.h},test/{game/c10movement.cpp,net/roundtrip.cpp}}
commits: 81fb202, 9edb8b5
validation: validation/2026-12-10-mount2-remove-swoop-mounts.json
---

# [MOUNT-2] Remove Outdoor Swoop Mounts (Retire MOUNT-1)

## Problem

The outdoor swoop mounts (MOUNT-1) are to be taken out. They arrived in the same commit as the ARENA-1 Combat Holodeck (`153b75c`), so reverting that commit would also delete the holodeck. The mount code has to be removed by hand.

## Scope & Target Functions

Mount code added by `153b75c`, roughly by size:

- `object/creature.cpp` / `creature.h`: mount state, mounted movement speed, `isMountedOrReplica`, auto-dismount hooks.
- `coopsession.cpp` / `coopsession.h`, `coopgame.cpp`, `coopreplication.cpp`, `coopcommand.cpp`: mount sync, command handling, replica state.
- `coopfree.cpp`: the `coopsandbox` mount sub-command.
- `gamekeys.cpp`, `game.h` (`Game::requestToggleMount`), `keymap.h` / `keymap.cpp` (`KeyAction::ToggleMount`, key `T`).
- `gui/hudcoop.cpp`: the "SWOOP MOUNTED [T] DISMOUNT" label.
- Auto-dismount calls in `attack.cpp`, `combat.cpp`, `cooprevive.cpp`, `action/castspellatobject.cpp`.
- `object/area.cpp` / `area.h`: the outdoor check added for mounting. Delete it only if nothing else uses it.
- `net/protocol.h` / `protocol.cpp`: `CommandType::ToggleMount = 35`, `kProgressMounted = 1 << 3`.
- Tests: the mount cases in `engine/test/game/c10movement.cpp` and `engine/test/net/roundtrip.cpp`.
- Docs: MOUNT-1 spec and its issue, plus any player-facing text (README, wiki, launcher slides) that mentions swoop mounts.

## Design & Contracts

- Keep untouched: the vanilla swoop-racing minigame (`MiniGameKind::SwoopRace`, guest minigame handling) and the ARENA-1 Combat Holodeck from the same commit.
- Network: do not renumber anything. Mark `CommandType::ToggleMount = 35` and the `kProgressMounted` bit as reserved and unused. The host ignores command 35 if an old client sends it. Bump `coopBuildVersion` so old and new builds do not mix.
- Saved key bindings are stored by action name. A settings file that still lists `ToggleMount` must load without errors, and `T` returns to its previous meaning (unbound unless something else used it).
- The Python side (`kotor_player2/`) has no mount code (checked 2026-12-10, and again at close).

## Acceptance Criteria

- No way remains to mount a swoop outdoors: no key, command, HUD label or sandbox sub-command.
- Swoop races and the Combat Holodeck still work.

## Negative & Edge-Case Checks

- An old client sending command 35 to a new host is ignored without errors, and the version check refuses the old build first.
- A save made while mounted loads with the character on foot.
- A settings file containing `ToggleMount=T` loads cleanly.

## Validation

- Build and run the full GTest suite; the mount tests are removed and the remaining movement and network round-trip tests pass.
- Python tests: `tests/test_arena_holodeck.py` and `tests/test_sandbox_server.py` still pass.
- Hidden-game check: the holodeck still starts a practice fight, and a swoop race module still loads for host and guest.
- Friend checks after the engine change: `tools/smoke_reone.py` (free and story) and `tools/friend_seat_bot_check.py`.

## Results (2026-12-10)

Build string `reone-coop/p15/kotor-unscripted-2026.12-mp2`. Record: `validation/2026-12-10-mount2-remove-swoop-mounts.json`.

- GTest: 4,227 run, 4,214 passed, 13 skipped (the usual skips), 0 failed. The three `C10Wave4Mount` tests are gone. New checks: a saved `ToggleMount` binding is ignored on load, and command 35 is refused at decode and named unknown.
- Python: 45 passed across the holodeck, sandbox, sandbox-server, minigame-store, chaos-soak and spec-sheet suites.
- Hidden game (headless, loopback, disposable copies): 16 of 16. `coopmount`, `coopmountstat` and `coopsandbox set_mount` are gone. The holodeck path still works: a practice opponent spawns, `coopduel` keeps it alive through 5,000 damage, and a practice kill gives no XP. The Taris swoop race module loads for host and guest. An mp1 client is refused with `build_mismatch`. No engines were left running.
- Friend checks: `friend_seat_bot_check.py` 9 of 9, `smoke_reone.py` free 32 of 32 and story 24 of 24. The first smoke runs stopped at the guest-pause step because the harness only knew the mp1 tag as pause-free; `9edb8b5` fixed the harness, not the engine.
- Not separately exercised: a save made while mounted. MOUNT-1 never wrote mount state into saves, so every save loads on foot.
