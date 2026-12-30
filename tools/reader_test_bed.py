"""Reader test bed: the word rules against the model's reading, on the same lines, with the same search.

Stage A of the INTENT-1 method, for the companion. Nothing in play changes.

For every line in tests/reader_lines.py, asked against the invented journey in tests/journey.py:
  THE RULES    recall.plan_from_words: place from typed lists, time from phrase patterns, search words by stop list
  THE READER   one short Player2 call (reader.py) says what the partner is doing with the line; its reading plans the search
Both plans go to the same recall.search with the same real embeddings, so the planner is the only thing that differs.

Reported: what each brought back against what the line should recall, the reader's reading of the attempt and
of vague lines against the labels, every disagreement side by side, and what a reading costs.

  python tools/reader_test_bed.py            # needs the Player2 app running; about one call per line
  python tools/reader_test_bed.py --lines 8  # a quick look at the first few
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import statistics
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
import journey  # noqa: E402
import reader_lines  # noqa: E402
from kotor_player2.player2 import EMBED_MODEL, Player2Client, Player2Error  # noqa: E402
from kotor_player2.reader import plan_from_reading  # noqa: E402
from kotor_player2.recall import VectorIndex, plan_from_words, search, unit  # noqa: E402
from kotor_player2.record import Record  # noqa: E402


def verdict(answer, found, ids, plan=None):
    """right | missed | WRONG | noise | LEAK, for what a search brought back against what the line should recall.
    plan: the reader's plan, when there is one (a stranger must be named as one)."""
    got = [e['id'] for e in found['entries']]
    if 'lost' in ids and ids['lost'] in got:
        return 'LEAK'   # the memory from a save the player went back from
    landmarks = set(ids.values())
    if isinstance(answer, str) and answer.startswith('stranger:'):
        name = answer.split(':', 1)[1].lower()
        named = plan is None or any(name in str(s).lower() or str(s).lower() in name for s in plan.get('strangers') or [])
        return 'right' if not landmarks & set(got) and named else 'WRONG'
    if answer == 'no-landmark':
        return 'right' if not landmarks & set(got) else 'WRONG'
    if answer == 'quiet':
        return 'right' if not got else 'noise'
    if answer is None:
        return 'right' if not got and found['unknown'] else 'WRONG'
    if isinstance(answer, str):
        world = answer.split(':', 1)[1]
        return 'right' if got and all(e['planet'] == world for e in found['entries']) else 'WRONG'
    return 'right' if all(ids[key] in got for key in answer) else 'missed'


def kind_of(answer):
    if isinstance(answer, str) and answer.startswith('stranger:'):
        return 'a stranger'
    if answer == 'no-landmark':
        return 'a false premise'
    if answer == 'quiet':
        return 'nothing needed'
    if answer is None:
        return 'never been there'
    return 'a world' if isinstance(answer, str) else 'a memory'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--lines', type=int, default=0, help='only the first N lines')
    parser.add_argument('--set', choices=('main', 'holdout', 'stage4'), default='main',
                        help='main: the lines the prompt was worked on; holdout: lines it was never adjusted on')
    parser.add_argument('--profile', default=None,
                        help='name of a Player2 "AI config profile" to call through, to measure another model '
                             '(the player makes profiles in the Player2 app; the mod cannot choose a model itself)')
    parser.add_argument('--together', action='store_true',
                        help='take the reading from the one call that reads the line and answers it '
                             '(Player2Client.read_and_answer), to measure what reading inside the reply\'s own request costs')
    args = parser.parse_args()
    lines = dict(holdout=reader_lines.HOLDOUT, stage4=reader_lines.STAGE4).get(args.set, reader_lines.LINES)
    lines = lines[:args.lines] if args.lines else lines
    profile = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))
    client = Player2Client(profile['game_client_id'], ai_profile=args.profile)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    out = ROOT / 'local/player2-engine-runs' / (f'{stamp}-readerbed-{args.set}' + (f'-{args.profile}' if args.profile else '')
                                                + ('-together' if args.together else ''))
    if args.together:
        # The person who answers: the tests' own invented character, so the request is the size it is in play.
        sys.path.insert(0, str(ROOT / 'tests'))
        from test_character_sheet import sheet
        who = dict(name=reader_lines.NAME, personality='', sheet=sheet(reader_lines.NAME), memories=[], actual_build=None,
                   build=dict(class_name='scout', gender='female', skill_priority=[]))
    out.mkdir(parents=True)
    rows = []
    (ROOT / 'local/unit-tests').mkdir(parents=True, exist_ok=True)   # on the project's own drive, not the system's
    with tempfile.TemporaryDirectory(dir=ROOT / 'local/unit-tests', ignore_cleanup_errors=True) as temp:
        record = Record(Path(temp) / 'journey.record.sqlite')
        ids, now = journey.build(record, adversarial=args.set == 'stage4')
        while True:
            waiting = record.without_vectors(EMBED_MODEL, 100)
            if not waiting:
                break
            vectors = client.embed([w['text'] for w in waiting])
            record.store_vectors(EMBED_MODEL, len(vectors[0]), {w['id']: unit(v).tobytes() for w, v in zip(waiting, vectors)})
        index = VectorIndex()
        visited = record.planets_visited()
        last = record.select(limit=1)[0]
        place = f"{last['area']} on {last['planet']}"
        print(f'journey: {record.count()} entries over {now / 3600:.0f} hours, worlds: {", ".join(visited)}; now at {place}')
        print(f'{len(lines)} lines, all invented (see tests/reader_lines.py)\n')
        for number, item in enumerate(lines, 1):
            row = dict(number=number, line=item['line'], style=item['style'], expects=kind_of(item['answer']),
                       label=dict(attempt=item['attempt'], clear=item['clear']))
            # THE RULES
            plan = plan_from_words(record, item['line'], now)
            found = search(record, plan, now, embed=client.embed, model=EMBED_MODEL, index=index)
            row['rules'] = dict(verdict=verdict(item['answer'], found, ids), returned=len(found['entries']),
                                plan=dict(planet=plan['planet'], timed=plan['timed'], unknown=plan['unknown'], terms=plan['terms'][:8]))
            # THE READER
            began = time.perf_counter()
            try:
                if args.together:
                    turns = [dict(role='assistant' if speaker == reader_lines.NAME else 'user', content=text)
                             for speaker, text in item['recent']]
                    first = dict(recent=[], recalled=[], unknown=[], strangers=[], places=visited, unsearched=True)
                    reading, answer = client.read_and_answer(dict(who, history=turns), item['line'], dict(module=last['module']),
                                                             memory=first, place=place, hours=now / 3600, places=visited)
                    row['answered'] = answer is not None
                else:
                    reading = client.read_line(reader_lines.NAME, item['line'], recent=item['recent'], place=place,
                                               hours=now / 3600, places=visited)
                seconds = time.perf_counter() - began
                usage = getattr(client, 'last_usage', None) or {}
                plan = plan_from_reading(record, reading, item['line'], now)
                found = search(record, plan, now, embed=client.embed, model=EMBED_MODEL, index=index)
                row['reader'] = dict(verdict=verdict(item['answer'], found, ids, plan), returned=len(found['entries']), reading=reading,
                                     plan=dict(planet=plan.get('planet'), timed=plan.get('timed'), unknown=plan.get('unknown'),
                                               terms=plan.get('terms'), skip=bool(plan.get('skip'))),
                                     seconds=round(seconds, 2), tokens=usage.get('total_tokens'),
                                     model=getattr(client, 'last_model', None))
            except Player2Error as error:
                row['reader'] = dict(verdict='FAILED', returned=0, reading=None, error=str(error)[:200],
                                     seconds=round(time.perf_counter() - began, 2), tokens=None, model=None)
            rows.append(row)
            reading = row['reader'].get('reading') or {}
            print(f"{number:>2} rules {row['rules']['verdict']:<6} reader {row['reader']['verdict']:<6} "
                  f"[{reading.get('attempt', '-'):<8} {reading.get('clear', '-'):<5}] {item['line'][:70]}", flush=True)
        record.close()

    # ---- The count
    def tally(side):
        table = {}
        for row in rows:
            group = table.setdefault(row['expects'], dict(n=0, right=0))
            group['n'] += 1
            group['right'] += row[side]['verdict'] == 'right'
        return table
    rules, reader = tally('rules'), tally('reader')
    print('\nWHAT THE SEARCH BROUGHT BACK (right / lines)')
    print(f"  {'the line should recall':<24}{'n':>4}{'rules':>8}{'reader':>8}")
    for group in ('a memory', 'a world', 'never been there', 'nothing needed', 'a stranger', 'a false premise'):
        if group in rules:
            print(f"  {group:<24}{rules[group]['n']:>4}{rules[group]['right']:>8}{reader[group]['right']:>8}")
    total = dict(n=len(rows), rules=sum(g['right'] for g in rules.values()), reader=sum(g['right'] for g in reader.values()))
    print(f"  {'total':<24}{total['n']:>4}{total['rules']:>8}{total['reader']:>8}")
    tuned = [r for r in rows if r['style'].startswith('tuned on')]
    fresh = [r for r in rows if not r['style'].startswith('tuned on')]
    split = dict(tuned=dict(n=len(tuned), rules=sum(r['rules']['verdict'] == 'right' for r in tuned),
                            reader=sum(r['reader']['verdict'] == 'right' for r in tuned)),
                 fresh=dict(n=len(fresh), rules=sum(r['rules']['verdict'] == 'right' for r in fresh),
                            reader=sum(r['reader']['verdict'] == 'right' for r in fresh)))
    print(f"  of which the 14 the rules were tuned on: rules {split['tuned']['rules']}, reader {split['tuned']['reader']} of {split['tuned']['n']}; "
          f"the rest: rules {split['fresh']['rules']}, reader {split['fresh']['reader']} of {split['fresh']['n']}")
    noise = dict(rules=sum(r['rules']['returned'] for r in rows if r['expects'] == 'nothing needed'),
                 reader=sum(r['reader']['returned'] for r in rows if r['expects'] == 'nothing needed'))
    print(f"  memories pushed into lines that needed none: rules {noise['rules']}, reader {noise['reader']}")
    leaks = dict(rules=sum(r['rules']['verdict'] == 'LEAK' for r in rows), reader=sum(r['reader']['verdict'] == 'LEAK' for r in rows))
    print(f"  memories from an abandoned save brought back (must be 0): rules {leaks['rules']}, reader {leaks['reader']}")

    read = [r for r in rows if r['reader'].get('reading')]
    scored = [r for r in read if r['label']['attempt']]
    attempt_right = sum(r['reader']['reading']['attempt'] == r['label']['attempt'] for r in scored)
    vague = [r for r in read if r['label']['clear'] == 'vague']
    plain = [r for r in read if r['label']['clear'] == 'clear']
    vague_caught = sum(r['reader']['reading']['clear'] == 'vague' or r['reader']['reading']['attempt'] == 'unclear' for r in vague)
    false_vague = sum(r['reader']['reading']['clear'] == 'vague' for r in plain)
    print('\nTHE READING ITSELF (the rules have nothing to compare: they never read an attempt)')
    print(f'  attempt matches the label on {attempt_right} of {len(scored)} lines that have one')
    print(f'  lines with too little to go on, read as vague: {vague_caught} of {len(vague)}; clear lines wrongly called vague: {false_vague} of {len(plain)}')
    if args.together:
        nothing = [r for r in rows if r['expects'] == 'nothing needed']
        print(f"  answered in that same call: {sum(bool(r.get('answered')) for r in rows)} of {len(rows)} lines; "
              f"of the {len(nothing)} that need nothing from memory: {sum(bool(r.get('answered')) for r in nothing)}")
    seconds = [r['reader']['seconds'] for r in read]
    tokens = [r['reader']['tokens'] for r in read if r['reader']['tokens']]
    models = sorted({r['reader']['model'] for r in read if r['reader']['model']})
    cost = dict(median_seconds=round(statistics.median(seconds), 2) if seconds else None,
                slowest_seconds=max(seconds) if seconds else None,
                median_tokens=int(statistics.median(tokens)) if tokens else None, models=models,
                failed=sum(r['reader']['verdict'] == 'FAILED' for r in rows))
    print(f"  cost of a reading: median {cost['median_seconds']} s, slowest {cost['slowest_seconds']} s, median {cost['median_tokens']} tokens; "
          f"answered by {', '.join(models) or 'model not reported'}; failed calls: {cost['failed']}")

    print('\nWHERE THEY DISAGREE, OR BOTH MISS')
    for row in rows:
        a, b = row['rules']['verdict'], row['reader']['verdict']
        reading = row['reader'].get('reading') or {}
        wrong_attempt = row['label']['attempt'] and reading and reading['attempt'] != row['label']['attempt']
        if a == b == 'right' and not wrong_attempt:
            continue
        print(f"  {row['number']:>2} [{row['style']}] {row['line']}")
        print(f"       should recall {row['expects']}; rules {a} ({row['rules']['returned']} back; place {row['rules']['plan']['planet']}, "
              f"unknown {row['rules']['plan']['unknown']}); reader {b} ({row['reader']['returned']} back)")
        if reading:
            print(f"       reading: {reading['reading']}")
            print(f"       attempt {reading['attempt']} (label {row['label']['attempt']}), {reading['clear']}, needs memory {reading['needs_memory']}, "
                  f"places {reading['places']}, people {reading['people']}, happened {reading['happened']}, search {reading['search']}")

    result = dict(lines=len(rows), invented=True, search=dict(total=total, by_kind=dict(rules=rules, reader=reader), split=split, noise=noise),
                  reading=dict(attempt_right=attempt_right, attempt_scored=len(scored), vague_caught=vague_caught, vague=len(vague),
                               false_vague=false_vague, clear=len(plain)), cost=cost, rows=rows)
    (out / 'result.json').write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding='utf-8')
    print(f'\nRESULT search right: rules {total["rules"]} / reader {total["reader"]} of {total["n"]} -> {out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
