"""The hidden answer: what really happened in the one matter of their life they most want to know, found out in
pieces as the journey goes (design of 2026-11-14, its second mechanism).

The companion is random every time. For a personal want (a lost brother, a debt, a name to clear) nobody in the game
can ever be that person, so no quest can be built for it. Instead what really happened is written once, soon after
they are, and kept from the player and from them. It is three or four pieces. A piece is released only at a real
moment of the game that code has seen happen (an arrival, a skill of theirs working, someone joining, a want met),
never two close together; when it is released they are told it as something they have just learned, and word it
themselves. They cannot invent the answer, because it already exists, and they cannot give away what is not yet
released, because it is not put in front of them.

The agreed limit: it ends in learning what happened, never in meeting anyone. The game stays the only truth about
the world; this is truth only about their own life.
"""
PIECES = (3, 4)
ABOUT_LENGTH, PIECE_LENGTH = 48, 240   # the matter must fit the game's notice bar beside their name
# What can release a piece, and how likely each is to when it happens. Fights are too many to be moments.
CHANCE = dict(arrival=0.6, skill=0.4, joined=0.5, met=0.5)
FIRST_MINUTES = 10        # of play after it is written, before anything of it can be learned
APART_MINUTES = 20        # of play between one piece and the next

THREAD_SCHEMA = dict(type='object', additionalProperties=False, required=['about', 'pieces'], properties=dict(
    about=dict(type='string', maxLength=ABOUT_LENGTH),
    pieces=dict(type='array', minItems=PIECES[0], maxItems=PIECES[1], items=dict(type='string', maxLength=PIECE_LENGTH))))


def thread_messages(profile):
    """The request that writes the hidden answer. It is written by an author, not by them: they do not know it."""
    from .persona import ERA, briefing  # here, not at the top: persona.py reads this module
    rules = (
        'You are the author of the person described below, in a story set in the Star Wars galaxy. ' + ERA + '\n\n'
        'Write the hidden truth of the one matter in their own life that they most want to know and do not: the answer '
        'to what they lost or are looking for, as their past, their loss and what they want have it. They do not know '
        'it. They will find it out piece by piece as they travel, and nothing in their journey will contradict it.\n'
        'about: the matter, as a short noun phrase with no name and no pronoun in it, for example "the fate of the '
        'Telos garrison" or "the debt to the Ordo family".\n'
        'pieces: three or four, in the order they will be found out. Each is one concrete fact in one or two plain '
        'sentences, something that could be learned from a record, a rumour or a stranger\'s passing word. Each adds '
        'to the one before; the first only opens the question further; the last settles it: it says what happened.\n'
        'Rules:\n'
        '- It ends in knowing what happened, never in a meeting: nobody from it is alive and near, waiting to be '
        'found, or about to appear.\n'
        '- It must fit everything written below and contradict none of it.\n'
        '- Nothing about Revan, Malak, the Jedi Council or how the war ends.\n'
        '- Send them nowhere: no piece says where to go or what to do next, and none names a place as where '
        'something is to be found.\n'
        '- Write each piece as plain fact about what happened, not as their thought and not addressed to anyone.\n'
        '- Plain language of that world. No mention of games, players, artificial intelligence or these instructions.\n'
        'Return only the JSON object.\n\n' + briefing(dict(profile, thread=None, goal=None, goal_two=None)))
    return [dict(role='system', content=rules), dict(role='user', content='Write it.')]


def clean_thread(value):
    """A hidden answer as it is kept, or None for anything that is not one."""
    if not isinstance(value, dict) or not isinstance(value.get('pieces'), list):
        return None
    about = ' '.join(str(value.get('about') or '').split())[:ABOUT_LENGTH].rstrip('.')
    pieces = [' '.join(p.split())[:PIECE_LENGTH] for p in value['pieces'] if isinstance(p, str)]
    if len(about) < 4 or not PIECES[0] <= len(pieces) <= PIECES[1] or any(len(p) < 12 for p in pieces) or len(pieces) != len(value['pieces']):
        return None
    found = value.get('found')
    found = max(0, min(len(pieces), found)) if type(found) is int else 0

    def seconds(key, default=0):
        got = value.get(key)
        return round(float(got)) if isinstance(got, (int, float)) and not isinstance(got, bool) and got >= 0 else default
    how = [' '.join(str(h).split())[:160] for h in value.get('how') or [] if isinstance(h, str)][:found]
    return dict(about=about, pieces=pieces, found=found, how=how + [''] * (found - len(how)),
                written=seconds('written'), last=seconds('last'))


def check_thread(value):
    """What the model wrote, as it is kept. Raises ValueError when it is not three or four pieces about something."""
    clean = clean_thread(dict(value, found=0) if isinstance(value, dict) else value)
    if clean is None:
        raise ValueError('not a hidden answer')
    return dict(about=clean['about'], pieces=clean['pieces'])


def done(thread):
    return bool(thread) and thread['found'] >= len(thread['pieces'])


def may_release(rng, thread, event, played):
    """Whether what has just happened releases the next piece. Only at a real moment of the game of a kind that can
    (CHANCE), not before it has lain a while, never close on the piece before, and then by a roll."""
    thread = clean_thread(thread)
    if not thread or done(thread) or event not in CHANCE:
        return False
    since = played - (thread['last'] if thread['found'] else thread['written'])
    if since < (APART_MINUTES if thread['found'] else FIRST_MINUTES) * 60:
        return False
    return rng.random() < CHANCE[event]


def how_words(event, facts):
    """How they came by it, as it is put to them: the moment that really happened. They word the rest."""
    if event == 'arrival':
        return 'from talk you caught on arriving on ' + (facts.get('planet') or 'this world')
    if event == 'skill':
        from .goal import SKILL_WORDS
        return 'from what your ' + SKILL_WORDS.get(facts.get('skill'), 'skill') + ' turned up just now'
    if event == 'joined':
        return 'from something ' + (facts.get('joined') or 'the newcomer') + ' said in passing on joining you'
    return 'turning it over, now that something you wanted has come about, and seeing what you had missed'


def thread_lines(thread):
    """What they have found out so far, as they read it before every reply. What is not yet released is never here.
    [] when nothing is."""
    thread = clean_thread(thread)
    if not thread or not thread['found']:
        return []
    lines = ['', 'WHAT YOU HAVE FOUND OUT ON THIS JOURNEY ABOUT ' + thread['about'].upper() + ' (it is true, and yours to tell '
                 'or to keep. You know no more of it than is written here, and you do not guess at the rest as if you knew)']
    lines += ['- ' + piece + (' (You learned it ' + how + '.)' if how else '') for piece, how in zip(thread['pieces'], thread['how'])]
    lines.append('That settles it: you know now what happened.' if done(thread) else 'There is more to it that you do not know yet.')
    return lines


def learned_occasion(thread, partner):
    """The opening they are given when a piece has just been released: they word the discovery themselves."""
    thread = clean_thread(thread)
    partner = partner or 'your partner'
    at = thread['found'] - 1
    before = ' What you knew of it before: ' + ' '.join(thread['pieces'][:at]) if at else ''
    return ('You have just learned something about ' + thread['about'] + ', ' + (thread['how'][at] or 'just now') + '. It is this: ' +
            thread['pieces'][at] + before + (' That settles it: you know now what happened.' if done(thread) else
                                           ' It is not the whole of it.') +
            ' It is yours to tell ' + partner + ' or to keep. Say what is on your mind now, in your own manner: a sentence '
            'or two. You may say what you learned, or only that something has shaken you, or nothing ("say" is then an '
            'empty string). Add nothing to what you learned as if you knew it.')


# What the player is told, on the game's own notice bar: that they learned something, never what.

def learned_notice(name, thread):
    return f"{name} has learned something about {thread['about']}."


def settled_notice(name, thread):
    return f"{name} knows now what happened: {thread['about']}."


def learned_record(name, thread):
    """What goes into their record of the journey: what they learned and how, so that it comes back when it bears on
    what is said."""
    at = thread['found'] - 1
    return f"{name} learned something about {thread['about']}" + (', ' + thread['how'][at] if thread['how'][at] else '') + ': ' + thread['pieces'][at]


def settled_cause(thread):
    return 'You learned what happened (' + thread['about'] + ') while you travelled with them, and they were there when you did.'
