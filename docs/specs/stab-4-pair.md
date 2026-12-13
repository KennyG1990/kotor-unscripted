---
id: STAB-4-PAIR
title: Reject incomplete or mismatched local installer and ZIP pairs
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: tools/package_pair.py
---

# [STAB-4-PAIR] Reject incomplete or mismatched local installer and ZIP pairs

## Problem

An interrupted build can leave both release filenames in place. At 2f9b7e6, a simulated release reached the upload step with a truncated installer. #549 now preserves earlier outputs, so retries need a separate consistency check.

## Scope & Target Functions

Full v1. Check local inputs to tools/publish_release.py before tagging or uploading. Keep asset discovery and dry runs compatible. No permission to tag, push main, publish, run an installer or change the signoff required by #151.

## Design & Contracts

Use the trailer layout from inspect_self_trailer in tools/launcher_exe/inflate_zip.hpp. Read the launcher and embedded ZIP in bounded chunks. Compare the complete payload to the portable ZIP and the setup prefix to its launcher. Read the requested tag and candidate commit from build-version.json and verify the archive members.

## Acceptance Criteria

Fresh packages and reused outputs follow the same check. Accept a matching pair from the package builder. Reject an interrupted setup before any tag, push or upload.

## Negative & Edge-Case Checks

Reject stale metadata, mismatched launchers, identical damage to both archives, bad trailer sizes or magic, and same-size mismatches.

## Validation

Run tests/test_package.py with simulated Git, build and upload operations and temporary files. Keep local results on #551. The preflight checks the pair when read. Later changes, authenticity, source archives, installed behavior and protected verification remain separate. Roll back the isolated change to 2f9b7e6 on regression.
