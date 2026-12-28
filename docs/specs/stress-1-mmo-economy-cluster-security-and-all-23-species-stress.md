---
id: STRESS-1
title: MMO Economy Exploit Hardening, Cluster/RCON Isolation, Social Cleanup, and All-23-Species Live Stress Sweep
repo: kotor-coop
milestone: v0.8.0-mmo-hardening
status: Done
labels: bug, security, testing
source_ref: kotor-coop/kotor_player2/{mmo_economy.py,mmo_comlink.py,mmo_social.py,sandbox_server.py,sandbox_cluster.py}, kotor-coop/tests/test_mmo_adversarial_stress.py, kotor-coop/tools/species_all23_stress_check.py
commits: kotor-coop@uncommitted
validation: VERIFIED (53 passed in targeted pytest including all 7 adversarial stress tests; 23/23 playable species live stress sweep passed on Combined K1+K2 manm26aa with 16 remaining species visually verified in race1-remaining-16-species-darkside.png and ORPHAN_ENGINE_COUNT=0).
---

# [STRESS-1] MMO Economy Exploit Hardening, Cluster/RCON Isolation, Social Cleanup, and All-23-Species Live Stress Sweep

## Problem

`[REPRODUCED]` Adversarial code and stress audits across the MMO backend and engine integration uncovered 7 real multiplayer failures alongside unverified edge species:

1. **Kolto Supply Crate infinite-credit exploit (`mmo_economy.py` / `sandbox_server.py`):** `_buy_kolto_crystal` sold a `200 cr` crate containing `g_w_sbrcrstl01` / `u_l_crys_01`, which matched Tier 4 vendor resale (`900 cr`) + Medpac (`60 cr`), letting any player generate **`+760 cr` net profit per click** at `1.0x` vendor pricing.
2. **Discounted vendor arbitrage & Comlink price mismatch (`mmo_economy.py`, `mmo_comlink.py`):** `sell_value_for()` ignored `vendor_price_multiplier`, so lowering vendor prices below `0.50x` allowed infinite buy->sell credit generation, while Comlink vendor menus displayed unscaled base prices.
3. **Non-atomic bank withdrawal race (`mmo_economy.py`, `sandbox_cluster.py`):** `bank_withdraw()` invoked `coopsandbox grant` before decrementing and persisting `players.json` without a lock, allowing concurrent threads/shards to double-withdraw vaulted credits or items.
4. **Cumulative trade quantity cap bypass (`mmo_economy.py`):** `TradeManager.add_item()` checked per-call `count <= MAX_TRADE_QTY` (`20`) rather than cumulative `new_qty`, enabling unbounded stack offers.
5. **UDP mux single-IP session starvation (`sandbox_cluster.py`):** `ClusterUdpMux` accepted unlimited source ports from one client IP up to `max_sessions` (`64`), allowing one IP to lock out legitimate players.
6. **RCON `set` shard config clobbering & `NaN`/`Inf` injection (`sandbox_cluster.py`):** `execute_rcon('set ...')` replaced each shard's `daemon.config` with coordinator `self.config` (overwriting non-gateway `zone_id`, `port`, and `save_slot`) and accepted non-finite floats/ints.
7. **Guild stale invite hijack, blank invite target & sticky kick tag (`mmo_social.py`, `sandbox_server.py`):** Disbanding a guild retained pending `invites` (allowing tag reuse to inherit old invitations), blank targets were stored in `invites`, and `_handle_guild_command('kick')` left persisted `guild_tag` intact in `players.json`.

## Scope & Target Functions

- `kotor-coop/kotor_player2/mmo_economy.py`: `KOLTO_STARTER_CRYSTALS`, `buy_price_for()`, `sell_value_for(..., price_multiplier=...)`, `format_shop_summary()`, `_bank_lock()`, `bank_deposit()`, `bank_withdraw()`, `TradeManager.add_item()`
- `kotor-coop/kotor_player2/mmo_comlink.py`: `open_shop_tier_menu()`, `open_sell_menu()`
- `kotor-coop/kotor_player2/mmo_social.py`: `GuildManager.invite()`, `GuildManager.leave()`
- `kotor-coop/kotor_player2/sandbox_server.py`: `_handle_guild_command()` (`kick` cleanup)
- `kotor-coop/kotor_player2/sandbox_cluster.py`: `ClusterUdpMux(..., max_sessions_per_ip=8)`, `SandboxClusterCoordinator.players_lock` (`threading.RLock`), `execute_rcon('set ...')`
- `kotor-coop/tests/test_mmo_adversarial_stress.py`: 7 unit, concurrency, and negative regression stress tests
- `kotor-coop/tools/species_all23_stress_check.py`: live Combined K1+K2 sweep of all 23 species (`skin=0`, `skin=1`, `setalign 50/0`, `coopmove`, non-black RGB verification, and 16-tile visual grid)

## Design & Contracts

- **No-Arbitrage Economy Invariant:** Moved Tier 4 shop crystal templates to `g_w_sbrcrstl02` / `u_l_crys_02`, locked `KOLTO_STARTER_CRYSTALS` (`g_w_sbrcrstl01`, `u_l_crys_01`) resale to `90 cr` (`60 + 90 = 150 cr < 200 cr`), scaled `sell_value_for` by `min(1.0, price_multiplier)`, capped shop-item resale strictly at `<= buy_price // 2`, and aligned Comlink UI labels with `buy_price_for` / `sell_value_for`.
- **Reentrant Debit-First Bank Locking:** Converted `SandboxClusterCoordinator.players_lock` to `threading.RLock()` and serialized `bank_deposit` / `bank_withdraw` via `_bank_lock(daemon)`, persisting decremented vault balances to `players.json` before invoking `coopsandbox grant` (restoring & saving on grant failure).
- **Cluster & Social Hardening:** Bounded `ClusterUdpMux` at `max_sessions_per_ip=8`; switched `execute_rcon('set ...')` to update only the changed attribute per shard (`clean()`) while rejecting `NaN`/`Inf`; pruned guild invites on disband, rejected empty invites, and cleared kicked `guild_tag` in `players.json`.

## Acceptance Criteria

- Kolto Supply Crates and all 50 K1+K2 catalog items always satisfy `sell_value < buy_price` across `vendor_price_multiplier` values from `0.25x` to `5.0x`.
- 12 concurrent threads racing `bank_withdraw('500')` on a `1,000 cr` vault award at most `1,000 cr`; trade cumulative quantity stops at `MAX_TRADE_QTY`.
- Single-IP UDP flood hits `max_sessions_per_ip` without starving a second IP; RCON `set` propagates multipliers across active shards without touching non-gateway `zone_id`/`port`/`save_slot`.
- Live Combined K1+K2 stress sweep swaps and animates all `23/23` species without crash, blank frame, or orphan `engine.exe`.

## Negative & Edge-Case Checks

- `bank_withdraw` on `RuntimeError` during `grant` leaves vaulted credits and items intact on disk.
- RCON `set xp_multiplier nan`, `set xp_multiplier inf`, and `set bot_count inf` raise `ValueError` cleanly without mutating live config.
- Accepting a disbanded guild's stale invite after tag reuse fails cleanly; blank guild invites are rejected; kicked members lose persisted `guild_tag`.

## Validation

- Targeted MMO + stress pytest suite (`tests/test_mmo_adversarial_stress.py` + 6 coupled MMO suites): **`53 passed`** (`24.52s`), `0 failed`.
- Live all-23-species Combined K1+K2 `manm26aa` sweep ([2026-12-06-stress-all-23-species-and-mmo-hardening.json](./validation/2026-12-06-stress-all-23-species-and-mmo-hardening.json)): **`ALL23_EXIT=0`**, `species_swept=23`, `remaining_16_grid=16`, **`ORPHAN_ENGINE_COUNT=0`**, and all 16 remaining species visually inspected in `race1-remaining-16-species-darkside.png` (honestly noting `devaronian` Stage 4 chroma drain looks subtle warm copper and `gand` crouched `n_gand` frame sits low).
