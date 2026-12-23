---
id: STAB-6
title: Make consequential server errors visible and recoverable
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: mmo_server/daemon_core.py, sandbox_cluster.py, flashpoint.py
commits: c3905aa, b0d47e8, 4c501e6, 9847f27, 6936051, 806a2bd, 2c1a597, 3caacbe, 66404a4, 6cc4303, 0cf79e2, 81fb701, 52f33ae, b817bd1, 294daac, 6034900, 23ddcbf, acaa6a0, 591e860, f8e0e4c, d08d619, 0066c1b, dae5c3b, 47c8c55, 73b086d, ce549a5, 80f8cf4, 691cb47, 8616dd6, 9072622, c62eb36
validation: Partial, see #284
---

# [STAB-6] Make consequential server errors visible and recoverable

## Problem

Broad exception handlers can hide operations that failed after changing state. Optional visual cleanup has different consequences.

## Scope & Target Functions

P1 · #279 · Codex · mmo_server/daemon_core.py, sandbox_cluster.py, flashpoint.py.

## Design & Contracts

Classify by player impact. Return explicit failures for state writes, preserve recovery data, and record bounded operator diagnostics with no private values.

## Acceptance Criteria

For #523, restore saved alignment before accepting dialogue changes from that guest. Consume the host sample only once per update. Check the guest and the returned value. Save explicit choices before sending them. Preserve a failed save for recovery without overwriting newer progress. Weekly recovery must remain available before a quest choice, item exchange or trial reward. Independent recipients must retain progress if another save conflicts. For #524 an upgraded host checks the connection, character, active actor and loaded area before applying alignment. Both poll methods advertise support. A rejected exact command must never fall back to name lookup.

A failed save or dispatch produces a visible outcome and one useful operator record. Cosmetic faults remain isolated.

For #501, reserve a weekly payout and checkpoint pending edits on an existing save together. Calculate the payout on a copy. Only publish it after rechecking the character, stored version and committed result. An unresolved claim stays under review. After a failed grant, save only the original character if its revision still matches. Retain conflicting edits across departure for a separate shutdown copy. For #503 a first claim with no saved profile reserves a private progress copy in the same database transaction. The copy is removed only with its own successful profile publication. Failed or interrupted claims can leave historical copies even after a later save. Once normal database recovery has completed and the server has stopped, use the offline comparison tool from #420 to see the earlier XP alongside the current profile. An unmatched reservation needs investigation. No automatic restore or payout. See tests/test_weekly_claims.py for interruption, retry and a new character whose first save has yet to complete.

For #499, opening a menu must preserve unsaved XP and quest changes, even without a dirty flag. A fresh stored version can replace a clean profile. Competing edits pause that action and preserve both copies. The weekly read retry and native arrival each have their own recovery path. Test the Destiny menu through a fresh process, two-player removals, legacy defaults, seeded arrivals and blocked harvesters in tests/test_profile_writes.py.

For #457, an ordinary save must compare the last observed profile inside the write transaction. Keep both versions when edits conflict. Targeted saves must refuse the group. A general save must persist unrelated players and report the conflict. Check fresh-process reads, legacy vaults, interrupted writes and competing workers in tests/test_profile_writes.py.

Bank actions save only the participant. A failed debit before delivery must never charge on a later save. Keep an uncertain deposit for review. Credit transfers (#465) record the original wallet, bank, proposed balance and operation ID before dispatch. On a supported host verify the matching receipt and current balance. On an older host require a positive reply and the observed wallet change. Never retry a missing payment or automatically refund an uncertain withdrawal.

Keep an unresolved transfer pending across restart. Show review in the bank menu and prevent further credit transfers until reconciled. For an authoritative vault, save the corresponding character with the balance. Check tests/test_bank_credits.py. Two local clients on f0fe20e4c4 reopened a pre-disconnect backup with 3,850 credits in the wallet and 150 in the bank after two withheld replies. This covers one coordinator. For physical inventory (#466), require a compatible host, enough saved capacity for the entire batch including preserved equipment, and a matching receipt and backpack change. Resolve the original forged effects and wear before removal. Reserve the full item description until settlement. A missing reply or failed partial reversal needs review. Keep it unavailable after reopening.

For #492, stop all hosts and run `python tools/compare_held_progress.py "STATE_DIRECTORY" --market`. Use the same installation and privacy options as the bank report below. Queued goods, unconfirmed returns, purchases, seller credits and payouts are distinct. A matching listing does not establish delivery. Missing legacy links are unverified. The report flags absent holder groups in nonempty storage even when a live loader could default them to empty. Preserve the world and review conflicts before any action.

For #478, stop all hosts before running `python tools/compare_held_progress.py "STATE_DIRECTORY" --bank`. For redirected launcher storage add `--install "INSTALL_DIRECTORY"`. Use `--names` only during private review. The current list shows unresolved requests, including those without a separate recovery file. Paused copies can repeat a current or resolved request. Never total the two lists or infer delivery from the requested amount. An unreadable ticket still needs review. The command cannot retry or settle a transfer. Preserve all files if inspection fails.

For #469, move a crafting part, essence or schematic between the bank and its locker in one database transaction. Preserve unrelated rows. Refuse absent stock, duplicate parts, unreadable records and a replaced selection. For #471 pin the original bank selection, profile revision, owner and character bytes through every host query. A canceled write must roll back the cached changes before a later save. Exercise tests/test_bank_items.py, tests/test_bank_locker.py and tests/test_bank_reservation.py. The 206 local checks include a second worker trying the same withdrawal, SQL failures, cancellation and reopening. On f0fe20e4c4 the two-client check passed 18 cases. A different forged effect was refused, the restored coat retained 85 durability, and a lost withdrawal reply left a single grant with review required. A second withdrawal was refused. Independent replay remains open.

For #461, a standalone server using a plain shared lock must finish credit and item operations. Two workers cannot withdraw the same balance twice. Inside a transaction, refuse bank reads and writes on the same lock, including a sibling store. Check rollback and unrelated locks in a bounded subprocess. The coordinator retains its existing reentrant lock.

For #450, manual save and restart must refuse a checkpoint over newer stored progress. Check pending and active profiles in both vault modes, including two conflicting players and a concurrent save during export. Verify both copies after a later bulk flush with tests/test_checkpoint_progress.py. A manual checkpoint is distinct from periodic sync (#449).

## Negative & Edge-Case Checks

On first startup (#530), wait up to five seconds for a busy or incomplete passive checkpoint. A peer may have already published the same world. In that case verify the marker, base database and journal before continuing. An unconfirmed identity stops startup.

Exercise repeated failures, unavailable logs, retries and stale input. Do not print player records or secrets.

## Validation

Run `python -m pytest -q tests/test_alignment_delivery.py` for arrival, dialogue to zero, reconnect, save refusal, weekly recovery, party clicks and shutdown with a fresh process reading the save. At 691cb47 all 67 cases passed locally within 698 Windows checks. Keep simulated hosts separate from the hidden Ebon Hawk check and independent verification on #523. Use tests/test_alignment_native.py for the controller and the native alignment case in CoopFreeWhisperIsolationTest for the engine. Engine and friend checks remain pending on #524.

At c62eb36 the first-open checks passed locally within 218 tests. Eighty pairs of threads and eight pairs of processes opened fresh scratch worlds and retained both characters on reopen. Tests also cover delayed readers, conflicting markers and mismatched journals. See #530 for the failed baselines and the limits of this evidence.

Inject faults into representative operations and assert player state, operator output and successful retry.

## Unreadable bank records

#487 keeps unreadable balances and stacks unchanged across display, transfers, vendor returns and autosave. Show a review notice before moving goods. A pending transfer takes priority. A missing legacy count represents one item, and native durability 255 represents no wear. Check tests/test_bank_state.py and tests/test_vendor_expiry.py plus a cold reopen. Never repair an ambiguous save by guessing.

## Candidate evidence

Manual save and rolling restart now share a checkpoint. An unknown roster blocks authoritative writes. A stale area cannot flush a cached profile over a known active owner. Final readback checks the character vault. Eight baseline rejection cases reported success incorrectly. The expanded set passed 89 checks, including rejection and retry, on disposable storage. The original native response only confirmed queueing. In #303 the host now reports the manual request ID and terminal status. The coordinator requires a matching durable result in the expected slot. Build f534486d29 restored the earlier marker after an unsaved edit and forced exit on the test host. A first fixture discarded its saves between runs. The rerun retained the private runtime until after reopen. Other dispatch and encounter paths remain open.

Under #308 the launcher refuses a live restart if it cannot request a checkpoint. Queued requests and all areas share a deadline. Late replies do not authorize restart. The 88 local checks include queued expiry, missing controls and a slow update. The deadline bounds acceptance. A blocked socket can still return later. The operator must check server state if a notice or an update takes longer than the client timeout.

Under #335 each scheduled restart has an attempt ID. All contacted areas must explicitly acknowledge the same attempt. On refusal or expiry they receive cancellation and keep running. An operator sees which cancellations were unconfirmed. This requires a host supporting staged restart. Older guests ignore the provisional flag. The existing shutdown message still identifies a committed restart.

A hidden guest on build 45b692904f dropped during the warning and rejoined with zero restart events. A saved restart then produced exactly one event and an automatic rejoin. The missed shutdown case failed with a restored token and a new host past the previous tick.

Under #337 a compatible dedicated server includes a fresh instance identifier in its welcome flags. It takes precedence over token and tick guesses. On build 5efb3bd01c the replacement advanced past tick 536 to 547 while the guest was suspended. The guest returned with the same token and detected one restart. Another ordinary drop kept the count at one. A guest without a prior marker still relies on the legacy checks. Second-PC and mixed-build behavior remain unverified.

Under #341 the coordinator stops secondary areas first and requires an explicit shutdown acknowledgement and clean process exit. An unresolved host stays tracked and unavailable for travel. A retry reconciles the original warning before announcing a new one. An expired restart after gateway exit reports the outage and requires manual startup. A clean exit alone cannot prove the final save. Both hidden journeys passed on 5efb3bd01c, including a same-token guest returning after the new host passed its old tick. See #343 for the separate Windows fixture failure and rerun.

Under #342 a single-item pickup needs a matching connection, the requested template and no skipped items. Duplicate pickup events in one batch issue at most one grant. Combat drop counters and quest progress stay unchanged after refusal. A hidden host rejected an absent template and delivered one medpac without changing credits. This does not rule out a disconnect between the roster check and delivery or a later manual retry after a lost reply. Bulk rewards and persistence need separate evidence.

Under #347 an encounter clear still counts if a gear grant fails. Only confirmed items enter the earned list. A public clear does not promise equipment. Personal notices use a fresh recipient check and never fall back to a broadcast. The raid tests compare actual inventory changes, including parties where one player misses an item. These tests do not establish durable inventory or automatic recovery after a disconnect.

Under #353 online XP and credits use the current character and absolute balances. Limit each amount before sending, reject incomplete or contradictory replies, and report only confirmed deltas. Earlier profiles may omit a counter. A corrupt counter stops the grant before dispatch. Four quests plus weekly bounties and invasion caches (#354) report capped or unconfirmed outcomes without retrying. Delayed claims recheck the connection and character, and cache clicks require a current target before expiry. A competing change after the check can still cause an unconfirmed result. Weekly payouts (#356) reserve each character, UTC week and slot in SQLite before sending rewards. Interrupted claims show REVIEW. A conflicting profile needs a successful refresh before autosave can write it. Other players can still save. Process exit and reopen tests cover replay prevention. Server health (#359) reports pending slots across weeks, including deliveries still in progress. Missing history produces a warning. An interrupted grant may require operator reconciliation.

A running store (#361) checks the original file before use and commit. Reopening requires an existing database. If its file disappears, status reads warn without creating an empty world. A rollback discards only the attempted changes to cached vault digests, allowing a retry while preserving unrelated characters. Cold startup (#372) pairs a durable database ID with a small `cluster.db.world` file beside it. On a marked world, check the base file and SQLite’s view including the journal before allowing writes. A mismatch or missing database stops startup. Keep the original files together. For operator recovery, verify a consistent SQLite backup in a fresh directory first. An unmarked database is adopted on first use. Creating the marker requires local hard-link support.

The marker cannot detect an older backup of the same world, every stale journal, or removal of both database and marker. These checks do not guarantee power-loss recovery or prevent changes by another program during startup.

Under #307 the host directory identifies the area. New areas use the configured slot in their separate directories. Existing secondary areas use their single identifiable manual save. Conflicting or incomplete worlds stop startup. An unexpected fresh world on resume is closed without requesting a shutdown save. Seven baseline cases failed, including reopening slot 1004 instead of 1001. The focused set passed 68 checks. A three-host run with separate markers restored all three from disk after forced exits and reversed secondary startup order. The idle area also reopened correctly.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
