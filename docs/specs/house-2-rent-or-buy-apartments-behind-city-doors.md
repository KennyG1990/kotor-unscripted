---
id: HOUSE-2
title: Rent or Buy Your Own Apartment Behind the City's Locked Doors, Then Furnish It
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: Todo
labels: enhancement, strongholds, social, economy, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/{sandbox.py,mmo_transit.py,mmo_chat/interactions.py,mmo_comlink.py,mmo_economy.py,mmo_vendors.py,mmo_raids.py,crafting/world.py,area_card.py,world_director/hubs.py}; kotor-coop/engine/src/libs/game/{coopfree.cpp,coopsession.cpp,coopcommand.cpp,reputes.cpp,object/area.cpp}; K1 module data (tar_m02aa, tar_m02ad, tar_m02af, tar_m03ab GIT door lists; placeables.2da)
commits: -
validation: Pending
---

# [HOUSE-2] Rent or Buy Your Own Apartment Behind the City's Locked Doors, Then Furnish It

Housing requirement — apartments behind locked city doors can be rented or purchased and furnished.

## Problem

The cities are lined with apartment doors that never open. In the Upper City's South Apartments (`tar_m02aa`), four `ptar_lockde` doors lead nowhere, and the hideout door (`tar02_aprtdoor`) leads to `tar_m02af`, which the Persistent Galaxy keeps sealed. Players have nowhere of their own: no place to keep their crafting station, rest, or show off a raid trophy.

HOUSE-1 (#63) set out the idea, but it is built on `!house` chat commands, which DIEGETIC-1 retired and players should never need. It names the wrong module, and it has been marked Blocked on a placeable phase filter that, read closely, mostly already exists. This spec replaces HOUSE-1's player-facing design with doors and a terminal, and it carries over HOUSE-1's sound parts.

## Reconciliation

Already built and reused:

- **Phases.**
  - `Reputes::setPhase(id, phase)` stores a phase for any object id.
  - Replication already skips every entity whose `phaseOf(id)` differs from the client's phase (`coopsession.cpp`, the per-client entity loop), placeables included.
  - `validateCoopCommand` refuses a command whose actor and target are in different phases (`coopcommand.cpp`).
  - Gemini's blocker on #63 ("placeables replicate globally regardless of phaseId") is true only because nothing gives a placeable a phase. Replication needs no change, just an op that sets one.
- **Instanced arrival.** The Ebon Hawk flow in `mmo_transit.py` (`ebon_hawk_phase_id`, `expect_player_phase`, then `_travel_to_zone`) puts a traveller into their own phase of a shared zone. Homes copy it.
- **Clicks on world objects.**
  - `coopsandbox interact_register <obj_id> <role>` accepts any live object, doors included.
  - Guest clicks arrive through `interact_poll` and are routed by role in `mmo_chat/interactions.py`.
  - The `module_transition` event already handles exit doors.
- **Menus and existing stations.**
  - `open_bank_menu` (vault: `bank_credits`, `bank_items`, `MAX_BANK_SLOTS = 40`).
  - `crafting/world.py` `craft_bench` with `open_workbench_menu`.
  - The job-board and vendor menus share one menu style.
- **Leases.** MARKET-2's lease pattern in `mmo_vendors.py`: a weekly lease (`BAZAAR_STALL_LEASE_SEC`), a 48-hour grace (`STALL_GRACE_SEC`), debit-before-grant under the players lock, and stock returned to the owner when a lease ends.
- **Trophies.** RAID-2 trophies are already stored as names on the player record (`prec['raid_trophies']`, `mmo_raids._record_trophy_and_title`).
- **Named placeables.** A placeable tagged `mmo_*` shows its name to clients (`coopreplication.cpp`), so a trophy plinth can carry the trophy's name.

Checked in the K1 game data (module GIT door lists and area names):

| Module | Area name | Doors that could become home doors |
|---|---|---|
| `tar_m02aa` (a zone today) | Taris - South Apartments | 4 × `ptar_lockde` (locked, no destination); `tar02_aprtdoor` → `tar_m02af` |
| `tar_m02ad` (not a zone) | Taris - North Apartments | 2 × `ptar_lockde` |
| `tar_m03ab` (not a zone) | Taris - Lower City Apartments | 1 × `ptar_lockde`, 4 × `ptar_aptddr` (no destination) |
| `tar_m02af` (not a zone) | Taris - Hideout | the interior: a two-room flat, the player's own flat at the start of K1; exit `tar02_aptdoor` → `tar_m02aa` |

Corrections to HOUSE-1:

- **Module.** `tar_m02af` is the Hideout, not "Taris Upper Apartments".
- **Phase range.** HOUSE-1's `phaseId >= 2_000_000` overlaps the solo-ship range (`1_000_000 + crc32 % 1e9`). Each zone engine keeps its own phases, so the overlap is harmless, but homes use `2_000_000_000 + serial` so the ranges never meet.
- **Collision.** HOUSE-1 missed that placeable walkmeshes block movement (`area.cpp` adds them to the scene graph). In one shared interior, furniture from someone else's home would be invisible but solid. See Design.

Missing today:

- An op that sets a phase on a placeable.
- A way to spawn furniture that blocks nobody.
- A home registry with rent and purchase.
- A home-door flow, the Home Terminal and its catalogue, a hook layout for `tar_m02af`, and the use handlers for furniture.

## Scope & Target Functions

- **New `kotor_player2/mmo_homes.py`:**
  - `HomeBlockSpec` (block id, street zone, door tags, interior zone, rent and price).
  - `HomeInteriorSpec` (zone, arrival point, hook table).
  - `FurnitureSpec` catalogue.
  - `HomeRegistry`: `<server_dir>/homes.json`, an atomic save (temp file, then replace), under the coordinator's players lock. It handles leases, purchases, the lapse reaper, keys, layouts, and `home_phase_id(serial) = 2_000_000_000 + serial`.
- **`kotor_player2/sandbox.py`:** `tar_m02af` becomes a `SandboxZoneSpec` of a new kind, `home`. It is never listed in travel menus, terminals or the Ebon Hawk; the only way in is a home door.
- **`kotor_player2/world_director/hubs.py`:** when a street zone with a home block starts, find its home doors by tag (`dumpstate`) and register each one with `interact_register <id> home_door_<block>`. The doors stay locked; the click is what matters.
- **`kotor_player2/mmo_chat/interactions.py`:**
  - New roles: `home_door_<block>`, `home_term`, `home_f_<serial>_<hook>`.
  - In a home zone, the exit door's `module_transition` returns the player to the door they came in by.
- **`kotor_player2/mmo_transit.py`:** `enter_home(player, home)` follows the Ebon Hawk boarding flow (expect the phase, then travel).
- **`kotor_player2/mmo_comlink.py`:** the door menu (Rent / Buy / Visit) and the Home Terminal menus (Catalogue, Furnish, Access, Lease), in the existing menu style.
- **`kotor_player2/mmo_economy.py`:** the vault cap becomes `MAX_BANK_SLOTS + home_storage_bonus(player)`.
- **`kotor_player2/area_card.py`:** names for the home roles, so a companion's area card says what is in the room (a world cue, with no new companion code).
- **Engine (opt-in ops in `coopfree.cpp`; nothing calls them unless homes run):**
  - `object_phase <obj_id> <phase_id>` sets `Reputes::setPhase` on a spawned non-creature object. `0` clears it, and destroying the object clears it too.
  - `placeable_collision <obj_id> <0|1>` takes a spawned placeable's walkmesh out of the area's collision and puts it back.
  - In `coopsession.cpp`, the interaction capture's fallback for registered objects also refuses a target in another phase. Today that fallback skips the phase check `validateCoopCommand` applies.
- **Cluster:** if the zone cluster needs an entry before `tar_m02af` can run as a zone, that file is Antigravity's (`sandbox_cluster.py`, contract #155). Claude asks there rather than editing it.

## Design & Contracts

### The doors

Every home door in a block leads into the same apartment layout. The block is the property, and any of its doors works as the front door. A player who clicks one sees, from the building:

- **No home in this block:** "Vacant apartment, Upper City South."
  - **Rent** costs a weekly sum, with the first week paid now.
  - **Buy** costs a one-time price.
  - The menu shows both prices and the player's wallet and bank.
- **Has a home here:** they go straight in.
- **May visit someone's home here:** a short list, "Your apartment" first and then the homes open to them. Picking one takes them into that home's phase.

The hideout door (`tar02_aprtdoor`) becomes a home door too. Nothing in the Persistent Galaxy uses `tar_m02af` today.

Inside, the flat's own exit door (`tar02_aptdoor`) takes the player back out to the outside of the door they used. Someone who logs out inside a home comes back outside its door (the reconnect path in #259 already sends players to the street).

### Rent or buy

Starting prices (tunable constants, **open question**):

| Block | Weekly rent | Buy |
|---|---|---|
| Upper City South (`tar_m02aa`) | 400 cr | 10,000 cr |
| Lower City (`tar_m03ab`, once it is a zone) | 150 cr | 4,000 cr |

- **Rent** is drawn from the player's bank each week while auto-pay is on (the default). If the bank cannot cover it, a 48-hour grace period starts: the door still works and the terminal warns. After the grace period:
  - the lease ends and the door offers a new one;
  - the furniture and layout stay saved indefinitely and come back on the next lease or purchase;
  - trophies were never at risk.
- **Buy** has no upkeep. Buying while renting ends the lease and refunds the unpaid days pro rata. Selling a bought home back to the building returns 50% of the price, and the furniture goes back into storage for a later home.
- **Limits:** one home per block per player, and at most three homes in all (one per block as blocks are added).
- **Paying:** credits are debited before the home is granted, as in MARKET-2. A failed save refunds the debit, and the player is told.

### One interior, many homes

`tar_m02af` runs as one zone. Each home is a phase in it: `2_000_000_000 + serial`, with the serial assigned at first rent or purchase and kept forever.

- **Furniture visibility.** A home's furniture is spawned when the first person enters its phase and removed when the last one leaves. Each piece is tagged with the home's phase (`object_phase`), so only people in that home see it or can click it.
- **Collision.** Home furniture is spawned with collision off (`placeable_collision 0`), so a piece in one home can never block a player in another. Hooks sit against walls, so nobody needs to walk through their own furniture.
  - **Open question:** the other choice is collision that counts only within the same phase. That is a deeper engine change to the collision path; it can follow if walk-through furniture feels wrong.
- **The Home Terminal** (`InfoTerminal`, placeables.2da row 53) stands by the entrance with no phase. It acts for the home of whoever uses it.

### Furnishing

- **Buying.** Furniture is bought from the Home Terminal's catalogue, the building's furnishing service. A bought piece is delivered to the home's storage at once. Furniture belongs to the home owner as an item in the home record, never an inventory item, so it cannot be dropped, traded or duplicated.
- **Placing.**
  - The flat has a fixed set of placement spots ("hooks"), surveyed once in a hidden game. The target is 12: 6 large floor spots, 4 small and 2 display.
  - Each hook is on the walkmesh, at least 1.6 m from the next hook and 2.4 m from any door (the same margins `area.cpp` uses for safe points).
  - Furnish → pick a piece you own → pick a free hook that fits its size → it appears. Pieces can be rotated in 90° steps or put back in storage.
  - At most 12 pieces are placed, one per hook, plus the terminal, with one placement every 2 seconds.

Catalogue v1, all rows checked in K1's `placeables.2da` (prices tunable, **open question**):

| Use | Piece (row) | Price | What it does |
|---|---|---|---|
| Storage | Footlocker (39), Large locker (67) | 900 / 1,200 | Opens your own vault. Each placed storage piece adds 10 vault slots for the owner, at most +20, while the home is active. |
| Workbench | Repair table (168) | 2,500 | Opens the crafting bench (`craft_bench`) |
| Rest | Military cot (5), Double bed (6) | 300 / 1,200 | A long rest: full health and Force, and (once COND-1's exhaustion lands) one exhaustion level removed. Once every 10 min per person. |
| Medbay | Kolto tank (63) | 4,000 | Full heal, and clears Slowed, Shocked and poison. Once every 10 min per person. |
| Trophy | Trophy plinth (model per trophy, e.g. Rakatan holo 133 for holocrons) | free | Shows one of your RAID-2 trophies by name. Displaying never uses up a trophy, and putting it away returns it. |
| Display | Chairs (19, 20), benches (7, 192), desks (27, 28), plants (75, 76), holo-art (48, 49), statues (106, 107, 210), Rakatan statue (84), swoop bikes (110, 111), Sith flag (177), battle screen (155), crate (25), Manaan table (170) | 50–3,000 | Decoration |

If the home stops being active (lease lapsed), the vault's extra slots stop counting. Items above the cap stay where they are, and the owner can only take items out until under the cap.

Later: playing pazaak with a visitor at a card table (once a pazaak game exists), and a holo-projector that plays galaxy news.

### Visitors

On the Home Terminal's Access page the owner picks one mode:

- **Private:** only you.
- **Party** (the default): your current party.
- **Keys:** players you give a key to, at most 10. You key a player standing near you or in your party, and you can take a key back at any time.
- **Open house:** anyone.

What visitors can do:

- They see and use what is placed. The bed, the kolto tank and the workbench work for them as their own (their own crafting). A storage piece opens *their own* vault, without the owner's extra slots.
- They cannot buy, place or remove anything, or change access.

If the owner revokes access while someone is visiting, that visitor stays until they leave but cannot come back in.

### The companion

The area card lists the room's pieces by name ("double bed, workbench, Malak Mask Pedestal"). A Player2 companion therefore sees the home the way the player does, and can bring it up in conversation unprompted. The companion has no home-specific code: the room is a world cue like any other.

## Acceptance Criteria

- Clicking a locked apartment door in the Upper City South Apartments offers Rent and Buy. Paying takes the player into `tar_m02af` in their own phase.
- Two owners in the same interior at the same time each see only their own furniture. Neither is blocked by the other's.
- An owner can:
  - buy pieces from the terminal's catalogue;
  - place them on hooks, rotate them and store them;
  - use the locker (vault), the workbench, the bed and the kolto tank;
  - show a RAID-2 trophy by name.
- Access works as set. A keyed or party visitor who enters through any home door of the block sees the same layout. A stranger is refused at a private home.
- Leaving by the flat's exit door puts the player outside the door they entered by.
- After a server restart, every home, lease clock, layout and key is still there.
- A lapsed lease (after the grace period) closes the door to the tenant and keeps the layout. Renting again restores it exactly.

## Negative & Edge-Case Checks

- **Money:**
  - Rent or purchase with too few credits is refused with the shortfall shown.
  - Two clicks at once (a 10-thread race) produce exactly one home and one debit.
  - A save failure refunds the debit.
- **Spoofed clicks:**
  - A click on furniture from another phase is refused by the engine (the fallback phase check) and again by the host, which checks the clicker's home against the piece's home.
  - A click on the terminal acts only on the home the clicker is in.
- **Placement:** an unlisted placeable row, a hook index out of range, a hook that is taken or the wrong size, and rapid placing are all refused on the server.
- **Trophies:** a trophy the player has not earned cannot be displayed. Displaying, storing and selling a home never removes a trophy from `raid_trophies`.
- **Ending a home:** selling a home or letting a lease lapse loses no furniture. It all goes back to the owner's storage.
- **Story scenes:** entering `tar_m02af` as a home never starts K1's opening scene (Carth's wake-up talk) or any other story script in the module.
- **Defaults kept:**
  - With homes switched off, no door is registered, no op is called, and the friend-seat and smoke checks are unchanged.
  - The new engine ops and the fallback phase check affect only objects that carry a phase.

## Validation

- **Unit tests,** `tests/test_mmo_homes.py`:
  - rent, buy, lapse, grace, renew and sell;
  - the pro-rata refund;
  - per-block and total caps;
  - the 10-thread purchase race;
  - the debit refund on a failed save;
  - access modes and key revocation;
  - hook bounds and sizes;
  - that trophies are never consumed;
  - the vault-slot bonus;
  - `homes.json` round-trip across a restart.
- **GTests** for `object_phase` (replication skips the object for a client in another phase; `validateCoopCommand` refuses a cross-phase use) and `placeable_collision` (a creature moves through a piece with collision off and stops against it with collision on).
- **Hidden-game check,** `tools/house2_apartments_hidden_check.py`. Two players, A and B:
  1. A rents through a `ptar_lockde` door and lands in their phase of `tar_m02af`.
  2. A places a bed and a trophy plinth.
  3. B rents too: B sees none of A's pieces and can walk across A's bed hook.
  4. A keys B, and B visits A's home and sees both pieces.
  5. A leaves and arrives outside the door they used.
  6. The host restarts, and A's layout is back.
  - Frames are captured and checked at each step.
- **Player2 evidence:** A's companion, in A's home with Player2 answering, names something on display (the area card carries it).
- **Friend checks** after the engine change: friend-seat, smoke free and smoke story.

## Slices

1. **Groundwork.**
   - The two engine ops and the fallback phase check, with GTests.
   - A hidden survey of `tar_m02af`: hooks, the arrival point, and whether any story script runs.
   - A hidden check that a guest's click on a registered locked door arrives as an interaction.
2. **Doors and leases.**
   - Rent and buy at the Upper City South doors, `homes.json`, entering your own phase, and leaving to the right door.
3. **Furnishing.**
   - The terminal, the catalogue, and placing, rotating and storing.
   - Storage, workbench, bed and kolto tank.
   - Trophy plinths and the vault-slot bonus.
4. **Visitors.** Party, keys and open house.
5. **More blocks.**
   - The Lower City block once `tar_m03ab` is a zone, and the North Apartments if `tar_m02ad` becomes one.
   - K2's Citadel Station Residential 082 East (`203tel`, doors `Apartment`, `d_apartmentc1`) and Nar Shaddaa, when the K2 port resumes.
   - SHIP-3 (#211) reuses the same hook table and catalogue code for ship decks.

## Open decisions

1. **Prices:** rent 400 cr a week or buy for 10,000 cr in the Upper City; furniture 50–4,000 cr.
2. **Collision:** walk-through furniture (proposed) or collision within your own home only (a larger engine change).
3. **Vault bonus:** +10 vault slots per storage piece, at most +20, while the home is active.
4. **Placement:** fixed hooks only, or also a later "place it where I stand" mode with the same walkmesh and door margins.
5. **HOUSE-1:** close #63 as replaced by this spec.
