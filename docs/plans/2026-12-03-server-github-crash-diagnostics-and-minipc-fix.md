# Mini PC Dedicated Server Fix + Sanitized GitHub Error & System Diagnostic Dumper

```text
Task: Fix Mini PC Dedicated Server Boot Timeout/UI Desync & Add Sanitized GitHub Crash/System Diagnostics
Lane: FULL | Status: SPECIFIED -> VERIFIED

BASELINE:
- kotor-coop rev: 2349b7e (dirty with verified Combined K1+K2 PokeMMO Galaxy PoC changes — all preserved)
- kotor-coop-player2 rev: f857a4d (dirty with verified Combined K1+K2 PokeMMO Galaxy PoC changes — all preserved)
- Observed failures in screenshot media_1796295090567_ca67abe2.png:
  1. Mini PC installed under UAC write-protected `C:\Program Files (x86)\KotOR Unscripted\KotOR Unscripted\`
  2. Server failed with `TimeoutError: Dedicated shard (manm26aa) control port did not open.` (45s hard timeout) with zero `engine.log` detail
  3. `#startSandboxServerBtn` remained stuck disabled on `● Server Running` despite `EXITED (1)` badge

RECONCILE:
- `src/apps/engine/engine.cpp`, `src/apps/engine/optionsparser.cpp`, `src/libs/audio/context.cpp`, `src/libs/game/game.cpp`: dedicated `--dedicated` opens hardware OpenAL device unless `ALSOFT_DRIVERS=null`, doesn't flush early startup logs, and `consoleNewGame()` -> `startCharacterGeneration()` calls `render()` via `withLoadingScreen()` (requiring initialized shaders).
- `kotor_player2/sandbox_cluster.py`: `_default_spawn_shard` had 45s hard timeout, didn't pass `ALSOFT_DRIVERS=null`, and omitted `dedicated-engine.log`/`engine.log` tails on error.
- `kotor_player2/sandbox_server.py`: `server_config_path` assumed `root/local/sandbox-server` was writable.
- `kotor_player2/launcher_app.py` & `launcher_ui.html`: `refreshSandboxServerTelemetry()` omitted button state sync (`#startSandboxServerBtn`), `cli_preview` exposed `--password` in plaintext, and no sanitized diagnostics / GitHub issue reporting existed.
- Security gate: Never ship a shared GitHub write token in public packages; use 1-Click zero-secret pre-filled GitHub Issues browser URL + optional local fine-grained Issues PAT with deterministic secret/IP/path scrubbing + signature deduplication + rate-limiting.

IMPLEMENT:
- C++ (`kotor-coop-player2`):
  - `src/apps/engine/engine.cpp`: in `--dedicated` mode, default `ALSOFT_DRIVERS=null` when unset (so headless Mini PCs/VPSs without audio devices never stall/throw in `alcOpenDevice`) and log/flush startup milestones (`window & modules`, `game session`, `control channel`). Kept `_shaders->init()` intact after live smoke check proved `consoleNewGame()` invokes `withLoadingScreen()` -> `render()`.
  - Built Release `engine.exe` + `tests.exe` cleanly (`[339/339]`), restaged `engine.exe` (`sha256: 7e0f93bfce62515455ec378a1e0f0722eae01d1016db914c95a875da8cb56524`) across `play/fork/{.,host,join}/` and updated `play/fork/engine.json`.
- Python (`kotor-coop`):
  - Created `kotor_player2/diagnostics.py`: `resolve_sandbox_server_dir` (UAC fallback to `%LOCALAPPDATA%\KotOR Unscripted\local\sandbox-server`), `is_program_files_path`, `scrub_sensitive_text` (masks user paths, public WAN IPs while preserving LAN/loopback/version/GPU driver quads, OpenRouter keys, GitHub PATs, server passwords, RCON tokens), `collect_system_info` (OS, CPU, RAM, GPU adapters+drivers, disk, UAC/admin flags, DLL/System32 VC++ checks, build/install state), `collect_diagnostic_bundle`, `save_crash_bundle`, `build_github_issue_url`, local PAT store (`github-diag-token.json`), and deduplicated/rate-limited `upload_github_issue`.
  - Updated `tools/package.py`: added `crash-reports` to `SKIP` and `github-diag-token.json`, `github-diag-uploads.json`, `latest-crash-report.json` to `FORBIDDEN`.
  - Updated `kotor_player2/sandbox_server.py`: writable fallback config path + `auto_report_crashes`.
  - Updated `kotor_player2/sandbox_cluster.py`: 150s default `KOTOR_SHARD_BOOT_TIMEOUT` (`90s` `wait_for_dedicated_world`), `ALSOFT_DRIVERS=null` + `REONE_DEDICATED_NO_AUDIO=1`, `_read_shard_log_tails` on failure/timeout, and RCON `diag` / `bugreport` command.
  - Updated `tools/sandbox_server.py`: auto-redirect read-only roots and catch/save sanitized crash bundles on boot/runtime failure.
  - Updated `kotor_player2/launcher_app.py`: `from dataclasses import asdict`, writable state dir resolution, auto crash-bundle capture on non-zero exit, `--password <REDACTED>` in `cli_preview`, `GET /api/sandbox/diagnostics`, `POST /api/sandbox/report-issue` (`open_browser`, `api_upload`, `save_settings`).
  - Updated `kotor_player2/launcher_ui.html`: extracted `_syncServerActionButtons(srv)` called in both `populateSandboxModal()` and `refreshSandboxServerTelemetry()`, surfaced `#sbxStorageWarning`, and added `#sbxReportGithubBtn`, `#sbxCopyDiagBtn`, `#sbxToggleDiagPreviewBtn`, `#sbxDiagPreviewBox`, and `#sbxDiagTokenDetails` inside `#sbxHealthBox`.

VALIDATE:
1. C++ GTests: `tests.exe --gtest_filter="Coop*:Dedicated*"` -> `316/316` passed (`6044 ms`).
2. Engine Manifest Preflight: `check_engine_integrity(ROOT)['status'] == 'pass'` (`sha256: 7e0f93bfce625154...`).
3. Live Dedicated Shard Smoke Boot (`verify_live_dedicated_and_diag.py`): `tools/sandbox_server.py --port 27922 --zone manm26aa --bots 1 --loopback-only --max-seconds 5` -> `EXIT=0` (`ELAPSED=39.05s`), `{"ready": true, "zone": "manm26aa", ...}`, saved scrubbed bundle `sig=419366e2681d`, `DLLS=all true`, `ORPHAN_ENGINE_COUNT=0`.
4. PyTest Suites (`pytest kotor-coop/tests/test_diagnostics_and_crash_reporter.py kotor-coop/tests/test_combined_k1_k2_galaxy.py -q`) -> `11/11` passed (`5.03s`), including adversarial secret/IP/path scrubbing, UAC fallback, GPU driver version preservation (`(drv 17.45.54.132)`), shard log-tail surfacing, URL truncation (`<= 4000`), deduplicated GitHub Issues upload, `package.py` `FORBIDDEN` checks, and `LauncherState` endpoints.
5. Regression sweep (`test_server_rcon_and_security`, `test_sandbox_server`, `test_sandbox`, `test_package`, `test_launcher_preflight`, `-k "not urlopen"`): `54 passed` (`6` pre-existing environment items: 5 tests calling `urlopen(127.0.0.1)` blocked by sandbox `http_proxy`, 1 K2-enabled flag in `test_k1_active_and_k2_coming_soon_profiles`).
6. Live Chromium UI (`browser` subagent `de59f357`, `Model="flash"`, host-verified via `BROWSER_HOST_FACTS` on `http://127.0.0.1:61581/?modal=sandbox&tab=server`): verified `EXITED (1)`, `#sbxStorageWarning` visible, `#startSandboxServerBtn` enabled (`▶ LAUNCH DEDICATED SERVER`), inspected scrubbed `#sbxDiagPreviewBox` (`drv 17.12.55.198` intact, `<PUBLIC_IP>` scrubbed, 0 leaked password/IP), expanded `#sbxDiagTokenDetails`, and visually verified `final_step_72.png`. Daemon stopped cleanly afterward.

REVIEW:
- Dedicated shader skip hypothesis tested cleanly & reverted in favor of keeping `_shaders->init()` + `ALSOFT_DRIVERS=null` + `150s` boot timeout + real `engine.log` tail reporting -> 100% pass.
- No secrets, PATs, passwords, or machine paths in `validation/` or code.

CLOSE:
- Next step: all changes remain uncommitted locally (per Git policy); commit, push to `main` and cut `v0.6.0-rc2` for the Mini PC.
- Suggested commit title: `fix(server): harden mini-pc dedicated boot and add sanitized github crash diagnostics`

AAR:
- Triggers fired: Post-lock `skipShaders` falsified by live `consoleNewGame()` -> `withLoadingScreen` -> `render()` (`20.549s` in `engine.log`); live crash bundle exposed GPU driver `(drv ...)` matched by IPv4 redactor and `System32` VC++ DLL false-missing hint.
- Sustain: Live smoke runs caught subtle real integration behavior (`withLoadingScreen` shader dependency + `drv <PUBLIC_IP>`) that unit mocks alone would have missed.
- Improve approach: Verify any graphics initialization skip with a live `engine.exe --dedicated` smoke run before restaging releases.
- Improve tools: PowerShell CIM hardware query timeout raised from `2.2s` to `4.5s` so CPU/GPU names still resolve cleanly on cold-booting Windows hosts under startup load.
- Highest-risk evidenced weakness: Unattended headless auto-upload requires an operator-supplied fine-grained GitHub PAT; resolved safely by making zero-secret browser Issues default while strictly scoping & forbidding local PAT storage from packages (`github-diag-token.json`).
```
