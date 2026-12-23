"""Live Multi-Shard Hidden-Engine E2E Verification Harness (`DIEGETIC-1` + `CONQUEST-2` + `CONQUEST-3` + `FACTION-3`).

Verifies with zero player `!command` cheats against isolated headless `engine.exe` shards and two 1920x1080 clients:
  1. `DIEGETIC-1` strict production default (`allow_player_chat_commands=False`): player `!travel`, `!settime`,
     `!warmap ui`, and `!shop` fail closed with diegetic redirects / admin-only gates and zero mutation.
  2. Physical Ebon Hawk loop: click `mmo_ebon_board` -> board `ebo_m12aa` -> click `galaxymap` -> navigate Page 3 ->
     Row 4 `Galactic War Map (>Conquest)` -> render 1080p PNG (`diegetic-ebon-hawk-warmap.png`) -> click `mmo_ebon_ramp`
     to disembark back to Taris without touching chat commands.
  3. 3-tier non-gimmicky zone capturability: physically transit to Strategic Warfront `tar_m03aa` via `ebon_board`
     Row 3, and verify Untamed Wilds `tar_m05aa` spawns ZERO Control Beacons (`untamed_wilds`).
  4. C++ `CONQUEST-3` 12-faction `PvpOrder` + 15s Zone-Entry Grace + `Beacon Contestant` state verified via live
     `coopsandbox pvp status`.
  5. `CONQUEST-2` live occupying Garrison Patrols (`npc_order=czerka_corp`) + clickable `field_quartermaster`
     (`n_czerkaoff`) replicated to clients, Owner `-15%` discount purchase + 1080p PNG (`conquest-field-qm-owner.png`),
     and Rival refusal + 1080p PNG (`conquest-field-qm-rival.png`).
  6. `FACTION-3` Stage-4 Officer Field Rally Warrant (`+20%` capture speed, `conquest-beacon-officer-warrant.png`)
     followed by Probation censure lockout (`censure_probation`).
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
    factions as factions_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
import mmo_dynamic_quests_e2e_harness as dq_h  # noqa: E402
import mmo_systematic_overhaul_harness as msys  # noqa: E402
from hidden_clients import _spawn_profile_client  # noqa: E402

ARTIFACT_DIR = Path(os.environ.get('KOTOR_ARTIFACT_DIR') or (ROOT / 'local' / 'artifacts'))
VALIDATION_JSON = ROOT / 'validation' / '2026-12-07-conquest-2-3-faction-3-diegetic-e2e.json'
SHOT_WARMAP = ARTIFACT_DIR / 'diegetic-ebon-hawk-warmap.png'
SHOT_QM_OWNER = ARTIFACT_DIR / 'conquest-field-qm-owner.png'
SHOT_QM_RIVAL = ARTIFACT_DIR / 'conquest-field-qm-rival.png'
SHOT_BEACON_WARRANT = ARTIFACT_DIR / 'conquest-beacon-officer-warrant.png'


def _pvp_status(host: eng_mod.Channel) -> list[dict]:
    res = host.cmd('coopsandbox pvp status')
    lines = (res or {}).get('output') or []
    if not lines:
        return []
    try:
        parsed = json.loads(lines[-1])
        return list(parsed.get('guests') or ())
    except (ValueError, TypeError):
        return []


def main() -> int:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    VALIDATION_JSON.parent.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-mmo-conquest-full-e2e'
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
            server_name='MMO Conquest Full E2E Cluster',
            port=udp_port,
            max_players=8,
            zone_id='tar_m02aa',
            bot_count=0,
            xp_multiplier=1.0,
            jedi_unlock_level=8,
            admin_players=[],
            idle_shard_ttl_sec=240,
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg, seed=91, loopback_only=True, isolated_runtime=True,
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
            c1_dir, iso_game_dir, 'CzOfficer', 'soldier', 'male', addr,
            run / 'c1_client', run / 'profile_c1.json', cluster, procs, log_files, channels,
        )
        _, c2 = _spawn_profile_client(
            c2_dir, iso_game_dir, 'WookChall', 'scoundrel', 'female', addr,
            run / 'c2_client', run / 'profile_c2.json', cluster, procs, log_files, channels,
        )
        msys._wait_clients_ready(cluster, [c1, c2], 'tar_m02aa', timeout=65.0)
        dq_h._pump_measure(cluster, 1.4)

        # ------------------------------------------------------------------
        # 1. DIEGETIC-1: Strict Zero Player !command Magic Rejection
        # ------------------------------------------------------------------
        init_hour = float(tar02_daemon.world_hour)
        for bad_cmd in ('!travel ebo_m12aa', '!settime 22', '!warmap ui', '!shop'):
            c1.cmd(f'coopsay {bad_cmd}')
            dq_h._pump_measure(cluster, 0.35)
        dq_h._pump_measure(cluster, 1.0)
        sc_after_cmds = (c1.state('dumpstate') or {}).get('screen')
        check(
            'diegetic_player_commands_blocked_by_default',
            ('ebo_m12aa' not in cluster.shards)
            and abs(float(tar02_daemon.world_hour) - init_hour) < 0.2
            and sc_after_cmds == 'in_game'
            and any('Ebon Hawk' in ev for ev in tar02_daemon.events)
            and any('Admins / RCON' in ev for ev in tar02_daemon.events),
            dict(hour=tar02_daemon.world_hour, screen=sc_after_cmds, shards=sorted(cluster.shards)),
        )

        # ------------------------------------------------------------------
        # 2. Physical Ebon Hawk Board -> Galaxy Map War Map UI -> Disembark
        # ------------------------------------------------------------------
        eb_pos = tar02_daemon.terminals['ebon_board']['pos']
        tar02_daemon._move_guest('CzOfficer', (eb_pos[0] - 1.2, eb_pos[1] - 1.2, eb_pos[2]))
        dq_h._pump_measure(cluster, 0.7)
        eb_obj = eng_mod.wait_for(lambda: msys._find_client_object(c1, 'mmo_ebon_board'), lambda o: o is not None, timeout=15)
        msys._open_terminal_menu(cluster, c1, int(eb_obj['id']))
        c1.cmd('guiclick BTN_GAMEPLAY')
        msys._wait_clients_ready(cluster, [c1], 'ebo_m12aa', timeout=50.0)
        dq_h._pump_measure(cluster, 1.2)

        ebo_daemon = cluster.shards['ebo_m12aa']['daemon']
        gmap_pos = ebo_daemon.terminals['galaxy_map']['pos']
        ebo_daemon._move_guest('CzOfficer', (gmap_pos[0] + 1.0, gmap_pos[1] - 1.0, 1.8))
        dq_h._pump_measure(cluster, 0.8)
        gmap_obj = eng_mod.wait_for(
            lambda: msys._find_client_object(c1, ebo_daemon.terminals['galaxy_map']['tag']),
            lambda o: o is not None,
            timeout=15,
        )
        sc_gmap = msys._open_terminal_menu(cluster, c1, int(gmap_obj['id']))
        c1.cmd('guiclick BTN_SOUND')  # Page 2
        dq_h._pump_measure(cluster, 0.5)
        c1.cmd('guiclick BTN_SOUND')  # Page 3 (K1)
        dq_h._pump_measure(cluster, 0.5)
        c1.cmd('guiclick BTN_GRAPHICS')  # Row 4: Galactic War Map (>Conquest)
        dq_h._pump_measure(cluster, 0.7)
        sc_warmap = (c1.state('dumpstate') or {}).get('screen')
        shots['ebon_hawk_warmap'] = dict(file=SHOT_WARMAP.name, **msys._capture_png(c1, c1_dir, 'diegetic_ebon_hawk_warmap', SHOT_WARMAP))
        dq_h._close_all_screens(cluster, c1)

        ramp_pos = ebo_daemon.terminals['ebon_ramp']['pos']
        ebo_daemon._move_guest('CzOfficer', (ramp_pos[0] - 1.2, ramp_pos[1] + 1.0, ramp_pos[2]))
        dq_h._pump_measure(cluster, 0.7)
        ramp_obj = eng_mod.wait_for(lambda: msys._find_client_object(c1, 'mmo_ebon_ramp'), lambda o: o is not None, timeout=15)
        msys._open_terminal_menu(cluster, c1, int(ramp_obj['id']))
        c1.cmd('guiclick BTN_GAMEPLAY')
        msys._wait_clients_ready(cluster, [c1], 'tar_m02aa', timeout=50.0)
        dq_h._pump_measure(cluster, 1.0)
        check(
            'physical_ebon_hawk_warmap_and_roundtrip',
            sc_gmap == 'in_game_menu'
            and sc_warmap == 'in_game_menu'
            and shots['ebon_hawk_warmap']['width'] == 1920,
            dict(sc_gmap=sc_gmap, sc_warmap=sc_warmap, shot=shots['ebon_hawk_warmap']),
        )

        # ------------------------------------------------------------------
        # 3. Physical Local Transit -> tar_m03aa + tar_m05aa Untamed Wilds
        # ------------------------------------------------------------------
        # Wait past transfer cooldown then grant credits + Officer faction standing cleanly via server state
        dq_h._pump_measure(cluster, 4.5)
        tar02_daemon = cluster.shards['tar_m02aa']['daemon']
        for pname_s, fid_s, rep_s in (('CzOfficer', 'czerka_corp', 550), ('WookChall', 'wookiee_resistance', 150)):
            pr_s = tar02_daemon._ensure_player(pname_s, refresh_from_disk=True, mark_dirty=True)
            pr_s['affiliations'] = [fid_s]
            pr_s['reputation'] = {fid_s: rep_s}
            pr_s['active_conquest_faction'] = fid_s
            tar02_daemon._dirty_players.add(pname_s)
        tar02_daemon._save_players()

        # Grant starting credits on Taris hub for Quartermaster purchase check later
        g1_entry = tar02_daemon._find_guest_by_name((tar02_host.state('netstatus') or {}).get('clients'), 'CzOfficer')
        if g1_entry:
            tar02_daemon._grant_xp_and_credits(g1_entry, 0, 2000)
        dq_h._pump_measure(cluster, 1.0)

        eb_pos2 = tar02_daemon.terminals['ebon_board']['pos']
        tar02_daemon._move_guest('CzOfficer', (eb_pos2[0] - 1.2, eb_pos2[1] - 1.2, eb_pos2[2]))
        dq_h._pump_measure(cluster, 0.7)
        eb_obj2 = eng_mod.wait_for(lambda: msys._find_client_object(c1, 'mmo_ebon_board'), lambda o: o is not None, timeout=15)
        msys._open_terminal_menu(cluster, c1, int(eb_obj2['id']))
        c1.cmd('guiclick BTN_AUTOPAUSE')  # Row 3 -> tar_m03aa (Lower City Streets)
        msys._wait_clients_ready(cluster, [c1], 'tar_m03aa', timeout=50.0)

        tar02_daemon._move_guest('WookChall', (eb_pos2[0] + 1.2, eb_pos2[1] - 1.2, eb_pos2[2]))
        dq_h._pump_measure(cluster, 0.7)
        eb_obj2_w = eng_mod.wait_for(lambda: msys._find_client_object(c2, 'mmo_ebon_board'), lambda o: o is not None, timeout=15)
        msys._open_terminal_menu(cluster, c2, int(eb_obj2_w['id']))
        c2.cmd('guiclick BTN_AUTOPAUSE')
        msys._wait_clients_ready(cluster, [c2], 'tar_m03aa', timeout=50.0)
        dq_h._pump_measure(cluster, 1.5)

        # ------------------------------------------------------------------
        # 4. C++ CONQUEST-3 12-Faction PvpOrder, 15s Entry Grace & Contestant
        # ------------------------------------------------------------------
        # Query immediately after arriving on tar_m03aa (before booting cold tar_m05aa shard)
        # so WookChall is still well within the 15s zone-entry grace window.
        tar03_daemon = cluster.shards['tar_m03aa']['daemon']
        tar03_host = cluster.shards['tar_m03aa']['host']
        pvp_pre = _pvp_status(tar03_host)
        by_name_pre = {str(r.get('name')): r for r in pvp_pre}
        beacon = tar03_daemon.zone_conquest_beacon
        beacon_hid = int((beacon or {}).get('id') or 0)
        bpos = dq_h._find_host_entity_pos(tar03_host, beacon_hid) if beacon_hid else None
        cli1_beacon_id = eng_mod.wait_for(
            lambda: (cluster.step_all(), dq_h._find_client_local_id_for_host(c1, beacon_hid))[1],
            lambda oid: oid > 0,
            timeout=20,
        )

        tar03_daemon._move_guest('CzOfficer', (bpos[0] - 1.5, bpos[1] - 1.0, bpos[2]))
        dq_h._pump_measure(cluster, 0.8)
        msys._open_terminal_menu(cluster, c1, cli1_beacon_id)
        c1.cmd('guiclick BTN_GAMEPLAY')  # Push beacon -> sets Beacon Contestant & clears source grace
        dq_h._pump_measure(cluster, 1.0)
        dq_h._close_all_screens(cluster, c1)

        pvp_post = _pvp_status(tar03_host)
        by_name_post = {str(r.get('name')): r for r in pvp_post}
        check(
            'cpp_12_faction_order_grace_and_contestant_synced',
            (by_name_pre.get('CzOfficer') or {}).get('order') == 'czerka_corp'
            and (by_name_pre.get('WookChall') or {}).get('order') == 'wookiee_resistance'
            and bool((by_name_pre.get('WookChall') or {}).get('grace'))
            and not bool((by_name_pre.get('CzOfficer') or {}).get('sanctuary'))
            and bool((by_name_post.get('CzOfficer') or {}).get('contestant')),
            dict(pre=by_name_pre, post=by_name_post),
        )

        tar05_shard = cluster.ensure_shard('tar_m05aa')
        tar05_daemon = tar05_shard['daemon']
        tar05_near = (tar05_shard['host'].state('dumpstate 1000') or {}).get('nearby') or ()
        tar05_beacons = [o for o in tar05_near if 'mmo_beacon_' in str(o.get('tag') or '').lower()]
        check(
            'tar_m05aa_untamed_wilds_zero_beacons_and_local_transit_arrived',
            tar05_daemon.zone_conquest_beacon is None and not tar05_beacons and ('tar_m03aa' in cluster.shards),
            dict(tar05_beacons=len(tar05_beacons), shards=sorted(cluster.shards)),
        )

        # ------------------------------------------------------------------
        # 5. CONQUEST-2 Live Garrison Patrols + Field Quartermaster UI
        # ------------------------------------------------------------------
        for _ in range(3):
            tar03_daemon.conquest_mgr.apply_beacon_action('tar_m03aa', 'CzOfficer', 'czerka_corp', bypass_cooldown=True)
        with tar03_daemon.conquest_mgr.lock:
            tar03_daemon.conquest_mgr.data['cooldowns'].pop('czofficer:tar_m03aa', None)
            tar03_daemon.conquest_mgr._save_unlocked()

        msys._open_terminal_menu(cluster, c1, cli1_beacon_id)
        c1.cmd('guiclick BTN_GAMEPLAY')  # Decisive 100% live flip!
        dq_h._pump_measure(cluster, 1.5)
        dq_h._close_all_screens(cluster, c1)

        gar = getattr(tar03_daemon, 'zone_garrison', None) or {}
        qm_rec = gar.get('quartermaster') or {}
        qm_hid = int(qm_rec.get('id') or 0)
        pat_ids = [int(x) for x in (gar.get('patrol_ids') or ())]
        near3 = {int(o['id']): o for o in ((tar03_host.state('dumpstate 1000') or {}).get('nearby') or ()) if isinstance(o, dict) and o.get('id')}
        cli1_qm_id = eng_mod.wait_for(
            lambda: (cluster.step_all(), dq_h._find_client_local_id_for_host(c1, qm_hid))[1],
            lambda oid: oid > 0,
            timeout=20,
        ) if qm_hid else 0
        cli2_qm_id = eng_mod.wait_for(
            lambda: (cluster.step_all(), dq_h._find_client_local_id_for_host(c2, qm_hid))[1],
            lambda oid: oid > 0,
            timeout=20,
        ) if qm_hid else 0
        check(
            'conquest2_garrison_patrols_and_qm_spawned_and_replicated',
            gar.get('owner') == 'czerka_corp'
            and len(pat_ids) == 2
            and all(pid in near3 and not near3[pid].get('dead') for pid in pat_ids)
            and qm_hid in near3
            and cli1_qm_id > 0
            and cli2_qm_id > 0,
            dict(gar=gar, cli1_qm_id=cli1_qm_id, cli2_qm_id=cli2_qm_id),
        )

        # Owner click on Field Quartermaster -> -15% discount menu + real item purchase
        qpos = qm_rec.get('pos') or bpos
        tar03_daemon._move_guest('CzOfficer', (float(qpos[0]) - 1.3, float(qpos[1]) - 1.0, float(qpos[2])))
        dq_h._pump_measure(cluster, 0.8)
        sc_qm_own = msys._open_terminal_menu(cluster, c1, cli1_qm_id)
        dq_h._pump_measure(cluster, 0.5)
        shots['qm_owner'] = dict(file=SHOT_QM_OWNER.name, **msys._capture_png(c1, c1_dir, 'conquest_field_qm_owner', SHOT_QM_OWNER))
        inv_before = tar03_daemon._sandbox_op('inventory', 'CzOfficer')
        cr_before = int(inv_before.get('credits') or 0)
        c1.cmd('guiclick BTN_GAMEPLAY')  # Buy first Tier-1 supply item at -15% owner discount
        dq_h._pump_measure(cluster, 1.0)
        dq_h._close_all_screens(cluster, c1)
        inv_after = tar03_daemon._sandbox_op('inventory', 'CzOfficer')
        cr_after = int(inv_after.get('credits') or 0)

        # Rival (Wookiee Resistance) click on Field Quartermaster -> SUPPLY REFUSED screen
        tar03_daemon._move_guest('WookChall', (float(qpos[0]) + 1.3, float(qpos[1]) - 1.0, float(qpos[2])))
        dq_h._pump_measure(cluster, 0.8)
        sc_qm_riv = msys._open_terminal_menu(cluster, c2, cli2_qm_id)
        dq_h._pump_measure(cluster, 0.5)
        shots['qm_rival'] = dict(file=SHOT_QM_RIVAL.name, **msys._capture_png(c2, c2_dir, 'conquest_field_qm_rival', SHOT_QM_RIVAL))
        dq_h._close_all_screens(cluster, c2)
        check(
            'field_qm_owner_discount_purchase_and_rival_refusal',
            sc_qm_own == 'in_game_menu'
            and shots['qm_owner']['width'] == 1920
            and cr_after < cr_before
            and any('-15% Discount' in e for e in tar03_daemon.events)
            and sc_qm_riv == 'in_game_menu'
            and shots['qm_rival']['width'] == 1920
            and any('refuses service to rival' in e for e in tar03_daemon.events),
            dict(cr_before=cr_before, cr_after=cr_after),
        )

        # ------------------------------------------------------------------
        # 6. FACTION-3 Officer Rally Warrant UI & Probation Lockout
        # ------------------------------------------------------------------
        tar03_daemon._move_guest('CzOfficer', (bpos[0] - 1.5, bpos[1] - 1.0, bpos[2]))
        dq_h._pump_measure(cluster, 0.8)
        sc_war = msys._open_terminal_menu(cluster, c1, cli1_beacon_id)
        dq_h._pump_measure(cluster, 0.5)
        shots['beacon_warrant'] = dict(file=SHOT_BEACON_WARRANT.name, **msys._capture_png(c1, c1_dir, 'conquest_beacon_officer_warrant', SHOT_BEACON_WARRANT))
        c1.cmd('guiclick BTN_GRAPHICS')  # Row 4: Issue Officer Rally Warrant (+20%)
        dq_h._pump_measure(cluster, 1.0)
        dq_h._close_all_screens(cluster, c1)
        snap_war = tar03_daemon.conquest_mgr.get_territory('tar_m03aa') or {}

        pr_prob = tar03_daemon._ensure_player('CzOfficer', refresh_from_disk=True, mark_dirty=True)
        factions_mod.record_censure_strike(pr_prob, 'czerka_corp', 'allied_ff_1')
        factions_mod.record_censure_strike(pr_prob, 'czerka_corp', 'allied_ff_2')
        tar03_daemon._dirty_players.add('CzOfficer')
        tar03_daemon._save_players()
        g_cz = tar03_daemon._find_guest_by_name((tar03_host.state('netstatus') or {}).get('clients'), 'CzOfficer')
        blk_w = conquest_mod.apply_daemon_rally_warrant(tar03_daemon, int(g_cz['id']), 'CzOfficer', g_cz)
        blk_b = conquest_mod.apply_daemon_beacon_push(tar03_daemon, int(g_cz['id']), 'CzOfficer', g_cz)
        check(
            'officer_rally_warrant_and_probation_lockout',
            sc_war == 'in_game_menu'
            and shots['beacon_warrant']['width'] == 1920
            and bool(snap_war.get('rally_active'))
            and snap_war.get('rally_faction') == 'czerka_corp'
            and not blk_w.get('ok') and blk_w.get('reason') == 'censure_probation'
            and not blk_b.get('ok') and blk_b.get('reason') == 'censure_probation',
            dict(rally_active=snap_war.get('rally_active'), blk_w=blk_w.get('reason'), blk_b=blk_b.get('reason')),
        )
        metrics['held_counts'] = tar03_daemon.conquest_mgr.held_counts()

    finally:
        for ch in channels:
            for cmd_s, fn in (('quit', lambda c=ch: c.cmd('quit')), ('close', lambda c=ch: c.close())):
                try:
                    fn()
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
        suite='DIEGETIC-1 + CONQUEST-2 + CONQUEST-3 + FACTION-3 Live Multi-Shard E2E',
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
