---
id: FORMS-4
title: Additional Lightsaber Forms From Star Wars Saga Edition and SW5e (Djem So, Vaapad, Jar'Kai, Sokan, and SW5e Candidates)
repo: kotor-unscripted
milestone: v0.9.0-physics-combat
status: Todo
labels: enhancement, combat, d20, networking, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{src/libs/game/d20/forms.cpp,include/reone/game/d20/forms.h,src/libs/resource/k2merge.cpp,include/reone/net/protocol.h,src/libs/game/gui/actionbar.cpp}; Star Wars Saga Edition, Lightsaber Forms talent tree (Jedi Academy Training Manual); SW5e Player's Handbook, Lightsaber Forms (sw5e.com/characters/customizationOptions/lightsaberForms)
commits: -
validation: Pending
---

# [FORMS-4] Additional Lightsaber Forms From Star Wars Saga Edition and SW5e

> **SW5e additions decided 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): Phase 2 is Vonil and Drallig, and Drallig's automatic 3 m hop is in. Phase 1 rank perks and the registry rows stand as drafted.

## Problem

The mod has KotOR II's seven lightsaber forms (Shii-Cho, Makashi, Soresu, Ataru, Shien, Niman, Juyo) and four Force forms. The Star Wars d20 books and the SW5e rules have more. Planned: extra forms, learned through FORMS-3 training. Trakata is excluded.

## Scope & Target Functions

- `forms.h` / `forms.cpp`: new form IDs, effects, visual specs, short names, requirements, and `chooseEnemyForm` entries. `isForm` / `isSaberForm` currently test one contiguous row range (`kShiiCho..kMastery`), so they must become a table lookup because new rows will not be contiguous.
- `k2merge.cpp` and FORMS-1's standalone injection: append new spells.2da rows (user type 6), icons and strings, in both merged and plain-KotOR modes, through COMBAT-2's registry (next bullet), which both modes already call.
- New form rows are added to COMBAT-2's shared own-row registry (spells.2da rows from 312 up, own strings from 48 up), not through a second appender. They share one `coopBuildVersion` bump with whichever COMBAT-2 block lands with them.
- `protocol.h`: the active form is sent in a 4-bit field (`kProgressFormMask = 0xF0`), and `decodeProgressForm` accepts values 1-11. Phase 1 adds four forms, which uses exactly 15 of the 16 values and leaves no room. Widen the field to a byte in a protocol revision, and bump `coopBuildVersion` once for this and any COMBAT-2 rows that land in the same build, so later forms do not need another wire change.
- `actionbar.cpp`: new forms list automatically once they are spells the leader knows (FORMS-2).

## Design & Contracts

**Phase 1: Saga Edition forms.** The KotOR versions are adapted to KotOR's round-based d20 combat. Proposals:

- **Djem So** (Form V, attacker's line): once per round, when hit by a melee attack, make a free counter-attack. Requires Shien Adept. "Once per round" is COMBAT-2's reaction (`Creature::tryConsumeReaction`, a 3 s window). Djem So shares that one reaction with COMBAT-3's Riposte, Return Fire and Parry, COMBAT-4's Defense and Equilibrium Mastery reactions, and FORCE-3's Aura of Protection. The counter-attack carries COMBAT-2's `fromReaction` flag, so it cannot trigger Redirect Shot or any other reaction.
- **Vaapad** (Form VII mastery): threat range +1 while active, without Juyo's defence penalty growing further. Requires Juyo Master, Weapon Focus and Weapon Specialization (Lightsaber), and base attack bonus +12. Canon treats Vaapad as risky to the user; a dark-side pull is optional.
- **Jar'Kai** (two blades): with a lightsaber in each hand, extra defence and doubled blaster-deflection bonus. Requires Niman.
- **Sokan** (mobility): more combat movement speed and defence while moving, plus a dodge against one melee attack per round. Requires Soresu Adept and Dexterity 14 or higher.

**Phase 1 rank perks (SW5E-2).** Each new form also follows FORMS-3's rank perks: SW5e's Guardian Focus 7th-level feature at Adept, 15th-level at Master, on top of the Saga-based effect above.

| Form | Adept (SW5e 7th level) | Master (SW5e 15th level) |
|---|---|---|
| Djem So | Reliable Vigor: when the d20 of a Fortitude save (SW5e's Strength saves; KotOR has none) is below the Force-class level, use the level; 3 uses, +1 at character levels 9, 13 and 17, long-rest `ChargePool` | the counter-attack adds half the higher of the Wis or Cha modifier (minimum +1) to its attack roll (SW5e's Djem So form effect). Brutal Strikes is dropped: it needs SW5e's Force-Empowered Strikes, which KotOR lacks |
| Vaapad | none: Punishing Charge moves the character without input, which the mod does not do, and KotOR Force powers mostly use saves, not ranged attack rolls | Their Power, My Strength: damage from a Force power is reduced by the Force-class level; 5 uses, +1 at level 17, short-rest `ChargePool` |
| Jar'Kai | Eye of the Storm: a melee critical restores one use of COMBAT-6's Guardian "Channel for Force points" pool if the character has that pool; otherwise nothing (KotOR has no Channel the Force) | Rising Whirlwind: action-bar row (COMBAT-2 registry); dash up to 9 m along the walkmesh with `stepWalkmeshPath` (`tacticalabilities.cpp`, the Force Step path), stopped by closed doors (`closedDoorBlocksSegment`); each hostile within 1.5 m of the path makes a Reflex save at COMBAT-2's DC or takes normal weapon damage, half on a success |
| Sokan | Unwavering Self: reroll one failed Fortitude or Reflex save (SW5e's Str, Dex and Con saves) through COMBAT-2's roll hook; once per long rest | Unwavering Self twice per long rest (SW5e's 15th level), plus Unhindered Charge: moving at least 3 m before a melee attack adds the Strength modifier to its damage |

**Phase 2: SW5e candidates, to choose from.** Paraphrased from SW5e, to be adapted:

- **Drallig:** reposition (leap away) when an enemy closes in.
- **Ishu:** free movement to stay beside an ally (fits co-op).
- **Vonil:** after you hit, a nearby ally gets an immediate attack on the same target (strong co-op fit).
- **Ysannanite:** shooting a blaster at close range without the usual penalty (saber and blaster hybrid).
- **Twilight:** briefly hidden from one adjacent enemy.
- **Trispzest:** advantage against frightened enemies.
- **Bakuuni Hand:** unarmed strikes and shoves alongside the blade.
- Aqinos is left out because it needs SW5e "tech powers", which KotOR does not have. Trakata is left out by decision.

**Overlaps found by the SW5e combat reconciliation (for the Phase 2 choice):**

- **Vonil** is the same move as COMBAT-3's Commander's Strike (an ally makes an immediate attack). Both use COMBAT-3's `grantAllyFreeAttack`, and the ally's attack spends the ally's reaction.
- **Ysannanite** ("no close-range blaster penalty") duplicates K2 Close Combat (`k2feats::closeCombatAttackBonus`, `closeProximityRangedBonus`). COMBAT-4 dropped Snapshot Style's same clause for this reason. Ysannanite needs a different effect or should be dropped.
- **Drallig** (leap away when an enemy closes in) reuses the walkmesh movement helper from FORCE-1 Force Step and COMBAT-1 Tactical Roll (`stepWalkmeshPath`, `closedDoorBlocksSegment`). There is no new movement code.
- **Trispzest** (advantage against frightened enemies) uses COMBAT-2's advantage rule and COND-1's Frightened mapping.
- **Ishu** (stay beside an ally) pairs with FORCE-3's aura radius. There is no interaction rule beyond normal movement.

**Phase 2 decision record (SW5E-24).** SW5e's base effect of each candidate, in KotOR terms, with what it would reuse. The choice is open; this replaces nothing until it is made.

| Candidate | SW5e base effect (paraphrased) | KotOR form and reuse | Fit |
|---|---|---|---|
| Vonil | after an attack, an ally within 1.5 m of the creature hit makes one weapon attack with its reaction | COMBAT-3 `grantAllyFreeAttack` (Overlaps list above) | recommended |
| Drallig | special reaction: when a creature enters or moves within reach, leap up to 3 m away | reaction hop of 3 m via `stepWalkmeshPath` (Overlaps list above). This moves the character without input, which Vaapad's row rules out; whether an automatic hop is acceptable is settled before Drallig is picked | recommended |
| Trispzest | once per round, advantage on a melee attack against a frightened creature | COMBAT-2 advantage plus COND-1 Frightened; no new mechanics | cheap third choice |
| Ishu | near an ally (4.5 m), move 3 m without provoking, ending beside the ally | KotOR has no opportunity attacks, so the base does almost nothing; its SW5e archetype's value is Amplified Auras, which needs FORCE-3 auras | only if FORCE-3 lands |
| Ysannanite | two-weapon fighting with a blaster; no penalty shooting next to an enemy | the second half duplicates K2 Close Combat (Overlaps list above); its archetype offers +1d8 on one ranged hit per round (11th level) and Phasestorm (strike up to six creatures within 9 m) | only if redesigned around the archetype |
| Twilight | hide from one adjacent enemy until the next turn or a hostile act | KotOR stealth is seen or unseen by everyone; per-viewer invisibility needs AI changes | not recommended |
| Bakuuni Hand | an unarmed strike alongside the blade; reaction shove when a creature closes in | KotOR has no shove or mixed saber-and-fist animation | not recommended |

The survey recommended Vonil, Ishu and Drallig. With the overlaps above, the evidence favours Vonil and Drallig, with Trispzest as the cheap third and Ishu tied to FORCE-3. Vonil/Ishu archetype Teamwork features (Takedown, Rebuttal) are dropped: they hang on SW5e's Help action, which KotOR lacks.

**Rules for every new form:** the same Initiate/Adept/Master scaling and training rules as FORMS-3. Rules text from the books is paraphrased, never copied.

## Acceptance Criteria

- Djem So, Vaapad, Jar'Kai and Sokan can be taught, trained and used. Their effects work, appear in the action bar with icons and names, show stance auras, and sync between host and guest.
- The active-form field carries every form ID without loss, and old builds are refused cleanly by the version check.

## Negative & Edge-Case Checks

- Jar'Kai gives nothing unless a lightsaber is in each hand.
- Djem So's counter-attack cannot trigger itself or chain with Shien's Redirect Shot.
- Unknown or out-of-range form IDs from the network decode to "no form" without crashing.
- Plain KotOR (no `--k2game`) gets the new rows through the standalone injection, which reads COMBAT-2's registry.
- Djem So and COMBAT-3 Riposte never both trigger in the same 3 s round.
- If Vonil and Commander's Strike are both available, an ally makes at most one granted attack per round.
- Their Power, My Strength reduces only Force-power damage, never below 0, and spends a use only when it reduces something.
- Rising Whirlwind never passes a closed door or leaves the walkmesh; it uses no reaction.
- Unwavering Self never re-rolls a die that a COMBAT-5 luck re-roll already changed (one luck-type re-roll per die).
- Eye of the Storm never creates a pool the character does not have.

## Validation

- GTests: each new form's effect, requirement checks, the widened field's encode/decode round-trip including invalid values, and table-based `isForm`.
- Hidden-game 2-client check: one character in each new form, auras and floating text match on both clients; look at the captured frames before reporting.
- Friend checks after engine changes: `tools/smoke_reone.py` (free and story) and `tools/friend_seat_bot_check.py`.
