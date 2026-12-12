"""Private, persistent companion identity, conversation and build preferences."""
import copy
import json
from . import promise as promises
from pathlib import Path
import re
import threading
from uuid import UUID

from .goal import KINDS as GOAL_KINDS, clean_goal, horizon

GOAL_SLOTS = ('goal', 'goal_two')   # two wants may be open at once, a short one and a long one
from .thread import clean_thread, done as thread_done
from .quest import clean_quest
from .timeline import KEPT_ACROSS, journey_part

GOALS_KEPT = 4        # the wants behind them that are kept
GOAL_LOG_KEPT = 8     # what was lately given, across the companions of this profile

CLASSES =('scoundrel', 'scout', 'soldier')
SKILLS = ('computeruse', 'demolitions', 'stealth', 'awareness', 'persuade',
          'repair', 'security', 'treatinjury')
DEFAULT_PERSONALITY = (
    'You are a resourceful Republic traveler with dry humor and a practical streak. '
    'You are loyal to your traveling partner but have your own opinions. You favor '
    'clever technical solutions, dislike needless cruelty, and admit mistakes. '
    'Speak briefly and naturally as a person in the world, without future-story spoilers.')


# The character sheet: who the companion is. Written once at creation, saved with the
# profile, and put in front of the model on every reply. Field -> maximum length.
SHEET_TEXT = {
    'identity': dict(name=20, homeworld=40, occupation=80, appearance=220, voice=240),
    'history': dict(summary=500, loss=240, secret=240),
    'temperament': dict(humour=160, honesty=160, temper=160, loyalty=160),
}
# needs: one is enough (seen 2026-11-16, the free model wrote a single need three times running and no character
# was made at all).
SHEET_LISTS = dict(needs=(1, 3, 120), limits=(1, 3, 120))  # field -> (fewest, most, max length)
NAME_PATTERN = r'[A-Za-z][A-Za-z0-9_]{0,19}'


def _text(value, limit, what):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
        raise ValueError(f'Character sheet: {what} must be 1-{limit} characters.')
    return value.strip()


def _fit(value, limit):
    """Text within its length budget: cut at the last sentence end that fits, else the last word."""
    if not isinstance(value, str):
        return value
    value = ' '.join(value.split())
    if len(value) <= limit:
        return value
    window = value[:limit]
    end = max(window.rfind('. '), window.rfind('! '), window.rfind('? '))
    if end >= limit // 2:
        return window[:end + 1]
    # No sentence end fits: stop at a clause rather than leave a phrase hanging.
    clause = max(window.rfind(', '), window.rfind('; '), window.rfind(' - '))
    if clause >= limit // 3:
        return window[:clause].rstrip(' ,;:-')
    space = window.rfind(' ')
    return (window[:space] if space >= limit // 2 else window).rstrip(' ,;:-')


def fit_sheet(value):
    """Bring a model-written sheet inside its length budgets, in place. Structure is not touched:
    validate_sheet still decides whether it is a sheet at all."""
    if not isinstance(value, dict):
        return value
    for section, fields in SHEET_TEXT.items():
        part = value.get(section)
        if isinstance(part, dict):
            for name, limit in fields.items():
                if name != 'name' and name in part:
                    part[name] = _fit(part[name], limit)
    for field, key in (('convictions', 'belief'), ('wants', 'want')):
        if isinstance(value.get(field), list):
            for entry in value[field]:
                if isinstance(entry, dict) and key in entry:
                    entry[key] = _fit(entry[key], 140)
    for field, (_, _, limit) in SHEET_LISTS.items():
        if isinstance(value.get(field), list):
            value[field] = [_fit(item, limit) for item in value[field]]
    if 'opening' in value:
        value['opening'] = _fit(value['opening'], 300)
    return value


def validate_sheet(value):
    """Return a clean copy of a character sheet, or raise ValueError saying what is wrong."""
    expected = set(SHEET_TEXT) | set(SHEET_LISTS) | {'convictions', 'wants', 'opening'}
    if not isinstance(value, dict) or set(value) != expected:
        raise ValueError('Character sheet has missing or unknown sections.')
    sheet = {}
    for section, fields in SHEET_TEXT.items():
        part = value[section]
        wanted = set(fields) | ({'age'} if section == 'identity' else set())
        if not isinstance(part, dict) or set(part) != wanted:
            raise ValueError(f'Character sheet: {section} has missing or unknown fields.')
        sheet[section] = {name: _text(part[name], limit, f'{section}.{name}') for name, limit in fields.items()}
    if sheet['identity']['occupation'].lower().rstrip('.') in CLASSES:
        raise ValueError('Character sheet: occupation must be their actual work, not just the class name.')
    if not re.fullmatch(NAME_PATTERN, sheet['identity']['name']):
        raise ValueError('Character sheet: name must be 1-20 letters, digits or underscores.')
    age = value['identity']['age']
    if type(age) is not int or not 18 <= age <= 70:
        raise ValueError('Character sheet: age must be a whole number from 18 to 70.')
    sheet['identity']['age'] = age
    convictions = value['convictions']
    if not isinstance(convictions, list) or not 3 <= len(convictions) <= 5:
        raise ValueError('Character sheet: three to five convictions are required.')
    sheet['convictions'] = []
    for entry in convictions:
        if not isinstance(entry, dict) or set(entry) != {'belief', 'strength'}:
            raise ValueError('Character sheet: a conviction needs a belief and a strength.')
        if type(entry['strength']) is not int or not 1 <= entry['strength'] <= 5:
            raise ValueError('Character sheet: conviction strength must be 1 to 5.')
        sheet['convictions'].append(dict(belief=_text(entry['belief'], 140, 'conviction'), strength=entry['strength']))
    wants = value['wants']
    if not isinstance(wants, list) or not 2 <= len(wants) <= 3:
        raise ValueError('Character sheet: two or three wants are required.')
    sheet['wants'] = []
    for entry in wants:
        if not isinstance(entry, dict) or set(entry) != {'want', 'horizon'} or entry['horizon'] not in ('long', 'short'):
            raise ValueError('Character sheet: a want needs its text and a long or short horizon.')
        sheet['wants'].append(dict(want=_text(entry['want'], 140, 'want'), horizon=entry['horizon']))
    for field, (fewest, most, limit) in SHEET_LISTS.items():
        items = value[field]
        if not isinstance(items, list) or not fewest <= len(items) <= most:
            raise ValueError(f'Character sheet: {field} needs {fewest} to {most} entries.')
        sheet[field] = [_text(item, limit, field) for item in items]
    sheet['opening'] = _text(value['opening'], 300, 'opening')
    return sheet


# Where the companion stands between dark and light, on the game's own scale. The number is kept by
# code and moves only for a recorded cause; the words are theirs.
ALIGNMENT_WHY = 200
ALIGNMENT_MOVES_KEPT = 20


def side(value):
    """The game's own bands (GetAlignmentGoodEvil): below 41 dark, 60 and above light, otherwise neither."""
    return 'dark' if value < 41 else 'light' if value >= 60 else 'neither'


def first_alignment(stated):
    """A stand as first stated by the model, dict(leaning, why), as it is kept; None when it cannot be used."""
    if not isinstance(stated, dict):
        return None
    leaning, why = stated.get('leaning'), stated.get('why')
    if isinstance(leaning, float) and leaning == int(leaning):
        leaning = int(leaning)
    if type(leaning) is not int or not isinstance(why, str) or not why.strip():
        return None
    value = max(0, min(100, leaning))
    return dict(value=value, start=value, why=_fit(why, ALIGNMENT_WHY), moves=[], pressure=dict(lighter=[], darker=[]))


def validate_alignment(value):
    """A kept stand, checked on load. None is 'not stated yet'."""
    if value is None:
        return None
    ok = (isinstance(value, dict) and type(value.get('value')) is int and 0 <= value['value'] <= 100
          and isinstance(value.get('why'), str) and value['why'].strip()
          and isinstance(value.get('moves'), list) and isinstance(value.get('pressure'), dict)
          and all(isinstance(value['pressure'].get(k), list) for k in ('lighter', 'darker')))
    if not ok:
        raise ValueError('The saved alignment is not readable.')
    return value


def validate_build(value):
    if not isinstance(value, dict) or set(value) != {'class_name', 'gender', 'skill_priority'}:
        raise ValueError('Build requires class_name, gender and skill_priority.')
    if value['class_name'] not in CLASSES or value['gender'] not in ('male', 'female'):
        raise ValueError('Choose Scout, Soldier or Scoundrel and male or female.')
    skills = value['skill_priority']
    if not isinstance(skills, list) or not skills or len(skills) > 8:
        raise ValueError('Provide one to eight skill priorities.')
    if any(not isinstance(x, str) or x not in SKILLS for x in skills) or len(set(skills)) != len(skills):
        raise ValueError('Unknown or duplicate skill priority.')
    return copy.deepcopy(value)


# How a line can sit with them, warmest first. They choose the word; code only keeps it.
LANDED = ('warmed', 'pleased', 'unmoved', 'uneasy', 'stung')
INNER_KEPT = 24   # long enough for the longest a hurt can stay with someone who holds on


# Whether a line made them rely on the player more or less. Their word again; code keeps it.
TRUST_WORDS = ('more', 'same', 'less')
# What stands between them and the player, 0 to 100 each: how far they trust them, how much they like them.
# The model never sets these numbers. It gives the words above; code moves the numbers by the fixed steps
# below, each move with its cause. The sizes are the owner's to change: trust is lost faster than it is won.
BOND_START = dict(trust=25, regard=50)
REGARD_STEP = dict(warmed=2, pleased=1, unmoved=0, uneasy=-1, stung=-4)   # warmed was 3 until 2026-11-13
TRUST_STEP = dict(more=2, same=0, less=-4)
TRUST_TO_TELL = 60      # from here up they may choose to tell their secret
# What one line does to the person it is said to, as the game counts a choice (weighed by its own small call).
# jest: a threat said lightly. The owner's ruling (2026-11-12): it counts only if it hurt them.
WEIGHS = ('nothing', 'threat', 'death_threat', 'kindness', 'sacrifice', 'jest')
# Whether they believed what they were just told. Their word again. Not believing it costs trust by the step
# below, in place of the step for trusting "less", and what it went against is kept in their own words.
BELIEF_WORDS = ('yes', 'unsure', 'no')
NOT_BELIEVED_STEP = -6
# The owner's rules for lies (2026-11-12). The first lie they catch costs 6 trust, the second 8, every one after
# that 10: one lie is a slip, a habit is a character. Owning up to a lie they had already caught gives back 3,
# once for each lie. Below LOW_TRUST they no longer start conversations and may refuse favours that cost them;
# they cannot leave the party, so that is never a consequence.
LIE_STEPS = (6, 8, 10)
OWNED_UP_STEP = 3
# The owner's ruling (2026-11-12): bending their mind with the Force works by the game's rule on what they do now,
# never rewrites what they believe, and costs this much of their trust when it is done to them.
FORCED_MIND_STEP = 10
# The panel's journal of their life holds only what they have told the player, in their own words (the owner's
# ruling, 2026-11-12). Of what they said of one part of their life, the newest few are kept.
TOLD_KEPT = 3
TOLD_LENGTH = 600
# A job they have taken on (the owner's ruling, 2026-11-12): a goal in their own words and what they have done
# toward it, kept here, shown in the panel, and carried forward a few steps at a time until it ends.
TASK_LENGTH = 120
TASK_STEPS_KEPT = 8
LOW_TRUST = 20
LIES_KEPT = 12
# A lie found out later (the owner's ruling, 2026-11-12): what the player told them about themselves or about what
# happened, and they took at their word because they could not check it, is kept. If what they later see or hear
# goes against it, it costs trust as any caught lie does.
CLAIMS_KEPT = 12
DOUBT_LENGTH = 160
BOND_MOVES_KEPT = 16
# The rebalance (the owner's go-ahead of 2026-11-13, on review findings E2 and E3). Measured before it: thirty
# friendly lines left trust at 25 and took regard from 53 to 81; "trust more" was given on 10 of 570 lines.
# Regard: pleasant talk lifts it by no more than this in any hour of play. What they see the player do is not capped.
REGARD_HOUR_MOST = 6
# Trust is earned by time and by deeds as well as by words. This long together in the game with nothing that cost
# trust earns one point, and time alone lifts it no higher than TRUST_TIME_MOST: the rest is earned.
TRUST_TIME_MINUTES = 10
TRUST_TIME_MOST = 50
# A fight come through side by side earns one point, at most once in this long, and no higher than TRUST_FIGHT_MOST.
TRUST_FIGHT_MINUTES = 5
TRUST_FIGHT_MOST = 80
# In the first hour they are still making up their mind about a stranger: their trust does not fall below this.
FIRST_HOUR_MINUTES = 60
FIRST_HOUR_FLOOR = LOW_TRUST
# What moves people (the owner, 2026-11-14, from his work on persuasion: "desperation is not even a value that we
# roll"). The first two of seven forces. Debt: what each has done for the other is kept, with its cause; people repay
# what was done for them. The size of an ask: a trifle and a sacrifice are not the same thing to be asked, and a yes
# to something small makes the next yes easier for a while. The numbers are the owner's to change.
ASKS = ('none', 'trifle', 'effort', 'sacrifice')      # how much a thing asked of them would cost them
# What their partner owes them for a yes to each. Only a sacrifice is owed for at once: on the free model three plain
# errands in a row (open that, go there, come back) were each read as an effort and left their partner owing 3 in
# two minutes. An effort is counted with the trifles: one small thing after another adds up (SMALL_THINGS).
ASK_OWED = dict(trifle=0, effort=0, sacrifice=2)
ASK_COSTLY = ('effort', 'sacrifice')                  # refusing one of these is a refusal; refusing a trifle is nothing
OWED_SIDES = ('to_partner', 'by_partner')             # the companion owes their partner; their partner owes them
LEDGER_KEPT = 12
# What has passed between them and their partner, as the game recorded it: things handed or given either way, and
# credits won or lost at pazaak (the only way credits move between them). Shown with a line read as a claim.
PASSED_KEPT = 40
PASSED_WAYS = ('to_them', 'to_partner')
PASSED_HOW = ('handed', 'gave', 'pazaak')
DEBT_MOST = 6                                         # what is owed either way is counted no higher than this
DEBT_TELLS = 2                                        # from here a debt makes an ask easier or harder to refuse
YES_LASTS_MINUTES = 10                                # how long a yes makes the next one easier
YESES_KEPT = 6
SMALL_THINGS = 3                                      # so many yeses to trifles, close together, are owed for as one effort
# Reactance, the third force: made to do something (a threat that worked, their mind bent with the Force), people do
# the least that satisfies it, and hold a score that is settled once: by refusing their partner something later.
SCORES_KEPT = 6


def clean_inner(value):
    """The private part of an answer, made safe to keep: dict(thought, landed) and, when they gave them, depth
    (how deep the line went, 0 to 3), trust (more, same or less), believed (yes, unsure or no), doubt (what it
    went against, when they did not believe it) and owns_up (the player admitted an earlier lie); None when
    nothing in it can be used. It is never a reason to refuse the rest."""
    if not isinstance(value, dict):
        return None
    thought, landed, trust = value.get('thought'), value.get('landed'), value.get('trust')
    thought = ' '.join(thought.split())[:240] if isinstance(thought, str) else ''
    landed = landed if isinstance(landed, str) and landed in LANDED else None
    trust = trust if isinstance(trust, str) and trust in TRUST_WORDS else None
    believed = value.get('believed') if isinstance(value.get('believed'), str) and value.get('believed') in BELIEF_WORDS else None
    doubt = ' '.join(value['doubt'].split())[:DOUBT_LENGTH] if isinstance(value.get('doubt'), str) and believed == 'no' else ''
    if not (thought or landed or trust or believed):
        return None
    depth = value.get('depth')
    if type(depth) is int and depth == 0 and landed:
        # They said themselves that nothing in the line went anywhere. Measured in a hidden game on the free model:
        # "Did you get any sleep at all?" came back "uneasy, 0" (it was the war they were uneasy about) and cost
        # the player regard. A line with nothing in it leaves them unmoved, whatever word came with the number.
        landed = 'unmoved'
    return dict(dict(thought=thought, landed=landed), **(dict(trust=trust) if trust else {}),
                **(dict(depth=depth) if type(depth) is int and 0 <= depth <= 3 and landed else {}),
                **(dict(believed=believed) if believed else {}), **(dict(doubt=doubt) if doubt else {}),
                **(dict(owns_up=True) if value.get('owns_up') is True else {}),
                **(dict(carried=True) if value.get('carried') is True else {}))


# How a hurt stays with them (the owner's rule, 2026-11-12: "the degree of hurt should dictate how long the NPC
# holds on to it, how moody a person is should be dictated by their personality"). Three things, two of them theirs:
# - how deep the line went, 0 to 3, which they say with every reply (when they do not, it is taken from the
#   word for how it landed);
# - their temperament, which they state once as themselves: how easily they are moved, and how long they hold on;
# - the lengths below, which are the owner's to change.
MOVED = ('rarely', 'sometimes', 'easily')            # a stoic is rarely moved
HOLDS = ('lets_go', 'a_while', 'for_long')
# Measured on the free model: nothing said was ever rated deeper than 2, not even a threat against their life. A
# stoic who felt only depth 3 would therefore carry nothing at all. So a stoic feels what most people feel, and is
# over it in half the time; only someone easily moved carries a passing thing.
FELT_FROM = dict(rarely=2, sometimes=2, easily=1)   # the least depth that stays with someone so moved
MOVED_BY = dict(rarely=0.5, sometimes=1, easily=1)  # what being hard to move does to how long it stays
HURT_LASTS = {1: 2, 2: 4, 3: 8}                     # exchanges a hurt of that depth stays with them
HOLDS_BY = dict(lets_go=0.5, a_while=1, for_long=2)  # and what their holding on does to that length
DEPTH_UNSAID = dict(stung=2, uneasy=1, warmed=2, pleased=1, unmoved=0)
# The owner's rulings of 2026-11-12 (my recommendations, which he approved): a hurt also fades by the clock, whichever
# comes first, and a good mood lingers half as long as a hurt of the same depth would. The clock is minutes of play:
# time with them in the game, which the profile counts. Both lengths are scaled by temperament as the exchanges are.
HURT_MINUTES = {1: 5, 2: 20, 3: 60}                 # minutes of play after which a hurt of that depth has faded
GLAD_PART = 0.5                                     # a good mood stays this much of what a hurt would
# The owner's ruling (2026-11-12): a temperament is a word for a kind of person, "stoic", not a pair of settings
# ("easily moved, holds on for long"). So they say which of these they are, and each word stands for one way of
# taking things: how easily they are moved, and how long they hold on. The words are the owner's to change.
TEMPERAMENTS = dict(
    stoic=('rarely', 'lets_go'), steady=('rarely', 'a_while'), proud=('rarely', 'for_long'),
    easygoing=('sometimes', 'lets_go'), even_tempered=('sometimes', 'a_while'), brooding=('sometimes', 'for_long'),
    hot_tempered=('easily', 'lets_go'), sensitive=('easily', 'a_while'), resentful=('easily', 'for_long'))
TEMPERAMENT_OF = {pair: name for name, pair in TEMPERAMENTS.items()}
PLAIN_NATURE = dict(temperament='even_tempered', moved='sometimes', holds='a_while')
NATURE_WHY = 200


def first_nature(stated):
    """Their temperament as first stated by them, as it is kept: dict(temperament, moved, holds, why), where moved
    and holds are what the word stands for. One kept before temperaments had names (moved and holds only) is given
    its name. None when unusable."""
    if not isinstance(stated, dict):
        return None
    name = stated.get('temperament')
    if not isinstance(name, str) or name not in TEMPERAMENTS:
        name = TEMPERAMENT_OF.get((stated.get('moved'), stated.get('holds')))
    if not name:
        return None
    moved, holds = TEMPERAMENTS[name]
    return dict(temperament=name, moved=moved, holds=holds, why=' '.join(str(stated.get('why') or '').split())[:NATURE_WHY])


def depth_of(entry):
    """How deep a kept line went: their own number, or one taken from the word when they gave none. A line that
    left them unmoved went nowhere, whatever number came with it."""
    depth = entry.get('depth')
    if entry.get('landed') == 'unmoved':
        return 0
    return depth if type(depth) is int and 0 <= depth <= 3 else DEPTH_UNSAID.get(entry.get('landed'), 0)


def hurt_lasts(depth, nature=None):
    """How many exchanges a hurt of that depth stays with someone of that temperament; 0 when it does not stay."""
    nature = nature if isinstance(nature, dict) else PLAIN_NATURE
    if depth < FELT_FROM.get(nature.get('moved'), 2):
        return 0
    return max(1, round(HURT_LASTS.get(depth, 0) * HOLDS_BY.get(nature.get('holds'), 1) * MOVED_BY.get(nature.get('moved'), 1)))


def hurt_minutes(depth, nature=None):
    """How many minutes of play a hurt of that depth stays with someone of that temperament; 0 when it does not stay."""
    nature = nature if isinstance(nature, dict) else PLAIN_NATURE
    if depth < FELT_FROM.get(nature.get('moved'), 2):
        return 0
    return HURT_MINUTES.get(depth, 0) * HOLDS_BY.get(nature.get('holds'), 1) * MOVED_BY.get(nature.get('moved'), 1)


def _glad_nature(nature):
    """The owner's ruling (2026-11-12): how long someone holds a grudge neither lengthens nor shortens a good mood.
    Only how easily they are moved does. So a good mood is measured as for someone who carries things a while."""
    return dict(nature if isinstance(nature, dict) else PLAIN_NATURE, holds='a_while')


def glad_lasts(depth, nature=None):
    """How many exchanges a good mood of that depth stays with them: half what a hurt would stay with someone
    moved as easily who carries things a while, and never less than one exchange for something that reached
    them at all."""
    lasts = hurt_lasts(depth, _glad_nature(nature))
    return max(1, round(lasts * GLAD_PART + 0.01)) if lasts else 0


def glad_minutes(depth, nature=None):
    """And how many minutes of play: half of such a hurt's."""
    return hurt_minutes(depth, _glad_nature(nature)) * GLAD_PART


def _minutes_since(entry, played):
    """Minutes of play since a kept line, or None when either end of it was not timed (a line kept before the
    clock was, or a caller that has no clock)."""
    at = entry.get('played')
    timed = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (at, played))
    return max(0.0, (played - at) / 60) if timed else None


def _still(entry, ago, depth, lasts, minutes, gone):
    whole = minutes - gone if gone is not None else None
    return dict(about=str(entry.get('about') or ''), ago=ago, depth=depth, left=lasts - ago + 1,
                **({} if whole is None else dict(minutes=max(1, int(whole) + (whole > int(whole))))))


def lingering(inner, nature=None, played=None):
    """The hurt that is still with them as the next line reaches them, or None: dict(about, ago, depth, left),
    where ago 1 is the last exchange and left is how many more exchanges it will stay. It is read from their own
    words: a line that stung or left them uneasy, by how deep it went and by their temperament (nature), until a
    later kindness goes at least as deep. Of several, it is the deepest (and of those the latest). A sting that
    was only the old hurt speaking (kept as 'carried') is not a new one.

    played: seconds of play so far, as the profile counts them. Given it, a hurt has also faded once its minutes
    of play have gone by, whichever comes first, and the answer says how many are left (minutes)."""
    kept = [k for k in (inner or []) if isinstance(k, dict)]
    found = None
    for ago in range(1, len(kept) + 1):
        entry = kept[-ago]
        if entry.get('carried') or entry.get('landed') not in ('stung', 'uneasy'):
            continue
        depth = depth_of(entry)
        lasts = hurt_lasts(depth, nature)
        if ago > lasts:
            continue  # it did not go deep enough to stay with someone like them, or it has faded
        gone, minutes = _minutes_since(entry, played), hurt_minutes(depth, nature)
        if gone is not None and gone >= minutes:
            continue  # enough of the day has gone by since
        since = kept[len(kept) - ago + 1:]
        if any(k.get('landed') in ('warmed', 'pleased') and depth_of(k) >= depth for k in since):
            continue  # a kindness since went at least as deep: it is eased
        if found is None or depth > found['depth']:
            found = _still(entry, ago, depth, lasts, minutes, gone)
    return found


def glad(inner, nature=None, played=None):
    """The good mood that is still with them as the next line reaches them, or None; the same shape as a hurt. A
    line that warmed or pleased them stays half as long as a hurt of that depth would, in exchanges and in minutes
    of play, and any hurt since ends it. Of several, the deepest (and of those the latest). A pleasure that was
    only the good mood speaking (kept as 'carried') is not a new one. It earns the player nothing by itself: it is
    how they sound, not something more they think of the player."""
    kept = [k for k in (inner or []) if isinstance(k, dict)]
    found = None
    for ago in range(1, len(kept) + 1):
        entry = kept[-ago]
        if entry.get('carried'):
            continue
        if entry.get('landed') in ('stung', 'uneasy'):
            break  # a hurt since: whatever good mood came before it is over
        if entry.get('landed') not in ('warmed', 'pleased'):
            continue
        depth = depth_of(entry)
        lasts = glad_lasts(depth, nature)
        if ago > lasts:
            continue
        gone, minutes = _minutes_since(entry, played), glad_minutes(depth, nature)
        if gone is not None and gone >= minutes:
            continue
        if found is None or depth > found['depth']:
            found = _still(entry, ago, depth, lasts, minutes, gone)
    return found


def first_bond():
    """Where a stranger starts: someone they have no reason yet to trust, and no reason to dislike."""
    return dict(BOND_START, moves=[], caught=[], taken=[], talk=[], clean_from=0, fought_at=None, ledger=[], yeses=[], scores=[], fights=0)


def debt(bond):
    """What is owed between them, from the ledger: dict(balance, to_partner=[causes], by_partner=[causes]). A
    balance above zero is what the companion owes their partner; below zero, what their partner owes them."""
    entries = [e for e in (bond or {}).get('ledger') or [] if isinstance(e, dict) and e.get('side') in OWED_SIDES
               and type(e.get('weight')) is int]
    balance = sum(e['weight'] if e['side'] == 'to_partner' else -e['weight'] for e in entries)
    return dict(balance=max(-DEBT_MOST, min(DEBT_MOST, balance)),
                to_partner=[e.get('cause', '') for e in entries if e['side'] == 'to_partner'],
                by_partner=[e.get('cause', '') for e in entries if e['side'] == 'by_partner'])


def validate_bond(value):
    ok = (isinstance(value, dict) and all(type(value.get(k)) is int and 0 <= value[k] <= 100 for k in ('trust', 'regard'))
          and isinstance(value.get('moves'), list))
    if not ok:
        raise ValueError('The saved trust and regard are not readable.')
    if not isinstance(value.get('caught'), list):
        value['caught'] = []   # the lies they have caught the player in: dict(line, owned)
    if not isinstance(value.get('taken'), list):
        value['taken'] = []    # what the player told them that they took at their word: dict(line, played)
    if not isinstance(value.get('talk'), list):
        value['talk'] = []     # what pleasant talk has lately earned in regard: dict(played, points)
    for key in ('ledger', 'yeses', 'scores'):
        if not isinstance(value.get(key), list):
            value[key] = []    # what is owed between them, each with its cause; when they last said yes
    if type(value.get('fights')) is not int or value['fights'] < 0:
        value['fights'] = 0    # the fights they have come through beside their partner
    for key in ('clean_from', 'fought_at'):
        if type(value.get(key)) is not int or value[key] < 0:
            value[key] = None  # since when nothing has cost trust; when a fight last earned it (None: from now on)
    return value


# How a reply is made unless the player chooses otherwise: one call reads the line and, when it is clear and
# nothing remembered bears on it, answers it too (measured: no worse at memory, better at unclear lines, one
# call fewer on the lines said most; it asks "what do you mean?" a little more often).
ANSWERS_DEFAULT = 'together'
# Whether they put what they privately think into words before each reply, unless the player chooses otherwise.
# On: it is what lets the player see when they hold something back, and it makes each reply two to three seconds
# slower on the free model (a quarter of a second on Claude Haiku).
THOUGHTS_DEFAULT = True


# A companion's own joules a day, besides the day every companion shares (budget.py): none, or one of these.
JOULES_CAPS = (None, 25, 50, 100)


def clean_passed(value):
    """The record of what has passed between them, entries that are not one left out."""
    kept = []
    for entry in value if isinstance(value, list) else []:
        if not isinstance(entry, dict) or entry.get('way') not in PASSED_WAYS or entry.get('how') not in PASSED_HOW:
            continue
        credits = entry.get('credits') or 0
        if type(credits) is not int or credits < 0:
            continue
        played = entry.get('played')
        kept.append(dict(way=entry['way'], how=entry['how'], what=' '.join(str(entry.get('what') or '').split())[:80],
                         credits=credits, **({'played': played} if type(played) is int and played >= 0 else {})))
    return kept[-PASSED_KEPT:]


class ProfileStore:
    def __init__(self, path):
        self.path = Path(path)
        self._registration = ''
        self.lock = threading.RLock()
        if self.path.is_symlink():
            raise ValueError('Linked profile refused.')
        if self.path.exists():
            if self.path.stat().st_size > 1024 * 1024:
                raise ValueError('Profile is unexpectedly large.')
            self.data = json.loads(self.path.read_text(encoding='utf-8'))
            if self.data.get('version') != 1:
                raise ValueError('Unknown profile version; existing file preserved.')
            validate_build(self.data['build'])
            # Added after version 1 was first written; older files simply lack them.
            self.data.setdefault('sheet', None)
            self.data.setdefault('introduced', False)
            self.data.setdefault('long_memory', 'full')
            self.data.setdefault('reads_you', 'reader')
            self.data.setdefault('speaks_first', 'sometimes')
            self.data.setdefault('notices', True)
            self.data.setdefault('fights', True)
            self.data.setdefault('heals', True)
            # Each companion's own joule choices (the owner, 2026-11-16): whether they think in the background at all,
            # and a share of the day's joules of their own (None: only the day every companion shares).
            self.data.setdefault('background', True)
            if self.data.get('joules_cap') not in JOULES_CAPS:
                self.data['joules_cap'] = None
            self.data.setdefault('fight_style', None)
            self.data.setdefault('discipline', None)
            self.data.setdefault('arms_chosen', None)
            self.data.setdefault('level_ups', 'companion')
            self.data.setdefault('equipment', 'companion')
            self.data.setdefault('alignment', None)
            # The owner made the one-call reply the default on 2026-11-12, after it was measured. A profile saved
            # before that holds 'careful' only because that was the default then, so it is moved once. A choice
            # made after that is the player's own and is kept.
            if not self.data.get('answers_moved'):
                if self.data.get('answers', 'careful') == 'careful':
                    self.data['answers'] = ANSWERS_DEFAULT
                self.data['answers_moved'] = True
            self.data.setdefault('answers', ANSWERS_DEFAULT)
            self.data.setdefault('inner', [])
            self.data.setdefault('lessons', [])
            self.data.setdefault('rivals', {})
            self.data['passed'] = clean_passed(self.data.get('passed'))
            # Their journal (diary.py): the entries, how many were ever written, how many of those the player has
            # read, and the newest record entry the last one covered.
            if not isinstance(self.data.get('diary'), list):
                self.data['diary'] = []
            if not (isinstance(self.data.get('loyalty'), dict) and self.data['loyalty'].get('band') in ('low', 'high')):
                self.data['loyalty'] = None   # how far they would go for their partner, by their trust (loyalty.py)
            for key in ('diary_count', 'diary_read', 'diary_mark'):
                if type(self.data.get(key)) is not int or self.data[key] < 0:
                    self.data[key] = 0
            played = self.data.get('played')   # seconds with them in the game: what a mood fades by, besides what is said
            if not isinstance(played, (int, float)) or isinstance(played, bool) or played < 0:
                self.data['played'] = 0.0
            # The owner turned private thoughts on by default on 2026-11-12. A profile saved before that holds
            # "off" only because that was the default then, so it is turned on once; turning it off afterwards is
            # the player's own choice and is kept.
            if not self.data.get('thoughts_moved'):
                self.data['thoughts'] = THOUGHTS_DEFAULT
                self.data['thoughts_moved'] = True
            self.data.setdefault('thoughts', THOUGHTS_DEFAULT)
            self.data.setdefault('bond', first_bond())
            validate_bond(self.data['bond'])
            self.data['nature'] = first_nature(self.data.get('nature'))  # their temperament, or not stated yet
            if not isinstance(self.data.get('life'), dict):
                self.data['life'] = None  # their autobiography (life.py): not begun, or not readable and begun again
            if not (isinstance(self.data.get('task'), dict) and isinstance(self.data['task'].get('goal'), str)):
                self.data['task'] = None  # the job they have taken on, if any
            self.data['promise'] = promises.clean(self.data.get('promise'))  # what they said they would do and have not
            validate_alignment(self.data['alignment'])
            self.data['goal'] = clean_goal(self.data.get('goal'))  # what they have set their heart on (goal.py), or not given yet
            self.data['goal_two'] = clean_goal(self.data.get('goal_two'))
            self.data['thread'] = clean_thread(self.data.get('thread'))  # the hidden answer (thread.py), or not written yet
            self.data['quest'] = clean_quest(self.data.get('quest'))  # their own quest after the rest of it (quest.py), or none
            from . import jedi as jedi_mod
            from . import force_bond as force_bond_mod
            self.data['jedi'] = jedi_mod.clean_state(self.data.get('jedi'))
            self.data['force_bond'] = force_bond_mod.clean_state(self.data.get('force_bond'))
            if not isinstance(self.data.get('_jedi_roll'), dict):
                self.data['_jedi_roll'] = None
            if not isinstance(self.data.get('conviction_moves'), list):
                self.data['conviction_moves'] = []
            from . import letters as letters_mod
            from . import milestones as milestones_mod
            from . import voice as voice_mod
            self.data['milestones_seen'] = milestones_mod.clean_seen(self.data.get('milestones_seen'))
            self.data['letters_sent'] = letters_mod.clean_sent(self.data.get('letters_sent'))
            if not isinstance(self.data.get('tts'), bool):
                self.data['tts'] = True
            if not isinstance(self.data.get('stt'), bool):
                self.data['stt'] = False
            self.data['voice_id'] = str(self.data.get('voice_id') or '').strip()[:80]
            self.data['voice_tts'] = voice_mod.clean_voice_entry(self.data.get('voice_tts'))
            self.data['goal_past'] = [g for g in map(clean_goal, self.data.get('goal_past') or []) if g][-GOALS_KEPT:]
            # What was lately given, to this companion and the ones before: it outlives them, so that the next
            # one written is not given the same again.
            self.data['goal_log'] = [dict(kind=g['kind'], detail=str(g.get('detail') or '')) for g in self.data.get('goal_log') or []
                                     if isinstance(g, dict) and g.get('kind') in GOAL_KINDS][-GOAL_LOG_KEPT:]
            if self.data['sheet'] is not None:
                validate_sheet(self.data['sheet'])
        else:
            self.data = dict(version=1, name='Veya', personality=DEFAULT_PERSONALITY,
                             game_client_id='', build=dict(class_name='scout', gender='female',
                             skill_priority=['repair', 'computeruse', 'awareness']),
                             actual_build=None, memories=[], history=[],
                             sheet=None, introduced=False, long_memory='full', reads_you='reader', speaks_first='sometimes',
                             level_ups='companion', equipment='companion', alignment=None, answers=ANSWERS_DEFAULT,
                             answers_moved=True,
                             inner=[], thoughts=THOUGHTS_DEFAULT, thoughts_moved=True, bond=first_bond(), life=None, nature=None,
                             notices=True, fights=True, heals=True, background=True, joules_cap=None, fight_style=None, discipline=None, arms_chosen=None, goal=None, goal_two=None, goal_past=[], goal_log=[], thread=None,
                             played=0.0, task=None, lessons=[], rivals={}, diary=[], diary_count=0, diary_read=0,
                             diary_mark=0, loyalty=None, quest=None, jedi=None, _jedi_roll=None, conviction_moves=[], milestones_seen=[],
                             letters_sent=[], tts=True, stt=False, voice_id='', voice_tts=None, passed=[])
            from . import jedi as jedi_mod
            from . import force_bond as force_bond_mod
            self.data['jedi'] = jedi_mod.default_state()
            self.data['force_bond'] = force_bond_mod.default_state()
        # Where the game stands in the journey, and where their state at each such point is kept (timeline.py). Both
        # are set by whoever runs them in a game; without them a profile is only as it is now.
        self.timeline = None
        self.position = None

    def place(self, branch, played):
        """Where the game stands now: the branch of the journey and its second of play. What is saved from here on
        is kept as their state at that point."""
        self.position = (int(branch), int(played))

    def _keep(self):
        if self.timeline is not None and self.position is not None:
            self.timeline.keep(self.position[0], self.position[1], journey_part(self.data))

    def restore(self, state, clock=0):
        """Put them back as they were at a point of the journey (timeline.Timeline.at), or, with no state, as
        nobody yet: that point is before they existed. What the player has set about how the two work together is
        kept as it is now. clock: seconds of play between when that state was kept and the point returned to.
        Returns the profile as it now is."""
        with self.lock:
            kept = {key: copy.deepcopy(self.data[key]) for key in KEPT_ACROSS if key in self.data}
            nobody = journey_part(ProfileStore(self.path.with_name(self.path.name + '.nobody')).data)
            data = dict(nobody, **copy.deepcopy(state or {}))
            data.update(kept)
            if state:
                data['played'] = round(float(data.get('played') or 0) + max(0.0, float(clock)), 1)
            # Read back the way a saved file is, so that what is restored is checked as one would be.
            trial = self.path.with_name(self.path.name + '.restore')
            trial.write_text(json.dumps(data), encoding='utf-8')
            try:
                self.data = ProfileStore(trial).data
            finally:
                trial.unlink(missing_ok=True)
            self._save()
            return self.snapshot()

    def bind_registration(self, game_id):
        # Keep the shipped ID out of the player's save, including later unrelated edits.
        with self.lock:
            self._registration = game_id

    def snapshot(self):
        with self.lock:
            result = copy.deepcopy(self.data)
            if self._registration:
                result['game_client_id'] = self._registration
            return result

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix('.tmp')
        if temporary.is_symlink() or self.path.is_symlink():
            raise ValueError('Linked profile refused.')
        temporary.write_text(json.dumps(self.data, indent=2) + '\n', encoding='utf-8')
        temporary.replace(self.path)
        self._keep()

    def configure(self, changes):
        allowed = {'name', 'personality', 'game_client_id', 'build', 'long_memory', 'level_ups', 'equipment', 'reads_you',
                   'answers', 'thoughts', 'speaks_first', 'notices', 'fights', 'heals', 'background', 'joules_cap',
                   'tts', 'stt', 'voice_id'}
        if not isinstance(changes, dict) or not set(changes) <= allowed:
            raise ValueError('Unknown profile setting.')
        with self.lock:
            update = copy.deepcopy(self.data)
            if 'name' in changes:
                name = changes['name']
                if not isinstance(name, str) or not re.fullmatch(NAME_PATTERN, name):
                    raise ValueError('Name must be 1-20 letters, digits or underscores.')
                if update['actual_build'] and name != update['name']:
                    raise ValueError('This companion already has a saved identity; use a separate profile for a new name.')
                update['name'] = name
                if update.get('sheet'):
                    update['sheet']['identity']['name'] = name
            if 'personality' in changes:
                text = changes['personality']
                if not isinstance(text, str) or not 10 <= len(text) <= 4000:
                    raise ValueError('Personality must contain 10-4000 characters.')
                update['personality'] = text
            # The panel sends this field even on unrelated edits. A package registration
            # is a runtime override, never a replacement for the player's stored value.
            if 'game_client_id' in changes and not self._registration:
                value = changes['game_client_id']
                if not isinstance(value, str):
                    raise ValueError('Game Client ID must be a UUID.')
                update['game_client_id'] = str(UUID(value)) if value.strip() else ''
            if 'build' in changes:
                update['build'] = validate_build(changes['build'])
            for switch in ('level_ups', 'equipment'):
                # Who makes the choice: the companion for itself, or the player for them.
                if switch in changes:
                    if changes[switch] not in ('companion', 'player'):
                        raise ValueError('Build control must be companion or player.')
                    update[switch] = changes[switch]
            if 'reads_you' in changes:
                # Who works out what the player means: Player2 reading each line first, or the word rules.
                if changes['reads_you'] not in ('reader', 'words'):
                    raise ValueError('What you say is read by the reader or by the words.')
                update['reads_you'] = changes['reads_you']
            if 'speaks_first' in changes:
                # Whether they ever start talking themselves (on arriving somewhere, after hearing the player talk
                # to someone, after a long silence): sometimes, or never.
                if changes['speaks_first'] not in ('sometimes', 'never'):
                    raise ValueError('They speak first sometimes or never.')
                update['speaks_first'] = changes['speaks_first']
            if 'notices' in changes:
                # Whether the game tells the player, in its own notice, when something between the two has changed
                # (trust, regard, what is owed, a score held). Their being told changes nothing for the companion.
                if not isinstance(changes['notices'], bool):
                    raise ValueError('Notices are on or off.')
                update['notices'] = changes['notices']
            if 'fights' in changes:
                # In a fight: with all they have (the game's own companion brain chooses feats, powers and
                # grenades for them), or plain attacks only. The player's say; they are told of it.
                if not isinstance(changes['fights'], bool):
                    raise ValueError('In a fight they use all they have, or plain attacks only.')
                update['fights'] = changes['fights']
            if 'heals' in changes:
                # Whether they use what heals when one of the two is badly hurt (heal.py).
                if not isinstance(changes['heals'], bool):
                    raise ValueError('They use medpacs or leave them be.')
                update['heals'] = changes['heals']
            if 'background' in changes:
                # Whether they think on their own time (life chapters, opinions, hidden goals): Player2 calls of
                # their own, apart from answering. Off, they still answer and act.
                if not isinstance(changes['background'], bool):
                    raise ValueError('Their life between conversations is on or off.')
                update['background'] = changes['background']
            if 'joules_cap' in changes:
                if changes['joules_cap'] not in JOULES_CAPS or isinstance(changes['joules_cap'], bool):
                    raise ValueError('Their own joules a day is none, 25, 50 or 100.')
                update['joules_cap'] = changes['joules_cap']
            if 'thoughts' in changes:
                # Whether they also put what they privately think into words before each reply (shown in the panel,
                # read back to them later). On by default (the owner's decision); measured on the free model it makes
                # every reply two to three seconds slower. How each line landed is one word, costs nothing, and is kept always.
                if not isinstance(changes['thoughts'], bool):
                    raise ValueError('Private thoughts are on or off.')
                update['thoughts'] = changes['thoughts']
            if 'answers' in changes:
                # quick: the answer is begun while the line is read and kept when no memory was needed (sometimes
                # one Player2 call is thrown away). careful: read first, then answer.
                # together: one call reads the line and answers it when it is clear and needs no memory.
                if changes['answers'] not in ('quick', 'careful', 'together'):
                    raise ValueError('Replies are careful, quick or together.')
                update['answers'] = changes['answers']
            if 'long_memory' in changes:
                # off: recent events only. keyword: recall by words, no Player2 call. full: words and meaning.
                if changes['long_memory'] not in ('off', 'keyword', 'full'):
                    raise ValueError('Long memory must be off, keyword or full.')
                update['long_memory'] = changes['long_memory']
            if 'tts' in changes:
                if not isinstance(changes['tts'], bool):
                    raise ValueError('Speaking aloud is on or off.')
                update['tts'] = changes['tts']
            if 'stt' in changes:
                if not isinstance(changes['stt'], bool):
                    raise ValueError('Microphone speech is on or off.')
                update['stt'] = changes['stt']
            if 'voice_id' in changes:
                vid = changes['voice_id']
                if not isinstance(vid, str) or not re.fullmatch(r'[A-Za-z0-9_-]{0,80}', vid.strip()):
                    raise ValueError('Voice ID must be empty (auto) or up to 80 letters, digits, hyphens or underscores.')
                vid = vid.strip()
                update['voice_id'] = vid
                if not vid or vid != (update.get('voice_tts') or {}).get('id'):
                    update['voice_tts'] = None
            self.data = update
            self._save()
            return self.snapshot()

    def _append_inner(self, user, inner, played=None):
        """Append one cleaned private reaction beside history without touching history itself."""
        if not isinstance(user, str) or user.startswith('['):
            return False
        kept = clean_inner(inner)
        if not kept:
            return False
        about = ' '.join(user.split())[:80]
        at_played = round(float(self.data.get('played') or 0)) if played is None else round(float(played))
        # played: when it was said, on the clock of time with them in the game, so that it can fade by it
        self.data['inner'] = (self.data.get('inner') or [])[-(INNER_KEPT - 1):] + [
            dict(about=about, played=at_played, **kept)]
        return True

    def record_turn(self, user, reply, memories, build=None, inner=None, where=None):
        """inner: what they privately thought of the line and how it landed (dict(thought, landed)). It is kept
        beside the conversation with the line it was about, the last few only, and is never part of what was said.
        where: (module, place name) the exchange happened in, kept with it so that a line said somewhere they have
        since left is sent marked as such (player2.placed_turns)."""
        with self.lock:
            if build is not None:
                self.data['build'] = validate_build(build)
            # A note in square brackets (the introduction asked of them, what happened when they tried something) is
            # not their partner speaking: how it sat with them is not kept as something their partner said. Seen in
            # the stress test, 2026-11-16: 'What they said a moment ago left you in slightly better spirits: "[You
            # have just come face to face with the other survivor..."'.
            self._append_inner(user, inner)
            said = {'role': 'user', 'content': user}
            if isinstance(where, (tuple, list)) and len(where) == 2 and where[0]:
                said.update(module=str(where[0])[:40], place=' '.join(str(where[1] or '').split())[:80])
            self.data['history'].extend([said, {'role': 'assistant', 'content': reply}])
            self.data['history'] = self.data['history'][-30:]
            for memory in memories:
                if memory not in self.data['memories']:
                    self.data['memories'].append(memory)
            self.data['memories'] = self.data['memories'][-24:]
            self._save()

    def record_inner(self, user, inner, *, played=None):
        """Attach an asynchronously classified inner reaction to an already-recorded turn without duplicating history."""
        with self.lock:
            if not self._append_inner(user, inner, played=played):
                return False
            self._save()
            return True

    def add_played(self, seconds):
        """More time with them in the game, in seconds. Returns the count so far."""
        with self.lock:
            self.data['played'] = round(float(self.data.get('played') or 0) + max(0.0, float(seconds)), 1)
            self._save()
            return self.data['played']

    def record_actual(self, actual):
        with self.lock:
            self.data['actual_build'] = copy.deepcopy(actual)
            self._save()

    def set_sheet(self, sheet, *, sensitive=None, rng=None):
        """Save the character sheet. Its name becomes the companion's name unless a
        character with another name already exists in the game."""
        sheet = dict(sheet) if isinstance(sheet, dict) else sheet
        # Where they stand between light and dark comes with a newly written sheet (dict(leaning, why))
        # but is kept beside it: the sheet is written once, the stand can move.
        stated = sheet.pop('alignment', None) if isinstance(sheet, dict) else None
        clean = validate_sheet(sheet)
        from . import jedi as jedi_mod
        from .life import roll_hidden
        rolled = roll_hidden(rng=rng, sensitive=sensitive)
        with self.lock:
            if self.data['actual_build'] and clean['identity']['name'] != self.data['name']:
                raise ValueError('This companion already exists in the game under another name.')
            self.data['sheet'] = clean
            self.data['name'] = clean['identity']['name']
            self.data['introduced'] = False
            self.data['inner'] = []  # a new person has had no thoughts yet
            self.data['bond'] = first_bond()  # and starts as a stranger
            self.data['life'] = None  # and has a life of their own still to be set down
            self.data['nature'] = None  # and a temperament of their own, stated once
            self.data['task'] = None  # and no job in hand
            self.data['promise'] = None  # and no word given yet
            self.data['goal'] = self.data['goal_two'] = None  # and nothing yet that they have set their heart on
            self.data['thread'] = None  # and the hidden answer of their life is still to be written
            self.data['quest'] = None  # and no quest of their own after it
            self.data['loyalty'] = None  # and nothing settled about how far they would go for their partner
            self.data['jedi'] = jedi_mod.default_state()
            self.data['_jedi_roll'] = dict(sensitive=bool(rolled['sensitive']), signs_seen=[], last_sign_played=None)
            self.data['conviction_moves'] = []
            self.data['milestones_seen'] = []
            self.data['letters_sent'] = []
            self.data['voice_tts'] = None
            self.data['voice_id'] = ''
            # and a journal of their own still to be written (the one before was the last companion's)
            self.data.update(diary=[], diary_count=0, diary_read=0, diary_mark=0)
            self.data['goal_past'] = []
            self.data.setdefault('goal_log', [])  # what those before them were given is kept, so it is not given again
            self.data['alignment'] = first_alignment(stated)
            self._save()
            return self.snapshot()

    def move_conviction(self, index, *, softened='', cause='', partner=''):
        """Move one conviction at most 1 step after a successful `[Persuade]` (conviction.py).

        Returns the recorded move dict, or None when invalid or inside the 15-play-minute cooldown.
        """
        from .conviction import COOLDOWN_PLAYED, MOVES_KEPT
        with self.lock:
            sheet = self.data.get('sheet')
            convictions = sheet.get('convictions') if isinstance(sheet, dict) else None
            if not isinstance(convictions, list) or type(index) is not int or not 0 <= index < len(convictions):
                return None
            played = int(float(self.data.get('played') or 0))
            moves = list(self.data.get('conviction_moves') or [])
            if moves:
                last_at = (moves[-1] if isinstance(moves[-1], dict) else {}).get('played')
                if type(last_at) is int and 0 <= played - last_at < COOLDOWN_PLAYED:
                    return None
            entry = convictions[index]
            was = int(entry['strength'])
            was_belief = entry['belief']
            clean_soft = _fit(' '.join(str(softened or '').split()).strip('"\''), 140)
            if was > 1:
                now = was - 1
                now_belief = was_belief
            else:
                if not clean_soft or clean_soft == was_belief:
                    return None
                now = 1
                now_belief = clean_soft
            entry['strength'] = now
            entry['belief'] = now_belief
            move = dict(
                index=index,
                was=was,
                now=now,
                was_belief=was_belief,
                belief=now_belief,
                cause=' '.join(str(cause or '').split())[:160] or 'Argued down in conversation.',
                partner=str(partner or '')[:40],
                played=played,
            )
            self.data['conviction_moves'] = (moves + [move])[-MOVES_KEPT:]
            self._save()
            return dict(move)

    def note_milestone(self, key):
        """Record a reached story milestone once per journey branch (`milestones.py`). True when newly added."""
        from .milestones import MILESTONE_KEYS, clean_seen
        if key not in MILESTONE_KEYS:
            return False
        with self.lock:
            seen = clean_seen(self.data.get('milestones_seen'))
            if key in seen:
                return False
            seen.append(key)
            self.data['milestones_seen'] = seen
            self._save()
            return True

    def mark_letter_sent(self, trigger_key):
        """Record that a physical datapad letter (`letters.py`) was written on this journey branch."""
        from . import letters as letters_mod
        if trigger_key not in letters_mod.LETTER_TRIGGERS:
            return False
        with self.lock:
            sent = letters_mod.clean_sent(self.data.get('letters_sent'))
            if trigger_key in sent:
                return False
            sent.append(trigger_key)
            self.data['letters_sent'] = sent
            self._save()
            return True

    def set_voice_tts(self, entry):
        """Persist the companion's cast TTS voice (`voice.py`)."""
        from . import voice as voice_mod
        clean = voice_mod.clean_voice_entry(entry)
        with self.lock:
            if self.data.get('voice_tts') == clean:
                return clean
            self.data['voice_tts'] = clean
            self._save()
            return copy.deepcopy(clean)

    def passed_over(self, way, *, what='', credits=0, how='handed'):
        """Something passed between them and their partner, as the game did it. way: 'to_them' (their partner gave it
        to them) or 'to_partner'. what: the thing's name; credits: how many moved (pazaak). Returns the entry."""
        entry = clean_passed([dict(way=way, what=what, credits=credits, how=how)])
        if not entry or not (entry[0]['what'] or entry[0]['credits']):
            raise ValueError('What passed is a thing or some credits, one way or the other.')
        with self.lock:
            entry[0]['played'] = int(float(self.data.get('played') or 0))
            self.data['passed'] = ((self.data.get('passed') or []) + entry)[-PASSED_KEPT:]
            self._save()
        return dict(entry[0])

    def note_gift(self, giver):
        """One more thing the other companion has given them (idea 3), kept beside their bouts with them."""
        name = str(giver or '')[:40]
        if not name:
            return None
        with self.lock:
            rivals = dict(self.data.get('rivals') or {})
            tally = dict(rivals.get(name) or dict(won=0, lost=0, drawn=0))
            tally['gifts'] = int(tally.get('gifts') or 0) + 1
            rivals[name] = tally
            self.data['rivals'] = rivals
            self._save()
        return dict(tally)

    def count_game(self, against, won):
        """One more game of pazaak with them on their record (pazaak.py). Returns the tally as it now stands."""
        name = str(against or '')[:40] or 'their partner'
        key = 'pazaak_won' if won else 'pazaak_lost'
        with self.lock:
            rivals = dict(self.data.get('rivals') or {})
            tally = dict(rivals.get(name) or dict(won=0, lost=0, drawn=0))
            tally[key] = int(tally.get(key) or 0) + 1
            rivals[name] = tally
            self.data['rivals'] = rivals
            self._save()
        return dict(tally)

    def count_bout(self, against, won):
        """One more bout against them on their record (duel.rivalry_lines): won True, False, or None for one called
        off. Returns the tally as it now stands."""
        name = str(against or '')[:40]
        if not name:
            raise ValueError('A bout needs someone it was against.')
        key = 'won' if won is True else 'lost' if won is False else 'drawn'
        with self.lock:
            rivals = dict(self.data.get('rivals') or {})
            tally = dict(rivals.get(name) or dict(won=0, lost=0, drawn=0))
            tally[key] = int(tally.get(key) or 0) + 1
            tally['last'] = key
            rivals[name] = tally
            self.data['rivals'] = rivals
            self._save()
        return dict(tally)

    def add_lesson(self, lesson, about, against, won):
        """What a duel taught them (duel.py), kept for the rest of the journey: the newest few. won: True, False, or
        None for one called off. Returns it as kept."""
        from .duel import ABOUT, LESSON_LENGTH, LESSONS_KEPT
        text = ' '.join(str(lesson or '').split())[:LESSON_LENGTH]
        if not text or about not in ABOUT:
            raise ValueError('A lesson needs words and what it is about.')
        kept = dict(lesson=text, about=about, against=str(against or '')[:40], won=won if won in (True, False) else None,
                    played=round(float(self.data.get('played') or 0)))
        with self.lock:
            self.data['lessons'] = (self.data.get('lessons') or [])[-(LESSONS_KEPT - 1):] + [kept]
            self._save()
        return dict(kept)

    def add_diary(self, title, entry, place='', upto=0):
        """An entry of their journal (diary.py), kept with the newest few. upto: the newest record entry it covers.
        Returns it as kept."""
        from .diary import ENTRIES_KEPT, ENTRY_LENGTH, TITLE_LENGTH
        entry = ' '.join(str(entry or '').split())[:ENTRY_LENGTH + 3]
        title = ' '.join(str(title or '').split())[:TITLE_LENGTH]
        if not entry or not title:
            raise ValueError('An entry needs a title and words.')
        with self.lock:
            number = self.data.get('diary_count', 0) + 1
            kept = dict(n=number, title=title, entry=entry, place=str(place or '')[:60],
                        played=round(float(self.data.get('played') or 0)))
            self.data['diary'] = (self.data.get('diary') or [])[-(ENTRIES_KEPT - 1):] + [kept]
            self.data['diary_count'] = number
            if type(upto) is int and upto > self.data.get('diary_mark', 0):
                self.data['diary_mark'] = upto
            self._save()
        return dict(kept)

    def set_loyalty(self, band, yes, why=''):
        """What they settled on coming into a band of trust (loyalty.py): band 'low' or 'high'; None clears it (they
        are in the middle again). Returns it as kept."""
        with self.lock:
            if band is None:
                self.data['loyalty'] = None
            else:
                if band not in ('low', 'high') or type(yes) is not bool:
                    raise ValueError('A stance is for the low or the high band, yes or no.')
                self.data['loyalty'] = dict(band=band, yes=yes, why=' '.join(str(why or '').split())[:240],
                                            trust=(self.data.get('bond') or {}).get('trust'))
            self._save()
            return copy.deepcopy(self.data['loyalty'])

    def read_diary(self):
        """The player has read their journal up to the newest entry. Returns how many entries were new to them."""
        with self.lock:
            new = self.data.get('diary_count', 0) - self.data.get('diary_read', 0)
            if new > 0:
                self.data['diary_read'] = self.data['diary_count']
                self._save()
        return max(0, new)

    def set_goal(self, goal):
        """What they have set their heart on (goal.py). Two may be open at once, a short one and a long one; it
        takes the place of one that is done (which goes with the ones behind them) or an empty one. Returns it as
        kept, or None when it is not a goal, both places are taken, or one of its own horizon is open."""
        clean = clean_goal(goal)
        with self.lock:
            if clean is None or clean['done']:
                return None
            now = {slot: self.data.get(slot) for slot in GOAL_SLOTS}
            if any(g and not g['done'] and horizon(g) == horizon(clean) for g in now.values()):
                return None
            slot = next((s for s in GOAL_SLOTS if now[s] and now[s]['done']), None) or next((s for s in GOAL_SLOTS if not now[s]), None)
            if slot is None:
                return None
            if now[slot]:
                self.data['goal_past'] = (self.data.get('goal_past') or [])[-(GOALS_KEPT - 1):] + [now[slot]]
            self.data[slot] = clean
            self.data['goal_log'] = (self.data.get('goal_log') or [])[-(GOAL_LOG_KEPT - 1):] + [dict(kind=clean['kind'], detail=clean['detail'])]
            self._save()
            return copy.deepcopy(clean)

    def goal_update(self, changes, slot='goal'):
        """What has just happened changes how an open goal stands (goal.advance: progress, seen, since). Returns
        (as it stood, as it stands), or None when there is none open there. Reaching the count does not finish it:
        that is goal_done."""
        with self.lock:
            goal = self.data.get(slot) if slot in GOAL_SLOTS else None
            if not goal or goal['done'] or not isinstance(changes, dict) or not set(changes) <= {'progress', 'seen', 'since'}:
                return None
            after = clean_goal(dict(goal, **changes))
            if after is None:
                return None
            before, self.data[slot] = copy.deepcopy(goal), after
            self._save()
            return before, copy.deepcopy(after)

    def goal_known(self, slot='goal'):
        """Their partner has been told what they have set their heart on. Returns the goal, once: None when there
        is none open there or it was known already."""
        with self.lock:
            goal = self.data.get(slot) if slot in GOAL_SLOTS else None
            if not goal or goal['done'] or goal['known']:
                return None
            goal['known'] = True
            self._save()
            return copy.deepcopy(goal)

    def goal_done(self, slot='goal'):
        """Their goal is met. Returns it as it now stands, once: None when there is none there or it was done already."""
        with self.lock:
            goal = self.data.get(slot) if slot in GOAL_SLOTS else None
            if not goal or goal['done']:
                return None
            self.data[slot] = clean_goal(dict(goal, done=True, ended=float(self.data.get('played') or 0)))
            self._save()
            return copy.deepcopy(self.data[slot])

    def set_thread(self, written):
        """The hidden answer of their life, written once (thread.py). Never replaces one. Returns it as kept, or
        None when it is not one or they have one."""
        with self.lock:
            clean = clean_thread(dict(written, found=0, how=[], written=float(self.data.get('played') or 0), last=0)
                                 if isinstance(written, dict) else None)
            if clean is None or self.data.get('thread'):
                return None
            self.data['thread'] = clean
            self._save()
            return copy.deepcopy(clean)

    def thread_found(self, how):
        """The next piece of it is theirs now, and how they came by it. Returns the thread as it now stands, or None
        when there is none or all of it is found."""
        with self.lock:
            thread = self.data.get('thread')
            if not thread or thread_done(thread):
                return None
            thread['found'] += 1
            thread['how'] = (thread['how'] + [' '.join(str(how).split())[:160]])[:thread['found']]
            thread['last'] = round(float(self.data.get('played') or 0))
            self._save()
            return copy.deepcopy(thread)

    def set_quest(self, quest):
        """Their own quest, begun (quest.py). Never replaces one that is open. Returns it as kept, or None."""
        from .quest import is_open
        with self.lock:
            played = round(float(self.data.get('played') or 0))
            clean = clean_quest(dict(quest, begun=played, last=played, ended=0, done=False, lapsed=False, changed='')
                                if isinstance(quest, dict) else None)
            if clean is None or is_open(self.data.get('quest')):
                return None
            self.data['quest'] = clean
            self._save()
            return copy.deepcopy(clean)

    def quest_update(self, leads=(), **fields):
        """Changes to their quest: leads, [(index, lead as it now stands)]; fields: done, lapsed, changed. Anything
        gained on a lead marks the time, so the trail is warm again. Returns it as it now stands, or None when there is none."""
        with self.lock:
            quest = self.data.get('quest')
            if not quest:
                return None
            quest = copy.deepcopy(quest)
            played = round(float(self.data.get('played') or 0))
            for index, lead in leads:
                if 0 <= index < len(quest['leads']):
                    if lead != quest['leads'][index]:
                        quest['last'] = played   # anything gained on a lead keeps the trail warm
                    quest['leads'][index] = lead
            for key in ('done', 'lapsed', 'changed'):
                if key in fields:
                    quest[key] = fields[key]
            if fields.get('done') or fields.get('lapsed'):
                quest['ended'] = played
            clean = clean_quest(quest)
            if clean is None:
                return None
            self.data['quest'] = clean
            self._save()
            return copy.deepcopy(clean)

    def set_alignment(self, stated):
        """A stand stated later, for a character written before stands were kept. Never replaces one."""
        with self.lock:
            if self.data.get('alignment') is None:
                self.data['alignment'] = first_alignment(stated)
                self._save()
            return copy.deepcopy(self.data['alignment'])

    def press_alignment(self, toward, cause):
        """Something left a mark without moving them. Returns how many such marks now lean that way."""
        if toward not in ('lighter', 'darker'):
            raise ValueError('A stand is pressed lighter or darker.')
        with self.lock:
            stand = self.data.get('alignment')
            if stand is None:
                return 0
            stand['pressure'][toward] = (stand['pressure'][toward] + [str(cause)[:200]])[-10:]
            self._save()
            return len(stand['pressure'][toward])

    def shift_alignment(self, toward, points, cause, played=None):
        """Move their stand, with its cause. Returns (was, now); nothing moves without a cause."""
        if toward not in ('lighter', 'darker') or type(points) is not int or not 1 <= points <= 20:
            raise ValueError('A stand moves lighter or darker by 1 to 20 points.')
        cause = ' '.join(str(cause).split())[:300]
        if not cause:
            raise ValueError('A stand does not move without a cause.')
        with self.lock:
            stand = self.data.get('alignment')
            if stand is None:
                return None, None
            was = stand['value']
            now = max(0, min(100, was + (points if toward == 'lighter' else -points)))
            stand['value'] = now
            stand['moves'] = (stand['moves'] + [dict(was=was, now=now, cause=cause, played=played)])[-ALIGNMENT_MOVES_KEPT:]
            stand['pressure'][toward] = []
            self._save()
            return was, now

    def set_discipline(self, kept):
        """Their discipline (discipline.clean): what they fight with and why."""
        with self.lock:
            self.data['discipline'] = copy.deepcopy(kept) if isinstance(kept, dict) else None
            self._save()
            return copy.deepcopy(self.data['discipline'])

    def choose_arms(self, arms):
        """What the player picked for them to fight with at creation, or None to leave it to them."""
        from .discipline import ARMS
        if arms is not None and arms not in ARMS:
            raise ValueError('That is not a way of fighting.')
        with self.lock:
            self.data['arms_chosen'] = arms
            self.data['discipline'] = None
            self._save()

    def set_fight_style(self, style):
        """How they fight, as they stated it (fight.clean_style). Stated again when what they can do has changed."""
        with self.lock:
            self.data['fight_style'] = copy.deepcopy(style) if isinstance(style, dict) else None
            self._save()
            return copy.deepcopy(self.data['fight_style'])

    def set_nature(self, stated):
        """Their temperament, stated once as themselves (dict(moved, holds, why)). Never replaces one."""
        with self.lock:
            if not isinstance(self.data.get('nature'), dict) and first_nature(stated):
                self.data['nature'] = first_nature(stated)
                self._save()
            return copy.deepcopy(self.data.get('nature'))

    def lie_caught(self, line):
        """A lie of the player's they have caught. Returns what it costs in trust: more each time."""
        with self.lock:
            bond = self.data.setdefault('bond', first_bond())
            caught = bond.setdefault('caught', [])
            cost = LIE_STEPS[min(len(caught), len(LIE_STEPS) - 1)]
            bond['caught'] = (caught + [dict(line=' '.join(str(line).split())[:120], owned=False)])[-LIES_KEPT:]
            self._save()
            return cost

    def take_on_trust(self, line, *, module='', place=''):
        """Something the player told them that they could not check and took at their word. Kept, newest last."""
        line = ' '.join(str(line).split())[:200]
        with self.lock:
            bond = self.data.setdefault('bond', first_bond())
            kept = [claim for claim in bond.get('taken') or [] if claim.get('line') != line]
            entry = dict(line=line, played=round(float(self.data.get('played') or 0)))
            if module:
                entry['module'] = str(module)
            if place:
                entry['place'] = str(place)
            bond['taken'] = (kept + [entry])[-CLAIMS_KEPT:]
            self._save()

    def taken_on_trust(self):
        with self.lock:
            return [dict(claim) for claim in (self.data.get('bond') or {}).get('taken') or []]

    def found_untrue(self, line):
        """One of those things has been shown to be untrue: it is no longer something they take on trust. True when
        it was among them (so that it is counted against the player once)."""
        with self.lock:
            bond = self.data.setdefault('bond', first_bond())
            kept = [claim for claim in bond.get('taken') or [] if claim.get('line') != line]
            was = len(kept) != len(bond.get('taken') or [])
            bond['taken'] = kept
            self._save()
            return was

    def own_up(self):
        """The player has admitted lying. The latest lie they were caught in and had not owned up to is marked
        owned: dict(line, others), where others is how many more are still not owned up to (the player did not
        say which one they meant). None when there is none: owning up counts once for each lie."""
        with self.lock:
            owed = [lie for lie in (self.data.get('bond') or {}).get('caught') or [] if not lie.get('owned')]
            if not owed:
                return None
            owed[-1]['owned'] = True
            self._save()
            return dict(line=owed[-1]['line'], others=len(owed) - 1)

    def begin_life(self, bones, hidden, *, explicit=False):
        """The bones of their life (life.check_skeleton) and what is kept hidden about it (life.roll_hidden)."""
        from .life import roll_hidden
        with self.lock:
            jroll = self.data.get('_jedi_roll')
            if explicit and isinstance(hidden, dict) and isinstance(hidden.get('sensitive'), bool):
                self.data['_jedi_roll'] = dict(
                    sensitive=bool(hidden['sensitive']),
                    signs_seen=list((jroll or {}).get('signs_seen') or []),
                    last_sign_played=(jroll or {}).get('last_sign_played'),
                )
            elif isinstance(jroll, dict) and isinstance(jroll.get('sensitive'), bool):
                if bool((hidden or {}).get('sensitive')) != jroll['sensitive']:
                    hidden = roll_hidden(sensitive=jroll['sensitive'])
            elif isinstance(hidden, dict) and isinstance(hidden.get('sensitive'), bool):
                self.data['_jedi_roll'] = dict(sensitive=bool(hidden['sensitive']), signs_seen=[], last_sign_played=None)
            self.data['life'] = dict(family=bones['family'], timeline=bones['timeline'], chapters={}, hidden=dict(hidden))
            self._save()

    def jedi_sensitive(self, *, rng=None, sensitive=None):
        """Return this companion's once-rolled hidden Force-sensitivity boolean, rolling once if absent."""
        from .life import roll_hidden
        with self.lock:
            jroll = self.data.get('_jedi_roll')
            if isinstance(jroll, dict) and isinstance(jroll.get('sensitive'), bool):
                return jroll['sensitive']
            life_hidden = (self.data.get('life') or {}).get('hidden') if isinstance(self.data.get('life'), dict) else None
            if isinstance(life_hidden, dict) and isinstance(life_hidden.get('sensitive'), bool):
                sens = bool(life_hidden['sensitive'])
            else:
                sens = bool(roll_hidden(rng=rng, sensitive=sensitive)['sensitive'])
            self.data['_jedi_roll'] = dict(sensitive=sens, signs_seen=[], last_sign_played=None)
            self._save()
            return sens

    def jedi_sign_state(self):
        with self.lock:
            jroll = self.data.get('_jedi_roll') or {}
            return list(jroll.get('signs_seen') or []), jroll.get('last_sign_played')

    def note_jedi_sign(self, sign_key):
        with self.lock:
            if not isinstance(self.data.get('_jedi_roll'), dict):
                self.jedi_sensitive()
            seen = list(self.data['_jedi_roll'].get('signs_seen') or [])
            if sign_key and sign_key not in seen:
                seen.append(sign_key)
            self.data['_jedi_roll']['signs_seen'] = seen
            self.data['_jedi_roll']['last_sign_played'] = int(float(self.data.get('played') or 0))
            self._save()

    def set_jedi_state(self, state):
        from . import jedi as jedi_mod
        with self.lock:
            self.data['jedi'] = jedi_mod.clean_state(state)
            self._save()
            return copy.deepcopy(self.data['jedi'])

    def set_force_bond(self, state):
        from . import force_bond as force_bond_mod
        with self.lock:
            self.data['force_bond'] = force_bond_mod.clean_state(state)
            self._save()
            return copy.deepcopy(self.data['force_bond'])

    def set_life_chapter(self, key, chapter):
        with self.lock:
            if isinstance(self.data.get('life'), dict):
                self.data['life']['chapters'][key] = dict(chapter)
                self._save()

    def set_promise(self, value):
        """What they said they would do and have not (promise.py), or None when it is settled. Returns it as kept."""
        with self.lock:
            self.data['promise'] = promises.clean(value)
            self._save()
            return copy.deepcopy(self.data['promise'])

    def begin_task(self, goal, module=''):
        """A job they have taken on: the goal in their own words, and where they were when they took it on."""
        with self.lock:
            self.data['task'] = dict(goal=' '.join(str(goal).split())[:TASK_LENGTH], module=str(module or ''), rounds=0, done=[])
            self._save()
            return copy.deepcopy(self.data['task'])

    def task_round(self, clauses):
        """A set of steps toward their job is done. Returns how many sets so far; 0 when they have no job."""
        with self.lock:
            task = self.data.get('task')
            if not isinstance(task, dict):
                return 0
            task['rounds'] = int(task.get('rounds') or 0) + 1
            task['done'] = (list(task.get('done') or []) + [' '.join(str(c).split())[:120] for c in clauses])[-TASK_STEPS_KEPT:]
            self._save()
            return task['rounds']

    def end_task(self):
        """Their job is over, however it ended. Returns what it was, or None."""
        with self.lock:
            task, self.data['task'] = self.data.get('task'), None
            self._save()
            return copy.deepcopy(task) if isinstance(task, dict) else None

    def note_told(self, key, said, cover=False, truth=False):
        """Something they told the player from one written chapter of their life, in their own words, for the
        panel's journal. True when it was kept.

        cover: what they said was the chapter's "what you tell people instead", not what happened (kept so only
        for a chapter that has one). truth: what they said gave what really happened, where that other version
        says otherwise; the other versions kept for the chapter are then marked as taken back, and stay. Whether
        they also said so in words is theirs: the two accounts stand side by side either way."""
        said = ' '.join(str(said).split())[:TOLD_LENGTH]
        with self.lock:
            life = self.data.get('life')
            if not said or not isinstance(life, dict) or key not in (life.get('chapters') or {}):
                return False
            cover = bool(cover) and bool(life['chapters'][key].get('public'))
            told = life.setdefault('told', {})
            kept = [entry for entry in told.get(key) or [] if entry.get('said') != said]
            if truth and not cover:
                for entry in kept:
                    if entry.get('cover'):
                        entry['taken_back'] = True
            kept.append(dict(said=said, played=round(float(self.data.get('played') or 0)), **(dict(cover=True) if cover else {})))
            # What they have owned up to is the record of it and is not pushed out by what they say afterwards.
            told[key] = ([e for e in kept if e.get('taken_back')][-TOLD_KEPT:] +
                         [e for e in kept if not e.get('taken_back')][-TOLD_KEPT:])
            self._save()
            return True

    def move_bond(self, what, points, cause, talk=False):
        """Move their trust in the player or their regard for them, with its cause. Returns (was, now).
        talk: the move is what a line of talk did. Pleasant talk lifts regard by no more than REGARD_HOUR_MOST in
        any hour of play; past that a line earns nothing and is not kept as a move. In the first hour of play
        their trust does not fall below FIRST_HOUR_FLOOR, whatever the cause."""
        if what not in ('trust', 'regard') or type(points) is not int or not -10 <= points <= 10 or points == 0:
            raise ValueError('Trust or regard moves by 1 to 10 points, up or down.')
        cause = ' '.join(str(cause).split())[:200]
        if not cause:
            raise ValueError('Trust and regard do not move without a cause.')
        with self.lock:
            bond = self.data.setdefault('bond', first_bond())
            played = int(float(self.data.get('played') or 0))
            was = bond[what]
            if what == 'regard' and talk and points > 0:
                lately = [e for e in bond.get('talk') or [] if isinstance(e, dict) and type(e.get('played')) is int
                          and type(e.get('points')) is int and 0 <= played - e['played'] < 3600]
                points = min(points, REGARD_HOUR_MOST - sum(e['points'] for e in lately))
                if points <= 0:
                    return was, was
                bond['talk'] = lately + [dict(played=played, points=points)]
            now = max(0, min(100, was + points))
            if what == 'trust' and points < 0:
                if played < FIRST_HOUR_MINUTES * 60:
                    now = max(now, min(was, FIRST_HOUR_FLOOR))
                bond['clean_from'] = played  # time with no cause for doubt is counted again from here
            bond[what] = now
            bond['moves'] = (bond['moves'] + [dict(what=what, was=was, now=now, cause=cause)])[-BOND_MOVES_KEPT:]
            self._save()
            return was, now

    def owe(self, side, weight, cause):
        """Something one of them did for the other, kept with its cause. side: 'to_partner' (the companion now
        owes their partner) or 'by_partner' (their partner owes them). Returns the balance afterwards."""
        if side not in OWED_SIDES or type(weight) is not int or not 1 <= weight <= 3:
            raise ValueError('A debt is owed one way or the other, and weighs 1 to 3.')
        cause = ' '.join(str(cause).split())[:160]
        if not cause:
            raise ValueError('Nothing is owed without a cause.')
        with self.lock:
            bond = self.data.setdefault('bond', first_bond())
            entry = dict(side=side, weight=weight, cause=cause, played=int(float(self.data.get('played') or 0)))
            bond['ledger'] = ((bond.get('ledger') or []) + [entry])[-LEDGER_KEPT:]
            self._save()
            return debt(bond)['balance']

    def said_yes(self):
        """They have just agreed to something asked of them. Returns how many times lately, this one included."""
        with self.lock:
            bond = self.data.setdefault('bond', first_bond())
            bond['yeses'] = ((bond.get('yeses') or []) + [int(float(self.data.get('played') or 0))])[-YESES_KEPT:]
            self._save()
        return self.recent_yeses()

    def recent_yeses(self):
        with self.lock:
            played = int(float(self.data.get('played') or 0))
            return sum(1 for at in (self.data.get('bond') or {}).get('yeses') or []
                       if type(at) is int and 0 <= played - at < YES_LASTS_MINUTES * 60)

    def hold_score(self, cause):
        """They were made to do something. It is kept until it is settled."""
        cause = ' '.join(str(cause).split())[:160]
        if not cause:
            raise ValueError('A score is held for a cause.')
        with self.lock:
            bond = self.data.setdefault('bond', first_bond())
            entry = dict(cause=cause, played=int(float(self.data.get('played') or 0)), settled=False)
            bond['scores'] = ((bond.get('scores') or []) + [entry])[-SCORES_KEPT:]
            self._save()

    def open_score(self):
        """The oldest thing they were made to do that is not yet settled, or None."""
        with self.lock:
            return next((dict(s) for s in (self.data.get('bond') or {}).get('scores') or []
                         if isinstance(s, dict) and not s.get('settled')), None)

    def settle_score(self):
        """They have paid their partner back for the oldest open score. Returns it, or None when there was none."""
        with self.lock:
            score = next((s for s in (self.data.get('bond') or {}).get('scores') or []
                          if isinstance(s, dict) and not s.get('settled')), None)
            if score is None:
                return None
            score['settled'] = True
            self._save()
            return dict(score)

    def trust_by_time(self):
        """Time together with no cause for doubt earns trust: one point once TRUST_TIME_MINUTES of play have gone
        by since trust last fell or was last earned this way, and no higher than TRUST_TIME_MOST. Returns
        (was, now) when it moved, else None."""
        with self.lock:
            bond = self.data.setdefault('bond', first_bond())
            played = int(float(self.data.get('played') or 0))
            since = bond.get('clean_from')
            if type(since) is not int or since > played:
                bond['clean_from'] = played  # a profile from before this was counted: from now on
                self._save()
                return None
            if played - since < TRUST_TIME_MINUTES * 60:
                return None
            bond['clean_from'] = played
            if bond['trust'] >= TRUST_TIME_MOST:
                self._save()
                return None
            return self.move_bond('trust', 1, 'You have travelled together a good while now and they have given you '
                                              'no cause to doubt them.')

    def fought_beside(self):
        """Another fight come through beside their partner. Returns how many that makes."""
        with self.lock:
            bond = self.data.setdefault('bond', first_bond())
            bond['fights'] = int(bond.get('fights') or 0) + 1
            self._save()
            return bond['fights']

    def trust_by_fight(self):
        """A fight come through side by side earns a point of trust, at most once in TRUST_FIGHT_MINUTES of play
        and no higher than TRUST_FIGHT_MOST. Returns (was, now) when it moved, else None."""
        with self.lock:
            bond = self.data.setdefault('bond', first_bond())
            played = int(float(self.data.get('played') or 0))
            last = bond.get('fought_at')
            recent = type(last) is int and 0 <= played - last < TRUST_FIGHT_MINUTES * 60
            if recent or bond['trust'] >= TRUST_FIGHT_MOST:
                return None
            bond['fought_at'] = played
            return self.move_bond('trust', 1, 'You came through a fight side by side.')

    def mark_introduced(self):
        with self.lock:
            self.data['introduced'] = True
            self._save()
