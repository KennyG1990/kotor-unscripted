"""Full-Scale Multi-Client, Multi-Zone Cluster Load & Telemetry Benchmark.

Runs an isolated, memory-guarded Combined K1+K2 scaling sweep (`visible=False`,
ephemeral UDP port != 27015, `REONE_COOP_LOOPBACK=1`) on the local host:
  Phase 0: Host idle CPU / RAM / RTX GPU baseline (3s)
  Phase 1: Single idle Gateway shard (`tar_m02aa`, Combined K1+K2, 0 clients, 8s)
  Phase 2: Gateway density ramp via `ClusterUdpMux` (1 -> 4 -> 8 clients @ 800x600)
  Phase 3: Multi-zone concurrent cold-boot storm (6 shards active: 4 K1 + 2 K2)
  Phase 4: Full-scale active combat (Lv-50 Darth Malak) + cross-shard soak (25s)
           with `cProfile` on `step_all()`, per-verb IPC timing, & C++ `perf window`
  Phase 5: Return-wave churn to Gateway, empty-shard hibernation (`idle_shard_ttl_sec=30`),
           and post-hibernation RAM/VRAM recovery measurement

Use fresh paths under local/ by default. Keep prior evidence intact. Missing GPU
telemetry, an interrupted run or unknown process cleanup cannot yield a pass.
"""
from __future__ import annotations

import argparse
import cProfile
from collections import defaultdict
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import pstats
import re
import socket
import statistics
import subprocess
import sys
import time

import psutil

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT, ROOT / 'tools'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from kotor_player2 import (  # noqa: E402
    engine as eng_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
from kotor_player2.profile import ProfileStore  # noqa: E402
import scale_outcomes as evidence  # noqa: E402
import mmo_systematic_overhaul_harness as msys  # noqa: E402
from sandbox_client import build_client_args  # noqa: E402

CLIENT_SPECS = [
    dict(tag='c1', name='LoadHero01', class_name='soldier', gender='female', target_zone='tar_m02aa', target_mod='tar_m02aa', target_game='k1'),
    dict(tag='c2', name='LoadHero02', class_name='scout', gender='male', target_zone='danm13', target_mod='danm13', target_game='k1'),
    dict(tag='c3', name='LoadHero03', class_name='scoundrel', gender='female', target_zone='manm26aa', target_mod='manm26aa', target_game='k1'),
    dict(tag='c4', name='LoadHero04', class_name='soldier', gender='male', target_zone='301nar', target_mod='301nar', target_game='k2'),
    dict(tag='c5', name='LoadHero05', class_name='scout', gender='female', target_zone='301nar', target_mod='301nar', target_game='k2'),
    dict(tag='c6', name='LoadHero06', class_name='scoundrel', gender='male', target_zone='501ond', target_mod='501ond', target_game='k2'),
    dict(tag='c7', name='LoadHero07', class_name='soldier', gender='female', target_zone='raid_star_forge', target_mod='sta_m45ad', target_game='k1'),
    dict(tag='c8', name='LoadHero08', class_name='scout', gender='male', target_zone='raid_star_forge', target_mod='sta_m45ad', target_game='k1'),
]

MULTIZONE_CLIENT_SPECS = [
    dict(tag='c1', name='LoadHero01', class_name='soldier', gender='female', target_zone='301nar', target_mod='301nar', target_game='k2'),
    dict(tag='c2', name='LoadHero02', class_name='scout', gender='male', target_zone='raid_star_forge', target_mod='sta_m45ad', target_game='k1'),
]

SERVER_SCALE_WAVES = evidence.SERVER_WAVES


def _pick_udp_port() -> int:
    port = eng_mod.available_port(socket.SOCK_DGRAM)
    while 27000 <= port <= 27045:
        port = eng_mod.available_port(socket.SOCK_DGRAM)
    return port


def _sanitize_value(obj):
    if isinstance(obj, dict):
        return {str(k): _sanitize_value(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_value(v) for v in obj]
    if isinstance(obj, str):
        text = eng_mod._scrub_error_text(obj) if hasattr(eng_mod, '_scrub_error_text') else obj
        text = text.replace(str(ROOT), '<repo>')
        text = re.sub(r'[A-Za-z]:\\[^\s"\'\}\]<>]+', '<path>', text)
        return text
    return obj


def _finish_run(path, report, baseline, stop):
    time.sleep(0.8)
    try:
        count = len(evidence.engine_ids() - baseline)
    except (psutil.Error, OSError):
        count = None
    report.update(orphan_engine_count=count, safety_stop_reason=stop)
    report.update(evidence.outcome(report['mode'], report))
    result = evidence.finish_report(path, _sanitize_value(report))
    print(f"{report['mode']} status={report['status']} stop={stop!r} orphans={count} -> {path.name}", flush=True)
    return result


def _try_channel(port: int):
    try:
        return eng_mod.Channel(port)
    except (OSError, RuntimeError):
        return None


def _summarize_ms(samples: list[float]) -> dict:
    if not samples:
        return dict(count=0, min_ms=0.0, p50_ms=0.0, p95_ms=0.0, p99_ms=0.0, max_ms=0.0, avg_ms=0.0)
    ordered = sorted(float(x) for x in samples)
    n = len(ordered)
    def pct(p: float) -> float:
        idx = min(n - 1, max(0, int(round(p * (n - 1)))))
        return round(ordered[idx], 2)
    return dict(
        count=n,
        min_ms=round(ordered[0], 2),
        p50_ms=pct(0.50),
        p95_ms=pct(0.95),
        p99_ms=pct(0.99),
        max_ms=round(ordered[-1], 2),
        avg_ms=round(statistics.fmean(ordered), 2),
    )


class _IpcProfiler:
    """Thread-safe monkeypatch wrapper around `Channel.cmd` counting per-verb calls & ms."""

    def __init__(self):
        self._orig_cmd = eng_mod.Channel.cmd
        self.phase = 'init'
        self.stats = defaultdict(lambda: defaultdict(lambda: [0, 0.0, 0.0]))  # phase -> verb -> [count, total_ms, max_ms]

    @staticmethod
    def _verb(command: str) -> str:
        parts = str(command or '').strip().split()
        if not parts:
            return 'empty'
        if parts[0] == 'coopsandbox' and len(parts) >= 2:
            return f'coopsandbox:{parts[1]}'
        if parts[0] == 'dedicated' and len(parts) >= 2:
            return f'dedicated:{parts[1]}'
        return parts[0]

    def install(self):
        profiler = self
        orig = self._orig_cmd

        def wrapped(ch_self, command):
            t0 = time.perf_counter()
            try:
                return orig(ch_self, command)
            finally:
                dt_ms = (time.perf_counter() - t0) * 1000.0
                rec = profiler.stats[profiler.phase][profiler._verb(command)]
                rec[0] += 1
                rec[1] += dt_ms
                if dt_ms > rec[2]:
                    rec[2] = dt_ms

        eng_mod.Channel.cmd = wrapped

    def uninstall(self):
        eng_mod.Channel.cmd = self._orig_cmd

    def snapshot_phase(self, phase: str) -> dict:
        rows = {}
        total_calls = 0
        total_ms = 0.0
        for verb, (cnt, tot, mx) in sorted(self.stats.get(phase, {}).items(), key=lambda kv: kv[1][1], reverse=True):
            total_calls += cnt
            total_ms += tot
            rows[verb] = dict(
                calls=cnt,
                total_ms=round(tot, 2),
                avg_ms=round(tot / max(1, cnt), 3),
                max_ms=round(mx, 2),
            )
        return dict(total_calls=total_calls, total_ms=round(total_ms, 2), by_verb=rows)


def _mux_metrics(cluster) -> dict:
    mux = getattr(cluster, '_udp_mux', None)
    if mux is None:
        return {}
    with mux._lock:
        sessions = len(mux._sessions)
    return dict(
        sessions=sessions,
        packets_forwarded=int(mux.packets_forwarded),
        packets_dropped=int(mux.packets_dropped),
        transfer_matches=int(mux.transfer_matches),
        transfer_mismatches=int(mux.transfer_mismatches),
    )


def _sample_nvidia_gpu() -> dict:
    try:
        res = subprocess.run(
            [
                'nvidia-smi',
                '--query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu,utilization.memory,temperature.gpu',
                '--format=csv,noheader,nounits',
            ],
            capture_output=True, text=True, timeout=4.0, check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            parts = [p.strip() for p in res.stdout.strip().splitlines()[0].split(',')]
            if len(parts) >= 7:
                return dict(
                    name=parts[0],
                    vram_total_mib=int(float(parts[1])),
                    vram_used_mib=int(float(parts[2])),
                    vram_free_mib=int(float(parts[3])),
                    gpu_util_pct=int(float(parts[4])),
                    mem_ctrl_util_pct=int(float(parts[5])),
                    temp_c=int(float(parts[6])),
                )
    except Exception:
        pass
    return {}


def _sample_per_pid_vram_mb(pids: list[int]) -> dict[int, float]:
    if os.name != 'nt' or not pids:
        return {}
    pid_set = set(int(p) for p in pids if p)
    try:
        res = subprocess.run(
            [
                'powershell', '-NoProfile', '-Command',
                "(Get-Counter '\\GPU Process Memory(*)\\Dedicated Usage' -ErrorAction SilentlyContinue).CounterSamples | ForEach-Object { \"$($_.InstanceName)|$([math]::Round($_.CookedValue/1MB,2))\" }",
            ],
            capture_output=True, text=True, timeout=6.0, check=False,
        )
        out: dict[int, float] = {}
        pat = re.compile(r'^pid_(\d+)_')
        for ln in res.stdout.splitlines():
            if '|' not in ln:
                continue
            inst, val_s = ln.rsplit('|', 1)
            m = pat.match(inst.strip())
            if m:
                pid = int(m.group(1))
                if pid in pid_set:
                    out[pid] = round(out.get(pid, 0.0) + float(val_s), 2)
        return out
    except Exception:
        return {}


def _sample_host_and_gpu(proc_cache: dict[int, psutil.Process], shard_pids: dict[str, int], client_pids: dict[str, int], reserve) -> dict:
    vm = psutil.virtual_memory()
    gpu = _sample_nvidia_gpu()
    _require_reserve(reserve, vm, gpu)
    per_core = psutil.cpu_percent(interval=None, percpu=True)
    host_cpu = round(statistics.fmean(per_core), 1) if per_core else psutil.cpu_percent(interval=None)
    max_core = round(max(per_core), 1) if per_core else 0.0

    def read_proc(pid: int) -> dict | None:
        if not pid:
            return None
        pr = proc_cache.get(pid)
        if pr is None:
            try:
                pr = psutil.Process(pid)
                pr.cpu_percent(interval=None)
                proc_cache[pid] = pr
            except psutil.Error:
                return None
        try:
            if not pr.is_running():
                return None
            with pr.oneshot():
                cpu = round(pr.cpu_percent(interval=None), 1)
                mi = pr.memory_info()
                rss_mb = round(mi.rss / (1024 * 1024), 1)
                try:
                    uss_mb = round(pr.memory_full_info().uss / (1024 * 1024), 1)
                except psutil.Error:
                    uss_mb = rss_mb
                threads = int(pr.num_threads())
                handles = int(pr.num_handles()) if hasattr(pr, 'num_handles') else 0
                try:
                    io = pr.io_counters()
                    io_read_mb = round(io.read_bytes / (1024 * 1024), 2)
                    io_write_mb = round(io.write_bytes / (1024 * 1024), 2)
                except psutil.Error:
                    io_read_mb, io_write_mb = 0.0, 0.0
            return dict(
                pid=pid, cpu_pct=cpu, rss_mb=rss_mb, uss_mb=uss_mb,
                threads=threads, handles=handles, io_read_mb=io_read_mb, io_write_mb=io_write_mb,
            )
        except psutil.Error:
            return None

    shards_m = {}
    for zid, pid in shard_pids.items():
        m = read_proc(pid)
        if m:
            shards_m[zid] = m
    clients_m = {}
    for cname, pid in client_pids.items():
        m = read_proc(pid)
        if m:
            clients_m[cname] = m
    coord_m = read_proc(os.getpid())

    return dict(
        ts=round(time.monotonic(), 2),
        host=dict(
            cpu_pct=host_cpu,
            max_core_pct=max_core,
            ram_total_mb=round(vm.total / (1024 * 1024), 1),
            ram_used_mb=round((vm.total - vm.available) / (1024 * 1024), 1),
            ram_free_mb=round(vm.available / (1024 * 1024), 1),
        ),
        gpu=gpu,
        coordinator=coord_m or {},
        shards=shards_m,
        clients=clients_m,
    )


class _HeadroomStop(Exception):
    pass


def _require_reserve(reserve, vm=None, gpu=None):
    ram, vram = reserve
    available = (vm or psutil.virtual_memory()).available / (1024 * 1024)
    if available < ram:
        raise _HeadroomStop(f'free RAM {available:.1f} MB below {ram}')
    free = (_sample_nvidia_gpu() if gpu is None else gpu).get('vram_free_mib')
    if free is None:
        raise _HeadroomStop('GPU memory reading unavailable')
    if free < vram:
        raise _HeadroomStop(f'free VRAM {free} MiB below {vram}')


def _sample_engine_perf(ch: eng_mod.Channel, reset_after: bool = False) -> dict:
    try:
        raw = ch.cmd('perf window').get('output') or []
        data = json.loads(''.join(raw)) if raw else {}
        if reset_after:
            ch.cmd('perf reset')
        return data
    except Exception as exc:
        return dict(error=str(exc))


def _reset_all_perf(channels_iter):
    for ch in channels_iter:
        if ch is None:
            continue
        try:
            ch.cmd('perf reset')
        except Exception:
            pass


def _attach_per_pid_vram(snapshot: dict) -> dict:
    pids = []
    for rec in (snapshot.get('shards') or {}).values():
        pids.append(rec.get('pid'))
    for rec in (snapshot.get('clients') or {}).values():
        pids.append(rec.get('pid'))
    vram_map = _sample_per_pid_vram_mb(pids)
    for rec in (snapshot.get('shards') or {}).values():
        rec['vram_mb'] = vram_map.get(rec.get('pid'), 0.0)
    for rec in (snapshot.get('clients') or {}).values():
        rec['vram_mb'] = vram_map.get(rec.get('pid'), 0.0)
    return snapshot


def _step_once_timed(cluster, latencies: list[float], prof: cProfile.Profile | None = None):
    t0 = time.perf_counter()
    if prof is not None:
        prof.enable()
    try:
        cluster.step_all()
    finally:
        if prof is not None:
            prof.disable()
    latencies.append((time.perf_counter() - t0) * 1000.0)


def _sample_window(
    cluster,
    seconds: float,
    proc_cache: dict,
    client_procs: dict[str, subprocess.Popen],
    reserve,
    *,
    prof: cProfile.Profile | None = None,
    periodic_fn=None,
) -> tuple[list[float], list[dict]]:
    step_ms: list[float] = []
    samples: list[dict] = []
    start = next_sys = time.monotonic()
    deadline = float("inf")
    next_periodic = time.monotonic() + 2.5
    while True:
        _step_once_timed(cluster, step_ms, prof=prof)
        now = time.monotonic()
        if periodic_fn is not None and now >= next_periodic:
            periodic_fn(now)
            next_periodic = now + 3.5
        if now >= next_sys or now >= deadline:
            hosts = {zid: evidence.roster(sh['host'].state('netstatus')) for zid, sh in cluster.shards.items()}
            shard_pids = {zid: sh['proc'].pid for zid, sh in cluster.shards.items() if sh['proc'].poll() is None}
            client_pids = {name: p.pid for name, p in client_procs.items() if p.poll() is None}
            measured = time.monotonic()
            if not samples:
                start = measured
                deadline = start + seconds
            obs = dict(hosts=hosts, elapsed_sec=measured - start, ticks=evidence.tick_sample(cluster),
                       hosts_alive=len(shard_pids) == len(hosts), clients_alive=len(client_pids))
            sample = _sample_host_and_gpu(proc_cache, shard_pids, client_pids, reserve)
            sample['observation'] = obs
            samples.append(sample)
            if now >= deadline:
                break
            next_sys = now + 1.0
        time.sleep(0.12)
    return step_ms, samples


def _launch_batch_clients(
    specs: list[dict],
    cdirs: dict[str, Path],
    iso_k1: Path,
    iso_k2: Path,
    addr: str,
    run_dir: Path,
    cluster,
    procs: list,
    log_files: list,
    channels: list,
    client_procs: dict[str, subprocess.Popen],
    client_chans: dict[str, eng_mod.Channel],
    step_latencies: list[float],
    reserve,
) -> dict[str, dict]:
    pending = {}
    t_batch0 = time.monotonic()
    for sp in specs:
        cname = sp['name']
        cdir = cdirs[cname]
        cport = eng_mod.available_port(socket.SOCK_STREAM)
        cmd = build_client_args(
            cdir / 'engine.exe',
            iso_k1,
            cname,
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
        log_path = run_dir / f'{sp["tag"]}_client.log'
        clog = log_path.open('ab')
        log_files.append(clog)
        _require_reserve(reserve)
        t_spawn = time.monotonic()
        proc = subprocess.Popen(
            cmd, cwd=str(cdir), stdout=clog, stderr=subprocess.STDOUT,
            env=dict(os.environ, REONE_COOP_LOOPBACK='1'),
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        procs.append(proc)
        client_procs[cname] = proc
        pending[cname] = dict(
            spec=sp, cport=cport, proc=proc, ch=None,
            guest_sent=False, ready=False, t_spawn=t_spawn, join_sec=None,
        )
        # Brief 1.1s stagger so processes don't slam disk identically while overlapping initialization
        stagger_until = time.monotonic() + 1.1
        while time.monotonic() < stagger_until:
            _step_once_timed(cluster, step_latencies)
            time.sleep(0.15)

    deadline = t_batch0 + 110.0
    while time.monotonic() < deadline:
        _step_once_timed(cluster, step_latencies)
        all_done = True
        for cname, item in pending.items():
            if item['ready']:
                continue
            all_done = False
            if item['proc'].poll() is not None:
                raise RuntimeError(f'Client {cname} exited prematurely with code {item["proc"].returncode}')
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
                        prof = ProfileStore(run_dir / f'prof_{item["spec"]["tag"]}.json')
                        prio = list(prof.snapshot()['build']['skill_priority'])
                        prof.configure({
                            'name': cname,
                            'build': {'class_name': item['spec']['class_name'], 'gender': item['spec']['gender'], 'skill_priority': prio},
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
            return {cname: dict(join_sec=it['join_sec']) for cname, it in pending.items()}
        time.sleep(0.18)

    not_ready = [k for k, v in pending.items() if not v['ready']]
    raise TimeoutError(f'Clients did not finish joining tar_m02aa within timeout: {not_ready}')


def _wait_all_transfers(
    cluster,
    targets: dict[str, tuple[eng_mod.Channel, str, str]],
    proc_cache: dict,
    client_procs: dict[str, subprocess.Popen],
    t_req: float,
    reserve,
    timeout: float = 120.0,
) -> dict:
    done_sec: dict[str, float] = {}
    step_ms: list[float] = []
    sys_samples: list[dict] = []
    next_sys = time.monotonic() + 0.1
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        _step_once_timed(cluster, step_ms)
        now = time.monotonic()
        if now >= next_sys:
            shard_pids = {
                zid: int(sh['proc'].pid)
                for zid, sh in cluster.shards.items()
                if sh.get('proc') is not None
            }
            client_pids = {
                name: int(p.pid)
                for name, p in client_procs.items()
                if p.poll() is None
            }
            sys_samples.append(_sample_host_and_gpu(proc_cache, shard_pids, client_pids, reserve))
            next_sys = now + 1.0
        pending = False
        for cname, (ch, exp_mod, exp_game) in targets.items():
            if cname in done_sec:
                continue
            pending = True
            try:
                st = ch.state() or {}
                ds = ch.state('dumpstate') or {}
            except RuntimeError:
                continue
            mod = str(ds.get('module') or '').strip().lower()
            gid = str(ds.get('game_id') or '').strip().lower()
            slot = st.get('slot') or {}
            if (
                mod == exp_mod.lower()
                and gid == exp_game.lower()
                and st.get('state') == 'joined'
                and st.get('loaded')
                and (st.get('sheet') or {}).get('valid')
                and slot.get('status') == 'guest'
                and int(slot.get('id') or 0) > 0
                and ds.get('screen') == 'in_game'
            ):
                done_sec[cname] = round(time.monotonic() - t_req, 2)
        if not pending:
            return dict(arrivals_sec=done_sec, step_ms=step_ms, samples=sys_samples)
        time.sleep(0.16)
    missing = [k for k in targets if k not in done_sec]
    raise TimeoutError(f'Timed out waiting for multi-zone arrivals: missing={missing}, done={done_sec}')


def _client_info(host_ch: eng_mod.Channel, pname: str) -> tuple[int, int]:
    net = host_ch.state('netstatus') or {}
    for c in (net.get('clients') or ()):
        g = c.get('guest') or {}
        name = str(g.get('name') or c.get('name') or '')
        if name.lower() == pname.lower():
            return int(c.get('id') or 0), int(g.get('id') or 0)
    return 0, 0


def _summarize_samples(samples: list[dict]) -> dict:
    if not samples:
        return {}
    peak_ram = max(s['host']['ram_used_mb'] for s in samples)
    min_free_ram = min(s['host']['ram_free_mb'] for s in samples)
    avg_cpu = round(statistics.fmean(s['host']['cpu_pct'] for s in samples), 1)
    peak_cpu = max(s['host']['cpu_pct'] for s in samples)
    peak_core = max(s['host']['max_core_pct'] for s in samples)
    gpu_samples = [s['gpu'] for s in samples if s.get('gpu')]
    gpu_summary = {}
    if gpu_samples:
        gpu_summary = dict(
            name=gpu_samples[0].get('name', ''),
            vram_total_mib=gpu_samples[0].get('vram_total_mib', 0),
            peak_vram_used_mib=max(g['vram_used_mib'] for g in gpu_samples),
            min_vram_free_mib=min(g['vram_free_mib'] for g in gpu_samples),
            avg_gpu_util_pct=round(statistics.fmean(g['gpu_util_pct'] for g in gpu_samples), 1),
            peak_gpu_util_pct=max(g['gpu_util_pct'] for g in gpu_samples),
            avg_mem_ctrl_pct=round(statistics.fmean(g['mem_ctrl_util_pct'] for g in gpu_samples), 1),
            peak_temp_c=max(g['temp_c'] for g in gpu_samples),
        )
    return dict(
        sample_count=len(samples),
        avg_host_cpu_pct=avg_cpu,
        peak_host_cpu_pct=peak_cpu,
        peak_single_core_pct=peak_core,
        peak_ram_used_mb=peak_ram,
        min_free_ram_mb=min_free_ram,
        gpu=gpu_summary,
    )


def _run_server_scale_mode(out_path: Path) -> int:
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    out_path.parent.mkdir(parents=True, exist_ok=True)
    evidence.start_report(out_path, 'server_scale')
    reserve = evidence.RESERVES['server_scale']
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    run_dir = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-server-scale-bench'
    cluster_dir = run_dir / 'cluster-state'
    cluster_dir.mkdir(parents=True)
    baseline = evidence.engine_ids()

    ipc = _IpcProfiler()
    ipc.install()
    proc_cache: dict[int, psutil.Process] = {}
    cluster = None
    safety_stop_reason = ''
    report: dict = dict(
        date=datetime.now(timezone.utc).date().isoformat(),
        errors=[],
        mode='server_scale',
        suite='Dedicated Server-Only 1->4->6->8 Planet Shard Scaling (0 Local Clients)',
        config=dict(
            galaxy_mode='combined',
            max_players=16,
            shard_port_span=16,
            single_port_mux=False,
            idle_shard_ttl_sec=600,
        ),
        phases={},
    )
    try:
        iso_k1 = msys._build_isolated_game_dir(ROOT / 'test-install', run_dir / 'iso_k1')
        iso_k2 = msys._build_isolated_game_dir(ROOT / 'games' / 'k2', run_dir / 'iso_k2')
        udp_port = _pick_udp_port()
        cfg = sbx_srv.SandboxServerConfig(
            server_name='Server Scale Benchmark',
            port=udp_port,
            max_players=16,
            shard_port_span=16,
            single_port_mux=False,
            galaxy_mode='combined',
            zone_id='tar_m02aa',
            bot_count=0, council_enabled=False, max_llm_calls_per_hour=0, council_max_llm_calls_per_hour=0,
            enforce_raid_level_gate=False,
            enforce_raid_attunement=False,
            idle_shard_ttl_sec=600,
        ).clean()

        t_gw0 = time.monotonic()
        _require_reserve(reserve)
        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg, seed=888, loopback_only=True, isolated_runtime=True,
            game_dir=iso_k1, k2_game_dir=iso_k2,
        )
        cluster.boot_gateway()
        gw_boot_sec = round(time.monotonic() - t_gw0, 2)

        for wave_key, extra_zones, sample_sec in SERVER_SCALE_WAVES:
            zone_boot_sec: dict[str, float] = {}
            if not extra_zones:
                zone_boot_sec['tar_m02aa'] = gw_boot_sec
            for zid in extra_zones:
                _require_reserve(reserve)
                ipc.phase = f'{wave_key}_boot'
                t_b0 = time.monotonic()
                cluster.ensure_shard(zid)
                zone_boot_sec[zid] = round(time.monotonic() - t_b0, 2)
                cluster.step_all()

            ipc.phase = wave_key
            shard_chans = [sh['host'] for sh in cluster.shards.values() if sh.get('host') is not None]
            _reset_all_perf(shard_chans)
            prof = cProfile.Profile() if wave_key == 'server_wave4_8_shards' else None
            step_ms, samples = _sample_window(cluster, sample_sec, proc_cache, {}, reserve, prof=prof)
            snap = _attach_per_pid_vram(samples[-1])
            shard_perf = {
                zid: _sample_engine_perf(sh['host'], reset_after=True)
                for zid, sh in cluster.shards.items()
                if sh.get('host') is not None
            }
            shards_map = snap.get('shards') or {}
            rss_sum = round(sum(v['rss_mb'] for v in shards_map.values()), 1)
            uss_sum = round(sum(v['uss_mb'] for v in shards_map.values()), 1)
            vram_sum = round(sum(v.get('vram_mb', 0.0) for v in shards_map.values()), 1)
            cpu_sum = round(sum(v['cpu_pct'] for v in shards_map.values()), 1)
            phase_rec = dict(
                observations=[s['observation'] for s in samples],
                shard_count=len(cluster.shards),
                shards_active=sorted(cluster.shards.keys()),
                zone_boot_sec=zone_boot_sec,
                totals=dict(rss_mb=rss_sum, uss_mb=uss_sum, vram_mb=vram_sum, shard_cpu_sum_pct=cpu_sum),
                step_all=_summarize_ms(step_ms),
                summary=_summarize_samples(samples),
                snapshot=_sanitize_value(snap),
                shard_perf=_sanitize_value(shard_perf),
                ipc=ipc.snapshot_phase(wave_key),
            )
            if prof is not None:
                s_cum = io.StringIO()
                pstats.Stats(prof, stream=s_cum).strip_dirs().sort_stats('cumulative').print_stats(20)
                s_self = io.StringIO()
                pstats.Stats(prof, stream=s_self).strip_dirs().sort_stats('tottime').print_stats(15)
                phase_rec['cprofile_top_cum'] = _sanitize_value(s_cum.getvalue().splitlines())
                phase_rec['cprofile_top_self'] = _sanitize_value(s_self.getvalue().splitlines())
            report['phases'][wave_key] = phase_rec
            print(
                f"[{wave_key.upper()}] shards={len(cluster.shards)} boots={zone_boot_sec} | "
                f"Shards sum RSS={rss_sum}MB USS={uss_sum}MB VRAM={vram_sum}MB CPU_sum={cpu_sum}% | "
                f"RAM free={snap['host']['ram_free_mb']}MB VRAM free={snap['gpu'].get('vram_free_mib')}MiB | "
                f"step p95={phase_rec['step_all']['p95_ms']}ms IPC={phase_rec['ipc']['total_calls']}",
                flush=True,
            )
    except _HeadroomStop as exc:
        safety_stop_reason = str(exc)
    except KeyboardInterrupt:
        safety_stop_reason = 'cancelled'
    except Exception as exc:
        report['errors'].append(f'{type(exc).__name__}: {exc}')
    finally:
        ipc.uninstall()
        if cluster is not None:
            try:
                cluster.shutdown()
            except Exception as exc:
                report['errors'].append(f'cluster shutdown: {exc}')
    if cluster is not None and cluster.recent_errors:
        report['errors'].append('coordinator recorded an error')
    return _finish_run(out_path, report, baseline, safety_stop_reason)


def _run_merge_mode(out_path: Path, run1_path: Path, suite_a_path: Path, suite_b_path: Path) -> int:
    paths = [run1_path, suite_a_path, suite_b_path]
    if any(a.samefile(b) for i, a in enumerate(paths) for b in paths[i+1:]):
        raise ValueError('Expected three distinct benchmark inputs')
    evidence.start_report(out_path, 'merge')
    runs = {key: json.loads(p.read_text(encoding='utf-8')) for key, p in zip(evidence.RUN_KEYS, paths)}
    merged = evidence.combine(runs)
    result = evidence.finish_report(out_path, _sanitize_value(merged))
    print(f"MERGED status={merged['status']} all_passed={merged['all_passed']} -> {out_path.name}", flush=True)
    return result


def main() -> int:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    ap = argparse.ArgumentParser()
    ap.add_argument('--mode', choices=('full', 'multizone', 'server_scale', 'merge'), default='full')
    ap.add_argument('--out', type=Path, help='New report path (must not exist)')
    ap.add_argument('--merge-run1', default='')
    ap.add_argument('--merge-suite-a', default='')
    ap.add_argument('--merge-suite-b', default='')
    args = ap.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    out_path = args.out or ROOT / 'local' / f'{stamp}-{args.mode}-benchmark.json'
    if args.mode == 'merge':
        if not all([args.merge_run1, args.merge_suite_a, args.merge_suite_b]):
            ap.error('merge requires three reports')
        return _run_merge_mode(out_path, Path(args.merge_run1), Path(args.merge_suite_a), Path(args.merge_suite_b))
    if args.mode == 'server_scale':
        return _run_server_scale_mode(out_path)

    os.environ['REONE_COOP_LOOPBACK'] = '1'
    out_path.parent.mkdir(parents=True, exist_ok=True)
    specs = MULTIZONE_CLIENT_SPECS if args.mode == 'multizone' else CLIENT_SPECS

    evidence.start_report(out_path, args.mode)
    reserve = evidence.RESERVES[args.mode]
    run_dir = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-{args.mode}-load-bench'
    cluster_dir = run_dir / 'cluster-state'
    cluster_dir.mkdir(parents=True)
    baseline = evidence.engine_ids()

    ipc = _IpcProfiler()
    ipc.install()
    proc_cache: dict[int, psutil.Process] = {}
    procs: list[subprocess.Popen] = []
    log_files = []
    channels: list[eng_mod.Channel] = []
    client_procs: dict[str, subprocess.Popen] = {}
    client_chans: dict[str, eng_mod.Channel] = {}
    cluster = None
    safety_stop_reason = ''
    report: dict = dict(
        date=datetime.now(timezone.utc).date().isoformat(),
        errors=[],
        mode=args.mode,
        suite=f'Full-Scale Multi-Client, Multi-Zone Cluster Load & Profiling Benchmark ({args.mode})',
        config=dict(
            galaxy_mode='combined',
            max_players=16,
            shard_port_span=16,
            single_port_mux=True,
            loopback_max_sessions_per_ip_override=32,
            client_resolution='800x600',
            idle_shard_ttl_sec=30,
            target_clients=len(specs),
        ),
        phases={},
    )

    try:
        # ------------------------------------------------------------------
        # Phase 0: Host Idle Baseline (3s)
        # ------------------------------------------------------------------
        ipc.phase = 'phase0_idle'
        p0_samples = []
        for _ in range(4):
            p0_samples.append(_sample_host_and_gpu(proc_cache, {}, {}, reserve))
            time.sleep(0.75)
        p0_last = _attach_per_pid_vram(p0_samples[-1])
        report['phases']['phase0_idle'] = dict(
            summary=_summarize_samples(p0_samples),
            snapshot=_sanitize_value(p0_last),
        )
        print(f"[PHASE 0] Host Idle -> RAM free={p0_last['host']['ram_free_mb']}MB, VRAM free={p0_last['gpu'].get('vram_free_mib')}MiB", flush=True)

        eset = eng_mod.engine_set(ROOT)
        iso_k1 = msys._build_isolated_game_dir(ROOT / 'test-install', run_dir / 'iso_k1')
        iso_k2 = msys._build_isolated_game_dir(ROOT / 'games' / 'k2', run_dir / 'iso_k2')

        # ------------------------------------------------------------------
        # Phase 1: Single Idle Gateway Shard (`tar_m02aa`, Combined K1+K2)
        # ------------------------------------------------------------------
        ipc.phase = 'phase1_idle_gateway'
        udp_port = _pick_udp_port()
        cfg = sbx_srv.SandboxServerConfig(
            server_name='Fullscale Load Benchmark',
            port=udp_port,
            max_players=16,
            shard_port_span=16,
            single_port_mux=True,
            galaxy_mode='combined',
            zone_id='tar_m02aa',
            bot_count=0, council_enabled=False, max_llm_calls_per_hour=0, council_max_llm_calls_per_hour=0,
            xp_multiplier=1.0,
            authoritative_vault=True,
            enforce_raid_level_gate=False,
            enforce_raid_attunement=False,
            idle_shard_ttl_sec=30,
        ).clean()
        t_gw0 = time.monotonic()
        _require_reserve(reserve)
        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg, seed=777, loopback_only=True, isolated_runtime=True,
            game_dir=iso_k1, k2_game_dir=iso_k2,
        )
        gw = cluster.boot_gateway()
        gw_boot_sec = round(time.monotonic() - t_gw0, 2)
        if getattr(cluster, '_udp_mux', None) is not None:
            cluster._udp_mux.max_sessions_per_ip = 32
            cluster._udp_mux.max_pps_per_ip = 8000
        gw_host = gw['host']
        _reset_all_perf([gw_host])
        p1_step_ms, p1_samples = _sample_window(cluster, 8.0, proc_cache, client_procs, reserve)
        p1_snap = _attach_per_pid_vram(p1_samples[-1])
        p1_perf = _sample_engine_perf(gw_host, reset_after=True)
        report['phases']['phase1_idle_gateway'] = dict(
            observations=[s['observation'] for s in p1_samples],
            gw_boot_sec=gw_boot_sec,
            step_all=_summarize_ms(p1_step_ms),
            summary=_summarize_samples(p1_samples),
            snapshot=_sanitize_value(p1_snap),
            gateway_perf=_sanitize_value(p1_perf),
            ipc=ipc.snapshot_phase('phase1_idle_gateway'),
        )
        print(
            f"[PHASE 1] Idle Gateway ({gw_boot_sec}s boot) -> shard RSS={p1_snap['shards']['tar_m02aa']['rss_mb']}MB, "
            f"VRAM={p1_snap['shards']['tar_m02aa']['vram_mb']}MB, step p95={report['phases']['phase1_idle_gateway']['step_all']['p95_ms']}ms",
            flush=True,
        )

        # Pre-stage client runtime copies
        cdirs = {}
        for sp in specs:
            cd = run_dir / sp['tag']
            eng_mod.copy_runtime(eset['join'], cd)
            cdirs[sp['name']] = cd
        addr = f'127.0.0.1:{udp_port}'

        # ------------------------------------------------------------------
        # Phase 2: Gateway Density Ramp
        # ------------------------------------------------------------------
        if len(specs) == 2:
            waves = [
                ('phase2a_1_client', specs[0:1], 6.0),
                ('phase2b_2_clients', specs[1:2], 8.0),
            ]
        else:
            waves = [
                ('phase2a_1_client', specs[0:1], 8.0),
                ('phase2b_4_clients', specs[1:4], 10.0),
            ]
            if len(specs) > 4:
                waves.append(('phase2c_8_clients', specs[4:8], 10.0))
        active_specs: list[dict] = []
        for phase_key, wave_specs, sample_sec in waves:
            _require_reserve(reserve)
            ipc.phase = phase_key
            join_steps: list[float] = []
            joins = _launch_batch_clients(
                wave_specs, cdirs, iso_k1, iso_k2, addr, run_dir, cluster,
                procs, log_files, channels, client_procs, client_chans, join_steps, reserve,
            )
            active_specs.extend(wave_specs)
            _reset_all_perf([gw_host] + list(client_chans.values()))

            def _light_activity(now_ts, specs_now=list(active_specs)):
                c0 = client_chans.get(specs_now[0]['name'])
                if c0 is not None:
                    try:
                        c0.cmd(f'coopsay Benchmark wave pulse {int(now_ts) % 100}')
                    except Exception:
                        pass

            step_ms, samples = _sample_window(
                cluster, sample_sec, proc_cache, client_procs, reserve, periodic_fn=_light_activity,
            )
            snap = _attach_per_pid_vram(samples[-1])
            gw_perf = _sample_engine_perf(gw_host, reset_after=True)
            c1_perf = _sample_engine_perf(client_chans['LoadHero01'], reset_after=True)
            mux_snap = _mux_metrics(cluster)
            report['phases'][phase_key] = dict(
                observations=[s['observation'] for s in samples],
                client_count=len(active_specs),
                joins=joins,
                join_step_all=_summarize_ms(join_steps),
                step_all=_summarize_ms(step_ms),
                summary=_summarize_samples(samples),
                snapshot=_sanitize_value(snap),
                gateway_perf=_sanitize_value(gw_perf),
                client1_perf=_sanitize_value(c1_perf),
                udp_mux=_sanitize_value(mux_snap),
                ipc=ipc.snapshot_phase(phase_key),
            )
            gw_m = snap['shards']['tar_m02aa']
            c_vram_sum = round(sum(v.get('vram_mb', 0.0) for v in snap['clients'].values()), 1)
            c_rss_sum = round(sum(v.get('rss_mb', 0.0) for v in snap['clients'].values()), 1)
            print(
                f"[{phase_key.upper()}] n={len(active_specs)} -> GW RSS={gw_m['rss_mb']}MB VRAM={gw_m['vram_mb']}MB CPU={gw_m['cpu_pct']}% | "
                f"Clients sum RSS={c_rss_sum}MB VRAM={c_vram_sum}MB | RAM free={snap['host']['ram_free_mb']}MB VRAM free={snap['gpu'].get('vram_free_mib')}MiB | "
                f"step p95={report['phases'][phase_key]['step_all']['p95_ms']}ms",
                flush=True,
            )

        # ------------------------------------------------------------------
        # Phase 3: Multi-Zone Concurrent Cold-Boot Storm
        # ------------------------------------------------------------------
        _require_reserve(reserve)
        p3_targets: dict[str, tuple[eng_mod.Channel, str, str]] = {}
        if not safety_stop_reason and len(active_specs) == len(specs):
            ipc.phase = 'phase3_multizone_boot_storm'
            _reset_all_perf([gw_host] + list(client_chans.values()))
            gw_daemon = gw['daemon']
            gw_clients = (gw_host.state('netstatus') or {}).get('clients')
            t_req = time.monotonic()
            for sp in specs:
                if sp['target_zone'] == 'tar_m02aa':
                    continue
                cname = sp['name']
                g_raw = gw_daemon._find_guest_by_name(gw_clients, cname)
                assert g_raw is not None, f'Missing {cname} on gateway before transfer'
                _require_reserve(reserve)
                ok_tr = cluster.request_player_transfer(gw_daemon, g_raw, sp['target_zone'])
                assert ok_tr, f'Transfer request failed for {cname} -> {sp["target_zone"]}'
                p3_targets[cname] = (client_chans[cname], sp['target_mod'], sp['target_game'])
            storm_res = _wait_all_transfers(cluster, p3_targets, proc_cache, client_procs, t_req, reserve, timeout=150.0)
            p3_snap = _attach_per_pid_vram(storm_res['samples'][-1] if storm_res['samples'] else _sample_host_and_gpu(proc_cache, {}, {}, reserve))
            shard_boot_times = {
                zid: round(float(sh.get('booted_at') or t_req) - t_req, 2)
                for zid, sh in cluster.shards.items()
                if not sh.get('is_gateway')
            }
            mux_snap = _mux_metrics(cluster)
            report['phases']['phase3_multizone_boot_storm'] = dict(
                shard_count=len(cluster.shards),
                shard_boot_wall_sec=shard_boot_times,
                client_arrivals_sec=storm_res['arrivals_sec'],
                step_all=_summarize_ms(storm_res['step_ms']),
                summary=_summarize_samples(storm_res['samples']),
                snapshot=_sanitize_value(p3_snap),
                udp_mux=_sanitize_value(mux_snap),
                ipc=ipc.snapshot_phase('phase3_multizone_boot_storm'),
            )
            print(
                f"[PHASE 3] {len(cluster.shards)}-Shard Storm done -> boots={shard_boot_times}, arrivals={storm_res['arrivals_sec']}, "
                f"step p95={report['phases']['phase3_multizone_boot_storm']['step_all']['p95_ms']}ms max={report['phases']['phase3_multizone_boot_storm']['step_all']['max_ms']}ms | "
                f"RAM free={p3_snap['host']['ram_free_mb']}MB VRAM free={p3_snap['gpu'].get('vram_free_mib')}MiB",
                flush=True,
            )

        # ------------------------------------------------------------------
        # Phase 4: Full-Scale Active Combat & Cross-Shard Soak (25s)
        # ------------------------------------------------------------------
        raid_heroes = [sp['name'] for sp in specs if sp['target_zone'] == 'raid_star_forge']
        if not safety_stop_reason and len(cluster.shards) >= 2 and 'raid_star_forge' in cluster.shards:
            ipc.phase = 'phase4_active_soak'
            sf_sh = cluster.shards['raid_star_forge']
            sf_daemon, sf_host = sf_sh['daemon'], sf_sh['host']
            for rname in raid_heroes:
                _cid, rgid = _client_info(sf_host, rname)
                if rgid > 0:
                    sf_daemon._sandbox_op('tune_npc', rgid, 2500, 500, '-', '-', '-')
                    sf_daemon._sandbox_op('sethp', rgid, 2500)
            sf_fp = eng_mod.wait_for(
                lambda: (cluster.step_all(), getattr(sf_daemon, 'flashpoint', None))[1],
                lambda fp: fp is not None and int(getattr(fp, 'stage', 0)) >= 1,
                timeout=15.0,
            )
            sf_fp._start_stage3()
            t_wait_b = time.monotonic() + 2.0
            while time.monotonic() < t_wait_b:
                cluster.step_all()
                time.sleep(0.15)
            boss_id = int((sf_daemon.boss or {}).get('id') or 0)
            if boss_id > 0:
                bpos = tuple((sf_daemon.boss or {}).get('anchor') or (12.0, 12.0, 0.0))
                for idx_h, rname in enumerate(raid_heroes):
                    offset_x = 1.5 if idx_h == 0 else -1.8
                    sf_daemon._move_guest(rname, (bpos[0] + offset_x, bpos[1], bpos[2]))
                cluster.step_all()
                for rname in raid_heroes:
                    client_chans[rname].cmd(f'coopattack {boss_id}')

            all_shard_chans = [sh['host'] for sh in cluster.shards.values() if sh.get('host') is not None]
            _reset_all_perf(all_shard_chans + list(client_chans.values()))
            prof = cProfile.Profile()

            pulse_idx = {'n': 0}
            def _soak_pulse(_now_ts):
                pulse_idx['n'] += 1
                idx = pulse_idx['n']
                for rname in raid_heroes:
                    if boss_id > 0 and rname in client_chans:
                        try:
                            client_chans[rname].cmd(f'coopattack {boss_id}')
                        except Exception:
                            pass
                speaker = specs[idx % len(specs)]['name']
                ch = client_chans.get(speaker)
                if ch is not None:
                    try:
                        ch.cmd(f'coopsay Cross-shard pulse {idx} from {speaker}')
                    except Exception:
                        pass

            p4_step_ms, p4_samples = _sample_window(
                cluster, 25.0, proc_cache, client_procs, reserve, prof=prof, periodic_fn=_soak_pulse,
            )
            p4_snap = _attach_per_pid_vram(p4_samples[-1])
            shard_perf = {
                zid: _sample_engine_perf(sh['host'], reset_after=True)
                for zid, sh in cluster.shards.items()
                if sh.get('host') is not None
            }
            sample_cli_names = [specs[0]['name']] + raid_heroes[:1]
            client_perf = {
                cname: _sample_engine_perf(client_chans[cname], reset_after=True)
                for cname in sample_cli_names
                if cname in client_chans
            }

            s_cum = io.StringIO()
            pstats.Stats(prof, stream=s_cum).strip_dirs().sort_stats('cumulative').print_stats(20)
            s_self = io.StringIO()
            pstats.Stats(prof, stream=s_self).strip_dirs().sort_stats('tottime').print_stats(15)

            sqlite_sizes = {}
            for p in cluster_dir.glob('sandbox_cluster.sqlite*'):
                try:
                    sqlite_sizes[p.name] = round(p.stat().st_size / (1024 * 1024), 3)
                except OSError:
                    pass

            mux_snap = _mux_metrics(cluster)
            report['phases']['phase4_active_soak'] = dict(
                observations=[s['observation'] for s in p4_samples],
                boss_id=boss_id,
                step_all=_summarize_ms(p4_step_ms),
                summary=_summarize_samples(p4_samples),
                snapshot=_sanitize_value(p4_snap),
                shard_perf=_sanitize_value(shard_perf),
                client_perf=_sanitize_value(client_perf),
                udp_mux=_sanitize_value(mux_snap),
                ipc=ipc.snapshot_phase('phase4_active_soak'),
                sqlite_mb=sqlite_sizes,
                cprofile_top_cum=_sanitize_value(s_cum.getvalue().splitlines()),
                cprofile_top_self=_sanitize_value(s_self.getvalue().splitlines()),
            )
            print(
                f"[PHASE 4] 25s Active Soak -> IPC calls={report['phases']['phase4_active_soak']['ipc']['total_calls']} "
                f"step_all p50={report['phases']['phase4_active_soak']['step_all']['p50_ms']}ms "
                f"p95={report['phases']['phase4_active_soak']['step_all']['p95_ms']}ms max={report['phases']['phase4_active_soak']['step_all']['max_ms']}ms",
                flush=True,
            )

        # ------------------------------------------------------------------
        # Phase 5: Return-Wave Churn, Empty-Shard Hibernation & Recovery
        # ------------------------------------------------------------------
        if not safety_stop_reason and len(cluster.shards) > 1:
            ipc.phase = 'phase5_return_and_hibernate'
            # Restore legal guest stats on raid_star_forge before returning to tar_m02aa (`hostCheckGuest` cap)
            if 'raid_star_forge' in cluster.shards:
                sf_sh = cluster.shards['raid_star_forge']
                sf_d, sf_h = sf_sh['daemon'], sf_sh['host']
                for rname in raid_heroes:
                    try:
                        sf_d._sandbox_op('set_level', rname, 20)
                        _cid, rgid = _client_info(sf_h, rname)
                        if rgid > 0:
                            sf_d._sandbox_op('tune_npc', rgid, 400, 0, '-', '-', '-')
                            sf_d._sandbox_op('sethp', rgid, 400)
                    except Exception:
                        pass
                cluster.step_all()

            ret_targets: dict[str, tuple[eng_mod.Channel, str, str]] = {}
            t_ret = time.monotonic()
            for zid, sh in list(cluster.shards.items()):
                if sh.get('is_gateway'):
                    continue
                d_sh, h_sh = sh['daemon'], sh['host']
                net_clients = (h_sh.state('netstatus') or {}).get('clients')
                for sp in specs:
                    if sp['target_zone'] != zid:
                        continue
                    g_raw = d_sh._find_guest_by_name(net_clients, sp['name'])
                    if g_raw is not None:
                        ok_tr = cluster.request_player_transfer(d_sh, g_raw, 'tar_m02aa')
                        assert ok_tr, f'Return transfer failed for {sp["name"]} from {zid}'
                        ret_targets[sp['name']] = (client_chans[sp['name']], 'tar_m02aa', 'k1')
            ret_res = _wait_all_transfers(cluster, ret_targets, proc_cache, client_procs, t_ret, reserve, timeout=120.0)

            # Wait up to 55s for idle_shard_ttl_sec=30 hibernation of all non-gateway shards
            t_hib0 = time.monotonic()
            hib_steps: list[float] = []
            hib_samples: list[dict] = []
            hib_deadline = t_hib0 + 60.0
            while time.monotonic() < hib_deadline:
                _step_once_timed(cluster, hib_steps)
                if len(cluster.shards) <= 1:
                    break
                time.sleep(0.25)
            hibernated = list(cluster.shards) == [evidence.GATEWAY] and time.monotonic() <= hib_deadline
            hibernation_sec = round(time.monotonic() - t_hib0, 2) if hibernated else None
            # Sample 4s post-hibernation state
            p5_step_ms, hib_samples = _sample_window(cluster, 4.0, proc_cache, client_procs, reserve)
            p5_snap = _attach_per_pid_vram(hib_samples[-1])
            mux_snap = _mux_metrics(cluster)
            report['phases']['phase5_return_and_hibernate'] = dict(
                observations=[s['observation'] for s in hib_samples],
                summary=_summarize_samples(hib_samples),
                return_arrivals_sec=ret_res['arrivals_sec'],
                return_step_all=_summarize_ms(ret_res['step_ms']),
                hibernated=hibernated,
                hibernated_in_sec=hibernation_sec,
                remaining_shards=sorted(cluster.shards.keys()),
                post_hibernation_step_all=_summarize_ms(p5_step_ms),
                snapshot=_sanitize_value(p5_snap),
                udp_mux=_sanitize_value(mux_snap),
                ipc=ipc.snapshot_phase('phase5_return_and_hibernate'),
            )
            print(
                f"[PHASE 5] hibernated={hibernated} elapsed= {report['phases']['phase5_return_and_hibernate']['hibernated_in_sec']}s -> "
                f"remaining={list(cluster.shards.keys())}, RAM free={p5_snap['host']['ram_free_mb']}MB, VRAM free={p5_snap['gpu'].get('vram_free_mib')}MiB",
                flush=True,
            )

    except _HeadroomStop as exc:
        safety_stop_reason = str(exc)
    except KeyboardInterrupt:
        safety_stop_reason = 'cancelled'
    except Exception as exc:
        report['errors'].append(f'{type(exc).__name__}: {exc}')
    finally:
        ipc.uninstall()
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
                report['errors'].append(f'cluster shutdown: {exc}')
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

    if cluster is not None and cluster.recent_errors:
        report['errors'].append('coordinator recorded an error')
    return _finish_run(out_path, report, baseline, safety_stop_reason)


if __name__ == '__main__':
    rc = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(rc)
