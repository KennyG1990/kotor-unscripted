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

#include <gtest/gtest.h>

#include "reone/game/d20/sw5erules.h"
#include "reone/system/randomutil.h"

#include <vector>

using namespace reone;
using namespace reone::game;
using namespace reone::game::sw5e;

namespace {

/** Returns the queued values in order and counts the draws. */
struct QueuedDice {
    std::vector<int> values;
    size_t next {0};

    RandomIntFn fn() {
        return [this](int min, int max) {
            EXPECT_EQ(min, 1);
            EXPECT_EQ(max, 20);
            return values.at(next++);
        };
    }
};

} // namespace

TEST(Sw5eRules, edge_combination_table) {
    EXPECT_EQ(combineEdge(false, false), Edge::None);
    EXPECT_EQ(combineEdge(true, false), Edge::Advantage);
    EXPECT_EQ(combineEdge(false, true), Edge::Disadvantage);
    // Two advantage sources and one disadvantage source: a normal roll.
    EXPECT_EQ(combineEdge(true, true), Edge::None);
}

TEST(Sw5eRules, plain_roll_draws_exactly_one_die) {
    QueuedDice dice {{13, 7}};
    auto roll = rollD20(Edge::None, dice.fn());
    EXPECT_EQ(roll.kept, 13);
    EXPECT_EQ(roll.first, 13);
    EXPECT_EQ(roll.second, 0);
    EXPECT_FALSE(roll.twoDice());
    EXPECT_EQ(dice.next, 1u);
}

TEST(Sw5eRules, advantage_keeps_the_higher_die_and_disadvantage_the_lower) {
    QueuedDice adv {{4, 17}};
    auto high = rollD20(Edge::Advantage, adv.fn());
    EXPECT_EQ(high.kept, 17);
    EXPECT_EQ(high.first, 4);
    EXPECT_EQ(high.second, 17);
    EXPECT_TRUE(high.twoDice());
    EXPECT_EQ(adv.next, 2u);

    QueuedDice dis {{4, 17}};
    auto low = rollD20(Edge::Disadvantage, dis.fn());
    EXPECT_EQ(low.kept, 4);
    EXPECT_EQ(dis.next, 2u);
}

TEST(Sw5eRules, naturals_are_read_from_the_kept_die) {
    QueuedDice adv {{20, 1}};
    EXPECT_TRUE(rollD20(Edge::Advantage, adv.fn()).natural20());
    QueuedDice dis {{20, 1}};
    auto low = rollD20(Edge::Disadvantage, dis.fn());
    EXPECT_TRUE(low.natural1());
    EXPECT_FALSE(low.natural20());
}

TEST(Sw5eRules, plain_roll_on_the_gameplay_stream_matches_randomInt) {
    setRandomSeed(424242);
    std::vector<int> expected;
    for (int i = 0; i < 32; ++i) {
        expected.push_back(randomInt(1, 20));
    }
    setRandomSeed(424242);
    for (int i = 0; i < 32; ++i) {
        EXPECT_EQ(rollD20(Edge::None).kept, expected[i]) << "draw " << i;
    }
}

TEST(Sw5eRules, seeded_advantage_never_loses_to_disadvantage) {
    setRandomSeed(7);
    for (int i = 0; i < 200; ++i) {
        auto roll = rollD20(Edge::Advantage);
        EXPECT_GE(roll.kept, roll.first);
        EXPECT_GE(roll.kept, roll.second);
        EXPECT_GE(roll.kept, 1);
        EXPECT_LE(roll.kept, 20);
    }
    for (int i = 0; i < 200; ++i) {
        auto roll = rollD20(Edge::Disadvantage);
        EXPECT_LE(roll.kept, roll.first);
        EXPECT_LE(roll.kept, roll.second);
    }
}

TEST(Sw5eRules, timed_grants_fold_into_one_edge_and_expire) {
    std::vector<EdgeGrant> grants;
    EXPECT_EQ(edgeFromGrants(grants, RollKind::Attack), Edge::None);
    addEdgeGrant(grants, RollKind::Attack, Edge::Advantage, 6.0f);
    addEdgeGrant(grants, RollKind::Attack, Edge::Advantage, 3.0f); // same kind counts once
    EXPECT_EQ(grants.size(), 1u);
    EXPECT_FLOAT_EQ(grants[0].remaining, 6.0f);
    EXPECT_EQ(edgeFromGrants(grants, RollKind::Attack), Edge::Advantage);
    EXPECT_EQ(edgeFromGrants(grants, RollKind::Save), Edge::None);
    addEdgeGrant(grants, RollKind::Attack, Edge::Disadvantage, 3.0f);
    EXPECT_EQ(edgeFromGrants(grants, RollKind::Attack), Edge::None); // cancel
    tickEdgeGrants(grants, 3.0f);
    EXPECT_EQ(grants.size(), 1u);
    EXPECT_EQ(edgeFromGrants(grants, RollKind::Attack), Edge::Advantage);
    tickEdgeGrants(grants, 3.0f);
    EXPECT_TRUE(grants.empty());
    addEdgeGrant(grants, RollKind::Save, Edge::None, 5.0f);
    addEdgeGrant(grants, RollKind::Save, Edge::Disadvantage, 0.0f);
    EXPECT_TRUE(grants.empty());
}

TEST(Sw5eRules, combat_log_text_shows_both_dice_only_with_an_edge) {
    EXPECT_EQ(describeD20(13, 13, 0, Edge::None), "13");
    EXPECT_EQ(describeD20(17, 4, 17, Edge::Advantage), "17 (adv 4/17)");
    EXPECT_EQ(describeD20(4, 4, 17, Edge::Disadvantage), "4 (dis 4/17)");
}

TEST(Sw5eRules, save_mapping) {
    EXPECT_EQ(saveForAbility(Ability::Strength), SaveKind::Fortitude);
    EXPECT_EQ(saveForAbility(Ability::Constitution), SaveKind::Fortitude);
    EXPECT_EQ(saveForAbility(Ability::Dexterity), SaveKind::Reflex);
    EXPECT_EQ(saveForAbility(Ability::Intelligence), SaveKind::Will);
    EXPECT_EQ(saveForAbility(Ability::Wisdom), SaveKind::Will);
    EXPECT_EQ(saveForAbility(Ability::Charisma), SaveKind::Will);
    EXPECT_EQ(static_cast<int>(SaveKind::Fortitude), 1);
    EXPECT_EQ(static_cast<int>(SaveKind::Reflex), 2);
    EXPECT_EQ(static_cast<int>(SaveKind::Will), 3);
}

TEST(Sw5eRules, proficiency_table_by_level) {
    EXPECT_EQ(proficiencyBonus(1), 2);
    EXPECT_EQ(proficiencyBonus(4), 2);
    EXPECT_EQ(proficiencyBonus(5), 3);
    EXPECT_EQ(proficiencyBonus(8), 3);
    EXPECT_EQ(proficiencyBonus(9), 4);
    EXPECT_EQ(proficiencyBonus(12), 4);
    EXPECT_EQ(proficiencyBonus(13), 5);
    EXPECT_EQ(proficiencyBonus(16), 5);
    EXPECT_EQ(proficiencyBonus(17), 6);
    EXPECT_EQ(proficiencyBonus(20), 6);
    EXPECT_EQ(proficiencyBonus(50), 6); // levels above 20 stay at +6
    EXPECT_EQ(proficiencyBonus(0), 2);
}

TEST(Sw5eRules, engine_scale_save_dc) {
    EXPECT_EQ(saveDC(1, 0), 10);
    EXPECT_EQ(saveDC(10, 3), 18);
    EXPECT_EQ(saveDC(20, 4), 24);
    EXPECT_EQ(saveDC(50, 5), 40);
    EXPECT_EQ(saveDC(11, -1), 14);
}

TEST(Sw5eRules, concentration_dc_is_half_the_damage_at_least_10) {
    EXPECT_EQ(concentrationDC(0), 10);
    EXPECT_EQ(concentrationDC(19), 10);
    EXPECT_EQ(concentrationDC(22), 11);
    EXPECT_EQ(concentrationDC(60), 30);
    EXPECT_EQ(concentrationDC(-5), 10);
}

TEST(Sw5eRules, unit_conversions) {
    EXPECT_FLOAT_EQ(feetToMeters(5.0f), 1.5f);
    EXPECT_FLOAT_EQ(feetToMeters(30.0f), 9.0f);
    EXPECT_FLOAT_EQ(roundsToSeconds(1.0f), 3.0f);
    EXPECT_FLOAT_EQ(minutesToSeconds(1.0f), 30.0f);
    EXPECT_FLOAT_EQ(minutesToSeconds(10.0f), 300.0f);
    EXPECT_FLOAT_EQ(kUntilEndOfNextTurnSeconds, 6.0f);
}

TEST(Sw5eRules, power_cost_in_force_points) {
    EXPECT_EQ(powerCostPoints(0), 1);
    EXPECT_EQ(powerCostPoints(2), 3);
    EXPECT_EQ(pointsToForcePoints(3), 15);
    // FORCE-1's anchor: a 2nd-level power costs 15 FP.
    EXPECT_EQ(powerForcePointCost(2), 15);
    EXPECT_EQ(powerForcePointCost(5), 30);
}

TEST(Sw5eRules, short_rest_needs_120_quiet_seconds_in_a_row) {
    float seconds = 0.0f;
    EXPECT_FALSE(advanceShortRest(seconds, 60.0f, true));
    EXPECT_FLOAT_EQ(seconds, 60.0f);
    // Combat or a hostile starts the count again.
    EXPECT_FALSE(advanceShortRest(seconds, 1.0f, false));
    EXPECT_FLOAT_EQ(seconds, 0.0f);
    EXPECT_FALSE(advanceShortRest(seconds, 119.0f, true));
    EXPECT_TRUE(advanceShortRest(seconds, 1.0f, true));
    EXPECT_FLOAT_EQ(seconds, 0.0f);
    EXPECT_FALSE(advanceShortRest(seconds, -5.0f, true));
    EXPECT_FLOAT_EQ(seconds, 0.0f);
}

TEST(Sw5eRules, pools_refill_by_rest_kind_and_never_overspend) {
    std::vector<ChargePool> pools {
        ChargePool {"superiority", 4, 4, RestKind::Short, 0},
        ChargePool {"luck", 3, 3, RestKind::Long, 0},
        ChargePool {"channel", 6, 6, RestKind::Short, 2},
    };
    EXPECT_TRUE(spendCharges(pools[0], 4));
    EXPECT_FALSE(spendCharges(pools[0], 1)); // empty: refused, nothing spent
    EXPECT_EQ(pools[0].current, 0);
    EXPECT_FALSE(spendCharges(pools[1], 4));
    EXPECT_EQ(pools[1].current, 3);
    EXPECT_FALSE(spendCharges(pools[1], 0));
    EXPECT_TRUE(spendCharges(pools[1], 3));
    EXPECT_TRUE(spendCharges(pools[2], 5));

    // A short rest refills only short-rest pools, by their own amount.
    refillChargePools(pools, RestKind::Short);
    EXPECT_EQ(pools[0].current, 4);
    EXPECT_EQ(pools[1].current, 0);
    EXPECT_EQ(pools[2].current, 3);
    // A long rest refills everything.
    refillChargePools(pools, RestKind::Long);
    EXPECT_EQ(pools[1].current, 3);
    EXPECT_EQ(pools[2].current, 5);
    refillChargePools(pools, RestKind::Long);
    EXPECT_EQ(pools[2].current, 6); // never above max

    RestKind kind;
    EXPECT_TRUE(parseRestKind("short", kind));
    EXPECT_EQ(kind, RestKind::Short);
    EXPECT_TRUE(parseRestKind("long", kind));
    EXPECT_EQ(kind, RestKind::Long);
    EXPECT_FALSE(parseRestKind("nap", kind));
    EXPECT_STREQ(restKindName(RestKind::Short), "short");
    EXPECT_FLOAT_EQ(kReactionWindowSeconds, 3.0f);
}

TEST(Sw5eRules, roll_hooks_evaluate_once_keep_worse_reroll_and_format_logs) {
    D20Roll initial {16, 16, 0, Edge::None};
    RollHookContext ctx;
    ctx.kind = RollKind::Attack;
    ctx.d20 = 16;
    ctx.modifier = 5;
    ctx.targetNumber = 22;
    ctx.currentlyPassing = false;

    // 1. No-op hook leaves initial die intact and matches plain describeD20.
    int seenByPassThrough = 0;
    std::vector<RegisteredRollHook> hooks {
        {1, [&](const RollHookContext &c) {
             ++seenByPassThrough;
             EXPECT_EQ(c.d20, 16);
             EXPECT_EQ(c.modifier, 5);
             EXPECT_EQ(c.targetNumber, 22);
             EXPECT_FALSE(c.currentlyPassing);
             return RollHookDecision {};
         }},
        {2, [&](const RollHookContext &) {
             return RollHookDecision {RollHookAction::Reroll, 0, false, "lucky"};
         }},
        {3, [&](const RollHookContext &) {
             ADD_FAILURE() << "Second acting hook must never fire after first hook acts";
             return RollHookDecision {RollHookAction::AddBonus, 10, false, "extra"};
         }},
    };
    auto worseReroll = applyRollHooks(hooks, initial, ctx, [](int, int) { return 5; });
    EXPECT_EQ(seenByPassThrough, 1);
    EXPECT_TRUE(worseReroll.hookApplied);
    EXPECT_EQ(worseReroll.action, RollHookAction::Reroll);
    EXPECT_EQ(worseReroll.originalKept, 16);
    EXPECT_EQ(worseReroll.roll.kept, 5); // reroll stands even if worse than 16
    EXPECT_EQ(worseReroll.appliedHookId, 2);
    EXPECT_EQ(describeD20WithHook(worseReroll), "5 (lucky from 16)");

    // 2. Empty hooks keep plain formatting.
    auto plain = applyRollHooks({}, D20Roll {17, 4, 17, Edge::Advantage}, ctx);
    EXPECT_FALSE(plain.hookApplied);
    EXPECT_EQ(describeD20WithHook(plain), "17 (adv 4/17)");

    // 3. A rerolled natural 1 stops immediately and never chains into another reroll hook.
    int secondHookCalls = 0;
    std::vector<RegisteredRollHook> chainAttempt {
        {10, [](const RollHookContext &) {
             return RollHookDecision {RollHookAction::Reroll, 0, false, "reroll"};
         }},
        {11, [&](const RollHookContext &) {
             ++secondHookCalls;
             return RollHookDecision {RollHookAction::Reroll, 0, false, "chain"};
         }},
    };
    auto nat1Reroll = applyRollHooks(chainAttempt, D20Roll {17, 4, 17, Edge::Advantage}, ctx, [](int, int) { return 1; });
    EXPECT_EQ(secondHookCalls, 0);
    EXPECT_EQ(nat1Reroll.roll.kept, 1);
    EXPECT_EQ(describeD20WithHook(nat1Reroll), "1 (reroll from 17 (adv 4/17))");

    // 4. AddBonus and TurnOutcome each stop further evaluation and format clearly.
    std::vector<RegisteredRollHook> bonusHooks {
        {20, [](const RollHookContext &) {
             return RollHookDecision {RollHookAction::AddBonus, 4, true, "guidance"};
         }},
        {21, [](const RollHookContext &) {
             ADD_FAILURE() << "Hook after AddBonus should not run";
             return RollHookDecision {};
         }},
    };
    auto bonusRes = applyRollHooks(bonusHooks, D20Roll {12, 12, 0, Edge::None}, ctx);
    EXPECT_TRUE(bonusRes.hookApplied);
    EXPECT_TRUE(bonusRes.consumed);
    EXPECT_EQ(bonusRes.bonus, 4);
    EXPECT_EQ(describeD20WithHook(bonusRes), "12 +4 (guidance)");

    std::vector<RegisteredRollHook> turnHooks {
        {30, [](const RollHookContext &) {
             return RollHookDecision {RollHookAction::TurnOutcome, 0, false, "indomitable"};
         }},
    };
    auto turnRes = applyRollHooks(turnHooks, D20Roll {8, 8, 0, Edge::None}, ctx);
    EXPECT_TRUE(turnRes.turnedOutcome);
    EXPECT_EQ(describeD20WithHook(turnRes), "8 (indomitable)");
}

TEST(Sw5eRules, superiority_tables_and_die_roll_bounds) {
    // Levels below 2 yield no superiority pool or maneuvers; >=20 clamp at level-20 row.
    for (int lvl = -1; lvl <= 1; ++lvl) {
        EXPECT_EQ(superiorityDieCount(lvl), 0);
        EXPECT_EQ(superiorityDieSides(lvl), 0);
        EXPECT_EQ(maneuversKnownLimit(lvl), 0);
        EXPECT_EQ(rollSuperiorityDie(lvl), 0);
    }
    struct Row {
        int lvl;
        int dice;
        int sides;
        int known;
    };
    const Row expected[] {
        {2, 2, 4, 1}, {3, 2, 4, 2}, {4, 2, 4, 2},
        {5, 3, 6, 4}, {6, 3, 6, 4}, {7, 3, 6, 5}, {8, 3, 6, 5},
        {9, 4, 8, 6}, {10, 4, 8, 6}, {11, 4, 8, 7}, {12, 4, 8, 7},
        {13, 5, 10, 9}, {14, 5, 10, 9}, {15, 5, 10, 10}, {16, 5, 10, 10},
        {17, 6, 12, 11}, {18, 6, 12, 11}, {19, 6, 12, 12}, {20, 6, 12, 12},
        {25, 6, 12, 12}, {50, 6, 12, 12},
    };
    for (const auto &row : expected) {
        EXPECT_EQ(superiorityDieCount(row.lvl), row.dice) << "level=" << row.lvl;
        EXPECT_EQ(superiorityDieSides(row.lvl), row.sides) << "level=" << row.lvl;
        EXPECT_EQ(maneuversKnownLimit(row.lvl), row.known) << "level=" << row.lvl;
        EXPECT_EQ(rollSuperiorityDie(row.lvl, [](int lo, int hi) {
                      EXPECT_EQ(lo, 1);
                      return hi;
                  }),
                  row.sides);
    }
}

TEST(Sw5eRules, extra_die_lucky_hooks_keep_higher_or_lower_and_describe_both) {
    RollHookContext ctx;
    ctx.kind = RollKind::Save;
    ctx.currentlyPassing = false;

    std::vector<RegisteredRollHook> highHook {
        {1, [](const RollHookContext &) {
             return RollHookDecision {RollHookAction::ExtraDieKeepHigher, 0, false, "Lucky"};
         }},
        {2, [](const RollHookContext &) {
             ADD_FAILURE() << "Second hook must not run after ExtraDieKeepHigher";
             return RollHookDecision {};
         }},
    };
    auto keptHigher = applyRollHooks(highHook, D20Roll {4, 4, 0, Edge::None}, ctx, [](int, int) { return 17; });
    EXPECT_TRUE(keptHigher.hookApplied);
    EXPECT_EQ(4, keptHigher.originalKept);
    EXPECT_EQ(17, keptHigher.extraDie);
    EXPECT_EQ(17, keptHigher.roll.kept);
    EXPECT_EQ("17 (Lucky 4/17)", describeD20WithHook(keptHigher));

    auto keptOriginal = applyRollHooks(highHook, D20Roll {15, 15, 0, Edge::None}, ctx, [](int, int) { return 6; });
    EXPECT_EQ(15, keptOriginal.roll.kept);
    EXPECT_EQ("15 (Lucky 15/6)", describeD20WithHook(keptOriginal));

    ctx.kind = RollKind::Attack;
    ctx.criticalThreat = true;
    std::vector<RegisteredRollHook> lowHook {
        {3, [](const RollHookContext &) {
             return RollHookDecision {RollHookAction::ExtraDieKeepLower, 0, false, "Lucky"};
         }},
    };
    auto keptLower = applyRollHooks(lowHook, D20Roll {20, 20, 0, Edge::None}, ctx, [](int, int) { return 9; });
    EXPECT_EQ(20, keptLower.originalKept);
    EXPECT_EQ(9, keptLower.extraDie);
    EXPECT_EQ(9, keptLower.roll.kept);
    EXPECT_EQ("9 (Lucky 20/9)", describeD20WithHook(keptLower));
}

TEST(Sw5eRules, combat4_minimum_damage_die_threshold_table) {
    EXPECT_EQ(1, minimumDamageDieThreshold(0));
    EXPECT_EQ(1, minimumDamageDieThreshold(1));
    EXPECT_EQ(1, minimumDamageDieThreshold(2));
    EXPECT_EQ(1, minimumDamageDieThreshold(3));
    EXPECT_EQ(2, minimumDamageDieThreshold(4));
    EXPECT_EQ(2, minimumDamageDieThreshold(6));
    EXPECT_EQ(3, minimumDamageDieThreshold(8));
    EXPECT_EQ(4, minimumDamageDieThreshold(10));
    EXPECT_EQ(5, minimumDamageDieThreshold(12));
    EXPECT_EQ(9, minimumDamageDieThreshold(20));
}

TEST(Sw5eRules, force2_share_life_and_maximized_healing_math) {
    EXPECT_EQ(4, rollShareLifeDamage([](int lo, int hi) {
                  EXPECT_EQ(lo, 1);
                  EXPECT_EQ(hi, 8);
                  return lo;
              }));
    EXPECT_EQ(32, rollShareLifeDamage([](int, int hi) { return hi; }));

    auto normal = computeShareLife(40, 14);
    EXPECT_EQ(14, normal.selfDamage);
    EXPECT_EQ(28, normal.allyHeal);
    EXPECT_EQ(64, normal.maxAllyHeal);

    auto capped = computeShareLife(10, 24);
    EXPECT_EQ(9, capped.selfDamage); // stops at 1 HP
    EXPECT_EQ(18, capped.allyHeal);
    EXPECT_EQ(18, capped.maxAllyHeal); // capped by caster's max legal sacrifice (9) * 2

    auto atOne = computeShareLife(1, 15);
    EXPECT_EQ(0, atOne.selfDamage);
    EXPECT_EQ(0, atOne.allyHeal);
    EXPECT_EQ(0, atOne.maxAllyHeal);

    EXPECT_EQ(0, maximizedHealAmount(0));
    EXPECT_EQ(0, maximizedHealAmount(-5));
    EXPECT_EQ(64, maximizedHealAmount(28, 64)); // explicit rolled max wins
    EXPECT_EQ(18, maximizedHealAmount(18, 18)); // already maxed rolled heal stays capped
    EXPECT_EQ(15, maximizedHealAmount(10));     // flat +50% rounded up
    EXPECT_EQ(2, maximizedHealAmount(1));       // minimum +1 on flat heals
}

TEST(Sw5eRules, force3_guardian_aura_tables_and_math) {
    EXPECT_EQ(0, guardianAurasKnownLimit(0));
    EXPECT_EQ(0, guardianAurasKnownLimit(2));
    EXPECT_EQ(1, guardianAurasKnownLimit(3));
    EXPECT_EQ(1, guardianAurasKnownLimit(9));
    EXPECT_EQ(2, guardianAurasKnownLimit(10));
    EXPECT_EQ(2, guardianAurasKnownLimit(17));
    EXPECT_EQ(3, guardianAurasKnownLimit(18));
    EXPECT_EQ(3, guardianAurasKnownLimit(50));

    EXPECT_FLOAT_EQ(0.0f, guardianAuraRadiusMeters(2));
    EXPECT_FLOAT_EQ(3.0f, guardianAuraRadiusMeters(3));
    EXPECT_FLOAT_EQ(3.0f, guardianAuraRadiusMeters(8));
    EXPECT_FLOAT_EQ(4.5f, guardianAuraRadiusMeters(9));
    EXPECT_FLOAT_EQ(4.5f, guardianAuraRadiusMeters(16));
    EXPECT_FLOAT_EQ(9.0f, guardianAuraRadiusMeters(17));
    EXPECT_FLOAT_EQ(9.0f, guardianAuraRadiusMeters(50));

    EXPECT_EQ(0, guardianConquestDamage(2));
    EXPECT_EQ(1, guardianConquestDamage(3));
    EXPECT_EQ(5, guardianConquestDamage(10));
    EXPECT_EQ(9, guardianConquestDamage(18));

    EXPECT_EQ(1, guardianHatredDamageBonus(-2));
    EXPECT_EQ(1, guardianHatredDamageBonus(0));
    EXPECT_EQ(4, guardianHatredDamageBonus(4));

    EXPECT_EQ(0, guardianPresenceSaveBonus(-1));
    EXPECT_EQ(0, guardianPresenceSaveBonus(0));
    EXPECT_EQ(5, guardianPresenceSaveBonus(5));

    EXPECT_EQ(1, guardianVigorTempHp(-1, 0));
    EXPECT_EQ(3, guardianVigorTempHp(3, 1));
    EXPECT_EQ(5, guardianVigorTempHp(2, 5));
}
