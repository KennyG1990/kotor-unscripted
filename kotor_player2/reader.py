"""The reader: before the companion answers, a short call says what the player is doing with the line.

Nothing here matches words or phrases to guess a meaning. The model is asked for its own reading of
the line; code only checks the shape of the answer and turns it into a plan for the memory search.
Design source: the owner's AiLive INTENT-1 ("the listener reads what you are attempting").

ACTIVE MODULE: `HOT_GATE_FIELDS`, `READING_SCHEMA`, `post_turn_schema`, and helpers are used by `player2.py`
(`read_line`, `read_and_answer`, `post_turn`) as well as `tools/reader_test_bed.py`.
"""
from .profile import ASKS, LANDED, TRUST_WORDS, clean_inner
from .recall import first_half_hour, hours_ago_window

HOT_GATE_FIELDS = ('needs_memory', 'claim', 'vague')

# In the order the reader is given them. A plain order comes after a threat and an offer: seen on the free model,
# any line with an order in it was read as direct, so "do it or I leave you here" held no score and a medpac
# given with "sit down" was not weighed as a kindness.
ATTEMPTS = ('ask', 'tell', 'pressure', 'offer', 'persuade', 'direct', 'social', 'unclear')
# When the thing the line is about took place, if the line says. The names are the instruction.
HAPPENED = ('not_said', 'start_of_journey', 'hours_ago')

READING_SCHEMA = dict(type='object', additionalProperties=False,
    required=['reading', 'attempt', 'threat', 'claim', 'in_play', 'ask', 'wants', 'clear', 'readings', 'needs_memory', 'search', 'people',
              'places', 'happened', 'hours_ago'],
    properties=dict(
        reading=dict(type='string', maxLength=300),
        attempt=dict(type='string', enum=list(ATTEMPTS)),
        threat=dict(type='boolean'),
        claim=dict(type='boolean'),
        in_play=dict(type='boolean'),
        ask=dict(type='string', enum=list(ASKS)),
        wants=dict(type='string', maxLength=160),
        clear=dict(type='string', enum=['clear', 'vague']),
        readings=dict(type='array', maxItems=2, items=dict(type='string', maxLength=160)),
        needs_memory=dict(type='boolean'),
        search=dict(type='array', maxItems=3, items=dict(type='string', maxLength=160)),
        people=dict(type='array', maxItems=4, items=dict(type='string', maxLength=60)),
        places=dict(type='array', maxItems=4, items=dict(type='string', maxLength=60)),
        happened=dict(type='string', enum=list(HAPPENED)),
        hours_ago=dict(type=['number', 'null'])))


def reading_messages(name, line, *, recent=(), place='', hours=0, places=()):
    """The request: who is reading for whom, what there is to say, and the situation the line was said in.

    recent: [(speaker, text)] oldest first, speaker 'Partner' or the companion's name.
    places: the worlds the record says they have been to, so a place that is only described can be named.
    """
    rules = (
        f'{name} travels with a partner. The partner is the player and has no name here. The partner has just said a '
        f'line to {name}. Before {name} answers, you read the line: you say what the partner is doing with it. You do '
        f'not answer it or decide what {name} should do.\n\n' + reading_fields(name))
    turns = '\n'.join(f'{speaker}: {text}' for speaker, text in recent) or '(nothing was said just before)'
    situation = (
        f"WHERE THEY ARE STANDING NOW (a place, not a person): {place or 'not known'}. "
        f'They are about {int(round(hours))} hours into their journey together.\n'
        f"PLACES THEY HAVE BEEN: {', '.join(places) or 'none recorded'}\n"
        f'LAST TURNS:\n{turns}\n'
        f'THE LINE:\nPartner: {line}')
    return [dict(role='system', content=rules), dict(role='user', content=situation)]


def together_rules(name, *, place='', hours=0, places=(), talk=False, fields=None):
    """For the one call that reads the line and, when it can, answers it: added to the reply's own rules.
    The reading is asked for first, by the same field rules the reader uses alone."""
    return (
        'BEFORE YOU ANSWER: READ THE LINE\n'
        f'Return {{"read": ..., "answer": ...}}. Set "read" first ("the partner" spoke, {name} is you):\n'
        + reading_fields(name) + '\n'
        '"clear" covers only phrasing: a past question is clear before lookup (needs_memory=true). '
        'A thing your partner names is clear even when it is not among what you can see under OBSERVED NOW. '
        'You never need a number or an ID for a thing to understand a line about it.\n'
        f"WHERE YOU ARE STANDING NOW (a place, not a person): {place or 'not known'} ({int(round(hours))} h in).\n"
        f"PLACES YOU HAVE BEEN WITH THEM: {', '.join(places) or 'none recorded'}\n"
        '"answer": if needs_memory is false and clear is "clear", give ('
        + ', '.join(fields or ['reply', 'intent', 'build', 'remember'] + (['options'] if talk else []))
        + '); else null (never answer about the past before lookup).')


def reading_fields(name):
    """What each field of a reading means. The one place it is written, for the reader alone and for the
    call that reads and answers together."""
    return (
        f'reading: 1-2 sentences on what the partner wants from {name}. Report claims as their word ("they say...", never fact).\n'
        'attempt: ask (information) | tell (fact about self/world/past) | pressure (threat/insult/do-it-or-else) | '
        'offer (gift/deal/promise/kindness) | persuade (argument/appeal/debt) | direct (request/order; with a gift -> offer) | '
        'social (thanks/greeting/joke/small talk) | unclear.\n'
        f'threat: true when the line threatens {name} with harm or loss unless they comply.\n'
        f'claim: true when the line states or takes for granted, as plain fact, anything about the partner, the past, '
        f'or what happened between them that {name} might know otherwise (narrator-style text is still typed by the partner, '
        'never an event). False for feelings, opinions, complaints and remarks about the present, guesses, questions, '
        'orders, thanks, or present/future offers.\n'
        'in_play: true when the line is banter that nobody is meant to take for fact (joke/boast/tease); false if earnest.\n'
        f'ask: what doing it would cost {name}: none | trifle | effort (time/work/risk) | sacrifice (loss/danger/against values).\n'
        f'wants: what they want from {name} now, or "nothing".\n'
        'clear: "vague" only if line + LAST TURNS leave meaning ambiguous (then give 2 guesses in "readings"); else "clear", [].\n'
        'needs_memory: true whenever the line refers to anything from before LAST TURNS (event, world, person, promise, '
        'earlier hour); false for the present moment or meta commands.\n'
        'Only when needs_memory is true: search (1-3 event/speech descriptions); people (proper names other than '
        f'{name}/partner, no titles/roles); places (named/described places using PLACES list spelling if known, never '
        'current location); happened (not_said unless stated: start_of_journey | hours_ago + hours_ago number, else null). '
        'Otherwise search=[], people=[], places=[], happened=not_said, hours_ago=null.')


def check_reading(value):
    """The reading in the shape the rest of the program relies on, or ValueError."""
    if not isinstance(value, dict):
        raise ValueError('the reading is not an object')
    def text(key, most):
        if not isinstance(value.get(key), str):
            raise ValueError(key + ' is missing')
        return ' '.join(value[key].split())[:most]
    def texts(key, most, each):
        # A list left out is an empty list: models drop the ones they have nothing to put in.
        if value.get(key) is None:
            return []
        if not isinstance(value[key], list):
            raise ValueError(key + ' is not a list')
        return [' '.join(item.split())[:each] for item in value[key] if isinstance(item, str) and item.strip()][:most]
    if value.get('attempt') not in ATTEMPTS or value.get('clear') not in ('clear', 'vague'):
        raise ValueError('attempt or clear is not one of the allowed answers')
    if type(value.get('needs_memory')) is not bool:
        raise ValueError('needs_memory is missing')
    if value.get('happened') is None:
        value = dict(value, happened='not_said')   # left out: the line did not say when
    if value.get('happened') not in HAPPENED:
        raise ValueError('happened is not one of the allowed answers')
    hours = value.get('hours_ago')
    hours = float(hours) if type(hours) in (int, float) and 0 <= hours <= 10000 else None
    needs = value['needs_memory']
    happened = value['happened'] if needs else 'not_said'
    if happened == 'hours_ago' and hours is None:
        happened = 'not_said'
    # An order with a threat behind it is pressure. Asked as one choice among eight, the free model answering in the
    # same call called "open it or I leave you here" a plain order, though its own reading named the threat (hidden
    # games, 2026-11-14); asked as a yes or no of its own, it does not miss it. Left out: no threat.
    threat = value.get('threat') is True
    return dict(reading=text('reading', 300), attempt='pressure' if threat and value['attempt'] == 'direct' else value['attempt'],
                threat=threat,
                # left out or unreadable: not taken as a claim. And what is said in play is not a claim at all (the
                # owner's go-ahead, 2026-11-13: tall tales and jokes are not lies), whatever it states.
                claim=value.get('claim') is True and value.get('in_play') is not True,
                in_play=value.get('in_play') is True,
                ask=value.get('ask') if value.get('ask') in ASKS else 'none',   # left out or unreadable: nothing asked
                wants=text('wants', 160), clear=value['clear'],
                readings=texts('readings', 2, 160), needs_memory=needs,
                search=texts('search', 3, 160) if needs else [],
                people=texts('people', 4, 60),  # kept even when no memory is needed: a name may be a stranger's
                places=texts('places', 4, 60) if needs else [],
                happened=happened, hours_ago=hours if happened == 'hours_ago' else None)


def _plain(name):
    return ' '.join(name.lower().replace('"', ' ').split()).removeprefix('the ')


def same_place(said, known):
    """Whether a place as the reading gave it is a place the record knows by this name."""
    a, b = _plain(said), _plain(known)
    return bool(a) and (a == b or a in b or b in a)


def name_words(names):
    """The words of the names given, for the exact-word leg of the search."""
    words = []
    for name in names:
        for word in _plain(name).replace('-', ' ').split():
            word = word.strip("'.,;:!?")
            if len(word) >= 3 and word not in words:
                words.append(word)
    return words


def telling_words(record, texts, share=0.01):
    """The words of these texts that are rare in the record: four letters or more, found in at least one entry
    and in no more than about one in a hundred. Counted from the record itself, so no list of words to ignore is
    kept anywhere. A small record cannot yet tell a common word from a telling one, so early in a journey this
    lets some ordinary words through."""
    most = max(3, int(record.count() * share))
    words = []
    for text in texts:
        for raw in text.lower().replace('-', ' ').split():
            word = raw.strip("'\".,;:!?()[]\u2026\u00bf\u00a1")
            if len(word) >= 4 and word not in words and 0 < record.entries_with_word(word) <= most:
                words.append(word)
    return words[:16]


def plan_from_reading(record, reading, line, now):
    """What a search is about, taken from the reader's reading of the line. The plan is what recall.search() takes.

    Places are checked against the record itself: a world the journey went to narrows the search to it; a place
    the record has never heard of means the companion has nothing to say about it; a place that was only spoken
    of becomes a name to look for. Names and the rare words of the reading and the line are looked for exactly;
    the reading's own descriptions and the line are looked for by meaning. No list of names or words is kept in code.
    """
    # A person named in the line whom the record has never heard of: nothing was ever seen of them or said of them.
    strangers = [person for person in reading['people']
                 if name_words([person]) and not record.search_words(name_words([person]), limit=1)]
    # A line that states a fact about the partner or about what happened is looked up even when it does not point
    # at the past itself ("I have no family"): what was seen or said of it before is what it is believed or not
    # believed against. A remark about the present ("this place stinks") is not such a line and is not looked up.
    if not reading['needs_memory'] and not reading.get('claim'):
        return dict(skip=True, unknown=[], strangers=strangers, queries=[], terms=[])
    visited = record.planets_visited()
    worlds, spoken_of, unknown = [], [], []
    for place in reading['places']:
        world = next((v for v in visited if same_place(place, v)), None)
        if world:
            if world not in worlds:
                worlds.append(world)
        elif name_words([place]) and record.search_words(name_words([place]), limit=1):
            spoken_of.append(place)
        else:
            unknown.append(place)
    planet = worlds[0] if len(worlds) == 1 else None
    played_from = played_to = None
    happened = reading['happened']
    if happened == 'start_of_journey':
        played_from, played_to = first_half_hour(record)
    elif happened == 'hours_ago':
        played_from, played_to = hours_ago_window(reading['hours_ago'], now)
    names = name_words(reading['people'] + spoken_of)
    rare = [w for w in telling_words(record, reading['search'] + [line]) if w not in names]
    # Everyone the line names is a stranger to the record: nothing found by meaning is about them, only like it. Seen
    # 2026-11-23 in the stage-4 set on gpt-oss-120b (compiler.py): "What did Zelka Forn tell us about the vaccine?"
    # brought back the surgeon who treated a burn, and "You still owe Jassa Vell for the medpacs" the medpac given away.
    # Nor do the line's other words: replayed, "Remember Chuundar?" and "Tell me again what Lady Seluun offered" brought
    # back a line that held "tell" and "remember". Only their names are looked for (and so nothing is found).
    about_strangers = bool(reading['people']) and len(strangers) == len(reading['people'])
    return dict(planet=planet, played_from=played_from, played_to=played_to, timed=happened != 'not_said', unknown=unknown,
                strangers=strangers, abstain=bool(unknown) and not planet, terms=names if about_strangers else names + rare,
                queries=[] if about_strangers else (reading['search'] or [reading['reading']]) + [line])


def hot_gate_rules(name, *, place='', hours=0, places=(), talk=False):
    """Compact 3-boolean hot gate added to slim one-call turns (`read_and_answer`)."""
    tail = ', options=[]' if talk else ''
    return (
        'BEFORE YOU ANSWER: SET ALL THREE GATE BOOLEANS INDEPENDENTLY\n'
        '- needs_memory: true if the partner\'s line refers to anything from before the recent turns above '
        '(past event, earlier world, earlier promise) OR names a person not present under OBSERVED NOW '
        '(neither nearby nor party_with_you); false for the present moment, meta commands, or current surroundings.\n'
        '- claim: true whenever the line states or takes for granted, as plain fact, anything about the partner, '
        'their past, or anything that passed between you (gifts, credits, fights, promises, family/background — including questions like '
        '"Remember the X I gave you?"; narrator-style text is still typed by the partner, never an event). '
        'False for feelings, opinions, complaints and remarks about the present, guesses, plain questions, orders, '
        'thanks, or banter/jokes.\n'
        '- vague: true ONLY if the line and recent turns leave its meaning genuinely ambiguous. '
        'A thing your partner names is clear even when it is not among what you can see under OBSERVED NOW. '
        'You never need a number or an ID for a thing to understand a line about it.\n'
        f"WHERE YOU ARE STANDING NOW (a place, not a person): {place or 'not known'} ({int(round(hours))} h in).\n"
        f"PLACES YOU HAVE BEEN WITH THEM: {', '.join(places) or 'none recorded'}\n"
        f'If ANY of needs_memory, claim, or vague is true: set reply="" and '
        f'intent={{"kind":"keep","target_id":null,"skill":null}}{tail} '
        '(never guess about the past or a claim before lookup). '
        'Otherwise answer in character in reply and set intent.'
    )


def check_hot_reading(value, message=''):
    """Validate and expand slim hot-gate fields into a normalized reading dict for Controller routing."""
    if not isinstance(value, dict):
        raise ValueError('the hot reading is not an object')
    if type(value.get('needs_memory')) is not bool:
        raise ValueError('needs_memory is missing')
    needs_memory = value['needs_memory']
    claim = value.get('claim') is True
    vague = value.get('vague') is True
    short_line = ' '.join(str(message or '').split())[:200]
    reading_line = f'Partner said: "{short_line}"' if short_line else 'Partner spoke.'
    attempt = 'tell' if claim else ('unclear' if vague else 'ask')
    return dict(
        reading=reading_line,
        attempt=attempt,
        threat=False,
        claim=claim,
        in_play=False,
        ask='none',
        wants='',
        clear='vague' if vague else 'clear',
        readings=[],
        needs_memory=needs_memory,
        search=[],
        people=[],
        places=[],
        happened='not_said',
        hours_ago=None,
        _slim=True,
    )


def post_turn_schema(thoughts=False):
    """Compact background schema for classifying attempt/ask/bond reaction after a slim turn."""
    req = ['attempt', 'threat', 'in_play', 'ask']
    props = dict(
        attempt=dict(type='string', enum=list(ATTEMPTS)),
        threat=dict(type='boolean'),
        in_play=dict(type='boolean'),
        ask=dict(type='string', enum=list(ASKS)),
    )
    if thoughts:
        req.append('thought')
        props['thought'] = dict(type='string', maxLength=240)
    req.extend(('landed', 'depth', 'trust'))
    props['landed'] = dict(type='string', enum=list(LANDED))
    props['depth'] = dict(type='integer')
    props['trust'] = dict(type='string', enum=list(TRUST_WORDS))
    return dict(type='object', additionalProperties=False, required=req, properties=props)


def post_turn_messages(profile, message, reply, *, recent=()):
    """Prompt messages for async post-turn classification without dumping full rules/sheet/world."""
    from .persona import HOW_DEEP, HOW_FAR_TRUSTED, HOW_IT_SAT, bond_seen, nature_lines

    name = str((profile or {}).get('name') or 'Companion').strip() or 'Companion'
    sheet = (profile or {}).get('sheet') if isinstance((profile or {}).get('sheet'), dict) else {}
    summary = ' '.join(str(((sheet.get('history') or {}).get('summary') or '')).split())[:240]
    nature = nature_lines(profile or {})
    bond = bond_seen((profile or {}).get('bond'))
    standing = f"Trust: {bond['trust']}; Regard: {bond['regard']}." if bond else ''
    thought_rule = '"thought": 1-2 short sentences in your voice (need not match speech).\n' if (profile or {}).get('thoughts') else ''
    who_bits = [f'{name} is a traveller speaking with their partner.']
    if summary:
        who_bits.append('Summary: ' + summary)
    if nature:
        who_bits.append(nature)
    if standing:
        who_bits.append('Bond standing: ' + standing)
    rules = (
        '\n'.join(who_bits) + '\n\n'
        f'Classify what the partner just attempted and how their line landed on {name} after {name} answered it.\n'
        'attempt: ask | tell | pressure (threat/insult/do-it-or-else) | offer (gift/deal/promise/kindness) | '
        'persuade (argument/appeal/debt) | direct (request/order; with a gift -> offer) | '
        'social (thanks/greeting/joke/small talk) | unclear.\n'
        f'threat: true when the line threatens {name} with harm or loss unless they comply.\n'
        'in_play: true when banter/joke not meant as fact; false if earnest.\n'
        f'ask: what doing what they asked would cost {name}: none | trifle | effort | sacrifice.\n'
        + thought_rule
        + f'"landed": {HOW_IT_SAT}.\n{HOW_DEEP}.\n{HOW_FAR_TRUSTED}.'
    )
    prior = [
        f"{'Partner' if t.get('role') == 'user' else name}: {' '.join(str(t.get('content') or '').split())[:200]}"
        for t in (recent or ())[-2:]
        if isinstance(t, dict) and not str(t.get('content') or '').startswith('[')
    ]
    user_lines = []
    if prior:
        user_lines.append('LAST TURNS:\n' + '\n'.join(prior))
    user_lines.append(f'Partner: {message}\n{name}: {reply}')
    return [dict(role='system', content=rules), dict(role='user', content='\n\n'.join(user_lines))]


def check_post_turn(value):
    """Validate and normalize async post-turn classification into {attempt, threat, in_play, ask, inner}."""
    if not isinstance(value, dict) or value.get('attempt') not in ATTEMPTS:
        raise ValueError('attempt is missing or invalid')
    threat = value.get('threat') is True
    attempt = 'pressure' if threat and value['attempt'] == 'direct' else value['attempt']
    in_play = value.get('in_play') is True
    ask = value.get('ask') if value.get('ask') in ASKS else 'none'
    inner = clean_inner(dict(
        thought=value.get('thought'),
        landed=value.get('landed'),
        depth=value.get('depth'),
        trust=value.get('trust'),
    ))
    return dict(attempt=attempt, threat=threat, in_play=in_play, ask=ask, inner=inner)
