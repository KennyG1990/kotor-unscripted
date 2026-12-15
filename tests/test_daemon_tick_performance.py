"""Regression tests for tick-scoped SQLite connection pooling and save coalescing (#242)."""
from __future__ import annotations

import random
import sys
import tempfile
import threading
from pathlib import Path

import pytest

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

import test_story_director as tsd  # noqa: E402
from kotor_player2 import (  # noqa: E402
    cluster_store as store_mod,
    dynamic_quests as dq_mod,
    sandbox_server as sbx_srv,
)
from kotor_player2.mmo_server import travel_profiles  # noqa: E402


def _make_disputant_daemon(root_base: Path, *, keep_store_open: bool | None = None):
    root = tsd._make_fake_mod_root(root_base / 'mod')
    srv_dir = root_base / 'srv'
    host = tsd.ChatCapableHost(module='tar_m02aa')
    host.add_client(11, 'Kaelen', [10.0, 20.0, 0.0], credits=500, level=5)
    cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', ai_provider='none', bot_count=0).clean()
    daemon = sbx_srv.SandboxServerDaemon(
        root,
        host,
        srv_dir,
        cfg,
        seed=19,
        keep_store_open=keep_store_open,
    )
    return host, daemon, srv_dir


def test_pooled_connection_reuses_single_conn_and_supports_non_reentrant_lock(tmp_path):
    lock = threading.Lock()
    store = store_mod.ClusterStore(tmp_path / 'pooled', lock=lock, keep_open=False)
    try:
        opens = 0
        orig_open = store._open_new_connection

        def counted_open(*args, **kwargs):
            nonlocal opens
            opens += 1
            return orig_open(*args, **kwargs)

        store._open_new_connection = counted_open

        with store.pooled_connection():
            assert not lock.locked()
            assert store._pool_depth == 1
            with store.pooled_connection():
                assert not lock.locked()
                assert store._pool_depth == 2
                store.save_players({'Hero': {'name': 'Hero', 'xp': 10}})
                store.save_players({'Hero': {'name': 'Hero', 'xp': 20}})
                assert opens == 1
                assert store._conn is not None
                store.set_keep_open(False)
                assert store._conn is not None
            assert store._pool_depth == 1
            assert store._conn is not None

        assert store._pool_depth == 0
        assert store._conn is None

        with store.transaction():
            with store.pooled_connection():
                store.save_players_unlocked({'Hero': {'name': 'Hero', 'xp': 30}})

        assert store.load_player('Hero')['xp'] == 30
    finally:
        store.close()


def test_standalone_tick_coalesces_quest_stage_saves_and_closes_cleanly():
    with tempfile.TemporaryDirectory() as tmp:
        host, daemon, srv_dir = _make_disputant_daemon(Path(tmp))
        daemon.initialize_world()
        daemon.step()

        guest = host.clients[0]
        dq = dq_mod.build_deterministic_quest(
            daemon.zone, 'faction_diplomacy_mediation', player_level=5, rng=random.Random(9)
        )
        assert daemon._accept_dynamic_quest('Kaelen', guest, dq)
        live_dq = daemon._ensure_player('Kaelen')['active_dynamic_quests'][-1]
        qid = live_dq['qid']
        host.interactions.append(dict(clientId=11, player='Kaelen', role=f'dq_disp_{qid}_0', targetId=901))
        host.interactions.append(dict(clientId=11, player='Kaelen', role=f'dq_disp_{qid}_1', targetId=902))

        opens = 0
        orig_open = daemon.cluster_store._open_new_connection

        def counted_open(*args, **kwargs):
            nonlocal opens
            opens += 1
            return orig_open(*args, **kwargs)

        daemon.cluster_store._open_new_connection = counted_open
        writes_before = daemon.cluster_store.hot_player_writes

        daemon.step()

        assert opens <= 1
        assert daemon.cluster_store.hot_player_writes - writes_before == 1
        assert daemon.cluster_store._conn is None
        assert not daemon._in_tick
        assert not daemon._tick_save_pending

        with store_mod.ClusterStore(srv_dir, keep_open=False) as check_store:
            saved = check_store.load_player('Kaelen')
            saved_dq = next(q for q in saved['active_dynamic_quests'] if q['qid'] == qid)
            assert sorted(saved_dq['interviewed']) == [0, 1]
            assert saved_dq['stage_index'] >= 1
    # Intentionally omit daemon.shutdown() to prove standalone temp cleanup succeeds cleanly.


def test_context_managed_keep_store_open_zero_opens_in_tick():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        with _make_disputant_daemon(tmp_path, keep_store_open=True)[1] as daemon:
            host = daemon.host
            srv_dir = daemon.server_dir
            daemon.initialize_world()
            daemon.step()

            guest = host.clients[0]
            dq = dq_mod.build_deterministic_quest(
                daemon.zone, 'faction_diplomacy_mediation', player_level=5, rng=random.Random(9)
            )
            assert daemon._accept_dynamic_quest('Kaelen', guest, dq)
            live_dq = daemon._ensure_player('Kaelen')['active_dynamic_quests'][-1]
            qid = live_dq['qid']
            host.interactions.append(dict(clientId=11, player='Kaelen', role=f'dq_disp_{qid}_0', targetId=901))
            host.interactions.append(dict(clientId=11, player='Kaelen', role=f'dq_disp_{qid}_1', targetId=902))

            opens = 0
            orig_open = daemon.cluster_store._open_new_connection

            def counted_open(*args, **kwargs):
                nonlocal opens
                opens += 1
                return orig_open(*args, **kwargs)

            daemon.cluster_store._open_new_connection = counted_open
            writes_before = daemon.cluster_store.hot_player_writes

            daemon.step()

            assert opens == 0
            assert daemon.cluster_store.hot_player_writes - writes_before == 1
            assert daemon.cluster_store._conn is not None

        assert daemon.cluster_store._conn is None
        with store_mod.ClusterStore(srv_dir, keep_open=False) as check_store:
            saved = check_store.load_player('Kaelen')
            saved_dq = next(q for q in saved['active_dynamic_quests'] if q['qid'] == qid)
            assert sorted(saved_dq['interviewed']) == [0, 1]


def test_direct_quest_stage_advance_outside_tick_persists_immediately(tmp_path):
    host, daemon, srv_dir = _make_disputant_daemon(tmp_path)
    try:
        daemon.initialize_world()
        daemon.step()

        guest = host.clients[0]
        dq = dq_mod.build_deterministic_quest(
            daemon.zone, 'stolen_heirloom_recovery', player_level=5, rng=random.Random(5)
        )
        assert daemon._accept_dynamic_quest('Kaelen', guest, dq)
        live_dq = daemon._ensure_player('Kaelen')['active_dynamic_quests'][-1]
        qid = live_dq['qid']

        writes_before = daemon.cluster_store.hot_player_writes
        changed, done = daemon._advance_dynamic_quest_stage(
            'Kaelen', guest, live_dq, detail='Direct outside-tick progress'
        )
        assert changed and not done
        assert daemon.cluster_store.hot_player_writes == writes_before + 1
        assert not daemon._tick_save_pending

        with store_mod.ClusterStore(srv_dir, keep_open=False) as check_store:
            saved = check_store.load_player('Kaelen')
            saved_dq = next(q for q in saved['active_dynamic_quests'] if q['qid'] == qid)
            assert saved_dq['stages'][0]['done'] is True
    finally:
        daemon.shutdown()


def test_coalesced_tick_flush_preserves_competing_profile_conflict_protection(tmp_path):
    host, daemon, srv_dir = _make_disputant_daemon(tmp_path)
    try:
        daemon.initialize_world()
        daemon.step()

        guest = host.clients[0]
        dq = dq_mod.build_deterministic_quest(
            daemon.zone, 'faction_diplomacy_mediation', player_level=5, rng=random.Random(9)
        )
        assert daemon._accept_dynamic_quest('Kaelen', guest, dq)
        live_dq = daemon._ensure_player('Kaelen')['active_dynamic_quests'][-1]
        qid = live_dq['qid']
        host.interactions.append(dict(clientId=11, player='Kaelen', role=f'dq_disp_{qid}_0', targetId=901))

        # Competing area advances Kaelen in SQLite before this tick's coalesced flush runs.
        with store_mod.ClusterStore(srv_dir, keep_open=False) as peer:
            other_rec = dict(peer.load_player('Kaelen'))
            other_rec['xp'] = 9999
            peer.save_players({'Kaelen': other_rec})

        with pytest.raises(travel_profiles.Paused):
            daemon.step()

        assert not daemon._in_tick
        assert not daemon._tick_save_pending
        with store_mod.ClusterStore(srv_dir, keep_open=False) as check_store:
            disk = check_store.load_player('Kaelen')
            assert disk['xp'] == 9999
    finally:
        daemon.shutdown()
