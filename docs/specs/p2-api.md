---
id: P2-API
title: Publish the local Player2 API reference in the repository wiki
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: Player2 Developer API 0.1.0
commits: f94e8b0 (wiki)
validation: Partial, see #320
---

# [P2-API] Publish the local Player2 API reference in the repository wiki

## Problem

Contributors need a versioned reference for the app that actually serves the game.

## Scope & Target Functions

Full v1 under #279. Export only the local OpenAPI definition and publish the sanitized snapshot in the [repository wiki](https://github.com/KennyG1990/kotor-unscripted/wiki/Player2-API). Preserve unrelated pages.

## Design & Contracts

The index explains port discovery, active health checks, headers and prompt routing. Topic pages enumerate operations. The downloadable JSON keeps all request and response schemas. Omit embedded examples, private configuration and game IDs.

## Acceptance Criteria

Confirm 48 paths, 54 operations, 94 schemas, resolved internal references, a rendered index and a byte-identical download.

## Negative & Edge-Case Checks

Reject unrelated destinations, tokens, personal paths, embedded media and unresolved references. Never query user or session data for this export.

## Validation

Record source and export digests on #320. Compare the raw download to the staged artifact and inspect GitHub navigation. Revert the isolated wiki change if needed. The operator checks the published snapshot independently.
