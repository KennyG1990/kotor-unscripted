# Smart Existing-Install Auto-Detection, Locked-DLL Update Safety & Win32 Setup UI Fixes (`v0.6.0-rc9`)

- **Date:** 2026-12-04
- **Repo:** `kotor-coop` (`self-directed-build`)
- **Lane:** Full
- **Status:** VERIFIED

## 1. Baseline & Objective
- **Baseline:** `kotor-coop` at `503eaa3a3968966fc455ccc7cc6801c1fbffcd1f` (`v0.6.0-rc8`), `kotor-coop-player2` clean at `dcc1442ef92b034e97ad166e051bf48b6852c77b`.
- **Problems Reported (`media_1796364772561_00caa5e9.png`, `media_1796365271166_ec9ebf83.png`):**
  1. Updating overwrote the destination input back to `%LOCALAPPDATA%\Programs\KotOR Unscripted` instead of remembering or finding the player's existing install folder.
  2. Native Win32 Setup UI had black checkbox text on dark navy, a clipped install button (`_npack Open KotOR: Unscripted Setup`), and an unescaped `&` rendering as `_16-slide launcher`.
  3. Clicking `Browse...` on an already-named folder like `%GAMES%\KoToR Unscripted` nested another `\KotOR Unscripted` subfolder inside it.
  4. In-place updates over `E:\KotOR Unscripted` failed on `E:\KotOR Unscripted\python\libcrypto-3.dll` because Edge `--app` handoff left `python.exe` running invisibly in the background (`tools/launcher.py:56-59`) and `inflate_zip.hpp` truncated even unchanged memory-mapped DLLs.

## 2. Changes Implemented
1. **Multi-Stage Existing Install Auto-Detection & Persistence (`tools/launcher_exe/main.cpp`, `kotor_player2/launcher_app.py`):**
   - `detect_install_dir()` checks: (1) `HKCU\Software\KotOR Unscripted\InstallDir`, (2) Desktop `KotOR Unscripted.lnk` (`IShellLinkW` target/working dir), (3) installer parent directory, (4) `%LOCALAPPDATA%\Programs\KotOR Unscripted`, (5) shallow fixed-drive scan (`Games\KotOR Unscripted`, `Games\KoToR Unscripted`, `KotOR Unscripted`, `KoToR Unscripted`), and (6) default fresh path fallback.
   - Persists `InstallDir` on GUI unpack finish, Mode 2 daily launch (`KotOR Unscripted.exe`), and packaged `LauncherState.__init__` (only when `sandbox_server_dir is None` + `KotOR Unscripted.exe` + `build-version.json` are present).
   - Fixed `Browse...` check using `is_valid_install_dir(p)` and case-insensitive `_wcsicmp(..., L"KotOR Unscripted")`, plus `EN_CHANGE` dynamic mode switching (`Update & Launch` vs `Install & Launch`).
   - Added `--detect-to`, `--preview-bmp`, `--reg-subkey`, `--lnk-path`, `--no-drive-scan`, `--save-install-dir`, and `--stop-running` flags for isolated testing.
2. **Locked-DLL Update Safety & Background Launcher Cleanup (`tools/launcher_exe/inflate_zip.hpp`, `tools/launcher_exe/main.cpp`):**
   - Identical-file fast-skip in `extract_zip_region`: reads existing files matching target size + CRC-32 + byte contents and skips truncation so unchanged loaded DLLs (`libcrypto-3.dll`, `python312.dll`, `SDL3.dll`, `OpenAL32.dll`, `vcruntime140.dll`) never lock updates.
   - Windows rename-aside fallback (`MoveFileExW(..., L".old_update", MOVEFILE_REPLACE_EXISTING)`) when a changed binary is locked, plus automatic recursive cleanup of stale `*.old_update` files at extract start.
   - ToolHelp32 process scanner (`find_processes_in_dir` + `stop_processes_in_dir`): silently cleans up orphaned background Launcher `python.exe` matching `local/player2/launcher-server.json` PID, or prompts once (`MB_YESNO`) to stop active game/server processes inside `dest_dir` cleanly (`stop-server` signal + terminate wait), and cleans stale background `python.exe` on Mode 2 daily launch.
3. **Win32 Setup UI & Locked-File Error Polish (`tools/launcher_exe/main.cpp`, `tools/launcher_exe/inflate_zip.hpp`):**
   - Split checkbox into unlabeled `BS_AUTOCHECKBOX` + bright clickable `IDC_SHORTCUT_LBL` (`SS_NOTIFY | SS_NOPREFIX`).
   - Widened `IDC_INSTALL_BTN` to `310px` flush-right with `Browse...`, added `DT_NOPREFIX` to every `DrawTextW`, added `WM_PRINTCLIENT` support, and clarified locked-file error copy.

## 3. Validation Ledger
- **Pytest (`tests/test_launcher_server.py`, `tests/test_package.py`, `tests/test_hardening_rc7.py`):** **`20 passed in 23.81s`** (`exit 0`), covering:
  - Fresh-install detection, isolated HKCU save + auto-detect, Desktop `.lnk` fallback, in-place update preservation, CRC-32 negative tamper check, BMP preview capture,
  - Real Windows exclusive-write `CreateFileW` lock test (`libcrypto-3.dll`): identical DLL fast-skip (no `.old_update`), changed DLL rename-aside (`.old_update` + new bytes written), subsequent stale cleanup, and real `--stop-running` termination of a running `python.exe` inside `dest_dir`.
- **Rendered Win32 GUI Screenshots Verified (`read_file`):**
  - Fresh Install mode (`installer-preview-fresh.png`) & Existing Update mode (`installer-preview-update.png`).
- **Packaged Installer (`v0.6.0-rc9`):** Built via `python tools/package.py` and unpack-verified via `Start-Process ... --unpack-to ... --no-launch -Wait -PassThru`.

## 4. AAR Summary
- **Triggers:** Windows Edge `--app` handoff leaves `python.exe` running headless holding `libcrypto-3.dll` memory-mapped, causing `ofstream(..., trunc)` on unchanged DLLs to fail during in-place updates; also caught `PW_RENDERFULLCONTENT` black preview & `WM_PRINTCLIENT` omission earlier.
- **Sustain:** Reproducing real NTFS write locks via `CreateFileW` (`FILE_SHARE_READ | FILE_SHARE_DELETE`) and spawning a real `python.exe` child inside `dest_dir` verified both identical-DLL skip and changed-DLL rename-aside without mocks.
- **Highest-Risk Evidenced Weakness:** None — if an active non-launcher process is inside `dest_dir`, the GUI prompts the user before closing, and headless tests keep HKCU & processes strictly isolated.
