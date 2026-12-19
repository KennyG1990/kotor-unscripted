"""Integrated SIM-1..3 hardening, opt-in RCON/cluster telemetry, and 3-adapter soak tests (`SIM-4` / `#617`)."""
from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import sys
import threading
import time
import pytest

ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = Path(__file__).resolve().parent
for _p in (ROOT, TESTS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from kotor_player2 import (  # noqa: E402
    ailive_councils as coun_mod,
    conquest as conquest_mod,
    sandbox_cluster as cluster_mod,
    sandbox_server as srv_mod,
    world_news as news_mod,
)
from kotor_player2.society_sim import (  # noqa: E402
    CaravanLogisticsAdapter,
    resolve_cli_dll,
    society_sim_availability,
)
from kotor_player2.society_sim.validator import _probe_network_in_transit_locks  # noqa: E402
from kotor_player2.world_director.world_cues import WorldCuesMixin  # noqa: E402
from test_sandbox_server import FakeDedicatedHost, _make_fake_mod_root  # noqa: E402


def _require_or_skip_dll() -> Path:
    dll = resolve_cli_dll()
    if dll is None:
        if os.environ.get('KOTOR_REQUIRE_SOCIETY_SIM') == '1':
            pytest.fail('local/society_sim/SocietySim.Cli.dll not staged while KOTOR_REQUIRE_SOCIETY_SIM=1.')
        pytest.skip('local/society_sim/SocietySim.Cli.dll not staged; build snapshot first.')
    return dll


def _ensure_fake_k1_modules(mod_root: Path, zones: tuple[str, ...]) -> None:
    mod_dir = mod_root / 'test-install' / 'modules'
    mod_dir.mkdir(parents=True, exist_ok=True)
    for zid in zones:
        (mod_dir / f'{zid}.rim').write_bytes(b'RIM ')


def test_sim3_hardening_lock_order_alert_key_clock_domain_k2_hq_and_zero_llm_call(tmp_path: Path) -> None:
    dll = _require_or_skip_dll()
    mod_root = _make_fake_mod_root(tmp_path / 'mod_hard')
    cfg = srv_mod.SandboxServerConfig(
        zone_id='tar_m02aa',
        galaxy_mode='k1',
        bot_count=0,
        society_sim_enabled=True,
        society_sim_binary=str(dll),
    ).clean()

    # 1. Lock-order safety: step() must call conquest_mgr.galaxy_overview() WITHOUT holding adapter._lock,
    #    and must skip galaxy_overview() on sub-interval calls.
    state_lock = tmp_path / 'srv_lock'
    overview_calls: list[bool] = []
    with CaravanLogisticsAdapter(
        mod_root,
        state_lock,
        config=cfg,
        cli_dll=dll,
        step_interval_sec=15.0,
        save_interval_sec=30.0,
    ) as sim:
        class _ProbeConquest:
            def galaxy_overview(self):
                probe_res: list[bool] = []

                def _try_acquire():
                    got = sim._lock.acquire(blocking=False)
                    if got:
                        sim._lock.release()
                    probe_res.append(got)

                t = threading.Thread(target=_try_acquire)
                t.start()
                t.join(timeout=2.0)
                overview_calls.append(bool(probe_res and probe_res[0]))
                return {'territories': []}

        c_mgr = _ProbeConquest()
        sim.step(now=100.0, conquest_mgr=c_mgr, active_players=1)
        assert overview_calls == [True], 'adapter._lock was held while calling conquest_mgr.galaxy_overview()'

        # Sub-interval poll (within 15s) must return early without calling galaxy_overview().
        sim.step(now=105.0, conquest_mgr=c_mgr, active_players=1)
        assert len(overview_calls) == 1

        # 2. maybe_save() stamps exact caller `now` into _last_save_at (same monotonic clock domain).
        sim._dirty = True
        assert sim.maybe_save(now=1000.0) is True
        assert sim._last_save_at == pytest.approx(1000.0)
        assert sim.maybe_save(now=1010.0) is False  # < 30.0s cooldown

    # 3. Recovery alert key reuse across paired restart: WorldNews transitions item in place.
    state_alert = tmp_path / 'srv_alert'
    news_dir = state_alert / 'news_box'
    news_dir.mkdir(parents=True, exist_ok=True)
    news = news_mod.WorldNews(news_dir)

    with CaravanLogisticsAdapter(
        mod_root,
        state_alert,
        config=cfg,
        cli_dll=dll,
        step_interval_sec=0.0,
        save_interval_sec=0.0,
    ) as sim_a:
        sim_a.on_world_event('tar_m02aa', kind='boss', phase='active', key='boss:krayt_sim4')
        for idx in range(5):
            sim_a.step(now=200.0 + idx, force=True, active_players=1)
            if 'tar_m02aa' in sim_a._active_alert_keys:
                break
        assert 'tar_m02aa' in sim_a._active_alert_keys
        shortage_key = sim_a._active_alert_keys['tar_m02aa']
        alerts_a = sim_a.consume_news_alerts('tar_m02aa')
        short_alerts = [a for a in alerts_a if a['phase'] == 'shortage']
        assert len(short_alerts) == 1
        assert short_alerts[0]['key'] == shortage_key
        news.post(
            news_mod.make_item(
                'galaxy_event',
                'tar_m02aa',
                phase='shortage',
                what=short_alerts[0]['what'],
                now=200.0,
                key=short_alerts[0]['key'],
                name='freight brokers',
            )
        )
        assert sim_a.save_checkpoint(force=True, now=210.0) is True

    with CaravanLogisticsAdapter(
        mod_root,
        state_alert,
        config=cfg,
        cli_dll=dll,
        step_interval_sec=0.0,
        save_interval_sec=0.0,
    ) as sim_b:
        assert sim_b._active_alert_keys.get('tar_m02aa') == shortage_key
        sim_b.on_world_event('tar_m02aa', kind='boss', phase='fallen', key='boss:krayt_sim4')
        over_alerts: list[dict] = []
        for idx in range(12):
            sim_b.step(now=300.0 + idx, force=True, active_players=1)
            over_alerts.extend(a for a in sim_b.consume_news_alerts('tar_m02aa') if a['phase'] == 'over')
            if over_alerts:
                break
        assert len(over_alerts) == 1
        assert over_alerts[0]['key'] == shortage_key
        news.post(
            news_mod.make_item(
                'galaxy_event',
                'tar_m02aa',
                phase='over',
                what=over_alerts[0]['what'],
                now=310.0,
                key=over_alerts[0]['key'],
                name='freight brokers',
                ttl=90.0,
            )
        )
        assert list(news.items.keys()) == [shortage_key]
        assert news.items[shortage_key]['phase'] == 'over'

    # 4. K2 faction HQ telemetry resolves via hq_zone_for_mode('hunters_lodge', 'k2') -> 301nar.
    c_mgr_k2 = conquest_mod.ConquestManager(tmp_path / 'cq_k2', galaxy_mode='k2')
    snap_k2 = c_mgr_k2.galaxy_overview()
    sig_301nar = {'301nar': {'zone_id': '301nar', 'shortage_index': 0.72, 'pressure_tier': 'shortage'}}
    g_k2 = coun_mod.compute_faction_grievances(
        snap_k2, 'hunters_lodge', supply_signals=sig_301nar, galaxy_mode='k2'
    )
    g_k1 = coun_mod.compute_faction_grievances(
        snap_k2, 'hunters_lodge', supply_signals=sig_301nar, galaxy_mode='k1'
    )
    assert g_k2['supply_shortages'] == 1
    assert g_k2['pressure'] > g_k1['pressure']
    census_k2 = coun_mod.run_zero_llm_census(c_mgr_k2, galaxy_mode='k2', supply_signals=sig_301nar)
    assert census_k2['dossiers']['hunters_lodge']['supply_shortages'] == 1

    # 5. WorldCuesMixin._send_event_call keeps freight:* comlink alerts at $0 deterministic fallback.
    submitted_calls: list[str] = []

    class _FakeRouter:
        def has_live_backend(self):
            return True

        def voice_news(self, packet, fallback=None):
            return fallback

        def submit_async(self, key, category, fn, cb, **_kw):
            submitted_calls.append(key)
            return True, 'queued'

    class _FakeCueHost(WorldCuesMixin):
        def __init__(self):
            self.zone = type('Z', (), {'zone_id': 'tar_m02aa', 'planet': 'Taris'})()
            self.ai_router = _FakeRouter()
            self.private_sent = []
            self.cue_log = []

        def _say_private(self, pname, guest, text):
            self.private_sent.append((pname, text))

    cue_host = _FakeCueHost()
    item_freight = news_mod.make_item(
        'galaxy_event', 'tar_m02aa', phase='shortage', what='supplies running tight',
        now=10.0, key='freight:tar_m02aa:4', name='freight brokers',
    )
    cue_host._send_event_call('Bastila', {'guest': {'position': [0, 0, 0]}}, item_freight)
    assert submitted_calls == []
    assert len(cue_host.private_sent) == 1

    # 6. validator._probe_network_in_transit_locks checks post_arrive_ok & post_abort_ok independently.
    probe_out = _probe_network_in_transit_locks(tmp_path / 'probe_locks', dll, 'dotnet')
    assert probe_out['workday_resident_rejected_by_dispatchCaravan'] is True
    assert probe_out['behavior_blocked_while_in_transit'] is True
    assert probe_out['arrive_and_abort_released_locks'] is True

    # Verify availability helper reports boolean-only readiness when staged.
    avail = society_sim_availability(str(dll), root=mod_root)
    assert avail == {'ready': True, 'has_binary': True, 'has_dotnet': True}


def test_all_three_adapters_simultaneous_real_dotnet_soak_and_cluster_telemetry(tmp_path: Path) -> None:
    dll = _require_or_skip_dll()
    mod_root = _make_fake_mod_root(tmp_path / 'mod_int')
    _ensure_fake_k1_modules(mod_root, ('tar_m02aa', 'danm14aa'))

    def spawner(shard_cfg, shard_dir):
        h = FakeDedicatedHost(module=shard_cfg.zone_id)
        h.clients = [
            dict(
                id=11,
                name='Mission',
                guest=dict(
                    id=301,
                    name='Mission',
                    level=4,
                    xp=4000,
                    credits=300,
                    hp=45,
                    position=[10.0, 10.0, 0.0],
                    classes=[{'clazz': 1, 'level': 4}],
                ),
            ),
        ]
        return dict(proc=None, host=h, log_handle=None, runtime_dir=shard_dir, control_port=0)

    cfg = srv_mod.SandboxServerConfig(
        zone_id='tar_m02aa',
        galaxy_mode='k1',
        bot_count=0,
        society_sim_enabled=True,
        society_sim_binary=str(dll),
        society_sim_tick_sec=0.5,
    ).clean()

    cluster_dir = tmp_path / 'cluster_int'
    coord = cluster_mod.SandboxClusterCoordinator(
        mod_root,
        cluster_dir,
        cfg,
        ai_router=srv_mod.SandboxAiRouter(mod_root, cfg, explicit_key=''),
        shard_spawner=spawner,
        async_shard_boot=False,
    )
    pids_before_close: list[int] = []
    try:
        coord.boot_gateway()
        coord.ensure_shard('danm14aa')

        gw_daemon = coord.shards['tar_m02aa']['daemon']
        wild_daemon = coord.shards['danm14aa']['daemon']
        assert coord.caravan_sim is not None and not coord.caravan_sim.degraded
        assert getattr(gw_daemon, 'hub_memory_sim', None) is not None and not gw_daemon.hub_memory_sim.degraded
        assert getattr(wild_daemon, 'society_sim', None) is not None and not wild_daemon.society_sim.degraded

        procs_before_close = []
        for cli in (coord.caravan_sim.client, gw_daemon.hub_memory_sim.client, wild_daemon.society_sim.client):
            assert cli is not None and cli.process is not None
            pids_before_close.append(int(cli.process.pid))
            procs_before_close.append(cli.process)

        # Concurrent execution across all 3 real .NET 10 sidecars + conquest lock.
        thread_errors: list[BaseException] = []

        def _run_eco():
            try:
                base_now = time.monotonic()
                for i in range(3):
                    wild_daemon.society_sim.step(wild_daemon, {}, [], base_now + i * 1.0)
            except BaseException as exc:
                thread_errors.append(exc)

        def _run_hub():
            try:
                gw_daemon.hub_memory_sim.ensure_npc('Kebla Yurt', daemon=gw_daemon)
                gw_daemon.hub_memory_sim.record_public_event(
                    event_kind='threat',
                    summary_code='A heavy pack threatened the outer perimeter.',
                    witness_npc_keys=['Kebla Yurt'],
                    site_code='site_plaza',
                    daemon=gw_daemon,
                )
                for i in range(3):
                    gw_daemon.hub_memory_sim.on_world_event(
                        gw_daemon,
                        kind='boss',
                        phase='active' if i < 2 else 'fallen',
                        key='boss:taris_pack',
                    )
                _ctx = gw_daemon.hub_memory_sim.query_dialogue_context(
                    'Kebla Yurt',
                    question='What happened around the perimeter?',
                    player_name='Mission',
                    daemon=gw_daemon,
                )
                assert isinstance(_ctx, dict) and 'summary' in _ctx and _ctx['chronicle_count'] >= 1 and _ctx['llm_calls'] == 0
                gw_daemon.hub_memory_sim.save_checkpoint(now=time.monotonic())
            except BaseException as exc:
                thread_errors.append(exc)

        def _run_caravans():
            try:
                base_now = time.monotonic()
                coord.caravan_sim.on_world_event('tar_m02aa', kind='boss', phase='active', key='boss:taris_pack')
                for i in range(3):
                    coord.caravan_sim.step(
                        now=base_now + i * 20.0,
                        conquest_mgr=coord.conquest_mgr,
                        force=True,
                        active_players=1,
                    )
                coord.caravan_sim.maybe_save(now=base_now + 60.0)
            except BaseException as exc:
                thread_errors.append(exc)

        threads = [
            threading.Thread(target=_run_eco),
            threading.Thread(target=_run_hub),
            threading.Thread(target=_run_caravans),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=20.0)
            assert not t.is_alive(), 'Concurrent Society Sim worker deadlocked'
        assert thread_errors == []

        # Telemetry & RCON config surface read-only active state; RCON set refuses runtime flip.
        status_snap = coord.write_cluster_status()
        sim_stat = status_snap['society_sim']
        assert sim_stat['enabled'] is True
        assert sim_stat['caravans_active'] is True
        assert sim_stat['shards']['tar_m02aa']['hub_memory_active'] is True
        assert sim_stat['shards']['danm14aa']['ecology_active'] is True

        rcon_cfg = coord.execute_rcon('config')
        assert 'society_sim=True' in rcon_cfg['output_text']
        with pytest.raises(ValueError, match='locked or unknown'):
            coord.execute_rcon('set society_sim_enabled false')
        assert coord.config.society_sim_enabled is True

        # Fault isolation: killing danm14aa ecology sidecar leaves hub_memory_sim and caravan_sim healthy.
        wild_daemon.society_sim.client.process.kill()
        wild_daemon.society_sim.client.process.wait(timeout=3.0)
        wild_daemon.society_sim.step(wild_daemon, {}, [], time.monotonic() + 10.0)
        assert wild_daemon.society_sim.degraded is True
        assert gw_daemon.hub_memory_sim.degraded is False
        assert coord.caravan_sim.degraded is False
        post_kill_stat = coord.write_cluster_status()['society_sim']
        assert post_kill_stat['shards']['danm14aa']['ecology_active'] is False
        assert post_kill_stat['shards']['tar_m02aa']['hub_memory_active'] is True
        assert post_kill_stat['caravans_active'] is True
        sig = coord.caravan_sim.step(now=time.monotonic() + 80.0, force=True, active_players=1)
        assert 'tar_m02aa' in sig
    finally:
        coord.shutdown()

    assert coord.caravan_sim is None
    for proc in procs_before_close:
        assert proc.poll() is not None
    assert (cluster_dir / 'cluster.db').is_file()
    with sqlite3.connect(cluster_dir / 'cluster.db') as conn:
        assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
