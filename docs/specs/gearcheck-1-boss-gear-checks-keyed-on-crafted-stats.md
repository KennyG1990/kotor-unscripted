---
id: GEARCHECK-1
title: Boss Gear Checks Keyed on Crafted Stats (Tiered Bosses, Lethal Checks, New SW5e-Inspired Crafted Wards)
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: In Progress
labels: enhancement, combat, raids, crafting, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/{flashpoint.py,mmo_krayt.py,mmo_raids.py,mmo_transit.py,world_director/{catalog.py,world_events.py,combat_loop.py},crafting/{catalog.py,rules_forging.py,mgr_synthesis.py,mgr_repair.py}}; kotor-coop/engine/src/libs/game/{coopfree.cpp,object/creature.cpp,effect/{frightened.h,poison.cpp}}; docs/research/2026-12-10-sw5e-survey.md; docs/research/2026-12-10-krayt-raid-references.md; SW5e (sw5e.com) enhanced-item properties and resistances, numbers only; Ken's ruling, 2026-12-11
commits: -
validation: Pending
---

# [GEARCHECK-1] Boss Gear Checks Keyed on Crafted Stats

## Problem

Boss tiers require specific crafted defenses. See #207.


Today every boss is beaten by numbers alone. Bosses scale their HP by group size, and only two things are gated:
- level, for some raids;
- raid attunement, the entry key.

No boss mechanic asks what a player is wearing. In the krayt hunt on 2026-12-11, four players in starter kits got the krayt to about 6,200 of 90,000 HP in 30 minutes. Only time beat them, not their gear.

## Reconciliation

What already exists (survey of 2026-12-11):

- **One gear check already works end to end.**
  - The crafted Mind Ward essence (`crafting/catalog.py`, `mind_ward`) forges as ItemProperty 24, Immunity: Mind Spells.
  - Worn, it becomes an immunity effect on the player (`Creature::appendEquippedItemEffects`).
  - The engine's immunity test (`Creature::hasEffectImmunity`) then returns true.
  - The same path already forges immunity to poison, fear, paralysis, slow, stun and critical hits (`coopfree.cpp` immunity allowlist).
- **Saves:**
  - Armour and implants forge save bonuses; planet sets add +1 to all saves (not yet applied in the engine).
  - `getSavingThrow` adds them up, capped at +20.
  - COMBAT-2 gives the engine-scale DC, `sw5e::saveDC` (10 + level/2 + mod).
- **Seeing gear:** the `inventory` op already reports every equipped item's crafted properties (`customProps`: property id, subtype, value). Python can tell what a player wears today.
- **Telling crafted gear apart:** the crafted ledger records each item's quality tier, crystal grade, catalyst and core.
  - Quality tiers: Standard, Fine, Superior, Masterwork.
  - Crystal grades: Novice to Ancient.
  - Catalysts include the Krayt Dragon Pearl.
  - Cores: t1 Frontier, t2 Enclave, t3 Star Forge.
- **Boss mechanics to hang checks on:**
  - the telegraph and cadence engines (RAID-3);
  - soaks;
  - `aoe_resolve`, which already answers who was hit, saved and frightened.
- **Gates:** the level gate (`mmo_transit.py`) and raid attunement (`mmo_raids.py`, which needs a t2 or t3 core).

Gaps this spec fills:

1. **`aoe_resolve` ignores immunity.** Fear and venom hit immune players. Push has no check. There is no mind-affecting effect, and no typed damage that resistance and reduction can cut.
2. **The engine's own Frightened and Poison effects skip their immunity check.**
3. **No op reports a player's saves, immunities and resistances together.**
4. **No recipe forges damage resistance.** The forge refuses immunity to knockdown and sleep.
5. **No boss has a gear check, and no boss tier names the gear it expects.** Leviathan and the Enclave flashpoint are not even level-gated.
6. **Starter and vendor gear are not kept out of the checks.**

## Decisions (Ken, 2026-12-11)

All five recommended options were accepted.

1. **A failed check kills.** The check's attack kills an unprotected player outright. It is always telegraphed about 3 s ahead (a world cue, then a marking). Protected players take a small hit or none.
2. **Only crafted gear passes.** Only properties forged from an essence, catalyst or core count. Retail, vendor and dropped items never pass a check, even with the same property. Starter kits can never pass.
3. **Players learn from the world's voice, never a command:**
   - a lore NPC and the raid's news warn of the boss's threat beforehand;
   - the first cast's world cue names the threat;
   - the forge's item description names what a ward answers.
4. **Each tier's wards drop from the tier below.** Their essences, catalysts or cores drop from the bosses one tier down, so players climb by crafting.
5. **The Player2 companion follows the same rules.** Without the ward it dies to the check like anyone. Its feelings show only in talk, and it never refuses to fight or steers combat.
6. **Two crafted immunities at most per character.** Ken's separate ruling; see Design & Contracts.

## Design & Contracts

### Boss tiers (proposed)

| Tier | Gear the tier expects | Bosses |
|---|---|---|
| I, Fine | Fine-tier crafted gear (Q 550+); 1 check | World bosses below level 30; Leviathan (Saul Karath, Malak); Enclave flashpoint (Archon Vaelor) |
| II, Superior | Superior-tier crafted gear (Q 720+), t2 core; 2 checks | Level 30+ world bosses; Star Forge (level 20 or 50); EVENT-1 commanders |
| III, Masterwork | Masterwork-tier crafted gear (Q 850+) with raid catalysts; 3 checks | Ravager (Nihilus); Trayus (Sion, Traya); the krayt hunt |
| IV, Legendary | Masterwork plus a t3 core; 4 checks | Revan (Twin Revans, Revan Reborn); hard-mode secret Revan |

- **Quality tier is not checked directly.** Only the check stats (below) decide who lives. The tier column says which crafting the wards need: a ward essence only takes on an item of that tier or better.
- **Numbers are not touched.** A boss's HP and damage scaling stay as they are.

### Checks (the kinds)

Each check is one boss ability with a telegraph. It reads one gear stat per player and splits them into the protected and the unprotected.

| Check | Gear stat | Lethal ability (examples) |
|---|---|---|
| Mind | Immunity: Mind Spells (Mind Ward) | Traya's Mind Shatter; Revan's Dominate; Iziz Inquisitor |
| Toxin | Immunity: Poison (new Antitoxin Filter) | The krayt's Saliva and venom; the Sewer Alpha Rancor's bile |
| Terror | Immunity: Fear (new Steadfast Core) | The krayt's Frightful Presence; Dread Lord of Korriban |
| Stasis | Immunity: Paralysis or Stun (new Stasis Dampener) | Star Forge Malak's Stasis Field (built); the Elder Dxun Zakkeg's Paralysing Bellow (built); Sith Base Commander |
| Void | Force resistance >= DC (Force Conduit, robes) | Nihilus's Force Hunger; Sion's Pain Wave |
| Element | Typed damage resistance (new Insulated, Thermal and Heat-Sink Weaves) | Revan's Dark Lightning (electrical); Malak's Plasma Vent (fire, built); Storm Sovereign's Lightning Tempest (electrical, built) and Firestorm (fire, built) |
| Resolve | A save total >= the check DC | Twin Revans' Force Crush (Fortitude); Nihilus's Wound (Will) |
| Precision | Immunity: Critical Hits (new Crit Plating) | Elder Dxun Zakkeg's Goring Charge (built; the Arena Champion never spawns, #273) |

- **Resolve checks have no die roll.** They compare the save total with the tier's threshold, so the result is gear, not luck. Rolling against `sw5e::saveDC` does not work at level 50: it gives 40 and up, but the engine caps save modifiers at +20.
- **Setting the thresholds:** they are set in Phase 1 from measured level-50 save totals (`gear_profile`), in starter kits and in forged gear. The threshold for each tier is:
  - above what a class's starter save reaches;
  - within reach of forged save bonuses, planet sets and implants.
- **Measured 2026-12-11** (`tools/gearcheck_resolve_measure.py`, hidden game): level-50 starter saves differ by class
  by 16 to 18 points on each save. Will runs from 17 (Soldier) to 35 (Consular); Fortitude from 16 (Scoundrel) to 32
  (Weapon Master). A forged item adds at most +4, and two forged items stack. No single threshold on the total is
  above every starter save and within reach of every class, so the threshold rule waits for Ken's pick on #270:
  read the crafted save bonus instead of the total, or set a threshold on the total.
- **Each boss names its checks** in one table, so the ladder is data, not code.

### Two crafted immunities at most (Ken's ruling, 2026-12-11)

A character may carry at most two crafted immunities.

- **The cap is per character:** a character benefits from at most **two kinds of immunity from crafted items**, counted across everything they wear.
- **Duplicates don't count twice:** two items that both give Mind immunity still count as one kind.
- **Which two count:** the first two kinds in equipment-slot order are active. Any further crafted immunity is **dormant**: it is still on the item, but does nothing until another crafted immunity is taken off.
- **The forge** refuses to put a third immunity on one item.
- **Other sources are not capped:** immunity from Force powers, feats and vanilla items doesn't count toward the two.
- **Effect on the design:** a group cannot cover every check alone. Each player brings at most two wards, so a tier III fight (three checks) or tier IV fight (four checks) needs players to split the wards between them, or the group to plan who survives which check.
- **Engine:** `Creature::hasEffectImmunity` applies the cap, so every check, area effect and poison or fear effect obeys it.
- **`gear_profile`** reports `crafted_immunities` (active) and `dormant_immunities`.

### New crafted wards (SW5e-inspired numbers, no SW5e text)

New essences in `crafting/catalog.py`, on the same forge path as Mind Ward:

- **Antitoxin Filter:** immunity to poison. Armour and implants.
- **Steadfast Core:** immunity to fear. Armour and robes.
- **Stasis Dampener:** immunity to paralysis, plus stun at Masterwork. Armour and implants.
  - Built 2026-12-11 as `stasis_dampener`, paralysis only; the Masterwork stun rider is not built yet. It answers
    Darth Malak's Stasis Field (Star Forge, tier II) and drops from world bosses of level 10 and up (tier I);
    GEARCHECK-2 (#271) decides what bosses below 10 check.
- **Crit Plating:** immunity to critical hits. Armour.
  - Built 2026-12-11 as `crit_plating` (bound on pickup, drops from world bosses of level 10 and up). It answers the
    Elder Dxun Zakkeg's Goring Charge (401dxn, level 38, tier II). The Mandalorian Arena Champion was the example,
    but `BOSS_BY_ZONE` puts him in 402dxn, a safe HQ where world bosses never spawn (#273).
- **Insulated, Thermal and Heat-Sink Weaves:** damage resistance 10 or 15 against electrical, cold or fire. Armour and robes. SW5e's resistance halves damage; on KotOR's scale a flat 10 or 15 cuts a check's hit to survivable.
  - Built 2026-12-11: the Insulated Weave (`insulated_weave`, electrical 10; the forge's damage resistance tops out
    at 10, so the weaves are 10). It answers the Shattered Storm Sovereign's Lightning Tempest (901mal, level 42,
    tier II) and drops from world bosses of level 10 and up.
  - Built 2026-12-11: the Heat-Sink Weave (`heat_sink_weave`, fire 10), the same way. It answers Darth Malak's
    Plasma Vent (Star Forge stage 3, the Flame check), his second check beside the Stasis Field, so Malak has the
    two checks tier II asks for. When one of a boss's checks fires, the others wait at least 10 s
    (`run_spaced_checks`), so two lethal checks never share a warning.
  - Built 2026-12-11: the two tier II world bosses got their second checks, also from tier II wards. The Elder Dxun
    Zakkeg's Paralysing Bellow is a Stasis check (40 s into the fight, after the Goring Charge). The Shattered Storm
    Sovereign's Firestorm is a Flame check (45 s in, after the Lightning Tempest). Every tier II boss now runs two
    checks.
  - The Thermal Weave waits until a boss checks cold, so no ward drops that no fight needs.
- **Void-Warded Weave:** Force resistance 22. Armour and robes, from tier III materials.
  - Proposed as robes only. Every robe needs Jedi Defense (`baseitems.2da` reqfeat0 = 55 in both games), so a
    robes-only weave would leave every non-Jedi without an answer to a Void check; it fits armour too (for Ken to
    confirm on #270).
  - Built 2026-12-11 as `void_weave`. Force resistance does not stack (the engine counts the best), so the weave's
    22 takes the place of a robe's own 18 rather than being refused, and it needs no extra property slot.

Each new essence drops only from the tier below's bosses (proposal 4a), or comes from dismantling an item that carries it. All are bind-on-pickup (RAID-2) except dismantle results.

### Engine (each op does nothing unless called)

- **`aoe_resolve` honours immunity:**
  - fear: Fear immunity;
  - venom: Poison immunity;
  - knockdown: already does;
  - stun: Stun immunity.
- **New `aoe_resolve` effects:**
  - `mind:<secs>`: dominate or stun unless the player is Mind-immune.
  - `typed:<damagetype>:<amount>`: a `DamageEffect`, so resistance and reduction apply.
  - `check:<kind>:<dc>`: the generic lethal check. It answers `protected[]` and `unprotected[]`.
    - Built: `check:<immunity>` (mind, poison, fear and the rest) and, for the Void check,
      `check:force_resistance:<dc>`. The Void check reads `Creature::gearCheckForceResistance`: the best Force
      resistance from crafted gear and non-item sources (a Force power, a feat), less every decrease. A retail item's
      Force resistance still protects in play but never passes a check; such a player is named in `uncrafted[]`.
    - Built 2026-12-11 for the Element check: `check:resist:<type>:<n>` (acid, cold, electrical, fire, sonic, ion,
      blaster, dark_side, light_side). It reads `Creature::gearCheckDamageResistance`: the best resistance to that
      type, as damage takes it, from crafted gear and non-item sources. Damage-resistance feats are left out.
    - Built 2026-12-11 for the Resolve check: `check:save:<fortitude|reflex|will>:<dc>`, no die roll. It reads
      `Creature::gearCheckSavingThrow`: the full save total, without the save bonuses and penalties of retail items.
  - `shocked:<secs>`: the effect Revan's Dark Lightning already sends, which does nothing today.
- **`FrightenedEffect` and `PoisonEffect`:** check immunity on apply, as the others do.
- **New `gear_profile <id>` op:** returns the player's Fortitude, Reflex and Will totals, immunities, damage resistance and reduction by type, Force resistance, and which crafted items supply each. The host uses it for checks and for the warnings; admins can read it.
  - `check_force_resistance` (built 2026-12-11) is the Force resistance a Void check reads; `force_resistance` stays
    the total from every source.
  - `check_damage_resistance` and `check_saves` (built 2026-12-11) are what Element and Resolve checks read;
    `damage_resistance` and `saves` stay the totals from every source.
- **The forge allowlist adds immunity to knockdown and sleep.** Recipes add damage resistance.

### Python

- **New `kotor_player2/boss_checks.py`:**
  - the tier table;
  - per-boss check lists;
  - `resolve_check(daemon, kind, players, …)`, which asks `gear_profile` or uses `aoe_resolve check:`;
  - the crafted-only filter (proposal 2a), which reads the crafted ledger by `craftId`.
- **Hooked into each boss's ability tables:** world bosses (`combat_loop.py`), raids (`flashpoint.py` action tables) and the krayt (`mmo_krayt.py`).
  - World bosses (built 2026-12-11): `world_director/boss_gear_checks.py` lists which world bosses run which checks
    (`WORLD_BOSS_CHECKS`). The combat loop ticks it while its boss lives and resets it when the boss dies. A boss's
    checks start when its fight does: the boss is below full health with a living player within 20 m. The threat is
    named once per boss life; the timers restart when the fight breaks off. A test keeps every listed boss in a zone
    that spawns world bosses.
- **Warnings and cues** go through GUIDE-4's world voice: plain lines for players, raw lines for admins.
- **The level gate** covers Leviathan and the Enclave flashpoint (tier I).

### Companion and friend path

- **Same rules for everyone:** checks treat the Player2 companion and a friend's character like any player (proposal 5a). Nothing new in the engine's guest code.
- **No player commands.**

## Scope & Target Functions

- Engine (`coopfree.cpp`): `aoe_resolve`'s effect parser and its handling of immune players, new `gear_profile` op, immunity allowlist. `effect/frightened.h` and `effect/poison.cpp`: immunity on apply.
- `crafting/catalog.py`: new essences; `rules_forging.py`: tier floors for ward essences. `mgr_repair.py` and the raid loot tables: drop sources.
- New `kotor_player2/boss_checks.py`. `flashpoint.py`, `mmo_krayt.py`, `world_director/combat_loop.py` and `world_events.py`: check abilities per boss. `mmo_transit.py`: tier I level gates.

## Acceptance Criteria

- **Starter gear loses:** in a hidden game, a group in starter kits dies to the first check of every tier.
- **The right gear survives:** the same group with the crafted wards survives the checks.
- **Each check reads exactly its stat:** a Mind-immune player still dies to a Toxin check without the Antitoxin Filter.
- **Two crafted immunities at most:** a player wearing three crafted immunity kinds is protected by the first two in slot order only. Taking one off wakes the dormant one.
- **Retail and vendor items never pass a check,** even with the same property (proposal 2a).
- **Warnings come first:** every check has a world cue and a telegraph before it lands, and the admin log shows who was protected.
- **No commands:** players learn what a fight needs without a command.

## Negative & Edge-Case Checks

- A dead or downed player is skipped. A player who joins mid-fight is checked at the next cast.
- Unequipping a ward mid-fight makes the player unprotected at the next check.
- Immunity from a Force power or feat, not gear, counts as gear does. One example is the Force Immunity feats.
- Plot and boss creatures are never targets of their own checks.
- Friend co-op without the Persistent Galaxy is untouched; all ops do nothing unless called.

## Validation

- **GTests:** `aoe_resolve` immunity skips, `check:` protected and unprotected splits, `gear_profile` contents, Frightened and Poison immunity.
- **Python tests:** the tier table, per-boss check lists, the crafted-only filter and the essence drop ladder.
- **Hidden games** with Player2 test players: one boss per tier, fought twice, once in starter kits and once in crafted wards. Look at the frames before reporting.
- **Friend checks after engine changes:** smoke (free and story) and the friend-seat check.
