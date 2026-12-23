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

/**
 * The K2 systems merge, data layer (design note k2_merge): K1 rows keep
 * their indices, K2 rows are appended with an explicit map, strrefs of
 * appended rows resolve through K2's talk table and their scripts through
 * K2's script set.
 */

#include <gtest/gtest.h>

#include <map>

#include "reone/resource/k2merge.h"
#include "reone/resource/provider/scripts.h"
#include "reone/resource/replacements.h"
#include "reone/resource/strings.h"

using namespace reone;
using namespace reone::resource;

namespace {

std::shared_ptr<TwoDA> table(std::vector<std::string> columns,
                             std::vector<std::vector<std::string>> rows) {
    TwoDA::Builder builder;
    builder.columns(std::move(columns));
    for (auto &row : rows) {
        builder.row(std::move(row));
    }
    return builder.build();
}

class FakeTwoDAs : public ITwoDAs {
public:
    void clear() override {}
    std::shared_ptr<TwoDA> get(const std::string &key) override {
        auto it = tables.find(key);
        return it != tables.end() ? it->second : nullptr;
    }
    std::map<std::string, std::shared_ptr<TwoDA>> tables;
};

TwoDAMergeRule rule(TwoDAMergeKind kind,
                    std::vector<std::string> strRefs = {},
                    std::vector<std::string> scripts = {}) {
    TwoDAMergeRule result;
    result.table = "test";
    result.kind = kind;
    result.strRefColumns = std::move(strRefs);
    result.scriptColumns = std::move(scripts);
    return result;
}

} // namespace

TEST(K2Merge, index_aligned_keeps_k1_rows_and_appends_k2_rows_at_their_own_index) {
    auto k1 = table({"label", "name", "impactscript"},
                    {{"POWER_A", "10", "k_sp1_generic"}, {"POWER_B", "11", "k_sp1_generic"}});
    auto k2 = table({"label", "name", "impactscript", "weapmstr"},
                    {{"POWER_A", "900", "k_sp1_generic", "3"},
                     {"POWER_B", "901", "k_sp1_generic", "4"},
                     {"POWER_C", "902", "k_sp1_generic", "5"}});

    TwoDAMergeMap map;
    auto merged = mergeTwoDA(k1.get(), *k2, rule(TwoDAMergeKind::IndexAligned, {"name"}, {"impactscript"}), map);

    ASSERT_EQ(3, merged->getRowCount());
    // K1's own cells win on shared rows: K1 strrefs, K1 scripts.
    EXPECT_EQ(10, merged->getInt(0, "name"));
    EXPECT_EQ("k_sp1_generic", merged->getString(1, "impactscript"));
    // Columns only K2 has are filled from K2's same row.
    EXPECT_EQ(3, merged->getInt(0, "weapmstr"));
    EXPECT_EQ(4, merged->getInt(1, "weapmstr"));
    // The appended row: strref flagged, script routed to K2.
    EXPECT_EQ(toK2StrRef(902), merged->getInt(2, "name"));
    EXPECT_EQ("k2:k_sp1_generic", merged->getString(2, "impactscript"));
    EXPECT_EQ(5, merged->getInt(2, "weapmstr"));

    EXPECT_EQ(2, map.k1Rows);
    EXPECT_EQ(3, map.k2Rows);
    EXPECT_EQ(1, map.appendedRows);
    EXPECT_EQ(0, map.labelMismatches);
    EXPECT_EQ(std::vector<int>({0, 1, 2}), map.k2ToMerged);
}

TEST(K2Merge, index_aligned_counts_shared_rows_whose_labels_differ) {
    auto k1 = table({"label"}, {{"IMPLANT_LEVEL_1"}, {"TOUGHNESS"}});
    auto k2 = table({"label"}, {{"XXXX_IMPLANT_LEVEL_1"}, {"TOUGHNESS"}, {"EVASION"}});

    TwoDAMergeMap map;
    auto merged = mergeTwoDA(k1.get(), *k2, rule(TwoDAMergeKind::IndexAligned), map);

    EXPECT_EQ(1, map.labelMismatches);
    // The K1 row is kept as K1 has it.
    EXPECT_EQ("IMPLANT_LEVEL_1", merged->getString(0, "label"));
    EXPECT_EQ("EVASION", merged->getString(2, "label"));
}

TEST(K2Merge, k1_only_columns_are_blank_on_appended_rows) {
    auto k1 = table({"label", "effcrlvl01"}, {{"Soldier", "1"}});
    auto k2 = table({"label"}, {{"Soldier"}, {"JediMaster"}});

    TwoDAMergeMap map;
    auto merged = mergeTwoDA(k1.get(), *k2, rule(TwoDAMergeKind::IndexAligned), map);

    EXPECT_EQ(1, merged->getInt(0, "effcrlvl01"));
    EXPECT_FALSE(merged->getIntOpt(1, "effcrlvl01").has_value());
}

TEST(K2Merge, label_matched_maps_shared_labels_and_appends_the_rest) {
    auto k1 = table({"label", "imp_impact_node"},
                    {{"vfx_imp_heal", "k1heal"}, {"vfx_dur_stun", "k1stun"}});
    auto k2 = table({"label", "imp_impact_node"},
                    {{"vfx_imp_heal", "k2heal"}, {"vfx_imp_plasma", "k2plasma"}, {"vfx_dur_stun", "k2stun"}});

    TwoDAMergeMap map;
    auto merged = mergeTwoDA(k1.get(), *k2, rule(TwoDAMergeKind::LabelMatched), map);

    ASSERT_EQ(3, merged->getRowCount());
    EXPECT_EQ("k1heal", merged->getString(0, "imp_impact_node"));
    EXPECT_EQ("k1stun", merged->getString(1, "imp_impact_node"));
    EXPECT_EQ("k2plasma", merged->getString(2, "imp_impact_node"));
    // K2 row 1 (inserted by K2) lands after K1's rows; K2 row 2 is K1's row 1.
    EXPECT_EQ(std::vector<int>({0, 2, 1}), map.k2ToMerged);
    EXPECT_EQ(1, map.appendedRows);
}

// visualeffects: scripts pass the row label. K2-only rows keep their K2 label
// (Force Body is 9011 in both the K2 script and the merged table); a K2 label
// that a different K1 row already holds moves to a free label, and the K2 id
// is remapped to it.
TEST(K2Merge, label_matched_by_row_label_keeps_k2_labels_and_remaps_collisions) {
    auto build = [](std::vector<std::pair<std::string, std::vector<std::string>>> rows) {
        TwoDA::Builder builder;
        builder.columns({"label", "imp_impact_node"});
        for (auto &[label, values] : rows) {
            builder.row(label, values);
        }
        return std::shared_ptr<TwoDA>(builder.build());
    };
    auto k1 = build({{"1001", {"VFX_IMP_HEALING_SMALL", "k1heal"}},
                     {"1049", {"VFX_K1_ONLY", "k1only"}},
                     {"8002", {"VFX_DUR_STEALTH_FIELD", "k1stealth"}}});
    auto k2 = build({{"1001", {"VFX_IMP_HEALING_SMALL", "k2heal"}},
                     {"1049", {"VFX_IMP_POSION", "k2poison"}},        // collides with K1's 1049
                     {"8002", {"VFX_DUR_STEALTH_FIELD", "k2stealth"}},
                     {"9011", {"VFX_IMP_FORCE_BODY_I", "k2body"}}});
    auto byLabel = rule(TwoDAMergeKind::LabelMatched);
    byLabel.idsAreRowLabels = true;

    TwoDAMergeMap map;
    auto merged = mergeTwoDA(k1.get(), *k2, byLabel, map);

    ASSERT_EQ(5, merged->getRowCount());
    std::map<std::string, std::string> nodeByLabel;
    for (int row = 0; row < merged->getRowCount(); ++row) {
        nodeByLabel[merged->rows()[row].label] = merged->getString(row, "imp_impact_node");
    }
    EXPECT_EQ("k1heal", nodeByLabel["1001"]);
    EXPECT_EQ("k1only", nodeByLabel["1049"]);
    EXPECT_EQ("k1stealth", nodeByLabel["8002"]);
    EXPECT_EQ("k2body", nodeByLabel["9011"]);   // kept its K2 label
    EXPECT_EQ("k2poison", nodeByLabel["9012"]); // next label free after both tables
    EXPECT_EQ(2, map.appendedRows);
    EXPECT_EQ(1, map.relabelledRows);

    EXPECT_EQ(1001, map.mapK2Label(1001));
    EXPECT_EQ(8002, map.mapK2Label(8002));
    EXPECT_EQ(9011, map.mapK2Label(9011));
    EXPECT_EQ(9012, map.mapK2Label(1049));
    EXPECT_EQ(-1, map.mapK2Label(4242));
}

// A K2 row matched to a K1 row by name under a different label maps to K1's.
TEST(K2Merge, label_matched_by_row_label_maps_shared_rows_to_k1_labels) {
    TwoDA::Builder a;
    a.columns({"label"});
    a.row("2000", {"VFX_SHARED"});
    TwoDA::Builder b;
    b.columns({"label"});
    b.row("2005", {"VFX_SHARED"});
    auto k1 = std::shared_ptr<TwoDA>(a.build());
    auto k2 = std::shared_ptr<TwoDA>(b.build());
    auto byLabel = rule(TwoDAMergeKind::LabelMatched);
    byLabel.idsAreRowLabels = true;

    TwoDAMergeMap map;
    auto merged = mergeTwoDA(k1.get(), *k2, byLabel, map);

    ASSERT_EQ(1, merged->getRowCount());
    EXPECT_EQ(2000, map.mapK2Label(2005));
    EXPECT_EQ(0, map.appendedRows);
}

TEST(K2Merge, merged_set_maps_k2_ids_by_label_for_visualeffects_and_by_index_otherwise) {
    FakeTwoDAs k1;
    FakeTwoDAs k2;
    TwoDA::Builder k1Vfx;
    k1Vfx.columns({"label"});
    k1Vfx.row("1001", {"VFX_IMP_HEALING_SMALL"});
    TwoDA::Builder k2Vfx;
    k2Vfx.columns({"label"});
    k2Vfx.row("1001", {"VFX_IMP_HEALING_SMALL"});
    k2Vfx.row("9005", {"VFX_IMP_FORCE_SCREAM_I"});
    k1.tables["visualeffects"] = std::shared_ptr<TwoDA>(k1Vfx.build());
    k2.tables["visualeffects"] = std::shared_ptr<TwoDA>(k2Vfx.build());
    k1.tables["effecticon"] = table({"label"}, {{"a"}, {"c"}});
    k2.tables["effecticon"] = table({"label"}, {{"a"}, {"b"}, {"c"}});
    K2MergedTwoDAs merged(k1, k2);

    EXPECT_EQ(9005, merged.mapK2Id("visualeffects", 9005));
    EXPECT_EQ(1001, merged.mapK2Id("visualeffects", 1001));
    EXPECT_EQ("9005", merged.get("visualeffects")->rows()[1].label);
    // effecticon is read by row index: K2's row 1 was appended at 2.
    EXPECT_EQ(2, merged.mapK2Id("effecticon", 1));
    EXPECT_EQ(1, merged.mapK2Id("effecticon", 2));
    // A table with no merge: the id as it is.
    EXPECT_EQ(7, merged.mapK2Id("appearance", 7));
}

TEST(K2Merge, k2_wins_serves_k2_table_whole) {
    auto k1 = table({"level", "xp"}, {{"1", "0"}, {"2", "1000"}, {"3", "0xFFFFFFFF"}});
    auto k2 = table({"level", "xp"}, {{"1", "0"}, {"2", "1000"}, {"3", "3000"}, {"4", "6000"}});

    TwoDAMergeMap map;
    auto merged = mergeTwoDA(k1.get(), *k2, rule(TwoDAMergeKind::K2Wins), map);

    ASSERT_EQ(4, merged->getRowCount());
    EXPECT_EQ(3000, merged->getInt(2, "xp"));
    EXPECT_EQ(3, map.k1Rows);
    EXPECT_EQ(1, map.appendedRows);
}

TEST(K2Merge, merged_set_serves_k1_tables_without_a_rule_untouched) {
    FakeTwoDAs k1;
    FakeTwoDAs k2;
    k1.tables["appearance"] = table({"label"}, {{"k1"}});
    k2.tables["appearance"] = table({"label"}, {{"k2"}, {"k2b"}});
    k1.tables["feat"] = table({"label"}, {{"A"}});
    k2.tables["feat"] = table({"label"}, {{"A"}, {"B"}});
    K2MergedTwoDAs merged(k1, k2);

    EXPECT_EQ(k1.tables["appearance"], merged.get("appearance"));
    // K1's row, K2's appended row, then our own Grey row.
    EXPECT_EQ(3, merged.get("feat")->getRowCount());
    EXPECT_EQ(3, merged.get("FEAT")->getRowCount());
    EXPECT_EQ(2, merged.ownRowIndex("feat", "K2M_GREY"));
    ASSERT_NE(nullptr, merged.mergeMap("feat"));
    EXPECT_EQ(nullptr, merged.mergeMap("appearance"));
    EXPECT_EQ(1, merged.mapK2Row("feat", 1));
    EXPECT_EQ(7, merged.mapK2Row("appearance", 7));
}

TEST(K2Merge, merged_set_serves_k2_only_tables_and_nothing_for_absent_ones) {
    FakeTwoDAs k1;
    FakeTwoDAs k2;
    k2.tables["cls_st_jmaster"] = table({"level", "fortsave"}, {{"1", "2"}});
    K2MergedTwoDAs merged(k1, k2);

    ASSERT_NE(nullptr, merged.get("cls_st_jmaster"));
    EXPECT_EQ(2, merged.get("cls_st_jmaster")->getInt(0, "fortsave"));
    EXPECT_EQ(nullptr, merged.get("cls_st_nothing"));
}

TEST(K2Merge, flagged_strrefs_resolve_through_k2_talk_table_only) {
    Strings strings;
    strings.setTalkTable(0, std::make_shared<TalkTable>(std::vector<TalkTable::String> {{"k1 zero", ""}, {"k1 one", ""}}));

    // Without K2's table, a flagged strref resolves to nothing, never to K1.
    EXPECT_EQ("", strings.getText(toK2StrRef(1)));
    EXPECT_EQ("k1 one", strings.getText(1));

    strings.setK2TalkTable(std::make_shared<TalkTable>(std::vector<TalkTable::String> {{"k2 zero", ""}, {"k2 one", ""}}));
    EXPECT_EQ("k2 one", strings.getText(toK2StrRef(1)));
    EXPECT_EQ("k1 one", strings.getText(1));
    EXPECT_EQ("", strings.getText(toK2StrRef(5)));
}

TEST(K2Merge, script_names_with_the_k2_prefix_never_read_k1_scripts) {
    Resources k1;
    ResourceReplacements replacements;
    Scripts scripts(k1, replacements);

    // No K2 set: the prefixed name resolves to nothing.
    EXPECT_EQ(nullptr, scripts.get("k2:k_sp1_generic"));
    EXPECT_TRUE(isK2ScriptName("k2:k_sp1_generic"));
    EXPECT_FALSE(isK2ScriptName("k_sp1_generic"));
}

TEST(K2Merge, own_row_registry_supports_wave2_and_wave3_spells_and_feats_without_moving_grey) {
    EXPECT_EQ(kOwnSpellFirstFreeStringIndex, static_cast<int>(k2MergeOwnStrings().size()));
    EXPECT_EQ(58u, ownSpellRegistry().size());
    EXPECT_EQ(kOwnSpellRace6StartRow + 1, ownSpellEndRow());
    EXPECT_EQ(50u, ownFeatRegistry().size());
    EXPECT_EQ(kOwnFeatProg1StartRow + 9, ownFeatEndRow());

    std::vector<std::string> spellCols {
        "label", "name", "spelldesc", "iconresref", "usertype", "category",
        "forcepoints", "pips", "prerequisites", "hostilesetting", "range", "conjtime", "casttime",
        "goodevil", "guardian", "consular", "sentinel", "weapmstr", "jedimaster", "watchman", "marauder", "sithlord", "assassin",
        "itemtargeting"};
    std::vector<TwoDA::Row> spellRows;
    for (int i = 0; i < 60; ++i) {
        spellRows.push_back(TwoDA::newRow(std::to_string(i), std::vector<std::string>(spellCols.size(), "0")));
    }

    appendOwnSpellRows(spellCols, spellRows);
    ASSERT_EQ(ownSpellEndRow(), static_cast<int>(spellRows.size()));
    EXPECT_EQ("SW_TACTICAL_ROLL", spellRows[kOwnSpellStartRow].values[0]);
    EXPECT_EQ("0x1101", spellRows[kOwnSpellStartRow].values[5]);
    EXPECT_EQ("****", spellRows[kOwnSpellStartRow].values[14]);
    EXPECT_EQ("SW_VOID_DRAIN", spellRows[311].values[0]);
    EXPECT_EQ("0x1102", spellRows[311].values[5]);
    EXPECT_EQ("SW_COMMANDERS_STRIKE", spellRows[312].values[0]);
    EXPECT_EQ("0", spellRows[312].values[6]);
    EXPECT_EQ("SW_PARRY", spellRows[321].values[0]);
    EXPECT_EQ("SW_INSPIRING_LEADER", spellRows[kOwnSpellCombat5StartRow + 0].values[0]);
    EXPECT_EQ("SW_GALVANIZING_PRESENCE", spellRows[kOwnSpellCombat5StartRow + 1].values[0]);
    EXPECT_EQ("SW_DUELIST_FEINT", spellRows[kOwnSpellCombat4StartRow + 0].values[0]);
    EXPECT_EQ("1", spellRows[kOwnSpellCombat4StartRow + 0].values[9]);  // hostile
    EXPECT_EQ("S", spellRows[kOwnSpellCombat4StartRow + 0].values[10]); // range
    EXPECT_EQ("SW_DEFENSE_MARK", spellRows[kOwnSpellCombat4StartRow + 1].values[0]);
    EXPECT_EQ("S", spellRows[kOwnSpellCombat4StartRow + 1].values[10]);
    EXPECT_EQ("SW_EQUILIBRIUM_MARK", spellRows[kOwnSpellCombat4StartRow + 2].values[0]);
    EXPECT_EQ("S", spellRows[kOwnSpellCombat4StartRow + 2].values[10]);
    EXPECT_EQ("SW_RESCUE", spellRows[kOwnSpellForce2StartRow + 0].values[0]);
    EXPECT_EQ("ip_push", spellRows[kOwnSpellForce2StartRow + 0].values[3]);
    EXPECT_EQ("15", spellRows[kOwnSpellForce2StartRow + 0].values[6]);
    EXPECT_EQ("2", spellRows[kOwnSpellForce2StartRow + 0].values[7]);
    EXPECT_EQ("0", spellRows[kOwnSpellForce2StartRow + 0].values[9]);
    EXPECT_EQ("S", spellRows[kOwnSpellForce2StartRow + 0].values[10]);
    EXPECT_EQ("-", spellRows[kOwnSpellForce2StartRow + 0].values[13]);
    EXPECT_EQ("5", spellRows[kOwnSpellForce2StartRow + 0].values[14]);
    EXPECT_EQ("3", spellRows[kOwnSpellForce2StartRow + 0].values[15]);
    EXPECT_EQ("3", spellRows[kOwnSpellForce2StartRow + 0].values[16]);
    EXPECT_EQ("SW_SHARE_LIFE", spellRows[kOwnSpellForce2StartRow + 1].values[0]);
    EXPECT_EQ("0x1401", spellRows[kOwnSpellForce2StartRow + 1].values[5]);
    EXPECT_EQ("ip_heal", spellRows[kOwnSpellForce2StartRow + 1].values[3]);
    EXPECT_EQ("20", spellRows[kOwnSpellForce2StartRow + 1].values[6]);
    EXPECT_EQ("3", spellRows[kOwnSpellForce2StartRow + 1].values[7]);
    EXPECT_EQ("G", spellRows[kOwnSpellForce2StartRow + 1].values[13]);
    EXPECT_EQ("9", spellRows[kOwnSpellForce2StartRow + 1].values[14]);
    EXPECT_EQ("5", spellRows[kOwnSpellForce2StartRow + 1].values[15]);
    EXPECT_EQ("6", spellRows[kOwnSpellForce2StartRow + 1].values[16]);
    EXPECT_EQ("SW_SENSE_SHATTERPOINT", spellRows[kOwnSpellForce2StartRow + 2].values[0]);
    EXPECT_EQ("0x1012", spellRows[kOwnSpellForce2StartRow + 2].values[5]);
    EXPECT_EQ("1", spellRows[kOwnSpellForce2StartRow + 2].values[9]);
    EXPECT_EQ("SW_REVEAL_SHATTERPOINT", spellRows[kOwnSpellForce2StartRow + 3].values[0]);
    EXPECT_EQ("0x1012", spellRows[kOwnSpellForce2StartRow + 3].values[5]);
    EXPECT_EQ("30", spellRows[kOwnSpellForce2StartRow + 3].values[6]);
    EXPECT_EQ("5", spellRows[kOwnSpellForce2StartRow + 3].values[7]);
    EXPECT_EQ("1", spellRows[kOwnSpellForce2StartRow + 3].values[9]);
    EXPECT_EQ("L", spellRows[kOwnSpellForce2StartRow + 3].values[10]);
    EXPECT_EQ("17", spellRows[kOwnSpellForce2StartRow + 3].values[14]);
    EXPECT_EQ("9", spellRows[kOwnSpellForce2StartRow + 3].values[15]);
    EXPECT_EQ("11", spellRows[kOwnSpellForce2StartRow + 3].values[16]);
    EXPECT_EQ("SW_BEACON_OF_HOPE", spellRows[kOwnSpellForce2StartRow + 4].values[0]);
    EXPECT_EQ("G", spellRows[kOwnSpellForce2StartRow + 4].values[13]);
    EXPECT_EQ("P", spellRows[kOwnSpellForce2StartRow + 4].values[10]);
    EXPECT_EQ("9", spellRows[kOwnSpellForce2StartRow + 4].values[20]); // marauder = guardian (9)
    EXPECT_EQ("5", spellRows[kOwnSpellForce2StartRow + 4].values[21]); // sithlord = consular (5)
    EXPECT_EQ("6", spellRows[kOwnSpellForce2StartRow + 4].values[22]); // assassin = sentinel (6)
    // FORCE-3: SW_GUARDIAN_GUARD instant row (332)
    EXPECT_EQ("SW_GUARDIAN_GUARD", spellRows[kOwnSpellForce3StartRow + 0].values[0]);
    EXPECT_EQ("ip_f_shld_01", spellRows[kOwnSpellForce3StartRow + 0].values[3]);
    EXPECT_EQ("1", spellRows[kOwnSpellForce3StartRow + 0].values[4]);
    EXPECT_EQ("0x1101", spellRows[kOwnSpellForce3StartRow + 0].values[5]);
    EXPECT_EQ("0", spellRows[kOwnSpellForce3StartRow + 0].values[6]);
    EXPECT_EQ("0", spellRows[kOwnSpellForce3StartRow + 0].values[9]);
    EXPECT_EQ("L", spellRows[kOwnSpellForce3StartRow + 0].values[10]);
    EXPECT_EQ("****", spellRows[kOwnSpellForce3StartRow + 0].values[14]); // Guardian Guard granted by feat, not power screen
    // FORCE-4: Force-Empowered Casting toggle rows (333..340, usertype=7, no category)
    EXPECT_EQ("SW_EMPOWER_DISTANT", spellRows[kOwnSpellForce4StartRow + 0].values[0]);
    EXPECT_EQ("7", spellRows[kOwnSpellForce4StartRow + 0].values[4]);
    EXPECT_EQ("****", spellRows[kOwnSpellForce4StartRow + 0].values[5]);
    EXPECT_EQ("P", spellRows[kOwnSpellForce4StartRow + 0].values[10]);
    EXPECT_EQ("SW_EMPOWER_SEEKING", spellRows[kOwnSpellForce4StartRow + 7].values[0]);
    EXPECT_EQ("7", spellRows[kOwnSpellForce4StartRow + 7].values[4]);
    EXPECT_EQ("****", spellRows[kOwnSpellForce4StartRow + 7].values[5]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 132), spellRows[kOwnSpellForce4StartRow + 0].values[1]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 147), spellRows[kOwnSpellForce4StartRow + 7].values[2]);
    // COMBAT-6: Class Improvements (`spells.2da` rows 341..343)
    EXPECT_EQ("SW_STEADY_AIM", spellRows[kOwnSpellCombat6StartRow + 0].values[0]);
    EXPECT_EQ("0x1801", spellRows[kOwnSpellCombat6StartRow + 0].values[5]);
    EXPECT_EQ("0", spellRows[kOwnSpellCombat6StartRow + 0].values[11]); // conjtime
    EXPECT_EQ("0", spellRows[kOwnSpellCombat6StartRow + 0].values[12]); // casttime
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 166), spellRows[kOwnSpellCombat6StartRow + 0].values[1]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 167), spellRows[kOwnSpellCombat6StartRow + 0].values[2]);
    EXPECT_EQ("SW_CHANNEL_FORCE_POINTS", spellRows[kOwnSpellCombat6StartRow + 1].values[0]);
    EXPECT_EQ("0x1801", spellRows[kOwnSpellCombat6StartRow + 1].values[5]);
    EXPECT_EQ("0", spellRows[kOwnSpellCombat6StartRow + 1].values[11]);
    EXPECT_EQ("0", spellRows[kOwnSpellCombat6StartRow + 1].values[12]);
    EXPECT_EQ("SW_SECOND_WIND", spellRows[kOwnSpellCombat6StartRow + 2].values[0]);
    EXPECT_EQ("0x1401", spellRows[kOwnSpellCombat6StartRow + 2].values[5]);
    EXPECT_EQ("400", spellRows[kOwnSpellCombat6StartRow + 2].values[11]);
    EXPECT_EQ("1000", spellRows[kOwnSpellCombat6StartRow + 2].values[12]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 170), spellRows[kOwnSpellCombat6StartRow + 2].values[1]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 171), spellRows[kOwnSpellCombat6StartRow + 2].values[2]);
    // PROG-2: Destiny action-bar rows (`spells.2da` rows 344..345)
    EXPECT_EQ("SW_CALL_ON_DESTINY", spellRows[kOwnSpellProg2StartRow + 0].values[0]);
    EXPECT_EQ("0x1801", spellRows[kOwnSpellProg2StartRow + 0].values[5]);
    EXPECT_EQ("0", spellRows[kOwnSpellProg2StartRow + 0].values[11]);
    EXPECT_EQ("0", spellRows[kOwnSpellProg2StartRow + 0].values[12]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 172), spellRows[kOwnSpellProg2StartRow + 0].values[1]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 173), spellRows[kOwnSpellProg2StartRow + 0].values[2]);
    EXPECT_EQ("SW_DESTINY_CHANNEL_FORCE", spellRows[kOwnSpellProg2StartRow + 1].values[0]);
    EXPECT_EQ("0x1801", spellRows[kOwnSpellProg2StartRow + 1].values[5]);
    EXPECT_EQ("0", spellRows[kOwnSpellProg2StartRow + 1].values[11]);
    EXPECT_EQ("0", spellRows[kOwnSpellProg2StartRow + 1].values[12]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 174), spellRows[kOwnSpellProg2StartRow + 1].values[1]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 175), spellRows[kOwnSpellProg2StartRow + 1].values[2]);
    // ALIGN-1: Tier V Alignment Boons (`spells.2da` rows 346..347)
    EXPECT_EQ("SW_ALIGN_LAY_ON_HANDS", spellRows[kOwnSpellAlign1StartRow + 0].values[0]);
    EXPECT_EQ("0x1401", spellRows[kOwnSpellAlign1StartRow + 0].values[5]);
    EXPECT_EQ("S", spellRows[kOwnSpellAlign1StartRow + 0].values[10]);
    EXPECT_EQ("G", spellRows[kOwnSpellAlign1StartRow + 0].values[13]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 176), spellRows[kOwnSpellAlign1StartRow + 0].values[1]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 177), spellRows[kOwnSpellAlign1StartRow + 0].values[2]);
    EXPECT_EQ("SW_ALIGN_RECOVERY", spellRows[kOwnSpellAlign1StartRow + 1].values[0]);
    EXPECT_EQ("0x1401", spellRows[kOwnSpellAlign1StartRow + 1].values[5]);
    EXPECT_EQ("P", spellRows[kOwnSpellAlign1StartRow + 1].values[10]);
    EXPECT_EQ("E", spellRows[kOwnSpellAlign1StartRow + 1].values[13]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 178), spellRows[kOwnSpellAlign1StartRow + 1].values[1]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 179), spellRows[kOwnSpellAlign1StartRow + 1].values[2]);
    // GEAR-1: Forged Wrist Gadget rows (`spells.2da` rows 348..352, usertype=6)
    EXPECT_EQ("GADGET_JUMP_JET", spellRows[kOwnSpellGear1StartRow + 0].values[0]);
    EXPECT_EQ("6", spellRows[kOwnSpellGear1StartRow + 0].values[4]);
    EXPECT_EQ("****", spellRows[kOwnSpellGear1StartRow + 0].values[5]);
    EXPECT_EQ("0", spellRows[kOwnSpellGear1StartRow + 0].values[9]);
    EXPECT_EQ("P", spellRows[kOwnSpellGear1StartRow + 0].values[10]);
    EXPECT_EQ("1", spellRows[kOwnSpellGear1StartRow + 0].values[23]); // itemtargeting -> Defensive slot 2
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 180), spellRows[kOwnSpellGear1StartRow + 0].values[1]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 181), spellRows[kOwnSpellGear1StartRow + 0].values[2]);

    EXPECT_EQ("GADGET_WIRE_TOW", spellRows[kOwnSpellGear1StartRow + 1].values[0]);
    EXPECT_EQ("6", spellRows[kOwnSpellGear1StartRow + 1].values[4]);
    EXPECT_EQ("0x8000", spellRows[kOwnSpellGear1StartRow + 1].values[5]);
    EXPECT_EQ("1", spellRows[kOwnSpellGear1StartRow + 1].values[9]);
    EXPECT_EQ("0", spellRows[kOwnSpellGear1StartRow + 1].values[23]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 182), spellRows[kOwnSpellGear1StartRow + 1].values[1]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 183), spellRows[kOwnSpellGear1StartRow + 1].values[2]);

    EXPECT_EQ("GADGET_OVERLOAD", spellRows[kOwnSpellGear1StartRow + 2].values[0]);
    EXPECT_EQ("6", spellRows[kOwnSpellGear1StartRow + 2].values[4]);
    EXPECT_EQ("0x8000", spellRows[kOwnSpellGear1StartRow + 2].values[5]);
    EXPECT_EQ("1", spellRows[kOwnSpellGear1StartRow + 2].values[9]);
    EXPECT_EQ("0", spellRows[kOwnSpellGear1StartRow + 2].values[23]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 184), spellRows[kOwnSpellGear1StartRow + 2].values[1]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 185), spellRows[kOwnSpellGear1StartRow + 2].values[2]);

    EXPECT_EQ("GADGET_KOLTO_DISPENSER", spellRows[kOwnSpellGear1StartRow + 3].values[0]);
    EXPECT_EQ("6", spellRows[kOwnSpellGear1StartRow + 3].values[4]);
    EXPECT_EQ("****", spellRows[kOwnSpellGear1StartRow + 3].values[5]);
    EXPECT_EQ("0", spellRows[kOwnSpellGear1StartRow + 3].values[9]);
    EXPECT_EQ("0", spellRows[kOwnSpellGear1StartRow + 3].values[23]); // Healing slot 1
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 186), spellRows[kOwnSpellGear1StartRow + 3].values[1]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 187), spellRows[kOwnSpellGear1StartRow + 3].values[2]);

    EXPECT_EQ("GADGET_TARGET_LOCK", spellRows[kOwnSpellGear1StartRow + 4].values[0]);
    EXPECT_EQ("6", spellRows[kOwnSpellGear1StartRow + 4].values[4]);
    EXPECT_EQ("0x8000", spellRows[kOwnSpellGear1StartRow + 4].values[5]);
    EXPECT_EQ("1", spellRows[kOwnSpellGear1StartRow + 4].values[9]);
    EXPECT_EQ("0", spellRows[kOwnSpellGear1StartRow + 4].values[23]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 188), spellRows[kOwnSpellGear1StartRow + 4].values[1]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 189), spellRows[kOwnSpellGear1StartRow + 4].values[2]);
    // Gap rows 353..357 remain kDeletedCell reserved for GEAR-1.
    for (int gapRow = kOwnSpellGear1StartRow + 5; gapRow < kOwnSpellRace5StartRow; ++gapRow) {
        EXPECT_EQ("****", spellRows[gapRow].values[0]);
    }
    EXPECT_EQ("SW_LEONINE_AGILITY", spellRows[kOwnSpellRace5StartRow + 0].values[0]);
    EXPECT_EQ("1", spellRows[kOwnSpellRace5StartRow + 0].values[4]);
    EXPECT_EQ("0x1801", spellRows[kOwnSpellRace5StartRow + 0].values[5]);
    EXPECT_EQ("0", spellRows[kOwnSpellRace5StartRow + 0].values[9]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 190), spellRows[kOwnSpellRace5StartRow + 0].values[1]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 191), spellRows[kOwnSpellRace5StartRow + 0].values[2]);
    EXPECT_EQ("Leonine Agility", k2MergeOwnStrings()[190]);

    EXPECT_EQ("SW_AGGRESSIVE", spellRows[kOwnSpellRace5StartRow + 1].values[0]);
    EXPECT_EQ("1", spellRows[kOwnSpellRace5StartRow + 1].values[4]);
    EXPECT_EQ("0x1102", spellRows[kOwnSpellRace5StartRow + 1].values[5]);
    EXPECT_EQ("1", spellRows[kOwnSpellRace5StartRow + 1].values[9]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 192), spellRows[kOwnSpellRace5StartRow + 1].values[1]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 193), spellRows[kOwnSpellRace5StartRow + 1].values[2]);

    EXPECT_EQ("SW_INK_CLOUD", spellRows[kOwnSpellRace5StartRow + 2].values[0]);
    EXPECT_EQ("1", spellRows[kOwnSpellRace5StartRow + 2].values[4]);
    EXPECT_EQ("0x1102", spellRows[kOwnSpellRace5StartRow + 2].values[5]);
    EXPECT_EQ("1", spellRows[kOwnSpellRace5StartRow + 2].values[9]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 194), spellRows[kOwnSpellRace5StartRow + 2].values[1]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 195), spellRows[kOwnSpellRace5StartRow + 2].values[2]);

    EXPECT_EQ("SW_FEARSOME_ROAR", spellRows[kOwnSpellRace5StartRow + 3].values[0]);
    EXPECT_EQ("1", spellRows[kOwnSpellRace5StartRow + 3].values[4]);
    EXPECT_EQ("0x1102", spellRows[kOwnSpellRace5StartRow + 3].values[5]);
    EXPECT_EQ("1", spellRows[kOwnSpellRace5StartRow + 3].values[9]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 196), spellRows[kOwnSpellRace5StartRow + 3].values[1]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 197), spellRows[kOwnSpellRace5StartRow + 3].values[2]);
    EXPECT_EQ("Fearsome Roar", k2MergeOwnStrings()[196]);

    EXPECT_EQ("SW_VENOMOUS_CLAWS", spellRows[kOwnSpellRace6StartRow + 0].values[0]);
    EXPECT_EQ("1", spellRows[kOwnSpellRace6StartRow + 0].values[4]);
    EXPECT_EQ("0x1102", spellRows[kOwnSpellRace6StartRow + 0].values[5]);
    EXPECT_EQ("1", spellRows[kOwnSpellRace6StartRow + 0].values[9]);
    EXPECT_EQ("0", spellRows[kOwnSpellRace6StartRow + 0].values[23]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 198), spellRows[kOwnSpellRace6StartRow + 0].values[1]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 199), spellRows[kOwnSpellRace6StartRow + 0].values[2]);
    EXPECT_EQ("Venomous Claws", k2MergeOwnStrings()[198]);

    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 48), spellRows[312].values[1]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 67), spellRows[321].values[2]);

    // Extending beyond ownSpellEndRow() stays clean and omits category on usertype="6" forms.
    std::vector<OwnSpellRowDef> wave4 {
        {ownSpellEndRow(), "SW_WAVE4_POWER", 48, 49, "ip_f_val_01", "1", "20", "1", "M", "0", "300", nullptr},
        {ownSpellEndRow() + 1, "FORCE_FORM_SYNTH", 50, 51, "ip_f_spd_01", "6", "0", "0", "P", "0", "0", nullptr},
    };
    appendOwnSpellRows(spellCols, spellRows, ownSpellRegistry()); // idempotent for already-present 300..321
    appendOwnSpellRows(spellCols, spellRows, wave4);
    ASSERT_EQ(ownSpellEndRow() + 2, static_cast<int>(spellRows.size()));
    EXPECT_EQ("SW_WAVE4_POWER", spellRows[ownSpellEndRow()].values[0]);
    EXPECT_EQ("0x1102", spellRows[ownSpellEndRow()].values[5]);
    EXPECT_EQ("FORCE_FORM_SYNTH", spellRows[ownSpellEndRow() + 1].values[0]);
    EXPECT_EQ("6", spellRows[ownSpellEndRow() + 1].values[4]);
    EXPECT_EQ("****", spellRows[ownSpellEndRow() + 1].values[5]);

    std::vector<std::string> featCols {
        "label", "name", "description", "icon", "constant", "allclassescanuse",
        "sol_list", "sct_list", "scd_list", "prereqfeat1", "prereqfeat2", "mincharlevel", "toolscategories", "pips", "jgd_list", "jcn_list",
        "minstr", "mindex", "minint", "minwis"};
    std::vector<TwoDA::Row> featRows;
    for (int i = 0; i < 60; ++i) {
        featRows.push_back(TwoDA::newRow(std::to_string(i), std::vector<std::string>(featCols.size(), "0")));
    }
    appendOwnFeatRows(featCols, featRows);
    ASSERT_EQ(ownFeatEndRow(), static_cast<int>(featRows.size()));
    EXPECT_EQ("SW_MANEUVER_COMMANDER", featRows[kOwnFeatStartRow].values[0]);
    EXPECT_EQ("0", featRows[kOwnFeatStartRow].values[5]);   // allclassescanuse
    EXPECT_EQ("1", featRows[kOwnFeatStartRow].values[6]);   // sol_list
    EXPECT_EQ("****", featRows[kOwnFeatStartRow].values[7]); // sct_list stays blank for Soldier/Commando maneuvers
    EXPECT_EQ("2", featRows[kOwnFeatStartRow].values[11]);  // mincharlevel
    EXPECT_EQ("SW_MANEUVER_PARRY", featRows[kOwnFeatStartRow + 9].values[0]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 48), featRows[kOwnFeatStartRow].values[1]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 67), featRows[kOwnFeatStartRow + 9].values[2]);
    // COMBAT-5 feats propagate all *_list columns (sol_list, sct_list, scd_list) when allclassescanuse == "1".
    EXPECT_EQ("SW_FEAT_LUCKY", featRows[kOwnFeatCombat5StartRow + 0].values[0]);
    EXPECT_EQ("1", featRows[kOwnFeatCombat5StartRow + 0].values[5]);
    EXPECT_EQ("1", featRows[kOwnFeatCombat5StartRow + 0].values[6]); // sol_list
    EXPECT_EQ("1", featRows[kOwnFeatCombat5StartRow + 0].values[7]); // sct_list
    EXPECT_EQ("1", featRows[kOwnFeatCombat5StartRow + 0].values[8]); // scd_list
    EXPECT_EQ("4", featRows[kOwnFeatCombat5StartRow + 0].values[11]); // mincharlevel
    EXPECT_EQ("310", featRows[kOwnFeatCombat5StartRow + 1].values[9]); // Bountiful Luck requires Lucky (310)
    EXPECT_EQ("SW_FEAT_FANATIC", featRows[kOwnFeatCombat5StartRow + 5].values[0]);
    // COMBAT-4 Fighting Styles (316..321) populate sol_list/sct_list/jgd_list and keep scd_list unset; Masteries (322..325) open all *_list at Lv4.
    EXPECT_EQ("SW_STYLE_GREAT_WEAPON", featRows[kOwnFeatCombat4StartRow + 0].values[0]);
    EXPECT_EQ("0", featRows[kOwnFeatCombat4StartRow + 0].values[5]);   // allclassescanuse
    EXPECT_EQ("1", featRows[kOwnFeatCombat4StartRow + 0].values[6]);   // sol_list
    EXPECT_EQ("1", featRows[kOwnFeatCombat4StartRow + 0].values[7]);   // sct_list
    EXPECT_EQ("****", featRows[kOwnFeatCombat4StartRow + 0].values[8]); // scd_list
    EXPECT_EQ("1", featRows[kOwnFeatCombat4StartRow + 0].values[14]);  // jgd_list
    EXPECT_EQ("SW_STYLE_EQUILIBRIUM", featRows[kOwnFeatCombat4StartRow + 5].values[0]);
    EXPECT_EQ("1", featRows[kOwnFeatCombat4StartRow + 5].values[14]);
    EXPECT_EQ("SW_MASTERY_GREAT_WEAPON", featRows[kOwnFeatCombat4StartRow + 6].values[0]);
    EXPECT_EQ("1", featRows[kOwnFeatCombat4StartRow + 6].values[5]);   // allclassescanuse
    EXPECT_EQ("1", featRows[kOwnFeatCombat4StartRow + 6].values[8]);   // scd_list
    EXPECT_EQ("316", featRows[kOwnFeatCombat4StartRow + 6].values[9]); // prereqfeat1 = Great Weapon Style
    EXPECT_EQ("4", featRows[kOwnFeatCombat4StartRow + 6].values[11]);  // mincharlevel = 4
    EXPECT_EQ("2", featRows[kOwnFeatCombat4StartRow + 6].values[13]);  // pips = 2
    EXPECT_EQ("317", featRows[kOwnFeatCombat4StartRow + 7].values[9]); // Dual Wield Mastery -> 317
    EXPECT_EQ("320", featRows[kOwnFeatCombat4StartRow + 8].values[9]); // Defense Mastery -> 320
    EXPECT_EQ("321", featRows[kOwnFeatCombat4StartRow + 9].values[9]); // Equilibrium Mastery -> 321
    // FORCE-3: Passive Guardian Auras (326..332)
    EXPECT_EQ("SW_AURA_CONQUEST", featRows[kOwnFeatForce3StartRow + 0].values[0]);
    EXPECT_EQ("0", featRows[kOwnFeatForce3StartRow + 0].values[5]);   // allclassescanuse
    EXPECT_EQ("****", featRows[kOwnFeatForce3StartRow + 0].values[6]); // sol_list unset
    EXPECT_EQ("3", featRows[kOwnFeatForce3StartRow + 0].values[11]);  // mincharlevel
    EXPECT_EQ("1", featRows[kOwnFeatForce3StartRow + 0].values[14]);  // jgd_list
    EXPECT_EQ("SW_AURA_PROTECTION", featRows[kOwnFeatForce3StartRow + 4].values[0]);
    EXPECT_EQ("1", featRows[kOwnFeatForce3StartRow + 4].values[14]);
    EXPECT_EQ("SW_AURA_WARDING", featRows[kOwnFeatForce3StartRow + 6].values[0]);
    EXPECT_EQ("1", featRows[kOwnFeatForce3StartRow + 6].values[14]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 116), featRows[kOwnFeatForce3StartRow + 0].values[1]);
    EXPECT_EQ(std::to_string(kOwnStrRefFlag | 129), featRows[kOwnFeatForce3StartRow + 6].values[2]);
    // FORCE-4: Force-Empowered Casting options (333..340) for Consular / JM / SL
    for (int i = 0; i < 8; ++i) {
        const auto &row = featRows[kOwnFeatForce4StartRow + i].values;
        EXPECT_EQ("0", row[5]);     // allclassescanuse
        EXPECT_EQ("****", row[6]);  // sol_list unset
        EXPECT_EQ("2", row[11]);    // mincharlevel = 2
        EXPECT_EQ("1", row[15]);    // jcn_list
    }
    EXPECT_EQ("SW_FEAT_EMPOWER_DISTANT", featRows[kOwnFeatForce4StartRow + 0].values[0]);
    EXPECT_EQ("SW_FEAT_EMPOWER_SEEKING", featRows[kOwnFeatForce4StartRow + 7].values[0]);

    // PROG-1: Non-Force Lv 30 Class Capstones (341..343) & Lv 38+ Ability Capstones (344..349)
    for (int i = 0; i < 3; ++i) {
        const auto &row = featRows[kOwnFeatProg1StartRow + i].values;
        EXPECT_EQ("0", row[5]);     // allclassescanuse
        EXPECT_EQ("****", row[6]);  // sol_list unset (auto-granted at Lv 30)
        EXPECT_EQ("30", row[11]);   // mincharlevel = 30
    }
    EXPECT_EQ("SW_CAPSTONE_MASTER_OF_COMBAT", featRows[kOwnFeatProg1StartRow + 0].values[0]);
    EXPECT_EQ("SW_CAPSTONE_FOE_SLAYER", featRows[kOwnFeatProg1StartRow + 1].values[0]);
    EXPECT_EQ("SW_CAPSTONE_STROKE_OF_LUCK", featRows[kOwnFeatProg1StartRow + 2].values[0]);
    for (int i = 3; i < 9; ++i) {
        const auto &row = featRows[kOwnFeatProg1StartRow + i].values;
        EXPECT_EQ("1", row[5]);     // allclassescanuse
        EXPECT_EQ("1", row[6]);     // sol_list
        EXPECT_EQ("38", row[11]);   // mincharlevel = 38
    }
    EXPECT_EQ("SW_CAPSTONE_TITANS_POWER", featRows[kOwnFeatProg1StartRow + 3].values[0]);
    EXPECT_EQ("20", featRows[kOwnFeatProg1StartRow + 3].values[16]);   // minstr
    EXPECT_EQ("****", featRows[kOwnFeatProg1StartRow + 3].values[17]); // mindex
    EXPECT_EQ("****", featRows[kOwnFeatProg1StartRow + 3].values[18]); // minint
    EXPECT_EQ("****", featRows[kOwnFeatProg1StartRow + 3].values[19]); // minwis
    EXPECT_EQ("SW_CAPSTONE_BLINDING_AGILITY", featRows[kOwnFeatProg1StartRow + 4].values[0]);
    EXPECT_EQ("20", featRows[kOwnFeatProg1StartRow + 4].values[17]);   // mindex
    EXPECT_EQ("SW_CAPSTONE_UNNATURAL_RESILIENCE", featRows[kOwnFeatProg1StartRow + 5].values[0]);
    EXPECT_EQ("****", featRows[kOwnFeatProg1StartRow + 5].values[16]);
    EXPECT_EQ("SW_CAPSTONE_CUNNING_INTELLECT", featRows[kOwnFeatProg1StartRow + 6].values[0]);
    EXPECT_EQ("20", featRows[kOwnFeatProg1StartRow + 6].values[18]);   // minint
    EXPECT_EQ("SW_CAPSTONE_EXALTED_AWARENESS", featRows[kOwnFeatProg1StartRow + 7].values[0]);
    EXPECT_EQ("20", featRows[kOwnFeatProg1StartRow + 7].values[19]);   // minwis
    EXPECT_EQ("SW_CAPSTONE_OVERWHELMING_PRESENCE", featRows[kOwnFeatProg1StartRow + 8].values[0]);
    EXPECT_EQ("****", featRows[kOwnFeatProg1StartRow + 8].values[19]);

    std::vector<OwnFeatRowDef> extraFeats {
        {ownFeatEndRow(), "SW_SYNTH_FEAT", 52, 53, "i_empathy01", "FEAT_SYNTH", "1", "****", "****", "1", "1", "1", nullptr},
    };
    appendOwnFeatRows(featCols, featRows, extraFeats);
    ASSERT_EQ(ownFeatEndRow() + 1, static_cast<int>(featRows.size()));
    EXPECT_EQ("SW_SYNTH_FEAT", featRows[ownFeatEndRow()].values[0]);
}
