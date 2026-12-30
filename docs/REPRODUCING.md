# Preparing another checkout

Windows and Python 3.12 were used for the recorded tests. This checkout contains the Python companion/launcher, automation harnesses, and integrated C++ `engine/` source, not game data or copyrighted assets. Each player supplies their own game. Existing local runtime folders are not reconstructed by cloning GitHub.

## Building the integrated C++ engine (`engine/`) and running tests

See [engine/docs/BUILDING.md](../engine/docs/BUILDING.md) for prerequisite CMake/vcpkg configuration on Windows or Linux. Once configured under `engine/build`:

```powershell
cmake --build engine/build --target engine tests --parallel 8
.\engine\build\bin\tests.exe --gtest_brief=1
$env:NO_PROXY='127.0.0.1,localhost'
python -m pytest tests/ -q
```

To sync atomic spec sheets to GitHub Issues & Project `#9`, or publish a new packaged Windows release, use the pure-Python tools in `tools/`:

```powershell
python tools/sync_github_projects.py --dry-run
python tools/publish_release.py --help
```

## Prepare the pinned v0.5.2 friend package and data copy

From the repository root, these commands stage and inspect the pinned official archives, then copy the explicitly named game resources. They do not launch either engine or change network settings.

```powershell
python tools/prepare.py stage
python tools/prepare.py copy --source 'C:\path\to\your\swkotor'
```

`copy` refuses an existing `test-install` and requires the recorded Steam executable baseline. Other game distributions are not certified by this copying script. Original saves and Override/ReShade are omitted. The manifest and package review stay under ignored `local/`.

For a new checkout only, extract the already verified `packages/KotOR-Coop-v0.5.2.zip` under `candidates/reone-v0.5.2/`. Its top-level package folder is `KotOR-Coop-v0.5.2`. Create distinct `play/host/` and `play/join/` folders and copy the package's top-level runtime files, including its DLLs and `shaderpack.erf`, into each. Do not overwrite an existing runtime or copy an old `reone.cfg`, save folder or log into a fresh runtime. Keep the release's license notices with the extracted package.

The existing workspace is already prepared. Its active demonstration and retained saves must not be replaced by repeating preparation.

## Ordinary play

```powershell
python tools/play.py host --describe
python tools/play.py host --name HostPlayer
python tools/play.py join 'HOST_ADDRESS:27015' --name GuestPlayer
```

The launcher checks the prepared engine against `local/package-review.json`, selects Free Mode, enables host admission, and leaves debug control ports off. `Play-KotOR-Coop.cmd` starts the host. The [friend guide](../FRIEND-SETUP.md) also documents launching the official package directly with the friend's own game paths.

Firewall authorization is specific to each executable path. Preparing or cloning this project does not apply a firewall rule. The existing host rule does not establish router forwarding or outside reachability.

## Recorded harnesses

`tools/smoke_reone.py` runs a scripted host/guest smoke test; `tools/simulate_connection.py` checks the exact prepared host and a restarted guest; `tools/live_demo.py` starts the visible host and a persistent simulated guest. Read each script's arguments and save handling before running it. The latter two refuse existing prepared host saves. Do not delete player saves to bypass that refusal.

Automation uses loopback control ports and test-only tutorial commands. It creates local logs, captures and saves. These scripts have not been rerun as part of publication; the dated validation record describes the runs actually completed.
