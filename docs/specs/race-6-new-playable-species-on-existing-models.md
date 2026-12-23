---
id: RACE-6
title: New Playable Species on Existing Game Models (Selkath, Ithorian, Jawa, Gamorrean; Droids Researched)
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, character, graphics, networking, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{include/reone/game/{species.h,d20/{speciestraits.h,sw5erules.h,tacticalabilities.h}},include/reone/resource/k2merge.h,include/reone/scene/node/mesh.h,src/libs/game/{species.cpp,coopfree.cpp,coopgame.cpp,darksidecorrupt.cpp,companionbrainrunner.cpp,d20/{speciestraits.cpp,tacticalabilities.cpp},gui/{actionbar.cpp,chargen.cpp,chargen/portraitselect.cpp},object/creature.cpp},src/libs/resource/k2merge.cpp,src/libs/scene/{graph.cpp,node/mesh.cpp}}
commits: gemini/race6-phase0 (Phase 0); gemini/race-6-phase1 (Phase 1 Selkath)
validation: VERIFIED (Phase 1): ENGINE_SHA256 a52b9888be304df6e5b2ba8573974e7b910a0ff4146f9e74ff988fa7fc516115; C++ GTest targeted 162/162 & full 4489 ran (4476 passed, 13 skipped, 0 failed); pytest 4604 passed / 12 skipped; ruff clean; live K1+K2 + Win32 Debug Heap 3-round shard redirect (0 crashes, 0 orphans, 3x 1080p PNGs inspected); friend_seat_bot_check 9/9; smoke free 32/32 & story 24/24 -> validation/2026-12-23-race6-phase1-selkath.json
---

# [RACE-6] New Playable Species on Existing Game Models (Selkath, Ithorian, Jawa, Gamorrean; Droids Researched)

> **Approved by Ken, 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): greenlit as drafted. Each "Flag for Ken" and Open Decision below is settled as listed in #182's ruling comment: the drafted or recommended option, or SW5e's rule as written where none was drafted. Phase 0 empirical gate results are now complete below to settle Open Decisions 1-3 before Phase 1 implementation.

## Problem

SW5e lists many species KotOR's world already shows as NPCs: Selkath on Manaan, Ithorians, Jawas, Gamorreans, and droids. Players ask for them, but the RACE-1 registry only knows two kinds of body: Tier 1 (full armour, head swap) and Tier 2 (fixed attire with full animations). These NPC models are a third kind, and whether they can carry weapons and play the player's animations was unknown. Phase 0 establishes the exact retail model/animation/attachment facts across KotOR I and KotOR II before Phase 1.

## Reconciliation

- **Exists, reused:** the species registry (`SpeciesSpec`, `allPlayableSpecies`, `findPlayableSpecies`), `SpeciesLook` replication (RACE-2), the chargen species picker (`gui/chargen.cpp`), `coopsandbox set_species`, RACE-4 portraits, RACE-3's eyes-only rule for aliens, and RACE-5's trait table (new species add rows there, not a new trait system).
- **Checked in the game data (appearance.2da & binary MDL/chitin.key):**
  - **Selkath (`N_Selkath` / `N_SelkathCr`, K1/K2 rows `40, 259, 260, 335, 336`, `L`; plus `323` `Lite_Selkath_01` `L_Selkath`):** `37` unique anims in K1/K2 (`cwalk`, `crun`, `cpause1/2`, `cdie`, `cdead`, `creadyr`, `creadyrtw`, `g0a1/2`, `m0a1/2`, `b0a1/2`, `m0d1/2`, `m0p1/2`, `cdodgeg`, `choke`, `whirlwind`, `tlknorm`, `usecomp`), BOTH `rhand` & `lhand` hooks, `camerahook` Z `1.714m`. Melee/blaster/lightsaber attach visually on `rhand`; armor leaves body intact. Uses creature combat (`g0a*`/`m0a*`/`b0a*`), NOT humanoid `g2a*` saber forms.
  - **Gamorrean (`C_Gammorean`, K1/K2 rows `68, 240, 241, 242, 337`, `S`):** `33` K1 / `34` K2 unique anims (`cwalk`, `crun`, `cpause1/2`, `cdie`, `cdead`, `creadyr`, `g0a1/2`, `m0a1/2`, `m0d1/2`, `m0p1/2`, `cdodgeg`, `choke`, `whirlwind`, `tlknorm`, plus `crushdamage` in K2), `camZ=1.698m`, **NO `rhand` node** (has `lhand` + `rhand_g -> weapondummy -> waraxe_001` baked **right-hand** battle axe, while `lhand` stays empty) and **NO `b0a*` blaster anims**; equipped vibrosword/blaster/lightsaber do not attach visually.
  - **Ithorian (`C_Ithorian`, K1 rows `72, 243, 244`; K2 rows `72, 243, 244, 499`, `S`):** `16` unique anims in K1/K2 (`cwalk`, `crun`, `cpause1/2`, `cdie`, `cdead`, `ctaunt`, `cvictory`, `tlknorm`, `listen`), **NO `rhand`/`lhand`**, **ZERO attack/Force anims**, `camZ=1.647m`.
  - **Jawa (`C_Jawa`, K1/K2 row `73`, `S`):** Has `rhand` & `lhand` (vibrosword/blaster/lightsaber visually attach!), `camZ=1.066m` (`0.568m` below K1/K2 `human_male` `1.634m`, `0.527m` K1 / `0.472m` K2 below `human_female` `1.593m`/`1.538m`, and `0.648m` below `Selkath` `1.714m`; `sizecategory=3` in retail 2DA requiring Small override), **ONLY `10` unique anims** (`cwalk`, `crun`, `cpause1/2`, `ctaunt`, `cvictory`, `chturnl/r`, `cwalkinj`, `tlknorm`) — **ZERO combat, ZERO `cdie`/`cdead`, ZERO Force anims**.
  - **NPC Droids (`C_DrdProt` `L` rows K1 `63,233-235` / K2 `+507`; `C_DrdAssassin` `L` `56`; `C_DrdWar` `L` `66,236-239`) vs Party Droids (`P_HK47` `F` K1 `1,3` / K2 `1,3,538,539`; `C_DrdAstro` `F` K1 `57,231,232` -> `p_t3m3`, K2 `2,57,231,232` `p_t3m4`):**
    - `C_DrdProt` (`29` K1 / `28` K2 unique anims, `lhand` only, `camZ=1.606m`): no `rhand`, no `m0a*`/`b0a*`, `disabled` state only; K2 drops `m0d1/2` & `m0p1/2` (adding alignment poses).
    - `C_DrdAssassin` (`35` K1 / `31` K2 unique anims, `camZ=1.719m`) & `C_DrdWar` (`34` unique / `35` raw in K1, `31` in K2, `camZ=1.622m`): baked-in integrated rifle (`rhand=False`, `lhand=False`); have `b0a1..4`, `g0a1/2`, `castout1/2` (and `m0d1/2`/`m0p1/2` in K1 only).
    - `P_HK47` (`74` unique / `75` raw in K1, `78` unique / `79` raw in K2, `camZ=1.853m`, `rhand=True`, `lhand=True`): `walk`/`run`/`die`/`g5r1`,`g6r1`,`g7r1`,`g9r1` (plus `g8r1` in K2)/`b5a1..4`,`b6a1..4`,`b7a1..4`,`b9a1..4`/`castout1/2` + dialogue `2/7` (`tlknorm`, `listen`; lacks `tlkplead`, `tlkforce`, `tlksad`, `greeting`, `usecomp`); blaster/lightsaber attach cleanly on `rhand`.
    - `C_DrdAstro` -> `p_t3m3` (`67` unique K1) / `p_t3m4` (`71` unique K2) (`F`, `camZ=0.811m`/`0.836m`): locomotion/death/dialogue (`7/7`) + `b5a*`/`b6a*`/`g5r1`/`g6r1`/`castout1/2`; NO external `rhand`/`lhand` weapon attachment (internal droid emitter visuals).
  - No Bothan model exists in KotOR or KotOR II, so Bothan is out of scope.
- **Engine fact:** `Creature::parseModelType` maps `S` and `L` to `ModelType::Creature`, `F` to `ModelType::Droid` and `B` to `ModelType::Character`. `Creature::getBodyModelName` uses the `race` column (unaffected by `InventorySlots::body` armor), and `DialogGUI::getCameraAnchor`/`getTalkPosition` read `camerahook` and `talkdummy` (present on all 8 audited models + `P_HK47`).
- **Not duplicated:** no second registry, picker, replication field or portrait pipeline; one new tier value in `SpeciesTier`.

## Scope & Target Functions

- Phase 0 (gate — DONE): binary K1 (`509` rows) & K2 (`671` rows) `appearance.2da` + `models.bif` audit + hidden-engine OpenGL captures (`cooplegend`, `g_a_class6001` armor, `g_w_vbroswrd01` melee, `g_w_blstrpstl001` blaster, `g_w_lghtsbr01` + `saber on` lightsaber, `listanim`, `playanim`, height lineup, and `camerahook` vs simulated `+1.58m` human eye camera framing) across all 8 candidates + `P_HK47`.
- Phase 1 (Selkath — DONE):
  - `engine/include/reone/game/species.h` & `engine/src/libs/game/species.cpp`: `SpeciesTier::Tier3CreatureModel = 3`, `nonForceOnly` species metadata, Selkath (`n_selkath`, `appearance.2da` row `40`, `ModelType::Creature`, 5 palettes: `reef_teal`, `cobalt_deep`, `coral_fin`, `emerald_kelp`, `abyssal_slate`), catalog total `24` (excluding `ithorian`, `jawa`, `gamorrean`, `hk47`, `drdprot`, `drdwar`).
  - `engine/src/libs/game/object/creature.cpp` & `darksidecorrupt.cpp`: Tier 3 `loadAppearanceProperties()` / `getBodyModelName()` / `getBodyTextureName()` / `getHeadModelName()` handling, `selkath` skin vs wetsuit/steel mask (`organicMaskWeight`) + Dark Side stage IV side-eye glow, `renderSpeciesModelPortrait()` `ModelRendered` bust portraits (`__species_model_port:selkath:...`), and non-owning raw pointer fix in `applySpeciesAndDarkSideTextures()`.
  - `engine/src/libs/scene/graph.cpp`, `engine/include/reone/scene/node/mesh.h`, `engine/src/libs/scene/node/mesh.cpp`: scrub cached render/leaf/light/emitter vectors in `SceneGraph::clear()` and `SceneGraph::removeRoot()` and retain synthesized diffuse textures via `_ownedDiffuse` (`MeshSceneNode::setLocalMainTexture(std::shared_ptr<Texture>)`), eliminating the `0xc0000005` UAF exposed during cross-shard redirects (`danm14aa -> danm13`).
  - `engine/include/reone/game/d20/{speciestraits.h,sw5erules.h,tacticalabilities.h}`, `engine/src/libs/game/d20/{speciestraits.cpp,tacticalabilities.cpp}`, `engine/include/reone/resource/k2merge.h`, `engine/src/libs/resource/k2merge.cpp`, `engine/src/libs/game/gui/{actionbar.cpp,chargen.cpp,chargen/portraitselect.cpp}`, `engine/src/libs/game/{companionbrainrunner.cpp,coopfree.cpp,coopgame.cpp}`: `SW_VENOMOUS_CLAWS` (`kOwnSpellRace6StartRow = 362`, `1/Short Rest`, `1d4 + max(Str,Dex)` slash + Fortitude poison), non-Force gating in chargen/awakening/promotion (`Force-Insensitive`), `coopBuildVersion` bump `mp14 -> mp15`, and C++/Python unit regressions (`tests/test_race6_tier3_selkath.py`, `engine/test/scene/mesh.cpp`, `engine/test/game/{species.cpp,d20/speciestraits.cpp,coopnet.cpp}`, `engine/test/resource/k2merge.cpp`).

## Design & Contracts

- **Body:** Tier 3 behaves like Tier 2 for equipment (armour gives its stats but does not change the body model; confirmed live with `g_a_class6001` across all 9 rendered appearances) and like Tier 1 for the dark side only where a head texture exists; otherwise the RACE-3 eyes-only rule or no corruption visual.
- **Size:** Jawa is small (`camZ=1.066m`, retail `appearance.2da` `sizecategory=3` would need `CreatureSize::Small` override if pursued); the other bipeds are medium.
- **Traits (via RACE-5's table and COMBAT-2's conversions):** Selkath claws 1d4 unarmed with finesse, plus a poisoning claw strike (Fortitude save at COMBAT-2's DC, once per short rest); Gamorrean +1 HP per level, advantage on Fortitude saves (SW5e's Constitution saves), Savage Attacks, melee proficiency; Ithorian Sonic Scream (4.5 m cone, Will save, 2d6 sonic rising to 4d6 at level 5, 6d6 at 11, 8d6 at 17, uses = proficiency bonus per long rest) and Call for Peace (enemies within 3 m have disadvantage on attacks against your allies for 6 s, once per short rest); Jawa Grovel, Cower and Beg (allies have advantage on attacks against enemies within 3 m of you for 6 s, once per short rest) and the Undersized drawback (no two-handed martial weapons). Tech-power traits (Selkath, Jawa) are dropped: KotOR has no tech powers.
- **Droids:** SW5e droids are full species with their own rules (no Force, repair instead of healing). KotOR already separates droid classes (`ClassType::CombatDroid`, `ExpertDroid`). NPC droids (`C_DrdProt`, `C_DrdAssassin`, `C_DrdWar`) lack `rhand` weapon hooks; `P_HK47` (`F`, `74`/`78` unique anims, `rhand`+`lhand`+`b5a*`/`b6a*`/`b7a*`/`b9a*`) and `C_DrdAstro` (`P_T3M3`/`P_T3M4`, `F`, `67`/`71` anims) are complete models and belong in a separate playable-droids spec reusing `DROID-1` protocols if pursued.
- **Camera framing:** All audited models carry `camerahook` and `talkdummy` (`DialogGUI` frames directly on `camerahook`); Phase 0 visual check proved a simulated `+1.58m` human eye offset shoots above Jawa (`1.066m`), whereas targeting `camerahook` (`1.07m` Jawa, `1.70m` Gamorrean, `1.71m` Selkath) frames every species cleanly.

## Settled Decisions (#182 + Phase 0 Gate)

1. **Approved Phase 1 species:** **Selkath (`n_selkath`, `Tier3CreatureModel`)** implemented and shipped (`24` total species in `buildSpeciesCatalog()`). Failed/incomplete Phase 0 candidates (`ithorian`, `jawa`, `gamorrean`, `hk47`, `drdprot`, `drdwar`) are excluded.
2. **Non-Force policy:** Settled on **non-Force only** (`nonForceOnly = true`, `forceInsensitive = true`), enforced in chargen class/portrait selection, `coopawaken`, and `coopsandbox promote_class`.
3. **Playable droids & custom-anim bipeds:** Out of scope for Phase 1; any future work requires dedicated specs/assets.

## Acceptance Criteria

- Phase 0 produces, per candidate, a concrete binary audit (`chitin.key` / `appearance.2da` / `models.bif`) + live hidden-game OpenGL captures testing weapons (`melee+armor`, `blaster`, `lightsaber`), animations (`listanim` / `playanim`), height lineup, and camera framing (`DONE`).
- Phase 1 (after Ken rulings): each approved species is pickable in chargen and by `set_species`, renders identically on host and guest, has a portrait, and gets its RACE-5 traits when that option is on.

## Negative & Edge-Case Checks

- Failed Phase 0 candidates (`Ithorian`, `Jawa`, unapproved droids) never appear in the Phase 1 picker or in `findPlayableSpecies`.
- Old builds joining a host with a Tier 3 player are refused by `coopBuildVersion` / protocol checks, not shown a broken model.
- Equipping armour (`g_a_class6001`) on a Tier 3 species never swaps the body model or hides it (confirmed in Phase 0).
- Dialogue camera framing uses model `camerahook` / `talkdummy` (verified for Jawa `1.07m` vs simulated `+1.58m` human offset, Gamorrean `1.70m`, Selkath `1.71m`).

## Validation

- **Phase 0 Retail Asset Audit (K1 `509` rows + K2 `671` rows):**

| Candidate | Model (`mt`) | K1/K2 Unique Anims | `rhand`/`lhand` | Melee / Blaster / Saber Attach | Armor Stable | `camerahook` Z | Phase 0 Verdict |
|---|---|---:|:---:|---|---:|---:|---|
| Selkath (`40`) | `n_selkath` (`L`) | 37 / 37 | Yes / Yes | All 3 attach visually; uses creature `m0a`/`g0a`/`b0a` | Yes | 1.714 m | **PASS (Ready for Phase 1)** |
| Gamorrean (`68`) | `c_gammorean` (`S`) | 33 / 34 | No / Yes | Baked right-hand axe only (`rhand_g`); no `rhand` / no `b0a*` | Yes | 1.698 m | **CONDITIONAL (Melee fixed-axe / no `rhand`)** |
| Ithorian (`72`) | `c_ithorian` (`S`) | 16 / 16 | No / No | None attach; 0 combat/Force anims | Yes | 1.647 m | **FAIL (Missing combat/Force anims & hooks)** |
| Jawa (`73`) | `c_jawa` (`S`) | 10 / 10 | Yes / Yes | All 3 attach visually; 0 combat, 0 death (`cdie`) anims | Yes | 1.066 m | **FAIL (Missing combat & death anims; `Small` override needed)** |
| Protocol Droid (`63`) | `c_drdprot` (`L`) | 29 / 28 | No / Yes | None attach; 0 `m0a*`/`b0a*`/`castout*` | Yes | 1.606 m | **FAIL (Non-combat chassis)** |
| Assassin Droid (`56`) | `c_drdassassin` (`L`) | 35 / 31 | No / No | Baked rifle; equipped weapons do not swap | Yes | 1.719 m | **FAIL (Use `P_HK47` instead)** |
| War Droid (`66`) | `c_drdwar` (`L`) | 34 / 31 | No / No | Baked rifle; equipped weapons do not swap | Yes | 1.622 m | **FAIL (No replaceable weapon hooks)** |
| Astromech (`57`/`2`) | `c_drdastro`->`p_t3m3`/`p_t3m4` (`F`) | 67 / 71 | No / No | Internal emitter visuals; `b5a*`/`b6a*` & 7/7 dialogue | Yes | 0.811 m | **CONDITIONAL (Separate Droid spec only)** |
| HK-47 Baseline (`3`) | `p_hk47` (`F`) | 74 / 78 | Yes / Yes | `rhand` blaster/lightsaber attach; `b5a/b6a/b7a/b9a` & 2/7 dialogue | Yes | 1.853 m | **PASS (Recommended separate Droid chassis)** |

- **Phase 0 Live Hidden-Game OpenGL Probe (`danm13`, Enhanced `1280x720`, `0` orphans):**
  - Spawned `27` variant actors across all `9` models (`melee+armor g_a_class6001/g_w_vbroswrd01`, `blaster g_w_blstrpstl001`, `lightsaber g_w_lghtsbr01` + `coopsandbox saber on`) plus `6`-species height lineup & `2x2` camera framing comparison (`11` non-black PNGs visually inspected via `read_file`, `race6_phase0_*.png`, saved PNG full-frame `mean_rgb` channels spanning `R [73.4..96.3], G [64.8..71.3], B [38.7..58.2]`).
  - Sanitized summary recorded in `validation/2026-12-22-race6-phase0-feasibility.json`.
  - Independent `research` Challenger R2 (`RACE-6 Phase 0 Challenger`): `VERDICT: PASS (CLEAN)` (all 9 candidates programmatically cross-checked against retail K1/K2 archives, `test_spec_sheets.py`, and all 11 PNGs).
  - `python -m pytest tests/test_spec_sheets.py -q`: `5 passed`.
- **Phase 1 Implementation & Verification (Selkath `Tier3CreatureModel`, `mp15`, `ENGINE_SHA256=a52b9888be304df6e5b2ba8573974e7b910a0ff4146f9e74ff988fa7fc516115`, `0` orphans):**
  - Targeted C++ GTest (`*MeshSceneNode*:*SceneGraph*:*Species*:*K2Merge*:*CoopNetTest*:*CoopDedicatedSessionTest*`): `162/162` passed (`672 ms`).
  - Full C++ GTest (`tests.exe --gtest_brief=1`): `4489` ran, `4476` passed, `13` skipped, `0` failed (`90455 ms`).
  - Shard-redirect UAF reproducers (3x simultaneous `danm14aa <-> danm13` round-trips under Win32 `DEBUG_ONLY_THIS_PROCESS` + 2x Pass A + Pass B `camera free` + `capture`): `0` access violations, `0` orphans.
  - Live hidden-game K1 (`danm14aa` + `danm13`) & K2 (`151har`) audit: `species_count=24`, `selkath` Tier 3 `non_force_only=True`, `coopawaken` & `promote_class` refused (`Force-Insensitive`), `body_texture=""` with `g_a_class4001` equipped, `w_vbroswrd_001` / `w_blstrpstl_001` attached, `coopdump` synced (`localSpecies="selkath"`, `localSkinVariant` `0`/`1`, `localDarkSideStage=4`), `cooppower 362` Venomous Claws damaged hostile `g_thug01` (`500 -> 489` HP), post-combat `danm14aa -> danm13` redirect survived (`1` Selkath replicated), K2 `151har` `coral_fin` (`skin_variant=2`) verified, and all `3` `1920x1080` PNGs (`race6_selkath_reef_live.png`, `race6_selkath_cobalt_dark_live.png`, `race6_selkath_k2_live.png`) directly visually inspected.
  - Regression controls: `friend_seat_bot_check.py` `9/9`, `smoke_reone.py --mode free` `32/32`, `smoke_reone.py --mode story` `24/24`, `ruff check --select F821,F823,F811,F704,F706 kotor_player2` clean, full `pytest -q` `4604 passed, 12 skipped` (`735.23s`).
  - Sanitized validation report: `validation/2026-12-23-race6-phase1-selkath.json`.
