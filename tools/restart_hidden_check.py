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


def _retry(cluster):
    return cluster.perform_rolling_update_restart(reason='Diagnostic retry', apply_update=False)


def _miss_shutdown(cluster, client, proc, directory, report):
    """Miss the final Bye and hold only our hidden guest through host tick catch-up."""
    import psutil
    import threading
    from unittest.mock import patch

    def token(shard):
        rows = shard['daemon']._sandbox_op('vault_export', NAME)['players']
        return next(p['token'] for p in rows if p['name'] == NAME)

    guest = psutil.Process(proc.pid)
    require(proc.poll() is None and guest.ppid() == os.getpid()
            and Path(guest.exe()).resolve() == (directory / 'engine.exe').resolve(), 'private child process')
    old = cluster.shards[ZONE]
    before = token(old)
    require(int(before) > 0, 'saved guest identity')
    send = old['host'].cmd
    recovery_needed = False

    def recover():
        if proc.poll() is None and guest.is_running():
            guest.resume()

    watchdog = threading.Timer(80, recover)

    def drop_before_shutdown(line):
        nonlocal recovery_needed
        if line == 'dedicated shutdown' and not recovery_needed:
            if not client.state()['serverRestarting']:
                raise RuntimeError('no warning')
            client.cmd('coopdrop')
            state = engine.wait_for(client.state, lambda s: s['reconnecting'], timeout=3)
            report['old_tick'] = state['appliedTick']
            if proc.poll() is not None or not guest.is_running() or guest.ppid() != os.getpid():
                raise RuntimeError('guest exited')
            watchdog.start()
            recovery_needed = True
            guest.suspend()
            report['suspended'] = guest.status() == psutil.STATUS_STOPPED
        return send(line)

    try:
        with patch.object(old['host'], 'cmd', side_effect=drop_before_shutdown):
            result = _retry(cluster)
        new = cluster.shards[ZONE]
        require(report.get('suspended') and result['ok'] and new is not old and old['proc'].poll() is not None,
                'host replaced while guest was disconnected')
        report['same_vault_token'] = before == token(new)
        state = engine.wait_for(new['host'].state, lambda s: s['tick'] > report['old_tick'] + 5, timeout=40)
        report['new_tick'] = state['tick']
        require(watchdog.is_alive() and guest.status() == psutil.STATUS_STOPPED
                and report['same_vault_token'] and report['old_tick'] > 0,
                'replacement host caught up with same token')
        return result
    finally:
        # If resume raises, leave the independent recovery timer armed.
        if recovery_needed:
            recover()
        watchdog.cancel()
        if watchdog.ident is not None:
            watchdog.join(timeout=2)


def exercise(cluster, client, report, loss_fixture=None):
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

    result = _miss_shutdown(cluster, client, *loss_fixture, report) if loss_fixture else _retry(cluster)
    require(result['ok'] and result['update_restarts'] == 1 and cluster.shards[ZONE]['host'] is not host,
            'saved and restarted without applying an update')
    _wait_epoch_ready(cluster, client, ZONE, 'k1', timeout=65)
    state = client.state()
    online = cluster.shards[ZONE]['host'].state('netstatus')['clients']
    report['after_retry'] = {k: state[k] for k in ('hostRestartRejoins', 'reconnects', 'serverRestarting')}
    require(state['hostRestartRejoins'] == 1 and not state['serverRestarting']
            and len(online) == 1 and online[0]['guest']['name'] == NAME, 'automatic rejoin on retry')
    report['rejoined'] = True
    # Repeated flags and a later ordinary drop must not count the same restart twice.
    client.cmd('coopdrop')
    engine.wait_for(client.state, lambda s: s['reconnecting'], timeout=3)
    _wait_epoch_ready(cluster, client, ZONE, 'k1', timeout=45)
    last = client.state()
    report['last_return'] = {k: last[k] for k in ('hostRestartRejoins', 'reconnects', 'serverRestarting')}
    print('Final return', report['last_return'], flush=True)
    require(last['hostRestartRejoins'] == 1 and last['reconnects'] > state['reconnects']
            and not last['serverRestarting'], 'subsequent ordinary return')
    report['subsequent_drop'] = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--lab', type=Path, required=True)
    parser.add_argument('--miss-shutdown', action='store_true', help='Drop during restart and delay rejoin')
    args = parser.parse_args()
    lab = args.lab.resolve()
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    os.environ['KOTOR_KEEP_TEST_ENGINES'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    run = lab / 'local/player2-engine-runs' / f'{stamp}-restart'
    run.mkdir(parents=True)
    print('Run', run.name, flush=True)
    binaries = engine.engine_set(lab)
    report = dict(engine=binaries['sha256'], missed_shutdown=args.miss_shutdown, passed=False)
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
        proc, client = _launch_combined_client(directory, k1, k2, NAME, f'127.0.0.1:{port}',
                                            directory, cluster, procs, logs, channels)
        state = engine.wait_for(client.state, lambda s: s.get('state') == 'joined', timeout=40)
        if not (state.get('guest') or {}).get('sent'):
            profile = ProfileStore(run / 'guest.json')
            profile.configure({'name': NAME})
            engine.create_guest(client, profile.snapshot())
        _wait_epoch_ready(cluster, client, ZONE, 'k1', timeout=60)
        exercise(cluster, client, report, (proc, directory) if args.miss_shutdown else None)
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
