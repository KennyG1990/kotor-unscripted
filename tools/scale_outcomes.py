"""Diagnostic evidence shared by the zone soak and full load benchmarks.

The configured caps and the number of mux sessions are never player counts.
These checks describe observed samples only, not production capacity.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import math
from pathlib import Path
from tempfile import NamedTemporaryFile

GATEWAY = 'tar_m02aa'
RAID = 'raid_star_forge'
DESTINATIONS = {
    'full': (GATEWAY, 'danm13', 'manm26aa', '301nar', '301nar', '501ond', RAID, RAID),
    'multizone': ('301nar', RAID),
}
SERVER_WAVES = (
    ('server_wave1_1_shard', (), 8),
    ('server_wave2_4_shards', ('danm13', 'manm26aa', 'tat_m17aa'), 10),
    ('server_wave3_6_shards', ('301nar', '501ond'), 10),
    ('server_wave4_8_shards', ('201tel', RAID), 14),
)
RUN_KEYS = {
    'gateway_8client_density': 'full',
    'multizone_3shard_2client_soak': 'multizone',
    'dedicated_server_scale': 'server_scale',
}
MAX_GAP_SEC = 2.5
RESERVES = {'full': (2048, 768), 'server_scale': (1536, 768), 'multizone': (512, 512)}


def tick_sample(cluster):
    return {zone: state['last_tick'] if state.get('tick_stalled') is False else None
            for zone, state in cluster.shards.items()}


def _has_error(obj):
    if isinstance(obj, dict):
        return bool(obj.get('error') or obj.get('errors')) or any(map(_has_error, obj.values()))
    if isinstance(obj, list):
        return any(map(_has_error, obj))
    return False


def start_report(path: Path, mode: str) -> None:
    """Reserve a fresh path. A hard interruption must never leave a stale pass."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as stream:
        json.dump(dict(mode=mode, status='PARTIAL', all_passed=False, orphan_engine_count=None,
                       reasons=['no final report or cleanup evidence']), stream)


def finish_report(path: Path, report: dict) -> int:
    with NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as tmp:
        json.dump(report, tmp, indent=2, allow_nan=False)
    Path(tmp.name).replace(path)
    return 0 if report['all_passed'] is True else 1


def engine_ids() -> set:
    import psutil  # Native runs only. Report replay needs no engine dependencies.
    return {(p.pid, p.create_time()) for p in psutil.process_iter()
            if p.name().lower() in ('engine.exe', 'engine')}


def roster(host: dict) -> list[dict]:
    """Retain only guest identity. Never record addresses or entire host replies."""
    if host.get('role') != 'host' or host.get('mode') != 'free':
        raise ValueError('expected a Free Mode host')
    rows = []
    for c in host['clients']:
        guest = c.get('guest') or {}
        rows.append(dict(name=guest.get('name'), client=c.get('id'), guest=guest.get('id'),
                         ready=c.get('welcomed') is True and c.get('guestReceived') is True))
    return rows


def _count(value, expected=None):
    return type(value) is int and (value > 0 if expected is None else value == expected)


def _seconds(value):
    return type(value) in (float, int) and math.isfinite(value) and value >= 0


def _check_roster(hosts, destinations, zones):
    if set(hosts) != zones:
        return False
    seen = {}
    for zone, rows in hosts.items():
        connections, guests = set(), set()
        for row in rows:
            cid, gid, name = row['client'], row['guest'], row['name']
            if (row['ready'] is not True or not _count(cid) or not _count(gid)
                    or cid in connections or gid in guests or name in seen):
                return False
            connections.add(cid)
            guests.add(gid)
            seen[name] = zone
    return seen == destinations


def _window(samples, seconds, destinations, zones):
    if not _seconds(seconds) or seconds < 2 or len(samples) < 2:
        return False
    first = samples[0]
    if first['elapsed_sec'] != 0:
        return False
    bindings = {r['name']: (r['client'], r['guest']) for rows in first['hosts'].values() for r in rows}
    prev = -0.001
    last_ticks = {}
    for sample in samples:
        timestamp = sample['elapsed_sec']
        if (not _seconds(timestamp) or not 0 < timestamp - prev <= MAX_GAP_SEC
                or not _check_roster(sample['hosts'], destinations, zones)
                or not _count(sample['clients_alive'], len(destinations))
                or sample['hosts_alive'] is not True):
            return False
        for rows in sample['hosts'].values():
            if any(bindings[r['name']] != (r['client'], r['guest']) for r in rows):
                return False
        ticks = sample['ticks']
        if set(ticks) != zones or any(not _count(tick) or tick <= last_ticks.get(zone, 0)
                                      for zone, tick in ticks.items()):
            return False
        last_ticks = ticks
        prev = timestamp
    return seconds <= prev <= seconds + MAX_GAP_SEC


def _timing(row):
    return _count(row.get('count')) and _seconds(row.get('p95_ms'))


def _server_checks(phases):
    zones = set()
    for key, extra, seconds in SERVER_WAVES:
        zones.update(extra or (GATEWAY,))
        row = phases[key]
        if (not _count(row['shard_count'], len(zones)) or row['shards_active'] != sorted(zones)
                or not _timing(row['step_all']) or not _window(row['observations'], seconds, {}, zones)):
            yield key


def _load_checks(mode, report):
    destinations = {f'LoadHero{i:02d}': zone for i, zone in enumerate(DESTINATIONS[mode], 1)}
    movers = {name for name, zone in destinations.items() if zone != GATEWAY}
    zones = set(destinations.values()) | {GATEWAY}
    phases = report['phases']
    if not _count(report['config']['target_clients'], len(destinations)):
        yield 'target'
    if not _count(phases['phase0_idle']['summary']['sample_count']):
        yield 'idle'
    idle = phases['phase1_idle_gateway']
    if not _timing(idle['step_all']) or not _window(idle['observations'], 8, {}, {GATEWAY}):
        yield 'idle gateway'
    waves = ([('phase2a_1_client', 1, 6), ('phase2b_2_clients', 2, 8)] if mode == 'multizone' else
             [('phase2a_1_client', 1, 8), ('phase2b_4_clients', 4, 10), ('phase2c_8_clients', 8, 10)])
    for key, n, seconds in waves:
        row = phases[key]
        expected = dict.fromkeys(list(destinations)[:n], GATEWAY)
        if (not _count(row['client_count'], n) or not _timing(row['step_all'])
                or not _window(row['observations'], seconds, expected, {GATEWAY})):
            yield key
    storm = phases['phase3_multizone_boot_storm']
    soak = phases['phase4_active_soak']
    end = phases['phase5_return_and_hibernate']
    for times in (storm['client_arrivals_sec'], end['return_arrivals_sec']):
        if set(times) != movers or not all(map(_seconds, times.values())):
            yield 'incomplete transfers'
    if not _count(storm['shard_count'], len(zones)) or not _timing(storm['step_all']):
        yield 'boot storm'
    if (not _count(soak['boss_id']) or not _timing(soak['step_all'])
            or not _window(soak['observations'], 25, destinations, zones)):
        yield 'active soak'
    if (end['remaining_shards'] != [GATEWAY] or end['hibernated'] is not True
            or not _timing(end['return_step_all']) or not _timing(end['post_hibernation_step_all'])
            or not _window(end['observations'], 4, dict.fromkeys(destinations, GATEWAY), {GATEWAY})):
        yield 'return and hibernation'
    for row in [phases[k] for k, _, _ in waves] + [storm, soak, end]:
        if not _count(row['udp_mux']['packets_dropped'], 0):
            yield 'mux drops'


def _zone_checks(r):
    n = r['target_clients']
    if not _count(n) or n > 32:
        yield 'invalid target'
        return
    expected = {f'Pilot{i:02d}': GATEWAY for i in range(1, n + 1)}
    caps, checks, net = r['server_status_caps'], r['checks'], r['netstatus_summary']
    if (caps['max_players'] != 32 or caps['max_galaxy_players'] != 64 or sorted(caps['players']) != sorted(expected)
            or checks['mux_max_sessions'] != 80 or checks['gw_cmdline_has_coop_max_players_32'] is not True):
        yield 'server limits'
    if (not _count(r['connected_clients'], n) or sorted(x['name'] for x in r['joined_clients']) != sorted(expected)
            or not _count(net['guest_records'], n) or not _count(net['players'], n + 1)
            or not _check_roster(net['hosts'], expected, {GATEWAY})):
        yield 'guest roster'
    if not _count(r['min_free_ram_mb']) or r['min_free_ram_mb'] < 1200:
        yield 'RAM floor'
    if (not _timing(r['soak_step_all']) or not _window(r['samples'], r['soak_sec'], expected, {GATEWAY})
            or any(not _count(s['packets_dropped'], 0) or s['host_free_ram_mb'] < r['min_free_ram_mb']
                   for s in r['samples']) or not _count(r['packets_dropped'], 0)):
        yield 'soak samples'


def outcome(mode, report, *, replay=False):
    """Recompute the evidence on merge. An earlier rejection always vetoes a pass."""
    failures, gaps = [], []
    stop_key = 'headroom_stop_reason' if mode == 'zone' else 'safety_stop_reason'
    stop = report.get(stop_key)
    if stop != '':
        gaps.append(stop or 'missing stop status')
    count = report.get('orphan_engine_count')
    if not _count(count, 0):
        (failures if _count(count) else gaps).append('unclean or unknown teardown')
    if report.get('errors'):
        failures.append('run error')
    elif report.get('errors') != []:
        gaps.append('missing error record')
    if report.get('mode') != mode:
        gaps.append('wrong or missing mode')
    if replay and (report.get('all_passed') is not True or report.get('status') != 'PASS'):
        (failures if report.get('status') == 'FAILED' else gaps).append('source did not pass')
    try:
        phases = report.get('phases', {})
        rows = list(phases.values()) + [report]
        if mode in RESERVES and not stop:
            ram, vram = RESERVES[mode]
            for row in phases.values():
                summary = row['summary']
                free = summary['min_free_ram_mb']
                video = summary['gpu']['min_vram_free_mib']
                if (not _count(summary['sample_count']) or not _seconds(free) or not _seconds(video)
                        or free < ram or video < vram or ('observations' in row
                        and summary['sample_count'] != len(row['observations']))):
                    gaps.append('resource reserve was breached')
        if _has_error(report) or any(row.get('udp_mux', {}).get('packets_dropped')
               or row.get('packets_dropped') for row in rows):
            failures.append('errors or packet loss')
        if not stop:
            if mode == 'zone':
                failures.extend(_zone_checks(report))
            elif mode == 'server_scale':
                failures.extend(_server_checks(phases))
            else:
                failures.extend(_load_checks(mode, report))
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError) as exc:
        gaps.append(f'missing or malformed evidence ({exc})')
    status = 'FAILED' if failures else 'PARTIAL' if gaps else 'PASS'
    return dict(status=status, all_passed=status == 'PASS', reasons=failures + gaps)


def combine(runs):
    results = {}
    counts = []
    for key, mode in RUN_KEYS.items():
        report = runs[key]
        result = outcome(mode, report, replay=True)
        count = report.get('orphan_engine_count')
        counts.append(count)
        phases = report.get('phases')
        results[key] = dict(**result, completed_phases=sorted(phases) if isinstance(phases, dict) else [],
                            safety_stop_reason=report.get('safety_stop_reason'), orphan_engine_count=count)
    states = {r['status'] for r in results.values()}
    status = 'FAILED' if 'FAILED' in states else 'PARTIAL' if 'PARTIAL' in states else 'PASS'
    return dict(date=datetime.now(timezone.utc).date().isoformat(), suite='Gateway, multizone and server diagnostics',
                all_passed=status == 'PASS', status=status, runs=runs, subrun_outcomes=results,
                orphan_engine_count=max(counts) if all(type(c) is int and c >= 0 for c in counts) else None)
