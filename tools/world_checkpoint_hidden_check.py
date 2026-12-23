"""Confirm a real manual checkpoint survives a cold start without a shutdown save."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from kotor_player2 import engine, sandbox_cluster, sandbox_server  # noqa: E402


def require(condition, label):
    print(f"[{'PASS' if condition else 'FAIL'}] {label}", flush=True)
    if not condition:
        raise RuntimeError(label)


def marker(host, expected):
    lines = host.cmd('listglobals')['output']
    return any(part.strip().lower() == f'dan_path_state = {expected}' for line in lines for part in line.splitlines())


def start_areas(cluster, areas, cold):
    cluster.boot_gateway()
    for zone in (reversed(areas) if cold else areas):
        shard = cluster.ensure_shard(zone)
        host = shard['host']
        status = host.state('dedicated status')
        require(status['resumed'] is cold, f'{zone} resumed={cold}')
        if cold:
            require(marker(host, areas[zone]), f'{zone} restored the original marker')
        else:
            require(not marker(host, areas[zone]), f'{zone} marker absent before test')
            host.cmd(f'setglobal number DAN_PATH_STATE {areas[zone]}')
            require(marker(host, areas[zone]), f'{zone} marker present before save')


def checkpoint_and_interrupt(cluster, areas, run, report):
    result = cluster.execute_rcon('save')
    require(result['ok'] and set(result['data']['accepted']) == set(areas), result['output_text'])
    receipts = {}
    for zone, expected in areas.items():
        host = cluster.shards[zone]['host']
        status = host.state('dedicated status')
        require(status['manualSave']['result'] == 'durable', f'{zone} native durable result')
        receipts[zone] = dict(receipt=status['manualSave'], slot=status['saveSlot'])
    report.update(receipts=receipts)
    if len(areas) > 1:
        zone = 'danm14aa'
        cluster._close_shard(cluster.shards.pop(zone))
        host = cluster.ensure_shard(zone)['host']
        require(host.state('dedicated status')['resumed'] and marker(host, areas[zone]),
                f'{zone} reopened with saved state after idle close')
    for zone, expected in areas.items():
        shard = cluster.shards[zone]
        host = shard['host']
        host.cmd('setglobal number DAN_PATH_STATE 4')
        require(not marker(host, expected), f'{zone} unsaved change visible in memory')
        # No shutdown save may turn a failed checkpoint into a passing result.
        proc = shard['proc']
        require(Path(proc.args[0]).resolve().is_relative_to(run) and proc.poll() is None,
                f'{zone} own disposable server')
        proc.terminate()
        proc.wait(timeout=15)


def exercise():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--lab', type=Path, default=ROOT)
    parser.add_argument('--secondary', action='store_true', help='Reopen two more areas in reverse order')
    args = parser.parse_args()
    root = args.lab.resolve()
    areas = {'danm13': 3}
    if args.secondary:
        areas.update(danm14aa=5, tar_m02aa=6)
    run = root / 'local/player2-engine-runs' / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ-checkpoint')
    run.mkdir(parents=True)
    port = engine.available_port(socket.SOCK_DGRAM)
    if 27000 <= port <= 27045:
        raise RuntimeError('Refusing play port')
    cfg = sandbox_server.SandboxServerConfig(
        port=port, zone_id='danm13', galaxy_mode='k1', bot_count=0, single_port_mux=False,
        authoritative_vault=True, council_enabled=False, max_llm_calls_per_hour=0,
        council_max_llm_calls_per_hour=0,
    ).clean()
    report = dict(engine=engine.engine_set(root)['sha256'], passed=False)
    try:
        for cold in (False, True):
            cluster = sandbox_cluster.SandboxClusterCoordinator(
                root, run, cfg, seed=303, loopback_only=True, isolated_runtime=True, game_dir=root / 'test-install')
            try:
                start_areas(cluster, areas, cold)
                if cold:
                    report.update(passed=True)
                else:
                    checkpoint_and_interrupt(cluster, areas, run, report)
            finally:
                cluster.shutdown()
    finally:
        (run / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf8')
        print('Report', report)


def main():
    # Both launches must see the same private save directory. Normally the
    # test framework discards all save files on the first cluster.shutdown().
    prior = os.environ.get('KOTOR_KEEP_TEST_ENGINES')
    os.environ['KOTOR_KEEP_TEST_ENGINES'] = '1'
    try:
        exercise()
    finally:
        if prior is None:
            del os.environ['KOTOR_KEEP_TEST_ENGINES']
        else:
            os.environ['KOTOR_KEEP_TEST_ENGINES'] = prior


if __name__ == '__main__':
    main()
