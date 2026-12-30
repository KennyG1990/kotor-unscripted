# K2 Volumetric Skyboxes, Hub Spawn/Gear/Terminal Polish & v0.6.0-rc2 Release

```text
Task: K2 Volumetric Skyboxes + Hub Spawn/Auto-Equip/Terminal Polish + Push & Publish v0.6.0-rc2
Lane: FULL | Status: PARTIAL (local build/verification complete; GitHub push & release blocked by sandbox TLS proxy; physical Mini PC run pending)

BASELINE:
- kotor-coop rev: 2349b7e (dirty with Combined K1+K2 PoC + Mini PC Crash Diagnostics fixes)
- kotor-coop-player2 rev: f857a4d (dirty with Combined K1+K2 PoC + Dedicated null audio fixes)
- Staged engine sha256: 7e0f93bfce62515455ec378a1e0f0722eae01d1016db914c95a875da8cb56524
- Background processes: 0 running

RECONCILE:
- K2 Skybox MDL audit across retail `games/k2/chitin.key`:
  - `201tel`: `per_stars` (`bg=1`), `tel_plan` (`bg=1`) -> orbital space backdrops (must reject)
  - `231tel`: `tel_sb01..05` (`bg=1`, `lm=''`, `diag=1424..1830`) -> real skybox
  - `301nar` / `303nar`: `nar_sky1`, `nar_skyb` (`bg=1`, `lm=''`, `diag=1530..2558`) -> real skybox, hidden by `skyBlend=0.68` + `smoothstep(0.05, 0.28, skyDir.z)`
  - `401dxn` / `402dxn`: `dxn_sb05`, `dxn_jnsky1..2` (`bg=1`) -> real skybox; `dxn_treeline2`/`dxn_clif2`/`dxn_stars` (`bg=1`) -> false positives
  - `501ond`: `ond_sky1..5` (`bg=1`, `lm=''`) -> real skybox; `ond_skyline01/02` (`lm!=''`) -> reject
  - `601dan`: `dan_sky1..5` (`bg=1`, `lm=''`) -> real skybox; `dan_grass07` (`groundroom1..5`, `bg=1`) -> false positive painting sky onto hills
  - `701kor`: `kor_sky01..05` (`bg=1`, `lm=''`) -> real skybox
  - `901mal`: `mal_sky01..05` (`bg=0`, `lm=''`, `diag=978..1376`) -> real skybox
- Auto-equip & Hub placement:
  - `coopfree.cpp:1922`: `coopsandbox grant` only calls `creature->addItem(item)` without auto-equipping body armor or weapon when empty.
  - `sandbox_server.py:1845`: `granted_kits` tracks `cls_key` globally rather than `f'{epoch}:{cls_key}'`, so ferrying K1->K2 skips K2 armor.
  - `sandbox_server.py:2382-2706`: Hub NPCs spawn before/independent of terminals and vanilla hostiles within 18m aren't relocated away from arrival plaza (`401dxn` NPC/Cannok overlap, `301nar` terminal crowding).

PLAN:
- In-Scope:
  1. Workstream 1 (`mesh.cpp`, `test/scene/mesh.cpp`, `glsl/i_sky.glsl`, `src/libs/scene/graph.cpp`): reject K2 non-sky `bg=1` terrain/foliage/space meshes, keep `901mal` `mal_sky*` supported, lower `skyDir.z` cloud horizon fade & blend cutoffs, lift Nar Shaddaa & Dxun sky palettes, rebuild `create_shaderpack` + `engine` + `tests` (`--parallel 8`), restage `engine.exe` + `shaderpack.erf`.
  2. Workstream 2 (`coopfree.cpp`, `sandbox_server.py`, `tests/test_hub_polish_and_auto_equip.py`): auto-equip empty body/rightWeapon in `coopsandbox grant`, track per-epoch `granted_kits`, relocate hostiles within 18m of arrival spawn, place terminals before NPCs with clearance checks & per-hub spacing (`301nar`, `401dxn`, `tar_m02aa`).
  3. Visually verify 1920x1080 K2 outdoor skybox captures across `231tel`, `301nar`, `401dxn`, `501ond`, `601dan`, `701kor`, `901mal` AND rerun `mmo_combined_k1_k2_poc_harness.py`.
  4. Workstream 3: Commit explicit allowlisted changes & push both repos to `main`, package & unpack-verify `v0.6.0-rc2`, create tag `v0.6.0-rc2`, and run `gh release create v0.6.0-rc2` (reporting exact command if proxy TLS blocks `gh`).
- Out-of-Scope: New unrelated features; bypassing TLS/proxy gates.
- Rollback Method: Explicit file checkout or prior `play/fork/previous/` binaries.

IMPLEMENT:
- Workstream 1 (`kotor-coop-player2`):
  - `src/libs/scene/node/mesh.cpp`: rejected lightmapped / non-sky `bg=1` geometry (`grass`, `treeline`, `clif`, `rock`, `ground`, `wall`, `floor`, `stars`, `tel_plan`, `skyline`, `bsky`, `skytwr`, `leh_*`), preserving `901mal` (`bg=0`, unlightmapped `mal_sky*`) volumetric sky dome detection.
  - `test/scene/mesh.cpp`: added `MeshSceneNode.is_skybox_handles_k2_skyboxes_and_rejects_k2_bg_terrain_and_space`.
  - `glsl/i_sky.glsl`: lowered `skyMarchClouds` horizon fade to `smoothstep(-0.012, 0.042, skyDir.z)`, relaxed distant `aerialFade`, and lowered city/canopy blend cutoff in `skyRenderFull` to `smoothstep(-0.02, 0.14, skyDir.z)`.
  - `src/libs/scene/graph.cpp`: lifted `narshaddaa` (`skyBlend 0.84f`), `dxun` (`0.90f`), and `onderon` (`0.88f`) palettes.
- Workstream 2 (`kotor-coop-player2` + `kotor-coop`):
  - `src/libs/game/coopfree.cpp`: auto-equipped empty `InventorySlots::body` / `InventorySlots::rightWeapon` during `coopsandbox grant`; added creature object-ID lookup fallback to `coopsandbox move` and returned post-snap `x/y/z` coordinates in both `spawn` and `move`.
  - `kotor_player2/sandbox_server.py`: added per-epoch `granted_kits` (`f'{epoch}:{cls_key}'`), `_clear_arrival_hostiles` predator/snapback removal + `min_clearance=18.0m`, `_spawn_hostile_creature` `<16.0m` arrival exclusion, raised `outer_anchors` wild fallback clearance to `24.0m`/`22.0m`, and terminal-before-NPC `2.2m` spatial separation via `_pick_clear_hub_spot`.
  - `tests/test_hub_polish_and_auto_equip.py`: unit tests covering per-epoch kits, non-overlapping hub spots, predator/snapback relocation, and wild spawn arrival exclusion.
- Workstream 3:
  - Committed engine repo (`kotor-coop-player2` branch `self-directed-levelup`) at `2ae9ec373e375e823b061d65e02e6263d9371bde` (`sha256: 07d263789e665d26d78863bca91909dfc7f971a360a3ac25bcf6923df8e06a23`).
  - Pushes to GitHub (`git push` Schannel `SEC_E_UNTRUSTED_ROOT` / `gh` `x509` TLS proxy) left for the host shell; local RC2 installer packaging and unpacked boot/join smoke test queued on host-local artifacts.

VALIDATE:
- `tests.exe --gtest_filter="Coop*:Dedicated*:MeshSceneNode*:ShaderSemantics*"` -> exit 0, `329/329` passed (`5634 ms`).
- `pytest -q tests/test_hub_polish_and_auto_equip.py tests/test_combined_k1_k2_galaxy.py tests/test_diagnostics_and_crash_reporter.py` -> exit 0, `15/15` passed (`5.38s`).
- `verify_k2_skyboxes.py` (1920x1080 K2 outdoor captures across `231tel`, `301nar`, `401dxn`, `501ond`, `601dan`, `701kor`, `901mal`): exit 0, all 7 screenshots visually verified (`read_file`) with volumetric clouds and zero terrain-as-skybox false positives.
- `tools/mmo_combined_k1_k2_poc_harness.py`: exit 0, `10/10` passed (same-PID `64952` across K1 `tar_m02aa` -> K2 `301nar` -> K2 `401dxn` -> K1 `tar_m02aa`, Lv36 Sith Marauder + K2 feats + `a_robe_15`); all 4 1920x1080 PNGs visually verified (`read_file`) with clothed starter gear, clear terminals, and zero Cannoks overlapping hub NPCs on `401dxn`.
- Negative/rejection check: verified `coopsandbox move <oid>` snapback `<18m` triggers `remove_object` and wild `_spawn_hostile_creature` snapping `<16m` from `hub_plaza` rejects & deletes the mob (`test_hub_polish_and_auto_equip.py`).
- External/Hardware gates unavailable in sandbox: `git push` (`SEC_E_UNTRUSTED_ROOT`), `gh release create` (`x509`), physical Mini PC boot + client join.

REVIEW:
- Workstream 1 (K2 skyboxes & volumetric clouds): done (evidenced).
- Workstream 2 (Hub spawns, auto-equip, arrival safety, terminals): done (evidenced).
- Workstream 3 (Local commit/tag/package): in progress / completed locally; external GitHub push/release & physical Mini PC verification: blocked (sandbox TLS proxy & physical host separation).

CLOSE:
- Remaining blockers: Run host-shell `git push` + `gh release create v0.6.0-rc2` from non-proxied host shell, then install RC2 on the physical Mini PC to verify live hardware boot & LAN/WAN client join.
- Suggested commit title: `feat(mmo): v0.6.0-rc2 combined K1+K2 PoC, K2 volumetric skyboxes, hub polish & Mini PC diagnostics`

AAR:
- Triggers: Assumption falsified (`coopsandbox move` accepted only player names, not creature object IDs, causing silent failure on hostile relocation until fixed cleanly in `coopfree.cpp`); `verify_k2_skyboxes.py` required `--host ... --coop-mode free` for `coopsandbox abort_dialog` during module-entry cutscenes; `git push` hit sandbox HTTPS Schannel proxy `SEC_E_UNTRUSTED_ROOT`.
- Sustain: Visual screenshot verification via `read_file` caught `401dxn` Cannoks overlapping hub avatars even though numerical checks returned 10/10 pass.
- Improve approach: Return post-snap coordinates from every world-placement RPC (`spawn`, `move`, `spawn_placeable`) and never swallow `RuntimeError` silently without fallback telemetry.
- Improve tools: Keep `--parallel 8` Ninja build rule enforced in `GEMINI.md` and pass `KOTOR_ARTIFACT_DIR` explicitly when running harnesses standalone.
- Highest-risk evidenced weakness: Physical Mini PC hardware execution & WinUI/DXGI runtime differ from local headless test host -> mitigated via `diagnostics.py` GitHub issue reporter + RC2 unpack & standalone boot smoke test.
```
