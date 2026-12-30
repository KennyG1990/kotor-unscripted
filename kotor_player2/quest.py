"""Their own quest (approved idea 8, 2026-11-16): the hidden answer of their life, followed up on purpose.

The hidden answer (thread.py) comes to them in pieces at moments the game shows happening. Once a piece has come and
there is more to it, they may decide to go after the rest. Code offers leads made only of what the game has shown
and can prove again: an area they have stood in (the game's own name for it), a world they have not yet set foot on,
an enemy they have fought. They choose one to three of them, as many as there are pieces left, and say in their own
words why each might hold something. Each lead the game sees done brings the next piece, found there; the last settles
it. Then they say, once, what knowing it has changed in them, and keep that.

The limits are the hidden answer's: it ends in knowing what happened, never in meeting anyone, and no person in the
game is made to have said what they did not. The game says where they stood; the piece found there was already
written. Nothing is given as an item (decided on wants, 2026-11-12: no item rewards). A quest left with no
lead done for a long stretch of play lapses, and pieces come at the game's moments again.
"""
from .goal import REACH_PLACES, WORLDS, _many

LEAD_KINDS = ('place', 'world', 'foe')
FOE_COUNT = 3                 # more of that enemy seen to go down
PLACES_OFFERED, WORLDS_OFFERED, FOES_OFFERED = 4, 2, 2
LEADS_MOST = 3
CHANCE = 0.7                  # that a piece with more to come makes them decide to go after the rest
LAPSE_MINUTES = 180           # of play with no lead done, after which the trail has gone cold
TITLE_LENGTH, WHY_LENGTH, CHANGE_LENGTH = 60, 200, 240

QUEST_SCHEMA = dict(type='object', additionalProperties=False, required=['title', 'leads'], properties=dict(
    title=dict(type='string', maxLength=TITLE_LENGTH),
    leads=dict(type='array', minItems=1, maxItems=LEADS_MOST, items=dict(
        type='object', additionalProperties=False, required=['id', 'why'],
        properties=dict(id=dict(type='string'), why=dict(type='string', maxLength=WHY_LENGTH))))))
CHANGE_SCHEMA = dict(type='object', additionalProperties=False, required=['changed'], properties=dict(
    changed=dict(type='string', maxLength=CHANGE_LENGTH)))


def _clip(text, length):
    return ' '.join(str(text or '').split())[:length]


def offers(arrivals, planet, module, been, beaten, rng=None):
    """The leads the game can offer now: [dict(id, kind, ...)]. arrivals: their record's arrivals, newest first
    (dict(module, area, planet)); planet, module: where they stand; been: worlds their record has; beaten: enemies
    seen to go down in their fights, name -> how many. Only places a journey can go back to: not the ship they began
    on, not the story's end, and not Taris once they have left it."""
    found, seen = [], set()
    for entry in arrivals or ():
        where, area, world = entry.get('module') or '', _clip(entry.get('area'), 60), entry.get('planet') or ''
        if not where or not area or where == module or where in seen or world not in WORLDS or (world == 'Taris' and planet != 'Taris'):
            continue
        seen.add(where)
        found.append(dict(kind='place', module=where, area=area, planet=world))
        if len(found) >= PLACES_OFFERED:
            break
    taken = {str(w).lower() for w in list(been or ()) + [planet] if w}
    worlds = [w for w in REACH_PLACES if w.lower() not in taken]
    if rng is not None:
        rng.shuffle(worlds)
    found += [dict(kind='world', planet=w) for w in worlds[:WORLDS_OFFERED]]
    foes = sorted((n for n, c in (beaten or {}).items() if n and type(c) is int and c > 0), key=lambda n: -beaten[n])
    found += [dict(kind='foe', name=_clip(n, 60), count=FOE_COUNT) for n in foes[:FOES_OFFERED]]
    return [dict(lead, id='L' + str(i + 1)) for i, lead in enumerate(found)]


def lead_words(lead):
    """The lead as it is put to them and to the player."""
    if lead['kind'] == 'place':
        world = lead.get('planet') or ''
        return 'go back to ' + lead['area'] + (' on ' + world if world and world.lower() not in lead['area'].lower() else '')
    if lead['kind'] == 'world':
        return 'set foot on ' + lead['planet']
    return 'see ' + str(lead['count']) + ' more ' + _many(lead['name'], lead['count']) + ' go down'


def quest_messages(briefing, thread, offered, partner):
    """What they are asked when a piece has come and there is more to it."""
    partner = partner or 'your partner'
    found = ' '.join(thread['pieces'][:thread['found']])
    left = len(thread['pieces']) - thread['found']
    menu = '\n'.join('- ' + lead['id'] + ': ' + lead_words(lead) for lead in offered)
    return [dict(role='system', content=(
        briefing + '\n\nWhat you have found out so far about ' + thread['about'] + ': ' + found + ' There is more to it '
        'that you do not know. You have decided to go after the rest, on the journey you share with ' + partner + '. '
        'These are the leads the road can give you:\n' + menu + '\n'
        'title: what you would call this, in a few words of your own. leads: choose ' + ('exactly one' if left == 1 else
        'one to ' + str(min(left, LEADS_MOST))) + ' by id, the ones that might hold something for you, and for each '
        'say why in one sentence in your own voice. You do not know what you will find there, and you do not say '
        'what it will be. No numbers and no game terms. Return only the JSON object.')),
        dict(role='user', content='Which leads will you follow?')]


def check_quest(value, offered, left):
    """What the model chose, as it is kept: dict(title, leads). Raises ValueError for anything else."""
    if not isinstance(value, dict) or not isinstance(value.get('leads'), list):
        raise ValueError('No leads chosen.')
    by_id, leads = {lead['id']: lead for lead in offered}, []
    for chosen in value['leads']:
        lead = by_id.get(str((chosen or {}).get('id') or '').strip()) if isinstance(chosen, dict) else None
        if lead is None or any(l['id'] == lead['id'] for l in leads):
            continue
        leads.append(dict(lead, why=_clip(chosen.get('why'), WHY_LENGTH), progress=0, done=False))
    leads = leads[:max(1, min(left, LEADS_MOST))]
    title = _clip(value.get('title'), TITLE_LENGTH).strip('."')
    if not leads or len(title) < 3:
        raise ValueError('No lead the road can give was chosen.')
    return dict(title=title, leads=leads)


def clean_quest(value):
    """A quest as it is kept, or None for anything that is not one."""
    if not isinstance(value, dict) or not isinstance(value.get('leads'), list):
        return None
    leads = []
    for lead in value['leads']:
        if not isinstance(lead, dict) or lead.get('kind') not in LEAD_KINDS:
            return None
        kept = dict(id=str(lead.get('id') or ''), kind=lead['kind'], why=_clip(lead.get('why'), WHY_LENGTH),
                    done=lead.get('done') is True)
        if lead['kind'] == 'place':
            if not lead.get('module') or not lead.get('area'):
                return None
            kept.update(module=str(lead['module']), area=_clip(lead['area'], 60), planet=str(lead.get('planet') or ''))
        elif lead['kind'] == 'world':
            if lead.get('planet') not in REACH_PLACES:
                return None
            kept.update(planet=lead['planet'])
        else:
            count = lead.get('count')
            if not lead.get('name') or type(count) is not int or count < 1:
                return None
            progress = lead.get('progress') if type(lead.get('progress')) is int else 0
            kept.update(name=_clip(lead['name'], 60), count=count, progress=count if kept['done'] else max(0, min(count, progress)))
        leads.append(kept)
    if not 1 <= len(leads) <= LEADS_MOST:
        return None

    def seconds(key):
        got = value.get(key)
        return round(float(got)) if isinstance(got, (int, float)) and not isinstance(got, bool) and got >= 0 else 0
    return dict(about=_clip(value.get('about'), 48), title=_clip(value.get('title'), TITLE_LENGTH), leads=leads,
                begun=seconds('begun'), last=seconds('last'), ended=seconds('ended'), done=value.get('done') is True,
                lapsed=value.get('lapsed') is True, changed=_clip(value.get('changed'), CHANGE_LENGTH))


def is_open(quest):
    return bool(quest) and not quest['done'] and not quest['lapsed']


def advance(quest, event, facts):
    """The leads that what has just happened completes: [(index, lead as it now stands)] for those it moved, done or
    not. event: 'look' (module, planet) or 'fight' (beaten: name -> how many went down)."""
    quest = clean_quest(quest)
    if not is_open(quest):
        return []
    moved = []
    for i, lead in enumerate(quest['leads']):
        if lead['done']:
            continue
        if event == 'look' and lead['kind'] == 'place' and facts.get('module') == lead['module']:
            moved.append((i, dict(lead, done=True)))
        elif event == 'look' and lead['kind'] == 'world' and facts.get('planet') == lead['planet']:
            moved.append((i, dict(lead, done=True)))
        elif event == 'fight' and lead['kind'] == 'foe':
            got = (facts.get('beaten') or {}).get(lead['name'])
            if type(got) is int and got > 0:
                progress = min(lead['count'], lead['progress'] + got)
                moved.append((i, dict(lead, progress=progress, done=progress >= lead['count'])))
    return moved


def lapsed(quest, played):
    """Whether the trail has gone cold: no lead done for LAPSE_MINUTES of play."""
    quest = clean_quest(quest)
    return is_open(quest) and played - max(quest['begun'], quest['last']) >= LAPSE_MINUTES * 60


def how_found(lead):
    """How the piece found there came to them, as thread.py keeps it (their own words come after)."""
    if lead['kind'] == 'place':
        return 'on going back, as you meant to, to ' + lead_words(lead)[len('go back to '):]
    if lead['kind'] == 'world':
        return 'on reaching ' + lead['planet'] + ', where you had meant to look'
    return 'from what was on the ' + _many(lead['name']) + ' you meant to bring down'


def quest_lines(quest):
    """What they read before every reply about it; [] when there is none worth reading."""
    quest = clean_quest(quest)
    if not quest:
        return []
    if quest['done']:
        return (['', 'WHAT FOLLOWING ' + quest['title'].upper() + ' TO THE END CHANGED IN YOU (yours; you know it of yourself)',
                 quest['changed']] if quest['changed'] else [])
    if quest['lapsed']:
        return []
    lines = ['', 'YOUR OWN QUEST: ' + quest['title'] + ' (to find out the rest about ' + quest['about'] + '; yours to '
             'tell your partner or keep. You do not know what you will find)']
    for lead in quest['leads']:
        state = ' (done)' if lead['done'] else (' (' + str(lead['progress']) + ' of ' + str(lead['count']) + ' so far)'
                                                if lead['kind'] == 'foe' and lead['progress'] else '')
        lines.append('- ' + lead_words(lead)[0].upper() + lead_words(lead)[1:] + state + ('. ' + lead['why'] if lead['why'] else ''))
    return lines


def begun_occasion(quest, partner):
    partner = partner or 'your partner'
    leads = '; '.join(lead_words(l) + (' (' + l['why'] + ')' if l['why'] else '') for l in quest['leads'])
    return ('You have decided to go after the rest of ' + quest['about'] + ' yourself: ' + quest['title'] + '. The leads '
            'you mean to follow: ' + leads + '. It is yours to tell ' + partner + ' or to keep, and to ask them or not. Say '
            'what is on your mind now, in your own manner: a sentence or two, or nothing ("say" is then an empty string).')


def change_messages(briefing, quest, thread, partner):
    partner = partner or 'your partner'
    return [dict(role='system', content=(
        briefing + '\n\nYou followed your own questions to the end, with ' + partner + ': ' + quest['title'] + '. You know '
        'now what happened (' + thread['about'] + '): ' + ' '.join(thread['pieces']) + '\nchanged: one or two sentences, '
        'in your own voice, on what knowing it has changed in you: what you will do, carry or let go of now. Something '
        'that will still be true of you tomorrow. Add nothing to what happened. No numbers and no game terms.')),
        dict(role='user', content='What has it changed in you?')]


def check_change(value):
    changed = _clip((value or {}).get('changed') if isinstance(value, dict) else '', CHANGE_LENGTH)
    if len(changed) < 12:
        raise ValueError('Nothing said.')
    return changed


# What the player is told on the game's notice bar, and what goes into their record.

def begun_notice(name, quest):
    return f"{name} means to find out the rest: {quest['title']}."


def lead_notice(name, lead):
    return f"{name} found something, as they meant to, when you {_past(lead)}."


def lapsed_notice(name, quest):
    return f"{name} has let the trail go cold: {quest['title']}."


def changed_notice(name):
    return f"{name} is not the same since learning what happened."


def _past(lead):
    if lead['kind'] == 'place':
        return 'went back to ' + lead_words(lead)[len('go back to '):]
    if lead['kind'] == 'world':
        return 'set foot on ' + lead['planet']
    return 'brought down the ' + _many(lead['name'])


def begun_record(name, quest):
    return f"{name} decided to find out the rest about {quest['about']} ({quest['title']}), by these leads: " + \
        '; '.join(lead_words(l) for l in quest['leads']) + '.'


def lapsed_record(name, quest):
    return f"{name} let the trail go cold ({quest['title']}): none of the leads came to anything for a long while."


def changed_record(name, quest, changed):
    return f'{name}, having followed {quest["title"]} to the end, said what it changed in them: "{changed}"'


def owed_cause(quest):
    return 'You went where their own questions led (' + quest['title'] + ') until they knew what happened.'
