---
id: GEAR-3
title: Attunement Slots for Top-Tier Gear (Optional Server Rule, Level-Scaled Slots, Unattuned Items Run Attenuated)
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: In Progress
labels: enhancement, crafting, economy, d20, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{include/reone/game/object/item.h,src/libs/game/object/item.cpp,src/libs/game/itemdescription.cpp,src/libs/game/coopfree.cpp,src/libs/game/coopsession.cpp,src/libs/game/object.cpp,src/libs/game/object/creature.cpp,src/libs/game/equipmentrules.cpp,src/libs/game/equipmentoperation.cpp,src/libs/game/action/equipitem.cpp,src/libs/game/storesession.cpp}; kotor-coop/kotor_player2/{crafting/rules_attunement.py,crafting/mgr_keyed_gear.py,crafting/mgr_materials.py,mmo_server/daemon_core.py,mmo_server/bank_items.py,mmo_economy.py,mmo_vendors.py,vendor_delivery.py,vendor_expiry.py,vendor_purchase.py}; SW5e (sw5e.com), Enhanced Items: Attunement, as inspiration
commits: -
validation: Phase 1 VERIFIED (validation/2026-12-10-gear3-phase1-keyed-gear-verification.json); Phase 2 VERIFIED (2026-12-19, validation/2026-12-19-gear-3-phase2.json): full tests.exe 4393 passed / 13 skipped / 0 failed (640 suites), focused GTests 12/12 + 16/16, 31 Python suites 549 passed (8/8 test_gear_attunement.py), live hidden-game K1 5/5 + 4 PNGs inspected, friend checks 32/32 + 24/24 + 9/9, Independent Challenger R6 VERDICT PASS
---

# [GEAR-3] Attunement Slots for Top-Tier Gear

> **Approved by Ken, 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): greenlit as drafted. Each "Flag for Ken" and Open Decision below is settled as listed in #182's ruling comment: the drafted or recommended option, or SW5e's rule as written where none was drafted.

## Problem

Nothing limits how many top-tier items a character wears at once. Forged Masterwork and catalyst gear, CRAFT-8 Master/Ancient sabers, GEAR-2 multi-module implants and raid uniques all stack. On a long-lived Persistent Galaxy shard that drives power creep in raids and frontier PvP. SW5e solves this with attunement: only a few enhanced items work at full power at once.

## Reconciliation

Verdict NEW (SW5E-20). Uses COMBAT-2 (proficiency table, short-rest signal). No item cap exists anywhere. Checked:

- `getItemUseRestriction` (`equipmentrules.cpp`): feats, body type and subrace only.
- `Item::rebuildActiveProperties` (`item.cpp`).
- CRAFT-0 craft flags `kCraftFlagCorrupted`, `kCraftFlagMasterwork` and `kCraftFlagAttenuated` (`item.h`).
- RAID-2's `is_raid_restricted` (`mmo_economy.py`) is a trade rule, not an equip cap.

It builds on CRAFT-0's attenuation path. An unattuned item behaves exactly like a worn-out (attenuated) item: the base item works and positive custom properties are suppressed. That matches SW5e's "unenhanced benefits only" with no new equip refusal and no duplicate suppression code.

Naming collision, flagged for Ken: RAID-1 already uses "attunement" for raid access (`RAID_ATTUNEMENT_SPECS`, `format_attunement_status` and `use_transponder_key` in `mmo_raids.py`, and the `!attune` handler in `mmo_chat_commands.py`). SW5E-3 uses "bond". This spec says "gear attunement" in code (`gear_attune`); the player-facing word is Ken's call ("Attuned" or "Keyed").

## Scope & Target Functions

- `item.h` / `item.cpp`: new flags `kCraftFlagRequiresAttunement = 1 << 3` and `kCraftFlagAttuned = 1 << 4`. `isAttenuated()` also returns true when an item requires attunement and is not attuned.
- `coopfree.cpp`: a new op `item_attune <who> <craft_id> <on|off>`, modelled on `item_durability`. It sets or clears `kCraftFlagAttuned` and calls `rebuildActiveProperties`. The `take_item` path clears `kCraftFlagAttuned` whenever a forged item leaves a character.
- `mmo_crafting.py`:
  - `derive_forged_properties` sets `requires_attunement` in the forge payload when the rule is on.
  - A new `gear_attune_slots(level)`, mirroring COMBAT-2's proficiency table, and an "Attune gear" page in the workbench ModMenu (`open_workbench_menu`), following DIEGETIC-1. There is no chat command.
- Server config: `gear_attunement_enabled`, default `false`. While it is off, no forged item ever gets the flag, so behaviour is unchanged.

## Design & Contracts

- **Slots.** As in SW5e, a character can attune as many items as their proficiency bonus. The bonus comes from COMBAT-2's table by character level: +2 at levels 1-4, +3 at 5-8, +4 at 9-12, +5 at 13-16 and +6 from 17. If Ken extends that table past level 20 (COMBAT-2 flag), the slot count follows.
- **Cost per item.** SW5e: Standard, Premium and Prototype cost 1 slot; Advanced, Legendary and Artifact cost 2. Mapped onto the shared quality ladder (CRAFT-8):

| Quality tier | SW5e rarity | Slot cost |
|---|---|---|
| Fine | Premium | 1 |
| Superior | Prototype | 1 |
| Masterwork | Advanced | 2 |
| Top band | Legendary | 2 |
| Catalyst band or RAID-2 unique | Artifact | 2 |

- **Which items need attunement** (SW5e marks only some items):
  - Any forged item with an imprinted `bonus_feat`.
  - Any CRAFT-8 saber of grade Journeyman or higher.
  - GEAR-2 implants with 3 or more modules.
  - Every Masterwork-or-higher forged item.

  Retail vendor items and campaign items never need it.
- **Attuning.** SW5e attunes over a short rest. The player picks the item at the workbench menu, and it attunes at their next COMBAT-2 `RestKind::Short` signal (120 s out of combat). There is no separate timer. The daemon adds up the slot cost of every attuned or pending item the character owns, from the `inventory` op (inventory and equipped), and refuses a pick that would exceed the cap. Unattuning is instant at the same menu.
- **Changing hands.** SW5e ends attunement when the item changes hands, so any transfer, trade or vault move to another character clears it.
- **Interplay:**
  - CRAFT-6 set bonuses count only pieces that are attuned or don't need attunement (CRAFT-6 amendment).
  - Durability under 20 still attenuates an attuned item.

## Acceptance Criteria

- With the rule off, forged items behave exactly as before. A regression run of `tests/test_mmo_crafting.py` passes unchanged.
- With the rule on, a level-6 character (3 slots) can attune one Masterwork item (2) and one Superior item (1). A third attunement is refused with "no attunement slots left (3/3)".
- An unattuned Masterwork saber still swings with its base damage, and its custom properties show as suppressed in the tooltip, as when worn out.
- Trading an attuned item to another player arrives unattuned.

## Negative & Edge-Case Checks

- `item_attune` on a non-forged item, an unknown craft id or another player's item is refused.
- Levelling down (a respec) below the attuned slot cost unattunes the newest items until within cap; nothing is destroyed.
- A Player2 companion's gear follows the same rule through `kotor_player2/` only.
- No change to the friend co-op path: the flag is never set outside the Persistent Galaxy forge.
- The host owns the flag. Clients cannot set it, and the vault saves it with the item.

## Validation

- pytest: `tests/test_gear_attunement.py` (off-by-default parity, slots, costs, 3/3 Lv6 refusal, durability attenuation, companion check, trade/bank unkeying, respec level-down trim, and "Keyed" workbench ModMenu — **Phase 1 VERIFIED**, `validation/2026-12-10-gear3-phase1-keyed-gear-verification.json`).
- Host / Launcher / CLI / RCON wiring (`SandboxServerConfig.gear_attunement_enabled`, `#sbxSrvGearAttunement`, `--gear-attunement`, RCON `set gear_attunement_enabled`): **VERIFIED** in `tests/test_launcher_server.py`, `tests/test_server_rcon_and_security.py`, and live headless Chrome Playwright UI (`validation/2026-12-10-sw5e-host-rules-launcher-rcon-verification.json`).
- **Phase 2 (2026-12-19, VERIFIED, `validation/2026-12-19-gear-3-phase2.json`):**
  - C++ (`item.h`/`item.cpp`/`itemdescription.cpp`/`coopfree.cpp`/`coopsession.cpp`/`creature.cpp`/`equipmentrules.cpp`/`equipmentoperation.cpp`/`equipitem.cpp`/`object.cpp`/`storesession.cpp`): `kCraftFlagRequiresAttunement`/`kCraftFlagAttuned`, `isAttenuated()`, `Keyed Gear:` tooltips, `item_attune` & guest `hostHandleGuest` bit-4 strip, `bankDeposit`/`vendor` normalization, `rest [short|long]` for unattuned gear without charge pools, ownership transfer attunement clearing across trade/store/drop/transfer/equip.
  - Python (`crafting/{rules_attunement.py,mgr_keyed_gear.py,mgr_materials.py}`, `mmo_server/{daemon_core.py,bank_items.py}`, `mmo_economy.py`, `mmo_vendors.py`, `vendor_{delivery,expiry,purchase}.py`): live short-rest keying + error rollback, Bazaar consignment/reclaim/expiry/NPC buyout & cold-boot `delivered` ledger ownership transfer, plain `threading.Lock()` hardening across forged and crafting-locker paths, and `TradeManager.confirm` rollback bit preservation.
  - Verification: full `tests.exe` `4393 passed / 13 skipped / 0 failed` (`640` suites); focused GTests `12/12` + `16/16`; `31` Python pytest suites `549 passed` (`8/8` in `tests/test_gear_attunement.py`); live 2-client hidden-game K1 `manm26aa` `5/5` + 4 rendered `1280x720` PNG screenshots inspected; friend checks `SMOKE_FREE 32/32`, `SMOKE_STORY 24/24`, `FRIEND_SEAT 9/9`; Independent Challenger R6 `VERDICT: PASS`.
