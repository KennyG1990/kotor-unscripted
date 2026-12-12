"""Exercise a cancelled restart and retry with a private gateway and hidden guest."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tools')]

from kotor_player2 import engine, sandbox_cluster, sandbox_server
from kotor_player2.profile import ProfileStore
from kotor_player2.mmo_server import restart
from mmo_combined_k1_k2_poc_harness import _launch_combined_client, _wait_epoch_ready
from mmo_systematic_overhaul_harness import _build_isolated_game_dir

ZONE = 'tar_m02aa'
NAME = 'TestPilot'


def require(condition, label):
    if not condition:
        raise RuntimeError(label)
    print('PASS', label, flush=True)


def exercise(cluster, client, report):
    host = cluster.shards[ZONE]['host']
    daemon = cluster.shards[ZONE]['daemon']
    initial = client.state()['clientId']

    class LateFlush:
        now = 0
        drop = False

        def monotonic(self):
            return self.now

        def sleep(self, seconds):
            # Only this deadline is synthetic. Wait for the actual warning.
            engine.wait_for(client.state, lambda s: s.get('serverRestarting') is True, timeout=5)
            report['warning'] = True
            try:
                stale = daemon._sandbox_op('cancel_restart', '0' * 32)
            except RuntimeError:
                stale = {'ok': False}
            report['stale_rejected'] = stale.get('ok') is False
            if self.drop:
                client.cmd('coopdrop')
                engine.wait_for(client.state, lambda s: s['reconnecting'], timeout=3)
                report['dropped'] = True
            self.now = 21

    refusal = restart.prepare(cluster.shards, 'Diagnostic restart', 20, LateFlush())
    require(report.get('warning') and report.get('stale_rejected'), 'pending notice and stale refusal')
    require(refusal and 'expired' in refusal['error'] and not refusal['unconfirmed'], 'host cancellation')
    cleared = engine.wait_for(client.state, lambda s: s.get('serverRestarting') is False, timeout=5)
    require(cleared['clientId'] == initial and not cleared.get('serverRestartMessage')
            and cleared['state'] == 'joined' and not cleared['reconnecting']
            and cluster.shards[ZONE]['host'] is host, 'same connected guest and host after expiry')
    report['cancelled'] = True

    disconnected = LateFlush()
    disconnected.drop = True
    refusal = restart.prepare(cluster.shards, 'Diagnostic drop', 20, disconnected)
    require(report.get('dropped') and refusal and not refusal['unconfirmed']
            and 'expired' in refusal['error'], 'cancel while the guest is disconnected')
    _wait_epoch_ready(cluster, client, ZONE, 'k1', timeout=45)
    back = client.state()
    report['after_drop'] = {k: back[k] for k in ('hostRestartRejoins', 'reconnects', 'serverRestarting')}
    require(back['hostRestartRejoins'] == 0 and not back['serverRestarting']
            and back['reconnects'] > 0 and cluster.shards[ZONE]['host'] is host, 'ordinary rejoin after cancellation')
    report['ordinary_rejoin'] = True

    result = cluster.perform_rolling_update_restart(reason='Diagnostic retry', apply_update=False)
    require(result['ok'] and result['update_restarts'] == 1 and cluster.shards[ZONE]['host'] is not host,
            'saved and restarted without applying an update')
    _wait_epoch_ready(cluster, client, ZONE, 'k1', timeout=65)
    state = client.state()
    online = cluster.shards[ZONE]['host'].state('netstatus')['clients']
    report['after_retry'] = {k: state[k] for k in ('hostRestartRejoins', 'reconnects', 'serverRestarting')}
    require(state['hostRestartRejoins'] == 1 and not state['serverRestarting']
            and len(online) == 1 and online[0]['guest']['name'] == NAME, 'automatic rejoin on retry')
    report['rejoined'] = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--lab', type=Path, required=True)
    lab = parser.parse_args().lab.resolve()
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    os.environ['KOTOR_KEEP_TEST_ENGINES'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    run = lab / 'local/player2-engine-runs' / f'{stamp}-restart'
    run.mkdir(parents=True)
    print('Run', run.name, flush=True)
    binaries = engine.engine_set(lab)
    report = dict(engine=binaries['sha256'], passed=False)
    k1 = _build_isolated_game_dir(lab / 'test-install', run / 'iso-k1')
    k2 = _build_isolated_game_dir(lab / 'games/k2', run / 'iso-k2')
    port = engine.available_port(socket.SOCK_DGRAM)
    if 27000 <= port <= 27045:
        raise RuntimeError('Refusing play port')
    config = sandbox_server.SandboxServerConfig(
        port=port, zone_id=ZONE, bot_count=0, max_players=2, single_port_mux=False, galaxy_mode='combined',
        authoritative_vault=True, public_listing=False, auto_update_enabled=False, max_llm_calls_per_hour=0,
        council_enabled=False, council_max_llm_calls_per_hour=0,
    ).clean()
    cluster = sandbox_cluster.SandboxClusterCoordinator(
        lab, run / 'cluster', config, seed=335, loopback_only=True, isolated_runtime=True,
        game_dir=k1, k2_game_dir=k2)
    procs, logs, channels = [], [], []
    try:
        cluster.boot_gateway()
        directory = run / 'guest'
        engine.copy_runtime(binaries['join'], directory)
        _, client = _launch_combined_client(directory, k1, k2, NAME, f'127.0.0.1:{port}',
                                            directory, cluster, procs, logs, channels)
        state = engine.wait_for(client.state, lambda s: s.get('state') == 'joined', timeout=40)
        if not (state.get('guest') or {}).get('sent'):
            profile = ProfileStore(run / 'guest.json')
            profile.configure({'name': NAME})
            engine.create_guest(client, profile.snapshot())
        _wait_epoch_ready(cluster, client, ZONE, 'k1', timeout=60)
        exercise(cluster, client, report)
        report['passed'] = True
    finally:
        for channel in channels:
            try:
                channel.cmd('quit')
                channel.close()
            except (OSError, RuntimeError):
                pass
        try:
            cluster.shutdown()
        finally:
            for proc in procs:
                try:
                    proc.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(timeout=6)
            for log in logs:
                log.close()
        (run / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        print('Report', report, flush=True)


if __name__ == '__main__':
    main()
