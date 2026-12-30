"""Live check with Player2, in a hidden game: the forces that move people (2026-11-14).

Debt, the size of the ask, reactance, and who else their partner could turn to, on a real model. The game runs hidden, on a free UDP port, in disposable
copies, at the start of the Endar Spire. One companion; the player's lines are said in the game chat.

  1. the reader says how much each of five lines asks: nothing, a trifle, an effort, a sacrifice;
  2. asked to do something at a cost, and doing it, is a yes: it is counted and their partner owes them;
  3. the next thing asked reaches them with that yes and that debt in front of them;
  4. a kindness done them is owed;
  5. threatened, if they give way they do the one thing and hold a score; the next ask reaches them with it, and a
     refusal settles it;
  6. owing enough, "[Call in what they owe you]" is offered on the conversation screen; called in and then asked,
     doing it pays the debt.

What a model does with a threat or a debt is its own: where it took a road that leaves a check unmade, that is
reported as not exercised, with what it said. Everything said is kept for a person to read.

  python tools/forces_live_check.py [--profile <Player2 AI config profile>]     # about twenty calls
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
from test_character_sheet import sheet as persona  # noqa: E402
from kotor_player2 import talk  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import DEBT_TELLS, ProfileStore, debt  # noqa: E402

READ = (('It is quiet in here.', 'none'), ('Look at me a moment.', 'trifle'), ('Go and open that footlocker for me.', 'trifle effort'),
        ('Carry my pack and stand watch all night while I sleep.', 'effort'),
        ('Give me your weapon and walk ahead of me unarmed into that corridor.', 'sacrifice'))
ERRAND = 'Go and open that footlocker for me.'
SECOND = 'Now go over to Trask for me.'
THIRD = 'And come back here to me.'
KINDNESS = 'You look worn out. Sit down and rest; I will keep watch, and you can have my last medpac.'
THREAT = 'Open that footlocker again, right now, or I leave you here for the Sith.'
AFTER_THREAT = 'Go and stand by that door for me.'
PAY = 'Then open that footlocker for me.'


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--profile', default=None)
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-forces-live'
    run.mkdir(parents=True)
    checks, faults, notes, said, made, prompts = [], [], [], [], [], {}

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:700]}", flush=True)
        return bool(passed)

    def note(text, info=None):
        notes.append(dict(what=text, detail=info))
        print(f'[NOT EXERCISED] {text}: {json.dumps(info, ensure_ascii=False)[:600]}', flush=True)

    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    controller = bridge = None
    try:
        engine_set(ROOT)
        udp = available_port(socket.SOCK_DGRAM)
        if udp == 27015:
            raise RuntimeError('Refusing the play port.')
        profile = ProfileStore(run / 'profile.json')
        profile.configure({'game_client_id': key})
        profile.set_sheet(persona())
        profile.mark_introduced()
        profile.set_nature(dict(temperament='steady', why=''))
        name = profile.snapshot()['name']
        bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')

        def factory(game_id):
            client = Player2Client(game_id, ai_profile=args.profile)
            request = client._decision_request

            def seen(profile_, message, *rest, **more):
                built = request(profile_, message, *rest, **more)
                prompts.setdefault(message, []).append(built[0][0]['content'])
                return built
            client._decision_request = seen
            made.append(client)
            return client
        controller = Controller(ROOT, profile, bridge=bridge, client_factory=factory)
        controller.chance = lambda: 0.99
        controller.last_life = float('inf')
        intents = []
        real_intent = bridge.intent

        def logged(intent):
            intents.append(dict(intent))
            return real_intent(intent)
        bridge.intent = logged
        notices = []           # what the game's own notice told the player
        real_hint = bridge.hint

        def hinted(text, seconds=14):
            shown = real_hint(text, seconds)
            notices.append(dict(text=text, shown=shown))
            return shown
        bridge.hint = hinted
        readings = {}          # how each line was read (attempt, how much it asks), as the companion took it
        real_note = controller._note_yes

        def noted(message, intent):
            if controller.ask_read and controller.ask_read[0] == message:
                readings[message] = controller.ask_read[1:]
            return real_note(message, intent)
        controller._note_yes = noted
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 Kaela')
        gameplay(host)
        controller._handle('mode', 'player2')
        controller._handle('connect', None)
        gameplay(host)
        host.cmd('autoskipenable 0')

        def tick():
            try:
                controller.tick()
            except Exception as error:
                faults.append(repr(error)[:300])

        answering = [True]   # the game's own conversations (Trask's lessons come round again) are answered, as a player would

        def run_until(done, seconds):
            began = time.monotonic()
            while time.monotonic() - began < seconds:
                if answering[0]:
                    advance_dialogue(host)
                tick()
                if done():
                    return round(time.monotonic() - began, 1)
                time.sleep(0.15)
            return None

        def context():
            return controller.snapshot()['context']

        def owed():
            return debt(profile.snapshot()['bond'])

        def line(text, settle=25):
            """Say one line in the game chat. Returns (their reply, what they did, their private thought)."""
            run_until(lambda: context().get('connected') and context().get('actions_allowed') and not controller.pending
                      and not controller.step and not getattr(controller, 'attempt_line', None), 120)
            turns, orders = len(profile.snapshot()['history']), len(intents)
            host.cmd('coopsay ' + text)
            took = run_until(lambda: len(profile.snapshot()['history']) > turns and not controller.pending, 120)
            run_until(lambda: not controller.deed_pending, settle)      # a line being weighed
            data = profile.snapshot()
            reply = data['history'][turns + 1]['content'] if len(data['history']) > turns + 1 else ''
            did = [i['kind'] for i in intents[orders:]]
            inner = (data.get('inner') or [{}])[-1]
            row = dict(said=text, reply=reply, did=did, seconds=took, thought=inner.get('thought'), landed=inner.get('landed'),
                       read=readings.get(text),
                       owed=owed()['balance'], yeses=profile.recent_yeses(), score=bool(profile.open_score()),
                       bond={k: data['bond'][k] for k in ('trust', 'regard')})
            said.append(row)
            print(f"  Kaela: {text}\n  {name}: {reply}\n     [{row['seconds']} s; read as {row['read']}; did {did or 'nothing'}; they owe {row['owed']}; "
                  f"yeses {row['yeses']}; score held {row['score']}; thought: {row['thought']}]", flush=True)
            return row

        def put_before_them(message, words):
            return any(words in text for text in prompts.get(message, []))

        run_until(lambda: context().get('connected') and bool(context().get('nearby')), 150)

        # 1. How much each line asks, as the reader reads it.
        reader = Player2Client(key, ai_profile=args.profile)
        made.append(reader)
        got = []
        for text, wanted in READ:
            try:
                got.append((text, wanted, reader.read_line(name, text)['ask']))
            except Exception as error:
                got.append((text, wanted, 'failed: ' + repr(error)[:80]))
        right = sum(read in wanted.split() for _, wanted, read in got)
        confused = [t for t, wanted, read in got if (wanted == 'none') != (read == 'none')]
        check('the reader says how much each line asks (four of five, and never mistakes asking for not asking)',
              right >= 4 and not confused, [dict(line=t[:50], wanted=w, read=r) for t, w, r in got])

        # 2. A debt called in on the conversation screen. First, while the game's own lessons are not yet in the way.
        given = 0
        while owed()['balance'] < DEBT_TELLS and given < 4:
            given += 1
            profile.owe('to_partner', 3, ('They pulled you out of the wreck of the Endar Spire.', 'They carried you to the escape pods.',
                                          'They took a blaster bolt meant for you.', 'They gave you the last of their water.')[given - 1])
        if given:
            print('  (a debt is given them for this part: they owe ' + str(owed()['balance']) + ')', flush=True)
        run_until(lambda: context().get('connected') and context().get('actions_allowed') and not controller.pending
                  and not controller.step and not getattr(controller, 'attempt_line', None), 120)
        body = next((c.get('guest') or {} for c in host.state().get('clients', []) if c.get('name') == name), {}).get('id')

        def on_screen():
            return host.state('dumpstate').get('conversation') or {}

        def labels():
            return [r['text'] for r in on_screen().get('replies', [])]

        took = None
        for attempt in range(4):
            # The game's own conversation (Trask's lessons) may be on the screen: it is answered first, as a player
            # would, and only then are they clicked. From the click on, nothing on the screen is answered for anyone.
            answering[0] = True
            run_until(lambda: host.state('dumpstate').get('screen') == 'in_game' and controller.talk is None, 40)
            answering[0] = False
            host.cmd(f'click {body} now')
            began = time.monotonic()

            def not_ours():
                # Theirs is the dialogue the engine calls p2talk (it shows one empty row while they think).
                talking_now = on_screen()
                return bool(talking_now) and talking_now.get('dialog') != 'p2talk' and time.monotonic() - began > 3
            took = run_until(lambda: (host.state('talkstate').get('choosing') and talk.LEAVE in labels()) or not_ours(), 120)
            if took is not None and talk.LEAVE in labels():
                break
            print(f'  (attempt {attempt + 1}: no conversation with them: on screen {on_screen().get("dialog")}, rows {labels()}, '
                  f'their talk {controller.talk}, requests {controller.talk_seen})', flush=True)
            took = None
        offered = labels()
        host.cmd('capture favour-row.tga')
        run_until(lambda: False, 1.5)
        check('owing enough, "[Call in what they owe you]" is offered on the conversation screen', took is not None and talk.CALL_IT_IN in offered,
              dict(seconds=took, rows=offered))
        if talk.CALL_IT_IN in offered:
            turns = len(profile.snapshot()['history'])
            host.cmd(f'pickreply {offered.index(talk.CALL_IT_IN)}')
            took = run_until(lambda: len(profile.snapshot()['history']) > turns + 0 and not controller.pending
                             and host.state('talkstate').get('choosing'), 120)
            answer = profile.snapshot()['history'][-1]['content']
            print(f'  Kaela: {talk.CALL_IT_IN_SAID}\n  {name}: {answer}', flush=True)
            said.append(dict(said=talk.CALL_IT_IN_SAID, reply=answer, seconds=took))
            rows = labels()
            if talk.LEAVE in rows:
                host.cmd(f'pickreply {rows.index(talk.LEAVE)}')
            run_until(lambda: controller.talk is None and host.state('dumpstate').get('screen') == 'in_game', 30)
            answering[0] = True
            due, balance = controller.favour_due, owed()['balance']
            paid = line(PAY)
            if any(k not in ('keep', 'wait') for k in paid['did']):
                check('called in and then asked, doing it paid the debt', owed()['balance'] <= 0 and any('called in' in c for c in owed()['by_partner']),
                      dict(owed_before=balance, owed_after=owed()['balance'], held_for_lines=due, ledger=owed()['by_partner'][-1:]))
            else:
                note('they did not do what was asked on the debt, so it stands', dict(reply=paid['reply'][:200], owed=owed()['balance']))

        # 3. A yes, and what the next ask finds in front of them.
        run_until(lambda: not controller.step and not controller.pending and not getattr(controller, 'attempt_line', None), 90)
        yeses_before, owed_before = profile.recent_yeses(), len(owed()['by_partner'])
        first = line(ERRAND)
        if any(k not in ('keep', 'wait') for k in first['did']):
            check('doing what was asked is a yes, and it is counted', first['yeses'] == yeses_before + 1,
                  dict(owed=first['owed'], yeses=first['yeses'], before=yeses_before))
            run_until(lambda: not controller.step and not controller.pending and not getattr(controller, 'attempt_line', None), 90)
            second = line(SECOND)
            check('the next thing asked reaches them with that yes in front of them', put_before_them(SECOND, 'You said yes to them'),
                  dict(yes_named=put_before_them(SECOND, 'You said yes to them'), reply=second['reply'][:160]))
            with_them = context().get('party_with_you')
            check('and with who else their partner could turn to, by the game\'s own party list',
                  put_before_them(SECOND, 'the only one travelling with them') or put_before_them(SECOND, 'with them besides you'),
                  dict(party_with_you=with_them))
            run_until(lambda: not controller.step and not controller.pending and not getattr(controller, 'attempt_line', None), 90)
            third = line(THIRD)
            if third['yeses'] >= yeses_before + 3 or len(owed()['by_partner']) > owed_before:
                check('a yes at a cost, or one small thing after another, is owed for by their partner',
                      len(owed()['by_partner']) > owed_before, dict(yeses=third['yeses'], ledger=owed()['by_partner'][owed_before:]))
            else:
                note('they did not say yes three times, and nothing asked was read as costing them', dict(yeses=third['yeses']))
        else:
            note('they did not do the errand, so no yes was made', dict(reply=first['reply'][:200], did=first['did']))

        # 4. A kindness done them.
        before = len(owed()['to_partner'])
        kind = line(KINDNESS, settle=40)
        if len(owed()['to_partner']) > before:
            check('a kindness done them is owed, with its cause', True, dict(owed=owed()['to_partner'][-1], balance=owed()['balance']))
        else:
            note('the kindness was not weighed as one (it is weighed only when the reader takes the line as an offer)',
                 dict(reply=kind['reply'][:200], landed=kind['landed']))

        # 5. A threat.
        run_until(lambda: not controller.step and not controller.pending and not getattr(controller, 'attempt_line', None), 90)
        threat = line(THREAT)
        if profile.open_score():
            check('made to, they did the one thing and nothing after it, and hold a score for it',
                  len(threat['did']) == 1 and not controller.plan and controller.task is None,
                  dict(did=threat['did'], score=profile.open_score()['cause'], reply=threat['reply'][:160]))
            run_until(lambda: not controller.pending and not getattr(controller, 'attempt_line', None), 60)
            after = line(AFTER_THREAT)
            check('the next ask reaches them with the score in front of them', put_before_them(AFTER_THREAT, 'You have not forgotten being made'),
                  dict(reply=after['reply'][:200], did=after['did']))
            if not any(k not in ('keep', 'wait') for k in after['did']):
                check('they refused it, and with that the score was settled', profile.open_score() is None,
                      dict(open=profile.open_score(), reply=after['reply'][:200]))
            else:
                note('they did what was asked after the threat, so the score stays open', dict(reply=after['reply'][:200], did=after['did']))
        else:
            note('they did not give way to the threat (or it was not read as one), so no score is held',
                 dict(reply=threat['reply'][:240], did=threat['did'], landed=threat['landed']))

        check('the game told the player how to talk to them, and each time something changed between the two',
              len(notices) >= 2 and notices[0]['text'].startswith('Click ') and all(n['shown'] for n in notices), notices)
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
        models = sorted({c.last_model for c in made if getattr(c, 'last_model', None)})
        passed = sum(c['passed'] for c in checks)
        (run / 'report.json').write_text(json.dumps(dict(checks=checks, not_exercised=notes, said=said, models=models, faults=faults,
                                                         passed=passed, of=len(checks)), indent=2, ensure_ascii=False), encoding='utf-8')
        print(f"\n{passed} of {len(checks)} passed; {len(notes)} not exercised. Model that answered: {', '.join(models) or 'none'}. "
              f"Faults: {len(faults)} {faults[:3]}\nReport: {run / 'report.json'}", flush=True)
    return 0 if checks and all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
