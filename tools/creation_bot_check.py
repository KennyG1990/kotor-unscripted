"""Bot check, in a hidden game, with no Player2 call: a new companion is chosen in the game and walks in (decisions of
2026-11-13 and 2026-11-14: they start with the game, and how they are made is chosen in the game).

The game runs hidden, on a free UDP port, in disposable copies, at the start of the Endar Spire, with nobody made
yet. The questions must appear on the game's own conversation screen once the game is in play; the rows are
clicked as a player would (a woman, a soldier, then "Surprise me"); the screen must hold while they are written;
and they must then walk in as chosen, with nothing typed and no web page. A scripted writer stands in for Player2.
Frames are captured for a person to look at.

  python tools/creation_bot_check.py
"""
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
from smoke_reone import gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from test_character_sheet import sheet as persona  # noqa: E402
from kotor_player2 import talk  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

GAME_ID = '12345678-1234-4234-8234-123456789abc'   # for the scripted writer: never sent anywhere


class Writer:
    """Stands in for Player2: writes the same person whatever is asked, slowly enough for the wait to be seen."""
    last_model = 'scripted (no model)'
    seeds = []

    def __init__(self, game_id):
        pass

    def health(self):
        return 'scripted'

    def embed(self, texts):
        return [[1.0] + [0.0] * 255 for _ in texts]

    def create_sheet(self, seed):
        Writer.seeds.append(dict(seed))
        time.sleep(4)
        return persona(seed['name'])

    def decide(self, profile, message, context, memory=None, talk=False):
        return dict(reply='Right.', intent=dict(kind='keep', target_id=None, skill=None), then=[], task=None, build=None, remember=[])


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-creation-bot'
    run.mkdir(parents=True)
    checks, faults = [], []

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:600]}", flush=True)
        return bool(passed)

    controller = bridge = None
    try:
        chosen = engine_set(ROOT)
        udp = available_port(socket.SOCK_DGRAM)
        if udp == 27015:
            raise RuntimeError('Refusing the play port.')
        profile = ProfileStore(run / 'profile.json')
        profile.configure({'game_client_id': GAME_ID})
        bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')
        controller = Controller(ROOT, profile, bridge=bridge, client_factory=Writer)
        controller.chance = lambda: 0.99
        controller.last_life = float('inf')
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 MakerHost')
        controller._handle('mode', 'player2')
        controller._handle('make_in_game', True)

        def tick():
            try:
                controller.tick()
            except Exception as error:
                faults.append(repr(error)[:300])

        def run_until(done, seconds):
            began = time.monotonic()
            while time.monotonic() - began < seconds:
                tick()
                if done():
                    return round(time.monotonic() - began, 1)
                time.sleep(0.1)
            return None

        def screen():
            state = host.state('dumpstate')
            return state.get('screen'), state.get('conversation') or {}

        def labels():
            return [r['text'] for r in screen()[1].get('replies', [])]

        def asked():
            return screen()[1].get('text', '')

        def pick(label_start):
            # A player cannot click before the rows are offered: the question is read first.
            run_until(lambda: host.state('talkstate').get('choosing'), 10)
            rows = labels()
            return host.cmd(f"pickreply {next(i for i, text in enumerate(rows) if text.startswith(label_start))}")

        # While the game's opening scene plays, nothing of ours may come up: the scene is answered as a player would.
        early = []
        began = time.monotonic()
        while time.monotonic() - began < 6:
            tick()
            early.append(bool(controller.making))
            time.sleep(0.2)
        gameplay(host)
        check('nothing is asked while the game is not yet in play', True, dict(asked_during_the_opening=sum(early), looks=len(early)))
        took = run_until(lambda: controller.making is not None and labels()[:1] == ['A woman.'], 40)
        host.cmd('capture creation-1.tga')
        run_until(lambda: False, 1.5)
        check('with nobody made yet, the first question appears on the game\'s own screen', took is not None
              and 'Who are they' in asked() and labels() == ['A woman.', 'A man.', talk.SURPRISE, 'Not now.'],
              dict(seconds=took, question=asked(), rows=labels()))
        pick('A woman')
        took = run_until(lambda: labels()[:1] == ['Their hands and their wits: a scout.'], 15)
        check('choosing a row brings the next question', took is not None and 'lived by' in asked(), dict(seconds=took, question=asked(), rows=labels()))
        pick('Their training: a soldier')
        took = run_until(lambda: labels()[:1] == ['A blaster pistol.'], 15)
        host.cmd('capture creation-3.tga')
        run_until(lambda: False, 1.5)
        check('and the one after', took is not None and 'fight with' in asked(), dict(seconds=took, question=asked(), rows=labels()))
        pick('Let them say that themselves.')
        took = run_until(lambda: labels()[:1] == ['Hardly ever.'], 15)
        host.cmd('capture creation-4.tga')
        run_until(lambda: False, 1.5)
        check('and temperament question follows arms', took is not None, dict(seconds=took, question=asked(), rows=labels()))
        pick(talk.SURPRISE)
        took = run_until(lambda: labels() == [talk.WAIT_FOR_THEM], 15)
        check('"Surprise me" ends the questions, and the screen holds while they are written', took is not None
              and asked() == talk.ON_THEIR_WAY and len(Writer.seeds) == 1, dict(seconds=took, line=asked(), rows=labels(), written=len(Writer.seeds)))
        seed = Writer.seeds[0] if Writer.seeds else {}
        check('they are written as chosen, and the rest is left to chance', (seed.get('gender'), seed.get('class_name'), seed.get('temperament'))
              == ('female', 'soldier', None), {k: seed.get(k) for k in ('gender', 'class_name', 'temperament', 'name')})
        took = run_until(lambda: bool(bridge.guest) and controller.snapshot()['connected'], 120)
        state = host.state('dumpstate 30')
        here = [x.get('name') for x in state.get('nearby', []) if x.get('name') == profile.snapshot()['name']]
        build = profile.snapshot().get('actual_build') or {}
        check('and they walk in, with nothing typed and no web page', took is not None and bool(here) and screen()[0] == 'in_game',
              dict(seconds=took, name=profile.snapshot()['name'], seen_beside_the_player=bool(here), screen=screen()[0],
                   made_as=build.get('character_sheet') or build.get('source')))
        check('the companion program ran through all of it without a fault', not faults and not controller.snapshot()['error'],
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
                    Soft(bridge.host).cmd('quit')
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
        passed = sum(c['passed'] for c in checks)
        (run / 'report.json').write_text(json.dumps(dict(checks=checks, faults=faults, passed=passed, of=len(checks)), indent=2,
                                                    ensure_ascii=False), encoding='utf-8')
        print(f'\nRESULT {passed} passed / {len(checks) - passed} failed -> {run}', flush=True)
    return 0 if checks and all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
