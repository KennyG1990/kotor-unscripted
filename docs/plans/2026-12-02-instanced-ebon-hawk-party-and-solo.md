# KotOR: Unscripted — Instanced Ebon Hawk (Party & Solo Phasing)

**Date:** 2026-12-02  
**Lane:** FULL (`Status: VERIFIED`)  
**Repos:** `kotor-coop-player2` (`self-directed-levelup` @ `7e6f6ca`), `kotor-coop` (`self-directed-build` @ `d752591`)

---

## BASELINE & CONSTRAINTS
- `kotor-coop` (`self-directed-build` @ `d752591`) and `kotor-coop-player2` (`self-directed-levelup` @ `7e6f6ca`), preserving all prior wave work and pre-existing uncommitted files (`launcher_app.py`, `launcher_ui.html`, `tests/test_launcher_server.py`).
- Running engine processes at baseline: `ENGINE_PROCS = 0`, `OVERRIDE_FILES = 0`.
- **Safety & Isolation:**
  - Preserve `Play-KotOR-Coop.cmd` (`play/host`, `play/join`), `%GAMES%\KoToR Unscripted\`, and `test-install/` untouched.
  - All headless tests use isolated temporary run directories (`visible=False`, ephemeral UDP ports `!= 27015`, `REONE_COOP_LOOPBACK='1'`).
  - Zero unauthorized `git commit` or `git push`.

---

## ARCHITECTURE OVERVIEW
- **Single-Shard C++ Instance Phasing (`phaseId`) on `ebo_m12aa`:**
  - Rather than spawning heavy separate `engine.exe` server processes per party or solo player, one shared `ebo_m12aa` dedicated shard isolates up to 16 players cleanly via a 32-bit `phaseId` per client (`party_id` in `1..999_999` for grouped crews, deterministic FNV/CRC32 hash in `1_000_000..` via `ebon_hawk_phase_id(...)` for solo flyers).
  - Engine-level isolation across phases: `CoopSession` filters entity snapshots and `guestList` rosters by `phaseId`, `coopchatsession.cpp` isolates phase-scoped announcements, `reputes.h/.cpp` + `area.cpp` ignore cross-phase creature collision and hostile targeting, `coopsandbox phase isolate 1` prevents zero-frame visual pop-in on join, and `open_doors` keeps interior bulkheads open so phased crews never fight over door states.
  - **Dynamic Boarding & Disembarkation (`sandbox_server.py`):**
    - Players walk onto their party leader's or own solo Ebon Hawk individually (non-leaders joining late phase straight into the leader's ship without yanking teammates out of the spaceport).
    - Only the party leader (or solo owner) can chart course on the Ebon Hawk Galaxy Map; non-leader hijack attempts fail cleanly.
    - Walking down the Boarding Ramp disembarks the party together when the leader triggers it, while allowing non-leader members to step off solo without soft-locking on an AFK leader.
    - Live `!party` changes (`invite`/`accept`/`leave`/`kick`) re-phase aboard `ebo_m12aa` immediately via `coopsandbox phase set` without disconnecting.

---

## FULL-LANE TASK RECORD (CLOSE & AAR)

```text
Task: Instanced Ebon Hawk (Party Leader Ship & Solo Private Ship) + C++ Room/Camera Fixes
Lane: FULL | Status: SPECIFIED -> VERIFIED

BASELINE:
  kotor-coop-player2@7e6f6ca / kotor-coop@d752591 | ENGINE_PROCS=0 OVERRIDE_FILES=0 |
  previous wave artifacts & WIP preserved untouched.

RECONCILE:
  Audited shard lifecycle & portal routing (sandbox.py, sandbox_cluster.py, sandbox_server.py),
  dedicated host guest spawning & snapshot filtering (coopsession.h/.cpp, coopfree.cpp,
  coopchatsession.cpp, coopcommand.cpp), spatial collision & room visibility (reputes.h/.cpp,
  area.cpp, room.cpp), and third-person camera tracking on replicated clients (coopsession.cpp,
  thirdperson.cpp). Extended the existing shard/session architecture rather than spawning per-ship processes.

PLAN:
  1) Implement C++ uint32_t phaseId isolation across collision, snapshots, guestList, chat, and
     coopsandbox phase commands; stage rebuilt engine.exe into kotor-coop/play/fork/.
  2) Add deterministic ebon_hawk_phase_id(), single-player Boarding Hatch entry, leader-gated
     Galaxy Map plotting, Boarding Ramp disembark, dynamic mid-ship re-phasing, and concise HUD course label.
  3) Validate with C++ GTests, Python PyTests, 29-check systematic overhaul regression, and a live
     3-client 10-check 1920x1080 Ebon Hawk harness (Aria+Kira Party vs SoloVex Solo + visual PNG review).

IMPLEMENT:
  - kotor-coop-player2 C++ & Tests:
    - include/reone/game/reputes.h, src/libs/game/reputes.cpp, src/libs/game/object/area.cpp:
      per-object phaseId map, samePhase() checks blocking cross-phase collision & targeting; dedicated host
      keeps all rooms visible (area.cpp:2121) and CoopReplication::snapshot preserves visibility across
      locally culled rooms (coopreplication.cpp:113) so players 2+ rooms away remain visible.
    - include/reone/game/coopsession.h, src/libs/game/coopsession.cpp, coopfree.cpp, coopgame.cpp,
      coopchatsession.cpp, coopcommand.cpp: phase-filtered snapshots, guestList, coopchat, coopsandbox
      phase isolate/expect/set/status, open_doors, and clientApplyRecord onPartyLeaderMoved(roomChanged)
      tracking + update3rdPersonCameraTarget() null guard so guest third-person cameras never stall behind walls.
    - test/fixtures/game.h, test/game/coopnet.cpp: phase isolation GTests.
  - kotor-coop Python & Harnesses:
    - kotor_player2/sandbox.py, kotor_player2/sandbox_cluster.py, kotor_player2/sandbox_server.py:
      ebon_hawk_phase_id(), single-entrant boarding, eviction-safe _leave_party_by_name(evicting=True),
      _travel_to_zone(..., refresh_from_disk=True) fix, live dynamic ebon_ramp destination lookup,
      per-shard active-client-only sync_vault_snapshots(), concise Course: <Dest> -> Ramp HUD text,
      and live _resync_ebon_hawk_phases().
    - tests/test_sandbox_server.py: FakeDedicatedHost mirror + multishard vault non-clobber & Ebon Hawk tests.
    - tools/mmo_instanced_ebon_hawk_harness.py: 10-check 3-client Ebon Hawk harness + cockpit 1080p captures.
    - tools/mmo_systematic_overhaul_harness.py: pre-camera screen == 'in_game' guard.

VALIDATE:
  - C++ Release Build & Preflight Staging: PASS (engine sha256:
    96eb92580a6bf6412dcc4ab77b1af310c808e2fcbf32d20ab02f0319ab4287c7, preflight status: pass)
  - C++ GTests (tests.exe --gtest_filter="*K1HUD*:*Dedicated*:*Coop*:*Protocol*:*Roundtrip*:*NetCoverage*:*Chat*:*StepF*:*Tactical*:*Shader*:*Graphics*:*BlasterDeflection*"):
    436/436 PASSED across 77 suites (exit 0)
  - Python PyTests (tests/test_sandbox_server.py, test_sandbox.py, test_launcher_server.py,
    test_factions.py, test_custom_character_and_flashpoint.py, test_mod_settings.py):
    49/49 PASSED in 25.58s (exit 0)
  - Live 3-Client Ebon Hawk Harness (tools/mmo_instanced_ebon_hawk_harness.py):
    ALL_PASSED=True (10/10 checks, exit 0) — individual boarding, single-shard dual phases, 3D snapshot &
    roster isolation, cross-phase physics passthrough (along_past_aria=1.136m), non-leader course hijack
    rejection & isolated Solo chat, isolated Solo disembark to tat_m17aa, group Party disembark to danm13,
    mid-ship !party leave live re-phasing, and unobstructed 1080p Cockpit PNGs (party=1630261B, solo=1609138B).
  - Full Systematic Overhaul Regression (tools/mmo_systematic_overhaul_harness.py):
    ALL_PASSED=True (29/29 checks, exit 0), visually verified unobstructed mmo-ebon-hawk-cockpit.png.
  - Hygiene: ENGINE_PROCS=0, OVERRIDE_FILES=0.

REVIEW:
  All functional requirements, negative/rejection checks, visual 1080p inspections, and multi-shard
  isolation checks are done and evidenced. No stray processes, Override leftovers, or unauthorized git ops.

CLOSE:
  Remaining design trade-offs (documented for operator):
  1. Single-shard C++ phaseId shares static door/placeable world geometry across phases (mitigated by
     pre-opening Ebon Hawk bulkheads on shard boot); per-phase door locks or custom ship decor would
     need per-phase placeable/door state later if added.
  2. Non-leader party members are allowed to step down the Boarding Ramp solo so an AFK leader cannot
     soft-lock crewmates inside the ship, while leader disembark still pulls onboard crewmates together.
  Suggested commit titles:
    - kotor-coop-player2: feat(coop): add per-client phase isolation and fix dedicated room/camera tracking
    - kotor-coop: feat(mmo): instance Ebon Hawk by party/solo phase with safe multi-shard vault sync

AAR:
  - Triggers: Live 3-client harness and 1080p screenshot review caught 6 real multi-shard & C++ engine bugs
    plus 1 pre-capture screen timing guard in the regression harness.
  - Sustain: Running real multi-client ENet + 3D Vulkan/OpenGL captures on every milestone caught real bugs
    that pure PyTest mocks and headless assertions missed.
  - Improve approach: Verify connected-client filtering in unit fakes (`FakeDedicatedHost.vault_export`) and
    inspect 3D mesh visibility alongside HUD overlays whenever framing new modules.
  - Improve tools: Standardized `coopsandbox safe_point` + `coopmove` probing and `screen == 'in_game'`
    waits before `camera third` across multi-shard harnesses.
  - Highest-risk evidenced bugs caught & fixed (Bugs 1A-1F):
    1A) _leave_party_by_name(..., evicting=True) promoted a remaining player to leader on the origin shard ->
        fixed with `not evicting` guard + persistent party_leader sync across shards.
    1B) _travel_to_zone(..., refresh_owner=True) typo raised TypeError on non-leader late boarding -> fixed to
        `refresh_from_disk=True` and unit-tested.
    1C) ebon_ramp row 0 lambda captured stale ship_planet/clients at menu-open time -> switched to dynamic
        lookup at click time.
    1D) Multi-shard sync_vault_snapshots() exported all historical _guests in C++ -> restricted writes strictly
        to currently connected shard clients + cleaned _recently_evicted once absent from netstatus.
    1E) CoopSession::clientApplyRecord updated creature room without calling onPartyLeaderMoved(roomChanged) ->
        fixed in coopsession.cpp + null-guarded in area.cpp so guest third-person cameras follow cleanly.
    1F) Dedicated host Area::updateRoomVisibility() culled non-adjacent rooms (hiding walkmeshes & setting
        kFlagVisible=0 for guests 2+ rooms away) -> bypassed culling for coop.dedicated and preserved
        kFlagVisible across culled rooms in CoopReplication::snapshot.
```
