"""Regression tests for K1 overlay isolation (#253), arrival spread (#254), and Scout kit class resolution (#255)."""
from __future__ import annotations

import base64
import json
import math
import struct
import sys
import threading
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from kotor_player2 import sandbox_cluster as sbx_clu, sandbox_server as sbx_srv  # noqa: E402
from kotor_player2.mmo_server.daemon_arrivals import decode_guest_primary_class_id  # noqa: E402
from tools import sandbox_client as sbx_cli  # noqa: E402


def _make_fake_install(root: Path, *, exe_name: str, modules: tuple[str, ...]) -> None:
    for rel in ('chitin.key', 'dialog.tlk', exe_name, 'data/2da.bif', *(f'modules/{m}.rim' for m in modules)):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b'k' * 64)


def _encode_guest_character(
    name: str,
    classes: list[tuple[int, int]],
    *,
    appearance: int = 1,
    gender: int = 0,
    portrait: int = 1,
    msg_type: int = 23,
) -> str:
    name_bytes = name.encode('utf-8')
    parts = [
        struct.pack('<BH', msg_type, len(name_bytes)),
        name_bytes,
        struct.pack('<iBiB', appearance, gender, portrait, len(classes)),
    ]
    for clazz, lvl in classes:
        parts.append(struct.pack('<hh', clazz, lvl))
    parts.append(b'\x0a' * 6 + b'\x00' * 8 + struct.pack('<HHiiiiihhhBHH', 0, 0, 0, 100, 10, 10, 0, 0, 0, 0, 100, 0, 0))
    return base64.b64encode(b''.join(parts)).decode('ascii')


class _ArrivalHost:
    def __init__(self, clients: list[dict], *, vault_rows: list[dict] | None = None, fail_vault: bool = False):
        self.clients = list(clients)
        self.vault_rows = list(vault_rows or [])
        self.fail_vault = fail_vault
        self.commands: list[str] = []
        self.moves: list[tuple[str, float, float, float]] = []
        self.safe_point_queries: list[tuple[float, float, float]] = []
        self.granted_by_who: dict[str, list[str]] = {}
        self.perks_by_who: dict[str, str] = {}

    def cmd(self, text: str):
        s = str(text)
        self.commands.append(s)
        if not s.startswith('coopsandbox '):
            return {'ok': True, 'output': []}
        parts = s.split()
        op = parts[1] if len(parts) > 1 else ''
        if op == 'vault_export':
            if self.fail_vault:
                return {'ok': False, 'error': 'vault export unavailable', 'output': []}
            flt = parts[2].lower() if len(parts) > 2 else ''
            rows = [
                r for r in self.vault_rows
                if not flt or str(r.get('name') or '').lower() == flt
            ]
            return {'ok': True, 'output': [json.dumps({'ok': True, 'players': rows})]}
        if op == 'grant':
            who = parts[2]
            tpls = [t for t in parts[5].split(',') if t and t != '-']
            self.granted_by_who.setdefault(who, []).extend(tpls)
            return {'ok': True, 'output': [json.dumps({'ok': True, 'items': tpls})]}
        if op == 'perk':
            who = parts[2]
            self.perks_by_who[who] = parts[3]
            return {'ok': True, 'output': [json.dumps({'ok': True})]}
        if op == 'safe_point':
            px, py, pz = float(parts[2]), float(parts[3]), float(parts[4])
            self.safe_point_queries.append((px, py, pz))
            return {'ok': True, 'output': [json.dumps({'ok': True, 'x': px, 'y': py, 'z': pz})]}
        if op == 'move':
            who = parts[2]
            px, py, pz = float(parts[3]), float(parts[4]), float(parts[5])
            self.moves.append((who, px, py, pz))
            for c in self.clients:
                g = c.get('guest') or {}
                if str(c.get('id')) == who or str(g.get('name') or c.get('name') or '').lower() == who.lower():
                    g['position'] = [px, py, pz]
            return {'ok': True, 'output': [json.dumps({'ok': True})]}
        return {'ok': True, 'output': [json.dumps({'ok': True})]}

    def state(self, what: str):
        if what == 'netstatus':
            return {'clients': list(self.clients)}
        return {}


def test_k1_mode_stays_pure_even_when_k2_exists_on_disk(tmp_path):
    k1_dir = tmp_path / 'test-install'
    k2_dir = tmp_path / 'games' / 'k2'
    _make_fake_install(k1_dir, exe_name='swkotor.exe', modules=('tar_m02aa',))
    _make_fake_install(k2_dir, exe_name='swkotor2.exe', modules=('301nar',))

    cfg_k1 = sbx_srv.SandboxServerConfig(galaxy_mode='k1', zone_id='tar_m02aa', port=27040).clean()
    coord_k1 = sbx_clu.SandboxClusterCoordinator(
        tmp_path,
        tmp_path / 'srv_k1',
        cfg_k1,
        game_dir=k1_dir,
        k2_game_dir=k2_dir,
    )
    try:
        ded_k1 = sbx_clu.build_dedicated_args(
            tmp_path / 'engine.exe',
            k1_dir,
            cfg_k1,
            29040,
            k1_dir=coord_k1.game_dir,
            k2_dir=coord_k1.k2_game_dir,
        )
        assert ded_k1[ded_k1.index('--hud') + 1] == 'k1'
        assert '--k2game' not in ded_k1
        assert '--k2merge' not in ded_k1
        assert '--coop-require-k2' not in ded_k1

        cli_k1 = sbx_cli.build_client_args(
            tmp_path / 'engine.exe',
            k1_dir,
            'K1OnlyBot',
            '127.0.0.1:27040',
            galaxy_mode='k1',
            k1_dir=k1_dir,
            k2_dir=k2_dir,
        )
        assert cli_k1[cli_k1.index('--hud') + 1] == 'k1'
        assert '--k2game' not in cli_k1
        assert '--k2merge' not in cli_k1

        cfg_comb = sbx_srv.SandboxServerConfig(galaxy_mode='combined', zone_id='tar_m02aa', port=27041).clean()
        ded_comb = sbx_clu.build_dedicated_args(
            tmp_path / 'engine.exe',
            k1_dir,
            cfg_comb,
            29041,
            k1_dir=k1_dir,
            k2_dir=k2_dir,
        )
        assert ded_comb[ded_comb.index('--hud') + 1] == 'k2'
        assert '--k2game' in ded_comb
        assert '--k2merge' in ded_comb
        assert '--coop-require-k2' in ded_comb

        cli_comb = sbx_cli.build_client_args(
            tmp_path / 'engine.exe',
            k1_dir,
            'CombinedBot',
            '127.0.0.1:27041',
            galaxy_mode='combined',
            k1_dir=k1_dir,
            k2_dir=k2_dir,
        )
        assert cli_comb[cli_comb.index('--hud') + 1] == 'k2'
        assert '--k2game' in cli_comb
        assert cli_comb[cli_comb.index('--k2merge') + 1] == '1'
    finally:
        coord_k1.cluster_store.close()


def test_decode_guest_primary_class_id_roundtrip_and_guards():
    for class_id in (0, 1, 2, 3, 4, 5):
        b64 = _encode_guest_character('PlayBotB', [(class_id, 4)])
        assert decode_guest_primary_class_id(b64) == class_id

    assert decode_guest_primary_class_id('') is None
    assert decode_guest_primary_class_id('not-valid-b64!') is None
    assert decode_guest_primary_class_id(_encode_guest_character('BadType', [(1, 1)], msg_type=22)) is None
    assert decode_guest_primary_class_id(_encode_guest_character('NoClasses', [])) is None
    assert decode_guest_primary_class_id(base64.b64encode(b'\x17\x05\x00abc').decode('ascii')) is None


def test_scout_resolved_via_vault_export_and_variants(tmp_path):
    scout_b64 = _encode_guest_character('PlayBotB', [(1, 1)])
    scoundrel_b64 = _encode_guest_character('SlyBot', [(2, 1)])
    clients = [
        {
            'id': 11,
            'name': 'PlayBotB',
            'guest': {'id': 211, 'name': 'PlayBotB', 'level': 1, 'position': [10.0, 10.0, 0.0]},
        },
        {
            'id': 12,
            'name': 'SlyBot',
            'guest': {'id': 212, 'name': 'SlyBot', 'level': 1, 'position': [20.0, 10.0, 0.0]},
        },
    ]
    host = _ArrivalHost(
        clients,
        vault_rows=[{'name': 'PlayBotB', 'token': '123', 'b64': scout_b64}],
    )
    cfg = sbx_srv.SandboxServerConfig(galaxy_mode='k1', zone_id='tar_m02aa', bot_count=0).clean()
    daemon = sbx_srv.SandboxServerDaemon(
        tmp_path, host, tmp_path / 'srv_class', cfg, shared_players_lock=threading.RLock(), seed=5
    )
    try:
        sly_prec = daemon._ensure_player('SlyBot')
        sly_prec['vault_b64'] = scoundrel_b64

        daemon._provision_new_guests(clients)

        assert daemon.players['PlayBotB']['class_key'] == 'scout'
        assert 'g_a_class5001' in host.granted_by_who['11']
        assert host.perks_by_who['11'] == '30,31,11,84'
        assert any('PlayBotB outfitted with Scout starter gear' in ev for ev in daemon.events)

        assert daemon.players['SlyBot']['class_key'] == 'scoundrel'
        assert 'g_a_class4001' in host.granted_by_who['12']
        assert any('SlyBot outfitted with Scoundrel starter gear' in ev for ev in daemon.events)

        assert daemon._guest_class_key({'guest': {'classes': [{'id': 1}]}}, {}) == 'scout'
        assert daemon._guest_class_key({'guest': {'classes': [{'class': 'scoundrel'}]}}, {}) == 'scoundrel'
        assert daemon._guest_class_key({'guest': {'class': 1}}, {}) == 'scout'

        host_err = _ArrivalHost(clients[:1], fail_vault=True)
        daemon.host = host_err
        assert daemon._guest_class_key(clients[0], {}, allow_vault_export=True) == 'soldier'
    finally:
        daemon.cluster_store.close()


def test_hub_arrival_spreads_overlapping_players_and_keeps_solo_exact(tmp_path):
    hub = [95.845, 95.838, 0.0]

    def _preseed(d):
        for name in ('PlayBotA', 'PlayBotB'):
            prec = d._ensure_player(name)
            prec['starter_kit_granted'] = True
            prec['granted_kits'] = ['k1:soldier']
            prec['district'] = 'hub_plaza'
            prec['class_key'] = 'soldier'

    # 1. Solo arrival on hub-override zone ('901mal') lands at exact hub_plaza anchor without safe_point RPCs.
    solo_clients = [{'id': 1, 'name': 'PlayBotA', 'guest': {'id': 101, 'name': 'PlayBotA', 'level': 1, 'position': [10.0, 10.0, 0.0]}}]
    solo_host = _ArrivalHost(solo_clients)
    cfg_hub = sbx_srv.SandboxServerConfig(galaxy_mode='combined', zone_id='901mal', bot_count=0).clean()
    assert cfg_hub.zone_id == '901mal'
    d_solo = sbx_srv.SandboxServerDaemon(
        tmp_path, solo_host, tmp_path / 'srv_solo', cfg_hub, shared_players_lock=threading.RLock(), seed=5
    )
    try:
        d_solo.districts = {'hub_plaza': list(hub)}
        d_solo._vanilla_entry_pos = (10.0, 10.0, 0.0)
        _preseed(d_solo)
        d_solo._provision_new_guests(solo_clients)
        assert len(solo_host.moves) == 1
        assert math.isclose(solo_host.moves[0][1], hub[0], abs_tol=0.02)
        assert math.isclose(solo_host.moves[0][2], hub[1], abs_tol=0.02)
        assert solo_host.safe_point_queries == []
    finally:
        d_solo.cluster_store.close()

    # 2. Simultaneous two-player hub-override arrival keeps both separated cleanly.
    pair_clients = [
        {'id': 1, 'name': 'PlayBotA', 'guest': {'id': 101, 'name': 'PlayBotA', 'level': 1, 'position': [10.0, 10.0, 0.0]}},
        {'id': 2, 'name': 'PlayBotB', 'guest': {'id': 102, 'name': 'PlayBotB', 'level': 1, 'position': [10.0, 10.0, 0.0]}},
    ]
    pair_host = _ArrivalHost(pair_clients)
    d_pair = sbx_srv.SandboxServerDaemon(
        tmp_path, pair_host, tmp_path / 'srv_pair', cfg_hub, shared_players_lock=threading.RLock(), seed=5
    )
    try:
        d_pair.districts = {'hub_plaza': list(hub)}
        d_pair._vanilla_entry_pos = (10.0, 10.0, 0.0)
        _preseed(d_pair)
        d_pair._provision_new_guests(pair_clients)
        assert len(pair_host.moves) == 2
        pos_a = pair_clients[0]['guest']['position']
        pos_b = pair_clients[1]['guest']['position']
        assert math.hypot(pos_a[0] - pos_b[0], pos_a[1] - pos_b[1]) >= 1.35
        assert len(pair_host.safe_point_queries) >= 1
    finally:
        d_pair.cluster_store.close()

    # 3. Taris hub ('tar_m02aa') simultaneous arrival on same entry spot also separates cleanly.
    tar_clients = [
        {'id': 1, 'name': 'PlayBotA', 'guest': {'id': 101, 'name': 'PlayBotA', 'level': 1, 'position': list(hub)}},
        {'id': 2, 'name': 'PlayBotB', 'guest': {'id': 102, 'name': 'PlayBotB', 'level': 1, 'position': list(hub)}},
    ]
    tar_host = _ArrivalHost(tar_clients)
    cfg_tar = sbx_srv.SandboxServerConfig(galaxy_mode='k1', zone_id='tar_m02aa', bot_count=0).clean()
    d_tar = sbx_srv.SandboxServerDaemon(
        tmp_path, tar_host, tmp_path / 'srv_tar_pair', cfg_tar, shared_players_lock=threading.RLock(), seed=5
    )
    try:
        _preseed(d_tar)
        d_tar._provision_new_guests(tar_clients)
        assert len(tar_host.moves) == 1
        pos_a = tar_clients[0]['guest']['position']
        pos_b = tar_clients[1]['guest']['position']
        assert math.hypot(pos_a[0] - pos_b[0], pos_a[1] - pos_b[1]) >= 1.35
    finally:
        d_tar.cluster_store.close()


def test_frontier_arrival_separates_identical_positions_and_ignores_nan(tmp_path):
    spawn_pt = [355.275, 172.245, 8.246]
    clients = [
        {'id': 1, 'name': 'FrontBotA', 'guest': {'id': 101, 'name': 'FrontBotA', 'level': 3, 'position': list(spawn_pt)}},
        {'id': 2, 'name': 'FrontBotB', 'guest': {'id': 102, 'name': 'FrontBotB', 'level': 3, 'position': list(spawn_pt)}},
        {'id': 3, 'name': 'ClearBotC', 'guest': {'id': 103, 'name': 'ClearBotC', 'level': 3, 'position': [360.0, 172.245, 8.246]}},
        {'id': 4, 'name': 'BadPosBotD', 'guest': {'id': 104, 'name': 'BadPosBotD', 'level': 3, 'position': [float('nan'), 1.0, 0.0]}},
    ]
    host = _ArrivalHost(clients)
    cfg = sbx_srv.SandboxServerConfig(galaxy_mode='k1', zone_id='tar_m03aa', bot_count=0).clean()
    daemon = sbx_srv.SandboxServerDaemon(
        tmp_path, host, tmp_path / 'srv_frontier', cfg, shared_players_lock=threading.RLock(), seed=5
    )
    try:
        for name in ('FrontBotA', 'FrontBotB', 'ClearBotC', 'BadPosBotD'):
            prec = daemon._ensure_player(name)
            prec['starter_kit_granted'] = True
            prec['granted_kits'] = ['k1:soldier']
            prec['district'] = 'hub_plaza'
            prec['class_key'] = 'soldier'

        daemon._provision_new_guests(clients)

        # Only FrontBotA needs moving; once shifted, FrontBotB is already clear of everyone.
        assert len(host.moves) == 1
        assert host.moves[0][0] == '1'
        pos_a = clients[0]['guest']['position']
        pos_b = clients[1]['guest']['position']
        assert math.hypot(pos_a[0] - pos_b[0], pos_a[1] - pos_b[1]) >= 1.35
    finally:
        daemon.cluster_store.close()
