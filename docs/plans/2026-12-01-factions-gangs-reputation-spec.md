# Galaxy Factions & Gangs System — Affiliation, Command Structures, Trials, Hidden Quests & Real Engine Perks

Date: 2026-12-01  
Branch targets: `kotor-coop` (`self-directed-build`) + `kotor-coop-player2` (`self-directed-levelup`)  
Status: Core implementation & live multi-shard playtest passed (`328/328` C++ GTests, `26/26` Python unit tests, `5/5` live multi-shard checks, 1080p Enclave & Sith Academy renders verified); Launcher Browser UI verification unavailable (`chrome_devtools` `list_pages` timed out awaiting Chrome remote-debugging approval).

---

## 1. Overview & Goals

To turn the 16-player multi-shard KotOR sandbox into a living galactic MMO, players can now travel to any faction or gang headquarters across the galaxy, speak with its named command structure, affiliate with orders or underworld syndicates, advance through 5 reputation ranks via dynamic faction contracts, unlock hidden quests with unique relic gear and bonus feats/powers, and persist all affiliations, reputation, and passive multipliers across planet shards.

---

## 2. All 11 Joinable Factions & HQ Zones

`kotor_player2/sandbox.py` expands `SANDBOX_ZONES` to **22 zones** by adding 10 verified KotOR 1 `.rim` headquarters modules alongside `danm13`, while `kotor_player2/factions.py` defines all 11 joinable factions:

| Faction ID | Name | HQ Module | Trial Gate | Rivals | Command Structure NPCs | Hidden Quest (Rep Req) |
|---|---|---|---|---|---|---|
| `jedi_order` | Jedi Order | `danm13` (`Dantooine — Jedi Enclave`) | Level 8 | `sith_academy`, `the_exchange`, `genoharadan` | Master Vandar Tokare, Master Zhar Lestin, Master Dorak, Enclave Quartermaster Talia | *Echoes of the Star Forge* (`250`) |
| `sith_academy` | Sith Academy | `korr_m35aa` (`Korriban — Sith Academy`) | Level 8 | `jedi_order`, `republic_fleet` | Master Uthar Wynn, Yuthura Ban, Lashowe, Overseer Harkun | *Blood of Ajunta Pall* (`250`) |
| `hidden_beks` | Hidden Beks | `tar_m11aa` (`Taris — Hidden Bek Base`) | — | `black_vulkars` | Gadon Thek, Zaerdra, Bek Scout Jax, Bek Quartermaster Dax | *Stolen Accelerator Core* (`200`) |
| `black_vulkars` | Black Vulkars | `tar_m10aa` (`Taris — Black Vulkar Base`) | — | `hidden_beks` | Brejik, Kandon Ark, Vexis the Mechanic, Vulkar Enforcer Rusk | *Garage Blood Pact* (`200`) |
| `the_exchange` | The Exchange | `tar_m08aa` (`Taris — Davik's Estate (Exchange)`) | — | `republic_fleet`, `jedi_order` | Davik Kang, Calo Nord, Hutt Broker Zax, Exchange Quartermaster Hudrow | *Davik's Off-World Ledger* (`200`) |
| `bounty_hunters` | Bounty Hunters' Guild | `tat_m17ad` (`Tatooine — Anchorhead Hunting Lodge`) | — | — | Fazil the Huntmaster, Marshal Cassus, Mandalorian Veteran Ordo, Lodge Armorer Greel | *Apex Trophy Contract* (`200`) |
| `czerka_corp` | Czerka Corporation | `tat_m17ag` (`Tatooine — Czerka Office`) | — | `wookiee_resistance`, `sand_people` | Greeta Holda, Protocol Officer Krel, Security Chief Dax, Czerka Requisitions Officer | *Project Sandcrawler Blackfile* (`200`) |
| `sand_people` | Sand People | `tat_m20aa` (`Tatooine — Sand People Enclave`) | — | `czerka_corp` | Tusken Chieftain, Gaffi War-Leader, Storyteller Elder | *Pearl of the Shifting Dunes* (`200`) |
| `wookiee_resistance` | Wookiee Resistance | `kas_m23aa` (`Kashyyyk — Village of Rwookrrorro`) | — | `czerka_corp` | Freyyr, Worrroznor, Shadowlands Guide Rorworr | *Shadowlands Ritual Blade* (`200`) |
| `genoharadan` | GenoHaradan | `manm26ab` (`Manaan — Ahto East (GenoHaradan)`) | — | `republic_fleet`, `jedi_order` | Hulas, Silent Handler Vorn, Shadow Mask Rael | *The Fifth Mark* (`200`) |
| `republic_fleet` | Republic Fleet Command | `manm26ae` (`Manaan — Republic Embassy District`) | — | `sith_academy`, `the_exchange`, `genoharadan` | Roland Wann, Commander Grann, Intel Officer Shen, Republic Quartermaster Vex | *Kolto Sabotage Ring* (`200`) |

---

## 3. Core Mechanics (`sandbox_server.py` + `sandbox_cluster.py`)

### 3.1 HQ Populating, Pacification & Indoor Walkability
- When a shard boots an HQ zone, `SandboxServerDaemon.initialize_world()` spawns that faction's command structure NPCs (`leader`, `officer`, `secret`, `quartermaster`) at walkable anchors forced to `Faction::Neutral`.
- HQ zones apply a `65m` pacification aura (`_pacify_hub_vicinity`), skip World Boss spawning inside HQs, and filter `outer_anchors` strictly to walkable indoor room geometry so ambient camps never spawn behind walls.

### 3.2 Conversational HQ Command Structure & Chat Commands
Players interact either by clicking an HQ officer/leader in-world (routed through `SandboxAiRouter`) or via chat commands:
- `!factions`: Lists all 11 factions/gangs with HQ zone IDs, affiliation status, and current standing.
- `!join <faction>`: Enforces rival exclusions (e.g., Hidden Beks vs. Black Vulkars, Jedi Order vs. Sith Academy / The Exchange / GenoHaradan) and routes `jedi_order` / `sith_academy` applicants through the **Level-8 Trial** (`Master Vandar Tokare` / `Master Uthar Wynn`) before awakening and inducting them.
- `!leave <faction>`: Defects cleanly from an affiliation while blocking direct mid-combat betrayal loopholes.
- `!rep` / `!perks`: Displays reputation score, rank tier (`0 / 100 / 250 / 450 / 700`), passive bonuses (`xp_bonus`, `credit_bonus`, `drop_bonus`), and unlocked engine feats/Force powers.
- `!quest [faction]`: Assigns or turns in a faction's dynamic field contract for reputation, credits, and XP.
- `!hidden [faction]`: Unlocks and spawns a named Hidden Quest target champion (`g_darkjedi005`, etc.) once reputation reaches the threshold (`200` or `250`), rewarding rare relic items and bonus feats/powers.
- `!talk <role|name> [message]`: Direct conversational query to any stationed HQ officer in the active zone.

### 3.3 Real Engine Perks & Cross-Shard Persistence (`players.json`)
- Every player record in the cluster-shared `players.json` stores `affiliations`, `faction_rep`, `faction_ranks`, `faction_perks_applied`, `active_faction_quest`, and `hidden_quests_done`, while `SandboxClusterCoordinator.write_cluster_status()` exposes active affiliations and reputation in `server-status.json`.
- Passive XP, credit, and drop multipliers stack cleanly across joined non-rival factions inside kill/quest/loot reward payout paths.
- Active engine perks (feats, Force powers, FP bonuses) apply live and persist on the character's synced `GuestCharacter` sheet across `!travel` transfers.

---

## 4. C++ Dedicated Engine Additions (`kotor-coop-player2`)

1. **`coopsandbox perk <who> <feats_csv|-> <spells_csv|-> [fp_bonus]` (`src/libs/game/coopfree.cpp`):**
   - Validates every feat ID against `services.feats.get()` and spell ID against `services.spells.get()`.
   - Grants feats/powers/FP to both the live `Creature` and persisted `GuestCharacter` record, clears `sheetSent`/`guestSent`, and triggers `hostSyncGuest` + `hostSendSheets` so clients reflect rank perks immediately.
2. **`coopsandbox abort_dialog` (`src/libs/game/coopfree.cpp`):**
   - Cleanly aborts active vanilla entry/cutscene dialogs (`_game._conversation->abort()` -> `openInGame()`) while explicitly refusing to interrupt active Player2 `outsideDialogRunning()` conversations.
   - Wired into `sandbox_cluster.py:wait_for_dedicated_world` (plus 256 `autoskipentries` tokens) and `sandbox_server.py:_clear_story_blockers` so heavy cutscene modules such as `korr_m35aa` (`kor35_utharwynn`) boot to `Screen::InGame` within seconds instead of stalling past the 65s boot budget.

---

## 5. Verification Summary & Honest Remaining Gaps

| Layer | Scope | Outcome |
|---|---|---|
| C++ GTest Suite | `*Dedicated*:*Coop*:*Protocol*:*Roundtrip*:*StepF*` (includes `host_sandbox_perk_validates_args_and_unknown_player` & `host_sandbox_abort_dialog_noop_when_idle`) | `328 / 328` passed (`6409 ms`, exit `0`) |
| Python Unit Suite | `tests/test_factions.py`, `test_sandbox_server.py`, `test_sandbox.py`, `test_launcher_preflight.py`, `test_launcher_server.py` | `26 / 26` passed (`10.85 s`, exit `0`) |
| Live Multi-Shard Harness | `tools/mmo_factions_harness.py` (`danm13`, `tar_m11aa`, `korr_m35aa`) | `5 / 5` passed (exit `0`, `ENGINE_PROCS=0`) |
| 1080p Visual Frames | `danm13` Jedi Enclave & `korr_m35aa` Sith Academy live captures | Rendered & inspected |
| Launcher Browser UI Check | Live Chrome inspection of Sandbox HQ starting zones (`Model="flash"`) | **Unavailable / Skipped** (`chrome_devtools` `list_pages` timed out after 60s awaiting Chrome remote-debugging authorization) |

### Honest Limitations & Remaining Gaps
1. **Launcher Browser UI Verification Deferred (`chrome_devtools` Timeout):** The preview HTTP server (`127.0.0.1` ephemeral port) started cleanly, but `chrome_devtools` MCP timed out on `list_pages` waiting on Chrome's "Allow remote debugging?" dialog, so the Sandbox HQ `<select>` dropdowns in `launcher_ui.html` were not visually inspected in a live Chromium browser during this pass.
2. **Client Sheet `maxForce` Floor vs. Server Bonus (`coopprogress.cpp:714-718`):** `coopsandbox perk` grants `+60` base FP server-side and updates `GuestCharacter.baseFp`, whereas `applyCoopCharacterSheet` computes client replica Force-Sensitive FP from a `40 + Wis/Cha mod` floor (`41` observed client-side on `AriaVanguard` while server authority held the full bonus).
3. **Jedi Enclave Entry Camera Threshold Angle:** `korr_m35aa` Sith Academy renders a crisp interior hall with statues, Master Uthar, Overseer Harkun, and avatars, whereas the default `danm13` capture angle sits near an entryway room-portal threshold with exterior weather visible below the interior doorway seam.
4. **Faction Quest Variety:** Dynamic faction quests currently sample curated per-faction contract templates with combat kill objectives rather than branching multi-stage investigative/persuasion chains.
