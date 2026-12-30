"""Recall: find what in the record bears on what is being said, and say honestly when nothing does.

One search over the companion's own record, two ways at once: by exact words (always) and by
meaning (when vectors are available). Place, time and people are worked out from the question
by code first. Design source: the AiLive retrieval work; translated for one companion.
"""
import array
import math
import re

from .record import PLANETS

STOP = frozenset('''a an the and or but if so of to in on at by for with from about into over after before again
is are was were be been being am do does did done have has had having will would shall should can could may might must
i you he she it we they me him her us them my your his its our their this that these those there here what which who whom
when where why how not no nor yes just very too also than then now ever never some any all each both few more most other
such only own same as up down out off back away tell told say said know knew think thought remember recall happened happen
did what's who's that's let's i'm i've you're we're they're don't didn't doesn't wasn't weren't won't can't ago hour hours
minute minutes time times thing things went go going got get one two three'''.split())

# Words that point at a world. A world the party has not been to is still recognised, so the
# companion can say it has no memory of it rather than guess.
WORLD_WORDS = {name.lower().removeprefix('the '): name for _, name in PLANETS}
WORLD_WORDS.update({'spire': 'the Endar Spire', 'hawk': 'the Ebon Hawk', 'forge': 'the Star Forge', 'yavin': 'Yavin Station'})
OTHER_WORLDS = ('alderaan', 'coruscant', 'corellia', 'telos', 'onderon', 'dxun', 'malachor', 'nar shaddaa', 'ord mantell',
                'naboo', 'hoth', 'endor', 'bespin', 'mandalore', 'ryloth', 'kessel', 'eriadu', 'serroco', 'deralia', 'rakata')
NUMBER_WORDS = dict(a=1, an=1, one=1, two=2, three=3, four=4, five=5, six=6, seven=7, eight=8, nine=9, ten=10,
                    twelve=12, fifteen=15, twenty=20, thirty=30, forty=40, fifty=50)
# Measured on the recall test set with real embeddings (text-embedding-3-small, 256 dimensions).
MEANING_FLOOR = 0.30    # below this a match is noise
MEANING_SPREAD = 0.06   # and a match must be this close to the best one
MEANING_RANGE = 0.25    # cosine above the floor that counts as a full match by meaning (uncapped: a line lost at three)
# A match scores from 0 to 1 by words (its share of the best word score) or by meaning, whichever is higher. Weights by
# kind, a bonus for being found both ways, separate bases and scales for the two legs and a lift for a place's notable
# things were taken out 2026-11-19 (night-run queue item 5): with each removed in turn, and all together, not one line
# of either test set came back differently (tools/recall_ablation.py). The floor and the spread cut stay: without the
# floor 18 lines that need no memory were given some when searched by their own words (1 when searched by the reader's
# reading); without the spread cut a search planned by the reading brought back 42% more (main set: 161 against 113).
NOTABLE = ('summary', 'fight', 'arrival', 'party', 'level', 'fell', 'opinion', 'noted', 'story')
WITNESSED = 4          # the game's own latest receipts, always shown: what was seen outweighs what was concluded
HOW_WORDS = dict(saw='you saw this', heard='you heard this', told='they told you this', said='you said this',
                 concluded='you concluded this', lived='you lived this')


def terms_of(text):
    """The words worth searching for."""
    return [w for w in re.findall(r"[A-Za-z][A-Za-z'-]{2,}", text.lower()) if w not in STOP]


def worlds_in(text):
    """(worlds named that the record can filter on, worlds named that are not part of this journey's map)."""
    lowered = text.lower()
    known = []
    for word, name in WORLD_WORDS.items():
        if re.search(r'\b' + re.escape(word) + r'\b', lowered) and name not in known:
            known.append(name)
    other = [w for w in OTHER_WORLDS if re.search(r'\b' + re.escape(w) + r'\b', lowered)]
    return known, other


def time_window(text, now):
    """(from, to) in played seconds when the words point at a time, else None."""
    lowered = text.lower()
    match = re.search(r'\b(\d+|' + '|'.join(NUMBER_WORDS) + r'|a couple of|a few|several)\s+(hours?|minutes?|mins?)\s+ago\b', lowered)
    if match:
        raw = match.group(1)
        amount = int(raw) if raw.isdigit() else {'a couple of': 2, 'a few': 3, 'several': 5}.get(raw, NUMBER_WORDS.get(raw, 1))
        seconds = amount * (3600 if match.group(2).startswith('hour') else 60)
        slack = max(600, int(seconds * 0.35))
        return max(0, now - seconds - slack), max(0, now - seconds + slack)
    if re.search(r'\b(first (met|meet)|(we|you and i|i and you) (first )?(met|meet)|how we met|the day we met|'
                 r'at the (very )?(start|beginning)|in the beginning)\b', lowered):
        return 0, None  # resolved against the first entry by the caller
    if re.search(r'\b(just now|a moment ago|moments ago|right now|just happened)\b', lowered):
        return max(0, now - 600), now
    return None


def when_words(entry_played, now):
    gap = max(0, now - entry_played)
    if gap < 300:
        return 'moments ago'
    if gap < 5400:
        return f'about {max(5, int(round(gap / 300.0)) * 5)} minutes ago'
    hours = gap / 3600.0
    return f'about {int(round(hours))} hours of travel ago' if hours >= 1.5 else 'about an hour ago'


def label(entry, now):
    if entry['kind'] == 'life':
        # A chapter of their own life: not something from the journey, and marked with whom they would tell it to.
        return '[YOUR OWN LIFE, ' + str((entry.get('source') or {}).get('tell') or 'freely') + '] ' + entry['text']
    place = ', '.join(x for x in (entry['planet'], entry['area']) if x)
    parts = [when_words(entry['played'], now)]
    if place:
        parts.append(place)
    parts.append(HOW_WORDS.get(entry['how'], entry['how']))
    return '[' + ' · '.join(parts) + '] ' + entry['text']


class VectorIndex:
    """The record's vectors in memory, reloaded when the record has grown."""
    def __init__(self):
        self.key = None
        self.ids = []
        self.rows = []

    def load(self, record, model):
        ids, blobs = record.vectors(model)
        key = (model, record.branch, len(ids), ids[-1] if ids else 0)
        if key != self.key:
            self.ids = ids
            self.rows = [array.array('f', blob) for blob in blobs]
            self.key = key
        return self

    def nearest(self, query, most=40, floor=0.2):
        """[(entry id, cosine)] best first. Vectors are stored unit length, so the dot product is the cosine."""
        if not self.rows:
            return []
        try:
            import numpy
            matrix = numpy.frombuffer(b''.join(row.tobytes() for row in self.rows), dtype='<f4').reshape(len(self.rows), -1)
            scores = matrix @ numpy.frombuffer(query.tobytes(), dtype='<f4')
            order = numpy.argsort(-scores)[:most]
            return [(self.ids[i], float(scores[i])) for i in order if scores[i] >= floor]
        except ImportError:
            scored = [(self.ids[i], sum(a * b for a, b in zip(row, query))) for i, row in enumerate(self.rows)]
            scored.sort(key=lambda pair: -pair[1])
            return [(i, s) for i, s in scored[:most] if s >= floor]


def unit(values):
    """A vector as unit-length little-endian float32."""
    vector = array.array('f', values)
    norm = math.sqrt(sum(v * v for v in vector)) or 1.0
    return array.array('f', (v / norm for v in vector))


def first_half_hour(record):
    """(from, to) in played seconds for the start of the journey."""
    first = record.select(newest_first=False, limit=1)
    start = first[0]['played'] if first else 0
    return start, start + 1800


def hours_ago_window(hours, now):
    """(from, to) in played seconds around a time given as roughly so many hours ago."""
    seconds = max(0.0, float(hours)) * 3600
    slack = max(600, int(seconds * 0.35))
    return max(0, int(now - seconds - slack)), max(0, int(now - seconds + slack))


def plan_from_words(record, query, now):
    """What a search is about, worked out from the question by word lists and phrase patterns.

    This is the planner recall() has used since it was written. The plan is what search() takes:
    planet, played_from, played_to, timed, unknown, abstain, terms (for the exact-word leg) and
    queries (texts for the meaning leg).
    """
    known_worlds, other_worlds = worlds_in(query)
    window = time_window(query, now)
    planet = known_worlds[0] if len(known_worlds) == 1 else None
    played_from = played_to = None
    if window:
        played_from, played_to = window
        if played_to is None:  # "when we first met": the first half hour of the record
            played_from, played_to = first_half_hour(record)
    visited = record.planets_visited()
    # A world is unknown to the companion only if the journey never went there AND nobody ever spoke of it.
    def never_mentioned(name):
        word = max(name.lower().removeprefix('the ').split(), key=len)
        return not record.search_words([word], limit=1)
    unknown = [name for name in known_worlds if name not in visited and never_mentioned(name)]
    unknown += [w.title() for w in other_worlds if never_mentioned(w)]
    # About somewhere this journey never went: nothing else is offered in its place.
    abstain = bool((planet and planet not in visited) or (unknown and not planet))
    world_words = set(WORLD_WORDS) | {w for name in WORLD_WORDS.values() for w in name.lower().split()}
    terms = [t for t in terms_of(query) if t not in world_words]
    return dict(planet=planet, played_from=played_from, played_to=played_to, timed=bool(window), unknown=unknown,
                abstain=abstain, terms=terms, queries=[query])


def recall(record, query, now, *, limit=6, embed=None, model=None, index=None):
    """What in the record bears on the query, planned from its words (plan_from_words).

    embed: a function taking a list of texts and returning a list of float lists, or None for words only.
    Returns dict(entries=[...oldest first], unknown=[names the record holds nothing about], scope=str).
    """
    return search(record, plan_from_words(record, query, now), now, limit=limit, embed=embed, model=model, index=index)


def search(record, plan, now, *, limit=6, embed=None, model=None, index=None):
    """Carry out a plan: exact words and meaning together, within the plan's place and time.

    The plan says what the search is about; this function does not look at the question itself.
    A plan with skip=True (nothing from the past is needed) or abstain=True returns no entries.
    """
    unknown = list(plan.get('unknown') or [])
    if plan.get('skip'):
        return dict(entries=[], unknown=[], scope='')
    if plan.get('abstain'):
        return dict(entries=[], unknown=unknown, scope='a place this journey has not been')
    planet, played_from, played_to = plan.get('planet'), plan.get('played_from'), plan.get('played_to')
    window = bool(plan.get('timed'))
    terms = list(plan.get('terms') or [])
    queries = [q for q in (plan.get('queries') or []) if q and q.strip()]
    scores = {}
    entries = {}

    def add(entry, score):
        entries[entry['id']] = entry
        scores[entry['id']] = max(scores.get(entry['id'], 0.0), score)

    for entry, score in record.search_words(terms, limit=40, planet=planet, played_from=played_from, played_to=played_to):
        add(entry, score)

    if embed and model and queries:
        index = (index or VectorIndex()).load(record, model)
        if index.rows:
            # Each text is searched by meaning; an entry keeps its closest match.
            closest = {}
            for values in embed(queries):
                for entry_id, cosine in index.nearest(unit(values), floor=MEANING_FLOOR):
                    closest[entry_id] = max(closest.get(entry_id, 0.0), cosine)
            near = sorted(closest.items(), key=lambda pair: -pair[1])
            best_cosine = near[0][1] if near else 0.0
            near = [(i, c) for i, c in near if c >= best_cosine - MEANING_SPREAD]
            found = {e['id']: e for e in record.select(ids=[i for i, _ in near], limit=len(near) or 1)}
            for entry_id, cosine in near:
                entry = found.get(entry_id)
                if not entry or (planet and entry['planet'] != planet):
                    continue
                if played_from is not None and entry['played'] < played_from:
                    continue
                if played_to is not None and entry['played'] > played_to:
                    continue
                add(entry, min(1.0, max(0.0, (cosine - MEANING_FLOOR) / MEANING_RANGE)))

    scope = ''
    if planet or window:
        # "What did we do there / then": the notable things in that place or time, spread across it.
        scope = planet or 'that time'
        notable = record.select(kinds=NOTABLE, planet=planet, played_from=played_from, played_to=played_to,
                                newest_first=False, limit=400)
        summaries = [e for e in notable if e['kind'] == 'summary']
        others = [e for e in notable if e['kind'] != 'summary']
        room = max(0, limit - len(summaries[:2]) - min(len(scores), limit // 2))
        step = max(1, len(others) // room) if room else 0
        picked = summaries[:2] + (others[::step][:room] if step else [])
        for entry in picked:
            if entry['id'] not in scores:
                add(entry, 0.0)    # after every match

    # Best first, and the same words only once (the latest time they were said or seen).
    best, seen_texts = [], set()
    for entry_id in sorted(scores, key=lambda i: (-scores[i], -entries[i]['played'])):
        if entries[entry_id]['text'] in seen_texts:
            continue
        seen_texts.add(entries[entry_id]['text'])
        best.append(entry_id)
        if len(best) == limit:
            break
    chosen = sorted((entries[i] for i in best), key=lambda e: (e['played'], e['id']))
    return dict(entries=chosen, unknown=unknown, scope=scope)


def remember_for(record, message, now, *, mode='keyword', embed=None, model=None, index=None,
                 recent_events=6, limit=6, budget=2400, plan=None):
    """The memory part of the context packet: what just happened, and what bears on this message.

    mode: 'off' gives only what just happened; 'keyword' adds recall by words; 'full' adds meaning.
    plan: what the search is about, when something else has worked that out (the reader's reading);
          without it the question's own words are used (plan_from_words).
    Sizes are capped, so the packet costs the same in hour sixty as in hour one.
    """
    events = record.select(kinds=('arrival', 'fight', 'fell', 'level', 'party', 'conversation', 'opinion'),
                           limit=recent_events)
    # What the game itself saw lately (who handed what to whom, jobs taken and ended): always in front of them, never
    # left to win a search against their own conclusions. AiLive measured it (MEMORY-PAGES-1): most wrong answers were
    # missing or stale facts about the present, not poor recall.
    witnessed = [e for e in record.select(kinds=('noted',), limit=WITNESSED * 6) if e['how'] == 'saw'][:WITNESSED]
    events = sorted(events + witnessed, key=lambda e: (e['played'], e['id']), reverse=True)
    recent = [label(e, now) for e in reversed(events)]
    result = dict(recent=recent, recalled=[], unknown=[], ids=[], places=record.planets_visited(),
                  count=record.count(), mode=mode, strangers=list((plan or {}).get('strangers') or []))
    if mode == 'off' or message.startswith('['):
        return result
    found = search(record, plan if plan is not None else plan_from_words(record, message, now), now, limit=limit,
                   embed=embed if mode == 'full' else None, model=model if mode == 'full' else None, index=index)
    shown = {e['id'] for e in events}
    used = 0
    for entry in found['entries']:
        if entry['id'] in shown:
            continue
        line = label(entry, now)
        if used + len(line) > budget:
            break
        used += len(line)
        result['recalled'].append(line)
        result['ids'].append(entry['id'])
    result['unknown'] = found['unknown']
    return result
