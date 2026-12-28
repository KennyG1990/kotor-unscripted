---
id: RAID-2
title: Non-BiS Raid Drops (Exotic BoP Catalysts, Tradeable Schematics, and Stronghold Trophies)
repo: kotor-coop
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, raid, economy
source_ref: kotor-coop/kotor_player2/{mmo_raids.py,flashpoint.py,sandbox_server.py,mmo_economy.py,mmo_crafting.py,mmo_vendors.py}
commits: 78e16e7 (main)
validation: validation/2026-12-06-faction-raid-group-progression-wave.json (test_raid_loot_split.py + test_custom_character_and_flashpoint.py + 4/4 live OpenGL progression probe)
---

# [RAID-2] Non-BiS Raid Drops (Exotic BoP Catalysts, Tradeable Schematics, and Stronghold Trophies)

## Problem

[flashpoint.py](./kotor_player2/flashpoint.py) (`g_w_lghtsbr06`, `g_w_sbrcrstl18`) and [sandbox_server.py](./kotor_player2/sandbox_server.py#L97) (`WORLD_BOSS_UNIQUE_LOOT`) drop finished top-end weapons/robes directly on boss death, letting raid groups cap out gear from a single boss lock while bypassing crafting, planetary harvesting, and player trade (`STRESS-1` economy sink goals).

## Scope & Target Functions

- `kotor-coop/kotor_player2/sandbox_server.py`: replace direct BiS finished-weapon tables in raid clears (`WORLD_BOSS_UNIQUE_LOOT` / raid victory awards) with `RAID_CATALYST_DROPS`, `RAID_SCHEMATIC_DROPS`, and `RAID_TROPHY_DROPS`.
- `kotor-coop/kotor_player2/flashpoint.py`: update Stage 4 rewards (`Archon Vaelor` clear) to grant mid-tier starter saber chassis + BoP catalyst / blueprint token + trophy rather than capped endgame `g_w_sbrcrstl18`.
- `kotor-coop/kotor_player2/mmo_economy.py`: enforce `is_raid_restricted()` Bind-on-Pickup lock for exotic Catalysts while explicitly permitting **Schematics** (`blueprint_<slug>`) inside `!trade` and `MARKET-1` without vendor exploit resale.

## Design & Contracts

- **Three Raid Reward Pillars (Replaces Direct BiS Drops):**
  1. *Exotic BoP Catalysts* (`star_forge_alloy`, `nihilus_void_essence`, `malachor_conduit`): non-tradeable, stored in vault/materials, mandatory core reagent for `CRAFT-2` experimental assembly to reach true top-tier stats.
  2. *Named Schematics (`blueprint_<slug>`)*: unlockable once per crafter OR tradeable to other players via `!trade` / `MARKET-1`, creating direct demand between raiders and crafters.
  3. *Prestige Cosmetics & Housing Trophies*: Stronghold trophies (`Malak Mask Pedestal`, `Ravager Holocron`, `Krayt Skull` for `HOUSE-1`), rare blade color crystals, and chat/profile titles (`BOUNTY-1`).
- Keeps existing retail safety: every non-catalyst physical item granted to KotOR bags still maps to verified retail UTI templates or vault metadata so K1/K2 item loading never fails (`RC10-2`).

## Acceptance Criteria

- Raid & Flashpoint bosses stop handing out capped finished BiS weapons (`g_w_lghtsbr06`, `g_w_sbrcrstl18` stay retired/chassis-only or require catalyst upgrade).
- Raiders receive persisted Catalysts + rolled Schematics + Trophies cleanly across disconnects and epoch shifts.
- Tradeable Schematics transfer atomically in `!trade` (`TradeManager`) while BoP Catalysts are strictly blocked from `!trade`, `!sell`, and `MARKET-1`.

## Negative & Edge-Case Checks

- Attempting to trade, drop, or vendor-sell a BoP Catalyst (`star_forge_alloy`) fails cleanly with a Bind-on-Pickup message (`is_raid_restricted`).
- Granting a duplicate schematic offers safe fallback (either tradeable spare scroll or modest salvage credit conversion `< buy_price` threshold).

## Validation

- Verified unit tests in `tests/test_raid_loot_split.py` and updated `tests/test_custom_character_and_flashpoint.py` / `tests/test_sandbox_server.py` confirming zero finished-BiS raid drops across all 7 encounter tables + World Bosses, strict BoP Catalyst locks, and atomic schematic transfers across `!trade` and `MARKET-1`.
- Verified live OpenGL engine probe (`tools/mmo_progression_live_probe.py`).
