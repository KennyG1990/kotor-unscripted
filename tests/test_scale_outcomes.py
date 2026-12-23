"""Offline benchmark regression tests. No psutil, installed game or model required."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from tools import scale_outcomes as scale

GATEWAY = 'tar_m02aa'
STORM = 'phase3_multizone_boot_storm'
SOAK = 'phase4_active_soak'
HOME = 'phase5_return_and_hibernate'
TIMING = {'count': 50, 'p95_ms': 10}
ROUTE = ('tar_m02aa', 'danm13', 'manm26aa', '301nar', '301nar', '501ond', 'raid_star_forge', 'raid_star_forge')


def samples(duration, assignment, zones=(GATEWAY,)):
    def snapshot(t):
        hosts = {zone: [] for zone in zones}
        for name, zone in assignment.items():
            group = hosts.setdefault(zone, [])
            i = len(group) + 1
            group.append(dict(name=name, client=i, guest=i + 10, ready=True))
        return dict(ticks=dict.fromkeys(hosts, 25 + t), elapsed_sec=t, hosts=hosts, clients_alive=len(assignment), hosts_alive=True,
                    packets_dropped=0, host_free_ram_mb=8192)
    return [snapshot(t) for t in range(duration + 1)]


def zone_report():
    crew = {'Pilot01': GATEWAY, 'Pilot02': GATEWAY}
    rows = samples(8, crew)
    return dict(mode='zone', headroom_stop_reason='', errors=[], orphan_engine_count=0, target_clients=2,
                samples=rows, soak_sec=8, min_free_ram_mb=1200, soak_step_all=TIMING, packets_dropped=0,
                joined_clients=[dict(name=n) for n in crew], connected_clients=2,
                netstatus_summary=dict(players=3, guest_records=2, hosts=rows[-1]['hosts']),
                server_status_caps=dict(max_players=32, max_galaxy_players=64, players=list(crew)),
                checks=dict(mux_max_sessions=80, gw_cmdline_has_coop_max_players_32=True))


def _with_resources(report):
    for phase in report['phases'].values():
        phase['summary'] = dict(sample_count=len(phase.get('observations', [0])),
                                min_free_ram_mb=8192, gpu=dict(min_vram_free_mib=2048))
    return report


def benchmark(mode):
    phases = {}
    report = dict(mode=mode, phases=phases, all_passed=True, status='PASS', safety_stop_reason='',
                  errors=[], orphan_engine_count=0)
    if mode == 'server_scale':
        zones = [GATEWAY, 'danm13', 'manm26aa', 'tat_m17aa', '301nar', '501ond', '201tel', 'raid_star_forge']
        for wave, n, sec in ((1, 1, 8), (2, 4, 10), (3, 6, 10), (4, 8, 14)):
            key = f'server_wave{wave}_{n}_shard' + ('s' if n > 1 else '')
            phases[key] = dict(shards_active=sorted(zones[:n]), shard_count=n, step_all=TIMING,
                               observations=samples(sec, {}, zones[:n]))
        return _with_resources(report)
    small = mode == 'multizone'
    zones = ('301nar', 'raid_star_forge') if small else ROUTE
    report['config'] = dict(target_clients=len(zones))
    destinations = {f'LoadHero{i:02d}': z for i, z in enumerate(zones, 1)}
    times = {name: 6.5 for name, z in destinations.items() if z != GATEWAY}
    phases['phase0_idle'] = dict(summary=dict(sample_count=4, min_free_ram_mb=8192, gpu=dict(min_vram_free_mib=2048)))
    phases['phase1_idle_gateway'] = dict(step_all=TIMING, observations=samples(8, {}))
    for letter, count, seconds in ([('a', 1, 6), ('b', 2, 8)] if small else
                                  [('a', 1, 8), ('b', 4, 10), ('c', 8, 10)]):
        crew = dict.fromkeys(list(destinations)[:count], GATEWAY)
        key = f'phase2{letter}_{count}_client' + ('s' if count > 1 else '')
        phases[key] = dict(client_count=count, observations=samples(seconds, crew),
                           step_all=TIMING, udp_mux=dict(packets_dropped=0))
    phases[STORM] = dict(shard_count=3 if small else 6, client_arrivals_sec=times, step_all=TIMING,
                         udp_mux=dict(packets_dropped=0))
    phases[SOAK] = dict(boss_id=9, observations=samples(25, destinations), step_all=TIMING,
                        udp_mux=dict(packets_dropped=0))
    phases[HOME] = dict(return_arrivals_sec=times.copy(), remaining_shards=[GATEWAY], hibernated=True,
                        return_step_all=TIMING, post_hibernation_step_all=TIMING,
                        observations=samples(4, crew), udp_mux=dict(packets_dropped=0))
    return _with_resources(report)


def test_original_false_positive_is_partial_and_preserved():
    path = Path(__file__).resolve().parents[1] / 'validation/2026-12-08-fullscale-load-profile.json'
    old = json.loads(path.read_text(encoding='utf-8'))
    assert old['all_passed'] is True
    new = scale.combine(old['runs'])
    assert new['status'] == 'PARTIAL' and new['all_passed'] is False
    details = new['subrun_outcomes']
    assert 'vram' in details['gateway_8client_density']['safety_stop_reason']
    assert 'ram' in details['dedicated_server_scale']['safety_stop_reason']
    assert new['runs'] == old['runs']


@pytest.mark.parametrize('mode', ['full', 'server_scale', 'multizone'])
def test_requires_all_three_sources(mode):
    runs = {k: benchmark(m) for k, m in scale.RUN_KEYS.items()}
    assert scale.combine(runs)['all_passed']
    key = next(k for k, m in scale.RUN_KEYS.items() if m == mode)
    for bad in [dict(all_passed='true'), dict(all_passed=False), dict(safety_stop_reason='RAM'),
                dict(errors=['shutdown']), dict(orphan_engine_count=None), dict(orphan_engine_count=1),
                dict(orphan_engine_count=False), dict(mode='other'), dict(status='FAILED'), dict(phases={})]:
        runs[key] = {**benchmark(mode), **bad}
        assert not scale.combine(runs)['all_passed'], bad


@pytest.mark.parametrize('change', [
    lambda p: p.pop(SOAK),
    lambda p: p[SOAK].update(shard_perf={'301nar': {'error': 'timeout'}}),
    lambda p: p[SOAK]['summary'].update(min_free_ram_mb=100),
    lambda p: p[HOME].pop('summary'),
    lambda p: p[SOAK]['summary'].pop('gpu'),
    lambda p: p[HOME]['summary'].update(sample_count=1),
    lambda p: p[SOAK].update(boss_id=0),
    lambda p: p[SOAK].update(step_all=dict(count=0, p95_ms=0)),
    lambda p: p[HOME]['return_arrivals_sec'].pop('LoadHero02'),
    lambda p: p[STORM]['client_arrivals_sec'].update(LoadHero02=-1),
    lambda p: p[HOME].update(remaining_shards=[GATEWAY, '301nar']),
    lambda p: p[HOME].update(hibernated=False),
    lambda p: p[SOAK]['observations'][4]['hosts']['301nar'].clear(),
    lambda p: p[SOAK]['observations'][4]['hosts']['301nar'][0].update(name='LoadHero02'),
    lambda p: p[STORM]['udp_mux'].update(packets_dropped=1),
    lambda p: p['phase2b_2_clients'].update(client_count=1),
])
def test_incomplete_phases_cannot_pass_by_count(change):
    report = benchmark('multizone')
    change(report['phases'])
    report['phases']['unrelated'] = {}
    assert not scale.outcome('multizone', report)['all_passed']


def test_each_server_wave_must_show_its_memory_reserve():
    for key in benchmark('server_scale')['phases']:
        report = benchmark('server_scale')
        del report['phases'][key]['summary']
        assert not scale.outcome('server_scale', report)['all_passed']


def test_stalled_server_and_wrong_shard():
    for change in ('wrong zone', 'lost host', 'stalled coordinator'):
        report = benchmark('server_scale')
        row = report['phases']['server_wave4_8_shards']
        if change == 'wrong zone':
            row['shards_active'][0] = 'other'
        elif change == 'lost host':
            row['observations'][5]['hosts_alive'] = False
        else:
            del row['observations'][2:8]
        assert not scale.outcome('server_scale', report)['all_passed']


@pytest.mark.parametrize('change', [
    lambda r: r.update(headroom_stop_reason='RAM', connected_clients=1),
    lambda r: r.update(target_clients=32),
    lambda r: r.update(soak_sec=0),
    lambda r: r['samples'].pop(0),
    lambda r: r['samples'][4]['hosts'][GATEWAY][0].update(client=99, guest=89),
    lambda r: r['samples'][4]['ticks'].update(tar_m02aa=28),
    lambda r: r['samples'][4]['ticks'].update(tar_m02aa=None),
    lambda r: r['server_status_caps'].update(players=[None, None]),
    lambda r: r.update(samples=[]),
    lambda r: r['samples'].pop(),
    lambda r: r['samples'][4].update(clients_alive=1),
    lambda r: r['samples'][4].update(hosts_alive=False),
    lambda r: r['samples'][1].update(packets_dropped=1),
    lambda r: r['samples'][4]['hosts'][GATEWAY][0].update(guest=12),
    lambda r: r['samples'][4]['hosts'][GATEWAY][0].update(client=2),
    lambda r: r['samples'][4]['hosts'][GATEWAY][0].update(name='other'),
    lambda r: r['samples'][4]['hosts'][GATEWAY][0].update(ready=False),
    lambda r: r['netstatus_summary']['hosts'][GATEWAY].pop(),
])
def test_zone_requires_concurrent_guests_and_full_interval(change):
    report = zone_report()
    assert scale.outcome('zone', report)['all_passed']
    change(report)
    assert not scale.outcome('zone', report)['all_passed']


def test_roster_requires_completed_handshake_and_omits_private_data():
    c = dict(id=1, guest=dict(id=2, name='Pilot01'), welcomed=True, guestReceived=False, address='private')
    row = scale.roster(dict(role='host', mode='free', clients=[c]))
    assert row == [dict(name='Pilot01', guest=2, client=1, ready=False)]


def test_interrupted_and_existing_output():
    with TemporaryDirectory() as tmp:
        out = Path(tmp) / 'report.json'
        scale.start_report(out, 'zone')
        assert json.loads(out.read_text())['all_passed'] is False
        assert scale.finish_report(out, dict(all_passed=False)) == 1
        with pytest.raises(FileExistsError):
            scale.start_report(out, 'zone')


def test_benchmark_requires_new_world_sample_after_menu():
    from unittest.mock import Mock
    from tools.benchmark_client import WorldArrival

    channel = Mock()
    status = dict(state='joined', loaded=True, slot=dict(status='guest', id=7), sheet=dict(valid=True))
    world = dict(screen='in_game_menu', module='TAR_M02AA', game_id='k1')
    for _ in range(2):
        arrival = WorldArrival('tar_m02aa', 'K1')
        for _ in range(5):
            assert not arrival.ready(channel, status, world)
        channel.cmd.assert_called_once_with('closescreen')
        assert not arrival.ready(channel, dict(status, loaded=False), dict(world, screen='in_game'))
        assert arrival.ready(channel, status, dict(world, screen='in_game'))
        channel.reset_mock()


@pytest.mark.parametrize('change', [
    dict(state='joining'), dict(loaded=False), dict(slot=dict(status='guest', id=0)),
    dict(slot=dict(status='waiting', id=7)), dict(sheet=dict(valid=False)),
    dict(module='other'), dict(game_id='k2'), dict(screen='dialog'),
])
def test_benchmark_never_dismisses_or_accepts_unready_client(change):
    from unittest.mock import Mock
    from tools.benchmark_client import WorldArrival

    channel = Mock()
    arrival = WorldArrival('tar_m02aa', 'k1')
    for screen in ('in_game_menu', 'in_game'):
        status = dict(state='joined', loaded=True, slot=dict(status='guest', id=7), sheet=dict(valid=True))
        world = dict(screen=screen, module='tar_m02aa', game_id='k1')
        assert not arrival.ready(channel, status | change, world | change)
    channel.cmd.assert_not_called()
