"""Unit, single-authority arbitrage, lane-boundary, resilience, and .NET 10 integration tests for SIM-3 (`#612`)."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import random
import sqlite3
import sys
import pytest

ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = Path(__file__).resolve().parent
for _p in (ROOT, TESTS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from kotor_player2 import (  # noqa: E402
    ailive_councils as coun_mod,
    conquest as conquest_mod,
    mmo_economy as econ_mod,
    mmo_vendors as vendors_mod,
    sandbox as sandbox_mod,
    sandbox_cluster as cluster_mod,
    sandbox_server as srv_mod,
)
from kotor_player2.society_sim import (  # noqa: E402
    CARAVAN_HUB_ZONES,
    GOOD_CODES,
    CaravanLogisticsAdapter,
    build_caravans_manifest,
    clamp_unit_float,
    hub_zone_for_zone,
    resolve_cli_dll,
    sanitize_shortage_signal,
)
from kotor_player2.society_sim.caravans import _OPAQUE_TOKEN_RE  # noqa: E402
from kotor_player2.society_sim.client import (  # noqa: E402
    SocietySimClient,
    quarantine_corrupt_checkpoint,
)
from test_dynamic_quests_and_origins import ChatCapableHost  # noqa: E402
from test_sandbox_server import _make_fake_mod_root  # noqa: E402


FORBIDDEN_WIRE_TOKENS = (
    'kotor', 'tar_m02aa', 'danm13', 'tat_m17aa', 'manm26aa', 'korr_m33aa',
    '301nar', '201tel', 'jedi', 'sith', 'credits', 'bazaar', 'cluster.db',
    'g_w_', 'g_i_', 'g_a_', 'u_l_crys', 'kebla', 'cratis', 'revan', 'darth',
)


def _require_or_skip_dll() -> Path:
    dll = resolve_cli_dll()
    if dll is None:
        if os.environ.get('KOTOR_REQUIRE_SOCIETY_SIM') == '1':
            pytest.fail('local/society_sim/SocietySim.Cli.dll not staged while KOTOR_REQUIRE_SOCIETY_SIM=1.')
        pytest.skip('local/society_sim/SocietySim.Cli.dll not staged; build snapshot first.')
    return dll


class _RecordingCouncilDaemon(ChatCapableHost):
    def __init__(self, mod_root: Path, server_dir: Path, cfg: srv_mod.SandboxServerConfig) -> None:
        super().__init__(module=cfg.zone_id)
        self.mod_root = mod_root
        self.server_dir = Path(server_dir)
        self.server_dir.mkdir(parents=True, exist_ok=True)
        self.config = cfg
        self.zone = sandbox_mod.ZONE_BY_ID[cfg.zone_id]
        self.rng = random.Random(42)
        self.sent_menus: list[tuple[int, dict]] = []
        self.private_messages: list[tuple[str, str]] = []
        self.vendor_mgr = vendors_mod.VendorManager(self.server_dir, daemon=self)
        self.conquest_mgr = conquest_mod.ConquestManager(self.server_dir, galaxy_mode='k1')

    def send_remote_menu(self, cid: int, menu_spec: dict, actions=None) -> bool:
        self.sent_menus.append((int(cid), dict(menu_spec)))
        return True

    def _say_to_player(self, pname: str, _guest_entry, text: str) -> None:
        self.private_messages.append((str(pname), str(text)))


def test_off_by_default_parity_zero_subprocess_and_byte_identical(tmp_path: Path, monkeypatch) -> None:
    spawned: list[object] = []
    monkeypatch.setattr(SocietySimClient, '__init__', lambda *_a, **_kw: spawned.append(True))

    mod_root = _make_fake_mod_root(tmp_path / 'mod')
    cfg = srv_mod.SandboxServerConfig(zone_id='tar_m02aa', galaxy_mode='k1', bot_count=0, society_sim_enabled=False).clean()
    router = srv_mod.SandboxAiRouter(mod_root, cfg, explicit_key='')
    d = srv_mod.SandboxServerDaemon(mod_root, ChatCapableHost(module='tar_m02aa'), tmp_path / 'srv_off', cfg, ai_router=router, seed=11)
    try:
        d.initialize_world()
        assert getattr(d, 'caravan_sim', None) is None
        assert spawned == []
    finally:
        router.shutdown(wait=False)
        d.shutdown()

    # Menu text, NPC buyers, and 4X grievances match baseline byte-for-byte with caravan_sim=None.
    rec_d = _RecordingCouncilDaemon(mod_root, tmp_path / 'vend_off', cfg)
    rec_d.caravan_sim = None
    assert vendors_mod.open_consignment_vendor_menu(rec_d, 1, 'Bastila', {'id': 1, 'name': 'Bastila'}) is True
    text_without = rec_d.sent_menus[-1][1]['text']
    assert 'Freight:' not in text_without
    assert text_without.startswith('Player Consignment Shelf (0 listed)')

    snap = rec_d.conquest_mgr.galaxy_overview()
    g_base = coun_mod.compute_faction_grievances(snap, 'jedi_order')
    g_none = coun_mod.compute_faction_grievances(snap, 'jedi_order', supply_signals=None)
    assert g_base == g_none
    assert g_base['supply_shortages'] == 0

    c_base = coun_mod.run_zero_llm_census(rec_d.conquest_mgr)
    c_none = coun_mod.run_zero_llm_census(rec_d.conquest_mgr, supply_signals={})
    assert c_base['pressure'] == c_none['pressure']
    assert c_base['dossiers']['jedi_order']['strat_picture_text'] == c_none['dossiers']['jedi_order']['strat_picture_text']
    assert 'SupplyShortages=' not in c_base['dossiers']['jedi_order']['strat_picture_text']


def test_real_dotnet_wire_boundary_disruption_recovery_vendor_council_and_news(tmp_path: Path, monkeypatch) -> None:
    dll = _require_or_skip_dll()
    wire_log: list[dict] = []
    orig_call = SocietySimClient.call

    def spy_call(self, op: str, /, *, timeout_sec: float | None = None, **data):
        wire_log.append({'op': str(op), 'data': data})
        return orig_call(self, op, timeout_sec=timeout_sec, **data)

    monkeypatch.setattr(SocietySimClient, 'call', spy_call)

    mod_root = _make_fake_mod_root(tmp_path / 'mod_live')
    cfg = srv_mod.SandboxServerConfig(
        zone_id='tar_m02aa',
        galaxy_mode='k1',
        bot_count=0,
        society_sim_enabled=True,
        society_sim_binary=str(dll),
    ).clean()
    srv_dir = tmp_path / 'srv_live'
    router = srv_mod.SandboxAiRouter(mod_root, cfg, explicit_key='')
    submits: list[str] = []
    orig_sub = router.submit_async
    router.submit_async = lambda pn, k, fn, cb, **kw: (submits.append(f'{pn}:{k}'), orig_sub(pn, k, fn, cb, **kw))[1]

    host = ChatCapableHost(module='tar_m02aa')
    daemon = srv_mod.SandboxServerDaemon(mod_root, host, srv_dir, cfg, ai_router=router, seed=21)
    try:
        daemon.initialize_world()
        assert daemon.caravan_sim is not None and not daemon.caravan_sim.degraded
        assert daemon._owns_caravan_sim is True

        # Calm baseline checks
        assert hub_zone_for_zone('tar_m02aa') == 'tar_m02aa'
        assert hub_zone_for_zone('danm14aa') == 'danm13'
        assert hub_zone_for_zone('tat_m18aa') == 'tat_m17aa'
        assert daemon.caravan_sim.hub_signal('tar_m02aa')['pressure_tier'] == 'normal'
        assert daemon.caravan_sim.vendor_display_hint('tar_m02aa') == ''

        # Inject a world-boss disruption in Taris Upper City -> drains shelves and raises shortage_index >= 0.45
        daemon.world_event('boss', phase='awake', what='Mutant pack threatens freight lanes', key='boss_taris_1', pos=(0.0, 0.0, 0.0))
        daemon.caravan_sim.step(now=100.0, conquest_mgr=daemon.conquest_mgr, force=True, active_players=1)
        daemon.caravan_sim.step(now=200.0, conquest_mgr=daemon.conquest_mgr, force=True, active_players=1)

        sig_disrupted = daemon.caravan_sim.hub_signal('tar_m02aa')
        assert 0.45 <= sig_disrupted['shortage_index'] <= 1.0
        assert sig_disrupted['pressure_tier'] == 'shortage'
        assert sig_disrupted['disrupted_routes'] > 0

        # Consignment vendor UI renders wrapped Freight hint (<= 44 chars/line) with zero opaque tokens
        sent_menus: list[dict] = []
        monkeypatch.setattr(daemon, 'send_remote_menu', lambda cid, spec, _acts=None: (sent_menus.append(dict(spec)), True)[1])
        assert vendors_mod.open_consignment_vendor_menu(daemon, 1, 'Mission', {'id': 1, 'name': 'Mission'}) is True
        menu_txt = sent_menus[-1]['text']
        assert 'Freight:' in menu_txt
        assert len(menu_txt) <= 2000
        hint_lines = [ln for ln in menu_txt.splitlines() if 'Freight:' in ln or 'low' in ln or 'delayed' in ln]
        assert hint_lines and all(len(ln) <= 44 for ln in hint_lines)
        assert not _OPAQUE_TOKEN_RE.search(menu_txt)

        # NPC buyers under shortage pick shortage flavor names while strictly respecting max_npc_bid ceiling
        daemon.players['mission'] = {'name': 'Mission', 'credits': 10_000, 'inventory': []}
        guest_m = {'id': 1, 'name': 'Mission', 'guest': {'name': 'Mission', 'level': 6}}
        t0 = 1_000.0
        cap_price = vendors_mod.max_npc_bid('g_w_vbroswrd01', game_id='k1', price_multiplier=1.0)
        assert cap_price > 10
        with daemon.vendor_mgr.lock:
            daemon.vendor_mgr._load_unlocked()
            daemon.vendor_mgr.data['shelves'].setdefault('hub_tar_m02aa', {})['mission'] = {
                'owner': 'Mission',
                'slots': vendors_mod.DEFAULT_SHELF_SLOTS,
                'rented_at': t0 - 3600.0,
                'expires_at': t0 + 86400.0,
                'accrued_credits': 0,
            }
            daemon.vendor_mgr.data['listings']['lst_sim3'] = {
                'listing_id': 'lst_sim3',
                'store_kind': 'consignment',
                'vendor_id': 'hub_tar_m02aa',
                'zone_id': 'tar_m02aa',
                'owner': 'Mission',
                'owner_lower': 'mission',
                'resref': 'g_w_vbroswrd01',
                'name': 'Vibroblade',
                'asking_price': cap_price,
                'listed_at': t0 - 3600.0,
                'expires_at': t0 + 86400.0,
                'status': 'listed',
                'metadata': {},
            }
            daemon.vendor_mgr._save_unlocked()
        buys = daemon.vendor_mgr.tick_npc_buyers(daemon, now_ts=t0, rng=random.Random(7))
        assert len(buys) == 1
        assert buys[0]['buyer_label'] in vendors_mod.SHORTAGE_NPC_BUYER_FLAVOR_NAMES

        # 4X Strategic Councils consume shortage pressure with 0 LLM calls when offline/no key
        cmgr = coun_mod.CouncilManager(srv_dir / 'councils', conquest_mgr=daemon.conquest_mgr, config=cfg, caravan_sim=daemon.caravan_sim)
        # Disrupt Dantooine to ensure jedi_order HQ zone reflects shortage directly
        daemon.world_event('boss', phase='awake', what='Field beast at enclave', key='boss_danm13_1', zone_id='danm13', pos=(0.0, 0.0, 0.0))
        daemon.caravan_sim.step(now=300.0, conquest_mgr=daemon.conquest_mgr, force=True, active_players=1)
        daemon.caravan_sim.step(now=320.0, conquest_mgr=daemon.conquest_mgr, force=True, active_players=1)
        sup = daemon.caravan_sim.council_supply_signals()
        census = coun_mod.run_zero_llm_census(daemon.conquest_mgr, supply_signals=sup)
        assert census['llm_calls'] == 0
        assert census['dossiers']['jedi_order']['supply_shortages'] >= 1
        assert 'SupplyShortages=' in census['dossiers']['jedi_order']['strat_picture_text']
        assert not _OPAQUE_TOKEN_RE.search(census['dossiers']['jedi_order']['strat_picture_text'])
        cmgr.maybe_tick_census(now=500.0, force=True, async_dispatch=False)

        # World news shortage alert emits clean prose without opaque tokens
        daemon._tick_caravan_shortage_news(400.0)
        news_items = daemon._news().felt_in('tar_m02aa', daemon._news_clock())
        freight_items = [it for it in news_items if str(it.get('id') or '').startswith('freight:tar_m02aa:')]
        assert freight_items, f'Expected freight alert in world_news, got {news_items}'
        assert not _OPAQUE_TOKEN_RE.search(freight_items[-1]['what'])

        # Clearing BOTH Taris & Dantooine disruptions with END_WORDS ('over') lets Taris recover naturally
        daemon.world_event('boss', phase='over', what='Threat cleared', key='boss_taris_1', pos=(0.0, 0.0, 0.0))
        daemon.world_event('boss', phase='over', what='Enclave threat cleared', key='boss_danm13_1', zone_id='danm13', pos=(0.0, 0.0, 0.0))
        for k in range(5):
            daemon.caravan_sim.step(now=600.0 + k * 50.0, conquest_mgr=daemon.conquest_mgr, force=True, active_players=1)
        sig_recovered = daemon.caravan_sim.hub_signal('tar_m02aa')
        assert sig_recovered['shortage_index'] < sig_disrupted['shortage_index']
        assert sig_recovered['pressure_tier'] in ('normal', 'surplus')

        # Wire boundary check: manifest + every RPC argument dict has ZERO KotOR/economy strings
        manifest_text = daemon.caravan_sim.manifest_path.read_text(encoding='utf-8').lower()
        wire_text = json.dumps(wire_log).lower() + '\n' + manifest_text
        for tok in FORBIDDEN_WIRE_TOKENS:
            assert tok not in wire_text, f'Forbidden KotOR/economy token leaked onto wire/manifest: {tok}'
        assert not any(('freight:' in s or 'caravan' in s or 'council' in s) for s in submits)
    finally:
        router.shutdown(wait=False)
        daemon.shutdown()


def test_anti_arbitrage_multiplier_and_hostile_clamping() -> None:
    hostile_shortages = (
        float('nan'), float('inf'), float('-inf'), -5.0, 1e9, 9999999.0, 'nan', 'inf', None, True, False,
    )
    for bad in hostile_shortages:
        clamped = clamp_unit_float(bad, 0.0)
        assert 0.0 <= clamped <= 1.0 and math.isfinite(clamped)
        sig = sanitize_shortage_signal({
            'zone_id': 'tar_m02aa',
            'shortage_index': bad,
            'surplus_index': bad,
            'disrupted_routes': -99,
            'scarce_good': 'credits_exploit_hub_a',
            'tick': float('inf'),
        })
        assert 0.0 <= sig['shortage_index'] <= 1.0
        assert 0.0 <= sig['surplus_index'] <= 1.0
        assert sig['disrupted_routes'] == 0
        assert not _OPAQUE_TOKEN_RE.search(sig['scarce_label'])

    for mult in (0.25, 1.0, 5.0):
        for gid, cat in (('k1', econ_mod.K1_CATALOG), ('k2', econ_mod.K2_CATALOG)):
            for item in cat:
                buy_p = econ_mod.buy_price_for(item, price_multiplier=mult)
                sell_p = econ_mod.sell_value_for(item.resref, game_id=gid, price_multiplier=mult)
                assert sell_p <= max(1, buy_p // 2)
                for s_idx in (0.0, 0.5, 1.0, float('nan'), float('inf'), -10.0, 1e8):
                    bid = vendors_mod.bounded_shortage_npc_bid_cap(
                        item.resref,
                        game_id=gid,
                        price_multiplier=mult,
                        shortage_index=s_idx,
                    )
                    assert bid == vendors_mod.max_npc_bid(item.resref, game_id=gid, price_multiplier=mult)
                    assert bid < buy_p

        # Kolto Starter Crate (200 cr) crystal + medpac sum must stay strictly < 200 across all multipliers
        for crys in econ_mod.KOLTO_STARTER_CRYSTALS:
            c_bid = vendors_mod.bounded_shortage_npc_bid_cap(crys, game_id=gid, price_multiplier=mult, shortage_index=1.0)
            m_bid = vendors_mod.bounded_shortage_npc_bid_cap('g_i_medeqpmnt01', game_id=gid, price_multiplier=mult, shortage_index=1.0)
            assert (c_bid + m_bid) < 200

        # Crafted item bid remains strictly below material_value sink
        craft_bid = vendors_mod.bounded_shortage_npc_bid_cap(
            'g_w_lghtsbr01',
            game_id=gid,
            price_multiplier=mult,
            crafted_material_value=500,
            shortage_index=1.0,
        )
        assert craft_bid < 500


def test_zero_idle_cost_restart_quarantine_sigkill_and_cluster_lifecycle(tmp_path: Path, monkeypatch) -> None:
    dll = _require_or_skip_dll()
    mod_root = _make_fake_mod_root(tmp_path / 'mod_res')
    cfg = srv_mod.SandboxServerConfig(
        zone_id='tar_m02aa',
        galaxy_mode='k1',
        bot_count=0,
        society_sim_enabled=True,
        society_sim_binary=str(dll),
    ).clean()

    # 1) Zero-idle save & RPC discipline when active_players=0 and calm
    sdir_idle = tmp_path / 'srv_idle'
    r_idle = srv_mod.SandboxAiRouter(mod_root, cfg, explicit_key='')
    idle_submits: list[str] = []
    orig_idle_sub = r_idle.submit_async
    r_idle.submit_async = lambda pn, k, fn, cb, **kw: (idle_submits.append(f'{pn}:{k}'), orig_idle_sub(pn, k, fn, cb, **kw))[1]
    d_idle = srv_mod.SandboxServerDaemon(mod_root, ChatCapableHost(module='tar_m02aa'), sdir_idle, cfg, ai_router=r_idle, seed=9)
    try:
        d_idle.initialize_world()
        assert d_idle.caravan_sim is not None and not d_idle.caravan_sim.degraded
        for i in range(4):
            d_idle.caravan_sim.step(now=50.0 + i * 30.0, active_players=0)
            d_idle.caravan_sim.maybe_save(50.0 + i * 30.0)
        assert d_idle.caravan_sim.steps_completed == 0
        assert d_idle.caravan_sim.saves_completed == 0
        assert idle_submits == []
    finally:
        r_idle.shutdown(wait=False)
        d_idle.shutdown()
    assert not (sdir_idle / 'society_sim' / 'caravans' / 'world.sim').exists()

    # 2) Active checkpoint + cluster.db co-existence + paired restart + corrupt quarantine
    state_dir = tmp_path / 'srv_persist'
    state_dir.mkdir(parents=True, exist_ok=True)
    cdb_path = state_dir / 'cluster.db'
    with sqlite3.connect(cdb_path) as conn:
        conn.execute('CREATE TABLE bank (owner TEXT PRIMARY KEY, credits INTEGER)')
        conn.execute("INSERT INTO bank VALUES ('mission', 4200)")
        conn.commit()

    with CaravanLogisticsAdapter(mod_root, state_dir, config=cfg, cli_dll=dll, step_interval_sec=0.0, save_interval_sec=0.0) as sim_a:
        sim_a.on_world_event('tar_m02aa', kind='boss', phase='active', key='boss_p1')
        sim_a.step(now=10.0, force=True, active_players=1)
        assert sim_a.save_checkpoint(force=True) is True
        tick_a = sim_a._tick
        assert tick_a == 4

    with CaravanLogisticsAdapter(mod_root, state_dir, config=cfg, cli_dll=dll, step_interval_sec=0.0, save_interval_sec=0.0) as sim_b:
        assert not sim_b.degraded
        assert sim_b._tick == tick_a
        assert 'boss_p1' in sim_b._active_disruptions.get('hub_a', ())

    # Delete world.sim -> cluster.db untouched and quarantine recovers cleanly
    cp_path = state_dir / 'society_sim' / 'caravans' / 'world.sim'
    cp_path.write_bytes(b'corrupted_bytes')
    with CaravanLogisticsAdapter(mod_root, state_dir, config=cfg, cli_dll=dll) as sim_q:
        assert not sim_q.degraded
        assert sim_q.quarantined_files
    with sqlite3.connect(cdb_path) as conn:
        assert conn.execute("SELECT credits FROM bank WHERE owner='mission'").fetchone()[0] == 4200

    # Lock contention skips .lock unlink in quarantine
    slot_p = tmp_path / 'lock_keep.sim'
    mark_p = tmp_path / 'lock_keep.pair.json'
    lock_p = tmp_path / 'lock_keep.sim.lock'
    slot_p.write_bytes(b'bad')
    mark_p.write_text('{bad', encoding='utf-8')
    lock_p.write_bytes(b'held')
    monkeypatch.setattr('kotor_player2.society_sim.client.checkpoint_lock_held', lambda _p: True)
    quarantine_corrupt_checkpoint(slot_p, mark_p)
    assert lock_p.exists()

    # 3) Forced SIGKILL degrades cleanly without exception
    with CaravanLogisticsAdapter(mod_root, tmp_path / 'srv_kill', config=cfg, cli_dll=dll, step_interval_sec=0.0) as sim_k:
        assert sim_k.client is not None
        sim_k.client.process.kill()
        sim_k.client.process.wait(timeout=3.0)
        sigs = sim_k.step(now=50.0, force=True, active_players=1)
        assert sim_k.degraded is True
        assert sigs['tar_m02aa']['shortage_index'] == 0.0
        assert sim_k.vendor_display_hint('tar_m02aa') == ''

    # 4) Cluster coordinator: _close_shard preserves cluster-owned caravan_sim, _shutdown_hosts closes it
    coord = cluster_mod.SandboxClusterCoordinator(
        mod_root,
        tmp_path / 'cluster_state',
        cfg,
        ai_router=srv_mod.SandboxAiRouter(mod_root, cfg, explicit_key=''),
        shard_spawner=lambda *_a, **_kw: {},
        async_shard_boot=False,
    )
    try:
        assert coord.caravan_sim is not None and not coord.caravan_sim.degraded
        assert coord.council_mgr.caravan_sim is coord.caravan_sim
        child_daemon = srv_mod.SandboxServerDaemon(
            mod_root,
            ChatCapableHost(module='danm13'),
            tmp_path / 'cluster_state' / 'shards' / 'danm13',
            srv_mod.SandboxServerConfig(zone_id='danm13', galaxy_mode='k1', society_sim_enabled=True, society_sim_binary=str(dll)).clean(),
            ai_router=coord.ai_router,
            transfer_callback=coord.request_player_transfer,
            conquest_mgr=coord.conquest_mgr,
            cluster_store=coord.cluster_store,
            council_mgr=coord.council_mgr,
            caravan_sim=coord.caravan_sim,
        )
        child_daemon.initialize_world()
        assert child_daemon.caravan_sim is coord.caravan_sim
        assert child_daemon._owns_caravan_sim is False
        coord._close_shard({'daemon': child_daemon, 'host': None, 'proc': None, 'log_handle': None})
        assert coord.caravan_sim is not None and not coord.caravan_sim.degraded
        assert coord.caravan_sim.client is not None and coord.caravan_sim.client.is_alive()
    finally:
        coord.shutdown()
    assert coord.caravan_sim is None
