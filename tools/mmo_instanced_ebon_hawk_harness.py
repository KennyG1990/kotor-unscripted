"""End-to-End 3-Client Live Harness for Instanced Ebon Hawk (Party Leader's Ship vs. Solo Instance).

Proves on a single shared `ebo_m12aa` dedicated shard + 3 live `1920x1080` `engine.exe` clients:
  1. Party #1 (`AriaVanguard` Leader + `KiraSentinel` Member) and Solo (`SoloVex`) start on `manm26aa`.
  2. Individual walk-on boarding: `Aria` boards first (`phase=1`) without pulling `Kira` or `SoloVex`;
     `Kira` walks onto `Aria`'s Ebon Hawk (`phase=1`); `SoloVex` boards their own Solo Ebon Hawk (`phase>=1_000_000`).
  3. Only ONE `ebo_m12aa` dedicated shard runs in `cluster.shards`.
  4. 3D snapshot & roster isolation (`dumpstate 300` + `roster`): Aria & Kira see each other and NOT SoloVex;
     SoloVex sees NEITHER Aria nor Kira.
  5. Physics collision pass-through: SoloVex walks straight through Aria's cockpit corridor coordinates without blocking.
  6. Negative checks: Kira cannot chart Galaxy Map / `!travel` on Aria's ship; SoloVex's course & ship chat do not leak to Aria/Kira.
  7. Simultaneous `1920x1080` screenshots (`mmo-ebon-hawk-party-instance.png` and `mmo-ebon-hawk-solo-instance.png`).
  8. Travel isolation: SoloVex disembarks alone to `tat_m17aa`; Aria charts `danm13` and disembarks with Kira together.
  9. Dynamic mid-ship re-phasing: Aria & Kira re-board `ebo_m12aa`, Kira leaves using the Comlink, and both vanish from each other's 3D world without disconnecting.
"""
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import socket
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

import mmo_systematic_overhaul_harness as mmo_h  # noqa: E402
from kotor_player2 import (  # noqa: E402
    engine as eng_mod,
    sandbox as sandbox_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
from kotor_player2.profile import ProfileStore  # noqa: E402

ARTIFACT_DIR = Path(os.environ.get('KOTOR_ARTIFACT_DIR') or (ROOT / 'local' / 'artifacts'))
SHOT_PARTY = ARTIFACT_DIR / 'mmo-ebon-hawk-party-instance.png'
SHOT_SOLO = ARTIFACT_DIR / 'mmo-ebon-hawk-solo-instance.png'
SCRATCH_REPORT = ARTIFACT_DIR / 'scratch' / 'mmo_instanced_ebon_hawk_report.json'


def _visible_player_names(ch: eng_mod.Channel) -> set[str]:
    ds = ch.state('dumpstate 300') or {}
    out = set()
    for bucket in (ds.get('party') or (), ds.get('nearby') or ()):
        for obj in bucket:
            if isinstance(obj, dict) and obj.get('type') == 'creature' and obj.get('name'):
                out.add(str(obj['name']))
    return out


def _client_pos(ebo_daemon, name: str):
    net = (ebo_daemon.host.state('netstatus') or {}).get('clients') or ()
    ent = ebo_daemon._find_guest_by_name(net, name)
    pos = (ent or {}).get('guest', {}).get('position')
    if isinstance(pos, (list, tuple)) and len(pos) >= 2:
        return [float(v) for v in pos[:3]]
    return None


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-instanced-ebon-hawk'
    cluster_dir = run / 'cluster-state'
    cluster_dir.mkdir(parents=True, exist_ok=True)

    checks = []
    model_attempts = []

    def no_models(*args, **kwargs):
        model_attempts.append(True)
        raise AssertionError('The Ebon Hawk integration check must run offline.')

    def check(name, passed, detail=None):
        ok = bool(passed)
        checks.append(dict(name=name, passed=ok, detail=detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False)[:360]}", flush=True)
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
            server_name='Instanced Ebon Hawk Cluster',
            port=udp_port,
            max_players=16,
            zone_id='manm26aa',
            bot_count=0,
            max_llm_calls_per_hour=0,
            council_enabled=False,
            council_max_llm_calls_per_hour=0,
            xp_multiplier=1.0,
            authoritative_vault=True,
            shard_port_span=12,
            single_port_mux=False,
        ).clean()

        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg,
            ai_router=sbx_srv.SandboxAiRouter(ROOT, cfg, client_factory=no_models),
            seed=2026, loopback_only=True, isolated_runtime=True,
            game_dir=iso_game_dir,
        )
        gw = cluster.boot_gateway()
        gw_daemon = gw['daemon']
        gw_host = gw['host']

        client_defs = [
            dict(name='AriaVanguard', tag='c1', class_name='soldier', gender='female'),
            dict(name='KiraSentinel', tag='c2', class_name='scout', gender='female'),
            dict(name='SoloVex', tag='c3', class_name='scoundrel', gender='male'),
        ]
        for spec in client_defs:
            cdir = run / spec['tag']
            spec['dir'] = cdir
            eng_mod.copy_runtime(eset['join'], cdir)
            _proc, ch = mmo_h._launch_client_with_retry(
                cdir,
                iso_game_dir,
                spec['name'],
                f'127.0.0.1:{udp_port}',
                ['--width', '1920', '--height', '1080'],
                run / f"{spec['tag']}_{spec['name']}",
                cluster,
                procs,
                log_files,
                channels,
            )
            spec['ch'] = ch
            eng_mod.wait_for(ch.state, lambda s: s.get('state') == 'joined', timeout=30)
            if not (ch.state().get('guest') or {}).get('sent'):
                prof = ProfileStore(run / f"profile_{spec['tag']}.json")
                prio = list(prof.snapshot()['build']['skill_priority'])
                prof.configure({
                    'name': spec['name'],
                    'build': {'class_name': spec['class_name'], 'gender': spec['gender'], 'skill_priority': prio},
                })
                eng_mod.create_guest(ch, prof.snapshot())
            eng_mod.wait_for(lambda c=ch: mmo_h._client_ready(c, 'manm26aa'), lambda ok: ok, timeout=50)
            mmo_h._pump_cluster(cluster, 0.7)

        c1, c2, c3 = client_defs[0]['ch'], client_defs[1]['ch'], client_defs[2]['ch']
        mmo_h._pump_cluster(cluster, 1.2)

        # Form Party #1 between AriaVanguard (Leader) & KiraSentinel (Member); SoloVex stays Solo
        net_gw = gw_host.state('netstatus')
        aria_gw = gw_daemon._find_guest_by_name(net_gw.get('clients'), 'AriaVanguard')
        kira_gw = gw_daemon._find_guest_by_name(net_gw.get('clients'), 'KiraSentinel')
        gw_daemon._handle_party_command('AriaVanguard', aria_gw, 'create', net_gw.get('clients'))
        gw_daemon._handle_party_command('AriaVanguard', aria_gw, 'invite KiraSentinel', net_gw.get('clients'))
        gw_daemon._handle_party_command('KiraSentinel', kira_gw, 'accept', net_gw.get('clients'))
        # Grant Force powers/robes to Aria & Kira for distinct cockpit party visuals
        gw_daemon._apply_perk_op('AriaVanguard', [43, 55, 116], [47, 23, 4], 120)
        gw_daemon._apply_perk_op('KiraSentinel', [43, 55, 116], [35, 49, 26], 120)
        gw_daemon._give_item_to_guest('AriaVanguard', 'g_a_jedirobe01')
        gw_daemon._give_item_to_guest('AriaVanguard', 'g_w_lghtsbr01')
        gw_daemon._give_item_to_guest('KiraSentinel', 'g_a_jedirobe01')
        gw_daemon._give_item_to_guest('KiraSentinel', 'g_w_lghtsbr03')
        mmo_h._pump_cluster(cluster, 0.8)
        for cmd_eq in ('coopequip g_a_jedirobe01 1', 'coopequip g_w_lghtsbr01 4'):
            try:
                c1.cmd(cmd_eq)
            except RuntimeError:
                pass
        for cmd_eq in ('coopequip g_a_jedirobe01 1', 'coopequip g_w_lghtsbr03 4'):
            try:
                c2.cmd(cmd_eq)
            except RuntimeError:
                pass
        check('party_formed_and_solo_separate',
              gw_daemon._party_of('AriaVanguard')['id'] == 1
              and gw_daemon._party_of('KiraSentinel')['id'] == 1
              and gw_daemon._party_of('SoloVex') is None,
              dict(aria_party=gw_daemon._party_of('AriaVanguard'), vex_party=gw_daemon._party_of('SoloVex')))

        # 1. Aria clicks Boarding Hatch -> boards ALONE first (Kira & SoloVex remain on manm26aa!)
        board_pos = gw_daemon.terminals['ebon_board']['pos']
        board_cli_c1 = eng_mod.wait_for(lambda: mmo_h._find_client_object(c1, 'mmo_ebon_board'), lambda o: o is not None, timeout=15)
        gw_daemon._move_guest('AriaVanguard', (board_pos[0] - 1.4, board_pos[1] - 1.4, board_pos[2]))
        mmo_h._pump_cluster(cluster, 0.7)
        mmo_h._open_terminal_menu(cluster, c1, int(board_cli_c1['id']))
        c1.cmd('guiclick BTN_GAMEPLAY')
        mmo_h._wait_clients_ready(cluster, [c1], 'ebo_m12aa', timeout=45.0)
        mmo_h._pump_cluster(cluster, 1.0)
        gw_remaining = {
            (c.get('guest') or {}).get('name') or c.get('name')
            for c in ((gw_host.state('netstatus') or {}).get('clients') or ())
        }
        check('aria_boarded_alone_without_yanking_party',
              'ebo_m12aa' in cluster.shards
              and 'KiraSentinel' in gw_remaining
              and 'SoloVex' in gw_remaining
              and 'AriaVanguard' not in gw_remaining,
              dict(gw_remaining=sorted(gw_remaining)))

        # 2. Kira walks aboard Aria's Ebon Hawk via Boarding Hatch; SoloVex boards their Solo Ebon Hawk
        board_cli_c2 = eng_mod.wait_for(lambda: mmo_h._find_client_object(c2, 'mmo_ebon_board'), lambda o: o is not None, timeout=15)
        gw_daemon._move_guest('KiraSentinel', (board_pos[0] + 1.4, board_pos[1] - 1.4, board_pos[2]))
        mmo_h._pump_cluster(cluster, 0.7)
        mmo_h._open_terminal_menu(cluster, c2, int(board_cli_c2['id']))
        c2.cmd('guiclick BTN_GAMEPLAY')
        mmo_h._wait_clients_ready(cluster, [c2], 'ebo_m12aa', timeout=45.0)

        board_cli_c3 = eng_mod.wait_for(lambda: mmo_h._find_client_object(c3, 'mmo_ebon_board'), lambda o: o is not None, timeout=15)
        gw_daemon._move_guest('SoloVex', (board_pos[0], board_pos[1] - 2.0, board_pos[2]))
        mmo_h._pump_cluster(cluster, 0.7)
        mmo_h._open_terminal_menu(cluster, c3, int(board_cli_c3['id']))
        c3.cmd('guiclick BTN_GAMEPLAY')
        mmo_h._wait_clients_ready(cluster, [c3], 'ebo_m12aa', timeout=45.0)
        mmo_h._pump_cluster(cluster, 1.5)

        ebo_shard = cluster.shards['ebo_m12aa']
        ebo_daemon = ebo_shard['daemon']
        ebo_host = ebo_shard['host']
        ebo_phase_st = ebo_daemon._sandbox_op('phase', 'status') or {}
        phase_by_name = {row['name']: int(row['phase_id']) for row in (ebo_phase_st.get('guests') or ())}
        expected_solo_pid = int(sandbox_mod.ebon_hawk_phase_id(party_id=0, player_name='SoloVex'))
        check('single_ebon_hawk_shard_two_isolated_phases',
              [k for k in cluster.shards if k.startswith('ebo')] == ['ebo_m12aa']
              and len(phase_by_name) == 3
              and phase_by_name.get('AriaVanguard') == 1
              and phase_by_name.get('KiraSentinel') == 1
              and phase_by_name.get('SoloVex') == expected_solo_pid,
              dict(shards=list(cluster.shards.keys()), phases=phase_by_name))

        # 3. 3D Dumpstate & Roster (`guestList`) isolation check
        vis_aria = _visible_player_names(c1)
        vis_kira = _visible_player_names(c2)
        vis_vex = _visible_player_names(c3)
        roster_aria = [r.get('name') for r in ((c1.state() or {}).get('guestList') or ())]
        roster_kira = [r.get('name') for r in ((c2.state() or {}).get('guestList') or ())]
        roster_vex = [r.get('name') for r in ((c3.state() or {}).get('guestList') or ())]
        check('3d_snapshot_and_roster_isolated',
              'KiraSentinel' in vis_aria and 'SoloVex' not in vis_aria
              and 'AriaVanguard' in vis_kira and 'SoloVex' not in vis_kira
              and 'AriaVanguard' not in vis_vex and 'KiraSentinel' not in vis_vex
              and 'KiraSentinel' in roster_aria and 'SoloVex' not in roster_aria
              and 'AriaVanguard' in roster_kira and 'SoloVex' not in roster_kira
              and roster_vex == [],
              dict(
                  vis_aria=sorted(vis_aria), vis_kira=sorted(vis_kira), vis_vex=sorted(vis_vex),
                  roster_aria=roster_aria, roster_kira=roster_kira, roster_vex=roster_vex,
              ))

        # 4. Physics collision pass-through across phases along safe_point-verified collinear walkmesh using real client coopmove
        gmap_rec = ebo_daemon.terminals['galaxy_map']
        gmap_pos = gmap_rec['pos']
        ramp_pos = ebo_daemon.terminals['ebon_ramp']['pos']
        candidates_step4 = [
            (
                (ramp_pos[0] - 4.0, ramp_pos[1], ramp_pos[2]),
                (ramp_pos[0] - 2.0, ramp_pos[1], ramp_pos[2]),
                (ramp_pos[0] - 0.3, ramp_pos[1], ramp_pos[2]),
            ),
            (
                (57.5, 51.5, 1.8),
                (59.5, 51.5, 1.8),
                (61.5, 51.5, 1.8),
            ),
            (
                (gmap_pos[0] + 1.5, gmap_pos[1] - 2.2, 1.8),
                (gmap_pos[0] + 1.5, gmap_pos[1] - 0.6, 1.8),
                (gmap_pos[0] + 1.5, gmap_pos[1] + 1.0, 1.8),
            ),
            (
                (49.5, 51.5, 1.8),
                (51.5, 51.5, 1.8),
                (53.5, 51.5, 1.8),
            ),
        ]

        def _snap_walkable(pt):
            res = ebo_daemon._sandbox_op('safe_point', f'{pt[0]:.2f}', f'{pt[1]:.2f}', f'{pt[2]:.2f}', '0.75')
            if not (isinstance(res, dict) and res.get('ok') and res.get('on_walkmesh')):
                return None
            sx, sy, sz = float(res['x']), float(res['y']), float(res['z'])
            if math.hypot(sx - pt[0], sy - pt[1]) > 0.45:
                return None
            return (sx, sy, sz)

        span = None
        for c_start, c_mid, c_goal in candidates_step4:
            s_ok, m_ok, g_ok = _snap_walkable(c_start), _snap_walkable(c_mid), _snap_walkable(c_goal)
            if s_ok and m_ok and g_ok:
                span = (s_ok, m_ok, g_ok)
                break
        assert span is not None, f'No valid collinear walkmesh span found in ebo_m12aa: {candidates_step4}'
        s_pt, m_pt, g_pt = span
        seg_len = max(0.01, math.hypot(g_pt[0] - s_pt[0], g_pt[1] - s_pt[1]))
        u_vec = ((g_pt[0] - s_pt[0]) / seg_len, (g_pt[1] - s_pt[1]) / seg_len)

        ebo_daemon._move_guest('AriaVanguard', m_pt)
        ebo_daemon._move_guest('SoloVex', s_pt)
        mmo_h._pump_cluster(cluster, 0.8)
        aria_p0 = _client_pos(ebo_daemon, 'AriaVanguard')
        vex_p0 = _client_pos(ebo_daemon, 'SoloVex')
        c3.cmd(f'coopmove {g_pt[0]:.2f} {g_pt[1]:.2f} 1')
        along_after = 0.0
        for _ in range(40):
            mmo_h._pump_cluster(cluster, 0.2, step_sleep=0.1)
            vpos = _client_pos(ebo_daemon, 'SoloVex')
            if vpos:
                along_after = (vpos[0] - m_pt[0]) * u_vec[0] + (vpos[1] - m_pt[1]) * u_vec[1]
                if along_after > 0.85:
                    break
        vpos_after = _client_pos(ebo_daemon, 'SoloVex')
        if vpos_after:
            along_after = (vpos_after[0] - m_pt[0]) * u_vec[0] + (vpos_after[1] - m_pt[1]) * u_vec[1]
        check('cross_phase_collision_passthrough',
              vpos_after is not None and along_after > 0.85,
              dict(aria_pos=aria_p0, vex_start=vex_p0, vex_pos_after=vpos_after, goal=g_pt, along_past_aria=round(along_after, 3)))

        # 5. Negative checks: Kira cannot hijack Galaxy Map or !travel; SoloVex's course/chat stays isolated!
        ebo_daemon._move_guest('KiraSentinel', (gmap_pos[0] + 0.5, gmap_pos[1] - 1.5, 1.8))
        mmo_h._pump_cluster(cluster, 0.6)
        gmap_cli_c2 = eng_mod.wait_for(lambda: mmo_h._find_client_object(c2, gmap_rec['tag']), lambda o: o is not None, timeout=15)
        kira_nav_screen = mmo_h._open_terminal_menu(cluster, c2, int(gmap_cli_c2['id']))
        ebo_clients_now = (ebo_host.state('netstatus') or {}).get('clients') or ()
        kira_ebo = ebo_daemon._find_guest_by_name(ebo_clients_now, 'KiraSentinel')
        kira_hijack_ok = ebo_daemon._chart_ebon_hawk_course('KiraSentinel', 'korr_m33aa', ebo_clients_now)
        try:
            c2.cmd('coopsay !travel korr_m33aa')
        except RuntimeError:
            pass
        mmo_h._pump_cluster(cluster, 0.8)
        try:
            c2.cmd('guiclick BTN_BACK')
            c2.cmd('closescreen')
        except RuntimeError:
            pass
        mmo_h._pump_cluster(cluster, 0.4)

        # SoloVex opens Cockpit Galaxy Map & plots Row 1 -> Tatooine (tat_m17aa)
        ebo_daemon._move_guest('SoloVex', (gmap_pos[0] + 0.8, gmap_pos[1] - 1.2, 1.8))
        mmo_h._pump_cluster(cluster, 0.6)
        gmap_cli_c3 = eng_mod.wait_for(lambda: mmo_h._find_client_object(c3, gmap_rec['tag']), lambda o: o is not None, timeout=15)
        mmo_h._open_terminal_menu(cluster, c3, int(gmap_cli_c3['id']))
        c3.cmd('guiclick BTN_FEEDBACK')  # row 1 = Tatooine
        mmo_h._pump_cluster(cluster, 1.0)
        aria_chat_lines = (c1.cmd('coopchat') or {}).get('output') or []
        solo_chat_leaked = any('Tatooine' in str(ln) or 'SoloVex' in str(ln) for ln in aria_chat_lines)
        check('non_leader_blocked_and_solo_course_chat_isolated',
              kira_nav_screen == 'in_game_menu'
              and (not kira_hijack_ok)
              and ebo_daemon._ship_instance_for('SoloVex')['ship_planet'] == 'tat_m17aa'
              and ebo_daemon._ship_instance_for('AriaVanguard')['ship_planet'] == 'manm26aa'
              and (not solo_chat_leaked),
              dict(
                  kira_hijack_ok=kira_hijack_ok,
                  vex_dest=ebo_daemon._ship_instance_for('SoloVex')['ship_planet'],
                  aria_dest=ebo_daemon._ship_instance_for('AriaVanguard')['ship_planet'],
                  solo_chat_leaked=solo_chat_leaked,
              ))

        # 6. Place Aria+Kira (Party) and SoloVex (Solo) inside the open Ebon Hawk Cockpit & capture 1080p HUD+3D PNGs!
        lead_cam = ebo_daemon._safe_point((52.5, 73.2, 1.8), clearance=0.75)
        kira_cam = ebo_daemon._safe_point((51.4, 74.8, 1.8), clearance=0.75)
        ebo_daemon._move_guest('AriaVanguard', lead_cam)
        ebo_daemon._move_guest('KiraSentinel', kira_cam)
        ebo_daemon._move_guest('SoloVex', lead_cam)
        mmo_h._pump_cluster(cluster, 0.8)
        for ch_cam in (c1, c3):
            eng_mod.wait_for(lambda ch=ch_cam: (ch.state('dumpstate') or {}).get('screen') == 'in_game', lambda ok: ok, timeout=10)
            ch_cam.cmd('gfx preset enhanced')
            ch_cam.cmd('gfx vkrt 0')
            ch_cam.cmd('camera third')
        mmo_h._pump_cluster(cluster, 1.8)
        shots['party_cockpit'] = mmo_h._capture_png(c1, client_defs[0]['dir'], 'ebon_hawk_party', SHOT_PARTY)
        shots['solo_cockpit'] = mmo_h._capture_png(c3, client_defs[2]['dir'], 'ebon_hawk_solo', SHOT_SOLO)
        check('shots_party_and_solo_captured',
              shots['party_cockpit']['bytes'] > 25000 and max(shots['party_cockpit']['mean_rgb']) > 12
              and shots['solo_cockpit']['bytes'] > 25000 and max(shots['solo_cockpit']['mean_rgb']) > 12,
              shots)

        # 7. SoloVex uses Boarding Ramp -> lands ALONE on tat_m17aa while Aria & Kira remain on ebo_m12aa
        ebo_daemon._move_guest('SoloVex', (ramp_pos[0] - 1.2, ramp_pos[1] + 1.0, ramp_pos[2]))
        mmo_h._pump_cluster(cluster, 0.7)
        ramp_cli_c3 = eng_mod.wait_for(lambda: mmo_h._find_client_object(c3, 'mmo_ebon_ramp'), lambda o: o is not None, timeout=15)
        mmo_h._open_terminal_menu(cluster, c3, int(ramp_cli_c3['id']))
        c3.cmd('guiclick BTN_GAMEPLAY')
        mmo_h._wait_clients_ready(cluster, [c3], 'tat_m17aa', timeout=45.0)
        mmo_h._pump_cluster(cluster, 1.0)
        ebo_after_vex = {
            (c.get('guest') or {}).get('name') or c.get('name')
            for c in ((ebo_host.state('netstatus') or {}).get('clients') or ())
        }
        check('solo_disembarked_alone_to_tatooine',
              ebo_after_vex == {'AriaVanguard', 'KiraSentinel'}
              and 'tat_m17aa' in cluster.shards,
              dict(ebo_remaining=sorted(ebo_after_vex)))

        # 8. Aria plots Dantooine (danm13, row 2 -> BTN_AUTOPAUSE) & disembarks with Kira together!
        ebo_daemon._move_guest('AriaVanguard', (gmap_pos[0] + 1.0, gmap_pos[1] - 1.0, 1.8))
        mmo_h._pump_cluster(cluster, 0.7)
        gmap_cli_c1 = eng_mod.wait_for(lambda: mmo_h._find_client_object(c1, gmap_rec['tag']), lambda o: o is not None, timeout=15)
        gmap_screen_c1 = mmo_h._open_terminal_menu(cluster, c1, int(gmap_cli_c1['id']))
        assert gmap_screen_c1 == 'in_game_menu', f'Galaxy Map did not open: {gmap_screen_c1}'
        c1.cmd('guiclick BTN_AUTOPAUSE')  # row 2 = Dantooine
        course_deadline = time.monotonic() + 8.0
        while time.monotonic() < course_deadline:
            cluster.step_all()
            if ebo_daemon._ship_instance_for('AriaVanguard', refresh_owner=True)['ship_planet'] == 'danm13':
                break
            time.sleep(0.18)
        aria_course = ebo_daemon._ship_instance_for('AriaVanguard', refresh_owner=True)
        assert aria_course['ship_planet'] == 'danm13', (
            f"Aria course did not update to danm13: {aria_course} events={ebo_daemon.events[-6:]}"
        )
        ebo_daemon._move_guest('AriaVanguard', (ramp_pos[0] - 1.2, ramp_pos[1] + 1.0, ramp_pos[2]))
        mmo_h._pump_cluster(cluster, 0.7)
        ramp_cli_c1 = eng_mod.wait_for(lambda: mmo_h._find_client_object(c1, 'mmo_ebon_ramp'), lambda o: o is not None, timeout=15)
        ramp_screen_c1 = mmo_h._open_terminal_menu(cluster, c1, int(ramp_cli_c1['id']))
        assert ramp_screen_c1 == 'in_game_menu', f'Boarding Ramp did not open: {ramp_screen_c1}'
        c1.cmd('guiclick BTN_GAMEPLAY')
        mmo_h._wait_clients_ready(cluster, [c1, c2], 'danm13', timeout=45.0)
        mmo_h._pump_cluster(cluster, 1.0)
        dan_clients = {
            (c.get('guest') or {}).get('name') or c.get('name')
            for c in ((cluster.shards['danm13']['host'].state('netstatus') or {}).get('clients') or ())
        }
        tat_clients = {
            (c.get('guest') or {}).get('name') or c.get('name')
            for c in ((cluster.shards['tat_m17aa']['host'].state('netstatus') or {}).get('clients') or ())
        }
        check('party_disembarked_together_to_dantooine_solo_untouched',
              {'AriaVanguard', 'KiraSentinel'}.issubset(dan_clients)
              and 'SoloVex' in tat_clients,
              dict(danm13=sorted(dan_clients), tat_m17aa=sorted(tat_clients)))

        # 9. Dynamic mid-ship re-phasing: Aria & Kira re-board ebo_m12aa, then Kira leaves from the Comlink.
        dan_daemon = cluster.shards['danm13']['daemon']
        dan_net = (cluster.shards['danm13']['host'].state('netstatus') or {}).get('clients') or ()
        for pname in ('AriaVanguard', 'KiraSentinel'):
            pe = dan_daemon._find_guest_by_name(dan_net, pname)
            if pe is not None:
                dan_daemon._travel_to_zone(pname, 'ebo_m12aa', guest_entry=pe)
        mmo_h._wait_clients_ready(cluster, [c1, c2], 'ebo_m12aa', timeout=45.0)
        mmo_h._pump_cluster(cluster, 1.2)
        ebo_daemon2 = cluster.shards['ebo_m12aa']['daemon']
        ebo_host2 = cluster.shards['ebo_m12aa']['host']
        c2.cmd('coopsay !party leave')
        mmo_h._pump_cluster(cluster, 1.8)
        before_leave = ebo_daemon2._party_of('KiraSentinel')
        check('retired_party_chat_does_not_change_membership',
              before_leave is not None and before_leave['leader'] == 'AriaVanguard'
              and any('!party leave' in str(line) for line in ebo_daemon2.seen_chat_events_window
                      + ebo_daemon2.seen_chat_window))
        vault_pos = ebo_daemon2.terminals['ship_vault']['pos']
        ebo_daemon2._move_guest('KiraSentinel', (vault_pos[0] - 1.0, vault_pos[1] + 1.0, vault_pos[2]))
        mmo_h._pump_cluster(cluster, 0.8)
        vault = eng_mod.wait_for(lambda: mmo_h._find_client_object(c2, 'mmo_ship_vault'),
                                 lambda obj: obj is not None, timeout=15)
        screen = mmo_h._open_terminal_menu(cluster, c2, int(vault['id']))
        assert screen == 'in_game_menu', f'Ship vault did not open: {screen}'
        # Vault -> Comlink -> Party, Jobs & Factions -> View Strike Party.
        for button in ('BTN_SOUND', 'BTN_SOUND', 'BTN_GAMEPLAY'):
            prev = ebo_daemon2.menus_opened
            c2.cmd(f'guiclick {button}')
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                mmo_h._pump_cluster(cluster, 0.25)
                if ebo_daemon2.menus_opened > prev and c2.state('dumpstate').get('screen') == 'in_game_menu':
                    break
            else:
                raise AssertionError(f'Comlink did not advance after {button}')
        shots['leave_party'] = mmo_h._capture_png(c2, client_defs[1]['dir'], 'leave_party',
                                                   ARTIFACT_DIR / 'mmo-leave-party.png')
        c2.cmd('guiclick BTN_FEEDBACK')
        mmo_h._pump_cluster(cluster, 1.8)
        check('comlink_removed_only_the_departing_guest',
              ebo_daemon2._party_of('KiraSentinel') is None
              and (ebo_daemon2._party_of('AriaVanguard') or {}).get('members') == ['AriaVanguard'])
        phase2 = {
            row['name']: int(row['phase_id'])
            for row in ((ebo_daemon2._sandbox_op('phase', 'status') or {}).get('guests') or ())
        }
        vis_aria2 = _visible_player_names(c1)
        vis_kira2 = _visible_player_names(c2)
        check('dynamic_midship_party_leave_rephases_live',
              phase2.get('AriaVanguard') == 1
              and phase2.get('KiraSentinel') == int(sandbox_mod.ebon_hawk_phase_id(party_id=0, player_name='KiraSentinel'))
              and 'KiraSentinel' not in vis_aria2
              and 'AriaVanguard' not in vis_kira2
              and len((ebo_host2.state('netstatus') or {}).get('clients') or ()) >= 2,
              dict(
                  phases=phase2,
                  vis_aria2=sorted(vis_aria2),
                  vis_kira2=sorted(vis_kira2),
              ))

        check('no_model_requests', not model_attempts)
        passed_all = all(c['passed'] for c in checks)
        SCRATCH_REPORT.parent.mkdir(parents=True, exist_ok=True)
        SCRATCH_REPORT.write_text(json.dumps(dict(passed=passed_all, checks=checks, shots=shots), indent=2), encoding='utf-8')
        print(f"ALL_PASSED={passed_all} ({sum(1 for c in checks if c['passed'])}/{len(checks)})", flush=True)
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
