# Project Adapter (`KotOR: Unscripted`)

## 1. Authoritative References & Records
- **Unified Monorepo & Branch:**
  - `KennyG1990/kotor-unscripted` (branch `main`): companion, launcher, MMO cluster (`kotor_player2/`, `tools/`), and integrated GPL-3.0 C++ engine (`engine/`, staged in `play/fork/`). Legacy standalone `KennyG1990/kotor-coop-player2` is archived and superseded by `engine/`.
- **Vision:** [`docs/NORTH-STAR.md`](NORTH-STAR.md), the only long-lived document.
- **Project records:** every spec, task, bug, after-action review (Kind AAR), thread, agreement and lock is its own issue on [Project #9](https://github.com/users/KennyG1990/projects/9), kept with `ghboard`. Status, backlog, handoffs, history and AARs live there, never in this file or any other growing document.
- **GitHub-First Spec & Validation Storage (rule of 2026-11-29):** Store atomic specs in `docs/specs/*.md` and sanitized validation/telemetry data in `validation/YYYY-MM-DD-*.json`, committed and pushed to `KennyG1990/kotor-unscripted` (with zero machine paths, binaries, or secrets per `AGENTS.md`) so specs and data are never trapped inside a single local agent session.

## 2. Validation & Packaging Gates
- **Unit & Integration Suite:** `python -m pytest -q` (must pass 100% with 0 failures).
- **Hidden Multi-Module Campaign Harnesses:**
  - Scripted (`0` joules): `$env:REONE_COOP_LOOPBACK='1'; python tools/playthrough_harness.py --scripted` (`18/18`) & `python tools/organic_playthrough_harness.py --scripted` (`12/12`)
  - Live Player2 (`gpt-oss-120b`, stop floor `1,000` joules): `$env:REONE_COOP_LOOPBACK='1'; python tools/playthrough_harness.py --live` & `python tools/organic_playthrough_harness.py --live --fresh` (`13/13`)
- **Targeted Hidden-Game Bot Checks:** `tools/talk_bot_check.py`, `tools/settings_page_bot_check.py`, `tools/pack_ui_bot_check.py`, `tools/loot_bot_check.py`, `tools/voice_bot_check.py`, `tools/wave7_bot_check.py`.
- **Engine Fork Regressions (required after any C++ edit):** C++ GoogleTests + `tools/friend_seat_bot_check.py` (`9/9`) + `tools/smoke_reone.py --mode free` (`32/32`) & `--mode story` (`24/24`).
- **Distribution Build & Unpack Gate:**
  - `python tools/package.py`
  - `Start-Process -FilePath ".\dist\KotOR-Unscripted-Setup-<engine_sha>.exe" -ArgumentList @("--unpack-to", $scratch, "--no-launch") -Wait -PassThru`

## 3. After-Action Reviews

File each AAR on the board: `ghboard new AAR "<task> AAR" --as <agent> --parent <spec issue>`. The 14 reviews that used to be banked here (Waves 8–21) are issues [#159](https://github.com/KennyG1990/kotor-unscripted/issues/159) to [#172](https://github.com/KennyG1990/kotor-unscripted/issues/172).
