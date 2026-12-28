---
id: MERC-2
title: Opt-In Signature LLM Lieutenant Companion Bounded by budget.py
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, companions, ai
source_ref: kotor_player2/{budget.py,mmo_mercenaries.py,mmo_chat_commands.py,mmo_comlink.py,mmo_director.py,sandbox_server.py}
commits: pending-push
validation: pytest tests/test_signature_lieutenant.py tests/test_mercenary_squads.py tests/test_sandbox_server.py (all passed) + live danm14aa OpenGL verification (`validation/2026-12-10-merc2-craft7-verification.json`)
---

# [MERC-2] Opt-In Signature LLM Lieutenant Companion Bounded by budget.py

## Problem

Players love talking and bonding with Player2-driven LLM companions, yet binding an LLM brain to every hired combat follower across multiple players would blow through [budget.py](./kotor_player2/budget.py) quotas (`PER_MINUTE = 6`, `DAILY_JOULES = 200`), introduce multi-second stalls inside combat loops, and trigger HTTP 429/500 outages under multiplayer load.

## Scope & Target Functions

- `kotor-coop/kotor_player2/sandbox_server.py` & `legends.py`: allow each player at most **1** active opt-in Signature Lieutenant occupying 1 of the 4 `MERC-1` party slots (`!lieutenant summon/dismiss/personality`).
- `kotor-coop/kotor_player2/budget.py` & `player2.py`: enforce strict `CallBudget` guards (`PER_MINUTE = 6`, `DAILY_JOULES = 200`, `WAIT_SECONDS = 30`) solely for sparse non-blocking dialogue, post-fight reaction, and cantina lore banter—NEVER inside per-tick combat AI.

## Design & Contracts

- **Clean Split — C++ Combat vs Opt-In LLM Roleplay:** Combat positioning, Force powers, targeting, and healing stay 100% deterministic inside C++ (`0 ms`, `0` Joules). The LLM personality (`ai_router` / Player2 / OpenRouter via `legends.py` + `player2.py`) triggers **only** on explicit player `!talk <lieutenant> ...` chat, boss kills, or rare cooldown-gated barks (`>= 90s` cooldown).
- **Zero-Failure Degrade (`OverBudget`):** If `budget.py` hits minute/daily caps or Player2 is offline/unconfigured, the Lieutenant fights and follows identically using deterministic C++ combat scripts and falls back silently (no combat freeze or error spam).
- Just like `MERC-1`, if a human group expands to 4 real players, the Signature Lieutenant politely steps down cleanly back to the player's ship/cantina (`SHIP-1`/`HOUSE-1`).

## Acceptance Criteria

- A solo/duo player can summon at most 1 Signature Lieutenant (occupying 1 of 4 party slots), converse with them via `!talk` in-character, and observe zero combat tick stalls during LLM latency.
- Calling Player2 strictly respects `budget.py` daily Joule caps and per-minute rate limits (`OverBudget`), degrading to silent deterministic C++ combat cleanly when capped.

## Negative & Edge-Case Checks

- Rapid `!talk` spam against the Lieutenant hits per-player cooldown / `CallBudget` without starving shard event loops or other players' requests.
- Attempting to summon a 2nd Signature Lieutenant replaces or refuses cleanly; 4-human party auto-dismisses the Lieutenant without crashing active threads.

## Validation

- Verified in `tests/test_signature_lieutenant.py` (`4` dedicated unit/async/budget/chat tests) + `tests/test_mercenary_squads.py` + `tests/test_sandbox_server.py`: strict 1-per-player opt-in cap, generic-before-lieutenant eviction & 4-human clean auto-dismiss, non-blocking `SandboxAiRouter.submit_async` + `CallBudget` (`PER_MINUTE=6`, `DAILY_JOULES=200`, `OverBudget` & offline fallback with `give_back`), `>= 90s` boss-kill bark cooldown, `8s` `!talk` cooldown, isolated `lieutenant-joules.json`, and zero LLM calls during `step()`.
- Live isolated `danm14aa` headless OpenGL verification (`validation/2026-12-10-merc2-craft7-verification.json`): `!lieutenant summon vanguard` spawned `Commander Vex`, live `!talk lieutenant ...` responded without stalling combat ticks, and `dismiss_lieutenant` despawned cleanly (`orphan_engine_count=0`).
