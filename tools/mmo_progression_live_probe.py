"""Live 2-Client Hidden `--dedicated` Engine Probe for `FACTION-1`, `RAID-1`, `RAID-2`, and `GROUP-1`.

Runs real `engine.exe` clients + real dedicated shards on `manm26aa` (Hub) & `raid_star_forge` (`sta_m45ad`)
with visible=False, ephemeral UDP ports != 27015, and REONE_COOP_LOOPBACK=1:
  1. FACTION-1: Symmetric 50% rival deduction + antagonist quartermaster lock + Comlink Factions UI
     (`faction1-comlink-standings.png`, 1280x720).
  2. RAID-1: Unattuned !travel raid_star_forge rejected -> craft & single-use bind Hyperspace Transponder Key ->
     persisted attunement -> Comlink Raid Attunement UI (`raid1-comlink-attunement.png`, 1280x720).
  3. RAID-2: Award raid_star_forge rewards -> zero RAID_ONLY_UNIQUES in live bag -> BoP catalyst
     star_forge_alloy blocked in !trade & MARKET-1 -> tradeable schematic scroll transfers cleanly via !trade.
  4. GROUP-1: Reject !ops create on hub manm26aa -> cross-shard transfer attuned Vex & Lyra into live
     raid_star_forge (`sta_m45ad`) -> !ops create / !ops invite / !ops accept -> verify live C++ engine
     party_id == 10001 for both clients + !o chat.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import socket
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

import mmo_systematic_overhaul_harness as mmo_h  # noqa: E402
from hidden_clients import _launch_client  # noqa: E402
from kotor_player2 import (  # noqa: E402
    engine as eng_mod,
    factions as factions_mod,
    games as games_mod,
    mmo_comlink as comlink_mod,
    mmo_crafting as craft_mod,
    mmo_economy as econ_mod,
    mmo_raids as raids_mod,
    mmo_vendors as vendors_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)

ARTIFACT_DIR = Path(os.environ.get('KOTOR_ARTIFACT_DIR') or (ROOT / 'local' / 'runs' / 'mmo_progression_live_probe'))
SHOT_FACTIONS = ARTIFACT_DIR / 'faction1-comlink-standings.png'
SHOT_ATTUNE = ARTIFACT_DIR / 'raid1-comlink-attunement.png'


def _dismiss_menu(cluster, ch: eng_mod.Channel, timeout: float = 8.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        ds = ch.state('dumpstate') or {}
        if ds.get('screen') == 'in_game':
            return True
        if ds.get('screen') in ('in_game_menu', 'container', 'store'):
            try:
                ch.cmd('closescreen')
            except RuntimeError:
                pass
        if ds.get('paused'):
            try:
                ch.cmd('key Space')
            except RuntimeError:
                pass
        cluster.step_all()
        time.sleep(0.18)
    raise TimeoutError(f"Client menu did not return to in_game: {ch.state('dumpstate')}")


def _wait_menu_open(cluster, ch: eng_mod.Channel, timeout: float = 8.0) -> str:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        cluster.step_all()
        ds = ch.state('dumpstate') or {}
        if ds.get('screen') == 'in_game_menu':
            return 'in_game_menu'
        time.sleep(0.15)
    return str((ch.state('dumpstate') or {}).get('screen') or '')


def _send_chat_and_pump(cluster, ch: eng_mod.Channel, msg: str, wait_sec: float = 1.1):
    ch.cmd(f'coopsay {msg}')
    mmo_h._pump_cluster(cluster, wait_sec)


def _live_inventory(daemon, guest_entry: dict):
    res = daemon._sandbox_op('inventory', str(int(guest_entry['id'])))
    return int(res.get('credits') or 0), list(res.get('items') or ())


def main() -> int:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    os.environ['NO_PROXY'] = '127.0.0.1,localhost'
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-progression-live-probe'
    cluster_dir = run / 'cluster-state'
    cluster_dir.mkdir(parents=True, exist_ok=True)

    checks: list[dict] = []

    def check(name: str, passed: bool, detail=None):
        ok = bool(passed)
        checks.append(dict(name=name, passed=ok, detail=detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False)[:320]}", flush=True)
        return ok

    procs = []
    log_files = []
    channels = []
    cluster = None
    shots = {}
    try:
        eset = eng_mod.engine_set(ROOT)
        src_game_dir = ROOT / 'test-install'
        iso_game_dir = mmo_h._build_isolated_game_dir(src_game_dir, run / 'isolated-game')

        udp_port = eng_mod.available_port(socket.SOCK_DGRAM)
        while 27000 <= udp_port <= 27030:
            udp_port = eng_mod.available_port(socket.SOCK_DGRAM)

        cfg = sbx_srv.SandboxServerConfig(
            server_name='MMO Progression Live Probe',
            port=udp_port,
            max_players=16,
            galaxy_mode=games_mod.default_mmo_galaxy_mode(ROOT),
            zone_id='manm26aa',
            bot_count=0,
            starting_credits=3000,
            single_port_mux=False,
            enforce_raid_level_gate=False,
            enforce_raid_attunement=True,
        ).clean()

        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT,
            cluster_dir,
            cfg,
            seed=2027,
            loopback_only=True,
            isolated_runtime=True,
            game_dir=iso_game_dir,
        )
        gw = cluster.boot_gateway()
        gw_daemon = gw['daemon']
        gw_host = gw['host']

        client_defs = [
            dict(name='Vex', tag='c1', class_name='soldier', gender='male', dir=run / 'c1'),
            dict(name='Lyra', tag='c2', class_name='scout', gender='female', dir=run / 'c2'),
        ]
        for spec in client_defs:
            _launch_client(cluster, eset, iso_game_dir, udp_port, spec, run, procs, log_files, channels, galaxy_mode=cfg.galaxy_mode)

        c1, c2 = client_defs[0]['ch'], client_defs[1]['ch']
        mmo_h._pump_cluster(cluster, 1.0)
        net = gw_host.state('netstatus') or {}
        g_vex = gw_daemon._find_guest_by_name(net.get('clients'), 'Vex')
        g_lyra = gw_daemon._find_guest_by_name(net.get('clients'), 'Lyra')

        # 1. FACTION-1: Antagonist 50% decay + Rival Gate + Comlink UI Screenshot #1
        pv = gw_daemon._ensure_player('Vex', mark_dirty=True)
        factions_mod.apply_reputation_delta(pv, 'sith_academy', 200)
        factions_mod.apply_reputation_delta(pv, 'jedi_order', 140)
        gw_daemon._save_players()
        sith_after = int(pv['reputation']['sith_academy'])
        jedi_after = int(pv['reputation']['jedi_order'])
        ok_lock, lock_msg = factions_mod.can_access_faction_feature(pv, 'jedi_order', min_rep=100)
        comlink_mod.open_factions_menu(gw_daemon, int(g_vex['id']), 'Vex', g_vex)
        scr_f = _wait_menu_open(cluster, c1)
        time.sleep(0.35)
        shots['faction1_comlink_standings'] = mmo_h._capture_png(c1, client_defs[0]['dir'], 'faction1_comlink_standings', SHOT_FACTIONS)
        _dismiss_menu(cluster, c1)
        check(
            'faction1_rival_coupling_gate_and_comlink_rendered',
            sith_after == 130 and jedi_after == 140 and (not ok_lock) and 'Sith Academy' in lock_msg
            and scr_f == 'in_game_menu'
            and shots['faction1_comlink_standings']['bytes'] > 20000
            and max(shots['faction1_comlink_standings']['mean_rgb']) > 5.0,
            dict(sith=sith_after, jedi=jedi_after, lock_msg=lock_msg, shot=shots['faction1_comlink_standings']),
        )

        # 2. RAID-1: Unattuned rejection -> craft & bind Transponder Key -> persistence -> Comlink Attune Screenshot #2
        gw_daemon.events.clear()
        unatt_travel = gw_daemon._travel_to_zone('Vex', 'raid_star_forge', guest_entry=g_vex, bypass_cross_planet_check=True)
        unatt_blocked_msg = any('[RAID ATTUNE]' in e for e in gw_daemon.events)

        cmgr = craft_mod._craft_mgr(gw_daemon)
        sv = {'conductivity': 650, 'density': 650, 'resonance': 650, 'stability': 650}
        for fam in ('ore', 'crystal', 'techparts'):
            cmgr.add_material_lot('Vex', fam, 'Dantooine', sv, 1)
        cmgr.grant_salvage_core('Vex', 'salvage_core_t2', 1)
        _send_chat_and_pump(cluster, c1, '!craft key star_forge', 0.9)
        _send_chat_and_pump(cluster, c1, '!attune use star_forge', 0.9)
        ok_reuse, reuse_msg = raids_mod.use_transponder_key(gw_daemon, 'Vex', 'star_forge')
        persisted_att = 'star_forge' in (gw_daemon._ensure_player('Vex', refresh_from_disk=True).get('raid_attunements') or ())

        comlink_mod.open_raid_attunement_menu(gw_daemon, int(g_vex['id']), 'Vex', g_vex)
        scr_a = _wait_menu_open(cluster, c1)
        time.sleep(0.35)
        shots['raid1_comlink_attunement'] = mmo_h._capture_png(c1, client_defs[0]['dir'], 'raid1_comlink_attunement', SHOT_ATTUNE)
        _dismiss_menu(cluster, c1)
        check(
            'raid1_attunement_gate_key_bind_and_comlink_rendered',
            (not unatt_travel) and unatt_blocked_msg and persisted_att and (not ok_reuse) and 'already attuned' in reuse_msg
            and scr_a == 'in_game_menu'
            and shots['raid1_comlink_attunement']['bytes'] > 20000
            and max(shots['raid1_comlink_attunement']['mean_rgb']) > 5.0,
            dict(unatt_blocked_msg=unatt_blocked_msg, persisted=persisted_att, reuse_msg=reuse_msg, shot=shots['raid1_comlink_attunement']),
        )

        # 3. RAID-2: Non-BiS raid drops, BoP Catalyst lock, live !trade Schematic Scroll
        rw_res = raids_mod.award_raid_rewards(gw_daemon, g_vex, 'Vex', 'raid_star_forge')
        mmo_h._pump_cluster(cluster, 0.7)
        _, vex_bag = _live_inventory(gw_daemon, g_vex)
        zero_bis = not any(econ_mod.is_raid_restricted(str(it.get('resref') or '')) for it in vex_bag)
        ok_m_cat, _, m_cat_err, _ = vendors_mod._take_marketable_asset(gw_daemon, g_vex, 'Vex', str(int(g_vex['id'])), 'star_forge_alloy')
        bp_id = rw_res['schematic']

        _send_chat_and_pump(cluster, c1, '!trade Lyra', 0.8)
        ok_tcat, tcat_msg = gw_daemon.trade_mgr.add_item(gw_daemon, g_vex, 'Vex', 'star_forge_alloy', 1)
        _send_chat_and_pump(cluster, c1, f'!trade add {bp_id}', 0.8)
        _send_chat_and_pump(cluster, c1, '!trade confirm', 0.8)
        _send_chat_and_pump(cluster, c2, '!trade confirm', 0.9)
        with cmgr.lock:
            cmgr._load_unlocked()
            lyra_scrolls = int(cmgr._ensure_crafter_unlocked('Lyra')['schematic_scrolls'].get(bp_id) or 0)
            vex_scrolls = int(cmgr._ensure_crafter_unlocked('Vex')['schematic_scrolls'].get(bp_id) or 0)
        check(
            'raid2_non_bis_bop_lock_and_schematic_trade',
            zero_bis and (not ok_m_cat) and 'Bind-on-Pickup' in m_cat_err and (not ok_tcat) and 'Bind-on-Pickup' in tcat_msg
            and lyra_scrolls == 1 and vex_scrolls == 0,
            dict(zero_bis=zero_bis, bp_id=bp_id, m_cat_err=m_cat_err, lyra_scrolls=lyra_scrolls, vex_scrolls=vex_scrolls),
        )

        # 4. GROUP-1: Hub refusal + cross-shard attuned transfer into raid_star_forge + live C++ Ops sync
        _send_chat_and_pump(cluster, c1, '!ops create', 0.8)
        hub_ops_refused = gw_daemon.ops_mgr.ops_of('Vex') is None and any('open raid arenas' in e for e in gw_daemon.events)

        raids_mod.grant_attunement(gw_daemon, 'Lyra', 'star_forge')
        ok_tx1 = gw_daemon._travel_to_zone('Vex', 'raid_star_forge', guest_entry=g_vex, bypass_cross_planet_check=True)
        ok_tx2 = gw_daemon._travel_to_zone('Lyra', 'raid_star_forge', guest_entry=g_lyra, bypass_cross_planet_check=True)
        eng_mod.wait_for(lambda c=c1: mmo_h._client_ready(c, 'sta_m45ad'), lambda ok: ok, timeout=55)
        eng_mod.wait_for(lambda c=c2: mmo_h._client_ready(c, 'sta_m45ad'), lambda ok: ok, timeout=55)
        mmo_h._pump_cluster(cluster, 1.0)

        raid_sh = cluster.shards['raid_star_forge']
        raid_daemon = raid_sh['daemon']
        raid_host = raid_sh['host']
        _send_chat_and_pump(cluster, c1, '!ops create', 0.9)
        _send_chat_and_pump(cluster, c1, '!ops invite Lyra', 0.9)
        _send_chat_and_pump(cluster, c2, '!ops accept', 1.1)
        _send_chat_and_pump(cluster, c1, '!o Hold the crucible line', 0.9)

        ops = raid_daemon.ops_mgr.ops_of('Vex')
        party_st = raid_daemon._sandbox_op('pvp', 'status') or {}
        rows = party_st.get('guests') or party_st.get('players') or []
        cpp_pids = {
            str(r.get('name') or '').strip(): int(r.get('party_id') or 0)
            for r in rows if isinstance(r, dict)
        }
        expected_pid = (raids_mod.OPS_CPP_PARTY_OFFSET + int(ops['id'])) if ops else 0
        ops_chat_ok = any('[OPS #' in e and 'Hold the crucible line' in e for e in raid_daemon.events)
        check(
            'group1_hub_reject_raid_ops_link_and_cpp_party_sync',
            hub_ops_refused and ok_tx1 and ok_tx2 and ops is not None
            and sorted(raid_daemon.ops_mgr.members_of(ops)) == ['Lyra', 'Vex']
            and expected_pid >= 10001
            and raid_daemon._synced_party.get('Vex') == expected_pid
            and raid_daemon._synced_party.get('Lyra') == expected_pid
            and cpp_pids.get('Vex') == expected_pid
            and cpp_pids.get('Lyra') == expected_pid
            and ops_chat_ok,
            dict(
                hub_ops_refused=hub_ops_refused,
                ok_tx=(ok_tx1, ok_tx2),
                expected_pid=expected_pid,
                cpp_pids=cpp_pids,
                ops_chat_ok=ops_chat_ok,
            ),
        )

        passed_all = all(c['passed'] for c in checks)
        summary = {
            'date': datetime.now(timezone.utc).strftime('%Y-%m-%d'),
            'specs': ['FACTION-1', 'RAID-1', 'RAID-2', 'GROUP-1'],
            'passed': passed_all,
            'passed_count': sum(1 for c in checks if c['passed']),
            'total_checks': len(checks),
            'checks': [
                {
                    'name': c['name'],
                    'passed': c['passed'],
                    'summary': re.sub(r'[A-Za-z]:\\[^\s"\']+', '<redacted>', json.dumps(c['detail'], ensure_ascii=False))[:240],
                }
                for c in checks
            ],
            'screenshots': shots,
        }
        (run / 'live-probe-summary.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')
        print(f"ALL_PASSED={passed_all} ({summary['passed_count']}/{summary['total_checks']})", flush=True)
        return 0 if passed_all else 1
    finally:
        for ch in channels:
            try:
                ch.cmd('quit')
            except Exception:
                pass
            try:
                ch.close()
            except Exception:
                pass
        for p in procs:
            if p.poll() is None:
                try:
                    p.wait(timeout=6)
                except Exception:
                    p.terminate()
        for lf in log_files:
            try:
                lf.close()
            except Exception:
                pass
        if cluster is not None:
            cluster.shutdown()


if __name__ == '__main__':
    rc = main()
    sys.stdout.flush()
    os._exit(rc)
