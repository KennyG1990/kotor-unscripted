# KotOR 1 co-op investigation

Date: 2026-11-11. Goal: two players on separate PCs; one hosts, the friend uses their own character.
Status: reone v0.5.2 Free Mode passed 32 scripted local paired-client checks. Internet hosting pending.
Private machine details and original captures belong under `local/`.

## Observed in owning sources

- The shared playbook has existing KotOR research and a two-client harness: https://github.com/cranebeaker/coop-anything/tree/main/games/kotor
- Its write-up was updated on October 21 and still describes McChaffeeFAF's fork as source-only. The October 26 v0.5.2 release has a 20,283,410-byte Windows ZIP and published SHA-256. The write-up's source-only, no-CI, and unmerged-packaging-fix guidance must not be used as current setup instructions. https://github.com/McChaffeeFAF/kotor-coop/releases/tag/v0.5.2
- The fork uses reone, an engine replacement. Story Mode lets a guest control a companion; Free Mode allows separate characters. Direct UDP defaults to 27015. All peers need v0.5.2 (protocol 15). Source docs have an older protocol-number reference; the release takes precedence.
- ChristopherVR's separate project hooks the retail KotOR 1 engine. Latest observed release is v0.1.0-beta.8, published November 3. It supplies a 37,704,156-byte Windows ZIP with published SHA-256. https://github.com/ChristopherVR/kotor-coop/releases/tag/v0.1.0-beta.8
- The native mod supports independent characters, personal inventory and credits, shared enemies and story progress, and direct joining. Internet play between independent PCs and a complete natural two-player campaign remain unverified in the project's own readiness statement. https://github.com/ChristopherVR/kotor-coop/blob/main/docs/RELEASE-READINESS.md
- The native mod writes files beside the executable, changes the copied configuration, and uses co-op/automatic save slots. Its installer supports an explicit game path and `--no-firewall`. Never run its no-argument auto-detect setup on this machine: that could select the original installation. https://github.com/ChristopherVR/kotor-coop/blob/v0.1.0-beta.8/src/KotorCoop.Agent/Commands/InstallCommand.cs
- Native paired testing with two Steam copies on one PC is not supported by its documented rig. We have only verified that a Steam install is available; ownership/availability of a GOG copy is unknown. A native single-client test cannot prove paired co-op. https://github.com/ChristopherVR/kotor-coop#what-you-need

## Observed locally

- Steam KotOR 1 is installed. Its executable version/build/SHA-256 match the identity documented by the shared playbook. Exact private paths and identity are in `local/game-identity.json`.
- The installation includes graphics modifications, ReShade and Vortex symbolic links. A direct linked clone could retain references outside the test workspace. Isolate real game resources, omit Override/ReShade from the initial baseline and create fresh disposable saves. Do not call that baseline a verified stock Steam installation: some game data may already have been modified.
- No installed game or saves were modified during discovery.
- Windows CIM OS querying was denied. OS version was obtained using .NET instead; no elevation or service action was used.

## Inferred

- A new networking implementation is unnecessary before testing existing releases.
- The native beta is the first candidate for preserving the original game and independent player characters. The reone fork is the fallback and permits an account-free, local headless host/guest test.
- A verified checksum establishes agreement with the release publisher, not runtime correctness.

## Unknown / not yet proved at discovery

- At discovery, runtime was untested. The later local results below resolve that initial uncertainty for reone only. Compatibility with the existing graphics mods, two-PC internet reachability, the friend's exact game/build/mods, full campaign progression, and long-session reliability remain unverified.
- The friend will need their own game and the same selected co-op version. The friend has not been contacted.

## Searches performed

- Shared directory, KotOR write-up/notes/harness listing, public issues #100 and #138, merged PR #101; no open KotOR PR appeared in the query.
- Owning READMEs, tagged installer sources, recent release metadata and open-issue lists for McChaffeeFAF/kotor-coop and ChristopherVR/kotor-coop.
- Web searches for KotOR co-op/multiplayer, GitHub engine forks, and the native mod's Nexus page. Social claims were discovery leads, not validation.
- No Discord login, private account access, source publication, game claim, messages or PR actions were performed.

## Playbook correction to prepare for review

Update the shared write-up/directory to distinguish the native engine-hooking beta from the reone fork; replace obsolete source-only setup instructions with pinned releases; keep original automation results tied to alpha-0.4.0 and localhost; do not transfer those results to newer packages or claim internet/campaign certification. No upstream change is published in this session.

## Preparation results

- Both official Windows ZIPs were downloaded and every archive member hashed without executing included software. Archive SHA-256 matches the GitHub release digests; the complete member manifest is private in `local/package-review.json`.
- Original game resource files were physically copied and verified: **15,363 files / 3,596,661,059 bytes**. Original saves and Override/ReShade were omitted. No links were created. Exact source/destination and each file hash are in ignored `local/game-copy-manifest.json`.
- The upstream hub was read through the connected public GitHub tool at main commit `a71be2ca706c5d6e4edc02f957e0081fd2742e43`; this workspace is a separate pre-existing repository, so no `git pull`, branch switch or change to its Git metadata was performed.
- One non-admin CIM read was denied and the sandbox's direct download attempt failed DNS resolution; the scoped download escalation was automatically approved and both transfers completed. There was no automatic approval rejection.
- At the end of preparation, no runtime/network test had run and installation was the next step. The installation and test results are recorded below.

## Installation and runtime results

Scope: both candidates installed and tested in the workspace copy, including Steam if needed. No firewall or router changes and no writes to the installed game or original saves. The friend brings their own character and this side hosts. A firewall rule was added later (below); router changes remain excluded.

- ChristopherVR beta.8: installed only into the disposable copy with `--no-firewall --windowed`. Its file-layout checks passed. A sandbox launch failed with Illegal System DLL Relocation; a scoped unsandboxed launch of that same copy reached a Steam error dialog: **Application load error 5:0000065434**. No co-op plugin log was created. Steam was running. A copied-launch/Steam validation problem is inferred, not established by the error code alone. No bypass or original-install modification was attempted. The dialog/process was closed.
- McChaffeeFAF v0.5.2: `--help` confirmed the current runtime options. A sandboxed pair did not open its control port; that process was terminated. The same package outside the sandbox opened both local control ports and ran the game.
- Story Mode: **22 passed, 0 failed**. Real host/guest over localhost UDP, tutorial module, companion control/movement, authoritative position convergence, shared party credits, shared pause and clean shutdown.
- **Free Mode: 32 passed, 0 failed** in the final run. The bot completed opening locker/equipment steps and party selection, generated a guest named GuestHero, observed the guest outside the host's party, moved it from the guest and compared the host/replica positions, confirmed separate host/guest credits, guest character file persistence, shared pause/resume, both rendered views and clean shutdown.
- The Free Mode guest was quick-generated through `coopnewguest`; that does not verify the whole ordinary character creator UI. The smoke suite does not gate combat, later travel, natural save/reload/rejoin, stores/minigames, long sessions, two-PC internet use or a campaign completion.
- Failed test-driver iterations are retained privately. They included use of the client-only coopdump against a host, an arbitrary destination beyond the walkmesh, treating Free Mode as a companion slot, and failure to handle later tutorial dialogue and party selection. The auto-skip reply command is one-based (source subtracts 1); `pickreply` is zero-based. An incorrect interim diagnosis was explicitly corrected.
- Native added files and overlay assets were moved into private capture folders. No native plugin DLL remains in the data copy, Override is empty, and the copied root core files match the original manifest. No firewall uninstaller was invoked.
- The ready launcher selects Free Mode and fresh private runtime state, with no test credits/auto-skip/control port. Host and join launch arguments were inspected using its `--describe` mode.
- Before the firewall change, the rule was prepared but unapplied, the account was non-admin, and no existing rule was found for this new executable path. Exact network information is private.
- The actual ready launcher was invoked. Its log confirmed the expected build and a Free Mode host on UDP 27015, with rendering active for about a minute. A later process check found no matching running host; the cause of exit was not observed, so no claim is made that it was left open or that the ordinary main-menu flow was visually certified. The Windows UI tool connection was interrupted/reset during that check. The two scripted-client rendered captures were inspected successfully.
- The source installation's executable still matches its recorded SHA-256; its configuration still matches the pre-test backup. All save writes observed in the tests were in their private runtime directories; the data copy's saves directory remained empty.

## Firewall change — 2026-11-11

- Scope is **this specific rule**, not router configuration: inbound UDP 27015, exact isolated `play/host/engine.exe`, Private/Public profiles.
- The reviewed helper ran through a Windows administrator prompt and exited 0. No Windows security UI was automated, and the process-local execution-policy flag did not change a persisted policy.
- A separate read of ActiveStore verified one enabled local Allow rule with the exact program, inbound direction, UDP protocol, port 27015 and both profiles. PrimaryStatus was **OK**. Private records: `local/firewall-application.json` and `local/firewall-independent-verification.json`.
- Router/tunnel configuration is unchanged. Outside reachability, the friend's connection, and campaign completion remain unverified. The prior 32-check localhost result has not been relabelled as an internet test.

## Simulated player connection — 2026-11-11

- Before the run, no engine or retail KotOR process/listener on UDP 27015 was found. The prepared host firewall rule was independently rechecked as enabled, inbound Allow, UDP 27015, exact prepared executable, Private/Public, status OK.
- The new test launched the **exact** `play/host/engine.exe` on **UDP 27015** with explicit host approval enabled. A separate real `play/join/engine.exe` connected through the same PC's LAN IPv4 address. Logs/support files and guest character state were private under `local/connection-simulations/`.
- **32 passed / 0 failed**: initial join pending approval, no controlled avatar before admission, host approval, separate character named SimulatedFriend outside the host's party, 103 replicated objects with zero unmatched/violations at the checked point, actual movement with host/guest position agreement, chat in both directions, guest disconnect, full guest-process restart and rejoin without character recreation or a second approval, clean replication after rejoin, and clean shutdown of both test clients.
- This is an automated same-PC game-client test through its LAN address. It is not a connection from a second PC or the internet and does not exercise the router/WAN path. Quick-generated guest creation and scripted host approval do not certify ordinary physical UI input.
- The host's play directories initially had no save/config state. The engine generated an autosave and area checkpoint beside the host executable rather than in its process working directory. Both test-created folders were preserved under the private run's `captured-host-saves/`; the previous absent play save directory was restored. No existing player saves were overwritten. Future simulation runs refuse existing play save entries and archive their own generated saves.
- A separate read-only `HNetCfg.NATUPnP` query returned a collection but no entry for external port 27015 / UDP (`0x80070002`). No Add, Remove or Edit method was called. Manual router forwards and WAN/CGNAT remain unknown. API scope: https://learn.microsoft.com/en-us/windows/win32/api/natupnp/nf-natupnp-iupnpnat-get_staticportmappingcollection and https://learn.microsoft.com/en-us/windows/win32/api/natupnp/nf-natupnp-istaticportmappingcollection-get_item.
- Public write-up stays at automated, with no internet/full-campaign claim. Exact private endpoint, transcripts, process launch parameters, before/after state and rendered captures are retained locally; no publication or contact with a friend occurred.

## Visible persistent guest — 2026-11-11

- No pre-existing game/UDP 27015 listener or prepared play saves were found before launch. The current computer-use skill was located at the updated bundled version after the earlier path had disappeared.
- Extended the existing driver with optional host visibility/audio flags, preserving hidden/muted defaults for prior tests. A hidden Python helper launches the exact prepared host visibly, and the prepared guest hidden, using the isolated data copy and Free Mode.
- A fresh DemoHost game was bootstrapped through the opening locker/equipment flow. SimulatedFriend joined as an independent character, was admitted, and moved over the real network command path. The host-rendered capture shows the guest and its label.
- After setup, host tutorial auto-answering was explicitly disabled. The persistent loop reads host state and only sends movement to the guest. It paces while nearby, follows if the host leader moves farther away, and waits through host menus/conversations. It does not answer the host's dialogue or move the host's character.
- At handoff, the helper, visible host and hidden guest were running/responding; UDP 27015 belonged to the prepared host. Later state showed the host leader and guest at new nearby positions, with additional guest movement commands. Exact process IDs, control ports and poses stay in ignored local records.
- A Windows screenshot request timed out waiting for app approval. No Windows UI input or security prompt bypass was attempted afterward. The game's own rendered capture was inspected instead; this does not claim a successful OS-level screen capture or foreground activation.
- The guest/helper is intentionally left alive for the demo. It stops when the host is closed; a helper failure after handoff leaves the host running. Demo saves are preserved in the isolated prepared host runtime. No router, firewall or retail-install change was made during this step.
