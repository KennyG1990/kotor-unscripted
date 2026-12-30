---
id: FORMS-3
title: Lightsaber and Force Forms Earned Through Training, With Initiate/Adept/Master Mastery
repo: kotor-unscripted
milestone: v0.9.0-physics-combat
status: Todo
labels: enhancement, combat, d20, persistence, multiplayer, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{src/libs/game/{d20/forms.cpp,gui/chargen.cpp,coopprogress.cpp,attack.cpp},include/reone/game/d20/forms.h}; KotOR II form progression (StrategyWiki, "KotOR II/Forms"); Star Wars Saga Edition Lightsaber Forms talent prerequisites; SW5e Lightsaber Forms (sw5e.com); SW5e (sw5e.com), Guardian class, Guardian Focus form archetypes, as inspiration
commits: -
validation: Pending
---

# [FORMS-3] Lightsaber and Force Forms Earned Through Training, With Initiate/Adept/Master Mastery

> **SW5e additions decided 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): Rank perks, party teachers and Open Decisions 5-7 are settled as listed in #182's ruling comment. Open Decisions 1-4 predate the survey and stay open.

## Problem

Forms are far too easy to get. `forms::formsDue` (`forms.cpp`) grants them automatically by Force-class level: Shii-Cho and Force Channel at level 1, Soresu at 2, a line form at 4, Makashi at 6, a line form at 8, Niman at 10 and a line form at 12. It is called on level-up from `chargen.cpp:349` and in co-op progression from `coopprogress.cpp:119`. Each form gives its full FORMS-1 effect the moment it is granted. Unmodded KotOR II was already stricter: the first form came at level 11, and the rest came from prestige classes and the Lost Jedi. Goal: forms take extensive training to learn and real mastery to use well.

## Scope & Target Functions

- `forms.cpp` / `forms.h`: retire `formsDue` as an automatic grant. Add a per-form record for each character (`unlocked`, `rank`, `trainingPoints`) and the rank-scaling rules.
- `gui/chargen.cpp`, `coopprogress.cpp`: stop granting forms on level-up and use the new unlock path.
- `attack.cpp` and the FORMS-1 effect hooks (deflection modifiers, Redirect Shot, Potency/Mastery multipliers, form defence and attack modifiers): scale by rank.
- Training sources: teachers (Jedi or Sith NPCs, holocrons) and the ARENA-1 Combat Holodeck as a practice ground. Also a party teacher: a party member (player, friend seat or the Player2 companion) who holds the form at Master (SW5E-4, see Design). Rank-trial duels use the existing host command `coopduel` (`coopgame.cpp`, non-lethal Free Mode duel), the same path `jedi.py` uses for its sparring trial.
- Persistence: store the per-form records with the character's save and send them to the other player in `coopCharacterSheet`, next to `activeForm`. The quick wheel's per-machine `UserSettings` is not a valid store for this.
- Player2 companion (`kotor_player2/`): the companion learns and ranks up under the same rules, through its own fights and training, so its forms come from what it has lived through.

## Design & Contracts

- **Unlock.** A form becomes usable only after (a) the character meets its requirements and (b) a training source teaches it. Requirements follow the Saga Edition style: base attack bonus, Weapon Focus / Weapon Specialization (Lightsaber), and earlier forms at a given rank (for example Vaapad needs Juyo Master; Jar'Kai needs Niman).
- **Party teachers (SW5E-4), proposed until Open Decision 2 is settled.** A character holding a form at Master can teach it to a party member who meets its requirements. Teaching satisfies (b) of **Unlock** and lets the teacher be the duelist for that student's rank trials. Both must be in the party, out of combat and within 9 m; the host validates rank, requirements and distance.
  - The player teaching the companion: one more row in the companion's menu, beside `jedi.py`'s lesson row. The companion may decline: the model decides `willing` from the conversation, as `jedi.resolve_lesson` does. No keyword rules.
  - The companion teaching the player: the player asks in the same menu; the companion may decline the same way. Its form rank comes from its own fights and trials.
  - Friend seat: offered and accepted through the existing remote menu; the host validates. A guest cannot teach itself.
  - Code lives where issue #155 puts it: engine rank data in the Claude-lane files above; companion teaching hooks in `kotor_player2/` ("FORMS-3 companion-training hooks", claimed once the open decisions are settled).
- **Ranks.**
  - Initiate: about half the bonuses (rounded down) and the full penalties.
  - Adept: the full KotOR II bonuses, plus the form's Adept perk where **Rank perks** lists one.
  - Master: the full bonuses plus a mastery perk. Proposals: Shien's Redirect Shot moves to Master; Juyo's extra attack moves to Master; Soresu at Master adds +2 deflection.
- **Rank perks (SW5E-2).** Each KotOR saber form gets SW5e's Guardian Focus archetype features: the 7th-level feature at Adept and the 15th-level feature at Master. Initiate gets none. Conversions are COMBAT-2's (SW5E-1, combat group): reactions use `tryConsumeReaction` (one per creature per 3 s round, shared with FORMS-4 Djem So and COMBAT-3's reactions, no chaining through `fromReaction`); short and long rests are `RestKind`; limited uses are `ChargePool`s; DC is 10 + level/2 + ability modifier; one SW5e force point = 5 KotOR FP. SW5e's "guardian level" is the character's Force-class level, capped at 20. KotOR has no reaction prompt, so the host fires each reaction automatically when its trigger occurs and the reaction is free.

| Form | Adept (SW5e 7th level) | Master (SW5e 15th level) |
|---|---|---|
| Shii-Cho | none: Unpredictable Motion needs opportunity attacks, which KotOR lacks | Sarlacc Sweep: reaction when a hostile comes within 1.5 m: one free melee attack; on a hit, another hostile within 1.5 m of the first takes the Str or Dex modifier (higher) as damage if the same roll would hit it |
| Makashi | none: Force-Empowered Reflexes (a second reaction) breaks COMBAT-2's one-reaction rule; Shatterpoint is information only | Glancing Blow: reaction when hit by an attacker the character can see: halve that hit's damage |
| Soresu | Circle of Shelter: reaction when the character or an ally within 1.5 m is hit while the character wields a melee weapon: +1d8 Defense against that attack, and half damage if it still hits; 3 uses, +1 at character levels 9, 13 and 17, long-rest `ChargePool` | Stand Against the Tide: reaction when a hostile misses the character in melee: it repeats the attack against the nearest other hostile in its reach (the host picks; SW5e lets the defender choose). Alternative: FORMS-3's +2 deflection proposal |
| Ataru | none: Hawk-Bat Swoop is wall-running and fall damage | Whirlwind Attack: action-bar row in COMBAT-2's own-row registry; the round's attacks become one attack against each hostile within 1.5 m, each rolled separately |
| Shien | none: Aggressive Negotiations is social | Redirect Shot moves to Master (FORMS-3's proposal, kept) and gains Precise Reflection: a redirected bolt that hits adds 1d8 per SW5e force point spent (5 FP each), up to the Guardian Focused Strikes cap by Force-class level (2d8 at 2, 3d8 at 5, 4d8 at 9, 5d8 at 13, 6d8 at 17) |
| Niman | Enlightenment: dropping a hostile to 0 HP with a Force power, or healing a downed ally with one, restores the higher of the Wis or Cha modifier (minimum 1) in SW5e points, x5 FP, not above maximum (KotOR has no temporary FP); short-rest `ChargePool` | Redirect: once per short rest, a hostile single-target Force power or ranged attack that would affect only the character and needs an attack roll or Reflex save is turned on another hostile within 9 m (new attack roll, or Reflex save at COMBAT-2's DC) |
| Juyo | Relentless: +33% move speed (SW5e's +10 ft on a 30 ft speed) during the first 3 s round of combat; the initiative half is dropped (the engine has no initiative roll) | Devastating Critical: a melee critical adds the Force-class level (max 20) to damage. Alternative: FORMS-3's proposal that the extra attack moves to Master |

- SW5e's 3rd-level "Way of the ..." stances are not used: KotOR forms already are persistent stances (FORMS-1, FORMS-2), and a second stance would need a new toggle or hotkey.
- Force forms (Channel, Potency, Affinity, Mastery) have no SW5e archetype and get no perks; Open Decision 4 is unchanged.
- The companion earns perks only through its own ranks, never by grant (survey row SW5E-2).
- **Training points.** Earned only for meaningful use of the active form: hits and deflections against hostiles of challenge level near or above the character's own, kills of such foes, and finished holodeck drills (capped per day so they cannot be farmed). Fights against trivial enemies earn nothing.
- **Rank trials.** Moving to Adept and to Master each needs a trial: a duel at a teacher or a holodeck scenario, so mastery is shown and not just counted.
- **Visibility.** The action-bar tooltip shows rank and progress; floating text announces a rank-up.
- **Enemies.** `chooseEnemyForm` keeps working. Enemies are treated as having a rank set by their level and are not tracked.
- **Co-op.** The host is the authority over ranks and points. Guests receive them in the character sheet; a guest cannot raise its own rank.

## Open Decisions

1. Pace: roughly how many real fights from unlock to Adept, and from Adept to Master.
2. Teachers: named NPCs on specific worlds, holocrons, the holodeck, or a mix.
3. Existing characters that already have forms from `formsDue`: keep them at Initiate, keep them at Adept, or remove them so they must be retrained.
4. Whether Force forms (Channel, Potency, Affinity, Mastery) follow the same training rules or stay tied to class and alignment as in KotOR II.
5. Juyo Master: SW5e's Devastating Critical, or FORMS-3's extra attack. Soresu Master: Stand Against the Tide, or +2 deflection.
6. Precise Reflection: the host spends FP automatically when a redirected bolt hits, or the dice are free.
7. Party teachers answer part of Open Decision 2. Limits: how many students one teacher may train at a time, and whether teaching costs the teacher anything.

## Acceptance Criteria

- A new Jedi knows no forms until taught. Unlocking, training and passing trials raises a form from Initiate to Adept to Master, and its effects scale accordingly.
- Ranks and points survive save/load and reconnect, and match on host and guest.
- Each form's Adept and Master perk works at that rank and not below it, on host and guest, and spends COMBAT-2's reaction where it is a reaction.
- A Master teacher in the party can unlock the form for an eligible student and run the student's trial through `coopduel`; the companion can accept or decline with Player2 answering.

## Negative & Edge-Case Checks

- Fights against trivial enemies, or repeated holodeck drills past the daily cap, earn no points.
- A guest cannot raise its own rank or points (the host rejects it).
- Old saves load and are migrated as decided in Open Decision 3.
- An Initiate form never gives more than the KotOR II bonus; penalties are never reduced below KotOR II values.
- An Initiate form never gives a perk; a perk that is a reaction never fires while the character's reaction is spent; other perks are unaffected.
- A teacher below Master, out of the party, in combat or farther than 9 m cannot teach; the host refuses.
- A declined lesson unlocks nothing and can be offered again later.
- The Whirlwind Attack row never appears for a character without Ataru at Master.

## Validation

- GTests: requirement checks, rank scaling of every FORMS-1 effect, point rules (trivial foe, daily cap), trials, migration of old saves, and character-sheet round-trip.
- Hidden-game 2-client check: train a form to Adept on the guest; the host agrees, and it survives a reconnect. Use Player2 (not a scripted stand-in) for the companion-training evidence.
- Friend checks after engine changes: `tools/smoke_reone.py` (free and story) and `tools/friend_seat_bot_check.py`.
- GTests: every perk at Initiate, Adept and Master; reaction sharing with Djem So; `ChargePool` refills; Whirlwind targeting.
- pytest: the teaching flow for player-to-companion and companion-to-player with Player2 answering (not a scripted stand-in).
