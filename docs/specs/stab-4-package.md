---
id: STAB-4-PACKAGE
title: Preserve played copies and prior artifacts when packaging again
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: tools/package.py
---

# [STAB-4-PACKAGE] Preserve played copies and prior artifacts when packaging again

## Problem

A player can use a portable build directly. At 5d3955e, repeating its version deleted its entire folder before the new package passed license collection. A synthetic save disappeared even when the replacement failed.

## Scope & Target Functions

Full v1 under #383. Codex owns tools/package.py, tools/launcher_exe/build_exe.py, tests/test_package.py and this sheet on the stabilization branch. Disposable offline Windows fixtures only, 15 minutes per check. Keep installation, publishing, signing and real saves outside this work.

## Design & Contracts

Reserve a new package directory and source directory. Create ZIP and setup files exclusively. An existing output stops the build before copying. Retain partial outputs and retry with a fresh `--out` directory. Keep the version a single filename component. No automatic cleanup or reuse of incomplete results.

## Acceptance Criteria

Preserve a played copy, source archives, ZIP and installer byte for byte on collision. A clean build retains the single archive root, original asset names, setup trailer and release collector compatibility. A ZIP-only build must never advertise another installer's output.

## Negative & Edge-Case Checks

Interrupt license collection, retry in place and then in a fresh location. Exercise each preexisting output separately and a late ZIP or installer. Check that the extracted launcher repairs alternate K1 and K2 and a fresh process reads both saves and backups.

## Validation

Run PackageRetry and coupled package, launcher, repair and spec checks. Use synthetic engines and a stub launcher. Keep raw evidence in the ignored lab and link results on #549. Revert only the owned diff to 5d3955e for recovery. The native installer, operator review and independent verdict remain pending.
