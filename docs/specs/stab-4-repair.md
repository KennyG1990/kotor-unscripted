---
id: STAB-4-REPAIR
title: Preserve saved games through launcher repair and interrupted installation
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: kotor_player2/install_repair.py
commits: 65b0b01, 40b650a, 92cf64b, 6140608
validation: Partial, see #381, #385, #386 and #391
---

# [STAB-4-REPAIR] Preserve saved games through launcher repair and interrupted installation

## Problem

A failed copy could overwrite an older recovery folder and leave the current character outside the game. A retry could appear successful with an empty save list.

## Scope & Target Functions

The launcher copy worker, its process checks and the installation switch. Cover both game profiles and the alternate K1 folder. See #381 under #285. The dedicated server guard covers launches from the same installation. Older binaries and standalone processes are outside its scope.

## Design & Contracts

Build a checked replacement in private storage. Verify the previous save tree against the staged files before and during the switch. Keep the previous installation in a unique archive under `local/install-repair`. Budget disk space for both copies. Never clear an older backup automatically.

## Acceptance Criteria

An ordinary failure leaves the current game in place. A successful repair preserves the character and retains a separate recovery copy. If rollback fails or the process exits mid-switch, block new launcher sessions and copies that could hide the affected saves. Tell the operator where the pending files are.

When the primary K1 folder is unavailable, the companion can run from the alternate K1 installation selected by preflight. Both seats use the same directory. A replacement folder at the same path requires restarting the host. Keep legacy demo handoff on the primary installation. See #385.

For a launcher-managed dedicated server, block another server and any copy until the final area exits, including after a coordinator crash or launcher restart. Use an inherited file handle and a stop request unique to each launch. Keep the separate operator stop signal. Do not end processes by numbers read from status files. See #386.

## Negative & Edge-Case Checks

Reject overlapping folders, redirected storage, changed saves, damaged copies and a running or closing game. Distinguish post-install verification errors from copy failures. Never choose between ambiguous saves automatically.

## Validation

Run `tests/test_install_repair.py` and the coupled launcher checks with temporary installations. Interrupt a child after the first rename. Check both save trees and prove recovery with disposable files. Run `tests/test_server_guard.py` for early Stop, timeout, delayed cleanup, replacement and coordinator loss. Keep checking while shutdown is pending. Automatic cleanup requires the original unexpired claim for this installation and port, even if a renewal has the same expiry. Leave uncertain ownership to lease expiry. Manual Close remains explicit. See #391 for simulated access tests. Operator review of a packaged build and protected verification remain pending. On rollback retain all recovery directories.
