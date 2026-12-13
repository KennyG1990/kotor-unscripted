"""Hidden client startup shared by the multiplayer scenario tools."""
from __future__ import annotations

import os
from pathlib import Path
import socket
import subprocess
import time

from kotor_player2 import engine as eng_mod
from kotor_player2.profile import ProfileStore
import mmo_systematic_overhaul_harness as mmo_h
from sandbox_client import build_client_args


def _spawn_profile_client(
    cdir: Path,
    iso_game_dir: Path,
    name: str,
    class_name: str,
    gender: str,
    addr: str,
    log_base: Path,
    prof_path: Path,
    cluster,
    procs: list,
    log_files: list,
    channels: list,
    *,
    connection_name: str | None = None,
):
    proc, ch = mmo_h._launch_client_with_retry(
        cdir,
        iso_game_dir,
        connection_name if connection_name is not None else name,
        addr,
        ['--width', '1920', '--height', '1080'],
        log_base,
        cluster,
        procs,
        log_files,
        channels,
    )
    eng_mod.wait_for(ch.state, lambda s: s.get('state') == 'joined', timeout=35)
    if not (ch.state().get('guest') or {}).get('sent'):
        prof = ProfileStore(prof_path)
        prio = list(prof.snapshot()['build']['skill_priority'])
        prof.configure({
            'name': name,
            'build': {'class_name': class_name, 'gender': gender, 'skill_priority': prio},
        })
        eng_mod.create_guest(ch, prof.snapshot())
    return proc, ch


def _launch_client(cluster, eset: dict, iso_game_dir: Path, udp_port: int, spec: dict, run_dir: Path,
                   procs: list, log_files: list, channels: list, *, galaxy_mode: str) -> eng_mod.Channel:
    cdir = spec['dir']
    if not (cdir / 'engine.exe').exists():
        eng_mod.copy_runtime(eset['join'], cdir)
    ch = None
    for attempt in range(1, 3):
        cport = eng_mod.available_port(socket.SOCK_STREAM)
        cmd = build_client_args(
            cdir / 'engine.exe',
            iso_game_dir,
            spec['name'],
            f'127.0.0.1:{udp_port}',
            visible=False,
            control_port=cport,
            resolution='1280x720',
            galaxy_mode=galaxy_mode,
            k1_dir=iso_game_dir,
            k2_dir=cluster.k2_game_dir,
        )
        clog = Path(f"{run_dir / spec['tag']}_{spec['name']}_p{cport}_a{attempt}.log").open('ab')
        log_files.append(clog)
        proc = subprocess.Popen(
            cmd,
            cwd=str(cdir),
            stdout=clog,
            stderr=subprocess.STDOUT,
            env=dict(os.environ, REONE_COOP_LOOPBACK='1', NO_PROXY='127.0.0.1,localhost'),
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        procs.append(proc)
        c_dl = time.monotonic() + 75.0
        while time.monotonic() < c_dl:
            ch = mmo_h._try_channel(cport)
            if ch is not None:
                channels.append(ch)
                break
            if proc.poll() is not None:
                break
            cluster.step_all()
            time.sleep(0.3)
        if ch is not None:
            break
    if ch is None:
        raise TimeoutError(f"Client {spec['name']} failed control-port startup")
    spec['ch'] = ch
    last_st = {}
    join_deadline = time.monotonic() + 45.0
    while time.monotonic() < join_deadline:
        cluster.step_all()
        last_st = ch.state() or {}
        if last_st.get('state') == 'joined':
            break
        time.sleep(0.25)
    if last_st.get('state') != 'joined':
        raise TimeoutError(f"Client {spec['name']} failed to join {udp_port}: state={last_st!r}")
    if not (last_st.get('guest') or {}).get('sent'):
        prof = ProfileStore(run_dir / f"profile_{spec['tag']}.json")
        prio = list(prof.snapshot()['build']['skill_priority'])
        prof.configure({
            'name': spec['name'],
            'build': {'class_name': spec['class_name'], 'gender': spec['gender'], 'skill_priority': prio},
        })
        eng_mod.create_guest(ch, prof.snapshot())
    eng_mod.wait_for(lambda c=ch: mmo_h._client_ready(c, 'manm26aa'), lambda ok: ok, timeout=55)
    mmo_h._pump_cluster(cluster, 0.7)
    return ch
