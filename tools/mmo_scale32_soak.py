"""Live headless soak verification for SCALE-1 (32p zone cap + 64p/128p galaxy cap) and Null-RHI pacing.

Boots an isolated single-port-mux Combined K1+K2 Persistent Galaxy gateway configured for
``max_players=32`` and ``max_galaxy_players=64`` in ``tar_m02aa``, verifies mux sizing
(``ClusterUdpMux.max_sessions == 80``), gateway ``--coop-max-players 32`` CLI wiring, and
``server-status.json`` caps, then spawns up to ``--target-clients`` headless ``--nullrhi``
``engine.exe`` guests guarded by host free-RAM headroom (``>= --min-free-ram-mb``).
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time

import psutil

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / 'tools') not in sys.path:
    sys.path.insert(0, str(ROOT / 'tools'))

from kotor_player2 import (  # noqa: E402
    engine as eng_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
from kotor_player2.profile import ProfileStore  # noqa: E402
import scale_outcomes as evidence  # noqa: E402
import mmo_systematic_overhaul_harness as msys  # noqa: E402
from sandbox_client import build_client_args  # noqa: E402


def _pick_udp_port() -> int:
    for _ in range(32):
        port = eng_mod.available_port(socket.SOCK_DGRAM)
        if port not in range(27000, 27046):
            return int(port)
    raise RuntimeError('Failed to allocate isolated ephemeral UDP port outside 27000..27045.')


def _try_channel(port: int) -> eng_mod.Channel | None:
    try:
        return eng_mod.Channel(port, timeout=12)
    except Exception:
        return None


class _HeadroomStop(Exception):
    pass


def _engine_pids() -> tuple[list[int], int]:
    """Compatibility helper returning sorted live engine PIDs and count."""
    pids = sorted({pid for pid, _ in evidence.engine_ids()})
    return pids, len(pids)


def _guard_memory(stage, minimum):
    free = psutil.virtual_memory().available / (1024 * 1024)
    if free < minimum:
        raise _HeadroomStop(f'{stage}: free_ram_mb={free:.1f} < {minimum}')


def _summarize_ms(values: list[float]) -> dict:
    if not values:
        return dict(count=0, min_ms=0.0, p50_ms=0.0, p95_ms=0.0, max_ms=0.0)
    ordered = sorted(float(v) for v in values)
    n = len(ordered)
    p50 = ordered[n // 2]
    p95 = ordered[min(n - 1, int(round(0.95 * (n - 1))))]
    return dict(
        count=n,
        min_ms=round(ordered[0], 2),
        p50_ms=round(p50, 2),
        p95_ms=round(p95, 2),
        max_ms=round(ordered[-1], 2),
    )


def _proc_metrics(pid: int, cache: dict[int, psutil.Process]) -> dict:
    proc = cache.get(pid)
    if proc is None:
        proc = psutil.Process(pid)
        cache[pid] = proc
    try:
        cpu = round(proc.cpu_percent(interval=None), 1)
        rss_mb = round(proc.memory_info().rss / (1024.0 * 1024.0), 1)
        return dict(pid=pid, alive=proc.is_running(), cpu_pct=cpu, rss_mb=rss_mb)
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return dict(pid=pid, alive=False, cpu_pct=0.0, rss_mb=0.0)


def _sample_perf_window(ch: eng_mod.Channel) -> dict:
    try:
        raw = ch.cmd('perf window').get('output') or []
        return json.loads(''.join(raw)) if raw else {}
    except Exception as exc:
        return dict(error=str(exc))


def _client_specs(count: int) -> list[dict]:
    classes = ('soldier', 'scout', 'scoundrel')
    genders = ('male', 'female')
    return [
        dict(
            tag=f'p{idx:02d}',
            name=f'Pilot{idx:02d}',
            class_name=classes[(idx - 1) % len(classes)],
            gender=genders[(idx - 1) % len(genders)],
        )
        for idx in range(1, count + 1)
    ]


def _step_timed(cluster: sbx_clu.SandboxClusterCoordinator, latencies: list[float]) -> None:
    t0 = time.perf_counter()
    cluster.step_all()
    latencies.append((time.perf_counter() - t0) * 1000.0)


def main() -> int:
    ap = argparse.ArgumentParser(description='SCALE-1 Persistent Galaxy 32p/zone + 64p/galaxy live headless soak.')
    ap.add_argument('--target-clients', type=int, default=16, help='Maximum headless --nullrhi guests to connect (1..32).')
    ap.add_argument('--wave-size', type=int, default=4, help='Clients launched per wave.')
    ap.add_argument('--soak-sec', type=float, default=8.0, help='Steady-state soak window in seconds.')
    ap.add_argument('--min-free-ram-mb', type=int, default=1200, help='Stop spawning extra clients if host free RAM drops below this MB.')
    ap.add_argument('--out', type=Path, default=None, help='Path for full run report JSON.')
    args = ap.parse_args()

    target_clients, wave_size = args.target_clients, args.wave_size
    if not 1 <= target_clients <= 32 or not 1 <= wave_size <= 8:
        ap.error('target must be 1..32 and wave size 1..8')
    if not math.isfinite(args.soak_sec) or args.soak_sec < 2 or args.min_free_ram_mb < 1200:
        ap.error('require at least two seconds and 1200 MB free RAM reserve')

    stamp = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')
    args.out = args.out or ROOT / 'local' / f'mmo_scale32_soak_{stamp}.json'
    evidence.start_report(args.out, 'zone')
    baseline = evidence.engine_ids()
    run_dir = ROOT / 'local' / 'player2-engine-runs' / f'scale32_soak_{stamp}'
    run_dir.mkdir(parents=True)
    cluster_dir = run_dir / 'cluster'

    report: dict = dict(
        started_utc=datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        target_clients=target_clients,
        wave_size=wave_size,
        soak_sec=float(args.soak_sec),
        min_free_ram_mb=int(args.min_free_ram_mb),
        mode='zone',
        scope='connection_only',
        baseline_engine_pids=sorted(pid for pid, _ in baseline),
        headroom_stop_reason='',
        checks={},
        errors=[],
    )

    cluster: sbx_clu.SandboxClusterCoordinator | None = None
    procs: list[subprocess.Popen] = []
    client_procs: dict[str, subprocess.Popen] = {}
    client_chans: dict[str, eng_mod.Channel] = {}
    channels: list[eng_mod.Channel] = []
    log_files: list = []
    cdirs: list[Path] = []
    proc_cache: dict[int, psutil.Process] = {}

    joined_clients: list[dict] = []
    samples: list[dict] = []
    report.update(joined_clients=joined_clients, samples=samples)
    try:
        _guard_memory('before gateway', args.min_free_ram_mb)
        eset = eng_mod.engine_set(ROOT)
        iso_k1 = msys._build_isolated_game_dir(ROOT / 'test-install', run_dir / 'iso_k1')
        iso_k2 = msys._build_isolated_game_dir(ROOT / 'games' / 'k2', run_dir / 'iso_k2')

        gw_port = _pick_udp_port()
        cfg = sbx_srv.SandboxServerConfig(
            server_name='Persistent Galaxy 32p Soak',
            port=gw_port,
            max_players=32,
            max_galaxy_players=64,
            shard_port_span=32,
            single_port_mux=True,
            galaxy_mode='combined',
            zone_id='tar_m02aa',
            bot_count=0,
            council_enabled=False, max_llm_calls_per_hour=0, council_max_llm_calls_per_hour=0,
            public_listing=False,
        ).clean()
        assert cfg.max_players == 32, f'Expected cfg.max_players=32, got {cfg.max_players}'
        assert cfg.max_galaxy_players == 64, f'Expected cfg.max_galaxy_players=64, got {cfg.max_galaxy_players}'

        t_boot0 = time.monotonic()
        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT,
            cluster_dir,
            cfg,
            seed=777,
            loopback_only=True,
            isolated_runtime=True,
            game_dir=iso_k1,
            k2_game_dir=iso_k2,
        )
        gw = cluster.boot_gateway()
        gw_boot_sec = round(time.monotonic() - t_boot0, 2)
        gw_host: eng_mod.Channel = gw['host']
        gw_proc = gw.get('proc') or cluster.shards['tar_m02aa']['proc']
        gw_pid = int(gw_proc.pid)

        assert cluster._udp_mux is not None, 'Single-port UDP mux did not initialize'
        mux_max_sessions = int(cluster._udp_mux.max_sessions)
        assert mux_max_sessions == 80, f'Expected ClusterUdpMux.max_sessions=80, got {mux_max_sessions}'
        cluster._udp_mux.max_sessions_per_ip = max(40, target_clients + 8)
        cluster._udp_mux.max_pps_per_ip = 8000

        gw_cmdline = psutil.Process(gw_pid).cmdline()
        has_max_32_flag = any(
            gw_cmdline[idx] == '--coop-max-players' and idx + 1 < len(gw_cmdline) and gw_cmdline[idx + 1] == '32'
            for idx in range(len(gw_cmdline))
        )
        assert has_max_32_flag, f'Gateway cmdline missing --coop-max-players 32: {gw_cmdline}'

        init_status = gw_host.state('netstatus')
        assert init_status.get('role') == 'host', f'Unexpected gateway role: {init_status}'
        assert init_status.get('mode') == 'free', f'Unexpected gateway mode: {init_status}'

        report['checks'].update(
            gw_boot_sec=gw_boot_sec,
            gw_pid=gw_pid,
            gw_cmdline_has_coop_max_players_32=has_max_32_flag,
            mux_max_sessions=mux_max_sessions,
            mux_max_sessions_per_ip=int(cluster._udp_mux.max_sessions_per_ip),
        )
        print(
            f'[GATEWAY READY] port={gw_port} boot={gw_boot_sec}s mux_max_sessions={mux_max_sessions} '
            f'--coop-max-players=32=True',
            flush=True,
        )

        # Prime psutil CPU meters cleanly
        psutil.cpu_percent(interval=None)
        _proc_metrics(gw_pid, proc_cache)

        specs = _client_specs(target_clients)
        addr = f'127.0.0.1:{gw_port}'
        step_latencies: list[float] = []

        for wave_start in range(0, len(specs), wave_size):
            batch = specs[wave_start:wave_start + wave_size]
            pending: dict[str, dict] = {}
            t_wave0 = time.monotonic()

            for sp in batch:
                _guard_memory(f"before_{sp['tag']}", args.min_free_ram_mb)
                cd = run_dir / sp['tag']
                eng_mod.copy_runtime(eset['join'], cd)
                cdirs.append(cd)
                cport = eng_mod.available_port(socket.SOCK_STREAM)
                cmd = build_client_args(
                    cd / 'engine.exe',
                    iso_k1,
                    sp['name'],
                    addr,
                    visible=False,
                    control_port=cport,
                    resolution='800x600',
                    display_mode='borderless',
                    galaxy_mode='combined',
                    start_zone='tar_m02aa',
                    k1_dir=iso_k1,
                    k2_dir=iso_k2,
                )
                if '--nullrhi' not in cmd:
                    cmd.append('--nullrhi')

                clog = (run_dir / f"{sp['tag']}_client.log").open('ab')
                log_files.append(clog)
                t_spawn = time.monotonic()
                _guard_memory('launch', args.min_free_ram_mb)
                proc = subprocess.Popen(
                    cmd,
                    cwd=str(cd),
                    stdout=clog,
                    stderr=subprocess.STDOUT,
                    env=dict(os.environ, REONE_COOP_LOOPBACK='1'),
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                )
                procs.append(proc)
                client_procs[sp['name']] = proc
                _proc_metrics(int(proc.pid), proc_cache)
                pending[sp['name']] = dict(
                    spec=sp, cport=cport, proc=proc, ch=None,
                    guest_sent=False, ready=False, t_spawn=t_spawn, join_sec=None,
                )
                stagger_until = time.monotonic() + 0.9
                while time.monotonic() < stagger_until:
                    _step_timed(cluster, step_latencies)
                    time.sleep(0.15)

            if not pending:
                break

            wave_deadline = t_wave0 + 120.0
            while time.monotonic() < wave_deadline:
                _guard_memory('joining', args.min_free_ram_mb)
                _step_timed(cluster, step_latencies)
                all_done = True
                for cname, item in pending.items():
                    if item['ready']:
                        continue
                    all_done = False
                    if item['proc'].poll() is not None:
                        raise RuntimeError(f"Client {cname} exited prematurely with code {item['proc'].returncode}")
                    if item['ch'] is None:
                        item['ch'] = _try_channel(item['cport'])
                        if item['ch'] is not None:
                            channels.append(item['ch'])
                            client_chans[cname] = item['ch']
                        continue
                    ch = item['ch']
                    try:
                        st = ch.state() or {}
                        if st.get('state') == 'joined' and not item['guest_sent']:
                            if not (st.get('guest') or {}).get('sent'):
                                prof = ProfileStore(run_dir / f"prof_{item['spec']['tag']}.json")
                                prio = list(prof.snapshot()['build']['skill_priority'])
                                prof.configure({
                                    'name': cname,
                                    'build': {
                                        'class_name': item['spec']['class_name'],
                                        'gender': item['spec']['gender'],
                                        'skill_priority': prio,
                                    },
                                })
                                eng_mod.create_guest(ch, prof.snapshot())
                            item['guest_sent'] = True
                        ds = ch.state('dumpstate') or {}
                    except RuntimeError:
                        continue
                    mod = str(ds.get('module') or '').strip().lower()
                    gid = str(ds.get('game_id') or '').strip().lower()
                    slot = st.get('slot') or {}
                    if (
                        mod == 'tar_m02aa'
                        and gid == 'k1'
                        and st.get('state') == 'joined'
                        and st.get('loaded')
                        and (st.get('sheet') or {}).get('valid')
                        and slot.get('status') == 'guest'
                        and int(slot.get('id') or 0) > 0
                        and ds.get('screen') == 'in_game'
                    ):
                        item['ready'] = True
                        item['join_sec'] = round(time.monotonic() - item['t_spawn'], 2)
                if all_done:
                    break
                time.sleep(0.15)

            not_ready = [cname for cname, item in pending.items() if not item['ready']]
            if not_ready:
                raise TimeoutError(f'Clients failed to join tar_m02aa within wave timeout: {not_ready}')

            for cname, item in pending.items():
                joined_clients.append(dict(name=cname, tag=item['spec']['tag'], join_sec=item['join_sec']))
            free_now = round(psutil.virtual_memory().available / (1024.0 * 1024.0), 1)
            print(
                f"[WAVE JOINED] total={len(joined_clients)}/{target_clients} free_ram_mb={free_now}",
                flush=True,
            )

        _guard_memory('before soak', args.min_free_ram_mb)

        # Reset perf counters right before measured soak window
        for ch in [gw_host] + list(client_chans.values())[:1]:
            try:
                ch.cmd('perf reset')
            except Exception:
                pass

        soak_latencies: list[float] = []
        start = next_sample = time.monotonic()
        soak_deadline = float("inf")
        while True:
            _guard_memory('during soak', args.min_free_ram_mb)
            _step_timed(cluster, soak_latencies)
            now = time.monotonic()
            if now >= next_sample or now >= soak_deadline:
                hosts = {evidence.GATEWAY: evidence.roster(gw_host.state('netstatus'))}
                gw_m = _proc_metrics(gw_pid, proc_cache)
                cli_ms = [_proc_metrics(int(p.pid), proc_cache) for p in client_procs.values()]
                vm = psutil.virtual_memory()
                measured = time.monotonic()
                if not samples:
                    start = measured
                    soak_deadline = start + args.soak_sec
                samples.append(dict(
                    ticks=evidence.tick_sample(cluster),
                    elapsed_sec=measured - start,
                    hosts=hosts,
                    hosts_alive=gw_m['alive'],
                    host_cpu_pct=round(psutil.cpu_percent(interval=None), 1),
                    host_free_ram_mb=round(vm.available / (1024.0 * 1024.0), 1),
                    gw_rss_mb=gw_m['rss_mb'],
                    gw_cpu_pct=gw_m['cpu_pct'],
                    clients_alive=sum(1 for m in cli_ms if m['alive']),
                    clients_total_rss_mb=round(sum(m['rss_mb'] for m in cli_ms), 1),
                    clients_avg_rss_mb=round(sum(m['rss_mb'] for m in cli_ms) / max(1, len(cli_ms)), 1),
                    clients_avg_cpu_pct=round(sum(m['cpu_pct'] for m in cli_ms) / max(1, len(cli_ms)), 1),
                    packets_dropped=int(cluster._udp_mux.packets_dropped),
                ))
                if now >= soak_deadline:
                    break
                next_sample = now + 1.0
            time.sleep(0.12)

        final_netstatus = gw_host.state('netstatus')
        gw_perf = _sample_perf_window(gw_host)
        sample_client_name = joined_clients[0]['name']
        sample_client_perf = _sample_perf_window(client_chans[sample_client_name])

        status_file = cluster_dir / 'server-status.json'
        assert status_file.is_file(), f'Missing {status_file}'
        server_status = json.loads(status_file.read_text(encoding='utf-8'))
        assert int(server_status.get('max_players', -1)) == 32, server_status
        assert int(server_status.get('max_galaxy_players', -1)) == 64, server_status

        dropped = int(cluster._udp_mux.packets_dropped)
        last_sample = samples[-1] if samples else {}
        report.update(
            connected_clients=len(joined_clients),
            joined_clients=joined_clients,
            join_step_all=_summarize_ms(step_latencies),
            soak_step_all=_summarize_ms(soak_latencies),
            samples=samples,
            last_sample=last_sample,
            netstatus_summary=dict(
                hosts={evidence.GATEWAY: evidence.roster(final_netstatus)},
                role=final_netstatus.get('role'),
                mode=final_netstatus.get('mode'),
                players=final_netstatus.get('players'),
                client_count=len(final_netstatus.get('clients') or []),
                guest_records=final_netstatus.get('guestRecords'),
                traffic=final_netstatus.get('traffic') or {},
            ),
            server_status_caps=dict(
                max_players=server_status.get('max_players'),
                max_galaxy_players=server_status.get('max_galaxy_players'),
                players=[row['name'] for row in server_status['players']],
            ),
            gateway_perf=gw_perf,
            sample_client_perf=dict(client=sample_client_name, perf=sample_client_perf),
            packets_dropped=dropped,
        )
    except _HeadroomStop as exc:
        report['headroom_stop_reason'] = str(exc)
        print(f'[HEADROOM STOP] {exc}', flush=True)
    except KeyboardInterrupt:
        report['headroom_stop_reason'] = 'cancelled'
    except Exception as exc:
        report['errors'].append(f'{type(exc).__name__}: {exc}')
        print(f'[ERROR] {type(exc).__name__}: {exc}', flush=True)
    finally:
        for ch in list(channels):
            for fn in (lambda c=ch: c.cmd('quit'), lambda c=ch: c.close()):
                try:
                    fn()
                except Exception:
                    pass
        if cluster is not None:
            try:
                cluster.shutdown()
            except Exception as exc:
                report['errors'].append(f'cluster.shutdown: {exc}')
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
        # Remove only regular copied client runtime dirs (never call rmtree on iso_k1/iso_k2 junctions!)
        for cd in cdirs:
            try:
                shutil.rmtree(cd, ignore_errors=True)
            except Exception:
                pass

    time.sleep(0.8)
    if cluster is not None and cluster.recent_errors:
        report['errors'].append('coordinator recorded an error')
    report['joined_count'] = len(joined_clients)
    try:
        remaining = evidence.engine_ids() - baseline
        report['post_stray_new_engine_pids'] = sorted(pid for pid, _ in remaining)
        orphan_count = len(remaining)
    except (psutil.Error, OSError):
        orphan_count = None
    report['orphan_engine_count'] = orphan_count
    report.update(evidence.outcome('zone', report))
    result = evidence.finish_report(args.out, report)
    ls = report.get('last_sample') or {}
    print(
        f"SOAK_DONE status={report['status']} report={args.out.name} all_passed={report['all_passed']} connected={report.get('connected_clients', 0)}/{target_clients} "
        f"dropped={report.get('packets_dropped')} gw_rss={ls.get('gw_rss_mb')}MB "
        f"cli_avg_rss={ls.get('clients_avg_rss_mb')}MB cli_avg_cpu={ls.get('clients_avg_cpu_pct')}% "
        f"step_p95={report.get('soak_step_all', {}).get('p95_ms')}ms orphans={orphan_count}",
        flush=True,
    )
    return result


if __name__ == '__main__':
    rc = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(rc)
