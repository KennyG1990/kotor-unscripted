---
id: GROUP-1
title: Multi-Squad Ops Raid Groups (8-12 Players) and Horizontal Multi-Shard Scaling
repo: kotor-coop
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, multiplayer, raid
source_ref: kotor-coop/kotor_player2/{mmo_raids.py,sandbox_server.py,sandbox_cluster.py}
commits: 78e16e7 (main)
validation: validation/2026-12-06-faction-raid-group-progression-wave.json (test_mmo_ops_groups.py + 4/4 live OpenGL progression probe)
---

# [GROUP-1] Multi-Squad Ops Raid Groups (8-12 Players) and Horizontal Multi-Shard Scaling

## Problem

Raising per-zone `kDedicatedMaxPlayers` (`16` in [dedicated.h](./include/reone/game/dedicated.h#L28)) to 40+ inside narrow 2003 KotOR modules (`manm26aa`, `tar_m08aa`, `danm13`) causes walkmesh body-blocking jams, quadratic UDP snapshot fan-out (`kMaxHostMessageBytes`), and combat log saturation, yet 4-player `!party` limits block larger guild raid nights.

## Scope & Target Functions

- `kotor-coop/kotor_player2/sandbox_server.py`: keep `_handle_party_command` capped at `4/4` members; add `_handle_ops_command` (`!ops create/invite/accept/leave/kick/status`) managing 2–3 linked `!party` squads (`8–12` players total) on raid shards.
- `kotor-coop/kotor_player2/sandbox_cluster.py`: enforce per-shard soft cap (`<= 16` via `kDedicatedMaxPlayers`) and horizontal overflow instancing (`<zone>#2` demand-paged shards) while preserving global `!guild`, `/w`, and realm chat across `16 x N` realm players.
- `kotor-coop-player2/include/reone/net/protocol.h` & `src/libs/game/coopsession.cpp`: align Ops Raid Group roster sync cleanly within existing `kMaxPartyEntries = 16`.

## Design & Contracts

- **Shard Density Invariant:** Individual zone shards remain strictly capped at `<= 16` (`kDedicatedMaxPlayers = 16`). Realm capacity scales horizontally across shards inside `SandboxClusterCoordinator`, with cross-shard `!ops` / `!guild` / `/w` coordination.
- **Standard `!party` vs Raid `!ops`:** Normal adventuring, flashpoints (`fp_enclave`), and PvP remain strictly `<= 4` per `!party`. Players inside open raid arenas (`raid_leviathan`, `raid_star_forge`, `raid_ravager`, `raid_trayus`, `raid_revan`) can link up to `3` parties (`<= 12` members) into one Ops Group via `!ops` so shared threat (`!taunt`), boss telegraphs, and loot eligibility coordinate across squads without overflowing `kMaxPartyEntries = 16`.
- Ops Raid Groups auto-promote a backup leader if the Ops Leader disconnects and cannot spawn extra AI mercenaries (`MERC-1`) while Ops size exceeds `4`.

## Acceptance Criteria

- Four-player `!party` cap remains untouched in hubs, hunting zones, and `fp_enclave`.
- Two or three 4-player squads (8–12 players) can link via `!ops`, zone into an open raid arena, receive unified Ops boss HUD/loot credit, and chat on Ops channel across linked squads.
- When a single shard reaches `max_players` (`16`), `SandboxClusterCoordinator` rejects excess non-ops overflow cleanly or opens a horizontal overflow instance without freezing tick latency on shard 1.

## Negative & Edge-Case Checks

- Attempting `!ops create` / `!ops invite` in `fp_enclave` or normal PvP hunting zones is refused cleanly while regular `!party` stays unaffected.
- Adding a 13th player to a 12-player Ops Group or linking an already-grouped player fails deterministically without corrupting squad membership.
- Cross-shard disconnects or `evict_player` prune stale Ops slots cleanly so dead entries do not block new invites.

## Validation

- Verified unit & cluster tests in `tests/test_mmo_ops_groups.py` covering 12-player Ops linking, 16-player shard cap enforcement, `#2` horizontal overflow shards, and non-raid rejection paths.
- Verified live OpenGL engine probe (`tools/mmo_progression_live_probe.py`) confirming live C++ `reputes.customPartyOf == 10001` sync across 2 clients in `raid_star_forge` (`sta_m45ad`) with `ORPHAN_ENGINE_COUNT=0`.
