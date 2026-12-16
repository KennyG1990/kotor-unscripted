---
id: PROG-1
title: Non-Force Level 30-50 Capstones (SW5e Class Capstones and Ability Capstone Feats)
repo: kotor-unscripted
milestone: v0.9.0-physics-combat
status: In Progress
labels: enhancement, combat, d20, lv50, progression, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{src/libs/game/d20/tacticalabilities.cpp,include/reone/game/d20/tacticalabilities.h,src/libs/game/attack.cpp,src/libs/resource/k2merge.cpp,src/libs/game/coopprogress.cpp,src/libs/game/gui/chargen.cpp,src/libs/game/d20/attributes.cpp}; SW5e (sw5e.com), Classes (Fighter, Scout, Operative 20th-level features) and Feats (ability capstone feats), as inspiration
commits: -
validation: GTest focused 47/47 + 10x repeat 120/120 + full suite 4355 passed (13 skipped, 0 failed); pytest 89/89; verify_prog1_live.py 5/5 + PNG screenshots inspected; SMOKE_FREE 32/32, SMOKE_STORY 24/24, FRIEND_SEAT 9/9; Challenger R3 VERDICT CLEAN
---

# [PROG-1] Non-Force Level 30-50 Capstones (SW5e Class Capstones and Ability Capstone Feats)

> **Approved by Ken, 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): greenlit as drafted. Each "Flag for Ken" and Open Decision below is settled as listed in #182's ruling comment: the drafted or recommended option, or SW5e's rule as written where none was drafted.

## Problem

FORCE-1 gives Force-capable characters capstones at level 30 (Force Lightsabers), 38 (Dark Regenerate, dark side) and 45 (Void Drain) through `tacticalabilities::abilitiesDue`. A Soldier, Scout or Scoundrel who never touches the Force gets nothing at those levels: in `abilitiesDue` every capstone sits inside the `forceCapable` branch. The level cap is 50 (`kCoopGuestLevelCap`), so non-Force characters have twenty levels with no milestone.

## Reconciliation

- **Exists, reused:** the capstone levels and grant path of FORCE-1 (`abilitiesDue`, called from `coopfree.cpp`, `coopprogress.cpp` and `gui/chargen.cpp`); own feat rows through `k2MergeOwnRows` / `ownRowIndex("feat", ...)`, the pattern of `K2M_GREY`; vanilla level-up feat selection (feat.2da `mincharlevel`, `minstr`, `mindex`, `minint`, `minwis` columns, which K1 feat.2da already has); the save types of `Creature::getSavingThrow`.
- **Already covered, not repeated:** non-Force heroes already get scaling combat bonuses (`attack.cpp` `isPureNonForceHero`: +1 main-hand attack from level 6, +2 + min(4, level/5) attack, +3 + level/2 damage, Force-save resolve; plan 2026-12-02 non-Force viability). KotOR's own iterative attacks reach four at base attack +16. So the extra-attack half of SW5e's Master of Combat is already present and is not added again.
- **Built on COMBAT-2 (SW5E-1, combat group):** save mapping, proficiency table (+6 from level 17, kept past 20), `RestKind::Short`, `ChargePool`, the own feat rows in merged and plain-KotOR modes.
- **Not duplicated:** the class capstones are feats, not a second ability system; no change to the FORCE-1 branch; COMBAT-6's class improvements (Scoundrel Steady Aim, Guardian Channel for FP, Scout Second Wind) are not repeated; luck effects that overlap PROG-2 (Destiny) and COMBAT-5's luck feats (SW5E-10) are noted below.

## Scope & Target Functions

- `tacticalabilities.cpp`: `abilitiesDue` gains the non-Force branch (or a sibling `nonForceCapstonesDue(attributes)` used by the same callers) returning the capstone feat rows due at 30, 38 and 45 when `forceCapable` is false.
- `k2merge.cpp`: nine own feat rows (three class capstones, six ability feats) through `k2MergeOwnRows` and COMBAT-2's standalone feat path (own feat rows exist only in merged mode today), strings from COMBAT-2's own-string range.
- `attributes.cpp` / `creature.cpp`: ability increases at grant; save bonuses in `getSavingThrow`; skill bonus in `getSkillValue`; graze damage and the per-round Scout bonus in `attack.cpp` `computeAttack`.
- `coopprogress.cpp`, `gui/chargen.cpp`: grant at level-up and send in `coopCharacterSheet` like other feats.

## Design & Contracts

SW5e's 20th-level capstones map to level 30, where FORCE-1 puts its first capstone. Conversions are COMBAT-2's: once per turn = once per 3 s round; short rest = `RestKind::Short` (120 s out of combat), held in a `ChargePool`; SW5e's raised ability maximum is dropped (KotOR has no 20 cap); save proficiency = SW5e proficiency bonus (+6 at these levels) on the mapped KotOR save (Strength and Constitution to Fortitude, Dexterity to Reflex, Intelligence, Wisdom and Charisma to Will); expertise doubles it.

**Level 30 class capstone** by the base class with the most levels among Soldier, Scout and Scoundrel (prestige levels do not count; a tie picks the lower `ClassType`):

- **Soldier, Master of Combat:** +2 Strength or Dexterity (the higher), +2 Constitution. The extra attack is already covered (see Reconciliation).
- **Scout, Foe Slayer:** +2 Strength or Dexterity, +2 Intelligence; once per round add the Intelligence modifier to one attack: to the roll if that turns a miss into a hit, otherwise to damage on a hit.
- **Scoundrel, Stroke of Luck:** +2 Dexterity, +2 Intelligence; the first missed attack after each recharge becomes a hit (short-rest recharge).

**Levels 38 and 45: one ability capstone feat each**, picked on the vanilla level-up feat page. Prerequisite: SW5e's ability 20 (base score, without items). Strength, Dexterity, Intelligence and Wisdom use feat.2da's own columns; Constitution and Charisma need an engine check because feat.2da has no column for them.

| SW5e feat (ability 20) | Kept | Dropped (reason) |
|---|---|---|
| Titan's Power (Str) | Fortitude +6; a missed melee attack still deals the Strength modifier | ignore two-handed (no animations for two-handed off-hand) |
| Blinding Agility (Dex) | Reflex +6; Dexterity to melee attack with any one-handed weapon | opportunity-attack disadvantage (KotOR has none) |
| Unnatural Resilience (Con) | Fortitude +6; healing on you never restores less than half level + Con modifier | death saves (none in KotOR) |
| Cunning Intellect (Int) | Will +6; +3 (half proficiency) to Computer Use, Demolitions, Repair, Security | downtime training |
| Exalted Awareness (Wis) | Will +6; hostiles within 18 m roll Stealth against you with disadvantage, where the engine rolls Stealth (verify) | illusion sense |
| Overwhelming Presence (Cha) | Will +6; allies within 9 m add your Charisma modifier to one Will save, short-rest recharge | the distract action |

**Who:** any non-Force character in the party, including companions, because it is a game rule ("no power the game would not give Carth" holds: the companion gets exactly what any character gets). The host grants and validates; guests receive feats through the character sheet.

## Open Decisions (Ken)

1. Whether ability capstone feats are also open to Force users (SW5e allows any character), or stay the non-Force milestone.
2. Stroke of Luck overlaps PROG-2 Destiny and COMBAT-5 luck feats: keep all, or let one replace another.
3. Whether a character who awakens to the Force after level 30 keeps the class capstone (proposed: yes, already earned).

## Acceptance Criteria

- A non-Force character reaching 30, 38 and 45 receives the class capstone and one ability feat pick each (when a prerequisite is met), in solo, as host and as guest, and keeps them across save, load and reconnect.
- Force-capable characters' capstones (FORCE-1) are unchanged.
- Each kept effect works as listed and matches on host and guest.

## Negative & Edge-Case Checks

- No ability at 20: the level-38 or 45 pick waits until one qualifies; nothing is granted silently.
- Granting twice (respec through `coopsandbox respec`, `set_level` up and down) never stacks the ability increase.
- The Scout bonus applies at most once per round; Stroke of Luck never fires twice before it recharges.
- Plain-KotOR mode shows the same feats as merged mode.

## Validation

- GTests: capstone selection by dominant class, prerequisite checks (including Con and Cha), save mapping, per-round and recharge limits, respec and level-down behaviour, own-row injection in both modes.
- After the engine change: `tools/smoke_reone.py` (free and story) and `tools/friend_seat_bot_check.py`; one hidden-game check per capstone at level 30+ via `coopsandbox set_level`.
