"""Their autobiography: a whole life, written a little at a time by the model and checked by code.

First the bones (family, each with an age, and a dated timeline that ends where the player met them), then one
short chapter per call: birth, parents, kin, home, an animal, schooling, friends, adolescence, a wrong and a
right, their trade, the war years, what they were taught about the Force, people still out there, body and
habits, money and the law, a dream, their secret placed in time, and the road here. The character sheet is
already written and wins every disagreement. Code refuses what cannot be true (a parent younger than a child,
an event after today, someone alive at 130) and the model is asked again.

Whether they are Force sensitive is rolled once and kept where neither the panel nor their own replies see it.
It only changes what the chapter-writing calls are privately told: in a sensitive life one kind of small,
unexplained moment comes back in three chapters, each put down to something ordinary; in any other life there
is one stroke of odd luck with a plain cause. Having such a story proves nothing.
"""
import random
import re

from .persona import ERA
from .profile import TOLD_KEPT

# Roughly how long ago, counted back from the day the Endar Spire was attacked. From the published chronology
# of this era; an ordinary person knows these as "about", not to the year. Checked against it on 2026-11-12,
# counting back from the year of the attack (3956 before the Battle of Yavin): Exar Kun's war ended 3996 (40),
# the Mandalorian raids began 3976 (20) and ended at Malachor V 3960 (4), Revan and Malak returned 3959 (3),
# Telos was bombed 3958 (2: it had been given as 3 and was put right), Revan was taken 3957 (1). The year the
# Republic and the two Jedi joined the war is given as 3964 or 3963 (8 or 7): "about eight" stands.
LORE = (
    ERA + '\n'
    'How long ago things were, as an ordinary person would know them:\n'
    '- About forty years ago: the war against the Sith of Exar Kun, which your grandparents\' generation fought.\n'
    '- About twenty years ago: Mandalorian clans began raiding and conquering worlds on the Outer Rim.\n'
    '- About eight years ago: the Republic went to war against the Mandalorians in earnest, and the Jedi Revan and '
    'Malak joined it against the wishes of the Jedi Council. Worlds such as Cathar, Serroco and Dxun are remembered for it.\n'
    '- About four years ago: the Mandalorians were broken at Malachor V and the war ended.\n'
    '- About three years ago: Revan and Malak came back as Sith with a fleet.\n'
    '- About two years ago: early in this war, the world of Telos was bombed from orbit until little lived on it.\n'
    '- About a year ago: Revan is said to have died. Malak rules the Sith and is winning.\n'
    'Worlds of this time: Coruscant (the Republic\'s capital, one great city), Corellia (shipyards), Alderaan (old '
    'houses, peace), Taris (a city world, rich above and poor below), Dantooine (farms; the Jedi have a school '
    'there), Telos (now a ruin), Onderon (a walled city in a jungle), Manaan (an ocean world that sells healing '
    'kolto and keeps out of the war), Tatooine (desert, mining, little law), Nar Shaddaa (a moon of smugglers), Ord '
    'Mantell (a rough depot world), Deralia (quiet farms). People travel between worlds by ship; it costs money.\n'
    'An ordinary person has never met a Jedi, has seen the famous only on a broadcast, and knows the Force as '
    'something Jedi are said to have.')

# key, title, what the chapter settles, and the ages it may cover: a function of their age now.
CHAPTERS = (
    ('born', 'Where and when you were born',
     'The world and the place, what kind of household it was, and what was going on in the galaxy that year.', lambda a: (0, 1)),
    ('parents', 'Your parents',
     'Each parent: what they did for a living, their temper, whether they live and how they died if not, and what you took from each.',
     lambda a: (0, a)),
    ('kin', 'Brothers, sisters and kin',
     'Your brothers and sisters if you had any, older or younger, and where each is now; and one other relative who mattered.',
     lambda a: (0, a)),
    ('home', 'Home and early childhood',
     'The house, ship or street you grew up in, your first memory, something you were afraid of, what the place smelled of.',
     lambda a: (0, 8)),
    ('animal', 'An animal',
     'A pet or a creature you looked after or that was always about, of a kind that lives on that world, and what became of it.',
     lambda a: (3, 16)),
    ('schooling', 'Schooling',
     'How you were taught (a tutor, a colony school, an academy, an apprenticeship, the street), one teacher who mattered, '
     'what you were good at and bad at.', lambda a: (5, 17)),
    ('friends', 'Friends and games',
     'Who you ran with as a child, what you played, and one friend you still think of.', lambda a: (5, 15)),
    ('adolescence', 'Adolescence',
     'First love, first betrayal, the first time away from home, and how things changed between you and your parents.',
     lambda a: (12, 19)),
    ('wrong_and_right', 'A thing you did wrong, and a thing you did right',
     'One act you are still ashamed of and one you are still proud of, both from before you were grown.', lambda a: (8, 19)),
    ('trade', 'Your trade',
     'How you came by your work, who taught you, the first job, and the first life you took or saved.', lambda a: (15, a)),
    ('war', 'The war years',
     'Where you were during the Mandalorian Wars and the war that followed, and what it cost you. What you lost happened here.',
     lambda a: (max(0, a - 20), a)),
    ('belief', 'What you were taught about the Jedi and the Force',
     'What your family believed, what you believe, a superstition you keep, and how you feel about Jedi.', lambda a: (4, a)),
    ('people', 'People still out there',
     'Two to four named people who are alive somewhere: someone you love, someone you owe, someone who wishes you harm.',
     lambda a: (10, a)),
    ('body', 'Your body and your habits',
     'Where each scar came from, an illness or injury, what you eat, how you sleep, and one keepsake you carry.', lambda a: (0, a)),
    ('money', 'Money and the law',
     'The richest and the poorest you have ever been, any trouble with the law, and what you would never do for credits.',
     lambda a: (10, a)),
    ('dream', 'A dream that comes back',
     'One dream you have had again and again since you were young: what happens in it and how you wake.', lambda a: (5, a)),
    ('secret', 'Your secret, as it happened',
     'The secret on your sheet, placed in time: exactly what happened, who else knows, and what you tell people instead.',
     lambda a: (10, a)),
    ('road', 'The road here',
     'The last one to three years, ending at the moment set down as how you came to be here.', lambda a: (max(0, a - 3), a)))
CHAPTER_KEYS = tuple(chapter[0] for chapter in CHAPTERS)
# The people this story already owns. Nobody in a companion's life may bear one of these names.
STORY_NAMES = frozenset('revan malak bastila carth mission zaalbar canderous juhani jolee trask calo saul karath '
                        'vandar dorak zhar davik'.split())
RELATIONS = ('mother', 'father', 'brother', 'sister', 'grandmother', 'grandfather', 'aunt', 'uncle', 'guardian')
TELLS = ('freely', 'trusted', 'deep')
TELL_TRUST = dict(freely=0, trusted=40, deep=60)   # the trust at which a chapter marked so will be told
OLDEST = 95                 # nobody in a life is alive past this
PARENT_GAP = 16             # a parent is at least this much older than their child
NAME = r"[A-Za-z][A-Za-z' -]{0,29}"

# Decision #8 (2026-11-24): ~28% hidden Force-sensitivity roll, never shown in snapshots or prompts.
SENSITIVE_ODDS = 0.28
# In a sensitive life one of these comes back, in three chapters, each time put down to its ordinary cause.
SIGNS = dict(
    early=('you knew something a breath before it happened: a fall, a knock at the door, a shot',
           'good ears, or a guess'),
    animals=('an animal that would not settle for anyone settled for you, and you never knew why',
             'being quiet and patient with it'),
    unhurt=('you came out of something unhurt that should have hurt you badly',
            'being small, or lucky in how you fell'),
    finding=('you found someone or something that was lost, walking straight to it without knowing how you knew',
             'knowing the place well'))
SIGN_CHAPTERS = ('home', 'animal', 'schooling', 'friends', 'wrong_and_right', 'dream')
SIGN_FITS = dict(early=('home', 'friends', 'wrong_and_right', 'dream', 'schooling'), animals=('animal', 'home', 'friends', 'dream'),
                 unhurt=('home', 'friends', 'wrong_and_right', 'schooling', 'dream'),
                 finding=('home', 'animal', 'friends', 'wrong_and_right', 'dream'))

# What the panel's journal calls each part of their life. A part is shown there only when they have told the player
# something from it, and then in their own words. No heading gives anything away: what they said of their secret,
# true or not, stands under a heading of no particular meaning, last.
JOURNAL_TITLES = dict(
    born='Where and when they were born', parents='Their parents', kin='Brothers, sisters and kin',
    home='Home and early childhood', animal='An animal', schooling='Schooling', friends='Friends and games',
    adolescence='Growing up', wrong_and_right='Things they did when they were young', trade='Their trade',
    war='The war years', belief='The Jedi and the Force', people='People still out there', body='Scars and habits',
    money='Money and the law', dream='A dream', road='The road here', secret='Other things they have told you')
ASKED_SCHEMA = dict(type='object', additionalProperties=False, required=['chapter'], properties=dict(
    chapter=dict(type='string', maxLength=20)))
TOLD_SCHEMA = dict(type='object', additionalProperties=False, required=['told', 'other_version', 'true_version'], properties=dict(
    told=dict(type='array', maxItems=6, items=dict(type='string', maxLength=20)),
    other_version=dict(type='array', maxItems=6, items=dict(type='string', maxLength=20)),
    true_version=dict(type='array', maxItems=6, items=dict(type='string', maxLength=20))))
# Their own lies (decided 2026-11-12). The only untrue account they give is one their life already
# holds: the "what you tell people instead" of a chapter they do not yet trust the player with.

SKELETON_SCHEMA = dict(type='object', additionalProperties=False, required=['family', 'timeline'], properties=dict(
    family=dict(type='array', minItems=2, maxItems=7, items=dict(
        type='object', additionalProperties=False, required=['name', 'relation', 'older_by', 'alive', 'fate'], properties=dict(
            name=dict(type='string', maxLength=30), relation=dict(type='string', enum=list(RELATIONS)),
            older_by=dict(type='integer'), alive=dict(type='boolean'), fate=dict(type='string', maxLength=120)))),
    timeline=dict(type='array', minItems=8, maxItems=14, items=dict(
        type='object', additionalProperties=False, required=['age', 'what'], properties=dict(
            age=dict(type='integer'), what=dict(type='string', maxLength=200))))))


def _trim_prose(text, limit):
    """Trim prose cleanly at the last sentence or word boundary <= `limit` (never slicing mid-word)."""
    s = ' '.join(str(text or '').split())
    if len(s) <= limit:
        return s
    cut = s[:limit + 1]
    sent_end = max(cut.rfind('. '), cut.rfind('! '), cut.rfind('? '))
    if sent_end >= int(limit * 0.45):
        return cut[:sent_end + 1].rstrip()
    space = cut.rfind(' ')
    if space >= int(limit * 0.4):
        return cut[:space].rstrip(' ,;:-') + '.'
    return s[:limit].rstrip()
CHAPTER_SCHEMA = dict(type='object', additionalProperties=False,
                      required=['text', 'from_age', 'to_age', 'people', 'tell', 'public'], properties=dict(
    text=dict(type='string', maxLength=700), from_age=dict(type='integer'), to_age=dict(type='integer'),
    people=dict(type='array', maxItems=5, items=dict(type='string', maxLength=30)),
    tell=dict(type='string', enum=list(TELLS)), public=dict(type='string', maxLength=240)))


def roll_hidden(rng=None, sensitive=None):
    """What is decided once, when their life is begun, and kept from the panel and from their own replies:
    whether they are Force sensitive, and which chapters privately carry a sign of it or an ordinary oddity."""
    rng = rng or random.Random()
    sensitive = (rng.random() < SENSITIVE_ODDS) if sensitive is None else bool(sensitive)
    if sensitive:
        kind = rng.choice(sorted(SIGNS))
        return dict(sensitive=True, kind=kind, signs=sorted(rng.sample(SIGN_FITS[kind], 3), key=CHAPTER_KEYS.index))
    return dict(sensitive=False, kind=None, signs=[rng.choice(SIGN_CHAPTERS)])


def age_of(profile):
    return int(profile['sheet']['identity']['age'])


def _name(value, what):
    if not isinstance(value, str) or not re.fullmatch(NAME, value.strip()):
        raise ValueError(what + ' needs a plain name')
    name = ' '.join(value.split())
    if any(part.lower() in STORY_NAMES for part in re.split(r"[ '-]", name)):
        raise ValueError(name + ' is the name of someone the story already owns; choose another')
    return name


def check_skeleton(value, sheet):
    """The bones of a life, made clean, or ValueError saying what cannot be true."""
    age = int(sheet['identity']['age'])
    if not isinstance(value, dict) or not isinstance(value.get('family'), list) or not isinstance(value.get('timeline'), list):
        raise ValueError('family and timeline are both needed')
    family, seen = [], set()
    for person in value['family'][:7]:
        if not isinstance(person, dict) or person.get('relation') not in RELATIONS or type(person.get('older_by')) is not int:
            raise ValueError('each family member needs a relation and how many years older than you they are')
        name, relation, gap = _name(person.get('name'), 'a family member'), person['relation'], person['older_by']
        if name.lower() in seen or name.lower() == sheet['identity']['name'].lower():
            raise ValueError('two people share the name ' + name)
        seen.add(name.lower())
        alive = person.get('alive') is True
        if alive and age + gap > OLDEST:
            raise ValueError(f'{name} would be {age + gap} years old and alive: nobody lives that long')
        if age + gap < 0:
            raise ValueError(f'{name} would not have been born yet')
        family.append(dict(name=name, relation=relation, older_by=gap, alive=alive,
                           fate=' '.join(str(person.get('fate') or '').split())[:120]))
    if len(family) < 2:
        raise ValueError('at least two family members are needed')
    for relation in ('mother', 'father'):
        if sum(p['relation'] == relation for p in family) > 1:
            raise ValueError('only one ' + relation)
    parents = [p for p in family if p['relation'] in ('mother', 'father')]
    for parent in parents:
        if parent['older_by'] < PARENT_GAP:
            raise ValueError(f"{parent['name']} is only {parent['older_by']} years older than you: a parent is at least {PARENT_GAP} years older than their child")
        for sibling in (p for p in family if p['relation'] in ('brother', 'sister')):
            if parent['older_by'] - sibling['older_by'] < PARENT_GAP:
                raise ValueError(f"{parent['name']} would have been {parent['older_by'] - sibling['older_by']} when {sibling['name']} was born")
    for elder in (p for p in family if p['relation'] in ('grandmother', 'grandfather')):
        if elder['older_by'] < 2 * PARENT_GAP:
            raise ValueError(f"{elder['name']} is too young to be your grandparent")
    timeline, last = [], 0
    for event in value['timeline'][:14]:
        if not isinstance(event, dict) or type(event.get('age')) is not int or not str(event.get('what') or '').strip():
            raise ValueError('each event needs an age and what happened')
        if not 0 <= event['age'] <= age:
            raise ValueError(f"an event at age {event['age']}: you are {age} now, and nothing has happened after today")
        if event['age'] < last:
            raise ValueError('the events must be in the order they happened')
        last = event['age']
        timeline.append(dict(age=event['age'], what=_trim_prose(event['what'], 200)))
    if any(p['relation'] in ('brother', 'sister') for p in family):
        for event in timeline:
            if re.search(r'\bonly\s+(child|son|daughter)\b', event['what'], re.I):
                raise ValueError('timeline says you were an only child, but family lists a brother or sister')
    if len(timeline) < 8:
        raise ValueError('at least eight dated events are needed')
    if timeline[0]['age'] > 6:
        raise ValueError('the first event must be from early childhood')
    if timeline[-1]['age'] < age - 1:
        raise ValueError(f'the last event must be how you came to be here, at {age}')
    return dict(family=family, timeline=timeline)


GIVEAWAYS = ('Force', 'Jedi', 'Sith')   # never in a chapter that privately carries a sign or an oddity


def check_chapter(value, age, key, quiet=False):
    """One chapter, made clean, or ValueError saying what cannot be true. quiet: this chapter privately carries
    a sign or an oddity, so it may not name what that could be a sign of."""
    if key not in CHAPTER_KEYS:
        raise ValueError('no such chapter')
    if quiet and isinstance(value, dict) and any(re.search(r'\b' + word + r'\b', str(value.get('text'))) for word in GIVEAWAYS):
        raise ValueError('this chapter must not mention the Force, the Jedi or the Sith; write it again without them')
    if not isinstance(value, dict) or not isinstance(value.get('text'), str) or len(value['text'].split()) < 12:
        raise ValueError('the chapter needs a few sentences of text')
    low, high = type(value.get('from_age')), type(value.get('to_age'))
    if low is not int or high is not int or not 0 <= value['from_age'] <= value['to_age'] <= age:
        raise ValueError(f'from_age and to_age must be ages you have been: between 0 and {age}, in order')
    people = []
    for name in (value.get('people') if isinstance(value.get('people'), list) else [])[:5]:
        if isinstance(name, str) and name.strip():
            people.append(_name(name, 'someone in this chapter'))
    return dict(text=_trim_prose(value['text'], 700), from_age=value['from_age'], to_age=value['to_age'], people=people,
                tell=value['tell'] if value.get('tell') in TELLS else 'freely',
                public=_trim_prose(value.get('public') or '', 240) if str(value.get('public') or '').strip() else '')


def bones(profile, life):
    """The fixed facts of their life, as lines."""
    age = age_of(profile)
    identity = profile['sheet']['identity']
    lines = [f"Born on {identity['homeworld']}, {age} years ago. Now: {identity['occupation']}."]
    for person in life['family']:
        years = age + person['older_by']
        rel_note = ''
        if person['relation'] in ('brother', 'sister'):
            gap = person['older_by']
            if gap > 0:
                rel_note = f' ({gap} years older than you.)'
            elif gap < 0:
                rel_note = f' ({abs(gap)} years younger than you.)'
            else:
                rel_note = ' (Same age as you.)'
        lines.append(f"{person['relation'].capitalize()}: {person['name']}, " + (f'alive, about {years}' if person['alive'] else 'dead') +
                     ('. ' + person['fate'] if person['fate'] else '.') + rel_note)
    lines += [f"At {event['age']}: {event['what']}" for event in life['timeline']]
    return lines


def private_note(hidden, key):
    """What a chapter-writing call is privately told, for the chapters that carry a sign or an oddity; else ''."""
    if not hidden or key not in (hidden.get('signs') or []):
        return ''
    if hidden.get('sensitive') and hidden.get('kind') in SIGNS:
        what, cause = SIGNS[hidden['kind']]
        return ('ONE PRIVATE INSTRUCTION FOR THIS CHAPTER, which is never mentioned or explained: somewhere in it, in '
                'passing and in a single sentence, ' + what + '. You have always put it down to ' + cause + ', and you say '
                'so. Tell it as a small oddity among other details, not as the point of the chapter, in words of your own '
                'that you have not used for it in any chapter already written, and without the phrases "without knowing" '
                'or "just knew". Never use the words Force, Jedi, gift, power, sense, destiny or special, and draw no '
                'conclusion from it.')
    return ('ONE PRIVATE INSTRUCTION FOR THIS CHAPTER, which is never mentioned or explained: somewhere in it, in passing, '
            'there is one stroke of odd luck that looked uncanny at the time and turned out to have a plain cause; say '
            'what the cause was. Never use the words Force, Jedi, gift, power, sense, destiny or special.')


def ages_then(age):
    """How old they were when each thing in the lore happened, so that the model does not have to subtract."""
    def at(years_ago):
        then = age - years_ago
        return f'you were {then}' if then >= 0 else f'{-then} years before you were born'
    return ('HOW OLD YOU WERE WHEN IT HAPPENED\n'
            f'- The Mandalorian raids on the Outer Rim began: {at(20)}.\n'
            f'- The Republic went to war against the Mandalorians, and Revan and Malak joined it: {at(8)}.\n'
            f'- The Mandalorians were broken at Malachor V and that war ended: {at(4)}.\n'
            f'- Revan and Malak came back as Sith with a fleet: {at(3)}. Before this there was no Sith fleet and nobody '
            'was attacked by Sith.\n'
            f'- Telos was bombed: {at(2)}.\n'
            f'- Revan was said to have died: {at(1)}.\n'
            f'- The Sith attacked the Republic warship Endar Spire above Taris: today, and you are {age}. It is the first '
            'time that ship was attacked, and it is the last thing in your life so far.')


def _who(profile):
    """The written sheet as the life-writing calls read it: the facts the life must hold and never contradict."""
    sheet = profile['sheet']
    identity, history = sheet['identity'], sheet['history']
    return '\n'.join([
        'WHO YOU ARE NOW (already settled; your life must contain all of it and contradict none of it)',
        f"{identity['name']}, {identity['age']}, from {identity['homeworld']}. {identity['occupation']}.",
        'You look like: ' + identity['appearance'],
        'Your past, in short: ' + history['summary'],
        'What you lost: ' + history['loss'],
        'Your secret: ' + history['secret'],
        'How you came to be here (the last thing in your life so far): ' + sheet['opening']])


def skeleton_messages(profile):
    age = age_of(profile)
    max_living_gap = OLDEST - age
    age_note = (
        f' Since you are {age}, any family member with older_by > {max_living_gap} '
        f'(including any grandparent, or any parent born more than {max_living_gap} years before you) MUST have "alive": false.'
        if age >= 45 else ''
    )
    rules = (
        'You are setting down the bones of your own life, as the person described below, before writing it out. '
        'Give your family and a timeline.\n'
        f'- family: two to seven people: your mother and father if you knew them, any brothers and sisters, and at most '
        f'two others who raised or mattered to you. For each: a name of their own, the relation, older_by (how many '
        f'years older than you they are or would be; negative for someone younger), whether they are alive, and in a '
        f'few words where they are now or how and when they died.\n'
        f'- timeline: eight to fourteen events of your life in the order they happened, each with the age you were. The '
        f'first is from early childhood. It must include how you came by your work, the loss and the secret set down '
        f'below at the ages they happened, and it ends with how you came to be here, at {age}.\n'
        f'It has to be possible. You are {age}. A parent is at least {PARENT_GAP} years older than each of their '
        f'children. Nobody is alive past {OLDEST}. Nothing has happened after today.{age_note} What you lived through must fit '
        f'the years set out under THE TIMES YOU HAVE LIVED IN: work out how old you were when each thing happened.\n'
        'You are an ordinary person. You have never met anyone famous, and no Jedi ever taught, tested or noticed you.\n'
        'Return only the JSON object.\n\nTHE TIMES YOU HAVE LIVED IN\n' + LORE + '\n\n' + ages_then(age) + '\n\n' + _who(profile))
    return [dict(role='system', content=rules), dict(role='user', content='Set down the bones of your life.')]


def chapter_messages(profile, life, key, hidden=None):
    age = age_of(profile)
    _, title, settles, span = next(chapter for chapter in CHAPTERS if chapter[0] == key)
    low, high = span(age)
    written = [(k, life['chapters'][k]) for k in CHAPTER_KEYS if k in life.get('chapters', {})]
    note = private_note(hidden, key)
    rules = (
        'You are writing one chapter of your own life, privately, in the first person, as the person described below. '
        f'The chapter is "{title}". It settles: {settles}\n'
        f'- text: four to seven sentences. Concrete: names, a place, one small thing you could see, smell or touch. '
        f'It is yours, so it is plain and unpolished, not a story told to impress.\n'
        f'- from_age and to_age: the ages it covers. This chapter falls between {low} and {min(high, age)}. You are {age} now.\n'
        '- people: the names of the people in it. Use the names already given under THE BONES OF YOUR LIFE for your '
        'family; a new person gets a name of their own.\n'
        '- tell: whom you would tell this to. Most of a life is told freely, to anyone you travel with: where you were '
        'born, what your parents did, your schooling, an animal you kept. trusted is for what you would keep from a '
        'stranger: a shame, a grief, a love. deep is only for what you have told no one.\n'
        '- public: if you tell people a different version of this than what happened, that version in a sentence or '
        'two; otherwise an empty string.\n'
        'It must agree with everything under THE BONES OF YOUR LIFE, with the chapters already written, and with the '
        'times you lived in. Every event in the bones stays at the age the bones give it: do not move a death, a birth '
        'or a place, and do not tell one of those events again at another age or as something else. '
        + ('The two acts in this chapter are not your secret and not what you lost; they are other, smaller things. '
           if key == 'wrong_and_right' else '') +
        'You are an ordinary person: nobody famous is in it, and no Jedi ever taught, tested or noticed you.\n'
        + (note + '\n' if note else '') +
        'Return only the JSON object.\n\nTHE TIMES YOU HAVE LIVED IN\n' + LORE + '\n\n' + ages_then(age) + '\n\n' + _who(profile) +
        '\n\nTHE BONES OF YOUR LIFE\n' + '\n'.join('- ' + line for line in bones(profile, life)) +
        ('\n\nCHAPTERS ALREADY WRITTEN (in short)\n' + '\n'.join(
            f"- {next(c[1] for c in CHAPTERS if c[0] == k)} (age {c['from_age']} to {c['to_age']}): {c['text'][:200]}"
            for k, c in written) if written else ''))
    return [dict(role='system', content=rules), dict(role='user', content='Write the chapter "' + title + '".')]


def fallback_chapter(profile, life, key):
    """A chapter the model could not write three times over: the bones of those years, cleanly trimmed at sentence/word boundaries."""
    age = age_of(profile)
    low, high = next(chapter for chapter in CHAPTERS if chapter[0] == key)[3](age)
    events = ([event for event in life['timeline'] if low <= event['age'] <= high]
              or [min(life['timeline'], key=lambda event: abs(event['age'] - low))])
    opening = f"Born on {profile['sheet']['identity']['homeworld']}, {age} years ago. " if key == 'born' else ''
    body = ' '.join(f"At {event['age']}: {event['what'].rstrip('.')}." for event in events)
    return dict(text=_trim_prose(opening + body, 700),
                from_age=events[0]['age'], to_age=events[-1]['age'], people=[], tell='freely', public='', plain=True)


def unwritten(profile):
    """The chapters of a begun life that are still to be written, in order. [] before the bones, and when it is whole."""
    life = profile.get('life')
    if not profile.get('sheet') or not isinstance(life, dict) or not life.get('timeline'):
        return []
    return [key for key in CHAPTER_KEYS if key not in life.get('chapters', {})]


def next_step(profile, first=None):
    """What is to be written next: 'skeleton', a chapter key, or None when the life is whole (or there is no sheet).
    first: a chapter the player has asked about; while it is unwritten it comes before the rest."""
    if not profile.get('sheet'):
        return None
    life = profile.get('life')
    if not isinstance(life, dict) or not life.get('timeline'):
        return 'skeleton'
    left = unwritten(profile)
    return first if first in left else (left[0] if left else None)


def asked_messages(name, line, keys):
    """A small call of its own, asked while their life is not yet whole: which unwritten part of it, if any, the
    player has just asked about. keys: the unwritten chapters."""
    parts = '\n'.join(f'- {key}: {title}. {settles}' for key, title, settles, _ in CHAPTERS if key in keys)
    rules = (f'You are {name}. The person you travel with has just asked you something. Below are parts of your own '
             'past, each with a key. Say which one part the question is asking about. Answer none when it is not a '
             'question about your own past, or when it asks about a part that is not listed.\n' + parts +
             '\nReturn only the JSON object: {"chapter": "<one key, or none>"}.')
    return [dict(role='system', content=rules), dict(role='user', content='THE QUESTION: ' + line)]


def told_messages(name, reply, chapters):
    """A small call of its own, asked after a reply in which chapters of their life had come back to them: which
    of those they told the player something from. chapters: {key: chapter}."""
    titles = {key: title for key, title, _, _ in CHAPTERS}
    parts = '\n'.join(
        f"- {key}: {titles[key]} (you were {c['from_age']} to {c['to_age']}): {c['text'][:400]}" +
        (' What you tell people instead: ' + c['public'][:200] if c.get('public') else '')
        for key, c in chapters.items() if key in titles)
    rules = (f'You are {name}. Below is what you have just said to the person you travel with, and some parts of your '
             'own past as you privately remember them, each with a key. Say which of those parts you told them '
             'something from in what you said: a fact, a name or an event from it, in the true version or in the '
             'version you give people instead. A part you only hinted at, refused to speak of, or did not touch is '
             'not told.\n' + parts +
             '\nReturn only the JSON object: {"told": [<keys>], "other_version": [<keys>], "true_version": [<keys>]}. '
             'told: every part you told them something from; an empty list when none. The other two are only for parts '
             'that have a version you give people instead. other_version: those for which what you said was that '
             'version, and not what happened. true_version: those for which what you said gave what really happened, '
             'the thing that other version hides. If you said what really happened, it is true_version even when you '
             'also mentioned or quoted the other version while saying so (as in "I told people this, but in truth..."). '
             'A part of which you said only something the two versions agree on is in neither.')
    return [dict(role='system', content=rules), dict(role='user', content='WHAT YOU SAID: ' + reply)]


def covered(profile):
    """The chapters of which they have given the player the other version and have not since taken it back."""
    life = profile.get('life')
    told = life.get('told') if isinstance(life, dict) else None
    if not isinstance(told, dict):
        return set()
    return {key for key, entries in told.items()
            if any(isinstance(e, dict) and e.get('cover') and not e.get('taken_back') for e in entries or [])}


def journal(profile):
    """What the panel shows of their life: only what they have told the player, in their own words, newest last,
    under headings that give nothing away. [] when they have told nothing. An untrue version is shown like any
    other line until they have themselves told the player what really happened; from then on it stands apart,
    under was_not_so."""
    life = profile.get('life')
    told = life.get('told') if isinstance(life, dict) else None
    if not isinstance(told, dict):
        return []
    pages = []
    for key, about in JOURNAL_TITLES.items():
        entries = [entry for entry in told.get(key) or [] if isinstance(entry, dict) and entry.get('said')]
        said = [entry['said'] for entry in entries if not entry.get('taken_back')]
        back = [entry['said'] for entry in entries if entry.get('taken_back')]
        if said or back:
            pages.append(dict(about=about, said=said[-TOLD_KEPT:], **(dict(was_not_so=back[-TOLD_KEPT:]) if back else {})))
    return pages


def record_text(key, chapter):
    """A chapter as it is kept in their record, where the search by meaning finds it."""
    title = next(c[1] for c in CHAPTERS if c[0] == key)
    return (f"{title} (you were {chapter['from_age']} to {chapter['to_age']}): {chapter['text']}" +
            (' What you tell people instead: ' + chapter['public'] if chapter.get('public') else ''))


def covered_note(profile):
    """The reminder of any cover story already given to the partner, kept in front of them even when the full life
    summary stays out: what their secret says is on their sheet too, so they can tell it without recalling the chapter."""
    given = covered(profile)
    if not given:
        return ''
    return ('You have already given them the other version of: ' +
            '; '.join(title for key, title, _, _ in CHAPTERS if key in given) + '. If you now tell one of these as '
            'it happened, say plainly, in so many words, that what you told them before was not true.')


def life_brief(profile):
    """Their life as it is always in front of them, with the rule for what they tell and to whom."""
    life = profile.get('life')
    if not isinstance(life, dict) or not life.get('timeline'):
        return ''
    trust = (profile.get('bond') or {}).get('trust')
    lines = ['YOUR LIFE, IN SHORT (the chapters are in your memory and come back when they bear on what is said)']
    lines += bones(profile, life)
    lines += ['', 'HOW YOU SPEAK OF YOUR PAST',
              'This life is fixed. You never contradict it and you do not make up more of it: asked something it does '
              'not hold, you say you would rather not go into that now. The plain facts above (where you are from, who '
              'your family are, what you did) you give when asked. The chapters hold the rest, and come back to you marked [freely], '
              f"[trusted] or [deep]. [trusted] you tell only to someone you trust at {TELL_TRUST['trusted']} or more, "
              f"[deep] only at {TELL_TRUST['deep']} or more"
              + (f'; your trust in your partner is {trust}' if type(trust) is int else '') +
              '. What you will not tell yet, you turn aside or give as "what you tell people instead" when the chapter '
              'has one: you give no part of what happened and no hint of what it was. '
              'You do not recite your life: a detail or two, as it comes up, the way people talk about themselves.',
              'The only untrue account you ever give is the "what you tell people instead" of a chapter that has one, '
              'and only while you do not yet trust them enough for that chapter. You invent no other false account '
              'of your past, and you never mislead them about what is around you, what you can do or what you mean '
              'to do. When you come to tell such a chapter as it happened, after giving them the other version, you '
              'say plainly that what you told them before was not so.']
    note = covered_note(profile)
    if note:
        # Always in front of them, not only when the chapter comes back: what it says is on their sheet too, and
        # a hidden check saw them tell their secret as it happened without the chapter having been recalled.
        lines.append(note)
    left = unwritten(profile)
    if left:
        # Decided 2026-11-12: asked about a part that is not written yet they put it off, in
        # character, and that part is written next. Nothing is improvised on the spot.
        lines += ['You have not yet gone back over these parts of your life: ' +
                  '; '.join(title for key, title, _, _ in CHAPTERS if key in left) + '. Asked about one of them, you '
                  'give no more than the plain facts above and put the rest off for now, in your own manner. You make '
                  'up nothing.']
    return '\n'.join(lines)
