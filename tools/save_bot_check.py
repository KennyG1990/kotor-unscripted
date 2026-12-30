"""Bot check, in a hidden game, with no Player2 call: the companion is tied to the save file (timeline.py).

The case: the companion goes on for hours, the player never saves, the game crashes. The game comes back at
its last save, and a companion kept outside the game would believe they were hours further on.

A hidden game, on a free UDP port, in disposable copies (its saves are its own, beside its own engine copy; no other
save is touched). A companion joins; a scripted mind stands in for Player2.

  1. Things happen: a fight, trust earned, a want born of the fight. The game is saved with its own save command.
  2. More happens after the save: more fights (counted toward the want), a level gained, regard lost.
  3. The save is loaded. They must be as they were when it was made: trust, regard, the want and its count, what was
     said, their record of the journey, their own level; they must be in the game again; the player must be told.
  4. More happens again. Then the game's process is ended without a save (a crash), started again, and the save
     loaded. The same must hold, and they must not believe they are further on.
  5. A new game is begun in the same game process: it must be a journey of its own, with nobody in it and nothing
     remembered.
  6. With an engine that marks its saves: the first save is loaded again, and they must be back as they were.
     (Without one the game's clock cannot tell this case, and it is reported as not exercised.)

  7. The game was also saved at its start, before anybody travelled with the player. That save is loaded last: the
     same person must be there again, as on the day they met, and must walk in.

  python tools/save_bot_check.py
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
from smoke_reone import advance_dialogue, gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from goal_bot_check import ENEMIES, GAME_ID, HOSTILE, Dreamer, Picks  # noqa: E402
from test_character_sheet import sheet as persona  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

SLOT, SAVE_NAME, EARLY_SLOT = 2, 'timeline', 3


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-save-bot'
    run.mkdir(parents=True)
    checks, faults, notes, shown = [], [], [], []
    detail = dict(run=str(run), measured=notes, shown=shown)

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:900]}", flush=True)
        return bool(passed)

    def note(text, info=None):
        notes.append(dict(what=text, detail=info))
        print(f'[MEASURED] {text}: {json.dumps(info, ensure_ascii=False)[:900]}', flush=True)

    controller = bridge = None
    try:
        chosen = engine_set(ROOT)
        detail.update(engine=chosen['name'], engine_sha256=chosen['sha256'])
        udp = available_port(socket.SOCK_DGRAM)
        if udp == 27015:
            raise RuntimeError('Refusing the play port.')
        profile = ProfileStore(run / 'profile.json')
        profile.configure({'game_client_id': GAME_ID})      # nobody yet: they come to exist a little way into the game
        name = persona()['identity']['name']
        bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')
        controller = Controller(ROOT, profile, bridge=bridge, client_factory=Dreamer)
        controller.chance = lambda: 0.99                     # they take no opening to speak during this check
        controller.last_life = float('inf')                  # and their life is not written during it
        controller.goal_rng = Picks('foe', 6)
        real_hint = bridge.hint

        def hinted(text, seconds=14):
            went = real_hint(text, seconds)
            shown.append(text)
            return went
        bridge.hint = hinted
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 SaveHost')
        gameplay(host)
        controller._handle('mode', 'player2')
        # 0. The game is saved before anybody travels with the player. (The companion program is already running, as
        # it is when it starts with the game, and has marked the game as one of its own.)
        began = time.monotonic()
        while time.monotonic() - began < 90:
            advance_dialogue(host)
            controller.tick()
            place = host.state('companionstate') or {}
            if (place.get('playedSeconds') or 0) >= 15 and (place.get('tag') or not isinstance(place.get('tag'), str)):
                break
            time.sleep(0.3)
        early = host.state('companionstate') or {}
        host.cmd(f'savegame {EARLY_SLOT} before')
        began = time.monotonic()
        while time.monotonic() - began < 8:                  # the game goes on a little before anybody joins
            advance_dialogue(host)
            controller.tick()
            time.sleep(0.3)
        profile.set_sheet(persona())                         # and now they exist
        profile.mark_introduced()
        profile.set_nature(dict(temperament='steady', why=''))
        first_met = profile.snapshot()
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

        def context():
            return controller.snapshot()['context']

        def game_clock():
            return (host.state('companionstate') or {}).get('playedSeconds')

        def level():
            try:
                return bridge.guest.state().get('sheet', {}).get('level') if bridge.guest else None
            except Exception:
                return None

        def they():
            """Everything of theirs that a save must bring back."""
            now = profile.snapshot()
            goal = now.get('goal') or {}
            written = [e['text'] for e in controller._memory().select(kinds=('fight', 'noted', 'level'), newest_first=False)]
            return dict(name=now['name'], here=now.get('sheet') is not None, trust=now['bond']['trust'], regard=now['bond']['regard'],
                        want=(goal.get('kind'), goal.get('detail'), goal.get('count')), counted=goal.get('progress'),
                        said=len(now['history']), record=written, level=level())

        def seen(object_id):
            state = host.state('dumpstate 80')
            return next((x for x in state.get('nearby', []) + state.get('party', []) if x.get('id') == object_id), None)

        def gone(object_id):
            target = seen(object_id)
            return target is None or target.get('dead') or (isinstance(target.get('hp'), (int, float)) and target['hp'] <= 0)

        def enemy():
            before = {x.get('id') for x in host.state('dumpstate 80').get('nearby', [])}
            for template in ENEMIES:
                host.cmd('spawncreature ' + template)
                time.sleep(0.8)
                new = [x for x in host.state('dumpstate 80').get('nearby', [])
                       if x.get('id') not in before and x.get('type') == 'creature' and not x.get('dead') and x.get('maxhp')]
                if new:
                    host.cmd('selectobjectbyid ' + str(new[0]['id']))
                    host.cmd('setfaction ' + str(HOSTILE))
                    host.cmd('selectleader')
                    return new[0]['id']
            raise RuntimeError('No enemy could be made.')

        def fight(enemies=1, seconds=75):
            run_until(lambda: context().get('connected') and context().get('actions_allowed') and not controller.pending
                      and not context().get('fighting') and not host.state('dumpstate').get('conversation'), 120)
            ids, began = [enemy() for _ in range(enemies)], time.monotonic()
            while time.monotonic() - began < seconds:
                advance_dialogue(host)
                own = (context().get('own') or {}).get('id')
                if own:
                    host.cmd('selectobjectbyid ' + str(own))
                    host.cmd('setvitals hp=400')
                host.cmd('selectleader')
                host.cmd('setvitals hp=400')
                tick()
                if all(gone(i) for i in ids):
                    break
                time.sleep(0.2)
            for i in ids:
                if not gone(i):
                    host.cmd('selectobjectbyid ' + str(i))
                    host.cmd('kill')
                    host.cmd('selectleader')
            run_until(lambda: not context().get('fighting'), 30)

        def saves():
            """The game's own list of its saves: [(index, folder name)]."""
            found = []
            for line in host.cmd('listgames').get('output', []):
                for part in str(line).splitlines():
                    if part.startswith('[') and '] ' in part:
                        found.append((int(part[1:part.index(']')]), part[part.index('] ') + 2:]))
            return found

        def load_it(slot=SLOT):
            index = next((i for i, folder in saves() if folder.startswith(f'{slot:06d}')), None)
            if index is None:
                raise RuntimeError('The save is not in the game\'s list: ' + json.dumps(saves()))
            return host.cmd(f'loadgame {index}')

        def as_they_were(saved, label):
            """After the game stands at the save again: are they as they were when it was made?"""
            settled = run_until(lambda: profile.snapshot()['bond']['regard'] == saved['regard'] and not controller.pending, 60)
            back_in = run_until(lambda: context().get('connected') and bool(bridge.guest), 120)
            run_until(lambda: level() is not None, 20)
            now = they()
            same = {key: now[key] == saved[key] for key in ('name', 'here', 'trust', 'regard', 'want', 'counted', 'said', 'record')}
            check(f'{label}: they are as they were when the save was made (trust, regard, the want and its count, what was said, their record)',
                  settled is not None and all(same.values()), dict(same=same, saved=saved, now=now))
            check(f'{label}: their own character is as it was then, and they are in the game again',
                  back_in is not None and now['level'] == saved['level'], dict(back_in_after=back_in, level_then=saved['level'], level_now=now['level']))
            told = run_until(lambda: f'{name} is as they were at this point of the journey.' in shown, 40)
            check(f'{label}: the player was told on the game\'s notice bar', told is not None, shown[-4:])

        run_until(lambda: context().get('connected') and bool(context().get('nearby')), 150)

        # 1. Things happen, and the game is saved.
        for attempt in range(4):
            fight()
            if run_until(lambda: bool(profile.snapshot().get('goal')), 25) is not None:
                break
        run_until(lambda: not controller.pending and not controller.to_tell, 30)
        run_until(lambda: False, 3)
        saved, clock_at_save = they(), game_clock()
        reply = host.cmd(f'savegame {SLOT} {SAVE_NAME}')
        run_until(lambda: any(folder.startswith(f'{SLOT:06d}') for _, folder in saves()), 20)
        check('things happened and the game was saved with its own command',
              saved['want'][0] == 'foe' and bool(saved['record']) and any(folder.startswith(f'{SLOT:06d}') for _, folder in saves()),
              dict(they=saved, clock=clock_at_save, said_by_the_game=reply.get('output'), saves=saves()))
        run_until(lambda: False, 4)

        # 2. More happens after the save.
        def more():
            fight(enemies=3)
            run_until(lambda: (profile.snapshot().get('goal') or {}).get('progress', 0) > saved['counted'], 25)
            profile.move_bond('regard', -6, 'They left you to carry it alone.')   # put in by the test: something between them changed
            profile.record_turn('That went badly.', 'It did.', [])
        more()
        before_level = level()
        host.cmd('givexp 4000')
        levelled = run_until(lambda: (level() or 0) > (saved['level'] or 0), 120)
        after = they()
        check('more happened after the save: the count rose, regard fell, more was said and written',
              after['counted'] > saved['counted'] and after['regard'] < saved['regard'] and after['said'] > saved['said']
              and len(after['record']) > len(saved['record']), dict(now=after, clock=game_clock()))
        if levelled is None:
            note('not exercised: they did not gain a level after the save, so their character had nothing to be put back from',
                 dict(level_before=before_level, level_now=level()))
        else:
            note('they gained a level after the save', dict(then=saved['level'], now=level()))

        # 3. The save is loaded.
        clock_before = game_clock()
        load_it()
        gameplay(host)
        went_back = run_until(lambda: (game_clock() or 10**9) < clock_before, 180)   # the game loads at its next stable moment
        check('loading it put the game\'s own clock back', went_back is not None, dict(before=clock_before, now=game_clock(), at_save=clock_at_save))
        as_they_were(saved, 'the save loaded')

        # 4. More happens, then a crash with no save, then the save is loaded again.
        more()
        further = they()
        believed = profile.snapshot()['played']
        host_proc = bridge.host_proc
        host_proc.kill()                                     # the game dies with no save: this test's own hidden game
        host_proc.wait(timeout=10)
        for _ in range(4):
            tick()                                           # what the companion program does while the game is gone
            time.sleep(0.5)
        died = list(faults)
        del faults[:]
        note('the game\'s process was ended with no save (a crash); what the companion program raised meanwhile', died[:3])
        bridge.leave()
        try:
            bridge.host.close()
        except Exception:
            pass
        bridge.host = bridge.host_proc = None
        bridge.launch_host()
        host = Soft(bridge.host)
        gameplay_started = load_it()
        gameplay(host)
        controller._handle('connect', None)
        gameplay(host)
        check('before the crash they were further on than the save',
              further['counted'] > saved['counted'] or further['regard'] < saved['regard'], dict(before_the_crash=further))
        as_they_were(saved, 'after the crash')
        check('after the crash: they do not believe they are further on than the game is',
              profile.snapshot()['played'] <= (game_clock() or 0) + 5 and they()['counted'] == saved['counted'],
              dict(their_clock_before_the_crash=believed, their_clock_now=profile.snapshot()['played'], game_clock=game_clock(),
                   counted_before_the_crash=further['counted'], counted_now=they()['counted']))

        # 5. A new game in the same process.
        back_then = they()
        host.cmd('newgame 0 OtherHost')
        gameplay(host)
        alone = run_until(lambda: not profile.snapshot().get('sheet'), 60)
        now = profile.snapshot()
        empty = [e['text'] for e in controller._memory().select(newest_first=False)]
        check('a new game is a journey of its own: nobody is with the player, and nothing of the other is remembered',
              alone is not None and now['goal'] is None and now['history'] == [] and not [t for t in empty if 'Sith' in t] and not bridge.guest,
              dict(after=alone, clock=game_clock(), sheet=now.get('sheet') is not None, remembered=empty[:3], in_the_game=bool(bridge.guest)))

        # 6. Back to the first journey's save.
        marked = isinstance((host.state('companionstate') or {}).get('tag'), str)
        if not marked:
            note('not exercised: this engine carries no mark in its saves, so going back from a new game to the first journey\'s '
                 'save cannot be told by the clock (the save is further on than the new game)', dict(engine=chosen['name']))
        else:
            load_it()
            gameplay(host)
            run_until(lambda: bool(profile.snapshot().get('sheet')), 60)
            as_they_were(back_then, 'back from the new game to the first journey')

            # 7. The save from before they existed (decided: the same person walks in again).
            shown.clear()
            load_it(EARLY_SLOT)
            gameplay(host)
            back = run_until(lambda: (game_clock() or 10**9) < (early.get('playedSeconds') or 0) + 60 and bool(profile.snapshot().get('sheet'))
                             and profile.snapshot()['history'] == [] and not controller.pending, 180)
            in_again = run_until(lambda: context().get('connected') and bool(bridge.guest), 120)
            now = profile.snapshot()
            check('the save from before they existed: the same person is there, as on the day they met',
                  back is not None and now['name'] == name and now['sheet'] == first_met['sheet'] and now['goal'] is None
                  and now['bond']['regard'] == first_met['bond']['regard'] and now['bond']['trust'] == first_met['bond']['trust'],
                  dict(after=back, clock=game_clock(), saved_at=early.get('playedSeconds'), name=now['name'], here=now.get('sheet') is not None,
                       trust=now['bond']['trust'], regard=now['bond']['regard'], want=now['goal'], said=len(now['history'])))
            told = run_until(lambda: f'{name} is with you again, as on the day you met.' in shown, 60)
            check('the save from before they existed: they walk in again, and the player is told', in_again is not None and told is not None,
                  dict(in_the_game_after=in_again, shown=shown[-3:]))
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
