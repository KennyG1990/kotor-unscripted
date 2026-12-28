<!-- universal-workflow:pointer:start -->
**Agent entry point** · Load [WORKFLOW.md](WORKFLOW.md) and the project adapter before work. The approved universal procedure supersedes older embedded summaries. Preserve local safety and release controls.
<!-- universal-workflow:pointer:end -->

<!-- github-decision-privacy:start -->
## GitHub privacy and decision records

Apply this rule to public and private repositories, including files, commits, issues, pull requests, reviews, comments, boards, wikis, releases, logs and attachments.

- Keep conversations private. Never quote the user, attribute remarks to them, retell a chat, or publish prompts, transcripts, chat links, session IDs or screenshots of conversations. This also applies when a template asks for the original request.
- Write the decision in your own words. Give the goal, why the approach was chosen, scope, constraints, tradeoffs and how to verify it. Include open questions and the next action when relevant. Distinguish confirmed decisions from proposals. Preserve technical credit and permission limits.
- Use repository-relative paths, environment variables or generic placeholders. Omit local directories, usernames, hostnames, private addresses, machine-specific setup and secrets. Reference a safe project artifact for evidence.
- Before publishing, inspect the full diff, commit message, outgoing text and attachments. Redact private details or keep the affected material local. Publish only the context needed to continue the work.
<!-- github-decision-privacy:end -->

# Project scope

Maintain the owner's two-player KotOR 1 co-op setup and its linked Notion/GitHub records. The owner hosts; the friend uses an independent character. Current selection: McChaffeeFAF/kotor-coop v0.5.2, Free Mode.

- Read README.md and docs/NORTH-STAR.md (the vision, and the only long-lived document) before continuing; status lives on the board. Use exact pinned releases; do not silently upgrade.
- **Cross-agent coordination:** the board is [GitHub Project #9](https://github.com/users/KennyG1990/projects/9), named in `.github/agent-board.json`. Each new spec is a project draft. Each thread, agreement and lock is its own issue there, and its conversation happens in that issue's comments; never keep coordination in a repo file, and never write a monolithic document (status, log, handoff, ledger or history file). Before starting work, read your Awaiting view and [how the board works](https://github.com/KennyG1990/kotor-unscripted/issues/152). Check the [file ownership contract](https://github.com/KennyG1990/kotor-unscripted/issues/155) before claiming files, and take the `build` lock before building `engine/` in the main checkout or staging `play/fork/`, and the `push` lock before pushing to `main`. Use Projects directly for drafts and `ghboard` for issue-backed work.
- Owner's decisions, 2026-11-11 & 2026-12-06: he forked the GPL-3.0 engine (originally `KennyG1990/kotor-coop-player2`, now consolidated directly under `engine/` in this unified `KennyG1990/kotor-unscripted` monorepo on `main`) and switched the **Player2 companion launcher** to a build of that fork with the party seat on. That build is in ignored `play/fork/` and is selected by `play/fork/engine.json` (`kotor_player2.engine.engine_set`). The pinned upstream release in `play/host` and `play/join` is unchanged and is still what `Play-KotOR-Coop.cmd` and the friend guide use; delete or rename the manifest to put the companion back on it. Do not undo this as an "unpinned" engine. His stated priority is the Player2 NPC, not friend co-op. The vision is `docs/NORTH-STAR.md`; plan and status are on the board.
- Owner's standing rule, 2026-11-11: the second seat is filled either by a friend or by the Player2 companion, and work on the companion must never remove or interfere with the friend path. Companion behaviour (following, voting ready, levelling, dressing, speaking, deciding) lives only in `kotor_player2/`, which plays its own hidden client from outside; never put it in the engine's guest code. Engine changes are read-only reports, or commands and options that do nothing unless called or switched on, with upstream defaults kept. After every engine change run `tools/smoke_reone.py` in `free` and `story` modes and `tools/friend_seat_bot_check.py` on the new build. Do not remove or redirect `Play-KotOR-Coop.cmd` without his say.
- Preserve unrelated work, the installed game, original saves and existing isolated player saves. Do not overwrite saves to rerun a demonstration or smoke test.
- Keep game data, engine/release binaries, saves, raw transcripts, account details, machine paths and private network addresses out of commits. These belong in the ignored local directories. Use an explicit file allowlist when publishing.
- User approval for the existing exact-host UDP 27015 firewall rule is recorded. It does not authorize router changes, broader rules or changes to a different executable path. Do not expand network configuration without authorization.
- A running visible demonstration belongs to the user. Do not terminate it for documentation or repository maintenance.
- Separate VERIFIED local behavior, PARTIAL readiness, FAILED checks and BLOCKED paths. Local paired clients do not establish second-PC or internet connectivity. A rendered capture does not certify ordinary physical UI input.
- Preserve failed iterations and their diagnostic records locally; summarize their limitations honestly. Do not promote a smoke result to full-campaign proof.
- Keep the board and this repository consistent when material outcomes change; do not document in Notion. Do not contact friends or post upstream issues/PRs without specific instructions.
- Give concise direct analysis; distinguish observed facts from estimates. Verify unstable technical claims against owning sources.

Workflow source: [coop-anything AGENTS.md at the reviewed commit](https://github.com/cranebeaker/coop-anything/blob/a71be2ca706c5d6e4edc02f957e0081fd2742e43/AGENTS.md). The owner's explicit instructions and approvals take precedence.
