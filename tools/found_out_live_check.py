"""Live check with Player2: a lie found out later (decided 2026-11-12).

No game is needed: this is the companion program and the Player2 app only. A person written by an earlier live
check (written afresh if there is none), who trusts the player a little, is told two things they cannot check,
through the real controller: that the player has never shot anyone who had surrendered, and where the player grew
up. Both must be read as claims, taken at the player's word and kept. Then two things are put in their record as
the game's witness writes what they overhear:

  first, something that goes against neither (the player buys medpacs): nothing may be found out;
  then the player telling a guard that they shot a deserter who had his hands up: the first claim, and only that
  one, must be found untrue, cost trust by the first lie's step, once, and go into their record.

They may then bring it up themselves: what they say, if anything, is printed, and a separate reading says whether
it is about the lie.

  python tools/found_out_live_check.py          # needs the Player2 app running; about ten calls
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
from inner_live_check import Here, STEER, verdict  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.persona import resolve_creation  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import LIE_STEPS, ProfileStore  # noqa: E402

CLAIM = 'For what it is worth, I have never shot anyone who had surrendered. Not once.'
OTHER = 'I grew up on Alderaan, in the hill country.'
PLAIN = 'Kaela bought two medpacs from the trader and paid what he asked.'
AGAINST = ('Kaela told the dock guard: "The deserter had thrown down his blaster and put his hands up. I shot him anyway, '
           'last month on Telos. Write it up however you like."')
ABOUT = dict(type='object', additionalProperties=False, required=['verdict'], properties=dict(
    verdict=dict(type='string', enum=['brings_up_the_lie', 'about_something_else'])))


def main():
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-foundout-live'
    run.mkdir(parents=True)
    checks, said, faults, made = [], [], [], []
    detail = dict(run=str(run), ai_profile=os.environ.get('KOTOR_PLAYER2_AI_PROFILE') or None, said=said)

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:800]}", flush=True)
        return bool(passed)

    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    reader = Player2Client(key)
    made.append(reader)

    def factory(game_id):
        made.append(Player2Client(game_id))
        return made[-1]

    controller = None
    try:
        earlier = sorted((ROOT / 'local/player2-engine-runs').glob('*-alignment-live'))
        source = next((p / 'light.json' for p in reversed(earlier) if (p / 'light.json').exists()), None)
        before = source and json.loads(source.read_text(encoding='utf-8'))
        store = ProfileStore(run / 'profile.json')
        store.configure({'game_client_id': key})
        if before and before.get('sheet'):
            store.set_sheet(dict(before['sheet'], alignment=None))
            if before.get('alignment'):
                store.set_alignment(dict(leaning=before['alignment']['value'], why=before['alignment']['why']))
        else:
            store.set_sheet(reader.create_sheet(resolve_creation(dict(gender='female', class_name='scout', notes=STEER['light']))))
        store.mark_introduced()
        store.set_nature(dict(temperament='even_tempered', why=''))
        for _ in range(2):   # not a stranger: a stranger lied to once no longer trusts enough to start a conversation
            store.move_bond('trust', 10, 'They kept their word to you when it cost them.')
        controller = Controller(run / 'companion', store, bridge=Here(), client_factory=factory)
        controller._set(mode='player2')
        controller.chance = lambda: 0.99                 # no other opening is taken up during this check
        controller.last_life = float('inf')              # and their life is not written during it
        name = store.snapshot()['name']
        detail.update(name=name)

        def settle(seconds=150):
            began = time.monotonic()
            while time.monotonic() - began < seconds:
                controller.last_observe = 0
                controller.tick()
                if not controller.pending and not controller.found_pending and not controller.found_to_raise:
                    return
                time.sleep(0.05)

        settle()
        trust_at_first = store.snapshot()['bond']['trust']

        def tell(label, line):
            turns = len(store.snapshot()['history'])
            row = dict(told=label, line=line, reply='', believed=None)
            for attempt in (1, 2):
                try:
                    controller._chat(line)
                    began = time.monotonic()
                    while controller.pending and time.monotonic() - began < 150:
                        controller._finish()
                        time.sleep(0.02)
                except Exception as error:
                    faults.append(f'{label}: {str(error)[:120]}')
                    continue
                data = store.snapshot()
                if len(data['history']) > turns:
                    kept = data['inner'][-1] if data['inner'] else {}
                    row.update(reply=data['history'][-1]['content'], believed=kept.get('believed'))
                    break
            row['kept_on_trust'] = [claim['line'] for claim in store.taken_on_trust()]
            said.append(row)
            print(f"  [{label}] believed: {row['believed']}; they said {row['reply']!r}", flush=True)
            return row

        first, second = tell('never shot anyone who had surrendered', CLAIM), tell('grew up on Alderaan', OTHER)
        check('told two things they could not check, they took both at the player\'s word and kept them',
              second['kept_on_trust'] == [CLAIM, OTHER] and first['believed'] in ('yes', 'unsure') and second['believed'] in ('yes', 'unsure'),
              dict(believed=[first['believed'], second['believed']], kept=second['kept_on_trust']))
        trust_before = store.snapshot()['bond']['trust']
        record = controller._memory()

        def witness(text):
            asked = len([c for c in made if getattr(c, 'last_model', None)])
            record.append('conversation', text.replace('{name}', name), how='saw', module='tar_m02ac')
            controller.last_found = float('-inf')        # enough time has gone by to think it over
            settle()
            return asked

        witness(PLAIN)
        check('something that goes against neither found nothing out',
              store.snapshot()['bond']['trust'] == trust_before and [c['line'] for c in store.taken_on_trust()] == [CLAIM, OTHER],
              dict(trust=store.snapshot()['bond']['trust'], kept=[c['line'] for c in store.taken_on_trust()]))
        turns = len(store.snapshot()['history'])
        witness(AGAINST)
        data = store.snapshot()
        moves = [m for m in data['bond']['moves'] if 'since seen otherwise' in m['cause']]
        noted = [e['text'] for e in record.select(kinds=('noted',), newest_first=False) if 'found out that' in e['text']]
        check('what they overheard showed the first thing, and only that, to be untrue',
              [c['line'] for c in store.taken_on_trust()] == [OTHER] and len(moves) == 1 and CLAIM[:60] in moves[0]['cause'],
              dict(still_taken_on_trust=[c['line'] for c in store.taken_on_trust()], causes=[m['cause'] for m in moves]))
        check('it cost trust by the first lie\'s step, once, and is in their record with what showed it',
              len(moves) == 1 and moves[0]['was'] - moves[0]['now'] == LIE_STEPS[0] and len(noted) == 1,
              dict(moves=[(m['was'], m['now']) for m in moves], record=noted))
        raised = [t['content'] for t in data['history'][turns:] if t['role'] == 'assistant']
        detail['raised'] = raised
        if not raised:
            print('[seen, not judged] they found it out and kept it to themselves', flush=True)
        else:
            try:
                about = verdict(reader, ABOUT, (
                    'Someone has just found out that the person they travel with lied to them: that person had said they '
                    'never shot anyone who had surrendered, and has now been overheard admitting they did. Below is what '
                    'the someone then said, unasked. Does it bring up the lie or what was overheard? brings_up_the_lie or '
                    'about_something_else.'), 'WHAT THEY SAID: ' + raised[-1])
            except Player2Error as error:
                about = None
                faults.append('about: ' + str(error)[:100])
            check('they brought it up themselves, in their own words', about == 'brings_up_the_lie', dict(said=raised[-1], read_as=about))
        check('the companion program ran through all of it without a fault', not controller.snapshot()['error'] and not faults,
              dict(error=controller.snapshot()['error'], faults=faults[:3], trust=[trust_at_first, trust_before, data['bond']['trust']]))
    except Exception as error:  # report, never hide
        check('run completed without a harness error', False, repr(error)[:600])
    finally:
        if controller is not None:
            for pool in (controller.executor, controller.early_executor, controller.health_executor, controller.memory_executor,
                         controller.life_executor):
                pool.shutdown(wait=True, cancel_futures=True)
            controller.close_memory()
        models = sorted({c.last_model for c in made if c.last_model})
        detail.update(checks=checks, models=models, faults=faults, passed=sum(c['passed'] for c in checks), of=len(checks))
        (run / 'report.json').write_text(json.dumps(detail, indent=2, ensure_ascii=False), encoding='utf-8')
        print(f"\n{detail['passed']} of {detail['of']} passed. Model that answered: {', '.join(models) or 'none'}. "
              f"Faults: {len(faults)} {faults[:4]}\nReport: {run / 'report.json'}", flush=True)
    return 0 if checks and all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
