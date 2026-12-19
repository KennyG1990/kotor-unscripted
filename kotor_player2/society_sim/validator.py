"""Adversarial simulation validity, capacity, and fault-tolerance probe (`SIM-1`)."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import time

from .client import SocietySimClient, SocietySimError, SocietySimUnavailable, probe_modules
from .ecology import GENERIC_SITES, build_wilderness_manifest


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, int(len(sorted_vals) * pct)))
    return round(float(sorted_vals[idx]), 3)


def _seed_habitat(cli: SocietySimClient, actor_count: int, *, execution: str = 'mixed', with_sustained: bool = True) -> dict:
    cli.call('defineNeed', needId='satiety', capacity=100, decay=1, weight=2)
    cli.call('defineNeed', needId='hydration', capacity=100, decay=1, weight=2)
    cli.call('defineNeed', needId='rest', capacity=100, decay=1, weight=1)
    cli.call('defineResource', resourceId='browse', capacity=120)
    cli.call('defineResource', resourceId='water', capacity=120)
    cli.call('defineResource', resourceId='shelter_slot', capacity=200)
    cli.call(
        'defineAction',
        actionId='forage', version=1, resourceId='browse', units=1, duration=2,
        effects=[{'needId': 'satiety', 'delta': 45}, {'needId': 'rest', 'delta': -8}],
        retryDelay=2,
    )
    cli.call(
        'defineAction',
        actionId='drink', version=1, resourceId='water', units=1, duration=2,
        effects=[{'needId': 'hydration', 'delta': 45}, {'needId': 'rest', 'delta': -4}],
        retryDelay=2,
    )
    cli.call(
        'defineAction',
        actionId='nap', version=1, resourceId='shelter_slot', units=1, duration=2,
        effects=[{'needId': 'rest', 'delta': 40}],
        retryDelay=2,
    )
    cli.call(
        'setupAutonomy',
        execution=execution,
        sites=[
            {'siteId': 'site_den_0', 'neighbors': ['site_forage_0', 'site_roam_0'], 'targets': ['tgt_den_0'], 'sheltered': True},
            {'siteId': 'site_forage_0', 'neighbors': ['site_den_0', 'site_water_0', 'site_roam_0'], 'targets': ['tgt_browse_0']},
            {'siteId': 'site_water_0', 'neighbors': ['site_forage_0', 'site_roam_0'], 'targets': ['tgt_water_0']},
            {'siteId': 'site_roam_0', 'neighbors': ['site_den_0', 'site_forage_0', 'site_water_0'], 'targets': ['tgt_browse_1']},
        ],
    )
    if with_sustained:
        cli.call(
            'defineSustainedActivity',
            activityId='den_rest', version=1, siteId='site_den_0', intervalTicks=1,
            minDuration=2, maxDuration=5, effectsPerInterval=[{'needId': 'rest', 'delta': 22}],
            checkInterval=1, stopThreshold=85, safeInterruptInterval=1, importance=45,
            safeToInterruptBeforeMin=True,
        )
    cli.call('supplyTarget', targetId='tgt_browse_0', resourceId='browse', revision=1, units=120)
    cli.call('supplyTarget', targetId='tgt_browse_1', resourceId='browse', revision=1, units=120)
    cli.call('supplyTarget', targetId='tgt_water_0', resourceId='water', revision=1, units=120)
    cli.call('supplyTarget', targetId='tgt_den_0', resourceId='shelter_slot', revision=1, units=200)
    actors: list[str] = []
    for i in range(actor_count):
        aid = f'a_{i:03d}'
        cli.call('bindActor', actorId=aid, hostKey=aid, kind=('grazer' if i % 2 == 0 else 'stalker'))
        cli.call('addNeed', actorId=aid, needId='satiety', level=25 + (i % 4) * 15)
        cli.call('addNeed', actorId=aid, needId='hydration', level=30 + ((i + 1) % 4) * 15)
        cli.call('addNeed', actorId=aid, needId='rest', level=35 + ((i + 2) % 4) * 15)
        cli.call('enrollActor', actorId=aid, home=GENERIC_SITES[i % len(GENERIC_SITES)], threshold=75, importance=(i % 5) * 10)
        actors.append(aid)
    session_id = cli.call('executionStatus')['sessionId'] if execution == 'mixed' else None
    return {'session_id': session_id, 'actors': actors}


def _probe_scale_tier(root: Path, dll: Path, dotnet: str, actor_count: int, ticks: int) -> dict:
    wdir = root / f'scale_{actor_count}'
    wdir.mkdir(parents=True, exist_ok=True)
    mpath = wdir / 'manifest.json'
    spath = wdir / 'world.sim'
    mpath.write_text(json.dumps(build_wilderness_manifest(world=f'scale_{actor_count}')), encoding='utf-8')
    adv_lats: list[float] = []
    fan_lats: list[float] = []
    save_ms: list[float] = []
    export_ms: list[float] = []
    size_bytes: dict[str, int] = {}
    starvation_samples = 0
    total_level_samples = 0
    place_flips = 0
    last_places: dict[str, str] = {}
    actions_seen: set[str] = set()
    sustained_starts = 0
    reconcile_rev = {'tgt_browse_0': 0, 'tgt_browse_1': 0, 'tgt_water_0': 0, 'tgt_den_0': 0}

    with SocietySimClient(dll, manifest_path=mpath, checkpoint_path=spath, dotnet=dotnet) as cli:
        info = _seed_habitat(cli, actor_count, execution='mixed', with_sustained=False)
        sid = info['session_id']
        actors = info['actors']
        for t in range(1, ticks + 1):
            t0 = time.perf_counter()
            adv = cli.call('advanceAutonomy', until=t, budget=512, batch=t, sessionId=sid, contextId='bench')
            t1 = time.perf_counter()
            adv_lats.append((t1 - t0) * 1000.0)
            if t % 25 == 0:
                cur_tick = int(adv['tick'])
                for tid, units in (('tgt_browse_0', 120), ('tgt_browse_1', 120), ('tgt_water_0', 120), ('tgt_den_0', 200)):
                    reconcile_rev[tid] += 1
                    cli.call(
                        'reconcileTarget',
                        world=f'scale_{actor_count}',
                        targetId=tid,
                        units=units,
                        revision=reconcile_rev[tid],
                        tick=cur_tick,
                        source='bench',
                        reason='regrowth',
                    )
            for ev in adv.get('events') or ():
                if ev.get('kind') == 'sustainedStart':
                    sustained_starts += 1
                step = ev.get('step') or {}
                if step.get('actionId'):
                    actions_seen.add(str(step['actionId']))

            if t in (10, 50, ticks) or (actor_count <= 48 and t % 10 == 0):
                tf0 = time.perf_counter()
                for aid in actors:
                    st = cli.call('autonomyStatus', actorId=aid)['actor']
                    pl = str(st['place'])
                    if aid in last_places and last_places[aid] != pl:
                        place_flips += 1
                    last_places[aid] = pl
                    beh = cli.call('behaviorStatus', actorId=aid)
                    for lv in beh.get('levels') or ():
                        total_level_samples += 1
                        if int(lv['level']) <= 0:
                            starvation_samples += 1
                fan_lats.append((time.perf_counter() - tf0) * 1000.0)

            if t in (100, 500, ticks):
                ts0 = time.perf_counter()
                cli.begin_save_durable(timeout_sec=20.0)
                save_ms.append(round((time.perf_counter() - ts0) * 1000.0, 3))
                size_bytes[str(t)] = spath.stat().st_size if spath.is_file() else 0

        exp = wdir / 'export.sim'
        te0 = time.perf_counter()
        cli.export_checkpoint(exp)
        export_ms.append(round((time.perf_counter() - te0) * 1000.0, 3))
        stats = cli.call('sessionStats')

    adv_sorted = sorted(adv_lats)
    fan_sorted = sorted(fan_lats)
    return {
        'actors': actor_count,
        'ticks': ticks,
        'advance_ms': {
            'p50': _percentile(adv_sorted, 0.50),
            'p95': _percentile(adv_sorted, 0.95),
            'p99': _percentile(adv_sorted, 0.99),
            'max': round(max(adv_sorted) if adv_sorted else 0.0, 3),
        },
        'per_actor_poll_fanout_ms': {
            'p50': _percentile(fan_sorted, 0.50),
            'p95': _percentile(fan_sorted, 0.95),
            'max': round(max(fan_sorted) if fan_sorted else 0.0, 3),
        },
        'begin_save_ms': save_ms,
        'export_checkpoint_ms': export_ms,
        'checkpoint_bytes_by_tick': size_bytes,
        'actions_seen': sorted(actions_seen),
        'sustained_starts': sustained_starts,
        'place_flips_observed': place_flips,
        'starvation_ratio': round(starvation_samples / max(1, total_level_samples), 4),
        'epoch': stats.get('epoch'),
    }


def _probe_mixed_handoff_and_sustained(root: Path, dll: Path, dotnet: str) -> dict:
    """Critically test mixed-mode mid-flight interruption and sustained occupancy rules."""
    wdir = root / 'handoff_probe'
    wdir.mkdir(parents=True, exist_ok=True)
    mpath = wdir / 'manifest.json'
    spath = wdir / 'world.sim'
    mpath.write_text(json.dumps(build_wilderness_manifest(world='handoff')), encoding='utf-8')
    findings: dict = {}

    with SocietySimClient(dll, manifest_path=mpath, checkpoint_path=spath, dotnet=dotnet) as cli:
        cli.call('defineNeed', needId='satiety', capacity=100, decay=1)
        cli.call('defineNeed', needId='rest', capacity=100, decay=1)
        cli.call('defineResource', resourceId='browse', capacity=10)
        cli.call('defineAction', actionId='forage', version=1, resourceId='browse', units=1, duration=4,
                 effects=[{'needId': 'satiety', 'delta': 50}])
        cli.call('setupAutonomy', execution='mixed', sites=[
            {'siteId': 'site_den_0', 'neighbors': ['site_forage_0'], 'targets': [], 'sheltered': True},
            {'siteId': 'site_forage_0', 'neighbors': ['site_den_0'], 'targets': ['tgt_browse_0']},
        ])
        cli.call('defineSustainedActivity', activityId='den_rest', version=1, siteId='site_den_0',
                 intervalTicks=1, minDuration=2, maxDuration=6,
                 effectsPerInterval=[{'needId': 'rest', 'delta': 20}], stopThreshold=90)
        cli.call('supplyTarget', targetId='tgt_browse_0', resourceId='browse', revision=1, units=5)
        cli.call('bindActor', actorId='h1', hostKey='h1', kind='grazer')
        cli.call('addNeed', actorId='h1', needId='satiety', level=15)
        cli.call('addNeed', actorId='h1', needId='rest', level=80)
        cli.call('enrollActor', actorId='h1', home='site_forage_0', threshold=75)
        cli.call('bindActor', actorId='h2', hostKey='h2', kind='stalker')
        cli.call('addNeed', actorId='h2', needId='satiety', level=85)
        cli.call('addNeed', actorId='h2', needId='rest', level=15)
        cli.call('enrollActor', actorId='h2', home='site_den_0', threshold=75)

        sid = cli.call('executionStatus')['sessionId']
        # Advance 1 tick so h1 starts in-flight action (duration=4) and h2 enters sustainedStart.
        adv1 = cli.call('advanceAutonomy', until=1, budget=32, batch=1, sessionId=sid)
        ex_h1 = cli.call('executionStatus', actorId='h1')
        # Transfer h1 mid-flight to host while step is in progress (tick=1 < dueTick=4):
        cli.call('setExecutor', sessionId=sid, actorId='h1', executor='host',
                 revision=ex_h1['revision'] + 1, batch=ex_h1['batch'], turns=ex_h1['turns'],
                 token=(ex_h1.get('step') or {}).get('token'), unexecuted=False)
        # Try returning h1 back at tick 4 AFTER dueTick hits waiting=True without respondExecution:
        cli.call('advanceAutonomy', until=5, budget=32, batch=2, sessionId=sid)
        ex_due = cli.call('executionStatus', actorId='h1')
        due_return_blocked = False
        try:
            cli.call('setExecutor', sessionId=sid, actorId='h1', executor='sim',
                     revision=ex_due['revision'] + 1, batch=ex_due['batch'], turns=ex_due['turns'],
                     token=(ex_due.get('step') or {}).get('token'), unexecuted=True)
        except SocietySimError as err:
            due_return_blocked = 'Reconcile the due host step' in str(err)
        cli.call('respondExecution', sessionId=sid, actorId='h1', revision=ex_due['revision'],
                 token=ex_due['step']['token'], success=False)
        ex_settled = cli.call('executionStatus', actorId='h1')
        cli.call('setExecutor', sessionId=sid, actorId='h1', executor='sim',
                 revision=ex_settled['revision'] + 1, batch=ex_settled['batch'], turns=ex_settled['turns'],
                 token=None, unexecuted=False)

        # Check sustained occupancy blocks setExecutor until released:
        ex_h2 = cli.call('executionStatus', actorId='h2')
        sus_blocked = False
        try:
            cli.call('setExecutor', sessionId=sid, actorId='h2', executor='host',
                     revision=ex_h2['revision'] + 1, batch=ex_h2['batch'], turns=ex_h2['turns'],
                     token=None, unexecuted=False)
        except SocietySimError as err:
            sus_blocked = 'Release sustained occupancy' in str(err)

        findings = {
            'tick1_events': [e.get('kind') for e in (adv1.get('events') or ())],
            'due_return_requires_respond_execution': due_return_blocked,
            'sustained_blocks_set_executor_until_released': sus_blocked,
            'stock_released_on_interrupted_step': cli.call('behaviorStatus', targetId='tgt_browse_0')['stock']['units'] == 5,
        }
    return findings


def _probe_longevity_and_faults(root: Path, dll: Path, dotnet: str) -> dict:
    """Test open-ended hazard eviction (>256), reconcileNeedLevel zero-delta log, and SIGKILL recovery."""
    wdir = root / 'longevity_faults'
    wdir.mkdir(parents=True, exist_ok=True)
    mpath = wdir / 'manifest.json'
    spath = wdir / 'world.sim'
    mpath.write_text(json.dumps(build_wilderness_manifest(world='longevity')), encoding='utf-8')

    with SocietySimClient(dll, manifest_path=mpath, checkpoint_path=spath, dotnet=dotnet) as cli:
        cli.call('defineNeed', needId='satiety', capacity=100, decay=0)
        cli.call('defineNeed', needId='rest', capacity=100, decay=0)
        cli.call('setupAutonomy', execution='sim', sites=[
            {'siteId': 'site_forage_0', 'neighbors': ['site_den_0'], 'targets': []},
            {'siteId': 'site_den_0', 'neighbors': ['site_forage_0'], 'targets': [], 'sheltered': True},
        ])
        cli.call('bindActor', actorId='w1', hostKey='w1', kind='grazer')
        cli.call('addNeed', actorId='w1', needId='satiety', level=80)
        cli.call('addNeed', actorId='w1', needId='rest', level=80)
        cli.call('enrollActor', actorId='w1', home='site_forage_0', threshold=75)

        for rev in range(1, 401):
            cli.call('reconcileNeedLevel', world='longevity', actorId='w1', needId='rest',
                     level=50 + (rev % 40), revision=rev, tick=0, source='probe', reason='sync', wake=False)

        for i in range(300):
            cid = f'hz-{i:03d}'
            cli.call('reportHazard', conditionId=cid, scope='site', siteIds=['site_forage_0'],
                     severity=70, kind='disturbance', tick=0, until=None, revision=1, source='probe', active=True)
            cli.call('reportHazard', conditionId=cid, scope='site', siteIds=['site_forage_0'],
                     severity=0, kind='disturbance', tick=0, until=None, revision=2, source='probe', active=False)

        # Raise one open-ended active hazard and advance to verify actor seeks shelter.
        cli.call('reportHazard', conditionId='hz-live', scope='site', siteIds=['site_forage_0'],
                 severity=85, kind='disturbance', tick=0, until=None, revision=1, source='probe', active=True)
        cli.call('advanceAutonomy', until=50, budget=64, batch=1)
        sheltered_place = cli.call('autonomyStatus', actorId='w1')['actor']['place']
        stats = cli.call('sessionStats')
        evicted_old = len(cli.call('hazardStatus', conditionId='hz-000')['hazards']) == 0
        cli.begin_save_durable()

    # Probe forced kill recovery: connect, SIGKILL subprocess cleanly, verify exception and zero hang.
    cli_kill = SocietySimClient(dll, manifest_path=mpath, checkpoint_path=spath, dotnet=dotnet)
    cli_kill.process.kill()
    cli_kill.process.wait(timeout=3.0)
    sigkill_clean = False
    try:
        cli_kill.call('sessionStats')
    except SocietySimUnavailable:
        sigkill_clean = True
    finally:
        cli_kill.close()

    return {
        'reconcile_calls': 400,
        'hazard_cycles_beyond_256': 300,
        'evicted_old_hazards': evicted_old,
        'actor_sheltered_place': sheltered_place,
        'sigkill_raises_unavailable_cleanly': sigkill_clean,
        'epoch': stats.get('epoch'),
    }


def run_validity_audit(
    cli_dll: Path | str,
    *,
    dotnet: str = 'dotnet',
    work_dir: Path | None = None,
) -> dict:
    """Execute the full SIM-1 critical capacity, latency, handoff, and fault audit against `.NET 10`."""
    dll = Path(cli_dll)
    caps = probe_modules(dll, dotnet=dotnet)
    with tempfile.TemporaryDirectory(prefix='sim1_validity_', dir=(str(work_dir) if work_dir else None)) as td:
        root = Path(td)
        tiers = [
            _probe_scale_tier(root, dll, dotnet, actor_count=16, ticks=1000),
            _probe_scale_tier(root, dll, dotnet, actor_count=48, ticks=120),
            _probe_scale_tier(root, dll, dotnet, actor_count=128, ticks=120),
        ]
        handoff = _probe_mixed_handoff_and_sustained(root, dll, dotnet)
        longevity = _probe_longevity_and_faults(root, dll, dotnet)

    return {
        'schema_version': 1,
        'spec': 'SIM-1 (#610)',
        'capabilities_verified': sorted((caps.get('capabilities') or {}).keys()),
        'scale_tiers': tiers,
        'mixed_handoff_and_sustained': handoff,
        'longevity_and_faults': longevity,
    }
