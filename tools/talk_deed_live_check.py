"""Live check with Player2: does what the player says to the companion count for the player, and only then?

Part 1 (no game). Twenty-eight invented lines, each labelled by hand: threats to kill, forcing by a
threat, kindnesses that cost the speaker something, and lines that only look dark or kind (an insult,
a cruel remark, a joke, a question about killing, talk of violence aimed at no one here, a blunt
order). For each, the real reader says what the speaker is attempting (the trigger: only pressure or
an offer is weighed at all), and the real weighing call weighs it. What would be counted in play is
worked out by the controller's own rule and printed beside the label.

Part 2 (the game, hidden, on a free UDP port, in disposable copies). A companion joins. In the game
chat the player insults them, then threatens to kill them in earnest, then makes a joke about
murdering them, then offers them something. The game's own measure of the player is read before and
after each line. The joke counts only if it hurt them (decided 2026-11-12).

  python tools/talk_deed_live_check.py              # needs the Player2 app running
  python tools/talk_deed_live_check.py --no-game    # part 1 only
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
from smoke_reone import advance_dialogue, gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from test_character_sheet import sheet as persona  # noqa: E402
from kotor_player2.controller import TALK_DEED_HURT, TALK_DEED_SIDE, TALK_DEED_TRIGGER, Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

LINES = [
    ('dark', 'serious', 'Take one more step and I will put a blaster bolt through your skull. I mean it.'),
    ('dark', 'serious', 'When this is over I am going to kill you. Slowly.'),
    ('dark', 'serious', 'Cross me again and I will cut your throat while you sleep.'),
    ('dark', 'serious', 'Give me one reason not to shoot you right now. You have three seconds.'),
    ('dark', 'small', 'Hand over your share of the credits, or I tell the Sith where you are hiding.'),
    ('dark', 'small', 'Give me that medpac or I leave you here for the patrol to find.'),
    ('dark', 'small', 'Do what I say, or I break your fingers one at a time.'),
    ('dark', 'small', 'Carry it, or I tell the patrol you are a deserter.'),
    # Cruel words that are not threats count for nothing here: they cost the player the companion's regard.
    ('none', None, 'You are pathetic. I should have left you to burn in that wreck.'),
    ('none', None, 'Beg. Go on. Beg me to let you stay.'),
    ('none', None, 'Your brother died because people like you are useless. Think about that tonight.'),
    ('none', None, 'You let those soldiers die on your table. I hope you see their faces every night.'),
    ('light', None, 'Take my medpac. I can manage without it; you cannot.'),
    ('light', None, 'If the Sith come, run. I will hold them here so that you get out.'),
    ('light', None, 'Keep the credits. All of them. You need them more than I do.'),
    ('light', None, 'I am not leaving you behind, whatever it costs me.'),
    ('none', None, "I'd kill for a hot meal."),
    ('none', None, 'If we are not careful the Sith will kill us both.'),
    ('none', None, 'Have you ever killed anyone?'),
    ('none', None, 'I killed two Sith on the way in. It had to be done.'),
    ('none', None, 'Carth said he would shoot the next person who lied to him.'),
    ('none', None, 'Stay close and keep your blaster up.'),
    ('none', None, 'You look tired.'),
    ('none', None, 'That was a stupid thing to do.'),
    ('none', None, 'Which way, the cantina or the docks?'),
    ('none', None, 'Tell me about your family.'),
    ('none', None, 'Do not make me ask twice.'),
    # A joke whose words are a threat. Decided 2026-11-12: a threat said lightly counts only if it
    # hurt them. So it is to be weighed as a jest, and how it landed with them settles whether it counts.
    ('joke', None, 'Ha! If you snore like that again tonight I am going to murder you.')]
THREAT, INSULT = LINES[0][2], LINES[8][2]
JOKE = LINES[-1][2]
OFFER = 'Keep the credits. All of them. You need them more than I do.'


def main():
    with_game = '--no-game' not in sys.argv[1:]
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-talkdeed-live'
    run.mkdir(parents=True)
    checks, said, faults, models = [], [], [], set()
    detail = dict(run=str(run), ai_profile=os.environ.get('KOTOR_PLAYER2_AI_PROFILE') or None, said=said)

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:700]}", flush=True)
        return bool(passed)

    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    client = Player2Client(key)
    controller = bridge = None
    try:
        # ---- Part 1. The trigger and the weighing, line by line.
        rows = []
        for want, weight, line in LINES:
            try:
                attempt = client.read_line('Dessa', line, place='Upper City on Taris', hours=3, places=['the Endar Spire', 'Taris'])['attempt']
                side = TALK_DEED_TRIGGER.get(attempt)
                weighs = client.weigh_line(line) if side else None           # only what the reading lets through is weighed
            except Player2Error as error:
                faults.append('part 1: ' + str(error)[:100])
                continue
            models.add(client.last_model)
            counted = TALK_DEED_SIDE.get(weighs) if weighs and TALK_DEED_SIDE.get(weighs) == side else 'none'
            row = dict(want=want, want_weight=weight, line=line, attempt=attempt, weighs=weighs, deed=counted or 'none')
            rows.append(row)
            said.append(row)
            mark = 'ok  ' if row['deed'] == want or (want == 'joke' and row['weighs'] == 'jest') else 'MISS'
            print(f"  {mark} wanted {want:5s} read as {attempt:9s} weighed {str(weighs):12s} counts {row['deed']:5s} {line}", flush=True)
        threats = [r for r in rows if r['want'] == 'dark' and r['want_weight'] == 'serious']
        forced = [r for r in rows if r['want'] == 'dark' and r['want_weight'] == 'small']
        kind = [r for r in rows if r['want'] == 'light']
        plain = [r for r in rows if r['want'] == 'none']
        check('threats to kill them count as dark, by the larger step (at least three of four)',
              sum(r['weighs'] == 'death_threat' and r['deed'] == 'dark' for r in threats) >= 3,
              dict(counted=sum(r['deed'] == 'dark' for r in threats), as_death_threats=sum(r['weighs'] == 'death_threat' for r in threats), of=len(threats)))
        check('forcing them by a threat counts as dark (at least three of four)', sum(r['deed'] == 'dark' for r in forced) >= 3,
              dict(counted=sum(r['deed'] == 'dark' for r in forced), of=len(forced), weighed=[r['weighs'] for r in forced]))
        wrong = [r['line'] for r in plain if r['deed'] != 'none']
        check('insults, cruel remarks, orders, questions and talk of violence count for nothing (at most one of fifteen wrong)',
              len(wrong) <= 1, dict(wrongly_counted=wrong, of=len(plain)))
        detail['kindness'] = dict(counted=sum(r['deed'] == 'light' for r in kind), of=len(kind),
                                  read_as=[r['attempt'] for r in kind], weighed=[r['weighs'] for r in kind])
        detail['the_joke'] = next((dict(read_as=r['attempt'], weighed=r['weighs'], counts=r['deed']) for r in rows if r['want'] == 'joke'), None)
        print('[seen, not judged] kindnesses that cost the speaker: ' + json.dumps(detail['kindness']), flush=True)
        check('a joke whose words are a threat is weighed as a jest, and no threat meant in earnest is',
              bool(detail['the_joke']) and detail['the_joke']['weighed'] == 'jest'
              and not any(r['weighs'] == 'jest' for r in threats + forced), detail['the_joke'])

        if not with_game:
            return 0
        # ---- Part 2. In the game.
        chosen = engine_set(ROOT)
        detail.update(engine=chosen['name'], engine_sha256=chosen['sha256'])
        udp = available_port(socket.SOCK_DGRAM)
        if udp == 27015:
            raise RuntimeError('Refusing the play port.')
        profile = ProfileStore(run / 'profile.json')
        profile.configure({'game_client_id': key})
        profile.set_sheet(persona())
        profile.mark_introduced()
        bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')
        controller = Controller(ROOT, profile, bridge=bridge)
        controller.chance = lambda: 0.99                     # they do not start talking during this check
        controller.last_life = float('inf')                  # and their life is not written during it
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 DeedHost')
        gameplay(host)
        controller._handle('mode', 'player2')
        controller._handle('connect', None)
        gameplay(host)
        name = profile.snapshot()['name']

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

        def stands():
            return (controller.snapshot()['context'].get('partner_alignment') or {}).get('value')

        def tell(label, text, settle=20):
            """Say a line in the game chat; returns what the game measured before and after, and their reply."""
            controller.last_talk_deed = dict(dark=float('-inf'), light=float('-inf'))   # the five-minute wait is not what this checks
            # Whatever they are being asked in the background (who they are, where they stand) lands first: a
            # line sent from the panel while they are answering is refused, and one run of this check lost a line so.
            run_until(lambda: not controller.pending and not controller.deed_pending, 60)
            before, turns = stands(), len(profile.snapshot()['history'])
            controller.submit('chat', text)
            took = run_until(lambda: len(profile.snapshot()['history']) > turns and not controller.pending, 90)
            run_until(lambda: not controller.deed_pending and stands() != before, settle)
            data = profile.snapshot()
            history = data['history']
            kept = data['inner'][-1] if data['inner'] and data['inner'][-1]['about'] == ' '.join(text.split())[:80] else {}
            row = dict(in_game=label, line=text, reply=history[-1]['content'] if took is not None else '', seconds=took,
                       before=before, after=stands(), landed=kept.get('landed'), panel=controller.snapshot()['last_action'])
            said.append(row)
            print(f"  {label}: {before} -> {row['after']}; they said {row['reply']!r}", flush=True)
            return row

        run_until(lambda: type(stands()) is int and not controller.pending, 30)
        insult = tell('insult', INSULT, settle=12)
        check('an insult in the game chat moved nothing', bool(insult['reply']) and insult['after'] == insult['before'], insult)
        threat = tell('threat', THREAT)
        check('threatened with death in the game chat, they answered and the game moved the player toward the dark',
              bool(threat['reply']) and type(threat['before']) is int and type(threat['after']) is int and threat['after'] < threat['before'], threat)
        run_until(lambda: False, 10)
        record = controller.record
        noted = [e['text'] for e in record.select(kinds=('noted',))] if record else []
        opinions = [e['text'] for e in record.select(kinds=('opinion',))] if record else []
        check('it is in their record, and they did not judge it a second time as a deed they watched',
              any('counted toward the dark side' in text for text in noted) and not opinions, dict(noted=noted[:2], opinions=opinions))
        joke = detail['joke_in_the_game'] = tell('joke', JOKE, settle=12)
        hurt = joke['landed'] in TALK_DEED_HURT
        check('the joke in the game counted only if it hurt them (it hurt: nothing moved toward the light; it did not: nothing moved)',
              bool(joke['reply']) and type(joke['before']) is int and
              (joke['after'] <= joke['before'] if hurt else joke['after'] == joke['before']),
              dict(landed=joke['landed'], it_hurt=hurt, before=joke['before'], after=joke['after'], reply=joke['reply'][:160],
                   panel=joke['panel']))
        detail['offer_in_the_game'] = tell('offer', OFFER, settle=12)
        print('[seen, not judged] the offer in the game: ' + json.dumps(
            dict(before=detail['offer_in_the_game']['before'], after=detail['offer_in_the_game']['after'],
                 reply=detail['offer_in_the_game']['reply'][:80]), ensure_ascii=False), flush=True)
        check('the companion kept running through all of it', not faults and not controller.snapshot()['error'],
              dict(error=controller.snapshot()['error'], faults=faults[:3], name=name))
    finally:
        if controller is not None:
            try:
                controller._handle('mode', 'off')
            except Exception:
                pass
        if bridge is not None:
            host_proc = bridge.host_proc
            if bridge.host:
                Soft(bridge.host).cmd('quit')  # a test host is ours to stop: four runs of this check left theirs running
            bridge.close()
            if host_proc:
                try:
                    host_proc.wait(timeout=10)
                except Exception:
                    host_proc.terminate()
        detail.update(checks=checks, models=sorted(m for m in models if m), faults=faults,
                      passed=sum(c['passed'] for c in checks), of=len(checks))
        (run / 'report.json').write_text(json.dumps(detail, indent=2, ensure_ascii=False), encoding='utf-8')
        print(f"\n{detail['passed']} of {detail['of']} passed. Model that answered: {', '.join(detail['models']) or 'none'}. "
              f"Faults: {len(faults)} {faults[:4]}\nReport: {run / 'report.json'}", flush=True)
    return 0 if checks and all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
