---
id: RAID-3
title: Legendary-Action Cadence for Raid and World Bosses (Shared Point-Pool Scheduler, Legendary Resistance, Telegraphs for World Bosses)
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: In Progress
labels: enhancement, raid, combat, networking, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/{flashpoint.py,mmo_director.py,mmo_raids.py}; kotor-coop/engine/{src/libs/game/coopfree.cpp,src/libs/game/d20/tacticalabilities.cpp,src/libs/game/object/creature.cpp}; kotor-coop/docs/wiki/Raids-and-Telegraph-Mechanics.md; SW5e (sw5e.com), Monster Manual: legendary creatures (Krayt Dragon, Dark Lord Spirit), as inspiration
commits: -
validation: Phase 1 VERIFIED (see validation/2026-12-10-raid3-phase1-cadence-verification.json); Phase 2 C++ & mmo_director/mmo_raids wiring pending
---

# [RAID-3] Legendary-Action Cadence for Raid and World Bosses

> **Decided 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): in scope as drafted. Each open question and Open Decision below is settled as listed in #182's decision comment: the drafted or recommended option, or SW5e's rule as written where none was drafted.

## Problem

Each raid encounter manager in `flashpoint.py` schedules its own telegraphs with a hand-tuned `next_mech_at`:

- StarForge `_run_malak_telegraphs`: 8.5 s.
- Ravager: 8.0 s.
- TrayusCore: 7.5 s.
- RevanApex: 7.5 / 6.5 s.
- Holodeck `_tick_telegraphs` (`mmo_raids.py`): a flat 4.5 s.

Party size does not change how often a boss acts, so 4 players face the same pressure as 1 player. World bosses (`BOSS_BY_ZONE`, ticked in `_update_combat_and_spawns`, `mmo_director.py`) have phases, Force Ward and adds, but no telegraphs at all. SW5e's legendary actions (a 3-point pool spent between other creatures' turns) scale boss pressure with group size in a readable way.

## Reconciliation

Verdict PARTIAL (SW5E-23). Uses COND-1 (Shocked, diminishing returns). Already built and reused:

- `RaidTelegraphEngine.spawn / clear / tick` (`flashpoint.py`) with `aoe_resolve` (circle, cone, ring and soak shapes; damage, heal and stun effects).
- The `telegraph` op with its danger, void, soak and warn colours.
- World-boss phases at 75/50/25%, Force Ward at 80% damage reduction, HP scaling by player count (`_spawn_world_boss`).
- COMBAT-1's boss taunt diminishing (`isBossLike`).
- Force Repulse/Pull movement (`stepWalkmeshPath`, `closedDoorBlocksSegment` in `tacticalabilities.cpp`).

New: one shared scheduler replacing the per-manager timers, Legendary Resistance, `push` and `shocked` effects, and telegraphs for world bosses.

## Scope & Target Functions

- `flashpoint.py`: a new `LegendaryCadence` beside `RaidTelegraphEngine`, plus a `LegendaryAction` record (name, cost 1-3, shape, radius, arc, inner radius, effect kind, amount scale, minimum soak, push metres).
  - `LegendaryCadence.tick(now, engaged_players)` returns the action to start, or nothing.
  - Each manager's `_run_*_telegraphs` keeps its own action list and amounts but asks the cadence when to fire, instead of setting `next_mech_at` itself.
- `mmo_raids.py` `_tick_telegraphs`: holodeck projections use the same cadence.
- `mmo_director.py` `_update_combat_and_spawns`: world bosses get a `RaidTelegraphEngine` and `LegendaryCadence`, with a per-zone `WORLD_BOSS_LEGENDARY` action table and a default table for the rest.
- `coopfree.cpp`:
  - `aoe_resolve` gains two effect kinds:
    - `push <metres>`, which moves each hit guest away from the centre along the walkmesh using `stepWalkmeshPath` and the door check.
    - `shocked`, which applies COND-1's Shocked for 6 s.
  - `tune_npc` gains an optional trailing `[legendary_resist|-]` after DROID-1's `[ac_bonus|-]`.
- `creature.cpp`: a Legendary Resistance counter consulted when the creature fails a saving throw.

## Design & Contracts

- **Pool and costs** use SW5e's values: 3 points, and actions cost 1, 2 or 3.
- **Round conversion.** SW5e refills the pool at the start of the boss's turn and spends it only after another creature's turn.
  - One SW5e round becomes a 9 s legendary cycle (3 KotOR rounds), matching the existing 6.5-8.5 s mechanic spacing.
  - Opportunities per cycle = min(3, engaged players), spaced evenly (9 s, 4.5 s or 3 s apart).
  - Points refill to 3 at each cycle start.
  - A solo player sees at most one action per cycle; a full group sees up to three cheap ones or one big one. Total pressure per cycle stays capped by the pool.
- **Overlap rule.** A cost-2 or cost-3 action never starts while another cost-2 or cost-3 telegraph is still live (3.2 s windup, `dur_ms` default).
- **Saving throws.** Against telegraphed actions, SW5e saves become "leave the marked area before it resolves". SW5e's DCs are not used, and SW5e damage dice are replaced by each manager's existing level-scaled amounts (for example the lv50 420/520). Both are conversions: KotOR's HP and save scale differ.
- **Legendary Resistance.** SW5e grants 3 per day; here it is 3 per encounter attempt, reset on a wipe.
  - When the boss fails a save against a player's power or gadget, it succeeds instead and the counter drops.
  - The combat log says "<boss> resists (legendary, 2 left)".
  - It applies before COND-1's crowd-control diminishing returns (which generalise COMBAT-1's boss taunt curve). Those still shorten later durations.
- **Example tables.** SW5e names; costs as noted:
  - **Elder Krayt Matriarch** (`tat_m18aa`), from SW5e's adult and greater krayt dragons. EVENT-2 (the recurring krayt hunt) owns this boss's numbers and adds Detect; the shape of the table is:
    - Tail Attack (1): 3 m circle on the boss's target.
    - Swat Away (2): 90° 6 m cone, damage plus a 4.5 m push (SW5e's 15 ft).
    - Sand Swimmer (2, SW5e's cost): 4.5 m ring around the boss, then the boss resurfaces at a telegraphed point via `move`.
  - **RevanApex**, from SW5e's Dark Lord Spirit:
    - Attack (1): 2 m circle on the target.
    - Dark Lightning (2): 30° cone, damage plus COND-1's Shocked for 6 s (SW5e: shocked until the end of the target's next turn).
    - Teleport (2): telegraphed landing circle, then `move`.
  - The existing circle, cone and ring-plus-soak rotations become actions costing 1, 2 and 3.

## Acceptance Criteria

- In a holodeck Malak projection, 1 player sees exactly one legendary action per 9 s cycle and 4 players see up to three. The pool is never overspent; the log shows cost and remaining points.
- A world boss in `tat_m18aa` telegraphs Swat Away. A player inside the cone is pushed 4.5 m along the walkmesh and never through a closed door.
- Three Force Stuns that the boss fails are resisted, with three log lines. The fourth lands.
- Existing raid soak checks (`min_soak`, `strict_multiplayer`) behave exactly as before.

## Negative & Edge-Case Checks

- With 0 engaged players, the cadence does nothing.
- A boss in Force Ward phase still acts, while its damage reduction stays 80%.
- `aoe_resolve push` with a value of 0 or less, or above 10 m, is refused. A push never moves a guest off the walkmesh.
- Legendary Resistance never applies to friendly effects, and never to creatures without the `tune_npc` argument.
- The host runs the cadence. Clients only receive the existing telegraph and resolve messages, so the protocol does not change.

## Validation

- **Phase 1 Delivered (Pure Python, VERIFIED):** `LegendaryAction` dataclass, `validate_push_distance` (`0 < m <= 10.0`), `RaidTelegraphEngine.has_heavy_telegraph` & `push` wire payload extension (preserving existing 10-arg `damage`/`heal`/`stun`/`soak` payloads), shared 3-point/9s `LegendaryCadence` scheduler (lazy clock anchor, zero-player no-op, `min(3, players)` evenly spaced opportunities, non-starving cursor rotation, cross-cycle overlap guard), Phase 1 & Phase 2 declarative tables (`STAR_FORGE_LEGENDARY_ACTIONS`, `RAVAGER_LEGENDARY_ACTIONS`, `SION_LEGENDARY_ACTIONS`, `TRAYA_LEGENDARY_ACTIONS`, `TWIN_REVAN_LEGENDARY_ACTIONS`, `REVAN_REBORN_LEGENDARY_ACTIONS`, `DEFAULT_WORLD_BOSS_LEGENDARY`, `WORLD_BOSS_LEGENDARY['tat_m18aa']`, `REVAN_APEX_SW5E_LEGENDARY`, `HOLODECK_LEGENDARY_ACTIONS`), and full cadence wiring in all 4 raid encounter managers (`StarForgeRaidEncounterManager`, `RavagerRaidEncounterManager`, `TrayusCoreRaidEncounterManager`, `RevanApexRaidEncounterManager`) with `min_soak`, `strict_multiplayer`, Force Ward, and cost/remaining-points combat logs preserved. Verified via `tests/test_raid3_legendary_cadence.py` and `tests/test_custom_character_and_flashpoint.py` plus full raid/server/spec regression (`validation/2026-12-10-raid3-phase1-cadence-verification.json`).
- **Phase 2, built 2026-12-11 (Python):**
  - **Holodeck:** boss projections act on the cadence over `HOLODECK_LEGENDARY_ACTIONS`
    (`HolodeckPracticeManager._run_boss_cadence`). The count of engaged players is the participants still standing.
    Practice damage stays at the holodeck's scale (45, 40 and 50), and the cleave faces a participant. The fixed 4.5 s
    rotation is gone. Players hear plain words and admins get the `[LEGENDARY]` line, as in raids (#268).
    Hidden check `tools/raid3_holodeck_hidden_check.py`: Malak projection on Taris with 2 participants, 6 actions
    in 3 cycles, at most 2 a cycle and 3 points, each marked by the engine
    (`validation/2026-12-11-raid3-holodeck-legendary-hidden.json`, 6/6).
  - **World bosses:** they act on the cadence over `WORLD_BOSS_LEGENDARY[zone]`, or `DEFAULT_WORLD_BOSS_LEGENDARY`
    for a zone without a table (`world_director/boss_legendary.py`, ticked from `combat_loop.py`).
    - They act only while their fight is on: below full health, with a living player within 20 m.
    - Damage is (3 + cost) times the zone's level.
    - Players hear plain words, and admins get the `[LEGENDARY]` line.
    - No cost-2+ action starts while a GEARCHECK-1 check telegraph is live.
    - The Dune Sea krayt is left to its hunt (EVENT-2), which owns `WORLD_BOSS_LEGENDARY['tat_m18aa']` for its
      Phase 2. The `tat_m18aa` Swat Away acceptance item moves there.
    - Hidden check `tools/raid3_world_boss_hidden_check.py`: Elder Dxun Zakkeg (401dxn) with two level-50
      players, 7 actions in 3 cycles, at most 2 a cycle and 3 points, every action marked and resolved, both
      players hit (600 to 448 and 410 HP; 152 and 190 damage at zone level 38)
      (`validation/2026-12-11-raid3-world-boss-legendary-hidden.json`, 7/7). The first run found #275.
  - **Legendary Resistance (engine):** `Creature::spendLegendaryResistance`, consulted by `rollSavingThrowVersus`
    when a save fails.
    - A charge turns the failure into a success. It is spent only against an enemy source (`reputes.getIsEnemy`), never
      for a missing source, the creature itself or an ally. A creature with no charges, the default, never resists.
    - Script saves (`FortitudeSave`, `ReflexSave`, `WillSave`) name the caster when `oSaveVersus` is left out, so Force
      powers count. Weapon on-hit saves (`onhit.cpp`) and the stunning melee attack (`attack.cpp`) now roll versus
      the attacker, so they count too.
    - The combat log says "<name> resists (legendary, n left)".
    - `tune_npc` takes a trailing `[legendary_resist|-]` (0..5) after `[ac_bonus|-]`. Sending it refills the charges
      and resets the spent count. `tune_npc` and `npc_status` report `legendaryResist`, `npc_status` also reports
      `legendaryResistUsed`, and `debilitated` (stunned).
    - `tune_npc`'s `-` AI profile now keeps the current profile, as `-` keeps every other field. Before this, a raid
      boss heal (`tune_npc <id> +N - - - -`) reset the boss's AI to the default.
    - It applies before COND-1's diminishing returns; COND-1 (#190) is not built yet.
    - `npc_status <id> [versus_id]` also reports the creature's `faction` and, for a second creature, its
      `versusFaction` and `enemyOf` (the test above).
    - Hidden check `tools/raid3_legendary_resistance_hidden_check.py`: a level-50 Jedi Consular in the Taris Lower City
      casts Force Stun at a hostile thug with 3 charges. The charges go 3, 2, 1, 0 with the three combat-log lines
      "Rodian Thug resists (legendary, n left)", the fourth stun lands, and a thug without the argument is stunned at
      the first cast (`validation/2026-12-11-raid3-legendary-resistance-hidden.json`, 7/7). The check runs outside the
      safe hub: in a safe zone the host pacifies (sets Neutral) any unmanaged hostile near the hub, and a Neutral
      creature is nobody's enemy, so it never resists. Raid bosses fight in flashpoint zones, which are never safe, and
      a world boss is exempt as a managed creature. Holodeck projections spawn Neutral, and the bout's duel makes them
      the participants' enemies.
  - **Who gets it (Python):** `flashpoint.grant_legendary_resistance` sends `LEGENDARY_RESIST_PER_ATTEMPT` (3) with
    every other `tune_npc` field `-`.
    - Raid bosses get it in `_tune_layered_boss`. Each attempt respawns the boss, so a wipe refills it.
    - World bosses get it when a fight starts, and again after a fight breaks off.
    - Holodeck boss projections get it with their tuning, which never applied before (#276).
  - **Found on the way:** #276 (holodeck projections were never tuned) and #277 (droid plating's defence bonus went to
    attack), both fixed.
- **Phase 2 Remaining:**
  - `aoe_resolve shocked` waits on COND-1 (#190).
- **Push stops at a closed door (VERIFIED, hidden):** `knockbackCreature` tests the walk against door walkmeshes, and a
  closed door's walkmesh is enabled. `tools/raid3_push_door_hidden_check.py` puts a player 1.6 m in front of a closed
  Upper City door and pushes them 4.5 m at it (`aoe_resolve circle ... push 4.5`).
  - They stop after 0.83 m, still on their own side, and the combat log says "Pushed slams into obstacle (19 dmg)".
  - With the door opened, the same push carries them the full 4.5 m to the far side, with no slam.
  - Evidence: `validation/2026-12-11-raid3-push-door-hidden.json`, 6/6.
