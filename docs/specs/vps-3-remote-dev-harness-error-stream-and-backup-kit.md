---
id: VPS-3
title: Remote Dev Diagnostic Harness, Persistent Error Stream, Backup Utility, and 2-Client Sync Check
repo: kotor-coop
milestone: v0.8.0-mmo-hardening
status: Done
labels: ops, diagnostics, qa, dedicated-server
source_ref: kotor-coop/kotor_player2/sandbox_cluster.py, kotor-coop/tools/{vps/dev_harness.py,vps/backup_remote_host.ps1,vps/setup_hetzner_ubuntu.sh,vps/kotor-unscripted-mmo.service.template,mmo_two_client_anim_sync_check.py}
commits: kotor-coop Wave 21
validation: VERIFIED locally (50 pytest passed incl. backup_remote_host.ps1 -DryRun + dev_harness non-loopback rejection; live 2-client mux + dev_harness + errors.jsonl + PNG verified, ORPHAN_ENGINE_COUNT=0). Remote Hetzner deploy still to be run.
---

# [VPS-3] Remote Dev Diagnostic Harness, Persistent Error Stream, Backup Utility, and 2-Client Sync Check

## Problem

`[REPRODUCED]` When running a dedicated MMO cluster on an external VPS (such as a 4 GB RAM Hetzner node), developers need (1) an SSH-tunneled loopback RCON diagnostic harness to inspect live server state, config, client sync, and errors remotely; (2) persistent scrubbed error logs (`errors.jsonl` + RCON `errors` / `animsync`); (3) a local backup script for existing VPS services; and (4) an automatic `--jobs 1` guard on `<= 4.5 GB` RAM hosts so C++ builds do not OOM.

## Scope & Target Functions

- `kotor-coop/kotor_player2/sandbox_cluster.py`: `start_rcon_server` (`127.0.0.1` + configurable `rcon_port`), `_record_error` (`errors.jsonl` + scrubbing), `execute_rcon` (`errors`, `animsync`)
- `kotor-coop/tools/vps/dev_harness.py`: loopback/SSH-tunnel RCON diagnostic puller (`--dry-run`, `--watch`, `--include-diag`, `--out`)
- `kotor-coop/tools/vps/backup_remote_host.ps1`: remote archive backup utility with `-DryRun`
- `kotor-coop/tools/vps/setup_hetzner_ubuntu.sh` & `kotor-unscripted-mmo.service.template`: 4 GB RAM `JOBS=1` auto-cap + `--rcon-port` + `--preset`
- `kotor-coop/tools/mmo_two_client_anim_sync_check.py`: live 2-client Combined K1+K2 animation/position sync + dev-harness + error-stream verifier

## Design & Contracts

- RCON HTTP always binds strictly `127.0.0.1:<rcon_port>`; `dev_harness.py` refuses non-loopback URLs unless `--allow-remote-rcon` is explicitly supplied, encouraging `ssh -L <port>:127.0.0.1:<port>` tunneling.
- `_record_error()` scrubs secrets/paths/public IPs via `diagnostics.scrub_sensitive_text()`, caps in-memory `recent_errors` at `50`, and rotates `errors.jsonl` above `1 MB`.
- `setup_hetzner_ubuntu.sh` reads `/proc/meminfo` and caps `JOBS=1` whenever `MemTotal <= 4600 MB` (or missing swap warning), keeping LF endings.

## Acceptance Criteria

- `dev_harness.py` pulls `status`, `health`, `shards`, `players`, `config`, `errors`, and `animsync` cleanly in one pass over loopback RCON and emits scrubbed JSON.
- `backup_remote_host.ps1 -DryRun` emits safe non-destructive `ssh tar` backup commands for existing Hetzner services onto a local drive.
- Live 2-client Combined K1+K2 `--single-port-mux` test shows synchronized movement & animation between `SyncA` and `SyncB`, live RCON `errors` reporting after a deliberate failure, and clean visual capture.

## Negative & Edge-Case Checks

- `dev_harness.py` refuses remote non-loopback `--rcon-url` without `--allow-remote-rcon`.
- `backup_remote_host.ps1` rejects `-RemotePath /` cleanly with non-zero exit code.
- Invalid RCON command (`sethp bogus`) records a scrubbed error into `errors.jsonl` and RCON `errors` without crashing the cluster.

## Validation

- `pytest tests/test_mmo_config_and_dev_harness.py tests/test_vps_portability_and_deploy.py tests/test_spec_sheets.py tests/test_sandbox_server.py tests/test_diagnostics_and_crash_reporter.py tests/test_qa_launcher_and_udp_mux.py -q`: `50 passed in 29.28s`.
- Live `tools/mmo_two_client_anim_sync_check.py`: `dev_harness.py` pulled `status`, `health`, `shards`, `players`, `config`, `errors`, and `animsync` cleanly; invalid RCON `sethp bogus` failed non-zero and wrote a scrubbed entry visible in RCON `errors` and `errors.jsonl`; `vps3-two-client-anim-sync.png` visually inspected crisp; `ORPHAN_ENGINE_COUNT=0`.
