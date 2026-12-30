# Task Record: Atomic Spec Sheets + GitHub Projects v2 Sync

```text
Task: Retire monolithic roadmap & split specs into 37 standalone atomic spec sheets + GitHub Projects v2 sync
Lane: FULL | Status: SPECIFIED -> PARTIAL (Locally Verified; Outbound GitHub Push/Sync Blocked by Sandbox TLS/Keyring)

BASELINE:
- kotor-coop (self-directed-build): 8867b3c | preserved pre-existing dirty validation/2026-12-03-dedicated-host-stealth-cross-epoch-mux-and-packaging.json untouched
- kotor-coop-player2 (self-directed-levelup): 29eaea7 (clean)
- External outbound GitHub status [REPRODUCED]: gh auth keyring token invalid for KennyG1990; git push blocked by schannel SEC_E_UNTRUSTED_ROOT (0x80090325); github-mcp-server returns Not Found on private KennyG1990/kotor-coop-lab and lacks Projects v2 APIs.

RECONCILE:
- Searched docs/, tools/, tests/ via git grep for ROADMAP-PROJECTS.md, 2026-12-04-kjk-cherry-pick-spec-sheets.md, sync_github_projects.ps1 (no unit tests depended on the deleted monolithic files).
- Inspected tools/sync_github_projects.ps1: previously hardcoded 17 one-line stub items and ignored full spec content and GitHub Project Status fields.
- Discovered PowerShell 5.1 bug on first dry-run: $PSScriptRoot inside param() evaluates empty in Windows PowerShell 5.1; moved Join-Path into script body and used UTF-8 no-BOM File::WriteAllText for --body-file.

PLAN:
- Delete monolithic docs/ROADMAP-PROJECTS.md and docs/specs/2026-12-04-kjk-cherry-pick-spec-sheets.md.
- Add concise docs/specs/README.md defining the strict 1-spec-per-feature/function rule, YAML frontmatter schema, and Tier 3 exclusions.
- Create 37 standalone atomic spec sheets across v0.6.0-rc10 (8), v0.7.0 (7), v0.8.0 (5), kjk-tier1 (6), and kjk-tier2 (11).
- Upgrade tools/sync_github_projects.ps1 to parse docs/specs/*.md dynamically, create/update full-body GitHub Issues, ensure labels/milestones, add items to GitHub Project v2, and map Status -> Done / In Progress / Todo.
- Add tools/push_and_sync_github.ps1 host push + sync wrapper.
- Add tests/test_spec_sheets.py (retired-doc assertions, 37-spec schema validation, positive dry-run, duplicate-ID & missing-heading negative checks).
- Persist rule in SwToR_Co-Op_Player2/GEMINI.md.

IMPLEMENT:
- Deleted kotor-coop/docs/ROADMAP-PROJECTS.md and kotor-coop/docs/specs/2026-12-04-kjk-cherry-pick-spec-sheets.md.
- Created kotor-coop/docs/specs/README.md + 37 standalone spec files in kotor-coop/docs/specs/.
- Rewrote kotor-coop/tools/sync_github_projects.ps1 and created kotor-coop/tools/push_and_sync_github.ps1.
- Added kotor-coop/tests/test_spec_sheets.py and updated SwToR_Co-Op_Player2/GEMINI.md.
- Left kotor-coop/validation/2026-12-03-dedicated-host-stealth-cross-epoch-mux-and-packaging.json untouched.

VALIDATE:
- powershell 5.1 sync_github_projects.ps1 -DryRun -> exit 0 (37 specs)
- powershell 5.1 push_and_sync_github.ps1 -DryRun -> exit 0 (37 specs)
- pwsh 7 sync_github_projects.ps1 -DryRun -> exit 0 (37 specs)
- pwsh 7 push_and_sync_github.ps1 -DryRun -> exit 0 (37 specs)
- pytest kotor-coop/tests/test_spec_sheets.py -v -> 5 passed in 9.69s (includes duplicate-ID & missing-## Validation negative checks)
- python -m pytest tests -q (with NO_PROXY=127.0.0.1,localhost) -> 1998 passed, 0 failed in 306.24s
- Outbound git push + live GitHub Issues/Projects sync -> BLOCKED in sandbox (TLS/keyring)

REVIEW:
- Retire monolithic docs -> done (verified deleted + asserted by test_monolithic_roadmap_and_bundled_spec_retired)
- 37 standalone atomic spec sheets -> done (every KJK Tier 1/2 function isolated 1:1)
- Spec-driven GitHub Projects sync script -> done (PS 5.1 + PS 7 dry-run verified)
- Live remote push & GitHub Project board population -> blocked externally in sandbox

CLOSE:
- Remaining blocker: run authenticated host push_and_sync_github.ps1 outside sandbox TLS/keyring restrictions.
- Suggested commit title: docs(projects): split monolithic roadmap into 37 atomic spec sheets & GitHub Projects v2 sync

AAR:
- Triggers: (1) a rule violation was found (monolithic bundled docs kept locally); (2) first Windows PowerShell 5.1 dry-run failed due to $PSScriptRoot inside param(); (3) outbound GitHub push/API blocked by sandbox TLS/keyring.
- Sustain: testing both Windows PowerShell 5.1 and PowerShell 7 caught the $PSScriptRoot param bug before commit.
- Improve approach: never summarize multiple features/phases/functions into one doc—write atomic docs/specs/<id>-<slug>.md immediately on proposal.
- Improve tools: tests/test_spec_sheets.py now enforces retired-monolith and frontmatter invariants permanently in pytest.
- Highest-risk evidenced weakness: GEMINI.md rule previously allowed docs/plans/ monolith ambiguity; replaced with explicit atomic-spec rule backed by test_spec_sheets.py.
```
