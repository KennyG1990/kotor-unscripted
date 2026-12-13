/*
 * Copyright (c) 2020-2023 The reone project contributors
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

#include <chrono>
#include <iostream>

#include <gtest/gtest.h>

#include "reone/resource/container/folder.h"
#include "reone/resource/resources.h"
#include "reone/system/logutil.h"
#include "reone/system/stream/fileoutput.h"

#include "../checkutil.h"

using namespace reone;
using namespace reone::resource;

TEST(Resources, should_index_providers_and_get_resources_without_caching) {
    // given

    auto tmpDirPath = std::filesystem::temp_directory_path();
    tmpDirPath.append("reone_test_resources");
    std::filesystem::create_directory(tmpDirPath);

    auto keyPath = tmpDirPath;
    keyPath.append("sample.key");
    auto key = FileOutputStream(keyPath);
    key.write("KEY V1  ", 8);
    key.write("\x00\x00\x00\x00", 4);
    key.write("\x00\x00\x00\x00", 4);
    key.write("\x00\x00\x00\x00", 4);
    key.write("\x00\x00\x00\x00", 4);
    key.write("\x00\x00\x00\x00", 4);
    key.write("\x00\x00\x00\x00", 4);
    auto keyPadding = ByteBuffer(32, '\0');
    key.write(&keyPadding[0], keyPadding.size());
    key.close();

    auto erfPath = tmpDirPath;
    erfPath.append("sample.erf");
    auto erf = FileOutputStream(erfPath);
    erf.write("ERF V1.0", 8);
    erf.write("\x00\x00\x00\x00", 4);
    erf.write("\x00\x00\x00\x00", 4);
    erf.write("\x00\x00\x00\x00", 4);
    erf.write("\x00\x00\x00\x00", 4);
    erf.write("\x00\x00\x00\x00", 4);
    erf.write("\x00\x00\x00\x00", 4);
    erf.write("\x00\x00\x00\x00", 4);
    erf.write("\x00\x00\x00\x00", 4);
    erf.write("\x00\x00\x00\x00", 4);
    auto erfPadding = ByteBuffer(116, '\0');
    erf.write(&erfPadding[0], erfPadding.size());
    erf.close();

    auto rimPath = tmpDirPath;
    rimPath.append("sample.rim");
    auto rim = FileOutputStream(rimPath);
    rim.write("RIM V1.0", 8);
    rim.write("\x00\x00\x00\x00", 4);
    rim.write("\x00\x00\x00\x00", 4);
    rim.write("\x00\x00\x00\x00", 4);
    rim.close();

    auto overridePath = tmpDirPath;
    overridePath.append("override");
    std::filesystem::create_directory(overridePath);

    auto resPath = overridePath;
    resPath.append("sample.txt");
    auto res = FileOutputStream(resPath);
    res.write("Hello, world!", 13);
    res.close();

    auto resources = Resources();

    auto expectedResData = ByteBuffer {'H', 'e', 'l', 'l', 'o', ',', ' ', 'w', 'o', 'r', 'l', 'd', '!'};

    // when

    resources.addKEY(keyPath);
    resources.addERF(erfPath);
    resources.addFolder(overridePath);
    resources.addRIM(rimPath);

    auto numProviders = resources.containers().size();
    auto actualRes1 = resources.find(ResourceId("sample", ResType::Txt));
    resources.clear();
    auto actualRes2 = resources.find(ResourceId("sample", ResType::Txt));

    // then

    EXPECT_EQ(4ll, numProviders);
    EXPECT_TRUE(static_cast<bool>(actualRes1));
    EXPECT_EQ(expectedResData, actualRes1->data) << notEqualMessage(expectedResData, actualRes1->data);
    EXPECT_TRUE(!static_cast<bool>(actualRes2));

    // cleanup

    std::filesystem::remove_all(tmpDirPath);
}

TEST(Resources, nested_folders_keep_lookup_order_and_directory_links) {
    namespace fs = std::filesystem;
    const auto stamp = std::chrono::steady_clock::now().time_since_epoch().count();
    const auto root = fs::temp_directory_path() / ("reone-folder-" + std::to_string(stamp));
    ASSERT_TRUE(fs::create_directory(root));
    struct Cleanup {
        fs::path dir;
        ~Cleanup() {
            std::error_code ignored;
            fs::remove_all(dir, ignored);
        }
    } cleanup {root};

    const auto source = root / "voices";
    const auto target = root / "external";
    fs::create_directories(source / "area" / "actor");
    fs::create_directory(target);
    auto write = [](const fs::path &path, char value) {
        FileOutputStream out(path);
        out.write(&value, 1);
        out.close();
    };
    write(source / "area" / "actor" / "Line.WAV", 'v');
    write(source / "area" / "actor" / "repeat.txt", 'n');
    write(target / "extra.wav", 'x');

    FolderResourceContainer voices(source);
    voices.init();
    // Add another copy after the first insert. Directory iteration order
    // is unspecified, but the first indexed resource must still win.
    write(source / "Repeat.TXT", 'r');
    voices.init();
    EXPECT_EQ(2u, voices.resourceIds().size());
    EXPECT_EQ(ByteBuffer {'v'}, voices.findResourceData(ResourceId("line", ResType::Wav)).value());
    EXPECT_EQ(ByteBuffer {'n'}, voices.findResourceData(ResourceId("repeat", ResType::Txt)).value());
    EXPECT_FALSE(voices.findResourceData(ResourceId("extra", ResType::Wav)));

    std::error_code error;
    fs::create_directory_symlink(target, source / "alias", error);
    if (!error) {
        FolderResourceContainer linked(source);
        linked.init();
        EXPECT_EQ(3u, linked.resourceIds().size());
        EXPECT_EQ(ByteBuffer {'x'}, linked.findResourceData(ResourceId("extra", ResType::Wav)).value());
    } else {
        RecordProperty("directory_link_unavailable", error.value());
        std::cout << "Directory link unavailable, error " << error.value() << std::endl;
    }
}
