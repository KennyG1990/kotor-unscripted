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


def marker(host):
    lines = host.cmd('listglobals')['output']
    return any(part.strip().lower() == 'dan_path_state = 3' for line in lines for part in line.splitlines())


def exercise():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--lab', type=Path, default=ROOT)
    root = parser.parse_args().lab.resolve()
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
                cluster.boot_gateway()
                shard = cluster.shards[cluster.gateway_zone]
                host = shard['host']
                status = host.state('dedicated status')
                require(status['resumed'] is cold, 'Resumed from disk' if cold else 'Started with an empty slot')
                if cold:
                    require(marker(host), 'Restored the earlier world marker')
                    report.update(passed=True)
                    break
                require(not marker(host), 'Marker absent before test')
                host.cmd('setglobal number DAN_PATH_STATE 3')
                require(marker(host), 'Marker present before save')
                result = cluster.execute_rcon('save')
                require(result['ok'], result['output_text'])
                status = host.state('dedicated status')
                require(status['manualSave']['result'] == 'durable', 'Native durable result')
                report.update(receipt=status['manualSave'], slot=status['saveSlot'])
                host.cmd('setglobal number DAN_PATH_STATE 4')
                require(not marker(host), 'Unsaved change visible in memory')
                # Simulate a crash only in the private child we just launched.
                proc = shard['proc']
                require(Path(proc.args[0]).resolve().is_relative_to(run)
                        and proc.poll() is None, 'Own disposable server')
                proc.terminate()
                proc.wait(timeout=15)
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
