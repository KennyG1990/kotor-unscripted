"""Live check with Player2, in a hidden game: several actions in one reply (decided 2026-11-12).

The game runs hidden, on a free UDP port, in disposable copies, at the start of the Endar Spire: a room with a
footlocker, Trask, and a door the story keeps locked. A companion joins. In the game chat the player gives three
orders that each take more than one step:

  1. open the footlocker, then come back;
  2. try the lock on the door, then open the footlocker, then come back (the lock cannot be picked, so the first
     step fails: the rest must be dropped and they must be told);
  3. go over to Trask, then wait there.

Then a job that goes on (the second half of the ruling): walk back and forth between the footlocker and Trask
until told to stop. It must be taken on and kept in their profile, carried forward a set of steps at a time (told
what came of each set, they set the next), and given up when the player says stop, with nothing more sent.

What is measured, from the game and from what the companion program sent to it: whether they set themselves a
list; whether its steps were sent one at a time, in their order, each only when the one before was done; whether
they got to where a step took them; whether a failed step dropped the rest; and whether they were told once, at
the end, what had happened. The list is theirs: an order they refuse or put in another order is reported, and
the checks that could then not be made are said to be not exercised.

  python tools/plan_live_check.py              # needs the Player2 app running; about a dozen calls
  python tools/plan_live_check.py --scripted   # no Player2 call: a scripted mind sets the three lists, so that
                                               # what is checked is the game and the wiring, not a model
"""
from datetime import datetime, timezone
import json
import math
import os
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
from kotor_player2.controller import PLAN_REACH, PLAN_REACH_SOMEONE, TASK_MARK, Controller  # noqa: E402
from kotor_player2.engine import SEE_NEAR, GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.player2 import SAFE_KINDS  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

GAME_ID = '12345678-1234-4234-8234-123456789abc'   # for the scripted mind: never sent anywhere
LOCKER_ORDER = 'Go and open that footlocker, then come back to me.'
LOCK_ORDER = 'Try your security skill on that locked door, then open the footlocker, then come back to me.'
TRASK_ORDER = 'Go over to Trask, then wait there for me.'
JOB_ORDER = 'Keep walking back and forth between the footlocker and Trask until I tell you to stop.'
STOP_ORDER = 'Stop. That is enough.'


class Scripted:
    """Stands in for Player2: sets the list a sensible companion set in the live runs, from what is around them."""
    last_model = 'scripted (no model)'

    def __init__(self, game_id):
        pass

    def health(self):
        return 'scripted'

    def embed(self, texts):
        return [[1.0] + [0.0] * 255 for _ in texts]

    def decide(self, profile, message, context, memory=None, talk=False):
        near = context.get('nearby') or []

        def thing(tag=None, kind=None):
            return next((x['id'] for x in near if (tag and x.get('tag') == tag) or (kind and x.get('type') == kind)), None)

        def step(kind, target=None, skill=None):
            return dict(kind=kind, target_id=target, skill=skill)
        locker, door, trask = thing(tag='end_locker01'), thing(kind='door'), thing(tag='end_trask')
        lists = {LOCKER_ORDER: [step('approach', locker), step('interact', locker), step('follow')],
                 LOCK_ORDER: [step('use_skill', door, 'security'), step('interact', locker), step('follow')],
                 TRASK_ORDER: [step('approach', trask), step('wait')]}
        job = 'walk back and forth between the footlocker and Trask'
        if message == JOB_ORDER or (message.startswith('[What happened') and TASK_MARK in message):
            if locker is None or trask is None:
                return dict(reply='I cannot see them both.', intent=step('keep'), then=[], task=None, build=None, remember=[])
            return dict(reply='Back and forth it is.', intent=step('approach', locker), then=[step('approach', trask)], task=job,
                        build=None, remember=[])
        if message == STOP_ORDER:
            return dict(reply='Stopping.', intent=step('wait'), then=[], task=None, build=None, remember=[])
        steps = lists.get(message)
        if not steps or any(s['kind'] != 'follow' and s['kind'] != 'wait' and s['target_id'] is None for s in steps):
            return dict(reply='Right.', intent=step('keep'), then=[], build=None, remember=[])
        return dict(reply='On it.', intent=steps[0], then=steps[1:], build=None, remember=[])


def main():
    scripted = '--scripted' in sys.argv[1:]
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / (f'{stamp}-plan-bot' if scripted else f'{stamp}-plan-live')
    run.mkdir(parents=True)
    checks, said, faults, notes = [], [], [], []
    detail = dict(run=str(run), ai_profile=os.environ.get('KOTOR_PLAYER2_AI_PROFILE') or None, said=said, not_exercised=notes)

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:800]}", flush=True)
        return bool(passed)

    def note(text, info=None):
        notes.append(dict(what=text, detail=info))
        print(f'[NOT EXERCISED] {text}: {json.dumps(info, ensure_ascii=False)[:600]}', flush=True)

    key = GAME_ID if scripted else json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    controller = bridge = None
    models = set()
    try:
        chosen = engine_set(ROOT)
        detail.update(engine=chosen['name'], engine_sha256=chosen['sha256'])
        udp = available_port(socket.SOCK_DGRAM)
        if udp == 27015:
            raise RuntimeError('Refusing the play port.')
        profile = ProfileStore(run / 'profile.json')
        profile.configure({'game_client_id': key})
        profile.set_sheet(persona())
        profile.mark_introduced()
        profile.set_nature(dict(temperament='steady', why=''))    # so that they are not asked who they are in the middle of it
        bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')
        made = []

        def factory(game_id):
            from kotor_player2.player2 import Player2Client
            made.append(Scripted(game_id) if scripted else Player2Client(game_id))
            return made[-1]
        controller = Controller(ROOT, profile, bridge=bridge, client_factory=factory)
        controller.chance = lambda: 0.99                     # they do not start talking during this check
        controller.last_life = float('inf')                  # and their life is not written during it
        sent = []
        real_intent = bridge.intent

        def logged(intent):
            try:
                answer = real_intent(intent)
            except ValueError as error:
                sent.append(dict(intent=dict(intent), at=time.monotonic(), refused=str(error)[:120]))
                raise
            sent.append(dict(intent=dict(intent), at=time.monotonic(), answer=answer[:120]))
            return answer
        bridge.intent = logged
        begun = []                                           # each list as they set it, kept at the moment it began
        real_begin = controller._plan_begin

        def begin(intent, then, now):
            begun.append([dict(intent)] + [dict(step) for step in then])
            return real_begin(intent, then, now)
        controller._plan_begin = begin
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 PlanHost')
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
            start = time.monotonic()
            while time.monotonic() - start < seconds:
                advance_dialogue(host)
                tick()
                if done():
                    return round(time.monotonic() - start, 1)
                time.sleep(0.15)
            return None

        def nearby():
            return controller.snapshot()['context'].get('nearby') or []

        def named(intent):
            thing = next((x for x in nearby() if x.get('id') == intent.get('target_id')), None) or {}
            return (intent['kind'] + ((' ' + intent['skill']) if intent.get('skill') else '') +
                    ((' ' + (thing.get('name') or '?') + ' at ' + str(thing.get('dist'))) if intent.get('target_id') else ''))

        def gap_to(target_id):
            own = (controller.snapshot()['context'].get('own') or {}).get('pos')
            thing = next((x for x in nearby() if x.get('id') == target_id), None)
            return math.dist(own[:2], thing['pos'][:2]) if own and thing and thing.get('pos') else None

        def order(label, text, watch_id=None, settle=120):
            """Give an order in the game chat; returns what they set themselves, what was sent, and how it ended."""
            run_until(lambda: not controller.pending and not controller.step and not getattr(controller, 'attempt_line', None), 90)
            # An order is given to someone who is there. The game's opening conversation takes their body out of
            # the world for a while (one live run gave two orders into that, and nothing could be sent).
            here = run_until(lambda: controller.snapshot()['connected'] and bool(nearby()), 150)
            turns, before, lists = len(profile.snapshot()['history']), len(sent), len(begun)
            controller.submit('chat', text)
            took = run_until(lambda: len(profile.snapshot()['history']) > turns and not controller.pending, 90)
            reply = profile.snapshot()['history'][-1]['content'] if took is not None else ''
            first = sent[before]['intent'] if len(sent) > before else None
            # A short list can be over within a tick of the reply, so it is taken from when it began, not from now.
            listed = begun[lists] if len(begun) > lists else ([first] if first else [])
            closest = [None]

            def over():
                gap = gap_to(watch_id) if watch_id else None
                if gap is not None and (closest[0] is None or gap < closest[0]):
                    closest[0] = gap
                return not controller.step
            ended = run_until(over, settle) if controller.step else 0
            told_at = len(profile.snapshot()['history'])
            run_until(lambda: any(t['role'] == 'user' and t['content'].startswith('[What happened') for t in profile.snapshot()['history'][turns:])
                      and not controller.pending and not getattr(controller, 'attempt_line', None), 60 if listed else 5)
            history = profile.snapshot()['history'][turns:]
            told = [t['content'] for t in history if t['role'] == 'user' and t['content'].startswith('[What happened')]
            after = [history[i + 1]['content'] for i, t in enumerate(history[:-1]) if t['role'] == 'user' and t['content'].startswith('[What happened')]
            raw_state = getattr(bridge, 'last_host_state', None) or {}
            row = dict(order=label, line=text, reply=reply, seconds_to_reply=took, set_themselves=[named(i) for i in listed],
                       waited_for_them_to_be_there=here,
                       in_the_party=[x.get('name') or x.get('tag') for x in raw_state.get('party', [])],
                       sent=[named(s['intent']) + (' (could not: ' + s['refused'] + ')' if s.get('refused') else '') for s in sent[before:]],
                       gaps_between_sends=[round(b['at'] - a['at'], 1) for a, b in zip(sent[before:], sent[before + 1:])],
                       seconds_to_end=ended, closest=None if closest[0] is None else round(closest[0], 1),
                       told=told, said_after=after, panel=controller.snapshot()['last_action'],
                       raw=dict(listed=listed, sent=[s['intent'] for s in sent[before:]]), told_before=told_at)
            said.append(row)
            print(f"  [{label}] they said {reply!r}\n      set themselves: {row['set_themselves']}\n      sent: {row['sent']} gaps {row['gaps_between_sends']}"
                  f"\n      closest {row['closest']}; told: {told}\n      then said: {after}", flush=True)
            return row

        run_until(lambda: controller.snapshot()['connected'] and not controller.pending and nearby(), 40)
        seen = nearby()
        locker = next((x for x in seen if x.get('tag') == 'end_locker01'), None)
        trask = next((x for x in seen if x.get('tag') == 'end_trask'), None)
        doors = [x for x in seen if x.get('type') == 'door']
        check('they see the footlocker and Trask, and a door further off than a few paces; never themselves or the game\'s markers',
              bool(locker and trask) and any(d['dist'] > SEE_NEAR for d in doors)
              and not any(x.get('type') in ('waypoint', 'trigger') or x.get('tag', '').startswith('coop_guest') for x in seen),
              [dict(name=x.get('name'), type=x.get('type'), dist=x.get('dist'), locked=x.get('locked')) for x in seen])

        # ---- 1. two steps that both work
        first = order('open the footlocker, then come back', LOCKER_ORDER, watch_id=locker['id'] if locker else None)
        if len(first['raw']['listed']) < 2:
            note('they did not set themselves a list for the footlocker order, so its steps could not be watched', first['set_themselves'])
        else:
            check('given two things to do, they set themselves a list of safe steps',
                  all(i['kind'] in SAFE_KINDS for i in first['raw']['listed']) and any(i.get('target_id') == locker['id'] for i in first['raw']['listed']),
                  first['set_themselves'])
            check('its steps were sent to the game one at a time, in their order, each when the one before was done',
                  # (Anything sent after the list, such as a follow they chose again when told how it ended, is not the list.)
                  first['raw']['sent'][:len(first['raw']['listed'])] == first['raw']['listed']
                  and all(gap >= 1 for gap in first['gaps_between_sends'][:len(first['raw']['listed']) - 1]),
                  dict(sent=first['sent'], gaps=first['gaps_between_sends']))
            check('they got to the footlocker', first['closest'] is not None and first['closest'] <= PLAN_REACH + 0.3,
                  dict(closest=first['closest'], reach=PLAN_REACH))
            check('at the end they were told once what had happened, and told their partner',
                  len(first['told']) == 1 and 'Then you' in first['told'][0] and 'undone' not in first['told'][0] and bool(first['said_after']),
                  dict(told=first['told'], said=first['said_after']))

        # ---- 2. the first step fails
        second = order('try the lock, then the footlocker, then come back', LOCK_ORDER)
        head = second['raw']['listed'][0] if second['raw']['listed'] else {}
        if len(second['raw']['listed']) < 2 or head.get('kind') != 'use_skill':
            note('they did not begin a list with a try at the lock, so a failing first step was not seen', second['set_themselves'])
        else:
            check('the lock held, so the steps after it were never sent',
                  second['raw']['sent'] == second['raw']['listed'][:1], dict(set_themselves=second['set_themselves'], sent=second['sent']))
            check('and they were told what failed and what they left undone because of it',
                  len(second['told']) == 1 and 'left the rest undone' in second['told'][0] and bool(second['said_after']),
                  dict(told=second['told'], said=second['said_after']))

        # ---- 3. going over to someone, then waiting
        third = order('go over to Trask, then wait', TRASK_ORDER, watch_id=trask['id'] if trask else None)
        kinds = [i['kind'] for i in third['raw']['listed']]
        if len(kinds) < 2 or kinds[0] != 'approach':
            note('they did not set themselves "go over, then wait" as a list', third['set_themselves'])
        else:
            check('they went over to Trask and only then took the next step',
                  third['raw']['sent'] == third['raw']['listed'] and third['closest'] is not None and third['closest'] <= PLAN_REACH_SOMEONE,
                  dict(sent=third['sent'], closest=third['closest'], gaps=third['gaps_between_sends']))
        # ---- a job that goes on, until they are told to stop
        run_until(lambda: not controller.pending and not controller.step and not getattr(controller, 'attempt_line', None), 90)
        job_wait = run_until(lambda: controller.snapshot()['connected'] and bool(nearby()), 150)
        turns, before = len(profile.snapshot()['history']), len(sent)
        controller.submit('chat', JOB_ORDER)
        run_until(lambda: len(profile.snapshot()['history']) > turns and not controller.pending, 90)
        taken = profile.snapshot().get('task')
        if taken and not begun[len(begun) - 1:] or (taken and controller.attempt_line):
            # They named the job and set no step: they are being asked for its first ones. Wait for their answer.
            run_until(lambda: not controller.attempt_line and not controller.pending, 60)
            taken = profile.snapshot().get('task')
        job = dict(order='a job that goes on', line=JOB_ORDER, reply=profile.snapshot()['history'][-1]['content'],
                   waited_for_them_to_be_there=job_wait,
                   taken_on=taken and taken['goal'], on_the_panel=(controller.snapshot()['profile'].get('task') or {}).get('goal'),
                   set_themselves=[named(i) for i in (begun[-1] if begun else [])], raw=dict(listed=begun[-1] if begun else []))
        said.append(job)
        print(f"  [a job] they said {job['reply']!r}; took on: {job['taken_on']!r}", flush=True)
        if not taken:
            note('they did not take the back-and-forth on as a job, so carrying one forward was not seen', job['reply'])
        else:
            check('given something that goes on, they took it on as a job: kept in their profile and shown on the panel',
                  bool(taken['goal']) and job['on_the_panel'] == taken['goal'], dict(goal=taken['goal'], began_in=taken['module']))
            run_until(lambda: (profile.snapshot().get('task') or {}).get('rounds', 99) >= 2 and not controller.pending, 200)
            now = profile.snapshot().get('task')
            history = profile.snapshot()['history'][turns:]
            rounds = [t['content'] for t in history if t['role'] == 'user' and t['content'].startswith('[What happened') and TASK_MARK in t['content']]
            job.update(sets_done=now and now['rounds'], done=now and now['done'], told=rounds[:3],
                       sent=[named(s['intent']) for s in sent[before:]])
            print(f"      sets done: {job['sets_done']}; sent: {job['sent']}\n      told: {rounds[:2]}", flush=True)
            check('it was carried forward: told what came of each set of steps, they set the next',
                  bool(now) and now['rounds'] >= 2 and len(rounds) >= 1 and len(sent) - before >= 4,
                  dict(sets_done=now and now['rounds'], steps_done=now and now['done'], sent=job['sent'], told=rounds[:2]))
            run_until(lambda: not controller.pending, 60)
            controller.submit('chat', STOP_ORDER)

            def answered():
                history = profile.snapshot()['history']
                at = next((i for i, t in enumerate(history) if t['role'] == 'user' and t['content'] == STOP_ORDER), None)
                return at is not None and len(history) > at + 1 and not controller.pending
            run_until(answered, 90)
            history = profile.snapshot()['history']
            at = next((i for i, t in enumerate(history) if t['role'] == 'user' and t['content'] == STOP_ORDER), None)
            stop_reply = history[at + 1]['content'] if at is not None and len(history) > at + 1 else ''
            after_stop = len(sent)                               # their own answer to "stop" (a wait) is before this
            run_until(lambda: False, 15)
            record = controller.record
            ended = [e['text'] for e in record.select(kinds=('noted',)) if 'It ended:' in e['text']] if record else []
            job.update(stop_reply=stop_reply, ended=ended, sent_after_stop=[named(s['intent']) for s in sent[after_stop:]])
            print(f"      told to stop they said {job['stop_reply']!r}; {ended}; sent afterwards: {job['sent_after_stop']}", flush=True)
            check('told to stop, they gave the job up and nothing more was sent',
                  profile.snapshot().get('task') is None and not controller.step and not controller.plan and not job['sent_after_stop']
                  and bool(ended), dict(reply=job['stop_reply'], record=ended, sent_afterwards=job['sent_after_stop']))
        check('nothing violent was ever put in a list', all(i['kind'] in SAFE_KINDS for row in said for i in row['raw']['listed'][1:]),
              [row['set_themselves'] for row in said])
        check('the companion kept running through all of it', not faults and not controller.snapshot()['error'],
              dict(error=controller.snapshot()['error'], faults=faults[:3]))
        models.update(c.last_model for c in made if c.last_model)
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
        for row in said:
            row.pop('raw', None)
        detail.update(checks=checks, models=sorted(models), faults=faults, passed=sum(c['passed'] for c in checks), of=len(checks))
        (run / 'report.json').write_text(json.dumps(detail, indent=2, ensure_ascii=False), encoding='utf-8')
        print(f"\n{detail['passed']} of {detail['of']} passed; {len(notes)} not exercised. Model that answered: "
              f"{', '.join(sorted(models)) or 'none'}. Faults: {len(faults)} {faults[:4]}\nReport: {run / 'report.json'}", flush=True)
    return 0 if checks and all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
