"""COND-1 (#190) slice 2 hidden-game check: crowd-control diminishing returns.

Two hidden clients join Taris (Persistent Galaxy host). On the host:

- a boss-like thug (tuned to 20,000 HP) is stunned three times with `coopsandbox condition <id> stunned - 6`: the
  stuns last 6 s, then 3 s, then not at all ("Immune"); a knockdown still lands in full (its own category); after the
  18 s window a stun lands in full again. Both clients' combat logs carry the "immune to stun" line;
- an ordinary thug takes three stuns in full (normal enemies are unchanged);
- player B is stunned three times by player A (`... stunned - 6 <A's id>`): 6 s, 3 s, immune. A stun from a
  non-player on B still lands in full;
- reaching slowed level 4 on the boss is a root: full, then half, then no new slow. Check displacement, not just the displayed level.

    python tools/cond1_cc_diminishing_hidden_check.py --lab <main checkout with play/fork, test-install, games/k2> --out <file.json>
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
import subprocess
import os
from pathlib import Path
import socket
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

import mmo_combined_k1_k2_poc_harness as poc_h  # noqa: E402
import mmo_systematic_overhaul_harness as mmo_h  # noqa: E402
from kotor_player2 import (  # noqa: E402
    engine as eng_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
from kotor_player2.profile import ProfileStore  # noqa: E402

ZONE = 'tar_m02aa'
NAMES = ('Stunner', 'Dazed')
TEMPLATE = 'g_thug01'


def _pump(cluster, seconds=1.0, step=0.16):
    end = time.monotonic() + float(seconds)
    while time.monotonic() < end:
        cluster.step_all()
        time.sleep(step)


def _entry(cluster, name):
    net = cluster.shards[ZONE]['host'].state('netstatus') or {}
    return next((c for c in net.get('clients') or () if str((c.get('guest') or {}).get('name') or '') == name), None)


def _back_to_game(cluster, ch, tries=3):
    """A new character is offered the background menu on arrival; leave it for later, as a player may."""
    for _ in range(tries):
        screen = str((ch.state() or {}).get('screen') or '')
        if screen in ('in_game', '4'):
            break
        ch.cmd('key Escape')
        _pump(cluster, 1.0)


def _combat_rows(ch, needle):
    try:
        return [str(r.get('text') or '') for r in (ch.state('coopchatui status').get('visible') or ())
                if r.get('channel') == 'combat' and needle in str(r.get('text') or '')]
    except Exception:
        return []


def _alternating_hits(cluster, daemon, chans, origin, check):
    """Issue the normal guest feat command. Only real landed hits count."""
    blade = 'g_w_shortswrd01'
    players = []
    for name in NAMES:
        client = _entry(cluster, name)
        guest = client['guest']['id']
        daemon._sandbox_op('grant', client['id'], 0, 0, blade)
        daemon._sandbox_op('perk', client['id'], 8, '-')
        players.append((chans[name][0], guest))
    _pump(cluster, 1.2)
    for channel, _ in players:
        channel.cmd(f'coopequip {blade} 4')
    _pump(cluster, 1.2)
    x, y, z = origin
    target = daemon._sandbox_op('spawn', TEMPLATE, f'{x+0.8:.2f}', f'{y+1.2:.2f}', f'{z:.2f}', 1, 20000)['id']
    daemon._sandbox_op('tune_npc', target, 20000, '-', '-')
    _pump(cluster, 1.0)
    hits = []
    for index, (channel, actor) in enumerate(players):
        deadline = time.monotonic() + 14
        attempt = 0
        while time.monotonic() < deadline:
            if time.monotonic() >= attempt:
                channel.cmd(f'coopfeat 8 {target}')
                attempt = time.monotonic() + 3.5
            _pump(cluster, 0.16)
            status = daemon._sandbox_op('npc_status', target)
            hit = next((s for s in status['stuns'] if s['creator'] == actor), None)
            if hit:
                hits.append(dict(player=index + 1, duration=hit['seconds'], left=hit['left'],
                                 hp=status['hp'], tier=status['ccRecent']['stun']))
                break
        else:
            print('No hit from player', index + 1, 'HP', status.get('hp'), 'tiers', status.get('ccRecent'))
            break
    check('Alternating Critical Strikes land for full and half duration on the same boss',
          [(h['tier'], h['duration']) for h in hits] == [(1, 6), (2, 3)]
          and all(0 < h['left'] <= h['duration'] for h in hits), hits)
    if len(hits) == 2:
        _pump(cluster, 1.8)
        before = daemon._sandbox_op('npc_status', target)['stuns']
        _pump(cluster, 1.6)
        after = daemon._sandbox_op('npc_status', target)['stuns']
        second = players[1][1]
        check('Second player stun expires independently near three seconds',
              any(s['creator'] == second for s in before) and not any(s['creator'] == second for s in after),
              dict(before=before, after=after))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--lab', required=True)
    ap.add_argument('--out', required=True)
    args = ap.parse_args()
    lab = Path(args.lab).resolve()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-cond1-cc-diminishing'
    (run / 'cluster-state').mkdir(parents=True, exist_ok=True)
    frame_name = 'cond1-cc-immune.png'
    checks, evidence = [], {}

    def check(name, passed, detail=None):
        checks.append(dict(name=name, passed=bool(passed), detail=detail))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False, default=str)[:600]}",
              flush=True)

    procs, logs, channels, cluster, frame = [], [], [], None, {}
    try:
        eset = eng_mod.engine_set(lab)
        evidence['engine_sha256'] = eset['sha256']
        iso_k1 = mmo_h._build_isolated_game_dir(lab / 'test-install', run / 'isolated-k1')
        iso_k2 = mmo_h._build_isolated_game_dir(lab / 'games' / 'k2', run / 'isolated-k2')
        port = eng_mod.available_port(socket.SOCK_DGRAM)
        while 27000 <= port <= 27045:
            port = eng_mod.available_port(socket.SOCK_DGRAM)
        cfg = sbx_srv.SandboxServerConfig(
            server_name='COND-1 diminishing returns check', port=port, max_players=2, galaxy_mode='combined',
            zone_id=ZONE, bot_count=0, authoritative_vault=True, shard_port_span=14, single_port_mux=False,
            max_llm_calls_per_hour=0, council_enabled=False, council_max_llm_calls_per_hour=0,
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(lab, run / 'cluster-state', cfg, seed=2743, loopback_only=True,
                                                    isolated_runtime=True, game_dir=iso_k1, k2_game_dir=iso_k2)
        cluster.boot_gateway()
        chans = {}
        for i, name in enumerate(NAMES, start=1):
            cdir = run / f'c{i}'
            eng_mod.copy_runtime(eset['join'], cdir)
            _proc, ch = poc_h._launch_combined_client(cdir, iso_k1, iso_k2, name, f'127.0.0.1:{port}', cdir,
                                                      cluster, procs, logs, channels)
            eng_mod.wait_for(ch.state, lambda st: st.get('state') == 'joined', timeout=40)
            if not (ch.state().get('guest') or {}).get('sent'):
                prof = ProfileStore(run / f'profile_c{i}.json')
                prio = list(prof.snapshot()['build']['skill_priority'])
                prof.configure({'name': name, 'build': {'class_name': 'soldier', 'gender': 'female',
                                                        'skill_priority': prio}})
                eng_mod.create_guest(ch, prof.snapshot())
            poc_h._wait_epoch_ready(cluster, ch, ZONE, 'k1', timeout=60.0)
            chans[name] = (ch, cdir)
        host = cluster.shards[ZONE]['host']
        daemon = cluster.shards[ZONE]['daemon']
        for name in NAMES:
            host.cmd(f'coopsandbox set_level {name} 20')
        _pump(cluster, 2.0)
        for name in NAMES:
            ch = chans[name][0]
            _back_to_game(cluster, ch)
            for cmd in ('clear', 'filter all', 'hide 0'):
                try:
                    ch.state(f'coopchatui {cmd}')
                except Exception:
                    pass

        ga = (_entry(cluster, NAMES[0]) or {}).get('guest') or {}
        gb = (_entry(cluster, NAMES[1]) or {}).get('guest') or {}
        a_id, b_id = int(ga.get('id') or 0), int(gb.get('id') or 0)
        apos = [float(v) for v in (ga.get('position') or (0.0, 0.0, 0.0))]
        daemon._sandbox_op('move', b_id, f'{apos[0] + 1.5:.2f}', f'{apos[1]:.2f}', f'{apos[2]:.2f}')
        _pump(cluster, 1.0)

        def cond(target, kind, seconds, levels='-', source=None):
            extra = [] if source is None else [source]
            return daemon._sandbox_op('condition', target, kind, levels, seconds, *extra) or {}

        def spawn(dx, dy, hp=None):
            res = daemon._sandbox_op('spawn', TEMPLATE, f'{apos[0] + dx:.2f}', f'{apos[1] + dy:.2f}', f'{apos[2]:.2f}',
                                     5, 0) or {}
            oid = int(res.get('id') or 0)
            if hp:
                daemon._sandbox_op('tune_npc', oid, hp, '-', '-')
            return oid

        boss = spawn(3.0, 0.0, hp=20000)
        thug = spawn(-3.0, 0.0)
        _pump(cluster, 1.5)

        # ---- the boss: full, half, immune; another category in full ----
        s1, s2, s3 = cond(boss, 'stunned', 6), cond(boss, 'stunned', 6), cond(boss, 'stunned', 6)
        kd = cond(boss, 'knockdown', 4)
        evidence['boss_stuns'] = [dict(applied=s.get('applied'), seconds=s.get('appliedSeconds'),
                                       recent=s.get('ccRecent')) for s in (s1, s2, s3)]
        evidence['boss_knockdown'] = dict(applied=kd.get('applied'), seconds=kd.get('appliedSeconds'))
        check('A boss-like thug takes a stun for 6 s, then 3 s, then not at all',
              s1.get('applied') and abs(float(s1.get('appliedSeconds') or 0) - 6.0) < 0.05
              and s2.get('applied') and abs(float(s2.get('appliedSeconds') or 0) - 3.0) < 0.05
              and s3.get('applied') is False and (s3.get('ccRecent') or {}).get('stun') == 2, evidence['boss_stuns'])
        check('A knockdown on the same boss still lands in full (its own category)',
              kd.get('applied') and abs(float(kd.get('appliedSeconds') or 0) - 4.0) < 0.05, evidence['boss_knockdown'])
        frame = mmo_h._capture_png(chans[NAMES[0]][0], chans[NAMES[0]][1], 'cond1_cc_immune', run / frame_name)
        evidence['frame'] = {k: frame.get(k) for k in ('width', 'height', 'bytes', 'mean_rgb')}
        _pump(cluster, 1.0)
        logs_seen = {n: _combat_rows(chans[n][0], 'is immune to stun for now') for n in NAMES}
        evidence['immune_log'] = logs_seen
        check('Both clients\' combat logs say the boss "is immune to stun for now"',
              all(len(v) >= 1 for v in logs_seen.values()), logs_seen)

        diminished = {n: _combat_rows(chans[n][0], "'s stun is diminished") for n in NAMES}
        check('Both clients see the same diminished boss stun',
              all(diminished.values()) and diminished[NAMES[0]] == diminished[NAMES[1]], diminished)

        # ---- an ordinary enemy is unchanged ----
        t = [cond(thug, 'stunned', 6) for _ in range(3)]
        evidence['ordinary_stuns'] = [dict(applied=s.get('applied'), seconds=s.get('appliedSeconds')) for s in t]
        check('An ordinary thug takes three stuns in full',
              all(s.get('applied') and abs(float(s.get('appliedSeconds') or 0) - 6.0) < 0.05 for s in t),
              evidence['ordinary_stuns'])

        # ---- player versus player ----
        check('Two distinct live players', a_id > 0 and b_id > 0 and a_id != b_id)
        p = [cond(b_id, 'stunned', 6, source=a_id)]
        neutral = cond(b_id, 'stunned', 2)
        npc_between = cond(b_id, 'stunned', 2, source=thug)
        check('No previous attacker leaks into an unattributed or NPC effect',
              all(s.get('appliedSeconds') == 2 and s['ccRecent']['stun'] == 1 for s in (neutral, npc_between)))
        p.extend(cond(b_id, 'stunned', 6, source=a_id) for _ in range(2))
        npc = cond(b_id, 'stunned', 2, source=thug)
        evidence['pvp_stuns'] = [dict(applied=s.get('applied'), seconds=s.get('appliedSeconds')) for s in p]
        evidence['npc_stun_after'] = dict(applied=npc.get('applied'), seconds=npc.get('appliedSeconds'))
        check('Player B stunned by player A: 6 s, then 3 s, then immune',
              p[0].get('applied') and abs(float(p[0].get('appliedSeconds') or 0) - 6.0) < 0.05
              and p[1].get('applied') and abs(float(p[1].get('appliedSeconds') or 0) - 3.0) < 0.05
              and p[2].get('applied') is False, evidence['pvp_stuns'])
        check('A stun from a non-player on B still lands in full',
              npc.get('applied') and abs(float(npc.get('appliedSeconds') or 0) - 2.0) < 0.05,
              evidence['npc_stun_after'])

        _pump(cluster, 0.7)
        messages = {n: [_combat_rows(chans[n][0], NAMES[1] + phrase)
                        for phrase in ("'s stun is diminished", ' is immune to stun for now')] for n in NAMES}
        check('Both clients see the affected player and both stun outcomes',
              all(all(lines) for lines in messages.values()), messages)

        # Repeat while an earlier root is still active. Use a fresh target so no stun affects movement.
        walker = spawn(2.0, 2.0, hp=20000)
        _pump(cluster, 0.8)

        def walk(angle):
            dx, dy = math.cos(math.radians(angle)), math.sin(math.radians(angle))
            x, y, z = apos[0] + 2 * dx, apos[1] + 2 * dy, apos[2]
            daemon._sandbox_op('move', walker, f'{x:.3f}', f'{y:.3f}', f'{z:.3f}')
            _pump(cluster, 0.4)

            def position():
                nearby = host.state('dumpstate 1000')['nearby']
                return next(o['pos'] for o in nearby if int(o['id']) == walker)

            start = position()
            host.cmd(f'moveto {x+10*dx:.3f} {y+10*dy:.3f} {z:.3f} 0 @{walker}')
            _pump(cluster, 2.0)
            end = position()
            return round(math.dist(start[:2], end[:2]), 2)

        for angle in (90, 180, 270, 0, 45, 135, 225, 315):
            baseline = walk(angle)
            if baseline > 1.5:
                break
        check('Walker has a clear route', baseline > 1.5, baseline)
        roots = [cond(walker, 'slowed', sec, levels=4) for sec in (1.5, 7, 10)]
        stopped = walk(angle)
        _pump(cluster, 1.6)
        recovered = walk(angle)
        check('Overlapping roots spend two tiers, the third is refused',
              [r.get('applied') for r in roots] == [True, True, False]
              and roots[2]['ccRecent']['root'] == 2)
        check('After half duration the target walks again despite a third root attempt',
              stopped < 0.25 and recovered > baseline * 0.6,
              dict(normal_m=baseline, rooted_m=stopped, after_m=recovered))

        retry = cond(walker, 'slowed', 6, levels=4)
        walked = walk(angle)
        check('An immune root on the moving target adds no slow and allows full travel',
              retry.get('applied') is False and retry.get('slowedLevel') == 0 and walked > baseline * 0.85,
              dict(normal_m=baseline, immune_m=walked))

        # ---- reaching slowed level 4 is a root ----
        r1 = cond(boss, 'slowed', 2.0, levels=4)
        _pump(cluster, 2.6)
        r2 = cond(boss, 'slowed', 6.0, levels=4)
        lvl2 = r2.get('slowedLevel')
        _pump(cluster, 3.6)   # the diminished root lasts 3 s
        mid = daemon._sandbox_op('npc_status', boss) or {}
        r3 = cond(boss, 'slowed', 6.0, levels=4)
        evidence['root'] = dict(first=dict(level=r1.get('slowedLevel'), root=(r1.get('ccRecent') or {}).get('root')),
                                second=dict(level=lvl2, root=(r2.get('ccRecent') or {}).get('root')),
                                after_3_6s=mid.get('slowedLevel'),
                                third=dict(level=r3.get('slowedLevel'), root=(r3.get('ccRecent') or {}).get('root')))
        check('Slowed level 4 on the boss roots it, then for half as long, then adds no slow',
              r1.get('slowedLevel') == 4 and lvl2 == 4 and mid.get('slowedLevel') == 0
              and r3.get('applied') is False and r3.get('slowedLevel') == 0 and r3.get('speedFactor', 0) > 0 and (r3.get('ccRecent') or {}).get('root') == 2, evidence['root'])


        # ---- the window ends ----
        _pump(cluster, 0.5)
        again = cond(boss, 'stunned', 6)
        evidence['after_window'] = dict(applied=again.get('applied'), seconds=again.get('appliedSeconds'),
                                        recent=again.get('ccRecent'))
        check('18 s after the last stun landed, the boss takes a stun in full again',
              again.get('applied') and abs(float(again.get('appliedSeconds') or 0) - 6.0) < 0.05,
              evidence['after_window'])
        _alternating_hits(cluster, daemon, chans, apos, check)
        check('A frame from player A was captured', int(frame.get('bytes') or 0) > 25000 and
              max(frame.get('mean_rgb') or [0]) > 12, evidence.get('frame'))
    finally:
        for c in channels:
            try:
                c.cmd('quit')
            except Exception:
                pass
        if cluster is not None:
            try:
                cluster.shutdown()
            except Exception:
                pass
        for proc in procs:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=5)
        for f in logs:
            f.close()
    passed = sum(c['passed'] for c in checks)
    out = dict(spec='COND-1 (#190) slice 2', feature='crowd-control diminishing returns', date=stamp[:8],
               tool='tools/cond1_cc_diminishing_hidden_check.py', run=stamp, zone=f'{ZONE} (combined)',
               passed=passed, failed=len(checks) - passed, checks=checks, evidence=evidence, frames=[frame_name])
    Path(args.out).write_text(json.dumps(out, indent=2, ensure_ascii=False, default=str) + '\n', encoding='utf-8')
    print('SUMMARY', passed, 'of', len(checks), flush=True)
    return 0 if checks and passed == len(checks) else 1


if __name__ == '__main__':
    sys.exit(main())
