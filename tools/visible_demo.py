"""A game you can watch: the companion played by Player2, in a visible window.

The game opens in a window at the start of the Endar Spire, in a disposable copy on a free port that listens on this
PC only (no firewall prompt, the play port and your saves untouched). A companion joins, and a short scene is played
for you through the game's own chat, as if you had typed it: they introduce themselves, are asked who they are, are
sent to the footlocker and back, come through a fight without being told to, hear a tall tale, and are asked what
they made of the fight. Every answer and every action is theirs, made by Player2.

When the scene is over the game stays open and is yours: type in the game chat and they answer. Close the window
to end it.

  python tools/visible_demo.py                       # the model your Player2 app is set to
  python tools/visible_demo.py --profile kotorhaiku  # a named Player2 "AI config profile"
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
from smoke_reone import advance_dialogue, gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.persona import resolve_creation  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

ENEMY = 'n_sithsoldier001'
SCENE = (('ask', 'Who are you, and why should I trust you?'),
         ('list', 'Go and open that footlocker, then come back to me.'),
         ('fight', None),
         ('tale', 'I once wrestled a rancor with one hand, true or not.'),
         ('ask', 'What did you make of that fight just now?'))


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--profile', default=None, help='a Player2 AI config profile to answer as the companion')
    parser.add_argument('--stay-minutes', type=float, default=120, help='how long the game may stay open after the scene')
    parser.add_argument('--no-scene', action='store_true', help='skip the played scene: the game is yours once they have joined')
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-visible-demo'
    run.mkdir(parents=True)
    faults, said, made = [], [], []
    controller = bridge = None

    def show(text):
        print(text, flush=True)

    try:
        chosen = engine_set(ROOT)
        key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
        udp = available_port(socket.SOCK_DGRAM)
        if udp == 27015:
            raise RuntimeError('Refusing the play port.')

        def factory(game_id):
            made.append(Player2Client(game_id, ai_profile=args.profile))
            return made[-1]
        profile = ProfileStore(run / 'profile.json')
        profile.configure({'game_client_id': key})
        earlier = sorted((ROOT / 'local/player2-engine-runs').glob('*-played-*/profile.json'))
        sheet = next((json.loads(p.read_text(encoding='utf-8')).get('sheet') for p in reversed(earlier)), None)
        if sheet:
            profile.set_sheet(sheet)     # a companion Player2 wrote in an earlier session: the same person, met anew
        else:
            show('Writing a new companion (one Player2 call)...')
            profile.set_sheet(factory(key).create_sheet(resolve_creation(dict(gender='female', class_name='scout'))))
        profile.set_nature(dict(temperament='steady', why=''))
        name = profile.snapshot()['name']
        bridge = GameBridge(ROOT, profile, host_port=udp, visible=True, host_runtime=run / 'host', guest_runtime=run / 'guest',
                            this_pc_only=True)
        controller = Controller(ROOT, profile, bridge=bridge, client_factory=factory)
        controller.last_life = float('inf')              # their life is not written during the scene
        intents = []
        real_intent = bridge.intent

        def logged(intent):
            intents.append(dict(intent))
            return real_intent(intent)
        bridge.intent = logged
        show(f'Opening the game window ({chosen["name"]}). The companion is {name}.')
        bridge.launch_host(for_companion=True)
        host = Soft(bridge.host)
        host.cmd('newgame 0 Kaela')
        gameplay(host)
        controller._handle('mode', 'player2')
        controller._handle('connect', None)
        gameplay(host)

        def tick():
            try:
                controller.tick()
            except Exception as error:
                faults.append(repr(error)[:300])

        answering = [True]   # the game's opening conversation is answered for the player; nothing after it is

        def run_until(done, seconds, talk=None):
            talk = answering[0] if talk is None else talk
            start = time.monotonic()
            while time.monotonic() - start < seconds:
                if bridge.host_proc.poll() is not None:
                    raise KeyboardInterrupt
                if talk:
                    advance_dialogue(host)
                tick()
                if done():
                    return round(time.monotonic() - start, 1)
                time.sleep(0.15)
            return None

        def context():
            return controller.snapshot()['context']

        def history():
            return profile.snapshot()['history']

        def bond():
            return {k: profile.snapshot()['bond'][k] for k in ('trust', 'regard')}

        def told(since):
            """What has been said since: each thing they were told or asked, and their answer."""
            turns = history()[since:]
            for user, reply in zip(turns[::2], turns[1::2]):
                who = 'the game told them' if user['content'].startswith('[') else 'Kaela'
                show(f"   {who}: {user['content'][:200]}\n   {name}: {reply['content']}")
                said.append(dict(to=user['content'][:300], reply=reply['content']))
            return len(history())

        def pause(seconds):
            run_until(lambda: False, seconds)

        here = run_until(lambda: context().get('connected') and bool(context().get('nearby')), 180)
        # From here on every conversation is the player's to read, skip and answer. (This tool once went on answering
        # for a minute and a half: a line the player skipped was followed by a reply they never chose.)
        answering[0] = False
        host.cmd('autoskipenable 0')
        show(f'{name} is in the game ({here} s). Trust and regard: {bond()}')
        seen = 0
        run_until(lambda: profile.snapshot().get('introduced') and not controller.pending, 90)
        seen = told(seen)
        pause(5)
        for kind, line in (() if args.no_scene else SCENE):
            run_until(lambda: context().get('connected') and context().get('actions_allowed') and not controller.pending, 120)
            orders = len(intents)
            if kind == 'fight':
                show('\n-- Two Sith soldiers appear. Nobody tells them what to do. --')
                before = {x.get('id') for x in host.state('dumpstate 80').get('nearby', [])}
                for _ in range(2):
                    host.cmd('spawncreature ' + ENEMY)
                    time.sleep(0.8)
                ids = [x['id'] for x in host.state('dumpstate 80').get('nearby', [])
                       if x.get('id') not in before and x.get('type') == 'creature' and x.get('maxhp')]
                for enemy_id in ids:
                    host.cmd('selectobjectbyid ' + str(enemy_id))
                    host.cmd('setfaction 1')
                began, joined = time.monotonic(), None

                def over():
                    nonlocal joined
                    host.cmd('selectleader')
                    host.cmd('setvitals hp=400')         # the player is kept on their feet for the scene
                    world = bridge.guest.state('coopdump')
                    me = next((x for x in world.get('objects', []) if x.get('id') == world.get('controlled')), None) or {}
                    if joined is None and me.get('attackTarget') in ids:
                        joined = round(time.monotonic() - began, 1)
                    state = host.state('dumpstate 80')
                    alive = [x for x in state.get('nearby', []) if x.get('id') in ids and not x.get('dead') and (x.get('hp') or 0) > 0]
                    return not alive
                took = run_until(over, 90)
                show(f'   They went for an enemy after {joined} s; the fight was over after {took} s. Orders given to them: {len(intents) - orders}.')
                run_until(lambda: not context().get('fighting'), 30)
                run_until(lambda: len(history()) > seen and not controller.pending, 45)   # their own view of it, if they voice one
                seen = told(seen)
                show(f'   Trust and regard: {bond()}')
                pause(4)
                continue
            show(f'\n-- In the game chat: "{line}" --')
            turns = len(history())
            host.cmd('coopsay ' + line)
            took = run_until(lambda: len(history()) > turns and not controller.pending, 120)
            if kind == 'list':
                run_until(lambda: not controller.step and not controller.plan and not controller.pending
                          and not getattr(controller, 'attempt_line', None), 90)
                run_until(lambda: not controller.pending, 30)
            seen = told(seen)
            did = [i['kind'] + (' ' + str(i['target_id']) if i.get('target_id') else '') for i in intents[orders:]]
            show(f'   (answered in {took} s; did: {", ".join(did) or "nothing"}; trust and regard: {bond()})')
            pause(6)
        models = sorted({c.last_model for c in made if getattr(c, 'last_model', None)})
        show(f'\nSCENE OVER. Answered by: {", ".join(models) or "unknown"}. Faults: {len(faults)} {faults[:3]}')
        show('The game is yours now: type in the game chat and they answer. Close the game window to end.')
        host.cmd('autoskipenable 0')
        (run / 'report.json').write_text(json.dumps(dict(said=said, models=models, faults=faults, bond=bond()), indent=2,
                                                    ensure_ascii=False), encoding='utf-8')
        end = time.monotonic() + args.stay_minutes * 60
        while time.monotonic() < end and bridge.host_proc.poll() is None:
            tick()
            if len(history()) > seen and not controller.pending:
                seen = told(seen)
            time.sleep(0.15)
    except KeyboardInterrupt:
        show('The game window was closed.')
    except Exception as error:  # report, never hide
        show('HARNESS ERROR ' + repr(error)[:600])
    finally:
        if controller is not None:
            try:
                controller._handle('mode', 'off')
            except Exception:
                pass
        if bridge is not None:
            host_proc = bridge.host_proc
            if bridge.host and host_proc and host_proc.poll() is None:
                try:
                    Soft(bridge.host).cmd('quit')   # a demo host is ours to stop
                except Exception:
                    pass
            try:
                bridge.close()
            except Exception:
                pass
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
        show(f'Ended. Faults: {len(faults)} {faults[:4]}. Record: {run}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
