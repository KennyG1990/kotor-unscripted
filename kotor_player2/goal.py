"""What they have set their heart on: wants the game can prove (the owner's rulings, 2026-11-14).

The companion is random every time, so no quest can be written in advance. A want is made only of facts the game
already reports. Code chooses it and counts it; the model gives the reason, once, from their written life and from
what had just happened, and afterwards only voices it. Nothing here asks what a line means.

The owner, of the first two kinds: vary companion goals across playthroughs So:

  - There are ten kinds, and none is given often.
  - A want is born from what happens in play (an arrival, a fight, someone falling, a deed the game counted, a new
    level, someone joining, a skill of theirs working, or a long quiet stretch), not handed out at the start. What
    happens differs every run, so when a want comes and what it is differ too.
  - It is filled in from what this journey has shown them: the enemy they have just fought, the skill that has just
    worked, the world they come from.
  - The kinds lately given, to this companion or the ones before, are passed over while there is another to give.
  - When one is done, after a rest, another may come.

  kind      the want                                              proved by
  reach     to arrive on one of the game's worlds                 the game reports them there
  home      to stand on their homeworld again                     the same (only when it is one of the game's worlds)
  worlds    to set foot on a number of worlds new to them         each new world the game reports them on
  stand     fights come through with neither of the two falling   the witness's account of each fight
  foe       to see more of an enemy they have fought go down      the same: who went down in each fight of theirs
  side      to see their partner choose the light, or the dark    each deed the game itself counts that way
  grow      to reach a level of their own                         their level, by the game
  company   a stretch of the journey with no cause for doubt      time in play, begun again whenever trust falls
  crew      more people travelling with the two of them           the game's own party list
  skill     to put a skill of theirs to use, and have it work     each use the game shows to have worked
  ground    to say no to their partner a number of times          each costly thing asked, or threat, they did not give way to

Not every want is one their partner helps with (the owner agreed, 2026-11-14): "ground" is met only by refusing
them, and "side" is their own side, which may not be their partner's.
"""
from .record import PLANETS

KINDS = ('reach', 'home', 'worlds', 'stand', 'foe', 'side', 'grow', 'company', 'crew', 'skill', 'ground')
# The worlds a journey can choose to go to. Not the ship they start on or the one they travel in, not Taris (the
# story takes everyone there within minutes), and none of the places the story keeps for its end.
REACH_PLACES = ('Dantooine', 'Tatooine', 'Kashyyyk', 'Manaan', 'Korriban')
WORLDS = ('Taris',) + REACH_PLACES          # what counts as a world to have set foot on
COUNTS = dict(worlds=(2, 3), stand=(5, 8, 12), foe=(6, 10, 15), side=(3, 5), grow=(2, 3), company=(30, 60, 90),
              crew=(1, 2), skill=(3, 5), ground=(2, 3))   # grow: levels above theirs; crew: more than travel with them now
CREW_MOST = 2                               # the game lets two travel with the player besides the companion
# Two may be open at once, one of each (the owner agreed, 2026-11-14: allow one short-term and one long-term goal). Long: what a journey brings about over hours. Short: what a few fights or an hour can.
LONG = ('reach', 'home', 'worlds', 'crew', 'company')


def horizon(goal):
    return 'long' if goal['kind'] in LONG else 'short'
SIDES = ('light', 'dark')
SKILL_WORDS = dict(security='lock-picking', computeruse='slicing', repair='repair work', demolitions='work with mines',
                   stealth='stealth', awareness='watchfulness', persuade='persuasion', treatinjury='doctoring')
# What gives rise to a want, and which kinds each can give rise to, with how likely each is beside the others.
ARISES = dict(
    arrival=dict(worlds=3, reach=1, home=1),
    fight=dict(foe=3, stand=2),
    fell=dict(stand=4, foe=1),
    deed=dict(side=1),
    level=dict(grow=1),
    joined=dict(crew=1),
    skill=dict(skill=1),
    made=dict(ground=1),        # they were made to do something under threat
    errands=dict(ground=1),     # one small thing after another done for their partner
    time=dict(company=3, home=2, reach=1, worlds=1, stand=1, crew=1))
# How likely it is that something of the kind gives rise to a want at all. A long quiet stretch always does.
CHANCE = dict(arrival=0.5, fight=0.35, fell=0.8, deed=0.6, level=0.5, joined=0.6, skill=0.5, made=0.8, errands=0.4, time=1.0)
RECENT_KINDS = 3      # the kinds last given, to anyone, are passed over while another can be given
WHY_LENGTH = 240
BORN_LENGTH = 200
NUMBERS = ('no', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'eleven', 'twelve',
           'thirteen', 'fourteen', 'fifteen')

assert set(REACH_PLACES) <= {name for _, name in PLANETS}

GOAL_SCHEMA = dict(type='object', additionalProperties=False, required=['why'], properties=dict(
    why=dict(type='string', maxLength=WHY_LENGTH)))


def _n(number):
    return NUMBERS[number] if 0 <= number < len(NUMBERS) else str(number)


def _many(name, count=2):
    """'Sith Soldiers' from 'Sith Soldier', as the witness words it."""
    return name if count == 1 or name.endswith('s') else name + 's'


def _skill(key):
    return SKILL_WORDS.get(key, 'skill')


def possible(kind, facts):
    """How this kind would be filled in from what the game shows now: dict(details, counts), or None when the game
    cannot offer it. facts: planet (the world they stand on), been (worlds their record has), homeworld, others
    (how many travel with the two of them), level, stand (their own place between dark and light, 0 to 100),
    beaten (enemies that went down in the fight just ended: name -> how many), skill (the one that just worked)."""
    here, home = facts.get('planet') or '', facts.get('homeworld') or ''
    taken = {str(name).lower() for name in list(facts.get('been') or ()) + [here] if name}
    if kind == 'reach':
        places = [p for p in REACH_PLACES if p.lower() not in taken and p.lower() != home.lower()]
        return dict(details=places, counts=(1,)) if places else None
    if kind == 'home':
        return dict(details=[home], counts=(1,)) if home in REACH_PLACES and home.lower() not in taken else None
    if kind == 'worlds':
        left = len([w for w in WORLDS if w.lower() not in taken])
        counts = tuple(c for c in COUNTS['worlds'] if c <= left)
        return dict(details=[''], counts=counts) if counts else None
    if kind == 'foe':
        names = sorted(name for name, count in (facts.get('beaten') or {}).items() if name and count)
        return dict(details=names, counts=COUNTS['foe']) if names else None
    if kind == 'side':
        stand = facts.get('stand')
        if type(stand) is not int or 41 <= stand <= 59:
            return None  # one who is neither has no side to hope for
        return dict(details=['light' if stand >= 60 else 'dark'], counts=COUNTS['side'])
    if kind == 'grow':
        level = facts.get('level')
        if type(level) is not int or not 1 <= level < 18:
            return None
        return dict(details=[''], counts=tuple(level + more for more in COUNTS['grow']))
    if kind == 'crew':
        others = facts.get('others')
        counts = tuple(others + more for more in COUNTS['crew'] if others + more <= CREW_MOST) if type(others) is int else ()
        return dict(details=[''], counts=counts) if counts else None
    if kind == 'skill':
        return dict(details=[facts['skill']], counts=COUNTS['skill']) if facts.get('skill') in SKILL_WORDS else None
    if kind in ('stand', 'company', 'ground'):
        return dict(details=[''], counts=COUNTS[kind])
    return None


def arise(rng, event, facts, recent=(), had=(), open_now=()):
    """A want that what has just happened gives rise to: dict(kind, detail, count), or None when it gives rise to
    none. event: one of ARISES. recent: what was lately given, to this companion or those before them, newest last
    (dict(kind, detail)). had: the kinds this companion has had. Whether anything arises is a roll; which kind is a
    weighted roll among those the game can offer, passing over the kinds lately given and the ones they have had
    while another can be given; how it is filled in is a roll again."""
    if event not in ARISES or rng.random() >= CHANCE[event]:
        return None
    offers = {kind: possible(kind, facts) for kind in ARISES[event]}
    # open_now: the horizons ('short', 'long') of the wants they have open: another of the same is not given.
    kinds = [kind for kind in ARISES[event] if offers[kind] and horizon(dict(kind=kind)) not in open_now]
    lately = [g.get('kind') for g in list(recent)[-RECENT_KINDS:] if isinstance(g, dict)]
    for passed_over in (set(lately) | set(had), set(lately), set(had)):
        fresh = [kind for kind in kinds if kind not in passed_over]
        if fresh:
            kinds = fresh
            break
    if not kinds:
        return None
    kind = rng.choice([k for k in kinds for _ in range(ARISES[event][k])])
    given = {(g.get('kind'), g.get('detail')) for g in recent if isinstance(g, dict)}
    details = [d for d in offers[kind]['details'] if (kind, d) not in given] or offers[kind]['details']
    return dict(kind=kind, detail=rng.choice(details), count=rng.choice(list(offers[kind]['counts'])))


def clean_goal(value):
    """A want as it is kept, or None for anything that is not one. (One saved when there were two kinds, with its
    world kept as 'place', is read as it was.)"""
    if not isinstance(value, dict) or value.get('kind') not in KINDS:
        return None
    kind, count = value['kind'], value.get('count')
    detail = value.get('detail') if isinstance(value.get('detail'), str) else (value.get('place') or '')
    detail = ' '.join(str(detail).split())[:60]
    if kind in ('reach', 'home'):
        count = 1
        if detail not in REACH_PLACES:
            return None
    elif type(count) is not int or not 1 <= count <= 999:
        return None
    if (kind == 'foe' and not detail) or (kind == 'side' and detail not in SIDES) or (kind == 'skill' and detail not in SKILL_WORDS):
        return None
    done = value.get('done') is True
    progress = value.get('progress')
    progress = progress if type(progress) is int and progress >= 0 else 0
    progress = count if done else min(progress, count)

    def number(key):
        got = value.get(key)
        return round(float(got)) if isinstance(got, (int, float)) and not isinstance(got, bool) and got >= 0 else 0
    seen = [w for w in value.get('seen') or [] if isinstance(w, str)][:12] if kind == 'worlds' else []
    return dict(kind=kind, detail=detail if kind in ('reach', 'home', 'foe', 'side', 'skill') else '', count=count,
                why=' '.join(str(value.get('why') or '').split())[:WHY_LENGTH],
                born=' '.join(str(value.get('born') or '').split())[:BORN_LENGTH],
                progress=progress, done=done, played=number('played'), since=number('since'), ended=number('ended'), seen=seen,
                # Whether their partner has been told of it. (One kept before this was asked is taken as told.)
                known=value.get('known', True) is not False)


def first_goal(chosen, why, played=0, born='', facts=None):
    """The want as it begins: what code chose, the reason they gave, what gave rise to it, and when (seconds of play
    with them). facts: what the game showed then, for the kinds that count from where things stood."""
    facts = facts or {}
    start = dict(chosen, why=why, born=born, progress=0, done=False, played=played, since=played, known=False)
    if chosen.get('kind') == 'worlds':
        start['seen'] = sorted({w for w in list(facts.get('been') or ()) + [facts.get('planet') or ''] if w in WORLDS})
    if chosen.get('kind') == 'grow' and type(facts.get('level')) is int:
        start['progress'] = facts['level']
    if chosen.get('kind') == 'crew' and type(facts.get('others')) is int:
        start['progress'] = facts['others']
    return clean_goal(start)


def met(goal):
    return bool(goal) and goal['progress'] >= goal['count']


def advance(goal, event, facts):
    """What something that has just happened changes in a want that is open: dict of the fields that change
    (progress, seen, since), or None when it changes nothing. event: 'look' (how things stand now: planet, level,
    others, played, trust_fell), 'fight' (source: the witness's facts of it; own, partner), 'deed' (toward: 'light'
    or 'dark', by the game's own count), 'skill' (skill: the one that worked). Never past the count."""
    goal = clean_goal(goal)
    if not goal or goal['done']:
        return None
    kind, count, progress = goal['kind'], goal['count'], goal['progress']
    now = None
    if event == 'look':
        planet = facts.get('planet') or ''
        if kind in ('reach', 'home') and planet == goal['detail']:
            now = 1
        elif kind == 'worlds' and planet in WORLDS and planet not in goal['seen']:
            return dict(progress=min(count, progress + 1), seen=goal['seen'] + [planet])
        elif kind == 'grow' and type(facts.get('level')) is int:
            now = facts['level']
        elif kind == 'crew' and type(facts.get('others')) is int:
            now = facts['others']
        elif kind == 'company' and isinstance(facts.get('played'), (int, float)):
            if facts.get('trust_fell'):
                return dict(progress=0, since=round(facts['played']))   # doubt: the stretch begins again
            now = int((facts['played'] - goal['since']) // 60)
    elif event == 'fight':
        if kind == 'stand' and fight_counts(goal, facts.get('source'), facts.get('own'), facts.get('partner')):
            now = progress + 1
        elif kind == 'foe' and isinstance(facts.get('source'), dict):
            beaten = (facts['source'].get('beaten') or {}).get(goal['detail'])
            now = progress + beaten if type(beaten) is int and beaten > 0 else None
    elif event == 'deed' and kind == 'side' and facts.get('toward') == goal['detail']:
        now = progress + 1
    elif event == 'skill' and kind == 'skill' and facts.get('skill') == goal['detail']:
        now = progress + 1
    elif event == 'refused' and kind == 'ground':
        now = progress + 1
    if now is None:
        return None
    now = max(0, min(count, now))
    return dict(progress=now) if now != progress else None


def worth_telling(before, after):
    """Whether a change short of the end is told to the player: each step of what is counted; a stretch of time
    only when half of it is behind them, or when it begins again."""
    if after['kind'] == 'company':
        half = max(1, after['count'] // 2)
        return before['progress'] < half <= after['progress'] or (after['progress'] == 0 and before['progress'] > 0)
    return after['progress'] > before['progress']


def fight_counts(goal, source, own, partner):
    """Whether a fight, as the witness wrote it down, is one more come through side by side: someone of the other
    side went down in it, and neither they nor their partner did. source: the entry's own facts (enemies, defeated,
    fell). A fight written before the fallen were kept with it does not count."""
    goal = clean_goal(goal)
    if not goal or goal['done'] or goal['kind'] != 'stand' or not isinstance(source, dict):
        return False
    fell = source.get('fell')
    if not isinstance(fell, list) or type(source.get('defeated')) is not int or source['defeated'] < 1:
        return False
    return bool(own and partner) and own not in fell and partner not in fell


def arrived(goal, planet):
    """Whether being on this world, by the game's own report, is what they set out for."""
    goal = clean_goal(goal)
    return bool(goal and not goal['done'] and goal['kind'] in ('reach', 'home') and planet and planet == goal['detail'])


# The words. Each want is worded once for them ("you", "your partner"), and its end once for whoever is told of it
# ({you}: "you" to the player, a name in their record).

def aim(goal):
    """The want as it is put to them: 'to reach Tatooine with your partner'."""
    kind, n, what = goal['kind'], _n(goal['count']), goal['detail']
    return 'to ' + dict(
        reach=f'reach {what} with your partner',
        home=f'stand on {what} again, where you come from, with your partner beside you',
        worlds=f'set foot on {n} worlds you have never seen, beside your partner',
        stand=f'come through {n} fights beside your partner with neither of you going down',
        foe=f'see {n} more {_many(what, goal["count"])} go down in fights you and your partner are in',
        side=f'see your partner choose the {what} {n} times, by deeds and not by words',
        grow=f'reach level {goal["count"]} of your own skill',
        company=f'get through {goal["count"]} minutes of the journey with no cause to doubt your partner',
        crew=f'have {n} others travelling with you and your partner',
        skill=f'put your {_skill(what)} to use {n} more times and have it work',
        ground=f'hold your own with your partner: to say no to them {n} times when they ask something that would cost '
               f'you, or threaten you')[kind]


def _stands(goal):
    kind, done, count = goal['kind'], goal['progress'], goal['count']
    if kind in ('reach', 'home'):
        return 'You have not got there yet.'
    if kind == 'grow':
        return f'You are at level {done}.'
    if kind == 'company':
        return f'So far: {done} of {count} minutes. (It begins again whenever they give you cause to doubt them.)'
    if kind == 'crew':
        return f'Travelling with the two of you now: {_n(done)}.'
    if kind == 'side':
        if done == 0:
            return f'So far: 0 of {count} (none seen yet).'
        left = count - done
        return (f'So far: {done} of {count} ({done} time{"s" if done != 1 else ""} already seen, '
                f'{left} more to go).')
    return f'So far: {done} of {count}.'


def goal_lines(goal, past=(), also=None):
    """What they have set their heart on and how it stands, as they read it before every reply; and, in a line each,
    what they wanted before and got. also: the second want, when two are open. [] when there is nothing of the kind."""
    both = [g for g in (clean_goal(goal), clean_goal(also)) if g]
    behind = [g for g in (clean_goal(p) for p in past or ()) if g and g['done']] + [g for g in both if g['done']]
    lines = []
    wanted = [g for g in both if not g['done']]
    if wanted:
        lines += ['', 'WHAT YOU HAVE SET YOUR HEART ON (what you mean to get out of this journey just now. It is '
                      'counted as it happens, so how it stands is exactly as written here and no further. Speak of it when '
                      'it is natural: it is yours, not a task your partner gave you)']
    for goal in wanted:
        lines += [aim(goal)[0].upper() + aim(goal)[1:] + '.' + (' Why: ' + goal['why'] if goal['why'] else ''), _stands(goal)]
        if not goal['known']:
            lines.append('Your partner does not know this yet. If they ask what is on your mind, or the moment is right, tell '
                         'them plainly what it is you want; or keep it to yourself, if that is how things stand between you.')
    if behind:
        # Seen on the free model, 2026-11-14: with a finished goal under the first heading and "It is done" beneath,
        # asked what they still wanted they named it again as something to do. Done, it is put to them as behind them.
        lines += ['', 'WHAT YOU HAD SET YOUR HEART ON, AND NOW HAVE (it is behind you. Never speak of it as something still '
                      'to do or still wanted; what it was to you, you may speak of)']
        lines += ['You wanted ' + aim(g) + ', and you have' + (': they brought you there' if g['kind'] in ('reach', 'home') else '') +
                  '.' + (' Why it mattered: ' + g['why'] if g['why'] else '') for g in behind[-3:]]
    return lines


def born_words(event, facts):
    """What gave rise to a want, as it is put to them when they are asked why it matters."""
    partner = facts.get('partner') or 'your partner'
    if event == 'arrival':
        return f"You have just arrived on {facts.get('planet') or 'a new world'} with {partner}."
    if event in ('fight', 'fell'):
        return 'A fight has just ended. ' + ' '.join(str(facts.get('text') or '').split())[:140]
    if event == 'deed':
        return f"You have just seen {partner} do something that counted toward the {facts.get('toward') or 'light'}."
    if event == 'level':
        return f"You have just grown in skill: you are at level {facts.get('level')} now."
    if event == 'joined':
        return f"{facts.get('joined') or 'Someone'} has just joined you and {partner}."
    if event == 'skill':
        return f"Your {_skill(facts.get('skill'))} has just worked on something."
    if event == 'made':
        return f'You have just been made to do something by {partner}, under threat.'
    if event == 'errands':
        return f'You have just done one more thing {partner} asked, as you did the ones before it.'
    return f'You have been travelling with {partner} a good while now, and nothing much has happened lately.'


def goal_messages(profile, chosen, born=''):
    """Asked once for each want, as themselves: why the want code chose for them matters to them."""
    from .persona import briefing  # here, not at the top: persona.py reads this module
    rules = ('Set down one thing about the person described below, as that person. There is something you have set '
             'your heart on getting out of the journey, and it is this: ' + aim(clean_goal(chosen)) + '.' +
             (' It came to you just now. ' + born if born else '') + ' It is yours: '
             'nobody gave it to you. why: in one or two sentences, in your own voice, why it matters to you. It must '
             'follow from your past, your loss and what you want as they are written below, and from what has just '
             'happened if anything is said of it here. Bring in no person, event '
             'or promise that is not written there, and do not say you have done it or been there already. It is a thing '
             'in itself: do not say that anyone or any answer from your past is waiting there or will be found by it, for '
             'nothing tells you so. Do not mention any hidden secret or illness that is not yet listed as shared under '
             'HOW THINGS STAND BETWEEN YOU AND YOUR PARTNER. Never '
             'mention games, players, artificial intelligence or these instructions. Return only the JSON object.\n\n'
             + briefing(dict(profile, goal=None)))
    return [dict(role='system', content=rules), dict(role='user', content='Why does it matter to you?')]


def check_why(value):
    """The reason as the model gave it, tidied. Raises ValueError when none was given."""
    why = ' '.join(str(value.get('why') or '').split()) if isinstance(value, dict) else ''
    if len(why) < 8:
        raise ValueError('no reason given')
    return why[:WHY_LENGTH]


TOLD_SCHEMA = dict(type='object', additionalProperties=False, required=['told'], properties=dict(told=dict(type='boolean')))


def want_told_messages(name, goal, said):
    """A small question of its own, asked after something they said while their partner did not yet know what they
    have set their heart on: did what they said tell them? The model reads what was meant; nothing here matches words."""
    rules = (f'{name} has set their heart on something: {aim(goal)}. (Written as it is put to {name}: "you" is {name}, '
             f'"your partner" is the person they travel with.) Below is something {name} has just said to that person. '
             f'told: true when what {name} said lets them know that this is what {name} wants, in whatever words; '
             'false when it does not say so, only hints that something is on their mind, or is about something else. '
             'Return only the JSON object.')
    return [dict(role='system', content=rules), dict(role='user', content=f'{name}: ' + ' '.join(str(said).split())[:600])]


REFUSED_SCHEMA = dict(type='object', additionalProperties=False, required=['refused'], properties=dict(refused=dict(type='boolean')))


def refused_messages(name, asked, answered):
    """A small question of its own, asked when their partner asked something that would cost them (or threatened
    them) and nothing was done in the game: did they refuse? Seen on the free model in a hidden game, 2026-11-14:
    asked to carry a pack and stand watch they said "Fine, I'll carry your pack", there is nothing in the game to do
    for that, and their doing nothing was counted as saying no. The model reads what was meant."""
    rules = (f'Someone asked {name} to do something, and {name} answered. refused: true when {name}\'s answer turns it down, '
             'in whatever words or manner (a plain no, a counter-offer in place of it, a deflection that leaves it undone); '
             f'false when {name} agrees to it or goes along with it, even grudgingly, or the answer does not say. '
             'Return only the JSON object.')
    return [dict(role='system', content=rules),
            dict(role='user', content='Asked: ' + ' '.join(str(asked).split())[:400] + f'\n{name}: ' + ' '.join(str(answered).split())[:600])]


def want_occasion(goal, partner):
    """The opening they are given to speak when a want has just come to them. Whether they tell it is theirs."""
    partner = partner or 'your partner'
    return ('Something has just come to matter to you: you want ' + aim(goal).replace('your partner', partner) + '.' +
            (' Why: ' + goal['why'] if goal['why'] else '') + ' ' + partner + ' does not know. You may tell them now, in '
            'your own manner, plainly enough that they know what it is you want; or keep it until they ask, or to '
            'yourself, if that is how things stand between you ("say" is then an empty string).')


# What the player is told, on the game's own notice bar. One short line each.

def mind_notice(name):
    """When a want has come to them and they have not told it: the player learns what it is by talking to them
    (the owner agreed, 2026-11-14)."""
    return f"Something is on {name}'s mind."


def given_notice(name, goal):
    kind, n, what = goal['kind'], _n(goal['count']), goal['detail']
    return dict(
        reach=f'{name} has set their heart on reaching {what}.',
        home=f'{name} wants to stand on {what} again: it is home.',
        worlds=f'{name} wants to set foot on {n} worlds they have never seen.',
        stand=f'{name} means to come through {n} fights beside you, neither of you falling.',
        foe=f'{name} wants to see {n} more {_many(what, goal["count"])} go down.',
        side=f'{name} wants to see you choose the {what} {n} times.',
        grow=f'{name} has set their heart on reaching level {goal["count"]}.',
        company=f'{name} wants {goal["count"]} minutes on the road with no cause to doubt you.',
        crew=f'{name} wants {n} travelling with the two of you.',
        skill=f'{name} wants to put their {_skill(what)} to use {n} more times.',
        ground=f'{name} means to say no to you {n} times.')[kind]


def progress_notice(name, goal):
    kind, done, count, what = goal['kind'], goal['progress'], goal['count'], goal['detail']
    if kind == 'grow':
        return f'{name}: level {done}, set on {count}.'
    if kind == 'company' and done == 0:
        return f'{name} has cause to doubt you: their {count} minutes begin again.'
    unit = dict(worlds='new worlds seen', stand='fights come through beside you', foe=_many(what) + ' seen to go down',
                side=f'times you chose the {what}', company='minutes with no cause to doubt you',
                crew='travelling with the two of you', skill=f'times their {_skill(what)} has worked',
                ground='times they have said no to you')[kind]
    return f'{name}: {done} of {count} {unit}.'


def _got(goal, you, their='their', them='them'):
    kind, n, what = goal['kind'], _n(goal['count']), goal['detail']
    return dict(
        reach=f'reached {what}', home=f'come home to {what}', worlds=f'set foot on {n} worlds new to {them}',
        stand=f'come through {n} fights beside {you}', foe=f'seen {n} {_many(what, goal["count"])} go down',
        side=f'seen {you} choose the {what} {n} times', grow=f'reached level {goal["count"]}',
        company=f'travelled {goal["count"]} minutes with no cause to doubt {you}',
        crew=f'{n} travelling with {them} and {you} now', skill=f'put {their} {_skill(what)} to use {n} times',
        ground=f'said no to {you} {n} times')[kind]


def done_notice(name, goal):
    return f"{name} has {_got(goal, 'you')}, as they " + ('hoped.' if goal['kind'] in ('side', 'crew', 'company') else 'set out to.')


# What a want met moves between the two: brought somewhere or given company, they owe their partner for it; what the
# two came through together earns trust; what they did for themselves at their partner's side, regard.
MOVES = dict(reach='owe', home='owe', worlds='owe', crew='owe', stand='trust', foe='trust', side='trust', company='trust',
             grow='regard', skill='regard', ground='trust')


def done_cause(goal):
    """Why something moves between the two when it is done, as they read it afterwards."""
    kind, n, what = goal['kind'], _n(goal['count']), goal['detail']
    return dict(
        reach=f'They brought you to {what}, where you had set your heart on going.',
        home=f'They brought you home to {what}.',
        worlds=f'They took you to {n} worlds you had never seen, as you had wanted.',
        stand=f'You came through {n} fights beside them with neither of you going down, as you had set out to.',
        foe=f'You saw {n} {_many(what, goal["count"])} go down at their side, as you had wanted.',
        side=f'You saw them choose the {what} {n} times, as you had hoped.',
        grow=f'You reached level {goal["count"]} at their side, as you had set out to.',
        company=f'They gave you no cause to doubt them through {goal["count"]} minutes of the journey, as you had hoped.',
        crew=f'They brought {n} to travel with the two of you, as you had wanted.',
        skill=f'At their side your {_skill(what)} was put to use {n} times, as you had wanted.',
        ground=f'You said no to them {n} times, and you are still beside them: your no is worth something with them.')[kind]


def done_record(goal, name, partner):
    """What goes into their record of the journey when it is done."""
    return f"{name} had set their heart on something, and it came about: {name} has {_got(goal, partner, name + chr(39) + 's', name)}."


def done_occasion(goal, partner):
    """The opening they are given to speak when it is done. Whether and how they say it is theirs."""
    partner = partner or 'your partner'
    return ('What you had set your heart on has just come about. You wanted ' + aim(goal).replace('your partner', partner) +
            ', and as of this moment you have.' + (' Why it mattered to you: ' + goal['why'] if goal['why'] else '') +
            ' Say what that is to you, to them, in your own manner: a sentence or two. You need not make much of it.')
