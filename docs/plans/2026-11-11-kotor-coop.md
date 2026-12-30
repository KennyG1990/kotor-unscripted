# Two-player KotOR co-op implementation plan

**Goal:** prepare and verify an isolated two-player co-op candidate for the original 2003 game, then establish real separate-PC connectivity.

**Architecture:** first evaluate ChristopherVR's native-engine beta.8 using a private physical copy of game resources and disposable saves. Retain McChaffeeFAF's reone v0.5.2 as a separately identified fallback; its headless control port supports an automated local pair without launching Steam twice.

**Tools:** existing Python 3.12, PowerShell, official pinned Windows ZIP releases; no new compiler or SDK installation is required for package evaluation.

## 1. Record identity and package provenance

- Store private game path, executable identity, OS and source inventory in `local/`.
- Stage both official release archives under `packages/`, validating published SHA-256 before inspection.
- Inspect the ZIP member list without executing any included software; reject traversal or linked entries.
- Store release URLs, tag/commit and archive/member hashes in `local/package-review.json`.

## 2. Create an isolated resource copy

- Use `python tools/prepare.py copy --source <game-dir>` with the explicit source path and fixed workspace destination `test-install/`.
- Copy real files only; never hardlink/junction game resources. Reject reparse points in selected game-resource trees.
- Omit the original saves, Override, ReShade and runtime caches for the initial baseline. Keep copied resource hashes and clearly label the baseline as derived from an already modified installation.
- Require enough disk headroom and refuse an existing destination. A copy failure leaves an unready copy; never launch it.
- Verify the copied executable and all selected resources against hashes obtained while copying. Create an empty private save directory.

## 3. Obtain the explicit installation/account permission required by AGENTS.md

- Present exact versions, verified archives, candidate directory, modifications and validation limits.
- Ask once to install and execute the candidates against the isolated copy, including Steam launch if needed by the original executable. No game install/save writes, firewall/router changes, public posting or additional software installs are included.
- This is required by the user-invoked repository's `AGENTS.md`, ground rules 1 and 2. Stage everything reviewable first.

## 4. Validate native candidate after permission

- Extract the verified beta.8 ZIP to `candidates/native-beta.8/` only.
- Confirm CLI flags from its exact tagged source and use explicit `install --game-path <test-install> --no-firewall`; never run auto-detect/no-argument setup.
- Back up copied files before modification, inspect the resulting file diff and run its read-only install check.
- Launch only the copied executable, using disposable saves. Capture startup and Co-op menu behavior. If the Steam wrapper redirects execution to the original game, stop that test; do not test the original installation.
- Record single-client results honestly; paired native co-op requires a second permitted client and separate-PC testing.

## 5. Validate reone fallback after permission

- Extract v0.5.2 separately. Read launcher/control options and adapt the public shared harness to workspace parameters and current protocol without claiming historical gates ran unchanged.
- Give host/guest independent writable runtime directories; target the isolated resources with `--game`, `--hud k1`, no optional K2 data, localhost control ports and a distinct UDP host port.
- Gate join, two players, companion assignment, module identity, replica health, movement observed on both peers, dialogue and shutdown. Record exact arguments, hashes and raw outputs.
- Run further gameplay gates only when basic paired behavior passes. No full campaign claim without natural campaign evidence.

## 6. Separate-PC acceptance and handoff

- Produce a player guide for the exact selected release and a shareable official download link (never redistribute game files).
- Friend uses their own compatible game and selected mod version. Online joining remains unverified until both computers connect and movement, dialogue, combat, travel and save/rejoin are observed.
- Router/firewall/tunnel changes, if needed, are a separately reviewable decision. Do not promise Steam relay support: neither selected release supplies it.

### Hosting rule checkpoint — 2026-11-11

The exact Windows Firewall rule was applied through an administrator prompt and independently verified in active policy: enabled inbound Allow, UDP 27015, exact isolated host program, Private/Public profiles, status OK. Router/tunnel changes and genuinely outside connectivity are still pending; no such change or internet test is claimed.

### Connection simulation — 2026-11-11

Use the exact prepared host and join executable paths, with host UDP 27015 and explicit host approval enabled, against disposable runtime state under `local/connection-simulations/`. A second real game client connects to this PC's LAN address, creates its own character, waits for host admission, moves, exchanges local test chat, disconnects, restarts and rejoins without character recreation. Record whether the rejoin needs renewed approval. Capture both rendered views and shut down only the owned test processes. Do not touch router configuration or label this same-PC test as outside reachability evidence.

### Visible live demo — 2026-11-11

Launch the prepared host visibly and the guest as a hidden real client. Extend the existing driver only with explicit visibility/audio options. A separate hidden Python helper owns the guest and keeps it connected while the user controls the visible host. Bootstrap a fresh isolated demo through the opening tutorial, admit an independently generated SimulatedFriend, verify movement in the host view, then disable all tutorial auto-answering before handoff. Use ordinary network movement intents for nearby pacing/following; do not move the user's character or answer their dialogue after handoff. Capture the actual host window and leave it open. Stop the guest/helper when the user closes the host; preserve the isolated demo saves since the user may continue playing. Do not alter the installed retail game, router, or approved firewall scope.
