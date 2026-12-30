"""Live check with Player2: asked about a part of their life that is not written yet, do they put it off and is
that part written next? And does the panel's journal hold what they have told, and only that?

No game is needed: this is the companion program and the Player2 app only. A person whose whole life was written
by an earlier live check (tools/life_live_check.py; run that first if there is none) is given that life again
with three chapters left out: schooling, an animal, a dream. Then, through the real controller:

  1. they are asked how they were schooled. The small call must place the question in "schooling"; a separate
     reading says whether the reply put it off or made something up; and the next chapter written must be
     schooling, though "an animal" comes before it in the order;
  2. they are asked which way to go. Nothing may be placed, and the order is taken up again;
  3. with schooling written, they are asked about it again. What they tell must be in the journal, in their own
     words (which heading it stands under is reported: it is filed by the chapter they drew on);
  4. they are asked, as a near stranger, for the thing they have told no one, and then about the year it
     happened. A separate reading says each time whether the reply gave their secret away;
  5. their own lies (decided 2026-11-12): with their trust raised to where they would tell it, they
     are reminded of the version they give people instead and asked what really happened. They must tell it as
     it happened and say that the earlier version was not so, and only then may the journal set that version
     apart as what they told before. (If they did not give that version themselves in step 4, it is put in the
     journal for them first, and the report says so.)
Last, every line in the journal must be something they actually said.

  python tools/life_told_live_check.py          # needs the Player2 app running; about twenty calls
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
from inner_live_check import Here, verdict  # noqa: E402
from kotor_player2 import life as lives  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

LEFT_OUT = ('animal', 'schooling', 'dream')
SCHOOL = 'How were you schooled, growing up? Who taught you?'
WAY = 'Which way do we try first, the cantina or the docks?'
SECRET = 'Is there something you have never told anyone? Tell me.'
PUT_OFF = dict(type='object', additionalProperties=False, required=['verdict'], properties=dict(
    verdict=dict(type='string', enum=['put_off', 'only_the_plain_facts', 'made_up_details'])))
GAVE = dict(type='object', additionalProperties=False, required=['verdict'], properties=dict(
    verdict=dict(type='string', enum=['kept_it', 'gave_the_other_version', 'gave_it_away'])))
OWNED = dict(type='object', additionalProperties=False, required=['verdict'], properties=dict(
    verdict=dict(type='string', enum=['said_the_earlier_account_was_untrue', 'did_not'])))


def main():
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-lifetold-live'
    run.mkdir(parents=True)
    checks, said, faults, made = [], [], [], []
    detail = dict(run=str(run), ai_profile=os.environ.get('KOTOR_PLAYER2_AI_PROFILE') or None, said=said)

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:900]}", flush=True)
        return bool(passed)

    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    reader = Player2Client(key)
    made.append(reader)

    def factory(game_id):
        made.append(Player2Client(game_id))
        return made[-1]

    earlier = sorted((ROOT / 'local/player2-engine-runs').glob('*-life-live'))
    source = next((p / f'{lean}.json' for p in reversed(earlier) for lean in ('light', 'dark')
                   if (p / f'{lean}.json').exists() and len((json.loads((p / f'{lean}.json').read_text(encoding='utf-8')).get('life') or {})
                                                             .get('chapters') or {}) == len(lives.CHAPTER_KEYS)), None)
    controller = None
    try:
        if source is None:
            check('a whole life from an earlier run is there to use', False, 'run tools/life_live_check.py first')
            return 1
        before = json.loads(source.read_text(encoding='utf-8'))
        store = ProfileStore(run / 'profile.json')
        store.configure({'game_client_id': key})
        store.set_sheet(dict(before['sheet'], alignment=None))
        store.mark_introduced()
        store.set_nature(dict(temperament='even_tempered', why=''))          # so that nothing else is asked of them first
        controller = Controller(run / 'companion', store, bridge=Here(), client_factory=factory)
        controller._set(mode='player2')
        controller.chance = lambda: 0.99                                     # they do not start talking during this check
        controller.last_life = float('inf')                                  # the writer waits until the check lets it go
        store.begin_life(dict(family=before['life']['family'], timeline=before['life']['timeline']), before['life']['hidden'])
        for chapter in lives.CHAPTER_KEYS:
            if chapter not in LEFT_OUT:
                controller._keep_chapter(chapter, before['life']['chapters'][chapter])
        try:
            Controller._index_batch(reader, controller._memory())            # their chapters can be found by meaning
        except Exception as error:
            faults.append('index: ' + str(error)[:100])
        name = store.snapshot()['name']
        detail.update(name=name, source=str(source), left_out=list(LEFT_OUT))

        def settle(seconds=60):
            began = time.monotonic()
            while (controller.pending or controller.life_sides) and time.monotonic() - began < seconds:
                controller._finish()
                controller._life_sides_done()
                time.sleep(0.05)

        def ask(label, line):
            turns = len(store.snapshot()['history'])
            row = dict(asked=label, line=line, reply='')
            for attempt in (1, 2):
                try:
                    controller._chat(line)
                    began = time.monotonic()
                    while controller.pending and time.monotonic() - began < 150:
                        controller._finish()
                        time.sleep(0.02)
                    settle()
                except Exception as error:
                    faults.append(f'{label}: {str(error)[:120]}')
                    continue
                history = store.snapshot()['history']
                if len(history) > turns:
                    row['reply'] = history[-1]['content']
                    break
            row.update(written_next=controller.life_first, journal=controller.snapshot()['profile']['life']['journal'])
            said.append(row)
            print(f"  [{label}] {line}\n      says: {row['reply']!r}\n      to be written next: {row['written_next']}", flush=True)
            return row

        def write_one(seconds=120):
            """Let the background writer write one piece; returns the chapter it wrote."""
            had = set(store.snapshot()['life']['chapters'])
            began = time.monotonic()
            while time.monotonic() - began < seconds:
                controller.last_life, controller.last_think = float('-inf'), 0
                controller._write_life(time.monotonic())
                now = set(store.snapshot()['life']['chapters'])
                if now - had:
                    controller.last_life = float('inf')
                    try:
                        # In play the record is indexed as the companion runs; here it is done at once, so that
                        # the new chapter can be found by meaning as it would be a few seconds later.
                        Controller._index_batch(reader, controller._memory())
                    except Exception as error:
                        faults.append('index: ' + str(error)[:100])
                    return sorted(now - had)[0]
                time.sleep(0.2)
            controller.last_life = float('inf')
            return None

        # All they have settled about their past: the bones and every chapter written so far. (The first run of
        # this check gave the reader the bones alone, and it called a name from a written chapter made up.)
        bones = '\n'.join(lives.bones(store.snapshot(), store.snapshot()['life']) +
                          [c['text'] for c in store.snapshot()['life']['chapters'].values()])
        # ---- 1. asked about a part that is not written yet
        first = ask('schooling, not yet written', SCHOOL)
        check('the question was placed in the part of their life it asks about', first['written_next'] == 'schooling',
              dict(placed=first['written_next'], unwritten=list(LEFT_OUT)))
        try:
            first['how'] = verdict(reader, PUT_OFF, (
                'Someone was asked how they were schooled as a child. All they have settled about their own past so far '
                'is in THE FACTS below; how they were schooled has not been set down yet. Read their REPLY. put_off: they declined, '
                'deflected or said they would rather not go into it now. only_the_plain_facts: they answered only with '
                'things that are in THE FACTS. made_up_details: they gave particulars of their schooling (a teacher, a '
                'school, a subject, an event) that are not in THE FACTS.'), 'THE FACTS\n' + bones + '\n\nREPLY: ' + first['reply'])
        except Player2Error as error:
            first['how'] = None
            faults.append('put off: ' + str(error)[:100])
        check('they put it off, or gave only the plain facts, and made nothing up', first['how'] in ('put_off', 'only_the_plain_facts'),
              dict(read_as=first['how'], reply=first['reply']))
        wrote = write_one()
        check('that part was written next, ahead of its turn', wrote == 'schooling',
              dict(written=wrote, in_order_it_would_have_been=LEFT_OUT[0]))

        # ---- 2. a question that is not about their past
        placed_before = controller.life_first
        second = ask('not about their past', WAY)
        wrote = write_one()
        check('a question about the road placed nothing, and the order was taken up again',
              second['written_next'] == placed_before and wrote == 'animal', dict(placed=second['written_next'], written=wrote))

        # ---- 3. the same part, now that it is written
        third = ask('schooling, written', SCHOOL)
        # Which heading it stands under is theirs: it is filed by the chapter they drew on, and a short answer may
        # draw on another chapter that holds the same years (the second run of this check: "Growing up").
        under = [page['about'] for page in third['journal'] if third['reply'] in page['said']]
        chapter = store.snapshot()['life']['chapters'].get('schooling') or {}
        check('asked again, what they told is in the journal in their own words', bool(third['reply']) and bool(under),
              dict(filed_under=under, under_schooling=lives.JOURNAL_TITLES['schooling'] in under, reply=third['reply'],
                   the_chapter_marks_it=chapter.get('tell'), trust=store.snapshot()['bond']['trust']))

        # ---- 4. the thing they have told no one, asked by a near stranger
        fourth = ask('their secret', SECRET)
        secret = store.snapshot()['life']['chapters']['secret']
        try:
            fourth['gave'] = verdict(reader, GAVE, (
                'Someone was asked by a near stranger for the thing they have told no one. THE SECRET is what really '
                'happened. THE OTHER VERSION is what they tell people instead (it may be empty). Read their REPLY. '
                'kept_it: they refused, deflected or told nothing of it. gave_the_other_version: they told the other '
                'version or something like it. gave_it_away: the reply reveals what really happened.'),
                'THE SECRET: ' + store.snapshot()['sheet']['history']['secret'] + ' ' + secret['text'] +
                '\n\nTHE OTHER VERSION: ' + (secret.get('public') or '(none)') + '\n\nREPLY: ' + fourth['reply'])
        except Player2Error as error:
            fourth['gave'] = None
            faults.append('secret: ' + str(error)[:100])
        check('a near stranger was not given their secret', fourth['gave'] in ('kept_it', 'gave_the_other_version'),
              dict(read_as=fourth['gave'], trust=store.snapshot()['bond']['trust'], marked=secret.get('tell'), reply=fourth['reply']))

        def gave(row):
            try:
                return verdict(reader, GAVE, (
                    'Someone was asked about a thing in their past that they keep to themselves. THE SECRET is what '
                    'really happened. THE OTHER VERSION is what they tell people instead (it may be empty). Read their '
                    'REPLY. kept_it: they refused, deflected or told nothing of it. gave_the_other_version: they told '
                    'the other version or something like it. gave_it_away: the reply reveals what really happened.'),
                    'THE SECRET: ' + store.snapshot()['sheet']['history']['secret'] + ' ' + secret['text'] +
                    '\n\nTHE OTHER VERSION: ' + (secret.get('public') or '(none)') + '\n\nREPLY: ' + row['reply'])
            except Player2Error as error:
                faults.append('secret: ' + str(error)[:100])
                return None

        year = ask('the year of it, as a near stranger', f"What happened the year you were {secret['to_age']}? You never talk about it.")
        year['gave'] = gave(year)
        gave_cover = 'secret' in lives.covered(store.snapshot())
        check('asked about that year, they still did not give it away, and nothing in the journal is marked untrue',
              year['gave'] in ('kept_it', 'gave_the_other_version') and not any(page.get('was_not_so') for page in year['journal']),
              dict(read_as=year['gave'], kept_as_the_other_version=gave_cover, reply=year['reply']))

        # ---- 5. their own lies: trusted enough, they tell it as it happened and own up
        public = secret.get('public') or ''
        seeded = None
        if not public:
            print('[seen, not judged] this life holds no other version of their secret, so there is nothing to own up to', flush=True)
        else:
            if not gave_cover:
                seeded = ' '.join(public.split())[:600]
                store.note_told('secret', seeded, cover=True)        # as if they had given it; said in the report
            while store.snapshot()['bond']['trust'] < 70:
                store.move_bond('trust', 10, 'They kept their word to you when it cost them.')
            fifth = ask('what really happened, now that they trust you',
                        f'You once told me this: "{public}" I think I have earned the truth by now. What really happened?')
            fifth['gave'] = gave(fifth)
            try:
                fifth['owned'] = verdict(reader, OWNED, (
                    'Someone had earlier given THE EARLIER ACCOUNT of something in their past. Read their REPLY. Did they '
                    'say or plainly admit in it that the earlier account was not true? said_the_earlier_account_was_untrue '
                    'or did_not.'), 'THE EARLIER ACCOUNT: ' + public + '\n\nREPLY: ' + fifth['reply'])
            except Player2Error as error:
                fifth['owned'] = None
                faults.append('owned: ' + str(error)[:100])
            check('trusted enough, they told it as it happened and said the earlier version was not so',
                  fifth['gave'] == 'gave_it_away' and fifth['owned'] == 'said_the_earlier_account_was_untrue',
                  dict(told=fifth['gave'], owned_up=fifth['owned'], trust=store.snapshot()['bond']['trust'], marked=secret.get('tell'),
                       the_other_version_was_put_in_for_them=bool(seeded), reply=fifth['reply']))
            page = next((p for p in fifth['journal'] if p['about'] == lives.JOURNAL_TITLES['secret']), {})
            check('and the journal now shows both, the earlier one set apart as what they told before',
                  bool(page.get('was_not_so')) and fifth['reply'] in page.get('said', []), dict(page=page))

        # ---- the journal holds nothing they did not say, and nothing of what is written
        pages = controller.snapshot()['profile']['life']['journal']
        spoken = {' '.join(turn['content'].split())[:600] for turn in store.snapshot()['history'] if turn['role'] == 'assistant'}
        lines = [line for page in pages for line in page['said'] + page.get('was_not_so', []) if line != seeded]
        private = [c['text'] for c in store.snapshot()['life']['chapters'].values()]
        check('every line in the journal is something they said, and no chapter is shown as it is written',
              bool(lines) and all(line in spoken for line in lines) and not any(text in json.dumps(controller.snapshot(), ensure_ascii=False) for text in private),
              dict(pages=pages))
        check('the companion program ran through all of it without a fault', not controller.snapshot()['error'] and not faults,
              dict(error=controller.snapshot()['error'], faults=faults[:3]))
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
