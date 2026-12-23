---
id: COMBAT-6
title: SW5e Weapon-Focus Critical Riders on KotOR's Weapon Focus Feats, and Three Class Improvements (Steady Aim, Channel for FP, Scout's Second Wind)
repo: kotor-unscripted
milestone: v0.9.0-physics-combat
status: In Progress
labels: enhancement, combat, d20, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{include/reone/game/{attack.h,d20/sw5erules.h,d20/tacticalabilities.h,object/creature.h},include/reone/resource/k2merge.h,src/libs/{game/{action/castspellatobject.cpp,attack.cpp,autolevel.cpp,companionbrainrunner.cpp,coopfree.cpp,coopgame.cpp,d20/{sw5erules.cpp,tacticalabilities.cpp},object/{area.cpp,creature.cpp}},resource/k2merge.cpp}}, kotor-coop/kotor_player2/mmo_crafting.py; SW5e (sw5e.com), Player's Handbook: Customization Options (Weapon Focus) and Class Improvements, as inspiration
commits: -
validation: Passed (2026-12-19): build_force2.bat exit 0; focused GTests 155/155 (8 suites); full tests.exe 4380 passed / 13 skipped / 0 failed (639 suites); verify_combat6_live.py 4/4 passed + 3 captured 1280x720 PNGs inspected; run_friend_checks.py SMOKE_FREE 32/32, SMOKE_STORY 24/24, FRIEND_SEAT 9/9, CLEANUP_JUNC_EXISTS=False, STRAY_ENGINE=0; Independent Challenger R2 VERDICT: CLEAN
---

# [COMBAT-6] SW5e Weapon-Focus Critical Riders and Three Class Improvements

> **Approved by Ken, 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): greenlit as drafted. Each "Flag for Ken" and Open Decision below is settled as listed in #182's ruling comment: the drafted or recommended option, or SW5e's rule as written where none was drafted.

## Problem

KotOR's Weapon Focus feats give +1 to attack and nothing else. SW5e's weapon focuses add a small rider to critical hits, which differs by weapon group. That gives each weapon path its own feel without new feats. SW5e's class improvements also give each class one small extra trick. Three of them fit KotOR's classes and the conversion layer.

## Reconciliation

SW5E-27 verdict: **PARTIAL**. Existing and reused:

- Weapon Focus feats (FeatType 32-38) and Weapon Specialization (46-52), checked through `hasEffectiveFeat`. SW5e's focus "+1 damage" duplicates Specialization's +2 damage and is dropped. Only the critical rider is new.
- The critical path in `attack.cpp` (`computeWeaponDamage`, `getMassiveCriticalDamage`, `AttackBuffer::applyEffects`) hosts the riders. COMBAT-2 edge supplies advantage and disadvantage.
- SW5e focus "forgo an attack to ..." options (parry, scramble, choke up and the like) rely on 5e's multi-attack action economy and are dropped.
- **Survey correction:** the survey's §3.12 riders (bleeding blades, staggering crushers, rifles hitting a second target, a free sidearm shot) do not match the SW5e data. This spec uses the data.
- CRAFT-2 `IMPRINTABLE_FEATS` (`kotor_player2/mmo_crafting.py`) can put `weapon_focus_lightsaber`, `weapon_focus_blaster` and `weapon_focus_rifle` on items. Imprinted feats would carry the riders too (see flag).
- Class improvements not taken: swapping a known style, power or maneuver at a rest (Fighter, Consular, Scholar) needs a new selection screen. Berserker, Engineer, Monk and Sentinel have no KotOR class or no matching base feature.

## Scope & Target Functions

- `attack.cpp` `computeWeaponDamage` / `getMassiveCriticalDamage`: the extra die and the doubled-modifier riders on a confirmed critical.
- `attack.cpp` `AttackBuffer::applyEffects`: the advantage and disadvantage riders on the target for 6 s (COMBAT-2 `edgeFor`).
- `tacticalabilities.cpp`: three instant rows (registry) granted through `abilitiesDue` by class and level.
- COMBAT-2: edge, `ChargePool` (Channel uses), proficiency table, rest signal, FP conversion. COND-1: Exhaustion for the Scout row.

## Design & Contracts

**Critical riders (SW5e values).** Each rider needs the matching Weapon Focus feat and a critical hit with a weapon of that group:

- **Blaster Pistol focus → SW5e Sidearm:** the next attack anyone makes against the target within 6 s has advantage.
- **Blaster Rifle focus → SW5e Rifle:** roll one extra weapon damage die.
- **Heavy Weapons focus → SW5e Heavy:** add the governing ability modifier one more time. KotOR adds no Dex to ranged damage, so this adds it once.
- **Melee Weapons focus → SW5e Blade:** the target's next attack within 6 s has disadvantage.
- **Simple Weapons focus → SW5e Crushing:** add the Strength modifier one more time.
- **Grenades:** no rider, because grenades do not crit.
- **Lightsaber focus:** no rider. Lightsabers already get FORMS-1/3/4 riders, and the SW5e group for lightsabers is unverified. **Flag for Ken.**

The group mapping is a proposal: the SW5e data does not list group members. **Flag for Ken:** should CRAFT-2-imprinted focus feats also carry riders?

**Class improvements (SW5e values; KotOR class = closest SW5e class):**

- **Scoundrel: Steady Aim** (SW5e Operative). An instant row. If the user has not moved in the last 3 s, its next attack within 3 s has advantage, and the user cannot move for 3 s. Usable once per round.
- **Jedi Guardian: Channel for Force points** (SW5e Guardian). An instant row with uses equal to the proficiency bonus (COMBAT-2 table: 2-6), regained on a long rest. Each use restores 2 SW5e force points, which COMBAT-2 converts to 10 FP. KotOR has no Channel the Force feature, so the pool exists only for this row.
- **Scout: Second Wind** (SW5e Scout). A normal-speed row, once per short or long rest. Removes one Exhaustion level (COND-1) and grants temp HP of 1d10 + Scout level. The temp-HP no-stack rule (COMBAT-5) applies.

These overlap the character-progression group's class capstones and class features. That group must not add a second Guardian FP refill or Scout self-heal. **Flag for the coordinator.**

**Network and companion.** Host-authoritative. Rider hits log "Critical (Rifle focus): +1d8". The rows sit in the vanilla action bar with no hotkeys. The companion gets riders from its feats like anyone, and its game AI uses the rows by category. The mod does not steer its combat.

## Acceptance Criteria

- Each mapped focus applies exactly its rider on a critical hit with a weapon of its group, and never on a normal hit.
- The advantage and disadvantage riders last 6 s and are used up by the first qualifying attack.
- Steady Aim refuses after movement. Channel uses equal the proficiency bonus and refill on a long rest. Second Wind removes one Exhaustion level once per rest.

## Negative & Edge-Case Checks

- A critical hit with a weapon outside the focused group gets no rider.
- The Heavy and Crushing extra modifier is not applied twice when a critical multiplier is also applied. The modifier is added once, outside the multiplier.
- Steady Aim's root does not stack with COND-1 slowed levels into a longer root.
- The Channel row is refused at full FP, and spends nothing.
- Second Wind at Exhaustion 0 still grants the temp HP, as SW5e allows.

## Validation

- GTests: the rider per group and the no-rider cases, multiplier ordering, 6 s edge expiry, Steady Aim's movement test, the Channel pool and rest refill, Second Wind with COND-1.
- Hidden-game check: a rifle critical on a host-side Persistent Galaxy enemy shows the extra die in both clients' logs. Look at the captured frames before reporting.
- Friend checks after engine changes: `tools/smoke_reone.py` (free and story) and `tools/friend_seat_bot_check.py`.

## Progress

- **2026-12-19 (`codex/galaxy-stability`, pre-review candidate):**
  - Implemented all 5 SW5e Weapon-Focus Critical Riders (`Sidearm`, `Rifle`, `Heavy`, `Blade`, `Crushing`, excluding `WeaponFocusLightsaber`, any `isLightsaber()` weapon, `WeaponFocusGrenade`, and `ItemProperty::NoDamage`) plus the three class improvements (`SW_STEADY_AIM` row `341`, `SW_CHANNEL_FORCE_POINTS` row `342`, `SW_SECOND_WIND` row `343`), CompanionBrain category/guard integration, `coopfree` respec/promote/down-level reconciliation, and `autoLevelCreature` spell grants.
  - **Verification:** `tests.exe --gtest_filter="Combat6Test.*:K2Merge.*:K2Forms.*:CoopSessionTest.coopBuildVersion*:CoopDedicatedSessionTest.combat6_*:C08Test.*:AutoLevel.*:CompanionBrain*"` `155/155` passed (`8` suites); full `tests.exe` `4380` passed, `13` skipped, `0` failed (`639` suites); live hidden-game `verify_combat6_live.py` `4/4` passed (`SUMMARY: 4/4 passed`, `CLEANUP_DONE`) with all 3 `1280x720` PNG captures visually inspected (`01_combat6_rifle_crit_valen.png` / `02_combat6_rifle_crit_lyra.png` confirming synced `[Combat] Critical (Rifle focus): +1d8 (+7)`, `03_combat6_second_wind_valen.png` confirming `Exhausted 4 -> 3` + `[Combat] Valen uses Second Wind (+16 Temp HP, -1 Exhaustion)`); `run_friend_checks.py` passed (`SMOKE_FREE 32/32`, `SMOKE_STORY 24/24`, `FRIEND_SEAT 9/9`, `CLEANUP_JUNC_EXISTS=False`, `STRAY_ENGINE=0`); Independent Challenger R2 reported `VERDICT: CLEAN`.
  - Ready on `codex/galaxy-stability` awaiting Ken's review before closing `COMBAT-6` -> `Done` and merging to `main`.
