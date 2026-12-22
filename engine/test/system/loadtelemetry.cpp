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

#include <boost/json.hpp>

#include "reone/graphics/window.h"
#include "reone/system/loadtelemetry.h"
#include "reone/system/threadutil.h"

#include <filesystem>
#include <fstream>
#include <string>
#include <vector>

using namespace reone;

namespace {

class LoadTelemetryTest : public ::testing::Test {
protected:
    std::filesystem::path _tempDir;

    void SetUp() override {
        loadtelemetry::reset();
        _tempDir = std::filesystem::temp_directory_path() / "reone_loadtelemetry_test";
        std::error_code ec;
        std::filesystem::remove_all(_tempDir, ec);
        std::filesystem::create_directories(_tempDir, ec);
    }

    void TearDown() override {
        loadtelemetry::reset();
        std::error_code ec;
        std::filesystem::remove_all(_tempDir, ec);
    }
};

std::vector<boost::json::object> readNdjson(const std::filesystem::path &path) {
    std::ifstream in(path);
    std::vector<boost::json::object> out;
    std::string line;
    while (std::getline(in, line)) {
        if (line.empty()) {
            continue;
        }
        auto val = boost::json::parse(line);
        out.push_back(val.as_object());
    }
    return out;
}

} // namespace

TEST_F(LoadTelemetryTest, DisabledIsNoOp) {
    EXPECT_FALSE(loadtelemetry::isActive());
    EXPECT_FALSE(loadtelemetry::hasError());
    loadtelemetry::emitStage("init", "", "ignored");
    loadtelemetry::recordFileLoaded("foo.2da", "2da", 1.0, true);
    loadtelemetry::emitFatal("load_module", "bar", "should not arm when inactive");
    auto snap = loadtelemetry::stats();
    EXPECT_FALSE(snap.active);
    EXPECT_FALSE(snap.fatal);
    EXPECT_EQ(snap.loadedCount, 0u);
    EXPECT_EQ(snap.errorCount, 0u);
}

TEST_F(LoadTelemetryTest, StreamsValidNdjsonCountersAndThrottle) {
    auto outPath = _tempDir / "boot.ndjson";
    ASSERT_TRUE(loadtelemetry::init(outPath));
    EXPECT_TRUE(loadtelemetry::isActive());

    loadtelemetry::emitStage("mount_k1", "game", "mounting chitin.key");
    // Unforced rapid file_loaded emissions: first 16 flush, then batch by 25.
    for (int i = 0; i < 60; ++i) {
        loadtelemetry::recordFileLoaded("res_" + std::to_string(i), "resource", 0.1, false);
    }
    loadtelemetry::emitFileMissing("ghost_model.mdl", "model", "Model not found");
    loadtelemetry::emitFileMissing("ghost_model.mdl", "model", "Model not found");
    // Player-facing statusLine stays clean of optional missing counts when errors == 0.
    EXPECT_EQ(loadtelemetry::statusLine().find("missing"), std::string::npos);
    loadtelemetry::emitFileError("broken.2da", "2da", "Malformed header");
    EXPECT_NE(loadtelemetry::statusLine().find("errors"), std::string::npos);
    loadtelemetry::emitNetStage("net_listen", "port 27015");
    loadtelemetry::emitStage("ready", "danm13", "world ready");
    loadtelemetry::shutdown();

    auto rows = readNdjson(outPath);
    ASSERT_GE(rows.size(), 6u);
    // Exact final counts should be persisted on the last line.
    const auto &last = rows.back();
    EXPECT_EQ(last.at("kind").as_string(), "ready");
    EXPECT_EQ(last.at("stage").as_string(), "ready");
    EXPECT_EQ(last.at("loaded_count").as_int64(), 60);
    EXPECT_EQ(last.at("missing_count").as_int64(), 1);
    EXPECT_EQ(last.at("error_count").as_int64(), 1);
    EXPECT_FALSE(last.at("fatal").as_bool());
    EXPECT_TRUE(last.contains("ts_ms"));
    EXPECT_TRUE(last.contains("ms"));
    EXPECT_TRUE(last.contains("source"));
    EXPECT_TRUE(last.contains("resource"));
    EXPECT_TRUE(last.contains("detail"));

    // Verify batching suppressed unnecessary per-file flush spam.
    size_t loadedEvents = 0;
    for (const auto &obj : rows) {
        if (obj.at("kind").as_string() == "file_loaded") {
            ++loadedEvents;
        }
    }
    EXPECT_LT(loadedEvents, 60u);
}

TEST_F(LoadTelemetryTest, ScrubsWindowsAndPosixUserPaths) {
    EXPECT_EQ(
        loadtelemetry::scrubPath("C:\\Users\\Alice\\Desktop\\KotOR\\chitin.key"),
        "<USER>/Desktop/KotOR/chitin.key");
    EXPECT_EQ(
        loadtelemetry::scrubPath("Error reading c:/users/Bob/local/mod.rim"),
        "Error reading <USER>/local/mod.rim");
    EXPECT_EQ(
        loadtelemetry::scrubPath("/home/charlie/server/modules/tar_m02aa.rim"),
        "<USER>/server/modules/tar_m02aa.rim");
    EXPECT_EQ(
        loadtelemetry::scrubPath("/Users/dana/Library/save.sav"),
        "<USER>/Library/save.sav");
}

TEST_F(LoadTelemetryTest, FatalSetsStatusLineAndEscapesJson) {
    auto outPath = _tempDir / "fatal.ndjson";
    ASSERT_TRUE(loadtelemetry::init(outPath));
    loadtelemetry::emitFatal(
        "mount_k2",
        "C:\\Users\\SecretUser\\K2",
        "Missing \"chitin.key\"\nline2");

    EXPECT_TRUE(loadtelemetry::hasError());
    std::string status = loadtelemetry::statusLine();
    EXPECT_NE(status.find("LOAD ERROR [mount_k2]"), std::string::npos);
    EXPECT_EQ(status.find("SecretUser"), std::string::npos);

    loadtelemetry::shutdown();
    auto rows = readNdjson(outPath);
    ASSERT_EQ(rows.size(), 1u);
    EXPECT_EQ(rows[0].at("kind").as_string(), "fatal");
    EXPECT_TRUE(rows[0].at("fatal").as_bool());
    EXPECT_EQ(rows[0].at("resource").as_string(), "<USER>/K2");
    EXPECT_EQ(rows[0].at("error_count").as_int64(), 1);
}

TEST_F(LoadTelemetryTest, UnwritablePathDoesNotCrashAndStaysTrackable) {
    // Pass a path whose parent component is an existing regular file so fopen fails cleanly.
    auto blockingFile = _tempDir / "not_a_dir";
    {
        std::ofstream f(blockingFile);
        f << "block";
    }
    auto badPath = blockingFile / "telemetry.ndjson";
    EXPECT_FALSE(loadtelemetry::init(badPath));
    EXPECT_TRUE(loadtelemetry::isActive());
    loadtelemetry::emitStage("mount_k1", "", "ok");
    loadtelemetry::emitFatal("load_module", "badmod", "missing are");
    EXPECT_TRUE(loadtelemetry::hasError());
    EXPECT_NE(loadtelemetry::statusLine().find("bad"), std::string::npos);
}

TEST_F(LoadTelemetryTest, DedicatedWindowStartsHiddenRevealIsSafeNoOpAndStartupStagesStream) {
    reone::markMainThread();
    graphics::GraphicsOptions gopt;
    gopt.dedicatedNoGpu = true;
    gopt.headless = true;
    graphics::Window window(gopt);
    window.init();
    EXPECT_FALSE(window.isRevealed());
    window.reveal();
    EXPECT_FALSE(window.isRevealed());
    window.deinit();
    EXPECT_FALSE(window.isRevealed());

    auto outPath = _tempDir / "startup_stages.ndjson";
    ASSERT_TRUE(loadtelemetry::init(outPath));
    loadtelemetry::emitStage("init", "shaders", "compiling graphics pipeline");
    loadtelemetry::emitStage("mount_k1", "test-install", "indexing game archives");
    loadtelemetry::emitStage("mount_k1", "", "initializing menus and interface");
    loadtelemetry::emitNetStage("net_connect", "127.0.0.1:27016");
    loadtelemetry::emitStage("ready", "manm26ad", "module loaded");
    loadtelemetry::shutdown();

    auto rows = readNdjson(outPath);
    ASSERT_EQ(rows.size(), 5u);
    EXPECT_EQ(rows[0].at("stage").as_string(), "init");
    EXPECT_EQ(rows[0].at("resource").as_string(), "shaders");
    EXPECT_EQ(rows[1].at("stage").as_string(), "mount_k1");
    EXPECT_EQ(rows[1].at("detail").as_string(), "indexing game archives");
    EXPECT_EQ(rows[2].at("stage").as_string(), "mount_k1");
    EXPECT_EQ(rows[2].at("detail").as_string(), "initializing menus and interface");
    EXPECT_EQ(rows[3].at("stage").as_string(), "net_connect");
    EXPECT_EQ(rows[4].at("stage").as_string(), "ready");
}
