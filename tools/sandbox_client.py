"""Arma-style Remote Client Launcher for KotOR: Unscripted Galaxy Sandbox."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kotor_player2 import engine as eng_mod, games as games_mod, sandbox as sandbox_mod, sandbox_cluster as sbx_clu  # noqa: E402


def build_client_args(
    exe_path,
    game_dir,
    player_name,
    address,
    *,
    password='',
    visible=True,
    control_port=0,
    resolution='',
    refresh_rate=0,
    display_mode='borderless',
    enhanced=True,
    start_zone='',
    galaxy_mode='k1',
    k1_dir=None,
    k2_dir=None,
    fake_lag_ms=0,
    fake_loss_pct=0.0,
    fake_jitter_ms=0,
    load_telemetry_path=None,
):
    mode = sandbox_mod.normalize_galaxy_mode(galaxy_mode)
    boot_k2 = (mode == 'k2')
    use_k2_overlay = (mode == 'combined' and bool(k2_dir))
    hud_profile = 'k2' if (mode in ('k2', 'combined') or use_k2_overlay) else 'k1'
    args = [
        str(exe_path),
        '--game', str(game_dir),
        '--hud', hud_profile,
        '--coop-mode', 'free',
        '--coop-no-pause',
        '--coop-no-story',
        '--coop-name', player_name,
        '--join', str(address).strip(),
        '--run-unfocused', '1',
        '--enhanced', '1' if enhanced else '0',
        '--headless', '0' if visible else '1',
        '--logsev', '2',
    ]
    if enhanced:
        args += ['--anisofilter', '4']
    if boot_k2:
        if k1_dir and (Path(k1_dir) / 'chitin.key').is_file():
            args += ['--k1game', str(k1_dir)]
    elif use_k2_overlay:
        # Full KotOR II spells, feats, classes, forms, crafting, Lv-50 table, and KotOR II UI inside KotOR I.
        args += ['--k2game', str(k2_dir), '--k2merge', '1']
    if start_zone:
        args += ['--coop-start-zone', str(start_zone).strip()]
    if visible:
        args += eng_mod.window_arguments(
            resolution or None,
            refresh_rate=refresh_rate,
            display_mode=display_mode,
        )
    else:
        if resolution:
            args += eng_mod.window_arguments(resolution, refresh_rate=refresh_rate, display_mode=display_mode)
        args += ['--musicvol', '0', '--voicevol', '0', '--soundvol', '0', '--movievol', '0']
    if password:
        args += ['--coop-password', str(password)]
    if control_port:
        args += ['--control-port', str(control_port)]
    if int(fake_lag_ms or 0) > 0:
        args += ['--coop-fake-lag-ms', str(int(fake_lag_ms))]
    if float(fake_loss_pct or 0.0) > 0.0:
        args += ['--coop-fake-loss-pct', str(float(fake_loss_pct))]
    if int(fake_jitter_ms or 0) > 0:
        args += ['--coop-fake-jitter-ms', str(int(fake_jitter_ms))]
    if load_telemetry_path:
        args += ['--load-telemetry', str(load_telemetry_path)]
    return args


def main(argv=None):
    parser = argparse.ArgumentParser(description='Connect KotOR Sandbox Client to a Dedicated Server')
    parser.add_argument('--name', default='Wanderer', help='Character name for coop_guest_<Name>.bin')
    parser.add_argument('--address', default='127.0.0.1:27016', help='Server ip:port or join code')
    parser.add_argument('--password', default='', help='Optional server password')
    parser.add_argument('--base-class', default='soldier', help='Recommended starting base class reminder')
    parser.add_argument('--start-zone', default='', help='Preferred starting planet/zone for a new character')
    parser.add_argument('--galaxy-mode', choices=('', 'k1', 'k2', 'combined'), default='',
                        help='Universe ruleset matching the target server (default: combined when K2 is installed, else k1).')
    parser.add_argument('--k2-dir', default='', help='Optional KotOR II installation path override')
    parser.add_argument('--headless', action='store_true', help='Run hidden window (automation)')
    parser.add_argument('--resolution', default='', help='Target resolution e.g. 3840x2160, 2560x1440, 3440x1440')
    parser.add_argument('--refresh-rate', type=int, default=0, help='Monitor refresh rate in Hz (0 = max supported)')
    parser.add_argument('--display-mode', default='borderless', choices=('borderless', 'fullscreen', 'windowed'), help='Display presentation mode')
    parser.add_argument('--retail', action='store_true', help='Use classic retail visuals instead of Enhanced + Day/Night Atmosphere')
    parser.add_argument('--state-dir', default='', help='Isolated runtime folder')
    parser.add_argument('--control-port', type=int, default=0, help='Optional localhost TCP control port for QA inspection')
    parser.add_argument('--coop-fake-lag-ms', type=int, default=0, help='QA impairment: added send lag ms (default 0 = off)')
    parser.add_argument('--coop-fake-loss-pct', type=float, default=0.0, help='QA impairment: send/drop loss %% (default 0 = off)')
    parser.add_argument('--coop-fake-jitter-ms', type=int, default=0, help='QA impairment: jitter ms (default 0 = off)')
    parser.add_argument('--load-telemetry', default='', help='Optional LOAD-1 NDJSON telemetry output path')
    args = parser.parse_args(argv)

    player_name = sandbox_mod.sanitize_player_name(args.name)
    eset = eng_mod.engine_set(ROOT)
    if args.state_dir:
        cdir = Path(args.state_dir).resolve()
        eng_mod.copy_runtime(eset['join'], cdir)
    else:
        safe_folder = ''.join(c if c.isalnum() or c in '-_' else '_' for c in player_name)
        cdir = ROOT / 'local' / 'sandbox-client' / safe_folder
        cdir.mkdir(parents=True, exist_ok=True)
        for f in eset['join'].iterdir():
            dst = cdir / f.name
            if f.is_file() and (
                not dst.exists()
                or dst.stat().st_size != f.stat().st_size
                or int(dst.stat().st_mtime) != int(f.stat().st_mtime)
            ):
                shutil.copy2(f, dst)

    exe_path = cdir / 'engine.exe'
    eng_mod.verify_engine(exe_path, eset['sha256'])
    clean_addr, invite_mode = sandbox_mod.parse_server_invite(args.address)
    mode = sandbox_mod.normalize_galaxy_mode(invite_mode or args.galaxy_mode or games_mod.default_mmo_galaxy_mode(ROOT))
    k1_dir = ROOT / 'test-install'
    k2_dir = Path(args.k2_dir).resolve() if args.k2_dir else Path(games_mod.copied_game_dir(ROOT, 'k2')[0])
    gal_ok, gal_reason, _ = games_mod.validate_galaxy_installs(ROOT, mode)
    if not gal_ok:
        if not (mode == 'k2' and args.k2_dir and (k2_dir / 'chitin.key').is_file()):
            raise RuntimeError(gal_reason or 'Required game installation missing.')
    boot_k2 = (mode == 'k2')
    game_dir = k2_dir if boot_k2 else k1_dir
    if not (game_dir / 'chitin.key').is_file():
        raise RuntimeError(f'Isolated game data missing in {game_dir}.')

    telemetry_path = (
        Path(args.load_telemetry).resolve()
        if str(args.load_telemetry or '').strip()
        else (cdir / 'load-telemetry-client.ndjson')
    )
    telemetry_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        telemetry_path.unlink(missing_ok=True)
    except OSError:
        pass

    cmd = build_client_args(
        exe_path,
        game_dir,
        player_name,
        clean_addr,
        password=args.password,
        visible=not args.headless,
        control_port=int(args.control_port or 0),
        resolution=args.resolution,
        refresh_rate=args.refresh_rate,
        display_mode=args.display_mode,
        enhanced=not args.retail,
        start_zone=args.start_zone,
        galaxy_mode=mode,
        k1_dir=k1_dir,
        k2_dir=k2_dir,
        fake_lag_ms=int(args.coop_fake_lag_ms or 0),
        fake_loss_pct=float(args.coop_fake_loss_pct or 0.0),
        fake_jitter_ms=int(args.coop_fake_jitter_ms or 0),
        load_telemetry_path=telemetry_path,
    )
    stop_tail = threading.Event()

    def _emit_events(cursor: int) -> int:
        snap = sbx_clu.read_load_telemetry(telemetry_path, cursor=cursor, max_events=200)
        for ev in snap.get('events') or ():
            kind = ev.get('kind')
            stage = ev.get('stage')
            res = ev.get('resource')
            detail = ev.get('detail')
            if kind in ('stage', 'net_stage', 'ready'):
                suffix = f' ({res})' if res else ''
                print(f"[LOAD:{stage}] loaded={ev.get('loaded_count', 0)}{suffix} {detail}".rstrip(), flush=True)
            elif kind in ('file_missing', 'file_error'):
                print(f"[LOAD {kind.upper()}:{stage}] {res} {detail}".rstrip(), file=sys.stderr, flush=True)
            elif kind == 'fatal' or ev.get('fatal'):
                print(f"[LOAD FATAL:{stage}] {res}: {detail}".rstrip(), file=sys.stderr, flush=True)
        return int(snap.get('next_cursor') or cursor)

    def _tail_loop():
        cursor = 0
        while not stop_tail.is_set():
            cursor = _emit_events(cursor)
            stop_tail.wait(0.25)
        _emit_events(cursor)

    proc = subprocess.Popen(
        cmd,
        cwd=str(cdir),
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if args.headless else 0,
    )
    tail_thread = threading.Thread(target=_tail_loop, daemon=True)
    tail_thread.start()
    try:
        rc = int(proc.wait())
    finally:
        stop_tail.set()
        tail_thread.join(timeout=2.0)
    rej = eng_mod.parse_client_reject_from_log([cdir / 'engine.log'])
    if rej.get('message'):
        print(f"[CLIENT REJECT] reason={rej.get('reason') or 'unknown'} message={rej['message']}", file=sys.stderr)
    return rc


if __name__ == '__main__':
    sys.exit(main())
