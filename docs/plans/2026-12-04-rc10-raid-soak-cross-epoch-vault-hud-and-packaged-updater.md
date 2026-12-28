# Implementation Contract — `v0.6.0-rc10`: Raid Soak Fix, Cross-Epoch Vault Preservation, HUD Objective Wrap, Economy/Updater & GitHub Projects Roadmap

- **Status:** `VERIFIED (Local Build, Tests, Live Engine, Web UI, & Unpack)` / `PARTIAL (Remote GitHub Push & API Sync Pending Host Shell)` (2026-12-04)
- **Baseline:**
  - `kotor-coop` (`self-directed-build`): `3d823607ecbbba22af785d99420b59d886683396` (`v0.6.0-rc9`), pre-existing dirty `validation/2026-12-03-dedicated-host-stealth-cross-epoch-mux-and-packaging.json` (preserved untouched)
  - `kotor-coop-player2` (`self-directed-levelup`): `dcc1442ef92b034e97ad166e051bf48b6852c77b` -> committed `34e991f` & `925b016b83129c177fd75f4661c7ff605cd6d7fd` (`4082` passed, `13` skipped, `0` failed)

## Validation Evidence Recorded
- **C++ GTests (`tests.exe --gmock_verbose=error`):** `4082` passed, `13` skipped, `0` failed (`47735 ms`).
- **Python Pytest (`56/56` across 7 targeted suites, `NO_PROXY=127.0.0.1,localhost`):** Covers Kolto `-200` cr deduction (incl. insufficient credits + engine failure negative paths), soak `+heal` & HP alignment, packaged release auto-updater (incl. SSRF host rejection, `KOTORUNS` trailer validation, missing-asset fallback), `/api/heartbeat`, `_wait_for_ui_idle`, and `KotOR-Unscripted-Setup --delay-ms`. Pre-existing stale failure noted separately in `test_launcher_preflight.py::test_k1_active_and_k2_coming_soon_profiles`.
- **Live Hidden-Engine Verification (`4/4`):** `coopsandbox tune_npc +1800` healed `15000 -> 16800` with `maxhp=25008`, `+abc` rejected cleanly, and K1-exclusive `.uti` items (`g_a_mstrrobe01`, `g_a_class6001`) survived K1 -> K2 `301nar` flight (`vault_export`: `375 bytes`). Note: testing surfaced that `Item::loadFromBlueprint` leaves `item` non-null with empty `blueprintResRef` when `.uti` is absent in K2, fixed cleanly in `925b016`.
- **Live 3-Raid Endgame Harness (`4/4`) + Visual HUD Check:** `qa-raid-starforge.png` confirms word-wrapped MMO Objective Tracker (`0` clipping) and matching `30750 / 30750` HP across boss bar and server chat.
- **Live Launcher Web UI (`final_step_4.png`):** Verified `Release v0.6.0-rc10 Ready!`, `Install v0.6.0-rc10` button layout, and `GET /api/heartbeat` `200 OK`.
- **Validation Report:** [2026-12-04-rc10-stability-and-packaged-updater.json](../../validation/2026-12-04-rc10-stability-and-packaged-updater.json)
- **Safety Boundaries:**
  - Never touch `%GAMES%\KoToR Unscripted\`, `Play-KotOR-Coop.cmd`, `play/host/`, `play/join/`, or `kotor-coop/local/`.
  - Stage commits with explicit file allowlists (`git add <files>`).
  - Headless game runs require `visible=False`, ephemeral UDP port (`!= 27015`), `REONE_COOP_LOOPBACK=1`, and isolated temp state dir.

## In-Scope Fixes (`v0.6.0-rc10`)
1. **Raid Soak Failure Boss Heal Bug (`coopfree.cpp`):**
   - `coopsandbox tune_npc <id> +<heal>` previously parsed `+1800` as an absolute `1800` max HP overwrite, nerfing 30k HP raid bosses down to ~1.8k when soak rings failed.
   - Fix: parse leading `+` as an additive current-HP heal capped at `maxHitPoints()`, without mutating `maxHitPoints()`. Reject invalid/non-positive `+` deltas.
2. **Cross-Epoch K1→K2 Item Loss (`coopsession.h`, `coopfree.cpp`, `coopsession.cpp`):**
   - Previously, flying from K1 to a K2 shard dropped K1-exclusive blueprints in `hostSpawnGuest` (`newItemFromBlueprint` returned `nullptr`) and `hostSyncGuest` overwrote `guest.items`, permanently deleting K1 gear.
   - Fix: track unloaded cross-epoch `GuestItem` entries in `_unloadedGuestItems[client.name]` and re-append them during `hostSyncGuest`, clearing cleanly on new arrival, `vault_import`, and `hostRetireGuest`.
3. **MMO Objective Tracker Word-Wrap (`hudcoop.cpp`):**
   - Previously, `panelW = 290px` rendered single-line unwrapped `objectiveTitle`/`objectiveDetail`, clipping longer raid text off the right edge.
   - Fix: word-wrap using `Font::measure()`, clamp `panelW` safely inside `0.26 * screenWidth` (clear of top-center Boss Frame), and dynamically size box height.
4. **Kolto Station Credit Deduction (`sandbox_server.py`):**
   - `_buy_kolto_crystal` checked `avail >= 200` but never deducted 200 credits.
   - Fix: deduct `-200` via `grant <tref> 0 -200 -` first (fail-closed if engine rejects) and sync `server_credits`.
5. **Boss HP Announcement Alignment (`flashpoint.py`):**
   - Align raid announcements (`maxhp`) with the actual engine-tuned HP cap (`30000` max base HP for `int16_t` wire safety) so chat announcements and HUD bars match.
6. **Clean Background Exit on Edge `--app` Handoff (`tools/launcher.py`, `launcher_app.py`, `launcher_ui.html`):**
   - Replace `while True: time.sleep(1.0)` with UI heartbeat (`/api/heartbeat` every 4s + `/api/state`) and `_wait_for_ui_idle()` so closing the window exits cleanly when no server/client/copy job is active (`--no-browser` unaffected).
7. **Packaged GitHub Release Auto-Updater & `--delay-ms` Installer Flag (`github_updater.py`, `launcher_app.py`, `launcher_ui.html`, `tools/launcher_exe/main.cpp`):**
   - Allow packaged installs (`not is_git_checkout()`) to check `/releases/latest`, download `KotOR-Unscripted-Setup-*.exe` outside `install_dir` from allowlisted GitHub hosts, verify the `KOTORUNS` ZIP trailer, and launch `--unpack-to <dir> --stop-running --save-install-dir --delay-ms 1500`.
8. **GitHub Projects Roadmap & Sync Helper (`docs/ROADMAP-PROJECTS.md`, `tools/sync_github_projects.ps1`).**

## Acceptance Criteria & Validation Contract
- C++ GTests: `cmake --build ... --target engine --parallel 8`, `cmake --build ... --target tests --parallel 8`, full `tests.exe` passes `0` failures.
- Python tests: positive + negative unit/integration tests for Kolto credit deduction (refuse `< 200 cr`, fail-closed on C++ error), `flashpoint` HP alignment + soak heal, packaged release auto-updater (SSRF host blocked, corrupt non-EXE rejected, missing asset fallback, valid download + trailer verify + staged args), `_wait_for_ui_idle`, and `KotOR-Unscripted-Setup` `--delay-ms`.
- Live headless engine verification (`visible=False`, loopback): `tune_npc +1800` heals boss without lowering `maxhp` (+ invalid `+abc` rejected), K1-only `.uti` items preserved across K2 shard `vault_import` -> spawn -> `vault_export`, live 3-raid harness (`tools/mmo_endgame_raids_live_check.py`) passes, and Star Forge screenshot visually inspected via `read_file` to confirm wrapped objective tracker + matching boss HP.
- Live Launcher Web UI verification via `browser` subagent (`Model="flash"`): Dedicated Server tab shows `Install Release` action cleanly and `/api/heartbeat` responds `200`.
- Packaging: `python tools/package.py --release-tag v0.6.0-rc10` builds `dist/KotOR-Unscripted-Setup-<sha>.exe` and unpack test passes via `Start-Process -Wait -PassThru` with `build-version.json` verified and `0` orphan `engine.exe`.

## Out of Scope
- Tiered gear vendors, `!trade`, `!bank`, `!gtn`, `!respec`, Guilds, tank threat/taunt, and `sandbox_server.py` decomposition are scoped to `v0.7.0` and `v0.8.0` in [ROADMAP-PROJECTS.md](../ROADMAP-PROJECTS.md).
