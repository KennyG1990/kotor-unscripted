---
id: STAB-4-REF
title: Match the package checkout to local main before tagging
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: tools/publish_release.py
---

# [STAB-4-REF] Match the package checkout to local main before tagging

## Problem

At b1626da the release helper packages HEAD and tags local main. A branch checkout can produce a matching installer and ZIP for a different revision from the tag.

## Scope & Target Functions

Full v1 under #551. Check local revisions during normal release preparation. Use only mocked commands and disposable artifacts. Publication, deployment and protected verification remain outside this work.

## Design & Contracts

Compare the full checkout commit to refs/heads/main. Recheck immediately before building, after checking both artifacts and again between tagging and pushing. Create the local tag from the checked commit. Leave the ancestry, push and lease rules intact.

## Acceptance Criteria

A stable matching checkout reaches the simulated upload. A mismatch stops before packaging or tagging. A change during tagging stops before push and leaves the local tag for operator inspection.

## Negative & Edge-Case Checks

Exercise independent and joint movement, reused files, a late change during preparation and a change at tag creation. Dry runs stay offline. Explicitly skipping push leaves local main and tags untouched.

## Validation

Run PackagePair and the coupled launcher and package checks. See #553 for results. These snapshots cannot detect changes reversed between checks or certify the remote tag. Recovery is to revert the scoped diff to b1626da. Release signoff stays with #151.
