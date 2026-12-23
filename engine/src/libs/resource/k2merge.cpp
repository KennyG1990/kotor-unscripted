/*
 * Copyright (c) 2026 The reone project contributors
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <https://www.gnu.org/licenses/>.
 */

#include "reone/resource/k2merge.h"

#include <optional>

#include "reone/resource/container/erf.h"
#include "reone/resource/container/folder.h"
#include "reone/resource/container/keybif.h"
#include "reone/resource/exception/notfound.h"
#include "reone/resource/presentationresources.h"
#include "reone/system/fileutil.h"
#include "reone/system/logutil.h"

namespace reone {

namespace resource {

static constexpr char kDeletedCell[] = "****";

static std::string lowerAscii(std::string value) {
    for (auto &ch : value) {
        if (ch >= 'A' && ch <= 'Z') {
            ch = static_cast<char>(ch - 'A' + 'a');
        }
    }
    return value;
}

const std::vector<TwoDAMergeRule> &k2MergeRules() {
    using K = TwoDAMergeKind;
    static const std::vector<TwoDAMergeRule> kRules {
        // Feats, Force powers and classes: K2 extends K1 row for row.
        {"feat", K::IndexAligned, {"name", "description"}, {}},
        {"spells", K::IndexAligned, {"name", "spelldesc"}, {"impactscript"}},
        {"classes", K::IndexAligned, {"name", "plural", "lower", "description"}, {}},
        // Per-level tables: K1 stops at 20 rows, K2 goes to 50.
        {"featgain", K::IndexAligned, {}, {}},
        {"classpowergain", K::IndexAligned, {}, {}},
        {"cls_spgn_jedi", K::IndexAligned, {}, {}},
        {"cls_atk_1", K::IndexAligned, {}, {}},
        {"cls_atk_2", K::IndexAligned, {}, {}},
        {"cls_atk_3", K::IndexAligned, {}, {}},
        {"cls_st_cm_drd", K::IndexAligned, {}, {}},
        {"cls_st_ex_drd", K::IndexAligned, {}, {}},
        {"cls_st_jedi_c", K::IndexAligned, {}, {}},
        {"cls_st_jedi_g", K::IndexAligned, {}, {}},
        {"cls_st_jedi_s", K::IndexAligned, {}, {}},
        {"cls_st_minion", K::IndexAligned, {}, {}},
        {"cls_st_scndrl", K::IndexAligned, {}, {}},
        {"cls_st_scout", K::IndexAligned, {}, {}},
        {"cls_st_soldier", K::IndexAligned, {}, {}},
        {"acbonus", K::IndexAligned, {}, {}},
        // Same rows; K2 adds the prestige classes' columns.
        {"skills", K::IndexAligned, {"name", "description"}, {}},
        // The 51-row table (level 50). Its first 20 rows equal K1's; K1's
        // 21st is the "cannot reach level 21" cap.
        {"exptable", K::K2Wins, {}, {}},
        // Prestige classes' saving throws.
        {"cls_st_techspec", K::K2Only, {}, {}},
        {"cls_st_jweapmas", K::K2Only, {}, {}},
        {"cls_st_jmaster", K::K2Only, {}, {}},
        {"cls_st_jwatch", K::K2Only, {}, {}},
        {"cls_st_sithmar", K::K2Only, {}, {}},
        {"cls_st_sithlord", K::K2Only, {}, {}},
        {"cls_st_sithass", K::K2Only, {}, {}},
        // K2 inserted rows among K1's: matched by label.
        // Scripts pass the row label (VFX_IMP_FORCE_BODY_I is 9011), so K2's
        // appended rows keep their labels.
        {"visualeffects", K::LabelMatched, {}, {}, true},
        {"effecticon", K::LabelMatched, {"description", "namestrref"}, {}},
        // Lightsaber crystals (upgrade bench).
        {"upcrystals", K::IndexAligned, {}, {}},
        // Base items (K1 0..91, K2 appends 92..103 including advanced/upgradable archetypes).
        {"baseitems", K::IndexAligned, {"name"}, {}},
        // K2 crafting and breakdown (upgrade bench).
        {"itemcreate", K::K2Only, {"name"}, {}},
        {"chemicalcreate", K::K2Only, {"name"}, {}}};
    return kRules;
}

const std::vector<std::string> &k2MergeOwnStrings() {
    static const std::vector<std::string> kStrings {
        "Grey",
        "Prerequisites: Prestige class, taken while neutral\n\n"
        "Revan walked the path of the light and the path of the dark, and came "
        "back to stand between them. A character who takes a prestige class "
        "while holding the balance of the Force gains +1 to all saving throws "
        "for as long as they stay neutral.",
        // Standalone K1 / shared Form strings (indices 2..23, resolved via kOwnStrRefFlag)
        "Form I: Shii-Cho",
        "Determination (+1 Attack, +3 Defense vs flankers, +0 vs primary target).",
        "Form II: Makashi",
        "Contention (+3 Attack & +3 Damage vs lightsaber wielders, +2 Force Saves, -2 Blaster Deflect).",
        "Form III: Soresu",
        "Resilience (+2 Defense vs target, +2 Blaster Deflect, high-margin Redirect Shot, -1 Crit Threat).",
        "Form IV: Ataru",
        "Aggression (+3 Defense vs target, +1 Crit Threat, -2 vs flankers, -2 Blaster Deflect).",
        "Form V: Shien",
        "Perseverance (+2 Attack, +2 Blaster Deflect, passive Redirect Shot damage, +1 Crit Mult, -5 Defense).",
        "Form VI: Niman",
        "Moderation (+1 Attack, +1 Defense, +1 Force Saves, 30% in-combat Force regen).",
        "Form VII: Juyo",
        "Ferocity (+1 Extra Attack, +4 Crit Confirm, -4 Force Saves, -2/-4 Defense, -2 Blaster Deflect).",
        "Force Channel",
        "Flow (+0.5 Force regen bonus, +2 Saves vs Force powers).",
        "Force Potency",
        "Intensity (+30% Force power damage, +20% Force point cost).",
        "Force Affinity",
        "Equilibrium (60% in-combat Force regen rate).",
        "Force Mastery",
        "Dominion (+30% Force power damage, 2x buff duration, -2 enemy Force saves, +20% FP cost, -4 own Force saves).",
        // Wave 2 COMBAT-1 & FORCE-1 runtime ability strings (indices 24..47, resolved via kOwnStrRefFlag)
        "Tactical Roll",
        "Evade 3.5m along clear walkmesh, gaining +4 Reflex and +2 Dodge Defense for 2.5s (6s CD).",
        "Suppressing Fire",
        "Fire a 50 deg ranged cone volley dealing blaster damage, -50% Move Speed and -3 Attack for 6s (8s CD).",
        "Sundering Strike",
        "Deliver an armor-rending strike dealing weapon damage and -4 Defense (non-stacking) for 8s (8s CD).",
        "Taunt & Rallying Cry",
        "Taunt foes within 10m (diminishing on bosses) and grant allies Temp HP and +2 Saves for 10s (12s CD).",
        "Tutaminis",
        "Absorb 65% of incoming Energy/Force damage for 4s and convert half into bounded Force Points (20 FP, 14s CD).",
        "Force Pull",
        "Pull a non-boss target toward melee range along clear walkmesh; bosses resist and take threat (15 FP, 8s CD).",
        "Force Repulse",
        "Unleash a 6.5m radial Force shockwave blasting enemies away with wall-slam physics (30 FP, 12s CD).",
        "Force Step",
        "Phase dash up to 7m along clear walkmesh toward your facing or target (15 FP, 10s CD).",
        "Battle Strike",
        "Channel combat focus for +3 Attack and bonus Blaster/Energy weapon damage for 8s (15 FP, 10s CD).",
        "Force Lightsabers",
        "Lv 30 Capstone: summon up to 3 orbiting floating lightsabers that strike foes for 12s (45 FP, 30s CD).",
        "Dark Regenerate",
        "Lv 38 Dark Capstone: cheat lethal death once within 10s at 25% HP with Undying Rage (50 FP, 45s CD).",
        "Void Drain",
        "Lv 45 Capstone: drain HP and Force Points from up to 3 nearby foes to restore your own (55 FP, 25s CD).",
        // Wave 3 COMBAT-3 SW5e Maneuver Pack strings (indices 48..67, resolved via kOwnStrRefFlag)
        "Commander's Strike",
        "Forfeit your next attack round so an ally within 9m uses their reaction to strike (+1 superiority die damage).",
        "Distracting Blow",
        "Arm your next landed hit (3s) to add a superiority die to damage and give the next ally attack Advantage for 6s.",
        "Trip Attack",
        "Arm your next landed hit (3s) to add a superiority die to damage; Large-or-smaller targets save Fortitude or fall.",
        "Pushing Attack",
        "Arm your next landed hit (3s) to add a superiority die to damage; Large-or-smaller targets save Fortitude or slide 4.5m.",
        "Menacing Attack",
        "Arm your next landed hit (3s) to add a superiority die to damage; targets save Will or become Frightened for 6s.",
        "Sweeping Attack",
        "Arm your next landed melee hit (3s) to cleave another foe within 1.5m for superiority die damage on beat Defense.",
        "Penetrating Shot",
        "Arm your next landed ranged hit (3s) to pierce up to 2 foes within 4.5m behind target for superiority die damage.",
        "Riposte",
        "Ready stance: when a melee foe misses you, spend your reaction and 1 die to counterstrike (+die damage).",
        "Return Fire",
        "Ready stance (ranged): when a ranged foe misses you, spend your reaction and 1 die to fire back (+die damage).",
        "Parry",
        "Ready stance: when hit in melee, spend your reaction and 1 die to reduce damage by the die + maneuver modifier.",
        // COMBAT-5: SW5e Luck & Leadership Feats (indices 68..79)
        "Lucky",
        "Prerequisites: Level 4. Gain 3 luck points per long rest; auto-spends to reroll a failed hostile save or turn away an incoming critical threat.",
        "Bountiful Luck",
        "Prerequisites: Level 4, Lucky. When an ally within 9m rolls a natural 1, spend your reaction and 1 luck point so they reroll (6s luck lockout).",
        "Inspiring Leader",
        "Prerequisites: Charisma 13. Out of combat, grant up to 6 allies within 9m temporary HP (Level + Cha mod), once per rest per ally.",
        "Galvanizing Presence",
        "Once per short or long rest, purge Fear, Horror, and Confusion from yourself and up to Cha mod allies within 10m.",
        "Snappy Interjection",
        "Once per short or long rest, use your reaction to grant an ally within 10m Advantage on their first save vs crowd control.",
        "Fanatic",
        "Prerequisites: Level 4. A critical hit or kill grants 1 bonus attack per round; any creature dropping to 0 HP within 9m grants 1d4 + Con mod Temp HP.",
        // COMBAT-4: SW5e Fighting Styles, Masteries & Active Rows (indices 80..105)
        "Great Weapon Style",
        "Two-handed melee weapon damage dice treat rolls below the SW5e threshold as that threshold (d4:2, d6:2, d8:3, d10:4, d12:5).",
        "Dual Wield Style",
        "Add your full Strength modifier (instead of half) to damage dealt with off-hand melee weapons.",
        "Duelist Style",
        "Unlocks Duelist Feint (contest vs target for Advantage). While wielding a single 1H weapon with empty off-hand, reroll a missed attack once per round.",
        "Snapshot Style",
        "Blaster damage dice against targets within 9m use the SW5e minimum roll threshold (d4:2, d6:2, d8:3, d10:4, d12:5).",
        "Defense Style",
        "Unlocks Defense Mark (6s on foe within 9m, medium/heavy armor): reduce its damage by half Str/Con mod (min 1); Advantage on saves vs forced movement.",
        "Equilibrium Style",
        "Unlocks Equilibrium Mark (6s on foe within 9m, light/no armor): +half Dex mod (min +1) Defense & Reflex vs it; Advantage on saves vs forced movement.",
        "Great Weapon Mastery",
        "Prerequisites: Level 4, Great Weapon Style. Melee crit/kill grants 1 bonus attack per round; once per round repeat a missed 2H melee attack for Str mod kinetic damage.",
        "Dual Wield Mastery",
        "Prerequisites: Level 4, Dual Wield Style. Your off-hand weapon counts as balanced/light for two-weapon fighting attack penalties.",
        "Defense Mastery",
        "Prerequisites: Level 4, Defense Style. In medium/heavy armor, reduce weapon damage taken by PB (min 1) and use reaction when hit in melee to shove 3m (Fort save).",
        "Equilibrium Mastery",
        "Prerequisites: Level 4, Equilibrium Style. In light/no armor, use reaction when a weapon hit beats Defense by less than PB to turn it into a miss (not on nat 20).",
        "Duelist Feint",
        "Feint a foe within melee/mark range (Dex/Cha vs Wis): win to gain Advantage on your next single-weapon attack within 6s.",
        "Defense Mark",
        "Mark an enemy within 9m for 6s (medium/heavy armor): reduce damage from that enemy by half better of Str/Con mod (min 1).",
        "Equilibrium Mark",
        "Mark an enemy within 9m for 6s (light/no armor): gain +half Dex mod (min +1) Defense and Reflex saves against that enemy.",
        // FORCE-2: SW5e Co-op Force Powers (indices 106..115)
        "Rescue",
        "Universal Power (Lv 2, 15 FP): Pull one ally within 9m to a free spot within 1.5m of you along a clear walkable path. Living allies spend their reaction; downed allies may be pulled without a reaction.",
        "Share Life",
        "Light Side Power (Lv 3, 20 FP): Take 4d8 unreduced damage (stopping at 1 HP) to heal a non-droid ally within 9m for twice the damage you took.",
        "Sense Shatterpoint",
        "Universal Power (Lv 2, 15 FP, Concentration 6s): Focus on one enemy within 9m; your next two attacks against them have Advantage.",
        "Reveal Shatterpoint",
        "Universal Power (Lv 5, 30 FP, Concentration 30s): Target within 18m makes a Will save. On failure, you gain Advantage vs it and it has Disadvantage vs you; on success, Advantage on your next attack only.",
        "Beacon of Hope",
        "Light Side Power (Lv 3, 20 FP, Concentration 30s): Allies within 9m gain Advantage on Will saves and receive maximum healing from Force healing, Share Life, and medpacs.",
        // FORCE-3: SW5e Guardian Auras & Protection Guard (indices 116..131, resolved via kOwnStrRefFlag)
        "Aura of Conquest",
        "Guardian Aura (Passive, Lv 3+): Enemies within aura (3m/4.5m/9m) frightened of you start each round with 4 Slowed levels (root) and take psychic damage equal to half your Guardian level.",
        "Aura of Conviction",
        "Guardian Aura (Passive, Lv 3+): You and allies within your aura (3m/4.5m/9m) gain Advantage on saving throws against Fear and Mind-Affecting effects.",
        "Aura of Hatred",
        "Guardian Aura (Passive, Lv 3+): You and allies within your aura (3m/4.5m/9m) add your Charisma modifier (minimum +1) to their first main-hand melee weapon damage roll each round.",
        "Aura of Presence",
        "Guardian Aura (Passive, Lv 3+): You and allies within your aura (3m/4.5m/9m) add your Wisdom modifier to all saving throws (does not stack with Battle Meditation or Force Valor).",
        "Aura of Protection",
        "Guardian Aura (Passive, Lv 3+): Gain Guardian Guard to designate an ally. Once per round while within aura and ready, spend your reaction to take their incoming damage unreduced instead.",
        "Aura of Vigor",
        "Guardian Aura (Passive, Lv 3+): At the start of each round, you and allies within your aura (3m/4.5m/9m) gain temporary HP equal to the higher of your Wisdom or Charisma modifier (min 1).",
        "Aura of Warding",
        "Guardian Aura (Passive, Lv 3+): You and allies within your aura (3m/4.5m/9m) take half damage from Force powers (does not stack with other halving effects).",
        "Guardian Guard",
        "Instant Action (Aura of Protection): Designate one co-op ally within 18m to guard. Once per round inside your aura, your reaction redirects their incoming hit to you unreduced.",
        // FORCE-4: SW5e Force-Empowered Casting strings (indices 132..147, resolved via kOwnStrRefFlag)
        "Distant Power",
        "Force-Empowered Casting (+5 FP): double the range of your next Force power; touch-range powers reach 9 m.",
        "Extended Power",
        "Force-Empowered Casting (+5 FP): double the duration of your next Force power lasting 30 s or longer.",
        "Heightened Power",
        "Force-Empowered Casting (+15 FP): one target makes its first saving throw against your next Force power with Disadvantage.",
        "Quickened Power",
        "Force-Empowered Casting (+10 FP): cast your next non-instant Force power instantly without using your combat round.",
        "Twinned Power",
        "Force-Empowered Casting (+5 FP x power level, +5 for 0-FP): your next single-target non-self Force power hits a second target in range.",
        "Lingering Power",
        "Force-Empowered Casting (+15 FP): after concentration breaks on your next concentration Force power, its effects last 6 s more.",
        "Refocused Power",
        "Force-Empowered Casting (+10 FP, combinable): spend your reaction to automatically pass one failed concentration save.",
        "Seeking Power",
        "Force-Empowered Casting (+10 FP, combinable): re-roll one missed attack roll on a Force power that makes an attack roll.",
        // PROG-1: Non-Force Level 30-50 Class Capstones & SW5e Ability Capstone Feats (indices 148..165, resolved via kOwnStrRefFlag)
        "Master of Combat",
        "Soldier Capstone (Lv 30, Non-Force): Permanently gain +2 Strength (or Dexterity, whichever is higher) and +2 Constitution. Retained even if you later awaken to the Force.",
        "Foe Slayer",
        "Scout Capstone (Lv 30, Non-Force): Permanently gain +2 Strength (or Dexterity, whichever is higher) and +2 Intelligence. Once per round, add your Intelligence modifier to turn one miss into a hit or add it to damage on a hit.",
        "Stroke of Luck",
        "Scoundrel Capstone (Lv 30, Non-Force): Permanently gain +2 Dexterity and +2 Intelligence. Once per short or long rest, turn one missed attack roll into a hit (one roll hook per die).",
        "Titan's Power",
        "Ability Capstone (Lv 38+, Str 20): Gain +6 (+proficiency) to Fortitude saves, and a missed melee attack still deals damage equal to your Strength modifier.",
        "Blinding Agility",
        "Ability Capstone (Lv 38+, Dex 20): Gain +6 (+proficiency) to Reflex saves, and add your Dexterity modifier to melee attack rolls with any one-handed melee weapon.",
        "Unnatural Resilience",
        "Ability Capstone (Lv 38+, Con 20): Gain +6 (+proficiency) to Fortitude saves, and healing effects on you never restore less than half your level plus your Constitution modifier.",
        "Cunning Intellect",
        "Ability Capstone (Lv 38+, Int 20): Gain +6 (+proficiency) to Will saves and +3 (half proficiency) to Computer Use, Demolitions, Repair, and Security.",
        "Exalted Awareness",
        "Ability Capstone (Lv 38+, Wis 20): Gain +6 (+proficiency) to Will saves, and hostile creatures within 18 m roll Stealth against you with Disadvantage.",
        "Overwhelming Presence",
        "Ability Capstone (Lv 38+, Cha 20): Gain +6 (+proficiency) to Will saves, and once per short or long rest an ally within 9 m may add your Charisma modifier to turn a failed Will save into a pass.",
        // COMBAT-6: Class Improvements (indices 166..171, resolved via kOwnStrRefFlag)
        "Steady Aim",
        "Scoundrel Improvement (Lv 3, Instant): If you have not moved in the last 3 s, your next attack within 3 s has Advantage and you cannot move for 3 s (once per round).",
        "Channel for Force Points",
        "Guardian Improvement (Lv 3, Instant): Spend one Channel use (proficiency bonus per long rest) to restore 10 Force Points. Refused at full Force Points.",
        "Second Wind",
        "Scout Improvement (Lv 3): Once per short or long rest, remove 1 Exhaustion level and gain 1d10 + Scout level Temporary Hit Points.",
        // PROG-2: SW5e Destiny action-bar rows (indices 172..175, resolved via kOwnStrRefFlag)
        "Call on Destiny",
        "Destiny Point (No Action, 6 s window): Target yourself for Advantage on your next attack or save; an enemy for Disadvantage on its next attack or save; or an ally within 1.5 m to take their next incoming hit instead.",
        "Destiny: Channel Force",
        "Destiny Point (No Action, Force Users, 6 s window): Spend your Destiny Point to restore 10 Force Points.",
        // ALIGN-1: SW5e Alignment Boons action-bar rows (indices 176..179, resolved via kOwnStrRefFlag)
        "Lay On Hands",
        "Light Side Boon (Tier V, 1/Long Rest): Restore half of a living ally's maximum Hit Points within 9 m.",
        "Recovery",
        "Dark Side Boon (Tier V, 1/Long Rest): Restore half of your maximum Hit Points.",
        // GEAR-1: Tech Gadget Framework strings (indices 180..189, resolved via kOwnStrRefFlag)
        "Jump Jet",
        "Wrist Gadget (Lv 1, 2 Tech Pts, Slot 2): Thruster dash along clear walkmesh toward your facing (1.5 m x Int mod + 1.5 m per Overcharge level; 8 s CD).",
        "Wire Tow",
        "Wrist Gadget (Lv 2, 3 Tech Pts, Concentration): Ranged touch attack dealing 2d10 kinetic damage (+1d10 per Overcharge level) and pulling target up to 7.5 m (10 s CD).",
        "Overload",
        "Wrist Gadget (Lv 1, 2 Tech Pts): 4.5 m electrical pulse dealing 2d6 ion damage (+1d6 per Overcharge level) and pushing 3 m on a failed Reflex save (8 s CD).",
        "Kolto Dispenser",
        "Wrist Gadget (Lv 2, 3 Tech Pts, Concentration 30 s): 1.5 m mist healing non-droid allies for 1d6 (+1d6 per Overcharge level) every 3 s up to 1 + Int mod times (12 s CD).",
        "Target Lock",
        "Wrist Gadget (Lv 1, 2 Tech Pts, Concentration 30 min): Mark one hostile target within 28 m so your weapon hits deal +1d6 bonus damage (6 s CD).",
        "Leonine Agility",
        "Cathar Species Trait: Double movement speed for 3 s; recharges after standing still for 3 s.",
        "Aggressive",
        "Species Trait (Tusken, Aqualish): Surge toward a hostile target at double movement speed for 3 s (3 s CD).",
        "Ink Cloud",
        "Quarren Species Trait: Expel a 3 m blinding cone (Fortitude save or Blinded for 6 s; Proficiency bonus uses per long rest).",
        "Fearsome Roar",
        "Tusken Species Trait: Unleash a terrifying roar at nearby foes (Will save vs Fear for 6 s; once per long rest).",
        // RACE-6: Selkath activated trait strings (indices 198..199, resolved via kOwnStrRefFlag)
        "Venomous Claws",
        "Selkath Species Trait: Slash a melee target for 1d4 + Str/Dex claw damage; target makes a Fortitude save or suffers Poison over 12 s (1/Short Rest)."};
    return kStrings;
}

const std::vector<OwnTwoDARow> &k2MergeOwnRows() {
    static const std::vector<OwnTwoDARow> kRows {
        {"feat",
         "K2M_GREY",
         {{"label", "K2M_GREY"},
          {"name", std::to_string(kOwnStrRefFlag | 0)},
          {"description", std::to_string(kOwnStrRefFlag | 1)},
          {"icon", "I_empathy01"},
          {"allclassescanuse", "0"},
          {"constant", "FEAT_K2M_GREY"},
          {"pips", "1"}}}};
    return kRows;
}

const TwoDAMergeRule *findK2MergeRule(const std::string &table) {
    auto key = lowerAscii(table);
    for (const auto &rule : k2MergeRules()) {
        if (rule.table == key) {
            return &rule;
        }
    }
    return nullptr;
}

static int findColumn(const std::vector<std::string> &columns, const std::string &name) {
    auto key = lowerAscii(name);
    for (size_t i = 0; i < columns.size(); ++i) {
        if (lowerAscii(columns[i]) == key) {
            return static_cast<int>(i);
        }
    }
    return -1;
}

/// A row label that is a plain non-negative decimal number.
static std::optional<int> parseNumericLabel(const std::string &label) {
    if (label.empty() || label.size() > 9) {
        return std::nullopt;
    }
    int value = 0;
    for (char ch : label) {
        if (ch < '0' || ch > '9') {
            return std::nullopt;
        }
        value = value * 10 + (ch - '0');
    }
    return value;
}

static bool isBlankCell(const std::string &value) {
    return value.empty() || value == kDeletedCell;
}

static std::string flagStrRef(const std::string &value) {
    if (isBlankCell(value)) {
        return value;
    }
    try {
        size_t used = 0;
        int strRef = std::stoi(value, &used);
        if (used != value.size() || strRef < 0) {
            return value;
        }
        return std::to_string(toK2StrRef(strRef));
    } catch (const std::exception &) {
        return value;
    }
}

static std::string prefixScript(const std::string &value) {
    if (isBlankCell(value) || isK2ScriptName(value)) {
        return value;
    }
    return std::string(kK2ScriptPrefix) + lowerAscii(value);
}

static bool contains(const std::vector<std::string> &names, const std::string &name) {
    auto key = lowerAscii(name);
    return std::any_of(names.begin(), names.end(), [&key](const auto &value) {
        return lowerAscii(value) == key;
    });
}

// A K2 row rewritten for the merged table: strrefs flagged, scripts
// prefixed, and laid out in the merged column order.
static std::vector<std::string> convertK2Row(
    const TwoDA &k2,
    int k2Row,
    const std::vector<std::string> &mergedColumns,
    const TwoDAMergeRule &rule) {

    std::vector<std::string> values(mergedColumns.size());
    const auto &k2Columns = k2.columns();
    const auto &k2Values = k2.rows()[k2Row].values;
    for (size_t column = 0; column < mergedColumns.size(); ++column) {
        int k2Column = findColumn(k2Columns, mergedColumns[column]);
        if (k2Column < 0) {
            values[column] = kDeletedCell;
            continue;
        }
        std::string value = k2Values[k2Column];
        if (contains(rule.strRefColumns, mergedColumns[column])) {
            value = flagStrRef(value);
        } else if (contains(rule.scriptColumns, mergedColumns[column])) {
            value = prefixScript(value);
        }
        values[column] = std::move(value);
    }
    return values;
}

// A K1 row laid out in the merged column order: K1's own cells, then K2's
// cells of the same K2 row for the columns only K2 has.
static std::vector<std::string> convertK1Row(
    const TwoDA &k1,
    int k1Row,
    const TwoDA &k2,
    int k2Row,
    const std::vector<std::string> &mergedColumns,
    const TwoDAMergeRule &rule) {

    std::vector<std::string> values = k1.rows()[k1Row].values;
    values.resize(mergedColumns.size(), kDeletedCell);
    size_t k1ColumnCount = k1.columns().size();
    if (k2Row < 0) {
        return values;
    }
    const auto &k2Values = k2.rows()[k2Row].values;
    for (size_t column = k1ColumnCount; column < mergedColumns.size(); ++column) {
        int k2Column = findColumn(k2.columns(), mergedColumns[column]);
        if (k2Column < 0) {
            continue;
        }
        std::string value = k2Values[k2Column];
        if (contains(rule.strRefColumns, mergedColumns[column])) {
            value = flagStrRef(value);
        }
        values[column] = std::move(value);
    }
    return values;
}

std::shared_ptr<TwoDA> mergeTwoDA(
    const TwoDA *k1,
    const TwoDA &k2,
    const TwoDAMergeRule &rule,
    TwoDAMergeMap &map) {

    map = TwoDAMergeMap();
    map.k2Rows = k2.getRowCount();

    if (!k1 || rule.kind == TwoDAMergeKind::K2Only || rule.kind == TwoDAMergeKind::K2Wins) {
        std::vector<TwoDA::Row> rows;
        rows.reserve(k2.rows().size());
        for (int row = 0; row < k2.getRowCount(); ++row) {
            rows.push_back(TwoDA::newRow(k2.rows()[row].label, convertK2Row(k2, row, k2.columns(), rule)));
            map.k2ToMerged.push_back(row);
        }
        map.k1Rows = k1 ? k1->getRowCount() : 0;
        map.mergedRows = static_cast<int>(rows.size());
        map.appendedRows = std::max(0, map.mergedRows - map.k1Rows);
        return std::make_shared<TwoDA>(k2.columns(), std::move(rows));
    }

    map.k1Rows = k1->getRowCount();

    std::vector<std::string> columns = k1->columns();
    for (const auto &column : k2.columns()) {
        if (findColumn(columns, column) < 0) {
            columns.push_back(column);
        }
    }

    std::vector<TwoDA::Row> rows;
    rows.reserve(std::max(k1->rows().size(), k2.rows().size()));
    map.k2ToMerged.assign(k2.rows().size(), -1);

    if (rule.kind == TwoDAMergeKind::IndexAligned) {
        for (int row = 0; row < k1->getRowCount(); ++row) {
            int k2Row = row < k2.getRowCount() ? row : -1;
            rows.push_back(TwoDA::newRow(k1->rows()[row].label, convertK1Row(*k1, row, k2, k2Row, columns, rule)));
            if (k2Row >= 0) {
                map.k2ToMerged[k2Row] = row;
                const auto &k1Label = k1->rows()[row].label;
                const auto &k2Label = k2.rows()[k2Row].label;
                int k1LabelColumn = findColumn(k1->columns(), "label");
                int k2LabelColumn = findColumn(k2.columns(), "label");
                std::string left = k1LabelColumn >= 0 ? k1->rows()[row].values[k1LabelColumn] : k1Label;
                std::string right = k2LabelColumn >= 0 ? k2.rows()[k2Row].values[k2LabelColumn] : k2Label;
                if (lowerAscii(left) != lowerAscii(right)) {
                    ++map.labelMismatches;
                }
            }
        }
        for (int row = k1->getRowCount(); row < k2.getRowCount(); ++row) {
            rows.push_back(TwoDA::newRow(k2.rows()[row].label, convertK2Row(k2, row, columns, rule)));
            map.k2ToMerged[row] = static_cast<int>(rows.size()) - 1;
            ++map.appendedRows;
        }
    } else {
        // LabelMatched: the "label" column when there is one, else the row
        // label.
        int k1LabelColumn = findColumn(k1->columns(), "label");
        int k2LabelColumn = findColumn(k2.columns(), "label");
        auto labelOf = [](const TwoDA &table, int column, int row) {
            return lowerAscii(column >= 0 ? table.rows()[row].values[column] : table.rows()[row].label);
        };
        std::map<std::string, int> k1ByLabel;
        for (int row = 0; row < k1->getRowCount(); ++row) {
            k1ByLabel.emplace(labelOf(*k1, k1LabelColumn, row), row);
        }
        std::vector<int> k2ForK1(k1->rows().size(), -1);
        for (int row = 0; row < k2.getRowCount(); ++row) {
            auto label = labelOf(k2, k2LabelColumn, row);
            auto it = isBlankCell(label) ? k1ByLabel.end() : k1ByLabel.find(label);
            if (it != k1ByLabel.end() && k2ForK1[it->second] < 0) {
                k2ForK1[it->second] = row;
                map.k2ToMerged[row] = it->second;
            }
        }
        for (int row = 0; row < k1->getRowCount(); ++row) {
            rows.push_back(TwoDA::newRow(k1->rows()[row].label, convertK1Row(*k1, row, k2, k2ForK1[row], columns, rule)));
        }
        // Row labels in use; with idsAreRowLabels an appended K2 row keeps
        // its own label unless it is taken, and then gets the next free one.
        std::set<int> usedLabels;
        int nextFree = 0;
        if (rule.idsAreRowLabels) {
            for (int row = 0; row < k1->getRowCount(); ++row) {
                if (auto label = parseNumericLabel(k1->rows()[row].label)) {
                    usedLabels.insert(*label);
                }
            }
            for (int row = 0; row < k2.getRowCount(); ++row) {
                if (auto label = parseNumericLabel(k2.rows()[row].label)) {
                    nextFree = std::max(nextFree, *label + 1);
                }
            }
            if (!usedLabels.empty()) {
                nextFree = std::max(nextFree, *usedLabels.rbegin() + 1);
            }
            // Shared rows: a K2 id means K1's row.
            for (int row = 0; row < k2.getRowCount(); ++row) {
                auto k2Label = parseNumericLabel(k2.rows()[row].label);
                int merged = map.k2ToMerged[row];
                if (!k2Label || merged < 0) {
                    continue;
                }
                if (auto k1Label = parseNumericLabel(k1->rows()[merged].label)) {
                    map.k2LabelToMerged[*k2Label] = *k1Label;
                }
            }
        }
        for (int row = 0; row < k2.getRowCount(); ++row) {
            if (map.k2ToMerged[row] >= 0) {
                continue;
            }
            std::string label = std::to_string(rows.size());
            if (rule.idsAreRowLabels) {
                auto k2Label = parseNumericLabel(k2.rows()[row].label);
                int merged = k2Label && usedLabels.count(*k2Label) == 0 ? *k2Label : nextFree++;
                if (!k2Label || merged != *k2Label) {
                    ++map.relabelledRows;
                }
                usedLabels.insert(merged);
                if (k2Label) {
                    map.k2LabelToMerged[*k2Label] = merged;
                }
                label = std::to_string(merged);
            }
            rows.push_back(TwoDA::newRow(std::move(label), convertK2Row(k2, row, columns, rule)));
            map.k2ToMerged[row] = static_cast<int>(rows.size()) - 1;
            ++map.appendedRows;
        }
    }

    map.mergedRows = static_cast<int>(rows.size());
    return std::make_shared<TwoDA>(std::move(columns), std::move(rows));
}

void K2MergedTwoDAs::clear() {
    _merged.clear();
    _maps.clear();
    _ownRows.clear();
    _missing.clear();
    _k1.clear();
    _k2.clear();
}

const std::vector<OwnSpellRowDef> &ownSpellRegistry() {
    static const std::vector<OwnSpellRowDef> kSpells {
        {kOwnSpellStartRow + 0, "SW_TACTICAL_ROLL", 24, 25, "ip_f_spd_01", "1", "0", "0", "P", "0", "0", nullptr},
        {kOwnSpellStartRow + 1, "SW_SUPPRESSING_FIRE", 26, 27, "ip_f_brst_01", "1", "0", "1", "L", "0", "350", nullptr},
        {kOwnSpellStartRow + 2, "SW_SUNDERING_STRIKE", 28, 29, "ip_f_arm_01", "1", "0", "1", "T", "0", "300", nullptr},
        {kOwnSpellStartRow + 3, "SW_TAUNT_RALLY", 30, 31, "ip_f_val_01", "1", "0", "0", "P", "0", "0", nullptr},
        {kOwnSpellStartRow + 4, "SW_TUTAMINIS", 32, 33, "ip_f_shld_01", "1", "20", "0", "P", "0", "0", nullptr},
        {kOwnSpellStartRow + 5, "SW_FORCE_PULL", 34, 35, "ip_f_res_01", "1", "15", "1", "M", "0", "300", nullptr},
        {kOwnSpellStartRow + 6, "SW_FORCE_REPULSE", 36, 37, "ip_f_aura_01", "1", "30", "0", "P", "0", "300", nullptr},
        {kOwnSpellStartRow + 7, "SW_FORCE_STEP", 38, 39, "ip_f_spd_01", "1", "15", "0", "M", "0", "0", nullptr},
        {kOwnSpellStartRow + 8, "SW_BATTLE_STRIKE", 40, 41, "ip_f_med_01", "1", "15", "0", "P", "0", "0", nullptr},
        {kOwnSpellStartRow + 9, "SW_FORCE_LIGHTSABERS", 42, 43, "ip_f_lght_01", "1", "45", "0", "P", "0", "0", nullptr},
        {kOwnSpellStartRow + 10, "SW_DARK_REGENERATE", 44, 45, "ip_f_heal_01", "1", "50", "0", "P", "0", "0", nullptr},
        {kOwnSpellStartRow + 11, "SW_VOID_DRAIN", 46, 47, "ip_f_mnd_01", "1", "55", "1", "M", "0", "350", nullptr},
        // COMBAT-3: SW5e Maneuver Pack (rows 312..321)
        {kOwnSpellWave3StartRow + 0, "SW_COMMANDERS_STRIKE", 48, 49, "ip_f_val_01", "1", "0", "0", "M", "0", "0", nullptr},
        {kOwnSpellWave3StartRow + 1, "SW_DISTRACTING_BLOW", 50, 51, "ip_f_arm_01", "1", "0", "0", "P", "0", "0", nullptr},
        {kOwnSpellWave3StartRow + 2, "SW_TRIP_ATTACK", 52, 53, "ip_f_res_01", "1", "0", "0", "P", "0", "0", nullptr},
        {kOwnSpellWave3StartRow + 3, "SW_PUSHING_ATTACK", 54, 55, "ip_f_aura_01", "1", "0", "0", "P", "0", "0", nullptr},
        {kOwnSpellWave3StartRow + 4, "SW_MENACING_ATTACK", 56, 57, "ip_f_mnd_01", "1", "0", "0", "P", "0", "0", nullptr},
        {kOwnSpellWave3StartRow + 5, "SW_SWEEPING_ATTACK", 58, 59, "ip_f_lght_01", "1", "0", "0", "P", "0", "0", nullptr},
        {kOwnSpellWave3StartRow + 6, "SW_PENETRATING_SHOT", 60, 61, "ip_f_brst_01", "1", "0", "0", "P", "0", "0", nullptr},
        {kOwnSpellWave3StartRow + 7, "SW_RIPOSTE", 62, 63, "ip_f_spd_01", "1", "0", "0", "P", "0", "0", nullptr},
        {kOwnSpellWave3StartRow + 8, "SW_RETURN_FIRE", 64, 65, "ip_f_brst_01", "1", "0", "0", "P", "0", "0", nullptr},
        {kOwnSpellWave3StartRow + 9, "SW_PARRY", 66, 67, "ip_f_shld_01", "1", "0", "0", "P", "0", "0", nullptr},
        // COMBAT-5: SW5e Leadership Instant Rows (rows 322..323)
        {kOwnSpellCombat5StartRow + 0, "SW_INSPIRING_LEADER", 72, 73, "ip_f_val_01", "1", "0", "0", "P", "0", "0", nullptr},
        {kOwnSpellCombat5StartRow + 1, "SW_GALVANIZING_PRESENCE", 74, 75, "ip_f_res_01", "1", "0", "0", "P", "0", "0", nullptr},
        // COMBAT-4: SW5e Fighting Style Instant Rows (rows 324..326)
        {kOwnSpellCombat4StartRow + 0, "SW_DUELIST_FEINT", 100, 101, "ip_f_spd_01", "1", "0", "1", "S", "0", "0", nullptr},
        {kOwnSpellCombat4StartRow + 1, "SW_DEFENSE_MARK", 102, 103, "ip_f_shld_01", "1", "0", "1", "S", "0", "0", nullptr},
        {kOwnSpellCombat4StartRow + 2, "SW_EQUILIBRIUM_MARK", 104, 105, "ip_f_aura_01", "1", "0", "1", "S", "0", "0", nullptr},
        // FORCE-2: SW5e Co-op Force Powers (rows 327..331)
        {kOwnSpellForce2StartRow + 0, "SW_RESCUE", 106, 107, "ip_push", "1", "15", "0", "S", "0", "0", "0x1101", "2", "-", "5", "3", "3"},
        {kOwnSpellForce2StartRow + 1, "SW_SHARE_LIFE", 108, 109, "ip_heal", "1", "20", "0", "S", "0", "0", "0x1401", "3", "G", "9", "5", "6"},
        {kOwnSpellForce2StartRow + 2, "SW_SENSE_SHATTERPOINT", 110, 111, "ip_mind", "1", "15", "1", "S", "0", "0", "0x1012", "2", "-", "5", "3", "3"},
        {kOwnSpellForce2StartRow + 3, "SW_REVEAL_SHATTERPOINT", 112, 113, "ip_mastermind", "1", "30", "1", "L", "0", "0", "0x1012", "5", "-", "17", "9", "11"},
        {kOwnSpellForce2StartRow + 4, "SW_BEACON_OF_HOPE", 114, 115, "ip_aura", "1", "20", "0", "P", "0", "0", "0x2301", "3", "G", "9", "5", "6"},
        // FORCE-3: Guardian Guard instant row (row 332; granted by SW_AURA_PROTECTION)
        {kOwnSpellForce3StartRow + 0, "SW_GUARDIAN_GUARD", 130, 131, "ip_f_shld_01", "1", "0", "0", "L", "0", "0", "0x1101", "1", "-", nullptr, nullptr, nullptr},
        // FORCE-4: Force-Empowered Casting Action Bar toggle rows (rows 333..340, userType=7)
        {kOwnSpellForce4StartRow + 0, "SW_EMPOWER_DISTANT", 132, 133, "ip_f_res_01", "7", "0", "0", "P", "0", "0", nullptr},
        {kOwnSpellForce4StartRow + 1, "SW_EMPOWER_EXTENDED", 134, 135, "ip_f_med_01", "7", "0", "0", "P", "0", "0", nullptr},
        {kOwnSpellForce4StartRow + 2, "SW_EMPOWER_HEIGHTENED", 136, 137, "ip_f_mnd_01", "7", "0", "0", "P", "0", "0", nullptr},
        {kOwnSpellForce4StartRow + 3, "SW_EMPOWER_QUICKENED", 138, 139, "ip_f_spd_01", "7", "0", "0", "P", "0", "0", nullptr},
        {kOwnSpellForce4StartRow + 4, "SW_EMPOWER_TWINNED", 140, 141, "ip_f_lght_01", "7", "0", "0", "P", "0", "0", nullptr},
        {kOwnSpellForce4StartRow + 5, "SW_EMPOWER_LINGERING", 142, 143, "ip_f_aura_01", "7", "0", "0", "P", "0", "0", nullptr},
        {kOwnSpellForce4StartRow + 6, "SW_EMPOWER_REFOCUSED", 144, 145, "ip_f_val_01", "7", "0", "0", "P", "0", "0", nullptr},
        {kOwnSpellForce4StartRow + 7, "SW_EMPOWER_SEEKING", 146, 147, "ip_f_brst_01", "7", "0", "0", "P", "0", "0", nullptr},
        // COMBAT-6: Class Improvements (`spells.2da` rows 341..343)
        {kOwnSpellCombat6StartRow + 0, "SW_STEADY_AIM", 166, 167, "ip_f_brst_01", "1", "0", "0", "P", "0", "0", "0x1801", "1", "-", nullptr, nullptr, nullptr},
        {kOwnSpellCombat6StartRow + 1, "SW_CHANNEL_FORCE_POINTS", 168, 169, "ip_f_med_01", "1", "0", "0", "P", "0", "0", "0x1801", "1", "-", nullptr, nullptr, nullptr},
        {kOwnSpellCombat6StartRow + 2, "SW_SECOND_WIND", 170, 171, "ip_f_heal_01", "1", "0", "0", "P", "400", "1000", "0x1401", "1", "-", nullptr, nullptr, nullptr},
        // PROG-2: SW5e Destiny action-bar rows (`spells.2da` rows 344..345)
        {kOwnSpellProg2StartRow + 0, "SW_CALL_ON_DESTINY", 172, 173, "ip_f_val_01", "1", "0", "0", "P", "0", "0", "0x1801", "1", "-", nullptr, nullptr, nullptr},
        {kOwnSpellProg2StartRow + 1, "SW_DESTINY_CHANNEL_FORCE", 174, 175, "ip_f_med_01", "1", "0", "0", "P", "0", "0", "0x1801", "1", "-", nullptr, nullptr, nullptr},
        // ALIGN-1: SW5e Tier V Alignment Boons (`spells.2da` rows 346..347)
        {kOwnSpellAlign1StartRow + 0, "SW_ALIGN_LAY_ON_HANDS", 176, 177, "ip_f_heal_01", "1", "0", "0", "S", "0", "0", "0x1401", "1", "G", nullptr, nullptr, nullptr},
        {kOwnSpellAlign1StartRow + 1, "SW_ALIGN_RECOVERY", 178, 179, "ip_f_heal_01", "1", "0", "0", "P", "0", "0", "0x1401", "1", "E", nullptr, nullptr, nullptr},
        // GEAR-1: Forged Wrist Gadgets (`spells.2da` rows 348..352; category keeps companionbrain inert)
        {kOwnSpellGear1StartRow + 0, "GADGET_JUMP_JET", 180, 181, "ip_f_spd_01", "6", "0", "0", "P", "0", "0", nullptr, "1", "-", nullptr, nullptr, nullptr, "1"},
        {kOwnSpellGear1StartRow + 1, "GADGET_WIRE_TOW", 182, 183, "ip_f_res_01", "6", "0", "1", "M", "0", "0", "0x8000", "2", "-", nullptr, nullptr, nullptr, "0"},
        {kOwnSpellGear1StartRow + 2, "GADGET_OVERLOAD", 184, 185, "ip_f_lght_01", "6", "0", "1", "S", "0", "0", "0x8000", "1", "-", nullptr, nullptr, nullptr, "0"},
        {kOwnSpellGear1StartRow + 3, "GADGET_KOLTO_DISPENSER", 186, 187, "ip_f_heal_01", "6", "0", "0", "P", "0", "0", nullptr, "2", "-", nullptr, nullptr, nullptr, "0"},
        {kOwnSpellGear1StartRow + 4, "GADGET_TARGET_LOCK", 188, 189, "ip_f_brst_01", "6", "0", "1", "L", "0", "0", "0x8000", "1", "-", nullptr, nullptr, nullptr, "0"},
        // RACE-5: Playable Species Activated Traits (`spells.2da` rows 358..361; 353..357 kept reserved for GEAR-1)
        {kOwnSpellRace5StartRow + 0, "SW_LEONINE_AGILITY", 190, 191, "ip_f_spd_01", "1", "0", "0", "P", "0", "0", "0x1801", "1", "-", nullptr, nullptr, nullptr, "1"},
        {kOwnSpellRace5StartRow + 1, "SW_AGGRESSIVE", 192, 193, "ip_f_spd_01", "1", "0", "1", "L", "0", "0", nullptr, "1", "-", nullptr, nullptr, nullptr, "0"},
        {kOwnSpellRace5StartRow + 2, "SW_INK_CLOUD", 194, 195, "ip_f_aura_01", "1", "0", "1", "S", "0", "0", nullptr, "1", "-", nullptr, nullptr, nullptr, "0"},
        {kOwnSpellRace5StartRow + 3, "SW_FEARSOME_ROAR", 196, 197, "ip_f_mnd_01", "1", "0", "1", "S", "0", "0", nullptr, "1", "-", nullptr, nullptr, nullptr, "0"},
        // RACE-6: Selkath Venomous Claws (`spells.2da` row 362)
        {kOwnSpellRace6StartRow + 0, "SW_VENOMOUS_CLAWS", 198, 199, "ip_f_str_01", "1", "0", "1", "S", "0", "0", nullptr, "1", "-", nullptr, nullptr, nullptr, "0"},
    };
    return kSpells;
}

const std::vector<OwnFeatRowDef> &ownFeatRegistry() {
    static const std::vector<OwnFeatRowDef> kFeats {
        {kOwnFeatStartRow + 0, "SW_MANEUVER_COMMANDER", 48, 49, "ip_f_val_01", "FEAT_SW_COMMANDERS_STRIKE", "0", "1", "****", "****", "2", "1", "1"},
        {kOwnFeatStartRow + 1, "SW_MANEUVER_DISTRACT", 50, 51, "ip_f_arm_01", "FEAT_SW_DISTRACTING_BLOW", "0", "1", "****", "****", "2", "1", "1"},
        {kOwnFeatStartRow + 2, "SW_MANEUVER_TRIP", 52, 53, "ip_f_res_01", "FEAT_SW_TRIP_ATTACK", "0", "1", "****", "****", "2", "1", "1"},
        {kOwnFeatStartRow + 3, "SW_MANEUVER_PUSH", 54, 55, "ip_f_aura_01", "FEAT_SW_PUSHING_ATTACK", "0", "1", "****", "****", "2", "1", "1"},
        {kOwnFeatStartRow + 4, "SW_MANEUVER_MENACE", 56, 57, "ip_f_mnd_01", "FEAT_SW_MENACING_ATTACK", "0", "1", "****", "****", "2", "1", "1"},
        {kOwnFeatStartRow + 5, "SW_MANEUVER_SWEEP", 58, 59, "ip_f_lght_01", "FEAT_SW_SWEEPING_ATTACK", "0", "1", "****", "****", "2", "1", "1"},
        {kOwnFeatStartRow + 6, "SW_MANEUVER_PENETRATE", 60, 61, "ip_f_brst_01", "FEAT_SW_PENETRATING_SHOT", "0", "1", "****", "****", "2", "1", "1"},
        {kOwnFeatStartRow + 7, "SW_MANEUVER_RIPOSTE", 62, 63, "ip_f_spd_01", "FEAT_SW_RIPOSTE", "0", "1", "****", "****", "2", "1", "1"},
        {kOwnFeatStartRow + 8, "SW_MANEUVER_RETURN_FIRE", 64, 65, "ip_f_brst_01", "FEAT_SW_RETURN_FIRE", "0", "1", "****", "****", "2", "1", "1"},
        {kOwnFeatStartRow + 9, "SW_MANEUVER_PARRY", 66, 67, "ip_f_shld_01", "FEAT_SW_PARRY", "0", "1", "****", "****", "2", "1", "1"},
        // COMBAT-5: SW5e Luck & Leadership Feats (rows 310..315)
        {kOwnFeatCombat5StartRow + 0, "SW_FEAT_LUCKY", 68, 69, "ip_f_med_01", "FEAT_SW_LUCKY", "1", "1", "****", "****", "4", "1", "1"},
        {kOwnFeatCombat5StartRow + 1, "SW_FEAT_BOUNTIFUL_LUCK", 70, 71, "ip_f_med_01", "FEAT_SW_BOUNTIFUL_LUCK", "1", "1", "310", "****", "4", "1", "2"},
        {kOwnFeatCombat5StartRow + 2, "SW_FEAT_INSPIRING_LEADER", 72, 73, "ip_f_val_01", "FEAT_SW_INSPIRING_LEADER", "1", "1", "****", "****", "1", "1", "1"},
        {kOwnFeatCombat5StartRow + 3, "SW_FEAT_GALVANIZING_PRESENCE", 74, 75, "ip_f_res_01", "FEAT_SW_GALVANIZING_PRESENCE", "1", "1", "****", "****", "1", "1", "1"},
        {kOwnFeatCombat5StartRow + 4, "SW_FEAT_SNAPPY_INTERJECTION", 76, 77, "ip_f_spd_01", "FEAT_SW_SNAPPY_INTERJECTION", "1", "1", "****", "****", "1", "1", "1"},
        {kOwnFeatCombat5StartRow + 5, "SW_FEAT_FANATIC", 78, 79, "ip_f_lght_01", "FEAT_SW_FANATIC", "1", "1", "****", "****", "4", "1", "1"},
        // COMBAT-4: SW5e Fighting Styles (rows 316..321) & Masteries (rows 322..325)
        {kOwnFeatCombat4StartRow + 0, "SW_STYLE_GREAT_WEAPON", 80, 81, "ip_f_str_01", "FEAT_SW_STYLE_GREAT_WEAPON", "0", "1", "****", "****", "1", "1", "1"},
        {kOwnFeatCombat4StartRow + 1, "SW_STYLE_DUAL_WIELD", 82, 83, "ip_f_lght_01", "FEAT_SW_STYLE_DUAL_WIELD", "0", "1", "****", "****", "1", "1", "1"},
        {kOwnFeatCombat4StartRow + 2, "SW_STYLE_DUELIST", 84, 85, "ip_f_spd_01", "FEAT_SW_STYLE_DUELIST", "0", "1", "****", "****", "1", "1", "1"},
        {kOwnFeatCombat4StartRow + 3, "SW_STYLE_SNAPSHOT", 86, 87, "ip_f_brst_01", "FEAT_SW_STYLE_SNAPSHOT", "0", "1", "****", "****", "1", "1", "1"},
        {kOwnFeatCombat4StartRow + 4, "SW_STYLE_DEFENSE", 88, 89, "ip_f_shld_01", "FEAT_SW_STYLE_DEFENSE", "0", "1", "****", "****", "1", "1", "1"},
        {kOwnFeatCombat4StartRow + 5, "SW_STYLE_EQUILIBRIUM", 90, 91, "ip_f_aura_01", "FEAT_SW_STYLE_EQUILIBRIUM", "0", "1", "****", "****", "1", "1", "1"},
        {kOwnFeatCombat4StartRow + 6, "SW_MASTERY_GREAT_WEAPON", 92, 93, "ip_f_str_01", "FEAT_SW_MASTERY_GREAT_WEAPON", "1", "1", "316", "****", "4", "1", "2"},
        {kOwnFeatCombat4StartRow + 7, "SW_MASTERY_DUAL_WIELD", 94, 95, "ip_f_lght_01", "FEAT_SW_MASTERY_DUAL_WIELD", "1", "1", "317", "****", "4", "1", "2"},
        {kOwnFeatCombat4StartRow + 8, "SW_MASTERY_DEFENSE", 96, 97, "ip_f_shld_01", "FEAT_SW_MASTERY_DEFENSE", "1", "1", "320", "****", "4", "1", "2"},
        {kOwnFeatCombat4StartRow + 9, "SW_MASTERY_EQUILIBRIUM", 98, 99, "ip_f_aura_01", "FEAT_SW_MASTERY_EQUILIBRIUM", "1", "1", "321", "****", "4", "1", "2"},
        // FORCE-3: SW5e Guardian Auras (rows 326..332) for Guardian / Weapon Master / Sith Marauder
        {kOwnFeatForce3StartRow + 0, "SW_AURA_CONQUEST", 116, 117, "ip_f_mnd_01", "FEAT_SW_AURA_CONQUEST", "0", "****", "****", "****", "3", "1", "1"},
        {kOwnFeatForce3StartRow + 1, "SW_AURA_CONVICTION", 118, 119, "ip_f_val_01", "FEAT_SW_AURA_CONVICTION", "0", "****", "****", "****", "3", "1", "1"},
        {kOwnFeatForce3StartRow + 2, "SW_AURA_HATRED", 120, 121, "ip_f_str_01", "FEAT_SW_AURA_HATRED", "0", "****", "****", "****", "3", "1", "1"},
        {kOwnFeatForce3StartRow + 3, "SW_AURA_PRESENCE", 122, 123, "ip_f_res_01", "FEAT_SW_AURA_PRESENCE", "0", "****", "****", "****", "3", "1", "1"},
        {kOwnFeatForce3StartRow + 4, "SW_AURA_PROTECTION", 124, 125, "ip_f_shld_01", "FEAT_SW_AURA_PROTECTION", "0", "****", "****", "****", "3", "1", "1"},
        {kOwnFeatForce3StartRow + 5, "SW_AURA_VIGOR", 126, 127, "ip_f_heal_01", "FEAT_SW_AURA_VIGOR", "0", "****", "****", "****", "3", "1", "1"},
        {kOwnFeatForce3StartRow + 6, "SW_AURA_WARDING", 128, 129, "ip_f_aura_01", "FEAT_SW_AURA_WARDING", "0", "****", "****", "****", "3", "1", "1"},
        // FORCE-4: SW5e Force-Empowered Casting options (rows 333..340) for Consular / Jedi Master / Sith Lord
        {kOwnFeatForce4StartRow + 0, "SW_FEAT_EMPOWER_DISTANT", 132, 133, "ip_f_res_01", "FEAT_SW_EMPOWER_DISTANT", "0", "****", "****", "****", "2", "1", "1"},
        {kOwnFeatForce4StartRow + 1, "SW_FEAT_EMPOWER_EXTENDED", 134, 135, "ip_f_med_01", "FEAT_SW_EMPOWER_EXTENDED", "0", "****", "****", "****", "2", "1", "1"},
        {kOwnFeatForce4StartRow + 2, "SW_FEAT_EMPOWER_HEIGHTENED", 136, 137, "ip_f_mnd_01", "FEAT_SW_EMPOWER_HEIGHTENED", "0", "****", "****", "****", "2", "1", "1"},
        {kOwnFeatForce4StartRow + 3, "SW_FEAT_EMPOWER_QUICKENED", 138, 139, "ip_f_spd_01", "FEAT_SW_EMPOWER_QUICKENED", "0", "****", "****", "****", "2", "1", "1"},
        {kOwnFeatForce4StartRow + 4, "SW_FEAT_EMPOWER_TWINNED", 140, 141, "ip_f_lght_01", "FEAT_SW_EMPOWER_TWINNED", "0", "****", "****", "****", "2", "1", "1"},
        {kOwnFeatForce4StartRow + 5, "SW_FEAT_EMPOWER_LINGERING", 142, 143, "ip_f_aura_01", "FEAT_SW_EMPOWER_LINGERING", "0", "****", "****", "****", "2", "1", "1"},
        {kOwnFeatForce4StartRow + 6, "SW_FEAT_EMPOWER_REFOCUSED", 144, 145, "ip_f_val_01", "FEAT_SW_EMPOWER_REFOCUSED", "0", "****", "****", "****", "2", "1", "1"},
        {kOwnFeatForce4StartRow + 7, "SW_FEAT_EMPOWER_SEEKING", 146, 147, "ip_f_brst_01", "FEAT_SW_EMPOWER_SEEKING", "0", "****", "****", "****", "2", "1", "1"},
        // PROG-1: Non-Force Class Capstones (341..343) & Ability Capstone Feats (344..349)
        {kOwnFeatProg1StartRow + 0, "SW_CAPSTONE_MASTER_OF_COMBAT", 148, 149, "ip_f_str_01", "FEAT_SW_CAPSTONE_MASTER_OF_COMBAT", "0", "****", "****", "****", "30", "1", "1"},
        {kOwnFeatProg1StartRow + 1, "SW_CAPSTONE_FOE_SLAYER", 150, 151, "ip_f_brst_01", "FEAT_SW_CAPSTONE_FOE_SLAYER", "0", "****", "****", "****", "30", "1", "1"},
        {kOwnFeatProg1StartRow + 2, "SW_CAPSTONE_STROKE_OF_LUCK", 152, 153, "ip_f_med_01", "FEAT_SW_CAPSTONE_STROKE_OF_LUCK", "0", "****", "****", "****", "30", "1", "1"},
        {kOwnFeatProg1StartRow + 3, "SW_CAPSTONE_TITANS_POWER", 154, 155, "ip_f_str_01", "FEAT_SW_CAPSTONE_TITANS_POWER", "1", "1", "****", "****", "38", "1", "1", "20", "****", "****", "****"},
        {kOwnFeatProg1StartRow + 4, "SW_CAPSTONE_BLINDING_AGILITY", 156, 157, "ip_f_spd_01", "FEAT_SW_CAPSTONE_BLINDING_AGILITY", "1", "1", "****", "****", "38", "1", "1", "****", "20", "****", "****"},
        {kOwnFeatProg1StartRow + 5, "SW_CAPSTONE_UNNATURAL_RESILIENCE", 158, 159, "ip_f_heal_01", "FEAT_SW_CAPSTONE_UNNATURAL_RESILIENCE", "1", "1", "****", "****", "38", "1", "1", "****", "****", "****", "****"},
        {kOwnFeatProg1StartRow + 6, "SW_CAPSTONE_CUNNING_INTELLECT", 160, 161, "ip_f_res_01", "FEAT_SW_CAPSTONE_CUNNING_INTELLECT", "1", "1", "****", "****", "38", "1", "1", "****", "****", "20", "****"},
        {kOwnFeatProg1StartRow + 7, "SW_CAPSTONE_EXALTED_AWARENESS", 162, 163, "ip_f_mnd_01", "FEAT_SW_CAPSTONE_EXALTED_AWARENESS", "1", "1", "****", "****", "38", "1", "1", "****", "****", "****", "20"},
        {kOwnFeatProg1StartRow + 8, "SW_CAPSTONE_OVERWHELMING_PRESENCE", 164, 165, "ip_f_val_01", "FEAT_SW_CAPSTONE_OVERWHELMING_PRESENCE", "1", "1", "****", "****", "38", "1", "1", "****", "****", "****", "****"},
    };
    return kFeats;
}

int ownSpellEndRow() {
    int endRow = kOwnSpellStartRow;
    for (const auto &def : ownSpellRegistry()) {
        endRow = std::max(endRow, def.rowId + 1);
    }
    return endRow;
}

int ownFeatEndRow() {
    int endRow = kOwnFeatStartRow;
    for (const auto &def : ownFeatRegistry()) {
        endRow = std::max(endRow, def.rowId + 1);
    }
    return endRow;
}

void appendOwnSpellRows(
    const std::vector<std::string> &cols,
    std::vector<TwoDA::Row> &rows,
    const std::vector<OwnSpellRowDef> &registry) {

    if (registry.empty()) {
        return;
    }
    auto setCol = [&](std::vector<std::string> &cells, const char *col, const std::string &val) {
        int idx = findColumn(cols, col);
        if (idx >= 0) {
            cells[idx] = val;
        }
    };
    for (const auto &def : registry) {
        if (def.rowId < 0 || static_cast<size_t>(def.rowId) < rows.size()) {
            continue;
        }
        while (rows.size() < static_cast<size_t>(def.rowId)) {
            rows.push_back(TwoDA::newRow(std::to_string(rows.size()), std::vector<std::string>(cols.size(), kDeletedCell)));
        }
        std::vector<std::string> cells(cols.size(), kDeletedCell);
        setCol(cells, "label", def.label ? def.label : "");
        if (def.nameStrIdx >= 0) {
            setCol(cells, "name", std::to_string(kOwnStrRefFlag | def.nameStrIdx));
        }
        if (def.descStrIdx >= 0) {
            setCol(cells, "spelldesc", std::to_string(kOwnStrRefFlag | def.descStrIdx));
        }
        setCol(cells, "iconresref", def.icon ? def.icon : "");
        const char *userType = def.userType ? def.userType : "1";
        setCol(cells, "usertype", userType);
        if (def.category && *def.category) {
            setCol(cells, "category", def.category);
        } else if (std::string(userType) == "1") {
            setCol(cells, "category", (def.hostile && std::string(def.hostile) == "1") ? "0x1102" : "0x1101");
        }
        setCol(cells, "forcepoints", def.forcePoints ? def.forcePoints : "0");
        setCol(cells, "pips", def.pips ? def.pips : "1");
        setCol(cells, "goodevil", def.goodEvil ? def.goodEvil : "-");
        if (def.guardian && *def.guardian) {
            setCol(cells, "guardian", def.guardian);
            setCol(cells, "weapmstr", def.guardian);
            setCol(cells, "marauder", def.guardian);
        }
        if (def.consular && *def.consular) {
            setCol(cells, "consular", def.consular);
            setCol(cells, "jedimaster", def.consular);
            setCol(cells, "sithlord", def.consular);
        }
        if (def.sentinel && *def.sentinel) {
            setCol(cells, "sentinel", def.sentinel);
            setCol(cells, "watchman", def.sentinel);
            setCol(cells, "assassin", def.sentinel);
        }
        setCol(cells, "prerequisites", kDeletedCell);
        setCol(cells, "hostilesetting", def.hostile ? def.hostile : "0");
        if (def.itemTargeting && *def.itemTargeting) {
            setCol(cells, "itemtargeting", def.itemTargeting);
        }
        setCol(cells, "range", def.range ? def.range : "P");
        setCol(cells, "conjtime", def.conjTime ? def.conjTime : "0");
        setCol(cells, "casttime", def.castTime ? def.castTime : "0");
        rows.push_back(TwoDA::newRow(std::to_string(rows.size()), std::move(cells)));
    }
}

void appendOwnFeatRows(
    const std::vector<std::string> &cols,
    std::vector<TwoDA::Row> &rows,
    const std::vector<OwnFeatRowDef> &registry) {

    if (registry.empty()) {
        return;
    }
    auto setCol = [&](std::vector<std::string> &cells, const char *col, const std::string &val) {
        int idx = findColumn(cols, col);
        if (idx >= 0) {
            cells[idx] = val;
        }
    };
    for (const auto &def : registry) {
        if (def.rowId < 0 || static_cast<size_t>(def.rowId) < rows.size()) {
            continue;
        }
        while (rows.size() < static_cast<size_t>(def.rowId)) {
            rows.push_back(TwoDA::newRow(std::to_string(rows.size()), std::vector<std::string>(cols.size(), kDeletedCell)));
        }
        std::vector<std::string> cells(cols.size(), kDeletedCell);
        setCol(cells, "label", def.label ? def.label : "");
        if (def.nameStrIdx >= 0) {
            setCol(cells, "name", std::to_string(kOwnStrRefFlag | def.nameStrIdx));
        }
        if (def.descStrIdx >= 0) {
            setCol(cells, "description", std::to_string(kOwnStrRefFlag | def.descStrIdx));
        }
        setCol(cells, "icon", def.icon ? def.icon : "");
        if (def.constant && *def.constant) {
            setCol(cells, "constant", def.constant);
        }
        setCol(cells, "allclassescanuse", def.allClassesCanUse ? def.allClassesCanUse : "1");
        setCol(cells, "sol_list", def.solList ? def.solList : kDeletedCell);
        if (def.allClassesCanUse && std::string(def.allClassesCanUse) == "1") {
            const std::string listVal = def.solList ? def.solList : kDeletedCell;
            for (size_t i = 0; i < cols.size(); ++i) {
                std::string colLower = lowerAscii(cols[i]);
                if (colLower.size() >= 5 && colLower.compare(colLower.size() - 5, 5, "_list") == 0) {
                    cells[i] = listVal;
                }
            }
        } else if (def.rowId >= kOwnFeatCombat4StartRow && def.rowId < kOwnFeatCombat4StartRow + 6) {
            // Fighting styles open to Soldier/Commando (sol_list), Scout (sct_list), and Jedi Guardian (jgd_list).
            const std::string listVal = def.solList ? def.solList : kDeletedCell;
            setCol(cells, "sct_list", listVal);
            setCol(cells, "jgd_list", listVal);
        } else if (def.rowId >= kOwnFeatForce3StartRow && def.rowId < kOwnFeatForce3StartRow + 7) {
            // Guardian Auras open to Jedi Guardian and prestige Guardian lines (Weapon Master / Sith Marauder).
            setCol(cells, "jgd_list", "1");
            setCol(cells, "jwm_list", "1");
            setCol(cells, "wpm_list", "1");
            setCol(cells, "sma_list", "1");
            setCol(cells, "smr_list", "1");
        } else if (def.rowId >= kOwnFeatForce4StartRow && def.rowId < kOwnFeatForce4StartRow + 8) {
            // Force-Empowered Casting options open to Jedi Consular and prestige Consular lines (Jedi Master / Sith Lord).
            setCol(cells, "jcn_list", "1");
            setCol(cells, "jma_list", "1");
            setCol(cells, "jm_list", "1");
            setCol(cells, "slo_list", "1");
            setCol(cells, "sl_list", "1");
        }
        setCol(cells, "prereqfeat1", def.prereqFeat1 ? def.prereqFeat1 : kDeletedCell);
        setCol(cells, "prereqfeat2", def.prereqFeat2 ? def.prereqFeat2 : kDeletedCell);
        setCol(cells, "mincharlevel", def.minCharLevel ? def.minCharLevel : "1");
        setCol(cells, "minstr", def.minStr ? def.minStr : kDeletedCell);
        setCol(cells, "mindex", def.minDex ? def.minDex : kDeletedCell);
        setCol(cells, "minint", def.minInt ? def.minInt : kDeletedCell);
        setCol(cells, "minwis", def.minWis ? def.minWis : kDeletedCell);
        setCol(cells, "toolscategories", def.toolsCategory ? def.toolsCategory : "1");
        setCol(cells, "pips", def.pips ? def.pips : "1");
        rows.push_back(TwoDA::newRow(std::to_string(rows.size()), std::move(cells)));
    }
}

void K2MergedTwoDAs::ensureMerged(const std::string &table) {
    if (_merged.count(table) != 0 || _missing.count(table) != 0) {
        return;
    }
    const auto *rule = findK2MergeRule(table);
    if (!rule) {
        _missing.insert(table);
        return;
    }
    auto k2 = _k2.get(table);
    auto k1 = rule->kind == TwoDAMergeKind::K2Only ? std::shared_ptr<TwoDA>() : _k1.get(table);
    if (!k2) {
        // Nothing to merge in: K1's table (if any) is served as is.
        _missing.insert(table);
        return;
    }
    if (!k1 && rule->kind != TwoDAMergeKind::K2Only) {
        _missing.insert(table);
        return;
    }
    TwoDAMergeMap map;
    auto merged = mergeTwoDA(k1.get(), *k2, *rule, map);
    if (map.labelMismatches > 0) {
        debug(str(boost::format("K2 merge: %s: %d shared rows have differing labels") % table % map.labelMismatches));
    }
    // Our own rows go after everything else.
    std::vector<TwoDA::Row> rows = merged->rows();
    for (const auto &own : k2MergeOwnRows()) {
        if (own.table != table) {
            continue;
        }
        std::vector<std::string> values(merged->columns().size(), kDeletedCell);
        for (const auto &[column, value] : own.cells) {
            int index = findColumn(merged->columns(), column);
            if (index >= 0) {
                values[index] = value;
            }
        }
        _ownRows[table][own.label] = static_cast<int>(rows.size());
        rows.push_back(TwoDA::newRow(std::to_string(rows.size()), std::move(values)));
    }
    if (table == "spells" && rows.size() >= 50) {
        appendOwnSpellRows(merged->columns(), rows);
        for (const auto &def : ownSpellRegistry()) {
            if (def.label && *def.label && def.rowId >= 0 && static_cast<size_t>(def.rowId) < rows.size()) {
                _ownRows[table][def.label] = def.rowId;
            }
        }
    }
    if (table == "feat" && rows.size() >= 50) {
        appendOwnFeatRows(merged->columns(), rows);
        for (const auto &def : ownFeatRegistry()) {
            if (def.label && *def.label && def.rowId >= 0 && static_cast<size_t>(def.rowId) < rows.size()) {
                _ownRows[table][def.label] = def.rowId;
            }
        }
    }
    if (static_cast<int>(rows.size()) != merged->getRowCount()) {
        merged = std::make_shared<TwoDA>(merged->columns(), std::move(rows));
    }
    _merged.emplace(table, std::move(merged));
    _maps.emplace(table, std::move(map));
}

int K2MergedTwoDAs::ownRowIndex(const std::string &table, const std::string &label) {
    auto key = lowerAscii(table);
    ensureMerged(key);
    auto it = _ownRows.find(key);
    if (it == _ownRows.end()) {
        return -1;
    }
    auto row = it->second.find(label);
    return row != it->second.end() ? row->second : -1;
}

std::shared_ptr<TwoDA> K2MergedTwoDAs::get(const std::string &key) {
    auto table = lowerAscii(key);
    ensureMerged(table);
    auto it = _merged.find(table);
    if (it != _merged.end()) {
        return it->second;
    }
    return _k1.get(key);
}

const TwoDAMergeMap *K2MergedTwoDAs::mergeMap(const std::string &table) {
    auto key = lowerAscii(table);
    ensureMerged(key);
    auto it = _maps.find(key);
    return it != _maps.end() ? &it->second : nullptr;
}

int K2MergedTwoDAs::mapK2Row(const std::string &table, int k2Row) {
    const auto *map = mergeMap(table);
    return map ? map->mapK2Row(k2Row) : k2Row;
}

int K2MergedTwoDAs::mapK2Id(const std::string &table, int k2Id) {
    const auto *map = mergeMap(table);
    if (!map) {
        return k2Id;
    }
    const auto *rule = findK2MergeRule(table);
    return rule && rule->idsAreRowLabels ? map->mapK2Label(k2Id) : map->mapK2Row(k2Id);
}

int K2MergedTwoDAs::k1RowCount(const std::string &table) {
    auto k1 = _k1.get(table);
    return k1 ? k1->getRowCount() : -1;
}

std::shared_ptr<TwoDA> StandaloneFormsTwoDAs::get(const std::string &key) {
    const std::string table = lowerAscii(key);
    if (table == "feat") {
        if (ownFeatRegistry().empty()) {
            return _k1.get(key);
        }
        if (_cachedFeat) {
            return _cachedFeat;
        }
        auto base = _k1.get("feat");
        if (!base || base->getRowCount() < 50 || base->getRowCount() >= ownFeatEndRow()) {
            _cachedFeat = base;
            return _cachedFeat;
        }
        std::vector<TwoDA::Row> rows = base->rows();
        appendOwnFeatRows(base->columns(), rows);
        _cachedFeat = std::make_shared<TwoDA>(base->columns(), std::move(rows));
        return _cachedFeat;
    }
    if (table != "spells") {
        return _k1.get(key);
    }
    if (_cachedSpells) {
        return _cachedSpells;
    }
    auto base = _k1.get("spells");
    if (!base || base->getRowCount() >= ownSpellEndRow()) {
        _cachedSpells = base;
        return _cachedSpells;
    }
    static constexpr const char *kFormLabels[11] = {
        "FORCE_FORM_I_SHII_CHO",
        "FORCE_FORM_II_MAKASHI",
        "FORCE_FORM_III_SORESU",
        "FORCE_FORM_IV_ATARU",
        "FORCE_FORM_V_SHIEN",
        "FORCE_FORM_VI_NIMAN",
        "FORCE_FORM_VII_JUYO",
        "FORCE_FORM_CHANNEL",
        "FORCE_FORM_POTENCY",
        "FORCE_FORM_AFFINITY",
        "FORCE_FORM_MASTERY",
    };
    static constexpr const char *kFormIcons[11] = {
        "ip_f_val_01",
        "ip_f_spd_01",
        "ip_f_shld_01",
        "ip_f_arm_01",
        "ip_f_res_01",
        "ip_f_aura_01",
        "ip_f_brst_01",
        "ip_f_med_01",
        "ip_f_lght_01",
        "ip_f_heal_01",
        "ip_f_mnd_01",
    };
    const auto &cols = base->columns();
    std::vector<TwoDA::Row> rows = base->rows();
    auto setCol = [&](std::vector<std::string> &cells, const char *col, const std::string &val) {
        int idx = findColumn(cols, col);
        if (idx >= 0) {
            cells[idx] = val;
        }
    };
    if (rows.size() <= 258) {
        while (rows.size() < 258) {
            rows.push_back(TwoDA::newRow(std::to_string(rows.size()), std::vector<std::string>(cols.size(), kDeletedCell)));
        }
        for (int i = 0; i < 11; ++i) {
            std::vector<std::string> cells(cols.size(), kDeletedCell);
            setCol(cells, "label", kFormLabels[i]);
            setCol(cells, "name", std::to_string(kOwnStrRefFlag | (2 + i * 2)));
            setCol(cells, "spelldesc", std::to_string(kOwnStrRefFlag | (2 + i * 2 + 1)));
            setCol(cells, "iconresref", kFormIcons[i]);
            setCol(cells, "usertype", "6");
            setCol(cells, "forcepoints", "0");
            setCol(cells, "pips", "1");
            setCol(cells, "prerequisites", kDeletedCell);
            setCol(cells, "hostilesetting", "0");
            setCol(cells, "conjtime", "0");
            setCol(cells, "casttime", "0");
            rows.push_back(TwoDA::newRow(std::to_string(rows.size()), std::move(cells)));
        }
    }
    appendOwnSpellRows(cols, rows);
    _cachedSpells = std::make_shared<TwoDA>(cols, std::move(rows));
    return _cachedSpells;
}

const std::set<ResType> &k2FallbackResourceTypes() {
    static const std::set<ResType> kTypes {
        ResType::Tga, ResType::Tpc, ResType::Txi, ResType::Dds,
        ResType::Mdl, ResType::Mdx,
        ResType::Wav};
    return kTypes;
}

void mountK2DataSources(Resources &set, const std::filesystem::path &k2Path) {
    if (!isK2Install(k2Path)) {
        throw std::runtime_error(
            "Not a K2 install (chitin.key and swkotor2.exe expected): " + k2Path.string());
    }
    static const std::set<ResType> kKeyTypes {
        ResType::TwoDA, ResType::Ncs,
        ResType::Mdl, ResType::Mdx,
        ResType::Tga, ResType::Tpc, ResType::Txi, ResType::Dds,
        ResType::Wav,
        ResType::Uti};
    static const std::set<ResType> kTextureTypes {ResType::Tga, ResType::Tpc, ResType::Txi, ResType::Dds};
    static const std::set<ResType> kSoundTypes {ResType::Wav};

    auto keyPath = findFileIgnoreCase(k2Path, "chitin.key");
    auto key = std::make_unique<KeyBifResourceContainer>(*keyPath);
    key->init();
    set.add(std::make_unique<TypeFilteredResourceContainer>(std::move(key), kKeyTypes),
            ResourceOwner::Global,
            ResourceSourceBucket::KeyBif);

    // Icons are in the GUI pack, effect and world textures in the world pack.
    for (const char *name : {"texturepacks/swpc_tex_gui.erf", "texturepacks/swpc_tex_tpa.erf"}) {
        if (auto pack = findFileIgnoreCase(k2Path, name)) {
            auto erf = std::make_unique<ErfResourceContainer>(*pack);
            erf->init();
            set.add(std::make_unique<TypeFilteredResourceContainer>(std::move(erf), kTextureTypes),
                    ResourceOwner::Global,
                    ResourceSourceBucket::EncapsulatedClass2);
        }
    }

    // Power and effect sounds.
    if (auto soundsPath = findFileIgnoreCase(k2Path, "streamsounds")) {
        auto folder = std::make_unique<FolderResourceContainer>(*soundsPath);
        folder->init();
        set.add(std::make_unique<TypeFilteredResourceContainer>(std::move(folder), kSoundTypes),
                ResourceOwner::Global,
                ResourceSourceBucket::LooseDirectory);
    }
}

Resource K2FallbackResources::get(const ResourceId &id) {
    auto found = find(id);
    if (!found) {
        throw ResourceNotFoundException(id.string());
    }
    return *found;
}

std::optional<Resource> K2FallbackResources::find(const ResourceId &id) {
    if (auto found = _primary->find(id)) {
        return found;
    }
    if (_types.count(id.type) == 0) {
        return std::nullopt;
    }
    auto found = _fallback.find(id);
    if (found) {
        _hits.insert(id);
    }
    return found;
}

std::optional<Resource> K2FallbackResources::findExcludingOwners(
    const ResourceId &id,
    const std::set<ResourceOwner> &excludedOwners) {
    if (auto found = _primary->findExcludingOwners(id, excludedOwners)) {
        return found;
    }
    if (_types.count(id.type) == 0) {
        return std::nullopt;
    }
    return _fallback.find(id);
}

} // namespace resource

} // namespace reone
