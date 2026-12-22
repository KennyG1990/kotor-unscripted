"""End-to-end verification harness for Playtest #623 (Landing Zones, Door Transfers, Sync & Telemetry).

Drives isolated Combined/K1 Dedicated Shards + 2 simultaneous headless OpenGL clients
(`visible=False`, ephemeral UDP/TCP ports != 27015, `REONE_COOP_LOOPBACK=1`) against a
junction-isolated K1 install and verifies:
  1. `LOAD-1` client startup telemetry emits granular stages (`init/shaders`, `mount_k1`
     indexing + menus, `net_connect`, `ready`) with zero fatal errors and no movie trap.
  2. Both clients (`ManaanOne`, `ManaanTwo`) land on Manaan Docking Bay (`manm26ad`) with
     zero ambient cutscene Sith ambushers (`g_darkjedi01`, `g_sithtroop02`, `g_sithtroop06`)
     and `Sanctuary Med-Station` (`kolto_tank`) clear of doors/triggers (`>= 2.8m`).
  3. 2-client movement (`coopmove`) replicates across clients with `>= 0.8m` displacement,
     `<= 0.6m` drift, active replicated animation, and healthy `perf window` frame pacing.
  4. Clicking/walking through Ahto West corridor door `man26aa_door05` (`manm26aa` ->
     `manm26ac`) transfers `ManaanOne` cleanly into `manm26ac` (`Ahto West Central`)
     without bouncing back to `manm26aa` or hitting `"Sector '...' is sealed"`.
  5. Non-black OpenGL FBO PNG captures + sanitized JSON report + `0` orphan `engine.exe`.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

import mmo_systematic_overhaul_harness as mmo_h  # noqa: E402
from kotor_player2 import (  # noqa: E402
    engine as eng_mod,
    games as games_mod,
    load_telemetry as tel_mod,
    sandbox as sbx_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
from kotor_player2.profile import ProfileStore  # noqa: E402
from sandbox_client import build_client_args  # noqa: E402


_SITH_AMBUSH_TAGS = {'g_darkjedi01', 'g_sithtroop02', 'g_sithtroop06'}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def _find_game_dir() -> Path:
    candidates = []
    env_dir = os.environ.get('KOTOR_GAME_DIR', '').strip()
    if env_dir:
        candidates.append(Path(env_dir))
    candidates.extend([
        ROOT / 'test-install',
        ROOT.parent / 'kotor-coop' / 'test-install',
    ])
    for cand in candidates:
        if (cand / 'chitin.key').is_file():
            return cand
    raise RuntimeError('Unable to locate isolated KotOR I data directory containing chitin.key.')


def _pick_free_udp_span(span: int = 12, exclude: set[int] | None = None) -> int:
    bad = set(exclude or ()) | set(range(27000, 27046))
    for _ in range(120):
        base = eng_mod.available_port(socket.SOCK_DGRAM)
        if any((base + k) in bad for k in range(span)):
            continue
        socks = []
        ok = True
        try:
            for k in range(span):
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                try:
                    s.bind(('127.0.0.1', base + k))
                    socks.append(s)
                except OSError:
                    ok = False
                    break
        finally:
            for s in socks:
                s.close()
        if ok:
            return base
    raise RuntimeError(f'Unable to reserve a free {span}-port UDP span outside 27000..27045.')


def _count_engine_processes() -> int:
    if os.name == 'nt':
        res = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq engine.exe', '/NH'], capture_output=True, text=True, check=False)
        return sum(1 for ln in res.stdout.splitlines() if 'engine.exe' in ln.lower())
    res = subprocess.run(['pgrep', '-x', 'engine'], capture_output=True, text=True, check=False)
    return len([ln for ln in res.stdout.splitlines() if ln.strip()])


def _client_ready(ch: eng_mod.Channel, want_mod: str) -> tuple[bool, dict, dict]:
    try:
        st = ch.state() or {}
        ds = ch.state('dumpstate') or {}
    except RuntimeError:
        return False, {}, {}
    mod = str(ds.get('module') or '').strip().lower()
    slot = st.get('slot') or {}
    ok = bool(
        mod == want_mod.lower()
        and st.get('state') == 'joined'
        and st.get('loaded')
        and (st.get('sheet') or {}).get('valid')
        and slot.get('status') == 'guest'
        and int(slot.get('id') or 0) > 0
        and ds.get('screen') == 'in_game'
        and int(ds.get('tick') or 0) >= 3
        and ds.get('paused') is False
        and not ds.get('movie')
        and ds.get('conversation') is None
    )
    return ok, st, ds


def _dismiss_arrival_menu(ch: eng_mod.Channel) -> None:
    try:
        ch.cmd('guiclick BTN_BACK')
        return
    except RuntimeError:
        pass
    try:
        ch.cmd('closescreen')
    except RuntimeError:
        pass


def _wait_clients_ready(
    cluster,
    targets: list[tuple[str, eng_mod.Channel, str]],
    timeout: float,
    gw_host: eng_mod.Channel | None = None,
) -> dict[str, tuple[dict, dict]]:
    deadline = time.monotonic() + float(timeout)
    last_dismiss: dict[str, float] = {}
    last_states: dict[str, tuple[dict, dict]] = {}
    while time.monotonic() < deadline:
        cluster.step_all()
        now_m = time.monotonic()
        all_ok = True
        for label, ch, want_mod in targets:
            ok, st, ds = _client_ready(ch, want_mod)
            last_states[label] = (st, ds)
            if not ok:
                all_ok = False
                mod_now = str(ds.get('module') or '').strip().lower()
                if (
                    mod_now == want_mod.lower()
                    and st.get('state') == 'joined'
                    and st.get('loaded')
                    and ds.get('screen') == 'in_game_menu'
                    and (now_m - last_dismiss.get(label, 0.0)) >= 1.0
                ):
                    last_dismiss[label] = now_m
                    _dismiss_arrival_menu(ch)
        if all_ok:
            return last_states
        time.sleep(0.20)

    diag_clients = {}
    for label, _ch, want_mod in targets:
        st, ds = last_states.get(label, ({}, {}))
        diag_clients[label] = dict(
            want_mod=want_mod,
            st={k: st.get(k) for k in ('state', 'loaded', 'slot', 'guest', 'sheet')},
            ds={k: ds.get(k) for k in ('module', 'screen', 'tick', 'paused', 'movie', 'conversation')},
        )
    gw_summary = None
    if gw_host is not None:
        try:
            ns = gw_host.state('netstatus') or {}
            gw_summary = dict(
                module=ns.get('module'),
                paused=ns.get('paused'),
                players=ns.get('players'),
                controlled=ns.get('controlled'),
                clients=[
                    dict(
                        id=cl.get('id'),
                        name=cl.get('name'),
                        welcomed=cl.get('welcomed'),
                        slot=cl.get('slot'),
                        creature=cl.get('creature'),
                    )
                    for cl in (ns.get('clients') or ())
                ],
            )
        except Exception as err:
            gw_summary = {'error': str(err)}
    print(
        '[PLAYTEST-623 E2E TIMEOUT DIAG] '
        + json.dumps(
            dict(
                clients=diag_clients,
                cluster_events=list(getattr(cluster, 'cluster_events', ()) or ()),
                recent_errors=list(getattr(cluster, 'recent_errors', ()) or ()),
                gw_netstatus=gw_summary,
            ),
            ensure_ascii=False,
        ),
        flush=True,
    )
    raise TimeoutError(f'Clients did not become ready within {timeout}s')


def _read_raw_ndjson(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    rows: list[dict] = []
    for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            rows.append(obj)
    return rows


def _dist2(a, b) -> float:
    return math.hypot(float(a[0]) - float(b[0]), float(a[1]) - float(b[1]))


def _dist3(a, b) -> float:
    return math.sqrt(sum((float(a[i]) - float(b[i])) ** 2 for i in range(3)))


def _spawn_client(
    cluster,
    eset: dict,
    cdir: Path,
    game_dir: Path,
    name: str,
    class_name: str,
    gender: str,
    endpoint: str,
    profile_path: Path,
    telemetry_path: Path,
    logs: list,
    procs: list[subprocess.Popen],
    channels: list[eng_mod.Channel],
) -> tuple[subprocess.Popen, eng_mod.Channel]:
    eng_mod.copy_runtime(eset['join'], cdir)
    exe_path = cdir / str(eset.get('binary_name') or eng_mod.engine_binary_name())
    eng_mod.verify_engine(exe_path, eset['sha256'])
    cport = eng_mod.available_port(socket.SOCK_STREAM)
    cmd = build_client_args(
        exe_path,
        game_dir,
        name,
        endpoint,
        visible=False,
        control_port=cport,
        resolution='1280x720',
        display_mode='borderless',
        enhanced=True,
        start_zone='manm26ad',
        galaxy_mode='k1',
        k1_dir=game_dir,
        load_telemetry_path=telemetry_path,
    )
    clog = (cdir / 'client.log').open('ab')
    logs.append(clog)
    proc = subprocess.Popen(
        cmd,
        cwd=str(cdir),
        stdout=clog,
        stderr=subprocess.STDOUT,
        env=dict(os.environ, REONE_COOP_LOOPBACK='1', ALSOFT_DRIVERS='null', REONE_DEDICATED_NO_AUDIO='1'),
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    procs.append(proc)
    ch = None
    deadline = time.monotonic() + 60.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f'{name} exited during startup rc={proc.returncode}')
        ch = mmo_h._try_channel(cport)
        cluster.step_all()
        if ch is not None:
            channels.append(ch)
            break
        time.sleep(0.25)
    if ch is None:
        raise TimeoutError(f'{name}: control port timeout')

    eng_mod.wait_for(lambda: (cluster.step_all(), ch.state())[1], lambda s: s.get('state') == 'joined', timeout=40)
    if not (ch.state().get('guest') or {}).get('sent'):
        prof = ProfileStore(profile_path)
        prio = list(prof.snapshot()['build']['skill_priority'])
        prof.configure({
            'name': name,
            'build': {'class_name': class_name, 'gender': gender, 'skill_priority': prio},
        })
        eng_mod.create_guest(ch, prof.snapshot())
    return proc, ch


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bin', default='', help='Optional engine build bin directory (defaults to engine/build/bin when built).')
    args = parser.parse_args()

    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'

    art_env = os.environ.get('KOTOR_ARTIFACT_DIR', '').strip()
    artifact_dir = Path(art_env) if art_env else (ROOT / 'local' / 'runs' / 'playtest_623_e2e')
    artifact_dir.mkdir(parents=True, exist_ok=True)
    run_base = Path(tempfile.mkdtemp(prefix='playtest623_e2e_'))

    orig_engine_set = eng_mod.engine_set
    orig_validate_installs = games_mod.validate_galaxy_installs
    use_built = False

    checks: list[dict] = []
    procs: list[subprocess.Popen] = []
    channels: list[eng_mod.Channel] = []
    log_handles: list = []
    cluster = None

    def check(name: str, passed: bool, detail=None) -> bool:
        ok = bool(passed)
        checks.append(dict(name=name, passed=ok, detail=detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False)[:360]}", flush=True)
        return ok

    try:
        bin_dir = Path(args.bin) if args.bin else (ROOT / 'engine' / 'build' / 'bin')
        use_built = (bin_dir / eng_mod.engine_binary_name()).is_file() and (bin_dir / 'shaderpack.erf').is_file()
        if use_built:
            bin_sha = _sha256_file(bin_dir / eng_mod.engine_binary_name())
            custom_eset = dict(
                name='playtest-623-built',
                host=bin_dir,
                join=bin_dir,
                sha256=bin_sha,
                linux_sha256=bin_sha,
                binary_name=eng_mod.engine_binary_name(),
                host_args=[],
                guest_dir='guest-fork',
            )
            eng_mod.engine_set = lambda *_a, **_kw: dict(custom_eset)
        else:
            custom_eset = orig_engine_set(ROOT)

        src_k1 = _find_game_dir()
        iso_k1 = mmo_h._build_isolated_game_dir(src_k1, run_base / 'isolated-k1')
        games_mod.validate_galaxy_installs = lambda *_a, **_kw: (True, '', {'k1': iso_k1, 'k2': None})

        udp_port = _pick_free_udp_span(12)
        cfg = sbx_srv.SandboxServerConfig(
            server_name='Playtest623-Manaan-E2E',
            port=udp_port,
            max_players=4,
            galaxy_mode='k1',
            zone_id='manm26ad',
            bot_count=0,
            xp_multiplier=2.0,
            shard_port_span=12,
            idle_shard_ttl_sec=180,
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT,
            run_base / 'cluster',
            cfg,
            seed=623,
            loopback_only=True,
            isolated_runtime=True,
            game_dir=iso_k1,
        )
        gw = cluster.boot_gateway()
        gw_host = gw['host']

        tel_c1 = run_base / 'telemetry_c1.ndjson'
        tel_c2 = run_base / 'telemetry_c2.ndjson'
        p1, c1 = _spawn_client(
            cluster, custom_eset, run_base / 'c1', iso_k1,
            'ManaanOne', 'soldier', 'female', f'127.0.0.1:{udp_port}',
            run_base / 'prof_c1.json', tel_c1, log_handles, procs, channels,
        )

        p2, c2 = _spawn_client(
            cluster, custom_eset, run_base / 'c2', iso_k1,
            'ManaanTwo', 'scout', 'male', f'127.0.0.1:{udp_port}',
            run_base / 'prof_c2.json', tel_c2, log_handles, procs, channels,
        )

        _wait_clients_ready(
            cluster,
            [('c1', c1, 'manm26ad'), ('c2', c2, 'manm26ad')],
            timeout=90.0,
            gw_host=gw_host,
        )
        mmo_h._pump_cluster(cluster, seconds=2.0, step_sleep=0.20)
        _wait_clients_ready(
            cluster,
            [('c1', c1, 'manm26ad'), ('c2', c2, 'manm26ad')],
            timeout=15.0,
            gw_host=gw_host,
        )
        ok1, st1, ds1 = _client_ready(c1, 'manm26ad')
        ok2, st2, ds2 = _client_ready(c2, 'manm26ad')

        # 1. Startup telemetry (LOAD-1) granularity & health
        tel_snap1 = tel_mod.read_load_telemetry(tel_c1)
        tel_rows1 = _read_raw_ndjson(tel_c1)
        stage_pairs = [(r.get('stage'), r.get('resource'), r.get('detail')) for r in tel_rows1]
        has_shaders = any(s == 'init' and res == 'shaders' for s, res, _ in stage_pairs)
        has_archive_idx = any(s == 'mount_k1' and 'indexing' in str(det) for s, _, det in stage_pairs)
        has_menu_init = any(s == 'mount_k1' and 'menus' in str(det) for s, _, det in stage_pairs)
        has_ready = bool(tel_snap1.get('ready') and not tel_snap1.get('fatal'))
        check(
            'Client LOAD-1 startup telemetry emits granular init/mount_k1/ready milestones cleanly',
            ok1 and ok2 and has_shaders and has_archive_idx and has_menu_init and has_ready and int(tel_snap1.get('error_count') or 0) == 0,
            dict(ready=tel_snap1.get('ready'), fatal=tel_snap1.get('fatal'),
                 loaded=tel_snap1.get('loaded_count'), errors=tel_snap1.get('error_count'),
                 has_shaders=has_shaders, has_archive_idx=has_archive_idx, has_menu_init=has_menu_init),
        )

        # 2. Landing zone safety & Sanctuary Med-Station clearance on manm26ad
        gw_ds = gw_host.state('dumpstate 500')
        nearby_gw = gw_ds.get('nearby') or []
        alive_sith = [
            o.get('tag') for o in nearby_gw
            if str(o.get('tag') or '').lower() in _SITH_AMBUSH_TAGS and not o.get('dead')
        ]
        door_trig_pts = [
            o.get('pos') for o in nearby_gw
            if isinstance(o.get('pos'), list) and len(o['pos']) >= 2
            and any(k in str(o.get('type') or '').lower() for k in ('door', 'trigger'))
        ]
        kolto_term = next(
            (o for o in nearby_gw if 'kolto' in str(o.get('tag') or '').lower() or 'med' in str(o.get('name') or '').lower()),
            None,
        )
        min_med_door_dist = None
        if kolto_term and isinstance(kolto_term.get('pos'), list) and door_trig_pts:
            min_med_door_dist = min(_dist2(kolto_term['pos'], dp) for dp in door_trig_pts)
        check(
            'Both clients land in manm26ad with 0 Sith ambushers and doorway-clear Med-Station (>= 2.8m)',
            ok1 and ok2 and not alive_sith and kolto_term is not None and min_med_door_dist is not None and min_med_door_dist >= 2.8,
            dict(mod1=ds1.get('module'), mod2=ds2.get('module'), alive_sith=alive_sith,
                 med_tag=(kolto_term or {}).get('tag'), min_med_door_dist=round(min_med_door_dist, 2) if min_med_door_dist is not None else None),
        )

        # 3. 2-client movement sync, frame pacing (`perf window`) & OpenGL capture on manm26ad
        c1_id = int((st1.get('slot') or {}).get('id') or 0)
        rep_before = next((o for o in (c2.state('coopdump').get('objects') or ()) if int(o.get('id') or 0) == c1_id), None)
        assert rep_before is not None and 'localPos' in rep_before, 'Missing ManaanOne replica on ManaanTwo'
        start_lp = list(rep_before['localPos'])

        c1_pos = ((ds1.get('party') or [{}])[0].get('pos')) or start_lp
        move_dest = (float(c1_pos[0]) + 2.8, float(c1_pos[1]) + 1.5)
        for dx, dy in ((2.8, 1.5), (-2.8, 1.5), (0.0, 3.0), (0.0, -3.0), (3.0, 0.0), (-3.0, 0.0)):
            try:
                cand_pt = gw['daemon']._safe_point(
                    (float(c1_pos[0]) + dx, float(c1_pos[1]) + dy, float(c1_pos[2])),
                    clearance=0.75,
                )
            except Exception:
                cand_pt = None
            if (
                isinstance(cand_pt, (list, tuple))
                and len(cand_pt) >= 2
                and all(math.isfinite(float(v)) for v in cand_pt[:2])
                and _dist2(c1_pos, cand_pt) >= 1.8
            ):
                move_dest = (float(cand_pt[0]), float(cand_pt[1]))
                break
        c1.cmd('perf window')
        c2.cmd('perf window')
        c1.cmd(f"coopmove {move_dest[0]:.2f} {move_dest[1]:.2f} 1")
        rep_after = rep_before
        moved = 0.0
        move_deadline = time.monotonic() + 6.0
        while time.monotonic() < move_deadline:
            cluster.step_all()
            cand = next((o for o in (c2.state('coopdump').get('objects') or ()) if int(o.get('id') or 0) == c1_id), None)
            if cand and 'localPos' in cand:
                rep_after = cand
                moved = _dist3(cand['localPos'], start_lp)
                if moved >= 0.8:
                    break
            time.sleep(0.2)
        drift = _dist3(rep_after['localPos'], rep_after['pos'])
        perf1 = (c1.state('perf window') or {}).get('window') or {}
        perf2 = (c2.state('perf window') or {}).get('window') or {}
        shot1 = mmo_h._capture_png(c2, run_base / 'c2', 'playtest623_e2e_manm26ad', artifact_dir / 'playtest623_e2e_manm26ad_two_clients.png')
        check(
            '2-client movement replicates cleanly on manm26ad with active perf window & non-black OpenGL frame',
            moved >= 0.8 and drift <= 0.6 and bool(rep_after.get('anim')) and int(perf1.get('frames') or 0) > 0 and int(perf2.get('frames') or 0) > 0 and max(shot1['mean_rgb']) > 12.0,
            dict(moved=round(moved, 2), drift=round(drift, 2), anim=rep_after.get('anim'),
                 frames1=perf1.get('frames'), avg1_ms=perf1.get('avg'), p95_1_ms=perf1.get('p95'),
                 frames2=perf2.get('frames'), avg2_ms=perf2.get('avg'), p95_2_ms=perf2.get('p95'),
                 mean_rgb=shot1['mean_rgb']),
        )

        # 3B. Full-HP Sanctuary Med-Station click gives explicit feedback & ModMenu confirmation
        kolto_obj = eng_mod.wait_for(
            lambda: (cluster.step_all(), mmo_h._find_client_object(c1, 'mmo_kolto_tank'))[1],
            lambda o: o is not None,
            timeout=15,
        )
        kolto_pos = kolto_obj.get('pos') or [0.0, 0.0, 0.0]
        c1.cmd(f"coopmove {float(kolto_pos[0]):.2f} {float(kolto_pos[1]):.2f} 1")
        kolto_deadline = time.monotonic() + 10.0
        while time.monotonic() < kolto_deadline:
            cluster.step_all()
            ds_k = c1.state('dumpstate') or {}
            pos_k = ((ds_k.get('party') or [{}])[0].get('pos')) or [0.0, 0.0, 0.0]
            if _dist2(pos_k, kolto_pos) <= 3.5:
                break
            time.sleep(0.20)
        events_before_med = len(gw['daemon'].events)
        med_screen = mmo_h._open_terminal_menu(cluster, c1, int(kolto_obj['id']), timeout=18.0)
        assert med_screen == 'in_game_menu', f'Expected in_game_menu on mmo_kolto_tank click, got {med_screen!r}'
        mmo_h._pump_cluster(cluster, seconds=0.4, step_sleep=0.15)
        med_gui = eng_mod.gui_values(c1, ['LBL_TITLE', 'BTN_BACK'])
        title_ctrl = med_gui.get('LBL_TITLE') or {}
        back_ctrl = med_gui.get('BTN_BACK') or {}
        shot_med = mmo_h._capture_png(
            c1, run_base / 'c1', 'playtest623_e2e_kolto_medstation',
            artifact_dir / 'playtest623_e2e_kolto_medstation.png',
        )
        med_events = list(gw['daemon'].events[events_before_med:])
        has_med_msg = any('[MED-STATION]' in str(e) and 'full health' in str(e).lower() for e in med_events)
        has_med_gui = (
            bool(title_ctrl.get('visible'))
            and 'kolto' in str(title_ctrl.get('text') or '').lower()
            and bool(back_ctrl.get('visible'))
        )
        check(
            'Full-HP Sanctuary Med-Station displays explicit feedback and emits [MED-STATION] message',
            has_med_gui and has_med_msg and max(shot_med['mean_rgb']) > 12.0,
            dict(
                title=title_ctrl.get('text'),
                back_visible=back_ctrl.get('visible'),
                mean_rgb=shot_med['mean_rgb'],
                med_events=med_events,
            ),
        )
        c1.cmd('guiclick BTN_BACK')
        eng_mod.wait_for(
            lambda: (cluster.step_all(), c1.state('dumpstate') or {})[1],
            lambda s: s.get('screen') == 'in_game',
            timeout=10,
        )

        # 4. Real doorway area transfer: ManaanOne travels via mmo_ebon_board -> manm26aa and clicks man26aa_door05 -> manm26ac
        events_before_transfer = len(cluster.cluster_events)
        board_obj = eng_mod.wait_for(
            lambda: (cluster.step_all(), mmo_h._find_client_object(c1, 'mmo_ebon_board'))[1],
            lambda o: o is not None,
            timeout=15,
        )
        board_pos = board_obj.get('pos') or [0.0, 0.0, 0.0]
        c1.cmd(f"coopmove {float(board_pos[0]):.2f} {float(board_pos[1]):.2f} 1")
        board_deadline = time.monotonic() + 10.0
        while time.monotonic() < board_deadline:
            cluster.step_all()
            ds_cur = c1.state('dumpstate') or {}
            pos_cur = ((ds_cur.get('party') or [{}])[0].get('pos')) or [0.0, 0.0, 0.0]
            if _dist2(pos_cur, board_pos) <= 3.5:
                break
            time.sleep(0.20)
        menu_screen = mmo_h._open_terminal_menu(cluster, c1, int(board_obj['id']), timeout=18.0)
        assert menu_screen == 'in_game_menu', f'Expected in_game_menu on mmo_ebon_board click, got {menu_screen!r}'
        mmo_h._pump_cluster(cluster, seconds=0.4, step_sleep=0.15)
        fb_btn = eng_mod.gui_values(c1, ['BTN_FEEDBACK']).get('BTN_FEEDBACK') or {}
        assert fb_btn.get('visible') and 'ahto west' in str(fb_btn.get('text') or '').lower(), (
            f'Expected BTN_FEEDBACK visible with Travel: Ahto West on Ebon Hawk terminal menu: {fb_btn!r}'
        )
        c1.cmd('guiclick BTN_FEEDBACK')
        _wait_clients_ready(
            cluster,
            [('c1', c1, 'manm26aa')],
            timeout=75.0,
            gw_host=gw_host,
        )
        mmo_h._pump_cluster(cluster, seconds=1.5, step_sleep=0.20)
        ds_26aa = c1.state('dumpstate 500')
        doors_26aa = [o for o in (ds_26aa.get('nearby') or ()) if o.get('type') == 'door']
        target_door = next(
            (
                d for d in doors_26aa
                if str(d.get('tag') or '').lower() == 'man26aa_door05'
                and str(d.get('tpl') or '').lower() == 'man26aa_door05'
            ),
            None,
        )
        if target_door is None:
            target_door = next(
                (d for d in doors_26aa if str(d.get('tag') or '').lower() == 'man26aa_door05'),
                None,
            )
        assert target_door is not None, (
            f"Could not find man26aa_door05 in manm26aa: "
            f"{[(d.get('tag'), d.get('tpl'), d.get('name'), d.get('id')) for d in doors_26aa]}"
        )
        door_pos = target_door.get('pos') or [0.0, 0.0, 0.0]
        aa_daemon = cluster.shards['manm26aa']['daemon']
        # Walk in <= 22m legs so coopcommand stays inside kCoopMaxCommandRange (60m).
        for _leg in range(12):
            ds_cur = c1.state('dumpstate') or {}
            if str(ds_cur.get('module') or '').lower() == 'manm26ac':
                break
            pos_cur = ((ds_cur.get('party') or [{}])[0].get('pos')) or [0.0, 0.0, 0.0]
            drem = _dist2(pos_cur, door_pos)
            if drem <= 3.5:
                break
            if drem > 22.0:
                ratio = 22.0 / drem
                wx = float(pos_cur[0]) + (float(door_pos[0]) - float(pos_cur[0])) * ratio
                wy = float(pos_cur[1]) + (float(door_pos[1]) - float(pos_cur[1])) * ratio
                try:
                    sp = aa_daemon._safe_point((wx, wy, float(pos_cur[2])), clearance=0.75)
                    if (
                        isinstance(sp, (list, tuple))
                        and len(sp) >= 2
                        and all(math.isfinite(float(v)) for v in sp[:2])
                    ):
                        wx, wy = float(sp[0]), float(sp[1])
                except Exception:
                    pass
            else:
                wx, wy = float(door_pos[0]), float(door_pos[1])
            c1.cmd(f"coopmove {wx:.2f} {wy:.2f} 1")
            leg_deadline = time.monotonic() + 5.0
            while time.monotonic() < leg_deadline:
                cluster.step_all()
                ds_step = c1.state('dumpstate') or {}
                if str(ds_step.get('module') or '').lower() == 'manm26ac':
                    break
                pos_step = ((ds_step.get('party') or [{}])[0].get('pos')) or pos_cur
                if _dist2(pos_step, (wx, wy)) <= 2.5 or _dist2(pos_step, door_pos) <= 3.5:
                    break
                time.sleep(0.25)

        if str((c1.state('dumpstate') or {}).get('module') or '').lower() != 'manm26ac':
            c1.cmd(f"click {int(target_door['id'])} now")

        _wait_clients_ready(
            cluster,
            [('c1', c1, 'manm26ac')],
            timeout=75.0,
            gw_host=gw_host,
        )
        mmo_h._pump_cluster(cluster, seconds=2.0, step_sleep=0.20)
        ok_26ac, _, ds_26ac = _client_ready(c1, 'manm26ac')
        _, _, ds2_still = _client_ready(c2, 'manm26ad')
        ac_daemon = cluster.shards['manm26ac']['daemon']
        ac_wps = getattr(ac_daemon, '_entry_waypoints', {}) or {}
        wp_from26a = ac_wps.get('from26a')
        c1_pos_26ac = ((ds_26ac.get('party') or [{}])[0].get('pos')) or [0.0, 0.0, 0.0]
        c1_z_26ac = round(float(c1_pos_26ac[2]), 2)
        wp_raw_z = round(float(wp_from26a[2]), 2) if wp_from26a is not None else None
        entry_wp_dist = round(_dist2(c1_pos_26ac, wp_from26a), 2) if wp_from26a is not None else None
        p_rec_26ac = ac_daemon._ensure_player('ManaanOne')
        pending_cleared = (
            str(p_rec_26ac.get('pending_entry_zone') or '') == ''
            and str(p_rec_26ac.get('pending_entry_waypoint') or '') == ''
        )
        transfer_events = list(cluster.cluster_events[events_before_transfer:])
        sealed_events = [ev for ev in transfer_events if 'is sealed' in str(ev).lower()]
        shot2 = mmo_h._capture_png(c1, run_base / 'c1', 'playtest623_e2e_manm26ac', artifact_dir / 'playtest623_e2e_manm26ac_transferred.png')
        check(
            'Doorway transfer manm26aa (man26aa_door05) -> manm26ac lands at from26a waypoint cleanly while ManaanTwo stays on manm26ad',
            ok_26ac and str(ds_26ac.get('module') or '').lower() == 'manm26ac' and not sealed_events
            and ds2_still.get('module') == 'manm26ad' and 'manm26ac' in cluster.shards
            and bool(ac_wps) and wp_from26a is not None and entry_wp_dist is not None and entry_wp_dist <= 5.0
            and c1_z_26ac >= 50.0 and pending_cleared and max(shot2['mean_rgb']) > 12.0,
            dict(c1_module=ds_26ac.get('module'), c2_module=ds2_still.get('module'),
                 sealed_events=sealed_events, shards=sorted(cluster.shards.keys()),
                 entry_wp_dist=entry_wp_dist, c1_z_26ac=c1_z_26ac, wp_raw_z=wp_raw_z,
                 pending_cleared=pending_cleared, wp_count=len(ac_wps), mean_rgb=shot2['mean_rgb']),
        )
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
        for proc in procs:
            if proc.poll() is None:
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    try:
                        proc.wait(timeout=4)
                    except Exception:
                        proc.kill()
        if cluster is not None:
            try:
                cluster.shutdown()
            except Exception:
                pass
        for lh in log_handles:
            try:
                lh.close()
            except Exception:
                pass
        eng_mod.engine_set = orig_engine_set
        games_mod.validate_galaxy_installs = orig_validate_installs
        shutil.rmtree(run_base, ignore_errors=True)

    orphans = _count_engine_processes()
    all_passed = bool(len(checks) == 5 and all(c['passed'] for c in checks) and orphans == 0)
    summary = dict(
        timestamp_utc=datetime.now(timezone.utc).isoformat(),
        binary_source='engine/build/bin' if use_built else 'default_engine_set',
        checks=checks,
        orphan_engine_count=orphans,
        all_passed=all_passed,
    )
    out_json = artifact_dir / 'scratch' / 'playtest_623_e2e_report.json'
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(summary, indent=2), encoding='utf-8')
    print(f"[PLAYTEST-623 E2E] {sum(1 for c in checks if c['passed'])}/{len(checks)} PASS | orphans={orphans} | all_passed={all_passed}", flush=True)
    return 0 if all_passed else 1


if __name__ == '__main__':
    rc = main()
    os._exit(rc)
