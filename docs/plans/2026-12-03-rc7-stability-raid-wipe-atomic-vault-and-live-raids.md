# Stability Hardening, Atomic Vaults, Raid Wipe/Reset, Live 3-Raid QA & Zero-Failure C++ Suite (`v0.6.0-rc7`)

- **Date:** 2026-12-03
- **Repos:** `kotor-coop-player2` (`self-directed-levelup` @ `dcc1442ef92b034e97ad166e051bf48b6852c77b`) & `kotor-coop` (`self-directed-build` @ `v0.6.0-rc7`)
- **Lane:** Full
- **Status:** VERIFIED

## 1. Baseline & Rollback Targets
- `kotor-coop-player2`: clean at `624791667c1e03b324f76490d7af9b5f8d8919cf`.
- `kotor-coop`: clean at `d6422fdeeced7b266fd21b4c2effbbbf9f64af2a` (`v0.6.0-rc6`).
- Running `engine.exe` processes: `0`.

## 2. Implemented Hardening Fixes
1. **Zero-Failure C++ Suite & Local Epoch Refusal Notice (`kotor-coop-player2` @ `dcc1442`):**
   - Added `{"optgraphicsadv.CB_ATMOSPHERE", "1"}` to `UserSettings::builtinDefaults()` (`src/libs/game/usersettings.cpp`) matching `preset.cpp`, fixing `StartupSettingsTest.graphics_defaults_apply_at_startup`.
   - Added `CoopSession::notifyLocalRefusal` + `lastNotice()` (`include/reone/game/coopsession.h`, `src/libs/game/coopsession.cpp`) wired into `Game::redirectCoopClient()` (`src/libs/game/coopgame.cpp`) when a client attempts cross-epoch ferry without a configured KotOR I / KotOR II install path, surfacing an in-game `NoticeKind::Refusal` banner and `[Server]` chat line.
   - Added `notify_local_refusal_records_notice_and_server_chat_line` unit test (`test/game/coopnet.cpp`) and staged `engine.exe` (`sha256: 890a20133119e298...`) into `play/fork/`.
2. **Atomic Crash-Safe `players.json` Persistence (`kotor_player2/sandbox_server.py`):**
   - Added `_players_backup_path()` (`players.json.bak`), `_read_json_dict()`, fallback recovery from `.bak` in `_load_players()`, corrupt-primary forensics archiving (`players.json.corrupt.<ts>`), and atomic temp-file + `fsync` + `os.replace()` swaps with `.bak` rotation in `_save_players()` so crashes can no longer wipe offline player vaults.
3. **Raid Wipe Detection, Auto-Reset & `!raid` / `reset_raid` Commands (`kotor_player2/flashpoint.py`, `sandbox_server.py`, `sandbox_cluster.py`):**
   - Added automatic party-wipe detection (`WIPE_RESET_DELAY_SEC = 1.0`, `< 3.0s` medbay-evac delay) and empty-shard auto-reset across `FlashpointEncounterManager`, `LeviathanRaidEncounterManager`, `StarForgeRaidEncounterManager`, `RavagerRaidEncounterManager`, `TrayusCoreRaidEncounterManager`, and `RevanApexRaidEncounterManager`.
   - Cleans all spawned entities, telegraphs, props, saber adds, beacon guards, and `daemon.boss` via `_cleanup_all_encounter_entities()` + `reset_encounter()`, wired to in-game chat `!raid [status|reset]` and RCON `reset_raid [zone]`.
4. **LAN Per-Session UDP Mux Limits, Invite Auto-Mode & Modal Contrast (`sandbox_cluster.py`, `sandbox.py`, `tools/sandbox_client.py`, `launcher_app.py`, `launcher_ui.html`):**
   - Upgraded `ClusterUdpMux._allow_packet()` with per-session rate limiting (`max_pps_per_session`, defaulting to `max_pps_per_ip`) keyed by active `(ip, src_port)` tuples so multiple players behind the same LAN/NAT IP don't starve each other, while unauthenticated flood ports remain capped by `max_pps_per_ip`.
   - Added `parse_server_invite()` supporting `<host>:<port>|<k1|k2|combined>` invites across Launcher UI (`🔗 Copy Invite` + auto-detecting `#sbxJoinAddress` input), `LauncherState.connect_sandbox_client()`, and `tools/sandbox_client.py`, plus safe pure-K1 `--k2game ... --k2merge 0` epoch readiness gated on real `chitin.key + swkotor2.exe`.
   - Brightened `.btn-holo` contrast in `launcher_ui.html` (`#eef5ff` on `rgba(24, 42, 74, 0.94)`).

## 3. Acceptance Criteria & Validation Ledger
- **C++ Full GTest Suite (`kotor-coop-player2` @ `dcc1442`):**
  - `cmake --build build --target engine tests --parallel 8` -> `[69/69]` clean (`exit 0`).
  - `.\build\bin\tests.exe --gmock_verbose=error --gtest_brief=1` -> **`4082` passed, `13` skipped, `0` failed** across `593` test suites (`68601 ms`).
  - `preflight.check_engine_integrity` -> `pass` (`dcc1442`, `sha256: 890a20133119e298...`).
- **Python Unit & Regression Suite:**
  - `pytest tests/test_hardening_rc7.py tests/test_qa_launcher_and_udp_mux.py tests/test_server_rcon_and_security.py tests/test_launcher_server.py tests/test_sandbox_server.py tests/test_zero_pause_story_off_and_raids.py tests/test_revan_summon_events.py tests/test_combined_k1_k2_galaxy.py tests/test_package.py -q` -> **`58 passed in 31.31s`** (`exit 0`).
- **Live Hidden-Engine 3-Raid + Wipe-Reset QA (`tools/mmo_endgame_raids_live_check.py`):**
  - **`4/4` PASSED** (`exit 0`), `1920x1080` PNGs visually verified (`qa-raid-starforge.png`, `qa-raid-ravager.png`, `qa-raid-trayus.png`):
    - `raid_star_forge_live_lv50_no_story_and_shot` (`sta_m45ad`, `Darth Malak (Lv 50)`, `36000 HP`, `2` Stasis Tanks, zero conv/movie/pause)
    - `raid_star_forge_real_party_wipe_auto_reset_and_evac` (`wipe_resets: 1`, `stage: 1`, `hp_after_evac: 650`)
    - `raid_ravager_live_nihilus_no_story_and_manual_reset` (`852nih`, `Darth Nihilus (Lv 50)`, `50000 HP`, `!raid reset -> stage 1`)
    - `raid_trayus_live_sion_traya_no_story_and_manual_reset` (`907mal`, `Darth Sion` + `Darth Traya (Lv 50)`, `54000 HP`, `3` sabers, `!raid reset -> stage 1`)
- **Live 2P Single-Port Mux E2E Harness (`tools/mmo_full_qa_harness.py`):**
  - **`9/9` PASSED** (`exit 0`, `single_port_mux=True`, `galaxy_mode='combined'`, `orphan_engine_count: 0`).
- **Live Chromium Launcher Web UI (`final_step_10.png` + `BROWSER_HOST_FACTS`):**
  - Verified crisp tab contrast, `🔗 Copy Invite` geometry, `|combined` auto-mode detection, `0` console errors, `0` HTTP 4xx/5xx responses.

## 4. AAR Summary
- **Triggers:** First C++ compile missed public `lastNotice()` accessor on `CoopSession`; `flashpoint.py` had an initial multi-match edit on `_finish_flashpoint` that was caught and cleaned up immediately; first run of `test_hardening_rc7.py` exposed empty `by_id` + missing runtime DLL fixtures in the synthetic test stubs.
- **Sustain:** Visually inspecting `qa-raid-starforge.png`, `qa-raid-ravager.png`, `qa-raid-trayus.png`, and `final_step_10.png` confirmed real rendered HUD cards, Stasis Tanks, bosses, zero phantom dummy avatars, and crisp Launcher Web UI geometry.
- **Highest-Risk Evidenced Weakness:** Outbound GitHub HTTPS/TLS remains blocked in the agent sandbox (`SEC_E_UNTRUSTED_ROOT`), so Mini PC WAN testing and `git push` / `gh release create` run from the host shell after packaging.
