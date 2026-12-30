"""Bot check, in a hidden game, with no Player2 call: what happens around them when a fight breaks out (the
rebalance of 2026-11-13, review finding E1).

The game runs hidden, on a free UDP port, in disposable copies, at the start of the Endar Spire. A companion joins
and is told to follow. Enemies are made beside the player with the game's own test commands (a Sith soldier of the
area, spawned and turned hostile), one fight at a time, and the player walks away across the room as each begins:

  before:  the companion program as it was (it took no notice of a fight). Measured and reported, not judged.
  now:     they must join the fight with no order and no reply asked of anyone, and must not be walked after
           their partner while it lasts. When it is over it must be in their record as one fight (the area has
           scripted duels in other rooms the whole time), and must have earned one point of trust.
  a list:  told to open the footlocker and come back (a scripted mind sets the list), a fight begins on the way.
           The list must be broken off and they must be told so, once.

  python tools/fight_bot_check.py
"""
from datetime import datetime, timezone
import json
import math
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
from test_character_sheet import sheet as persona  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import FOLLOW_START, GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.profile import BOND_START, ProfileStore  # noqa: E402

GAME_ID = '12345678-1234-4234-8234-123456789abc'   # for the scripted mind: never sent anywhere
LIST_ORDER = 'Go and open that footlocker, then come back to me.'
ENEMIES = ('n_sithsoldier001', 'n_sithsoldier002', 'end_bridgesith1')   # creature templates of the first area
HOSTILE = 1   # the game's first hostile faction


class Quiet:
    """Stands in for Player2: says a word and takes no action, except that the one order sets the list a sensible
    companion would set for it."""
    last_model = 'scripted (no model)'
    heard = []

    def __init__(self, game_id):
        pass

    def health(self):
        return 'scripted'

    def embed(self, texts):
        return [[1.0] + [0.0] * 255 for _ in texts]

    def decide(self, profile, message, context, memory=None, talk=False):
        Quiet.heard.append(message)
        keep = dict(kind='keep', target_id=None, skill=None)
        locker = next((x['id'] for x in context.get('nearby') or [] if x.get('tag') == 'end_locker01'), None)
        if message == LIST_ORDER and locker:
            return dict(reply='On it.', intent=dict(kind='approach', target_id=locker, skill=None),
                        then=[dict(kind='interact', target_id=locker, skill=None), dict(kind='follow', target_id=None, skill=None)],
                        task=None, build=None, remember=[])
        return dict(reply='Right.', intent=keep, then=[], task=None, build=None, remember=[])


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')   # sent to a file, Windows would refuse some of what they say
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-fight-bot'
    run.mkdir(parents=True)
    checks, faults, notes, fights = [], [], [], []
    detail = dict(run=str(run), fights=fights, measured=notes)

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:800]}", flush=True)
        return bool(passed)

    def note(text, info=None):
        notes.append(dict(what=text, detail=info))
        print(f'[MEASURED] {text}: {json.dumps(info, ensure_ascii=False)[:800]}', flush=True)

    controller = bridge = None
    try:
        chosen = engine_set(ROOT)
        detail.update(engine=chosen['name'], engine_sha256=chosen['sha256'])
        udp = available_port(socket.SOCK_DGRAM)
        if udp == 27015:
            raise RuntimeError('Refusing the play port.')
        profile = ProfileStore(run / 'profile.json')
        profile.configure({'game_client_id': GAME_ID})
        profile.set_sheet(persona())
        profile.mark_introduced()
        profile.set_nature(dict(temperament='steady', why=''))
        bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')
        controller = Controller(ROOT, profile, bridge=bridge, client_factory=Quiet)
        controller.chance = lambda: 0.99                     # they do not start talking during this check
        controller.last_life = float('inf')                  # and their life is not written during it
        intents = []
        real_intent = bridge.intent

        def logged(intent):
            intents.append(dict(intent=dict(intent), at=time.monotonic()))
            return real_intent(intent)
        bridge.intent = logged
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 FightHost')
        gameplay(host)
        controller._handle('mode', 'player2')
        in_fight = controller._in_fight
        controller._in_fight = lambda context: False         # "before": the companion program took no notice of a fight
        controller._handle('connect', None)
        gameplay(host)
        commands = []                                        # everything the companion program sends their character
        real_cmd = bridge.guest.cmd

        def sent(command):
            commands.append((time.monotonic(), command.split()[0]))
            return real_cmd(command)
        bridge.guest.cmd = sent

        def tick():
            try:
                controller.tick()
            except Exception as error:
                faults.append(repr(error)[:300])

        def run_until(done, seconds):
            start = time.monotonic()
            while time.monotonic() - start < seconds:
                advance_dialogue(host)
                tick()
                if done():
                    return round(time.monotonic() - start, 1)
                time.sleep(0.15)
            return None

        def context():
            return controller.snapshot()['context']

        def seen(object_id):
            state = host.state('dumpstate 80')
            return next((x for x in state.get('nearby', []) + state.get('party', []) if x.get('id') == object_id), None)

        def own():
            world = bridge.guest.state('coopdump')
            return next((x for x in world.get('objects', []) if x.get('id') == world.get('controlled')), None) or {}

        def end(object_id):
            host.cmd('selectobjectbyid ' + str(object_id))
            host.cmd('kill')

        def enemy():
            """Make one enemy beside the player. Returns (its id, the template it was made from)."""
            before = {x.get('id') for x in host.state('dumpstate 80').get('nearby', [])}
            for template in ENEMIES:
                host.cmd('spawncreature ' + template)
                time.sleep(0.8)
                made = [x for x in host.state('dumpstate 80').get('nearby', [])
                        if x.get('id') not in before and x.get('type') == 'creature' and not x.get('dead')]
                for blank in (x for x in made if not x.get('maxhp')):   # a template the game does not have gives an empty creature
                    end(blank['id'])
                    before.add(blank['id'])
                new = [x for x in made if x.get('maxhp')]
                if new:
                    host.cmd('selectobjectbyid ' + str(new[0]['id']))
                    host.cmd('setfaction ' + str(HOSTILE))
                    return new[0]['id'], template
            raise RuntimeError('No enemy could be made from ' + ', '.join(ENEMIES))

        def far_spot():
            """Somewhere across the room for the player to walk to: the thing furthest from them, within reach."""
            leader = (context().get('leader') or {}).get('pos')
            things = [x for x in context().get('nearby') or [] if x.get('pos') and x.get('type') in ('placeable', 'door', 'creature')]
            spots = [(math.dist(leader[:2], x['pos'][:2]), x) for x in things if FOLLOW_START + 2 < math.dist(leader[:2], x['pos'][:2]) < 16]
            return max(spots, key=lambda pair: pair[0])[1] if spots else None

        def fight(label, seconds, walk=True, enemies=3):
            """One fight, watched from the moment the game shows it as theirs: when they first had an enemy as their
            target, how much of the fight they had one, and whether the companion program walked them after their
            partner while it lasted. The player walks away across the room as it begins, and is kept alive."""
            run_until(lambda: context().get('connected') and context().get('actions_allowed') and not controller.pending, 120)
            spot = far_spot() if walk else None
            made = [enemy() for _ in range(enemies)]
            ids = {enemy_id for enemy_id, _ in made}
            began, orders, model = time.monotonic(), len(intents), len(Quiet.heard)
            if spot:
                host.cmd(f"moveto {spot['pos'][0]:.2f} {spot['pos'][1]:.2f}")
            started = first = over = None
            with_target = samples = walked = 0
            widest, marked = 0.0, len(commands)
            while time.monotonic() - began < seconds:
                advance_dialogue(host)
                host.cmd('selectleader')
                host.cmd('setvitals hp=400')                 # the game allows no more than full health: full health it is
                tick()
                now = time.monotonic()
                fighting = bool(context().get('fighting'))
                if fighting and started is None:
                    started = now
                me = own()
                if started is not None:
                    samples += 1
                    walked += sum(1 for at, name in commands[marked:] if name == 'coopmove' and fighting)
                    if me.get('attackTarget'):
                        with_target += 1
                        if first is None and me['attackTarget'] in ids:
                            first = round(now - started, 1)
                    leader = (context().get('leader') or {}).get('pos')
                    if leader and me.get('pos'):
                        widest = max(widest, math.dist(leader[:2], me['pos'][:2]))
                marked = len(commands)
                alive = [i for i in ids if (lambda t: t is not None and not t.get('dead') and not (
                    isinstance(t.get('hp'), (int, float)) and t['hp'] <= 0))(seen(i))]
                if not alive:
                    over = round(now - began, 1)
                    break
                time.sleep(0.2)
            for left in ids if over is None else ():
                end(left)
            row = dict(fight=label, enemies=[template for _, template in made], shown_as_a_fight_after=started and round(started - began, 1),
                       joined_after=first, all_enemies_down_after=over, samples=samples,
                       share_with_a_target=round(with_target / max(1, samples), 2), partner_walked_to=(spot or {}).get('name'),
                       widest_gap=round(widest, 1), walked_after_partner=walked,
                       orders_from_the_mind=len(intents) - orders, replies_asked_for=len(Quiet.heard) - model)
            fights.append(row)
            print(f'  [{label}] {json.dumps(row)}', flush=True)
            run_until(lambda: not context().get('fighting'), 40)
            return row

        run_until(lambda: context().get('connected') and bool(context().get('nearby')), 150)
        controller.intent = dict(kind='follow', target_id=None, skill=None)
        before = fight('before', 45)
        note('before this change: the game sent them into the fight by itself, and the companion program did this meanwhile', before)

        controller._in_fight = in_fight
        fought = fight('now', 45)
        check('a fight began and they joined it with no order and no reply asked of anyone',
              fought['joined_after'] is not None and fought['orders_from_the_mind'] == 0 and fought['replies_asked_for'] == 0, fought)
        if before['walked_after_partner'] or fought['widest_gap'] > FOLLOW_START:
            check('they were not walked after their partner while the fight lasted', fought['walked_after_partner'] == 0,
                  dict(now=fought['walked_after_partner'], before=before['walked_after_partner'], widest_gap=fought['widest_gap']))
        else:
            note('not exercised: their partner never got far enough from them during a fight for a walk to be sent',
                 dict(before=before['walked_after_partner'], widest_gap=fought['widest_gap'], follow_starts_at=FOLLOW_START))

        def written():
            return [e['text'] for e in controller._memory().select(kinds=('fight',), newest_first=False)]
        waited = run_until(lambda: bool(written()), 40)
        check('the fights ended in their record, though others go on duelling elsewhere in the area', bool(written()),
              dict(waited=waited, fights=written()))

        def earned():
            return [m for m in profile.snapshot()['bond']['moves'] if 'side by side' in m['cause']]
        waited = run_until(lambda: bool(earned()), 30)
        bond = profile.snapshot()['bond']
        check('coming through a fight side by side earned one point of trust, with its cause',
              len(earned()) == 1 and bond['trust'] == BOND_START['trust'] + 1,   # two fights minutes apart earn one
              dict(waited=waited, trust=bond['trust'], moves=[m['cause'] for m in bond['moves']]))

        # A list in hand when a fight begins.
        run_until(lambda: context().get('connected') and context().get('actions_allowed') and not controller.pending, 120)
        turns = len(profile.snapshot()['history'])
        controller.submit('chat', LIST_ORDER)
        began = run_until(lambda: bool(controller.step), 60)
        listed = [dict(i['intent']) for i in intents[-1:]] if began is not None else []
        row = fight('a list in hand', 30, walk=False, enemies=1) if began is not None else None
        told = run_until(lambda: any(line.startswith('[What happened') and 'a fight began' in line for line in Quiet.heard), 60)
        reports = [line for line in Quiet.heard if line.startswith('[What happened')]
        if began is None:
            note('not exercised: the scripted mind could set no list', dict(nearby=[x.get('tag') for x in context().get('nearby') or []]))
        else:
            check('a list they were carrying out was broken off when the fight began, and they were told once',
                  told is not None and len([r for r in reports if 'a fight began' in r]) == 1 and controller.step is None,
                  dict(list_began_after=began, first_step=listed, fight=row, told_after=told, told=[r[:220] for r in reports][-2:],
                       turns=len(profile.snapshot()['history']) - turns))
        # Stuck, and set down beside their partner (seen in play 2026-11-14: stuck inside a door, never getting out).
        # They are told to stay; their partner walks off; the rescue itself is then asked for.
        def gap():
            leader, me = (context().get('leader') or {}).get('pos'), own().get('pos')
            return math.dist(leader[:2], me[:2]) if leader and me else None
        # Seen 2026-11-14: the first room's lesson keeps starting, and while it plays the game takes their body out
        # of the world. A rescue that it interrupts cannot be judged, so it is staged again, three times at most.
        for attempt in range(3):
            run_until(lambda: context().get('connected') and context().get('actions_allowed') and not controller.pending
                      and not host.state('dumpstate').get('conversation'), 60)
            controller.intent = dict(kind='wait', target_id=None, skill=None)
            bridge.guest.cmd('coopcancel')
            spot = far_spot()   # they are put somewhere across the room, as if left behind there
            there = spot['pos'] if spot else [context()['leader']['pos'][0] + 7, context()['leader']['pos'][1], context()['leader']['pos'][2]]
            host.cmd('selectobjectbyid ' + str(context()['own']['id']))
            host.cmd(f'setposition {there[0]:.2f} {there[1]:.2f} {there[2]:.2f}')
            host.cmd('selectleader')
            apart = run_until(lambda: (gap() or 0) > FOLLOW_START + 1.5, 20)
            before_gap, selected = gap(), host.state('dumpstate').get('selected')
            done = bridge.catch_up(context(), context()['leader']['pos']) if apart is not None else False
            run_until(lambda: (gap() or 99) <= 2.0, 10)
            if gap() is not None and before_gap is not None:
                break
            note('the rescue was interrupted: their body was out of the world, so it is staged again', dict(attempt=attempt + 1))
        check('one who cannot move is set down beside their partner, and what the player had selected is left as it was',
              bool(done) and (gap() or 99) <= 2.0 and host.state('dumpstate').get('selected') == selected,
              dict(gap_before=before_gap and round(before_gap, 1), gap_after=gap() and round(gap(), 1), selected_before=selected,
                   selected_after=host.state('dumpstate').get('selected')))
        check('the companion kept running through all of it', not faults and not controller.snapshot()['error'],
              dict(error=controller.snapshot()['error'], faults=faults[:3]))
    except Exception as error:  # report, never hide
        check('run completed without a harness error', False, repr(error)[:600])
    finally:
        if controller is not None:
            try:
                controller._handle('mode', 'off')
            except Exception:
                pass
        if bridge is not None:
            host_proc = bridge.host_proc
            if bridge.host:
                try:
                    Soft(bridge.host).cmd('quit')  # a test host is ours to stop
                except Exception:
                    pass
            bridge.close()
            if host_proc:
                try:
                    host_proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    host_proc.terminate()
        if controller is not None:
            for pool in (controller.executor, controller.early_executor, controller.health_executor, controller.memory_executor,
                         controller.life_executor):
                pool.shutdown(wait=False, cancel_futures=True)
            controller.close_memory()
        detail.update(checks=checks, faults=faults, passed=sum(c['passed'] for c in checks), of=len(checks))
        (run / 'report.json').write_text(json.dumps(detail, indent=2, ensure_ascii=False), encoding='utf-8')
        print(f"\n{detail['passed']} of {detail['of']} passed. No model was called. Faults: {len(faults)} {faults[:4]}\n"
              f"Report: {run / 'report.json'}", flush=True)
    return 0 if checks and all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
