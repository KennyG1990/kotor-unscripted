---
id: MARKET-1
title: Vanilla Equipment Vendor Consignment Shelves, Owner Ledgers & NPC Buyers
repo: kotor-coop
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, economy, multiplayer
source_ref: kotor-coop/kotor_player2/{mmo_vendors.py,mmo_economy.py,mmo_comlink.py,sandbox_cluster.py,sandbox_server.py}
commits: 78e16e7 (main)
validation: validation/2026-12-06-market-1-2-vendor-trade-and-bazaar-stalls.json
---

# [MARKET-1] Vanilla Equipment Vendor Consignment Shelves, Owner Ledgers & NPC Buyers

## Problem

`TradeManager` in [mmo_economy.py](./kotor_player2/mmo_economy.py#L522) requires both players to stand online inside the same shard simultaneously (`_find_guest_by_name`). At the same time, a disembodied global chat auction house breaks KotOR immersion and drains foot traffic from city hubs. Players want diegetic merchant trade: paying vanilla equipment vendors to rent consignment shelf space, maintaining a persistent ledger of consigned items, letting both real players and simulated NPC travelers buy from that vendor, and returning to talk to that vendor in person to collect earned credits.

## Scope & Target Functions

- `kotor-coop/kotor_player2/mmo_economy.py`: add `VendorConsignmentManager` persisting `<server_dir>/vendors.json` under `SandboxClusterCoordinator.players_lock` (`threading.RLock()`), exposing `rent_shelf()`, `consign_item()`, `browse_vendor_stock()`, `buy_from_vendor()`, `tick_npc_buyers()`, `get_owner_ledger()`, `reclaim_unsold()`, and `collect_earnings()`.
- `kotor-coop/kotor_player2/sandbox_server.py` & `mmo_comlink.py`: attach consignment hooks onto curated vanilla hub equipment vendors via existing `hub_legends` (`talkRequests`) / `interact_poll` dispatching per-client `send_remote_menu(cid, spec, callbacks)` (`ModMenuScreen`, enforcing `ModMenuModel` bounds of `1..5` rows and `<= 44` char wrapped lines, never broadcasting `--dedicated` `Game::Screen::Conversation` / `talkopen`).
- Curated vanilla hub equipment vendors (`0` extra NPC models spawned): Kebla Yurt (`tar_m02aa`), Manaan Ahto Merchant (`manm26aa`), Anchorhead Equipment Vendor (`tat_m17aa`), Dantooine Enclave Quartermaster (`danm13`), Mika Dorin (`korr_m33aa`), Geeda / Oondar (`301nar`), and Citadel Station Equipment Vendor (`201tel`).

## Design & Contracts

- **Shelf Rental & Commission Sink:** Players rent `4..8` consignment shelf slots at a specific curated vanilla hub vendor for a recurring credit fee (e.g., `100 cr / 7 days` per shelf bundle) plus a `5%` sale commission sink. Zero extra NPC models are spawned in narrow 2003 BioWare corridors.
- **Persisted Owner Ledger (`vendors.json`):** Each consigned slot records `listing_id`, `vendor_id`, `owner`, `resref`, item display metadata (preserving `CRAFT-1` resource quality, `CRAFT-2` overclock tier, and `CRAFT-3` Maker's Mark & durability), `asking_price`, `listed_at`, `status` (`listed | sold_player | sold_npc | expired`), `buyer_label` (e.g., `"Revan (Player)"` vs `"Rodian Spacer (NPC)"`), `commission_paid`, and `uncollected_credits`.
- **In-Person Ledger & Collection (`STRESS-1` Debit-First Atomicity):** Talking/clicking a curated hub vendor opens a per-client `ModMenuScreen` (`Browse Stock`, `Consign / Reclaim`, `View Ledger`, `Collect Earnings`). Buying or collecting acquires `players_lock` (`RLock`), mutates and saves `vendors.json` / `players.json` **before** calling engine `coopsandbox grant` / `take_item`, and rolls back atomically if the engine call fails. Expired shelf rentals lock new consignments until renewed while allowing the owner to reclaim unsold stock and collect accrued proceeds in person.
- **Anti-Arbitrage Simulated NPC Buyers (Mandatory per `AAR-RULE-05`):**
  1. Real players may purchase any consigned item at the seller's chosen asking price (`<= 1_000_000 cr`), acting as a pure player-to-player transfer minus the `5%` commission sink.
  2. Simulated NPC travelers ONLY purchase an item when **all** three gates pass: (a) it has been listed past a configurable **player-first exclusive window** (`>= 30 min`, tunable via `CFG-1`) so real players always get first pick; (b) `asking_price <= max_npc_bid(item, vendor_price_multiplier)` where `max_npc_bid` is strictly `< live_buy_price` (`<= 80%` of scaled shop buy price for catalog/loot items, and `<= 1.35x` verifiable raw material/salvage baseline for `CRAFT-1`/`CRAFT-2` crafted items); and (c) the seller has remaining **per-player daily NPC buyout quota** (`<= 6` NPC purchases and `<= 5_000 cr` NPC payout per `24h`, tunable in `CFG-1`). NPCs provide low-population liquidity without creating an infinite credit-printing loop across `0.25x..5.0x` `vendor_price_multiplier`.

## Acceptance Criteria

- Player A rents consignment shelf space at a curated vanilla equipment vendor (e.g., Kebla Yurt in `tar_m02aa`), consigns a `CRAFT-2` crafted item or `RAID-2` schematic at a chosen asking price, and sees it recorded in that vendor's owner ledger.
- Player B walks up to that vendor, browses consigned stock via per-client `ModMenuScreen`, buys the item cleanly (paying asking price with `5%` commission sunk), and Player A returns to talk to that vendor in person to inspect the ledger entry (`sold_player`) and collect net credits atomically.
- When no player buys a fairly priced item within the player-first exclusive window, `tick_npc_buyers()` purchases it at `asking_price <= max_npc_bid`, records `sold_npc` with a flavor NPC buyer label, and holds the net payout for Player A to collect at that vendor.

## Negative & Edge-Case Checks

- Property sweep across `vendor_price_multiplier` in `[0.25, 0.5, 1.0, 2.0, 5.0]` proves simulated NPC buyers NEVER purchase overpriced shop-bought items (`asking_price > max_npc_bid` rejected by `tick_npc_buyers()`; `net_npc_payout < live_buy_price` holds across all catalog entries including `KOLTO_STARTER_CRYSTALS`).
- Bind-on-Pickup BoP items (`is_raid_restricted` Catalysts), currently equipped items, negative/zero/non-finite (`NaN`/`Inf`) prices, self-purchase attempts, exceeding rented shelf capacity, and 12-thread concurrent buy/collect races fail closed cleanly with zero item or credit duplication.

## Validation

- Verified via `tests/test_mmo_vendors.py` (56/56 unit/concurrency/regression tests passing alongside MMO economy, stress, bugfix, social, config, sandbox server, and spec suites), exhausting 12-thread buy & payout races, failed `grant` rollbacks, `vendor_price_multiplier` (`0.25x..5.0x`) anti-arbitrage sweeps across all 50 K1+K2 catalog items + `KOLTO_STARTER_CRYSTALS`/`g_i_medeqpmnt04`, and `ModMenuModel` bounds checks.
- Verified live on 2 real hidden `engine.exe` clients connected to a `--dedicated` `manm26aa` server (`tools/mmo_vendor_live_probe.py`, `9/9 passed`, `ORPHAN_ENGINE_COUNT=0`) and visually inspected OpenGL capture `market1-consignment-menu.png` (`validation/2026-12-06-market-1-2-vendor-trade-and-bazaar-stalls.json`).
