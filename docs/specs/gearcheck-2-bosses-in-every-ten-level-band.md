---
id: GEARCHECK-2
title: Bosses in Every 10-Level Band That Teach Checks on the Way Up
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: Todo
labels: enhancement, combat, raids, world-events, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/{sandbox.py (ZONE_LEVEL_BANDS_K1, ZONE_LEVEL_BANDS_COMBINED),world_director/catalog.py (BOSS_BY_ZONE),world_director/world_events.py,leads.py,dynamic_quests.py}; docs/specs/gearcheck-1-boss-gear-checks-keyed-on-crafted-stats.md; docs/specs/event-1-timed-galaxy-invasion-alerts-and-wave-chests.md; Ken, 2026-12-11
commits: -
validation: Pending
---

# [GEARCHECK-2] Bosses in Every 10-Level Band That Teach Checks on the Way Up

## Problem

Bosses in each ten-level band teach the gear checks needed for progression.


Terminology — ward essences and the Krayt encounter.

GEARCHECK-1 puts every check on bosses from about level 20 up. A player's first lethal check would come late, with nothing before it to teach them how checks work.

## Reconciliation

What already exists (2026-12-11):
- **Zone levels:** `ZONE_LEVEL_BANDS_COMBINED` (in `sandbox.py`) gives every zone a target level from 8 to 50; `ZONE_LEVEL_BANDS_K1` runs 5 to 20.
- **A world boss per zone:** `BOSS_BY_ZONE` (in `world_director/catalog.py`) already has 14 named bosses. Each sits at a fixed spot and respawns every 600 s. No band is empty in the combined galaxy:

| Band | Zones and their world bosses (zone level) |
|---|---|
| 1-10 | Taris Upper City: Swoop Syndicate Enforcer (8) |
| 11-20 | Taris sewers: Sewer Alpha Rancor (11); Dantooine: Exiled Dark Master (14); Tatooine: Elder Krayt Matriarch (20). Peragus and Telos have none. |
| 21-30 | Kashyyyk: Shadowlands Rancor (24); Nar Shaddaa: Visquis's Exchange Enforcer (26); Manaan: Sith Base Commander (28) |
| 31-40 | Korriban: Dread Lord (34); Onderon: Iziz Royal Sith Inquisitor (36); Dreshdae: Tomb Lord (36); Dxun: Elder Zakkeg (38); Unknown World: Ancient Rakatan Warlord (40) |
| 41-50 | Malachor: Shattered Storm Sovereign (42); raids: Leviathan (42), Star Forge, Ravager, Trayus, Revan (50) |

- **K1-only galaxy:** levels stop at 20, so it has two bands.
- **Existing hooks:** EVENT-1 already raises world-voice alerts and spawns invasions in contested zones, and `leads.py` already points players at zones within 2 levels of theirs.

So the bosses exist. Two things are missing: a ramp that teaches checks band by band, and a way for bosses to appear other than a fixed 10-minute respawn.

## Proposals for Ken

**1. The teaching ramp:**

| Band | Gear tier | What the fight teaches |
|---|---|---|
| 1-10 | None | Checks without gear: a telegraphed area to step out of, a cast to interrupt, adds to kill first. A failed check costs most of your health but doesn't kill. |
| 11-20 | I | The first ward check, one per fight. A failed check now kills, as GEARCHECK-1 decided. The 1-10 bosses drop that ward's materials. |
| 21-30 | I | One check, of a different kind, so players learn a second ward. |
| 31-40 | II | Two checks per fight. |
| 41-50 | II-IV | The raids, with 2-4 checks. The two-immunity cap makes groups split wards. |

Each band gets 2-3 bosses, one picked at random each time, so the same fight doesn't come back every time. The non-lethal checks at levels 1-10 differ from GEARCHECK-1's decision 1, so they need Ken's yes.

**2. How a boss shows up.** Options:
- **A. Roaming appearance.** At a random time (every 20-60 min), the band's boss appears at one of several spots in its zone. The world's voice warns first: tremors, a gang's horns, a Sith shuttle overhead. This is the "didn't expect it" moment, built on EVENT-1's alerts.
- **B. Summoning.** A lure, made at the forge from the band's drops or found, calls the boss when used at its lair. A group can go do the fight on purpose.
- **C. Lair on a timer.** The boss lives at a known spot and respawns, like a dungeon. This is what exists today.
- **D. Led there.** Dynamic quests and leads point a player at a nearby boss as a story beat.

Recommended: **A and B together, with D**. A gives the surprise, B gives control, D brings new players to their first boss. C's fixed 600 s respawn goes.

## Scope & Target Functions

- `kotor_player2/boss_checks.py`: the band table, each band's boss pool and checks, and which wards each band drops.
- `kotor_player2/world_director/catalog.py` (`BOSS_BY_ZONE`) and `combat_loop.py`: the band bosses and their check abilities.
- `kotor_player2/world_director/world_events.py`: roaming appearances (A).
- `kotor_player2/crafting/`: the summoning lure (B).
- `kotor_player2/leads.py` and `dynamic_quests.py`: leading players to a nearby boss (D).

## Design & Contracts

Waits on Ken's picks. Engine needs are the ones GEARCHECK-1 Phase 0 already built (`check:<kind>`, `gear_profile`, the immunity cap). The work is in Python:
- the band table and its boss pools (`boss_checks.py`);
- appearance and summoning (`world_events.py`, a lure recipe in `crafting/`);
- the world-voice cues (GUIDE-4).

## Acceptance Criteria

- Every band in the combined galaxy, and both K1 bands, has at least 2 bosses with the band's checks.
- A level 1-10 boss has telegraphed checks that no gear answers, and a failure there does not kill (if Ken agrees).
- A level 11-20 boss drops the materials for its band's first ward, and its check kills a player without that ward.
- Bosses appear in the chosen way. A hidden-game run shows a boss appearing (or being summoned), its warning cue, and a check resolving, with Player2 evidence.

## Negative & Edge-Case Checks

- A level 1-10 player is never sent to a boss above their band. Leads keep to their level, as `leads.py` does today.
- A boss that appears with nobody near leaves after a while, without loot and without a wipe.
- A summoning lure used away from its lair, or while that boss is already up, is refused in the world's voice, and the lure is kept.
- In a K1-only galaxy, which stops at level 20, both bands have bosses and nothing points at a missing level-30+ zone.
- Friend co-op without the Persistent Galaxy is untouched.

## Validation

- Python tests: the band table covers every band, each band's checks and drops follow the ramp, and the appearance and summoning rules hold.
- A hidden-game run per appearance kind, with frames: the warning cue, the boss arriving, and a check resolving.
- Player2 evidence: the companion reacts to a boss appearing and follows the same check rules.
