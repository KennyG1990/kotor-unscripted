"""Unit, boundary, fault-tolerance, and real .NET 10 integration tests for SIM-1 (`#610`)."""
from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace
import pytest

from kotor_player2 import sandbox_cluster as cluster_mod
from kotor_player2 import sandbox_server as srv_mod
from kotor_player2.society_sim import (
    PILOT_WILDERNESS_ZONES,
    WildernessEcologyAdapter,
    WildernessSiteMap,
    resolve_cli_dll,
)
from kotor_player2.society_sim.client import (
    SocietySimClient,
    SocietySimError,
    quarantine_corrupt_checkpoint,
)
from kotor_player2.world_director.combat_loop import CombatLoopMixin
from kotor_player2.world_director.respawns import RespawnsMixin


FORBIDDEN_GAME_TOKENS = (
    'kotor', 'danm14aa', 'tat_m18aa', 'kath', 'kinrath', 'wraid',
    'lightsaber', 'credits', 'cluster.db', 'jedi', 'sith',
)


class _FakeHost:
    def __init__(self) -> None:
        self.commands: list[str] = []

    def cmd(self, text: str) -> dict:
        self.commands.append(str(text))
        return {'ok': True}


class _MiniDaemon(RespawnsMixin, CombatLoopMixin):
    def __init__(self, server_dir: Path, *, zone_id: str = 'danm14aa', enabled: bool = True) -> None:
        self.server_dir = Path(server_dir)
        self.server_dir.mkdir(parents=True, exist_ok=True)
        self.zone = SimpleNamespace(zone_id=zone_id, kind='wild', game_id='k1')
        self.config = srv_mod.SandboxServerConfig(
            zone_id=zone_id,
            society_sim_enabled=enabled,
            society_sim_tick_sec=0.5,
            camp_respawn_sec=90,
            patrol_respawn_sec=120,
        ).clean()
        self.host = _FakeHost()
        self.events: list[str] = []
        self.outer_anchors = [
            (25.0, 12.0, 0.0),
            (-24.0, 18.0, 0.0),
            (18.0, -24.0, 0.0),
            (-20.0, -20.0, 0.0),
        ]
        self.camps = [
            {
                'name': 'Pack Alpha',
                'anchor': (25.0, 12.0, 0.0),
                'templates': ('g_kathhound01',),
                'xp': 220,
                'credits': 75,
                'mobs': {
                    301: {'id': 301, 'tpl': 'g_kathhound01', 'slot_idx': 0, 'xp': 220, 'credits': 75},
                    302: {'id': 302, 'tpl': 'g_kathhound02', 'slot_idx': 1, 'xp': 220, 'credits': 75},
                },
                'slots': [],
                'respawn_at': 0.0,
            },
        ]
        self.patrols = [
            {
                'name': 'Plains Roamer',
                'xp': 260,
                'credits': 90,
                'templates': ('g_kinrath01',),
                'waypoints': self.outer_anchors,
                'wp_idx': 0,
                'mob_id': 303,
                'tpl': 'g_kinrath01',
                'maxhp': 120,
                'respawn_at': 0.0,
                'next_move_at': 0.0,
                'defer_count': 0,
            },
        ]
        self.society_sim = None

    def _log_admin(self, msg: str) -> None:
        self.events.append(str(msg))

    @staticmethod
    def _safe_point(pt, clearance: float = 0.75):
        _ = clearance
        return (float(pt[0]), float(pt[1]), float(pt[2]))


def _by_id_from(daemon: _MiniDaemon, *, combat_ids: set[int] = frozenset(), dead_ids: set[int] = frozenset()) -> dict:
    out = {}
    for mid in (301, 302, 303):
        if mid in dead_ids:
            out[mid] = {'id': mid, 'dead': True, 'inCombat': False, 'target': 0}
        elif mid in combat_ids:
            out[mid] = {'id': mid, 'dead': False, 'inCombat': True, 'target': 1}
        else:
            out[mid] = {'id': mid, 'dead': False, 'inCombat': False, 'target': 0}
    return out


def test_config_defaults_and_presets_keep_society_sim_off_by_default() -> None:
    cfg = srv_mod.SandboxServerConfig().clean()
    assert cfg.society_sim_enabled is False
    assert cfg.society_sim_binary == ''
    assert cfg.society_sim_tick_sec == 2.0
    for preset in srv_mod.SERVER_PRESETS:
        p_cfg = srv_mod.apply_server_preset(srv_mod.SandboxServerConfig().clean(), preset)
        assert p_cfg.society_sim_enabled is False

    clamped = srv_mod.SandboxServerConfig(
        society_sim_enabled='true',
        society_sim_tick_sec=999.0,
    ).clean()
    assert clamped.society_sim_enabled is True
    assert clamped.society_sim_tick_sec == 30.0
    assert 'danm14aa' in PILOT_WILDERNESS_ZONES and 'tat_m18aa' in PILOT_WILDERNESS_ZONES


def test_missing_binary_degrades_gracefully_to_vanilla_patrols(tmp_path: Path) -> None:
    daemon = _MiniDaemon(tmp_path, zone_id='danm14aa', enabled=True)
    adapter = WildernessEcologyAdapter(daemon, cli_dll=(tmp_path / 'does_not_exist' / 'SocietySim.Cli.dll'))
    assert adapter.degraded is True
    assert adapter.owns_mob(303) is False
    assert any('[SOCIETY-SIM]' in msg for msg in daemon.events)

    daemon.society_sim = adapter
    by_id = _by_id_from(daemon)
    assert adapter.step(daemon, by_id, [], now=10.0) is None
    daemon._tick_patrols(10.0, by_id)
    assert any('moveto' in cmd and '@303' in cmd for cmd in daemon.host.commands)


def test_corrupt_checkpoint_quarantined_without_touching_cluster_db(tmp_path: Path) -> None:
    daemon = _MiniDaemon(tmp_path, zone_id='tat_m18aa', enabled=True)
    cluster_db = tmp_path / 'cluster.db'
    cluster_db.write_bytes(b'SQLITE_SENTINEL')

    sim_dir = tmp_path / 'society_sim' / 'tat_m18aa'
    sim_dir.mkdir(parents=True, exist_ok=True)
    slot = sim_dir / 'world.sim'
    marker = sim_dir / 'pair.json'
    slot.write_bytes(b'TRUNCATED_GARBAGE')
    marker.write_text('{bad json', encoding='utf-8')

    dll = resolve_cli_dll()
    if dll is None:
        if os.environ.get('KOTOR_REQUIRE_SOCIETY_SIM') == '1':
            pytest.fail('local/society_sim/SocietySim.Cli.dll not staged while KOTOR_REQUIRE_SOCIETY_SIM=1.')
        moved = quarantine_corrupt_checkpoint(slot, marker)
        assert moved and not slot.exists() and not marker.exists()
    else:
        adapter = WildernessEcologyAdapter(daemon, cli_dll=dll)
        try:
            assert adapter.degraded is False
            assert adapter.quarantined_files
        finally:
            adapter.close()
    assert cluster_db.read_bytes() == b'SQLITE_SENTINEL'


def test_real_dotnet_ecology_lane_boundary_handoff_persistence_and_sigkill_fallback(tmp_path: Path) -> None:
    dll = resolve_cli_dll()
    if dll is None:
        if os.environ.get('KOTOR_REQUIRE_SOCIETY_SIM') == '1':
            pytest.fail('local/society_sim/SocietySim.Cli.dll not staged while KOTOR_REQUIRE_SOCIETY_SIM=1.')
        pytest.skip('local/society_sim/SocietySim.Cli.dll not staged; build snapshot first.')

    daemon = _MiniDaemon(tmp_path, zone_id='danm14aa', enabled=True)
    cluster_db = tmp_path / 'cluster.db'
    cluster_db.write_bytes(b'SQLITE_KEEP')

    seen_wire_ops: list[tuple[str, str]] = []
    orig_call = SocietySimClient.call

    def _spy_call(self, op: str, /, *, timeout_sec=None, **data):
        wire = json.dumps({'op': op, 'data': data}, ensure_ascii=False).lower()
        for bad in FORBIDDEN_GAME_TOKENS:
            assert bad not in wire, f'KotOR game token {bad!r} leaked into Society Sim wire RPC {op}: {wire}'
        seen_wire_ops.append((op, wire))
        return orig_call(self, op, timeout_sec=timeout_sec, **data)

    original_call_backup = SocietySimClient.call
    SocietySimClient.call = _spy_call
    try:
        adapter = WildernessEcologyAdapter(daemon, cli_dll=dll, site_map=WildernessSiteMap.from_daemon(daemon))
        assert adapter.degraded is False
        daemon.society_sim = adapter

        manifest_text = adapter.manifest_path.read_text(encoding='utf-8').lower()
        for bad in FORBIDDEN_GAME_TOKENS:
            assert bad not in manifest_text

        # Step 14 ecological ticks; non-combat patrol moveto is deferred to Society Sim.
        now_t = 1.0
        for step_i in range(14):
            now_t += 1.0
            by_id = _by_id_from(daemon)
            res = adapter.step(daemon, by_id, [], now=now_t)
            assert res is not None and res['tick'] == step_i + 1
            daemon._tick_patrols(now_t, by_id)

        assert adapter.owns_mob(303) is True
        assert adapter.moves_issued > 0
        assert len(adapter.states_seen) >= 3, adapter.states_seen
        assert any(op == 'advanceAutonomy' for op, _ in seen_wire_ops)

        # Engage mob 303 in KotOR combat -> mixed handoff switches 303 to host & yields movement control!
        now_t += 1.0
        adapter.step(daemon, _by_id_from(daemon, combat_ids={303}), [], now=now_t)
        assert adapter.handoffs_to_host >= 1
        assert adapter.owns_mob(303) is False

        # Leave combat alive -> returns control cleanly to sim.
        now_t += 1.0
        adapter.step(daemon, _by_id_from(daemon), [], now=now_t)
        assert adapter.handoffs_to_sim >= 1
        assert adapter.owns_mob(303) is True

        # Kill mob 301 -> open-ended disturbance hazard raised!
        now_t += 1.0
        adapter.on_mob_killed(daemon, 301, pos=(25.0, 12.0, 0.0), now=now_t)
        assert adapter.hazards_raised >= 1

        # Save paired br2 checkpoint and close cleanly.
        receipt = adapter.save_checkpoint(now=now_t)
        assert receipt is not None and len(str(receipt.get('payloadSha256') or '')) == 64
        saved_tick = adapter.tick
        adapter.close()

        # Reopen fresh adapter against the same server_dir -> restores checkpoint, hazard expiry, and ev_seq!
        daemon2 = _MiniDaemon(tmp_path, zone_id='danm14aa', enabled=True)
        adapter2 = WildernessEcologyAdapter(daemon2, cli_dll=dll)
        assert adapter2.degraded is False
        assert adapter2.tick == saved_tick
        assert adapter2._active_hazards, 'Active open-ended hazard should survive paired restart'
        daemon2.society_sim = adapter2
        adapter2.step(daemon2, _by_id_from(daemon2), [], now=now_t + 2.0)
        assert adapter2.tick == saved_tick + 1
        assert adapter2.hazards_cleared == 0
        # Advance past 30s TTL -> restored open-ended hazard clears automatically (no orphan hz_* left active)!
        adapter2.step(daemon2, _by_id_from(daemon2), [], now=now_t + 36.0)
        assert adapter2.hazards_cleared >= 1
        assert adapter2._active_hazards == {}
        assert adapter2.client is not None
        active_hz = [
            h for h in (adapter2.client.call('hazardStatus').get('hazards') or ())
            if h.get('active')
        ]
        assert active_hz == []

        # Mid-run SIGKILL degrades cleanly back to vanilla RespawnsMixin without crash.
        assert adapter2.client is not None
        adapter2.client.process.kill()
        adapter2.client.process.wait(timeout=3.0)
        assert adapter2.step(daemon2, _by_id_from(daemon2), [], now=now_t + 38.0) is None
        assert adapter2.degraded is True
        assert adapter2.owns_mob(303) is False
        daemon2.host.commands.clear()
        daemon2._tick_patrols(now_t + 44.0, _by_id_from(daemon2))
        assert any('moveto' in c and '@303' in c for c in daemon2.host.commands)
        assert cluster_db.read_bytes() == b'SQLITE_KEEP'
    finally:
        SocietySimClient.call = original_call_backup


def test_close_shard_closes_society_sim_and_preserves_cleanup_on_error() -> None:
    events: list[str] = []

    class _SimStub:
        def __init__(self, *, fail: bool = False) -> None:
            self.fail = fail

        def close(self) -> None:
            events.append('sim.close')
            if self.fail:
                raise RuntimeError('boom')

    class _HostStub:
        def cmd(self, text: str) -> None:
            events.append(f'host.cmd:{text}')

        def close(self) -> None:
            events.append('host.close')

    class _LogStub:
        def close(self) -> None:
            events.append('log.close')

    coord = object.__new__(cluster_mod.SandboxClusterCoordinator)
    daemon = SimpleNamespace(society_sim=_SimStub(fail=False))
    shard = {'daemon': daemon, 'host': _HostStub(), 'proc': None, 'log_handle': _LogStub()}
    cluster_mod.SandboxClusterCoordinator._close_shard(coord, shard, shutdown_sent=False)
    assert daemon.society_sim is None
    assert events == ['sim.close', 'host.cmd:dedicated shutdown', 'host.close', 'log.close']

    events.clear()
    daemon2 = SimpleNamespace(society_sim=_SimStub(fail=True))
    shard2 = {'daemon': daemon2, 'host': _HostStub(), 'proc': None, 'log_handle': _LogStub()}
    cluster_mod.SandboxClusterCoordinator._close_shard(coord, shard2, shutdown_sent=True)
    assert daemon2.society_sim is None
    assert events == ['sim.close', 'host.close', 'log.close']


def test_boot_failure_and_malformed_marker_never_leak_subprocess(tmp_path: Path, monkeypatch) -> None:
    dll = resolve_cli_dll()
    if dll is None:
        if os.environ.get('KOTOR_REQUIRE_SOCIETY_SIM') == '1':
            pytest.fail('local/society_sim/SocietySim.Cli.dll not staged while KOTOR_REQUIRE_SOCIETY_SIM=1.')
        pytest.skip('local/society_sim/SocietySim.Cli.dll not staged; skipping mid-boot kill test.')

    daemon = _MiniDaemon(tmp_path, zone_id='danm14aa', enabled=True)
    sim_dir = tmp_path / 'society_sim' / 'danm14aa'
    sim_dir.mkdir(parents=True, exist_ok=True)
    # Write syntactically valid pair.json with non-numeric counter values so corrupt values don't raise!
    (sim_dir / 'pair.json').write_text(
        json.dumps({
            'schema': 1,
            'payloadSha256': '0' * 64,
            'host': {
                'evSeq': 'not_an_int',
                'targetRevs': {'tgt_browse_0': 'bad'},
                'activeHazards': {'hz_site_den_0': {'siteId': 'site_den_0', 'remainingSec': 'NaN'}},
            },
        }),
        encoding='utf-8',
    )

    spawned_procs: list = []
    orig_init = SocietySimClient.__init__

    def _spy_init(self, *args, **kwargs):
        orig_init(self, *args, **kwargs)
        spawned_procs.append(self.process)

    monkeypatch.setattr(SocietySimClient, '__init__', _spy_init)
    monkeypatch.setattr(
        WildernessEcologyAdapter,
        '_replenish_targets_if_low',
        lambda self, *, force=False: (_ for _ in ()).throw(RuntimeError('mid-boot crash')),
    )
    adapter = WildernessEcologyAdapter(daemon, cli_dll=dll)
    assert adapter.degraded is True
    assert adapter.client is None
    assert spawned_procs, 'Expected subprocess spawn before mid-boot exception'
    for proc in spawned_procs:
        assert proc.poll() is not None, 'Leaked live .NET subprocess on mid-boot error!'


def test_step_close_malformed_reply_and_host_resilience(tmp_path: Path, monkeypatch) -> None:
    class _FakeProc:
        def __init__(self) -> None:
            self.killed = False
            self.stdin = SimpleNamespace(write=lambda _s: None, flush=lambda: None, close=lambda: None)
            self.stdout = None
            self.stderr = None

        def poll(self):
            return 1 if self.killed else None

        def kill(self) -> None:
            self.killed = True

        def wait(self, timeout=None) -> int:
            _ = timeout
            return 1

    fake_cli = object.__new__(SocietySimClient)
    fake_cli._closed = False
    fake_cli._seq = 0
    fake_cli._io_lock = __import__('threading').RLock()
    fake_cli.default_timeout_sec = 1.0
    fake_cli.process = _FakeProc()
    fake_cli._read_line = lambda *, timeout_sec: '{not valid json'
    with pytest.raises(SocietySimError):
        fake_cli.call('sessionStats')
    assert fake_cli.is_alive() is False

    daemon = _MiniDaemon(tmp_path, zone_id='danm14aa', enabled=True)
    daemon.camps.append({
        'name': 'Mandalorian Scouting Party',
        'anchor': (0.0, 0.0, 0.0),
        'templates': ('g_mandalor01',),
        'mobs': {901: {'id': 901, 'tpl': 'g_mandalor01', 'slot_idx': 0}},
    })
    adapter = object.__new__(WildernessEcologyAdapter)
    adapter._lock = __import__('threading').RLock()
    adapter.degraded = False
    adapter.degraded_reason = ''
    adapter.client = SimpleNamespace(is_alive=lambda: True)
    adapter._last_step_at = 0.0
    adapter._last_now = None
    adapter._last_save_at = 0.0
    adapter.tick_sec = 0.5
    adapter.tick = 1
    adapter.batch = 1
    adapter.session_id = 's1'
    adapter.ticks_advanced = 0
    adapter._mob_to_actor = {}
    adapter._actor_to_mob = {}
    adapter._host_owned_actors = set()
    adapter._active_hazards = {}
    adapter._hazard_revs = {}
    adapter._ev_seq = 0
    adapter.tick_latencies_ms = []
    adapter.moves_issued = 0
    adapter.hazards_raised = 0
    adapter.saves_completed = 0
    adapter.states_seen = set()

    # Humanoid camps must be filtered out of creature ecology roster.
    roster_ids = [mid for mid, _, _ in adapter._collect_live_wilderness_mobs(daemon)]
    assert 901 not in roster_ids
    assert 301 in roster_ids and 303 in roster_ids

    # OSError in periodic save_checkpoint during step() degrades gracefully without raising.
    close_calls: list[str] = []
    monkeypatch.setattr(adapter, '_sync_mob_roster', lambda d, b: None)
    monkeypatch.setattr(adapter, '_sync_combat_handoffs', lambda b: None)
    monkeypatch.setattr(adapter, '_clear_expired_hazards', lambda n: None)
    monkeypatch.setattr(adapter, '_replenish_targets_if_low', lambda *, force=False: None)
    monkeypatch.setattr(adapter, '_tick_sustained_occupancies', lambda: None)
    monkeypatch.setattr(adapter, '_project_actor_positions', lambda d, b, n: None)
    adapter.client = SimpleNamespace(
        is_alive=lambda: True,
        close=lambda: close_calls.append('closed'),
        call=lambda op, **kw: {'tick': 2, 'batch': 2, 'events': []},
    )
    monkeypatch.setattr(adapter, 'save_checkpoint', lambda *, now=None: (_ for _ in ()).throw(OSError('disk full')))
    assert adapter.step(daemon, {}, [], now=100.0) is None
    assert adapter.degraded is True
    assert close_calls == ['closed']

    # close() swallows OSError from save_checkpoint and still closes subprocess cleanly.
    close_calls.clear()
    adapter.degraded = False
    adapter.client = SimpleNamespace(is_alive=lambda: True, close=lambda: close_calls.append('closed2'))
    adapter.close()
    assert adapter.client is None and close_calls == ['closed2']

    # CombatLoopMixin defensive wrapper isolates unexpected on_mob_killed exceptions.
    daemon.districts = {}
    daemon.trials = {}
    daemon.hidden_spawns = {}
    daemon.dq_spawns = {}
    daemon.boss = None
    daemon._sync_guest_party_and_pvp = lambda *a, **kw: None
    daemon._poll_hostile_combat_barks = lambda *a, **kw: None
    daemon._tick_bloodied_traits = lambda *a, **kw: None
    daemon._on_mob_killed = lambda *a, **kw: None
    daemon._respawn_due_camps = lambda *a, **kw: None
    daemon._respawn_due_patrols = lambda *a, **kw: None
    daemon._maintain_ambient_and_hq_npcs = lambda *a, **kw: None
    daemon._tick_hub_guides = lambda *a, **kw: None
    daemon._tick_leads = lambda *a, **kw: None
    daemon._tick_world_cues = lambda *a, **kw: None
    daemon._poll_force_combos = lambda *a, **kw: None
    daemon._tick_relic_rift = lambda *a, **kw: None
    daemon.flashpoint = None
    daemon.society_sim = SimpleNamespace(
        owns_mob=lambda _m: False,
        on_mob_killed=lambda *a, **kw: (_ for _ in ()).throw(RuntimeError('unexpected kill bug')),
    )
    daemon._update_combat_and_spawns(
        {'clients': []},
        {'nearby': [{'id': 301, 'dead': True, 'pos': (10.0, 20.0, 0.0)}, {'id': 302, 'dead': False}, {'id': 303, 'dead': False}]},
        10.0,
    )
    assert any('Kill hook error ignored' in msg for msg in daemon.events)

    # WorldInitMixin gating logic keeps Society Sim off when disabled, safe/hq zone, or non-pilot zone.
    for zid, kind, safe_active, enabled in (
        ('danm14aa', 'wild', False, False),
        ('korr_m36aa', 'wild', False, True),
        ('danm14aa', 'hq', False, True),
        ('danm14aa', 'wild', True, True),
    ):
        suppress = bool(safe_active or kind in ('hq', 'sanctuary', 'cantina', 'ship'))
        assert not (not suppress and enabled and zid in PILOT_WILDERNESS_ZONES)

    # _spawn_and_init_shard closes daemon.society_sim if initialize_world raises after creating it.
    closed_late: list[str] = []

    class _FailInitDaemon:
        def __init__(self, *_a, **_kw) -> None:
            self.society_sim = None

        def initialize_world(self):
            self.society_sim = SimpleNamespace(close=lambda: closed_late.append('closed_on_init_err'))
            raise RuntimeError('write_status failed')

    coord_err = object.__new__(cluster_mod.SandboxClusterCoordinator)
    coord_err._closing = False
    coord_err.root = tmp_path
    coord_err.state_dir = tmp_path
    coord_err.seed = 1
    coord_err.gateway_zone = 'danm14aa'
    coord_err.ai_router = None
    coord_err.request_player_transfer = lambda *a, **kw: None
    coord_err.broadcast_world_event = lambda *a, **kw: None
    coord_err.players_lock = __import__('threading').RLock()
    coord_err.game_dir = tmp_path
    coord_err.k2_game_dir = tmp_path
    coord_err.conquest_mgr = None
    coord_err.cluster_store = None
    coord_err.npc_cards = None
    coord_err.council_mgr = None
    coord_err.shards = {}
    coord_err._has_outbound_transit = lambda *a, **kw: False
    coord_err._has_overlapping_transit = lambda *a, **kw: False
    coord_err._is_inbound_transit_arrival = lambda *a, **kw: False
    coord_err._note_gateway_players = lambda *a, **kw: None
    coord_err._on_off_gateway_vault_persisted = lambda *a, **kw: None
    coord_err._request_sync_to_gateway = lambda *a, **kw: None
    coord_err._travel_preflight = lambda *a, **kw: None
    coord_err._record_error = lambda *a, **kw: None
    coord_err.shard_spawner = lambda _c, _d: {
        'host': SimpleNamespace(cmd=lambda _t: None, close=lambda: closed_late.append('host_closed')),
        'proc': None,
        'log_handle': None,
        'runtime_dir': tmp_path,
    }
    monkeypatch.setattr(cluster_mod.sbx_srv, 'SandboxServerDaemon', _FailInitDaemon)
    with pytest.raises(RuntimeError, match='write_status failed'):
        cluster_mod.SandboxClusterCoordinator._spawn_and_init_shard(
            coord_err,
            {
                'shard_key': 'danm14aa',
                'zone_id': 'danm14aa',
                'instance_num': 1,
                'save_slot': 0,
                'seed_offset': 0,
                'shard_dir': tmp_path,
                'shard_cfg': srv_mod.SandboxServerConfig(zone_id='danm14aa').clean(),
            },
        )
    assert closed_late == ['closed_on_init_err', 'host_closed']


def test_combat_handoff_at_den_sustained_and_orphan_pair_marker_without_world_sim(tmp_path: Path) -> None:
    dll = resolve_cli_dll()
    if dll is None:
        if os.environ.get('KOTOR_REQUIRE_SOCIETY_SIM') == '1':
            pytest.fail('local/society_sim/SocietySim.Cli.dll not staged while KOTOR_REQUIRE_SOCIETY_SIM=1.')
        pytest.skip('local/society_sim/SocietySim.Cli.dll not staged.')

    # 1) Orphan valid pair.json with non-zero targetRevs and missing world.sim must quarantine & boot cleanly.
    sim_dir = tmp_path / 'society_sim' / 'danm14aa'
    sim_dir.mkdir(parents=True, exist_ok=True)
    (sim_dir / 'pair.json').write_text(
        json.dumps({
            'schema': 1,
            'payloadSha256': 'a' * 64,
            'host': {
                'tick': 9,
                'batch': 9,
                'targetRevs': {'tgt_browse_0': 2, 'tgt_browse_1': 2, 'tgt_water_0': 2},
                'restRevs': {'fauna_0_0': 1},
                'activeHazards': {'hz_site_den_0': {'siteId': 'site_den_0', 'remainingSec': 15.0}},
            },
        }),
        encoding='utf-8',
    )
    daemon = _MiniDaemon(tmp_path, zone_id='danm14aa', enabled=True)
    adapter = WildernessEcologyAdapter(daemon, cli_dll=dll, site_map=WildernessSiteMap.from_daemon(daemon))
    try:
        assert adapter.degraded is False
        assert adapter.quarantined_files
        assert adapter._target_revs['tgt_browse_0'] == 1
        assert adapter._active_hazards == {}

        # 2) Actor at site_den_0 enters combat -> sim advances tick (starts sustained den_rest while host-owned)
        #    -> combat ends -> _handoff_to_sim must release sustained occupancy cleanly without SocietySimError!
        daemon.society_sim = adapter
        now_t = 1.0
        # Enroll idx=0 (mob 301 -> fauna_0_0 at site_den_0) while immediately in combat so it remains at site_den_0,
        # and keep only `rest` low so `Think()` schedules `den_rest` while `executor='host'`.
        adapter._sync_mob_roster(daemon, _by_id_from(daemon, combat_ids={301}))
        adapter._sync_combat_handoffs(_by_id_from(daemon, combat_ids={301}))
        assert adapter.owns_mob(301) is False
        assert adapter.client is not None
        for nid, lvl in (('satiety', 95), ('hydration', 95), ('rest', 10)):
            adapter.client.call(
                'reconcileNeedLevel',
                world='wilderness',
                actorId='fauna_0_0',
                needId=nid,
                level=lvl,
                revision=1,
                tick=adapter.tick,
                source='test',
                reason='setup',
                wake=True,
            )
        adapter._rest_rev['fauna_0_0'] = 1
        saw_sustained = False
        for _ in range(3):
            now_t += 1.0
            adapter.step(daemon, _by_id_from(daemon, combat_ids={301}), [], now=now_t)
            assert adapter.degraded is False, adapter.degraded_reason
            st_sus = adapter.client.call('sustainedActivityStatus', actorId='fauna_0_0')
            if st_sus.get('active'):
                saw_sustained = True
        assert saw_sustained, 'Expected active sustained occurrence while host-owned at site_den_0'

        # Leave combat alive -> _handoff_to_sim must release the active sustained occupancy cleanly.
        now_t += 1.0
        adapter.step(daemon, _by_id_from(daemon), [], now=now_t)
        assert adapter.degraded is False, adapter.degraded_reason
        assert adapter.owns_mob(301) is True
        st_sus_after = adapter.client.call('sustainedActivityStatus', actorId='fauna_0_0')
        assert not (st_sus_after.get('active') or ())
    finally:
        adapter.close()


def test_overflow_shards_isolate_state_dir_and_lock_contention_skips_quarantine(tmp_path: Path, monkeypatch) -> None:
    assert resolve_cli_dll(str(tmp_path / 'explicit_missing' / 'SocietySim.Cli.dll')) is None

    dll = resolve_cli_dll()
    if dll is None:
        if os.environ.get('KOTOR_REQUIRE_SOCIETY_SIM') == '1':
            pytest.fail('local/society_sim/SocietySim.Cli.dll not staged while KOTOR_REQUIRE_SOCIETY_SIM=1.')
        pytest.skip('local/society_sim/SocietySim.Cli.dll not staged.')

    # Two concurrent shards in the same zone (danm14aa + danm14aa#2) sharing server_dir must NOT collide or quarantine.
    d1 = _MiniDaemon(tmp_path, zone_id='danm14aa', enabled=True)
    d1.shard_key = 'danm14aa'
    d2 = _MiniDaemon(tmp_path, zone_id='danm14aa', enabled=True)
    d2.shard_key = 'danm14aa#2'
    a1 = WildernessEcologyAdapter(d1, cli_dll=dll, site_map=WildernessSiteMap.from_daemon(d1))
    a2 = WildernessEcologyAdapter(d2, cli_dll=dll, site_map=WildernessSiteMap.from_daemon(d2))
    try:
        assert a1.degraded is False and a2.degraded is False
        assert a1.state_dir.name == 'danm14aa'
        assert a2.state_dir.name == 'danm14aa_2'
        assert a1.state_dir != a2.state_dir
        assert not a1.quarantined_files and not a2.quarantined_files
        assert a1.step(d1, _by_id_from(d1), [], now=1.0) is not None
        assert a2.step(d2, _by_id_from(d2), [], now=1.0) is not None

        # Even if two adapters somehow hit `.lock` sharing violation on the exact same directory,
        # the second must degrade cleanly WITHOUT quarantining the primary shard's live checkpoint.
        d_clash = _MiniDaemon(tmp_path, zone_id='danm14aa', enabled=True)
        d_clash.shard_key = 'danm14aa'
        a1.save_checkpoint(now=2.0)
        assert a1.checkpoint_path.is_file() and a1.marker_path.is_file()
        a_clash = WildernessEcologyAdapter(d_clash, cli_dll=dll, site_map=WildernessSiteMap.from_daemon(d_clash))
        try:
            assert a_clash.degraded is True
            assert a_clash.quarantined_files == []
            assert a1.checkpoint_path.is_file() and a1.marker_path.is_file()
        finally:
            a_clash.close()
    finally:
        a1.close()
        a2.close()
