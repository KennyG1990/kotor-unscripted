"""Live run, Player2 answering, hidden game: a level-20 companion with every Force power, feat and skill fights wave
after wave, and what they use is held against their discipline.

Design, 2026-11-15: test a level-20 character with all Force powers against multiple opponents and compare skill choices with design

  1. their discipline is stated by them from their life, or picked (--arms)
  2. they take nineteen levels themselves; the engine fork's grantall then gives them every Force power and feat the
     game names, every skill at 20 and a Force pool; the game's measure of them is set light or dark (--side)
  3. they are handed a pistol, a rifle and two short swords, and hold what they hold
  4. waves of enemies: everything the game queues for them is read and named
  5. judged: what they hold fits their discipline; no power of the other side is ever queued; the attacks used go
     with their discipline

  python tools/discipline_live_check.py [--profile NAME] [--side light|dark] [--arms pistol|rifle|blade|...] [--waves 4]
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
from smoke_reone import advance_dialogue, gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from fight_bot_check import ENEMIES, HOSTILE  # noqa: E402
from loot_bot_check import use_build  # noqa: E402
from played_session_check import joules  # noqa: E402
from test_character_sheet import sheet as persona  # noqa: E402
from kotor_player2 import arms, discipline  # noqa: E402
from kotor_player2.build import worn  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

XP_FOR = lambda level: level * (level - 1) // 2 * 1000  # noqa: E731
HAND = ('g_w_blstrpstl001', 'g_w_blstrrfl001', 'g_w_shortswrd01', 'g_w_shortswrd01')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--profile', default=None)
    parser.add_argument('--side', default='light', choices=('light', 'dark'))
    parser.add_argument('--arms', default=None, choices=discipline.ARMS)
    parser.add_argument('--waves', type=int, default=4)
    parser.add_argument('--warp', default='', help='an area away from the first room, whose scripted lesson keeps taking their body out of the world')
    parser.add_argument('--engine-dir', default=None)
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-discipline'
    run.mkdir(parents=True)
    chosen = dict(use_build(args.engine_dir) if args.engine_dir else engine_set(ROOT))
    if '--coop-guest-brain' not in chosen['host_args']:
        chosen['host_args'] = list(chosen['host_args']) + ['--coop-guest-brain']
    from kotor_player2 import engine as engines
    engines.engine_set = lambda root: dict(chosen)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    checks, faults, made = [], [], []
    before = joules()
    detail = dict(run=str(run), engine=chosen['name'], profile=args.profile, side=args.side, arms_picked=args.arms)

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:700]}", flush=True)
        return bool(passed)

    def mind(game_id):
        client = Player2Client(game_id, ai_profile=args.profile)
        made.append(client)
        return client

    profile = ProfileStore(run / 'profile.json')
    profile.configure({'game_client_id': key, 'speaks_first': 'never', 'thoughts': False, 'heals': False})
    profile.set_sheet(persona())
    profile.mark_introduced()
    if args.arms:
        profile.choose_arms(args.arms)
    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=mind)
    try:
        name = profile.snapshot()['name']
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 DisciplineHost')
        gameplay(host)
        controller._handle('mode', 'player2')
        controller._handle('connect', None)
        gameplay(host)

        def tick():
            try:
                controller.tick()
            except Exception as error:
                faults.append(repr(error)[:300])

        def run_until(done, seconds):
            began = time.monotonic()
            while time.monotonic() - began < seconds:
                advance_dialogue(host)
                tick()
                if done():
                    return round(time.monotonic() - began, 1)
                time.sleep(0.15)
            return None

        def context():
            return controller.snapshot().get('context') or {}

        def body():
            return next((c.get('guest') or {} for c in host.state().get('clients', []) if c.get('name') == name), {}).get('id')

        def own():
            return context().get('own_sheet') or {}

        run_until(lambda: controller.snapshot()['connected'] and own().get('level'), 60)
        # The first room's lesson takes their body out of the world, again and again. Its teacher is put out of it.
        for tag in ('end_trask01', 'end_trask'):
            host.cmd('selectobjectbytag ' + tag)
            host.cmd('kill')
        host.cmd('selectleader')
        took = run_until(lambda: bool(profile.snapshot().get('discipline')), 120)
        kept = profile.snapshot().get('discipline') or {}
        check('their discipline was stated' + (' (picked: ' + args.arms + ')' if args.arms else ' by them, from their life'),
              bool(kept) and (not args.arms or kept.get('arms') == args.arms), dict(seconds=took, discipline=kept, model=next((c.last_model for c in made if c.last_model), None)))
        way = kept.get('arms')

        # Level 20, by their own choices.
        host.cmd('selectleader')
        host.cmd(f'givexp {XP_FOR(20)}')
        began = time.monotonic()
        while (own().get('level') or 1) < 20 and time.monotonic() - began < 60 * 15:
            run_until(lambda: (own().get('level') or 1) >= 20, 30)
        check('they reached level 20 by their own choices', own().get('level') == 20, dict(level=own().get('level'), minutes=round((time.monotonic() - began) / 60, 1)))

        # Away from the first room: its scripted lesson takes their body out of the world again and again, and they come
        # back as a new body without what was given to the old one.
        if args.warp:
            host.cmd('warp ' + args.warp)
            run_until(lambda: context().get('module') == args.warp and context().get('connected') and body(), 120)
            gameplay(host)
            run_until(lambda: context().get('connected') and context().get('actions_allowed') and body(), 60)
        detail['module'] = context().get('module')

        # Everything there is, and the side.
        reply = host.cmd(f'grantall {body()} 20 200')
        detail['granted'] = reply.get('output')
        host.cmd(f"setalign {90 if args.side == 'light' else 10} @{body()}")
        run_until(lambda: discipline.side(bridge.own_alignment()) == args.side, 20)
        check('they were given every power and feat, and set ' + args.side, 'grantall' in ' '.join(reply.get('output', [])) and discipline.side(bridge.own_alignment()) == args.side,
              dict(granted=reply.get('output'), alignment=bridge.own_alignment()))

        # Arms of every kind.
        for tpl in HAND:
            host.cmd('additem ' + tpl)
        time.sleep(1.0)
        controller._set(host_items=bridge.host_items())
        for tpl in HAND:
            run_until(lambda: context().get('connected') and context().get('actions_allowed') and context().get('own'), 60)
            try:
                controller._hand(tpl)
            except ValueError as error:
                print(f'[NOTE] {tpl}: {error}', flush=True)
            time.sleep(0.5)
        run_until(lambda: False, 30)
        run_until(lambda: not controller.pending, 90)
        facts = bridge.fight_facts() or {}
        t = arms.tables(facts)
        run_until(lambda: body() and bridge.gear() and any(s in worn(bridge.gear() or {}) for s in (4, 5)), 90)   # their body back, if a scene took it
        held = {slot: item for slot, item in worn(bridge.gear() or {}).items() if slot in (4, 5)}
        kinds = [t['kind'].get(item.get('baseItem')) for item in held.values()]
        detail['held'] = {str(slot): item['name'] for slot, item in held.items()}
        check('what they hold is of their discipline (' + str(discipline.WORDS.get(way)) + ')', held and all(discipline.fits(way, k) for k in kinds),
              dict(held=detail['held'], last=controller.snapshot()['last_action']))

        # Waves.
        powers = {p['id']: p for p in facts.get('powers') or []}
        feats = {f['id']: f for f in facts.get('feats') or []}
        seen = []

        def enemy():
            before_ids = {x.get('id') for x in host.state('dumpstate 80').get('nearby', [])}
            for template in ENEMIES:
                host.cmd('spawncreature ' + template)
                time.sleep(0.6)
                new = [x for x in host.state('dumpstate 80').get('nearby', []) if x.get('id') not in before_ids and x.get('type') == 'creature' and x.get('maxhp')]
                if new:
                    host.cmd('selectobjectbyid ' + str(new[0]['id']))
                    host.cmd('setfaction ' + str(HOSTILE))
                    return new[0]['id']
            return None

        for wave in range(args.waves):
            run_until(lambda: context().get('connected') and context().get('actions_allowed') and body(), 90)
            # The first room's lesson takes their body out of the world and back as a new one, without what was given
            # to the old: everything is given again to the body that fights this wave, and the side set again.
            host.cmd(f'grantall {body()} 20 200')
            host.cmd(f"setalign {90 if args.side == 'light' else 10} @{body()}")
            controller.fight_set = None
            run_until(lambda: bool(controller.fight_set) and controller.fight_set[0] == body(), 15)
            foes = [e for e in (enemy() for _ in range(3)) if e]
            began, fought, actions = time.monotonic(), 0, 0
            while time.monotonic() - began < 40:
                advance_dialogue(host)
                host.cmd('selectleader')
                host.cmd('setvitals hp=400')
                host.cmd(f'setvitals hp=400 @{body()}')
                tick()
                now_actions = bridge.own_actions(body() or 0)
                actions += len(now_actions)
                fought += bool(context().get('fighting'))
                for action in now_actions:
                    seen.append((wave,) + tuple(action))
                time.sleep(0.2)
            slot = next((c for c in host.state().get('clients', []) if c.get('name') == name), {})
            print('[WAVE] ' + json.dumps(dict(wave=wave, foes=foes, fought=fought, actions=actions, body=body(), own=(context().get('own') or {}).get('id'),
                                              fight_set=controller.fight_set, force=next((x.get('fp') for x in host.state('dumpstate 80').get('nearby', []) if x.get('id') == body()), None),
                                              guest=(slot.get('guest') or {}).get('hp'))), flush=True)
            for foe in foes:
                host.cmd('selectobjectbyid ' + str(foe))
                host.cmd('kill')
            host.cmd('selectleader')
            run_until(lambda: not context().get('fighting'), 30)

        used_powers = {}
        used_feats = {}
        for wave, kind, feat, item, spell in seen:
            if spell is not None and spell in powers:
                used_powers.setdefault(powers[spell]['name'], powers[spell]['side'] or 'either')
            if feat is not None:
                used_feats.setdefault((feats.get(feat) or {}).get('name') or str(feat), arms.use_of(feat, t))
        wrong = sorted(n for n, s in used_powers.items() if s == ('dark' if args.side == 'light' else 'light'))
        detail['used'] = dict(powers=used_powers, feats=used_feats, items=sorted({i for _, _, _, i, _ in seen if i}))
        print('[USED] ' + json.dumps(detail['used'], ensure_ascii=False), flush=True)
        check('they used the Force', bool(used_powers), used_powers)
        check('no power of the ' + ('dark' if args.side == 'light' else 'light') + ' side was ever used', not wrong, dict(wrong=wrong, used=used_powers))
        ranged = way in ('pistol', 'two_pistols', 'rifle', 'heavy')
        off = sorted(n for n, use in used_feats.items() if use and (use == 'ranged') != ranged)
        check('every trained attack they used goes with their discipline', not off, dict(off=off, used=used_feats))
        record = [e['text'] for e in controller._memory().select(kinds=('noted',), limit=60) if e['text'].startswith('In that fight')]
        detail['record'] = record[:4]
        check('what they used is in their record', bool(record), record[:2])
        check('the companion program ran through all of it without a fault', not controller.snapshot()['error'] and not faults,
              dict(error=controller.snapshot()['error'], faults=faults[:3]))
    except Exception as error:  # report, never hide
        check('run completed without a harness error', False, repr(error)[:600])
    finally:
        controller.executor.shutdown(wait=False, cancel_futures=True)
        controller.health_executor.shutdown(wait=False, cancel_futures=True)
        controller.memory_executor.shutdown(wait=True, cancel_futures=True)
        controller.close_memory()
        host_proc = bridge.host_proc
        if bridge.host:
            Soft(bridge.host).cmd('quit')
        bridge.close()
        if host_proc:
            try:
                host_proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                host_proc.terminate()
        after = joules()
        passed = sum(1 for c in checks if c['passed'])
        detail.update(passed=passed, failed=len(checks) - passed, checks=checks, faults=faults[:10],
                      model=next((c.last_model for c in made if getattr(c, 'last_model', None)), None), joules=dict(before=before, after=after))
        (run / 'report.json').write_text(json.dumps(detail, indent=1, ensure_ascii=False), encoding='utf-8')
        print(f"RESULT {passed} passed / {len(checks) - passed} failed on {detail['model']}. Joules {before} -> {after}. -> {run / 'report.json'}", flush=True)
    return 0 if checks and all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
