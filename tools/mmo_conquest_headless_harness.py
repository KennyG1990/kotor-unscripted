"""Live Multi-Shard Hidden-Engine E2E Stress & Conquest Verification Harness (`CONQUEST-1`).

Verifies against real isolated `engine.exe` shards and 2 concurrent 1920x1080 hidden clients:
  1. Safe hub (`tar_m02aa`) and immutable Faction HQ (`tar_m11aa`) spawn ZERO Control Beacons
     and deterministically reject `!conquest push` (`safe_sanctuary` / `hq_immutable_sanctuary`).
  2. Contested warfront (`tar_m03aa`) spawns `mmo_beacon_tar_m03aa` and replicates its local
     object ID cleanly onto both live clients (`dumpstate['coop']['objects']`).
  3. Unaligned client clicking physical Control Beacon opens `ModMenuScreen` (`Control Beacon`),
     renders cleanly at 1920x1080 (`conquest-beacon-unaligned.png`), rejects unaligned capture
     without assigning `freelancer`, and routes to Faction HQ Leads.
  4. Cooldown enforcement (`beacon_cooldown`), distance check (`!conquest push` > 20m blocked),
     cross-planet faction (`czerka_corp` vs `hidden_beks`) tug-of-war to 100% live GUI flip,
     `[TERRITORY CAPTURED!]` broadcast, and 2-hour Stabilization Lock (`stabilization_locked`).
  5. Live `!warmap ui` `Galaxy War Map` `ModMenuScreen` + locked Beacon 1920x1080 renders
     (`conquest-galaxy-warmap.png`, `conquest-beacon-captured.png`), RCON `conquest` parity,
     and fresh-reload persistence from `conquest.json` + `conquest.json.bak`.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT, ROOT / 'tools'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from kotor_player2 import (  # noqa: E402
    conquest as conquest_mod,
    engine as eng_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
import mmo_dynamic_quests_e2e_harness as dq_h  # noqa: E402
import mmo_systematic_overhaul_harness as msys  # noqa: E402
from hidden_clients import _spawn_profile_client  # noqa: E402

ARTIFACT_DIR = Path(os.environ.get('KOTOR_ARTIFACT_DIR') or (ROOT / 'local' / 'artifacts'))
VALIDATION_JSON = ROOT / 'validation' / '2026-12-07-conquest-1-headless-e2e.json'
SHOT_BEACON_UNALIGNED = ARTIFACT_DIR / 'conquest-beacon-unaligned.png'
SHOT_WARMAP = ARTIFACT_DIR / 'conquest-galaxy-warmap.png'
SHOT_BEACON_LOCKED = ARTIFACT_DIR / 'conquest-beacon-captured.png'


def main() -> int:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    VALIDATION_JSON.parent.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-mmo-conquest-e2e'
    cluster_dir = run / 'cluster-state'
    cluster_dir.mkdir(parents=True, exist_ok=True)

    checks = []
    shots = {}
    metrics = {}

    def check(name: str, passed, detail=None):
        ok = bool(passed)
        checks.append(dict(name=name, passed=ok, detail=detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False)[:420]}", flush=True)
        return ok

    procs = []
    log_files = []
    channels = []
    cluster = None
    try:
        src_game_dir = ROOT / 'test-install'
        iso_game_dir = msys._build_isolated_game_dir(src_game_dir, run / 'iso_game')
        udp_port = eng_mod.available_port(socket.SOCK_DGRAM)
        while udp_port == 27015:
            udp_port = eng_mod.available_port(socket.SOCK_DGRAM)

        cfg = sbx_srv.SandboxServerConfig(
            server_name='MMO Conquest E2E Cluster',
            port=udp_port,
            max_players=8,
            zone_id='tar_m02aa',
            bot_count=0,
            xp_multiplier=1.0,
            jedi_unlock_level=8,
            idle_shard_ttl_sec=240,
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg, seed=83, loopback_only=True, isolated_runtime=True,
        )
        gw = cluster.boot_gateway()
        tar02_daemon = gw['daemon']
        tar02_host = gw['host']

        eset = eng_mod.engine_set(ROOT)
        c1_dir = run / 'c1'
        c2_dir = run / 'c2'
        eng_mod.copy_runtime(eset['join'], c1_dir)
        eng_mod.copy_runtime(eset['join'], c2_dir)

        addr = f'127.0.0.1:{udp_port}'
        _, c1 = _spawn_profile_client(
            c1_dir, iso_game_dir, 'KaelaBek', 'soldier', 'female', addr,
            run / 'c1_client', run / 'profile_c1.json', cluster, procs, log_files, channels,
        )
        _, c2 = _spawn_profile_client(
            c2_dir, iso_game_dir, 'VarekExec', 'scoundrel', 'male', addr,
            run / 'c2_client', run / 'profile_c2.json', cluster, procs, log_files, channels,
        )
        msys._wait_clients_ready(cluster, [c1, c2], 'tar_m02aa', timeout=65.0)
        dq_h._pump_measure(cluster, 1.4)

        # ------------------------------------------------------------------
        # 1. Safe Gateway (tar_m02aa): ZERO Beacons & !conquest push rejected
        # ------------------------------------------------------------------
        tar02_near = (tar02_host.state('dumpstate 1000') or {}).get('nearby') or ()
        tar02_beacons = [o for o in tar02_near if 'mmo_beacon_' in str(o.get('tag') or '').lower()]
        c1.cmd('coopsay !conquest push')
        dq_h._pump_measure(cluster, 1.5)
        check(
            'safe_hub_zero_beacon_and_push_rejected',
            tar02_daemon.zone_conquest_beacon is None
            and not tar02_beacons
            and any('not a contestable territory' in e for e in tar02_daemon.events),
            dict(beacons=len(tar02_beacons), events_tail=tar02_daemon.events[-4:]),
        )

        # ------------------------------------------------------------------
        # 2. Immutable Faction HQ (tar_m11aa): ZERO Beacons & immutable reject
        # ------------------------------------------------------------------
        dq_h._pump_measure(cluster, 5.2)
        c1.cmd('coopsay !travel hidden beks')
        eng_mod.wait_for(
            lambda: (cluster.step_all(), 'tar_m11aa' in cluster.shards)[1],
            lambda ok: ok,
            timeout=40,
        )
        msys._wait_clients_ready(cluster, [c1], 'tar_m11aa', timeout=60.0)
        dq_h._pump_measure(cluster, 1.2)
        tar11_daemon = cluster.shards['tar_m11aa']['daemon']
        tar11_host = cluster.shards['tar_m11aa']['host']
        tar11_near = (tar11_host.state('dumpstate 1000') or {}).get('nearby') or ()
        tar11_beacons = [o for o in tar11_near if 'mmo_beacon_' in str(o.get('tag') or '').lower()]

        dq_h._pump_measure(cluster, 5.2)
        c1.cmd('coopsay !conquest push')
        dq_h._pump_measure(cluster, 1.5)
        check(
            'immutable_hq_tar_m11aa_zero_beacon_and_push_rejected',
            tar11_daemon.zone_conquest_beacon is None
            and not tar11_beacons
            and any('immutable sanctuary HQ' in e for e in tar11_daemon.events),
            dict(beacons=len(tar11_beacons), events_tail=tar11_daemon.events[-4:]),
        )

        # ------------------------------------------------------------------
        # 3. Contested Warfront (tar_m03aa): Beacon Replication & Unaligned Gate
        # ------------------------------------------------------------------
        dq_h._pump_measure(cluster, 5.2)
        c1.cmd('coopsay !travel tar_m03aa')
        dq_h._pump_measure(cluster, 1.2)
        c2.cmd('coopsay !travel tar_m03aa')
        eng_mod.wait_for(
            lambda: (cluster.step_all(), 'tar_m03aa' in cluster.shards)[1],
            lambda ok: ok,
            timeout=40,
        )
        msys._wait_clients_ready(cluster, [c1, c2], 'tar_m03aa', timeout=65.0)
        dq_h._pump_measure(cluster, 1.5)

        tar03_daemon = cluster.shards['tar_m03aa']['daemon']
        tar03_host = cluster.shards['tar_m03aa']['host']
        beacon = tar03_daemon.zone_conquest_beacon
        beacon_host_id = int((beacon or {}).get('id') or 0)
        bpos = dq_h._find_host_entity_pos(tar03_host, beacon_host_id) if beacon_host_id else None

        cli1_beacon_id = eng_mod.wait_for(
            lambda: (cluster.step_all(), dq_h._find_client_local_id_for_host(c1, beacon_host_id))[1],
            lambda oid: oid > 0,
            timeout=20,
        ) if beacon_host_id else 0
        cli2_beacon_id = eng_mod.wait_for(
            lambda: (cluster.step_all(), dq_h._find_client_local_id_for_host(c2, beacon_host_id))[1],
            lambda oid: oid > 0,
            timeout=20,
        ) if beacon_host_id else 0
        check(
            'contested_tar_m03aa_beacon_spawned_and_replicated_both_clients',
            beacon is not None and beacon_host_id > 0 and cli1_beacon_id > 0 and cli2_beacon_id > 0 and bpos is not None,
            dict(host_id=beacon_host_id, cli1_id=cli1_beacon_id, cli2_id=cli2_beacon_id, pos=bpos),
        )

        # Move KaelaBek near Control Beacon & open ModMenuScreen while still unaligned
        tar03_daemon._move_guest('KaelaBek', (bpos[0] - 1.5, bpos[1] - 1.0, bpos[2]))
        dq_h._pump_measure(cluster, 1.0)
        sc_un = msys._open_terminal_menu(cluster, c1, cli1_beacon_id)
        dq_h._pump_measure(cluster, 0.5)
        shots['beacon_unaligned'] = dict(file=SHOT_BEACON_UNALIGNED.name, **msys._capture_png(c1, c1_dir, 'conquest_beacon_unaligned', SHOT_BEACON_UNALIGNED))
        c1.cmd('guiclick BTN_GAMEPLAY')  # Row 1 for unaligned rejects capture & opens Faction HQ Leads
        dq_h._pump_measure(cluster, 1.2)
        kaela_un = tar03_daemon._ensure_player('KaelaBek', refresh_from_disk=True)
        sc_after_un = (c1.state('dumpstate') or {}).get('screen')
        dq_h._close_all_screens(cluster, c1)
        check(
            'unaligned_beacon_click_rejected_without_freelancer_owner',
            sc_un == 'in_game_menu'
            and shots['beacon_unaligned']['width'] == 1920
            and kaela_un.get('affiliations', []) == []
            and (tar03_daemon.conquest_mgr.get_territory('tar_m03aa') or {}).get('owner') == ''
            and sc_after_un == 'in_game_menu',
            dict(sc_un=sc_un, sc_after_un=sc_after_un, affiliations=kaela_un.get('affiliations', [])),
        )

        # ------------------------------------------------------------------
        # 4. Aligned Cooldown, Cross-Planet Tug-of-War & Stabilization Lock
        # ------------------------------------------------------------------
        # Align KaelaBek -> hidden_beks (Taris local) and VarekExec -> czerka_corp (Tatooine cross-planet)
        p1_rec = tar03_daemon._ensure_player('KaelaBek', mark_dirty=True)
        p1_rec['affiliations'] = ['hidden_beks']
        p2_rec = tar03_daemon._ensure_player('VarekExec', mark_dirty=True)
        p2_rec['affiliations'] = ['czerka_corp']
        tar03_daemon._dirty_players.update(('KaelaBek', 'VarekExec'))
        tar03_daemon._save_players()

        # Negative distance check via !conquest push when standing > 25m away
        tar03_daemon._move_guest('VarekExec', (bpos[0] + 28.0, bpos[1] + 28.0, bpos[2]))
        dq_h._pump_measure(cluster, 5.2)
        c2.cmd('coopsay !conquest push')
        dq_h._pump_measure(cluster, 1.2)
        dist_blocked = any('move closer' in e.lower() for e in tar03_daemon.events[-6:])
        check('distant_chat_push_blocked', dist_blocked, dict(events_tail=tar03_daemon.events[-4:]))

        # KaelaBek pushes Hidden Beks via live physical Beacon UI, then hits spam cooldown
        tar03_daemon._move_guest('KaelaBek', (bpos[0] - 1.5, bpos[1] - 1.0, bpos[2]))
        dq_h._pump_measure(cluster, 0.8)
        sc_k1 = msys._open_terminal_menu(cluster, c1, cli1_beacon_id)
        c1.cmd('guiclick BTN_GAMEPLAY')
        dq_h._pump_measure(cluster, 1.0)
        dq_h._close_all_screens(cluster, c1)
        snap_k1 = tar03_daemon.conquest_mgr.get_territory('tar_m03aa')

        # Immediate repeat click must hit 20s tactical cooldown (`beacon_cooldown`) without advancing %
        sc_k_spam = msys._open_terminal_menu(cluster, c1, cli1_beacon_id)
        c1.cmd('guiclick BTN_GAMEPLAY')
        dq_h._pump_measure(cluster, 1.0)
        dq_h._close_all_screens(cluster, c1)
        snap_k_spam = tar03_daemon.conquest_mgr.get_territory('tar_m03aa')
        check(
            'aligned_beacon_push_and_cooldown_spam_blocked',
            sc_k1 == 'in_game_menu'
            and sc_k_spam == 'in_game_menu'
            and snap_k1['challenger'] == 'hidden_beks'
            and snap_k1['progress'] == 20.0
            and snap_k_spam['progress'] == 20.0
            and any('recharging' in e.lower() for e in tar03_daemon.events[-6:]),
            dict(prog1=snap_k1['progress'], prog_spam=snap_k_spam['progress'], cd_ev=tar03_daemon.events[-4:]),
        )

        # Real camp mob defeat inside tar_m03aa credits +9.6% (6.0 * 1.6 underdog) war-kill pressure once
        camp_with_mob = next((cp for cp in tar03_daemon.camps if cp.get('mobs')), None)
        mob_war_ok = False
        mob_prog_delta = 0.0
        if camp_with_mob is not None:
            mid = next(iter(camp_with_mob['mobs']))
            mpos = camp_with_mob.get('anchor') or bpos
            tar03_daemon._move_guest('KaelaBek', (float(mpos[0]) - 2.0, float(mpos[1]) - 1.5, float(mpos[2])))
            dq_h._pump_measure(cluster, 0.6)
            before_mob_p = float((tar03_daemon.conquest_mgr.get_territory('tar_m03aa') or {}).get('progress') or 0.0)
            try:
                tar03_daemon._sandbox_op('damage', int(mid), 999999)
            except RuntimeError:
                tar03_daemon._sandbox_op('sethp', int(mid), 0)
            dq_h._pump_measure(cluster, 1.2)
            after_mob_p = float((tar03_daemon.conquest_mgr.get_territory('tar_m03aa') or {}).get('progress') or 0.0)
            mob_prog_delta = round(after_mob_p - before_mob_p, 2)
            mob_war_ok = mob_prog_delta > 0.0
            tar03_daemon._move_guest('KaelaBek', (bpos[0] - 1.5, bpos[1] - 1.0, bpos[2]))
        check('live_camp_kill_war_pressure_attributed', mob_war_ok, dict(mob_prog_delta=mob_prog_delta))

        # VarekExec pushes cross-planet Czerka pressure via live Beacon UI -> overtakes & flips on final live click
        tar03_daemon._move_guest('VarekExec', (bpos[0] + 1.5, bpos[1] - 1.0, bpos[2]))
        dq_h._pump_measure(cluster, 0.8)
        sc_v1 = msys._open_terminal_menu(cluster, c2, cli2_beacon_id)
        c2.cmd('guiclick BTN_GAMEPLAY')  # Push 1 via live client menu (+20.0 czerka_corp)
        dq_h._pump_measure(cluster, 1.0)
        dq_h._close_all_screens(cluster, c2)

        # Advance intermediate skirmish steps cleanly via server conquest_mgr to 88% before final live GUI flip click
        for _ in range(3):
            tar03_daemon.conquest_mgr.apply_beacon_action('tar_m03aa', 'VarekExec', 'czerka_corp', bypass_cooldown=True)
        # Clear VarekExec cooldown so the decisive 100% capture executes through live C++ client -> server click
        with tar03_daemon.conquest_mgr.lock:
            tar03_daemon.conquest_mgr.data['cooldowns'].pop('varekexec:tar_m03aa', None)
            tar03_daemon.conquest_mgr._save_unlocked()

        sc_v_flip = msys._open_terminal_menu(cluster, c2, cli2_beacon_id)
        c2.cmd('guiclick BTN_GAMEPLAY')
        dq_h._pump_measure(cluster, 1.4)
        dq_h._close_all_screens(cluster, c2)
        snap_flipped = tar03_daemon.conquest_mgr.get_territory('tar_m03aa')
        captured_broadcast = any('[TERRITORY CAPTURED!]' in e and 'Czerka' in e for e in tar03_daemon.events)
        check(
            'cross_planet_czerka_flipped_tar_m03aa_via_live_gui',
            sc_v1 == 'in_game_menu'
            and sc_v_flip == 'in_game_menu'
            and snap_flipped['owner'] == 'czerka_corp'
            and bool(snap_flipped['is_locked'])
            and float(snap_flipped['lock_remaining_sec']) > 7000.0
            and captured_broadcast,
            dict(
                owner=snap_flipped['owner'],
                is_locked=snap_flipped['is_locked'],
                lock_rem=snap_flipped['lock_remaining_sec'],
                capture_count=snap_flipped['capture_count'],
            ),
        )

        # Stabilization Lock blocks KaelaBek's immediate counter-attack (after cooldown expiry)
        with tar03_daemon.conquest_mgr.lock:
            tar03_daemon.conquest_mgr.data['cooldowns'].pop('kaelabek:tar_m03aa', None)
            tar03_daemon.conquest_mgr._save_unlocked()
        sc_blk = msys._open_terminal_menu(cluster, c1, cli1_beacon_id)
        c1.cmd('guiclick BTN_GAMEPLAY')
        dq_h._pump_measure(cluster, 1.0)
        dq_h._close_all_screens(cluster, c1)
        snap_after_blk = tar03_daemon.conquest_mgr.get_territory('tar_m03aa')
        check(
            'stabilization_lock_blocks_counter_push',
            sc_blk == 'in_game_menu'
            and snap_after_blk['owner'] == 'czerka_corp'
            and any('[STABILIZED]' in e for e in tar03_daemon.events[-6:]),
            dict(owner=snap_after_blk['owner'], events_tail=tar03_daemon.events[-4:]),
        )

        # ------------------------------------------------------------------
        # 5. Live !warmap ui & Locked Beacon 1080p Renders + Reload Persistence
        # ------------------------------------------------------------------
        dq_h._pump_measure(cluster, 5.2)
        c2.cmd('coopsay !warmap ui')
        eng_mod.wait_for(
            lambda: (cluster.step_all(), (c2.state('dumpstate') or {}).get('screen'))[1],
            lambda sc: sc == 'in_game_menu',
            timeout=15,
        )
        dq_h._pump_measure(cluster, 0.6)
        c2.cmd('guiclick BTN_SOUND')  # Page 2/2 shows tar_m03aa (Czerka) [LOCK]
        dq_h._pump_measure(cluster, 0.6)
        shots['warmap'] = dict(file=SHOT_WARMAP.name, **msys._capture_png(c2, c2_dir, 'conquest_warmap', SHOT_WARMAP))
        c2.cmd('guiclick BTN_GAMEPLAY')  # Inspect Row 1 sector on Page 2
        dq_h._pump_measure(cluster, 0.8)
        dq_h._close_all_screens(cluster, c2)

        sc_locked_menu = msys._open_terminal_menu(cluster, c2, cli2_beacon_id)
        dq_h._pump_measure(cluster, 0.6)
        shots['beacon_locked'] = dict(file=SHOT_BEACON_LOCKED.name, **msys._capture_png(c2, c2_dir, 'conquest_beacon_locked', SHOT_BEACON_LOCKED))
        dq_h._close_all_screens(cluster, c2)

        rcon_out = cluster.execute_rcon('conquest tar_m03aa')
        reloaded = conquest_mod.ConquestManager(cluster_dir, galaxy_mode='k1')
        rel_snap = reloaded.get_territory('tar_m03aa')
        bak_valid = (cluster_dir / 'conquest.json.bak').is_file()
        check(
            'warmap_ui_rcon_and_restart_persistence',
            shots['warmap']['width'] == 1920
            and sc_locked_menu == 'in_game_menu'
            and shots['beacon_locked']['width'] == 1920
            and rcon_out['ok'] and 'Czerka' in rcon_out['output_text']
            and rel_snap['owner'] == 'czerka_corp'
            and bool(rel_snap['is_locked'])
            and bak_valid,
            dict(rcon=rcon_out['output_text'], reloaded_owner=rel_snap['owner'], bak_valid=bak_valid),
        )

        metrics['held_counts'] = reloaded.held_counts()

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
        if cluster is not None:
            try:
                cluster.shutdown()
            except Exception:
                pass
        for p in procs:
            try:
                p.wait(timeout=6)
            except Exception:
                try:
                    p.kill()
                    p.wait(timeout=3)
                except Exception:
                    pass
        for lf in log_files:
            try:
                lf.close()
            except Exception:
                pass

    passed_all = bool(checks) and all(c['passed'] for c in checks)
    sanitized = dict(
        date='2026-12-07',
        suite='CONQUEST-1 Live Multi-Shard Hidden-Engine E2E',
        all_passed=passed_all,
        passed_count=sum(1 for c in checks if c['passed']),
        total_count=len(checks),
        metrics=metrics,
        screenshots={
            k: {**{kk: vv for kk, vv in v.items() if kk != 'path'}, 'file': v.get('file') or f'{k}.png'}
            for k, v in shots.items()
        },
        checks=checks,
    )
    VALIDATION_JSON.write_text(json.dumps(sanitized, indent=2), encoding='utf-8')
    print(f"Summary: {sanitized['passed_count']}/{sanitized['total_count']} passed -> {VALIDATION_JSON.name}", flush=True)
    return 0 if passed_all else 1


if __name__ == '__main__':
    rc = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(rc)
