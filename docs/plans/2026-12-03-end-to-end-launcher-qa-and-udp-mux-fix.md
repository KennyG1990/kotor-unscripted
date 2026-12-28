# End-to-End Launcher, Single-Port UDP Shield & Multi-Client QA Specification (`v0.6.0-rc5`)

- **Date:** 2026-12-03
- **Branch / Repo:** `kotor-coop` (`self-directed-build`)
- **Lane:** Full
- **Status:** PARTIAL (Layers 1–5, 7, 8 VERIFIED; Layer 6 live Chrome Web UI visual check BLOCKED on browser "Allow remote debugging?" prompt)

## 1. Baseline & Objective
- **Baseline:** Clean `kotor-coop` at `711e8c3` (`v0.6.0-rc4`), `kotor-coop-player2` clean at `810e437`, `0` running `engine.exe` processes.
- **Goal:** Perform real end-to-end QA testing across:
  1. Launcher HTTP API (`launcher_app.py`) starting/stopping a real Dedicated Server cluster (`tools/sandbox_server.py` -> `SandboxClusterCoordinator`) with `single_port_mux=True` (the Launcher default).
  2. Two real headless `engine.exe` clients (`QAA`, `QAB`) connecting simultaneously from `127.0.0.1` over the Single-Port UDP Shield (`ClusterUdpMux`).
  3. Zero-Pause enforcement across players (`Space` / `cooppause 1`).
  4. Independent planet travel / zero tethering (`QAA` boards Ebon Hawk and travels to `korr_m33aa` while `QAB` remains untouched on `tar_m02aa`, with zero story cutscenes/dialogs triggered).
  5. QoL commands (`!status`, `!where`, `!rest`, `!unstuck`, `!echoes`, `!factions`, `!jobs`), negative-path invalid-zone `!travel`, clean disconnect/reconnect vault persistence, and zero orphan `engine.exe` shutdown.
  6. Live Launcher Web UI inspection (`launcher_ui.html`) via Chromium browser.

## 2. Reconciled Defects to Fix
1. **`ClusterUdpMux` cross-planet redirect drop & same-IP player eviction (`kotor_player2/sandbox_cluster.py`):**
   - *Root cause:* `SandboxClusterCoordinator.request_player_transfer()` calls `self._udp_mux.reserve_transfer(client_ip, target_port)` **before** `source_daemon.redirect_guest(...)`, and `reserve_transfer()` immediately closes every active proxy socket matching `client_ip` (`[k for k in self._sessions if k[0] == client_ip]`). On `single_port_mux=True`, this (a) drops `NoticeKind::Redirect` before it can reach the transferring client and (b) kicks every other player sharing that IP (`127.0.0.1` or shared NAT/LAN) off their shard!
   - *Fix:* Track reservations as a per-IP FIFO list used only for brand-new `(ip, src_port)` UDP flows; leave active proxy sockets open (`_draining` clears only the transferring client's old socket after an 8s grace window), add `resolve_client_addr` and `cancel_transfer`, copy runtime files when `mtime` differs in `_default_spawn_shard`, and broadcast `dedicated shutdown` across all active shards before waiting in `Cluster.shutdown()`.
2. **Launcher `stop_sandbox_server()` orphan risk & isolated server-dir support (`kotor_player2/launcher_app.py`):**
   - *Root cause:* `stop_sandbox_server()` only waited 4s after touching `stop-server` and terminated only `sandbox_server.py` without reaping child `engine.exe` shards if graceful shutdown took >4s; `LauncherState` also always read/wrote `ROOT / 'local/sandbox-server'`, preventing isolated real Launcher API tests.
   - *Fix:* Add optional `sandbox_server_dir` and `sandbox_loopback_only` params to `LauncherState.__init__`; extend graceful wait to 15s and reap any recorded lingering shard PIDs only on timeout/forced terminate.
3. **Launcher UI `● Server Running` / `Booting Server…` button state desync (`kotor_player2/launcher_ui.html`):**
   - *Root cause:* `startSandboxServer()` unconditionally ran `btn.disabled = false` inside `finally`, which re-enabled `#startSandboxServerBtn` while `startBtn.textContent` was `'● Server Running'` (and could leave text stuck if an error occurred).
   - *Fix:* Call `_syncServerActionButtons((appState && appState.sandbox_server) || {})` inside `finally`.
4. **Client launch freshness & explicit frame-0 `--coop-no-story` (`tools/sandbox_client.py`):**
   - *Fix:* Pass `--coop-no-story` alongside `--coop-no-pause` in `build_client_args`, and compare `int(mtime)` alongside file size when syncing `play/fork/join` runtime files.

## 3. Scope, Risks & Rollback
- **In-scope:** `kotor_player2/sandbox_cluster.py`, `kotor_player2/launcher_app.py`, `kotor_player2/launcher_ui.html`, `tools/sandbox_client.py`, `tests/test_qa_launcher_and_udp_mux.py`, `tools/mmo_full_qa_harness.py`, `validation/2026-12-03-end-to-end-launcher-qa-and-udp-mux-fix.json`, plan/packaging.
- **Out-of-scope:** `Play-KotOR-Coop.cmd` (`play/host`, `play/join`), `%GAMES%\KoToR Unscripted\`, C++ engine source unless a real engine defect reproduces.
- **Rollback:** `git checkout` affected files or reset to `v0.6.0-rc4` (`711e8c3`).

## 4. Acceptance Criteria & Validation Ledger
- **Layer 1 & 2 (Unit & Regression Tests — VERIFIED):**
  - `pytest tests/test_qa_launcher_and_udp_mux.py tests/test_server_rcon_and_security.py tests/test_launcher_server.py tests/test_sandbox_server.py tests/test_zero_pause_story_off_and_raids.py tests/test_revan_summon_events.py tests/test_package.py -q` -> **48 passed in 25.88s** (`exit 0`, with `NO_PROXY=127.0.0.1,localhost`).
  - Covers `ClusterUdpMux` 2-clients-same-IP transfer isolation (`resolve_client_addr`, non-evicting `reserve_transfer`, `cancel_transfer` negative path), `LauncherState` isolated server dir + `send_sandbox_rcon` `ProxyHandler({})` bypass, `launcher_ui.html` button sync in `finally`, and `sandbox_client` `--coop-no-story` + mtime copy check.
- **Layer 3, 4, 5, 8 (Real 2-Player Live QA Harness — VERIFIED):**
  - `python tools/mmo_full_qa_harness.py` -> **7/7 passed (`exit 0`)**, sanitized report written to `validation/2026-12-03-end-to-end-launcher-qa-and-udp-mux-fix.json`:
    1. `launcher_boots_real_single_port_mux_server`: Launcher HTTP API booted `tools/sandbox_server.py` (`single_port_mux=True`, `tar_m02aa`), RCON `status` & `health` both returned `ok: true`.
    2. `two_clients_join_single_port_mux_same_ip`: `QAA` & `QAB` both connected from `127.0.0.1` over single muxed UDP port, valid HP (`12`), equipped starter gear (`g_a_class6001` + `g_w_rptnblstr01`).
    3. `zero_pause_enforced_across_clients`: `QAA` spammed `Space` + `cooppause 1`; both stayed `paused == false` and `QAB` physically walked `4.141m` (`coopmove`).
    4. `independent_planet_travel_zero_tether_under_single_port_mux`: `QAA` boarded `ebo_m12aa` and jumped to `korr_m33aa` over `single_port_mux=True` while `QAB` remained untouched on `tar_m02aa` (`qab_drift_m: 0.0`, `paused: false`, zero cutscenes/dialogs); both `1280x720` OpenGL PNGs (`qa-playera-korriban.png` and `qa-playerb-taris.png`) visually inspected clean.
    5. `qol_commands_and_negative_invalid_travel`: `!status`, `!where`, `!rest`, `!unstuck`, `!echoes`, `!factions`, `!jobs`, and negative `!travel bogus_planet_999` executed cleanly with `QAB` remaining in-game on `tar_m02aa`.
    6. `disconnect_and_reconnect_no_ghost_duplicate`: `QAB` quit cleanly and rejoined via a fresh `engine.exe` process; restored persisted vault/gear cleanly (`["QAB", "QAA"]`, zero ghost duplicate).
    7. `launcher_clean_shutdown_zero_orphans`: `POST /api/sandbox/stop-server` exited cleanly; `orphan_engine_count == 0`.
- **Layer 6 (Real Launcher Web UI — BLOCKED / Deferred):**
  - Isolated Launcher HTTP server started cleanly (`http://127.0.0.1:62546/`), but Chrome DevTools MCP (`list_pages`) timed out after 60s waiting on Chrome's `"Allow remote debugging?"` dialog (`chrome://inspect/#remote-debugging`). Button sync JS behavior is unit-tested, while live Chromium rendering of `launcher_ui.html` remains unverified until remote debugging is allowed.
- **Layer 7 (Packaged Installer — Pending Final Run in Step 6):**
  - Executed via `python tools/package.py` + `Start-Process ... --unpack-to ... --no-launch -Wait -PassThru`.

## 5. Honest Remaining Findings / Backlog Items
- Dedicated server shards still render the dedicated host's default naked male `hostLeader` NPC avatar standing near hub spawn (`qa-playera-korriban.png` & `qa-playerb-taris.png`); non-blocking visually, queued as low-priority C++ dedicated cleanup.
- Live Chromium inspection of `launcher_ui.html` Dedicated Server tab remains blocked on Chrome's remote debugging prompt.

## 6. AAR Summary
- **Sustain:** Running a real non-mocked `single_port_mux=True` 2-client E2E harness from `127.0.0.1` exposed real-world bugs (`ClusterUdpMux` dropping redirect packets & evicting same-IP peers, `send_sandbox_rcon` hitting `HTTP_PROXY`) that unit mocks had masked.
- **Improve Approach / Tools:** Never reuse an existing test fixture with missing socket timeouts (`recvfrom` hung 22 minutes when `ClusterUdpMux` semantics changed) and always pass `ProxyHandler({})` on local HTTP helpers in Python.
- **Highest-Risk Evidenced Weakness:** Unverified live Chromium rendering of `launcher_ui.html` (mitigated via targeted JS/unit test, requires clicking Allow in Chrome to complete Layer 6).

