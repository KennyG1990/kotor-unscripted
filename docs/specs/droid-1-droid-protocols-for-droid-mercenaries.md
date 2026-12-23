---
id: DROID-1
title: Droid Protocols for Droid Mercenaries (Two Protocol Slots Per Contract, Dura Plating, Reflex Protocol, Medic Interface)
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: In Progress
labels: enhancement, mercenaries, d20, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/{mmo_mercenaries.py,mmo_comlink.py,mmo_economy.py}; kotor-coop/engine/{src/libs/game/coopfree.cpp,src/libs/game/object/creature.cpp,src/libs/game/d20/k2feats.cpp}; SW5e (sw5e.com), Droid Customizations (parts and protocols), as inspiration
commits: -
validation: Phase 1+2 VERIFIED (validation/2026-12-19-droid1-phase2-live-verification.json; 22 passed pytest, 1/1 C++ GTest, 3/3 live Combined+K1 tar_m02aa npc_status +1/+2/+3 Def & 16s Medic heal; Challenger R1 PASS)
---

# [DROID-1] Droid Protocols for Droid Mercenaries

> **Approved by Ken, 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): greenlit as drafted. Each "Flag for Ken" and Open Decision below is settled as listed in #182's ruling comment: the drafted or recommended option, or SW5e's rule as written where none was drafted.

## Problem

MERC-1 droid mercenaries (the Outer Rim Sharpshooter and the Czerka Heavy Enforcer, both on `g_assaultdroid01`) and the MERC-2 droid lieutenant T3-V9 play exactly like their template, so there is no way to fit them for a role. SW5e lets droids carry a small number of parts and protocols. A per-contract protocol choice gives droid mercs identity without new items, art or hotkeys.

## Reconciliation

Verdict PARTIAL (SW5E-21).

- **Campaign party droids** (HK-47, T3-M4, G0-T0) already have KotOR's own droid upgrade items and slots. That half of SW5E-21 is EXISTS and dropped; the friend co-op path is untouched.
- **Persistent Galaxy:** players have no droid party members there, so forging droid items (CRAFT) would have no wearer. Reused:
  - `MercenarySpec` (`mmo_mercenaries.py`).
  - `MercenaryManager.hire_merc` and its `tune_npc` call (feats CSV and HP multiplier).
  - The healer triage pulse in `MercenaryManager.step` (`MERC_HEAL_COOLDOWN_SEC` = 8 s, 20% max HP within 18 m).
  - The hire menu `open_mercenary_menu` (`mmo_comlink.py`).
  - The MERC-1 cap (`MAX_GROUP_SLOTS` = 4), unchanged.

## Scope & Target Functions

- `mmo_mercenaries.py`:
  - A new `DROID_PROTOCOLS` table and a `droid_protocol_slots(spec)` helper.
  - `hire_merc` gains an optional `protocols` argument, folded into the existing `tune_npc` feats and HP arguments plus the new Defense argument.
  - `step` runs the Medic Interface pulse for non-healer droids.
  - A `DROID_TEMPLATES` set (`g_assaultdroid01`, `g_wardroid01`, the T3 lieutenant template) decides eligibility.
- `mmo_comlink.py` `open_mercenary_menu`: hiring a droid opens a "Fit protocols" page (ModMenu rows, DIEGETIC-1) before the contract starts. Non-droids skip it.
- `coopfree.cpp` `tune_npc`: a new optional trailing argument `[ac_bonus|-]` (Defense +0..+4) after `dmg_mult`. RAID-3 adds `legendary_resist` after it, so both specs share one optional-tail convention.

## Design & Contracts

- **Slots.** SW5e's base droid motor supports 2 parts or protocols, so every droid contract has 2 slots. SW5e's motor upgrade to 6 is dropped, because mercs are hired and not owned.
- **Protocols**, using SW5e's names and values where KotOR has the stat:

| Protocol | Effect | Cost per hire | Note |
|---|---|---|---|
| Dura Plating Mk I / II / III | Defense +1 / +2 / +3 | 100 / 200 / 350 cr | SW5e base AC 19 / 20 / 21 is applied as its gain over SW5e heavy armour (AC 18). One plating per droid. |
| Reflex Protocol | Evasion feat (125) through the existing `tune_npc` feats CSV | 250 cr | SW5e requires attunement for it; mercs are exempt from GEAR-3. KotOR II content only, hidden in a KotOR I–only install. |
| Medic Interface | A non-healer droid gets the healer triage pulse at double cooldown (16 s), same 20% max-HP heal within 18 m | 200 cr | Our numbers (stated); SW5e's medic part has no direct KotOR analogue. |

- **Dropped from SW5e:**
  - Fortitude and Will protocols: KotOR has no half-damage Fortitude or Will effects.
  - Shock Arm and Uncanniness Motivator: KotOR has no per-merc item path.
  - Mechanic part: there are no droid allies to repair in the Persistent Galaxy.
  - The SW5e rule limiting parts and protocols by ability modifier: mercs are not characters.
- **Upkeep.** Protocols add 10% of their hire cost to `upkeep_per_hr`. Dismissing a merc refunds nothing (MERC-1 rule).
- **Visible.** The roster (`format_roster`) lists fitted protocols next to the merc.

## Acceptance Criteria

- Hiring the Czerka Heavy Enforcer with Dura Plating Mk II and Reflex Protocol shows both on the fit page and in the roster. `npc_status` reports Defense 2 higher than an unfitted hire.
- A Medic Interface droid heals the most wounded party member under 76% HP within 18 m every 16 s, and a healer-role merc keeps its own 8 s pulse.
- The group cap stays 4 with protocols fitted.

## Negative & Edge-Case Checks

- Two platings, a third protocol, or a protocol on a non-droid merc is refused by `hire_merc` with a reason.
- `tune_npc` with no `ac_bonus` argument behaves exactly as today. Values outside 0..4 are refused.
- Reflex Protocol in a KotOR I–only install is not offered (feat 125 does not exist there).
- Protocols end with the contract and are not saved to the player's vault.
- Merc behaviour stays deterministic and outside the engine guest code. Player2 lieutenants (MERC-2) take protocols through the same `kotor_player2/` path.

## Validation

- pytest (`Phase 1`): `tests/test_mercenary_squads.py` (`DroidProtocolTests`: slot rules, costs, 10% upkeep, eligibility, 16s Medic Interface vs 8s healer pulse, T3-V9 lieutenant fitting, K1 Reflex gating, Comlink 2-page Fit Protocols flow — `validation/2026-12-10-droid1-phase1-protocols-verification.json`).
- **Phase 2 (`VERIFIED`, `validation/2026-12-19-droid1-phase2-live-verification.json`):**
  - Wired `open_lieutenant_menu` -> `open_droid_protocol_menu` for `T3-V9` (`slicer`) with `admission.held` / `service_blocked` guard (`kotor_player2/mmo_comlink.py`) and `test_comlink_t3_lieutenant_fit_protocols_and_admission_guard` (`tests/test_mercenary_squads.py`).
  - **Pytest (`22 passed, 0 failed, 0 skipped` in `7.56s`):** `tests/test_mercenary_squads.py`, `tests/test_mmo_economy_and_comlink.py`, `tests/test_repo_path_hygiene.py`, `tests/test_spec_sheets.py` (+ `tests/test_signature_lieutenant.py` `4 passed` by Challenger).
  - **C++ GTest (`1 passed` in `5 ms`):** `CoopDedicatedSessionTest.krayt_layers_boss_margins_and_area_effects` verifying `tune_npc` `[ac_bonus|-]`, `Creature::getDefense()`, and `npc_status`.
  - **Live Hidden-Game `tar_m02aa` (`3/3 passed`, `0` stray processes, `1280x720` droids screenshot visually inspected):**
    - Combined (K1+K2): Czerka Heavy Enforcer unfitted `defense=22` (`defenseBonusTuned=0`) vs `Dura Plating Mk II` + `Reflex Protocol` (feat `125`) `defense=24` (`defenseBonusTuned=2`), `T3-V9` (`Dura Plating Mk I` + `Medic Interface`) `defense=23` (`defenseBonusTuned=1`), roster/vault isolation, 4-slot cap enforcement, live `sethp` `16s` Medic Interface heal pulse (`1 -> 6`, silent at `+10s`, heals again at `+17s`), clean `cluster.db`.
    - K1-only: `Reflex Protocol` hidden/refused cleanly; `ranged` unfitted `defense=22` (`0`) vs `Dura Plating Mk III` `defense=25` (`3`).
  - **Independent Challenger R1:** `VERDICT: PASS` (`0` blocking defects; 1 LOW follow-up note on `open_lieutenant_menu` static `Cost: 0 cr/hr` label).
