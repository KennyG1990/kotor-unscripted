---
id: EVENT-2
title: Recurring Krayt Dragon Raid (a Fought, Multi-Phase Level-50 World Raid in the Dune Sea, with an Optional Mid-Game Adult Krayt)
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: In Progress
labels: enhancement, world, raid, combat, multiplayer, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/{mmo_krayt.py,mmo_director.py,mmo_events.py,mmo_raids.py,mmo_crafting.py,mmo_economy.py,flashpoint.py,sandbox_cluster.py,sandbox_server.py,factions.py}; kotor-coop/engine/src/libs/game/coopfree.cpp; kotor-coop/docs/research/2026-12-10-krayt-raid-references.md; SW5e (sw5e.com), Monster Manual: Krayt Dragon, Adult, Greater and Juvenile (mechanics and numbers, no text copied)
commits: db301e8 (#209), 498e787 (engine commands), c89bf21 (hunt machinery and loot)
validation: Partial (Phase 1 engine work and hunt machinery, 2026-12-10; live hunt pending)
---

# [EVENT-2] Recurring Krayt Dragon Raid

## Problem

Planned (2026-12-10): a recurring krayt dragon fight that is a serious server event, far stronger than Darth Malak. Requirements:

- **Players fight it.** In KotOR's own story the krayt is killed with a trap and explosives, and never fought. Here the group beats it in a straight fight.
- **Phases**, the way the project's other raids follow World of Warcraft's multi-phase fights. Whether it should be a stat check or a mechanics fight is covered by the proposals below.
- **Built for level-50 groups.** SW5e's numbers may be used, but they are not required. The boss must scale for a multi-person raid at level 50. A mid-game version is offered as an option.
- **Design every part:** the boss's stats, phases, attacks and effects, who it is for, and loot that is worth having at that level, never filler gear.

Today's krayt is an ordinary world boss:

- `BOSS_BY_ZONE['tat_m18aa']`, "Elder Krayt Matriarch": template `g_kraytdragon01`, wraid adds, 2,000 XP.
- It uses the shared 4-phase world-boss code and respawns every 600 s.
- Its HP is 2,400 for a solo player at level 20.
- Its Force Ward phase calls a droid and a trooper as guards.

`tune_npc` also clamps every creature to 30,000 HP (#208).

## Reconciliation

Reused, not rebuilt:

- **World-boss slot** (`BOSS_BY_ZONE`, `_spawn_world_boss`, the tick in `_update_combat_and_spawns`): spawn, the player-count HP surge, phase announcements, party synergy XP.
- **EVENT-1** (`GalaxyEventManager`): the cross-shard `[EVENT ALERT]` countdown, RCON start, the participant record (damage, healing or soaking in the radius), the shared cache with its claim window and duplicate refusal, timeout cleanup, and the `active_event` lock.
- **RAID-3**: the legendary-action cadence (3 points per 9 s cycle), `push`, and the krayt action table, whose numbers EVENT-2 owns.
- **Raid telegraphs**: `RaidTelegraphEngine`, `aoe_resolve` (circle, cone, ring, soak; damage, heal, stun).
- **COND-1**: Frightened, Poisoned (`PoisonEffect`), Knockdown for prone, and crowd-control diminishing returns on bosses.
- **COMBAT-1's taunt**, so tanks have a real job. **REVIVE-1**, so downed players can be picked up mid-fight.
- **RAID-2's reward model.** Raids drop BoP catalysts, tradeable schematics, salvage cores and trophies, never finished best-in-slot items. The krayt pays through its own `award_krayt_hunt_rewards`, because `RAID_REWARD_TABLES` has no level gate or pity counter. Its catalysts join `RAID_CATALYSTS` and `BOP_CATALYST_IDS`, and its schematics join `VARIANT_SCHEMATICS` (and so `RAID_SCHEMATIC_IDS`) with `pool: 'krayt'`, which keeps them out of crafting discovery and the other bosses' drops. Top gear stays crafted: quality 850 or more is Masterwork, and properties stay within `ALLOWLISTED_PROP_LIMITS`.
- **Existing rewards:** the Krayt Skull trophy (RAID-2, HOUSE-1), BOUNTY-1 elite progress and titles, and reputation with the `sand_people` (Tuskens) and `hunters_lodge` factions (FACTION-3's apex-hunt krayt culling).

Changed:

- In the Dune Sea, the hunt schedule replaces the 600 s respawn. Other zones keep it.
- Ward guards become a per-boss field. The krayt has no Force Ward at all (below). No phase needs explosives, and no grenade does anything special to the krayt.
- RAID-3's Sand Swimmer costs 2 points (SW5e), not 3.

New:

- The hunt schedule.
- Hide layers, an HP pool past the cap.
- The `min_one_hp` op and an `ab_bonus` `tune_npc` argument.
- A `submerge` mechanic built from existing ops.
- The krayt's phases, abilities and reward table.

## Phase 0 findings (2026-12-10, hidden 2-client game, scripted test clients)

Runs: `local/player2-engine-runs/*-krayt-probe` (four runs; frames looked at).

- **Verified:**
  - `g_kraytdragon01` exists in KotOR I's `chitin.key`: "Krayt Dragon", level 20, 750 HP base, defense 32, one creature slashing weapon (`g_w_crslash006`).
  - `coopsandbox spawn` places it in `tat_m18aa`, and `tune_npc ... raid_boss` takes it to 15,220 HP and defense 39.
  - It renders. In the frames it towers over the characters.
  - It plays idle and walk animations and paths across the Dune Sea walkmesh: 38-76 m in 60 s, ending beside the players.
  - `coopsandbox damage` lowers its HP normally.
- **Not yet verified:** a fight. The krayt never started a combat round, with or without the raid-boss AI, and a control wraid did not either.
- **Cause found: engine bug #209.** An attack starts only when the attacker's centre is within 2 m of the target's centre, but collision keeps bodies apart by both personal spaces (`appearance.2da` `creperspace`).
  - The krayt's personal space is 9.5 m, so it stops about 10 m away, which is where it stopped in the probe. It never swings, and players can never reach it in melee.
  - Rancors (3.06 m) and wraids (1.6 m) miss the same way.
  - All three templates carry KotOR's standard AI scripts, so a missing script is ruled out.
  - Fixing #209 is the first job of Phase 1. Then re-run the probe to record one krayt-versus-player exchange: its natural attacks, its reach against the players' reach, and its animations.
- **Other templates found:** the story krayt is `tat18_kraytdrag` (inside `tat_m18ac`). The Krayt Dragon Pearl item is `tat18_dragonprl` (in `chitin.key`).

## Phase 1 progress (2026-12-10)

- **#209 fixed** (`attack.cpp`): melee closes to the larger of the weapon's reach and the two bodies touching (both personal spaces plus 0.5 m). Human-size fights are unchanged. C++ tests cover a rancor, a krayt and a human.
- **First check passed** (hidden 2-client Dune Sea game, scripted test clients, frames looked at): the krayt walked to the players and hit them 24 times in 60 s, and both players hit it. A guest's attack must go through `coopattack <host object id>`: clicking acts on the guest's own copy of the krayt.
- **Engine commands added** (`coopfree.cpp`, `creature.h/.cpp`), each doing nothing unless called:
  - `coopsandbox min_one_hp <obj_id> 0|1`;
  - `tune_npc ... [ab_bonus|-] [ac_bonus|-]` (0-20 each);
  - `aoe_resolve` effects joined with `+`: `damage`, `heal`, `stun`, `venom:<stacks>[:<dc>]`, `push:<m>`, `knockdown[:<s>]`, `fear:<dc>[:<s>]`. RAID-3's `push <inner> <metres>` form now pushes too.
- **Hunt machinery** in a new module, `kotor_player2/mmo_krayt.py` (not `mmo_events.py`): schedule and alerts, hide layers, late joiners, P1's Bite, Tail Sweep, Saliva and Frightful Presence, P3's Frenzy, faster timers and wraid swarm, the leash, escape, shutdown clean-up and the boss HUD. P2 still uses P1's kit until Phase 2.
- **Loot** (`mmo_raids.award_krayt_hunt_rewards`): the level-45 gate, the 40/30/30 catalysts, the Pearl pity counter, the krayt schematic pool, credits, reputation, BOUNTY-1 progress, the trophy and the title.
- **Config** (`sandbox_server.py`): `krayt_hunt_interval_sec` (14,400; 0 pauses hunts), `krayt_hunt_window_sec` (1,800), `krayt_damage_multiplier` (1.0) and `krayt_fear_dc` (35).
- **Still open in Phase 1:**
  - the RCON verb `krayt start|status|stop` and the galaxy-wide schedule hook live in `sandbox_cluster.py`, Antigravity's file. Asked on #155;
  - a live hidden-game hunt with Player2 test clients, start to kill and the escape, which also measures real damage to set the shares;
  - the world cues (below): Tatooine's tremors and NPC talk about the coming hunt.

## Proposals

**Decided 2026-12-10: the recommended answers, 1a plus 1b, with fight B.** The options are kept below for the record.

### 1. Who is it for?

| | Option | What it means | Verdict |
|---|---|---|---|
| a | **Level-50 raid** | Fixed level 50. Built for 8 players, tuned for 4-12, open to anyone in the Dune Sea up to 32. Loot is endgame materials, and players under 45 get no gear materials. | **Recommended**: matches the goal |
| b | a, plus a **mid-game Adult Krayt** | A separate, smaller world boss in the Dune Sea between hunts: level 25, a single phase, SW5e's Adult Krayt numbers used as they are (they fit KotOR at levels 20-25), and mid-tier loot. It teaches the big fight's moves. | **Recommended add-on** |
| c | One krayt that scales to any level | It matches whoever shows up. | Not recommended: a mixed group breaks it. Scaled to the top player, the low players are one-shot; scaled to the average, the top players faceroll it |

### 2. What kind of fight?

| | Option | Shape | Build cost | Verdict |
|---|---|---|---|---|
| A | **"The Wall"**, a stat check (Patchwerk-style) | One long phase: tank-busting bites with stacks that force a tank swap, ramping raid-wide poison for the healers, a hard enrage. Gear and execution, little movement. | Small | Good, but one-note for a recurring event |
| B | **"Sand Swimmer"**, three phases (Ouro and Onyxia style) | P1 surface brawl (tank and healer check), P2 it dives and hunts the raid from under the sand, P3 frenzy and soft enrage. | Medium | **Recommended.** It is a stat check and a mechanics fight in one |
| C | **"The Great Hunt"**, a siege (Monster Hunter style) | Track it across the Dune Sea, break its tail, claws and head in skirmishes, then finish it in its lair canyon (`tat_m18ac`). Each broken part removes an attack and adds loot. | Large: a cross-module chase and part tracking | Best spectacle, highest risk. A later upgrade to B |

## Design & Contracts

Picks (2026-12-10): 1a with 1b, and fight 2B.

### Who comes, and how strong

- **Group:** 8 players at level 50 (two GROUP-1 squads): 1-2 tanks (COMBAT-1 taunt), 2 healers (Force Heal, medpacs, FORCE-2 powers) and 4-5 damage dealers.
- **Scaling:** tuned for 4-12. Anyone in the Dune Sea may join up to 32; each extra player adds HP and adds, never extra damage per hit.
- **Gear:** players crafting toward Masterwork; the krayt's materials are what finish that gear.
- **Level gate:** anyone can fight, so it stays an open-world event. Gear materials go only to level 45 and up (the existing `enforce_raid_level_gate` rule), so nobody farms them by being carried.

### Stats (level 50)

SW5e's Greater Krayt (CR 23) gives the shape. The numbers are the project's raid scale, because SW5e stops at level 20.

- **Level:** 50 (the engine's cap). The name tag reads "Elder Krayt Matriarch (Raid Boss)".
- **HP:** 22,500 per engaged player, held as hide layers of 30,000 (below):

  | Players | HP | Layers |
  |---|---|---|
  | 4 | 90,000 | 3 |
  | 8 | 180,000 | 6 |
  | 12 | 270,000 | 9 |
  | 32 | 720,000 | 24 |

  For comparison, Star Forge Malak at level 50 really has 30,000 HP (#208).
- **Kill time:** 12-15 minutes for 8 well-geared players. Tune it by changing HP per player, never damage.
- **Defence:**
  - AC is the level-matched raid-boss AC + 3, and attack is level-matched + 6 (SW5e's margins over its CR, through `ac_bonus` and `ab_bonus`).
  - Fortitude and Will are high and Reflex is low, as in SW5e (Con +16, Dex +7), so powers against Reflex are the way in.
  - Immune to poison (SW5e's Adult Krayt). COND-1's diminishing returns apply. No Legendary Resistance (SW5e lists none).
- **Damage scale:** set as shares of a level-50 character's HP, because KotOR HP at 50 runs from about 350 (Scoundrel) to 700-800 (a Guardian or Soldier with the Toughness feats). Phase 1 measures the real figures and sets `dmg_mult` (up to 5.0) to match. The shares below are starting values.

### Abilities

| Ability | Source | Effect (starting values) | Counter |
|---|---|---|---|
| Bite | SW5e | Tank-only, 18% of max HP, plus 1 Krayt Venom stack | Taunt. Swap tanks at 3 stacks, or cleanse |
| Krayt Venom | SW5e's toxin | Poison: 1% max HP per 3 s per stack, 30 s, up to 5 stacks | Cure, antidote kits, poison immunity |
| Claw x2 | SW5e | 7% each, on the tank | Armour, healing |
| Tail Sweep | Onyxia's tail | Rear 120° cone, 8 m: 25% and a 6 m push. Every 15 s | Never stand behind it |
| Poisonous Saliva | SW5e (Recharge 5-6) | Turns to a random non-tank and telegraphs a 27 m, 53° cone (3.2 s windup): 60% plus 3 Venom stacks | Step out sideways |
| Frightful Presence | SW5e | On the pull and at each phase change: a 36 m Will save against the DC (COMBAT-2), or Frightened for 30 s. Saving once makes a player immune for that hunt | Save, or stay out of range on the pull |
| Tail Attack (1), Swat Away (2), Detect (1) | SW5e, RAID-3 | Legendary actions between rounds: 3 m circle, 6 m cone with 4.5 m push, stealth reveal in 36 m | Watch the telegraphs |
| Sand Swimmer (2) | SW5e | A 4.5 m ring around it: 20% and knockdown; then it dives (P2) | Step out of the ring |

### Phases

**P1, "Surface" (100-65%).** A brawl that checks tanks and healers. Bite, Claw, Venom, Tail Sweep, Saliva and the legendary actions. Frightful Presence on the pull.

**P2, "Sand Swimmer" (65-30%).** Every 50 s it uses Sand Swimmer and goes under for 15 s, untargetable:

- **Sand mounds** (from Ouro): one 4 m telegraphed circle per 4 players. Each follows a random player at 1.5 m/s and erupts if it catches them: 35% and knockdown. Kite them apart.
- **Wraid pack:** one wraid per 2 players erupts with the dive (the existing `add_tpl`).
- **Emergence:** a 6 m telegraphed circle where it surfaces: 50% and knockdown.
- **Exposed** for 8 s after surfacing: it takes +50% damage. This is the window where the raid hits hardest.

Between dives, P1's kit continues.

**P3, "Death Throes" (below 30%).**

- It stops diving.
- **Frenzy:** +10% damage every 30 s (soft enrage).
- Saliva recharges on a 4-6, and Tail Sweep comes every 10 s.
- At 15% a final wraid swarm erupts (Ouro's berserk adds).
- **Hard enrage:** when the hunt window ends it escapes under the sand. There are no rewards.

**Wipes.** A wipe does not reset the hunt. Players respawn and run back, and the krayt keeps its damage until the window ends. If no engaged player is within 60 m for 60 s, it dives back to its anchor and only the current layer refills.

**Optional extras from the references** (`docs/research/2026-12-10-krayt-raid-references.md`, section 7). Any of them may be added to B:

- **Swallow Whole** (SWGoH): it swallows a non-tank player and gains Defiance stacks. Stuns, fears and Force powers from the group strip the stacks. Clearing them spits the player out; if its next Saliva lands first, the swallowed player is downed. This makes crowd control a raid tool against a boss that otherwise shrugs it off.
- **Melee leash** (Ouro): if nobody is in melee for 6 s, it dives early or spits at the back line, so nobody can kite it from range.
- **Bait the charge** (Icehowl, Diablos): it marks a player and charges the mark. If it hits one of the Dune Sea's rock outcrops it is stunned and Exposed for 6 s. If it hits the player, they are downed and it gains a Frenzy stack.
- **Off-tank soak** (Patchwerk): a heavy bite on the second player on its threat list, so a second tank must stand in and take it.

None of them use explosives.

### Mid-game Adult Krayt (1b)

- Between hunts it is the Dune Sea's world boss, at level 25. It respawns every hour, and is removed when a hunt opens.
- It uses SW5e's Adult Krayt as it is: AC 19, +12 to hit, bite 2d10+7 plus 2d6 poison, claw 2d6+7, Tail Stinger 2d8+7 (Con save DC by COMBAT-2), Venom Spray (60 ft, 18 m cone, 16d6) and Swat Away. Its HP comes from today's world-boss formula at level 25, for 1-4 players.
- One phase, plus a single Sand Swimmer dive at 50%. It previews the raid.
- Loot: today's world-boss table (`WORLD_BOSS_NON_BIS_LOOT_*`, a T2 core, crystal lots, a schematic, the Krayt Skull).

### Loot (the level-50 raid)

Personal loot: each eligible participant gets their own, with no rolls and nothing to fight over.

- **Everyone (level 45+), every kill:**
  - 1 Star Forge Salvage Core (T3, minimum quality 840);
  - 2 crystal material lots (the existing Tatooine survey roll);
  - 10,000 credits;
  - +75 Tusken and +75 Hunters Lodge reputation;
  - BOUNTY-1 elite progress.
- **One krayt catalyst (BoP), weighted:**

  | Catalyst | Weight | Quality bonus | Families |
  |---|---|---|---|
  | Krayt Dragon Pearl | 40% | +90, the highest in the game | lightsaber, shortsaber |
  | Elder Krayt Scale | 30% | +85 | armor, robe |
  | Krayt Venom Sac | 30% | +85 | vibroblade, blaster, pistol |

  - The Pearl is the signature drop. In Star Wars Galaxies the krayt pearl was the best lightsaber crystal, and the vanilla Pearl item already exists.
  - The Venom Sac adds a poison-on-hit property once CRAFT-8's affixes exist.
  - Bad-luck protection: after 3 kills without a Pearl, the next catalyst is a Pearl.
- **One tradeable schematic scroll** from a new krayt pool, all with `bonus_q` 40 (one above the current 35, as the hardest boss): Krayt-Pearl Saber Emitter (lightsaber), Elder Krayt Scale Plate (armor), Krayt Bone Vibroblade (vibroblade) and Dune Hunter's Robe (robe).
- **First kill per character:** the Krayt Skull trophy (HOUSE-1) and the title "Krayt Slayer".
- **Under level 45:** credits, reputation, the trophy and the title. No cores, catalysts or schematics.

**What it makes.** A T3 core (840) with a Pearl (+90) reaches Masterwork (850+) without a perfect craft. That is the top tier, with properties at the allowlisted caps (for example attack +5, enhancement +5). If the game later gets level-banded item tiers, this table sits in the top band.

### Hunt schedule and machinery

- **Schedule:**
  - A hunt opens every `krayt_hunt_interval_sec` (default 14,400 s), plus or minus 20%.
  - Galaxy-wide alerts go out at 15, 5 and 1 minutes before, and Tatooine shows tremors.
  - The krayt surfaces at the boss anchor when the window opens and a player is in the Dune Sea.
  - The window lasts `krayt_hunt_window_sec` (1,800 s). Only one hunt runs at a time.
  - If nobody enters the Dune Sea before the window closes, the hunt is skipped. RCON `krayt start|status|stop` is for server admins only.
- **World cues, not commands (2026-12-10):** players learn about the hunt from the world, never from a chat command.
  The cues: tremors across Tatooine as the window nears, NPCs in Anchorhead and the Sand People camps talking about the krayt stirring,
  the krayt's roar as it erupts, and the boss health bar when a player is near it. A first-draft `!krayt` status command was removed.
- **Hide layers:**
  - While layers remain, `min_one_hp` is on. At 1 HP the host refills the krayt with `sethp` and starts the next layer. The last layer can die normally.
  - The layer count is fixed when the krayt surfaces. A late joiner raises it only while the first layer is up.
  - The boss HUD shows the current layer's HP and the layer count.
- **Submerge (P2):** the host removes the krayt (`remove_object`) and re-spawns the same template at the emergence point. It re-applies tuning, current layer HP, and `min_one_hp`. Clients see existing spawn and remove messages only.

## Scope & Target Functions

- **Phase 1 (machinery, P1 and P3):**
  - First: fix #209 (melee reach for large creatures), then the engagement check from the Phase 0 findings.
  - `mmo_krayt.py` (new): `KraytHuntManager`, on EVENT-1's pattern (participants, broadcasts, clean-up).
  - `sandbox_server.py`: config and RCON.
  - `mmo_director.py`: `hunt_managed` for `tat_m18aa`, hide layers, the krayt's ability timers through `RaidTelegraphEngine`, Frightful Presence, Frenzy, and per-boss ward guards.
  - `mmo_raids.py` and `mmo_crafting.py`: the `krayt_hunt` reward table, catalysts, schematics, the pity counter, and the level-45 gate.
  - `coopfree.cpp`:
    - `coopsandbox min_one_hp <obj_id> 0|1`;
    - `tune_npc` `[ab_bonus|-]`, plus DROID-1's `[ac_bonus|-]` if DROID-1 has not added it (whichever spec lands first adds it);
    - an `aoe_resolve` effect `venom <stacks>` that applies `PoisonEffect` stacks. Each does nothing unless called.
  - The galaxy-wide schedule needs a small hook in `sandbox_cluster.py`, which is Antigravity's (#155). Ask there first.
- **Phase 2 (P2 and the legendary actions):** submerge, sand mounds, emergence and Exposed. Legendary actions on RAID-3's cadence once RAID-3 is built.
- **Phase 3 (1b):** the Adult Krayt world boss.

## Acceptance Criteria

- Phase 1's first check: with #209 fixed, in a hidden 2-client game through the Persistent Galaxy path, the krayt attacks a player and a player hits it. Both are recorded with frames.
- An RCON-started hunt sends alerts at 15, 5 and 1 min. With 2 players, the krayt surfaces with 3 layers (90,000 HP for 4 is the floor) and refills between layers without dying.
- P1: Bite stacks Venom on the taunting tank only. Tail Sweep pushes players behind it 6 m along the walkmesh. A player who steps out of Saliva takes nothing.
- P2 (Phase 2): the krayt dives, mounds chase and erupt, it emerges at the telegraphed point, and Exposed raises damage taken for 8 s.
- P3: Frenzy stacks every 30 s. At the window's end an unkilled krayt escapes with no rewards.
- Rewards: each participant at level 45 or above gets a T3 core, one catalyst and one schematic. A level-30 participant gets none of those. The fourth kill without a Pearl gives a Pearl. Catalysts cannot be traded or sold.
- Other zones' world bosses are unchanged, and the Dune Sea no longer respawns every 600 s.

## Negative & Edge-Case Checks

- Two hunts never overlap, and `krayt start` during a hunt is refused.
- A shard restart mid-hunt ends it with no rewards and leaves no `min_one_hp` creature behind.
- The layer count never drops mid-fight.
- A re-spawn after a dive keeps the current layer's HP. A failed re-spawn ends the hunt cleanly, with no rewards and no orphans.
- `min_one_hp`, `ab_bonus` and `venom` on a missing or dead object are refused. With none of them called, engine behaviour is identical to today.
- Downed players are not hit again beyond what REVIVE-1 allows.
- Grenades and ordnance do ordinary damage to the krayt, and nothing about the fight requires them.

## Validation

- Done (2026-12-10, `validation/2026-12-10-event2-krayt-engine-and-hunt-machinery.json`):
  - the Phase 1 engagement record (hidden probe, 20 of 20 checks);
  - unit tests for the schedule, layers, timers, Frenzy, the rewards, the pity counter and the level gate (`tests/test_krayt_hunt.py`);
  - C++ tests for melee reach, `min_one_hp`, `ab_bonus`/`ac_bonus` and the area effects; the full C++ suite;
  - after the engine changes, `tools/smoke_reone.py` (free and story) and `tools/friend_seat_bot_check.py`, matching the previous build.
- Pending:
  - a live hidden-game hunt with Player2 test clients, start to kill, plus the escape path.
