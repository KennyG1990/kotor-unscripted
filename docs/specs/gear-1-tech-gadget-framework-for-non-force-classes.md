---
id: GEAR-1
title: Tech Gadget Framework for Non-Force Classes (Forged Wrist Gadgets, Tech Point Pool, First Five Gadgets)
repo: kotor-unscripted
milestone: v0.9.0-physics-combat
status: Done
labels: enhancement, combat, crafting, d20, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{src/libs/game/d20/tacticalabilities.cpp,src/libs/game/action/castspellatobject.cpp,src/libs/game/object/item.cpp,src/libs/game/d20/itemattributes.cpp,src/libs/game/gui/actionbar.cpp,src/libs/game/object/module.cpp,src/libs/game/object/creature.cpp,src/libs/game/coopfree.cpp}; kotor-coop/kotor_player2/{mmo_crafting.py,mmo_director.py}; SW5e (sw5e.com), Player's Handbook, Tech Powers and Force- and Tech-casting, as inspiration
commits: -
validation: Phase 1 (pure-Python gadget chassis verified in K1+K2 chitin.key g_i_frarmbnds10/a_band_c01, GADGET_CATALOG 5 Phase 1 gadgets with GADGET_ labels/primers, tech point pool, overcharge ladder 1..9, activate_gadget validation, CRAFT-6 purify preservation & ModMenuScreen) VERIFIED (validation/2026-12-10-gear1-phase1-gadgets-verification.json); Phase 2 C++/Python (rows 348..352 in COMBAT-2 ownSpellRegistry, tech_points ChargePool + Short Rest refill, Overcharge 1..9, single-slot concentration, Action Bar/coopgear + CharacterSheet Tag 5 tech_points sync with kMaxGuestChargePoolValue=200 cap across outbound/inbound wire, Creature::setChargePools & save-load/reconnect Int-gear sync ordering, step_bundle/TECH_PRIMER_SPELLS combo priming, mp13) VERIFIED (validation/2026-12-22-gear-1-phase2-verification.json; 4408 C++ tests + 225x3 shuffle, 73 Python tests, crafting_balance_audit 0 findings, live 2-client danm14aa 12/12 + 1080p renders, free 32/32, story 24/24, friend-seat 9/9)
---

# [GEAR-1] Tech Gadget Framework for Non-Force Classes

> **Approved by Ken, 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): greenlit as drafted. Each "Flag for Ken" and Open Decision below is settled as listed in #182's ruling comment: the drafted or recommended option, or SW5e's rule as written where none was drafted.

## Problem

Force classes get COMBAT-1/FORCE-1 abilities (spells.2da rows 300-311) and form toggles. Soldiers, Scouts, Scoundrels and the Tech Specialist get grenades, mines, stims, energy shields and droid utility items, which are single-use or vanilla. SW5e gives its tech classes a parallel tool kit: tech powers fuelled by tech points. This spec adds forged, reusable wrist gadgets. Each gadget casts a new custom row and spends from a tech point pool.

## Reconciliation

Verdict: PARTIAL (SW5E-13). Depends on COMBAT-2, which supplies the own-row registry from row 312, `ChargePool`, the short-rest signal, concentration, the reaction limiter, the save DC and the units. It also depends on COND-1 for conditions. Already built and reused, not duplicated:

- **Custom rows.** `tacticalabilities.cpp` has `executeCustomAbility`, `cooldownSeconds`, `stepWalkmeshPath`, `closedDoorBlocksSegment` and `addCombatFlashRing`. In `castspellatobject.cpp`, custom rows return before the item-consumption branch, so a gadget is never consumed.
- **Item activation.** `Item::deserializeProperties` (`item.cpp`) reads `ActivateItem` into `_activateSpell`. `ItemAttributes::addItem` (`itemattributes.cpp`) files each item spell as Healing, Defensive or Attacking, using the row's `hostile` and `itemTargeting` columns.
- **Vanilla menus.** Action bar slot 1 (healing) and slot 2 (defensive) are in `actionbar.cpp`. Hostile item spells appear in the target menu through `Module::getContextActions`, like grenades.
- **Co-op combos.** The tech primer combo in `mmo_director.py` (`TECH_PRIMER_SPELLS`, `record_force_cast`, `_poll_force_combos`) already turns tech hits into primers. Hostile gadgets join that table instead of getting a new combo path.
- **Forging.** CRAFT-0 `buildAllowlistedCraftProperty` (`coopfree.cpp`) and CRAFT-2 `CHASSIS_FRAMES` (`mmo_crafting.py`).

Dropped as already covered:

- Kolto Pack and Kolto Cloud, by medpacs and CRAFT-5 Bio-Chem.
- Energy Shield, by vanilla energy shields.
- Grenade-style damage, by vanilla grenades.
- Administer Aid, dropped by COMBAT-3.
- Smoke Cloud, because the engine has no line-of-sight obscurement.

## Scope & Target Functions

- `tacticalabilities.cpp`:
  - Gadget rows are a block in COMBAT-2's own-row registry, with label prefix `GADGET_`, user type 6, and `hostile` / `itemTargeting` set so `ItemAttributes` files each one correctly.
  - Each row gets an entry in `cooldownSeconds` and a branch in `executeCustomAbility`.
  - The block bumps `coopBuildVersion` (COMBAT-2 rule).
- `coopfree.cpp` `buildAllowlistedCraftProperty`: new kind `activate_gadget <row>`.
  - It writes `ActivateItem` with the subtype set to a gadget row and the cost table set to unlimited uses.
  - It refuses rows outside the gadget block.
- `item.cpp`: a custom `ActivateItem` property sets `_activateSpell` in `rebuildActiveProperties`, as the template property does in `deserializeProperties`.
- `creature.cpp`: a COMBAT-2 `ChargePool` with id `tech_points`. Target Lock's damage check sits beside Dual Strike's per-target test in `Creature::getK2FeatAttackBonus`.
- `mmo_crafting.py`: a `gadget` chassis family. Its base is a forearm-band item with no activation of its own; the resref is unverified. A gadget gets one `activate_gadget` property plus normal secondary rolls.
- `mmo_director.py`: hostile gadget rows are added to `TECH_PRIMER_SPELLS`: Overload as stagger, Wire Tow as stagger, Carbonite as freeze.

## Design & Contracts

- **Tech points (SW5e's numbers).** The pool is the Scout rate (level + Int modifier) for Soldier, Scout and Scoundrel, and the Engineer rate (2 × level + Int modifier) for the Tech Specialist. A gadget costs its power level + 1 points. The pool lives in COMBAT-2's `ChargePool`, refills on `RestKind::Short` (120 s out of combat, COMBAT-2's conversion), and shows in the vanilla tooltip. When the pool is empty, the vanilla "cannot use" message appears and nothing is spent.
- **Save DC.** COMBAT-2's conversion of SW5e's 8 + proficiency + Int is 10 + level/2 + Int modifier. Dex saves map to Reflex; Con and Str saves map to Fortitude.
- **Overcharge.** A forged gadget's tier is its quality tier: Standard is tier 1, up to the catalyst band at tier 6. The tier stands in for SW5e overcharge: power level = base level + tier − 1, capped at 9.
- **Phase 1 gadgets.** SW5e values, with COMBAT-2 units (5 ft = 1.5 m; 1 minute = 30 s):
  - **Jump Jet** (level 1, self, slot 2): a horizontal dash of 1.5 m × Int modifier (minimum 1.5 m), plus 1.5 m per overcharge level. It reuses Force Step's `stepWalkmeshPath`. SW5e's vertical rise is dropped, because the engine has no vertical travel.
  - **Wire Tow** (level 2, hostile, target menu, concentration): a ranged touch attack. It deals 2d10 kinetic damage, +1d10 per level above 2, and pulls the target up to 7.5 m. It reuses Force Pull's (row 305) pull and door checks.
  - **Overload** (level 1, hostile, target menu, centred on self): a 4.5 m radius with a Reflex save. It deals 2d6 ion damage, +1d6 per level above 1, and pushes 3 m on a failed save. A successful save halves the damage, and Evasion applies (`k2feats::reflexAdjustedDamage`). It reuses Force Repulse's (row 306) push.
  - **Kolto Dispenser** (level 2, slot 1, concentration): a 1.5 m healing zone shown with `addCombatFlashRing`. It lasts 30 s and heals 1d6 (+1d6 per level above 2) each 3 s round to each living non-droid ally standing in it. It heals 1 + Int modifier times (minimum 2). The zone is host-held state, not a placeable, because NET-5 never culls placeables. Each caster has one zone.
  - **Target Lock** (level 1, hostile, target menu, concentration): marks one target for up to 30 minutes. SW5e's 1-hour concentration is shortened because Persistent Galaxy sessions have no scene breaks; this is our number. The caster's weapon hits on the target deal +1d6 damage.
- **Phase 2 candidates** for Ken:
  - **Carbonite** (level 6, concentration): the target is restrained (COND-1: Entangle plus 4 slowed levels). It repeats its Fortitude save each round: three successes end the effect, three failures paralyse it for the rest of the 30 s. COND-1's diminishing returns apply.
  - **Squad Shield** (level 7, COMBAT-2 reaction, concentration): the vanilla energy-shield effect on allies within 3 m.
- **Cooldowns** stay per row in `cooldownSeconds` (6-12 s), on top of the point cost.
- **RACE-5 link.** Gadgets give KotOR tech powers, which RACE-5 open question 3 says it lacks. If both specs land, species Tech Resistance (advantage on saves against gadgets) and Tusken Tech-Impaired can act on gadget rows instead of being dropped.

## Acceptance Criteria

- A level-10 Scout with Int 14 has 12 tech points. A tier-1 Overload costs 2 points, hits enemies within 4.5 m, and does half damage to those who make the Reflex save. In the same fight, a Force cash-in on a primed enemy counts the Overload hit as a stagger primer.
- Gadgets appear only in vanilla slots and menus: Kolto Dispenser in slot 1, Jump Jet in slot 2, hostile gadgets in the target menu. There is no new hotkey or widget.
- Starting Target Lock ends an active Kolto Dispenser (one concentration slot). The pool refills after COMBAT-2's short rest.
- A forged gadget survives the vault round trip with its `activate_gadget` row and is never consumed.

## Negative & Edge-Case Checks

- The forge refuses `activate_gadget` with a row outside the gadget block, and refuses a second activation property.
- Kolto Dispenser never heals droids or hostiles.
- Gadgets never touch `companionbrain.cpp`. Labels are chosen so that its classifier ignores them; any Player2 companion use goes through `kotor_player2/` only.
- Friend co-op stays untouched: gadget items exist only through Persistent Galaxy forging.
- The host decides points, saves and damage. Clients only send the activation.

## Validation

- Phase 1 VERIFIED (`validation/2026-12-10-gear1-phase1-gadgets-verification.json`): `tools/crafting_balance_audit.py` (`FINDINGS: []`), `tests/test_gear1_tech_gadgets.py` (`chitin.key` verified non-activating forearm-band resrefs `g_i_frarmbnds10` / `a_band_c01` BaseItem=46, tech point pool & Save DC formulas, overcharge tier ladder `1..9`, single `activate_gadget` guard, refusal of non-gadget/Phase-2 rows & duplicate activations, `CRAFT-6` Corruption purify preservation, and `ModMenuScreen` bounds), plus full crafting/economy/spec regression suites.
- Phase 2 VERIFIED (`validation/2026-12-22-gear-1-phase2-verification.json`):
  - C++ unit/integration (`4408` passed / `13` baseline skipped across `641` suites, plus `225x3` targeted shuffle): `ownSpellRegistry()` rows `348..352`, `companion::classifySpell`/`describeSpell` `std::nullopt` guard without editing `companionbrain.cpp`, `tech_points` `ChargePool` + Short Rest refill, Overcharge `1..9`, debilitated/`Shocked` guards, single-slot concentration exclusivity, Action Bar / `coopgear` tooltips + `CharacterSheet` Tag 5, `GuestChargePool`, and `Creature::setChargePools` sync (`kMaxGuestChargePoolValue = 200` with save-load/reconnect Int-gear sync ordering and inbound `0/102 -> Short Rest -> 102/102` coverage), `coopsandbox respec`, and `vault_export` binary round-trips.
  - Python (`73` pytest in `51.22s` + `tools/crafting_balance_audit.py` `FINDINGS: []`): `TECH_PRIMER_SPELLS` (`349`, `350`, `353`) alignment and spec-sheet integrity.
  - Live 2-client hidden OpenGL probe (`danm14aa`, `12/12` + `1920x1080` renders) exercising all five Phase 1 gadgets, live `step_bundle` -> `_poll_force_combos` tech priming, insufficient-TP refusal, `vault_export`, and Short Rest refill, plus `smoke_reone.py` (`32/32` free, `24/24` story) and `friend_seat_bot_check.py` (`9/9`).
