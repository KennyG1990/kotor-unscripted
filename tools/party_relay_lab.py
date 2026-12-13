"""Isolated Windows launcher for #513. Never use the installed game or real world data."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def check_fixture(root, lab, sha, engine_set):
    local = root / 'local'
    if (not re.fullmatch('[0-9a-f]{64}', sha) or local.resolve() != local
            or lab != local / ('lab286-' + sha[:10]) or lab.resolve() != lab):
        raise RuntimeError('Expected a pinned scratch lab')
    game = lab / 'test-install'
    if (game.resolve() != game or not (game / 'chitin.key').is_file()
            or any(os.path.lexists(game / name) for name in ('saves', 'currentgame', 'gameinprogress'))):
        raise RuntimeError('Need an isolated K1 fixture without saves')
    manifest = lab / 'play/fork/engine.json'
    if manifest.resolve() != manifest or not manifest.is_file():
        raise RuntimeError('Missing local fork manifest')
    seats = engine_set(lab)
    if seats['sha256'] != sha:
        raise RuntimeError('Manifest mismatch')
    paths = [local / 'b/bin/engine.exe']
    for name in ('host', 'join'):
        if seats[name] != manifest.parent / name:
            raise RuntimeError('Unexpected seat')
        paths.append(seats[name] / 'engine.exe')
    for path in paths:
        if path.resolve() != path or hashlib.sha256(path.read_bytes()).hexdigest() != sha:
            raise RuntimeError('Wrong engine')
    return seats


def preflight(build, engine, args):
    def git(*cmd):
        return subprocess.check_output(['git', *cmd], cwd=ROOT, text=True).strip()

    if (not re.fullmatch('[0-9a-f]{40}', args.revision) or git('rev-parse', 'HEAD') != args.revision
            or git('status', '--porcelain') or not git('check-ignore', 'local/relay-preview/report.json')):
        raise RuntimeError('Clean pinned source and ignored local directory required')
    folder, ninja = build.configuration(ROOT)
    steps = subprocess.check_output([str(ninja), '-n', '-j1', 'tests', 'engine'], cwd=folder,
                                    env=dict(os.environ, NINJA_STATUS='plan: '), text=True)
    if build.plan(steps) != ([], []):
        raise RuntimeError('Stale native build')
    return check_fixture(ROOT, args.lab, args.engine_sha256, engine.engine_set)


def offline(event, args):
    if event in ('http.client.connect', 'urllib.Request'):
        raise RuntimeError('HTTP disabled')
    if (event in ('socket.connect', 'socket.sendto') and isinstance(args[1], tuple)
            and args[1][0] not in ('127.0.0.1', '::1', 'localhost')):
        raise RuntimeError('Loopback only')


def require_reserve(ram, gpu, busy, *, running=False):
    floor = (2048, 768) if running else (12288, 6144)
    if busy or ram < floor[0] or gpu < floor[1]:
        raise RuntimeError(f'Reserve unavailable, {ram} MiB RAM, {gpu} MiB GPU, {len(busy)} busy')


def gpu_free():
    return int(subprocess.check_output(['nvidia-smi', '--query-gpu=memory.free',
                                        '--format=csv,noheader,nounits'], timeout=5))


def stop(cluster, channels, procs, logs):
    hosts = [s['proc'] for s in cluster.shards.values() if s and s.get('proc')]
    problems = []

    def attempt(operation, *args):
        try:
            return operation(*args)
        except Exception as exc:
            problems.append(type(exc).__name__)

    for channel in channels:
        attempt(channel.cmd, 'quit')
        attempt(channel.close)
    outcome = attempt(cluster.shutdown)
    if getattr(outcome, 'code', None) != 0:
        problems.append('shutdown')
    for proc in procs + hosts:
        # Process handles belong to this run. Never look up another process by name or PID.
        for action in (None, proc.terminate, proc.kill):
            if action:
                attempt(action)
            try:
                proc.wait(timeout=8 if action is None else 5)
                break
            except Exception as exc:
                problems.append(type(exc).__name__)
        if proc.returncode != 0:
            problems.append('exit')
    for log in logs:
        attempt(log.close)
    if problems:
        raise RuntimeError('Unclean shutdown: ' + ', '.join(problems))


def run(args, seats, scenario, names, upper, aliases):
    import psutil
    import hidden_clients
    import mmo_systematic_overhaul_harness as harness
    from kotor_player2 import engine, network_access, sandbox_cluster, sandbox_server

    os.environ.update(REONE_COOP_LOOPBACK='1', NO_PROXY='127.0.0.1,localhost')
    network_access.detect_lan_ipv4 = lambda: '127.0.0.1'
    sys.addaudithook(offline)
    prefix = 'relay547-' if args.split_names else 'relay513-'
    folder = Path(tempfile.mkdtemp(prefix=prefix, dir=ROOT / 'local'))
    print('Evidence', folder.name, flush=True)
    game = harness._build_isolated_game_dir(args.lab / 'test-install', folder / 'k1')
    port = next(p for p in (engine.available_port(socket.SOCK_DGRAM) for _ in range(30))
                if 27045 < p <= 65521)
    cfg = sandbox_server.SandboxServerConfig(
        server_name='Party relay fixture', port=port, zone_id=upper, galaxy_mode='k1',
        bot_count=0, max_players=4, authoritative_vault=True, shard_port_span=14,
        single_port_mux=False, ai_provider='openrouter', max_llm_calls_per_hour=0,
        council_enabled=False, council_max_llm_calls_per_hour=0, public_listing=False,
        directory_url='',
    ).clean()
    deadline = time.monotonic() + 480
    last = 0

    def guard():
        nonlocal last
        now = time.monotonic()
        if now >= deadline:
            raise TimeoutError('Scenario time budget')
        if now - last >= 2:
            last = now
            require_reserve(psutil.virtual_memory().available // 2**20, gpu_free(), [], running=True)

    class BoundedCluster(sandbox_cluster.SandboxClusterCoordinator):
        def step_all(self, **kwargs):
            guard()
            return super().step_all(**kwargs)

    cluster = BoundedCluster(args.lab, folder / 'world', cfg, seed=513, loopback_only=True,
                             isolated_runtime=True, game_dir=game)
    clients, processes, logs, channels = {}, [], [], []
    with (folder / 'report.jsonl').open('x', encoding='utf-8') as report:
        def record(item):
            print(json.dumps(item), file=report, flush=True)

        record(dict(revision=args.revision, engine=args.engine_sha256, started=time.time(),
                    split_names=args.split_names))
        try:
            guard()
            cluster.boot_gateway()
            for name in names:
                guard()
                path = folder / name
                engine.copy_runtime(seats['join'], path)
                engine.verify_engine(path / 'engine.exe', args.engine_sha256)
                _, guest = hidden_clients._spawn_profile_client(
                    path, game, name, 'soldier', 'female', f'127.0.0.1:{port}', path,
                    folder / (name + '.json'), cluster, processes, logs, channels,
                    connection_name=aliases[name] if args.split_names else name)
                clients[name] = guest
                harness._wait_clients_ready(cluster, [guest], upper, timeout=60)
                harness._pump_cluster(cluster, 1)
                if str(guest.state()['screen']) not in ('in_game', '4'):
                    guest.cmd('key Escape')
                    harness._pump_cluster(cluster, 1)
            scenario(cluster, clients, harness._pump_cluster, harness._wait_clients_ready, record,
                     split_names=args.split_names)
        finally:
            stop(cluster, channels, processes, logs)
        record(dict(finished=time.time(), clean_exit=True))
    print('Completed five relay observations and shutdown')


def main(scenario, names, upper, aliases):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--lab', required=True, type=Path)
    parser.add_argument('--revision', required=True)
    parser.add_argument('--engine-sha256', required=True)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--split-names', action='store_true',
                        help='Run #547 with distinct connections and a numeric bystander')
    parser.add_argument('--controls-confirmed', action='store_true',
                        help='Operator confirms same-build native, Free, Story, friend checks and reserved slot')
    args = parser.parse_args()
    if sys.platform != 'win32' or args.execute and not args.controls_confirmed:
        parser.error('Windows required. Confirm controls and reservation before launch.')
    sys.path[:0] = [str(ROOT), str(ROOT / 'tools')]
    import checked_native_build as build
    from kotor_player2 import engine

    args.lab = args.lab.absolute()
    preflight(build, engine, args)
    for i in range(31 if args.execute else 1):
        if i:
            time.sleep(4)
        ram, busy = build.resources()
        require_reserve(ram, gpu_free(), busy)
    if not args.execute:
        print('Dry check only. No game launched.')
        return
    seats = preflight(build, engine, args)
    ram, busy = build.resources()
    require_reserve(ram, gpu_free(), busy)
    run(args, seats, scenario, names, upper, aliases)
