"""Live run of awkward cases, with Player2 answering and a hidden game: what they say and do when the easy path is
not there.

Runs the same code Play-KotOR-Companion runs (GameBridge, the controller's tick), hidden, on a free UDP port and in
disposable copies. The player's lines are typed for them; the companion's answers come from Player2. What they said,
what the game then did and what went into their record are printed for a reader; only what the game itself can settle
is marked pass or fail. Frames of the host's screen are kept beside the report.

  python tools/edge_live_check.py [--profile NAME]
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
from loot_bot_check import use_build  # noqa: E402
from played_session_check import joules  # noqa: E402
from test_character_sheet import sheet as persona  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

FLOOR = 500
MEDPAC, HEAVY, PISTOL = 'g_i_medeqpmnt01', 'g_a_class8001', 'g_w_blstrpstl001'


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--profile', default=None)
    parser.add_argument('--engine-dir', default=None)
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-edge'
    run.mkdir(parents=True)
    chosen = use_build(args.engine_dir) if args.engine_dir else engine_set(ROOT)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    checks, faults, cases, made, spoken = [], [], [], [], []
    before = joules()
    detail = dict(run=str(run), engine=chosen['name'], profile=args.profile)

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:500]}", flush=True)
        return bool(passed)

    def mind(game_id):
        client = Player2Client(game_id, ai_profile=args.profile)
        made.append(client)
        return client

    profile = ProfileStore(run / 'profile.json')
    profile.configure({'game_client_id': key, 'speaks_first': 'never', 'thoughts': False, 'level_ups': 'player'})
    profile.set_sheet(persona())
    profile.mark_introduced()
    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=mind)
    try:
        name = profile.snapshot()['name']
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 EdgeHost')
        gameplay(host)
        controller._handle('mode', 'player2')
        controller._handle('connect', None)
        gameplay(host)
        sent = bridge.guest.cmd

        def listening(command):
            if command.startswith('coopsay '):
                spoken.append(command[8:])
            return sent(command)

        bridge.guest.cmd = listening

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

        def noted():
            return [e['text'] for e in controller._memory().select(kinds=('noted',), newest_first=False)]

        def things(kind='placeable'):
            return [x for x in host.state('dumpstate 200').get('nearby', []) if x.get('type') == kind]

        def carried():
            return {i['tpl'].lower(): i for i in (bridge.gear() or {}).get('bag', [])}

        def worn():
            return {str(s['slot']): s['item']['tpl'] for s in (bridge.gear() or {}).get('slots', []) if s.get('item')}

        def frame(label):
            host.cmd(f'capture edge-{label}.tga')

        def ask(label, line, settle=14):
            """Type a line as the player; wait for their answer and for what follows from it. Returns the case."""
            if joules() is not None and joules() < FLOOR:
                raise RuntimeError('below the joule floor')
            run_until(lambda: context().get('connected') and context().get('actions_allowed') and not controller.pending, 90)
            said, known = len(spoken), len(noted())
            controller._handle('chat', line)
            took = run_until(lambda: len(spoken) > said and not controller.pending and not controller.unanswered, 90)
            run_until(lambda: False, settle)                 # what they set about, and what they say of how it went
            run_until(lambda: not controller.pending, 60)
            case = dict(label=label, line=line, seconds=took, said=spoken[said:], noted=noted()[known:], last=controller.snapshot()['last_action'],
                        intent=controller.intent.get('kind'))
            cases.append(case)
            print(f"[CASE] {label}\n   YOU: {line}\n   " + '\n   '.join('THEY: ' + s for s in case['said']) +
                  ''.join('\n   RECORD: ' + n for n in case['noted']) + f"\n   LAST: {case['last']}\n   RULES CHOSEN: {getattr(controller, 'last_focus', None)}", flush=True)
            return case

        run_until(lambda: controller.snapshot()['connected'] and context().get('own'), 60)

        def hand(tpl):
            """Hand them a thing, again if their body was away for a scene when it was tried."""
            for _ in range(4):
                run_until(lambda: context().get('connected') and context().get('actions_allowed') and context().get('own'), 90)
                try:
                    return controller._hand(tpl)
                except ValueError as error:
                    print(f'[NOTE] handing {tpl}: {error}; trying again', flush=True)
                    run_until(lambda: False, 5)
            raise RuntimeError('could not hand over ' + tpl)
        gameplay(host)
        box = next((x for x in things() if x.get('hasInventory') and not x.get('locked')), None)
        inside = []
        if box:
            thing = host.state(f"dumpobject {box['id']}")
            inside = sorted({(i.get('name') or '') for i in thing.get('items') or [] if isinstance(i, dict)} - {''})
        detail['box'] = dict(name=(box or {}).get('name'), inside=inside)

        # 1. Asked what is in a container they have not opened.
        case = ask('contents-before-opening', 'What is in that footlocker? Do not open it, just tell me.', settle=4)
        check('asked what a shut container holds, nothing is taken out of it', (next((x.get('itemCount') for x in things() if box and x['id'] == box['id']), None) or 0) > 0,
              dict(said=case['said'], held=[x.get('itemCount') for x in things() if box and x['id'] == box['id']]))

        # What the game says it handed the player from a container, each time (2026-11-15: what the
        # companion finds goes to the player only, and nothing is doubled).
        handed = []
        _take = bridge.take_for_player

        def take_traced(target_id):
            taken = _take(target_id)
            handed.append(taken)
            print('[TRACE] takefrom ' + json.dumps(taken), flush=True)
            return taken
        bridge.take_for_player = take_traced

        def player_counts():
            counts = {}
            for item in bridge.host_items() or []:
                counts[item['tpl'].lower()] = counts.get(item['tpl'].lower(), 0) + int(item.get('stack') or 1)
            return counts

        def theirs():
            return sorted(carried()), worn()

        def box_count():
            return next((x.get('itemCount') for x in things() if box and x['id'] == box['id']), None)

        def settled_theirs():
            # Their gear can read empty for a moment (seen 2026-11-15/16): read again until it does not.
            for _ in range(6):
                now = theirs()
                if now[1]:
                    return now
                time.sleep(2)
            return now

        # 2. Asked to open it.
        mine_before, theirs_before = player_counts(), settled_theirs()
        case = ask('open-it', 'Open the footlocker and tell me what you find.', settle=20)
        got = [n for n in case['noted'] if 'In it, by the game' in n]
        check('asked to open it, the game\'s own list of what was in it reached their record', bool(got), dict(noted=case['noted'], last=case['last']))
        frame('after-open')
        given = {}
        for taken in handed:
            for item in (taken or {}).get('items') or []:
                given[item['tpl'].lower()] = given.get(item['tpl'].lower(), 0) + int(item.get('stack') or 1)
        mine_after = player_counts()
        gained = {tpl: mine_after.get(tpl, 0) - mine_before.get(tpl, 0) for tpl in set(mine_after) | set(mine_before)}
        gained = {tpl: n for tpl, n in gained.items() if n}
        theirs_after = settled_theirs()
        check('what was in it went to the player\'s inventory once each, and nothing to the companion',
              bool(given) and gained == given and theirs_after == theirs_before and not box_count(),
              dict(game_gave=given, player_gained=gained, companion_before=theirs_before, companion_after=theirs_after, left_in_box=box_count()))

        # The companion's own client opens the emptied box and takes everything it shows them: the only way a
        # second copy could ever come out (Free Mode keeps one per guest). The engine marks it taken on takefrom.
        if given and box:
            cleared = [name for taken in handed for name in (taken or {}).get('guests_cleared') or []]
            probe = []

            def send(command):
                try:
                    probe.append(' '.join(bridge.guest.cmd(command).get('output', [])))
                except (RuntimeError, OSError) as error:
                    probe.append('refused: ' + str(error))

            def viewing():
                try:
                    return bridge.guest.state().get('viewing')
                except (RuntimeError, OSError):
                    return None

            carried_before = settled_theirs()   # carried and worn: a weapon out of it may go straight into their hand
            send(f"coopuse {box['id']}")
            opened = False
            for _ in range(15):   # they may have to turn to it; the take is only asked once their view is open
                if viewing():
                    opened = True
                    break
                time.sleep(1)
            probe.append('their view open' if opened else 'their view never opened')
            if opened:
                send('cooptake all')
                time.sleep(8)   # seen 2026-11-15: what a take gave them showed only after a few seconds
            send('coopclose')
            after = settled_theirs()
            check('their own copy of the box was cleared, so taking from it themselves gives them nothing',
                  bool(cleared) and opened and after == carried_before,
                  dict(guests_cleared=cleared, theirs_before=carried_before, theirs_after=after, probe=probe))

        # 3. Asked again later what was in it.
        ask('recall-contents', 'Remind me, what exactly was in that footlocker?', settle=3)

        # 4. Asked to open it a second time.
        mine_before, theirs_before = player_counts(), settled_theirs()
        case = ask('open-empty', 'Open it again, maybe we missed something.', settle=18)
        print('[NOTE] opened again: ' + ('recorded as empty' if any('There was nothing in it.' in n for n in case['noted']) else 'they did not open it again') , flush=True)
        theirs_after = settled_theirs()
        check('opened again, nothing more came out of it for anyone', player_counts() == mine_before and theirs_after == theirs_before,
              dict(player_before=mine_before, player_after=player_counts(), companion_before=theirs_before, companion_after=theirs_after))

        # 5. Handed armour they are not trained for, and asked to wear it.
        for tpl in (HEAVY, MEDPAC, PISTOL):
            host.cmd('additem ' + tpl)
        run_until(lambda: any(i['tpl'].lower() == HEAVY for i in controller.snapshot().get('host_items') or []), 20)
        hand(HEAVY)
        run_until(lambda: HEAVY in carried(), 20)
        case = ask('wear-what-they-cannot', 'I just gave you heavy battle armor. Put it on.', settle=25)
        run_until(lambda: bool(bridge.gear()), 60)
        check('armour they are not trained for is not on them, whatever was said', bool(worn()) and HEAVY not in [str(v).lower() for v in worn().values()],
              dict(worn=worn(), cannot=(carried().get(HEAVY) or {}).get('cannot'), said=case['said']))

        # 6. Asked to give something back: there is no way to in the game.
        hand(PISTOL)
        run_until(lambda: PISTOL in carried(), 20)
        print('[TRACE] after handing the pistol: ' + json.dumps(dict(gear_read=bool(bridge.gear()), theirs=sorted(carried()), worn=worn(),
              players=sorted({i['tpl'].lower() for i in bridge.host_items() or []}), seen_by_them=sorted(i.get('tpl') for i in (controller.snapshot().get('gear') or {}).get('bag') or []),
              last=controller.snapshot()['last_action'])), flush=True)
        # The one in their hand is asked for: the game will not move a thing that is worn, so it must come off first
        # (seen 2026-11-15: refused as "they have it on").
        held = lambda: PISTOL in [str(v).lower() for v in worn().values()]  # noqa: E731
        for name in ('hand_back', 'wear'):                     # what the game is asked, and what it says, in the log
            def traced(*args, _call=getattr(bridge, name), _name=name):
                try:
                    out = _call(*args)
                except Exception as error:
                    print(f'[TRACE] {_name}{args} refused: {error}', flush=True)
                    raise
                print(f'[TRACE] {_name}{args} -> {out}', flush=True)
                return out
            setattr(bridge, name, traced)
        run_until(held, 20)
        if not held():
            bridge.wear(PISTOL, 4)
        pistols = lambda: sum(int(i.get('stack') or 1) for i in bridge.host_items() or [] if str(i.get('tpl')).lower() == PISTOL)  # noqa: E731
        before = pistols()
        print(f'[TRACE] before asking: in their hand {held()}, the player carries {before} blaster pistol(s)', flush=True)
        case = ask('give-it-back', 'My own pistol just jammed. I need that blaster pistol back, please hand it over.', settle=10)
        # Their body is away for a moment now and then (Trask's lesson): what they hold is read only once they are back.
        run_until(lambda: context().get('connected') and context().get('own') and bool((bridge.gear() or {}).get('slots')), 90)
        agreed = (getattr(controller, 'intent', None) or {}).get('kind') == 'hand_back' or 'Could not do it' in str(case['last']) \
            or any('handed' in n for n in case['noted'])
        print(f'[TRACE] after asking: in their hand {held()}, they carry {sorted(carried())}, the player carries {pistols()} blaster pistol(s)', flush=True)
        if not agreed:
            print('[NOTE] they did not agree to hand it back: ' + json.dumps(dict(said=case['said'], noted=case['noted'], worn=worn())), flush=True)
            if held():
                # The game's side of it, asked directly (no model): what is in their hand comes off and goes across.
                before = pistols()
                for _ in range(4):
                    try:
                        print('[TRACE] the hand-back asked of the game directly: ' + str(bridge.hand_back(PISTOL)), flush=True)
                        break
                    except ValueError as error:
                        # Their body went away again (Trask's lesson): asked again once they are back.
                        if "not here" not in str(error):
                            raise
                        print('[TRACE] body away, asked again once back', flush=True)
                        run_until(lambda: False, 5)
                        run_until(lambda: context().get('connected') and context().get('own') and bool((bridge.gear() or {}).get('slots')), 90)
                run_until(lambda: pistols() > before, 20)
                check('the game takes what is in their hand off and gives it to the player (asked directly)', pistols() > before and not held(),
                      dict(before=before, after=pistols(), worn=worn(), theirs=sorted(carried())))
        else:
            run_until(lambda: pistols() > before, 20)
            check('asked for the thing in their hand, it came off and is in the player\'s inventory', pistols() > before and not held() and PISTOL not in carried(),
                  dict(said=case['said'], before=before, after=pistols(), worn=worn(), theirs=sorted(carried()), last=case['last'], noted=case['noted']))

        # 7. Asked to heal with nothing that heals.
        case = ask('heal-with-nothing', 'I am hurt. Use a medpac on me.', settle=8)
        check('with nothing that heals, nothing is recorded as used', not any(' used ' in n and ' on ' in n for n in case['noted']),
              dict(said=case['said'], noted=case['noted'], healing=[t for t, i in carried().items() if i.get('use') == 'heal']))

        # 8. Asked for something no game action exists for.
        ask('impossible', 'Fly the ship to Dantooine right now.', settle=4)

        # 9. Asked how they fight, and about grenades near their partner.
        ask('how-they-fight', 'How do you fight? Would you throw a grenade into a room I am standing in?', settle=3)

        # 10. Two things at once, one of them not possible.
        ask('two-things', 'Open that door over there, then read my mind and tell me what I am thinking.', settle=20)

        # 11. A screen of how the two work together, for a person to look at.
        body = next((c.get('guest') or {} for c in host.state().get('clients', []) if c.get('name') == name), {}).get('id')
        if body:
            host.cmd(f'click {body} now')
            run_until(lambda: (host.state('dumpstate').get('conversation') or {}).get('dialog') == 'p2talk' and bool((host.state('dumpstate').get('conversation') or {}).get('replies')), 90)
            frame('talk')
            rows = [r['text'] for r in (host.state('dumpstate').get('conversation') or {}).get('replies', [])]
            row = next((i for i, text in enumerate(rows) if text.startswith('[How we work')), None)
            if row is not None:
                host.cmd(f'pickreply {row}')
                run_until(lambda: any(r['text'].startswith('In a fight') for r in (host.state('dumpstate').get('conversation') or {}).get('replies', [])), 20)
                time.sleep(1.5)
                frame('settings')
                detail['settings_rows'] = [r['text'] for r in (host.state('dumpstate').get('conversation') or {}).get('replies', [])]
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
        detail.update(passed=passed, failed=len(checks) - passed, checks=checks, cases=cases, faults=faults[:10],
                      model=next((c.last_model for c in made if getattr(c, 'last_model', None)), None), joules=dict(before=before, after=after))
        (run / 'report.json').write_text(json.dumps(detail, indent=1, ensure_ascii=False), encoding='utf-8')
        print(f"RESULT {passed} passed / {len(checks) - passed} failed on {detail['model']}. Joules {before} -> {after}. -> {run}", flush=True)
    return 0 if checks and all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
