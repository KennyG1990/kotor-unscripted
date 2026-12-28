# Wave 1 Plan (`v0.7.0`): RPG Economy Loop & Unified Galactic Comlink

Task: Wave 1 (`v0.7.0`) — MMO Economy (`!shop`, `!buy`, `!sell`, `!bank`, `!trade`, `!respec`), C++ `coopsandbox` ops (`inventory`, `take_item`, `respec`, `taunt`), and Unified Galactic Comlink (`ModMenuScreen` + `!menu` + `ops_board`)
Lane: FULL | Status: VERIFIED

## BASELINE
- `kotor-coop-player2` (`self-directed-levelup`): `925b016b83129c177fd75f4661c7ff605cd6d7fd` (clean; `tests.exe --gmock_verbose=error` `4082 passed, 13 skipped, 0 failed`).
- `kotor-coop` (`self-directed-build`): `2bd1d8f1cd5940a5e731f4661c7ff605cd6d7fd` (`2bd1d8f1cd5940a5e731f4661c7ff605cd6d7fd`, pre-existing dirty `validation/2026-12-03-dedicated-host-stealth-cross-epoch-mux-and-packaging.json` preserved untouched). Note: `tests/test_launcher_preflight.py::MultiGameProfileTests.test_k1_active_and_k2_coming_soon_profiles` fails against `games.py` where `k2` is intentionally active (`enabled=True, status='active'`).
- Running `engine.exe`: `0`. Live user dirs (`%GAMES%\KoToR Unscripted\`, `play/host/`, `play/join/`, `kotor-coop/local/`): untouched.

## RECONCILE
- C++ `coopsandbox` (`kotor-coop-player2/src/libs/game/coopfree.cpp`): `grant`, `tune_npc`, `vault_export`, `vault_import`, `promote_class`, `set_level`, `spawn_placeable`, `send_remote_menu` exist; missing `inventory`, `take_item`, `respec`, `taunt`.
- C++ `Object` & `Creature` APIs (`object.h:166,176`; `creature.h:153,233,234,497,689,698,710`; `creature.cpp:1818-1845`): `items()`, `removeItem(item, last)`, `equipment()`, `addBaseForcePoints`, `setCurrentForcePoints`, `setXP`, `setMaxHitPoints`, `setCurrentHitPoints`.
- `sandbox_server.py`: `ops_board` renders a single generic `ModMenuScreen`; chat commands use `!verb`; `RAID_ONLY_UNIQUES` and `BANNED_STATIC_PREFIXES` gate non-raid items; `tests/test_sandbox_server.py:2187-2196` asserts exact placeable role counts (`ebon_board`, `kolto_tank`, `ops_board`) on `tar_m02aa`, `manm26aa`, `ebo_m12aa`, `danm14aa` (do NOT add new 3D placeable roles there).
- Verified `.uti` catalogs: queried directly from `test-install/chitin.key` (K1) and `games/k2/chitin.key` (K2) with zero overlap against `RAID_ONLY_UNIQUES` / `BANNED_STATIC_PREFIXES`.
- Capability-map delta: adds Shop/Vendor, Persistent Cross-Epoch Bank, Atomic 2P Trade, Respec, `coopsandbox` `inventory`/`take_item`/`respec`/`taunt`, and Multi-Page Galactic Comlink (`ModMenuScreen`).

## PLAN
### In Scope
1. Update stale `tests/test_launcher_preflight.py::MultiGameProfileTests` to match active `k2` profile (`enabled=True`, `status='active'`).
2. Add 4 `coopsandbox` C++ ops in `kotor-coop-player2/src/libs/game/coopfree.cpp`:
   - `inventory`: returns equipped + backpack items `{slot, resref, tag, equipped, stack}` for `cid`.
   - `take_item`: removes `count` units (unequipped backpack items only, fail-closed if equipped or insufficient count).
   - `respec`: resets creature attributes (`baseAttributes` back to base 8s / class HP+FP baseline while keeping `xp` / level progression cleanly re-levelable or re-allocating requested package, resetting class/HP/FP/spells safely and resending sheet).
   - `taunt`: forces `npc_cid` target/hostile threat onto `cid` via `AttackObjectAction` + `setCommandable`.
3. Stage rebuilt `engine.exe` into `play/fork/`, `play/fork/host/`, `play/fork/join/`, and update `play/fork/engine.json`.
4. Add `kotor-coop/kotor_player2/mmo_economy.py` (verified K1/K2 5-tier vendor catalog, buy/sell with fail-closed rollback + equipped protection, persistent `bank_credits`/`bank_items` synced across K1/K2 transfers, atomic 2P `TradeManager` with confirm invalidation & rollback, `!respec` service) and `kotor-coop/kotor_player2/mmo_comlink.py` (Galactic Comlink paginated `ModMenuScreen` obeying `ModMenuModel` limits: button<=24, title<=40, back<=16, text<=2000, rows 1..5 x 1..64, desc wrapped at 44 chars).
5. Wire `ops_board`, `!menu`/`!comlink`, `!shop`, `!buy`, `!sell`, `!bank`, `!trade`, `!respec`, and `!help` into `sandbox_server.py`, preserving persistent bank state across K1<->K2 transfers.
6. Unit tests (`tests/test_mmo_economy_and_comlink.py` + regression suite) + live 2P hidden-engine verification (`tools/mmo_v070_economy_live_check.py`) + visual OpenGL capture (`qa-v070-comlink.png`).

### Out of Scope (Deferred to Wave 2 & Wave 3)
- Adversarial All-39-Zones walkmesh/transit sweep (Wave 2).
- Group combat HUD/death recap, Guilds/whispers, shader/override polish, final `v0.7.0` `.exe` installer packaging (Wave 3).

### Affected Surfaces & Risks
- `kotor-coop-player2/src/libs/game/coopfree.cpp`
- `kotor-coop/kotor_player2/mmo_economy.py`, `kotor_player2/mmo_comlink.py`, `kotor_player2/sandbox_server.py`
- `kotor-coop/tests/test_launcher_preflight.py`, `kotor-coop/tests/test_mmo_economy_and_comlink.py`, `kotor-coop/tools/mmo_v070_economy_live_check.py`
- Risks: credit/item duplication on `grant`/`take_item` failure -> mitigated by transactional credit deduction/refund + fail-closed `RuntimeError` rollback; `ModMenuModel` crash on long strings -> mitigated by `settings_page._validate_spec` / `_wrap_desc`.

### Acceptance Criteria & Required Validation
1. `tests.exe --gmock_verbose=error` passes with `0` failures.
2. `pytest` (`NO_PROXY=127.0.0.1,localhost`) passes across `test_mmo_economy_and_comlink.py`, `test_launcher_preflight.py`, `test_sandbox_server.py`, `test_server_rcon_and_security.py`, `test_launcher_server.py`, `test_zero_pause_story_off_and_raids.py`, `test_hardening_rc7.py`, `test_qa_launcher_and_udp_mux.py`, `test_package.py`.
3. Negative checks: selling equipped item fails closed; insufficient credits/bank/count fails closed; trade confirm auto-clears if offer mutates; partial grant/take rolls back atomically; Comlink enforces all `ModMenuScreen` bounds.
4. Live 2P hidden-engine check (`visible=False`, ephemeral port, `REONE_COOP_LOOPBACK=1`) verifies `!menu`, `!buy`, `!sell` + equipped sell refusal, `!bank` cross-epoch K1->K2 item+credit preservation, 2P `!trade`, `!respec`, and `coopsandbox taunt`, plus visual inspection of `qa-v070-comlink.png`.

## IMPLEMENT
- `kotor-coop-player2/src/libs/game/coopfree.cpp` (`7f15715`): Added `coopsandbox inventory`, `take_item` (backpack-only fail-closed stack removal), `respec` (resets class levels/abilities to base Lv1 while preserving XP, credits & gear), and `taunt` (`AttackObjectAction` target redirect). Staged `engine.exe` into `play/fork/`, `play/fork/host/`, `play/fork/join/` + `play/fork/engine.json`.
- `kotor-coop/kotor_player2/mmo_economy.py`: Added 5-tier verified K1 (`test-install/chitin.key`) and K2 (`games/k2/chitin.key`) vendor catalogs excluding `RAID_ONLY_UNIQUES`/`BANNED_STATIC_PREFIXES`, `buy_item`/`sell_item` with atomic credit/item rollback, persistent cross-epoch Bank (`bank_credits`/`bank_items` in `players.json`), atomic 2P `TradeManager` (confirm invalidation + inverse rollback), and credit-funded `respec_player`.
- `kotor-coop/kotor_player2/mmo_comlink.py`: Added paginated `ModMenuScreen` Galactic Comlink obeying `settings_page._validate_spec` bounds (`button<=24`, `title<=40`, `back<=16`, `rows` 1..5 x 1..64, `text` wrapped at 44 chars).
- `kotor-coop/kotor_player2/sandbox_server.py`: Mounted Comlink onto `ops_board` + `!menu`/`!comlink`, added `!shop`, `!buy`, `!sell`, `!bank`, `!trade`, `!respec`, `!taunt` chat commands, initialized `self.trade_mgr`, added `bank_credits`/`bank_items` player defaults, and cancelled active trades on `_evict_player` / disconnect / transfer.
- `kotor-coop/tests/test_launcher_preflight.py`: Updated stale `MultiGameProfileTests` to reflect active K2 profile.

## VALIDATE
- `tests.exe --gmock_verbose=error`: exit `0` -> `4082 passed, 13 skipped, 0 failed` (`69177 ms`).
- `pytest` (`NO_PROXY=127.0.0.1,localhost`, 9 files including `tests/test_mmo_economy_and_comlink.py`): exit `0` -> `68 passed, 0 failed` (`47.45s`).
- `python tools/mmo_v070_economy_live_check.py`: exit `0` -> `6/6 PASS`:
  - `galactic_comlink_menu_open_and_visual_frame`: `menus_opened=1`, `screen='in_game_menu'`, `1920x1080` PNG (`719127` bytes) visually inspected crisp via `read_file` (zero text clipping, readable 5-row layout).
  - `vendor_buy_sell_and_equipped_refusal`: `1000 -> 920 -> 940 cr`, equipped sale rejected fail-closed, `2` unequipped medpacs remain.
  - `two_player_atomic_trade`: `EcoP1 940 -> 890 cr (-1 medpac)`, `EcoP2 500 -> 550 cr (+1 medpac)`.
  - `credit_respec_preserves_xp_and_gear`: `2890 -> 1640 cr`, `level=1`, `xp=10000` preserved, equipped gear preserved.
  - `live_coopsandbox_taunt_pull`: `ok=True`, `npc_cid=555`, `target_cid=536`.
  - `cross_epoch_k1_to_k2_persistent_bank`: deposited `200 cr + 1 medpac` on K1 `tar_m02aa`, ferried to K2 `301nar`, withdrew `100 cr + 1 medpac` on live K2 shard (`1400 -> 1500 cr`, `2 -> 3` medpacs).
- Telemetry artifact: `validation/2026-12-04-v070-economy-and-comlink.json`.

## REVIEW
- All Wave 1 plan requirements (`done (evidenced)`): C++ ops + staged binary, verified K1/K2 5-tier vendor catalog, buy/sell + equipped guard, persistent K1<->K2 Bank, atomic 2P Trade + confirm reset + rollback + eviction cleanup, credit Respec, Galactic Comlink `ModMenuScreen`, unit tests, live 2P check + OpenGL visual frame audit.
- Fresh-eyes diff check: no `placeables` mutation on `tar_m02aa`/`manm26aa`/`ebo_m12aa`/`danm14aa`; zero overlap with `RAID_ONLY_UNIQUES`/`BANNED_STATIC_PREFIXES`.

## CLOSE
- Status: `VERIFIED` locally (both repos committed). Remote push deferred to host terminal due to sandbox TLS (`SEC_E_UNTRUSTED_ROOT`). Proceeding to Wave 2 (Adversarial All-39-Zones Sweep & Fixes).

## AAR
- **Triggers:** Harness `Channel` API mismatch (`host_ch.json` vs `cmd`) and `netstatus` key mismatch (`guest['level']` vs `classes`) caught during live verification.
- **Sustain:** Checking actual `chitin.key` UTI tables before authoring vendor catalogs eliminated missing-blueprint surprises across both K1 and K2.
- **Improve approach:** Always grep `coopfree.cpp` / `coopsession.cpp` telemetry schema keys (`netstatus` uses `guest["level"]`, not `guest["classes"]`) and `eng_mod.Channel` methods (`cmd` vs `_sandbox_op`) before writing live harnesses.
- **Highest-risk evidenced weakness:** Resolved — `Channel` mock in Python unit tests needed to handle `coopsandbox` inside `.cmd(...)` just like `_sandbox_op` does at runtime (`tests/test_mmo_economy_and_comlink.py`).

